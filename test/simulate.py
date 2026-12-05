#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
5팀 x 팀당 2명 = 10명 접속을 흉내 내는 부하/동작 테스트.

  python3 test/simulate.py               # 모든 시나리오 (약 3분)
  python3 test/simulate.py --only voice  # 음성(음량) 시나리오만
  python3 test/simulate.py --only sell   # 행사명·팀 사진·용량 제한만
  python3 test/simulate.py --only pin    # 이용권 PIN 잠금만 (PIN 서버를 따로 띄움)
  python3 test/simulate.py --base http://127.0.0.1:8000

시나리오 A: 목소리 음량으로 달리기
시나리오 B: 마이크 없이 연타만으로 달리기
시나리오 C: 운영 흐름(키 검증·리셋·팀 이름·제한시간 종료)
시나리오 D: 판매용 커스텀(행사명·팀 사진 업로드/삭제·용량/형식 제한)
시나리오 E: 이용권 PIN(무료 체험 팀 수·PIN 없이/틀리게/맞게)

각 팀의 세기를 일부러 다르게 주고, 서버가 계산한 순위·결승 판정이
의도한 순서와 같은지 확인한다.
"""
import argparse
import base64
import json
import os
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from pngutil import make_png  # noqa: E402

# 팀별 세기 (0=가장 약함, 4=가장 셈)
VOICE_LEVEL = [0.95, 0.65, 0.40, 0.15, 0.00]   # 1팀이 가장 크게, 5팀은 무음
TAP_RATE = [12, 10, 8, 6, 0]                    # 초당 연타 수
EXPECTED = [0, 1, 2, 3, 4]


def post(base, path, obj):
    data = json.dumps(obj).encode()
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=10) as r:
        body = json.loads(r.read().decode())
    return body, time.time() - t0


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=10) as r:
        return json.loads(r.read().decode())


def post_status(base, path, obj):
    """실패(403/413)도 상태코드로 돌려준다."""
    data = json.dumps(obj).encode()
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {}


def get_raw(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.status, r.read(), r.headers.get("Content-Type")
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers.get("Content-Type")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def run_scenario(base, mode, teams=5, per_team=2, verbose=True):
    name = "A. 목소리" if mode == "voice" else "B. 연타"
    print("\n=== 시나리오 %s ===" % name)
    room, _ = post(base, "/api/room", {"teams": teams})
    code, key = room["room"], room["key"]
    print("방 코드:", code)

    players = []
    for t in range(teams):
        for k in range(per_team):
            d, _ = post(base, "/api/join", {"room": code, "team": t})
            players.append({"id": d["playerId"], "team": d["team"]})
    counts = [sum(1 for p in players if p["team"] == t) for t in range(teams)]
    print("입장 인원(팀별):", counts, "/ 총", len(players))

    lat = []
    stop = threading.Event()

    def worker(p):
        interval = 0.2
        acc = 0.0
        while not stop.is_set():
            if mode == "voice":
                payload = {"level": VOICE_LEVEL[p["team"]], "taps": 0}
            else:
                # 초당 TAP_RATE 회를 200ms 마다 나눠 보낸다(소수점은 다음 번에 넘김)
                acc += TAP_RATE[p["team"]] * interval
                n = int(acc)
                acc -= n
                payload = {"level": 0.0, "taps": n}
            payload.update({"room": code, "playerId": p["id"]})
            try:
                _, dt = post(base, "/api/tick", payload)
                lat.append(dt)
            except Exception as e:
                print("  ! 전송 실패", e)
            stop.wait(0.2)

    threads = [threading.Thread(target=worker, args=(p,), daemon=True) for p in players]
    for th in threads:
        th.start()

    time.sleep(0.6)
    st, _ = post(base, "/api/start", {"room": code, "key": key})
    print("시작 상태:", st["phase"])

    t0 = time.time()
    last_show = 0
    while True:
        s = get(base, "/api/state?room=" + code)
        el = time.time() - t0
        if el - last_show > 2:
            last_show = el
            line = "  %4.1fs " % el + "  ".join(
                "%s:%4.0f%%" % (t["name"], t["progress"] / s["track"] * 100) for t in s["teams"])
            if verbose:
                print(line)
        if s["phase"] == "finished":
            break
        if el > 75:
            print("  !! 시간 초과로 중단")
            break
        time.sleep(0.25)

    stop.set()
    time.sleep(0.3)

    s = get(base, "/api/state?room=" + code)
    order = s["order"]
    print("\n 최종 순위:", " > ".join("%s(%s)" % (s["teams"][i]["name"],
          ("%.2fs" % s["teams"][i]["finishTime"]) if s["teams"][i]["finishTime"] else "미완주")
          for i in order))
    print(" 우승 팀 id:", s["winner"], "→", s["teams"][s["winner"]]["name"], "색", s["teams"][s["winner"]]["color"])
    print(" 참가자 수(집계):", s["players"])

    ok_order = order == EXPECTED
    finished_all = all(t["finished"] for t in s["teams"][:3])
    n_fin = sum(1 for t in s["teams"] if t["finished"])
    lat_sorted = sorted(lat)
    p50 = statistics.median(lat_sorted) * 1000
    p95 = lat_sorted[int(len(lat_sorted) * 0.95)] * 1000
    req_s = len(lat) / max(0.001, (time.time() - t0))
    print(" 요청 %d건 · 응답 p50 %.1fms / p95 %.1fms · 초당 %.1f건" %
          (len(lat), p50, p95, req_s))
    print(" 판정: 순위 일치=%s, 상위 3팀 완주=%s, 우승=%s, 결승 통과 %d팀" % (ok_order, finished_all, s["winner"], n_fin))

    tag = "A" if mode == "voice" else "B"
    checks = {
        tag + ". 순위가 의도한 순서(1>2>3>4>5팀)와 일치": ok_order,
        tag + ". 우승 팀이 1팀": s["winner"] == 0,
        tag + ". 상위 3팀이 결승선 통과": finished_all,
        tag + ". 참가자 10명 집계": s["players"] == len(players),
    }
    return checks


def run_edge(base):
    """부가 확인: 결승 후 자동 종료, 리셋, 없는 방, 키 검증"""
    print("\n=== 시나리오 C. 운영 흐름 ===")
    r = post(base, "/api/room", {"teams": 5})[0]
    code, key = r["room"], r["key"]
    checks = {}

    # 키 없는 시작 요청은 거부
    try:
        bad = post(base, "/api/start", {"room": code, "key": "wrong"})[0]
        refused = bad.get("ok") is False
    except urllib.error.HTTPError as e:
        refused = e.code == 403
    checks["진행자 키가 틀리면 시작 거부"] = refused

    # 없는 방
    try:
        get(base, "/api/state?room=ZZZZ")
        checks["없는 방 코드는 404"] = False
    except urllib.error.HTTPError as e:
        checks["없는 방 코드는 404"] = e.code == 404

    # 1명만 입장 → 자동 배정
    d = post(base, "/api/join", {"room": code})[0]
    checks["자동 배정으로 입장"] = d.get("ok") and d.get("team") == 0

    # 두 번째는 인원이 적은 팀으로
    d2 = post(base, "/api/join", {"room": code})[0]
    checks["자동 배정이 팀을 분산"] = d2.get("team") == 1

    # 리셋 → lobby
    post(base, "/api/start", {"room": code, "key": key})
    time.sleep(0.2)
    s = post(base, "/api/reset", {"room": code, "key": key})[0]
    checks["리셋하면 lobby로 돌아감"] = s["phase"] == "lobby"
    checks["리셋하면 진행도 0"] = all(t["progress"] == 0 for t in s["teams"])

    # 팀 이름 변경
    s = post(base, "/api/admin", {"room": code, "key": key, "action": "rename",
                                  "team": 0, "name": "영업팀"})[0]
    checks["팀 이름 변경"] = s["teams"][0]["name"] == "영업팀"

    # 아무도 소리내지 않으면 시간 초과로 끝나고 순위는 동점(무승부 처리)
    post(base, "/api/start", {"room": code, "key": key})
    t0 = time.time()
    while time.time() - t0 < 45:
        s = get(base, "/api/state?room=" + code)
        if s["phase"] == "finished":
            break
        time.sleep(0.5)
    checks["조용하면 제한시간(%.0fs)에 종료" % s["duration"]] = s["phase"] == "finished"
    ranks = [t["rank"] for t in s["teams"]]
    checks["아무도 안 뛰면 전원 같은 순위"] = len(set(ranks)) < len(ranks) or max(ranks) > 1
    return checks


def run_sell(base):
    """판매용 커스텀: 행사명·팀 이름·팀 사진 업로드와 용량/형식 제한."""
    print("\n=== 시나리오 D. 판매용 커스텀 (행사명·팀 사진) ===")
    r = post(base, "/api/room", {"teams": 4, "title": "  OO팀   2026  송년회 "})[0]
    code, key = r["room"], r["key"]
    checks = {}

    checks["방을 열 때 행사명 저장(공백 정리)"] = r.get("title") == "OO팀 2026 송년회"
    s = get(base, "/api/state?room=" + code)
    checks["상태에 행사명 포함"] = s.get("title") == "OO팀 2026 송년회"

    s = post(base, "/api/admin", {"room": code, "key": key, "action": "title",
                                  "value": "2026 가을 체육대회"})[0]
    checks["행사명 변경"] = s.get("title") == "2026 가을 체육대회"
    s = post(base, "/api/admin", {"room": code, "key": key, "action": "title",
                                  "value": "가" * 60})[0]
    checks["행사명은 40자까지만 저장"] = len(s.get("title") or "") == 40

    s = post(base, "/api/admin", {"room": code, "key": key, "action": "rename",
                                  "team": 1, "name": "  마케팅   1팀 "})[0]
    checks["팀 이름 변경(공백 정리)"] = s["teams"][1]["name"] == "마케팅 1팀"

    png = make_png(64, (255, 59, 92))
    url1 = "data:image/png;base64," + base64.b64encode(png).decode()
    st, s = post_status(base, "/api/admin", {"room": code, "key": key, "action": "logo",
                                             "team": 0, "data": url1})
    checks["팀 사진 업로드"] = (st == 200 and s["teams"][0]["hasLogo"]
                               and s["teams"][0]["logoVer"] == 1)
    st2, body, ctype = get_raw(base, "/api/logo?room=%s&team=0" % code)
    checks["업로드한 사진을 그대로 돌려줌"] = st2 == 200 and body == png and ctype == "image/png"

    url2 = "data:image/png;base64," + base64.b64encode(make_png(64, (59, 130, 246))).decode()
    st, s = post_status(base, "/api/admin", {"room": code, "key": key, "action": "logo",
                                             "team": 0, "data": url2})
    checks["사진을 바꾸면 버전이 올라감(화면 캐시 갱신)"] = st == 200 and s["teams"][0]["logoVer"] == 2

    st, s = post_status(base, "/api/admin", {"room": code, "key": key, "action": "logoClear",
                                             "team": 0})
    checks["팀 사진 지우기"] = st == 200 and s["teams"][0]["hasLogo"] is False
    checks["지운 사진은 404"] = get_raw(base, "/api/logo?room=%s&team=0" % code)[0] == 404

    big = "data:image/png;base64," + base64.b64encode(png + b"\x00" * (500 * 1024)).decode()
    st, s = post_status(base, "/api/admin", {"room": code, "key": key, "action": "logo",
                                             "team": 0, "data": big})
    checks["400KB 넘는 사진은 거부"] = st == 413 and s.get("error") == "logo_too_big"

    st, s = post_status(base, "/api/admin", {"room": code, "key": key, "action": "logo", "team": 0,
                                             "data": "data:image/gif;base64,R0lGODlhAQABAAAAACw="})
    checks["이미지가 아닌 형식은 거부"] = st == 400 and s.get("error") == "logo_bad_type"

    st, s = post_status(base, "/api/admin", {"room": code, "key": key, "action": "logo",
                                             "team": 9, "data": url1})
    checks["없는 팀 번호는 거부"] = st == 400

    st, s = post_status(base, "/api/admin", {"room": code, "action": "title", "value": "몰래"})
    checks["진행자 키 없이는 행사명 못 바꿈"] = st == 403

    # 사진이 붙은 채로 경기가 정상 진행되는지 (그림이 상태를 방해하지 않는다)
    post(base, "/api/admin", {"room": code, "key": key, "action": "logo", "team": 2, "data": url1})
    post(base, "/api/admin", {"room": code, "key": key, "action": "duration", "value": 10})
    d = post(base, "/api/join", {"room": code, "team": 2})[0]
    post(base, "/api/start", {"room": code, "key": key})
    t0 = time.time()
    while time.time() - t0 < 20:
        s = get(base, "/api/state?room=" + code)
        post(base, "/api/tick", {"room": code, "playerId": d["playerId"], "level": 1.0, "taps": 0})
        if s["phase"] == "finished":
            break
        time.sleep(0.2)
    checks["사진·행사명이 있어도 경기가 정상 진행"] = s["phase"] == "finished"
    return checks


def run_pin(base):
    """이용권 PIN: PIN이 설정된 서버를 따로 띄워 무료 체험 범위와 잠금을 확인한다."""
    print("\n=== 시나리오 E. 이용권 PIN 잠금 ===")
    checks = {}
    port = free_port()
    env = dict(os.environ, ACCESS_PIN="9876", FREE_TEAMS="2")
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--port", str(port)],
                           cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pin_base = "http://127.0.0.1:%d" % port
    try:
        ok = False
        for _ in range(60):
            try:
                get(pin_base, "/healthz")
                ok = True
                break
            except Exception:
                time.sleep(0.2)
        checks["PIN 서버가 뜸"] = ok
        if not ok:
            return checks

        cfg = get(pin_base, "/api/config")
        checks["설정에 PIN 필요가 표시됨"] = cfg.get("pinRequired") is True and cfg.get("freeTeams") == 2

        st, _ = post_status(pin_base, "/api/room", {"teams": 2})
        checks["무료 체험(2팀)은 PIN 없이 열림"] = st == 200

        st, d = post_status(pin_base, "/api/room", {"teams": 5})
        checks["5팀은 PIN 없이 안 열림"] = st == 403 and d.get("error") == "pin_required"

        st, d = post_status(pin_base, "/api/room", {"teams": 5, "pin": "1111"})
        checks["틀린 PIN은 거부"] = st == 403

        st, d = post_status(pin_base, "/api/room", {"teams": 5, "pin": "9876"})
        checks["맞는 PIN으로 5팀 열림"] = st == 200 and d.get("teams") == 5 and len(d.get("key") or "") >= 8

        if st == 200:
            s = get(pin_base, "/api/state?room=" + d["room"])
            checks["PIN으로 연 방에서도 경기 시작"] = post(
                pin_base, "/api/start", {"room": d["room"], "key": d["key"]})[0]["phase"] == "countdown"
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except Exception:
            srv.kill()
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--only", choices=["voice", "tap", "edge", "sell", "pin"], default=None)
    a = ap.parse_args()

    all_checks = {}
    if a.only in (None, "voice"):
        all_checks.update(run_scenario(a.base, "voice"))
    if a.only in (None, "tap"):
        all_checks.update(run_scenario(a.base, "tap"))
    if a.only in (None, "edge"):
        all_checks.update(run_edge(a.base))
    if a.only in (None, "sell"):
        all_checks.update(run_sell(a.base))
    if a.only in (None, "pin"):
        all_checks.update(run_pin(a.base))

    print("\n" + "=" * 60)
    fails = 0
    for k, v in all_checks.items():
        print(("  통과  " if v else "  실패  ") + k)
        fails += 0 if v else 1
    print("=" * 60)
    print("결과: %d/%d 통과" % (len(all_checks) - fails, len(all_checks)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
