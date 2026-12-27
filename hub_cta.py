#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""허브 하단 CTA 배너 문구 4종 루프 (2026-12-28 원민호님 확정).

페이지 경로 + 기준일(YYYY-MM-DD)을 FNV-1a 안정 해시로 돌려 4종 중 하나를
빌드 시점에 결정적으로 고른다(자바스크립트 랜덤 아님 · 같은 페이지·같은 날 = 항상 같은 문구,
기준일이 바뀌면 다시 섞인다). 디자인은 기존 흰 카드 + 주황 버튼 그대로이고,
링크는 종전처럼 `/?ref=허브` 그대로다.
"""

from __future__ import annotations

# (문구, 버튼) 4종 — 디자인 A(흰 카드 + 주황 버튼) 그대로, CSS 변경 없음
CTA_VARIANTS = (
    ("🎁 무료 기프티콘도 챙겨가세요", "기프티콘 이벤트 보러 가기 →"),
    ("⏰ 오늘 마감인 이벤트도 있어요", "오늘 마감 이벤트 보러 가기 →"),
    ("🆕 오늘 새로 올라온 이벤트", "기프티콘 이벤트 보러 가기 →"),
    ("🔓 로그인 없이 되는 이벤트 모음", "무로그인 이벤트 보러 가기 →"),
)


def _fnv1a32(text: str) -> int:
    """FNV-1a 32비트 — Python hash()처럼 실행마다 달라지지 않는 안정 해시."""
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def pick(page_key: str, seed: str = "") -> tuple[str, str]:
    """페이지 경로(+기준일)로 4종 중 하나를 결정적으로 고른다 → (문구, 버튼)."""
    return CTA_VARIANTS[_fnv1a32(f"hub-cta:{page_key}|{seed}") % len(CTA_VARIANTS)]


def cta_html(page_key: str, ref: str, seed: str = "") -> str:
    """허브 하단 CTA 배너 HTML — 기존 마크업 그대로, 문구·버튼만 4종 중 하나."""
    text, button = pick(page_key, seed)
    return (
        '<section class="cta" aria-label="피넛pick 이벤트">'
        f'<p class="cta-text">{text}</p>'
        f'<a class="cta-btn" href="/?ref={ref}">{button}</a>'
        "</section>"
    )
