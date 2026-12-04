FROM python:3.12-slim
WORKDIR /app
COPY server.py ./
COPY public ./public
ENV PORT=8000
EXPOSE 8000
# 호스팅 서비스가 PORT 환경변수로 포트를 지정하면 그 값을 그대로 쓴다 (Render 등은 10000).
CMD python3 server.py --host 0.0.0.0 --port "${PORT:-8000}"
