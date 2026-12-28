# -*- coding: utf-8 -*-
"""
AniList GraphQL API v2 Hibrit Senkronizasyon Servisi (Sıfır Dış Paket — Saf Python Stdlib).
Desteklenen 3 kırılmaz kanal (PC & Android uyumlu):
  A. Girişsiz Kullanıcı Adı Çekimi (API anahtarı gerekmeden tek GraphQL sorgusuyla Anime & Manga)
  B. OAuth2 1 Yıllık Token (PIN / Implicit) — Özel listeler + 2 Yönlü Anlık Push (SaveMediaListEntry)
  C. Çevrimdışı JSON İçe Aktarım (AniList GraphQL / yedek JSON)

Özellikler:
  - Yalnızca 'anime' ve 'manga' kategorilerine dokunur; Bölüm Isı Haritası yerel kalır.
  - AniList media.idMal üzerinden MyAnimeList ve MangaDex kayıtlarıyla 3'lü çapraz tekilleştirme yapar.
  - score(format: POINT_10_DECIMAL) & scoreRaw (0-100) ile tüm AniList puan formatlarıyla %100 uyumludur.
  - Access token ve Client ID yedeklerde, LAN eşitlemede ve loglarda otomatik maskelenir.
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .. import config, db, logger as app_logger

ANILIST_GRAPHQL_URL = "https://graphql.anilist.co"
ANILIST_OAUTH_TOKEN_URL = "https://anilist.co/api/v2/oauth/token"
VALID_CONFLICT_MODES = ("fill_missing", "update_from_anilist", "add_only")

AL_TO_LOCAL_STATUS = {
    "CURRENT": "in_progress",
    "REPEATING": "in_progress",
    "COMPLETED": "completed",
    "PAUSED": "on_hold",
    "PLANNING": "planned",
    "DROPPED": "dropped",
}

LOCAL_TO_AL_STATUS = {
    "in_progress": "CURRENT",
    "completed": "COMPLETED",
    "on_hold": "PAUSED",
    "planned": "PLANNING",
    "dropped": "DROPPED",
}

DEFAULT_ANILIST_SETTINGS: dict[str, Any] = {
    "username": "",
    "user_id": 0,
    "client_id": "",
    "client_secret": "",
    "access_token": "",
    "score_format": "POINT_10_DECIMAL",
    "include_anime": True,
    "include_manga": True,
    "conflict_mode": "fill_missing",  # fill_missing | update_from_anilist | add_only
    "two_way_push": False,
    "include_synopsis": True,
    "auto_sync_on_start": False,
    "last_sync_at": "",
    "last_sync_source": "",
    "last_sync_summary": "",
}

_RATE_LOCK = threading.Lock()
_LAST_REQ_TS = 0.0
_MIN_REQ_INTERVAL = 0.75  # Respects both 90 req/min standard and 30 req/min degraded windows safely

_VIEWER_QUERY = """
query {
  Viewer {
    id
    name
    mediaListOptions {
      scoreFormat
    }
  }
}
"""

_MEDIA_LIST_COLLECTION_QUERY = """
query ($userName: String, $userId: Int, $type: MediaType) {
  MediaListCollection(userName: $userName, userId: $userId, type: $type) {
    user {
      id
      name
    }
    lists {
      name
      isCustomList
      entries {
        id
        mediaId
        status
        progress
        score(format: POINT_10_DECIMAL)
        notes
        startedAt { year month day }
        completedAt { year month day }
        media {
          id
          idMal
          type
          title {
            romaji
            english
            native
          }
          synonyms
          episodes
          chapters
          startDate { year month day }
          genres
          description(asHtml: false)
          coverImage {
            extraLarge
            large
          }
          siteUrl
        }
      }
    }
  }
}
"""

_SAVE_ENTRY_MUTATION = """
mutation (
  $mediaId: Int,
  $status: MediaListStatus,
  $progress: Int,
  $scoreRaw: Int,
  $startedAt: FuzzyDateInput,
  $completedAt: FuzzyDateInput
) {
  SaveMediaListEntry(
    mediaId: $mediaId,
    status: $status,
    progress: $progress,
    scoreRaw: $scoreRaw,
    startedAt: $startedAt,
    completedAt: $completedAt
  ) {
    id
    mediaId
    status
    progress
    score(format: POINT_10_DECIMAL)
  }
}
"""

_MEDIA_BY_MAL_ID_QUERY = """
query ($idMal: Int, $type: MediaType) {
  Media(idMal: $idMal, type: $type) {
    id
    idMal
    siteUrl
  }
}
"""

_MEDIA_BY_MAL_IDS_BATCH_QUERY = """
query ($malIds: [Int], $type: MediaType) {
  Page(page: 1, perPage: 50) {
    media(idMal_in: $malIds, type: $type) {
      id
      idMal
      siteUrl
    }
  }
}
"""

_MEDIA_SEARCH_QUERY = """
query ($search: String, $type: MediaType) {
  Page(page: 1, perPage: 5) {
    media(search: $search, type: $type) {
      id
      idMal
      title {
        romaji
        english
        native
      }
      synonyms
      siteUrl
    }
  }
}
"""


def _user_agent() -> str:
    return f"MedyaGunlugu/{config.APP_VERSION} (https://github.com/vatoz661/AllMedia-tracker-app)"


def _rate_limit_wait() -> None:
    global _LAST_REQ_TS
    if ANILIST_GRAPHQL_URL.startswith(("http://127.0.0.1", "http://localhost")):
        return
    with _RATE_LOCK:
        now = time.monotonic()
        wait = _MIN_REQ_INTERVAL - (now - _LAST_REQ_TS)
        if wait > 0:
            time.sleep(wait)
        _LAST_REQ_TS = time.monotonic()


def _graphql_request(
    query: str,
    variables: dict[str, Any] | None = None,
    *,
    access_token: str = "",
    timeout: int = 25,
    max_retries: int = 2,
) -> dict[str, Any]:
    payload = json.dumps({"query": query, "variables": variables or {}}, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": _user_agent(),
    }
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"

    last_err: Exception | None = None
    for attempt in range(max_retries + 1):
        _rate_limit_wait()
        req = urllib.request.Request(ANILIST_GRAPHQL_URL, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                parsed = json.loads(raw) if raw.strip() else {}
                if isinstance(parsed, dict) and parsed.get("errors"):
                    errs = parsed["errors"]
                    msg = str(errs[0].get("message") if isinstance(errs[0], dict) else errs[0])[:220]
                    raise RuntimeError(f"AniList GraphQL hatası: {msg}")
                return parsed.get("data") if isinstance(parsed, dict) and isinstance(parsed.get("data"), dict) else {}
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            if exc.code == 429 and attempt < max_retries:
                retry_hdr = exc.headers.get("Retry-After") or ""
                wait_sec = 2.0 * (attempt + 1)
                try:
                    val = float(retry_hdr)
                    if val > 0:
                        wait_sec = max(1.0, min(10.0, val))
                except (TypeError, ValueError):
                    pass
                time.sleep(wait_sec)
                last_err = exc
                continue
            detail = ""
            try:
                ep = json.loads(err_body)
                if isinstance(ep, dict) and isinstance(ep.get("errors"), list) and ep["errors"]:
                    detail = str(ep["errors"][0].get("message") or "")[:220]
            except Exception:
                detail = err_body.strip()[:180]
            if exc.code in (400, 401) and "invalid token" in detail.lower():
                raise ValueError("AniList erişim belirteci geçersiz veya süresi dolmuş (1 yıllık token). Lütfen yeniden bağlan.") from exc
            if exc.code == 404:
                raise ValueError("AniList kullanıcısı bulunamadı veya profili gizli.") from exc
            raise RuntimeError(f"AniList API hatası ({exc.code}): {detail or f'HTTP {exc.code}'}") from exc
        except urllib.error.URLError as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(0.5)
                continue
            raise RuntimeError(f"AniList sunucusuna ulaşılamadı: {exc.reason}") from exc
    raise RuntimeError(f"AniList isteği başarısız: {last_err}")


# -------------------- Settings & Status --------------------

def sanitize_anilist_settings(raw: Any, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    base = dict(DEFAULT_ANILIST_SETTINGS)
    if isinstance(existing, dict):
        base.update(existing)
    if not isinstance(raw, dict):
        return base

    if "username" in raw and raw.get("username") is not None:
        uname = str(raw.get("username") or "").strip()
        m = re.search(r"anilist\.co/user/([^/?#]+)", uname, flags=re.IGNORECASE)
        if m:
            uname = urllib.parse.unquote(m.group(1)).strip()
        base["username"] = uname.lstrip("@")[:80]

    if "user_id" in raw:
        try:
            base["user_id"] = max(0, int(raw.get("user_id") or 0))
        except (TypeError, ValueError):
            pass

    for sk, max_l in (
        ("client_id", 80),
        ("client_secret", 160),
        ("access_token", 4096),
        ("score_format", 40),
        ("last_sync_at", 40),
        ("last_sync_source", 48),
        ("last_sync_summary", 280),
    ):
        if sk in raw and raw.get(sk) is not None:
            base[sk] = str(raw.get(sk) or "").strip()[:max_l]

    if "conflict_mode" in raw:
        cm = str(raw.get("conflict_mode") or "fill_missing").strip().lower()
        base["conflict_mode"] = cm if cm in VALID_CONFLICT_MODES else "fill_missing"

    for bk in ("include_anime", "include_manga", "two_way_push", "include_synopsis", "auto_sync_on_start"):
        if bk in raw:
            base[bk] = bool(raw.get(bk))

    return base


def load_anilist_settings() -> dict[str, Any]:
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE setting_key = 'anilist_sync_settings'"
            ).fetchone()
        finally:
            conn.close()
    if not row:
        return dict(DEFAULT_ANILIST_SETTINGS)
    try:
        return sanitize_anilist_settings(json.loads(row["value_json"]))
    except Exception:
        return dict(DEFAULT_ANILIST_SETTINGS)


def save_anilist_settings(patch: dict[str, Any]) -> dict[str, Any]:
    ts = db.now_iso()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE setting_key = 'anilist_sync_settings'"
            ).fetchone()
            prev = sanitize_anilist_settings(json.loads(row["value_json"])) if row else dict(DEFAULT_ANILIST_SETTINGS)
            merged = sanitize_anilist_settings(patch, existing=prev)
            conn.execute(
                """
                INSERT INTO settings (setting_key, value_json, updated_at)
                VALUES ('anilist_sync_settings', ?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (json.dumps(merged, ensure_ascii=False), ts),
            )
            conn.commit()
        finally:
            conn.close()
    return merged


def mask_anilist_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    return {
        "username": cfg.get("username", ""),
        "user_id": int(cfg.get("user_id") or 0),
        "has_client_id": bool(cfg.get("client_id")),
        "has_client_secret": bool(cfg.get("client_secret")),
        "client_id": cfg.get("client_id", ""),
        "connected": bool(cfg.get("access_token")),
        "score_format": cfg.get("score_format", "POINT_10_DECIMAL"),
        "include_anime": bool(cfg.get("include_anime", True)),
        "include_manga": bool(cfg.get("include_manga", True)),
        "conflict_mode": cfg.get("conflict_mode", "fill_missing"),
        "two_way_push": bool(cfg.get("two_way_push", False)),
        "include_synopsis": bool(cfg.get("include_synopsis", True)),
        "auto_sync_on_start": bool(cfg.get("auto_sync_on_start", False)),
        "last_sync_at": cfg.get("last_sync_at", ""),
        "last_sync_source": cfg.get("last_sync_source", ""),
        "last_sync_summary": cfg.get("last_sync_summary", ""),
    }


def _extract_anilist_id_from_row(row_dict: dict[str, Any]) -> int:
    ext = str(row_dict.get("external_id") or "").strip().lower()
    if ext.startswith(("anilist_anime:", "anilist_manga:", "anilist:")):
        raw = ext.split(":", 1)[1].strip()
        if raw.isdigit():
            return int(raw)
    rv = row_dict.get("review")
    if isinstance(rv, dict):
        aid = rv.get("anilist_id")
        try:
            if aid and int(aid) > 0:
                return int(aid)
        except (TypeError, ValueError):
            pass
    src = str(row_dict.get("source_url") or "")
    m = re.search(r"anilist\.co/(?:anime|manga)/(\d+)", src, re.IGNORECASE)
    if m:
        return int(m.group(1))
    return 0


def _extract_mal_id_from_row(row_dict: dict[str, Any]) -> int:
    ext = str(row_dict.get("external_id") or "").strip().lower()
    m_ext = re.match(r"^mal[:_](?:anime|manga):(\d+)$", ext)
    if m_ext:
        return int(m_ext.group(1))
    rv = row_dict.get("review")
    if isinstance(rv, dict):
        mid = rv.get("mal_id")
        try:
            if mid and int(mid) > 0:
                return int(mid)
        except (TypeError, ValueError):
            pass
    src = str(row_dict.get("source_url") or "")
    m_url = re.search(r"myanimelist\.net/(?:anime|manga)/(\d+)", src, re.IGNORECASE)
    if m_url:
        return int(m_url.group(1))
    return 0


def get_anilist_sync_status() -> dict[str, Any]:
    cfg = load_anilist_settings()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            rows = conn.execute("SELECT * FROM entries WHERE category IN ('anime', 'manga')").fetchall()
        finally:
            conn.close()
    total_anime = 0
    total_manga = 0
    linked = 0
    for r in rows:
        d = db.row_to_dict(r)
        if d.get("category") == "anime":
            total_anime += 1
        elif d.get("category") == "manga":
            total_manga += 1
        if _extract_anilist_id_from_row(d) > 0:
            linked += 1
    return {
        "ok": True,
        "settings": mask_anilist_settings(cfg),
        "stats": {
            "total_anime": total_anime,
            "total_manga": total_manga,
            "linked_entries": linked,
        },
    }


# -------------------- OAuth2 Token Connect / Exchange / Test / Disconnect --------------------

def _looks_like_jwt(tok: str) -> bool:
    parts = str(tok or "").split(".")
    return len(parts) == 3 and parts[0].startswith("eyJ") and len(tok) >= 80


def exchange_authorization_code(
    code: str,
    *,
    client_id: str = "",
    client_secret: str = "",
    redirect_uri: str = "",
) -> dict[str, Any]:
    """Authorization Code (PIN veya callback ?code=...) değerini AniList /api/v2/oauth/token ile 1 yıllık Access Token'a çevirir."""
    cur = load_anilist_settings()
    cid = str(client_id or cur.get("client_id") or "").strip()
    csec = str(client_secret or cur.get("client_secret") or "").strip()
    clean_code = re.sub(r"\s+", "", str(code or "").strip())
    if "code=" in clean_code:
        m = re.search(r"[?&#]code=([^&\s]+)", clean_code)
        if m:
            clean_code = urllib.parse.unquote(m.group(1)).strip()
    if not cid or not csec:
        raise ValueError("Authorization Code / PIN değişimi için Client ID ve Client Secret gereklidir.")
    if not clean_code:
        raise ValueError("Authorization Code boş olamaz.")

    ruri = str(redirect_uri or "https://anilist.co/api/v2/oauth/pin").strip()
    body = json.dumps(
        {
            "grant_type": "authorization_code",
            "client_id": cid,
            "client_secret": csec,
            "redirect_uri": ruri,
            "code": clean_code,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        ANILIST_OAUTH_TOKEN_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": _user_agent(),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            tok_data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        err_txt = exc.read().decode("utf-8", errors="replace")[:260]
        raise ValueError(f"AniList kod değişimi başarısız (HTTP {exc.code}): {err_txt}") from exc

    access_token = str(tok_data.get("access_token") or "").strip()
    if not access_token:
        raise ValueError("AniList token sunucusu access_token döndürmedi.")
    return connect_with_token(access_token, client_id=cid, client_secret=csec)


def connect_with_token(
    access_token: str,
    *,
    client_id: str = "",
    client_secret: str = "",
    redirect_uri: str = "",
) -> dict[str, Any]:
    """1 yıllık AniList OAuth2 Access Token'ını (veya ?code=... / PIN'i) doğrulayıp kaydeder."""
    raw_in = str(access_token or "").strip()
    cur = load_anilist_settings()
    cid = str(client_id or cur.get("client_id") or "").strip()
    csec = str(client_secret or cur.get("client_secret") or "").strip()

    # If user pasted an Authorization Code callback URL (?code=...), exchange automatically
    if "code=" in raw_in and "access_token=" not in raw_in:
        return exchange_authorization_code(raw_in, client_id=cid, client_secret=csec, redirect_uri=redirect_uri)

    tok = raw_in
    # Allow pasting full redirect fragment URL like ...#access_token=...&token_type=Bearer
    if "access_token=" in tok:
        m = re.search(r"access_token=([^&\s]+)", tok)
        if m:
            tok = urllib.parse.unquote(m.group(1)).strip()
    if tok.lower().startswith("bearer "):
        tok = tok[7:].strip()
    # Strip any accidental quotes, newlines, or internal whitespace from copy-paste
    tok = re.sub(r"\s+", "", tok).strip("\"'")

    if not tok or len(tok) < 16:
        raise ValueError("Geçerli bir AniList Access Token yapıştırmalısın.")

    # If it doesn't look like a JWT and client_secret is available, try exchanging it as an Auth Code/PIN first
    if not _looks_like_jwt(tok) and cid and csec and len(tok) >= 24:
        try:
            return exchange_authorization_code(tok, client_id=cid, client_secret=csec, redirect_uri=redirect_uri)
        except Exception:
            pass

    try:
        data = _graphql_request(_VIEWER_QUERY, access_token=tok, timeout=15, max_retries=1)
    except ValueError as exc:
        if not _looks_like_jwt(tok):
            app_logger.warning(
                "anilist_sync",
                f"AniList token format uyumsuzluğu: len={len(tok)}, jwt_parts={len(tok.split('.'))}",
            )
            raise ValueError(
                "Yapıştırdığın değer geçerli bir AniList JWT Access Token değil "
                "(muhtemelen Client Secret veya Authorization Code/PIN yapıştırdın). "
                "AniList Developer sayfasında Redirect URL olarak uygulamanın Callback adresini "
                "(http://127.0.0.1:47821/api/sync/anilist/callback) ekleyip 'AniList ile Tek Tıkla Bağlan' butonunu kullan "
                "— veya /oauth/pin kodu kullanıyorsan Client Secret alanını da doldur."
            ) from exc
        raise

    viewer = data.get("Viewer") if isinstance(data, dict) else None
    if not isinstance(viewer, dict) or not viewer.get("id"):
        raise ValueError("AniList token doğrulanamadı (Viewer bilgisi alınamadı).")

    uid = int(viewer["id"])
    uname = str(viewer.get("name") or "").strip()
    opts = viewer.get("mediaListOptions") if isinstance(viewer.get("mediaListOptions"), dict) else {}
    sfmt = str(opts.get("scoreFormat") or "POINT_10_DECIMAL").strip()

    patch: dict[str, Any] = {
        "access_token": tok,
        "user_id": uid,
        "username": uname or cur.get("username", ""),
        "score_format": sfmt,
    }
    if not str(cur.get("access_token") or "").strip():
        patch["two_way_push"] = True
    if cid:
        patch["client_id"] = cid
    if csec:
        patch["client_secret"] = csec
    saved = save_anilist_settings(patch)
    app_logger.info("anilist_sync", f"AniList OAuth2 bağlandı: {uname} (#{uid})")
    return {
        "ok": True,
        "message": f"AniList hesabı bağlandı: {uname}",
        "settings": mask_anilist_settings(saved),
    }


def test_anilist_connection() -> dict[str, Any]:
    cfg = load_anilist_settings()
    tok = str(cfg.get("access_token") or "").strip()
    if not tok:
        raise ValueError("AniList OAuth2 token bağlı değil.")
    data = _graphql_request(_VIEWER_QUERY, access_token=tok, timeout=15, max_retries=1)
    viewer = data.get("Viewer") if isinstance(data, dict) else None
    if not isinstance(viewer, dict) or not viewer.get("id"):
        raise ValueError("AniList oturumu doğrulanamadı.")
    uname = str(viewer.get("name") or cfg.get("username") or "AniList")
    return {"ok": True, "username": uname, "message": f"Bağlantı doğrulandı: {uname}"}


def disconnect_anilist(clear_client_id: bool = False) -> dict[str, Any]:
    patch: dict[str, Any] = {
        "access_token": "",
        "user_id": 0,
        "two_way_push": False,
    }
    if clear_client_id:
        patch["client_id"] = ""
        patch["client_secret"] = ""
    saved = save_anilist_settings(patch)
    app_logger.info("anilist_sync", "AniList OAuth2 bağlantısı kesildi.")
    return {"ok": True, "settings": mask_anilist_settings(saved)}


# -------------------- Helpers & Normalization --------------------

def _fuzzy_date_to_iso(fd: Any) -> str:
    if not isinstance(fd, dict):
        return ""
    y = fd.get("year")
    if not y:
        return ""
    try:
        yi = int(y)
    except (TypeError, ValueError):
        return ""
    if not (1900 <= yi <= 2100):
        return ""
    m = fd.get("month")
    d = fd.get("day")
    if m and d:
        try:
            mi, di = int(m), int(d)
            if 1 <= mi <= 12 and 1 <= di <= 31:
                return f"{yi:04d}-{mi:02d}-{di:02d}"
        except (TypeError, ValueError):
            pass
    if m:
        try:
            mi = int(m)
            if 1 <= mi <= 12:
                return f"{yi:04d}-{mi:02d}-01"
        except (TypeError, ValueError):
            pass
    return f"{yi:04d}-01-01"


def _fuzzy_date_to_release(fd: Any) -> str:
    if not isinstance(fd, dict) or not fd.get("year"):
        return ""
    try:
        yi = int(fd["year"])
    except (TypeError, ValueError):
        return ""
    m, d = fd.get("month"), fd.get("day")
    if m and d:
        try:
            return f"{yi:04d}-{int(m):02d}-{int(d):02d}"
        except (TypeError, ValueError):
            pass
    return str(yi)


def _iso_to_fuzzy_date(iso_str: str) -> dict[str, int] | None:
    s = str(iso_str or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if not m:
        return None
    return {"year": int(m.group(1)), "month": int(m.group(2)), "day": int(m.group(3))}


def _clean_synopsis(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"\r\n?", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()[:2500]


def _norm_title_key(title: str) -> str:
    s = str(title or "").lower().strip()
    return re.sub(r"[\s\-_:;,.!?/\\'\"()\[\]{}]+", "", s)


def _normalize_al_entry(
    rec: dict[str, Any],
    *,
    category: str,
    include_synopsis: bool = True,
) -> dict[str, Any] | None:
    media = rec.get("media") if isinstance(rec.get("media"), dict) else {}
    al_id = media.get("id") or rec.get("mediaId") or rec.get("anilist_id")
    try:
        al_id_int = int(al_id)
    except (TypeError, ValueError):
        al_id_int = 0

    titles_obj = media.get("title") if isinstance(media.get("title"), dict) else {}
    title_romaji = str(titles_obj.get("romaji") or "").strip()
    title_en = str(titles_obj.get("english") or "").strip()
    title_native = str(titles_obj.get("native") or "").strip()
    title = title_en or title_romaji or title_native or str(rec.get("title") or "").strip()
    if not title:
        return None

    alt_titles: list[str] = []
    for cand in (title_romaji, title_en, title_native, *(media.get("synonyms") or [])):
        cs = str(cand or "").strip()
        if cs and cs != title and cs not in alt_titles:
            alt_titles.append(cs)

    mal_raw = media.get("idMal") or rec.get("idMal") or rec.get("mal_id")
    mal_id = str(int(mal_raw)) if mal_raw and str(mal_raw).isdigit() else ""

    st_raw = str(rec.get("status") or "PLANNING").strip().upper()
    local_status = AL_TO_LOCAL_STATUS.get(st_raw, st_raw.lower() if st_raw.lower() in LOCAL_TO_AL_STATUS else "planned")

    try:
        prog_cur = max(0.0, float(rec.get("progress") or rec.get("progress_current") or 0))
    except (TypeError, ValueError):
        prog_cur = 0.0

    raw_tot = media.get("episodes") if category == "anime" else media.get("chapters")
    if raw_tot is None:
        raw_tot = rec.get("progress_total")
    try:
        prog_tot = max(0.0, float(raw_tot or 0))
    except (TypeError, ValueError):
        prog_tot = 0.0

    try:
        rating = max(0.0, min(10.0, round(float(rec.get("score") or rec.get("rating") or 0), 2)))
    except (TypeError, ValueError):
        rating = 0.0

    cov_obj = media.get("coverImage") if isinstance(media.get("coverImage"), dict) else {}
    cover_url = str(cov_obj.get("extraLarge") or cov_obj.get("large") or rec.get("cover_url") or "").strip()[:500]
    genres = media.get("genres") if isinstance(media.get("genres"), list) else []
    tags = ", ".join(str(g).strip() for g in genres[:10] if str(g).strip()) or str(rec.get("tags") or "").strip()[:300]
    synopsis = _clean_synopsis(media.get("description") or rec.get("synopsis") or "") if include_synopsis else ""
    site_url = str(media.get("siteUrl") or rec.get("source_url") or "").strip()[:400]
    if not site_url and al_id_int > 0:
        site_url = f"https://anilist.co/{category}/{al_id_int}"

    return {
        "anilist_id": al_id_int,
        "mal_id": mal_id,
        "category": category,
        "title": title[:200],
        "alt_titles": alt_titles[:12],
        "status": local_status,
        "progress_current": prog_cur,
        "progress_total": prog_tot,
        "rating": rating,
        "start_date": _fuzzy_date_to_iso(rec.get("startedAt")) or str(rec.get("start_date") or "")[:10],
        "end_date": _fuzzy_date_to_iso(rec.get("completedAt")) or str(rec.get("end_date") or "")[:10],
        "notes": str(rec.get("notes") or "").strip()[:2000],
        "cover_url": cover_url,
        "synopsis": synopsis,
        "tags": tags,
        "release_date": _fuzzy_date_to_release(media.get("startDate")) or str(rec.get("release_date") or "")[:20],
        "source_url": site_url,
    }


# -------------------- Smart Merge & 3-Way Cross-Platform Deduplication --------------------

def _merge_anilist_items(
    items: list[dict[str, Any]],
    *,
    conflict_mode: str = "fill_missing",
    source_label: str = "anilist_graphql",
) -> dict[str, Any]:
    mode = conflict_mode if conflict_mode in VALID_CONFLICT_MODES else "fill_missing"
    ts = db.now_iso()
    added = 0
    updated = 0
    skipped = 0
    mal_linked = 0

    with db.DB_LOCK:
        conn = db.get_db()
        try:
            rows = conn.execute("SELECT * FROM entries WHERE category IN ('anime', 'manga')").fetchall()
            by_al: dict[tuple[str, int], dict[str, Any]] = {}
            by_mal: dict[tuple[str, str], dict[str, Any]] = {}
            by_title: dict[tuple[str, str], dict[str, Any]] = {}

            for r in rows:
                d = db.row_to_dict(r)
                cat = str(d.get("category") or "").lower()
                aid = _extract_anilist_id_from_row(d)
                if aid > 0:
                    by_al[(cat, aid)] = d
                mid = _extract_mal_id_from_row(d)
                if mid > 0:
                    by_mal[(cat, str(mid))] = d
                tk = _norm_title_key(d.get("title", ""))
                if tk:
                    by_title[(cat, tk)] = d

            for item in items:
                cat = item["category"]
                aid = int(item.get("anilist_id") or 0)
                mal_id = str(item.get("mal_id") or "").strip()

                existing = by_al.get((cat, aid)) if aid > 0 else None
                matched_via_mal = False
                if not existing and mal_id and (cat, mal_id) in by_mal:
                    existing = by_mal[(cat, mal_id)]
                    matched_via_mal = True
                if not existing:
                    tk = _norm_title_key(item["title"])
                    if tk and (cat, tk) in by_title:
                        existing = by_title[(cat, tk)]
                    else:
                        for alt in item.get("alt_titles") or []:
                            ak = _norm_title_key(alt)
                            if ak and (cat, ak) in by_title:
                                existing = by_title[(cat, ak)]
                                break

                if existing is None:
                    rv: dict[str, Any] = {}
                    if aid > 0:
                        rv["anilist_id"] = aid
                    if mal_id:
                        rv["mal_id"] = mal_id
                    ext_id = f"anilist_{cat}:{aid}" if aid > 0 else ""
                    cur = conn.execute(
                        """
                        INSERT INTO entries (
                            title, category, status, start_date, end_date,
                            progress_current, progress_total, progress_unit,
                            rating, platform_meta, notes, cover_url, favorite,
                            external_id, source_url, tags, priority, synopsis, release_date, review_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'bölüm', ?, 'AniList', ?, ?, 0, ?, ?, ?, 'medium', ?, ?, ?, ?, ?)
                        """,
                        (
                            item["title"],
                            cat,
                            item["status"],
                            item["start_date"],
                            item["end_date"],
                            item["progress_current"],
                            item["progress_total"],
                            item["rating"],
                            item["notes"],
                            item["cover_url"],
                            ext_id,
                            item["source_url"],
                            item["tags"],
                            item["synopsis"],
                            item["release_date"],
                            json.dumps(rv, ensure_ascii=False),
                            ts,
                            ts,
                        ),
                    )
                    new_row = conn.execute("SELECT * FROM entries WHERE id = ?", (cur.lastrowid,)).fetchone()
                    new_d = db.row_to_dict(new_row)
                    if aid > 0:
                        by_al[(cat, aid)] = new_d
                    if mal_id:
                        by_mal[(cat, mal_id)] = new_d
                    by_title[(cat, _norm_title_key(item["title"]))] = new_d
                    added += 1
                    continue

                if mode == "add_only":
                    skipped += 1
                    continue

                upd: dict[str, Any] = {}
                cur_rv = dict(existing.get("review") or {}) if isinstance(existing.get("review"), dict) else {}
                if aid > 0 and cur_rv.get("anilist_id") != aid:
                    cur_rv["anilist_id"] = aid
                    if mal_id and not cur_rv.get("mal_id"):
                        cur_rv["mal_id"] = mal_id
                    upd["review_json"] = json.dumps(cur_rv, ensure_ascii=False)
                if not existing.get("external_id") and aid > 0:
                    upd["external_id"] = f"anilist_{cat}:{aid}"
                if not existing.get("source_url") and item.get("source_url"):
                    upd["source_url"] = item["source_url"]
                if matched_via_mal:
                    mal_linked += 1

                for f in ("cover_url", "synopsis", "tags", "release_date", "start_date", "end_date", "notes"):
                    if not existing.get(f) and item.get(f):
                        upd[f] = item[f]

                cur_prog = float(existing.get("progress_current") or 0)
                cur_tot = float(existing.get("progress_total") or 0)
                cur_rat = float(existing.get("rating") or 0)

                if item["progress_total"] > 0 and (cur_tot <= 0 or mode == "update_from_anilist"):
                    upd["progress_total"] = item["progress_total"]

                if mode == "update_from_anilist":
                    if item["status"] and item["status"] != existing.get("status"):
                        upd["status"] = item["status"]
                    if item["rating"] > 0 and item["rating"] != cur_rat:
                        upd["rating"] = item["rating"]
                    if item["progress_current"] > 0 and item["progress_current"] != cur_prog:
                        upd["progress_current"] = item["progress_current"]
                    if item["start_date"] and item["start_date"] != existing.get("start_date"):
                        upd["start_date"] = item["start_date"]
                    if item["end_date"] and item["end_date"] != existing.get("end_date"):
                        upd["end_date"] = item["end_date"]
                else:
                    if item["progress_current"] > cur_prog:
                        upd["progress_current"] = item["progress_current"]
                    if cur_rat <= 0 and item["rating"] > 0:
                        upd["rating"] = item["rating"]

                if upd:
                    upd["updated_at"] = ts
                    cols = ", ".join(f"{k} = ?" for k in upd.keys())
                    vals = list(upd.values()) + [existing["id"]]
                    conn.execute(f"UPDATE entries SET {cols} WHERE id = ?", vals)
                    updated += 1
                else:
                    skipped += 1

            conn.commit()
        finally:
            conn.close()

    summary = f"+{added} yeni, ~{updated} güncel, {skipped} değişmedi"
    if mal_linked:
        summary += f" ({mal_linked} MAL/MangaDex kaydıyla birleşti)"
    save_anilist_settings(
        {
            "last_sync_at": ts,
            "last_sync_source": source_label,
            "last_sync_summary": summary,
        }
    )
    app_logger.info("anilist_sync", f"AniList eşitleme ({source_label}): {summary}")
    return {
        "ok": True,
        "source": source_label,
        "total_fetched": len(items),
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "mal_linked": mal_linked,
        "summary": summary,
        **get_anilist_sync_status(),
    }


# -------------------- Channel A & B: GraphQL Pull --------------------

def sync_pull_from_anilist(
    *,
    username: str = "",
    include_anime: bool | None = None,
    include_manga: bool | None = None,
    conflict_mode: str | None = None,
    include_synopsis: bool | None = None,
) -> dict[str, Any]:
    cfg = load_anilist_settings()
    token = str(cfg.get("access_token") or "").strip()
    uname = str(username or cfg.get("username") or "").strip()
    uid = int(cfg.get("user_id") or 0)

    if uname:
        m = re.search(r"anilist\.co/user/([^/?#]+)", uname, flags=re.IGNORECASE)
        if m:
            uname = urllib.parse.unquote(m.group(1)).strip()
        uname = uname.lstrip("@")

    if not uname and not (token and uid > 0):
        raise ValueError("AniList kullanıcı adını girmelisin veya OAuth2 ile bağlanmalısın.")

    inc_a = cfg.get("include_anime", True) if include_anime is None else bool(include_anime)
    inc_m = cfg.get("include_manga", True) if include_manga is None else bool(include_manga)
    if not inc_a and not inc_m:
        raise ValueError("En az bir kategori (Anime veya Manga) seçilmelidir.")

    mode = str(conflict_mode or cfg.get("conflict_mode") or "fill_missing").strip().lower()
    use_syn = cfg.get("include_synopsis", True) if include_synopsis is None else bool(include_synopsis)

    types_to_fetch: list[tuple[str, str]] = []
    if inc_a:
        types_to_fetch.append(("ANIME", "anime"))
    if inc_m:
        types_to_fetch.append(("MANGA", "manga"))

    collected: list[dict[str, Any]] = []
    seen_ids: set[tuple[str, int]] = set()
    resolved_uname = uname

    for gql_type, local_cat in types_to_fetch:
        variables: dict[str, Any] = {"type": gql_type}
        if token and uid > 0 and (not uname or uname.lower() == str(cfg.get("username") or "").lower()):
            variables["userId"] = uid
        else:
            variables["userName"] = uname
        data = _graphql_request(_MEDIA_LIST_COLLECTION_QUERY, variables, access_token=token)
        coll = data.get("MediaListCollection") if isinstance(data, dict) else {}
        if isinstance(coll, dict):
            uobj = coll.get("user") if isinstance(coll.get("user"), dict) else {}
            if uobj.get("name"):
                resolved_uname = str(uobj["name"]).strip()
            for lst in coll.get("lists") or []:
                if not isinstance(lst, dict):
                    continue
                for rec in lst.get("entries") or []:
                    if not isinstance(rec, dict):
                        continue
                    norm = _normalize_al_entry(rec, category=local_cat, include_synopsis=use_syn)
                    if not norm:
                        continue
                    key = (local_cat, norm["anilist_id"])
                    if norm["anilist_id"] > 0 and key in seen_ids:
                        continue
                    if norm["anilist_id"] > 0:
                        seen_ids.add(key)
                    collected.append(norm)

    if resolved_uname and resolved_uname != cfg.get("username"):
        save_anilist_settings({"username": resolved_uname})

    src_lbl = "anilist_oauth" if token else "anilist_public"
    return _merge_anilist_items(collected, conflict_mode=mode, source_label=src_lbl)


# -------------------- Channel C: Offline JSON Import --------------------

def sync_import_json(raw_json: Any, *, conflict_mode: str | None = None) -> dict[str, Any]:
    cfg = load_anilist_settings()
    mode = str(conflict_mode or cfg.get("conflict_mode") or "fill_missing").strip().lower()
    use_syn = bool(cfg.get("include_synopsis", True))

    parsed = raw_json
    if isinstance(raw_json, str):
        text = raw_json.strip()
        if not text:
            raise ValueError("İçe aktarılacak JSON içeriği boş.")
        try:
            parsed = json.loads(text)
        except Exception as exc:
            raise ValueError("Geçerli bir JSON formatı değil.") from exc

    raw_items: list[tuple[dict[str, Any], str]] = []

    def _collect_lists(lists_arr: list[Any], default_cat: str = "anime") -> None:
        for lst in lists_arr:
            if not isinstance(lst, dict):
                continue
            for e in lst.get("entries") or []:
                if isinstance(e, dict):
                    mtype = str((e.get("media") or {}).get("type") or e.get("type") or default_cat).lower()
                    cat = "manga" if mtype == "manga" else "anime"
                    raw_items.append((e, cat))

    if isinstance(parsed, dict):
        if isinstance(parsed.get("data"), dict) and isinstance(parsed["data"].get("MediaListCollection"), dict):
            _collect_lists(parsed["data"]["MediaListCollection"].get("lists") or [])
        elif isinstance(parsed.get("MediaListCollection"), dict):
            _collect_lists(parsed["MediaListCollection"].get("lists") or [])
        elif isinstance(parsed.get("lists"), list):
            _collect_lists(parsed["lists"])
        elif isinstance(parsed.get("entries"), list):
            for e in parsed["entries"]:
                if isinstance(e, dict):
                    cat = "manga" if str(e.get("category") or e.get("type") or "").lower() == "manga" else "anime"
                    raw_items.append((e, cat))
    elif isinstance(parsed, list):
        for e in parsed:
            if isinstance(e, dict):
                mtype = str((e.get("media") or {}).get("type") or e.get("category") or e.get("type") or "anime").lower()
                cat = "manga" if mtype == "manga" else "anime"
                raw_items.append((e, cat))

    normalized: list[dict[str, Any]] = []
    for rec, cat in raw_items[:3000]:
        norm = _normalize_al_entry(rec, category=cat, include_synopsis=use_syn)
        if norm:
            normalized.append(norm)

    if not normalized:
        raise ValueError("JSON içinde tanınabilir AniList Anime/Manga kaydı bulunamadı.")
    return _merge_anilist_items(normalized, conflict_mode=mode, source_label="anilist_json")


# -------------------- Two-Way Push (SaveMediaListEntry) --------------------

def _persist_linked_anilist_id(entry_id: int, category: str, al_id: int, *, mal_id: int = 0, site_url: str = "") -> None:
    if entry_id <= 0 or al_id <= 0:
        return
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute(
                "SELECT external_id, source_url, review_json FROM entries WHERE id = ?",
                (entry_id,),
            ).fetchone()
            if not row:
                return
            try:
                cur_rv = json.loads(row["review_json"] or "{}")
                if not isinstance(cur_rv, dict):
                    cur_rv = {}
            except Exception:
                cur_rv = {}
            upd: dict[str, Any] = {}
            if cur_rv.get("anilist_id") != al_id:
                cur_rv["anilist_id"] = al_id
                if mal_id > 0 and not cur_rv.get("mal_id"):
                    cur_rv["mal_id"] = str(mal_id)
                upd["review_json"] = json.dumps(cur_rv, ensure_ascii=False)
            if not str(row["external_id"] or "").strip():
                upd["external_id"] = f"anilist_{category}:{al_id}"
            if not str(row["source_url"] or "").strip() and site_url:
                upd["source_url"] = site_url[:400]
            if upd:
                cols = ", ".join(f"{k} = ?" for k in upd.keys())
                conn.execute(f"UPDATE entries SET {cols} WHERE id = ?", list(upd.values()) + [entry_id])
                conn.commit()
        finally:
            conn.close()


def _resolve_and_link_anilist_id(entry: dict[str, Any], *, access_token: str = "") -> int:
    al_id = _extract_anilist_id_from_row(entry)
    if al_id > 0:
        return al_id

    cat = str(entry.get("category") or "").strip().lower()
    if cat not in ("anime", "manga"):
        return 0
    gql_type = "MANGA" if cat == "manga" else "ANIME"
    entry_id = int(entry.get("id") or 0)

    # 1) Exact match via MAL ID (mal:anime:123 / mal:manga:2 / review.mal_id / source_url)
    mal_id = _extract_mal_id_from_row(entry)
    if mal_id > 0:
        try:
            data = _graphql_request(
                _MEDIA_BY_MAL_ID_QUERY,
                {"idMal": mal_id, "type": gql_type},
                access_token=access_token,
                timeout=12,
                max_retries=1,
            )
            media = data.get("Media") if isinstance(data, dict) else None
            if isinstance(media, dict) and media.get("id"):
                resolved_id = int(media["id"])
                site_url = str(media.get("siteUrl") or f"https://anilist.co/{cat}/{resolved_id}")
                _persist_linked_anilist_id(entry_id, cat, resolved_id, mal_id=mal_id, site_url=site_url)
                return resolved_id
        except Exception:
            pass

    # 2) Fallback: high-confidence title search on AniList
    title = str(entry.get("title") or "").strip()
    target_key = _norm_title_key(title)
    if not target_key:
        return 0
    try:
        data = _graphql_request(
            _MEDIA_SEARCH_QUERY,
            {"search": title[:140], "type": gql_type},
            access_token=access_token,
            timeout=12,
            max_retries=1,
        )
        page = data.get("Page") if isinstance(data, dict) else None
        candidates = page.get("media") if isinstance(page, dict) and isinstance(page.get("media"), list) else []
    except Exception:
        candidates = []

    best_media: dict[str, Any] | None = None
    best_score = 0.0
    target_tokens = {w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) >= 2}

    for cand in candidates:
        if not isinstance(cand, dict) or not cand.get("id"):
            continue
        t_obj = cand.get("title") if isinstance(cand.get("title"), dict) else {}
        all_names = [
            str(t_obj.get("english") or "").strip(),
            str(t_obj.get("romaji") or "").strip(),
            str(t_obj.get("native") or "").strip(),
            *(str(s or "").strip() for s in (cand.get("synonyms") or [])),
        ]
        for nm in all_names:
            if not nm:
                continue
            nk = _norm_title_key(nm)
            if not nk:
                continue
            if nk == target_key:
                best_media = cand
                best_score = 1.0
                break
            if len(target_key) >= 4 and (target_key in nk or nk in target_key):
                sc = min(len(target_key), len(nk)) / max(len(target_key), len(nk))
                if sc >= 0.72 and sc > best_score:
                    best_media = cand
                    best_score = sc
            elif target_tokens:
                cand_tokens = {w for w in re.findall(r"[a-z0-9]+", nm.lower()) if len(w) >= 2}
                if cand_tokens:
                    overlap = len(target_tokens & cand_tokens) / max(len(target_tokens), len(cand_tokens))
                    if overlap >= 0.75 and overlap > best_score:
                        best_media = cand
                        best_score = overlap
        if best_score >= 1.0:
            break

    if best_media and best_media.get("id"):
        resolved_id = int(best_media["id"])
        resolved_mal = int(best_media["idMal"]) if str(best_media.get("idMal") or "").isdigit() else mal_id
        site_url = str(best_media.get("siteUrl") or f"https://anilist.co/{cat}/{resolved_id}")
        _persist_linked_anilist_id(entry_id, cat, resolved_id, mal_id=resolved_mal, site_url=site_url)
        return resolved_id
    return 0


def push_entry_to_anilist(entry: dict[str, Any], *, allow_resolve: bool = True) -> dict[str, Any]:
    if not isinstance(entry, dict) or str(entry.get("category") or "").lower() not in ("anime", "manga"):
        return {"ok": False, "skipped": True, "reason": "Yalnızca Anime ve Manga kayıtları AniList'e gönderilir."}

    cfg = load_anilist_settings()
    token = str(cfg.get("access_token") or "").strip()
    if not token:
        raise ValueError("AniList'e gönderim için OAuth2 token ile bağlanmalısın.")

    al_id = _extract_anilist_id_from_row(entry)
    if al_id <= 0 and allow_resolve:
        al_id = _resolve_and_link_anilist_id(entry, access_token=token)
    if al_id <= 0:
        return {"ok": False, "skipped": True, "reason": "AniList üzerinde eşleşen başlık/ID bulunamadı."}

    al_status = LOCAL_TO_AL_STATUS.get(str(entry.get("status") or "planned").lower(), "PLANNING")
    try:
        prog = max(0, int(round(float(entry.get("progress_current") or 0))))
    except (TypeError, ValueError):
        prog = 0
    try:
        rat = float(entry.get("rating") or 0)
    except (TypeError, ValueError):
        rat = 0.0
    score_raw = max(0, min(100, int(round(rat * 10)))) if rat > 0 else 0

    variables: dict[str, Any] = {
        "mediaId": al_id,
        "status": al_status,
        "progress": prog,
        "scoreRaw": score_raw,
    }
    sd = _iso_to_fuzzy_date(entry.get("start_date") or "")
    ed = _iso_to_fuzzy_date(entry.get("end_date") or "")
    if sd:
        variables["startedAt"] = sd
    if ed:
        variables["completedAt"] = ed

    res = _graphql_request(_SAVE_ENTRY_MUTATION, variables, access_token=token, timeout=15)
    saved = res.get("SaveMediaListEntry") if isinstance(res, dict) else {}
    return {
        "ok": True,
        "anilist_id": al_id,
        "status": al_status,
        "progress": prog,
        "score_raw": score_raw,
        "remote": saved,
    }


def maybe_auto_push_entry_async(entry: dict[str, Any]) -> None:
    if not isinstance(entry, dict) or str(entry.get("category") or "").lower() not in ("anime", "manga"):
        return
    cfg = load_anilist_settings()
    if not cfg.get("two_way_push") or not cfg.get("access_token"):
        return

    entry_copy = dict(entry)

    def _worker() -> None:
        try:
            res = push_entry_to_anilist(entry_copy, allow_resolve=True)
            if res.get("ok"):
                app_logger.info(
                    "anilist_sync",
                    f"AniList'e otomatik gönderildi: {entry_copy.get('title', '')} (#{res.get('anilist_id')}, {res.get('status')}, bölüm={res.get('progress')})",
                )
            elif res.get("skipped"):
                app_logger.info(
                    "anilist_sync",
                    f"AniList otomatik gönderim atlandı ({entry_copy.get('title', '')}): {res.get('reason', '')}",
                )
        except Exception as exc:
            app_logger.warning("anilist_sync", f"Otomatik AniList gönderimi başarısız ({entry_copy.get('title', '')}): {exc}")

    threading.Thread(target=_worker, name="AniListAutoPush", daemon=True).start()


def push_all_to_anilist() -> dict[str, Any]:
    cfg = load_anilist_settings()
    token = str(cfg.get("access_token") or "").strip()
    if not token:
        raise ValueError("AniList'e toplu gönderim için önce OAuth2 token ile bağlanmalısın.")

    with db.DB_LOCK:
        conn = db.get_db()
        try:
            rows = conn.execute("SELECT * FROM entries WHERE category IN ('anime', 'manga')").fetchall()
        finally:
            conn.close()

    entries = [db.row_to_dict(r) for r in rows]

    # Batch-resolve unlinked entries that have a MAL ID (50 per GraphQL query -> ultra fast!)
    by_cat_mal: dict[str, list[tuple[dict[str, Any], int]]] = {"anime": [], "manga": []}
    for d in entries:
        if _extract_anilist_id_from_row(d) > 0:
            continue
        mid = _extract_mal_id_from_row(d)
        cat = str(d.get("category") or "").lower()
        if mid > 0 and cat in by_cat_mal:
            by_cat_mal[cat].append((d, mid))

    for cat, pairs in by_cat_mal.items():
        if not pairs:
            continue
        gql_type = "MANGA" if cat == "manga" else "ANIME"
        unique_mids = list(dict.fromkeys(mid for _, mid in pairs))
        mal_to_al: dict[int, tuple[int, str]] = {}
        for i in range(0, len(unique_mids), 50):
            chunk = unique_mids[i : i + 50]
            try:
                data = _graphql_request(
                    _MEDIA_BY_MAL_IDS_BATCH_QUERY,
                    {"malIds": chunk, "type": gql_type},
                    access_token=token,
                    timeout=15,
                    max_retries=1,
                )
                page = data.get("Page") if isinstance(data, dict) else None
                for m in (page.get("media") if isinstance(page, dict) else []) or []:
                    if isinstance(m, dict) and m.get("id") and m.get("idMal"):
                        mal_to_al[int(m["idMal"])] = (
                            int(m["id"]),
                            str(m.get("siteUrl") or f"https://anilist.co/{cat}/{int(m['id'])}"),
                        )
            except Exception:
                pass
        for d, mid in pairs:
            hit = mal_to_al.get(mid)
            if hit:
                al_id, site_url = hit
                _persist_linked_anilist_id(int(d.get("id") or 0), cat, al_id, mal_id=mid, site_url=site_url)
                rv = dict(d.get("review") or {}) if isinstance(d.get("review"), dict) else {}
                rv["anilist_id"] = al_id
                d["review"] = rv

    pushed = 0
    skipped = 0
    failed = 0
    title_resolved_budget = 15
    for d in entries:
        al_id = _extract_anilist_id_from_row(d)
        allow_res = False
        if al_id <= 0 and _extract_mal_id_from_row(d) <= 0 and title_resolved_budget > 0:
            title_resolved_budget -= 1
            allow_res = True
        if al_id <= 0 and not allow_res:
            skipped += 1
            continue
        try:
            res = push_entry_to_anilist(d, allow_resolve=allow_res)
            if res.get("ok"):
                pushed += 1
            else:
                skipped += 1
        except Exception as exc:
            failed += 1
            app_logger.warning("anilist_sync", f"AniList toplu gönderim hatası ({d.get('title', '')}): {exc}")

    ts = db.now_iso()
    summary = f"{pushed} gönderildi, {skipped} bağlı değil, {failed} hata"
    save_anilist_settings(
        {
            "last_sync_at": ts,
            "last_sync_source": "anilist_push_all",
            "last_sync_summary": summary,
        }
    )
    return {
        "ok": True,
        "pushed": pushed,
        "skipped": skipped,
        "failed": failed,
        "summary": summary,
        **get_anilist_sync_status(),
    }
