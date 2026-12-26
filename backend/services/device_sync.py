# -*- coding: utf-8 -*-
"""
PC ↔ Android Doğrudan Wi-Fi (LAN) ve Akıllı İki Yönlü Eşitleme Servisi.
Sıfır dış paket (saf Python stdlib) — hem Windows hem Android (Chaquopy) üzerinde birebir çalışır.

Güvenlik ilkeleri:
  - Eşitleme sunucusu VARSAYILAN KAPALIDIR; kullanıcı açıkça başlatmadıkça 0.0.0.0 dinlemez.
  - 6 haneli tek kullanımlık/oturumluk PIN + sabit zamanlı (hmac.compare_digest) doğrulama + brute-force kilidi.
  - API anahtarları / OAuth token'ları eşitleme paketlerinde asla paylaşılmaz (export_full_backup redaction).
"""

from __future__ import annotations

import hmac
import json
import os
import platform
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .. import config, db, logger as app_logger
from . import backup, dramas as dramas_svc

DEFAULT_LAN_SYNC_PORT = 47835
DISCOVERY_UDP_PORT = 47836
DISCOVERY_MAGIC_REQ = b"MEDYA_SYNC_DISCOVER_V1"
DISCOVERY_MAGIC_RESP = "MEDYA_SYNC_HOST_V1"
MAX_MEDIA_SYNC_BYTES = 25 * 1024 * 1024  # 25 MB
LAN_IDLE_TIMEOUT_SEC = 1800  # 30 dakika hareketsizlikte otomatik kapanır
SAFE_MEDIA_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,180}$")

_SYNC_LOCK = threading.Lock()
_HOST_STATE: dict[str, Any] = {
    "running": False,
    "httpd": None,
    "http_thread": None,
    "udp_sock": None,
    "udp_thread": None,
    "watchdog_thread": None,
    "port": DEFAULT_LAN_SYNC_PORT,
    "pin": "",
    "started_at": "",
    "last_activity_epoch": 0.0,
    "idle_timeout_sec": LAN_IDLE_TIMEOUT_SEC,
    "sync_count": 0,
    "last_client_ip": "",
    "last_event": "",
    "failed_attempts": {},  # ip -> [count, locked_until_epoch]
}


# -------------------- Helpers & Settings --------------------

def default_device_name() -> str:
    host = ""
    try:
        host = socket.gethostname() or ""
    except Exception:
        host = ""
    host = host.strip()
    if config.IS_ANDROID:
        return host if host and host.lower() != "localhost" else "Android Cihaz"
    return host or f"{platform.system() or 'PC'}"


def load_device_sync_settings() -> dict[str, Any]:
    base = {
        "device_name": default_device_name(),
        "last_peer_url": "",
        "last_sync_at": "",
        "last_sync_summary": "",
        "preferred_port": DEFAULT_LAN_SYNC_PORT,
    }
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE setting_key = 'device_sync_settings'"
            ).fetchone()
        finally:
            conn.close()
    if not row:
        return base
    try:
        raw = json.loads(row["value_json"])
        if isinstance(raw, dict):
            if str(raw.get("device_name") or "").strip():
                base["device_name"] = str(raw["device_name"]).strip()[:64]
            base["last_peer_url"] = str(raw.get("last_peer_url") or "").strip()[:240]
            base["last_sync_at"] = str(raw.get("last_sync_at") or "").strip()[:40]
            base["last_sync_summary"] = str(raw.get("last_sync_summary") or "").strip()[:280]
            try:
                p = int(raw.get("preferred_port") or DEFAULT_LAN_SYNC_PORT)
                if 1024 <= p <= 65535:
                    base["preferred_port"] = p
            except (TypeError, ValueError):
                pass
    except Exception:
        pass
    return base


def save_device_sync_settings(patch: dict[str, Any]) -> dict[str, Any]:
    cur = load_device_sync_settings()
    if isinstance(patch, dict):
        if "device_name" in patch:
            nm = str(patch.get("device_name") or "").strip()[:64]
            cur["device_name"] = nm or default_device_name()
        if "last_peer_url" in patch:
            cur["last_peer_url"] = str(patch.get("last_peer_url") or "").strip()[:240]
        if "last_sync_at" in patch:
            cur["last_sync_at"] = str(patch.get("last_sync_at") or "").strip()[:40]
        if "last_sync_summary" in patch:
            cur["last_sync_summary"] = str(patch.get("last_sync_summary") or "").strip()[:280]
        if "preferred_port" in patch:
            try:
                p = int(patch.get("preferred_port") or DEFAULT_LAN_SYNC_PORT)
                if 1024 <= p <= 65535:
                    cur["preferred_port"] = p
            except (TypeError, ValueError):
                pass

    ts = db.now_iso()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            conn.execute(
                """
                INSERT INTO settings (setting_key, value_json, updated_at)
                VALUES ('device_sync_settings', ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (json.dumps(cur, ensure_ascii=False), ts),
            )
            conn.commit()
        finally:
            conn.close()
    return cur


def _generate_pin() -> str:
    return f"{secrets.randbelow(900000) + 100000:06d}"


def get_local_lan_ips() -> list[str]:
    """Cihazın aynı Wi-Fi/yerel ağda erişilebilir IPv4 adreslerini sırayla bulur."""
    found: list[str] = []

    def _add(ip: str) -> None:
        s = str(ip or "").strip()
        if not s or ":" in s:
            return
        if s.startswith("127.") or s.startswith("169.254.") or s == "0.0.0.0":
            return
        if s not in found:
            found.append(s)

    # 1. Primary route detection (no packets sent over UDP connect)
    for target in (("192.168.1.1", 80), ("10.0.0.1", 80), ("8.8.8.8", 80)):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.2)
            sock.connect(target)
            _add(sock.getsockname()[0])
        except Exception:
            pass
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    # 2. Hostname interface enumeration
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            _add(info[4][0])
    except Exception:
        pass

    return found or ["127.0.0.1"]


def parse_peer_input(raw_addr: str, raw_pin: str = "") -> tuple[str, str]:
    """
    Adres veya eşleştirme kodunu çözer:
      - '192.168.1.42:47835|482915' -> ('http://192.168.1.42:47835', '482915')
      - '192.168.1.42' -> ('http://192.168.1.42:47835', pin)
      - 'http://192.168.1.42:47835/' -> ('http://192.168.1.42:47835', pin)
    """
    addr = str(raw_addr or "").strip()
    pin = re.sub(r"\s+", "", str(raw_pin or ""))
    if "|" in addr:
        left, right = addr.split("|", 1)
        addr = left.strip()
        if not pin:
            pin = re.sub(r"\s+", "", right)
    if not addr:
        raise ValueError("Karşı cihazın Wi-Fi IP adresi gerekli (örn: 192.168.1.42:47835).")
    if not re.match(r"^https?://", addr, flags=re.IGNORECASE):
        addr = "http://" + addr
    parsed = urllib.parse.urlparse(addr)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Geçersiz cihaz adresi. Örnek: 192.168.1.42:47835")
    port = parsed.port or DEFAULT_LAN_SYNC_PORT
    base_url = f"{parsed.scheme}://{parsed.hostname}:{port}"
    return base_url, pin


# -------------------- Local Media Manifest & Safe File IO --------------------

def _media_dir_for_kind(kind: str) -> Path:
    k = str(kind or "").strip().lower()
    if k == "covers":
        return config.COVERS_DIR
    if k == "gifs":
        return config.GIFS_DIR
    raise ValueError("Geçersiz medya türü (covers veya gifs olmalı).")


def _validate_media_filename(name: str) -> str:
    clean = str(name or "").strip()
    if not SAFE_MEDIA_NAME_RE.match(clean) or ".." in clean or "/" in clean or "\\" in clean:
        raise ValueError("Geçersiz dosya adı.")
    return clean


def list_local_media_files() -> dict[str, list[dict[str, Any]]]:
    db.ensure_directories()
    out: dict[str, list[dict[str, Any]]] = {"covers": [], "gifs": []}
    for kind, directory in (("covers", config.COVERS_DIR), ("gifs", config.GIFS_DIR)):
        if not directory.is_dir():
            continue
        for p in sorted(directory.iterdir(), key=lambda x: x.name):
            if not p.is_file():
                continue
            if not SAFE_MEDIA_NAME_RE.match(p.name):
                continue
            try:
                sz = p.stat().st_size
            except OSError:
                continue
            if 0 < sz <= MAX_MEDIA_SYNC_BYTES:
                out[kind].append({"name": p.name, "size": sz})
    return out


def _looks_like_image_or_gif(data: bytes) -> bool:
    if len(data) < 8:
        return False
    return (
        data.startswith(b"\x89PNG\r\n\x1a\n")
        or data.startswith(b"\xff\xd8\xff")
        or data.startswith((b"GIF87a", b"GIF89a"))
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
        or data.startswith(b"BM")
        or b"<svg" in data[:300].lower()
    )


def save_synced_media_file(kind: str, filename: str, raw: bytes) -> bool:
    """Eşitleme sırasında eksik yerel kapak/GIF dosyasını güvenle kaydeder."""
    directory = _media_dir_for_kind(kind)
    clean_name = _validate_media_filename(filename)
    if not raw or len(raw) > MAX_MEDIA_SYNC_BYTES:
        raise ValueError("Medya dosya boyutu geçersiz.")
    if not _looks_like_image_or_gif(raw):
        raise ValueError("Desteklenmeyen görsel dosya içeriği.")
    directory.mkdir(parents=True, exist_ok=True)
    target = (directory / clean_name).resolve()
    if target.parent != directory.resolve():
        raise ValueError("Geçersiz hedef dosya yolu.")
    if target.is_file() and target.stat().st_size == len(raw):
        return False
    tmp = target.with_suffix(target.suffix + ".sync_tmp")
    tmp.write_bytes(raw)
    tmp.replace(target)
    return True


# -------------------- Smart Deduplicating Merge Engine --------------------

def _entry_match_keys(item: dict[str, Any]) -> tuple[tuple[str, str] | None, tuple[str, str]]:
    cat = str(item.get("category") or "game").strip().lower()
    ext = str(item.get("external_id") or "").strip().lower()
    title_key = db.norm_title_key(str(item.get("title") or ""))
    ext_key = (cat, ext) if ext else None
    return ext_key, (cat, title_key)


def _is_newer(inc_ts: str, loc_ts: str) -> bool:
    a = str(inc_ts or "").strip()
    b = str(loc_ts or "").strip()
    if not a:
        return False
    if not b:
        return True
    return a > b


def _pick_non_empty(primary: Any, fallback: Any) -> Any:
    if isinstance(primary, str):
        return primary if primary.strip() else fallback
    if primary is None:
        return fallback
    return primary


def smart_merge_snapshot(data: dict[str, Any]) -> dict[str, Any]:
    """
    İki cihazdaki verileri mükerrer kayıt oluşturmadan akıllıca birleştirir:
      - Aynı kayıt (category + external_id veya normalize başlık) eşleştirilir.
      - Her iki tarafta da varsa `updated_at` daha yeni olan kazanır; boş kalan meta alanlar
        diğer taraftan korunur.
      - Bölümler, GIF'ler, Takvim etkinlikleri, Drama/Skandallar, Tier List & Ödül listeleri
        de tekilleştirilerek birleştirilir.
    """
    if not isinstance(data, dict):
        raise ValueError("Geçersiz eşitleme paketi.")

    entries_in = data.get("entries") if isinstance(data.get("entries"), list) else []
    episodes_in = data.get("episodes") if isinstance(data.get("episodes"), list) else []
    gifs_in = data.get("gifs") if isinstance(data.get("gifs"), list) else []
    cal_in = data.get("calendar_events") if isinstance(data.get("calendar_events"), list) else []
    dramas_in = data.get("dramas") if isinstance(data.get("dramas"), list) else []
    drama_events_in = data.get("drama_events") if isinstance(data.get("drama_events"), list) else []
    tier_lists_in = data.get("tier_lists") if isinstance(data.get("tier_lists"), list) else []
    award_lists_in = data.get("award_lists") if isinstance(data.get("award_lists"), list) else []

    stats: dict[str, int] = {
        "entries_added": 0,
        "entries_updated": 0,
        "episodes_added": 0,
        "episodes_updated": 0,
        "gifs_added": 0,
        "gifs_updated": 0,
        "calendar_added": 0,
        "calendar_updated": 0,
        "dramas_added": 0,
        "dramas_updated": 0,
        "drama_events_added": 0,
        "tier_lists_synced": 0,
        "award_lists_synced": 0,
    }

    ts = db.now_iso()
    entry_id_map: dict[int, int] = {}
    drama_id_map: dict[int, int] = {}

    with db.DB_LOCK:
        conn = db.get_db()
        try:
            # 1. Index existing entries
            existing_rows = [db.row_to_dict(r) for r in conn.execute("SELECT * FROM entries").fetchall()]
            by_ext: dict[tuple[str, str], dict[str, Any]] = {}
            by_title: dict[tuple[str, str], dict[str, Any]] = {}
            for row in existing_rows:
                ek, tk = _entry_match_keys(row)
                if ek:
                    by_ext[ek] = row
                if tk[1]:
                    by_title[tk] = row

            for item in entries_in:
                if not isinstance(item, dict):
                    continue
                try:
                    clean = db.sanitize_entry_payload(item, partial=False)
                except ValueError:
                    continue
                old_id = item.get("id")
                inc_created = str(item.get("created_at") or ts)
                inc_updated = str(item.get("updated_at") or ts)
                ek, tk = _entry_match_keys(clean)
                matched = (by_ext.get(ek) if ek else None) or (by_title.get(tk) if tk[1] else None)

                if not matched:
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
                            clean["title"],
                            clean["category"],
                            clean["status"],
                            clean["start_date"],
                            clean["end_date"],
                            clean["progress_current"],
                            clean["progress_total"],
                            clean["progress_unit"],
                            clean["rating"],
                            clean["platform_meta"],
                            clean["notes"],
                            clean["cover_url"],
                            clean["favorite"],
                            clean.get("external_id", ""),
                            clean.get("source_url", ""),
                            clean.get("tags", ""),
                            clean.get("priority", "medium"),
                            clean.get("synopsis", ""),
                            clean.get("release_date", ""),
                            clean.get("review_json", "{}"),
                            inc_created,
                            inc_updated,
                        ),
                    )
                    new_id = int(cur.lastrowid)
                    if isinstance(old_id, int):
                        entry_id_map[old_id] = new_id
                    inserted_rec = dict(clean, id=new_id, created_at=inc_created, updated_at=inc_updated)
                    if ek:
                        by_ext[ek] = inserted_rec
                    if tk[1]:
                        by_title[tk] = inserted_rec
                    stats["entries_added"] += 1
                else:
                    loc_id = int(matched["id"])
                    if isinstance(old_id, int):
                        entry_id_map[old_id] = loc_id
                    loc_updated = str(matched.get("updated_at") or "")
                    loc_review_raw = matched.get("review_json")
                    if not isinstance(loc_review_raw, str):
                        loc_review_raw = json.dumps(matched.get("review") or {}, ensure_ascii=False)
                    inc_review_raw = str(clean.get("review_json") or "{}")

                    if _is_newer(inc_updated, loc_updated):
                        merged_cover = _pick_non_empty(clean["cover_url"], matched.get("cover_url", ""))
                        merged_ext = _pick_non_empty(clean.get("external_id", ""), matched.get("external_id", ""))
                        merged_src = _pick_non_empty(clean.get("source_url", ""), matched.get("source_url", ""))
                        merged_syn = _pick_non_empty(clean.get("synopsis", ""), matched.get("synopsis", ""))
                        merged_rel = _pick_non_empty(clean.get("release_date", ""), matched.get("release_date", ""))
                        merged_tags = _pick_non_empty(clean.get("tags", ""), matched.get("tags", ""))
                        merged_rev = inc_review_raw if inc_review_raw not in ("", "{}") else loc_review_raw
                        conn.execute(
                            """
                            UPDATE entries SET
                                title=?, category=?, status=?, start_date=?, end_date=?,
                                progress_current=?, progress_total=?, progress_unit=?,
                                rating=?, platform_meta=?, notes=?, cover_url=?, favorite=?,
                                external_id=?, source_url=?, tags=?, priority=?, synopsis=?,
                                release_date=?, review_json=?, updated_at=?
                            WHERE id=?
                            """,
                            (
                                clean["title"],
                                clean["category"],
                                clean["status"],
                                clean["start_date"],
                                clean["end_date"],
                                clean["progress_current"],
                                clean["progress_total"],
                                clean["progress_unit"],
                                clean["rating"],
                                clean["platform_meta"],
                                clean["notes"],
                                merged_cover,
                                clean["favorite"],
                                merged_ext,
                                merged_src,
                                merged_tags,
                                clean.get("priority", "medium"),
                                merged_syn,
                                merged_rel,
                                merged_rev,
                                inc_updated,
                                loc_id,
                            ),
                        )
                        matched["updated_at"] = inc_updated
                        stats["entries_updated"] += 1
                    else:
                        # Backfill only empty metadata fields without overriding newer local edits
                        patches: dict[str, Any] = {}
                        for f in ("cover_url", "external_id", "source_url", "tags", "synopsis", "release_date"):
                            if not str(matched.get(f) or "").strip() and str(clean.get(f) or "").strip():
                                patches[f] = clean[f]
                        if patches:
                            cols = ", ".join(f"{k}=?" for k in patches)
                            conn.execute(f"UPDATE entries SET {cols} WHERE id=?", (*patches.values(), loc_id))
                            matched.update(patches)

            # 2. Episodes merge by (entry_id, season, episode_number)
            for ep in episodes_in:
                if not isinstance(ep, dict):
                    continue
                orig_eid = ep.get("entry_id")
                mapped_eid = entry_id_map.get(orig_eid) if isinstance(orig_eid, int) else None
                if not mapped_eid:
                    continue
                try:
                    s = max(1, int(ep.get("season", 1)))
                    n = max(1, int(ep.get("episode_number", 1)))
                    r_val = round(max(0.0, min(10.0, float(ep.get("rating") or 0))), 1)
                except (TypeError, ValueError):
                    continue
                inc_upd = str(ep.get("updated_at") or ts)
                existing_ep = conn.execute(
                    "SELECT id, updated_at FROM episodes WHERE entry_id=? AND season=? AND episode_number=?",
                    (mapped_eid, s, n),
                ).fetchone()
                sub_json = json.dumps(db.sanitize_episode_sub_ratings(ep.get("sub_ratings")), ensure_ascii=False)
                if not existing_ep:
                    conn.execute(
                        """
                        INSERT INTO episodes (
                            entry_id, season, episode_number, title, rating, watched, note,
                            air_date, runtime, is_filler, is_recap, is_favorite, sub_ratings_json, tags, is_spoiler, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            mapped_eid, s, n,
                            str(ep.get("title") or "")[:160],
                            r_val,
                            1 if ep.get("watched") else 0,
                            str(ep.get("note") or "")[:1000],
                            db.parse_flexible_date(ep.get("air_date")),
                            max(0, int(ep.get("runtime") or 0)),
                            1 if ep.get("is_filler") else 0,
                            1 if ep.get("is_recap") else 0,
                            1 if ep.get("is_favorite") else 0,
                            sub_json,
                            str(ep.get("tags") or "")[:240],
                            1 if ep.get("is_spoiler") else 0,
                            inc_upd,
                        ),
                    )
                    stats["episodes_added"] += 1
                elif _is_newer(inc_upd, existing_ep["updated_at"]):
                    conn.execute(
                        """
                        UPDATE episodes SET
                            title=?, rating=?, watched=?, note=?, air_date=?, runtime=?,
                            is_filler=?, is_recap=?, is_favorite=?, sub_ratings_json=?, tags=?, is_spoiler=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            str(ep.get("title") or "")[:160],
                            r_val,
                            1 if ep.get("watched") else 0,
                            str(ep.get("note") or "")[:1000],
                            db.parse_flexible_date(ep.get("air_date")),
                            max(0, int(ep.get("runtime") or 0)),
                            1 if ep.get("is_filler") else 0,
                            1 if ep.get("is_recap") else 0,
                            1 if ep.get("is_favorite") else 0,
                            sub_json,
                            str(ep.get("tags") or "")[:240],
                            1 if ep.get("is_spoiler") else 0,
                            inc_upd,
                            existing_ep["id"],
                        ),
                    )
                    stats["episodes_updated"] += 1

            # 3. GIFs merge by (norm_title, gif_url)
            existing_gifs = {
                (db.norm_title_key(r["title"]), str(r["gif_url"] or "").strip()): dict(r)
                for r in conn.execute("SELECT * FROM gifs").fetchall()
            }
            for g in gifs_in:
                if not isinstance(g, dict):
                    continue
                try:
                    cg = db.sanitize_gif_payload(g, partial=False)
                except ValueError:
                    continue
                gk = (db.norm_title_key(cg["title"]), cg["gif_url"].strip())
                inc_upd = str(g.get("updated_at") or ts)
                loc_g = existing_gifs.get(gk)
                if not loc_g:
                    conn.execute(
                        """
                        INSERT INTO gifs (title, gif_url, source_url, tags, notes, favorite, width, height, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cg["title"], cg["gif_url"], cg["source_url"], cg["tags"], cg["notes"],
                            cg["favorite"], cg.get("width", 0), cg.get("height", 0),
                            str(g.get("created_at") or ts), inc_upd,
                        ),
                    )
                    existing_gifs[gk] = {"updated_at": inc_upd}
                    stats["gifs_added"] += 1
                elif loc_g.get("id") and _is_newer(inc_upd, loc_g.get("updated_at")):
                    conn.execute(
                        """
                        UPDATE gifs SET source_url=?, tags=?, notes=?, favorite=?, width=?, height=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            cg["source_url"], cg["tags"], cg["notes"], cg["favorite"],
                            cg.get("width", 0), cg.get("height", 0), inc_upd, loc_g["id"],
                        ),
                    )
                    stats["gifs_updated"] += 1

            # 4. Calendar Events merge by (event_date, category, norm_title)
            existing_cal = {
                (str(r["event_date"]), str(r["category"]), db.norm_title_key(r["title"])): dict(r)
                for r in conn.execute("SELECT * FROM calendar_events").fetchall()
            }
            for ce in cal_in:
                if not isinstance(ce, dict):
                    continue
                try:
                    cce = db.sanitize_calendar_event_payload(ce, partial=False)
                except ValueError:
                    continue
                ck = (cce["event_date"], cce["category"], db.norm_title_key(cce["title"]))
                orig_lid = ce.get("linked_entry_id")
                mapped_lid = entry_id_map.get(orig_lid) if isinstance(orig_lid, int) else None
                inc_upd = str(ce.get("updated_at") or ts)
                loc_ce = existing_cal.get(ck)
                if not loc_ce:
                    conn.execute(
                        """
                        INSERT INTO calendar_events (title, category, event_date, event_type, priority, cover_url, notes, linked_entry_id, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cce["title"], cce["category"], cce["event_date"], cce["event_type"],
                            cce["priority"], cce["cover_url"], cce["notes"], mapped_lid,
                            str(ce.get("created_at") or ts), inc_upd,
                        ),
                    )
                    existing_cal[ck] = {"updated_at": inc_upd}
                    stats["calendar_added"] += 1
                elif loc_ce.get("id") and _is_newer(inc_upd, loc_ce.get("updated_at")):
                    conn.execute(
                        """
                        UPDATE calendar_events SET event_type=?, priority=?, cover_url=?, notes=?, linked_entry_id=?, updated_at=?
                        WHERE id=?
                        """,
                        (
                            cce["event_type"], cce["priority"], cce["cover_url"], cce["notes"],
                            mapped_lid or loc_ce.get("linked_entry_id"), inc_upd, loc_ce["id"],
                        ),
                    )
                    stats["calendar_updated"] += 1

            # 5. Dramas & Drama Events
            existing_dramas = {
                db.norm_title_key(r["title"]): dict(r)
                for r in conn.execute("SELECT * FROM dramas").fetchall()
            }
            for dr in dramas_in:
                if not isinstance(dr, dict):
                    continue
                try:
                    cdr = dramas_svc.sanitize_drama_payload(dr, partial=False)
                except ValueError:
                    continue
                old_did = dr.get("id")
                dk = db.norm_title_key(cdr["title"])
                inc_upd = str(dr.get("updated_at") or ts)
                loc_dr = existing_dramas.get(dk)
                if not loc_dr:
                    cur = conn.execute(
                        """
                        INSERT INTO dramas (
                            title, summary, platform, parties, status, severity,
                            start_date, end_date, cover_url, tags, favorite, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cdr["title"], cdr["summary"], cdr["platform"], cdr["parties"],
                            cdr["status"], cdr["severity"], cdr["start_date"], cdr["end_date"],
                            cdr["cover_url"], cdr["tags"], cdr["favorite"],
                            str(dr.get("created_at") or ts), inc_upd,
                        ),
                    )
                    new_did = int(cur.lastrowid)
                    if isinstance(old_did, int):
                        drama_id_map[old_did] = new_did
                    existing_dramas[dk] = {"id": new_did, "updated_at": inc_upd}
                    stats["dramas_added"] += 1
                else:
                    loc_did = int(loc_dr["id"])
                    if isinstance(old_did, int):
                        drama_id_map[old_did] = loc_did
                    if _is_newer(inc_upd, loc_dr.get("updated_at")):
                        conn.execute(
                            """
                            UPDATE dramas SET summary=?, platform=?, parties=?, status=?, severity=?,
                                start_date=?, end_date=?, cover_url=?, tags=?, favorite=?, updated_at=?
                            WHERE id=?
                            """,
                            (
                                cdr["summary"], cdr["platform"], cdr["parties"], cdr["status"],
                                cdr["severity"], cdr["start_date"], cdr["end_date"], cdr["cover_url"],
                                cdr["tags"], cdr["favorite"], inc_upd, loc_did,
                            ),
                        )
                        stats["dramas_updated"] += 1

            existing_devents = {
                (int(r["drama_id"]), str(r["stage"]), str(r["event_date"] or ""), db.norm_title_key(r["title"]))
                for r in conn.execute("SELECT drama_id, stage, event_date, title FROM drama_events").fetchall()
            }
            for ev in drama_events_in:
                if not isinstance(ev, dict):
                    continue
                orig_did = ev.get("drama_id")
                mapped_did = drama_id_map.get(orig_did) if isinstance(orig_did, int) else None
                if not mapped_did:
                    continue
                try:
                    cev = dramas_svc.sanitize_drama_event_payload(ev, partial=False)
                except ValueError:
                    continue
                evk = (mapped_did, cev["stage"], cev["event_date"], db.norm_title_key(cev["title"]))
                if evk in existing_devents:
                    continue
                orig_rel = ev.get("related_entry_id")
                mapped_rel = entry_id_map.get(orig_rel) if isinstance(orig_rel, int) else None
                conn.execute(
                    """
                    INSERT INTO drama_events (
                        drama_id, stage, title, event_date, description,
                        sources_json, screenshots_json, related_entry_id, sort_order, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mapped_did, cev["stage"], cev["title"], cev["event_date"], cev["description"],
                        cev["sources_json"], cev["screenshots_json"], mapped_rel, cev["sort_order"],
                        str(ev.get("created_at") or ts), str(ev.get("updated_at") or ts),
                    ),
                )
                existing_devents.add(evk)
                stats["drama_events_added"] += 1

            # 6. Tier Lists (newest updated_at wins; remap entry IDs)
            existing_tiers = {
                str(r["list_key"]): str(r["updated_at"] or "")
                for r in conn.execute("SELECT list_key, updated_at FROM tier_lists").fetchall()
            }
            for tl in tier_lists_in:
                if not isinstance(tl, dict) or not tl.get("list_key"):
                    continue
                lk = str(tl["list_key"])
                inc_upd = str(tl.get("updated_at") or ts)
                if lk in existing_tiers and not _is_newer(inc_upd, existing_tiers[lk]):
                    continue
                placements = tl.get("placements", {})
                remapped: dict[str, list[int]] = {}
                if isinstance(placements, dict):
                    for tid, id_list in placements.items():
                        if isinstance(id_list, list):
                            remapped[str(tid)] = [
                                entry_id_map.get(x, x) for x in id_list if isinstance(x, int)
                            ]
                conn.execute(
                    """
                    INSERT INTO tier_lists (list_key, title, tiers_json, placements_json, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(list_key) DO UPDATE SET
                        title=excluded.title, tiers_json=excluded.tiers_json,
                        placements_json=excluded.placements_json, updated_at=excluded.updated_at
                    """,
                    (
                        lk,
                        str(tl.get("title") or ""),
                        json.dumps(tl.get("tiers") or config.DEFAULT_TIERS, ensure_ascii=False),
                        json.dumps(remapped, ensure_ascii=False),
                        inc_upd,
                    ),
                )
                stats["tier_lists_synced"] += 1

            # 7. Award Lists (newest updated_at wins; remap entry IDs)
            existing_awards = {
                str(r["list_key"]): str(r["updated_at"] or "")
                for r in conn.execute("SELECT list_key, updated_at FROM award_lists").fetchall()
            }
            for al in award_lists_in:
                if not isinstance(al, dict) or not al.get("list_key"):
                    continue
                lk = str(al["list_key"])
                inc_upd = str(al.get("updated_at") or ts)
                if lk in existing_awards and not _is_newer(inc_upd, existing_awards[lk]):
                    continue
                awards_list = []
                for aw in (al.get("awards") or []):
                    if not isinstance(aw, dict):
                        continue
                    aw_copy = dict(aw)
                    wid = aw_copy.get("winner_entry_id")
                    if isinstance(wid, int):
                        aw_copy["winner_entry_id"] = entry_id_map.get(wid, wid)
                    noms = aw_copy.get("nominee_entry_ids")
                    if isinstance(noms, list):
                        aw_copy["nominee_entry_ids"] = [
                            entry_id_map.get(x, x) for x in noms if isinstance(x, int)
                        ]
                    awards_list.append(aw_copy)
                conn.execute(
                    """
                    INSERT INTO award_lists (list_key, title, subtitle, awards_json, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(list_key) DO UPDATE SET
                        title=excluded.title, subtitle=excluded.subtitle,
                        awards_json=excluded.awards_json, updated_at=excluded.updated_at
                    """,
                    (
                        lk,
                        str(al.get("title") or lk),
                        str(al.get("subtitle") or ""),
                        json.dumps(awards_list, ensure_ascii=False),
                        inc_upd,
                    ),
                )
                stats["award_lists_synced"] += 1

            conn.commit()
        finally:
            conn.close()

    return stats


# -------------------- On-Demand LAN Sync Server --------------------

class _LanSyncServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 32


def _check_pin_or_lockout(client_ip: str, provided_pin: str) -> tuple[bool, int, str]:
    now = time.time()
    with _SYNC_LOCK:
        if not _HOST_STATE["running"] or not _HOST_STATE["pin"]:
            return False, 503, "Eşitleme sunucusu aktif değil."
        rec = _HOST_STATE["failed_attempts"].get(client_ip)
        if rec and rec[1] > now:
            wait_s = int(rec[1] - now) + 1
            return False, 429, f"Çok fazla hatalı PIN denemesi. {wait_s} sn sonra tekrar dene."
        expected = str(_HOST_STATE["pin"])
        candidate = re.sub(r"\s+", "", str(provided_pin or ""))
        if hmac.compare_digest(candidate, expected):
            _HOST_STATE["failed_attempts"].pop(client_ip, None)
            _HOST_STATE["last_activity_epoch"] = now
            return True, 200, ""
        cnt = (rec[0] if rec else 0) + 1
        lock_until = (now + 60.0) if cnt >= 5 else 0.0
        _HOST_STATE["failed_attempts"][client_ip] = [0 if cnt >= 5 else cnt, lock_until]
        return False, 403, "Geçersiz 6 haneli eşitleme PIN kodu."


class _LanSyncHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data: bytes, content_type: str = "application/octet-stream", status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _require_pin(self) -> bool:
        ip = self.client_address[0] if self.client_address else "unknown"
        ok, code, msg = _check_pin_or_lockout(ip, self.headers.get("X-Sync-Pin", ""))
        if not ok:
            self._send_json({"ok": False, "error": msg}, status=code)
            return False
        return True

    def _device_meta(self) -> dict[str, Any]:
        cfg = load_device_sync_settings()
        return {
            "app": config.APP_NAME,
            "version": config.APP_VERSION,
            "device_name": cfg["device_name"],
            "platform": "android" if config.IS_ANDROID else (platform.system() or "desktop").lower(),
        }

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/sync/ping":
                self._send_json({"ok": True, "requires_pin": True, **self._device_meta()})
                return
            if not self._require_pin():
                return
            if path == "/sync/auth-check":
                self._send_json({"ok": True, "authenticated": True, **self._device_meta()})
                return
            if path == "/sync/snapshot":
                snap = backup.export_full_backup()
                media = list_local_media_files()
                with _SYNC_LOCK:
                    _HOST_STATE["last_client_ip"] = self.client_address[0]
                    _HOST_STATE["last_event"] = f"Veri çekildi ({db.now_iso()})"
                self._send_json({
                    "ok": True,
                    **self._device_meta(),
                    "snapshot": snap,
                    "media_manifest": media,
                })
                return
            if path.startswith("/sync/media/"):
                parts = path.removeprefix("/sync/media/").split("/", 1)
                if len(parts) != 2:
                    self._send_json({"ok": False, "error": "Geçersiz medya yolu."}, status=400)
                    return
                kind, fname = parts[0], urllib.parse.unquote(parts[1])
                directory = _media_dir_for_kind(kind)
                clean_name = _validate_media_filename(fname)
                target = (directory / clean_name).resolve()
                if not target.is_file() or target.parent != directory.resolve():
                    self._send_json({"ok": False, "error": "Dosya bulunamadı."}, status=404)
                    return
                self._send_bytes(target.read_bytes(), "application/octet-stream", status=200)
                return
            self._send_json({"ok": False, "error": "Bilinmeyen eşitleme uç noktası."}, status=404)
        except ValueError as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            app_logger.error("device_sync", "LAN GET hatası", exc=exc)
            self._send_json({"ok": False, "error": "Sunucu eşitleme hatası."}, status=500)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if not self._require_pin():
                return
            if path == "/sync/apply":
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 0 or length > 50 * 1024 * 1024:
                    raise ValueError("Eşitleme gövdesi boş veya çok büyük.")
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError("Geçersiz JSON gövdesi.")
                mode = str(body.get("mode") or "smart_merge").strip().lower()
                snap = body.get("snapshot")
                if not isinstance(snap, dict):
                    raise ValueError("snapshot alanı gerekli.")
                if mode == "replace":
                    stats = backup.import_full_backup(snap, mode="replace")
                else:
                    stats = smart_merge_snapshot(snap)
                with _SYNC_LOCK:
                    _HOST_STATE["sync_count"] = int(_HOST_STATE.get("sync_count") or 0) + 1
                    _HOST_STATE["last_client_ip"] = self.client_address[0]
                    _HOST_STATE["last_event"] = f"Eşitleme tamamlandı ({db.now_iso()})"
                app_logger.info("device_sync", f"LAN eşitleme alındı ({mode}) <- {self.client_address[0]}")
                self._send_json({
                    "ok": True,
                    "mode": mode,
                    "stats": stats,
                    "media_manifest": list_local_media_files(),
                    **self._device_meta(),
                })
                return
            self._send_json({"ok": False, "error": "Bilinmeyen POST uç noktası."}, status=404)
        except ValueError as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            app_logger.error("device_sync", "LAN POST hatası", exc=exc)
            self._send_json({"ok": False, "error": "Eşitleme uygulama hatası."}, status=500)

    def do_PUT(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if not self._require_pin():
                return
            if path.startswith("/sync/media/"):
                parts = path.removeprefix("/sync/media/").split("/", 1)
                if len(parts) != 2:
                    raise ValueError("Geçersiz medya yolu.")
                kind, fname = parts[0], urllib.parse.unquote(parts[1])
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 0 or length > MAX_MEDIA_SYNC_BYTES:
                    raise ValueError("Dosya boyutu sınır dışında.")
                raw = self.rfile.read(length)
                saved = save_synced_media_file(kind, fname, raw)
                self._send_json({"ok": True, "saved": saved, "name": fname})
                return
            self._send_json({"ok": False, "error": "Bilinmeyen PUT uç noktası."}, status=404)
        except ValueError as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)
        except Exception as exc:
            app_logger.error("device_sync", "LAN PUT hatası", exc=exc)
            self._send_json({"ok": False, "error": "Medya kaydetme hatası."}, status=500)


def _udp_discovery_responder(udp_sock: socket.socket) -> None:
    while True:
        with _SYNC_LOCK:
            if not _HOST_STATE["running"]:
                break
            port = int(_HOST_STATE["port"])
        try:
            data, addr = udp_sock.recvfrom(512)
        except socket.timeout:
            continue
        except OSError:
            break
        if data.strip() == DISCOVERY_MAGIC_REQ:
            try:
                cfg = load_device_sync_settings()
                payload = json.dumps(
                    {
                        "magic": DISCOVERY_MAGIC_RESP,
                        "app": config.APP_NAME,
                        "version": config.APP_VERSION,
                        "device_name": cfg["device_name"],
                        "platform": "android" if config.IS_ANDROID else (platform.system() or "desktop").lower(),
                        "port": port,
                    },
                    ensure_ascii=False,
                ).encode("utf-8")
                udp_sock.sendto(payload, addr)
            except Exception:
                pass


def _idle_watchdog_loop() -> None:
    while True:
        time.sleep(5.0)
        should_stop = False
        with _SYNC_LOCK:
            if not _HOST_STATE["running"]:
                return
            timeout_s = float(_HOST_STATE.get("idle_timeout_sec") or LAN_IDLE_TIMEOUT_SEC)
            last_act = float(_HOST_STATE.get("last_activity_epoch") or 0.0)
            if timeout_s > 0 and last_act > 0 and (time.time() - last_act) >= timeout_s:
                should_stop = True
        if should_stop:
            app_logger.info("device_sync", "Wi-Fi eşitleme sunucusu hareketsizlik zaman aşımı nedeniyle otomatik kapatıldı.")
            stop_lan_sync_host()
            return


def start_lan_sync_host(port: int | None = None, device_name: str | None = None, idle_timeout_sec: int | None = None) -> dict[str, Any]:
    """Bu cihazda PIN korumalı geçici Wi-Fi eşitleme sunucusunu başlatır."""
    if device_name is not None and str(device_name).strip():
        save_device_sync_settings({"device_name": str(device_name).strip()})

    cfg = load_device_sync_settings()
    want_port = int(port if port is not None else cfg.get("preferred_port", DEFAULT_LAN_SYNC_PORT))
    if want_port < 0 or want_port > 65535:
        want_port = DEFAULT_LAN_SYNC_PORT
    timeout_val = LAN_IDLE_TIMEOUT_SEC if idle_timeout_sec is None else max(0, int(idle_timeout_sec))

    with _SYNC_LOCK:
        if _HOST_STATE["running"]:
            return _build_status_unlocked()

        httpd = None
        bound_port = want_port
        try:
            httpd = _LanSyncServer(("0.0.0.0", want_port), _LanSyncHandler)
            bound_port = int(httpd.server_address[1])
        except OSError:
            httpd = _LanSyncServer(("0.0.0.0", 0), _LanSyncHandler)
            bound_port = int(httpd.server_address[1])

        pin = _generate_pin()
        _HOST_STATE.update(
            {
                "running": True,
                "httpd": httpd,
                "port": bound_port,
                "pin": pin,
                "started_at": db.now_iso(),
                "last_activity_epoch": time.time(),
                "idle_timeout_sec": timeout_val,
                "sync_count": 0,
                "last_client_ip": "",
                "last_event": "Bağlantı bekleniyor...",
                "failed_attempts": {},
            }
        )

        http_thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True)
        http_thread.start()
        _HOST_STATE["http_thread"] = http_thread

        wd_thread = threading.Thread(target=_idle_watchdog_loop, daemon=True)
        wd_thread.start()
        _HOST_STATE["watchdog_thread"] = wd_thread

        # Best-effort UDP LAN auto-discovery responder (does not fail host start if port busy)
        try:
            udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            udp_sock.bind(("0.0.0.0", DISCOVERY_UDP_PORT))
            udp_sock.settimeout(0.5)
            udp_thread = threading.Thread(target=_udp_discovery_responder, args=(udp_sock,), daemon=True)
            udp_thread.start()
            _HOST_STATE["udp_sock"] = udp_sock
            _HOST_STATE["udp_thread"] = udp_thread
        except OSError:
            _HOST_STATE["udp_sock"] = None
            _HOST_STATE["udp_thread"] = None

        app_logger.info("device_sync", f"Wi-Fi eşitleme sunucusu başlatıldı (port {bound_port})")
        return _build_status_unlocked()


def stop_lan_sync_host() -> dict[str, Any]:
    with _SYNC_LOCK:
        httpd = _HOST_STATE.get("httpd")
        udp_sock = _HOST_STATE.get("udp_sock")
        _HOST_STATE["running"] = False
        _HOST_STATE["httpd"] = None
        _HOST_STATE["udp_sock"] = None
        _HOST_STATE["pin"] = ""
        _HOST_STATE["failed_attempts"] = {}
        _HOST_STATE["last_event"] = "Durduruldu"

    if httpd:
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:
            pass
    if udp_sock:
        try:
            udp_sock.close()
        except Exception:
            pass
    app_logger.info("device_sync", "Wi-Fi eşitleme sunucusu durduruldu.")
    return get_lan_sync_status()


def regenerate_pin() -> dict[str, Any]:
    with _SYNC_LOCK:
        if not _HOST_STATE["running"]:
            raise ValueError("Önce Wi-Fi eşitleme sunucusunu başlatmalısın.")
        _HOST_STATE["pin"] = _generate_pin()
        _HOST_STATE["failed_attempts"] = {}
        return _build_status_unlocked()


def _build_status_unlocked() -> dict[str, Any]:
    cfg = load_device_sync_settings()
    running = bool(_HOST_STATE["running"])
    ips = get_local_lan_ips() if running else []
    port = int(_HOST_STATE["port"]) if running else int(cfg.get("preferred_port", DEFAULT_LAN_SYNC_PORT))
    primary_ip = ips[0] if ips else ""
    pin = str(_HOST_STATE["pin"]) if running else ""
    addresses = [f"{ip}:{port}" for ip in ips]
    pairing_code = f"{primary_ip}:{port}|{pin}" if (running and primary_ip and pin) else ""
    return {
        "ok": True,
        "running": running,
        "port": port,
        "ips": ips,
        "addresses": addresses,
        "primary_address": f"{primary_ip}:{port}" if primary_ip else "",
        "pin": pin,
        "pairing_code": pairing_code,
        "started_at": str(_HOST_STATE.get("started_at") or ""),
        "idle_timeout_sec": int(_HOST_STATE.get("idle_timeout_sec") or LAN_IDLE_TIMEOUT_SEC),
        "sync_count": int(_HOST_STATE.get("sync_count") or 0),
        "last_client_ip": str(_HOST_STATE.get("last_client_ip") or ""),
        "last_event": str(_HOST_STATE.get("last_event") or ""),
        "device_name": cfg["device_name"],
        "last_peer_url": cfg["last_peer_url"],
        "last_sync_at": cfg["last_sync_at"],
        "last_sync_summary": cfg["last_sync_summary"],
        "is_android": config.IS_ANDROID,
    }


def get_lan_sync_status() -> dict[str, Any]:
    with _SYNC_LOCK:
        return _build_status_unlocked()


# -------------------- LAN Auto-Discovery & Peer Client --------------------

def discover_lan_peers(timeout: float = 1.2) -> list[dict[str, Any]]:
    """Aynı Wi-Fi ağında çalışan Medya Günlüğü eşitleme sunucularını UDP ile tarar."""
    my_ips = set(get_local_lan_ips()) | {"127.0.0.1"}
    with _SYNC_LOCK:
        my_port = int(_HOST_STATE["port"]) if _HOST_STATE["running"] else -1

    peers_by_addr: dict[str, dict[str, Any]] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.25)
        targets = [("255.255.255.255", DISCOVERY_UDP_PORT)]
        for ip in my_ips:
            parts = ip.split(".")
            if len(parts) == 4 and not ip.startswith("127."):
                targets.append((f"{parts[0]}.{parts[1]}.{parts[2]}.255", DISCOVERY_UDP_PORT))
        for tgt in set(targets):
            try:
                sock.sendto(DISCOVERY_MAGIC_REQ, tgt)
            except OSError:
                pass

        deadline = time.monotonic() + max(0.3, min(3.0, float(timeout)))
        while time.monotonic() < deadline:
            try:
                raw, (sender_ip, _) = sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                info = json.loads(raw.decode("utf-8"))
            except Exception:
                continue
            if not isinstance(info, dict) or info.get("magic") != DISCOVERY_MAGIC_RESP:
                continue
            p_port = int(info.get("port") or DEFAULT_LAN_SYNC_PORT)
            if sender_ip in my_ips and p_port == my_port:
                continue
            addr_str = f"{sender_ip}:{p_port}"
            peers_by_addr[addr_str] = {
                "address": addr_str,
                "url": f"http://{addr_str}",
                "ip": sender_ip,
                "port": p_port,
                "device_name": str(info.get("device_name") or sender_ip),
                "platform": str(info.get("platform") or "desktop"),
                "version": str(info.get("version") or ""),
            }
    finally:
        try:
            sock.close()
        except Exception:
            pass

    return sorted(peers_by_addr.values(), key=lambda x: x["device_name"].lower())


def _peer_http(
    base_url: str,
    path: str,
    *,
    method: str = "GET",
    pin: str = "",
    json_body: dict[str, Any] | None = None,
    raw_body: bytes | None = None,
    timeout: int = 30,
) -> tuple[int, bytes]:
    url = base_url.rstrip("/") + path
    headers: dict[str, str] = {"User-Agent": f"MedyaGunlugu/{config.APP_VERSION}"}
    if pin:
        headers["X-Sync-Pin"] = pin
    data = raw_body
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    elif raw_body is not None:
        headers["Content-Type"] = "application/octet-stream"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        err_body = exc.read()
        msg = f"HTTP {exc.code}"
        try:
            parsed = json.loads(err_body.decode("utf-8", errors="replace"))
            if isinstance(parsed, dict) and parsed.get("error"):
                msg = str(parsed["error"])
        except Exception:
            pass
        raise ValueError(msg) from exc
    except urllib.error.URLError as exc:
        raise ValueError(
            f"Karşı cihaza ulaşılamadı ({base_url}). İki cihazın aynı Wi-Fi'da olduğundan, "
            "sunucunun açık olduğundan ve Windows Güvenlik Duvarının izin verdiğinden emin ol."
        ) from exc


def test_peer_connection(peer_addr: str, pin: str = "") -> dict[str, Any]:
    base_url, clean_pin = parse_peer_input(peer_addr, pin)
    if not clean_pin:
        _, raw = _peer_http(base_url, "/sync/ping", timeout=8)
        data = json.loads(raw.decode("utf-8"))
        return {
            "ok": True,
            "authenticated": False,
            "peer_url": base_url,
            "device_name": data.get("device_name", ""),
            "platform": data.get("platform", ""),
            "version": data.get("version", ""),
            "message": f"{data.get('device_name') or base_url} erişilebilir! Eşitlemek için 6 haneli PIN gir.",
        }
    _, raw = _peer_http(base_url, "/sync/auth-check", pin=clean_pin, timeout=8)
    data = json.loads(raw.decode("utf-8"))
    save_device_sync_settings({"last_peer_url": base_url})
    return {
        "ok": True,
        "authenticated": True,
        "peer_url": base_url,
        "device_name": data.get("device_name", ""),
        "platform": data.get("platform", ""),
        "version": data.get("version", ""),
        "message": f"Bağlantı ve PIN doğrulandı: {data.get('device_name') or base_url} ✓",
    }


def _sync_media_files(
    base_url: str,
    pin: str,
    remote_manifest: dict[str, Any],
    *,
    download_missing: bool,
    upload_missing: bool,
) -> dict[str, int]:
    local_manifest = list_local_media_files()
    downloaded = 0
    uploaded = 0
    for kind in ("covers", "gifs"):
        loc_map = {x["name"]: x["size"] for x in local_manifest.get(kind, [])}
        rem_map = {
            str(x.get("name") or ""): int(x.get("size") or 0)
            for x in (remote_manifest.get(kind) or [])
            if isinstance(x, dict) and x.get("name")
        }
        if download_missing:
            for fname, rsize in rem_map.items():
                if not SAFE_MEDIA_NAME_RE.match(fname):
                    continue
                if loc_map.get(fname) == rsize and rsize > 0:
                    continue
                try:
                    _, raw = _peer_http(
                        base_url,
                        f"/sync/media/{kind}/{urllib.parse.quote(fname)}",
                        pin=pin,
                        timeout=20,
                    )
                    if save_synced_media_file(kind, fname, raw):
                        downloaded += 1
                except Exception:
                    pass
        if upload_missing:
            directory = _media_dir_for_kind(kind)
            for fname, lsize in loc_map.items():
                if rem_map.get(fname) == lsize and lsize > 0:
                    continue
                fpath = directory / fname
                if not fpath.is_file():
                    continue
                try:
                    _peer_http(
                        base_url,
                        f"/sync/media/{kind}/{urllib.parse.quote(fname)}",
                        method="PUT",
                        pin=pin,
                        raw_body=fpath.read_bytes(),
                        timeout=20,
                    )
                    uploaded += 1
                except Exception:
                    pass
    return {"media_downloaded": downloaded, "media_uploaded": uploaded}


def sync_with_peer(
    peer_addr: str,
    pin: str,
    *,
    direction: str = "two_way",
    strategy: str = "smart_merge",
    sync_media: bool = True,
) -> dict[str, Any]:
    """
    Karşı cihazla (PC ↔ Android) tam eşitleme yapar:
      - direction='two_way' : Karşıdan al + akıllı birleştir + birleşmiş hali karşıya gönder (iki taraf da güncel!)
      - direction='pull'    : Karşıdan bu cihaza al (smart_merge veya replace)
      - direction='push'    : Bu cihazdan karşıya gönder (smart_merge veya replace)
    """
    t0 = time.monotonic()
    base_url, clean_pin = parse_peer_input(peer_addr, pin)
    if not clean_pin:
        raise ValueError("Eşitleme için karşı cihazda görünen 6 haneli PIN kodu gerekli.")

    dir_mode = str(direction or "two_way").strip().lower()
    if dir_mode not in ("two_way", "pull", "push"):
        dir_mode = "two_way"
    strat = str(strategy or "smart_merge").strip().lower()
    if strat not in ("smart_merge", "replace"):
        strat = "smart_merge"

    local_stats: dict[str, Any] = {}
    remote_stats: dict[str, Any] = {}
    remote_manifest: dict[str, Any] = {"covers": [], "gifs": []}
    peer_name = base_url

    if dir_mode in ("two_way", "pull"):
        _, raw = _peer_http(base_url, "/sync/snapshot", pin=clean_pin, timeout=45)
        resp = json.loads(raw.decode("utf-8"))
        peer_name = str(resp.get("device_name") or base_url)
        remote_manifest = resp.get("media_manifest") if isinstance(resp.get("media_manifest"), dict) else remote_manifest
        snap = resp.get("snapshot")
        if not isinstance(snap, dict):
            raise ValueError("Karşı cihaz geçerli bir veri paketi döndürmedi.")
        if dir_mode == "pull" and strat == "replace":
            local_stats = backup.import_full_backup(snap, mode="replace")
        else:
            local_stats = smart_merge_snapshot(snap)

    if dir_mode in ("two_way", "push"):
        local_snap = backup.export_full_backup()
        apply_mode = "replace" if (dir_mode == "push" and strat == "replace") else "smart_merge"
        _, raw = _peer_http(
            base_url,
            "/sync/apply",
            method="POST",
            pin=clean_pin,
            json_body={"mode": apply_mode, "snapshot": local_snap},
            timeout=45,
        )
        resp = json.loads(raw.decode("utf-8"))
        peer_name = str(resp.get("device_name") or peer_name)
        if isinstance(resp.get("media_manifest"), dict):
            remote_manifest = resp["media_manifest"]
        remote_stats = resp.get("stats") if isinstance(resp.get("stats"), dict) else {}

    media_stats = {"media_downloaded": 0, "media_uploaded": 0}
    if sync_media:
        media_stats = _sync_media_files(
            base_url,
            clean_pin,
            remote_manifest,
            download_missing=(dir_mode in ("two_way", "pull")),
            upload_missing=(dir_mode in ("two_way", "push")),
        )

    elapsed = round(time.monotonic() - t0, 2)
    l_add = int(local_stats.get("entries_added") or local_stats.get("imported") or 0)
    l_upd = int(local_stats.get("entries_updated") or 0)
    r_add = int(remote_stats.get("entries_added") or remote_stats.get("imported") or 0)
    r_upd = int(remote_stats.get("entries_updated") or 0)
    m_dl = media_stats["media_downloaded"]
    m_ul = media_stats["media_uploaded"]

    dir_label = {"two_way": "İki Yönlü", "pull": "Karşıdan Al", "push": "Karşıya Gönder"}[dir_mode]
    summary = (
        f"{dir_label} ({peer_name}): "
        f"Bu cihaz +{l_add}/~{l_upd} • Karşı +{r_add}/~{r_upd} • "
        f"Medya ↓{m_dl}/↑{m_ul} ({elapsed} sn)"
    )
    save_device_sync_settings(
        {
            "last_peer_url": base_url,
            "last_sync_at": db.now_iso(),
            "last_sync_summary": summary,
        }
    )
    app_logger.info("device_sync", summary)
    return {
        "ok": True,
        "direction": dir_mode,
        "strategy": strat,
        "peer_url": base_url,
        "peer_name": peer_name,
        "local_stats": local_stats,
        "remote_stats": remote_stats,
        "media_stats": media_stats,
        "elapsed_sec": elapsed,
        "summary": summary,
    }
