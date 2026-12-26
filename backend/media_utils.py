# -*- coding: utf-8 -*-
"""Ağ yardımcıları, saf Python görsel boyut tespiti, kapak/GIF önbellekleme ve YouTube çözücü."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import config, db

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 MedyaGunlugu/2.0"
)

# Production default is strictly False (blocks SSRF to localhost/LAN/metadata IPs).
# Offline unit tests may temporarily toggle this in-process for local mock image servers.
ALLOW_LOCAL_IMAGE_URLS_FOR_TEST = False

_PROXY_SYNC_LOCK = threading.Lock()
_INFLIGHT_URL_LOCKS: dict[str, threading.Lock] = {}
_HOST_SEMAPHORES: dict[str, threading.BoundedSemaphore] = {}
_HEALED_COVER_URLS: set[tuple[str, str]] = set()
_MAX_CONCURRENT_PER_HOST = 4


def assert_safe_public_http_url(url: str) -> str:
    """
    SSRF koruması: Görsel proxy ve uzak medya önbelleğinin yerel ağ (127.0.0.1, 10.x, 192.168.x,
    172.16.x, 169.254.169.254, ::1) adreslerine veya kimlik bilgili URL'lere istek atmasını engeller.
    """
    clean = str(url or "").strip()
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Sadece geçerli http/https URL desteklenir.")
    if parsed.username or parsed.password:
        raise ValueError("URL içinde kimlik bilgisi kullanılamaz.")
    if ALLOW_LOCAL_IMAGE_URLS_FOR_TEST:
        return clean

    host = parsed.hostname.strip().lower().rstrip(".")
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local") or host.endswith(".internal"):
        raise ValueError("Güvenlik engeli: Yerel ağ / localhost adreslerinden görsel çekilemez.")

    def _check_ip(ip_str: str) -> None:
        ip_obj = ipaddress.ip_address(ip_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise ValueError("Güvenlik engeli: Özel/yerel IP adreslerinden görsel çekilemez (SSRF koruması).")

    try:
        _check_ip(host)
        return clean
    except ValueError as exc:
        if "Güvenlik engeli" in str(exc):
            raise

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError:
        # DNS resolution failure will surface cleanly during urlopen
        return clean
    for info in infos:
        _check_ip(info[4][0])
    return clean


class _SafePublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_safe_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_SAFE_URL_OPENER = urllib.request.build_opener(_SafePublicRedirectHandler)


def fetch_url_bytes(url: str, timeout: float = 8.0) -> tuple[bytes, str]:
    clean = assert_safe_public_http_url(url)
    req = urllib.request.Request(
        clean,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        },
    )
    with _SAFE_URL_OPENER.open(req, timeout=timeout) as resp:
        ctype = resp.headers.get("Content-Type", "application/octet-stream").split(";")[0].strip()
        data = resp.read(12 * 1024 * 1024)
        return data, ctype


def post_json_url(url: str, payload: dict[str, Any], timeout: float = 10.0) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(8 * 1024 * 1024)
        return json.loads(raw.decode("utf-8", errors="replace"))


def url_exists_quick(url: str, timeout: float = 2.0) -> bool:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            return resp.status == 200 and (not ctype or ctype.startswith("image/"))
    except Exception:
        return False


def get_image_dimensions(raw: bytes) -> tuple[int, int] | None:
    """Saf Python ile PNG, JPEG, WEBP ve GIF görsellerinin (genişlik, yükseklik) boyutunu okur."""
    n = len(raw)
    if n < 10:
        return None
    if n >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR":
        w, h = struct.unpack(">II", raw[16:24])
        return (w, h) if w > 0 and h > 0 else None
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", raw[6:10])
        return (w, h) if w > 0 and h > 0 else None
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" and n >= 30:
        chunk = raw[12:16]
        if chunk == b"VP8X" and n >= 30:
            w = 1 + int.from_bytes(raw[24:27], "little")
            h = 1 + int.from_bytes(raw[27:30], "little")
            return (w, h)
        if chunk == b"VP8 " and n >= 30 and raw[23:26] == b"\x9d\x01\x2a":
            w = struct.unpack("<H", raw[26:28])[0] & 0x3FFF
            h = struct.unpack("<H", raw[28:30])[0] & 0x3FFF
            return (w, h) if w > 0 and h > 0 else None
        if chunk == b"VP8L" and n >= 25 and raw[20] == 0x2F:
            bits = struct.unpack("<I", raw[21:25])[0]
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            return (w, h)
    if raw[:2] == b"\xff\xd8":
        pos = 2
        while pos + 9 < n:
            if raw[pos] != 0xFF:
                pos += 1
                continue
            while pos < n and raw[pos] == 0xFF:
                pos += 1
            if pos >= n:
                break
            marker = raw[pos]
            pos += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if pos + 2 > n:
                break
            seg_len = struct.unpack(">H", raw[pos:pos + 2])[0]
            if seg_len < 2 or pos + seg_len > n:
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if pos + 7 <= n:
                    h, w = struct.unpack(">HH", raw[pos + 3:pos + 7])
                    return (w, h) if w > 0 and h > 0 else None
            pos += seg_len
    return None


def classify_orientation(w: int, h: int) -> str:
    if h >= w * 1.05:
        return "vertical"
    if w >= h * 1.15:
        return "horizontal"
    return "square"


def infer_image_ext(url: str, ctype: str) -> str | None:
    ext = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }.get(ctype.lower())
    if ext:
        return ext
    if not ctype.lower().startswith("image/"):
        path_ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
        if path_ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            return ".jpg" if path_ext == ".jpeg" else path_ext
        return None
    return ".jpg"


def save_cover_bytes(raw: bytes, ext: str = ".jpg") -> str:
    db.ensure_directories()
    if len(raw) > 10 * 1024 * 1024:
        raise ValueError("Görsel 10 MB'tan büyük olamaz.")
    ext = ext.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        ext = ".jpg"
    digest = hashlib.sha256(raw).hexdigest()[:18]
    filename = f"cover_{digest}{ext}"
    target = config.COVERS_DIR / filename
    if not target.exists():
        target.write_bytes(raw)
    return f"/api/covers/{filename}"


def fetch_cover_candidate(url: str, timeout: float = 6.0) -> dict[str, Any]:
    raw, ctype = fetch_url_bytes(url, timeout=timeout)
    ext = infer_image_ext(url, ctype)
    if not ext:
        raise ValueError("URL geçerli bir görsel döndürmedi.")
    dims = get_image_dimensions(raw)
    if dims:
        w, h = dims
        if w < 60 or h < 60:
            raise ValueError("Görsel çok küçük veya boş yer tutucu.")
        orientation = classify_orientation(w, h)
    else:
        w, h, orientation = 0, 0, "unknown"
    return {"raw": raw, "ext": ext, "width": w, "height": h, "orientation": orientation, "url": url}


def cache_remote_cover_detailed(
    url: str,
    fallback_url: str = "",
    fallback_urls: list[str] | None = None,
    prefer_vertical: bool = True,
) -> dict[str, Any]:
    """Aday kapak URL'lerini dener, dikey öncelikli en kaliteli görseli yerel önbelleğe kaydeder."""
    u_main = str(url or "").strip()
    if not u_main:
        raise ValueError("URL gerekli.")
    candidates = [u_main]
    if isinstance(fallback_urls, list):
        for fu in fallback_urls:
            s = str(fu or "").strip()
            if s and s not in candidates:
                candidates.append(s)
    fb = str(fallback_url or "").strip()
    if fb and fb not in candidates:
        candidates.append(fb)

    best_fallback: dict[str, Any] | None = None
    for cand in candidates:
        try:
            info = fetch_cover_candidate(cand, timeout=6.5)
            if not prefer_vertical or info["orientation"] == "vertical":
                local_url = save_cover_bytes(info["raw"], info["ext"])
                return {
                    "cover_url": local_url,
                    "cached": True,
                    "width": info["width"],
                    "height": info["height"],
                    "orientation": info["orientation"],
                }
            if best_fallback is None or (info["width"] * info["height"]) > (best_fallback["width"] * best_fallback["height"]):
                best_fallback = info
        except Exception:
            continue

    if best_fallback is not None:
        local_url = save_cover_bytes(best_fallback["raw"], best_fallback["ext"])
        return {
            "cover_url": local_url,
            "cached": True,
            "width": best_fallback["width"],
            "height": best_fallback["height"],
            "orientation": best_fallback["orientation"],
        }

    return {"cover_url": fb or u_main, "cached": False, "width": 0, "height": 0, "orientation": "unknown"}


def cache_remote_cover(url: str) -> str:
    info = fetch_cover_candidate(url, timeout=8.0)
    return save_cover_bytes(info["raw"], info["ext"])


def _get_inflight_url_lock(url_hash: str) -> threading.Lock:
    with _PROXY_SYNC_LOCK:
        if len(_INFLIGHT_URL_LOCKS) > 512:
            # Prune unlocked entries periodically
            stale = [k for k, lk in _INFLIGHT_URL_LOCKS.items() if not lk.locked()]
            for k in stale[:256]:
                _INFLIGHT_URL_LOCKS.pop(k, None)
        lk = _INFLIGHT_URL_LOCKS.get(url_hash)
        if lk is None:
            lk = threading.Lock()
            _INFLIGHT_URL_LOCKS[url_hash] = lk
        return lk


def _get_host_semaphore(host: str) -> threading.BoundedSemaphore:
    key = (host or "default").lower()
    with _PROXY_SYNC_LOCK:
        sem = _HOST_SEMAPHORES.get(key)
        if sem is None:
            sem = threading.BoundedSemaphore(_MAX_CONCURRENT_PER_HOST)
            _HOST_SEMAPHORES[key] = sem
        return sem


def _find_cached_proxy_cover(url_hash: str) -> tuple[bytes, str, str] | None:
    for ext, mime in (
        (".jpg", "image/jpeg"),
        (".png", "image/png"),
        (".webp", "image/webp"),
        (".gif", "image/gif"),
    ):
        fname = f"cover_u_{url_hash}{ext}"
        target = config.COVERS_DIR / fname
        if target.is_file():
            try:
                raw = target.read_bytes()
                if raw:
                    return raw, mime, f"/api/covers/{fname}"
            except OSError:
                continue
    return None


def clean_mal_cdn_fallback_url(url: str) -> str:
    """
    MAL load.json imzalı küçük önizleme URL'lerini (/r/96x136/images/...?s=...)
    imza süresi dolduğunda veya hata verdiğinde ham tam boy CDN URL'sine çevirir.
    """
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if "myanimelist.net" not in host:
        return ""
    new_path = re.sub(r"^/r/\d+x\d+(?=/images/)", "", parsed.path)
    if new_path == parsed.path and not parsed.query:
        return ""
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, new_path, "", "", ""))


def _heal_remote_cover_in_db(remote_url: str, local_cover_url: str) -> None:
    """Harici kapak yerelde önbelleğe alındığında veritabanındaki kayıtları otomatik yerel kapağa geçirir."""
    if not remote_url or not local_cover_url or not config.DB_PATH.exists():
        return
    cache_key = (str(config.DB_PATH), remote_url)
    with _PROXY_SYNC_LOCK:
        if cache_key in _HEALED_COVER_URLS:
            return
    try:
        with db.DB_LOCK:
            conn = db.get_db()
            try:
                conn.execute(
                    "UPDATE entries SET cover_url = ? WHERE cover_url = ?",
                    (local_cover_url, remote_url),
                )
                conn.execute(
                    "UPDATE calendar_events SET cover_url = ? WHERE cover_url = ?",
                    (local_cover_url, remote_url),
                )
                conn.commit()
            finally:
                conn.close()
        with _PROXY_SYNC_LOCK:
            if len(_HEALED_COVER_URLS) > 4096:
                _HEALED_COVER_URLS.clear()
            _HEALED_COVER_URLS.add(cache_key)
    except Exception:
        pass


def fetch_or_cache_proxy_image(target_url: str) -> tuple[bytes, str, str]:
    """
    /api/image-proxy isteklerini SSRF koruması, kalıcı yerel disk önbelleği, tekil-uçuş (singleflight) kilidi,
    sunucu başına eşzamanlılık sınırı (CDN hız sınırı koruması), otomatik yeniden deneme ve
    SQLite kendi-kendini-onarma (self-healing) ile karşılar.
    """
    url = assert_safe_public_http_url(target_url)
    parsed = urllib.parse.urlparse(url)

    db.ensure_directories()
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:18]

    # 1. Hızlı disk önbelleği kontrolü (0 ağ isteği)
    hit = _find_cached_proxy_cover(url_hash)
    if hit is not None:
        _heal_remote_cover_in_db(url, hit[2])
        return hit

    url_lock = _get_inflight_url_lock(url_hash)
    with url_lock:
        # Eşzamanlı bekleyen ikinci istek için tekrar kontrol et
        hit = _find_cached_proxy_cover(url_hash)
        if hit is not None:
            _heal_remote_cover_in_db(url, hit[2])
            return hit

        candidates = [url]
        mal_fb = clean_mal_cdn_fallback_url(url)
        if mal_fb and mal_fb not in candidates:
            candidates.append(mal_fb)

        host_sem = _get_host_semaphore(parsed.hostname or "")
        last_exc: Exception | None = None
        raw: bytes = b""
        ctype: str = ""

        with host_sem:
            for cand in candidates:
                for attempt in range(2):
                    try:
                        fetched_raw, fetched_ctype = fetch_url_bytes(cand, timeout=12.0)
                        low_ct = fetched_ctype.lower()
                        if low_ct.startswith(("text/html", "application/json")) or len(fetched_raw) < 32:
                            raise ValueError(f"Görsel yerine geçersiz içerik döndü ({fetched_ctype or 'boş'})")
                        raw, ctype = fetched_raw, fetched_ctype
                        break
                    except urllib.error.HTTPError as exc:
                        last_exc = exc
                        # 429 veya 5xx geçici CDN hatalarında kısa bekleme sonrası tekrar dene
                        if exc.code in (408, 425, 429, 500, 502, 503, 504) and attempt == 0:
                            time.sleep(0.35)
                            continue
                        break
                    except Exception as exc:
                        last_exc = exc
                        if attempt == 0:
                            time.sleep(0.35)
                            continue
                        break
                if raw:
                    break

        if not raw:
            raise RuntimeError(str(last_exc or "Görsel indirilemedi."))

        ext = infer_image_ext(url, ctype) or ".jpg"
        mime = {
            ".jpg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".gif": "image/gif",
        }.get(ext, "image/jpeg")

        fname = f"cover_u_{url_hash}{ext}"
        final_path = config.COVERS_DIR / fname
        tmp_path = config.COVERS_DIR / f".tmp_{url_hash}_{threading.get_ident()}{ext}"
        try:
            tmp_path.write_bytes(raw)
            os.replace(tmp_path, final_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

        local_cover_url = f"/api/covers/{fname}"
        _heal_remote_cover_in_db(url, local_cover_url)
        return raw, mime, local_cover_url


def save_gif_bytes(raw: bytes, ext: str = ".gif") -> tuple[str, int, int]:
    db.ensure_directories()
    if len(raw) > 25 * 1024 * 1024:
        raise ValueError("GIF dosyası 25 MB'tan büyük olamaz.")
    ext = ext.lower()
    if ext not in (".gif", ".webp", ".png", ".jpg", ".jpeg"):
        ext = ".gif"
    dims = get_image_dimensions(raw)
    w, h = dims if dims else (0, 0)
    digest = hashlib.sha256(raw).hexdigest()[:18]
    filename = f"gif_{digest}{ext}"
    target = config.GIFS_DIR / filename
    if not target.exists():
        target.write_bytes(raw)
    return f"/api/gifs/file/{filename}", w, h


def cache_remote_gif(url: str) -> tuple[str, int, int, str]:
    target_url = url.strip()
    parsed = urllib.parse.urlparse(target_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Geçerli bir http/https GIF adresi girin.")

    raw, ctype = fetch_url_bytes(target_url, timeout=10.0)
    ctype_low = ctype.lower()

    if ctype_low.startswith("text/html"):
        html_text = raw.decode("utf-8", errors="replace")
        m_og = re.search(
            r'<meta[^>]+(?:property|name)=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            html_text,
            flags=re.I,
        ) or re.search(
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']og:image["\']',
            html_text,
            flags=re.I,
        )
        gif_match = re.search(r'https?://[^\s"\'<>]+\.gif(?:\?[^\s"\'<>]*)?', html_text, flags=re.I)
        extracted = (gif_match.group(0) if gif_match else (m_og.group(1) if m_og else "")).replace("&amp;", "&")
        if not extracted:
            raise ValueError("Bu sayfadan GIF çıkarılamadı. Doğrudan .gif linki yapıştır veya PC'den yükle.")
        raw, ctype = fetch_url_bytes(extracted, timeout=10.0)
        ctype_low = ctype.lower()
        target_url = extracted

    ext = infer_image_ext(target_url, ctype_low)
    if not ext:
        raise ValueError("URL geçerli bir GIF/görsel döndürmedi.")
    local_url, w, h = save_gif_bytes(raw, ext)
    return local_url, w, h, target_url


def extract_youtube_id(url: str) -> str:
    s = str(url or "").strip()
    if re.match(r"^[A-Za-z0-9_-]{11}$", s):
        return s
    parsed = urllib.parse.urlparse(s)
    host = (parsed.netloc or "").lower().removeprefix("www.").removeprefix("m.")
    if host == "youtu.be":
        vid = parsed.path.strip("/").split("/")[0]
        return vid if re.match(r"^[A-Za-z0-9_-]{11}$", vid) else ""
    if host in ("youtube.com", "music.youtube.com", "youtube-nocookie.com"):
        qs = urllib.parse.parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            vid = qs["v"][0]
            if re.match(r"^[A-Za-z0-9_-]{11}$", vid):
                return vid
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            vid = parts[1]
            if re.match(r"^[A-Za-z0-9_-]{11}$", vid):
                return vid
    return ""


def resolve_youtube_video(url: str) -> dict[str, Any]:
    vid = extract_youtube_id(url)
    if not vid:
        raise ValueError("Geçerli bir YouTube video linki girin (youtube.com/watch?v=... veya youtu.be/...).")

    canonical_url = f"https://www.youtube.com/watch?v={vid}"
    title = ""
    channel = ""
    oembed_thumb = ""

    try:
        oembed_url = f"https://www.youtube.com/oembed?url={urllib.parse.quote(canonical_url, safe='')}&format=json"
        raw, _ = fetch_url_bytes(oembed_url, timeout=8.0)
        data = json.loads(raw.decode("utf-8", errors="replace"))
        title = str(data.get("title") or "").strip()[:240]
        channel = str(data.get("author_name") or "").strip()[:160]
        oembed_thumb = str(data.get("thumbnail_url") or "").strip()
    except Exception:
        pass

    thumb_candidates = [
        f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg",
        f"https://i.ytimg.com/vi/{vid}/sddefault.jpg",
        f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
    ]
    if oembed_thumb and oembed_thumb not in thumb_candidates:
        thumb_candidates.append(oembed_thumb)

    local_cover = ""
    for cand in thumb_candidates:
        try:
            info = fetch_cover_candidate(cand, timeout=6.0)
            if info["width"] <= 120 and info["height"] <= 90:
                continue
            local_cover = save_cover_bytes(info["raw"], info["ext"])
            break
        except Exception:
            continue

    return {
        "video_id": vid,
        "source_url": canonical_url,
        "title": title,
        "platform_meta": channel,
        "cover_url": local_cover or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        "cached": bool(local_cover),
        "external_id": f"yt:{vid}",
    }
