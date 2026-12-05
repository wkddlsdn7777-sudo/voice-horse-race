#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
연말 음성 경마 (Voice Horse Race) - 진행자 화면 + 참가자 휴대폰 화면을 한 번에 서빙하는
의존성 없는(파이썬 표준 라이브러리만) 프로토타입 서버.

실행:
    python3 server.py                 # http://localhost:8000
    python3 server.py --port 8080
    python3 server.py --host 0.0.0.0  # 같은 와이파이의 폰에서 접속 (마이크는 HTTPS 필요)

동기화: 서버가 경기 상태의 유일한 원본. 참가자는 250ms, 진행자 화면은 200ms 간격으로
HTTP 폴링. 서버는 25Hz로 물리 계산(tick)을 돌린다.
"""

import argparse
import base64
import hmac
import json
import math
import os
import random
import re
import socket
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(ROOT, "public")

# ---------------------------------------------------------------------------
# 게임 상수 (여기 값만 바꾸면 난이도/속도가 바뀐다)
# ---------------------------------------------------------------------------
TRACK_METERS = 100.0      # 결승선까지 거리
BASE_SPEED = 0.7          # 아무도 소리내지 않을 때 초당 전진(m)
GAIN = 4.0                # 목소리 파워의 제곱근 1.0 당 추가 속도
MAX_SPEED = 8.5           # 말 최고 속도
TAP_GAIN = 0.09           # 연타 1회당 에너지
BURST_CAP = 1.3           # 연타 에너지 상한
BURST_TAU = 0.7           # 연타 에너지 감쇠 시정수(초)
LEVEL_TAU = 0.5           # 마지막 음량이 유지되는 시간(초)
DEFAULT_DURATION = 40.0   # 최대 레이스 시간(초)
AFTER_FIRST_FINISH = 12.0 # 첫 결승 후 남은 팀에게 주는 시간(초)
PLAYER_TIMEOUT = 12.0     # 이 시간 동안 신호 없는 참가자는 집계에서 제외
MAX_PLAYERS = 200
TEAM_COLORS = ["#ff3b5c", "#3b82f6", "#22c55e", "#facc15", "#a855f7", "#06b6d4"]
ROOM_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 헷갈리는 O/0, I/1 제외

# ---------------------------------------------------------------------------
# 판매용 설정 (환경변수로만 바뀐다. 아무것도 없으면 지금처럼 완전 무료·무제한)
# ---------------------------------------------------------------------------
# ACCESS_PIN(또는 ADMIN_KEY)이 있으면 '무료 체험 팀 수'를 넘는 방을 열 때 PIN을 요구한다.
#   예) ACCESS_PIN=1234 FREE_TEAMS=2  → 2팀까지는 누구나, 3~6팀은 PIN 필요
ACCESS_PIN = (os.environ.get("ACCESS_PIN") or "").strip()
ADMIN_KEY = (os.environ.get("ADMIN_KEY") or "").strip()
FREE_TEAMS = max(2, min(6, int(os.environ.get("FREE_TEAMS") or "2")))
MAX_LOGO_BYTES = 400 * 1024      # 사진/로고 1장 최대 용량(디코딩 후)
EVENT_TITLE_MAX = 40
TEAM_NAME_MAX = 16

ROOMS = {}
ROOMS_LOCK = threading.Lock()
VERBOSE = False
PORT = 8000


def lan_ips():
    """가까운 와이파이/랜에서 폰이 접속할 수 있는 이 컴퓨터의 IPv4 주소 목록."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ips.append(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    return ips


def now_s():
    return time.time()


def parse_logo(data):
    """data URL("data:image/png;base64,...")을 검사해 ({"data":bytes,"mime":str}, None)을 돌려준다.
    문제가 있으면 (None, 오류코드). 사진은 브라우저에서 320px 정사각형으로 줄여서 보낸다.
    """
    s = str(data or "")
    m = re.match(r"^data:(image/(?:png|jpeg|webp));base64,([A-Za-z0-9+/=\s]+)$", s)
    if not m:
        return None, "logo_bad_type"
    mime, b64 = m.group(1), m.group(2)
    if len(b64) > (MAX_LOGO_BYTES * 4) // 3 + 16:
        return None, "logo_too_big"
    try:
        raw = base64.b64decode(b64, validate=False)
    except Exception:
        return None, "logo_bad_type"
    if len(raw) > MAX_LOGO_BYTES:
        return None, "logo_too_big"
    if mime == "image/png" and not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return None, "logo_bad_type"
    if mime == "image/jpeg" and not raw.startswith(b"\xff\xd8\xff"):
        return None, "logo_bad_type"
    if mime == "image/webp" and not (raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"):
        return None, "logo_bad_type"
    return {"data": raw, "mime": mime}, None


# ---------------------------------------------------------------------------
# 모델
# ---------------------------------------------------------------------------
class Player:
    __slots__ = ("id", "team", "level", "last_seen", "burst", "taps", "last_tick")

    def __init__(self, pid, team):
        self.id = pid
        self.team = team
        self.level = 0.0
        self.last_seen = now_s()
        self.burst = 0.0
        self.taps = 0
        self.last_tick = 0.0


def pin_required():
    return bool(ACCESS_PIN or ADMIN_KEY)


def pin_ok(pin):
    """ACCESS_PIN 또는 ADMIN_KEY 중 하나와 같으면 통과. 설정이 없으면 항상 통과."""
    if not pin_required():
        return True
    pin = str(pin or "")
    for ref in (ACCESS_PIN, ADMIN_KEY):
        if ref and hmac.compare_digest(pin, ref):
            return True
    return False


class Room:
    def __init__(self, code, key, teams=5, title=""):
        self.code = code
        self.key = key
        self.title = title
        self.names = ["%d팀" % (i + 1) for i in range(teams)]
        # 팀 사진/로고: dict(team -> {"data": bytes, "mime": str}) + 팀별 버전(캐시 무효화용)
        self.logos = {}
        self.logo_ver = [0] * teams
        self.players = {}
        self.phase = "lobby"          # lobby | countdown | racing | finished
        self.duration = DEFAULT_DURATION
        self.gain = GAIN
        self.auto = False
        self.countdown_end = 0.0
        self.started_at = 0.0
        self.ended_at = 0.0
        self.first_finish_at = 0.0
        self.progress = [0.0] * teams
        self.finish_time = [None] * teams   # 결승 통과 시각(경기 시작 기준 초)
        self.last_step = now_s()
        self.created = now_s()
        self.lock = threading.Lock()
        self.race_no = 0

    # --- 참가자 -----------------------------------------------------------
    @property
    def nteams(self):
        return len(self.names)

    def team_counts(self):
        counts = [0] * self.nteams
        for p in self.players.values():
            counts[p.team] += 1
        return counts

    def live_players(self):
        t = now_s()
        return [p for p in self.players.values() if t - p.last_seen <= PLAYER_TIMEOUT]

    def pick_team(self):
        counts = [0] * self.nteams
        for p in self.live_players():
            counts[p.team] += 1
        return counts.index(min(counts))

    def join(self, team, player_id=None):
        with self.lock:
            p = self.players.get(player_id) if player_id else None
            if p is not None:
                p.last_seen = now_s()
                if team is not None and 0 <= team < self.nteams:
                    p.team = team
                return p
            if len(self.players) >= MAX_PLAYERS:
                return None
            # 진행자가 '자동 배정'을 켠 경우에만 균등 배정, 기본은 참가자가 고른 팀
            t = self.pick_team() if (team is None or self.auto) else int(team)
            t = max(0, min(self.nteams - 1, t))
            p = Player(player_id or uuid.uuid4().hex[:12], t)
            self.players[p.id] = p
            return p

    def tick_input(self, player_id, level, taps):
        with self.lock:
            p = self.players.get(player_id)
            if p is None:
                return False
            t = now_s()
            p.level = max(0.0, min(1.0, float(level)))
            p.last_seen = t
            if taps:
                n = max(0, min(int(taps), 20))   # 250ms당 20회(초당 80회)까지만 인정
                p.taps += n
                p.burst = min(BURST_CAP, p.burst + TAP_GAIN * n)
            return True

    # --- 진행자 조작 -------------------------------------------------------
    def start(self):
        with self.lock:
            self.race_no += 1
            self.progress = [0.0] * self.nteams
            self.finish_time = [None] * self.nteams
            self.first_finish_at = 0.0
            self.phase = "countdown"
            self.countdown_end = now_s() + 3.0
            self.last_step = now_s()
            for p in self.players.values():
                p.burst = 0.0
                p.level = 0.0

    def reset(self):
        with self.lock:
            self.progress = [0.0] * self.nteams
            self.finish_time = [None] * self.nteams
            self.phase = "lobby"
            self.started_at = 0.0
            self.ended_at = 0.0
            self.first_finish_at = 0.0
            for p in self.players.values():
                p.burst = 0.0
                p.level = 0.0

    # --- 물리 -------------------------------------------------------------
    def step(self, now):
        with self.lock:
            dt = now - self.last_step
            self.last_step = now
            if dt <= 0:
                return
            dt = min(dt, 0.3)

            if self.phase == "countdown":
                if now >= self.countdown_end:
                    self.phase = "racing"
                    self.started_at = now
                return
            if self.phase != "racing":
                return

            elapsed = now - self.started_at
            power = [0.0] * self.nteams
            for p in self.players.values():
                p.burst *= math.exp(-dt / BURST_TAU)
                age = now - p.last_seen
                lvl = p.level * math.exp(-age / LEVEL_TAU) if p.level > 0 else 0.0
                if age > 2.0:
                    lvl = 0.0
                if 0 <= p.team < self.nteams:
                    power[p.team] += lvl + p.burst

            for i in range(self.nteams):
                if self.finish_time[i] is not None:
                    continue
                # 제곱근을 써서 인원이 많다고 무한정 빨라지지 않게 한다
                v = BASE_SPEED + self.gain * math.sqrt(power[i])
                v = min(v, MAX_SPEED)
                self.progress[i] += v * dt
                if self.progress[i] >= TRACK_METERS:
                    self.progress[i] = TRACK_METERS
                    self.finish_time[i] = round(elapsed, 2)
                    if not self.first_finish_at:
                        self.first_finish_at = now

            all_done = all(f is not None for f in self.finish_time)
            time_up = elapsed >= self.duration
            after_first = self.first_finish_at and (now - self.first_finish_at) >= AFTER_FIRST_FINISH
            if all_done or time_up or after_first:
                self.phase = "finished"
                self.ended_at = now

    # --- 상태 직렬화 -------------------------------------------------------
    def ranking(self):
        idx = list(range(self.nteams))
        idx.sort(key=lambda i: (0, self.finish_time[i]) if self.finish_time[i] is not None
                 else (1, -self.progress[i]))
        return idx

    def state(self):
        with self.lock:
            t = now_s()
            counts = self.team_counts()
            live = len(self.live_players())
            order = self.ranking()
            ranks = {}
            for pos, i in enumerate(order):
                # 동점(미완주 + 같은 진행도)은 같은 순위
                if pos > 0:
                    j = order[pos - 1]
                    if (self.finish_time[i] is None and self.finish_time[j] is None
                            and abs(self.progress[i] - self.progress[j]) < 0.05):
                        ranks[i] = ranks[j]
                        continue
                ranks[i] = pos + 1
            el = (t - self.started_at) if self.started_at else 0.0
            if self.phase == "finished" and self.ended_at:
                el = self.ended_at - self.started_at
            el = max(0.0, min(el, self.duration))
            teams = []
            for i in range(self.nteams):
                teams.append({
                    "id": i,
                    "name": self.names[i],
                    "logoVer": self.logo_ver[i],
                    "hasLogo": i in self.logos,
                    "color": TEAM_COLORS[i % len(TEAM_COLORS)],
                    "members": counts[i],
                    "progress": round(self.progress[i], 3),
                    "finished": self.finish_time[i] is not None,
                    "finishTime": self.finish_time[i],
                    "rank": ranks.get(i, self.nteams),
                })
            return {
                "ok": True,
                "room": self.code,
                "phase": self.phase,
                "serverTime": round(t, 3),
                "raceNo": self.race_no,
                "elapsed": round(el, 2),
                "duration": self.duration,
                "track": TRACK_METERS,
                "title": self.title,
                "teams": teams,
                "players": live,
                "auto": self.auto,
                "countdown": round(max(0.0, self.countdown_end - t), 2) if self.phase == "countdown" else 0,
                "winner": teams[order[0]]["id"] if self.phase == "finished" and order else None,
                "order": order,
            }


# ---------------------------------------------------------------------------
# 게임 루프 (모든 방을 한 스레드에서 25Hz로 갱신)
# ---------------------------------------------------------------------------
def game_loop(stop_event):
    while not stop_event.is_set():
        t = now_s()
        with ROOMS_LOCK:
            rooms = list(ROOMS.values())
        for r in rooms:
            try:
                r.step(t)
            except Exception as e:  # 게임 루프는 절대 죽지 않게
                if VERBOSE:
                    print("[loop]", r.code, e)
        stop_event.wait(0.04)


def cleanup_rooms():
    t = now_s()
    with ROOMS_LOCK:
        for code in list(ROOMS.keys()):
            r = ROOMS[code]
            if t - r.created > 6 * 3600:
                del ROOMS[code]


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".webmanifest": "application/manifest+json",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "VoiceHorseRace/1.0"

    # ---- 유틸 -------------------------------------------------------------
    def log_message(self, fmt, *args):
        if VERBOSE:
            BaseHTTPRequestHandler.log_message(self, fmt, *args)

    def _send(self, body, ctype="application/json; charset=utf-8", status=200, cache="no-store"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json(self, obj, status=200):
        self._send(json.dumps(obj, ensure_ascii=False), status=status)

    def body_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            if n > 2 * 1024 * 1024:      # 사진 1장(≈530KB base64)보다 넉넉하되 폭주는 막는다
                return {}
            raw = self.rfile.read(n)
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- 라우팅 -----------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        q = parse_qs(u.query)
        if p.startswith("/api/"):
            return self.api_get(p, q)
        if p in ("/", "/index.html"):
            return self.static("index.html")
        if p in ("/host", "/host/"):
            return self.static("host.html")
        if p in ("/play", "/play/"):
            return self.static("play.html")
        if p == "/healthz":
            return self.json({"ok": True, "rooms": len(ROOMS)})
        return self.static(p.lstrip("/"))

    def do_POST(self):
        u = urlparse(self.path)
        return self.api_post(u.path, self.body_json())

    # ---- API --------------------------------------------------------------
    def api_get(self, p, q):
        if p == "/api/config":
            return self.json({
                "ok": True,
                "pinRequired": pin_required(),
                "freeTeams": FREE_TEAMS if pin_required() else 6,
                "maxTeams": len(TEAM_COLORS),
                "maxLogoKB": MAX_LOGO_BYTES // 1024,
                "titleMax": EVENT_TITLE_MAX,
                "nameMax": TEAM_NAME_MAX,
            })
        if p == "/api/logo":
            code = (q.get("room", [""])[0] or "").upper()
            r = ROOMS.get(code)
            if not r:
                return self.json({"ok": False, "error": "no_room"}, 404)
            try:
                i = int(q.get("team", ["-1"])[0])
            except Exception:
                i = -1
            with r.lock:
                item = r.logos.get(i)
            if not item:
                return self.json({"ok": False, "error": "no_logo"}, 404)
            return self._send(item["data"], item["mime"], 200,
                              "public, max-age=600")
        if p == "/api/state":
            code = (q.get("room", [""])[0] or "").upper()
            r = ROOMS.get(code)
            if not r:
                return self.json({"ok": False, "error": "no_room"}, 404)
            return self.json(r.state())
        if p == "/api/rooms":
            return self.json({"ok": True, "rooms": sorted(ROOMS.keys())})
        if p == "/api/debug":
            code = (q.get("room", [""])[0] or "").upper()
            r = ROOMS.get(code)
            if not r:
                return self.json({"ok": False}, 404)
            t = now_s()
            with r.lock:
                ps = [{"team": x.team, "level": round(x.level, 3), "age": round(t - x.last_seen, 2),
                       "burst": round(x.burst, 3)} for x in r.players.values()]
            return self.json({"ok": True, "phase": r.phase,
                              "power": [round(sum(p2["level"] for p2 in ps if p2["team"] == i), 3)
                                        for i in range(r.nteams)],
                              "progress": [round(v, 1) for v in r.progress], "players": ps})
        if p == "/api/net":
            return self.json({"ok": True, "lan": lan_ips(), "port": PORT})
        return self.json({"ok": False, "error": "not_found"}, 404)

    def api_post(self, p, d):
        if p == "/api/room":
            n = int(d.get("teams") or 5)
            n = max(2, min(len(TEAM_COLORS), n))
            if pin_required() and n > FREE_TEAMS and not pin_ok(d.get("pin")):
                return self.json({"ok": False, "error": "pin_required"}, 403)
            title = re.sub(r"\s+", " ", str(d.get("title") or "")).strip()[:EVENT_TITLE_MAX]
            with ROOMS_LOCK:
                for _ in range(50):
                    code = "".join(random.choice(ROOM_CHARS) for _ in range(4))
                    if code not in ROOMS:
                        break
                else:
                    return self.json({"ok": False, "error": "busy"}, 503)
                key = uuid.uuid4().hex[:16]
                ROOMS[code] = Room(code, key, n, title)
            return self.json({"ok": True, "room": code, "key": key, "teams": n, "title": title})

        code = (d.get("room") or "").upper()
        r = ROOMS.get(code)
        if not r:
            return self.json({"ok": False, "error": "no_room"}, 404)

        if p == "/api/join":
            pid = d.get("playerId")
            team = d.get("team")
            if team is not None and team != "":
                try:
                    team = int(team)
                except Exception:
                    team = None
            p_ = r.join(team, pid if pid else None)
            if p_ is None:
                return self.json({"ok": False, "error": "room_full"}, 503)
            st = r.state()
            st.update({"playerId": p_.id, "team": p_.team})
            return self.json(st)

        if p == "/api/tick":
            pid = d.get("playerId") or ""
            ok = r.tick_input(pid, d.get("level") or 0, d.get("taps") or 0)
            st = r.state()
            if not ok:
                st.update({"ok": False, "needJoin": True})
            else:
                p_obj = r.players.get(pid)
                st.update({"team": p_obj.team if p_obj else 0})
            return self.json(st)

        # 진행자 조작 (키 필요)
        if p in ("/api/start", "/api/reset"):
            if d.get("key") != r.key:
                return self.json({"ok": False, "error": "bad_key"}, 403)
            if p == "/api/start":
                r.start()
            else:
                r.reset()
            return self.json(r.state())

        if p == "/api/admin":
            if d.get("key") != r.key:
                return self.json({"ok": False, "error": "bad_key"}, 403)
            act = d.get("action")
            with r.lock:
                if act == "rename":
                    i = int(d.get("team", -1))
                    nm = re.sub(r"\s+", " ", str(d.get("name") or "")).strip()[:TEAM_NAME_MAX]
                    if 0 <= i < r.nteams and nm:
                        r.names[i] = nm
                elif act == "title":
                    r.title = re.sub(r"\s+", " ", str(d.get("value") or "")).strip()[:EVENT_TITLE_MAX]
                elif act == "logo":
                    i = int(d.get("team", -1))
                    if not (0 <= i < r.nteams):
                        return self.json({"ok": False, "error": "team_index"}, 400)
                    item, err = parse_logo(d.get("data"))
                    if err:
                        return self.json({"ok": False, "error": err}, 413 if err == "logo_too_big" else 400)
                    r.logos[i] = item
                    r.logo_ver[i] += 1
                elif act == "logoClear":
                    i = int(d.get("team", -1))
                    if 0 <= i < r.nteams and i in r.logos:
                        del r.logos[i]
                        r.logo_ver[i] += 1
                elif act == "auto":
                    r.auto = bool(d.get("value"))
                elif act == "duration":
                    try:
                        r.duration = max(10.0, min(180.0, float(d.get("value"))))
                    except Exception:
                        pass
                elif act == "kick":
                    r.players.clear()
                    r.reset()
                elif act == "teamcount":
                    n = max(2, min(len(TEAM_COLORS), int(d.get("value") or r.nteams)))
                    if n != r.nteams and r.phase in ("lobby", "finished"):
                        old = r.names
                        r.names = (old + ["%d팀" % (i + 1) for i in range(n)])[:n]
                        r.progress = [0.0] * n
                        r.finish_time = [None] * n
                        r.logo_ver = (r.logo_ver + [0] * n)[:n]
                        for i in list(r.logos.keys()):
                            if i >= n:
                                del r.logos[i]
                        for pl in r.players.values():
                            if pl.team >= n:
                                pl.team = n - 1
                else:
                    return self.json({"ok": False, "error": "unknown_action"}, 400)
            return self.json(r.state())

        return self.json({"ok": False, "error": "not_found"}, 404)

    # ---- 정적 파일 ---------------------------------------------------------
    def static(self, rel):
        rel = rel or "index.html"
        path = os.path.normpath(os.path.join(PUBLIC, rel))
        if not path.startswith(PUBLIC) or not os.path.isfile(path):
            path = os.path.join(PUBLIC, "404.html")
            if not os.path.isfile(path):
                return self._send("404 not found", "text/plain; charset=utf-8", 404)
            return self._send(open(path, "rb").read(), STATIC_TYPES[".html"], 404)
        ext = os.path.splitext(path)[1].lower()
        ctype = STATIC_TYPES.get(ext, "application/octet-stream")
        cache = "no-store" if ext == ".html" else "public, max-age=120"
        with open(path, "rb") as f:
            self._send(f.read(), ctype, 200, cache)


def main():
    global VERBOSE, PORT
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")   # 같은 와이파이의 폰에서도 접속할 수 있게
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    VERBOSE = args.verbose
    PORT = args.port

    stop = threading.Event()
    threading.Thread(target=game_loop, args=(stop,), daemon=True).start()

    def janitor():
        while not stop.wait(300):
            cleanup_rooms()

    threading.Thread(target=janitor, daemon=True).start()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.daemon_threads = True
    lan = "127.0.0.1" if args.host in ("0.0.0.0", "") else args.host
    print("=" * 56)
    print(" 🏇  연말 음성 경마  서버 실행 중")
    print("     이 컴퓨터:  http://localhost:%d/" % args.port)
    if lan == "127.0.0.1":
        for ip in lan_ips():
            print("     같은 와이파이: http://%s:%d/   (폰에서 접속, 마이크는 HTTPS 필요)" % (ip, args.port))
    print("     Ctrl+C 로 종료")
    print("=" * 56)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n종료합니다.")
    finally:
        stop.set()
        httpd.server_close()


if __name__ == "__main__":
    main()
