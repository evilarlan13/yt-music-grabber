/* ==========================================================================
   YT Music Grabber — клиентская логика
   ========================================================================== */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const ICON = {
  download: `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12"/><path d="m7 11 5 5 5-5"/><path d="M5 21h14"/></svg>`,
  folder: `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>`,
  play: `<svg class="ico" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.3v13.4l11-6.7z"/></svg>`,
  pause: `<svg class="ico" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6.5" y="5" width="4" height="14" rx="1.2"/><rect x="13.5" y="5" width="4" height="14" rx="1.2"/></svg>`,
  trash: `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16"/><path d="M9 7V4.5h6V7"/><path d="m6.5 7 1 12.5h9L17.5 7"/><path d="M10 11v5.5M14 11v5.5"/></svg>`,
  close: `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>`,
  note: `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 17.5V6.2l10-2v11.3"/><circle cx="6.5" cy="17.5" r="2.5"/><circle cx="16.5" cy="15.5" r="2.5"/></svg>`,
};

const FORMAT_HINTS = {
  mp3: () => `MP3 ${state.quality} kbps · обложка и теги внутри`,
  m4a: () => "M4A (AAC) · лучшее доступное качество",
  flac: () => "FLAC · без потерь (файл больше)",
  wav: () => "WAV · без сжатия (самый большой файл)",
};

const state = {
  format: "mp3",
  quality: "192",
  results: null,
  selected: new Set(),
  jobs: [],
  jobsKey: "",
  jobsLoaded: false,
  seenDone: new Set(),
  seenError: new Set(),
  lib: [],
  libQuery: "",
  playingName: null,
  searching: false,
};

/* --------------------------------------------------------------------------
   Вспомогательные функции
   -------------------------------------------------------------------------- */

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}

function fmtDuration(sec) {
  if (sec == null || Number.isNaN(Number(sec))) return "";
  sec = Math.round(Number(sec));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function fmtSize(bytes) {
  if (bytes == null || Number.isNaN(Number(bytes))) return "";
  const units = ["Б", "КБ", "МБ", "ГБ"];
  let value = Number(bytes);
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i += 1;
  }
  const digits = i === 0 || value >= 100 ? 0 : 1;
  return `${value.toFixed(digits).replace(".", ",")} ${units[i]}`;
}

function fmtViews(n) {
  if (!n) return "";
  if (n >= 1e6) return `${(n / 1e6).toFixed(1).replace(".", ",").replace(",0", "")} млн просмотров`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} тыс. просмотров`;
  return `${n} просмотров`;
}

function fmtSpeed(bytesPerSec) {
  return bytesPerSec ? `${fmtSize(bytesPerSec)}/с` : "";
}

function fmtEta(sec) {
  if (sec == null) return "";
  sec = Math.round(Number(sec));
  if (sec < 60) return `${sec} с`;
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
}

function fmtDate(ts) {
  const d = new Date(Number(ts) * 1000);
  if (Number.isNaN(d.getTime())) return "";
  const time = d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === new Date().toDateString()) return `сегодня, ${time}`;
  return `${d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" })}, ${time}`;
}

function formatName(format, quality) {
  const f = String(format || "mp3").toUpperCase();
  return format === "mp3" ? `${f} ${quality} kbps` : f;
}

function formatLabel() {
  return formatName(state.format, state.quality);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let data = null;
  try {
    data = await res.json();
  } catch (_) {
    /* тело не JSON */
  }
  if (!res.ok) {
    let message = (data && typeof data.detail === "string" && data.detail) || `Ошибка ${res.status}`;
    if (data && Array.isArray(data.detail)) message = "Некорректные данные запроса";
    throw new Error(message);
  }
  return data;
}

function toast(message, kind = "info") {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  el.textContent = message;
  box.appendChild(el);
  requestAnimationFrame(() => el.classList.add("show"));
  setTimeout(() => {
    el.classList.remove("show");
    setTimeout(() => el.remove(), 320);
  }, kind === "error" ? 6500 : 3200);
}

function isActive(job) {
  return job.status === "queued" || job.status === "downloading" || job.status === "processing";
}

/* --------------------------------------------------------------------------
   Формат и качество
   -------------------------------------------------------------------------- */

function setFormat(fmt, { persist = true } = {}) {
  if (!["mp3", "m4a", "flac", "wav"].includes(fmt)) fmt = "mp3";
  state.format = fmt;
  $$("#formatSeg button").forEach((b) => b.classList.toggle("active", b.dataset.format === fmt));
  $("#qualityGroup").style.display = fmt === "mp3" ? "" : "none";
  $("#optHint").textContent = FORMAT_HINTS[fmt]();
  if (persist) {
    try {
      localStorage.setItem("ytm.format", fmt);
    } catch (_) {}
  }
  renderResults();
}

function setQuality(quality, { persist = true } = {}) {
  if (!["320", "192", "128"].includes(String(quality))) quality = "192";
  state.quality = String(quality);
  $$("#qualitySeg button").forEach((b) => b.classList.toggle("active", b.dataset.quality === state.quality));
  if (state.format === "mp3") $("#optHint").textContent = FORMAT_HINTS.mp3();
  if (persist) {
    try {
      localStorage.setItem("ytm.quality", state.quality);
    } catch (_) {}
  }
  renderResults();
}

/* --------------------------------------------------------------------------
   Поиск и результаты
   -------------------------------------------------------------------------- */

function setSearching(on) {
  state.searching = on;
  const btn = $("#searchBtn");
  btn.disabled = on;
  btn.querySelector(".btn-label").textContent = on ? "Ищем…" : "Найти";
  btn.querySelector(".spinner").hidden = !on;
}

async function doSearch(event) {
  if (event) event.preventDefault();
  if (state.searching) return;
  const input = $("#queryInput");
  const query = input.value.trim();
  if (!query) {
    toast("Введите название песни или вставьте ссылку на YouTube", "error");
    input.focus();
    return;
  }
  setSearching(true);
  try {
    const data = await api("/api/search", { method: "POST", body: JSON.stringify({ query }) });
    state.results = data;
    state.selected = data.kind === "playlist" ? new Set(data.entries.map((e) => e.url)) : new Set();
    renderResults();
    const box = $("#results");
    const rect = box.getBoundingClientRect();
    if (rect.top > window.innerHeight * 0.55 || rect.top < 0) {
      box.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  } catch (err) {
    toast(err.message || "Не удалось выполнить поиск", "error");
  } finally {
    setSearching(false);
  }
}

function closeResults() {
  state.results = null;
  state.selected.clear();
  const box = $("#results");
  box.hidden = true;
  box.innerHTML = "";
}

function thumbTag(entry) {
  const fallback = entry.id ? `https://i.ytimg.com/vi/${esc(entry.id)}/mqdefault.jpg` : "";
  const src = entry.thumbnail || fallback;
  return `<img src="${esc(src)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.onerror=null;this.src='${fallback}'">`;
}

function downloadButton(url, title, short = false) {
  return `<button class="btn btn-download" type="button" data-dl-url="${esc(url)}" data-dl-title="${esc(title)}" title="Скачать ${esc(formatLabel())}">
    ${ICON.download}${short ? `<span class="dl-short">Скачать</span>` : `Скачать ${esc(formatLabel())}`}
  </button>`;
}

function trackListHtml(entries, { checkable = false } = {}) {
  return entries
    .map((t, i) => {
      const pick = checkable
        ? `<label class="check" title="Выбрать трек"><input type="checkbox" class="pick" data-url="${esc(t.url)}" ${state.selected.has(t.url) ? "checked" : ""}><span class="check-box"></span></label>`
        : `<div class="track-index">${i + 1}</div>`;
      return `<div class="track card">
        ${pick}
        <div class="track-thumb">
          ${thumbTag(t)}
          ${t.duration ? `<span class="badge badge-sm">${fmtDuration(t.duration)}</span>` : ""}
        </div>
        <div class="track-main">
          <div class="track-title" title="${esc(t.title)}">${esc(t.title)}</div>
          <div class="track-meta">${esc(t.uploader || "YouTube")}${t.views ? ` · ${fmtViews(t.views)}` : ""}</div>
        </div>
        ${downloadButton(t.url, t.title, true)}
      </div>`;
    })
    .join("");
}

function renderResults() {
  const box = $("#results");
  const data = state.results;
  if (!data) {
    box.hidden = true;
    box.innerHTML = "";
    return;
  }
  box.hidden = false;

  if (data.kind === "video") {
    const v = data.video;
    box.innerHTML = `
      <article class="card video-card">
        <div class="thumb-wrap">
          ${thumbTag(v)}
          ${v.duration ? `<span class="badge">${fmtDuration(v.duration)}</span>` : ""}
          ${v.live ? `<span class="badge badge-live">LIVE</span>` : ""}
        </div>
        <div class="video-info">
          <span class="eyebrow">Видео найдено</span>
          <h2 class="video-title">${esc(v.title)}</h2>
          <p class="video-meta">${esc(v.uploader || "YouTube")}${v.views ? ` · ${fmtViews(v.views)}` : ""}</p>
          <div class="video-actions">
            ${downloadButton(v.url, v.title)}
          </div>
        </div>
      </article>`;
    return;
  }

  if (data.kind === "search") {
    box.innerHTML = `
      <div class="section-head">
        <h2>Результаты поиска <span class="count">${data.entries.length}</span></h2>
        <button class="link-btn" type="button" id="closeResults">Скрыть</button>
      </div>
      <div class="track-list">${trackListHtml(data.entries)}</div>`;
    return;
  }

  if (data.kind === "playlist") {
    const pl = data.playlist;
    box.innerHTML = `
      <article class="card playlist-head">
        <img class="pl-thumb" src="${esc(pl.thumbnail || "")}" alt="" referrerpolicy="no-referrer" onerror="this.onerror=null;this.src='${esc(data.entries[0]?.thumbnail || "")}'">
        <div class="pl-info">
          <span class="eyebrow">Плейлист</span>
          <h2>${esc(pl.title)}</h2>
          <p class="video-meta">${esc(pl.uploader || "")}${pl.uploader ? " · " : ""}${pl.count} видео${data.truncated ? ` · показаны первые ${data.entries.length}` : ""}</p>
          <div class="pl-actions">
            <button class="btn btn-primary" type="button" id="dlSelectedBtn"></button>
            <button class="link-btn" type="button" id="selectAllBtn"></button>
            <button class="link-btn" type="button" id="closeResults">Скрыть</button>
          </div>
        </div>
      </article>
      <div class="track-list">${trackListHtml(data.entries, { checkable: true })}</div>`;
    updatePlaylistButtons();
  }
}

function updatePlaylistButtons() {
  const data = state.results;
  if (!data || data.kind !== "playlist") return;
  const total = data.entries.length;
  const n = state.selected.size;
  const btn = $("#dlSelectedBtn");
  if (btn) {
    btn.disabled = n === 0;
    btn.innerHTML = n
      ? `${ICON.download} Скачать выбранное (${n}) · ${esc(formatLabel())}`
      : "Выберите треки";
  }
  const all = $("#selectAllBtn");
  if (all) all.textContent = n >= total ? "Снять выделение" : "Выбрать все";
}

function toggleSelectAll() {
  const data = state.results;
  if (!data || data.kind !== "playlist") return;
  if (state.selected.size >= data.entries.length) state.selected.clear();
  else state.selected = new Set(data.entries.map((e) => e.url));
  renderResults();
}

function downloadSelected() {
  const data = state.results;
  if (!data || data.kind !== "playlist") return;
  const items = data.entries
    .filter((e) => state.selected.has(e.url))
    .map((e) => ({ url: e.url, title: e.title }));
  if (!items.length) {
    toast("Отметьте хотя бы один трек", "error");
    return;
  }
  requestDownload(items);
}

/* --------------------------------------------------------------------------
   Очередь загрузок
   -------------------------------------------------------------------------- */

async function requestDownload(items) {
  if (!items || !items.length) return;
  try {
    const data = await api("/api/download", {
      method: "POST",
      body: JSON.stringify({ items, format: state.format, quality: state.quality }),
    });
    const count = data.jobs ? data.jobs.length : items.length;
    toast(count > 1 ? `Добавлено в очередь: ${count}` : "Добавлено в очередь", "success");
    await refreshJobs(true);
  } catch (err) {
    toast(err.message || "Не удалось начать загрузку", "error");
  }
}

function jobRowHtml() {
  return `
    <div class="q-status">
      <svg class="q-ic q-ic-wait ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>
      <span class="q-spin q-ic"></span>
      <svg class="q-ic q-ic-done ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>
      <svg class="q-ic q-ic-err ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 8v5"/><path d="M10.3 3.9 2.6 17.4A2 2 0 0 0 4.3 20.5h15.4a2 2 0 0 0 1.7-3.1L13.7 3.9a2 2 0 0 0-3.4 0z"/><circle cx="12" cy="16.6" r="0.6" fill="currentColor" stroke="none"/></svg>
    </div>
    <div class="q-body">
      <div class="q-top"><div class="q-title"></div><div class="q-pct"></div></div>
      <div class="q-bar"><span class="q-fill"></span></div>
      <div class="q-meta"><span class="q-state"></span><span class="q-stats"></span></div>
    </div>
    <div class="q-actions">
      <button class="icon-btn q-folder" type="button" data-action="folder" title="Показать в папке" aria-label="Показать в папке" hidden>${ICON.folder}</button>
      <button class="icon-btn danger q-remove" type="button" data-action="remove" title="Убрать из списка" aria-label="Убрать из списка">${ICON.close}</button>
    </div>`;
}

function updateJobRow(el, job) {
  el.dataset.status = job.status;
  el.querySelector(".q-title").textContent = job.title || "Определение названия…";
  const pct = el.querySelector(".q-pct");
  const stateEl = el.querySelector(".q-state");
  const stats = el.querySelector(".q-stats");
  const fill = el.querySelector(".q-fill");
  const fmt = formatName(job.format, job.quality);

  if (job.status === "queued") {
    fill.style.width = "0%";
    pct.textContent = "";
    stateEl.textContent = "В очереди";
    stats.textContent = fmt;
  } else if (job.status === "downloading") {
    const p = Math.max(0, Math.min(95, Number(job.progress) || 0));
    fill.style.width = `${p}%`;
    pct.textContent = `${Math.round(p)}%`;
    stateEl.textContent = "Скачивание…";
    stats.textContent = [fmt, fmtSpeed(job.speed), job.eta != null ? `осталось ${fmtEta(job.eta)}` : ""].filter(Boolean).join(" · ");
  } else if (job.status === "processing") {
    fill.style.width = "97%";
    pct.textContent = "…";
    stateEl.textContent = "Конвертация, обложка, теги…";
    stats.textContent = fmt;
  } else if (job.status === "done") {
    fill.style.width = "100%";
    pct.textContent = "Готово";
    stateEl.textContent = "Сохранено";
    stats.textContent = [fmt, job.size ? fmtSize(job.size) : ""].filter(Boolean).join(" · ");
  } else {
    fill.style.width = "0%";
    pct.textContent = "Ошибка";
    stateEl.textContent = job.error || "Не удалось скачать";
    stats.textContent = fmt;
  }

  const folderBtn = el.querySelector(".q-folder");
  folderBtn.hidden = !(job.status === "done" && job.filename);
  const removeBtn = el.querySelector(".q-remove");
  const busy = job.status === "downloading" || job.status === "processing";
  removeBtn.hidden = busy;
  removeBtn.title = job.status === "queued" ? "Отменить" : "Убрать из списка";
}

function renderQueue() {
  const jobs = state.jobs;
  const section = $("#queueSection");
  const list = $("#queueList");
  section.hidden = jobs.length === 0;
  if (!jobs.length) {
    list.innerHTML = "";
    return;
  }
  const active = jobs.filter(isActive).length;
  $("#queueCount").textContent = active ? `${active} в работе` : `всего: ${jobs.length}`;

  const ids = new Set(jobs.map((j) => j.id));
  $$(".q-item", list).forEach((el) => {
    if (!ids.has(el.dataset.id)) el.remove();
  });

  jobs.forEach((job, index) => {
    let el = $$(".q-item", list).find((node) => node.dataset.id === job.id);
    if (!el) {
      el = document.createElement("div");
      el.className = "q-item card";
      el.dataset.id = job.id;
      el.innerHTML = jobRowHtml();
    }
    updateJobRow(el, job);
    const current = list.children[index];
    if (current !== el) list.insertBefore(el, current || null);
  });
}

async function refreshJobs(force = false) {
  let data;
  try {
    data = await api("/api/jobs");
  } catch (_) {
    return;
  }
  const jobs = data.jobs || [];
  const newlyDone = [];
  const newlyFailed = [];
  const firstLoad = !state.jobsLoaded;
  for (const job of jobs) {
    if (!firstLoad) {
      if (job.status === "done" && !state.seenDone.has(job.id)) newlyDone.push(job);
      if (job.status === "error" && !state.seenError.has(job.id)) newlyFailed.push(job);
    }
    if (job.status === "done") state.seenDone.add(job.id);
    if (job.status === "error") state.seenError.add(job.id);
  }
  state.jobsLoaded = true;

  const key = jobs
    .map((j) =>
      [
        j.id,
        j.status,
        Math.round((Number(j.progress) || 0) * 10),
        j.speed ? Math.round(j.speed / 1024) : 0,
        j.eta ?? "",
        j.size ?? "",
        j.filename || "",
        j.error || "",
        j.title || "",
      ].join("|")
    )
    .join(";");

  if (force || key !== state.jobsKey) {
    state.jobsKey = key;
    state.jobs = jobs;
    renderQueue();
  }

  if (newlyDone.length) {
    if (newlyDone.length === 1) toast(`Готово: ${newlyDone[0].title || "трек"}`, "success");
    else toast(`Готово треков: ${newlyDone.length}`, "success");
    await refreshLibrary();
  }
  newlyFailed.slice(0, 2).forEach((job) => toast(job.error || "Не удалось скачать трек", "error"));
  if (newlyFailed.length > 2) toast(`Ещё ошибок: ${newlyFailed.length - 2}`, "error");
}

async function dismissJob(id) {
  try {
    await api(`/api/jobs/${encodeURIComponent(id)}`, { method: "DELETE" });
    await refreshJobs(true);
  } catch (err) {
    toast(err.message || "Не удалось убрать задачу", "error");
  }
}

async function clearFinishedJobs() {
  try {
    await api("/api/jobs/clear", { method: "POST", body: "{}" });
    await refreshJobs(true);
  } catch (err) {
    toast(err.message || "Не удалось очистить список", "error");
  }
}

/* --------------------------------------------------------------------------
   Медиатека
   -------------------------------------------------------------------------- */

async function refreshLibrary() {
  try {
    const data = await api("/api/library");
    state.lib = data.items || [];
    state.playingName = null;
    renderLibrary();
  } catch (_) {
    /* сервер недоступен — оставляем как есть */
  }
}

function libRow(item) {
  const name = esc(item.name);
  return `
    <div class="lib-item card" data-name="${name}">
      <div class="lib-icon" aria-hidden="true">${ICON.note}<span class="lib-ext">${esc(String(item.ext || "").toUpperCase())}</span></div>
      <div class="lib-main">
        <div class="lib-title" title="${name}">${esc(item.title)}</div>
        <div class="lib-meta">${fmtSize(item.size)} · ${fmtDate(item.mtime)}</div>
        <div class="lib-audio-slot"></div>
      </div>
      <div class="lib-actions">
        <button class="icon-btn play-btn" type="button" data-action="play" title="Слушать" aria-label="Слушать">${ICON.play}</button>
        <button class="icon-btn" type="button" data-action="folder" title="Показать в папке" aria-label="Показать в папке">${ICON.folder}</button>
        <a class="icon-btn" href="/api/library/${encodeURIComponent(item.name)}?dl=1" download="${name}" title="Скачать файл" aria-label="Скачать файл">${ICON.download}</a>
        <button class="icon-btn danger" type="button" data-action="delete" title="Удалить" aria-label="Удалить">${ICON.trash}</button>
      </div>
    </div>`;
}

function renderLibrary() {
  const list = $("#libraryList");
  const empty = $("#libraryEmpty");
  $("#libCount").textContent = String(state.lib.length);

  if (!state.lib.length) {
    list.innerHTML = "";
    empty.hidden = false;
    return;
  }
  empty.hidden = true;

  const q = state.libQuery.trim().toLowerCase();
  const items = q
    ? state.lib.filter((it) => it.title.toLowerCase().includes(q) || it.name.toLowerCase().includes(q))
    : state.lib;

  if (!items.length) {
    list.innerHTML = `<div class="empty">Ничего не найдено по запросу «${esc(state.libQuery.trim())}»</div>`;
    return;
  }
  list.innerHTML = items.map(libRow).join("");
}

function resetPlayButton(row) {
  if (!row) return;
  row.classList.remove("playing");
  const btn = row.querySelector(".play-btn");
  if (btn) {
    btn.innerHTML = ICON.play;
    btn.title = "Слушать";
    btn.setAttribute("aria-label", "Слушать");
  }
}

function stopCurrentAudio() {
  const list = $("#libraryList");
  const audio = list.querySelector(".lib-audio");
  if (audio) {
    const row = audio.closest(".lib-item");
    state.playingName = null;
    try {
      audio.pause();
      // сбрасываем источник, чтобы браузер отпустил файл (иначе Windows не даст его удалить)
      audio.removeAttribute("src");
      audio.load();
    } catch (_) {}
    audio.remove();
    resetPlayButton(row);
  }
  state.playingName = null;
}

function togglePlay(name, row) {
  const current = state.playingName;
  stopCurrentAudio();
  if (current === name) return;

  const slot = row.querySelector(".lib-audio-slot");
  const audio = document.createElement("audio");
  audio.className = "lib-audio";
  audio.controls = true;
  audio.autoplay = true;
  audio.preload = "auto";
  audio.src = `/api/library/${encodeURIComponent(name)}`;
  slot.appendChild(audio);

  row.classList.add("playing");
  const btn = row.querySelector(".play-btn");
  btn.innerHTML = ICON.pause;
  btn.title = "Остановить";
  btn.setAttribute("aria-label", "Остановить");
  state.playingName = name;

  audio.addEventListener("ended", () => {
    if (state.playingName === name) stopCurrentAudio();
  });
  audio.addEventListener("error", () => {
    if (state.playingName === name) stopCurrentAudio();
    toast("Не удалось воспроизвести файл", "error");
  });
  audio.play().catch(() => {});
}

async function deleteTrack(name) {
  if (!window.confirm(`Удалить «${name}»?\nФайл будет удалён с диска без возможности восстановления.`)) return;
  try {
    if (state.playingName === name) stopCurrentAudio();
    await api(`/api/library/${encodeURIComponent(name)}`, { method: "DELETE" });
    toast("Файл удалён", "success");
    await refreshLibrary();
  } catch (err) {
    toast(err.message || "Не удалось удалить файл", "error");
  }
}

async function openFolder(name = null) {
  try {
    await api("/api/open-folder", { method: "POST", body: JSON.stringify(name ? { name } : {}) });
  } catch (err) {
    toast(err.message || "Не удалось открыть папку", "error");
  }
}

/* --------------------------------------------------------------------------
   События
   -------------------------------------------------------------------------- */

function bindEvents() {
  $("#searchForm").addEventListener("submit", doSearch);

  const queryInput = $("#queryInput");
  const clearBtn = $("#clearBtn");
  queryInput.addEventListener("input", () => {
    clearBtn.hidden = !queryInput.value;
  });
  clearBtn.addEventListener("click", () => {
    queryInput.value = "";
    clearBtn.hidden = true;
    queryInput.focus();
  });

  $("#formatSeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-format]");
    if (btn) setFormat(btn.dataset.format);
  });
  $("#qualitySeg").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-quality]");
    if (btn) setQuality(btn.dataset.quality);
  });

  $("#results").addEventListener("click", (e) => {
    const dl = e.target.closest(".btn-download");
    if (dl) {
      requestDownload([{ url: dl.dataset.dlUrl, title: dl.dataset.dlTitle }]);
      return;
    }
    if (e.target.closest("#dlSelectedBtn")) downloadSelected();
    else if (e.target.closest("#selectAllBtn")) toggleSelectAll();
    else if (e.target.closest("#closeResults")) closeResults();
  });

  $("#results").addEventListener("change", (e) => {
    const cb = e.target.closest(".pick");
    if (!cb) return;
    if (cb.checked) state.selected.add(cb.dataset.url);
    else state.selected.delete(cb.dataset.url);
    updatePlaylistButtons();
  });

  $("#queueList").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    const row = btn.closest(".q-item");
    if (!row) return;
    if (btn.dataset.action === "remove") {
      dismissJob(row.dataset.id);
    } else if (btn.dataset.action === "folder") {
      const job = state.jobs.find((j) => j.id === row.dataset.id);
      if (job && job.filename) openFolder(job.filename);
    }
  });

  $("#clearQueueBtn").addEventListener("click", clearFinishedJobs);
  $("#openFolderBtn").addEventListener("click", () => openFolder());
  $("#refreshLibBtn").addEventListener("click", refreshLibrary);

  $("#libFilter").addEventListener("input", (e) => {
    state.libQuery = e.target.value;
    stopCurrentAudio();
    renderLibrary();
  });

  $("#libraryList").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    const row = btn.closest(".lib-item");
    if (!row) return;
    const name = row.dataset.name;
    const action = btn.dataset.action;
    if (action === "play") togglePlay(name, row);
    else if (action === "folder") openFolder(name);
    else if (action === "delete") deleteTrack(name);
  });
}

async function loadConfig() {
  try {
    const cfg = await api("/api/config");
    const dirPath = $("#dirPath");
    dirPath.textContent = cfg.download_dir;
    $("#dirChip").title = `Папка для сохранения: ${cfg.download_dir}`;
    if (!cfg.ffmpeg) toast("FFmpeg не найден в PATH — конвертация в MP3 работать не будет", "error");
  } catch (_) {
    /* не критично */
  }
}

async function init() {
  try {
    const savedFormat = localStorage.getItem("ytm.format");
    const savedQuality = localStorage.getItem("ytm.quality");
    if (savedQuality && ["320", "192", "128"].includes(savedQuality)) state.quality = savedQuality;
    setFormat(savedFormat || "mp3", { persist: false });
    setQuality(state.quality, { persist: false });
  } catch (_) {
    setFormat("mp3", { persist: false });
  }

  bindEvents();
  await Promise.all([loadConfig(), refreshJobs(true), refreshLibrary()]);
  setInterval(() => refreshJobs(false), 700);
  queryInputFocus();
}

function queryInputFocus() {
  const input = $("#queryInput");
  if (input && !input.value) input.focus({ preventScroll: true });
}

document.addEventListener("DOMContentLoaded", init);
