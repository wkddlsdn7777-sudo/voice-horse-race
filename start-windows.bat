@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 연말 음성 경마 서버를 시작합니다. 이 창을 닫으면 게임이 꺼집니다.
start "" http://localhost:8000
where py >nul 2>nul
if %errorlevel%==0 (
  py server.py --port 8000
) else (
  python server.py --port 8000
)
pause
