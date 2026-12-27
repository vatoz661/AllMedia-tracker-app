# -*- coding: utf-8 -*-
"""SQLite veritabanı bağlantısı, şema yönetimi, geçişler (migrations) ve doğrulayıcılar."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import urllib.parse
from datetime import datetime
from typing import Any

from . import config

DB_LOCK = threading.Lock()


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def norm_title_key(title: str) -> str:
    return re.sub(r"[^\w]+", "", str(title or "").casefold(), flags=re.UNICODE).replace("_", "")


def parse_flexible_date(raw: Any) -> str:
    """YYYY-MM-DD veya MM-DD-YY tarihlerini güvenli YYYY-MM-DD biçimine çevirir."""
    s = str(raw or "").strip()
    if not s or s.startswith("0000") or "00-00" in s:
        return ""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1950 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
        return ""
    m2 = re.match(r"^(\d{2})-(\d{2})-(\d{2})$", s)
    if m2:
        a, b, yy = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        year = 2000 + yy if yy <= 69 else 1900 + yy
        mo, d = (a, b) if 1 <= a <= 12 and 1 <= b <= 31 else ((b, a) if 1 <= b <= 12 and 1 <= a <= 31 else (0, 0))
        if mo and d:
            return f"{year:04d}-{mo:02d}-{d:02d}"
    return ""


def parse_flexible_release_date(raw: Any, strict: bool = False) -> str:
    """Esnek çıkış tarihi doğrulayıcısı: YYYY-MM-DD, YYYY-MM, YYYY veya DD.MM.YYYY kabul eder."""
    s = str(raw or "").strip()
    if not s:
        return ""
    # YYYY-MM-DD
    m_full = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m_full:
        y, mo, d = int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))
        if 1800 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    # DD.MM.YYYY or DD/MM/YYYY
    m_tr = re.match(r"^(\d{1,2})[./](\d{1,2})[./](\d{4})$", s)
    if m_tr:
        d, mo, y = int(m_tr.group(1)), int(m_tr.group(2)), int(m_tr.group(3))
        if 1800 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    # YYYY-MM
    m_ym = re.match(r"^(\d{4})-(\d{1,2})$", s)
    if m_ym:
        y, mo = int(m_ym.group(1)), int(m_ym.group(2))
        if 1800 <= y <= 2100 and 1 <= mo <= 12:
            return f"{y:04d}-{mo:02d}"
    # YYYY
    m_y = re.match(r"^(\d{4})$", s)
    if m_y:
        y = int(m_y.group(1))
        if 1800 <= y <= 2100:
            return f"{y:04d}"
    if strict:
        raise ValueError("Geçersiz çıkış tarihi formatı. Örn: 2022-02-25, 2026-11 veya 1965")
    return ""


def ensure_directories() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.COVERS_DIR.mkdir(parents=True, exist_ok=True)
    config.GIFS_DIR.mkdir(parents=True, exist_ok=True)
    config.PLUGINS_USER_DIR.mkdir(parents=True, exist_ok=True)
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(config.DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    ensure_directories()
    with DB_LOCK:
        conn = get_db()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'in_progress',
                    start_date TEXT DEFAULT '',
                    end_date TEXT DEFAULT '',
                    progress_current REAL DEFAULT 0,
                    progress_total REAL DEFAULT 0,
                    progress_unit TEXT DEFAULT '',
                    rating REAL DEFAULT 0,
                    platform_meta TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    cover_url TEXT DEFAULT '',
                    favorite INTEGER DEFAULT 0,
                    external_id TEXT DEFAULT '',
                    source_url TEXT DEFAULT '',
                    tags TEXT DEFAULT '',
                    priority TEXT NOT NULL DEFAULT 'medium',
                    synopsis TEXT DEFAULT '',
                    release_date TEXT DEFAULT '',
                    review_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_entries_category ON entries(category);
                CREATE INDEX IF NOT EXISTS idx_entries_status ON entries(status);
                CREATE INDEX IF NOT EXISTS idx_entries_end_date ON entries(end_date);

                CREATE TABLE IF NOT EXISTS tier_lists (
                    list_key TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    tiers_json TEXT NOT NULL,
                    placements_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS award_lists (
                    list_key TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    subtitle TEXT NOT NULL DEFAULT '',
                    awards_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    setting_key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    entry_id INTEGER NOT NULL,
                    season INTEGER NOT NULL DEFAULT 1,
                    episode_number INTEGER NOT NULL,
                    title TEXT DEFAULT '',
                    rating REAL DEFAULT 0,
                    watched INTEGER DEFAULT 0,
                    note TEXT DEFAULT '',
                    air_date TEXT DEFAULT '',
                    runtime INTEGER DEFAULT 0,
                    is_filler INTEGER DEFAULT 0,
                    is_recap INTEGER DEFAULT 0,
                    is_favorite INTEGER DEFAULT 0,
                    sub_ratings_json TEXT DEFAULT '{}',
                    tags TEXT DEFAULT '',
                    is_spoiler INTEGER DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    UNIQUE(entry_id, season, episode_number),
                    FOREIGN KEY(entry_id) REFERENCES entries(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_episodes_entry ON episodes(entry_id, season, episode_number);

                CREATE TABLE IF NOT EXISTS gifs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    gif_url TEXT NOT NULL,
                    source_url TEXT DEFAULT '',
                    tags TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    favorite INTEGER DEFAULT 0,
                    width INTEGER DEFAULT 0,
                    height INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_gifs_updated ON gifs(updated_at);

                CREATE TABLE IF NOT EXISTS calendar_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'game',
                    event_date TEXT NOT NULL,
                    event_type TEXT NOT NULL DEFAULT 'release',
                    priority TEXT NOT NULL DEFAULT 'medium',
                    cover_url TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    linked_entry_id INTEGER DEFAULT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_calendar_events_date ON calendar_events(event_date);

                CREATE TABLE IF NOT EXISTS dramas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    summary TEXT DEFAULT '',
                    platform TEXT NOT NULL DEFAULT 'youtube',
                    parties TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'ongoing',
                    severity INTEGER NOT NULL DEFAULT 3,
                    start_date TEXT DEFAULT '',
                    end_date TEXT DEFAULT '',
                    cover_url TEXT DEFAULT '',
                    tags TEXT DEFAULT '',
                    favorite INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_dramas_status ON dramas(status);
                CREATE INDEX IF NOT EXISTS idx_dramas_updated ON dramas(updated_at);

                CREATE TABLE IF NOT EXISTS drama_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    drama_id INTEGER NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'origin',
                    title TEXT NOT NULL,
                    event_date TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    screenshots_json TEXT NOT NULL DEFAULT '[]',
                    related_entry_id INTEGER DEFAULT NULL,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(drama_id) REFERENCES dramas(id) ON DELETE CASCADE,
                    FOREIGN KEY(related_entry_id) REFERENCES entries(id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_drama_events_drama ON drama_events(drama_id, event_date, sort_order, id);
                CREATE INDEX IF NOT EXISTS idx_drama_events_date ON drama_events(event_date);
                """
            )
            # Safe migrations for pre-existing databases
            entry_cols = {r[1] for r in conn.execute("PRAGMA table_info(entries)").fetchall()}
            for col_name, col_def in (
                ("external_id", "TEXT DEFAULT ''"),
                ("source_url", "TEXT DEFAULT ''"),
                ("tags", "TEXT DEFAULT ''"),
                ("priority", "TEXT NOT NULL DEFAULT 'medium'"),
                ("synopsis", "TEXT DEFAULT ''"),
                ("release_date", "TEXT DEFAULT ''"),
                ("review_json", "TEXT DEFAULT '{}'"),
            ):
                if col_name not in entry_cols:
                    conn.execute(f"ALTER TABLE entries ADD COLUMN {col_name} {col_def}")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_entries_external_id ON entries(external_id)")

            cal_cols = {r[1] for r in conn.execute("PRAGMA table_info(calendar_events)").fetchall()}
            for col_name, col_def in (
                ("priority", "TEXT NOT NULL DEFAULT 'medium'"),
                ("cover_url", "TEXT DEFAULT ''"),
            ):
                if col_name not in cal_cols:
                    conn.execute(f"ALTER TABLE calendar_events ADD COLUMN {col_name} {col_def}")

            ep_cols = {r[1] for r in conn.execute("PRAGMA table_info(episodes)").fetchall()}
            for col_name, col_def in (
                ("air_date", "TEXT DEFAULT ''"),
                ("runtime", "INTEGER DEFAULT 0"),
                ("is_filler", "INTEGER DEFAULT 0"),
                ("is_recap", "INTEGER DEFAULT 0"),
                ("is_favorite", "INTEGER DEFAULT 0"),
                ("sub_ratings_json", "TEXT DEFAULT '{}'"),
                ("tags", "TEXT DEFAULT ''"),
                ("is_spoiler", "INTEGER DEFAULT 0"),
            ):
                if col_name not in ep_cols:
                    conn.execute(f"ALTER TABLE episodes ADD COLUMN {col_name} {col_def}")

            conn.commit()
        finally:
            conn.close()


# -------------------- Row Serializers & Sanitizers --------------------

VALID_REVIEW_PLAYSTYLES = {"main", "main_extra", "completionist"}
VALID_STRUCTURE_MODES = {"bosses", "missions", "regions", "scenes", "arcs", "chapters"}


def _clean_review_http_url(raw: Any, max_len: int = 800) -> str:
    s = str(raw or "").strip()[:max_len]
    if not s:
        return ""
    parsed = urllib.parse.urlparse(s)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return ""
    return s


def sanitize_review_data(raw: Any) -> dict[str, Any]:
    """Gelişmiş Mod verisini (HLTB, alt puanlar, boss/bölüm yorumları, OST listesi) güvenli şekilde doğrular."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    if not isinstance(raw, dict):
        return {}

    out: dict[str, Any] = {}

    # 1. HLTB data
    raw_hltb = raw.get("hltb")
    if isinstance(raw_hltb, dict):
        def _clean_hours(v: Any) -> float:
            try:
                f = float(v or 0)
            except (TypeError, ValueError):
                return 0.0
            return round(max(0.0, min(10000.0, f)), 1)

        ps = str(raw_hltb.get("playstyle") or "main_extra").strip().lower()
        if ps not in VALID_REVIEW_PLAYSTYLES:
            ps = "main_extra"
        try:
            hid = int(raw_hltb.get("hltb_id") or 0)
            hid = hid if hid > 0 else 0
        except (TypeError, ValueError):
            hid = 0
        hltb_clean = {
            "main_hours": _clean_hours(raw_hltb.get("main_hours")),
            "main_extra_hours": _clean_hours(raw_hltb.get("main_extra_hours")),
            "completionist_hours": _clean_hours(raw_hltb.get("completionist_hours")),
            "playstyle": ps,
            "game_name": str(raw_hltb.get("game_name") or "").strip()[:200],
            "hltb_id": hid,
            "hltb_url": _clean_review_http_url(raw_hltb.get("hltb_url")),
            "source": str(raw_hltb.get("source") or "").strip()[:60],
        }
        if any(hltb_clean[k] > 0 for k in ("main_hours", "main_extra_hours", "completionist_hours")) or hltb_clean["hltb_id"]:
            out["hltb"] = hltb_clean

    # 2. Sub-ratings (0..10)
    raw_sr = raw.get("sub_ratings")
    if isinstance(raw_sr, dict):
        sr_clean: dict[str, float] = {}
        for k, v in raw_sr.items():
            key = str(k or "").strip().lower()
            if not re.fullmatch(r"[a-z0-9_]{1,32}", key):
                continue
            try:
                score = round(max(0.0, min(10.0, float(v or 0))), 1)
            except (TypeError, ValueError):
                continue
            if score > 0:
                sr_clean[key] = score
        if sr_clean:
            out["sub_ratings"] = sr_clean

    # 3. Structure mode
    smode = str(raw.get("structure_mode") or "").strip().lower()
    if smode in VALID_STRUCTURE_MODES:
        out["structure_mode"] = smode

    # 4. Boss / Mission / Region / Scene Highlights
    raw_hl = raw.get("highlights")
    if isinstance(raw_hl, list):
        hl_clean: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_hl[:100]):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()[:160]
            if not name:
                continue
            try:
                rating = round(max(0.0, min(10.0, float(item.get("rating") or 0))), 1)
            except (TypeError, ValueError):
                rating = 0.0
            try:
                attempts = max(0, min(99999, int(item.get("attempts") or 0)))
            except (TypeError, ValueError):
                attempts = 0
            hl_clean.append(
                {
                    "id": str(item.get("id") or f"hl_{idx}_{int(time.time())}").strip()[:64],
                    "kind": str(item.get("kind") or "boss").strip().lower()[:24],
                    "name": name,
                    "rating": rating,
                    "difficulty": str(item.get("difficulty") or "").strip()[:40],
                    "attempts": attempts,
                    "favorite": bool(item.get("favorite")),
                    "comment": str(item.get("comment") or "").strip()[:1500],
                }
            )
        if hl_clean:
            out["highlights"] = hl_clean

    # 5. Favorite Soundtracks (OST / OP / ED)
    raw_ost = raw.get("soundtracks")
    if isinstance(raw_ost, list):
        ost_clean: list[dict[str, Any]] = []
        valid_ost_kinds = {"ost", "op", "ed", "insert", "theme"}
        for idx, item in enumerate(raw_ost[:60]):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()[:180]
            if not title:
                continue
            kind = str(item.get("kind") or "ost").strip().lower()
            if kind not in valid_ost_kinds:
                kind = "ost"
            ost_clean.append(
                {
                    "id": str(item.get("id") or f"ost_{idx}_{int(time.time())}").strip()[:64],
                    "title": title,
                    "kind": kind,
                    "url": _clean_review_http_url(item.get("url")),
                    "note": str(item.get("note") or "").strip()[:500],
                    "favorite": bool(item.get("favorite")),
                }
            )
        if ost_clean:
            out["soundtracks"] = ost_clean

    # 6. Game Play Profile (difficulty, completion style, DLC)
    raw_prof = raw.get("play_profile")
    if isinstance(raw_prof, dict):
        diff = str(raw_prof.get("difficulty") or "").strip()[:48]
        comp = str(raw_prof.get("completion_type") or "").strip()[:48]
        dlc_inc = bool(raw_prof.get("dlc_included"))
        dlc_note = str(raw_prof.get("dlc_note") or "").strip()[:240]
        if diff or comp or dlc_inc or dlc_note:
            out["play_profile"] = {
                "difficulty": diff,
                "completion_type": comp,
                "dlc_included": dlc_inc,
                "dlc_note": dlc_note,
            }

    # 7. Custom User Sub-Rating Criteria (e.g. Co-op, Mod Support, Replayability)
    raw_cc = raw.get("custom_criteria")
    if isinstance(raw_cc, list):
        cc_clean: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_cc[:12]):
            if not isinstance(item, dict):
                continue
            lbl = str(item.get("label") or "").strip()[:60]
            if not lbl:
                continue
            try:
                sc = round(max(0.0, min(10.0, float(item.get("score") or 0))), 1)
            except (TypeError, ValueError):
                sc = 0.0
            cc_clean.append(
                {
                    "id": str(item.get("id") or f"cc_{idx}_{int(time.time())}").strip()[:48],
                    "icon": str(item.get("icon") or "⭐").strip()[:8],
                    "label": lbl,
                    "score": sc,
                }
            )
        if cc_clean:
            out["custom_criteria"] = cc_clean

    return out


def sanitize_episode_sub_ratings(raw: Any) -> dict[str, float]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, float] = {}
    for k, v in raw.items():
        key = str(k or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9_]{1,32}", key):
            continue
        try:
            score = round(max(0.0, min(10.0, float(v or 0))), 1)
        except (TypeError, ValueError):
            continue
        if score > 0:
            out[key] = score
    return out


def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    keys = set(row.keys())
    review_obj: dict[str, Any] = {}
    if "review_json" in keys and row["review_json"]:
        try:
            parsed_rv = json.loads(row["review_json"])
            if isinstance(parsed_rv, dict):
                review_obj = parsed_rv
        except Exception:
            review_obj = {}
    return {
        "id": row["id"],
        "title": row["title"],
        "category": row["category"],
        "status": row["status"],
        "start_date": row["start_date"] or "",
        "end_date": row["end_date"] or "",
        "progress_current": row["progress_current"] if row["progress_current"] is not None else 0,
        "progress_total": row["progress_total"] if row["progress_total"] is not None else 0,
        "progress_unit": row["progress_unit"] or config.default_unit_for_category(row["category"]),
        "rating": row["rating"] if row["rating"] is not None else 0,
        "platform_meta": row["platform_meta"] or "",
        "notes": row["notes"] or "",
        "cover_url": row["cover_url"] or "",
        "favorite": bool(row["favorite"]),
        "external_id": (row["external_id"] or "") if "external_id" in keys else "",
        "source_url": (row["source_url"] or "") if "source_url" in keys else "",
        "tags": (row["tags"] or "") if "tags" in keys else "",
        "priority": (row["priority"] or "medium") if "priority" in keys else "medium",
        "synopsis": (row["synopsis"] or "") if "synopsis" in keys else "",
        "release_date": (row["release_date"] or "") if "release_date" in keys else "",
        "review": review_obj,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def sanitize_entry_payload(data: dict[str, Any], partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not partial or "title" in data:
        title = str(data.get("title", "")).strip()
        if not title:
            raise ValueError("İsim boş bırakılamaz.")
        out["title"] = title[:240]

    if not partial or "category" in data:
        category = str(data.get("category", "game")).strip()
        if category not in config.VALID_CATEGORIES:
            raise ValueError(f"Geçersiz kategori: {category}")
        out["category"] = category

    if not partial or "status" in data:
        status = str(data.get("status", "in_progress")).strip()
        if status not in config.VALID_STATUSES:
            raise ValueError(f"Geçersiz durum: {status}")
        out["status"] = status

    for date_field in ("start_date", "end_date"):
        if not partial or date_field in data:
            val = str(data.get(date_field, "") or "").strip()
            if val and not re.match(r"^\d{4}-\d{2}-\d{2}$", val):
                raise ValueError(f"Geçersiz tarih formatı ({date_field}): YYYY-AA-GG olmalı.")
            out[date_field] = val

    for num_field in ("progress_current", "progress_total", "rating"):
        if not partial or num_field in data:
            raw = data.get(num_field, 0)
            if raw in ("", None):
                val_num = 0.0
            else:
                try:
                    val_num = float(raw)
                except (TypeError, ValueError):
                    val_num = 0.0
            if num_field == "rating":
                val_num = max(0.0, min(10.0, round(val_num, 1)))
            else:
                val_num = max(0.0, round(val_num, 2))
            out[num_field] = val_num

    if not partial or "progress_unit" in data:
        unit = str(data.get("progress_unit", "") or "").strip()
        if not unit and "category" in out:
            unit = config.default_unit_for_category(out["category"])
        out["progress_unit"] = unit[:32]

    if not partial or "platform_meta" in data:
        out["platform_meta"] = str(data.get("platform_meta", "") or "").strip()[:160]

    if not partial or "notes" in data:
        out["notes"] = str(data.get("notes", "") or "").strip()[:8000]

    if not partial or "cover_url" in data:
        out["cover_url"] = str(data.get("cover_url", "") or "").strip()[:1200]

    if not partial or "favorite" in data:
        out["favorite"] = 1 if data.get("favorite") else 0

    if "external_id" in data:
        out["external_id"] = str(data.get("external_id", "") or "").strip()[:120]

    if not partial or "source_url" in data:
        surl = str(data.get("source_url", "") or "").strip()[:1200]
        if surl:
            parsed = urllib.parse.urlparse(surl)
            if parsed.scheme not in ("http", "https"):
                raise ValueError("Bağlantı http:// veya https:// ile başlamalı.")
        out["source_url"] = surl

    if not partial or "tags" in data:
        raw_tags = str(data.get("tags", "") or "").strip()
        out["tags"] = ", ".join(t.strip() for t in raw_tags.split(",") if t.strip())[:400]

    if not partial or "priority" in data:
        prio = str(data.get("priority", "medium") or "medium").strip().lower()
        out["priority"] = prio if prio in config.VALID_PRIORITIES else "medium"

    if not partial or "synopsis" in data:
        out["synopsis"] = str(data.get("synopsis", "") or "").strip()[:4000]

    if not partial or "release_date" in data:
        out["release_date"] = parse_flexible_release_date(data.get("release_date", ""), strict=True)

    if not partial or "review" in data or "review_json" in data:
        raw_rev = data.get("review") if "review" in data else data.get("review_json")
        out["review_json"] = json.dumps(sanitize_review_data(raw_rev), ensure_ascii=False)

    return out


def episode_row_to_dict(r: sqlite3.Row) -> dict[str, Any]:
    keys = set(r.keys())
    sub_r: dict[str, float] = {}
    if "sub_ratings_json" in keys and r["sub_ratings_json"]:
        try:
            parsed = json.loads(r["sub_ratings_json"])
            if isinstance(parsed, dict):
                sub_r = parsed
        except Exception:
            sub_r = {}
    return {
        "id": r["id"],
        "entry_id": r["entry_id"],
        "season": int(r["season"]),
        "episode_number": int(r["episode_number"]),
        "title": r["title"] or "",
        "rating": float(r["rating"]) if r["rating"] is not None else 0.0,
        "watched": bool(r["watched"]),
        "note": r["note"] or "",
        "air_date": (r["air_date"] or "") if "air_date" in keys else "",
        "runtime": int(r["runtime"] or 0) if "runtime" in keys else 0,
        "is_filler": bool(r["is_filler"]) if "is_filler" in keys else False,
        "is_recap": bool(r["is_recap"]) if "is_recap" in keys else False,
        "is_favorite": bool(r["is_favorite"]) if "is_favorite" in keys else False,
        "sub_ratings": sub_r,
        "tags": (r["tags"] or "") if "tags" in keys else "",
        "is_spoiler": bool(r["is_spoiler"]) if "is_spoiler" in keys else False,
        "updated_at": r["updated_at"],
    }


def calendar_event_row_to_dict(r: sqlite3.Row) -> dict[str, Any]:
    keys = set(r.keys())
    return {
        "id": r["id"],
        "title": r["title"],
        "category": r["category"],
        "event_date": r["event_date"],
        "event_type": r["event_type"] or "release",
        "priority": (r["priority"] or "medium") if "priority" in keys else "medium",
        "cover_url": (r["cover_url"] or "") if "cover_url" in keys else "",
        "notes": r["notes"] or "",
        "linked_entry_id": r["linked_entry_id"],
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def sanitize_calendar_event_payload(data: dict[str, Any], partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not partial or "title" in data:
        title = str(data.get("title", "") or "").strip()
        if not title:
            raise ValueError("Etkinlik / çıkış adı boş bırakılamaz.")
        out["title"] = title[:200]
    if not partial or "category" in data:
        cat = str(data.get("category", "game") or "game").strip()
        if cat not in config.VALID_CATEGORIES:
            raise ValueError(f"Geçersiz kategori: {cat}")
        out["category"] = cat
    if not partial or "event_date" in data:
        dt = parse_flexible_date(data.get("event_date"))
        if not dt:
            raise ValueError("Geçerli bir tarih seçin (YYYY-AA-GG).")
        out["event_date"] = dt
    if not partial or "event_type" in data:
        et = str(data.get("event_type", "release") or "release").strip()
        if et not in ("release", "reminder", "custom"):
            et = "release"
        out["event_type"] = et
    if not partial or "priority" in data:
        prio = str(data.get("priority", "medium") or "medium").strip().lower()
        out["priority"] = prio if prio in config.VALID_PRIORITIES else "medium"
    if not partial or "cover_url" in data:
        out["cover_url"] = str(data.get("cover_url", "") or "").strip()[:1200]
    if not partial or "notes" in data:
        out["notes"] = str(data.get("notes", "") or "").strip()[:2000]
    if "linked_entry_id" in data:
        raw_lid = data.get("linked_entry_id")
        out["linked_entry_id"] = int(raw_lid) if isinstance(raw_lid, int) else None
    return out


def gif_row_to_dict(r: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": r["id"],
        "title": r["title"],
        "gif_url": r["gif_url"],
        "source_url": r["source_url"] or "",
        "tags": r["tags"] or "",
        "notes": r["notes"] or "",
        "favorite": bool(r["favorite"]),
        "width": int(r["width"] or 0),
        "height": int(r["height"] or 0),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def sanitize_gif_payload(data: dict[str, Any], partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not partial or "title" in data:
        title = str(data.get("title", "") or "").strip()
        if not title:
            raise ValueError("GIF için bir isim girin.")
        out["title"] = title[:160]
    if not partial or "gif_url" in data:
        gurl = str(data.get("gif_url", "") or "").strip()
        if not gurl:
            raise ValueError("GIF dosyası veya adresi gerekli.")
        out["gif_url"] = gurl[:1200]
    if not partial or "source_url" in data:
        surl = str(data.get("source_url", "") or "").strip()[:1200]
        if surl:
            parsed = urllib.parse.urlparse(surl)
            if parsed.scheme not in ("http", "https"):
                raise ValueError("Kaynak URL http:// veya https:// ile başlamalı.")
        out["source_url"] = surl
    if not partial or "tags" in data:
        raw_tags = str(data.get("tags", "") or "").strip()
        out["tags"] = ", ".join(t.strip() for t in raw_tags.split(",") if t.strip())[:400]
    if not partial or "notes" in data:
        out["notes"] = str(data.get("notes", "") or "").strip()[:2000]
    if not partial or "favorite" in data:
        out["favorite"] = 1 if data.get("favorite") else 0
    for dim in ("width", "height"):
        if dim in data:
            try:
                out[dim] = max(0, int(data.get(dim) or 0))
            except (TypeError, ValueError):
                out[dim] = 0
    return out


def sanitize_search_engines(raw_map: Any) -> dict[str, list[dict[str, str]]]:
    if not isinstance(raw_map, dict):
        raise ValueError("Geçersiz arama motoru yapılandırması.")
    cleaned: dict[str, list[dict[str, str]]] = {}
    for cat in config.VALID_CATEGORIES:
        items = raw_map.get(cat)
        if items is None:
            cleaned[cat] = [dict(x) for x in config.DEFAULT_SEARCH_ENGINES[cat]]
            continue
        if not isinstance(items, list):
            raise ValueError(f"{cat} için liste bekleniyor.")
        cat_list: list[dict[str, str]] = []
        for idx, item in enumerate(items[:20]):
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()[:60]
            url = str(item.get("url") or "").strip()[:500]
            if not url:
                continue
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError(f"Geçersiz arama URL'si: {url} (http:// veya https:// ile başlamalı)")
            if not name:
                name = parsed.netloc.removeprefix("www.")
            sid = str(item.get("id") or f"se_{cat}_{idx}_{int(time.time())}").strip()[:64]
            cat_list.append({"id": sid, "name": name, "url": url})
        cleaned[cat] = cat_list
    return cleaned


def sanitize_widget_config(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Geçersiz widget yapılandırması.")
    cfg = dict(config.DEFAULT_WIDGET_CONFIG)
    tab = str(raw.get("default_tab", cfg["default_tab"])).strip()
    if tab in ("progress", "backlog", "calendar", "releases", "summary"):
        cfg["default_tab"] = tab
    cats = raw.get("categories")
    if isinstance(cats, list):
        valid_cats = [str(c) for c in cats if str(c) in config.VALID_CATEGORIES]
        cfg["categories"] = valid_cats if valid_cats else list(config.DEFAULT_WIDGET_CONFIG["categories"])
    density = str(raw.get("density", cfg["density"])).strip()
    if density in ("poster", "compact"):
        cfg["density"] = density
    cfg["always_on_top"] = bool(raw.get("always_on_top", cfg["always_on_top"]))
    cfg["locked"] = bool(raw.get("locked", cfg["locked"]))
    try:
        cfg["opacity"] = round(max(0.55, min(1.0, float(raw.get("opacity", cfg["opacity"])))), 2)
    except (TypeError, ValueError):
        pass
    try:
        cfg["max_items"] = max(3, min(100, int(raw.get("max_items", cfg["max_items"]))))
    except (TypeError, ValueError):
        pass
    cfg["show_search_btn"] = bool(raw.get("show_search_btn", cfg["show_search_btn"]))
    cfg["show_progress_bar"] = bool(raw.get("show_progress_bar", cfg["show_progress_bar"]))
    cfg["hide_tabs"] = bool(raw.get("hide_tabs", cfg["hide_tabs"]))
    rscope = str(raw.get("releases_scope", cfg["releases_scope"])).strip()
    if rscope in ("month", "upcoming"):
        cfg["releases_scope"] = rscope
    cfg["releases_hype_only"] = bool(raw.get("releases_hype_only", cfg["releases_hype_only"]))
    for dim, lo, hi in (("width", 300, 760), ("height", 360, 1080)):
        try:
            cfg[dim] = max(lo, min(hi, int(raw.get(dim, cfg[dim]))))
        except (TypeError, ValueError):
            pass
    for pos in ("x", "y"):
        val = raw.get(pos)
        if val is None or val == "":
            cfg[pos] = None
        else:
            try:
                cfg[pos] = int(val)
            except (TypeError, ValueError):
                cfg[pos] = None
    try:
        cfg["auto_refresh_sec"] = max(0, min(300, int(raw.get("auto_refresh_sec", cfg["auto_refresh_sec"]))))
    except (TypeError, ValueError):
        pass
    return cfg


def sanitize_episode_settings(raw: Any) -> dict[str, Any]:
    cfg = dict(config.DEFAULT_EPISODE_SETTINGS)
    if not isinstance(raw, dict):
        return cfg
    cfg["fetch_titles"] = bool(raw.get("fetch_titles", cfg["fetch_titles"]))
    cfg["fetch_dates_runtime"] = bool(raw.get("fetch_dates_runtime", cfg["fetch_dates_runtime"]))
    cfg["fetch_filler"] = bool(raw.get("fetch_filler", cfg["fetch_filler"]))
    cfg["tmdb_api_key"] = str(raw.get("tmdb_api_key") or "").strip()[:400]
    lang = str(raw.get("tmdb_language") or "tr-TR").strip()
    cfg["tmdb_language"] = lang if lang in ("tr-TR", "en-US", "ja-JP") else "tr-TR"
    return cfg


def load_episode_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute(
        "SELECT value_json FROM settings WHERE setting_key = 'episode_settings'"
    ).fetchone()
    if not row:
        return dict(config.DEFAULT_EPISODE_SETTINGS)
    try:
        return sanitize_episode_settings(json.loads(row["value_json"]))
    except Exception:
        return dict(config.DEFAULT_EPISODE_SETTINGS)


def sanitize_cover_settings(raw: Any) -> dict[str, Any]:
    cfg = dict(config.DEFAULT_COVER_SETTINGS)
    if not isinstance(raw, dict):
        return cfg
    cfg["steamgriddb_api_key"] = str(raw.get("steamgriddb_api_key") or "").strip()[:300]
    return cfg


def load_cover_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute(
        "SELECT value_json FROM settings WHERE setting_key = 'cover_settings'"
    ).fetchone()
    if not row:
        return dict(config.DEFAULT_COVER_SETTINGS)
    try:
        return sanitize_cover_settings(json.loads(row["value_json"]))
    except Exception:
        return dict(config.DEFAULT_COVER_SETTINGS)


def _clean_browser_id(val: Any, default: str) -> str:
    s = str(val or "").strip().lower()
    if not s:
        return default
    if re.fullmatch(r"[a-z0-9_-]{1,32}", s):
        return s
    return default


def sanitize_browser_settings(raw: Any) -> dict[str, Any]:
    cfg = dict(config.DEFAULT_BROWSER_SETTINGS)
    if not isinstance(raw, dict):
        return cfg
    eng = str(raw.get("app_window_engine") or cfg["app_window_engine"]).strip().lower()
    cfg["app_window_engine"] = eng if eng in ("auto", "chromium", "webview", "browser") else "auto"
    cfg["app_browser"] = _clean_browser_id(raw.get("app_browser"), "auto")
    cfg["external_browser"] = _clean_browser_id(raw.get("external_browser"), "system")
    oauth_raw = _clean_browser_id(raw.get("oauth_browser"), "system")
    # Eski "auto" (izole pencere) varsayılanını reCAPTCHA döngüsünü önlemek için normal sistem tarayıcısına geçir
    cfg["oauth_browser"] = "system" if oauth_raw == "auto" else oauth_raw
    return cfg


def load_browser_settings(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    if conn is None:
        with DB_LOCK:
            c = get_db()
            try:
                return load_browser_settings(c)
            finally:
                c.close()
    row = conn.execute(
        "SELECT value_json FROM settings WHERE setting_key = 'browser_settings'"
    ).fetchone()
    if not row:
        return dict(config.DEFAULT_BROWSER_SETTINGS)
    try:
        return sanitize_browser_settings(json.loads(row["value_json"]))
    except Exception:
        return dict(config.DEFAULT_BROWSER_SETTINGS)


def sanitize_app_preferences(raw: Any) -> dict[str, Any]:
    cfg = dict(config.DEFAULT_APP_PREFERENCES)
    if not isinstance(raw, dict):
        return cfg

    lang = str(raw.get("language") or cfg["language"]).strip().lower()
    cfg["language"] = lang if lang in ("tr", "en") else "tr"

    theme = str(raw.get("theme") or cfg["theme"]).strip().lower()
    cfg["theme"] = theme if theme in ("dark", "oled", "light") else "dark"

    dens = str(raw.get("card_density") or cfg["card_density"]).strip().lower()
    cfg["card_density"] = dens if dens in ("compact", "normal", "comfortable") else "normal"

    fscale = str(raw.get("font_scale") or cfg["font_scale"]).strip().lower()
    cfg["font_scale"] = fscale if fscale in ("small", "normal", "large") else "normal"

    lay = str(raw.get("layout_mode") or cfg["layout_mode"]).strip().lower()
    cfg["layout_mode"] = lay if lay in ("auto", "compact", "wide") else "auto"

    cfg["auto_mini_sidebar"] = bool(raw.get("auto_mini_sidebar", cfg["auto_mini_sidebar"]))

    cfg["reduce_motion"] = bool(raw.get("reduce_motion", cfg["reduce_motion"]))

    sview = str(raw.get("startup_view") or cfg["startup_view"]).strip().lower()
    cfg["startup_view"] = sview if sview in ("dashboard", "library", "calendar", "dramas", "youtube") else "dashboard"

    lmode = str(raw.get("default_library_mode") or cfg["default_library_mode"]).strip().lower()
    cfg["default_library_mode"] = lmode if lmode in ("grid", "table") else "grid"

    lsort = str(raw.get("default_library_sort") or cfg["default_library_sort"]).strip().lower()
    valid_sorts = {
        "updated_desc", "updated_asc",
        "created_desc", "created_asc",
        "title_asc", "title_desc",
        "rating_desc", "rating_asc",
        "end_desc", "end_asc",
        "start_desc", "start_asc",
        "release_desc", "release_asc",
        "progress_desc", "progress_asc",
        "priority_desc",
    }
    cfg["default_library_sort"] = lsort if lsort in valid_sorts else "updated_desc"

    dfmt = str(raw.get("date_format") or cfg["date_format"]).strip().lower()
    cfg["date_format"] = dfmt if dfmt in ("tr_short", "dmy", "mdy", "iso") else "tr_short"

    rscale = str(raw.get("rating_scale") or cfg["rating_scale"]).strip().lower()
    cfg["rating_scale"] = rscale if rscale in ("ten", "five") else "ten"

    cfg["confirm_delete"] = bool(raw.get("confirm_delete", cfg["confirm_delete"]))
    return cfg


def load_app_preferences(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    if conn is None:
        with DB_LOCK:
            c = get_db()
            try:
                return load_app_preferences(c)
            finally:
                c.close()
    row = conn.execute(
        "SELECT value_json FROM settings WHERE setting_key = 'app_preferences'"
    ).fetchone()
    if not row:
        return dict(config.DEFAULT_APP_PREFERENCES)
    try:
        return sanitize_app_preferences(json.loads(row["value_json"]))
    except Exception:
        return dict(config.DEFAULT_APP_PREFERENCES)
