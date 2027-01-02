#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick — OG 썸네일 v9 (1200×630) 렌더링 엔진 · 메인(`/`)

(v8 = v7 디자인 그대로 + 알약 글자 세로 정중앙 보정: font.getbbox() 잉크 기준 · 2026-12-30)
(v9 = 서명 `by peanut studio`를 bottom 5% → 10%로 올려 카톡 공유 카드에서 잘 보이게 · 2026-12-30)

  python3 today-jupjup/make_og.py                       # → today-jupjup/og-image.png
  python3 today-jupjup/make_og.py --out /tmp/og.png

확정 디자인: downloads/og_v7_final_aligned_preview.html (중간 정렬) 100% 동일 구현.
  - 캔버스 1200×630 RGB PNG · 2× (2400×1260) 슈퍼샘플링 → LANCZOS 다운샘플
  - 배경: radial-gradient(circle at 82% 48%, #FFF7ED 0%, #F7F6F3 62%)
  - 좌측 블록(52%, align-items:center · text-align:center):
      로고(darken) → 헤드라인(Pretendard ExtraBold 800, <em> 오렌지 #8A5325)
      → 알약 3개(gap 3px 쫀쫀·SemiBold 600 17.9px·padding 6.7/12.3px)
  - 우측 플로팅 카드 2장(44%, rotate(-1.5deg), 2번째 translateX(7px)·opacity .94)
  - 하단 서명 `by peanut studio` (Plus Jakarta Sans Light 300 · 24px · rgba(61,53,46,.38)
    · letter-spacing -0.025em · bottom 5% · 가로 정중앙)

미리보기 HTML(536px 캔버스)의 px 값을 1200/536 배율로 그대로 옮겨 구현했다.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
W, H, SS = 1200, 630, 2
K = 1200.0 / 536.0                      # 미리보기 캔버스(536px) → 1200px 배율

# ── 폰트 ──────────────────────────────────────────────────────────────
FONT_DIR = Path("/workspace/work/peanutpick_fonts")
FONT_XB = FONT_DIR / "Pretendard-ExtraBold.otf"     # 800
FONT_SB = FONT_DIR / "Pretendard-SemiBold.otf"      # 600
FONT_RG = FONT_DIR / "Pretendard-Regular.otf"       # 400
FONT_PJS = FONT_DIR / "pjs" / "PlusJakartaSans-var.ttf"   # Plus Jakarta Sans (Light 300)

LOGO_CANDIDATES = (
    Path("/workspace/downloads/peanut_pick_logo_trimmed.png"),
    ROOT / "assets" / "peanut-pick-logo-h.png",
)

# ── 색 ────────────────────────────────────────────────────────────────
BG_IN = (255, 247, 237)      # #FFF7ED
BG_OUT = (247, 246, 243)     # #F7F6F3
HL_COLOR = (55, 53, 47)      # #37352F
EM_COLOR = (138, 83, 37)     # #8A5325
PILL_BG = (255, 255, 255, 235)   # rgba(255,255,255,.92)
PILL_BORDER = (229, 217, 204)    # #E5D9CC
PILL_COLOR = (87, 75, 64)        # #574B40
CARD_BG = (255, 255, 255, 255)
CARD_BORDER = (231, 218, 206, 191)   # rgba(231,218,206,.75)
CARD_SHADOW = (61, 40, 20)           # rgba(61,40,20,.08)
TAG_BG = (255, 241, 230)             # #FFF1E6
TAG_COLOR = (194, 65, 12)            # #C2410C
TAG_G_BG = (219, 237, 219)           # #DBEDDB
TAG_G_COLOR = (46, 100, 58)           # #2E643A
MCT_COLOR = (55, 53, 47)             # #37352F
MCS_COLOR = (120, 119, 116)          # #787774
SIG_COLOR = (61, 53, 46, 97)         # rgba(61,53,46,.38)

# ── 레이아웃 (1x px, 미리보기 px × K) ────────────────────────────────
PAD_X = 0.055 * W                    # padding: 0 5.5% 14px
PAD_BOTTOM = 14 * K
CONTENT_H = H - PAD_BOTTOM
CENTER_Y = CONTENT_H / 2.0
CONTENT_W = W - 2 * PAD_X
LEFT_W = 0.52 * CONTENT_W
LEFT_CX = PAD_X + LEFT_W / 2.0
RIGHT_W = 0.44 * CONTENT_W
RIGHT_X0 = W - PAD_X - RIGHT_W
RIGHT_CX = RIGHT_X0 + RIGHT_W / 2.0
ROT_DEG = 1.5                        # CSS rotate(-1.5deg) = 반시계 1.5° = PIL +1.5°

# 좌측 블록
LOGO_H = 33 * K                      # 73.9px
LOGO_MB = 11 * K                     # 24.6px
HL_SIZE = 22 * K                     # 49.3px
HL_LH = 1.24
HL_TRACK = -0.03                     # em
PILLS_MT = 11 * K                    # 24.6px
PILL_GAP = 3 * K                     # 6.7px
PILL_SIZE = 8 * K                    # 17.9px
PILL_PAD_Y = 3 * K                   # 6.7px
PILL_PAD_X = 5.5 * K                 # 12.3px
PILL_BW = 1 * K                      # 2.24px
PILL_TRACK = -0.02                   # em

# 우측 카드
CARD_GAP = 7 * K                     # 15.7px
CARD_PAD_Y = 8 * K                   # 17.9px
CARD_PAD_X = 10 * K                  # 22.4px
CARD_RADIUS = 10 * K                 # 22.4px
CARD_BW = 1 * K                      # 2.24px
SHADOW_Y = 8 * K                     # 17.9px
SHADOW_BLUR = 20 * K                 # 44.8px (CSS blur) → sigma = blur/2
SHADOW_ALPHA = 0.08
CARD2_SHIFT = 7 * K                  # 15.7px
CARD2_OPACITY = 0.94
TAG_SIZE = 8 * K                     # 17.9px
TAG_PAD_Y = 1.5 * K                  # 3.4px
TAG_PAD_X = 5 * K                    # 11.2px
TAG_RADIUS = 4 * K                   # 9.0px
TAG_MB = 3 * K                       # 6.7px
MCT_SIZE = 10.8 * K                  # 24.2px
MCT_LH = 1.25
MCS_SIZE = 8.6 * K                   # 19.3px
MCS_MT = 2 * K                       # 4.5px

# 하단 서명
SIG_TEXT = "by peanut studio"
SIG_SIZE = 24.0                      # 1200×630 기준 22~24px
SIG_BOTTOM_PCT = 0.10                # bottom: 10% — 카톡 흰 공유 카드 하단 경계에 너무 붙지 않게 올림(2026-12-30 v9, 원민호님 지적)
SIG_TRACK = -0.025                   # em
SIG_WEIGHT = 300

# 메인 `/` 확정 카피 (1번)
MAIN_OG = {
    "label": "메인",
    "hl": "오늘의 <em>무료 기프티콘</em>,<br>로그인 없이 한 번에",
    "pills": ["무로그인", "3분 이내", "매일 검증"],
    "cards": [
        {"tag": "무로그인 · 오늘 마감", "green": False, "title": "커피 기프티콘 설문 이벤트", "sub": "약 1분 소요 · 네이버폼"},
        {"tag": "3분 이내", "green": True, "title": "공공기관 만족도 경품 조사", "sub": "모바일 상품권 · 추첨 100명"},
    ],
}


# ── 유틸 ──────────────────────────────────────────────────────────────
_font_cache: dict[tuple, ImageFont.FreeTypeFont] = {}


def _font(path: Path, size_1x: float, weight: int | None = None) -> ImageFont.FreeTypeFont:
    key = (str(path), round(size_1x * SS, 2), weight)
    if key not in _font_cache:
        f = ImageFont.truetype(str(path), int(round(size_1x * SS)))
        if weight is not None:
            f.set_variation_by_axes([weight])
        _font_cache[key] = f
    return _font_cache[key]


def _logo_path() -> Path:
    for p in LOGO_CANDIDATES:
        if p.exists():
            return p
    raise SystemExit("[오류] 피넛Pick 로고 PNG를 찾지 못했습니다.")


def _radial_bg() -> Image.Image:
    """radial-gradient(circle at 82% 48%, #FFF7ED 0%, #F7F6F3 62%) — farthest-corner circle."""
    w, h = W * SS, H * SS
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = 0.82 * w, 0.48 * h
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    farthest = max(
        np.hypot(0 - cx, 0 - cy), np.hypot(w - 1 - cx, 0 - cy),
        np.hypot(0 - cx, h - 1 - cy), np.hypot(w - 1 - cx, h - 1 - cy),
    )
    t = np.clip(d / (0.62 * farthest), 0.0, 1.0)[..., None]
    c0 = np.array(BG_IN, dtype=np.float32)
    c1 = np.array(BG_OUT, dtype=np.float32)
    rgb = np.clip(np.rint(c0 + (c1 - c0) * t), 0, 255).astype(np.uint8)
    img = Image.fromarray(rgb, "RGB").convert("RGBA")
    return img


def _parse_hl(hl: str) -> list[list[tuple[str, bool]]]:
    """'오늘의 <em>무료 기프티콘</em>,<br>로그인 없이 한 번에' → 줄별 [(텍스트, 강조여부), ...]."""
    lines: list[list[tuple[str, bool]]] = []
    for raw in hl.split("<br>"):
        runs: list[tuple[str, bool]] = []
        for part in re.split(r"(<em>.*?</em>)", raw):
            if not part:
                continue
            if part.startswith("<em>") and part.endswith("</em>"):
                runs.append((part[4:-5], True))
            else:
                runs.append((part, False))
        lines.append(runs)
    return lines


def _layout_line(runs: list[tuple[str, bool]], fnt: ImageFont.FreeTypeFont, tracking_2x: float):
    """한 줄의 (글자·강조여부, 글자폭) 목록과 전체 폭(2x px)."""
    chars = [(ch, em) for txt, em in runs for ch in txt]
    ws = [fnt.getlength(ch) for ch, _ in chars]
    total = sum(ws) + tracking_2x * max(0, len(chars) - 1)
    return chars, ws, total


def _ink_centered_baseline(fnt: ImageFont.FreeTypeFont, text: str, box_top: float, box_h: float) -> float:
    """anchor='ls'로 글자를 그릴 때 실제 잉크(font.getbbox)의 세로 중앙이 박스 정중앙에 오는 baseline.

    기존에는 폰트 metrics(asc+desc) 상자 기준으로 baseline을 잡았는데, Pretendard 한글 글리프의 실제 잉크
    (getbbox)가 metrics 상자 위쪽에 치우쳐 있어 알약 글자가 정중앙보다 위로 떠 보였다(2026-12-30 원민호님 지적).
    getbbox(text) 기본 anchor('la' = ascender 꼭대기) 기준 잉크 중심을 박스 중앙에 맞춘다.
    """
    asc = fnt.getmetrics()[0]
    bb = fnt.getbbox(text)
    return box_top + box_h / 2.0 + asc - (bb[1] + bb[3]) / 2.0


def _draw_chars(draw: ImageDraw.ImageDraw, x: float, baseline: float, chars, ws, fnt,
                tracking_2x: float, fill: tuple, em_fill: tuple | None = None) -> None:
    for (ch, em), w in zip(chars, ws):
        color = em_fill if (em and em_fill is not None) else fill
        draw.text((x, baseline), ch, font=fnt, fill=color, anchor="ls")
        x += w + tracking_2x


def _composite_at(base: Image.Image, layer: Image.Image, x: float, y: float) -> None:
    """layer를 base의 (x, y)(2x px)에 alpha 합성 — 음수 좌표는 잘라서 맞춘다."""
    ix, iy = int(round(x)), int(round(y))
    sx = max(0, -ix)
    sy = max(0, -iy)
    dx = max(0, ix)
    dy = max(0, iy)
    cw = min(layer.width - sx, base.width - dx)
    ch = min(layer.height - sy, base.height - dy)
    if cw <= 0 or ch <= 0:
        return
    base.alpha_composite(layer.crop((sx, sy, sx + cw, sy + ch)), (dx, dy))


# ── 좌측 블록: 로고 · 헤드라인 · 알약 ─────────────────────────────────
def _measure_left(data: dict) -> dict:
    """좌측 블록 각 요소의 2x px 크기 — 세로 중앙 정렬용."""
    logo_1x = Image.open(_logo_path()).convert("RGBA")
    lh_2x = LOGO_H * SS
    lw_2x = lh_2x * logo_1x.width / logo_1x.height

    f_hl = _font(FONT_XB, HL_SIZE)
    hl_lines = _parse_hl(data["hl"])
    hl_asc, hl_desc = f_hl.getmetrics()
    hl_L = HL_LH * HL_SIZE * SS
    hl_h = hl_L * len(hl_lines)
    hl_tr = HL_SIZE * HL_TRACK * SS
    hl_widths = [_layout_line(runs, f_hl, hl_tr) for runs in hl_lines]

    f_pill = _font(FONT_SB, PILL_SIZE)
    p_asc, p_desc = f_pill.getmetrics()
    p_track = PILL_SIZE * PILL_TRACK * SS
    pill_h = PILL_SIZE * SS + 2 * PILL_PAD_Y * SS + 2 * PILL_BW * SS
    pills = []
    for text in data["pills"]:
        chars, ws, tw = _layout_line([(text, False)], f_pill, p_track)
        pills.append({"chars": chars, "ws": ws, "tw": tw,
                      "w": tw + 2 * PILL_PAD_X * SS + 2 * PILL_BW * SS,
                      "text": text})
    pills_w = sum(p["w"] for p in pills) + PILL_GAP * SS * (len(pills) - 1)
    pills_h = pill_h

    total_h = lh_2x + LOGO_MB * SS + hl_h + PILLS_MT * SS + pills_h
    return {
        "logo": logo_1x, "lw": lw_2x, "lh": lh_2x,
        "f_hl": f_hl, "hl_lines": hl_lines, "hl_widths": hl_widths,
        "hl_asc": hl_asc, "hl_desc": hl_desc, "hl_L": hl_L, "hl_h": hl_h, "hl_tr": hl_tr,
        "f_pill": f_pill, "p_asc": p_asc, "p_desc": p_desc, "p_track": p_track,
        "pills": pills, "pill_h": pill_h, "pills_w": pills_w,
        "total_h": total_h,
    }


def _draw_left(base: Image.Image, m: dict) -> list[str]:
    warnings = []
    top = CENTER_Y * SS - m["total_h"] / 2.0

    # 1) 로고 (mix-blend-mode: darken — 검정 RGBA라 일반 alpha 합성과 동일)
    logo = m["logo"].resize((int(round(m["lw"])), int(round(m["lh"]))), Image.Resampling.LANCZOS)
    _composite_at(base, logo, LEFT_CX * SS - m["lw"] / 2.0, top)
    y = top + m["lh"] + LOGO_MB * SS

    # 2) 헤드라인 (줄별 중앙 정렬 · <em> 오렌지)
    layer = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    hl_cx = LEFT_CX * SS
    for runs, (chars, ws, tw) in zip(m["hl_lines"], m["hl_widths"]):
        if tw > LEFT_W * SS + 1:
            warnings.append(f"헤드라인 줄이 좌측 블록({LEFT_W:.1f}px)보다 넓습니다: {tw / SS:.1f}px — {''.join(c for c, _ in chars)!r}")
        baseline = y + (m["hl_L"] - (m["hl_asc"] + m["hl_desc"])) / 2.0 + m["hl_asc"]
        _draw_chars(d, hl_cx - tw / 2.0, baseline, chars, ws, m["f_hl"], m["hl_tr"], HL_COLOR, EM_COLOR)
        y += m["hl_L"]
    base.alpha_composite(layer)

    # 3) 알약 (gap 3px 쫀쫀 · 중앙 정렬)
    y += PILLS_MT * SS
    layer = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x = hl_cx - m["pills_w"] / 2.0
    ph = m["pill_h"]
    radius = ph / 2.0
    for p in m["pills"]:
        box = (x, y, x + p["w"], y + ph)
        d.rounded_rectangle(box, radius=radius, fill=PILL_BG)
        bw = max(1, int(round(PILL_BW * SS)))
        d.rounded_rectangle(box, radius=radius, outline=PILL_BORDER + (255,), width=bw)
        baseline = _ink_centered_baseline(m["f_pill"], p["text"], y, ph)
        tx = x + PILL_BW * SS + PILL_PAD_X * SS
        _draw_chars(d, tx, baseline, p["chars"], p["ws"], m["f_pill"], m["p_track"], PILL_COLOR + (255,))
        x += p["w"] + PILL_GAP * SS
    base.alpha_composite(layer)
    return warnings


# ── 우측 카드 2장 ────────────────────────────────────────────────────
def _card_metrics(card: dict) -> dict:
    f_tag = _font(FONT_XB, TAG_SIZE)
    tag_asc, tag_desc = f_tag.getmetrics()
    tag_L = tag_asc + tag_desc
    tag_chars, tag_ws, tag_tw = _layout_line([(card["tag"], False)], f_tag, 0.0)
    tag_w = tag_tw + 2 * TAG_PAD_X * SS
    tag_h = tag_L + 2 * TAG_PAD_Y * SS

    f_t = _font(FONT_XB, MCT_SIZE)
    t_asc, t_desc = f_t.getmetrics()
    t_L = MCT_LH * MCT_SIZE * SS
    t_chars, t_ws, t_w = _layout_line([(card["title"], False)], f_t, 0.0)

    f_s = _font(FONT_RG, MCS_SIZE)
    s_asc, s_desc = f_s.getmetrics()
    s_L = s_asc + s_desc
    s_chars, s_ws, s_w = _layout_line([(card["sub"], False)], f_s, 0.0)

    content_w = RIGHT_W * SS - 2 * CARD_PAD_X * SS - 2 * CARD_BW * SS
    inner_h = tag_h + TAG_MB * SS + t_L + MCS_MT * SS + s_L
    card_h = inner_h + 2 * CARD_PAD_Y * SS + 2 * CARD_BW * SS
    return {
        "f_tag": f_tag, "tag_asc": tag_asc, "tag_desc": tag_desc, "tag_L": tag_L,
        "tag_chars": tag_chars, "tag_ws": tag_ws, "tag_w": tag_w, "tag_h": tag_h,
        "f_t": f_t, "t_asc": t_asc, "t_desc": t_desc, "t_L": t_L,
        "t_chars": t_chars, "t_ws": t_ws, "t_w": t_w,
        "f_s": f_s, "s_asc": s_asc, "s_desc": s_desc, "s_L": s_L,
        "s_chars": s_chars, "s_ws": s_ws, "s_w": s_w,
        "content_w": content_w, "card_h": card_h,
    }


def _draw_card(layer_w: int, layer_h: int, x: float, y: float, card: dict, m: dict) -> Image.Image:
    """카드 1장(그림자 + 본체 + 텍스트)을 layer 크기의 별도 RGBA 레이어에 그린다. (좌표 2x px)"""
    w = RIGHT_W * SS
    h = m["card_h"]
    radius = CARD_RADIUS * SS

    # 1) 그림자 — box-shadow 0 8px 20px rgba(61,40,20,.08)
    sh = Image.new("RGBA", (layer_w, layer_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle((x, y + SHADOW_Y * SS, x + w, y + SHADOW_Y * SS + h), radius=radius,
                         fill=CARD_SHADOW + (int(round(255 * SHADOW_ALPHA)),))
    sigma = (SHADOW_BLUR / 2.0) * SS
    sh = sh.filter(ImageFilter.GaussianBlur(sigma))

    # 2) 본체 + 텍스트
    card_layer = Image.new("RGBA", (layer_w, layer_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(card_layer)
    box = (x, y, x + w, y + h)
    bw = max(1, int(round(CARD_BW * SS)))
    d.rounded_rectangle(box, radius=radius, fill=CARD_BG)
    d.rounded_rectangle(box, radius=radius, outline=CARD_BORDER, width=bw)

    # mc-tag (inline-block · 왼쪽 정렬)
    tx = x + CARD_BW * SS + CARD_PAD_X * SS
    ty = y + CARD_BW * SS + CARD_PAD_Y * SS
    tag_bg = TAG_G_BG if card["green"] else TAG_BG
    tag_col = TAG_G_COLOR if card["green"] else TAG_COLOR
    d.rounded_rectangle((tx, ty, tx + m["tag_w"], ty + m["tag_h"]), radius=TAG_RADIUS * SS, fill=tag_bg + (255,))
    tag_baseline = _ink_centered_baseline(m["f_tag"], card["tag"], ty, m["tag_h"])
    _draw_chars(d, tx + TAG_PAD_X * SS, tag_baseline, m["tag_chars"], m["tag_ws"], m["f_tag"], 0.0, tag_col + (255,))

    # mc-t
    ty2 = ty + m["tag_h"] + TAG_MB * SS
    t_baseline = ty2 + (m["t_L"] - (m["t_asc"] + m["t_desc"])) / 2.0 + m["t_asc"]
    _draw_chars(d, tx, t_baseline, m["t_chars"], m["t_ws"], m["f_t"], 0.0, MCT_COLOR + (255,))

    # mc-s
    sy2 = ty2 + m["t_L"] + MCS_MT * SS
    s_baseline = sy2 + (m["s_L"] - (m["s_asc"] + m["s_desc"])) / 2.0 + m["s_asc"]
    _draw_chars(d, tx, s_baseline, m["s_chars"], m["s_ws"], m["f_s"], 0.0, MCS_COLOR + (255,))

    out = Image.new("RGBA", (layer_w, layer_h), (0, 0, 0, 0))
    out.alpha_composite(sh)
    out.alpha_composite(card_layer)
    return out


def _draw_right(base: Image.Image, data: dict) -> list[str]:
    warnings = []
    cards = [_card_metrics(c) for c in data["cards"]]
    for c, cm in zip(data["cards"], cards):
        if cm["t_w"] > cm["content_w"]:
            warnings.append(f"카드 제목이 넘칩니다: {cm['t_w'] / SS:.1f} > {cm['content_w'] / SS:.1f}px — {c['title']!r}")
        if cm["s_w"] > cm["content_w"]:
            warnings.append(f"카드 설명이 넘칩니다: {cm['s_w'] / SS:.1f} > {cm['content_w'] / SS:.1f}px — {c['sub']!r}")
        if cm["tag_w"] > cm["content_w"]:
            warnings.append(f"카드 태그가 넘칩니다: {cm['tag_w'] / SS:.1f} > {cm['content_w'] / SS:.1f}px — {c['tag']!r}")

    total_h = sum(c["card_h"] for c in cards) + CARD_GAP * SS * (len(cards) - 1)
    margin = int(round(40 * SS))  # 회전 여유
    lw = int(round(RIGHT_W * SS)) + 2 * margin + int(round(CARD2_SHIFT * SS))
    lh = int(round(total_h)) + 2 * margin

    block = Image.new("RGBA", (lw, lh), (0, 0, 0, 0))
    y = float(margin)
    for i, (card, cm) in enumerate(zip(data["cards"], cards)):
        x = float(margin + (CARD2_SHIFT * SS if i == 1 else 0))
        cl = _draw_card(lw, lh, x, y, card, cm)
        if i == 1:
            # opacity: .94 — 요소 전체(그림자 포함)에 적용
            r, g, b, a = cl.split()
            a = a.point(lambda v: int(round(v * CARD2_OPACITY)))
            cl = Image.merge("RGBA", (r, g, b, a))
        block.alpha_composite(cl)
        y += cm["card_h"] + CARD_GAP * SS

    # 부모 rotate(-1.5deg): 요소 중심 기준 회전
    cx, cy = lw / 2.0, lh / 2.0
    block = block.rotate(ROT_DEG, resample=Image.Resampling.BICUBIC, center=(cx, cy))

    _composite_at(base, block, RIGHT_CX * SS - cx, CENTER_Y * SS - cy)
    return warnings


# ── 하단 서명 ─────────────────────────────────────────────────────────
def _draw_signature(base: Image.Image) -> None:
    f = _font(FONT_PJS, SIG_SIZE, weight=SIG_WEIGHT)
    asc, desc = f.getmetrics()
    tracking = SIG_SIZE * SIG_TRACK * SS
    chars, ws, tw = _layout_line([(SIG_TEXT, False)], f, tracking)
    L = SIG_SIZE * SS  # line-height: 1
    top = (H - SIG_BOTTOM_PCT * H) * SS - L   # bottom: 5%
    baseline = top + (L - (asc + desc)) / 2.0 + asc
    layer = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    _draw_chars(d, W * SS / 2.0 - tw / 2.0, baseline, chars, ws, f, tracking, SIG_COLOR)
    base.alpha_composite(layer)


# ── 렌더 ──────────────────────────────────────────────────────────────
def render(data: dict, out_path: Path) -> Path:
    base = _radial_bg()
    lm = _measure_left(data)
    warnings = []
    warnings += _draw_left(base, lm)
    warnings += _draw_right(base, data)
    _draw_signature(base)
    for wmsg in warnings:
        print(f"[make_og 경고] {data.get('label', '')}: {wmsg}")
    out_img = base.convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_img.save(out_path, "PNG", optimize=True)
    print(f"[make_og v9] {data.get('label', ''):<9s} → {out_path} ({out_path.stat().st_size:,}B)")
    return out_path


def make(out_path: Path) -> Path:
    return render(MAIN_OG, out_path)


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick OG 이미지 v9 (1200×630 · 메인 /) 렌더링")
    ap.add_argument("--out", default=str(ROOT / "og-image.png"))
    args = ap.parse_args()
    make(Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
