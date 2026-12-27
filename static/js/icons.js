/* ============================================================
   Medya Günlüğü — Merkezi Google Material Symbols İkon Sözlüğü
   Standart biçim: <i>icon_name</i> (yerel MaterialSymbolsOutlined.woff2)
   ============================================================ */

/**
 * Standart Google Material Symbols <i> etiketi üretir.
 * @param {string} name - Material Symbols ligatür adı (ör. "save", "sync")
 * @param {string} [cls] - İsteğe bağlı ek CSS sınıfı (ör. "ic-sm", "ic-fill")
 * @returns {string}
 */
export function icon(name, cls = "") {
  const clean = String(name || "").trim();
  if (!clean) return "";
  if (clean.startsWith("<i")) return clean;
  if (cls) return `<i class="${cls}" data-ic="${clean}">${clean}</i>`;
  return `<i data-ic="${clean}">${clean}</i>`;
}

/**
 * Eklenti veya kullanıcı kaynaklı bir ikon değerini güvenli HTML'e çevirir:
 * - Zaten <i>...</i> ise korur
 * - Geçerli Material Symbols ligatür adıysa (a-z0-9_) <i>name</i> yapar
 * - Değilse HTML kaçışlı düz metin olarak döndürür
 */
export function iconHtml(val, fallback = "star", cls = "") {
  const raw = String(val || "").trim();
  if (!raw) return icon(fallback, cls);
  const iMatch = raw.match(/^<i(?:\s+(?:class="[a-zA-Z0-9_\-\s]+"|data-ic="[a-z0-9_]+"))*\s*>([a-z0-9_]+)<\/i>$/);
  if (iMatch) {
    return cls ? icon(iMatch[1], cls) : icon(iMatch[1]);
  }
  if (/^[a-z][a-z0-9_]{1,40}$/.test(raw)) {
    return icon(raw, cls);
  }
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * <i>...</i> içindeki ligatür adını ayıklar (Canvas/düz metin yedekleri için).
 */
export function stripIconTag(val) {
  return String(val || "").replace(/<[^>]*>/g, "").trim();
}

export const CAT_ICON_NAMES = {
  game: "stadia_controller",
  movie: "movie",
  series: "tv",
  anime: "auto_awesome",
  manga: "comic_bubble",
  book: "book_2",
  youtube: "smart_display",
  gifs: "gif_box",
  drama: "local_fire_department",
};

export const STATUS_ICON_NAMES = {
  all: "apps",
  in_progress: "play_circle",
  completed: "check_circle",
  planned: "bookmark",
  on_hold: "pause_circle",
  dropped: "cancel",
};

export const PRIORITY_ICON_NAMES = {
  high: "local_fire_department",
  medium: "star",
  low: "visibility",
};

export const DRAMA_STAGE_ICON_NAMES = {
  outbreak: "local_fire_department",
  criticism: "forum",
  news: "newspaper",
  response: "mic",
  update: "hourglass_top",
  conclusion: "balance",
};

export const ICONS = {
  // Navigation & Views
  home: "home",
  library: "local_library",
  calendar: "calendar_month",
  tierlist: "trophy",
  awards: "military_tech",
  youtube: "smart_display",
  gifs: "gif_box",
  dramas: "local_fire_department",
  stats: "bar_chart",
  settings: "settings",
  widget: "widgets",

  // Common Actions
  add: "add",
  save: "save",
  edit: "edit",
  delete: "delete",
  close: "close",
  search: "search",
  filter: "tune",
  sort: "swap_vert",
  refresh: "refresh",
  sync: "sync",
  openExternal: "open_in_new",
  copy: "content_copy",
  download: "download",
  upload: "upload",
  share: "share",
  link: "link",
  pin: "push_pin",
  lock: "lock",
  unlock: "lock_open",
  check: "check",
  checkCircle: "check_circle",
  warning: "warning",
  error: "error",
  info: "info",
  help: "help",

  // Media & Review
  star: "star",
  favorite: "favorite",
  image: "image",
  photo: "photo_camera",
  palette: "palette",
  music: "music_note",
  swords: "swords",
  map: "map",
  timer: "timer",
  schedule: "schedule",
  rocket: "rocket_launch",
  autoAwesome: "auto_awesome",
  bolt: "bolt",
  tag: "label",
  folder: "folder",
  extension: "extension",
  cloud: "cloud_upload",
  devices: "devices",
  logs: "receipt_long",
  shield: "verified_user",
  translate: "translate",
  darkMode: "dark_mode",
  lightMode: "light_mode",
  inbox: "inbox",
  list: "format_list_bulleted",
  grid: "grid_view",
  visibility: "visibility",
  visibilityOff: "visibility_off",
  cleaning: "cleaning_services",
  notifications: "notifications",
  notificationsOff: "notifications_off",
  code: "code",
  public: "public",
  computer: "computer",
  smartphone: "smartphone",
  gavel: "gavel",
};
