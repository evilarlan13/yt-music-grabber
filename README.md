# YT Music Grabber

[![CI](https://github.com/evilarlan13/yt-music-grabber/actions/workflows/ci.yml/badge.svg)](https://github.com/evilarlan13/yt-music-grabber/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-8b5cf6)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-3b82f6)
![Formats](https://img.shields.io/badge/форматы-MP3%20%7C%20M4A%20%7C%20FLAC%20%7C%20WAV-ec4899)

Локальное веб-приложение для скачивания музыки с YouTube: вставляете ссылку или вводите название песни — получаете аудиофайл с обложкой и тегами.

![Интерфейс YT Music Grabber](docs/preview.png)

## Возможности

- **Поиск по названию** — находит до 12 треков прямо на YouTube, без открытия сайта.
- **Ссылки** — обычные видео, `youtu.be`, `music.youtube.com`, ссылка внутри текста, ролики с `&list=...` (скачается только видео).
- **Плейлисты** — показывает список, можно отметить нужные треки и скачать выбранные одним нажатием.
- **Форматы**: MP3 (320 / 192 / 128 kbps), M4A (AAC), FLAC, WAV.
- **Обложка и теги** — для MP3 / M4A / FLAC в файл вшиваются превью и метаданные (название, исполнитель).
- **Очередь загрузок** с прогрессом, скоростью и оставшимся временем; можно отменять задачи в очереди; при случайной ошибке YouTube (403/429/сеть) загрузка повторяется автоматически.
- **«Моя музыка»** — список скачанных файлов: прослушивание прямо в браузере, сохранение через браузер, показ в проводнике, удаление.
- **Тёмный интерфейс**, адаптивная вёрстка, русский язык.
- Работает **только локально** (`127.0.0.1`), ничего никуда не отправляет кроме запросов к YouTube.

## Требования

- Windows / macOS / Linux, Python 3.10+
- [FFmpeg](https://ffmpeg.org/download.html) в `PATH` (нужен для конвертации, обложек и тегов)
- Node.js 20+ или Deno — желательно: yt-dlp использует их для решения JS-задачи YouTube
- Доступ в интернет

## Установка и запуск

### Из GitHub (клонирование)

```bash
git clone https://github.com/evilarlan13/yt-music-grabber.git
cd yt-music-grabber
python -m pip install -r requirements.txt
python server.py
```

Приложение откроется в браузере на <http://127.0.0.1:8765>.

### Windows в один клик

Дважды кликните `start.bat` — скрипт сам установит зависимости (если их нет), запустит сервер и откроет браузер.

### Docker

```bash
# из папки репозитория
docker compose up -d --build
```

или вручную:

```bash
docker build -t yt-music-grabber .
docker run -d --name yt-music-grabber -p 8765:8765 -v "%cd%\music:/music" yt-music-grabber
```

Откройте <http://127.0.0.1:8765>. Скачанные файлы появятся в папке `./music` рядом с `docker-compose.yml`.
В образе уже есть Python, FFmpeg и Node.js 22.

> **Почему не GitHub Pages?** Приложению нужен Python-бэкенд (FastAPI + yt-dlp + FFmpeg), а GitHub Pages умеет отдавать только статические файлы. Поэтому на GitHub живут исходники, CI и инструкции, а сам сервер запускается локально или в Docker. Публичный веб-сервис для скачивания с YouTube нарушал бы условия использования YouTube.

## Как пользоваться

1. Вставьте ссылку на YouTube или введите название песни и нажмите **«Найти»** (или Enter).
2. Выберите формат и качество в переключателях под строкой поиска.
3. Нажмите **«Скачать»** у трека. Для плейлиста отметьте нужные галочками и нажмите **«Скачать выбранное»**.
4. Следите за прогрессом в блоке **«Загрузки»**.
5. Готовые файлы появляются в блоке **«Моя музыка»** и в папке `C:\Users\<вы>\Music\YT Music` (Windows) или `~/Music/YT Music`.

## Настройки (переменные окружения)

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `YTM_DIR` | Папка для сохранения музыки | `~/Music/YT Music` |
| `YTM_PORT` | Порт веб-интерфейса | `8765` |
| `YTM_FFMPEG` | Путь к `ffmpeg` / папке с ним, если его нет в `PATH` | — |

Пример для PowerShell:

```powershell
$env:YTM_DIR = "D:\Music"; python server.py
```

Аргументы командной строки: `python server.py --port 9000 --no-browser`.

## Структура проекта

```
yt-music-grabber/
├─ server.py              # FastAPI-бэкенд: поиск, очередь загрузок, медиатека
├─ static/
│  ├─ index.html          # разметка интерфейса
│  ├─ style.css           # тёмная тема, адаптивность
│  └─ app.js              # логика клиента (без фреймворков)
├─ tests/smoke_test.py    # дымовой тест API без обращения к YouTube
├─ docs/preview.png       # скриншот для README
├─ .github/workflows/ci.yml  # CI: синтаксис + дымовой тест на Ubuntu
├─ Dockerfile             # образ с Python, FFmpeg и Node.js
├─ docker-compose.yml
├─ requirements.txt
├─ start.bat              # запуск в один клик для Windows
├─ LICENSE                # MIT
└─ README.md
```

## Тесты и CI

```bash
python tests/smoke_test.py
```

Тест поднимает сервер на свободном порту во временной папке и проверяет 20 сценариев: отдачу интерфейса и статики, валидацию запросов, работу медиатеки (Range-запросы, скачивание, удаление) и защиту от path traversal. К YouTube тест не обращается, поэтому стабилен в CI.

При каждом push в `main` GitHub Actions запускает проверку синтаксиса (`py_compile`, `node --check`) и этот тест.

## Если что-то не работает

- **«FFmpeg не найден»** — установите FFmpeg (`winget install Gyan.FFmpeg` в Windows) и перезапустите приложение, либо задайте `YTM_FFMPEG`.
- **«YouTube требует вход в аккаунт» / ошибки извлечения** — обновите загрузчик: `python -m pip install -U "yt-dlp[default]"`.
- **Порт занят** — приложение само возьмёт следующий свободный порт (смотрите адрес в окне консоли).
- **Скачивание идёт, но браузер закрыт** — загрузки выполняет сервер, они продолжатся, пока открыто окно консоли с сервером.

## Важно

Приложение использует [yt-dlp](https://github.com/yt-dlp/yt-dlp) и предназначено **для личного использования**: скачивайте только тот контент, на который у вас есть права (собственные видео, материалы с лицензией Creative Commons, общественное достояние), либо тот, на который вы получили разрешение правообладателя. Скачивание защищённых авторским правом произведений без разрешения может нарушать закон и условия использования YouTube. Не распространяйте скачанные файлы.

---

## English (short)

**YT Music Grabber** — a local web app (FastAPI + yt-dlp + FFmpeg) to download audio from YouTube as MP3 / M4A / FLAC / WAV with embedded cover art and tags. Search by song name, paste links, videos or playlists, watch progress, and play or delete your downloads in the built-in library.

```bash
git clone https://github.com/evilarlan13/yt-music-grabber.git
cd yt-music-grabber
python -m pip install -r requirements.txt
python server.py            # opens http://127.0.0.1:8765
```

Or with Docker: `docker compose up -d --build`. On Windows you can simply double-click `start.bat`.

For personal use only — download content you own or are allowed to download. The app is a local tool; GitHub Pages cannot host its Python backend.
