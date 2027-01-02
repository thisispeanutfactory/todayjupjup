#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""/saju/ · /lotto/ 인터랙티브 페이지 하단 '지금 같이 많이 보는 것' 믹스 꼬리물기 3장 반영·검증.

- saju/index.html · lotto/index.html은 별도 템플릿이 없는 정적 HTML이다.
  이 스크립트는 두 페이지의 '하단 믹스 카드 블록'(CSS + 마크업 + JS 랜덤 풀)만
  공용 hub_cta에서 다시 써넣는다 — 헤더·탭·폼·계산 JS·이용안내·푸터는 건드리지 않는다.
- 처음 실행할 때는 기존 하단 `.cta` + `.hub-loop` 블록을 통째로 교체하고,
  그 뒤로는 MIX 마커 사이만 갱신하므로 여러 번 실행해도 결과가 같다(멱등).
- 사용:
    python3 today-jupjup/build_interactive.py          # 새로 쓰기(멱등)
    python3 today-jupjup/build_interactive.py --check  # 파일을 쓰지 않고 검증만
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import hub_cta

ROOT = Path(__file__).resolve().parent

PAGES = (
    {
        "hub": "saju",
        "path": ROOT / "saju" / "index.html",
        "anchors": ('id="sajuForm"', 'id="compatForm"', 'id="sajuResult"', 'id="compatResult"', "var SajuCore"),
        "aeo_before": '<div class="capsule"',
    },
    {
        "hub": "lotto",
        "path": ROOT / "lotto" / "index.html",
        "anchors": ('id="lottoForm"', 'id="lottoResult"', 'id="lottoAgain"', "var SajuCore"),
        "aeo_before": '<section class="panel" id="panel-lotto">',
    },
)

CSS_MARK_RE = re.compile(r"  /\* MIX_CSS:START \*/.*?  /\* MIX_CSS:END \*/", re.S)
BOTTOM_MARK_RE = re.compile(r"<!-- MIX:BOTTOM:START -->.*?<!-- MIX:BOTTOM:END -->", re.S)
SCRIPT_MARK_RE = re.compile(r"<!-- MIX:SCRIPT:START -->.*?<!-- MIX:SCRIPT:END -->", re.S)

OLD_BOTTOM_RE = re.compile(
    r'  <section class="cta" aria-label="피넛Pick 이벤트">.*?</section>\n'
    r'  <section class="hub-loop" aria-label="다른 것도 구경해 보세요">.*?</section>\n',
    re.S,
)
OLD_SCRIPT_RE = re.compile(r"<script>\n\(function\(\)\{\n  var CTA=\[.*?\n</script>", re.S)
OLD_CTA_CSS_RE = re.compile(
    r"  /\* 브랜드 유입 CTA 카드 \(광고·팝업 없음, 1장\) — 8개 페이지 공통 원본 \*/\n"
    r"(?:  \.cta[^\n]*\n)+"
    r"  @media \(prefers-reduced-motion: reduce\) \{ \.cta-btn \{ transition: none; \} \}\n"
)
OLD_HUBLOOP_CSS_RE = re.compile(
    r"\n  \.hub-loop \{.*?@media \(prefers-reduced-motion: reduce\) \{ \.hub-loop-card \{ transition: none; \} \}\n",
    re.S,
)

ACCENT_TOKENS = "    --accent: #8A5325; --accent-soft: #FAEBDD; --accent-ink: #8A5325;\n"
KEY_TOKENS = "    --key: #8A5325; --on-key: #FFFFFF;\n"


def _css_block() -> str:
    return "  /* MIX_CSS:START */" + hub_cta.MIX_CSS + "  /* MIX_CSS:END */"


def _bottom_block(hub: str) -> str:
    return "<!-- MIX:BOTTOM:START -->\n" + hub_cta.mix_html(hub) + "\n<!-- MIX:BOTTOM:END -->"


def _script_block(hub: str) -> str:
    return "<!-- MIX:SCRIPT:START -->\n" + hub_cta.mix_script(hub) + "\n<!-- MIX:SCRIPT:END -->"


def transform(text: str, hub: str) -> str:
    """MIX 마커가 있으면 마커 사이를 갱신하고, 없으면(첫 적용) 기존 .cta + .hub-loop 블록을 통째로 교체한다."""
    if BOTTOM_MARK_RE.search(text):
        text = CSS_MARK_RE.sub(lambda _m: _css_block(), text, count=1)
        text = BOTTOM_MARK_RE.sub(lambda _m: _bottom_block(hub), text, count=1)
        text = SCRIPT_MARK_RE.sub(lambda _m: _script_block(hub), text, count=1)
        return hub_cta.inject_alert_sheet(text)

    # 첫 적용 — :root에 믹스 카드용 강조 토큰(허브 페이지와 동일 값) 추가
    if "--accent:" not in text:
        if KEY_TOKENS not in text:
            raise SystemExit(f"[검증 실패] {hub}: :root 강조 토큰을 추가할 위치(--key)를 찾지 못했습니다.")
        text = text.replace(KEY_TOKENS, KEY_TOKENS + ACCENT_TOKENS, 1)

    # 옛 .cta · .hub-loop CSS 제거 → MIX_CSS 삽입
    text, n_cta_css = OLD_CTA_CSS_RE.subn("  /* 하단 믹스 카드 CSS는 hub_cta.MIX_CSS를 함께 삽입한다 */\n", text, count=1)
    if n_cta_css != 1:
        raise SystemExit(f"[검증 실패] {hub}: 옛 .cta CSS 블록을 찾지 못했습니다.")
    text, n_hl_css = OLD_HUBLOOP_CSS_RE.subn(lambda _m: "\n" + _css_block() + "\n", text, count=1)
    if n_hl_css != 1:
        raise SystemExit(f"[검증 실패] {hub}: 옛 .hub-loop CSS 블록을 찾지 못했습니다.")

    # 옛 하단 마크업(.cta + .hub-loop) → 믹스 카드 3장
    text, n_bottom = OLD_BOTTOM_RE.subn(lambda _m: _bottom_block(hub) + "\n", text, count=1)
    if n_bottom != 1:
        raise SystemExit(f"[검증 실패] {hub}: 옛 하단 .cta + .hub-loop 블록을 찾지 못했습니다.")

    # 옛 CTA·허브 루프 스크립트 → 믹스 랜덤 풀 스크립트
    text, n_script = OLD_SCRIPT_RE.subn(lambda _m: _script_block(hub), text, count=1)
    if n_script != 1:
        raise SystemExit(f"[검증 실패] {hub}: 옛 CTA·허브 루프 스크립트를 찾지 못했습니다.")
    return hub_cta.inject_alert_sheet(text)


def validate(text: str, page: dict) -> None:
    hub = page["hub"]
    label = f"/{hub}/"
    hub_cta.assert_alert_sheet(text, label)
    hub_cta.assert_aeo_qa(text, label, page["aeo_before"])
    for mark in ("  /* MIX_CSS:START */", "  /* MIX_CSS:END */", "<!-- MIX:BOTTOM:START -->", "<!-- MIX:SCRIPT:START -->"):
        if mark not in text:
            raise SystemExit(f"[검증 실패] {label}: MIX 마커({mark.strip()})가 없습니다.")
    hub_cta.assert_mix(text, hub, label, list_page=True)
    if "--accent: #8A5325" not in text or ".mix-row" not in text:
        raise SystemExit(f"[검증 실패] {label}: 믹스 카드 CSS 토큰/클래스가 없습니다.")
    for anchor in page["anchors"]:
        if anchor not in text:
            raise SystemExit(f"[검증 실패] {label}: 기존 인터랙티브 기능({anchor})이 사라졌습니다.")
    if "<footer class=\"foot\">" not in text or "<summary>이용안내</summary>" not in text:
        raise SystemExit(f"[검증 실패] {label}: 푸터/이용안내가 사라졌습니다.")
    pos_mix = text.find('<section class="mix"')
    pos_foot = text.find('<footer class="foot">')
    if not (0 <= pos_mix < pos_foot):
        raise SystemExit(f"[검증 실패] {label}: 하단 순서가 믹스 카드 → 푸터가 아닙니다.")


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick — /saju/ · /lotto/ 하단 믹스 꼬리물기 3장 반영·검증")
    ap.add_argument("--check", action="store_true", help="파일을 쓰지 않고 현재 HTML만 검증한다")
    args = ap.parse_args()

    for page in PAGES:
        hub = page["hub"]
        path: Path = page["path"]
        old = path.read_text(encoding="utf-8")
        if args.check:
            validate(old, page)
            label = "검증 통과"
        else:
            new = transform(old, hub)
            validate(new, page)
            if new == old:
                label = "변경 없음(이미 최신)"
            else:
                path.write_text(new, encoding="utf-8")
                label = "갱신 완료"
            validate(path.read_text(encoding="utf-8"), page)
        cards = hub_cta.static_cards(hub)
        print(f"[build_interactive] /{hub}/ {label} — 기준일 {hub_cta._now_kst().date()} · 스크립트 {len(hub_cta.mix_script(hub)):,}바이트")
        for i, c in enumerate(cards, 1):
            print(f"  {i}) [{c['tag']}] {c['title']} → {c['href']} ({c['cta']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
