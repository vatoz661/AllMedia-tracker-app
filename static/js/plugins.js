/* ============================================================
   2 Katmanlı Eklenti Çalışma Motoru (JSON Kozmetik + Python UI)
   ve Ayarlar Eklenti Yöneticisi + Görsel Tema Oluşturucu
   ============================================================ */

import { CATEGORIES, AWARD_TEMPLATES, state, $, $$, esc, toast, api, actions } from "./core.js";

const BASE_CATEGORIES_SNAPSHOT = {};
for (const [k, v] of Object.entries(CATEGORIES)) {
  BASE_CATEGORIES_SNAPSHOT[k] = { icon: v.icon, color: v.color };
}
const BASE_AWARD_KEYS = new Set(Object.keys(AWARD_TEMPLATES));

let pluginsCache = [];
let pluginsSafeMode = false;
let activeBundleCache = null;
let pluginFilter = "all"; // all | cosmetic | python | enabled
let loadedUiModules = new Map(); // pluginId -> { mod, cleanups: [] }
let previewActive = false;
let pendingTrustCtx = null; // { pluginId, checkboxEl, enableAfter }

function sanitizePluginReportHtml(rawHtml) {
  const tpl = document.createElement("template");
  tpl.innerHTML = String(rawHtml || "");
  tpl.content.querySelectorAll("script, iframe, object, embed, form, meta, base, link, style").forEach((el) => el.remove());
  tpl.content.querySelectorAll("*").forEach((el) => {
    for (const attr of Array.from(el.attributes)) {
      const name = attr.name.toLowerCase();
      const val = String(attr.value || "").trim().toLowerCase();
      if (name.startsWith("on") || ((name === "href" || name === "src" || name === "xlink:href") && (val.startsWith("javascript:") || val.startsWith("data:text/html")))) {
        el.removeAttribute(attr.name);
      }
    }
  });
  return tpl.innerHTML;
}

/* -------------------- Cosmetic Theme & Presets Engine -------------------- */

function buildCosmeticCssText(bundle) {
  if (!bundle) return "";
  const t = bundle.theme || {};
  const vars = t.variables || {};
  const lines = [];

  const varEntries = Object.entries(vars);
  if (varEntries.length) {
    lines.push(":root {");
    for (const [k, v] of varEntries) {
      lines.push(`  ${k}: ${v};`);
    }
    lines.push("}");
  }

  const bodyRules = [];
  if (t.font_family) {
    bodyRules.push(`font-family: ${t.font_family} !important;`);
  }
  if (t.background_gradient) {
    bodyRules.push(`background-image: ${t.background_gradient} !important;`);
  }
  if (bodyRules.length) {
    lines.push(`html, body {\n  ${bodyRules.join("\n  ")}\n}`);
  }

  if (t.wallpaper_url) {
    const safeUrl = String(t.wallpaper_url).replace(/["'()\\]/g, "");
    const op = Math.max(0, Math.min(1, Number(t.wallpaper_opacity ?? 0.22)));
    lines.push(
      `body::before {\n` +
      `  content: "";\n` +
      `  position: fixed;\n` +
      `  inset: 0;\n` +
      `  background: url("${safeUrl}") center / cover no-repeat fixed;\n` +
      `  opacity: ${op};\n` +
      `  pointer-events: none;\n` +
      `  z-index: 0;\n` +
      `}\n` +
      `.app-shell { position: relative; z-index: 1; }`
    );
  }

  if (bundle.custom_css) {
    lines.push(bundle.custom_css);
  }
  return lines.join("\n\n");
}

function applyCategoryOverrides(catOverrides) {
  // Restore defaults first
  for (const [k, base] of Object.entries(BASE_CATEGORIES_SNAPSHOT)) {
    if (CATEGORIES[k]) {
      CATEGORIES[k].icon = base.icon;
      CATEGORIES[k].color = base.color;
    }
  }
  if (catOverrides && typeof catOverrides === "object") {
    for (const [k, ov] of Object.entries(catOverrides)) {
      if (!CATEGORIES[k] || !ov) continue;
      if (ov.icon) CATEGORIES[k].icon = ov.icon;
      if (ov.color) CATEGORIES[k].color = ov.color;
    }
  }
}

function applyPresetOverrides(presets) {
  // Clean previous plugin award templates
  for (const k of Object.keys(AWARD_TEMPLATES)) {
    if (!BASE_AWARD_KEYS.has(k)) {
      delete AWARD_TEMPLATES[k];
    }
  }
  const sel = $("#awardsTemplateSelect");
  if (sel) {
    sel.querySelectorAll("option[data-plugin-opt='1']").forEach((o) => o.remove());
  }

  const awardTpls = presets?.award_templates || {};
  for (const [k, tpl] of Object.entries(awardTpls)) {
    if (!tpl || !Array.isArray(tpl.items)) continue;
    AWARD_TEMPLATES[k] = tpl.items;
    if (sel) {
      const opt = document.createElement("option");
      opt.value = k;
      opt.dataset.pluginOpt = "1";
      opt.textContent = `🧩 ${tpl.label} (${tpl.items.length} Başlık)`;
      sel.appendChild(opt);
    }
  }
}

/* -------------------- Python Frontend UI Runtime -------------------- */

function showPluginReportModal(title, contentHtml) {
  const modal = $("#pluginReportModal");
  if (!modal) {
    toast(title, "info");
    return;
  }
  $("#pluginReportTitle").textContent = title || "Eklenti Çıktısı";
  $("#pluginReportBody").innerHTML = sanitizePluginReportHtml(contentHtml || "");
  modal.classList.add("open");
  modal.setAttribute("aria-hidden", "false");
}

function closePluginReportModal() {
  const modal = $("#pluginReportModal");
  if (!modal) return;
  modal.classList.remove("open");
  modal.setAttribute("aria-hidden", "true");
}

function buildPluginSdk(pluginId, cleanups) {
  return {
    pluginId,
    toast,
    api,
    esc,
    getEntries: () => [...state.entries],
    refreshEntries: () => actions.loadEntries?.(),
    callRoute: async (method, subpath, body = null) => {
      const cleanSub = String(subpath || "").replace(/^\/+/, "");
      const opts = { method: String(method || "GET").toUpperCase() };
      if (body !== null && opts.method !== "GET") {
        opts.body = JSON.stringify(body);
      }
      return api(`/api/plugins/${encodeURIComponent(pluginId)}/custom/${cleanSub}`, opts);
    },
    showReportModal: (title, html) => showPluginReportModal(title, html),
    registerTopbarButton: ({ id = "btn", label = "Eklenti", icon = "🧩", title = "", onClick }) => {
      const wrap = document.querySelector(".topbar-actions");
      if (!wrap) return;
      const domId = `plbtn_${pluginId}_${id}`;
      document.getElementById(domId)?.remove();
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = domId;
      btn.className = "btn-secondary btn-sm";
      btn.dataset.pluginUi = pluginId;
      btn.title = title || label;
      btn.textContent = `${icon} ${label}`.trim();
      if (typeof onClick === "function") {
        btn.addEventListener("click", () => {
          Promise.resolve(onClick()).catch((err) => toast(err?.message || String(err), "error"));
        });
      }
      wrap.prepend(btn);
      cleanups.push(() => btn.remove());
    },
  };
}

function unloadPluginUiModule(pluginId) {
  const rec = loadedUiModules.get(pluginId);
  if (rec) {
    try {
      if (typeof rec.mod?.onUnload === "function") {
        rec.mod.onUnload();
      }
    } catch {
      // isolate plugin unload errors
    }
    for (const fn of rec.cleanups) {
      try { fn(); } catch { /* ignore */ }
    }
    loadedUiModules.delete(pluginId);
  }
  document.querySelectorAll(`[data-plugin-ui="${pluginId}"]`).forEach((el) => el.remove());
}

async function syncPluginUiModules(bundle) {
  const wantedStyles = bundle?.ui_styles || [];
  const wantedStyleKeys = new Set(wantedStyles.map((s) => `${s.plugin_id}:${s.file || s.url}`));
  document.querySelectorAll("link[data-plugin-style]").forEach((el) => {
    if (!wantedStyleKeys.has(el.dataset.pluginStyleKey || el.dataset.pluginStyle)) el.remove();
  });
  for (const s of wantedStyles) {
    const skey = `${s.plugin_id}:${s.file || s.url}`;
    if (!document.querySelector(`link[data-plugin-style-key="${CSS.escape(skey)}"]`)) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.dataset.pluginStyle = s.plugin_id;
      link.dataset.pluginStyleKey = skey;
      link.href = `${s.url}?t=${Date.now()}`;
      document.head.appendChild(link);
    }
  }

  const wantedScripts = bundle?.ui_scripts || [];
  const wantedIds = new Set(wantedScripts.map((s) => s.plugin_id));
  for (const existingId of Array.from(loadedUiModules.keys())) {
    if (!wantedIds.has(existingId)) {
      unloadPluginUiModule(existingId);
    }
  }
  for (const sc of wantedScripts) {
    if (loadedUiModules.has(sc.plugin_id)) continue;
    const cleanups = [];
    try {
      const mod = await import(`${sc.url}?t=${Date.now()}`);
      const sdk = buildPluginSdk(sc.plugin_id, cleanups);
      if (typeof mod?.onLoad === "function") {
        await mod.onLoad(sdk);
      } else if (typeof mod?.default === "function") {
        await mod.default(sdk);
      }
      loadedUiModules.set(sc.plugin_id, { mod, cleanups });
    } catch (err) {
      for (const fn of cleanups) {
        try { fn(); } catch { /* ignore */ }
      }
      console.warn(`[Plugin UI:${sc.plugin_id}] yüklenemedi:`, err);
    }
  }
}

function syncPluginThemeClasses(bundle) {
  const ids = Array.isArray(bundle?.active_theme_ids) ? bundle.active_theme_ids : [];
  for (const cls of Array.from(document.body.classList)) {
    if (cls.startsWith("pl-theme-")) {
      document.body.classList.remove(cls);
    }
  }
  for (const id of ids) {
    const safe = String(id || "").replace(/[^a-z0-9_-]/gi, "");
    if (safe) document.body.classList.add(`pl-theme-${safe}`);
  }
  if (ids.length) {
    document.documentElement.dataset.pluginThemes = ids.join(" ");
  } else {
    delete document.documentElement.dataset.pluginThemes;
  }
}

async function applyPluginBundle(bundle, { skipUiModules = false } = {}) {
  let styleEl = document.getElementById("medyaPluginThemeStyle");
  if (!styleEl) {
    styleEl = document.createElement("style");
    styleEl.id = "medyaPluginThemeStyle";
    document.head.appendChild(styleEl);
  }
  styleEl.textContent = buildCosmeticCssText(bundle);
  syncPluginThemeClasses(bundle);
  applyCategoryOverrides(bundle?.categories);
  applyPresetOverrides(bundle?.presets);
  if (!skipUiModules) {
    await syncPluginUiModules(bundle);
  }
}

async function initPluginsRuntime() {
  try {
    const bundle = await api("/api/plugins/bundle");
    activeBundleCache = bundle;
    await applyPluginBundle(bundle);
  } catch {
    // non-fatal
  }
}

/* -------------------- Settings Plugin Manager UI -------------------- */

function updatePluginsNavBadge() {
  const badge = $("#navBadgePlugins");
  if (!badge) return;
  const activeCount = pluginsCache.filter((p) => p.enabled).length;
  if (activeCount > 0) {
    badge.textContent = String(activeCount);
    badge.style.display = "inline-flex";
  } else {
    badge.style.display = "none";
  }
}

function renderPluginsList() {
  const wrap = $("#pluginsList");
  if (!wrap) return;

  const filtered = pluginsCache.filter((p) => {
    if (pluginFilter === "cosmetic") return p.type === "cosmetic";
    if (pluginFilter === "python") return p.type === "python";
    if (pluginFilter === "enabled") return p.enabled;
    return true;
  });

  if (!filtered.length) {
    wrap.innerHTML = `<div class="panel settings-card" style="text-align:center;color:var(--text-muted);padding:28px">
      Bu filtrede eklenti bulunamadı. Yukarıdan yeni bir tema oluşturabilir veya <code>.json</code> / <code>.zip</code> eklenti yükleyebilirsin.
    </div>`;
    return;
  }

  wrap.innerHTML = filtered.map((p) => {
    const isPy = p.type === "python";
    const riskLvl = p.security?.risk_level || (isPy ? "low" : "safe");
    const riskMeta = {
      high:   { cls: "pl-risk-high",   text: "🔴 Yüksek Risk" },
      medium: { cls: "pl-risk-medium", text: "🟠 Orta Risk" },
      low:    { cls: "pl-risk-low",    text: "🟢 Düşük Risk" },
      safe:   { cls: "pl-risk-safe",   text: "🛡️ Salt Görsel" },
    }[riskLvl] || { cls: "pl-risk-low", text: "🟢 Düşük Risk" };
    const typePill = isPy
      ? `<span class="pl-pill pl-pill-py">🐍 Python Özellik</span>`
      : `<span class="pl-pill pl-pill-json">🎨 JSON Kozmetik</span>`;
    const riskPill = isPy
      ? `<span class="pl-pill pl-risk-pill ${riskMeta.cls}" title="${esc(p.security?.summary || "")}">${riskMeta.text}</span>`
      : "";
    const tamperPill = p.tampered
      ? `<span class="pl-pill pl-risk-high">🚨 Kod Değişti!</span>`
      : "";
    const srcPill = p.source === "builtin"
      ? `<span class="pl-pill pl-pill-src">Dahili Örnek</span>`
      : `<span class="pl-pill pl-pill-user">Kullanıcı</span>`;
    const showcasePill = p.showcase
      ? `<span class="pl-pill pl-pill-showcase">✨ Vitrin Teması</span>`
      : "";
    const swatches = (p.cosmetic?.preview_colors || []).length
      ? `<div class="pl-swatches">${p.cosmetic.preview_colors.map((c) => `<span class="pl-swatch" style="background:${esc(c)}" title="${esc(c)}"></span>`).join("")}</div>`
      : "";
    const errHtml = p.error
      ? `<div class="pl-error-box">⚠️ ${esc(p.error)}</div>`
      : "";
    const actionsHtml = (p.enabled && Array.isArray(p.actions) && p.actions.length)
      ? `<div class="pl-quick-actions">${p.actions.map((a) => `
          <button type="button" class="btn-secondary btn-xs" data-pl-action="${esc(p.id)}" data-pl-ep="${esc(a.endpoint)}" data-pl-method="${esc(a.method)}" title="${esc(a.description || a.label)}">
            ${esc(a.icon || "⚡")} ${esc(a.label)}
          </button>`).join("")}</div>`
      : "";
    const logsHtml = (p.logs && p.logs.length)
      ? `<details class="pl-logs-details"><summary>📋 Günlük (${p.logs.length})</summary><pre class="pl-logs-pre">${esc(p.logs.join("\n"))}</pre></details>`
      : "";
    const inspectBtn = isPy
      ? `<button type="button" class="btn-ghost btn-xs" data-pl-inspect="${esc(p.id)}" title="AST risk raporu ve kaynak kodunu incele">🛡️ İncele</button>`
      : "";
    const cfgBtn = (p.config_schema && p.config_schema.length)
      ? `<button type="button" class="btn-ghost btn-xs" data-pl-cfg="${esc(p.id)}">⚙️ Ayarlar</button>`
      : "";
    const exportBtn = !isPy
      ? `<button type="button" class="btn-ghost btn-xs" data-pl-export="${esc(p.id)}" title="JSON eklenti dosyasını indir">⬇️ JSON</button>`
      : "";
    const delBtn = p.source === "user"
      ? `<button type="button" class="btn-danger-outline btn-xs" data-pl-del="${esc(p.id)}" title="Kullanıcı eklentisini kaldır">🗑️</button>`
      : "";

    return `
      <article class="panel pl-card ${p.enabled ? "is-enabled" : ""} ${p.error || p.tampered ? "has-error" : ""}">
        <div class="pl-card-top">
          <div class="pl-card-title-row">
            <span class="pl-card-icon">${esc(p.icon || (isPy ? "🐍" : "🎨"))}</span>
            <div>
              <div class="pl-card-name">${esc(p.name)} <small style="color:var(--text-dim);font-weight:500">v${esc(p.version)}</small></div>
              <div class="pl-card-meta">${showcasePill}${typePill}${riskPill}${tamperPill}${srcPill}<span class="pl-author">by ${esc(p.author)}</span></div>
            </div>
          </div>
          <label class="pl-switch" title="${p.enabled ? "Devre dışı bırak" : "Etkinleştir"}">
            <input type="checkbox" data-pl-toggle="${esc(p.id)}" ${p.enabled ? "checked" : ""} ${isPy && pluginsSafeMode && !p.enabled ? "disabled" : ""} />
            <span class="pl-slider"></span>
          </label>
        </div>
        <p class="pl-card-desc">${esc(p.description || "Açıklama eklenmemiş.")}</p>
        ${swatches}
        ${actionsHtml}
        ${errHtml}
        ${logsHtml}
        <div class="pl-card-foot">
          <code class="pl-id-tag">${esc(p.id)}</code>
          <div class="pl-card-btns">
            ${inspectBtn}${cfgBtn}${exportBtn}${delBtn}
          </div>
        </div>
      </article>
    `;
  }).join("");

  wrap.querySelectorAll("[data-pl-toggle]").forEach((cb) => {
    cb.addEventListener("change", () => handleTogglePlugin(cb.dataset.plToggle, cb.checked, cb));
  });
  wrap.querySelectorAll("[data-pl-inspect]").forEach((btn) => {
    btn.addEventListener("click", () => openPluginTrustModal(btn.dataset.plInspect, null, false));
  });
  wrap.querySelectorAll("[data-pl-action]").forEach((btn) => {
    btn.addEventListener("click", () => handleRunPluginAction(btn.dataset.plAction, btn.dataset.plMethod, btn.dataset.plEp, btn));
  });
  wrap.querySelectorAll("[data-pl-cfg]").forEach((btn) => {
    btn.addEventListener("click", () => openPluginConfigModal(btn.dataset.plCfg));
  });
  wrap.querySelectorAll("[data-pl-export]").forEach((btn) => {
    btn.addEventListener("click", () => {
      window.location.href = `/api/plugins/${encodeURIComponent(btn.dataset.plExport)}/export`;
    });
  });
  wrap.querySelectorAll("[data-pl-del]").forEach((btn) => {
    btn.addEventListener("click", () => handleDeletePlugin(btn.dataset.plDel));
  });
}

function renderSafeModeUi() {
  const chk = $("#chkPluginsSafeMode");
  const lbl = $("#plSafeModeStatus");
  const banner = $("#plSecurityBanner");
  if (chk) chk.checked = pluginsSafeMode;
  if (lbl) lbl.textContent = pluginsSafeMode ? "(AÇIK — Python Kilitli)" : "(Kapalı)";
  if (banner) banner.classList.toggle("is-safe-mode", pluginsSafeMode);
}

async function handleToggleSafeMode(enabled) {
  try {
    const res = await api("/api/plugins/security", {
      method: "PUT",
      body: JSON.stringify({ safe_mode: Boolean(enabled) }),
    });
    pluginsSafeMode = Boolean(res.safe_mode);
    renderSafeModeUi();
    if (res.bundle) {
      activeBundleCache = res.bundle;
      await applyPluginBundle(res.bundle);
    }
    await loadPluginsManager();
    toast(
      pluginsSafeMode
        ? "🔒 Güvenli Mod açıldı — tüm Python eklentileri durduruldu."
        : "🔓 Güvenli Mod kapatıldı.",
      "info"
    );
  } catch (err) {
    renderSafeModeUi();
    toast(err.message, "error");
  }
}

async function openPluginTrustModal(pluginId, checkboxEl = null, enableAfter = true) {
  const modal = $("#pluginTrustModal");
  if (!modal) return;
  pendingTrustCtx = { pluginId, checkboxEl, enableAfter };

  if ($("#chkPlTrustAck")) $("#chkPlTrustAck").checked = false;
  if ($("#btnConfirmPlTrust")) {
    $("#btnConfirmPlTrust").disabled = true;
    $("#btnConfirmPlTrust").style.display = enableAfter ? "inline-flex" : "none";
  }
  if ($("#plTrustAckWrap")) $("#plTrustAckWrap").style.display = enableAfter ? "flex" : "none";
  if ($("#plTrustCodeDetails")) $("#plTrustCodeDetails").open = false;

  try {
    const res = await api(`/api/plugins/${encodeURIComponent(pluginId)}/inspect`);
    const pl = res.plugin || {};
    const sec = res.security || {};
    const riskLvl = sec.risk_level || "low";
    const riskBadge = $("#plTrustRiskBadge");
    if (riskBadge) {
      const map = {
        high:   ["pl-risk-high",   "🔴 Yüksek Risk"],
        medium: ["pl-risk-medium", "🟠 Orta Risk"],
        low:    ["pl-risk-low",    "🟢 Düşük Risk"],
        safe:   ["pl-risk-safe",   "🛡️ Salt Görsel"],
      };
      const [cls, txt] = map[riskLvl] || map.low;
      riskBadge.className = `pl-pill pl-risk-pill ${cls}`;
      riskBadge.textContent = txt;
    }
    if ($("#plTrustTitle")) $("#plTrustTitle").textContent = `🛡️ Güvenlik İncelemesi — ${pl.name || pluginId}`;
    if ($("#plTrustPluginMeta")) {
      $("#plTrustPluginMeta").innerHTML = `<strong>${esc(pl.name || pluginId)}</strong> <small style="color:var(--text-dim)">v${esc(pl.version || "1.0.0")} · by ${esc(pl.author || "Topluluk")}</small>`;
    }
    if ($("#plTrustSummary")) $("#plTrustSummary").textContent = sec.summary || "";
    if ($("#plTrustHashBox")) $("#plTrustHashBox").textContent = `SHA-256: ${sec.code_hash || "—"}`;
    if ($("#plTrustTamperBox")) $("#plTrustTamperBox").style.display = pl.tampered ? "block" : "none";

    const findingsEl = $("#plTrustFindings");
    if (findingsEl) {
      const list = Array.isArray(sec.findings) ? sec.findings : [];
      if (!list.length) {
        findingsEl.innerHTML = `<div class="pl-finding-ok">✅ Statik AST taramasında riskli sistem, dosya veya ağ çağrısı bulunmadı.</div>`;
      } else {
        findingsEl.innerHTML = list.map((f) => `
          <div class="pl-finding-row pl-finding-${esc(f.level || "medium")}">
            <span class="pl-finding-badge">${f.level === "high" ? "🔴" : "🟠"} <code>${esc(f.symbol)}</code></span>
            <span class="pl-finding-desc">${esc(f.reason)}</span>
            <small class="pl-finding-loc">${esc(f.file)}${f.line ? `:${f.line}` : ""}</small>
          </div>
        `).join("");
      }
    }

    const codeBox = $("#plTrustCodeBox");
    if (codeBox) {
      const previews = sec.code_previews || {};
      const entries = Object.entries(previews);
      if (!entries.length) {
        codeBox.innerHTML = `<div style="color:var(--text-dim);font-size:12px">Önizlenecek kod dosyası yok.</div>`;
      } else {
        codeBox.innerHTML = entries.map(([fname, content]) => `
          <div class="pl-code-file-head">📄 ${esc(fname)}</div>
          <pre class="pl-code-pre">${esc(content)}</pre>
        `).join("");
      }
    }

    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
  } catch (err) {
    if (checkboxEl) checkboxEl.checked = false;
    pendingTrustCtx = null;
    toast(err.message, "error");
  }
}

function closePluginTrustModal(revertCheckbox = true) {
  const modal = $("#pluginTrustModal");
  if (modal) {
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
  }
  if (revertCheckbox && pendingTrustCtx?.checkboxEl) {
    pendingTrustCtx.checkboxEl.checked = false;
  }
  pendingTrustCtx = null;
}

async function confirmPluginTrustFromModal() {
  const ctx = pendingTrustCtx;
  if (!ctx || !$("#chkPlTrustAck")?.checked) return;
  const { pluginId, checkboxEl } = ctx;
  closePluginTrustModal(false);
  await executePluginToggle(pluginId, true, true, checkboxEl);
}

async function loadPluginsManager() {
  try {
    const res = await api("/api/plugins");
    pluginsCache = Array.isArray(res.plugins) ? res.plugins : [];
    pluginsSafeMode = Boolean(res.safe_mode);
    activeBundleCache = res.bundle || activeBundleCache;
    if ($("#pluginsFolderHint") && res.user_dir) {
      $("#pluginsFolderHint").textContent = `📁 Kullanıcı eklentileri: ${res.user_dir}`;
    }
    renderSafeModeUi();
    updatePluginsNavBadge();
    renderPluginsList();
    return res;
  } catch (err) {
    toast("Eklentiler yüklenemedi: " + err.message, "error");
    return null;
  }
}

async function executePluginToggle(pluginId, enabled, trust, checkboxEl) {
  const pl = pluginsCache.find((x) => x.id === pluginId);
  try {
    const res = await api(`/api/plugins/${encodeURIComponent(pluginId)}/toggle`, {
      method: "POST",
      body: JSON.stringify({ enabled, trust }),
    });
    if (res.bundle) {
      activeBundleCache = res.bundle;
      await applyPluginBundle(res.bundle);
    }
    await loadPluginsManager();
    if (res.ok === false && res.error) {
      toast(`Eklenti hatası: ${res.error}`, "error");
    } else {
      toast(`${pl?.name || pluginId} ${enabled ? "etkinleştirildi ✓" : "devre dışı bırakıldı"}`, enabled ? "success" : "info");
    }
  } catch (err) {
    if (checkboxEl) checkboxEl.checked = !enabled;
    toast(err.message, "error");
  }
}

async function handleTogglePlugin(pluginId, enabled, checkboxEl) {
  const pl = pluginsCache.find((x) => x.id === pluginId);
  if (enabled && pl && pl.type === "python") {
    if (pluginsSafeMode) {
      checkboxEl.checked = false;
      toast("🔒 Güvenli Mod açıkken Python eklentileri etkinleştirilemez.", "error");
      return;
    }
    if (!pl.trusted || pl.tampered) {
      await openPluginTrustModal(pluginId, checkboxEl, true);
      return;
    }
  }
  await executePluginToggle(pluginId, enabled, false, checkboxEl);
}

async function handleRunPluginAction(pluginId, method, endpoint, btn) {
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = "⏳...";
  try {
    const cleanSub = String(endpoint || "").replace(/^\/+/, "");
    const res = await api(`/api/plugins/${encodeURIComponent(pluginId)}/custom/${cleanSub}`, {
      method: method || "POST",
      body: (method || "POST").toUpperCase() === "GET" ? undefined : JSON.stringify({}),
    });
    if (res.report_html) {
      showPluginReportModal(res.title || pluginId, res.report_html);
    } else if (res.message) {
      toast(res.message, "success");
    } else {
      showPluginReportModal(
        `${pluginId} — Sonuç`,
        `<pre class="pl-logs-pre" style="max-height:380px">${esc(JSON.stringify(res, null, 2))}</pre>`
      );
    }
    await loadPluginsManager();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

async function handleInstallPluginFile(file) {
  if (!file) return;
  try {
    const b64 = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Dosya okunamadı."));
      reader.readAsDataURL(file);
    });
    const res = await api("/api/plugins/install", {
      method: "POST",
      body: JSON.stringify({ filename: file.name, content_base64: b64 }),
    });
    toast(res.message || "Eklenti kuruldu ✓", "success");
    await loadPluginsManager();
  } catch (err) {
    toast("Kurulum hatası: " + err.message, "error");
  }
}

async function handleDeletePlugin(pluginId) {
  const pl = pluginsCache.find((x) => x.id === pluginId);
  if (!confirm(`"${pl?.name || pluginId}" kullanıcı eklentisi kalıcı olarak silinsin mi?`)) return;
  try {
    const res = await api(`/api/plugins/${encodeURIComponent(pluginId)}`, { method: "DELETE" });
    if (res.bundle) {
      activeBundleCache = res.bundle;
      await applyPluginBundle(res.bundle);
    }
    await loadPluginsManager();
    toast("Eklenti kaldırıldı.", "info");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleReloadPlugins() {
  const btn = $("#btnReloadPlugins");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Yenileniyor...";
  }
  try {
    const res = await api("/api/plugins/reload", { method: "POST" });
    pluginsCache = res.plugins || [];
    activeBundleCache = res.bundle || activeBundleCache;
    // Unload & re-import UI modules fresh
    for (const id of Array.from(loadedUiModules.keys())) {
      unloadPluginUiModule(id);
    }
    await applyPluginBundle(activeBundleCache);
    updatePluginsNavBadge();
    renderPluginsList();
    toast(`${res.discovered || pluginsCache.length} eklenti tarandı ✓`, "success");
  } catch (err) {
    toast(err.message, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "🔄 Yenile";
    }
  }
}

/* -------------------- Plugin Config Modal -------------------- */

let editingConfigPluginId = null;

function openPluginConfigModal(pluginId) {
  const pl = pluginsCache.find((x) => x.id === pluginId);
  if (!pl || !pl.config_schema?.length) return;
  editingConfigPluginId = pluginId;
  $("#pluginConfigTitle").textContent = `⚙️ ${pl.name} — Ayarlar`;
  const cfg = pl.config || {};
  $("#pluginConfigFields").innerHTML = pl.config_schema.map((f) => {
    const val = cfg[f.key] !== undefined ? cfg[f.key] : f.default;
    const desc = f.description ? `<small style="color:var(--text-dim)">${esc(f.description)}</small>` : "";
    if (f.type === "boolean") {
      return `<label class="w-inline-check" style="padding:6px 0">
        <input type="checkbox" data-pcfg-key="${esc(f.key)}" data-pcfg-type="boolean" ${val ? "checked" : ""} />
        <span><strong>${esc(f.label)}</strong> ${desc}</span>
      </label>`;
    }
    if (f.type === "select" && Array.isArray(f.options)) {
      return `<label class="settings-field">
        <span>${esc(f.label)}</span>
        <select class="select-input text-sm" data-pcfg-key="${esc(f.key)}" data-pcfg-type="text">
          ${f.options.map((o) => `<option value="${esc(o)}" ${String(val) === String(o) ? "selected" : ""}>${esc(o)}</option>`).join("")}
        </select>
        ${desc}
      </label>`;
    }
    const inputType = f.type === "number" ? "number" : (f.type === "password" ? "password" : "text");
    return `<label class="settings-field">
      <span>${esc(f.label)}</span>
      <input type="${inputType}" class="text-input text-sm" data-pcfg-key="${esc(f.key)}" data-pcfg-type="${esc(f.type)}" value="${esc(val ?? "")}" />
      ${desc}
    </label>`;
  }).join("");
  $("#pluginConfigModal").classList.add("open");
  $("#pluginConfigModal").setAttribute("aria-hidden", "false");
}

function closePluginConfigModal() {
  editingConfigPluginId = null;
  $("#pluginConfigModal")?.classList.remove("open");
  $("#pluginConfigModal")?.setAttribute("aria-hidden", "true");
}

async function savePluginConfigFromModal(ev) {
  ev.preventDefault();
  if (!editingConfigPluginId) return;
  const out = {};
  $("#pluginConfigFields").querySelectorAll("[data-pcfg-key]").forEach((el) => {
    const k = el.dataset.pcfgKey;
    const t = el.dataset.pcfgType;
    if (t === "boolean") out[k] = el.checked;
    else if (t === "number") out[k] = Number(el.value) || 0;
    else out[k] = el.value;
  });
  try {
    await api(`/api/plugins/${encodeURIComponent(editingConfigPluginId)}/config`, {
      method: "PUT",
      body: JSON.stringify({ config: out }),
    });
    toast("Eklenti ayarları kaydedildi ✓", "success");
    closePluginConfigModal();
    await loadPluginsManager();
  } catch (err) {
    toast(err.message, "error");
  }
}

/* -------------------- Visual Cosmetic / Theme Builder -------------------- */

function collectThemeBuilderManifest() {
  const name = ($("#tbName")?.value || "").trim() || "Özel Temam";
  const id = ($("#tbId")?.value || "").trim().toLowerCase();
  const author = ($("#tbAuthor")?.value || "").trim() || "Ben";
  const desc = ($("#tbDesc")?.value || "").trim() || "Görsel Tema Oluşturucu ile oluşturuldu.";
  const bgBase = $("#tbBgBase")?.value || "#090d16";
  const bgElevated = $("#tbBgElevated")?.value || "#0f1624";
  const bgCard = $("#tbBgCard")?.value || "#141d2f";
  const accent = $("#tbAccent")?.value || "#38bdf8";
  const accent2 = $("#tbAccent2")?.value || "#a855f7";
  const textMain = $("#tbTextMain")?.value || "#f1f5f9";
  const radius = Number($("#tbRadius")?.value || 12);
  const fontFamily = ($("#tbFont")?.value || "").trim();
  const wallpaperUrl = ($("#tbWallpaperUrl")?.value || "").trim();
  const wallpaperOpacity = Number($("#tbWallpaperOpacity")?.value || 0.22);
  const customCss = ($("#tbCustomCss")?.value || "").trim();

  return {
    id,
    name,
    version: "1.0.0",
    author,
    description: desc,
    icon: "🎨",
    type: "cosmetic",
    exclusive_theme: true,
    preview_colors: [bgBase, bgCard, accent, accent2],
    theme: {
      variables: {
        "--bg-base": bgBase,
        "--bg-elevated": bgElevated,
        "--bg-card": bgCard,
        "--bg-card-hover": bgElevated,
        "--bg-input": bgBase,
        "--accent": accent,
        "--accent-2": accent2,
        "--text-main": textMain,
        "--radius-md": `${radius}px`,
        "--radius-lg": `${radius + 4}px`,
      },
      font_family: fontFamily,
      background_gradient: `radial-gradient(ellipse 65% 45% at 15% 0%, ${accent}24, transparent 60%), radial-gradient(ellipse 55% 45% at 88% 10%, ${accent2}24, transparent 60%)`,
      wallpaper_url: wallpaperUrl,
      wallpaper_opacity: wallpaperOpacity,
    },
    custom_css: customCss,
  };
}

function openThemeBuilderModal() {
  previewActive = false;
  $("#themeBuilderForm")?.reset();
  $("#tbRadiusVal").textContent = "12px";
  $("#tbWpOpVal").textContent = "%22";
  $("#pluginThemeBuilderModal").classList.add("open");
  $("#pluginThemeBuilderModal").setAttribute("aria-hidden", "false");
}

function closeThemeBuilderModal() {
  $("#pluginThemeBuilderModal")?.classList.remove("open");
  $("#pluginThemeBuilderModal")?.setAttribute("aria-hidden", "true");
  if (previewActive && activeBundleCache) {
    previewActive = false;
    applyPluginBundle(activeBundleCache, { skipUiModules: true });
  }
}

function previewThemeFromBuilder() {
  const m = collectThemeBuilderManifest();
  previewActive = true;
  applyPluginBundle({
    theme: m.theme,
    categories: {},
    presets: {},
    custom_css: m.custom_css,
  }, { skipUiModules: true });
  toast("Canlı tema önizlemesi uygulandı 👁️ (Kaydetmezsen kapatınca eski haline döner)", "info");
}

function downloadThemeJsonFromBuilder() {
  const m = collectThemeBuilderManifest();
  const slug = m.id || "ozel-tema";
  m.id = slug;
  const blob = new Blob([JSON.stringify(m, null, 2)], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${slug}.json`;
  a.click();
  URL.revokeObjectURL(url);
  toast(`"${slug}.json" indirildi ⬇️`, "success");
}

async function saveThemeFromBuilder(ev) {
  ev.preventDefault();
  const manifest = collectThemeBuilderManifest();
  try {
    const res = await api("/api/plugins/create-cosmetic", {
      method: "POST",
      body: JSON.stringify({ manifest, enable_after: true }),
    });
    previewActive = false;
    activeBundleCache = res.bundle || activeBundleCache;
    await applyPluginBundle(activeBundleCache);
    closeThemeBuilderModal();
    await loadPluginsManager();
    toast(`"${manifest.name}" teması oluşturuldu ve etkinleştirildi 🎨`, "success");
  } catch (err) {
    toast(err.message, "error");
  }
}

/* -------------------- Event Binding -------------------- */

export function bindPluginEvents() {
  $$("#pluginFilterPills .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      pluginFilter = pill.dataset.plFilter || "all";
      $$("#pluginFilterPills .pill").forEach((p) => p.classList.toggle("active", p === pill));
      renderPluginsList();
    });
  });

  $("#btnReloadPlugins")?.addEventListener("click", handleReloadPlugins);
  $("#btnOpenThemeBuilder")?.addEventListener("click", openThemeBuilderModal);
  $("#inputPluginInstall")?.addEventListener("change", (ev) => {
    handleInstallPluginFile(ev.target.files?.[0]);
    ev.target.value = "";
  });

  // Theme Builder modal events
  $("#btnCloseThemeBuilder")?.addEventListener("click", closeThemeBuilderModal);
  $("#btnCancelThemeBuilder")?.addEventListener("click", closeThemeBuilderModal);
  $("#btnPreviewThemeBuilder")?.addEventListener("click", previewThemeFromBuilder);
  $("#btnDownloadThemeJson")?.addEventListener("click", downloadThemeJsonFromBuilder);
  $("#themeBuilderForm")?.addEventListener("submit", saveThemeFromBuilder);
  $("#tbRadius")?.addEventListener("input", (ev) => {
    $("#tbRadiusVal").textContent = `${ev.target.value}px`;
  });
  $("#tbWallpaperOpacity")?.addEventListener("input", (ev) => {
    $("#tbWpOpVal").textContent = `%${Math.round(Number(ev.target.value) * 100)}`;
  });

  // Plugin Config, Report & Security Trust modal events
  $("#chkPluginsSafeMode")?.addEventListener("change", (ev) => handleToggleSafeMode(ev.target.checked));
  $("#btnClosePlTrust")?.addEventListener("click", () => closePluginTrustModal(true));
  $("#btnCancelPlTrust")?.addEventListener("click", () => closePluginTrustModal(true));
  $("#chkPlTrustAck")?.addEventListener("change", (ev) => {
    if ($("#btnConfirmPlTrust")) $("#btnConfirmPlTrust").disabled = !ev.target.checked;
  });
  $("#btnConfirmPlTrust")?.addEventListener("click", confirmPluginTrustFromModal);
  $("#btnClosePluginConfig")?.addEventListener("click", closePluginConfigModal);
  $("#btnCancelPluginConfig")?.addEventListener("click", closePluginConfigModal);
  $("#pluginConfigForm")?.addEventListener("submit", savePluginConfigFromModal);
  $("#btnClosePluginReport")?.addEventListener("click", closePluginReportModal);
}

export { initPluginsRuntime, loadPluginsManager, closeThemeBuilderModal, closePluginConfigModal, closePluginReportModal, closePluginTrustModal };
