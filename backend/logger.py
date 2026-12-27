# -*- coding: utf-8 -*-
"""Gizli veri maskelemeli, döngüsel (rotating) yerel uygulama log ve teşhis sistemi."""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import sys
import threading
import traceback
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from . import config, db

DEFAULT_LOG_SETTINGS: dict[str, Any] = {
    "enabled": True,
    "level": "INFO",              # DEBUG | INFO | WARNING | ERROR
    "log_http_requests": False,   # True yapılırsa tüm API çağrıları da kaydedilir
}

VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
MAX_LOG_BYTES = 2 * 1024 * 1024   # Dosya başı 2 MB
BACKUP_COUNT = 3                  # En fazla 3 yedek (app.log.1 .. app.log.3) -> toplam ~8 MB tavan

_LOG_LOCK = threading.RLock()
_HANDLER: RotatingFileHandler | None = None
_HANDLER_PATH: Path | None = None
_RECENT_RING: deque[dict[str, str]] = deque(maxlen=300)
_CURRENT_SETTINGS: dict[str, Any] = dict(DEFAULT_LOG_SETTINGS)
_HOOKS_INSTALLED = False

# Gizli anahtarları, OAuth token/kodlarını ve webhook adreslerini maskeleme desenleri
_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(Authorization['\"]?\s*[:=]\s*['\"]?(?:Bearer|Basic)\s+)[^\s,'\";]+", re.IGNORECASE), r"\1***"),
    (re.compile(r"((?:client_id|client_secret|access_token|refresh_token|tmdb_api_key|steamgriddb_api_key|api_key|password|token|code_verifier|code_challenge)['\"]?\s*[:=]\s*['\"]?)([^&\s,'\";}\]]+)", re.IGNORECASE), r"\1***"),
    (re.compile(r"\bpersonal-client-[A-Za-z0-9_-]{8,}", re.IGNORECASE), "personal-client-***"),
    (re.compile(r"([?&](?:code|state|client_id|client_secret|access_token|refresh_token)=)([^&\s]+)", re.IGNORECASE), r"\1***"),
    (re.compile(r"(X-MAL-CLIENT-ID['\"]?\s*[:=]\s*['\"]?)([^\s,'\";]+)", re.IGNORECASE), r"\1***"),
    (re.compile(r"(https?://(?:discord(?:app)?\.com/api/webhooks|hooks\.slack\.com)/)[^\s'\"]+", re.IGNORECASE), r"\1***"),
]


def redact_secrets(text: str) -> str:
    """Log satırlarındaki API anahtarlarını, token'ları ve OAuth kodlarını paylaşım öncesi otomatik maskeler."""
    s = str(text or "")
    for pat, repl in _SECRET_PATTERNS:
        s = pat.sub(repl, s)
    return s


def sanitize_log_settings(raw: Any) -> dict[str, Any]:
    out = dict(DEFAULT_LOG_SETTINGS)
    if not isinstance(raw, dict):
        return out
    if "enabled" in raw:
        out["enabled"] = bool(raw.get("enabled"))
    if "level" in raw:
        lvl = str(raw.get("level") or "INFO").strip().upper()
        out["level"] = lvl if lvl in VALID_LOG_LEVELS else "INFO"
    if "log_http_requests" in raw:
        out["log_http_requests"] = bool(raw.get("log_http_requests"))
    return out


def load_log_settings() -> dict[str, Any]:
    try:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                row = conn.execute("SELECT value_json FROM settings WHERE setting_key = 'log_settings'").fetchone()
            finally:
                conn.close()
        if row:
            return sanitize_log_settings(json.loads(row["value_json"]))
    except Exception:
        pass
    return dict(DEFAULT_LOG_SETTINGS)


def save_log_settings(raw: dict[str, Any]) -> dict[str, Any]:
    clean = sanitize_log_settings(raw)
    ts = db.now_iso()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            conn.execute(
                """
                INSERT INTO settings (setting_key, value_json, updated_at)
                VALUES ('log_settings', ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (json.dumps(clean, ensure_ascii=False), ts),
            )
            conn.commit()
        finally:
            conn.close()
    with _LOG_LOCK:
        _CURRENT_SETTINGS.update(clean)
    return clean


def _level_num(level_name: str) -> int:
    return {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
    }.get(str(level_name or "INFO").upper(), logging.INFO)


def _ensure_handler_locked() -> RotatingFileHandler | None:
    global _HANDLER, _HANDLER_PATH
    target_path = Path(config.LOGS_DIR) / "app.log"
    if _HANDLER is not None and _HANDLER_PATH == target_path:
        return _HANDLER
    if _HANDLER is not None:
        try:
            _HANDLER.close()
        except Exception:
            pass
        _HANDLER = None
        _HANDLER_PATH = None
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(
            str(target_path),
            maxBytes=MAX_LOG_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
            delay=True,
        )
        _HANDLER = h
        _HANDLER_PATH = target_path
        return h
    except Exception:
        return None


def close_logger() -> None:
    """Açık log dosya tanıtıcısını temizce kapatır (test teardown veya sunucu kapanışında)."""
    global _HANDLER, _HANDLER_PATH
    with _LOG_LOCK:
        if _HANDLER is not None:
            try:
                _HANDLER.flush()
                _HANDLER.close()
            except Exception:
                pass
            _HANDLER = None
            _HANDLER_PATH = None


def init_logging() -> None:
    """Kayıtlı log ayarlarını yükler, dosya tanıtıcısını hazırlar ve yakalanmayan hata kancalarını bağlar."""
    global _HOOKS_INSTALLED
    loaded = load_log_settings()
    with _LOG_LOCK:
        _CURRENT_SETTINGS.update(loaded)
        _ensure_handler_locked()

    if not _HOOKS_INSTALLED:
        _HOOKS_INSTALLED = True
        orig_excepthook = sys.excepthook

        def _sys_hook(exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
            try:
                tb_str = "".join(traceback.format_exception(exc_type, exc_val, exc_tb, limit=6)).strip()
                log_event("ERROR", "crash", f"Yakalanmayan sistem hatası: {exc_val}", detail=tb_str)
            except Exception:
                pass
            orig_excepthook(exc_type, exc_val, exc_tb)

        sys.excepthook = _sys_hook

        if hasattr(threading, "excepthook"):
            orig_thook = threading.excepthook

            def _thread_hook(args: Any) -> None:
                try:
                    tb_str = "".join(
                        traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback, limit=5)
                    ).strip()
                    tname = getattr(args.thread, "name", "thread")
                    log_event("ERROR", "thread", f"Arka plan iş parçacığı hatası ({tname}): {args.exc_value}", detail=tb_str)
                except Exception:
                    pass
                orig_thook(args)

            threading.excepthook = _thread_hook


def log_event(
    level: str,
    category: str,
    message: str,
    *,
    detail: str = "",
) -> None:
    """Tek bir maskelenmiş log kaydı yazar (bellek tamponu + rotating app.log)."""
    lvl = str(level or "INFO").strip().upper()
    if lvl not in VALID_LOG_LEVELS:
        lvl = "INFO"
    cat = re.sub(r"[^a-zA-Z0-9_.:-]", "", str(category or "app").strip())[:24] or "app"
    msg_clean = redact_secrets(str(message or "").replace("\r", " ").replace("\n", " ").strip())[:500]
    det_clean = redact_secrets(str(detail or "").strip())[:1600]
    if not msg_clean:
        return

    with _LOG_LOCK:
        if not _CURRENT_SETTINGS.get("enabled", True):
            return
        if _level_num(lvl) < _level_num(str(_CURRENT_SETTINGS.get("level") or "INFO")):
            return

        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry = {"ts": ts, "level": lvl, "category": cat, "message": msg_clean, "detail": det_clean}
        _RECENT_RING.append(entry)

        h = _ensure_handler_locked()
        if h is not None:
            try:
                line = f"{ts} | {lvl:<7} | {cat:<12} | {msg_clean}"
                if det_clean:
                    indented = "  " + det_clean.replace("\r\n", "\n").replace("\n", "\n  ")
                    line = f"{line}\n{indented}"
                rec = logging.LogRecord(
                    name="medya",
                    level=_level_num(lvl),
                    pathname="",
                    lineno=0,
                    msg=line,
                    args=(),
                    exc_info=None,
                )
                h.emit(rec)
            except Exception:
                pass


def is_http_request_logging_enabled() -> bool:
    return bool(_CURRENT_SETTINGS.get("enabled", True) and _CURRENT_SETTINGS.get("log_http_requests", False))


def info(category: str, message: str, detail: str = "") -> None:
    log_event("INFO", category, message, detail=detail)


def warning(category: str, message: str, detail: str = "") -> None:
    log_event("WARNING", category, message, detail=detail)


def error(category: str, message: str, detail: str = "") -> None:
    log_event("ERROR", category, message, detail=detail)


def debug(category: str, message: str, detail: str = "") -> None:
    log_event("DEBUG", category, message, detail=detail)


# -------------------- Reading, Filtering, Clearing & Diagnostic Report --------------------

_LOG_LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*\|\s*(DEBUG|INFO|WARNING|ERROR)\s*\|\s*([^|]+?)\s*\|\s*(.*)$")


def _parse_log_file_entries(log_path: Path, max_entries: int = 600) -> list[dict[str, str]]:
    if not log_path.is_file():
        return []
    try:
        raw = log_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return []
    entries: list[dict[str, str]] = []
    for raw_line in raw.splitlines():
        m = _LOG_LINE_RE.match(raw_line)
        if m:
            entries.append(
                {
                    "ts": m.group(1),
                    "level": m.group(2).strip(),
                    "category": m.group(3).strip(),
                    "message": m.group(4).strip(),
                    "detail": "",
                }
            )
        elif entries and raw_line.startswith("  "):
            prev = entries[-1]
            prev["detail"] = (prev["detail"] + "\n" + raw_line[2:]).strip()
    if len(entries) > max_entries:
        return entries[-max_entries:]
    return entries


def read_logs_payload(
    *,
    level: str = "ALL",
    category: str = "",
    search: str = "",
    limit: int = 200,
) -> dict[str, Any]:
    log_path = Path(config.LOGS_DIR) / "app.log"
    with _LOG_LOCK:
        settings_snap = dict(_CURRENT_SETTINGS)
        file_entries = _parse_log_file_entries(log_path, max_entries=600)
        entries = file_entries if file_entries else list(_RECENT_RING)

    total_all = len(entries)
    err_count = sum(1 for e in entries if e["level"] == "ERROR")
    warn_count = sum(1 for e in entries if e["level"] == "WARNING")
    categories = sorted({e["category"] for e in entries if e.get("category")})

    lvl_filter = str(level or "ALL").strip().upper()
    cat_filter = str(category or "").strip().lower()
    q_filter = str(search or "").strip().lower()

    filtered: list[dict[str, str]] = []
    for e in entries:
        if lvl_filter == "ERROR" and e["level"] != "ERROR":
            continue
        elif lvl_filter == "WARNING" and e["level"] not in ("WARNING", "ERROR"):
            continue
        elif lvl_filter in ("INFO", "DEBUG") and _level_num(e["level"]) < _level_num(lvl_filter):
            continue
        if cat_filter and e["category"].lower() != cat_filter:
            continue
        if q_filter:
            hay = f"{e['category']} {e['message']} {e.get('detail', '')}".lower()
            if q_filter not in hay:
                continue
        filtered.append(e)

    lim = max(10, min(500, int(limit or 200)))
    newest_first = list(reversed(filtered[-lim:]))
    file_size = log_path.stat().st_size if log_path.is_file() else 0

    return {
        "ok": True,
        "settings": settings_snap,
        "log_path": str(log_path),
        "file_size_bytes": file_size,
        "total": total_all,
        "filtered_count": len(filtered),
        "error_count": err_count,
        "warning_count": warn_count,
        "categories": categories,
        "entries": newest_first,
    }


def clear_logs() -> dict[str, Any]:
    log_dir = Path(config.LOGS_DIR)
    with _LOG_LOCK:
        close_logger()
        _RECENT_RING.clear()
        if log_dir.is_dir():
            for f in log_dir.glob("app.log*"):
                try:
                    f.unlink(missing_ok=True)
                except Exception:
                    pass
        _ensure_handler_locked()
    info("system", "Sistem günlüğü kullanıcı tarafından temizlendi.")
    return {"ok": True, "message": "Sistem günlüğü temizlendi 🧹"}


def build_diagnostic_report_text() -> tuple[str, str]:
    """GitHub Issue veya destek paylaşımı için hassas verisiz teşhis raporu (.txt) üretir."""
    data = read_logs_payload(level="ALL", limit=300)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"=== {config.APP_NAME} — Sistem Teşhis ve Hata Raporu ===",
        f"Tarih       : {now_str}",
        f"İşletim Sis.: {platform.platform()}",
        f"Python      : {sys.version.split()[0]} ({platform.architecture()[0]})",
        f"Log Seviyesi: {data['settings'].get('level')} (Aktif: {data['settings'].get('enabled')})",
        f"Toplam Satır: {data['total']} (Hata: {data['error_count']}, Uyarı: {data['warning_count']})",
        "(Not: Tüm API anahtarları, OAuth token/kodları ve webhook adresleri otomatik maskelenmiştir.)",
        "",
        "--- SON KAYITLAR (Yeniden Eskiye) ---",
    ]
    for e in data["entries"]:
        lines.append(f"{e['ts']} | {e['level']:<7} | {e['category']:<12} | {e['message']}")
        if e.get("detail"):
            for dl in e["detail"].splitlines():
                lines.append(f"  {dl}")
    fname = f"medya-gunlugu-log-{datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
    return fname, "\n".join(lines) + "\n"
