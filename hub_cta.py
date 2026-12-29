#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""허브 페이지 하단 공용 부품 — 2026-12-28 원민호님 확정.

1) 하단 CTA 배너 문구 4종 루프
   - 정적 HTML에는 기본값(1번 문구)을 넣어 두고(크롤러·JS 없는 환경용),
     페이지 로드 시 작은 인라인 스크립트가 4종 중 하나를 Math.random으로 골라
     문구(.cta-text)·버튼(.cta-btn)·버튼 링크를 바꿔치기한다.
     버튼 링크는 문구에 맞는 랜딩(`/giftcard/`·`/deadline/`·`/hot/`·`/no-login/`)에
     기존 추적 파라미터 `?ref=허브`를 붙인다.
   - 디자인(흰 카드 + 주황 버튼)·DOM 구조는 기존 그대로.

2) 허브 페이지 하단 '다른 것도 구경해 보세요' 블록
   - 상세 페이지(/e/{id}/)의 '이런 것도 구경해 보세요' hub-loop(32122af)와 같은 디자인·구조·이름·설명.
   - 정적 기본값은 허브 8곳 순환 순서의 다음 허브. 페이지 로드 시 자기 자신을 뺀 7곳 중
     하나를 Math.random으로 골라 링크(href)·이름·설명·aria-label을 바꿔치기한다.
   - 날짜/경로 해시로 배분하는 로직은 쓰지 않는다(사용자 지시 2026-12-28 00:16).
"""

from __future__ import annotations

import json

# (문구, 버튼, 목적지 경로) 4종 — 디자인 A(흰 카드 + 주황 버튼) 그대로, CSS 변경 없음
# 링크는 문구에 맞는 랜딩으로 보내고, 추적 파라미터 `?ref=허브`는 그대로 유지한다.
CTA_VARIANTS = (
    ("🎁 무료 기프티콘도 챙겨가세요", "기프티콘 이벤트 보러 가기 →", "/giftcard/"),
    ("⏰ 오늘 마감인 이벤트도 있어요", "오늘 마감 이벤트 보러 가기 →", "/deadline/"),
    ("🆕 오늘 새로 올라온 이벤트", "기프티콘 이벤트 보러 가기 →", "/hot/"),
    ("🔓 로그인 없이 되는 이벤트 모음", "무로그인 이벤트 보러 가기 →", "/no-login/"),
)
DEFAULT_CTA_INDEX = 0


def cta_html(ref: str) -> str:
    """하단 CTA 배너 정적 기본값 — 페이지 로드 시 banner_loop_script가 4종 중 무작위로 바꾼다."""
    text, button, path = CTA_VARIANTS[DEFAULT_CTA_INDEX]
    return (
        '<section class="cta" aria-label="피넛pick 이벤트">'
        f'<p class="cta-text">{text}</p>'
        f'<a class="cta-btn" href="{path}?ref={ref}">{button}</a>'
        "</section>"
    )


# ── '다른 것도 구경해 보세요' (허브 8곳) ─────────────────────────────────────
# 상세 페이지 build_seo.py DETAIL_HUB_LOOP와 같은 slug·경로·이름·설명
HUB_LOOP = (
    ("issue", "/issue/", "실시간 이슈", "지금 많이 읽는 이슈 TOP 10"),
    ("trend", "/trend/", "실시간 검색어", "지금 많이 찾는 검색어 TOP 10"),
    ("cafe", "/cafe/", "오늘의 카페·빵집", "오늘의 카페·빵집 TOP 10"),
    ("food", "/food/", "오늘의 맛집", "오늘의 맛집 TOP 10"),
    ("saju", "/saju/", "오늘의 사주·궁합", "무료로 내 사주·궁합 보기"),
    ("lotto", "/lotto/", "사주로 보는 내 로또번호", "오늘의 행운 번호 뽑아 보기"),
    ("quiz", "/quiz/", "오늘의 퀴즈 정답", "오늘의 퀴즈 정답 맞혀 보기"),
    ("deal", "/deal/", "오늘의 특가·1+1", "오늘의 특가·1+1 모아 보기"),
)
HUB_LOOP_HEAD = "다른 것도 구경해 보세요"

# 상세 페이지 build_seo.py의 DETAIL_HUB_LOOP_CSS와 같은 규칙(같은 클래스·수치)
HUB_LOOP_CSS = """
  .hub-loop { display: flex; flex-direction: column; gap: 8px; }
  .hub-loop-head { padding: 0 2px; font-size: 13px; font-weight: 700; line-height: 1.45; color: var(--quiet); text-align: center; }
  .hub-loop-card { display: flex; align-items: center; gap: 10px; min-width: 0; padding: 13px 14px 13px 16px; background: #FFFFFF; border: 1px solid #E5E1DB; border-radius: 18px; color: var(--text); text-decoration: none; transition: border-color 140ms ease, transform 120ms ease-out; }
  .hub-loop-card:hover { border-color: #D6CFC5; }
  .hub-loop-card:active { transform: scale(.99); }
  .hub-loop-card:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }
  .hub-loop-main { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
  .hub-loop-name { font-size: 15.5px; font-weight: 800; line-height: 1.36; letter-spacing: -0.01em; color: var(--text); }
  .hub-loop-sub { font-size: 12.5px; line-height: 1.45; color: var(--quiet); }
  .hub-loop-arrow { flex: none; font-size: 24px; line-height: 1; color: #EA7842; }
  @media (prefers-reduced-motion: reduce) { .hub-loop-card { transition: none; } }
"""


def hub_loop_candidates(current_slug: str) -> list[tuple[str, str, str]]:
    """다른 허브 7곳 (경로, 이름, 설명) — 자기 자신 제외."""
    return [(path, name, sub) for slug, path, name, sub in HUB_LOOP if slug != current_slug]


def hub_loop_default(current_slug: str) -> tuple[str, str, str]:
    """정적 기본값 — 허브 8곳 순환 순서에서 바로 다음 허브(고정·해시 아님)."""
    idx = next(i for i, h in enumerate(HUB_LOOP) if h[0] == current_slug)
    _, path, name, sub = HUB_LOOP[(idx + 1) % len(HUB_LOOP)]
    return path, name, sub


def hub_loop_html(current_slug: str) -> str:
    """허브 하단 '다른 것도 구경해 보세요' 정적 기본값 — 상세 페이지 hub-loop와 같은 마크업(정적 링크 1개)."""
    path, name, sub = hub_loop_default(current_slug)
    return (
        f'<section class="hub-loop" aria-label="{HUB_LOOP_HEAD}">\n'
        f'  <p class="hub-loop-head">{HUB_LOOP_HEAD}</p>\n'
        f'  <a class="hub-loop-card" href="{path}" aria-label="{name} — {sub}">\n'
        '    <span class="hub-loop-main">\n'
        f'      <span class="hub-loop-name">{name}</span>\n'
        f'      <span class="hub-loop-sub">{sub}</span>\n'
        '    </span>\n'
        '    <span class="hub-loop-arrow" aria-hidden="true">›</span>\n'
        '  </a>\n'
        '</section>'
    )


def banner_loop_script(current_slug: str | None = None) -> str:
    """페이지 로드 시 CTA 문구 4종·'다른 것도 구경해 보세요' 1곳을 무작위로 바꿔치기하는 인라인 스크립트.

    - 하단 CTA 배너: 4종(문구+버튼+목적지) 중 하나로 교체 — 버튼 링크는 문구에 맞는 랜딩으로
      바꾸면서 기존 `?ref=허브` 쿼리는 그대로 붙인다.
    - 허브 페이지(current_slug 있음): '다른 것도 구경해 보세요' 카드를 자기 자신을 뺀 7곳 중
      하나로 교체(href·이름·설명·aria-label). 카드가 없는 상세 페이지에서는 건너뛴다.
    외부 파일 없음 · Math.random 사용(암호학적 무작위 불필요) · 정적 기본값은 그대로 남는다.
    """
    cta_js = json.dumps([list(v) for v in CTA_VARIANTS], ensure_ascii=False).replace("</", "<\\/")
    hubs_js = (
        json.dumps([list(h) for h in hub_loop_candidates(current_slug)], ensure_ascii=False).replace("</", "<\\/")
        if current_slug
        else "[]"
    )
    return (
        "<script>\n"
        "(function(){\n"
        f"  var CTA={cta_js};\n"
        f"  var HUBS={hubs_js};\n"
        "  try{\n"
        "    var c=CTA[Math.floor(Math.random()*CTA.length)];\n"
        "    var ct=document.querySelector('.cta .cta-text'), cb=document.querySelector('.cta .cta-btn');\n"
        "    if(c&&ct&&cb){\n"
        "      ct.textContent=c[0];\n"
        "      cb.textContent=c[1];\n"
        "      var cur=cb.getAttribute('href')||'', q=cur.indexOf('?');\n"
        "      cb.setAttribute('href', c[2]+(q>=0?cur.slice(q):''));\n"
        "    }\n"
        "  }catch(e){}\n"
        "  try{\n"
        "    if(HUBS.length){\n"
        "      var h=HUBS[Math.floor(Math.random()*HUBS.length)];\n"
        "      var a=document.querySelector('.hub-loop .hub-loop-card');\n"
        "      if(a&&h){\n"
        "        a.setAttribute('href',h[0]);\n"
        "        a.setAttribute('aria-label',h[1]+' — '+h[2]);\n"
        "        var n=a.querySelector('.hub-loop-name'), s=a.querySelector('.hub-loop-sub');\n"
        "        if(n){n.textContent=h[1];}\n"
        "        if(s){s.textContent=h[2];}\n"
        "      }\n"
        "    }\n"
        "  }catch(e){}\n"
        "})();\n"
        "</script>"
    )
