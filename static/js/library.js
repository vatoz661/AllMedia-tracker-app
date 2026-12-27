/* ============================================================
   Kütüphane (Grid/Tablo), Kayıt Modalı & Dikey Kapak Arama
   ============================================================ */

import {
  CATEGORIES, getPriorityMeta, state, $, $$, esc, todayStr, formatDateTR, formatFlexibleReleaseTR, calcDaysBetween,
  entryYear, formatNumber, formatRatingValue, confirmIfEnabled, getStatusLabel, resolveCoverSrc, renderPosterHtml, healEntryCoverInDom,
  formatReleaseBadgeHtml, appendReleaseDateNote, parseTagsList, toast, api, actions,
} from "./core.js";
import { GridRecyclerView, TableRecyclerView } from "./recycler.js";
import { EmptyState } from "./ui.js";
import { renderPluginEntryActions } from "./plugins.js";
import { renderModalSearchStrip } from "./search_engines.js";
import {
  loadAdvancedReviewForModal,
  onModalCategoryChanged,
  onModalProgressHoursChanged,
  collectAdvancedReviewPayload,
  bindAdvancedReviewEvents,
} from "./advanced_review.js";

const PLATFORM_PRESETS = {
  game:   ["PC", "Steam", "PS5", "PS4", "Xbox", "Switch", "Epic", "Steam Deck", "Mobil"],
  movie:  ["Sinema", "Netflix", "Prime", "Disney+", "HBO", "BluTV"],
  series: ["Netflix", "HBO", "Prime", "Disney+", "Apple TV+", "BluTV"],
  anime:  [],
  manga:  [],
  book:   [],
};

const GENRE_PRESETS = {
  game:   ["Aksiyon", "RPG", "Macera", "Simülasyon", "Strateji", "FPS", "Uçuş", "Açık Dünya", "Korku", "Bağımsız", "Yarış", "Dövüş", "Souls-like", "Roguelike"],
  movie:  ["Aksiyon", "Bilim Kurgu", "Dram", "Gerilim", "Komedi", "Korku", "Fantastik", "Suç", "Animasyon", "Belgesel"],
  series: ["Dram", "Bilim Kurgu", "Suç", "Gerilim", "Komedi", "Fantastik", "Aksiyon", "Gizem", "Tarih", "Mini Dizi"],
  anime:  ["Aksiyon", "Fantastik", "Dram", "Komedi", "Bilim Kurgu", "Romantik", "Mecha", "Günlük Yaşam", "Psikolojik", "Gizem"],
  manga:  ["Seinen", "Shounen", "Aksiyon", "Fantastik", "Dram", "Korku", "Psikolojik", "Romantik", "Komedi", "Bilim Kurgu"],
  book:   ["Bilim Kurgu", "Fantastik", "Roman", "Klasik", "Tarih", "Felsefe", "Polisiye", "Korku", "Biyografi", "Psikoloji"],
};

function platformIconFor(platformText, category) {
  const low = String(platformText || "").toLowerCase();
  if (!low) return "";
  if (low.includes("steam deck")) return"";
  if (low.includes("steam") || low.includes("pc") || low.includes("epic") || low.includes("gog")) return"";
  if (low.includes("ps5") || low.includes("ps4") || low.includes("ps3") || low.includes("playstation")) return"";
  if (low.includes("xbox")) return"";
  if (low.includes("switch") || low.includes("nintendo")) return"";
  if (low.includes("mobil") || low.includes("android") || low.includes("ios")) return"";
  if (low.includes("sinema") || low.includes("imax")) return"";
  if (low.includes("netflix") || low.includes("hbo") || low.includes("prime") || low.includes("disney") || low.includes("tv")) return"";
  return (CATEGORIES[category] || CATEGORIES.game).icon;
}

function renderCardMetaChipsHtml(entry) {
  const plat = String(entry.platform_meta || "").trim();
  const genres = parseTagsList(entry.tags || "");
  if (!plat && !genres.length) return "";
  const parts = [];
  if (plat) {
    parts.push(`<span class="card-plat-chip" title="Platform / Kaynak: ${esc(plat)}">${platformIconFor(plat, entry.category)} ${esc(plat)}</span>`);
  }
  const shown = genres.slice(0, 3);
  for (const g of shown) {
    parts.push(`<span class="card-genre-chip">${esc(g)}</span>`);
  }
  if (genres.length > shown.length) {
    parts.push(`<span class="card-genre-more" title="${esc(genres.slice(shown.length).join(", "))}">+${genres.length - shown.length}</span>`);
  }
  return `<div class="card-meta-chips">${parts.join("")}</div>`;
}

/* -------------------- Library View -------------------- */

function populateDynamicLibraryFilters() {
  const scopeEntries = state.entries.filter((e) => {
    if (state.libraryCategory === "all") return e.category !== "youtube";
    return e.category === state.libraryCategory;
  });

  // Platforms with frequency counts
  const platCounts = new Map();
  const tagCounts = new Map();
  for (let i = 0; i < scopeEntries.length; i++) {
    const e = scopeEntries[i];
    const plat = String(e.platform_meta || "").trim();
    if (plat) platCounts.set(plat, (platCounts.get(plat) || 0) + 1);
    const tags = parseTagsList(e.tags || "");
    for (let j = 0; j < tags.length; j++) {
      const t = tags[j];
      tagCounts.set(t, (tagCounts.get(t) || 0) + 1);
    }
  }

  const platSel = $("#filterPlatform");
  if (platSel) {
    const sortedPlats = Array.from(platCounts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "tr"));
    const validPlats = new Set(sortedPlats.map(([p]) => p));
    if (state.libraryPlatform !== "all" && !validPlats.has(state.libraryPlatform)) {
      state.libraryPlatform = "all";
    }
    platSel.innerHTML =
      `<option value="all">Tüm Platformlar</option>` +
      sortedPlats.map(([p, c]) => `<option value="${esc(p)}">${esc(p)} (${c})</option>`).join("");
    platSel.value = state.libraryPlatform;
  }

  const tagSel = $("#filterTag");
  if (tagSel) {
    const sortedTags = Array.from(tagCounts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "tr"));
    const validTags = new Set(sortedTags.map(([t]) => t));
    if (state.libraryTag !== "all" && !validTags.has(state.libraryTag)) {
      state.libraryTag = "all";
    }
    tagSel.innerHTML =
      `<option value="all">Tüm Türler</option>` +
      sortedTags.map(([t, c]) => `<option value="${esc(t)}">${esc(t)} (${c})</option>`).join("");
    tagSel.value = state.libraryTag;
  }

  const subCatWrap = $("#filterSubCatWrap");
  if (subCatWrap) {
    subCatWrap.style.display = state.libraryCategory === "all" ? "flex" : "none";
  }
  if (state.libraryCategory !== "all") {
    state.librarySubCat = "all";
  }
  if ($("#filterSubCategory")) $("#filterSubCategory").value = state.librarySubCat;
  if ($("#filterMinRating")) $("#filterMinRating").value = state.libraryMinRating;
  if ($("#filterPriority")) $("#filterPriority").value = state.libraryPriority;
}

function compareDateField(valA, valB, asc) {
  const a = String(valA || "").trim();
  const b = String(valB || "").trim();
  if (!a && !b) return 0;
  if (!a) return 1; // undated entries always sink to bottom
  if (!b) return -1;
  return asc ? a.localeCompare(b) : b.localeCompare(a);
}

function getFilteredLibraryEntries() {
  const q = state.searchQuery.trim().toLowerCase();
  const wantPlat = (state.libraryPlatform || "all").toLowerCase();
  const wantTag = (state.libraryTag || "all").toLowerCase();
  const wantMinRating = state.libraryMinRating || "all";
  const wantSubCat = state.libraryCategory === "all" ? (state.librarySubCat || "all") : "all";
  const wantPrio = state.libraryPriority || "all";

  let list = state.entries.filter((e) => {
    if (state.libraryCategory === "all" && e.category === "youtube") return false;
    if (state.libraryCategory !== "all" && e.category !== state.libraryCategory) return false;
    if (wantSubCat !== "all" && e.category !== wantSubCat) return false;
    if (state.libraryStatus !== "all" && e.status !== state.libraryStatus) return false;
    if (state.libraryYear !== "all" && entryYear(e) !== state.libraryYear) return false;
    if (state.libraryFavOnly && !e.favorite) return false;
    if (wantPlat !== "all" && String(e.platform_meta || "").trim().toLowerCase() !== wantPlat) return false;
    if (wantTag !== "all") {
      const tags = parseTagsList(e.tags || "");
      if (!tags.some((t) => t.toLowerCase() === wantTag)) return false;
    }
    if (wantMinRating !== "all") {
      const r = Number(e.rating) || 0;
      if (wantMinRating === "rated" && r <= 0) return false;
      if (wantMinRating === "unrated" && r > 0) return false;
      const minNum = parseFloat(wantMinRating);
      if (!Number.isNaN(minNum) && r < minNum) return false;
    }
    if (wantPrio !== "all" && (e.priority || "medium") !== wantPrio) return false;
    if (q) {
      const hay = e._hay || `${e.title} ${e.notes} ${e.platform_meta} ${e.tags || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const sort = state.librarySort;
  list.sort((a, b) => {
    if (sort === "updated_asc") return compareDateField(a.updated_at, b.updated_at, true) || a.id - b.id;
    if (sort === "created_desc") return compareDateField(a.created_at, b.created_at, false) || b.id - a.id;
    if (sort === "created_asc") return compareDateField(a.created_at, b.created_at, true) || a.id - b.id;
    if (sort === "title_asc") return a.title.localeCompare(b.title, "tr", { sensitivity: "base" }) || a.id - b.id;
    if (sort === "title_desc") return b.title.localeCompare(a.title, "tr", { sensitivity: "base" }) || b.id - a.id;
    if (sort === "rating_desc") return ((b.rating || 0) - (a.rating || 0)) || b.id - a.id;
    if (sort === "rating_asc") {
      const ar = Number(a.rating) || 0;
      const br = Number(b.rating) || 0;
      if (ar <= 0 && br > 0) return 1;
      if (br <= 0 && ar > 0) return -1;
      return (ar - br) || a.id - b.id;
    }
    if (sort === "end_desc") return compareDateField(a.end_date, b.end_date, false) || b.id - a.id;
    if (sort === "end_asc") return compareDateField(a.end_date, b.end_date, true) || a.id - b.id;
    if (sort === "start_desc") return compareDateField(a.start_date, b.start_date, false) || b.id - a.id;
    if (sort === "start_asc") return compareDateField(a.start_date, b.start_date, true) || a.id - b.id;
    if (sort === "release_desc") return compareDateField(a.release_date, b.release_date, false) || b.id - a.id;
    if (sort === "release_asc") return compareDateField(a.release_date, b.release_date, true) || a.id - b.id;
    if (sort === "progress_desc") return ((b.progress_current || 0) - (a.progress_current || 0)) || b.id - a.id;
    if (sort === "progress_asc") return ((a.progress_current || 0) - (b.progress_current || 0)) || a.id - b.id;
    if (sort === "priority_desc") {
      return (getPriorityMeta(b.priority).rank - getPriorityMeta(a.priority).rank) ||
        compareDateField(a.updated_at, b.updated_at, false) ||
        b.id - a.id;
    }
    return compareDateField(a.updated_at, b.updated_at, false) || b.id - a.id;
  });

  return list;
}

const SORT_FLIP_PAIRS = {
  updated_desc: "updated_asc",
  updated_asc: "updated_desc",
  created_desc: "created_asc",
  created_asc: "created_desc",
  title_asc: "title_desc",
  title_desc: "title_asc",
  rating_desc: "rating_asc",
  rating_asc: "rating_desc",
  end_desc: "end_asc",
  end_asc: "end_desc",
  start_desc: "start_asc",
  start_asc: "start_desc",
  release_desc: "release_asc",
  release_asc: "release_desc",
  progress_desc: "progress_asc",
  progress_asc: "progress_desc",
  priority_desc: "created_desc",
};

let libraryGridRecycler = null;
let libraryTableRecycler = null;

function entryCardVersionKey(e) {
  return `${e.id}|${e.updated_at || ""}|${e.favorite ? 1 : 0}|${e.rating}|${e.status}|${e.progress_current}|${e.progress_total}|${e.cover_url || ""}|${e.episode_avg_rating || 0}|${state.prefs?.language || "tr"}|${state.prefs?.rating_scale || "ten"}|${state.prefs?.date_format || "tr_short"}`;
}

function renderLibraryCardHtml(e, idx) {
  const cat = CATEGORIES[e.category];
  const pct = e.progress_total > 0 ? Math.min(100, Math.round((e.progress_current / e.progress_total) * 100)) : 0;
  const dateStr = e.start_date && e.end_date
    ? `${formatDateTR(e.start_date)} → ${formatDateTR(e.end_date)}`
    : e.end_date
      ? `Bitiş: ${formatDateTR(e.end_date)}`
      : e.start_date
        ? `Başlangıç: ${formatDateTR(e.start_date)}`
        : "Tarih eklenmedi";
  const days = calcDaysBetween(e.start_date, e.end_date);
  const progText = e.progress_total > 0
    ? `${formatNumber(e.progress_current)} / ${formatNumber(e.progress_total)} ${esc(e.progress_unit)}`
    : (e.progress_current > 0 ? `${formatNumber(e.progress_current)} ${esc(e.progress_unit)}` : "");

  const isHighPlanned = e.status === "planned" && e.priority === "high";
  const prioMeta = getPriorityMeta(e.priority);

  return `
    <article class="media-card ${isHighPlanned ? "is-high-hype" : ""}" style="--card-accent:${cat.color}" data-open-id="${e.id}">
      <div class="card-poster">
        ${renderPosterHtml(e, false, idx < 12)}
        <div class="poster-badges-top">
          <span class="cat-tag">${cat.icon} ${cat.singular}</span>
          ${e.rating > 0 ? `<span class="rating-badge">★ ${formatRatingValue(e.rating)}</span>` : ""}
        </div>
        <span class="poster-status-bar status-${e.status}">${getStatusLabel(e.status, e.category)}</span>
        ${["series", "anime"].includes(e.category) ? `<button class="poster-ep-btn" data-ep-id="${e.id}" title="Bölümleri Puanla (Isı Haritası)"><i>bar_chart</i>${e.episode_avg_rating > 0 ? ` ${formatNumber(e.episode_avg_rating)}` : ""}</button>` : ""}
        <button class="poster-search-btn" data-search-id="${e.id}" title="Dışarıda Ara"><i>search</i></button>
        <button class="poster-fav-btn ${e.favorite ? "is-fav" : ""}" data-fav-id="${e.id}" title="Favori">★</button>
      </div>
      <div class="card-body">
        <div class="card-title">${esc(e.title)}</div>
        ${renderCardMetaChipsHtml(e)}
        ${e.status === "planned" ? `<div style="margin-bottom:2px"><span class="prio-badge prio-${e.priority || "medium"}">${prioMeta.icon} ${prioMeta.label}</span></div>` : ""}
        <div class="card-dates">
          <span><i>calendar_month</i> ${dateStr}</span>
          ${days ? `<span style="color:var(--accent)">(${days}g)</span>` : ""}
        </div>
        ${progText ? `
          <div class="card-progress-row">
            <span><i>timer</i> ${progText}</span>
            ${e.progress_total > 0 ? `<span>%${pct}</span>` : ""}
          </div>
          ${e.progress_total > 0 ? `<div class="prog-bar-wrap" style="margin-top:2px"><div class="prog-bar-fill" style="width:${pct}%;background:${cat.color}"></div></div>` : ""}
        ` : ""}
        ${e.notes ? `<div class="card-note-preview">${esc(e.notes)}</div>` : ""}
      </div>
    </article>`;
}

function renderLibraryTableRowHtml(e, idx) {
  const cat = CATEGORIES[e.category];
  const prog = e.progress_total > 0
    ? `${formatNumber(e.progress_current)} / ${formatNumber(e.progress_total)} ${esc(e.progress_unit)}`
    : (e.progress_current > 0 ? `${formatNumber(e.progress_current)} ${esc(e.progress_unit)}` : "—");
  const startFmt = formatDateTR(e.start_date) || "";
  const endFmt = formatDateTR(e.end_date) || "";
  const days = calcDaysBetween(e.start_date, e.end_date);
  const daysChip = days ? `<small class="tbl-days-chip">(${days}g)</small>` : "";
  const compactDate = startFmt && endFmt
    ? `${startFmt} → ${endFmt}${daysChip}`
    : (endFmt ? `${endFmt}${daysChip}` : (startFmt || "—"));
  const subMetaParts = [];
  if (compactDate !== "—") subMetaParts.push(`<span><i>calendar_month</i> ${compactDate}</span>`);
  if (prog !== "—") subMetaParts.push(`<span><i>schedule</i> ${prog}</span>`);

  return `
    <tr data-open-id="${e.id}">
      <td class="col-title">
        <div class="tbl-title-cell">
          <div class="tbl-thumb">${renderPosterHtml(e, true, idx < 16)}</div>
          <div class="tbl-title-info">
            <div class="tbl-title-text" title="${esc(e.title)}">
              ${e.favorite ? '<i class="ic-xs ic-fill tbl-fav-ic">star</i>' : ""}
              <span class="tbl-title-name">${esc(e.title)}</span>
            </div>
            ${e.platform_meta ? `<div class="tbl-platform-text" title="${esc(e.platform_meta)}">${esc(e.platform_meta)}</div>` : ""}
            ${subMetaParts.length ? `<div class="tbl-sub-meta">${subMetaParts.join("")}</div>` : ""}
          </div>
        </div>
      </td>
      <td class="col-cat"><span class="cat-tag" style="border-color:${cat.color}55">${cat.icon} ${cat.singular}</span></td>
      <td class="col-status">
        <div class="tbl-status-wrap">
          <span class="poster-status-bar status-${e.status}">${getStatusLabel(e.status, e.category)}</span>
          ${e.status === "planned" ? `<span class="prio-badge prio-${e.priority || "medium"}">${getPriorityMeta(e.priority).icon} ${getPriorityMeta(e.priority).short}</span>` : ""}
        </div>
      </td>
      <td class="col-start">${startFmt || "—"}</td>
      <td class="col-end">
        <span class="tbl-date-full">${endFmt || "—"}${daysChip}</span>
        <span class="tbl-date-compact">${compactDate}</span>
      </td>
      <td class="col-prog" title="${prog !== "—" ? esc(prog) : ""}">${prog}</td>
      <td class="col-rating">${e.rating > 0 ? `<span class="rating-badge"><i class="ic-xs ic-fill">star</i> ${formatRatingValue(e.rating)}</span>` : "—"}</td>
      <td class="col-actions">
        <div class="tbl-actions-wrap">
          ${["series", "anime"].includes(e.category) ? `<button class="btn-secondary btn-xs" data-ep-id="${e.id}" title="Bölümleri Puanla (Isı Haritası)"><i>bar_chart</i></button>` : ""}
          <button class="btn-secondary btn-xs" data-search-id="${e.id}" title="Özel arama motorunda ara"><i>search</i></button>
        </div>
      </td>
    </tr>`;
}

function pauseLibraryRecycler() {
  libraryGridRecycler?.pause();
  libraryTableRecycler?.pause();
}

function refreshLibraryRecyclerLayout() {
  libraryGridRecycler?.invalidateMeasurement();
  if (libraryTableRecycler && libraryTableRecycler.active) {
    libraryTableRecycler.measured = false;
    libraryTableRecycler.lastRangeKey = "";
    libraryTableRecycler.scheduleUpdate();
  }
}

function renderLibrary() {
  // Sync filter UI & dynamic filter options
  populateDynamicLibraryFilters();
  $$("#statusPills .pill").forEach((p) => {
    p.classList.toggle("active", p.dataset.status === state.libraryStatus);
  });
  $("#filterYear").value = state.libraryYear;
  $("#filterSort").value = state.librarySort;
  $("#filterFav").checked = state.libraryFavOnly;
  $$(".vt-btn").forEach((b) => b.classList.toggle("active", b.dataset.mode === state.libraryMode));

  const advCount = [
    state.libraryPlatform !== "all",
    state.libraryTag !== "all",
    state.libraryMinRating !== "all",
    state.libraryCategory === "all" && state.librarySubCat !== "all",
    state.libraryPriority !== "all",
  ].filter(Boolean).length;

  const advDrawer = $("#libraryAdvFilters");
  if (advDrawer) advDrawer.style.display = state.libraryAdvFiltersOpen ? "grid" : "none";
  const advBtn = $("#btnToggleAdvFilters");
  if (advBtn) advBtn.classList.toggle("active", state.libraryAdvFiltersOpen || advCount > 0);
  const advBadge = $("#advFilterCountBadge");
  if (advBadge) {
    advBadge.textContent = String(advCount);
    advBadge.style.display = advCount > 0 ? "inline-flex" : "none";
  }

  const items = getFilteredLibraryEntries();
  const totalInScope = state.entries.filter((e) =>
    state.libraryCategory === "all" ? e.category !== "youtube" : e.category === state.libraryCategory
  ).length;
  const hasFilter =
    state.libraryStatus !== "all" ||
    state.libraryYear !== "all" ||
    state.libraryFavOnly ||
    advCount > 0 ||
    state.searchQuery.trim() !== "";
  $("#libraryCountText").textContent = hasFilter
    ? `${items.length} / ${totalInScope} kayıt gösteriliyor`
    : `${items.length} kayıt gösteriliyor`;
  $("#btnClearFilters").style.display = hasFilter ? "inline-flex" : "none";

  const container = $("#libraryContainer");
  if (!items.length) {
    pauseLibraryRecycler();
    container.className = "media-grid";
    container.innerHTML = EmptyState({
      iconName: state.libraryCategory === "all" ? "folder_copy" : CATEGORIES[state.libraryCategory].icon,
      title: hasFilter ? "Filtrelere uygun kayıt bulunamadı" : "Bu bölüm henüz boş",
      subtitle: hasFilter
        ? "Arama kelimesini veya filtreleri temizleyip tekrar deneyebilirsin."
        : "Yeni bir kayıt ekleyerek başlangıç-bitiş tarihlerini ve notlarını tutmaya başla.",
      actionHtml: `
        <button class="btn-primary" id="libEmptyAdd"><i>add</i> Yeni Kayıt Ekle</button>
        ${state.entries.length === 0 ? `<button class="btn-secondary" id="libEmptySeed"><i>auto_awesome</i> Örnek Verilerle Dene</button>` : ""}
      `,
    });
    $("#libEmptyAdd")?.addEventListener("click", () => {
      openEntryModal(null, state.libraryCategory === "all" ? "game" : state.libraryCategory);
    });
    $("#libEmptySeed")?.addEventListener("click", actions.seedSampleData);
    return;
  }

  if (state.libraryMode === "table") {
    libraryGridRecycler?.pause();
    if (!libraryTableRecycler) {
      libraryTableRecycler = new TableRecyclerView(container, {
        colgroupHtml: `
          <colgroup>
            <col class="col-title" />
            <col class="col-cat" />
            <col class="col-status" />
            <col class="col-start" />
            <col class="col-end" />
            <col class="col-prog" />
            <col class="col-rating" />
            <col class="col-actions" />
          </colgroup>`,
        headerHtml: `
          <tr>
            <th class="col-title">İsim</th>
            <th class="col-cat">Kategori</th>
            <th class="col-status">Durum</th>
            <th class="col-start">Başlangıç</th>
            <th class="col-end">Bitiş</th>
            <th class="col-prog">Süre / İlerleme</th>
            <th class="col-rating">Puan</th>
            <th class="col-actions">Ara</th>
          </tr>`,
        colSpan: 8,
        rowHeight: 64,
        overscan: 10,
        renderRowHtml: renderLibraryTableRowHtml,
      });
    }
    libraryTableRecycler.setItems(items);
    return;
  }

  // Poster Grid Mode — Windowed RecyclerView (O(viewport) DOM nodes & RAM)
  libraryTableRecycler?.pause();
  if (!libraryGridRecycler) {
    libraryGridRecycler = new GridRecyclerView(container, {
      viewportClass: "media-grid",
      getFixedColumns: (vw) => (vw <= 640 ? 2 : 0),
      getMinCardWidth: () => {
        const dens = document.documentElement.dataset.density || state.prefs?.card_density || "normal";
        if (dens === "compact") return 158;
        if (dens === "comfortable" || dens === "cozy") return 265;
        return 205;
      },
      getGap: () => {
        if (window.innerWidth <= 640) return 10;
        const dens = document.documentElement.dataset.density || state.prefs?.card_density || "normal";
        if (dens === "compact") return 10;
        if (dens === "comfortable" || dens === "cozy") return 22;
        return 16;
      },
      estimatedRowHeight: 410,
      overscanRows: 2,
      maxPoolSize: 64,
      getKey: entryCardVersionKey,
      renderItemHtml: renderLibraryCardHtml,
    });
  }
  libraryGridRecycler.setItems(items);
}

/* -------------------- Add / Edit Entry Modal -------------------- */

let modalEntryPriority = "medium";
let modalExternalId = "";
let lastOnlinePickedItem = null;
let synopsisState = {
  text: "",
  originalText: "",
  showingOriginal: false,
  source: "",
  expanded: false,
  editing: false,
};

function getCurrentSynopsisValue() {
  if (synopsisState.editing) {
    return ($("#fSynopsis")?.value || "").trim();
  }
  if (synopsisState.showingOriginal && synopsisState.originalText) {
    return synopsisState.originalText.trim();
  }
  return (synopsisState.text || "").trim();
}

function renderSynopsisBox() {
  const readWrap = $("#synopsisReadWrap");
  const editWrap = $("#synopsisEditWrap");
  const textEl = $("#synopsisText");
  const expandBtn = $("#btnExpandSynopsis");
  const srcPill = $("#synopsisSourcePill");
  const langBtn = $("#btnToggleSynopsisLang");
  const editBtn = $("#btnEditSynopsis");
  if (!readWrap || !editWrap || !textEl) return;

  const displayTxt = synopsisState.showingOriginal && synopsisState.originalText
    ? synopsisState.originalText
    : synopsisState.text;

  if (srcPill) {
    if (synopsisState.source && displayTxt) {
      srcPill.textContent = synopsisState.showingOriginal ? "Orijinal (EN)" : synopsisState.source;
      srcPill.style.display = "inline-flex";
    } else {
      srcPill.style.display = "none";
    }
  }

  if (langBtn) {
    if (synopsisState.originalText && !synopsisState.editing) {
      langBtn.style.display = "inline-flex";
      langBtn.textContent = synopsisState.showingOriginal ?"Türkçe" : "Orijinal";
    } else {
      langBtn.style.display = "none";
    }
  }

  if (editBtn) {
    editBtn.textContent = synopsisState.editing ?"" : "";
    editBtn.title = synopsisState.editing ? "Okuma görünümüne dön" : "Özeti düzenle";
  }

  if (synopsisState.editing) {
    readWrap.style.display = "none";
    editWrap.style.display = "flex";
    $("#fSynopsis").value = displayTxt;
    return;
  }

  editWrap.style.display = "none";
  readWrap.style.display = "block";

  if (!displayTxt) {
    textEl.textContent = "Henüz hikaye özeti eklenmedi — 'Özeti Çek'ile internetten getirebilir veya ile kendin yazabilirsin.";
    textEl.className = "synopsis-text is-empty";
    expandBtn.style.display = "none";
    return;
  }

  textEl.textContent = displayTxt;
  textEl.className = `synopsis-text ${synopsisState.expanded ? "" : "clamped"}`;
  const isLong = displayTxt.length > 210 || displayTxt.includes("\n");
  expandBtn.style.display = isLong ? "inline-flex" : "none";
  expandBtn.textContent = synopsisState.expanded ? "Daralt ▴" : "Devamını Oku ▾";
}

async function fetchSynopsisForModal(rawSynopsis = "", silentIfMissing = false) {
  const title = $("#fTitle").value.trim();
  if (!title && !rawSynopsis) {
    toast("Özet çekmek için önce bir isim yaz.", "error");
    $("#fTitle").focus();
    return;
  }
  const btn = $("#btnFetchSynopsis");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Çekiliyor...";
  }
  try {
    const res = await api("/api/synopsis/fetch", {
      method: "POST",
      body: JSON.stringify({
        category: state.modalCategory,
        title,
        raw_synopsis: rawSynopsis,
      }),
    });
    if (res.synopsis) {
      synopsisState.text = res.synopsis;
      synopsisState.originalText = res.original_synopsis || "";
      synopsisState.showingOriginal = false;
      synopsisState.source = res.source || "";
      synopsisState.expanded = false;
      synopsisState.editing = false;
      $("#fSynopsis").value = res.synopsis;
      renderSynopsisBox();
      if (!silentIfMissing) {
        toast(res.translated ? "Hikaye özeti çekildi ve Türkçe'ye çevrildi ✓" : "Hikaye özeti çekildi ✓", "success");
      }
    } else if (!silentIfMissing) {
      toast("Bu yapım için internetten özet bulunamadı.", "info");
    }
  } catch (err) {
    if (!silentIfMissing) toast("Özet çekilemedi: " + err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Özeti Çek";
    }
  }
}

function updateReleaseDatePretty() {
  const el = $("#releaseDatePretty");
  const inp = $("#fReleaseDate");
  if (!el || !inp) return;
  const val = inp.value.trim();
  el.textContent = val ? formatFlexibleReleaseTR(val) : "";
}

async function fetchReleaseDateForModal() {
  const title = $("#fTitle").value.trim();
  if (!title) {
    toast("Çıkış tarihini çekmek için önce bir isim yaz.", "error");
    $("#fTitle").focus();
    return;
  }
  const btn = $("#btnFetchReleaseDate");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "...";
  }
  try {
    const res = await api("/api/release-date/fetch", {
      method: "POST",
      body: JSON.stringify({ category: state.modalCategory, title }),
    });
    if (res.release_date) {
      $("#fReleaseDate").value = res.release_date;
      updateReleaseDatePretty();
      toast(`Çıkış tarihi çekildi: ${formatFlexibleReleaseTR(res.release_date)}${res.source ?`(${res.source})` : ""} `, "success");
    } else {
      toast("Bu eser için internetten çıkış tarihi bulunamadı.", "info");
    }
  } catch (err) {
    toast("Çıkış tarihi çekilemedi: " + err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Çek";
    }
  }
}

function setEntryModalPriority(prio) {
  modalEntryPriority = (prio === "high" || prio === "low") ? prio : "medium";
  $$("#entryPriorityPicker .prio-chip").forEach((c) => {
    c.classList.toggle("active", c.dataset.entryPrio === modalEntryPriority);
  });
}

function toggleEntryPriorityVisibility() {
  const grp = $("#fPriorityGroup");
  if (!grp) return;
  grp.style.display = $("#fStatus").value === "planned" ? "flex" : "none";
}

function renderModalQuickChips() {
  const catKey = state.modalCategory || "game";
  const platWrap = $("#entryPlatformChips");
  if (platWrap) {
    const plats = PLATFORM_PRESETS[catKey] || [];
    const curPlat = ($("#fPlatform")?.value || "").trim().toLowerCase();
    if (!plats.length) {
      platWrap.innerHTML = "";
    } else {
      platWrap.innerHTML = plats.map((p) => {
        const active = curPlat === p.toLowerCase();
        return `<button type="button" class="qt-chip ${active ? "is-picked" : ""}" data-entry-plat="${esc(p)}">${esc(p)}</button>`;
      }).join("");
    }
  }

  const genWrap = $("#entryGenreChips");
  if (genWrap) {
    const presets = GENRE_PRESETS[catKey] || [];
    const pickedSet = new Set(parseTagsList($("#fTags")?.value || "").map((t) => t.toLowerCase()));
    genWrap.innerHTML = presets.map((g) => {
      const active = pickedSet.has(g.toLowerCase());
      return `<button type="button" class="qt-chip ${active ? "is-picked" : ""}" data-entry-genre="${esc(g)}">${active ? "✓ " : "+ "}${esc(g)}</button>`;
    }).join("");
  }
}

async function fetchGenresForModal() {
  const title = $("#fTitle").value.trim();
  if (!title) {
    toast("Tür çekmek için önce bir isim yaz.", "error");
    $("#fTitle").focus();
    return;
  }
  const btn = $("#btnFetchGenres");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Çekiliyor...";
  }
  try {
    const res = await api("/api/genres/fetch", {
      method: "POST",
      body: JSON.stringify({ category: state.modalCategory, title }),
    });
    const fetched = Array.isArray(res.genres) ? res.genres : [];
    if (fetched.length) {
      const existing = parseTagsList($("#fTags").value);
      const seen = new Set(existing.map((x) => x.toLowerCase()));
      for (const g of fetched) {
        if (!seen.has(g.toLowerCase())) {
          existing.push(g);
          seen.add(g.toLowerCase());
        }
      }
      $("#fTags").value = existing.join(", ");
      renderModalQuickChips();
      toast(`Türler eklendi: ${fetched.join(", ")}${res.source ?`(${res.source})` : ""} `, "success");
    } else {
      toast("Bu eser için internetten tür bulunamadı; aşağıdan seçebilir veya kendin yazabilirsin.", "info");
    }
  } catch (err) {
    toast("Türler çekilemedi: " + err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Türleri Çek";
    }
  }
}

function setModalCategory(catKey) {
  state.modalCategory = catKey;
  if (modalExternalId.startsWith("mal:") && !modalExternalId.startsWith(`mal:${catKey}:`)) {
    modalExternalId = "";
  }
  const cat = CATEGORIES[catKey] || CATEGORIES.game;
  $$("#categoryPicker .cat-chip").forEach((c) => c.classList.toggle("active", c.dataset.cat === catKey));
  $("#labelPlatform").textContent = cat.metaLabel;
  $("#fPlatform").placeholder = cat.metaPlaceholder;
  if (!$("#fProgUnit").dataset.userEdited) {
    $("#fProgUnit").value = cat.unit;
  }
  $("#coverPlaceholder .cover-ph-icon").textContent = cat.iconName || "stadia_controller";
  renderModalQuickChips();
  renderModalSearchStrip();
  onModalCategoryChanged(catKey);
}

function updateCoverPreview(url) {
  const img = $("#coverPreviewImg");
  const ph = $("#coverPlaceholder");
  if (url) {
    const editingIdSnapshot = state.editingId;
    img.dataset.errStep = "0";
    img.referrerPolicy = "no-referrer";
    img.onload = () => {
      img.style.display = "block";
      ph.style.display = "none";
      if (editingIdSnapshot && state.editingId === editingIdSnapshot) {
        healEntryCoverInDom(editingIdSnapshot, url, img.currentSrc || img.src);
      }
    };
    img.onerror = () => {
      const step = Number(img.dataset.errStep || "0");
      if (step === 0) {
        img.dataset.errStep = "1";
        const base = resolveCoverSrc(url);
        const sep = base.includes("?") ? "&" : "?";
        setTimeout(() => {
          if (state.editingId === editingIdSnapshot) img.src = `${base}${sep}_r=1`;
        }, 500);
        return;
      }
      if (step === 1 && /^https?:\/\//i.test(url)) {
        img.dataset.errStep = "2";
        img.src = url;
        return;
      }
      img.style.display = "none";
      ph.style.display = "flex";
    };
    img.src = resolveCoverSrc(url);
    img.style.display = "block";
    ph.style.display = "none";
  } else {
    img.onload = null;
    img.onerror = null;
    img.src = "";
    img.style.display = "none";
    ph.style.display = "flex";
  }
}

function updateRatingDisplay(val) {
  const n = parseFloat(val) || 0;
  $("#ratingValueDisplay").textContent = n > 0 ? `★ ${formatNumber(n)} / 10` : "Puansız";
}

function openEntryModal(entry = null, defaultCat = null) {
  if (entry && entry.category === "youtube") {
    actions.openYoutubeModal(entry);
    return;
  }
  state.editingId = entry ? entry.id : null;
  modalExternalId = entry ? (entry.external_id || "") : "";
  lastOnlinePickedItem = null;
  $("#entryForm").reset();
  $("#onlineResults").innerHTML = "";
  if ($("#altCoversPanel")) $("#altCoversPanel").style.display = "none";
  if ($("#altCoversGrid")) $("#altCoversGrid").innerHTML = "";
  $("#onlineSearchInput").value = "";
  $("#fProgUnit").dataset.userEdited = "";

  const catKey = entry ? entry.category : (defaultCat || (state.libraryCategory !== "all" ? state.libraryCategory : "game"));
  setModalCategory(catKey);

  if (entry) {
    $("#modalTitle").textContent = "Kaydı Düzenle";
    $("#fId").value = entry.id;
    $("#fTitle").value = entry.title;
    $("#fStatus").value = entry.status;
    $("#fPlatform").value = entry.platform_meta || "";
    $("#fTags").value = entry.tags || "";
    $("#fReleaseDate").value = entry.release_date || "";
    updateReleaseDatePretty();
    $("#fStartDate").value = entry.start_date || "";
    $("#fEndDate").value = entry.end_date || "";
    $("#fProgCurrent").value = entry.progress_current || "";
    $("#fProgTotal").value = entry.progress_total || "";
    $("#fProgUnit").value = entry.progress_unit || CATEGORIES[catKey].unit;
    $("#fProgUnit").dataset.userEdited = "1";
    $("#fRating").value = entry.rating || 0;
    updateRatingDisplay(entry.rating || 0);
    $("#fFavorite").checked = Boolean(entry.favorite);
    $("#fNotes").value = entry.notes || "";
    synopsisState = {
      text: entry.synopsis || "",
      originalText: "",
      showingOriginal: false,
      source: "",
      expanded: false,
      editing: false,
    };
    $("#fSynopsis").value = entry.synopsis || "";
    renderSynopsisBox();
    $("#fCoverUrl").value = entry.cover_url || "";
    updateCoverPreview(entry.cover_url || "");
    setEntryModalPriority(entry.priority || "medium");
    $("#btnDeleteEntry").style.display = "inline-flex";
    $("#btnOpenEpisodesFromEntry").style.display = ["series", "anime"].includes(entry.category) ? "inline-flex" : "none";
  } else {
    $("#modalTitle").textContent = "Yeni Kayıt Ekle";
    $("#fId").value = "";
    $("#fStatus").value = "in_progress";
    $("#fPlatform").value = "";
    $("#fTags").value = "";
    $("#fReleaseDate").value = "";
    updateReleaseDatePretty();
    $("#fStartDate").value = todayStr();
    $("#fEndDate").value = "";
    $("#fProgUnit").value = CATEGORIES[catKey].unit;
    $("#fRating").value = 0;
    updateRatingDisplay(0);
    $("#fCoverUrl").value = "";
    updateCoverPreview("");
    synopsisState = {
      text: "",
      originalText: "",
      showingOriginal: false,
      source: "",
      expanded: false,
      editing: false,
    };
    $("#fSynopsis").value = "";
    renderSynopsisBox();
    setEntryModalPriority("medium");
    $("#btnDeleteEntry").style.display = "none";
    $("#btnOpenEpisodesFromEntry").style.display = "none";
  }

  toggleEntryPriorityVisibility();
  renderModalQuickChips();
  loadAdvancedReviewForModal(entry, catKey);
  renderPluginEntryActions(entry, $("#entryModalPluginActions"));
  $("#entryModal").classList.add("open");
  $("#entryModal").setAttribute("aria-hidden", "false");
  renderModalSearchStrip();
  setTimeout(() => $("#fTitle").focus(), 40);
}

function closeEntryModal() {
  $("#entryModal").classList.remove("open");
  $("#entryModal").setAttribute("aria-hidden", "true");
  state.editingId = null;
}

async function saveEntryFromModal(ev) {
  ev.preventDefault();
  const payload = {
    title: $("#fTitle").value.trim(),
    category: state.modalCategory,
    status: $("#fStatus").value,
    platform_meta: $("#fPlatform").value.trim(),
    tags: $("#fTags").value.trim(),
    release_date: $("#fReleaseDate").value.trim(),
    start_date: $("#fStartDate").value,
    end_date: $("#fEndDate").value,
    progress_current: parseFloat($("#fProgCurrent").value) || 0,
    progress_total: parseFloat($("#fProgTotal").value) || 0,
    progress_unit: $("#fProgUnit").value.trim() || CATEGORIES[state.modalCategory].unit,
    rating: parseFloat($("#fRating").value) || 0,
    favorite: $("#fFavorite").checked,
    notes: $("#fNotes").value.trim(),
    synopsis: getCurrentSynopsisValue(),
    cover_url: $("#fCoverUrl").value.trim(),
    priority: modalEntryPriority,
    review: collectAdvancedReviewPayload(),
    ...(modalExternalId ? { external_id: modalExternalId } : {}),
  };

  if (!payload.title) {
    toast("Lütfen bir isim gir.", "error");
    return;
  }

  const btn = $("#btnSaveEntry");
  btn.disabled = true;
  try {
    if (state.editingId) {
      await api(`/api/entries/${state.editingId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      toast("Kayıt güncellendi ✓", "success");
    } else {
      await api("/api/entries", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      toast("Yeni kayıt eklendi ✓", "success");
    }
    closeEntryModal();
    await actions.loadEntries();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

async function deleteEditingEntry() {
  if (!state.editingId) return;
  const entry = state.entries.find((e) => e.id === state.editingId);
  if (!confirmIfEnabled(`"${entry?.title || "Bu kayıt"}" kalıcı olarak silinsin mi?`)) return;
  try {
    await api(`/api/entries/${state.editingId}`, { method: "DELETE" });
    toast("Kayıt silindi.", "info");
    closeEntryModal();
    await actions.loadEntries();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleOnlineSearch() {
  const q = ($("#onlineSearchInput").value.trim() || $("#fTitle").value.trim());
  if (!q) {
    toast("Aramak için bir isim yaz.", "error");
    return;
  }
  const resWrap = $("#onlineResults");
  const btn = $("#btnOnlineSearch");
  btn.disabled = true;
  btn.textContent = "Aranıyor...";
  resWrap.innerHTML = `<div style="grid-column:1/-1;color:var(--text-muted);font-size:12px">İnternetten aranıyor...</div>`;

  try {
    const data = await api(`/api/search?category=${encodeURIComponent(state.modalCategory)}&q=${encodeURIComponent(q)}`);
    if (!data.online && data.error) {
      resWrap.innerHTML = `<div style="grid-column:1/-1;color:#fda4af;font-size:12px"><i>warning</i> ${esc(data.error)}</div>`;
      return;
    }
    const list = data.results || [];
    if (!list.length) {
      resWrap.innerHTML = `<div style="grid-column:1/-1;color:var(--text-muted);font-size:12px">Sonuç bulunamadı. Farklı bir yazımla deneyebilir veya PC'den resim seçebilirsin.</div>`;
      return;
    }
    resWrap.innerHTML = list.map((r, idx) => {
      const ori = r.orientation === "vertical"
        ? `<span class="ori-badge ori-v">Dikey ✓</span>`
        : (r.orientation === "horizontal" ? `<span class="ori-badge ori-h">Yatay</span>` : "");
      const relBadge = formatReleaseBadgeHtml(r);
      const fb = (r.fallback_cover_urls && r.fallback_cover_urls[0]) || r.fallback_cover_url || "";
      return `
      <button type="button" class="online-item" data-oidx="${idx}">
        <div class="online-item-thumb">
          ${r.cover_url
            ? `<img src="${esc(resolveCoverSrc(r.cover_url))}" alt="" onerror="if(this.dataset.fb && this.src!==this.dataset.fb){this.src=this.dataset.fb;}" data-fb="${esc(fb ? resolveCoverSrc(fb) : "")}" />`
            : `<div style="width:100%;height:100%;display:flex;align-items:center;justify-content:center;font-size:18px;background:rgba(15,23,42,0.8)">${(CATEGORIES[state.modalCategory] || CATEGORIES.game).icon}</div>`}
        </div>
        <div class="online-item-info">
          <div class="online-item-title">${esc(r.title)}</div>
          <div class="online-item-sub">${esc(r.subtitle || "")}</div>
          <div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:2px">${ori}${relBadge}</div>
        </div>
      </button>`;
    }).join("");

    resWrap.querySelectorAll(".online-item").forEach((el) => {
      el.addEventListener("click", async () => {
        const item = list[Number(el.dataset.oidx)];
        if (!item) return;
        lastOnlinePickedItem = item;
        if (item.external_id) {
          modalExternalId = item.external_id;
        }
        $("#fTitle").value = item.title;
        renderModalSearchStrip();
        if (item.platform_meta && !$("#fPlatform").value.trim()) {
          $("#fPlatform").value = item.platform_meta;
        }
        if (Array.isArray(item.genres) && item.genres.length && !$("#fTags").value.trim()) {
          $("#fTags").value = item.genres.join(", ");
        }
        renderModalQuickChips();
        if (item.progress_total > 0 && !$("#fProgTotal").value) {
          $("#fProgTotal").value = item.progress_total;
        }
        if (item.original_release_date) {
          $("#fReleaseDate").value = item.original_release_date;
          updateReleaseDatePretty();
        }
        if (item.release_date && $("#fStatus").value === "planned") {
          $("#fStartDate").value = item.release_date;
          appendReleaseDateNote($("#fNotes"), item);
          toast(`Planlanan çıkış tarihi dolduruldu: ${formatDateTR(item.release_date)} `, "success");
        }
        // Automatically fetch/translate synopsis in background without overriding user's notes
        fetchSynopsisForModal(item.synopsis || "", true);
        if (item.cover_url) {
          toast("Dikey kapak yerel önbelleğe kaydediliyor...", "info");
          try {
            const cached = await api("/api/covers/cache", {
              method: "POST",
              body: JSON.stringify({
                url: item.cover_url,
                fallback_url: item.fallback_cover_url || "",
                fallback_urls: item.fallback_cover_urls || [],
                prefer_vertical: true,
              }),
            });
            $("#fCoverUrl").value = cached.cover_url;
            updateCoverPreview(cached.cover_url);
            const label = cached.orientation === "vertical" ? "Dikey kapak kaydedildi ✓" : "Kapak kaydedildi ✓";
            toast(label, "success");
          } catch {
            $("#fCoverUrl").value = item.cover_url;
            updateCoverPreview(item.cover_url);
          }
        }
        resWrap.innerHTML = "";
      });
    });
  } catch (err) {
    resWrap.innerHTML = `<div style="grid-column:1/-1;color:#fda4af;font-size:12px">Hata: ${esc(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "İnternetten Bul";
  }
}

async function handleAlternativeCoversSearch() {
  const title = $("#fTitle").value.trim() || $("#onlineSearchInput").value.trim();
  if (!title) {
    toast("Alternatif kapak aramak için önce bir isim yaz.", "error");
    $("#fTitle").focus();
    return;
  }
  const btn = $("#btnAltCovers");
  const panel = $("#altCoversPanel");
  const grid = $("#altCoversGrid");
  const titleEl = $("#altCoversTitle");
  if (!panel || !grid) return;

  btn.disabled = true;
  btn.textContent = "Kapaklar aranıyor...";
  panel.style.display = "flex";
  titleEl.textContent = ` "${title}"için alternatif dikey kapaklar...`;
  grid.innerHTML = `<div style="grid-column:1/-1;color:var(--text-muted);font-size:12px;padding:6px">Steam 2x, SteamGridDB, Wikipedia ve diğer kaynaklar taranıyor...</div>`;

  try {
    const res = await api("/api/covers/alternatives", {
      method: "POST",
      body: JSON.stringify({ category: state.modalCategory, title }),
    });
    const list = res.covers || [];
    if (!list.length) {
      grid.innerHTML = `<div style="grid-column:1/-1;color:var(--text-muted);font-size:12px;padding:6px">Alternatif kapak bulunamadı.</div>`;
      return;
    }
    titleEl.textContent = ` "${title}" — ${list.length} kapak bulundu (tıklayıp seç)`;
    grid.innerHTML = list.map((c, idx) => `
      <button type="button" class="alt-cover-card" data-alt-cidx="${idx}" title="${esc(c.label || c.source)}">
        <div class="alt-cover-thumb">
          <img src="${esc(resolveCoverSrc(c.url))}" alt="" loading="lazy" />
          <span class="ori-badge ${c.orientation === "vertical" ? "ori-v" : "ori-h"}">${c.orientation === "vertical" ? "Dikey ✓" : "Yatay"}</span>
        </div>
        <div class="alt-cover-src">${esc(c.source || "")}</div>
      </button>
    `).join("");

    grid.querySelectorAll("[data-alt-cidx]").forEach((el) => {
      el.addEventListener("click", async () => {
        const picked = list[Number(el.dataset.altCidx)];
        if (!picked) return;
        toast("Kapak yerel önbelleğe kaydediliyor...", "info");
        try {
          const cached = await api("/api/covers/cache", {
            method: "POST",
            body: JSON.stringify({
              url: picked.url,
              prefer_vertical: picked.orientation === "vertical",
            }),
          });
          $("#fCoverUrl").value = cached.cover_url;
          updateCoverPreview(cached.cover_url);
          toast(cached.orientation === "vertical" ? "Yeni dikey kapak seçildi ✓" : "Kapak seçildi ✓", "success");
        } catch {
          $("#fCoverUrl").value = picked.url;
          updateCoverPreview(picked.url);
        }
        panel.style.display = "none";
      });
    });
  } catch (err) {
    grid.innerHTML = `<div style="grid-column:1/-1;color:#fda4af;font-size:12px;padding:6px">Hata: ${esc(err.message)}</div>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "Alternatif Kapak Seç";
  }
}

async function uploadCoverFile(file) {
  if (!file || !file.type.startsWith("image/")) {
    toast("Lütfen geçerli bir görsel dosyası seç.", "error");
    return;
  }
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      const res = await api("/api/covers/upload", {
        method: "POST",
        body: JSON.stringify({ data_url: reader.result }),
      });
      $("#fCoverUrl").value = res.cover_url;
      updateCoverPreview(res.cover_url);
      toast("Kapak görseli yüklendi ✓", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  };
  reader.readAsDataURL(file);
}


export function bindLibraryEvents() {
  $$("#statusPills .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      state.libraryStatus = pill.dataset.status;
      renderLibrary();
    });
  });

  $("#filterYear").addEventListener("change", (ev) => {
    state.libraryYear = ev.target.value;
    renderLibrary();
  });

  $("#filterSort").addEventListener("change", (ev) => {
    state.librarySort = ev.target.value;
    renderLibrary();
  });

  $("#btnFlipSortDir")?.addEventListener("click", () => {
    state.librarySort = SORT_FLIP_PAIRS[state.librarySort] || "title_asc";
    renderLibrary();
  });

  $("#btnToggleAdvFilters")?.addEventListener("click", () => {
    state.libraryAdvFiltersOpen = !state.libraryAdvFiltersOpen;
    renderLibrary();
  });

  $("#filterSubCategory")?.addEventListener("change", (ev) => {
    state.librarySubCat = ev.target.value;
    renderLibrary();
  });

  $("#filterPlatform")?.addEventListener("change", (ev) => {
    state.libraryPlatform = ev.target.value;
    renderLibrary();
  });

  $("#filterTag")?.addEventListener("change", (ev) => {
    state.libraryTag = ev.target.value;
    renderLibrary();
  });

  $("#filterMinRating")?.addEventListener("change", (ev) => {
    state.libraryMinRating = ev.target.value;
    renderLibrary();
  });

  $("#filterPriority")?.addEventListener("change", (ev) => {
    state.libraryPriority = ev.target.value;
    renderLibrary();
  });

  $("#filterFav").addEventListener("change", (ev) => {
    state.libraryFavOnly = ev.target.checked;
    renderLibrary();
  });

  $$(".vt-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.libraryMode = btn.dataset.mode;
      renderLibrary();
    });
  });

  $("#btnClearFilters").addEventListener("click", () => {
    state.libraryStatus = "all";
    state.libraryYear = "all";
    state.libraryPlatform = "all";
    state.libraryTag = "all";
    state.libraryMinRating = "all";
    state.librarySubCat = "all";
    state.libraryPriority = "all";
    state.libraryFavOnly = false;
    state.searchQuery = "";
    $("#globalSearch").value = "";
    renderLibrary();
  });

  // Delegated clicks inside main area (open entry, fav toggle, search, episodes, quick +1, quick done, goto cat)

  $("#btnCloseModal").addEventListener("click", closeEntryModal);
  $("#btnCancelModal").addEventListener("click", closeEntryModal);
  $("#entryModal").addEventListener("click", (ev) => {
    if (ev.target === $("#entryModal")) closeEntryModal();
  });

  $$("#categoryPicker .cat-chip").forEach((chip) => {
    chip.addEventListener("click", () => setModalCategory(chip.dataset.cat));
  });

  $("#fProgUnit").addEventListener("input", () => {
    $("#fProgUnit").dataset.userEdited = "1";
  });

  $("#fStatus").addEventListener("change", (ev) => {
    toggleEntryPriorityVisibility();
    if (ev.target.value === "planned" && lastOnlinePickedItem?.release_date) {
      $("#fStartDate").value = lastOnlinePickedItem.release_date;
      appendReleaseDateNote($("#fNotes"), lastOnlinePickedItem);
      toast(`Çıkış tarihi otomatik dolduruldu: ${formatDateTR(lastOnlinePickedItem.release_date)} `, "info");
    }
    if (ev.target.value === "completed" && !$("#fEndDate").value) {
      $("#fEndDate").value = todayStr();
    }
    if (ev.target.value === "in_progress" && !$("#fStartDate").value) {
      $("#fStartDate").value = todayStr();
    }
  });

  $$("#entryPriorityPicker .prio-chip").forEach((chip) => {
    chip.addEventListener("click", () => setEntryModalPriority(chip.dataset.entryPrio));
  });

  $("#btnFetchReleaseDate")?.addEventListener("click", fetchReleaseDateForModal);
  $("#fReleaseDate")?.addEventListener("input", updateReleaseDatePretty);

  $("#btnFetchSynopsis")?.addEventListener("click", () => fetchSynopsisForModal("", false));
  $("#btnExpandSynopsis")?.addEventListener("click", () => {
    synopsisState.expanded = !synopsisState.expanded;
    renderSynopsisBox();
  });
  $("#btnToggleSynopsisLang")?.addEventListener("click", () => {
    synopsisState.showingOriginal = !synopsisState.showingOriginal;
    renderSynopsisBox();
  });
  $("#btnEditSynopsis")?.addEventListener("click", () => {
    if (synopsisState.editing) {
      synopsisState.text = $("#fSynopsis").value.trim();
      synopsisState.showingOriginal = false;
      synopsisState.editing = false;
    } else {
      synopsisState.editing = true;
    }
    renderSynopsisBox();
    if (synopsisState.editing) $("#fSynopsis").focus();
  });
  $("#btnDoneEditSynopsis")?.addEventListener("click", () => {
    synopsisState.text = $("#fSynopsis").value.trim();
    synopsisState.showingOriginal = false;
    synopsisState.editing = false;
    renderSynopsisBox();
  });
  $("#btnClearSynopsis")?.addEventListener("click", () => {
    synopsisState.text = "";
    synopsisState.originalText = "";
    synopsisState.source = "";
    synopsisState.showingOriginal = false;
    $("#fSynopsis").value = "";
    renderSynopsisBox();
  });

  $$("[data-today]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $(`#${btn.dataset.today}`).value = todayStr();
    });
  });

  $("#fRating").addEventListener("input", (ev) => updateRatingDisplay(ev.target.value));
  $("#fProgCurrent")?.addEventListener("input", onModalProgressHoursChanged);
  bindAdvancedReviewEvents((newRating) => {
    $("#fRating").value = newRating;
    updateRatingDisplay(newRating);
  });
  $("#fTitle").addEventListener("input", renderModalSearchStrip);
  $("#fPlatform")?.addEventListener("input", renderModalQuickChips);
  $("#fTags")?.addEventListener("input", renderModalQuickChips);
  $("#btnFetchGenres")?.addEventListener("click", fetchGenresForModal);
  $("#entryPlatformChips")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-entry-plat]");
    if (!btn) return;
    const val = btn.dataset.entryPlat;
    $("#fPlatform").value = $("#fPlatform").value.trim().toLowerCase() === val.toLowerCase() ? "" : val;
    renderModalQuickChips();
  });
  $("#entryGenreChips")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-entry-genre]");
    if (!btn) return;
    const g = btn.dataset.entryGenre;
    const list = parseTagsList($("#fTags").value);
    const idx = list.findIndex((x) => x.toLowerCase() === g.toLowerCase());
    if (idx >= 0) list.splice(idx, 1);
    else list.push(g);
    $("#fTags").value = list.join(", ");
    renderModalQuickChips();
  });
  $("#fCoverUrl").addEventListener("input", (ev) => updateCoverPreview(ev.target.value.trim()));
  $("#btnClearCover").addEventListener("click", () => {
    $("#fCoverUrl").value = "";
    updateCoverPreview("");
  });

  $("#fCoverFile").addEventListener("change", (ev) => {
    if (ev.target.files?.[0]) uploadCoverFile(ev.target.files[0]);
    ev.target.value = "";
  });

  // Allow pasting screenshot/image directly while Entry or GIF modal is open!

  $("#btnAltCovers")?.addEventListener("click", handleAlternativeCoversSearch);
  $("#btnCloseAltCovers")?.addEventListener("click", () => {
    if ($("#altCoversPanel")) $("#altCoversPanel").style.display = "none";
  });

  $("#btnOnlineSearch").addEventListener("click", handleOnlineSearch);
  $("#onlineSearchInput").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      handleOnlineSearch();
    }
  });

  $("#entryForm").addEventListener("submit", saveEntryFromModal);
  $("#btnDeleteEntry").addEventListener("click", deleteEditingEntry);
  $("#btnOpenEpisodesFromEntry").addEventListener("click", () => {
    const id = state.editingId;
    if (!id) return;
    closeEntryModal();
    actions.openEpisodesModal(id);
  });

  // Episodes Modal events
}

export { renderLibrary, pauseLibraryRecycler, refreshLibraryRecyclerLayout, openEntryModal, closeEntryModal, uploadCoverFile };
