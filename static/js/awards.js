/* ============================================================
   Yılın Ödülleri (The Game Awards Tarzı & PNG Afiş)
   ============================================================ */

import {
  CATEGORIES, DRAMA_CAT_META, AWARD_TEMPLATES, state, $, esc, todayStr, formatDateTR,
  entryYear, formatNumber, getInitials, resolveCoverSrc, renderPosterHtml,
  loadImageForCanvas, drawRoundedRect, toast, api, actions,
} from "./core.js";
import { dramaToVirtualItem } from "./dramas.js";
import { GridRecyclerView, debounce } from "./recycler.js";
import { iconHtml, EmptyState } from "./ui.js";

let awardPickerRecycler = null;

function getAllAwardItems() {
  return [...state.entries, ...(state.dramas || []).map(dramaToVirtualItem)];
}

function buildAwardItemMap() {
  return new Map(getAllAwardItems().map((item) => [String(item.id), item]));
}

function getAwardCatMeta(category) {
  return category === "drama" ? DRAMA_CAT_META : (CATEGORIES[category] || CATEGORIES.game);
}

function parseAwardRefId(raw) {
  if (raw === null || raw === undefined || raw === "") return null;
  const s = String(raw);
  if (s.startsWith("drama:")) return s;
  const n = Number(s);
  return Number.isFinite(n) && n > 0 ? n : null;
}

/* -------------------- Personal Awards (Game Awards Style) -------------------- */

function defaultAwardTitleForKey(key) {
  if (key === "all") return "Tüm Zamanlar Kişisel Ödüllerim";
  if (key.startsWith("year:")) return `${key.slice(5)} Medya Ödüllerim`;
  const found = state.awardsCustomLists.find((l) => l.list_key === key);
  return found?.title || "Özel Ödül Listem";
}

function populateAwardListSelect() {
  const years = actions.getAvailableYears();
  const sel = $("#awardsListSelect");
  const builtInKeys = new Set(years.map((y) => `year:${y}`));
  builtInKeys.add("all");

  const customOnly = state.awardsCustomLists.filter((l) => !builtInKeys.has(l.list_key));

  let html = `<optgroup label="Yıllık Törenler">`;
  html += years.map((y) => `<option value="year:${y}"> ${y} Ödülleri</option>`).join("");
  html += `<option value="all"> Tüm Zamanlar Ödülleri</option>`;
  html += `</optgroup>`;

  if (customOnly.length) {
    html += `<optgroup label="Özel Listelerim">`;
    html += customOnly.map((l) =>
      `<option value="${esc(l.list_key)}"> ${esc(l.title || l.list_key)}</option>`
    ).join("");
    html += `</optgroup>`;
  }

  sel.innerHTML = html;
  const allOpts = Array.from(sel.options).map((o) => o.value);
  if (!allOpts.includes(state.awardsListKey)) {
    state.awardsListKey = `year:${years[0]}`;
  }
  sel.value = state.awardsListKey;

  const isCustom = !builtInKeys.has(state.awardsListKey);
  $("#btnDeleteAwardList").style.display = isCustom ? "inline-flex" : "none";
}

async function loadAndRenderAwards() {
  try {
    const listRes = await api("/api/awards/list");
    state.awardsCustomLists = listRes.award_lists || [];
    populateAwardListSelect();

    const data = await api(`/api/awards?key=${encodeURIComponent(state.awardsListKey)}`);
    state.awardsTitle = data.title || defaultAwardTitleForKey(state.awardsListKey);
    state.awardsSubtitle = data.subtitle || "";
    state.awardsItems = Array.isArray(data.awards) ? data.awards : [];
    $("#awardsTitleInput").value = state.awardsTitle;
    $("#awardsSubtitleInput").value = state.awardsSubtitle;
    $("#awardsSaveState").textContent = data.exists ? "Kayıtlı ✓" : "Hazır";
  } catch (err) {
    toast("Ödül listesi yüklenemedi: " + err.message, "error");
  }
  renderAwardsGrid();
}

function scheduleAwardsSave() {
  $("#awardsSaveState").textContent = "Kaydediliyor...";
  clearTimeout(state.awardsSaveTimer);
  state.awardsSaveTimer = setTimeout(async () => {
    try {
      await api("/api/awards", {
        method: "PUT",
        body: JSON.stringify({
          list_key: state.awardsListKey,
          title: state.awardsTitle || defaultAwardTitleForKey(state.awardsListKey),
          subtitle: state.awardsSubtitle || "",
          awards: state.awardsItems,
        }),
      });
      $("#awardsSaveState").textContent = "Kaydedildi ✓";
      const listRes = await api("/api/awards/list");
      state.awardsCustomLists = listRes.award_lists || [];
      populateAwardListSelect();
    } catch (err) {
      $("#awardsSaveState").textContent = "Kayıt hatası!";
      toast(err.message, "error");
    }
  }, 300);
}

function renderAwardsGrid() {
  const grid = $("#awardsGrid");
  const entryMap = buildAwardItemMap();

  if (!state.awardsItems.length) {
    grid.innerHTML = EmptyState({
      iconName: "military_tech",
      style: "border-color:rgba(250,204,21,0.3)",
      title: "Henüz ödül başlığı eklemedin",
      subtitle: 'The Game Awards gibi kendi kategorilerini oluştur ("Yılın Oyunu", "En İyi Müzik", "En Büyük Plot Twist"...) ve her başlık için kazananını seç!',
      actionHtml: `
        <button type="button" class="btn-gold" id="awEmptyAdd"><i>add</i> İlk Başlığını Oluştur</button>
        <button type="button" class="btn-secondary" id="awEmptyMixed"><i>auto_awesome</i> Genel Medya Şablonunu Yükle</button>
        <button type="button" class="btn-secondary" id="awEmptyGame"><i>stadia_controller</i> Game Awards Şablonunu Yükle</button>
      `,
    });
    $("#awEmptyAdd")?.addEventListener("click", () => openAwardModal());
    $("#awEmptyMixed")?.addEventListener("click", () => applyAwardTemplate("mixed"));
    $("#awEmptyGame")?.addEventListener("click", () => applyAwardTemplate("game_awards"));
    return;
  }

  grid.innerHTML = state.awardsItems.map((aw, idx) => {
    const winner = aw.winner_id !== null && aw.winner_id !== undefined ? entryMap.get(String(aw.winner_id)) : null;
    const nominees = (aw.nominee_ids || [])
      .map((id) => entryMap.get(String(id)))
      .filter((e) => e && String(e.id) !== String(aw.winner_id));

    let winnerHtml = "";
    if (winner) {
      const cat = getAwardCatMeta(winner.category);
      const scoreBadge = winner.is_drama
        ? `<span class="rating-badge">${"<i>local_fire_department</i>".repeat(Math.max(1, Math.min(5, winner.severity || 3)))}</span>`
        : (winner.rating > 0 ? `<span class="rating-badge">★ ${formatNumber(winner.rating)}</span>` : "");
      winnerHtml = `
        <div class="award-winner-box" data-edit-award="${esc(aw.id)}">
          <div class="award-winner-poster">${renderPosterHtml(winner, true)}</div>
          <div class="award-winner-info">
            <span class="winner-crown-tag"><i>workspace_premium</i> Kazanan</span>
            <div class="award-winner-name">${esc(winner.title)}</div>
            <div class="award-winner-meta">
              <span style="color:${cat.color}">${cat.icon} ${cat.singular}</span>
              ${scoreBadge}
              ${winner.end_date ? `<span><i>calendar_month</i> ${formatDateTR(winner.end_date)}</span>` : ""}
            </div>
            ${aw.note ? `<div class="award-winner-note">“${esc(aw.note)}”</div>` : ""}
          </div>
        </div>`;
    } else {
      winnerHtml = `
        <div class="award-empty-slot" data-edit-award="${esc(aw.id)}">
          <span style="font-size:24px"><i>trophy</i></span>
          <strong>Kazanan Seçilmedi</strong>
          <span style="font-size:12px">Kütüphanenden kazanan ve adayları seçmek için tıkla</span>
        </div>`;
    }

    const nomineesHtml = nominees.length ? `
      <div class="award-nominees-bar">
        <div class="award-nominees-label"><i>military_tech</i> Diğer Adaylar (Taçlandırmak için tıkla)</div>
        <div class="award-nominees-chips">
          ${nominees.map((n) => `
            <button type="button" class="nominee-chip" data-crown-award="${esc(aw.id)}" data-crown-entry="${n.id}" title="${esc(n.title)} — Kazanan yap">
              <span class="nominee-chip-thumb">${renderPosterHtml(n, true)}</span>
              <span class="nominee-chip-name">${esc(n.title)}</span>
            </button>`).join("")}
        </div>
      </div>` : "";

    return `
      <article class="award-card" data-award-id="${esc(aw.id)}">
        <div class="award-card-head">
          <div class="award-card-title-wrap">
            <div class="award-icon-badge">${iconHtml(aw.icon, "trophy")}</div>
            <div>
              <div class="award-card-kicker">Ödül #${idx + 1}</div>
              <div class="award-card-title">${esc(aw.title)}</div>
            </div>
          </div>
          <div class="award-card-tools">
            ${idx > 0 ? `<button type="button" class="award-tool-btn" data-aw-move="${esc(aw.id)}" data-dir="-1" title="Öne Al"><i>arrow_upward</i></button>` : ""}
            ${idx < state.awardsItems.length - 1 ? `<button type="button" class="award-tool-btn" data-aw-move="${esc(aw.id)}" data-dir="1" title="Sona Al"><i>arrow_downward</i></button>` : ""}
            <button type="button" class="award-tool-btn" data-edit-award="${esc(aw.id)}" title="Düzenle / Kazanan Seç"><i>edit</i></button>
            <button type="button" class="award-tool-btn" data-del-award="${esc(aw.id)}" title="Başlığı Sil"><i>close</i></button>
          </div>
        </div>
        ${winnerHtml}
        ${nomineesHtml}
      </article>`;
  }).join("");
}

function applyAwardTemplate(templateKey) {
  const items = AWARD_TEMPLATES[templateKey];
  if (!items) return;
  const existingTitles = new Set(state.awardsItems.map((a) => a.title.toLowerCase()));
  let added = 0;
  for (const t of items) {
    if (existingTitles.has(t.title.toLowerCase())) continue;
    state.awardsItems.push({
      id: "aw_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 6),
      icon: t.icon,
      title: t.title,
      winner_id: null,
      nominee_ids: [],
      note: "",
    });
    added++;
  }
  if (added > 0) {
    renderAwardsGrid();
    scheduleAwardsSave();
    toast(`${added} ödül başlığı eklendi`, "success");
  } else {
    toast("Bu şablondaki tüm başlıklar zaten listende var.", "info");
  }
}

async function createCustomAwardList() {
  const name = prompt("Yeni özel ödül listesinin adı (Örn: 2026 RPG Ödüllerim, Yaz Sezonu En İyileri):");
  if (!name || !name.trim()) return;
  const cleanName = name.trim();
  const key = "custom:" + Date.now().toString(36);
  state.awardsListKey = key;
  state.awardsTitle = cleanName;
  state.awardsSubtitle = "";
  state.awardsItems = [];
  await api("/api/awards", {
    method: "PUT",
    body: JSON.stringify({
      list_key: key,
      title: cleanName,
      subtitle: "",
      awards: [],
    }),
  });
  toast(`"${cleanName}"listesi oluşturuldu`, "success");
  await loadAndRenderAwards();
}

async function deleteCurrentAwardList() {
  if (!state.awardsListKey.startsWith("custom:")) return;
  if (!confirm(`"${state.awardsTitle}" özel ödül listesi kalıcı olarak silinsin mi?`)) return;
  try {
    await api(`/api/awards?key=${encodeURIComponent(state.awardsListKey)}`, { method: "DELETE" });
    toast("Özel ödül listesi silindi.", "info");
    state.awardsListKey = `year:${new Date().getFullYear()}`;
    await loadAndRenderAwards();
  } catch (err) {
    toast(err.message, "error");
  }
}

function openAwardModal(award = null) {
  state.editingAwardId = award ? award.id : null;
  state.awardModalMode = "winner";
  state.awardDraftWinnerId = award?.winner_id ?? null;
  state.awardDraftNomineeIds = Array.isArray(award?.nominee_ids) ? [...award.nominee_ids] : [];

  $("#awardForm").reset();
  $("#awId").value = award?.id || "";
  $("#awIcon").value = award?.icon || "trophy";
  $("#awTitle").value = award?.title || "";
  $("#awNote").value = award?.note || "";
  $("#awSearchEntry").value = "";
  $("#awCatFilter").value = "all";

  const listYear = state.awardsListKey.startsWith("year:") ? state.awardsListKey.slice(5) : null;
  const yearToggle = $("#awOnlyListYear");
  if (listYear) {
    yearToggle.disabled = false;
    yearToggle.checked = false;
    $("#awYearFilterLabel").textContent = `Sadece ${listYear}`;
  } else {
    yearToggle.disabled = true;
    yearToggle.checked = false;
    $("#awYearFilterLabel").textContent = "Tüm Yıllar";
  }

  $("#awardModalTitle").textContent = award ?"Ödül Başlığını Düzenle" : "Yeni Ödül Başlığı Ekle";
  $("#btnDeleteAwardCategory").style.display = award ? "inline-flex" : "none";

  $("#awardModal").classList.add("open");
  $("#awardModal").setAttribute("aria-hidden", "false");
  updateAwardPickerTabs();
  renderAwardEntryPicker();
  setTimeout(() => $("#awTitle").focus(), 40);
}

function closeAwardModal() {
  awardPickerRecycler?.pause();
  $("#awardModal").classList.remove("open");
  $("#awardModal").setAttribute("aria-hidden", "true");
  state.editingAwardId = null;
}

function updateAwardPickerTabs() {
  $("#tabPickWinner").classList.toggle("active", state.awardModalMode === "winner");
  $("#tabPickNominees").classList.toggle("active", state.awardModalMode === "nominees");
  $("#awNomCount").textContent = state.awardDraftNomineeIds.length;
}

function renderAwardEntryPicker() {
  const allItems = getAllAwardItems();
  const entryMap = buildAwardItemMap();
  const winner = state.awardDraftWinnerId !== null && state.awardDraftWinnerId !== undefined
    ? entryMap.get(String(state.awardDraftWinnerId))
    : null;
  const nomNames = state.awardDraftNomineeIds
    .map((id) => entryMap.get(String(id))?.title)
    .filter(Boolean);

  const summaryEl = $("#awSelectedSummary");
  summaryEl.innerHTML = `
    <span><strong><i>trophy</i> Kazanan:</strong> ${winner ? `<span style="color:#fde047">${esc(winner.title)}</span> <button type="button" class="link-btn" id="btnClearAwWinner">(Kaldır)</button>` : "Seçilmedi"}</span>
    <span style="opacity:0.35">|</span>
    <span><strong><i>military_tech</i> Adaylar:</strong> ${nomNames.length ? esc(nomNames.join(", ")) : "Yok (opsiyonel)"}</span>
  `;
  $("#btnClearAwWinner")?.addEventListener("click", () => {
    state.awardDraftWinnerId = null;
    renderAwardEntryPicker();
  });

  const q = $("#awSearchEntry").value.trim().toLowerCase();
  const catFilter = $("#awCatFilter").value;
  const onlyYear = $("#awOnlyListYear").checked && state.awardsListKey.startsWith("year:")
    ? state.awardsListKey.slice(5)
    : null;

  const filtered = allItems.filter((e) => {
    if (catFilter !== "all" && e.category !== catFilter) return false;
    if (onlyYear && entryYear(e) !== onlyYear) return false;
    if (q && !`${e.title} ${e.platform_meta}`.toLowerCase().includes(q)) return false;
    return true;
  }).sort((a, b) => (b.rating - a.rating) || String(b.id).localeCompare(String(a.id)));

  const grid = $("#awEntryPickerGrid");
  if (!filtered.length) {
    awardPickerRecycler?.pause();
    grid.className = "award-entry-picker-grid";
    grid.innerHTML = `<div style="grid-column:1/-1;color:var(--text-muted);font-size:12.5px;padding:10px;text-align:center">Eşleşen kayıt bulunamadı. Önce kütüphanene kayıt ekleyebilir veya filtreyi temizleyebilirsin.</div>`;
    return;
  }

  if (!awardPickerRecycler) {
    awardPickerRecycler = new GridRecyclerView(grid, {
      scrollTarget: grid,
      hostClass: "award-entry-picker-grid",
      viewportClass: "award-entry-picker-viewport",
      minCardWidth: 175,
      gap: 8,
      estimatedRowHeight: 58,
      overscanRows: 3,
      maxPoolSize: 60,
      getKey: (e) => {
        const isW = String(state.awardDraftWinnerId) === String(e.id) ? "W" : "";
        const isN = state.awardDraftNomineeIds.some((nid) => String(nid) === String(e.id)) ? "N" : "";
        return `${e.id}|${isW}|${isN}|${e.cover_url || ""}`;
      },
      renderItemHtml: (e) => {
        const cat = getAwardCatMeta(e.category);
        const isWinner = String(state.awardDraftWinnerId) === String(e.id);
        const isNominee = state.awardDraftNomineeIds.some((nid) => String(nid) === String(e.id));
        const subMetric = e.is_drama
          ?` · ${"".repeat(Math.max(1, Math.min(5, e.severity || 3)))}`
          : (e.rating > 0 ? ` · ★${formatNumber(e.rating)}` : "");
        return `
          <button type="button" class="aw-pick-item ${isWinner ? "is-winner" : (isNominee ? "is-nominee" : "")}" data-pick-entry="${esc(String(e.id))}">
            <div class="aw-pick-thumb">${renderPosterHtml(e, true)}</div>
            <div class="aw-pick-info">
              <div class="aw-pick-title">${isWinner ? "<i>workspace_premium</i> " : (isNominee ? "<i>military_tech</i> " : "")}${esc(e.title)}</div>
              <div class="aw-pick-sub">${cat.icon} ${cat.singular}${subMetric}</div>
            </div>
          </button>`;
      },
    });
  }
  awardPickerRecycler.setItems(filtered);
}

function saveAwardFromModal(ev) {
  ev.preventDefault();
  const title = $("#awTitle").value.trim();
  if (!title) {
    toast("Lütfen bir ödül başlığı yaz.", "error");
    return;
  }
  const item = {
    id: state.editingAwardId || ("aw_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 6)),
    icon: ($("#awIcon").value.trim() || "<i>trophy</i>").slice(0, 8),
    title,
    winner_id: state.awardDraftWinnerId,
    nominee_ids: state.awardDraftNomineeIds.filter((id) => id !== state.awardDraftWinnerId),
    note: $("#awNote").value.trim(),
  };

  if (state.editingAwardId) {
    const idx = state.awardsItems.findIndex((a) => a.id === state.editingAwardId);
    if (idx >= 0) state.awardsItems[idx] = item;
    toast("Ödül başlığı güncellendi ✓", "success");
  } else {
    state.awardsItems.push(item);
    toast(`"${title}"eklendi`, "success");
  }

  closeAwardModal();
  renderAwardsGrid();
  scheduleAwardsSave();
}

async function exportAwardsToPng() {
  if (!state.awardsItems.length) {
    toast("Afiş oluşturmak için en az bir ödül başlığı ekle.", "error");
    return;
  }
  const btn = $("#btnAwardsExportPng");
  btn.disabled = true;
  btn.textContent = "Hazırlanıyor...";

  try {
    const entryMap = buildAwardItemMap();
    const imgCache = new Map();
    for (const aw of state.awardsItems) {
      const w = aw.winner_id !== null && aw.winner_id !== undefined ? entryMap.get(String(aw.winner_id)) : null;
      if (w?.cover_url && !imgCache.has(String(w.id))) {
        imgCache.set(String(w.id), await loadImageForCanvas(resolveCoverSrc(w.cover_url)));
      }
    }

    const W = 1320;
    const PAD = 40;
    const COLS = state.awardsItems.length === 1 ? 1 : 2;
    const GAP = 20;
    const CARD_W = (W - PAD * 2 - GAP * (COLS - 1)) / COLS;
    const CARD_H = 196;
    const HEADER_H = 112;
    const FOOTER_H = 48;
    const ROWS = Math.ceil(state.awardsItems.length / COLS);
    const H = PAD + HEADER_H + ROWS * CARD_H + Math.max(0, ROWS - 1) * GAP + FOOTER_H + PAD;

    const scale = 2;
    const canvas = document.createElement("canvas");
    canvas.width = W * scale;
    canvas.height = H * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);

    // Dark luxury obsidian & gold glow backdrop
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, "#070b14");
    bg.addColorStop(0.5, "#0d1424");
    bg.addColorStop(1, "#090d16");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    const glow = ctx.createRadialGradient(W / 2, 0, 20, W / 2, 40, 560);
    glow.addColorStop(0, "rgba(245, 158, 11, 0.22)");
    glow.addColorStop(1, "rgba(245, 158, 11, 0)");
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, W, 380);

    // Header
    const mainTitle = state.awardsTitle || defaultAwardTitleForKey(state.awardsListKey);
    const subTitle = state.awardsSubtitle || `${state.awardsItems.length} Özel Ödül Kategorisi`;

    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    ctx.fillStyle = "#f59e0b";
    ctx.font = "800 13px 'Segoe UI', sans-serif";
    ctx.fillText("★  KİŞİSEL ÖDÜL TÖRENİ  ★", W / 2, PAD);

    const titleGrad = ctx.createLinearGradient(W / 2 - 260, 0, W / 2 + 260, 0);
    titleGrad.addColorStop(0, "#fef3c7");
    titleGrad.addColorStop(0.5, "#facc15");
    titleGrad.addColorStop(1, "#fef3c7");
    ctx.fillStyle = titleGrad;
    ctx.font = "900 36px 'Segoe UI', sans-serif";
    ctx.fillText(mainTitle, W / 2, PAD + 22);

    ctx.fillStyle = "#94a3b8";
    ctx.font = "500 15px 'Segoe UI', sans-serif";
    ctx.fillText(subTitle, W / 2, PAD + 68);

    // Divider line
    const lineGrad = ctx.createLinearGradient(PAD, 0, W - PAD, 0);
    lineGrad.addColorStop(0, "rgba(250,204,21,0)");
    lineGrad.addColorStop(0.5, "rgba(250,204,21,0.5)");
    lineGrad.addColorStop(1, "rgba(250,204,21,0)");
    ctx.fillStyle = lineGrad;
    ctx.fillRect(PAD, PAD + 96, W - PAD * 2, 1.5);

    // Award Cards
    const startY = PAD + HEADER_H;
    state.awardsItems.forEach((aw, idx) => {
      const col = idx % COLS;
      const row = Math.floor(idx / COLS);
      const x = PAD + col * (CARD_W + GAP);
      const y = startY + row * (CARD_H + GAP);

      ctx.save();
      drawRoundedRect(ctx, x, y, CARD_W, CARD_H, 16);
      const cardBg = ctx.createLinearGradient(x, y, x, y + CARD_H);
      cardBg.addColorStop(0, "#151f34");
      cardBg.addColorStop(1, "#0d1322");
      ctx.fillStyle = cardBg;
      ctx.fill();
      ctx.strokeStyle = "rgba(250, 204, 21, 0.34)";
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.clip();

      // Top accent bar
      const topBar = ctx.createLinearGradient(x, y, x + CARD_W, y);
      topBar.addColorStop(0, "#f59e0b");
      topBar.addColorStop(1, "rgba(245, 158, 11, 0.12)");
      ctx.fillStyle = topBar;
      ctx.fillRect(x, y, CARD_W, 4);

      // Award Title Header
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "#fde68a";
      ctx.font = "800 18px 'Segoe UI', sans-serif";
      const headText = aw.title;
      ctx.fillText(headText.length > 42 ? headText.slice(0, 40) + "…" : headText, x + 18, y + 30);

      ctx.fillStyle = "rgba(250, 204, 21, 0.16)";
      ctx.fillRect(x + 18, y + 50, CARD_W - 36, 1);

      const winner = aw.winner_id !== null && aw.winner_id !== undefined ? entryMap.get(String(aw.winner_id)) : null;
      if (winner) {
        const px = x + 18;
        const py = y + 62;
        const pw = 84;
        const ph = 116;

        ctx.save();
        drawRoundedRect(ctx, px, py, pw, ph, 9);
        ctx.clip();
        const img = imgCache.get(String(winner.id));
        if (img) {
          const ir = img.width / img.height;
          const cr = pw / ph;
          let sx = 0, sy = 0, sw = img.width, sh = img.height;
          if (ir > cr) { sw = img.height * cr; sx = (img.width - sw) / 2; }
          else { sh = img.width / cr; sy = (img.height - sh) / 2; }
          ctx.drawImage(img, sx, sy, sw, sh, px, py, pw, ph);
        } else {
          const cat = getAwardCatMeta(winner.category);
          const pg = ctx.createLinearGradient(px, py, px + pw, py + ph);
          pg.addColorStop(0, cat.grad[0]);
          pg.addColorStop(1, cat.grad[1]);
          ctx.fillStyle = pg;
          ctx.fillRect(px, py, pw, ph);
          ctx.fillStyle = "rgba(255,255,255,0.28)";
          ctx.font = "900 28px 'Segoe UI', sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(getInitials(winner.title), px + pw / 2, py + ph / 2);
        }
        ctx.restore();

        drawRoundedRect(ctx, px, py, pw, ph, 9);
        ctx.strokeStyle = "rgba(250, 204, 21, 0.7)";
        ctx.lineWidth = 1.8;
        ctx.stroke();

        // Info column
        const ix = px + pw + 16;
        const maxTextW = CARD_W - (ix - x) - 18;

        // Winner pill
        drawRoundedRect(ctx, ix, py + 2, 86, 20, 10);
        ctx.fillStyle = "#f59e0b";
        ctx.fill();
        ctx.fillStyle = "#090d16";
        ctx.font = "800 10.5px 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("KAZANAN", ix + 43, py + 12);

        // Winner title
        ctx.textAlign = "left";
        ctx.textBaseline = "top";
        ctx.fillStyle = "#ffffff";
        ctx.font = "800 20px 'Segoe UI', sans-serif";
        let wTitle = winner.title;
        while (wTitle.length > 4 && ctx.measureText(wTitle).width > maxTextW) {
          wTitle = wTitle.slice(0, -2) + "…";
        }
        ctx.fillText(wTitle, ix, py + 30);

        // Category & score
        const cat = getAwardCatMeta(winner.category);
        ctx.fillStyle = "#94a3b8";
        ctx.font = "600 12.5px 'Segoe UI', sans-serif";
        const metricStr = winner.is_drama
          ? `   ·   Siddet ${winner.severity || 3}/5`
          : (winner.rating > 0 ? `   ·   ${formatNumber(winner.rating)}/10` : "");
        const metaLine = `${cat.singular}${metricStr}`;
        ctx.fillText(metaLine, ix, py + 58);

        // Note (up to 2 lines)
        if (aw.note) {
          ctx.fillStyle = "#cbd5e1";
          ctx.font = "italic 12.5px 'Segoe UI', sans-serif";
          const words = aw.note.split(/\s+/);
          let l1 = "", l2 = "";
          for (const wd of words) {
            const test1 = (l1 + " " + wd).trim();
            if (ctx.measureText(test1).width <= maxTextW && !l2) l1 = test1;
            else {
              const test2 = (l2 + " " + wd).trim();
              if (ctx.measureText(test2).width <= maxTextW - 14) l2 = test2;
              else { l2 = l2 + "…"; break; }
            }
          }
          ctx.fillText(`“${l1}${l2 ? "" : "”"}`, ix, py + 82);
          if (l2) ctx.fillText(`${l2}”`, ix, py + 99);
        } else {
          const nomCount = (aw.nominee_ids || []).filter((nid) => String(nid) !== String(aw.winner_id) && entryMap.has(String(nid))).length;
          if (nomCount > 0) {
            ctx.fillStyle = "#64748b";
            ctx.font = "500 12px 'Segoe UI', sans-serif";
            ctx.fillText(`+${nomCount} aday arasından seçildi`, ix, py + 86);
          }
        }
      } else {
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillStyle = "#64748b";
        ctx.font = "600 14px 'Segoe UI', sans-serif";
        ctx.fillText("Henüz kazanan belirlenmedi", x + CARD_W / 2, y + 122);
      }

      ctx.restore();
    });

    // Footer
    ctx.fillStyle = "#64748b";
    ctx.font = "500 12.5px 'Segoe UI', sans-serif";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(`Tarih: ${formatDateTR(todayStr())}`, PAD, H - PAD - 8);
    ctx.textAlign = "right";
    ctx.fillText("Medya Günlüğü — Kişisel Ödül Töreni", W - PAD, H - PAD - 8);

    const a = document.createElement("a");
    const safeName = mainTitle.toLowerCase().replace(/[^a-z0-9çğıöşü]+/gi, "-").replace(/^-|-$/g, "");
    a.download = `${safeName || "yilin-odulleri"}.png`;
    a.href = canvas.toDataURL("image/png");
    a.click();
    toast("Ödül afişi PNG olarak indirildi", "success");
  } catch (err) {
    toast("Afiş oluşturulamadı: " + err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Ödül Afişi (PNG)";
  }
}


export function bindAwardsEvents() {
  $("#awardsListSelect").addEventListener("change", (ev) => {
    state.awardsListKey = ev.target.value;
    loadAndRenderAwards();
  });
  $("#btnNewAwardList").addEventListener("click", createCustomAwardList);
  $("#btnDeleteAwardList").addEventListener("click", deleteCurrentAwardList);
  $("#awardsTitleInput").addEventListener("input", (ev) => {
    state.awardsTitle = ev.target.value;
    scheduleAwardsSave();
  });
  $("#awardsSubtitleInput").addEventListener("input", (ev) => {
    state.awardsSubtitle = ev.target.value;
    scheduleAwardsSave();
  });
  $("#btnAddAwardCategory").addEventListener("click", () => openAwardModal());
  $("#awardsTemplateSelect").addEventListener("change", (ev) => {
    if (ev.target.value) {
      applyAwardTemplate(ev.target.value);
      ev.target.value = "";
    }
  });
  $("#btnAwardsExportPng").addEventListener("click", exportAwardsToPng);

  // Delegated clicks inside awards grid
  $("#awardsGrid").addEventListener("click", (ev) => {
    const moveBtn = ev.target.closest("[data-aw-move]");
    if (moveBtn) {
      const id = moveBtn.dataset.awMove;
      const dir = Number(moveBtn.dataset.dir);
      const idx = state.awardsItems.findIndex((a) => a.id === id);
      const nextIdx = idx + dir;
      if (idx >= 0 && nextIdx >= 0 && nextIdx < state.awardsItems.length) {
        [state.awardsItems[idx], state.awardsItems[nextIdx]] = [state.awardsItems[nextIdx], state.awardsItems[idx]];
        renderAwardsGrid();
        scheduleAwardsSave();
      }
      return;
    }

    const delBtn = ev.target.closest("[data-del-award]");
    if (delBtn) {
      const id = delBtn.dataset.delAward;
      const aw = state.awardsItems.find((a) => a.id === id);
      if (!aw || !confirm(`"${aw.title}" başlığı silinsin mi?`)) return;
      state.awardsItems = state.awardsItems.filter((a) => a.id !== id);
      renderAwardsGrid();
      scheduleAwardsSave();
      toast("Ödül başlığı silindi.", "info");
      return;
    }

    const crownBtn = ev.target.closest("[data-crown-award]");
    if (crownBtn) {
      const aw = state.awardsItems.find((a) => a.id === crownBtn.dataset.crownAward);
      const newWinnerId = parseAwardRefId(crownBtn.dataset.crownEntry);
      if (aw && newWinnerId !== null) {
        const prevWinner = aw.winner_id;
        aw.winner_id = newWinnerId;
        aw.nominee_ids = (aw.nominee_ids || []).filter((id) => String(id) !== String(newWinnerId));
        if (prevWinner !== null && prevWinner !== undefined && String(prevWinner) !== String(newWinnerId) && !aw.nominee_ids.some((id) => String(id) === String(prevWinner))) {
          aw.nominee_ids.push(prevWinner);
        }
        renderAwardsGrid();
        scheduleAwardsSave();
        toast("Yeni kazanan taçlandırıldı", "success");
      }
      return;
    }

    const editEl = ev.target.closest("[data-edit-award]");
    if (editEl) {
      const aw = state.awardsItems.find((a) => a.id === editEl.dataset.editAward);
      if (aw) openAwardModal(aw);
    }
  });

  // Award Modal events
  $("#btnCloseAwardModal").addEventListener("click", closeAwardModal);
  $("#btnCancelAwardModal").addEventListener("click", closeAwardModal);
  $("#awardModal").addEventListener("click", (ev) => {
    if (ev.target === $("#awardModal")) closeAwardModal();
  });
  $("#awEmojiBar").addEventListener("click", (ev) => {
    const btn = ev.target.closest(".emoji-btn");
    if (btn) $("#awIcon").value = btn.textContent.trim();
  });
  $("#tabPickWinner").addEventListener("click", () => {
    state.awardModalMode = "winner";
    updateAwardPickerTabs();
    renderAwardEntryPicker();
  });
  $("#tabPickNominees").addEventListener("click", () => {
    state.awardModalMode = "nominees";
    updateAwardPickerTabs();
    renderAwardEntryPicker();
  });
  // Single delegated click listener on #awEntryPickerGrid (replaces 1,000+ per-button listeners)
  $("#awEntryPickerGrid").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-pick-entry]");
    if (!btn) return;
    const eid = parseAwardRefId(btn.dataset.pickEntry);
    if (eid === null) return;
    if (state.awardModalMode === "winner") {
      state.awardDraftWinnerId = String(state.awardDraftWinnerId) === String(eid) ? null : eid;
      state.awardDraftNomineeIds = state.awardDraftNomineeIds.filter((id) => String(id) !== String(eid));
    } else {
      if (String(state.awardDraftWinnerId) === String(eid)) {
        toast("Bu yapım zaten Kazanan olarak seçili.", "info");
        return;
      }
      if (state.awardDraftNomineeIds.some((id) => String(id) === String(eid))) {
        state.awardDraftNomineeIds = state.awardDraftNomineeIds.filter((id) => String(id) !== String(eid));
      } else {
        state.awardDraftNomineeIds.push(eid);
      }
    }
    updateAwardPickerTabs();
    renderAwardEntryPicker();
  });

  const debouncedAwPicker = debounce(() => renderAwardEntryPicker(), 100);
  $("#awSearchEntry").addEventListener("input", debouncedAwPicker);
  $("#awCatFilter").addEventListener("change", renderAwardEntryPicker);
  $("#awOnlyListYear").addEventListener("change", renderAwardEntryPicker);
  $("#awardForm").addEventListener("submit", saveAwardFromModal);
  $("#btnDeleteAwardCategory").addEventListener("click", () => {
    if (!state.editingAwardId) return;
    const aw = state.awardsItems.find((a) => a.id === state.editingAwardId);
    if (!confirm(`"${aw?.title || "Bu başlık"}" silinsin mi?`)) return;
    state.awardsItems = state.awardsItems.filter((a) => a.id !== state.editingAwardId);
    closeAwardModal();
    renderAwardsGrid();
    scheduleAwardsSave();
    toast("Ödül başlığı silindi.", "info");
  });

  // Stats year selector
}

export { loadAndRenderAwards, closeAwardModal };
