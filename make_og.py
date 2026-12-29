#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛pick — 메인 OG 이미지(og-image.png, 1200×630) 생성 스크립트 (A안 · 웜크림 시그니처, v6)

  python3 today-jupjup/make_og.py
  python3 today-jupjup/make_og.py --out /tmp/og.png

승인된 초미니멀 A안 디자인:
  - 배경: 웜크림 #F6EDE3 단색 (카드·선·URL 텍스트 없음)
  - 중앙: 공식 가로 로고(peanut-pick-logo-h.png) 높이 165px
      · 왼쪽 땅콩 심볼 때문에 오른쪽으로 쏠려 보이므로 시각 중심 보정 -19px
  - 로고 아래 28px: "귀찮은 이벤트 찾기, 이제 한 번이면 끝" (Pretendard Bold 44px, #3D352E, 자간 -0.025em)
  - 로고+카피 묶음은 상하 정중앙보다 23px 위 (골든 센터)
  - 하단: 텍스트 서명 `by peanut studio` (전부 소문자 · Plus Jakarta Sans Light 300 · 20px · #A89C90 · 자간 -0.025em · 하단 여백 44px · x=600 정중앙)
2배 해상도(2400×1260)로 그린 뒤 LANCZOS로 줄여 가장자리를 또렷하게 만든다.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
W, H = 1200, 630
SS = 2

BG = "#F6EDE3"
TAG_COLOR = "#3D352E"
TAG_TEXT = "귀찮은 이벤트 찾기, 이제 한 번이면 끝"

LOGO_H = ROOT / "assets" / "peanut-pick-logo-h.png"

# 레이아웃 (1x 기준 px)
LOGO_HEIGHT = 165          # 160~170
LOGO_SHIFT_X = -19         # 왼쪽 땅콩 심볼 보정 (-16~-22)
TAG_GAP = 28               # 로고 아래 간격
TAG_SIZE = 44              # 42~46
TAG_TRACKING_EM = -0.025   # 자간
BLOCK_LIFT = 23            # 로고+카피 묶음을 정중앙보다 위로 (20~26)

# 하단 텍스트 서명 (로고 이미지 → 텍스트로 교체)
SIGN_TEXT = "by peanut studio"          # 전부 소문자
SIGN_SIZE = 20
SIGN_COLOR = "#A89C90"                  # 웜브라운 그레이, 은은한 톤
SIGN_TRACKING_EM = -0.025
SIGN_BOTTOM = 44
SIGN_WEIGHT = 300            # Plus Jakarta Sans Light

FONT_CANDIDATES = (
    "/workspace/work/peanutpick_fonts/Pretendard-Bold.otf",
    "/workspace/work/shorts_first_love/fonts/Pretendard-Bold.otf",
    "/workspace/work/shorts_jupjup/fonts/Pretendard-Bold.otf",
    str(ROOT / "assets" / "fonts" / "Pretendard-Bold.otf"),
)
SIGN_FONT_CANDIDATES = (
    "/workspace/work/peanutpick_fonts/pjs/PlusJakartaSans-var.ttf",  # Google Fonts Plus Jakarta Sans[wght] (Light 300)
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
)


def _S(v: float) -> int:
    return int(round(v * SS))


def _font_path() -> str:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return p
    raise SystemExit("[오류] Pretendard-Bold 폰트를 찾지 못했습니다.")


def _sign_font_path() -> str:
    for p in SIGN_FONT_CANDIDATES:
        if Path(p).exists():
            return p
    raise SystemExit("[오류] 하단 서명용 Regular 폰트를 찾지 못했습니다.")


def _load_logo(path: Path, height: float) -> Image.Image:
    im = Image.open(path).convert("RGBA")
    th = _S(height)
    tw = round(im.width * th / im.height)
    return im.resize((tw, th), Image.Resampling.LANCZOS)


def _render_tagline(text: str, font_path: str, *, size: float = TAG_SIZE,
                    color: str = TAG_COLOR, tracking_em: float = TAG_TRACKING_EM,
                    weight: int | None = None) -> Image.Image:
    """자간을 적용해 한 줄 텍스트를 RGBA 레이어로 렌더링하고 잉크 영역만큼 잘라 반환."""
    fnt = ImageFont.truetype(font_path, _S(size))
    if weight is not None:
        fnt.set_variation_by_axes([weight])  # 가변 폰트 굵기축
    tracking = _S(size * tracking_em)

    pad = _S(40)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    widths = [probe.textlength(ch, font=fnt) for ch in text]
    total_w = int(round(sum(widths) + tracking * (len(text) - 1)))
    canvas_w = total_w + pad * 2
    canvas_h = _S(size * 2) + pad * 2

    layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x = float(pad)
    for ch, w in zip(text, widths):
        d.text((x, pad), ch, font=fnt, fill=color)
        x += w + tracking

    bbox = layer.getbbox()
    return layer.crop(bbox)


def make(out_path: Path) -> Path:
    font_path = _font_path()

    base = Image.new("RGBA", (W * SS, H * SS), BG)

    # 1) 메인 로고 (가로 시각 중심 보정)
    logo = _load_logo(LOGO_H, LOGO_HEIGHT)
    # 2) 카피
    tag = _render_tagline(TAG_TEXT, font_path)

    # 3) 로고+카피 묶음: 상하 골든 센터(정중앙보다 BLOCK_LIFT 위)
    block_h = logo.height + _S(TAG_GAP) + tag.height
    target_center_y = _S(H / 2 - BLOCK_LIFT)
    block_top = int(round(target_center_y - block_h / 2))

    logo_x = int(round(_S(W / 2 + LOGO_SHIFT_X) - logo.width / 2))
    logo_y = block_top
    base.alpha_composite(logo, (logo_x, logo_y))

    tag_x = int(round(_S(W / 2) - tag.width / 2))
    tag_y = logo_y + logo.height + _S(TAG_GAP)
    base.alpha_composite(tag, (tag_x, tag_y))

    # 4) 하단 텍스트 서명 `by peanut studio` (정확히 가로 정중앙 x=600, 은은한 Regular)
    sign = _render_tagline(SIGN_TEXT, _sign_font_path(), size=SIGN_SIZE,
                           color=SIGN_COLOR, tracking_em=SIGN_TRACKING_EM, weight=SIGN_WEIGHT)
    sign_x = int(round(_S(W / 2) - sign.width / 2))
    sign_y = _S(H - SIGN_BOTTOM) - sign.height
    base.alpha_composite(sign, (sign_x, sign_y))

    out_img = base.convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_img.save(out_path, "PNG", optimize=True)
    print(f"[make_og] {out_path} ({out_path.stat().st_size:,} bytes) "
          f"logo={logo.width // SS}x{logo.height // SS}@x={logo_x // SS},y={logo_y // SS} "
          f"tag={tag.width // SS}x{tag.height // SS}@x={tag_x // SS},y={tag_y // SS} "
          f"sign={sign.width // SS}x{sign.height // SS}@x={sign_x // SS},y={sign_y // SS}")
    return out_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="피넛pick OG 이미지(1200x630) 생성 · A안 v6")
    ap.add_argument("--out", default=str(ROOT / "og-image.png"))
    args = ap.parse_args()
    make(Path(args.out))
