#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
실제 브라우저(Chromium)로 진행자 화면 + 참가자 화면을 띄워 확인하는 테스트.
서버를 이 스크립트가 직접 띄우고 끝나면 내린다.

  python3 test/browser_test.py

확인 항목
 1. 진행자 화면: 점수판 5칸, QR 그려짐, 시작/카운트다운/우승 오버레이
 2. 참가자 화면(390px 폭): 레이아웃 넘침 없음, 팀 선택 → 입장, 마이크 권한(grant) 동작
 3. 연타(키보드) 로 진행도가 실제로 오르는지
 4. 3D 경기장: WebGL 캔버스가 실제로 그려지는지, 말이 전진하는지, 다리 관절이 움직이는지,
    말이 화면 밖으로 나가지 않는지, fps
 5. 효과음: 시작 클릭으로 AudioContext가 깨어나는지, 카운트다운/말발굽/팡파레가 울리는지, 음소거 토글
 6. 판매용 커스텀: 행사 이름 변경(상단·3D 현수막), 팀 사진 업로드 → 참가 현황 썸네일·팀 버튼·3D 배지,
    사진 지우기, 이용권 PIN(무료 체험 2팀/PIN 없이·틀리게·맞게)
 7. 페이지 자바스크립트 오류 없음
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SHOTS = os.path.join(HERE, "screens")
PORT = 8765
BASE = "http://127.0.0.1:%d" % PORT
sys.path.insert(0, HERE)
from pngutil import make_png  # noqa: E402

from playwright.sync_api import sync_playwright

results = []
console_errors = []

def shot(page, path, tries=6):
    """소프트웨어 렌더(테스트 환경)에서는 스크린샷이 일시적으로 실패할 수 있어 재시도한다."""
    last = None
    for i in range(tries):
        try:
            page.screenshot(path=path, timeout=15000)
            return True
        except Exception as e:   # noqa: BLE001
            last = e
            time.sleep(0.6 + i * 0.4)
    print("  (스크린샷 실패)", path, str(last)[:80])
    return False



def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  통과  " if ok else "  실패  ") + name + (("   [" + str(detail) + "]") if detail else ""))


def api(path, obj=None):
    data = json.dumps(obj).encode() if obj is not None else None
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def wait_server():
    return wait_server_at(BASE)


def wait_server_at(base):
    for _ in range(60):
        try:
            urllib.request.urlopen(base + "/healthz", timeout=1).read()
            return True
        except Exception:
            time.sleep(0.2)
    return False


def start_server(port, env_extra=None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--port", str(port)],
                            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def main():
    os.makedirs(SHOTS, exist_ok=True)
    server = start_server(PORT)
    pin_server = None
    if not wait_server():
        print("서버가 뜨지 않음")
        server.kill()
        return 1

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                "--autoplay-policy=no-user-gesture-required",
            ])
            # 첫 화면에서 실제로 경기를 여는 흐름
            home = browser.new_context(viewport={"width": 1280, "height": 800})
            hp = home.new_page()
            hp.on("pageerror", lambda e: console_errors.append("HOME pageerror: " + str(e)))
            hp.goto(BASE + "/")
            hp.wait_for_timeout(500)
            shot(hp, os.path.join(SHOTS, "0_home.png"))
            hp.click("#createBtn")
            hp.wait_for_url("**/host?room=*", timeout=8000)
            check("첫 화면에서 경기 열기 → 진행자 화면", "/host?room=" in hp.url, hp.url.split("/")[-1])
            home.close()

            room = api("/api/room", {"teams": 5})
            code, key = room["room"], room["key"]
            api("/api/admin", {"room": code, "key": key, "action": "duration", "value": 14})
            print("방:", code)

            # ---------------- 진행자 화면 ----------------
            hctx = browser.new_context(viewport={"width": 1600, "height": 900})
            host = hctx.new_page()
            host.on("console", lambda m: console_errors.append("HOST " + m.type + ": " + m.text)
                    if m.type == "error" else None)
            host.on("pageerror", lambda e: console_errors.append("HOST pageerror: " + str(e)))
            host.goto(BASE + "/host?room=%s&k=%s" % (code, key))
            host.wait_for_selector(".lane", timeout=8000)
            host.wait_for_timeout(800)
            check("진행자 화면 레인 5개", host.locator(".lane").count() == 5,
                  host.locator(".lane").count())
            check("방 코드 표시", host.inner_text("#code") == code, host.inner_text("#code"))
            qr_el = host.locator("#qr canvas, #qr img").count()
            check("QR 코드 렌더", qr_el > 0 and host.locator("#qr").bounding_box()["width"] > 120,
                  host.locator("#qr").bounding_box())
            check("localhost 안내 표시", not host.locator("#qrNote").is_hidden())
            check("점수판 이름 편집칸 5개", host.locator(".lane-name[contenteditable='true']").count() == 5,
                  host.locator(".lane-name[contenteditable='true']").count())
            host.wait_for_function("window.RaceAudio && window.RaceAudio.state", timeout=8000)
            check("시작 전에는 오디오 꺼져 있음", host.evaluate("window.RaceAudio.state") == "none",
                  host.evaluate("window.RaceAudio.state"))

            # ---------- 3D 경기장 ----------
            host.wait_for_function("window.RACE3D && window.RACE3D.ready", timeout=15000)
            r3 = host.evaluate("window.RACE3D.stats()")
            gl_box = host.locator("#gl").bounding_box()
            check("3D 캔버스 크기", gl_box and gl_box["width"] > 400 and gl_box["height"] > 250, gl_box)
            check("WebGL 렌더러 살아 있음", r3["webgl"] == 1, "draw calls %s · 삼각형 %s · pixelRatio %s" %
                  (r3["calls"], r3["triangles"], r3["pixelRatio"]))
            check("3D 말 5마리 생성", r3["horses"] == 5, r3["horses"])
            check("소프트웨어 렌더 안내 숨김", host.locator("#sceneNote").is_hidden())

            # ---------- 판매용 커스텀 1: 행사 이름 ----------
            host.fill("#eventTitle", "OO팀 2026 송년회")
            host.press("#eventTitle", "Enter")
            host.wait_for_timeout(800)
            st0 = api("/api/state?room=" + code)
            check("진행자 화면에서 행사 이름 바꿈", st0.get("title") == "OO팀 2026 송년회", st0.get("title"))
            check("행사 이름이 상단에 표시", host.inner_text("#eventTitle") == "OO팀 2026 송년회",
                  host.inner_text("#eventTitle"))
            try:
                host.wait_for_function("window.RACE3D.stats().title === 'OO팀 2026 송년회'", timeout=8000)
            except Exception:
                pass
            check("3D 결승 현수막에 행사 이름",
                  host.evaluate("window.RACE3D.stats().title") == "OO팀 2026 송년회",
                  host.evaluate("window.RACE3D.stats().title"))

            # ---------- 판매용 커스텀 2: 팀 사진(얼굴·로고) ----------
            logo_path = os.path.join(SHOTS, "_upload_logo.png")
            with open(logo_path, "wb") as f:
                f.write(make_png(96, (255, 59, 92), checker=True))
            host.set_input_files(".team-line[data-team='0'] input.logo-file", logo_path)
            try:
                host.wait_for_function(
                    "window.RACE_STATE && window.RACE_STATE.teams[0].hasLogo === true", timeout=10000)
            except Exception:
                pass
            st0 = api("/api/state?room=" + code)
            check("팀 사진 업로드(서버 반영)",
                  bool(st0["teams"][0]["hasLogo"]) and st0["teams"][0]["logoVer"] >= 1,
                  st0["teams"][0])
            check("참가 현황에 사진 썸네일",
                  host.get_attribute(".team-line[data-team='0'] .logo-btn img", "src") is not None,
                  host.get_attribute(".team-line[data-team='0'] .logo-btn img", "src"))
            try:
                host.wait_for_function("window.RACE3D.stats().badges[0] === 'logo'", timeout=10000)
            except Exception:
                pass
            badges = host.evaluate("window.RACE3D.stats().badges")
            check("3D 말 위 배지가 올린 사진으로 바뀜", badges[0] == "logo", badges)
            check("사진 없는 팀은 이름 첫 글자 배지", badges[1] == "letter", badges)

            # 참가자 팀 선택에도 사진이 보이는지
            pctx0 = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            pp0 = pctx0.new_page()
            pp0.goto(BASE + "/play?room=" + code)
            pp0.wait_for_selector(".team-btn")
            pp0.wait_for_timeout(500)
            check("참가자 팀 버튼에 사진", pp0.locator(".team-btn img.tlogo").count() == 1,
                  pp0.locator(".team-btn img.tlogo").count())
            shot(pp0, os.path.join(SHOTS, "1b_player_teamlogo.png"))
            pctx0.close()

            shot(host, os.path.join(SHOTS, "1_host_lobby.png"))

            # ---------------- 참가자 화면 (390px) ----------------
            players = []
            for idx, team in enumerate([0, 0, 1, 1, 2, 3, 4, 4]):
                ctx = browser.new_context(viewport={"width": 390, "height": 844},
                                          is_mobile=True, has_touch=True,
                                          device_scale_factor=3,
                                          user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                                                     "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
                pg = ctx.new_page()
                pg.on("console", lambda m, i=idx: console_errors.append("P%d %s: %s" % (i, m.type, m.text))
                      if m.type == "error" else None)
                pg.on("pageerror", lambda e, i=idx: console_errors.append("P%d pageerror: %s" % (i, e)))
                pg.goto(BASE + "/play?room=" + code)
                pg.wait_for_selector(".team-btn", timeout=8000)
                if idx == 0:
                    shot(pg, os.path.join(SHOTS, "0b_player_join.png"))
                btns = pg.locator(".team-btn")
                btns.nth(team).click()
                pg.wait_for_selector("#raceScreen:not(.hidden)", timeout=5000)
                players.append({"page": pg, "ctx": ctx, "team": team})

            p0 = players[0]["page"]
            p0.wait_for_timeout(1200)
            check("참가자 8명 서버 집계", api("/api/state?room=" + code)["players"] == 8,
                  api("/api/state?room=" + code)["players"])
            check("팀별 인원 2칸 확인",
                  [t["members"] for t in api("/api/state?room=" + code)["teams"]] == [2, 2, 1, 1, 2],
                  [t["members"] for t in api("/api/state?room=" + code)["teams"]])

            # 390px 레이아웃
            ov = p0.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, "
                             "sh: document.documentElement.scrollHeight, ih: window.innerHeight})")
            check("390px 가로 넘침 없음", ov["sw"] <= ov["iw"] + 1, ov)
            tapbox = p0.locator("#tapBtn").bounding_box()
            check("연타 버튼이 화면 안에 있음", tapbox and tapbox["y"] + tapbox["height"] <= ov["ih"] + 1,
                  tapbox)
            check("진행 바 2줄(팀/목소리) 표시", p0.locator(".prog-row").count() == 2)
            shot(p0, os.path.join(SHOTS, "2_player_joined.png"))

            # 작은 폰(360x640)에서도 깨지지 않는지
            small = players[-1]["page"]
            small.set_viewport_size({"width": 360, "height": 640})
            small.wait_for_timeout(400)
            ov2 = small.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, "
                                "sh: document.documentElement.scrollHeight, ih: window.innerHeight})")
            check("360px 가로 넘침 없음", ov2["sw"] <= ov2["iw"] + 1, ov2)
            check("360px 에서 연타 버튼 보임",
                  small.locator("#tapBtn").bounding_box()["y"] + small.locator("#tapBtn").bounding_box()["height"] <= ov2["sh"] + 1,
                  ov2)
            shot(small, os.path.join(SHOTS, "2b_player_360.png"))
            small.set_viewport_size({"width": 390, "height": 844})

            # 새로고침해도 같은 팀으로 복귀
            before = api("/api/state?room=" + code)["players"]
            p0.reload()
            p0.wait_for_selector("#raceScreen:not(.hidden)", timeout=6000)
            check("새로고침 후 자동으로 경기 화면 복귀", True)
            check("새로고침 후 인원이 늘지 않음", api("/api/state?room=" + code)["players"] == before,
                  api("/api/state?room=" + code)["players"])

            # 마이크 (가짜 장치)
            mic_on = p0.evaluate("window.micOn === true || (typeof micOn !== 'undefined' && micOn === true)")
            check("마이크 스트림 열림(가짜 장치)", mic_on, p0.inner_text("#micSt"))
            p0.wait_for_timeout(2500)
            lvl = p0.evaluate("(typeof micLevel !== 'undefined') ? micLevel : -1")
            mx = p0.evaluate("window.__maxLevel || 0")
            fl = p0.evaluate("window.__floorDb")
            check("마이크 음량이 잡힘(가짜 장치 톤)", mx > 0.05, "max %.2f / 현재 %.2f / 바닥 %.0fdB" % (mx, lvl, fl or 0))

            # (오디오는 화면을 처음 누르는 순간 깨어난다 — 위에서 이미 확인)

            # ---------------- 경기 ----------------
            host.click("#startBtn")
            try:
                host.wait_for_selector("#overlay:not(.hidden)", timeout=4000)
            except Exception:
                pass
            check("카운트다운 표시", not host.locator("#overlay").is_hidden(),
                  host.inner_text("#overlay")[:12])
            shot(host, os.path.join(SHOTS, "3_host_countdown.png"))

            check("시작 클릭으로 오디오 깨어남", host.evaluate("window.RaceAudio.state") == "running",
                  host.evaluate("window.RaceAudio.state"))
            host.wait_for_timeout(1200)
            ac = host.evaluate("window.RaceAudio.count")
            check("카운트다운 비프가 울림", ac["beeps"] >= 1, ac)

            host.wait_for_timeout(2800)
            st = api("/api/state?room=" + code)
            check("경기 진행(racing)", st["phase"] == "racing", st["phase"])
            shot(host, os.path.join(SHOTS, "4_host_racing.png"))

            # 3팀(사람 1명)은 연타만, 나머지는 마이크(가짜 장치) 소리
            tapper = players[4]["page"]  # team 2
            tapper.focus("#tapBtn")
            for _ in range(40):
                tapper.keyboard.press(" ")
                time.sleep(0.02)
            host.wait_for_timeout(1200)
            st = api("/api/state?room=" + code)
            p2 = st["teams"][2]["progress"]
            check("연타로 말이 전진", p2 > 1.0, "3팀 %.1fm" % p2)

            # ---------- 3D: 말이 실제로 달리는지 ----------
            a = host.evaluate("window.RACE3D.stats()")
            host.wait_for_timeout(700)
            b = host.evaluate("window.RACE3D.stats()")
            moved = [round(b["positions"][i] - a["positions"][i], 2) for i in range(len(a["positions"]))]
            check("3D 말 위치가 전진", all(m > 0.2 for m in moved), moved)
            # 갤럽 주기가 빨라 순간값 두 개를 비교하면 우연히 비슷할 수 있어 여러 번 찍어 변화폭을 본다
            samples = [a["legs"][0], b["legs"][0]]
            for _ in range(5):
                host.wait_for_timeout(140)
                samples.append(host.evaluate("window.RACE3D.stats().legs[0]"))
            leg_delta = max(max(s_[i] for s_ in samples) - min(s_[i] for s_ in samples)
                            for i in range(len(samples[0])))
            check("다리 관절이 굽이침(각도 변화)", leg_delta > 0.15, "각도 변화폭 %.2f rad" % leg_delta)
            on_screen = all(0 <= p[0] <= 1000 for p in b["screen"])
            check("말 5마리가 모두 화면 안", on_screen, [p[0] for p in b["screen"]])
            check("말발굽 소리 발생", host.evaluate("window.RaceAudio.count.hoofs") > 0,
                  host.evaluate("window.RaceAudio.count.hoofs"))
            check("3D 프레임이 계속 돎", b["fps"] > 0, "fps %.1f (소프트웨어 렌더)" % b["fps"])

            shot(p0, os.path.join(SHOTS, "5_player_racing.png"))

            # 결승/우승 오버레이
            host.wait_for_selector(".winner", timeout=35000)
            st = api("/api/state?room=" + code)
            check("경기 종료 판정", st["phase"] == "finished", st["phase"])
            check("우승 팀 존재", st["winner"] is not None, st["teams"][st["winner"]]["name"])
            host.wait_for_timeout(900)
            shot(host, os.path.join(SHOTS, "6_host_winner.png"))
            check("참가자 화면에 결과 표시", not p0.locator("#overlay").is_hidden(),
                  p0.inner_text("#overlay")[:20].replace("\n", " "))
            shot(p0, os.path.join(SHOTS, "6b_player_result.png"))

            # 팡파레
            check("우승 팡파레가 울림", host.evaluate("window.RaceAudio.count.fanfares") >= 1,
                  host.evaluate("window.RaceAudio.count"))

            # 파일 크기 줄이기용 추가 캡쳐(1280x720 발표 해상도)
            host.set_viewport_size({"width": 1280, "height": 720})
            host.wait_for_timeout(600)
            ovh = host.evaluate("({sw: document.documentElement.scrollWidth, iw: window.innerWidth, "
                                "sh: document.documentElement.scrollHeight, ih: window.innerHeight})")
            check("1280x720 진행자 화면 넘침 없음",
                  ovh["sw"] <= ovh["iw"] + 1 and ovh["sh"] <= ovh["ih"] + 1, ovh)
            shot(host, os.path.join(SHOTS, "7_host_1280.png"))

            # ---------------- 리셋 ----------------
            host.click("#ovClose")
            host.wait_for_timeout(300)
            check("우승 화면 닫기", host.locator("#overlay").is_hidden())

            # 음소거 토글 (오버레이가 닫힌 뒤에 눌러야 버튼이 가려지지 않는다)
            host.click("#muteBtn")
            host.wait_for_timeout(250)
            check("음소거 토글 켜짐", host.get_attribute("#muteBtn", "aria-pressed") == "true" and
                  host.evaluate("window.RaceAudio.muted") is True, host.inner_text("#muteBtn"))
            host.click("#muteBtn")
            host.wait_for_timeout(250)
            check("음소거 토글 꺼짐", host.get_attribute("#muteBtn", "aria-pressed") == "false" and
                  host.evaluate("window.RaceAudio.muted") is False, host.inner_text("#muteBtn"))
            host.click("#resetBtn")
            host.wait_for_timeout(500)
            st = api("/api/state?room=" + code)
            check("리셋 후 lobby", st["phase"] == "lobby", st["phase"])
            check("리셋 후 진행도 0", all(t["progress"] == 0 for t in st["teams"]))

            # 팀 사진 지우기 → 3D 배지도 글자로 돌아오는지
            host.click(".team-line[data-team='0'] .logo-x")
            try:
                host.wait_for_function("window.RACE3D.stats().badges[0] === 'letter'", timeout=10000)
            except Exception:
                pass
            st = api("/api/state?room=" + code)
            check("팀 사진 지우기", st["teams"][0]["hasLogo"] is False, st["teams"][0])
            check("지운 뒤 3D 배지가 글자로 복귀",
                  host.evaluate("window.RACE3D.stats().badges[0]") == "letter",
                  host.evaluate("window.RACE3D.stats().badges"))
            check("지운 뒤 썸네일도 사라짐",
                  host.get_attribute(".team-line[data-team='0'] .logo-btn img", "src") is None)

            # 마이크 권한을 거부했을 때 안내가 뜨는지
            dctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            dctx.add_init_script("""
              Object.defineProperty(navigator, 'mediaDevices', {
                value: { getUserMedia: () => Promise.reject(Object.assign(new Error('denied'), {name: 'NotAllowedError'})) }
              });
            """)
            dp = dctx.new_page()
            dp.goto(BASE + "/play?room=" + code)
            dp.wait_for_selector(".team-btn")
            dp.locator(".team-btn").nth(1).click()
            dp.wait_for_selector("#raceScreen:not(.hidden)")
            dp.wait_for_timeout(700)
            txt = dp.inner_text("#micSt") + " / " + dp.inner_text("#micMsg")
            check("마이크 거부 시 연타 안내", "연타" in txt, txt)
            check("마이크 거부 시 다시 시도 버튼", not dp.locator("#micBtn").is_hidden())
            dp.keyboard.press("Tab")
            dp.locator("#tapBtn").focus()
            for _ in range(12):
                dp.keyboard.press(" ")
            dp.wait_for_timeout(300)
            dctx.close()

            for pl in players:
                pl["ctx"].close()
            hctx.close()

            # ---------------- 이용권 PIN (별도 서버) ----------------
            pin_port = PORT + 11
            pin_base = "http://127.0.0.1:%d" % pin_port
            pin_server = start_server(pin_port, {"ACCESS_PIN": "2468", "FREE_TEAMS": "2"})
            check("PIN 서버 기동", wait_server_at(pin_base))
            pinctx = browser.new_context(viewport={"width": 1280, "height": 800})
            pp = pinctx.new_page()
            pp.on("pageerror", lambda e: console_errors.append("PIN pageerror: " + str(e)))
            pp.goto(pin_base + "/")
            pp.wait_for_timeout(700)
            check("PIN이 걸리면 첫 화면에 PIN 칸", not pp.locator("#pinLine").is_hidden())
            check("무료 체험 팀 수 안내", "2팀" in pp.inner_text("#freeHint"), pp.inner_text("#freeHint"))

            pp.select_option("#teams", "5")
            pp.click("#createBtn")
            pp.wait_for_timeout(500)
            check("PIN 없이 5팀을 열려면 안내가 뜸",
                  "/host" not in pp.url and "PIN" in pp.inner_text("#formMsg"), pp.inner_text("#formMsg"))
            shot(pp, os.path.join(SHOTS, "8_pin_gate.png"))

            pp.fill("#pinInput", "1111")
            pp.click("#createBtn")
            pp.wait_for_timeout(700)
            check("틀린 PIN은 거절", "/host" not in pp.url and "PIN" in pp.inner_text("#formMsg"),
                  pp.inner_text("#formMsg"))

            pp.fill("#pinInput", "2468")
            pp.click("#createBtn")
            try:
                pp.wait_for_url("**/host?room=*", timeout=10000)
            except Exception:
                pass
            check("맞는 PIN으로 5팀 경기 열림", "/host?room=" in pp.url, pp.url.split("?")[-1])
            pp.wait_for_selector(".lane", timeout=10000)
            check("PIN으로 연 방도 진행자 화면 정상", pp.locator(".lane").count() == 5,
                  pp.locator(".lane").count())

            pp2 = pinctx.new_page()
            pp2.goto(pin_base + "/")
            pp2.wait_for_timeout(700)
            pp2.select_option("#teams", "2")
            pp2.click("#createBtn")
            try:
                pp2.wait_for_url("**/host?room=*", timeout=10000)
            except Exception:
                pass
            check("무료 체험 2팀은 PIN 없이 열림", "/host?room=" in pp2.url)
            pinctx.close()

            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()
        if pin_server is not None:
            pin_server.terminate()
            try:
                pin_server.wait(timeout=5)
            except Exception:
                pin_server.kill()

    print("\n--- 브라우저 콘솔 오류 ---")
    if console_errors:
        for e in console_errors[:20]:
            print("  ", e)
    else:
        print("   없음")
    check("자바스크립트 오류 없음", len(console_errors) == 0, len(console_errors))

    fails = sum(1 for _, ok, _ in results if not ok)
    print("\n결과: %d/%d 통과" % (len(results) - fails, len(results)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
