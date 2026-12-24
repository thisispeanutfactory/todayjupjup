#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""오늘의 줍줍 — 정적 OG 이미지(og-image.png, 1200x630) 생성 스크립트

  python3 today-jupjup/make_og.py                # today-jupjup/og-image.png 생성
  python3 today-jupjup/make_og.py --out /tmp/og.png

쿨 그레이(#F4F5F7) 바탕에 주황(#EA7842) 포인트, 왼쪽에는 브랜드·헤드라인,
오른쪽에는 실제 사이트의 이벤트 카드 3장을 쌓아 올린 '카드 미리보기' 구성.
날짜·건수 같은 고정 숫자 없이 언제 봐도 자연스러운 상시 문구만 쓴다.
3배 해상도(3600x1890)로 그린 뒤 LANCZOS로 줄여 가장자리를 또렷하게 만든다.
한글은 Pretendard(ExtraBold/Bold)를 쓴다.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
W, H = 1200, 630
SS = 3  # 3배 해상도로 그린 뒤 LANCZOS로 줄여 텍스트·테두리를 razor-sharp하게

FONT_DIRS = [
    ROOT / "fonts",
    ROOT.parent / "work" / "shorts_todayjupjup_v3" / "fonts",
    Path("/workspace/work/shorts_todayjupjup_v3/fonts"),
]

BG = "#F4F5F7"
ORANGE = "#EA7842"
INK = "#18181B"
SUB = "#52525B"
MUTED = "#71717A"
CARD_LINE = "#E4E4E7"


def pick_font(name: str) -> str:
    for d in FONT_DIRS:
        p = d / name
        if p.exists():
            return str(p)
    raise SystemExit(
        f"[오류] {name} 폰트를 찾지 못했습니다. today-jupjup/fonts/에 Pretendard-Bold.otf·Pretendard-ExtraBold.otf를 넣어 주세요."
    )


def font(path: str, size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, int(round(size * SS)))


def S(v: float) -> int:
    return int(round(v * SS))


def add_shadow(base: Image.Image, card: Image.Image, pos: tuple[int, int], radius: float, offset=(0, 12), color=(15, 23, 42, 26)) -> None:
    """카드 레이어 아래에 부드러운 그림자를 깔고 카드를 합성한다(좌표는 1x 기준)."""
    pad = S(radius * 3)
    alpha = card.split()[-1]
    sh = Image.new("RGBA", card.size, color[:3] + (0,))
    sh.putalpha(alpha.point(lambda p: int(p * (color[3] / 255.0))))
    canvas = Image.new("RGBA", (card.width + pad * 2, card.height + pad * 2), (0, 0, 0, 0))
    canvas.paste(sh, (pad, pad))
    canvas = canvas.filter(ImageFilter.GaussianBlur(radius * SS))
    x, y = S(pos[0]), S(pos[1])
    base.alpha_composite(canvas, (x + S(offset[0]) - pad, y + S(offset[1]) - pad))
    base.alpha_composite(card, (x, y))


def make_event_card(f_eb: str, f_bd: str, badge: str, badge_bg: str, badge_fg: str, tag: str, title: str, meta: str) -> Image.Image:
    """실제 사이트의 이벤트 카드 한 장(1x 기준 468x142)을 3배 해상도로 그린다."""
    cw, ch = S(468), S(142)
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)

    # 흰 카드 + 옅은 테두리(둥근 모서리)
    cd.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=S(22), fill="#FFFFFF", outline=CARD_LINE, width=S(2))

    # 배지: 글자 폭에 맞춰 폭을 잡는다 (좌우 여백 14)
    fb = font(f_eb, 18)
    badge_w = cd.textlength(badge, font=fb) + S(28)
    bx0, by0, bx1, by1 = S(24), S(22), S(24) + int(round(badge_w)), S(54)
    cd.rounded_rectangle([bx0, by0, bx1, by1], radius=S(16), fill=badge_bg)
    cd.text(((bx0 + bx1) // 2, (by0 + by1) // 2), badge, font=fb, fill=badge_fg, anchor="mm")

    # 태그(상태 문구): 배지 오른쪽에 나란히
    ft = font(f_bd, 18)
    cd.text((bx1 + S(14), (by0 + by1) // 2), tag, font=ft, fill=MUTED, anchor="lm")

    # 제목 · 메타
    ftitle = font(f_eb, 24)
    fmeta = font(f_bd, 18)
    title_w = cd.textlength(title, font=ftitle)
    meta_w = cd.textlength(meta, font=fmeta)
    limit = cw - S(24) - S(22)
    if title_w > limit or meta_w > limit:
        raise SystemExit(f"[오류] 카드 글자가 넘칩니다: title={title_w / SS:.0f}px meta={meta_w / SS:.0f}px (한도 {limit / SS:.0f}px)")
    cd.text((S(24), S(68)), title, font=ftitle, fill=INK)
    cd.text((S(24), S(104)), meta, font=fmeta, fill=SUB)
    return card


def make(out_path: Path) -> None:
    f_eb = pick_font("Pretendard-ExtraBold.otf")
    f_bd = pick_font("Pretendard-Bold.otf")

    img = Image.new("RGBA", (W * SS, H * SS), BG)
    d = ImageDraw.Draw(img)

    # ── 왼쪽: 브랜드 · 헤드라인 ──
    # 주황 점 + 브랜드명
    d.ellipse([S(80), S(148), S(102), S(170)], fill=ORANGE)
    d.text((S(116), S(159)), "오늘의 줍줍", font=font(f_eb, 30), fill=INK, anchor="lm")

    # 헤드라인 2줄
    d.text((S(80), S(206)), "매일 새로 뜨는", font=font(f_eb, 58), fill=INK)
    d.text((S(80), S(284)), "무료 이벤트 모음", font=font(f_eb, 58), fill=ORANGE)

    # 설명 2줄
    d.text((S(82), S(386)), "커피 · 상품권 · 설문 · 경품", font=font(f_bd, 26), fill=SUB)
    d.text((S(82), S(428)), "로그인 없이 바로 참여 · 매일 갱신", font=font(f_bd, 24), fill=MUTED)

    # 주소
    d.text((S(82), S(514)), "todayjupjup.pages.dev", font=font(f_bd, 24), fill=MUTED)

    # 왼쪽 글자가 카드 영역을 침범하지 않는지 확인 (카드 왼쪽 여백 32px 이상)
    left_max = max(
        d.textlength("매일 새로 뜨는", font=font(f_eb, 58)) + S(80),
        d.textlength("무료 이벤트 모음", font=font(f_eb, 58)) + S(80),
        d.textlength("로그인 없이 바로 참여 · 매일 갱신", font=font(f_bd, 24)) + S(82),
        d.textlength("todayjupjup.pages.dev", font=font(f_bd, 24)) + S(82),
    )
    if left_max > S(620 - 32):
        raise SystemExit(f"[오류] 왼쪽 텍스트가 카드와 겹칩니다: {left_max / SS:.0f}px > {620 - 32}px")

    # ── 오른쪽: 이벤트 카드 3장(계단식으로 살짝 어긋나게 쌓음) ──
    c1 = make_event_card(f_eb, f_bd, "무로그인", "#FFF1EB", "#C2410C", "상시 갱신", "대형 커피·음료 퀴즈 이벤트", "기프티콘 · 500명+ 추첨")
    c2 = make_event_card(f_eb, f_bd, "무로그인", "#EEF2FF", "#3730A3", "설문 참여", "공공기관 만족도 설문 조사", "모바일 상품권 · 100명+ 추첨")
    c3 = make_event_card(f_eb, f_bd, "오늘 마감", "#ECFDF5", "#047857", "10초 컷", "마감 임박 무료 기프티콘", "네이버폼·구글폼 간편 응모")

    add_shadow(img, c3, (648, 396), radius=14, offset=(0, 10), color=(15, 23, 42, 22))
    add_shadow(img, c2, (620, 234), radius=16, offset=(0, 12), color=(15, 23, 42, 26))
    add_shadow(img, c1, (656, 72), radius=16, offset=(0, 12), color=(15, 23, 42, 26))

    out = img.convert("RGB").resize((W, H), Image.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.save(out_path, "PNG", optimize=True)
    print(f"[make_og] {out_path} ({W}x{H}, {out_path.stat().st_size:,} bytes) · 폰트: {Path(f_eb).name}, {Path(f_bd).name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="오늘의 줍줍 OG 이미지(1200x630) 생성")
    ap.add_argument("--out", default=str(ROOT / "og-image.png"))
    args = ap.parse_args()
    make(Path(args.out))
