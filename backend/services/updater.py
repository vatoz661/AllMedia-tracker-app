# -*- coding: utf-8 -*-
"""
GitHub Güncelleme Denetleyicisi (Salt-Okunur — Asla Otomatik İndirme/Kurulum Yapmaz).

Kullanıcıya yalnızca GitHub Releases üzerinde daha yeni bir sürüm yayınlandığında
haber verir, "Neler Yeni?" sürüm notlarını ve ilgili platform indirme bağlantılarını gösterir.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .. import config, db, logger as app_logger

GITHUB_API_BASE = "https://api.github.com"
CACHE_TTL_SEC = 6 * 3600  # 6 saat (GitHub 60 istek/saat limitine saygılı)
VALID_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def parse_semver(raw: Any) -> tuple[int, ...]:
    """'v2.6.0-beta.1' veya '2.5.1' sürüm metnini karşılaştırılabilir sayı demetine çevirir."""
    s = str(raw or "").strip()
    if not s:
        return (0, 0, 0)
    m = re.search(r"(\d+(?:\.\d+){1,3})", s)
    if not m:
        return (0, 0, 0)
    parts = [int(x) for x in m.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:4])


def is_newer_version(latest: str, current: str) -> bool:
    """latest > current ise True döndürür (ön-sürüm olmayan sürüm aynı numaralı ön-sürümden büyüktür)."""
    lat_t = parse_semver(latest)
    cur_t = parse_semver(current)
    if lat_t != cur_t:
        return lat_t > cur_t
    # Same numeric version: stable > prerelease (e.g. 2.6.0 > 2.6.0-beta.1)
    lat_pre = "-" in str(latest or "")
    cur_pre = "-" in str(current or "")
    return cur_pre and not lat_pre


def _safe_github_url(url: str, fallback: str = "") -> str:
    u = str(url or "").strip()
    p = urllib.parse.urlparse(u)
    host = (p.hostname or "").lower()
    if p.scheme == "https" and (host == "github.com" or host.endswith(".githubusercontent.com")):
        return u
    return fallback


def _classify_asset(name: str) -> str:
    low = str(name or "").lower()
    if low.endswith(".apk"):
        return "android"
    if "setup" in low and low.endswith(".exe"):
        return "windows_setup"
    if "portable" in low and low.endswith(".zip"):
        return "windows_portable"
    if low.endswith(".exe") or low.endswith(".msi"):
        return "windows_setup"
    if low.endswith(".zip"):
        return "archive"
    return "other"


def load_update_settings() -> dict[str, Any]:
    base: dict[str, Any] = {
        "auto_check_on_start": True,
        "ignored_version": "",
        "repo": getattr(config, "GITHUB_REPO", "vatoz661/AllMedia-tracker-app"),
        "last_checked_epoch": 0,
        "last_checked_at": "",
        "cached_release": None,
    }
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE setting_key = 'update_checker_settings'"
            ).fetchone()
        finally:
            conn.close()
    if not row:
        return base
    try:
        raw = json.loads(row["value_json"])
        if isinstance(raw, dict):
            if "auto_check_on_start" in raw:
                base["auto_check_on_start"] = bool(raw.get("auto_check_on_start"))
            base["ignored_version"] = str(raw.get("ignored_version") or "").strip()[:40]
            repo = str(raw.get("repo") or "").strip()
            if VALID_REPO_RE.match(repo):
                base["repo"] = repo
            try:
                base["last_checked_epoch"] = int(raw.get("last_checked_epoch") or 0)
            except (TypeError, ValueError):
                base["last_checked_epoch"] = 0
            base["last_checked_at"] = str(raw.get("last_checked_at") or "").strip()[:40]
            if isinstance(raw.get("cached_release"), dict):
                base["cached_release"] = raw["cached_release"]
    except Exception:
        pass
    return base


def save_update_settings(patch: dict[str, Any]) -> dict[str, Any]:
    cur = load_update_settings()
    if isinstance(patch, dict):
        if "auto_check_on_start" in patch:
            cur["auto_check_on_start"] = bool(patch.get("auto_check_on_start"))
        if "ignored_version" in patch:
            cur["ignored_version"] = str(patch.get("ignored_version") or "").strip()[:40]
        if "repo" in patch:
            repo = str(patch.get("repo") or "").strip()
            if repo and VALID_REPO_RE.match(repo):
                cur["repo"] = repo
        if "last_checked_epoch" in patch:
            try:
                cur["last_checked_epoch"] = int(patch.get("last_checked_epoch") or 0)
            except (TypeError, ValueError):
                pass
        if "last_checked_at" in patch:
            cur["last_checked_at"] = str(patch.get("last_checked_at") or "").strip()[:40]
        if "cached_release" in patch:
            cur["cached_release"] = patch.get("cached_release") if isinstance(patch.get("cached_release"), dict) else None

    ts = db.now_iso()
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            conn.execute(
                """
                INSERT INTO settings (setting_key, value_json, updated_at)
                VALUES ('update_checker_settings', ?, ?)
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


def _github_get_json(path: str, timeout: float = 8.0) -> tuple[int, Any]:
    url = GITHUB_API_BASE.rstrip("/") + path
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"MedyaGunlugu/{config.APP_VERSION}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), json.loads(resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        return int(exc.code), None


def _normalize_release_payload(rel_obj: dict[str, Any], repo: str) -> dict[str, Any]:
    tag = str(rel_obj.get("tag_name") or rel_obj.get("name") or "").strip()
    latest_ver = tag.lstrip("vV") if re.match(r"^[vV]\d", tag) else tag
    fallback_url = f"https://github.com/{repo}/releases"
    rel_url = _safe_github_url(str(rel_obj.get("html_url") or ""), fallback=fallback_url)
    pub_raw = str(rel_obj.get("published_at") or rel_obj.get("created_at") or "").strip()
    pub_date = pub_raw[:10] if len(pub_raw) >= 10 else ""
    body = str(rel_obj.get("body") or "").strip()[:12000]
    name = str(rel_obj.get("name") or tag or f"v{latest_ver}").strip()[:140]

    assets_out: list[dict[str, Any]] = []
    for a in (rel_obj.get("assets") or [])[:12]:
        if not isinstance(a, dict):
            continue
        aname = str(a.get("name") or "").strip()[:120]
        dl_url = _safe_github_url(str(a.get("browser_download_url") or ""))
        if not aname or not dl_url:
            continue
        size_b = int(a.get("size") or 0)
        assets_out.append({
            "name": aname,
            "kind": _classify_asset(aname),
            "size_mb": round(size_b / (1024 * 1024), 2) if size_b > 0 else 0,
            "download_url": dl_url,
        })

    return {
        "tag_name": tag or f"v{latest_ver}",
        "latest_version": latest_ver,
        "release_name": name,
        "release_notes": body,
        "published_at": pub_date,
        "release_url": rel_url,
        "assets": assets_out,
    }


def _build_ui_response(
    cfg: dict[str, Any],
    rel: dict[str, Any] | None,
    *,
    cached: bool = False,
    offline: bool = False,
    no_releases: bool = False,
    message: str = "",
) -> dict[str, Any]:
    cur_ver = config.APP_VERSION
    repo = cfg["repo"]
    releases_page = f"https://github.com/{repo}/releases"
    latest_ver = str((rel or {}).get("latest_version") or cur_ver)
    has_update = bool(rel and latest_ver and is_newer_version(latest_ver, cur_ver))
    ignored_ver = str(cfg.get("ignored_version") or "").strip()
    is_ignored = bool(has_update and ignored_ver and (ignored_ver == latest_ver or ignored_ver == (rel or {}).get("tag_name")))

    return {
        "ok": True,
        "current_version": cur_ver,
        "latest_version": latest_ver,
        "tag_name": str((rel or {}).get("tag_name") or f"v{latest_ver}"),
        "has_update": has_update,
        "ignored": is_ignored,
        "show_banner": bool(has_update and not is_ignored),
        "release_name": str((rel or {}).get("release_name") or ""),
        "release_notes": str((rel or {}).get("release_notes") or ""),
        "published_at": str((rel or {}).get("published_at") or ""),
        "release_url": str((rel or {}).get("release_url") or releases_page),
        "releases_page": releases_page,
        "assets": list((rel or {}).get("assets") or []),
        "auto_check_on_start": bool(cfg.get("auto_check_on_start", True)),
        "ignored_version": ignored_ver,
        "repo": repo,
        "checked_at": str(cfg.get("last_checked_at") or ""),
        "cached": cached,
        "offline": offline,
        "no_releases": no_releases,
        "is_android": config.IS_ANDROID,
        "message": message,
    }


def check_for_updates(force: bool = False) -> dict[str, Any]:
    """
    GitHub Releases üzerinden yeni sürüm olup olmadığını kontrol eder.
    Hiçbir dosyayı otomatik indirmez veya kurmaz; yalnızca bilgi ve sürüm notlarını döndürür.
    """
    cfg = load_update_settings()
    now_ep = int(time.time())

    if not force and not cfg.get("auto_check_on_start", True):
        return _build_ui_response(
            cfg,
            cfg.get("cached_release"),
            cached=True,
            message="Açılışta otomatik güncelleme kontrolü kapalı.",
        )

    if not force and cfg.get("cached_release") and (now_ep - int(cfg.get("last_checked_epoch") or 0)) < CACHE_TTL_SEC:
        return _build_ui_response(cfg, cfg["cached_release"], cached=True)

    repo = cfg["repo"]
    try:
        status, data = _github_get_json(f"/repos/{repo}/releases/latest")
        if status == 404:
            # No published formal release yet -> check /releases?per_page=1 or /tags?per_page=1
            st_list, list_data = _github_get_json(f"/repos/{repo}/releases?per_page=1")
            if st_list == 200 and isinstance(list_data, list) and list_data:
                status, data = 200, list_data[0]
            else:
                st_tags, tags_data = _github_get_json(f"/repos/{repo}/tags?per_page=1")
                if st_tags == 200 and isinstance(tags_data, list) and tags_data:
                    tname = str(tags_data[0].get("name") or "").strip()
                    rel = {
                        "tag_name": tname,
                        "latest_version": tname.lstrip("vV"),
                        "release_name": f"Medya Günlüğü {tname}",
                        "release_notes": "Yeni sürüm etiketi yayınlandı. Değişiklik detayları için GitHub sayfasını açabilirsin.",
                        "published_at": "",
                        "release_url": f"https://github.com/{repo}/releases/tag/{urllib.parse.quote(tname)}",
                        "assets": [],
                    }
                    saved = save_update_settings({
                        "last_checked_epoch": now_ep,
                        "last_checked_at": db.now_iso(),
                        "cached_release": rel,
                    })
                    return _build_ui_response(saved, rel, cached=False)
                saved = save_update_settings({
                    "last_checked_epoch": now_ep,
                    "last_checked_at": db.now_iso(),
                })
                return _build_ui_response(
                    saved,
                    None,
                    no_releases=True,
                    message="GitHub deposunda henüz yayınlanmış bir Release bulunmuyor.",
                )

        if status == 403:
            return _build_ui_response(
                cfg,
                cfg.get("cached_release"),
                cached=True,
                offline=True,
                message="GitHub API hız limitine ulaşıldı; biraz sonra tekrar kontrol edebilirsin.",
            )

        if status != 200 or not isinstance(data, dict):
            return _build_ui_response(
                cfg,
                cfg.get("cached_release"),
                cached=True,
                offline=True,
                message=f"GitHub güncelleme bilgisi alınamadı (HTTP {status}).",
            )

        rel = _normalize_release_payload(data, repo)
        saved = save_update_settings({
            "last_checked_epoch": now_ep,
            "last_checked_at": db.now_iso(),
            "cached_release": rel,
        })
        resp = _build_ui_response(saved, rel, cached=False)
        if resp["has_update"]:
            app_logger.info("updater", f"Yeni GitHub sürümü bulundu: {resp['tag_name']} (mevcut: v{config.APP_VERSION})")
        return resp
    except (urllib.error.URLError, TimeoutError, OSError):
        return _build_ui_response(
            cfg,
            cfg.get("cached_release"),
            cached=True,
            offline=True,
            message="İnternet bağlantısı yok — çevrimdışı modda çalışıyor.",
        )
    except Exception as exc:
        app_logger.warning("updater", f"Güncelleme kontrolü başarısız: {exc}")
        return _build_ui_response(
            cfg,
            cfg.get("cached_release"),
            cached=True,
            offline=True,
            message="Güncelleme kontrolü sırasında hata oluştu.",
        )
