#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Дымовой тест: запускает сервер на свободном порту и проверяет основные эндпоинты.

К YouTube не обращается — проверяет только локальную часть: интерфейс, API,
медиатеку и защиту от некорректных запросов. Запуск:  python tests/smoke_test.py
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def request(base: str, method: str, path: str, body=None, raw: bool = False, headers=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request_headers = {"Content-Type": "application/json"}
    request_headers.update(headers or {})
    req = urllib.request.Request(base + path, data=data, method=method, headers=request_headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = resp.read()
            status = resp.status
            response_headers = {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        status = exc.code
        response_headers = {k.lower(): v for k, v in exc.headers.items()}
    if raw:
        return status, payload, response_headers
    return status, json.loads(payload.decode("utf-8")), response_headers


def main() -> int:
    port = free_port()
    base = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="ytm-smoke-") as tmp:
        env = dict(os.environ, YTM_DIR=tmp, PYTHONIOENCODING="utf-8")
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py"), "--port", str(port), "--no-browser"],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            cfg = None
            for _ in range(80):
                try:
                    status, cfg, _ = request(base, "GET", "/api/config")
                    if status == 200:
                        break
                except Exception:  # noqa: BLE001 — сервер ещё поднимается
                    time.sleep(0.25)
            if not cfg:
                print("FAIL: server did not start")
                return 1

            results: list[tuple[str, bool]] = []

            def check(name: str, condition: object) -> None:
                results.append((name, bool(condition)))
                print(("PASS" if condition else "FAIL") + ": " + name)

            check("config: download dir is the temp dir", Path(cfg["download_dir"]).resolve() == Path(tmp).resolve())
            check(
                "config: formats list",
                set(cfg["formats"]) == {"mp3", "m4a", "flac", "wav"} and cfg["formats"]["mp3"] == ["320", "192", "128"],
            )

            status, html, _ = request(base, "GET", "/", raw=True)
            check("GET / returns HTML", status == 200 and b"YT Music Grabber" in html)
            for asset in ("/static/style.css", "/static/app.js"):
                status, body, _ = request(base, "GET", asset, raw=True)
                check(f"GET {asset} -> 200", status == 200 and len(body) > 1000)

            status, jobs, _ = request(base, "GET", "/api/jobs")
            check("GET /api/jobs starts empty", status == 200 and jobs["jobs"] == [])

            status, lib, _ = request(base, "GET", "/api/library")
            check("GET /api/library starts empty", status == 200 and lib["items"] == [])

            status, data, _ = request(base, "POST", "/api/search", {"query": "   "})
            check("empty search -> 400", status == 400)
            status, data, _ = request(base, "POST", "/api/search", {"query": "https://vimeo.com/123"})
            check("non-YouTube link -> 400", status == 400 and "YouTube" in data.get("detail", ""))
            status, data, _ = request(
                base, "POST", "/api/download", {"items": [{"url": "https://vimeo.com/1"}], "format": "mp3"}
            )
            check("non-YouTube download -> 400", status == 400)
            status, data, _ = request(base, "POST", "/api/download", {"items": [], "format": "mp3"})
            check("empty download list -> 422", status == 422)
            status, data, _ = request(
                base, "POST", "/api/download", {"items": [{"url": "https://youtu.be/dQw4w9WgXcQ"}], "format": "ogg"}
            )
            check("unsupported format -> 422", status == 422)

            # Медиатека: создаём файл, проверяем листинг, Range-запрос, скачивание и удаление
            audio = Path(tmp) / "Тестовый трек.mp3"
            audio.write_bytes(b"ID3" + b"\x00" * 97 + b"0123456789")
            status, lib, _ = request(base, "GET", "/api/library")
            listed = status == 200 and len(lib["items"]) == 1
            check("library lists the created file", listed and lib["items"][0]["title"] == "Тестовый трек")
            name = urllib.parse.quote(lib["items"][0]["name"])
            status, body, headers = request(base, "GET", f"/api/library/{name}", raw=True, headers={"Range": "bytes=0-9"})
            check("range request -> 206 partial content", status == 206 and len(body) == 10)
            status, body, headers = request(base, "GET", f"/api/library/{name}?dl=1", raw=True)
            check("download returns attachment header", status == 200 and "attachment" in headers.get("content-disposition", ""))
            status, _, _ = request(base, "GET", "/api/library/..%2Fsecret.mp3", raw=True)
            check("path traversal blocked", status in (400, 404))
            status, data, _ = request(base, "DELETE", "/api/library/..%2Fsecret.mp3")
            check("delete traversal blocked", status in (400, 404))
            status, data, _ = request(base, "DELETE", f"/api/library/{name}")
            check("delete removes the file", status == 200 and not audio.exists())
            status, data, _ = request(base, "DELETE", "/api/jobs/nonexistent")
            check("dismiss unknown job -> 404", status == 404)
            status, data, _ = request(base, "POST", "/api/jobs/clear", {})
            check("clear jobs -> 200", status == 200)

            failed = [name for name, ok in results if not ok]
            print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
            return 1 if failed else 0
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())
