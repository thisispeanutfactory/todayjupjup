#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick — 「오늘의 특가 · 1+1 TOP 10」 정적 페이지 빌드 스크립트

`deal.json`(오늘 기준 진행 중인 편의점 1+1 · 카페 할인 · 배달 쿠폰 · 마트/생필품 핫딜 10개)을
읽어 아래 정적 SSR HTML을 생성합니다. JavaScript 없이도 검색엔진·AI 봇이 전체 내용을 읽을 수 있습니다.

  - deal/index.html          : 목록 페이지 (카테고리 배지 · 혜택명 · 가격·할인율 칩 · 기간 1열 카드)
  - deal/{slug}/index.html   : 혜택별 상세 페이지 10개 (핵심 요약 → 혜택/가격 → 이용 조건·기간 → 매거진 톤 설명)
  - deal_archive.json        : 90일 아카이브(hub_archive.py 연동) — 지난 회차 상세는 유지, 90일 초과분만 삭제
  - og-deal.png              : 목록·상세 공용 OG 이미지 (1200x630, 메인 og-image.png DNA, TOP 3 요약 카드)

사용 예:
  python3 today-jupjup/build_deal.py
  python3 today-jupjup/build_deal.py --check   # 생성 없이 검증만
"""

from __future__ import annotations

import argparse
import html
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

import hub_archive
import hub_cta

ROOT = Path(__file__).resolve().parent
SITE = "https://peanutpick.com"
DEAL_PATH = "/deal/"
DEAL_URL = SITE + DEAL_PATH
DEAL_JSON = ROOT / "deal.json"
DEAL_DIR = ROOT / "deal"

LIST_TITLE = "오늘의 특가 · 1+1 TOP 10"
LIST_H1 = "오늘의 특가 · 1+1"
LIST_SUB = "지금 챙기기 좋은 알짜 할인·핫딜 10선"
# <title>·og:title·twitter:title — 네이버 검색 잘림 방지로 40자 이내(날짜 미포함, 날짜는 description·JSON-LD에).
LIST_SEO_TITLE = "오늘의 특가·편의점 1+1·카페 반값·배달 할인 | 피넛Pick"
# 히어로(기준일) 아래·첫 카드 위 가벼운 한 줄 링크 — 무료 기프티콘 이벤트 랜딩으로 이동.
TOP_EVENT_LINK_HTML = '<a class="top-link" href="/giftcard/">무료 기프티콘 이벤트 보기 →</a>'
HUB_LABEL = "오늘의 특가·1+1"

OG_IMAGE_BASE = SITE + "/og/deal.png"
OG_IMAGE_ALT = "오늘의 특가 · 1+1 TOP 10 · 피넛Pick"
ORG_ID = SITE + "/#organization"
SITE_ID = SITE + "/#website"
RSS_URL = SITE + "/rss.xml"
RSS_LINK_TAG = f'<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">'

MAX_META_DESC = 80
# 목록(/) meta description만 2027-01-02 지시로 95~115자 롱 문구(상세는 기존 ≤80자 유지)
LIST_META_DESC_MIN = 95
LIST_META_DESC_MAX = 115
MAX_TITLE_LEN = 40
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

CATEGORIES = ("편의점", "카페", "배달", "생필품", "마트")
CAT_CLASS = {
    "편의점": "cat-cvs",
    "카페": "cat-cafe",
    "배달": "cat-delivery",
    "생필품": "cat-life",
    "마트": "cat-mart",
}
REQUIRED_ITEM_KEYS = (
    "rank", "slug", "name", "category", "summary", "chip", "price", "period", "period_full",
    "benefit", "condition", "where", "story", "tip", "meta_tail", "source_name",
    "source_date", "source_url", "verified",
)
BANNED_WORDS = ("대박", "핫한", "인기 폭발", "역대급", "ㅋㅋ")
SOURCE_MAX_AGE_DAYS = 35

# hub_archive.py의 지난 회차 안내 바 문구에 이 허브의 이름을 등록한다.
# (공유 모듈 파일은 수정하지 않고, 이 빌드 프로세스 안에서만 라벨을 채운다.)
hub_archive.HUB_LABELS.setdefault("deal", HUB_LABEL)

# 목록 페이지 상단 날짜(#liveDate)를 브라우저에서 오늘 KST 날짜(YYYY.MM.DD)로 맞춘다.
# 자정(KST)을 지나 갱신 전이어도 화면에는 오늘 날짜가 뜬다. SEO용 <title>·<meta>·JSON-LD 날짜는 그대로 둔다.
KST_LIVE_DATE_SCRIPT = (
    "<script>(function(){var e=document.getElementById('liveDate');if(!e)return;"
    "function p(n){return (n<10?'0':'')+n;}"
    "function u(){var t=new Date(Date.now()+9*3600000);"
    "e.textContent=t.getUTCFullYear()+'.'+p(t.getUTCMonth()+1)+'.'+p(t.getUTCDate());}"
    "u();setInterval(u,60000);})();</script>"
)

SPRITE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true" style="position:absolute;width:0;height:0;overflow:hidden">
  <symbol id="glyph-check" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M5 12.5l4.5 4.5L19 7.5"/></symbol>
  <symbol id="glyph-share" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/><path d="M8 7l4-4 4 4"/><path d="M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7"/></g></symbol>
  <symbol id="glyph-link" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.07 0l2.83-2.83a5 5 0 0 0-7.07-7.07L11 4.93"/><path d="M14 11a5 5 0 0 0-7.07 0L4.1 13.83a5 5 0 0 0 7.07 7.07L13 19.07"/></g></symbol>
  <symbol id="glyph-download" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11"/><path d="M7.5 11.5 12 16l4.5-4.5"/><path d="M5 19h14"/></g></symbol>
  <symbol id="glyph-plus-square" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="4"/><path d="M12 8.5v7"/><path d="M8.5 12h7"/></g></symbol>
  <symbol id="glyph-more" viewBox="0 0 24 24"><g fill="currentColor"><circle cx="12" cy="5.5" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="12" cy="18.5" r="1.7"/></g></symbol>
</svg>"""

DEAL_CSS = """
  :root {
    --ground: #F6EDE3; --card: #FFFFFF; --line: #EBDED0; --text: #18181B; --text-2: #4B443D; --quiet: #75695E;
    --accent: #E05A2B; --accent-deep: #C64A1F; --accent-soft: #FBE5D9; --accent-ink: #9A3E16;
    --radius-card: 18px;
  }
  *, *::before, *::after { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  html, body { margin: 0; padding: 0; }
  body { background: var(--ground); color: var(--text); font-family: Pretendard, "Pretendard Variable", system-ui, -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif; font-size: 15px; line-height: 1.5; word-break: keep-all; overflow-wrap: break-word; -webkit-font-smoothing: antialiased; }
  h1, h2, p, ol, ul, li, dl, dt, dd { margin: 0; }
  .glyph { width: 20px; height: 20px; flex: none; }
  .wrap { width: 100%; max-width: 720px; margin: 0 auto; padding: max(12px, env(safe-area-inset-top)) 16px calc(30px + env(safe-area-inset-bottom)); display: flex; flex-direction: column; gap: 14px; }
  @media (min-width: 760px) { .wrap { padding: 26px 24px calc(40px + env(safe-area-inset-bottom)); gap: 18px; } }

  /* 상단: Peanut Pick 미니 로고 + 우측 공유·앱 설치 (한 줄 고정) */
  .top { display: flex; align-items: center; justify-content: space-between; flex-wrap: nowrap; gap: 8px; }
  .brand { display: inline-flex; line-height: 0; text-decoration: none; }
  .brand img { display: block; height: 20px; width: auto; }
  .top-side { display: flex; align-items: center; justify-content: flex-end; gap: 6px; flex: none; }
  .share-btn { display: inline-flex; align-items: center; justify-content: center; gap: 4px; min-height: 30px; padding: 0 9px; border: 1px solid var(--line); border-radius: 999px; background: var(--card); color: var(--text); font: inherit; font-size: 12px; font-weight: 700; white-space: nowrap; cursor: pointer; -webkit-user-select: none; user-select: none; -webkit-tap-highlight-color: transparent; transition: transform 120ms ease-out, background-color 160ms ease, color 160ms ease, border-color 160ms ease; }
  .share-btn:active { transform: scale(.96); }
  .share-btn:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }
  .share-btn .glyph { width: 13px; height: 13px; }
  .share-btn.is-copied { background: #FFF2EA; color: #C2410C; border-color: #FDBA8C; }
  .install-btn { display: inline-flex; align-items: center; justify-content: center; gap: 4px; min-height: 30px; padding: 0 9px; border: 1px solid var(--accent-deep); border-radius: 999px; background: var(--accent-deep); color: #FFFFFF; font: inherit; font-size: 12px; font-weight: 700; letter-spacing: -0.01em; white-space: nowrap; cursor: pointer; -webkit-user-select: none; user-select: none; -webkit-tap-highlight-color: transparent; transition: transform 120ms ease-out, background-color 160ms ease, color 160ms ease, border-color 160ms ease; }
  .install-btn .glyph { width: 13px; height: 13px; }
  .install-btn:active { transform: scale(.96); }
  .install-btn:focus-visible { outline: 2px solid var(--accent-deep); outline-offset: 2px; }
  @media (max-width: 380px) { .top { gap: 6px; } .share-btn { padding: 0 8px; } .install-btn { padding: 0 8px; font-size: 11.5px; } }
  @media (prefers-reduced-motion: reduce) { .share-btn, .install-btn, .deal-card, .deal-btn { transition: none; } }

  /* 깔끔한 중앙 텍스트 헤더 */
  .hero { padding: 8px 2px 2px; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 5px; }
  .hero h1 { font-size: 27px; font-weight: 900; letter-spacing: -0.03em; line-height: 1.22; }
  @media (min-width: 760px) { .hero h1 { font-size: 32px; } }
  .hero-sub { font-size: 14px; font-weight: 600; color: var(--text-2); line-height: 1.5; }
  .hero-date { font-size: 12px; font-weight: 600; color: var(--quiet); line-height: 1.5; }
  .top-link { align-self: center; font-size: 13px; font-weight: 800; letter-spacing: -0.01em; line-height: 1.45; color: var(--accent); text-decoration: underline; text-underline-offset: 3px; }
  .top-link:hover { color: var(--accent-deep); }
  .top-link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }

  /* 카테고리 배지 */
  .cat-badge { display: inline-flex; align-items: center; min-height: 23px; padding: 0 9px; border-radius: 999px; font-size: 11.5px; font-weight: 800; letter-spacing: -0.01em; line-height: 1; white-space: nowrap; }
  .cat-cvs { background: #E6F0E4; color: #2E6A3A; }
  .cat-cafe { background: #F3E7D8; color: #82501F; }
  .cat-delivery { background: #FBE1D6; color: #A8421A; }
  .cat-life { background: #E3ECF5; color: #2C5A86; }
  .cat-mart { background: #ECE7F6; color: #57418A; }

  /* 목록 페이지 (/deal/) — 카테고리 · 기간 · 혜택명 · 가격/할인율 칩 */
  .deal-list { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 9px; }
  .deal-card { display: flex; flex-direction: column; gap: 7px; padding: 14px 16px 15px; background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); color: inherit; text-decoration: none; -webkit-tap-highlight-color: transparent; transition: transform 120ms ease-out, border-color 160ms ease, box-shadow 160ms ease; }
  .deal-card:hover { border-color: #F0B79C; box-shadow: 0 4px 14px rgb(224 90 43 / .10); }
  .deal-card:active { transform: scale(.99); }
  .deal-card:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .deal-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .deal-period { font-size: 12px; font-weight: 700; color: var(--quiet); white-space: nowrap; font-variant-numeric: tabular-nums; }
  .deal-name { font-size: 16.5px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.35; }
  .deal-offer { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; }
  .deal-chip { display: inline-flex; align-items: center; min-height: 26px; padding: 0 10px; border-radius: 8px; background: var(--accent); color: #FFFFFF; font-size: 12.5px; font-weight: 800; letter-spacing: -0.01em; line-height: 1.15; white-space: nowrap; }
  .deal-chip.is-lg { min-height: 34px; padding: 0 13px; border-radius: 10px; font-size: 15.5px; }
  .deal-price { font-size: 13px; font-weight: 600; color: var(--text-2); line-height: 1.45; }

  /* 상세 페이지 (/deal/{slug}/) */
  .back { display: inline-flex; align-items: center; align-self: flex-start; min-height: 30px; color: var(--accent); font-size: 12.5px; font-weight: 800; letter-spacing: -0.01em; white-space: nowrap; text-decoration: none; }
  .back:hover { color: var(--accent-deep); text-decoration: underline; text-underline-offset: 3px; }
  .detail { display: flex; flex-direction: column; gap: 12px; }
  .detail-head { position: relative; overflow: hidden; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 10px; padding: 24px 22px 22px; background: #FAF4EE; border: 1px solid #EFE2D4; border-radius: 22px; }
  .detail-head::before { content: ""; position: absolute; right: -48px; top: -54px; width: 170px; height: 170px; border-radius: 50%; background: #F7DFCE; pointer-events: none; }
  .detail-head::after { content: ""; position: absolute; right: -22px; bottom: -68px; width: 150px; height: 150px; border-radius: 50%; background: #FBECE1; pointer-events: none; }
  .detail-wm { position: absolute; right: 20px; bottom: 8px; font-size: 72px; font-weight: 900; line-height: 1; letter-spacing: -0.04em; color: #F0D8C6; pointer-events: none; z-index: 1; font-variant-numeric: tabular-nums; }
  .detail-badges, .deal-title, .deal-lead, .detail-bar { position: relative; z-index: 2; }
  .detail-badges { display: flex; align-items: center; justify-content: center; gap: 8px; flex-wrap: wrap; }
  .rank-pill { display: inline-flex; align-items: center; min-height: 26px; padding: 0 11px; border-radius: 999px; background: var(--accent-soft); color: var(--accent-ink); font-size: 12px; font-weight: 800; letter-spacing: 0.01em; line-height: 1; }
  .rank-pill.is-top { background: var(--accent); color: #FFFFFF; }
  .deal-title { font-size: 25px; font-weight: 900; letter-spacing: -0.03em; line-height: 1.25; text-wrap: balance; padding-right: 0; }
  @media (min-width: 760px) { .deal-title { font-size: 29px; } .detail-head { padding: 28px 28px 26px; } .detail-wm { font-size: 92px; right: 26px; bottom: 10px; } }
  .deal-lead { font-size: 14.5px; line-height: 1.6; color: var(--text-2); max-width: 92%; margin-left: auto; margin-right: auto; }
  .detail-bar { width: 38px; height: 4px; border-radius: 999px; background: var(--accent); margin-top: 2px; margin-left: auto; margin-right: auto; }

  /* 혜택·가격 강조 박스 */
  .deal-box { display: flex; flex-direction: column; align-items: flex-start; gap: 8px; padding: 16px 16px 15px; background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); }
  .deal-box-label { font-size: 12px; font-weight: 800; color: var(--quiet); letter-spacing: 0.01em; }
  .deal-box-price { font-size: 17px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.4; }
  .deal-box-benefit { font-size: 14px; line-height: 1.65; color: var(--text-2); }

  /* 이용 조건·기간 */
  .facts { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); padding: 2px 16px; display: flex; flex-direction: column; }
  .fact { padding: 13px 0; display: flex; flex-direction: column; gap: 4px; }
  .fact + .fact { border-top: 1px solid var(--line); }
  .fact dt { font-size: 12px; font-weight: 800; color: var(--quiet); letter-spacing: 0.01em; }
  .fact dd { font-size: 14px; line-height: 1.6; color: var(--text); }
  .fact dd .sub { display: block; margin-top: 3px; color: var(--text); font-weight: 700; font-size: 13.5px; }

  /* 매거진 톤 설명 */
  .story { display: flex; flex-direction: column; gap: 10px; padding: 18px 18px 17px; background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); }
  .story h2 { font-size: 16px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.35; }
  .story p { font-size: 14.5px; line-height: 1.75; color: var(--text-2); }
  .story-tip { margin-top: 2px; padding: 11px 13px; border-radius: 12px; background: var(--accent-soft); color: var(--accent-ink); font-size: 13.5px; font-weight: 700; line-height: 1.55; }
  .story-tip b { font-weight: 900; margin-right: 4px; }

  /* 하단 믹스 카드 CSS는 hub_cta.MIX_CSS를 함께 삽입한다 */

  /* 푸터 (Peanut Studio 2줄) */
  .foot { display: flex; flex-direction: column; gap: 4px; padding: 8px 2px 0; text-align: center; font-size: 12.5px; line-height: 1.55; color: var(--quiet); }
  .foot-brand { margin: 0; line-height: 0; }
  .foot-logo { height: 20px; width: auto; display: block; margin: 0 auto 2px; opacity: .82; }
  .foot a { color: inherit; text-decoration: underline; text-underline-offset: 2px; }
  @media (max-width: 340px) { .foot-links { font-size: 11.5px; } }

  /* hidden 속성이 있으면 항상 숨김 — author display 규칙보다 우선 */
  [hidden] { display: none !important; }
  .install-sheet[hidden] { display: none !important; }
  .install-sheet { position: fixed; inset: 0; z-index: 60; display: flex; align-items: flex-end; justify-content: center; background: rgb(15 23 42 / .48); }
  .install-sheet-card { position: relative; width: 100%; max-width: 480px; padding: 18px 18px calc(16px + env(safe-area-inset-bottom)); border-radius: 22px 22px 0 0; background: #FFFFFF; color: #18181B; box-shadow: 0 -8px 30px rgb(15 23 42 / .18); text-align: left; }
  .install-sheet-card:focus { outline: none; }
  .install-sheet-x { position: absolute; top: 12px; right: 12px; z-index: 1; display: inline-flex; align-items: center; justify-content: center; width: 32px; height: 32px; padding: 0; border: 0; border-radius: 999px; background: #F3F4F6; color: #6B7078; font: inherit; font-size: 13px; line-height: 1; cursor: pointer; }
  .install-sheet-x:active { transform: scale(.94); }
  .install-sheet-head { display: flex; align-items: center; gap: 12px; padding-right: 38px; }
  .install-sheet-icon { flex: none; display: block; width: 44px; height: 44px; border-radius: 11px; }
  .install-sheet-titles { min-width: 0; }
  .install-sheet-title { margin: 0; font-size: 16.5px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.3; color: #18181B; }
  .install-sheet-sub { margin: 3px 0 0; font-size: 12px; font-weight: 500; color: #6B7078; line-height: 1.4; }
  .install-steps { list-style: none; margin: 16px 0 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  .install-step { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 14px; background: #F6F7F9; }
  .install-step-num { flex: none; display: inline-flex; align-items: center; justify-content: center; width: 20px; height: 20px; border-radius: 999px; background: #18181B; color: #FFFFFF; font-size: 11px; font-weight: 800; line-height: 1; }
  .install-step-ico { flex: none; display: inline-flex; align-items: center; justify-content: center; width: 30px; height: 30px; border-radius: 9px; background: #FFFFFF; color: #18181B; }
  .install-step-ico .glyph { width: 17px; height: 17px; }
  .install-step-txt { min-width: 0; font-size: 13px; font-weight: 600; line-height: 1.4; color: #18181B; }
  .install-step-txt b { font-weight: 800; }
  .install-arrow-hint { margin: 10px 0 0; text-align: center; font-size: 11.5px; font-weight: 600; color: #9AA0A8; line-height: 1.4; }
  .install-sheet-ok { display: block; width: 100%; min-height: 44px; margin-top: 14px; padding: 0 12px; border: 0; border-radius: 14px; background: var(--accent-deep); color: #FFFFFF; font: inherit; font-size: 14px; font-weight: 800; cursor: pointer; }
  .install-sheet-ok:active { transform: scale(.98); }
  .install-sheet-x:focus-visible { outline: 2px solid #18181B; outline-offset: 2px; }
  .install-sheet-ok:focus-visible { outline: 2px solid var(--accent-deep); outline-offset: 2px; }
  @media (min-width: 760px) {
    .install-sheet { align-items: center; padding: 20px; }
    .install-sheet-card { max-width: 380px; border-radius: 20px; padding: 20px; box-shadow: 0 18px 50px rgb(15 23 42 / .28); }
  }
  @media (prefers-reduced-motion: reduce) {
    .install-sheet-x, .install-sheet-ok { transition: none; }
  }
"""

LEGAL_LINKS_HTML = '<p class="foot-links"><a href="/about/">소개</a> · <a href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener">광고·협업</a> · <a href="/terms/">이용약관</a> · <a href="/privacy">개인정보처리방침</a> · <a href="/faq/">FAQ</a></p>'
FOOT_BRAND_HTML = '<p class="foot-brand"><img src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" class="foot-logo" width="395" height="80"></p>'


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def fmt_date(iso: str) -> str:
    """'2026-12-27' → '2026.12.27'."""
    try:
        y, m, d = str(iso).split("-")
        return f"{y}.{m}.{d}"
    except ValueError:
        return str(iso)


def clip_text(text: str, limit: int) -> str:
    """단어·구두점 경계에서 limit자 이하로 자른다. 잘리면 끝에 '…'을 붙인다."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= limit:
        return text
    if limit <= 1:
        return "…" if limit == 1 else ""
    cut = text[: limit - 1]
    for sep in (" ", "·", ",", "/", "—", "-", "(", "+"):
        pos = cut.rfind(sep)
        if pos >= max(1, int(len(cut) * 0.6)):
            cut = cut[:pos]
            break
    cut = cut.rstrip(" ,·-—:/(「『\"'")
    if not cut:
        cut = text[: limit - 1].rstrip(" ,·-—:/(「『\"'")
    return cut + "…"


def fit_meta_description(text: str) -> str:
    """meta description을 이스케이프 포함 80자 이하로 맞춘다."""
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    limit = 78
    while limit > 8:
        cand = clip_text(flat, limit)
        if len(esc(cand)) <= MAX_META_DESC:
            return cand
        limit -= 1
    return clip_text(flat, limit)


def list_meta_description(data: dict) -> str:
    """목록 meta description — 95~115자, 편의점 1+1·카페 반값·오늘의 특가·배달 할인 키워드(2027-01-02)."""
    basis = fmt_date(data["updated_at"])
    text = (
        f"{basis} 기준 오늘의 특가 10선. 편의점 1+1·카페 반값·배달 할인 혜택을 "
        "GS25·CU·스타벅스·배달의민족 중심으로 모았습니다. 매일 07:00 업데이트."
    )
    if not (LIST_META_DESC_MIN <= len(text) <= LIST_META_DESC_MAX):
        raise SystemExit(
            f"[검증 실패] /deal/: 목록 meta description이 {len(text)}자로 {LIST_META_DESC_MIN}~{LIST_META_DESC_MAX}자 범위를 벗어났습니다: {text}"
        )
    return text


def deal_faq_items(data: dict) -> list[tuple[str, str]]:
    """목록 페이지 FAQPage JSON-LD용 3문항 — deal.json 실데이터 기반."""
    items = data["items"]
    basis = fmt_date(data["updated_at"])
    top3 = ", ".join(f"{it['rank']}위 {it['name']}" for it in items[:3])
    return [
        (
            "오늘의 특가·1+1 TOP 10은 어떤 기준으로 고르나요?",
            "GS25·CU 등 편의점 1+1, 스타벅스·카페 반값, 배달의민족·쿠팡이츠 배달 할인, 마트·생필품 핫딜을 "
            f"각 사 공식 안내와 보도로 가격·기간·이용 조건까지 확인해 선별합니다. 광고·협찬은 넣지 않으며, 이번 목록은 {basis} 기준입니다.",
        ),
        (
            "오늘 1~3위 혜택은 무엇인가요?",
            f"이번 목록 1~3위는 {top3}입니다. 가격·기간·이용 조건은 각 상세 페이지에서 확인할 수 있습니다.",
        ),
        (
            "편의점 1+1·카페 반값·배달 할인 핫딜은 언제 업데이트되나요?",
            f"매일 07:00에 새로 정리해 갱신하며, 이 목록은 {basis} 기준입니다. 혜택은 조기 종료·수량 소진될 수 있으니 "
            "구매 전 GS25·CU 등 앱·매장에서 한 번 더 확인하세요.",
        ),
    ]


def detail_meta_description(it: dict) -> str:
    """상세 meta description — 혜택명 + 꼬리 문장(완결 문장, 80자 이하, '…' 절단 없음)."""
    text = re.sub(r"\s+", " ", f"{it['name']}. {it['meta_tail']}").strip()
    if len(esc(text)) > MAX_META_DESC:
        raise SystemExit(
            f"[검증 실패] {it['slug']}: meta description이 {len(esc(text))}자로 80자를 넘습니다: {text}"
        )
    return text


def site_org_node() -> dict:
    """사이트 공통 Organization 노드 — 메인 index.html의 #organization과 같은 @id·내용."""
    return {
        "@type": "Organization",
        "@id": ORG_ID,
        "name": "Peanut Studio",
        "url": SITE + "/",
        "email": "peanut.minho@gmail.com",
        "logo": {"@type": "ImageObject", "url": SITE + "/icon-512.png?v=4", "width": 512, "height": 512},
    }


def hub_summary(data: dict) -> str:
    """AI 답변 엔진이 그대로 인용하기 좋은 한 문단 요약 — 기준일·대표 혜택·원칙."""
    items = data["items"]
    basis = fmt_date(data["updated_at"])
    top3 = ", ".join(f"{it['rank']}위 {it['name']}" for it in items[:3])
    return (
        f"{basis} 기준 오늘의 특가·1+1 TOP 10은 {top3}입니다. "
        "각 사 공식 안내와 보도로 가격·기간·이용 조건을 확인한 편의점 1+1, 카페 할인, 배달 쿠폰, 마트·생필품 핫딜만 골라 매일 갱신합니다."
    )


def hub_webpage_nodes(data: dict, basis: str, summary: str) -> list[dict]:
    """CollectionPage + BreadcrumbList + Organization — /food/·/cafe/와 같은 @graph 신뢰 구조."""
    return [
        {
            "@type": "CollectionPage",
            "@id": DEAL_URL + "#webpage",
            "url": DEAL_URL,
            "name": f"{LIST_TITLE} ({basis} 기준)",
            "description": summary,
            "inLanguage": "ko-KR",
            "dateModified": data["updated_at"],
            "isPartOf": {"@id": SITE_ID},
            "about": [
                {"@type": "Thing", "name": "오늘의 특가"},
                {"@type": "Thing", "name": "편의점 1+1"},
                {"@type": "Thing", "name": "카페 반값"},
                {"@type": "Thing", "name": "배달 할인"},
                {"@type": "Thing", "name": "오늘의 핫딜"},
            ],
            "image": og_image_url(data),
            "mainEntity": {"@id": DEAL_URL + "#itemlist"},
            "breadcrumb": {"@id": DEAL_URL + "#breadcrumb"},
            "publisher": {"@id": ORG_ID},
            "author": {"@id": ORG_ID},
            "significantLink": [SITE + "/", SITE + "/deal.json", DEAL_URL + "#itemlist"],
        },
        {
            "@type": "BreadcrumbList",
            "@id": DEAL_URL + "#breadcrumb",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
                {"@type": "ListItem", "position": 2, "name": LIST_H1, "item": DEAL_URL},
            ],
        },
        site_org_node(),
    ]


def jsonld_script(data: dict) -> str:
    body = json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")
    return f'<script type="application/ld+json">\n{body}\n</script>'


def share_script(share_url: str, share_title: str, aria_label: str) -> str:
    """#shareBtn 스크립트 — 모바일은 네이티브 공유, PC는 링크 복사 후 2초 '복사됨!' 표시."""
    url_js = json.dumps(share_url, ensure_ascii=False).replace("</", "<\\/")
    title_js = json.dumps(share_title, ensure_ascii=False).replace("</", "<\\/")
    aria_js = json.dumps(aria_label, ensure_ascii=False).replace("</", "<\\/")
    return f"""<script>
(function () {{
  var btn = document.getElementById('shareBtn');
  if (!btn) return;
  var useEl = btn.querySelector('use');
  var labelEl = btn.querySelector('span');
  var SHARE_URL = {url_js};
  var SHARE_TITLE = {title_js};
  var ARIA_LABEL = {aria_js};
  var ua = navigator.userAgent || '';
  var isMobile = /Android|iPhone|iPad|iPod/i.test(ua) || (navigator.maxTouchPoints || 0) > 1 || window.innerWidth <= 768;
  var copiedTimer = null;
  function showCopied() {{
    if (copiedTimer) clearTimeout(copiedTimer);
    btn.classList.add('is-copied');
    if (useEl) useEl.setAttribute('href', '#glyph-check');
    if (labelEl) labelEl.textContent = '복사됨!';
    btn.setAttribute('aria-label', '링크가 복사됐어요');
    copiedTimer = setTimeout(function () {{
      btn.classList.remove('is-copied');
      if (useEl) useEl.setAttribute('href', '#glyph-link');
      if (labelEl) labelEl.textContent = '공유';
      btn.setAttribute('aria-label', ARIA_LABEL);
      copiedTimer = null;
    }}, 2000);
  }}
  function fallbackCopy() {{
    try {{
      var ta = document.createElement('textarea');
      ta.value = SHARE_URL;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      ta.setSelectionRange(0, SHARE_URL.length);
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      if (ok) showCopied();
    }} catch (e) {{}}
  }}
  function copyLink() {{
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      navigator.clipboard.writeText(SHARE_URL).then(showCopied, fallbackCopy);
    }} else {{
      fallbackCopy();
    }}
  }}
  btn.addEventListener('click', function () {{
    if (typeof window.trackPwa === 'function') window.trackPwa('share');
    if (isMobile && navigator.share) {{
      navigator.share({{ title: SHARE_TITLE, url: SHARE_URL }}).catch(function (err) {{
        if (err && err.name === 'AbortError') return;
        copyLink();
      }});
    }} else {{
      copyLink();
    }}
  }});
}})();
</script>"""


def og_image_url(data: dict) -> str:
    return f"{OG_IMAGE_BASE}?v=9"


def head_html(*, title: str, description: str, canonical: str, og_type: str, jsonld: str, og_image: str) -> str:
    return f"""<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{esc(canonical)}">
{RSS_LINK_TAG}
<meta property="og:type" content="{esc(og_type)}">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical)}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{esc(og_image)}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{esc(OG_IMAGE_ALT)}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(description)}">
<meta name="twitter:image" content="{esc(og_image)}">
<meta name="theme-color" content="#F6EDE3">
<link rel="icon" href="/favicon.ico?v=4" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png?v=4">
<link rel="icon" type="image/png" sizes="48x48" href="/favicon-48x48.png?v=4">
<link rel="icon" type="image/png" sizes="96x96" href="/favicon-96x96.png?v=4">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png?v=4">
<link rel="icon" type="image/png" sizes="512x512" href="/icon-512.png?v=4">
<link rel="apple-touch-icon" href="/apple-touch-icon.png?v=4" sizes="180x180">
<link rel="manifest" href="/manifest.webmanifest?v=4">
<style>{DEAL_CSS}{hub_cta.AEO_QA_CSS}{hub_cta.MIX_CSS}</style>
{jsonld}
</head>"""


def cta_html() -> str:
    """허브 하단 '지금 같이 많이 보는 것' 믹스 카드 3장(정적 기본값) — 로드 시 mix_script가 무작위로 바꾼다."""
    return hub_cta.mix_html("deal")


def footer_html() -> str:
    return f"""<footer class="foot">
  {FOOT_BRAND_HTML}
  {LEGAL_LINKS_HTML}
</footer>"""


def assert_legal_footer(text: str, label: str) -> None:
    """모든 페이지 푸터에 '소개 · 광고·협업 · 이용약관 · 개인정보처리방침' 한 줄이 있고 옛 privacy.html 링크가 없는지."""
    if LEGAL_LINKS_HTML not in text or FOOT_BRAND_HTML not in text:
        raise SystemExit(f"[검증 실패] {label}: Peanut Studio 2줄 푸터(로고 + 법적·안내 링크)가 없습니다.")
    if "privacy.html" in text:
        raise SystemExit(f"[검증 실패] {label}: 옛 privacy.html 링크가 남아 있습니다. /privacy 로 통일해야 합니다.")


def share_button_html(aria_label: str) -> str:
    return (
        f'<button class="share-btn" id="shareBtn" type="button" aria-label="{esc(aria_label)}">'
        '<svg class="glyph" aria-hidden="true"><use href="#glyph-link"></use></svg><span>공유</span></button>'
    )


def install_button_html() -> str:
    return (
        '<button class="install-btn" id="installBtn" type="button" aria-label="피넛Pick 앱 설치" '
        'aria-controls="installSheet" aria-haspopup="dialog" aria-expanded="false" hidden>'
        '<svg class="glyph" aria-hidden="true"><use href="#glyph-download"></use></svg><span>앱 설치</span></button>'
    )


def install_sheet_html() -> str:
    return """<div class="install-sheet" id="installSheet" role="dialog" aria-modal="true" aria-labelledby="installSheetTitle" aria-describedby="installSheetSub" hidden>
  <div class="install-sheet-card" id="installSheetCard" tabindex="-1">
    <button class="install-sheet-x" id="installSheetClose" type="button" aria-label="홈 화면에 추가 안내 닫기">✕</button>
    <div class="install-sheet-head">
      <img class="install-sheet-icon" src="/apple-touch-icon.png?v=4" alt="" width="44" height="44">
      <div class="install-sheet-titles">
        <h2 class="install-sheet-title" id="installSheetTitle">홈 화면에 추가하기</h2>
        <p class="install-sheet-sub" id="installSheetSub">앱처럼 아이콘 눌러 바로 열어요</p>
      </div>
    </div>
    <ol class="install-steps" id="installStepsIos">
      <li class="install-step"><span class="install-step-num" aria-hidden="true">1</span> <span class="install-step-ico" aria-hidden="true"><svg class="glyph"><use href="#glyph-share"></use></svg></span> <span class="install-step-txt">하단(또는 주소창 옆) <b>공유 버튼</b> 누르기</span></li>
      <li class="install-step"><span class="install-step-num" aria-hidden="true">2</span> <span class="install-step-ico" aria-hidden="true"><svg class="glyph"><use href="#glyph-plus-square"></use></svg></span> <span class="install-step-txt">메뉴에서 <b>'홈 화면에 추가'</b> → <b>추가</b></span></li>
    </ol>
    <p class="install-arrow-hint" id="installArrowHint" aria-hidden="true">↓ Safari 공유 버튼은 화면 아래쪽에 있어요</p>
    <ol class="install-steps" id="installStepsOther" hidden>
      <li class="install-step"><span class="install-step-num" aria-hidden="true">1</span> <span class="install-step-ico" aria-hidden="true"><svg class="glyph"><use href="#glyph-more"></use></svg></span> <span class="install-step-txt">브라우저 <b>메뉴 버튼</b> 누르기</span></li>
      <li class="install-step"><span class="install-step-num" aria-hidden="true">2</span> <span class="install-step-ico" aria-hidden="true"><svg class="glyph"><use href="#glyph-download"></use></svg></span> <span class="install-step-txt"><b>'홈 화면에 추가'</b> 또는 <b>'앱 설치'</b> 누르기</span></li>
    </ol>
    <button class="install-sheet-ok" id="installSheetOk" type="button">확인</button>
  </div>
</div>"""


PWA_INSTALL_SCRIPT = r"""<script>
/* ── 우측 상단 앱 설치 버튼 ──
   - 이미 앱(standalone)으로 열려 있으면 버튼을 숨긴다.
   - Android·PC Chrome/Edge: beforeinstallprompt로 받아 둔 네이티브 설치 창을 클릭 시 띄우고,
     설치가 끝나면(appinstalled) 버튼을 숨긴다.
   - iOS Safari·그 밖에 beforeinstallprompt가 없는 브라우저: 2단계 안내 시트(#installSheet:
     모바일 바텀 시트 · 760px 이상 중앙 카드 모달)를 띄운다. ✕·바깥 클릭·Esc·확인으로 닫는다.
   - 버튼 클릭은 /api/pwa {event:'click'}(pwaClick), appinstalled는 {event:'installed'}(pwaInstalled)로 익명 +1 집계한다.
   - 같은 trackPwa를 우측 상단 공유 버튼(#shareBtn)에서도 {event:'share'}(shareClick)로 호출한다(아래 공유 스크립트). */
(function () {
  var trackEnabled = !navigator.webdriver && /(^|\.)(pages\.dev|peanutpick\.com|todayjupjup\.com)$/.test(location.hostname || '');
  function trackPwa(eventName) {
    if (!trackEnabled) return;
    var body = JSON.stringify({ event: eventName });
    try {
      if (navigator.sendBeacon) {
        var blob = new Blob([body], { type: 'application/json' });
        if (navigator.sendBeacon('/api/pwa', blob)) return;
      }
    } catch (err) {}
    try {
      fetch('/api/pwa', {
        method: 'POST', keepalive: true, cache: 'no-store',
        headers: { 'content-type': 'application/json' }, body: body
      }).catch(function () {});
    } catch (err) {}
  }
  // 공유 버튼(#shareBtn) 스크립트에서도 부를 수 있게 전역에 노출한다.
  if (typeof window !== 'undefined') window.trackPwa = trackPwa;

  var btn = document.getElementById('installBtn');
  var sheet = document.getElementById('installSheet');
  var sheetCard = document.getElementById('installSheetCard');
  var sheetClose = document.getElementById('installSheetClose');
  var sheetOk = document.getElementById('installSheetOk');
  var stepsIos = document.getElementById('installStepsIos');
  var stepsOther = document.getElementById('installStepsOther');
  var arrowHint = document.getElementById('installArrowHint');
  if (!btn || !sheet || !sheetClose || !sheetOk || !stepsIos || !stepsOther) return;

  var deferredPrompt = null;
  var lastFocus = null;
  var ua = navigator.userAgent || '';
  var isIOS = /iPhone|iPad|iPod/i.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

  function isStandalone() {
    try {
      return (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || window.navigator.standalone === true;
    } catch (e) {
      return window.navigator.standalone === true;
    }
  }
  function closeSheet() {
    if (sheet.hidden) return;
    sheet.hidden = true;
    btn.setAttribute('aria-expanded', 'false');
    if (lastFocus && typeof lastFocus.focus === 'function') { try { lastFocus.focus(); } catch (e) {} }
    lastFocus = null;
  }
  function hideBtn() {
    closeSheet();
    btn.hidden = true;
  }
  function openSheet() {
    stepsIos.hidden = !isIOS;
    stepsOther.hidden = isIOS;
    if (arrowHint) arrowHint.hidden = !isIOS;
    lastFocus = document.activeElement;
    sheet.hidden = false;
    btn.setAttribute('aria-expanded', 'true');
    try { (sheetCard || sheetOk).focus(); } catch (e) {}
  }

  if (isStandalone()) { hideBtn(); return; }
  btn.hidden = false;

  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    deferredPrompt = e;
    if (!isStandalone()) btn.hidden = false;
  });
  window.addEventListener('appinstalled', function () {
    deferredPrompt = null;
    trackPwa('installed');
    hideBtn();
  });
  try {
    var mq = window.matchMedia && window.matchMedia('(display-mode: standalone)');
    if (mq) {
      var onModeChange = function (e) { if (e && e.matches) hideBtn(); };
      if (mq.addEventListener) mq.addEventListener('change', onModeChange);
      else if (mq.addListener) mq.addListener(onModeChange);
    }
  } catch (e) {}

  btn.addEventListener('click', function () {
    trackPwa('click');
    if (deferredPrompt) {
      var p = deferredPrompt;
      deferredPrompt = null;
      closeSheet();
      try {
        p.prompt();
        if (p.userChoice && p.userChoice.then) {
          p.userChoice.then(function (choice) {
            if (choice && choice.outcome === 'accepted') hideBtn();
          }, function () {});
        }
      } catch (err) {
        openSheet();
      }
      return;
    }
    openSheet();
  });
  sheetClose.addEventListener('click', function (e) {
    e.preventDefault();
    e.stopPropagation();
    closeSheet();
  });
  sheetOk.addEventListener('click', function (e) {
    e.preventDefault();
    closeSheet();
  });
  sheet.addEventListener('click', function (e) {
    if (e.target === sheet) closeSheet();
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !sheet.hidden) closeSheet();
  });
})();
</script>"""


# ───────────────────────── 공통: DAU 익명 카운터(전체 + 채널별) + 브라우저 JS 페이지뷰(pvBy) ──
# food·cafe 빌더와 같은 스크립트를 채널 값만 'deal'로 바꿔 넣는다.
# (functions/_middleware.js의 허용 채널 목록에 'deal'이 아직 없으면 other로 합산된다.)
DAU_CHANNEL = "deal"


def dau_track_script(channel: str = DAU_CHANNEL) -> str:
    """허브 페이지 공통 경량 익명 DAU 스크립트(1~2KB) — 전체 DAU + 채널별 DAU."""
    ch = channel
    return (
        "<script>\n"
        "/* ── DAU 익명 카운터 (전체 + 채널별, 브라우저당 KST 하루 1회) ── */\n"
        "(function () {\n"
        "  try {\n"
        "    if (navigator.webdriver) return;\n"
        "    var host = location.hostname || '';\n"
        "    if (!/(^|\\.)(pages\\.dev|peanutpick\\.com|todayjupjup\\.com)$/.test(host)) return;\n"
        "    var kst = new Date(Date.now() + 9 * 60 * 60 * 1000).toISOString().slice(0, 10);\n"
        f"    var CH = '{ch}';\n"
        "    var KG = 'tj_dau_global_' + kst;\n"
        "    var KC = 'tj_dau_ch_' + CH + '_' + kst;\n"
        "    var needG = localStorage.getItem(KG) !== '1';\n"
        "    var needC = localStorage.getItem(KC) !== '1';\n"
        "    var body = { pv: 1 };\n"
        "    body.ch = CH;\n"
        "    if (needG) {\n"
        "      body.g = 1;\n"
        "      if (document.referrer) body.ref = String(document.referrer).slice(0, 300);\n"
        "      try {\n"
        "        var sp = new URLSearchParams(location.search);\n"
        "        var utm = sp.get('utm_source') || '';\n"
        "        var r = sp.get('ref') || '';\n"
        "        if (utm) body.utm = utm.slice(0, 40);\n"
        "        if (r) body.r = r.slice(0, 40);\n"
        "      } catch (e) {}\n"
        "    }\n"
        "    if (needC) body.c = 1;\n"
        "    fetch('/api/visit', { method: 'POST', keepalive: true, cache: 'no-store', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })\n"
        "      .then(function (res) {\n"
        "        if (!res || !res.ok) return;\n"
        "        try {\n"
        "          if (needG) localStorage.setItem(KG, '1');\n"
        "          if (needC) localStorage.setItem(KC, '1');\n"
        "        } catch (e) {}\n"
        "      })\n"
        "      .catch(function () {});\n"
        "  } catch (e) {}\n"
        "})();\n"
        "/* ── 채널별 평균 체류시간 익명 집계 (/api/dwell) ── */\n"
        "(function () {\n"
        "  try {\n"
        "    if (navigator.webdriver) return;\n"
        "    var host = location.hostname || '';\n"
        "    if (!/(^|\\.)(pages\\.dev|peanutpick\\.com|todayjupjup\\.com)$/.test(host)) return;\n"
        f"    var CH = '{ch}';\n"
        "    var startedAt = Date.now();\n"
        "    var sent = false;\n"
        "    function sendDwell() {\n"
        "      if (sent) return;\n"
        "      var sec = Math.round((Date.now() - startedAt) / 1000);\n"
        "      if (sec > 1800) sec = 1800;\n"
        "      if (sec < 1) return;\n"
        "      sent = true;\n"
        "      var body = JSON.stringify({ sec: sec, ch: CH });\n"
        "      try {\n"
        "        if (navigator.sendBeacon) {\n"
        "          var blob = new Blob([body], { type: 'application/json' });\n"
        "          if (navigator.sendBeacon('/api/dwell', blob)) return;\n"
        "        }\n"
        "      } catch (err) {}\n"
        "      try {\n"
        "        fetch('/api/dwell', { method: 'POST', keepalive: true, cache: 'no-store', headers: { 'content-type': 'application/json' }, body: body }).catch(function () {});\n"
        "      } catch (err) {}\n"
        "    }\n"
        "    document.addEventListener('visibilitychange', function () {\n"
        "      if (document.visibilityState === 'hidden') sendDwell();\n"
        "    });\n"
        "    window.addEventListener('pagehide', sendDwell);\n"
        "  } catch (e) {}\n"
        "})();\n"
        "</script>"
    )


def top_bar_html(share_title: str) -> str:
    return (
        '<header class="top">\n'
        '  <a class="brand" href="/" aria-label="피넛Pick 홈으로"><img src="/assets/peanut-pick-logo-h.png" alt="피넛Pick" width="493" height="112"></a>\n'
        f'  <div class="top-side">{share_button_html(share_title)}{install_button_html()}</div>\n'
        "</header>"
    )


def aeo_qa_items(data: dict) -> list[tuple[str, str]]:
    "/deal/ 상단 AEO 2줄 Q&A 요약 — 실측 데이터(기준일·건수·카테고리 분포·1위 혜택)만 사용."""
    items = data.get("items") or []
    basis = fmt_date(data["updated_at"])
    counts = Counter(str(it.get("category") or "") for it in items if it.get("category"))
    cat_line = " · ".join(f"{esc(c)} {n}건" for c, n in counts.most_common())
    qas = [
        (
            "오늘의 특가·1+1은 몇 건인가요?",
            f"{basis} 기준 <strong>{len(items)}건</strong>" + (f" · {cat_line}." if cat_line else "."),
        )
    ]
    if items:
        top = items[0]
        qas.append(
            (
                "오늘 1위 혜택은 무엇인가요?",
                f"1위 <strong>{esc(top.get('name'))}</strong> · {esc(top.get('chip'))} ({esc(top.get('period'))}).",
            )
        )
    return qas


def build_list_page(data: dict) -> str:
    basis = fmt_date(data["updated_at"])
    description = list_meta_description(data)
    canonical = DEAL_URL
    summary = hub_summary(data)
    faq = deal_faq_items(data)
    page_title = LIST_SEO_TITLE
    aeo_html = hub_cta.aeo_qa_html(aeo_qa_items(data))
    jsonld_obj = {
        "@context": "https://schema.org",
        "@graph": [
            *hub_webpage_nodes(data, basis, summary),
            {
                "@type": "ItemList",
                "@id": DEAL_URL + "#itemlist",
                "name": f"{LIST_TITLE} ({basis} 기준)",
                "description": description,
                "url": DEAL_URL,
                "image": og_image_url(data),
                "numberOfItems": len(data["items"]),
                "itemListOrder": "https://schema.org/ItemListOrderAscending",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": it["rank"],
                        "url": f"{DEAL_URL}{it['slug']}/",
                        "name": it["name"],
                        "description": it["summary"],
                    }
                    for it in data["items"]
                ],
            },
            {
                "@type": "FAQPage",
                "@id": DEAL_URL + "#faq",
                "name": f"{LIST_TITLE} 자주 묻는 질문",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": q,
                        "acceptedAnswer": {"@type": "Answer", "text": a},
                    }
                    for q, a in faq
                ],
            },
        ],
    }
    cards = []
    for it in data["items"]:
        cat_cls = CAT_CLASS[it["category"]]
        cards.append(
            f'  <li><a class="deal-card" href="/deal/{esc(it["slug"])}/">\n'
            f'    <span class="deal-top"><span class="cat-badge {cat_cls}">{esc(it["category"])}</span>'
            f'<span class="deal-period">{esc(it["period"])}</span></span>\n'
            f'    <span class="deal-name">{esc(it["name"])}</span>\n'
            f'    <span class="deal-offer"><span class="deal-chip">{esc(it["chip"])}</span>'
            f'<span class="deal-price">{esc(it["price"])}</span></span>\n'
            "  </a></li>"
        )
    dau_script = dau_track_script(DAU_CHANNEL)
    return hub_cta.inject_alert_sheet(f"""<!doctype html>
<html lang="ko">
{head_html(title=page_title, description=description, canonical=canonical, og_type="website", jsonld=jsonld_script(jsonld_obj), og_image=og_image_url(data))}
<body>
{SPRITE_SVG}
<main class="wrap">
{top_bar_html(LIST_H1 + " 공유하기")}
<section class="hero">
  <h1>{esc(LIST_H1)}</h1>
  <p class="hero-sub">{esc(LIST_SUB)}</p>
  <p class="hero-date"><span id="liveDate">{esc(basis)}</span> 기준 · 마감 전 앱·매장에서 한 번 더 확인하세요</p>
</section>
{TOP_EVENT_LINK_HTML}
{KST_LIVE_DATE_SCRIPT}
{aeo_html}
<ol class="deal-list" aria-label="{esc(LIST_TITLE)}">
{chr(10).join(cards)}
</ol>
{cta_html()}
{footer_html()}
</main>
{install_sheet_html()}
{share_script(canonical, page_title, LIST_H1 + " 공유하기")}
{PWA_INSTALL_SCRIPT}
{dau_script}
{hub_cta.mix_script("deal")}
</body>
</html>
""")


def build_detail_page(data: dict, it: dict) -> str:
    basis = fmt_date(data["updated_at"])
    page_url = f"{DEAL_URL}{it['slug']}/"
    page_title = f"{it['name']} · 오늘의 특가"
    description = detail_meta_description(it)
    top = " is-top" if int(it["rank"]) <= 3 else ""
    cat_cls = CAT_CLASS[it["category"]]

    jsonld_obj = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Article",
                "@id": page_url + "#article",
                "headline": it["name"],
                "description": description,
                "url": page_url,
                "image": og_image_url(data),
                "datePublished": it["source_date"],
                "dateModified": data["updated_at"],
                "articleSection": it["category"],
                "inLanguage": "ko-KR",
                "isBasedOn": it["source_url"],
                "citation": {
                    "@type": "CreativeWork",
                    "name": it["source_name"],
                    "url": it["source_url"],
                    "datePublished": it["source_date"],
                },
                "isPartOf": {"@id": DEAL_URL + "#itemlist"},
                "publisher": {"@id": ORG_ID},
                "author": {"@id": ORG_ID},
                "mainEntityOfPage": {"@type": "WebPage", "@id": page_url},
            },
            {
                "@type": "BreadcrumbList",
                "@id": page_url + "#breadcrumb",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
                    {"@type": "ListItem", "position": 2, "name": LIST_H1, "item": DEAL_URL},
                    {"@type": "ListItem", "position": 3, "name": it["name"], "item": page_url},
                ],
            },
            site_org_node(),
        ],
    }
    story_html = "\n".join(f"    <p>{esc(p)}</p>" for p in it["story"])
    dau_script = dau_track_script(DAU_CHANNEL)
    return hub_cta.inject_alert_sheet(f"""<!doctype html>
<html lang="ko">
{head_html(title=page_title, description=description, canonical=page_url, og_type="article", jsonld=jsonld_script(jsonld_obj), og_image=og_image_url(data))}
<body>
{SPRITE_SVG}
<main class="wrap">
{top_bar_html(it["name"] + " 공유하기")}
<a class="back" href="/deal/">← 오늘의 특가 · 1+1</a>
<article class="detail">
  <header class="detail-head">
    <span class="detail-wm" aria-hidden="true">{int(it["rank"]):02d}</span>
    <div class="detail-badges">
      <span class="rank-pill{top}">TOP {esc(it["rank"])}</span>
      <span class="cat-badge {cat_cls}">{esc(it["category"])}</span>
    </div>
    <h1 class="deal-title">{esc(it["name"])}</h1>
    <p class="deal-lead">{esc(it["summary"])}</p>
    <span class="detail-bar" aria-hidden="true"></span>
  </header>
  <section class="deal-box" aria-label="혜택과 가격">
    <span class="deal-box-label">혜택·가격</span>
    <span class="deal-chip is-lg">{esc(it["chip"])}</span>
    <p class="deal-box-price">{esc(it["price"])}</p>
    <p class="deal-box-benefit">{esc(it["benefit"])}</p>
  </section>
  <dl class="facts">
    <div class="fact"><dt>이용 조건·기간</dt><dd>{esc(it["condition"])}<span class="sub">{esc(it["period_full"])}</span></dd></div>
    <div class="fact"><dt>이용처</dt><dd>{esc(it["where"])}</dd></div>
  </dl>
  <section class="story" aria-label="자세히 보기">
    <h2>조금 더 들여다보면</h2>
{story_html}
    <p class="story-tip"><b>한 줄 팁</b>{esc(it["tip"])}</p>
  </section>
</article>
{cta_html()}
{footer_html()}
</main>
{install_sheet_html()}
{share_script(page_url, page_title, it["name"] + " 공유하기")}
{PWA_INSTALL_SCRIPT}
{dau_script}
{hub_cta.mix_script("deal")}
</body>
</html>
""")


def meta_description_of(text: str) -> str:
    m = re.search(r'<meta name="description" content="([^"]*)">', text)
    if not m:
        raise SystemExit("[검증 실패] meta description이 없습니다.")
    return html.unescape(m.group(1))


def meta_content(text: str, prop: str) -> str:
    m = re.search(rf'<meta (?:property|name)="{re.escape(prop)}" content="([^"]*)">', text)
    if not m:
        raise SystemExit(f"[검증 실패] {prop} 메타가 없습니다.")
    return html.unescape(m.group(1))


def title_of(text: str) -> str:
    m = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    if not m:
        raise SystemExit("[검증 실패] <title>이 없습니다.")
    return html.unescape(m.group(1))


def jsonld_graph_of(text: str, label: str) -> list[dict]:
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
    if not m:
        raise SystemExit(f"[검증 실패] {label}: JSON-LD가 없습니다.")
    try:
        obj = json.loads(m.group(1))
    except ValueError as e:
        raise SystemExit(f"[검증 실패] {label}: JSON-LD 파싱 오류: {e}")
    graph = obj.get("@graph")
    if not isinstance(graph, list):
        raise SystemExit(f"[검증 실패] {label}: JSON-LD에 @graph가 없습니다.")
    return graph


def assert_no_external_links(text: str, label: str) -> None:
    """화면 어디에도 외부 클릭 링크(<a href="http…">)가 없어야 한다(출처는 JSON-LD에만).

    예외: 피클 앱(미니앱) 스토어로 가는 공식 승인 역유입 필 버튼 1개(hub_cta.app_cta_html()).
    """
    # 무료 알림 바텀시트(전 페이지 공용)의 카카오톡·텔레그램은 공식 알림 채널 링크라 예외 — 시트 블록을 빼고 검사
    # 푸터의 '광고·협업' 링크(Peanut Studio, b35e375)도 승인된 공식 링크라 예외.
    text = hub_cta.strip_alert_sheet(text).replace(hub_cta.app_cta_html(), "").replace(LEGAL_LINKS_HTML, "")
    for m in re.finditer(r'<a\b[^>]*\bhref="([^"]*)"', text):
        href = html.unescape(m.group(1))
        if href.startswith(("http://", "https://", "//")):
            raise SystemExit(f"[검증 실패] {label}: 외부 클릭 링크가 들어 있습니다: {href}")
    if 'target="_blank"' in text:
        raise SystemExit(f"[검증 실패] {label}: 새 창 링크(target=_blank)가 들어 있습니다.")


def assert_shared_shell(text: str, label: str) -> None:
    """목록·상세 공통 골격 — 로고·공유·앱 설치·DAU·RSS·다크모드 없음."""
    if '<a class="brand" href="/" aria-label="피넛Pick 홈으로"><img src="/assets/peanut-pick-logo-h.png" alt="피넛Pick"' not in text:
        raise SystemExit(f"[검증 실패] {label}: 상단 Peanut Pick 미니 로고(href=/)가 없습니다.")
    if 'id="shareBtn"' not in text or '<use href="#glyph-link"></use>' not in text:
        raise SystemExit(f"[검증 실패] {label}: 상단 공유 버튼(#shareBtn)이 링크 아이콘이 아닙니다.")
    if 'id="installBtn"' not in text or 'id="installSheet"' not in text:
        raise SystemExit(f"[검증 실패] {label}: 상단 앱 설치 버튼·안내 시트가 없습니다.")
    if "\n  [hidden] { display: none !important; }" not in text:
        raise SystemExit(f"[검증 실패] {label}: [hidden] 강제 숨김 규칙이 없습니다.")
    if RSS_LINK_TAG not in text:
        raise SystemExit(f"[검증 실패] {label}: RSS alternate 링크가 없습니다.")
    if '<meta name="color-scheme" content="light">' not in text or "#F6EDE3" not in text:
        raise SystemExit(f"[검증 실패] {label}: 웜크림(#F6EDE3) · color-scheme light 설정이 없습니다.")
    if "prefers-color-scheme" in text:
        raise SystemExit(f"[검증 실패] {label}: 다크모드(prefers-color-scheme) 규칙이 들어 있습니다.")
    if "tj_dau_global_" not in text or f"var CH = '{DAU_CHANNEL}';" not in text or "sendDwell" not in text or "pv: 1" not in text:
        raise SystemExit(f"[검증 실패] {label}: DAU 스크립트(채널 {DAU_CHANNEL})가 없습니다.")
    if hub_archive.ARCHIVE_BANNER_ATTR in text:
        raise SystemExit(f"[검증 실패] {label}: 최신 회차 페이지에 지난 회차 안내 바가 들어 있습니다.")
    assert_no_external_links(text, label)


def validate_item(it: dict, index: int, basis_day: date) -> None:
    for key in REQUIRED_ITEM_KEYS:
        if key not in it or (not isinstance(it[key], int) and not isinstance(it[key], bool) and not str(it.get(key) or "").strip()):
            raise SystemExit(f"[검증 실패] deal.json {index}번 항목에 '{key}'가 없습니다.")
    if it.get("verified") is not True:
        raise SystemExit(f"[검증 실패] deal.json {index}번 항목의 verified가 true가 아닙니다.")
    slug = it["slug"]
    if not SLUG_RE.match(slug):
        raise SystemExit(f"[검증 실패] slug 형식 오류: {slug!r}")
    if it["category"] not in CATEGORIES:
        raise SystemExit(f"[검증 실패] {slug}: category가 {CATEGORIES} 중 하나가 아닙니다: {it['category']!r}")
    if len(it["name"]) > 32:
        raise SystemExit(f"[검증 실패] {slug}: 혜택명이 32자를 넘습니다({len(it['name'])}자).")
    limits = {"summary": 90, "chip": 18, "price": 60, "period": 10, "period_full": 70, "benefit": 260, "condition": 120, "where": 45, "tip": 120, "meta_tail": 60}
    for key, limit in limits.items():
        if len(str(it[key])) > limit:
            raise SystemExit(f"[검증 실패] {slug}: {key}가 {limit}자를 넘습니다({len(str(it[key]))}자): {str(it[key])[:40]}…")
    story = it["story"]
    if not isinstance(story, list) or not (2 <= len(story) <= 3):
        raise SystemExit(f"[검증 실패] {slug}: story는 2~3문단이어야 합니다.")
    for p in story:
        if not isinstance(p, str) or not (30 <= len(p) <= 220):
            raise SystemExit(f"[검증 실패] {slug}: story 문단 길이가 30~220자가 아닙니다.")
    for field in ("summary", "benefit", "tip", "meta_tail"):
        text = str(it[field])
        for banned in BANNED_WORDS:
            if banned in text:
                raise SystemExit(f"[검증 실패] {slug}: {field}에 금지 표현({banned})이 있습니다.")
        if "http" in text or "@" in text:
            raise SystemExit(f"[검증 실패] {slug}: {field}에 링크·계정 표기가 들어 있습니다.")
    for p in story:
        for banned in BANNED_WORDS:
            if banned in p:
                raise SystemExit(f"[검증 실패] {slug}: story에 금지 표현({banned})이 있습니다.")
        if "http" in p or "@" in p:
            raise SystemExit(f"[검증 실패] {slug}: story에 링크·계정 표기(@·http)가 들어 있습니다.")
    if not str(it["source_url"]).startswith("https://"):
        raise SystemExit(f"[검증 실패] {slug}: source_url 형식 오류: {it['source_url']!r}")
    if not DATE_RE.match(str(it["source_date"])):
        raise SystemExit(f"[검증 실패] {slug}: source_date 형식 오류: {it['source_date']!r}")
    age = (basis_day - date.fromisoformat(str(it["source_date"]))).days
    if age < 0 or age > SOURCE_MAX_AGE_DAYS:
        raise SystemExit(f"[검증 실패] {slug}: source_date({it['source_date']})가 기준일보다 미래이거나 {SOURCE_MAX_AGE_DAYS}일을 넘습니다({age}일).")
    if f"{it['name']}. {it['meta_tail']}" != re.sub(r"\s+", " ", f"{it['name']}. {it['meta_tail']}").strip():
        raise SystemExit(f"[검증 실패] {slug}: 혜택명·meta_tail에 연속 공백이 있습니다.")


def validate_data(data: dict) -> None:
    if data.get("title") != LIST_TITLE:
        raise SystemExit(f"[검증 실패] title은 '{LIST_TITLE}'이어야 합니다: {data.get('title')!r}")
    if data.get("h1") != LIST_H1 or data.get("sub") != LIST_SUB:
        raise SystemExit("[검증 실패] h1/sub 문구가 확정 문구와 다릅니다.")
    if len(LIST_TITLE) > MAX_TITLE_LEN:
        raise SystemExit(f"[검증 실패] 목록 <title>이 {MAX_TITLE_LEN}자를 넘습니다.")
    items = data.get("items") or []
    if len(items) != 10:
        raise SystemExit(f"[검증 실패] items는 10개여야 하는데 {len(items)}개입니다.")
    for key in ("basis_date", "updated_at"):
        if not DATE_RE.match(str(data.get(key) or "")):
            raise SystemExit(f"[검증 실패] {key} 형식 오류: {data.get(key)!r}")
    basis_day = date.fromisoformat(str(data["updated_at"]))
    if data["basis_date"] != data["updated_at"]:
        raise SystemExit("[검증 실패] basis_date와 updated_at이 다릅니다.")
    for i, it in enumerate(items):
        validate_item(it, i + 1, basis_day)
    ranks = [it["rank"] for it in items]
    if ranks != list(range(1, 11)):
        raise SystemExit(f"[검증 실패] rank는 1~10 순서여야 합니다: {ranks}")
    slugs = [it["slug"] for it in items]
    if len(set(slugs)) != len(slugs):
        raise SystemExit(f"[검증 실패] slug 중복: {slugs}")
    names = [it["name"] for it in items]
    if len(set(names)) != len(names):
        raise SystemExit(f"[검증 실패] 혜택명 중복: {names}")
    cats = {it["category"] for it in items}
    if cats != set(CATEGORIES):
        raise SystemExit(f"[검증 실패] 5개 카테고리(편의점·카페·배달·생필품·마트)를 모두 넣어야 합니다: {sorted(cats)}")


def validate_list_html(text: str, data: dict) -> None:
    hub_cta.assert_alert_sheet(text, "/deal/")
    hub_cta.assert_aeo_qa(text, "/deal/", '<ol class="deal-list"')
    basis = fmt_date(data["updated_at"])
    expected_title = LIST_SEO_TITLE
    if title_of(text) != expected_title or len(title_of(text)) > MAX_TITLE_LEN:
        raise SystemExit(f"[검증 실패] 목록 <title>이 예상과 다르거나 40자를 넘습니다: {title_of(text)!r}")
    for kw in ("1+1", "특가", "편의점", "카페", "배달", "피넛Pick"):
        if kw not in expected_title:
            raise SystemExit(f"[검증 실패] 목록 <title>에 핵심 키워드({kw})가 빠졌습니다: {expected_title!r}")
    if f'<link rel="canonical" href="{DEAL_URL}">' not in text:
        raise SystemExit("[검증 실패] 목록 canonical 오류.")
    desc = meta_description_of(text)
    if not (LIST_META_DESC_MIN <= len(desc) <= LIST_META_DESC_MAX):
        raise SystemExit(
            f"[검증 실패] 목록 meta description이 {len(desc)}자로 {LIST_META_DESC_MIN}~{LIST_META_DESC_MAX}자 범위를 벗어났습니다: {desc!r}"
        )
    if "…" in desc:
        raise SystemExit("[검증 실패] 목록 meta description이 '…'로 잘렸습니다.")
    for kw in ("편의점 1+1", "카페 반값", "오늘의 특가", "배달 할인", "매일 07:00 업데이트", "GS25", "CU", "스타벅스", "배달의민족"):
        if kw not in desc:
            raise SystemExit(f"[검증 실패] 목록 meta description에 '{kw}'가 빠졌습니다: {desc!r}")
    if meta_content(text, "og:title") != expected_title or meta_content(text, "twitter:title") != expected_title:
        raise SystemExit("[검증 실패] 목록 og:title·twitter:title이 <title>과 다릅니다.")
    if meta_content(text, "og:description") != desc or meta_content(text, "twitter:description") != desc:
        raise SystemExit("[검증 실패] 목록 og:description·twitter:description이 description과 다릅니다.")
    if meta_content(text, "og:url") != DEAL_URL or meta_content(text, "og:type") != "website":
        raise SystemExit("[검증 실패] 목록 og:url·og:type 오류.")
    if meta_content(text, "og:image") != og_image_url(data) or meta_content(text, "twitter:image") != og_image_url(data):
        raise SystemExit("[검증 실패] 목록 og:image가 og-deal.png 주소와 다릅니다.")
    if meta_content(text, "twitter:card") != "summary_large_image":
        raise SystemExit("[검증 실패] 목록 twitter:card 오류.")
    graph = jsonld_graph_of(text, "목록 페이지")
    types = [n.get("@type") for n in graph]
    if types.count("ItemList") != 1:
        raise SystemExit("[검증 실패] 목록 JSON-LD에 ItemList가 정확히 1개여야 합니다.")
    itemlist = next(n for n in graph if n.get("@type") == "ItemList")
    if itemlist.get("numberOfItems") != 10 or len(itemlist.get("itemListElement") or []) != 10:
        raise SystemExit("[검증 실패] 목록 ItemList 항목이 10개가 아닙니다.")
    positions = [e.get("position") for e in itemlist["itemListElement"]]
    if positions != list(range(1, 11)):
        raise SystemExit(f"[검증 실패] 목록 ItemList position이 1~10이 아닙니다: {positions}")
    urls = [e.get("url") for e in itemlist["itemListElement"]]
    for it in data["items"]:
        if f"{DEAL_URL}{it['slug']}/" not in urls:
            raise SystemExit(f"[검증 실패] 목록 ItemList에 {it['slug']} URL이 없습니다.")
    faq_nodes = [n for n in graph if n.get("@type") == "FAQPage"]
    if len(faq_nodes) != 1 or len(faq_nodes[0].get("mainEntity") or []) != 3:
        raise SystemExit("[검증 실패] 목록 JSON-LD에 FAQPage(3문항)가 정확히 1개여야 합니다.")
    faq_text = json.dumps(faq_nodes[0], ensure_ascii=False)
    for kw in ("GS25", "CU", "편의점 1+1", "카페 반값", "배달 할인", "07:00"):
        if kw not in faq_text:
            raise SystemExit(f"[검증 실패] 목록 FAQPage JSON-LD에 키워드({kw})가 빠졌습니다.")
    crumbs = [n for n in graph if n.get("@type") == "BreadcrumbList"]
    if len(crumbs) != 1 or len(crumbs[0].get("itemListElement") or []) != 2:
        raise SystemExit("[검증 실패] 목록 JSON-LD에 BreadcrumbList(2단계)가 없습니다.")
    page_nodes = [n for n in graph if n.get("@type") == "CollectionPage"]
    if len(page_nodes) != 1 or page_nodes[0].get("dateModified") != data["updated_at"]:
        raise SystemExit("[검증 실패] 목록 CollectionPage dateModified가 updated_at과 다릅니다.")
    if (page_nodes[0].get("publisher") or {}).get("@id") != ORG_ID or (page_nodes[0].get("author") or {}).get("@id") != ORG_ID:
        raise SystemExit("[검증 실패] 목록 CollectionPage publisher/author가 Organization을 가리키지 않습니다.")
    if not any(n.get("@type") == "Organization" and n.get("@id") == ORG_ID for n in graph):
        raise SystemExit("[검증 실패] 목록 JSON-LD에 Organization 노드가 없습니다.")
    if text.count("<h1") != 1 or f"<h1>{esc(LIST_H1)}</h1>" not in text or f'<p class="hero-sub">{esc(LIST_SUB)}</p>' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 중앙 텍스트 헤더(h1 1개·부제)가 없습니다.")
    if text.count(TOP_EVENT_LINK_HTML) != 1:
        raise SystemExit("[검증 실패] 목록 페이지 상단 '무료 기프티콘 이벤트 보기' 링크가 정확히 1개가 아닙니다.")
    if not (text.find("</section>") < text.find(TOP_EVENT_LINK_HTML) < text.find('<ol class="deal-list"')):
        raise SystemExit("[검증 실패] 목록 페이지 상단 이벤트 링크 위치가 히어로 아래·첫 카드 위가 아닙니다.")
    if 'id="liveDate"' not in text or "Date.now()+9*3600000" not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 KST 자정 날짜 자동 전환 스크립트(#liveDate)가 없습니다.")
    body_text = hub_cta.strip_alert_sheet(text)  # 전 페이지 공용 팝업(☕ 문구 포함)은 목록 본문이 아니므로 제외
    if "🍜" in body_text or "☕" in body_text:
        raise SystemExit("[검증 실패] 목록 페이지에 이모지 배너 문구가 들어 있습니다.")
    for it in data["items"]:
        if f'href="/deal/{it["slug"]}/"' not in text:
            raise SystemExit(f'[검증 실패] 목록 페이지에 링크가 없습니다: href="/deal/{it["slug"]}/"')
        if f'<span class="cat-badge {CAT_CLASS[it["category"]]}">{esc(it["category"])}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 카테고리 배지가 없습니다: {it['slug']}")
        if f'<span class="deal-period">{esc(it["period"])}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 기간 표시가 없습니다: {it['slug']}")
        if f'<span class="deal-chip">{esc(it["chip"])}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 가격·할인율 칩이 없습니다: {it['slug']}")
        if f'<span class="deal-name">{esc(it["name"])}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 혜택명이 없습니다: {it['slug']}")
    assert_shared_shell(text, "목록 페이지")
    assert_legal_footer(text, "목록 페이지")
    hub_cta.assert_mix(text, "deal", "목록 페이지", list_page=True)
    if 'class="faqbox"' in text or '<summary>자주 묻는 질문</summary>' in text:
        raise SystemExit("[검증 실패] 목록 페이지에 화면용 FAQ 박스가 남아 있습니다(푸터 FAQ 링크만).")
    if "이용안내" in text:
        raise SystemExit("[검증 실패] 목록 페이지에 이용안내가 들어 있습니다.")


def validate_detail_html(text: str, data: dict, it: dict) -> None:
    hub_cta.assert_alert_sheet(text, f"/deal/{it.get('slug')}/")
    slug = it["slug"]
    page_url = f"{DEAL_URL}{slug}/"
    expected_title = f"{it['name']} · 오늘의 특가"
    if title_of(text) != expected_title or len(title_of(text)) > MAX_TITLE_LEN:
        raise SystemExit(f"[검증 실패] {slug}: 상세 <title>이 예상과 다르거나 40자를 넘습니다: {title_of(text)!r}")
    if f'<link rel="canonical" href="{page_url}">' not in text:
        raise SystemExit(f"[검증 실패] {slug}: canonical 오류.")
    desc = meta_description_of(text)
    if desc != f"{it['name']}. {it['meta_tail']}":
        raise SystemExit(f"[검증 실패] {slug}: meta description이 혜택명+meta_tail과 다릅니다: {desc}")
    if len(esc(desc)) > MAX_META_DESC or "…" in desc:
        raise SystemExit(f"[검증 실패] {slug}: meta description 길이·절단 오류({len(esc(desc))}자).")
    if meta_content(text, "og:title") != expected_title or meta_content(text, "twitter:title") != expected_title:
        raise SystemExit(f"[검증 실패] {slug}: og:title·twitter:title이 <title>과 다릅니다.")
    if meta_content(text, "og:url") != page_url or meta_content(text, "og:type") != "article":
        raise SystemExit(f"[검증 실패] {slug}: og:url·og:type 오류.")
    if meta_content(text, "og:image") != og_image_url(data) or meta_content(text, "twitter:image") != og_image_url(data):
        raise SystemExit(f"[검증 실패] {slug}: og:image가 og-deal.png 주소와 다릅니다.")
    graph = jsonld_graph_of(text, slug)
    arts = [n for n in graph if n.get("@type") == "Article"]
    if len(arts) != 1:
        raise SystemExit(f"[검증 실패] {slug}: JSON-LD Article이 정확히 1개여야 합니다.")
    art = arts[0]
    if art.get("headline") != it["name"] or art.get("dateModified") != data["updated_at"]:
        raise SystemExit(f"[검증 실패] {slug}: Article headline/dateModified 오류.")
    if art.get("isBasedOn") != it["source_url"] or (art.get("citation") or {}).get("url") != it["source_url"]:
        raise SystemExit(f"[검증 실패] {slug}: Article isBasedOn/citation이 source_url과 다릅니다.")
    if (art.get("publisher") or {}).get("@id") != ORG_ID or (art.get("author") or {}).get("@id") != ORG_ID:
        raise SystemExit(f"[검증 실패] {slug}: Article publisher/author가 Organization을 가리키지 않습니다.")
    crumbs = [n for n in graph if n.get("@type") == "BreadcrumbList"]
    if len(crumbs) != 1 or len(crumbs[0].get("itemListElement") or []) != 3:
        raise SystemExit(f"[검증 실패] {slug}: JSON-LD BreadcrumbList(3단계)가 없습니다.")
    if not any(n.get("@type") == "Organization" and n.get("@id") == ORG_ID for n in graph):
        raise SystemExit(f"[검증 실패] {slug}: JSON-LD Organization 노드가 없습니다.")
    if f'<h1 class="deal-title">{esc(it["name"])}</h1>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 상세 혜택명 h1이 없습니다.")
    if f'<p class="deal-lead">{esc(it["summary"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 핵심 요약(deal-lead)이 없습니다.")
    if f'<span class="deal-chip is-lg">{esc(it["chip"])}</span>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 강조 칩이 없습니다.")
    if f'<p class="deal-box-price">{esc(it["price"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 혜택·가격 줄이 없습니다.")
    if f'<p class="deal-box-benefit">{esc(it["benefit"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 혜택·가격 설명이 없습니다.")
    if f'<div class="fact"><dt>이용 조건·기간</dt><dd>{esc(it["condition"])}<span class="sub">{esc(it["period_full"])}</span></dd></div>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 이용 조건·기간(1~2줄)이 없습니다.")
    if f'<div class="fact"><dt>이용처</dt><dd>{esc(it["where"])}</dd></div>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 이용처가 없습니다.")
    dts = re.findall(r"<dt>(.*?)</dt>", text)
    if dts != ["이용 조건·기간", "이용처"]:
        raise SystemExit(f"[검증 실패] {slug}: <dt> 항목이 예상과 다릅니다: {dts}")
    if "출처" in "".join(dts) or "<dt>출처</dt>" in text:
        raise SystemExit(f"[검증 실패] {slug}: 화면에 출처 줄이 남아 있습니다.")
    for p in it["story"]:
        if f"<p>{esc(p)}</p>" not in text:
            raise SystemExit(f"[검증 실패] {slug}: 매거진 톤 설명 문단이 빠졌습니다.")
    if f'<p class="story-tip"><b>한 줄 팁</b>{esc(it["tip"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 한 줄 팁이 없습니다.")
    if '<a class="back" href="/deal/">← 오늘의 특가 · 1+1</a>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 목록으로 가는 뒤로가기 링크가 없습니다.")
    if f'<span class="rank-pill{" is-top" if int(it["rank"]) <= 3 else ""}">TOP {esc(it["rank"])}</span>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 순위 배지가 없습니다.")
    if f'<span class="cat-badge {CAT_CLASS[it["category"]]}">{esc(it["category"])}</span>' not in text:
        raise SystemExit(f"[검증 실패] {slug}: 카테고리 배지가 없습니다.")
    assert_shared_shell(text, slug)
    assert_legal_footer(text, slug)
    hub_cta.assert_mix(text, "deal", slug)
    if "이용안내" in text:
        raise SystemExit(f"[검증 실패] {slug}: 이용안내가 들어 있습니다.")


def write_pages(data: dict) -> tuple[list[Path], dict]:
    """deal/ 폴더를 새로 쓰되, 최신 10개에서 밀려난 상세 페이지는 90일 아카이브로 유지한다."""
    DEAL_DIR.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    list_html = build_list_page(data)
    list_path = DEAL_DIR / "index.html"
    list_path.write_text(list_html, encoding="utf-8")
    written.append(list_path)
    valid_slugs: list[str] = []
    for it in data["items"]:
        slug = it["slug"]
        valid_slugs.append(slug)
        page_html = build_detail_page(data, it)
        out_dir = DEAL_DIR / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "index.html"
        out_path.write_text(page_html, encoding="utf-8")
        written.append(out_path)
    # 최신 10개에서 밀려난 상세 페이지: deal_archive.json 기준 last_seen 90일 이내는 유지(지난 회차는 상단 안내 바),
    # 90일을 넘긴 slug 폴더만 자동 삭제한다.
    archive_sync = hub_archive.sync_archive(ROOT, "deal", DEAL_DIR, valid_slugs, data["updated_at"])
    return written, archive_sync


def generate_og_deal(data: dict) -> Path | None:
    """og-deal.png — 메인·맛집·퀴즈와 같은 웜크림 #F6EDE3 공용 OG DNA + 오늘의 특가 TOP 3 요약 카드."""
    try:
        from og_render import fit_text, render_og
    except ImportError:
        return None
    palette = [("#FCEBE0", "#C2551F"), ("#E8ECFF", "#4353C6"), ("#E2F5EE", "#197C59")]
    cards = []
    for idx, it in enumerate(data["items"][:3]):
        bg, fg = palette[idx]
        cards.append(dict(
            badge=f"TOP {it['rank']}",
            tag=it["category"],
            name=fit_text(it["name"], size=25, max_px=354),
            sub=fit_text(it["chip"], size=18, max_px=354),
            badge_bg=bg,
            badge_fg=fg,
        ))
    out = ROOT / "og-deal.png"
    render_og(
        out,
        line1="오늘 챙길 알짜 할인",
        line2="오늘의 특가 · 1+1 TOP 10",
        subs=["편의점 1+1 · 카페 할인 · 배달 · 마트 핫딜", "매일 갱신 · 앱·매장에서 한 번 더 확인"],
        url="peanutpick.com/deal",
        cards=cards,
    )
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick — 오늘의 특가 · 1+1 TOP 10 정적 페이지 빌드")
    ap.add_argument("--check", action="store_true", help="파일을 쓰지 않고 deal.json·생성 HTML 검증만 한다")
    args = ap.parse_args()

    data = json.loads(DEAL_JSON.read_text(encoding="utf-8"))
    validate_data(data)
    list_html = build_list_page(data)
    validate_list_html(list_html, data)
    for it in data["items"]:
        detail_html = build_detail_page(data, it)
        validate_detail_html(detail_html, data, it)

    if args.check:
        # 아카이브 파일이 이미 있으면 형식·현재 10개 기록도 확인한다(시드 생성 전에는 아직 없어도 통과).
        if hub_archive.archive_path(ROOT, "deal").exists():
            arc = hub_archive.load_archive(ROOT, "deal")
            missing = [it["slug"] for it in data["items"] if it["slug"] not in arc["items"]]
            if missing:
                raise SystemExit(f"[검증 실패] deal_archive.json에 없는 현재 항목: {missing}")
        print(f"[build_deal] 검증 통과: {len(data['items'])}개 항목 · 기준일 {data['basis_date']}")
        return 0

    written, archive_sync = write_pages(data)
    og_path = generate_og_deal(data)
    if og_path:
        written.append(og_path)
    if not hub_archive.archive_path(ROOT, "deal").exists():
        raise SystemExit("[검증 실패] deal_archive.json이 생성되지 않았습니다.")
    print(f"[build_deal] 생성 완료 {len(written)}개 파일 (기준일 {data['basis_date']} · 갱신일 {data['updated_at']})")
    print(
        f"[build_deal] 아카이브: 유지 {len(archive_sync['kept'])} · 만료 삭제 {len(archive_sync['removed'])} · "
        f"안내 바 {len(archive_sync['banners_added'])} · 전체 {archive_sync['total']}"
    )
    for p in written:
        print(f"  - {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
