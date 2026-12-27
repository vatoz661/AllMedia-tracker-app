/* ============================================================
   Genel Bakış (Dashboard) & Yıl Özeti (İstatistikler)
   ============================================================ */

import {
  CATEGORIES, CLASSIC_CATEGORIES, MONTHS_TR, state, $, esc,
  formatDateTR, calcDaysBetween, entryYear, formatNumber, renderPosterHtml, actions,
} from "./core.js";

/* -------------------- Dashboard View -------------------- */

function renderDashboard() {
  const curYear = String(new Date().getFullYear());
  const total = state.entries.length;
  const completed = state.entries.filter((e) => e.status === "completed");
  const active = state.entries.filter((e) => e.status === "in_progress");
  const thisYearCompleted = completed.filter((e) => entryYear(e) === curYear);
  const rated = state.entries.filter((e) => e.rating > 0);
  const avgRating = rated.length
    ? (rated.reduce((acc, e) => acc + e.rating, 0) / rated.length).toFixed(1)
    : "—";

  $("#dashboardKpis").innerHTML = `
    <div class="kpi-card" style="--kpi-color:#38bdf8">
      <div class="kpi-label"><span>Toplam Kayıt</span><span><i>folder_copy</i></span></div>
      <div class="kpi-value">${total}</div>
      <div class="kpi-foot">${state.entries.filter((e) => e.favorite).length} favori yapım</div>
    </div>
    <div class="kpi-card" style="--kpi-color:#10b981">
      <div class="kpi-label"><span>Bitirilenler</span><span><i>check_circle</i></span></div>
      <div class="kpi-value">${completed.length}</div>
      <div class="kpi-foot">${curYear} yılında ${thisYearCompleted.length} yapım bitti</div>
    </div>
    <div class="kpi-card" style="--kpi-color:#a855f7">
      <div class="kpi-label"><span>Şu An Devam Eden</span><span><i>bolt</i></span></div>
      <div class="kpi-value">${active.length}</div>
      <div class="kpi-foot">${state.entries.filter((e) => e.status === "planned").length} planlanan sırada</div>
    </div>
    <div class="kpi-card" style="--kpi-color:#facc15">
      <div class="kpi-label"><span>Ortalama Puan</span><span><i>star</i></span></div>
      <div class="kpi-value">${avgRating}</div>
      <div class="kpi-foot">${rated.length} puanlanmış kayıt</div>
    </div>
  `;

  // Active List
  const activeWrap = $("#dashboardActiveList");
  if (!active.length) {
    activeWrap.innerHTML = `
      <div class="empty-state" style="padding:28px 16px">
        <div class="empty-icon"><i>stadia_controller</i></div>
        <h3>Şu an devam eden kayıt yok</h3>
        <p>Oynadığın bir oyun, izlediğin bir dizi/anime ya da okuduğun bir kitabı ekleyerek başla.</p>
        <div class="empty-actions">
          <button class="btn-primary btn-sm" id="dashEmptyAdd">+ Yeni Kayıt Ekle</button>
          ${total === 0 ? `<button class="btn-secondary btn-sm" id="dashEmptySeed"><i>auto_awesome</i> Örnek Verilerle Dene</button>` : ""}
        </div>
      </div>`;
    $("#dashEmptyAdd")?.addEventListener("click", () => actions.openEntryModal());
    $("#dashEmptySeed")?.addEventListener("click", actions.seedSampleData);
  } else {
    activeWrap.innerHTML = active.slice(0, 6).map((e) => {
      const cat = CATEGORIES[e.category];
      const pct = e.progress_total > 0 ? Math.min(100, Math.round((e.progress_current / e.progress_total) * 100)) : 0;
      const progTxt = e.progress_total > 0
        ? `${formatNumber(e.progress_current)} / ${formatNumber(e.progress_total)} ${esc(e.progress_unit)}`
        : `${formatNumber(e.progress_current)} ${esc(e.progress_unit)}`;
      return `
        <div class="mini-row" data-open-id="${e.id}">
          <div class="mini-cover">${renderPosterHtml(e, true)}</div>
          <div class="mini-info">
            <div class="mini-title">${esc(e.title)}</div>
            <div class="mini-meta">
              <span style="color:${cat.color}">${cat.icon} ${cat.singular}</span>
              <span>•</span>
              <span>${progTxt}</span>
              ${e.start_date ? `<span>• Başlangıç: ${formatDateTR(e.start_date)}</span>` : ""}
            </div>
            ${e.progress_total > 0 ? `<div class="prog-bar-wrap"><div class="prog-bar-fill" style="width:${pct}%"></div></div>` : ""}
          </div>
          <div class="mini-actions">
            <button class="btn-secondary btn-xs" data-search-id="${e.id}" title="Arama motorunda ara"><i>search</i></button>
            <button class="btn-secondary btn-xs" data-inc-id="${e.id}" title="İlerlemeyi +1 artır">+1</button>
            <button class="btn-secondary btn-xs" data-done-id="${e.id}" title="Bugün bitirdi olarak işaretle"><i>check_circle</i></button>
          </div>
        </div>`;
    }).join("");
  }

  // Recent Completed
  const recentWrap = $("#dashboardRecentList");
  const recentCompleted = [...completed].sort((a, b) =>
    (b.end_date || b.updated_at).localeCompare(a.end_date || a.updated_at)
  );
  if (!recentCompleted.length) {
    recentWrap.innerHTML = `<div class="empty-state" style="padding:28px 16px"><p>Henüz bitirilen kayıt yok. Bitirdiklerin burada listelenir ve yıl sonu Tier List'e hazır olur.</p></div>`;
  } else {
    recentWrap.innerHTML = recentCompleted.slice(0, 6).map((e) => {
      const cat = CATEGORIES[e.category];
      const days = calcDaysBetween(e.start_date, e.end_date);
      return `
        <div class="mini-row" data-open-id="${e.id}">
          <div class="mini-cover">${renderPosterHtml(e, true)}</div>
          <div class="mini-info">
            <div class="mini-title">${esc(e.title)}</div>
            <div class="mini-meta">
              <span style="color:${cat.color}">${cat.icon} ${cat.singular}</span>
              ${e.end_date ? `<span>• Bitiş: ${formatDateTR(e.end_date)}</span>` : ""}
              ${days ? `<span>(${days} gün)</span>` : ""}
            </div>
          </div>
          <div class="mini-actions">
            ${e.rating > 0 ? `<span class="rating-badge btn-secondary">★ ${formatNumber(e.rating)}</span>` : ""}
            <button class="btn-secondary btn-xs" data-search-id="${e.id}" title="Arama motorunda ara"><i>search</i></button>
          </div>
        </div>`;
    }).join("");
  }

  // Category Overview Grid (6 classic media categories)
  const isEn = state.prefs?.language === "en";
  $("#dashboardCatGrid").innerHTML = CLASSIC_CATEGORIES.map((key) => {
    const cat = CATEGORIES[key];
    const items = state.entries.filter((e) => e.category === key);
    const doneCount = items.filter((e) => e.status === "completed").length;
    const actCount = items.filter((e) => e.status === "in_progress").length;
    return `
      <div class="cat-stat-card" style="--cat-c:${cat.color}" data-goto-cat="${key}">
        <div class="cat-stat-top">
          <span class="cat-stat-name">${cat.icon} ${cat.label}</span>
          <span class="cat-stat-total">${items.length}</span>
        </div>
        <div class="cat-stat-nums">
          <span><i>check_circle</i> ${doneCount} ${isEn ? "done" : "bitti"}</span>
          <span><i>bolt</i> ${actCount} ${isEn ? "active" : "devam"}</span>
        </div>
      </div>`;
  }).join("");
}


/* -------------------- Stats / Year Wrapped View -------------------- */

function renderStats() {
  const year = state.statsYear;
  $("#statsHeading").textContent = year === "all" ? "Tüm Zamanlar Özeti" : `${year} Yıl Özeti`;

  const scoped = state.entries.filter((e) => year === "all" || entryYear(e) === year);
  const completed = scoped.filter((e) => e.status === "completed");
  const rated = scoped.filter((e) => e.rating > 0);
  const avgRating = rated.length
    ? (rated.reduce((s, e) => s + e.rating, 0) / rated.length).toFixed(1)
    : "—";

  const durations = completed
    .map((e) => calcDaysBetween(e.start_date, e.end_date))
    .filter((d) => d !== null);
  const avgDays = durations.length
    ? Math.round(durations.reduce((s, d) => s + d, 0) / durations.length)
    : null;

  const totalGameHours = scoped
    .filter((e) => e.category === "game")
    .reduce((s, e) => s + (Number(e.progress_current) || 0), 0);

  $("#statsKpis").innerHTML = `
    <div class="kpi-card" style="--kpi-color:#10b981">
      <div class="kpi-label"><span>Bitirilen Yapım</span><span><i>check_circle</i></span></div>
      <div class="kpi-value">${completed.length}</div>
      <div class="kpi-foot">Toplam ${scoped.length} kayıt içinde</div>
    </div>
    <div class="kpi-card" style="--kpi-color:#facc15">
      <div class="kpi-label"><span>Ortalama Puan</span><span><i>star</i></span></div>
      <div class="kpi-value">${avgRating}</div>
      <div class="kpi-foot">${scoped.filter((e) => e.favorite).length} favori seçildi</div>
    </div>
    <div class="kpi-card" style="--kpi-color:#38bdf8">
      <div class="kpi-label"><span>Toplam Oyun Süresi</span><span><i>stadia_controller</i></span></div>
      <div class="kpi-value">${formatNumber(totalGameHours)}<small style="font-size:14px;font-weight:600;color:var(--text-muted)"> saat</small></div>
      <div class="kpi-foot">Oyun kategorisindeki süre toplamı</div>
    </div>
    <div class="kpi-card" style="--kpi-color:#a855f7">
      <div class="kpi-label"><span>Ort. Bitirme Süresi</span><span><i>timer</i></span></div>
      <div class="kpi-value">${avgDays !== null ? avgDays + " gün" : "—"}</div>
      <div class="kpi-foot">${durations.length} tarihli tamamlama</div>
    </div>
  `;

  // Monthly bar chart
  const monthCounts = new Array(12).fill(0);
  for (const e of completed) {
    const refDate = e.end_date || e.start_date;
    if (refDate && refDate.length >= 7) {
      const m = parseInt(refDate.slice(5, 7), 10) - 1;
      if (m >= 0 && m < 12) monthCounts[m]++;
    }
  }
  const maxM = Math.max(1, ...monthCounts);
  $("#statsMonthChart").innerHTML = monthCounts.map((c, idx) => {
    const hPct = c > 0 ? Math.max(10, Math.round((c / maxM) * 100)) : 3;
    return `
      <div class="month-col">
        <span class="month-val">${c || ""}</span>
        <div class="month-bar" style="height:${hPct}%;opacity:${c ? 1 : 0.2}"></div>
        <span class="month-lbl">${MONTHS_TR[idx]}</span>
      </div>`;
  }).join("");

  // Category distribution & sum
  const maxCat = Math.max(1, ...Object.keys(CATEGORIES).map((k) => scoped.filter((e) => e.category === k).length));
  $("#statsCatBars").innerHTML = Object.entries(CATEGORIES).map(([k, cat]) => {
    const items = scoped.filter((e) => e.category === k);
    const done = items.filter((e) => e.status === "completed").length;
    const sumProg = items.reduce((s, e) => s + (Number(e.progress_current) || 0), 0);
    const pct = Math.round((items.length / maxCat) * 100);
    return `
      <div class="csb-row">
        <div class="csb-top">
          <span>${cat.icon} <strong>${cat.label}</strong></span>
          <span style="color:var(--text-muted)">${done} bitti / ${items.length} toplam${sumProg > 0 ? ` · ${formatNumber(sumProg)} ${cat.unit}` : ""}</span>
        </div>
        <div class="csb-track"><div class="csb-fill" style="width:${pct}%;background:${cat.color}"></div></div>
      </div>`;
  }).join("");

  // Top Rated
  const topRated = [...scoped]
    .filter((e) => e.rating > 0)
    .sort((a, b) => b.rating - a.rating || Number(b.favorite) - Number(a.favorite))
    .slice(0, 12);
  const topWrap = $("#statsTopRated");
  if (!topRated.length) {
    topWrap.innerHTML = `<div style="color:var(--text-muted);font-size:13px">Bu dönemde henüz puanlanmış kayıt yok.</div>`;
  } else {
    topWrap.innerHTML = topRated.map((e) => {
      const cat = CATEGORIES[e.category];
      return `
        <div class="media-card" style="--card-accent:${cat.color}" data-open-id="${e.id}">
          <div class="card-poster" style="aspect-ratio:2/2.6">
            ${renderPosterHtml(e)}
            <div class="poster-badges-top">
              <span class="cat-tag">${cat.icon}</span>
              <span class="rating-badge">★ ${formatNumber(e.rating)}</span>
            </div>
          </div>
          <div class="card-body" style="padding:8px 10px">
            <div class="card-title" style="font-size:12.5px">${esc(e.title)}</div>
          </div>
        </div>`;
    }).join("");
  }
}


export function bindStatsEvents() {
  $("#statsYearSelect").addEventListener("change", (ev) => {
    state.statsYear = ev.target.value;
    renderStats();
  });

  // Settings — Search Engines (Issue #3)
}

export { renderDashboard, renderStats };
