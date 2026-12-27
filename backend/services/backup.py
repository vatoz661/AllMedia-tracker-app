# -*- coding: utf-8 -*-
"""Tam JSON yedekleme (export) ve geri yükleme (import) servisi."""

from __future__ import annotations

import json
from typing import Any

from .. import config, db
from . import dramas as dramas_svc


def export_full_backup() -> dict[str, Any]:
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            entries = [db.row_to_dict(r) for r in conn.execute("SELECT * FROM entries ORDER BY id ASC").fetchall()]
            tiers = [
                {
                    "list_key": r["list_key"],
                    "title": r["title"],
                    "tiers": json.loads(r["tiers_json"]),
                    "placements": json.loads(r["placements_json"]),
                    "updated_at": r["updated_at"],
                }
                for r in conn.execute("SELECT * FROM tier_lists").fetchall()
            ]
            award_lists = [
                {
                    "list_key": r["list_key"],
                    "title": r["title"],
                    "subtitle": r["subtitle"] or "",
                    "awards": json.loads(r["awards_json"]),
                    "updated_at": r["updated_at"],
                }
                for r in conn.execute("SELECT * FROM award_lists").fetchall()
            ]
            settings_map: dict[str, Any] = {}
            for r in conn.execute("SELECT setting_key, value_json FROM settings").fetchall():
                val = json.loads(r["value_json"])
                if r["setting_key"] == "episode_settings" and isinstance(val, dict):
                    val = dict(val)
                    val["tmdb_api_key"] = ""
                elif r["setting_key"] == "cover_settings" and isinstance(val, dict):
                    val = dict(val)
                    val["steamgriddb_api_key"] = ""
                elif r["setting_key"] == "mal_api_settings" and isinstance(val, dict):
                    val = dict(val)
                    val["client_id"] = ""
                    val["client_secret"] = ""
                    val["access_token"] = ""
                    val["refresh_token"] = ""
                elif r["setting_key"] == "mangadex_sync_settings" and isinstance(val, dict):
                    val = dict(val)
                    val["client_id"] = ""
                    val["client_secret"] = ""
                    val["access_token"] = ""
                    val["refresh_token"] = ""
                    val["token_expires_at"] = 0
                elif r["setting_key"] == "anilist_sync_settings" and isinstance(val, dict):
                    val = dict(val)
                    val["client_id"] = ""
                    val["client_secret"] = ""
                    val["access_token"] = ""
                elif r["setting_key"] == "mal_oauth_pending":
                    continue
                elif r["setting_key"] == "cloud_backup_settings" and isinstance(val, dict):
                    val = dict(val)
                    val["enabled"] = False
                    for sk in (
                        "gdrive_client_id",
                        "gdrive_client_secret",
                        "gdrive_access_token",
                        "gdrive_refresh_token",
                        "webdav_password",
                        "gist_token",
                        "custom_auth_header",
                    ):
                        val[sk] = ""
                elif r["setting_key"].startswith("plugin_cfg:") and isinstance(val, dict):
                    redacted = {}
                    for pk, pv in val.items():
                        low_pk = str(pk).lower()
                        if any(s in low_pk for s in ("secret", "token", "key", "password", "webhook")):
                            redacted[pk] = ""
                        else:
                            redacted[pk] = pv
                    val = redacted
                settings_map[r["setting_key"]] = val
            episodes_out = [
                db.episode_row_to_dict(r)
                for r in conn.execute("SELECT * FROM episodes ORDER BY entry_id ASC, season ASC, episode_number ASC").fetchall()
            ]
            gifs_out = [
                db.gif_row_to_dict(r)
                for r in conn.execute("SELECT * FROM gifs ORDER BY id ASC").fetchall()
            ]
            cal_events_out = [
                db.calendar_event_row_to_dict(r)
                for r in conn.execute("SELECT * FROM calendar_events ORDER BY event_date ASC, id ASC").fetchall()
            ]
            dramas_out = [
                dramas_svc.drama_row_to_dict(r)
                for r in conn.execute("SELECT * FROM dramas ORDER BY id ASC").fetchall()
            ]
            drama_events_out = [
                dramas_svc.drama_event_row_to_dict(r)
                for r in conn.execute("SELECT * FROM drama_events ORDER BY drama_id ASC, id ASC").fetchall()
            ]
        finally:
            conn.close()

    return {
        "app": config.APP_NAME,
        "version": 7,
        "exported_at": db.now_iso(),
        "entries": entries,
        "episodes": episodes_out,
        "gifs": gifs_out,
        "calendar_events": cal_events_out,
        "dramas": dramas_out,
        "drama_events": drama_events_out,
        "tier_lists": tiers,
        "award_lists": award_lists,
        "settings": settings_map,
    }


def import_full_backup(data: dict[str, Any], mode: str = "merge") -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Geçersiz yedek dosyası.")
    entries = data.get("entries", [])
    episodes_in = data.get("episodes", [])
    gifs_in = data.get("gifs", [])
    cal_events_in = data.get("calendar_events", [])
    dramas_in = data.get("dramas", [])
    drama_events_in = data.get("drama_events", [])
    tier_lists = data.get("tier_lists", [])
    award_lists = data.get("award_lists", [])
    settings_map = data.get("settings", {})
    if not isinstance(entries, list):
        raise ValueError("entries listesi bulunamadı.")

    ts = db.now_iso()
    imported_count = 0
    imported_dramas = 0
    id_map: dict[int, int] = {}
    drama_id_map: dict[int, int] = {}

    with db.DB_LOCK:
        conn = db.get_db()
        try:
            if mode == "replace":
                conn.execute("DELETE FROM drama_events")
                conn.execute("DELETE FROM dramas")
                conn.execute("DELETE FROM episodes")
                conn.execute("DELETE FROM entries")
                conn.execute("DELETE FROM gifs")
                conn.execute("DELETE FROM calendar_events")
                conn.execute("DELETE FROM tier_lists")
                conn.execute("DELETE FROM award_lists")

            for item in entries:
                if not isinstance(item, dict):
                    continue
                try:
                    clean = db.sanitize_entry_payload(item, partial=False)
                except ValueError:
                    continue
                old_id = item.get("id")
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
                        str(item.get("created_at") or ts),
                        str(item.get("updated_at") or ts),
                    ),
                )
                if isinstance(old_id, int):
                    id_map[old_id] = int(cur.lastrowid)
                imported_count += 1

            if isinstance(episodes_in, list):
                for ep in episodes_in:
                    if not isinstance(ep, dict):
                        continue
                    orig_eid = ep.get("entry_id")
                    mapped_eid = id_map.get(orig_eid) if isinstance(orig_eid, int) else None
                    if not mapped_eid:
                        continue
                    try:
                        s = max(1, int(ep.get("season", 1)))
                        n = max(1, int(ep.get("episode_number", 1)))
                        r_val = round(max(0.0, min(10.0, float(ep.get("rating") or 0))), 1)
                    except (TypeError, ValueError):
                        continue
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO episodes (
                            entry_id, season, episode_number, title, rating, watched, note,
                            air_date, runtime, is_filler, is_recap, is_favorite, sub_ratings_json, tags, is_spoiler, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            mapped_eid,
                            s,
                            n,
                            str(ep.get("title") or "")[:160],
                            r_val,
                            1 if ep.get("watched") else 0,
                            str(ep.get("note") or "")[:1000],
                            db.parse_flexible_date(ep.get("air_date")),
                            max(0, int(ep.get("runtime") or 0)),
                            1 if ep.get("is_filler") else 0,
                            1 if ep.get("is_recap") else 0,
                            1 if ep.get("is_favorite") else 0,
                            json.dumps(db.sanitize_episode_sub_ratings(ep.get("sub_ratings")), ensure_ascii=False),
                            str(ep.get("tags") or "")[:240],
                            1 if ep.get("is_spoiler") else 0,
                            str(ep.get("updated_at") or ts),
                        ),
                    )

            if isinstance(gifs_in, list):
                for g in gifs_in:
                    if not isinstance(g, dict):
                        continue
                    try:
                        clean_g = db.sanitize_gif_payload(g, partial=False)
                    except ValueError:
                        continue
                    conn.execute(
                        """
                        INSERT INTO gifs (title, gif_url, source_url, tags, notes, favorite, width, height, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            clean_g["title"],
                            clean_g["gif_url"],
                            clean_g["source_url"],
                            clean_g["tags"],
                            clean_g["notes"],
                            clean_g["favorite"],
                            clean_g.get("width", 0),
                            clean_g.get("height", 0),
                            str(g.get("created_at") or ts),
                            str(g.get("updated_at") or ts),
                        ),
                    )

            if isinstance(cal_events_in, list):
                for ce in cal_events_in:
                    if not isinstance(ce, dict):
                        continue
                    try:
                        clean_ce = db.sanitize_calendar_event_payload(ce, partial=False)
                    except ValueError:
                        continue
                    orig_lid = ce.get("linked_entry_id")
                    mapped_lid = id_map.get(orig_lid, orig_lid) if isinstance(orig_lid, int) else None
                    conn.execute(
                        """
                        INSERT INTO calendar_events (title, category, event_date, event_type, priority, cover_url, notes, linked_entry_id, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            clean_ce["title"],
                            clean_ce["category"],
                            clean_ce["event_date"],
                            clean_ce["event_type"],
                            clean_ce["priority"],
                            clean_ce["cover_url"],
                            clean_ce["notes"],
                            mapped_lid,
                            str(ce.get("created_at") or ts),
                            str(ce.get("updated_at") or ts),
                        ),
                    )

            if isinstance(dramas_in, list):
                for dr in dramas_in:
                    if not isinstance(dr, dict):
                        continue
                    try:
                        clean_dr = dramas_svc.sanitize_drama_payload(dr, partial=False)
                    except ValueError:
                        continue
                    old_did = dr.get("id")
                    cur = conn.execute(
                        """
                        INSERT INTO dramas (
                            title, summary, platform, parties, status, severity,
                            start_date, end_date, cover_url, tags, favorite, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            clean_dr["title"],
                            clean_dr["summary"],
                            clean_dr["platform"],
                            clean_dr["parties"],
                            clean_dr["status"],
                            clean_dr["severity"],
                            clean_dr["start_date"],
                            clean_dr["end_date"],
                            clean_dr["cover_url"],
                            clean_dr["tags"],
                            clean_dr["favorite"],
                            str(dr.get("created_at") or ts),
                            str(dr.get("updated_at") or ts),
                        ),
                    )
                    if isinstance(old_did, int):
                        drama_id_map[old_did] = int(cur.lastrowid)
                    imported_dramas += 1

            if isinstance(drama_events_in, list):
                for dev in drama_events_in:
                    if not isinstance(dev, dict):
                        continue
                    orig_did = dev.get("drama_id")
                    mapped_did = drama_id_map.get(orig_did) if isinstance(orig_did, int) else None
                    if not mapped_did:
                        continue
                    try:
                        clean_dev = dramas_svc.sanitize_drama_event_payload(dev, partial=False)
                    except ValueError:
                        continue
                    orig_rel = clean_dev.get("related_entry_id")
                    mapped_rel = id_map.get(orig_rel) if isinstance(orig_rel, int) else None
                    conn.execute(
                        """
                        INSERT INTO drama_events (
                            drama_id, stage, title, event_date, description,
                            sources_json, screenshots_json, related_entry_id, sort_order,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            mapped_did,
                            clean_dev["stage"],
                            clean_dev["title"],
                            clean_dev["event_date"],
                            clean_dev["description"],
                            json.dumps(clean_dev["sources"], ensure_ascii=False),
                            json.dumps(clean_dev["screenshots"], ensure_ascii=False),
                            mapped_rel,
                            clean_dev["sort_order"],
                            str(dev.get("created_at") or ts),
                            str(dev.get("updated_at") or ts),
                        ),
                    )

            def _remap_ref(ref_val: Any) -> int | str | None:
                if isinstance(ref_val, int):
                    return id_map.get(ref_val, ref_val)
                if isinstance(ref_val, str) and ref_val.startswith("drama:"):
                    tail = ref_val.removeprefix("drama:")
                    if tail.isdigit():
                        old_d = int(tail)
                        return f"drama:{drama_id_map.get(old_d, old_d)}"
                return None

            if isinstance(tier_lists, list):
                for tl in tier_lists:
                    if not isinstance(tl, dict) or not tl.get("list_key"):
                        continue
                    placements = tl.get("placements") or {}
                    remapped_placements = {
                        str(tid): [r for r in (_remap_ref(i) for i in ids) if r is not None]
                        for tid, ids in placements.items()
                        if isinstance(ids, list)
                    }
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
                        (
                            str(tl["list_key"]),
                            str(tl.get("title", "")),
                            json.dumps(tl.get("tiers") or config.DEFAULT_TIERS, ensure_ascii=False),
                            json.dumps(remapped_placements, ensure_ascii=False),
                            str(tl.get("updated_at") or ts),
                        ),
                    )

            if isinstance(award_lists, list):
                for al in award_lists:
                    if not isinstance(al, dict) or not al.get("list_key"):
                        continue
                    remapped_awards = []
                    for aw in al.get("awards") or []:
                        if not isinstance(aw, dict):
                            continue
                        new_wid = _remap_ref(aw.get("winner_id"))
                        nids = aw.get("nominee_ids") or []
                        remapped_awards.append(
                            {
                                "id": str(aw.get("id") or f"aw_{len(remapped_awards)}"),
                                "title": str(aw.get("title") or ""),
                                "icon": str(aw.get("icon") or "🏆"),
                                "winner_id": new_wid,
                                "nominee_ids": [r for r in (_remap_ref(n) for n in nids) if r is not None],
                                "note": str(aw.get("note") or ""),
                            }
                        )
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
                        (
                            str(al["list_key"]),
                            str(al.get("title", "")),
                            str(al.get("subtitle", "")),
                            json.dumps(remapped_awards, ensure_ascii=False),
                            str(al.get("updated_at") or ts),
                        ),
                    )

            if isinstance(settings_map, dict):
                for skey, sval in settings_map.items():
                    if not isinstance(sval, dict):
                        continue
                    try:
                        if skey == "search_engines":
                            cleaned = db.sanitize_search_engines(sval)
                        elif skey == "widget_config":
                            cleaned = db.sanitize_widget_config(sval)
                        elif skey == "episode_settings":
                            cleaned = db.sanitize_episode_settings(sval)
                            if not cleaned.get("tmdb_api_key"):
                                prev_ep = db.load_episode_settings(conn)
                                cleaned["tmdb_api_key"] = prev_ep.get("tmdb_api_key", "")
                        elif skey == "cover_settings":
                            cleaned = db.sanitize_cover_settings(sval)
                            if not cleaned.get("steamgriddb_api_key"):
                                prev_cv = db.load_cover_settings(conn)
                                cleaned["steamgriddb_api_key"] = prev_cv.get("steamgriddb_api_key", "")
                        elif skey == "browser_settings":
                            cleaned = db.sanitize_browser_settings(sval)
                        elif skey == "app_preferences":
                            cleaned = db.sanitize_app_preferences(sval)
                        else:
                            continue
                    except ValueError:
                        continue
                    conn.execute(
                        """
                        INSERT INTO settings (setting_key, value_json, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(setting_key) DO UPDATE SET
                            value_json = excluded.value_json,
                            updated_at = excluded.updated_at
                        """,
                        (skey, json.dumps(cleaned, ensure_ascii=False), ts),
                    )
            conn.commit()
        finally:
            conn.close()

    return {"ok": True, "imported_count": imported_count, "imported_dramas": imported_dramas}
