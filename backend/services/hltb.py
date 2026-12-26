# -*- coding: utf-8 -*-
"""HowLongToBeat (HLTB) süre çekme servisi — güncel hpKey/hpVal + dinamik uç nokta keşfi + toplu kıyaslama."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .. import db, logger as app_logger

HLTB_BASE = "https://howlongtobeat.com"
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
)

_CACHE_LOCK = threading.Lock()
_DISCOVERY_CACHE: dict[str, Any] = {
    "endpoint": "",
    "token": "",
    "hp_key": "",
    "hp_val": "",
    "fetched_at": 0.0,
}
_CACHE_TTL_SEC = 600.0  # 10 minutes


def _http_get_text(url: str, timeout: float = 6.0, extra_headers: dict[str, str] | None = None) -> str:
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "text/html,application/json,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"{HLTB_BASE}/",
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(3 * 1024 * 1024).decode("utf-8", errors="replace")


def _http_post_json(
    url: str,
    payload: dict[str, Any],
    *,
    token: str = "",
    hp_key: str = "",
    hp_val: str = "",
    timeout: float = 7.0,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    body_obj = dict(payload)
    if hp_key and hp_val:
        body_obj[hp_key] = hp_val
    body = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
    headers = {
        "User-Agent": _USER_AGENT,
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"{HLTB_BASE}/",
        "Origin": HLTB_BASE,
    }
    if token:
        headers["x-auth-token"] = token
    if hp_key:
        headers["x-hp-key"] = hp_key
    if hp_val:
        headers["x-hp-val"] = hp_val
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(3 * 1024 * 1024).decode("utf-8", errors="replace")
        return json.loads(raw)


def _discover_hltb_endpoint_and_token(force: bool = False) -> tuple[str, str, str, str]:
    """HLTB güncel arama uç noktasını ve x-auth-token + hpKey/hpVal çiftini keşfeder."""
    now = time.time()
    with _CACHE_LOCK:
        if not force and _DISCOVERY_CACHE["endpoint"] and (now - _DISCOVERY_CACHE["fetched_at"] < _CACHE_TTL_SEC):
            return (
                _DISCOVERY_CACHE["endpoint"],
                _DISCOVERY_CACHE["token"],
                _DISCOVERY_CACHE["hp_key"],
                _DISCOVERY_CACHE["hp_val"],
            )

    endpoint = ""
    token = ""
    hp_key = ""
    hp_val = ""

    # 1. Try modern HLTB init endpoints (/api/find/init, /api/search/init, /api/s/init)
    ts_ms = int(now * 1000)
    for init_path, matched_ep in (
        ("/api/find/init", "/api/find"),
        ("/api/search/init", "/api/search"),
        ("/api/s/init", "/api/s"),
    ):
        try:
            init_raw = _http_get_text(f"{HLTB_BASE}{init_path}?t={ts_ms}", timeout=4.5)
            init_json = json.loads(init_raw)
            if isinstance(init_json, dict) and init_json.get("token"):
                token = str(init_json["token"]).strip()
                hp_key = str(init_json.get("hpKey") or "").strip()
                hp_val = str(init_json.get("hpVal") or "").strip()
                endpoint = matched_ep
                break
        except Exception:
            continue

    # 2. Inspect homepage Next.js chunks to discover active search path (/api/find/..., /api/search/..., /api/locate/...)
    if not endpoint or not token:
        try:
            home_html = _http_get_text(f"{HLTB_BASE}/", timeout=6.0)
            script_paths = re.findall(r'src=["\'](/_next/static/chunks/[^"\']+\.js)["\']', home_html)
            script_paths.sort(key=lambda p: (0 if ("_app" in p or "pages/index" in p) else 1, p))
            for sp in script_paths[:10]:
                try:
                    js = _http_get_text(f"{HLTB_BASE}{sp}", timeout=5.0)
                except Exception:
                    continue
                m_concat = re.search(
                    r'fetch\(\s*["\'](/api/(?:find|search|s|locate)/?)["\']\s*\.concat\(([^)]+)\)',
                    js,
                )
                if m_concat:
                    base_ep = m_concat.group(1).rstrip("/")
                    parts = re.findall(r'["\']([a-zA-Z0-9_-]+)["\']', m_concat.group(2))
                    suffix = "".join(parts)
                    endpoint = f"{base_ep}/{suffix}" if suffix else base_ep
                    break
                m_direct = re.search(r'["\'](/api/(?:find|search|s|locate)/[a-zA-Z0-9]{6,32})["\']', js)
                if m_direct:
                    endpoint = m_direct.group(1)
                    break
                m_post = re.search(
                    r'fetch\(\s*["\'](/api/(?:find|search|locate))["\']\s*,\s*\{\s*method:\s*["\']POST["\']',
                    js,
                )
                if m_post:
                    endpoint = m_post.group(1)
                    break
        except Exception:
            pass

    if not endpoint:
        endpoint = "/api/find"

    with _CACHE_LOCK:
        _DISCOVERY_CACHE["endpoint"] = endpoint
        _DISCOVERY_CACHE["token"] = token
        _DISCOVERY_CACHE["hp_key"] = hp_key
        _DISCOVERY_CACHE["hp_val"] = hp_val
        _DISCOVERY_CACHE["fetched_at"] = now
    return endpoint, token, hp_key, hp_val


def _build_hltb_search_payload(title: str) -> dict[str, Any]:
    terms = [t for t in re.split(r"\s+", title.strip()) if t]
    return {
        "searchType": "games",
        "searchTerms": terms,
        "searchPage": 1,
        "size": 10,
        "searchOptions": {
            "games": {
                "userId": 0,
                "platform": "",
                "sortCategory": "popular",
                "rangeCategory": "main",
                "rangeTime": {"min": None, "max": None},
                "gameplay": {"perspective": "", "flow": "", "genre": "", "difficulty": ""},
                "rangeYear": {"min": "", "max": ""},
                "modifier": "",
            },
            "users": {"sortCategory": "postcount"},
            "lists": {"sortCategory": "follows"},
            "filter": "",
            "sort": 0,
            "randomizer": 0,
        },
        "useCache": True,
    }


def parse_hltb_rows(raw_data: dict[str, Any], query: str) -> list[dict[str, Any]]:
    rows = raw_data.get("data") if isinstance(raw_data, dict) else []
    if not isinstance(rows, list):
        return []

    def _sec_to_hours(sec: Any) -> float:
        try:
            val = float(sec or 0)
        except (TypeError, ValueError):
            return 0.0
        if val <= 0:
            return 0.0
        return round(val / 3600.0, 1)

    q_norm = db.norm_title_key(query)
    out: list[dict[str, Any]] = []
    for item in rows[:10]:
        if not isinstance(item, dict):
            continue
        gid = item.get("game_id")
        gname = str(item.get("game_name") or "").strip()
        if not gname:
            continue
        main_h = _sec_to_hours(item.get("comp_main"))
        plus_h = _sec_to_hours(item.get("comp_plus"))
        full_h = _sec_to_hours(item.get("comp_100"))
        rel_y = item.get("release_world") or ""
        img = str(item.get("game_image") or "").strip()
        norm_name = db.norm_title_key(gname)
        exact = 0 if norm_name == q_norm else (1 if (q_norm and (q_norm in norm_name or norm_name in q_norm)) else 2)
        out.append(
            {
                "hltb_id": int(gid) if isinstance(gid, int) and gid > 0 else 0,
                "game_name": gname,
                "main_hours": main_h,
                "main_extra_hours": plus_h,
                "completionist_hours": full_h,
                "release_year": int(rel_y) if str(rel_y).isdigit() else 0,
                "cover_url": f"{HLTB_BASE}/games/{img}" if img and not img.startswith("http") else img,
                "hltb_url": f"{HLTB_BASE}/game/{int(gid)}" if isinstance(gid, int) and gid > 0 else "",
                "source": "HowLongToBeat",
                "_rank": (exact, 0 if main_h > 0 else 1),
            }
        )
    out.sort(key=lambda r: r["_rank"])
    for r in out:
        r.pop("_rank", None)
    return out


def _unpack_discovery(disc: tuple[Any, ...]) -> tuple[str, str, str, str]:
    ep = str(disc[0] if len(disc) > 0 else "/api/find")
    tok = str(disc[1] if len(disc) > 1 else "")
    hpk = str(disc[2] if len(disc) > 2 else "")
    hpv = str(disc[3] if len(disc) > 3 else "")
    return ep, tok, hpk, hpv


def fetch_hltb_times(title: str) -> dict[str, Any]:
    """Oyun adı için HowLongToBeat sürelerini (Ana Hikaye, Ana+Yan, %100) çeker."""
    q = str(title or "").strip()
    if not q:
        raise ValueError("HowLongToBeat araması için oyun adı gerekli.")

    payload = _build_hltb_search_payload(q)
    endpoint, token, hp_key, hp_val = _unpack_discovery(_discover_hltb_endpoint_and_token(force=False))
    candidates = [endpoint]
    for fb in ("/api/find", "/api/search", "/api/locate"):
        if fb not in candidates:
            candidates.append(fb)

    last_err = ""
    for attempt in range(2):
        for ep in candidates:
            url = f"{HLTB_BASE}{ep}" if ep.startswith("/") else ep
            try:
                data = _http_post_json(
                    url,
                    payload,
                    token=token,
                    hp_key=hp_key,
                    hp_val=hp_val,
                    timeout=7.0,
                )
                parsed = parse_hltb_rows(data, q)
                if parsed:
                    return {
                        "ok": True,
                        "found": True,
                        "best": parsed[0],
                        "results": parsed[:6],
                        "source": "HowLongToBeat",
                        "search_url": f"{HLTB_BASE}/?q={urllib.parse.quote(q)}",
                    }
                return {
                    "ok": True,
                    "found": False,
                    "best": None,
                    "results": [],
                    "source": "HowLongToBeat",
                    "search_url": f"{HLTB_BASE}/?q={urllib.parse.quote(q)}",
                    "message": "HowLongToBeat üzerinde eşleşen oyun bulunamadı. Süreleri aşağıya manuel girebilirsin.",
                }
            except urllib.error.HTTPError as exc:
                last_err = f"HTTP {exc.code}"
                if exc.code in (401, 403, 404) and attempt == 0:
                    break
            except Exception as exc:
                last_err = str(exc)

        if attempt == 0:
            endpoint, token, hp_key, hp_val = _unpack_discovery(_discover_hltb_endpoint_and_token(force=True))
            candidates = [endpoint]

    app_logger.warning("hltb", f"HLTB sorgusu başarısız ({q}): {last_err}")
    return {
        "ok": True,
        "found": False,
        "best": None,
        "results": [],
        "source": "HowLongToBeat",
        "search_url": f"{HLTB_BASE}/?q={urllib.parse.quote(q)}",
        "message": f"HowLongToBeat şu an yanıt vermedi ({last_err or 'bağlantı hatası'}). HLTB linkinden bakıp süreleri manuel girebilirsin.",
    }


def fill_missing_hltb_benchmarks(limit: int = 15, delay_sec: float = 0.25) -> dict[str, Any]:
    """Kütüphanedeki oyunların eksik HLTB topluluk sürelerini (Ana/Ana+Yan/%100) nazikçe doldurur."""
    max_items = max(1, min(60, int(limit or 15)))
    candidates: list[dict[str, Any]] = []
    with db.DB_LOCK:
        conn = db.get_db()
        try:
            rows = conn.execute(
                "SELECT id, title, external_id, source_url, progress_total, review_json FROM entries WHERE category = 'game' ORDER BY updated_at DESC, id DESC"
            ).fetchall()
            for r in rows:
                try:
                    rev = json.loads(r["review_json"] or "{}")
                except Exception:
                    rev = {}
                hltb_box = rev.get("hltb") if isinstance(rev.get("hltb"), dict) else {}
                has_times = any(
                    float(hltb_box.get(k) or 0) > 0
                    for k in ("main_hours", "main_extra_hours", "completionist_hours")
                )
                if not has_times:
                    candidates.append(
                        {
                            "id": int(r["id"]),
                            "title": str(r["title"] or ""),
                            "external_id": str(r["external_id"] or ""),
                            "source_url": str(r["source_url"] or ""),
                            "progress_total": float(r["progress_total"] or 0),
                            "review": rev if isinstance(rev, dict) else {},
                        }
                    )
        finally:
            conn.close()

    total_missing = len(candidates)
    batch = candidates[:max_items]
    updated = 0
    failed = 0

    for idx, item in enumerate(batch):
        if idx > 0 and delay_sec > 0:
            time.sleep(delay_sec)
        try:
            res = fetch_hltb_times(item["title"])
            best = res.get("best") if res.get("found") else None
            if not isinstance(best, dict):
                failed += 1
                continue
            rev = dict(item["review"])
            cur_hltb = dict(rev.get("hltb") or {}) if isinstance(rev.get("hltb"), dict) else {}
            cur_hltb.update(
                {
                    "hltb_id": best.get("hltb_id") or cur_hltb.get("hltb_id", 0),
                    "main_hours": float(best.get("main_hours") or 0),
                    "main_extra_hours": float(best.get("main_extra_hours") or 0),
                    "completionist_hours": float(best.get("completionist_hours") or 0),
                    "hltb_url": str(best.get("hltb_url") or cur_hltb.get("hltb_url") or ""),
                    "source": "HowLongToBeat",
                }
            )
            rev["hltb"] = cur_hltb
            clean_rev = db.sanitize_review_data(rev)
            new_ext = item["external_id"] or (f"hltb:{best['hltb_id']}" if best.get("hltb_id") else "")
            new_src = item["source_url"] or str(best.get("hltb_url") or "")
            new_total = item["progress_total"]
            if new_total <= 0 and float(best.get("main_hours") or 0) > 0:
                new_total = float(best["main_hours"])

            with db.DB_LOCK:
                conn = db.get_db()
                try:
                    conn.execute(
                        "UPDATE entries SET external_id=?, source_url=?, progress_total=?, review_json=? WHERE id=?",
                        (new_ext, new_src, new_total, json.dumps(clean_rev, ensure_ascii=False), item["id"]),
                    )
                    conn.commit()
                finally:
                    conn.close()
            updated += 1
        except Exception:
            failed += 1

    remaining = max(0, total_missing - updated)
    return {
        "ok": True,
        "checked": len(batch),
        "updated": updated,
        "failed": failed,
        "remaining": remaining,
        "message": f"{updated} oyun için HLTB topluluk süreleri dolduruldu"
        + (f" ({remaining} eksik kaldı)." if remaining > 0 else "."),
    }
