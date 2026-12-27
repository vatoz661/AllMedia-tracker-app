/* ============================================================
   YouTube 16:9 Arşivi & Tıklanabilir Zaman Damgaları
   ============================================================ */

import {
  state, $, esc, todayStr, formatDateTR, entryYear, formatNumber,
  posterGradient, resolveCoverSrc, toast, api,
  openExternalUrlRaw, renderTimestampNotesHtml, parseTagsList, appendQuickTag, actions,
} from "./core.js";
import { GridRecyclerView, debounce } from "./recycler.js";
import { EmptyState } from "./ui.js";

let ytRecycler = null;

function pauseYoutubeRecycler() {
  ytRecycler?.pause();
}

function renderYtCardHtml(v) {
  const tags = parseTagsList(v.tags);
  const refDate = v.end_date || v.start_date;
  return `
    <article class="yt-card" data-open-yt="${v.id}">
      <div class="yt-thumb-wrap">
        ${v.cover_url
          ? `<img src="${esc(resolveCoverSrc(v.cover_url))}" alt="${esc(v.title)}" loading="lazy" decoding="async" />`
          : `<div class="gen-poster" style="background:${posterGradient(v)}"><div class="gen-poster-top"><span><i>play_arrow</i></span></div><div class="gen-poster-title">${esc(v.title)}</div></div>`}
        <div class="poster-badges-top">
          <span class="cat-tag" style="border-color:rgba(239,68,68,0.5)"><i>play_arrow</i> YouTube</span>
          ${v.rating > 0 ? `<span class="rating-badge">★ ${formatNumber(v.rating)}</span>` : ""}
        </div>
        ${v.source_url ? `<button type="button" class="yt-play-open" data-yt-open="${esc(v.source_url)}" title="YouTube'da Aç"><i>play_arrow</i> İzle ↗</button>` : ""}
        <button type="button" class="poster-fav-btn ${v.favorite ? "is-fav" : ""}" data-fav-id="${v.id}" title="Favori">★</button>
      </div>
      <div class="yt-card-body">
        <div class="yt-card-title">${esc(v.title)}</div>
        <div class="yt-card-meta">
          ${v.platform_meta ? `<span><i>tv</i> ${esc(v.platform_meta)}</span>` : ""}
          ${refDate ? `<span><i>calendar_month</i> ${formatDateTR(refDate)}</span>` : ""}
        </div>
        ${tags.length ? `<div class="yt-tags-row">${tags.map((t) => `<span class="mini-tag">#${esc(t)}</span>`).join("")}</div>` : ""}
        ${v.notes ? `<div class="yt-notes-box">${renderTimestampNotesHtml(v.notes, v.source_url)}</div>` : ""}
      </div>
    </article>`;
}

function renderYoutubeView() {
  const allYt = state.entries.filter((e) => e.category === "youtube");

  // Dynamic tag pills
  const tagCounts = new Map();
  for (const v of allYt) {
    for (const t of parseTagsList(v.tags)) {
      tagCounts.set(t, (tagCounts.get(t) || 0) + 1);
    }
  }
  const tagBar = $("#ytTagBar");
  if (tagCounts.size > 0) {
    const sortedTags = Array.from(tagCounts.entries()).sort((a, b) => b[1] - a[1]);
    tagBar.innerHTML = `<button type="button" class="pill ${state.ytTag === "all" ? "active" : ""}" data-yt-tag="all">Tümü (${allYt.length})</button>` +
      sortedTags.map(([t, c]) =>
        `<button type="button" class="pill ${state.ytTag === t ? "active" : ""}" data-yt-tag="${esc(t)}">#${esc(t)} (${c})</button>`
      ).join("");
  } else {
    tagBar.innerHTML = "";
    state.ytTag = "all";
  }

  const q = state.ytSearch.trim().toLowerCase();
  let list = allYt.filter((v) => {
    if (state.ytFavOnly && !v.favorite) return false;
    if (state.ytYear !== "all" && entryYear(v) !== state.ytYear) return false;
    if (state.ytTag !== "all") {
      const tags = parseTagsList(v.tags).map((x) => x.toLowerCase());
      if (!tags.includes(state.ytTag.toLowerCase())) return false;
    }
    if (q) {
      const hay = `${v.title} ${v.platform_meta} ${v.tags} ${v.notes}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const sort = state.ytSort;
  list.sort((a, b) => {
    if (sort === "rating_desc") return (b.rating - a.rating) || b.id - a.id;
    if (sort === "date_desc") return (b.end_date || b.start_date || "").localeCompare(a.end_date || a.start_date || "") || b.id - a.id;
    if (sort === "title_asc") return a.title.localeCompare(b.title, "tr");
    if (sort === "channel_asc") return (a.platform_meta || "").localeCompare(b.platform_meta || "", "tr");
    return (b.updated_at || "").localeCompare(a.updated_at || "") || b.id - a.id;
  });

  $("#ytCountText").textContent = `${list.length} video gösteriliyor`;
  const grid = $("#ytGrid");
  if (!list.length) {
    pauseYoutubeRecycler();
    grid.className = "yt-grid";
    grid.innerHTML = EmptyState({
      iconName: "smart_display",
      title: allYt.length ? "Filtrelere uyan video yok" : "YouTube arşivin henüz boş",
      subtitle: "Sevdiğin video essay, inceleme, müzik veya komik videoların linkini yapıştır; başlık, kanal ve 16:9 thumbnail otomatik çekilsin!",
      actionHtml: `<button type="button" class="btn-primary" id="ytEmptyAdd"><i>add</i> İlk YouTube Videosunu Ekle</button>`,
    });
    $("#ytEmptyAdd")?.addEventListener("click", () => openYoutubeModal());
    return;
  }

  if (!ytRecycler) {
    ytRecycler = new GridRecyclerView(grid, {
      viewportClass: "yt-grid",
      minCardWidth: 295,
      gap: 16,
      estimatedRowHeight: 330,
      overscanRows: 2,
      maxPoolSize: 48,
      getKey: (v) => `${v.id}|${v.updated_at || ""}|${v.favorite ? 1 : 0}|${v.rating}|${v.cover_url || ""}`,
      renderItemHtml: renderYtCardHtml,
    });
  }
  ytRecycler.setItems(list);
}

function updateYtThumbPreview(url) {
  const img = $("#ytThumbImg");
  const ph = $("#ytThumbPh");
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

function openYoutubeModal(entry = null) {
  state.editingYtId = entry ? entry.id : null;
  $("#ytForm").reset();
  if (entry) {
    $("#ytModalTitle").textContent = "YouTube Videosunu Düzenle";
    $("#ytId").value = entry.id;
    $("#ytExtId").value = entry.external_id || "";
    $("#ytUrlInput").value = entry.source_url || "";
    $("#ytCoverUrl").value = entry.cover_url || "";
    $("#ytTitle").value = entry.title || "";
    $("#ytChannel").value = entry.platform_meta || "";
    $("#ytDate").value = entry.end_date || entry.start_date || "";
    $("#ytTags").value = entry.tags || "";
    $("#ytRating").value = entry.rating || 0;
    $("#ytRatingDisplay").textContent = entry.rating > 0 ? `★ ${formatNumber(entry.rating)} / 10` : "Puansız";
    $("#ytFavorite").checked = Boolean(entry.favorite);
    $("#ytNotes").value = entry.notes || "";
    updateYtThumbPreview(entry.cover_url || "");
    $("#btnDeleteYt").style.display = "inline-flex";
  } else {
    $("#ytModalTitle").textContent = "YouTube Videosu Ekle";
    $("#ytId").value = "";
    $("#ytExtId").value = "";
    $("#ytDate").value = todayStr();
    $("#ytRating").value = 0;
    $("#ytRatingDisplay").textContent = "Puansız";
    updateYtThumbPreview("");
    $("#btnDeleteYt").style.display = "none";
  }
  $("#youtubeModal").classList.add("open");
  $("#youtubeModal").setAttribute("aria-hidden", "false");
  setTimeout(() => $("#ytUrlInput").focus(), 40);
}

function closeYoutubeModal() {
  $("#youtubeModal").classList.remove("open");
  $("#youtubeModal").setAttribute("aria-hidden", "true");
  state.editingYtId = null;
}

async function resolveYoutubeFromModal() {
  const url = $("#ytUrlInput").value.trim();
  if (!url) {
    toast("Önce bir YouTube linki yapıştır.", "error");
    return;
  }
  const btn = $("#btnYtResolve");
  btn.disabled = true;
  btn.textContent = "Çekiliyor...";
  try {
    const info = await api("/api/youtube/resolve", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
    $("#ytUrlInput").value = info.source_url;
    $("#ytExtId").value = info.external_id || "";
    if (info.title && !$("#ytTitle").value.trim()) $("#ytTitle").value = info.title;
    if (info.platform_meta && !$("#ytChannel").value.trim()) $("#ytChannel").value = info.platform_meta;
    if (info.cover_url) {
      $("#ytCoverUrl").value = info.cover_url;
      updateYtThumbPreview(info.cover_url);
    }
    toast(info.cached ? "Video bilgileri ve HD thumbnail önbelleğe alındı ✓" : "Video bilgileri dolduruldu ✓", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Bilgileri Çek";
  }
}

async function saveYoutubeFromModal(ev) {
  ev.preventDefault();
  const dateVal = $("#ytDate").value || todayStr();
  const payload = {
    title: $("#ytTitle").value.trim(),
    category: "youtube",
    status: "completed",
    start_date: dateVal,
    end_date: dateVal,
    progress_current: 0,
    progress_total: 0,
    progress_unit: "dk",
    rating: parseFloat($("#ytRating").value) || 0,
    platform_meta: $("#ytChannel").value.trim(),
    notes: $("#ytNotes").value.trim(),
    cover_url: $("#ytCoverUrl").value.trim(),
    source_url: $("#ytUrlInput").value.trim(),
    tags: $("#ytTags").value.trim(),
    external_id: $("#ytExtId").value.trim(),
    favorite: $("#ytFavorite").checked,
  };
  if (!payload.title) {
    toast("Video başlığı gerekli.", "error");
    return;
  }
  try {
    if (state.editingYtId) {
      await api(`/api/entries/${state.editingYtId}`, { method: "PUT", body: JSON.stringify(payload) });
      toast("YouTube kaydı güncellendi ✓", "success");
    } else {
      await api("/api/entries", { method: "POST", body: JSON.stringify(payload) });
      toast("YouTube videosu arşive eklendi", "success");
    }
    closeYoutubeModal();
    await actions.loadEntries();
  } catch (err) {
    toast(err.message, "error");
  }
}


export function bindYoutubeEvents() {
  $("#btnNewYoutube").addEventListener("click", () => openYoutubeModal());
  const debouncedYtRender = debounce(() => renderYoutubeView(), 110);
  $("#ytSearchInput").addEventListener("input", (ev) => { state.ytSearch = ev.target.value; debouncedYtRender(); });
  $("#ytYearFilter").addEventListener("change", (ev) => { state.ytYear = ev.target.value; renderYoutubeView(); });
  $("#ytSort").addEventListener("change", (ev) => { state.ytSort = ev.target.value; renderYoutubeView(); });
  $("#ytFavOnly").addEventListener("change", (ev) => { state.ytFavOnly = ev.target.checked; renderYoutubeView(); });
  $("#ytTagBar").addEventListener("click", (ev) => {
    const pill = ev.target.closest("[data-yt-tag]");
    if (pill) { state.ytTag = pill.dataset.ytTag; renderYoutubeView(); }
  });
  $("#ytGrid").addEventListener("click", (ev) => {
    const openLink = ev.target.closest("[data-yt-open]");
    if (openLink) {
      ev.stopPropagation();
      openExternalUrlRaw(openLink.dataset.ytOpen);
      return;
    }
    if (ev.target.closest("[data-fav-id]")) return; // handled by main-area delegate
    const card = ev.target.closest("[data-open-yt]");
    if (card) {
      const entry = state.entries.find((e) => e.id === Number(card.dataset.openYt));
      if (entry) openYoutubeModal(entry);
    }
  });
  $("#btnCloseYtModal").addEventListener("click", closeYoutubeModal);
  $("#btnCancelYtModal").addEventListener("click", closeYoutubeModal);
  $("#youtubeModal").addEventListener("click", (ev) => { if (ev.target === $("#youtubeModal")) closeYoutubeModal(); });
  $("#btnYtResolve").addEventListener("click", resolveYoutubeFromModal);
  $("#ytUrlInput").addEventListener("paste", () => {
    setTimeout(() => {
      if (!$("#ytTitle").value.trim() && /youtu\.?be/i.test($("#ytUrlInput").value)) {
        resolveYoutubeFromModal();
      }
    }, 80);
  });
  $("#ytCoverUrl").addEventListener("input", (ev) => updateYtThumbPreview(ev.target.value.trim()));
  $("#ytRating").addEventListener("input", (ev) => {
    const n = parseFloat(ev.target.value) || 0;
    $("#ytRatingDisplay").textContent = n > 0 ? `★ ${formatNumber(n)} / 10` : "Puansız";
  });
  $("#ytQuickTags").addEventListener("click", (ev) => {
    const chip = ev.target.closest("[data-add-tag]");
    if (chip) appendQuickTag("#ytTags", chip.dataset.addTag);
  });
  $("#ytForm").addEventListener("submit", saveYoutubeFromModal);
  $("#btnDeleteYt").addEventListener("click", async () => {
    if (!state.editingYtId) return;
    if (!confirm("Bu YouTube kaydı kalıcı olarak silinsin mi?")) return;
    try {
      await api(`/api/entries/${state.editingYtId}`, { method: "DELETE" });
      toast("YouTube kaydı silindi.", "info");
      closeYoutubeModal();
      await actions.loadEntries();
    } catch (err) { toast(err.message, "error"); }
  });

  // GIF Vault events
}

export { renderYoutubeView, pauseYoutubeRecycler, openYoutubeModal, closeYoutubeModal };
