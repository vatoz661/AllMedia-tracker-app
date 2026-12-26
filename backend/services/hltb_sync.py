# -*- coding: utf-8 -*-
"""
HowLongToBeat (HLTB) Hibrit Senkronizasyon Servisi (Sıfır Dış Paket — Saf Python Stdlib).
Desteklenen 3 kırılmaz kanal (PC & Android uyumlu):
  A. Kullanıcı Adı ile Hızlı Çekim (Public HLTB profili -> /api/user/{userId}/games/list)
  B. Kırılmaz CSV İçe / Dışa Aktarım (HLTB User Options -> Export CSV, çevrimdışı)
  C. Özel Profil / Cloudflare Yedeği JSON İçe Aktarım (tarayıcıdan kopyalanan gamesList JSON)
Yalnızca 'game' (Oyunlar) kategorisine dokunur; yerel inceleme alt puanlarını ve özel notları korur.
"""

from __future__ import annotations

import csv
import io
import json
import re
import urllib.error
import urllib.parse
from datetime import datetime
from typing import Any

from .. import db, logger as app_logger
from . import hltb as hltb_svc

VALID_CONFLICT_MODES = ("fill_missing", "update_from_hltb")

DEFAULT_HLTB_SYNC_SETTINGS: dict[str, Any] = {
    "username": "",
    "user_id": 0,
    "conflict_mode": "fill_missing",  # fill_missing | update_from_hltb
    "auto_sync_on_start": False,
    "last_sync_at": "",
    "last_sync_source": "",
    "last_sync_summary": "",
}

_MONTH_MAP = {
    "jan": 1, "january": 1, "oca": 1, "ocak": 1,
    "feb": 2, "february": 2, "sub": 2, "şub": 2, "subat": 2, "şubat": 2,
    "mar": 3, "march": 3, "mart": 3,
    "apr": 4, "april": 4, "nis": 4, "nisan": 4,
    "may": 5, "mayis": 5, "mayıs": 5,
    "jun": 6, "june": 6, "haz": 6, "haziran": 6,
    "jul": 7, "july": 7, "tem": 7, "temmuz": 7,
    "aug": 8, "august": 8, "agu": 8, "ağu": 8, "agustos": 8, "ağustos": 8,
    "sep": 9, "sept": 9, "september": 9, "eyl": 9, "eylul": 9, "eylül": 9,
    "oct": 10, "october": 10, "eki": 10, "ekim": 10,
    "nov": 11, "november": 11, "kas": 11, "kasim": 11, "kasım": 11,
    "dec": 12, "december": 12, "ara": 12, "aralik": 12, "aralık": 12,
}


# -------------------- Settings & Status --------------------

def sanitize_hltb_sync_settings(raw: Any, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    base = dict(DEFAULT_HLTB_SYNC_SETTINGS)
    if isinstance(existing, dict):
        base.update(existing)
    if not isinstance(raw, dict):
        return base

    if "username" in raw:
        uname = str(raw.get("username") or "").strip()
        # Allow pasting full profile URL like https://howlongtobeat.com/user/MyName/games
        m = re.search(r"howlongtobeat\.com/user/([^/?#]+)", uname, flags=re.IGNORECASE)
        if m:
            uname = urllib.parse.unquote(m.group(1)).strip()
        uname = uname.lstrip("@")[:80]
        if uname != base.get("username"):
            base["user_id"] = 0
        base["username"] = uname

    if "user_id" in raw:
        try:
            uid = int(raw.get("user_id") or 0)
            base["user_id"] = max(0, uid)
        except (TypeError, ValueError):
            pass

    if "conflict_mode" in raw:
        cm = str(raw.get("conflict_mode") or "fill_missing").strip().lower()
        base["conflict_mode"] = cm if cm in VALID_CONFLICT_MODES else "fill_missing"

    if "auto_sync_on_start" in raw:
        base["auto_sync_on_start"] = bool(raw.get("auto_sync_on_start"))

    for f, max_len in (("last_sync_at", 40), ("last_sync_source", 40), ("last_sync_summary", 280)):
        if f in raw:
            base[f] = str(raw.get(f) or "").strip()[:max_len]

    return base


def load_hltb_sync_settings() -> dict[str, Any]:
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE setting_key = 'hltb_sync_settings'"
            ).fetchone()
        finally:
            conn.close()
    if not row:
        return dict(DEFAULT_HLTB_SYNC_SETTINGS)
    try:
        return sanitize_hltb_sync_settings(json.loads(row["value_json"]))
    except Exception:
        return dict(DEFAULT_HLTB_SYNC_SETTINGS)


def save_hltb_sync_settings(patch: dict[str, Any]) -> dict[str, Any]:
    ts = db.now_iso()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE setting_key = 'hltb_sync_settings'"
            ).fetchone()
            prev = sanitize_hltb_sync_settings(json.loads(row["value_json"])) if row else dict(DEFAULT_HLTB_SYNC_SETTINGS)
            merged = sanitize_hltb_sync_settings(patch, existing=prev)
            conn.execute(
                """
                INSERT INTO settings (setting_key, value_json, updated_at)
                VALUES ('hltb_sync_settings', ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (json.dumps(merged, ensure_ascii=False), ts),
            )
            conn.commit()
            return merged
        finally:
            conn.close()


def get_hltb_sync_status() -> dict[str, Any]:
    cfg = load_hltb_sync_settings()
    total_games = 0
    linked_games = 0
    with_benchmarks = 0
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            rows = conn.execute(
                "SELECT external_id, source_url, review_json FROM entries WHERE category = 'game'"
            ).fetchall()
            total_games = len(rows)
            for r in rows:
                ext = str(r["external_id"] or "").lower()
                src = str(r["source_url"] or "").lower()
                try:
                    rev = json.loads(r["review_json"] or "{}")
                except Exception:
                    rev = {}
                hb = rev.get("hltb") if isinstance(rev.get("hltb"), dict) else {}
                if ext.startswith("hltb:") or "howlongtobeat.com/game/" in src or int(hb.get("hltb_id") or 0) > 0:
                    linked_games += 1
                if any(float(hb.get(k) or 0) > 0 for k in ("main_hours", "main_extra_hours", "completionist_hours")):
                    with_benchmarks += 1
        finally:
            conn.close()

    return {
        "ok": True,
        "settings": cfg,
        "stats": {
            "total_games": total_games,
            "linked_games": linked_games,
            "with_benchmarks": with_benchmarks,
            "missing_benchmarks": max(0, total_games - with_benchmarks),
        },
        "export_help_url": f"{hltb_svc.HLTB_BASE}/user",
    }


# -------------------- Data Parsing & Normalization Helpers --------------------

def parse_hltb_date(raw: Any) -> str:
    """HLTB tarih formatlarını güvenli YYYY-MM-DD biçimine çevirir."""
    s = str(raw or "").strip()
    if not s or s.startswith("0000") or s in ("-", "—", "N/A", "null", "None"):
        return ""
    if " " in s and re.match(r"^\d{4}-\d{2}-\d{2}\s", s):
        s = s.split(" ", 1)[0]
    direct = db.parse_flexible_date(s)
    if direct:
        return direct
    # DD.MM.YYYY or MM/DD/YYYY
    m_slash = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$", s)
    if m_slash:
        a, b, y = int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3))
        if 1970 <= y <= 2100:
            if a <= 12 and b <= 31 and "/" in s:
                return f"{y:04d}-{a:02d}-{b:02d}"
            if b <= 12 and a <= 31:
                return f"{y:04d}-{b:02d}-{a:02d}"
    # Month DD, YYYY (e.g. "February 24, 2022" or "Feb 24, 2022")
    m_en = re.match(r"^([A-Za-zÇĞİÖŞÜçğıöşü]+)\.?\s+(\d{1,2}),?\s+(\d{4})$", s)
    if m_en:
        mo = _MONTH_MAP.get(m_en.group(1).lower())
        d = int(m_en.group(2))
        y = int(m_en.group(3))
        if mo and 1 <= d <= 31 and 1970 <= y <= 2100:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    return ""


def parse_hltb_hours(raw: Any, *, raw_is_seconds: bool = False) -> float:
    """HLTB saniye, ondalık saat veya '42h 30m' / '12½ Hours' / '42:30:00' metnini saate çevirir."""
    if raw is None or raw == "":
        return 0.0
    if isinstance(raw, (int, float)):
        v = float(raw)
        if v <= 0:
            return 0.0
        return round(v / 3600.0, 1) if raw_is_seconds else round(v, 1)

    s = str(raw).strip()
    if not s or s in ("--", "-", "—", "0", "0h", "00:00:00", "N/A"):
        return 0.0
    s = s.replace("½", ".5").replace(",", ".")

    # HH:MM:SS or HH:MM
    m_hms = re.match(r"^(\d+):(\d{1,2})(?::(\d{1,2}))?$", s)
    if m_hms:
        h = int(m_hms.group(1))
        mi = int(m_hms.group(2))
        sc = int(m_hms.group(3) or 0)
        return round(h + mi / 60.0 + sc / 3600.0, 1)

    # Xh Ym / X Hours Y Mins
    m_hm = re.search(r"(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours|saat)\b", s, flags=re.IGNORECASE)
    m_min = re.search(r"(\d+(?:\.\d+)?)\s*(?:m|min|mins|minute|minutes|dk)\b", s, flags=re.IGNORECASE)
    if m_hm or m_min:
        hrs = float(m_hm.group(1)) if m_hm else 0.0
        mins = float(m_min.group(1)) if m_min else 0.0
        return round(hrs + mins / 60.0, 1)

    # Pure numeric string
    m_num = re.search(r"(\d+(?:\.\d+)?)", s)
    if m_num:
        val = float(m_num.group(1))
        if val <= 0:
            return 0.0
        return round(val / 3600.0, 1) if raw_is_seconds else round(val, 1)
    return 0.0


def parse_hltb_rating(raw: Any) -> float:
    """HLTB puanını (0–100 veya 0–10 veya %85) Medya Günlüğü 0–10 ölçeğine dönüştürür."""
    if raw is None or raw == "":
        return 0.0
    s = str(raw).strip().replace("%", "").replace(",", ".")
    if "/" in s:
        left, right = s.split("/", 1)
        try:
            lv, rv = float(left.strip()), float(right.strip())
            if rv > 0 and lv > 0:
                return round(max(0.0, min(10.0, (lv / rv) * 10.0)), 1)
        except ValueError:
            return 0.0
    try:
        v = float(s)
    except ValueError:
        return 0.0
    if v <= 0:
        return 0.0
    if v > 10.0:
        v = v / 10.0
    return round(max(0.0, min(10.0, v)), 1)


def map_hltb_status(
    *,
    list_playing: Any = 0,
    list_comp: Any = 0,
    list_backlog: Any = 0,
    list_retired: Any = 0,
    list_replay: Any = 0,
    status_text: str = "",
) -> tuple[str, bool]:
    """HLTB durum bayraklarını veya metnini (status, is_replay) çiftine çevirir."""
    is_replay = bool(_truthy(list_replay))
    if _truthy(list_playing):
        return "in_progress", is_replay
    if _truthy(list_comp):
        return "completed", is_replay
    if _truthy(list_retired):
        return "dropped", is_replay
    if _truthy(list_backlog):
        return "planned", is_replay
    if is_replay:
        return "in_progress", True

    low = str(status_text or "").strip().lower()
    if any(k in low for k in ("playing", "devam", "in progress", "in_progress", "current")):
        return "in_progress", ("replay" in low)
    if any(k in low for k in ("completed", "complete", "beat", "bitirdim", "finished")):
        return "completed", ("replay" in low)
    if any(k in low for k in ("retired", "dropped", "bıraktım", "biraktim", "abandoned")):
        return "dropped", False
    if any(k in low for k in ("hold", "paused", "beklemede", "on_hold")):
        return "on_hold", False
    if any(k in low for k in ("replay", "replaying")):
        return "in_progress", True
    if any(k in low for k in ("backlog", "planned", "plan", "wishlist", "queue")):
        return "planned", False
    return "planned", False


def _truthy(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val > 0
    s = str(val or "").strip().lower()
    return s in ("1", "true", "yes", "x", "y", "✓", "evet", "checked")


def extract_hltb_id_from_url(url: str) -> int:
    m = re.search(r"howlongtobeat\.com/(?:game|submit/game)/(\d+)", str(url or ""), flags=re.IGNORECASE)
    return int(m.group(1)) if m else 0


# -------------------- JSON & CSV Parsers --------------------

def parse_hltb_user_json_records(raw_obj: Any) -> list[dict[str, Any]]:
    """
    HLTB /api/user/{id}/games/list JSON yanıtını veya düz liste JSON'unu
    standart HLTB kayıt listesine dönüştürür.
    """
    rows: list[Any] = []
    if isinstance(raw_obj, list):
        rows = raw_obj
    elif isinstance(raw_obj, dict):
        if isinstance(raw_obj.get("data"), dict) and isinstance(raw_obj["data"].get("gamesList"), list):
            rows = raw_obj["data"]["gamesList"]
        elif isinstance(raw_obj.get("gamesList"), list):
            rows = raw_obj["gamesList"]
        elif isinstance(raw_obj.get("games"), list):
            rows = raw_obj["games"]
        elif isinstance(raw_obj.get("data"), list):
            rows = raw_obj["data"]

    normalized: list[dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        title = str(item.get("custom_title") or item.get("game_name") or item.get("title") or "").strip()
        if not title:
            continue
        raw_gid = item.get("game_id") or item.get("hltb_id") or item.get("id") or 0
        try:
            gid = int(raw_gid or 0)
        except (TypeError, ValueError):
            gid = 0
        if gid <= 0 and item.get("hltb_url"):
            gid = extract_hltb_id_from_url(str(item["hltb_url"]))

        status, is_replay = map_hltb_status(
            list_playing=item.get("list_playing"),
            list_comp=item.get("list_comp") or item.get("list_completed"),
            list_backlog=item.get("list_backlog"),
            list_retired=item.get("list_retired"),
            list_replay=item.get("list_replay"),
            status_text=str(item.get("status") or item.get("play_status") or ""),
        )

        # Personal playtime (HLTB stores personal logged seconds in comp_main/comp_plus/comp_100/invested_pro)
        personal_h = 0.0
        playstyle = "main_extra"
        for field_name, pstyle in (
            ("comp_100", "completionist"),
            ("comp_plus", "main_extra"),
            ("comp_main", "main"),
            ("invested_pro", "main"),
            ("comp_speed", "main"),
        ):
            val = item.get(field_name)
            if isinstance(val, (int, float)) and val > 0:
                personal_h = parse_hltb_hours(val, raw_is_seconds=(val >= 60))
                playstyle = pstyle
                break
        if personal_h <= 0 and item.get("hours_played") is not None:
            personal_h = parse_hltb_hours(item.get("hours_played"), raw_is_seconds=False)

        # Community averages if present (comp_main_avg / game_comp_main / hltb_main)
        bench_main = parse_hltb_hours(
            item.get("comp_main_avg") or item.get("game_comp_main") or item.get("hltb_main"),
            raw_is_seconds=isinstance(item.get("comp_main_avg") or item.get("game_comp_main"), (int, float))
            and float(item.get("comp_main_avg") or item.get("game_comp_main") or 0) > 600,
        )
        bench_plus = parse_hltb_hours(
            item.get("comp_plus_avg") or item.get("game_comp_plus") or item.get("hltb_plus"),
            raw_is_seconds=isinstance(item.get("comp_plus_avg") or item.get("game_comp_plus"), (int, float))
            and float(item.get("comp_plus_avg") or item.get("game_comp_plus") or 0) > 600,
        )
        bench_100 = parse_hltb_hours(
            item.get("comp_100_avg") or item.get("game_comp_100") or item.get("hltb_100"),
            raw_is_seconds=isinstance(item.get("comp_100_avg") or item.get("game_comp_100"), (int, float))
            and float(item.get("comp_100_avg") or item.get("game_comp_100") or 0) > 600,
        )

        img = str(item.get("game_image") or item.get("cover_url") or "").strip()
        cover_url = ""
        if img:
            cover_url = img if img.startswith(("http://", "https://", "/api/")) else f"{hltb_svc.HLTB_BASE}/games/{img}"

        rating = parse_hltb_rating(item.get("review_score") if item.get("review_score") not in (None, "", 0) else item.get("rating"))
        start_date = parse_hltb_date(item.get("date_start") or item.get("start_date"))
        end_date = parse_hltb_date(item.get("date_complete") or item.get("end_date") or item.get("completion_date"))
        platform = str(item.get("platform") or "").strip()[:80]
        notes = str(item.get("review_notes") or item.get("notes") or "").strip()[:2000]
        rel_date = db.parse_flexible_release_date(item.get("release_world") or item.get("release_date"))

        normalized.append(
            {
                "hltb_id": gid,
                "title": title[:200],
                "status": status,
                "is_replay": is_replay,
                "platform": platform,
                "hours_played": personal_h,
                "playstyle": playstyle,
                "bench_main": bench_main,
                "bench_plus": bench_plus,
                "bench_100": bench_100,
                "rating": rating,
                "start_date": start_date,
                "end_date": end_date,
                "notes": notes,
                "cover_url": cover_url,
                "release_date": rel_date,
                "hltb_url": f"{hltb_svc.HLTB_BASE}/game/{gid}" if gid > 0 else str(item.get("hltb_url") or ""),
            }
        )
    return normalized


def parse_hltb_csv_text(csv_text: str) -> list[dict[str, Any]]:
    """HLTB Export CSV (ve Playnite/Backloggd HLTB CSV varyasyonlarını) esnekçe ayrıştırır."""
    text = str(csv_text or "").lstrip("\ufeff").strip()
    if not text:
        raise ValueError("CSV içeriği boş.")

    # Auto-detect delimiter (, or ;)
    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = ";" if (first_line.count(";") > first_line.count(",")) else ","

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("CSV başlık satırı okunamadı.")

    def _norm_col(name: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(name or "").strip().lower())

    def _pick(row_map: dict[str, str], aliases: tuple[str, ...]) -> str:
        for a in aliases:
            val = row_map.get(a, "")
            if val:
                return val
        return ""

    out: list[dict[str, Any]] = []
    for raw_row in reader:
        if not isinstance(raw_row, dict):
            continue
        rmap = {_norm_col(k): str(v or "").strip() for k, v in raw_row.items() if k}
        title = _pick(rmap, ("title", "game", "gamename", "gametitle", "name", "isim"))
        if not title:
            continue

        hltb_url = _pick(rmap, ("hltburl", "url", "link", "sourceurl"))
        raw_id = _pick(rmap, ("hltbid", "gameid", "id"))
        gid = int(raw_id) if raw_id.isdigit() else extract_hltb_id_from_url(hltb_url)

        status, is_replay = map_hltb_status(
            list_playing=_pick(rmap, ("playing", "listplaying")),
            list_comp=_pick(rmap, ("completed", "complete", "listcomp")),
            list_backlog=_pick(rmap, ("backlog", "listbacklog")),
            list_retired=_pick(rmap, ("retired", "dropped", "listretired")),
            list_replay=_pick(rmap, ("replay", "replays", "listreplay")),
            status_text=_pick(rmap, ("status", "playstatus", "list", "durum")),
        )

        # Playtime / Hours Played
        hours_played = parse_hltb_hours(
            _pick(rmap, ("hoursplayed", "playtime", "progress", "timeplayed", "time", "sure", "saat", "mainstory"))
        )
        bench_main = parse_hltb_hours(_pick(rmap, ("mainstory", "main", "compmain", "hltbmain")))
        bench_plus = parse_hltb_hours(_pick(rmap, ("mainextras", "mainextra", "mainplus", "compplus", "hltbplus")))
        bench_100 = parse_hltb_hours(_pick(rmap, ("completionist", "100", "comp100", "hltb100")))
        if hours_played <= 0:
            hours_played = bench_100 or bench_plus or bench_main

        rating = parse_hltb_rating(_pick(rmap, ("rating0100", "rating", "review", "reviewscore", "score", "puan")))
        start_date = parse_hltb_date(_pick(rmap, ("startdate", "started", "datestart", "baslangic")))
        end_date = parse_hltb_date(_pick(rmap, ("completiondate", "completeddate", "enddate", "datecomplete", "bitis")))
        platform = _pick(rmap, ("platform", "system", "storefront"))[:80]
        notes = _pick(rmap, ("notes", "reviewnotes", "note", "notlar", "comments"))[:2000]
        cover_url = _pick(rmap, ("coverurl", "image", "gameimage"))

        out.append(
            {
                "hltb_id": gid,
                "title": title[:200],
                "status": status,
                "is_replay": is_replay,
                "platform": platform,
                "hours_played": hours_played,
                "playstyle": "main_extra",
                "bench_main": bench_main,
                "bench_plus": bench_plus,
                "bench_100": bench_100,
                "rating": rating,
                "start_date": start_date,
                "end_date": end_date,
                "notes": notes,
                "cover_url": cover_url,
                "release_date": "",
                "hltb_url": f"{hltb_svc.HLTB_BASE}/game/{gid}" if gid > 0 else hltb_url,
            }
        )
    return out


# -------------------- Smart DB Merge Engine (Games Only) --------------------

def merge_hltb_items_into_db(
    items: list[dict[str, Any]],
    *,
    conflict_mode: str = "fill_missing",
    source_label: str = "csv",
) -> dict[str, Any]:
    """
    HLTB oyun kayıtlarını mükerrer oluşturmadan Medya Günlüğü 'game' kategorisiyle birleştirir.
    Yerel özel inceleme verilerini (alt puan, boss, OST) ve özel notları daima korur.
    """
    cmode = conflict_mode if conflict_mode in VALID_CONFLICT_MODES else "fill_missing"
    ts = db.now_iso()
    added = 0
    updated = 0
    skipped = 0
    benchmarks_set = 0

    with db.DB_LOCK:
        conn = db.get_db()
        try:
            existing_rows = [
                db.row_to_dict(r)
                for r in conn.execute("SELECT * FROM entries WHERE category = 'game'").fetchall()
            ]
            by_ext: dict[str, dict[str, Any]] = {}
            by_title: dict[str, dict[str, Any]] = {}
            for row in existing_rows:
                ext = str(row.get("external_id") or "").strip().lower()
                if ext.startswith("hltb:"):
                    by_ext[ext] = row
                gid_src = extract_hltb_id_from_url(str(row.get("source_url") or ""))
                if gid_src > 0:
                    by_ext[f"hltb:{gid_src}"] = row
                tk = db.norm_title_key(str(row.get("title") or ""))
                if tk:
                    by_title[tk] = row

            for item in items:
                title = str(item.get("title") or "").strip()
                if not title:
                    skipped += 1
                    continue
                gid = int(item.get("hltb_id") or 0)
                ext_key = f"hltb:{gid}" if gid > 0 else ""
                tkey = db.norm_title_key(title)
                matched = (by_ext.get(ext_key) if ext_key else None) or (by_title.get(tkey) if tkey else None)

                b_main = float(item.get("bench_main") or 0)
                b_plus = float(item.get("bench_plus") or 0)
                b_100 = float(item.get("bench_100") or 0)
                has_bench = (b_main > 0 or b_plus > 0 or b_100 > 0)
                hltb_url = str(item.get("hltb_url") or (f"{hltb_svc.HLTB_BASE}/game/{gid}" if gid > 0 else ""))
                hours_played = float(item.get("hours_played") or 0)
                prog_total = b_main if b_main > 0 else (b_plus if b_plus > 0 else 0.0)

                if not matched:
                    rev_obj: dict[str, Any] = {}
                    if has_bench or gid > 0:
                        rev_obj["hltb"] = {
                            "hltb_id": gid,
                            "main_hours": b_main,
                            "main_extra_hours": b_plus,
                            "completionist_hours": b_100,
                            "hltb_url": hltb_url,
                            "playstyle": str(item.get("playstyle") or "main_extra"),
                            "source": "HowLongToBeat",
                        }
                        if has_bench:
                            benchmarks_set += 1
                    clean_rev = db.sanitize_review_data(rev_obj)
                    tags = "Replay" if item.get("is_replay") else ""
                    cur = conn.execute(
                        """
                        INSERT INTO entries (
                            title, category, status, start_date, end_date,
                            progress_current, progress_total, progress_unit,
                            rating, platform_meta, notes, cover_url, favorite,
                            external_id, source_url, tags, priority, synopsis, release_date, review_json, created_at, updated_at
                        ) VALUES (?, 'game', ?, ?, ?, ?, ?, 'saat', ?, ?, ?, ?, 0, ?, ?, ?, 'medium', '', ?, ?, ?, ?)
                        """,
                        (
                            title,
                            item.get("status") or "planned",
                            item.get("start_date") or "",
                            item.get("end_date") or "",
                            hours_played,
                            prog_total,
                            float(item.get("rating") or 0),
                            str(item.get("platform") or "")[:80],
                            str(item.get("notes") or "")[:2000],
                            str(item.get("cover_url") or "")[:600],
                            ext_key,
                            hltb_url,
                            tags,
                            str(item.get("release_date") or ""),
                            json.dumps(clean_rev, ensure_ascii=False),
                            ts,
                            ts,
                        ),
                    )
                    new_row = {
                        "id": int(cur.lastrowid),
                        "title": title,
                        "external_id": ext_key,
                        "source_url": hltb_url,
                        "status": item.get("status") or "planned",
                        "progress_current": hours_played,
                        "progress_total": prog_total,
                        "rating": float(item.get("rating") or 0),
                        "platform_meta": str(item.get("platform") or ""),
                        "notes": str(item.get("notes") or ""),
                        "cover_url": str(item.get("cover_url") or ""),
                        "start_date": item.get("start_date") or "",
                        "end_date": item.get("end_date") or "",
                        "review": clean_rev,
                    }
                    if ext_key:
                        by_ext[ext_key] = new_row
                    if tkey:
                        by_title[tkey] = new_row
                    added += 1
                else:
                    loc_id = int(matched["id"])
                    changed = False
                    upd_fields: dict[str, Any] = {}

                    # Always backfill HLTB identity link & missing metadata
                    if ext_key and not str(matched.get("external_id") or "").strip():
                        upd_fields["external_id"] = ext_key
                        by_ext[ext_key] = matched
                        changed = True
                    if hltb_url and not str(matched.get("source_url") or "").strip():
                        upd_fields["source_url"] = hltb_url
                        changed = True
                    if item.get("platform") and not str(matched.get("platform_meta") or "").strip():
                        upd_fields["platform_meta"] = str(item["platform"])[:80]
                        changed = True
                    if item.get("start_date") and not str(matched.get("start_date") or "").strip():
                        upd_fields["start_date"] = item["start_date"]
                        changed = True
                    if item.get("end_date") and not str(matched.get("end_date") or "").strip():
                        upd_fields["end_date"] = item["end_date"]
                        changed = True
                    if item.get("notes") and not str(matched.get("notes") or "").strip():
                        upd_fields["notes"] = str(item["notes"])[:2000]
                        changed = True
                    if item.get("cover_url") and not str(matched.get("cover_url") or "").strip():
                        upd_fields["cover_url"] = str(item["cover_url"])[:600]
                        changed = True

                    # Status / Playtime / Rating according to conflict_mode
                    if cmode == "update_from_hltb":
                        if item.get("status") and item["status"] != matched.get("status"):
                            upd_fields["status"] = item["status"]
                            changed = True
                        if hours_played > 0 and abs(hours_played - float(matched.get("progress_current") or 0)) >= 0.1:
                            upd_fields["progress_current"] = hours_played
                            changed = True
                        if float(item.get("rating") or 0) > 0 and abs(float(item["rating"]) - float(matched.get("rating") or 0)) >= 0.1:
                            upd_fields["rating"] = float(item["rating"])
                            changed = True
                    else:
                        # fill_missing: preserve local non-zero values
                        if hours_played > 0 and float(matched.get("progress_current") or 0) <= 0:
                            upd_fields["progress_current"] = hours_played
                            changed = True
                        if float(item.get("rating") or 0) > 0 and float(matched.get("rating") or 0) <= 0:
                            upd_fields["rating"] = float(item["rating"])
                            changed = True

                    # Always merge HLTB benchmarks into review_json.hltb WITHOUT touching sub_ratings/bosses/OST!
                    loc_rev = matched.get("review")
                    if not isinstance(loc_rev, dict):
                        try:
                            loc_rev = json.loads(matched.get("review_json") or "{}")
                        except Exception:
                            loc_rev = {}
                    loc_rev = dict(loc_rev)
                    cur_hb = dict(loc_rev.get("hltb") or {}) if isinstance(loc_rev.get("hltb"), dict) else {}
                    hb_changed = False
                    if gid > 0 and not cur_hb.get("hltb_id"):
                        cur_hb["hltb_id"] = gid
                        hb_changed = True
                    if hltb_url and not cur_hb.get("hltb_url"):
                        cur_hb["hltb_url"] = hltb_url
                        hb_changed = True
                    if b_main > 0 and float(cur_hb.get("main_hours") or 0) <= 0:
                        cur_hb["main_hours"] = b_main
                        hb_changed = True
                    if b_plus > 0 and float(cur_hb.get("main_extra_hours") or 0) <= 0:
                        cur_hb["main_extra_hours"] = b_plus
                        hb_changed = True
                    if b_100 > 0 and float(cur_hb.get("completionist_hours") or 0) <= 0:
                        cur_hb["completionist_hours"] = b_100
                        hb_changed = True
                    if hb_changed:
                        cur_hb.setdefault("source", "HowLongToBeat")
                        loc_rev["hltb"] = cur_hb
                        clean_rev = db.sanitize_review_data(loc_rev)
                        upd_fields["review_json"] = json.dumps(clean_rev, ensure_ascii=False)
                        matched["review"] = clean_rev
                        if has_bench:
                            benchmarks_set += 1
                        changed = True

                    if prog_total > 0 and float(matched.get("progress_total") or 0) <= 0:
                        upd_fields["progress_total"] = prog_total
                        changed = True

                    if changed:
                        upd_fields["updated_at"] = ts
                        cols = ", ".join(f"{k}=?" for k in upd_fields)
                        conn.execute(f"UPDATE entries SET {cols} WHERE id=?", (*upd_fields.values(), loc_id))
                        matched.update(upd_fields)
                        updated += 1
                    else:
                        skipped += 1

            conn.commit()
        finally:
            conn.close()

    summary = f"HLTB ({source_label}): +{added} yeni oyun, {updated} güncellendi, {skipped} değişmedi"
    if benchmarks_set > 0:
        summary += f", {benchmarks_set} kıyaslama süresi eklendi"
    save_hltb_sync_settings(
        {
            "last_sync_at": ts,
            "last_sync_source": source_label,
            "last_sync_summary": summary,
        }
    )
    app_logger.info("hltb_sync", summary)
    return {
        "ok": True,
        "source": source_label,
        "conflict_mode": cmode,
        "total_parsed": len(items),
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "benchmarks_set": benchmarks_set,
        "summary": summary,
    }


# -------------------- Channel A: Public HLTB Profile Pull --------------------

def resolve_hltb_user_id(username: str) -> int:
    """Herkese açık HLTB kullanıcı adından sayısal userId değerini çözer."""
    uname = str(username or "").strip().lstrip("@")
    if not uname:
        raise ValueError("HowLongToBeat kullanıcı adı gerekli.")

    # 1. Try /api/user?n=<username>
    try:
        raw = hltb_svc._http_get_text(
            f"{hltb_svc.HLTB_BASE}/api/user?n={urllib.parse.quote(uname)}",
            timeout=6.0,
        )
        data = json.loads(raw)
        if isinstance(data, dict):
            uid = data.get("user_id") or (data.get("data") or {}).get("user_id")
            if isinstance(uid, int) and uid > 0:
                return uid
            if str(uid or "").isdigit() and int(uid) > 0:
                return int(uid)
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise ValueError(
                "HowLongToBeat şu an Cloudflare/bot koruması döndürdü (HTTP 403). "
                "Çözüm: Aşağıdaki kırılmaz 'CSV / JSON İçe Aktar' sekmesinden HLTB yedeğini saniyeler içinde aktarabilirsin."
            ) from exc
    except Exception:
        pass

    # 2. Fallback: parse /user/<username> Next.js __NEXT_DATA__
    try:
        html_txt = hltb_svc._http_get_text(
            f"{hltb_svc.HLTB_BASE}/user/{urllib.parse.quote(uname)}",
            timeout=7.0,
        )
        m_nd = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', html_txt, flags=re.DOTALL)
        if m_nd:
            nd = json.loads(m_nd.group(1))
            nd_str = json.dumps(nd)
            m_uid = re.search(r'"user_id"\s*:\s*(\d+)', nd_str)
            if m_uid and int(m_uid.group(1)) > 0:
                return int(m_uid.group(1))
        m_plain = re.search(r'"user_id"\s*:\s*(\d+)', html_txt)
        if m_plain and int(m_plain.group(1)) > 0:
            return int(m_plain.group(1))
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise ValueError(
                "HowLongToBeat Cloudflare koruması otomatik çekimi engelledi (HTTP 403). "
                "Aşağıdaki 'CSV / JSON İçe Aktar' bölümünden tek tıkla aktarabilirsin."
            ) from exc
        if exc.code == 404:
            raise ValueError(f"HowLongToBeat üzerinde '{uname}' kullanıcısı bulunamadı.") from exc
    except Exception as exc:
        raise ValueError(f"HowLongToBeat profiline erişilemedi: {exc}") from exc

    raise ValueError(
        f"'{uname}' için HLTB kullanıcı kimliği çözülemedi (profil gizli olabilir). "
        "Profili herkese açık yapabilir veya aşağıdaki CSV / JSON aktarımını kullanabilirsin."
    )


def fetch_hltb_public_user_games(user_id: int) -> list[dict[str, Any]]:
    """HLTB /api/user/{userId}/games/list uç noktasından kullanıcının tüm oyun listelerini çeker."""
    uid = int(user_id or 0)
    if uid <= 0:
        raise ValueError("Geçersiz HLTB user_id.")

    _, token, hp_key, hp_val = hltb_svc._unpack_discovery(hltb_svc._discover_hltb_endpoint_and_token(force=False))
    url = f"{hltb_svc.HLTB_BASE}/api/user/{uid}/games/list"
    all_games: list[dict[str, Any]] = []
    seen_ids: set[tuple[int, str]] = set()

    for page in range(1, 25):
        payload = {
            "user_id": uid,
            "lists": ["playing", "backlog", "replays", "custom", "completed", "retired"],
            "set_playstyle": "comp_all",
            "name": "",
            "platform": "",
            "storefront": "",
            "sortBy": "",
            "sortFlip": 0,
            "view": "",
            "random": 0,
            "limit": 200,
            "currentUserHome": False,
            "page": page,
        }
        try:
            resp = hltb_svc._http_post_json(
                url,
                payload,
                token=token,
                hp_key=hp_key,
                hp_val=hp_val,
                timeout=10.0,
            )
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise ValueError(
                    "HowLongToBeat bu profil listesini doğrudan çekmeye izin vermedi (HTTP "
                    f"{exc.code} — gizli profil veya Cloudflare koruması). "
                    "Aşağıdaki 'CSV / JSON İçe Aktar' yöntemini kullanarak %100 sorunsuz aktarabilirsin."
                ) from exc
            raise ValueError(f"HLTB liste çekimi başarısız (HTTP {exc.code}).") from exc
        except Exception as exc:
            raise ValueError(f"HLTB sunucusuna bağlanılamadı: {exc}") from exc

        batch = parse_hltb_user_json_records(resp)
        if not batch:
            break
        new_in_page = 0
        for g in batch:
            sig = (int(g.get("hltb_id") or 0), db.norm_title_key(g["title"]))
            if sig not in seen_ids:
                seen_ids.add(sig)
                all_games.append(g)
                new_in_page += 1
        if len(batch) < 200 or new_in_page == 0:
            break

    return all_games


def sync_from_hltb_username(username: str = "", conflict_mode: str = "") -> dict[str, Any]:
    cfg = load_hltb_sync_settings()
    uname = str(username or cfg.get("username") or "").strip()
    cmode = str(conflict_mode or cfg.get("conflict_mode") or "fill_missing").strip().lower()
    if not uname:
        raise ValueError("Önce HowLongToBeat kullanıcı adını gir.")

    saved = save_hltb_sync_settings({"username": uname, "conflict_mode": cmode})
    uid = int(saved.get("user_id") or 0)
    if uid <= 0:
        uid = resolve_hltb_user_id(saved["username"])
        save_hltb_sync_settings({"user_id": uid})

    games = fetch_hltb_public_user_games(uid)
    if not games:
        return {
            "ok": True,
            "added": 0,
            "updated": 0,
            "skipped": 0,
            "total_parsed": 0,
            "summary": f"'{saved['username']}' profilinde aktarılacak herkese açık oyun bulunamadı.",
        }
    return merge_hltb_items_into_db(games, conflict_mode=cmode, source_label=f"profil:{saved['username']}")


# -------------------- Channel B & C: CSV / JSON Import & CSV Export --------------------

def sync_from_hltb_csv(csv_text: str, conflict_mode: str = "") -> dict[str, Any]:
    cfg = load_hltb_sync_settings()
    cmode = str(conflict_mode or cfg.get("conflict_mode") or "fill_missing").strip().lower()
    items = parse_hltb_csv_text(csv_text)
    if not items:
        raise ValueError("CSV dosyasında geçerli oyun satırı bulunamadı.")
    return merge_hltb_items_into_db(items, conflict_mode=cmode, source_label="CSV")


def sync_from_hltb_json(raw_json: Any, conflict_mode: str = "") -> dict[str, Any]:
    cfg = load_hltb_sync_settings()
    cmode = str(conflict_mode or cfg.get("conflict_mode") or "fill_missing").strip().lower()
    parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    items = parse_hltb_user_json_records(parsed)
    if not items:
        raise ValueError("JSON verisinde geçerli HLTB oyun listesi bulunamadı.")
    return merge_hltb_items_into_db(items, conflict_mode=cmode, source_label="JSON")


def build_hltb_export_csv() -> dict[str, Any]:
    """Kütüphanedeki tüm oyunları HLTB uyumlu CSV olarak dışa aktarır."""
    status_out_map = {
        "in_progress": "Playing",
        "completed": "Completed",
        "planned": "Backlog",
        "on_hold": "On Hold",
        "dropped": "Retired",
    }
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            rows = [
                db.row_to_dict(r)
                for r in conn.execute("SELECT * FROM entries WHERE category = 'game' ORDER BY title COLLATE NOCASE ASC").fetchall()
            ]
        finally:
            conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Title",
            "Platform",
            "Play Status",
            "Start Date",
            "Completion Date",
            "Hours Played",
            "Main Story",
            "Main + Extras",
            "Completionist",
            "Review",
            "Notes",
            "HLTB URL",
        ]
    )
    for r in rows:
        rev = r.get("review") if isinstance(r.get("review"), dict) else {}
        hb = rev.get("hltb") if isinstance(rev.get("hltb"), dict) else {}
        ext = str(r.get("external_id") or "")
        gid = int(ext.split(":", 1)[1]) if ext.startswith("hltb:") and ext.split(":", 1)[1].isdigit() else int(hb.get("hltb_id") or 0)
        hltb_url = str(hb.get("hltb_url") or r.get("source_url") or (f"{hltb_svc.HLTB_BASE}/game/{gid}" if gid > 0 else ""))
        score_100 = int(round(float(r.get("rating") or 0) * 10)) if float(r.get("rating") or 0) > 0 else ""
        writer.writerow(
            [
                r.get("title") or "",
                r.get("platform_meta") or "",
                status_out_map.get(str(r.get("status") or ""), "Backlog"),
                r.get("start_date") or "",
                r.get("end_date") or "",
                r.get("progress_current") if float(r.get("progress_current") or 0) > 0 else "",
                hb.get("main_hours") if float(hb.get("main_hours") or 0) > 0 else "",
                hb.get("main_extra_hours") if float(hb.get("main_extra_hours") or 0) > 0 else "",
                hb.get("completionist_hours") if float(hb.get("completionist_hours") or 0) > 0 else "",
                score_100,
                r.get("notes") or "",
                hltb_url,
            ]
        )

    csv_str = "\ufeff" + buf.getvalue()
    stamp = datetime.now().strftime("%Y%m%d")
    return {
        "ok": True,
        "filename": f"medya-gunlugu-hltb-{stamp}.csv",
        "exported_count": len(rows),
        "csv": csv_str,
    }
