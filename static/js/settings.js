/* ============================================================
   Ayarlar, MAL Senkronizasyon, TMDB, Yedekleme & Uygulama Kontrolü
   ============================================================ */

import { CATEGORIES, state, $, $$, esc, todayStr, getStatusLabel, openExternalUrlRaw, toast, api, actions } from "./core.js";
import { applyAppPreferences } from "./i18n.js";

let browserInfoCache = {
  installed_browsers: [],
  default_browser_hint: "",
  has_pywebview: false,
  settings: {
    app_window_engine: "auto",
    app_browser: "auto",
    external_browser: "system",
    oauth_browser: "system",
  },
};

let malOauthPollTimer = null;
let malDefaultRedirectCache = "http://127.0.0.1:47829/callback";
let mediaMissingCoversCount = 0;
let mediaMissingDatesCount = 0;
let activeCloudProvider = "local_folder";
let gdrivePollTimer = null;

function switchSyncSubTab(subKey) {
  const valid = new Set(["mal", "anilist", "hltb", "mangadex"]);
  const next = valid.has(subKey) ? subKey : "mal";
  $$("#syncSubTabs .sync-subtab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.syncSubtab === next);
  });
  $$("#settings-pane-sync .sync-subpane").forEach((pane) => {
    pane.classList.toggle("active", pane.dataset.syncSubpane === next);
  });
  try {
    localStorage.setItem("medya_sync_subtab", next);
  } catch {
    // ignore storage errors
  }
}

function switchSettingsTab(tabKey) {
  if (tabKey === "mal" || tabKey === "anilist" || tabKey === "hltb" || tabKey === "mangadex") {
    switchSyncSubTab(tabKey);
    tabKey = "sync";
  }
  const valid = new Set(["general", "sync", "plugins", "media", "search", "app", "device_sync", "data", "logs"]);
  const next = valid.has(tabKey) ? tabKey : "general";
  $$("#settingsNav .settings-nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.settingsTab === next);
  });
  $$("#view-settings .settings-pane").forEach((pane) => {
    pane.classList.toggle("active", pane.dataset.settingsPane === next);
  });
  try {
    localStorage.setItem("medya_settings_tab", next);
  } catch {
    // ignore storage errors
  }
}

function renderAppPreferencesUi() {
  const p = state.prefs || {};
  $$("#prefLangPicker [data-pref-lang]").forEach((b) => b.classList.toggle("active", b.dataset.prefLang === (p.language || "tr")));
  $$("#prefThemePicker [data-pref-theme]").forEach((b) => b.classList.toggle("active", b.dataset.prefTheme === (p.theme || "dark")));
  $$("#prefDensityPicker [data-pref-density]").forEach((b) => b.classList.toggle("active", b.dataset.prefDensity === (p.card_density || "normal")));
  $$("#prefFontScalePicker [data-pref-font]").forEach((b) => b.classList.toggle("active", b.dataset.prefFont === (p.font_scale || "normal")));
  $$("#prefLayoutModePicker [data-pref-layout]").forEach((b) => b.classList.toggle("active", b.dataset.prefLayout === (p.layout_mode || "auto")));
  if ($("#prefAutoMiniSidebar")) $("#prefAutoMiniSidebar").checked = p.auto_mini_sidebar !== false;
  if ($("#prefReduceMotion")) $("#prefReduceMotion").checked = Boolean(p.reduce_motion);
  if ($("#prefStartupView")) $("#prefStartupView").value = p.startup_view || "dashboard";
  if ($("#prefLibMode")) $("#prefLibMode").value = p.default_library_mode || "grid";
  if ($("#prefLibSort")) $("#prefLibSort").value = p.default_library_sort || "updated_desc";
  if ($("#prefDateFormat")) $("#prefDateFormat").value = p.date_format || "tr_short";
  if ($("#prefRatingScale")) $("#prefRatingScale").value = p.rating_scale || "ten";
  if ($("#prefConfirmDelete")) $("#prefConfirmDelete").checked = p.confirm_delete !== false;
}

async function loadAppPreferences() {
  try {
    const res = await api("/api/settings/preferences");
    if (res?.preferences) {
      applyAppPreferences(res.preferences);
      renderAppPreferencesUi();
    }
  } catch {
    renderAppPreferencesUi();
  }
  return state.prefs;
}

async function updateAppPreferences(patch, silent = false) {
  const merged = { ...state.prefs, ...patch };
  applyAppPreferences(merged);
  renderAppPreferencesUi();
  try {
    const res = await api("/api/settings/preferences", {
      method: "PUT",
      body: JSON.stringify({ preferences: merged }),
    });
    if (res?.preferences) {
      applyAppPreferences(res.preferences);
      renderAppPreferencesUi();
    }
    actions.refreshLibraryRecyclerLayout?.();
    actions.renderCurrentView?.();
    if (!silent) {
      toast(merged.language === "en" ? "Preferences saved ✓" : "Ayarlar kaydedildi ✓", "success");
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

function updateMediaNavBadge() {
  const el = $("#navBadgeMedia");
  if (!el) return;
  const total = (Number(mediaMissingCoversCount) || 0) + (Number(mediaMissingDatesCount) || 0);
  if (total > 0) {
    el.textContent = total > 99 ? "99+" : String(total);
    el.style.display = "inline-flex";
    el.title = `${mediaMissingCoversCount} kapak yükseltilebilir, ${mediaMissingDatesCount} çıkış tarihi eksik`;
  } else {
    el.style.display = "none";
  }
}

function escOpt(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function loadBrowserSettings() {
  try {
    const res = await api("/api/settings/browsers");
    browserInfoCache = {
      installed_browsers: Array.isArray(res.installed_browsers) ? res.installed_browsers : [],
      default_browser_hint: res.default_browser_hint || "",
      has_pywebview: Boolean(res.has_pywebview),
      settings: { ...browserInfoCache.settings, ...(res.settings || {}) },
    };
    const installed = browserInfoCache.installed_browsers;
    const summaryEl = $("#detectedBrowsersSummary");
    if (summaryEl) {
      const names = installed.map((b) => {
        const tag = b.id === browserInfoCache.default_browser_hint ? " ★" : "";
        return `${b.name}${tag}`;
      });
      const wvText = browserInfoCache.has_pywebview ? " · WebView2 hazır ✓" : "";
      summaryEl.textContent = names.length
        ?`Algılananlar (${names.length}): ${names.join(", ")}${wvText}`
        : `Özel tarayıcı algılanmadı (Sistem varsayılanı kullanılacak${wvText})`;
    }

    const cfg = browserInfoCache.settings;
    if ($("#setAppWindowEngine")) {
      $("#setAppWindowEngine").value = cfg.app_window_engine || "auto";
    }
    const appSel = $("#setAppBrowser");
    if (appSel) {
      appSel.innerHTML =
        `<option value="auto">Otomatik Algıla</option>` +
        installed.map((b) => `<option value="${escOpt(b.id)}">${escOpt(b.name)} (${b.family === "gecko" ? "Gecko" : "Chromium"})</option>`).join("");
      appSel.value = cfg.app_browser || "auto";
    }
    const extSel = $("#setExternalBrowser");
    if (extSel) {
      extSel.innerHTML =
        `<option value="system">Sistem Varsayılan Tarayıcısı</option>` +
        installed.map((b) => `<option value="${escOpt(b.id)}">${escOpt(b.name)}</option>`).join("");
      extSel.value = cfg.external_browser || "system";
    }
    const oauthSel = $("#setOauthBrowser");
    if (oauthSel) {
      oauthSel.innerHTML =
        `<option value="system"> Sistem Varsayılan Tarayıcısı (Önerilen — Mevcut Oturum &amp; reCAPTCHA Uyumlu)</option>`+
        installed.map((b) => `<option value="${escOpt(b.id)}">${escOpt(b.name)} (Normal Profil — Mevcut Oturum)</option>`).join("") +
        `<option value="chromium_clean"> İzole Chromium Penceresi (İsteğe Bağlı — Çerezsiz)</option>`+
        `<option value="webview"> Dahili WebView2 Penceresi (İsteğe Bağlı — Çerezsiz)</option>`;
      const savedOauth = (!cfg.oauth_browser || cfg.oauth_browser === "auto") ? "system" : cfg.oauth_browser;
      oauthSel.value = savedOauth;
    }
    return browserInfoCache;
  } catch {
    return browserInfoCache;
  }
}

async function saveBrowserSettings() {
  const payload = {
    app_window_engine: $("#setAppWindowEngine")?.value || "auto",
    app_browser: $("#setAppBrowser")?.value || "auto",
    external_browser: $("#setExternalBrowser")?.value || "system",
    oauth_browser: $("#setOauthBrowser")?.value || "system",
  };
  try {
    await api("/api/settings/browsers", {
      method: "PUT",
      body: JSON.stringify({ settings: payload }),
    });
    await loadBrowserSettings();
    toast("Tarayıcı ve pencere ayarları kaydedildi ✓", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadEpisodeSettings() {
  try {
    const res = await api("/api/settings/episodes");
    if (res.settings) {
      state.epSettings = { ...state.epSettings, ...res.settings };
    }
    if ($("#setEpTitles")) {
      $("#setEpTitles").checked = state.epSettings.fetch_titles !== false;
      $("#setEpDates").checked = state.epSettings.fetch_dates_runtime !== false;
      $("#setEpFiller").checked = state.epSettings.fetch_filler !== false;
      $("#setTmdbKey").value = state.epSettings.tmdb_api_key || "";
      $("#setTmdbLang").value = state.epSettings.tmdb_language || "tr-TR";
    }
  } catch {
    // ignore
  }
}

async function saveEpisodeSettings() {
  const payload = {
    fetch_titles: $("#setEpTitles").checked,
    fetch_dates_runtime: $("#setEpDates").checked,
    fetch_filler: $("#setEpFiller").checked,
    tmdb_api_key: $("#setTmdbKey").value.trim(),
    tmdb_language: $("#setTmdbLang").value,
  };
  try {
    const res = await api("/api/settings/episodes", {
      method: "PUT",
      body: JSON.stringify({ settings: payload }),
    });
    state.epSettings = res.settings;
    toast("Bölüm detay ayarları kaydedildi ✓", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadMalSyncStatus() {
  try {
    const s = await api("/api/sync/mal/status");
    if (s.username && !$("#malUsernameInput").value) {
      $("#malUsernameInput").value = s.username;
    }
    const apiCfg = s.api || {};
    const badge = $("#malStatusBadge");
    const modeTag = $("#malApiModeTag");
    const pullHint = $("#malPullEngineHint");
    const defaultRedirect = apiCfg.default_redirect_uri || "http://127.0.0.1:47829/callback";
    malDefaultRedirectCache = defaultRedirect;
    const sourceLabel = apiCfg.client_source === "builtin"
      ? "Ortak Uygulama"
      : (apiCfg.client_source === "custom" ? "Özel Client ID" : "");

    if (apiCfg.oauth_connected) {
      badge.textContent = `OAuth2 Bağlı${apiCfg.oauth_username ? ` (@${apiCfg.oauth_username})` : ""} · ${s.linked_count} kayıt`;
      if (modeTag) {
        modeTag.textContent = `Bağlı${apiCfg.oauth_username ?`(@${apiCfg.oauth_username})` : ""}${sourceLabel ?` · ${sourceLabel}` : ""}`;
        modeTag.className = "mal-api-mode-tag is-active";
      }
      if (pullHint) pullHint.textContent = "(Resmi MAL API v2 · OAuth2 aktif)";
    } else if (apiCfg.has_client_id) {
      badge.textContent = `Tek Tık Bağlantı Hazır · ${s.linked_count} kayıt${s.last_sync ? ` · Son: ${s.last_sync.slice(0, 16)}` : ""}`;
      if (modeTag) {
        modeTag.textContent = apiCfg.client_source === "builtin"
          ?"Tek Tık Bağlantı Hazır (Ortak Uygulama)"
          : `API v2 Hazır (${apiCfg.client_id_preview})`;
        modeTag.className = "mal-api-mode-tag is-active";
      }
      if (pullHint) pullHint.textContent = "(Resmi MAL API v2 aktif)";
    } else {
      badge.textContent = s.linked_count > 0
        ? `${s.linked_count} MAL kaydı bağlı${s.last_sync ? ` · Son: ${s.last_sync.slice(0, 16)}` : ""}`
        : "API'siz / API v2 Hazır";
      if (modeTag) {
        modeTag.textContent = "Ortak Client ID bekleniyor (API'siz mod aktif)";
        modeTag.className = "mal-api-mode-tag";
      }
      if (pullHint) pullHint.textContent = "(API'siz Public mod — Client ID eklenince API v2'ye geçer)";
    }

    const dotMal = $("#navDotMal");
    if (dotMal) {
      dotMal.className = "snav-dot" + (apiCfg.oauth_connected ? " is-connected" : (apiCfg.has_client_id ? " is-ready" : ""));
      dotMal.title = apiCfg.oauth_connected
        ? `OAuth2 Bağlı (@${apiCfg.oauth_username || "MAL"})`
        : (apiCfg.has_client_id ? "MAL API v2 Hazır" : "API'siz mod");
    }

    const chip = $("#malConnectedAccountChip");
    if (chip) {
      if (apiCfg.oauth_connected) {
        chip.textContent = ` @${apiCfg.oauth_username || "MyAnimeList"}${sourceLabel ?` · ${sourceLabel}` : ""}`;
        chip.style.display = "inline-flex";
      } else {
        chip.style.display = "none";
      }
    }

    const setupHint = $("#malSetupHintBox");
    if (setupHint) {
      setupHint.style.display = (!apiCfg.has_client_id && !apiCfg.oauth_connected) ? "flex" : "none";
    }
    const advDetails = $("#malAdvancedDetails");
    if (advDetails && !advDetails.dataset.userToggled) {
      advDetails.open = !apiCfg.has_client_id && !apiCfg.oauth_connected;
    }

    if ($("#malApiClientId")) {
      if (apiCfg.has_custom_client_id) {
        $("#malApiClientId").placeholder = `Özel Client ID kayıtlı (${apiCfg.client_id_preview}) — değiştirmek için yenisini yaz`;
      } else if (apiCfg.has_builtin_client_id) {
        $("#malApiClientId").placeholder = "Ortak uygulama Client ID'si aktif (istersen kendi özel ID'ni yazabilirsin)";
      } else {
        $("#malApiClientId").placeholder = "MAL Client ID (App Type: other)...";
      }
    }
    if ($("#malApiClientSecret")) {
      $("#malApiClientSecret").placeholder = apiCfg.has_client_secret
        ? "Client Secret kayıtlı (değiştirmek için yenisini yaz)"
        : "Client Secret (Opsiyonel — 'Other' app ise boş bırak)";
    }
    if ($("#malApiIncSynopsis")) $("#malApiIncSynopsis").checked = apiCfg.include_synopsis !== false;
    if ($("#malApiAutoStart")) $("#malApiAutoStart").checked = Boolean(apiCfg.auto_sync_on_start);
    if ($("#malApiTwoWay")) {
      $("#malApiTwoWay").checked = Boolean(apiCfg.two_way_push_on_edit);
      $("#malApiTwoWay").disabled = !apiCfg.oauth_connected;
    }
    if ($("#malRedirectUriInput")) {
      const effectiveUri = apiCfg.redirect_uri || defaultRedirect;
      $("#malRedirectUriInput").value = effectiveUri;
      if ($("#btnResetMalRedirect")) {
        $("#btnResetMalRedirect").style.display = effectiveUri !== defaultRedirect ? "inline-flex" : "none";
      }
    }
    if ($("#btnClearMalSecret")) {
      $("#btnClearMalSecret").style.display = apiCfg.has_client_secret ? "inline-flex" : "none";
    }
    if ($("#btnClearMalApi")) {
      $("#btnClearMalApi").style.display = (apiCfg.has_custom_client_id || apiCfg.has_client_secret || apiCfg.oauth_connected) ? "inline-flex" : "none";
    }
    if ($("#btnMalOpenLogin")) {
      $("#btnMalOpenLogin").style.display = apiCfg.oauth_connected ? "none" : "inline-flex";
    }
    if ($("#btnMalOauthConnect")) {
      $("#btnMalOauthConnect").style.display = apiCfg.oauth_connected ? "none" : "inline-flex";
    }
    if ($("#btnMalSyncAll")) {
      $("#btnMalSyncAll").style.display = apiCfg.oauth_connected ? "inline-flex" : "none";
    }
    if ($("#btnMalPushAll")) {
      $("#btnMalPushAll").style.display = apiCfg.oauth_connected ? "inline-flex" : "none";
    }
    if ($("#btnMalOauthDisconnect")) {
      $("#btnMalOauthDisconnect").style.display = apiCfg.oauth_connected ? "inline-flex" : "none";
    }

    const fillBar = $("#malCoverFillBar");
    if (s.missing_covers > 0) {
      fillBar.style.display = "flex";
      $("#malMissingCoverText").textContent = `${s.missing_covers} MAL kaydında kapak eksik`;
    } else {
      fillBar.style.display = "none";
    }
    return s;
  } catch {
    return null;
  }
}

async function saveMalApiSettings(silent = false) {
  const rawRedirect = ($("#malRedirectUriInput")?.value || "").trim();
  // Varsayılan sabit OAuth portu (127.0.0.1:47829/callback) ile aynıysa boş kaydet ki sistem varsayılanı korunsun
  const persistedRedirect = rawRedirect === malDefaultRedirectCache ? "" : rawRedirect;
  const payload = {
    include_synopsis: $("#malApiIncSynopsis")?.checked !== false,
    auto_sync_on_start: Boolean($("#malApiAutoStart")?.checked),
    two_way_push_on_edit: Boolean($("#malApiTwoWay")?.checked),
    redirect_uri: persistedRedirect,
  };
  const cid = ($("#malApiClientId")?.value || "").trim();
  const csec = ($("#malApiClientSecret")?.value || "").trim();
  if (cid) payload.client_id = cid;
  if (csec) payload.client_secret = csec;

  try {
    await api("/api/settings/mal-api", {
      method: "PUT",
      body: JSON.stringify({ settings: payload }),
    });
    if ($("#malApiClientId")) $("#malApiClientId").value = "";
    if ($("#malApiClientSecret")) $("#malApiClientSecret").value = "";
    await loadMalSyncStatus();
    if (!silent) toast("MAL API v2 ayarları kaydedildi ✓", "success");
    return true;
  } catch (err) {
    toast(err.message, "error");
    return false;
  }
}

async function clearMalClientSecretOnly() {
  try {
    await api("/api/settings/mal-api", {
      method: "PUT",
      body: JSON.stringify({ settings: { clear_client_secret: true } }),
    });
    if ($("#malApiClientSecret")) $("#malApiClientSecret").value = "";
    await loadMalSyncStatus();
    toast("Client Secret temizlendi ('Other' MAL uygulaması hazır) ✓", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function exportMalXml(mediaType) {
  const kind = mediaType === "manga" ? "Manga" : "Anime";
  try {
    const res = await api(`/api/sync/mal/export-xml?type=${encodeURIComponent(mediaType)}&format=json`);
    const blob = new Blob([res.xml], { type: "application/xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = res.filename || `mal_${mediaType}.xml`;
    a.click();
    URL.revokeObjectURL(url);
    const skipNote = res.skipped_unlinked > 0
      ? ` (${res.skipped_unlinked} kayıt MAL ID'siz olduğu için atlandı)`
      : "";
    showMalResult(
      `<i>check_circle</i> ${res.exported_count} MAL ${kind} kaydı "${res.filename}" olarak indirildi${skipNote}! Bu dosyayı OAuth2 gerekmeden doğrudan myanimelist.net/import.php sayfasına yükleyebilirsin.`,
      false
    );
    toast(`${res.exported_count} ${kind} MAL XML olarak indirildi`, "success");
  } catch (err) {
    showMalResult(` ${err.message}`, true);
    toast(err.message, "error");
  }
}

async function testMalApiConnection() {
  const cidTyped = ($("#malApiClientId")?.value || "").trim();
  const csecTyped = ($("#malApiClientSecret")?.value || "").trim();
  if (cidTyped || csecTyped) {
    await saveMalApiSettings(true);
  }
  const btn = $("#btnTestMalApi");
  btn.disabled = true;
  btn.textContent = "Test...";
  try {
    const res = await api("/api/sync/mal/test", {
      method: "POST",
      body: JSON.stringify({ client_id: cidTyped }),
    });
    showMalResult(res.message || "MAL API v2 bağlantısı başarılı!", false);
    toast("MAL API v2 testi başarılı ✓", "success");
  } catch (err) {
    showMalResult(` ${err.message}`, true);
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Test Et";
  }
}

async function clearMalApiCredentials() {
  if (!confirm("Kayıtlı MAL Client ID, Client Secret ve OAuth2 oturumu temizlensin mi?")) return;
  try {
    await api("/api/settings/mal-api", {
      method: "PUT",
      body: JSON.stringify({ settings: { clear_credentials: true } }),
    });
    if ($("#malApiClientId")) $("#malApiClientId").value = "";
    if ($("#malApiClientSecret")) $("#malApiClientSecret").value = "";
    await loadMalSyncStatus();
    showMalResult("MAL API anahtarları temizlendi (API'siz moda dönüldü).", false);
    toast("MAL API anahtarları temizlendi.", "info");
  } catch (err) {
    toast(err.message, "error");
  }
}

function formatAttemptStageBadge(stage) {
  switch (stage) {
    case "connected":
      return `<span style="color:#4ade80;font-weight:700"><i>check_circle</i> Bağlandı</span>`;
    case "waiting_for_callback":
      return `<span style="color:#fbbf24;font-weight:700"><i>hourglass_top</i> Callback Bekleniyor</span>`;
    case "mal_returned_error":
      return `<span style="color:#f87171;font-weight:700"><i>cancel</i> MAL İzin Hatası Döndürdü</span>`;
    case "state_mismatch_or_expired":
      return `<span style="color:#fb923c;font-weight:700"><i>warning</i> Eski / Süresi Dolmuş Sekme</span>`;
    case "token_exchange_failed":
      return `<span style="color:#f87171;font-weight:700"><i>cancel</i> Token Takası Başarısız</span>`;
    default:
      return `<span style="color:#94a3b8">${escOpt(stage || "Beklemede")}</span>`;
  }
}

function renderOauthAttemptBoxHtml(attempt) {
  if (!attempt) return "";
  const cbText = attempt.callback_received
    ? `<span style="color:#4ade80">Ulaştı ✓</span> (${escOpt((attempt.callback_at || "").slice(11, 19))})`
    : `<span style="color:#fbbf24">Henüz gelmedi (${Number(attempt.elapsed_sec || 0)} sn)</span>`;
  const isoBadge = attempt.isolated_mode
    ? ` <span style="color:#fb923c;font-size:11px">(İzole/Çerezsiz Pencere)</span>`
    : "";
  const errLine = attempt.error_detail
    ? `<div style="margin-top:4px;color:#fca5a5;font-family:monospace;font-size:11.5px">MAL Yanıtı: ${escOpt(attempt.error_detail)}</div>`
    : "";
  return `
    <div style="display:flex;flex-direction:column;gap:5px">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
        <div><strong><i>wifi_tethering</i> Son OAuth2 Denemesi:</strong> ${formatAttemptStageBadge(attempt.stage)}</div>
        <div style="font-size:11.5px;color:var(--text-muted)">Tarayıcı: <strong>${escOpt(attempt.browser_used || "Sistem")}</strong>${isoBadge} · Callback: ${cbText}</div>
      </div>
      <div style="color:#e2e8f0">${escOpt(attempt.diagnosis_tr || "")}</div>
      ${errLine}
    </div>`;
}

async function openMalLoginStep1() {
  try {
    const res = await api("/api/sync/mal/oauth/open-login", {
      method: "POST",
      body: JSON.stringify({}),
    });
    const label = res.opened_with?.label || "Tarayıcı";
    showMalResult(
      `① MyAnimeList giriş sayfası (${label}) açıldı. Tarayıcıda hesabına giriş yaptıktan (veya zaten oturumunun açık olduğunu gördükten) sonra "② İzin Sayfasını Aç (OAuth2)" butonuna tıkla — şifre ekranına hiç uğramadan doğrudan Allow (İzin Ver) sayfası açılacak!`,
      false
    );
    toast(`MAL giriş sayfası açıldı (${label})`, "info");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function runMalOauthDiagnostics() {
  const panel = $("#malDiagPanel");
  const btn = $("#btnMalDiagnose");
  const cidTyped = ($("#malApiClientId")?.value || "").trim();
  const csecTyped = ($("#malApiClientSecret")?.value || "").trim();
  const ruriTyped = ($("#malRedirectUriInput")?.value || "").trim();
  if (cidTyped || csecTyped || ruriTyped) {
    await saveMalApiSettings(true);
  }
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Teşhis ediliyor...";
  }
  if (panel) {
    panel.style.display = "block";
    panel.innerHTML = `<span style="color:var(--text-muted)"><i>monitor_heart</i> Google reCAPTCHA v3, gstatic, MyAnimeList giriş sayfası, Client ID ve yerel port kontrol ediliyor...</span>`;
  }
  try {
    const res = await api("/api/sync/mal/oauth/diagnose", {
      method: "POST",
      body: JSON.stringify({ client_id: cidTyped, redirect_uri: ruriTyped }),
    });
    if (panel) {
      const iconFor = (st) => (st === "ok" ?"" : st === "warn" ?"" : "");
      const colorFor = (st) => (st === "ok" ? "#4ade80" : st === "warn" ? "#fbbf24" : "#f87171");
      const rowsHtml = (res.checks || [])
        .map(
          (c) => `
          <div style="padding:6px 8px;border-radius:7px;background:rgba(30,41,59,0.55);border-left:3px solid ${colorFor(c.status)}">
            <div style="font-weight:600;color:#f1f5f9">${iconFor(c.status)} ${escOpt(c.title)}</div>
            <div style="color:#cbd5e1;font-size:12px;margin-top:2px">${escOpt(c.detail)}</div>
          </div>`
        )
        .join("");
      const attemptHtml = res.latest_attempt
        ? `<div style="margin-top:8px;padding-top:8px;border-top:1px solid rgba(148,163,184,0.18)">${renderOauthAttemptBoxHtml(res.latest_attempt)}</div>`
        : "";
      panel.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:8px">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
            <strong style="color:${res.has_blocker ? "#fca5a5" : "#86efac"}">${escOpt(res.summary_tr)}</strong>
            <button type="button" class="btn-ghost btn-xs" id="btnCloseMalDiag">✕</button>
          </div>
          <div style="display:grid;gap:6px">${rowsHtml}</div>
          ${attemptHtml}
        </div>`;
      panel.style.display = "block";
      $("#btnCloseMalDiag")?.addEventListener("click", () => {
        panel.style.display = "none";
      });
    }
    toast(res.has_blocker ?"Teşhis tamamlandı: Engel tespit edildi" : "Teşhis tamamlandı: Ağ & reCAPTCHA erişimi temiz ✓", res.has_blocker ?"error" : "success");
  } catch (err) {
    if (panel) {
      panel.innerHTML = `<span style="color:#fca5a5"><i>warning</i> Teşhis çalıştırılamadı: ${escOpt(err.message)}</span>`;
    }
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Giriş & reCAPTCHA Teşhisi";
    }
  }
}

async function startMalOauthFlow(browserMode = "default") {
  // Always save typed Client ID / Secret / custom Redirect URI before starting OAuth2
  const cid = ($("#malApiClientId")?.value || "").trim();
  const csec = ($("#malApiClientSecret")?.value || "").trim();
  const rawRuri = ($("#malRedirectUriInput")?.value || "").trim();
  const customRuri = rawRuri && rawRuri !== malDefaultRedirectCache ? rawRuri : "";
  if (cid || csec || customRuri) {
    await saveMalApiSettings(true);
  }
  if (!browserInfoCache.installed_browsers.length) {
    await loadBrowserSettings();
  }
  try {
    const res = await api("/api/sync/mal/oauth/start", {
      method: "POST",
      body: JSON.stringify({ open_browser: true, redirect_uri: customRuri, browser_mode: browserMode }),
    });
    const openedLabel = res.opened_with?.label || "Sistem Varsayılan Tarayıcısı";
    const installed = browserInfoCache.installed_browsers || [];
    const pickerOpts = [
      `<option value="system"> Sistem Varsayılanı (Mevcut Oturum)</option>`,
      ...installed.map((b) => `<option value="${escOpt(b.id)}">${escOpt(b.name)} (Normal Profil)</option>`),
      `<option value="chromium_clean"> İzole Chromium (İsteğe Bağlı — Çerezsiz)</option>`,
      `<option value="webview"> Dahili WebView2 (İsteğe Bağlı — Çerezsiz)</option>`,
    ].join("");
    const el = $("#malResultBanner");
    if (el) {
      el.className = "mal-result-banner";
      el.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:8px">
          <span><i>vpn_key</i> İzin sayfası <strong>${escOpt(openedLabel)}</strong> ile açıldı. <strong>Şifre ekranı döngüye girerse:</strong> önce <strong>① MAL'da Oturum Aç</strong> ile tarayıcıda giriş yap, sonra aşağıdaki linki aynı tarayıcıya yapıştır:</span>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">
            <input type="text" id="malAuthUrlCopyInput" class="text-input text-sm" readonly style="flex:1;min-width:210px;font-family:monospace;font-size:11px" value="${escOpt(res.auth_url)}" />
            <button type="button" class="btn-primary btn-xs" id="btnCopyMalAuthUrl"><i>content_copy</i> Linki Kopyala</button>
            <button type="button" class="btn-secondary btn-xs" id="btnMalBannerLogin">① MAL'da Oturum Aç</button>
            <select id="malOauthBrowserPick" class="select-input text-sm" style="max-width:210px;padding:3px 6px;font-size:11.5px">${pickerOpts}</select>
            <button type="button" class="btn-ghost btn-xs" id="btnMalOauthPickGo">Farklı Aç ↗</button>
          </div>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;padding-top:4px;border-top:1px solid rgba(255,255,255,0.08)">
            <input type="text" id="malManualCallbackInput" class="text-input text-sm" style="flex:1;min-width:240px;font-family:monospace;font-size:11px" placeholder="Otomatik yönlendirme olmazsa adres çubuğundaki callback URL'sini veya code değerini yapıştır..." />
            <button type="button" class="btn-secondary btn-xs" id="btnMalManualComplete"><i>check_circle</i> Manuel Tamamla</button>
          </div>
        </div>`;
      el.style.display = "block";
      $("#btnCopyMalAuthUrl")?.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(res.auth_url);
          toast("OAuth2 izin linki kopyalandı — giriş yaptığın tarayıcıya yapıştır", "success");
        } catch {
          $("#malAuthUrlCopyInput")?.select();
        }
      });
      $("#btnMalBannerLogin")?.addEventListener("click", openMalLoginStep1);
      $("#btnMalOauthPickGo")?.addEventListener("click", () => {
        const picked = $("#malOauthBrowserPick")?.value || "system";
        startMalOauthFlow(picked);
      });
      $("#btnMalManualComplete")?.addEventListener("click", async () => {
        const val = ($("#malManualCallbackInput")?.value || "").trim();
        if (!val) {
          toast("Önce yönlendirme URL'sini veya code değerini yapıştır.", "error");
          return;
        }
        try {
          const done = await api("/api/sync/mal/oauth/complete-manual", {
            method: "POST",
            body: JSON.stringify({ callback_url: val }),
          });
          if (malOauthPollTimer) {
            clearInterval(malOauthPollTimer);
            malOauthPollTimer = null;
          }
          await loadMalSyncStatus();
          if ($("#malDiagPanel")) $("#malDiagPanel").style.display = "none";
          showMalResult(`MyAnimeList OAuth2 bağlantısı manuel olarak tamamlandı (@${done.username || "bağlı"})!`, false);
          toast("MAL hesabı bağlandı ✓", "success");
        } catch (mErr) {
          toast(mErr.message, "error");
        }
      });
    }

    const diagPanel = $("#malDiagPanel");
    if (diagPanel && res.diagnostics) {
      diagPanel.innerHTML = renderOauthAttemptBoxHtml(res.diagnostics);
      diagPanel.style.display = "block";
    }

    toast(`MAL OAuth2 izin sayfası açıldı: ${openedLabel} `, "info");

    if (malOauthPollTimer) {
      clearInterval(malOauthPollTimer);
      malOauthPollTimer = null;
    }
    let tries = 0;
    malOauthPollTimer = setInterval(async () => {
      tries += 1;
      const [st, diagRes] = await Promise.all([
        loadMalSyncStatus(),
        api("/api/sync/mal/oauth/diagnostics").catch(() => null),
      ]);
      const latest = diagRes?.latest_attempt;
      if (diagPanel && latest) {
        diagPanel.innerHTML = renderOauthAttemptBoxHtml(latest);
        diagPanel.style.display = "block";
      }
      if (st?.api?.oauth_connected) {
        clearInterval(malOauthPollTimer);
        malOauthPollTimer = null;
        showMalResult(`MyAnimeList OAuth2 bağlantısı tamamlandı (@${st.api.oauth_username || "bağlı"})! Artık gizli listeleri okuyabilir ve 2 yönlü senkronizasyon yapabilirsin.`, false);
        toast("MAL hesabı bağlandı ✓", "success");
      } else if (latest && ["mal_returned_error", "token_exchange_failed", "state_mismatch_or_expired"].includes(latest.stage)) {
        clearInterval(malOauthPollTimer);
        malOauthPollTimer = null;
        showMalResult(` ${latest.diagnosis_tr}`, true);
      } else if (tries >= 36) {
        clearInterval(malOauthPollTimer);
        malOauthPollTimer = null;
      }
    }, 2500);
  } catch (err) {
    showMalResult(` ${err.message}`, true);
    toast(err.message, "error");
  }
}

async function disconnectMalOauth() {
  if (!confirm("MyAnimeList OAuth2 bağlantısı kesilsin mi?")) return;
  try {
    await api("/api/sync/mal/oauth/disconnect", { method: "POST" });
    await loadMalSyncStatus();
    toast("MAL OAuth2 bağlantısı kesildi.", "info");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleMalSyncAll() {
  const btn = $("#btnMalSyncAll");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "MAL ile eşitleniyor...";
  }
  try {
    const res = await api("/api/sync/mal/sync-all", {
      method: "POST",
      body: JSON.stringify({
        include_anime: true,
        include_manga: true,
        mode: "smart",
      }),
    });
    await actions.loadEntries();
    await loadMalSyncStatus();
    const parts = [];
    if (res.pushed > 0) parts.push(` ${res.pushed} yerel değişiklik MAL'a gönderildi`);
    parts.push(` ${res.added || 0} yeni · ${res.updated || 0} güncellendi`);
    const hasWarn = (res.push_failed > 0) || (Array.isArray(res.warnings) && res.warnings.length > 0);
    const extraWarn = res.push_failed > 0 ? ` (${res.push_failed} gönderim hatası)` : "";
    showMalResult(`MAL eşitleme tamamlandı (@${res.username || "bağlı"}): ${parts.join(" · ")}${extraWarn}.`, hasWarn);
    toast("MAL ile eşitleme tamamlandı ✓", hasWarn ? "info" : "success");
  } catch (err) {
    showMalResult(` ${err.message}`, true);
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "MAL ile Eşitle";
    }
  }
}

async function handleMalPushAll() {
  const btn = $("#btnMalPushAll");
  btn.disabled = true;
  btn.textContent = "MAL'a gönderiliyor...";
  try {
    const res = await api("/api/sync/mal/push", {
      method: "POST",
      body: JSON.stringify({ limit: 50 }),
    });
    const warn = res.failed > 0 ? ` (${res.failed} hata)` : "";
    showMalResult(` ${res.pushed} / ${res.total} bağlı kayıt MyAnimeList'e gönderildi${warn}.`, res.failed > 0);
    toast(`${res.pushed} kayıt MAL'a gönderildi`, res.failed > 0 ?"info" : "success");
    await loadMalSyncStatus();
  } catch (err) {
    showMalResult(` ${err.message}`, true);
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Tümünü MAL'a Gönder";
  }
}

async function runMalAutoSyncIfEnabled() {
  try {
    const s = await api("/api/sync/mal/status");
    const apiCfg = s?.api || {};
    if (!apiCfg.auto_sync_on_start) return;
    if (!apiCfg.oauth_connected && (!apiCfg.has_client_id || !s.username)) return;
    const res = apiCfg.oauth_connected
      ? await api("/api/sync/mal/sync-all", {
          method: "POST",
          body: JSON.stringify({ include_anime: true, include_manga: true, mode: "smart" }),
        })
      : await api("/api/sync/mal/username", {
          method: "POST",
          body: JSON.stringify({
            username: s.username || "",
            include_anime: true,
            include_manga: true,
            mode: "smart",
          }),
        });
    await actions.loadEntries();
    if ((res.added || 0) > 0 || (res.updated || 0) > 0 || (res.pushed || 0) > 0) {
      const pushTxt = res.pushed > 0 ? `, ${res.pushed} gönderildi` : "";
      toast(`MAL otomatik eşitlendi (${res.added || 0} yeni, ${res.updated || 0} güncel${pushTxt})`, "info");
    }
  } catch {
    // silent background auto-sync
  }
}

function showMalResult(text, isWarn = false) {
  const el = $("#malResultBanner");
  el.textContent = text;
  el.className = `mal-result-banner${isWarn ? " warn" : ""}`;
  el.style.display = "block";
}

async function handleMalUsernameSync(ev) {
  ev.preventDefault();
  // Auto-save Client ID / Secret if user typed them right before clicking Sync!
  const typedCid = ($("#malApiClientId")?.value || "").trim();
  const typedSecret = ($("#malApiClientSecret")?.value || "").trim();
  if (typedCid || typedSecret) {
    await saveMalApiSettings(true);
  }
  const username = $("#malUsernameInput").value.trim();
  const include_anime = $("#malIncAnime").checked;
  const include_manga = $("#malIncManga").checked;
  const mode = $("#malSyncMode").value;

  const btn = $("#btnMalSyncUser");
  btn.disabled = true;
  btn.textContent = "MAL'dan çekiliyor...";
  try {
    const res = await api("/api/sync/mal/username", {
      method: "POST",
      body: JSON.stringify({ username, include_anime, include_manga, mode }),
    });
    const warnSuffix = res.warnings?.length ? ` (Uyarı: ${res.warnings.join(" | ")})` : "";
    const engLbl = res.method_label ? ` [${res.method_label}]` : "";
    showMalResult(
      `<i>check_circle</i> ${res.username || "MAL"} senkronize edildi${engLbl}: ${res.added} yeni eklendi, ${res.updated} güncellendi, ${res.skipped} atlandı (Toplam ${res.total} kayıt).${warnSuffix}`,
      Boolean(res.warnings?.length)
    );
    toast(`MAL senkronizasyonu tamamlandı (${res.added} yeni, ${res.updated} güncel) ✓`, "success");
    await actions.loadEntries();
    await loadMalSyncStatus();
  } catch (err) {
    showMalResult(` ${err.message}`, true);
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "MAL'dan Senkronize Et";
  }
}

async function handleMalXmlUpload(file) {
  if (!file) return;
  const mode = $("#malSyncMode").value;
  const lbl = $("#lblMalXmlUpload");
  lbl.style.opacity = "0.65";
  showMalResult(` "${file.name}"ayrıştırılıyor...`, false);
  try {
    const b64 = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Dosya okunamadı."));
      reader.readAsDataURL(file);
    });
    const res = await api("/api/sync/mal/xml", {
      method: "POST",
      body: JSON.stringify({ content_base64: b64, filename: file.name, mode }),
    });
    const kind = res.media_type === "manga" ? "Manga" : "Anime";
    showMalResult(
      `<i>check_circle</i> MAL ${kind} XML aktarıldı: ${res.added} yeni eklendi, ${res.updated} güncellendi, ${res.skipped} atlandı (Toplam ${res.total} kayıt).`
    );
    toast(`MAL ${kind} listesi aktarıldı ✓`, "success");
    await actions.loadEntries();
    await loadMalSyncStatus();
  } catch (err) {
    showMalResult(` ${err.message}`, true);
    toast(err.message, "error");
  } finally {
    lbl.style.opacity = "1";
  }
}

async function handleMalFillCovers() {
  const btn = $("#btnMalFillCovers");
  btn.disabled = true;
  btn.textContent = "Kapaklar çekiliyor...";
  try {
    const res = await api("/api/sync/mal/fill-covers", {
      method: "POST",
      body: JSON.stringify({ limit: 12 }),
    });
    toast(`${res.filled} dikey kapak indirildi!${res.remaining > 0 ? ` (${res.remaining} kaldı)` : ""}`, "success");
    await actions.loadEntries();
    await loadMalSyncStatus();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Eksik Kapakları Çek";
  }
}

async function exportJsonBackup() {
  try {
    const data = await api("/api/export");
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `medya-gunlugu-yedek-${todayStr()}.json`;
    a.click();
    URL.revokeObjectURL(url);
    toast("Tam yedek (JSON) indirildi", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

function exportCsvBackup() {
  if (!state.entries.length) {
    toast("Dışa aktarılacak kayıt yok.", "error");
    return;
  }
  const headers = ["İsim", "Kategori", "Durum", "Başlangıç", "Bitiş", "İlerleme", "Toplam", "Birim", "Puan", "Favori", "Platform/Yazar", "Notlar"];
  const csvEsc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const rows = state.entries.map((e) => [
    e.title,
    CATEGORIES[e.category]?.singular || e.category,
    getStatusLabel(e.status, e.category),
    e.start_date,
    e.end_date,
    e.progress_current,
    e.progress_total,
    e.progress_unit,
    e.rating || "",
    e.favorite ? "Evet" : "Hayır",
    e.platform_meta,
    e.notes,
  ].map(csvEsc).join(","));

  const bom = "\uFEFF";
  const blob = new Blob([bom + headers.map(csvEsc).join(",") + "\n" + rows.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `medya-gunlugu-${todayStr()}.csv`;
  a.click();
  URL.revokeObjectURL(url);
  toast("CSV dosyası indirildi", "success");
}

async function handleImportJsonFile(file, mode) {
  if (!file) return;
  if (mode === "replace" && !confirm("Mevcut TÜM kayıtlar ve Tier List'ler silinip bu yedek yüklenecek. Emin misin?")) {
    return;
  }
  try {
    const text = await file.text();
    const parsed = JSON.parse(text);
    const res = await api("/api/import", {
      method: "POST",
      body: JSON.stringify({ mode, data: parsed }),
    });
    toast(`${res.imported_count} kayıt başarıyla içe aktarıldı ✓`, "success");
    await actions.loadSearchEngines();
    await actions.loadGifs();
    await actions.loadEntries();
  } catch (err) {
    toast("Yedek yüklenemedi: " + err.message, "error");
  }
}

async function seedSampleData() {
  try {
    const res = await api("/api/seed-sample", { method: "POST" });
    toast(`${res.added} örnek kayıt eklendi`, "success");
    await actions.loadEntries();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadCoverSettingsAndAudit() {
  try {
    const [cfgRes, audRes] = await Promise.all([
      api("/api/settings/covers").catch(() => null),
      api("/api/covers/audit").catch(() => null),
    ]);
    if (cfgRes?.settings && $("#setSgdbKey")) {
      $("#setSgdbKey").value = cfgRes.settings.steamgriddb_api_key || "";
    }
    if (audRes && $("#coverAuditText")) {
      const { vertical, horizontal, missing, remote = 0, upgradeable_count } = audRes;
      mediaMissingCoversCount = Number(upgradeable_count) || 0;
      updateMediaNavBadge();
      const remoteTxt = remote > 0 ? ` · ${remote} harici` : "";
      $("#coverAuditText").textContent = upgradeable_count > 0
        ?` ${vertical} dikey${remoteTxt} · ${horizontal} yatay · ${missing} eksik kapak (${upgradeable_count} kayıt dikeye yükseltilebilir)`
        : `Harika! Arşivindeki yerel kapakların tamamı dikey (${vertical} dikey${remoteTxt}).`;
      const btn = $("#btnUpgradeVerticalCovers");
      if (btn) btn.disabled = upgradeable_count === 0;
    }
  } catch {
    // ignore
  }
}

async function saveCoverSettings() {
  const key = ($("#setSgdbKey")?.value || "").trim();
  try {
    await api("/api/settings/covers", {
      method: "PUT",
      body: JSON.stringify({ settings: { steamgriddb_api_key: key } }),
    });
    toast(key ? "SteamGridDB API anahtarı kaydedildi ✓" : "SteamGridDB anahtarı temizlendi", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleUpgradeVerticalCovers() {
  const btn = $("#btnUpgradeVerticalCovers");
  const banner = $("#coverUpgradeResult");
  btn.disabled = true;
  btn.textContent = "Dikey kapaklar aranıyor...";
  if (banner) banner.style.display = "none";
  try {
    const res = await api("/api/covers/upgrade-vertical", {
      method: "POST",
      body: JSON.stringify({ limit: 20 }),
    });
    await actions.loadEntries();
    await loadCoverSettingsAndAudit();
    const msg = res.upgraded > 0
      ?` ${res.checked} kayıt tarandı: ${res.upgraded} kapak yüksek çözünürlüklü dikey afişe yükseltildi!${res.remaining > 0 ?`(${res.remaining} kayıt kaldı)` : ""}`
      : `ℹ️ ${res.checked} kayıt tarandı ama daha iyi dikey kapak bulunamadı (SteamGridDB anahtarı eklersen daha fazla oyun kapağı bulunabilir).`;
    if (banner) {
      banner.textContent = msg;
      banner.className = `mal-result-banner${res.upgraded === 0 ? " warn" : ""}`;
      banner.style.display = "block";
    }
    toast(res.upgraded > 0 ?`${res.upgraded} kapak dikeye yükseltildi` : "Yeni dikey kapak bulunamadı.", res.upgraded > 0 ?"success" : "info");
  } catch (err) {
    toast("Kapak yükseltme hatası: " + err.message, "error");
  } finally {
    btn.textContent = "Yatay / Eksik Kapakları Dikeye Yükselt";
    await loadCoverSettingsAndAudit();
  }
}

function updateMissingReleaseDatesUi() {
  const el = $("#missingReleaseDatesText");
  if (!el) return;
  const missing = state.entries.filter((e) => e.category !== "youtube" && !e.release_date).length;
  mediaMissingDatesCount = missing;
  updateMediaNavBadge();
  el.textContent = missing > 0
    ?`Şu an ${missing} kaydın genel çıkış tarihi eksik.`
    : "Arşivindeki tüm kayıtların çıkış tarihi dolu!";
  const btn = $("#btnBulkFillReleaseDates");
  if (btn) btn.disabled = missing === 0;
}

async function handleBulkFillReleaseDates() {
  const btn = $("#btnBulkFillReleaseDates");
  const banner = $("#bulkReleaseResult");
  btn.disabled = true;
  btn.textContent = "İnternetten çekiliyor...";
  if (banner) banner.style.display = "none";
  try {
    const res = await api("/api/entries/fill-release-dates", {
      method: "POST",
      body: JSON.stringify({ limit: 30 }),
    });
    await actions.loadEntries();
    updateMissingReleaseDatesUi();
    const msg = res.updated > 0
      ?` ${res.checked} kayıt tarandı: ${res.updated} eserin çıkış tarihi otomatik dolduruldu.${res.remaining > 0 ?`(${res.remaining} kayıt kaldı — tekrar tıklayabilirsin)` : ""}`
      : `ℹ️ ${res.checked} kayıt tarandı ama yeni çıkış tarihi bulunamadı.`;
    if (banner) {
      banner.textContent = msg;
      banner.className = `mal-result-banner${res.updated === 0 ? " warn" : ""}`;
      banner.style.display = "block";
    }
    toast(res.updated > 0 ?`${res.updated} çıkış tarihi dolduruldu` : "Yeni çıkış tarihi bulunamadı.", res.updated > 0 ?"success" : "info");
  } catch (err) {
    toast("Toplu çekme hatası: " + err.message, "error");
  } finally {
    btn.textContent = "Eksik Çıkış Tarihlerini Çek";
    updateMissingReleaseDatesUi();
  }
}

async function launchDesktopWidget() {
  try {
    await api("/api/launch-widget", { method: "POST" });
    toast("Masaüstü Widget başlatılıyor", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadSystemLogs() {
  const level = $("#logsLevelFilter")?.value || "ALL";
  const category = $("#logsCategoryFilter")?.value || "";
  const q = ($("#logsSearchInput")?.value || "").trim();
  try {
    const qs = new URLSearchParams({ level, category, q, limit: "200" });
    const res = await api(`/api/logs?${qs.toString()}`);

    const cfg = res.settings || {};
    if ($("#setLogEnabled")) $("#setLogEnabled").checked = cfg.enabled !== false;
    if ($("#setLogLevel")) $("#setLogLevel").value = cfg.level || "INFO";
    if ($("#setLogHttp")) $("#setLogHttp").checked = Boolean(cfg.log_http_requests);

    const badge = $("#navBadgeLogs");
    if (badge) {
      if ((res.error_count || 0) > 0) {
        badge.textContent = res.error_count > 99 ? "99+" : String(res.error_count);
        badge.style.display = "inline-flex";
      } else {
        badge.style.display = "none";
      }
    }

    const catSel = $("#logsCategoryFilter");
    if (catSel && Array.isArray(res.categories)) {
      const prev = catSel.value;
      catSel.innerHTML = `<option value="">Tüm Modüller</option>` +
        res.categories.map((c) => `<option value="${escOpt(c)}">${escOpt(c)}</option>`).join("");
      catSel.value = res.categories.includes(prev) ? prev : "";
    }

    const sizeKb = ((res.file_size_bytes || 0) / 1024).toFixed(1);
    if ($("#logsMetaSummary")) {
      $("#logsMetaSummary").innerHTML =
        `<i data-ic="description">description</i> ${esc(res.log_path || "data/logs/app.log")} (${esc(sizeKb)} KB) · Toplam: ${Number(res.total || 0)} · Hata: ${Number(res.error_count || 0)} · Uyarı: ${Number(res.warning_count || 0)}`;
    }

    const viewer = $("#logsViewerList");
    if (viewer) {
      const rows = res.entries || [];
      if (!rows.length) {
        viewer.innerHTML = `<div style="padding:18px;text-align:center;color:#94a3b8">Seçili filtreye uygun günlük kaydı yok.</div>`;
      } else {
        viewer.innerHTML = rows.map((r) => `
          <div class="log-row lvl-${escOpt(r.level)}">
            <div class="log-row-main">
              <span class="log-ts">${escOpt(r.ts)}</span>
              <span class="log-lvl lvl-${escOpt(r.level)}">${escOpt(r.level)}</span>
              <span class="log-cat">[${escOpt(r.category)}]</span>
              <span class="log-msg">${escOpt(r.message)}</span>
            </div>
            ${r.detail ? `<pre class="log-detail">${escOpt(r.detail)}</pre>` : ""}
          </div>
        `).join("");
      }
    }
    return res;
  } catch {
    return null;
  }
}

async function saveLogSettings() {
  const payload = {
    enabled: $("#setLogEnabled")?.checked !== false,
    level: $("#setLogLevel")?.value || "INFO",
    log_http_requests: Boolean($("#setLogHttp")?.checked),
  };
  try {
    await api("/api/logs/settings", {
      method: "PUT",
      body: JSON.stringify({ settings: payload }),
    });
    toast("Log ayarları kaydedildi ✓", "success");
    await loadSystemLogs();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function clearSystemLogs() {
  if (!confirm("Tüm sistem günlüğü kayıtları temizlensin mi?")) return;
  try {
    await api("/api/logs/clear", { method: "POST" });
    toast("Sistem günlüğü temizlendi", "info");
    await loadSystemLogs();
  } catch (err) {
    toast(err.message, "error");
  }
}

/* -------------------- Opt-In Cloud & External Server Backup -------------------- */

function setActiveCloudProvider(prov) {
  activeCloudProvider = prov || "local_folder";
  $$("#cloudProviderTabs .pill").forEach((p) => {
    p.classList.toggle("active", p.dataset.cbProv === activeCloudProvider);
  });
  $$("#cloudConfigArea .cloud-prov-pane").forEach((pane) => {
    pane.style.display = pane.dataset.cbPane === activeCloudProvider ? "block" : "none";
  });
}

function showCloudResult(text, isWarn = false) {
  const el = $("#cloudBackupResult");
  if (!el) return;
  el.textContent = text;
  el.className = `mal-result-banner${isWarn ? " warn" : ""}`;
  el.style.display = "block";
}

function syncCloudPanelVisibility() {
  const enabled = Boolean($("#cloudBackupEnabled")?.checked);
  const accepted = Boolean($("#cloudRiskAccept")?.checked);
  const cfgArea = $("#cloudConfigArea");
  if (cfgArea) cfgArea.style.display = (enabled && accepted) ? "flex" : "none";
  const badge = $("#cloudBackupBadge");
  if (badge) {
    if (enabled && accepted) {
      const labels = {
        local_folder: "Bulut Klasörü",
        gdrive: "Google Drive",
        webdav: "WebDAV",
        github_gist: "GitHub Gist",
        custom_http: "Özel Sunucu",
      };
      badge.textContent = `Aktif · ${labels[activeCloudProvider] || activeCloudProvider}`;
      badge.className = "mal-api-mode-tag is-active";
    } else {
      badge.textContent = "Kapalı (Varsayılan)";
      badge.className = "mal-api-mode-tag";
    }
  }
}

async function loadCloudBackupSettings() {
  try {
    const res = await api("/api/backup/cloud/settings");
    const s = res.settings || {};
    if ($("#cloudRiskAccept")) $("#cloudRiskAccept").checked = Boolean(s.risk_accepted);
    if ($("#cloudBackupEnabled")) $("#cloudBackupEnabled").checked = Boolean(s.enabled && s.risk_accepted);
    setActiveCloudProvider(s.provider || "local_folder");

    if ($("#cbFolderPath")) $("#cbFolderPath").value = s.folder_path || "";
    if ($("#cbGdriveClientId")) {
      $("#cbGdriveClientId").value = "";
      $("#cbGdriveClientId").placeholder = s.has_gdrive_client_id
        ? "Client ID kayıtlı (değiştirmek için yenisini yaz)"
        : "xxx.apps.googleusercontent.com";
    }
    if ($("#cbGdriveClientSecret")) {
      $("#cbGdriveClientSecret").value = "";
      $("#cbGdriveClientSecret").placeholder = s.has_gdrive_client_secret
        ? "Client Secret kayıtlı (değiştirmek için yenisini yaz)"
        : "Opsiyonel Client Secret...";
    }
    if ($("#cbGdriveRedirectUri")) $("#cbGdriveRedirectUri").value = s.gdrive_redirect_uri || "";
    if ($("#cbGdriveStatusText")) {
      $("#cbGdriveStatusText").textContent = s.gdrive_connected
        ?`Google Drive bağlı (${s.gdrive_account_email || "hesap aktif"}) — dar drive.file izni.`
        : "Google Drive bağlı değil (Google Cloud Console'da OAuth Client ID girip bağlanabilirsin).";
    }
    if ($("#btnGdriveConnect")) $("#btnGdriveConnect").style.display = s.gdrive_connected ? "none" : "inline-flex";
    if ($("#btnGdriveDisconnect")) $("#btnGdriveDisconnect").style.display = s.gdrive_connected ? "inline-flex" : "none";

    if ($("#cbWebdavUrl")) $("#cbWebdavUrl").value = s.webdav_url || "";
    if ($("#cbWebdavUser")) $("#cbWebdavUser").value = s.webdav_username || "";
    if ($("#cbWebdavPass")) {
      $("#cbWebdavPass").value = "";
      $("#cbWebdavPass").placeholder = s.has_webdav_password ? "Parola kayıtlı (değiştirmek için yenisini yaz)" : "Parola (yedeklerde gizlenir)...";
    }
    if ($("#cbGistToken")) {
      $("#cbGistToken").value = "";
      $("#cbGistToken").placeholder = s.has_gist_token ? "GitHub Token kayıtlı (değiştirmek için yenisini yaz)" : "ghp_... veya github_pat_...";
    }
    if ($("#cbGistId")) $("#cbGistId").value = s.gist_id || "";

    if ($("#cbCustomUrl")) $("#cbCustomUrl").value = s.custom_url || "";
    if ($("#cbCustomMethod")) $("#cbCustomMethod").value = s.custom_method || "PUT";
    if ($("#cbCustomRestoreUrl")) $("#cbCustomRestoreUrl").value = s.custom_restore_url || "";
    if ($("#cbCustomAuth")) {
      $("#cbCustomAuth").value = "";
      $("#cbCustomAuth").placeholder = s.has_custom_auth ? "Authorization başlığı kayıtlı" : "Bearer gizli_token...";
    }

    if ($("#cbSchedule")) $("#cbSchedule").value = s.schedule || "manual";
    if ($("#cbKeepLast")) $("#cbKeepLast").value = String(s.keep_last || 5);

    if ($("#cloudBackupStatusStrip")) {
      $("#cloudBackupStatusStrip").textContent = s.last_backup_at
        ?`Son yedek: ${s.last_backup_at} · ${s.last_backup_status || ""}${s.last_backup_target ?`(${s.last_backup_target})` : ""}`
        : "Henüz bulut / harici sunucu yedeği alınmadı.";
    }
    syncCloudPanelVisibility();
    return s;
  } catch {
    return null;
  }
}

async function saveCloudBackupSettings(silent = false) {
  const accepted = Boolean($("#cloudRiskAccept")?.checked);
  const enabled = Boolean($("#cloudBackupEnabled")?.checked);
  if (enabled && !accepted) {
    toast("Önce güvenlik ve gizlilik onay kutusunu işaretlemelisin.", "error");
    if ($("#cloudBackupEnabled")) $("#cloudBackupEnabled").checked = false;
    syncCloudPanelVisibility();
    return false;
  }
  const payload = {
    risk_accepted: accepted,
    enabled,
    provider: activeCloudProvider,
    schedule: $("#cbSchedule")?.value || "manual",
    keep_last: Number($("#cbKeepLast")?.value || 5),
    folder_path: ($("#cbFolderPath")?.value || "").trim(),
    webdav_url: ($("#cbWebdavUrl")?.value || "").trim(),
    webdav_username: ($("#cbWebdavUser")?.value || "").trim(),
    gist_id: ($("#cbGistId")?.value || "").trim(),
    custom_url: ($("#cbCustomUrl")?.value || "").trim(),
    custom_method: $("#cbCustomMethod")?.value || "PUT",
    custom_restore_url: ($("#cbCustomRestoreUrl")?.value || "").trim(),
  };
  const gdCid = ($("#cbGdriveClientId")?.value || "").trim();
  const gdSec = ($("#cbGdriveClientSecret")?.value || "").trim();
  const wdPass = ($("#cbWebdavPass")?.value || "").trim();
  const gistTok = ($("#cbGistToken")?.value || "").trim();
  const custAuth = ($("#cbCustomAuth")?.value || "").trim();
  if (gdCid) payload.gdrive_client_id = gdCid;
  if (gdSec) payload.gdrive_client_secret = gdSec;
  if (wdPass) payload.webdav_password = wdPass;
  if (gistTok) payload.gist_token = gistTok;
  if (custAuth) payload.custom_auth_header = custAuth;

  try {
    await api("/api/backup/cloud/settings", {
      method: "PUT",
      body: JSON.stringify({ settings: payload }),
    });
    await loadCloudBackupSettings();
    if (!silent) toast("Bulut yedekleme ayarları kaydedildi ✓", "success");
    return true;
  } catch (err) {
    toast(err.message, "error");
    return false;
  }
}

async function handleCloudTest() {
  const okSave = await saveCloudBackupSettings(true);
  if (!okSave) return;
  const btn = $("#btnTestCloudBackup");
  btn.disabled = true;
  btn.textContent = "Test...";
  try {
    const res = await api("/api/backup/cloud/test", { method: "POST" });
    showCloudResult(res.message || "Bağlantı testi başarılı!", false);
    toast("Bulut bağlantısı doğrulandı ✓", "success");
  } catch (err) {
    showCloudResult(` ${err.message}`, true);
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Bağlantıyı Test Et";
  }
}

async function handleCloudUpload() {
  const okSave = await saveCloudBackupSettings(true);
  if (!okSave) return;
  const btn = $("#btnUploadCloudBackup");
  btn.disabled = true;
  btn.textContent = "Yedekleniyor...";
  try {
    const res = await api("/api/backup/cloud/upload", { method: "POST" });
    showCloudResult(` ${res.entries_count} kayıt buluta yedeklendi (${res.target || res.provider})!`, false);
    toast("Bulut yedeği tamamlandı", "success");
    await loadCloudBackupSettings();
  } catch (err) {
    showCloudResult(` ${err.message}`, true);
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Şimdi Buluta Yedekle";
  }
}

async function handleCloudRestore(mode) {
  const label = mode === "replace"
    ? "Buluttaki yedek indirilecek ve MEVCUT TÜM KAYITLAR SİLİNİP üzerine yazılacak! Emin misin?"
    : "Buluttaki son yedek indirilip mevcut kayıtlarınla birleştirilsin mi?";
  if (!confirm(label)) return;
  const okSave = await saveCloudBackupSettings(true);
  if (!okSave) return;
  try {
    const res = await api("/api/backup/cloud/restore", {
      method: "POST",
      body: JSON.stringify({ mode }),
    });
    await actions.loadEntries();
    await actions.loadGifs();
    const cnt = res.imported_count ?? res.imported ?? 0;
    showCloudResult(`Buluttan geri yüklendi (${res.source_file}): ${cnt} kayıt aktarıldı.`, false);
    toast(`Buluttan ${cnt} kayıt geri yüklendi ✓`, "success");
  } catch (err) {
    showCloudResult(` ${err.message}`, true);
    toast(err.message, "error");
  }
}

async function startGdriveOauthFlow() {
  const okSave = await saveCloudBackupSettings(true);
  if (!okSave) return;
  try {
    const res = await api("/api/backup/cloud/gdrive/start", {
      method: "POST",
      body: JSON.stringify({ open_browser: true }),
    });
    showCloudResult("Google Drive izin ekranı tarayıcıda açıldı. Onayladığında bağlantı otomatik tamamlanacak.", false);
    if (gdrivePollTimer) clearInterval(gdrivePollTimer);
    let tries = 0;
    gdrivePollTimer = setInterval(async () => {
      tries += 1;
      const st = await loadCloudBackupSettings();
      if (st?.gdrive_connected) {
        clearInterval(gdrivePollTimer);
        gdrivePollTimer = null;
        showCloudResult(`Google Drive bağlandı (${st.gdrive_account_email || "aktif"})!`, false);
        toast("Google Drive bağlandı", "success");
      } else if (tries >= 36) {
        clearInterval(gdrivePollTimer);
        gdrivePollTimer = null;
      }
    }, 2500);
    if (!res.opened_with?.opened && res.auth_url) {
      window.open(res.auth_url, "_blank", "noopener,noreferrer");
    }
  } catch (err) {
    showCloudResult(` ${err.message}`, true);
    toast(err.message, "error");
  }
}

async function runAutoCloudBackupIfEnabled() {
  try {
    const res = await api("/api/backup/cloud/auto-run", { method: "POST" });
    if (res?.ran) {
      toast(`Otomatik bulut yedeği alındı (${res.entries_count || 0} kayıt)`, "info");
    }
  } catch {
    // silent background auto-backup (already logged in data/logs/app.log)
  }
}

async function shutdownServer() {
  if (!confirm("Yerel uygulama sunucusu kapatılsın mı?")) return;
  try {
    await api("/api/shutdown", { method: "POST" });
    document.body.innerHTML = `<div style="display:flex;height:100vh;align-items:center;justify-content:center;flex-direction:column;gap:12px;color:#cbd5e1;font-family:sans-serif">
      <div style="font-size:40px"><i>waving_hand</i></div>
      <h2>Medya Günlüğü kapatıldı</h2>
      <p style="color:#64748b">Bu pencereyi güvenle kapatabilirsin.</p>
    </div>`;
  } catch (err) {
    toast(err.message, "error");
  }
}


export function bindSettingsEvents() {
  $$("#settingsNav .settings-nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchSettingsTab(btn.dataset.settingsTab));
  });
  try {
    const savedTab = localStorage.getItem("medya_settings_tab");
    if (savedTab) switchSettingsTab(savedTab);
  } catch {
    // ignore
  }

  $("#btnSaveMalApi")?.addEventListener("click", () => saveMalApiSettings(false));
  $("#btnTestMalApi")?.addEventListener("click", testMalApiConnection);
  $("#btnClearMalSecret")?.addEventListener("click", clearMalClientSecretOnly);
  $("#btnClearMalApi")?.addEventListener("click", clearMalApiCredentials);
  const openMalApiConsole = async (ev) => {
    if (ev) ev.preventDefault();
    const url = "https://myanimelist.net/apiconfig";
    try {
      await api("/api/open-external", { method: "POST", body: JSON.stringify({ url }) });
    } catch {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  };
  $("#btnOpenMalApiConsole")?.addEventListener("click", openMalApiConsole);
  $("#linkOpenMalApiConsoleHint")?.addEventListener("click", openMalApiConsole);
  $("#btnCopyMalFixedRedirectHint")?.addEventListener("click", async () => {
    const uri = malDefaultRedirectCache || "http://127.0.0.1:47829/callback";
    try {
      await navigator.clipboard.writeText(uri);
      toast(`Kopyalandı: ${uri} `, "success");
    } catch {
      toast(uri, "info");
    }
  });
  $("#malAdvancedDetails")?.addEventListener("toggle", (ev) => {
    ev.currentTarget.dataset.userToggled = "1";
  });
  $("#malApiTwoWay")?.addEventListener("change", () => saveMalApiSettings(true));
  $("#malApiIncSynopsis")?.addEventListener("change", () => saveMalApiSettings(true));
  $("#malApiAutoStart")?.addEventListener("change", () => saveMalApiSettings(true));
  $("#btnCopyMalRedirect")?.addEventListener("click", async () => {
    const uri = ($("#malRedirectUriInput")?.value || "").trim();
    try {
      await navigator.clipboard.writeText(uri);
      toast("Redirect URI kopyalandı", "success");
    } catch {
      toast(uri, "info");
    }
  });
  $("#btnResetMalRedirect")?.addEventListener("click", async () => {
    if ($("#malRedirectUriInput")) $("#malRedirectUriInput").value = malDefaultRedirectCache;
    await saveMalApiSettings(true);
    toast("Sabit OAuth portuna (127.0.0.1:47829/callback) sıfırlandı", "success");
  });
  $("#btnMalOpenLogin")?.addEventListener("click", openMalLoginStep1);
  $("#btnMalOauthConnect")?.addEventListener("click", () => startMalOauthFlow("default"));
  $("#btnMalSyncAll")?.addEventListener("click", handleMalSyncAll);
  $("#btnMalDiagnose")?.addEventListener("click", runMalOauthDiagnostics);
  $("#btnMalOauthDisconnect")?.addEventListener("click", disconnectMalOauth);
  $("#btnMalPushAll")?.addEventListener("click", handleMalPushAll);
  $("#malUsernameForm").addEventListener("submit", handleMalUsernameSync);
  $("#inputMalXml").addEventListener("change", (ev) => {
    handleMalXmlUpload(ev.target.files?.[0]);
    ev.target.value = "";
  });
  $("#btnOpenMalExportPage").addEventListener("click", async () => {
    const url = "https://myanimelist.net/panel.php?go=export";
    try {
      await api("/api/open-external", { method: "POST", body: JSON.stringify({ url }) });
    } catch {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  });
  $("#btnMalExportXmlAnime")?.addEventListener("click", () => exportMalXml("anime"));
  $("#btnMalExportXmlManga")?.addEventListener("click", () => exportMalXml("manga"));
  $("#btnOpenMalImportPage")?.addEventListener("click", async () => {
    const url = "https://myanimelist.net/import.php";
    try {
      await api("/api/open-external", { method: "POST", body: JSON.stringify({ url }) });
    } catch {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  });
  $("#btnMalFillCovers").addEventListener("click", handleMalFillCovers);
  $("#btnSaveEpSettings").addEventListener("click", saveEpisodeSettings);
  $("#btnOpenTmdbPage").addEventListener("click", async () => {
    const url = "https://www.themoviedb.org/settings/api";
    try {
      await api("/api/open-external", { method: "POST", body: JSON.stringify({ url }) });
    } catch {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  });

  // Settings
  $("#btnExportJson").addEventListener("click", exportJsonBackup);
  $("#btnExportCsv").addEventListener("click", exportCsvBackup);
  $("#inputImportMerge").addEventListener("change", (ev) => {
    handleImportJsonFile(ev.target.files?.[0], "merge");
    ev.target.value = "";
  });
  $("#inputImportReplace").addEventListener("change", (ev) => {
    handleImportJsonFile(ev.target.files?.[0], "replace");
    ev.target.value = "";
  });
  $("#btnSaveCoverSettings")?.addEventListener("click", saveCoverSettings);
  $("#btnUpgradeVerticalCovers")?.addEventListener("click", handleUpgradeVerticalCovers);
  $("#btnOpenSgdbPage")?.addEventListener("click", async () => {
    const url = "https://www.steamgriddb.com/profile/preferences/api";
    try {
      await api("/api/open-external", { method: "POST", body: JSON.stringify({ url }) });
    } catch {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  });
  $("#btnBulkFillReleaseDates")?.addEventListener("click", handleBulkFillReleaseDates);
  $("#btnSaveBrowserSettings")?.addEventListener("click", saveBrowserSettings);
  // Cloud / External Server Backup (Default OFF)
  $("#cloudBackupEnabled")?.addEventListener("change", async () => {
    const wantOn = $("#cloudBackupEnabled").checked;
    if (wantOn && !$("#cloudRiskAccept")?.checked) {
      $("#cloudBackupEnabled").checked = false;
      toast("Açmak için önce güvenlik ve gizlilik onay kutusunu işaretle.", "info");
      $("#cloudRiskBox")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      return;
    }
    syncCloudPanelVisibility();
    await saveCloudBackupSettings(true);
  });
  $("#cloudRiskAccept")?.addEventListener("change", async () => {
    if (!$("#cloudRiskAccept").checked && $("#cloudBackupEnabled")?.checked) {
      $("#cloudBackupEnabled").checked = false;
    }
    syncCloudPanelVisibility();
    await saveCloudBackupSettings(true);
  });
  $$("#cloudProviderTabs .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      setActiveCloudProvider(pill.dataset.cbProv);
      syncCloudPanelVisibility();
    });
  });
  $("#btnCopyGdriveRedirect")?.addEventListener("click", async () => {
    const u = ($("#cbGdriveRedirectUri")?.value || "").trim();
    try {
      await navigator.clipboard.writeText(u);
      toast("Google Drive Redirect URI kopyalandı", "success");
    } catch {
      toast(u, "info");
    }
  });
  $("#btnGdriveConnect")?.addEventListener("click", startGdriveOauthFlow);
  $("#btnGdriveDisconnect")?.addEventListener("click", async () => {
    if (!confirm("Google Drive bağlantısı kesilsin mi?")) return;
    await api("/api/backup/cloud/gdrive/disconnect", { method: "POST" });
    await loadCloudBackupSettings();
    toast("Google Drive bağlantısı kesildi.", "info");
  });
  $("#btnSaveCloudBackup")?.addEventListener("click", () => saveCloudBackupSettings(false));
  $("#btnTestCloudBackup")?.addEventListener("click", handleCloudTest);
  $("#btnUploadCloudBackup")?.addEventListener("click", handleCloudUpload);
  $("#btnRestoreCloudMerge")?.addEventListener("click", () => handleCloudRestore("merge"));
  $("#btnRestoreCloudReplace")?.addEventListener("click", () => handleCloudRestore("replace"));
  $("#btnClearCloudSecrets")?.addEventListener("click", async () => {
    if (!confirm("Kayıtlı tüm bulut parolaları, token'ları ve bağlantıları temizlensin mi?")) return;
    await api("/api/backup/cloud/settings", {
      method: "PUT",
      body: JSON.stringify({ settings: { clear_secrets: true } }),
    });
    await loadCloudBackupSettings();
    toast("Bulut anahtarları temizlendi ve özellik kapatıldı.", "info");
  });

  // Unified Sync Hub sub-tabs (MAL / HLTB)
  $("#syncSubTabs")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest(".sync-subtab-btn");
    if (btn?.dataset?.syncSubtab) switchSyncSubTab(btn.dataset.syncSubtab);
  });
  try {
    const savedSub = localStorage.getItem("medya_sync_subtab");
    if (savedSub) switchSyncSubTab(savedSub);
  } catch {
    // ignore
  }

  // HLTB Sync bindings
  $("#btnSaveHltbSettings")?.addEventListener("click", () => saveHltbSyncSettings(false));
  $("#hltbAutoStart")?.addEventListener("change", () => saveHltbSyncSettings(true));
  $("#hltbConflictMode")?.addEventListener("change", () => saveHltbSyncSettings(true));
  $("#btnHltbPullUsername")?.addEventListener("click", handleHltbPullUsername);
  $("#btnHltbFillBenchmarks")?.addEventListener("click", handleHltbFillBenchmarks);
  $("#btnHltbExportCsv")?.addEventListener("click", () => {
    window.location.href = "/api/sync/hltb/export-csv";
  });
  $("#btnOpenHltbExportPage")?.addEventListener("click", () => {
    api("/api/open-external", { method: "POST", body: JSON.stringify({ url: "https://howlongtobeat.com/user" }) }).catch(() => {
      window.open("https://howlongtobeat.com/user", "_blank");
    });
  });
  $("#inputHltbFile")?.addEventListener("change", handleHltbFileUpload);
  $("#btnHltbImportJson")?.addEventListener("click", handleHltbJsonPasteImport);

  // MangaDex Sync bindings
  $("#btnMdConnect")?.addEventListener("click", handleMangadexConnect);
  $("#btnMdDisconnect")?.addEventListener("click", handleMangadexDisconnect);
  $("#btnMdTest")?.addEventListener("click", handleMangadexTest);
  $("#btnMdPull")?.addEventListener("click", handleMangadexPull);
  $("#btnMdPushAll")?.addEventListener("click", handleMangadexPushAll);
  $("#btnSaveMdSettings")?.addEventListener("click", () => saveMangadexSyncSettings(false));
  $("#mdTwoWayPush")?.addEventListener("change", async (ev) => {
    const chk = ev.currentTarget;
    const nextVal = Boolean(chk.checked);
    try {
      const res = await api("/api/sync/mangadex/settings", {
        method: "PUT",
        body: JSON.stringify({ settings: { two_way_push: nextVal } }),
      });
      renderMangadexSyncStatus(res);
      toast(nextVal ? "MangaDex 2 yönlü anlık gönderim açıldı" : "MangaDex 2 yönlü anlık gönderim kapatıldı", "success");
    } catch (err) {
      chk.checked = !nextVal;
      toast(err.message, "error");
    }
  });
  ["#mdIncludeReadMarkers", "#mdIncludeSynopsis", "#mdIncludeNsfw", "#mdAutoStart", "#mdConflictMode"].forEach((sel) => {
    $(sel)?.addEventListener("change", () => saveMangadexSyncSettings(true));
  });
  $("#btnMdPullList")?.addEventListener("click", handleMangadexPullList);
  $("#inputMdJsonFile")?.addEventListener("change", handleMangadexFileUpload);
  $("#btnMdImportJson")?.addEventListener("click", handleMangadexJsonPaste);
  $("#btnOpenMdApiSettings")?.addEventListener("click", () => {
    api("/api/open-external", { method: "POST", body: JSON.stringify({ url: "https://mangadex.org/settings" }) }).catch(() => {
      window.open("https://mangadex.org/settings", "_blank");
    });
  });

  // AniList Sync bindings
  $("#btnAlPull")?.addEventListener("click", handleAnilistPull);
  $("#btnAlPullConnected")?.addEventListener("click", handleAnilistPull);
  $("#btnSaveAlSettings")?.addEventListener("click", () => saveAnilistSyncSettings(false));
  $("#alTwoWayPush")?.addEventListener("change", async (ev) => {
    const chk = ev.currentTarget;
    const nextVal = Boolean(chk.checked);
    try {
      const res = await api("/api/sync/anilist/settings", {
        method: "PUT",
        body: JSON.stringify({ settings: { two_way_push: nextVal } }),
      });
      renderAnilistSyncStatus(res);
      toast(nextVal ? "AniList 2 yönlü anlık gönderim açıldı" : "AniList 2 yönlü anlık gönderim kapatıldı", "success");
    } catch (err) {
      chk.checked = !nextVal;
      toast(err.message, "error");
    }
  });
  ["#alIncAnime", "#alIncManga", "#alIncludeSynopsis", "#alAutoStart", "#alConflictMode"].forEach((sel) => {
    $(sel)?.addEventListener("change", () => saveAnilistSyncSettings(true));
  });
  $("#btnAlConnect")?.addEventListener("click", handleAnilistConnect);
  $("#btnAlDisconnect")?.addEventListener("click", handleAnilistDisconnect);
  $("#btnAlTest")?.addEventListener("click", handleAnilistTest);
  $("#btnAlPushAll")?.addEventListener("click", handleAnilistPushAll);
  $("#inputAlJsonFile")?.addEventListener("change", handleAnilistFileUpload);
  $("#btnAlImportJson")?.addEventListener("click", handleAnilistJsonPaste);
  $("#btnAlOpenDev")?.addEventListener("click", () => {
    api("/api/open-external", { method: "POST", body: JSON.stringify({ url: "https://anilist.co/settings/developer" }) }).catch(() => {
      window.open("https://anilist.co/settings/developer", "_blank");
    });
  });
  $("#btnAlCopyRedirect")?.addEventListener("click", async () => {
    const val = ($("#alCallbackUrlInput")?.value || "").trim();
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      toast("AniList Redirect URL kopyalandı", "success");
    } catch {
      $("#alCallbackUrlInput")?.select();
      toast("Adres seçildi — Ctrl+C ile kopyalayabilirsin", "info");
    }
  });
  $("#btnAlOpenAuth")?.addEventListener("click", async () => {
    const cid = ($("#alClientId")?.value || "").trim();
    if (!cid || !/^\d+$/.test(cid)) {
      toast("Önce AniList Developer sayfasından aldığın sayısal Client ID'yi gir (örn. 12345).", "error");
      return;
    }
    try {
      await api("/api/sync/anilist/settings", {
        method: "PUT",
        body: JSON.stringify({ settings: { client_id: cid } }),
      });
    } catch {
      // non-fatal
    }
    const authUrl = `https://anilist.co/api/v2/oauth/authorize?client_id=${encodeURIComponent(cid)}&response_type=token`;
    api("/api/open-external", { method: "POST", body: JSON.stringify({ url: authUrl }) }).catch(() => {
      window.open(authUrl, "_blank");
    });
    showAnilistResult("Tarayıcıda AniList izin ekranı açıldı — 'Authorize' dediğinde otomatik bağlanacak!", true);
    startAnilistOauthPolling();
  });

  // Device LAN Sync (PC <-> Android) bindings
  $("#btnDsHostStart")?.addEventListener("click", handleDsHostStart);
  $("#btnDsHostStop")?.addEventListener("click", handleDsHostStop);
  $("#btnDsNewPin")?.addEventListener("click", handleDsNewPin);
  $("#btnDsCopyPairing")?.addEventListener("click", handleDsCopyPairing);
  $("#btnDsDiscover")?.addEventListener("click", handleDsDiscover);
  $("#btnDsTestPeer")?.addEventListener("click", handleDsTestPeer);
  $("#btnDsSyncTwoWay")?.addEventListener("click", () => handleDsRunSync("two_way"));
  $("#btnDsSyncPull")?.addEventListener("click", () => handleDsRunSync("pull"));
  $("#btnDsSyncPush")?.addEventListener("click", () => handleDsRunSync("push"));
  $("#dsPeerUrl")?.addEventListener("input", () => {
    const raw = ($("#dsPeerUrl")?.value || "").trim();
    if (raw.includes("|")) {
      const [addrPart, pinPart] = raw.split("|", 2);
      if ($("#dsPeerUrl")) $("#dsPeerUrl").value = addrPart.trim();
      if ($("#dsPeerPin") && pinPart) $("#dsPeerPin").value = pinPart.replace(/\s+/g, "");
    }
  });

  $("#btnRefreshLogs")?.addEventListener("click", loadSystemLogs);
  $("#btnDownloadLogs")?.addEventListener("click", () => {
    window.location.href = "/api/logs/download";
  });
  $("#btnClearLogs")?.addEventListener("click", clearSystemLogs);
  $("#btnSaveLogSettings")?.addEventListener("click", saveLogSettings);
  $("#logsLevelFilter")?.addEventListener("change", loadSystemLogs);
  $("#logsCategoryFilter")?.addEventListener("change", loadSystemLogs);
  $("#logsSearchInput")?.addEventListener("input", () => loadSystemLogs());
  $("#btnSeedSamples").addEventListener("click", seedSampleData);
  $("#btnLaunchWidgetSettings").addEventListener("click", launchDesktopWidget);
  $("#btnShutdownApp").addEventListener("click", shutdownServer);

  // GitHub Update Checker bindings (read-only notification)
  $("#btnUpdateAvailable")?.addEventListener("click", openUpdateModal);
  $("#btnCheckUpdatesNow")?.addEventListener("click", () => checkForUpdatesUi({ force: true, silent: false }));
  $("#btnOpenUpdateNotes")?.addEventListener("click", openUpdateModal);
  $("#btnOpenGithubReleases")?.addEventListener("click", () => {
    openExternalUrlRaw(lastUpdateInfo?.releases_page || "https://github.com/vatoz661/AllMedia-tracker-app/releases");
  });
  $("#setAutoCheckUpdates")?.addEventListener("change", (ev) => handleToggleAutoCheckUpdates(ev.target.checked));
  $("#btnCloseUpdateModal")?.addEventListener("click", closeUpdateModal);
  $("#btnUpdCloseFooter")?.addEventListener("click", closeUpdateModal);
  $("#updateModal")?.addEventListener("click", (ev) => {
    if (ev.target === $("#updateModal")) closeUpdateModal();
  });
  $("#btnUpdOpenRelease")?.addEventListener("click", () => {
    if (lastUpdateInfo?.release_url) openExternalUrlRaw(lastUpdateInfo.release_url);
  });
  $("#btnUpdIgnoreVersion")?.addEventListener("click", handleIgnoreUpdateVersion);

  // General & Appearance Preferences bindings
  $("#btnQuickLang")?.addEventListener("click", () => {
    const nextLang = state.prefs?.language === "en" ? "tr" : "en";
    updateAppPreferences({ language: nextLang }, false);
  });
  $("#prefLangPicker")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-pref-lang]");
    if (btn) updateAppPreferences({ language: btn.dataset.prefLang }, false);
  });
  $("#prefThemePicker")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-pref-theme]");
    if (btn) updateAppPreferences({ theme: btn.dataset.prefTheme }, true);
  });
  $("#prefDensityPicker")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-pref-density]");
    if (btn) updateAppPreferences({ card_density: btn.dataset.prefDensity }, true);
  });
  $("#prefFontScalePicker")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-pref-font]");
    if (btn) updateAppPreferences({ font_scale: btn.dataset.prefFont }, true);
  });
  $("#prefLayoutModePicker")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-pref-layout]");
    if (btn) {
      try { localStorage.removeItem("medya_sidebar_mini"); } catch { /* ignore */ }
      updateAppPreferences({ layout_mode: btn.dataset.prefLayout }, true);
    }
  });
  $("#prefAutoMiniSidebar")?.addEventListener("change", (ev) => {
    try { localStorage.removeItem("medya_sidebar_mini"); } catch { /* ignore */ }
    updateAppPreferences({ auto_mini_sidebar: ev.target.checked }, true);
  });
  $("#prefReduceMotion")?.addEventListener("change", (ev) => {
    updateAppPreferences({ reduce_motion: ev.target.checked }, true);
  });
  $("#prefStartupView")?.addEventListener("change", (ev) => {
    updateAppPreferences({ startup_view: ev.target.value }, false);
  });
  $("#prefLibMode")?.addEventListener("change", (ev) => {
    state.libraryMode = ev.target.value;
    updateAppPreferences({ default_library_mode: ev.target.value }, false);
  });
  $("#prefLibSort")?.addEventListener("change", (ev) => {
    state.librarySort = ev.target.value;
    updateAppPreferences({ default_library_sort: ev.target.value }, false);
  });
  $("#prefDateFormat")?.addEventListener("change", (ev) => {
    updateAppPreferences({ date_format: ev.target.value }, false);
  });
  $("#prefRatingScale")?.addEventListener("change", (ev) => {
    updateAppPreferences({ rating_scale: ev.target.value }, false);
  });
  $("#prefConfirmDelete")?.addEventListener("change", (ev) => {
    updateAppPreferences({ confirm_delete: ev.target.checked }, true);
  });
  $("#btnResetAppPrefs")?.addEventListener("click", () => {
    updateAppPreferences(
      {
        language: "tr",
        theme: "dark",
        card_density: "normal",
        font_scale: "normal",
        layout_mode: "auto",
        auto_mini_sidebar: true,
        reduce_motion: false,
        startup_view: "dashboard",
        default_library_mode: "grid",
        default_library_sort: "updated_desc",
        date_format: "tr_short",
        rating_scale: "ten",
        confirm_delete: true,
      },
      false
    );
  });
}

let lastDeviceSyncStatus = null;

function formatPinReadable(pin) {
  const clean = String(pin || "").replace(/\s+/g, "");
  return clean.length === 6 ? `${clean.slice(0, 3)} ${clean.slice(3)}` : clean || "—";
}

function renderDeviceSyncStatus(st) {
  if (!st) return;
  lastDeviceSyncStatus = st;
  const running = Boolean(st.running);
  const badge = $("#navBadgeDeviceSync");
  if (badge) badge.style.display = running ? "inline-flex" : "none";

  const nameInput = $("#dsDeviceName");
  if (nameInput && !nameInput.value && st.device_name) {
    nameInput.value = st.device_name;
  }
  const peerInput = $("#dsPeerUrl");
  if (peerInput && !peerInput.value && st.last_peer_url) {
    peerInput.value = st.last_peer_url.replace(/^https?:\/\//i, "");
  }

  if ($("#btnDsHostStart")) $("#btnDsHostStart").style.display = running ? "none" : "inline-flex";
  if ($("#btnDsHostStop")) $("#btnDsHostStop").style.display = running ? "inline-flex" : "none";
  if ($("#btnDsNewPin")) $("#btnDsNewPin").style.display = running ? "inline-flex" : "none";
  if ($("#btnDsCopyPairing")) $("#btnDsCopyPairing").style.display = running ? "inline-flex" : "none";
  if ($("#dsHostActiveBox")) $("#dsHostActiveBox").style.display = running ? "block" : "none";

  if (running) {
    if ($("#dsAddrDisplay")) $("#dsAddrDisplay").textContent = st.primary_address || (st.addresses || [])[0] || `:${st.port}`;
    if ($("#dsPinDisplay")) $("#dsPinDisplay").textContent = formatPinReadable(st.pin);
    if ($("#dsHostStatusStrip")) {
      const extraIps = (st.addresses || []).length > 1 ? ` (Diğer IP: ${st.addresses.slice(1).join(", ")})` : "";
      const syncInfo = st.sync_count > 0 ? ` • ${st.sync_count} eşitleme tamamlandı` : "";
      $("#dsHostStatusStrip").textContent = `Aktif (${st.device_name}) • Port ${st.port}${syncInfo}${extraIps}`;
    }
  } else if ($("#dsHostStatusStrip")) {
    $("#dsHostStatusStrip").textContent = "Eşitleme sunucusu kapalı (Güvenli).";
  }

  if ($("#dsLastSyncStrip")) {
    $("#dsLastSyncStrip").textContent = st.last_sync_at
      ? `Son eşitleme (${st.last_sync_at}): ${st.last_sync_summary || "Tamamlandı"}`
      : "Henüz cihaz eşitlemesi yapılmadı.";
  }
}

async function loadDeviceSyncStatus() {
  try {
    const st = await api("/api/sync/device/status");
    renderDeviceSyncStatus(st);
  } catch {
    // ignore
  }
}

async function handleDsHostStart() {
  const btn = $("#btnDsHostStart");
  if (btn) btn.disabled = true;
  try {
    const device_name = ($("#dsDeviceName")?.value || "").trim();
    const st = await api("/api/sync/device/host/start", {
      method: "POST",
      body: JSON.stringify({ device_name }),
    });
    renderDeviceSyncStatus(st);
    toast("Wi-Fi eşitleme sunucusu başlatıldı ✓", "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function handleDsHostStop() {
  try {
    const st = await api("/api/sync/device/host/stop", { method: "POST", body: "{}" });
    renderDeviceSyncStatus(st);
    toast("Wi-Fi eşitleme sunucusu durduruldu.", "info");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleDsNewPin() {
  try {
    const st = await api("/api/sync/device/host/new-pin", { method: "POST", body: "{}" });
    renderDeviceSyncStatus(st);
    toast("Yeni 6 haneli PIN üretildi.", "info");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleDsCopyPairing() {
  const code = lastDeviceSyncStatus?.pairing_code || "";
  if (!code) return;
  try {
    await navigator.clipboard.writeText(code);
    toast("Eşleştirme kodu kopyalandı ✓", "success");
  } catch {
    toast(`Eşleştirme kodu: ${code}`, "info");
  }
}

async function handleDsDiscover() {
  const btn = $("#btnDsDiscover");
  const listEl = $("#dsDiscoveredList");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Taranıyor...";
  }
  try {
    const res = await api("/api/sync/device/discover?timeout=1.3");
    const peers = res.peers || [];
    if (!listEl) return;
    listEl.style.display = "flex";
    if (!peers.length) {
      listEl.innerHTML = `<div class="ds-peer-empty">Aynı Wi-Fi ağında açık sunucu bulunamadı. Karşı cihazda sunucuyu başlattığından emin ol veya IP adresini elle gir.</div>`;
    } else {
      listEl.innerHTML = peers
        .map(
          (p) => `
          <button type="button" class="ds-peer-chip" data-peer-addr="${escOpt(p.address)}">
            <span>${p.platform === "android" ? "<i>smartphone</i>" : "<i>desktop_windows</i>"} <strong>${escOpt(p.device_name)}</strong></span>
            <small>${escOpt(p.address)}</small>
          </button>`
        )
        .join("");
      listEl.querySelectorAll(".ds-peer-chip").forEach((chip) => {
        chip.addEventListener("click", () => {
          if ($("#dsPeerUrl")) $("#dsPeerUrl").value = chip.dataset.peerAddr || "";
          $("#dsPeerPin")?.focus();
          toast("Cihaz seçildi — şimdi 6 haneli PIN'i gir.", "info");
        });
      });
    }
  } catch (err) {
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Aynı Wi-Fi'daki Cihazları Tara";
    }
  }
}

async function handleDsTestPeer() {
  const peer_url = ($("#dsPeerUrl")?.value || "").trim();
  const pin = ($("#dsPeerPin")?.value || "").trim();
  const banner = $("#dsSyncResult");
  try {
    const res = await api("/api/sync/device/test", {
      method: "POST",
      body: JSON.stringify({ peer_url, pin }),
    });
    if (banner) {
      banner.style.display = "block";
      banner.className = "mal-result-banner success";
      banner.textContent = res.message || "Bağlantı başarılı ✓";
    }
    toast(res.message || "Bağlantı başarılı ✓", "success");
  } catch (err) {
    if (banner) {
      banner.style.display = "block";
      banner.className = "mal-result-banner error";
      banner.textContent = err.message;
    }
    toast(err.message, "error");
  }
}

async function handleDsRunSync(direction) {
  const peer_url = ($("#dsPeerUrl")?.value || "").trim();
  const pin = ($("#dsPeerPin")?.value || "").trim();
  const strategy = ($("#dsSyncStrategy")?.value || "smart_merge").trim();
  const sync_media = Boolean($("#dsSyncMedia")?.checked);
  if (direction !== "two_way" && strategy === "replace") {
    const msg =
      direction === "pull"
        ? "Bu cihazdaki tüm veriler karşı cihazdaki verilerle DEĞİŞTİRİLSİN mi?"
        : "Karşı cihazdaki tüm veriler bu cihazdaki verilerle DEĞİŞTİRİLSİN mi?";
    if (!confirm(msg)) return;
  }
  const btns = ["#btnDsSyncTwoWay", "#btnDsSyncPull", "#btnDsSyncPush"].map((s) => $(s)).filter(Boolean);
  btns.forEach((b) => (b.disabled = true));
  const banner = $("#dsSyncResult");
  if (banner) {
    banner.style.display = "block";
    banner.className = "mal-result-banner";
    banner.textContent = "Eşitleme yapılıyor (veriler ve medya aktarılıyor)...";
  }
  try {
    const res = await api("/api/sync/device/run", {
      method: "POST",
      body: JSON.stringify({ peer_url, pin, direction, strategy, sync_media }),
    });
    if (banner) {
      banner.style.display = "block";
      banner.className = "mal-result-banner success";
      banner.textContent = ` ${res.summary}`;
    }
    toast("Cihaz eşitleme tamamlandı ✓", "success");
    await loadDeviceSyncStatus();
    await actions.loadEntries?.();
    await actions.loadGifs?.();
    await actions.loadDramas?.();
  } catch (err) {
    if (banner) {
      banner.style.display = "block";
      banner.className = "mal-result-banner error";
      banner.textContent = ` ${err.message}`;
    }
    toast(err.message, "error");
  } finally {
    btns.forEach((b) => (b.disabled = false));
  }
}

let lastUpdateInfo = null;

function renderSafeReleaseNotesHtml(mdText) {
  const raw = String(mdText || "").trim();
  if (!raw) {
    return `<p style="color:var(--text-muted);margin:0">Bu sürüm için açıklama notu eklenmemiş — detaylar için GitHub sayfasını açabilirsin.</p>`;
  }
  const lines = raw.split(/\r?\n/);
  const out = [];
  let inList = false;
  const inlineFmt = (s) => esc(s)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");

  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed) {
      if (inList) { out.push("</ul>"); inList = false; }
      continue;
    }
    const hMatch = trimmed.match(/^#{1,4}\s+(.+)$/);
    if (hMatch) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h4>${inlineFmt(hMatch[1])}</h4>`);
      continue;
    }
    const liMatch = trimmed.match(/^[-*•]\s+(.+)$/);
    if (liMatch) {
      if (!inList) { out.push("<ul>"); inList = true; }
      out.push(`<li>${inlineFmt(liMatch[1])}</li>`);
      continue;
    }
    if (inList) { out.push("</ul>"); inList = false; }
    out.push(`<p>${inlineFmt(trimmed)}</p>`);
  }
  if (inList) out.push("</ul>");
  return out.join("\n");
}

function renderUpdateStatusUi(info) {
  if (!info) return;
  lastUpdateInfo = info;

  const pill = $("#btnUpdateAvailable");
  if (pill) {
    if (info.show_banner && info.has_update) {
      pill.style.display = "inline-flex";
      pill.textContent = `Yeni: ${info.tag_name || `v${info.latest_version}`}`;
      pill.title = `Yeni sürüm mevcut: ${info.release_name || info.tag_name} — Yenilikleri görmek için tıkla`;
    } else {
      pill.style.display = "none";
    }
  }

  if ($("#setAutoCheckUpdates")) {
    $("#setAutoCheckUpdates").checked = info.auto_check_on_start !== false;
  }

  const notesBtn = $("#btnOpenUpdateNotes");
  if (notesBtn) {
    notesBtn.style.display = (info.release_notes || info.has_update) ? "inline-flex" : "none";
  }

  const strip = $("#updateStatusStrip");
  if (strip) {
    const chkAt = info.checked_at ? ` · Son kontrol: ${info.checked_at}` : "";
    if (info.has_update) {
      const ignNote = info.ignored ? " (Hatırlatma gizlendi)" : "";
      strip.textContent = `Yeni sürüm mevcut: v${info.current_version} → ${info.tag_name || `v${info.latest_version}`}${ignNote}${chkAt}`;
    } else if (info.offline && info.message) {
      strip.textContent = `v${info.current_version} — ${info.message}`;
    } else if (info.no_releases) {
      strip.textContent = `ℹ️ Mevcut sürüm: v${info.current_version} — ${info.message || "Henüz yayınlanmış GitHub Release yok."}${chkAt}`;
    } else {
      strip.textContent = `En güncel sürümü kullanıyorsun (v${info.current_version})${chkAt}`;
    }
  }
}

async function checkForUpdatesUi({ force = false, silent = true } = {}) {
  const btn = $("#btnCheckUpdatesNow");
  if (!silent && btn) {
    btn.disabled = true;
    btn.textContent = "Kontrol ediliyor...";
  }
  try {
    const info = await api(`/api/updates/check?force=${force ? "1" : "0"}`);
    renderUpdateStatusUi(info);
    if (!silent) {
      if (info.has_update) {
        toast(`Yeni sürüm bulundu: ${info.tag_name || `v${info.latest_version}`}`, "success");
        openUpdateModal();
      } else if (info.offline || info.no_releases) {
        toast(info.message || "Güncelleme bilgisi alınamadı.", "info");
      } else {
        toast(`Uygulaman güncel (v${info.current_version})`, "success");
      }
    }
    return info;
  } catch (err) {
    if (!silent) toast(err.message, "error");
    return null;
  } finally {
    if (!silent && btn) {
      btn.disabled = false;
      btn.textContent = "Şimdi Kontrol Et";
    }
  }
}

function openUpdateModal() {
  const info = lastUpdateInfo;
  const modal = $("#updateModal");
  if (!modal || !info) return;

  if ($("#updModalTitle")) {
    $("#updModalTitle").textContent = info.has_update
      ?`Yeni Güncelleme: ${info.release_name || info.tag_name}`
      : `Sürüm Notları: ${info.release_name || `v${info.current_version}`}`;
  }
  if ($("#updVersionPill")) {
    $("#updVersionPill").textContent = info.has_update
      ? `v${info.current_version} → ${info.tag_name || `v${info.latest_version}`}`
      : `v${info.current_version}`;
  }
  if ($("#updPublishedDate")) {
    $("#updPublishedDate").textContent = info.published_at ?`Yayın tarihi: ${info.published_at}` : "";
  }
  if ($("#updReleaseNotes")) {
    $("#updReleaseNotes").innerHTML = renderSafeReleaseNotesHtml(info.release_notes);
  }
  if ($("#btnUpdIgnoreVersion")) {
    $("#btnUpdIgnoreVersion").style.display = info.has_update ? "inline-flex" : "none";
  }

  const assetsSec = $("#updAssetsSection");
  const assetsList = $("#updAssetsList");
  const assets = Array.isArray(info.assets) ? info.assets : [];
  if (assetsSec && assetsList) {
    if (assets.length) {
      assetsSec.style.display = "block";
      const isAndroid = Boolean(info.is_android);
      assetsList.innerHTML = assets.map((a) => {
        const isRec = isAndroid ? a.kind === "android" : a.kind === "windows_setup";
        const ico = a.kind === "android" ?"" : (a.kind === "windows_setup" ?"" : "");
        const sizeTxt = a.size_mb > 0 ? `${a.size_mb} MB` : "";
        return `
          <button type="button" class="upd-asset-row ${isRec ? "is-recommended" : ""}" data-upd-dl="${esc(a.download_url)}">
            <span>${ico} <strong>${esc(a.name)}</strong>${isRec ? ` <small class="upd-rec-tag">Bu cihaz için önerilen</small>` : ""}</span>
            <small>${esc(sizeTxt)} <i>download</i></small>
          </button>`;
      }).join("");
      assetsList.querySelectorAll("[data-upd-dl]").forEach((btn) => {
        btn.addEventListener("click", () => openExternalUrlRaw(btn.dataset.updDl));
      });
    } else {
      assetsSec.style.display = "none";
      assetsList.innerHTML = "";
    }
  }

  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
}

function closeUpdateModal() {
  const modal = $("#updateModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
}

async function handleToggleAutoCheckUpdates(enabled) {
  try {
    const info = await api("/api/updates/settings", {
      method: "PUT",
      body: JSON.stringify({ settings: { auto_check_on_start: Boolean(enabled) } }),
    });
    renderUpdateStatusUi(info);
    toast(enabled ? "Açılışta güncelleme kontrolü açıldı ✓" : "Açılışta güncelleme kontrolü kapatıldı.", "info");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleIgnoreUpdateVersion() {
  if (!lastUpdateInfo?.latest_version) return;
  try {
    const info = await api("/api/updates/settings", {
      method: "PUT",
      body: JSON.stringify({ settings: { ignored_version: lastUpdateInfo.latest_version } }),
    });
    renderUpdateStatusUi(info);
    closeUpdateModal();
    toast(`${lastUpdateInfo.tag_name || `v${lastUpdateInfo.latest_version}`} hatırlatması gizlendi.`, "info");
  } catch (err) {
    toast(err.message, "error");
  }
}

/* -------------------- HowLongToBeat Sync -------------------- */

let hltbAutoSyncDone = false;

function renderHltbSyncStatus(res) {
  if (!res) return;
  const cfg = res.settings || {};
  const st = res.stats || {};
  if ($("#hltbUsername") && !$("#hltbUsername").matches(":focus")) {
    $("#hltbUsername").value = cfg.username || "";
  }
  if ($("#hltbConflictMode")) {
    $("#hltbConflictMode").value = cfg.conflict_mode || "fill_missing";
  }
  if ($("#hltbAutoStart")) {
    $("#hltbAutoStart").checked = Boolean(cfg.auto_sync_on_start);
  }
  const badge = $("#navBadgeHltb");
  if (badge) {
    badge.textContent = String(st.linked_games || 0);
    badge.style.display = (st.linked_games || 0) > 0 ? "inline-flex" : "none";
  }
  if ($("#hltbStatusBadge")) {
    $("#hltbStatusBadge").textContent = cfg.last_sync_at ? `Son: ${cfg.last_sync_at.slice(0, 16)}` : "Hazır";
  }
  if ($("#hltbStatsStrip")) {
    const baseText = ` ${st.total_games || 0} oyun • ${st.linked_games || 0} HLTB bağlı • ${st.with_benchmarks || 0} kıyaslama süresi dolu (${st.missing_benchmarks || 0} eksik)`;
    $("#hltbStatsStrip").textContent = cfg.last_sync_summary ? `${baseText} — ${cfg.last_sync_summary}` : baseText;
  }
}

async function loadHltbSyncStatus() {
  try {
    const res = await api("/api/sync/hltb/status");
    renderHltbSyncStatus(res);
  } catch (err) {
    const msg = String(err?.message || "");
    if (msg.includes("Bulunamadı") || msg.includes("Uç nokta") || msg.includes("404") || msg.includes("501")) {
      showHltbResult(
        "Arka planda eski sunucu sürümü çalışıyor. Ayarlar → Tarayıcı & Uygulama → 'Uygulamayı Kapat'dedikten sonra uygulamayı yeniden başlat.",
        false
      );
    }
  }
}

async function saveHltbSyncSettings(silent = false) {
  const isSilent = silent === true;
  const settings = {
    username: ($("#hltbUsername")?.value || "").trim(),
    conflict_mode: $("#hltbConflictMode")?.value || "fill_missing",
    auto_sync_on_start: Boolean($("#hltbAutoStart")?.checked),
  };
  try {
    const res = await api("/api/sync/hltb/settings", {
      method: "PUT",
      body: JSON.stringify({ settings }),
    });
    renderHltbSyncStatus(res);
    if (!isSilent) toast("HowLongToBeat ayarları kaydedildi", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

function showHltbResult(msg, ok = true) {
  const banner = $("#hltbSyncResult");
  if (!banner) return;
  banner.style.display = "block";
  banner.className = `mal-result-banner ${ok ? "success" : "error"}`;
  banner.textContent = msg;
}

async function handleHltbPullUsername() {
  const btn = $("#btnHltbPullUsername");
  const username = ($("#hltbUsername")?.value || "").trim();
  const conflict_mode = $("#hltbConflictMode")?.value || "fill_missing";
  if (!username) {
    toast("Önce HowLongToBeat kullanıcı adını gir.", "error");
    $("#hltbUsername")?.focus();
    return;
  }
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Çekiliyor...";
  }
  try {
    const res = await api("/api/sync/hltb/pull", {
      method: "POST",
      body: JSON.stringify({ username, conflict_mode }),
    });
    showHltbResult(` ${res.summary}`, true);
    toast("HowLongToBeat çekimi tamamlandı ✓", "success");
    await loadHltbSyncStatus();
    await actions.loadEntries?.();
  } catch (err) {
    showHltbResult(` ${err.message}`, false);
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "HLTB'den Çek";
    }
  }
}

async function handleHltbFileUpload(ev) {
  const file = ev.target?.files?.[0];
  if (!file) return;
  const conflict_mode = $("#hltbConflictMode")?.value || "fill_missing";
  try {
    const text = await file.text();
    const trimmed = text.trim();
    const isJson = file.name.toLowerCase().endsWith(".json") || trimmed.startsWith("\u007b") || trimmed.startsWith("\u005b");
    const res = isJson
      ? await api("/api/sync/hltb/import-json", { method: "POST", body: JSON.stringify({ json_text: text, conflict_mode }) })
      : await api("/api/sync/hltb/import-csv", { method: "POST", body: JSON.stringify({ csv_text: text, conflict_mode }) });
    showHltbResult(` ${res.summary}`, true);
    toast("HLTB dosyası başarıyla aktarıldı ✓", "success");
    await loadHltbSyncStatus();
    await actions.loadEntries?.();
  } catch (err) {
    showHltbResult(` ${err.message}`, false);
    toast(err.message, "error");
  } finally {
    ev.target.value = "";
  }
}

async function handleHltbJsonPasteImport() {
  const raw = ($("#hltbJsonPaste")?.value || "").trim();
  const conflict_mode = $("#hltbConflictMode")?.value || "fill_missing";
  if (!raw) {
    toast("Aktarmak için önce JSON metnini yapıştır.", "error");
    return;
  }
  try {
    const res = await api("/api/sync/hltb/import-json", {
      method: "POST",
      body: JSON.stringify({ json_text: raw, conflict_mode }),
    });
    if ($("#hltbJsonPaste")) $("#hltbJsonPaste").value = "";
    showHltbResult(` ${res.summary}`, true);
    toast("HLTB JSON başarıyla aktarıldı ✓", "success");
    await loadHltbSyncStatus();
    await actions.loadEntries?.();
  } catch (err) {
    showHltbResult(` ${err.message}`, false);
    toast(err.message, "error");
  }
}

async function handleHltbFillBenchmarks() {
  const btn = $("#btnHltbFillBenchmarks");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Süreler çekiliyor...";
  }
  try {
    const res = await api("/api/sync/hltb/fill-benchmarks", {
      method: "POST",
      body: JSON.stringify({ limit: 15 }),
    });
    showHltbResult(` ${res.message}`, true);
    toast(res.message || "HLTB süreleri güncellendi ✓", "success");
    await loadHltbSyncStatus();
    await actions.loadEntries?.();
  } catch (err) {
    showHltbResult(` ${err.message}`, false);
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Eksik Oyun Sürelerini Doldur";
    }
  }
}

async function runHltbAutoSyncIfEnabled() {
  if (hltbAutoSyncDone) return;
  hltbAutoSyncDone = true;
  try {
    const st = await api("/api/sync/hltb/status");
    if (st?.settings?.auto_sync_on_start && st?.settings?.username) {
      const res = await api("/api/sync/hltb/pull", {
        method: "POST",
        body: JSON.stringify({
          username: st.settings.username,
          conflict_mode: st.settings.conflict_mode || "fill_missing",
        }),
      });
      if ((res.added || 0) + (res.updated || 0) > 0) {
        toast(`HLTB otomatik senkron: ${res.summary}`, "info");
        await actions.loadEntries?.();
      }
    }
  } catch {
    // silent auto-sync failure
  }
}

/* -------------------- MangaDex API v5 & MDList Sync -------------------- */

let mdAutoSyncDone = false;

function showMangadexResult(message, ok = true) {
  const el = $("#mdSyncResult");
  if (!el) return;
  el.style.display = "block";
  el.className = `mal-result-banner ${ok ? "is-ok" : "is-err"}`;
  el.textContent = message;
}

function renderMangadexSyncStatus(res) {
  const cfg = res?.settings || {};
  const st = res?.stats || {};
  const connected = Boolean(cfg.connected);

  if ($("#mdModeTag")) {
    $("#mdModeTag").textContent = connected ? `Bağlı (${cfg.username || "API v5"})` : "Bağlı Değil";
    $("#mdModeTag").className = `mal-api-mode-tag ${connected ? "is-ok" : ""}`;
  }
  if ($("#mdConnectedBar")) {
    $("#mdConnectedBar").style.display = connected ? "flex" : "none";
  }
  if ($("#mdConnectFormWrap")) {
    $("#mdConnectFormWrap").style.display = connected ? "none" : "block";
  }
  if ($("#mdConnectedChip")) {
    $("#mdConnectedChip").innerHTML = `<i data-ic="verified">verified</i> ${esc(cfg.username || "MangaDex Hesabı")}`;
  }
  if ($("#mdUsername") && !$("#mdUsername").matches(":focus") && cfg.username) {
    $("#mdUsername").value = cfg.username;
  }
  if ($("#mdClientId") && cfg.has_client_id && !$("#mdClientId").value) {
    $("#mdClientId").placeholder = "Kayıtlı (değiştirmek için yenisini yaz)";
  }
  if ($("#mdClientSecret") && cfg.has_client_secret && !$("#mdClientSecret").value) {
    $("#mdClientSecret").placeholder = "Kayıtlı (değiştirmek için yenisini yaz)";
  }
  if ($("#mdConflictMode")) $("#mdConflictMode").value = cfg.conflict_mode || "fill_missing";
  if ($("#mdTwoWayPush")) {
    $("#mdTwoWayPush").checked = Boolean(cfg.two_way_push);
    $("#mdTwoWayPush").disabled = !connected;
  }
  if ($("#mdIncludeReadMarkers")) $("#mdIncludeReadMarkers").checked = cfg.include_read_markers !== false;
  if ($("#mdIncludeSynopsis")) $("#mdIncludeSynopsis").checked = cfg.include_synopsis !== false;
  if ($("#mdIncludeNsfw")) $("#mdIncludeNsfw").checked = Boolean(cfg.include_nsfw);
  if ($("#mdAutoStart")) $("#mdAutoStart").checked = Boolean(cfg.auto_sync_on_start);
  if ($("#mdPublicListInput") && !$("#mdPublicListInput").matches(":focus") && cfg.last_list_id && !$("#mdPublicListInput").value) {
    $("#mdPublicListInput").value = cfg.last_list_id;
  }

  const badge = $("#navBadgeMd");
  if (badge) {
    const linked = Number(st.linked_manga || 0);
    badge.textContent = String(linked);
    badge.style.display = linked > 0 ? "inline-flex" : "none";
  }
  if ($("#mdStatusBadge")) {
    $("#mdStatusBadge").textContent = connected
      ? (cfg.last_sync_at ? `Son: ${cfg.last_sync_at.slice(0, 16)}` : "Bağlı")
      : (cfg.last_sync_at ? `Son: ${cfg.last_sync_at.slice(0, 16)}` : "Hazır");
  }
  if ($("#mdStatsStrip")) {
    const baseText = `${st.total_manga || 0} manga · ${st.linked_manga || 0} MangaDex bağlı`;
    $("#mdStatsStrip").textContent = cfg.last_sync_summary ? `${baseText} — ${cfg.last_sync_summary}` : baseText;
  }
}

async function loadMangadexSyncStatus() {
  try {
    const res = await api("/api/sync/mangadex/status");
    renderMangadexSyncStatus(res);
  } catch {
    // non-fatal
  }
}

async function saveMangadexSyncSettings(silent = false) {
  const isSilent = silent === true;
  try {
    const payload = {
      conflict_mode: $("#mdConflictMode")?.value || "fill_missing",
      two_way_push: Boolean($("#mdTwoWayPush")?.checked),
      include_read_markers: Boolean($("#mdIncludeReadMarkers")?.checked),
      include_synopsis: Boolean($("#mdIncludeSynopsis")?.checked),
      include_nsfw: Boolean($("#mdIncludeNsfw")?.checked),
      auto_sync_on_start: Boolean($("#mdAutoStart")?.checked),
    };
    const cid = ($("#mdClientId")?.value || "").trim();
    const csec = ($("#mdClientSecret")?.value || "").trim();
    const uname = ($("#mdUsername")?.value || "").trim();
    if (cid) payload.client_id = cid;
    if (csec) payload.client_secret = csec;
    if (uname) payload.username = uname;

    const res = await api("/api/sync/mangadex/settings", {
      method: "PUT",
      body: JSON.stringify({ settings: payload }),
    });
    renderMangadexSyncStatus(res);
    if (!isSilent) toast("MangaDex tercihleri kaydedildi", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleMangadexConnect() {
  const btn = $("#btnMdConnect");
  const client_id = ($("#mdClientId")?.value || "").trim();
  const client_secret = ($("#mdClientSecret")?.value || "").trim();
  const username = ($("#mdUsername")?.value || "").trim();
  const password = $("#mdPassword")?.value || "";
  if (!username || !password) {
    toast("Bağlanmak için MangaDex kullanıcı adı ve şifreni gir.", "error");
    return;
  }
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Bağlanıyor...";
  }
  try {
    const res = await api("/api/sync/mangadex/connect", {
      method: "POST",
      body: JSON.stringify({ client_id, client_secret, username, password }),
    });
    if ($("#mdPassword")) $("#mdPassword").value = "";
    if ($("#mdClientId")) $("#mdClientId").value = "";
    if ($("#mdClientSecret")) $("#mdClientSecret").value = "";
    showMangadexResult(res.message || "MangaDex bağlandı", true);
    toast(res.message || "MangaDex hesabı bağlandı", "success");
    await loadMangadexSyncStatus();
  } catch (err) {
    showMangadexResult(err.message, false);
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-ic="link">link</i> MangaDex'e Bağlan`;
    }
  }
}

async function handleMangadexDisconnect() {
  if (!confirm("MangaDex bağlantısı kesilsin mi? (Kayıtlı belirteçler silinir, kütüphanendeki mangalar korunur)")) return;
  try {
    await api("/api/sync/mangadex/disconnect", {
      method: "POST",
      body: JSON.stringify({ clear_credentials: false }),
    });
    toast("MangaDex bağlantısı kesildi.", "info");
    await loadMangadexSyncStatus();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleMangadexTest() {
  try {
    const res = await api("/api/sync/mangadex/test", { method: "POST", body: JSON.stringify({}) });
    showMangadexResult(res.message || "Bağlantı başarılı", true);
    toast(res.message || "Bağlantı doğrulandı", "success");
  } catch (err) {
    showMangadexResult(err.message, false);
    toast(err.message, "error");
  }
}

async function handleMangadexPull() {
  const btn = $("#btnMdPull");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Çekiliyor...";
  }
  try {
    const res = await api("/api/sync/mangadex/pull", {
      method: "POST",
      body: JSON.stringify({
        conflict_mode: $("#mdConflictMode")?.value || "fill_missing",
        include_read_markers: Boolean($("#mdIncludeReadMarkers")?.checked),
        include_synopsis: Boolean($("#mdIncludeSynopsis")?.checked),
      }),
    });
    renderMangadexSyncStatus(res);
    showMangadexResult(`MangaDex çekimi tamamlandı: ${res.summary}`, true);
    toast("MangaDex senkronizasyonu tamamlandı", "success");
    await actions.loadEntries?.();
  } catch (err) {
    showMangadexResult(err.message, false);
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-ic="sync">sync</i> MangaDex'ten Çek`;
    }
  }
}

async function handleMangadexPushAll() {
  const btn = $("#btnMdPushAll");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Gönderiliyor...";
  }
  try {
    const res = await api("/api/sync/mangadex/push-all", { method: "POST", body: JSON.stringify({}) });
    renderMangadexSyncStatus(res);
    showMangadexResult(`MangaDex gönderimi: ${res.summary}`, true);
    toast("Bağlı mangalar MangaDex'e gönderildi", "success");
  } catch (err) {
    showMangadexResult(err.message, false);
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-ic="upload">upload</i> Tümünü Gönder`;
    }
  }
}

async function handleMangadexPullList() {
  const list_id = ($("#mdPublicListInput")?.value || "").trim();
  if (!list_id) {
    toast("Önce bir MangaDex MDList linki veya UUID yapıştır.", "error");
    return;
  }
  const btn = $("#btnMdPullList");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Çekiliyor...";
  }
  try {
    const res = await api("/api/sync/mangadex/pull-list", {
      method: "POST",
      body: JSON.stringify({
        list_id,
        conflict_mode: $("#mdConflictMode")?.value || "fill_missing",
      }),
    });
    renderMangadexSyncStatus(res);
    showMangadexResult(`MDList (${res.list_name || list_id}): ${res.summary}`, true);
    toast("Public MDList aktarıldı", "success");
    await actions.loadEntries?.();
  } catch (err) {
    showMangadexResult(err.message, false);
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-ic="download">download</i> Listeyi Kütüphaneye Çek`;
    }
  }
}

async function handleMangadexFileUpload(ev) {
  const file = ev.target?.files?.[0];
  if (!file) return;
  try {
    const text = await file.text();
    const res = await api("/api/sync/mangadex/import-json", {
      method: "POST",
      body: JSON.stringify({
        json_text: text,
        conflict_mode: $("#mdConflictMode")?.value || "fill_missing",
      }),
    });
    renderMangadexSyncStatus(res);
    showMangadexResult(`JSON aktarımı: ${res.summary}`, true);
    toast("MangaDex JSON dosyası aktarıldı", "success");
    await actions.loadEntries?.();
  } catch (err) {
    showMangadexResult(err.message, false);
    toast(err.message, "error");
  } finally {
    ev.target.value = "";
  }
}

async function handleMangadexJsonPaste() {
  const raw = ($("#mdJsonPaste")?.value || "").trim();
  if (!raw) {
    toast("Aktarmak için önce JSON metnini yapıştır.", "error");
    return;
  }
  try {
    const res = await api("/api/sync/mangadex/import-json", {
      method: "POST",
      body: JSON.stringify({
        json_text: raw,
        conflict_mode: $("#mdConflictMode")?.value || "fill_missing",
      }),
    });
    if ($("#mdJsonPaste")) $("#mdJsonPaste").value = "";
    renderMangadexSyncStatus(res);
    showMangadexResult(`JSON aktarımı: ${res.summary}`, true);
    toast("MangaDex JSON aktarıldı", "success");
    await actions.loadEntries?.();
  } catch (err) {
    showMangadexResult(err.message, false);
    toast(err.message, "error");
  }
}

async function runMangadexAutoSyncIfEnabled() {
  if (mdAutoSyncDone) return;
  mdAutoSyncDone = true;
  try {
    const st = await api("/api/sync/mangadex/status");
    if (st?.settings?.auto_sync_on_start && st?.settings?.connected) {
      const res = await api("/api/sync/mangadex/pull", {
        method: "POST",
        body: JSON.stringify({ conflict_mode: st.settings.conflict_mode || "fill_missing" }),
      });
      if ((res.added || 0) + (res.updated || 0) > 0) {
        toast(`MangaDex otomatik senkron: ${res.summary}`, "info");
        await actions.loadEntries?.();
      }
    }
  } catch {
    // silent auto-sync failure
  }
}

/* -------------------- AniList GraphQL API v2 Sync -------------------- */

let alAutoSyncDone = false;
let alOauthPollTimer = null;
let alPullInFlight = false;
let alLastAutoPullTs = 0;
let alLiveTwoWayActive = false;
let alLiveListenersBound = false;
let alPeriodicTimer = null;

function stopAnilistOauthPolling() {
  if (alOauthPollTimer) {
    clearInterval(alOauthPollTimer);
    alOauthPollTimer = null;
  }
}

async function runAnilistBackgroundPull(reason = "auto", { force = false } = {}) {
  if (alPullInFlight) return;
  const now = Date.now();
  if (!force && now - alLastAutoPullTs < 15000) return;
  alPullInFlight = true;
  alLastAutoPullTs = now;
  try {
    const st = await api("/api/sync/anilist/status");
    const cfg = st?.settings || {};
    const canPull = Boolean(cfg.connected || cfg.username);
    const shouldPull = force || Boolean(cfg.auto_sync_on_start || (cfg.connected && cfg.two_way_push));
    alLiveTwoWayActive = Boolean(cfg.connected && cfg.two_way_push);
    if (!canPull || !shouldPull) return;
    const res = await api("/api/sync/anilist/pull", {
      method: "POST",
      body: JSON.stringify({
        username: cfg.username || "",
        conflict_mode: cfg.conflict_mode || "fill_missing",
      }),
    });
    renderAnilistSyncStatus(res);
    if ((res.added || 0) + (res.updated || 0) > 0) {
      toast(`AniList senkronize edildi: ${res.summary}`, "info");
      await actions.loadEntries?.();
    }
  } catch {
    // silent background sync failure
  } finally {
    alPullInFlight = false;
  }
}

function ensureAnilistLiveSyncListeners() {
  if (alLiveListenersBound) return;
  alLiveListenersBound = true;
  const triggerIfActive = () => {
    if (!alLiveTwoWayActive) return;
    if (document.visibilityState === "hidden") return;
    runAnilistBackgroundPull("focus");
  };
  window.addEventListener("focus", triggerIfActive);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") triggerIfActive();
  });
  alPeriodicTimer = setInterval(() => {
    if (alLiveTwoWayActive && document.visibilityState === "visible") {
      runAnilistBackgroundPull("interval");
    }
  }, 120000);
}

function startAnilistOauthPolling() {
  stopAnilistOauthPolling();
  let ticks = 0;
  alOauthPollTimer = setInterval(async () => {
    ticks += 1;
    if (ticks > 60) {
      stopAnilistOauthPolling();
      return;
    }
    try {
      const st = await api("/api/sync/anilist/status");
      if (st?.settings?.connected) {
        stopAnilistOauthPolling();
        renderAnilistSyncStatus(st);
        showAnilistResult(`AniList hesabı otomatik bağlandı: ${st.settings.username || "AniList"}`, true);
        toast(`AniList bağlandı: ${st.settings.username || "AniList"}`, "success");
        runAnilistBackgroundPull("connect", { force: true });
      }
    } catch {
      // ignore transient poll errors
    }
  }, 1500);
}

function showAnilistResult(message, ok = true) {
  const el = $("#alSyncResult");
  if (!el) return;
  el.style.display = "block";
  el.className = `mal-result-banner ${ok ? "is-ok" : "is-err"}`;
  el.textContent = message;
}

function renderAnilistSyncStatus(res) {
  const cfg = res?.settings || {};
  const st = res?.stats || {};
  const connected = Boolean(cfg.connected);
  alLiveTwoWayActive = Boolean(connected && cfg.two_way_push);
  if (alLiveTwoWayActive) ensureAnilistLiveSyncListeners();

  if ($("#alModeTag")) {
    $("#alModeTag").textContent = connected ? `OAuth2 Bağlı (${cfg.username || "AniList"})` : (cfg.username ? `Public (${cfg.username})` : "Hazır");
    $("#alModeTag").className = `mal-api-mode-tag ${connected ? "is-ok" : ""}`;
  }
  if ($("#alConnectedBar")) $("#alConnectedBar").style.display = connected ? "flex" : "none";
  if ($("#alConnectFormWrap")) $("#alConnectFormWrap").style.display = connected ? "none" : "block";
  if ($("#alConnectedChip")) {
    $("#alConnectedChip").innerHTML = `<i data-ic="verified">verified</i> ${esc(cfg.username || "AniList Hesabı")}`;
  }
  if ($("#alUsername") && !$("#alUsername").matches(":focus") && cfg.username) {
    $("#alUsername").value = cfg.username;
  }
  if ($("#alCallbackUrlInput") && res?.callback_url) {
    $("#alCallbackUrlInput").value = res.callback_url;
  }
  if ($("#alClientId") && !$("#alClientId").matches(":focus") && cfg.client_id) {
    $("#alClientId").value = cfg.client_id;
  }
  if ($("#alClientSecret") && cfg.has_client_secret && !$("#alClientSecret").value) {
    $("#alClientSecret").placeholder = "Kayıtlı (değiştirmek için yenisini yaz)";
  }
  if ($("#alConflictMode")) $("#alConflictMode").value = cfg.conflict_mode || "fill_missing";
  if ($("#alIncAnime")) $("#alIncAnime").checked = cfg.include_anime !== false;
  if ($("#alIncManga")) $("#alIncManga").checked = cfg.include_manga !== false;
  if ($("#alIncludeSynopsis")) $("#alIncludeSynopsis").checked = cfg.include_synopsis !== false;
  if ($("#alAutoStart")) $("#alAutoStart").checked = Boolean(cfg.auto_sync_on_start);
  if ($("#alTwoWayPush")) {
    $("#alTwoWayPush").checked = Boolean(cfg.two_way_push);
    $("#alTwoWayPush").disabled = !connected;
  }

  const badge = $("#navBadgeAl");
  if (badge) {
    const linked = Number(st.linked_entries || 0);
    badge.textContent = String(linked);
    badge.style.display = linked > 0 ? "inline-flex" : "none";
  }
  if ($("#alStatusBadge")) {
    $("#alStatusBadge").textContent = cfg.last_sync_at
      ? `Son: ${cfg.last_sync_at.slice(0, 16)}`
      : (connected ? "Bağlı" : "Hazır");
  }
  if ($("#alStatsStrip")) {
    const baseText = `${st.total_anime || 0} anime · ${st.total_manga || 0} manga · ${st.linked_entries || 0} AniList bağlı`;
    $("#alStatsStrip").textContent = cfg.last_sync_summary ? `${baseText} — ${cfg.last_sync_summary}` : baseText;
  }
}

async function loadAnilistSyncStatus() {
  try {
    const res = await api("/api/sync/anilist/status");
    renderAnilistSyncStatus(res);
  } catch {
    // non-fatal
  }
}

async function saveAnilistSyncSettings(silent = false) {
  const isSilent = silent === true;
  try {
    const payload = {
      username: ($("#alUsername")?.value || "").trim(),
      conflict_mode: $("#alConflictMode")?.value || "fill_missing",
      include_anime: Boolean($("#alIncAnime")?.checked),
      include_manga: Boolean($("#alIncManga")?.checked),
      include_synopsis: Boolean($("#alIncludeSynopsis")?.checked),
      auto_sync_on_start: Boolean($("#alAutoStart")?.checked),
      two_way_push: Boolean($("#alTwoWayPush")?.checked),
    };
    const cid = ($("#alClientId")?.value || "").trim();
    if (cid) payload.client_id = cid;
    const res = await api("/api/sync/anilist/settings", {
      method: "PUT",
      body: JSON.stringify({ settings: payload }),
    });
    renderAnilistSyncStatus(res);
    if (!isSilent) toast("AniList tercihleri kaydedildi", "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleAnilistConnect() {
  const access_token = ($("#alAccessToken")?.value || "").trim();
  const client_id = ($("#alClientId")?.value || "").trim();
  const client_secret = ($("#alClientSecret")?.value || "").trim();
  const redirect_uri = ($("#alCallbackUrlInput")?.value || "").trim();
  if (!access_token) {
    toast("Bağlanmak için AniList Access Token yapıştır.", "error");
    return;
  }
  const btn = $("#btnAlConnect");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Doğrulanıyor...";
  }
  try {
    const res = await api("/api/sync/anilist/connect", {
      method: "POST",
      body: JSON.stringify({ access_token, client_id, client_secret, redirect_uri }),
    });
    if ($("#alAccessToken")) $("#alAccessToken").value = "";
    if ($("#alClientSecret")) $("#alClientSecret").value = "";
    showAnilistResult(res.message || "AniList hesabı bağlandı", true);
    toast(res.message || "AniList hesabı bağlandı", "success");
    await loadAnilistSyncStatus();
    runAnilistBackgroundPull("connect", { force: true });
  } catch (err) {
    showAnilistResult(err.message, false);
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-ic="key">key</i> Manuel Bağlan`;
    }
  }
}

async function handleAnilistDisconnect() {
  if (!confirm("AniList OAuth2 bağlantısı kesilsin mi? (Kayıtlı token silinir, kütüphanendeki kayıtlar korunur)")) return;
  try {
    await api("/api/sync/anilist/disconnect", {
      method: "POST",
      body: JSON.stringify({ clear_client_id: false }),
    });
    toast("AniList bağlantısı kesildi.", "info");
    await loadAnilistSyncStatus();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleAnilistTest() {
  try {
    const res = await api("/api/sync/anilist/test", { method: "POST", body: JSON.stringify({}) });
    showAnilistResult(res.message || "Bağlantı başarılı", true);
    toast(res.message || "Bağlantı doğrulandı", "success");
  } catch (err) {
    showAnilistResult(err.message, false);
    toast(err.message, "error");
  }
}

async function handleAnilistPull() {
  if (alPullInFlight) return;
  alPullInFlight = true;
  alLastAutoPullTs = Date.now();
  const btns = [$("#btnAlPull"), $("#btnAlPullConnected")].filter(Boolean);
  btns.forEach((b) => {
    b.disabled = true;
    b.textContent = "Çekiliyor...";
  });
  try {
    const res = await api("/api/sync/anilist/pull", {
      method: "POST",
      body: JSON.stringify({
        username: ($("#alUsername")?.value || "").trim(),
        include_anime: Boolean($("#alIncAnime")?.checked),
        include_manga: Boolean($("#alIncManga")?.checked),
        conflict_mode: $("#alConflictMode")?.value || "fill_missing",
        include_synopsis: Boolean($("#alIncludeSynopsis")?.checked),
      }),
    });
    renderAnilistSyncStatus(res);
    showAnilistResult(`AniList çekimi tamamlandı: ${res.summary}`, true);
    toast("AniList senkronizasyonu tamamlandı", "success");
    await actions.loadEntries?.();
  } catch (err) {
    showAnilistResult(err.message, false);
    toast(err.message, "error");
  } finally {
    alPullInFlight = false;
    btns.forEach((b) => {
      b.disabled = false;
      b.innerHTML = `<i data-ic="sync">sync</i> AniList'ten Çek`;
    });
  }
}

async function handleAnilistPushAll() {
  const btn = $("#btnAlPushAll");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Gönderiliyor...";
  }
  try {
    const res = await api("/api/sync/anilist/push-all", { method: "POST", body: JSON.stringify({}) });
    renderAnilistSyncStatus(res);
    showAnilistResult(`AniList gönderimi: ${res.summary}`, true);
    toast("Bağlı kayıtlar AniList'e gönderildi", "success");
  } catch (err) {
    showAnilistResult(err.message, false);
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-ic="upload">upload</i> Tümünü Gönder`;
    }
  }
}

async function handleAnilistFileUpload(ev) {
  const file = ev.target?.files?.[0];
  if (!file) return;
  try {
    const text = await file.text();
    const res = await api("/api/sync/anilist/import-json", {
      method: "POST",
      body: JSON.stringify({
        json_text: text,
        conflict_mode: $("#alConflictMode")?.value || "fill_missing",
      }),
    });
    renderAnilistSyncStatus(res);
    showAnilistResult(`JSON aktarımı: ${res.summary}`, true);
    toast("AniList JSON dosyası aktarıldı", "success");
    await actions.loadEntries?.();
  } catch (err) {
    showAnilistResult(err.message, false);
    toast(err.message, "error");
  } finally {
    ev.target.value = "";
  }
}

async function handleAnilistJsonPaste() {
  const raw = ($("#alJsonPaste")?.value || "").trim();
  if (!raw) {
    toast("Aktarmak için önce JSON metnini yapıştır.", "error");
    return;
  }
  try {
    const res = await api("/api/sync/anilist/import-json", {
      method: "POST",
      body: JSON.stringify({
        json_text: raw,
        conflict_mode: $("#alConflictMode")?.value || "fill_missing",
      }),
    });
    if ($("#alJsonPaste")) $("#alJsonPaste").value = "";
    renderAnilistSyncStatus(res);
    showAnilistResult(`JSON aktarımı: ${res.summary}`, true);
    toast("AniList JSON aktarıldı", "success");
    await actions.loadEntries?.();
  } catch (err) {
    showAnilistResult(err.message, false);
    toast(err.message, "error");
  }
}

async function runAnilistAutoSyncIfEnabled() {
  if (alAutoSyncDone) return;
  alAutoSyncDone = true;
  ensureAnilistLiveSyncListeners();
  await runAnilistBackgroundPull("startup", { force: false });
}

export { loadAppPreferences, loadDeviceSyncStatus, loadHltbSyncStatus, runHltbAutoSyncIfEnabled, loadMangadexSyncStatus, runMangadexAutoSyncIfEnabled, loadAnilistSyncStatus, runAnilistAutoSyncIfEnabled, checkForUpdatesUi, openUpdateModal, closeUpdateModal, loadEpisodeSettings, loadMalSyncStatus, runMalAutoSyncIfEnabled, loadCoverSettingsAndAudit, loadBrowserSettings, loadCloudBackupSettings, runAutoCloudBackupIfEnabled, loadSystemLogs, updateMissingReleaseDatesUi, seedSampleData, launchDesktopWidget };
