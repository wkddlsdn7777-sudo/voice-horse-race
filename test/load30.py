#!/usr/bin/env python3
"""배포된 서버에 N명 동시 접속 부하 테스트 (기본 30명, 6팀) — 응답 지연/레이스 완주 확인."""
import json, statistics, sys, threading, time, urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "https://voice-horse-race.onrender.com"
N = int(sys.argv[2]) if len(sys.argv) > 2 else 30
TEAMS = 6


def post(path, obj):
    data = json.dumps(obj).encode()
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=20) as r:
        body = json.loads(r.read().decode())
    return body, time.time() - t0


def get(path):
    t0 = time.time()
    with urllib.request.urlopen(BASE + path, timeout=20) as r:
        body = json.loads(r.read().decode())
    return body, time.time() - t0


room, _ = post("/api/room", {"teams": TEAMS})
code, key = room["room"], room["key"]
players = []
for i in range(N):
    d, _ = post("/api/join", {"room": code, "team": i % TEAMS})
    players.append((d["playerId"], d["team"]))
print("방", code, "인원", len(players), "팀", TEAMS)

lat, errs = [], [0]
stop = threading.Event()


def worker(pid, team):
    acc = 0.0
    while not stop.is_set():
        acc += 4 * 0.25
        n = int(acc); acc -= n
        try:
            _, dt = post("/api/tick", {"room": code, "playerId": pid, "level": 0.0, "taps": n or 1})
            lat.append(dt)
        except Exception:
            errs[0] += 1
        stop.wait(0.25)


ths = [threading.Thread(target=worker, args=p, daemon=True) for p in players]
[t.start() for t in ths]
time.sleep(1.0)
st, _ = post("/api/start", {"room": code, "key": key})
print("시작:", st["phase"])

poll_lat = []
t0 = time.time()
while True:
    s, dt = get("/api/state?room=" + code)
    poll_lat.append(dt)
    el = time.time() - t0
    if el > 6 and int(el) % 6 == 0:
        print("  %4.1fs" % el, "  ".join("%s:%3.0f%%" % (t["name"], t["progress"]) for t in s["teams"]))
    if s["phase"] == "finished":
        break
    if el > 70:
        print("!! 70초 초과, 중단")
        break
    time.sleep(1.0)

stop.set(); time.sleep(0.5)
s, _ = get("/api/state?room=" + code)
lat.sort(); poll_lat.sort()


def pct(a, p):
    return a[min(len(a) - 1, int(len(a) * p))] * 1000


print("\n최종 순위:", " > ".join("%s%s" % (s["teams"][i]["name"],
      "(%.2fs)" % s["teams"][i]["finishTime"] if s["teams"][i]["finishTime"] else "(미완주)") for i in s["order"]))
print("집계 참가자:", s["players"], "/ 종료 시각 %.1fs" % s["elapsed"])
print("tick 요청 %d건, 실패 %d, p50 %.0fms p95 %.0fms max %.0fms" %
      (len(lat), errs[0], pct(lat, .5), pct(lat, .95), lat[-1] * 1000))
print("state 폴링 %d건 p50 %.0fms p95 %.0fms" % (len(poll_lat), pct(poll_lat, .5), pct(poll_lat, .95)))
