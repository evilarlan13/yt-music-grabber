#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""YT Music Grabber — локальное веб-приложение для скачивания музыки с YouTube.

Запуск:   python server.py
Открыть:  http://127.0.0.1:8765  (откроется автоматически)
"""
from __future__ import annotations

import argparse
import mimetypes
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
import warnings
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlparse

with warnings.catch_warnings():
    # yt-dlp тянет requests, который ругается на версии urllib3/chardet — нам это не важно
    warnings.simplefilter("ignore")
    import yt_dlp
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    from pydantic import BaseModel, Field

APP_NAME = "YT Music Grabber"
APP_VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


def _resolve_download_dir() -> Path:
    env = os.environ.get("YTM_DIR")
    path = Path(env).expanduser() if env else Path.home() / "Music" / "YT Music"
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


DOWNLOAD_DIR = _resolve_download_dir()
FFMPEG_LOCATION = os.environ.get("YTM_FFMPEG") or None

AUDIO_EXTS = {".mp3", ".m4a", ".flac", ".wav", ".opus", ".ogg", ".aac"}
MAX_PLAYLIST_ITEMS = 300
MAX_HISTORY = 400

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
    "youtu.be",
    "www.youtu.be",
}
BARE_URL_RE = re.compile(r"^(?:(?:www|m|music)\.)?(?:youtube\.com|youtu\.be|youtube-nocookie\.com)/", re.I)
URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


# ----------------------------------------------------------------------------
#  Ошибки и вспомогательные функции
# ----------------------------------------------------------------------------

ERROR_HINTS: list[tuple[tuple[str, ...], str]] = [
    (
        (
            "sign in to confirm your age",
            "age-restricted",
            "age restricted",
            "inappropriate for some users",
        ),
        "Видео с возрастным ограничением — YouTube требует вход в аккаунт",
    ),
    (
        (
            "sign in to confirm you're not a bot",
            "sign in to confirm you\u2019re not a bot",
            "confirm you're not a bot",
            "login required",
            "requires authentication",
            "private video",
            "members-only",
            "this video is only available for",
        ),
        "Видео недоступно без входа в аккаунт (приватное, платное или требуется авторизация)",
    ),
    (
        (
            "video unavailable",
            "video is unavailable",
            "this video is not available",
            "has been removed",
            "no longer available",
        ),
        "Видео недоступно или удалено",
    ),
    (
        ("not available in your country", "geo restricted", "blocked it in your country", "not made available in your country"),
        "Видео заблокировано в вашем регионе",
    ),
    (
        ("is not a valid url", "unsupported url", "incomplete youtube id"),
        "Некорректная ссылка",
    ),
    (
        ("copyright", "blocked it on copyright", "copyright grounds"),
        "Видео заблокировано из-за авторских прав",
    ),
    (
        ("live event will begin", "premieres in", "this live event", "is live", "live stream"),
        "Это прямой эфир или премьера — такое видео нельзя скачать как трек",
    ),
    (
        ("requested format is not available", "no video formats found", "no formats found"),
        "Не удалось подобрать аудиодорожку для этого видео",
    ),
    (
        ("failed to resolve", "getaddrinfo failed", "name or service not known", "temporary failure in name resolution", "connectionerror", "connection refused", "network is unreachable", "timed out", "read timed out"),
        "Не удалось подключиться к YouTube. Проверьте интернет-соединение",
    ),
    (
        ("http error 403", "403: forbidden"),
        "YouTube отклонил запрос (403). Попробуйте ещё раз или обновите yt-dlp",
    ),
    (
        ("http error 429", "too many requests"),
        "Слишком много запросов к YouTube. Подождите пару минут",
    ),
]


def friendly_error(raw: object) -> str:
    """Превращает техническую ошибку yt-dlp в понятное сообщение."""
    text = ANSI_RE.sub("", str(raw or "")).strip()
    text = re.sub(r"^ERROR:\s*", "", text)
    low = text.lower()
    detail = next((line.strip() for line in text.splitlines() if line.strip()), "")
    # убираем технический префикс вида "[youtube] dQw4w9WgXcQ: "
    detail = re.sub(r"^\[[^\]]+\]\s+[^:]{1,64}:\s*", "", detail)
    detail = detail[:200]
    for keys, message in ERROR_HINTS:
        if any(k in low for k in keys):
            return f"{message}. ({detail})" if detail else message
    return detail or "Неизвестная ошибка"


def normalize_url(value: str) -> str | None:
    """Возвращает нормализованный URL YouTube или None, если это не ссылка на YouTube."""
    v = (value or "").strip()
    if BARE_URL_RE.match(v):
        v = "https://" + v
    if not re.match(r"^https?://", v, re.I):
        return None
    try:
        parsed = urlparse(v)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return None
    if host not in YOUTUBE_HOSTS:
        return None
    return v


def find_url(text: str) -> tuple[str | None, bool]:
    """Ищет ссылку в строке (целиком или внутри текста).

    Возвращает (нормализованный URL YouTube или None, была ли ссылка вообще).
    """
    direct = normalize_url(text)
    if direct:
        return direct, True
    match = URL_IN_TEXT_RE.search(text or "")
    if not match:
        return None, False
    candidate = match.group(0).rstrip(").,;!?»\"'")
    return normalize_url(candidate), True


class _SilentLogger:
    def debug(self, msg: str) -> None:  # noqa: D401
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        pass


def _thumb_url(entry: dict) -> str | None:
    vid = entry.get("id")
    if vid and re.fullmatch(r"[A-Za-z0-9_-]{6,}", str(vid)):
        return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
    thumb = entry.get("thumbnail")
    if isinstance(thumb, str) and thumb:
        return thumb
    thumbs = entry.get("thumbnails") or []
    if thumbs and isinstance(thumbs[-1], dict):
        return thumbs[-1].get("url")
    return None


def _norm_entry(entry: dict | None) -> dict | None:
    if not entry or entry.get("_type") == "playlist":
        return None
    vid = entry.get("id")
    url = f"https://www.youtube.com/watch?v={vid}" if vid else (entry.get("webpage_url") or entry.get("url"))
    if not url:
        return None
    return {
        "id": vid,
        "url": url,
        "title": entry.get("title") or "Без названия",
        "uploader": entry.get("artist") or entry.get("channel") or entry.get("uploader") or "",
        "duration": entry.get("duration"),
        "views": entry.get("view_count"),
        "thumbnail": _thumb_url(entry),
    }


def _video_payload(info: dict) -> dict:
    vid = info.get("id")
    payload = _norm_entry(info) or {
        "id": vid,
        "url": info.get("webpage_url") or "",
        "title": info.get("title") or "Без названия",
        "uploader": "",
        "duration": info.get("duration"),
        "views": info.get("view_count"),
        "thumbnail": None,
    }
    thumb = info.get("thumbnail")
    if isinstance(thumb, str) and thumb:
        payload["thumbnail"] = thumb
    payload["live"] = info.get("live_status") in ("is_live", "is_upcoming")
    return payload


# ----------------------------------------------------------------------------
#  Загрузка информации (поиск / ссылка / плейлист)
# ----------------------------------------------------------------------------

def _extract_opts() -> dict:
    return {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
        "noplaylist": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
        "socket_timeout": 20,
        "retries": 3,
        "extractor_retries": 2,
        "color": "no_color",
    }


def _search_opts() -> dict:
    opts = _extract_opts()
    opts["extract_flat"] = True
    return opts


# ----------------------------------------------------------------------------
#  Очередь загрузок
# ----------------------------------------------------------------------------

FORMATS: dict[str, dict] = {
    "mp3": {"codec": "mp3", "qualities": ("320", "192", "128"), "embed": True, "ext": ".mp3"},
    "m4a": {"codec": "m4a", "qualities": ("best",), "embed": True, "ext": ".m4a"},
    "flac": {"codec": "flac", "qualities": ("best",), "embed": True, "ext": ".flac"},
    "wav": {"codec": "wav", "qualities": ("best",), "embed": False, "ext": ".wav"},
}
ACTIVE_STATUSES = ("queued", "downloading", "processing")


@dataclass
class Job:
    id: str
    url: str
    title: str | None
    format: str
    quality: str
    status: str = "queued"
    progress: float = 0.0
    speed: float | None = None
    eta: int | None = None
    file: str | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None


JOBS: dict[str, Job] = {}
JOB_ORDER: list[str] = []
STATE_LOCK = threading.Lock()
JOB_QUEUE: "queue.Queue[str]" = queue.Queue()


def _job_public(job: Job) -> dict:
    filename = Path(job.file).name if job.file else None
    size = None
    if job.file:
        try:
            size = os.path.getsize(job.file)
        except OSError:
            size = None
    return {
        "id": job.id,
        "url": job.url,
        "title": job.title,
        "format": job.format,
        "quality": job.quality,
        "status": job.status,
        "progress": job.progress,
        "speed": job.speed,
        "eta": job.eta,
        "filename": filename,
        "size": size,
        "error": job.error,
        "created_at": job.created_at,
    }


def _build_opts(job: Job, progress_hook, pp_hook) -> dict:
    fmt = FORMATS[job.format]
    pps: list[dict] = []
    if fmt["embed"]:
        pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg"})
    pps.append(
        {
            "key": "FFmpegExtractAudio",
            "preferredcodec": fmt["codec"],
            "preferredquality": job.quality if job.format == "mp3" else "0",
        }
    )
    pps.append({"key": "FFmpegMetadata", "add_metadata": True})
    if fmt["embed"]:
        pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})

    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
        "color": "no_color",
        "format": "bestaudio/best",
        "outtmpl": str(DOWNLOAD_DIR / "%(title)s.%(ext)s"),
        "windowsfilenames": True,
        "trim_file_name": 150,
        "noplaylist": True,
        "overwrites": False,
        "continuedl": True,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 20,
        "writethumbnail": fmt["embed"],
        "postprocessors": pps,
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [pp_hook],
        # Node/Deno нужны yt-dlp для решения JS-задачи YouTube (иначе часть форматов недоступна)
        "js_runtimes": {"deno": {}, "node": {}},
    }
    if FFMPEG_LOCATION:
        opts["ffmpeg_location"] = FFMPEG_LOCATION
    return opts


TRANSIENT_ERROR_MARKERS = (
    "http error 403",
    "403: forbidden",
    "unable to download video data",
    "http error 429",
    "too many requests",
    "timed out",
    "temporary failure",
    "connection reset",
    "connection aborted",
    "connectionrefused",
    "incompleteread",
    "remote end closed",
)
MAX_TRANSIENT_RETRIES = 2


def _is_transient(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(marker in text for marker in TRANSIENT_ERROR_MARKERS)


def _attempt_download(job: Job) -> None:
    """Одна попытка скачивания. Бросает исключение при ошибке."""

    def progress_hook(d: dict) -> None:
        info = d.get("info_dict") or {}
        if not job.title and info.get("title"):
            job.title = info["title"]
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            downloaded = d.get("downloaded_bytes") or 0
            if total:
                job.progress = round(min(downloaded / total * 95.0, 95.0), 1)
            job.speed = d.get("speed")
            job.eta = d.get("eta")
            job.status = "downloading"
        elif status == "finished":
            job.progress = 96.0
            job.speed = None
            job.eta = None
            job.status = "processing"

    def pp_hook(d: dict) -> None:
        if d.get("status") == "started":
            job.status = "processing"
            if job.progress < 96.0:
                job.progress = 96.0

    if not shutil.which("ffmpeg") and not FFMPEG_LOCATION:
        raise RuntimeError(
            "FFmpeg не найден в PATH. Установите FFmpeg (https://ffmpeg.org) и перезапустите приложение."
        )
    opts = _build_opts(job, progress_hook, pp_hook)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(job.url, download=True)
    if not info:
        raise RuntimeError("Не удалось получить информацию о видео")
    if not job.title:
        job.title = info.get("title") or "Трек"
    requested = (info.get("requested_downloads") or [{}])[0]
    filepath = requested.get("filepath") or info.get("filepath") or requested.get("_filename")
    job.file = str(filepath) if filepath and Path(filepath).exists() else None
    job.progress = 100.0
    job.speed = None
    job.eta = None
    job.status = "done"


def _run_job(job: Job) -> None:
    attempt = 0
    try:
        while True:
            try:
                _attempt_download(job)
                return
            except Exception as exc:  # noqa: BLE001
                if _is_transient(exc) and attempt < MAX_TRANSIENT_RETRIES:
                    attempt += 1
                    job.status = "downloading"
                    job.progress = 0.0
                    job.speed = None
                    job.eta = None
                    time.sleep(1.5 * attempt)
                    continue
                raise
    except Exception as exc:  # noqa: BLE001
        job.status = "error"
        job.error = friendly_error(exc)
        job.speed = None
        job.eta = None
    finally:
        job.finished_at = time.time()


def _worker_loop() -> None:
    while True:
        job_id = JOB_QUEUE.get()
        try:
            with STATE_LOCK:
                job = JOBS.get(job_id)
                if job is None or job.status != "queued":
                    continue
                job.status = "downloading"
            _run_job(job)
        except Exception:  # noqa: BLE001 — воркер не должен умирать
            pass
        finally:
            JOB_QUEUE.task_done()


threading.Thread(target=_worker_loop, name="download-worker", daemon=True).start()


# ----------------------------------------------------------------------------
#  HTTP API
# ----------------------------------------------------------------------------

app = FastAPI(title=APP_NAME, version=APP_VERSION, docs_url=None, redoc_url=None, openapi_url=None)


class SearchReq(BaseModel):
    query: str = Field(min_length=1, max_length=500)


class DownloadItem(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    title: str | None = Field(default=None, max_length=300)


class DownloadReq(BaseModel):
    items: list[DownloadItem] = Field(min_length=1, max_length=500)
    format: Literal["mp3", "m4a", "flac", "wav"] = "mp3"
    quality: str = "192"


class OpenFolderReq(BaseModel):
    name: str | None = Field(default=None, max_length=300)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/config")
def api_config() -> dict:
    return {
        "app": APP_NAME,
        "version": APP_VERSION,
        "download_dir": str(DOWNLOAD_DIR),
        "ffmpeg": bool(shutil.which("ffmpeg") or FFMPEG_LOCATION),
        "formats": {
            "mp3": ["320", "192", "128"],
            "m4a": ["best"],
            "flac": ["best"],
            "wav": ["best"],
        },
    }


@app.post("/api/search")
def api_search(req: SearchReq) -> dict:
    query = req.query.strip()
    if not query:
        raise HTTPException(400, "Введите название песни или вставьте ссылку на YouTube")
    url, has_link = find_url(query)
    if has_link and not url:
        raise HTTPException(
            400,
            "Поддерживаются только ссылки на YouTube (youtube.com, youtu.be, music.youtube.com)",
        )

    try:
        if url:
            with yt_dlp.YoutubeDL(_extract_opts()) as ydl:
                info = ydl.extract_info(url, download=False)
        else:
            with yt_dlp.YoutubeDL(_search_opts()) as ydl:
                info = ydl.extract_info(f"ytsearch12:{query}", download=False)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, friendly_error(exc))

    if not info:
        raise HTTPException(400, "Ничего не найдено")

    # --- поиск по тексту ---
    if not url:
        entries = [e for e in (_norm_entry(x) for x in (info.get("entries") or [])) if e]
        if not entries:
            raise HTTPException(404, "По запросу ничего не найдено. Попробуйте изменить формулировку")
        return {"kind": "search", "query": query, "entries": entries}

    # --- плейлист ---
    if info.get("_type") in ("playlist", "multi_video"):
        raw_entries = list(info.get("entries") or [])
        entries = [e for e in (_norm_entry(x) for x in raw_entries if x) if e]
        if not entries:
            raise HTTPException(400, "В плейлисте нет доступных видео")
        total = len(entries)
        truncated = total > MAX_PLAYLIST_ITEMS
        entries = entries[:MAX_PLAYLIST_ITEMS]
        return {
            "kind": "playlist",
            "playlist": {
                "title": info.get("title") or "Плейлист",
                "uploader": info.get("uploader") or info.get("channel") or "",
                "count": total,
                "thumbnail": entries[0]["thumbnail"] if entries else None,
            },
            "entries": entries,
            "truncated": truncated,
        }

    # --- одно видео ---
    video = _video_payload(info)
    if not video.get("url"):
        raise HTTPException(400, "Не удалось определить видео по ссылке")
    return {"kind": "video", "video": video}


@app.post("/api/download")
def api_download(req: DownloadReq) -> dict:
    fmt = req.format
    quality = req.quality if req.format == "mp3" else "best"
    if fmt == "mp3" and quality not in FORMATS["mp3"]["qualities"]:
        quality = "192"

    created: list[Job] = []
    with STATE_LOCK:
        for item in req.items:
            url = normalize_url(item.url)
            if not url:
                continue
            existing = next(
                (
                    j
                    for j in JOBS.values()
                    if j.url == url
                    and j.format == fmt
                    and j.quality == quality
                    and j.status in ACTIVE_STATUSES
                ),
                None,
            )
            if existing is not None:
                created.append(existing)
                continue
            title = (item.title or "").strip()[:300] or None
            job = Job(id=uuid.uuid4().hex[:12], url=url, title=title, format=fmt, quality=quality)
            JOBS[job.id] = job
            JOB_ORDER.append(job.id)
            created.append(job)
        # чистим старую историю
        while len(JOB_ORDER) > MAX_HISTORY:
            old = JOBS.get(JOB_ORDER[0])
            if old is not None and old.status in ACTIVE_STATUSES:
                break
            JOB_ORDER.pop(0)
            if old is not None:
                JOBS.pop(old.id, None)

    if not created:
        raise HTTPException(400, "Некорректные ссылки на YouTube")

    for job in created:
        JOB_QUEUE.put(job.id)
    return {"jobs": [_job_public(j) for j in created]}


@app.get("/api/jobs")
def api_jobs() -> dict:
    with STATE_LOCK:
        jobs = [_job_public(JOBS[jid]) for jid in reversed(JOB_ORDER) if jid in JOBS]
    return {"jobs": jobs}


@app.delete("/api/jobs/{job_id}")
def api_job_delete(job_id: str) -> dict:
    with STATE_LOCK:
        job = JOBS.get(job_id)
        if job is None:
            raise HTTPException(404, "Задача не найдена")
        if job.status in ("downloading", "processing"):
            raise HTTPException(409, "Нельзя убрать активно загружаемый трек")
        JOBS.pop(job_id, None)
        try:
            JOB_ORDER.remove(job_id)
        except ValueError:
            pass
    return {"ok": True}


@app.post("/api/jobs/clear")
def api_jobs_clear() -> dict:
    with STATE_LOCK:
        for jid in list(JOB_ORDER):
            job = JOBS.get(jid)
            if job is not None and job.status not in ACTIVE_STATUSES:
                JOBS.pop(jid, None)
                JOB_ORDER.remove(jid)
    return {"ok": True}


# ----------------------------------------------------------------------------
#  Медиатека
# ----------------------------------------------------------------------------

def _safe_file(name: str) -> Path:
    if (
        not name
        or "/" in name
        or "\\" in name
        or "\x00" in name
        or name in (".", "..")
    ):
        raise HTTPException(400, "Некорректное имя файла")
    path = (DOWNLOAD_DIR / name).resolve()
    if path.parent != DOWNLOAD_DIR or not path.is_file():
        raise HTTPException(404, "Файл не найден")
    return path


@app.get("/api/library")
def api_library() -> dict:
    items: list[dict] = []
    try:
        entries = list(DOWNLOAD_DIR.iterdir())
    except OSError:
        entries = []
    for path in entries:
        try:
            if path.is_file() and path.suffix.lower() in AUDIO_EXTS:
                st = path.stat()
                items.append(
                    {
                        "name": path.name,
                        "title": path.stem,
                        "ext": path.suffix.lower().lstrip("."),
                        "size": st.st_size,
                        "mtime": st.st_mtime,
                    }
                )
        except OSError:
            continue
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return {"items": items, "dir": str(DOWNLOAD_DIR)}


@app.get("/api/library/{name}")
def api_library_file(name: str, dl: int = 0) -> FileResponse:
    path = _safe_file(name)
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    headers: dict[str, str] = {"Cache-Control": "no-store"}
    if dl:
        headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(path.name)}"
    return FileResponse(path, media_type=media_type, headers=headers)


@app.delete("/api/library/{name}")
def api_library_delete(name: str) -> dict:
    path = _safe_file(name)
    for _ in range(8):
        try:
            path.unlink()
            return {"ok": True}
        except PermissionError:
            # Windows: файл ещё держит браузер/плеер — даём ему отпустить дескриптор
            time.sleep(0.25)
        except OSError as exc:
            raise HTTPException(500, f"Не удалось удалить файл: {exc}")
    raise HTTPException(
        409,
        "Файл занят другим процессом (например, проигрывается в браузере или плеере). "
        "Остановите воспроизведение и попробуйте снова",
    )


@app.post("/api/open-folder")
def api_open_folder(req: OpenFolderReq | None = None) -> dict:
    target: Path | None = None
    if req and req.name:
        try:
            target = _safe_file(req.name)
        except HTTPException:
            target = None
    try:
        if os.name == "nt":
            if target is not None:
                subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                os.startfile(str(DOWNLOAD_DIR))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target or DOWNLOAD_DIR)])
        else:
            subprocess.Popen(["xdg-open", str(target.parent if target else DOWNLOAD_DIR)])
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, f"Не удалось открыть папку: {exc}")
    return {"ok": True}


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ----------------------------------------------------------------------------
#  Запуск
# ----------------------------------------------------------------------------

def _port_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def _pick_port(host: str, start: int) -> int:
    for port in range(start, start + 25):
        if _port_available(host, port):
            return port
    return start


def main() -> None:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} — музыка с YouTube")
    parser.add_argument("--host", default="127.0.0.1", help="Адрес (по умолчанию только локально)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("YTM_PORT", "8765")), help="Порт")
    parser.add_argument("--no-browser", action="store_true", help="Не открывать браузер автоматически")
    args = parser.parse_args()

    import uvicorn

    host = args.host
    port = args.port if _port_available(host, args.port) else _pick_port(host, args.port + 1)
    url = f"http://{host}:{port}"

    banner = [
        "=" * 62,
        f"  {APP_NAME} v{APP_VERSION}",
        f"  Приложение:   {url}",
        f"  Папка музыки: {DOWNLOAD_DIR}",
        f"  FFmpeg:       {'найден' if (shutil.which('ffmpeg') or FFMPEG_LOCATION) else 'НЕ НАЙДЕН — установите ffmpeg!'}",
        "  Закрыть приложение: Ctrl+C или закрыть это окно",
        "=" * 62,
    ]
    print("\n".join(banner), flush=True)

    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
