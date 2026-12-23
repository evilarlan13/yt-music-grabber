# YT Music Grabber — образ для запуска в Docker.
# node:22 даёт JS-рантайм для yt-dlp, Python и FFmpeg ставятся из Debian.
FROM node:22-bookworm-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    YTM_DIR=/music

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip python3-venv ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/venv

ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py ./
COPY static ./static

VOLUME ["/music"]
EXPOSE 8765

CMD ["python", "server.py", "--host", "0.0.0.0", "--port", "8765", "--no-browser"]
