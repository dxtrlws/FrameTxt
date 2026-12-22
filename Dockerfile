# --- 1. Build the web UI -------------------------------------------------------
# Built on the machine doing the build: the files are the same everywhere, and npm can hang under ARM emulation.
FROM --platform=$BUILDPLATFORM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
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

# ffmpeg grabs frames from your video files when Plex and TMDB have no good still.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
COPY --from=web /web/dist ./static
# Runs the app as PUID:PGID when they're set (see docker/entrypoint.sh).
COPY docker/entrypoint.sh /usr/local/bin/frametxt-entrypoint
RUN sed -i 's/\r$//' /usr/local/bin/frametxt-entrypoint && chmod +x /usr/local/bin/frametxt-entrypoint
# `docker exec -it frametxt frametxt reset-password` when the password is forgotten. It runs as
# the same user as the app, so it never leaves files in /config that the app can't write.
RUN printf '#!/bin/sh\ncd /app && exec frametxt-entrypoint python -m app.cli "$@"\n' > /usr/local/bin/frametxt && chmod +x /usr/local/bin/frametxt

# Extra title fonts (SIL OFL, from github.com/google/fonts), the YuNet face-detection
# model (OpenCV Zoo, MIT) and TMDB's logo for the About credit. A failed download only
# disables that extra; the build carries on.
RUN python fonts/download.py || echo "WARNING: some fonts didn't download"
RUN mkdir -p models && python -c "import urllib.request as u; u.urlretrieve('https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx', 'models/face_detection_yunet_2023mar.onnx')" \
 || echo "WARNING: face model download failed; face detection will be off"
RUN python -c "import urllib.request as u; u.urlretrieve('https://www.themoviedb.org/assets/2/v4/logos/v2/blue_short-8e7b30f73a4020692ccca9c88bafe5dcb6f8a62a4c6bc55cd9ba82bb2cd95f6c.svg', 'static/tmdb-logo.svg')" \
 || echo "WARNING: TMDB logo download failed; About shows the name instead"

VOLUME ["/config", "/assets"]
EXPOSE 8789

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('FRAMETXT_PORT', '8789'), timeout=4)" || exit 1

ENTRYPOINT ["frametxt-entrypoint"]
# --no-access-log: uvicorn would print every request line, query string included, to docker logs.
# The webhook address carries its secret code in the query string, so those lines stay out.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${FRAMETXT_PORT} --no-proxy-headers --no-access-log"]
