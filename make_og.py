#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""오늘의 줍줍 — 정적 OG 이미지(og-image.png, 1200x630) 생성 스크립트

  python3 today-jupjup/make_og.py            # today-jupjup/og-image.png 생성
  python3 today-jupjup/make_og.py --out /tmp/og.png

사이트 히어로(.hero)와 같은 짙은 남색 바탕 + 인디고·그린 글로우 톤에
브랜드 문구를 얹은 1200x630 PNG를 만든다. 한글이 깨지지 않도록 Pretendard(없으면 Noto Sans CJK KR)를 쓴다.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
W, H = 1200, 630
SS = 2  # 2배로 그린 뒤 LANCZOS로 줄여 가장자리를 매끄럽게

FONT_CANDIDATES_BOLD = [
    ROOT / "fonts" / "Pretendard-Bold.otf",
    Path("/workspace/work/shorts_jupjup/fonts/Pretendard-Bold.otf"),
    Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"),
]
FONT_CANDIDATES_XBOLD = [
    ROOT / "fonts" / "Pretendard-ExtraBold.otf",
    Path("/workspace/work/shorts_jupjup/fonts/Pretendard-ExtraBold.otf"),
    Path("/workspace/work/shorts_jupjup/fonts/Pretendard-Bold.otf"),
    Path("/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"),
]


def pick_font(candidates) -> str:
    for p in candidates:
        if p.exists():
            return str(p)
    raise SystemExit("[오류] 사용할 한글 폰트를 찾지 못했습니다. today-jupjup/fonts/에 Pretendard-Bold.otf·Pretendard-ExtraBold.otf를 넣어 주세요.")


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def build_background() -> np.ndarray:
    w, h = W * SS, H * SS
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = np.clip(xx / w * 0.62 + yy / h * 0.38, 0, 1)
    c0 = np.array([27, 33, 48], dtype=np.float32)   # #1B2130
    c1 = np.array([12, 16, 25], dtype=np.float32)   # #0C1019
    bg = c0[None, None, :] * (1 - t[..., None]) + c1[None, None, :] * t[..., None]

    def glow(img, cx, cy, radius, color, strength):
        d = np.sqrt((xx - cx * SS) ** 2 + (yy - cy * SS) ** 2) / (radius * SS)
        a = (np.clip(1 - d, 0, 1) ** 2 * strength)[..., None]
        return img * (1 - a) + np.array(color, dtype=np.float32)[None, None, :] * a

    bg = glow(bg, 1010, 30, 620, (99, 102, 241), 0.52)
    bg = glow(bg, 40, 650, 520, (16, 185, 129), 0.38)
    bg = glow(bg, 1190, 640, 460, (79, 70, 229), 0.36)
    return np.clip(bg, 0, 255).astype(np.uint8)


def rounded_gradient(size, box, radius, c0, c1, horizontal=True):
    """둥근 사각형 안에만 그라데이션을 채운 RGBA 레이어."""
    w, h = size
    x0, y0, x1, y1 = [int(v * SS) for v in box]
    r = int(radius * SS)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((x0, y0, x1, y1), radius=r, fill=255)
    bx0, by0, bx1, by1 = x0, y0, x1, y1
    bw, bh = max(1, bx1 - bx0), max(1, by1 - by0)
    yy, xx = np.mgrid[0:bh, 0:bw].astype(np.float32)
    t = (xx / bw) if horizontal else (yy / bh)
    t = t[..., None]
    grad = np.array(c0, np.float32)[None, None, :] * (1 - t) + np.array(c1, np.float32)[None, None, :] * t
    layer = np.zeros((h, w, 4), np.uint8)
    layer[by0:by1, bx0:bx1, :3] = np.clip(grad, 0, 255).astype(np.uint8)
    layer[by0:by1, bx0:bx1, 3] = np.array(mask)[by0:by1, bx0:bx1]
    return Image.fromarray(layer, "RGBA")


def draw_sparkle(d: ImageDraw.ImageDraw, cx, cy, r, color):
    """네 갈래 반짝이(다이아몬드)"""
    cx, cy, r = cx * SS, cy * SS, r * SS
    k = r * 0.28
    pts = [(cx, cy - r), (cx + k, cy - k), (cx + r, cy), (cx + k, cy + k),
           (cx, cy + r), (cx - k, cy + k), (cx - r, cy), (cx - k, cy - k)]
    d.polygon(pts, fill=color)


def make(out_path: Path) -> None:
    bold_path = pick_font(FONT_CANDIDATES_BOLD)
    xbold_path = pick_font(FONT_CANDIDATES_XBOLD)

    w, h = W * SS, H * SS
    base = Image.fromarray(build_background(), "RGB").convert("RGBA")

    # ── 오른쪽 기프트 타일 (그림자 + 인디고 그라데이션 타일) ──
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (int(846 * SS), int(176 * SS), int(1140 * SS), int(470 * SS)), radius=int(84 * SS), fill=(5, 8, 18, 150)
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(28 * SS))
    base = Image.alpha_composite(base, shadow)

    tile = rounded_gradient((w, h), (838, 150, 1130, 442), 76, (124, 126, 255), (67, 56, 202))
    base = Image.alpha_composite(base, tile)

    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # 타일 테두리 하이라이트
    d.rounded_rectangle(
        (int(838 * SS), int(150 * SS), int(1130 * SS), int(442 * SS)),
        radius=int(76 * SS), outline=(255, 255, 255, 46), width=int(2 * SS)
    )

    # 타일 안 기프트 박스 (흰색)
    def rr(x0, y0, x1, y1, rad, fill):
        d.rounded_rectangle((int(x0 * SS), int(y0 * SS), int(x1 * SS), int(y1 * SS)), radius=int(rad * SS), fill=fill)

    white = (255, 255, 255, 246)
    ribbon = (76, 67, 214, 255)
    # 몸통 · 뚜껑
    rr(922, 286, 1028, 380, 12, white)
    rr(902, 252, 1048, 296, 12, white)
    # 세로 리본(뚜껑·몸통) + 가로 리본
    rr(966, 252, 986, 380, 0, ribbon)
    rr(902, 266, 1048, 280, 0, ribbon)
    # 리본 꼭지(양쪽 고리)
    d.ellipse((int(920 * SS), int(206 * SS), int(972 * SS), int(256 * SS)), fill=white)
    d.ellipse((int(978 * SS), int(206 * SS), int(1030 * SS), int(256 * SS)), fill=white)
    d.ellipse((int(934 * SS), int(220 * SS), int(964 * SS), int(244 * SS)), fill=(124, 126, 255, 255))
    d.ellipse((int(986 * SS), int(220 * SS), int(1016 * SS), int(244 * SS)), fill=(124, 126, 255, 255))
    # 반짝이
    draw_sparkle(d, 1088, 108, 18, (255, 255, 255, 210))
    draw_sparkle(d, 830, 470, 13, (255, 255, 255, 160))
    draw_sparkle(d, 1110, 472, 10, (255, 255, 255, 130))

    # ── 왼쪽 텍스트 블록 ──
    # 상단 배지
    f_badge = font(bold_path, 26 * SS)
    badge_text = "무로그인 기프티콘 이벤트 모음"
    tw = d.textlength(badge_text, font=f_badge)
    bx0, by0 = 84 * SS, 66 * SS
    bx1 = bx0 + int(tw) + 58 * SS
    by1 = by0 + 46 * SS
    d.rounded_rectangle((bx0, by0, bx1, by1), radius=23 * SS, fill=(255, 255, 255, 22), outline=(255, 255, 255, 52), width=max(1, SS))
    d.ellipse((bx0 + 20 * SS, by0 + 18 * SS, bx0 + 30 * SS, by0 + 28 * SS), fill=(110, 231, 160, 255))
    d.text((bx0 + 40 * SS, by0 + 23 * SS), badge_text, font=f_badge, fill=(226, 232, 255, 240), anchor="lm")

    # 메인 타이틀
    f_title = font(xbold_path, 140 * SS)
    d.text((82 * SS, 128 * SS), "오늘의 줍줍", font=f_title, fill=(250, 251, 255, 255))

    # 강조 바 (인디고 → 그린)
    bar = rounded_gradient((w, h), (86, 312, 214, 321), 4, (129, 140, 248), (52, 211, 153), horizontal=True)
    base = Image.alpha_composite(base, bar)

    # 서브타이틀
    f_sub = font(xbold_path, 56 * SS)
    d.text((84 * SS, 340 * SS), "알짜배기 이벤트 모음", font=f_sub, fill=(199, 210, 254, 255))

    # 설명 2줄
    f_desc = font(bold_path, 27 * SS)
    d.text((86 * SS, 428 * SS), "커피·상품권·경품·포인트, 매일 새로 올라오는", font=f_desc, fill=(186, 194, 208, 245))
    d.text((86 * SS, 468 * SS), "무로그인 참여 이벤트를 한곳에 모았습니다.", font=f_desc, fill=(186, 194, 208, 245))

    # 카테고리 칩
    f_chip = font(bold_path, 24 * SS)
    chips = [("커피·음료", (240, 180, 120)), ("상품권", (147, 160, 255)), ("경품·굿즈", (255, 138, 138)), ("포인트", (247, 201, 92))]
    cx = 86 * SS
    cy0, cy1 = 524 * SS, 568 * SS
    for label, dot in chips:
        tw = d.textlength(label, font=f_chip)
        cw = int(tw) + 54 * SS
        d.rounded_rectangle((cx, cy0, cx + cw, cy1), radius=22 * SS, fill=(255, 255, 255, 20), outline=(255, 255, 255, 36), width=max(1, SS))
        d.ellipse((cx + 17 * SS, cy0 + 16 * SS, cx + 27 * SS, cy0 + 26 * SS), fill=dot + (255,))
        d.text((cx + 36 * SS, (cy0 + cy1) // 2), label, font=f_chip, fill=(232, 235, 243, 240), anchor="lm")
        cx += cw + 12 * SS

    # 푸터
    f_foot = font(bold_path, 25 * SS)
    d.text((86 * SS, 584 * SS), "Peanut Labs Inc.", font=f_foot, fill=(229, 231, 235, 235), anchor="la")
    d.text((1114 * SS, 584 * SS), "todayjupjup.pages.dev", font=f_foot, fill=(154, 160, 168, 255), anchor="ra")

    img = Image.alpha_composite(base, ov).convert("RGB")
    img = img.resize((W, H), Image.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG", optimize=True)
    print(f"[make_og] {out_path} ({W}x{H}, {out_path.stat().st_size:,} bytes) · 폰트: {Path(xbold_path).name}, {Path(bold_path).name}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="오늘의 줍줍 OG 이미지(1200x630) 생성")
    ap.add_argument("--out", default=str(ROOT / "og-image.png"))
    args = ap.parse_args()
    make(Path(args.out))
