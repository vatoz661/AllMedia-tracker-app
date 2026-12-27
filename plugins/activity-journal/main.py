# -*- coding: utf-8 -*-
"""Örnek Python Eklentisi (SDK v2): Otomatik Aktivite Günlüğü ve Özet Rapor."""

from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any


def _events_file(ctx: Any) -> Path:
    return Path(ctx.data_dir) / "events.jsonl"


def _read_events(ctx: Any) -> list[dict[str, Any]]:
    fp = _events_file(ctx)
    if not fp.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in fp.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    return out


def _record_event(ctx: Any, kind: str, title: str, detail: str = "") -> None:
    cfg = ctx.get_config() or {}
    max_ev = max(10, min(500, int(cfg.get("max_events") or 100)))
    events = _read_events(ctx)
    events.append(
        {
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "kind": kind,
            "title": str(title or "")[:120],
            "detail": str(detail or "")[:180],
        }
    )
    if len(events) > max_ev:
        events = events[-max_ev:]
    fp = _events_file(ctx)
    fp.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")


def _on_entry_created(entry: dict[str, Any], ctx: Any) -> None:
    _record_event(ctx, "created", entry.get("title", ""), f"{entry.get('category', '')} · {entry.get('status', '')}")
    ctx.log(f"Yeni kayıt: {entry.get('title', '')}")


def _on_entry_updated(entry: dict[str, Any], ctx: Any) -> None:
    cfg = ctx.get_config() or {}
    if cfg.get("track_updates", True) is False:
        return
    _record_event(
        ctx,
        "updated",
        entry.get("title", ""),
        f"Durum: {entry.get('status', '')} · İlerleme: {entry.get('progress_current', 0)}",
    )


def _on_entry_deleted(entry_id: int, ctx: Any) -> None:
    _record_event(ctx, "deleted", f"Kayıt #{entry_id}", "Kütüphaneden silindi")
    ctx.log(f"Silindi: #{entry_id}")


def _on_sync_completed(source: str, stats: dict[str, Any], ctx: Any) -> None:
    detail = f"+{stats.get('added', 0)} yeni, ~{stats.get('updated', 0)} güncel"
    _record_event(ctx, "sync", f"Eşitleme ({source})", detail)
    ctx.log(f"Eşitleme tamamlandı: {source} ({detail})")


def _on_episode_updated(entry_id: int, info: dict[str, Any], ctx: Any) -> None:
    entry = ctx.get_entry(entry_id)
    title = entry.get("title", f"Kayıt #{entry_id}") if entry else f"Kayıt #{entry_id}"
    _record_event(ctx, "episode", title, f"Bölüm güncellendi ({info.get('action', 'upsert')})")


def _on_drama_updated(action: str, data: dict[str, Any], ctx: Any) -> None:
    label = data.get("title") or f"Drama #{data.get('id', '?')}"
    _record_event(ctx, "drama", str(label), f"Drama olayı: {action}")


def _on_calendar_updated(action: str, data: dict[str, Any], ctx: Any) -> None:
    label = data.get("title") or f"Etkinlik #{data.get('id', '?')}"
    _record_event(ctx, "calendar", str(label), f"Takvim: {action}")


def _route_summary(qs: dict[str, Any], body: dict[str, Any], ctx: Any) -> dict[str, Any]:
    entries = ctx.list_entries()
    events = list(reversed(_read_events(ctx)))
    total = len(entries)
    completed = sum(1 for e in entries if e.get("status") == "completed")
    in_prog = sum(1 for e in entries if e.get("status") == "in_progress")
    rated = [float(e.get("rating") or 0) for e in entries if float(e.get("rating") or 0) > 0]
    avg_rating = round(sum(rated) / len(rated), 2) if rated else 0.0
    comp_pct = round((completed / total) * 100, 1) if total else 0.0

    icons = {
        "created": "add_circle",
        "updated": "edit",
        "deleted": "delete",
        "sync": "sync",
        "episode": "analytics",
        "drama": "theater_comedy",
        "calendar": "calendar_month",
    }
    ev_rows = "".join(
        f"<div style='padding:8px 10px;border-radius:var(--radius-sm,8px);background:var(--bg-elevated);border:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:12.5px'>"
        f"<div style='min-width:0'><strong style='color:var(--text-main)'><i data-ic='{icons.get(ev.get('kind', ''), 'fiber_manual_record')}'>{icons.get(ev.get('kind', ''), 'fiber_manual_record')}</i> {html.escape(ev.get('title', ''))}</strong>"
        f"<div style='color:var(--text-muted);font-size:11.5px'>{html.escape(ev.get('detail', ''))}</div></div>"
        f"<span style='color:var(--text-dim);font-size:11px;white-space:nowrap'>{html.escape(ev.get('at', ''))}</span></div>"
        for ev in events[:15]
    )
    if not ev_rows:
        ev_rows = "<div style='color:var(--text-muted);font-size:12.5px;padding:12px;text-align:center'>Henüz kaydedilmiş olay yok. Yeni bir kayıt eklediğinde veya düzenlediğinde burada görünecek!</div>"

    report_html = (
        f"<div style='display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:8px;margin-bottom:14px'>"
        f"<div style='padding:10px;border-radius:var(--radius-sm,8px);background:var(--bg-elevated);border:1px solid var(--border);text-align:center'><div style='font-size:20px;font-weight:800;color:var(--accent)'>{total}</div><div style='font-size:11px;color:var(--text-muted)'>Toplam Kayıt</div></div>"
        f"<div style='padding:10px;border-radius:var(--radius-sm,8px);background:var(--bg-elevated);border:1px solid var(--border);text-align:center'><div style='font-size:20px;font-weight:800;color:var(--success,#10b981)'>%{comp_pct}</div><div style='font-size:11px;color:var(--text-muted)'>Bitirme Oranı</div></div>"
        f"<div style='padding:10px;border-radius:var(--radius-sm,8px);background:var(--bg-elevated);border:1px solid var(--border);text-align:center'><div style='font-size:20px;font-weight:800;color:var(--accent-2,#a855f7)'>{in_prog}</div><div style='font-size:11px;color:var(--text-muted)'>Devam Eden</div></div>"
        f"<div style='padding:10px;border-radius:var(--radius-sm,8px);background:var(--bg-elevated);border:1px solid var(--border);text-align:center'><div style='font-size:20px;font-weight:800;color:var(--warning,#f59e0b)'><i data-ic='star'>star</i> {avg_rating or '—'}</div><div style='font-size:11px;color:var(--text-muted)'>Ort. Puan</div></div>"
        f"</div>"
        f"<div style='font-weight:700;margin-bottom:8px;font-size:13px;color:var(--text-main)'>Son Aktiviteler ({len(events)} kayıt)</div>"
        f"<div style='display:flex;flex-direction:column;gap:6px;max-height:320px;overflow:auto'>{ev_rows}</div>"
    )
    return {
        "ok": True,
        "title": "Aktivite Günlüğü & Hızlı Rapor",
        "stats": {
            "total": total,
            "completed": completed,
            "in_progress": in_prog,
            "completion_pct": comp_pct,
            "avg_rating": avg_rating,
            "event_count": len(events),
        },
        "events": events[:15],
        "report_html": report_html,
    }


def _route_clear(qs: dict[str, Any], body: dict[str, Any], ctx: Any) -> dict[str, Any]:
    fp = _events_file(ctx)
    if fp.is_file():
        fp.unlink()
    ctx.log("Aktivite günlüğü temizlendi.")
    return {"ok": True, "message": "Aktivite günlüğü temizlendi."}


def on_load(ctx: Any) -> None:
    ctx.register_hook("entry_created", _on_entry_created)
    ctx.register_hook("entry_updated", _on_entry_updated)
    ctx.register_hook("entry_deleted", _on_entry_deleted)
    ctx.register_hook("sync_completed", _on_sync_completed)
    ctx.register_hook("episode_updated", _on_episode_updated)
    ctx.register_hook("drama_updated", _on_drama_updated)
    ctx.register_hook("calendar_updated", _on_calendar_updated)

    ctx.register_route("GET", "/summary", _route_summary)
    ctx.register_route("POST", "/clear", _route_clear)

    ctx.add_action(
        "summary",
        "Aktivite Raporu",
        icon="bar_chart",
        method="GET",
        endpoint="/summary",
        description="Kütüphane özetini ve son olayları göster",
    )
    ctx.add_action(
        "clear",
        "Günlüğü Temizle",
        icon="delete_sweep",
        method="POST",
        endpoint="/clear",
        description="Kaydedilen olay geçmişini sıfırla",
    )
    ctx.log(f"Aktivite Günlüğü v2 hazır (SDK v{ctx.api_version}).")


def on_unload(ctx: Any) -> None:
    ctx.log("Aktivite Günlüğü eklentisi kapatıldı.")
