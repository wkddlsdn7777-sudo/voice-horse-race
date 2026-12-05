#!/usr/bin/env python3
"""콜드 스타트(슬립 후 첫 요청) 측정: 15분 유휴 후 첫 요청 시간과 방 상태 소실 여부 확인."""
import sys, time, urllib.request, urllib.error

BASE = sys.argv[1] if len(sys.argv) > 1 else "https://voice-horse-race.onrender.com"
ROOM = sys.argv[2] if len(sys.argv) > 2 else ""
t0 = time.time()
try:
    with urllib.request.urlopen(BASE + "/healthz", timeout=180) as r:
        print("healthz", r.status, r.read().decode(), "%.1fs" % (time.time() - t0))
except Exception as e:
    print("healthz 실패:", e, "%.1fs" % (time.time() - t0))
if ROOM:
    t1 = time.time()
    req = urllib.request.Request(BASE + "/api/state?room=" + ROOM)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            print("기존 방", ROOM, "→", r.read().decode()[:120], "%.1fs" % (time.time() - t1))
    except urllib.error.HTTPError as e:
        print("기존 방", ROOM, "→ HTTP", e.code, e.read().decode()[:80], "%.1fs" % (time.time() - t1))
    except Exception as e:
        print("기존 방", ROOM, "→ 실패:", e)
