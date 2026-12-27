# -*- coding: utf-8 -*-
"""Medya Günlüğü — Sıfır-Bağımlılık Modüler Python HTML Şablon Motoru.

Node.js veya harici pip paketi gerektirmeden HTML dosyalarını parçalara böler ve
tekrarlanan arayüz kabuklarını (modal, ayar kartı, navigasyon öğesi, ikon vb.)
tek bir kaynaktan üretir.

Desteklenen yönergeler:
  {% include "partials/sidebar.html" %}
  {% icon "save" %}  |  {% icon "save" class="ic-sm" %}
  {% nav_item view="dashboard" icon="home" label="Genel Bakış" accent="#38bdf8" active="true" %}
  {% snav_item pane="general" icon="tune" title="Genel" sub="Dil, tema..." active="true" %}
  {% modal id="gifModal" title="Yeni GIF Ekle" icon="gif_box" size="md" close_id="btnCloseGifModal" %}
    ... iç gövde ...
  {% endmodal %}
  {% settings_card icon="cloud_upload" title="Bulut Yedekleme" desc="..." %}
    ... iç gövde ...
  {% endsettings_card %}
"""

from __future__ import annotations

import html
import re
import threading
from pathlib import Path
from typing import Any

from . import config

_CACHE_LOCK = threading.Lock()
_RENDER_CACHE: dict[str, tuple[tuple[tuple[str, int], ...], str]] = {}

_INCLUDE_RE = re.compile(r'\{%\s*include\s+"([^"]+)"\s*%\}')
_ICON_RE = re.compile(r'\{%\s*icon\s+"([a-z0-9_]+)"(?:\s+class="([^"]*)")?\s*%\}')
_NAV_ITEM_RE = re.compile(r'\{%\s*nav_item\s+([^%]+?)\s*%\}')
_SNAV_ITEM_RE = re.compile(r'\{%\s*snav_item\s+([^%]+?)\s*%\}')
_MODAL_RE = re.compile(r'\{%\s*modal\s+([^%]+?)\s*%\}([\s\S]*?)\{%\s*endmodal\s*%\}')
_SCARD_RE = re.compile(r'\{%\s*settings_card\s+([^%]+?)\s*%\}([\s\S]*?)\{%\s*endsettings_card\s*%\}')
_ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')


def _parse_attrs(raw: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in _ATTR_RE.finditer(raw or "")}


def _e(val: str) -> str:
    return html.escape(str(val or ""), quote=True)


def _icon_tag(name: str, cls: str = "") -> str:
    clean = (name or "").strip()
    if not clean:
        return ""
    esc_name = _e(clean)
    if cls:
        return f'<i class="{_e(cls)}" data-ic="{esc_name}">{esc_name}</i>'
    return f'<i data-ic="{esc_name}">{esc_name}</i>'


def _render_nav_item(match: re.Match[str]) -> str:
    a = _parse_attrs(match.group(1))
    classes = ["nav-item"]
    if a.get("cls"):
        classes.append(a["cls"])
    if a.get("active") in ("1", "true", "yes"):
        classes.append("active")
    attrs = [f'class="{_e(" ".join(classes))}"']
    if a.get("id"):
        attrs.append(f'id="{_e(a["id"])}"')
    if a.get("view"):
        attrs.append(f'data-view="{_e(a["view"])}"')
    if a.get("cat"):
        attrs.append(f'data-cat="{_e(a["cat"])}"')
    if a.get("accent"):
        attrs.append(f'style="--nav-accent:{_e(a["accent"])}"')
    badge = ""
    if a.get("badge_id"):
        badge = f'\n                <span class="nav-badge is-zero" id="{_e(a["badge_id"])}">0</span>'
    ico = _icon_tag(a.get("icon", ""), "nav-icon")
    label = _e(a.get("label", ""))
    if label:
        attrs.append(f'title="{label}"')
    return (
        f'<button {" ".join(attrs)}>\n'
        f"                {ico}\n"
        f'                <span class="nav-text">{label}</span>{badge}\n'
        f"              </button>"
    )


def _render_snav_item(match: re.Match[str]) -> str:
    a = _parse_attrs(match.group(1))
    classes = ["settings-nav-btn"]
    if a.get("cls"):
        classes.append(a["cls"])
    if a.get("active") in ("1", "true", "yes"):
        classes.append("active")
    pane = _e(a.get("pane", ""))
    ico = _icon_tag(a.get("icon", ""), "snav-icon")
    title = _e(a.get("title", ""))
    sub = _e(a.get("sub", ""))
    dot = ""
    if a.get("dot_id"):
        dot_title = f' title="{_e(a["dot_title"])}"' if a.get("dot_title") else ""
        dot = f'\n              <span class="snav-dot" id="{_e(a["dot_id"])}"{dot_title}></span>'
    badge = ""
    if a.get("badge_id"):
        bcls = _e(a.get("badge_cls") or "snav-badge")
        btxt = _e(a.get("badge_text") or "0")
        badge = f'\n              <span class="{bcls}" id="{_e(a["badge_id"])}" style="display:none">{btxt}</span>'
    return (
        f'<button type="button" class="{_e(" ".join(classes))}" data-settings-tab="{pane}">\n'
        f"              {ico}\n"
        f'              <span class="snav-text">\n'
        f"                <strong>{title}</strong>\n"
        f"                <small>{sub}</small>\n"
        f"              </span>{dot}{badge}\n"
        f"            </button>"
    )


def _render_modal(match: re.Match[str]) -> str:
    a = _parse_attrs(match.group(1))
    body = match.group(2)
    modal_id = _e(a.get("id", ""))
    backdrop_cls = "modal-backdrop"
    if a.get("backdrop_cls"):
        backdrop_cls += " " + a["backdrop_cls"]
    dialog_cls = "modal-card"
    if a.get("dialog_cls"):
        dialog_cls += " " + a["dialog_cls"]
    title_id_raw = a.get("title_id", "")
    aria_attr = (
        f'aria-labelledby="{_e(title_id_raw)}"'
        if title_id_raw
        else f'aria-label="{_e(a.get("aria_label") or a.get("title") or "Pencere")}"'
    )
    title_id = f' id="{_e(title_id_raw)}"' if title_id_raw else ""
    sub_html = ""
    if a.get("sub_id") or a.get("subtitle"):
        sid = f' id="{_e(a["sub_id"])}"' if a.get("sub_id") else ""
        sub_html = f'\n          <div class="modal-sub"{sid}>{_e(a.get("subtitle", ""))}</div>'
    ico_html = (_icon_tag(a["icon"]) + " ") if a.get("icon") else ""
    close_id = f' id="{_e(a["close_id"])}"' if a.get("close_id") else ""
    close_attr = f' data-close-modal="{modal_id}"' if not a.get("close_id") and modal_id else ""
    header_block = ""
    if a.get("no_header") not in ("1", "true"):
        heading_block = (
            f'        <div>\n          <h2{title_id}>{ico_html}{_e(a.get("title", ""))}</h2>{sub_html}\n        </div>\n'
            if sub_html
            else f'        <h2{title_id}>{ico_html}{_e(a.get("title", ""))}</h2>\n'
        )
        header_block = (
            f'      <div class="modal-header">\n'
            f'{heading_block}'
            f'        <button type="button" class="icon-btn"{close_id}{close_attr} title="Kapat (Esc)"><i>close</i></button>\n'
            f'      </div>\n'
        )
    return (
        f'<div class="{_e(backdrop_cls)}" id="{modal_id}" aria-hidden="true">\n'
        f'    <div class="{_e(dialog_cls)}" role="dialog" aria-modal="true" {aria_attr}>\n'
        f"{header_block}"
        f"{body}\n"
        f"    </div>\n"
        f"  </div>"
    )


def _render_settings_card(match: re.Match[str]) -> str:
    a = _parse_attrs(match.group(1))
    body = match.group(2)
    cls = "panel settings-card"
    if a.get("cls"):
        cls += " " + a["cls"]
    id_attr = f' id="{_e(a["id"])}"' if a.get("id") else ""
    style_attr = f' style="{_e(a["style"])}"' if a.get("style") else ""
    ico = (_icon_tag(a["icon"]) + " ") if a.get("icon") else ""
    title = _e(a.get("title", ""))
    desc = f'\n            <p class="panel-desc">{_e(a["desc"])}</p>' if a.get("desc") else ""
    head = f'            <h3>{ico}{title}</h3>{desc}\n' if title else ""
    return f'<div class="{_e(cls)}"{id_attr}{style_attr}>\n{head}{body}\n          </div>'


def _expand_templates(
    text: str,
    templates_root: Path,
    deps: list[Path],
    stack: tuple[Path, ...] = (),
) -> str:
    """{% include %} ve şablon makrolarını özyinelemeli olarak açar."""

    def _replace_include(m: re.Match[str]) -> str:
        rel = m.group(1).strip().lstrip("/")
        if ".." in rel:
            raise ValueError(f"Güvenli olmayan şablon yolu: {rel}")
        target = (templates_root / rel).resolve()
        root_resolved = templates_root.resolve()
        if not target.is_relative_to(root_resolved) or not target.is_file():
            raise FileNotFoundError(f"Şablon parçası bulunamadı: {rel}")
        if target in stack:
            raise ValueError(f"Döngüsel şablon include tespit edildi: {rel}")
        deps.append(target)
        part_text = target.read_text(encoding="utf-8")
        return _expand_templates(part_text, templates_root, deps, stack + (target,))

    # 1. Include'ları çöz (iç içe include destekli)
    prev = None
    out = text
    for _ in range(8):
        if out == prev or "{%" not in out:
            break
        prev = out
        out = _INCLUDE_RE.sub(_replace_include, out)

    # 2. Bileşen makrolarını genişlet
    if "{%" in out:
        out = _SCARD_RE.sub(_render_settings_card, out)
        out = _MODAL_RE.sub(_render_modal, out)
        out = _NAV_ITEM_RE.sub(_render_nav_item, out)
        out = _SNAV_ITEM_RE.sub(_render_snav_item, out)
        out = _ICON_RE.sub(lambda m: _icon_tag(m.group(1), m.group(2) or ""), out)

    return out


def _fingerprint(paths: list[Path]) -> tuple[tuple[str, int], ...]:
    fp: list[tuple[str, int]] = []
    seen: set[str] = set()
    for p in paths:
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        try:
            fp.append((key, p.stat().st_mtime_ns))
        except OSError:
            fp.append((key, -1))
    return tuple(fp)


def render_html_file(target: Path, templates_root: Path | None = None) -> str:
    """Verilen HTML dosyasını şablon yönergeleriyle (mtime önbellekli) derler.

    - Dosyada `{%` yoksa doğrudan metni döner (sıfır ek yük).
    - `templates_root` belirtilmezse `config.STATIC_DIR / "templates"` kullanılır.
    """
    resolved = target.resolve()
    tpl_root = (templates_root or (config.STATIC_DIR / "templates")).resolve()
    cache_key = f"{resolved}|{tpl_root}"

    with _CACHE_LOCK:
        cached = _RENDER_CACHE.get(cache_key)
        if cached is not None:
            saved_fp, saved_html = cached
            current_fp = tuple(
                (p, Path(p).stat().st_mtime_ns if Path(p).is_file() else -1)
                for p, _ in saved_fp
            )
            if current_fp == saved_fp:
                return saved_html

    raw_text = resolved.read_text(encoding="utf-8")
    deps: list[Path] = [resolved]
    if "{%" in raw_text:
        rendered = _expand_templates(raw_text, tpl_root, deps, (resolved,))
    else:
        rendered = raw_text

    fp = _fingerprint(deps)
    with _CACHE_LOCK:
        _RENDER_CACHE[cache_key] = (fp, rendered)
    return rendered


def render_page(filename: str = "index.html") -> str:
    """`static/<filename>` dosyasını şablon motoruyla derleyip döndürür."""
    return render_html_file(config.STATIC_DIR / filename)


def clear_cache() -> None:
    """Test veya geliştirme sırasında şablon önbelleğini temizler."""
    with _CACHE_LOCK:
        _RENDER_CACHE.clear()
