/* ============================================================
   Drama & Skandal Takip Sistemi
   - 6 Aşamalı İlerleme Şeridi + Ek Gelişme (7 Aşama)
   - Öne Çıkan "Olay Nasıl Sonuçlandı?" Kutusu
   - Çoklu Kaynak Linki + Çoklu Ekran Görüntüsü (Ctrl+V / Lightbox)
   - Kütüphane / YouTube Kaydı Bağlama + YouTube Otomatik Çekici
   - Tek Tıkla Markdown (.md) & PNG Özet Kartı Dışa Aktarım
   ============================================================ */

import {
  CATEGORIES, DRAMA_CAT_META, state, $, $$, esc, todayStr, formatDateTR,
  formatNumber, resolveCoverSrc, renderPosterHtml, loadImageForCanvas,
  drawRoundedRect, toast, api, openExternalUrlRaw, renderTimestampNotesHtml,
  parseTagsList, actions,
} from "./core.js";
import { EmptyState } from "./ui.js";

const DRAMA_STATUSES = {
  ongoing:   { label: "Devam Ediyor", icon: "<i>local_fire_department</i>", color: "#f97316" },
  cooled:    { label: "Duruldu",      icon: "<i>ac_unit</i>",               color: "#38bdf8" },
  resolved:  { label: "Sonuçlandı",   icon: "<i>balance</i>",               color: "#10b981" },
  forgotten: { label: "Unutuldu",     icon: "<i>air</i>",                   color: "#94a3b8" },
};

const DRAMA_PLATFORMS = {
  youtube: { label: "YouTube",       icon: "<i>smart_display</i>",     color: "#ef4444" },
  twitch:  { label: "Twitch / Kick", icon: "<i>live_tv</i>",           color: "#a855f7" },
  gaming:  { label: "Oyun Sektörü",  icon: "<i>stadia_controller</i>", color: "#38bdf8" },
  anime:   { label: "Anime / Manga", icon: "<i>auto_awesome</i>",      color: "#ec4899" },
  twitter: { label: "X / Sosyal",    icon: "<i>forum</i>",             color: "#60a5fa" },
  tech:    { label: "Teknoloji",     icon: "<i>computer</i>",          color: "#14b8a6" },
  music:   { label: "Müzik / Sanat", icon: "<i>music_note</i>",        color: "#f59e0b" },
  general: { label: "Genel",         icon: "<i>public</i>",            color: "#94a3b8" },
};

const DRAMA_STAGES = [
  { id: "origin",        label: "Çıkış Noktası",        short: "Çıkış",      icon: "<i>local_fire_department</i>", color: "#f97316", hint: "Olay ilk nerede, kimden, nasıl patladı?", inBar: true },
  { id: "criticism",     label: "İlk Eleştiri Dalgası", short: "Eleştiri",   icon: "<i>forum</i>",                 color: "#f43f5e", hint: "İlk tepkiler, linç/yorum dalgası, topluluk tepkisi", inBar: true },
  { id: "news",          label: "Haber Dalgası",        short: "Haber",      icon: "<i>newspaper</i>",             color: "#eab308", hint: "Olayın büyümesi, haber siteleri veya kanallara düşmesi", inBar: true },
  { id: "response",      label: "Eleştirilere Cevap",   short: "Cevap",      icon: "<i>mic</i>",                   color: "#a855f7", hint: "Yalanlama, savunma, açıklama veya özür videosu", inBar: true },
  { id: "status_update", label: "Son Durum",            short: "Son Durum",  icon: "<i>hourglass_top</i>",         color: "#38bdf8", hint: "Olay sürerken gelinen güncel tablo", inBar: true },
  { id: "conclusion",    label: "Sonuç",                short: "Sonuç",      icon: "<i>balance</i>",               color: "#10b981", hint: "Tüm olay nasıl kapandı? (Dava, geri adım, unutulma vb.)", inBar: true },
  { id: "side_dev",      label: "Ek Gelişme",           short: "Ek Gelişme", icon: "<i>push_pin</i>",              color: "#94a3b8", hint: "Araya giren yan olaylar", inBar: false },
];

const STAGE_MAP = Object.fromEntries(DRAMA_STAGES.map((s) => [s.id, s]));

const SEVERITY_LABELS = {
  1: "Hafif Tartışma",
  2: "Dikkat Çeken",
  3: "Büyük Drama",
  4: "Ağır Skandal",
  5: "Tarihi Kaos",
};

// Local draft state for event modal multi-sources, screenshots & lightbox
const draftEvent = {
  stage: "origin",
  sources: [],
  screenshots: [],
};

const lightboxState = {
  items: [],
  index: 0,
};

function severityFlamesHtml(sev) {
  const n = Math.max(1, Math.min(5, Number(sev) || 3));
  let html = `<span class="drama-flames" title="Şiddet: ${n}/5 — ${esc(SEVERITY_LABELS[n] || "")}">`;
  for (let i = 1; i <= 5; i++) {
    html += `<span class="flame ${i <= n ? "lit" : "dim"}"><i>local_fire_department</i></span>`;
  }
  html += `</span>`;
  return html;
}

function shortDomain(url) {
  try {
    const u = new URL(url);
    return u.hostname.replace(/^www\./i, "");
  } catch {
    return "Kaynak";
  }
}

function isYoutubeUrl(url) {
  return /(?:youtube\.com|youtu\.be)/i.test(String(url || ""));
}

function dramaPosterGradient(title) {
  let h = 0;
  const s = String(title || "drama");
  for (let i = 0; i < s.length; i++) h = ((h << 5) - h + s.charCodeAt(i)) | 0;
  const angle = 120 + (Math.abs(h) % 55);
  return `linear-gradient(${angle}deg, #c2410c, #7f1d1d 55%, #1e1b4b)`;
}

/* -------------------- Data Loading -------------------- */

export async function loadDramas() {
  try {
    const data = await api("/api/dramas");
    state.dramas = data.dramas || [];
    actions.updateSidebarBadges?.();
    if (state.currentView === "dramas") {
      if (state.activeDramaId) {
        const stillExists = state.dramas.some((d) => d.id === state.activeDramaId);
        if (stillExists) await openDramaDetail(state.activeDramaId, { silent: true });
        else {
          state.activeDramaId = null;
          state.activeDramaDetail = null;
          renderDramasView();
        }
      } else {
        renderDramasView();
      }
    }
  } catch (err) {
    toast("Drama dosyaları yüklenemedi: " + err.message, "error");
  }
}

/* -------------------- List / Grid View -------------------- */

export function renderDramasView() {
  const listWrap = $("#dramaListContainer");
  const detailWrap = $("#dramaDetailContainer");
  if (!listWrap || !detailWrap) return;

  if (state.activeDramaId && state.activeDramaDetail) {
    listWrap.style.display = "none";
    detailWrap.style.display = "block";
    renderDramaDetailView();
    return;
  }

  detailWrap.style.display = "none";
  listWrap.style.display = "block";

  const q = state.dramaSearch.trim().toLowerCase();
  let list = (state.dramas || []).filter((d) => {
    if (state.dramaFavOnly && !d.favorite) return false;
    if (state.dramaPlatform !== "all" && d.platform !== state.dramaPlatform) return false;
    if (state.dramaStatus !== "all" && d.status !== state.dramaStatus) return false;
    if (q) {
      const hay = `${d.title} ${d.summary} ${d.parties} ${d.tags} ${d.platform}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const sort = state.dramaSort;
  list.sort((a, b) => {
    if (sort === "severity_desc") return (b.severity - a.severity) || (b.updated_at || "").localeCompare(a.updated_at || "");
    if (sort === "date_desc") return (b.start_date || b.latest_event_date || "").localeCompare(a.start_date || a.latest_event_date || "") || b.id - a.id;
    if (sort === "events_desc") return ((b.event_count || 0) - (a.event_count || 0)) || b.id - a.id;
    if (sort === "title_asc") return a.title.localeCompare(b.title, "tr");
    return (b.favorite ? 1 : 0) - (a.favorite ? 1 : 0) || (b.updated_at || "").localeCompare(a.updated_at || "") || b.id - a.id;
  });

  $("#dramaCountText").textContent = `${list.length} drama dosyası gösteriliyor`;
  const grid = $("#dramaGrid");

  if (!list.length) {
    grid.innerHTML = EmptyState({
      iconName: "local_fire_department",
      style: "border-color:rgba(249,115,22,0.3)",
      title: state.dramas.length ? "Filtrelere uyan drama dosyası yok" : "Henüz drama / skandal dosyası oluşturmadın",
      subtitle: "YouTube tartışmaları, oyun sektörü skandalları, özür videoları ve gündem olaylarını 6 aşamalı zaman çizelgesiyle arşivle!",
      actionHtml: `<button type="button" class="btn-primary" id="dramaEmptyAdd"><i>add</i> İlk Drama Dosyasını Aç</button>`,
    });
    $("#dramaEmptyAdd")?.addEventListener("click", () => openDramaModal());
    return;
  }

  grid.innerHTML = list.map((d) => {
    const st = DRAMA_STATUSES[d.status] || DRAMA_STATUSES.ongoing;
    const pl = DRAMA_PLATFORMS[d.platform] || DRAMA_PLATFORMS.general;
    const parties = parseTagsList(d.parties);
    const sc = d.stage_counts || {};
    const coreStages = DRAMA_STAGES.filter((s) => s.inBar);
    const stageDots = coreStages.map((s) => {
      const cnt = sc[s.id] || 0;
      return `<span class="drama-mini-stage ${cnt > 0 ? "filled" : ""}" style="--sc:${s.color}" title="${esc(s.label)}: ${cnt} kayıt">${s.icon}</span>`;
    }).join("");

    return `
      <article class="drama-card" data-open-drama="${d.id}">
        <div class="drama-card-banner">
          ${d.cover_url
            ? `<img src="${esc(resolveCoverSrc(d.cover_url))}" alt="${esc(d.title)}" loading="lazy" />`
            : `<div class="drama-gen-banner" style="background:${dramaPosterGradient(d.title)}">
                 <span class="drama-gen-icon">${pl.icon}</span>
                 <span class="drama-gen-title">${esc(d.title)}</span>
               </div>`}
          <div class="drama-banner-top">
            <span class="drama-status-pill" style="--st:${st.color}">${st.icon} ${esc(st.label)}</span>
            <span class="drama-plat-pill" style="--pl:${pl.color}">${pl.icon} ${esc(pl.label)}</span>
          </div>
          <button type="button" class="poster-fav-btn ${d.favorite ? "is-fav" : ""}" data-drama-fav="${d.id}" title="Favori">★</button>
        </div>
        <div class="drama-card-body">
          <div class="drama-card-head-row">
            <h3 class="drama-card-title">${esc(d.title)}</h3>
          </div>
          <div class="drama-card-meta-row">
            ${severityFlamesHtml(d.severity)}
            <span class="drama-ev-count"><i>push_pin</i> ${d.event_count || 0} gelişme</span>
            ${d.start_date ? `<span class="drama-date-chip"><i>calendar_month</i> ${formatDateTR(d.start_date)}</span>` : ""}
          </div>
          ${parties.length ? `<div class="drama-parties-row">${parties.slice(0, 4).map((p) => `<span class="drama-party-chip"><i>person</i> ${esc(p)}</span>`).join("")}${parties.length > 4 ? `<span class="drama-party-chip">+${parties.length - 4}</span>` : ""}</div>` : ""}
          ${d.summary ? `<p class="drama-card-summary">${esc(d.summary)}</p>` : ""}
          ${d.latest_conclusion ? `<div class="drama-card-conclusion"><span><i>balance</i></span><span><strong>Sonuç:</strong> ${esc(d.latest_conclusion.title)}</span></div>` : ""}
          <div class="drama-card-footer">
            <div class="drama-mini-stages-strip" title="6 Aşamalı İlerleme">${stageDots}</div>
            <button type="button" class="btn-ghost btn-xs" data-drama-edit="${d.id}" title="Dosyayı Düzenle"><i>edit</i></button>
          </div>
        </div>
      </article>`;
  }).join("");
}

/* -------------------- Dossier Detail & Timeline View -------------------- */

export async function openDramaDetail(dramaId, opts = {}) {
  try {
    const detail = await api(`/api/dramas/${dramaId}`);
    state.activeDramaId = Number(dramaId);
    state.activeDramaDetail = detail;
    if (!opts.keepFilter) state.dramaStageFilter = "all";
    if (state.currentView !== "dramas") {
      actions.switchView("dramas");
    } else {
      renderDramasView();
    }
  } catch (err) {
    toast("Drama dosyası açılamadı: " + err.message, "error");
  }
}

export function closeDramaDetail() {
  state.activeDramaId = null;
  state.activeDramaDetail = null;
  state.dramaStageFilter = "all";
  renderDramasView();
}

function renderEventSourcesHtml(sources) {
  if (!Array.isArray(sources) || !sources.length) return "";
  return `
    <div class="drama-ev-sources">
      ${sources.map((s) => {
        const lbl = s.label || shortDomain(s.url);
        const icon = isYoutubeUrl(s.url) ? "<i>play_arrow</i>" : "<i>link</i>";
        return `<button type="button" class="drama-source-btn" data-drama-open-url="${esc(s.url)}" title="${esc(s.url)}">${icon} ${esc(lbl)} · Kaynağa Git ↗</button>`;
      }).join("")}
    </div>`;
}

function renderEventScreenshotsHtml(screenshots, evKey) {
  if (!Array.isArray(screenshots) || !screenshots.length) return "";
  return `
    <div class="drama-ev-screenshots">
      ${screenshots.map((ss, idx) => `
        <button type="button" class="drama-ss-thumb" data-lightbox-ev="${esc(evKey)}" data-lightbox-idx="${idx}" title="${esc(ss.caption || "Ekran görüntüsünü büyüt")}">
          <img src="${esc(resolveCoverSrc(ss.url))}" alt="${esc(ss.caption || "Kanıt")}" loading="lazy" />
          ${ss.caption ? `<span class="drama-ss-cap">${esc(ss.caption)}</span>` : ""}
        </button>`).join("")}
    </div>`;
}

function renderRelatedEntryHtml(rel) {
  if (!rel) return "";
  const cat = CATEGORIES[rel.category] || CATEGORIES.youtube;
  return `
    <div class="drama-linked-entry" data-open-linked-entry="${rel.id}" data-linked-cat="${esc(rel.category)}" title="Kütüphanede / YouTube Arşivinde Aç">
      <div class="drama-linked-thumb">
        ${rel.cover_url
          ? `<img src="${esc(resolveCoverSrc(rel.cover_url))}" alt="${esc(rel.title)}" loading="lazy" />`
          : `<div class="gen-poster" style="background:linear-gradient(135deg,${cat.grad[0]},${cat.grad[1]});font-size:15px;align-items:center;justify-content:center">${cat.icon}</div>`}
      </div>
      <div class="drama-linked-info">
        <div class="drama-linked-kicker">${cat.icon} Bağlı ${esc(cat.singular)} Kaydı</div>
        <div class="drama-linked-title">${esc(rel.title)}</div>
        <div class="drama-linked-sub">
          ${rel.platform_meta ? `<span>${esc(rel.platform_meta)}</span>` : ""}
          ${rel.rating > 0 ? `<span style="color:#fde047;font-weight:700"><i class="ic-xs ic-fill">star</i> ${formatNumber(rel.rating)}</span>` : ""}
        </div>
      </div>
      <div class="drama-linked-actions">
        ${rel.source_url ? `<button type="button" class="btn-secondary btn-xs" data-drama-open-url="${esc(rel.source_url)}" title="Kaynağı Aç"><i>play_arrow</i> İzle ↗</button>` : ""}
        <span class="drama-linked-arrow">Aç →</span>
      </div>
    </div>`;
}

function renderDramaDetailView() {
  const detail = state.activeDramaDetail;
  if (!detail) return;
  const d = detail.drama;
  const events = detail.events || [];
  const sc = detail.stage_counts || {};
  const conc = detail.latest_conclusion;
  const st = DRAMA_STATUSES[d.status] || DRAMA_STATUSES.ongoing;
  const pl = DRAMA_PLATFORMS[d.platform] || DRAMA_PLATFORMS.general;
  const parties = parseTagsList(d.parties);
  const tags = parseTagsList(d.tags);
  const coreStages = DRAMA_STAGES.filter((s) => s.inBar);

  // 1. Hero Header
  const heroHtml = `
    <div class="drama-detail-topbar">
      <button type="button" class="btn-secondary btn-sm" id="btnDramaBack">← Tüm Drama Dosyaları</button>
      <div class="drama-detail-top-actions">
        <button type="button" class="btn-primary btn-sm" id="btnDramaAddEventTop">+ Gelişme Ekle</button>
        <button type="button" class="btn-secondary btn-sm" id="btnDramaEditCurrent"><i>edit</i> Düzenle</button>
        <button type="button" class="btn-secondary btn-sm" id="btnDramaExportMd" title="Zaman çizelgesini Markdown (.md) olarak indir"><i>edit_note</i> Markdown</button>
        <button type="button" class="btn-secondary btn-sm" id="btnDramaExportPng" title="Özet kartı (PNG) olarak indir"><i>image</i> PNG Kartı</button>
        <button type="button" class="btn-danger-outline btn-sm" id="btnDramaDeleteCurrent" title="Dosyayı sil"><i>delete</i></button>
      </div>
    </div>

    <div class="panel drama-hero-card">
      <div class="drama-hero-cover ${d.cover_url ? "clickable" : ""}" id="dramaHeroCoverBox">
        ${d.cover_url
          ? `<img src="${esc(resolveCoverSrc(d.cover_url))}" alt="${esc(d.title)}" />`
          : `<div class="drama-gen-banner" style="background:${dramaPosterGradient(d.title)}">
               <span class="drama-gen-icon" style="font-size:38px">${pl.icon}</span>
               <span class="drama-gen-title">${esc(d.title)}</span>
             </div>`}
      </div>
      <div class="drama-hero-info">
        <div class="drama-hero-badges">
          <span class="drama-status-pill" style="--st:${st.color}">${st.icon} ${esc(st.label)}</span>
          <span class="drama-plat-pill" style="--pl:${pl.color}">${pl.icon} ${esc(pl.label)}</span>
          ${severityFlamesHtml(d.severity)}
          <span class="drama-sev-text">${esc(SEVERITY_LABELS[d.severity] || "")}</span>
          <button type="button" class="btn-ghost btn-xs ${d.favorite ? "is-fav-text" : ""}" id="btnDramaToggleFavDetail">${d.favorite ? '<i class="ic-sm ic-fill">star</i> Favori' : '<i class="ic-sm">star</i> Favorile'}</button>
        </div>
        <h2 class="drama-hero-title">${esc(d.title)}</h2>
        <div class="drama-hero-dates">
          ${d.start_date ? `<span><i>calendar_month</i> Başlangıç: <strong>${formatDateTR(d.start_date)}</strong></span>` : ""}
          ${d.end_date ? `<span><i>balance</i> Kapanış: <strong>${formatDateTR(d.end_date)}</strong></span>` : ""}
          <span><i>push_pin</i> Toplam <strong>${events.length}</strong> gelişme</span>
        </div>
        ${parties.length ? `<div class="drama-parties-row">${parties.map((p) => `<span class="drama-party-chip"><i>person</i> ${esc(p)}</span>`).join("")}</div>` : ""}
        ${d.summary ? `<p class="drama-hero-summary">${esc(d.summary)}</p>` : ""}
        ${tags.length ? `<div class="yt-tags-row">${tags.map((t) => `<span class="mini-tag">#${esc(t)}</span>`).join("")}</div>` : ""}
      </div>
    </div>`;

  // 2. 6-Stage Progress Strip (clickable to quick-add into that stage!)
  const progressStripHtml = `
    <div class="panel drama-progress-panel">
      <div class="drama-progress-head">
        <div>
          <h3><i>location_on</i> Olay Aşamaları İlerleme Şeridi</h3>
          <p class="panel-sub">Kayıt bulunan aşamalar renkli yanar — herhangi bir aşamaya tıklayarak o aşamaya doğrudan yeni gelişme ekleyebilirsin.</p>
        </div>
        <button type="button" class="btn-secondary btn-xs" data-quick-stage="side_dev" title="Araya giren yan olay ekle">+ <i>push_pin</i> Ek Gelişme (${sc.side_dev || 0})</button>
      </div>
      <div class="drama-stepper">
        ${coreStages.map((s, idx) => {
          const cnt = sc[s.id] || 0;
          const active = cnt > 0;
          return `
            ${idx > 0 ? `<div class="drama-step-arrow ${active ? "lit" : ""}">→</div>` : ""}
            <button type="button" class="drama-step-node ${active ? "has-events" : ""}" style="--sc:${s.color}" data-quick-stage="${s.id}" title="${esc(s.label)}: ${esc(s.hint)} (Tıkla & ekle)">
              <span class="drama-step-icon">${s.icon}</span>
              <span class="drama-step-name">${esc(s.short)}</span>
              <span class="drama-step-count">${cnt > 0 ? cnt : "+"}</span>
            </button>`;
        }).join("")}
      </div>
    </div>`;

  // 3. Highlighted Green-Bordered "Olay Nasıl Sonuçlandı?" Box (latest conclusion)
  const conclusionBoxHtml = conc ? `
    <div class="drama-conclusion-highlight">
      <div class="drama-conc-head">
        <div class="drama-conc-title-wrap">
          <span class="drama-conc-badge"><i>balance</i> Olay Nasıl Sonuçlandı?</span>
          <h3>${esc(conc.title)}</h3>
        </div>
        <div class="drama-conc-right">
          ${conc.event_date ? `<span class="drama-date-chip"><i>calendar_month</i> ${formatDateTR(conc.event_date)}</span>` : ""}
          <button type="button" class="btn-ghost btn-xs" data-edit-drama-ev="${conc.id}" title="Sonucu Düzenle"><i>edit</i> Düzenle</button>
        </div>
      </div>
      ${conc.description ? `<div class="drama-conc-desc">${renderDramaDescription(conc)}</div>` : ""}
      ${renderRelatedEntryHtml(conc.related_entry)}
      ${renderEventSourcesHtml(conc.sources)}
      ${renderEventScreenshotsHtml(conc.screenshots, `conc_${conc.id}`)}
    </div>` : "";

  // 4. Filter Bar + Vertical Chronological Timeline
  const stageFilterPills = `
    <div class="drama-timeline-toolbar">
      <h3><i>schedule</i> Zaman Çizelgesi</h3>
      <div class="drama-stage-filters">
        <button type="button" class="pill ${state.dramaStageFilter === "all" ? "active" : ""}" data-stage-filter="all">Tümü (${events.length})</button>
        ${DRAMA_STAGES.map((s) => {
          const cnt = sc[s.id] || 0;
          if (!cnt) return "";
          return `<button type="button" class="pill ${state.dramaStageFilter === s.id ? "active" : ""}" data-stage-filter="${s.id}">${s.icon} ${esc(s.short)} (${cnt})</button>`;
        }).join("")}
      </div>
    </div>`;

  const visibleEvents = state.dramaStageFilter === "all"
    ? events
    : events.filter((ev) => ev.stage === state.dramaStageFilter);

  const timelineHtml = visibleEvents.length ? `
    <div class="drama-timeline">
      ${visibleEvents.map((ev) => {
        const sm = STAGE_MAP[ev.stage] || STAGE_MAP.side_dev;
        const isConc = ev.stage === "conclusion";
        return `
          <div class="drama-tl-item ${isConc ? "is-conclusion" : ""}" style="--sc:${sm.color}">
            <div class="drama-tl-marker">
              <span class="drama-tl-dot">${sm.icon}</span>
            </div>
            <article class="drama-tl-card">
              <div class="drama-tl-card-head">
                <div class="drama-tl-head-left">
                  <span class="drama-stage-tag" style="--sc:${sm.color}">${sm.icon} ${esc(sm.label)}</span>
                  ${ev.event_date ? `<span class="drama-tl-date"><i>calendar_month</i> ${formatDateTR(ev.event_date)}</span>` : ""}
                </div>
                <div class="drama-tl-actions">
                  <button type="button" class="btn-ghost btn-xs" data-edit-drama-ev="${ev.id}" title="Düzenle"><i>edit</i></button>
                  <button type="button" class="btn-ghost btn-xs" data-del-drama-ev="${ev.id}" title="Sil"><i>delete</i></button>
                </div>
              </div>
              <h4 class="drama-tl-title">${esc(ev.title)}</h4>
              ${ev.description ? `<div class="drama-tl-desc">${renderDramaDescription(ev)}</div>` : ""}
              ${renderRelatedEntryHtml(ev.related_entry)}
              ${renderEventSourcesHtml(ev.sources)}
              ${renderEventScreenshotsHtml(ev.screenshots, `ev_${ev.id}`)}
            </article>
          </div>`;
      }).join("")}
    </div>` : `
    <div class="empty-state" style="padding:36px 20px">
      <div class="empty-icon"><i>schedule</i></div>
      <h3>${events.length ? "Bu aşamada kayıt yok" : "Zaman çizelgesi henüz boş"}</h3>
      <p>Yukarıdaki 6 aşamalı ilerleme şeridinden bir aşamaya tıklayarak ilk olayı (ör. <i>local_fire_department</i> Çıkış Noktası) ekleyebilirsin!</p>
      <div class="empty-actions">
        <button type="button" class="btn-primary btn-sm" data-quick-stage="origin">+ <i>local_fire_department</i> Çıkış Noktası Ekle</button>
      </div>
    </div>`;

  $("#dramaDetailContainer").innerHTML = heroHtml + progressStripHtml + conclusionBoxHtml + stageFilterPills + timelineHtml;
}

function renderDramaDescription(ev) {
  const ytSource = (ev.sources || []).find((s) => isYoutubeUrl(s.url))?.url
    || (ev.related_entry?.source_url && isYoutubeUrl(ev.related_entry.source_url) ? ev.related_entry.source_url : "");
  if (ytSource) {
    return renderTimestampNotesHtml(ev.description || "", ytSource);
  }
  return esc(ev.description || "").replace(/\n/g, "<br/>");
}

/* -------------------- Drama Dossier Create/Edit Modal -------------------- */

function updateDramaCoverPreview(url) {
  const img = $("#dramaCoverImg");
  const ph = $("#dramaCoverPh");
  if (!img || !ph) return;
  if (url) {
    img.src = resolveCoverSrc(url);
    img.style.display = "block";
    ph.style.display = "none";
    img.onerror = () => { img.style.display = "none"; ph.style.display = "flex"; };
  } else {
    img.src = "";
    img.style.display = "none";
    ph.style.display = "flex";
  }
}

function setDramaSeverityPicker(val) {
  const sev = Math.max(1, Math.min(5, Number(val) || 3));
  $("#dramaSeverity").value = String(sev);
  $$("#dramaSeverityPicker .sev-btn").forEach((b) => {
    const n = Number(b.dataset.sev);
    b.classList.toggle("active", n <= sev);
    b.classList.toggle("selected", n === sev);
  });
  const lbl = $("#dramaSeverityLabel");
  if (lbl) lbl.textContent = `${sev}/5 — ${SEVERITY_LABELS[sev] || ""}`;
}

export function openDramaModal(drama = null) {
  state.editingDramaId = drama ? drama.id : null;
  $("#dramaForm").reset();
  if (drama) {
    $("#dramaModalTitle").textContent = "Drama Dosyasını Düzenle";
    $("#dramaId").value = drama.id;
    $("#dramaTitle").value = drama.title || "";
    $("#dramaPlatform").value = drama.platform || "youtube";
    $("#dramaStatus").value = drama.status || "ongoing";
    setDramaSeverityPicker(drama.severity || 3);
    $("#dramaParties").value = drama.parties || "";
    $("#dramaStartDate").value = drama.start_date || "";
    $("#dramaEndDate").value = drama.end_date || "";
    $("#dramaTags").value = drama.tags || "";
    $("#dramaCoverUrl").value = drama.cover_url || "";
    $("#dramaSummary").value = drama.summary || "";
    $("#dramaFavorite").checked = Boolean(drama.favorite);
    updateDramaCoverPreview(drama.cover_url || "");
    $("#btnDeleteDramaModal").style.display = "inline-flex";
  } else {
    $("#dramaModalTitle").textContent = "Yeni Drama / Skandal Dosyası";
    $("#dramaId").value = "";
    $("#dramaPlatform").value = "youtube";
    $("#dramaStatus").value = "ongoing";
    setDramaSeverityPicker(3);
    $("#dramaStartDate").value = todayStr();
    $("#dramaEndDate").value = "";
    $("#dramaCoverUrl").value = "";
    updateDramaCoverPreview("");
    $("#btnDeleteDramaModal").style.display = "none";
  }
  $("#dramaYtQuickUrl").value = "";
  $("#dramaModal").classList.add("open");
  $("#dramaModal").setAttribute("aria-hidden", "false");
  setTimeout(() => $("#dramaTitle").focus(), 40);
}

export function closeDramaModal() {
  $("#dramaModal")?.classList.remove("open");
  $("#dramaModal")?.setAttribute("aria-hidden", "true");
  state.editingDramaId = null;
}

export async function uploadDramaCoverFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      const res = await api("/api/covers/upload", {
        method: "POST",
        body: JSON.stringify({ data_url: reader.result }),
      });
      $("#dramaCoverUrl").value = res.cover_url;
      updateDramaCoverPreview(res.cover_url);
      toast("Kapak görseli yüklendi", "success");
    } catch (err) {
      toast("Görsel yüklenemedi: " + err.message, "error");
    }
  };
  reader.readAsDataURL(file);
}

async function resolveYoutubeForDramaModal() {
  const url = $("#dramaYtQuickUrl").value.trim();
  if (!url) {
    toast("Önce bir YouTube linki yapıştır.", "error");
    return;
  }
  const btn = $("#btnDramaYtFetch");
  btn.disabled = true;
  btn.textContent = "Çekiliyor...";
  try {
    const res = await api("/api/youtube/resolve", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
    if (!$("#dramaTitle").value.trim() && res.title) $("#dramaTitle").value = res.title;
    if (!$("#dramaParties").value.trim() && res.channel) $("#dramaParties").value = res.channel;
    if (res.cover_url) {
      $("#dramaCoverUrl").value = res.cover_url;
      updateDramaCoverPreview(res.cover_url);
    }
    toast("YouTube kapağı ve başlığı çekildi", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Çek";
  }
}

async function saveDramaForm(ev) {
  ev.preventDefault();
  const payload = {
    title: $("#dramaTitle").value.trim(),
    platform: $("#dramaPlatform").value,
    status: $("#dramaStatus").value,
    severity: Number($("#dramaSeverity").value) || 3,
    parties: $("#dramaParties").value.trim(),
    start_date: $("#dramaStartDate").value,
    end_date: $("#dramaEndDate").value,
    tags: $("#dramaTags").value.trim(),
    cover_url: $("#dramaCoverUrl").value.trim(),
    summary: $("#dramaSummary").value.trim(),
    favorite: $("#dramaFavorite").checked,
  };
  if (!payload.title) {
    toast("Lütfen bir drama başlığı yaz.", "error");
    return;
  }
  try {
    let saved;
    if (state.editingDramaId) {
      const res = await api(`/api/dramas/${state.editingDramaId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      saved = res.drama;
      toast("Drama dosyası güncellendi ✓", "success");
    } else {
      const res = await api("/api/dramas", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      saved = res.drama;
      toast(`"${payload.title}"dosyası açıldı`, "success");
    }
    closeDramaModal();
    await loadDramas();
    if (saved?.id) await openDramaDetail(saved.id);
  } catch (err) {
    toast(err.message, "error");
  }
}

/* -------------------- Drama Event Create/Edit Modal -------------------- */

function renderEventStageChips() {
  const wrap = $("#dramaEvStagePicker");
  if (!wrap) return;
  wrap.innerHTML = DRAMA_STAGES.map((s) => `
    <button type="button" class="drama-stage-chip ${draftEvent.stage === s.id ? "active" : ""}" style="--sc:${s.color}" data-pick-stage="${s.id}" title="${esc(s.hint)}">
      <span>${s.icon}</span>
      <span>${esc(s.label)}</span>
    </button>`).join("");
  const cur = STAGE_MAP[draftEvent.stage] || STAGE_MAP.origin;
  const hintEl = $("#dramaEvStageHint");
  if (hintEl) hintEl.innerHTML = `${cur.icon} ${esc(cur.hint)}`;
}

function renderEventSourcesEditor() {
  const wrap = $("#dramaEvSourcesList");
  if (!wrap) return;
  if (!draftEvent.sources.length) {
    wrap.innerHTML = `<div class="drama-sub-empty">Henüz kaynak linki eklenmedi. Yukarıdan URL + etiket ekleyebilirsin.</div>`;
    return;
  }
  wrap.innerHTML = draftEvent.sources.map((s, idx) => `
    <div class="drama-src-edit-row">
      <span class="drama-src-edit-icon">${isYoutubeUrl(s.url) ? "<i>play_arrow</i>" : "<i>link</i>"}</span>
      <div class="drama-src-edit-info">
        <strong>${esc(s.label || shortDomain(s.url))}</strong>
        <small>${esc(s.url)}</small>
      </div>
      <button type="button" class="btn-ghost btn-xs" data-rm-src="${idx}" title="Kaldır">✕</button>
    </div>`).join("");
}

function renderEventScreenshotsEditor() {
  const wrap = $("#dramaEvScreenshotsList");
  if (!wrap) return;
  if (!draftEvent.screenshots.length) {
    wrap.innerHTML = `<div class="drama-sub-empty">Henüz ekran görüntüsü yok. PC'den seçebilir, URL ekleyebilir veya bu pencere açıkken doğrudan <strong>Ctrl+V</strong> ile yapıştırabilirsin!</div>`;
    return;
  }
  wrap.innerHTML = draftEvent.screenshots.map((ss, idx) => `
    <div class="drama-ss-edit-card">
      <div class="drama-ss-edit-img-wrap">
        <img src="${esc(resolveCoverSrc(ss.url))}" alt="Önizleme" />
        <button type="button" class="drama-ss-rm-btn" data-rm-ss="${idx}" title="Görseli kaldır">✕</button>
      </div>
      <input type="text" class="text-input text-sm drama-ss-cap-in" data-ss-cap="${idx}" value="${esc(ss.caption || "")}" placeholder="Kısa açıklama (ops.)..." maxlength="180" />
    </div>`).join("");
}

function populateRelatedEntrySelect(selectedId = null, query = "") {
  const sel = $("#dramaEvRelatedEntry");
  if (!sel) return;
  const q = query.trim().toLowerCase();
  const entries = [...(state.entries || [])].sort((a, b) => {
    // Prioritize YouTube entries first for apology/commentary video linking!
    const ay = a.category === "youtube" ? 0 : 1;
    const by = b.category === "youtube" ? 0 : 1;
    if (ay !== by) return ay - by;
    return (b.updated_at || "").localeCompare(a.updated_at || "");
  });
  const filtered = q
    ? entries.filter((e) => `${e.title} ${e.platform_meta} ${e.category}`.toLowerCase().includes(q) || e.id === Number(selectedId))
    : entries;

  sel.innerHTML = `<option value="">— Bağlı kayıt yok —</option>` +
    filtered.map((e) => {
      const cat = CATEGORIES[e.category] || CATEGORIES.game;
      const meta = e.platform_meta ? ` · ${e.platform_meta}` : "";
      return `<option value="${e.id}">[${esc(cat.singular)}] ${esc(e.title)}${esc(meta)}</option>`;
    }).join("");
  sel.value = selectedId ? String(selectedId) : "";
}

export function openDramaEventModal(evObj = null, defaultStage = "origin") {
  if (!state.activeDramaId) return;
  state.editingDramaEventId = evObj ? evObj.id : null;
  $("#dramaEventForm").reset();

  if (evObj) {
    $("#dramaEventModalTitle").textContent = "Gelişmeyi Düzenle";
    draftEvent.stage = evObj.stage || "origin";
    draftEvent.sources = Array.isArray(evObj.sources) ? evObj.sources.map((s) => ({ ...s })) : [];
    draftEvent.screenshots = Array.isArray(evObj.screenshots) ? evObj.screenshots.map((s) => ({ ...s })) : [];
    $("#dramaEvTitle").value = evObj.title || "";
    $("#dramaEvDate").value = evObj.event_date || "";
    $("#dramaEvDesc").value = evObj.description || "";
    $("#dramaEvRelatedSearch").value = "";
    populateRelatedEntrySelect(evObj.related_entry_id || null);
    $("#btnDeleteDramaEvModal").style.display = "inline-flex";
  } else {
    $("#dramaEventModalTitle").textContent = "Yeni Gelişme / Olay Adımı";
    draftEvent.stage = STAGE_MAP[defaultStage] ? defaultStage : "origin";
    draftEvent.sources = [];
    draftEvent.screenshots = [];
    $("#dramaEvDate").value = todayStr();
    $("#dramaEvRelatedSearch").value = "";
    populateRelatedEntrySelect(null);
    $("#btnDeleteDramaEvModal").style.display = "none";
  }

  $("#dramaEvYtUrl").value = "";
  $("#dramaEvSrcUrl").value = "";
  $("#dramaEvSrcLabel").value = "";
  $("#dramaEvSsUrl").value = "";
  renderEventStageChips();
  renderEventSourcesEditor();
  renderEventScreenshotsEditor();

  $("#dramaEventModal").classList.add("open");
  $("#dramaEventModal").setAttribute("aria-hidden", "false");
  setTimeout(() => $("#dramaEvTitle").focus(), 40);
}

export function closeDramaEventModal() {
  $("#dramaEventModal")?.classList.remove("open");
  $("#dramaEventModal")?.setAttribute("aria-hidden", "true");
  state.editingDramaEventId = null;
}

export async function uploadDramaEventScreenshotFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      const res = await api("/api/covers/upload", {
        method: "POST",
        body: JSON.stringify({ data_url: reader.result }),
      });
      draftEvent.screenshots.push({ url: res.cover_url, caption: "" });
      renderEventScreenshotsEditor();
      toast("Ekran görüntüsü eklendi", "success");
    } catch (err) {
      toast("Görsel yüklenemedi: " + err.message, "error");
    }
  };
  reader.readAsDataURL(file);
}

async function resolveYoutubeForEventModal() {
  const url = $("#dramaEvYtUrl").value.trim();
  if (!url) {
    toast("Önce bir YouTube linki yapıştır.", "error");
    return;
  }
  const btn = $("#btnDramaEvYtFetch");
  btn.disabled = true;
  btn.textContent = "Çekiliyor...";
  try {
    const res = await api("/api/youtube/resolve", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
    if (!$("#dramaEvTitle").value.trim() && res.title) {
      $("#dramaEvTitle").value = res.title;
    }
    const cleanUrl = res.source_url || url;
    if (!draftEvent.sources.some((s) => s.url === cleanUrl)) {
      const label = res.channel ? `YouTube — ${res.channel}` : (res.title || "YouTube Videosu");
      draftEvent.sources.push({ label: label.slice(0, 100), url: cleanUrl });
      renderEventSourcesEditor();
    }
    if (res.cover_url && !draftEvent.screenshots.some((s) => s.url === res.cover_url)) {
      draftEvent.screenshots.push({
        url: res.cover_url,
        caption: res.title ? `${res.title.slice(0, 80)} (Thumbnail)` : "YouTube Thumbnail",
      });
      renderEventScreenshotsEditor();
    }
    $("#dramaEvYtUrl").value = "";
    toast("YouTube videosu başlık, kaynak ve kapak olarak eklendi", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Bilgileri Çek";
  }
}

async function saveDramaEventForm(ev) {
  ev.preventDefault();
  if (!state.activeDramaId) return;

  // Flush any typed but not-yet-clicked source URL
  const pendingSrcUrl = $("#dramaEvSrcUrl").value.trim();
  if (pendingSrcUrl) {
    if (/^https?:\/\//i.test(pendingSrcUrl)) {
      draftEvent.sources.push({
        label: $("#dramaEvSrcLabel").value.trim(),
        url: pendingSrcUrl,
      });
      $("#dramaEvSrcUrl").value = "";
      $("#dramaEvSrcLabel").value = "";
    }
  }

  const relVal = $("#dramaEvRelatedEntry").value;
  const payload = {
    stage: draftEvent.stage,
    title: $("#dramaEvTitle").value.trim(),
    event_date: $("#dramaEvDate").value,
    description: $("#dramaEvDesc").value.trim(),
    sources: draftEvent.sources,
    screenshots: draftEvent.screenshots,
    related_entry_id: relVal ? Number(relVal) : null,
  };
  if (!payload.title) {
    toast("Lütfen bir gelişme başlığı yaz.", "error");
    return;
  }

  try {
    if (state.editingDramaEventId) {
      await api(`/api/drama-events/${state.editingDramaEventId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      toast("Gelişme güncellendi ✓", "success");
    } else {
      await api(`/api/dramas/${state.activeDramaId}/events`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      toast("Gelişme zaman çizelgesine eklendi", "success");
    }
    closeDramaEventModal();
    await loadDramas();
  } catch (err) {
    toast(err.message, "error");
  }
}

/* -------------------- Lightbox -------------------- */

function openLightbox(items, startIdx = 0) {
  if (!items || !items.length) return;
  lightboxState.items = items;
  lightboxState.index = Math.max(0, Math.min(items.length - 1, startIdx));
  renderLightbox();
  $("#dramaLightbox").classList.add("open");
  $("#dramaLightbox").setAttribute("aria-hidden", "false");
}

function renderLightbox() {
  const item = lightboxState.items[lightboxState.index];
  if (!item) return;
  $("#dramaLightboxImg").src = resolveCoverSrc(item.url);
  $("#dramaLightboxCaption").textContent = item.caption || "";
  const multi = lightboxState.items.length > 1;
  $("#btnLightboxPrev").style.display = multi ? "inline-flex" : "none";
  $("#btnLightboxNext").style.display = multi ? "inline-flex" : "none";
  $("#dramaLightboxCounter").textContent = multi ? `${lightboxState.index + 1} / ${lightboxState.items.length}` : "";
}

export function closeDramaLightbox() {
  $("#dramaLightbox")?.classList.remove("open");
  $("#dramaLightbox")?.setAttribute("aria-hidden", "true");
}

/* -------------------- Export: Markdown & High-DPI PNG Summary Card -------------------- */

async function exportActiveDramaMarkdown() {
  if (!state.activeDramaId) return;
  try {
    const res = await api(`/api/dramas/${state.activeDramaId}/export-markdown?format=json`);
    const blob = new Blob([res.markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = res.filename || `drama-${state.activeDramaId}.md`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("Markdown dosyası indirildi", "success");
  } catch (err) {
    toast("Markdown dışa aktarılamadı: " + err.message, "error");
  }
}

function wrapCanvasText(ctx, text, maxWidth, maxLines = 3) {
  const words = String(text || "").replace(/\s+/g, " ").trim().split(" ").filter(Boolean);
  if (!words.length) return [];
  const lines = [];
  let cur = words[0];
  for (let i = 1; i < words.length; i++) {
    const test = cur + " " + words[i];
    if (ctx.measureText(test).width <= maxWidth) {
      cur = test;
    } else {
      lines.push(cur);
      cur = words[i];
      if (lines.length >= maxLines) break;
    }
  }
  if (lines.length < maxLines) lines.push(cur);
  else if (words.length > 1) {
    lines[lines.length - 1] = lines[lines.length - 1].replace(/\.*$/, "") + "…";
  }
  return lines;
}

async function exportActiveDramaPng() {
  const detail = state.activeDramaDetail;
  if (!detail) return;
  const d = detail.drama;
  const events = detail.events || [];
  const sc = detail.stage_counts || {};
  const conc = detail.latest_conclusion;
  const st = DRAMA_STATUSES[d.status] || DRAMA_STATUSES.ongoing;
  const pl = DRAMA_PLATFORMS[d.platform] || DRAMA_PLATFORMS.general;

  const btn = $("#btnDramaExportPng");
  if (btn) { btn.disabled = true; btn.textContent = "Hazırlanıyor..."; }

  try {
    const coverImg = d.cover_url ? await loadImageForCanvas(resolveCoverSrc(d.cover_url)) : null;
    const W = 1200;
    const PAD = 42;
    const shownEvents = events.slice(0, 6);
    const concH = conc ? 116 : 0;
    const tlH = Math.max(90, shownEvents.length * 64 + 44);
    const H = PAD + 206 + 108 + (concH ? concH + 22 : 0) + tlH + 56 + PAD;

    const scale = 2;
    const canvas = document.createElement("canvas");
    canvas.width = W * scale;
    canvas.height = H * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);

    // Background
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, "#090d16");
    bg.addColorStop(0.55, "#151226");
    bg.addColorStop(1, "#1c0f16");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Subtle top accent bar
    const topBar = ctx.createLinearGradient(0, 0, W, 0);
    topBar.addColorStop(0, "#f97316");
    topBar.addColorStop(0.5, "#f43f5e");
    topBar.addColorStop(1, "#10b981");
    ctx.fillStyle = topBar;
    ctx.fillRect(0, 0, W, 6);

    // Hero card container
    let y = PAD;
    drawRoundedRect(ctx, PAD, y, W - PAD * 2, 186, 16);
    ctx.fillStyle = "rgba(20, 29, 47, 0.9)";
    ctx.fill();
    ctx.strokeStyle = "rgba(249, 115, 22, 0.35)";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // Cover image on left
    const covX = PAD + 18, covY = y + 18, covW = 246, covH = 150;
    ctx.save();
    drawRoundedRect(ctx, covX, covY, covW, covH, 12);
    ctx.clip();
    if (coverImg) {
      const r = Math.max(covW / coverImg.width, covH / coverImg.height);
      const dw = coverImg.width * r, dh = coverImg.height * r;
      ctx.drawImage(coverImg, covX + (covW - dw) / 2, covY + (covH - dh) / 2, dw, dh);
    } else {
      const cg = ctx.createLinearGradient(covX, covY, covX + covW, covY + covH);
      cg.addColorStop(0, "#ea580c");
      cg.addColorStop(1, "#7f1d1d");
      ctx.fillStyle = cg;
      ctx.fillRect(covX, covY, covW, covH);
      ctx.fillStyle = "#fff";
      ctx.font = "700 22px 'Segoe UI', sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(pl.label.slice(0, 12).toUpperCase(), covX + covW / 2, covY + covH / 2);
      ctx.textAlign = "left";
    }
    ctx.restore();

    // Hero text
    const tx = covX + covW + 24;
    const tw = W - PAD - tx - 20;
    ctx.textBaseline = "top";
    ctx.fillStyle = st.color;
    ctx.font = "700 14px 'Segoe UI', sans-serif";
    ctx.fillText(`${st.label.toUpperCase()}   ·   ${pl.label}   ·   Siddet ${d.severity || 3}/5`, tx, covY + 2);

    ctx.fillStyle = "#f8fafc";
    ctx.font = "800 28px 'Segoe UI', sans-serif";
    const titleLines = wrapCanvasText(ctx, d.title, tw, 2);
    titleLines.forEach((ln, idx) => ctx.fillText(ln, tx, covY + 28 + idx * 34));

    const metaY = covY + 32 + titleLines.length * 34;
    ctx.fillStyle = "#cbd5e1";
    ctx.font = "500 14px 'Segoe UI', sans-serif";
    const metaParts = [];
    if (d.parties) metaParts.push(`Taraflar: ${d.parties}`);
    if (d.start_date) metaParts.push(`Tarih: ${formatDateTR(d.start_date)}${d.end_date ? " → " + formatDateTR(d.end_date) : ""}`);
    if (metaParts.length) {
      ctx.fillText(wrapCanvasText(ctx, metaParts.join("  ·  "), tw, 1)[0] || "", tx, metaY);
    }
    if (d.summary) {
      ctx.fillStyle = "#94a3b8";
      ctx.font = "400 13.5px 'Segoe UI', sans-serif";
      const sumLines = wrapCanvasText(ctx, d.summary, tw, 2);
      sumLines.forEach((ln, idx) => ctx.fillText(ln, tx, metaY + 26 + idx * 19));
    }

    // 6-stage progress strip
    y += 206;
    const coreStages = DRAMA_STAGES.filter((s) => s.inBar);
    const stepW = (W - PAD * 2 - (coreStages.length - 1) * 14) / coreStages.length;
    coreStages.forEach((s, idx) => {
      const sx = PAD + idx * (stepW + 14);
      const cnt = sc[s.id] || 0;
      const lit = cnt > 0;
      drawRoundedRect(ctx, sx, y, stepW, 84, 12);
      ctx.fillStyle = lit ? "rgba(30, 41, 59, 0.95)" : "rgba(15, 23, 42, 0.55)";
      ctx.fill();
      ctx.strokeStyle = lit ? s.color : "rgba(148, 163, 184, 0.2)";
      ctx.lineWidth = lit ? 2 : 1;
      ctx.stroke();

      ctx.textAlign = "center";
      ctx.font = "800 18px 'Segoe UI', sans-serif";
      ctx.fillStyle = lit ? "#ffffff" : "#64748b";
      ctx.fillText(`#${idx + 1}`, sx + stepW / 2, y + 14);

      ctx.font = "700 13px 'Segoe UI', sans-serif";
      ctx.fillStyle = lit ? "#f8fafc" : "#64748b";
      ctx.fillText(s.short, sx + stepW / 2, y + 42);

      ctx.font = "600 11.5px 'Segoe UI', sans-serif";
      ctx.fillStyle = lit ? s.color : "#475569";
      ctx.fillText(lit ? `${cnt} kayıt` : "—", sx + stepW / 2, y + 62);
    });
    ctx.textAlign = "left";
    y += 108;

    // Highlighted Conclusion box
    if (conc) {
      drawRoundedRect(ctx, PAD, y, W - PAD * 2, concH, 14);
      ctx.fillStyle = "rgba(16, 185, 129, 0.12)";
      ctx.fill();
      ctx.strokeStyle = "#10b981";
      ctx.lineWidth = 2;
      ctx.stroke();

      ctx.fillStyle = "#34d399";
      ctx.font = "800 13px 'Segoe UI', sans-serif";
      ctx.fillText("OLAY NASIL SONUÇLANDI?" + (conc.event_date ? `  ·  ${formatDateTR(conc.event_date)}` : ""), PAD + 20, y + 14);

      ctx.fillStyle = "#f8fafc";
      ctx.font = "700 18px 'Segoe UI', sans-serif";
      ctx.fillText(wrapCanvasText(ctx, conc.title, W - PAD * 2 - 40, 1)[0] || "", PAD + 20, y + 36);

      if (conc.description) {
        ctx.fillStyle = "#cbd5e1";
        ctx.font = "400 13.5px 'Segoe UI', sans-serif";
        const cl = wrapCanvasText(ctx, conc.description, W - PAD * 2 - 40, 2);
        cl.forEach((ln, idx) => ctx.fillText(ln, PAD + 20, y + 64 + idx * 19));
      }
      y += concH + 22;
    }

    // Timeline summary rows
    ctx.fillStyle = "#f8fafc";
    ctx.font = "800 16px 'Segoe UI', sans-serif";
    ctx.fillText(`ZAMAN ÇİZELGESİ ÖZETİ (${events.length} Gelişme)`, PAD, y);
    y += 32;

    if (!shownEvents.length) {
      ctx.fillStyle = "#94a3b8";
      ctx.font = "400 14px 'Segoe UI', sans-serif";
      ctx.fillText("Henüz zaman çizelgesi gelişmesi eklenmemiş.", PAD, y + 10);
      y += 40;
    } else {
      for (const ev of shownEvents) {
        const sm = STAGE_MAP[ev.stage] || STAGE_MAP.side_dev;
        drawRoundedRect(ctx, PAD, y, W - PAD * 2, 54, 10);
        ctx.fillStyle = "rgba(20, 29, 47, 0.85)";
        ctx.fill();
        ctx.strokeStyle = "rgba(148, 163, 184, 0.16)";
        ctx.lineWidth = 1;
        ctx.stroke();

        // Left accent strip
        drawRoundedRect(ctx, PAD, y, 6, 54, 4);
        ctx.fillStyle = sm.color;
        ctx.fill();

        ctx.fillStyle = sm.color;
        ctx.font = "700 12.5px 'Segoe UI', sans-serif";
        const head = `${sm.label}` + (ev.event_date ? ` · ${formatDateTR(ev.event_date)}` : "");
        ctx.fillText(head, PAD + 18, y + 9);

        ctx.fillStyle = "#f1f5f9";
        ctx.font = "700 14.5px 'Segoe UI', sans-serif";
        ctx.fillText(wrapCanvasText(ctx, ev.title, W - PAD * 2 - 36, 1)[0] || "", PAD + 18, y + 28);
        y += 64;
      }
      if (events.length > shownEvents.length) {
        ctx.fillStyle = "#94a3b8";
        ctx.font = "500 12.5px 'Segoe UI', sans-serif";
        ctx.fillText(`+ ${events.length - shownEvents.length} gelişme daha (tam detay için Markdown dışa aktarımı kullanın)`, PAD + 4, y + 2);
      }
    }

    // Footer
    ctx.fillStyle = "#64748b";
    ctx.font = "600 13px 'Segoe UI', sans-serif";
    ctx.fillText(`Medya Günlüğü · Drama & Skandal Dosyası · ${formatDateTR(todayStr())}`, PAD, H - PAD - 12);

    const a = document.createElement("a");
    const slug = (d.title || "drama").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "drama";
    a.download = `drama-ozet-${slug}.png`;
    a.href = canvas.toDataURL("image/png");
    a.click();
    toast("Drama özet kartı PNG olarak indirildi", "success");
  } catch (err) {
    toast("PNG oluşturulamadı: " + err.message, "error");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "PNG Kartı"; }
  }
}

/* -------------------- Event Bindings -------------------- */

export function bindDramaEvents() {
  // List toolbar controls
  $("#btnNewDrama")?.addEventListener("click", () => openDramaModal());
  $("#dramaSearchInput")?.addEventListener("input", (ev) => {
    state.dramaSearch = ev.target.value;
    renderDramasView();
  });
  $("#dramaPlatformFilter")?.addEventListener("change", (ev) => {
    state.dramaPlatform = ev.target.value;
    renderDramasView();
  });
  $("#dramaStatusFilter")?.addEventListener("change", (ev) => {
    state.dramaStatus = ev.target.value;
    renderDramasView();
  });
  $("#dramaSort")?.addEventListener("change", (ev) => {
    state.dramaSort = ev.target.value;
    renderDramasView();
  });
  $("#dramaFavOnly")?.addEventListener("change", (ev) => {
    state.dramaFavOnly = ev.target.checked;
    renderDramasView();
  });

  // Delegated clicks on Drama Grid
  $("#dramaGrid")?.addEventListener("click", async (ev) => {
    const favBtn = ev.target.closest("[data-drama-fav]");
    if (favBtn) {
      ev.stopPropagation();
      const id = Number(favBtn.dataset.dramaFav);
      const d = state.dramas.find((x) => x.id === id);
      if (!d) return;
      try {
        await api(`/api/dramas/${id}`, { method: "PATCH", body: JSON.stringify({ favorite: !d.favorite }) });
        await loadDramas();
      } catch (err) { toast(err.message, "error"); }
      return;
    }
    const editBtn = ev.target.closest("[data-drama-edit]");
    if (editBtn) {
      ev.stopPropagation();
      const id = Number(editBtn.dataset.dramaEdit);
      const d = state.dramas.find((x) => x.id === id);
      if (d) openDramaModal(d);
      return;
    }
    const card = ev.target.closest("[data-open-drama]");
    if (card) {
      openDramaDetail(Number(card.dataset.openDrama));
    }
  });

  // Delegated clicks on Drama Detail Container
  $("#dramaDetailContainer")?.addEventListener("click", async (ev) => {
    if (ev.target.closest("#btnDramaBack")) { closeDramaDetail(); return; }
    if (ev.target.closest("#btnDramaAddEventTop")) { openDramaEventModal(null, "origin"); return; }
    if (ev.target.closest("#btnDramaEditCurrent")) {
      if (state.activeDramaDetail?.drama) openDramaModal(state.activeDramaDetail.drama);
      return;
    }
    if (ev.target.closest("#btnDramaExportMd")) { exportActiveDramaMarkdown(); return; }
    if (ev.target.closest("#btnDramaExportPng")) { exportActiveDramaPng(); return; }
    if (ev.target.closest("#btnDramaToggleFavDetail")) {
      const d = state.activeDramaDetail?.drama;
      if (!d) return;
      try {
        await api(`/api/dramas/${d.id}`, { method: "PATCH", body: JSON.stringify({ favorite: !d.favorite }) });
        await loadDramas();
      } catch (err) { toast(err.message, "error"); }
      return;
    }
    if (ev.target.closest("#btnDramaDeleteCurrent")) {
      const d = state.activeDramaDetail?.drama;
      if (!d || !confirm(`"${d.title}" drama dosyası ve tüm zaman çizelgesi kalıcı olarak silinsin mi?`)) return;
      try {
        await api(`/api/dramas/${d.id}`, { method: "DELETE" });
        toast("Drama dosyası silindi.", "info");
        closeDramaDetail();
        await loadDramas();
      } catch (err) { toast(err.message, "error"); }
      return;
    }
    if (ev.target.closest("#dramaHeroCoverBox")) {
      const url = state.activeDramaDetail?.drama?.cover_url;
      if (url) openLightbox([{ url, caption: state.activeDramaDetail.drama.title }], 0);
      return;
    }

    const qStage = ev.target.closest("[data-quick-stage]");
    if (qStage) {
      openDramaEventModal(null, qStage.dataset.quickStage);
      return;
    }

    const stFilter = ev.target.closest("[data-stage-filter]");
    if (stFilter) {
      state.dramaStageFilter = stFilter.dataset.stageFilter;
      renderDramaDetailView();
      return;
    }

    const openUrlBtn = ev.target.closest("[data-drama-open-url]");
    if (openUrlBtn) {
      ev.stopPropagation();
      openExternalUrlRaw(openUrlBtn.dataset.dramaOpenUrl);
      return;
    }

    const tsBtn = ev.target.closest("[data-ts-url]");
    if (tsBtn) {
      ev.stopPropagation();
      openExternalUrlRaw(tsBtn.dataset.tsUrl);
      return;
    }

    const ssThumb = ev.target.closest("[data-lightbox-ev]");
    if (ssThumb) {
      const key = ssThumb.dataset.lightboxEv;
      const idx = Number(ssThumb.dataset.lightboxIdx) || 0;
      const detail = state.activeDramaDetail;
      let ssList = [];
      if (key.startsWith("conc_")) {
        ssList = detail?.latest_conclusion?.screenshots || [];
      } else {
        const evId = Number(key.replace("ev_", ""));
        const found = (detail?.events || []).find((x) => x.id === evId);
        ssList = found?.screenshots || [];
      }
      openLightbox(ssList, idx);
      return;
    }

    const linkedCard = ev.target.closest("[data-open-linked-entry]");
    if (linkedCard) {
      const eid = Number(linkedCard.dataset.openLinkedEntry);
      const entry = state.entries.find((e) => e.id === eid);
      if (entry) {
        if (entry.category === "youtube") actions.openYoutubeModal?.(entry);
        else actions.openEntryModal?.(entry);
      }
      return;
    }

    const editEvBtn = ev.target.closest("[data-edit-drama-ev]");
    if (editEvBtn) {
      const evId = Number(editEvBtn.dataset.editDramaEv);
      const found = (state.activeDramaDetail?.events || []).find((x) => x.id === evId);
      if (found) openDramaEventModal(found);
      return;
    }

    const delEvBtn = ev.target.closest("[data-del-drama-ev]");
    if (delEvBtn) {
      const evId = Number(delEvBtn.dataset.delDramaEv);
      if (!confirm("Bu gelişme kaydı zaman çizelgesinden silinsin mi?")) return;
      try {
        await api(`/api/drama-events/${evId}`, { method: "DELETE" });
        toast("Gelişme silindi.", "info");
        await loadDramas();
      } catch (err) { toast(err.message, "error"); }
    }
  });

  // Drama Modal controls
  $("#btnCloseDramaModal")?.addEventListener("click", closeDramaModal);
  $("#btnCancelDramaModal")?.addEventListener("click", closeDramaModal);
  $("#dramaModal")?.addEventListener("click", (ev) => {
    if (ev.target === $("#dramaModal")) closeDramaModal();
  });
  $("#dramaForm")?.addEventListener("submit", saveDramaForm);
  $("#btnDramaYtFetch")?.addEventListener("click", resolveYoutubeForDramaModal);
  $("#dramaCoverFile")?.addEventListener("change", (ev) => {
    const f = ev.target.files?.[0];
    if (f) uploadDramaCoverFile(f);
    ev.target.value = "";
  });
  $("#dramaCoverUrl")?.addEventListener("input", (ev) => updateDramaCoverPreview(ev.target.value.trim()));
  $("#btnDramaClearCover")?.addEventListener("click", () => {
    $("#dramaCoverUrl").value = "";
    updateDramaCoverPreview("");
  });
  $("#dramaSeverityPicker")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-sev]");
    if (btn) setDramaSeverityPicker(Number(btn.dataset.sev));
  });
  $("#btnDeleteDramaModal")?.addEventListener("click", async () => {
    if (!state.editingDramaId) return;
    if (!confirm("Bu drama dosyası ve tüm olayları kalıcı olarak silinsin mi?")) return;
    try {
      const delId = state.editingDramaId;
      await api(`/api/dramas/${delId}`, { method: "DELETE" });
      toast("Drama dosyası silindi.", "info");
      closeDramaModal();
      if (state.activeDramaId === delId) closeDramaDetail();
      await loadDramas();
    } catch (err) { toast(err.message, "error"); }
  });

  // Drama Event Modal controls
  $("#btnCloseDramaEventModal")?.addEventListener("click", closeDramaEventModal);
  $("#btnCancelDramaEventModal")?.addEventListener("click", closeDramaEventModal);
  $("#dramaEventModal")?.addEventListener("click", (ev) => {
    if (ev.target === $("#dramaEventModal")) closeDramaEventModal();
  });
  $("#dramaEventForm")?.addEventListener("submit", saveDramaEventForm);
  $("#dramaEvStagePicker")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-pick-stage]");
    if (btn) {
      draftEvent.stage = btn.dataset.pickStage;
      renderEventStageChips();
    }
  });
  $("#btnDramaEvYtFetch")?.addEventListener("click", resolveYoutubeForEventModal);
  $("#dramaEvRelatedSearch")?.addEventListener("input", (ev) => {
    const curVal = $("#dramaEvRelatedEntry").value;
    populateRelatedEntrySelect(curVal || null, ev.target.value);
  });

  // Add/remove source links
  $("#btnDramaEvAddSource")?.addEventListener("click", () => {
    const url = $("#dramaEvSrcUrl").value.trim();
    const label = $("#dramaEvSrcLabel").value.trim();
    if (!/^https?:\/\//i.test(url)) {
      toast("Geçerli bir http:// veya https:// kaynak linki gir.", "error");
      return;
    }
    draftEvent.sources.push({ label, url });
    $("#dramaEvSrcUrl").value = "";
    $("#dramaEvSrcLabel").value = "";
    renderEventSourcesEditor();
  });
  $("#dramaEvSourcesList")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-rm-src]");
    if (!btn) return;
    draftEvent.sources.splice(Number(btn.dataset.rmSrc), 1);
    renderEventSourcesEditor();
  });

  // Add/remove/caption screenshots
  $("#dramaEvSsFile")?.addEventListener("change", (ev) => {
    const files = Array.from(ev.target.files || []);
    files.forEach((f) => uploadDramaEventScreenshotFile(f));
    ev.target.value = "";
  });
  $("#btnDramaEvAddSsUrl")?.addEventListener("click", () => {
    const url = $("#dramaEvSsUrl").value.trim();
    if (!url || (!url.startsWith("/api/covers/") && !/^https?:\/\//i.test(url))) {
      toast("Geçerli bir görsel URL'si gir.", "error");
      return;
    }
    draftEvent.screenshots.push({ url, caption: "" });
    $("#dramaEvSsUrl").value = "";
    renderEventScreenshotsEditor();
  });
  $("#dramaEvScreenshotsList")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-rm-ss]");
    if (!btn) return;
    draftEvent.screenshots.splice(Number(btn.dataset.rmSs), 1);
    renderEventScreenshotsEditor();
  });
  $("#dramaEvScreenshotsList")?.addEventListener("input", (ev) => {
    const inp = ev.target.closest("[data-ss-cap]");
    if (!inp) return;
    const idx = Number(inp.dataset.ssCap);
    if (draftEvent.screenshots[idx]) {
      draftEvent.screenshots[idx].caption = inp.value;
    }
  });

  $("#btnDeleteDramaEvModal")?.addEventListener("click", async () => {
    if (!state.editingDramaEventId) return;
    if (!confirm("Bu gelişme silinsin mi?")) return;
    try {
      await api(`/api/drama-events/${state.editingDramaEventId}`, { method: "DELETE" });
      toast("Gelişme silindi.", "info");
      closeDramaEventModal();
      await loadDramas();
    } catch (err) { toast(err.message, "error"); }
  });

  // Lightbox controls
  $("#btnCloseLightbox")?.addEventListener("click", closeDramaLightbox);
  $("#dramaLightbox")?.addEventListener("click", (ev) => {
    if (ev.target === $("#dramaLightbox")) closeDramaLightbox();
  });
  $("#btnLightboxPrev")?.addEventListener("click", () => {
    if (!lightboxState.items.length) return;
    lightboxState.index = (lightboxState.index - 1 + lightboxState.items.length) % lightboxState.items.length;
    renderLightbox();
  });
  $("#btnLightboxNext")?.addEventListener("click", () => {
    if (!lightboxState.items.length) return;
    lightboxState.index = (lightboxState.index + 1) % lightboxState.items.length;
    renderLightbox();
  });
}

// Helper for Awards & Tier List to treat Drama dossiers as rankable items
export function dramaToVirtualItem(d) {
  return {
    id: `drama:${d.id}`,
    drama_id: d.id,
    is_drama: true,
    title: d.title,
    category: "drama",
    status: d.status === "resolved" || d.status === "forgotten" ? "completed" : "in_progress",
    start_date: d.start_date || "",
    end_date: d.end_date || d.start_date || "",
    rating: (Number(d.severity) || 3) * 2,
    severity: Number(d.severity) || 3,
    platform_meta: d.parties || (DRAMA_PLATFORMS[d.platform]?.label || d.platform || ""),
    cover_url: d.cover_url || "",
    favorite: Boolean(d.favorite),
    created_at: d.created_at || "",
    updated_at: d.updated_at || "",
    _catMeta: DRAMA_CAT_META,
  };
}
