#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛pick — 6개 TOP 10 허브(/food/·/cafe/·/issue/·/trend/·/quiz/·/deal/) 상세 페이지 90일 아카이브.

각 build_*.py가 회차를 빌드할 때 최신 10개에서 밀려난 상세 페이지(/{hub}/{slug}/)를
즉시 삭제하지 않고 {hub}_archive.json에 first_seen·last_seen을 기록해
last_seen 기준 90일 이내인 페이지는 그대로 유지하고, 90일을 넘긴 것만 삭제한다.
지난 회차 페이지(last_seen < 이번 회차 updated_at)에는 상단 1줄 안내 바
(`지난 회차 기록입니다 · 최신 {허브명} TOP 10 보러 가기 →`)를 idempotent하게 넣는다.
build_seo.py는 이 아카이브를 읽어 sitemap.xml에 90일 이내 유지 페이지를 함께 싣는다.

{hub}_archive.json 형식:
{
  "hub": "food",
  "retention_days": 90,
  "updated_at": "2026-12-27",
  "items": {
    "slug": {"first_seen": "YYYY-MM-DD", "last_seen": "YYYY-MM-DD"}
  }
}
"""

from __future__ import annotations

import html
import json
import re
import shutil
from datetime import date
from pathlib import Path

RETENTION_DAYS = 90
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ARCHIVE_BANNER_ATTR = "data-archive-banner"
MAIN_MARKER = '<main class="wrap">\n'

# 허브별 안내 바 문구에 쓰는 이름 (최신 {label} TOP 10)
HUB_LABELS = {
    "food": "오늘의 맛집",
    "cafe": "카페·빵집",
    "issue": "실시간 이슈",
    "trend": "실시간 검색어",
    "quiz": "오늘의 퀴즈 정답",
    "deal": "오늘의 특가·1+1",
}


def archive_path(root: Path, hub: str) -> Path:
    return root / f"{hub}_archive.json"


def _parse_iso(value, what: str) -> date:
    text = str(value or "")
    if not DATE_RE.fullmatch(text):
        raise SystemExit(f"[검증 실패] {what} 날짜 형식 오류: {value!r}")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise SystemExit(f"[검증 실패] {what} 날짜 형식 오류: {value!r}")


def load_archive(root: Path, hub: str) -> dict:
    """{hub}_archive.json을 읽는다. 파일이 없으면 빈 아카이브, 형식이 깨졌으면 SystemExit."""
    path = archive_path(root, hub)
    if not path.exists():
        return {"hub": hub, "retention_days": RETENTION_DAYS, "updated_at": "", "items": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"[검증 실패] {path.name} 파싱 오류: {e}")
    if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
        raise SystemExit(f"[검증 실패] {path.name}에 items 객체가 없습니다.")
    items = {}
    for slug, meta in data["items"].items():
        if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
            raise SystemExit(f"[검증 실패] {path.name} slug 형식 오류: {slug!r}")
        if not isinstance(meta, dict):
            raise SystemExit(f"[검증 실패] {path.name} {slug}: 항목이 객체가 아닙니다.")
        first = _parse_iso(meta.get("first_seen"), f"{path.name} {slug} first_seen")
        last = _parse_iso(meta.get("last_seen"), f"{path.name} {slug} last_seen")
        if last < first:
            raise SystemExit(f"[검증 실패] {path.name} {slug}: last_seen이 first_seen보다 이전입니다.")
        items[slug] = {"first_seen": first.isoformat(), "last_seen": last.isoformat()}
    return {"hub": hub, "retention_days": RETENTION_DAYS, "updated_at": str(data.get("updated_at") or ""), "items": items}


def save_archive(root: Path, hub: str, items: dict, updated_at: str) -> Path:
    path = archive_path(root, hub)
    payload = {
        "hub": hub,
        "retention_days": RETENTION_DAYS,
        "updated_at": updated_at,
        "items": {
            slug: {"first_seen": items[slug]["first_seen"], "last_seen": items[slug]["last_seen"]}
            for slug in sorted(items)
        },
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def is_within_retention(last_seen: str, today: date) -> bool:
    """last_seen 기준 90일 이내(당일 포함 90일)인지."""
    return (today - _parse_iso(last_seen, "last_seen")).days <= RETENTION_DAYS


def archive_banner_html(hub: str, label: str | None = None) -> str:
    """지난 회차 상세 페이지 상단의 1줄 안내 바 (웜그레이 #F4F2EF / #57534E, 인라인 스타일)."""
    name = label or HUB_LABELS.get(hub, hub)
    return (
        f'<div {ARCHIVE_BANNER_ATTR} role="note" '
        'style="display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:2px 6px;'
        'padding:8px 12px;border:1px solid #E4DFD8;border-radius:12px;background:#F4F2EF;color:#57534E;'
        'font-size:12.5px;font-weight:600;line-height:1.45;text-align:center;">'
        '<span>지난 회차 기록입니다 ·</span>'
        f'<a href="/{hub}/" style="color:#44403C;font-weight:800;text-decoration:underline;text-underline-offset:3px;white-space:nowrap;">'
        f'최신 {html.escape(name)} TOP 10 보러 가기 →</a>'
        '</div>'
    )


def insert_archive_banner(page_html: str, hub: str) -> tuple[str, bool]:
    """상세 HTML의 <main class="wrap"> 바로 뒤(상단 헤더 위)에 안내 바를 idempotent하게 삽입.

    이미 data-archive-banner가 있으면 중복 삽입하지 않는다. 반환: (새 HTML, 삽입 여부)
    """
    if ARCHIVE_BANNER_ATTR in page_html:
        return page_html, False
    idx = page_html.find(MAIN_MARKER)
    if idx == -1:
        return page_html, False
    at = idx + len(MAIN_MARKER)
    return page_html[:at] + archive_banner_html(hub) + "\n" + page_html[at:], True


def sync_archive(root: Path, hub: str, hub_dir: Path, current_slugs: list[str], today_iso: str) -> dict:
    """이번 회차 10개를 last_seen=today로 기록하고, 지난 회차 상세 페이지를 90일 유지/만료 삭제한다.

    - 90일 이내 유지 중인 지난 회차 페이지(last_seen < today)에는 상단 1줄 안내 바를 idempotent하게 삽입.
    - 90일을 넘긴 slug와 아카이브 항목만 폴더째 삭제하고 아카이브에서도 제거.
    반환: {"kept": [...], "removed": [...], "adopted": [...], "banners_added": [...], "total": n}
    """
    _parse_iso(today_iso, f"{hub} updated_at")
    today = date.fromisoformat(today_iso)
    archive = load_archive(root, hub)
    items = archive["items"]
    current = set(current_slugs)

    # 1) 이번 회차 TOP 10: first_seen은 유지, last_seen은 오늘로 갱신
    for slug in current_slugs:
        prev = items.get(slug)
        items[slug] = {
            "first_seen": prev["first_seen"] if prev else today_iso,
            "last_seen": today_iso,
        }

    # 2) 아카이브에 없는 기존 상세 폴더(아카이브 도입 전 잔여·아카이브 파일 복구 상황)는
    #    오늘 처음 본 것으로 편입해 즉시 삭제되지 않게 한다(90일 뒤 만료).
    adopted = []
    if hub_dir.is_dir():
        for child in sorted(hub_dir.iterdir()):
            if not child.is_dir() or not SLUG_RE.fullmatch(child.name):
                continue
            if child.name in items or not (child / "index.html").exists():
                continue
            items[child.name] = {"first_seen": today_iso, "last_seen": today_iso}
            adopted.append(child.name)

    # 3) 지난 회차 slug: 90일 이내 + 상세 페이지 존재 → 유지, 그 외 → 폴더 삭제 + 아카이브 제거
    kept, removed, banners_added = [], [], []
    for slug in sorted(items):
        if slug in current:
            continue
        folder = hub_dir / slug
        page = folder / "index.html"
        if not is_within_retention(items[slug]["last_seen"], today) or not page.exists():
            if folder.is_dir():
                shutil.rmtree(folder)
            del items[slug]
            removed.append(slug)
            continue
        kept.append(slug)
        # 지난 회차(last_seen < 이번 회차)에만 상단 안내 바를 idempotent하게 삽입
        if items[slug]["last_seen"] < today_iso:
            text = page.read_text(encoding="utf-8")
            new_text, changed = insert_archive_banner(text, hub)
            if changed:
                page.write_text(new_text, encoding="utf-8")
                banners_added.append(slug)

    save_archive(root, hub, items, today_iso)
    return {"kept": kept, "removed": removed, "adopted": adopted, "banners_added": banners_added, "total": len(items)}


def list_extra_slugs(root: Path, hub: str, today: date) -> list[tuple[str, str]]:
    """sitemap용 — {hub}_archive.json에서 90일 이내이고 상세 HTML이 실제로 있는 (slug, last_seen)."""
    try:
        archive = load_archive(root, hub)
    except SystemExit:
        return []
    hub_dir = root / hub
    out = []
    for slug, meta in sorted(archive["items"].items()):
        if not is_within_retention(meta["last_seen"], today):
            continue
        if not (hub_dir / slug / "index.html").exists():
            continue
        out.append((slug, meta["last_seen"]))
    return out
