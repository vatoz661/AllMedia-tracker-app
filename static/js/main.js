/* ============================================================
   Medya Günlüğü — ES Module Entrypoint & Navigation Orchestrator
   ============================================================ */

import {
  CATEGORIES, state, $, $$, esc, todayStr, entryYear, formatNumber, toast, api, actions,
} from "./core.js";
import { loadSearchEngines, showSearchPopoverForEntry, hideSearchPopover, renderSearchEnginesSettings, bindSearchEngineEvents } from "./search_engines.js";
import { renderDashboard, renderStats, bindStatsEvents } from "./dashboard.js";
import { renderLibrary, pauseLibraryRecycler, refreshLibraryRecyclerLayout, openEntryModal, closeEntryModal, uploadCoverFile, bindLibraryEvents } from "./library.js";
import { openEpisodesModal, closeEpisodesModal, bindEpisodeEvents } from "./episodes.js";
import { renderYoutubeView, pauseYoutubeRecycler, openYoutubeModal, closeYoutubeModal, bindYoutubeEvents } from "./youtube.js";
import { loadGifs, renderGifsView, pauseGifsRecycler, openGifModal, closeGifModal, uploadGifFile, bindGifEvents } from "./gifs.js";
import { loadDramas, renderDramasView, openDramaDetail, closeDramaModal, closeDramaEventModal, closeDramaLightbox, uploadDramaCoverFile, uploadDramaEventScreenshotFile, bindDramaEvents } from "./dramas.js";
import { loadAndRenderTierList, pauseTierPoolRecycler, hideQuickTierPopover, bindTierListEvents } from "./tierlist.js";
import { loadAndRenderAwards, closeAwardModal, bindAwardsEvents } from "./awards.js";
import { loadAndRenderCalendar, closeCalendarEventModal, bindCalendarEvents } from "./calendar.js";
import { loadAppPreferences, loadDeviceSyncStatus, loadHltbSyncStatus, runHltbAutoSyncIfEnabled, loadMangadexSyncStatus, runMangadexAutoSyncIfEnabled, loadAnilistSyncStatus, runAnilistAutoSyncIfEnabled, checkForUpdatesUi, openUpdateModal, closeUpdateModal, loadEpisodeSettings, loadMalSyncStatus, runMalAutoSyncIfEnabled, loadCoverSettingsAndAudit, loadBrowserSettings, loadCloudBackupSettings, runAutoCloudBackupIfEnabled, loadSystemLogs, updateMissingReleaseDatesUi, seedSampleData, launchDesktopWidget, bindSettingsEvents } from "./settings.js";
import { applyLanguageToDom } from "./i18n.js";
import { initPluginsRuntime, loadPluginsManager, bindPluginEvents, closeThemeBuilderModal, closePluginConfigModal, closePluginReportModal, closePluginTrustModal, getPluginNavViewMeta, renderPluginNavView } from "./plugins.js";
import { iconHtml } from "./ui.js";
import { debounce } from "./recycler.js";

function getEntryById(id) {
  return state.entryMap?.get(id) || state.entries.find((e) => e.id === id);
}

async function loadEntries() {
  const data = await api("/api/entries");
  const list = data.entries || [];
  const map = new Map();
  for (let i = 0; i < list.length; i++) {
    const e = list[i];
    e._hay = `${e.title || ""} ${e.notes || ""} ${e.platform_meta || ""} ${e.tags || ""}`.toLowerCase();
    map.set(e.id, e);
  }
  state.entries = list;
  state.entryMap = map;
  updateSidebarBadges();
  populateYearSelects();
  renderCurrentView();
}

function setNavBadge(el, count) {
  if (!el) return;
  const n = Number(count) || 0;
  el.textContent = String(n);
  el.classList.toggle("is-zero", n <= 0);
}

function updateSidebarBadges() {
  const classicTotal = state.entries.filter((e) => e.category !== "youtube").length;
  setNavBadge($("#badge-all"), classicTotal);
  setNavBadge($("#group-badge-media"), classicTotal);

  for (const cat of Object.keys(CATEGORIES)) {
    const count = state.entries.filter((e) => e.category === cat).length;
    setNavBadge($(`#badge-${cat}`), count);
  }
  const ytCount = state.entries.filter((e) => e.category === "youtube").length;
  const gifCount = (state.gifs || []).length;
  const dramaCount = (state.dramas || []).length;
  setNavBadge($("#badge-gifs"), gifCount);
  setNavBadge($("#badge-dramas"), dramaCount);
  setNavBadge($("#group-badge-archives"), ytCount + gifCount + dramaCount);
}

const SIDEBAR_COLLAPSE_KEY = "medya_sidebar_collapsed_v1";

function loadCollapsedGroupsMap() {
  try {
    const raw = localStorage.getItem(SIDEBAR_COLLAPSE_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

function saveCollapsedGroupsMap(map) {
  try {
    localStorage.setItem(SIDEBAR_COLLAPSE_KEY, JSON.stringify(map));
  } catch {
    // ignore storage quota errors
  }
}

function setSidebarGroupCollapsed(groupId, collapsed, persist = true) {
  const nav = document.querySelector(`.nav-group[data-nav-group="${groupId}"]`);
  if (!nav) return;
  nav.classList.toggle("collapsed", Boolean(collapsed));
  const btn = nav.querySelector(".nav-group-toggle");
  if (btn) btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
  if (persist) {
    const map = loadCollapsedGroupsMap();
    map[groupId] = Boolean(collapsed);
    saveCollapsedGroupsMap(map);
  }
}

function initSidebarGroups() {
  const map = loadCollapsedGroupsMap();
  $$(".nav-group[data-nav-group]").forEach((nav) => {
    const gid = nav.dataset.navGroup;
    if (map[gid]) setSidebarGroupCollapsed(gid, true, false);
  });
  $$("[data-toggle-group]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const gid = btn.dataset.toggleGroup;
      const nav = btn.closest(".nav-group");
      const next = !nav.classList.contains("collapsed");
      setSidebarGroupCollapsed(gid, next, true);
    });
  });
}

function getAvailableYears() {
  const curYear = String(new Date().getFullYear());
  const years = new Set([curYear]);
  for (const e of state.entries) {
    years.add(entryYear(e));
  }
  return Array.from(years).sort((a, b) => b.localeCompare(a));
}

function populateYearSelects() {
  const years = getAvailableYears();

  // Library year filter
  const libSel = $("#filterYear");
  const prevLib = state.libraryYear;
  libSel.innerHTML = `<option value="all">Tüm Yıllar</option>` +
    years.map((y) => `<option value="${y}">${y}</option>`).join("");
  libSel.value = years.includes(prevLib) || prevLib === "all" ? prevLib : "all";

  // Tier list year filter
  const tierSel = $("#tierYear");
  const prevTier = state.tierYear;
  tierSel.innerHTML = years.map((y) => `<option value="${y}">${y} Yılı</option>`).join("") +
    `<option value="all">Tüm Yıllar</option>`;
  tierSel.value = years.includes(prevTier) || prevTier === "all" ? prevTier : years[0];
  state.tierYear = tierSel.value;

  // Stats year filter
  const statsSel = $("#statsYearSelect");
  const prevStats = state.statsYear;
  statsSel.innerHTML = years.map((y) => `<option value="${y}">${y} Yılı</option>`).join("") +
    `<option value="all">Tüm Zamanlar</option>`;
  statsSel.value = years.includes(prevStats) || prevStats === "all" ? prevStats : years[0];
  state.statsYear = statsSel.value;

  // YouTube year filter
  const ytYearSel = $("#ytYearFilter");
  if (ytYearSel) {
    const prevYt = state.ytYear;
    ytYearSel.innerHTML = `<option value="all">Tüm Yıllar</option>` +
      years.map((y) => `<option value="${y}">${y}</option>`).join("");
    ytYearSel.value = years.includes(prevYt) || prevYt === "all" ? prevYt : "all";
  }
}

/* -------------------- Navigation -------------------- */

function switchView(view, category = null) {
  state.currentView = view;
  if (view === "library" && category !== null) {
    state.libraryCategory = category;
  }

  $$(".view").forEach((v) => v.classList.remove("active"));
  const activeSection = $(`#view-${view}`);
  if (activeSection) activeSection.classList.add("active");

  $$(".sidebar .nav-item").forEach((btn) => {
    const btnView = btn.dataset.view;
    const btnCat = btn.dataset.cat;
    let match = btnView === view;
    if (view === "library") {
      match = btnView === "library" && btnCat === state.libraryCategory;
    }
    btn.classList.toggle("active", match);
    if (match) {
      const parentGroup = btn.closest(".nav-group");
      if (parentGroup?.classList.contains("collapsed")) {
        setSidebarGroupCollapsed(parentGroup.dataset.navGroup, false, true);
      }
    }
  });

  // Update topbar title
  const titleEl = $("#pageTitle");
  const subEl = $("#pageSubtitle");
  if (view === "dashboard") {
    titleEl.innerHTML = "<i>home</i> Genel Bakış";
    subEl.textContent = "Oyun, film, dizi, anime, manga ve kitap yolculuğun";
  } else if (view === "library") {
    if (state.libraryCategory === "all") {
      titleEl.innerHTML = "<i>local_library</i> Tüm Kütüphane";
      subEl.textContent = "Tüm kategorilerdeki kayıtların, tarihlerin ve notların";
    } else {
      const c = CATEGORIES[state.libraryCategory];
      titleEl.innerHTML = `${c.icon} ${c.label}`;
      subEl.textContent = `${c.label} kategorisindeki kayıtların ve notların`;
    }
  } else if (view === "tierlist") {
    titleEl.innerHTML = "<i>trophy</i> Yıl Sonu Tier List";
    subEl.textContent = "Yıl boyunca bitirdiklerini S'den F'ye sırala ve görsel olarak kaydet";
  } else if (view === "calendar") {
    titleEl.innerHTML = "<i>calendar_month</i> Takvim & Aktivite Isı Haritası";
    subEl.textContent = "Yıllık tüketim yoğunluğun, serilerin ve yaklaşan oyun/film/dizi/anime çıkışları";
  } else if (view === "awards") {
    titleEl.innerHTML = "<i>military_tech</i> Yılın Ödülleri";
    subEl.textContent = "The Game Awards tarzında kendi başlıklarını oluştur ve yılın kazananlarını taçlandır";
  } else if (view === "youtube") {
    titleEl.innerHTML = "<i>smart_display</i> YouTube Arşivi";
    subEl.textContent = "Beğendiğin videoları HD thumbnail, puan, etiket ve zaman damgalı notlarla sakla";
  } else if (view === "gifs") {
    titleEl.innerHTML = "<i>gif_box</i> GIF Kasası";
    subEl.textContent = "Favori GIF'lerini yerelde sakla, etiketle, tek tıkla kopyala veya indir";
  } else if (view === "dramas") {
    titleEl.innerHTML = "<i>local_fire_department</i> Drama & Skandal Arşivi";
    subEl.textContent = "Olayları 6 aşamalı zaman çizelgesi, kanıt ekran görüntüleri ve kaynak linkleriyle takip et";
  } else if (view === "stats") {
    titleEl.innerHTML = "<i>bar_chart</i> Yıl Özeti & İstatistikler";
    subEl.textContent = "Aylık tempo, harcanan süreler ve yılın en iyileri";
  } else if (view === "settings") {
    titleEl.innerHTML = "<i>settings</i> Ayarlar & Yedekleme";
    subEl.textContent = "MyAnimeList, medya & kapaklar, arama motorları, tarayıcı ve yedekleme yönetimi";
  } else {
    const plMeta = getPluginNavViewMeta(view);
    if (plMeta) {
      titleEl.innerHTML = `${iconHtml(plMeta.icon, "extension")} ${esc(plMeta.title)}`;
      subEl.textContent = plMeta.subtitle || "";
    }
  }

  // Release off-screen virtualized DOM & decoded image bitmaps from inactive views
  if (view !== "library") pauseLibraryRecycler();
  if (view !== "youtube") pauseYoutubeRecycler();
  if (view !== "gifs") pauseGifsRecycler();
  if (view !== "tierlist") pauseTierPoolRecycler();

  $("#sidebar").classList.remove("open");
  $$("#mobileBottomNav [data-mbn-view]").forEach((b) => {
    b.classList.toggle("active", b.dataset.mbnView === view);
  });
  renderCurrentView();
}

function renderCurrentView() {
  if (state.currentView === "dashboard") renderDashboard();
  else if (state.currentView === "library") renderLibrary();
  else if (state.currentView === "calendar") loadAndRenderCalendar();
  else if (state.currentView === "tierlist") loadAndRenderTierList();
  else if (state.currentView === "awards") loadAndRenderAwards();
  else if (state.currentView === "youtube") renderYoutubeView();
  else if (state.currentView === "gifs") renderGifsView();
  else if (state.currentView === "dramas") renderDramasView();
  else if (state.currentView === "stats") renderStats();
  else if (state.currentView === "settings") {
    loadAppPreferences();
    renderSearchEnginesSettings();
    loadMalSyncStatus();
    loadAnilistSyncStatus();
    loadHltbSyncStatus();
    loadMangadexSyncStatus();
    loadPluginsManager();
    loadEpisodeSettings();
    loadCoverSettingsAndAudit();
    loadBrowserSettings();
    loadDeviceSyncStatus();
    checkForUpdatesUi({ force: false, silent: true });
    loadCloudBackupSettings();
    loadSystemLogs();
    updateMissingReleaseDatesUi();
  } else {
    renderPluginNavView(state.currentView);
  }
  if (state.prefs?.language === "en") {
    applyLanguageToDom("en");
  }
}


// Wire decoupled cross-module actions
Object.assign(actions, {
  loadEntries,
  loadGifs,
  loadDramas,
  loadSearchEngines,
  loadEpisodeSettings,
  switchView,
  renderCurrentView,
  refreshLibraryRecyclerLayout,
  updateSidebarBadges,
  getAvailableYears,
  openEntryModal,
  openYoutubeModal,
  openEpisodesModal,
  openDramaDetail,
  seedSampleData,
});

function bindCoreEvents() {
  initSidebarGroups();
  $$(".sidebar .nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      switchView(btn.dataset.view, btn.dataset.cat ?? null);
    });
  });

  $("#btnToggleSidebar").addEventListener("click", () => {
    $("#sidebar").classList.toggle("open");
  });

  $("#btnNewEntry").addEventListener("click", () => openEntryModal());
  $("#btnDashAddActive").addEventListener("click", () => openEntryModal());
  $("#btnDashSeeAll").addEventListener("click", () => switchView("library", "all"));
  $("#btnLaunchWidgetTop").addEventListener("click", launchDesktopWidget);
  $("#btnQuickAwards").addEventListener("click", () => switchView("awards"));
  $("#btnQuickTierList").addEventListener("click", () => switchView("tierlist"));

  // Global search (debounced for 1,000+ libraries)
  const debouncedGlobalSearch = debounce(() => {
    if (state.currentView !== "library" && state.searchQuery.trim()) {
      switchView("library", "all");
    } else if (state.currentView === "library") {
      renderLibrary();
    }
  }, 110);
  $("#globalSearch").addEventListener("input", (ev) => {
    state.searchQuery = ev.target.value;
    debouncedGlobalSearch();
  });

  // Keyboard shortcuts (Ctrl+K search, Esc close modal)
  document.addEventListener("keydown", (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") {
      ev.preventDefault();
      $("#globalSearch").focus();
      $("#globalSearch").select();
    } else if (ev.key === "Escape") {
      closeEntryModal();
      closeCalendarEventModal();
      closeYoutubeModal();
      closeGifModal();
      closeDramaLightbox();
      closeDramaEventModal();
      closeDramaModal();
      closeEpisodesModal();
      closeAwardModal();
      closeThemeBuilderModal();
      closePluginConfigModal();
      closePluginReportModal();
      closePluginTrustModal();
      closeUpdateModal();
      hideQuickTierPopover();
      hideSearchPopover();
    }
  });

  // Close popovers on outside click
  document.addEventListener("click", (ev) => {
    const pop = $("#quickTierPopover");
    if (pop.style.display === "block" && !pop.contains(ev.target)) {
      hideQuickTierPopover();
    }
    const spop = $("#searchEnginePopover");
    if (spop.style.display === "block" && !spop.contains(ev.target)) {
      hideSearchPopover();
    }
  });

  $(".main-area").addEventListener("click", async (ev) => {
    const epBtn = ev.target.closest("[data-ep-id]");
    if (epBtn) {
      ev.stopPropagation();
      openEpisodesModal(Number(epBtn.dataset.epId));
      return;
    }

    const searchBtn = ev.target.closest("[data-search-id]");
    if (searchBtn) {
      ev.stopPropagation();
      const id = Number(searchBtn.dataset.searchId);
      const entry = getEntryById(id);
      if (entry) showSearchPopoverForEntry(entry, ev.clientX, ev.clientY);
      return;
    }

    const favBtn = ev.target.closest("[data-fav-id]");
    if (favBtn) {
      ev.stopPropagation();
      const id = Number(favBtn.dataset.favId);
      const entry = getEntryById(id);
      if (!entry) return;
      try {
        await api(`/api/entries/${id}`, {
          method: "PATCH",
          body: JSON.stringify({ favorite: !entry.favorite }),
        });
        await loadEntries();
      } catch (err) { toast(err.message, "error"); }
      return;
    }

    const incBtn = ev.target.closest("[data-inc-id]");
    if (incBtn) {
      ev.stopPropagation();
      const id = Number(incBtn.dataset.incId);
      const entry = getEntryById(id);
      if (!entry) return;
      const nextVal = (Number(entry.progress_current) || 0) + 1;
      try {
        await api(`/api/entries/${id}`, {
          method: "PATCH",
          body: JSON.stringify({ progress_current: nextVal }),
        });
        toast(`${entry.title}: ${formatNumber(nextVal)} ${entry.progress_unit}`, "success");
        await loadEntries();
      } catch (err) { toast(err.message, "error"); }
      return;
    }

    const doneBtn = ev.target.closest("[data-done-id]");
    if (doneBtn) {
      ev.stopPropagation();
      const id = Number(doneBtn.dataset.doneId);
      const entry = getEntryById(id);
      if (!entry) return;
      const patch = { status: "completed", end_date: entry.end_date || todayStr() };
      if (entry.progress_total > 0 && entry.progress_current < entry.progress_total) {
        patch.progress_current = entry.progress_total;
      }
      try {
        await api(`/api/entries/${id}`, {
          method: "PATCH",
          body: JSON.stringify(patch),
        });
        toast(`Tebrikler!"${entry.title}"bitirildi`, "success");
        await loadEntries();
      } catch (err) { toast(err.message, "error"); }
      return;
    }

    const gotoCat = ev.target.closest("[data-goto-cat]");
    if (gotoCat) {
      switchView("library", gotoCat.dataset.gotoCat);
      return;
    }

    const openCard = ev.target.closest("[data-open-id]");
    if (openCard) {
      const id = Number(openCard.dataset.openId);
      const entry = getEntryById(id);
      if (entry) openEntryModal(entry);
    }
  });

  // Modal events

  document.addEventListener("paste", (ev) => {
    const entryOpen = $("#entryModal").classList.contains("open");
    const gifOpen = $("#gifModal").classList.contains("open");
    const dramaOpen = $("#dramaModal")?.classList.contains("open");
    const dramaEvOpen = $("#dramaEventModal")?.classList.contains("open");
    if (!entryOpen && !gifOpen && !dramaOpen && !dramaEvOpen) return;
    const items = ev.clipboardData?.items || [];
    for (const item of items) {
      if (item.type.startsWith("image/")) {
        const file = item.getAsFile();
        if (file) {
          if (dramaEvOpen) uploadDramaEventScreenshotFile(file);
          else if (dramaOpen) uploadDramaCoverFile(file);
          else if (gifOpen) uploadGifFile(file);
          else uploadCoverFile(file);
        }
        break;
      }
    }
  });
  // Mobile Bottom Nav + Android Hardware Back & Share-to-App Bridge
  $$("#mobileBottomNav [data-mbn-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const v = btn.dataset.mbnView;
      switchView(v, v === "library" ? "all" : null);
    });
  });
  $("#btnMobileAdd")?.addEventListener("click", () => {
    if (state.currentView === "youtube") openYoutubeModal(null);
    else if (state.currentView === "gifs") openGifModal(null);
    else openEntryModal(null);
  });
  $("#btnMobileDrawer")?.addEventListener("click", () => {
    $("#sidebar")?.classList.toggle("open");
  });

  window.__medyaHandleBackPress = () => {
    if ($("#sidebar")?.classList.contains("open")) {
      $("#sidebar").classList.remove("open");
      return true;
    }
    const openModal = document.querySelector(".modal-backdrop.open");
    if (openModal) {
      closeEntryModal();
      closeEpisodesModal();
      closeAwardModal();
      closeCalendarEventModal();
      closeYoutubeModal();
      closeGifModal();
      closeDramaModal();
      closeDramaEventModal();
      closeDramaLightbox();
      closeThemeBuilderModal();
      closePluginConfigModal();
      closePluginReportModal();
      closePluginTrustModal();
      closeUpdateModal();
      return true;
    }
    if (state.currentView !== "dashboard") {
      switchView("dashboard");
      return true;
    }
    return false;
  };

  window.__medyaHandleAndroidShare = (rawText) => {
    const text = String(rawText || "").trim();
    if (!text) return;
    const urlMatch = text.match(/https?:\/\/\S+/i);
    const sharedUrl = urlMatch ? urlMatch[0] : "";
    if (/youtube\.com|youtu\.be/i.test(sharedUrl)) {
      switchView("youtube");
      openYoutubeModal(null);
      const inp = $("#ytUrlInput");
      if (inp) {
        inp.value = sharedUrl;
        $("#btnYtResolve")?.click();
      }
      return;
    }
    if (/\.gif(\?|$)|tenor\.com|giphy\.com/i.test(sharedUrl)) {
      switchView("gifs");
      openGifModal(null);
      const inp = $("#gifRemoteUrl");
      if (inp) {
        inp.value = sharedUrl;
        $("#btnGifCacheUrl")?.click();
      }
      return;
    }
    openEntryModal(null);
    const searchInp = $("#onlineSearchInput");
    if (searchInp) {
      searchInp.value = sharedUrl || text;
      if (/novelupdates\.com/i.test(sharedUrl)) {
        const catBtn = document.querySelector('#categoryPicker [data-cat="book"]');
        catBtn?.click();
      }
      $("#btnOnlineSearch")?.click();
    }
  };
}

function bindFrontendErrorLogging() {
  let reportedCount = 0;
  const sendClientLog = (message, detail = "") => {
    if (reportedCount >= 20 || !message) return;
    reportedCount += 1;
    try {
      const csrf = document.querySelector('meta[name="medya-csrf"]')?.getAttribute("content") || "";
      const headers = { "Content-Type": "application/json" };
      if (csrf) headers["X-Medya-Token"] = csrf;
      fetch("/api/logs/client", {
        method: "POST",
        headers,
        body: JSON.stringify({ level: "ERROR", message: String(message).slice(0, 400), detail: String(detail).slice(0, 1000) }),
      }).catch(() => {});
    } catch {
      // never loop
    }
  };
  window.addEventListener("error", (ev) => {
    const loc = ev.filename ? `${ev.filename}:${ev.lineno || 0}` : "";
    sendClientLog(ev.message || "JS hatası", ev.error?.stack || loc);
  });
  window.addEventListener("unhandledrejection", (ev) => {
    const reason = ev.reason;
    const msg = reason?.message || String(reason || "Yakalanmayan Promise hatası");
    sendClientLog(`Promise hatası: ${msg}`, reason?.stack || "");
  });
}

function syncResponsiveSidebar() {
  const w = window.innerWidth || 1280;
  // Below mobile drawer breakpoint, sidebar is off-canvas drawer — never mini-rail
  if (w <= 980) {
    document.body.classList.remove("sidebar-mini");
    return;
  }
  const userChoice = localStorage.getItem("medya_sidebar_mini"); // "1" | "0" | null
  const layoutMode = state.prefs?.layout_mode || "auto";
  const autoMini = state.prefs?.auto_mini_sidebar !== false;

  if (userChoice === "1") {
    document.body.classList.add("sidebar-mini");
  } else if (userChoice === "0") {
    document.body.classList.remove("sidebar-mini");
  } else if (autoMini && (w <= 1180 || (layoutMode === "compact" && w <= 1366))) {
    document.body.classList.add("sidebar-mini");
  } else {
    document.body.classList.remove("sidebar-mini");
  }
}

function initPanelMinimizeButtons() {
  let saved = {};
  try {
    saved = JSON.parse(localStorage.getItem("medya_min_panels") || "{}") || {};
  } catch {
    saved = {};
  }
  document.querySelectorAll(".panel > .panel-header").forEach((hdr, idx) => {
    if (hdr.querySelector(".panel-min-btn")) return;
    const panel = hdr.parentElement;
    if (!panel) return;
    const secId = panel.closest("section[id]")?.id || "sec";
    const key = panel.id || `${secId}_p${idx}`;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "panel-min-btn";
    btn.setAttribute("aria-label", "Paneli küçült / genişlet");
    btn.title = "Küçült / Genişlet";

    const syncBtn = (isMin) => {
      panel.classList.toggle("is-minimized", isMin);
      btn.setAttribute("aria-expanded", isMin ? "false" : "true");
      btn.textContent = isMin ? "□" : "_";
      btn.title = isMin ? "Paneli genişlet" : "Paneli küçült";
    };

    syncBtn(Boolean(saved[key]));

    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const next = !panel.classList.contains("is-minimized");
      syncBtn(next);
      saved[key] = next;
      try {
        localStorage.setItem("medya_min_panels", JSON.stringify(saved));
      } catch { /* ignore */ }
    });

    // Keep existing right-side header buttons grouped cleanly alongside minimize button
    const extraBtns = Array.from(hdr.children).filter((el) => el.tagName === "BUTTON" || el.classList.contains("settings-actions"));
    let rightWrap = hdr.querySelector(".panel-header-actions");
    if (!rightWrap) {
      rightWrap = document.createElement("div");
      rightWrap.className = "panel-header-actions";
      for (const eb of extraBtns) rightWrap.appendChild(eb);
      hdr.appendChild(rightWrap);
    }
    rightWrap.appendChild(btn);
  });
}

function bindResponsiveShellEvents() {
  initPanelMinimizeButtons();
  const btn = $("#btnCollapseSidebar");
  if (btn) {
    btn.addEventListener("click", () => {
      const nextMini = !document.body.classList.contains("sidebar-mini");
      document.body.classList.toggle("sidebar-mini", nextMini);
      try {
        localStorage.setItem("medya_sidebar_mini", nextMini ? "1" : "0");
      } catch { /* ignore */ }
      requestAnimationFrame(() => refreshLibraryRecyclerLayout());
    });
  }
  let resizeTimer = 0;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      syncResponsiveSidebar();
      refreshLibraryRecyclerLayout();
    }, 90);
  }, { passive: true });
  actions.syncResponsiveSidebar = syncResponsiveSidebar;
  syncResponsiveSidebar();
}

async function init() {
  bindFrontendErrorLogging();
  bindCoreEvents();
  bindResponsiveShellEvents();
  bindLibraryEvents();
  bindEpisodeEvents();
  bindTierListEvents();
  bindAwardsEvents();
  bindCalendarEvents();
  bindStatsEvents();
  bindSearchEngineEvents();
  bindYoutubeEvents();
  bindGifEvents();
  bindDramaEvents();
  bindSettingsEvents();
  bindPluginEvents();

  try {
    const prefs = await loadAppPreferences();
    if (prefs?.default_library_mode) state.libraryMode = prefs.default_library_mode;
    if (prefs?.default_library_sort) state.librarySort = prefs.default_library_sort;
    await initPluginsRuntime();
    await loadSearchEngines();
    await loadGifs();
    await loadDramas();
    await loadEntries();
    if (prefs?.startup_view && prefs.startup_view !== "dashboard") {
      switchView(prefs.startup_view, prefs.startup_view === "library" ? "all" : null);
    }
    // Optional non-blocking MAL auto-sync, opt-in cloud auto-backup & silent GitHub update check
    runMalAutoSyncIfEnabled();
    runAnilistAutoSyncIfEnabled();
    runHltbAutoSyncIfEnabled();
    runMangadexAutoSyncIfEnabled();
    runAutoCloudBackupIfEnabled();
    setTimeout(() => checkForUpdatesUi({ force: false, silent: true }), 1400);
  } catch (err) {
    toast("Sunucuya bağlanılamadı: " + err.message, "error");
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
