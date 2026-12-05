#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""보고용 화면 캡처 (행사명·팀 사진·팀 이름을 실제처럼 넣고 레이스 장면을 담는다).

  python3 test/preview.py

미리보기는 3D 해상도를 낮추지 않도록 진행자 화면을 ?hq=1 로 연다.
팀 사진은 이 스크립트가 브라우저 캔버스로 그려 넣는다(외부 이미지 파일 없음).
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "preview")
PORT = 8771
BASE = "http://127.0.0.1:%d" % PORT
TITLE = "OO팀 2026 송년회"
NAMES = ["영업팀", "개발팀", "총무팀", "마케팅", "디자인"]
# (이모지, 배경색) — 실제 행사에서는 얼굴 사진·회사 로고를 올린다
LOGOS = [("🐯", "#ff3b5c"), ("🦅", "#3b82f6"), ("🐬", "#22c55e"), ("🐺", "#facc15"), ("🐱", "#a855f7")]

from playwright.sync_api import sync_playwright


def api(path, obj=None):
    data = json.dumps(obj).encode() if obj is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def shot(page, name, tries=6, quality=90):
    path = os.path.join(OUT, name)
    for i in range(tries):
        try:
            page.screenshot(path=path, type="jpeg", quality=quality, timeout=20000)
            return path
        except Exception as e:  # noqa: BLE001
            print("  스크린샷 재시도", name, str(e)[:60])
            time.sleep(0.8 + i * 0.5)
    return None


def make_logo(page, emoji, color, size=256):
    """브라우저 캔버스로 동그란 팀 사진을 그려 data URL로 받는다."""
    return page.evaluate(
        """([emoji, color, size]) => {
             const c = document.createElement('canvas');
             c.width = c.height = size;
             const g = c.getContext('2d');
             g.fillStyle = color;
             g.fillRect(0, 0, size, size);
             g.font = Math.round(size * 0.66) + 'px "Noto Color Emoji", "Apple Color Emoji", serif';
             g.textAlign = 'center';
             g.textBaseline = 'middle';
             g.fillText(emoji, size / 2, size * 0.55);
             return c.toDataURL('image/png');
           }""", [emoji, color, size])


def main():
    os.makedirs(OUT, exist_ok=True)
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--port", str(PORT)],
                           cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            urllib.request.urlopen(BASE + "/healthz", timeout=1)
            break
        except Exception:
            time.sleep(0.2)
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(args=["--use-fake-ui-for-media-stream",
                                          "--use-fake-device-for-media-stream",
                                          "--autoplay-policy=no-user-gesture-required",
                                          "--font-render-hinting=none"])
            room = api("/api/room", {"teams": 5, "title": TITLE})
            code, key = room["room"], room["key"]
            for i, n in enumerate(NAMES):
                api("/api/admin", {"room": code, "key": key, "action": "rename", "team": i, "name": n})
            api("/api/admin", {"room": code, "key": key, "action": "duration", "value": 26})

            # 진행자 (3D 고해상도)
            hctx = br.new_context(viewport={"width": 1600, "height": 900})
            host = hctx.new_page()
            host.goto(BASE + "/host?room=%s&k=%s&hq=1" % (code, key))
            host.wait_for_selector(".lane")
            host.wait_for_function("window.RACE3D && window.RACE3D.ready", timeout=20000)

            # 팀 사진(얼굴) 5장 — 실제 화면의 '＋' 버튼으로 넣는 것과 같은 API
            for i, (emoji, color) in enumerate(LOGOS):
                url = make_logo(host, emoji, color)
                api("/api/admin", {"room": code, "key": key, "action": "logo", "team": i, "data": url})
            host.wait_for_function("window.RACE3D.stats().badges.every(b => b === 'logo')", timeout=20000)
            host.wait_for_timeout(600)

            # 참가자 10명 (팀별 2명) - 1명만 화면, 나머지는 API로 소리 흉내
            players = []
            lv = [0.95, 0.85, 0.7, 0.55, 0.4]
            for t in range(5):
                for k in range(1 if t == 0 else 2):   # 브라우저 참가자가 1팀에 한 명 더 들어간다
                    d = api("/api/join", {"room": code, "team": t})
                    players.append((d["playerId"], t))

            pctx = br.new_context(viewport={"width": 390, "height": 844}, is_mobile=True,
                                  has_touch=True, device_scale_factor=3)
            pg = pctx.new_page()
            pg.goto(BASE + "/play?room=" + code)
            pg.wait_for_selector(".team-btn")
            pg.wait_for_timeout(500)
            pg.bring_to_front()
            shot(pg, "4-참가자-팀선택.jpg")
            pg.locator(".team-btn").nth(0).click()
            pg.wait_for_selector("#raceScreen:not(.hidden)")
            pg.wait_for_timeout(900)

            host.wait_for_timeout(1200)
            host.bring_to_front()
            shot(host, "1-진행자-대기.jpg")

            stop = threading.Event()

            def work(pid, team):
                while not stop.is_set():
                    try:
                        api("/api/tick", {"room": code, "playerId": pid, "level": lv[team], "taps": 0})
                    except Exception:
                        pass
                    stop.wait(0.2)

            ts = [threading.Thread(target=work, args=p, daemon=True) for p in players]
            [t.start() for t in ts]
            time.sleep(0.4)
            api("/api/start", {"room": code, "key": key})
            host.wait_for_timeout(1400)
            host.bring_to_front()
            shot(host, "2-진행자-카운트다운.jpg")
            host.wait_for_timeout(9000)
            host.bring_to_front()
            shot(host, "3-진행자-레이스.jpg")
            pg.bring_to_front()
            shot(pg, "5-참가자-레이스.jpg")
            host.wait_for_selector(".winner", timeout=60000)
            host.wait_for_timeout(1500)
            host.bring_to_front()
            shot(host, "6-진행자-우승.jpg")
            stop.set()
            br.close()
    finally:
        srv.terminate()
    print("saved:", sorted(os.listdir(OUT)))


if __name__ == "__main__":
    main()
