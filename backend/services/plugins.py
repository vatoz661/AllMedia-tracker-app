# -*- coding: utf-8 -*-
"""2 Katmanlı Eklenti Sistemi: JSON (Kozmetik/Tema) ve Python (Özellik/Kanca/API) eklentileri."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import json
import mimetypes
import re
import shutil
import sys
import threading
import traceback
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .. import config, db, logger as app_logger

PLUGIN_API_VERSION = 2
VALID_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,48}$")
VALID_CSS_VAR_RE = re.compile(r"^--[a-z0-9-]{2,40}$")
VALID_HOOK_EVENTS = {
    "app_started",
    "entry_before_save",
    "entry_created",
    "entry_updated",
    "entry_deleted",
    "episode_updated",
    "drama_updated",
    "calendar_updated",
    "sync_completed",
    "search_results",
}
ALLOWED_ASSET_EXTS = {
    ".js", ".css", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".woff", ".woff2", ".json",
}
ALLOWED_COSMETIC_ZIP_EXTS = {
    ".json", ".css", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".woff", ".woff2", ".txt", ".md",
}
ALLOWED_PYTHON_ZIP_EXTS = ALLOWED_COSMETIC_ZIP_EXTS | {".py", ".js"}
FORBIDDEN_ZIP_EXTS = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".dll", ".pyd", ".so", ".dylib",
    ".msi", ".scr", ".lnk", ".com", ".jar", ".sh", ".apk", ".pif", ".hta", ".reg",
}
RESERVED_IDS = {"_storage", "bundle", "reload", "install", "create-cosmetic", "security"}

# Python AST static security scanner rules
_HIGH_RISK_IMPORTS = {
    "subprocess": "Sistem komutu / harici program çalıştırabilir",
    "ctypes": "Doğrudan bellek ve Windows/C API çağrıları yapabilir",
    "winreg": "Windows Kayıt Defteri'ni (Registry) okuyabilir veya değiştirebilir",
    "pty": "Etkileşimli sistem kabuğu (shell) açabilir",
    "importlib": "Dinamik olarak kısıtlı modül yükleyebilir",
}
_HIGH_RISK_CALLS = {
    "eval": "Dinamik Python kodu çalıştırır (eval)",
    "exec": "Dinamik Python kodu çalıştırır (exec)",
    "compile": "Dinamik kod derler (compile)",
    "__import__": "Dinamik modül yükler (__import__)",
    "os.system": "İşletim sistemi kabuk komutu çalıştırır (os.system)",
    "os.popen": "İşletim sistemi komutu çalıştırıp çıktısını okur (os.popen)",
    "os.startfile": "Windows'ta harici dosya/program başlatır (os.startfile)",
    "os.execv": "Süreç değiştirir (os.execv)",
    "os.execl": "Süreç değiştirir (os.execl)",
    "os.spawnl": "Harici süreç başlatır (os.spawnl)",
    "os.spawnv": "Harici süreç başlatır (os.spawnv)",
    "shutil.rmtree": "Klasör ağaçlarını kalıcı olarak silebilir (shutil.rmtree)",
    "subprocess.run": "Harici sistem komutu çalıştırır (subprocess.run)",
    "subprocess.Popen": "Arka planda harici süreç başlatır (subprocess.Popen)",
    "subprocess.call": "Harici sistem komutu çalıştırır (subprocess.call)",
    "subprocess.check_output": "Harici sistem komutu çalıştırır (subprocess.check_output)",
}
_MEDIUM_RISK_IMPORTS = {
    "urllib": "İnternet / ağ istekleri gönderebilir (urllib)",
    "http": "HTTP ağ bağlantısı kurabilir (http)",
    "socket": "Düşük seviye ağ soketi açabilir (socket)",
    "requests": "İnternet / ağ istekleri gönderebilir (requests)",
    "ftplib": "FTP bağlantısı kurabilir",
    "smtplib": "E-posta gönderebilir (SMTP)",
    "sqlite3": "Doğrudan SQLite veritabanına erişebilir",
    "webbrowser": "Harici tarayıcı penceresi açabilir",
}
_MEDIUM_RISK_CALLS = {
    "open": "Diskteki dosyalara okuma/yazma yapabilir (open)",
    "os.remove": "Diskten dosya silebilir (os.remove)",
    "os.unlink": "Diskten dosya silebilir (os.unlink)",
    "os.environ": "Ortam değişkenlerine erişebilir",
}
_JS_RISK_PATTERNS: list[tuple[str, str, str]] = [
    (r"\beval\s*\(", "high", "JavaScript eval() ile dinamik kod çalıştırıyor"),
    (r"\bnew\s+Function\s*\(", "high", "JavaScript Function constructor ile dinamik kod çalıştırıyor"),
    (r"/api/plugins/(install|security|[^/]+/toggle)", "high", "Eklenti yönetim/kurulum API'sine erişiyor"),
    (r"fetch\s*\(\s*['\"]https?://", "medium", "Harici bir sunucuya ağ isteği gönderiyor"),
    (r"XMLHttpRequest", "medium", "Harici ağ isteği (XMLHttpRequest) kullanıyor"),
]

_PLUGIN_LOCK = threading.RLock()


@dataclass
class _LoadedPythonRuntime:
    plugin_id: str
    module_name: str
    module: Any
    ctx: "PluginContext"
    hooks: dict[str, list[Callable[..., Any]]] = field(default_factory=dict)
    routes: dict[tuple[str, str], Callable[..., Any]] = field(default_factory=dict)
    actions: list[dict[str, Any]] = field(default_factory=list)


_LOADED_PY: dict[str, _LoadedPythonRuntime] = {}
_PLUGIN_ERRORS: dict[str, str] = {}
_PLUGIN_LOGS: dict[str, list[str]] = {}


def _append_log(plugin_id: str, message: str) -> None:
    line = f"[{db.now_iso()[11:]}] {str(message or '').strip()[:300]}"
    with _PLUGIN_LOCK:
        buf = _PLUGIN_LOGS.setdefault(plugin_id, [])
        buf.append(line)
        if len(buf) > 40:
            del buf[:-40]


def _sanitize_icon_field(raw: Any, default: str = "extension") -> str:
    """Material Symbols adı (ör. 'palette', 'sports_esports') veya tek emoji döndürür; <i ...>name</i> geldiyse ayıklar."""
    s = str(raw or "").strip()
    if not s:
        return default
    m = re.match(r"^<i\b[^>]*>\s*([a-z][a-z0-9_]{0,40})\s*</i>$", s, flags=re.IGNORECASE)
    if m:
        return m.group(1).lower()
    if "<" in s or ">" in s:
        return default
    return s[:48]


def _parse_version_tuple(raw: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", str(raw or ""))
    return tuple(int(n) for n in nums[:4]) if nums else (0,)


def _check_min_app_version(min_ver: str) -> str:
    mv = str(min_ver or "").strip()
    if not mv:
        return ""
    if _parse_version_tuple(config.APP_VERSION) < _parse_version_tuple(mv):
        return f"Bu eklenti en az Medya Günlüğü v{mv} gerektirir (mevcut: v{config.APP_VERSION})."
    return ""


class PluginContext:
    """Python eklentilerine sunulan güvenli ve izole uygulama arayüzü (SDK v2)."""

    def __init__(self, plugin_id: str, plugin_dir: Path, runtime: _LoadedPythonRuntime) -> None:
        self.plugin_id = plugin_id
        self.plugin_dir = plugin_dir
        self.api_version = PLUGIN_API_VERSION
        self.app_version = config.APP_VERSION
        self._runtime = runtime
        self.data_dir = config.PLUGINS_USER_DIR / "_storage" / plugin_id
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def log(self, message: str) -> None:
        _append_log(self.plugin_id, message)

    def get_config(self) -> dict[str, Any]:
        return load_plugin_config(self.plugin_id)

    def set_config(self, data: dict[str, Any]) -> dict[str, Any]:
        return save_plugin_config(self.plugin_id, data)

    def register_hook(self, event_name: str, callback: Callable[..., Any]) -> None:
        ev = str(event_name or "").strip().lower()
        if ev not in VALID_HOOK_EVENTS:
            raise ValueError(f"Desteklenmeyen eklenti kancası: {ev}")
        if not callable(callback):
            raise ValueError("Kanca callback çağrılabilir (callable) olmalıdır.")
        self._runtime.hooks.setdefault(ev, []).append(callback)

    def register_route(self, method: str, subpath: str, handler: Callable[..., Any]) -> None:
        m = str(method or "GET").strip().upper()
        if m not in ("GET", "POST", "PUT", "DELETE"):
            raise ValueError(f"Geçersiz HTTP metodu: {m}")
        clean_sub = "/" + str(subpath or "").strip().lstrip("/")
        if not callable(handler):
            raise ValueError("Route handler çağrılabilir olmalıdır.")
        self._runtime.routes[(m, clean_sub)] = handler

    def add_action(
        self,
        action_id: str,
        label: str,
        *,
        icon: str = "bolt",
        method: str = "POST",
        endpoint: str = "/run",
        description: str = "",
    ) -> None:
        clean_ep = "/" + str(endpoint or "").strip().lstrip("/")
        self._runtime.actions.append(
            {
                "id": str(action_id or "action")[:40],
                "label": str(label or "Çalıştır")[:60],
                "icon": _sanitize_icon_field(icon, "bolt"),
                "method": str(method or "POST").strip().upper(),
                "endpoint": clean_ep,
                "description": str(description or "")[:160],
            }
        )

    def list_entries(self, category: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        """Eklentinin kütüphane kayıtlarını salt-okunur olarak sorgulamasına izin verir."""
        sql = "SELECT * FROM entries"
        clauses: list[str] = []
        params: list[Any] = []
        if category:
            clauses.append("category = ?")
            params.append(str(category).strip().lower())
        if status:
            clauses.append("status = ?")
            params.append(str(status).strip().lower())
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY updated_at DESC, id DESC"
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                rows = conn.execute(sql, params).fetchall()
            finally:
                conn.close()
        return [db.row_to_dict(r) for r in rows]

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        """Tek bir kütüphane kaydını ID ile getirir."""
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                row = conn.execute("SELECT * FROM entries WHERE id = ?", (int(entry_id),)).fetchone()
            finally:
                conn.close()
        return db.row_to_dict(row) if row else None

    def create_entry(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Güvenli şema doğrulamasıyla yeni bir kütüphane kaydı oluşturur (importer/otomasyon eklentileri için)."""
        clean = db.sanitize_entry_payload(payload, partial=False)
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO entries (
                        title, category, status, start_date, end_date,
                        progress_current, progress_total, progress_unit,
                        rating, platform_meta, notes, cover_url, favorite,
                        external_id, source_url, tags, priority, synopsis, release_date, review_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clean["title"], clean["category"], clean["status"],
                        clean["start_date"], clean["end_date"],
                        clean["progress_current"], clean["progress_total"], clean["progress_unit"],
                        clean["rating"], clean["platform_meta"], clean["notes"],
                        clean["cover_url"], clean["favorite"],
                        clean.get("external_id", ""), clean.get("source_url", ""), clean.get("tags", ""),
                        clean.get("priority", "medium"), clean.get("synopsis", ""), clean.get("release_date", ""),
                        clean.get("review_json", "{}"),
                        ts, ts,
                    ),
                )
                eid = cur.lastrowid
                conn.commit()
                row = conn.execute("SELECT * FROM entries WHERE id = ?", (eid,)).fetchone()
            finally:
                conn.close()
        return db.row_to_dict(row)

    def update_entry(self, entry_id: int, fields: dict[str, Any]) -> dict[str, Any]:
        """Var olan bir kaydın alanlarını güvenli doğrulamayla kısmen günceller."""
        clean = db.sanitize_entry_payload(fields, partial=True)
        if not clean:
            raise ValueError("Güncellenecek alan yok.")
        clean["updated_at"] = db.now_iso()
        cols = ", ".join(f"{k} = ?" for k in clean.keys())
        vals = list(clean.values()) + [int(entry_id)]
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                if not conn.execute("SELECT id FROM entries WHERE id = ?", (int(entry_id),)).fetchone():
                    raise FileNotFoundError(f"Kayıt bulunamadı: #{entry_id}")
                conn.execute(f"UPDATE entries SET {cols} WHERE id = ?", vals)
                conn.commit()
                row = conn.execute("SELECT * FROM entries WHERE id = ?", (int(entry_id),)).fetchone()
            finally:
                conn.close()
        return db.row_to_dict(row)

    def list_episodes(self, entry_id: int) -> list[dict[str, Any]]:
        """Bir dizi/anime kaydının tüm bölümlerini döndürür."""
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                rows = conn.execute(
                    "SELECT * FROM episodes WHERE entry_id = ? ORDER BY season ASC, episode_number ASC",
                    (int(entry_id),),
                ).fetchall()
            finally:
                conn.close()
        return [dict(r) for r in rows]

    def list_dramas(self) -> list[dict[str, Any]]:
        """Drama & Skandal kayıtlarını salt-okunur döndürür."""
        from . import dramas as dramas_svc
        return dramas_svc.list_dramas()

    def list_calendar_events(self, year: int | None = None) -> list[dict[str, Any]]:
        """Takvimdeki çıkış/hatırlatma etkinliklerini döndürür."""
        sql = "SELECT * FROM calendar_events"
        params: list[Any] = []
        if year is not None:
            sql += " WHERE event_date LIKE ?"
            params.append(f"{int(year):04d}-%")
        sql += " ORDER BY event_date ASC, id ASC"
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                rows = conn.execute(sql, params).fetchall()
            finally:
                conn.close()
        return [dict(r) for r in rows]

    def add_calendar_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Takvime yeni bir çıkış/hatırlatma etkinliği ekler."""
        from . import calendar as calendar_svc
        return calendar_svc.create_calendar_event(payload)

    def get_app_settings(self) -> dict[str, Any]:
        """Gizli anahtarlar hariç genel arayüz tercihlerini (dil, yoğunluk, düzen modu vb.) döndürür."""
        prefs = db.load_app_preferences()
        return {
            "app_version": config.APP_VERSION,
            "api_version": PLUGIN_API_VERSION,
            "language": prefs.get("language", "tr"),
            "card_density": prefs.get("card_density", "normal"),
            "font_scale": prefs.get("font_scale", "normal"),
            "layout_mode": prefs.get("layout_mode", "auto"),
            "reduce_motion": bool(prefs.get("reduce_motion", False)),
        }


# -------------------- Security Helpers (Path, CSS, Hash, AST Scanner) --------------------

def _is_within_dir(target: Path, base_dir: Path) -> bool:
    """Path traversal ve kardeş klasör önek çakışmasını (foo vs foo_evil) kesin olarak engeller."""
    try:
        return target.resolve().is_relative_to(base_dir.resolve())
    except Exception:
        return False


def _sanitize_css_block(raw_css: str) -> str:
    """
    Kozmetik CSS bloklarını dış kaynak sızıntısına ve script enjeksiyonuna karşı temizler:
      - </style, @import, expression(), javascript: kaldırılır
      - Harici http(s):// veya // url(...) çağrıları engellenir (yerel /api/plugins/ ve güvenli data:image kalır)
    """
    text = str(raw_css or "").strip()[:60000]
    if not text:
        return ""
    text = re.sub(r"</\s*style", "", text, flags=re.IGNORECASE)
    text = re.sub(r"@import\b[^;]*;?", "/* blocked @import */", text, flags=re.IGNORECASE)
    text = re.sub(r"expression\s*\(", "/* blocked */(", text, flags=re.IGNORECASE)
    text = re.sub(r"javascript\s*:", "blocked:", text, flags=re.IGNORECASE)

    def _filter_url(m: re.Match[str]) -> str:
        inner = m.group(1).strip().strip("'\"").strip()
        low = inner.lower()
        if low.startswith(("http://", "https://", "//")):
            return "url(/* blocked-external */)"
        if low.startswith("data:image/svg") and ("<script" in low or "onload" in low or "javascript:" in low):
            return "url(/* blocked-svg-script */)"
        return m.group(0)

    text = re.sub(r"url\s*\(([^)]{1,600})\)", _filter_url, text, flags=re.IGNORECASE)
    return text


def compute_plugin_code_hash(meta: dict[str, Any]) -> str:
    """Eklentinin çalıştırılabilir dosyalarının (plugin.json, .py, .js) deterministik SHA-256 parmak izini üretir."""
    h = hashlib.sha256()
    if meta.get("is_single_file"):
        mp = Path(meta["manifest_path"])
        if mp.is_file():
            h.update(b"manifest:")
            h.update(mp.read_bytes())
        return h.hexdigest()

    pdir = Path(meta["plugin_dir"]).resolve()
    if not pdir.is_dir():
        return ""
    code_files: list[Path] = []
    for p in sorted(pdir.rglob("*"), key=lambda x: x.relative_to(pdir).as_posix().lower()):
        if not p.is_file():
            continue
        rel = p.relative_to(pdir).as_posix()
        if "__pycache__" in p.parts:
            continue
        if rel == "plugin.json" or p.suffix.lower() in (".py", ".js"):
            code_files.append(p)
    for fp in code_files:
        rel = fp.relative_to(pdir).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(fp.read_bytes())
        h.update(b"\x00")
    return h.hexdigest()


def _attr_chain(node: ast.AST) -> str:
    parts: list[str] = []
    cur: ast.AST | None = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    parts.reverse()
    return ".".join(parts)


def scan_plugin_security(meta: dict[str, Any], include_code: bool = False) -> dict[str, Any]:
    """
    Python (ve isteğe bağlı ui.js) eklentileri için statik AST güvenlik analizi ve SHA-256 raporu üretir.
    Kozmetik eklentiler için düşük risk / salt-görsel raporu döndürür.
    """
    code_hash = compute_plugin_code_hash(meta)
    ptype = meta.get("type", "cosmetic")
    if ptype != "python":
        return {
            "risk_level": "safe",
            "code_hash": code_hash,
            "findings": [],
            "files": [Path(meta["manifest_path"]).name],
            "code_previews": {},
            "summary": "Sadece görsel tema/stil verisi içerir; Python veya JavaScript kodu çalıştırmaz.",
        }

    pdir = Path(meta["plugin_dir"]).resolve()
    findings: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, int]] = set()
    files_list: list[str] = []
    code_previews: dict[str, str] = {}

    def _add(level: str, symbol: str, reason: str, rel_file: str, line: int = 0) -> None:
        k = (rel_file, symbol, line)
        if k in seen_keys:
            return
        seen_keys.add(k)
        findings.append({"level": level, "symbol": symbol, "reason": reason, "file": rel_file, "line": line})

    if pdir.is_dir():
        for fp in sorted(pdir.rglob("*"), key=lambda x: x.relative_to(pdir).as_posix().lower()):
            if not fp.is_file() or "__pycache__" in fp.parts:
                continue
            rel = fp.relative_to(pdir).as_posix()
            files_list.append(rel)
            ext = fp.suffix.lower()

            if ext in FORBIDDEN_ZIP_EXTS:
                _add("high", ext, f"Yasaklı ikili/çalıştırılabilir dosya tespit edildi: {rel}", rel, 0)
                continue

            if ext == ".py":
                src = fp.read_text(encoding="utf-8", errors="replace")
                if include_code:
                    code_previews[rel] = src[:16000]
                try:
                    tree = ast.parse(src, filename=rel)
                except SyntaxError as exc:
                    _add("high", "SyntaxError", f"Python sözdizimi hatası (incelenemiyor): {exc.msg}", rel, int(exc.lineno or 0))
                    continue

                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            top = alias.name.split(".")[0]
                            if top in _HIGH_RISK_IMPORTS:
                                _add("high", f"import {alias.name}", _HIGH_RISK_IMPORTS[top], rel, getattr(node, "lineno", 0))
                            elif top in _MEDIUM_RISK_IMPORTS:
                                _add("medium", f"import {alias.name}", _MEDIUM_RISK_IMPORTS[top], rel, getattr(node, "lineno", 0))
                    elif isinstance(node, ast.ImportFrom):
                        mod_root = (node.module or "").split(".")[0]
                        if mod_root in _HIGH_RISK_IMPORTS:
                            _add("high", f"from {node.module}", _HIGH_RISK_IMPORTS[mod_root], rel, getattr(node, "lineno", 0))
                        elif mod_root in _MEDIUM_RISK_IMPORTS:
                            _add("medium", f"from {node.module}", _MEDIUM_RISK_IMPORTS[mod_root], rel, getattr(node, "lineno", 0))
                    elif isinstance(node, ast.Call):
                        chain = _attr_chain(node.func)
                        if chain in _HIGH_RISK_CALLS:
                            _add("high", chain, _HIGH_RISK_CALLS[chain], rel, getattr(node, "lineno", 0))
                        elif chain in _MEDIUM_RISK_CALLS:
                            _add("medium", chain, _MEDIUM_RISK_CALLS[chain], rel, getattr(node, "lineno", 0))
                        elif chain.endswith((".write_text", ".write_bytes", ".unlink", ".rmdir")):
                            _add("medium", chain, "Diskte dosya yazma/silme işlemi yapıyor", rel, getattr(node, "lineno", 0))
                    elif isinstance(node, ast.Attribute):
                        chain = _attr_chain(node)
                        if chain == "os.environ":
                            _add("medium", "os.environ", _MEDIUM_RISK_CALLS["os.environ"], rel, getattr(node, "lineno", 0))

            elif ext == ".js":
                src = fp.read_text(encoding="utf-8", errors="replace")
                if include_code:
                    code_previews[rel] = src[:12000]
                for pat, lvl, desc in _JS_RISK_PATTERNS:
                    for m in re.finditer(pat, src):
                        line_no = src[: m.start()].count("\n") + 1
                        _add(lvl, m.group(0).strip()[:40], desc, rel, line_no)

    findings.sort(key=lambda f: (0 if f["level"] == "high" else (1 if f["level"] == "medium" else 2), f["file"], f["line"]))
    if any(f["level"] == "high" for f in findings):
        risk_level = "high"
        summary = "Yüksek riskli sistem/komut API çağrıları tespit edildi. Yalnızca kaynağını bizzat bildiğin ve güvendiğin eklentileri aç!"
    elif any(f["level"] == "medium" for f in findings):
        risk_level = "medium"
        summary = "Dosya veya ağ erişimi kullanan Python kodu içeriyor. Etkinleştirmeden önce kod önizlemesini incele."
    else:
        risk_level = "low"
        summary = "Şüpheli sistem veya ağ çağrısı tespit edilmedi (standart eklenti SDK kullanımı). Yine de yalnızca güvendiğin kaynaklardan yükle."

    return {
        "risk_level": risk_level,
        "code_hash": code_hash,
        "findings": findings[:40],
        "files": files_list[:60],
        "code_previews": code_previews,
        "summary": summary,
    }


# -------------------- State & Config Persistence --------------------

def load_plugins_state() -> dict[str, Any]:
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute("SELECT value_json FROM settings WHERE setting_key = 'plugins_state'").fetchone()
        finally:
            conn.close()
    if not row:
        return {"enabled": [], "trusted_python": [], "trusted_hashes": {}, "safe_mode": False}
    try:
        raw = json.loads(row["value_json"])
        enabled = [str(x).strip() for x in (raw.get("enabled") or []) if isinstance(x, str) and x.strip()]
        trusted = [str(x).strip() for x in (raw.get("trusted_python") or []) if isinstance(x, str) and x.strip()]
        raw_hashes = raw.get("trusted_hashes") if isinstance(raw.get("trusted_hashes"), dict) else {}
        trusted_hashes = {
            str(k).strip(): str(v).strip()
            for k, v in raw_hashes.items()
            if isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
        }
        return {
            "enabled": list(dict.fromkeys(enabled)),
            "trusted_python": list(dict.fromkeys(trusted)),
            "trusted_hashes": trusted_hashes,
            "safe_mode": bool(raw.get("safe_mode", False)),
        }
    except Exception:
        return {"enabled": [], "trusted_python": [], "trusted_hashes": {}, "safe_mode": False}


def save_plugins_state(state_obj: dict[str, Any]) -> dict[str, Any]:
    prev = load_plugins_state()
    raw_hashes = state_obj.get("trusted_hashes") if "trusted_hashes" in state_obj else prev.get("trusted_hashes", {})
    clean_hashes = {
        str(k).strip(): str(v).strip()
        for k, v in (raw_hashes.items() if isinstance(raw_hashes, dict) else [])
        if str(k).strip() and str(v).strip()
    }
    clean = {
        "enabled": list(dict.fromkeys(str(x).strip() for x in (state_obj.get("enabled") or []) if str(x).strip())),
        "trusted_python": list(dict.fromkeys(str(x).strip() for x in (state_obj.get("trusted_python") or []) if str(x).strip())),
        "trusted_hashes": clean_hashes,
        "safe_mode": bool(state_obj.get("safe_mode", prev.get("safe_mode", False))),
    }
    ts = db.now_iso()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            conn.execute(
                """
                INSERT INTO settings (setting_key, value_json, updated_at)
                VALUES ('plugins_state', ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (json.dumps(clean, ensure_ascii=False), ts),
            )
            conn.commit()
        finally:
            conn.close()
    return clean


def _is_python_plugin_trusted(meta: dict[str, Any], st: dict[str, Any]) -> tuple[bool, bool]:
    """
    Returns (is_trusted, tampered):
      - is_trusted=True only if pid is in trusted_python AND its SHA-256 code hash matches pinned hash.
      - tampered=True if pid was previously trusted with a DIFFERENT hash (code changed after approval!).
    """
    pid = meta["id"]
    if pid not in set(st.get("trusted_python") or []):
        return False, False
    pinned = (st.get("trusted_hashes") or {}).get(pid, "")
    cur_hash = compute_plugin_code_hash(meta)
    if pinned and cur_hash != pinned:
        return False, True
    # Legacy upgrade: if trusted before hash pinning existed, pin hash on builtin or require re-trust on user
    if not pinned:
        if meta.get("source") == "builtin":
            return True, False
        return False, True
    return True, False


def load_plugin_config(plugin_id: str) -> dict[str, Any]:
    key = f"plugin_cfg:{plugin_id}"
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute("SELECT value_json FROM settings WHERE setting_key = ?", (key,)).fetchone()
        finally:
            conn.close()
    if not row:
        return {}
    try:
        parsed = json.loads(row["value_json"])
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def save_plugin_config(plugin_id: str, data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Eklenti yapılandırması geçerli bir JSON nesnesi olmalıdır.")
    clean = json.loads(json.dumps(data, ensure_ascii=False))
    key = f"plugin_cfg:{plugin_id}"
    ts = db.now_iso()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            conn.execute(
                """
                INSERT INTO settings (setting_key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(clean, ensure_ascii=False), ts),
            )
            conn.commit()
        finally:
            conn.close()
    return clean


# -------------------- Manifest Sanitization & Discovery --------------------

def _sanitize_css_value(raw: Any) -> str:
    s = str(raw or "").strip()[:160]
    if not s or any(bad in s for bad in ("{", "}", ";", "<", ">", "javascript:", "expression(")):
        return ""
    return s


def _sanitize_cosmetic_payload(raw_manifest: dict[str, Any], plugin_id: str, plugin_dir: Path) -> dict[str, Any]:
    theme_raw = raw_manifest.get("theme") if isinstance(raw_manifest.get("theme"), dict) else {}
    vars_in = theme_raw.get("variables") if isinstance(theme_raw.get("variables"), dict) else {}
    clean_vars: dict[str, str] = {}
    for k, v in vars_in.items():
        ks = str(k or "").strip().lower()
        if not VALID_CSS_VAR_RE.match(ks):
            continue
        vs = _sanitize_css_value(v)
        if vs:
            clean_vars[ks] = vs

    font_family = _sanitize_css_value(theme_raw.get("font_family") or "")
    bg_gradient = _sanitize_css_value(theme_raw.get("background_gradient") or "")
    raw_cs = str(theme_raw.get("color_scheme") or raw_manifest.get("color_scheme") or "").strip().lower()
    color_scheme = raw_cs if raw_cs in ("light", "dark") else ""
    wp_raw = str(theme_raw.get("wallpaper_url") or "").strip()[:600]
    wallpaper_url = ""
    if wp_raw:
        if wp_raw.startswith(("http://", "https://", "/api/")):
            wallpaper_url = wp_raw
        elif not wp_raw.startswith(("/", "\\")) and ".." not in wp_raw:
            candidate = (plugin_dir / wp_raw).resolve()
            if _is_within_dir(candidate, plugin_dir) and candidate.is_file():
                wallpaper_url = f"/api/plugins/{plugin_id}/assets/{wp_raw.replace(chr(92), '/')}"

    try:
        wp_opacity = max(0.0, min(1.0, float(theme_raw.get("wallpaper_opacity", 0.22))))
    except (TypeError, ValueError):
        wp_opacity = 0.22

    # Category icon/color cosmetic overrides
    cats_raw = raw_manifest.get("categories") if isinstance(raw_manifest.get("categories"), dict) else {}
    clean_cats: dict[str, dict[str, str]] = {}
    for cat_key, cval in cats_raw.items():
        ck = str(cat_key or "").strip().lower()
        if ck not in config.VALID_CATEGORIES or not isinstance(cval, dict):
            continue
        item: dict[str, str] = {}
        if cval.get("icon"):
            item["icon"] = str(cval["icon"]).strip()[:32]
        if cval.get("color"):
            col = _sanitize_css_value(cval["color"])
            if col:
                item["color"] = col
        if item:
            clean_cats[ck] = item

    # Presets: extra award templates, tier presets, search engines
    presets_raw = raw_manifest.get("presets") if isinstance(raw_manifest.get("presets"), dict) else {}
    award_templates: dict[str, dict[str, Any]] = {}
    raw_awards = presets_raw.get("award_templates") if isinstance(presets_raw.get("award_templates"), dict) else {}
    for tpl_key, tpl_val in list(raw_awards.items())[:8]:
        tk = re.sub(r"[^a-z0-9_-]", "", str(tpl_key or "").lower())[:32]
        if not tk or not isinstance(tpl_val, dict):
            continue
        t_items = []
        for a in (tpl_val.get("items") or [])[:16]:
            if isinstance(a, dict) and str(a.get("title") or "").strip():
                t_items.append({"icon": _sanitize_icon_field(a.get("icon"), "military_tech"), "title": str(a["title"]).strip()[:80]})
        if t_items:
            award_templates[f"{plugin_id}:{tk}"] = {
                "label": str(tpl_val.get("label") or tk).strip()[:60],
                "items": t_items,
            }

    search_engines: dict[str, list[dict[str, str]]] = {}
    raw_se = presets_raw.get("search_engines") if isinstance(presets_raw.get("search_engines"), dict) else {}
    for cat_k, engs in raw_se.items():
        ck = str(cat_k or "").strip().lower()
        if ck not in config.VALID_CATEGORIES or not isinstance(engs, list):
            continue
        clean_list: list[dict[str, str]] = []
        for idx, eng in enumerate(engs[:6]):
            if not isinstance(eng, dict):
                continue
            name = str(eng.get("name") or "").strip()[:50]
            url = str(eng.get("url") or "").strip()[:400]
            if name and url.startswith(("http://", "https://")) and "%s" in url:
                clean_list.append({"id": f"pl_{plugin_id}_{ck}_{idx}", "name": name, "url": url})
        if clean_list:
            search_engines[ck] = clean_list

    raw_css = str(raw_manifest.get("custom_css") or "").strip()[:60000]
    safe_css = _sanitize_css_block(raw_css)

    preview_colors = []
    if isinstance(raw_manifest.get("preview_colors"), list):
        preview_colors = [_sanitize_css_value(c) for c in raw_manifest["preview_colors"][:6] if _sanitize_css_value(c)]
    if not preview_colors:
        for vk in ("--bg-base", "--bg-card", "--accent", "--accent-2"):
            if clean_vars.get(vk):
                preview_colors.append(clean_vars[vk])

    # Optional Theme Icon Pack (maps Material Symbols names -> plugin SVG/PNG assets)
    ip_raw = raw_manifest.get("icon_pack") if isinstance(raw_manifest.get("icon_pack"), dict) else {}
    ip_icons_raw = ip_raw.get("icons") if isinstance(ip_raw.get("icons"), dict) else {}
    clean_icon_pack_icons: dict[str, str] = {}
    for ikey, ipath in list(ip_icons_raw.items())[:250]:
        ik = str(ikey or "").strip().lower()
        if not re.match(r"^[a-z][a-z0-9_]{0,40}$", ik):
            continue
        pstr = str(ipath or "").strip().replace("\\", "/")[:300]
        if not pstr or pstr.startswith("/") or ".." in pstr:
            continue
        ext = Path(pstr).suffix.lower()
        if ext not in (".svg", ".png", ".webp"):
            continue
        cand = (plugin_dir / pstr).resolve()
        if _is_within_dir(cand, plugin_dir) and cand.is_file():
            clean_icon_pack_icons[ik] = f"/api/plugins/{plugin_id}/assets/{pstr}"
    icon_pack = {
        "pixelated": bool(ip_raw.get("pixelated", False)),
        "icons": clean_icon_pack_icons,
    }

    exclusive_theme = bool(raw_manifest.get("exclusive_theme", bool(clean_vars)))

    return {
        "exclusive_theme": exclusive_theme,
        "preview_colors": preview_colors,
        "theme": {
            "variables": clean_vars,
            "font_family": font_family,
            "background_gradient": bg_gradient,
            "color_scheme": color_scheme,
            "wallpaper_url": wallpaper_url,
            "wallpaper_opacity": wp_opacity,
        },
        "categories": clean_cats,
        "icon_pack": icon_pack,
        "presets": {
            "award_templates": award_templates,
            "search_engines": search_engines,
        },
        "custom_css": safe_css,
    }


def _parse_manifest_file(manifest_path: Path, source: str, is_single_file: bool) -> dict[str, Any] | None:
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None

    pid = str(raw.get("id") or manifest_path.stem).strip().lower()
    if not VALID_PLUGIN_ID_RE.match(pid) or pid in RESERVED_IDS:
        return None

    ptype = str(raw.get("type") or "cosmetic").strip().lower()
    if ptype == "theme":
        ptype = "cosmetic"
    if ptype not in ("cosmetic", "python"):
        return None

    plugin_dir = manifest_path.parent
    entry_py = ""
    ui_js = ""
    style_css = ""
    css_files: list[str] = []

    if not is_single_file:
        if ptype == "python":
            ep = str(raw.get("entry") or "main.py").strip()
            if ep and ".." not in ep and _is_within_dir(plugin_dir / ep, plugin_dir) and (plugin_dir / ep).is_file():
                entry_py = ep
            # SECURITY: Only Python plugins may attach executable frontend ui.js scripts (cosmetic themes NEVER run JS!)
            fe = str(raw.get("frontend_entry") or "").strip()
            if fe and ".." not in fe and fe.lower().endswith(".js") and _is_within_dir(plugin_dir / fe, plugin_dir) and (plugin_dir / fe).is_file():
                ui_js = fe
            elif (plugin_dir / "ui.js").is_file():
                ui_js = "ui.js"

        sc = str(raw.get("style") or "").strip()
        if sc and ".." not in sc and sc.lower().endswith(".css") and _is_within_dir(plugin_dir / sc, plugin_dir) and (plugin_dir / sc).is_file():
            style_css = sc
        elif (plugin_dir / "style.css").is_file():
            style_css = "style.css"

        raw_css_files = raw.get("css_files") if isinstance(raw.get("css_files"), list) else []
        for cf in raw_css_files[:8]:
            cf_str = str(cf or "").strip().replace("\\", "/").lstrip("/")
            if not cf_str or ".." in cf_str or not cf_str.lower().endswith(".css"):
                continue
            cand = (plugin_dir / cf_str).resolve()
            if _is_within_dir(cand, plugin_dir) and cand.is_file() and cf_str not in css_files:
                css_files.append(cf_str)
        if style_css and style_css not in css_files:
            css_files.insert(0, style_css)

    cfg_schema = []
    if isinstance(raw.get("config_schema"), list):
        for field_def in raw["config_schema"][:20]:
            if not isinstance(field_def, dict):
                continue
            fk = str(field_def.get("key") or "").strip()[:48]
            if not fk:
                continue
            ft = str(field_def.get("type") or "text").strip().lower()
            if ft not in ("text", "password", "number", "boolean", "select"):
                ft = "text"
            cfg_schema.append(
                {
                    "key": fk,
                    "label": str(field_def.get("label") or fk).strip()[:80],
                    "type": ft,
                    "default": field_def.get("default", False if ft == "boolean" else (0 if ft == "number" else "")),
                    "description": str(field_def.get("description") or "").strip()[:160],
                    "options": field_def.get("options") if isinstance(field_def.get("options"), list) else [],
                }
            )

    cosmetic = _sanitize_cosmetic_payload(raw, pid, plugin_dir) if ptype == "cosmetic" else None
    min_app_version = str(raw.get("min_app_version") or "").strip()[:24]
    compat_warning = _check_min_app_version(min_app_version)
    has_assets = False
    if not is_single_file and plugin_dir.is_dir():
        has_assets = (plugin_dir / "assets").is_dir() or bool(
            cosmetic and ((cosmetic.get("icon_pack") or {}).get("icons"))
        )

    return {
        "id": pid,
        "name": str(raw.get("name") or pid).strip()[:80],
        "version": str(raw.get("version") or "1.0.0").strip()[:24],
        "min_app_version": min_app_version,
        "compat_warning": compat_warning,
        "author": str(raw.get("author") or "Topluluk").strip()[:60],
        "description": str(raw.get("description") or "").strip()[:260],
        "icon": _sanitize_icon_field(raw.get("icon"), "palette" if ptype == "cosmetic" else "code_blocks"),
        "type": ptype,
        "source": source,
        "is_single_file": is_single_file,
        "has_assets": has_assets,
        "manifest_path": str(manifest_path),
        "plugin_dir": str(plugin_dir),
        "entry_py": entry_py,
        "ui_js": ui_js,
        "style_css": style_css,
        "css_files": css_files,
        "showcase": bool(raw.get("showcase", False)),
        "config_schema": cfg_schema,
        "cosmetic": cosmetic,
    }


def discover_plugins() -> dict[str, dict[str, Any]]:
    """Hem dahili (plugins/) hem kullanıcı (data/plugins/) eklentilerini tarar."""
    found: dict[str, dict[str, Any]] = {}
    roots = [
        ("builtin", config.PLUGINS_BUILTIN_DIR),
        ("user", config.PLUGINS_USER_DIR),
    ]
    for source, root in roots:
        if not root.exists():
            continue
        for item in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if item.name.startswith("_") or item.name.startswith("."):
                continue
            if item.is_file() and item.suffix.lower() == ".json":
                meta = _parse_manifest_file(item, source=source, is_single_file=True)
                if meta:
                    found[meta["id"]] = meta
            elif item.is_dir():
                mf = item / "plugin.json"
                if mf.is_file():
                    meta = _parse_manifest_file(mf, source=source, is_single_file=False)
                    if meta:
                        found[meta["id"]] = meta
    return found


# -------------------- Python Runtime Loading & Unloading --------------------

def _unload_python_plugin_locked(plugin_id: str) -> None:
    rt = _LOADED_PY.pop(plugin_id, None)
    if rt is None:
        return
    try:
        fn = getattr(rt.module, "on_unload", None)
        if callable(fn):
            fn(rt.ctx)
    except Exception as exc:
        _append_log(plugin_id, f"on_unload hatası: {exc}")
    sys.modules.pop(rt.module_name, None)


def _load_python_plugin_locked(meta: dict[str, Any]) -> bool:
    pid = meta["id"]
    _unload_python_plugin_locked(pid)
    _PLUGIN_ERRORS.pop(pid, None)

    entry_rel = str(meta.get("entry_py") or "").strip()
    if not entry_rel:
        _PLUGIN_ERRORS[pid] = "Python giriş dosyası (main.py) bulunamadı."
        return False

    plugin_dir = Path(meta["plugin_dir"])
    entry_path = (plugin_dir / entry_rel).resolve()
    if not _is_within_dir(entry_path, plugin_dir) or not entry_path.is_file():
        _PLUGIN_ERRORS[pid] = f"Geçersiz Python giriş dosyası: {entry_rel}"
        return False

    mod_name = f"medya_plugin_{re.sub(r'[^a-z0-9_]', '_', pid)}"
    try:
        spec = importlib.util.spec_from_file_location(mod_name, str(entry_path))
        if spec is None or spec.loader is None:
            raise RuntimeError("Python modül spec oluşturulamadı.")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)

        # Varsayılan config_schema değerlerini ilk yüklemede hazırla
        if meta.get("config_schema"):
            cur_cfg = load_plugin_config(pid)
            changed = False
            for fdef in meta["config_schema"]:
                if fdef["key"] not in cur_cfg:
                    cur_cfg[fdef["key"]] = fdef["default"]
                    changed = True
            if changed:
                save_plugin_config(pid, cur_cfg)

        rt = _LoadedPythonRuntime(plugin_id=pid, module_name=mod_name, module=mod, ctx=None)  # type: ignore[arg-type]
        ctx = PluginContext(pid, plugin_dir, rt)
        rt.ctx = ctx

        setup_fn = getattr(mod, "on_load", None) or getattr(mod, "setup", None)
        if callable(setup_fn):
            setup_fn(ctx)

        _LOADED_PY[pid] = rt
        _append_log(pid, f"Yüklendi (v{meta['version']})")
        app_logger.info("plugins", f"Python eklentisi yüklendi: {pid} v{meta['version']}")
        return True
    except Exception as exc:
        sys.modules.pop(mod_name, None)
        tb = traceback.format_exc(limit=3).strip()
        _PLUGIN_ERRORS[pid] = f"{exc}\n{tb}"
        _append_log(pid, f"Yükleme hatası: {exc}")
        app_logger.error("plugins", f"Python eklentisi yüklenemedi ({pid}): {exc}", detail=tb)
        return False


def load_enabled_plugins() -> dict[str, Any]:
    """Uygulama açılışında veya yenilemede etkin (ve SHA-256 doğrulamalı) eklentileri yükler."""
    with _PLUGIN_LOCK:
        discovered = discover_plugins()
        st = load_plugins_state()
        enabled_set = set(st["enabled"])
        safe_mode = bool(st.get("safe_mode"))
        trusted_hashes = dict(st.get("trusted_hashes") or {})
        hashes_dirty = False

        # Güvenli mod açıksa veya kaldırılmış/kapatılmış/değiştirilmiş Python eklentilerini boşalt
        for loaded_id in list(_LOADED_PY.keys()):
            meta = discovered.get(loaded_id)
            if safe_mode or not meta or loaded_id not in enabled_set:
                _unload_python_plugin_locked(loaded_id)
                continue
            ok_trust, _ = _is_python_plugin_trusted(meta, st)
            if not ok_trust:
                _unload_python_plugin_locked(loaded_id)

        loaded_count = 0
        for pid, meta in discovered.items():
            if pid not in enabled_set:
                _PLUGIN_ERRORS.pop(pid, None)
                continue
            if meta["type"] == "python":
                if safe_mode:
                    _PLUGIN_ERRORS[pid] = "🔒 Güvenli Mod aktif: Python eklentileri geçici olarak kilitlendi."
                    continue
                ok_trust, tampered = _is_python_plugin_trusted(meta, st)
                if not ok_trust:
                    if tampered:
                        _PLUGIN_ERRORS[pid] = (
                            "⚠️ Güvenlik kilidi: Bu eklentinin kod dosyaları son onayından sonra değişmiş! "
                            "Yeniden inceleyip onaylayana kadar çalıştırılmayacak."
                        )
                        app_logger.warning("plugins", f"SHA-256 uyuşmazlığı: {pid} otomatik kilitlendi!")
                    continue
                if not trusted_hashes.get(pid):
                    trusted_hashes[pid] = compute_plugin_code_hash(meta)
                    hashes_dirty = True
                if _load_python_plugin_locked(meta):
                    loaded_count += 1
        if hashes_dirty:
            save_plugins_state({**st, "trusted_hashes": trusted_hashes})
        return {"ok": True, "discovered": len(discovered), "loaded_python": loaded_count, "safe_mode": safe_mode}


def set_plugins_safe_mode(safe_mode: bool) -> dict[str, Any]:
    """Güvenli Mod: Açıldığında tüm Python eklentilerini anında bellekten boşaltıp kilitler."""
    flag = bool(safe_mode)
    with _PLUGIN_LOCK:
        st = load_plugins_state()
        save_plugins_state({**st, "safe_mode": flag})
        load_enabled_plugins()
        app_logger.info("plugins", f"Eklenti Güvenli Modu: {'AÇIK (Python kilitli)' if flag else 'KAPALI'}")
        return {"ok": True, "safe_mode": flag, "bundle": get_active_frontend_bundle()}


def inspect_plugin_security(plugin_id: str) -> dict[str, Any]:
    """Bir eklentinin ayrıntılı AST risk raporunu, SHA-256 parmak izini ve kod önizlemesini döndürür."""
    pid = str(plugin_id or "").strip().lower()
    with _PLUGIN_LOCK:
        discovered = discover_plugins()
        meta = discovered.get(pid)
        if not meta:
            raise FileNotFoundError(f"Eklenti bulunamadı: {pid}")
        st = load_plugins_state()
        is_trusted, tampered = (True, False) if meta["type"] != "python" else _is_python_plugin_trusted(meta, st)
        report = scan_plugin_security(meta, include_code=True)
        return {
            "ok": True,
            "plugin": {
                "id": meta["id"],
                "name": meta["name"],
                "version": meta["version"],
                "author": meta["author"],
                "type": meta["type"],
                "source": meta["source"],
                "enabled": pid in set(st["enabled"]),
                "trusted": is_trusted,
                "tampered": tampered,
                "pinned_hash": (st.get("trusted_hashes") or {}).get(pid, ""),
            },
            "safe_mode": bool(st.get("safe_mode")),
            "security": report,
        }


def unload_all_plugins() -> None:
    with _PLUGIN_LOCK:
        for pid in list(_LOADED_PY.keys()):
            _unload_python_plugin_locked(pid)


# -------------------- Hook Dispatch & Custom Routes --------------------

def emit_hook(event_name: str, *args: Any) -> None:
    """Aktif Python eklentilerinin kayıtlı olay kancalarını hata izolasyonuyla çalıştırır."""
    ev = str(event_name or "").strip().lower()
    with _PLUGIN_LOCK:
        targets = [
            (rt.plugin_id, fn, rt.ctx)
            for rt in _LOADED_PY.values()
            for fn in rt.hooks.get(ev, [])
        ]
    for pid, fn, ctx in targets:
        try:
            fn(*args, ctx)
        except Exception as exc:
            _PLUGIN_ERRORS[pid] = f"Kanca hatası ({ev}): {exc}"
            _append_log(pid, f"Kanca hatası ({ev}): {exc}")
            app_logger.error("plugins", f"Eklenti kanca hatası ({pid} / {ev}): {exc}")


def apply_search_hook(category: str, query: str, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """search_results kancasını çalıştırır; eklenti yeni sonuçlar ekleyebilir veya listeyi zenginleştirebilir."""
    cur = list(results)
    with _PLUGIN_LOCK:
        targets = [
            (rt.plugin_id, fn, rt.ctx)
            for rt in _LOADED_PY.values()
            for fn in rt.hooks.get("search_results", [])
        ]
    for pid, fn, ctx in targets:
        try:
            out = fn(category, query, cur, ctx)
            if isinstance(out, list):
                cur = out
        except Exception as exc:
            _PLUGIN_ERRORS[pid] = f"Arama kancası hatası: {exc}"
            _append_log(pid, f"Arama kancası hatası: {exc}")
    return cur


def apply_entry_before_save_hook(payload: dict[str, Any], is_create: bool = True) -> dict[str, Any]:
    """entry_before_save kancasını çalıştırır; eklenti kayıt kaydedilmeden önce alanları zenginleştirebilir."""
    cur = dict(payload)
    with _PLUGIN_LOCK:
        targets = [
            (rt.plugin_id, fn, rt.ctx)
            for rt in _LOADED_PY.values()
            for fn in rt.hooks.get("entry_before_save", [])
        ]
    for pid, fn, ctx in targets:
        try:
            out = fn(dict(cur), bool(is_create), ctx)
            if isinstance(out, dict):
                cur = out
        except Exception as exc:
            _PLUGIN_ERRORS[pid] = f"Kayıt öncesi kanca hatası: {exc}"
            _append_log(pid, f"Kayıt öncesi kanca hatası: {exc}")
            app_logger.error("plugins", f"entry_before_save hatası ({pid}): {exc}")
    return cur


def dispatch_plugin_route(
    plugin_id: str,
    method: str,
    subpath: str,
    query_params: dict[str, list[str]],
    body: dict[str, Any] | None,
) -> tuple[int, dict[str, Any]]:
    pid = str(plugin_id or "").strip().lower()
    m = str(method or "GET").strip().upper()
    clean_sub = "/" + str(subpath or "").strip().lstrip("/")
    with _PLUGIN_LOCK:
        rt = _LOADED_PY.get(pid)
        if rt is None:
            raise FileNotFoundError("Eklenti aktif veya yüklü değil.")
        handler = rt.routes.get((m, clean_sub))
        if handler is None:
            raise FileNotFoundError(f"Eklenti uç noktası bulunamadı: {m} {clean_sub}")
        ctx = rt.ctx
    try:
        res = handler(query_params, body if isinstance(body, dict) else {}, ctx)
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[0], int) and isinstance(res[1], dict):
            return res[0], res[1]
        if isinstance(res, dict):
            return 200, res
        return 200, {"ok": True, "result": res}
    except ValueError as exc:
        return 400, {"error": str(exc)}
    except Exception as exc:
        _PLUGIN_ERRORS[pid] = f"Route hatası ({m} {clean_sub}): {exc}"
        _append_log(pid, f"Route hatası ({m} {clean_sub}): {exc}")
        app_logger.error("plugins", f"Eklenti route hatası ({pid} {m} {clean_sub}): {exc}")
        return 500, {"error": f"Eklenti hatası: {exc}"}


# -------------------- Management APIs (List, Toggle, Install, Create, Delete, Bundle) --------------------

def set_plugin_enabled(plugin_id: str, enabled: bool, trust: bool = False) -> dict[str, Any]:
    pid = str(plugin_id or "").strip().lower()
    with _PLUGIN_LOCK:
        discovered = discover_plugins()
        meta = discovered.get(pid)
        if not meta:
            raise FileNotFoundError(f"Eklenti bulunamadı: {pid}")

        st = load_plugins_state()
        enabled_list = list(st["enabled"])
        trusted_list = list(st["trusted_python"])
        trusted_hashes = dict(st.get("trusted_hashes") or {})
        safe_mode = bool(st.get("safe_mode"))

        if enabled:
            if meta["type"] == "python":
                if safe_mode:
                    raise ValueError(
                        "Güvenli Mod açıkken Python eklentileri etkinleştirilemez. Önce Güvenli Mod'u kapatmalısın."
                    )
                ok_trust, tampered = _is_python_plugin_trusted(meta, st)
                if not ok_trust:
                    if not trust:
                        if tampered:
                            raise ValueError(
                                "Bu Python eklentisinin kod dosyaları son onayından sonra değişmiş! Güvenlik incelemesi yapıp yeniden onaylamalısın."
                            )
                        raise ValueError(
                            "Python eklentileri bilgisayarında kod çalıştırır. Etkinleştirmek için güvenlik onayını vermelisin."
                        )
                    if pid not in trusted_list:
                        trusted_list.append(pid)
                    trusted_hashes[pid] = compute_plugin_code_hash(meta)
                elif not trusted_hashes.get(pid):
                    trusted_hashes[pid] = compute_plugin_code_hash(meta)
            elif meta["type"] == "cosmetic" and (meta.get("cosmetic") or {}).get("exclusive_theme"):
                # Yeni bir tam renk teması açılınca diğer tam renk temalarını kapat (temiz geçiş!)
                enabled_list = [
                    other_id
                    for other_id in enabled_list
                    if other_id == pid
                    or discovered.get(other_id, {}).get("type") != "cosmetic"
                    or not (discovered.get(other_id, {}).get("cosmetic") or {}).get("exclusive_theme")
                ]

            if pid not in enabled_list:
                enabled_list.append(pid)
            save_plugins_state({
                "enabled": enabled_list,
                "trusted_python": trusted_list,
                "trusted_hashes": trusted_hashes,
                "safe_mode": safe_mode,
            })

            if meta["type"] == "python":
                ok = _load_python_plugin_locked(meta)
                if not ok:
                    return {
                        "ok": False,
                        "plugin_id": pid,
                        "enabled": True,
                        "error": _PLUGIN_ERRORS.get(pid, "Eklenti yüklenemedi."),
                        "bundle": get_active_frontend_bundle(),
                    }
        else:
            enabled_list = [x for x in enabled_list if x != pid]
            save_plugins_state({
                "enabled": enabled_list,
                "trusted_python": trusted_list,
                "trusted_hashes": trusted_hashes,
                "safe_mode": safe_mode,
            })
            _PLUGIN_ERRORS.pop(pid, None)
            if meta["type"] == "python":
                _unload_python_plugin_locked(pid)

        return {
            "ok": True,
            "plugin_id": pid,
            "enabled": bool(enabled),
            "bundle": get_active_frontend_bundle(),
        }


def get_active_frontend_bundle() -> dict[str, Any]:
    """Frontend'in açılışta veya eklenti değişiminde uygulayacağı tüm kozmetik + UI paketini üretir."""
    with _PLUGIN_LOCK:
        discovered = discover_plugins()
        st = load_plugins_state()
        enabled_ids = [pid for pid in st["enabled"] if pid in discovered]
        safe_mode = bool(st.get("safe_mode"))

        merged_vars: dict[str, str] = {}
        font_family = ""
        bg_gradient = ""
        color_scheme = ""
        wallpaper_url = ""
        wallpaper_opacity = 0.22
        merged_cats: dict[str, dict[str, str]] = {}
        merged_icon_pack: dict[str, str] = {}
        icon_pack_pixelated = False
        merged_awards: dict[str, dict[str, Any]] = {}
        merged_search: dict[str, list[dict[str, str]]] = {}
        custom_css_parts: list[str] = []
        active_themes: list[str] = []
        active_theme_ids: list[str] = []
        ui_scripts: list[dict[str, str]] = []
        ui_styles: list[dict[str, str]] = []

        for pid in enabled_ids:
            meta = discovered[pid]
            if meta["type"] == "python":
                if safe_mode or pid not in _LOADED_PY:
                    continue
                ok_trust, _ = _is_python_plugin_trusted(meta, st)
                if not ok_trust:
                    continue

            if meta["type"] == "cosmetic" and meta.get("cosmetic"):
                c = meta["cosmetic"]
                t = c["theme"]
                if t["variables"] or c["custom_css"] or meta.get("css_files"):
                    merged_vars.update(t["variables"])
                    active_themes.append(meta["name"])
                    active_theme_ids.append(pid)
                if t["font_family"]:
                    font_family = t["font_family"]
                if t["background_gradient"]:
                    bg_gradient = t["background_gradient"]
                if t.get("color_scheme"):
                    color_scheme = t["color_scheme"]
                if t["wallpaper_url"]:
                    wallpaper_url = t["wallpaper_url"]
                    wallpaper_opacity = t["wallpaper_opacity"]
                for ck, cv in c["categories"].items():
                    merged_cats.setdefault(ck, {}).update(cv)
                ip = c.get("icon_pack") or {}
                if isinstance(ip.get("icons"), dict) and ip["icons"]:
                    merged_icon_pack.update(ip["icons"])
                    icon_pack_pixelated = bool(ip.get("pixelated", icon_pack_pixelated))
                merged_awards.update(c["presets"]["award_templates"])
                for ck, engs in c["presets"]["search_engines"].items():
                    merged_search.setdefault(ck, []).extend(engs)
                if c["custom_css"]:
                    custom_css_parts.append(f"/* Plugin: {pid} */\n{c['custom_css']}")

            for cf in (meta.get("css_files") or ([meta["style_css"]] if meta.get("style_css") else [])):
                ui_styles.append({"plugin_id": pid, "file": cf, "url": f"/api/plugins/{pid}/assets/{cf}"})
            # SECURITY: Only loaded & trusted Python plugins may execute ui.js!
            if meta["type"] == "python" and meta.get("ui_js") and pid in _LOADED_PY:
                ui_scripts.append({"plugin_id": pid, "url": f"/api/plugins/{pid}/assets/{meta['ui_js']}"})

        return {
            "api_version": PLUGIN_API_VERSION,
            "active_themes": active_themes,
            "active_theme_ids": active_theme_ids,
            "theme": {
                "variables": merged_vars,
                "font_family": font_family,
                "background_gradient": bg_gradient,
                "color_scheme": color_scheme,
                "wallpaper_url": wallpaper_url,
                "wallpaper_opacity": wallpaper_opacity,
            },
            "categories": merged_cats,
            "icon_pack": {
                "pixelated": icon_pack_pixelated,
                "icons": merged_icon_pack,
            },
            "presets": {
                "award_templates": merged_awards,
                "search_engines": merged_search,
            },
            "custom_css": "\n\n".join(custom_css_parts),
            "ui_styles": ui_styles,
            "ui_scripts": ui_scripts,
        }


def list_plugins_payload() -> dict[str, Any]:
    with _PLUGIN_LOCK:
        discovered = discover_plugins()
        st = load_plugins_state()
        enabled_set = set(st["enabled"])
        safe_mode = bool(st.get("safe_mode"))

        out: list[dict[str, Any]] = []
        for pid, meta in discovered.items():
            rt = _LOADED_PY.get(pid)
            cfg = load_plugin_config(pid) if meta.get("config_schema") else {}
            is_trusted, tampered = (True, False) if meta["type"] != "python" else _is_python_plugin_trusted(meta, st)
            sec = scan_plugin_security(meta, include_code=False)
            out.append(
                {
                    "id": pid,
                    "name": meta["name"],
                    "version": meta["version"],
                    "min_app_version": meta.get("min_app_version", ""),
                    "compat_warning": meta.get("compat_warning", ""),
                    "author": meta["author"],
                    "description": meta["description"],
                    "icon": meta["icon"],
                    "type": meta["type"],
                    "source": meta["source"],
                    "is_folder": not bool(meta.get("is_single_file")),
                    "has_assets": bool(meta.get("has_assets")),
                    "enabled": pid in enabled_set,
                    "trusted": is_trusted,
                    "tampered": tampered,
                    "loaded": (rt is not None) if meta["type"] == "python" else (pid in enabled_set),
                    "error": _PLUGIN_ERRORS.get(pid, ""),
                    "logs": list(_PLUGIN_LOGS.get(pid, []))[-15:],
                    "actions": list(rt.actions) if rt else [],
                    "has_ui_js": bool(meta.get("ui_js")),
                    "has_style_css": bool(meta.get("style_css") or meta.get("css_files")),
                    "showcase": bool(meta.get("showcase")),
                    "config_schema": meta.get("config_schema") or [],
                    "config": cfg,
                    "cosmetic": meta.get("cosmetic"),
                    "security": {
                        "risk_level": sec["risk_level"],
                        "code_hash": sec["code_hash"],
                        "findings_count": len(sec["findings"]),
                        "findings": sec["findings"][:10],
                        "summary": sec["summary"],
                    },
                }
            )

        out.sort(key=lambda p: (0 if p["enabled"] else 1, 0 if p.get("showcase") else 1, 0 if p["type"] == "cosmetic" else 1, p["name"].lower()))
        return {
            "ok": True,
            "api_version": PLUGIN_API_VERSION,
            "safe_mode": safe_mode,
            "plugins": out,
            "user_dir": str(config.PLUGINS_USER_DIR),
            "builtin_dir": str(config.PLUGINS_BUILTIN_DIR),
            "bundle": get_active_frontend_bundle(),
        }


def save_cosmetic_plugin(payload: dict[str, Any], enable_after: bool = True) -> dict[str, Any]:
    """Görsel Tema Oluşturucu'dan gelen kozmetik JSON eklentisini data/plugins/ altına kaydeder."""
    if not isinstance(payload, dict):
        raise ValueError("Geçersiz eklenti verisi.")
    name = str(payload.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Tema / eklenti adı boş bırakılamaz.")

    raw_id = str(payload.get("id") or "").strip().lower()
    if not raw_id:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
        raw_id = f"custom-{slug}" if slug else "custom-theme"
    if not VALID_PLUGIN_ID_RE.match(raw_id) or raw_id in RESERVED_IDS:
        raise ValueError("Geçersiz eklenti ID'si (küçük harf, rakam, '-' ve '_' kullan, en az 2 karakter).")

    config.PLUGINS_USER_DIR.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "id": raw_id,
        "name": name,
        "version": str(payload.get("version") or "1.0.0").strip()[:24],
        "author": str(payload.get("author") or "Kişisel Tema").strip()[:60],
        "description": str(payload.get("description") or "Görsel Tema Oluşturucu ile oluşturulan özel kozmetik eklenti.").strip()[:260],
        "icon": _sanitize_icon_field(payload.get("icon"), "palette"),
        "type": "cosmetic",
        "exclusive_theme": bool(payload.get("exclusive_theme", True)),
        "theme": payload.get("theme") if isinstance(payload.get("theme"), dict) else {},
        "categories": payload.get("categories") if isinstance(payload.get("categories"), dict) else {},
        "presets": payload.get("presets") if isinstance(payload.get("presets"), dict) else {},
        "custom_css": str(payload.get("custom_css") or "").strip()[:60000],
    }
    # Sanitize before writing to verify cleanliness
    clean_cos = _sanitize_cosmetic_payload(manifest, raw_id, config.PLUGINS_USER_DIR)
    manifest["theme"] = clean_cos["theme"]
    manifest["categories"] = clean_cos["categories"]
    manifest["presets"] = clean_cos["presets"]
    manifest["custom_css"] = clean_cos["custom_css"]
    manifest["preview_colors"] = clean_cos["preview_colors"]

    target = config.PLUGINS_USER_DIR / f"{raw_id}.json"
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    if enable_after:
        set_plugin_enabled(raw_id, True)
    return {"ok": True, "plugin_id": raw_id, "manifest": manifest, "bundle": get_active_frontend_bundle()}


def install_uploaded_plugin(filename: str, raw_bytes: bytes) -> dict[str, Any]:
    """Kullanıcının yüklediği .json (kozmetik) veya .zip (klasörlü JSON/Python) eklentisini güvenle kurar."""
    fname = str(filename or "").strip()
    low = fname.lower()
    if len(raw_bytes) > 8 * 1024 * 1024:
        raise ValueError("Eklenti dosyası 8 MB'tan büyük olamaz.")
    config.PLUGINS_USER_DIR.mkdir(parents=True, exist_ok=True)

    if low.endswith(".json"):
        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise ValueError("Geçerli bir UTF-8 JSON dosyası değil.") from exc
        if not isinstance(parsed, dict):
            raise ValueError("JSON kök nesnesi geçersiz.")
        ptype = str(parsed.get("type") or "cosmetic").strip().lower()
        if ptype == "python":
            raise ValueError("Python eklentileri main.py + plugin.json içeren .zip paketi olarak yüklenmelidir.")
        pid = str(parsed.get("id") or Path(fname).stem).strip().lower()
        pid = re.sub(r"[^a-z0-9_-]", "-", pid).strip("-")[:48]
        if not VALID_PLUGIN_ID_RE.match(pid) or pid in RESERVED_IDS:
            raise ValueError("JSON içindeki 'id' alanı geçersiz (küçük harf, rakam, '-' veya '_').")
        parsed["id"] = pid
        parsed["type"] = "cosmetic"
        dest = config.PLUGINS_USER_DIR / f"{pid}.json"
        dest.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "plugin_id": pid, "type": "cosmetic", "message": f"'{parsed.get('name') or pid}' kozmetik eklentisi yüklendi ✓"}

    if low.endswith(".zip"):
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
        except zipfile.BadZipFile as exc:
            raise ValueError("Geçerli bir .zip eklenti paketi değil.") from exc
        with zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if not infos or len(infos) > 250:
                raise ValueError("Zip paketi boş veya çok fazla dosya içeriyor (en fazla 250).")
            total_uncompressed = sum(i.file_size for i in infos)
            if total_uncompressed > 20 * 1024 * 1024:
                raise ValueError("Açılmış eklenti boyutu 20 MB sınırını aşıyor.")

            # Validate paths & locate plugin.json (root or single top-level folder)
            rel_entries: list[tuple[zipfile.ZipInfo, list[str]]] = []
            for info in infos:
                norm_p = info.filename.replace("\\", "/").lstrip("/")
                parts = [p for p in norm_p.split("/") if p and p != "."]
                if not parts or any(p == ".." or ":" in p for p in parts):
                    raise ValueError("Zip paketinde güvensiz dosya yolu tespit edildi.")
                rel_entries.append((info, parts))

            strip_prefix = ""
            top_names = {parts[0] for _, parts in rel_entries}
            if len(top_names) == 1 and any(len(parts) == 2 and parts[1] == "plugin.json" for _, parts in rel_entries):
                strip_prefix = next(iter(top_names))

            manifest_bytes: bytes | None = None
            normalized_files: list[tuple[zipfile.ZipInfo, Path]] = []
            for info, parts in rel_entries:
                rel_parts = parts[1:] if strip_prefix and parts[0] == strip_prefix else parts
                if not rel_parts:
                    continue
                rel_path = Path(*rel_parts)
                if rel_path.as_posix() == "plugin.json":
                    manifest_bytes = zf.read(info)
                normalized_files.append((info, rel_path))

            if manifest_bytes is None:
                raise ValueError("Zip paketinin kökünde 'plugin.json' bulunamadı.")
            try:
                manifest = json.loads(manifest_bytes.decode("utf-8"))
            except Exception as exc:
                raise ValueError("plugin.json okunamadı veya bozuk.") from exc
            if not isinstance(manifest, dict):
                raise ValueError("plugin.json geçersiz.")

            pid = str(manifest.get("id") or "").strip().lower()
            if not VALID_PLUGIN_ID_RE.match(pid) or pid in RESERVED_IDS:
                raise ValueError("plugin.json içindeki 'id' alanı geçersiz (küçük harf, rakam, '-' veya '_').")
            ptype = str(manifest.get("type") or "cosmetic").strip().lower()
            if ptype == "theme":
                ptype = "cosmetic"
            if ptype not in ("cosmetic", "python"):
                raise ValueError("plugin.json 'type' alanı 'cosmetic' veya 'python' olmalıdır.")

            allowed_exts = ALLOWED_PYTHON_ZIP_EXTS if ptype == "python" else ALLOWED_COSMETIC_ZIP_EXTS
            for _, rel_path in normalized_files:
                ext = rel_path.suffix.lower()
                if ext in FORBIDDEN_ZIP_EXTS:
                    raise ValueError(f"Güvenlik engeli: Paket içinde çalıştırılabilir/ikili dosya yasaktır ({rel_path.name}).")
                if ptype == "cosmetic" and ext in (".py", ".js"):
                    raise ValueError(
                        f"Güvenlik engeli: Kozmetik (tema) paketleri çalıştırılabilir kod ({rel_path.name}) içeremez!"
                    )
                if ext and ext not in allowed_exts:
                    raise ValueError(f"Güvenlik engeli: Desteklenmeyen dosya uzantısı ({rel_path.name}).")

            target_dir = (config.PLUGINS_USER_DIR / pid).resolve()
            if not _is_within_dir(target_dir, config.PLUGINS_USER_DIR):
                raise ValueError("Geçersiz hedef eklenti dizini.")
            with _PLUGIN_LOCK:
                if pid in _LOADED_PY:
                    _unload_python_plugin_locked(pid)
                # Re-installing a Python plugin ALWAYS revokes prior trust & disables until re-approved
                if ptype == "python":
                    cur_st = load_plugins_state()
                    th = dict(cur_st.get("trusted_hashes") or {})
                    th.pop(pid, None)
                    save_plugins_state({
                        "enabled": [x for x in cur_st["enabled"] if x != pid],
                        "trusted_python": [x for x in cur_st["trusted_python"] if x != pid],
                        "trusted_hashes": th,
                        "safe_mode": bool(cur_st.get("safe_mode")),
                    })
                if target_dir.exists():
                    shutil.rmtree(target_dir)
                target_dir.mkdir(parents=True, exist_ok=True)
                for info, rel_path in normalized_files:
                    out_file = (target_dir / rel_path).resolve()
                    if not _is_within_dir(out_file, target_dir):
                        raise ValueError("Güvensiz çıkarma yolu engellendi.")
                    out_file.parent.mkdir(parents=True, exist_ok=True)
                    out_file.write_bytes(zf.read(info))

            sec_info = None
            if ptype == "python":
                new_meta = discover_plugins().get(pid)
                if new_meta:
                    sec_info = scan_plugin_security(new_meta, include_code=False)
            note = " (Python eklentisi güvenlik için kapalı kuruldu — listeden risk raporunu inceleyip onaylayarak açabilirsin)" if ptype == "python" else ""
            return {"ok": True, "plugin_id": pid, "type": ptype, "security": sec_info, "message": f"'{manifest.get('name') or pid}' eklentisi kuruldu ✓{note}"}

    raise ValueError("Sadece .json (kozmetik) veya .zip (eklenti paketi) dosyaları yüklenebilir.")


def delete_user_plugin(plugin_id: str) -> dict[str, Any]:
    pid = str(plugin_id or "").strip().lower()
    with _PLUGIN_LOCK:
        discovered = discover_plugins()
        meta = discovered.get(pid)
        if not meta:
            raise FileNotFoundError("Eklenti bulunamadı.")
        if meta["source"] != "user":
            raise ValueError("Dahili örnek eklentiler silinemez; istersen devre dışı bırakabilirsin.")

        _unload_python_plugin_locked(pid)
        st = load_plugins_state()
        th = dict(st.get("trusted_hashes") or {})
        th.pop(pid, None)
        save_plugins_state(
            {
                "enabled": [x for x in st["enabled"] if x != pid],
                "trusted_python": [x for x in st["trusted_python"] if x != pid],
                "trusted_hashes": th,
                "safe_mode": bool(st.get("safe_mode")),
            }
        )
        _PLUGIN_ERRORS.pop(pid, None)
        _PLUGIN_LOGS.pop(pid, None)

        if meta["is_single_file"]:
            Path(meta["manifest_path"]).unlink(missing_ok=True)
        else:
            pdir = Path(meta["plugin_dir"]).resolve()
            if _is_within_dir(pdir, config.PLUGINS_USER_DIR) and pdir.is_dir():
                shutil.rmtree(pdir, ignore_errors=True)
        return {"ok": True, "deleted_id": pid, "bundle": get_active_frontend_bundle()}


def export_plugin_json(plugin_id: str) -> tuple[str, bytes]:
    pid = str(plugin_id or "").strip().lower()
    discovered = discover_plugins()
    meta = discovered.get(pid)
    if not meta:
        raise FileNotFoundError("Eklenti bulunamadı.")
    manifest_path = Path(meta["manifest_path"])
    manifest_bytes = manifest_path.read_bytes()
    # Embed external css_files into portable single-file JSON export for cosmetic themes
    css_files = meta.get("css_files") or []
    if meta.get("type") == "cosmetic" and css_files and not meta.get("is_single_file"):
        try:
            obj = json.loads(manifest_bytes.decode("utf-8"))
            plugin_dir = Path(meta["plugin_dir"])
            chunks: list[str] = []
            existing_css = str(obj.get("custom_css") or "").strip()
            if existing_css:
                chunks.append(existing_css)
            for cf in css_files:
                fp = (plugin_dir / cf).resolve()
                if str(fp).startswith(str(plugin_dir.resolve())) and fp.is_file():
                    raw = fp.read_text(encoding="utf-8", errors="ignore").strip()[:60000]
                    raw = re.sub(r"</\s*style", "", raw, flags=re.IGNORECASE)
                    if raw:
                        chunks.append(f"/* Bundled from {cf} */\n{raw}")
            if chunks:
                obj["custom_css"] = "\n\n".join(chunks)[:60000]
            obj.pop("css_files", None)
            obj.pop("style", None)
            return f"{pid}.json", json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
        except Exception:
            pass
    return f"{pid}.json", manifest_bytes


def export_plugin_zip(plugin_id: str) -> tuple[str, bytes]:
    """Klasör tabanlı (assets/icon_pack/style.css/main.py) veya tek dosyalı bir eklentiyi kurulabilir .zip paketi olarak dışa aktarır."""
    pid = str(plugin_id or "").strip().lower()
    discovered = discover_plugins()
    meta = discovered.get(pid)
    if not meta:
        raise FileNotFoundError("Eklenti bulunamadı.")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if meta.get("is_single_file"):
            mp = Path(meta["manifest_path"])
            zf.writestr(f"{pid}/plugin.json", mp.read_bytes())
        else:
            pdir = Path(meta["plugin_dir"]).resolve()
            for fp in sorted(pdir.rglob("*"), key=lambda x: x.relative_to(pdir).as_posix().lower()):
                if not fp.is_file() or "__pycache__" in fp.parts or fp.suffix.lower() == ".pyc":
                    continue
                if not _is_within_dir(fp, pdir):
                    continue
                rel = fp.relative_to(pdir).as_posix()
                zf.write(fp, arcname=f"{pid}/{rel}")
    return f"{pid}.zip", buf.getvalue()


def serve_plugin_asset(plugin_id: str, rel_path: str) -> tuple[bytes, str]:
    pid = str(plugin_id or "").strip().lower()
    clean_rel = str(rel_path or "").strip().lstrip("/")
    if not clean_rel or ".." in clean_rel or "\\" in clean_rel:
        raise FileNotFoundError("Geçersiz dosya yolu.")
    discovered = discover_plugins()
    meta = discovered.get(pid)
    if not meta:
        raise FileNotFoundError("Eklenti bulunamadı.")
    base_dir = Path(meta["plugin_dir"]).resolve()
    target = (base_dir / clean_rel).resolve()
    if not _is_within_dir(target, base_dir) or not target.is_file():
        raise FileNotFoundError("Eklenti dosyası bulunamadı.")
    ext = target.suffix.lower()
    if ext not in ALLOWED_ASSET_EXTS:
        raise FileNotFoundError("Bu dosya türüne erişim izni yok.")
    # SECURITY: Cosmetic plugins can NEVER serve executable .js assets
    if ext == ".js" and meta.get("type") != "python":
        raise FileNotFoundError("Kozmetik eklentiler JavaScript dosyası sunamaz.")
    ctype, _ = mimetypes.guess_type(str(target))
    raw = target.read_bytes()
    if ext == ".js":
        ctype = "application/javascript; charset=utf-8"
    elif ext == ".css":
        ctype = "text/css; charset=utf-8"
        raw = _sanitize_css_block(raw.decode("utf-8", errors="ignore")).encode("utf-8")
    elif ext == ".json":
        ctype = "application/json; charset=utf-8"
    return raw, (ctype or "application/octet-stream")
