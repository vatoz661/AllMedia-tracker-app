/* ============================================================
   Yıl Sonu Tier List (Sürükle-Bırak & PNG İndirme)
   ============================================================ */

import {
  CATEGORIES, DRAMA_CAT_META, DEFAULT_TIERS, EXTRA_TIER_COLORS, state, $, $$, esc,
  todayStr, formatDateTR, entryYear, formatNumber, getInitials,
  resolveCoverSrc, renderPosterHtml, loadImageForCanvas, drawRoundedRect,
  toast, api, actions,
} from "./core.js";
import { dramaToVirtualItem } from "./dramas.js";
import { GridRecyclerView } from "./recycler.js";

let tierPoolRecycler = null;
let tierDelegatedBound = false;

function pauseTierPoolRecycler() {
  tierPoolRecycler?.pause();
}

function parseTierItemId(raw) {
  if (raw === null || raw === undefined || raw === "") return null;
  const s = String(raw);
  if (s.startsWith("drama:")) return s;
  const n = Number(s);
  return Number.isFinite(n) && n > 0 ? n : null;
}

/* -------------------- Tier List Builder & PNG Export -------------------- */

function getTierListKey() {
  return `${state.tierYear}:${state.tierCategory}:${state.tierScope}`;
}

function getDefaultTierTitle() {
  const yLbl = state.tierYear === "all" ? "Tüm Zamanlar" : `${state.tierYear} Yılı`;
  const cLbl = state.tierCategory === "all"
    ? "Genel"
    : (state.tierCategory === "drama" ? DRAMA_CAT_META.label : CATEGORIES[state.tierCategory].label);
  return `${yLbl} — ${cLbl} Tier List`;
}

function getTierEligibleEntries() {
  if (state.tierCategory === "drama") {
    return (state.dramas || []).map(dramaToVirtualItem).filter((e) => {
      if (state.tierYear !== "all" && entryYear(e) !== state.tierYear) return false;
      if (state.tierScope === "completed" && e.status !== "completed") return false;
      if (state.tierScope === "active_completed" && !["completed", "in_progress"].includes(e.status)) return false;
      return true;
    });
  }
  return state.entries.filter((e) => {
    if (state.tierYear !== "all" && entryYear(e) !== state.tierYear) return false;
    if (state.tierCategory !== "all" && e.category !== state.tierCategory) return false;
    if (state.tierScope === "completed" && e.status !== "completed") return false;
    if (state.tierScope === "active_completed" && !["completed", "in_progress"].includes(e.status)) return false;
    return true;
  });
}

async function loadAndRenderTierList() {
  const key = getTierListKey();
  try {
    const data = await api(`/api/tierlist?key=${encodeURIComponent(key)}`);
    state.tiers = (data.tiers && data.tiers.length) ? data.tiers : structuredClone(DEFAULT_TIERS);
    state.placements = data.placements || {};
    state.tierTitle = data.title || getDefaultTierTitle();
    $("#tierTitleInput").value = state.tierTitle;
    $("#tierSaveState").textContent = data.exists ? "Kayıtlı ✓" : "Hazır";
  } catch (err) {
    toast("Tier list yüklenemedi: " + err.message, "error");
  }
  renderTierBoard();
}

function scheduleTierSave() {
  $("#tierSaveState").textContent = "Kaydediliyor...";
  clearTimeout(state.tierSaveTimer);
  state.tierSaveTimer = setTimeout(async () => {
    try {
      await api("/api/tierlist", {
        method: "PUT",
        body: JSON.stringify({
          list_key: getTierListKey(),
          title: state.tierTitle || getDefaultTierTitle(),
          tiers: state.tiers,
          placements: state.placements,
        }),
      });
      $("#tierSaveState").textContent = "Kaydedildi ✓";
    } catch (err) {
      $("#tierSaveState").textContent = "Kayıt hatası!";
      toast(err.message, "error");
    }
  }, 350);
}

function renderTierCardHtml(entry) {
  const scoreHtml = entry.is_drama
    ? `<span class="tier-card-score">${"<i>local_fire_department</i>".repeat(Math.max(1, Math.min(5, entry.severity || 3)))}</span>`
    : (entry.rating > 0 ? `<span class="tier-card-score">★${formatNumber(entry.rating)}</span>` : "");
  return `
    <div class="tier-card" draggable="true" data-entry-id="${esc(String(entry.id))}" title="${esc(entry.title)}${entry.is_drama ? ` (${entry.severity}/5 Kaos)` : (entry.rating > 0 ? ` (★ ${formatNumber(entry.rating)})` : "")}">
      ${renderPosterHtml(entry, true)}
      ${scoreHtml}
      <div class="tier-card-caption">${esc(entry.title)}</div>
    </div>`;
}

function renderTierBoard() {
  const eligible = getTierEligibleEntries();
  const eligibleMap = new Map(eligible.map((e) => [String(e.id), e]));
  const placedSet = new Set();

  // Clean placements so only valid eligible ids remain rendered
  const boardEl = $("#tierBoard");
  boardEl.innerHTML = state.tiers.map((tier, idx) => {
    const ids = (state.placements[tier.id] || []).filter((id) => {
      const k = String(id);
      if (!eligibleMap.has(k) || placedSet.has(k)) return false;
      placedSet.add(k);
      return true;
    });
    state.placements[tier.id] = ids;

    return `
      <div class="tier-row" data-tier-id="${esc(tier.id)}">
        <div class="tier-label-col" style="--tier-color:${esc(tier.color)}">
          <input type="text" class="tier-label-input" value="${esc(tier.label)}" data-tier-label="${esc(tier.id)}" maxlength="12" />
          <div class="tier-row-controls">
            <input type="color" value="${esc(tier.color)}" data-tier-color="${esc(tier.id)}" title="Renk Değiştir" style="width:22px;height:22px;border:none;background:none;cursor:pointer;padding:0" />
            ${idx > 0 ? `<button type="button" class="tier-mini-btn" data-tier-move="${esc(tier.id)}" data-dir="-1" title="Yukarı">↑</button>` : ""}
            ${idx < state.tiers.length - 1 ? `<button type="button" class="tier-mini-btn" data-tier-move="${esc(tier.id)}" data-dir="1" title="Aşağı">↓</button>` : ""}
            ${state.tiers.length > 2 ? `<button type="button" class="tier-mini-btn" data-tier-del="${esc(tier.id)}" title="Kademeyi Sil">✕</button>` : ""}
          </div>
        </div>
        <div class="tier-items-zone dropzone" data-tier="${esc(tier.id)}">
          ${ids.map((id) => renderTierCardHtml(eligibleMap.get(String(id)))).join("")}
        </div>
      </div>`;
  }).join("");

  // Unplaced pool (Virtualized via GridRecyclerView so 1,000+ unranked items open instantly)
  const unplaced = eligible.filter((e) => !placedSet.has(String(e.id)));
  $("#tierPoolCount").textContent = unplaced.length;
  const poolEl = $("#tierPool");
  if (!eligible.length) {
    pauseTierPoolRecycler();
    poolEl.className = "tier-pool dropzone";
    poolEl.innerHTML = `<div style="color:var(--text-muted);font-size:13px;padding:12px">Seçili yıl/kategori için uygun kayıt bulunamadı. "Dahil Et" seçeneğini değiştirebilir veya yeni kayıt ekleyebilirsin.</div>`;
  } else if (!unplaced.length) {
    pauseTierPoolRecycler();
    poolEl.className = "tier-pool dropzone";
    poolEl.innerHTML = `<div style="color:var(--success);font-size:13px;padding:12px"><i>celebration</i> Harika! Bu listedeki tüm yapımları kademelere yerleştirdin.</div>`;
  } else {
    if (!tierPoolRecycler) {
      tierPoolRecycler = new GridRecyclerView(poolEl, {
        hostClass: "tier-pool dropzone",
        viewportClass: "tier-pool-viewport",
        minCardWidth: 84,
        gap: 10,
        estimatedRowHeight: 106,
        overscanRows: 3,
        maxPoolSize: 96,
        getKey: (e) => `${e.id}|${e.updated_at || ""}|${e.rating || 0}|${e.cover_url || ""}`,
        renderItemHtml: (e) => renderTierCardHtml(e),
      });
    }
    tierPoolRecycler.setItems(unplaced);
  }

  bindTierBoardEvents();
}

function moveEntryToTier(entryId, targetTierId, beforeEntryId = null) {
  const cleanId = parseTierItemId(entryId);
  if (cleanId === null) return;
  const cleanBefore = beforeEntryId !== null ? parseTierItemId(beforeEntryId) : null;
  // Remove from all tiers first
  for (const t of state.tiers) {
    state.placements[t.id] = (state.placements[t.id] || []).filter((id) => String(id) !== String(cleanId));
  }
  if (targetTierId !== "__pool__") {
    const arr = state.placements[targetTierId] || [];
    if (cleanBefore !== null) {
      const idx = arr.findIndex((id) => String(id) === String(cleanBefore));
      if (idx >= 0) arr.splice(idx, 0, cleanId);
      else arr.push(cleanId);
    } else {
      arr.push(cleanId);
    }
    state.placements[targetTierId] = arr;
  }
  renderTierBoard();
  scheduleTierSave();
}

function bindTierBoardEvents() {
  // Single delegated handlers on #view-tierlist replace O(N) per-card listeners (5,000+ -> 1)
  if (tierDelegatedBound) return;
  const root = $("#view-tierlist");
  if (!root) return;
  tierDelegatedBound = true;

  root.addEventListener("input", (ev) => {
    const labelInp = ev.target.closest("[data-tier-label]");
    if (labelInp) {
      const t = state.tiers.find((x) => x.id === labelInp.dataset.tierLabel);
      if (t) {
        t.label = labelInp.value || t.id;
        scheduleTierSave();
      }
      return;
    }
    const colorInp = ev.target.closest("[data-tier-color]");
    if (colorInp) {
      const t = state.tiers.find((x) => x.id === colorInp.dataset.tierColor);
      if (t) {
        t.color = colorInp.value;
        colorInp.closest(".tier-label-col")?.style.setProperty("--tier-color", colorInp.value);
        scheduleTierSave();
      }
    }
  });

  root.addEventListener("click", (ev) => {
    const moveBtn = ev.target.closest("[data-tier-move]");
    if (moveBtn) {
      const id = moveBtn.dataset.tierMove;
      const dir = Number(moveBtn.dataset.dir);
      const idx = state.tiers.findIndex((t) => t.id === id);
      const nextIdx = idx + dir;
      if (idx >= 0 && nextIdx >= 0 && nextIdx < state.tiers.length) {
        [state.tiers[idx], state.tiers[nextIdx]] = [state.tiers[nextIdx], state.tiers[idx]];
        renderTierBoard();
        scheduleTierSave();
      }
      return;
    }

    const delBtn = ev.target.closest("[data-tier-del]");
    if (delBtn) {
      const id = delBtn.dataset.tierDel;
      state.tiers = state.tiers.filter((t) => t.id !== id);
      delete state.placements[id];
      renderTierBoard();
      scheduleTierSave();
      return;
    }

    const card = ev.target.closest(".tier-card");
    if (card) {
      ev.stopPropagation();
      const entryId = parseTierItemId(card.dataset.entryId);
      if (entryId !== null) showQuickTierPopover(entryId, ev.clientX, ev.clientY);
    }
  });

  root.addEventListener("dragstart", (ev) => {
    const card = ev.target.closest(".tier-card");
    if (!card) return;
    state.dragEntryId = parseTierItemId(card.dataset.entryId);
    card.classList.add("dragging");
    ev.dataTransfer.effectAllowed = "move";
    ev.dataTransfer.setData("text/plain", String(state.dragEntryId));
    hideQuickTierPopover();
  });

  root.addEventListener("dragend", (ev) => {
    const card = ev.target.closest(".tier-card");
    if (card) card.classList.remove("dragging");
    state.dragEntryId = null;
    $$(".dropzone").forEach((z) => z.classList.remove("drag-over"));
  });

  root.addEventListener("dragover", (ev) => {
    const zone = ev.target.closest(".dropzone");
    if (!zone) return;
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "move";
    zone.classList.add("drag-over");
  });

  root.addEventListener("dragleave", (ev) => {
    const zone = ev.target.closest(".dropzone");
    if (zone && !zone.contains(ev.relatedTarget)) {
      zone.classList.remove("drag-over");
    }
  });

  root.addEventListener("drop", (ev) => {
    const zone = ev.target.closest(".dropzone");
    if (!zone) return;
    ev.preventDefault();
    zone.classList.remove("drag-over");
    const dragged = parseTierItemId(ev.dataTransfer.getData("text/plain") || state.dragEntryId);
    if (dragged === null) return;
    const targetCard = ev.target.closest(".tier-card");
    const targetId = targetCard ? parseTierItemId(targetCard.dataset.entryId) : null;
    const tierTarget = zone.dataset.tier || "__pool__";
    if (targetId !== null && String(dragged) !== String(targetId)) {
      moveEntryToTier(dragged, tierTarget, targetId);
    } else {
      moveEntryToTier(dragged, tierTarget);
    }
  });
}

function showQuickTierPopover(entryId, x, y) {
  const eligible = getTierEligibleEntries();
  const entry = eligible.find((e) => String(e.id) === String(entryId));
  if (!entry) return;
  const pop = $("#quickTierPopover");
  $("#qtpTitle").textContent = entry.title;
  $("#qtpButtons").innerHTML = state.tiers.map((t) =>
    `<button type="button" class="qtp-btn" style="background:${esc(t.color)}" data-assign-tier="${esc(t.id)}">${esc(t.label)}</button>`
  ).join("") +
    `<button type="button" class="qtp-btn pool-btn" data-assign-tier="__pool__">Havuz</button>` +
    `<button type="button" class="qtp-btn pool-btn" data-edit-entry="${esc(String(entryId))}"><i>edit</i></button>`;

  pop.style.display = "block";
  const pw = pop.offsetWidth || 240;
  const ph = pop.offsetHeight || 86;
  const left = Math.min(window.innerWidth - pw - 12, Math.max(12, x + 8));
  const top = Math.min(window.innerHeight - ph - 12, Math.max(12, y + 8));
  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;

  pop.querySelectorAll("[data-assign-tier]").forEach((btn) => {
    btn.addEventListener("click", () => {
      moveEntryToTier(entryId, btn.dataset.assignTier);
      hideQuickTierPopover();
    });
  });
  pop.querySelector("[data-edit-entry]")?.addEventListener("click", () => {
    hideQuickTierPopover();
    if (entry.is_drama) actions.openDramaDetail?.(entry.drama_id);
    else actions.openEntryModal(entry);
  });
}

function hideQuickTierPopover() {
  $("#quickTierPopover").style.display = "none";
}

function autoFillTiersByRating() {
  const eligible = getTierEligibleEntries();
  if (!eligible.length) {
    toast("Yerleştirilecek kayıt yok.", "error");
    return;
  }
  const newPlacements = {};
  for (const t of state.tiers) newPlacements[t.id] = [];

  const tierIds = state.tiers.map((t) => t.id);
  const pick = (preferredIndex) => tierIds[Math.min(preferredIndex, tierIds.length - 1)];

  let placedCount = 0;
  for (const e of [...eligible].sort((a, b) => b.rating - a.rating)) {
    if (!e.rating || e.rating <= 0) continue;
    let idx = 5;
    if (e.rating >= 9.5) idx = 0;      // S
    else if (e.rating >= 8.0) idx = 1; // A
    else if (e.rating >= 6.5) idx = 2; // B
    else if (e.rating >= 5.0) idx = 3; // C
    else if (e.rating >= 3.0) idx = 4; // D
    else idx = 5;                      // F
    newPlacements[pick(idx)].push(e.id);
    placedCount++;
  }

  if (placedCount === 0) {
    toast("Otomatik dizmek için kayıtlara önce 1-10 arası puan vermelisin.", "error");
    return;
  }
  state.placements = newPlacements;
  renderTierBoard();
  scheduleTierSave();
  toast(`${placedCount} yapım puanlarına göre yerleştirildi`, "success");
}

function addCustomTierRow() {
  const label = prompt("Yeni kademe adı (Örn: S+, E, İzlenmeli):", "E");
  if (!label || !label.trim()) return;
  const id = "T" + Date.now().toString(36);
  const color = EXTRA_TIER_COLORS[state.tiers.length % EXTRA_TIER_COLORS.length];
  state.tiers.push({ id, label: label.trim().slice(0, 12), color });
  state.placements[id] = [];
  renderTierBoard();
  scheduleTierSave();
}

function resetTierPlacements() {
  if (!confirm("Bu Tier List'teki tüm yerleşimler sıfırlanıp havuza gönderilsin mi?")) return;
  for (const t of state.tiers) state.placements[t.id] = [];
  renderTierBoard();
  scheduleTierSave();
  toast("Yerleşimler sıfırlandı.", "info");
}


async function exportTierListToPng() {
  const btn = $("#btnTierExportPng");
  btn.disabled = true;
  btn.textContent = "Hazırlanıyor...";

  try {
    const eligible = getTierEligibleEntries();
    const eligibleMap = new Map(eligible.map((e) => [String(e.id), e]));

    const W = 1280;
    const PAD = 32;
    const HEADER_H = 86;
    const FOOTER_H = 44;
    const LABEL_W = 112;
    const CARD_W = 96;
    const CARD_H = 126;
    const CARD_GAP = 10;
    const ROW_PAD = 12;
    const ROW_GAP = 10;

    const itemsAreaW = W - PAD * 2 - LABEL_W - ROW_PAD * 2;
    const perRow = Math.max(1, Math.floor((itemsAreaW + CARD_GAP) / (CARD_W + CARD_GAP)));

    // Compute rows & preload cover images
    const rowLayouts = [];
    const imgCache = new Map();
    let totalPlaced = 0;

    for (const tier of state.tiers) {
      const entries = (state.placements[tier.id] || [])
        .map((id) => eligibleMap.get(String(id)))
        .filter(Boolean);
      totalPlaced += entries.length;
      const lines = Math.max(1, Math.ceil(entries.length / perRow));
      const rowH = ROW_PAD * 2 + lines * CARD_H + (lines - 1) * CARD_GAP;
      rowLayouts.push({ tier, entries, rowH });

      for (const e of entries) {
        if (e.cover_url && !imgCache.has(String(e.id))) {
          imgCache.set(String(e.id), await loadImageForCanvas(resolveCoverSrc(e.cover_url)));
        }
      }
    }

    const boardH = rowLayouts.reduce((acc, r) => acc + r.rowH, 0) + Math.max(0, rowLayouts.length - 1) * ROW_GAP;
    const H = PAD + HEADER_H + boardH + FOOTER_H + PAD;

    const scale = 2; // Crisp Retina PNG
    const canvas = document.createElement("canvas");
    canvas.width = W * scale;
    canvas.height = H * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);

    // Background
    const bgGrad = ctx.createLinearGradient(0, 0, W, H);
    bgGrad.addColorStop(0, "#090d16");
    bgGrad.addColorStop(1, "#111a2e");
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, W, H);

    // Header
    const titleText = state.tierTitle || getDefaultTierTitle();
    ctx.fillStyle = "#f8fafc";
    ctx.font = "800 30px 'Segoe UI', sans-serif";
    ctx.textBaseline = "top";
    ctx.fillText(titleText, PAD, PAD);

    ctx.fillStyle = "#94a3b8";
    ctx.font = "500 15px 'Segoe UI', sans-serif";
    ctx.fillText(`Medya Günlüğü · ${totalPlaced} yapım sıralandı`, PAD, PAD + 40);

    // Rows
    let curY = PAD + HEADER_H;
    for (const { tier, entries, rowH } of rowLayouts) {
      // Row background
      ctx.save();
      drawRoundedRect(ctx, PAD, curY, W - PAD * 2, rowH, 12);
      ctx.fillStyle = "#131c2e";
      ctx.fill();
      ctx.strokeStyle = "rgba(148,163,184,0.18)";
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.clip();

      // Label block
      ctx.fillStyle = tier.color || "#ff595e";
      ctx.fillRect(PAD, curY, LABEL_W, rowH);

      ctx.fillStyle = "#090d16";
      ctx.font = tier.label.length > 3 ? "800 22px 'Segoe UI', sans-serif" : "900 34px 'Segoe UI', sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(tier.label, PAD + LABEL_W / 2, curY + rowH / 2);

      // Cards
      entries.forEach((entry, idx) => {
        const col = idx % perRow;
        const line = Math.floor(idx / perRow);
        const cx = PAD + LABEL_W + ROW_PAD + col * (CARD_W + CARD_GAP);
        const cy = curY + ROW_PAD + line * (CARD_H + CARD_GAP);

        ctx.save();
        drawRoundedRect(ctx, cx, cy, CARD_W, CARD_H, 8);
        ctx.clip();

        const img = imgCache.get(String(entry.id));
        if (img) {
          // Cover-fit crop
          const ir = img.width / img.height;
          const cr = CARD_W / CARD_H;
          let sx = 0, sy = 0, sw = img.width, sh = img.height;
          if (ir > cr) {
            sw = img.height * cr;
            sx = (img.width - sw) / 2;
          } else {
            sh = img.width / cr;
            sy = (img.height - sh) / 2;
          }
          ctx.drawImage(img, sx, sy, sw, sh, cx, cy, CARD_W, CARD_H);
        } else {
          const cat = entry.category === "drama" ? DRAMA_CAT_META : (CATEGORIES[entry.category] || CATEGORIES.game);
          const g = ctx.createLinearGradient(cx, cy, cx + CARD_W, cy + CARD_H);
          g.addColorStop(0, cat.grad[0]);
          g.addColorStop(1, cat.grad[1]);
          ctx.fillStyle = g;
          ctx.fillRect(cx, cy, CARD_W, CARD_H);

          ctx.fillStyle = "rgba(255,255,255,0.22)";
          ctx.font = "900 30px 'Segoe UI', sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(getInitials(entry.title), cx + CARD_W / 2, cy + CARD_H * 0.42);
        }

        // Bottom caption scrim
        const scrim = ctx.createLinearGradient(0, cy + CARD_H - 44, 0, cy + CARD_H);
        scrim.addColorStop(0, "rgba(5,8,15,0)");
        scrim.addColorStop(1, "rgba(5,8,15,0.94)");
        ctx.fillStyle = scrim;
        ctx.fillRect(cx, cy + CARD_H - 44, CARD_W, 44);

        // Caption text (2 lines max)
        ctx.fillStyle = "#f8fafc";
        ctx.font = "700 10.5px 'Segoe UI', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "bottom";
        const words = entry.title.split(" ");
        let line1 = "";
        let line2 = "";
        for (const w of words) {
          if ((line1 + " " + w).trim().length <= 13) line1 = (line1 + " " + w).trim();
          else if ((line2 + " " + w).trim().length <= 13) line2 = (line2 + " " + w).trim();
          else { line2 = line2.slice(0, 11) + "…"; break; }
        }
        if (line2) {
          ctx.fillText(line1, cx + CARD_W / 2, cy + CARD_H - 16);
          ctx.fillText(line2, cx + CARD_W / 2, cy + CARD_H - 4);
        } else {
          ctx.fillText(line1, cx + CARD_W / 2, cy + CARD_H - 6);
        }

        // Rating badge
        if (entry.rating > 0) {
          drawRoundedRect(ctx, cx + CARD_W - 34, cy + 5, 29, 16, 8);
          ctx.fillStyle = "rgba(9,13,22,0.86)";
          ctx.fill();
          ctx.fillStyle = "#fde047";
          ctx.font = "800 9.5px 'Segoe UI', sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(formatNumber(entry.rating), cx + CARD_W - 19.5, cy + 13);
        }

        ctx.restore();

        // Border
        drawRoundedRect(ctx, cx, cy, CARD_W, CARD_H, 8);
        ctx.strokeStyle = "rgba(255,255,255,0.18)";
        ctx.lineWidth = 1;
        ctx.stroke();
      });

      ctx.restore();
      curY += rowH + ROW_GAP;
    }

    // Footer
    ctx.fillStyle = "#64748b";
    ctx.font = "500 12.5px 'Segoe UI', sans-serif";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(`Oluşturulma: ${formatDateTR(todayStr())}`, PAD, H - PAD - 8);
    ctx.textAlign = "right";
    ctx.fillText("Medya Günlüğü — Yerel HLTB & Tier List", W - PAD, H - PAD - 8);

    const dataUrl = canvas.toDataURL("image/png");
    const a = document.createElement("a");
    const safeName = titleText.toLowerCase().replace(/[^a-z0-9çğıöşü]+/gi, "-").replace(/^-|-$/g, "");
    a.download = `${safeName || "tier-list"}.png`;
    a.href = dataUrl;
    a.click();
    toast("Tier List PNG olarak indirildi", "success");
  } catch (err) {
    toast("PNG oluşturulamadı: " + err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "PNG İndir";
  }
}


export function bindTierListEvents() {
  $("#tierYear").addEventListener("change", (ev) => {
    state.tierYear = ev.target.value;
    loadAndRenderTierList();
  });
  $("#tierCategory").addEventListener("change", (ev) => {
    state.tierCategory = ev.target.value;
    loadAndRenderTierList();
  });
  $("#tierScope").addEventListener("change", (ev) => {
    state.tierScope = ev.target.value;
    loadAndRenderTierList();
  });
  $("#tierTitleInput").addEventListener("input", (ev) => {
    state.tierTitle = ev.target.value;
    scheduleTierSave();
  });
  $("#btnTierAutoFill").addEventListener("click", autoFillTiersByRating);
  $("#btnTierAddRow").addEventListener("click", addCustomTierRow);
  $("#btnTierReset").addEventListener("click", resetTierPlacements);
  $("#btnTierExportPng").addEventListener("click", exportTierListToPng);

  // Personal Awards events
}

export { loadAndRenderTierList, pauseTierPoolRecycler, hideQuickTierPopover };
