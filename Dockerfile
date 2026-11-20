# --- 1. Build the web UI -------------------------------------------------------
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 2. Python app -------------------------------------------------------------
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FRAMETXT_CONFIG=/config \
    FRAMETXT_ASSETS=/assets \
    FRAMETXT_MEDIA=/media \
    FRAMETXT_STATIC=/app/static \
    FRAMETXT_PORT=8789

# ffmpeg is used for frame grabs from your video files (next phase).
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
COPY --from=web /web/dist ./static

VOLUME ["/config", "/assets"]
EXPOSE 8789

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8789/api/health', timeout=4)" || exit 1

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${FRAMETXT_PORT} --proxy-headers"]
