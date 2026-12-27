# -*- coding: utf-8 -*-
"""Merkezi yapılandırma, dosya yolları ve varsayılan değerler."""

from __future__ import annotations

from datetime import datetime
import os
import sys
from pathlib import Path
from typing import Any

APP_NAME = "Medya Günlüğü"
APP_VERSION = "2.5.0"
GITHUB_REPO = "vatoz661/AllMedia-tracker-app"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 47821

# Mihon tarzı tek tık MyAnimeList API v2 bağlantısı (App Type: "other", Client Secret YOK!)
# MAL API Konsolunda (https://myanimelist.net/apiconfig) şu 2 alanla tek bir uygulama açıp
# herkese açık Client ID'sini aşağıdaki satıra yazman yeterlidir:
#   - App Type: other
#   - App Redirect URL: http://127.0.0.1:47829/callback
MAL_DEFAULT_PUBLIC_CLIENT_ID = ""
MAL_OAUTH_CALLBACK_HOST = "127.0.0.1"
MAL_OAUTH_CALLBACK_PORT = 47829
MAL_OAUTH_CALLBACK_PATH = "/callback"
MAL_DEFAULT_REDIRECT_URI = f"http://{MAL_OAUTH_CALLBACK_HOST}:{MAL_OAUTH_CALLBACK_PORT}{MAL_OAUTH_CALLBACK_PATH}"


def resolve_runtime_paths(
    *,
    is_frozen: bool | None = None,
    meipass: str | Path | None = None,
    executable: str | Path | None = None,
    source_root: Path | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Kaynak kod (Python), Portable (.exe + portable.flag) ve Kurulu (Setup .exe) modları
    için salt-okunur paket dizinini ve yazılabilir veri dizinini otomatik belirler.
    """
    frozen = bool(getattr(sys, "frozen", False)) if is_frozen is None else bool(is_frozen)
    env_map = os.environ if env is None else env
    src_root = source_root if source_root is not None else Path(__file__).resolve().parent.parent
    is_android = str(env_map.get("MEDYA_ANDROID", "")).strip() == "1" or bool(env_map.get("ANDROID_ARGUMENT"))
    override_data = str(env_map.get("MEDYA_DATA_DIR", "")).strip()
    override_bundle = str(env_map.get("MEDYA_BUNDLE_DIR", "")).strip()

    if override_data or override_bundle or is_android:
        bundle_dir = Path(override_bundle).resolve() if override_bundle else src_root
        data_dir = Path(override_data).resolve() if override_data else (src_root / "data")
        return {
            "is_frozen": frozen,
            "is_portable": True,
            "is_android": is_android,
            "base_dir": bundle_dir,
            "bundle_dir": bundle_dir,
            "app_dir": bundle_dir,
            "data_dir": data_dir,
        }

    if not frozen:
        return {
            "is_frozen": False,
            "is_portable": True,
            "is_android": False,
            "base_dir": src_root,
            "bundle_dir": src_root,
            "app_dir": src_root,
            "data_dir": src_root / "data",
        }

    exe_path = Path(executable if executable is not None else sys.executable).resolve()
    app_dir = exe_path.parent
    raw_meipass = meipass if meipass is not None else getattr(sys, "_MEIPASS", None)
    bundle_dir = Path(raw_meipass).resolve() if raw_meipass else app_dir

    portable_marker = (app_dir / "portable.flag").is_file() or str(env_map.get("MEDYA_PORTABLE", "")).strip() == "1"
    if portable_marker:
        data_dir = app_dir / "data"
    else:
        local_app = env_map.get("LOCALAPPDATA")
        if local_app:
            data_dir = Path(local_app) / "MedyaGunlugu" / "data"
        else:
            data_dir = Path.home() / ".local" / "share" / "MedyaGunlugu" / "data"

    return {
        "is_frozen": True,
        "is_portable": portable_marker,
        "is_android": False,
        "base_dir": bundle_dir,
        "bundle_dir": bundle_dir,
        "app_dir": app_dir,
        "data_dir": data_dir,
    }


_PATHS = resolve_runtime_paths()
IS_FROZEN: bool = _PATHS["is_frozen"]
IS_PORTABLE: bool = _PATHS["is_portable"]
IS_ANDROID: bool = _PATHS["is_android"]
BASE_DIR: Path = _PATHS["base_dir"]
BUNDLE_DIR: Path = _PATHS["bundle_dir"]
APP_DIR: Path = _PATHS["app_dir"]
STATIC_DIR: Path = BUNDLE_DIR / "static"
DATA_DIR: Path = _PATHS["data_dir"]
COVERS_DIR: Path = DATA_DIR / "covers"
GIFS_DIR: Path = DATA_DIR / "gifs"
PLUGINS_BUILTIN_DIR: Path = BUNDLE_DIR / "plugins"
PLUGINS_USER_DIR: Path = DATA_DIR / "plugins"
LOGS_DIR: Path = DATA_DIR / "logs"
LOG_FILE: Path = LOGS_DIR / "app.log"
DB_PATH: Path = DATA_DIR / "media_tracker.db"


def apply_runtime_paths(data_dir: str | Path, bundle_dir: str | Path | None = None, *, is_android: bool = False) -> dict[str, Any]:
    """Android (Chaquopy) veya özel başlatıcılar için çalışma dizinlerini canlı günceller."""
    global _PATHS, IS_FROZEN, IS_PORTABLE, IS_ANDROID, BASE_DIR, BUNDLE_DIR, APP_DIR
    global STATIC_DIR, DATA_DIR, COVERS_DIR, GIFS_DIR, PLUGINS_BUILTIN_DIR, PLUGINS_USER_DIR
    global LOGS_DIR, LOG_FILE, DB_PATH

    os.environ["MEDYA_DATA_DIR"] = str(Path(data_dir).resolve())
    if bundle_dir is not None:
        os.environ["MEDYA_BUNDLE_DIR"] = str(Path(bundle_dir).resolve())
    if is_android:
        os.environ["MEDYA_ANDROID"] = "1"

    _PATHS = resolve_runtime_paths()
    IS_FROZEN = _PATHS["is_frozen"]
    IS_PORTABLE = _PATHS["is_portable"]
    IS_ANDROID = _PATHS["is_android"]
    BASE_DIR = _PATHS["base_dir"]
    BUNDLE_DIR = _PATHS["bundle_dir"]
    APP_DIR = _PATHS["app_dir"]
    STATIC_DIR = BUNDLE_DIR / "static"
    DATA_DIR = _PATHS["data_dir"]
    COVERS_DIR = DATA_DIR / "covers"
    GIFS_DIR = DATA_DIR / "gifs"
    PLUGINS_BUILTIN_DIR = BUNDLE_DIR / "plugins"
    PLUGINS_USER_DIR = DATA_DIR / "plugins"
    LOGS_DIR = DATA_DIR / "logs"
    LOG_FILE = LOGS_DIR / "app.log"
    DB_PATH = DATA_DIR / "media_tracker.db"
    return dict(_PATHS)

VALID_CATEGORIES = {"game", "movie", "series", "anime", "manga", "book", "youtube"}
VALID_STATUSES = {"in_progress", "completed", "planned", "on_hold", "dropped"}
VALID_PRIORITIES = {"high", "medium", "low"}

DEFAULT_TIERS = [
    {"id": "S", "label": "S", "color": "#ff595e"},
    {"id": "A", "label": "A", "color": "#ff924c"},
    {"id": "B", "label": "B", "color": "#ffca3a"},
    {"id": "C", "label": "C", "color": "#8ac926"},
    {"id": "D", "label": "D", "color": "#1982c4"},
    {"id": "F", "label": "F", "color": "#8b5cf6"},
]

DEFAULT_SEARCH_ENGINES = {
    "game": [
        {"id": "se_hltb", "name": "HowLongToBeat", "url": "https://howlongtobeat.com/?q=%s"},
        {"id": "se_steam", "name": "Steam", "url": "https://store.steampowered.com/search/?term=%s"},
        {"id": "se_backloggd", "name": "Backloggd", "url": "https://www.backloggd.com/search/games/%s"},
    ],
    "movie": [
        {"id": "se_letterboxd", "name": "Letterboxd", "url": "https://letterboxd.com/search/%s/"},
        {"id": "se_imdb_m", "name": "IMDb", "url": "https://www.imdb.com/find/?q=%s&s=tt&ttype=ft"},
    ],
    "series": [
        {"id": "se_imdb_s", "name": "IMDb", "url": "https://www.imdb.com/find/?q=%s&s=tt&ttype=tv"},
        {"id": "se_tvmaze", "name": "TVMaze", "url": "https://www.tvmaze.com/search?q=%s"},
    ],
    "anime": [
        {"id": "se_anilist_a", "name": "AniList", "url": "https://anilist.co/search/anime?search=%s"},
        {"id": "se_mal_a", "name": "MyAnimeList", "url": "https://myanimelist.net/anime.php?q=%s"},
    ],
    "manga": [
        {"id": "se_mangadex", "name": "MangaDex", "url": "https://mangadex.org/titles?q=%s"},
        {"id": "se_anilist_m", "name": "AniList", "url": "https://anilist.co/search/manga?search=%s"},
        {"id": "se_mal_m", "name": "MyAnimeList", "url": "https://myanimelist.net/manga.php?q=%s"},
    ],
    "book": [
        {"id": "se_1000kitap", "name": "1000Kitap", "url": "https://1000kitap.com/ara?q=%s"},
        {"id": "se_goodreads", "name": "Goodreads", "url": "https://www.goodreads.com/search?q=%s"},
        {"id": "se_novelupdates", "name": "NovelUpdates", "url": "https://www.novelupdates.com/?s=%s&post_type=seriesplans"},
    ],
    "youtube": [
        {"id": "se_youtube", "name": "YouTube", "url": "https://www.youtube.com/results?search_query=%s"},
    ],
}

DEFAULT_WIDGET_CONFIG = {
    "default_tab": "progress",
    "categories": ["game", "movie", "series", "anime", "manga", "book"],
    "density": "poster",
    "always_on_top": False,
    "locked": False,
    "opacity": 0.96,
    "max_items": 12,
    "show_search_btn": True,
    "show_progress_bar": True,
    "hide_tabs": False,
    "releases_scope": "month",
    "releases_hype_only": False,
    "width": 390,
    "height": 600,
    "x": None,
    "y": None,
    "auto_refresh_sec": 10,
}

DEFAULT_EPISODE_SETTINGS = {
    "fetch_titles": True,
    "fetch_dates_runtime": True,
    "fetch_filler": True,
    "tmdb_api_key": "",
    "tmdb_language": "tr-TR",
}

DEFAULT_COVER_SETTINGS = {
    "steamgriddb_api_key": "",
}

DEFAULT_BROWSER_SETTINGS = {
    "app_window_engine": "auto",   # "auto" | "chromium" | "webview" | "browser"
    "app_browser": "auto",         # "auto" or detected browser id (zen, firefox, edge, chrome, ...)
    "external_browser": "system",  # "system" or detected browser id
    "oauth_browser": "system",     # "system" (mevcut oturum & reCAPTCHA uyumlu) | browser id | "chromium_clean" | "webview"
}

DEFAULT_APP_PREFERENCES = {
    "language": "tr",                # "tr" | "en"
    "theme": "dark",                 # "dark" | "oled" | "light"
    "card_density": "normal",        # "compact" | "normal" | "comfortable"
    "font_scale": "normal",          # "small" | "normal" | "large"
    "layout_mode": "auto",           # "auto" | "compact" | "wide"
    "auto_mini_sidebar": True,       # True | False
    "reduce_motion": False,          # True | False
    "startup_view": "dashboard",     # "dashboard" | "library" | "calendar" | "dramas" | "youtube"
    "default_library_mode": "grid",  # "grid" | "table"
    "default_library_sort": "updated_desc",
    "date_format": "tr_short",       # "tr_short" | "dmy" | "mdy" | "iso"
    "rating_scale": "ten",           # "ten" | "five"
    "confirm_delete": True,          # True | False
}


def default_unit_for_category(category: str) -> str:
    return {
        "game": "saat",
        "movie": "dk",
        "series": "bölüm",
        "anime": "bölüm",
        "manga": "bölüm",
        "book": "sayfa",
        "youtube": "dk",
    }.get(category, "birim")


def get_sample_entries() -> list[dict[str, Any]]:
    year = datetime.now().year
    return [
        {
            "title": "Elden Ring",
            "category": "game",
            "status": "completed",
            "start_date": f"{year}-01-12",
            "end_date": f"{year}-02-24",
            "progress_current": 112,
            "progress_total": 100,
            "progress_unit": "saat",
            "rating": 9.5,
            "platform_meta": "PC / Steam",
            "notes": "Keşif hissi ve boss savaşları inanılmazdı. Malenia birkaç günümü aldı ama değdi.",
            "cover_url": "",
            "favorite": True,
        },
        {
            "title": "Hades II",
            "category": "game",
            "status": "in_progress",
            "start_date": f"{year}-11-05",
            "end_date": "",
            "progress_current": 24,
            "progress_total": 45,
            "progress_unit": "saat",
            "rating": 9.0,
            "platform_meta": "PC",
            "notes": "Oynanış akıcılığı harika, her akşam birkaç run atıyorum.",
            "cover_url": "",
            "favorite": False,
        },
        {
            "title": "Dune: Part Two",
            "category": "movie",
            "status": "completed",
            "start_date": f"{year}-03-10",
            "end_date": f"{year}-03-10",
            "progress_current": 166,
            "progress_total": 166,
            "progress_unit": "dk",
            "rating": 9.5,
            "platform_meta": "Denis Villeneuve",
            "notes": "Ses tasarımı ve sinematografi yılın en iyisi.",
            "cover_url": "",
            "favorite": True,
        },
        {
            "title": "Severance",
            "category": "series",
            "status": "completed",
            "start_date": f"{year}-04-02",
            "end_date": f"{year}-04-14",
            "progress_current": 19,
            "progress_total": 19,
            "progress_unit": "bölüm",
            "rating": 9.0,
            "platform_meta": "Apple TV+",
            "notes": "Gizemi ve atmosferi çok sürükleyici, final bölümü nefes kesti.",
            "cover_url": "",
            "favorite": True,
        },
        {
            "title": "Frieren: Beyond Journey's End",
            "category": "anime",
            "status": "completed",
            "start_date": f"{year}-05-01",
            "end_date": f"{year}-05-19",
            "progress_current": 28,
            "progress_total": 28,
            "progress_unit": "bölüm",
            "rating": 10.0,
            "platform_meta": "Madhouse",
            "notes": "Müzikleri, dingin anlatımı ve karakter gelişimiyle başyapıt.",
            "cover_url": "",
            "favorite": True,
        },
        {
            "title": "Vagabond",
            "category": "manga",
            "status": "in_progress",
            "start_date": f"{year}-08-15",
            "end_date": "",
            "progress_current": 185,
            "progress_total": 327,
            "progress_unit": "bölüm",
            "rating": 9.5,
            "platform_meta": "Takehiko Inoue",
            "notes": "Çizimler sanat eseri seviyesinde.",
            "cover_url": "",
            "favorite": True,
        },
        {
            "title": "Dune",
            "category": "book",
            "status": "completed",
            "start_date": f"{year}-06-10",
            "end_date": f"{year}-07-04",
            "progress_current": 688,
            "progress_total": 688,
            "progress_unit": "sayfa",
            "rating": 9.0,
            "platform_meta": "Frank Herbert",
            "notes": "Evren kurgusu ve politik katmanlar filmi izledikten sonra bile büyüledi.",
            "cover_url": "",
            "favorite": False,
        },
        {
            "title": "Cyberpunk 2077: Phantom Liberty",
            "category": "game",
            "status": "planned",
            "start_date": "",
            "end_date": "",
            "progress_current": 0,
            "progress_total": 35,
            "progress_unit": "saat",
            "rating": 0,
            "platform_meta": "PC",
            "notes": "Kış tatilinde başlayacağım.",
            "cover_url": "",
            "favorite": False,
        },
    ]
