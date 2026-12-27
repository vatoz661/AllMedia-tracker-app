# -*- coding: utf-8 -*-
"""Temiz REST API yönlendiricisi ve statik dosya sunucusu."""

from __future__ import annotations

import base64
import hmac
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import browsers, config, db, logger as app_logger, media_utils, template_engine
from .services import anilist_sync, backup, calendar, cloud_backup, device_sync, dramas as dramas_svc, episodes, hltb as hltb_svc, hltb_sync, mal_sync, mangadex_sync, plugins, search, updater

SERVER_REF: dict[str, Any] = {"httpd": None}
ROUTER_REV: int = 260
SESSION_CSRF_TOKEN: str = secrets.token_urlsafe(24)
_ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


class AppHTTPServer(ThreadingHTTPServer):
    """Yüksek eşzamanlı görsel yüklemelerinde bağlantı düşmesini önleyen geniş kuyruklu HTTP sunucusu."""

    request_queue_size = 128
    daemon_threads = True
    allow_reuse_address = True


class AppHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        if os.environ.get("MEDYA_DEBUG"):
            super().log_message(format, *args)

    def handle_one_request(self) -> None:
        self._headers_sent = False
        super().handle_one_request()

    def send_response(self, code: int, message: str | None = None) -> None:
        self._headers_sent = True
        super().send_response(code, message)

    def _safe_send_error_json(self, data: Any, status: int) -> None:
        if getattr(self, "_headers_sent", False):
            self.close_connection = True
            return
        self.send_json(data, status=status)

    def _write_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")

    def _reject_security(self, message: str) -> bool:
        """403 yanıtı göndermeden önce küçük istek gövdesini okuyup Windows TCP RST (WinError 10053) önler."""
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if 0 < length <= 65536:
                self.rfile.read(length)
        except Exception:
            pass
        self.close_connection = True
        self.send_json({"error": message}, status=403)
        return False

    def _validate_request_security(self, is_mutation: bool = False) -> bool:
        """
        DNS Rebinding & Localhost CSRF koruması:
          1. Host başlığı yalnızca 127.0.0.1 / localhost / [::1] olabilir.
          2. Yabancı Origin veya Sec-Fetch-Site: cross-site istekleri reddedilir.
          3. Tarayıcı kaynaklı tüm yazma isteklerinde (POST/PUT/PATCH/DELETE) oturuma özel
             X-Medya-Token CSRF anahtarı zorunludur.
        """
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if host_hdr:
            host_only = host_hdr.split("]", 1)[0] + "]" if host_hdr.startswith("[") else host_hdr.split(":", 1)[0]
            if host_only not in _ALLOWED_LOCAL_HOSTS:
                app_logger.warning("security", f"DNS Rebinding engellendi: geçersiz Host={host_hdr[:80]}")
                return self._reject_security("Geçersiz Host başlığı (yerel güvenlik koruması).")

        if not is_mutation:
            return True

        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            if origin.lower() == "null":
                app_logger.warning("security", "CSRF engellendi: Origin=null")
                return self._reject_security("Çapraz kaynak (Origin: null) isteği engellendi.")
            op = urllib.parse.urlparse(origin)
            ohost = (op.hostname or "").lower()
            if ohost not in _ALLOWED_LOCAL_HOSTS or (op.port and op.port != self._server_port()):
                app_logger.warning("security", f"CSRF engellendi: yabancı Origin={origin[:100]}")
                return self._reject_security("Yabancı kaynak (CSRF) isteği engellendi.")

        sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sfs and sfs not in ("same-origin", "none"):
            app_logger.warning("security", f"CSRF engellendi: Sec-Fetch-Site={sfs}")
            return self._reject_security("Çapraz site (Sec-Fetch-Site) isteği engellendi.")

        referer = (self.headers.get("Referer") or "").strip()
        if referer:
            rp = urllib.parse.urlparse(referer)
            rhost = (rp.hostname or "").lower()
            if rhost and rhost not in _ALLOWED_LOCAL_HOSTS:
                app_logger.warning("security", f"CSRF engellendi: yabancı Referer={referer[:100]}")
                return self._reject_security("Yabancı yönlendirici (Referer) isteği engellendi.")

        # Browser-originated mutation requests MUST carry the session CSRF token
        ua = (self.headers.get("User-Agent") or "").strip()
        is_browser_req = bool(
            origin
            or referer
            or sfs
            or self.headers.get("Sec-Fetch-Mode")
            or ua.startswith("Mozilla/")
        )
        if is_browser_req:
            provided = (self.headers.get("X-Medya-Token") or "").strip()
            if not provided or not hmac.compare_digest(provided, SESSION_CSRF_TOKEN):
                app_logger.warning("security", f"CSRF token eksik/geçersiz: {self.command} {self.path}")
                return self._reject_security("Oturum güvenlik anahtarı (CSRF) doğrulanamadı. Sayfayı yenileyip tekrar dene.")

        return True

    def send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._write_security_headers()
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def send_bytes(
        self,
        data: bytes,
        content_type: str,
        status: int = 200,
        cache_max_age: int = 0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if cache_max_age > 0:
                self.send_header("Cache-Control", f"public, max-age={cache_max_age}")
            else:
                self.send_header("Cache-Control", "no-store")
            self._write_security_headers()
            if extra_headers:
                for hk, hv in extra_headers.items():
                    self.send_header(hk, hv)
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length > 30 * 1024 * 1024:
            raise ValueError("İstek gövdesi çok büyük.")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError("Geçersiz JSON verisi.") from exc
        if not isinstance(parsed, dict):
            raise ValueError("JSON nesnesi bekleniyor.")
        return parsed

    def _parse_id(self, path: str, prefix: str) -> int:
        raw = path.removeprefix(prefix).strip("/")
        if not raw.isdigit():
            raise ValueError("Geçersiz kayıt kimliği.")
        return int(raw)

    def _parse_entry_sub_id(self, path: str, suffix: str) -> int:
        raw = path.removeprefix("/api/entries/").removesuffix(suffix).strip("/")
        if not raw.isdigit():
            raise ValueError("Geçersiz kayıt kimliği.")
        return int(raw)

    def _server_port(self) -> int:
        srv = getattr(self, "server", None) or SERVER_REF.get("httpd")
        if srv and getattr(srv, "server_address", None):
            return int(srv.server_address[1])
        return config.DEFAULT_PORT

    def _shutdown_server(self) -> None:
        time.sleep(0.25)
        app_logger.info("system", "Yerel sunucu kapatılıyor.")
        try:
            mal_sync.stop_ephemeral_oauth_listener()
        except Exception:
            pass
        try:
            device_sync.stop_lan_sync_host()
        except Exception:
            pass
        try:
            plugins.unload_all_plugins()
        except Exception:
            pass
        try:
            app_logger.close_logger()
        except Exception:
            pass
        httpd = SERVER_REF.get("httpd")
        if httpd:
            httpd.shutdown()

    # -------------------- HTTP Dispatch --------------------

    def _normalize_api_path(self, raw_path: str) -> str:
        if raw_path.startswith("/api/") and len(raw_path) > 5:
            return raw_path.rstrip("/")
        return raw_path

    def _is_allowed_local_origin(self, origin: str) -> bool:
        if not origin or origin.lower() == "null":
            return False
        op = urllib.parse.urlparse(origin)
        ohost = (op.hostname or "").lower()
        return ohost in _ALLOWED_LOCAL_HOSTS and (not op.port or op.port == self._server_port())

    def do_OPTIONS(self) -> None:
        self._headers_sent = False
        if not self._validate_request_security(is_mutation=False):
            return
        self.send_response(204)
        self.send_header("Allow", "GET, POST, PUT, PATCH, DELETE, OPTIONS, HEAD")
        origin = (self.headers.get("Origin") or "").strip()
        if origin and self._is_allowed_local_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS, HEAD")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Medya-Token")
            self.send_header("Vary", "Origin")
        self.send_header("Content-Length", "0")
        self._write_security_headers()
        self.end_headers()

    def do_HEAD(self) -> None:
        self._headers_sent = False
        if not self._validate_request_security(is_mutation=False):
            return
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self._write_security_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = self._normalize_api_path(parsed.path)
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            self._headers_sent = False
            if not self._validate_request_security(is_mutation=False):
                return
            if path == "/api/health":
                self.send_json({
                    "ok": True,
                    "app": config.APP_NAME,
                    "version": config.APP_VERSION,
                    "router_rev": ROUTER_REV,
                    "frozen": config.IS_FROZEN,
                    "portable": config.IS_PORTABLE,
                    "android": config.IS_ANDROID,
                    "db": str(config.DB_PATH),
                })
            elif path == "/api/entries":
                self.handle_list_entries()
            elif path.startswith("/api/entries/"):
                if path.endswith("/episodes"):
                    self.handle_list_episodes(self._parse_entry_sub_id(path, "/episodes"))
                else:
                    self.handle_get_entry(self._parse_id(path, "/api/entries/"))
            elif path == "/api/tierlist":
                self.handle_get_tierlist((qs.get("key", ["all:all"])[0] or "all:all").strip())
            elif path == "/api/tierlists":
                self.handle_list_tierlists()
            elif path == "/api/awards":
                key = (qs.get("key", [""])[0] or "").strip() or f"year:{datetime.now().year}"
                self.handle_get_award_list(key)
            elif path == "/api/awards/list":
                self.handle_list_award_lists()
            elif path == "/api/settings/search-engines":
                self.handle_get_search_engines()
            elif path == "/api/settings/widget":
                self.handle_get_widget_config()
            elif path == "/api/settings/episodes":
                self.handle_get_episode_settings()
            elif path == "/api/settings/covers":
                self.handle_get_cover_settings()
            elif path == "/api/settings/browsers":
                self.handle_get_browser_settings()
            elif path == "/api/settings/preferences":
                self.send_json({"preferences": db.load_app_preferences()})
            elif path == "/api/updates/check":
                force = (qs.get("force", ["0"])[0] or "0").strip().lower() in ("1", "true", "yes")
                self.send_json(updater.check_for_updates(force=force))
            elif path == "/api/covers/audit":
                self.send_json({"ok": True, **search.audit_library_covers()})
            elif path == "/api/sync/mal/status":
                self.send_json(mal_sync.get_mal_status(server_port=self._server_port()))
            elif path == "/api/sync/mal/oauth/diagnostics":
                self.send_json(mal_sync.get_mal_oauth_diagnostics(server_port=self._server_port()))
            elif path == "/api/sync/device/status":
                self.send_json(device_sync.get_lan_sync_status())
            elif path == "/api/sync/device/discover":
                try:
                    t_sec = float((qs.get("timeout", ["1.2"])[0] or "1.2").strip())
                except ValueError:
                    t_sec = 1.2
                self.send_json({"ok": True, "peers": device_sync.discover_lan_peers(timeout=t_sec)})
            elif path == "/api/sync/hltb/status":
                self.send_json(hltb_sync.get_hltb_sync_status())
            elif path == "/api/sync/mangadex/status":
                self.send_json(mangadex_sync.get_mangadex_sync_status())
            elif path == "/api/sync/anilist/status":
                st = anilist_sync.get_anilist_sync_status()
                st["callback_url"] = f"http://127.0.0.1:{self._server_port()}/api/sync/anilist/callback"
                self.send_json(st)
            elif path == "/api/sync/anilist/callback":
                self._serve_anilist_oauth_callback()
            elif path == "/api/sync/hltb/export-csv":
                res = hltb_sync.build_hltb_export_csv()
                as_json = (qs.get("format", [""])[0] or "").strip().lower() == "json"
                if as_json:
                    self.send_json(res)
                else:
                    self.send_bytes(
                        res["csv"].encode("utf-8"),
                        "text/csv; charset=utf-8",
                        status=200,
                        extra_headers={
                            "Content-Disposition": f'attachment; filename="{res["filename"]}"',
                            "X-Exported-Count": str(res["exported_count"]),
                        },
                    )
            elif path == "/api/sync/mal/export-xml":
                mtype = (qs.get("type", ["anime"])[0] or "anime").strip().lower()
                as_json = (qs.get("format", [""])[0] or "").strip().lower() == "json"
                res = mal_sync.build_mal_export_xml(media_type=mtype)
                if as_json:
                    self.send_json(res)
                else:
                    self.send_bytes(
                        res["xml"].encode("utf-8"),
                        "application/xml; charset=utf-8",
                        status=200,
                        extra_headers={
                            "Content-Disposition": f'attachment; filename="{res["filename"]}"',
                            "X-Exported-Count": str(res["exported_count"]),
                            "X-Skipped-Unlinked": str(res["skipped_unlinked"]),
                        },
                    )
            elif path == "/api/sync/mal/oauth/callback":
                self.handle_mal_oauth_callback(qs)
            elif path == "/api/gifs":
                self.handle_list_gifs()
            elif path == "/api/dramas":
                self.send_json(
                    {
                        "dramas": dramas_svc.list_dramas(),
                        "stages": dramas_svc.DRAMA_STAGES,
                        "statuses": dramas_svc.DRAMA_STATUSES,
                        "platforms": dramas_svc.DRAMA_PLATFORMS,
                    }
                )
            elif path.startswith("/api/dramas/") and path.endswith("/export-markdown"):
                raw_id = path.removeprefix("/api/dramas/").removesuffix("/export-markdown").strip("/")
                if not raw_id.isdigit():
                    raise ValueError("Geçersiz drama kimliği.")
                res = dramas_svc.export_drama_markdown(int(raw_id))
                as_json = (qs.get("format", [""])[0] or "").strip().lower() == "json"
                if as_json:
                    self.send_json({"ok": True, **res})
                else:
                    self.send_bytes(
                        res["markdown"].encode("utf-8"),
                        "text/markdown; charset=utf-8",
                        status=200,
                        extra_headers={"Content-Disposition": f'attachment; filename="{res["filename"]}"'},
                    )
            elif path.startswith("/api/dramas/"):
                did = self._parse_id(path, "/api/dramas/")
                self.send_json(dramas_svc.get_drama_detail(did))
            elif path == "/api/calendar":
                try:
                    yr = int((qs.get("year", [str(datetime.now().year)])[0] or str(datetime.now().year)).strip())
                except ValueError:
                    yr = datetime.now().year
                self.send_json(calendar.get_calendar_overview(yr))
            elif path.startswith("/api/gifs/file/"):
                self.handle_serve_file(config.GIFS_DIR, Path(path.removeprefix("/api/gifs/file/")).name, "image/gif")
            elif path.startswith("/api/covers/"):
                self.handle_serve_file(config.COVERS_DIR, Path(path.removeprefix("/api/covers/")).name, "image/jpeg")
            elif path == "/api/search":
                self.handle_online_search(
                    (qs.get("category", ["game"])[0] or "game").strip(),
                    (qs.get("q", [""])[0] or "").strip(),
                )
            elif path == "/api/image-proxy":
                self.handle_image_proxy((qs.get("url", [""])[0] or "").strip())
            elif path == "/api/export":
                self.send_json(backup.export_full_backup())
            elif path == "/api/backup/cloud/settings":
                cfg = cloud_backup.load_cloud_backup_settings()
                self.send_json({"ok": True, "settings": cloud_backup.mask_cloud_settings_for_ui(cfg, server_port=self._server_port())})
            elif path == "/api/backup/cloud/gdrive/callback":
                st_code, html_bytes = cloud_backup.render_gdrive_callback_html(qs)
                self.send_bytes(html_bytes, "text/html; charset=utf-8", status=st_code)
            elif path == "/api/logs":
                try:
                    lim = int((qs.get("limit", ["200"])[0] or "200").strip())
                except ValueError:
                    lim = 200
                self.send_json(
                    app_logger.read_logs_payload(
                        level=(qs.get("level", ["ALL"])[0] or "ALL").strip(),
                        category=(qs.get("category", [""])[0] or "").strip(),
                        search=(qs.get("q", [""])[0] or "").strip(),
                        limit=lim,
                    )
                )
            elif path == "/api/logs/download":
                fname, text = app_logger.build_diagnostic_report_text()
                self.send_bytes(
                    text.encode("utf-8"),
                    "text/plain; charset=utf-8",
                    status=200,
                    extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
                )
            elif path == "/api/plugins":
                self.send_json(plugins.list_plugins_payload())
            elif path == "/api/plugins/bundle":
                self.send_json(plugins.get_active_frontend_bundle())
            elif path.startswith("/api/plugins/"):
                self._handle_plugin_get(path, qs)
            elif path.startswith("/api/"):
                self.send_json({"error": "Uç nokta bulunamadı."}, status=404)
            else:
                self.handle_static(path)
        except ValueError as exc:
            app_logger.warning("http", f"GET {path} -> 400: {exc}")
            self._safe_send_error_json({"error": str(exc)}, status=400)
        except FileNotFoundError:
            self._safe_send_error_json({"error": "Bulunamadı."}, status=404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:
            app_logger.error("http", f"GET {path} -> 500: {exc}", detail=traceback.format_exc(limit=5))
            self._safe_send_error_json({"error": f"Sunucu hatası: {exc}"}, status=500)

    def do_POST(self) -> None:
        path = self._normalize_api_path(urllib.parse.urlparse(self.path).path)
        if app_logger.is_http_request_logging_enabled() and not path.startswith("/api/logs"):
            app_logger.debug("http", f"POST {path}")
        try:
            if not self._validate_request_security(is_mutation=True):
                return
            if path == "/api/entries":
                self.handle_create_entry(self.read_json_body())
            elif path.startswith("/api/entries/") and path.endswith("/episodes/bulk"):
                self.handle_bulk_episodes(self._parse_entry_sub_id(path, "/episodes/bulk"), self.read_json_body())
            elif path.startswith("/api/entries/") and path.endswith("/episodes/fetch-online"):
                self.handle_fetch_online_episodes(self._parse_entry_sub_id(path, "/episodes/fetch-online"), self.read_json_body())
            elif path.startswith("/api/entries/") and path.endswith("/episodes/mark-up-to"):
                self.handle_mark_episodes_up_to(self._parse_entry_sub_id(path, "/episodes/mark-up-to"), self.read_json_body())
            elif path == "/api/covers/upload":
                self.handle_upload_cover(self.read_json_body())
            elif path == "/api/covers/cache":
                self.handle_cache_cover(self.read_json_body())
            elif path == "/api/covers/alternatives":
                body = self.read_json_body()
                cat = str(body.get("category") or "game").strip()
                title = str(body.get("title") or "").strip()
                if not title:
                    raise ValueError("Alternatif kapak aramak için bir isim gerekli.")
                self.send_json({"ok": True, "covers": search.fetch_alternative_covers(cat, title)})
            elif path == "/api/covers/upgrade-vertical":
                body = self.read_json_body()
                try:
                    limit = int(body.get("limit", 20))
                except (TypeError, ValueError):
                    limit = 20
                self.send_json({"ok": True, **search.upgrade_library_covers_to_vertical(limit=limit)})
            elif path == "/api/gifs":
                self.handle_create_gif(self.read_json_body())
            elif path == "/api/dramas":
                created_drama = dramas_svc.create_drama(self.read_json_body())
                plugins.emit_hook("drama_updated", "created", created_drama)
                self.send_json({"drama": created_drama}, status=201)
            elif path.startswith("/api/dramas/") and path.endswith("/events"):
                raw_id = path.removeprefix("/api/dramas/").removesuffix("/events").strip("/")
                if not raw_id.isdigit():
                    raise ValueError("Geçersiz drama kimliği.")
                created_ev = dramas_svc.create_drama_event(int(raw_id), self.read_json_body())
                plugins.emit_hook("drama_updated", "event_created", created_ev)
                self.send_json({"event": created_ev}, status=201)
            elif path == "/api/gifs/upload":
                self.handle_upload_gif(self.read_json_body())
            elif path == "/api/gifs/cache":
                self.handle_cache_gif(self.read_json_body())
            elif path == "/api/calendar/events":
                created_cal = calendar.create_calendar_event(self.read_json_body())
                plugins.emit_hook("calendar_updated", "created", created_cal)
                self.send_json({"event": created_cal}, status=201)
            elif path.startswith("/api/calendar/events/") and path.endswith("/promote"):
                raw_id = path.removeprefix("/api/calendar/events/").removesuffix("/promote").strip("/")
                if not raw_id.isdigit():
                    raise ValueError("Geçersiz etkinlik kimliği.")
                body = self.read_json_body()
                self.send_json({"ok": True, **calendar.promote_event_to_library(int(raw_id), status=str(body.get("status", "in_progress")))})
            elif path == "/api/youtube/resolve":
                url = str(self.read_json_body().get("url") or "").strip()
                if not url:
                    raise ValueError("YouTube linki boş bırakılamaz.")
                self.send_json({"ok": True, **media_utils.resolve_youtube_video(url)})
            elif path == "/api/synopsis/fetch":
                body = self.read_json_body()
                cat = str(body.get("category") or "game").strip()
                title = str(body.get("title") or "").strip()
                raw_syn = str(body.get("raw_synopsis") or "").strip()
                if not title and not raw_syn:
                    raise ValueError("Özet çekmek için bir isim gerekli.")
                self.send_json({"ok": True, **search.fetch_media_synopsis(cat, title, raw_synopsis=raw_syn)})
            elif path == "/api/release-date/fetch":
                body = self.read_json_body()
                cat = str(body.get("category") or "game").strip()
                title = str(body.get("title") or "").strip()
                if not title:
                    raise ValueError("Çıkış tarihi çekmek için bir isim gerekli.")
                self.send_json({"ok": True, **search.fetch_original_release_date(cat, title)})
            elif path == "/api/genres/fetch":
                body = self.read_json_body()
                cat = str(body.get("category") or "game").strip()
                title = str(body.get("title") or "").strip()
                if not title:
                    raise ValueError("Tür çekmek için bir isim gerekli.")
                self.send_json({"ok": True, **search.fetch_media_genres(cat, title)})
            elif path == "/api/hltb/fetch":
                body = self.read_json_body()
                title = str(body.get("title") or "").strip()
                if not title:
                    raise ValueError("HowLongToBeat araması için oyun adı gerekli.")
                self.send_json(hltb_svc.fetch_hltb_times(title))
            elif path == "/api/entries/fill-release-dates":
                body = self.read_json_body()
                try:
                    limit = int(body.get("limit", 25))
                except (TypeError, ValueError):
                    limit = 25
                self.send_json({"ok": True, **search.fill_missing_release_dates(limit=limit)})
            elif path == "/api/sync/mal/username":
                self.handle_mal_sync_username(self.read_json_body())
            elif path == "/api/sync/mal/sync-all":
                body = self.read_json_body()
                include_anime = body.get("include_anime", True) is not False
                include_manga = body.get("include_manga", True) is not False
                mode = str(body.get("mode") or "smart").strip()
                try:
                    push_lim = int(body.get("push_limit", 50))
                except (TypeError, ValueError):
                    push_lim = 50
                res = mal_sync.sync_mal_bidirectional(
                    include_anime=include_anime,
                    include_manga=include_manga,
                    mode=mode,
                    push_limit=push_lim,
                )
                plugins.emit_hook("sync_completed", "mal_bidirectional", res)
                self.send_json(res)
            elif path == "/api/sync/mal/test":
                body = self.read_json_body()
                self.send_json(mal_sync.test_mal_api_connection(client_id_override=str(body.get("client_id") or "")))
            elif path == "/api/sync/mal/oauth/open-login":
                body = self.read_json_body()
                bcfg = db.load_browser_settings()
                req_mode = str(body.get("browser_mode") or "").strip().lower()
                if not req_mode or req_mode in ("default", "auto"):
                    req_mode = str(bcfg.get("oauth_browser") or "system").strip().lower()
                # Step 1 (oturum açma) her zaman kalıcı çerezli normal tarayıcı profilinde açılmalı
                if req_mode in ("chromium_clean", "webview", "auto"):
                    req_mode = "system"
                elif req_mode.endswith("_private"):
                    req_mode = req_mode.removesuffix("_private") or "system"
                opened_info = browsers.open_url_in_browser(
                    mal_sync.MAL_LOGIN_URL,
                    browser_id=req_mode,
                    oauth_clean=False,
                )
                self.send_json({"ok": True, "url": mal_sync.MAL_LOGIN_URL, "opened_with": opened_info})
            elif path == "/api/sync/mal/oauth/diagnose":
                body = self.read_json_body()
                cur_port = self._server_port()
                self.send_json(
                    mal_sync.run_mal_oauth_preflight_diagnostics(
                        client_id_override=str(body.get("client_id") or ""),
                        redirect_uri_override=str(body.get("redirect_uri") or ""),
                        server_port=cur_port,
                    )
                )
            elif path == "/api/sync/mal/oauth/start":
                body = self.read_json_body()
                cur_port = self._server_port()
                res = mal_sync.start_mal_oauth(redirect_uri=str(body.get("redirect_uri") or ""), server_port=cur_port)
                bcfg = db.load_browser_settings()
                req_mode = str(body.get("browser_mode") or "").strip().lower()
                if not req_mode or req_mode == "default":
                    req_mode = str(bcfg.get("oauth_browser") or "system").strip().lower()
                if req_mode == "auto":
                    req_mode = "system"
                use_clean = (
                    req_mode in ("chromium_clean", "webview")
                    or req_mode.endswith("_private")
                    or bool(body.get("clean_profile", False))
                )
                opened_info: dict[str, Any] = {"opened": False, "used": "none", "label": ""}
                if body.get("open_browser", True):
                    opened_info = browsers.open_url_in_browser(
                        res["auth_url"],
                        browser_id=req_mode,
                        oauth_clean=use_clean,
                        redirect_uri=res.get("redirect_uri", ""),
                    )
                mal_sync.record_mal_oauth_browser_launch(res["state"], opened_info, clean_mode=use_clean)
                diag = mal_sync.get_mal_oauth_diagnostics(server_port=cur_port).get("latest_attempt")
                self.send_json({"ok": True, **res, "opened_with": opened_info, "diagnostics": diag})
            elif path == "/api/sync/mal/oauth/complete-manual":
                body = self.read_json_body()
                res = mal_sync.complete_mal_oauth_from_url(str(body.get("callback_url") or ""))
                self.send_json(res)
            elif path == "/api/sync/mal/oauth/disconnect":
                mal_sync.disconnect_mal_oauth()
                self.send_json({"ok": True, "status": mal_sync.get_mal_status(server_port=self._server_port())})
            elif path == "/api/sync/mal/push":
                body = self.read_json_body()
                raw_eid = body.get("entry_id")
                eid_val = int(raw_eid) if isinstance(raw_eid, int) else None
                try:
                    lim = int(body.get("limit", 50))
                except (TypeError, ValueError):
                    lim = 50
                self.send_json(mal_sync.push_linked_entries_to_mal(entry_id=eid_val, limit=lim))
            elif path == "/api/sync/mal/xml":
                self.handle_mal_sync_xml(self.read_json_body())
            elif path == "/api/sync/mal/fill-covers":
                body = self.read_json_body()
                try:
                    limit = int(body.get("limit", 12))
                except (TypeError, ValueError):
                    limit = 12
                self.send_json(mal_sync.fill_mal_covers(limit))
            elif path == "/api/import":
                body = self.read_json_body()
                self.send_json(backup.import_full_backup(body.get("data"), mode=str(body.get("mode", "merge")).strip()))
            elif path == "/api/seed-sample":
                self.handle_seed_sample()
            elif path == "/api/open-external":
                self.handle_open_external(self.read_json_body())
            elif path == "/api/launch-widget":
                self.handle_launch_widget()
            elif path == "/api/logs/clear":
                self.send_json(app_logger.clear_logs())
            elif path == "/api/backup/cloud/test":
                self.send_json(cloud_backup.test_cloud_connection())
            elif path == "/api/backup/cloud/upload":
                self.send_json(cloud_backup.run_cloud_backup_upload())
            elif path == "/api/backup/cloud/restore":
                body = self.read_json_body()
                mode = str(body.get("mode") or "merge").strip()
                self.send_json(cloud_backup.run_cloud_backup_restore(mode=mode))
            elif path == "/api/sync/device/host/start":
                body = self.read_json_body()
                raw_port = body.get("port")
                port_val = int(raw_port) if isinstance(raw_port, int) or (isinstance(raw_port, str) and raw_port.isdigit()) else None
                self.send_json(device_sync.start_lan_sync_host(port=port_val, device_name=body.get("device_name")))
            elif path == "/api/sync/device/host/stop":
                self.send_json(device_sync.stop_lan_sync_host())
            elif path == "/api/sync/device/host/new-pin":
                self.send_json(device_sync.regenerate_pin())
            elif path == "/api/sync/device/test":
                body = self.read_json_body()
                self.send_json(device_sync.test_peer_connection(str(body.get("peer_url") or ""), str(body.get("pin") or "")))
            elif path == "/api/sync/device/run":
                body = self.read_json_body()
                sync_res = device_sync.sync_with_peer(
                    str(body.get("peer_url") or ""),
                    str(body.get("pin") or ""),
                    direction=str(body.get("direction") or "two_way"),
                    strategy=str(body.get("strategy") or "smart_merge"),
                    sync_media=bool(body.get("sync_media", True)),
                )
                plugins.emit_hook("sync_completed", "device_lan_sync", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/hltb/pull":
                body = self.read_json_body()
                sync_res = hltb_sync.sync_from_hltb_username(
                    username=str(body.get("username") or ""),
                    conflict_mode=str(body.get("conflict_mode") or ""),
                )
                plugins.emit_hook("sync_completed", "hltb_pull", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/hltb/import-csv":
                body = self.read_json_body()
                sync_res = hltb_sync.sync_from_hltb_csv(
                    str(body.get("csv_text") or ""),
                    conflict_mode=str(body.get("conflict_mode") or ""),
                )
                plugins.emit_hook("sync_completed", "hltb_csv", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/hltb/import-json":
                body = self.read_json_body()
                sync_res = hltb_sync.sync_from_hltb_json(
                    body.get("json_data") if body.get("json_data") is not None else str(body.get("json_text") or ""),
                    conflict_mode=str(body.get("conflict_mode") or ""),
                )
                plugins.emit_hook("sync_completed", "hltb_json", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/hltb/fill-benchmarks":
                body = self.read_json_body()
                try:
                    lim = int(body.get("limit", 15))
                except (TypeError, ValueError):
                    lim = 15
                self.send_json(hltb_svc.fill_missing_hltb_benchmarks(limit=lim))
            elif path == "/api/sync/mangadex/connect":
                body = self.read_json_body()
                self.send_json(
                    mangadex_sync.connect_personal_client(
                        client_id=str(body.get("client_id") or ""),
                        client_secret=str(body.get("client_secret") or ""),
                        username=str(body.get("username") or ""),
                        password=str(body.get("password") or ""),
                    )
                )
            elif path == "/api/sync/mangadex/disconnect":
                body = self.read_json_body()
                self.send_json(
                    mangadex_sync.disconnect_mangadex(
                        clear_credentials=bool(body.get("clear_credentials", False))
                    )
                )
            elif path == "/api/sync/mangadex/test":
                self.send_json(mangadex_sync.test_mangadex_connection())
            elif path == "/api/sync/mangadex/pull":
                body = self.read_json_body()
                sync_res = mangadex_sync.sync_pull_from_mangadex(
                    conflict_mode=body.get("conflict_mode"),
                    include_read_markers=body.get("include_read_markers"),
                    include_synopsis=body.get("include_synopsis"),
                )
                plugins.emit_hook("sync_completed", "mangadex_pull", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/mangadex/push-all":
                sync_res = mangadex_sync.push_all_to_mangadex()
                plugins.emit_hook("sync_completed", "mangadex_push_all", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/mangadex/pull-list":
                body = self.read_json_body()
                sync_res = mangadex_sync.sync_pull_public_list(
                    str(body.get("list_id") or body.get("url") or ""),
                    conflict_mode=body.get("conflict_mode"),
                )
                plugins.emit_hook("sync_completed", "mangadex_list", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/mangadex/import-json":
                body = self.read_json_body()
                raw_in = body.get("json_data") if body.get("json_data") is not None else str(body.get("json_text") or "")
                sync_res = mangadex_sync.sync_import_json(
                    raw_in,
                    conflict_mode=body.get("conflict_mode"),
                )
                plugins.emit_hook("sync_completed", "mangadex_json", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/anilist/connect":
                body = self.read_json_body()
                self.send_json(
                    anilist_sync.connect_with_token(
                        str(body.get("access_token") or body.get("code") or ""),
                        client_id=str(body.get("client_id") or ""),
                        client_secret=str(body.get("client_secret") or ""),
                        redirect_uri=str(body.get("redirect_uri") or f"http://127.0.0.1:{self._server_port()}/api/sync/anilist/callback"),
                    )
                )
            elif path == "/api/sync/anilist/disconnect":
                body = self.read_json_body()
                self.send_json(
                    anilist_sync.disconnect_anilist(
                        clear_client_id=bool(body.get("clear_client_id", False))
                    )
                )
            elif path == "/api/sync/anilist/test":
                self.send_json(anilist_sync.test_anilist_connection())
            elif path == "/api/sync/anilist/pull":
                body = self.read_json_body()
                sync_res = anilist_sync.sync_pull_from_anilist(
                    username=str(body.get("username") or ""),
                    include_anime=body.get("include_anime"),
                    include_manga=body.get("include_manga"),
                    conflict_mode=body.get("conflict_mode"),
                    include_synopsis=body.get("include_synopsis"),
                )
                plugins.emit_hook("sync_completed", "anilist_pull", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/anilist/push-all":
                sync_res = anilist_sync.push_all_to_anilist()
                plugins.emit_hook("sync_completed", "anilist_push_all", sync_res)
                self.send_json(sync_res)
            elif path == "/api/sync/anilist/import-json":
                body = self.read_json_body()
                raw_in = body.get("json_data") if body.get("json_data") is not None else str(body.get("json_text") or "")
                sync_res = anilist_sync.sync_import_json(
                    raw_in,
                    conflict_mode=body.get("conflict_mode"),
                )
                plugins.emit_hook("sync_completed", "anilist_json", sync_res)
                self.send_json(sync_res)
            elif path == "/api/backup/cloud/auto-run":
                self.send_json(cloud_backup.maybe_run_auto_cloud_backup())
            elif path == "/api/backup/cloud/gdrive/start":
                body = self.read_json_body()
                res = cloud_backup.start_gdrive_oauth(server_port=self._server_port())
                opened_info: dict[str, Any] = {"opened": False}
                if body.get("open_browser", True):
                    bcfg = db.load_browser_settings()
                    pref = str(bcfg.get("external_browser") or "system").strip().lower()
                    opened_info = browsers.open_url_in_browser(res["auth_url"], browser_id=pref, oauth_clean=False)
                self.send_json({"ok": True, **res, "opened_with": opened_info})
            elif path == "/api/backup/cloud/gdrive/disconnect":
                cloud_backup.disconnect_gdrive_oauth()
                cfg = cloud_backup.load_cloud_backup_settings()
                self.send_json({"ok": True, "settings": cloud_backup.mask_cloud_settings_for_ui(cfg, server_port=self._server_port())})
            elif path == "/api/logs/client":
                body = self.read_json_body()
                lvl = str(body.get("level") or "ERROR").strip().upper()
                msg = str(body.get("message") or "").strip()
                det = str(body.get("detail") or "").strip()
                if msg:
                    app_logger.log_event(lvl, "frontend", msg, detail=det)
                self.send_json({"ok": True})
            elif path == "/api/plugins/reload":
                res = plugins.load_enabled_plugins()
                self.send_json({**res, **plugins.list_plugins_payload()})
            elif path == "/api/plugins/install":
                body = self.read_json_body()
                fname = str(body.get("filename") or "").strip()
                b64 = str(body.get("content_base64") or "").strip()
                if "," in b64 and b64.startswith("data:"):
                    b64 = b64.split(",", 1)[1]
                if not fname or not b64:
                    raise ValueError("Eklenti dosya adı ve içeriği gerekli.")
                try:
                    raw_bytes = base64.b64decode(b64)
                except Exception as exc:
                    raise ValueError("Eklenti dosyası çözümlenemedi.") from exc
                self.send_json(plugins.install_uploaded_plugin(fname, raw_bytes), status=201)
            elif path == "/api/plugins/create-cosmetic":
                body = self.read_json_body()
                enable_after = body.get("enable_after", True) is not False
                manifest = body.get("manifest", body)
                self.send_json(plugins.save_cosmetic_plugin(manifest, enable_after=enable_after), status=201)
            elif path.startswith("/api/plugins/"):
                self._handle_plugin_post(path, urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query), self.read_json_body())
            elif path == "/api/shutdown":
                self.send_json({"ok": True, "message": "Uygulama kapatılıyor..."})
                threading.Thread(target=self._shutdown_server, daemon=True).start()
            else:
                self.send_json({"error": "Uç nokta bulunamadı."}, status=404)
        except ValueError as exc:
            app_logger.warning("http", f"POST {path} -> 400: {exc}")
            self._safe_send_error_json({"error": str(exc)}, status=400)
        except FileNotFoundError:
            self._safe_send_error_json({"error": "Bulunamadı."}, status=404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:
            app_logger.error("http", f"POST {path} -> 500: {exc}", detail=traceback.format_exc(limit=5))
            self._safe_send_error_json({"error": f"Sunucu hatası: {exc}"}, status=500)

    def do_PUT(self) -> None:
        path = self._normalize_api_path(urllib.parse.urlparse(self.path).path)
        try:
            if not self._validate_request_security(is_mutation=True):
                return
            if path.startswith("/api/entries/"):
                if path.endswith("/episodes/upsert"):
                    self.handle_upsert_episode(self._parse_entry_sub_id(path, "/episodes/upsert"), self.read_json_body())
                else:
                    self.handle_update_entry(self._parse_id(path, "/api/entries/"), self.read_json_body(), partial=False)
            elif path == "/api/tierlist":
                self.handle_save_tierlist(self.read_json_body())
            elif path == "/api/awards":
                self.handle_save_award_list(self.read_json_body())
            elif path == "/api/settings/search-engines":
                self.handle_save_search_engines(self.read_json_body())
            elif path == "/api/settings/widget":
                self.handle_save_widget_config(self.read_json_body())
            elif path == "/api/settings/episodes":
                self.handle_save_episode_settings(self.read_json_body())
            elif path == "/api/settings/covers":
                self.handle_save_cover_settings(self.read_json_body())
            elif path == "/api/settings/browsers":
                self.handle_save_browser_settings(self.read_json_body())
            elif path == "/api/settings/preferences":
                body = self.read_json_body()
                cleaned = db.sanitize_app_preferences(body.get("preferences", body))
                ts = db.now_iso()
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        conn.execute(
                            """
                            INSERT INTO settings (setting_key, value_json, updated_at)
                            VALUES ('app_preferences', ?, ?)
                            ON CONFLICT(setting_key) DO UPDATE SET
                                value_json = excluded.value_json,
                                updated_at = excluded.updated_at
                            """,
                            (json.dumps(cleaned, ensure_ascii=False), ts),
                        )
                        conn.commit()
                    finally:
                        conn.close()
                self.send_json({"ok": True, "preferences": cleaned})
            elif path == "/api/logs/settings":
                body = self.read_json_body()
                saved = app_logger.save_log_settings(body.get("settings", body))
                app_logger.info("system", f"Log ayarları güncellendi (seviye={saved['level']}, aktif={saved['enabled']}).")
                self.send_json({"ok": True, "settings": saved})
            elif path == "/api/updates/settings":
                body = self.read_json_body()
                saved = updater.save_update_settings(body.get("settings", body))
                self.send_json(updater._build_ui_response(saved, saved.get("cached_release"), cached=True))
            elif path == "/api/backup/cloud/settings":
                body = self.read_json_body()
                saved = cloud_backup.save_cloud_backup_settings(body.get("settings", body))
                self.send_json({"ok": True, "settings": cloud_backup.mask_cloud_settings_for_ui(saved, server_port=self._server_port())})
            elif path == "/api/settings/mal-api":
                body = self.read_json_body()
                saved = mal_sync.save_mal_api_settings(body.get("settings", body))
                self.send_json({"ok": True, "api": mal_sync.mask_mal_api_settings_for_ui(saved, server_port=self._server_port())})
            elif path == "/api/sync/hltb/settings":
                body = self.read_json_body()
                saved = hltb_sync.save_hltb_sync_settings(body.get("settings", body))
                self.send_json({"ok": True, "settings": saved, **hltb_sync.get_hltb_sync_status()})
            elif path == "/api/sync/mangadex/settings":
                body = self.read_json_body()
                raw_cfg = body.get("settings", body)
                if isinstance(raw_cfg, dict):
                    safe_patch = {
                        k: v for k, v in raw_cfg.items()
                        if k not in ("access_token", "refresh_token", "token_expires_at", "password")
                        and not (k in ("client_id", "client_secret") and not str(v or "").strip())
                    }
                    mangadex_sync.save_mangadex_settings(safe_patch)
                self.send_json(mangadex_sync.get_mangadex_sync_status())
            elif path == "/api/sync/anilist/settings":
                body = self.read_json_body()
                raw_cfg = body.get("settings", body)
                if isinstance(raw_cfg, dict):
                    safe_patch = {
                        k: v for k, v in raw_cfg.items()
                        if k not in ("access_token",)
                        and not (k == "client_secret" and not str(v or "").strip())
                    }
                    anilist_sync.save_anilist_settings(safe_patch)
                st = anilist_sync.get_anilist_sync_status()
                st["callback_url"] = f"http://127.0.0.1:{self._server_port()}/api/sync/anilist/callback"
                self.send_json(st)
            elif path.startswith("/api/gifs/"):
                self.handle_update_gif(self._parse_id(path, "/api/gifs/"), self.read_json_body(), partial=False)
            elif path.startswith("/api/dramas/"):
                did = self._parse_id(path, "/api/dramas/")
                upd_drama = dramas_svc.update_drama(did, self.read_json_body())
                plugins.emit_hook("drama_updated", "updated", upd_drama)
                self.send_json({"drama": upd_drama})
            elif path.startswith("/api/drama-events/"):
                ev_id = self._parse_id(path, "/api/drama-events/")
                upd_ev = dramas_svc.update_drama_event(ev_id, self.read_json_body())
                plugins.emit_hook("drama_updated", "event_updated", upd_ev)
                self.send_json({"event": upd_ev})
            elif path.startswith("/api/calendar/events/"):
                eid = self._parse_id(path, "/api/calendar/events/")
                upd_cal = calendar.update_calendar_event(eid, self.read_json_body())
                plugins.emit_hook("calendar_updated", "updated", upd_cal)
                self.send_json({"event": upd_cal})
            elif path == "/api/plugins/security":
                body = self.read_json_body()
                self.send_json(plugins.set_plugins_safe_mode(bool(body.get("safe_mode", False))))
            elif path.startswith("/api/plugins/"):
                self._handle_plugin_put(path, urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query), self.read_json_body())
            else:
                self.send_json({"error": "Uç nokta bulunamadı."}, status=404)
        except ValueError as exc:
            app_logger.warning("http", f"PUT {path} -> 400: {exc}")
            self.send_json({"error": str(exc)}, status=400)
        except FileNotFoundError:
            self.send_json({"error": "Kayıt bulunamadı."}, status=404)
        except Exception as exc:
            app_logger.error("http", f"PUT {path} -> 500: {exc}", detail=traceback.format_exc(limit=5))
            self.send_json({"error": f"Sunucu hatası: {exc}"}, status=500)

    def do_PATCH(self) -> None:
        path = self._normalize_api_path(urllib.parse.urlparse(self.path).path)
        try:
            if not self._validate_request_security(is_mutation=True):
                return
            if path.startswith("/api/entries/"):
                self.handle_update_entry(self._parse_id(path, "/api/entries/"), self.read_json_body(), partial=True)
            elif path.startswith("/api/gifs/"):
                self.handle_update_gif(self._parse_id(path, "/api/gifs/"), self.read_json_body(), partial=True)
            elif path.startswith("/api/dramas/"):
                did = self._parse_id(path, "/api/dramas/")
                upd_drama = dramas_svc.update_drama(did, self.read_json_body())
                plugins.emit_hook("drama_updated", "updated", upd_drama)
                self.send_json({"drama": upd_drama})
            elif path.startswith("/api/drama-events/"):
                ev_id = self._parse_id(path, "/api/drama-events/")
                upd_ev = dramas_svc.update_drama_event(ev_id, self.read_json_body())
                plugins.emit_hook("drama_updated", "event_updated", upd_ev)
                self.send_json({"event": upd_ev})
            else:
                self.send_json({"error": "Uç nokta bulunamadı."}, status=404)
        except ValueError as exc:
            self.send_json({"error": str(exc)}, status=400)
        except FileNotFoundError:
            self.send_json({"error": "Kayıt bulunamadı."}, status=404)
        except Exception as exc:
            self.send_json({"error": f"Sunucu hatası: {exc}"}, status=500)

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = self._normalize_api_path(parsed.path)
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if not self._validate_request_security(is_mutation=True):
                return
            if path.startswith("/api/entries/"):
                if path.endswith("/episodes"):
                    self.handle_delete_episodes(self._parse_entry_sub_id(path, "/episodes"), qs)
                else:
                    self.handle_delete_entry(self._parse_id(path, "/api/entries/"))
            elif path.startswith("/api/gifs/"):
                self.handle_delete_gif(self._parse_id(path, "/api/gifs/"))
            elif path.startswith("/api/dramas/"):
                did = self._parse_id(path, "/api/dramas/")
                dramas_svc.delete_drama(did)
                plugins.emit_hook("drama_updated", "deleted", {"id": did})
                self.send_json({"ok": True, "deleted_id": did})
            elif path.startswith("/api/drama-events/"):
                ev_id = self._parse_id(path, "/api/drama-events/")
                dramas_svc.delete_drama_event(ev_id)
                plugins.emit_hook("drama_updated", "event_deleted", {"id": ev_id})
                self.send_json({"ok": True, "deleted_id": ev_id})
            elif path.startswith("/api/calendar/events/"):
                eid = self._parse_id(path, "/api/calendar/events/")
                calendar.delete_calendar_event(eid)
                plugins.emit_hook("calendar_updated", "deleted", {"id": eid})
                self.send_json({"ok": True, "deleted_id": eid})
            elif path == "/api/tierlist":
                list_key = (qs.get("key", [""])[0] or "").strip()
                if not list_key:
                    raise ValueError("Liste anahtarı gerekli.")
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        conn.execute("DELETE FROM tier_lists WHERE list_key = ?", (list_key,))
                        conn.commit()
                    finally:
                        conn.close()
                self.send_json({"ok": True})
            elif path == "/api/awards":
                list_key = (qs.get("key", [""])[0] or "").strip()
                if not list_key:
                    raise ValueError("Liste anahtarı gerekli.")
                with db.DB_LOCK:
                    conn = db.get_db()
                    try:
                        conn.execute("DELETE FROM award_lists WHERE list_key = ?", (list_key,))
                        conn.commit()
                    finally:
                        conn.close()
                self.send_json({"ok": True})
            elif path.startswith("/api/plugins/"):
                self._handle_plugin_delete(path, qs)
            else:
                self.send_json({"error": "Uç nokta bulunamadı."}, status=404)
        except ValueError as exc:
            self.send_json({"error": str(exc)}, status=400)
        except FileNotFoundError:
            self.send_json({"error": "Kayıt bulunamadı."}, status=404)
        except Exception as exc:
            self.send_json({"error": f"Sunucu hatası: {exc}"}, status=500)

    # -------------------- Entries Handlers --------------------

    def handle_list_entries(self) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                rows = conn.execute("SELECT * FROM entries ORDER BY updated_at DESC, id DESC").fetchall()
                ep_rows = conn.execute(
                    """
                    SELECT entry_id,
                           COUNT(*) AS ep_total,
                           SUM(CASE WHEN rating > 0 THEN 1 ELSE 0 END) AS ep_rated,
                           AVG(CASE WHEN rating > 0 THEN rating ELSE NULL END) AS ep_avg
                    FROM episodes GROUP BY entry_id
                    """
                ).fetchall()
            finally:
                conn.close()
        ep_map = {
            r["entry_id"]: {
                "episode_count": int(r["ep_total"] or 0),
                "episode_rated_count": int(r["ep_rated"] or 0),
                "episode_avg_rating": round(float(r["ep_avg"]), 2) if r["ep_avg"] is not None else 0,
            }
            for r in ep_rows
        }
        out = []
        for r in rows:
            d = db.row_to_dict(r)
            d.update(ep_map.get(r["id"], {"episode_count": 0, "episode_rated_count": 0, "episode_avg_rating": 0}))
            out.append(d)
        self.send_json({"entries": out})

    def handle_get_entry(self, entry_id: int) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
            finally:
                conn.close()
        if not row:
            raise FileNotFoundError()
        self.send_json({"entry": db.row_to_dict(row)})

    def handle_create_entry(self, body: dict[str, Any]) -> None:
        hooked_body = plugins.apply_entry_before_save_hook(body if isinstance(body, dict) else {}, is_create=True)
        clean = db.sanitize_entry_payload(hooked_body, partial=False)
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
        entry_dict = db.row_to_dict(row)
        mal_sync.maybe_auto_push_entry_async(entry_dict)
        mangadex_sync.maybe_auto_push_entry_async(entry_dict)
        anilist_sync.maybe_auto_push_entry_async(entry_dict)
        plugins.emit_hook("entry_created", entry_dict)
        self.send_json({"entry": entry_dict}, status=201)

    def handle_update_entry(self, entry_id: int, body: dict[str, Any], partial: bool) -> None:
        hooked_body = plugins.apply_entry_before_save_hook(body if isinstance(body, dict) else {}, is_create=False)
        clean = db.sanitize_entry_payload(hooked_body, partial=partial)
        if not clean:
            raise ValueError("Güncellenecek alan yok.")
        clean["updated_at"] = db.now_iso()
        cols = ", ".join(f"{k} = ?" for k in clean.keys())
        vals = list(clean.values()) + [entry_id]
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                if not conn.execute("SELECT id FROM entries WHERE id = ?", (entry_id,)).fetchone():
                    raise FileNotFoundError()
                conn.execute(f"UPDATE entries SET {cols} WHERE id = ?", vals)
                conn.commit()
                row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
            finally:
                conn.close()
        entry_dict = db.row_to_dict(row)
        mal_sync.maybe_auto_push_entry_async(entry_dict)
        mangadex_sync.maybe_auto_push_entry_async(entry_dict)
        anilist_sync.maybe_auto_push_entry_async(entry_dict)
        plugins.emit_hook("entry_updated", entry_dict)
        self.send_json({"entry": entry_dict})

    def handle_delete_entry(self, entry_id: int) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
                conn.commit()
            finally:
                conn.close()
        plugins.emit_hook("entry_deleted", entry_id)
        self.send_json({"ok": True, "deleted_id": entry_id})

    # -------------------- Tier Lists & Awards --------------------

    def handle_get_tierlist(self, list_key: str) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                row = conn.execute("SELECT * FROM tier_lists WHERE list_key = ?", (list_key,)).fetchone()
            finally:
                conn.close()
        if not row:
            self.send_json(
                {
                    "list_key": list_key,
                    "title": "",
                    "tiers": config.DEFAULT_TIERS,
                    "placements": {t["id"]: [] for t in config.DEFAULT_TIERS},
                    "exists": False,
                }
            )
            return
        self.send_json(
            {
                "list_key": row["list_key"],
                "title": row["title"],
                "tiers": json.loads(row["tiers_json"]),
                "placements": json.loads(row["placements_json"]),
                "updated_at": row["updated_at"],
                "exists": True,
            }
        )

    def handle_list_tierlists(self) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                rows = conn.execute("SELECT list_key, title, updated_at FROM tier_lists ORDER BY updated_at DESC").fetchall()
            finally:
                conn.close()
        self.send_json({"tier_lists": [dict(r) for r in rows]})

    def handle_save_tierlist(self, body: dict[str, Any]) -> None:
        list_key = str(body.get("list_key", "")).strip()
        if not list_key:
            raise ValueError("list_key gerekli.")
        title = str(body.get("title", "")).strip()[:160]
        tiers = body.get("tiers") or config.DEFAULT_TIERS
        placements = body.get("placements") or {}
        if not isinstance(tiers, list) or not isinstance(placements, dict):
            raise ValueError("Geçersiz tier list formatı.")
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute(
                    """
                    INSERT INTO tier_lists (list_key, title, tiers_json, placements_json, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(list_key) DO UPDATE SET
                        title = excluded.title,
                        tiers_json = excluded.tiers_json,
                        placements_json = excluded.placements_json,
                        updated_at = excluded.updated_at
                    """,
                    (list_key, title, json.dumps(tiers, ensure_ascii=False), json.dumps(placements, ensure_ascii=False), ts),
                )
                conn.commit()
            finally:
                conn.close()
        self.send_json({"ok": True, "list_key": list_key, "updated_at": ts})

    def handle_get_award_list(self, list_key: str) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                row = conn.execute("SELECT * FROM award_lists WHERE list_key = ?", (list_key,)).fetchone()
            finally:
                conn.close()
        if not row:
            self.send_json({"list_key": list_key, "title": "", "subtitle": "", "awards": [], "exists": False})
            return
        self.send_json(
            {
                "list_key": row["list_key"],
                "title": row["title"],
                "subtitle": row["subtitle"] or "",
                "awards": json.loads(row["awards_json"]),
                "updated_at": row["updated_at"],
                "exists": True,
            }
        )

    def handle_list_award_lists(self) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                rows = conn.execute(
                    "SELECT list_key, title, subtitle, updated_at FROM award_lists ORDER BY updated_at DESC"
                ).fetchall()
            finally:
                conn.close()
        self.send_json({"award_lists": [dict(r) for r in rows]})

    def handle_save_award_list(self, body: dict[str, Any]) -> None:
        list_key = str(body.get("list_key", "")).strip()[:120]
        if not list_key:
            raise ValueError("list_key gerekli.")
        title = str(body.get("title", "")).strip()[:160]
        subtitle = str(body.get("subtitle", "")).strip()[:240]
        awards = body.get("awards")
        if not isinstance(awards, list):
            raise ValueError("Geçersiz ödül listesi formatı.")

        clean_awards: list[dict[str, Any]] = []
        for idx, item in enumerate(awards):
            if not isinstance(item, dict):
                continue
            atitle = str(item.get("title") or "").strip()[:120]
            if not atitle:
                continue
            def _clean_award_ref(raw_ref: Any) -> int | str | None:
                if isinstance(raw_ref, int):
                    return raw_ref
                if isinstance(raw_ref, str):
                    s = raw_ref.strip()
                    if s.isdigit():
                        return int(s)
                    if re.fullmatch(r"drama:\d+", s):
                        return s
                return None

            winner_id = _clean_award_ref(item.get("winner_id"))
            nominees_raw = item.get("nominee_ids") or []
            nominee_ids = [
                ref for ref in (_clean_award_ref(n) for n in nominees_raw) if ref is not None
            ] if isinstance(nominees_raw, list) else []
            clean_awards.append(
                {
                    "id": str(item.get("id") or f"aw_{idx}_{int(time.time())}").strip()[:64],
                    "title": atitle,
                    "icon": str(item.get("icon") or "🏆").strip()[:12],
                    "winner_id": winner_id,
                    "nominee_ids": nominee_ids,
                    "note": str(item.get("note") or "").strip()[:1000],
                }
            )
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute(
                    """
                    INSERT INTO award_lists (list_key, title, subtitle, awards_json, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(list_key) DO UPDATE SET
                        title = excluded.title,
                        subtitle = excluded.subtitle,
                        awards_json = excluded.awards_json,
                        updated_at = excluded.updated_at
                    """,
                    (list_key, title, subtitle, json.dumps(clean_awards, ensure_ascii=False), ts),
                )
                conn.commit()
            finally:
                conn.close()
        self.send_json({"ok": True, "list_key": list_key, "updated_at": ts})

    # -------------------- Settings Handlers --------------------

    def handle_get_search_engines(self) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                row = conn.execute("SELECT value_json, updated_at FROM settings WHERE setting_key = 'search_engines'").fetchone()
            finally:
                conn.close()
        if not row:
            self.send_json({"search_engines": config.DEFAULT_SEARCH_ENGINES, "defaults": config.DEFAULT_SEARCH_ENGINES, "custom": False})
            return
        saved = json.loads(row["value_json"])
        merged = {cat: saved.get(cat, config.DEFAULT_SEARCH_ENGINES[cat]) for cat in config.VALID_CATEGORIES}
        self.send_json({"search_engines": merged, "defaults": config.DEFAULT_SEARCH_ENGINES, "updated_at": row["updated_at"], "custom": True})

    def handle_save_search_engines(self, body: dict[str, Any]) -> None:
        cleaned = db.sanitize_search_engines(body.get("search_engines"))
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute(
                    """
                    INSERT INTO settings (setting_key, value_json, updated_at)
                    VALUES ('search_engines', ?, ?)
                    ON CONFLICT(setting_key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                    """,
                    (json.dumps(cleaned, ensure_ascii=False), ts),
                )
                conn.commit()
            finally:
                conn.close()
        self.send_json({"ok": True, "search_engines": cleaned, "updated_at": ts})

    def handle_get_widget_config(self) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                row = conn.execute("SELECT value_json, updated_at FROM settings WHERE setting_key = 'widget_config'").fetchone()
            finally:
                conn.close()
        if not row:
            self.send_json({"config": config.DEFAULT_WIDGET_CONFIG, "defaults": config.DEFAULT_WIDGET_CONFIG})
            return
        self.send_json({"config": db.sanitize_widget_config(json.loads(row["value_json"])), "defaults": config.DEFAULT_WIDGET_CONFIG, "updated_at": row["updated_at"]})

    def handle_save_widget_config(self, body: dict[str, Any]) -> None:
        clean = db.sanitize_widget_config(body.get("config", body))
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute(
                    """
                    INSERT INTO settings (setting_key, value_json, updated_at)
                    VALUES ('widget_config', ?, ?)
                    ON CONFLICT(setting_key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                    """,
                    (json.dumps(clean, ensure_ascii=False), ts),
                )
                conn.commit()
            finally:
                conn.close()
        self.send_json({"ok": True, "config": clean, "updated_at": ts})

    def handle_get_episode_settings(self) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                cfg = db.load_episode_settings(conn)
            finally:
                conn.close()
        self.send_json({"settings": cfg, "has_tmdb_key": bool(cfg["tmdb_api_key"])})

    def handle_save_episode_settings(self, body: dict[str, Any]) -> None:
        clean = db.sanitize_episode_settings(body.get("settings", body))
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute(
                    """
                    INSERT INTO settings (setting_key, value_json, updated_at)
                    VALUES ('episode_settings', ?, ?)
                    ON CONFLICT(setting_key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                    """,
                    (json.dumps(clean, ensure_ascii=False), ts),
                )
                conn.commit()
            finally:
                conn.close()
        self.send_json({"ok": True, "settings": clean, "has_tmdb_key": bool(clean["tmdb_api_key"]), "updated_at": ts})

    def handle_get_cover_settings(self) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                cfg = db.load_cover_settings(conn)
            finally:
                conn.close()
        self.send_json({"settings": cfg, "has_steamgriddb_key": bool(cfg["steamgriddb_api_key"])})

    def handle_save_cover_settings(self, body: dict[str, Any]) -> None:
        clean = db.sanitize_cover_settings(body.get("settings", body))
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute(
                    """
                    INSERT INTO settings (setting_key, value_json, updated_at)
                    VALUES ('cover_settings', ?, ?)
                    ON CONFLICT(setting_key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                    """,
                    (json.dumps(clean, ensure_ascii=False), ts),
                )
                conn.commit()
            finally:
                conn.close()
        self.send_json({"ok": True, "settings": clean, "has_steamgriddb_key": bool(clean["steamgriddb_api_key"]), "updated_at": ts})

    def handle_get_browser_settings(self) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                cfg = db.load_browser_settings(conn)
            finally:
                conn.close()
        self.send_json(
            {
                "settings": cfg,
                "defaults": config.DEFAULT_BROWSER_SETTINGS,
                "installed_browsers": browsers.detect_installed_browsers(),
                "default_browser_hint": browsers.detect_default_browser_hint(),
                "has_pywebview": browsers.has_pywebview(),
            }
        )

    def handle_save_browser_settings(self, body: dict[str, Any]) -> None:
        clean = db.sanitize_browser_settings(body.get("settings", body))
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute(
                    """
                    INSERT INTO settings (setting_key, value_json, updated_at)
                    VALUES ('browser_settings', ?, ?)
                    ON CONFLICT(setting_key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                    """,
                    (json.dumps(clean, ensure_ascii=False), ts),
                )
                conn.commit()
            finally:
                conn.close()
        self.send_json({"ok": True, "settings": clean, "updated_at": ts})

    # -------------------- Episodes Handlers --------------------

    def handle_list_episodes(self, entry_id: int) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                payload = episodes.build_episodes_payload(conn, entry_id)
            finally:
                conn.close()
        self.send_json(payload)

    def handle_upsert_episode(self, entry_id: int, body: dict[str, Any]) -> None:
        try:
            season = max(1, min(99, int(body.get("season", 1))))
            ep_num = max(1, min(5000, int(body.get("episode_number", 1))))
        except (TypeError, ValueError) as exc:
            raise ValueError("Geçersiz sezon veya bölüm numarası.") from exc
        title = str(body.get("title") or "").strip()[:160]
        try:
            rating = round(max(0.0, min(10.0, float(body.get("rating") or 0))), 1)
        except (TypeError, ValueError):
            rating = 0.0
        watched = 1 if (body.get("watched") or (rating > 0 and "watched" not in body)) else 0
        note = str(body.get("note") or "").strip()[:1000]
        air_date = db.parse_flexible_date(body.get("air_date"))
        try:
            runtime = max(0, min(600, int(body.get("runtime") or 0)))
        except (TypeError, ValueError):
            runtime = 0
        is_filler = 1 if body.get("is_filler") else 0
        is_recap = 1 if body.get("is_recap") else 0
        is_favorite = 1 if body.get("is_favorite") else 0
        sub_ratings_json = json.dumps(db.sanitize_episode_sub_ratings(body.get("sub_ratings")), ensure_ascii=False)
        raw_tags = str(body.get("tags") or "").strip()
        ep_tags = ", ".join(t.strip() for t in raw_tags.split(",") if t.strip())[:240]
        is_spoiler = 1 if body.get("is_spoiler") else 0
        sync_progress = bool(body.get("sync_progress", False))
        ts = db.now_iso()

        with db.DB_LOCK:
            conn = db.get_db()
            try:
                if not conn.execute("SELECT id FROM entries WHERE id = ?", (entry_id,)).fetchone():
                    raise FileNotFoundError()
                conn.execute(
                    """
                    INSERT INTO episodes (
                        entry_id, season, episode_number, title, rating, watched, note,
                        air_date, runtime, is_filler, is_recap, is_favorite, sub_ratings_json, tags, is_spoiler, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(entry_id, season, episode_number) DO UPDATE SET
                        title = excluded.title, rating = excluded.rating, watched = excluded.watched,
                        note = excluded.note, air_date = excluded.air_date, runtime = excluded.runtime,
                        is_filler = excluded.is_filler, is_recap = excluded.is_recap,
                        is_favorite = excluded.is_favorite, sub_ratings_json = excluded.sub_ratings_json,
                        tags = excluded.tags, is_spoiler = excluded.is_spoiler, updated_at = excluded.updated_at
                    """,
                    (
                        entry_id, season, ep_num, title, rating, watched, note,
                        air_date, runtime, is_filler, is_recap, is_favorite, sub_ratings_json, ep_tags, is_spoiler, ts,
                    ),
                )
                if sync_progress:
                    episodes.sync_entry_progress_from_episodes(conn, entry_id)
                conn.commit()
                payload = episodes.build_episodes_payload(conn, entry_id)
            finally:
                conn.close()
        plugins.emit_hook("episode_updated", entry_id, {"action": "upsert", "summary": payload.get("summary")})
        self.send_json({"ok": True, **payload})

    def handle_bulk_episodes(self, entry_id: int, body: dict[str, Any]) -> None:
        ts = db.now_iso()
        added = 0
        to_insert: list[tuple[int, int, str]] = []
        if isinstance(body.get("episodes"), list):
            for item in body["episodes"][:1000]:
                if not isinstance(item, dict):
                    continue
                try:
                    to_insert.append((max(1, min(99, int(item.get("season", 1)))), max(1, min(5000, int(item.get("episode_number", 1)))), str(item.get("title") or "").strip()[:160]))
                except (TypeError, ValueError):
                    continue
        else:
            try:
                season = max(1, min(99, int(body.get("season", 1))))
                count = max(1, min(500, int(body.get("count", 12))))
                start_num = max(1, min(4500, int(body.get("start_number", 1))))
            except (TypeError, ValueError) as exc:
                raise ValueError("Geçersiz sezon/bölüm sayısı.") from exc
            to_insert = [(season, n, "") for n in range(start_num, start_num + count)]

        with db.DB_LOCK:
            conn = db.get_db()
            try:
                if not conn.execute("SELECT id FROM entries WHERE id = ?", (entry_id,)).fetchone():
                    raise FileNotFoundError()
                for s, n, t in to_insert:
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO episodes (entry_id, season, episode_number, title, rating, watched, note, updated_at) VALUES (?, ?, ?, ?, 0, 0, '', ?)",
                        (entry_id, s, n, t, ts),
                    )
                    if cur.rowcount > 0:
                        added += 1
                    elif t:
                        conn.execute(
                            "UPDATE episodes SET title = ? WHERE entry_id = ? AND season = ? AND episode_number = ? AND (title IS NULL OR title = '')",
                            (t, entry_id, s, n),
                        )
                conn.commit()
                payload = episodes.build_episodes_payload(conn, entry_id)
            finally:
                conn.close()
        plugins.emit_hook("episode_updated", entry_id, {"action": "bulk", "added": added, "summary": payload.get("summary")})
        self.send_json({"ok": True, "added": added, **payload})

    def handle_mark_episodes_up_to(self, entry_id: int, body: dict[str, Any]) -> None:
        try:
            season = max(1, int(body.get("season", 1)))
            ep_num = max(1, int(body.get("episode_number", 1)))
        except (TypeError, ValueError) as exc:
            raise ValueError("Geçersiz sezon veya bölüm numarası.") from exc
        sync_progress = bool(body.get("sync_progress", True))
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                if not conn.execute("SELECT id FROM entries WHERE id = ?", (entry_id,)).fetchone():
                    raise FileNotFoundError()
                conn.execute(
                    "UPDATE episodes SET watched = 1, updated_at = ? WHERE entry_id = ? AND (season < ? OR (season = ? AND episode_number <= ?))",
                    (ts, entry_id, season, season, ep_num),
                )
                if sync_progress:
                    episodes.sync_entry_progress_from_episodes(conn, entry_id)
                conn.commit()
                payload = episodes.build_episodes_payload(conn, entry_id)
            finally:
                conn.close()
        plugins.emit_hook("episode_updated", entry_id, {"action": "mark_up_to", "season": season, "episode_number": ep_num})
        self.send_json({"ok": True, **payload})

    def handle_fetch_online_episodes(self, entry_id: int, body: dict[str, Any] | None = None) -> None:
        opts = body if isinstance(body, dict) else {}
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
                saved_cfg = db.load_episode_settings(conn)
            finally:
                conn.close()
        if not row:
            raise FileNotFoundError()
        entry = db.row_to_dict(row)
        if entry["category"] not in ("series", "anime"):
            raise ValueError("Bölüm çekme sadece Diziler ve Animeler için desteklenir.")

        fetch_titles = bool(opts.get("fetch_titles", saved_cfg["fetch_titles"]))
        fetch_dates = bool(opts.get("fetch_dates_runtime", saved_cfg["fetch_dates_runtime"]))
        fetch_filler = bool(opts.get("fetch_filler", saved_cfg["fetch_filler"]))
        overwrite_titles = bool(opts.get("overwrite_titles", False))
        source = str(opts.get("source") or "auto").strip()
        if source not in ("auto", "free", "tmdb"):
            source = "auto"

        tmdb_key = saved_cfg.get("tmdb_api_key", "")
        tmdb_lang = saved_cfg.get("tmdb_language", "tr-TR")
        if source == "tmdb" and not tmdb_key:
            raise ValueError("TMDB seçili ama Ayarlar'da TMDB API Key girilmemiş.")

        try:
            source_used, fetched = episodes.fetch_online_episodes(
                entry["category"], entry["title"], entry.get("external_id", ""),
                tmdb_api_key=tmdb_key, tmdb_language=tmdb_lang, source=source,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ValueError(f"İnternetten bölüm listesi çekilemedi: {exc}") from exc

        if not fetched:
            raise ValueError("Bu yapım için internetten bölüm listesi bulunamadı. Elle '+ Sezon/Bölüm Ekle' kullanabilirsin.")

        ts = db.now_iso()
        added = updated_meta = 0
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                for ep in fetched:
                    ep_title = ep.get("title", "") if fetch_titles else ""
                    ep_air = ep.get("air_date", "") if fetch_dates else ""
                    ep_rt = int(ep.get("runtime") or 0) if fetch_dates else 0
                    ep_fill = 1 if (fetch_filler and ep.get("is_filler")) else 0
                    ep_recap = 1 if (fetch_filler and ep.get("is_recap")) else 0
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO episodes (
                            entry_id, season, episode_number, title, rating, watched, note,
                            air_date, runtime, is_filler, is_recap, updated_at
                        ) VALUES (?, ?, ?, ?, 0, 0, '', ?, ?, ?, ?, ?)
                        """,
                        (entry_id, ep["season"], ep["episode_number"], ep_title, ep_air, ep_rt, ep_fill, ep_recap, ts),
                    )
                    if cur.rowcount > 0:
                        added += 1
                    else:
                        updates, params = [], []
                        if fetch_titles and ep_title:
                            updates.append("title = ?" if overwrite_titles else "title = CASE WHEN title IS NULL OR title = '' THEN ? ELSE title END")
                            params.append(ep_title)
                        if fetch_dates:
                            if ep_air:
                                updates.append("air_date = CASE WHEN air_date IS NULL OR air_date = '' THEN ? ELSE air_date END")
                                params.append(ep_air)
                            if ep_rt > 0:
                                updates.append("runtime = CASE WHEN runtime IS NULL OR runtime = 0 THEN ? ELSE runtime END")
                                params.append(ep_rt)
                        if fetch_filler and (ep_fill or ep_recap):
                            updates.extend(["is_filler = CASE WHEN ? = 1 THEN 1 ELSE is_filler END", "is_recap = CASE WHEN ? = 1 THEN 1 ELSE is_recap END"])
                            params.extend([ep_fill, ep_recap])
                        if updates:
                            params.extend([entry_id, ep["season"], ep["episode_number"]])
                            u = conn.execute(f"UPDATE episodes SET {', '.join(updates)} WHERE entry_id = ? AND season = ? AND episode_number = ?", params)
                            if u.rowcount > 0:
                                updated_meta += 1
                conn.commit()
                payload = episodes.build_episodes_payload(conn, entry_id)
            finally:
                conn.close()
        self.send_json({"ok": True, "source": source_used, "added": added, "updated_titles": updated_meta, "fetched": len(fetched), **payload})

    def handle_delete_episodes(self, entry_id: int, qs: dict[str, list[str]]) -> None:
        clear_all = (qs.get("all", [""])[0] or "").strip() == "1"
        season_raw = (qs.get("season", [""])[0] or "").strip()
        ep_raw = (qs.get("episode", [""])[0] or "").strip()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                if not conn.execute("SELECT id FROM entries WHERE id = ?", (entry_id,)).fetchone():
                    raise FileNotFoundError()
                if clear_all:
                    conn.execute("DELETE FROM episodes WHERE entry_id = ?", (entry_id,))
                elif season_raw.isdigit() and ep_raw.isdigit():
                    conn.execute("DELETE FROM episodes WHERE entry_id = ? AND season = ? AND episode_number = ?", (entry_id, int(season_raw), int(ep_raw)))
                elif season_raw.isdigit():
                    conn.execute("DELETE FROM episodes WHERE entry_id = ? AND season = ?", (entry_id, int(season_raw)))
                else:
                    raise ValueError("Silinecek sezon veya bölüm belirtilmedi.")
                conn.commit()
                payload = episodes.build_episodes_payload(conn, entry_id)
            finally:
                conn.close()
        self.send_json({"ok": True, **payload})

    # -------------------- MAL Sync Handlers --------------------

    def handle_mal_sync_username(self, body: dict[str, Any]) -> None:
        username = str(body.get("username") or "").strip()
        include_anime = body.get("include_anime", True) is not False
        include_manga = body.get("include_manga", True) is not False
        mode = str(body.get("mode") or "smart").strip()
        res = mal_sync.sync_mal_smart_pull(
            username,
            include_anime=include_anime,
            include_manga=include_manga,
            mode=mode,
        )
        plugins.emit_hook("sync_completed", "mal_pull", res)
        self.send_json(res)

    def handle_mal_oauth_callback(self, qs: dict[str, list[str]]) -> None:
        status, html_bytes = mal_sync.render_mal_oauth_callback_http_response(qs)
        if status == 200:
            mal_sync._schedule_ephemeral_listener_shutdown(0.2)
        self.send_bytes(html_bytes, "text/html; charset=utf-8", status=status)

    def handle_mal_sync_xml(self, body: dict[str, Any]) -> None:
        b64 = str(body.get("content_base64") or "").strip()
        mode = str(body.get("mode") or "smart").strip()
        mode = mode if mode in ("smart", "add_only") else "smart"
        if not b64:
            raise ValueError("Dosya içeriği boş.")
        if "," in b64 and b64.startswith("data:"):
            b64 = b64.split(",", 1)[1]
        try:
            raw_bytes = base64.b64decode(b64)
        except Exception as exc:
            raise ValueError("Dosya çözümlenemedi.") from exc
        media_type, items = mal_sync.parse_mal_xml_bytes(raw_bytes)
        stats = mal_sync.sync_external_items(items, mode=mode)
        mal_sync.save_mal_sync_meta(source=f"xml:{media_type}")
        out = {"ok": True, "media_type": media_type, **stats}
        plugins.emit_hook("sync_completed", f"mal_xml:{media_type}", out)
        self.send_json(out)

    # -------------------- Plugin System Handlers --------------------

    def _serve_anilist_oauth_callback(self) -> None:
        """Implicit (#access_token=...) veya Authorization Code (?code=...) dönüşünü otomatik yakalayıp arka uca bağlar."""
        cb_url = f"http://127.0.0.1:{self._server_port()}/api/sync/anilist/callback"
        csrf_js = json.dumps(SESSION_CSRF_TOKEN)
        cb_js = json.dumps(cb_url)
        html_doc = f"""<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <title>AniList Bağlantısı — Medya Günlüğü</title>
  <style>
    body {{ font-family: 'Segoe UI', system-ui, sans-serif; background: #090d16; color: #f1f5f9; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; padding: 20px; }}
    .box {{ max-width: 480px; width: 100%; background: #141d2f; border: 1px solid #334155; border-radius: 14px; padding: 24px; box-shadow: 0 18px 40px rgba(0,0,0,0.45); }}
    h2 {{ margin: 0 0 10px; font-size: 18px; color: #38bdf8; }}
    p {{ margin: 0; font-size: 14px; line-height: 1.5; color: #cbd5e1; }}
    .ok {{ color: #34d399; font-weight: 600; }}
    .err {{ color: #f87171; font-weight: 600; }}
  </style>
</head>
<body>
  <div class="box">
    <h2>AniList Bağlantısı</h2>
    <p id="msg">AniList oturumu doğrulanıyor, lütfen bekle...</p>
  </div>
  <script>
    (async () => {{
      const msg = document.getElementById("msg");
      const hashParams = new URLSearchParams((window.location.hash || "").replace(/^#/, ""));
      const queryParams = new URLSearchParams(window.location.search || "");
      const token = hashParams.get("access_token") || "";
      const code = queryParams.get("code") || "";
      const err = hashParams.get("error_description") || queryParams.get("error_description") || hashParams.get("error") || queryParams.get("error") || "";
      if (err) {{
        msg.className = "err";
        msg.textContent = "AniList izin vermedi: " + err;
        return;
      }}
      if (!token && !code) {{
        msg.className = "err";
        msg.textContent = "URL içinde access_token veya code bulunamadı. Uygulamadan tekrar 'AniList ile Tek Tıkla Bağlan' butonuna bas.";
        return;
      }}
      try {{
        const res = await fetch("/api/sync/anilist/connect", {{
          method: "POST",
          headers: {{
            "Content-Type": "application/json",
            "X-Medya-Token": {csrf_js}
          }},
          body: JSON.stringify({{
            access_token: token,
            code: code,
            redirect_uri: {cb_js}
          }})
        }});
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
        msg.className = "ok";
        msg.textContent = (data.message || "AniList hesabı bağlandı!") + " Bu sekmeyi kapatıp Medya Günlüğü'ne dönebilirsin.";
        if (window.history && window.history.replaceState) {{
          window.history.replaceState(null, "", "/api/sync/anilist/callback");
        }}
      }} catch (e) {{
        msg.className = "err";
        msg.textContent = "Bağlantı hatası: " + (e.message || e);
      }}
    }})();
  </script>
</body>
</html>"""
        self.send_bytes(html_doc.encode("utf-8"), "text/html; charset=utf-8", status=200)

    def _split_plugin_path(self, path: str) -> tuple[str, str]:
        rest = path.removeprefix("/api/plugins/").strip("/")
        if not rest:
            raise FileNotFoundError()
        parts = rest.split("/", 1)
        return parts[0], (parts[1] if len(parts) > 1 else "")

    def _handle_plugin_get(self, path: str, qs: dict[str, list[str]]) -> None:
        pid, sub = self._split_plugin_path(path)
        if sub == "inspect":
            self.send_json(plugins.inspect_plugin_security(pid))
            return
        if sub == "config":
            self.send_json({"ok": True, "plugin_id": pid, "config": plugins.load_plugin_config(pid)})
            return
        if sub == "export":
            fname, raw = plugins.export_plugin_json(pid)
            self.send_bytes(
                raw,
                "application/json; charset=utf-8",
                status=200,
                extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
            )
            return
        if sub == "export-zip":
            fname, raw = plugins.export_plugin_zip(pid)
            self.send_bytes(
                raw,
                "application/zip",
                status=200,
                extra_headers={"Content-Disposition": f'attachment; filename="{fname}"'},
            )
            return
        if sub.startswith("assets/"):
            rel = sub.removeprefix("assets/")
            raw, ctype = plugins.serve_plugin_asset(pid, rel)
            extra = {}
            if rel.lower().endswith(".svg") or ctype == "image/svg+xml":
                extra["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
            self.send_bytes(raw, ctype, status=200, extra_headers=extra or None)
            return
        if sub.startswith("custom/"):
            custom_sub = "/" + sub.removeprefix("custom/").lstrip("/")
            status, payload = plugins.dispatch_plugin_route(pid, "GET", custom_sub, qs, None)
            self.send_json(payload, status=status)
            return
        raise FileNotFoundError()

    def _handle_plugin_post(self, path: str, qs: dict[str, list[str]], body: dict[str, Any]) -> None:
        pid, sub = self._split_plugin_path(path)
        if sub == "toggle":
            enabled = bool(body.get("enabled", False))
            trust = bool(body.get("trust", False))
            self.send_json(plugins.set_plugin_enabled(pid, enabled=enabled, trust=trust))
            return
        if sub.startswith("custom/"):
            custom_sub = "/" + sub.removeprefix("custom/").lstrip("/")
            status, payload = plugins.dispatch_plugin_route(pid, "POST", custom_sub, qs, body)
            self.send_json(payload, status=status)
            return
        raise FileNotFoundError()

    def _handle_plugin_put(self, path: str, qs: dict[str, list[str]], body: dict[str, Any]) -> None:
        pid, sub = self._split_plugin_path(path)
        if sub == "config":
            saved = plugins.save_plugin_config(pid, body.get("config", body))
            self.send_json({"ok": True, "plugin_id": pid, "config": saved})
            return
        if sub.startswith("custom/"):
            custom_sub = "/" + sub.removeprefix("custom/").lstrip("/")
            status, payload = plugins.dispatch_plugin_route(pid, "PUT", custom_sub, qs, body)
            self.send_json(payload, status=status)
            return
        raise FileNotFoundError()

    def _handle_plugin_delete(self, path: str, qs: dict[str, list[str]]) -> None:
        pid, sub = self._split_plugin_path(path)
        if not sub:
            self.send_json(plugins.delete_user_plugin(pid))
            return
        if sub.startswith("custom/"):
            custom_sub = "/" + sub.removeprefix("custom/").lstrip("/")
            status, payload = plugins.dispatch_plugin_route(pid, "DELETE", custom_sub, qs, None)
            self.send_json(payload, status=status)
            return
        raise FileNotFoundError()

    # -------------------- GIF Vault Handlers --------------------

    def handle_list_gifs(self) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                rows = conn.execute("SELECT * FROM gifs ORDER BY updated_at DESC, id DESC").fetchall()
            finally:
                conn.close()
        self.send_json({"gifs": [db.gif_row_to_dict(r) for r in rows]})

    def handle_create_gif(self, body: dict[str, Any]) -> None:
        clean = db.sanitize_gif_payload(body, partial=False)
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                cur = conn.execute(
                    "INSERT INTO gifs (title, gif_url, source_url, tags, notes, favorite, width, height, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (clean["title"], clean["gif_url"], clean["source_url"], clean["tags"], clean["notes"], clean["favorite"], clean.get("width", 0), clean.get("height", 0), ts, ts),
                )
                gid = cur.lastrowid
                conn.commit()
                row = conn.execute("SELECT * FROM gifs WHERE id = ?", (gid,)).fetchone()
            finally:
                conn.close()
        self.send_json({"gif": db.gif_row_to_dict(row)}, status=201)

    def handle_update_gif(self, gif_id: int, body: dict[str, Any], partial: bool) -> None:
        clean = db.sanitize_gif_payload(body, partial=partial)
        if not clean:
            raise ValueError("Güncellenecek alan yok.")
        clean["updated_at"] = db.now_iso()
        cols = ", ".join(f"{k} = ?" for k in clean.keys())
        vals = list(clean.values()) + [gif_id]
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                if not conn.execute("SELECT id FROM gifs WHERE id = ?", (gif_id,)).fetchone():
                    raise FileNotFoundError()
                conn.execute(f"UPDATE gifs SET {cols} WHERE id = ?", vals)
                conn.commit()
                row = conn.execute("SELECT * FROM gifs WHERE id = ?", (gif_id,)).fetchone()
            finally:
                conn.close()
        self.send_json({"gif": db.gif_row_to_dict(row)})

    def handle_delete_gif(self, gif_id: int) -> None:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute("DELETE FROM gifs WHERE id = ?", (gif_id,))
                conn.commit()
            finally:
                conn.close()
        self.send_json({"ok": True, "deleted_id": gif_id})

    def handle_upload_gif(self, body: dict[str, Any]) -> None:
        data_url = str(body.get("data_url") or "").strip()
        m = re.match(r"^data:image/(gif|webp|png|jpeg|jpg);base64,(.+)$", data_url, re.IGNORECASE | re.DOTALL)
        if not m:
            raise ValueError("Geçerli bir GIF veya WebP görseli seçin.")
        ext_name = m.group(1).lower()
        ext = ".jpg" if ext_name in ("jpg", "jpeg") else f".{ext_name}"
        try:
            raw = base64.b64decode(m.group(2))
        except Exception as exc:
            raise ValueError("GIF çözümlenemedi.") from exc
        gif_url, w, h = media_utils.save_gif_bytes(raw, ext)
        self.send_json({"gif_url": gif_url, "width": w, "height": h, "cached": True})

    def handle_cache_gif(self, body: dict[str, Any]) -> None:
        url = str(body.get("url") or "").strip()
        if not url:
            raise ValueError("GIF URL'si gerekli.")
        local_url, w, h, resolved = media_utils.cache_remote_gif(url)
        self.send_json({"gif_url": local_url, "source_url": url, "resolved_url": resolved, "width": w, "height": h, "cached": True})

    # -------------------- Covers, Search, Misc & Static --------------------

    def handle_upload_cover(self, body: dict[str, Any]) -> None:
        data_url = str(body.get("data_url", "")).strip()
        m = re.match(r"^data:image/(png|jpeg|jpg|webp|gif);base64,(.+)$", data_url, re.IGNORECASE | re.DOTALL)
        if not m:
            raise ValueError("Geçerli bir PNG, JPG, WEBP veya GIF görseli seçin.")
        ext_name = m.group(1).lower()
        ext = ".jpg" if ext_name in ("jpg", "jpeg") else f".{ext_name}"
        try:
            raw = base64.b64decode(m.group(2))
        except Exception as exc:
            raise ValueError("Görsel çözümlenemedi.") from exc
        self.send_json({"cover_url": media_utils.save_cover_bytes(raw, ext)})

    def handle_cache_cover(self, body: dict[str, Any]) -> None:
        url = str(body.get("url", "")).strip()
        fallback_url = str(body.get("fallback_url", "")).strip()
        fallback_urls = body.get("fallback_urls") if isinstance(body.get("fallback_urls"), list) else []
        prefer_vertical = body.get("prefer_vertical", True) is not False
        res = media_utils.cache_remote_cover_detailed(
            url,
            fallback_url=fallback_url,
            fallback_urls=fallback_urls,
            prefer_vertical=prefer_vertical,
        )
        self.send_json(res)

    def handle_image_proxy(self, target_url: str) -> None:
        if not target_url:
            raise ValueError("URL gerekli.")
        try:
            raw, ctype, local_url = media_utils.fetch_or_cache_proxy_image(target_url)
            self.send_bytes(
                raw,
                ctype,
                status=200,
                cache_max_age=604800,
                extra_headers={"X-Local-Cover": local_url},
            )
        except ValueError as exc:
            app_logger.warning("media", f"Görsel proxy geçersiz URL: {exc}")
            self._safe_send_error_json({"error": str(exc)}, status=400)
        except Exception as exc:
            app_logger.warning("media", f"Görsel proxy başarısız ({target_url[:90]}): {exc}")
            self._safe_send_error_json({"error": f"Görsel alınamadı: {exc}"}, status=502)

    def handle_online_search(self, category: str, query: str) -> None:
        if category not in config.VALID_CATEGORIES:
            raise ValueError("Geçersiz kategori.")
        if not query:
            self.send_json({"results": []})
            return
        try:
            res = search.search_online_media(category, query)
            res = plugins.apply_search_hook(category, query, res)
            self.send_json({"results": res, "online": True})
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            self.send_json({"results": [], "online": False, "error": f"İnternet araması yapılamadı: {exc}"}, status=200)

    def handle_seed_sample(self) -> None:
        ts = db.now_iso()
        added = 0
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                for item in config.get_sample_entries():
                    clean = db.sanitize_entry_payload(item, partial=False)
                    conn.execute(
                        """
                        INSERT INTO entries (
                            title, category, status, start_date, end_date,
                            progress_current, progress_total, progress_unit,
                            rating, platform_meta, notes, cover_url, favorite,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            clean["title"], clean["category"], clean["status"],
                            clean["start_date"], clean["end_date"],
                            clean["progress_current"], clean["progress_total"], clean["progress_unit"],
                            clean["rating"], clean["platform_meta"], clean["notes"],
                            clean["cover_url"], clean["favorite"], ts, ts,
                        ),
                    )
                    added += 1
                conn.commit()
            finally:
                conn.close()
        self.send_json({"ok": True, "added": added})

    def handle_open_external(self, body: dict[str, Any]) -> None:
        url = str(body.get("url") or "").strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Sadece geçerli http/https adresleri açılabilir.")
        if config.IS_ANDROID:
            self.send_json({"ok": True, "url": url, "android_delegate": True})
            return
        bcfg = db.load_browser_settings()
        pref = str(body.get("browser") or bcfg.get("external_browser") or "system").strip().lower()
        info = browsers.open_url_in_browser(url, browser_id=pref, oauth_clean=False)
        self.send_json({"ok": True, "url": url, "opened_with": info})

    def handle_launch_widget(self) -> None:
        if config.IS_FROZEN:
            subprocess.Popen(
                [sys.executable, "--widget"],
                cwd=str(config.APP_DIR),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.send_json({"ok": True, "message": "Masaüstü widget başlatılıyor..."})
            return
        widget_script = config.BASE_DIR / "widget.py"
        if not widget_script.is_file():
            raise ValueError("widget.py bulunamadı.")
        exe = sys.executable
        if os.name == "nt":
            pythonw = Path(exe).with_name("pythonw.exe")
            if pythonw.is_file():
                exe = str(pythonw)
        subprocess.Popen([exe, str(widget_script)], cwd=str(config.BASE_DIR), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.send_json({"ok": True, "message": "Masaüstü widget başlatılıyor..."})

    def handle_serve_file(self, folder: Path, filename: str, default_ctype: str) -> None:
        if not filename or ".." in filename or "/" in filename or "\\" in filename:
            raise FileNotFoundError()
        target = folder / filename
        if not target.is_file():
            raise FileNotFoundError()
        ctype, _ = mimetypes.guess_type(str(target))
        self.send_bytes(target.read_bytes(), ctype or default_ctype, cache_max_age=604800)

    def handle_static(self, req_path: str) -> None:
        if req_path in ("/", ""):
            rel = "index.html"
        elif req_path in ("/widget", "/widget/"):
            rel = "widget.html"
        else:
            rel = req_path.lstrip("/")
        if ".." in rel:
            raise FileNotFoundError()
        target = (config.STATIC_DIR / rel).resolve()
        if not target.is_relative_to(config.STATIC_DIR.resolve()) or not target.is_file():
            raise FileNotFoundError()
        ctype, _ = mimetypes.guess_type(str(target))
        cache_age = 0
        if target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
            html_txt = template_engine.render_html_file(target)
            meta_tag = f'<meta name="medya-csrf" content="{SESSION_CSRF_TOKEN}" />'
            if "</head>" in html_txt and 'name="medya-csrf"' not in html_txt:
                html_txt = html_txt.replace("</head>", f"  {meta_tag}\n</head>", 1)
            raw_bytes = html_txt.encode("utf-8")
        else:
            raw_bytes = target.read_bytes()
            if target.suffix == ".js":
                ctype = "application/javascript; charset=utf-8"
            elif target.suffix == ".css":
                ctype = "text/css; charset=utf-8"
            elif target.suffix == ".svg":
                ctype = "image/svg+xml"
            elif target.suffix == ".woff2":
                ctype = "font/woff2"
                cache_age = 604800
            elif target.suffix == ".woff":
                ctype = "font/woff"
                cache_age = 604800
        self.send_bytes(raw_bytes, ctype or "application/octet-stream", cache_max_age=cache_age)
