# -*- coding: utf-8 -*-
"""
MangaDex API v5 Hibrit Senkronizasyon Servisi (Sıfır Dış Paket — Saf Python Stdlib).
Desteklenen 3 kırılmaz kanal (PC & Android uyumlu):
  A. Resmi MangaDex API v5 (OAuth2 Personal Client + 30 günlük Refresh Token + 2 Yönlü Push)
  B. Girişsiz Public MDList (CustomList URL / UUID -> GET /list/{id})
  C. Çevrimdışı JSON İçe Aktarım (MangaDex / MDList / Neko / Özel JSON)

Özellikler:
  - Yalnızca 'manga' kategorisine dokunur; diğer kategorilere asla müdahale etmez.
  - MangaDex attributes.links.mal ile MyAnimeList kayıtlarını çapraz tekilleştirir (çift kayıt oluşturmaz).
  - Şifre asla diske, DB'ye veya loglara yazılmaz; yalnızca ilk token değişiminde RAM'de kullanılır.
  - 5 req/s hız sınırına (<=4 req/s token-bucket + 429 Retry-After) ve özel User-Agent kuralına uyar.
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .. import config, db, logger as app_logger

MANGADEX_API_BASE = "https://api.mangadex.org"
MANGADEX_AUTH_TOKEN_URL = "https://auth.mangadex.org/realms/mangadex/protocol/openid-connect/token"
MANGADEX_UPLOADS_BASE = "https://uploads.mangadex.org"

VALID_CONFLICT_MODES = ("fill_missing", "update_from_mangadex", "add_only")
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)

MD_TO_LOCAL_STATUS = {
    "reading": "in_progress",
    "re_reading": "in_progress",
    "completed": "completed",
    "on_hold": "on_hold",
    "plan_to_read": "planned",
    "dropped": "dropped",
}

LOCAL_TO_MD_STATUS = {
    "in_progress": "reading",
    "completed": "completed",
    "on_hold": "on_hold",
    "planned": "plan_to_read",
    "dropped": "dropped",
}

DEFAULT_MANGADEX_SETTINGS: dict[str, Any] = {
    "client_id": "",
    "client_secret": "",
    "username": "",
    "user_id": "",
    "access_token": "",
    "refresh_token": "",
    "token_expires_at": 0,
    "conflict_mode": "fill_missing",  # fill_missing | update_from_mangadex | add_only
    "two_way_push": False,
    "include_read_markers": True,
    "include_synopsis": True,
    "include_nsfw": False,
    "auto_sync_on_start": False,
    "last_list_id": "",
    "last_sync_at": "",
    "last_sync_source": "",
    "last_sync_summary": "",
}

_RATE_LOCK = threading.Lock()
_LAST_REQ_TS = 0.0
_MIN_REQ_INTERVAL = 0.25  # <= 4 req/s (safely under MangaDex's 5 req/s global cap)


def _user_agent() -> str:
    return f"MedyaGunlugu/{config.APP_VERSION} (https://github.com/vatoz661/AllMedia-tracker-app)"


def _rate_limit_wait() -> None:
    global _LAST_REQ_TS
    # Skip throttle when pointing at local loopback mock server during automated tests
    if MANGADEX_API_BASE.startswith(("http://127.0.0.1", "http://localhost")):
        return
    with _RATE_LOCK:
        now = time.monotonic()
        wait = _MIN_REQ_INTERVAL - (now - _LAST_REQ_TS)
        if wait > 0:
            time.sleep(wait)
        _LAST_REQ_TS = time.monotonic()


def _http_request_json(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body_bytes: bytes | None = None,
    timeout: int = 20,
    max_retries: int = 2,
) -> dict[str, Any]:
    req_headers = {
        "User-Agent": _user_agent(),
        "Accept": "application/json",
    }
    if headers:
        req_headers.update(headers)

    last_err: Exception | None = None
    for attempt in range(max_retries + 1):
        _rate_limit_wait()
        req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            if exc.code == 429 and attempt < max_retries:
                retry_hdr = exc.headers.get("x-ratelimit-retry-after") or exc.headers.get("Retry-After") or ""
                wait_sec = 1.5 * (attempt + 1)
                try:
                    val = float(retry_hdr)
                    if val > 1_000_000_000:
                        wait_sec = max(0.5, min(8.0, val - time.time()))
                    elif val > 0:
                        wait_sec = max(0.5, min(8.0, val))
                except (TypeError, ValueError):
                    pass
                time.sleep(wait_sec)
                last_err = exc
                continue
            detail = _extract_md_error_detail(err_body) or f"HTTP {exc.code}"
            raise RuntimeError(f"MangaDex API hatası ({exc.code}): {detail}") from exc
        except urllib.error.URLError as exc:
            last_err = exc
            if attempt < max_retries:
                time.sleep(0.5)
                continue
            raise RuntimeError(f"MangaDex sunucusuna ulaşılamadı: {exc.reason}") from exc
    raise RuntimeError(f"MangaDex isteği başarısız: {last_err}")


def _extract_md_error_detail(raw_body: str) -> str:
    if not raw_body:
        return ""
    try:
        parsed = json.loads(raw_body)
        if isinstance(parsed, dict):
            if parsed.get("error_description"):
                return str(parsed["error_description"])[:220]
            if parsed.get("error") and isinstance(parsed["error"], str):
                return str(parsed["error"])[:180]
            errs = parsed.get("errors")
            if isinstance(errs, list) and errs and isinstance(errs[0], dict):
                return str(errs[0].get("detail") or errs[0].get("title") or "")[:220]
    except Exception:
        pass
    return raw_body.strip()[:160]


# -------------------- Settings & Persistence --------------------

def sanitize_mangadex_settings(raw: Any, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    base = dict(DEFAULT_MANGADEX_SETTINGS)
    if isinstance(existing, dict):
        base.update(existing)
    if not isinstance(raw, dict):
        return base

    for str_k, max_l in (
        ("client_id", 160),
        ("client_secret", 240),
        ("username", 120),
        ("user_id", 80),
        ("access_token", 4096),
        ("refresh_token", 4096),
        ("last_list_id", 120),
        ("last_sync_at", 40),
        ("last_sync_source", 48),
        ("last_sync_summary", 280),
    ):
        if str_k in raw and raw.get(str_k) is not None:
            base[str_k] = str(raw.get(str_k) or "").strip()[:max_l]

    if "token_expires_at" in raw:
        try:
            base["token_expires_at"] = max(0, int(raw.get("token_expires_at") or 0))
        except (TypeError, ValueError):
            pass

    if "conflict_mode" in raw:
        cm = str(raw.get("conflict_mode") or "fill_missing").strip().lower()
        base["conflict_mode"] = cm if cm in VALID_CONFLICT_MODES else "fill_missing"

    for bool_k in (
        "two_way_push",
        "include_read_markers",
        "include_synopsis",
        "include_nsfw",
        "auto_sync_on_start",
    ):
        if bool_k in raw:
            base[bool_k] = bool(raw.get(bool_k))

    return base


def load_mangadex_settings() -> dict[str, Any]:
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE setting_key = 'mangadex_sync_settings'"
            ).fetchone()
        finally:
            conn.close()
    if not row:
        return dict(DEFAULT_MANGADEX_SETTINGS)
    try:
        return sanitize_mangadex_settings(json.loads(row["value_json"]))
    except Exception:
        return dict(DEFAULT_MANGADEX_SETTINGS)


def save_mangadex_settings(patch: dict[str, Any]) -> dict[str, Any]:
    ts = db.now_iso()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE setting_key = 'mangadex_sync_settings'"
            ).fetchone()
            prev = sanitize_mangadex_settings(json.loads(row["value_json"])) if row else dict(DEFAULT_MANGADEX_SETTINGS)
            merged = sanitize_mangadex_settings(patch, existing=prev)
            conn.execute(
                """
                INSERT INTO settings (setting_key, value_json, updated_at)
                VALUES ('mangadex_sync_settings', ?, ?)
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


def mask_mangadex_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    has_cid = bool(cfg.get("client_id"))
    has_csec = bool(cfg.get("client_secret"))
    has_refresh = bool(cfg.get("refresh_token"))
    has_access = bool(cfg.get("access_token"))
    return {
        "username": cfg.get("username", ""),
        "user_id": cfg.get("user_id", ""),
        "has_client_id": has_cid,
        "has_client_secret": has_csec,
        "connected": bool(has_refresh or has_access),
        "conflict_mode": cfg.get("conflict_mode", "fill_missing"),
        "two_way_push": bool(cfg.get("two_way_push", False)),
        "include_read_markers": bool(cfg.get("include_read_markers", True)),
        "include_synopsis": bool(cfg.get("include_synopsis", True)),
        "include_nsfw": bool(cfg.get("include_nsfw", False)),
        "auto_sync_on_start": bool(cfg.get("auto_sync_on_start", False)),
        "last_list_id": cfg.get("last_list_id", ""),
        "last_sync_at": cfg.get("last_sync_at", ""),
        "last_sync_source": cfg.get("last_sync_source", ""),
        "last_sync_summary": cfg.get("last_sync_summary", ""),
    }


def _extract_mangadex_id_from_row(row_dict: dict[str, Any]) -> str:
    ext = str(row_dict.get("external_id") or "").strip()
    if ext.lower().startswith("mangadex:"):
        cand = ext.split(":", 1)[1].strip()
        m = UUID_RE.search(cand)
        if m:
            return m.group(0).lower()
    rv = row_dict.get("review")
    if isinstance(rv, dict):
        cand = str(rv.get("mangadex_id") or "").strip()
        m = UUID_RE.search(cand)
        if m:
            return m.group(0).lower()
    src = str(row_dict.get("source_url") or "")
    if "mangadex.org/title/" in src.lower():
        m = UUID_RE.search(src)
        if m:
            return m.group(0).lower()
    return ""


def get_mangadex_sync_status() -> dict[str, Any]:
    cfg = load_mangadex_settings()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            rows = conn.execute("SELECT * FROM entries WHERE category = 'manga'").fetchall()
        finally:
            conn.close()
    total_manga = len(rows)
    linked = 0
    for r in rows:
        if _extract_mangadex_id_from_row(db.row_to_dict(r)):
            linked += 1
    return {
        "ok": True,
        "settings": mask_mangadex_settings(cfg),
        "stats": {
            "total_manga": total_manga,
            "linked_manga": linked,
        },
    }


# -------------------- OAuth2 Personal Client Auth --------------------

def _decode_jwt_payload(token: str) -> dict[str, Any]:
    parts = str(token or "").split(".")
    if len(parts) != 3:
        return {}
    try:
        pad = "=" * (-len(parts[1]) % 4)
        raw = base64.urlsafe_b64decode(parts[1] + pad)
        obj = json.loads(raw.decode("utf-8", errors="replace"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _token_missing_valid_sub(token: str) -> bool:
    """Gerçek Keycloak JWT'lerde sub claim'inin UUID formatında olduğunu doğrular (mock/opaque tokenları etkilemez)."""
    parts = str(token or "").split(".")
    if len(parts) != 3:
        return False
    payload = _decode_jwt_payload(token)
    if not payload:
        return False
    sub = str(payload.get("sub") or "").strip()
    return not bool(UUID_RE.fullmatch(sub))


def _raise_friendly_md_error(exc: Exception) -> None:
    msg = str(exc)
    if "invalid token sub format" in msg.lower():
        raise ValueError(
            "MangaDex oturum belirteci eksik 'openid/sub' kimliğiyle oluşturulmuş. "
            "Lütfen 'Bağlantıyı Kes' deyip tekrar 'MangaDex'e Bağlan' ile giriş yap "
            "(sorun sürerse MangaDex Settings → API Clients bölümünde istemcinin Approved olduğunu kontrol et veya yeni Personal Client oluştur)."
        ) from exc
    raise exc


def _exchange_token_form(form_fields: dict[str, str]) -> dict[str, Any]:
    encoded = urllib.parse.urlencode(form_fields).encode("utf-8")
    return _http_request_json(
        MANGADEX_AUTH_TOKEN_URL,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body_bytes=encoded,
        timeout=20,
        max_retries=1,
    )


def connect_personal_client(
    *,
    client_id: str = "",
    client_secret: str = "",
    username: str = "",
    password: str = "",
) -> dict[str, Any]:
    """
    Resmi MangaDex Personal Client OAuth2 girişi (grant_type=password + scope=openid).
    Şifre asla saklanmaz; sadece access_token (15dk) + refresh_token (30g) kaydedilir.
    """
    cur = load_mangadex_settings()
    cid = str(client_id or cur.get("client_id") or "").strip()
    csec = str(client_secret or cur.get("client_secret") or "").strip()
    uname = str(username or cur.get("username") or "").strip()
    pwd = str(password or "")

    if not cid or not csec:
        raise ValueError("MangaDex Personal Client ID ve Client Secret gereklidir.")
    if not uname or not pwd:
        raise ValueError("İlk bağlantı için MangaDex kullanıcı adı ve şifresi gereklidir (şifre asla kaydedilmez).")

    # MangaDex Keycloak requires `openid` scope so the JWT includes the mandatory UUID `sub` claim
    tok = _exchange_token_form(
        {
            "grant_type": "password",
            "client_id": cid,
            "client_secret": csec,
            "username": uname,
            "password": pwd,
            "scope": "openid groups profile email",
        }
    )
    access_token = str(tok.get("access_token") or "").strip()
    refresh_token = str(tok.get("refresh_token") or "").strip()
    expires_in = int(tok.get("expires_in") or 900)

    # Fallback: retry with minimal `scope=openid` if JWT still lacks UUID `sub`
    if access_token and _token_missing_valid_sub(access_token):
        try:
            tok2 = _exchange_token_form(
                {
                    "grant_type": "password",
                    "client_id": cid,
                    "client_secret": csec,
                    "username": uname,
                    "password": pwd,
                    "scope": "openid",
                }
            )
            if tok2.get("access_token"):
                tok = tok2
                access_token = str(tok.get("access_token") or "").strip()
                refresh_token = str(tok.get("refresh_token") or refresh_token).strip()
                expires_in = int(tok.get("expires_in") or 900)
        except Exception:
            pass

    if not access_token:
        raise RuntimeError("MangaDex erişim token'ı döndürmedi.")

    if _token_missing_valid_sub(access_token):
        raise ValueError(
            "MangaDex giriş sunucusu geçerli kullanıcı kimliği ('sub') içermeyen bir token döndürdü. "
            "MangaDex Settings → API Clients sayfasında Personal Client'ının durumunun 'Approved/Active' olduğunu kontrol et "
            "ve gerekirse eski istemciyi silip yeni bir Personal Client oluştur."
        )

    # Verify & fetch canonical user info via /user/me
    me_username = uname
    me_uid = ""
    try:
        me = _http_request_json(
            f"{MANGADEX_API_BASE}/user/me",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
            max_retries=1,
        )
        data = me.get("data") if isinstance(me, dict) else {}
        if isinstance(data, dict):
            me_uid = str(data.get("id") or "")
            attrs = data.get("attributes") if isinstance(data.get("attributes"), dict) else {}
            if attrs.get("username"):
                me_username = str(attrs["username"]).strip()
    except Exception as exc:
        if "invalid token sub format" in str(exc).lower():
            _raise_friendly_md_error(exc)

    saved = save_mangadex_settings(
        {
            "client_id": cid,
            "client_secret": csec,
            "username": me_username,
            "user_id": me_uid,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_expires_at": int(time.time()) + max(60, expires_in),
        }
    )
    app_logger.info("mangadex_sync", f"MangaDex Personal Client bağlandı: {me_username}")
    return {
        "ok": True,
        "message": f"MangaDex hesabı bağlandı: {me_username}",
        "settings": mask_mangadex_settings(saved),
    }


def _ensure_valid_access_token(force_refresh: bool = False) -> str:
    cfg = load_mangadex_settings()
    access = str(cfg.get("access_token") or "").strip()
    refresh = str(cfg.get("refresh_token") or "").strip()
    exp = int(cfg.get("token_expires_at") or 0)

    if access and not force_refresh and (exp == 0 or exp - 60 > int(time.time())):
        if _token_missing_valid_sub(access):
            force_refresh = True
        else:
            return access

    if not refresh:
        raise ValueError("MangaDex hesabı bağlı değil. Önce Personal Client ile bağlanmalısın.")
    cid = str(cfg.get("client_id") or "").strip()
    csec = str(cfg.get("client_secret") or "").strip()
    if not cid or not csec:
        raise ValueError("Token yenileme için MangaDex Client ID ve Client Secret eksik.")

    tok = _exchange_token_form(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh,
            "client_id": cid,
            "client_secret": csec,
            "scope": "openid",
        }
    )
    new_access = str(tok.get("access_token") or "").strip()
    new_refresh = str(tok.get("refresh_token") or refresh).strip()
    expires_in = int(tok.get("expires_in") or 900)
    if not new_access:
        raise RuntimeError("MangaDex oturumu yenilenemedi; lütfen yeniden bağlan.")
    if _token_missing_valid_sub(new_access):
        raise ValueError(
            "Mevcut MangaDex oturumu eski formatta ('openid/sub' eksik) alınmış. "
            "Lütfen 'Bağlantıyı Kes' deyip tekrar 'MangaDex'e Bağlan' ile giriş yap."
        )

    save_mangadex_settings(
        {
            "access_token": new_access,
            "refresh_token": new_refresh,
            "token_expires_at": int(time.time()) + max(60, expires_in),
        }
    )
    return new_access


def disconnect_mangadex(clear_credentials: bool = False) -> dict[str, Any]:
    patch: dict[str, Any] = {
        "access_token": "",
        "refresh_token": "",
        "token_expires_at": 0,
        "two_way_push": False,
    }
    if clear_credentials:
        patch["client_id"] = ""
        patch["client_secret"] = ""
        patch["user_id"] = ""
    saved = save_mangadex_settings(patch)
    app_logger.info("mangadex_sync", f"MangaDex bağlantısı kesildi (credentials_cleared={clear_credentials})")
    return {"ok": True, "settings": mask_mangadex_settings(saved)}


def test_mangadex_connection() -> dict[str, Any]:
    token = _ensure_valid_access_token()
    try:
        me = _http_request_json(
            f"{MANGADEX_API_BASE}/user/me",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
    except RuntimeError as exc:
        if "(401)" in str(exc):
            token = _ensure_valid_access_token(force_refresh=True)
            me = _http_request_json(
                f"{MANGADEX_API_BASE}/user/me",
                headers={"Authorization": f"Bearer {token}"},
                timeout=15,
            )
        else:
            _raise_friendly_md_error(exc)
    data = me.get("data") if isinstance(me, dict) else {}
    attrs = data.get("attributes") if isinstance(data, dict) and isinstance(data.get("attributes"), dict) else {}
    uname = str(attrs.get("username") or load_mangadex_settings().get("username") or "MangaDex")
    return {"ok": True, "username": uname, "message": f"Bağlantı doğrulandı: {uname}"}


# -------------------- MangaDex Data Fetching & Normalization --------------------

def _pick_localized(obj: Any, preferred: tuple[str, ...] = ("en", "ja-ro", "tr", "ja")) -> str:
    if isinstance(obj, str):
        return obj.strip()
    if not isinstance(obj, dict):
        return ""
    for lang in preferred:
        val = obj.get(lang)
        if isinstance(val, str) and val.strip():
            return val.strip()
    for val in obj.values():
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _clean_synopsis_md(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    # Strip markdown links [label](url) -> label and bold/italic markers
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"[*_`#>]+", "", s)
    s = re.sub(r"\r\n?", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()[:2500]


def _parse_chapter_float(val: Any) -> float:
    if val is None:
        return 0.0
    m = re.search(r"\d+(?:\.\d+)?", str(val).strip())
    if not m:
        return 0.0
    try:
        return float(m.group(0))
    except ValueError:
        return 0.0


def _norm_title_key(title: str) -> str:
    s = str(title or "").lower().strip()
    s = re.sub(r"[\s\-_:;,.!?/\\'\"()\[\]{}]+", "", s)
    return s


def _normalize_manga_object(
    obj: dict[str, Any],
    *,
    md_status: str = "",
    rating_val: float = 0.0,
    read_chapter: float = 0.0,
    include_synopsis: bool = True,
) -> dict[str, Any] | None:
    if not isinstance(obj, dict):
        return None
    md_id = str(obj.get("id") or "").strip().lower()
    if not md_id:
        return None
    attrs = obj.get("attributes") if isinstance(obj.get("attributes"), dict) else {}

    title = _pick_localized(attrs.get("title"), ("en", "ja-ro", "tr", "ja"))
    alt_titles: list[str] = []
    for alt in attrs.get("altTitles") or []:
        if isinstance(alt, dict):
            for v in alt.values():
                if isinstance(v, str) and v.strip() and v.strip() != title:
                    alt_titles.append(v.strip())
    if not title and alt_titles:
        title = alt_titles[0]
    if not title:
        return None

    # Cover art relationship -> vertical 512px cover
    cover_url = ""
    authors: list[str] = []
    for rel in obj.get("relationships") or []:
        if not isinstance(rel, dict):
            continue
        rtype = rel.get("type")
        rattrs = rel.get("attributes") if isinstance(rel.get("attributes"), dict) else {}
        if rtype == "cover_art" and rattrs.get("fileName") and not cover_url:
            fname = str(rattrs["fileName"]).strip()
            cover_url = f"{MANGADEX_UPLOADS_BASE}/covers/{md_id}/{fname}.512.jpg"
        elif rtype == "author" and rattrs.get("name"):
            authors.append(str(rattrs["name"]).strip())

    # Tags (genres & themes)
    tag_names: list[str] = []
    for tg in attrs.get("tags") or []:
        if not isinstance(tg, dict):
            continue
        tattrs = tg.get("attributes") if isinstance(tg.get("attributes"), dict) else {}
        if tattrs.get("group") in ("genre", "theme", "format"):
            tname = _pick_localized(tattrs.get("name"), ("en", "tr"))
            if tname and tname not in tag_names:
                tag_names.append(tname)

    links = attrs.get("links") if isinstance(attrs.get("links"), dict) else {}
    mal_raw = str(links.get("mal") or "").strip()
    mal_id = mal_raw if mal_raw.isdigit() else ""

    year = attrs.get("year")
    release_date = str(int(year)) if isinstance(year, int) and 1900 <= year <= 2100 else ""
    last_chap = _parse_chapter_float(attrs.get("lastChapter"))
    synopsis = ""
    if include_synopsis:
        synopsis = _clean_synopsis_md(_pick_localized(attrs.get("description"), ("tr", "en")))

    local_status = MD_TO_LOCAL_STATUS.get(str(md_status or "").strip().lower(), "planned")

    return {
        "mangadex_id": md_id,
        "mal_id": mal_id,
        "title": title[:200],
        "alt_titles": alt_titles[:12],
        "status": local_status,
        "md_status": str(md_status or "").strip().lower(),
        "rating": max(0.0, min(10.0, float(rating_val or 0.0))),
        "progress_current": max(0.0, float(read_chapter or 0.0)),
        "progress_total": max(0.0, float(last_chap or 0.0)),
        "cover_url": cover_url,
        "synopsis": synopsis,
        "tags": ", ".join(tag_names[:10]),
        "release_date": release_date,
        "platform_meta": ", ".join(authors[:2]) if authors else "MangaDex",
        "source_url": f"https://mangadex.org/title/{md_id}",
    }


def _fetch_manga_details_batch(manga_ids: list[str], include_nsfw: bool = False) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    clean_ids = list(dict.fromkeys(str(i).strip().lower() for i in manga_ids if UUID_RE.fullmatch(str(i).strip())))
    ratings = ["safe", "suggestive", "erotica"] + (["pornographic"] if include_nsfw else [])

    for start in range(0, len(clean_ids), 100):
        chunk = clean_ids[start : start + 100]
        params: list[tuple[str, str]] = [("limit", "100")]
        for mid in chunk:
            params.append(("ids[]", mid))
        for inc in ("cover_art", "author"):
            params.append(("includes[]", inc))
        for cr in ratings:
            params.append(("contentRating[]", cr))
        url = f"{MANGADEX_API_BASE}/manga?{urllib.parse.urlencode(params)}"
        res = _http_request_json(url, timeout=25)
        for item in res.get("data") or []:
            if isinstance(item, dict) and item.get("id"):
                out[str(item["id"]).lower()] = item
    return out


def _fetch_read_chapter_progress(manga_ids: list[str], token: str) -> dict[str, float]:
    """
    Okunan chapter UUID'lerini toplu çekip (/manga/read?grouped=true),
    yalnızca okunmuş bölümü olan serilerde /manga/{id}/aggregate ile en yüksek okunan bölüm numarasını hesaplar.
    """
    read_map: dict[str, set[str]] = {}
    clean_ids = list(dict.fromkeys(str(i).strip().lower() for i in manga_ids if UUID_RE.fullmatch(str(i).strip())))

    for start in range(0, len(clean_ids), 100):
        chunk = clean_ids[start : start + 100]
        params: list[tuple[str, str]] = [("grouped", "true")]
        for mid in chunk:
            params.append(("ids[]", mid))
        url = f"{MANGADEX_API_BASE}/manga/read?{urllib.parse.urlencode(params)}"
        try:
            res = _http_request_json(url, headers={"Authorization": f"Bearer {token}"}, timeout=20)
        except Exception:
            continue
        data = res.get("data")
        if isinstance(data, dict):
            for mid, ch_ids in data.items():
                if isinstance(ch_ids, list) and ch_ids:
                    read_map[str(mid).lower()] = {str(c).lower() for c in ch_ids if isinstance(c, str)}

    progress: dict[str, float] = {}
    for mid, read_uuids in read_map.items():
        if not read_uuids:
            continue
        try:
            agg = _http_request_json(f"{MANGADEX_API_BASE}/manga/{mid}/aggregate", timeout=15, max_retries=1)
        except Exception:
            continue
        best_ch = 0.0
        vols = agg.get("volumes") if isinstance(agg, dict) else {}
        if isinstance(vols, dict):
            for vobj in vols.values():
                if not isinstance(vobj, dict):
                    continue
                chaps = vobj.get("chapters")
                if not isinstance(chaps, dict):
                    continue
                for ch_num_str, ch_obj in chaps.items():
                    if not isinstance(ch_obj, dict):
                        continue
                    c_ids = set()
                    if ch_obj.get("id"):
                        c_ids.add(str(ch_obj["id"]).lower())
                    for oid in ch_obj.get("others") or []:
                        if isinstance(oid, str):
                            c_ids.add(oid.lower())
                    if c_ids & read_uuids:
                        num = _parse_chapter_float(ch_obj.get("chapter") or ch_num_str)
                        if num > best_ch:
                            best_ch = num
        if best_ch > 0:
            progress[mid] = best_ch
    return progress


# -------------------- Smart Merge & MAL Cross-Platform Deduplication --------------------

def _merge_mangadex_items(
    items: list[dict[str, Any]],
    *,
    conflict_mode: str = "fill_missing",
    source_label: str = "mangadex_api",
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
            rows = conn.execute("SELECT * FROM entries WHERE category = 'manga'").fetchall()
            by_md_id: dict[str, dict[str, Any]] = {}
            by_mal_id: dict[str, dict[str, Any]] = {}
            by_title: dict[str, dict[str, Any]] = {}

            for r in rows:
                d = db.row_to_dict(r)
                md = _extract_mangadex_id_from_row(d)
                if md:
                    by_md_id[md] = d
                ext = str(d.get("external_id") or "").strip().lower()
                m_mal = re.match(r"^mal[:_]manga:(\d+)$", ext)
                if m_mal:
                    by_mal_id[m_mal.group(1)] = d
                else:
                    src_u = str(d.get("source_url") or "")
                    m_url = re.search(r"myanimelist\.net/manga/(\d+)", src_u, re.IGNORECASE)
                    if m_url:
                        by_mal_id.setdefault(m_url.group(1), d)
                tk = _norm_title_key(d.get("title", ""))
                if tk:
                    by_title[tk] = d

            for item in items:
                md_id = item["mangadex_id"]
                mal_id = item.get("mal_id", "")

                # 1) MangaDex ID match -> 2) MAL cross-platform match -> 3) Title/AltTitle match
                existing = by_md_id.get(md_id)
                matched_via_mal = False
                if not existing and mal_id and mal_id in by_mal_id:
                    existing = by_mal_id[mal_id]
                    matched_via_mal = True
                if not existing:
                    tk = _norm_title_key(item["title"])
                    if tk and tk in by_title:
                        existing = by_title[tk]
                    else:
                        for alt in item.get("alt_titles") or []:
                            ak = _norm_title_key(alt)
                            if ak and ak in by_title:
                                existing = by_title[ak]
                                break

                if existing is None:
                    rv = {"mangadex_id": md_id}
                    if mal_id:
                        rv["mal_id"] = mal_id
                    ext_id = f"mangadex:{md_id}"
                    cur = conn.execute(
                        """
                        INSERT INTO entries (
                            title, category, status, start_date, end_date,
                            progress_current, progress_total, progress_unit,
                            rating, platform_meta, notes, cover_url, favorite,
                            external_id, source_url, tags, priority, synopsis, release_date, review_json, created_at, updated_at
                        ) VALUES (?, 'manga', ?, '', '', ?, ?, 'bölüm', ?, ?, '', ?, 0, ?, ?, ?, 'medium', ?, ?, ?, ?, ?)
                        """,
                        (
                            item["title"],
                            item["status"],
                            item["progress_current"],
                            item["progress_total"],
                            item["rating"],
                            item["platform_meta"],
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
                    new_id = cur.lastrowid
                    new_row = conn.execute("SELECT * FROM entries WHERE id = ?", (new_id,)).fetchone()
                    new_d = db.row_to_dict(new_row)
                    by_md_id[md_id] = new_d
                    if mal_id:
                        by_mal_id[mal_id] = new_d
                    by_title[_norm_title_key(item["title"])] = new_d
                    added += 1
                    continue

                if mode == "add_only":
                    skipped += 1
                    continue

                # Update existing manga entry (preserving MAL external_id if already present!)
                upd_fields: dict[str, Any] = {}
                cur_rv = dict(existing.get("review") or {}) if isinstance(existing.get("review"), dict) else {}
                if cur_rv.get("mangadex_id") != md_id:
                    cur_rv["mangadex_id"] = md_id
                    if mal_id and not cur_rv.get("mal_id"):
                        cur_rv["mal_id"] = mal_id
                    upd_fields["review_json"] = json.dumps(cur_rv, ensure_ascii=False)
                if not existing.get("external_id"):
                    upd_fields["external_id"] = f"mangadex:{md_id}"
                if not existing.get("source_url"):
                    upd_fields["source_url"] = item["source_url"]
                if matched_via_mal:
                    mal_linked += 1

                if not existing.get("cover_url") and item.get("cover_url"):
                    upd_fields["cover_url"] = item["cover_url"]
                if not existing.get("synopsis") and item.get("synopsis"):
                    upd_fields["synopsis"] = item["synopsis"]
                if not existing.get("tags") and item.get("tags"):
                    upd_fields["tags"] = item["tags"]
                if not existing.get("release_date") and item.get("release_date"):
                    upd_fields["release_date"] = item["release_date"]
                if not existing.get("platform_meta") and item.get("platform_meta"):
                    upd_fields["platform_meta"] = item["platform_meta"]

                cur_prog = float(existing.get("progress_current") or 0)
                cur_tot = float(existing.get("progress_total") or 0)
                cur_rat = float(existing.get("rating") or 0)

                if item["progress_total"] > 0 and (cur_tot <= 0 or mode == "update_from_mangadex"):
                    upd_fields["progress_total"] = item["progress_total"]

                if mode == "update_from_mangadex":
                    if item["status"] and item["status"] != existing.get("status"):
                        upd_fields["status"] = item["status"]
                    if item["rating"] > 0 and item["rating"] != cur_rat:
                        upd_fields["rating"] = item["rating"]
                    if item["progress_current"] > 0 and item["progress_current"] != cur_prog:
                        upd_fields["progress_current"] = item["progress_current"]
                else:
                    # fill_missing: keep higher local progress and existing local rating/status
                    if item["progress_current"] > cur_prog:
                        upd_fields["progress_current"] = item["progress_current"]
                    if cur_rat <= 0 and item["rating"] > 0:
                        upd_fields["rating"] = item["rating"]

                if upd_fields:
                    upd_fields["updated_at"] = ts
                    cols = ", ".join(f"{k} = ?" for k in upd_fields.keys())
                    vals = list(upd_fields.values()) + [existing["id"]]
                    conn.execute(f"UPDATE entries SET {cols} WHERE id = ?", vals)
                    updated += 1
                else:
                    skipped += 1

            conn.commit()
        finally:
            conn.close()

    summary = f"+{added} yeni, ~{updated} güncel, {skipped} değişmedi"
    if mal_linked:
        summary += f" ({mal_linked} MAL kaydıyla birleşti)"
    save_mangadex_settings(
        {
            "last_sync_at": ts,
            "last_sync_source": source_label,
            "last_sync_summary": summary,
        }
    )
    app_logger.info("mangadex_sync", f"MangaDex eşitleme ({source_label}): {summary}")
    return {
        "ok": True,
        "source": source_label,
        "total_fetched": len(items),
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "mal_linked": mal_linked,
        "summary": summary,
        **get_mangadex_sync_status(),
    }


# -------------------- Channel A: Official API v5 Pull --------------------

def sync_pull_from_mangadex(
    *,
    conflict_mode: str | None = None,
    include_read_markers: bool | None = None,
    include_synopsis: bool | None = None,
) -> dict[str, Any]:
    cfg = load_mangadex_settings()
    mode = str(conflict_mode or cfg.get("conflict_mode") or "fill_missing").strip().lower()
    use_markers = cfg.get("include_read_markers", True) if include_read_markers is None else bool(include_read_markers)
    use_syn = cfg.get("include_synopsis", True) if include_synopsis is None else bool(include_synopsis)
    use_nsfw = bool(cfg.get("include_nsfw", False))

    token = _ensure_valid_access_token()
    try:
        st_res = _http_request_json(
            f"{MANGADEX_API_BASE}/manga/status",
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
    except RuntimeError as exc:
        if "(401)" in str(exc):
            token = _ensure_valid_access_token(force_refresh=True)
            st_res = _http_request_json(
                f"{MANGADEX_API_BASE}/manga/status",
                headers={"Authorization": f"Bearer {token}"},
                timeout=20,
            )
        else:
            _raise_friendly_md_error(exc)

    statuses_map = st_res.get("statuses") if isinstance(st_res, dict) else {}
    if not isinstance(statuses_map, dict) or not statuses_map:
        return _merge_mangadex_items([], conflict_mode=mode, source_label="mangadex_api")

    manga_ids = [str(mid).lower() for mid in statuses_map.keys() if UUID_RE.fullmatch(str(mid).strip())]

    # Fetch user's 1-10 ratings in chunks (GET /rating?manga[]=...)
    ratings_map: dict[str, float] = {}
    for start in range(0, len(manga_ids), 100):
        chunk = manga_ids[start : start + 100]
        q = urllib.parse.urlencode([("manga[]", mid) for mid in chunk])
        try:
            r_res = _http_request_json(
                f"{MANGADEX_API_BASE}/rating?{q}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=15,
            )
            rmap = r_res.get("ratings") if isinstance(r_res, dict) else {}
            if isinstance(rmap, dict):
                for mid, robj in rmap.items():
                    if isinstance(robj, dict) and robj.get("rating") is not None:
                        ratings_map[str(mid).lower()] = float(robj["rating"])
        except Exception:
            pass

    details_map = _fetch_manga_details_batch(manga_ids, include_nsfw=use_nsfw)
    read_progress = _fetch_read_chapter_progress(manga_ids, token) if use_markers else {}

    normalized: list[dict[str, Any]] = []
    for mid in manga_ids:
        obj = details_map.get(mid)
        if not obj:
            continue
        item = _normalize_manga_object(
            obj,
            md_status=str(statuses_map.get(mid) or statuses_map.get(mid.upper()) or "reading"),
            rating_val=ratings_map.get(mid, 0.0),
            read_chapter=read_progress.get(mid, 0.0),
            include_synopsis=use_syn,
        )
        if item:
            normalized.append(item)

    return _merge_mangadex_items(normalized, conflict_mode=mode, source_label="mangadex_api")


# -------------------- Channel B: Public MDList (No Login Required) --------------------

def extract_mdlist_uuid(raw_input: str) -> str:
    m = UUID_RE.search(str(raw_input or "").strip())
    return m.group(0).lower() if m else ""


def sync_pull_public_list(list_url_or_id: str, *, conflict_mode: str | None = None) -> dict[str, Any]:
    list_id = extract_mdlist_uuid(list_url_or_id)
    if not list_id:
        raise ValueError("Geçerli bir MangaDex MDList linki veya UUID girilmelidir (örn. https://mangadex.org/list/<uuid>).")

    cfg = load_mangadex_settings()
    mode = str(conflict_mode or cfg.get("conflict_mode") or "fill_missing").strip().lower()
    use_syn = bool(cfg.get("include_synopsis", True))
    use_nsfw = bool(cfg.get("include_nsfw", False))

    res = _http_request_json(f"{MANGADEX_API_BASE}/list/{list_id}", timeout=20)
    data = res.get("data") if isinstance(res, dict) else {}
    rels = data.get("relationships") if isinstance(data, dict) else []
    manga_ids = [
        str(r.get("id")).lower()
        for r in (rels or [])
        if isinstance(r, dict) and r.get("type") == "manga" and r.get("id")
    ]
    if not manga_ids:
        raise ValueError("Bu MDList içinde manga bulunamadı veya liste gizli (private).")

    details_map = _fetch_manga_details_batch(manga_ids, include_nsfw=use_nsfw)
    normalized: list[dict[str, Any]] = []
    for mid in manga_ids:
        obj = details_map.get(mid)
        if not obj:
            continue
        item = _normalize_manga_object(obj, md_status="plan_to_read", include_synopsis=use_syn)
        if item:
            normalized.append(item)

    save_mangadex_settings({"last_list_id": list_id})
    out = _merge_mangadex_items(normalized, conflict_mode=mode, source_label="mangadex_list")
    attrs = data.get("attributes") if isinstance(data, dict) and isinstance(data.get("attributes"), dict) else {}
    out["list_name"] = str(attrs.get("name") or list_id)[:120]
    return out


# -------------------- Channel C: Offline JSON Import --------------------

def sync_import_json(raw_json: Any, *, conflict_mode: str | None = None) -> dict[str, Any]:
    cfg = load_mangadex_settings()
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

    raw_list: list[Any] = []
    if isinstance(parsed, list):
        raw_list = parsed
    elif isinstance(parsed, dict):
        if isinstance(parsed.get("data"), list):
            raw_list = parsed["data"]
        elif isinstance(parsed.get("manga"), list):
            raw_list = parsed["manga"]
        elif isinstance(parsed.get("items"), list):
            raw_list = parsed["items"]
        elif isinstance(parsed.get("entries"), list):
            raw_list = parsed["entries"]

    if not raw_list:
        raise ValueError("JSON içinde tanınabilir manga listesi bulunamadı.")

    normalized: list[dict[str, Any]] = []
    for rec in raw_list[:2000]:
        if not isinstance(rec, dict):
            continue
        # Native MangaDex API object format
        if isinstance(rec.get("attributes"), dict) and rec.get("id"):
            item = _normalize_manga_object(
                rec,
                md_status=str(rec.get("reading_status") or rec.get("status") or "plan_to_read"),
                rating_val=float(rec.get("rating") or 0),
                read_chapter=_parse_chapter_float(rec.get("chapter") or rec.get("progress_current")),
                include_synopsis=use_syn,
            )
            if item:
                normalized.append(item)
            continue

        # Flat JSON export format (e.g. Neko / MDList / custom JSON)
        title = str(rec.get("title") or rec.get("name") or "").strip()
        if not title:
            continue
        raw_id = str(rec.get("mangadex_id") or rec.get("md_id") or rec.get("id") or "").strip()
        m_uuid = UUID_RE.search(raw_id) or UUID_RE.search(str(rec.get("url") or rec.get("source_url") or ""))
        md_id = m_uuid.group(0).lower() if m_uuid else ""
        if not md_id:
            # Stable synthetic key only if no UUID
            md_id = f"local-{_norm_title_key(title)[:32]}"
        st_raw = str(rec.get("reading_status") or rec.get("status") or "plan_to_read").strip().lower()
        local_st = MD_TO_LOCAL_STATUS.get(st_raw, st_raw if st_raw in LOCAL_TO_MD_STATUS else "planned")
        mal_raw = str(rec.get("mal_id") or "").strip()
        normalized.append(
            {
                "mangadex_id": md_id,
                "mal_id": mal_raw if mal_raw.isdigit() else "",
                "title": title[:200],
                "alt_titles": [],
                "status": local_st,
                "md_status": st_raw,
                "rating": max(0.0, min(10.0, float(rec.get("rating") or rec.get("score") or 0))),
                "progress_current": _parse_chapter_float(rec.get("progress_current") or rec.get("chapter") or rec.get("chapters_read")),
                "progress_total": _parse_chapter_float(rec.get("progress_total") or rec.get("total_chapters")),
                "cover_url": str(rec.get("cover_url") or rec.get("cover") or "").strip()[:500],
                "synopsis": _clean_synopsis_md(str(rec.get("synopsis") or rec.get("description") or "")) if use_syn else "",
                "tags": str(rec.get("tags") or "").strip()[:300],
                "release_date": str(rec.get("release_date") or rec.get("year") or "").strip()[:20],
                "platform_meta": str(rec.get("author") or rec.get("platform_meta") or "MangaDex").strip()[:120],
                "source_url": f"https://mangadex.org/title/{md_id}" if UUID_RE.fullmatch(md_id) else str(rec.get("source_url") or "")[:400],
            }
        )

    if not normalized:
        raise ValueError("JSON içinde geçerli manga kaydı bulunamadı.")
    return _merge_mangadex_items(normalized, conflict_mode=mode, source_label="mangadex_json")


# -------------------- Two-Way Push (Status & Rating) --------------------

def push_entry_to_mangadex(entry: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(entry, dict) or str(entry.get("category") or "").lower() != "manga":
        return {"ok": False, "skipped": True, "reason": "Yalnızca manga kayıtları MangaDex'e gönderilir."}

    md_id = _extract_mangadex_id_from_row(entry)
    if not md_id:
        return {"ok": False, "skipped": True, "reason": "Bu manga kaydı MangaDex ID ile bağlı değil."}

    token = _ensure_valid_access_token()
    md_status = LOCAL_TO_MD_STATUS.get(str(entry.get("status") or "planned").lower(), "plan_to_read")
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    try:
        _http_request_json(
            f"{MANGADEX_API_BASE}/manga/{md_id}/status",
            method="POST",
            headers=headers,
            body_bytes=json.dumps({"status": md_status}).encode("utf-8"),
            timeout=15,
        )
    except RuntimeError as exc:
        if "(401)" in str(exc):
            token = _ensure_valid_access_token(force_refresh=True)
            headers["Authorization"] = f"Bearer {token}"
            _http_request_json(
                f"{MANGADEX_API_BASE}/manga/{md_id}/status",
                method="POST",
                headers=headers,
                body_bytes=json.dumps({"status": md_status}).encode("utf-8"),
                timeout=15,
            )
        else:
            _raise_friendly_md_error(exc)

    rating_sent = False
    try:
        rat = float(entry.get("rating") or 0)
    except (TypeError, ValueError):
        rat = 0.0
    if rat >= 0.5:
        md_rating = max(1, min(10, int(round(rat))))
        _http_request_json(
            f"{MANGADEX_API_BASE}/rating/{md_id}",
            method="POST",
            headers=headers,
            body_bytes=json.dumps({"rating": md_rating}).encode("utf-8"),
            timeout=15,
        )
        rating_sent = True

    return {"ok": True, "mangadex_id": md_id, "status": md_status, "rating_sent": rating_sent}


def maybe_auto_push_entry_async(entry: dict[str, Any]) -> None:
    if not isinstance(entry, dict) or str(entry.get("category") or "").lower() != "manga":
        return
    cfg = load_mangadex_settings()
    if not cfg.get("two_way_push") or not (cfg.get("refresh_token") or cfg.get("access_token")):
        return
    if not _extract_mangadex_id_from_row(entry):
        return

    entry_copy = dict(entry)

    def _worker() -> None:
        try:
            push_entry_to_mangadex(entry_copy)
        except Exception as exc:
            app_logger.warning("mangadex_sync", f"Otomatik MangaDex gönderimi başarısız ({entry_copy.get('title', '')}): {exc}")

    threading.Thread(target=_worker, name="MangaDexAutoPush", daemon=True).start()


def push_all_to_mangadex() -> dict[str, Any]:
    _ensure_valid_access_token()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            rows = conn.execute("SELECT * FROM entries WHERE category = 'manga'").fetchall()
        finally:
            conn.close()

    pushed = 0
    skipped = 0
    failed = 0
    for r in rows:
        d = db.row_to_dict(r)
        if not _extract_mangadex_id_from_row(d):
            skipped += 1
            continue
        try:
            res = push_entry_to_mangadex(d)
            if res.get("ok"):
                pushed += 1
            else:
                skipped += 1
        except Exception as exc:
            failed += 1
            app_logger.warning("mangadex_sync", f"Toplu gönderim hatası ({d.get('title', '')}): {exc}")

    ts = db.now_iso()
    summary = f"{pushed} gönderildi, {skipped} bağlı değil, {failed} hata"
    save_mangadex_settings(
        {
            "last_sync_at": ts,
            "last_sync_source": "mangadex_push_all",
            "last_sync_summary": summary,
        }
    )
    return {
        "ok": True,
        "pushed": pushed,
        "skipped": skipped,
        "failed": failed,
        "summary": summary,
        **get_mangadex_sync_status(),
    }
