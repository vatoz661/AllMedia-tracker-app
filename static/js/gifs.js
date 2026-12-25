/* ============================================================
   GIF Kasası & Üzerine Gelince Oynat (Performans Modu)
   ============================================================ */

import {
  state, $, esc, resolveCoverSrc, toast, api, parseTagsList, appendQuickTag, actions,
} from "./core.js";
import { GridRecyclerView, debounce } from "./recycler.js";

let gifRecycler = null;

function pauseGifsRecycler() {
  gifRecycler?.pause();
}

/* -------------------- GIF Vault (Local Cache + Hover Performance Mode) -------------------- */

async function loadGifs() {
  try {
    const res = await api("/api/gifs");
    state.gifs = res.gifs || [];
    actions.updateSidebarBadges();
    if (state.currentView === "gifs") renderGifsView();
  } catch {
    // ignore
  }
}

function renderGifStaticFrame(imgEl) {
  const canvas = imgEl.parentElement?.querySelector("canvas");
  if (!canvas || !imgEl.naturalWidth || !imgEl.naturalHeight) return;
  canvas.width = imgEl.naturalWidth;
  canvas.height = imgEl.naturalHeight;
  try {
    const ctx = canvas.getContext("2d");
    ctx.drawImage(imgEl, 0, 0, canvas.width, canvas.height);
  } catch {
    canvas.style.display = "none";
  }
}

function renderGifsView() {
  $("#gifPerfMode").checked = state.gifPerfMode;
  const allGifs = state.gifs;

  const tagCounts = new Map();
  for (const g of allGifs) {
    for (const t of parseTagsList(g.tags)) {
      tagCounts.set(t, (tagCounts.get(t) || 0) + 1);
    }
  }
  const tagBar = $("#gifTagBar");
  if (tagCounts.size > 0) {
    const sorted = Array.from(tagCounts.entries()).sort((a, b) => b[1] - a[1]);
    tagBar.innerHTML = `<button type="button" class="pill ${state.gifTag === "all" ? "active" : ""}" data-gif-filter-tag="all">Tümü (${allGifs.length})</button>` +
      sorted.map(([t, c]) =>
        `<button type="button" class="pill ${state.gifTag === t ? "active" : ""}" data-gif-filter-tag="${esc(t)}">#${esc(t)} (${c})</button>`
      ).join("");
  } else {
    tagBar.innerHTML = "";
    state.gifTag = "all";
  }

  const q = state.gifSearch.trim().toLowerCase();
  const list = allGifs.filter((g) => {
    if (state.gifFavOnly && !g.favorite) return false;
    if (state.gifTag !== "all") {
      const tags = parseTagsList(g.tags).map((x) => x.toLowerCase());
      if (!tags.includes(state.gifTag.toLowerCase())) return false;
    }
    if (q && !`${g.title} ${g.tags} ${g.notes}`.toLowerCase().includes(q)) return false;
    return true;
  });

  $("#gifCountText").textContent = `${list.length} GIF gösteriliyor${state.gifPerfMode ? " · ⚡ Performans Modu Açık (Üzerine gelince oynar)" : ""}`;
  const grid = $("#gifGrid");

  if (!list.length) {
    pauseGifsRecycler();
    grid.className = "gif-grid";
    grid.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">🎞️</div>
        <h3>${allGifs.length ? "Eşleşen GIF bulunamadı" : "GIF Kasan henüz boş"}</h3>
        <p>PC'den .gif/.webp yükle, Ctrl+V ile yapıştır veya Tenor/Giphy/GIF URL'si ekle; hepsi yerelde güvenle saklansın!</p>
        <div class="empty-actions">
          <button type="button" class="btn-primary" id="gifEmptyAdd">+ İlk GIF'ini Ekle</button>
        </div>
      </div>`;
    $("#gifEmptyAdd")?.addEventListener("click", () => openGifModal());
    return;
  }

  if (!gifRecycler) {
    gifRecycler = new GridRecyclerView(grid, {
      viewportClass: "gif-grid",
      minCardWidth: 220,
      gap: 14,
      estimatedRowHeight: 270,
      overscanRows: 2,
      maxPoolSize: 40,
      getKey: (g) => `${g.id}|${g.updated_at || ""}|${g.favorite ? 1 : 0}|${g.gif_url || ""}|${state.gifPerfMode ? 1 : 0}`,
      renderItemHtml: (g) => {
        const perfCls = state.gifPerfMode ? "perf-hover" : "";
        const tags = parseTagsList(g.tags);
        const src = resolveCoverSrc(g.gif_url);
        return `
          <article class="gif-card ${perfCls}" data-open-gif="${g.id}">
            <div class="gif-stage">
              <span class="gif-badge-pill">${state.gifPerfMode ? "▶ GIF" : "GIF"}</span>
              <img src="${esc(src)}" alt="${esc(g.title)}" loading="lazy" decoding="async" class="gif-img" />
              ${state.gifPerfMode ? `<canvas class="gif-freeze-canvas"></canvas>` : ""}
              <button type="button" class="poster-fav-btn ${g.favorite ? "is-fav" : ""}" data-gif-fav="${g.id}" title="Favori">★</button>
            </div>
            <div class="gif-card-body">
              <div class="gif-card-head">
                <div class="gif-card-title" title="${esc(g.title)}">${esc(g.title)}</div>
              </div>
              ${tags.length ? `<div class="yt-tags-row">${tags.map((t) => `<span class="mini-tag">#${esc(t)}</span>`).join("")}</div>` : ""}
              <div class="gif-card-actions">
                <button type="button" class="btn-secondary btn-xs" data-gif-copy="${g.id}" title="Linki panoya kopyala">📋 Kopyala</button>
                <a class="btn-secondary btn-xs" href="${esc(src)}" download="${esc(g.title.replace(/[^a-z0-9çğıöşü_-]+/gi, "-") || "animasyon")}.gif" data-gif-dl="1" style="text-decoration:none" title="GIF dosyasını indir">⬇️ İndir</a>
              </div>
            </div>
          </article>`;
      },
      onItemBound: (slot) => {
        if (!state.gifPerfMode) return;
        const img = slot.querySelector(".gif-img");
        if (!img) return;
        if (img.complete && img.naturalWidth > 0) renderGifStaticFrame(img);
        else img.addEventListener("load", () => renderGifStaticFrame(img), { once: true });
      },
    });
  }
  gifRecycler.setItems(list);
}

function updateGifPreview(url) {
  const img = $("#gifPreviewImg");
  const ph = $("#gifPreviewPh");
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

function openGifModal(gif = null) {
  state.editingGifId = gif ? gif.id : null;
  $("#gifForm").reset();
  if (gif) {
    $("#gifModalTitle").textContent = "✏️ GIF'i Düzenle";
    $("#gifId").value = gif.id;
    $("#gifLocalUrl").value = gif.gif_url;
    $("#gifRemoteUrl").value = gif.source_url || "";
    $("#gifTitle").value = gif.title;
    $("#gifTags").value = gif.tags || "";
    $("#gifNotes").value = gif.notes || "";
    $("#gifFavorite").checked = Boolean(gif.favorite);
    $("#gifWidth").value = gif.width || 0;
    $("#gifHeight").value = gif.height || 0;
    updateGifPreview(gif.gif_url);
    $("#btnDeleteGif").style.display = "inline-flex";
  } else {
    $("#gifModalTitle").textContent = "🎞️ Yeni GIF Ekle";
    $("#gifId").value = "";
    $("#gifLocalUrl").value = "";
    $("#gifWidth").value = 0;
    $("#gifHeight").value = 0;
    updateGifPreview("");
    $("#btnDeleteGif").style.display = "none";
  }
  $("#gifModal").classList.add("open");
  $("#gifModal").setAttribute("aria-hidden", "false");
  setTimeout(() => $("#gifTitle").focus(), 40);
}

function closeGifModal() {
  $("#gifModal").classList.remove("open");
  $("#gifModal").setAttribute("aria-hidden", "true");
  state.editingGifId = null;
}

async function uploadGifFile(file) {
  if (!file || !file.type.startsWith("image/")) {
    toast("Lütfen geçerli bir GIF/WebP dosyası seç.", "error");
    return;
  }
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      const res = await api("/api/gifs/upload", {
        method: "POST",
        body: JSON.stringify({ data_url: reader.result }),
      });
      $("#gifLocalUrl").value = res.gif_url;
      $("#gifWidth").value = res.width || 0;
      $("#gifHeight").value = res.height || 0;
      if (!$("#gifTitle").value.trim() && file.name) {
        $("#gifTitle").value = file.name.replace(/\.[^.]+$/, "");
      }
      updateGifPreview(res.gif_url);
      toast("GIF yerel kasaya yüklendi ✓", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  };
  reader.readAsDataURL(file);
}

async function cacheGifFromUrl() {
  const url = $("#gifRemoteUrl").value.trim();
  if (!url) {
    toast("Önce bir GIF URL'si veya Tenor/Giphy linki yapıştır.", "error");
    return;
  }
  const btn = $("#btnGifCacheUrl");
  btn.disabled = true;
  btn.textContent = "⏳ İndiriliyor...";
  try {
    const res = await api("/api/gifs/cache", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
    $("#gifLocalUrl").value = res.gif_url;
    $("#gifWidth").value = res.width || 0;
    $("#gifHeight").value = res.height || 0;
    updateGifPreview(res.gif_url);
    toast("GIF yerelde önbelleğe alındı ✓", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "📥 Önbelleğe Al";
  }
}

async function saveGifFromModal(ev) {
  ev.preventDefault();
  let gifUrl = $("#gifLocalUrl").value.trim();
  const remoteUrl = $("#gifRemoteUrl").value.trim();
  if (!gifUrl && remoteUrl) {
    // Automatically cache remote URL before saving!
    await cacheGifFromUrl();
    gifUrl = $("#gifLocalUrl").value.trim() || remoteUrl;
  }
  if (!gifUrl) {
    toast("Lütfen PC'den bir GIF seç veya URL gir.", "error");
    return;
  }
  const payload = {
    title: $("#gifTitle").value.trim(),
    gif_url: gifUrl,
    source_url: remoteUrl,
    tags: $("#gifTags").value.trim(),
    notes: $("#gifNotes").value.trim(),
    favorite: $("#gifFavorite").checked,
    width: parseInt($("#gifWidth").value, 10) || 0,
    height: parseInt($("#gifHeight").value, 10) || 0,
  };
  try {
    if (state.editingGifId) {
      await api(`/api/gifs/${state.editingGifId}`, { method: "PUT", body: JSON.stringify(payload) });
      toast("GIF güncellendi ✓", "success");
    } else {
      await api("/api/gifs", { method: "POST", body: JSON.stringify(payload) });
      toast("GIF kasaya eklendi 🎞️", "success");
    }
    closeGifModal();
    await loadGifs();
  } catch (err) {
    toast(err.message, "error");
  }
}


export function bindGifEvents() {
  $("#btnNewGif").addEventListener("click", () => openGifModal());
  const debouncedGifRender = debounce(() => renderGifsView(), 110);
  $("#gifSearchInput").addEventListener("input", (ev) => { state.gifSearch = ev.target.value; debouncedGifRender(); });
  $("#gifFavOnly").addEventListener("change", (ev) => { state.gifFavOnly = ev.target.checked; renderGifsView(); });
  $("#gifPerfMode").addEventListener("change", (ev) => {
    state.gifPerfMode = ev.target.checked;
    localStorage.setItem("medya_gif_perf", state.gifPerfMode ? "1" : "0");
    renderGifsView();
  });
  $("#gifTagBar").addEventListener("click", (ev) => {
    const pill = ev.target.closest("[data-gif-filter-tag]");
    if (pill) { state.gifTag = pill.dataset.gifFilterTag; renderGifsView(); }
  });
  $("#gifGrid").addEventListener("click", async (ev) => {
    if (ev.target.closest("[data-gif-dl]")) {
      ev.stopPropagation();
      return;
    }
    const favBtn = ev.target.closest("[data-gif-fav]");
    if (favBtn) {
      ev.stopPropagation();
      const gid = Number(favBtn.dataset.gifFav);
      const g = state.gifs.find((x) => x.id === gid);
      if (!g) return;
      await api(`/api/gifs/${gid}`, { method: "PATCH", body: JSON.stringify({ favorite: !g.favorite }) });
      await loadGifs();
      return;
    }
    const copyBtn = ev.target.closest("[data-gif-copy]");
    if (copyBtn) {
      ev.stopPropagation();
      const g = state.gifs.find((x) => x.id === Number(copyBtn.dataset.gifCopy));
      if (!g) return;
      const textToCopy = g.source_url || (window.location.origin + g.gif_url);
      try {
        await navigator.clipboard.writeText(textToCopy);
        toast("GIF bağlantısı panoya kopyalandı 📋", "success");
      } catch {
        prompt("Bağlantıyı kopyala:", textToCopy);
      }
      return;
    }
    const card = ev.target.closest("[data-open-gif]");
    if (card) {
      const g = state.gifs.find((x) => x.id === Number(card.dataset.openGif));
      if (g) openGifModal(g);
    }
  });
  $("#btnCloseGifModal").addEventListener("click", closeGifModal);
  $("#btnCancelGifModal").addEventListener("click", closeGifModal);
  $("#gifModal").addEventListener("click", (ev) => { if (ev.target === $("#gifModal")) closeGifModal(); });
  $("#btnGifCacheUrl").addEventListener("click", cacheGifFromUrl);
  $("#gifFileInput").addEventListener("change", (ev) => {
    if (ev.target.files?.[0]) uploadGifFile(ev.target.files[0]);
    ev.target.value = "";
  });
  $("#gifQuickTags").addEventListener("click", (ev) => {
    const chip = ev.target.closest("[data-gif-tag]");
    if (chip) appendQuickTag("#gifTags", chip.dataset.gifTag);
  });
  $("#gifForm").addEventListener("submit", saveGifFromModal);
  $("#btnDeleteGif").addEventListener("click", async () => {
    if (!state.editingGifId) return;
    if (!confirm("Bu GIF kalıcı olarak silinsin mi?")) return;
    try {
      await api(`/api/gifs/${state.editingGifId}`, { method: "DELETE" });
      toast("GIF silindi.", "info");
      closeGifModal();
      await loadGifs();
    } catch (err) { toast(err.message, "error"); }
  });

  // Settings — MyAnimeList Sync (Issue #1)
}

export { loadGifs, renderGifsView, pauseGifsRecycler, openGifModal, closeGifModal, uploadGifFile };
