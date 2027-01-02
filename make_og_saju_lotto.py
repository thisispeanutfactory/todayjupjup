#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""/saju/ · /lotto/ 전용 OG 이미지(1200×630) 생성 스크립트

  python3 today-jupjup/make_og_saju_lotto.py

왼쪽 열(Peanut Pick 로고·2줄 헤드라인·서브타이틀·주소·Peanut Studio 워터마크)은
og_render.render_og를 그대로 쓰고, 오른쪽 영역만 페이지별 일러스트(right 콜백)로 그린다.
  - today-jupjup/og-saju.png  : 만세력 4기둥 · 오행 분포 막대 · 궁합 점수 카드
  - today-jupjup/og-lotto.png : 사주 오행으로 뽑은 로또 공 6개 + 보너스 · 다른 조합 뽑기 버튼
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

import og_render as O

S = O._S
FP = O._font_path()

# saju/index.html · lotto/index.html의 오행 색 (--wood --fire --earth --metal --water)
ELEM_COLORS = ("#1E8E4E", "#D9382A", "#9A6218", "#5B6472", "#2B6CB0")  # 목 화 토 금 수
ELEM_NAMES = ("목", "화", "토", "금", "수")
# lotto/index.html의 ball.r1~r5 배경색·글자색 (끝자리 오행 1·2 목 3·4 화 5·6 토 7·8 금 9·0 수)
BALL_COLORS = {
    1: ("#FBC400", "#463300"),  # 1~10
    2: ("#69C8F2", "#FFFFFF"),  # 11~20
    3: ("#FF7272", "#FFFFFF"),  # 21~30
    4: ("#9C9C9C", "#FFFFFF"),  # 31~40
    5: ("#B0D840", "#2C3A08"),  # 41~45
}
BALL_ELEM = {1: 0, 2: 0, 3: 1, 4: 1, 5: 2, 6: 2, 7: 3, 8: 3, 9: 4, 0: 4}
CTA_ORANGE = "#8A5325"  # 사주·로또 페이지 메인 버튼 테라코타 오렌지


def _ball_range(n: int) -> int:
    if n <= 10:
        return 1
    if n <= 20:
        return 2
    if n <= 30:
        return 3
    if n <= 40:
        return 4
    return 5


def _shade(hex_color: str, factor: float) -> str:
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    return f"#{min(255, int(r * factor)):02X}{min(255, int(g * factor)):02X}{min(255, int(b * factor)):02X}"


def _card(w: float, h: float, radius: float = 26) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    card = Image.new("RGBA", (S(w), S(h)), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle([0, 0, S(w) - 1, S(h) - 1], radius=S(radius), fill="#FFFFFF", outline=O.CARD_LINE, width=S(1))
    return card, cd


def _badge(cd, x: float, y: float, text: str, *, bg: str, fg: str, size: float = 17, h: float = 30) -> float:
    """og_render._card의 배지와 같은 모양. 1x 기준 배지 폭을 돌려준다."""
    f = O._font(FP, size)
    bw = O._text_w(cd, text, f) + S(22)
    cd.rounded_rectangle([S(x), S(y), S(x) + round(bw), S(y + h)], radius=S(14), fill=bg)
    cd.text((S(x) + round(bw) / 2, S(y + h / 2)), text, font=f, fill=fg, anchor="mm", stroke_width=S(0.5), stroke_fill=fg)
    return bw / S(1)


def _header(cd, badge: str, tag: str, *, bg: str, fg: str) -> None:
    bw = _badge(cd, 22, 20, badge, bg=bg, fg=fg)
    cd.text((S(22 + bw + 12), S(35)), tag, font=O._font(FP, 17), fill=O.MUTED, anchor="lm")


def _dots(cd, x0: float, x1: float, y: float, *, color: str = "#E6D9CB", w: float = 6, gap: float = 5, h: float = 2) -> None:
    x = x0
    while x + w <= x1:
        cd.rounded_rectangle([S(x), S(y), S(x + w), S(y + h)], radius=S(h / 2), fill=color)
        x += w + gap


def _draw_saju(img: Image.Image) -> None:
    # ── 카드 1: 만세력 4기둥 + 오행 분포 막대 ──
    cw, ch = 390, 262
    card, cd = _card(cw, ch)
    _header(cd, "만세력", "생년월일시 사주 4기둥", bg="#FCEBE0", fg="#C2551F")

    pillars = (("년", "甲", "子"), ("월", "丙", "寅"), ("일", "戊", "戌"), ("시", "庚", "申"))
    px0, pw, gap, py, ph = 22, 78, 10, 62, 102
    f_lbl, f_han = O._font(FP, 13), O._font(FP, 30)
    for i, (lbl, a, b) in enumerate(pillars):
        x = px0 + i * (pw + gap)
        cd.rounded_rectangle([S(x), S(py), S(x + pw), S(py + ph)], radius=S(14), fill="#FAF4EE", outline="#EFE3D6", width=S(1))
        cd.text((S(x + pw / 2), S(py + 17)), lbl, font=f_lbl, fill=O.MUTED, anchor="mm")
        cd.text((S(x + pw / 2), S(py + 46)), a, font=f_han, fill=O.INK, anchor="mm", stroke_width=S(0.8), stroke_fill=O.INK)
        cd.text((S(x + pw / 2), S(py + 79)), b, font=f_han, fill=O.INK, anchor="mm", stroke_width=S(0.8), stroke_fill=O.INK)

    # 오행 분포 — 5색 막대 (목 화 토 금 수)
    f_sec, f_pct, f_el = O._font(FP, 15), O._font(FP, 13), O._font(FP, 15)
    O._draw_bold(cd, (S(22), S(180)), "오행 분포", f_sec, O.DARK_MUTED, sw=0.5)
    values = (32, 25, 19, 14, 10)
    top = max(values)
    for i, v in enumerate(values):
        x = 22 + i * 70
        O._draw_bold(cd, (S(x), S(206)), ELEM_NAMES[i], f_el, ELEM_COLORS[i], sw=0.5)
        pct = f"{v}%"
        cd.text((S(x + 62), S(209)), pct, font=f_pct, fill=O.MUTED, anchor="ra")
        cd.rounded_rectangle([S(x), S(228), S(x + 62), S(238)], radius=S(5), fill="#F1E7DC")
        cd.rounded_rectangle([S(x), S(228), S(x + 62 * v / top), S(238)], radius=S(5), fill=ELEM_COLORS[i])
    O._add_shadow(img, card, (734, 88))

    # ── 카드 2: 궁합 점수 ──
    cw2, ch2 = 390, 150
    card2, cd2 = _card(cw2, ch2)
    _header(cd2, "궁합", "두 사람 오행 상생·보완", bg="#E8ECFF", fg="#4353C6")
    f_score, f_note = O._font(FP, 44), O._font(FP, 15)
    O._draw_bold(cd2, (S(22), S(58)), "92점", f_score, O.INK, sw=1.2)
    cd2.text((S(368), S(80)), "오늘의 궁합 점수 · 50~98점", font=f_note, fill=O.MUTED, anchor="ra")
    cd2.rounded_rectangle([S(22), S(120), S(368), S(130)], radius=S(5), fill="#F1E7DC")
    fill_x = 22 + 346 * (92 - 50) / (98 - 50)
    cd2.rounded_rectangle([S(22), S(120), S(fill_x), S(130)], radius=S(5), fill=O.ORANGE)
    O._add_shadow(img, card2, (712, 368))


def _draw_ball(cd, x: float, y: float, d: float, n: int) -> None:
    col, tcol = BALL_COLORS[_ball_range(n)]
    cd.ellipse([S(x), S(y + 3), S(x + d), S(y + d + 3)], fill=_shade(col, 0.82))
    cd.ellipse([S(x), S(y), S(x + d), S(y + d)], fill=col)
    f = O._font(FP, d * 0.42)
    cd.text((S(x + d / 2), S(y + d / 2 - 1)), f"{n:02d}", font=f, fill=tcol, anchor="mm", stroke_width=S(0.6), stroke_fill=tcol)
    f_el = O._font(FP, 15)
    cd.text((S(x + d / 2), S(y + d + 17)), ELEM_NAMES[BALL_ELEM[n % 10]], font=f_el, fill=ELEM_COLORS[BALL_ELEM[n % 10]], anchor="mm", stroke_width=S(0.4), stroke_fill=ELEM_COLORS[BALL_ELEM[n % 10]])


def _draw_lotto(img: Image.Image) -> None:
    main = (3, 11, 16, 29, 38, 44)
    bonus = 7
    cw, ch = 390, 300
    card, cd = _card(cw, ch)
    _header(cd, "오행 맞춤", "6개 + 보너스", bg="#FCEBE0", fg="#C2551F")

    d, gap = 46, 8
    x0 = 22 + (342 - (6 * d + 5 * gap)) / 2
    for i, n in enumerate(main):
        _draw_ball(cd, x0 + i * (d + gap), 64, d, n)

    _dots(cd, 22, 368, 152)

    block_w = 26 + 14 + d
    bx = 22 + (342 - block_w) / 2
    cd.text((S(bx + 13), S(170 + d / 2 - 1)), "+", font=O._font(FP, 24), fill=O.MUTED, anchor="mm", stroke_width=S(0.6), stroke_fill=O.MUTED)
    _draw_ball(cd, bx + 40, 170, d, bonus)

    cd.text((S(195), S(266)), "같은 날 같은 입력이면 같은 번호", font=O._font(FP, 15), fill=O.MUTED, anchor="mm")
    O._add_shadow(img, card, (734, 100))

    # ── 다른 조합 뽑기 버튼(테라코타 오렌지) ──
    pw, ph = 390, 60
    pill = Image.new("RGBA", (S(pw), S(ph)), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pill)
    pd.rounded_rectangle([0, 0, S(pw) - 1, S(ph) - 1], radius=S(ph / 2), fill=CTA_ORANGE)
    pd.text((S(pw / 2), S(ph / 2 - 1)), "다른 조합 뽑기", font=O._font(FP, 21), fill="#FFFFFF", anchor="mm", stroke_width=S(0.6), stroke_fill="#FFFFFF")
    O._add_shadow(img, pill, (734, 424))


def main() -> int:
    saju_out = O.render_og(
        O.ROOT / "og-saju.png",
        line1="생년월일시로 보는",
        line2="오늘의 사주 · 궁합",
        subs=["생년월일시 만세력 · 오행 분포 · 궁합 점수", "서버 저장 0 · 브라우저에서 바로 계산"],
        url="peanutpick.com/saju",
        right=_draw_saju,
    )
    lotto_out = O.render_og(
        O.ROOT / "og-lotto.png",
        line1="오늘의 행운 번호",
        line2="사주로 보는 내 로또번호",
        subs=["오행 맞춤 6개+보너스 · 다른 조합 뽑기"],
        url="peanutpick.com/lotto",
        right=_draw_lotto,
    )
    for p in (saju_out, lotto_out):
        print(f"[make_og_saju_lotto] {p} ({p.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
