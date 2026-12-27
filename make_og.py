#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛pick — 메인 OG 이미지(og-image.png, 1200×630) 생성 스크립트

  python3 today-jupjup/make_og.py
  python3 today-jupjup/make_og.py --out /tmp/og.png

웜크림(#F6EDE3) 바탕 + Peanut Pick 공식 로고 + 간결한 한국어 서브타이틀 +
오른쪽 TOP 이벤트 카드 3장 + Peanut Studio 미니 워터마크. 렌더링은 og_render.py 공용.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from og_render import ROOT, render_og


def make(out_path: Path) -> Path:
    cards = [
        dict(badge="무로그인", tag="상시 갱신", name="대형 커피·음료 퀴즈 이벤트", sub="기프티콘 · 500명+ 추첨",
             badge_bg="#FCEBE0", badge_fg="#C2551F"),
        dict(badge="무로그인", tag="설문 참여", name="공공기관 만족도 설문 조사", sub="모바일 상품권 · 100명+ 추첨",
             badge_bg="#E8ECFF", badge_fg="#4353C6"),
        dict(badge="오늘 마감", tag="10초 컷", name="마감 임박 무료 기프티콘", sub="네이버폼·구글폼 간편 응모",
             badge_bg="#E2F5EE", badge_fg="#197C59"),
    ]
    out = render_og(
        out_path,
        line1="오늘 진행 중인",
        line2="무료 기프티콘 이벤트",
        subs=["커피 · 상품권 · 설문 · 경품", "로그인 없이 바로 참여 · 매일 갱신"],
        url="peanutpick.com",
        cards=cards,
    )
    print(f"[make_og] {out} ({out.stat().st_size:,} bytes)")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="피넛pick OG 이미지(1200x630) 생성")
    ap.add_argument("--out", default=str(ROOT / "og-image.png"))
    args = ap.parse_args()
    make(Path(args.out))
