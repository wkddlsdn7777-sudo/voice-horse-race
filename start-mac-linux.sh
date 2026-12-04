#!/usr/bin/env bash
# 연말 음성 경마 - 맥/리눅스 실행
cd "$(dirname "$0")" || exit 1
PORT="${PORT:-8000}"
( sleep 1.2; (open "http://localhost:$PORT" 2>/dev/null || xdg-open "http://localhost:$PORT" 2>/dev/null) ) &
exec python3 server.py --port "$PORT"
