/* ============================================================
   Oyunlara Özel Gelişmiş Mod İnceleme Stüdyosu
   - Tek Ekran Sekmeli Düzen ( Genel · HLTB & Profil · Alt Puanlar · Boss/Bölüm · OST)
   - Sadece Oyunlar kategorisinde aktiftir (diğer kategoriler temiz kalır)
   - Oynama Profili (Zorluk, Bitirme Şekli, DLC) & Özel Alt Puan Kriterleri
   - Tek Tıkla Yüksek Çözünürlüklü Oyun İnceleme Kartı (PNG)
   ============================================================ */

import {
  $, $$, esc, todayStr, formatDateTR, formatNumber, resolveCoverSrc,
  loadImageForCanvas, drawRoundedRect, parseTagsList, toast, api, openExternalUrlRaw,
} from "./core.js";
import { iconHtml } from "./ui.js";

const MODE_STORAGE_KEY = "medya_entry_modal_mode_v1";

const GAME_SUB_CRITERIA = [
  { key: "gameplay",     icon: "<i>stadia_controller</i>", label: "Oynanış & Mekanik" },
  { key: "visuals",      icon: "<i>desktop_windows</i>",   label: "Görsel Dizayn" },
  { key: "art_style",    icon: "<i>palette</i>",           label: "Sanat Tarzı & Atmosfer" },
  { key: "music",        icon: "<i>music_note</i>",        label: "Müzik & Ses Tasarımı" },
  { key: "story",        icon: "<i>menu_book</i>",         label: "Hikaye & Lore" },
  { key: "level_design", icon: "<i>map</i>",               label: "Bölüm / Dünya Tasarımı" },
  { key: "bosses",       icon: "<i>swords</i>",            label: "Boss & Düşman Tasarımı" },
  { key: "performance",  icon: "<i>tune</i>",              label: "Teknik & Performans" },
];

const GAME_STRUCTURE_MODES = [
  { id: "bosses",   icon: "<i>swords</i>", label: "Boss Odaklı",          singular: "Boss",          placeholder: "Örn: Malenia, Messmer, Genichiro...", showAttempts: true,  tags: ["", "Kolay", "Orta", "Zor", "Çok Zor", "Efsane"] },
  { id: "missions", icon: "<i>map</i>",    label: "Bölüm / Görev Odaklı", singular: "Bölüm / Görev", placeholder: "Örn: Görev 12: Farbanti, Chapter 4...", showAttempts: false, tags: ["", "Harika", "İyi", "Orta", "Zayıf", "Efsane"] },
  { id: "regions",  icon: "<i>public</i>", label: "Bölge / Akt Odaklı",   singular: "Bölge / Akt",   placeholder: "Örn: Leyndell, Act 2, Limgrave...",    showAttempts: false, tags: ["", "Unutulmaz", "Harika", "İyi", "Sıkıcı", "Efsane"] },
];

const advState = {
  mode: localStorage.getItem(MODE_STORAGE_KEY) === "advanced" ? "advanced" : "basic",
  activeTab: "general", // general | hltb | subratings | highlights | soundtracks
  category: "game",
  hltbMatches: [],
  editingHighlightId: null,
  editingOstId: null,
  preservedNonGameReview: null, // Anime/Dizi OST'lerini bozmadan korumak için!
  review: emptyReview(),
};

function emptyReview() {
  return {
    hltb: {
      main_hours: 0,
      main_extra_hours: 0,
      completionist_hours: 0,
      playstyle: "main_extra",
      game_name: "",
      hltb_id: 0,
      hltb_url: "",
      source: "",
    },
    play_profile: {
      difficulty: "",
      completion_type: "",
      dlc_included: false,
      dlc_note: "",
    },
    sub_ratings: {},
    custom_criteria: [],
    structure_mode: "bosses",
    highlights: [],
    soundtracks: [],
  };
}

function getCurrentStructureMeta() {
  return GAME_STRUCTURE_MODES.find((s) => s.id === advState.review.structure_mode) || GAME_STRUCTURE_MODES[0];
}

function hasAnyGameReviewData(rev) {
  if (!rev || typeof rev !== "object") return false;
  const h = rev.hltb || {};
  if ((h.main_hours || 0) > 0 || (h.main_extra_hours || 0) > 0 || (h.completionist_hours || 0) > 0) return true;
  const p = rev.play_profile || {};
  if (p.difficulty || p.completion_type || p.dlc_included || p.dlc_note) return true;
  if (rev.sub_ratings && Object.keys(rev.sub_ratings).length > 0) return true;
  if (Array.isArray(rev.custom_criteria) && rev.custom_criteria.length > 0) return true;
  if (Array.isArray(rev.highlights) && rev.highlights.length > 0) return true;
  if (Array.isArray(rev.soundtracks) && rev.soundtracks.length > 0) return true;
  return false;
}

function scoreColor(val) {
  const n = Number(val) || 0;
  if (n >= 9) return "#38bdf8";
  if (n >= 8) return "#10b981";
  if (n >= 6.5) return "#eab308";
  if (n >= 4.5) return "#f97316";
  if (n > 0) return "#ef4444";
  return "#64748b";
}

/* -------------------- Public Lifecycle API -------------------- */

export function loadAdvancedReviewForModal(entry, category) {
  advState.category = category || entry?.category || "game";
  advState.hltbMatches = [];
  advState.editingHighlightId = null;
  advState.editingOstId = null;
  advState.activeTab = "general";

  const src = (entry && entry.review && typeof entry.review === "object") ? entry.review : {};
  advState.preservedNonGameReview = advState.category !== "game" ? structuredClone(src) : null;

  advState.review = {
    hltb: {
      main_hours: Number(src.hltb?.main_hours) || 0,
      main_extra_hours: Number(src.hltb?.main_extra_hours) || 0,
      completionist_hours: Number(src.hltb?.completionist_hours) || 0,
      playstyle: src.hltb?.playstyle || "main_extra",
      game_name: src.hltb?.game_name || "",
      hltb_id: Number(src.hltb?.hltb_id) || 0,
      hltb_url: src.hltb?.hltb_url || "",
      source: src.hltb?.source || "",
    },
    play_profile: {
      difficulty: src.play_profile?.difficulty || "",
      completion_type: src.play_profile?.completion_type || "",
      dlc_included: Boolean(src.play_profile?.dlc_included),
      dlc_note: src.play_profile?.dlc_note || "",
    },
    sub_ratings: { ...(src.sub_ratings || {}) },
    custom_criteria: Array.isArray(src.custom_criteria) ? src.custom_criteria.map((c) => ({ ...c })) : [],
    structure_mode: src.structure_mode || "bosses",
    highlights: Array.isArray(src.highlights) ? src.highlights.map((x) => ({ ...x })) : [],
    soundtracks: Array.isArray(src.soundtracks) ? src.soundtracks.map((x) => ({ ...x })) : [],
  };

  syncModalModeForCategory();
  renderAdvancedReviewAll();
}

export function onModalCategoryChanged(catKey) {
  advState.category = catKey || "game";
  syncModalModeForCategory();
  renderAdvancedReviewAll();
}

export function onModalProgressHoursChanged() {
  if (advState.category === "game" && advState.mode === "advanced") {
    renderHltbComparisonCard();
    renderLeftSummaryCard();
  }
}

export function collectAdvancedReviewPayload() {
  // Non-game categories preserve any existing OST/review data untouched (e.g. Anime/Series soundtracks)
  if (advState.category !== "game") {
    return advState.preservedNonGameReview || {};
  }

  const h = advState.review.hltb;
  if ($("#hltbMainInput")) h.main_hours = Math.max(0, parseFloat($("#hltbMainInput").value) || 0);
  if ($("#hltbExtraInput")) h.main_extra_hours = Math.max(0, parseFloat($("#hltbExtraInput").value) || 0);
  if ($("#hltbCompInput")) h.completionist_hours = Math.max(0, parseFloat($("#hltbCompInput").value) || 0);

  const p = advState.review.play_profile;
  if ($("#advProfDifficulty")) p.difficulty = $("#advProfDifficulty").value.trim();
  if ($("#advProfCompletion")) p.completion_type = $("#advProfCompletion").value.trim();
  if ($("#advProfDlc")) p.dlc_included = Boolean($("#advProfDlc").checked);
  if ($("#advProfDlcNote")) p.dlc_note = $("#advProfDlcNote").value.trim();

  const cleanSub = {};
  for (const [k, v] of Object.entries(advState.review.sub_ratings || {})) {
    const n = Number(v) || 0;
    if (n > 0) cleanSub[k] = Math.round(n * 10) / 10;
  }

  const out = {};
  if (h.main_hours > 0 || h.main_extra_hours > 0 || h.completionist_hours > 0 || h.hltb_id > 0) {
    out.hltb = { ...h };
  }
  if (p.difficulty || p.completion_type || p.dlc_included || p.dlc_note) {
    out.play_profile = { ...p };
  }
  if (Object.keys(cleanSub).length > 0) {
    out.sub_ratings = cleanSub;
  }
  if (advState.review.custom_criteria.length > 0) {
    out.custom_criteria = advState.review.custom_criteria;
  }
  if (advState.review.highlights.length > 0) {
    out.structure_mode = advState.review.structure_mode;
    out.highlights = advState.review.highlights;
  }
  if (advState.review.soundtracks.length > 0) {
    out.soundtracks = advState.review.soundtracks;
  }
  return out;
}

/* -------------------- Mode & Single-Screen Tab Switching -------------------- */

function syncModalModeForCategory() {
  const isGame = advState.category === "game";
  const sw = $("#entryModeSwitch");
  if (sw) sw.style.display = isGame ? "inline-flex" : "none";

  const effectiveMode = isGame ? advState.mode : "basic";
  applyVisualMode(effectiveMode);
}

function applyVisualMode(effectiveMode) {
  const isAdv = effectiveMode === "advanced" && advState.category === "game";
  $$("#entryModeSwitch [data-entry-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.entryMode === advState.mode);
  });

  const card = $("#entryModal .modal-card");
  if (card) card.classList.toggle("is-advanced", isAdv);

  const tabsBar = $("#advReviewTabs");
  if (tabsBar) tabsBar.style.display = isAdv ? "flex" : "none";

  const leftBox = $("#advLeftSummaryBox");
  if (leftBox) leftBox.style.display = isAdv ? "flex" : "none";

  const basicPane = $("#entryBasicFields");
  const advPanes = $$("#entryRightStage .adv-pane[data-adv-pane]");

  if (!isAdv) {
    if (basicPane) basicPane.style.display = "flex";
    advPanes.forEach((p) => p.classList.remove("active"));
  } else {
    setActiveAdvTab(advState.activeTab || "general");
  }
  updateAdvDataDot();
}

function setActiveAdvTab(tabId) {
  advState.activeTab = tabId || "general";
  $$("#advReviewTabs [data-adv-tab]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.advTab === advState.activeTab);
  });
  const basicPane = $("#entryBasicFields");
  if (basicPane) {
    basicPane.style.display = advState.activeTab === "general" ? "flex" : "none";
  }
  $$("#entryRightStage .adv-pane[data-adv-pane]").forEach((p) => {
    p.classList.toggle("active", p.dataset.advPane === advState.activeTab);
  });
  if (advState.activeTab === "hltb") renderHltbComparisonCard();
}

function updateAdvDataDot() {
  const dot = $("#advDataDot");
  if (dot) dot.style.display = (advState.category === "game" && hasAnyGameReviewData(advState.review)) ? "inline-block" : "none";
}

function updateAdvTabBadges() {
  const stats = computeSubRatingStats();
  const hlCount = advState.review.highlights.length;
  const ostCount = advState.review.soundtracks.length;
  const h = advState.review.hltb;
  const p = advState.review.play_profile;
  const hasHltb = (h.main_hours > 0 || h.main_extra_hours > 0 || h.completionist_hours > 0 || p.difficulty || p.completion_type);

  const bHltb = $("#advBadgeHltb");
  const bSr = $("#advBadgeSubratings");
  const bHl = $("#advBadgeHighlights");
  const bOst = $("#advBadgeOst");
  if (bHltb) { bHltb.textContent = hasHltb ? "✓" : ""; bHltb.style.display = hasHltb ? "inline-flex" : "none"; }
  if (bSr) { bSr.textContent = stats.count > 0 ? String(stats.count) : ""; bSr.style.display = stats.count > 0 ? "inline-flex" : "none"; }
  if (bHl) { bHl.textContent = hlCount > 0 ? String(hlCount) : ""; bHl.style.display = hlCount > 0 ? "inline-flex" : "none"; }
  if (bOst) { bOst.textContent = ostCount > 0 ? String(ostCount) : ""; bOst.style.display = ostCount > 0 ? "inline-flex" : "none"; }

  renderLeftSummaryCard();
  updateAdvDataDot();
}

function renderLeftSummaryCard() {
  const box = $("#advLeftSummaryStats");
  if (!box) return;
  const stats = computeSubRatingStats();
  const p = advState.review.play_profile;
  const favBoss = advState.review.highlights.find((x) => x.favorite) || advState.review.highlights[0];
  const favOst = advState.review.soundtracks.find((x) => x.favorite) || advState.review.soundtracks[0];
  const pills = [];
  if (stats.count > 0) pills.push(`<span class="adv-sum-chip"><i>palette</i> Alt Ort: <strong style="color:${scoreColor(stats.avg)}">★ ${formatNumber(stats.avg)}</strong></span>`);
  if (p.difficulty) pills.push(`<span class="adv-sum-chip"><i>shield</i> ${esc(p.difficulty)}</span>`);
  if (p.completion_type) pills.push(`<span class="adv-sum-chip"><i>flag</i> ${esc(p.completion_type)}</span>`);
  if (p.dlc_included) pills.push(`<span class="adv-sum-chip"><i>extension</i> DLC Dahil</span>`);
  if (favBoss) pills.push(`<span class="adv-sum-chip"><i>swords</i> ${esc(favBoss.name)}</span>`);
  if (favOst) pills.push(`<span class="adv-sum-chip"><i>music_note</i> ${esc(favOst.title)}</span>`);

  box.innerHTML = pills.length
    ? pills.join("")
    : `<span style="font-size:11px;color:var(--text-dim)">Sağdaki sekmelerden HLTB, alt puan, boss ve OST ekledikçe özet burada oluşur.</span>`;
}

function renderAdvancedReviewAll() {
  if (advState.category !== "game") return;
  renderHltbPane();
  renderSubRatingsPane();
  renderHighlightsPane();
  renderSoundtracksPane();
  updateAdvTabBadges();
}

/* -------------------- Tab 2: HLTB + Play Profile -------------------- */

function renderHltbPane() {
  const h = advState.review.hltb;
  if ($("#hltbMainInput")) $("#hltbMainInput").value = h.main_hours > 0 ? h.main_hours : "";
  if ($("#hltbExtraInput")) $("#hltbExtraInput").value = h.main_extra_hours > 0 ? h.main_extra_hours : "";
  if ($("#hltbCompInput")) $("#hltbCompInput").value = h.completionist_hours > 0 ? h.completionist_hours : "";

  const p = advState.review.play_profile;
  if ($("#advProfDifficulty")) $("#advProfDifficulty").value = p.difficulty || "";
  if ($("#advProfCompletion")) $("#advProfCompletion").value = p.completion_type || "";
  if ($("#advProfDlc")) $("#advProfDlc").checked = Boolean(p.dlc_included);
  if ($("#advProfDlcNote")) $("#advProfDlcNote").value = p.dlc_note || "";

  $$("#hltbPlaystylePills [data-hltb-style]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.hltbStyle === (h.playstyle || "main_extra"));
  });

  const matchBar = $("#hltbMatchesBar");
  if (matchBar) {
    if (advState.hltbMatches.length > 1) {
      matchBar.style.display = "flex";
      matchBar.innerHTML = `<span class="hltb-match-lbl">Eşleşmeler:</span>` +
        advState.hltbMatches.map((m, idx) => `
          <button type="button" class="qt-chip ${h.hltb_id && h.hltb_id === m.hltb_id ? "is-picked" : ""}" data-hltb-pick="${idx}">
            ${esc(m.game_name)}${m.release_year ? ` (${m.release_year})` : ""} · ${formatNumber(m.main_hours || 0)}s
          </button>`).join("");
    } else {
      matchBar.style.display = "none";
      matchBar.innerHTML = "";
    }
  }

  renderHltbComparisonCard();
}

function getSelectedHltbTargetHours() {
  const h = advState.review.hltb;
  const style = h.playstyle || "main_extra";
  if (style === "main") return { label: "Ana Hikaye", hours: Number(h.main_hours) || 0 };
  if (style === "completionist") return { label: "%100 Bitirme", hours: Number(h.completionist_hours) || 0 };
  return { label: "Ana + Yan İçerik", hours: Number(h.main_extra_hours) || Number(h.main_hours) || 0 };
}

function computeHltbVerdict(myHours, targetHours, targetLabel) {
  if (!targetHours || myHours <= 0) return null;
  const diff = myHours - targetHours;
  const absDiff = Math.abs(diff);
  const pctDiff = Math.round((absDiff / targetHours) * 100);
  if (pctDiff <= 7) {
    return { cls: "match", short: `<i>target</i> Tam Ortalamada (${formatNumber(myHours)}sa / ${formatNumber(targetHours)}sa)`, html: `<i>target</i> <strong>Tam Oyuncu Ortalamasında!</strong> — ${esc(targetLabel)} ortalamasıyla neredeyse aynı sürede bitirdin.` };
  }
  if (diff < 0) {
    const badge = pctDiff >= 25 ? "<i>bolt</i> Speedrunner Temposu" : "<i>directions_run</i> Ortalamadan Hızlı";
    return { cls: "faster", short: `${badge}: %${pctDiff} daha hızlı (-${formatNumber(absDiff)}sa)`, html: `${badge} — Diğer oyunculardan <strong>%${pctDiff} daha hızlı</strong> (${formatNumber(absDiff)} saat daha kısa)!` };
  }
  const badge = pctDiff >= 30 ? "<i>explore</i> Her Köşeyi Keşfeden" : "<i>eco</i> Detaylı Tempo";
  return { cls: "explorer", short: `${badge}: %${pctDiff} daha uzun (+${formatNumber(absDiff)}sa)`, html: `${badge} — Diğer oyunculardan <strong>%${pctDiff} daha uzun</strong> (+${formatNumber(absDiff)} saat fazladan keşif)!` };
}

function renderHltbComparisonCard() {
  const box = $("#hltbCompareBox");
  if (!box) return;
  const h = advState.review.hltb;
  const target = getSelectedHltbTargetHours();
  const myHours = parseFloat($("#fProgCurrent")?.value) || 0;

  if (!target.hours) {
    box.innerHTML = `<div class="hltb-empty-note"><i>timer</i> <strong>"HLTB'den Çek"</strong> ile ortalama bitirme sürelerini getir veya saatleri manuel gir; kendi sürenle diğer oyuncuları anında kıyaslayalım!</div>`;
    return;
  }

  const maxH = Math.max(target.hours, myHours, 1);
  const avgPct = Math.min(100, Math.round((target.hours / maxH) * 100));
  const myPct = Math.min(100, Math.round((myHours / maxH) * 100));
  const verdict = computeHltbVerdict(myHours, target.hours, target.label);

  const verdictHtml = verdict
    ? `<div class="hltb-verdict ${verdict.cls}">${verdict.html}</div>`
    : `<div class="hltb-verdict neutral"><i>lightbulb</i> Kendi süreni <strong><i>content_copy</i> Genel</strong> sekmesindeki İlerleme/Süre kutusuna saat olarak yazınca kıyaslama hesaplanır.</div>`;

  box.innerHTML = `
    <div class="hltb-cmp-bars">
      <div class="hltb-bar-row">
        <span class="hltb-bar-lbl"><i>stadia_controller</i> Senin Süren</span>
        <div class="hltb-bar-track"><div class="hltb-bar-fill mine" style="width:${myPct}%"></div></div>
        <strong class="hltb-bar-val">${myHours > 0 ? `${formatNumber(myHours)} sa` : "—"}</strong>
      </div>
      <div class="hltb-bar-row">
        <span class="hltb-bar-lbl"><i>public</i> HLTB (${esc(target.label)})</span>
        <div class="hltb-bar-track"><div class="hltb-bar-fill avg" style="width:${avgPct}%"></div></div>
        <strong class="hltb-bar-val">${formatNumber(target.hours)} sa</strong>
      </div>
    </div>
    ${verdictHtml}
    ${h.game_name || h.hltb_id ? `<div class="hltb-source-meta" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap"><span>Kaynak: <strong>${esc(h.game_name || `HLTB #${h.hltb_id}`)}</strong> (${esc(h.source || "HowLongToBeat")})</span>${h.hltb_id ? `<a class="btn-ghost btn-xs" href="https://howlongtobeat.com/submit/game/${encodeURIComponent(String(h.hltb_id))}" target="_blank" rel="noopener"><i>timer</i> HLTB'de Güncelle ↗</a>` : ""}</div>` : ""}
  `;
}

async function fetchHltbForModal() {
  const title = $("#fTitle").value.trim();
  if (!title) {
    toast("HLTB'den süre çekmek için önce oyun adını yaz.", "error");
    return;
  }
  const btn = $("#btnFetchHltb");
  btn.disabled = true;
  btn.textContent = "Çekiliyor...";
  try {
    const res = await api("/api/hltb/fetch", {
      method: "POST",
      body: JSON.stringify({ title }),
    });
    if (res.found && res.best) {
      advState.hltbMatches = res.results || [res.best];
      applyHltbMatch(res.best);
      toast(`HLTB süreleri çekildi: ${res.best.game_name} `, "success");
    } else {
      advState.hltbMatches = [];
      toast(res.message || "HLTB'de eşleşme bulunamadı; süreleri elle girebilirsin.", "info");
    }
  } catch (err) {
    toast("HLTB hatası: " + err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "HLTB'den Çek";
  }
}

function applyHltbMatch(m) {
  if (!m) return;
  advState.review.hltb = {
    ...advState.review.hltb,
    main_hours: Number(m.main_hours) || 0,
    main_extra_hours: Number(m.main_extra_hours) || 0,
    completionist_hours: Number(m.completionist_hours) || 0,
    game_name: m.game_name || "",
    hltb_id: Number(m.hltb_id) || 0,
    hltb_url: m.hltb_url || "",
    source: m.source || "HowLongToBeat",
  };
  renderHltbPane();
  updateAdvTabBadges();
}

/* -------------------- Tab 3: Sub-Ratings + Custom Criteria -------------------- */

function computeSubRatingStats() {
  const vals = [];
  for (const c of GAME_SUB_CRITERIA) {
    const v = Number(advState.review.sub_ratings?.[c.key]) || 0;
    if (v > 0) vals.push(v);
  }
  for (const cc of advState.review.custom_criteria || []) {
    const v = Number(cc.score) || 0;
    if (v > 0) vals.push(v);
  }
  const total = GAME_SUB_CRITERIA.length + (advState.review.custom_criteria || []).length;
  if (!vals.length) return { avg: 0, count: 0, total };
  const avg = Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10;
  return { avg, count: vals.length, total };
}

function updateSubAvgHeaderOnly() {
  const stats = computeSubRatingStats();
  const avgEl = $("#advSubAvgDisplay");
  if (avgEl) {
    avgEl.innerHTML = stats.count > 0
      ? `Alt Puan Ortalaması: <strong style="color:${scoreColor(stats.avg)}">★ ${formatNumber(stats.avg)} / 10</strong> <span style="color:var(--text-dim)">(${stats.count}/${stats.total} kriter)</span>`
      : `<span style="color:var(--text-muted)">Kriterleri puanladıkça ortalama burada canlı hesaplanır</span>`;
  }
  const applyBtn = $("#btnApplySubAvg");
  if (applyBtn) applyBtn.disabled = stats.count === 0;
}

function renderSubRatingsPane() {
  updateSubAvgHeaderOnly();
  const grid = $("#advSubRatingsGrid");
  if (!grid) return;

  const builtInHtml = GAME_SUB_CRITERIA.map((c) => {
    const val = Number(advState.review.sub_ratings?.[c.key]) || 0;
    const col = scoreColor(val);
    return `
      <div class="adv-sub-row">
        <div class="adv-sub-head">
          <span class="adv-sub-label">${c.icon} ${esc(c.label)}</span>
          <span class="adv-sub-val" style="color:${col}" data-sr-val="${c.key}">${val > 0 ? formatNumber(val) : "—"}</span>
        </div>
        <input type="range" class="range-input adv-sub-range" min="0" max="10" step="0.5" value="${val}" data-sr-key="${c.key}" />
      </div>`;
  }).join("");

  const customHtml = (advState.review.custom_criteria || []).map((cc) => {
    const val = Number(cc.score) || 0;
    const col = scoreColor(val);
    return `
      <div class="adv-sub-row is-custom">
        <div class="adv-sub-head">
          <span class="adv-sub-label">${iconHtml(cc.icon, "star")} ${esc(cc.label)}</span>
          <div style="display:flex;align-items:center;gap:6px">
            <span class="adv-sub-val" style="color:${col}" data-cc-val="${esc(cc.id)}">${val > 0 ? formatNumber(val) : "—"}</span>
            <button type="button" class="btn-ghost btn-xs" data-cc-del="${esc(cc.id)}" title="Özel kriteri sil"><i>close</i></button>
          </div>
        </div>
        <input type="range" class="range-input adv-sub-range" min="0" max="10" step="0.5" value="${val}" data-cc-key="${esc(cc.id)}" />
      </div>`;
  }).join("");

  grid.innerHTML = builtInHtml + customHtml;
}

function addCustomCriterionFromForm() {
  const label = ($("#advCustomCritLabel")?.value || "").trim();
  if (!label) {
    toast("Özel kriter adı yaz (ör. Co-op, Mod Desteği, Tekrar Oynanabilirlik).", "error");
    $("#advCustomCritLabel")?.focus();
    return;
  }
  const icon = ($("#advCustomCritIcon")?.value || "star").trim().slice(0, 32) || "star";
  advState.review.custom_criteria.push({
    id: `cc_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`,
    icon,
    label: label.slice(0, 50),
    score: 8.0,
  });
  $("#advCustomCritLabel").value = "";
  renderSubRatingsPane();
  updateAdvTabBadges();
  toast(`"${label}"özel kriteri eklendi`, "success");
}

/* -------------------- Tab 4: Boss / Mission / Region Highlights -------------------- */

function renderHighlightsPane() {
  const cur = getCurrentStructureMeta();
  const modeBar = $("#advStructureModes");
  if (modeBar) {
    modeBar.innerHTML = GAME_STRUCTURE_MODES.map((m) => `
      <button type="button" class="qt-chip ${m.id === cur.id ? "is-picked" : ""}" data-struct-mode="${m.id}">
        ${m.icon} ${esc(m.label)}
      </button>`).join("");
  }

  if ($("#advHlName")) $("#advHlName").placeholder = cur.placeholder;
  if ($("#advHlAttemptsWrap")) $("#advHlAttemptsWrap").style.display = cur.showAttempts ? "flex" : "none";
  const diffSel = $("#advHlDifficulty");
  if (diffSel) {
    const prev = diffSel.value;
    diffSel.innerHTML = cur.tags.map((t) =>
      `<option value="${esc(t)}">${t ? esc(t) : "— Zorluk / Etiket —"}</option>`
    ).join("");
    if (cur.tags.includes(prev)) diffSel.value = prev;
  }

  const favs = advState.review.highlights.filter((x) => x.favorite);
  const favShelf = $("#advHlFavShelf");
  if (favShelf) {
    if (favs.length) {
      favShelf.style.display = "flex";
      favShelf.innerHTML = `<span class="adv-fav-shelf-lbl"><i>trophy</i> En Sevdiklerim:</span>` +
        favs.map((f) => `<span class="adv-fav-pill">★ ${esc(f.name)}${f.rating > 0 ? ` (${formatNumber(f.rating)})` : ""}</span>`).join("");
    } else {
      favShelf.style.display = "none";
      favShelf.innerHTML = "";
    }
  }

  const listEl = $("#advHighlightsList");
  if (!listEl) return;
  if (!advState.review.highlights.length) {
    listEl.innerHTML = `<div class="drama-sub-empty">Henüz ${esc(cur.singular.toLowerCase())} yorumu eklemedin. Yukarıdan puan, zorluk/deneme ve yorumla ekleyebilirsin!</div>`;
    return;
  }

  listEl.innerHTML = advState.review.highlights.map((item) => {
    const col = scoreColor(item.rating);
    return `
      <div class="adv-item-card ${item.favorite ? "is-fav" : ""}">
        <div class="adv-item-head">
          <div class="adv-item-title-wrap">
            <button type="button" class="adv-star-btn ${item.favorite ? "lit" : ""}" data-hl-fav="${esc(item.id)}" title="En Sevdiğim">★</button>
            <strong>${esc(item.name)}</strong>
            ${item.rating > 0 ? `<span class="adv-mini-score" style="color:${col};border-color:${col}55">★ ${formatNumber(item.rating)}</span>` : ""}
            ${item.difficulty ? `<span class="adv-mini-tag">${esc(item.difficulty)}</span>` : ""}
            ${item.attempts > 0 ? `<span class="adv-mini-tag"><i>skull</i> ${item.attempts} deneme</span>` : ""}
          </div>
          <div class="adv-item-actions">
            <button type="button" class="btn-ghost btn-xs" data-hl-edit="${esc(item.id)}" title="Düzenle"><i>edit</i></button>
            <button type="button" class="btn-ghost btn-xs" data-hl-del="${esc(item.id)}" title="Sil">✕</button>
          </div>
        </div>
        ${item.comment ? `<div class="adv-item-comment">${esc(item.comment)}</div>` : ""}
      </div>`;
  }).join("");
}

function resetHighlightForm() {
  advState.editingHighlightId = null;
  if ($("#advHlName")) $("#advHlName").value = "";
  if ($("#advHlRating")) $("#advHlRating").value = "";
  if ($("#advHlDifficulty")) $("#advHlDifficulty").value = "";
  if ($("#advHlAttempts")) $("#advHlAttempts").value = "";
  if ($("#advHlFav")) $("#advHlFav").checked = false;
  if ($("#advHlComment")) $("#advHlComment").value = "";
  if ($("#btnAdvAddHighlight")) $("#btnAdvAddHighlight").textContent = "+ Ekle";
}

function saveHighlightFromForm() {
  const name = ($("#advHlName")?.value || "").trim();
  if (!name) {
    toast("Lütfen boss / bölüm / bölge adını yaz.", "error");
    $("#advHlName")?.focus();
    return;
  }
  const cur = getCurrentStructureMeta();
  const ratingVal = Math.max(0, Math.min(10, Math.round((parseFloat($("#advHlRating")?.value) || 0) * 10) / 10));
  const item = {
    id: advState.editingHighlightId || (`hl_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`),
    kind: cur.id,
    name,
    rating: ratingVal,
    difficulty: ($("#advHlDifficulty")?.value || "").trim(),
    attempts: cur.showAttempts ? Math.max(0, parseInt($("#advHlAttempts")?.value || "0", 10) || 0) : 0,
    favorite: Boolean($("#advHlFav")?.checked),
    comment: ($("#advHlComment")?.value || "").trim(),
  };

  if (advState.editingHighlightId) {
    const idx = advState.review.highlights.findIndex((x) => x.id === advState.editingHighlightId);
    if (idx >= 0) advState.review.highlights[idx] = item;
  } else {
    advState.review.highlights.push(item);
  }
  resetHighlightForm();
  renderHighlightsPane();
  updateAdvTabBadges();
}

/* -------------------- Tab 5: Game Soundtracks (OST) -------------------- */

function renderSoundtracksPane() {
  const listEl = $("#advSoundtracksList");
  if (!listEl) return;
  if (!advState.review.soundtracks.length) {
    listEl.innerHTML = `<div class="drama-sub-empty">Henüz favori oyun müziği (OST) eklemedin. Şarkı adını yaz veya YouTube linkini yapıştırıp tek tıkla başlığı çek!</div>`;
    return;
  }

  listEl.innerHTML = advState.review.soundtracks.map((tr) => `
    <div class="adv-item-card adv-ost-card ${tr.favorite ? "is-fav" : ""}">
      <div class="adv-item-head">
        <div class="adv-item-title-wrap">
          <button type="button" class="adv-star-btn ${tr.favorite ? "lit" : ""}" data-ost-fav="${esc(tr.id)}" title="Favori OST">★</button>
          <span class="adv-ost-icon"><i>music_note</i></span>
          <strong>${esc(tr.title)}</strong>
        </div>
        <div class="adv-item-actions">
          ${tr.url ? `<button type="button" class="btn-secondary btn-xs" data-ost-open="${esc(tr.url)}" title="${esc(tr.url)}"><i>play_arrow</i> Dinle ↗</button>` : ""}
          <button type="button" class="btn-ghost btn-xs" data-ost-edit="${esc(tr.id)}" title="Düzenle"><i>edit</i></button>
          <button type="button" class="btn-ghost btn-xs" data-ost-del="${esc(tr.id)}" title="Sil">✕</button>
        </div>
      </div>
      ${tr.note ? `<div class="adv-item-comment">${esc(tr.note)}</div>` : ""}
    </div>`).join("");
}

function resetOstForm() {
  advState.editingOstId = null;
  if ($("#advOstTitle")) $("#advOstTitle").value = "";
  if ($("#advOstUrl")) $("#advOstUrl").value = "";
  if ($("#advOstNote")) $("#advOstNote").value = "";
  if ($("#advOstFav")) $("#advOstFav").checked = true;
  if ($("#btnAdvAddOst")) $("#btnAdvAddOst").textContent = "+ Müzik Ekle";
}

function saveOstFromForm() {
  const title = ($("#advOstTitle")?.value || "").trim();
  const url = ($("#advOstUrl")?.value || "").trim();
  if (!title) {
    toast("Lütfen müzik / OST adını yaz.", "error");
    $("#advOstTitle")?.focus();
    return;
  }
  if (url && !/^https?:\/\//i.test(url)) {
    toast("Müzik linki http:// veya https:// ile başlamalı.", "error");
    return;
  }
  const item = {
    id: advState.editingOstId || (`ost_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`),
    title,
    kind: "ost",
    url,
    note: ($("#advOstNote")?.value || "").trim(),
    favorite: Boolean($("#advOstFav")?.checked),
  };
  if (advState.editingOstId) {
    const idx = advState.review.soundtracks.findIndex((x) => x.id === advState.editingOstId);
    if (idx >= 0) advState.review.soundtracks[idx] = item;
  } else {
    advState.review.soundtracks.push(item);
  }
  resetOstForm();
  renderSoundtracksPane();
  updateAdvTabBadges();
}

async function resolveYoutubeTitleForOst() {
  const url = ($("#advOstUrl")?.value || "").trim();
  if (!url) {
    toast("Önce bir YouTube linki yapıştır.", "error");
    return;
  }
  const btn = $("#btnAdvOstYtFetch");
  btn.disabled = true;
  btn.textContent = "";
  try {
    const res = await api("/api/youtube/resolve", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
    if (res.title) $("#advOstTitle").value = res.title;
    if (res.source_url) $("#advOstUrl").value = res.source_url;
    toast("YouTube müzik başlığı çekildi", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Ad Çek";
  }
}

/* -------------------- One-Click High-DPI Game Review Card (PNG) -------------------- */

async function exportGameReviewCardPng() {
  const title = ($("#fTitle")?.value || "").trim() || "Oyun İncelemem";
  const coverUrl = ($("#fCoverUrl")?.value || "").trim();
  const platform = ($("#fPlatform")?.value || "").trim();
  const genres = parseTagsList($("#fTags")?.value || "").slice(0, 4);
  const mainRating = parseFloat($("#fRating")?.value) || 0;
  const myHours = parseFloat($("#fProgCurrent")?.value) || 0;
  const review = collectAdvancedReviewPayload();
  const hTarget = getSelectedHltbTargetHours();
  const verdict = computeHltbVerdict(myHours, hTarget.hours, hTarget.label);
  const prof = review.play_profile || {};

  // Build active sub-rating bars (built-in + custom)
  const bars = [];
  for (const c of GAME_SUB_CRITERIA) {
    const v = Number(review.sub_ratings?.[c.key]) || 0;
    if (v > 0) bars.push({ label: c.label, score: v });
  }
  for (const cc of review.custom_criteria || []) {
    if ((Number(cc.score) || 0) > 0) bars.push({ label: cc.label, score: Number(cc.score) });
  }

  const favHighlights = (review.highlights || []).filter((x) => x.favorite).slice(0, 3);
  const shownHighlights = favHighlights.length ? favHighlights : (review.highlights || []).slice(0, 2);
  const favOsts = (review.soundtracks || []).filter((x) => x.favorite).slice(0, 3);
  const shownOsts = favOsts.length ? favOsts : (review.soundtracks || []).slice(0, 2);

  const btn = $("#btnExportGameReviewPng");
  if (btn) { btn.disabled = true; btn.textContent = "Hazırlanıyor..."; }

  try {
    const coverImg = coverUrl ? await loadImageForCanvas(resolveCoverSrc(coverUrl)) : null;
    const W = 1200;
    const PAD = 40;
    const barRows = Math.ceil(bars.length / 2);
    const barsH = bars.length ? 46 + barRows * 46 : 0;
    const hltbH = hTarget.hours > 0 ? 104 : 0;
    const extraH = (shownHighlights.length || shownOsts.length) ? 148 : 0;
    const H = PAD + 250 + (hltbH ? hltbH + 18 : 0) + (barsH ? barsH + 18 : 0) + (extraH ? extraH + 18 : 0) + 46 + PAD;

    const scale = 2;
    const canvas = document.createElement("canvas");
    canvas.width = W * scale;
    canvas.height = H * scale;
    const ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);

    // Background
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, "#070b14");
    bg.addColorStop(0.55, "#10192d");
    bg.addColorStop(1, "#161129");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Top gradient bar
    const tb = ctx.createLinearGradient(0, 0, W, 0);
    tb.addColorStop(0, "#38bdf8");
    tb.addColorStop(0.5, "#a855f7");
    tb.addColorStop(1, "#f59e0b");
    ctx.fillStyle = tb;
    ctx.fillRect(0, 0, W, 6);

    let y = PAD;
    // Hero box
    drawRoundedRect(ctx, PAD, y, W - PAD * 2, 234, 16);
    ctx.fillStyle = "rgba(18, 27, 46, 0.9)";
    ctx.fill();
    ctx.strokeStyle = "rgba(56, 189, 248, 0.3)";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // Cover poster (vertical 2:3)
    const cw = 136, ch = 198, cx = PAD + 18, cy = y + 18;
    ctx.save();
    drawRoundedRect(ctx, cx, cy, cw, ch, 10);
    ctx.clip();
    if (coverImg) {
      const r = Math.max(cw / coverImg.width, ch / coverImg.height);
      const dw = coverImg.width * r, dh = coverImg.height * r;
      ctx.drawImage(coverImg, cx + (cw - dw) / 2, cy + (ch - dh) / 2, dw, dh);
    } else {
      const cg = ctx.createLinearGradient(cx, cy, cx + cw, cy + ch);
      cg.addColorStop(0, "#0284c7");
      cg.addColorStop(1, "#312e81");
      ctx.fillStyle = cg;
      ctx.fillRect(cx, cy, cw, ch);
      ctx.fillStyle = "#fff";
      ctx.font = "700 40px 'Segoe UI Emoji', sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("", cx + cw / 2, cy + ch / 2);
      ctx.textAlign = "left";
    }
    ctx.restore();

    // Title, score & metadata
    const tx = cx + cw + 24;
    ctx.textBaseline = "top";
    ctx.fillStyle = "#38bdf8";
    ctx.font = "800 13px 'Segoe UI', sans-serif";
    ctx.fillText("OYUN İNCELEME KARTI", tx, cy + 2);

    ctx.fillStyle = "#f8fafc";
    ctx.font = "900 30px 'Segoe UI', sans-serif";
    const tShow = title.length > 44 ? title.slice(0, 42) + "…" : title;
    ctx.fillText(tShow, tx, cy + 26);

    const metaBits = [];
    if (platform) metaBits.push(` ${platform}`);
    if (myHours > 0) metaBits.push(` ${formatNumber(myHours)} saat`);
    if (prof.difficulty) metaBits.push(` ${prof.difficulty}`);
    if (prof.completion_type) metaBits.push(` ${prof.completion_type}`);
    if (prof.dlc_included) metaBits.push("DLC Dahil");
    ctx.fillStyle = "#cbd5e1";
    ctx.font = "600 14px 'Segoe UI', sans-serif";
    ctx.fillText(metaBits.join("   ·   ") || "Kişisel Oyun İncelemesi", tx, cy + 72);

    if (genres.length) {
      let gx = tx;
      ctx.font = "700 12px 'Segoe UI', sans-serif";
      for (const g of genres) {
        const gw = ctx.measureText(g).width + 20;
        drawRoundedRect(ctx, gx, cy + 104, gw, 26, 13);
        ctx.fillStyle = "rgba(148, 163, 184, 0.16)";
        ctx.fill();
        ctx.fillStyle = "#e2e8f0";
        ctx.fillText(g, gx + 10, cy + 111);
        gx += gw + 8;
      }
    }

    const noteTxt = ($("#fNotes")?.value || "").trim();
    if (noteTxt) {
      ctx.fillStyle = "#94a3b8";
      ctx.font = "italic 13.5px 'Segoe UI', sans-serif";
      const snippet = noteTxt.replace(/\s+/g, " ").slice(0, 110) + (noteTxt.length > 110 ? "…" : "");
      ctx.fillText(`“${snippet}”`, tx, cy + 148);
    }

    // Score Circle / Pill on top-right
    if (mainRating > 0) {
      const bx = W - PAD - 122, by = cy + 6;
      drawRoundedRect(ctx, bx, by, 102, 74, 14);
      ctx.fillStyle = "rgba(250, 204, 21, 0.14)";
      ctx.fill();
      ctx.strokeStyle = "rgba(250, 204, 21, 0.65)";
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.textAlign = "center";
      ctx.fillStyle = "#fde047";
      ctx.font = "900 32px 'Segoe UI', sans-serif";
      ctx.fillText(formatNumber(mainRating), bx + 51, by + 12);
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "700 11.5px 'Segoe UI', sans-serif";
      ctx.fillText("/ 10 PUAN", bx + 51, by + 50);
      ctx.textAlign = "left";
    }

    y += 250;

    // HLTB Comparison Strip
    if (hltbH > 0) {
      drawRoundedRect(ctx, PAD, y, W - PAD * 2, hltbH, 14);
      ctx.fillStyle = "rgba(15, 23, 42, 0.85)";
      ctx.fill();
      ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
      ctx.lineWidth = 1;
      ctx.stroke();

      ctx.fillStyle = "#f8fafc";
      ctx.font = "800 14px 'Segoe UI', sans-serif";
      ctx.fillText(`HOWLONGTOBEAT KIYASLAMASI (${hTarget.label})`, PAD + 18, y + 14);

      const maxH = Math.max(myHours, hTarget.hours, 1);
      const trackX = PAD + 190, trackW = W - PAD * 2 - 280;
      // Mine
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "600 12.5px 'Segoe UI', sans-serif";
      ctx.fillText("Senin Süren", PAD + 18, y + 40);
      drawRoundedRect(ctx, trackX, y + 43, trackW, 10, 5);
      ctx.fillStyle = "rgba(148,163,184,0.16)";
      ctx.fill();
      drawRoundedRect(ctx, trackX, y + 43, Math.max(10, trackW * (myHours / maxH)), 10, 5);
      ctx.fillStyle = "#38bdf8";
      ctx.fill();
      ctx.fillStyle = "#f8fafc";
      ctx.font = "700 12.5px 'Segoe UI', sans-serif";
      ctx.fillText(`${formatNumber(myHours)} sa`, trackX + trackW + 12, y + 40);

      // Avg
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "600 12.5px 'Segoe UI', sans-serif";
      ctx.fillText("Oyuncu Ort.", PAD + 18, y + 64);
      drawRoundedRect(ctx, trackX, y + 67, trackW, 10, 5);
      ctx.fillStyle = "rgba(148,163,184,0.16)";
      ctx.fill();
      drawRoundedRect(ctx, trackX, y + 67, Math.max(10, trackW * (hTarget.hours / maxH)), 10, 5);
      ctx.fillStyle = "#f59e0b";
      ctx.fill();
      ctx.fillStyle = "#f8fafc";
      ctx.font = "700 12.5px 'Segoe UI', sans-serif";
      ctx.fillText(`${formatNumber(hTarget.hours)} sa`, trackX + trackW + 12, y + 64);

      if (verdict) {
        ctx.fillStyle = "#34d399";
        ctx.font = "700 12.5px 'Segoe UI', sans-serif";
        ctx.textAlign = "right";
        ctx.fillText(verdict.short, W - PAD - 18, y + 14);
        ctx.textAlign = "left";
      }
      y += hltbH + 18;
    }

    // Sub-Ratings Bars (2 columns)
    if (barsH > 0) {
      drawRoundedRect(ctx, PAD, y, W - PAD * 2, barsH, 14);
      ctx.fillStyle = "rgba(15, 23, 42, 0.85)";
      ctx.fill();
      ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
      ctx.lineWidth = 1;
      ctx.stroke();

      const srStats = computeSubRatingStats();
      ctx.fillStyle = "#f8fafc";
      ctx.font = "800 14px 'Segoe UI', sans-serif";
      ctx.fillText(`ALT PUAN DAĞILIMI (Ort: ★ ${formatNumber(srStats.avg)})`, PAD + 18, y + 14);

      const colW = (W - PAD * 2 - 56) / 2;
      bars.forEach((b, idx) => {
        const col = idx % 2;
        const row = Math.floor(idx / 2);
        const bx = PAD + 18 + col * (colW + 20);
        const by = y + 46 + row * 46;
        const color = scoreColor(b.score);

        ctx.fillStyle = "#e2e8f0";
        ctx.font = "600 12.5px 'Segoe UI', sans-serif";
        ctx.fillText(b.label, bx, by);
        ctx.fillStyle = color;
        ctx.font = "800 13px 'Segoe UI', sans-serif";
        ctx.textAlign = "right";
        ctx.fillText(formatNumber(b.score), bx + colW, by);
        ctx.textAlign = "left";

        drawRoundedRect(ctx, bx, by + 20, colW, 9, 4);
        ctx.fillStyle = "rgba(148,163,184,0.16)";
        ctx.fill();
        drawRoundedRect(ctx, bx, by + 20, Math.max(8, colW * (b.score / 10)), 9, 4);
        ctx.fillStyle = color;
        ctx.fill();
      });
      y += barsH + 18;
    }

    // Bottom 2 Columns: Favorite Bosses/Levels + Favorite Soundtracks
    if (extraH > 0) {
      const halfW = (W - PAD * 2 - 16) / 2;
      // Left: Highlights
      drawRoundedRect(ctx, PAD, y, halfW, extraH, 14);
      ctx.fillStyle = "rgba(15, 23, 42, 0.85)";
      ctx.fill();
      ctx.strokeStyle = "rgba(250, 204, 21, 0.25)";
      ctx.stroke();

      ctx.fillStyle = "#fde047";
      ctx.font = "800 13.5px 'Segoe UI', sans-serif";
      ctx.fillText("ÖNE ÇIKAN BOSS / BÖLÜMLER", PAD + 16, y + 14);
      shownHighlights.forEach((hl, i) => {
        const hy = y + 44 + i * 32;
        ctx.fillStyle = "#f8fafc";
        ctx.font = "700 13px 'Segoe UI', sans-serif";
        const txt = `${hl.favorite ? "★ " : "• "}${hl.name}${hl.rating > 0 ? `  (★ ${formatNumber(hl.rating)})` : ""}${hl.attempts > 0 ? ` · ${hl.attempts} deneme` : ""}`;
        ctx.fillText(txt.length > 52 ? txt.slice(0, 50) + "…" : txt, PAD + 16, hy);
      });
      if (!shownHighlights.length) {
        ctx.fillStyle = "#64748b";
        ctx.font = "400 12.5px 'Segoe UI', sans-serif";
        ctx.fillText("Henüz eklenmedi", PAD + 16, y + 48);
      }

      // Right: Soundtracks
      const rx = PAD + halfW + 16;
      drawRoundedRect(ctx, rx, y, halfW, extraH, 14);
      ctx.fillStyle = "rgba(15, 23, 42, 0.85)";
      ctx.fill();
      ctx.strokeStyle = "rgba(168, 85, 247, 0.3)";
      ctx.stroke();

      ctx.fillStyle = "#d8b4fe";
      ctx.font = "800 13.5px 'Segoe UI', sans-serif";
      ctx.fillText("EN SEVDİĞİM MÜZİKLER (OST)", rx + 16, y + 14);
      shownOsts.forEach((tr, i) => {
        const oy = y + 44 + i * 32;
        ctx.fillStyle = "#f8fafc";
        ctx.font = "700 13px 'Segoe UI', sans-serif";
        const txt = `${tr.favorite ?"★ " : " "}${tr.title}`;
        ctx.fillText(txt.length > 52 ? txt.slice(0, 50) + "…" : txt, rx + 16, oy);
      });
      if (!shownOsts.length) {
        ctx.fillStyle = "#64748b";
        ctx.font = "400 12.5px 'Segoe UI', sans-serif";
        ctx.fillText("Henüz eklenmedi", rx + 16, y + 48);
      }
    }

    // Footer
    ctx.fillStyle = "#64748b";
    ctx.font = "600 13px 'Segoe UI', sans-serif";
    ctx.fillText(`Medya Günlüğü · Gelişmiş Oyun İncelemesi · ${formatDateTR(todayStr())}`, PAD, H - PAD - 10);

    const a = document.createElement("a");
    const slug = title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "oyun";
    a.download = `inceleme-${slug}.png`;
    a.href = canvas.toDataURL("image/png");
    a.click();
    toast("Oyun inceleme kartı PNG olarak indirildi", "success");
  } catch (err) {
    toast("PNG oluşturulamadı: " + err.message, "error");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "İnceleme Kartı (PNG)"; }
  }
}

/* -------------------- Event Bindings -------------------- */

export function bindAdvancedReviewEvents(onApplyMainRating) {
  // Basic / Advanced Mode Switcher (Games only)
  $("#entryModeSwitch")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-entry-mode]");
    if (!btn || advState.category !== "game") return;
    advState.mode = btn.dataset.entryMode === "advanced" ? "advanced" : "basic";
    try { localStorage.setItem(MODE_STORAGE_KEY, advState.mode); } catch { /* ignore */ }
    applyVisualMode(advState.mode);
    if (advState.mode === "advanced") renderAdvancedReviewAll();
  });

  // Top Single-Screen Tabs
  $("#advReviewTabs")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-adv-tab]");
    if (btn) setActiveAdvTab(btn.dataset.advTab);
  });

  // PNG Game Review Card Export
  $("#btnExportGameReviewPng")?.addEventListener("click", exportGameReviewCardPng);

  // Tab 2: HLTB & Play Profile
  $("#btnFetchHltb")?.addEventListener("click", fetchHltbForModal);
  $("#btnOpenHltbSite")?.addEventListener("click", () => {
    const url = advState.review.hltb.hltb_url
      || `https://howlongtobeat.com/?q=${encodeURIComponent($("#fTitle").value.trim())}`;
    openExternalUrlRaw(url);
  });
  $("#btnApplyHltbTotal")?.addEventListener("click", () => {
    const target = getSelectedHltbTargetHours();
    if (!target.hours) {
      toast("Aktarılacak HLTB süresi henüz yok.", "info");
      return;
    }
    $("#fProgTotal").value = target.hours;
    toast(`Toplam süre ${formatNumber(target.hours)} saat olarak ayarlandı`, "success");
  });

  for (const [sel, field] of [
    ["#hltbMainInput", "main_hours"],
    ["#hltbExtraInput", "main_extra_hours"],
    ["#hltbCompInput", "completionist_hours"],
  ]) {
    $(sel)?.addEventListener("input", (ev) => {
      advState.review.hltb[field] = Math.max(0, parseFloat(ev.target.value) || 0);
      renderHltbComparisonCard();
      updateAdvTabBadges();
    });
  }

  for (const [sel, field, isCheck] of [
    ["#advProfDifficulty", "difficulty", false],
    ["#advProfCompletion", "completion_type", false],
    ["#advProfDlc", "dlc_included", true],
    ["#advProfDlcNote", "dlc_note", false],
  ]) {
    $(sel)?.addEventListener(isCheck ? "change" : "input", (ev) => {
      advState.review.play_profile[field] = isCheck ? ev.target.checked : ev.target.value;
      updateAdvTabBadges();
    });
  }

  $("#hltbPlaystylePills")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-hltb-style]");
    if (!btn) return;
    advState.review.hltb.playstyle = btn.dataset.hltbStyle;
    renderHltbPane();
  });

  $("#hltbMatchesBar")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-hltb-pick]");
    if (!btn) return;
    const m = advState.hltbMatches[Number(btn.dataset.hltbPick)];
    if (m) applyHltbMatch(m);
  });

  // Tab 3: Sub-Ratings & Custom Criteria
  $("#advSubRatingsGrid")?.addEventListener("input", (ev) => {
    const srInp = ev.target.closest("[data-sr-key]");
    if (srInp) {
      const key = srInp.dataset.srKey;
      const val = parseFloat(srInp.value) || 0;
      if (val > 0) advState.review.sub_ratings[key] = val;
      else delete advState.review.sub_ratings[key];
      const valEl = $(`[data-sr-val="${key}"]`);
      if (valEl) { valEl.textContent = val > 0 ? formatNumber(val) : "—"; valEl.style.color = scoreColor(val); }
      updateSubAvgHeaderOnly();
      updateAdvTabBadges();
      return;
    }
    const ccInp = ev.target.closest("[data-cc-key]");
    if (ccInp) {
      const cid = ccInp.dataset.ccKey;
      const val = parseFloat(ccInp.value) || 0;
      const found = advState.review.custom_criteria.find((x) => x.id === cid);
      if (found) found.score = val;
      const valEl = $(`[data-cc-val="${cid}"]`);
      if (valEl) { valEl.textContent = val > 0 ? formatNumber(val) : "—"; valEl.style.color = scoreColor(val); }
      updateSubAvgHeaderOnly();
      updateAdvTabBadges();
    }
  });

  $("#advSubRatingsGrid")?.addEventListener("click", (ev) => {
    const delBtn = ev.target.closest("[data-cc-del]");
    if (!delBtn) return;
    advState.review.custom_criteria = advState.review.custom_criteria.filter((x) => x.id !== delBtn.dataset.ccDel);
    renderSubRatingsPane();
    updateAdvTabBadges();
  });

  $("#btnAddCustomCriterion")?.addEventListener("click", addCustomCriterionFromForm);
  $("#advCustomCritLabel")?.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") { ev.preventDefault(); addCustomCriterionFromForm(); }
  });

  $("#btnApplySubAvg")?.addEventListener("click", () => {
    const stats = computeSubRatingStats();
    if (!stats.count) return;
    const snapped = Math.round(stats.avg * 2) / 2;
    if (typeof onApplyMainRating === "function") onApplyMainRating(snapped);
    toast(`Alt puan ortalaması (★ ${formatNumber(snapped)}) ana puana uygulandı`, "success");
  });

  $("#btnClearSubRatings")?.addEventListener("click", () => {
    advState.review.sub_ratings = {};
    advState.review.custom_criteria = [];
    renderSubRatingsPane();
    updateAdvTabBadges();
  });

  // Tab 4: Boss / Mission / Region Highlights
  $("#advStructureModes")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-struct-mode]");
    if (!btn) return;
    advState.review.structure_mode = btn.dataset.structMode;
    renderHighlightsPane();
  });
  $("#btnAdvAddHighlight")?.addEventListener("click", saveHighlightFromForm);

  $("#advHighlightsList")?.addEventListener("click", (ev) => {
    const favBtn = ev.target.closest("[data-hl-fav]");
    if (favBtn) {
      const it = advState.review.highlights.find((x) => x.id === favBtn.dataset.hlFav);
      if (it) { it.favorite = !it.favorite; renderHighlightsPane(); renderLeftSummaryCard(); }
      return;
    }
    const editBtn = ev.target.closest("[data-hl-edit]");
    if (editBtn) {
      const it = advState.review.highlights.find((x) => x.id === editBtn.dataset.hlEdit);
      if (!it) return;
      advState.editingHighlightId = it.id;
      $("#advHlName").value = it.name || "";
      $("#advHlRating").value = it.rating > 0 ? it.rating : "";
      $("#advHlDifficulty").value = it.difficulty || "";
      $("#advHlAttempts").value = it.attempts > 0 ? it.attempts : "";
      $("#advHlFav").checked = Boolean(it.favorite);
      $("#advHlComment").value = it.comment || "";
      $("#btnAdvAddHighlight").textContent = "Güncelle";
      $("#advHlName").focus();
      return;
    }
    const delBtn = ev.target.closest("[data-hl-del]");
    if (delBtn) {
      const id = delBtn.dataset.hlDel;
      advState.review.highlights = advState.review.highlights.filter((x) => x.id !== id);
      if (advState.editingHighlightId === id) resetHighlightForm();
      renderHighlightsPane();
      updateAdvTabBadges();
    }
  });

  // Tab 5: Soundtracks (OST)
  $("#btnAdvOstYtFetch")?.addEventListener("click", resolveYoutubeTitleForOst);
  $("#btnAdvAddOst")?.addEventListener("click", saveOstFromForm);

  $("#advSoundtracksList")?.addEventListener("click", (ev) => {
    const openBtn = ev.target.closest("[data-ost-open]");
    if (openBtn) { openExternalUrlRaw(openBtn.dataset.ostOpen); return; }
    const favBtn = ev.target.closest("[data-ost-fav]");
    if (favBtn) {
      const tr = advState.review.soundtracks.find((x) => x.id === favBtn.dataset.ostFav);
      if (tr) { tr.favorite = !tr.favorite; renderSoundtracksPane(); renderLeftSummaryCard(); }
      return;
    }
    const editBtn = ev.target.closest("[data-ost-edit]");
    if (editBtn) {
      const tr = advState.review.soundtracks.find((x) => x.id === editBtn.dataset.ostEdit);
      if (!tr) return;
      advState.editingOstId = tr.id;
      $("#advOstTitle").value = tr.title || "";
      $("#advOstUrl").value = tr.url || "";
      $("#advOstNote").value = tr.note || "";
      $("#advOstFav").checked = Boolean(tr.favorite);
      $("#btnAdvAddOst").textContent = "Güncelle";
      $("#advOstTitle").focus();
      return;
    }
    const delBtn = ev.target.closest("[data-ost-del]");
    if (delBtn) {
      const id = delBtn.dataset.ostDel;
      advState.review.soundtracks = advState.review.soundtracks.filter((x) => x.id !== id);
      if (advState.editingOstId === id) resetOstForm();
      renderSoundtracksPane();
      updateAdvTabBadges();
    }
  });
}
