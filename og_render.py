#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick OG 이미지(1200×630) 공용 렌더러.

- 배경: 웜크림 #F7F6F3
- 왼쪽 위: Peanut Pick 공식 로고(투명 PNG, 검정 + 흰 눈 2개)
- 왼쪽: 2줄 헤드라인(한 줄 검정 · 한 줄 주황) + 서브타이틀 + 주소
- 오른쪽: TOP 3 카드 3장(계단식)
- 오른쪽 아래: 작은 Peanut Studio 로고 워터마크
한글은 Noto Sans CJK KR Regular + stroke(굵기 보정)으로 그린다. 이모지·깨지는 문자 없음.
2배 해상도(2400×1260)로 그린 뒤 LANCZOS로 줄여 가장자리를 또렷하게 만든다.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
W, H = 1200, 630
SS = 2

FONT_CANDIDATES = (
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
)

BG = "#F7F6F3"
INK = "#37352F"
ORANGE = "#8A5325"
MUTED = "#6D655E"
DARK_MUTED = "#4E4740"
CARD_LINE = "#F0E6DC"
LOGO_H = ROOT / "assets" / "peanut-pick-logo-h.png"
STUDIO_LOGO_H = ROOT / "assets" / "peanut-studio-logo-h.png"


def _font_path() -> str:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return p
    raise SystemExit("[오류] Noto Sans CJK KR 폰트를 찾지 못했습니다.")


def _font(path: str, size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, int(round(size * SS)))


def _S(v: float) -> int:
    return int(round(v * SS))


def _draw_bold(d: ImageDraw.ImageDraw, xy, text: str, fnt, fill: str, sw: float = 1.4) -> None:
    d.text(xy, text, font=fnt, fill=fill, stroke_width=max(0, int(round(sw * SS))), stroke_fill=fill)


def _text_w(d: ImageDraw.ImageDraw, text: str, fnt) -> float:
    b = d.textbbox((0, 0), text, font=fnt, stroke_width=0)
    return b[2] - b[0]


def _card(font_path: str, *, badge: str, tag: str, name: str, sub: str, badge_bg: str, badge_fg: str) -> Image.Image:
    """TOP 카드 한 장(1x 기준 398×128)을 2배 해상도로 그린다."""
    cw, ch = _S(398), _S(128)
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=_S(22), fill="#FFFFFF", outline=CARD_LINE, width=_S(1))

    f_badge = _font(font_path, 17)
    badge_w = _text_w(cd, badge, f_badge) + _S(22)
    bx0, by0, bx1, by1 = _S(22), _S(20), _S(22) + int(round(badge_w)), _S(48)
    cd.rounded_rectangle([bx0, by0, bx1, by1], radius=_S(14), fill=badge_bg)
    cd.text(((bx0 + bx1) // 2, (by0 + by1) // 2), badge, font=f_badge, fill=badge_fg, anchor="mm", stroke_width=_S(0.5), stroke_fill=badge_fg)

    f_tag = _font(font_path, 17)
    cd.text((bx1 + _S(12), (by0 + by1) // 2), tag, font=f_tag, fill=MUTED, anchor="lm")

    f_name = _font(font_path, 25)
    f_sub = _font(font_path, 18)
    limit = cw - _S(22) - _S(22)
    name_w = _text_w(cd, name, f_name)
    sub_w = _text_w(cd, sub, f_sub)
    if name_w > limit:
        raise SystemExit(f"[오류] OG 카드 이름이 넘칩니다: {name!r} ({name_w / SS:.0f}px > {limit / SS:.0f}px)")
    if sub_w > limit:
        raise SystemExit(f"[오류] OG 카드 부제가 넘칩니다: {sub!r} ({sub_w / SS:.0f}px > {limit / SS:.0f}px)")
    _draw_bold(cd, (_S(22), _S(56)), name, f_name, INK, sw=0.9)
    cd.text((_S(22), _S(91)), sub, font=f_sub, fill=MUTED)
    return card


def _add_shadow(base: Image.Image, card: Image.Image, pos, radius: float = 14) -> None:
    x, y = _S(pos[0]), _S(pos[1])
    shadow = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([x, y + _S(8), x + card.width, y + card.height + _S(8)], radius=_S(22), fill=(92, 68, 48, 34))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius * SS))
    base.alpha_composite(shadow)
    base.alpha_composite(card, (x, y))


def _paste_logo(base: Image.Image, path: Path, *, x: float, y: float, height: float, opacity: float = 1.0) -> tuple[int, int]:
    im = Image.open(path).convert("RGBA")
    th = _S(height)
    tw = round(im.width * th / im.height)
    im = im.resize((tw, th), Image.Resampling.LANCZOS)
    if opacity < 1.0:
        a = im.getchannel("A").point(lambda p: int(p * opacity))
        im.putalpha(a)
    base.alpha_composite(im, (_S(x), _S(y)))
    return tw, th


def fit_text(text: str, *, size: float, max_px: float, suffix: str = "…") -> str:
    """1x 기준 max_px 안에 들어오도록 text를 줄인다.

    단어 경계(공백)에서 줄이는 쪽을 먼저 시도하고, 안 되면 글자 단위로 자른다.
    (예: 히어로 카드 이름·부제가 카드 폭을 넘지 않게)
    """
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    fnt = _font(_font_path(), size)
    limit = _S(max_px)
    if _text_w(probe, text, fnt) <= limit:
        return text
    words = text.split(" ")
    for n in range(len(words) - 1, 0, -1):
        cand = " ".join(words[:n]).rstrip(" ·×+") + suffix
        if _text_w(probe, cand, fnt) <= limit:
            return cand
    cut = text
    while cut and _text_w(probe, cut + suffix, fnt) > limit:
        cut = cut[:-1]
    return (cut.rstrip() + suffix) if cut else suffix


def render_og(
    out_path: Path,
    *,
    line1: str,
    line2: str,
    subs: list[str],
    url: str,
    cards: list[dict] | None = None,
    right=None,
) -> Path:
    """왼쪽 열(로고·헤드라인·서브·주소)은 공용, 오른쪽은 카드 3장(cards) 또는 right(이미지) 콜백.

    right는 2배 해상도 RGBA 이미지(Image)를 받아 오른쪽 영역을 직접 그리는 함수다.
    """
    if not LOGO_H.exists() or not STUDIO_LOGO_H.exists():
        raise SystemExit("[오류] Peanut Pick / Peanut Studio 로고 PNG가 없습니다.")
    if right is None and (cards is None or len(cards) != 3):
        raise SystemExit("[오류] OG 카드는 정확히 3장이거나 right 콜백이어야 합니다.")
    font_path = _font_path()
    img = Image.new("RGBA", (W * SS, H * SS), BG)
    d = ImageDraw.Draw(img)
    lx = 76
    max_w = 600

    # ── 왼쪽 위: Peanut Pick 공식 로고 ──
    _paste_logo(img, LOGO_H, x=lx, y=84, height=56)

    # ── 헤드라인 2줄 (카드와 겹치지 않게 폭에 맞춰 자동 축소) ──
    size = 58
    while size > 40:
        f_test = _font(font_path, size)
        if max(_text_w(d, line1, f_test), _text_w(d, line2, f_test)) <= _S(max_w):
            break
        size -= 1
    f_head = _font(font_path, size)
    _draw_bold(d, (_S(lx), _S(170)), line1, f_head, INK, sw=2.0)
    _draw_bold(d, (_S(lx), _S(250)), line2, f_head, ORANGE, sw=2.0)

    # ── 서브타이틀 ──
    f_sub = _font(font_path, 26)
    sub_sw = 0.5
    if len(subs) == 1:
        if _text_w(d, subs[0], f_sub) > _S(max_w + 10):
            f_sub = _font(font_path, 24)
        d.ellipse([_S(lx + 2), _S(368), _S(lx + 14), _S(380)], fill=ORANGE)
        _draw_bold(d, (_S(lx + 24), _S(357)), subs[0], f_sub, DARK_MUTED, sw=sub_sw)
    else:
        y = 352
        for i, s in enumerate(subs[:2]):
            if i == 0:
                d.ellipse([_S(lx + 2), _S(y + 11), _S(lx + 14), _S(y + 23)], fill=ORANGE)
                _draw_bold(d, (_S(lx + 24), _S(y)), s, f_sub, DARK_MUTED, sw=sub_sw)
            else:
                _draw_bold(d, (_S(lx + 24), _S(y + 40)), s, f_sub, MUTED, sw=sub_sw)
            if _text_w(d, s, f_sub) > _S(max_w + 10):
                raise SystemExit(f"[오류] OG 서브타이틀이 넘칩니다: {s!r}")

    # ── 주소 ──
    f_url = _font(font_path, 24)
    _draw_bold(d, (_S(lx), _S(482)), url, f_url, MUTED, sw=0.6)

    # ── 오른쪽: 카드 3장 또는 페이지별 커스텀 일러스트(right) ──
    if right is not None:
        right(img)
    else:
        positions = [(742, 92), (712, 248), (730, 404)]
        for (cx, cy), spec in zip(positions, cards):
            card = _card(font_path, **spec)
            _add_shadow(img, card, (cx, cy))

    # ── 오른쪽 아래: Peanut Studio 미니 워터마크 ──
    sw_im = Image.open(STUDIO_LOGO_H)
    wm_w = round(sw_im.width * 21 / sw_im.height)
    _paste_logo(img, STUDIO_LOGO_H, x=W - lx - wm_w, y=565, height=21, opacity=0.6)

    out = img.convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.save(out_path, "PNG", optimize=True)
    return out_path
