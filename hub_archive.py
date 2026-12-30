#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick — 6개 TOP 10 허브(/food/·/cafe/·/issue/·/trend/·/quiz/·/deal/) 상세 페이지 90일 아카이브.

각 build_*.py가 회차를 빌드할 때 최신 10개에서 밀려난 상세 페이지(/{hub}/{slug}/)를
즉시 삭제하지 않고 {hub}_archive.json에 first_seen·last_seen을 기록해
last_seen 기준 90일 이내인 페이지는 그대로 유지하고, 90일을 넘긴 것만 삭제한다.
지난 회차 페이지(last_seen < 이번 회차 updated_at)에는 상단 1줄 안내 바
(`지난 회차 기록입니다 · 최신 {허브명} TOP 10 보러 가기 →`)를 idempotent하게 넣는다.
build_seo.py는 이 아카이브를 읽어 sitemap.xml에 90일 이내 유지 페이지를 함께 싣는다.

하단 믹스 꼬리물기 3장(B안 · 2026-12-29 전 페이지 통일):
지난 회차 상세 페이지의 옛 `.cta` + `.hub-loop` 블록(CSS·마크업·스크립트)은 최초 1회
공용 hub_cta 믹스 3장(`?ref=<hub>` · seed=<slug>)으로 통째로 교체하고, 그 뒤로는
믹스 3장 + JS 랜덤 풀만 매 빌드마다 최신 무로그인 풀로 다시 쓴다(상단 안내 바·본문·푸터는 그대로).
CLI:
  python3 today-jupjup/hub_archive.py            # 허브 6종 아카이브 상세 일괄 갱신
  python3 today-jupjup/hub_archive.py --check    # 쓰지 않고 아카이브 상세 검증만
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
from datetime import date
from pathlib import Path

import hub_cta

RETENTION_DAYS = 90
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ARCHIVE_BANNER_ATTR = "data-archive-banner"
MAIN_MARKER = '<main class="wrap">\n'

# ── 하단 믹스 꼬리물기 3장(B안) — 지난 회차 상세 페이지 교체·최신화용 패턴 ──────────────────
MIX_SECTION_RE = re.compile(
    r'<section class="mix" aria-label="지금 같이 많이 보는 것">.*?</section>'
    r'(?:\n<a class="pp-app-cta" href="[^"]*" target="_blank" rel="noopener">.*?</a>)?',
    re.S,
)
# 직전 버전 MIX_CSS(피클 앱 필 버튼 CSS 추가 전) 블록 — 새 MIX_CSS로 교체할 때 사용
OLD_MIX_CSS_RE = re.compile(
    r"  \.mix \{ display: flex; flex-direction: column; \}.*?@media \(prefers-reduced-motion: reduce\) \{ \.mix-row \{ transition: none; \} \}\n",
    re.S,
)
MIX_SCRIPT_RE = re.compile(r"<script>\n\(function\(\)\{\n  var SOON=.*?\n</script>", re.S)
OLD_CTA_SECTION_RE = re.compile(r'<section class="cta" aria-label="피넛Pick 이벤트">.*?</section>\n?', re.S)
OLD_CTA_SCRIPT_RE = re.compile(r"<script>\n\(function\(\)\{\n  var CTA=\[.*?\n</script>\n?", re.S)
OLD_CTA_CSS_RE = re.compile(
    r"  /\* 브랜드 유입 CTA 카드[^\n]*\n"
    r"(?:  (?:\.cta[^\n]*|@media \(prefers-reduced-motion: reduce\) \{ \.cta-btn \{ transition: none; \} \})\n)+\n?"
)
OLD_HUBLOOP_CSS_RE = re.compile(
    r"\n  \.hub-loop \{.*?@media \(prefers-reduced-motion: reduce\) \{ \.hub-loop-card \{ transition: none; \} \}\n",
    re.S,
)
HUBS = ("cafe", "deal", "food", "issue", "quiz", "trend")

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


def upgrade_mix_blocks(page_html: str, hub: str, slug: str) -> tuple[str, bool]:
    """지난 회차 상세 페이지 하단을 최신 B안 믹스 3장으로 맞춘다(멱등 · 본문·안내 바·푸터는 그대로).

    - 옛 `.cta` + `.hub-loop` 블록(CSS·마크업·스크립트)이 남은 페이지: 공용 hub_cta 믹스 3장으로 통째로 교체.
    - 이미 B안 믹스인 페이지: 믹스 3장 + JS 랜덤 풀만 최신 무로그인 풀로 다시 쓴다.
    반환: (새 HTML, 변경 여부)
    """
    text = page_html
    # 1) CSS — 옛 .cta / .hub-loop 스타일을 빼고 공용 hub_cta.MIX_CSS 삽입(이미 있으면 그대로)
    if hub_cta.MIX_CSS not in text:
        # 이미 B안 믹스 CSS가 있는 페이지(필 버튼 CSS만 추가되기 전 버전)는 그 블록만 새 MIX_CSS로 교체
        text, n_mix_css = OLD_MIX_CSS_RE.subn(lambda _m: hub_cta.MIX_CSS.lstrip("\n"), text, count=1)
        if n_mix_css != 1:
            text, n_hl = OLD_HUBLOOP_CSS_RE.subn(lambda _m: "\n" + hub_cta.MIX_CSS + "\n", text, count=1)
            if n_hl != 1:
                raise SystemExit(f"[검증 실패] hub_archive: {hub}/{slug}: 옛 .hub-loop CSS 블록을 찾지 못했습니다.")
            text, n_cta = OLD_CTA_CSS_RE.subn("", text, count=1)
            if n_cta != 1:
                raise SystemExit(f"[검증 실패] hub_archive: {hub}/{slug}: 옛 .cta CSS 블록을 찾지 못했습니다.")
    # 2) 하단 마크업 — 옛 .cta 섹션(또는 기존 믹스 3장) → hub_cta.mix_html(hub, seed=slug)
    mix_html = hub_cta.mix_html(hub, seed=slug)
    if MIX_SECTION_RE.search(text):
        text = MIX_SECTION_RE.sub(lambda _m: mix_html, text, count=1)
    else:
        text, n_bottom = OLD_CTA_SECTION_RE.subn(lambda _m: mix_html + "\n", text, count=1)
        if n_bottom != 1:
            raise SystemExit(f"[검증 실패] hub_archive: {hub}/{slug}: 옛 .cta 섹션을 찾지 못했습니다.")
    # 3) 하단 스크립트 — 옛 CTA·허브 루프 스크립트(또는 기존 믹스 스크립트) → 최신 JS 랜덤 풀
    mix_script = hub_cta.mix_script(hub)
    if MIX_SCRIPT_RE.search(text):
        text = MIX_SCRIPT_RE.sub(lambda _m: mix_script, text, count=1)
    else:
        text, n_script = OLD_CTA_SCRIPT_RE.subn(lambda _m: mix_script + "\n", text, count=1)
        if n_script != 1:
            raise SystemExit(f"[검증 실패] hub_archive: {hub}/{slug}: 옛 CTA·허브 루프 스크립트를 찾지 못했습니다.")
    return text, text != page_html


def validate_archived_page(page_html: str, hub: str, slug: str) -> None:
    """지난 회차 상세 페이지 검증 — 상단 안내 바 보존 · 하단 B안 믹스 3장(무로그인 100% · 퀴즈 정답 0)
    · 옛 .cta/.hub-loop 잔존 0건 · 위치(푸터 바로 위 — 허브별 템플릿에 따라 </article> 앞(quiz) 또는 뒤)."""
    label = f"{hub}/{slug}"
    hub_cta.assert_alert_sheet(page_html, f"hub_archive: /{label}/")
    if ARCHIVE_BANNER_ATTR not in page_html:
        raise SystemExit(f"[검증 실패] hub_archive: {label}: 지난 회차 안내 바가 없습니다.")
    hub_cta.assert_mix(page_html, hub, label, seed=slug)
    pos_mix = page_html.find('<section class="mix"')
    pos_foot = page_html.find('<footer class="foot">')
    if not (0 <= pos_mix < pos_foot):
        raise SystemExit(f"[검증 실패] hub_archive: {label}: 믹스 3장이 푸터 앞에 있지 않습니다.")
    tail = page_html[page_html.find("</section>", pos_mix) + len("</section>"):pos_foot].strip()
    pill_html = hub_cta.app_cta_html()
    if not tail.startswith(pill_html):
        raise SystemExit(f"[검증 실패] hub_archive: {label}: 피클 앱 역유입 필 버튼이 믹스 3장 바로 아래에 없습니다.")
    tail = tail[len(pill_html):].strip()
    if tail not in ("", "</article>"):
        raise SystemExit(f"[검증 실패] hub_archive: {label}: 믹스 3장·필 버튼과 푸터 사이에 다른 내용이 있습니다.")
    if "  .mix {" not in page_html or "  .mix-row {" not in page_html:
        raise SystemExit(f"[검증 실패] hub_archive: {label}: 믹스 카드 스타일(.mix/.mix-row)이 없습니다.")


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
        orig_text = page.read_text(encoding="utf-8")
        text = orig_text
        # 최신 10개에서 밀려난 페이지에는 상단 안내 바를 idempotent하게 삽입
        # (같은 날 오전·오후 2회 갱신으로 당일 밀려난 페이지도 last_seen == today라도 지난 회차 안내 바가 필요)
        text, banner_added = insert_archive_banner(text, hub)
        if banner_added:
            banners_added.append(slug)
        # 하단은 항상 최신 B안 믹스 3장으로: 최신 10개에서 밀려난 페이지도 현재 무로그인 풀을 유지하고,
        # 옛 .cta/.hub-loop가 남은 지난 회차 페이지는 자동으로 통째 교체된다.
        new_text, mix_changed = upgrade_mix_blocks(text, hub, slug)
        # 무료 알림 바텀시트(전 페이지 공용 · 2026-12-29)도 지난 회차 상세 페이지에 빠짐없이 주입·최신화한다.
        new_text = hub_cta.inject_alert_sheet(new_text)
        validate_archived_page(new_text, hub, slug)
        if new_text != orig_text:
            page.write_text(new_text, encoding="utf-8")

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


def _current_slugs(root: Path, hub: str) -> list[str]:
    """{hub}.json의 이번 회차 TOP 10 slug 목록."""
    path = root / f"{hub}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(it.get("slug")) for it in (data.get("items") or []) if isinstance(it, dict) and it.get("slug")]


def migrate_archived(root: Path, apply: bool = True) -> dict:
    """허브 6종의 90일 아카이브 상세 페이지(최신 10개에서 밀려난 지난 회차)를 최신 B안 믹스 3장으로 맞춘다.

    apply=False면 파일을 쓰지 않고 검증만 한다(--check).
    """
    today = date.today()
    out = {"checked": 0, "changed": 0, "skipped": 0}
    for hub in HUBS:
        archive = load_archive(root, hub)
        current = set(_current_slugs(root, hub))
        hub_dir = root / hub
        for slug in sorted(archive["items"]):
            if slug in current:
                continue
            page = hub_dir / slug / "index.html"
            if not page.exists() or not is_within_retention(archive["items"][slug]["last_seen"], today):
                out["skipped"] += 1
                continue
            text = page.read_text(encoding="utf-8")
            if apply:
                new_text, _mix_changed = upgrade_mix_blocks(text, hub, slug)
                new_text = hub_cta.inject_alert_sheet(new_text)
                validate_archived_page(new_text, hub, slug)
                if new_text != text:
                    page.write_text(new_text, encoding="utf-8")
                    out["changed"] += 1
            else:
                validate_archived_page(text, hub, slug)
            out["checked"] += 1
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick — 허브 6종 90일 아카이브 상세 하단 믹스 3장(B안) 일괄 적용·검증")
    ap.add_argument("--check", action="store_true", help="파일을 쓰지 않고 아카이브 상세 페이지 검증만 한다")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent))
    args = ap.parse_args()
    root = Path(args.root).resolve()
    result = migrate_archived(root, apply=not args.check)
    print(
        f"[hub_archive] 아카이브 상세 {'검증' if args.check else '갱신'} {result['checked']}건 · "
        f"변경 {result['changed']}건 · 건너뜀 {result['skipped']}건"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
