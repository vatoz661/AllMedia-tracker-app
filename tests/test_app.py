# -*- coding: utf-8 -*-
"""
Medya Günlüğü — Tam Kapsamlı Otomatik Test Paketi (standart unittest, sıfır dış bağımlılık).
Çalıştırmak için: python -m unittest discover -s tests -v
Testler geçici bir klasör kullanır; kullanıcının gerçek data/ veritabanına HİÇ dokunmaz.
"""

from __future__ import annotations

import base64
import gzip
import json
import shutil
import struct
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

from backend import config, db, media_utils
from backend.router import AppHTTPServer, AppHandler


def make_png(w: int, h: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


def make_jpeg(w: int, h: int) -> bytes:
    sof0 = struct.pack(">BHHB", 8, h, w, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    return b"\xff\xd8\xff\xc0" + struct.pack(">H", len(sof0) + 2) + sof0 + b"\xff\xd9"


def make_gif(w: int, h: int) -> bytes:
    return b"GIF89a" + struct.pack("<HH", w, h) + b"\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"


class MedyaGunluguEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig_paths = (
            config.DATA_DIR,
            config.COVERS_DIR,
            config.GIFS_DIR,
            config.PLUGINS_USER_DIR,
            config.LOGS_DIR,
            config.LOG_FILE,
            config.DB_PATH,
        )
        cls._tmp = Path(tempfile.mkdtemp(prefix="medya_test_"))
        config.DATA_DIR = cls._tmp / "data"
        config.COVERS_DIR = config.DATA_DIR / "covers"
        config.GIFS_DIR = config.DATA_DIR / "gifs"
        config.PLUGINS_USER_DIR = config.DATA_DIR / "plugins"
        config.LOGS_DIR = config.DATA_DIR / "logs"
        config.LOG_FILE = config.LOGS_DIR / "app.log"
        config.DB_PATH = config.DATA_DIR / "media_tracker.db"
        db.init_db()
        from backend import logger as app_logger, media_utils
        cls._orig_sys_excepthook = sys.excepthook
        cls._orig_thread_excepthook = getattr(threading, "excepthook", None)
        app_logger.init_logging()
        cls._orig_allow_local_imgs = media_utils.ALLOW_LOCAL_IMAGE_URLS_FOR_TEST
        media_utils.ALLOW_LOCAL_IMAGE_URLS_FOR_TEST = True

        cls.httpd = AppHTTPServer(("127.0.0.1", 0), AppHandler)
        cls.port = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls._srv_thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls._srv_thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        from backend import logger as app_logger, media_utils
        from backend.services import plugins
        media_utils.ALLOW_LOCAL_IMAGE_URLS_FOR_TEST = cls._orig_allow_local_imgs
        plugins.unload_all_plugins()
        app_logger.close_logger()
        sys.excepthook = cls._orig_sys_excepthook
        if cls._orig_thread_excepthook is not None and hasattr(threading, "excepthook"):
            threading.excepthook = cls._orig_thread_excepthook
        cls.httpd.shutdown()
        cls.httpd.server_close()
        (
            config.DATA_DIR,
            config.COVERS_DIR,
            config.GIFS_DIR,
            config.PLUGINS_USER_DIR,
            config.LOGS_DIR,
            config.LOG_FILE,
            config.DB_PATH,
        ) = cls._orig_paths
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def req(self, method: str, path: str, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        r = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        with urllib.request.urlopen(r, timeout=8) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    def test_01_static_modular_assets_serve(self) -> None:
        assets = [
            "/", "/widget", "/widget.css", "/widget.js",
            "/css/base.css", "/css/library.css", "/css/features.css", "/css/archive.css",
            "/js/main.js", "/js/core.js", "/js/dashboard.js", "/js/library.js",
            "/js/episodes.js", "/js/tierlist.js", "/js/awards.js", "/js/calendar.js",
            "/js/youtube.js", "/js/gifs.js", "/js/search_engines.js", "/js/settings.js", "/js/plugins.js",
        ]
        for a in assets:
            st, _, raw = self.req("GET", a)
            self.assertEqual(st, 200, f"Asset failed: {a}")
            self.assertGreater(len(raw), 100, f"Asset empty: {a}")

        # Verify balanced delimiters in every JS module + widget.js to catch stray braces early
        js_targets = list((config.STATIC_DIR / "js").glob("*.js")) + [config.STATIC_DIR / "widget.js"]
        for js_file in js_targets:
            txt = js_file.read_text(encoding="utf-8")
            self.assertEqual(txt.count("{"), txt.count("}"), f"Unbalanced {{}} in {js_file.name}")
            self.assertEqual(txt.count("("), txt.count(")"), f"Unbalanced () in {js_file.name}")
            self.assertEqual(txt.count("["), txt.count("]"), f"Unbalanced [] in {js_file.name}")

    def test_02_image_dimension_and_youtube_id_helpers(self) -> None:
        self.assertEqual(media_utils.get_image_dimensions(make_png(600, 900)), (600, 900))
        self.assertEqual(media_utils.get_image_dimensions(make_jpeg(460, 215)), (460, 215))
        self.assertEqual(media_utils.get_image_dimensions(make_gif(320, 240)), (320, 240))
        self.assertEqual(media_utils.classify_orientation(600, 900), "vertical")
        self.assertEqual(media_utils.classify_orientation(460, 215), "horizontal")
        self.assertEqual(media_utils.extract_youtube_id("https://youtu.be/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(media_utils.extract_youtube_id("https://youtube.com/shorts/abcDEF12345"), "abcDEF12345")

    def test_03_entries_tierlist_awards_and_episodes(self) -> None:
        st, _, raw = self.req("POST", "/api/entries", {
            "title": "Severance", "category": "series", "status": "in_progress", "rating": 9.0,
        })
        self.assertEqual(st, 201)
        eid = json.loads(raw)["entry"]["id"]

        # Episodes bulk + upsert + metadata + mark-up-to
        st, _, raw = self.req("POST", f"/api/entries/{eid}/episodes/bulk", {"season": 1, "count": 9})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["added"], 9)

        st, _, raw = self.req("PUT", f"/api/entries/{eid}/episodes/upsert", {
            "season": 1, "episode_number": 9, "title": "The We We Are",
            "rating": 10, "watched": True, "note": "Final!", "air_date": "2022-04-08",
            "runtime": 40, "is_filler": False, "is_recap": False, "sync_progress": True,
        })
        ep_res = json.loads(raw)
        self.assertEqual(ep_res["stats"]["avg_rating"], 10.0)
        self.assertEqual(ep_res["entry"]["progress_current"], 1)

        # Tier list & Awards
        st, _, _ = self.req("PUT", "/api/tierlist", {
            "list_key": "2026:all:completed", "title": "2026 Tier",
            "tiers": config.DEFAULT_TIERS, "placements": {"S": [eid]},
        })
        self.assertEqual(st, 200)

        st, _, _ = self.req("PUT", "/api/awards", {
            "list_key": "year:2026", "title": "2026 Ödüllerim",
            "awards": [{"id": "a1", "icon": "🏆", "title": "Yılın Dizisi", "winner_id": eid, "nominee_ids": [], "note": "Müthiş"}],
        })
        self.assertEqual(st, 200)
        _, _, raw_aw = self.req("GET", "/api/awards?key=year:2026")
        self.assertEqual(json.loads(raw_aw)["awards"][0]["winner_id"], eid)

    def test_04_search_engines_widget_and_tmdb_redaction(self) -> None:
        _, _, raw = self.req("GET", "/api/settings/search-engines")
        se = json.loads(raw)["search_engines"]
        se["manga"] = [{"name": "MangaDex", "url": "https://mangadex.org/titles?q=%s"}]
        st, _, _ = self.req("PUT", "/api/settings/search-engines", {"search_engines": se})
        self.assertEqual(st, 200)

        # Reject javascript: URL
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            bad = dict(se)
            bad["manga"] = [{"name": "Bad", "url": "javascript:alert(1)"}]
            self.req("PUT", "/api/settings/search-engines", {"search_engines": bad})
        self.assertEqual(ctx.exception.code, 400)

        # Widget config (including Calendar & Releases modes + Sade Mod)
        st, _, raw = self.req("PUT", "/api/settings/widget", {
            "config": {
                "default_tab": "releases",
                "opacity": 0.85,
                "hide_tabs": True,
                "releases_scope": "upcoming",
                "releases_hype_only": True,
            }
        })
        self.assertEqual(st, 200)
        wcfg = json.loads(raw)["config"]
        self.assertEqual(wcfg["default_tab"], "releases")
        self.assertEqual(wcfg["opacity"], 0.85)
        self.assertTrue(wcfg["hide_tabs"])
        self.assertEqual(wcfg["releases_scope"], "upcoming")
        self.assertTrue(wcfg["releases_hype_only"])

        # TMDB key saved locally but redacted on export
        self.req("PUT", "/api/settings/episodes", {"settings": {"tmdb_api_key": "secret_key_xyz", "tmdb_language": "tr-TR"}})
        _, _, exp_raw = self.req("GET", "/api/export")
        exp = json.loads(exp_raw)
        self.assertEqual(exp["settings"]["episode_settings"]["tmdb_api_key"], "")

    def test_05_mal_xml_gzip_smart_sync(self) -> None:
        xml_gz = gzip.compress(b"""<?xml version="1.0" encoding="UTF-8"?>
        <myanimelist><anime>
          <series_animedb_id>52991</series_animedb_id>
          <series_title>Sousou no Frieren</series_title>
          <series_episodes>28</series_episodes>
          <my_watched_episodes>14</my_watched_episodes>
          <my_start_date>2026-01-10</my_start_date>
          <my_finish_date>0000-00-00</my_finish_date>
          <my_score>9</my_score>
          <my_status>Watching</my_status>
          <my_comments>Harika</my_comments>
        </anime></myanimelist>""")
        st, _, raw = self.req("POST", "/api/sync/mal/xml", {
            "content_base64": base64.b64encode(xml_gz).decode("ascii"),
            "mode": "smart",
        })
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["added"], 1)

        # Identical re-sync skips unchanged row (does NOT duplicate or bump updated_at)
        st, _, raw2 = self.req("POST", "/api/sync/mal/xml", {
            "content_base64": base64.b64encode(xml_gz).decode("ascii"),
            "mode": "smart",
        })
        res2 = json.loads(raw2)
        self.assertEqual(res2["added"], 0)
        self.assertEqual(res2["updated"], 0)
        self.assertEqual(res2["skipped"], 1)

        # Changed XML updates cleanly without duplicating
        xml_gz_changed = gzip.compress(b"""<?xml version="1.0" encoding="UTF-8"?>
        <myanimelist><anime>
          <series_animedb_id>52991</series_animedb_id>
          <series_title>Sousou no Frieren</series_title>
          <series_episodes>28</series_episodes>
          <my_watched_episodes>18</my_watched_episodes>
          <my_start_date>2026-01-10</my_start_date>
          <my_finish_date>0000-00-00</my_finish_date>
          <my_score>9</my_score>
          <my_status>Watching</my_status>
          <my_comments>Harika</my_comments>
        </anime></myanimelist>""")
        st, _, raw3 = self.req("POST", "/api/sync/mal/xml", {
            "content_base64": base64.b64encode(xml_gz_changed).decode("ascii"),
            "mode": "smart",
        })
        res3 = json.loads(raw3)
        self.assertEqual(res3["added"], 0)
        self.assertEqual(res3["updated"], 1)

    def test_06_vertical_cover_priority_youtube_and_gifs(self) -> None:
        blank = make_gif(1, 1)
        horiz = make_jpeg(460, 215)
        vert = make_png(600, 900)
        sample_gif = make_gif(320, 240)

        class MockMedia(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                routes = {
                    "/blank.gif": (blank, "image/gif"),
                    "/horiz.jpg": (horiz, "image/jpeg"),
                    "/vert.png": (vert, "image/png"),
                    "/cat.gif": (sample_gif, "image/gif"),
                }
                if self.path in routes:
                    data, ct = routes[self.path]
                    self.send_response(200)
                    self.send_header("Content-Type", ct)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                else:
                    self.send_response(404)
                    self.end_headers()

        msrv = HTTPServer(("127.0.0.1", 0), MockMedia)
        mp = msrv.server_address[1]
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            st, _, raw = self.req("POST", "/api/covers/cache", {
                "url": f"http://127.0.0.1:{mp}/blank.gif",
                "fallback_urls": [f"http://127.0.0.1:{mp}/horiz.jpg", f"http://127.0.0.1:{mp}/vert.png"],
                "prefer_vertical": True,
            })
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)["orientation"], "vertical")

            # GIF cache + CRUD + full export/import round-trip
            st, _, raw = self.req("POST", "/api/gifs/cache", {"url": f"http://127.0.0.1:{mp}/cat.gif"})
            gurl = json.loads(raw)["gif_url"]
            st, _, raw = self.req("POST", "/api/gifs", {"title": "Test GIF", "gif_url": gurl, "tags": "Komik"})
            self.assertEqual(st, 201)

            st, _, exp_raw = self.req("GET", "/api/export")
            exp = json.loads(exp_raw)
            st, _, imp_raw = self.req("POST", "/api/import", {"mode": "replace", "data": exp})
            self.assertEqual(st, 200)
            self.assertGreaterEqual(json.loads(imp_raw)["imported_count"], 2)
        finally:
            msrv.shutdown()
            msrv.server_close()

    def test_07_calendar_heatmap_and_upcoming_releases(self) -> None:
        # Create upcoming custom release with high hype priority & cover_url
        st, _, raw = self.req("POST", "/api/calendar/events", {
            "title": "GTA VI",
            "category": "game",
            "event_date": "2026-12-30",
            "event_type": "release",
            "priority": "high",
            "cover_url": "/api/covers/gta6_test.jpg",
            "notes": "Cikis gunu oynanacak",
        })
        self.assertEqual(st, 201)
        ev_data = json.loads(raw)["event"]
        ev_id = ev_data["id"]
        self.assertEqual(ev_data["priority"], "high")
        self.assertEqual(ev_data["cover_url"], "/api/covers/gta6_test.jpg")

        # Create a planned backlog entry with low priority to verify cross-view priority propagation
        st, _, raw = self.req("POST", "/api/entries", {
            "title": "Hollow Knight Silksong",
            "category": "game",
            "status": "planned",
            "start_date": "2026-12-31",
            "priority": "high",
        })
        self.assertEqual(st, 201)
        self.assertEqual(json.loads(raw)["entry"]["priority"], "high")

        # Overview aggregates activity days, scheduled days, priority, cover_url, and upcoming countdown
        st, _, raw = self.req("GET", "/api/calendar?year=2026")
        self.assertEqual(st, 200)
        ov = json.loads(raw)
        self.assertIn("2026-12-30", ov["scheduled_days"])
        gta_up = next((u for u in ov["upcoming"] if u["title"] == "GTA VI"), None)
        self.assertIsNotNone(gta_up)
        self.assertEqual(gta_up["priority"], "high")
        self.assertEqual(gta_up["cover_url"], "/api/covers/gta6_test.jpg")
        silk_up = next((u for u in ov["upcoming"] if u["title"] == "Hollow Knight Silksong"), None)
        self.assertIsNotNone(silk_up)
        self.assertEqual(silk_up["priority"], "high")
        self.assertGreaterEqual(ov["stats"]["active_days"], 1)

        # Promote upcoming release to library with 1 click -> carries cover_url & priority
        st, _, raw = self.req("POST", f"/api/calendar/events/{ev_id}/promote", {"status": "in_progress"})
        self.assertEqual(st, 200)
        prom = json.loads(raw)
        self.assertEqual(prom["entry"]["title"], "GTA VI")
        self.assertEqual(prom["entry"]["priority"], "high")
        self.assertEqual(prom["entry"]["cover_url"], "/api/covers/gta6_test.jpg")
        self.assertEqual(prom["event"]["linked_entry_id"], prom["entry"]["id"])

        # Export & import preserves calendar_events + priority + cover_url
        _, _, exp_raw = self.req("GET", "/api/export")
        exp = json.loads(exp_raw)
        exported_ev = next((c for c in exp["calendar_events"] if c["title"] == "GTA VI"), None)
        self.assertIsNotNone(exported_ev)
        self.assertEqual(exported_ev["priority"], "high")
        self.assertEqual(exported_ev["cover_url"], "/api/covers/gta6_test.jpg")

        # Delete custom event
        st, _, _ = self.req("DELETE", f"/api/calendar/events/{ev_id}")
        self.assertEqual(st, 200)

    def test_08_release_date_fuzzy_parser_and_wikidata(self) -> None:
        from backend.services import search as search_svc

        # Exact Steam & ISO dates
        r1 = search_svc.parse_release_date_info("19 Nov, 2026", source="Steam")
        self.assertEqual(r1["release_date"], "2026-11-19")
        self.assertTrue(r1["release_date_exact"])

        r2 = search_svc.parse_release_date_info("2027-05-14T00:00:00Z", source="iTunes")
        self.assertEqual(r2["release_date"], "2027-05-14")
        self.assertTrue(r2["release_date_exact"])

        # Approximate month, quarter, season, year-only & TBA
        r3 = search_svc.parse_release_date_info("Nov 2026", source="Steam")
        self.assertEqual(r3["release_date"], "2026-11-01")
        self.assertFalse(r3["release_date_exact"])
        self.assertEqual(r3["release_date_label"], "Kasım 2026")

        r4 = search_svc.parse_release_date_info("Q4 2026", source="Steam")
        self.assertEqual(r4["release_date"], "2026-10-01")
        self.assertFalse(r4["release_date_exact"])
        self.assertIn("Q4", r4["release_date_label"])

        r5 = search_svc.parse_release_date_info(year=2026, season="FALL", source="AniList")
        self.assertEqual(r5["release_date"], "2026-10-01")
        self.assertEqual(r5["release_date_label"], "2026 Sonbahar")

        r6 = search_svc.parse_release_date_info("Coming soon", source="Steam")
        self.assertEqual(r6["release_date"], "")

        # Wikidata P577 precision 10 (month) & 11 (exact day)
        wd_claims = {
            "P577": [
                {
                    "rank": "preferred",
                    "mainsnak": {
                        "datavalue": {"value": {"time": "+2026-11-19T00:00:00Z", "precision": 11}}
                    },
                }
            ]
        }
        r7 = search_svc._parse_wikidata_p577(wd_claims)
        self.assertEqual(r7["release_date"], "2026-11-19")
        self.assertTrue(r7["release_date_exact"])
        self.assertEqual(r7["release_source"], "Wikidata")

    def test_09_synopsis_cleaner_persistence_and_api(self) -> None:
        from backend.services import search as search_svc

        cleaned = search_svc.clean_synopsis_text(
            "<p>A young detective solves <i>cosmic</i> mysteries.<br/>(Source: ANN) [Written by MAL Rewrite]</p>"
        )
        self.assertEqual(cleaned, "A young detective solves cosmic mysteries.")
        self.assertFalse(search_svc.looks_turkish(cleaned))
        self.assertTrue(search_svc.looks_turkish("Genç bir dedektif yıldızların gizemini çözmeye çalışır."))

        # Fast-path Turkish raw synopsis via endpoint (no external network required)
        st, _, raw = self.req("POST", "/api/synopsis/fetch", {
            "category": "anime",
            "title": "Star Detective Precure!",
            "raw_synopsis": "<p>Genç bir dedektif gizemli vakaları çözer.</p>",
        })
        self.assertEqual(st, 200)
        res = json.loads(raw)
        self.assertEqual(res["synopsis"], "Genç bir dedektif gizemli vakaları çözer.")
        self.assertEqual(res["language"], "tr")

        # Persistence + backup round-trip for entry synopsis
        st, _, raw = self.req("POST", "/api/entries", {
            "title": "Star Detective Precure!",
            "category": "anime",
            "status": "in_progress",
            "synopsis": "Genç bir dedektif gizemli vakaları çözer.",
        })
        self.assertEqual(st, 201)
        ent = json.loads(raw)["entry"]
        self.assertEqual(ent["synopsis"], "Genç bir dedektif gizemli vakaları çözer.")

        _, _, exp_raw = self.req("GET", "/api/export")
        exp = json.loads(exp_raw)
        self.assertTrue(any(e.get("synopsis") == "Genç bir dedektif gizemli vakaları çözer." for e in exp["entries"]))

    def test_10_flexible_entry_release_date_and_backup(self) -> None:
        from backend import db as db_mod
        from backend.services import search as search_svc

        # Flexible parser: full ISO, Turkish DD.MM.YYYY, YYYY-MM, year-only YYYY
        self.assertEqual(db_mod.parse_flexible_release_date("2022-02-25", strict=True), "2022-02-25")
        self.assertEqual(db_mod.parse_flexible_release_date("25.02.2022", strict=True), "2022-02-25")
        self.assertEqual(db_mod.parse_flexible_release_date("2026-11", strict=True), "2026-11")
        self.assertEqual(db_mod.parse_flexible_release_date("1965", strict=True), "1965")
        with self.assertRaises(ValueError):
            db_mod.parse_flexible_release_date("gecersiz-tarih", strict=True)

        # format_flexible_from_info avoids fake -01-01 on year-only and month-only dates
        self.assertEqual(
            search_svc.format_flexible_from_info(search_svc.parse_release_date_info("1965")),
            "1965",
        )
        self.assertEqual(
            search_svc.format_flexible_from_info(search_svc.parse_release_date_info("Nov 2026")),
            "2026-11",
        )
        self.assertEqual(
            search_svc.format_flexible_from_info(search_svc.parse_release_date_info("25 Feb, 2022")),
            "2022-02-25",
        )

        # Entry CRUD + backup round-trip for year-only and exact release_date
        st, _, raw = self.req("POST", "/api/entries", {
            "title": "Dune",
            "category": "book",
            "status": "completed",
            "release_date": "1965",
        })
        self.assertEqual(st, 201)
        self.assertEqual(json.loads(raw)["entry"]["release_date"], "1965")

        _, _, exp_raw = self.req("GET", "/api/export")
        exp = json.loads(exp_raw)
        self.assertTrue(any(e.get("title") == "Dune" and e.get("release_date") == "1965" for e in exp["entries"]))

    def test_11_steam_hashed_assets_sgdb_redaction_and_cover_audit(self) -> None:
        from backend.services import search as search_svc

        # Verify Steam hashed library_capsule_2x & library_capsule URL resolution
        urls = search_svc.build_steam_asset_urls(
            2288340,
            {
                "asset_url_format": "steam/apps/2288340/${FILENAME}",
                "library_capsule": "a1fb5685d2c140309d5549af1ddc725a7114d889/library_capsule.jpg",
                "library_capsule_2x": "a1fb5685d2c140309d5549af1ddc725a7114d889/library_capsule_2x.jpg",
                "header": "13dea8084135fd130605b78189c82e39bf944c35/header.jpg",
            },
        )
        self.assertEqual(
            urls["vertical"][0],
            "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/2288340/a1fb5685d2c140309d5549af1ddc725a7114d889/library_capsule_2x.jpg",
        )
        self.assertEqual(
            urls["vertical"][1],
            "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/2288340/a1fb5685d2c140309d5549af1ddc725a7114d889/library_capsule.jpg",
        )
        self.assertIn("header.jpg", urls["horizontal"][0])

        # SteamGridDB key saved locally, redacted on JSON backup export
        st, _, raw = self.req("PUT", "/api/settings/covers", {"settings": {"steamgriddb_api_key": "sgdb_secret_123"}})
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw)["has_steamgriddb_key"])

        _, _, exp_raw = self.req("GET", "/api/export")
        exp = json.loads(exp_raw)
        self.assertEqual(exp["settings"]["cover_settings"]["steamgriddb_api_key"], "")

        # Local cover audit detects vertical, horizontal, and missing covers accurately
        v_path = config.COVERS_DIR / "audit_vert.png"
        h_path = config.COVERS_DIR / "audit_horiz.jpg"
        v_path.write_bytes(make_png(600, 900))
        h_path.write_bytes(make_jpeg(460, 215))

        self.req("POST", "/api/entries", {"title": "Audit Vert", "category": "game", "cover_url": "/api/covers/audit_vert.png"})
        self.req("POST", "/api/entries", {"title": "Audit Horiz", "category": "game", "cover_url": "/api/covers/audit_horiz.jpg"})
        self.req("POST", "/api/entries", {"title": "Audit Missing", "category": "game", "cover_url": ""})

        st, _, aud_raw = self.req("GET", "/api/covers/audit")
        self.assertEqual(st, 200)
        aud = json.loads(aud_raw)
        self.assertGreaterEqual(aud["vertical"], 1)
        self.assertGreaterEqual(aud["horizontal"], 1)
        self.assertGreaterEqual(aud["missing"], 1)
        self.assertTrue(any(u["title"] == "Audit Horiz" and u["reason"] == "horizontal" for u in aud["upgradeable"]))

    def test_12_mal_api_v2_oauth_pkce_push_and_redaction(self) -> None:
        from backend.services import mal_sync

        # Save Client ID & Secret via API
        st, _, raw = self.req("PUT", "/api/settings/mal-api", {
            "settings": {
                "client_id": "my_test_mal_client_id_7890",
                "client_secret": "my_secret_mal_999",
                "auto_sync_on_start": True,
                "include_synopsis": True,
            }
        })
        self.assertEqual(st, 200)
        api_ui = json.loads(raw)["api"]
        self.assertTrue(api_ui["has_client_id"])
        self.assertEqual(api_ui["client_id_preview"], "••••7890")
        self.assertNotIn("my_test_mal_client_id_7890", raw.decode("utf-8"))
        self.assertNotIn("my_secret_mal_999", raw.decode("utf-8"))

        # Export redacts all MAL credentials & tokens
        _, _, exp_raw = self.req("GET", "/api/export")
        exp = json.loads(exp_raw)
        mal_exp = exp["settings"]["mal_api_settings"]
        self.assertEqual(mal_exp["client_id"], "")
        self.assertEqual(mal_exp["client_secret"], "")
        self.assertEqual(mal_exp["access_token"], "")
        self.assertEqual(mal_exp["refresh_token"], "")

        # OAuth2 PKCE start builds valid plain challenge URL
        st, _, raw = self.req("POST", "/api/sync/mal/oauth/start", {"open_browser": False})
        self.assertEqual(st, 200)
        oauth_data = json.loads(raw)
        self.assertIn("https://myanimelist.net/v1/oauth2/authorize?", oauth_data["auth_url"])
        self.assertIn("code_challenge_method=plain", oauth_data["auth_url"])
        self.assertIn("my_test_mal_client_id_7890", oauth_data["auth_url"])

        # Rich MAL API v2 node parser (anime & manga)
        anime_parsed = mal_sync.parse_mal_api_v2_node(
            {
                "node": {
                    "id": 52991,
                    "title": "Sousou no Frieren",
                    "main_picture": {"large": "https://cdn.myanimelist.net/images/anime/1015/138006l.jpg"},
                    "num_episodes": 28,
                    "start_date": "2023-09-29",
                    "studios": [{"name": "Madhouse"}],
                    "synopsis": "After a ten-year quest...",
                },
                "list_status": {
                    "status": "watching",
                    "score": 10,
                    "num_episodes_watched": 20,
                    "start_date": "2026-01-05",
                    "comments": "Masterpiece",
                },
            },
            "anime",
            include_synopsis=True,
        )
        self.assertEqual(anime_parsed["external_id"], "mal:anime:52991")
        self.assertEqual(anime_parsed["release_date"], "2023-09-29")
        self.assertEqual(anime_parsed["platform_meta"], "Madhouse")
        self.assertEqual(anime_parsed["synopsis"], "After a ten-year quest...")
        self.assertEqual(anime_parsed["status"], "in_progress")

        # Reverse 2-way push payload builder
        push_anime = mal_sync.build_mal_push_form(anime_parsed, "anime")
        self.assertEqual(push_anime["status"], "watching")
        self.assertEqual(push_anime["score"], 10)
        self.assertEqual(push_anime["num_watched_episodes"], 20)

        push_manga = mal_sync.build_mal_push_form({"status": "planned", "rating": 8.5, "progress_current": 12}, "manga")
        self.assertEqual(push_manga["status"], "plan_to_read")
        self.assertEqual(push_manga["score"], 8)
        self.assertEqual(push_manga["num_chapters_read"], 12)

    def test_13_launcher_mode_app_routing(self) -> None:
        from unittest.mock import patch
        from backend import browsers, launcher

        cmd = launcher.build_chromium_app_command("msedge.exe", "http://127.0.0.1:47821/")
        self.assertEqual(cmd[0], "msedge.exe")
        self.assertIn("--app=http://127.0.0.1:47821/", cmd)
        # CRITICAL: --new-window MUST NOT be passed alongside --app=, otherwise Edge/Chrome opens a regular tabbed window!
        self.assertNotIn("--new-window", cmd)

        # Opera / Opera GX ignore --app= and open a regular browser tab, so they must NOT be marked supports_app_mode
        for b in browsers.BROWSER_CATALOG:
            if b["id"] in ("opera", "opera_gx"):
                self.assertFalse(b["supports_app_mode"])

        # 1. open_desktop_app_window (mode == "app", engine == "auto") prioritizes native pywebview desktop window FIRST,
        #    even when user's preferred browser is Zen Browser!
        with patch.object(launcher, "launch_pywebview_window", return_value=True) as mock_wv, \
             patch.object(launcher.subprocess, "Popen") as mock_popen, \
             patch.object(launcher.webbrowser, "open") as mock_wb:
            used_kind, proc = launcher.open_desktop_app_window("http://127.0.0.1:47821/", engine="auto", pref_browser="zen")
            self.assertEqual(used_kind, "webview")
            self.assertIsNone(proc)
            mock_wv.assert_called_once_with("http://127.0.0.1:47821/")
            mock_popen.assert_not_called()
            mock_wb.assert_not_called()

        # 2. If pywebview is unavailable, open_desktop_app_window falls back to frameless Chromium --app= (NOT Zen browser tab!)
        with patch.object(launcher, "launch_pywebview_window", return_value=False), \
             patch.object(launcher, "find_chromium_app_browser", return_value="msedge.exe"), \
             patch.object(launcher.subprocess, "Popen", return_value="FAKE_APP_PROC") as mock_popen, \
             patch.object(launcher.webbrowser, "open") as mock_wb:
            used_kind, proc = launcher.open_desktop_app_window("http://127.0.0.1:47821/", engine="auto", pref_browser="zen")
            self.assertEqual(used_kind, "chromium")
            self.assertEqual(proc, "FAKE_APP_PROC")
            called_args = mock_popen.call_args[0][0]
            self.assertIn("--app=http://127.0.0.1:47821/", called_args)
            self.assertNotIn("--new-window", called_args)
            mock_wb.assert_not_called()

        # 3. Direct launch_window(mode="app") launches Chromium --app subprocess without opening regular browser
        with patch.object(launcher, "find_chromium_app_browser", return_value="msedge.exe"), \
             patch.object(launcher.subprocess, "Popen", return_value="FAKE_PROC") as mock_popen, \
             patch.object(launcher.webbrowser, "open") as mock_wb:
            proc = launcher.launch_window("http://127.0.0.1:47821/", mode="app")
            self.assertEqual(proc, "FAKE_PROC")
            mock_popen.assert_called_once()
            mock_wb.assert_not_called()

        # 4. mode == "browser" opens regular browser and must NOT spawn Chromium --app
        with patch.object(launcher.subprocess, "Popen") as mock_popen, \
             patch.object(launcher.webbrowser, "open") as mock_wb:
            proc = launcher.launch_window("http://127.0.0.1:47821/", mode="browser")
            self.assertIsNone(proc)
            mock_wb.assert_called_once_with("http://127.0.0.1:47821/")
            mock_popen.assert_not_called()

    def test_14_mal_api_v2_strict_end_to_end_oauth_pull_and_patch_push(self) -> None:
        from unittest.mock import patch
        from backend.services import mal_sync

        pushed_calls: list[dict] = []
        valid_cid = "STRICT_MAL_CID_123456"
        valid_token = "ACCESS_TOK_XYZ_999"

        class StrictMockMalHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send_json(self, code: int, obj: dict):
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                cid = self.headers.get("X-MAL-CLIENT-ID", "")
                auth = self.headers.get("Authorization", "")
                fields = (qs.get("fields", [""])[0] or "")

                # Enforce real MAL API v2 rule: brace syntax on list_status{...} is INVALID (HTTP 400)!
                if "list_status{" in fields:
                    return self._send_json(400, {"error": "bad_request", "message": "invalid field: list_status{...}"})

                if parsed.path == "/v2/anime/1":
                    if cid != valid_cid:
                        return self._send_json(401, {"error": "invalid_client"})
                    return self._send_json(200, {"id": 1, "title": "Cowboy Bebop"})

                if parsed.path == "/v2/users/@me":
                    if auth != f"Bearer {valid_token}":
                        return self._send_json(401, {"error": "invalid_token"})
                    return self._send_json(200, {"id": 77, "name": "Tarik366"})

                if parsed.path in ("/v2/users/Tarik366/animelist", "/v2/users/@me/animelist"):
                    if parsed.path.startswith("/v2/users/@me") and auth != f"Bearer {valid_token}":
                        return self._send_json(401, {"error": "invalid_token"})
                    if parsed.path.startswith("/v2/users/Tarik366") and cid != valid_cid:
                        return self._send_json(401, {"error": "invalid_client"})
                    return self._send_json(200, {
                        "data": [{
                            "node": {
                                "id": 52991,
                                "title": "Sousou no Frieren",
                                "main_picture": {"large": "https://cdn.myanimelist.net/images/anime/1015/138006l.jpg"},
                                "num_episodes": 28,
                                "start_date": "2023-09-29",
                                "studios": [{"name": "Madhouse"}],
                                "synopsis": "An elf mage journeys after the hero's quest.",
                            },
                            "list_status": {
                                "status": "watching",
                                "score": 9,
                                "num_episodes_watched": 18,
                                "start_date": "2026-01-10",
                                "comments": "Great anime",
                            },
                        }],
                        "paging": {},
                    })

                if parsed.path in ("/v2/users/Tarik366/mangalist", "/v2/users/@me/mangalist"):
                    if parsed.path.startswith("/v2/users/@me") and auth != f"Bearer {valid_token}":
                        return self._send_json(401, {"error": "invalid_token"})
                    if parsed.path.startswith("/v2/users/Tarik366") and cid != valid_cid:
                        return self._send_json(401, {"error": "invalid_client"})
                    return self._send_json(200, {
                        "data": [{
                            "node": {
                                "id": 2,
                                "title": "Berserk",
                                "main_picture": {"large": "https://cdn.myanimelist.net/images/manga/1/157897l.jpg"},
                                "num_chapters": 376,
                                "start_date": "1989-08-25",
                                "authors": [{"node": {"first_name": "Kentaro", "last_name": "Miura"}}],
                            },
                            "list_status": {
                                "status": "reading",
                                "score": 10,
                                "num_chapters_read": 210,
                            },
                        }],
                        "paging": {},
                    })
                return self._send_json(404, {"error": "not_found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
                if self.path == "/v1/oauth2/token":
                    if body.get("client_id", [""])[0] != valid_cid or not body.get("code_verifier", [""])[0]:
                        return self._send_json(400, {"error": "invalid_request"})
                    return self._send_json(200, {
                        "token_type": "Bearer",
                        "expires_in": 3600,
                        "access_token": valid_token,
                        "refresh_token": "REF_TOK_123",
                    })
                return self._send_json(404, {"error": "not_found"})

            def do_PATCH(self):
                auth = self.headers.get("Authorization", "")
                if auth != f"Bearer {valid_token}":
                    return self._send_json(401, {"error": "invalid_token"})
                length = int(self.headers.get("Content-Length", "0"))
                body = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
                pushed_calls.append({"path": self.path, "body": {k: v[0] for k, v in body.items()}})
                return self._send_json(200, {"status": body.get("status", [""])[0], "score": int(body.get("score", ["0"])[0])})

        msrv = ThreadingHTTPServer(("127.0.0.1", 0), StrictMockMalHandler)
        mp = msrv.server_address[1]
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            with patch.object(mal_sync, "MAL_API_BASE", f"http://127.0.0.1:{mp}/v2"), \
                 patch.object(mal_sync, "MAL_TOKEN_URL", f"http://127.0.0.1:{mp}/v1/oauth2/token"):
                # 1. Save Client ID & test connection
                st, _, _ = self.req("PUT", "/api/settings/mal-api", {"settings": {"client_id": valid_cid}})
                self.assertEqual(st, 200)
                st, _, raw = self.req("POST", "/api/sync/mal/test", {})
                self.assertEqual(st, 200)
                self.assertTrue(json.loads(raw)["client_id_ok"])

                # 2. Client ID pull (Anime + Manga) -> verifies strict fields=list_status works!
                st, _, raw = self.req("POST", "/api/sync/mal/username", {
                    "username": "Tarik366",
                    "include_anime": True,
                    "include_manga": True,
                    "mode": "smart",
                })
                self.assertEqual(st, 200)
                pull_res = json.loads(raw)
                self.assertEqual(pull_res["method"], "api_v2_client_id")
                self.assertEqual(pull_res["total"], 2)

                # 3. Full OAuth2 PKCE start -> callback -> token exchange -> @me connected!
                st, _, raw = self.req("POST", "/api/sync/mal/oauth/start", {"open_browser": False})
                self.assertEqual(st, 200)
                state_tok = json.loads(raw)["state"]

                st, _, cb_html = self.req("GET", f"/api/sync/mal/oauth/callback?code=AUTH_CODE_OK&state={state_tok}")
                self.assertEqual(st, 200)
                self.assertIn("Tarik366", cb_html.decode("utf-8"))

                # 4. OAuth2 @me pull + 2-way PATCH push back to MAL
                st, _, raw = self.req("POST", "/api/sync/mal/username", {"username": "", "include_anime": True, "include_manga": False})
                self.assertEqual(st, 200)
                self.assertEqual(json.loads(raw)["method"], "api_v2_oauth")

                st, _, raw = self.req("POST", "/api/sync/mal/push", {"limit": 10})
                self.assertEqual(st, 200)
                self.assertGreaterEqual(json.loads(raw)["pushed"], 2)
                self.assertTrue(any(c["path"] == "/v2/anime/52991/my_list_status" and c["body"]["status"] == "watching" for c in pushed_calls))
                self.assertTrue(any(c["path"] == "/v2/manga/2/my_list_status" and c["body"]["status"] == "reading" for c in pushed_calls))

                # 5. Clear credentials resets cleanly
                st, _, raw = self.req("PUT", "/api/settings/mal-api", {"settings": {"clear_credentials": True}})
                self.assertEqual(st, 200)
                self.assertFalse(json.loads(raw)["api"]["has_client_id"])
                self.assertFalse(json.loads(raw)["api"]["oauth_connected"])
        finally:
            msrv.shutdown()
            msrv.server_close()

    def test_15_vertical_cover_upgrade_and_mal_fill_covers_end_to_end(self) -> None:
        from unittest.mock import patch
        from backend.services import mal_sync, search as search_svc

        vert_png = make_png(600, 900)
        horiz_jpg = make_jpeg(460, 215)

        class MockImgHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/vert.png":
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(vert_png)))
                    self.end_headers()
                    self.wfile.write(vert_png)
                elif self.path == "/horiz.jpg":
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(horiz_jpg)))
                    self.end_headers()
                    self.wfile.write(horiz_jpg)
                elif self.path == "/jikan/anime/999":
                    body = json.dumps({
                        "data": {"images": {"jpg": {"large_image_url": f"http://127.0.0.1:{self.server.server_address[1]}/vert.png"}}}
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

        msrv = ThreadingHTTPServer(("127.0.0.1", 0), MockImgHandler)
        mp = msrv.server_address[1]
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            # Create an entry with a horizontal local cover
            h_file = config.COVERS_DIR / "upg_horiz_test.jpg"
            h_file.write_bytes(horiz_jpg)
            st, _, raw = self.req("POST", "/api/entries", {
                "title": "Upgrade Target Game",
                "category": "game",
                "cover_url": "/api/covers/upg_horiz_test.jpg",
            })
            self.assertEqual(st, 201)
            upg_id = json.loads(raw)["entry"]["id"]

            # Mock alternative covers returning vertical PNG -> verify real upgrade succeeds!
            fake_alts = [{"url": f"http://127.0.0.1:{mp}/vert.png", "source": "Steam 2x", "orientation": "vertical", "label": "Steam"}]
            with patch.object(search_svc, "fetch_alternative_covers", return_value=fake_alts):
                st, _, raw = self.req("POST", "/api/covers/upgrade-vertical", {"limit": 10})
                self.assertEqual(st, 200)
                res = json.loads(raw)
                self.assertGreaterEqual(res["upgraded"], 1)
                self.assertTrue(any(it["id"] == upg_id and it["height"] == 900 for it in res["items"]))

            # Verify upgraded entry now has a local vertical cover
            st, _, raw = self.req("GET", f"/api/entries/{upg_id}")
            self.assertEqual(st, 200)
            new_cover = json.loads(raw)["entry"]["cover_url"]
            self.assertTrue(new_cover.startswith("/api/covers/"))
            self.assertNotEqual(new_cover, "/api/covers/upg_horiz_test.jpg")

            # Test fill_mal_covers caches vertically via cache_remote_cover_detailed
            st, _, raw = self.req("POST", "/api/entries", {
                "title": "MAL Missing Cover Test",
                "category": "anime",
                "cover_url": "",
                "external_id": "mal:anime:999",
            })
            self.assertEqual(st, 201)
            mal_eid = json.loads(raw)["entry"]["id"]

            real_fetch = media_utils.fetch_url_bytes
            def _redirect_jikan(url: str, timeout: float = 8.0):
                if "api.jikan.moe/v4/anime/999" in url:
                    return real_fetch(f"http://127.0.0.1:{mp}/jikan/anime/999", timeout=timeout)
                return real_fetch(url, timeout=timeout)

            with patch.object(media_utils, "fetch_url_bytes", side_effect=_redirect_jikan):
                st, _, raw = self.req("POST", "/api/sync/mal/fill-covers", {"limit": 5})
                self.assertEqual(st, 200)
                self.assertGreaterEqual(json.loads(raw)["filled"], 1)

            st, _, raw = self.req("GET", f"/api/entries/{mal_eid}")
            self.assertTrue(json.loads(raw)["entry"]["cover_url"].startswith("/api/covers/"))
        finally:
            msrv.shutdown()
            msrv.server_close()

    def test_16_legacy_v1_database_migration_and_backup_key_preservation(self) -> None:
        import sqlite3

        # 1. Build a minimal v1 database missing all newer columns and verify safe migration
        leg_dir = Path(tempfile.mkdtemp(prefix="medya_legacy_"))
        leg_db = leg_dir / "legacy.db"
        conn = sqlite3.connect(str(leg_db))
        conn.executescript("""
            CREATE TABLE entries (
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
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO entries (title, category, status, rating, created_at, updated_at)
            VALUES ('Legacy Elden Ring', 'game', 'completed', 9.5, '2025-01-01 00:00:00', '2025-01-01 00:00:00');
            CREATE TABLE episodes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_id INTEGER NOT NULL,
                season INTEGER NOT NULL DEFAULT 1,
                episode_number INTEGER NOT NULL,
                title TEXT DEFAULT '',
                rating REAL DEFAULT 0,
                watched INTEGER DEFAULT 0,
                note TEXT DEFAULT '',
                updated_at TEXT NOT NULL
            );
            CREATE TABLE calendar_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'game',
                event_date TEXT NOT NULL,
                event_type TEXT NOT NULL DEFAULT 'release',
                notes TEXT DEFAULT '',
                linked_entry_id INTEGER DEFAULT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
        """)
        conn.commit()
        conn.close()

        saved_db_path = config.DB_PATH
        try:
            config.DB_PATH = leg_db
            db.init_db()
            c2 = db.get_db()
            try:
                cols_e = {r[1] for r in c2.execute("PRAGMA table_info(entries)").fetchall()}
                for col in ("external_id", "source_url", "tags", "priority", "synopsis", "release_date"):
                    self.assertIn(col, cols_e, f"Migration missing entries.{col}")
                cols_cal = {r[1] for r in c2.execute("PRAGMA table_info(calendar_events)").fetchall()}
                for col in ("priority", "cover_url"):
                    self.assertIn(col, cols_cal, f"Migration missing calendar_events.{col}")
                cols_ep = {r[1] for r in c2.execute("PRAGMA table_info(episodes)").fetchall()}
                for col in ("air_date", "runtime", "is_filler", "is_recap"):
                    self.assertIn(col, cols_ep, f"Migration missing episodes.{col}")
                # Legacy user row preserved intact!
                row = c2.execute("SELECT * FROM entries WHERE title = 'Legacy Elden Ring'").fetchone()
                self.assertIsNotNone(row)
                self.assertEqual(db.row_to_dict(row)["priority"], "medium")
            finally:
                c2.close()
        finally:
            config.DB_PATH = saved_db_path
            shutil.rmtree(leg_dir, ignore_errors=True)

        # 2. Exporting (redacts keys) and re-importing (merge) must NOT wipe locally saved TMDB/SteamGridDB keys!
        self.req("PUT", "/api/settings/episodes", {"settings": {"tmdb_api_key": "keep_my_tmdb", "tmdb_language": "tr-TR"}})
        self.req("PUT", "/api/settings/covers", {"settings": {"steamgriddb_api_key": "keep_my_sgdb"}})
        _, _, exp_raw = self.req("GET", "/api/export")
        exp = json.loads(exp_raw)
        self.assertEqual(exp["settings"]["episode_settings"]["tmdb_api_key"], "")
        self.assertEqual(exp["settings"]["cover_settings"]["steamgriddb_api_key"], "")

        st, _, _ = self.req("POST", "/api/import", {"mode": "merge", "data": exp})
        self.assertEqual(st, 200)
        _, _, ep_raw = self.req("GET", "/api/settings/episodes")
        _, _, cv_raw = self.req("GET", "/api/settings/covers")
        self.assertEqual(json.loads(ep_raw)["settings"]["tmdb_api_key"], "keep_my_tmdb")
        self.assertEqual(json.loads(cv_raw)["settings"]["steamgriddb_api_key"], "keep_my_sgdb")

    def test_17_html_js_dom_contract_es_imports_and_bat_crlf(self) -> None:
        import re
        from backend import template_engine

        # 1. Verify every #id queried in static/js/*.js exists in rendered index.html (or is dynamically generated)
        index_html = template_engine.render_page("index.html")
        index_ids = set(re.findall(r'\bid="([^"]+)"', index_html))
        js_files = sorted((config.STATIC_DIR / "js").glob("*.js"))
        dyn_ids: set[str] = set()
        for jf in js_files:
            dyn_ids.update(re.findall(r'\bid="([^"${}]+)"', jf.read_text(encoding="utf-8")))
        for jf in js_files:
            txt = jf.read_text(encoding="utf-8")
            for m in re.finditer(r'\$\$\(\s*["\']#([A-Za-z0-9_-]+)|\$\(\s*["\']#([A-Za-z0-9_-]+)', txt):
                ident = m.group(1) or m.group(2)
                self.assertTrue(ident in index_ids or ident in dyn_ids, f"{jf.name} references missing DOM id #{ident}")

        # 2. Verify widget.html vs widget.js DOM IDs
        widget_html = (config.STATIC_DIR / "widget.html").read_text(encoding="utf-8")
        widget_ids = set(re.findall(r'\bid="([^"]+)"', widget_html))
        w_txt = (config.STATIC_DIR / "widget.js").read_text(encoding="utf-8")
        w_dyn = set(re.findall(r'\bid="([^"${}]+)"', w_txt))
        for m in re.finditer(r'\$\$\(\s*["\']#([A-Za-z0-9_-]+)|\$\(\s*["\']#([A-Za-z0-9_-]+)', w_txt):
            ident = m.group(1) or m.group(2)
            self.assertTrue(ident in widget_ids or ident in w_dyn, f"widget.js references missing DOM id #{ident}")

        # 3. Verify all ES module imports match actual exports
        exports_map: dict[str, set[str]] = {}
        for jf in js_files:
            txt = jf.read_text(encoding="utf-8")
            exps = set(re.findall(r'export\s+(?:async\s+)?(?:function|const|let|var|class)\s+([A-Za-z0-9_$]+)', txt))
            for m in re.finditer(r'export\s*\{([^}]+)\}', txt, flags=re.S):
                for tok in m.group(1).split(","):
                    tok = tok.strip()
                    if tok:
                        exps.add(tok.split(" as ")[-1].strip())
            exports_map[jf.name] = exps
        for jf in js_files:
            txt = jf.read_text(encoding="utf-8")
            for m in re.finditer(r'import\s*\{([^}]+)\}\s*from\s*["\']\./([^"\']+)["\']', txt, flags=re.S):
                target = m.group(2)
                for tok in m.group(1).split(","):
                    tok = tok.strip()
                    if tok:
                        sym = tok.split(" as ")[0].strip()
                        self.assertIn(sym, exports_map.get(target, set()), f"{jf.name} imports missing '{sym}' from {target}")

        # 4. Verify all Windows .bat launchers use proper CRLF line endings
        for bat in config.BASE_DIR.glob("*.bat"):
            raw = bat.read_bytes()
            self.assertIn(b"\r\n", raw, f"{bat.name} must use Windows CRLF line endings")

    def test_18_universal_browser_support_and_manual_oauth(self) -> None:
        from unittest.mock import MagicMock, patch
        from backend import browsers, launcher
        from backend.services import mal_sync

        # 1. Verify full browser catalog covers Zen + Gecko + Chromium families
        cat_ids = {b["id"] for b in browsers.BROWSER_CATALOG}
        for required_id in ("zen", "firefox", "librewolf", "floorp", "waterfox", "edge", "chrome", "brave", "vivaldi", "opera", "opera_gx", "arc", "chromium"):
            self.assertIn(required_id, cat_ids, f"Missing browser in catalog: {required_id}")

        # 2. Command builders for Zen/Firefox (Gecko) and clean isolated Chromium OAuth
        zen_cmd = browsers.build_gecko_window_command(r"C:\Fake\Zen Browser\zen.exe", "http://127.0.0.1:47821/")
        self.assertEqual(zen_cmd, [r"C:\Fake\Zen Browser\zen.exe", "--new-window", "http://127.0.0.1:47821/"])
        zen_priv = browsers.build_gecko_window_command(r"C:\Fake\Zen Browser\zen.exe", "https://myanimelist.net/v1/oauth2/authorize", private=True)
        self.assertEqual(zen_priv[1], "--private-window")

        clean_cmd = browsers.build_clean_oauth_chromium_command(r"C:\Fake\msedge.exe", "https://myanimelist.net/v1/oauth2/authorize")
        self.assertTrue(any(arg.startswith("--app=https://myanimelist.net") for arg in clean_cmd))
        self.assertTrue(any("oauth_profile" in arg for arg in clean_cmd))

        # 3. Simulated Zen Browser detection via StartMenuInternet + launching in app/oauth/external modes
        fake_zen_dir = Path(tempfile.mkdtemp(prefix="medya_zen_"))
        fake_zen_exe = fake_zen_dir / "zen.exe"
        fake_zen_exe.write_bytes(b"MZ")
        try:
            with patch.object(browsers, "_query_windows_startmenu_browsers", return_value=[("Zen Browser", str(fake_zen_exe))]):
                detected = browsers.detect_installed_browsers()
                zen_entry = next((b for b in detected if b["id"] == "zen"), None)
                self.assertIsNotNone(zen_entry)
                self.assertEqual(zen_entry["family"], "gecko")
                self.assertFalse(zen_entry["supports_app_mode"])

                # Launching Zen in app mode uses --new-window (not --app=)
                fake_proc = MagicMock()
                with patch.object(launcher.subprocess, "Popen", return_value=fake_proc) as popen_mock:
                    proc = launcher.launch_window("http://127.0.0.1:47821/", mode="app", engine="auto", browser_id="zen")
                    self.assertIs(proc, fake_proc)
                    called_cmd = popen_mock.call_args[0][0]
                    self.assertEqual(called_cmd[0], str(fake_zen_exe))
                    self.assertEqual(called_cmd[1], "--new-window")

                # Opening OAuth in Zen uses --private-window for clean cookies; normal external link uses direct URL
                with patch.object(browsers.subprocess, "Popen", return_value=fake_proc) as b_popen:
                    info_oauth = browsers.open_url_in_browser("https://myanimelist.net/v1/oauth2/authorize", browser_id="zen", oauth_clean=True)
                    self.assertTrue(info_oauth["opened"])
                    self.assertEqual(info_oauth["used"], "zen")
                    self.assertEqual(b_popen.call_args[0][0][1], "--private-window")

                    info_ext = browsers.open_url_in_browser("https://anilist.co/", browser_id="zen", oauth_clean=False)
                    self.assertTrue(info_ext["opened"])
                    self.assertEqual(b_popen.call_args[0][0], [str(fake_zen_exe), "https://anilist.co/"])
        finally:
            shutil.rmtree(fake_zen_dir, ignore_errors=True)

        # 4. REST API GET/PUT /api/settings/browsers + backup round-trip + /api/open-external honors setting
        st, _, raw = self.req("GET", "/api/settings/browsers")
        self.assertEqual(st, 200)
        bdata = json.loads(raw)
        self.assertIn("installed_browsers", bdata)
        self.assertIn("has_pywebview", bdata)
        self.assertEqual(bdata["settings"]["app_window_engine"], "auto")

        st, _, raw = self.req("PUT", "/api/settings/browsers", {
            "settings": {
                "app_window_engine": "webview",
                "app_browser": "zen",
                "external_browser": "zen",
                "oauth_browser": "chromium_clean",
            }
        })
        self.assertEqual(st, 200)
        saved = json.loads(raw)["settings"]
        self.assertEqual(saved["app_window_engine"], "webview")
        self.assertEqual(saved["external_browser"], "zen")
        self.assertEqual(saved["oauth_browser"], "chromium_clean")

        with patch.object(browsers, "open_url_in_browser", return_value={"opened": True, "used": "zen", "label": "Zen Browser"}) as ext_mock:
            st, _, raw = self.req("POST", "/api/open-external", {"url": "https://myanimelist.net/"})
            self.assertEqual(st, 200)
            ext_mock.assert_called_once_with("https://myanimelist.net/", browser_id="zen", oauth_clean=False)
            self.assertEqual(json.loads(raw)["opened_with"]["used"], "zen")

        # Export & import preserves browser_settings
        _, _, exp_raw = self.req("GET", "/api/export")
        exp = json.loads(exp_raw)
        self.assertEqual(exp["settings"]["browser_settings"]["app_window_engine"], "webview")
        self.req("PUT", "/api/settings/browsers", {"settings": {"app_window_engine": "auto", "external_browser": "system"}})
        st, _, _ = self.req("POST", "/api/import", {"mode": "merge", "data": exp})
        self.assertEqual(st, 200)
        _, _, b_after = self.req("GET", "/api/settings/browsers")
        self.assertEqual(json.loads(b_after)["settings"]["app_window_engine"], "webview")

        # 5. Manual OAuth2 completion via both full callback URL and bare code
        class MiniMalHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/v2/users/@me":
                    body = json.dumps({"id": 7, "name": "ZenUser366"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                body = json.dumps({
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "access_token": "ZEN_ACCESS_TOK",
                    "refresh_token": "ZEN_REF_TOK",
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        msrv = ThreadingHTTPServer(("127.0.0.1", 0), MiniMalHandler)
        mp = msrv.server_address[1]
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            with patch.object(mal_sync, "MAL_API_BASE", f"http://127.0.0.1:{mp}/v2"), \
                 patch.object(mal_sync, "MAL_TOKEN_URL", f"http://127.0.0.1:{mp}/v1/oauth2/token"):
                self.req("PUT", "/api/settings/mal-api", {"settings": {"client_id": "zen_cid_999"}})

                # 5a. Full pasted callback URL
                st, _, raw = self.req("POST", "/api/sync/mal/oauth/start", {"open_browser": False})
                self.assertEqual(st, 200)
                s1 = json.loads(raw)["state"]
                st, _, raw = self.req("POST", "/api/sync/mal/oauth/complete-manual", {
                    "callback_url": f"http://127.0.0.1:47821/api/sync/mal/oauth/callback?code=MANUAL_CODE_URL_123456&state={s1}"
                })
                self.assertEqual(st, 200)
                self.assertEqual(json.loads(raw)["username"], "ZenUser366")

                # 5b. Bare code pasted without state (auto-pairs with latest pending OAuth session!)
                st, _, raw = self.req("POST", "/api/sync/mal/oauth/start", {"open_browser": False})
                self.assertEqual(st, 200)
                st, _, raw = self.req("POST", "/api/sync/mal/oauth/complete-manual", {
                    "callback_url": "BARE_MANUAL_CODE_9876543210"
                })
                self.assertEqual(st, 200)
                self.assertEqual(json.loads(raw)["username"], "ZenUser366")

                self.req("PUT", "/api/settings/mal-api", {"settings": {"clear_credentials": True}})
        finally:
            mal_sync.stop_ephemeral_oauth_listener()
            msrv.shutdown()
            msrv.server_close()

    def test_19_mal_oauth_phase1_phase2_normal_browser_and_diagnostics(self) -> None:
        from unittest.mock import patch
        from backend import browsers
        from backend.services import mal_sync

        # 1. Default OAuth browser is "system" (normal persistent profile), and legacy "auto" migrates to "system"
        self.assertEqual(config.DEFAULT_BROWSER_SETTINGS["oauth_browser"], "system")
        st, _, raw = self.req("PUT", "/api/settings/browsers", {"settings": {"oauth_browser": "auto"}})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["settings"]["oauth_browser"], "system")

        # 2. Step 1 (open-login) ALWAYS opens normal persistent profile (oauth_clean=False) even if isolated mode was picked
        self.req("PUT", "/api/settings/browsers", {"settings": {"oauth_browser": "chromium_clean"}})
        with patch.object(browsers, "open_url_in_browser", return_value={"opened": True, "used": "system", "label": "Sistem Varsayılan Tarayıcısı"}) as m_open:
            st, _, raw = self.req("POST", "/api/sync/mal/oauth/open-login", {})
            self.assertEqual(st, 200)
            m_open.assert_called_once_with(mal_sync.MAL_LOGIN_URL, browser_id="system", oauth_clean=False)

        # Reset oauth_browser to normal "zen" and verify Step 2 (oauth/start) uses oauth_clean=False by default!
        self.req("PUT", "/api/settings/browsers", {"settings": {"oauth_browser": "zen"}})
        self.req("PUT", "/api/settings/mal-api", {"settings": {"client_id": "diag_cid_777"}})
        with patch.object(browsers, "open_url_in_browser", return_value={"opened": True, "used": "zen", "label": "Zen Browser"}) as m_open2:
            st, _, raw = self.req("POST", "/api/sync/mal/oauth/start", {"open_browser": True})
            self.assertEqual(st, 200)
            res_start = json.loads(raw)
            self.assertEqual(m_open2.call_args[1]["browser_id"], "zen")
            self.assertFalse(m_open2.call_args[1]["oauth_clean"])
            self.assertEqual(res_start["diagnostics"]["stage"], "waiting_for_callback")
            self.assertFalse(res_start["diagnostics"]["callback_received"])
            self.assertFalse(res_start["diagnostics"]["isolated_mode"])
            self.assertIn("reCAPTCHA", res_start["diagnostics"]["diagnosis_tr"])

        # 3. Port mismatch detection + MAL callback error + token exchange failure + success diagnostics
        st, _, raw = self.req("POST", "/api/sync/mal/oauth/start", {
            "open_browser": False,
            "redirect_uri": "http://127.0.0.1:59999/api/sync/mal/oauth/callback",
        })
        self.assertEqual(st, 200)
        bad_port_res = json.loads(raw)
        self.assertTrue(bad_port_res["diagnostics"]["port_mismatch"])
        self.assertIn("PORT UYUŞMAZLIĞI", bad_port_res["diagnostics"]["diagnosis_tr"])

        # 3a. MAL returns ?error=invalid_request on callback
        def req_allow_err(method: str, path: str, body=None):
            try:
                return self.req(method, path, body)
            except urllib.error.HTTPError as exc:
                return exc.code, exc.headers.get("Content-Type", ""), exc.read()

        st_err = bad_port_res["state"]
        st, _, err_html = req_allow_err("GET", f"/api/sync/mal/oauth/callback?error=invalid_request&error_description=redirect_uri+mismatch&state={st_err}")
        self.assertEqual(st, 400)
        self.assertIn("App Redirect URL", err_html.decode("utf-8"))
        _, _, d_raw = self.req("GET", "/api/sync/mal/oauth/diagnostics")
        latest = json.loads(d_raw)["latest_attempt"]
        self.assertEqual(latest["stage"], "mal_returned_error")
        self.assertTrue(latest["callback_received"])
        self.assertIn("App Redirect URL", latest["diagnosis_tr"])

        # 3b. Mock server for token exchange failure (401 invalid_client) + preflight probes
        sim_state = {"token_fail": True, "cf_block": False}

        class DiagMockHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path.startswith("/recaptcha/api.js"):
                    body = b"/* google recaptcha v3 */ window.__recaptcha_api = 'https://www.gstatic.com/recaptcha/';"
                    self.send_response(200)
                    self.send_header("Content-Type", "application/javascript")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/generate_204":
                    self.send_response(204)
                    self.end_headers()
                elif self.path == "/login.php":
                    if sim_state["cf_block"]:
                        body = b"<html><title>Just a moment...</title><div id='challenge-platform'></div></html>"
                    else:
                        body = b"<html><form name='loginForm'><input name='user_name'><input type='password' name='password'></form></html>"
                    self.send_response(200)
                    self.send_header("Set-Cookie", "MALSESSIONID=abc123; Path=/; Secure")
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path.startswith("/v2/anime/1"):
                    body = json.dumps({"id": 1, "title": "Cowboy Bebop"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/v2/users/@me":
                    body = json.dumps({"id": 42, "name": "DiagMaster"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                if sim_state["token_fail"]:
                    body = json.dumps({"error": "invalid_client", "message": "Client authentication failed"}).encode("utf-8")
                    self.send_response(401)
                else:
                    body = json.dumps({"access_token": "DIAG_TOK", "refresh_token": "DIAG_REF", "expires_in": 3600}).encode("utf-8")
                    self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        msrv = ThreadingHTTPServer(("127.0.0.1", 0), DiagMockHandler)
        mp = msrv.server_address[1]
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            with patch.object(mal_sync, "MAL_API_BASE", f"http://127.0.0.1:{mp}/v2"), \
                 patch.object(mal_sync, "MAL_TOKEN_URL", f"http://127.0.0.1:{mp}/v1/oauth2/token"), \
                 patch.object(mal_sync, "MAL_LOGIN_URL", f"http://127.0.0.1:{mp}/login.php"), \
                 patch.object(mal_sync, "RECAPTCHA_API_JS_URL", f"http://127.0.0.1:{mp}/recaptcha/api.js"), \
                 patch.object(mal_sync, "GSTATIC_PROBE_URL", f"http://127.0.0.1:{mp}/generate_204"):

                # Token exchange 401 -> records token_exchange_failed & mentions Client Secret / App Type 'web'
                _, _, s_raw = self.req("POST", "/api/sync/mal/oauth/start", {"open_browser": False})
                s_tok_fail = json.loads(s_raw)["state"]
                st, _, _ = req_allow_err("GET", f"/api/sync/mal/oauth/callback?code=CODE_FAIL&state={s_tok_fail}")
                self.assertEqual(st, 400)
                _, _, d_raw = self.req("GET", "/api/sync/mal/oauth/diagnostics")
                latest = json.loads(d_raw)["latest_attempt"]
                self.assertEqual(latest["stage"], "token_exchange_failed")
                self.assertEqual(latest["http_status"], 401)
                self.assertIn("Client Secret", latest["diagnosis_tr"])

                # Preflight diagnostics — all green when endpoints are healthy
                correct_cb = f"http://127.0.0.1:{self.port}/api/sync/mal/oauth/callback"
                st, _, p_raw = self.req("POST", "/api/sync/mal/oauth/diagnose", {"redirect_uri": correct_cb})
                self.assertEqual(st, 200)
                p_res = json.loads(p_raw)
                self.assertFalse(p_res["has_blocker"])
                statuses = {c["id"]: c["status"] for c in p_res["checks"]}
                self.assertEqual(statuses, {
                    "recaptcha_js": "ok",
                    "gstatic_cdn": "ok",
                    "mal_login": "ok",
                    "mal_client_id": "ok",
                    "redirect_uri": "ok",
                })

                # Preflight diagnostics — detects blocked reCAPTCHA + Cloudflare challenge
                sim_state["cf_block"] = True
                with patch.object(mal_sync, "RECAPTCHA_API_JS_URL", "http://127.0.0.1:1/recaptcha/api.js"):
                    st, _, p_blk_raw = self.req("POST", "/api/sync/mal/oauth/diagnose", {"redirect_uri": correct_cb})
                    self.assertEqual(st, 200)
                    p_blk = json.loads(p_blk_raw)
                    self.assertTrue(p_blk["has_blocker"])
                    blk_map = {c["id"]: c["status"] for c in p_blk["checks"]}
                    self.assertEqual(blk_map["recaptcha_js"], "fail")
                    self.assertEqual(blk_map["mal_login"], "warn")

                # Successful token exchange transitions stage to "connected"
                sim_state["token_fail"] = False
                _, _, s_ok_raw = self.req("POST", "/api/sync/mal/oauth/start", {"open_browser": False})
                s_ok = json.loads(s_ok_raw)["state"]
                st, _, _ = self.req("GET", f"/api/sync/mal/oauth/callback?code=CODE_OK&state={s_ok}")
                self.assertEqual(st, 200)
                _, _, d_ok_raw = self.req("GET", "/api/sync/mal/oauth/diagnostics")
                self.assertEqual(json.loads(d_ok_raw)["latest_attempt"]["stage"], "connected")
                self.assertEqual(json.loads(d_ok_raw)["latest_attempt"]["oauth_username"], "DiagMaster")

                self.req("PUT", "/api/settings/mal-api", {"settings": {"clear_credentials": True}})
                self.req("PUT", "/api/settings/browsers", {"settings": {"oauth_browser": "system"}})
        finally:
            msrv.shutdown()
            msrv.server_close()

    def test_20_disappearing_covers_burst_proxy_cache_and_self_healing(self) -> None:
        import time
        import urllib.parse
        from concurrent.futures import ThreadPoolExecutor

        # Ensuremake_jpeg is >= 32 bytes so proxy content validation accepts it
        valid_jpg = make_jpeg(420, 600) + (b"\x00" * 64)
        cdn_lock = threading.Lock()
        cdn_metrics = {"active": 0, "peak": 0, "hits": 0, "flaky_seen": 0}

        class StrictThrottledCdnHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                with cdn_lock:
                    cdn_metrics["active"] += 1
                    cdn_metrics["hits"] += 1
                    if cdn_metrics["active"] > cdn_metrics["peak"]:
                        cdn_metrics["peak"] = cdn_metrics["active"]
                    cur_active = cdn_metrics["active"]

                try:
                    # Simulate real CDN burst protection: >4 concurrent connections from 1 IP -> 429!
                    if cur_active > 4:
                        self.send_response(429)
                        self.end_headers()
                        self.wfile.write(b"Too Many Requests")
                        return

                    # Simulate expired MAL load.json signed thumbnail -> 403
                    if self.path.startswith("/r/96x136/images/manga/"):
                        self.send_response(403)
                        self.end_headers()
                        return

                    # Simulate transient 503 on first try of /images/manga/flaky.jpg
                    if self.path == "/images/manga/flaky.jpg":
                        with cdn_lock:
                            cdn_metrics["flaky_seen"] += 1
                            first_try = cdn_metrics["flaky_seen"] == 1
                        if first_try:
                            self.send_response(503)
                            self.end_headers()
                            return

                    time.sleep(0.03)
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(valid_jpg)))
                    self.end_headers()
                    self.wfile.write(valid_jpg)
                finally:
                    with cdn_lock:
                        cdn_metrics["active"] -= 1

        cdn_srv = AppHTTPServer(("127.0.0.1", 0), StrictThrottledCdnHandler)
        cdn_port = cdn_srv.server_address[1]
        threading.Thread(target=cdn_srv.serve_forever, daemon=True).start()
        try:
            self.assertEqual(AppHTTPServer.request_queue_size, 128)

            # 1. Verify MAL signed thumbnail URL cleaner
            cleaned = media_utils.clean_mal_cdn_fallback_url(
                "https://cdn.myanimelist.net/r/96x136/images/manga/2/283712.jpg?s=expired123"
            )
            self.assertEqual(cleaned, "https://cdn.myanimelist.net/images/manga/2/283712.jpg")

            # 2. Create 12 manga entries with remote URLs (including flaky cover)
            entry_ids: list[int] = []
            remote_urls: list[str] = []
            for idx in range(12):
                slug = "flaky.jpg" if idx == 0 else f"cover_{idx}.jpg"
                r_url = f"http://127.0.0.1:{cdn_port}/images/manga/{slug}"
                remote_urls.append(r_url)
                st, _, raw = self.req("POST", "/api/entries", {
                    "title": f"Burst Manga #{idx}",
                    "category": "manga",
                    "status": "in_progress",
                    "cover_url": r_url,
                })
                self.assertEqual(st, 201)
                entry_ids.append(json.loads(raw)["entry"]["id"])

            # 3. Fire 28 concurrent /api/image-proxy requests at the exact same instant (duplicates + 12 distinct)
            burst_targets = remote_urls + remote_urls + remote_urls[:4]

            def fetch_proxy(u: str):
                qs = urllib.parse.urlencode({"url": u})
                st_code, ctype, body = self.req("GET", f"/api/image-proxy?{qs}")
                return st_code, ctype, len(body)

            with ThreadPoolExecutor(max_workers=28) as pool:
                results = list(pool.map(fetch_proxy, burst_targets))

            # Every single one of the 28 concurrent requests must succeed with 200 image/jpeg!
            for st_code, ctype, blen in results:
                self.assertEqual(st_code, 200)
                self.assertEqual(ctype, "image/jpeg")
                self.assertEqual(blen, len(valid_jpg))

            # Outbound semaphore kept peak concurrent connections <= 4, and singleflight prevented duplicate fetches!
            self.assertLessEqual(cdn_metrics["peak"], 4)
            hits_after_first_wave = cdn_metrics["hits"]
            # 12 unique URLs + 1 retry for flaky.jpg = 13 total CDN hits (not 28!)
            self.assertEqual(hits_after_first_wave, 13)

            # 4. Second wave hits disk cache directly -> 0 additional remote CDN hits!
            for u in remote_urls[:5]:
                st_code, _, blen = fetch_proxy(u)
                self.assertEqual(st_code, 200)
                self.assertEqual(blen, len(valid_jpg))
            self.assertEqual(cdn_metrics["hits"], hits_after_first_wave)

            # 5. All 12 entries in SQLite self-healed automatically from http://... to /api/covers/cover_u_...jpg!
            for eid in entry_ids:
                st, _, raw = self.req("GET", f"/api/entries/{eid}")
                self.assertEqual(st, 200)
                healed_url = json.loads(raw)["entry"]["cover_url"]
                self.assertTrue(healed_url.startswith("/api/covers/cover_u_"), f"Entry {eid} not self-healed: {healed_url}")
                # And serving the healed local file returns 200 directly!
                st_loc, _, loc_bytes = self.req("GET", healed_url)
                self.assertEqual(st_loc, 200)
                self.assertEqual(len(loc_bytes), len(valid_jpg))
        finally:
            cdn_srv.shutdown()
            cdn_srv.server_close()

    def test_21_mal_phase4_xml_export_and_api_hardening(self) -> None:
        import urllib.parse
        import xml.etree.ElementTree as ET
        from unittest.mock import patch
        from backend.services import mal_sync

        # 1. Seed MAL-linked Anime (with CDATA edge-case), MAL-linked Manga, and an unlinked local Anime
        self.req("POST", "/api/entries", {
            "title": "Frieren Export Test",
            "category": "anime",
            "status": "completed",
            "start_date": "2025-10-01",
            "end_date": "2025-10-20",
            "progress_current": 28,
            "progress_total": 28,
            "rating": 10,
            "notes": "Great ending ]]> worth watching!",
            "external_id": "mal:anime:52991",
        })
        self.req("POST", "/api/entries", {
            "title": "Unlinked Local Anime",
            "category": "anime",
            "status": "in_progress",
            "progress_current": 3,
        })
        self.req("POST", "/api/entries", {
            "title": "Berserk Export Test",
            "category": "manga",
            "status": "in_progress",
            "start_date": "2026-01-05",
            "progress_current": 210,
            "progress_total": 376,
            "rating": 9.5,
            "notes": "Masterpiece art",
            "external_id": "mal:manga:2",
        })

        # 2. Export Anime MAL XML (both JSON wrapper and raw application/xml download)
        st, _, raw = self.req("GET", "/api/sync/mal/export-xml?type=anime&format=json")
        self.assertEqual(st, 200)
        j_anime = json.loads(raw)
        self.assertGreaterEqual(j_anime["exported_count"], 1)
        self.assertGreaterEqual(j_anime["skipped_unlinked"], 1)
        self.assertTrue(j_anime["filename"].endswith(".xml"))

        st_xml, ctype_xml, xml_bytes = self.req("GET", "/api/sync/mal/export-xml?type=anime")
        self.assertEqual(st_xml, 200)
        self.assertIn("application/xml", ctype_xml)
        root = ET.fromstring(xml_bytes)
        self.assertEqual(root.findtext("./myinfo/user_export_type"), "1")
        frieren_node = next(
            (n for n in root.findall("./anime") if n.findtext("series_animedb_id") == "52991"),
            None,
        )
        self.assertIsNotNone(frieren_node)
        self.assertEqual(frieren_node.findtext("my_status"), "Completed")
        self.assertEqual(frieren_node.findtext("my_score"), "10")
        self.assertEqual(frieren_node.findtext("my_watched_episodes"), "28")
        self.assertEqual(frieren_node.findtext("update_on_import"), "1")
        self.assertIn("]]>", frieren_node.findtext("my_comments") or "")

        # Round-trip check: our own MAL XML parser cleanly parses back the exported XML!
        rt_type, rt_items = mal_sync.parse_mal_xml_bytes(xml_bytes)
        self.assertEqual(rt_type, "anime")
        self.assertTrue(any(it["external_id"] == "mal:anime:52991" and it["progress_current"] == 28 for it in rt_items))

        # 3. Export Manga MAL XML
        st_m, _, m_xml_bytes = self.req("GET", "/api/sync/mal/export-xml?type=manga")
        self.assertEqual(st_m, 200)
        m_root = ET.fromstring(m_xml_bytes)
        self.assertEqual(m_root.findtext("./myinfo/user_export_type"), "2")
        berserk_node = next(
            (n for n in m_root.findall("./manga") if n.findtext("manga_mangadb_id") == "2"),
            None,
        )
        self.assertIsNotNone(berserk_node)
        self.assertEqual(berserk_node.findtext("my_status"), "Reading")
        self.assertEqual(berserk_node.findtext("my_read_chapters"), "210")
        self.assertEqual(berserk_node.findtext("update_on_import"), "1")

        # 4. Persisted SQLite OAuth pending survives RAM wipe + Basic Auth token fallback + clear_client_secret + flat manga fields
        seen_fields: list[str] = []
        basic_expected = "Basic " + base64.b64encode(b"BASIC_CID_88:BASIC_SEC_99").decode("ascii")

        class HardenedMalHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if parsed.path == "/v2/users/@me":
                    body = json.dumps({"id": 99, "name": "HardenedUser"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if parsed.path == "/v2/users/Tarik366/mangalist":
                    f_val = qs.get("fields", [""])[0]
                    seen_fields.append(f_val)
                    # Reject curly braces AND reject 'authors' to verify mid-tier fallback preserves start_date + synopsis!
                    if "{" in f_val or "authors" in f_val:
                        body = json.dumps({"error": "bad_request", "message": "invalid field"}).encode("utf-8")
                        self.send_response(400)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    body = json.dumps({
                        "data": [{
                            "node": {
                                "id": 13,
                                "title": "One Piece",
                                "num_chapters": 1100,
                                "start_date": "1997-07-22",
                                "synopsis": "Pirate King adventure.",
                            },
                            "list_status": {"status": "reading", "score": 10, "num_chapters_read": 1050},
                        }],
                        "paging": {},
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                # Reject form-body auth (401) and require HTTP Basic Auth to test automatic fallback!
                if self.headers.get("Authorization") != basic_expected:
                    body = json.dumps({"error": "invalid_client", "message": "use basic auth"}).encode("utf-8")
                    self.send_response(401)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                body = json.dumps({"access_token": "BASIC_OK_TOK", "refresh_token": "BASIC_REF", "expires_in": 3600}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        msrv = AppHTTPServer(("127.0.0.1", 0), HardenedMalHandler)
        mp = msrv.server_address[1]
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            with patch.object(mal_sync, "MAL_API_BASE", f"http://127.0.0.1:{mp}/v2"), \
                 patch.object(mal_sync, "MAL_TOKEN_URL", f"http://127.0.0.1:{mp}/v1/oauth2/token"):
                # 4a. Manga API v2 uses NO curly braces and mid-tier fallback preserves start_date + synopsis
                items = mal_sync.fetch_mal_api_v2_list("Tarik366", "manga", client_id="BASIC_CID_88", include_synopsis=True)
                self.assertEqual(len(items), 1)
                self.assertTrue(all("{" not in f for f in seen_fields), f"Curly braces sent in fields: {seen_fields}")
                self.assertEqual(items[0]["release_date"], "1997-07-22")
                self.assertIn("Pirate King", items[0]["synopsis"])

                # 4b. OAuth start -> wipe RAM _OAUTH_PENDING -> verify backup redacts mal_oauth_pending -> callback succeeds via SQLite + Basic Auth fallback!
                self.req("PUT", "/api/settings/mal-api", {"settings": {"client_id": "BASIC_CID_88", "client_secret": "BASIC_SEC_99"}})
                st, _, s_raw = self.req("POST", "/api/sync/mal/oauth/start", {"open_browser": False})
                self.assertEqual(st, 200)
                state_tok = json.loads(s_raw)["state"]

                with mal_sync._OAUTH_LOCK:
                    mal_sync._OAUTH_PENDING.clear()

                _, _, exp_raw = self.req("GET", "/api/export")
                self.assertNotIn("mal_oauth_pending", json.loads(exp_raw).get("settings", {}))

                st_cb, _, cb_html = self.req("GET", f"/api/sync/mal/oauth/callback?code=CODE_BASIC_123&state={state_tok}")
                self.assertEqual(st_cb, 200)
                self.assertIn("HardenedUser", cb_html.decode("utf-8"))

                # 4c. clear_client_secret removes ONLY client_secret while keeping client_id intact!
                st_cs, _, cs_raw = self.req("PUT", "/api/settings/mal-api", {"settings": {"clear_client_secret": True}})
                self.assertEqual(st_cs, 200)
                api_after = json.loads(cs_raw)["api"]
                self.assertTrue(api_after["has_client_id"])
                self.assertFalse(api_after["has_client_secret"])

                self.req("PUT", "/api/settings/mal-api", {"settings": {"clear_credentials": True}})
        finally:
            mal_sync.stop_ephemeral_oauth_listener()
            msrv.shutdown()
            msrv.server_close()

    def test_22_mihon_style_mal_oauth_ephemeral_port_and_sync(self) -> None:
        import socket
        import time
        import urllib.parse
        from unittest.mock import patch
        from backend.services import mal_sync

        # Pick an unused local port to test the ephemeral fixed OAuth callback server safely
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s_tmp:
            s_tmp.bind(("127.0.0.1", 0))
            test_cb_port = int(s_tmp.getsockname()[1])
        test_cb_uri = f"http://127.0.0.1:{test_cb_port}/callback"

        token_forms_seen: list[dict[str, str]] = []
        patches_seen: list[tuple[str, dict[str, str]]] = []
        mal_pull_state = {"anime_ep": 4, "manga_ch": 10}

        class MihonMockMalHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/v2/users/@me":
                    body = json.dumps({"id": 777, "name": "MihonTester"}).encode("utf-8")
                    self.send_response(200)
                elif parsed.path == "/v2/users/@me/animelist":
                    body = json.dumps({
                        "data": [{
                            "node": {"id": 9100, "title": "Mihon Test Anime 9100", "num_episodes": 28, "start_date": "2023-09-29"},
                            "list_status": {"status": "watching", "score": 9, "num_watched_episodes": mal_pull_state["anime_ep"]},
                        }],
                        "paging": {},
                    }).encode("utf-8")
                    self.send_response(200)
                elif parsed.path == "/v2/users/@me/mangalist":
                    body = json.dumps({
                        "data": [{
                            "node": {"id": 9200, "title": "Mihon Test Manga 9200", "num_chapters": 327, "start_date": "1998-09-03"},
                            "list_status": {"status": "reading", "score": 10, "num_chapters_read": mal_pull_state["manga_ch"]},
                        }],
                        "paging": {},
                    }).encode("utf-8")
                    self.send_response(200)
                else:
                    body = b"{}"
                    self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw_form = self.rfile.read(length).decode("utf-8", errors="replace")
                parsed_form = {k: v[0] for k, v in urllib.parse.parse_qs(raw_form).items()}
                token_forms_seen.append(parsed_form)
                body = json.dumps({
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "access_token": "MIHON_ACCESS_TOKEN",
                    "refresh_token": "MIHON_REFRESH_TOKEN",
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_PATCH(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw_form = self.rfile.read(length).decode("utf-8", errors="replace")
                parsed_form = {k: v[0] for k, v in urllib.parse.parse_qs(raw_form).items()}
                patches_seen.append((self.path, parsed_form))
                body = json.dumps({"status": parsed_form.get("status", "watching")}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        msrv = AppHTTPServer(("127.0.0.1", 0), MihonMockMalHandler)
        mp = msrv.server_address[1]
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            with patch.object(config, "MAL_DEFAULT_PUBLIC_CLIENT_ID", "MIHON_PUBLIC_CID_999"), \
                 patch.object(config, "MAL_OAUTH_CALLBACK_PORT", test_cb_port), \
                 patch.object(config, "MAL_DEFAULT_REDIRECT_URI", test_cb_uri), \
                 patch.object(mal_sync, "MAL_API_BASE", f"http://127.0.0.1:{mp}/v2"), \
                 patch.object(mal_sync, "MAL_TOKEN_URL", f"http://127.0.0.1:{mp}/v1/oauth2/token"):

                # Ensure user DB has NO personal Client ID saved
                self.req("PUT", "/api/settings/mal-api", {"settings": {"clear_credentials": True}})

                # 1. Status reflects zero-config builtin Public Client ID & fixed callback URI
                st, _, raw = self.req("GET", "/api/sync/mal/status")
                self.assertEqual(st, 200)
                api_meta = json.loads(raw)["api"]
                self.assertTrue(api_meta["has_client_id"])
                self.assertTrue(api_meta["has_builtin_client_id"])
                self.assertFalse(api_meta["has_custom_client_id"])
                self.assertEqual(api_meta["client_source"], "builtin")
                self.assertFalse(api_meta["has_client_secret"])
                self.assertEqual(api_meta["default_redirect_uri"], test_cb_uri)

                # 2. 1-click OAuth start -> 128-char PKCE verifier + ephemeral callback listener bound on fixed port!
                st, _, s_raw = self.req("POST", "/api/sync/mal/oauth/start", {"open_browser": False})
                self.assertEqual(st, 200)
                s_data = json.loads(s_raw)
                self.assertTrue(s_data["callback_listener_active"])
                self.assertEqual(s_data["client_source"], "builtin")
                self.assertEqual(s_data["redirect_uri"], test_cb_uri)
                auth_qs = urllib.parse.parse_qs(urllib.parse.urlparse(s_data["auth_url"]).query)
                self.assertEqual(auth_qs["client_id"][0], "MIHON_PUBLIC_CID_999")
                self.assertEqual(auth_qs["code_challenge_method"][0], "plain")
                self.assertEqual(len(auth_qs["code_challenge"][0]), 128)
                self.assertEqual(auth_qs["redirect_uri"][0], test_cb_uri)
                self.assertTrue(mal_sync.is_ephemeral_oauth_listener_running())

                # 3. Browser hits the dedicated ephemeral fixed port (NOT main app port!)
                cb_url = f"{test_cb_uri}?code=MIHON_AUTH_CODE_555&state={s_data['state']}"
                with urllib.request.urlopen(cb_url, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    cb_html = resp.read().decode("utf-8")
                    self.assertIn("MihonTester", cb_html)

                # Verify NO client_secret sent to MAL token endpoint & 128-char PKCE code_verifier matched!
                self.assertEqual(len(token_forms_seen), 1)
                self.assertEqual(token_forms_seen[0]["client_id"], "MIHON_PUBLIC_CID_999")
                self.assertNotIn("client_secret", token_forms_seen[0])
                self.assertEqual(token_forms_seen[0]["code_verifier"], auth_qs["code_challenge"][0])

                # Verify two_way_push_on_edit auto-enabled on connect!
                st, _, st_raw = self.req("GET", "/api/sync/mal/status")
                api_conn = json.loads(st_raw)["api"]
                self.assertTrue(api_conn["oauth_connected"])
                self.assertEqual(api_conn["oauth_username"], "MihonTester")
                self.assertTrue(api_conn["two_way_push_on_edit"])

                # 4. 1-click "MAL ile Eşitle" (/api/sync/mal/sync-all) pulls Anime & Manga
                st, _, sync1_raw = self.req("POST", "/api/sync/mal/sync-all", {"include_anime": True, "include_manga": True})
                self.assertEqual(st, 200)
                sync1 = json.loads(sync1_raw)
                self.assertTrue(sync1["bidirectional"])
                self.assertEqual(sync1["added"], 2)

                _, _, entries_raw = self.req("GET", "/api/entries")
                all_ents = json.loads(entries_raw)["entries"]
                anime_ent = next(e for e in all_ents if e.get("external_id") == "mal:anime:9100")
                manga_ent = next(e for e in all_ents if e.get("external_id") == "mal:manga:9200")

                # 5. Episode Heatmap upsert MUST NEVER push to MAL!
                patches_seen.clear()
                st_ep, _, _ = self.req("PUT", f"/api/entries/{anime_ent['id']}/episodes/upsert", {
                    "season": 1, "episode_number": 5, "watched": True, "rating": 9.5, "sync_progress": True
                })
                self.assertEqual(st_ep, 200)
                time.sleep(0.15)
                self.assertEqual(len(patches_seen), 0, "Episode Heatmap MUST NOT push to MAL!")

                # 6. Direct Anime card edit auto-pushes to MAL immediately!
                st_upd, _, _ = self.req("PATCH", f"/api/entries/{anime_ent['id']}", {"progress_current": 6})
                self.assertEqual(st_upd, 200)
                deadline = time.time() + 2.0
                while len(patches_seen) < 1 and time.time() < deadline:
                    time.sleep(0.05)
                self.assertEqual(len(patches_seen), 1)
                self.assertEqual(patches_seen[0][0], "/v2/anime/9100/my_list_status")
                self.assertEqual(patches_seen[0][1]["num_watched_episodes"], "6")

                # 7. Offline local Manga edit -> 1-click sync-all pushes modified Manga first, then pulls MAL updates!
                patches_seen.clear()
                self.req("PUT", "/api/settings/mal-api", {"settings": {"two_way_push_on_edit": False}})
                time.sleep(1.05)  # Ensure updated_at > last_sync (1s ISO granularity)
                self.req("PATCH", f"/api/entries/{manga_ent['id']}", {"progress_current": 25})
                mal_pull_state["anime_ep"] = 7

                st_s2, _, sync2_raw = self.req("POST", "/api/sync/mal/sync-all", {"include_anime": True, "include_manga": True})
                self.assertEqual(st_s2, 200)
                sync2 = json.loads(sync2_raw)
                self.assertEqual(sync2["pushed"], 1)
                self.assertEqual(len(patches_seen), 1)
                self.assertEqual(patches_seen[0][0], "/v2/manga/9200/my_list_status")
                self.assertEqual(patches_seen[0][1]["num_chapters_read"], "25")

                # 8. Custom Client ID override takes precedence over builtin, and clearing falls back cleanly to builtin
                self.req("PUT", "/api/settings/mal-api", {"settings": {"client_id": "CUSTOM_OVERRIDE_77"}})
                _, _, cust_raw = self.req("GET", "/api/sync/mal/status")
                self.assertEqual(json.loads(cust_raw)["api"]["client_source"], "custom")
                self.req("PUT", "/api/settings/mal-api", {"settings": {"clear_credentials": True}})
                _, _, back_raw = self.req("GET", "/api/sync/mal/status")
                self.assertEqual(json.loads(back_raw)["api"]["client_source"], "builtin")
        finally:
            mal_sync.stop_ephemeral_oauth_listener()
            msrv.shutdown()
            msrv.server_close()
            self.assertFalse(mal_sync.is_ephemeral_oauth_listener_running())

    def test_23_mal_sync_preserves_new_anime_order_auto_links_and_unicode(self) -> None:
        import time
        import urllib.parse
        from unittest.mock import patch
        from backend.services import mal_sync, search

        # 1. Unicode norm_title_key preserves non-Latin titles and never collapses them to ""
        k_jp1 = db.norm_title_key("進撃の巨人")
        k_jp2 = db.norm_title_key("呪術廻戦")
        self.assertTrue(len(k_jp1) > 0)
        self.assertNotEqual(k_jp1, k_jp2)
        self.assertEqual(db.norm_title_key("!!! ---"), "")

        # 2. Online AniList search emits external_id="mal:anime:<idMal>"
        fake_anilist_json = json.dumps({
            "data": {
                "Page": {
                    "media": [{
                        "idMal": 52991,
                        "title": {"romaji": "Sousou no Frieren", "english": "Frieren"},
                        "coverImage": {"extraLarge": "https://img.example/frieren.jpg", "large": ""},
                        "description": "Elf mage journey.",
                        "episodes": 28,
                        "chapters": None,
                        "season": "FALL",
                        "seasonYear": 2023,
                        "startDate": {"year": 2023, "month": 9, "day": 29},
                        "nextAiringEpisode": None,
                        "studios": {"nodes": [{"name": "Madhouse"}]},
                    }]
                }
            }
        }).encode("utf-8")

        class _FakeResp:
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def read(self, *a):
                return fake_anilist_json

        with patch.object(search.urllib.request, "urlopen", return_value=_FakeResp()):
            al_res = search._fetch_anilist_search("Frieren", "ANIME")
            self.assertEqual(len(al_res), 1)
            self.assertEqual(al_res[0]["external_id"], "mal:anime:52991")

        # 3. End-to-end sync preservation, POST auto-push, unlinked local protection & Japanese title safety
        patches_seen: list[tuple[str, dict[str, str]]] = []
        mal_animes = [
            {
                "node": {"id": 88000, "title": "Old Static MAL Anime", "num_episodes": 12, "start_date": "2020-01-01"},
                "list_status": {"status": "completed", "score": 8, "num_episodes_watched": 12},
            },
            {
                "node": {"id": 88002, "title": "Manual Local Override Anime", "num_episodes": 24, "start_date": "2024-04-01"},
                "list_status": {"status": "plan_to_watch", "score": 0, "num_episodes_watched": 0},
            },
            {
                "node": {"id": 88003, "title": "進撃の巨人", "num_episodes": 25, "start_date": "2013-04-07"},
                "list_status": {"status": "completed", "score": 10, "num_episodes_watched": 25},
            },
            {
                "node": {"id": 88004, "title": "呪術廻戦", "num_episodes": 24, "start_date": "2020-10-03"},
                "list_status": {"status": "watching", "score": 9, "num_episodes_watched": 12},
            },
        ]

        class PreserveMockHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/v2/users/@me/animelist":
                    body = json.dumps({"data": mal_animes, "paging": {}}).encode("utf-8")
                    self.send_response(200)
                elif parsed.path == "/v2/users/@me/mangalist":
                    body = json.dumps({"data": [], "paging": {}}).encode("utf-8")
                    self.send_response(200)
                else:
                    body = b"{}"
                    self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_PATCH(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw_form = self.rfile.read(length).decode("utf-8", errors="replace")
                parsed_form = {k: v[0] for k, v in urllib.parse.parse_qs(raw_form).items()}
                patches_seen.append((self.path, parsed_form))
                body = json.dumps({"status": parsed_form.get("status", "watching")}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        msrv = AppHTTPServer(("127.0.0.1", 0), PreserveMockHandler)
        mp = msrv.server_address[1]
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            with patch.object(mal_sync, "MAL_API_BASE", f"http://127.0.0.1:{mp}/v2"):
                mal_sync.save_mal_api_settings({
                    "client_id": "PRESERVE_CID",
                    "access_token": "PRESERVE_TOK",
                    "token_expires_at": int(time.time()) + 3600,
                    "oauth_username": "PreserveTester",
                    "two_way_push_on_edit": True,
                })

                # 3a. Initial pull imports Old Static + both Japanese titles separately without collision
                st, _, r1_raw = self.req("POST", "/api/sync/mal/sync-all", {"include_anime": True, "include_manga": False})
                self.assertEqual(st, 200)
                _, _, list_raw = self.req("GET", "/api/entries")
                ents1 = json.loads(list_raw)["entries"]
                old_static = next(e for e in ents1 if e["external_id"] == "mal:anime:88000")
                old_static_upd_before = old_static["updated_at"]
                self.assertTrue(any(e["external_id"] == "mal:anime:88003" and e["title"] == "進撃の巨人" for e in ents1))
                self.assertTrue(any(e["external_id"] == "mal:anime:88004" and e["title"] == "呪術廻戦" for e in ents1))

                # Delete Manual Local Override from local DB to simulate user adding it fresh locally without external_id
                man_existing = next(e for e in ents1 if e["external_id"] == "mal:anime:88002")
                self.req("DELETE", f"/api/entries/{man_existing['id']}")

                time.sleep(1.05)

                # 3b. User adds a brand-new local anime NOT on MAL -> must stay #1 even after sync!
                st_new, _, new_raw = self.req("POST", "/api/entries", {
                    "title": "Brand New Local Anime Only",
                    "category": "anime",
                    "status": "in_progress",
                    "progress_current": 2,
                })
                self.assertEqual(st_new, 201)
                new_local_id = json.loads(new_raw)["entry"]["id"]

                # 3c. User adds a new anime WITH external_id (picked via online search) -> auto-pushes on POST!
                patches_seen.clear()
                st_post_mal, _, _ = self.req("POST", "/api/entries", {
                    "title": "New Online Picked Anime",
                    "category": "anime",
                    "status": "in_progress",
                    "progress_current": 1,
                    "external_id": "mal:anime:88001",
                })
                self.assertEqual(st_post_mal, 201)
                deadline = time.time() + 2.0
                while len(patches_seen) < 1 and time.time() < deadline:
                    time.sleep(0.05)
                self.assertEqual(len(patches_seen), 1)
                self.assertEqual(patches_seen[0][0], "/v2/anime/88001/my_list_status")
                self.assertEqual(patches_seen[0][1]["num_watched_episodes"], "1")

                # 3d. User manually adds an unlinked anime that exists on MAL as plan_to_watch/0
                time.sleep(1.05)
                patches_seen.clear()
                st_man, _, man_raw = self.req("POST", "/api/entries", {
                    "title": "Manual Local Override Anime",
                    "category": "anime",
                    "status": "in_progress",
                    "progress_current": 4,
                    "rating": 9,
                })
                self.assertEqual(st_man, 201)
                man_id = json.loads(man_raw)["entry"]["id"]

                # 3e. Run bidirectional sync -> unchanged Old Static MUST NOT touch updated_at,
                #     Brand New Local stays near top (above Old Static),
                #     and Manual Local Override keeps in_progress/4 AND gets linked & pushed to MAL!
                st_sync, _, sync_raw = self.req("POST", "/api/sync/mal/sync-all", {"include_anime": True, "include_manga": False})
                self.assertEqual(st_sync, 200)
                sync_res = json.loads(sync_raw)
                self.assertGreaterEqual(sync_res["pushed"], 1)

                _, _, list2_raw = self.req("GET", "/api/entries")
                ents2 = json.loads(list2_raw)["entries"]
                ids_order = [e["id"] for e in ents2]
                old_static_after = next(e for e in ents2 if e["external_id"] == "mal:anime:88000")
                man_after = next(e for e in ents2 if e["id"] == man_id)

                self.assertEqual(old_static_after["updated_at"], old_static_upd_before)
                self.assertLess(ids_order.index(new_local_id), ids_order.index(old_static_after["id"]))
                self.assertEqual(man_after["status"], "in_progress")
                self.assertEqual(man_after["progress_current"], 4)
                self.assertEqual(man_after["external_id"], "mal:anime:88002")
                self.assertTrue(
                    any(p == "/v2/anime/88002/my_list_status" and f.get("num_watched_episodes") == "4" for p, f in patches_seen),
                    f"Expected newly-linked local anime to be pushed to MAL, saw: {patches_seen}",
                )

                self.req("PUT", "/api/settings/mal-api", {"settings": {"clear_credentials": True}})
        finally:
            msrv.shutdown()
            msrv.server_close()

    def test_24_two_tier_plugin_system_json_and_python(self) -> None:
        import io
        import zipfile
        from backend.services import plugins

        def req_allow_err(method: str, path: str, body=None):
            try:
                return self.req(method, path, body)
            except urllib.error.HTTPError as exc:
                return exc.code, exc.headers.get("Content-Type", ""), exc.read()

        # 1. Built-in plugins discovered (2 JSON cosmetic + 1 Python feature), Python disabled & untrusted by default
        st, _, raw = self.req("GET", "/api/plugins")
        self.assertEqual(st, 200)
        plist = {p["id"]: p for p in json.loads(raw)["plugins"]}
        self.assertIn("sakura-bloom", plist)
        self.assertIn("cyber-crt", plist)
        self.assertIn("activity-journal", plist)
        self.assertEqual(plist["sakura-bloom"]["type"], "cosmetic")
        self.assertEqual(plist["activity-journal"]["type"], "python")
        self.assertFalse(plist["activity-journal"]["enabled"])
        self.assertFalse(plist["activity-journal"]["trusted"])

        # 2. Exclusive cosmetic theme toggle + bundle variables & award templates + JSON export
        st, _, raw = self.req("POST", "/api/plugins/sakura-bloom/toggle", {"enabled": True})
        self.assertEqual(st, 200)
        b1 = json.loads(raw)["bundle"]
        self.assertEqual(b1["theme"]["variables"]["--accent"], "#f472b6")
        self.assertIn("sakura-bloom:sakura_season", b1["presets"]["award_templates"])

        st, _, raw = self.req("POST", "/api/plugins/cyber-crt/toggle", {"enabled": True})
        self.assertEqual(st, 200)
        b2 = json.loads(raw)["bundle"]
        self.assertEqual(b2["theme"]["variables"]["--accent"], "#00f5d4")
        self.assertNotIn("sakura-bloom:sakura_season", b2["presets"]["award_templates"])

        st_exp, _, exp_bytes = self.req("GET", "/api/plugins/sakura-bloom/export")
        self.assertEqual(st_exp, 200)
        self.assertEqual(json.loads(exp_bytes)["id"], "sakura-bloom")

        # 3. Visual Theme Builder creates sanitized user JSON plugin & sanitizes unsafe CSS
        st, _, c_raw = self.req("POST", "/api/plugins/create-cosmetic", {
            "enable_after": True,
            "manifest": {
                "id": "custom-emerald",
                "name": "Emerald Studio",
                "author": "TestUser",
                "theme": {
                    "variables": {
                        "--accent": "#10b981",
                        "--bad-inj": "red; } body { display:none }",
                    }
                },
                "custom_css": ".card { color: red; }</style><script>alert(1)</script>",
            },
        })
        self.assertEqual(st, 201)
        c_res = json.loads(c_raw)
        self.assertEqual(c_res["plugin_id"], "custom-emerald")
        self.assertEqual(c_res["bundle"]["theme"]["variables"]["--accent"], "#10b981")
        self.assertNotIn("--bad-inj", c_res["bundle"]["theme"]["variables"])
        self.assertNotIn("</style>", c_res["bundle"]["custom_css"].lower())
        self.assertTrue((config.PLUGINS_USER_DIR / "custom-emerald.json").is_file())

        # 4. Python plugin trust gate -> untrusted rejected (400), trusted loads & executes hooks + routes!
        st_no_trust, _, _ = req_allow_err("POST", "/api/plugins/activity-journal/toggle", {"enabled": True, "trust": False})
        self.assertEqual(st_no_trust, 400)

        st_ok, _, t_raw = self.req("POST", "/api/plugins/activity-journal/toggle", {"enabled": True, "trust": True})
        self.assertEqual(st_ok, 200)
        self.assertTrue(json.loads(t_raw)["ok"])

        # Asset serving allows ui.js but strictly blocks .py source access!
        st_js, ctype_js, js_bytes = self.req("GET", "/api/plugins/activity-journal/assets/ui.js")
        self.assertEqual(st_js, 200)
        self.assertIn("javascript", ctype_js)
        self.assertIn("registerTopbarButton", js_bytes.decode("utf-8"))

        st_py_blk, _, _ = req_allow_err("GET", "/api/plugins/activity-journal/assets/main.py")
        self.assertEqual(st_py_blk, 404)

        # Creating an entry fires entry_created hook into activity-journal!
        self.req("POST", "/api/entries", {
            "title": "Plugin Hook Trigger Game",
            "category": "game",
            "status": "in_progress",
            "progress_current": 5,
        })
        st_sum, _, sum_raw = self.req("GET", "/api/plugins/activity-journal/custom/summary")
        self.assertEqual(st_sum, 200)
        sum_data = json.loads(sum_raw)
        self.assertGreaterEqual(sum_data["stats"]["event_count"], 1)
        self.assertTrue(any("Plugin Hook Trigger Game" in ev["title"] for ev in sum_data["events"]))

        # Plugin config saves & redacts secret/token/webhook keys in backup export!
        st_cfg, _, _ = self.req("PUT", "/api/plugins/activity-journal/config", {
            "config": {"track_updates": False, "max_events": 50, "discord_webhook": "https://secret.hook/123"}
        })
        self.assertEqual(st_cfg, 200)
        _, _, bkp_raw = self.req("GET", "/api/export")
        bkp_pl_cfg = json.loads(bkp_raw)["settings"]["plugin_cfg:activity-journal"]
        self.assertEqual(bkp_pl_cfg["max_events"], 50)
        self.assertEqual(bkp_pl_cfg["discord_webhook"], "")

        # 5. Safe ZIP installer rejects path traversal (../evil.txt) & installs valid Python zip plugin cleanly
        bad_buf = io.BytesIO()
        with zipfile.ZipFile(bad_buf, "w") as zf:
            zf.writestr("../evil.txt", "boom")
            zf.writestr("plugin.json", json.dumps({"id": "evil", "name": "Evil", "type": "cosmetic"}))
        st_bad_zip, _, _ = req_allow_err("POST", "/api/plugins/install", {
            "filename": "evil.zip",
            "content_base64": base64.b64encode(bad_buf.getvalue()).decode("ascii"),
        })
        self.assertEqual(st_bad_zip, 400)

        good_buf = io.BytesIO()
        with zipfile.ZipFile(good_buf, "w") as zf:
            zf.writestr("my-zip-py/plugin.json", json.dumps({
                "id": "zip-greeter",
                "name": "Zip Greeter",
                "version": "1.2.0",
                "type": "python",
                "entry": "main.py",
            }))
            zf.writestr("my-zip-py/main.py", (
                "def on_load(ctx):\n"
                "    ctx.register_route('GET', '/ping', lambda qs, body, c: {'ok': True, 'pong': 'zip-works'})\n"
            ))
        st_good_zip, _, gz_raw = self.req("POST", "/api/plugins/install", {
            "filename": "zip-greeter.zip",
            "content_base64": base64.b64encode(good_buf.getvalue()).decode("ascii"),
        })
        self.assertEqual(st_good_zip, 201)
        self.assertEqual(json.loads(gz_raw)["plugin_id"], "zip-greeter")

        # Trust & enable installed zip plugin -> invoke its custom route!
        self.req("POST", "/api/plugins/zip-greeter/toggle", {"enabled": True, "trust": True})
        st_ping, _, ping_raw = self.req("GET", "/api/plugins/zip-greeter/custom/ping")
        self.assertEqual(st_ping, 200)
        self.assertEqual(json.loads(ping_raw)["pong"], "zip-works")

        # Built-in plugin cannot be deleted (400); user plugins delete cleanly (200)!
        st_del_bi, _, _ = req_allow_err("DELETE", "/api/plugins/sakura-bloom")
        self.assertEqual(st_del_bi, 400)

        st_del_u1, _, _ = self.req("DELETE", "/api/plugins/zip-greeter")
        self.assertEqual(st_del_u1, 200)
        st_del_u2, _, _ = self.req("DELETE", "/api/plugins/custom-emerald")
        self.assertEqual(st_del_u2, 200)
        self.req("POST", "/api/plugins/activity-journal/toggle", {"enabled": False})
        self.req("POST", "/api/plugins/cyber-crt/toggle", {"enabled": False})
        self.assertFalse((config.PLUGINS_USER_DIR / "custom-emerald.json").exists())
        plugins.unload_all_plugins()

    def test_25_logging_system_redaction_filters_and_report(self) -> None:
        from backend import logger as app_logger

        # 1. Secret redaction scrubs Bearer/Basic tokens, query OAuth codes, API keys and webhooks
        raw_secret = (
            "Authorization: Bearer SUPER_SECRET_JWT_123 "
            "https://127.0.0.1:47829/callback?code=OAUTH_CODE_999&state=STATE_777 "
            "client_secret=MY_SECRET_ABC tmdb_api_key=TMDB_KEY_555 "
            "https://discord.com/api/webhooks/12345/abcdefg"
        )
        scrubbed = app_logger.redact_secrets(raw_secret)
        for leak in ("SUPER_SECRET_JWT_123", "OAUTH_CODE_999", "STATE_777", "MY_SECRET_ABC", "TMDB_KEY_555", "abcdefg"):
            self.assertNotIn(leak, scrubbed)

        # 2. Clear logs -> write INFO/WARNING/ERROR + client frontend error with secret -> verify file & filtering
        st_clr, _, _ = self.req("POST", "/api/logs/clear")
        self.assertEqual(st_clr, 200)

        app_logger.info("mal_sync", "Test info entry")
        app_logger.warning("media", "Test proxy retry warning")
        st_cli, _, _ = self.req("POST", "/api/logs/client", {
            "level": "ERROR",
            "message": "Uncaught TypeError with token=FRONTEND_LEAK_888",
            "detail": "at library.js:12",
        })
        self.assertEqual(st_cli, 200)

        log_file = config.LOGS_DIR / "app.log"
        self.assertTrue(log_file.is_file())
        file_txt = log_file.read_text(encoding="utf-8")
        self.assertNotIn("FRONTEND_LEAK_888", file_txt)
        self.assertIn("Uncaught TypeError", file_txt)

        # Filter by level=ERROR & category=frontend
        st_all, _, all_raw = self.req("GET", "/api/logs?level=ALL")
        self.assertEqual(st_all, 200)
        all_data = json.loads(all_raw)
        self.assertGreaterEqual(all_data["error_count"], 1)
        self.assertGreaterEqual(all_data["warning_count"], 1)
        self.assertIn("frontend", all_data["categories"])

        st_err, _, err_raw = self.req("GET", "/api/logs?level=ERROR&category=frontend")
        self.assertEqual(st_err, 200)
        err_rows = json.loads(err_raw)["entries"]
        self.assertEqual(len(err_rows), 1)
        self.assertEqual(err_rows[0]["level"], "ERROR")
        self.assertEqual(err_rows[0]["category"], "frontend")

        # 3. Diagnostic report download (.txt) works and contains header + scrubbed logs
        st_dl, ctype_dl, dl_bytes = self.req("GET", "/api/logs/download")
        self.assertEqual(st_dl, 200)
        self.assertIn("text/plain", ctype_dl)
        dl_txt = dl_bytes.decode("utf-8")
        self.assertIn("Sistem Teşhis ve Hata Raporu", dl_txt)
        self.assertNotIn("FRONTEND_LEAK_888", dl_txt)

        # 4. Log settings persistence: setting level=ERROR filters out INFO logs
        st_set, _, set_raw = self.req("PUT", "/api/logs/settings", {
            "settings": {"enabled": True, "level": "ERROR", "log_http_requests": False}
        })
        self.assertEqual(st_set, 200)
        self.assertEqual(json.loads(set_raw)["settings"]["level"], "ERROR")
        app_logger.info("test_suppressed", "THIS_INFO_SHOULD_NOT_BE_LOGGED")
        _, _, after_raw = self.req("GET", "/api/logs?q=THIS_INFO_SHOULD_NOT_BE_LOGGED")
        self.assertEqual(len(json.loads(after_raw)["entries"]), 0)

        # Restore default INFO level & clean up
        self.req("PUT", "/api/logs/settings", {"settings": {"enabled": True, "level": "INFO", "log_http_requests": False}})

    def test_26_frozen_exe_paths_and_packaging_specs(self) -> None:
        import importlib.util
        import struct

        # 1. /api/health reports version, frozen, portable flags
        st, _, raw = self.req("GET", "/api/health")
        self.assertEqual(st, 200)
        h = json.loads(raw)
        self.assertEqual(h["version"], config.APP_VERSION)
        self.assertFalse(h["frozen"])
        self.assertTrue(h["portable"])

        # 2. resolve_runtime_paths covers Source, Frozen+Portable, and Frozen+Installed modes accurately
        tmp_root = Path(tempfile.mkdtemp(prefix="medya_frozen_paths_"))
        try:
            src_p = config.resolve_runtime_paths(is_frozen=False, source_root=tmp_root)
            self.assertFalse(src_p["is_frozen"])
            self.assertTrue(src_p["is_portable"])
            self.assertEqual(src_p["data_dir"], tmp_root / "data")

            # Frozen + Portable (portable.flag present next to exe)
            port_dir = tmp_root / "portable_app"
            port_internal = port_dir / "_internal"
            port_internal.mkdir(parents=True, exist_ok=True)
            (port_dir / "portable.flag").write_text("portable=1", encoding="ascii")
            fake_exe = port_dir / "MedyaGunlugu.exe"
            p_res = config.resolve_runtime_paths(
                is_frozen=True,
                meipass=port_internal,
                executable=fake_exe,
                env={"LOCALAPPDATA": str(tmp_root / "localapp")},
            )
            self.assertTrue(p_res["is_frozen"])
            self.assertTrue(p_res["is_portable"])
            self.assertEqual(p_res["bundle_dir"], port_internal.resolve())
            self.assertEqual(p_res["data_dir"], port_dir.resolve() / "data")

            # Frozen + Installed (no portable.flag -> writes to LOCALAPPDATA\MedyaGunlugu\data)
            inst_dir = tmp_root / "program_files_app"
            inst_internal = inst_dir / "_internal"
            inst_internal.mkdir(parents=True, exist_ok=True)
            inst_exe = inst_dir / "MedyaGunlugu.exe"
            local_app = tmp_root / "localapp"
            i_res = config.resolve_runtime_paths(
                is_frozen=True,
                meipass=inst_internal,
                executable=inst_exe,
                env={"LOCALAPPDATA": str(local_app)},
            )
            self.assertTrue(i_res["is_frozen"])
            self.assertFalse(i_res["is_portable"])
            self.assertEqual(i_res["bundle_dir"], inst_internal.resolve())
            self.assertEqual(i_res["data_dir"], local_app / "MedyaGunlugu" / "data")

            # 3. Release kit files & zero-dep .ico generator
            rel_dir = config.BASE_DIR / "release"
            self.assertTrue((rel_dir / "MedyaGunlugu.spec").is_file())
            self.assertTrue((rel_dir / "MedyaGunlugu.iss").is_file())
            self.assertTrue((rel_dir / "build_release.ps1").is_file())
            self.assertTrue((config.BASE_DIR / ".github" / "workflows" / "release.yml").is_file())

            spec = importlib.util.spec_from_file_location("gen_ico_test", str(rel_dir / "generate_icon.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            ico_out = tmp_root / "test_out.ico"
            mod.generate_ico(ico_out)
            ico_bytes = ico_out.read_bytes()
            reserved, ico_type, count = struct.unpack("<HHH", ico_bytes[:6])
            self.assertEqual((reserved, ico_type, count), (0, 1, 6))
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)

    def test_27_opt_in_cloud_backup_all_providers_and_redaction(self) -> None:
        import urllib.parse
        from unittest.mock import patch
        from backend.services import cloud_backup

        def req_allow_err(method: str, path: str, body=None):
            try:
                return self.req(method, path, body)
            except urllib.error.HTTPError as exc:
                return exc.code, exc.headers.get("Content-Type", ""), exc.read()

        # 1. Default OFF & explicit user risk-acceptance gate
        st, _, raw = self.req("GET", "/api/backup/cloud/settings")
        self.assertEqual(st, 200)
        s0 = json.loads(raw)["settings"]
        self.assertFalse(s0["enabled"])
        self.assertFalse(s0["risk_accepted"])

        st_blk, _, _ = req_allow_err("POST", "/api/backup/cloud/upload")
        self.assertEqual(st_blk, 400)
        st_no_risk, _, _ = req_allow_err("PUT", "/api/backup/cloud/settings", {
            "settings": {"enabled": True, "risk_accepted": False}
        })
        self.assertEqual(st_no_risk, 400)
        _, _, ar_raw = self.req("POST", "/api/backup/cloud/auto-run")
        self.assertFalse(json.loads(ar_raw)["ran"])

        # Seed a distinct entry to verify backup & restore round-trip
        st_ent, _, ent_raw = self.req("POST", "/api/entries", {
            "title": "Cloud Backup Roundtrip Game",
            "category": "game",
            "status": "completed",
            "rating": 9.5,
        })
        self.assertEqual(st_ent, 201)
        ent_id = json.loads(ent_raw)["entry"]["id"]

        # 2. Provider 1: local_folder (test + upload + rotation + restore)
        cloud_dir = Path(tempfile.mkdtemp(prefix="medya_cloud_dir_"))
        try:
            self.req("PUT", "/api/backup/cloud/settings", {
                "settings": {
                    "risk_accepted": True,
                    "enabled": True,
                    "provider": "local_folder",
                    "folder_path": str(cloud_dir),
                    "keep_last": 2,
                }
            })
            st_t, _, _ = self.req("POST", "/api/backup/cloud/test")
            self.assertEqual(st_t, 200)
            st_u, _, u_raw = self.req("POST", "/api/backup/cloud/upload")
            self.assertEqual(st_u, 200)
            self.assertTrue((cloud_dir / "medya-gunlugu-latest.json").is_file())

            # Delete entry locally and restore from local_folder backup
            self.req("DELETE", f"/api/entries/{ent_id}")
            st_r, _, r_raw = self.req("POST", "/api/backup/cloud/restore", {"mode": "merge"})
            self.assertEqual(st_r, 200)
            self.assertGreaterEqual(json.loads(r_raw)["imported"], 1)
            _, _, all_e = self.req("GET", "/api/entries")
            self.assertTrue(any(e["title"] == "Cloud Backup Roundtrip Game" for e in json.loads(all_e)["entries"]))
        finally:
            shutil.rmtree(cloud_dir, ignore_errors=True)

        # 3. Mock server for WebDAV, GitHub Gist, Custom HTTP & Google Drive OAuth2 + Upload + Restore
        store: dict[str, bytes] = {}
        auth_seen: dict[str, str] = {}

        class CloudMockHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_PROPFIND(self):
                auth_seen["webdav"] = self.headers.get("Authorization", "")
                self.send_response(207)
                self.end_headers()

            def do_HEAD(self):
                auth_seen["custom_head"] = self.headers.get("Authorization", "")
                self.send_response(200)
                self.end_headers()

            def do_PUT(self):
                length = int(self.headers.get("Content-Length", "0"))
                data = self.rfile.read(length)
                if self.path.startswith("/webdav/"):
                    auth_seen["webdav_put"] = self.headers.get("Authorization", "")
                    store["webdav"] = data
                elif self.path.startswith("/custom"):
                    auth_seen["custom_put"] = self.headers.get("Authorization", "")
                    store["custom"] = data
                self.send_response(201)
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                data = self.rfile.read(length)
                if self.path == "/gh/gists":
                    auth_seen["gist"] = self.headers.get("Authorization", "")
                    parsed = json.loads(data.decode("utf-8"))
                    content = parsed["files"]["medya-gunlugu-yedek.json"]["content"]
                    store["gist"] = content.encode("utf-8")
                    body = json.dumps({"id": "gist_abc_123"}).encode("utf-8")
                    self.send_response(201)
                elif self.path == "/google/token":
                    body = json.dumps({"access_token": "GD_AT_99", "refresh_token": "GD_RT_88", "expires_in": 3600}).encode("utf-8")
                    self.send_response(200)
                elif self.path == "/gdrive/files":
                    body = json.dumps({"id": "gd_folder_1", "name": "Medya Gunlugu Yedekleri"}).encode("utf-8")
                    self.send_response(200)
                elif self.path.startswith("/gdrive_upload/files"):
                    # Extract JSON part from multipart/related body
                    parts = data.split(b"\r\n\r\n")
                    if len(parts) >= 3:
                        raw_part = parts[2].split(b"\r\n--")[0]
                        store["gdrive"] = raw_part
                    body = json.dumps({"id": "gd_file_1", "name": "medya-gunlugu-yedek.json"}).encode("utf-8")
                    self.send_response(200)
                else:
                    body = b"{}"
                    self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_PATCH(self):
                length = int(self.headers.get("Content-Length", "0"))
                data = self.rfile.read(length)
                if self.path.startswith("/gh/gists/"):
                    parsed = json.loads(data.decode("utf-8"))
                    store["gist"] = parsed["files"]["medya-gunlugu-yedek.json"]["content"].encode("utf-8")
                    body = json.dumps({"id": "gist_abc_123"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_GET(self):
                if self.path.startswith("/webdav/"):
                    body = store.get("webdav", b"{}")
                    self.send_response(200)
                elif self.path.startswith("/custom"):
                    body = store.get("custom", b"{}")
                    self.send_response(200)
                elif self.path == "/gh/user":
                    body = json.dumps({"login": "BackupUser"}).encode("utf-8")
                    self.send_response(200)
                elif self.path == "/gh/gists/gist_abc_123":
                    body = json.dumps({
                        "id": "gist_abc_123",
                        "files": {"medya-gunlugu-yedek.json": {"content": store.get("gist", b"{}").decode("utf-8"), "truncated": False}},
                    }).encode("utf-8")
                    self.send_response(200)
                elif self.path.startswith("/gdrive/about"):
                    body = json.dumps({"user": {"emailAddress": "tester@gmail.com"}}).encode("utf-8")
                    self.send_response(200)
                elif self.path.startswith("/gdrive/files/gd_file_1"):
                    body = store.get("gdrive", b"{}")
                    self.send_response(200)
                elif self.path.startswith("/gdrive/files/gd_folder_1"):
                    body = json.dumps({"id": "gd_folder_1", "trashed": False}).encode("utf-8")
                    self.send_response(200)
                elif self.path.startswith("/gdrive/files"):
                    if "mimeType=" in self.path:
                        body = json.dumps({"files": [{"id": "gd_folder_1", "name": "Medya Gunlugu Yedekleri"}]}).encode("utf-8")
                    else:
                        body = json.dumps({"files": [{"id": "gd_file_1", "name": "medya-gunlugu-yedek.json"}]}).encode("utf-8")
                    self.send_response(200)
                else:
                    body = b"{}"
                    self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        msrv = AppHTTPServer(("127.0.0.1", 0), CloudMockHandler)
        mp = msrv.server_address[1]
        threading.Thread(target=msrv.serve_forever, daemon=True).start()
        try:
            with patch.object(cloud_backup, "GITHUB_API_BASE", f"http://127.0.0.1:{mp}/gh"), \
                 patch.object(cloud_backup, "GOOGLE_TOKEN_URL", f"http://127.0.0.1:{mp}/google/token"), \
                 patch.object(cloud_backup, "GOOGLE_DRIVE_API", f"http://127.0.0.1:{mp}/gdrive"), \
                 patch.object(cloud_backup, "GOOGLE_DRIVE_UPLOAD_API", f"http://127.0.0.1:{mp}/gdrive_upload"):

                # 3a. WebDAV
                self.req("PUT", "/api/backup/cloud/settings", {
                    "settings": {
                        "risk_accepted": True,
                        "enabled": True,
                        "provider": "webdav",
                        "webdav_url": f"http://127.0.0.1:{mp}/webdav",
                        "webdav_username": "ncuser",
                        "webdav_password": "SUPER_WEBDAV_PASS",
                    }
                })
                self.assertEqual(self.req("POST", "/api/backup/cloud/test")[0], 200)
                self.assertEqual(self.req("POST", "/api/backup/cloud/upload")[0], 200)
                self.assertIn("Basic ", auth_seen["webdav_put"])
                self.assertEqual(self.req("POST", "/api/backup/cloud/restore", {"mode": "merge"})[0], 200)

                # 3b. GitHub Secret Gist (creates gist, persists gist_id, restores!)
                self.req("PUT", "/api/backup/cloud/settings", {
                    "settings": {"provider": "github_gist", "gist_token": "ghp_SUPER_SECRET_TOKEN", "gist_id": ""}
                })
                self.assertEqual(self.req("POST", "/api/backup/cloud/test")[0], 200)
                st_gu, _, gu_raw = self.req("POST", "/api/backup/cloud/upload")
                self.assertEqual(st_gu, 200)
                self.assertEqual(json.loads(gu_raw)["gist_id"], "gist_abc_123")
                self.assertEqual(self.req("POST", "/api/backup/cloud/restore", {"mode": "merge"})[0], 200)

                # 3c. Custom HTTP Server
                self.req("PUT", "/api/backup/cloud/settings", {
                    "settings": {
                        "provider": "custom_http",
                        "custom_url": f"http://127.0.0.1:{mp}/custom",
                        "custom_method": "PUT",
                        "custom_auth_header": "Bearer CUSTOM_SECRET_KEY",
                    }
                })
                self.assertEqual(self.req("POST", "/api/backup/cloud/test")[0], 200)
                self.assertEqual(self.req("POST", "/api/backup/cloud/upload")[0], 200)
                self.assertEqual(auth_seen["custom_put"], "Bearer CUSTOM_SECRET_KEY")
                self.assertEqual(self.req("POST", "/api/backup/cloud/restore", {"mode": "merge"})[0], 200)

                # 3d. Google Drive OAuth2 + Upload + Restore
                self.req("PUT", "/api/backup/cloud/settings", {
                    "settings": {"provider": "gdrive", "gdrive_client_id": "GD_CID_123", "gdrive_client_secret": "GD_SEC_456"}
                })
                st_gs, _, gs_raw = self.req("POST", "/api/backup/cloud/gdrive/start", {"open_browser": False})
                self.assertEqual(st_gs, 200)
                gd_state = json.loads(gs_raw)["state"]
                st_gcb, _, gcb_html = self.req("GET", f"/api/backup/cloud/gdrive/callback?code=GD_CODE_1&state={gd_state}")
                self.assertEqual(st_gcb, 200)
                self.assertIn("tester@gmail.com", gcb_html.decode("utf-8"))
                self.assertEqual(self.req("POST", "/api/backup/cloud/test")[0], 200)
                self.assertEqual(self.req("POST", "/api/backup/cloud/upload")[0], 200)
                self.assertEqual(self.req("POST", "/api/backup/cloud/restore", {"mode": "merge"})[0], 200)

                # 4. Full JSON export redacts ALL cloud secrets & forces enabled=False!
                _, _, exp_raw = self.req("GET", "/api/export")
                exp_cb = json.loads(exp_raw)["settings"]["cloud_backup_settings"]
                self.assertFalse(exp_cb["enabled"])
                for sk in ("gdrive_client_id", "gdrive_client_secret", "gdrive_access_token", "gdrive_refresh_token", "webdav_password", "gist_token", "custom_auth_header"):
                    self.assertEqual(exp_cb[sk], "", f"Secret {sk} leaked in backup export!")

                # 5. Clear secrets disables feature cleanly
                self.req("PUT", "/api/backup/cloud/settings", {"settings": {"clear_secrets": True}})
                _, _, fin_raw = self.req("GET", "/api/backup/cloud/settings")
                self.assertFalse(json.loads(fin_raw)["settings"]["enabled"])
        finally:
            msrv.shutdown()
            msrv.server_close()

    def test_28_drama_scandal_tracker(self) -> None:
        # 1. Create a YouTube apology video entry to link via related_entry_id
        st_yt, _, yt_raw = self.req(
            "POST",
            "/api/entries",
            {
                "title": "Kanal X — 40 Dakikalık Özür Videosu",
                "category": "youtube",
                "status": "completed",
                "platform_meta": "Kanal X",
                "source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "rating": 2.5,
            },
        )
        self.assertEqual(st_yt, 201)
        yt_id = json.loads(yt_raw)["entry"]["id"]

        # 2. Create a Drama dossier
        st_d, _, d_raw = self.req(
            "POST",
            "/api/dramas",
            {
                "title": "Kanal X Sponsorluk Skandalı",
                "summary": "Gizli sponsorluk iddiası sonrası büyüyen tartışma.",
                "platform": "youtube",
                "parties": "Kanal X, Eleştirmen Y",
                "status": "ongoing",
                "severity": 4,
                "start_date": "2026-06-10",
                "tags": "YouTube, Sponsor, Özür",
                "favorite": True,
            },
        )
        self.assertEqual(st_d, 201)
        drama_id = json.loads(d_raw)["drama"]["id"]

        # 3. Add timeline events across stages (including multi-sources, unsafe URL filtering, screenshots & linked YouTube video)
        st_e1, _, e1_raw = self.req(
            "POST",
            f"/api/dramas/{drama_id}/events",
            {
                "stage": "origin",
                "title": "İfşa videosu yayınlandı",
                "event_date": "2026-06-10",
                "description": "Eleştirmen Y belgeleri paylaştı.",
                "sources": [
                    {"label": "İfşa Videosu", "url": "https://www.youtube.com/watch?v=abc123"},
                    {"label": "XSS denemesi", "url": "javascript:alert(1)"},
                ],
                "screenshots": [
                    {"url": "/api/covers/test_proof_1.jpg", "caption": "Silinen tweet"},
                    {"url": "https://example.com/proof2.png", "caption": "Sözleşme ekran görüntüsü"},
                ],
            },
        )
        self.assertEqual(st_e1, 201)
        ev1 = json.loads(e1_raw)["event"]
        self.assertEqual(len(ev1["sources"]), 1)  # javascript: URL stripped!
        self.assertEqual(len(ev1["screenshots"]), 2)

        st_e2, _, e2_raw = self.req(
            "POST",
            f"/api/dramas/{drama_id}/events",
            {
                "stage": "response",
                "title": "Özür videosu geldi",
                "event_date": "2026-06-14",
                "description": "04:20 kısmında iddiaları reddetti.",
                "related_entry_id": yt_id,
                "sources": [{"label": "YouTube", "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}],
            },
        )
        self.assertEqual(st_e2, 201)
        ev2 = json.loads(e2_raw)["event"]
        self.assertEqual(ev2["related_entry_id"], yt_id)
        self.assertEqual(ev2["related_entry"]["title"], "Kanal X — 40 Dakikalık Özür Videosu")

        # Side development + two conclusions (latest must win in highlighted box)
        self.assertEqual(
            self.req("POST", f"/api/dramas/{drama_id}/events", {
                "stage": "side_dev",
                "title": "Sponsor marka anlaşmayı askıya aldı",
                "event_date": "2026-06-16",
            })[0],
            201,
        )
        self.assertEqual(
            self.req("POST", f"/api/dramas/{drama_id}/events", {
                "stage": "conclusion",
                "title": "İlk kapanış açıklaması",
                "event_date": "2026-06-18",
                "description": "Geçici ara verdiğini duyurdu.",
            })[0],
            201,
        )
        st_c2, _, c2_raw = self.req(
            "POST",
            f"/api/dramas/{drama_id}/events",
            {
                "stage": "conclusion",
                "title": "Resmi geri adım ve bağış",
                "event_date": "2026-06-25",
                "description": "Tüm gelir bağışlandı ve olay kapandı.",
            },
        )
        self.assertEqual(st_c2, 201)
        c2_id = json.loads(c2_raw)["event"]["id"]

        # 4. Verify detail endpoint: stage_counts, latest_conclusion, related_entry, chronological order
        st_det, _, det_raw = self.req("GET", f"/api/dramas/{drama_id}")
        self.assertEqual(st_det, 200)
        det = json.loads(det_raw)
        self.assertEqual(det["drama"]["end_date"], "2026-06-18")  # auto-filled on first conclusion
        self.assertEqual(det["stage_counts"]["origin"], 1)
        self.assertEqual(det["stage_counts"]["response"], 1)
        self.assertEqual(det["stage_counts"]["conclusion"], 2)
        self.assertEqual(det["stage_counts"]["side_dev"], 1)
        self.assertEqual(det["drama"]["filled_core_stages"], 3)
        self.assertEqual(det["latest_conclusion"]["id"], c2_id)
        self.assertEqual(det["latest_conclusion"]["title"], "Resmi geri adım ve bağış")
        self.assertEqual(len(det["events"]), 5)

        # 5. Update drama status + event
        self.assertEqual(self.req("PUT", f"/api/dramas/{drama_id}", {"status": "resolved", "severity": 5})[0], 200)
        self.assertEqual(self.req("PUT", f"/api/drama-events/{ev1['id']}", {"title": "İfşa videosu yayınlandı (Güncel)"})[0], 200)

        # 6. Markdown export
        st_md, _, md_raw = self.req("GET", f"/api/dramas/{drama_id}/export-markdown?format=json")
        self.assertEqual(st_md, 200)
        md_res = json.loads(md_raw)
        self.assertIn("Kanal X Sponsorluk Skandalı", md_res["markdown"])
        self.assertIn("Olay Nasıl Sonuçlandı?", md_res["markdown"])
        self.assertIn("Resmi geri adım ve bağış", md_res["markdown"])
        self.assertIn("Kanal X — 40 Dakikalık Özür Videosu", md_res["markdown"])

        # 7. Calendar heatmap integration (drama_days)
        st_cal, _, cal_raw = self.req("GET", "/api/calendar?year=2026")
        self.assertEqual(st_cal, 200)
        cal_data = json.loads(cal_raw)
        self.assertIn("2026-06-10", cal_data["drama_days"])
        self.assertIn("2026-06-25", cal_data["drama_days"])
        self.assertEqual(cal_data["drama_days"]["2026-06-25"][0]["drama_id"], drama_id)

        # 8. Awards & Tier List accept "drama:<id>" references cleanly
        drama_ref = f"drama:{drama_id}"
        st_aw, _, _ = self.req(
            "PUT",
            "/api/awards",
            {
                "list_key": "year:2026",
                "title": "2026 Ödülleri",
                "awards": [{"id": "aw_dr", "title": "Yılın Draması", "icon": "🔥", "winner_id": drama_ref, "nominee_ids": [yt_id]}],
            },
        )
        self.assertEqual(st_aw, 200)
        _, _, aw_get = self.req("GET", "/api/awards?key=year:2026")
        self.assertEqual(json.loads(aw_get)["awards"][0]["winner_id"], drama_ref)

        st_tl, _, _ = self.req(
            "PUT",
            "/api/tierlist",
            {"list_key": "2026:drama:all", "title": "2026 Drama Tier List", "placements": {"S": [drama_ref]}},
        )
        self.assertEqual(st_tl, 200)

        # 9. Full JSON Export v7 + Replace Import preserves dramas, events, related_entry_id & remaps drama:<id>
        st_ex, _, ex_raw = self.req("GET", "/api/export")
        self.assertEqual(st_ex, 200)
        bundle = json.loads(ex_raw)
        self.assertEqual(bundle["version"], 7)
        self.assertGreaterEqual(len(bundle["dramas"]), 1)
        self.assertGreaterEqual(len(bundle["drama_events"]), 5)

        st_imp, _, imp_raw = self.req("POST", "/api/import", {"mode": "replace", "data": bundle})
        self.assertEqual(st_imp, 200)
        self.assertGreaterEqual(json.loads(imp_raw)["imported_dramas"], 1)

        _, _, list_after = self.req("GET", "/api/dramas")
        dramas_after = json.loads(list_after)["dramas"]
        found_after = [d for d in dramas_after if d["title"] == "Kanal X Sponsorluk Skandalı"]
        self.assertEqual(len(found_after), 1)
        new_did = found_after[0]["id"]
        _, _, det_after_raw = self.req("GET", f"/api/dramas/{new_did}")
        det_after = json.loads(det_after_raw)
        self.assertEqual(len(det_after["events"]), 5)
        linked_after = [e for e in det_after["events"] if e["stage"] == "response"][0]
        self.assertIsNotNone(linked_after["related_entry"])
        self.assertEqual(linked_after["related_entry"]["title"], "Kanal X — 40 Dakikalık Özür Videosu")

        # Awards & Tierlist drama:<id> remapped cleanly to new_did
        _, _, aw_after = self.req("GET", "/api/awards?key=year:2026")
        self.assertEqual(json.loads(aw_after)["awards"][0]["winner_id"], f"drama:{new_did}")
        _, _, tl_after = self.req("GET", "/api/tierlist?key=2026:drama:all")
        self.assertEqual(json.loads(tl_after)["placements"]["S"], [f"drama:{new_did}"])

        # 10. Delete single event + cascade delete drama
        del_ev_id = det_after["events"][0]["id"]
        self.assertEqual(self.req("DELETE", f"/api/drama-events/{del_ev_id}")[0], 200)
        self.assertEqual(self.req("DELETE", f"/api/dramas/{new_did}")[0], 200)
        with self.assertRaises(urllib.error.HTTPError) as ctx404:
            self.req("GET", f"/api/dramas/{new_did}")
        self.assertEqual(ctx404.exception.code, 404)

    def test_29_genres_normalization_fetch_endpoint_and_card_meta(self) -> None:
        from backend.services import search as search_svc

        # 1. Turkish genre normalizer + deduplication + utility skipping
        norm = search_svc.normalize_genres([
            {"description": "Action"},
            {"description": "Simulation"},
            {"description": "Early Access"},
            "Action",
            "Role-Playing",
            "Flight",
        ])
        self.assertEqual(norm, ["Aksiyon", "Simülasyon", "RPG", "Uçuş"])

        # 2. Mocked POST /api/genres/fetch
        with unittest.mock.patch.object(
            search_svc,
            "search_online_media",
            return_value=[
                {"title": "Ace Combat 8", "genres": ["Aksiyon", "Simülasyon", "Uçuş"], "release_source": "Steam"}
            ],
        ):
            st, _, raw = self.req("POST", "/api/genres/fetch", {"category": "game", "title": "Ace Combat 8"})
            self.assertEqual(st, 200)
            body = json.loads(raw)
            self.assertTrue(body["ok"])
            self.assertEqual(body["genres"], ["Aksiyon", "Simülasyon", "Uçuş"])
            self.assertEqual(body["tags"], "Aksiyon, Simülasyon, Uçuş")
            self.assertEqual(body["source"], "Steam")

        # 3. Entry create/update stores both platform_meta and tags cleanly
        st_c, _, c_raw = self.req(
            "POST",
            "/api/entries",
            {
                "title": "Ace Combat 8: Wings of Theve",
                "category": "game",
                "status": "completed",
                "platform_meta": "PS5",
                "tags": "Aksiyon, Simülasyon, Uçuş",
                "rating": 9.5,
            },
        )
        self.assertEqual(st_c, 201)
        ent = json.loads(c_raw)["entry"]
        self.assertEqual(ent["platform_meta"], "PS5")
        self.assertEqual(ent["tags"], "Aksiyon, Simülasyon, Uçuş")
        self.assertEqual(self.req("DELETE", f"/api/entries/{ent['id']}")[0], 200)

    def test_30_advanced_review_and_hltb(self) -> None:
        from backend.services import hltb as hltb_svc

        # 1. HLTB parser converts seconds -> hours and prioritizes exact title match
        sample_hltb = {
            "data": [
                {"game_id": 99999, "game_name": "Elden Ring: Shadow of the Erdtree", "comp_main": 93600, "comp_plus": 133200, "comp_100": 180000, "release_world": 2024},
                {"game_id": 68151, "game_name": "Elden Ring", "comp_main": 214200, "comp_plus": 360000, "comp_100": 482400, "release_world": 2022},
            ]
        }
        parsed = hltb_svc.parse_hltb_rows(sample_hltb, "Elden Ring")
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["game_name"], "Elden Ring")
        self.assertEqual(parsed[0]["main_hours"], 59.5)
        self.assertEqual(parsed[0]["main_extra_hours"], 100.0)
        self.assertEqual(parsed[0]["completionist_hours"], 134.0)
        self.assertEqual(parsed[0]["hltb_url"], "https://howlongtobeat.com/game/68151")

        # 2. Mocked POST /api/hltb/fetch success + graceful failure fallback
        with unittest.mock.patch.object(hltb_svc, "_discover_hltb_endpoint_and_token", return_value=("/api/search", "tok")), \
             unittest.mock.patch.object(hltb_svc, "_http_post_json", return_value=sample_hltb):
            st_h, _, h_raw = self.req("POST", "/api/hltb/fetch", {"title": "Elden Ring"})
            self.assertEqual(st_h, 200)
            h_res = json.loads(h_raw)
            self.assertTrue(h_res["found"])
            self.assertEqual(h_res["best"]["hltb_id"], 68151)

        with unittest.mock.patch.object(hltb_svc, "_discover_hltb_endpoint_and_token", return_value=("/api/search", "")), \
             unittest.mock.patch.object(hltb_svc, "_http_post_json", side_effect=OSError("offline")):
            st_hf, _, hf_raw = self.req("POST", "/api/hltb/fetch", {"title": "Unknown Game"})
            self.assertEqual(st_hf, 200)
            self.assertFalse(json.loads(hf_raw)["found"])

        # 3. Entry create/update persists full advanced review & strips unsafe OST URLs
        adv_review = {
            "hltb": {
                "main_hours": 59.5,
                "main_extra_hours": 100.0,
                "completionist_hours": 134.0,
                "playstyle": "main_extra",
                "game_name": "Elden Ring",
                "hltb_id": 68151,
                "hltb_url": "https://howlongtobeat.com/game/68151",
                "source": "HowLongToBeat",
            },
            "sub_ratings": {
                "gameplay": 9.5,
                "visuals": 9.5,
                "art_style": 10.0,
                "music": 9.5,
                "bosses": 9.5,
            },
            "play_profile": {
                "difficulty": "Tek Zorluk (Souls)",
                "completion_type": "%100 / Platin",
                "dlc_included": True,
                "dlc_note": "Shadow of the Erdtree",
            },
            "custom_criteria": [
                {"id": "cc_coop", "icon": "🤝", "label": "Co-op & Replay", "score": 9.0}
            ],
            "structure_mode": "bosses",
            "highlights": [
                {
                    "id": "hl_malenia",
                    "kind": "boss",
                    "name": "Malenia, Blade of Miquella",
                    "rating": 10.0,
                    "difficulty": "Çok Zor",
                    "attempts": 42,
                    "favorite": True,
                    "comment": "İkinci fazı ve atmosferi unutulmaz.",
                }
            ],
            "soundtracks": [
                {
                    "id": "ost_1",
                    "title": "The Final Battle",
                    "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    "note": "Ana tema girince tüyler diken diken.",
                    "favorite": True,
                },
                {
                    "id": "ost_bad",
                    "title": "Bad Link Track",
                    "url": "javascript:alert(1)",
                    "note": "",
                    "favorite": False,
                },
            ],
        }
        st_e, _, e_raw = self.req(
            "POST",
            "/api/entries",
            {
                "title": "Elden Ring Advanced Test",
                "category": "game",
                "status": "completed",
                "progress_current": 112,
                "progress_total": 100,
                "rating": 9.5,
                "review": adv_review,
            },
        )
        self.assertEqual(st_e, 201)
        ent = json.loads(e_raw)["entry"]
        rev = ent["review"]
        self.assertEqual(rev["hltb"]["main_extra_hours"], 100.0)
        self.assertEqual(rev["sub_ratings"]["art_style"], 10.0)
        self.assertEqual(rev["highlights"][0]["attempts"], 42)
        self.assertEqual(rev["soundtracks"][0]["url"], "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(rev["soundtracks"][1]["url"], "")  # javascript: stripped!

        # 4. Full JSON Backup Export & Replace Import preserves advanced review data
        _, _, ex_raw = self.req("GET", "/api/export")
        bundle = json.loads(ex_raw)
        self.assertEqual(self.req("POST", "/api/import", {"mode": "replace", "data": bundle})[0], 200)
        _, _, list_raw = self.req("GET", "/api/entries")
        found = [x for x in json.loads(list_raw)["entries"] if x["title"] == "Elden Ring Advanced Test"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["review"]["hltb"]["hltb_id"], 68151)
        self.assertEqual(found[0]["review"]["play_profile"]["difficulty"], "Tek Zorluk (Souls)")
        self.assertTrue(found[0]["review"]["play_profile"]["dlc_included"])
        self.assertEqual(found[0]["review"]["custom_criteria"][0]["label"], "Co-op & Replay")
        self.assertEqual(found[0]["review"]["highlights"][0]["name"], "Malenia, Blade of Miquella")
        self.assertEqual(found[0]["review"]["soundtracks"][0]["title"], "The Final Battle")
        self.assertEqual(self.req("DELETE", f"/api/entries/{found[0]['id']}")[0], 200)

        # 5. Anime Episode favorite, per-episode sub-ratings, tags, spoiler & OP/ED/OST persistence + backup
        st_an, _, an_raw = self.req(
            "POST",
            "/api/entries",
            {
                "title": "Frieren Episode Studio Test",
                "category": "anime",
                "status": "completed",
                "review": {
                    "soundtracks": [
                        {"id": "op1", "kind": "op", "title": "Yuusha — YOASOBI", "url": "https://youtu.be/OIBODIPC_8Y", "note": "OP 1", "favorite": True}
                    ]
                },
            },
        )
        self.assertEqual(st_an, 201)
        an_id = json.loads(an_raw)["entry"]["id"]

        st_ep, _, ep_raw = self.req(
            "PUT",
            f"/api/entries/{an_id}/episodes/upsert",
            {
                "season": 1,
                "episode_number": 9,
                "title": "Aura the Guillotine",
                "rating": 9.5,
                "watched": True,
                "is_favorite": True,
                "sub_ratings": {"story": 9.5, "animation": 10.0, "music": 9.5, "emotion": 9.5},
                "tags": "İkonik Sahne, Aksiyon",
                "is_spoiler": True,
                "note": "Frieren'in mana gizleme hamlesi!",
            },
        )
        self.assertEqual(st_ep, 200)
        ep9 = json.loads(ep_raw)["episodes"][0]
        self.assertTrue(ep9["is_favorite"])
        self.assertTrue(ep9["is_spoiler"])
        self.assertEqual(ep9["sub_ratings"]["animation"], 10.0)
        self.assertEqual(ep9["tags"], "İkonik Sahne, Aksiyon")

        # Backup & restore preserves new episode fields & Anime OP/ED/OST
        _, _, ex2_raw = self.req("GET", "/api/export")
        self.assertEqual(self.req("POST", "/api/import", {"mode": "replace", "data": json.loads(ex2_raw)})[0], 200)
        _, _, list2_raw = self.req("GET", "/api/entries")
        an_after = [x for x in json.loads(list2_raw)["entries"] if x["title"] == "Frieren Episode Studio Test"][0]
        self.assertEqual(an_after["review"]["soundtracks"][0]["kind"], "op")
        _, _, eps_after_raw = self.req("GET", f"/api/entries/{an_after['id']}/episodes")
        ep9_after = json.loads(eps_after_raw)["episodes"][0]
        self.assertTrue(ep9_after["is_favorite"])
        self.assertTrue(ep9_after["is_spoiler"])
        self.assertEqual(ep9_after["sub_ratings"]["story"], 9.5)
        self.assertEqual(ep9_after["tags"], "İkonik Sahne, Aksiyon")
        self.assertEqual(self.req("DELETE", f"/api/entries/{an_after['id']}")[0], 200)

    def test_31_app_preferences_and_i18n_persistence(self) -> None:
        # 1. Default preferences
        st0, _, raw0 = self.req("GET", "/api/settings/preferences")
        self.assertEqual(st0, 200)
        p0 = json.loads(raw0)["preferences"]
        self.assertEqual(p0["language"], "tr")
        self.assertEqual(p0["theme"], "dark")
        self.assertTrue(p0["confirm_delete"])

        # 2. Save EN + Light/OLED + Compact + ISO + 5-star + Startup view + invalid values sanitized
        st1, _, raw1 = self.req(
            "PUT",
            "/api/settings/preferences",
            {
                "preferences": {
                    "language": "en",
                    "theme": "oled",
                    "card_density": "compact",
                    "font_scale": "large",
                    "reduce_motion": True,
                    "startup_view": "dramas",
                    "default_library_mode": "table",
                    "default_library_sort": "rating_desc",
                    "date_format": "iso",
                    "rating_scale": "five",
                    "confirm_delete": False,
                }
            },
        )
        self.assertEqual(st1, 200)
        p1 = json.loads(raw1)["preferences"]
        self.assertEqual(p1["language"], "en")
        self.assertEqual(p1["theme"], "oled")
        self.assertEqual(p1["card_density"], "compact")
        self.assertEqual(p1["font_scale"], "large")
        self.assertTrue(p1["reduce_motion"])
        self.assertEqual(p1["startup_view"], "dramas")
        self.assertEqual(p1["date_format"], "iso")
        self.assertEqual(p1["rating_scale"], "five")
        self.assertFalse(p1["confirm_delete"])

        # 3. Export & Replace Import preserves app_preferences
        _, _, ex_raw = self.req("GET", "/api/export")
        bundle = json.loads(ex_raw)
        self.assertEqual(bundle["settings"]["app_preferences"]["language"], "en")
        self.assertEqual(self.req("POST", "/api/import", {"mode": "replace", "data": bundle})[0], 200)
        _, _, after_raw = self.req("GET", "/api/settings/preferences")
        self.assertEqual(json.loads(after_raw)["preferences"]["theme"], "oled")

        # 4. Reset back to TR defaults cleanly
        self.req("PUT", "/api/settings/preferences", {"preferences": {"language": "tr", "theme": "dark", "confirm_delete": True}})

    def test_32_retro_showcase_themes_css_files_and_portable_export(self) -> None:
        # 1. All 4 new retro showcase themes are discovered alongside the original 3 built-ins
        st, _, raw = self.req("GET", "/api/plugins")
        self.assertEqual(st, 200)
        plist = {p["id"]: p for p in json.loads(raw)["plugins"]}
        showcase_ids = [
            "pastel-90s-os",
            "win95-classic",
            "crt-p31-green",
            "amber-mainframe",
            "manga-ink-print",
            "dark-academia-library",
            "frutiger-aero-2007",
            "obsidian-sovereign",
        ]
        for sid in showcase_ids:
            self.assertIn(sid, plist)
            self.assertEqual(plist[sid]["type"], "cosmetic")
            self.assertTrue(plist[sid]["showcase"])
            self.assertTrue(plist[sid]["has_style_css"])
            self.assertGreaterEqual(len(plist[sid]["cosmetic"]["preview_colors"]), 4)

        # 2. Enabling pastel-90s-os exposes style.css, active_theme_ids & custom award template
        st_on, _, on_raw = self.req("POST", "/api/plugins/pastel-90s-os/toggle", {"enabled": True})
        self.assertEqual(st_on, 200)
        b1 = json.loads(on_raw)["bundle"]
        self.assertEqual(b1["active_theme_ids"], ["pastel-90s-os"])
        self.assertTrue(any(s["plugin_id"] == "pastel-90s-os" and s["url"].endswith("/style.css") for s in b1["ui_styles"]))
        self.assertIn("pastel-90s-os:pastel_90s_cozy", b1["presets"]["award_templates"])

        # 3. Switching to win95-classic auto-disables previous exclusive theme
        st_w95, _, w95_raw = self.req("POST", "/api/plugins/win95-classic/toggle", {"enabled": True})
        self.assertEqual(st_w95, 200)

        # 3b. Flagship Obsidian Sovereign theme: CSS, SVG cursor & gala award template serve cleanly
        st_obs, _, obs_raw = self.req("POST", "/api/plugins/obsidian-sovereign/toggle", {"enabled": True})
        self.assertEqual(st_obs, 200)
        b_obs = json.loads(obs_raw)["bundle"]
        self.assertEqual(b_obs["active_theme_ids"], ["obsidian-sovereign"])
        self.assertIn("obsidian-sovereign:sovereign_gala", b_obs["presets"]["award_templates"])
        st_cur, ct_cur, cur_bytes = self.req("GET", "/api/plugins/obsidian-sovereign/assets/assets/cursor-sovereign.svg")
        self.assertEqual(st_cur, 200)
        self.assertIn(b"<svg", cur_bytes)
        st_w95_back, _, w95_raw = self.req("POST", "/api/plugins/win95-classic/toggle", {"enabled": True})
        self.assertEqual(st_w95_back, 200)
        b2 = json.loads(w95_raw)["bundle"]
        self.assertEqual(b2["active_theme_ids"], ["win95-classic"])
        self.assertNotIn("pastel-90s-os:pastel_90s_cozy", b2["presets"]["award_templates"])
        self.assertIn("win95-classic:win95_pc_classics", b2["presets"]["award_templates"])

        # 4. External style.css and SVG cursor assets serve with proper MIME types
        st_css, ct_css, css_bytes = self.req("GET", "/api/plugins/crt-p31-green/assets/style.css")
        self.assertEqual(st_css, 200)
        self.assertIn("text/css", ct_css)
        self.assertIn(b"pl-theme-crt-p31-green", css_bytes)

        st_svg1, ct_svg1, svg1 = self.req("GET", "/api/plugins/crt-p31-green/assets/assets/cursor-green.svg")
        self.assertEqual(st_svg1, 200)
        self.assertIn("svg", ct_svg1)
        self.assertIn(b"#33ff66", svg1)

        st_svg2, ct_svg2, svg2 = self.req("GET", "/api/plugins/amber-mainframe/assets/assets/cursor-amber.svg")
        self.assertEqual(st_svg2, 200)
        self.assertIn("svg", ct_svg2)
        self.assertIn(b"#ffb000", svg2)

        st_svg3, ct_svg3, svg3 = self.req("GET", "/api/plugins/manga-ink-print/assets/assets/cursor-nib.svg")
        self.assertEqual(st_svg3, 200)
        self.assertIn("svg", ct_svg3)
        self.assertIn(b"#e11d48", svg3)

        # Verify Frutiger Aero & Dark Academia external styles serve cleanly
        st_aero, _, aero_css = self.req("GET", "/api/plugins/frutiger-aero-2007/assets/style.css")
        self.assertEqual(st_aero, 200)
        self.assertIn(b"pl-theme-frutiger-aero-2007", aero_css)
        st_da, _, da_css = self.req("GET", "/api/plugins/dark-academia-library/assets/style.css")
        self.assertEqual(st_da, 200)
        self.assertIn(b"pl-theme-dark-academia-library", da_css)

        # 5. Portable single-file JSON export embeds external style.css automatically
        st_exp, _, exp_raw = self.req("GET", "/api/plugins/win95-classic/export")
        self.assertEqual(st_exp, 200)
        exp_obj = json.loads(exp_raw)
        self.assertEqual(exp_obj["id"], "win95-classic")
        self.assertNotIn("css_files", exp_obj)
        self.assertIn("pl-theme-win95-classic", exp_obj.get("custom_css", ""))

        # 6. Disabling theme clears active_theme_ids & ui_styles cleanly
        st_off, _, off_raw = self.req("POST", "/api/plugins/win95-classic/toggle", {"enabled": False})
        self.assertEqual(st_off, 200)
        b_off = json.loads(off_raw)["bundle"]
        self.assertEqual(b_off["active_theme_ids"], [])
        self.assertEqual(b_off["ui_styles"], [])

    def test_33_novelupdates_and_webnovel_book_search(self) -> None:
        from backend.services import search as search_svc

        # 1. NovelUpdates is included in default book search engines
        book_engines = config.DEFAULT_SEARCH_ENGINES["book"]
        nu_engs = [e for e in book_engines if e["id"] == "se_novelupdates"]
        self.assertEqual(len(nu_engs), 1)
        self.assertIn("novelupdates.com", nu_engs[0]["url"])
        self.assertIn("%s", nu_engs[0]["url"])

        # 2. Slug extraction from pasted NovelUpdates series URL
        self.assertEqual(
            search_svc.extract_novelupdates_slug("https://www.novelupdates.com/series/lord-of-the-mysteries/"),
            "lord of the mysteries",
        )
        self.assertEqual(search_svc.extract_novelupdates_slug("regular book title"), "")

        # 3. NovelUpdates search HTML parser extracts title, cover, genres, chapters & year
        sample_nu_search = """
        <div class="search_main_box_nu">
          <div class="search_img_nu"><img src="https://cdn.novelupdates.com/images/2020/01/lotm.jpg" /></div>
          <div class="search_body_nu">
            <div class="search_title"><a href="https://www.novelupdates.com/series/lord-of-the-mysteries/">Lord of the Mysteries</a></div>
            <div class="search_stats"><span>1432 Chapters</span><span>2018</span></div>
            <div class="search_genre"><a class="gennew search">Fantasy</a><a class="gennew search">Mystery</a></div>
            With the rising tide of steam power and machinery, who can come close to being a Beyonder?
          </div>
        </div>
        """
        parsed_search = search_svc.parse_novelupdates_search_html(sample_nu_search)
        self.assertEqual(len(parsed_search), 1)
        self.assertEqual(parsed_search[0]["title"], "Lord of the Mysteries")
        self.assertEqual(parsed_search[0]["progress_total"], 1432)
        self.assertEqual(parsed_search[0]["progress_unit"], "bölüm")
        self.assertEqual(parsed_search[0]["release_source"], "NovelUpdates")
        self.assertIn("Fantastik", parsed_search[0]["genres"])
        self.assertIn("Gizem", parsed_search[0]["genres"])

        # 4. Direct NovelUpdates series page parser + Cloudflare challenge rejection
        sample_nu_page = """
        <div class="seriestitlenu">Omniscient Reader&#039;s Viewpoint</div>
        <div class="seriesimg"><img src="https://cdn.novelupdates.com/images/2019/05/orv.jpg" /></div>
        <div id="editdescription"><p>Only I know the end of this world.</p></div>
        <div id="edityear">2018</div>
        <div id="showauthors">sing N song</div>
        <div id="seriesgenre"><a>Action</a><a>Adventure</a><a>Fantasy</a></div>
        <div>551 Chapters</div>
        """
        parsed_page = search_svc.parse_novelupdates_series_html(
            sample_nu_page, "https://www.novelupdates.com/series/omniscient-readers-viewpoint/"
        )
        self.assertIsNotNone(parsed_page)
        self.assertEqual(parsed_page["title"], "Omniscient Reader's Viewpoint")
        self.assertEqual(parsed_page["platform_meta"], "sing N song")
        self.assertEqual(parsed_page["progress_total"], 551)
        self.assertIn("Aksiyon", parsed_page["genres"])

        self.assertEqual(search_svc.parse_novelupdates_search_html("<title>Just a moment...</title>"), [])
        self.assertIsNone(search_svc.parse_novelupdates_series_html("<div>cf-browser-verification</div>"))

        # 5. Book search combines NovelUpdates URL slug -> AniList NOVEL fallback + fixed Open Library seamlessly
        with unittest.mock.patch.object(search_svc, "_fetch_novelupdates", return_value=[]), \
             unittest.mock.patch.object(
                 search_svc,
                 "_fetch_anilist_search",
                 return_value=[
                     {
                         "title": "Lord of the Mysteries",
                         "subtitle": "2018 · Web / Light Novel",
                         "cover_url": "https://s4.anilist.co/file/anilistcdn/media/manga/cover/large/lotm.jpg",
                         "fallback_cover_urls": [],
                         "orientation": "vertical",
                         "progress_total": 1432,
                         "progress_unit": "bölüm",
                         "platform_meta": "NovelUpdates / Light Novel",
                         "synopsis": "Steam power and Beyonder mysteries.",
                         "genres": ["Fantastik", "Gizem"],
                         "external_id": "",
                         "release_date": "2018-04-01",
                         "release_date_exact": True,
                         "release_date_label": "",
                         "release_date_kind": "release",
                         "release_source": "AniList",
                         "original_release_date": "2018-04-01",
                     }
                 ],
             ) as mock_al, \
             unittest.mock.patch.object(
                 media_utils,
                 "fetch_url_bytes",
                 side_effect=[
                     (json.dumps({"items": []}).encode("utf-8"), "application/json"),
                     (json.dumps({"docs": [{"title": "Lord of the Mysteries", "author_name": ["Cuttlefish"], "cover_i": 12345, "first_publish_year": 2018, "subject": ["Fantasy"]}]}).encode("utf-8"), "application/json"),
                 ],
             ):
            hits = search_svc.search_online_media("book", "https://www.novelupdates.com/series/lord-of-the-mysteries/")
            mock_al.assert_called_once_with("lord of the mysteries", "MANGA", format_filter="NOVEL")
            self.assertGreaterEqual(len(hits), 1)
            self.assertEqual(hits[0]["title"], "Lord of the Mysteries")
            self.assertEqual(hits[0]["progress_unit"], "bölüm")

    def test_34_android_embedded_server_and_project_contract(self) -> None:
        import os
        from backend import android_entry, router

        repo_root = Path(__file__).resolve().parent.parent
        # 1. resolve_runtime_paths honors Android / MEDYA_DATA_DIR / MEDYA_BUNDLE_DIR cleanly
        tmp_data = Path(tempfile.mkdtemp(prefix="medya_android_test_"))
        orig_env = {k: os.environ.get(k) for k in ("MEDYA_DATA_DIR", "MEDYA_BUNDLE_DIR", "MEDYA_ANDROID")}
        orig_data_dir = config.DATA_DIR
        orig_bundle_dir = config.BUNDLE_DIR
        orig_server_ref = router.SERVER_REF.get("server")
        try:
            rp = config.resolve_runtime_paths(
                env={
                    "MEDYA_DATA_DIR": str(tmp_data),
                    "MEDYA_BUNDLE_DIR": str(repo_root),
                    "MEDYA_ANDROID": "1",
                }
            )
            self.assertTrue(rp["is_android"])
            self.assertEqual(rp["data_dir"], tmp_data.resolve())
            self.assertEqual(rp["bundle_dir"], repo_root.resolve())

            # 2. Boot embedded Android server live on ephemeral local port & verify endpoints
            port = android_entry.start_android_server(str(tmp_data), str(repo_root), preferred_port=0)
            self.assertGreater(port, 0)
            self.assertEqual(android_entry.get_server_port(), port)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=4) as r:
                h = json.loads(r.read())
                self.assertTrue(h["ok"])
                self.assertTrue(h["android"])
                self.assertIn(str(tmp_data.resolve()).lower(), str(h["db"]).lower())

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/manifest.json", timeout=4) as r:
                mf = json.loads(r.read())
                self.assertEqual(mf["display"], "standalone")

            ext_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/open-external",
                data=json.dumps({"url": "https://www.novelupdates.com/"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(ext_req, timeout=4) as r:
                ext_body = json.loads(r.read())
                self.assertTrue(ext_body["ok"])
                self.assertTrue(ext_body.get("android_delegate"))

            self.assertTrue(android_entry.stop_android_server())
            self.assertEqual(android_entry.get_server_port(), 0)
        finally:
            android_entry.stop_android_server()
            for k, v in orig_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            config.apply_runtime_paths(orig_data_dir, orig_bundle_dir, is_android=False)
            os.environ.pop("MEDYA_DATA_DIR", None)
            os.environ.pop("MEDYA_BUNDLE_DIR", None)
            os.environ.pop("MEDYA_ANDROID", None)
            router.SERVER_REF["server"] = orig_server_ref
            shutil.rmtree(tmp_data, ignore_errors=True)

        # 3. Verify Chaquopy Android project & GitHub Actions APK workflow contract
        required_files = [
            "android/settings.gradle.kts",
            "android/build.gradle.kts",
            "android/gradle.properties",
            "android/app/build.gradle.kts",
            "android/app/src/main/AndroidManifest.xml",
            "android/app/src/main/res/xml/network_security_config.xml",
            "android/app/src/main/java/com/medyagunlugu/app/MainActivity.kt",
            "android/README.md",
            ".github/workflows/build-android.yml",
            "static/manifest.json",
        ]
        for rel in required_files:
            self.assertTrue((repo_root / rel).is_file(), f"Missing Android port file: {rel}")

        gradle_txt = (repo_root / "android/app/build.gradle.kts").read_text(encoding="utf-8")
        self.assertIn("com.chaquo.python", gradle_txt)
        self.assertIn("syncMedyaSources", gradle_txt)
        kt_txt = (repo_root / "android/app/src/main/java/com/medyagunlugu/app/MainActivity.kt").read_text(encoding="utf-8")
        self.assertIn("backend.android_entry", kt_txt)
        self.assertIn("__medyaHandleBackPress", kt_txt)
        self.assertIn("__medyaHandleAndroidShare", kt_txt)

    def test_35_device_lan_sync_two_way_merge_media_and_security(self) -> None:
        """PC <-> Android LAN cihaz eşitleme: PIN güvenliği, akıllı tekilleştirme, Last-Write-Wins ve medya aktarımı."""
        from backend.services import device_sync

        # 1. Host default OFF
        st, _, raw = self.req("GET", "/api/sync/device/status")
        self.assertEqual(st, 200)
        s0 = json.loads(raw)
        self.assertFalse(s0["running"])

        # Seed host entry + local cover PNG
        st_e, _, e_raw = self.req("POST", "/api/entries", {
            "title": "Sync Shared RPG",
            "category": "game",
            "status": "in_progress",
            "rating": 8.0,
            "synopsis": "PC tarafindan gelen ozet.",
            "cover_url": "/api/covers/cover_sync_pc.png",
        })
        self.assertEqual(st_e, 201)
        host_eid = json.loads(e_raw)["entry"]["id"]

        # Force older updated_at so newer peer edit wins in Last-Write-Wins
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute("UPDATE entries SET updated_at = '2026-01-01 10:00:00' WHERE id = ?", (host_eid,))
                conn.commit()
            finally:
                conn.close()

        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
            b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        (config.COVERS_DIR / "cover_sync_pc.png").write_bytes(tiny_png)

        try:
            # 2. Start LAN host on ephemeral port & verify PIN + Pairing Code
            st_start, _, raw_start = self.req("POST", "/api/sync/device/host/start", {
                "port": 0,
                "device_name": "Test-PC-Host",
            })
            self.assertEqual(st_start, 200)
            hst = json.loads(raw_start)
            self.assertTrue(hst["running"])
            self.assertEqual(len(hst["pin"]), 6)
            self.assertIn("|", hst["pairing_code"])
            sync_port = hst["port"]
            old_pin = hst["pin"]

            # Rotate PIN
            st_np, _, raw_np = self.req("POST", "/api/sync/device/host/new-pin", {})
            self.assertEqual(st_np, 200)
            pin = json.loads(raw_np)["pin"]
            self.assertEqual(len(pin), 6)
            if pin == old_pin:
                _, _, raw_np2 = self.req("POST", "/api/sync/device/host/new-pin", {})
                pin = json.loads(raw_np2)["pin"]

            base_peer = f"127.0.0.1:{sync_port}"

            # 3. Security: ping requires no PIN (no sensitive data), snapshot rejects wrong PIN
            ping_res = device_sync.test_peer_connection(base_peer, "")
            self.assertTrue(ping_res["ok"])
            self.assertFalse(ping_res["authenticated"])
            self.assertEqual(ping_res["device_name"], "Test-PC-Host")

            with self.assertRaises(ValueError):
                device_sync.test_peer_connection(base_peer, "000000" if pin != "000000" else "999999")

            # Valid PIN succeeds via pairing code format
            auth_res = device_sync.test_peer_connection(f"{base_peer}|{pin}", "")
            self.assertTrue(auth_res["authenticated"])

            # 4. Pull snapshot & verify media manifest + cover binary download + path traversal rejection
            _, snap_bytes = device_sync._peer_http(f"http://{base_peer}", "/sync/snapshot", pin=pin)
            snap_payload = json.loads(snap_bytes.decode("utf-8"))
            self.assertTrue(snap_payload["ok"])
            cover_names = [c["name"] for c in snap_payload["media_manifest"]["covers"]]
            self.assertIn("cover_sync_pc.png", cover_names)

            _, dl_png = device_sync._peer_http(f"http://{base_peer}", "/sync/media/covers/cover_sync_pc.png", pin=pin)
            self.assertEqual(dl_png, tiny_png)

            with self.assertRaises(ValueError):
                device_sync._peer_http(f"http://{base_peer}", "/sync/media/covers/..%2Fsecret.png", pin=pin)
            with self.assertRaises(ValueError):
                device_sync.save_synced_media_file("covers", "bad.png", b"not-an-image-at-all")

            # 5. Apply smart_merge from simulated Phone peer (newer edit on Shared RPG + Phone-Only Anime + Episode)
            phone_snapshot = {
                "entries": [
                    {
                        "id": 9001,
                        "title": "Sync Shared RPG",
                        "category": "game",
                        "status": "completed",
                        "rating": 9.8,
                        "notes": "Telefonda bitirildi!",
                        "synopsis": "",  # Host's non-empty synopsis must be preserved!
                        "updated_at": "2026-12-20 15:00:00",
                    },
                    {
                        "id": 9002,
                        "title": "Phone Exclusive Anime",
                        "category": "anime",
                        "status": "in_progress",
                        "progress_current": 5,
                        "progress_total": 12,
                        "progress_unit": "bölüm",
                        "rating": 9.0,
                        "updated_at": "2026-12-20 16:00:00",
                    },
                ],
                "episodes": [
                    {
                        "entry_id": 9002,
                        "season": 1,
                        "episode_number": 5,
                        "title": "Phone Ep 5",
                        "rating": 9.5,
                        "watched": True,
                        "updated_at": "2026-12-20 16:05:00",
                    }
                ],
                "gifs": [],
                "calendar_events": [],
                "dramas": [],
                "drama_events": [],
                "tier_lists": [],
                "award_lists": [],
            }
            _, apply_bytes = device_sync._peer_http(
                f"http://{base_peer}",
                "/sync/apply",
                method="POST",
                pin=pin,
                json_body={"mode": "smart_merge", "snapshot": phone_snapshot},
            )
            apply_res = json.loads(apply_bytes.decode("utf-8"))
            self.assertTrue(apply_res["ok"])
            self.assertEqual(apply_res["stats"]["entries_added"], 1)
            self.assertEqual(apply_res["stats"]["entries_updated"], 1)
            self.assertEqual(apply_res["stats"]["episodes_added"], 1)

            # Re-applying the same phone snapshot must NOT duplicate anything!
            _, apply_bytes2 = device_sync._peer_http(
                f"http://{base_peer}",
                "/sync/apply",
                method="POST",
                pin=pin,
                json_body={"mode": "smart_merge", "snapshot": phone_snapshot},
            )
            apply_res2 = json.loads(apply_bytes2.decode("utf-8"))
            self.assertEqual(apply_res2["stats"]["entries_added"], 0)
            self.assertEqual(apply_res2["stats"]["entries_updated"], 0)
            self.assertEqual(apply_res2["stats"]["episodes_added"], 0)

            # Verify merged state in DB: Last-Write-Wins + non-empty synopsis preserved + zero duplicates
            _, _, all_raw = self.req("GET", "/api/entries")
            all_entries = json.loads(all_raw)["entries"]
            shared_matches = [e for e in all_entries if e["title"] == "Sync Shared RPG"]
            self.assertEqual(len(shared_matches), 1)
            self.assertEqual(shared_matches[0]["status"], "completed")
            self.assertAlmostEqual(shared_matches[0]["rating"], 9.8, places=1)
            self.assertEqual(shared_matches[0]["synopsis"], "PC tarafindan gelen ozet.")
            self.assertEqual(shared_matches[0]["cover_url"], "/api/covers/cover_sync_pc.png")

            phone_matches = [e for e in all_entries if e["title"] == "Phone Exclusive Anime"]
            self.assertEqual(len(phone_matches), 1)
            _, _, ep_raw = self.req("GET", f"/api/entries/{phone_matches[0]['id']}/episodes")
            eps = json.loads(ep_raw)["episodes"]
            self.assertEqual(len(eps), 1)
            self.assertEqual(eps[0]["title"], "Phone Ep 5")

            # Upload cover via PUT /sync/media/covers/cover_sync_phone.png
            _, put_raw = device_sync._peer_http(
                f"http://{base_peer}",
                "/sync/media/covers/cover_sync_phone.png",
                method="PUT",
                pin=pin,
                raw_body=tiny_png,
            )
            self.assertTrue(json.loads(put_raw)["saved"])
            self.assertTrue((config.COVERS_DIR / "cover_sync_phone.png").is_file())
        finally:
            st_stop, _, raw_stop = self.req("POST", "/api/sync/device/host/stop", {})
            self.assertEqual(st_stop, 200)
            self.assertFalse(json.loads(raw_stop)["running"])


    def test_36_recyclerview_virtualization_and_large_library_perf(self) -> None:
        """RecyclerView sanallaştırma, DOM/medya bellek boşaltma, scoped i18n observer ve 500+ kayıt performansı."""
        import time
        # 1. Verify /js/recycler.js serves cleanly and exposes core virtualization primitives
        st, ct, raw = self.req("GET", "/js/recycler.js")
        self.assertEqual(st, 200)
        self.assertIn("javascript", ct)
        rv_js = raw.decode("utf-8")
        for sym in ("export class GridRecyclerView", "export class TableRecyclerView", "export function releaseElementMedia", "export function debounce"):
            self.assertIn(sym, rv_js)
        self.assertIn('removeAttribute("src")', rv_js)

        # 2. Verify all high-volume views wire RecyclerView + view-switch memory pause + scoped i18n observer
        repo_root = Path(__file__).resolve().parent.parent
        for js_rel, must_have in (
            ("static/js/library.js", ("GridRecyclerView", "TableRecyclerView", "pauseLibraryRecycler")),
            ("static/js/youtube.js", ("GridRecyclerView", "pauseYoutubeRecycler", "debounce")),
            ("static/js/gifs.js", ("GridRecyclerView", "pauseGifsRecycler", "debounce")),
            ("static/js/tierlist.js", ("GridRecyclerView", "pauseTierPoolRecycler", "tierDelegatedBound")),
            ("static/js/awards.js", ("GridRecyclerView", "awardPickerRecycler", "debounce")),
            ("static/js/main.js", ("pauseLibraryRecycler", "pauseYoutubeRecycler", "pauseGifsRecycler", "pauseTierPoolRecycler", "state.entryMap", "debouncedGlobalSearch")),
            ("static/js/i18n.js", ("pendingMutationRoots", "m.addedNodes")),
        ):
            src = (repo_root / js_rel).read_text(encoding="utf-8")
            for token in must_have:
                self.assertIn(token, src, f"{js_rel} missing {token}")

        # 3. Stress-test 500-entry library API latency in isolated test DB
        ts = db.now_iso()
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                rows = [
                    (
                        f"Bulk Perf Entry #{i}",
                        ("game", "anime", "movie", "series", "manga", "book")[i % 6],
                        ("completed", "in_progress", "planned")[i % 3],
                        "2026-01-01",
                        "2026-02-01" if i % 3 == 0 else "",
                        10,
                        20,
                        "saat",
                        round((i % 10) + 0.5, 1),
                        "PC",
                        "Perf test note",
                        "",
                        1 if i % 20 == 0 else 0,
                        f"bulk:{i}",
                        "",
                        "RPG, Aksiyon",
                        "medium",
                        "",
                        "2025-05-01",
                        "{}",
                        ts,
                        ts,
                    )
                    for i in range(500)
                ]
                conn.executemany(
                    """
                    INSERT INTO entries (
                        title, category, status, start_date, end_date,
                        progress_current, progress_total, progress_unit,
                        rating, platform_meta, notes, cover_url, favorite,
                        external_id, source_url, tags, priority, synopsis, release_date, review_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )
                conn.commit()
            finally:
                conn.close()

        t0 = time.monotonic()
        st_l, _, raw_l = self.req("GET", "/api/entries")
        elapsed = time.monotonic() - t0
        self.assertEqual(st_l, 200)
        entries_list = json.loads(raw_l)["entries"]
        self.assertGreaterEqual(len(entries_list), 500)
        self.assertLess(elapsed, 2.0, f"/api/entries took too long for 500+ items: {elapsed:.2f}s")

    def test_37_hltb_sync_profile_csv_merge_and_benchmarks(self) -> None:
        """HLTB hibrit senkronizasyon: hpKey/hpVal token, public profil çekimi, CSV/JSON aktarım, çakışma koruma ve toplu süre."""
        from backend.services import hltb as hltb_svc, hltb_sync

        # Seed a local game with custom advanced review sub-ratings & personal notes (must NEVER be wiped!)
        st_seed, _, seed_raw = self.req("POST", "/api/entries", {
            "title": "Hollow Knight",
            "category": "game",
            "status": "in_progress",
            "progress_current": 18,
            "progress_unit": "saat",
            "rating": 9.2,
            "notes": "Kisisel ozel notum",
            "review": {
                "sub_ratings": {"music": 10.0, "art": 9.5},
                "highlights": [{"name": "Mantis Lords", "rating": 9.8, "note": "Harika ritim", "favorite": True}],
            },
        })
        self.assertEqual(st_seed, 201)
        hk_id = json.loads(seed_raw)["entry"]["id"]

        # Seed a second game with missing HLTB benchmark for bulk fill test
        st_seed2, _, _ = self.req("POST", "/api/entries", {
            "title": "Celeste",
            "category": "game",
            "status": "completed",
            "progress_current": 9,
            "progress_unit": "saat",
        })
        self.assertEqual(st_seed2, 201)

        # Mock HLTB server verifying hpKey/hpVal headers+body, /api/user, and /api/user/{id}/games/list
        seen_find_checks: list[bool] = []

        class MockHltbHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send_json(self, obj, code=200):
                b = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                if self.path.startswith("/api/find/init"):
                    self._send_json({"token": "tok_abc_123", "hpKey": "ign_hp99", "hpVal": "val_xyz"})
                elif self.path.startswith("/api/user?n="):
                    self._send_json({"user_id": 7742})
                else:
                    self._send_json({}, 404)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                if self.path == "/api/find":
                    ok_tok = (
                        self.headers.get("x-auth-token") == "tok_abc_123"
                        and self.headers.get("x-hp-key") == "ign_hp99"
                        and self.headers.get("x-hp-val") == "val_xyz"
                        and body.get("ign_hp99") == "val_xyz"
                    )
                    seen_find_checks.append(ok_tok)
                    if not ok_tok:
                        self._send_json({"error": "bad hp token"}, 403)
                        return
                    q = " ".join(body.get("searchTerms") or []).lower()
                    if "celeste" in q:
                        self._send_json({
                            "data": [{
                                "game_id": 42818,
                                "game_name": "Celeste",
                                "comp_main": 28800,
                                "comp_plus": 46800,
                                "comp_100": 133200,
                                "release_world": 2018,
                            }]
                        })
                    else:
                        self._send_json({"data": []})
                elif self.path == "/api/user/7742/games/list":
                    self._send_json({
                        "data": {
                            "gamesList": [
                                {
                                    "game_id": 26286,
                                    "custom_title": "Hollow Knight",
                                    "platform": "PC",
                                    "list_comp": 1,
                                    "comp_plus": 144000,  # 40.0h
                                    "comp_main_avg": 97200,  # 27.0h
                                    "comp_plus_avg": 151200,  # 42.0h
                                    "comp_100_avg": 230400,  # 64.0h
                                    "review_score": 98,  # 9.8
                                    "date_complete": "2026-03-15",
                                    "review_notes": "HLTB notu",
                                },
                                {
                                    "game_id": 68151,
                                    "custom_title": "Elden Ring HLTB Sync Test",
                                    "platform": "PlayStation 5",
                                    "list_playing": 1,
                                    "comp_main": 216000,  # 60.0h
                                    "review_score": 95,  # 9.5
                                    "date_start": "2026-04-01",
                                },
                                {
                                    "game_id": 99001,
                                    "custom_title": "Backlog Indie Title",
                                    "platform": "Steam Deck",
                                    "list_backlog": 1,
                                },
                            ]
                        }
                    })
                else:
                    self._send_json({}, 404)

        srv = HTTPServer(("127.0.0.1", 0), MockHltbHandler)
        mport = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        orig_base = hltb_svc.HLTB_BASE
        try:
            hltb_svc.HLTB_BASE = f"http://127.0.0.1:{mport}"
            with hltb_svc._CACHE_LOCK:
                hltb_svc._DISCOVERY_CACHE.update({"endpoint": "", "token": "", "hp_key": "", "hp_val": "", "fetched_at": 0.0})

            # 1. Public profile pull with fill_missing (preserves local Hollow Knight rating 9.2 & notes & sub_ratings!)
            st_p, _, raw_p = self.req("POST", "/api/sync/hltb/pull", {
                "username": "https://howlongtobeat.com/user/TestGamer/games",
                "conflict_mode": "fill_missing",
            })
            self.assertEqual(st_p, 200)
            res_p = json.loads(raw_p)
            self.assertTrue(res_p["ok"])
            self.assertEqual(res_p["added"], 2)
            self.assertEqual(res_p["updated"], 1)

            _, _, hk_raw = self.req("GET", f"/api/entries/{hk_id}")
            hk = json.loads(hk_raw)["entry"]
            self.assertEqual(hk["external_id"], "hltb:26286")
            self.assertEqual(hk["status"], "in_progress")  # preserved in fill_missing
            self.assertAlmostEqual(hk["rating"], 9.2, places=1)  # preserved
            self.assertEqual(hk["notes"], "Kisisel ozel notum")  # preserved
            self.assertAlmostEqual(hk["review"]["sub_ratings"]["music"], 10.0, places=1)
            self.assertAlmostEqual(hk["review"]["hltb"]["main_hours"], 27.0, places=1)

            # 2. Re-pull with update_from_hltb -> updates status/hours/rating while STILL preserving custom notes & sub_ratings!
            st_u, _, raw_u = self.req("POST", "/api/sync/hltb/pull", {
                "username": "TestGamer",
                "conflict_mode": "update_from_hltb",
            })
            self.assertEqual(st_u, 200)
            _, _, hk_raw2 = self.req("GET", f"/api/entries/{hk_id}")
            hk2 = json.loads(hk_raw2)["entry"]
            self.assertEqual(hk2["status"], "completed")
            self.assertAlmostEqual(hk2["progress_current"], 40.0, places=1)
            self.assertAlmostEqual(hk2["rating"], 9.8, places=1)
            self.assertEqual(hk2["notes"], "Kisisel ozel notum")
            self.assertAlmostEqual(hk2["review"]["sub_ratings"]["music"], 10.0, places=1)

            # 3. Bulk fill missing benchmarks verifies hpKey/hpVal protocol on /api/find
            st_fb, _, raw_fb = self.req("POST", "/api/sync/hltb/fill-benchmarks", {"limit": 10})
            self.assertEqual(st_fb, 200)
            fb = json.loads(raw_fb)
            self.assertGreaterEqual(fb["updated"], 1)
            self.assertTrue(seen_find_checks and all(seen_find_checks))

            # 4. CSV import + JSON paste import + CSV export round-trip
            csv_sample = (
                "Title,Platform,Play Status,Start Date,Completion Date,Hours Played,Main Story,Main + Extras,Completionist,Review,Notes,HLTB URL\n"
                '"Hades II",PC,Playing,2026-05-01,,25h 30m,20h,45h,80h,90,"Harika roguelike",https://howlongtobeat.com/game/118207\n'
                '"Retired Demo Game",Switch,Retired,,,2h,,,,,Sarmadi,\n'
            )
            st_csv, _, raw_csv = self.req("POST", "/api/sync/hltb/import-csv", {"csv_text": csv_sample})
            self.assertEqual(st_csv, 200)
            self.assertEqual(json.loads(raw_csv)["added"], 2)

            # Re-importing same CSV creates 0 duplicates
            st_csv2, _, raw_csv2 = self.req("POST", "/api/sync/hltb/import-csv", {"csv_text": csv_sample})
            self.assertEqual(st_csv2, 200)
            self.assertEqual(json.loads(raw_csv2)["added"], 0)

            # JSON paste import
            st_js, _, raw_js = self.req("POST", "/api/sync/hltb/import-json", {
                "json_text": json.dumps([{"game_id": 55501, "game_name": "Pasted JSON RPG", "platform": "PC", "list_comp": 1, "comp_main": 36000, "review_score": 85}])
            })
            self.assertEqual(st_js, 200)
            self.assertEqual(json.loads(raw_js)["added"], 1)

            # Export HLTB CSV & Status endpoint
            st_exp, ct_exp, exp_bytes = self.req("GET", "/api/sync/hltb/export-csv")
            self.assertEqual(st_exp, 200)
            self.assertIn("text/csv", ct_exp)
            exp_txt = exp_bytes.decode("utf-8-sig")
            self.assertIn("Hollow Knight", exp_txt)
            self.assertIn("Hades II", exp_txt)
            self.assertIn("Pasted JSON RPG", exp_txt)

            st_stat, _, raw_stat = self.req("GET", "/api/sync/hltb/status")
            self.assertEqual(st_stat, 200)
            stat = json.loads(raw_stat)
            self.assertEqual(stat["settings"]["username"], "TestGamer")
            self.assertGreaterEqual(stat["stats"]["linked_games"], 5)

            # Verify trailing slash normalization + OPTIONS / HEAD (zero HTTP 501!) + router_rev in /api/health
            st_ts, _, _ = self.req("GET", "/api/sync/hltb/status/")
            self.assertEqual(st_ts, 200)
            st_opt, _, _ = self.req("OPTIONS", "/api/sync/hltb/status")
            self.assertEqual(st_opt, 204)
            st_head, _, _ = self.req("HEAD", "/api/health")
            self.assertEqual(st_head, 200)
            _, _, h_raw = self.req("GET", "/api/health")
            self.assertGreaterEqual(int(json.loads(h_raw).get("router_rev") or 0), 252)
        finally:
            hltb_svc.HLTB_BASE = orig_base
            with hltb_svc._CACHE_LOCK:
                hltb_svc._DISCOVERY_CACHE.update({"endpoint": "", "token": "", "hp_key": "", "hp_val": "", "fetched_at": 0.0})
            srv.shutdown()
            srv.server_close()

    def test_38_template_engine_ui_kit_and_icons(self) -> None:
        import re
        from backend import template_engine

        # 1. Template engine assembles modular static/templates/* cleanly with 0 unexpanded directives
        template_engine.clear_cache()
        rendered = template_engine.render_page("index.html")
        self.assertNotIn("{%", rendered)
        self.assertIn('id="sidebar"', rendered)
        self.assertIn('id="view-library"', rendered)
        self.assertIn('id="gifModal"', rendered)
        self.assertIn('id="updateModal"', rendered)
        self.assertIn('id="settings-pane-sync"', rendered)
        self.assertIn('class="settings-shell"', rendered)
        self.assertIn('class="settings-stage"', rendered)
        # Ensure index.html itself stays a lightweight modular shell (< 120 lines)
        raw_shell = (config.STATIC_DIR / "index.html").read_text(encoding="utf-8")
        self.assertLess(len(raw_shell.splitlines()), 120)

        # 2. HTTP GET / serves assembled HTML + CSRF token, and local offline Material Symbols font is served
        st_idx, ct_idx, body_idx = self.req("GET", "/")
        self.assertEqual(st_idx, 200)
        self.assertIn("text/html", ct_idx)
        idx_http = body_idx.decode("utf-8")
        self.assertIn('name="medya-csrf"', idx_http)
        self.assertNotIn("{%", idx_http)
        self.assertNotIn("fonts.googleapis.com/css2?family=Material+Symbols+Outlined", idx_http)

        font_path = config.STATIC_DIR / "fonts" / "MaterialSymbolsOutlined.woff2"
        self.assertTrue(font_path.is_file() and font_path.stat().st_size > 100_000)
        st_f, ct_f, body_f = self.req("GET", "/fonts/MaterialSymbolsOutlined.woff2")
        self.assertEqual(st_f, 200)
        self.assertIn("font/woff2", ct_f)
        self.assertGreater(len(body_f), 100_000)

        # 3. Template engine security: blocks path traversal & circular includes
        tmp_dir = Path(tempfile.mkdtemp(prefix="medya_tpl_sec_"))
        try:
            bad_trav = tmp_dir / "trav.html"
            bad_trav.write_text('{% include "../secret.html" %}', encoding="utf-8")
            with self.assertRaises(ValueError):
                template_engine.render_html_file(bad_trav, templates_root=tmp_dir)

            cyc_a = tmp_dir / "a.html"
            cyc_b = tmp_dir / "b.html"
            cyc_a.write_text('{% include "b.html" %}', encoding="utf-8")
            cyc_b.write_text('{% include "a.html" %}', encoding="utf-8")
            with self.assertRaises(ValueError):
                template_engine.render_html_file(cyc_a, templates_root=tmp_dir)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        # 4. Icon standard (<i>icon</i>) & emoji reduction check across HTML & JS
        self.assertIsNone(re.search(r'<span[^>]*\bclass="[^"]*\b(?:i|nav-icon|snav-icon|search-icon)\b', rendered))
        self.assertIsNone(re.search(r'<option[^>]*>[^<]*<i\b', rendered))
        emoji_pat = re.compile(r"[\U0001F300-\U0001FAFF\U0001F1E6-\U0001F1FF]")
        self.assertIsNone(emoji_pat.search(rendered), "Rendered index.html should not contain raw UI emojis")
        widget_html = (config.STATIC_DIR / "widget.html").read_text(encoding="utf-8")
        self.assertIsNone(emoji_pat.search(widget_html), "widget.html should not contain raw UI emojis")

        # 5. Zero-dependency JS UI kit & icon registry exist with core exports + i18n protects <i> tags
        icons_js = (config.STATIC_DIR / "js" / "icons.js").read_text(encoding="utf-8")
        ui_js = (config.STATIC_DIR / "js" / "ui.js").read_text(encoding="utf-8")
        i18n_js = (config.STATIC_DIR / "js" / "i18n.js").read_text(encoding="utf-8")
        self.assertIn("export function icon(", icons_js)
        self.assertIn("export function iconHtml(", icons_js)
        self.assertIn("export function html(", ui_js)
        self.assertIn("export function EmptyState(", ui_js)
        self.assertIn('"i",', i18n_js)
        for js_fp in sorted((config.STATIC_DIR / "js").glob("*.js")):
            js_src = js_fp.read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r"textContent\s*=\s*[^;]{0,240}<i\b", js_src, re.S),
                f"{js_fp.name} assigns raw <i> tag to textContent instead of innerHTML",
            )

    def test_39_responsive_table_and_layout_contract(self) -> None:
        from backend import template_engine

        # 1. Library table CSS uses fixed layout, container queries, nowrap cells, and mobile card fallback
        lib_css = (config.STATIC_DIR / "css" / "library.css").read_text(encoding="utf-8")
        self.assertIn("container-name: library-table;", lib_css)
        self.assertIn("table-layout: fixed;", lib_css)
        self.assertIn("@container library-table (max-width: 1100px)", lib_css)
        self.assertIn("@container library-table (max-width: 879px)", lib_css)
        self.assertIn("@container library-table (max-width: 639px)", lib_css)
        self.assertIn("font-variant-numeric: tabular-nums;", lib_css)

        # 2. Fluid shell, collapsible mini sidebar, container queries & overflow-safe grids
        base_css = (config.STATIC_DIR / "css" / "base.css").read_text(encoding="utf-8")
        self.assertIn("container-name: main-area;", base_css)
        self.assertIn("body.sidebar-mini .sidebar", base_css)
        self.assertIn('html[data-layout-mode="wide"]', base_css)
        self.assertIn('html[data-layout-mode="compact"]', base_css)
        self.assertIn("min(92vh, 92dvh)", base_css)
        self.assertIn("--fs-scale: 1.14;", base_css)
        self.assertIn('html[data-density="comfortable"] .media-table td', base_css)
        lib_js = (config.STATIC_DIR / "js" / "library.js").read_text(encoding="utf-8")
        self.assertIn('dens === "comfortable"', lib_js)

        arch_css = (config.STATIC_DIR / "css" / "archive.css").read_text(encoding="utf-8")
        feat_css = (config.STATIC_DIR / "css" / "features.css").read_text(encoding="utf-8")
        self.assertIn("@container main-area (max-width: 820px)", arch_css)
        self.assertNotIn("minmax(360px, 1fr)", feat_css)
        self.assertNotIn("minmax(310px, 1fr)", arch_css)

        rendered = template_engine.render_page("index.html")
        self.assertIn('id="btnCollapseSidebar"', rendered)
        self.assertIn('id="prefLayoutModePicker"', rendered)
        self.assertIn('id="prefAutoMiniSidebar"', rendered)

        # 3. layout_mode & auto_mini_sidebar preferences persist cleanly via API
        st_put, _, raw_put = self.req("PUT", "/api/settings/preferences", {
            "preferences": {"layout_mode": "wide", "auto_mini_sidebar": False}
        })
        self.assertEqual(st_put, 200)
        saved = json.loads(raw_put)["preferences"]
        self.assertEqual(saved["layout_mode"], "wide")
        self.assertFalse(saved["auto_mini_sidebar"])

        # Invalid layout_mode falls back safely to "auto"
        st_bad, _, raw_bad = self.req("PUT", "/api/settings/preferences", {
            "preferences": {"layout_mode": "invalid_xyz", "auto_mini_sidebar": True}
        })
        self.assertEqual(st_bad, 200)
        self.assertEqual(json.loads(raw_bad)["preferences"]["layout_mode"], "auto")
        self.assertTrue(json.loads(raw_bad)["preferences"]["auto_mini_sidebar"])

    def test_40_theme_icon_pack_and_win95_controls(self) -> None:
        import re

        # 1. Enable win95-classic and verify icon_pack bundle + SVG asset serving
        st_on, _, _ = self.req("POST", "/api/plugins/win95-classic/toggle", {"enabled": True})
        self.assertEqual(st_on, 200)
        try:
            st_b, _, raw_b = self.req("GET", "/api/plugins/bundle")
            self.assertEqual(st_b, 200)
            bundle = json.loads(raw_b)
            ip = bundle.get("icon_pack") or {}
            self.assertTrue(ip.get("pixelated"))
            icons = ip.get("icons") or {}
            self.assertGreaterEqual(len(icons), 40)
            for req_key in ("home", "stadia_controller", "star", "save", "settings", "close"):
                self.assertIn(req_key, icons)

            st_svg, ct_svg, svg_bytes = self.req("GET", icons["star"])
            self.assertEqual(st_svg, 200)
            self.assertIn("image/svg+xml", ct_svg)
            self.assertIn('shape-rendering="crispEdges"', svg_bytes.decode("utf-8"))
        finally:
            self.req("POST", "/api/plugins/win95-classic/toggle", {"enabled": False})

        # 2. Disabling win95-classic cleanly empties icon_pack
        st_b2, _, raw_b2 = self.req("GET", "/api/plugins/bundle")
        self.assertEqual(st_b2, 200)
        self.assertEqual((json.loads(raw_b2).get("icon_pack") or {}).get("icons"), {})

        # 3. Win95 CSS removes fake decorative [_][□][×] and includes authentic 3D controls
        win95_dir = config.PLUGINS_BUILTIN_DIR / "win95-classic"
        win95_css = (win95_dir / "style.css").read_text(encoding="utf-8")
        self.assertNotIn('content: "_  □  ×"', win95_css)
        self.assertIn("::-webkit-scrollbar-button:single-button", win95_css)
        self.assertIn('input[type="range"]', win95_css)
        self.assertIn(".pl-switch", win95_css)
        self.assertIn(".panel-min-btn", win95_css)
        self.assertIn(".pl-sec-popover", win95_css)
        self.assertIn("#ffffe1", win95_css)
        self.assertIn("@supports not selector(::-webkit-scrollbar)", win95_css)
        self.assertIn(".tier-items-zone", win95_css)
        self.assertIn("*::before", win95_css)

        icons_js = (config.STATIC_DIR / "js" / "icons.js").read_text(encoding="utf-8")
        self.assertIn("data-ic=", icons_js)

        win95_json = (win95_dir / "plugin.json").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF]", win95_json))

    def test_41_plugin_system_v2_sdk_hooks_zip_and_icons(self) -> None:
        import io
        import zipfile
        from backend.services import plugins as plugins_svc

        # 1. API version 2 metadata & long Material icon name (no 8-char truncation!)
        st_list, _, raw_list = self.req("GET", "/api/plugins")
        self.assertEqual(st_list, 200)
        list_data = json.loads(raw_list)
        self.assertEqual(list_data.get("api_version"), 2)
        plist = {p["id"]: p for p in list_data["plugins"]}
        self.assertEqual(plist["activity-journal"]["icon"], "history_edu")
        self.assertTrue(plist["win95-classic"]["has_assets"])
        self.assertTrue(plist["win95-classic"]["is_folder"])

        # 2. Export folder-based theme (win95-classic) as complete installable .zip with all 45 SVGs
        st_zip, ct_zip, zip_bytes = self.req("GET", "/api/plugins/win95-classic/export-zip")
        self.assertEqual(st_zip, 200)
        self.assertIn("application/zip", ct_zip)
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            self.assertIn("win95-classic/plugin.json", names)
            self.assertIn("win95-classic/style.css", names)
            svg_names = [n for n in names if n.startswith("win95-classic/assets/icons/") and n.endswith(".svg")]
            self.assertEqual(len(svg_names), 45)

        # 3. Theme Builder cosmetic save preserves long Material icon (strips <i> wrapper if passed) & color_scheme
        st_cr, _, raw_cr = self.req(
            "POST",
            "/api/plugins/create-cosmetic",
            {
                "enable_after": True,
                "manifest": {
                    "id": "v2-light-test",
                    "name": "V2 Light Test",
                    "icon": "<i>sports_esports</i>",
                    "theme": {
                        "color_scheme": "light",
                        "variables": {"--bg-base": "#f8fafc", "--text-main": "#0f172a", "--radius-md": "0px"},
                    },
                },
            },
        )
        self.assertEqual(st_cr, 201)
        cr_data = json.loads(raw_cr)
        self.assertEqual(cr_data["manifest"]["icon"], "sports_esports")
        self.assertEqual(cr_data["bundle"]["theme"]["color_scheme"], "light")
        self.assertEqual(cr_data["bundle"]["api_version"], 2)
        self.req("DELETE", "/api/plugins/v2-light-test")

        # 4. Install & run a Python SDK v2 test plugin exercising new CRUD methods & v2 hooks
        py_plugin_zip = io.BytesIO()
        with zipfile.ZipFile(py_plugin_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "v2-sdk-probe/plugin.json",
                json.dumps(
                    {
                        "id": "v2-sdk-probe",
                        "name": "SDK v2 Probe",
                        "version": "1.0.0",
                        "min_app_version": "2.5.0",
                        "icon": "science",
                        "type": "python",
                        "entry": "main.py",
                    }
                ),
            )
            zf.writestr(
                "v2-sdk-probe/main.py",
                """
EVENTS = []

def _before_save(payload, is_create, ctx):
    if is_create and "v2-auto-tag-trigger" in str(payload.get("title", "")):
        tags = str(payload.get("tags") or "").strip()
        payload["tags"] = (tags + ", v2hooked").lstrip(", ")
    return payload

def on_load(ctx):
    ctx.register_hook("entry_before_save", _before_save)
    ctx.register_hook("episode_updated", lambda eid, info, c: EVENTS.append(("ep", eid, info.get("action"))))
    ctx.register_hook("drama_updated", lambda act, data, c: EVENTS.append(("drama", act)))
    ctx.register_hook("calendar_updated", lambda act, data, c: EVENTS.append(("cal", act)))
    ctx.register_hook("sync_completed", lambda src, stats, c: EVENTS.append(("sync", src)))

    def _probe_crud(qs, body, c):
        created = c.create_entry({"title": "SDK Created Game", "category": "game", "status": "planned"})
        fetched = c.get_entry(created["id"])
        updated = c.update_entry(created["id"], {"rating": 9.0, "status": "completed"})
        cal_ev = c.add_calendar_event({"title": "SDK Release", "category": "game", "event_date": "2027-03-15"})
        return {
            "ok": True,
            "api_version": c.api_version,
            "settings_lang": c.get_app_settings().get("language"),
            "created_id": created["id"],
            "fetched_title": fetched["title"],
            "updated_rating": updated["rating"],
            "cal_count": len(c.list_calendar_events(2027)),
            "cal_id": cal_ev["id"],
            "dramas_type": type(c.list_dramas()).__name__,
            "events": list(EVENTS),
        }

    ctx.register_route("POST", "/probe", _probe_crud)
    ctx.register_route("GET", "/events", lambda qs, body, c: {"ok": True, "events": list(EVENTS)})
""",
            )
        b64_zip = base64.b64encode(py_plugin_zip.getvalue()).decode("ascii")
        st_in, _, _ = self.req("POST", "/api/plugins/install", {"filename": "v2-sdk-probe.zip", "content_base64": b64_zip})
        self.assertEqual(st_in, 201)
        try:
            st_en, _, _ = self.req("POST", "/api/plugins/v2-sdk-probe/toggle", {"enabled": True, "trust": True})
            self.assertEqual(st_en, 200)

            # entry_before_save enriches tags automatically
            st_e, _, raw_e = self.req(
                "POST",
                "/api/entries",
                {"title": "v2-auto-tag-trigger Anime", "category": "anime", "status": "in_progress"},
            )
            self.assertEqual(st_e, 201)
            ent = json.loads(raw_e)["entry"]
            self.assertIn("v2hooked", ent["tags"])
            ent_id = ent["id"]

            # Trigger episode_updated, drama_updated, calendar_updated, and HLTB sync_completed hooks
            self.assertEqual(self.req("PUT", f"/api/entries/{ent_id}/episodes/upsert", {"season": 1, "episode_number": 1, "watched": True})[0], 200)
            st_dr, _, raw_dr = self.req("POST", "/api/dramas", {"title": "V2 Hook Drama", "category": "youtube"})
            self.assertEqual(st_dr, 201)
            dr_id = json.loads(raw_dr)["drama"]["id"]
            st_ce, _, raw_ce = self.req("POST", "/api/calendar/events", {"title": "V2 Hook Event", "category": "game", "event_date": "2027-04-01"})
            self.assertEqual(st_ce, 201)
            ce_id = json.loads(raw_ce)["event"]["id"]
            self.assertEqual(self.req("POST", "/api/sync/hltb/import-csv", {"csv_text": "Title,Platform,Status,Main Story\nHades,PC,Completed,22\n"})[0], 200)

            # Exercise PluginContext v2 CRUD methods
            st_pr, _, raw_pr = self.req("POST", "/api/plugins/v2-sdk-probe/custom/probe", {})
            self.assertEqual(st_pr, 200)
            pr = json.loads(raw_pr)
            self.assertEqual(pr["api_version"], 2)
            self.assertEqual(pr["fetched_title"], "SDK Created Game")
            self.assertEqual(pr["updated_rating"], 9.0)
            self.assertGreaterEqual(pr["cal_count"], 1)
            self.assertEqual(pr["dramas_type"], "list")
            ev_kinds = {e[0] for e in pr["events"]}
            self.assertTrue({"ep", "drama", "cal", "sync"}.issubset(ev_kinds))
            self.assertIn(["sync", "hltb_csv"], pr["events"])

            # Cleanup test records
            self.req("DELETE", f"/api/entries/{ent_id}")
            self.req("DELETE", f"/api/entries/{pr['created_id']}")
            self.req("DELETE", f"/api/dramas/{dr_id}")
            self.req("DELETE", f"/api/calendar/events/{ce_id}")
            self.req("DELETE", f"/api/calendar/events/{pr['cal_id']}")
        finally:
            self.req("DELETE", "/api/plugins/v2-sdk-probe")
            # Remove test HLTB imported Hades if created
            _, _, all_e = self.req("GET", "/api/entries")
            for item in json.loads(all_e).get("entries", []):
                if item.get("title") == "Hades":
                    self.req("DELETE", f"/api/entries/{item['id']}")

        # 5. Frontend SDK v2, Theme Builder v2 & activity-journal v2 contract checks
        pl_js = (config.STATIC_DIR / "js" / "plugins.js").read_text(encoding="utf-8")
        self.assertIn("apiVersion: 2", pl_js)
        self.assertIn("registerNavPage:", pl_js)
        self.assertIn("registerEntryAction:", pl_js)
        self.assertIn("btn.innerHTML = `${iconHtml(icon", pl_js)
        self.assertIn("export-zip", pl_js)

        pl_modal = (config.STATIC_DIR / "templates" / "modals" / "plugins.html").read_text(encoding="utf-8")
        self.assertIn('id="tbRadius" class="range-input" min="0"', pl_modal)
        self.assertIn('id="tbColorScheme"', pl_modal)
        self.assertIn('id="tbIcon"', pl_modal)

        aj_py = (config.PLUGINS_BUILTIN_DIR / "activity-journal" / "main.py").read_text(encoding="utf-8")
        self.assertIn("var(--bg-elevated)", aj_py)
        self.assertNotIn("rgba(15,23,42,0.7)", aj_py)

        guide = (config.PLUGINS_BUILTIN_DIR / "PLUGIN_GUIDE.md").read_text(encoding="utf-8")
        self.assertIn("icon_pack", guide)
        self.assertIn("registerNavPage", guide)
        self.assertIn("entry_before_save", guide)
        self.assertIn("@supports not selector(::-webkit-scrollbar)", guide)

    def test_42_mangadex_sync_oauth_dedup_read_markers_and_redaction(self) -> None:
        from backend import logger as app_logger, template_engine
        from backend.services import mangadex_sync

        md_berserk = "801513ba-a712-498c-8f57-cae55b38cc92"
        md_vagabond = "d1a9fdeb-f713-407f-960c-8326b586e6fd"
        md_list_uuid = "11111111-2222-3333-4444-555555555555"
        md_list_manga = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        ch_read_uuid = "99999999-8888-7777-6666-555555555555"

        mock_state: dict = {"requests": [], "pushes": [], "refresh_calls": 0}

        class MockMangaDexHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send_json(self, obj, code=200):
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8", errors="replace")
                ua = self.headers.get("User-Agent", "")
                mock_state["requests"].append(("POST", self.path, ua))

                if self.path == "/token":
                    qs = dict(urllib.parse.parse_qsl(raw))
                    if qs.get("grant_type") == "password":
                        if qs.get("password") != "super-secret-pass":
                            self._send_json({"error": "invalid_grant"}, 401)
                            return
                        mock_state["last_pw_scope"] = qs.get("scope", "")
                        self._send_json({
                            "access_token": "md_access_tok_1",
                            "refresh_token": "md_refresh_tok_1",
                            "expires_in": 900,
                        })
                        return
                    if qs.get("grant_type") == "refresh_token":
                        mock_state["refresh_calls"] += 1
                        self._send_json({
                            "access_token": "md_access_tok_2",
                            "refresh_token": "md_refresh_tok_2",
                            "expires_in": 900,
                        })
                        return

                if self.path.startswith("/manga/") and self.path.endswith("/status"):
                    mid = self.path.split("/")[2]
                    mock_state["pushes"].append(("status", mid, json.loads(raw)))
                    self._send_json({"result": "ok"})
                    return
                if self.path.startswith("/rating/"):
                    mid = self.path.split("/")[2]
                    mock_state["pushes"].append(("rating", mid, json.loads(raw)))
                    self._send_json({"result": "ok"})
                    return
                self._send_json({"error": "not found"}, 404)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                ua = self.headers.get("User-Agent", "")
                mock_state["requests"].append(("GET", parsed.path, ua))

                if parsed.path == "/user/me":
                    self._send_json({"data": {"id": "user-uuid-1", "attributes": {"username": "GutsReader"}}})
                    return
                if parsed.path == "/manga/status":
                    self._send_json({
                        "result": "ok",
                        "statuses": {md_berserk: "reading", md_vagabond: "completed"},
                    })
                    return
                if parsed.path == "/rating":
                    self._send_json({
                        "result": "ok",
                        "ratings": {md_berserk: {"rating": 10}, md_vagabond: {"rating": 9}},
                    })
                    return
                if parsed.path == "/manga/read":
                    self._send_json({"result": "ok", "data": {md_berserk: [ch_read_uuid]}})
                    return
                if parsed.path == f"/manga/{md_berserk}/aggregate":
                    self._send_json({
                        "result": "ok",
                        "volumes": {
                            "42": {"chapters": {"374": {"chapter": "374", "id": ch_read_uuid, "others": []}}}
                        },
                    })
                    return
                if parsed.path == "/manga":
                    qs = urllib.parse.parse_qs(parsed.query)
                    want = set(qs.get("ids[]", []))
                    catalog = {
                        md_berserk: {
                            "id": md_berserk,
                            "attributes": {
                                "title": {"en": "Berserk"},
                                "altTitles": [{"ja-ro": "Beruseruku"}],
                                "description": {"en": "**Dark fantasy** classic [wiki](https://example.com)"},
                                "year": 1989,
                                "lastChapter": "376",
                                "links": {"mal": "2"},
                                "tags": [{"attributes": {"group": "genre", "name": {"en": "Action"}}}],
                            },
                            "relationships": [
                                {"type": "cover_art", "attributes": {"fileName": "berserk.jpg"}},
                                {"type": "author", "attributes": {"name": "Kentaro Miura"}},
                            ],
                        },
                        md_vagabond: {
                            "id": md_vagabond,
                            "attributes": {
                                "title": {"en": "Vagabond"},
                                "altTitles": [],
                                "description": {"en": "Samurai journey."},
                                "year": 1998,
                                "lastChapter": "327",
                                "links": {"mal": "656"},
                                "tags": [{"attributes": {"group": "genre", "name": {"en": "Historical"}}}],
                            },
                            "relationships": [
                                {"type": "cover_art", "attributes": {"fileName": "vagabond.jpg"}},
                                {"type": "author", "attributes": {"name": "Takehiko Inoue"}},
                            ],
                        },
                        md_list_manga: {
                            "id": md_list_manga,
                            "attributes": {
                                "title": {"en": "Vinland Saga"},
                                "altTitles": [],
                                "description": {"en": "Viking epic."},
                                "year": 2005,
                                "lastChapter": "215",
                                "links": {},
                                "tags": [],
                            },
                            "relationships": [
                                {"type": "cover_art", "attributes": {"fileName": "vinland.jpg"}},
                            ],
                        },
                    }
                    self._send_json({"data": [catalog[i] for i in want if i in catalog]})
                    return
                if parsed.path == f"/list/{md_list_uuid}":
                    self._send_json({
                        "data": {
                            "id": md_list_uuid,
                            "attributes": {"name": "Must Read Seinen", "visibility": "public"},
                            "relationships": [{"type": "manga", "id": md_list_manga}],
                        }
                    })
                    return
                self._send_json({"error": "not found"}, 404)

        mock_srv = ThreadingHTTPServer(("127.0.0.1", 0), MockMangaDexHandler)
        mock_port = mock_srv.server_address[1]
        mock_thread = threading.Thread(target=mock_srv.serve_forever, daemon=True)
        mock_thread.start()

        orig_api = mangadex_sync.MANGADEX_API_BASE
        orig_auth = mangadex_sync.MANGADEX_AUTH_TOKEN_URL
        created_ids: list[int] = []
        try:
            mangadex_sync.MANGADEX_API_BASE = f"http://127.0.0.1:{mock_port}"
            mangadex_sync.MANGADEX_AUTH_TOKEN_URL = f"http://127.0.0.1:{mock_port}/token"

            # Pre-seed an existing MAL-linked Berserk manga to verify MAL cross-dedup!
            st_seed, _, raw_seed = self.req(
                "POST",
                "/api/entries",
                {
                    "title": "Berserk (MAL)",
                    "category": "manga",
                    "status": "in_progress",
                    "progress_current": 120,
                    "external_id": "mal_manga:2",
                },
            )
            self.assertEqual(st_seed, 201)
            mal_berserk_id = json.loads(raw_seed)["entry"]["id"]
            created_ids.append(mal_berserk_id)

            # 1. Connect Personal Client -> password is NOT stored anywhere in DB
            st_c, _, raw_c = self.req(
                "POST",
                "/api/sync/mangadex/connect",
                {
                    "client_id": "personal-client-test123456",
                    "client_secret": "md-super-secret-value",
                    "username": "GutsReader",
                    "password": "super-secret-pass",
                },
            )
            self.assertEqual(st_c, 200)
            c_data = json.loads(raw_c)
            self.assertTrue(c_data["settings"]["connected"])
            self.assertEqual(c_data["settings"]["username"], "GutsReader")
            raw_c_text = raw_c.decode("utf-8")
            self.assertNotIn("super-secret-pass", raw_c_text)
            self.assertNotIn("md-super-secret-value", raw_c_text)
            raw_db_cfg = mangadex_sync.load_mangadex_settings()
            self.assertNotIn("password", raw_db_cfg)
            self.assertNotIn("super-secret-pass", json.dumps(raw_db_cfg))

            # Verify custom User-Agent and openid scope were sent + JWT sub guard works
            self.assertTrue(any("MedyaGunlugu/" in ua for _, _, ua in mock_state["requests"]))
            self.assertIn("openid", mock_state.get("last_pw_scope", ""))
            bad_jwt = "eyJhbGciOiJSUzI1NiJ9." + base64.urlsafe_b64encode(b'{"scope":"groups profile email"}').decode().rstrip("=") + ".sig"
            good_jwt = "eyJhbGciOiJSUzI1NiJ9." + base64.urlsafe_b64encode(f'{{"sub":"{md_berserk}"}}'.encode()).decode().rstrip("=") + ".sig"
            self.assertTrue(mangadex_sync._token_missing_valid_sub(bad_jwt))
            self.assertFalse(mangadex_sync._token_missing_valid_sub(good_jwt))

            # 2. Force expired token and verify automatic refresh_token flow via /test
            mangadex_sync.save_mangadex_settings({"token_expires_at": 1})
            st_t, _, raw_t = self.req("POST", "/api/sync/mangadex/test", {})
            self.assertEqual(st_t, 200)
            self.assertEqual(json.loads(raw_t)["username"], "GutsReader")
            self.assertGreaterEqual(mock_state["refresh_calls"], 1)

            # 3. Pull from MangaDex API v5 -> merges Berserk via links.mal=2, adds Vagabond, computes read chapter 374
            st_p, _, raw_p = self.req("POST", "/api/sync/mangadex/pull", {"conflict_mode": "fill_missing"})
            self.assertEqual(st_p, 200)
            p_data = json.loads(raw_p)
            self.assertEqual(p_data["added"], 1)
            self.assertEqual(p_data["updated"], 1)
            self.assertEqual(p_data["mal_linked"], 1)

            _, _, ent_list_raw = self.req("GET", "/api/entries")
            entries_by_title = {e["title"]: e for e in json.loads(ent_list_raw)["entries"]}
            berserk_after = entries_by_title["Berserk (MAL)"]
            self.assertEqual(berserk_after["external_id"], "mal_manga:2")  # MAL ID preserved!
            self.assertEqual(berserk_after["review"]["mangadex_id"], md_berserk)
            self.assertEqual(berserk_after["progress_current"], 374)  # Read Markers + aggregate!
            self.assertEqual(berserk_after["rating"], 10)
            self.assertIn(".512.jpg", berserk_after["cover_url"])

            vagabond = entries_by_title["Vagabond"]
            created_ids.append(vagabond["id"])
            self.assertEqual(vagabond["external_id"], f"mangadex:{md_vagabond}")
            self.assertEqual(vagabond["status"], "completed")
            self.assertEqual(vagabond["rating"], 9)

            # 4. Two-way Push All -> sends status & rating to MangaDex API
            st_push, _, raw_push = self.req("POST", "/api/sync/mangadex/push-all", {})
            self.assertEqual(st_push, 200)
            self.assertGreaterEqual(json.loads(raw_push)["pushed"], 2)
            self.assertTrue(any(k == "status" and mid == md_berserk for k, mid, _ in mock_state["pushes"]))
            self.assertTrue(any(k == "rating" and mid == md_vagabond for k, mid, _ in mock_state["pushes"]))

            # 5. Public MDList pull (no login needed) + Offline JSON import
            st_l, _, raw_l = self.req("POST", "/api/sync/mangadex/pull-list", {"url": f"https://mangadex.org/list/{md_list_uuid}/must-read"})
            self.assertEqual(st_l, 200)
            self.assertEqual(json.loads(raw_l)["list_name"], "Must Read Seinen")
            self.assertEqual(json.loads(raw_l)["added"], 1)

            st_j, _, raw_j = self.req(
                "POST",
                "/api/sync/mangadex/import-json",
                {"json_text": json.dumps([{"title": "Kingdom Offline MD", "status": "reading", "chapter": 780, "rating": 9.5}])},
            )
            self.assertEqual(st_j, 200)
            self.assertEqual(json.loads(raw_j)["added"], 1)

            # 6. Backup export & logger redaction hide all MangaDex secrets
            _, _, ex_raw = self.req("GET", "/api/export")
            ex_text = ex_raw.decode("utf-8")
            self.assertNotIn("personal-client-test123456", ex_text)
            self.assertNotIn("md-super-secret-value", ex_text)
            self.assertNotIn("md_access_tok", ex_text)
            self.assertNotIn("md_refresh_tok", ex_text)
            redacted = app_logger.redact_secrets("client_id=personal-client-test123456&client_secret=md-super-secret-value")
            self.assertNotIn("test123456", redacted)
            self.assertNotIn("md-super-secret-value", redacted)

            # 7. Rendered template includes MangaDex Sync Hub tab & controls
            rendered = template_engine.render_page("index.html")
            for dom_id in ("settings-pane-mangadex", "btnMdConnect", "btnMdPull", "btnMdPullList", "btnMdImportJson"):
                self.assertIn(f'id="{dom_id}"', rendered)
        finally:
            mangadex_sync.MANGADEX_API_BASE = orig_api
            mangadex_sync.MANGADEX_AUTH_TOKEN_URL = orig_auth
            mock_srv.shutdown()
            mock_srv.server_close()
            self.req("POST", "/api/sync/mangadex/disconnect", {"clear_credentials": True})
            _, _, cleanup_raw = self.req("GET", "/api/entries")
            for item in json.loads(cleanup_raw).get("entries", []):
                if item.get("title") in ("Berserk (MAL)", "Vagabond", "Vinland Saga", "Kingdom Offline MD"):
                    self.req("DELETE", f"/api/entries/{item['id']}")

    def test_43_anilist_sync_graphql_pull_oauth_push_dedup_and_redaction(self) -> None:
        from backend import template_engine
        from backend.services import anilist_sync

        mock_state: dict = {"queries": [], "mutations": []}

        class MockAniListHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send_json(self, obj, code=200):
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8", errors="replace"))
                q = str(body.get("query") or "")
                v = body.get("variables") or {}
                auth = self.headers.get("Authorization", "")
                mock_state["queries"].append((q[:40], v, auth))

                if "Viewer" in q:
                    if auth != "Bearer al_secret_token_1year_xyz":
                        self._send_json({"errors": [{"message": "Invalid token"}]}, 400)
                        return
                    self._send_json({
                        "data": {
                            "Viewer": {
                                "id": 77701,
                                "name": "AniListTester",
                                "mediaListOptions": {"scoreFormat": "POINT_100"},
                            }
                        }
                    })
                    return

                if "SaveMediaListEntry" in q:
                    if auth != "Bearer al_secret_token_1year_xyz":
                        self._send_json({"errors": [{"message": "Invalid token"}]}, 401)
                        return
                    mock_state["mutations"].append(v)
                    self._send_json({
                        "data": {
                            "SaveMediaListEntry": {
                                "id": 9001,
                                "mediaId": v.get("mediaId"),
                                "status": v.get("status"),
                                "progress": v.get("progress"),
                                "score": (v.get("scoreRaw") or 0) / 10.0,
                            }
                        }
                    })
                    return

                if "Media(idMal:" in q:
                    if v.get("idMal") == 99111 and v.get("type") == "ANIME":
                        self._send_json({
                            "data": {
                                "Media": {
                                    "id": 199111,
                                    "idMal": 99111,
                                    "siteUrl": "https://anilist.co/anime/199111",
                                }
                            }
                        })
                        return
                    self._send_json({"errors": [{"message": "Not Found."}]}, 404)
                    return

                if "idMal_in:" in q:
                    self._send_json({"data": {"Page": {"media": []}}})
                    return

                if "Page(page: 1, perPage: 5)" in q:
                    search_txt = str(v.get("search") or "").lower()
                    if "vagabond" in search_txt and v.get("type") == "MANGA":
                        self._send_json({
                            "data": {
                                "Page": {
                                    "media": [{
                                        "id": 30656,
                                        "idMal": 656,
                                        "title": {"english": "Vagabond", "romaji": "Vagabond", "native": ""},
                                        "synonyms": ["Vagabond AutoPush"],
                                        "siteUrl": "https://anilist.co/manga/30656",
                                    }]
                                }
                            }
                        })
                        return
                    self._send_json({"data": {"Page": {"media": []}}})
                    return

                if "MediaListCollection" in q:
                    mtype = v.get("type")
                    if mtype == "ANIME":
                        self._send_json({
                            "data": {
                                "MediaListCollection": {
                                    "user": {"id": 77701, "name": "AniListTester"},
                                    "lists": [{
                                        "name": "Completed",
                                        "isCustomList": False,
                                        "entries": [{
                                            "id": 101,
                                            "mediaId": 154587,
                                            "status": "COMPLETED",
                                            "progress": 28,
                                            "score": 9.5,
                                            "notes": "Masterpiece",
                                            "startedAt": {"year": 2024, "month": 1, "day": 10},
                                            "completedAt": {"year": 2024, "month": 3, "day": 22},
                                            "media": {
                                                "id": 154587,
                                                "idMal": 52991,
                                                "type": "ANIME",
                                                "title": {"english": "Frieren: Beyond Journey's End", "romaji": "Sousou no Frieren", "native": ""},
                                                "synonyms": [],
                                                "episodes": 28,
                                                "startDate": {"year": 2023, "month": 9, "day": 29},
                                                "genres": ["Adventure", "Drama", "Fantasy"],
                                                "description": "An elf mage reflects.<br><b>Emotional journey.</b>",
                                                "coverImage": {"extraLarge": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/frieren.jpg"},
                                                "siteUrl": "https://anilist.co/anime/154587",
                                            },
                                        }],
                                    }],
                                }
                            }
                        })
                        return
                    if mtype == "MANGA":
                        self._send_json({
                            "data": {
                                "MediaListCollection": {
                                    "user": {"id": 77701, "name": "AniListTester"},
                                    "lists": [{
                                        "name": "Reading",
                                        "isCustomList": False,
                                        "entries": [{
                                            "id": 202,
                                            "mediaId": 30001,
                                            "status": "CURRENT",
                                            "progress": 88,
                                            "score": 9.0,
                                            "notes": "",
                                            "startedAt": {"year": 2025, "month": 5, "day": 1},
                                            "completedAt": {"year": None, "month": None, "day": None},
                                            "media": {
                                                "id": 30001,
                                                "idMal": 1,
                                                "type": "MANGA",
                                                "title": {"english": "Monster AL", "romaji": "Monster AL", "native": ""},
                                                "synonyms": [],
                                                "chapters": 162,
                                                "startDate": {"year": 1994, "month": 12, "day": 5},
                                                "genres": ["Mystery", "Psychological"],
                                                "description": "Dr. Tenma story.",
                                                "coverImage": {"extraLarge": "https://s4.anilist.co/file/anilistcdn/media/manga/cover/large/monster.jpg"},
                                                "siteUrl": "https://anilist.co/manga/30001",
                                            },
                                        }],
                                    }],
                                }
                            }
                        })
                        return
                self._send_json({"errors": [{"message": "Unknown query"}]}, 400)

        mock_srv = ThreadingHTTPServer(("127.0.0.1", 0), MockAniListHandler)
        mock_port = mock_srv.server_address[1]
        threading.Thread(target=mock_srv.serve_forever, daemon=True).start()

        orig_url = anilist_sync.ANILIST_GRAPHQL_URL
        try:
            anilist_sync.ANILIST_GRAPHQL_URL = f"http://127.0.0.1:{mock_port}/graphql"

            # Pre-seed an existing MAL anime entry to verify idMal cross-platform deduplication
            st_seed, _, _ = self.req(
                "POST",
                "/api/entries",
                {
                    "title": "Frieren (MAL Seed)",
                    "category": "anime",
                    "status": "in_progress",
                    "progress_current": 12,
                    "external_id": "mal_anime:52991",
                },
            )
            self.assertEqual(st_seed, 201)

            # 1. Public Pull by username (NO login / NO API key needed!)
            st_p, _, raw_p = self.req(
                "POST",
                "/api/sync/anilist/pull",
                {"username": "https://anilist.co/user/AniListTester/", "include_anime": True, "include_manga": True, "conflict_mode": "fill_missing"},
            )
            self.assertEqual(st_p, 200)
            p_data = json.loads(raw_p)
            self.assertEqual(p_data["added"], 1)
            self.assertEqual(p_data["updated"], 1)
            self.assertEqual(p_data["mal_linked"], 1)

            _, _, all_raw = self.req("GET", "/api/entries")
            by_title = {e["title"]: e for e in json.loads(all_raw)["entries"]}
            frieren = by_title["Frieren (MAL Seed)"]
            self.assertEqual(frieren["external_id"], "mal_anime:52991")  # MAL ID preserved!
            self.assertEqual(frieren["review"]["anilist_id"], 154587)
            self.assertEqual(frieren["progress_current"], 28)
            self.assertEqual(frieren["rating"], 9.5)
            self.assertEqual(frieren["start_date"], "2024-01-10")
            self.assertEqual(frieren["end_date"], "2024-03-22")
            self.assertNotIn("<b>", frieren["synopsis"])

            monster = by_title["Monster AL"]
            self.assertEqual(monster["external_id"], "anilist_manga:30001")
            self.assertEqual(monster["category"], "manga")
            self.assertEqual(monster["progress_current"], 88)
            self.assertEqual(monster["progress_total"], 162)

            # 2. Connect 1-year OAuth2 token (also supports pasting full #access_token=... fragment)
            st_c, _, raw_c = self.req(
                "POST",
                "/api/sync/anilist/connect",
                {"client_id": "99887", "access_token": "https://anilist.co/api/v2/oauth/pin#access_token=al_secret_token_1year_xyz&token_type=Bearer"},
            )
            self.assertEqual(st_c, 200)
            self.assertTrue(json.loads(raw_c)["settings"]["connected"])
            self.assertNotIn("al_secret_token_1year_xyz", raw_c.decode("utf-8"))

            # 3. Test OAuth2 connection + Two-way Push All (verifies scoreRaw = round(rating*10))
            st_t, _, raw_t = self.req("POST", "/api/sync/anilist/test", {})
            self.assertEqual(st_t, 200)
            self.assertEqual(json.loads(raw_t)["username"], "AniListTester")

            st_push, _, raw_push = self.req("POST", "/api/sync/anilist/push-all", {})
            self.assertEqual(st_push, 200)
            self.assertGreaterEqual(json.loads(raw_push)["pushed"], 2)
            muts_by_id = {m["mediaId"]: m for m in mock_state["mutations"]}
            self.assertEqual(muts_by_id[154587]["scoreRaw"], 95)
            self.assertEqual(muts_by_id[30001]["progress"], 88)

            # 3b. Two-way push toggle persists across status reloads & settings.js auto-saves on change
            st_tw, _, raw_tw = self.req("PUT", "/api/sync/anilist/settings", {"settings": {"two_way_push": True}})
            self.assertEqual(st_tw, 200)
            self.assertTrue(json.loads(raw_tw)["settings"]["two_way_push"])
            _, _, raw_st_after = self.req("GET", "/api/sync/anilist/status")
            self.assertTrue(json.loads(raw_st_after)["settings"]["two_way_push"])

            # 3c. Adding NEW anime (with mal:anime:<id>) and NEW manual manga (title-only) auto-links & pushes to AniList!
            st_n1, _, raw_n1 = self.req("POST", "/api/entries", {
                "title": "Dandadan AutoPush",
                "category": "anime",
                "status": "in_progress",
                "progress_current": 5,
                "rating": 8.5,
                "external_id": "mal:anime:99111",
            })
            self.assertEqual(st_n1, 201)
            n1_id = json.loads(raw_n1)["entry"]["id"]

            st_n2, _, raw_n2 = self.req("POST", "/api/entries", {
                "title": "Vagabond AutoPush",
                "category": "manga",
                "status": "planned",
                "progress_current": 0,
            })
            self.assertEqual(st_n2, 201)
            n2_id = json.loads(raw_n2)["entry"]["id"]

            # Wait up to 3s for background auto-push threads to resolve & push both entries
            import time as _t
            deadline = _t.time() + 3.0
            while _t.time() < deadline:
                pushed_ids = {m["mediaId"] for m in mock_state["mutations"]}
                if 199111 in pushed_ids and 30656 in pushed_ids:
                    break
                _t.sleep(0.05)
            muts_by_id = {m["mediaId"]: m for m in mock_state["mutations"]}
            self.assertIn(199111, muts_by_id)
            self.assertEqual(muts_by_id[199111]["progress"], 5)
            self.assertEqual(muts_by_id[199111]["scoreRaw"], 85)
            self.assertIn(30656, muts_by_id)
            self.assertEqual(muts_by_id[30656]["status"], "PLANNING")
            # Persisted anilist_id back into SQLite entries
            _, _, n1_check = self.req("GET", f"/api/entries/{n1_id}")
            self.assertEqual(json.loads(n1_check)["entry"]["review"]["anilist_id"], 199111)
            _, _, n2_check = self.req("GET", f"/api/entries/{n2_id}")
            self.assertEqual(json.loads(n2_check)["entry"]["review"]["anilist_id"], 30656)

            st_tw0, _, raw_tw0 = self.req("PUT", "/api/sync/anilist/settings", {"settings": {"two_way_push": False}})
            self.assertEqual(st_tw0, 200)
            self.assertFalse(json.loads(raw_tw0)["settings"]["two_way_push"])
            settings_js_src = (Path(config.STATIC_DIR) / "js" / "settings.js").read_text(encoding="utf-8")
            self.assertIn('$("#alTwoWayPush")?.addEventListener("change"', settings_js_src)
            self.assertIn('$("#mdTwoWayPush")?.addEventListener("change"', settings_js_src)
            self.assertIn('$("#hltbAutoStart")?.addEventListener("change"', settings_js_src)
            self.assertIn("runAnilistBackgroundPull", settings_js_src)

            # 4. Offline JSON import
            st_j, _, raw_j = self.req(
                "POST",
                "/api/sync/anilist/import-json",
                {"json_text": json.dumps([{"title": "Steins;Gate AL Offline", "category": "anime", "status": "COMPLETED", "progress": 24, "score": 9.8}])},
            )
            self.assertEqual(st_j, 200)
            self.assertEqual(json.loads(raw_j)["added"], 1)

            # 5. Backup export redaction hides AniList access_token and client_id
            _, _, ex_raw = self.req("GET", "/api/export")
            ex_text = ex_raw.decode("utf-8")
            self.assertNotIn("al_secret_token_1year_xyz", ex_text)
            self.assertNotIn('"client_id": "99887"', ex_text)

            # 6. Localhost OAuth2 callback page & non-JWT diagnostic guidance
            st_cb, ct_cb, raw_cb = self.req("GET", "/api/sync/anilist/callback")
            self.assertEqual(st_cb, 200)
            self.assertIn("text/html", ct_cb)
            cb_html = raw_cb.decode("utf-8")
            self.assertIn("access_token", cb_html)
            self.assertIn("X-Medya-Token", cb_html)

            try:
                self.req("POST", "/api/sync/anilist/connect", {"access_token": "short_client_secret_not_a_jwt_12345"})
                self.fail("Non-JWT short secret should return HTTP 400")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 400)
                err_txt = exc.read().decode("utf-8")
                self.assertIn("JWT Access Token", err_txt)

            # 7. Rendered template includes AniList Sync Hub tab & controls
            rendered = template_engine.render_page("index.html")
            for dom_id in ("settings-pane-anilist", "btnAlPull", "btnAlPullConnected", "btnAlOpenAuth", "btnAlCopyRedirect", "btnAlConnect", "btnAlPushAll", "btnAlImportJson"):
                self.assertIn(f'id="{dom_id}"', rendered)
        finally:
            anilist_sync.ANILIST_GRAPHQL_URL = orig_url
            mock_srv.shutdown()
            mock_srv.server_close()
            self.req("POST", "/api/sync/anilist/disconnect", {"clear_client_id": True})
            _, _, cleanup_raw = self.req("GET", "/api/entries")
            for item in json.loads(cleanup_raw).get("entries", []):
                if item.get("title") in ("Frieren (MAL Seed)", "Monster AL", "Steins;Gate AL Offline", "Dandadan AutoPush", "Vagabond AutoPush"):
                    self.req("DELETE", f"/api/entries/{item['id']}")


if __name__ == "__main__":
    unittest.main()
