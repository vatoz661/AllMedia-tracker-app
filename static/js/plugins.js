/* ============================================================
   2 Katmanlı Eklenti Çalışma Motoru (JSON Kozmetik + Python UI)
   ve Ayarlar Eklenti Yöneticisi + Görsel Tema Oluşturucu
   ============================================================ */

import { CATEGORIES, AWARD_TEMPLATES, state, $, $$, esc, toast, api, actions } from "./core.js";
import { iconHtml } from "./ui.js";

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
let pluginNavPages = new Map(); // viewId -> { pluginId, viewId, title, subtitle, icon, render, containerEl }
let pluginEntryActions = []; // [{ pluginId, id, label, icon, categories, onClick }]
let previewActive = false;
let pendingTrustCtx = null; // { pluginId, checkboxEl, enableAfter }
let editingThemePluginId = null;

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
  const colorScheme = (t.color_scheme === "light" || t.color_scheme === "dark") ? t.color_scheme : "";
  if (varEntries.length || colorScheme) {
    lines.push(":root {");
    if (colorScheme) {
      lines.push(`  color-scheme: ${colorScheme};`);
    }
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
      if (ov.icon) CATEGORIES[k].icon = iconHtml(ov.icon, CATEGORIES[k].iconName || "star");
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
      opt.textContent = ` ${tpl.label} (${tpl.items.length} Başlık)`;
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

function ensurePluginSidebarGroup() {
  let group = document.getElementById("sidebarPluginNavGroup");
  if (group) return group.querySelector(".nav-group-items");
  const wrap = document.querySelector(".sidebar-nav-wrap");
  if (!wrap) return null;
  group = document.createElement("nav");
  group.id = "sidebarPluginNavGroup";
  group.className = "nav-section nav-group";
  group.dataset.navGroup = "plugins_ext";
  group.innerHTML = `
    <button type="button" class="nav-group-toggle" data-toggle-group="plugins_ext" aria-expanded="true">
      <span class="nav-group-title">EKLENTİLER</span>
      <span class="nav-group-right"><span class="nav-group-chevron" aria-hidden="true">▾</span></span>
    </button>
    <div class="nav-group-body"><div class="nav-group-items"></div></div>
  `;
  group.querySelector(".nav-group-toggle")?.addEventListener("click", () => {
    const collapsed = group.classList.toggle("collapsed");
    group.querySelector(".nav-group-toggle")?.setAttribute("aria-expanded", collapsed ? "false" : "true");
  });
  wrap.appendChild(group);
  return group.querySelector(".nav-group-items");
}

function cleanupEmptyPluginSidebarGroup() {
  const group = document.getElementById("sidebarPluginNavGroup");
  if (!group) return;
  const items = group.querySelector(".nav-group-items");
  if (!items || !items.children.length) {
    group.remove();
  }
}

export function getPluginNavViewMeta(viewId) {
  return pluginNavPages.get(viewId) || null;
}

export function renderPluginNavView(viewId) {
  const meta = pluginNavPages.get(viewId);
  if (!meta || !meta.containerEl) return false;
  try {
    if (typeof meta.render === "function") {
      Promise.resolve(meta.render(meta.containerEl)).catch((err) => {
        meta.containerEl.innerHTML = `<div class="panel" style="padding:20px;color:var(--danger)"><i>error</i> ${esc(err?.message || String(err))}</div>`;
      });
    }
    return true;
  } catch (err) {
    meta.containerEl.innerHTML = `<div class="panel" style="padding:20px;color:var(--danger)"><i>error</i> ${esc(err?.message || String(err))}</div>`;
    return true;
  }
}

export function renderPluginEntryActions(entry, containerEl) {
  if (!containerEl) return;
  containerEl.innerHTML = "";
  if (!entry || !pluginEntryActions.length) return;
  const cat = String(entry.category || "").toLowerCase();
  const matching = pluginEntryActions.filter((a) => {
    if (!a.categories || !a.categories.length) return true;
    return a.categories.includes(cat);
  });
  for (const act of matching) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-secondary btn-sm";
    btn.dataset.pluginUi = act.pluginId;
    btn.innerHTML = `${iconHtml(act.icon, "extension")} <span>${esc(act.label)}</span>`;
    btn.addEventListener("click", () => {
      Promise.resolve(act.onClick(entry)).catch((err) => toast(err?.message || String(err), "error"));
    });
    containerEl.appendChild(btn);
  }
}

function buildPluginSdk(pluginId, cleanups) {
  return {
    apiVersion: 2,
    pluginId,
    toast,
    api,
    esc,
    iconHtml,
    getLanguage: () => state.prefs?.language || "tr",
    getActiveThemes: () => [...(activeBundleCache?.active_theme_ids || [])],
    getEntries: () => [...state.entries],
    refreshEntries: () => actions.loadEntries?.(),
    switchView: (view, category = null) => actions.switchView?.(view, category),
    callRoute: async (method, subpath, body = null) => {
      const cleanSub = String(subpath || "").replace(/^\/+/, "");
      const opts = { method: String(method || "GET").toUpperCase() };
      if (body !== null && opts.method !== "GET") {
        opts.body = JSON.stringify(body);
      }
      return api(`/api/plugins/${encodeURIComponent(pluginId)}/custom/${cleanSub}`, opts);
    },
    showReportModal: (title, html) => showPluginReportModal(title, html),
    registerTopbarButton: ({ id = "btn", label = "Eklenti", icon = "extension", title = "", onClick }) => {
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
      btn.innerHTML = `${iconHtml(icon, "extension")} <span>${esc(label)}</span>`;
      if (typeof onClick === "function") {
        btn.addEventListener("click", () => {
          Promise.resolve(onClick()).catch((err) => toast(err?.message || String(err), "error"));
        });
      }
      wrap.prepend(btn);
      cleanups.push(() => btn.remove());
    },
    registerNavPage: ({ id = "page", label = "Eklenti", icon = "extension", title = "", subtitle = "", accent = "#38bdf8", render }) => {
      const safeId = String(id || "page").replace(/[^a-z0-9_-]/gi, "");
      const viewId = `plpage_${pluginId}_${safeId}`;
      const navItems = ensurePluginSidebarGroup();
      const viewsWrap = document.querySelector(".main-content") || document.querySelector(".views-container");
      if (!navItems || !viewsWrap) return null;

      document.getElementById(`nav_${viewId}`)?.remove();
      document.getElementById(`view-${viewId}`)?.remove();

      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = `nav_${viewId}`;
      btn.className = "nav-item";
      btn.dataset.view = viewId;
      btn.dataset.pluginUi = pluginId;
      btn.style.setProperty("--nav-accent", accent || "#38bdf8");
      btn.innerHTML = `<span class="nav-icon-wrap">${iconHtml(icon, "extension", "nav-icon")}</span><span class="nav-label">${esc(label)}</span>`;
      btn.addEventListener("click", () => actions.switchView?.(viewId));
      navItems.appendChild(btn);

      const sec = document.createElement("section");
      sec.className = "view";
      sec.id = `view-${viewId}`;
      sec.dataset.pluginUi = pluginId;
      viewsWrap.appendChild(sec);

      pluginNavPages.set(viewId, {
        pluginId,
        viewId,
        title: title || label,
        subtitle: subtitle || "",
        icon: icon || "extension",
        render,
        containerEl: sec,
      });

      cleanups.push(() => {
        pluginNavPages.delete(viewId);
        btn.remove();
        sec.remove();
        cleanupEmptyPluginSidebarGroup();
        if (state.currentView === viewId) {
          actions.switchView?.("dashboard");
        }
      });
      return viewId;
    },
    registerEntryAction: ({ id = "act", label = "Eklenti", icon = "extension", categories = null, onClick }) => {
      if (typeof onClick !== "function") return;
      const rec = {
        pluginId,
        id: String(id || "act"),
        label: String(label || "Eklenti"),
        icon: String(icon || "extension"),
        categories: Array.isArray(categories) ? categories.map((c) => String(c).toLowerCase()) : null,
        onClick,
      };
      pluginEntryActions = pluginEntryActions.filter((a) => !(a.pluginId === pluginId && a.id === rec.id));
      pluginEntryActions.push(rec);
      cleanups.push(() => {
        pluginEntryActions = pluginEntryActions.filter((a) => a !== rec);
      });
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
  const cs = bundle?.theme?.color_scheme;
  if (cs === "light" || cs === "dark") {
    document.documentElement.dataset.pluginColorScheme = cs;
  } else {
    delete document.documentElement.dataset.pluginColorScheme;
  }
}

let iconPackObserver = null;

function stampIconElements(root = document.body) {
  if (!root) return;
  const list = root.nodeType === 1 && root.tagName === "I"
    ? [root]
    : (root.querySelectorAll ? root.querySelectorAll("i") : []);
  for (let i = 0; i < list.length; i++) {
    const el = list[i];
    const name = (el.textContent || "").trim();
    if (/^[a-z][a-z0-9_]{0,40}$/.test(name) && el.dataset.ic !== name) {
      el.dataset.ic = name;
    }
  }
}

function applyPluginIconPack(iconPack) {
  let styleEl = document.getElementById("medyaPluginIconPackStyle");
  const icons = iconPack && typeof iconPack.icons === "object" ? iconPack.icons : {};
  const entries = Object.entries(icons);

  if (!entries.length) {
    if (styleEl) styleEl.textContent = "";
    if (iconPackObserver) {
      iconPackObserver.disconnect();
      iconPackObserver = null;
    }
    delete document.documentElement.dataset.pluginIconPack;
    return;
  }

  if (!styleEl) {
    styleEl = document.createElement("style");
    styleEl.id = "medyaPluginIconPackStyle";
    document.head.appendChild(styleEl);
  }

  const renderMode = iconPack.pixelated ? "image-rendering: pixelated;" : "";
  const rules = [
    `i[data-ic].pl-ic-custom, ${entries.map(([k]) => `i[data-ic="${k}"]`).join(", ")} {
  font-size: 0 !important;
  color: transparent !important;
  width: 18px;
  height: 18px;
  background-position: center;
  background-repeat: no-repeat;
  background-size: contain;
  vertical-align: middle;
  ${renderMode}
}`,
    `i.ic-xs[data-ic] { width: 14px; height: 14px; }`,
    `i.ic-sm[data-ic] { width: 16px; height: 16px; }`,
    `i.ic-lg[data-ic] { width: 22px; height: 22px; }`,
    `i.ic-xl[data-ic] { width: 32px; height: 32px; }`,
    `.empty-icon i[data-ic] { width: 36px; height: 36px; }`,
    `.drama-gen-icon i[data-ic] { width: 36px; height: 36px; }`,
    `.nav-icon[data-ic] { width: 16px; height: 16px; }`,
    `.rating-badge i[data-ic] { width: 14px; height: 14px; }`,
  ];
  for (const [k, url] of entries) {
    const safeUrl = String(url || "").replace(/["'()\\]/g, "");
    if (safeUrl) {
      rules.push(`i[data-ic="${k}"] { background-image: url("${safeUrl}"); }`);
    }
  }
  styleEl.textContent = rules.join("\n");
  document.documentElement.dataset.pluginIconPack = "1";

  stampIconElements(document.body);
  if (!iconPackObserver && typeof MutationObserver !== "undefined") {
    iconPackObserver = new MutationObserver((mutations) => {
      for (let i = 0; i < mutations.length; i++) {
        const m = mutations[i];
        if (m.type === "childList") {
          for (let j = 0; j < m.addedNodes.length; j++) {
            const n = m.addedNodes[j];
            if (n.nodeType === 1) stampIconElements(n);
          }
        } else if (m.type === "characterData" && m.target?.parentElement?.tagName === "I") {
          stampIconElements(m.target.parentElement);
        }
      }
    });
    iconPackObserver.observe(document.body, { childList: true, subtree: true, characterData: true });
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
  applyPluginIconPack(bundle?.icon_pack);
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
      high: { cls: "pl-risk-high", text: "Yüksek Risk" },
      medium: { cls: "pl-risk-medium", text: "Orta Risk" },
      low: { cls: "pl-risk-low", text: "Düşük Risk" },
      safe: { cls: "pl-risk-safe", text: "Salt Görsel" },
    }[riskLvl] || { cls: "pl-risk-low", text: "Düşük Risk" };
    const typePill = isPy
      ? `<span class="pl-pill pl-pill-py"><i>code</i> Python Özellik</span>`
      : `<span class="pl-pill pl-pill-json"><i>palette</i> JSON Kozmetik</span>`;
    const riskPill = isPy
      ? `<span class="pl-pill pl-risk-pill ${riskMeta.cls}" title="${esc(p.security?.summary || "")}">${riskMeta.text}</span>`
      : "";
    const tamperPill = p.tampered
      ? `<span class="pl-pill pl-risk-high"><i>report</i> Kod Değişti!</span>`
      : "";
    const srcPill = p.source === "builtin"
      ? `<span class="pl-pill pl-pill-src">Dahili Örnek</span>`
      : `<span class="pl-pill pl-pill-user">Kullanıcı</span>`;
    const showcasePill = p.showcase
      ? `<span class="pl-pill pl-pill-showcase"><i>auto_awesome</i> Vitrin Teması</span>`
      : "";
    const swatches = (p.cosmetic?.preview_colors || []).length
      ? `<div class="pl-swatches">${p.cosmetic.preview_colors.map((c) => `<span class="pl-swatch" style="background:${esc(c)}" title="${esc(c)}"></span>`).join("")}</div>`
      : "";
    const errHtml = p.error
      ? `<div class="pl-error-box"><i>warning</i> ${esc(p.error)}</div>`
      : "";
    const compatHtml = p.compat_warning
      ? `<div class="pl-error-box" style="border-color:rgba(245,158,11,0.45);color:#f59e0b"><i>info</i> ${esc(p.compat_warning)}</div>`
      : "";
    const actionsHtml = (p.enabled && Array.isArray(p.actions) && p.actions.length)
      ? `<div class="pl-quick-actions">${p.actions.map((a) => `
          <button type="button" class="btn-secondary btn-xs" data-pl-action="${esc(p.id)}" data-pl-ep="${esc(a.endpoint)}" data-pl-method="${esc(a.method)}" title="${esc(a.description || a.label)}">
            ${iconHtml(a.icon, "bolt")} ${esc(a.label)}
          </button>`).join("")}</div>`
      : "";
    const logsHtml = (p.logs && p.logs.length)
      ? `<details class="pl-logs-details"><summary><i>receipt_long</i> Günlük (${p.logs.length})</summary><pre class="pl-logs-pre">${esc(p.logs.join("\n"))}</pre></details>`
      : "";
    const inspectBtn = isPy
      ? `<button type="button" class="btn-ghost btn-xs" data-pl-inspect="${esc(p.id)}" title="AST risk raporu ve kaynak kodunu incele"><i>shield</i> İncele</button>`
      : "";
    const cfgBtn = (p.config_schema && p.config_schema.length)
      ? `<button type="button" class="btn-ghost btn-xs" data-pl-cfg="${esc(p.id)}"><i>settings</i> Ayarlar</button>`
      : "";
    const editBtn = (!isPy && p.source === "user")
      ? `<button type="button" class="btn-ghost btn-xs" data-pl-edit="${esc(p.id)}" title="Temayı Görsel Oluşturucu'da düzenle"><i>edit</i> Düzenle</button>`
      : "";
    const exportZipBtn = (p.is_folder || p.has_assets)
      ? `<button type="button" class="btn-ghost btn-xs" data-pl-export-zip="${esc(p.id)}" title="Tüm dosya ve varlıklarla kurulabilir .zip paketi indir"><i>folder_zip</i> ZIP</button>`
      : "";
    const exportBtn = !isPy
      ? `<button type="button" class="btn-ghost btn-xs" data-pl-export="${esc(p.id)}" title="Tek-dosya JSON temasını indir"><i>download</i> JSON</button>`
      : "";
    const delBtn = p.source === "user"
      ? `<button type="button" class="btn-danger-outline btn-xs" data-pl-del="${esc(p.id)}" title="Kullanıcı eklentisini kaldır"><i>delete</i></button>`
      : "";

    return `
      <article class="panel pl-card ${p.enabled ? "is-enabled" : ""} ${p.error || p.tampered ? "has-error" : ""}">
        <div class="pl-card-top">
          <div class="pl-card-title-row">
            <span class="pl-card-icon">${iconHtml(p.icon, isPy ? "code_blocks" : "palette")}</span>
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
        ${compatHtml}
        ${errHtml}
        ${logsHtml}
        <div class="pl-card-foot">
          <code class="pl-id-tag">${esc(p.id)}</code>
          <div class="pl-card-btns">
            ${inspectBtn}${cfgBtn}${editBtn}${exportZipBtn}${exportBtn}${delBtn}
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
  wrap.querySelectorAll("[data-pl-edit]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const pl = pluginsCache.find((x) => x.id === btn.dataset.plEdit);
      if (pl) openThemeBuilderModal(pl);
    });
  });
  wrap.querySelectorAll("[data-pl-export-zip]").forEach((btn) => {
    btn.addEventListener("click", () => {
      window.location.href = `/api/plugins/${encodeURIComponent(btn.dataset.plExportZip)}/export-zip`;
    });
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
  if (lbl) lbl.textContent = pluginsSafeMode ? "Açık" : "Kapalı";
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
        ?"Güvenli Mod açıldı — tüm Python eklentileri durduruldu."
        : "Güvenli Mod kapatıldı.",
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
        high: ["pl-risk-high", "Yüksek Risk"],
        medium: ["pl-risk-medium", "Orta Risk"],
        low: ["pl-risk-low", "Düşük Risk"],
        safe: ["pl-risk-safe", "Salt Görsel"],
      };
      const [cls, txt] = map[riskLvl] || map.low;
      riskBadge.className = `pl-pill pl-risk-pill ${cls}`;
      riskBadge.textContent = txt;
    }
    if ($("#plTrustTitle")) $("#plTrustTitle").textContent = `Güvenlik İncelemesi — ${pl.name || pluginId}`;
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
        findingsEl.innerHTML = `<div class="pl-finding-ok"><i>check_circle</i> Statik AST taramasında riskli sistem, dosya veya ağ çağrısı bulunmadı.</div>`;
      } else {
        findingsEl.innerHTML = list.map((f) => `
          <div class="pl-finding-row pl-finding-${esc(f.level || "medium")}">
            <span class="pl-finding-badge">${f.level === "high" ? "<i>circle</i>" : "<i>circle</i>"} <code>${esc(f.symbol)}</code></span>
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
          <div class="pl-code-file-head"><i>description</i> ${esc(fname)}</div>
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
      $("#pluginsFolderHint").textContent = `Kullanıcı eklentileri: ${res.user_dir}`;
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
      toast("Güvenli Mod açıkken Python eklentileri etkinleştirilemez.", "error");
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
  btn.textContent = "...";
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
    btn.textContent = "Yenileniyor...";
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
      btn.textContent = "Yenile";
    }
  }
}

/* -------------------- Plugin Config Modal -------------------- */

let editingConfigPluginId = null;

function openPluginConfigModal(pluginId) {
  const pl = pluginsCache.find((x) => x.id === pluginId);
  if (!pl || !pl.config_schema?.length) return;
  editingConfigPluginId = pluginId;
  $("#pluginConfigTitle").textContent = ` ${pl.name} — Ayarlar`;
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
  const icon = ($("#tbIcon")?.value || "").trim() || "palette";
  const desc = ($("#tbDesc")?.value || "").trim() || "Görsel Tema Oluşturucu ile oluşturuldu.";
  const bgBase = $("#tbBgBase")?.value || "#090d16";
  const bgElevated = $("#tbBgElevated")?.value || "#0f1624";
  const bgCard = $("#tbBgCard")?.value || "#141d2f";
  const accent = $("#tbAccent")?.value || "#38bdf8";
  const accent2 = $("#tbAccent2")?.value || "#a855f7";
  const textMain = $("#tbTextMain")?.value || "#f1f5f9";
  const textMuted = $("#tbTextMuted")?.value || "#94a3b8";
  const borderCol = $("#tbBorder")?.value || "#334155";
  const radius = Math.max(0, Number($("#tbRadius")?.value ?? 12));
  const colorScheme = ($("#tbColorScheme")?.value || "").trim();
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
    icon,
    type: "cosmetic",
    exclusive_theme: true,
    preview_colors: [bgBase, bgCard, accent, accent2],
    theme: {
      color_scheme: colorScheme,
      variables: {
        "--bg-base": bgBase,
        "--bg-elevated": bgElevated,
        "--bg-card": bgCard,
        "--bg-card-hover": bgElevated,
        "--bg-input": bgBase,
        "--accent": accent,
        "--accent-2": accent2,
        "--text-main": textMain,
        "--text-muted": textMuted,
        "--border": borderCol,
        "--radius-sm": `${Math.max(0, radius - 4)}px`,
        "--radius-md": `${radius}px`,
        "--radius-lg": `${radius === 0 ? 0 : radius + 4}px`,
      },
      font_family: fontFamily,
      background_gradient: `radial-gradient(ellipse 65% 45% at 15% 0%, ${accent}24, transparent 60%), radial-gradient(ellipse 55% 45% at 88% 10%, ${accent2}24, transparent 60%)`,
      wallpaper_url: wallpaperUrl,
      wallpaper_opacity: wallpaperOpacity,
    },
    custom_css: customCss,
  };
}

function normalizeHexColor(val, fallback) {
  const s = String(val || "").trim();
  return /^#[0-9a-f]{6}$/i.test(s) ? s : fallback;
}

function openThemeBuilderModal(existingPlugin = null) {
  previewActive = false;
  editingThemePluginId = existingPlugin?.id || null;
  $("#themeBuilderForm")?.reset();
  if ($("#tbId")) $("#tbId").readOnly = false;

  if (existingPlugin && existingPlugin.cosmetic) {
    const t = existingPlugin.cosmetic.theme || {};
    const v = t.variables || {};
    if ($("#tbModalTitle")) $("#tbModalTitle").innerHTML = `<i>edit</i> Temayı Düzenle — ${esc(existingPlugin.name)}`;
    if ($("#tbName")) $("#tbName").value = existingPlugin.name || "";
    if ($("#tbId")) {
      $("#tbId").value = existingPlugin.id || "";
      $("#tbId").readOnly = true;
    }
    if ($("#tbAuthor")) $("#tbAuthor").value = existingPlugin.author || "";
    if ($("#tbIcon")) $("#tbIcon").value = existingPlugin.icon || "palette";
    if ($("#tbDesc")) $("#tbDesc").value = existingPlugin.description || "";
    if ($("#tbBgBase")) $("#tbBgBase").value = normalizeHexColor(v["--bg-base"], "#090d16");
    if ($("#tbBgElevated")) $("#tbBgElevated").value = normalizeHexColor(v["--bg-elevated"], "#0f1624");
    if ($("#tbBgCard")) $("#tbBgCard").value = normalizeHexColor(v["--bg-card"], "#141d2f");
    if ($("#tbAccent")) $("#tbAccent").value = normalizeHexColor(v["--accent"], "#38bdf8");
    if ($("#tbAccent2")) $("#tbAccent2").value = normalizeHexColor(v["--accent-2"], "#a855f7");
    if ($("#tbTextMain")) $("#tbTextMain").value = normalizeHexColor(v["--text-main"], "#f1f5f9");
    if ($("#tbTextMuted")) $("#tbTextMuted").value = normalizeHexColor(v["--text-muted"], "#94a3b8");
    if ($("#tbBorder")) $("#tbBorder").value = normalizeHexColor(v["--border"], "#334155");
    const rad = parseInt(String(v["--radius-md"] || "12"), 10);
    const safeRad = Number.isFinite(rad) ? Math.max(0, Math.min(22, rad)) : 12;
    if ($("#tbRadius")) $("#tbRadius").value = String(safeRad);
    if ($("#tbRadiusVal")) $("#tbRadiusVal").textContent = `${safeRad}px`;
    if ($("#tbColorScheme")) $("#tbColorScheme").value = t.color_scheme || "dark";
    if ($("#tbFont")) $("#tbFont").value = t.font_family || "";
    if ($("#tbWallpaperUrl")) $("#tbWallpaperUrl").value = t.wallpaper_url || "";
    const op = Number.isFinite(Number(t.wallpaper_opacity)) ? Number(t.wallpaper_opacity) : 0.22;
    if ($("#tbWallpaperOpacity")) $("#tbWallpaperOpacity").value = String(op);
    if ($("#tbWpOpVal")) $("#tbWpOpVal").textContent = `%${Math.round(op * 100)}`;
    if ($("#tbCustomCss")) $("#tbCustomCss").value = existingPlugin.cosmetic.custom_css || "";
  } else {
    if ($("#tbModalTitle")) $("#tbModalTitle").innerHTML = "<i>palette</i> Görsel Tema &amp; JSON Eklenti Oluşturucu";
    if ($("#tbIcon")) $("#tbIcon").value = "palette";
    if ($("#tbRadiusVal")) $("#tbRadiusVal").textContent = "12px";
    if ($("#tbWpOpVal")) $("#tbWpOpVal").textContent = "%22";
  }

  $("#pluginThemeBuilderModal").classList.add("open");
  $("#pluginThemeBuilderModal").setAttribute("aria-hidden", "false");
}

function closeThemeBuilderModal() {
  editingThemePluginId = null;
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
  toast("Canlı tema önizlemesi uygulandı (Kaydetmezsen kapatınca eski haline döner)", "info");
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
  toast(`"${slug}.json"indirildi`, "success");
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
    toast(`"${manifest.name}"teması oluşturuldu ve etkinleştirildi`, "success");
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
  $("#btnOpenThemeBuilder")?.addEventListener("click", () => openThemeBuilderModal(null));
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
