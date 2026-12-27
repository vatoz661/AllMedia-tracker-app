/* ============================================================
   Bölüm Puanlama, SeriesGraph Isı Haritası & PNG Dışa Aktarma
   ============================================================ */

import {
  CATEGORIES, state, $, $$, esc, formatDateTR, formatNumber,
  resolveCoverSrc, renderPosterHtml, loadImageForCanvas, drawRoundedRect,
  parseTagsList, openExternalUrlRaw, toast, api, actions,
} from "./core.js";

/* -------------------- Episode Rating & SeriesGraph Heatmap -------------------- */

const EP_QUICK_SCORES = [0, 3, 5, 6, 7, 7.5, 8, 8.5, 9, 9.5, 10];

const EP_SUB_CRITERIA = {
  anime: [
    { key: "story",     icon: "<i>menu_book</i>",             label: "Hikaye & Akış" },
    { key: "animation", icon: "<i>auto_awesome</i>",          label: "Animasyon" },
    { key: "music",     icon: "<i>music_note</i>",            label: "Müzik & Atmosfer" },
    { key: "emotion",   icon: "<i>local_fire_department</i>", label: "Duygu / Aksiyon" },
  ],
  series: [
    { key: "story",   icon: "<i>menu_book</i>",      label: "Senaryo" },
    { key: "acting",  icon: "<i>theater_comedy</i>", label: "Oyunculuk" },
    { key: "visuals", icon: "<i>videocam</i>",       label: "Görsellik & Yönetim" },
    { key: "pacing",  icon: "<i>bolt</i>",           label: "Tempo & Gerilim" },
  ],
};

const OST_KIND_META = {
  op:     { icon: "<i>movie</i>",         label: "OP" },
  ed:     { icon: "<i>dark_mode</i>",     label: "ED" },
  ost:    { icon: "<i>music_note</i>",    label: "OST" },
  insert: { icon: "<i>auto_awesome</i>",  label: "Insert" },
  theme:  { icon: "<i>library_music</i>", label: "Tema" },
};

let epModalTab = "episodes"; // episodes | ost
let epDraftSubRatings = {};
let epSubDrawerOpen = false;
let epOstEditingId = null;

function getEpSubCriteria() {
  return state.epEntry?.category === "anime" ? EP_SUB_CRITERIA.anime : EP_SUB_CRITERIA.series;
}

function epScoreColor(val) {
  const n = Number(val) || 0;
  if (n >= 9) return "#38bdf8";
  if (n >= 8) return "#10b981";
  if (n >= 7) return "#eab308";
  if (n >= 5.5) return "#f97316";
  if (n > 0) return "#ef4444";
  return "#64748b";
}

function epTierInfo(rating, watched) {
  const r = Number(rating) || 0;
  if (r >= 9.0) return { cls: "ep-tier-awesome", bg: "#38bdf8", fg: "#05101c", label: "Başyapıt" };
  if (r >= 8.0) return { cls: "ep-tier-great",   bg: "#10b981", fg: "#041510", label: "Çok İyi" };
  if (r >= 7.0) return { cls: "ep-tier-good",    bg: "#eab308", fg: "#161102", label: "İyi" };
  if (r >= 5.5) return { cls: "ep-tier-regular", bg: "#f97316", fg: "#180902", label: "Orta" };
  if (r > 0)    return { cls: "ep-tier-bad",     bg: "#ef4444", fg: "#ffffff", label: "Zayıf" };
  if (watched)  return { cls: "ep-tier-watched", bg: "#24334d", fg: "#cbd5e1", label: "İzlendi" };
  return { cls: "ep-tier-unwatched", bg: "#121a2b", fg: "#64748b", label: "İzlenmedi" };
}

function epKey(ep) {
  return `${ep.season}:${ep.episode_number}`;
}

async function openEpisodesModal(entryId) {
  try {
    await actions.loadEpisodeSettings();
    const data = await api(`/api/entries/${entryId}/episodes`);
    state.epEntry = data.entry;
    state.epList = data.episodes || [];
    state.epStats = data.stats || null;
    state.epSelectedKey = null;
    epModalTab = "episodes";
    epSubDrawerOpen = false;
    epOstEditingId = null;

    // Sync fetch option defaults from saved settings
    $("#epOptTitles").checked = state.epSettings.fetch_titles !== false;
    $("#epOptDates").checked = state.epSettings.fetch_dates_runtime !== false;
    $("#epOptFiller").checked = state.epSettings.fetch_filler !== false;
    $("#epOptOverwrite").checked = false;
    $("#epOptSource").value = "auto";
    $("#epFetchOptsBar").style.display = "none";

    const cat = CATEGORIES[state.epEntry.category] || CATEGORIES.series;
    $("#epModalTitle").textContent = `${state.epEntry.title}`;
    $("#epModalSub").innerHTML = `${cat.icon} ${esc(cat.singular)} · Bölüm Isı Haritası &amp; Puanlama`;
    $("#epHeaderPoster").innerHTML = renderPosterHtml(state.epEntry, true);

    // Suggest sensible next season & count
    const seasons = [...new Set(state.epList.map((e) => e.season))];
    $("#epAddSeason").value = String(seasons.length ? Math.max(...seasons) : 1);
    const defaultCount = state.epList.length === 0 && state.epEntry.progress_total > 0
      ? Math.min(500, Math.round(state.epEntry.progress_total))
      : 12;
    $("#epAddCount").value = String(defaultCount);

    setEpModalTab("episodes");
    renderEpisodesModal();
    renderEpOstPane();
    $("#episodesModal").classList.add("open");
    $("#episodesModal").setAttribute("aria-hidden", "false");
  } catch (err) {
    toast("Bölümler yüklenemedi: " + err.message, "error");
  }
}

function closeEpisodesModal() {
  $("#episodesModal").classList.remove("open");
  $("#episodesModal").setAttribute("aria-hidden", "true");
  state.epSelectedKey = null;
}

function setEpModalTab(tab) {
  epModalTab = tab === "ost" ? "ost" : "episodes";
  $$("#epModalTabs [data-ep-mtab]").forEach((b) => b.classList.toggle("active", b.dataset.epMtab === epModalTab));
  const mainP = $("#epMainPane");
  const ostP = $("#epOstPane");
  if (mainP) mainP.style.display = epModalTab === "episodes" ? "flex" : "none";
  if (ostP) ostP.style.display = epModalTab === "ost" ? "flex" : "none";
  if (epModalTab === "ost") renderEpOstPane();
}

function getEntrySoundtracks() {
  const rev = state.epEntry?.review;
  return (rev && Array.isArray(rev.soundtracks)) ? rev.soundtracks : [];
}

function updateEpOstBadge() {
  const cnt = getEntrySoundtracks().length;
  const b = $("#epOstTabBadge");
  if (b) {
    b.textContent = cnt > 0 ? String(cnt) : "";
    b.style.display = cnt > 0 ? "inline-flex" : "none";
  }
}

function renderEpisodesModal() {
  const entry = state.epEntry;
  const eps = state.epList;
  const st = state.epStats || { total: 0, watched: 0, rated: 0, avg_rating: 0, best_episode: null, worst_episode: null };
  updateEpOstBadge();

  // View toggle buttons
  $$("[data-ep-view]").forEach((b) => b.classList.toggle("active", b.dataset.epView === state.epViewMode));

  // Favorite Episodes Shelf
  const favEps = eps.filter((e) => e.is_favorite);
  const favShelf = $("#epFavShelf");
  if (favShelf) {
    if (favEps.length) {
      favShelf.style.display = "flex";
      favShelf.innerHTML = `<span class="adv-fav-shelf-lbl"><i>trophy</i> En Sevdiğim Bölümler:</span>` +
        favEps.map((e) => `
          <button type="button" class="adv-fav-pill clickable" data-jump-fav-ep="${epKey(e)}" title="${esc(e.title || "")}">
            ★ S${e.season}B${e.episode_number}${e.title ? ` · ${esc(e.title.slice(0, 26))}` : ""}${e.rating > 0 ? ` (${formatNumber(e.rating)})` : ""}
          </button>`).join("");
    } else {
      favShelf.style.display = "none";
      favShelf.innerHTML = "";
    }
  }

  // Stats Strip
  const best = st.best_episode;
  const worst = st.worst_episode;
  const applyBtnHtml = st.rated > 0
    ? `<button type="button" class="btn-gold btn-sm" id="btnEpApplyAvg" title="Bölüm ortalamasını ana kaydın genel puanı yap"><i>star</i> Ortalamayı Genel Puana Uygula (${formatNumber(Math.round(st.avg_rating * 2) / 2)})</button>`
    : "";

  $("#epStatsStrip").innerHTML = `
    <div class="ep-stat-pills">
      <span class="ep-stat-pill"><i>tv</i> İzlendi: <strong>${st.watched} / ${st.total}</strong></span>
      <span class="ep-stat-pill"><i>star</i> Ort: <strong>${st.rated > 0 ? st.avg_rating.toFixed(2) : "—"}</strong> <small style="color:var(--text-dim)">(${st.rated} puan)</small></span>
      ${best ? `<span class="ep-stat-pill best"><i>trophy</i> En İyi: <strong>S${best.season}B${best.episode_number} (${formatNumber(best.rating)})</strong></span>` : ""}
      ${worst && st.rated > 1 ? `<span class="ep-stat-pill"><i>trending_down</i> En Düşük: <strong style="color:#fb7185">S${worst.season}B${worst.episode_number} (${formatNumber(worst.rating)})</strong></span>` : ""}
    </div>
    ${applyBtnHtml}
  `;

  $("#btnEpApplyAvg")?.addEventListener("click", async () => {
    const rounded = Math.round(st.avg_rating * 2) / 2;
    try {
      await api(`/api/entries/${entry.id}`, {
        method: "PATCH",
        body: JSON.stringify({ rating: rounded }),
      });
      toast(`Genel puan ★ ${formatNumber(rounded)} olarak güncellendi`, "success");
      await actions.loadEntries();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Main Canvas Area
  const area = $("#epCanvasArea");
  if (!eps.length) {
    const totalHint = entry.progress_total > 0 ? Math.min(500, Math.round(entry.progress_total)) : 0;
    area.innerHTML = `
      <div class="empty-state" style="padding:28px 16px">
        <div class="empty-icon"><i>bar_chart</i></div>
        <h3>Henüz bölüm eklenmedi</h3>
        <p>Bölüm isimlerini internetten tek tıkla çekebilir veya yukarıdan sezon &amp; bölüm sayısı girip anında ısı haritanı oluşturabilirsin.</p>
        <div class="empty-actions">
          <button type="button" class="btn-primary btn-sm" id="epEmptyFetch"><i>public</i> Bölüm İsimlerini Çek</button>
          ${totalHint > 0 ? `<button type="button" class="btn-secondary btn-sm" id="epEmptyQuickGen"><i>bolt</i> ${totalHint} Bölüm Oluştur (Sezon 1)</button>` : ""}
        </div>
      </div>`;
    $("#epEmptyFetch")?.addEventListener("click", fetchOnlineEpisodesForModal);
    $("#epEmptyQuickGen")?.addEventListener("click", () => bulkAddEpisodes(1, totalHint));
    $("#epEditorPanel").style.display = "none";
    return;
  }

  // Group episodes by season
  const bySeason = new Map();
  for (const ep of eps) {
    if (!bySeason.has(ep.season)) bySeason.set(ep.season, []);
    bySeason.get(ep.season).push(ep);
  }

  const seasonsSorted = Array.from(bySeason.keys()).sort((a, b) => a - b);

  area.innerHTML = seasonsSorted.map((sNum) => {
    const sEps = bySeason.get(sNum);
    const sRated = sEps.filter((e) => e.rating > 0);
    const sAvg = sRated.length ? (sRated.reduce((a, e) => a + e.rating, 0) / sRated.length).toFixed(2) : null;
    const sWatched = sEps.filter((e) => e.watched).length;

    let contentHtml = "";
    if (state.epViewMode === "heatmap") {
      contentHtml = `<div class="ep-heatmap-grid">${sEps.map((ep) => {
        const info = epTierInfo(ep.rating, ep.watched);
        const key = epKey(ep);
        const sel = state.epSelectedKey === key ? "selected" : "";
        const scoreTxt = ep.rating > 0 ? formatNumber(ep.rating) : (ep.watched ? "✓" : "—");
        const metaParts = [
          `S${ep.season} B${ep.episode_number}`,
          ep.title || "",
          ep.is_favorite ? "★ En Sevdiğim Bölüm" : "",
          ep.tags ?` ${ep.tags}` : "",
          ep.air_date ?` ${formatDateTR(ep.air_date)}` : "",
          ep.runtime > 0 ?` ${ep.runtime} dk` : "",
          ep.is_filler ?"Filler" : (ep.is_recap ?"Recap" : ""),
          ep.rating > 0 ? `★ ${formatNumber(ep.rating)}` : "",
        ].filter(Boolean);
        const tip = metaParts.join(" · ") + (ep.note && !ep.is_spoiler ?`\n“${ep.note}”` : (ep.is_spoiler ?"\n (Spoiler notu)" : ""));
        const flagHtml = ep.is_filler
          ? `<span class="ep-tile-flag filler">F</span>`
          : (ep.is_recap ? `<span class="ep-tile-flag recap">R</span>` : "");
        return `
          <button type="button" class="ep-tile ${info.cls} ${sel} ${ep.is_favorite ? "is-fav-ep" : ""}" data-select-ep="${key}" title="${esc(tip)}">
            ${flagHtml}
            ${ep.is_favorite ? `<span class="ep-tile-fav-star">★</span>` : ""}
            ${ep.note ? `<span class="ep-tile-note-dot"></span>` : ""}
            <span class="ep-tile-num">B${ep.episode_number}</span>
            <span class="ep-tile-score">${scoreTxt}</span>
          </button>`;
      }).join("")}</div>`;
    } else {
      contentHtml = `<div class="ep-list-table">${sEps.map((ep) => {
        const info = epTierInfo(ep.rating, ep.watched);
        const key = epKey(ep);
        const sel = state.epSelectedKey === key ? "selected" : "";
        const epTagList = parseTagsList(ep.tags || "");
        const subVals = Object.values(ep.sub_ratings || {}).filter((v) => Number(v) > 0);
        const metaTags = [
          ep.is_favorite ? `<span class="ep-tag-fav">★ En Sevdiğim</span>` : "",
          ...epTagList.map((t) => `<span class="ep-tag-custom">#${esc(t)}</span>`),
          subVals.length ? `<span class="ep-tag-sub"><i>palette</i> ${subVals.length} alt puan</span>` : "",
          ep.air_date ? `<span><i>calendar_month</i> ${formatDateTR(ep.air_date)}</span>` : "",
          ep.runtime > 0 ? `<span><i>timer</i> ${ep.runtime} dk</span>` : "",
          ep.is_filler ? `<span class="ep-tag-filler"><i>warning</i> Filler</span>` : "",
          ep.is_recap ? `<span class="ep-tag-recap"><i>repeat</i> Recap</span>` : "",
        ].filter(Boolean).join("");
        const noteHtml = ep.note
          ? (ep.is_spoiler
            ? `<div class="ep-list-note is-spoiler" data-reveal-spoiler="1" title="Spoiler notunu görmek için tıkla"><i>visibility_off</i> <span class="spoiler-blur">${esc(ep.note)}</span></div>`
            : `<div class="ep-list-note">“${esc(ep.note)}”</div>`)
          : "";
        return `
          <div class="ep-list-row ${sel} ${ep.is_favorite ? "is-fav-ep" : ""}" data-select-ep="${key}">
            <span class="ep-list-score-pill ${info.cls}">${ep.rating > 0 ? formatNumber(ep.rating) : (ep.watched ? "✓" : "—")}</span>
            <div class="ep-list-info">
              <div class="ep-list-title">${ep.is_favorite ? "<span style='color:#facc15'>★</span> " : ""}<strong>B${ep.episode_number}</strong>${ep.title ? ` · ${esc(ep.title)}` : ""}</div>
              ${metaTags ? `<div class="ep-list-meta-tags">${metaTags}</div>` : ""}
              ${noteHtml}
            </div>
            <span style="font-size:11.5px;color:${ep.watched ? "var(--success)" : "var(--text-dim)"}">${ep.watched ? "<i>check_circle</i> İzlendi" : "İzlenmedi"}</span>
          </div>`;
      }).join("")}</div>`;
    }

    return `
      <div class="ep-season-block">
        <div class="ep-season-head">
          <div class="ep-season-title">
            <span>Sezon ${sNum}</span>
            <span style="font-size:11.5px;font-weight:500;color:var(--text-muted)">${sWatched}/${sEps.length} izlendi</span>
            ${sAvg ? `<span class="ep-season-avg">★ ${sAvg}</span>` : ""}
          </div>
          <button type="button" class="btn-ghost btn-xs" data-del-season="${sNum}" title="Sezon ${sNum} bölümlerini sil">Sezonu Sil</button>
        </div>
        ${contentHtml}
      </div>`;
  }).join("");

  renderEpisodeEditorPanel();
}

function renderEpSubRatingsEditor() {
  const drawer = $("#epSubRatingsDrawer");
  const grid = $("#epSubRatingsGrid");
  if (!drawer || !grid) return;
  drawer.style.display = epSubDrawerOpen ? "flex" : "none";

  const criteria = getEpSubCriteria();
  const vals = criteria.map((c) => Number(epDraftSubRatings[c.key]) || 0).filter((v) => v > 0);
  const avg = vals.length ? Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10 : 0;

  const avgEl = $("#epSubAvgText");
  if (avgEl) {
    avgEl.innerHTML = vals.length
      ? `Bölüm Alt Puan Ort.: <strong style="color:${epScoreColor(avg)}">★ ${formatNumber(avg)}</strong> (${vals.length}/${criteria.length})`
      : `Bölüm Alt Puanları (isteğe bağlı)`;
  }
  const applyBtn = $("#btnEpApplySubAvg");
  if (applyBtn) applyBtn.disabled = vals.length === 0;

  grid.innerHTML = criteria.map((c) => {
    const val = Number(epDraftSubRatings[c.key]) || 0;
    const col = epScoreColor(val);
    return `
      <div class="ep-sub-item">
        <div class="ep-sub-item-head">
          <span>${c.icon} ${esc(c.label)}</span>
          <strong style="color:${col}" data-ep-sr-val="${c.key}">${val > 0 ? formatNumber(val) : "—"}</strong>
        </div>
        <input type="range" class="range-input" min="0" max="10" step="0.5" value="${val}" data-ep-sr-key="${c.key}" />
      </div>`;
  }).join("");
}

function syncEpQuickTagChipHighlights() {
  const picked = new Set(parseTagsList($("#epEdTags")?.value || "").map((x) => x.toLowerCase()));
  $$("#epQuickTagChips [data-ep-qtag]").forEach((btn) => {
    const active = picked.has(btn.dataset.epQtag.toLowerCase());
    btn.classList.toggle("is-picked", active);
  });
}

function renderEpisodeEditorPanel() {
  const panel = $("#epEditorPanel");
  if (!state.epSelectedKey) {
    panel.style.display = "none";
    return;
  }
  const idx = state.epList.findIndex((e) => epKey(e) === state.epSelectedKey);
  if (idx < 0) {
    panel.style.display = "none";
    return;
  }
  const ep = state.epList[idx];
  panel.style.display = "flex";
  $("#epEdCode").textContent = `S${ep.season} B${ep.episode_number}`;
  $("#epEdTitle").value = ep.title || "";
  $("#epEdNote").value = ep.note || "";
  $("#epEdAirDate").value = ep.air_date || "";
  $("#epEdRuntime").value = ep.runtime > 0 ? String(ep.runtime) : "";
  $("#epEdFiller").checked = Boolean(ep.is_filler);
  $("#epEdRecap").checked = Boolean(ep.is_recap);
  $("#epEdFavorite").checked = Boolean(ep.is_favorite);
  $("#epEdSpoiler").checked = Boolean(ep.is_spoiler);
  $("#epEdTags").value = ep.tags || "";
  syncEpQuickTagChipHighlights();
  $("#epEdWatched").checked = Boolean(ep.watched);
  $("#epEdScoreSlider").value = String(ep.rating || 0);
  $("#epEdScoreVal").textContent = ep.rating > 0 ? `★ ${formatNumber(ep.rating)}` : "Puansız";
  $("#btnEpPrev").disabled = idx <= 0;
  $("#btnEpNext").disabled = idx >= state.epList.length - 1;

  epDraftSubRatings = { ...(ep.sub_ratings || {}) };
  const hasSubs = Object.values(epDraftSubRatings).some((v) => Number(v) > 0);
  epSubDrawerOpen = hasSubs;
  renderEpSubRatingsEditor();

  // Quick Score buttons
  $("#epQuickScores").innerHTML = EP_QUICK_SCORES.map((val) => {
    const info = epTierInfo(val, true);
    const active = Number(ep.rating) === val ? "active" : "";
    const style = val > 0 ? `background:${info.bg};color:${info.fg};border-color:transparent` : "";
    return `<button type="button" class="ep-qscore-btn ${active}" style="${style}" data-qscore="${val}">${val === 0 ? "Puansız" : formatNumber(val)}</button>`;
  }).join("");
}

async function saveSelectedEpisode(overrideRating = null, silentToast = false) {
  if (!state.epEntry || !state.epSelectedKey) return;
  const ep = state.epList.find((e) => epKey(e) === state.epSelectedKey);
  if (!ep) return;

  const rating = overrideRating !== null ? Number(overrideRating) : (parseFloat($("#epEdScoreSlider").value) || 0);
  const watched = overrideRating !== null && rating > 0 ? true : $("#epEdWatched").checked;
  const title = $("#epEdTitle").value.trim();
  const note = $("#epEdNote").value.trim();
  const air_date = $("#epEdAirDate").value;
  const runtime = parseInt($("#epEdRuntime").value, 10) || 0;
  const is_filler = $("#epEdFiller").checked;
  const is_recap = $("#epEdRecap").checked;
  const is_favorite = $("#epEdFavorite").checked;
  const is_spoiler = $("#epEdSpoiler").checked;
  const tags = $("#epEdTags").value.trim();
  const sub_ratings = {};
  for (const [k, v] of Object.entries(epDraftSubRatings || {})) {
    if (Number(v) > 0) sub_ratings[k] = Number(v);
  }
  const sync_progress = $("#epAutoSyncProg").checked;

  try {
    const res = await api(`/api/entries/${state.epEntry.id}/episodes/upsert`, {
      method: "PUT",
      body: JSON.stringify({
        season: ep.season,
        episode_number: ep.episode_number,
        title,
        rating,
        watched,
        note,
        air_date,
        runtime,
        is_filler,
        is_recap,
        is_favorite,
        is_spoiler,
        tags,
        sub_ratings,
        sync_progress,
      }),
    });
    state.epEntry = res.entry;
    state.epList = res.episodes || [];
    state.epStats = res.stats || null;
    renderEpisodesModal();
    await actions.loadEntries();
    if (!silentToast) toast(`S${ep.season} B${ep.episode_number} kaydedildi ✓`, "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function bulkAddEpisodes(season, count) {
  if (!state.epEntry) return;
  try {
    const res = await api(`/api/entries/${state.epEntry.id}/episodes/bulk`, {
      method: "POST",
      body: JSON.stringify({ season, count }),
    });
    state.epEntry = res.entry;
    state.epList = res.episodes || [];
    state.epStats = res.stats || null;
    renderEpisodesModal();
    await actions.loadEntries();
    toast(`Sezon ${season} için ${res.added} yeni bölüm eklendi ✓`, "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function fetchOnlineEpisodesForModal() {
  if (!state.epEntry) return;
  const btn = $("#btnEpFetchOnline");
  btn.disabled = true;
  btn.textContent = "Çekiliyor...";
  try {
    const res = await api(`/api/entries/${state.epEntry.id}/episodes/fetch-online`, {
      method: "POST",
      body: JSON.stringify({
        fetch_titles: $("#epOptTitles").checked,
        fetch_dates_runtime: $("#epOptDates").checked,
        fetch_filler: $("#epOptFiller").checked,
        overwrite_titles: $("#epOptOverwrite").checked,
        source: $("#epOptSource").value,
      }),
    });
    state.epEntry = res.entry;
    state.epList = res.episodes || [];
    state.epStats = res.stats || null;
    renderEpisodesModal();
    await actions.loadEntries();
    const srcTag = res.source ? ` [${res.source}]` : "";
    toast(`${res.fetched} bölüm çekildi${srcTag} (${res.added} yeni, ${res.updated_titles} güncel)`, "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Detayları Çek";
  }
}

async function exportEpisodesHeatmapPng() {
  if (!state.epEntry || !state.epList.length) {
    toast("Isı haritası indirmek için önce bölüm ekle.", "error");
    return;
  }
  const btn = $("#btnEpExportPng");
  btn.disabled = true;
  btn.textContent = "Hazırlanıyor...";

  try {
    const entry = state.epEntry;
    const eps = state.epList;
    const st = state.epStats || { total: eps.length, watched: 0, rated: 0, avg_rating: 0, best_episode: null };

    const bySeason = new Map();
    for (const ep of eps) {
      if (!bySeason.has(ep.season)) bySeason.set(ep.season, []);
      bySeason.get(ep.season).push(ep);
    }
    const seasons = Array.from(bySeason.keys()).sort((a, b) => a - b);

    const MAX_COLS = 15;
    const TILE_W = 58;
    const TILE_H = 48;
    const TILE_GAP = 7;
    const LABEL_W = 92;
    const AVG_W = 84;
    const PAD = 36;
    const HEADER_H = 128;
    const LEGEND_H = 54;
    const SEASON_GAP = 14;

    const maxRowCols = Math.min(MAX_COLS, Math.max(8, ...seasons.map((s) => bySeason.get(s).length)));
    const W = Math.max(820, PAD * 2 + LABEL_W + maxRowCols * TILE_W + (maxRowCols - 1) * TILE_GAP + AVG_W + 20);

    const seasonLayouts = seasons.map((sNum) => {
      const list = bySeason.get(sNum);
      const lines = Math.max(1, Math.ceil(list.length / MAX_COLS));
      const h = lines * TILE_H + (lines - 1) * TILE_GAP;
      const sRated = list.filter((e) => e.rating > 0);
      const avg = sRated.length ? (sRated.reduce((a, e) => a + e.rating, 0) / sRated.length).toFixed(2) : "—";
      return { sNum, list, lines, h, avg };
    });

    const bodyH = seasonLayouts.reduce((a, s) => a + s.h, 0) + Math.max(0, seasonLayouts.length - 1) * SEASON_GAP;
    const H = PAD + HEADER_H + bodyH + LEGEND_H + PAD;

    const posterImg = entry.cover_url ? await loadImageForCanvas(resolveCoverSrc(entry.cover_url)) : null;

    const scale = 2;
    const canvas = document.createElement("canvas");
    canvas.width = W * scale;
    canvas.height = H * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);

    // Background
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, "#080c16");
    bg.addColorStop(1, "#10192b");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Header poster
    const px = PAD, py = PAD, pw = 66, ph = 94;
    ctx.save();
    drawRoundedRect(ctx, px, py, pw, ph, 8);
    ctx.clip();
    if (posterImg) {
      const ir = posterImg.width / posterImg.height;
      const cr = pw / ph;
      let sx = 0, sy = 0, sw = posterImg.width, sh = posterImg.height;
      if (ir > cr) { sw = posterImg.height * cr; sx = (posterImg.width - sw) / 2; }
      else { sh = posterImg.width / cr; sy = (posterImg.height - sh) / 2; }
      ctx.drawImage(posterImg, sx, sy, sw, sh, px, py, pw, ph);
    } else {
      const cat = CATEGORIES[entry.category] || CATEGORIES.series;
      const pg = ctx.createLinearGradient(px, py, px + pw, py + ph);
      pg.addColorStop(0, cat.grad[0]);
      pg.addColorStop(1, cat.grad[1]);
      ctx.fillStyle = pg;
      ctx.fillRect(px, py, pw, ph);
    }
    ctx.restore();

    // Header text
    const tx = px + pw + 18;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillStyle = "#f8fafc";
    ctx.font = "800 28px 'Segoe UI', sans-serif";
    const showTitle = entry.title.length > 38 ? entry.title.slice(0, 36) + "…" : entry.title;
    ctx.fillText(showTitle, tx, py + 4);

    const cat = CATEGORIES[entry.category] || CATEGORIES.series;
    ctx.fillStyle = "#94a3b8";
    ctx.font = "600 14px 'Segoe UI', sans-serif";
    const bestTxt = st.best_episode ?` · En İyi: S${st.best_episode.season}B${st.best_episode.episode_number} (${formatNumber(st.best_episode.rating)})` : "";
    ctx.fillText(`${cat.singular} Bölüm Isı Haritası  ·  ${st.watched}/${st.total} İzlendi${bestTxt}`, tx, py + 42);

    // Big Average Pill on right
    if (st.rated > 0) {
      const bw = 112, bh = 54, bx = W - PAD - bw, by = py + 14;
      drawRoundedRect(ctx, bx, by, bw, bh, 12);
      const avgInfo = epTierInfo(st.avg_rating, true);
      ctx.fillStyle = avgInfo.bg;
      ctx.fill();
      ctx.fillStyle = avgInfo.fg;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = "900 24px 'Segoe UI', sans-serif";
      ctx.fillText(`★ ${st.avg_rating.toFixed(1)}`, bx + bw / 2, by + 22);
      ctx.font = "700 10px 'Segoe UI', sans-serif";
      ctx.fillText(`${st.rated} BÖLÜM ORT.`, bx + bw / 2, by + 42);
    }

    // Divider
    ctx.fillStyle = "rgba(148,163,184,0.18)";
    ctx.fillRect(PAD, PAD + 110, W - PAD * 2, 1);

    // Season rows
    let curY = PAD + HEADER_H;
    for (const sl of seasonLayouts) {
      // Season label
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "#e2e8f0";
      ctx.font = "800 16px 'Segoe UI', sans-serif";
      ctx.fillText(`Sezon ${sl.sNum}`, PAD, curY + TILE_H / 2);

      // Tiles
      sl.list.forEach((ep, idx) => {
        const col = idx % MAX_COLS;
        const line = Math.floor(idx / MAX_COLS);
        const x = PAD + LABEL_W + col * (TILE_W + TILE_GAP);
        const y = curY + line * (TILE_H + TILE_GAP);
        const info = epTierInfo(ep.rating, ep.watched);

        drawRoundedRect(ctx, x, y, TILE_W, TILE_H, 8);
        ctx.fillStyle = info.bg;
        ctx.fill();
        ctx.strokeStyle = "rgba(255,255,255,0.12)";
        ctx.lineWidth = 1;
        ctx.stroke();

        ctx.fillStyle = info.fg;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.font = "700 9.5px 'Segoe UI', sans-serif";
        ctx.globalAlpha = 0.78;
        ctx.fillText(`B${ep.episode_number}`, x + TILE_W / 2, y + 14);
        ctx.globalAlpha = 1;
        ctx.font = "900 16px 'Segoe UI', sans-serif";
        ctx.fillText(ep.rating > 0 ? formatNumber(ep.rating) : (ep.watched ? "✓" : "—"), x + TILE_W / 2, y + 32);
      });

      // Season average on right
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "#7dd3fc";
      ctx.font = "800 14px 'Segoe UI', sans-serif";
      ctx.fillText(sl.avg === "—" ? "—" : `★ ${sl.avg}`, W - PAD, curY + TILE_H / 2);

      curY += sl.h + SEASON_GAP;
    }

    // Legend footer
    const legY = H - PAD - 16;
    const legendItems = [
      { c: "#38bdf8", t: "9.0+ Başyapıt" },
      { c: "#10b981", t: "8.0–8.9 Çok İyi" },
      { c: "#eab308", t: "7.0–7.9 İyi" },
      { c: "#f97316", t: "5.5–6.9 Orta" },
      { c: "#ef4444", t: "<5.5 Zayıf" },
    ];
    let lx = PAD;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.font = "600 12px 'Segoe UI', sans-serif";
    for (const li of legendItems) {
      drawRoundedRect(ctx, lx, legY - 6, 12, 12, 3);
      ctx.fillStyle = li.c;
      ctx.fill();
      ctx.fillStyle = "#94a3b8";
      ctx.fillText(li.t, lx + 17, legY);
      lx += ctx.measureText(li.t).width + 34;
    }
    ctx.textAlign = "right";
    ctx.fillStyle = "#64748b";
    ctx.fillText("Medya Günlüğü · SeriesGraph Isı Haritası", W - PAD, legY);

    const a = document.createElement("a");
    const safe = entry.title.toLowerCase().replace(/[^a-z0-9çğıöşü]+/gi, "-").replace(/^-|-$/g, "");
    a.download = `${safe || "bolumler"}-isi-haritasi.png`;
    a.href = canvas.toDataURL("image/png");
    a.click();
    toast("Bölüm Isı Haritası PNG olarak indirildi", "success");
  } catch (err) {
    toast("PNG oluşturulamadı: " + err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Isı Haritası (PNG)";
  }
}


export function bindEpisodeEvents() {
  $("#btnCloseEpisodesModal").addEventListener("click", closeEpisodesModal);
  $("#episodesModal").addEventListener("click", (ev) => {
    if (ev.target === $("#episodesModal")) closeEpisodesModal();
  });
  $("#btnEpExportPng").addEventListener("click", exportEpisodesHeatmapPng);
  $("#btnEpFetchOnline").addEventListener("click", fetchOnlineEpisodesForModal);
  $("#btnEpToggleFetchOpts").addEventListener("click", () => {
    const bar = $("#epFetchOptsBar");
    bar.style.display = bar.style.display === "none" ? "flex" : "none";
  });
  $("#btnEpBulkAdd").addEventListener("click", () => {
    const s = Math.max(1, parseInt($("#epAddSeason").value, 10) || 1);
    const c = Math.max(1, Math.min(500, parseInt($("#epAddCount").value, 10) || 12));
    bulkAddEpisodes(s, c);
  });
  $$("[data-ep-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.epViewMode = btn.dataset.epView;
      renderEpisodesModal();
    });
  });
  $("#epCanvasArea").addEventListener("click", async (ev) => {
    const delSeason = ev.target.closest("[data-del-season]");
    if (delSeason && state.epEntry) {
      const sNum = delSeason.dataset.delSeason;
      if (!confirm(`Sezon ${sNum} içindeki tüm bölüm puanları silinsin mi?`)) return;
      try {
        const res = await api(`/api/entries/${state.epEntry.id}/episodes?season=${sNum}`, { method: "DELETE" });
        state.epEntry = res.entry;
        state.epList = res.episodes || [];
        state.epStats = res.stats || null;
        state.epSelectedKey = null;
        renderEpisodesModal();
        await actions.loadEntries();
        toast(`Sezon ${sNum} silindi.`, "info");
      } catch (err) {
        toast(err.message, "error");
      }
      return;
    }
    const tile = ev.target.closest("[data-select-ep]");
    if (tile) {
      state.epSelectedKey = tile.dataset.selectEp;
      renderEpisodesModal();
    }
  });
  $("#epQuickScores").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-qscore]");
    if (!btn) return;
    const val = Number(btn.dataset.qscore);
    $("#epEdScoreSlider").value = String(val);
    $("#epEdScoreVal").textContent = val > 0 ? `★ ${formatNumber(val)}` : "Puansız";
    if (val > 0) $("#epEdWatched").checked = true;
    saveSelectedEpisode(val, true);
  });
  $("#epEdScoreSlider").addEventListener("input", (ev) => {
    const v = parseFloat(ev.target.value) || 0;
    $("#epEdScoreVal").textContent = v > 0 ? `★ ${formatNumber(v)}` : "Puansız";
    if (v > 0) $("#epEdWatched").checked = true;
  });
  $("#btnEpSaveOne").addEventListener("click", () => saveSelectedEpisode(null, false));
  $("#epEdNote").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      saveSelectedEpisode(null, false);
    }
  });
  $("#btnEpPrev").addEventListener("click", () => {
    const idx = state.epList.findIndex((e) => epKey(e) === state.epSelectedKey);
    if (idx > 0) {
      state.epSelectedKey = epKey(state.epList[idx - 1]);
      renderEpisodesModal();
    }
  });
  $("#btnEpNext").addEventListener("click", () => {
    const idx = state.epList.findIndex((e) => epKey(e) === state.epSelectedKey);
    if (idx >= 0 && idx < state.epList.length - 1) {
      state.epSelectedKey = epKey(state.epList[idx + 1]);
      renderEpisodesModal();
    }
  });
  $("#btnEpMarkUpTo").addEventListener("click", async () => {
    if (!state.epEntry || !state.epSelectedKey) return;
    const ep = state.epList.find((e) => epKey(e) === state.epSelectedKey);
    if (!ep) return;
    try {
      const res = await api(`/api/entries/${state.epEntry.id}/episodes/mark-up-to`, {
        method: "POST",
        body: JSON.stringify({
          season: ep.season,
          episode_number: ep.episode_number,
          sync_progress: $("#epAutoSyncProg").checked,
        }),
      });
      state.epEntry = res.entry;
      state.epList = res.episodes || [];
      state.epStats = res.stats || null;
      renderEpisodesModal();
      await actions.loadEntries();
      toast(`S${ep.season} B${ep.episode_number}'e kadar tüm bölümler izlendi işaretlendi`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });
  $("#btnEpDeleteOne").addEventListener("click", async () => {
    if (!state.epEntry || !state.epSelectedKey) return;
    const ep = state.epList.find((e) => epKey(e) === state.epSelectedKey);
    if (!ep || !confirm(`S${ep.season} B${ep.episode_number} silinsin mi?`)) return;
    try {
      const res = await api(`/api/entries/${state.epEntry.id}/episodes?season=${ep.season}&episode=${ep.episode_number}`, { method: "DELETE" });
      state.epEntry = res.entry;
      state.epList = res.episodes || [];
      state.epStats = res.stats || null;
      state.epSelectedKey = null;
      renderEpisodesModal();
      await actions.loadEntries();
      toast("Bölüm silindi.", "info");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Episodes Modal Tabs (Heatmap vs OP/ED/OST)
  $("#epModalTabs")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-ep-mtab]");
    if (btn) setEpModalTab(btn.dataset.epMtab);
  });

  // Jump straight to a starred favorite episode from the top shelf
  $("#epFavShelf")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-jump-fav-ep]");
    if (!btn) return;
    state.epSelectedKey = btn.dataset.jumpFavEp;
    renderEpisodesModal();
    $("#epEditorPanel")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });

  // Reveal spoiler note on click inside list view
  $("#epCanvasArea")?.addEventListener("click", (ev) => {
    const sp = ev.target.closest("[data-reveal-spoiler]");
    if (sp) {
      ev.stopPropagation();
      sp.classList.toggle("revealed");
    }
  });

  // Collapsible Per-Episode Sub-Ratings Drawer
  $("#btnEpToggleSubRatings")?.addEventListener("click", () => {
    epSubDrawerOpen = !epSubDrawerOpen;
    renderEpSubRatingsEditor();
  });

  $("#epSubRatingsGrid")?.addEventListener("input", (ev) => {
    const inp = ev.target.closest("[data-ep-sr-key]");
    if (!inp) return;
    const key = inp.dataset.epSrKey;
    const val = parseFloat(inp.value) || 0;
    if (val > 0) epDraftSubRatings[key] = val;
    else delete epDraftSubRatings[key];

    const vEl = $(`[data-ep-sr-val="${key}"]`);
    if (vEl) {
      vEl.textContent = val > 0 ? formatNumber(val) : "—";
      vEl.style.color = epScoreColor(val);
    }
    const criteria = getEpSubCriteria();
    const vals = criteria.map((c) => Number(epDraftSubRatings[c.key]) || 0).filter((v) => v > 0);
    const avg = vals.length ? Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10 : 0;
    const avgEl = $("#epSubAvgText");
    if (avgEl) {
      avgEl.innerHTML = vals.length
        ? `Bölüm Alt Puan Ort.: <strong style="color:${epScoreColor(avg)}">★ ${formatNumber(avg)}</strong> (${vals.length}/${criteria.length})`
        : `Bölüm Alt Puanları (isteğe bağlı)`;
    }
    if ($("#btnEpApplySubAvg")) $("#btnEpApplySubAvg").disabled = vals.length === 0;
  });

  $("#btnEpApplySubAvg")?.addEventListener("click", () => {
    const criteria = getEpSubCriteria();
    const vals = criteria.map((c) => Number(epDraftSubRatings[c.key]) || 0).filter((v) => v > 0);
    if (!vals.length) return;
    const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
    const snapped = Math.round(avg * 2) / 2;
    $("#epEdScoreSlider").value = String(snapped);
    $("#epEdScoreVal").textContent = `★ ${formatNumber(snapped)}`;
    $("#epEdWatched").checked = true;
    saveSelectedEpisode(snapped, false);
  });

  // Quick Episode Tag Chips
  $("#epEdTags")?.addEventListener("input", syncEpQuickTagChipHighlights);
  $("#epQuickTagChips")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-ep-qtag]");
    if (!btn) return;
    const tag = btn.dataset.epQtag;
    const list = parseTagsList($("#epEdTags").value);
    const idx = list.findIndex((x) => x.toLowerCase() === tag.toLowerCase());
    if (idx >= 0) list.splice(idx, 1);
    else list.push(tag);
    $("#epEdTags").value = list.join(", ");
    syncEpQuickTagChipHighlights();
  });

  // Anime & Series OP / ED / OST Tab events
  $("#btnEpOstYtFetch")?.addEventListener("click", resolveYoutubeForEpOst);
  $("#btnEpAddOst")?.addEventListener("click", saveEpOstFromForm);
  $("#epOstList")?.addEventListener("click", async (ev) => {
    const openBtn = ev.target.closest("[data-ep-ost-open]");
    if (openBtn) { openExternalUrlRaw(openBtn.dataset.epOstOpen); return; }

    const favBtn = ev.target.closest("[data-ep-ost-fav]");
    if (favBtn) {
      const next = getEntrySoundtracks().map((x) =>
        x.id === favBtn.dataset.epOstFav ? { ...x, favorite: !x.favorite } : { ...x }
      );
      await persistEntrySoundtracks(next);
      return;
    }

    const editBtn = ev.target.closest("[data-ep-ost-edit]");
    if (editBtn) {
      const tr = getEntrySoundtracks().find((x) => x.id === editBtn.dataset.epOstEdit);
      if (!tr) return;
      epOstEditingId = tr.id;
      $("#epOstKind").value = tr.kind || "ost";
      $("#epOstTitle").value = tr.title || "";
      $("#epOstUrl").value = tr.url || "";
      $("#epOstNote").value = tr.note || "";
      $("#epOstFav").checked = Boolean(tr.favorite);
      $("#btnEpAddOst").textContent = "Güncelle";
      $("#epOstTitle").focus();
      return;
    }

    const delBtn = ev.target.closest("[data-ep-ost-del]");
    if (delBtn) {
      const id = delBtn.dataset.epOstDel;
      const next = getEntrySoundtracks().filter((x) => x.id !== id);
      if (epOstEditingId === id) resetEpOstForm();
      await persistEntrySoundtracks(next, "Müzik silindi.");
    }
  });
}

/* -------------------- Anime & Series OP / ED / OST Soundtracks -------------------- */

function renderEpOstPane() {
  updateEpOstBadge();
  const listEl = $("#epOstList");
  if (!listEl) return;
  const tracks = getEntrySoundtracks();
  if (!tracks.length) {
    listEl.innerHTML = `<div class="drama-sub-empty">Henüz OP / ED / OST eklemedin. Sevdiğin açılış, kapanış veya sahne müziklerini YouTube linkiyle kolayca arşivleyebilirsin!</div>`;
    return;
  }
  listEl.innerHTML = tracks.map((tr) => {
    const km = OST_KIND_META[tr.kind] || OST_KIND_META.ost;
    return `
      <div class="adv-item-card ${tr.favorite ? "is-fav" : ""}">
        <div class="adv-item-head">
          <div class="adv-item-title-wrap">
            <button type="button" class="adv-star-btn ${tr.favorite ? "lit" : ""}" data-ep-ost-fav="${esc(tr.id)}" title="Favori">★</button>
            <span class="ep-ost-kind-badge">${km.icon} ${esc(km.label)}</span>
            <strong>${esc(tr.title)}</strong>
          </div>
          <div class="adv-item-actions">
            ${tr.url ? `<button type="button" class="btn-secondary btn-xs" data-ep-ost-open="${esc(tr.url)}" title="${esc(tr.url)}"><i>play_arrow</i> Dinle ↗</button>` : ""}
            <button type="button" class="btn-ghost btn-xs" data-ep-ost-edit="${esc(tr.id)}" title="Düzenle"><i>edit</i></button>
            <button type="button" class="btn-ghost btn-xs" data-ep-ost-del="${esc(tr.id)}" title="Sil">✕</button>
          </div>
        </div>
        ${tr.note ? `<div class="adv-item-comment">${esc(tr.note)}</div>` : ""}
      </div>`;
  }).join("");
}

async function persistEntrySoundtracks(nextTracks, toastMsg = "") {
  if (!state.epEntry) return;
  const prevRev = (state.epEntry.review && typeof state.epEntry.review === "object") ? { ...state.epEntry.review } : {};
  prevRev.soundtracks = nextTracks;
  try {
    const res = await api(`/api/entries/${state.epEntry.id}`, {
      method: "PATCH",
      body: JSON.stringify({ review: prevRev }),
    });
    state.epEntry = res.entry;
    renderEpOstPane();
    await actions.loadEntries();
    if (toastMsg) toast(toastMsg, "success");
  } catch (err) {
    toast("Müzik kaydedilemedi: " + err.message, "error");
  }
}

function resetEpOstForm() {
  epOstEditingId = null;
  if ($("#epOstKind")) $("#epOstKind").value = "op";
  if ($("#epOstTitle")) $("#epOstTitle").value = "";
  if ($("#epOstUrl")) $("#epOstUrl").value = "";
  if ($("#epOstNote")) $("#epOstNote").value = "";
  if ($("#epOstFav")) $("#epOstFav").checked = true;
  if ($("#btnEpAddOst")) $("#btnEpAddOst").textContent = "+ Müzik Ekle";
}

async function saveEpOstFromForm() {
  const title = ($("#epOstTitle")?.value || "").trim();
  const url = ($("#epOstUrl")?.value || "").trim();
  if (!title) {
    toast("Lütfen müzik adını yaz.", "error");
    $("#epOstTitle")?.focus();
    return;
  }
  if (url && !/^https?:\/\//i.test(url)) {
    toast("Müzik linki http:// veya https:// ile başlamalı.", "error");
    return;
  }
  const item = {
    id: epOstEditingId || (`ost_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`),
    kind: $("#epOstKind")?.value || "ost",
    title,
    url,
    note: ($("#epOstNote")?.value || "").trim(),
    favorite: Boolean($("#epOstFav")?.checked),
  };
  const next = getEntrySoundtracks().map((x) => ({ ...x }));
  if (epOstEditingId) {
    const idx = next.findIndex((x) => x.id === epOstEditingId);
    if (idx >= 0) next[idx] = item;
  } else {
    next.push(item);
  }
  resetEpOstForm();
  await persistEntrySoundtracks(next, "Müzik kaydedildi");
}

async function resolveYoutubeForEpOst() {
  const url = ($("#epOstUrl")?.value || "").trim();
  if (!url) {
    toast("Önce bir YouTube linki yapıştır.", "error");
    return;
  }
  const btn = $("#btnEpOstYtFetch");
  btn.disabled = true;
  btn.textContent = "";
  try {
    const res = await api("/api/youtube/resolve", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
    if (res.title) $("#epOstTitle").value = res.title;
    if (res.source_url) $("#epOstUrl").value = res.source_url;
    toast("YouTube müzik başlığı çekildi", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Ad Çek";
  }
}

export { openEpisodesModal, closeEpisodesModal };
