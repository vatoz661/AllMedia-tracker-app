# -*- coding: utf-8 -*-
"""
Medya Günlüğü — Android (Chaquopy) Gömülü Python Sunucu Giriş Noktası.

Kotlin MainActivity, bu modüldeki start_android_server(data_dir, bundle_dir)
fonksiyonunu çağırarak tam özellikli yerel HTTP + SQLite sunucusunu telefonun
dahili depolama alanında başlatır ve dönen yerel portu Android WebView'a bağlar.
"""

from __future__ import annotations

import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from . import config, db, logger as app_logger
from .router import SERVER_REF, AppHandler
from .services import device_sync as device_sync_svc, plugins as plugins_svc

_ANDROID_LOCK = threading.RLock()
_ANDROID_SERVER: ThreadingHTTPServer | None = None
_ANDROID_THREAD: threading.Thread | None = None
_ANDROID_PORT: int = 0


def start_android_server(
    data_dir: str,
    bundle_dir: str,
    preferred_port: int = 0,
    host: str = "127.0.0.1",
) -> int:
    """Android WebView için gömülü yerel HTTP sunucusunu başlatır ve dinlenen portu döndürür."""
    global _ANDROID_SERVER, _ANDROID_THREAD, _ANDROID_PORT

    with _ANDROID_LOCK:
        if _ANDROID_SERVER is not None and _ANDROID_PORT > 0:
            return _ANDROID_PORT

        data_path = Path(data_dir).resolve()
        bundle_path = Path(bundle_dir).resolve()
        data_path.mkdir(parents=True, exist_ok=True)
        config.apply_runtime_paths(data_path, bundle_path, is_android=True)

        db.init_db()
        app_logger.init_logging()
        plugins_svc.load_enabled_plugins()
        plugins_svc.emit_hook("app_started", {"version": config.APP_VERSION, "android": True, "mode": "android"})

        port_to_bind = int(preferred_port) if preferred_port and preferred_port > 0 else 0
        try:
            server = ThreadingHTTPServer((host, port_to_bind), AppHandler)
        except OSError:
            server = ThreadingHTTPServer((host, 0), AppHandler)
        server.daemon_threads = True

        bound_port = int(server.server_address[1])
        SERVER_REF["server"] = server
        _ANDROID_SERVER = server
        _ANDROID_PORT = bound_port

        th = threading.Thread(target=server.serve_forever, name="MedyaAndroidHTTP", daemon=True)
        th.start()
        _ANDROID_THREAD = th

        app_logger.info("android", f"Android gömülü sunucu başlatıldı: http://{host}:{bound_port} (data={data_path})")
        return bound_port


def get_server_port() -> int:
    with _ANDROID_LOCK:
        return _ANDROID_PORT


def stop_android_server() -> bool:
    """Uygulama kapanırken gömülü sunucuyu ve eklentileri temiz şekilde durdurur."""
    global _ANDROID_SERVER, _ANDROID_THREAD, _ANDROID_PORT

    with _ANDROID_LOCK:
        srv = _ANDROID_SERVER
        _ANDROID_SERVER = None
        _ANDROID_PORT = 0
        th = _ANDROID_THREAD
        _ANDROID_THREAD = None

    if srv is None:
        return False

    try:
        device_sync_svc.stop_lan_sync_host()
    except Exception:
        pass
    try:
        plugins_svc.unload_all_plugins()
    except Exception:
        pass
    try:
        srv.shutdown()
        srv.server_close()
    except Exception:
        pass
    if SERVER_REF.get("server") is srv:
        SERVER_REF["server"] = None
    if th is not None and th.is_alive():
        th.join(timeout=2.0)
    return True
