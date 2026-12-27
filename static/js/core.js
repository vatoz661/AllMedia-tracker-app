/* ============================================================
   Medya Günlüğü — Core State, Constants & Shared Utilities
   ============================================================ */

import { icon, iconHtml } from "./icons.js";

export const actions = {};

const CATEGORIES = {
  game:    { label: "Oyunlar",  singular: "Oyun",    icon: icon("stadia_controller"), iconName: "stadia_controller", color: "#38bdf8", grad: ["#0284c7", "#312e81"], unit: "saat",  activeVerb: "Oynuyorum", metaLabel: "Platform",         metaPlaceholder: "PC, Steam, PS5, Switch..." },
  movie:   { label: "Filmler",  singular: "Film",    icon: icon("movie"),             iconName: "movie",             color: "#f43f5e", grad: ["#e11d48", "#4c1d95"], unit: "dk",    activeVerb: "İzliyorum", metaLabel: "Yönetmen / Yer",   metaPlaceholder: "Yönetmen veya platform..." },
  series:  { label: "Diziler",  singular: "Dizi",    icon: icon("tv"),                iconName: "tv",                color: "#a855f7", grad: ["#9333ea", "#1e3a8a"], unit: "bölüm", activeVerb: "İzliyorum", metaLabel: "Platform / Sezon", metaPlaceholder: "Netflix, HBO, 2. Sezon..." },
  anime:   { label: "Animeler", singular: "Anime",   icon: icon("auto_awesome"),      iconName: "auto_awesome",      color: "#ec4899", grad: ["#db2777", "#3b0764"], unit: "bölüm", activeVerb: "İzliyorum", metaLabel: "Stüdyo / Sezon",   metaPlaceholder: "Madhouse, MAPPA..." },
  manga:   { label: "Mangalar", singular: "Manga",   icon: icon("comic_bubble"),      iconName: "comic_bubble",      color: "#f59e0b", grad: ["#d97706", "#7c2d12"], unit: "bölüm", activeVerb: "Okuyorum",  metaLabel: "Yazar / Çizer",    metaPlaceholder: "Takehiko Inoue, Kentaro Miura..." },
  book:    { label: "Kitaplar", singular: "Kitap",   icon: icon("book_2"),            iconName: "book_2",            color: "#10b981", grad: ["#059669", "#064e3b"], unit: "sayfa", activeVerb: "Okuyorum",  metaLabel: "Yazar / Yayınevi", metaPlaceholder: "Frank Herbert, İthaki..." },
  youtube: { label: "YouTube",  singular: "YouTube", icon: icon("smart_display"),     iconName: "smart_display",     color: "#ef4444", grad: ["#dc2626", "#450a0a"], unit: "dk",    activeVerb: "İzliyorum", metaLabel: "Kanal",            metaPlaceholder: "Kanal adı..." },
};

const DRAMA_CAT_META = {
  label: "Drama & Skandal",
  singular: "Drama",
  icon: icon("local_fire_department"),
  iconName: "local_fire_department",
  color: "#f97316",
  grad: ["#ea580c", "#7f1d1d"],
};

const CLASSIC_CATEGORIES = ["game", "movie", "series", "anime", "manga", "book"];

const STATUS_META = {
  in_progress: { label: "Devam Ediyor", icon: icon("play_circle"),  iconName: "play_circle" },
  completed:   { label: "Bitirdim",     icon: icon("check_circle"), iconName: "check_circle" },
  planned:     { label: "Planlıyorum",  icon: icon("bookmark"),     iconName: "bookmark" },
  on_hold:     { label: "Beklemede",    icon: icon("pause_circle"), iconName: "pause_circle" },
  dropped:     { label: "Bıraktım",     icon: icon("cancel"),       iconName: "cancel" },
};

const PRIORITY_META = {
  high:   { label: "Çok Bekliyorum", short: "Çok Beklenen",  icon: icon("local_fire_department"), iconName: "local_fire_department", rank: 3, color: "#f97316" },
  medium: { label: "İlgimi Çekiyor", short: "İlgimi Çekiyor", icon: icon("star"),                 iconName: "star",                  rank: 2, color: "#38bdf8" },
  low:    { label: "Belki Bakarım",  short: "Belki",          icon: icon("visibility"),           iconName: "visibility",            rank: 1, color: "#94a3b8" },
};

function getPriorityMeta(prio) {
  return PRIORITY_META[prio] || PRIORITY_META.medium;
}

const MONTHS_TR = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];
const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const DEFAULT_TIERS = [
  { id: "S", label: "S", color: "#ff595e" },
  { id: "A", label: "A", color: "#ff924c" },
  { id: "B", label: "B", color: "#ffca3a" },
  { id: "C", label: "C", color: "#8ac926" },
  { id: "D", label: "D", color: "#1982c4" },
  { id: "F", label: "F", color: "#8b5cf6" },
];

const EXTRA_TIER_COLORS = ["#ec4899", "#14b8a6", "#f97316", "#64748b", "#ef4444", "#22c55e"];

const AWARD_TEMPLATES = {
  mixed: [
    { icon: "trophy", title: "Yılın En İyisi (Genel)" },
    { icon: "stadia_controller", title: "Yılın Oyunu (GOTY)" },
    { icon: "movie", title: "Yılın Filmi" },
    { icon: "tv", title: "Yılın Dizisi" },
    { icon: "auto_awesome", title: "Yılın Animesi" },
    { icon: "comic_bubble", title: "Yılın Mangası" },
    { icon: "book_2", title: "Yılın Kitabı" },
    { icon: "diamond", title: "Yılın Gizli Hazinesi" },
  ],
  game_awards: [
    { icon: "trophy", title: "Yılın Oyunu (GOTY)" },
    { icon: "menu_book", title: "En İyi Hikaye / Anlatım" },
    { icon: "palette", title: "En İyi Sanat Yönetimi" },
    { icon: "music_note", title: "En İyi Müzik / Soundtrack" },
    { icon: "swords", title: "En İyi Aksiyon / Oynanış" },
    { icon: "workspace_premium", title: "En İyi Boss / Unutulmaz An" },
    { icon: "diamond", title: "En İyi Bağımsız (Indie) Oyun" },
    { icon: "local_fire_department", title: "En Çok Saat Gömdüğüm Oyun" },
  ],
  anime_manga: [
    { icon: "workspace_premium", title: "Yılın Animesi" },
    { icon: "comic_bubble", title: "Yılın Mangası" },
    { icon: "palette", title: "En İyi Animasyon / Çizim" },
    { icon: "music_note", title: "En İyi Opening / OST" },
    { icon: "swords", title: "En İyi Dövüş Sahnesi" },
    { icon: "favorite", title: "En Duygusal Bölüm / Final" },
  ],
  fun_personal: [
    { icon: "psychology", title: "En Büyük Sürpriz / Plot Twist" },
    { icon: "favorite", title: "En Çok Duygulandıran" },
    { icon: "sentiment_very_satisfied", title: "En Çok Güldüren" },
    { icon: "local_fire_department", title: "Başından Kalkamadığım Yapım" },
    { icon: "diamond", title: "Beklediğimden Çok Daha İyi Çıkan" },
    { icon: "heart_broken", title: "Yılın Hayal Kırıklığı" },
  ],
  drama_year: [
    { icon: "local_fire_department", title: "Yılın En Büyük Draması" },
    { icon: "mic", title: "Yılın En Kötü Özür Videosu" },
    { icon: "psychology", title: "En Büyük İfşa / Plot Twist" },
    { icon: "theaters", title: "En Uzun Süren Kaos" },
    { icon: "balance", title: "En Tatmin Edici Sonuç" },
  ],
};

const state = {
  entries: [],
  currentView: "dashboard",
  libraryCategory: "all",
  libraryStatus: "all",
  libraryYear: "all",
  libraryPlatform: "all",
  libraryTag: "all",
  libraryMinRating: "all",
  librarySubCat: "all",
  libraryPriority: "all",
  libraryAdvFiltersOpen: false,
  librarySort: "updated_desc",
  libraryFavOnly: false,
  libraryMode: "grid", // grid | table
  searchQuery: "",

  // Tier list state
  tierYear: String(new Date().getFullYear()),
  tierCategory: "all",
  tierScope: "completed",
  tierTitle: "",
  tiers: structuredClone(DEFAULT_TIERS),
  placements: {},
  tierSaveTimer: null,
  dragEntryId: null,

  // Stats state
  statsYear: String(new Date().getFullYear()),

  // Personal Awards state
  awardsListKey: `year:${new Date().getFullYear()}`,
  awardsCustomLists: [],
  awardsTitle: "",
  awardsSubtitle: "",
  awardsItems: [],
  awardsSaveTimer: null,
  editingAwardId: null,
  awardModalMode: "winner", // winner | nominees
  awardDraftWinnerId: null,
  awardDraftNomineeIds: [],

  // Modal state
  modalCategory: "game",
  editingId: null,

  // Search engines per category (Issue #3)
  searchEngines: {},
  defaultSearchEngines: {},
  settingsSeCategory: "game",

  // Episode Rating & Heatmap state
  epEntry: null,
  epList: [],
  epStats: null,
  epViewMode: "heatmap", // heatmap | list
  epSelectedKey: null,   // "season:episode_number"
  epSettings: {
    fetch_titles: true,
    fetch_dates_runtime: true,
    fetch_filler: true,
    tmdb_api_key: "",
    tmdb_language: "tr-TR",
  },

  // YouTube Archive state
  ytSearch: "",
  ytTag: "all",
  ytYear: "all",
  ytSort: "updated_desc",
  ytFavOnly: false,
  editingYtId: null,

  // GIF Vault state
  gifs: [],
  gifSearch: "",
  gifTag: "all",
  gifFavOnly: false,
  gifPerfMode: localStorage.getItem("medya_gif_perf") === "1",
  editingGifId: null,

  // Drama & Scandal Tracker state
  dramas: [],
  dramaSearch: "",
  dramaPlatform: "all",
  dramaStatus: "all",
  dramaSort: "updated_desc",
  dramaFavOnly: false,
  activeDramaId: null,
  activeDramaDetail: null,
  dramaStageFilter: "all",
  editingDramaId: null,
  editingDramaEventId: null,

  // Classic App Preferences & Language (TR / EN)
  prefs: {
    language: "tr",
    theme: "dark",
    card_density: "normal",
    font_scale: "normal",
    layout_mode: "auto",
    auto_mini_sidebar: true,
    reduce_motion: false,
    startup_view: "dashboard",
    default_library_mode: "grid",
    default_library_sort: "updated_desc",
    date_format: "tr_short",
    rating_scale: "ten",
    confirm_delete: true,
  },
};


/* -------------------- Helpers -------------------- */

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function todayStr() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function formatDateTR(iso) {
  if (!iso) return "";
  const parts = iso.split("-");
  if (parts.length !== 3) return iso;
  const [y, mo, d] = parts;
  const fmt = state.prefs?.date_format || "tr_short";
  if (fmt === "iso") return `${y}-${mo}-${d}`;
  if (fmt === "dmy") return `${d}.${mo}.${y}`;
  if (fmt === "mdy") return `${mo}/${d}/${y}`;
  const mIdx = parseInt(mo, 10) - 1;
  const months = state.prefs?.language === "en" ? MONTHS_EN : MONTHS_TR;
  const mName = months[mIdx] || mo;
  return `${parseInt(d, 10)} ${mName} ${y}`;
}

function formatFlexibleReleaseTR(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return formatDateTR(s);
  const mYm = s.match(/^(\d{4})-(\d{2})$/);
  if (mYm) {
    const mIdx = parseInt(mYm[2], 10) - 1;
    const months = state.prefs?.language === "en" ? MONTHS_EN : MONTHS_TR;
    return `${months[mIdx] || mYm[2]} ${mYm[1]}`;
  }
  if (/^\d{4}$/.test(s)) return s;
  return s;
}

function calcDaysBetween(startIso, endIso) {
  if (!startIso || !endIso) return null;
  const s = new Date(startIso + "T00:00:00");
  const e = new Date(endIso + "T00:00:00");
  if (isNaN(s) || isNaN(e) || e < s) return null;
  const days = Math.round((e - s) / 86400000) + 1;
  return days;
}

function entryYear(entry) {
  if (entry.end_date && entry.end_date.length >= 4) return entry.end_date.slice(0, 4);
  if (entry.start_date && entry.start_date.length >= 4) return entry.start_date.slice(0, 4);
  if (entry.created_at && entry.created_at.length >= 4) return entry.created_at.slice(0, 4);
  return String(new Date().getFullYear());
}

function formatNumber(n) {
  const num = Number(n) || 0;
  return Number.isInteger(num) ? String(num) : num.toFixed(1).replace(/\.0$/, "");
}

function formatRatingValue(rating10) {
  const n = Number(rating10) || 0;
  if (n <= 0) return "";
  if (state.prefs?.rating_scale === "five") {
    const five = Math.round((n / 2) * 100) / 100;
    return `${Number.isInteger(five) ? five : five.toFixed(2).replace(/0$/, "")}/5`;
  }
  return formatNumber(n);
}

let coreTranslator = null;
function setCoreTranslator(fn) {
  coreTranslator = typeof fn === "function" ? fn : null;
}

function confirmIfEnabled(message) {
  if (state.prefs && state.prefs.confirm_delete === false) return true;
  const text = coreTranslator ? coreTranslator(message) : message;
  return confirm(text);
}

function getStatusLabel(status, category) {
  const en = state.prefs?.language === "en";
  if (status === "in_progress") {
    if (en) {
      if (category === "game") return "Playing";
      if (category === "manga" || category === "book") return "Reading";
      return "Watching";
    }
    if (CATEGORIES[category]) return CATEGORIES[category].activeVerb;
  }
  if (en) {
    return ({
      in_progress: "In Progress",
      completed: "Completed",
      planned: "Planned",
      on_hold: "On Hold",
      dropped: "Dropped",
    })[status] || status;
  }
  return STATUS_META[status]?.label || status;
}

function getInitials(title) {
  const words = String(title || "?").trim().split(/\s+/).filter(Boolean);
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return (words[0][0] + words[1][0]).toUpperCase();
}

function hashTitle(str) {
  let h = 0;
  for (let i = 0; i < str.length; i++) {
    h = ((h << 5) - h + str.charCodeAt(i)) | 0;
  }
  return Math.abs(h);
}

function posterGradient(entry) {
  const cat = entry.category === "drama" ? DRAMA_CAT_META : (CATEGORIES[entry.category] || CATEGORIES.game);
  const angle = 125 + (hashTitle(entry.title) % 55);
  return `linear-gradient(${angle}deg, ${cat.grad[0]}, ${cat.grad[1]})`;
}

function resolveCoverSrc(coverUrl) {
  if (!coverUrl) return "";
  if (coverUrl.startsWith("/api/") || coverUrl.startsWith("data:")) return coverUrl;
  return `/api/image-proxy?url=${encodeURIComponent(coverUrl)}`;
}

function handlePosterImgLoad(img) {
  if (!img) return;
  img.style.display = "";
  img.style.opacity = "";
  img.style.position = "";
  const fb = img.nextElementSibling;
  if (fb && fb.classList.contains("gen-poster")) {
    fb.style.display = "none";
  }
}

function handlePosterImgError(img) {
  if (!img) return;
  const step = Number(img.dataset.errStep || "0");
  const raw = img.dataset.rawCover || "";
  const fb = img.nextElementSibling && img.nextElementSibling.classList.contains("gen-poster")
    ? img.nextElementSibling
    : null;

  // Stage 1: Staggered proxy retry (keeps img rendered with opacity:0 so Gecko/Zen doesn't abort lazy fetch)
  if (step === 0 && raw) {
    img.dataset.errStep = "1";
    img.loading = "eager";
    if (fb) {
      img.style.opacity = "0";
      img.style.position = "absolute";
      fb.style.display = "flex";
    }
    const delay = 450 + Math.floor(Math.random() * 850);
    setTimeout(() => {
      if (!img.isConnected) return;
      const base = resolveCoverSrc(raw);
      if (!base) return;
      const sep = base.includes("?") ? "&" : "?";
      img.src = `${base}${sep}_r=1`;
    }, delay);
    return;
  }

  // Stage 2: Direct remote URL fallback bypassing local proxy
  if (step === 1 && /^https?:\/\//i.test(raw)) {
    img.dataset.errStep = "2";
    img.loading = "eager";
    img.referrerPolicy = "no-referrer";
    if (fb) {
      img.style.opacity = "0";
      img.style.position = "absolute";
      fb.style.display = "flex";
    }
    img.src = raw;
    return;
  }

  // Stage 3: All attempts exhausted -> show generated fallback poster cleanly
  img.dataset.errStep = "3";
  img.style.opacity = "";
  img.style.position = "";
  img.style.display = "none";
  if (fb) {
    fb.style.display = "flex";
  }
}

if (typeof window !== "undefined") {
  window.__medyaPosterLoad = handlePosterImgLoad;
  window.__medyaPosterErr = handlePosterImgError;
}

function healEntryCoverInDom(entryId, rawCoverUrl, loadedSrc = "") {
  if (!entryId || !rawCoverUrl) return;
  const selector = [
    `[data-open-id="${entryId}"] img[data-raw-cover]`,
    `[data-entry-id="${entryId}"] img[data-raw-cover]`,
    `[data-cal-open-entry="${entryId}"] img[data-raw-cover]`,
  ].join(", ");
  const nextSrc = loadedSrc || resolveCoverSrc(rawCoverUrl);
  document.querySelectorAll(selector).forEach((el) => {
    const failed = Number(el.dataset.errStep || "0") > 0 || el.style.display === "none" || el.naturalWidth === 0;
    if (failed || el.dataset.rawCover !== rawCoverUrl) {
      el.dataset.rawCover = rawCoverUrl;
      el.dataset.errStep = "0";
      el.loading = "eager";
      el.style.display = "";
      el.style.opacity = "";
      el.style.position = "";
      el.src = nextSrc;
      const fb = el.nextElementSibling;
      if (fb && fb.classList.contains("gen-poster")) {
        fb.style.display = "none";
      }
    }
  });
}

function renderPosterHtml(entry, compact = false, eager = false) {
  const cat = entry.category === "drama" ? DRAMA_CAT_META : (CATEGORIES[entry.category] || CATEGORIES.game);
  if (entry.cover_url) {
    const loadAttr = eager ? "eager" : "lazy";
    return `<img src="${esc(resolveCoverSrc(entry.cover_url))}" data-raw-cover="${esc(entry.cover_url)}" alt="${esc(entry.title)}" loading="${loadAttr}" decoding="async" referrerpolicy="no-referrer" onload="window.__medyaPosterLoad&&window.__medyaPosterLoad(this)" onerror="window.__medyaPosterErr&&window.__medyaPosterErr(this)" />
            <div class="gen-poster" style="display:none;background:${posterGradient(entry)}">
              <div class="gen-poster-top"><span>${cat.icon}</span></div>
              ${compact ? "" : `<div class="gen-poster-initials">${esc(getInitials(entry.title))}</div>`}
              <div class="gen-poster-title">${esc(entry.title)}</div>
            </div>`;
  }
  return `<div class="gen-poster" style="background:${posterGradient(entry)}">
            <div class="gen-poster-top"><span>${cat.icon}</span></div>
            ${compact ? "" : `<div class="gen-poster-initials">${esc(getInitials(entry.title))}</div>`}
            <div class="gen-poster-title">${esc(entry.title)}</div>
          </div>`;
}

function toast(msg, type = "info") {
  const wrap = $("#toastContainer");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  const toastIcons = {
    success: "check_circle",
    error: "error",
    warning: "warning",
    info: "info",
  };
  const translated = coreTranslator ? coreTranslator(msg) : msg;
  const ico = toastIcons[type] || "info";
  el.innerHTML = `${icon(ico, "ic-sm")} <span>${esc(translated)}</span>`;
  wrap.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transform = "translateY(6px)";
    el.style.transition = "all 0.2s";
    setTimeout(() => el.remove(), 220);
  }, 2800);
}

function getCsrfToken() {
  return document.querySelector('meta[name="medya-csrf"]')?.getAttribute("content") || "";
}

async function api(url, opts = {}) {
  const csrf = getCsrfToken();
  const baseHeaders = { "Content-Type": "application/json" };
  if (csrf) baseHeaders["X-Medya-Token"] = csrf;
  const res = await fetch(url, {
    ...opts,
    headers: { ...baseHeaders, ...(opts.headers || {}) },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data;
}


function loadImageForCanvas(src) {
  return new Promise((resolve) => {
    if (!src) return resolve(null);
    const img = new Image();
    img.crossOrigin = "anonymous";
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = src;
  });
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}


function openExternalUrlRaw(url) {
  if (!url) return;
  if (typeof window !== "undefined" && window.MedyaAndroid && typeof window.MedyaAndroid.openExternal === "function") {
    try {
      window.MedyaAndroid.openExternal(url);
      return;
    } catch { /* fallback below */ }
  }
  api("/api/open-external", { method: "POST", body: JSON.stringify({ url }) }).catch(() => {
    window.open(url, "_blank", "noopener,noreferrer");
  });
}

function parseTimestampToSec(tsStr) {
  const parts = tsStr.split(":").map((p) => parseInt(p, 10));
  if (parts.some((n) => isNaN(n) || n < 0)) return 0;
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  return 0;
}

function buildYoutubeTimestampUrl(sourceUrl, seconds) {
  if (!sourceUrl) return "";
  try {
    const u = new URL(sourceUrl);
    u.searchParams.set("t", `${seconds}s`);
    return u.toString();
  } catch {
    return `${sourceUrl}${sourceUrl.includes("?") ? "&" : "?"}t=${seconds}s`;
  }
}

function renderTimestampNotesHtml(notes, sourceUrl) {
  if (!notes) return "";
  const escaped = esc(notes);
  if (!sourceUrl) return escaped.replace(/\n/g, "<br/>");
  const en = state.prefs?.language === "en";
  return escaped
    .replace(/\b(\d{1,2}:\d{2}(?::\d{2})?)\b/g, (match) => {
      const secs = parseTimestampToSec(match);
      const jumpUrl = buildYoutubeTimestampUrl(sourceUrl, secs);
      const tip = en ? `Open on YouTube at ${match}` : `${match} saniyesinde YouTube'da aç`;
      return `<button type="button" class="ts-chip" data-yt-open="${esc(jumpUrl)}" title="${tip}"><i>timer</i> ${match} ↗</button>`;
    })
    .replace(/\n/g, "<br/>");
}

function parseTagsList(tagsStr) {
  return String(tagsStr || "")
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
}

function appendQuickTag(inputSel, tag) {
  const inp = $(inputSel);
  const current = parseTagsList(inp.value);
  if (!current.some((t) => t.toLowerCase() === tag.toLowerCase())) {
    current.push(tag);
    inp.value = current.join(", ");
  }
}

function formatReleaseBadgeHtml(item) {
  if (!item || !item.release_date) return "";
  const en = state.prefs?.language === "en";
  const src = item.release_source ? ` · ${esc(item.release_source)}` : "";
  if (item.release_date_kind === "next_episode") {
    const lbl = item.release_date_label
      ? `${esc(item.release_date_label)}: `
      : (en ? "Next episode: " : "Sıradaki bölüm: ");
    return `<span class="rel-date-badge next-ep"><i>tv</i> ${lbl}${esc(formatDateTR(item.release_date))}${src}</span>`;
  }
  if (item.release_date_exact) {
    return `<span class="rel-date-badge exact"><i>calendar_month</i> ${esc(formatDateTR(item.release_date))}${src}</span>`;
  }
  const approxLbl = item.release_date_label || formatDateTR(item.release_date);
  const estLbl = en ? "Estimated" : "Tahmini";
  return `<span class="rel-date-badge approx"><i>calendar_month</i> ~${esc(approxLbl)} (${estLbl})${src}</span>`;
}

function appendReleaseDateNote(textareaEl, item) {
  if (!textareaEl || !item || !item.release_date) return;
  let notePart = "";
  if (item.release_date_kind === "next_episode" && item.release_date_label) {
    notePart = item.release_date_label;
  } else if (!item.release_date_exact && item.release_date_label) {
    notePart = `Tahmini çıkış: ${item.release_date_label}`;
  }
  if (!notePart) return;
  const cur = textareaEl.value.trim();
  if (cur.toLowerCase().includes(notePart.toLowerCase())) return;
  textareaEl.value = cur ? `${cur}\n${notePart}` : notePart;
}


export {
  CATEGORIES,
  DRAMA_CAT_META,
  CLASSIC_CATEGORIES,
  STATUS_META,
  PRIORITY_META,
  getPriorityMeta,
  MONTHS_TR,
  DEFAULT_TIERS,
  EXTRA_TIER_COLORS,
  AWARD_TEMPLATES,
  state,
  $,
  $$,
  esc,
  todayStr,
  formatDateTR,
  formatFlexibleReleaseTR,
  calcDaysBetween,
  entryYear,
  formatNumber,
  formatRatingValue,
  setCoreTranslator,
  confirmIfEnabled,
  getStatusLabel,
  getInitials,
  hashTitle,
  posterGradient,
  resolveCoverSrc,
  renderPosterHtml,
  healEntryCoverInDom,
  toast,
  api,
  loadImageForCanvas,
  drawRoundedRect,
  openExternalUrlRaw,
  parseTimestampToSec,
  buildYoutubeTimestampUrl,
  renderTimestampNotesHtml,
  parseTagsList,
  appendQuickTag,
  formatReleaseBadgeHtml,
  appendReleaseDateNote,
};
