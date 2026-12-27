/* ============================================================
   Medya Günlüğü — Desktop Widget Logic (WebView2 + Fallback)
   ============================================================ */

(() => {
  "use strict";

  const CATEGORIES = {
    game:   { label: "Oyunlar",  singular: "Oyun",  icon: "<i>stadia_controller</i>", color: "#38bdf8", grad: ["#0284c7", "#312e81"] },
    movie:  { label: "Filmler",  singular: "Film",  icon: "<i>movie</i>",             color: "#f43f5e", grad: ["#e11d48", "#4c1d95"] },
    series: { label: "Diziler",  singular: "Dizi",  icon: "<i>tv</i>",                color: "#a855f7", grad: ["#9333ea", "#1e3a8a"] },
    anime:  { label: "Animeler", singular: "Anime", icon: "<i>auto_awesome</i>",      color: "#ec4899", grad: ["#db2777", "#3b0764"] },
    manga:  { label: "Mangalar", singular: "Manga", icon: "<i>comic_bubble</i>",      color: "#f59e0b", grad: ["#d97706", "#7c2d12"] },
    book:   { label: "Kitaplar", singular: "Kitap", icon: "<i>book_2</i>",            color: "#10b981", grad: ["#059669", "#064e3b"] },
  };

  const PRIORITY_META = {
    high:   { label: "Çok Beklenen",   icon: "<i>local_fire_department</i>", rank: 3 },
    medium: { label: "İlgimi Çekiyor", icon: "<i>star</i>",                  rank: 2 },
    low:    { label: "Belki",          icon: "<i>visibility</i>",            rank: 1 },
  };
  const getPrio = (p) => PRIORITY_META[p] || PRIORITY_META.medium;

  const MONTHS_TR = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"];
  const FULL_MONTHS_TR = [
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
  ];
  const EVENT_TYPE_LABEL = {
    release: "<i>rocket_launch</i> Çıkış",
    reminder: "<i>notifications</i> Hatırlatıcı",
    custom: "<i>push_pin</i> Plan",
    planned: "<i>push_pin</i> Backlog",
    episode_air: "<i>tv</i> Bölüm",
  };

  const nowInit = new Date();
  const state = {
    entries: [],
    calData: null,
    calYear: nowInit.getFullYear(),
    calMonth: nowInit.getMonth(),
    selectedDate: `${nowInit.getFullYear()}-${String(nowInit.getMonth() + 1).padStart(2, "0")}-${String(nowInit.getDate()).padStart(2, "0")}`,
    searchEngines: {},
    config: {
      default_tab: "progress",
      categories: ["game", "movie", "series", "anime", "manga", "book"],
      density: "poster",
      always_on_top: false,
      locked: false,
      opacity: 0.96,
      max_items: 12,
      show_search_btn: true,
      show_progress_bar: true,
      hide_tabs: false,
      releases_scope: "month",
      releases_hype_only: false,
      auto_refresh_sec: 10,
    },
    activeTab: "progress",
    activeCat: "all",
    nativeBridge: null,
    refreshTimer: null,
    toastTimer: null,
    saveTimer: null,
  };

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
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function isoDate(y, m, d) {
    return `${String(y).padStart(4, "0")}-${String(m + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
  }

  function formatDateTR(iso) {
    if (!iso) return "";
    const parts = String(iso).split("-");
    if (parts.length !== 3) return iso;
    const mIdx = parseInt(parts[1], 10) - 1;
    return `${parseInt(parts[2], 10)} ${MONTHS_TR[mIdx] || parts[1]} ${parts[0]}`;
  }

  function daysBetweenToday(iso) {
    if (!iso) return 0;
    const t = new Date(todayStr() + "T00:00:00");
    const target = new Date(iso + "T00:00:00");
    if (isNaN(target)) return 0;
    return Math.round((target - t) / 86400000);
  }

  function activityLevel(count) {
    if (!count || count <= 0) return 0;
    if (count === 1) return 1;
    if (count === 2) return 2;
    if (count === 3) return 3;
    return 4;
  }

  function formatNumber(n) {
    const num = Number(n) || 0;
    return Number.isInteger(num) ? String(num) : num.toFixed(1).replace(/\.0$/, "");
  }

  function resolveCover(url) {
    if (!url) return "";
    if (url.startsWith("/api/") || url.startsWith("data:")) return url;
    return `/api/image-proxy?url=${encodeURIComponent(url)}`;
  }

  window.__wPosterLoad = (img) => {
    if (!img) return;
    img.style.display = "";
    img.style.opacity = "";
    img.style.position = "";
    const fb = img.nextElementSibling;
    if (fb && fb.classList.contains("w-gen-poster")) fb.style.display = "none";
  };

  window.__wPosterErr = (img) => {
    if (!img) return;
    const step = Number(img.dataset.errStep || "0");
    const raw = img.dataset.rawCover || "";
    const fb = img.nextElementSibling && img.nextElementSibling.classList.contains("w-gen-poster")
      ? img.nextElementSibling
      : null;
    if (step === 0 && raw) {
      img.dataset.errStep = "1";
      img.loading = "eager";
      if (fb) {
        img.style.opacity = "0";
        img.style.position = "absolute";
        fb.style.display = "flex";
      }
      setTimeout(() => {
        if (!img.isConnected) return;
        const base = resolveCover(raw);
        const sep = base.includes("?") ? "&" : "?";
        img.src = `${base}${sep}_r=1`;
      }, 500 + Math.floor(Math.random() * 700));
      return;
    }
    if (step === 1 && /^https?:\/\//i.test(raw)) {
      img.dataset.errStep = "2";
      img.loading = "eager";
      img.referrerPolicy = "no-referrer";
      img.src = raw;
      return;
    }
    img.dataset.errStep = "3";
    img.style.opacity = "";
    img.style.position = "";
    img.style.display = "none";
    if (fb) fb.style.display = "flex";
  };

  function buildSearchUrl(template, query) {
    const enc = encodeURIComponent(String(query || "").trim());
    return /%s/i.test(template) ? template.replace(/%s/gi, enc) : template + enc;
  }

  function showToast(msg) {
    const el = $("#wToast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => el.classList.remove("show"), 2000);
  }

  async function api(url, opts = {}) {
    const csrf = document.querySelector('meta[name="medya-csrf"]')?.getAttribute("content") || "";
    const baseHeaders = { "Content-Type": "application/json" };
    if (csrf) baseHeaders["X-Medya-Token"] = csrf;
    const res = await fetch(url, {
      ...opts,
      headers: { ...baseHeaders, ...(opts.headers || {}) },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function getBridge() {
    return window.pywebview?.api || null;
  }

  /* -------------------- Data & Sync -------------------- */

  async function loadAllData(silent = false) {
    try {
      const [entriesRes, calRes] = await Promise.all([
        api("/api/entries"),
        api(`/api/calendar?year=${state.calYear}`).catch(() => null),
      ]);
      state.entries = entriesRes.entries || [];
      if (calRes) state.calData = calRes;
      try {
        const seRes = await api("/api/settings/search-engines");
        state.searchEngines = seRes.search_engines || {};
      } catch {
        // search engines optional
      }
      renderWidget();
      const now = new Date();
      const hh = String(now.getHours()).padStart(2, "0");
      const mm = String(now.getMinutes()).padStart(2, "0");
      $("#wFooterStatus").textContent = `Güncel · ${hh}:${mm}`;
    } catch (err) {
      $("#wSubCounter").textContent = "Bağlantı hatası";
      $("#wBody").innerHTML = `<div class="w-empty"><div class="w-empty-icon"><i>warning</i></div><strong>Veriler yüklenemedi</strong><span style="font-size:11.5px">${esc(err.message)}</span></div>`;
      if (!silent) showToast("Bağlantı hatası");
    }
  }

  async function ensureCalendarYearLoaded() {
    if (state.calData && Number(state.calData.year) === state.calYear) {
      renderWidget();
      return;
    }
    try {
      state.calData = await api(`/api/calendar?year=${state.calYear}`);
    } catch {
      // keep previous if failed
    }
    renderWidget();
  }

  async function loadConfig() {
    try {
      const res = await api("/api/settings/widget");
      if (res.config) {
        state.config = { ...state.config, ...res.config };
      }
      state.activeTab = state.config.default_tab || "progress";
    } catch {
      // use defaults
    }
    syncConfigControls();
  }

  function saveConfigDebounced() {
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(async () => {
      try {
        await api("/api/settings/widget", {
          method: "PUT",
          body: JSON.stringify({ config: state.config }),
        });
      } catch {
        // ignore transient errors
      }
    }, 280);
  }

  /* -------------------- Native Bridge Controls -------------------- */

  function applyLockState() {
    const locked = Boolean(state.config.locked);
    const hdr = $("#wHeader");
    hdr.classList.toggle("pywebview-drag-region", !locked);
    hdr.classList.toggle("is-locked", locked);
    $("#btnLockPos").textContent = locked ?"" : "";
    $("#btnLockPos").classList.toggle("active-warn", locked);
    $("#btnLockPos").title = locked ? "Konum Kilitli (Kilidi Aç)" : "Konumu Kilitle";
    $("#wLockBadge").style.display = locked ? "inline" : "none";
  }

  function applyPinState() {
    const pinned = Boolean(state.config.always_on_top);
    $("#btnPinTop").classList.toggle("active", pinned);
    $("#btnPinTop").title = pinned ? "Her Zaman Üstte: Açık" : "Her Zaman Üstte: Kapalı";
  }

  async function initNativeBridge() {
    const bridge = getBridge();
    const isNative = Boolean(bridge);
    $$(".native-only").forEach((el) => {
      el.style.display = isNative ? "inline-flex" : "none";
    });
    $("#opacityRow").style.display = isNative ? "block" : "none";

    if (!bridge || state.nativeBridge === bridge) return;
    state.nativeBridge = bridge;
    try {
      const caps = await bridge.get_capabilities();
      if (caps?.supports_startup) {
        $("#startupRow").style.display = "inline-flex";
        $("#cfgStartup").checked = Boolean(caps.startup_enabled);
      }
    } catch {
      // ignore if bridge not ready
    }
  }

  function syncConfigControls() {
    applyPinState();
    applyLockState();

    // Category checkboxes
    const enabled = new Set(state.config.categories || Object.keys(CATEGORIES));
    $("#drawerCatChecks").innerHTML = Object.entries(CATEGORIES).map(([k, cat]) => `
      <label class="cat-toggle-chip" style="--chip-c:${cat.color}">
        <input type="checkbox" value="${k}" ${enabled.has(k) ? "checked" : ""} />
        <span>${cat.icon} ${cat.label}</span>
      </label>`).join("");

    if ($("#cfgMode")) $("#cfgMode").value = state.activeTab || "progress";
    $("#cfgDensity").value = state.config.density || "poster";
    $("#cfgMaxItems").value = String(state.config.max_items || 12);
    const opPct = Math.round((Number(state.config.opacity) || 0.96) * 100);
    $("#cfgOpacity").value = String(opPct);
    $("#cfgOpacityVal").textContent = `%${opPct}`;
    $("#cfgProgBar").checked = state.config.show_progress_bar !== false;
    $("#cfgSearchBtn").checked = state.config.show_search_btn !== false;
    if ($("#cfgHideTabs")) $("#cfgHideTabs").checked = Boolean(state.config.hide_tabs);
    if ($("#wTabs")) $("#wTabs").classList.toggle("is-hidden", Boolean(state.config.hide_tabs));
  }

  function renderMiniCoverHtml(coverUrl, entryId, catKey, compact = false) {
    const cat = CATEGORIES[catKey] || CATEGORIES.game;
    if (compact) return `<span class="w-compact-icon">${cat.icon}</span>`;
    let finalCover = coverUrl || "";
    if (!finalCover && entryId) {
      const found = state.entries.find((e) => e.id === Number(entryId));
      if (found?.cover_url) finalCover = found.cover_url;
    }
    return `<div class="w-poster">
      ${finalCover
        ? `<img src="${esc(resolveCover(finalCover))}" data-raw-cover="${esc(finalCover)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onload="window.__wPosterLoad&&window.__wPosterLoad(this)" onerror="window.__wPosterErr&&window.__wPosterErr(this)" />
           <div class="w-gen-poster" style="display:none;background:linear-gradient(135deg,${cat.grad[0]},${cat.grad[1]})">${cat.icon}</div>`
        : `<div class="w-gen-poster" style="background:linear-gradient(135deg,${cat.grad[0]},${cat.grad[1]})">${cat.icon}</div>`}
    </div>`;
  }

  function filterScheduledItems(items, enabledSet) {
    return (items || []).filter((item) => {
      if (!enabledSet.has(item.category)) return false;
      if (state.activeCat !== "all" && item.category !== state.activeCat) return false;
      return true;
    });
  }

  function renderCalendarTab(enabledSet) {
    const y = state.calYear;
    const m = state.calMonth;
    const actMap = state.calData?.activity_days || {};
    const schedMap = state.calData?.scheduled_days || {};
    const todayIso = state.calData?.today || todayStr();

    const firstDay = new Date(y, m, 1);
    const startPad = (firstDay.getDay() + 6) % 7;
    const daysInMonth = new Date(y, m + 1, 0).getDate();
    const prevMonthDays = new Date(y, m, 0).getDate();
    const totalCells = Math.ceil((startPad + daysInMonth) / 7) * 7;

    const cellsHtml = [];
    for (let i = 0; i < totalCells; i++) {
      let cy = y, cm = m, cd = 1, other = false;
      if (i < startPad) {
        other = true;
        cd = prevMonthDays - startPad + i + 1;
        cm = m - 1;
        if (cm < 0) { cm = 11; cy = y - 1; }
      } else if (i >= startPad + daysInMonth) {
        other = true;
        cd = i - (startPad + daysInMonth) + 1;
        cm = m + 1;
        if (cm > 11) { cm = 0; cy = y + 1; }
      } else {
        cd = i - startPad + 1;
      }
      const dt = isoDate(cy, cm, cd);
      const acts = actMap[dt] || [];
      const scheds = filterScheduledItems(schedMap[dt] || [], enabledSet);
      const lvl = activityLevel(acts.length);
      const hasHigh = scheds.some((s) => s.priority === "high");
      const cls = [
        "w-cal-cell",
        other ? "other" : "",
        dt === todayIso ? "is-today" : "",
        dt === state.selectedDate ? "selected" : "",
        lvl > 0 ? `act-lvl-${lvl}` : "",
        hasHigh ? "has-high" : (scheds.length ? "has-sched" : ""),
      ].filter(Boolean).join(" ");

      const dots = [
        lvl > 0 ? `<i class="w-dot-act lvl-${lvl}"></i>` : "",
        scheds.length > 0 ? `<i class="w-dot-rel ${hasHigh ? "high" : ""}"></i>` : "",
      ].join("");

      cellsHtml.push(`
        <button type="button" class="${cls}" data-wcal-day="${dt}" title="${formatDateTR(dt)} · ${acts.length} aktivite · ${scheds.length} çıkış">
          <span class="w-cal-num">${cd}</span>
          <span class="w-cal-dots">${dots}</span>
        </button>`);
    }

    // Selected Day Detail
    const selDt = state.selectedDate;
    const selActs = (actMap[selDt] || []).filter((a) => enabledSet.has(a.category) && (state.activeCat === "all" || a.category === state.activeCat));
    const selScheds = filterScheduledItems(schedMap[selDt] || [], enabledSet).sort(
      (a, b) => getPrio(b.priority).rank - getPrio(a.priority).rank
    );
    const compact = state.config.density === "compact";
    const showSearch = state.config.show_search_btn !== false;

    let detailHtml = "";
    if (!selScheds.length && !selActs.length) {
      detailHtml = `<div class="w-cal-empty-day">Bu gün için kayıtlı aktivite veya çıkış yok.</div>`;
    } else {
      if (selScheds.length) {
        detailHtml += `<div class="w-cal-subhead"><i>rocket_launch</i> Çıkışlar &amp; Planlananlar</div>`;
        detailHtml += selScheds.map((s) => {
          const cat = CATEGORIES[s.category] || CATEGORIES.game;
          const isHigh = s.priority === "high";
          const po = getPrio(s.priority);
          const canPromote = s.source === "custom" && !s.linked_entry_id;
          return `
            <div class="w-item ${compact ? "compact" : ""} ${isHigh ? "is-high-hype" : ""}" style="--item-c:${cat.color}">
              ${renderMiniCoverHtml(s.cover_url, s.entry_id || s.linked_entry_id, s.category, compact)}
              <div class="w-item-info">
                <div class="w-item-title" title="${esc(s.title)}">${esc(s.title)}</div>
                <div class="w-item-meta">
                  <span class="w-prio-badge prio-${s.priority || "medium"}">${po.icon} ${po.label}</span>
                  <span>${EVENT_TYPE_LABEL[s.event_type] || "<i>rocket_launch</i> Çıkış"}</span>
                </div>
              </div>
              <div class="w-item-actions">
                ${showSearch ? `<button type="button" class="w-act-btn" data-search-title="${esc(s.title)}" data-search-cat="${esc(s.category)}" title="Ara"><i>search</i></button>` : ""}
                ${canPromote ? `<button type="button" class="w-act-btn done" data-cal-promote="${s.id}" title="Kütüphaneye ekle ve başlat"><i>play_arrow</i></button>` : ""}
              </div>
            </div>`;
        }).join("");
      }
      if (selActs.length) {
        detailHtml += `<div class="w-cal-subhead"><i>square</i> Tüketilen İçerikler</div>`;
        detailHtml += selActs.map((a) => {
          const cat = CATEGORIES[a.category] || CATEGORIES.game;
          return `
            <div class="w-item ${compact ? "compact" : ""}" style="--item-c:#26a641">
              ${renderMiniCoverHtml("", a.entry_id, a.category, compact)}
              <div class="w-item-info">
                <div class="w-item-title" title="${esc(a.title)}">${esc(a.title)}</div>
                <div class="w-item-meta">
                  <span style="color:${cat.color}">${cat.icon} ${cat.singular}</span>
                  <span>•</span>
                  <span>${esc(a.detail)}</span>
                </div>
              </div>
            </div>`;
        }).join("");
      }
    }

    return `
      <div class="w-cal-wrap">
        <div class="w-cal-nav">
          <div class="w-cal-nav-left">
            <button type="button" class="w-cal-nav-btn" data-wcal-nav="-1" title="Önceki Ay">‹</button>
            <strong class="w-cal-month-lbl">${FULL_MONTHS_TR[m]} ${y}</strong>
            <button type="button" class="w-cal-nav-btn" data-wcal-nav="1" title="Sonraki Ay">›</button>
          </div>
          <button type="button" class="w-cal-today-btn" data-wcal-today="1">Bugün</button>
        </div>
        <div class="w-cal-weekdays">
          <span>Pt</span><span>Sa</span><span>Ça</span><span>Pe</span><span>Cu</span><span>Ct</span><span>Pz</span>
        </div>
        <div class="w-cal-grid">${cellsHtml.join("")}</div>
        <div class="w-cal-day-box">
          <div class="w-cal-day-head">
            <strong><i>push_pin</i> ${formatDateTR(selDt)}</strong>
            <span>${selActs.length} aktivite · ${selScheds.length} çıkış</span>
          </div>
          <div class="w-cal-day-list">${detailHtml}</div>
        </div>
      </div>`;
  }

  function renderReleasesTab(enabledSet) {
    const scope = state.config.releases_scope === "upcoming" ? "upcoming" : "month";
    const hypeOnly = Boolean(state.config.releases_hype_only);
    const compact = state.config.density === "compact";
    const showSearch = state.config.show_search_btn !== false;
    const maxItems = Number(state.config.max_items) || 12;

    let rawList = [];
    if (scope === "month") {
      const prefix = `${String(state.calYear).padStart(4, "0")}-${String(state.calMonth + 1).padStart(2, "0")}-`;
      const schedMap = state.calData?.scheduled_days || {};
      for (const [dt, items] of Object.entries(schedMap)) {
        if (!dt.startsWith(prefix)) continue;
        for (const it of items) {
          rawList.push({ ...it, days_left: daysBetweenToday(dt) });
        }
      }
    } else {
      rawList = (state.calData?.upcoming || []).map((it) => ({
        ...it,
        days_left: it.days_left !== undefined ? Number(it.days_left) : daysBetweenToday(it.event_date),
      }));
    }

    let list = filterScheduledItems(rawList, enabledSet);
    if (hypeOnly) {
      list = list.filter((it) => it.priority === "high");
    }
    list.sort(
      (a, b) =>
        a.event_date.localeCompare(b.event_date) ||
        (getPrio(b.priority).rank - getPrio(a.priority).rank) ||
        a.title.localeCompare(b.title, "tr")
    );

    const totalMatching = list.length;
    list = list.slice(0, maxItems);

    const monthNavHtml = scope === "month"
      ? `<div class="w-cal-nav" style="margin-bottom:4px">
           <div class="w-cal-nav-left">
             <button type="button" class="w-cal-nav-btn" data-wcal-nav="-1" title="Önceki Ay">‹</button>
             <strong class="w-cal-month-lbl">${FULL_MONTHS_TR[state.calMonth]} ${state.calYear} Çıkışları</strong>
             <button type="button" class="w-cal-nav-btn" data-wcal-nav="1" title="Sonraki Ay">›</button>
           </div>
           <button type="button" class="w-cal-today-btn" data-wcal-today="1">Bu Ay</button>
         </div>`
      : "";

    const cardsHtml = list.length
      ? list.map((item) => {
          const cat = CATEGORIES[item.category] || CATEGORIES.game;
          const isHigh = item.priority === "high";
          const po = getPrio(item.priority);
          const d = Number(item.days_left);
          let pillTxt = d === 0 ? "BUGÜN!" : (d === 1 ? "YARIN" : (d > 1 ? `${d}g` : "Çıktı"));
          let pillCls = d === 0 ? "today" : (d > 0 && d <= 7 ? "soon" : (d < 0 ? "past" : ""));
          const canPromote = item.source === "custom" && !item.linked_entry_id;

          return `
            <div class="w-item ${compact ? "compact" : ""} ${isHigh ? "is-high-hype" : ""}" style="--item-c:${cat.color}">
              ${renderMiniCoverHtml(item.cover_url, item.entry_id || item.linked_entry_id, item.category, compact)}
              <div class="w-item-info">
                <div class="w-item-title" title="${esc(item.title)}">${esc(item.title)}</div>
                <div class="w-item-meta">
                  <span class="w-prio-badge prio-${item.priority || "medium"}">${po.icon} ${po.label}</span>
                  <span><i>calendar_month</i> ${formatDateTR(item.event_date)}</span>
                </div>
              </div>
              <div class="w-item-actions">
                <span class="w-cd-pill ${pillCls}">${pillTxt}</span>
                ${showSearch ? `<button type="button" class="w-act-btn" data-search-title="${esc(item.title)}" data-search-cat="${esc(item.category)}" title="Ara"><i>search</i></button>` : ""}
                ${canPromote ? `<button type="button" class="w-act-btn done" data-cal-promote="${item.id}" title="Kütüphaneye al ve başlat"><i>play_arrow</i></button>` : ""}
              </div>
            </div>`;
        }).join("") + (totalMatching > maxItems
          ? `<div style="text-align:center;font-size:11px;color:var(--text-dim);padding:4px">+${totalMatching - maxItems} çıkış daha</div>`
          : "")
      : `<div class="w-empty">
           <div class="w-empty-icon"><i>rocket_launch</i></div>
           <strong>${scope === "month" ? `${FULL_MONTHS_TR[state.calMonth]} ${state.calYear} için çıkış yok` : "Yaklaşan çıkış yok"}</strong>
           <span style="font-size:11.5px">${hypeOnly ? "<i>local_fire_department</i> filtresini kaldırıp tüm önceliklere bakabilirsin." : "Ana uygulamada Takvim'den yeni oyun/film/dizi/anime çıkışları ekleyebilirsin."}</span>
         </div>`;

    return `
      <div class="w-rel-toolbar">
        <div class="w-rel-scope">
          <button type="button" class="w-mini-pill ${scope === "month" ? "active" : ""}" data-rel-scope="month"><i>calendar_month</i> Bu Ay</button>
          <button type="button" class="w-mini-pill ${scope === "upcoming" ? "active" : ""}" data-rel-scope="upcoming"><i>travel_explore</i> Yaklaşanlar</button>
        </div>
        <button type="button" class="w-mini-pill hype ${hypeOnly ? "active" : ""}" data-rel-hype="1" title="Sadece Çok Beklenenleri göster"><i>local_fire_department</i> Hype</button>
      </div>
      ${monthNavHtml}
      ${cardsHtml}
    `;
  }

  /* -------------------- Rendering -------------------- */

  function getEnabledCategories() {
    const cats = state.config.categories;
    return Array.isArray(cats) && cats.length ? cats : Object.keys(CATEGORIES);
  }

  function renderWidget() {
    const enabledCats = getEnabledCategories();
    const enabledSet = new Set(enabledCats);

    if (state.activeCat !== "all" && !enabledSet.has(state.activeCat)) {
      state.activeCat = "all";
    }

    const scoped = state.entries.filter((e) => enabledSet.has(e.category));
    const activeAll = scoped.filter((e) => e.status === "in_progress");
    const backlogAll = scoped.filter((e) => e.status === "planned");
    const upcomingCount = (state.calData?.upcoming || []).filter((u) => enabledSet.has(u.category)).length;

    $("#tabCountProgress").textContent = activeAll.length;
    $("#tabCountBacklog").textContent = backlogAll.length;
    if ($("#tabCountReleases")) $("#tabCountReleases").textContent = upcomingCount;
    if ($("#cfgMode")) $("#cfgMode").value = state.activeTab;

    if (state.activeTab === "calendar") {
      $("#wSubCounter").textContent = ` ${FULL_MONTHS_TR[state.calMonth]} ${state.calYear}`;
    } else if (state.activeTab === "releases") {
      $("#wSubCounter").textContent = ` ${upcomingCount} yaklaşan çıkış`;
    } else {
      $("#wSubCounter").textContent = `${activeAll.length} devam · ${backlogAll.length} backlog`;
    }

    $$(".w-tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === state.activeTab));
    if ($("#wTabs")) $("#wTabs").classList.toggle("is-hidden", Boolean(state.config.hide_tabs));

    // Category filter pills
    const strip = $("#wCatStrip");
    if (state.activeTab === "summary") {
      strip.style.display = "none";
    } else {
      strip.style.display = "flex";
      strip.innerHTML = `<button type="button" class="w-cat-pill ${state.activeCat === "all" ? "active" : ""}" data-cat="all">Tümü</button>` +
        enabledCats.map((k) => {
          const c = CATEGORIES[k];
          return `<button type="button" class="w-cat-pill ${state.activeCat === k ? "active" : ""}" style="--pill-c:${c.color}" data-cat="${k}">${c.icon} ${c.label}</button>`;
        }).join("");
    }

    const body = $("#wBody");

    if (state.activeTab === "calendar") {
      body.innerHTML = renderCalendarTab(enabledSet);
      return;
    }

    if (state.activeTab === "releases") {
      body.innerHTML = renderReleasesTab(enabledSet);
      return;
    }

    if (state.activeTab === "summary") {
      body.innerHTML = `<div class="w-summary-grid">${enabledCats.map((k) => {
        const c = CATEGORIES[k];
        const list = state.entries.filter((e) => e.category === k);
        const prog = list.filter((e) => e.status === "in_progress").length;
        const plan = list.filter((e) => e.status === "planned").length;
        const done = list.filter((e) => e.status === "completed").length;
        const pct = list.length ? Math.round((done / list.length) * 100) : 0;
        return `
          <div class="w-sum-card" style="--sum-c:${c.color}" data-jump-cat="${k}">
            <div class="w-sum-top">
              <span class="w-sum-name">${c.icon} ${c.label}</span>
              <span style="font-size:11px;font-weight:700;color:${c.color}">%${pct} bitti</span>
            </div>
            <div class="w-sum-nums">
              <span><i>bolt</i> <strong>${prog}</strong> devam</span>
              <span><i>push_pin</i> <strong>${plan}</strong> backlog</span>
              <span><i>check_circle</i> <strong>${done}</strong> bitti</span>
            </div>
            <div class="w-prog-track" style="margin-top:7px"><div class="w-prog-fill" style="width:${pct}%;background:${c.color}"></div></div>
          </div>`;
      }).join("")}</div>`;
      return;
    }

    const isProgress = state.activeTab === "progress";
    let items = (isProgress ? activeAll : backlogAll).filter(
      (e) => state.activeCat === "all" || e.category === state.activeCat
    );
    if (!isProgress) {
      items = [...items].sort(
        (a, b) =>
          (getPrio(b.priority).rank - getPrio(a.priority).rank) ||
          (b.updated_at || "").localeCompare(a.updated_at || "") ||
          b.id - a.id
      );
    }

    const maxItems = Number(state.config.max_items) || 12;
    const totalMatching = items.length;
    items = items.slice(0, maxItems);

    if (!items.length) {
      body.innerHTML = `
        <div class="w-empty">
          <div class="w-empty-icon">${isProgress ? "<i>stadia_controller</i>" : "<i>push_pin</i>"}</div>
          <strong>${isProgress ? "Şu an devam eden kayıt yok" : "Backlog boş"}</strong>
          <span style="font-size:11.5px">${isProgress ? "Backlog sekmesinden <i>play_arrow</i> ile birine başlayabilirsin." : "Ana uygulamadan planladığın yapımları ekleyebilirsin."}</span>
        </div>`;
      return;
    }

    const compact = state.config.density === "compact";
    const showBar = state.config.show_progress_bar !== false;
    const showSearch = state.config.show_search_btn !== false;

    body.innerHTML = items.map((e) => {
      const cat = CATEGORIES[e.category] || CATEGORIES.game;
      const pct = e.progress_total > 0 ? Math.min(100, Math.round((e.progress_current / e.progress_total) * 100)) : 0;
      const progTxt = e.progress_total > 0
        ? `${formatNumber(e.progress_current)} / ${formatNumber(e.progress_total)} ${esc(e.progress_unit)}`
        : (e.progress_current > 0 ? `${formatNumber(e.progress_current)} ${esc(e.progress_unit)}` : (e.platform_meta || cat.singular));

      const leftVisual = compact
        ? `<span class="w-compact-icon">${cat.icon}</span>`
        : `<div class="w-poster">
             ${e.cover_url
               ? `<img src="${esc(resolveCover(e.cover_url))}" alt="" loading="lazy" onerror="this.style.display='none';this.nextElementSibling.style.display='flex';" />
                  <div class="w-gen-poster" style="display:none;background:linear-gradient(135deg,${cat.grad[0]},${cat.grad[1]})">${cat.icon}</div>`
               : `<div class="w-gen-poster" style="background:linear-gradient(135deg,${cat.grad[0]},${cat.grad[1]})">${cat.icon}</div>`}
           </div>`;

      const actionBtns = isProgress
        ? `${showSearch ? `<button type="button" class="w-act-btn" data-search-id="${e.id}" title="Ara"><i>search</i></button>` : ""}
           <button type="button" class="w-act-btn" data-inc-id="${e.id}" title="İlerlemeyi +1 artır">+1</button>
           <button type="button" class="w-act-btn done" data-done-id="${e.id}" title="Bitirdi olarak işaretle"><i>check_circle</i></button>`
        : `${showSearch ? `<button type="button" class="w-act-btn" data-search-id="${e.id}" title="Ara"><i>search</i></button>` : ""}
           <button type="button" class="w-act-btn done" data-start-id="${e.id}" title="Bugün başlat (Devam'a al)"><i>play_arrow</i> Başlat</button>`;

      const isHighBacklog = !isProgress && e.priority === "high";
      const prioObj = getPrio(e.priority);
      const prioChip = !isProgress
        ? `<span class="w-prio-badge prio-${e.priority || "medium"}">${prioObj.icon} ${prioObj.label}</span>`
        : "";

      return `
        <div class="w-item ${compact ? "compact" : ""} ${isHighBacklog ? "is-high-hype" : ""}" style="--item-c:${cat.color}">
          ${leftVisual}
          <div class="w-item-info">
            <div class="w-item-title" title="${esc(e.title)}">${esc(e.title)}</div>
            <div class="w-item-meta">
              ${prioChip}
              <span style="color:${cat.color}">${compact ? cat.singular : `${cat.icon} ${cat.singular}`}</span>
              <span>•</span>
              <span>${esc(progTxt)}</span>
              ${isProgress && e.progress_total > 0 ? `<span>(%${pct})</span>` : ""}
            </div>
            ${isProgress && showBar && e.progress_total > 0 ? `<div class="w-prog-track"><div class="w-prog-fill" style="width:${pct}%"></div></div>` : ""}
          </div>
          <div class="w-item-actions">${actionBtns}</div>
        </div>`;
    }).join("") + (totalMatching > maxItems
      ? `<div style="text-align:center;font-size:11px;color:var(--text-dim);padding:4px">+${totalMatching - maxItems} kayıt daha (<i>settings</i> Ayarlardan artırabilirsin)</div>`
      : "");
  }

  /* -------------------- External Search -------------------- */

  async function runExternalSearch(engine, title) {
    const url = buildSearchUrl(engine.url, title);
    try {
      await api("/api/open-external", { method: "POST", body: JSON.stringify({ url }) });
      showToast(`${engine.name} açılıyor...`);
    } catch {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  }

  function openSearchMenu(entry, x, y) {
    const engines = state.searchEngines[entry.category] || [];
    if (!engines.length) {
      showToast("Bu kategori için arama motoru yok");
      return;
    }
    if (engines.length === 1) {
      runExternalSearch(engines[0], entry.title);
      return;
    }
    const pop = $("#wSearchPopover");
    $("#wPopTitle").textContent = ` ${entry.title}`;
    $("#wPopList").innerHTML = engines.map((eng, idx) =>
      `<button type="button" class="w-pop-btn" data-pop-idx="${idx}"><span>${esc(eng.name)}</span><span>↗</span></button>`
    ).join("");
    pop.style.display = "block";
    const pw = pop.offsetWidth || 190;
    const ph = pop.offsetHeight || 110;
    pop.style.left = `${Math.min(window.innerWidth - pw - 8, Math.max(8, x - pw + 20))}px`;
    pop.style.top = `${Math.min(window.innerHeight - ph - 8, Math.max(8, y + 8))}px`;

    pop.querySelectorAll("[data-pop-idx]").forEach((b) => {
      b.addEventListener("click", () => {
        const eng = engines[Number(b.dataset.popIdx)];
        pop.style.display = "none";
        if (eng) runExternalSearch(eng, entry.title);
      });
    });
  }

  /* -------------------- Events -------------------- */

  function bindEvents() {
    // Window controls
    $("#btnPinTop").addEventListener("click", async () => {
      state.config.always_on_top = !state.config.always_on_top;
      applyPinState();
      saveConfigDebounced();
      const b = getBridge();
      if (b) await b.set_on_top(state.config.always_on_top);
      showToast(state.config.always_on_top ?"Her zaman üstte" : "Serbest pencere");
    });

    $("#btnLockPos").addEventListener("click", async () => {
      state.config.locked = !state.config.locked;
      applyLockState();
      saveConfigDebounced();
      const b = getBridge();
      if (b) await b.set_locked(state.config.locked);
      showToast(state.config.locked ?"Konum kilitlendi" : "Kilit açıldı");
    });

    $("#btnRefresh").addEventListener("click", () => {
      loadAllData(false);
      showToast("Yenilendi ↻");
    });

    $("#btnCustomize").addEventListener("click", () => {
      const open = $("#wDrawer").classList.toggle("open");
      $("#btnCustomize").classList.toggle("active", open);
    });

    $("#btnOpenMain").addEventListener("click", async () => {
      const b = getBridge();
      if (b) {
        await b.open_main_app();
      } else {
        window.open("/", "_blank");
      }
    });

    $("#btnMin").addEventListener("click", async () => {
      const b = getBridge();
      if (b) await b.minimize_widget();
    });

    $("#btnClose").addEventListener("click", async () => {
      const b = getBridge();
      if (b) await b.close_widget();
      else window.close();
    });

    // Customization drawer controls
    $("#drawerCatChecks").addEventListener("change", () => {
      const checked = $$("#drawerCatChecks input:checked").map((i) => i.value);
      if (!checked.length) {
        showToast("En az 1 kategori seçili olmalı");
        syncConfigControls();
        return;
      }
      state.config.categories = checked;
      saveConfigDebounced();
      renderWidget();
    });

    $("#cfgMode")?.addEventListener("change", (ev) => {
      state.activeTab = ev.target.value;
      state.config.default_tab = state.activeTab;
      saveConfigDebounced();
      renderWidget();
    });

    $("#cfgHideTabs")?.addEventListener("change", (ev) => {
      state.config.hide_tabs = ev.target.checked;
      saveConfigDebounced();
      renderWidget();
      showToast(state.config.hide_tabs ?"Sade Mod açıldı ('den mod değiştirebilirsin)" : "Sekme çubuğu gösteriliyor");
    });

    $("#cfgDensity").addEventListener("change", (ev) => {
      state.config.density = ev.target.value;
      saveConfigDebounced();
      renderWidget();
    });

    $("#cfgMaxItems").addEventListener("change", (ev) => {
      state.config.max_items = Number(ev.target.value) || 12;
      saveConfigDebounced();
      renderWidget();
    });

    $("#cfgOpacity").addEventListener("input", async (ev) => {
      const pct = Number(ev.target.value) || 96;
      $("#cfgOpacityVal").textContent = `%${pct}`;
      state.config.opacity = pct / 100;
      const b = getBridge();
      if (b) await b.set_opacity(state.config.opacity);
      saveConfigDebounced();
    });

    $("#cfgProgBar").addEventListener("change", (ev) => {
      state.config.show_progress_bar = ev.target.checked;
      saveConfigDebounced();
      renderWidget();
    });

    $("#cfgSearchBtn").addEventListener("change", (ev) => {
      state.config.show_search_btn = ev.target.checked;
      saveConfigDebounced();
      renderWidget();
    });

    $("#cfgStartup").addEventListener("change", async (ev) => {
      const b = getBridge();
      if (!b) return;
      const res = await b.set_startup_enabled(ev.target.checked);
      showToast(res.enabled ? "Windows başlangıcına eklendi ✓" : "Başlangıçtan kaldırıldı");
    });

    // Tabs
    $$(".w-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.activeTab = tab.dataset.tab;
        state.config.default_tab = state.activeTab;
        saveConfigDebounced();
        renderWidget();
      });
    });

    // Category filter strip
    $("#wCatStrip").addEventListener("click", (ev) => {
      const pill = ev.target.closest("[data-cat]");
      if (!pill) return;
      state.activeCat = pill.dataset.cat;
      renderWidget();
    });

    // Body actions
    $("#wBody").addEventListener("click", async (ev) => {
      const calNav = ev.target.closest("[data-wcal-nav]");
      if (calNav) {
        const delta = Number(calNav.dataset.wcalNav);
        state.calMonth += delta;
        if (state.calMonth < 0) {
          state.calMonth = 11;
          state.calYear -= 1;
        } else if (state.calMonth > 11) {
          state.calMonth = 0;
          state.calYear += 1;
        }
        await ensureCalendarYearLoaded();
        return;
      }

      const calToday = ev.target.closest("[data-wcal-today]");
      if (calToday) {
        const n = new Date();
        state.calYear = n.getFullYear();
        state.calMonth = n.getMonth();
        state.selectedDate = todayStr();
        await ensureCalendarYearLoaded();
        return;
      }

      const calDay = ev.target.closest("[data-wcal-day]");
      if (calDay) {
        const dt = calDay.dataset.wcalDay;
        state.selectedDate = dt;
        const y = parseInt(dt.slice(0, 4), 10);
        const m = parseInt(dt.slice(5, 7), 10) - 1;
        if (!isNaN(m)) state.calMonth = m;
        if (!isNaN(y) && y !== state.calYear) {
          state.calYear = y;
          await ensureCalendarYearLoaded();
        } else {
          renderWidget();
        }
        return;
      }

      const relScope = ev.target.closest("[data-rel-scope]");
      if (relScope) {
        state.config.releases_scope = relScope.dataset.relScope;
        saveConfigDebounced();
        renderWidget();
        return;
      }

      const relHype = ev.target.closest("[data-rel-hype]");
      if (relHype) {
        state.config.releases_hype_only = !state.config.releases_hype_only;
        saveConfigDebounced();
        renderWidget();
        return;
      }

      const promoteBtn = ev.target.closest("[data-cal-promote]");
      if (promoteBtn) {
        ev.stopPropagation();
        const id = Number(promoteBtn.dataset.calPromote);
        try {
          const res = await api(`/api/calendar/events/${id}/promote`, {
            method: "POST",
            body: JSON.stringify({ status: "in_progress" }),
          });
          showToast(` ${res.entry.title} başlatıldı!`);
          await loadAllData(true);
        } catch (err) {
          showToast(err.message);
        }
        return;
      }

      const searchByTitle = ev.target.closest("[data-search-title]");
      if (searchByTitle) {
        ev.stopPropagation();
        openSearchMenu(
          { title: searchByTitle.dataset.searchTitle, category: searchByTitle.dataset.searchCat || "game" },
          ev.clientX,
          ev.clientY
        );
        return;
      }

      const jump = ev.target.closest("[data-jump-cat]");
      if (jump) {
        state.activeCat = jump.dataset.jumpCat;
        state.activeTab = "progress";
        renderWidget();
        return;
      }

      const searchBtn = ev.target.closest("[data-search-id]");
      if (searchBtn) {
        ev.stopPropagation();
        const entry = state.entries.find((e) => e.id === Number(searchBtn.dataset.searchId));
        if (entry) openSearchMenu(entry, ev.clientX, ev.clientY);
        return;
      }

      const incBtn = ev.target.closest("[data-inc-id]");
      if (incBtn) {
        const entry = state.entries.find((e) => e.id === Number(incBtn.dataset.incId));
        if (!entry) return;
        const nextVal = (Number(entry.progress_current) || 0) + 1;
        await api(`/api/entries/${entry.id}`, {
          method: "PATCH",
          body: JSON.stringify({ progress_current: nextVal }),
        });
        showToast(`${entry.title}: ${formatNumber(nextVal)} ${entry.progress_unit}`);
        await loadAllData(true);
        return;
      }

      const doneBtn = ev.target.closest("[data-done-id]");
      if (doneBtn) {
        const entry = state.entries.find((e) => e.id === Number(doneBtn.dataset.doneId));
        if (!entry) return;
        const patch = { status: "completed", end_date: entry.end_date || todayStr() };
        if (entry.progress_total > 0 && entry.progress_current < entry.progress_total) {
          patch.progress_current = entry.progress_total;
        }
        await api(`/api/entries/${entry.id}`, {
          method: "PATCH",
          body: JSON.stringify(patch),
        });
        showToast(` ${entry.title} bitirildi!`);
        await loadAllData(true);
        return;
      }

      const startBtn = ev.target.closest("[data-start-id]");
      if (startBtn) {
        const entry = state.entries.find((e) => e.id === Number(startBtn.dataset.startId));
        if (!entry) return;
        await api(`/api/entries/${entry.id}`, {
          method: "PATCH",
          body: JSON.stringify({ status: "in_progress", start_date: entry.start_date || todayStr() }),
        });
        showToast(` ${entry.title} başlatıldı!`);
        await loadAllData(true);
      }
    });

    // Close popover on outside click
    document.addEventListener("click", (ev) => {
      const pop = $("#wSearchPopover");
      if (pop.style.display === "block" && !pop.contains(ev.target)) {
        pop.style.display = "none";
      }
    });

    // Auto refresh on focus & periodic interval
    window.addEventListener("focus", () => loadAllData(true));
  }

  const WIDGET_TR_EN = {
    "Medya Günlüğü": "Media Journal",
    "Yükleniyor...": "Loading...",
    "Her Zaman Üstte": "Always on Top",
    "Konumu Kilitle": "Lock Position",
    "Yenile": "Refresh",
    "Widget Ayarları": "Widget Settings",
    "Ana Uygulamayı Aç": "Open Main App",
    "Küçült": "Minimize",
    "Widget'ı Kapat": "Close Widget",
    "Görünecek Kategoriler": "Visible Categories",
    "Aktif Mod": "Active Mode",
    "Devam Edenler": "In Progress",
    "Backlog (Planlanan)": "Backlog (Planned)",
    "Aylık Takvim": "Monthly Calendar",
    "Çıkışlar (Ay / Yakında)": "Releases (Month / Soon)",
    "Kategori Özeti": "Category Summary",
    "Görünüm": "Layout",
    "Afişli Kartlar": "Poster Cards",
    "Kompakt Liste": "Compact List",
    "Maks. Kayıt": "Max Items",
    "Sade Mod (Sekmesiz)": "Clean Mode (Hide Tabs)",
    "Şeffaflık": "Opacity",
    "İlerleme çubuğu": "Progress bar",
    "Arama butonu": "Search button",
    "Windows açılışında başlat": "Start with Windows",
    "Devam": "Active",
    "Plan": "Plan",
    "Takvim": "Calendar",
    "Çıkış": "Releases",
    "Özet": "Summary",
    "Tümü": "All",
    "Oyunlar": "Games",
    "Filmler": "Movies",
    "Diziler": "Series",
    "Animeler": "Anime",
    "Mangalar": "Manga",
    "Kitaplar": "Books",
    "Canlı SQLite senkronize": "Live SQLite synced",
    "Kilitli": "Locked",
    "Ara": "Search",
    "Başlat": "Start",
    "Bitir": "Finish",
    "Kütüphanede": "In Library",
    "Çok Beklenen": "High Hype",
    "İlgimi Çekiyor": "Interested",
    "Belki": "Maybe",
    "BUGÜN!": "TODAY!",
  };

  function applyWidgetLang(lang) {
    if (lang !== "en") return;
    document.documentElement.lang = "en";
    document.title = "Media Journal Widget";
    const prefixRx = /^([^\p{L}\p{N}\s]+(?:\s*\uFE0F)?\s+)(.+)$/u;
    const translateStr = (raw) => {
      if (!raw) return raw;
      const norm = String(raw).replace(/\s+/g, " ").trim();
      if (WIDGET_TR_EN[norm]) return WIDGET_TR_EN[norm];
      const pm = norm.match(prefixRx);
      if (pm && WIDGET_TR_EN[pm[2].trim()]) return pm[1] + WIDGET_TR_EN[pm[2].trim()];
      if (/^(\d+) kayıt$/.test(norm)) return norm.replace(/^(\d+) kayıt$/, "$1 items");
      if (/^(\d+) gün kaldı$/.test(norm)) return norm.replace(/^(\d+) gün kaldı$/, "$1d left");
      return raw;
    };
    const sweep = () => {
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      let n;
      while ((n = walker.nextNode())) {
        if (!n.nodeValue || !n.nodeValue.trim()) continue;
        if (n.parentElement?.closest(".w-item-title, .w-rel-title, .w-day-title")) continue;
        const next = translateStr(n.nodeValue);
        if (next !== n.nodeValue) n.nodeValue = next;
      }
      document.querySelectorAll("[title]").forEach((el) => {
        const cur = el.getAttribute("title");
        const next = translateStr(cur);
        if (next !== cur) el.setAttribute("title", next);
      });
    };
    sweep();
    if (!window.__widgetLangObs) {
      let raf = 0;
      window.__widgetLangObs = new MutationObserver(() => {
        if (raf) return;
        raf = requestAnimationFrame(() => { raf = 0; sweep(); });
      });
      window.__widgetLangObs.observe(document.body, { childList: true, subtree: true, characterData: true });
    }
  }

  async function init() {
    bindEvents();
    await loadConfig();
    try {
      const prefRes = await api("/api/settings/preferences");
      if (prefRes?.preferences?.language === "en") applyWidgetLang("en");
    } catch { /* ignore */ }
    await loadAllData(true);
    await initNativeBridge();

    window.addEventListener("pywebviewready", () => {
      initNativeBridge();
    });

    const sec = Number(state.config.auto_refresh_sec) || 10;
    if (sec > 0) {
      state.refreshTimer = setInterval(() => loadAllData(true), sec * 1000);
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
