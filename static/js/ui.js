/* ============================================================
   Medya Günlüğü — Sıfır-Bağımlılık Mikro UI & Şablon Kiti (ui.js)
   Node.js gerektirmeyen, Light-DOM uyumlu (11 CSS teması + RecyclerView)
   güvenli şablon motoru ve tekrar kullanılabilir arayüz bileşenleri.
   ============================================================ */

import { icon, iconHtml, ICONS } from "./icons.js";

const RAW_BRAND = Symbol("medya.rawHtml");

/**
 * HTML metin kaçışı (XSS koruması).
 */
export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/**
 * Zaten güvenilir olan HTML parçasını `html` şablon motorunda kaçıştan muaf tutar.
 */
export function raw(str) {
  return { [RAW_BRAND]: true, value: String(str ?? "") };
}

function _stringifyPart(val) {
  if (val == null || val === false || val === true) return "";
  if (typeof val === "object" && val[RAW_BRAND]) return val.value;
  if (Array.isArray(val)) return val.map(_stringifyPart).join("");
  return escapeHtml(val);
}

/**
 * Otomatik HTML kaçışlı tagged template literal.
 * Kullanım:
 *   html`<div class="card">${iconRaw("star")} ${userTitle}</div>`
 *   - Düz metin değişkenleri otomatik kaçışlanır.
 *   - `raw(...)` veya iç içe `html`...`` parçaları doğrudan eklenir.
 *   - Diziler otomatik birleştirilir; null/undefined/false boş geçilir.
 */
export function html(strings, ...values) {
  let out = "";
  for (let i = 0; i < strings.length; i++) {
    out += strings[i];
    if (i < values.length) out += _stringifyPart(values[i]);
  }
  return raw(out);
}

/**
 * `html`...`` sonucunu (veya düz metni) gerçek HTML string'ine çevirir.
 */
export function render(node) {
  if (node == null || node === false) return "";
  if (typeof node === "object" && node[RAW_BRAND]) return node.value;
  if (Array.isArray(node)) return node.map(render).join("");
  return String(node);
}

/**
 * Bir DOM konteynerine `html`...`` veya bileşen çıktısını güvenle basar.
 */
export function mount(target, node) {
  const el = typeof target === "string" ? document.querySelector(target) : target;
  if (!el) return null;
  el.innerHTML = render(node);
  return el;
}

/**
 * `html` içinde doğrudan kullanılabilecek güvenli <i>icon</i> parçası.
 */
export function ic(name, cls = "") {
  return raw(icon(name, cls));
}

/**
 * Eklenti/esnek ikonlar için güvenli `raw` ikon sarmalayıcı.
 */
export function icFlex(val, fallback = "star", cls = "") {
  return raw(iconHtml(val, fallback, cls));
}

function _attrs(map) {
  if (!map || typeof map !== "object") return "";
  const parts = [];
  for (const [k, v] of Object.entries(map)) {
    if (v === false || v == null) continue;
    if (v === true) parts.push(k);
    else parts.push(`${k}="${escapeHtml(v)}"`);
  }
  return parts.length ? " " + parts.join(" ") : "";
}

/* ============================================================
   Yeniden Kullanılabilir Light-DOM Bileşenleri
   (Shadow DOM yok → tüm 11 CSS teması eksiksiz uygulanır)
   ============================================================ */

/**
 * Tüm görünümler için standart Boş Durum (Empty State) bileşeni.
 */
export function EmptyState({
  iconName = ICONS.inbox,
  title = "",
  subtitle = "",
  actionHtml = "",
  cls = "",
  style = "",
} = {}) {
  const styleAttr = style ? ` style="${escapeHtml(style)}"` : "";
  return render(html`
    <div class="empty-state ${cls}"${raw(styleAttr)}>
      ${iconName ? html`<div class="empty-icon">${icFlex(iconName, ICONS.inbox, "ic-xl")}</div>` : ""}
      ${title ? html`<h3>${title}</h3>` : ""}
      ${subtitle ? html`<p>${subtitle}</p>` : ""}
      ${actionHtml ? html`<div class="empty-actions">${raw(actionHtml)}</div>` : ""}
    </div>
  `);
}

/**
 * Standart Rozet / Etiket (Badge / Pill) bileşeni.
 */
export function Badge({
  iconName = "",
  text = "",
  cls = "",
  style = "",
  title = "",
  attrs = null,
} = {}) {
  const extra = _attrs({ ...(attrs || {}), title: title || undefined, style: style || undefined });
  return render(html`
    <span class="mg-badge ${cls}"${raw(extra)}>${iconName ? icFlex(iconName, "") : ""}${iconName && text ? " " : ""}${text}</span>
  `);
}

/**
 * Standart Buton (ikon + etiket) bileşeni.
 */
export function ActionBtn({
  id = "",
  iconName = "",
  label = "",
  cls = "btn-secondary",
  title = "",
  type = "button",
  attrs = null,
} = {}) {
  const extra = _attrs({
    id: id || undefined,
    title: title || undefined,
    ...(attrs || {}),
  });
  return render(html`
    <button type="${type}" class="${cls}"${raw(extra)}>${iconName ? icFlex(iconName, "") : ""}${iconName && label ? " " : ""}${label}</button>
  `);
}

/**
 * Standart Filtre Çip / Sekme Grubu.
 */
export function PillGroup({
  items = [],
  activeValue = "all",
  dataAttr = "data-filter",
  btnCls = "pill",
} = {}) {
  return items
    .map((item) => {
      const active = String(item.value) === String(activeValue) ? " active" : "";
      const extra = _attrs({
        [dataAttr]: item.value,
        title: item.title || undefined,
        style: item.style || undefined,
      });
      return render(html`
        <button type="button" class="${btnCls}${active}"${raw(extra)}>
          ${item.icon ? icFlex(item.icon, "") : ""}
          ${item.label ? html`<span>${item.label}</span>` : ""}
          ${item.count != null ? html`<span class="pill-count">${item.count}</span>` : ""}
        </button>
      `);
    })
    .join("");
}

/**
 * Standart Kart Kabuğu (YouTube, GIF, Drama, Ödül, Eklenti kartları için).
 */
export function CardShell({
  tag = "article",
  cls = "panel",
  style = "",
  attrs = null,
  header = "",
  body = "",
  footer = "",
} = {}) {
  const extra = _attrs({ style: style || undefined, ...(attrs || {}) });
  return `<${tag} class="${escapeHtml(cls)}"${extra}>${render(header)}${render(body)}${render(footer)}</${tag}>`;
}

/**
 * Standart İstatistik Kartı.
 */
export function StatCard({
  iconName = "",
  value = "0",
  label = "",
  sub = "",
  cls = "stat-card",
  style = "",
} = {}) {
  return render(html`
    <div class="${cls}"${raw(style ? ` style="${escapeHtml(style)}"` : "")}>
      ${iconName ? html`<div class="stat-icon">${icFlex(iconName, "")}</div>` : ""}
      <div class="stat-value">${value}</div>
      <div class="stat-label">${label}</div>
      ${sub ? html`<div class="stat-sub">${sub}</div>` : ""}
    </div>
  `);
}

/**
 * Standart İlerleme Çubuğu.
 */
export function ProgressBar({
  pct = 0,
  leftText = "",
  rightText = "",
  color = "",
  cls = "",
} = {}) {
  const clamped = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
  const fillStyle = color ? `width:${clamped}%;background:${color}` : `width:${clamped}%`;
  return render(html`
    <div class="progress-wrap ${cls}">
      ${leftText || rightText ? html`
        <div class="progress-meta">
          <span>${leftText}</span>
          <span>${rightText}</span>
        </div>
      ` : ""}
      <div class="progress-bar"><div class="progress-fill" style="${fillStyle}"></div></div>
    </div>
  `);
}

/**
 * Merkezi Modal Kontrol Yardımcıları.
 */
export function openModalEl(idOrEl) {
  const el = typeof idOrEl === "string" ? document.getElementById(idOrEl) : idOrEl;
  if (!el) return null;
  el.classList.add("open");
  el.setAttribute("aria-hidden", "false");
  return el;
}

export function closeModalEl(idOrEl) {
  const el = typeof idOrEl === "string" ? document.getElementById(idOrEl) : idOrEl;
  if (!el) return null;
  el.classList.remove("open");
  el.setAttribute("aria-hidden", "true");
  return el;
}

export function bindModalBackdrop(idOrEl, onClose) {
  const el = typeof idOrEl === "string" ? document.getElementById(idOrEl) : idOrEl;
  if (!el || el.dataset.mgBackdropBound) return;
  el.dataset.mgBackdropBound = "1";
  el.addEventListener("click", (e) => {
    if (e.target === el) {
      if (typeof onClose === "function") onClose();
      else closeModalEl(el);
    }
  });
}

/* ============================================================
   Hafif Light-DOM Web Components (<mg-empty>, <mg-badge>)
   ============================================================ */
if (typeof window !== "undefined" && window.customElements) {
  if (!window.customElements.get("mg-empty")) {
    class MgEmptyElement extends HTMLElement {
      connectedCallback() {
        if (this.dataset.rendered) return;
        this.dataset.rendered = "1";
        this.innerHTML = EmptyState({
          iconName: this.getAttribute("icon") || ICONS.inbox,
          title: this.getAttribute("title") || "",
          subtitle: this.getAttribute("subtitle") || "",
          cls: this.getAttribute("inner-class") || "",
        });
      }
    }
    window.customElements.define("mg-empty", MgEmptyElement);
  }
}

export { icon, iconHtml, ICONS };
