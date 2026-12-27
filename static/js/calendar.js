/* ============================================================
   Takvim, GitHub Yeşil Aktivite Haritası & Yaklaşan Çıkışlar
   ============================================================ */

import {
  CATEGORIES, MONTHS_TR, getPriorityMeta, state, $, $$, esc, todayStr, formatDateTR,
  formatNumber, resolveCoverSrc, renderPosterHtml, formatReleaseBadgeHtml,
  appendReleaseDateNote, toast, api, actions,
} from "./core.js";

const FULL_MONTHS_TR = [
  "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
  "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
];

const EVENT_TYPE_LABEL = {
  release: "Yeni Çıkış",
  reminder: "Hatırlatıcı",
  custom: "Planlanan",
  planned: "Backlog Planı",
  episode_air: "Bölüm Yayını",
};

const calState = {
  year: new Date().getFullYear(),
  month: new Date().getMonth(), // 0-11
  selectedDate: todayStr(),
  data: null,
  modalCategory: "game",
  modalPriority: "medium",
  editingEventId: null,
  upcomingPriority: "all", // all | high | medium | low
  upcomingSort: "date",    // date | priority
};

function isoDate(y, m, d) {
  return `${String(y).padStart(4, "0")}-${String(m + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

function activityLevel(count) {
  if (!count || count <= 0) return 0;
  if (count === 1) return 1;
  if (count === 2) return 2;
  if (count === 3) return 3;
  return 4;
}

function populateCalendarYearSelect() {
  const cur = new Date().getFullYear();
  const years = new Set([cur - 1, cur, cur + 1, cur + 2, calState.year]);
  for (const y of actions.getAvailableYears()) {
    const n = parseInt(y, 10);
    if (!isNaN(n)) years.add(n);
  }
  const sorted = Array.from(years).sort((a, b) => b - a);
  const sel = $("#calYearSelect");
  sel.innerHTML = sorted.map((y) => `<option value="${y}">${y} Yılı</option>`).join("");
  sel.value = String(calState.year);
}

export async function loadAndRenderCalendar() {
  populateCalendarYearSelect();
  try {
    calState.data = await api(`/api/calendar?year=${calState.year}`);
  } catch (err) {
    toast("Takvim yüklenemedi: " + err.message, "error");
    return;
  }
  renderCalendarStats();
  renderGithubHeatmap();
  renderMonthCalendar();
  renderSelectedDayPanel();
  renderUpcomingList();
}

function renderCalendarStats() {
  const st = calState.data?.stats || { total_activities: 0, active_days: 0, max_day: null, current_streak: 0, longest_streak: 0 };
  $("#calHeatmapHeading").textContent = ` ${calState.year} Tüketim Isı Haritası`;
  $("#calStatsRow").innerHTML = `
    <span class="cal-stat-chip"><i>square</i> Aktif Gün: <strong>${st.active_days}</strong></span>
    <span class="cal-stat-chip"><i>bolt</i> Toplam Aktivite: <strong>${st.total_activities}</strong></span>
    <span class="cal-stat-chip streak"><i>local_fire_department</i> Seri: <strong>${st.current_streak} gün</strong> <small style="color:var(--text-dim)">(En uzun: ${st.longest_streak})</small></span>
    ${st.max_day ? `<span class="cal-stat-chip"><i>trophy</i> En Yoğun: <strong>${formatDateTR(st.max_day.date)} (${st.max_day.count})</strong></span>` : ""}
  `;
}

function renderGithubHeatmap() {
  const year = calState.year;
  const actMap = calState.data?.activity_days || {};
  const schedMap = calState.data?.scheduled_days || {};
  const dramaMap = calState.data?.drama_days || {};
  const todayIso = calState.data?.today || todayStr();

  const jan1 = new Date(year, 0, 1);
  const dec31 = new Date(year, 11, 31);
  // Monday=0 .. Sunday=6
  const startOffset = (jan1.getDay() + 6) % 7;

  const cells = [];
  for (let i = 0; i < startOffset; i++) {
    cells.push({ empty: true });
  }
  const cursor = new Date(year, 0, 1);
  while (cursor <= dec31) {
    const dt = isoDate(cursor.getFullYear(), cursor.getMonth(), cursor.getDate());
    const dayScheds = schedMap[dt] || [];
    const dayDramas = dramaMap[dt] || [];
    cells.push({
      empty: false,
      date: dt,
      month: cursor.getMonth(),
      day: cursor.getDate(),
      actCount: (actMap[dt] || []).length,
      schedCount: dayScheds.length,
      hasHighSched: dayScheds.some((s) => s.priority === "high"),
      dramaCount: dayDramas.length,
    });
    cursor.setDate(cursor.getDate() + 1);
  }
  while (cells.length % 7 !== 0) {
    cells.push({ empty: true });
  }

  const totalWeeks = cells.length / 7;
  // Build month header labels aligned to the week column where the 1st of each month appears
  const monthCols = new Array(totalWeeks).fill("");
  for (let w = 0; w < totalWeeks; w++) {
    for (let r = 0; r < 7; r++) {
      const c = cells[w * 7 + r];
      if (!c.empty && c.day === 1) {
        monthCols[w] = MONTHS_TR[c.month];
        break;
      }
    }
  }
  if (!monthCols[0]) monthCols[0] = MONTHS_TR[0];

  const monthsHtml = monthCols.map((lbl) => `<span>${lbl}</span>`).join("");
  const cellsHtml = cells.map((c) => {
    if (c.empty) return `<span class="gh-cell empty"></span>`;
    const lvl = activityLevel(c.actCount);
    const cls = [
      "gh-cell",
      `lvl-${lvl}`,
      c.schedCount > 0 ? (c.hasHighSched ? "has-high-sched" : "has-sched") : "",
      c.dramaCount > 0 ? "has-drama" : "",
      c.date === todayIso ? "is-today" : "",
      c.date === calState.selectedDate ? "selected" : "",
    ].filter(Boolean).join(" ");
    const tipParts = [formatDateTR(c.date)];
    tipParts.push(c.actCount > 0 ? `${c.actCount} aktivite` : "Aktivite yok");
    if (c.schedCount > 0) tipParts.push(`${c.hasHighSched ?" " : ""}${c.schedCount} çıkış/plan`);
    if (c.dramaCount > 0) tipParts.push(` ${c.dramaCount} drama gelişmesi`);
    return `<button type="button" class="${cls}" data-cal-select="${c.date}" title="${esc(tipParts.join(" · "))}"></button>`;
  }).join("");

  $("#ghHeatmapWrap").innerHTML = `
    <div class="gh-months-row">${monthsHtml}</div>
    <div class="gh-grid-row">
      <div class="gh-weekday-col">
        <span>Pzt</span><span></span><span>Çar</span><span></span><span>Cum</span><span></span><span>Paz</span>
      </div>
      <div class="gh-weeks-grid">${cellsHtml}</div>
    </div>
  `;
}

function renderMonthCalendar() {
  const y = calState.year;
  const m = calState.month;
  const actMap = calState.data?.activity_days || {};
  const schedMap = calState.data?.scheduled_days || {};
  const dramaMap = calState.data?.drama_days || {};
  const todayIso = calState.data?.today || todayStr();

  $("#calMonthLabel").textContent = `${FULL_MONTHS_TR[m]} ${y}`;

  const firstDay = new Date(y, m, 1);
  const startPad = (firstDay.getDay() + 6) % 7; // Monday=0
  const daysInMonth = new Date(y, m + 1, 0).getDate();
  const prevMonthDays = new Date(y, m, 0).getDate();

  const totalCells = Math.ceil((startPad + daysInMonth) / 7) * 7;
  const html = [];

  for (let i = 0; i < totalCells; i++) {
    let cellY = y, cellM = m, cellD = 1;
    let otherMonth = false;
    if (i < startPad) {
      otherMonth = true;
      cellD = prevMonthDays - startPad + i + 1;
      cellM = m - 1;
      if (cellM < 0) { cellM = 11; cellY = y - 1; }
    } else if (i >= startPad + daysInMonth) {
      otherMonth = true;
      cellD = i - (startPad + daysInMonth) + 1;
      cellM = m + 1;
      if (cellM > 11) { cellM = 0; cellY = y + 1; }
    } else {
      cellD = i - startPad + 1;
    }

    const dt = isoDate(cellY, cellM, cellD);
    const acts = actMap[dt] || [];
    const scheds = [...(schedMap[dt] || [])].sort(
      (a, b) => getPriorityMeta(b.priority).rank - getPriorityMeta(a.priority).rank
    );
    const dramas = dramaMap[dt] || [];
    const hasHigh = scheds.some((s) => s.priority === "high");
    const lvl = activityLevel(acts.length);

    const cls = [
      "cal-day-cell",
      otherMonth ? "other-month" : "",
      dt === todayIso ? "is-today" : "",
      dt === calState.selectedDate ? "selected" : "",
      hasHigh ? "has-high-release" : "",
      dramas.length > 0 ? "has-drama-day" : "",
    ].filter(Boolean).join(" ");

    const combinedChips = [];
    for (const s of scheds.slice(0, 2)) {
      const cat = CATEGORIES[s.category] || CATEGORIES.game;
      const isHigh = s.priority === "high";
      combinedChips.push(`<span class="cal-mini-chip ${isHigh ? "prio-high" : ""}" style="--mc:${cat.color}" title="${esc(s.title)}">${isHigh ? "<i>local_fire_department</i>" : cat.icon} ${esc(s.title)}</span>`);
    }
    if (dramas.length && combinedChips.length < 2) {
      const d0 = dramas[0];
      combinedChips.push(`<span class="cal-mini-chip drama-chip" style="--mc:#f43f5e" title="${esc(d0.drama_title)}: ${esc(d0.title)}">${d0.stage_icon} ${esc(d0.drama_title)}</span>`);
    }
    const extraCount = (scheds.length + dramas.length) - combinedChips.length;
    const markersHtml = combinedChips.join("") + (extraCount > 0 ? `<span style="font-size:9.5px;color:var(--text-dim)">+${extraCount} daha</span>` : "");

    html.push(`
      <button type="button" class="${cls}" data-cal-select="${dt}">
        <div class="cal-day-top">
          <span class="cal-day-num">${cellD}</span>
          ${acts.length > 0 ? `<span class="cal-act-pip lvl-${lvl}" title="${acts.length} tüketim aktivitesi">${acts.length}</span>` : ""}
        </div>
        <div class="cal-day-markers">${markersHtml}</div>
      </button>
    `);
  }

  $("#calDaysGrid").innerHTML = html.join("");
}

function renderMiniCalendarCover(entryId, fallbackTitle, fallbackCategory, explicitCoverUrl = "") {
  const cat = CATEGORIES[fallbackCategory] || CATEGORIES.game;
  const fallbackStyle = `background:linear-gradient(135deg,${cat.grad[0]},${cat.grad[1]});padding:0;align-items:center;justify-content:center;font-size:16px`;
  if (explicitCoverUrl) {
    const src = resolveCoverSrc(explicitCoverUrl);
    return `<div class="cal-item-cover"><img src="${esc(src)}" data-raw-cover="${esc(explicitCoverUrl)}" alt="${esc(fallbackTitle)}" loading="lazy" decoding="async" referrerpolicy="no-referrer" onload="window.__medyaPosterLoad&&window.__medyaPosterLoad(this)" onerror="window.__medyaPosterErr&&window.__medyaPosterErr(this)" /><div class="gen-poster" style="display:none;${fallbackStyle}">${cat.icon}</div></div>`;
  }
  const entry = entryId ? state.entries.find((e) => e.id === Number(entryId)) : null;
  if (entry) {
    return `<div class="cal-item-cover">${renderPosterHtml(entry, true)}</div>`;
  }
  return `<div class="cal-item-cover"><div class="gen-poster" style="${fallbackStyle}">${cat.icon}</div></div>`;
}

function renderPriorityBadge(prio) {
  const pm = getPriorityMeta(prio);
  const key = prio === "high" || prio === "low" ? prio : "medium";
  return `<span class="prio-badge prio-${key}">${pm.icon} ${pm.short}</span>`;
}

function renderSelectedDayPanel() {
  const dt = calState.selectedDate;
  const acts = calState.data?.activity_days?.[dt] || [];
  const scheds = calState.data?.scheduled_days?.[dt] || [];
  const dramas = calState.data?.drama_days?.[dt] || [];

  $("#calSelectedDayTitle").textContent = ` ${formatDateTR(dt)}`;
  const subBits = [`${acts.length} aktivite`, `${scheds.length} çıkış / plan`];
  if (dramas.length) subBits.push(` ${dramas.length} drama`);
  $("#calSelectedDaySub").textContent = subBits.join(" · ");

  const wrap = $("#calDayContent");
  if (!acts.length && !scheds.length && !dramas.length) {
    wrap.innerHTML = `<div style="color:var(--text-muted);font-size:12.5px;padding:12px 4px">Bu gün için kayıtlı aktivite, çıkış veya drama gelişmesi yok. <strong>+ Bu Güne Ekle</strong> ile yeni bir çıkış/hatırlatıcı ekleyebilirsin.</div>`;
    return;
  }

  let html = "";
  if (scheds.length) {
    const sortedScheds = [...scheds].sort(
      (a, b) => getPriorityMeta(b.priority).rank - getPriorityMeta(a.priority).rank
    );
    html += `<div class="cal-group-label"><i>rocket_launch</i> Çıkışlar, Planlananlar &amp; Yayınlar</div>`;
    html += sortedScheds.map((s) => {
      const cat = CATEGORIES[s.category] || CATEGORIES.game;
      const isCustom = s.source === "custom";
      const isHigh = s.priority === "high";
      const linked = Boolean(s.linked_entry_id);
      const actionsHtml = isCustom
        ? `${!linked ? `<button type="button" class="btn-secondary btn-xs" data-cal-promote="${s.id}" title="Kütüphaneye ekle ve başlat"><i>play_arrow</i> Başlat</button>` : `<span style="font-size:11px;color:var(--success);font-weight:700">✓ Kütüphanede</span>`}
           <button type="button" class="btn-ghost btn-xs" data-cal-edit="${s.id}" title="Düzenle"><i>edit</i></button>`
        : (s.entry_id ? `<button type="button" class="btn-ghost btn-xs" data-cal-open-entry="${s.entry_id}" title="Kaydı aç">Aç ↗</button>` : "");

      return `
        <div class="cal-item-card ${isHigh ? "is-high-hype" : ""}" style="--ic:${cat.color}">
          ${renderMiniCalendarCover(s.entry_id || s.linked_entry_id, s.title, s.category, s.cover_url)}
          <div class="cal-item-info">
            <div class="cal-item-title">${esc(s.title)}</div>
            <div class="cal-item-sub">
              ${renderPriorityBadge(s.priority)}
              <span style="color:${cat.color}">${cat.icon} ${cat.singular}</span>
              <span>· ${EVENT_TYPE_LABEL[s.event_type] || "Çıkış"}</span>
              ${s.notes ? `<span>· ${esc(s.notes)}</span>` : ""}
            </div>
          </div>
          <div class="cal-item-actions">${actionsHtml}</div>
        </div>`;
    }).join("");
  }

  if (acts.length) {
    html += `<div class="cal-group-label"><i>square</i> Tüketilen İçerikler</div>`;
    html += acts.map((a) => {
      const cat = CATEGORIES[a.category] || CATEGORIES.game;
      return `
        <div class="cal-item-card clickable" style="--ic:#26a641" data-cal-open-entry="${a.entry_id}">
          ${renderMiniCalendarCover(a.entry_id, a.title, a.category)}
          <div class="cal-item-info">
            <div class="cal-item-title">${esc(a.title)}</div>
            <div class="cal-item-sub">
              <span style="color:${cat.color}">${cat.icon} ${cat.singular}</span>
              <span>· ${esc(a.detail)}</span>
              ${a.rating > 0 ? `<span style="color:#fde047;font-weight:700">★ ${formatNumber(a.rating)}</span>` : ""}
            </div>
          </div>
        </div>`;
    }).join("");
  }

  if (dramas.length) {
    html += `<div class="cal-group-label" style="color:#fb7185"><i>local_fire_department</i> Drama &amp; Skandal Gelişmeleri</div>`;
    html += dramas.map((dr) => `
      <div class="cal-item-card clickable" style="--ic:${dr.stage_color || "#f43f5e"}" data-cal-open-drama="${dr.drama_id}">
        <div class="cal-item-cover">
          ${dr.drama_cover
            ? `<img src="${esc(resolveCoverSrc(dr.drama_cover))}" alt="${esc(dr.drama_title)}" loading="lazy" />`
            : `<div class="gen-poster" style="background:linear-gradient(135deg,#ea580c,#7f1d1d);padding:0;align-items:center;justify-content:center;font-size:16px">${dr.stage_icon}</div>`}
        </div>
        <div class="cal-item-info">
          <div class="cal-item-title">${esc(dr.drama_title)} — ${esc(dr.title)}</div>
          <div class="cal-item-sub">
            <span style="color:${dr.stage_color || "#fb7185"};font-weight:700">${dr.stage_icon} ${esc(dr.stage_label)}</span>
            ${dr.description ? `<span>· ${esc(dr.description.slice(0, 90))}</span>` : ""}
          </div>
        </div>
        <div class="cal-item-actions"><span class="btn-ghost btn-xs">Dosyayı Aç ↗</span></div>
      </div>`).join("");
  }

  wrap.innerHTML = html;
}

function renderUpcomingList() {
  const rawList = calState.data?.upcoming || [];
  const wrap = $("#calUpcomingList");

  $$("#calUpcomingFilterPills .pill").forEach((p) => {
    p.classList.toggle("active", p.dataset.upPrio === calState.upcomingPriority);
  });
  if ($("#calUpcomingSort")) $("#calUpcomingSort").value = calState.upcomingSort;

  if (!rawList.length) {
    wrap.innerHTML = `<div style="color:var(--text-muted);font-size:12.5px;padding:10px 4px">Yaklaşan çıkış veya hatırlatıcı yok. Gelecekte çıkacak oyun, film, dizi veya animeleri ekleyip geri sayım tutabilirsin!</div>`;
    return;
  }

  let list = rawList.filter((item) => {
    const pr = item.priority || "medium";
    return calState.upcomingPriority === "all" || pr === calState.upcomingPriority;
  });

  if (calState.upcomingSort === "priority") {
    list.sort(
      (a, b) =>
        (getPriorityMeta(b.priority).rank - getPriorityMeta(a.priority).rank) ||
        a.event_date.localeCompare(b.event_date) ||
        a.title.localeCompare(b.title, "tr")
    );
  } else {
    list.sort(
      (a, b) =>
        a.event_date.localeCompare(b.event_date) ||
        (getPriorityMeta(b.priority).rank - getPriorityMeta(a.priority).rank) ||
        a.title.localeCompare(b.title, "tr")
    );
  }

  if (!list.length) {
    wrap.innerHTML = `<div style="color:var(--text-muted);font-size:12.5px;padding:10px 4px">Bu öncelik seviyesinde yaklaşan çıkış bulunmuyor.</div>`;
    return;
  }

  wrap.innerHTML = list.map((item) => {
    const cat = CATEGORIES[item.category] || CATEGORIES.game;
    const isHigh = item.priority === "high";
    const d = Number(item.days_left);
    const pillTxt = d === 0 ? "BUGÜN!" : (d === 1 ? "YARIN" : `${d} gün kaldı`);
    const pillCls = d === 0 ? "today" : (d <= 7 ? "soon" : "");
    return `
      <div class="cal-item-card clickable ${isHigh ? "is-high-hype" : ""}" style="--ic:${cat.color}" data-cal-jump="${item.event_date}">
        ${renderMiniCalendarCover(item.entry_id || item.linked_entry_id, item.title, item.category, item.cover_url)}
        <div class="cal-item-info">
          <div class="cal-item-title">${esc(item.title)}</div>
          <div class="cal-item-sub">
            ${renderPriorityBadge(item.priority)}
            <span><i>calendar_month</i> ${formatDateTR(item.event_date)}</span>
            <span>· ${EVENT_TYPE_LABEL[item.event_type] || "Çıkış"}</span>
          </div>
        </div>
        <div class="cal-item-actions">
          <span class="countdown-pill ${pillCls}">${pillTxt}</span>
          ${item.source === "custom" && !item.linked_entry_id ? `<button type="button" class="btn-secondary btn-xs" data-cal-promote="${item.id}" title="Kütüphaneye al ve başlat"><i>play_arrow</i></button>` : ""}
        </div>
      </div>`;
  }).join("");
}

/* -------------------- Calendar Event Modal -------------------- */

function setCalModalCategory(cat) {
  calState.modalCategory = cat;
  $$("#calCatPicker .cat-chip").forEach((c) => c.classList.toggle("active", c.dataset.calCat === cat));
  const ph = $("#calCoverPlaceholder");
  if (ph) ph.innerHTML = (CATEGORIES[cat] || CATEGORIES.game).icon;
}

function setCalModalPriority(prio) {
  calState.modalPriority = (prio === "high" || prio === "low") ? prio : "medium";
  $$("#calPriorityPicker .prio-chip").forEach((c) => {
    c.classList.toggle("active", c.dataset.calPrio === calState.modalPriority);
  });
}

function updateCalCoverPreview(url) {
  const img = $("#calCoverPreviewImg");
  const ph = $("#calCoverPlaceholder");
  if (!img || !ph) return;
  if (url) {
    img.src = resolveCoverSrc(url);
    img.style.display = "block";
    ph.style.display = "none";
    img.onerror = () => {
      img.style.display = "none";
      ph.style.display = "flex";
    };
  } else {
    img.src = "";
    img.style.display = "none";
    ph.style.display = "flex";
  }
}

async function handleCalCoverSearch() {
  const q = $("#calEvTitle").value.trim();
  if (!q) {
    toast("Aramak için önce bir isim yaz.", "error");
    $("#calEvTitle").focus();
    return;
  }
  const btn = $("#btnCalCoverSearch");
  const resWrap = $("#calCoverResults");
  btn.disabled = true;
  btn.textContent = "Aranıyor...";
  resWrap.innerHTML = `<div style="grid-column:1/-1;color:var(--text-muted);font-size:12px">İnternetten kapak ve çıkış tarihi aranıyor...</div>`;
  try {
    const data = await api(`/api/search?category=${encodeURIComponent(calState.modalCategory)}&q=${encodeURIComponent(q)}`);
    const list = data.results || [];
    if (!list.length) {
      resWrap.innerHTML = `<div style="grid-column:1/-1;color:var(--text-muted);font-size:12px">Sonuç bulunamadı. Farklı bir yazım deneyebilir veya bilgileri elle girebilirsin.</div>`;
      return;
    }
    resWrap.innerHTML = list.slice(0, 8).map((r, idx) => {
      const fb = (r.fallback_cover_urls && r.fallback_cover_urls[0]) || r.fallback_cover_url || "";
      const relBadge = formatReleaseBadgeHtml(r);
      return `
        <button type="button" class="online-item" data-cal-oidx="${idx}">
          <div class="online-item-thumb">
            ${r.cover_url
              ? `<img src="${esc(resolveCoverSrc(r.cover_url))}" alt="" onerror="if(this.dataset.fb && this.src!==this.dataset.fb){this.src=this.dataset.fb;}" data-fb="${esc(fb ? resolveCoverSrc(fb) : "")}" />`
              : `<div style="width:100%;height:100%;display:flex;align-items:center;justify-content:center;font-size:18px;background:rgba(15,23,42,0.8)">${(CATEGORIES[calState.modalCategory] || CATEGORIES.game).icon}</div>`}
          </div>
          <div class="online-item-info">
            <div class="online-item-title">${esc(r.title)}</div>
            <div class="online-item-sub">${esc(r.subtitle || "")}</div>
            ${relBadge}
          </div>
        </button>`;
    }).join("");

    resWrap.querySelectorAll("[data-cal-oidx]").forEach((el) => {
      el.addEventListener("click", async () => {
        const item = list[Number(el.dataset.calOidx)];
        if (!item) return;
        $("#calEvTitle").value = item.title;

        let filledDate = false;
        const hintEl = $("#calReleaseHint");
        if (item.release_date) {
          $("#calEvDate").value = item.release_date;
          filledDate = true;
          appendReleaseDateNote($("#calEvNotes"), item);
          if (hintEl) {
            const srcTxt = item.release_source ? ` (${item.release_source})` : "";
            if (item.release_date_kind === "next_episode") {
              hintEl.textContent = `Sıradaki bölüm tarihi çekildi: ${item.release_date_label || formatDateTR(item.release_date)}${srcTxt}`;
              hintEl.className = "cal-release-hint next-ep";
            } else if (item.release_date_exact) {
              hintEl.textContent = `✓ Kesin çıkış tarihi bulundu${srcTxt}`;
              hintEl.className = "cal-release-hint exact";
            } else {
              hintEl.textContent = `Tahmini tarih (${item.release_date_label}) — kesin gün belli olunca güncelleyebilirsin${srcTxt}`;
              hintEl.className = "cal-release-hint approx";
            }
          }
        } else if (hintEl) {
          hintEl.textContent = "ℹ️ İnternette kesin çıkış tarihi bulunamadı, tarihi elle seçebilirsin.";
          hintEl.className = "cal-release-hint";
        }

        let filledCover = false;
        if (item.cover_url) {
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
            $("#calEvCoverUrl").value = cached.cover_url;
            updateCalCoverPreview(cached.cover_url);
            filledCover = true;
          } catch {
            $("#calEvCoverUrl").value = item.cover_url;
            updateCalCoverPreview(item.cover_url);
            filledCover = true;
          }
        }

        if (filledCover && filledDate) {
          toast("Kapak + çıkış tarihi dolduruldu ✓", "success");
        } else if (filledDate) {
          toast("Çıkış tarihi dolduruldu", "success");
        } else if (filledCover) {
          toast("Kapak seçildi ✓", "success");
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

export function openCalendarEventModal(evObj = null, defaultDate = null) {
  calState.editingEventId = evObj ? evObj.id : null;
  $("#calEventForm").reset();
  $("#calCoverResults").innerHTML = "";
  if ($("#calReleaseHint")) {
    $("#calReleaseHint").textContent = "";
    $("#calReleaseHint").className = "cal-release-hint";
  }
  setCalModalCategory(evObj?.category || "game");
  setCalModalPriority(evObj?.priority || "medium");

  if (evObj) {
    $("#calModalTitle").innerHTML = "<i>edit_line</i> Çıkış / Hatırlatıcıyı Düzenle";
    $("#calEvId").value = evObj.id;
    $("#calEvTitle").value = evObj.title;
    $("#calEvDate").value = evObj.event_date;
    $("#calEvType").value = evObj.event_type || "release";
    $("#calEvCoverUrl").value = evObj.cover_url || "";
    updateCalCoverPreview(evObj.cover_url || "");
    $("#calEvNotes").value = evObj.notes || "";
    $("#btnDeleteCalEv").style.display = "inline-flex";
  } else {
    $("#calModalTitle").innerHTML = "<i>event</i> Yeni Çıkış / Hatırlatıcı Ekle";
    $("#calEvId").value = "";
    $("#calEvDate").value = defaultDate || calState.selectedDate || todayStr();
    $("#calEvType").value = "release";
    $("#calEvCoverUrl").value = "";
    updateCalCoverPreview("");
    $("#btnDeleteCalEv").style.display = "none";
  }

  $("#calendarEventModal").classList.add("open");
  $("#calendarEventModal").setAttribute("aria-hidden", "false");
  setTimeout(() => $("#calEvTitle").focus(), 40);
}

export function closeCalendarEventModal() {
  $("#calendarEventModal").classList.remove("open");
  $("#calendarEventModal").setAttribute("aria-hidden", "true");
  calState.editingEventId = null;
}

async function saveCalendarEventFromModal(ev) {
  ev.preventDefault();
  const payload = {
    title: $("#calEvTitle").value.trim(),
    category: calState.modalCategory,
    event_date: $("#calEvDate").value,
    event_type: $("#calEvType").value,
    priority: calState.modalPriority,
    cover_url: $("#calEvCoverUrl").value.trim(),
    notes: $("#calEvNotes").value.trim(),
  };
  if (!payload.title || !payload.event_date) {
    toast("İsim ve tarih zorunludur.", "error");
    return;
  }
  try {
    if (calState.editingEventId) {
      await api(`/api/calendar/events/${calState.editingEventId}`, { method: "PUT", body: JSON.stringify(payload) });
      toast("Takvim kaydı güncellendi ✓", "success");
    } else {
      await api("/api/calendar/events", { method: "POST", body: JSON.stringify(payload) });
      toast("Takvime eklendi", "success");
    }
    const targetYear = parseInt(payload.event_date.slice(0, 4), 10);
    const targetMonth = parseInt(payload.event_date.slice(5, 7), 10) - 1;
    if (!isNaN(targetYear)) calState.year = targetYear;
    if (!isNaN(targetMonth)) calState.month = targetMonth;
    calState.selectedDate = payload.event_date;
    closeCalendarEventModal();
    await loadAndRenderCalendar();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function selectDateAndSync(dt) {
  calState.selectedDate = dt;
  const y = parseInt(dt.slice(0, 4), 10);
  const m = parseInt(dt.slice(5, 7), 10) - 1;
  if (!isNaN(y) && y !== calState.year) {
    calState.year = y;
    calState.month = m;
    await loadAndRenderCalendar();
    return;
  }
  if (!isNaN(m)) calState.month = m;
  renderGithubHeatmap();
  renderMonthCalendar();
  renderSelectedDayPanel();
}

export function bindCalendarEvents() {
  $("#calYearSelect").addEventListener("change", (ev) => {
    calState.year = parseInt(ev.target.value, 10) || new Date().getFullYear();
    calState.selectedDate = isoDate(calState.year, calState.month, 1);
    loadAndRenderCalendar();
  });

  $("#btnNewCalEvent").addEventListener("click", () => openCalendarEventModal(null, calState.selectedDate));
  $("#btnAddEventOnSelectedDay").addEventListener("click", () => openCalendarEventModal(null, calState.selectedDate));

  $("#btnCalPrevMonth").addEventListener("click", () => {
    calState.month -= 1;
    if (calState.month < 0) {
      calState.month = 11;
      calState.year -= 1;
      loadAndRenderCalendar();
    } else {
      renderMonthCalendar();
    }
  });

  $("#btnCalNextMonth").addEventListener("click", () => {
    calState.month += 1;
    if (calState.month > 11) {
      calState.month = 0;
      calState.year += 1;
      loadAndRenderCalendar();
    } else {
      renderMonthCalendar();
    }
  });

  $("#btnCalToday").addEventListener("click", () => {
    const now = new Date();
    calState.year = now.getFullYear();
    calState.month = now.getMonth();
    calState.selectedDate = todayStr();
    loadAndRenderCalendar();
  });

  // Delegated clicks inside calendar view
  $("#view-calendar").addEventListener("click", async (ev) => {
    const promoteBtn = ev.target.closest("[data-cal-promote]");
    if (promoteBtn) {
      ev.stopPropagation();
      const id = Number(promoteBtn.dataset.calPromote);
      try {
        const res = await api(`/api/calendar/events/${id}/promote`, {
          method: "POST",
          body: JSON.stringify({ status: "in_progress" }),
        });
        toast(res.already_linked ?"Bu yapım zaten kütüphanende!" : `"${res.entry.title}"kütüphaneye eklendi ve başlatıldı`, "success");
        await actions.loadEntries();
        await loadAndRenderCalendar();
      } catch (err) {
        toast(err.message, "error");
      }
      return;
    }

    const editBtn = ev.target.closest("[data-cal-edit]");
    if (editBtn) {
      ev.stopPropagation();
      const id = Number(editBtn.dataset.calEdit);
      const scheds = calState.data?.scheduled_days?.[calState.selectedDate] || [];
      const found = scheds.find((s) => s.source === "custom" && s.id === id);
      if (found) openCalendarEventModal(found);
      return;
    }

    const openDrama = ev.target.closest("[data-cal-open-drama]");
    if (openDrama) {
      actions.openDramaDetail?.(Number(openDrama.dataset.calOpenDrama));
      return;
    }

    const openEntry = ev.target.closest("[data-cal-open-entry]");
    if (openEntry) {
      const eid = Number(openEntry.dataset.calOpenEntry);
      const entry = state.entries.find((e) => e.id === eid);
      if (entry) actions.openEntryModal(entry);
      return;
    }

    const jumpBtn = ev.target.closest("[data-cal-jump]");
    if (jumpBtn) {
      selectDateAndSync(jumpBtn.dataset.calJump);
      return;
    }

    const selBtn = ev.target.closest("[data-cal-select]");
    if (selBtn) {
      selectDateAndSync(selBtn.dataset.calSelect);
    }
  });

  // Upcoming filter & sort controls
  $$("#calUpcomingFilterPills .pill").forEach((p) => {
    p.addEventListener("click", () => {
      calState.upcomingPriority = p.dataset.upPrio;
      renderUpcomingList();
    });
  });
  $("#calUpcomingSort")?.addEventListener("change", (ev) => {
    calState.upcomingSort = ev.target.value;
    renderUpcomingList();
  });

  // Modal events
  $("#btnCloseCalModal").addEventListener("click", closeCalendarEventModal);
  $("#btnCancelCalModal").addEventListener("click", closeCalendarEventModal);
  $("#calendarEventModal").addEventListener("click", (ev) => {
    if (ev.target === $("#calendarEventModal")) closeCalendarEventModal();
  });
  $$("#calCatPicker .cat-chip").forEach((c) => {
    c.addEventListener("click", () => setCalModalCategory(c.dataset.calCat));
  });
  $$("#calPriorityPicker .prio-chip").forEach((c) => {
    c.addEventListener("click", () => setCalModalPriority(c.dataset.calPrio));
  });
  $("#btnCalCoverSearch")?.addEventListener("click", handleCalCoverSearch);
  $("#calEvCoverUrl")?.addEventListener("input", (ev) => updateCalCoverPreview(ev.target.value.trim()));
  $("#btnCalClearCover")?.addEventListener("click", () => {
    $("#calEvCoverUrl").value = "";
    updateCalCoverPreview("");
  });
  $("#calEventForm").addEventListener("submit", saveCalendarEventFromModal);
  $("#btnDeleteCalEv").addEventListener("click", async () => {
    if (!calState.editingEventId) return;
    if (!confirm("Bu takvim kaydı silinsin mi?")) return;
    try {
      await api(`/api/calendar/events/${calState.editingEventId}`, { method: "DELETE" });
      toast("Takvim kaydı silindi.", "info");
      closeCalendarEventModal();
      await loadAndRenderCalendar();
    } catch (err) {
      toast(err.message, "error");
    }
  });
}
