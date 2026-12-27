#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛pick — 「오늘의 카페·빵집 TOP 10」 정적 페이지 빌드 스크립트

`cafe.json`(오늘 기준 서울·수도권 5곳 + 지방 5곳 카페·빵집 10곳)을 읽어 아래 정적 SSR HTML을 생성합니다.
JavaScript 없이도 검색엔진·AI 봇이 전체 내용을 읽을 수 있습니다.

  - cafe/index.html          : 목록 페이지 (순위 · 상호 · 지역 배지 · › 만 있는 초심플 1열 리스트)
  - cafe/{slug}/index.html   : 매장별 상세 페이지 10개 (한 줄 소개 → 화제 이유 → 핵심 포인트 → 기본 정보)
  - og-cafe.png              : 목록·상세 공용 OG 이미지 (1200x630, 메인 og-image.png DNA)

사용 예:
  python3 today-jupjup/build_cafe.py
  python3 today-jupjup/build_cafe.py --check   # 생성 없이 검증만
"""

from __future__ import annotations

import argparse
import html
import hub_archive
import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = "https://peanutpick.com"
CAFE_PATH = "/cafe/"
CAFE_URL = SITE + CAFE_PATH
CAFE_JSON = ROOT / "cafe.json"
CAFE_DIR = ROOT / "cafe"
OG_IMAGE_BASE = SITE + "/og-cafe.png"
OG_IMAGE_ALT = "오늘의 카페·빵집 TOP 10 · 광고·협찬 0건 매일 새로 뜨는 카페·빵집"
# GEO·신뢰 신호 — 메인 index.html의 Organization/WebSite와 같은 @id, RSS 피드 alternate 링크
ORG_ID = SITE + "/#organization"
SITE_ID = SITE + "/#website"
RSS_URL = SITE + "/rss.xml"
RSS_LINK_TAG = f'<link rel="alternate" type="application/rss+xml" title="피넛pick" href="{RSS_URL}">'
OG_FONT_CANDIDATES = (
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
)
MAX_META_DESC = 80
FRESH_DAYS = 14
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAP_URL_RE = re.compile(r"^https://map\.naver\.com/p/entry/place/\d+$")
AREA_GROUPS = ("capital", "regional")
REQUIRED_ITEM_KEYS = (
    "rank", "slug", "name", "region", "area_group", "category", "signature",
    "price_range", "summary", "reason", "points", "meta_tail", "source_name",
    "source_url", "source_date", "verified",
)

# 목록 페이지 상단 라이브 표시(#liveDate)의 날짜를 브라우저에서 오늘 KST 날짜(YYYY.MM.DD)로 맞춘다.
# 자정(KST)을 지나 오전 수집 전이어도 화면에는 항상 오늘 날짜가 뜬다. SEO용 <title>·<meta>·JSON-LD 날짜는 그대로 둔다.
KST_LIVE_DATE_SCRIPT = (
    "<script>(function(){var e=document.getElementById('liveDate');if(!e)return;"
    "function p(n){return (n<10?'0':'')+n;}"
    "function u(){var t=new Date(Date.now()+9*3600000);"
    "e.textContent=t.getUTCFullYear()+'.'+p(t.getUTCMonth()+1)+'.'+p(t.getUTCDate())+' 실시간 집계';}"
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

CAFE_CSS = """
  :root {
    --ground: #F6EDE3; --card: #FFFFFF; --line: #EBDED0; --text: #18181B; --text-2: #4B443D; --quiet: #75695E;
    --accent: #EA7842; --accent-deep: #D9642C; --accent-soft: #FCE9DC; --accent-ink: #A64A17;
    --radius-card: 18px;
  }
  *, *::before, *::after { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  html, body { margin: 0; padding: 0; }
  body { background: var(--ground); color: var(--text); font-family: Pretendard, "Pretendard Variable", system-ui, -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif; font-size: 15px; line-height: 1.5; word-break: keep-all; overflow-wrap: break-word; -webkit-font-smoothing: antialiased; }
  h1, h2, p, ol, ul, dl, dt, dd { margin: 0; }
  .glyph { width: 20px; height: 20px; flex: none; }
  .wrap { width: 100%; max-width: 720px; margin: 0 auto; padding: max(12px, env(safe-area-inset-top)) 16px calc(30px + env(safe-area-inset-bottom)); display: flex; flex-direction: column; gap: 14px; }
  @media (min-width: 760px) { .wrap { padding: 26px 24px calc(40px + env(safe-area-inset-bottom)); gap: 18px; } }

  /* 상단: 뒤로가기(주황) + 우측 공유·앱 설치 (한 줄 고정) */
  .top { display: flex; align-items: center; justify-content: space-between; flex-wrap: nowrap; gap: 8px; }
  .back { display: inline-flex; align-items: center; min-height: 30px; padding-right: 2px; color: #EA7842; font-size: 12.5px; font-weight: 800; letter-spacing: -0.01em; white-space: nowrap; text-decoration: none; }
  .back:hover { color: var(--accent-deep); text-decoration: underline; text-underline-offset: 3px; }
  .top-side { display: flex; align-items: center; justify-content: flex-end; gap: 6px; flex: none; }
  .share-btn { display: inline-flex; align-items: center; justify-content: center; gap: 4px; min-height: 30px; padding: 0 9px; border: 1px solid var(--line); border-radius: 999px; background: var(--card); color: var(--text); font: inherit; font-size: 12px; font-weight: 700; white-space: nowrap; cursor: pointer; -webkit-user-select: none; user-select: none; -webkit-tap-highlight-color: transparent; transition: transform 120ms ease-out, background-color 160ms ease, color 160ms ease, border-color 160ms ease; }
  .share-btn:active { transform: scale(.96); }
  .share-btn:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }
  .share-btn .glyph { width: 13px; height: 13px; }
  .share-btn.is-copied { background: #FFF2EA; color: #C2410C; border-color: #FDBA8C; }
  .install-btn { display: inline-flex; align-items: center; justify-content: center; gap: 4px; min-height: 30px; padding: 0 9px; border: 1px solid #C2410C; border-radius: 999px; background: #C2410C; color: #FFFFFF; font: inherit; font-size: 12px; font-weight: 700; letter-spacing: -0.01em; white-space: nowrap; cursor: pointer; -webkit-user-select: none; user-select: none; -webkit-tap-highlight-color: transparent; transition: transform 120ms ease-out, background-color 160ms ease, color 160ms ease, border-color 160ms ease; }
  .install-btn .glyph { width: 13px; height: 13px; }
  .install-btn:active { transform: scale(.96); }
  .install-btn:focus-visible { outline: 2px solid #C2410C; outline-offset: 2px; }
  @media (max-width: 380px) { .top { gap: 6px; } .back { font-size: 12px; } .share-btn { padding: 0 8px; } .install-btn { padding: 0 8px; font-size: 11.5px; } }
  @media (prefers-reduced-motion: reduce) { .share-btn, .install-btn, .row, .map-cta, .cta-btn { transition: none; } }

  /* 히어로 */
  .hero { padding: 6px 2px 2px; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 6px; }
  .hero-logo { display: inline-flex; line-height: 0; text-decoration: none; }
  .hero-logo img { display: block; height: 18px; width: auto; }
  .hero h1 { font-size: 27px; font-weight: 900; letter-spacing: -0.03em; line-height: 1.22; }
  @media (min-width: 760px) { .hero h1 { font-size: 32px; } }
  .hero-sub { display: inline-flex; align-items: center; justify-content: center; gap: 7px; font-size: 13.5px; font-weight: 600; color: var(--quiet); }
  .hero-desc { max-width: 580px; margin: 2px auto 0; font-size: 13.5px; line-height: 1.6; color: var(--text-2); text-wrap: balance; }
  @keyframes livePulse { 0%, 100% { opacity: 1; box-shadow: 0 0 0 0 rgba(234,88,12,.45); } 50% { opacity: .45; box-shadow: 0 0 0 5px rgba(234,88,12,0); } }
  .live-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--accent); display: inline-block; animation: livePulse 1.8s ease-in-out infinite; }
  @media (prefers-reduced-motion: reduce) { .live-dot { animation: none; } }

  /* 순위 배지 (1~3위 주황 배지도 글자 정중앙) */
  .rank { flex: none; display: grid; place-items: center; width: 30px; height: 30px; padding: 0; text-align: center; border-radius: 10px; background: var(--accent-soft); color: var(--accent-ink); font-size: 13.5px; font-weight: 800; line-height: 1; font-variant-numeric: tabular-nums; }
  .rank.is-top { background: var(--accent); color: #18181B; }

  /* 목록 페이지 (/cafe/) — 순위 · 상호 · 지역 배지 · › */
  .list { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  .row { display: flex; align-items: center; gap: 10px; min-height: 60px; padding: 10px 12px; background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); color: inherit; text-decoration: none; -webkit-tap-highlight-color: transparent; transition: transform 120ms ease-out, border-color 160ms ease, box-shadow 160ms ease; }
  .row:hover { border-color: #F3B590; box-shadow: 0 4px 14px rgb(234 120 66 / .10); }
  .row:active { transform: scale(.99); }
  .row:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .row-main { flex: 1 1 auto; min-width: 0; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; }
  .row-name { font-size: 16px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.35; }
  .region-badge { display: inline-flex; align-items: center; min-height: 22px; padding: 0 8px; border-radius: 999px; background: var(--accent-soft); color: var(--accent-ink); font-size: 11.5px; font-weight: 700; white-space: nowrap; line-height: 1; }
  .chev { flex: none; margin-left: auto; color: #B9AA9B; font-size: 24px; font-weight: 600; line-height: 1; padding-bottom: 2px; }

  /* 매장 상세 페이지 (/cafe/{slug}/) */
  .detail { display: flex; flex-direction: column; gap: 12px; }
  .detail-head { position: relative; overflow: hidden; display: flex; flex-direction: column; gap: 10px; padding: 24px 22px 22px; background: #FAF4EE; border: 1px solid #EFE2D4; border-radius: 22px; }
  .detail-head::before { content: ""; position: absolute; right: -48px; top: -54px; width: 170px; height: 170px; border-radius: 50%; background: #F7DFCE; pointer-events: none; }
  .detail-head::after { content: ""; position: absolute; right: -22px; bottom: -68px; width: 150px; height: 150px; border-radius: 50%; background: #FBECE1; pointer-events: none; }
  .detail-wm { position: absolute; right: 20px; bottom: 8px; font-size: 72px; font-weight: 900; line-height: 1; letter-spacing: -0.04em; color: #F0D8C6; pointer-events: none; z-index: 1; font-variant-numeric: tabular-nums; }
  .detail-badges, .detail-title, .detail-kicker, .detail-summary, .detail-bar { position: relative; z-index: 2; }
  .detail-badges { display: flex; align-items: center; gap: 8px; }
  .rank-pill { display: inline-flex; align-items: center; min-height: 26px; padding: 0 11px; border-radius: 999px; background: var(--accent-soft); color: var(--accent-ink); font-size: 12px; font-weight: 800; letter-spacing: 0.01em; line-height: 1; }
  .rank-pill.is-top { background: var(--accent); color: #18181B; }
  .cat-badge { display: inline-flex; align-items: center; min-height: 22px; padding: 0 8px; border-radius: 999px; background: var(--accent-soft); color: var(--accent-ink); font-size: 11.5px; font-weight: 700; white-space: nowrap; line-height: 1; }
  .detail-title { font-size: 26px; font-weight: 900; letter-spacing: -0.03em; line-height: 1.25; text-wrap: balance; padding-right: 76px; }
  @media (min-width: 760px) { .detail-title { font-size: 30px; } .detail-head { padding: 28px 28px 26px; } .detail-wm { font-size: 92px; right: 26px; bottom: 10px; } }
  .detail-kicker { font-size: 12px; font-weight: 800; color: var(--quiet); letter-spacing: 0.01em; line-height: 1.3; margin-top: 2px; }
  .detail-summary { font-size: 14.5px; line-height: 1.65; color: var(--text-2); max-width: 92%; }
  .detail-bar { width: 38px; height: 4px; border-radius: 999px; background: var(--accent); margin-top: 2px; }
  .facts { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); padding: 2px 16px; display: flex; flex-direction: column; }
  .fact { padding: 13px 0; display: flex; flex-direction: column; gap: 4px; }
  .fact + .fact { border-top: 1px solid var(--line); }
  .fact dt { font-size: 12px; font-weight: 800; color: var(--quiet); letter-spacing: 0.01em; }
  .fact dd { font-size: 14px; line-height: 1.65; color: var(--text); }
  .pt { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 4px; }
  .pt li { position: relative; padding-left: 14px; }
  .pt li::before { content: ""; position: absolute; left: 0; top: 0.62em; width: 6px; height: 6px; border-radius: 50%; background: var(--accent); }
  .fact dd .sub { display: block; margin-top: 2px; color: var(--quiet); font-size: 13px; }

  /* 브랜드 유입 CTA 카드 (광고·팝업 없음, 1장) */
  .cta { display: flex; flex-direction: column; align-items: center; gap: 10px; margin-top: 4px; padding: 18px 16px 16px; background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); text-align: center; }
  .cta-text { font-size: 15px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.45; color: var(--text); }
  .cta-btn { display: inline-flex; align-items: center; justify-content: center; min-height: 44px; padding: 0 18px; border-radius: 999px; background: var(--accent); color: #18181B; font-size: 14px; font-weight: 800; letter-spacing: -0.01em; text-decoration: none; transition: transform 120ms ease-out, background-color 160ms ease; }
  .cta-btn:hover { background: var(--accent-deep); }
  .cta-btn:active { transform: scale(.98); }
  .cta-btn:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }

  /* 5탭 상단 내비게이션 (이벤트 · 이슈 · 실검 · 맛집 · 카페, 모바일 1줄 맞춤) */
  .cross { display: flex; align-items: center; justify-content: center; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; gap: 4px; margin: 0 0 2px; padding: 0; }
  .cross::-webkit-scrollbar { display: none; }
  .cross a { display: inline-flex; align-items: center; justify-content: center; min-height: 30px; padding: 0 10px; border: 1px solid var(--line); border-radius: 999px; background: var(--card); font-size: 12px; font-weight: 700; line-height: 1; color: var(--text-2); text-decoration: none; white-space: nowrap; flex-shrink: 0; transition: border-color .15s, color .15s, background .15s; }
  .cross a:hover { color: var(--accent-ink); border-color: var(--accent); background: var(--accent-soft); }
  .cross a:active { transform: scale(.97); background: var(--accent-soft); }
  .cross a[aria-current="page"] { color: var(--accent-ink); border-color: var(--accent); background: var(--accent-soft); }
  .cross a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  /* 자주 묻는 질문(접힘) — FAQPage JSON-LD와 같은 문항을 화면에도 노출 */
  .faqbox { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); }
  .faqbox summary { list-style: none; cursor: pointer; padding: 12px 16px; display: flex; align-items: center; justify-content: center; gap: 6px; font-size: 12.5px; font-weight: 700; color: var(--quiet); -webkit-user-select: none; user-select: none; -webkit-tap-highlight-color: transparent; }
  .faqbox summary::-webkit-details-marker { display: none; }
  .faqbox summary::after { content: "▾"; font-size: 10px; color: var(--quiet); transition: transform .18s ease; }
  .faqbox[open] summary::after { transform: rotate(180deg); }
  .faqbox summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--radius-card); }
  .faqbox-body { padding: 12px 16px 16px; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 10px; }
  .faqbox-body h3 { margin: 0; font-size: 13px; font-weight: 800; line-height: 1.5; color: var(--text); }
  .faqbox-body p { font-size: 13px; line-height: 1.65; color: var(--quiet); }
  @media (prefers-reduced-motion: reduce) { .faqbox summary::after { transition: none; } }

  /* 푸터 (초심플 2줄 미니멀) */
  .foot { display: flex; flex-direction: column; gap: 4px; padding: 8px 2px 0; text-align: center; font-size: 12.5px; line-height: 1.55; color: var(--quiet); }
  .foot-brand { margin: 0; line-height: 0; }
  .foot-logo { height: 20px; width: auto; display: block; margin: 0 auto 2px; opacity: .82; }
  .foot a { color: inherit; text-decoration: underline; text-underline-offset: 2px; }
  @media (max-width: 340px) { .foot-links { font-size: 11.5px; } }

  /* hidden 속성이 있으면 항상 숨김 — .install-btn(display:inline-flex)·.install-steps(display:flex) 같은 author display 규칙보다 우선 */
  [hidden] { display: none !important; }
  /* 앱 설치 안내 시트 (iOS/미지원 브라우저 2단계 · 모바일 바텀 시트 / 760px 이상 중앙 카드) */
  .install-sheet[hidden] { display: none !important; }
  .install-sheet {
    position: fixed; inset: 0; z-index: 60;
    display: flex; align-items: flex-end; justify-content: center;
    background: rgb(15 23 42 / .48);
  }
  .install-sheet-card {
    position: relative; width: 100%; max-width: 480px;
    padding: 18px 18px calc(16px + env(safe-area-inset-bottom));
    border-radius: 22px 22px 0 0;
    background: #FFFFFF; color: #18181B;
    box-shadow: 0 -8px 30px rgb(15 23 42 / .18);
    text-align: left;
  }
  .install-sheet-card:focus { outline: none; }
  .install-sheet-x {
    position: absolute; top: 12px; right: 12px; z-index: 1;
    display: inline-flex; align-items: center; justify-content: center;
    width: 32px; height: 32px; padding: 0; border: 0; border-radius: 999px;
    background: #F3F4F6; color: #6B7078;
    font: inherit; font-size: 13px; line-height: 1; cursor: pointer;
  }
  .install-sheet-x:active { transform: scale(.94); }
  .install-sheet-head { display: flex; align-items: center; gap: 12px; padding-right: 38px; }
  .install-sheet-icon { flex: none; display: block; width: 44px; height: 44px; border-radius: 11px; }
  .install-sheet-titles { min-width: 0; }
  .install-sheet-title { margin: 0; font-size: 16.5px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.3; color: #18181B; }
  .install-sheet-sub { margin: 3px 0 0; font-size: 12px; font-weight: 500; color: #6B7078; line-height: 1.4; }
  .install-steps { list-style: none; margin: 16px 0 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  .install-step { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 14px; background: #F6F7F9; }
  .install-step-num {
    flex: none; display: inline-flex; align-items: center; justify-content: center;
    width: 20px; height: 20px; border-radius: 999px;
    background: #18181B; color: #FFFFFF; font-size: 11px; font-weight: 800; line-height: 1;
  }
  .install-step-ico {
    flex: none; display: inline-flex; align-items: center; justify-content: center;
    width: 30px; height: 30px; border-radius: 9px;
    background: #FFFFFF; color: #18181B;
  }
  .install-step-ico .glyph { width: 17px; height: 17px; }
  .install-step-txt { min-width: 0; font-size: 13px; font-weight: 600; line-height: 1.4; color: #18181B; }
  .install-step-txt b { font-weight: 800; }
  .install-arrow-hint { margin: 10px 0 0; text-align: center; font-size: 11.5px; font-weight: 600; color: #9AA0A8; line-height: 1.4; }
  .install-sheet-ok {
    display: block; width: 100%; min-height: 44px; margin-top: 14px; padding: 0 12px;
    border: 0; border-radius: 14px; background: #C2410C; color: #FFFFFF;
    font: inherit; font-size: 14px; font-weight: 800; cursor: pointer;
  }
  .install-sheet-ok:active { transform: scale(.98); }
  .install-sheet-x:focus-visible { outline: 2px solid #18181B; outline-offset: 2px; }
  .install-sheet-ok:focus-visible { outline: 2px solid #C2410C; outline-offset: 2px; }
  @media (min-width: 760px) {
    .install-sheet { align-items: center; padding: 20px; }
    .install-sheet-card { max-width: 380px; border-radius: 20px; padding: 20px; box-shadow: 0 18px 50px rgb(15 23 42 / .28); }
  }
  @media (prefers-reduced-motion: reduce) {
    .install-sheet-x, .install-sheet-ok { transition: none; }
  }
"""


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def fmt_date(iso: str) -> str:
    """'2026-12-26' → '2026.12.26'."""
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
    for sep in (" ", "·", ",", "/", "—", "-", "("):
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


def detail_meta_description(it: dict, data: dict | None = None) -> str:
    """상세 meta description — 매장명 + 한 줄 꼬리를 완결된 문장으로 잇는다('…' 절단 없음).
    50자 미만으로 너무 짧으면 기준일·섹션명을 붙여 검색 스니펫에 쓸 내용을 채운다(80자 이하 유지)."""
    text = f"{it['name']}. {it['meta_tail']}"
    text = re.sub(r"\s+", " ", text).strip()
    if data is not None and len(esc(text)) < 52:
        tail = f" {fmt_date(data['updated_at'])} 기준 오늘의 카페·빵집 TOP 10."
        if len(esc(text + tail)) <= MAX_META_DESC:
            text += tail
    if len(esc(text)) > MAX_META_DESC:
        raise SystemExit(
            f"[검증 실패] {it['slug']}: meta description이 {len(esc(text))}자로 80자를 넘습니다: {text}"
        )
    return text


def list_meta_description(data: dict) -> str:
    basis = fmt_date(data["updated_at"])
    text = f"{basis} 기준 오늘의 카페·빵집 추천 TOP 10. 광고·협찬 0건, 서울·수도권 5곳과 지방 5곳을 매일 새로 고칩니다."
    if len(esc(text)) > MAX_META_DESC:
        text = fit_meta_description(text)
    return text


def place_type(category: str) -> str:
    """상세 JSON-LD 장소 타입 — 빵·베이커리·케이크는 Bakery, 나머지 카페는 CafeOrCoffeeShop."""
    return "Bakery" if any(k in category for k in ("베이커리", "빵", "케이크")) else "CafeOrCoffeeShop"


def cafe_faq_items(data: dict) -> list[tuple[str, str]]:
    """목록 페이지 FAQPage JSON-LD용 3문항 — cafe.json 실데이터 기반(내부 집계 방식은 언급하지 않는다)."""
    items = data["items"]
    basis = fmt_date(data["updated_at"])
    top3 = ", ".join(f"{it['rank']}위 {it['name']}({it['region']})" for it in items[:3])
    metro = sum(1 for it in items if (it.get("area_group") or "regional") == "capital")
    local = len(items) - metro
    return [
        (
            "오늘의 카페·빵집 TOP 10은 어떤 기준으로 선정하나요?",
            "광고·협찬 0건을 원칙으로 방송·언론 보도, 예약·웨이팅 순위, 오픈런·신규 팝업 같은 최근 7~14일 화제성 신호가 확인된 카페·빵집만 선별합니다. "
            f"서울·수도권 5곳과 지방 5곳(5:5)으로 지역을 나누며, 이번 목록은 수도권 {metro}곳·지방 {local}곳입니다.",
        ),
        (
            "오늘의 카페·빵집 TOP 10 1~3위는 어디인가요?",
            f"이번 목록 1~3위는 {top3}입니다. 대표 메뉴·가격대·화제 이유와 영업시간은 상세 페이지에서 확인할 수 있습니다.",
        ),
        (
            "오늘의 카페·빵집 TOP 10은 언제 업데이트되나요?",
            f"매일 오전·오후 두 차례 새로 선정해 갱신하며, 이 목록은 {basis} 기준입니다. 가격·영업시간·휴무는 바뀔 수 있으니 방문 전 매장 공식 채널에서 다시 확인하세요.",
        ),
    ]


def hub_intro(data: dict) -> str:
    """목록 히어로 아래 첫 문단 — 검색어(카페·빵집 추천)와 갱신 주기를 사람 말로 적는다."""
    items = data["items"]
    metro = sum(1 for it in items if (it.get("area_group") or "regional") == "capital")
    local = len(items) - metro
    return (
        "방송·언론 보도와 예약·웨이팅 순위, 오픈런·신규 팝업 같은 최근 화제로 사람들이 많이 찾는 "
        f"오늘의 카페·빵집을 서울·수도권 {metro}곳과 지방 {local}곳으로 나눠 추천합니다. "
        "광고·협찬은 0건이며, 매일 오전·오후 두 차례 새로 갱신합니다."
    )


def faq_box_html(faq: list[tuple[str, str]]) -> str:
    """FAQPage JSON-LD와 같은 문항을 화면에도 보여 주는 접힘 블록(자바스크립트 불필요)."""
    rows = "".join(f"\n      <h3>{esc(q)}</h3>\n      <p>{esc(a)}</p>" for q, a in faq)
    return (
        '<details class="faqbox">\n'
        '  <summary>자주 묻는 질문</summary>\n'
        f'  <div class="faqbox-body">{rows}\n  </div>\n'
        '</details>'
    )


def site_org_node() -> dict:
    """사이트 공통 Organization 노드 — 메인 index.html의 #organization과 같은 @id·내용."""
    return {
        "@type": "Organization",
        "@id": ORG_ID,
        "name": "Peanut Studio",
        "url": SITE + "/",
        "email": "peanut.minho@gmail.com",
    }


def hub_summary(data: dict) -> str:
    """AI 답변 엔진이 그대로 인용하기 좋은 한 문단 요약 — 기준일·1~3위·선정 원칙."""
    items = data["items"]
    basis = fmt_date(data["updated_at"])
    top3 = ", ".join(f"{it['rank']}위 {it['name']}({it['region']})" for it in items[:3])
    return (
        f"{basis} 기준 오늘의 카페·빵집 TOP 10은 {top3}입니다. "
        "광고·협찬 0건을 원칙으로 방송·언론 보도, 예약·웨이팅 순위, 오픈런·신규 팝업 같은 최근 화제성 신호가 확인된 서울·수도권 5곳과 지방 5곳을 골라 매일 새로 갱신합니다."
    )


def hub_webpage_nodes(data: dict, title_text: str, basis: str, summary: str) -> list[dict]:
    """/hot/·/answers/와 같은 @graph 신뢰 구조 — CollectionPage(기준일·publisher·author) + BreadcrumbList + Organization."""
    return [
        {
            "@type": "CollectionPage",
            "@id": CAFE_URL + "#webpage",
            "url": CAFE_URL,
            "name": f"{title_text} ({basis} 실시간 기준)",
            "description": summary,
            "inLanguage": "ko-KR",
            "dateModified": data["updated_at"],
            "isPartOf": {"@id": SITE_ID},
            "about": [
                {"@type": "Thing", "name": "오늘의 카페·빵집"},
                {"@type": "Thing", "name": "카페·빵집 TOP 10"},
                {"@type": "Thing", "name": "광고·협찬 0건 카페 추천"},
            ],
            "image": og_image_url(data),
            "mainEntity": {"@id": CAFE_URL + "#itemlist"},
            "breadcrumb": {"@id": CAFE_URL + "#breadcrumb"},
            "publisher": {"@id": ORG_ID},
            "author": {"@id": ORG_ID},
            "significantLink": [SITE + "/", SITE + "/cafe.json", SITE + "/llms.txt", CAFE_URL + "#itemlist"],
        },
        {
            "@type": "BreadcrumbList",
            "@id": CAFE_URL + "#breadcrumb",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "피넛pick", "item": SITE + "/"},
                {"@type": "ListItem", "position": 2, "name": title_text, "item": CAFE_URL},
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
    return f"{OG_IMAGE_BASE}?v={data['updated_at']}-3"


def head_html(*, title: str, description: str, canonical: str, og_type: str, jsonld: str, og_image: str, prefetch_for: str | None = None) -> str:
    # 목록 페이지: 현재 페이지를 뺀 나머지 4개 TOP 10 탭을 <link rel="prefetch">로 미리 받아 둔다(탭 전환 체감 속도↑)
    prefetch_html = ""
    if prefetch_for:
        prefetch_html = "\n" + "\n".join(
            f'<link rel="prefetch" href="{href}">' for slug, href, _ in CROSS_LINKS if slug != prefetch_for
        )
    return f"""<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛pick">
<link rel="canonical" href="{esc(canonical)}">{prefetch_html}
{RSS_LINK_TAG}
<meta property="og:type" content="{esc(og_type)}">
<meta property="og:site_name" content="피넛pick">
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
<style>{CAFE_CSS}</style>
{jsonld}
</head>"""


def cta_html() -> str:
    return (
        '<section class="cta" aria-label="피넛pick 이벤트">'
        '<p class="cta-text">🎁 무료 기프티콘도 챙겨가세요</p>'
        '<a class="cta-btn" href="/?ref=cafe">기프티콘 이벤트 보러 가기 →</a>'
        "</section>"
    )


# 5개 콘텐츠 허브 상단 5탭(이벤트=/hot/ · 이슈 · 실검 · 맛집 · 카페) — 목록·상세 상단
CROSS_LINKS = (
    ("events", "/hot/", "이벤트"),
    ("issue", "/issue/", "이슈"),
    ("trend", "/trend/", "실검"),
    ("food", "/food/", "맛집"),
    ("cafe", "/cafe/", "카페"),
)


def cross_links_html(current: str) -> str:
    parts = [
        f'<a href="{href}" aria-current="page">{label}</a>' if slug == current else f'<a href="{href}">{label}</a>'
        for slug, href, label in CROSS_LINKS
    ]
    return '<nav class="cross" aria-label="오늘의 콘텐츠">' + "".join(parts) + "</nav>"


def assert_cross_links(text: str, current: str, label: str) -> None:
    m = re.search(r'<nav class="cross"[^>]*>(.*?)</nav>', text, re.S)
    if not m:
        raise SystemExit(f"[검증 실패] {label}: 상단 5탭(.cross)이 없습니다.")
    found = set(re.findall(r'href="(/(?:[a-z]+/)?)"', m.group(1)))
    expected = {href for _, href, _ in CROSS_LINKS}
    if found != expected:
        raise SystemExit(f"[검증 실패] {label}: 상단 5탭 링크가 5개 섹션이 아닙니다: {sorted(found)}")
    cur_href = next(href for slug, href, _ in CROSS_LINKS if slug == current)
    if f'href="{cur_href}" aria-current="page"' not in m.group(1):
        raise SystemExit(f"[검증 실패] {label}: 현재 탭({cur_href}) aria-current 강조가 없습니다.")
    pos_cross = text.find('<nav class="cross"')
    pos_cta = text.find('<section class="cta"')
    if pos_cta < 0 or not (0 <= pos_cross < pos_cta):
        raise SystemExit(f"[검증 실패] {label}: 크로스링크가 하단 CTA 바로 위에 있지 않습니다.")
    between = text[pos_cross:pos_cta]
    if "<section" in between or "</nav>" not in between:
        raise SystemExit(f"[검증 실패] {label}: 크로스링크와 CTA 사이에 다른 블록이 있습니다.")


def footer_html() -> str:
    return """<footer class="foot">
  <p class="foot-brand"><img src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" class="foot-logo" width="395" height="80"></p>
  <p class="foot-links"><a href="/about/">소개</a> · <a href="/contact/">문의/협업</a> · <a href="/terms/">이용약관</a> · <a href="/privacy">개인정보처리방침</a></p>
</footer>"""

LEGAL_LINKS_HTML = '<p class="foot-links"><a href="/about/">소개</a> · <a href="/contact/">문의/협업</a> · <a href="/terms/">이용약관</a> · <a href="/privacy">개인정보처리방침</a></p>'
FOOT_BRAND_HTML = '<p class="foot-brand"><img src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" class="foot-logo" width="395" height="80"></p>'


def assert_legal_footer(text: str, label: str) -> None:
    """모든 페이지 푸터에 '소개 · 문의/협업 · 이용약관 · 개인정보처리방침' 한 줄이 있고 옛 privacy.html 링크가 없는지."""
    if LEGAL_LINKS_HTML not in text:
        raise SystemExit(f"[검증 실패] {label}: 푸터에 법적·안내 링크 한 줄(소개·문의/협업·이용약관·개인정보처리방침)이 없습니다.")
    if "privacy.html" in text:
        raise SystemExit(f"[검증 실패] {label}: 옛 privacy.html 링크가 남아 있습니다. /privacy 로 통일해야 합니다.")


def share_button_html(aria_label: str) -> str:
    return (
        f'<button class="share-btn" id="shareBtn" type="button" aria-label="{esc(aria_label)}">'
        '<svg class="glyph" aria-hidden="true"><use href="#glyph-link"></use></svg><span>공유</span></button>'
    )


def install_button_html() -> str:
    return (
        '<button class="install-btn" id="installBtn" type="button" aria-label="피넛pick 앱 설치" '
        'aria-controls="installSheet" aria-haspopup="dialog" aria-expanded="false" hidden>'
        '<svg class="glyph" aria-hidden="true"><use href="#glyph-download"></use></svg><span>앱 설치</span></button>'
    )


def install_sheet_html() -> str:
    return """<div class="install-sheet" id="installSheet" role="dialog" aria-modal="true" aria-labelledby="installSheetTitle" aria-describedby="installSheetSub" hidden>
  <div class="install-sheet-card" id="installSheetCard" tabindex="-1">
    <button class="install-sheet-x" id="installSheetClose" type="button" aria-label="홈 화면에 추가 안내 닫기">✕</button>
    <div class="install-sheet-head">
      <img class="install-sheet-icon" src="/apple-touch-icon.png" alt="" width="44" height="44">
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
# index.html(메인)과 같은 스크립트를 채널 값만 바꿔 허브 목록·상세 페이지에 넣는다.
#   - 페이지뷰(pvBy): 페이지를 열 때마다 { pv: 1, ch: CH } → pvBy[ch] +1 (진짜 브라우저 JS만, 크롤러 0%)
#   - 전체 DAU: localStorage tj_dau_global_YYYY-MM-DD 없음 → { g: 1, ref, utm, r } → totals.dau +1 (+ 유입 채널 refBy)
#   - 채널별 DAU: localStorage tj_dau_ch_{ch}_YYYY-MM-DD 없음 → { c: 1 } → dauBy[ch] +1
#   쿠키·IP 저장 없음 · 실제 웹 도메인(peanutpick.com·pages.dev) 브라우저만 · navigator.webdriver 제외.
DAU_CHANNEL_KEYS = ("main", "hot", "food", "issue", "trend", "cafe", "detail", "other")


def dau_track_script(channel: str) -> str:
    """허브 페이지 공통 경량 익명 DAU 스크립트(1~2KB) — 전체 DAU + 채널별 DAU."""
    ch = channel if channel in DAU_CHANNEL_KEYS else "other"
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


def build_list_page(data: dict) -> str:
    title_text = data.get("title") or "오늘의 카페·빵집 TOP 10"
    basis = fmt_date(data["updated_at"])
    items = data["items"]
    page_title = f"{title_text} ({basis} 실시간 기준)"
    description = list_meta_description(data)
    canonical = CAFE_URL
    faq = cafe_faq_items(data)
    summary = hub_summary(data)
    jsonld_obj = {
        "@context": "https://schema.org",
        "@graph": [
            *hub_webpage_nodes(data, title_text, basis, summary),
            {
                "@type": "ItemList",
                "@id": CAFE_URL + "#itemlist",
                "name": f"{title_text} ({basis} 실시간 기준)",
                "description": description,
                "url": CAFE_URL,
                "image": og_image_url(data),
                "numberOfItems": len(items),
                "itemListOrder": "https://schema.org/ItemListOrderAscending",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": it["rank"],
                        "url": f"{CAFE_URL}{it['slug']}/",
                        "name": it["name"],
                        "description": it["summary"],
                    }
                    for it in items
                ],
            },
            {
                "@type": "FAQPage",
                "@id": CAFE_URL + "#faq",
                "name": f"{title_text} 자주 묻는 질문",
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
    rows = []
    for it in items:
        top = " is-top" if int(it["rank"]) <= 3 else ""
        rows.append(
            f'  <li><a class="row" href="/cafe/{esc(it["slug"])}/">'
            f'<span class="rank{top}">{esc(it["rank"])}</span>'
            f'<span class="row-main"><span class="row-name">{esc(it["name"])}</span>'
            f'<span class="region-badge">{esc(it["region"])}</span></span>'
            '<span class="chev" aria-hidden="true">›</span></a></li>'
        )
    dau_script = dau_track_script("cafe")
    return f"""<!doctype html>
<html lang="ko">
{head_html(title=page_title, description=description, canonical=canonical, og_type="website", prefetch_for="cafe", jsonld=jsonld_script(jsonld_obj), og_image=og_image_url(data))}
<body>
{SPRITE_SVG}
<main class="wrap">
<header class="top">
  <a class="back" href="/">← 이벤트 전체 보기</a>
  <div class="top-side">{share_button_html(title_text + " 공유하기")}{install_button_html()}</div>
</header>
<section class="hero">
  <a class="hero-logo" href="/"><img src="/assets/peanut-pick-logo-h.png" alt="피넛pick" width="493" height="112"></a>
  <h1>☕ {esc(title_text)}</h1>
  <p class="hero-sub"><span class="live-dot" aria-hidden="true"></span><span id="liveDate">{esc(basis)} 실시간 집계</span></p>
  <p class="hero-desc">{esc(hub_intro(data))}</p>
</section>
{KST_LIVE_DATE_SCRIPT}
{cross_links_html("cafe")}
<ol class="list" aria-label="{esc(title_text)} 목록">
{chr(10).join(rows)}
</ol>
{faq_box_html(faq)}
{cta_html()}
{footer_html()}
</main>
{install_sheet_html()}
{share_script(canonical, page_title, title_text + " 공유하기")}
{PWA_INSTALL_SCRIPT}
{dau_script}
</body>
</html>
"""


def build_detail_page(data: dict, it: dict) -> str:
    title_text = data.get("title") or "오늘의 카페·빵집 TOP 10"
    page_url = f"{CAFE_URL}{it['slug']}/"
    page_title = f"{it['name']} · {title_text}"
    description = detail_meta_description(it, data)
    top = " is-top" if int(it["rank"]) <= 3 else ""
    address_line = (it.get("address") or "").strip() or "미확인"
    hours_line = (it.get("hours") or "").strip() or "미확인"
    ptype = place_type(it["category"])

    place_node = {
        "@type": ptype,
        "@id": page_url + "#place",
        "name": it["name"],
        "url": page_url,
        "description": it["summary"],
        "isPartOf": {"@id": CAFE_URL + "#itemlist"},
    }
    if address_line != "미확인":
        place_node["address"] = {
            "@type": "PostalAddress",
            "streetAddress": address_line,
            "addressCountry": "KR",
        }
    jsonld_obj = {
        "@context": "https://schema.org",
        "@graph": [
            place_node,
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
                "isPartOf": {"@id": CAFE_URL + "#itemlist"},
                "about": {"@id": page_url + "#place"},
                "publisher": {"@id": ORG_ID},
                "author": {"@id": ORG_ID},
                "mainEntityOfPage": {"@type": "WebPage", "@id": page_url},
            },
            {
                "@type": "BreadcrumbList",
                "@id": page_url + "#breadcrumb",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "피넛pick", "item": SITE + "/"},
                    {"@type": "ListItem", "position": 2, "name": title_text, "item": CAFE_URL},
                    {"@type": "ListItem", "position": 3, "name": it["name"], "item": page_url},
                ],
            },
            site_org_node(),
        ],
    }
    points_html = "".join(f"<li>{esc(p)}</li>" for p in it["points"])
    dau_script = dau_track_script("cafe")
    return f"""<!doctype html>
<html lang="ko">
{head_html(title=page_title, description=description, canonical=page_url, og_type="article", jsonld=jsonld_script(jsonld_obj), og_image=og_image_url(data))}
<body>
{SPRITE_SVG}
<main class="wrap">
<header class="top">
  <a class="back" href="/cafe/">← {esc(title_text)}</a>
  <div class="top-side">{share_button_html(it["name"] + " 공유하기")}{install_button_html()}</div>
</header>
{cross_links_html("cafe")}
<article class="detail">
  <header class="detail-head">
    <span class="detail-wm" aria-hidden="true">{int(it["rank"]):02d}</span>
    <div class="detail-badges">
      <span class="rank-pill{top}">TOP {esc(it["rank"])}</span>
      <span class="cat-badge">{esc(it["category"])}</span>
    </div>
    <h1 class="detail-title">{esc(it["name"])}</h1>
    <p class="detail-kicker">한 줄 소개</p>
    <p class="detail-summary">{esc(it["summary"])}</p>
    <span class="detail-bar" aria-hidden="true"></span>
  </header>
  <dl class="facts">
    <div class="fact"><dt>화제 이유</dt><dd>{esc(it["reason"])}</dd></div>
    <div class="fact"><dt>핵심 포인트</dt><dd><ul class="pt">{points_html}</ul></dd></div>
    <div class="fact"><dt>지역</dt><dd>{esc(it["region"])}</dd></div>
    <div class="fact"><dt>대표 메뉴</dt><dd>{esc(it["signature"])}</dd></div>
    <div class="fact"><dt>가격대</dt><dd>{esc(it["price_range"])}</dd></div>
    <div class="fact"><dt>주소</dt><dd>{esc(address_line)}</dd></div>
    <div class="fact"><dt>영업시간·휴무</dt><dd>{esc(hours_line)}</dd></div>
  </dl>
</article>
{cta_html()}
{footer_html()}
</main>
{install_sheet_html()}
{share_script(page_url, page_title, it["name"] + " 공유하기")}
{PWA_INSTALL_SCRIPT}
{dau_script}
</body>
</html>
"""


def meta_description_of(text: str) -> str:
    m = re.search(r'<meta name="description" content="([^"]*)">', text)
    if not m:
        raise SystemExit("[검증 실패] meta description이 없습니다.")
    return html.unescape(m.group(1))


def og_image_of(text: str, prop: str) -> str:
    m = re.search(rf'<meta (?:property|name)="{re.escape(prop)}" content="([^"]*)">', text)
    if not m:
        raise SystemExit(f"[검증 실패] {prop} 메타가 없습니다.")
    return html.unescape(m.group(1))


def title_of(text: str) -> str:
    m = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    if not m:
        raise SystemExit("[검증 실패] <title>이 없습니다.")
    return html.unescape(m.group(1))


def validate_item(it: dict, index: int, basis_day: date | None = None) -> None:
    for key in REQUIRED_ITEM_KEYS:
        if key not in it or (not isinstance(it[key], int) and not isinstance(it[key], bool) and not str(it.get(key) or "").strip()):
            raise SystemExit(f"[검증 실패] cafe.json {index}번 항목에 '{key}'가 없습니다.")
    if it.get("verified") is not True:
        raise SystemExit(f"[검증 실패] cafe.json {index}번 항목의 verified가 true가 아닙니다.")
    if not isinstance(it["points"], list) or len(it["points"]) != 3:
        raise SystemExit(f"[검증 실패] cafe.json {index}번 항목의 points는 3개여야 합니다.")
    if it["area_group"] not in AREA_GROUPS:
        raise SystemExit(f"[검증 실패] cafe.json {index}번 항목의 area_group이 capital/regional이 아닙니다: {it['area_group']!r}")
    if not SLUG_RE.match(it["slug"]):
        raise SystemExit(f"[검증 실패] slug 형식 오류: {it['slug']!r}")
    if not str(it["source_url"]).startswith("https://"):
        raise SystemExit(f"[검증 실패] source_url 형식 오류: {it['source_url']!r}")
    map_url = str(it.get("naver_map_url") or "")
    if map_url and not MAP_URL_RE.match(map_url):
        raise SystemExit(f"[검증 실패] 네이버 지도 URL 형식 오류: {map_url!r}")
    if not DATE_RE.match(str(it["source_date"])):
        raise SystemExit(f"[검증 실패] source_date 형식 오류: {it['source_date']!r}")
    if basis_day is not None:
        src_day = date.fromisoformat(str(it["source_date"]))
        age = (basis_day - src_day).days
        if age < 0 or age > FRESH_DAYS:
            raise SystemExit(
                f"[검증 실패] {it['slug']}: source_date({it['source_date']})가 기준일({basis_day.isoformat()})보다 미래이거나 {FRESH_DAYS}일을 넘습니다 ({age}일)."
            )


def validate_data(data: dict) -> None:
    items = data.get("items") or []
    if len(items) != 10:
        raise SystemExit(f"[검증 실패] items는 10개여야 하는데 {len(items)}개입니다.")
    if not DATE_RE.match(str(data.get("updated_at") or "")):
        raise SystemExit(f"[검증 실패] updated_at 형식 오류: {data.get('updated_at')!r}")
    basis_day = date.fromisoformat(str(data["updated_at"]))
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
        raise SystemExit(f"[검증 실패] name 중복: {names}")
    capital = sum(1 for it in items if it["area_group"] == "capital")
    regional = sum(1 for it in items if it["area_group"] == "regional")
    if capital != 5 or regional != 5:
        raise SystemExit(f"[검증 실패] 수도권 5곳 : 지방 5곳이어야 하는데 수도권 {capital}곳 · 지방 {regional}곳입니다.")
    for it in items:
        if "| 피넛pick" in it["name"]:
            raise SystemExit(f"[검증 실패] name에 '| 피넛pick'이 들어 있습니다: {it['name']}")


def _assert_no_title_suffix(text: str, label: str) -> None:
    title = title_of(text)
    for prop in ("og:title", "twitter:title"):
        if f'content="{esc(title)}"' not in text:
            raise SystemExit(f"[검증 실패] {label}: {prop}이 <title>과 다릅니다.")
    if "| 피넛pick" in title or "| 피넛pick" in og_image_of(text, "og:title") or "| 피넛pick" in og_image_of(text, "twitter:title"):
        raise SystemExit(f"[검증 실패] {label}: 타이틀에 '| 피넛pick'이 붙어 있습니다.")


def validate_list_html(text: str, data: dict) -> None:
    basis = fmt_date(data["updated_at"])
    expected_title = f'{data.get("title") or "오늘의 카페·빵집 TOP 10"} ({basis} 실시간 기준)'
    if title_of(text) != expected_title:
        raise SystemExit(f"[검증 실패] 목록 페이지 <title>이 예상과 다릅니다: {title_of(text)!r}")
    _assert_no_title_suffix(text, "목록 페이지")
    if f'<link rel="canonical" href="{CAFE_URL}">' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 canonical 오류.")
    desc = meta_description_of(text)
    if len(desc) > MAX_META_DESC:
        raise SystemExit(f"[검증 실패] 목록 페이지 meta description이 {len(desc)}자로 80자를 넘습니다.")
    if "…" in desc:
        raise SystemExit(f"[검증 실패] 목록 페이지 meta description이 '…'로 잘렸습니다: {desc}")
    if not desc.endswith("."):
        raise SystemExit(f"[검증 실패] 목록 페이지 meta description이 완결된 문장이 아닙니다: {desc}")
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
    if not m:
        raise SystemExit("[검증 실패] 목록 페이지 JSON-LD가 없습니다.")
    graph = json.loads(m.group(1)).get("@graph") or []
    if not any(node.get("@type") == "ItemList" for node in graph):
        raise SystemExit("[검증 실패] 목록 페이지 JSON-LD에 ItemList가 없습니다.")
    page_nodes = [node for node in graph if node.get("@type") == "CollectionPage"]
    if len(page_nodes) != 1:
        raise SystemExit("[검증 실패] 목록 페이지 JSON-LD에 CollectionPage가 정확히 1개여야 합니다.")
    page_node = page_nodes[0]
    if page_node.get("dateModified") != data["updated_at"]:
        raise SystemExit("[검증 실패] 목록 페이지 CollectionPage dateModified가 updated_at과 다릅니다.")
    if (page_node.get("publisher") or {}).get("@id") != ORG_ID or (page_node.get("author") or {}).get("@id") != ORG_ID:
        raise SystemExit("[검증 실패] 목록 페이지 CollectionPage publisher/author가 Organization을 가리키지 않습니다.")
    if not any(node.get("@type") == "Organization" and node.get("@id") == ORG_ID for node in graph):
        raise SystemExit("[검증 실패] 목록 페이지 JSON-LD에 Organization 노드가 없습니다.")
    crumbs = [node for node in graph if node.get("@type") == "BreadcrumbList"]
    if len(crumbs) != 1 or len(crumbs[0].get("itemListElement") or []) != 2:
        raise SystemExit("[검증 실패] 목록 페이지 JSON-LD에 BreadcrumbList(2단계)가 없습니다.")
    if RSS_LINK_TAG not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 RSS alternate 링크가 없습니다.")
    faq_nodes = [node for node in graph if node.get("@type") == "FAQPage"]
    if len(faq_nodes) != 1:
        raise SystemExit("[검증 실패] 목록 페이지 JSON-LD에 FAQPage가 정확히 1개여야 합니다.")
    questions = faq_nodes[0].get("mainEntity") or []
    if not 2 <= len(questions) <= 3:
        raise SystemExit(f"[검증 실패] 목록 페이지 FAQPage 문항이 2~3개여야 하는데 {len(questions)}개입니다.")
    faq_text = json.dumps(faq_nodes[0], ensure_ascii=False)
    for banned in ("전날", "오전 9시", "9시 업데이트", "집계 시각"):
        if banned in faq_text or banned in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 내부 집계 표현({banned})이 들어 있습니다.")
    for it in data["items"]:
        needle = f'href="/cafe/{it["slug"]}/"'
        if needle not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 링크가 없습니다: {needle}")
        if f'<span class="row-name">{esc(it["name"])}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 상호가 없습니다: {it['name']}")
        if f'<span class="region-badge">{esc(it["region"])}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 지역 배지가 없습니다: {it['region']}")
    if text.count('<a class="row" href="/cafe/') != 10:
        raise SystemExit("[검증 실패] 목록 페이지 행이 10개가 아닙니다.")
    for rank in (1, 2, 3):
        if f'<span class="rank is-top">{rank}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지 {rank}위 주황 배지(is-top)가 없습니다.")
    for rank in range(4, 11):
        if f'<span class="rank">{rank}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지 {rank}위 배지가 없습니다.")
    for banned in ("쿠팡", "coupang", "partner-modal", "partnerModal"):
        if banned.lower() in text.lower():
            raise SystemExit(f"[검증 실패] 목록 페이지에 금지 요소({banned})가 들어 있습니다.")
    if 'id="shareBtn"' not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 #shareBtn이 없습니다.")
    if f"{basis} 실시간 집계" not in text or "광고·협찬 없이 매일 선정해요" in text:
        raise SystemExit("[검증 실패] 목록 페이지 서브 문구가 없습니다.")
    if 'class="live-dot"' not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 라이브 점이 없습니다.")
    if 'aria-label="오늘의 콘텐츠"' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 상단 5탭이 없습니다.")
    if 'class="cta"' not in text or 'href="/?ref=cafe">기프티콘 이벤트 보러 가기 →' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 하단 브랜드 CTA 카드가 없습니다.")
    itemlist_nodes = [node for node in graph if node.get("@type") == "ItemList"]
    if not itemlist_nodes or itemlist_nodes[0].get("image") != og_image_url(data):
        raise SystemExit("[검증 실패] 목록 페이지 ItemList JSON-LD image가 og-cafe.png 주소와 다릅니다.")
    if '<a class="back" href="/">← 이벤트 전체 보기</a>' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 좌측 상단 '← 이벤트 전체 보기' 링크가 없습니다.")
    if '<a class="hero-logo" href="/"><img src="/assets/peanut-pick-logo-h.png" alt="피넛pick"' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 히어로 제목 위 Peanut Pick 미니 로고(.hero-logo)가 없습니다.")
    if 'class="top-side"' not in text or 'id="installBtn"' not in text or 'class="install-btn"' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 상단 공유·앱 설치 버튼이 없습니다.")
    if 'id="installSheet"' not in text or 'class="install-sheet"' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 앱 설치 안내 시트(#installSheet)가 없습니다.")
    if "\n  [hidden] { display: none !important; }" not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 [hidden] 강제 숨김 규칙이 없습니다(installBtn·installStepsOther가 hidden이어도 보임).")
    if '<use href="#glyph-link"></use>' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 공유 버튼이 링크 아이콘(#glyph-link)이 아닙니다.")
    if '<button class="install-btn" id="installBtn"' not in text or '<use href="#glyph-download"></use>' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 앱 설치 버튼이 다운로드 아이콘(#glyph-download)이 아닙니다.")
    if hub_archive.ARCHIVE_BANNER_ATTR in text:
        raise SystemExit("[검증 실패] 목록 페이지에 지난 회차 안내 바가 들어 있습니다.")
    assert_cross_links(text, "cafe", "목록 페이지")
    for pf_slug, pf_href, _pf_label in CROSS_LINKS:
        if pf_slug == "cafe":
            if f'<link rel="prefetch" href="{pf_href}">' in text:
                raise SystemExit("[검증 실패] 목록 페이지에 현재 페이지 prefetch 링크가 들어 있습니다.")
        elif f'<link rel="prefetch" href="{pf_href}">' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 나머지 탭 prefetch 링크가 없습니다: {pf_href}")
    if FOOT_BRAND_HTML not in text or LEGAL_LINKS_HTML not in text or "협업문의" in text:
        raise SystemExit("[검증 실패] 목록 페이지 초심플 2줄 푸터가 없습니다.")
    expected_og = og_image_url(data)
    if og_image_of(text, "og:image") != expected_og or og_image_of(text, "twitter:image") != expected_og:
        raise SystemExit("[검증 실패] 목록 페이지 og:image·twitter:image가 og-cafe.png?v=updated_at과 다릅니다.")
    if "<script src" in text:
        raise SystemExit("[검증 실패] 목록 페이지에 외부 스크립트가 있습니다.")
    if text.count("<script") != 5:
        raise SystemExit("[검증 실패] 목록 페이지에는 JSON-LD·공유·앱 설치·DAU·KST 날짜 스크립트 외의 JS가 없어야 합니다.")
    if 'id="liveDate"' not in text or "Date.now()+9*3600000" not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 KST 자정 날짜 자동 전환 스크립트(#liveDate)가 없습니다.")
    if f'<p class="hero-desc">{esc(hub_intro(data))}</p>' not in text or "매일 오전·오후 두 차례" not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 첫 문단(.hero-desc · 갱신 주기)이 없습니다.")
    if '<details class="faqbox">' not in text or '<summary>자주 묻는 질문</summary>' not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 화면용 FAQ(<details class=\"faqbox\">)가 없습니다.")
    for node in questions:
        q = node.get("name")
        a = (node.get("acceptedAnswer") or {}).get("text")
        if f"<h3>{esc(q)}</h3>" not in text or f"<p>{esc(a)}</p>" not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지 화면용 FAQ가 JSON-LD 문항과 다릅니다: {q!r}")
    if "tj_dau_global_" not in text or "var CH = 'cafe';" not in text or "tj_dau_ch_" not in text or "sendDwell" not in text or "ch: CH" not in text or "pv: 1" not in text or "body.c = 1;" not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 DAU 스크립트(전체+채널 cafe)가 없습니다.")
    if re.search(r'<a\b[^>]*href="https?://', text):
        raise SystemExit("[검증 실패] 목록 페이지에 외부로 나가는 링크가 있습니다.")


def validate_detail_html(text: str, data: dict, it: dict) -> None:
    page_url = f"{CAFE_URL}{it['slug']}/"
    expected_title = f"{it['name']} · {data.get('title') or '오늘의 카페·빵집 TOP 10'}"
    if title_of(text) != expected_title:
        raise SystemExit(f"[검증 실패] {it['slug']}: <title>이 예상과 다릅니다: {title_of(text)!r}")
    _assert_no_title_suffix(text, it["slug"])
    if f'<link rel="canonical" href="{page_url}">' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: canonical 오류.")
    desc = meta_description_of(text)
    if len(desc) > MAX_META_DESC:
        raise SystemExit(f"[검증 실패] {it['slug']}: meta description이 {len(desc)}자로 80자를 넘습니다.")
    if "…" in desc:
        raise SystemExit(f"[검증 실패] {it['slug']}: meta description이 '…'로 잘렸습니다: {desc}")
    if not desc.endswith("."):
        raise SystemExit(f"[검증 실패] {it['slug']}: meta description이 완결된 문장이 아닙니다: {desc}")
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
    if not m:
        raise SystemExit(f"[검증 실패] {it['slug']}: JSON-LD가 없습니다.")
    graph = json.loads(m.group(1)).get("@graph") or []
    types = [node.get("@type") for node in graph]
    if not any(t in ("CafeOrCoffeeShop", "Bakery") for t in types):
        raise SystemExit(f"[검증 실패] {it['slug']}: JSON-LD에 CafeOrCoffeeShop/Bakery 타입이 없습니다.")
    if "BreadcrumbList" not in types:
        raise SystemExit(f"[검증 실패] {it['slug']}: JSON-LD에 BreadcrumbList가 없습니다.")
    if not any(node.get("@type") == "Article" and node.get("isBasedOn") == it["source_url"] for node in graph):
        raise SystemExit(f"[검증 실패] {it['slug']}: JSON-LD Article isBasedOn이 source_url과 다릅니다.")
    art = next((node for node in graph if node.get("@type") == "Article"), {})
    if (art.get("publisher") or {}).get("@id") != ORG_ID or not any(node.get("@type") == "Organization" and node.get("@id") == ORG_ID for node in graph):
        raise SystemExit(f"[검증 실패] {it['slug']}: JSON-LD publisher가 사이트 Organization(@id)을 정의·참조하지 않습니다.")
    cite = art.get("citation") or {}
    if cite.get("name") != it["source_name"] or cite.get("url") != it["source_url"] or cite.get("datePublished") != it["source_date"]:
        raise SystemExit(f"[검증 실패] {it['slug']}: JSON-LD citation이 source_name·source_url·source_date와 다릅니다.")
    if RSS_LINK_TAG not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: RSS alternate 링크가 없습니다.")
    for banned in ("쿠팡", "coupang", "partner-modal", "partnerModal"):
        if banned.lower() in text.lower():
            raise SystemExit(f"[검증 실패] {it['slug']}: 금지 요소({banned})가 들어 있습니다.")
    for banned in ("전날", "오전 9시", "집계 시각"):
        if banned in text:
            raise SystemExit(f"[검증 실패] {it['slug']}: 내부 집계 표현({banned})이 들어 있습니다.")
    if 'id="shareBtn"' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: #shareBtn이 없습니다.")
    if 'id="installBtn"' not in text or 'id="installSheet"' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 상단 앱 설치 버튼·안내 시트가 없습니다.")
    if '<use href="#glyph-link"></use>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 공유 버튼이 링크 아이콘(#glyph-link)이 아닙니다.")
    if 'href="/cafe/"' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 목록으로 가는 뒤로가기 링크가 없습니다.")
    if 'class="cta"' not in text or 'href="/?ref=cafe">기프티콘 이벤트 보러 가기 →' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 하단 브랜드 CTA 카드가 없습니다.")
    assert_cross_links(text, "cafe", it["slug"])
    if FOOT_BRAND_HTML not in text or LEGAL_LINKS_HTML not in text or "협업문의" in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 초심플 2줄 푸터가 없습니다.")
    # 출처 링크 금지 — 외부로 나가는 클릭 링크(<a href="http…">)가 한 건도 없어야 한다.
    # (JSON-LD의 isBasedOn 검증용 URL은 제외하고 HTML 본문만 본다)
    html_body = re.sub(r'<script type="application/ld\+json">.*?</script>', "", text, flags=re.S)
    if re.search(r'<a\b[^>]*href="https?://', html_body) or f'href="{esc(it["source_url"])}"' in html_body or f'href="{it["source_url"]}"' in html_body:
        raise SystemExit(f"[검증 실패] {it['slug']}: 본문에 외부 출처 링크가 남아 있습니다.")
    if it["source_url"] in html_body or esc(it["source_url"]) in html_body:
        raise SystemExit(f"[검증 실패] {it['slug']}: 본문에 출처 URL이 노출되어 있습니다.")
    if "네이버 지도에서 보기" in html_body or "지도에서 보기" in html_body:
        raise SystemExit(f"[검증 실패] {it['slug']}: 본문에 지도 버튼 문구가 남아 있습니다.")
    # 사용자 지시(2026-12-27): 화면의 <dt>출처</dt> 줄은 제거 — source_* 필드는 JSON-LD·내부 검증용으로만 남는다.
    if '<dt>출처</dt>' in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 화면에 출처 줄이 남아 있습니다.")
    if '<p class="detail-kicker">한 줄 소개</p>' not in text or "<dt>화제 이유</dt>" not in text or "<dt>핵심 포인트</dt>" not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 상세 섹션 제목이 빠졌습니다.")
    anchors = ('<p class="detail-kicker">한 줄 소개</p>', "<dt>화제 이유</dt>", "<dt>핵심 포인트</dt>", "<dt>대표 메뉴</dt>", "<dt>주소</dt>")
    positions = [text.find(a) for a in anchors]
    if any(p < 0 for p in positions) or positions != sorted(positions):
        raise SystemExit(f"[검증 실패] {it['slug']}: 상세 섹션 순서가 한 줄 소개 → 화제 이유 → 핵심 포인트 → 기본 정보가 아닙니다.")
    if f'<p class="detail-summary">{esc(it["summary"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 한 줄 소개 문단이 없습니다.")
    if f'<dt>가격대</dt><dd>{esc(it["price_range"])}</dd>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 가격대 항목이 없습니다.")
    if f'class="detail-wm" aria-hidden="true">{int(it["rank"]):02d}</span>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 상단 배너 워터마크 {int(it['rank']):02d}가 없습니다.")
    if f"TOP {esc(it['rank'])}</span>" not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: TOP N 배지가 없습니다.")
    expected_og = og_image_url(data)
    if og_image_of(text, "og:image") != expected_og or og_image_of(text, "twitter:image") != expected_og:
        raise SystemExit(f"[검증 실패] {it['slug']}: og:image·twitter:image가 og-cafe.png?v=updated_at과 다릅니다.")
    if "<script src" in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 외부 스크립트가 있습니다.")
    if text.count("<script") != 4:
        raise SystemExit(f"[검증 실패] {it['slug']}: JSON-LD·공유·앱 설치·DAU 스크립트 외의 JS가 없어야 합니다.")
    if "tj_dau_global_" not in text or "var CH = 'cafe';" not in text or "tj_dau_ch_" not in text or "sendDwell" not in text or "ch: CH" not in text or "pv: 1" not in text or "body.c = 1;" not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: DAU 스크립트(전체+채널 cafe)가 없습니다.")
    # 최신 10개 상세 페이지에는 지난 회차 안내 바가 없어야 한다(아카이브된 지난 slug에만 삽입).
    if hub_archive.ARCHIVE_BANNER_ATTR in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 최신 10개 상세 페이지에 지난 회차 안내 바가 들어 있습니다.")


def write_pages(data: dict) -> tuple[list[Path], dict]:
    """cafe/ 폴더를 새로 쓰되, 최신 10개에서 밀려난 상세 페이지는 90일 아카이브로 유지한다."""
    CAFE_DIR.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    list_html = build_list_page(data)
    list_path = CAFE_DIR / "index.html"
    list_path.write_text(list_html, encoding="utf-8")
    written.append(list_path)
    valid_slugs = []
    for it in data["items"]:
        slug = it["slug"]
        valid_slugs.append(slug)
        page_html = build_detail_page(data, it)
        out_dir = CAFE_DIR / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "index.html"
        out_path.write_text(page_html, encoding="utf-8")
        written.append(out_path)
    # 최신 10개에서 밀려난 상세 페이지: cafe_archive.json 기준 last_seen 90일 이내는 유지(지난 회차는 상단 안내 바),
    # 90일을 넘긴 slug 폴더만 자동 삭제한다.
    archive_sync = hub_archive.sync_archive(ROOT, "cafe", CAFE_DIR, valid_slugs, data["updated_at"])
    return written, archive_sync


def clean_signature(s: str) -> str:
    s = re.split(r"\s*(?:\(|/|·)\s*", s)[0].strip()
    return (s[:22].rstrip() + "…") if len(s) > 22 else s


def generate_og_cafe(data: dict) -> Path | None:
    """og-cafe.png — 메인·맛집·이슈·검색어와 같은 웜크림 #F6EDE3 공용 OG DNA."""
    try:
        from og_render import render_og
    except ImportError:
        return None
    top3 = data["items"][:3]
    palette = [("#FCEBE0", "#C2551F"), ("#E8ECFF", "#4353C6"), ("#E2F5EE", "#197C59")]
    cards = []
    for idx, it in enumerate(top3):
        bg, fg = palette[idx]
        name = it["name"] if len(it["name"]) <= 14 else it["name"][:14] + "…"
        cards.append(dict(badge=f"TOP {it['rank']}", tag=it["region"], name=name, sub=clean_signature(it["signature"]), badge_bg=bg, badge_fg=fg))
    out = ROOT / "og-cafe.png"
    render_og(out, line1="오늘의", line2="카페·빵집 TOP 10",
              subs=["광고·협찬 0건 · 서울·수도권 5곳 + 지방 5곳"], url="peanutpick.com/cafe", cards=cards)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛pick — 오늘의 카페·빵집 TOP 10 정적 페이지 빌드")
    ap.add_argument("--check", action="store_true", help="파일을 쓰지 않고 cafe.json·생성 HTML 검증만 한다")
    args = ap.parse_args()

    data = json.loads(CAFE_JSON.read_text(encoding="utf-8"))
    validate_data(data)
    list_html = build_list_page(data)
    validate_list_html(list_html, data)
    assert_legal_footer(list_html, "목록 페이지")
    for it in data["items"]:
        detail_html = build_detail_page(data, it)
        validate_detail_html(detail_html, data, it)
        assert_legal_footer(detail_html, it["slug"])

    if args.check:
        print(f"[build_cafe] 검증 통과: {len(data['items'])}개 항목 · 기준일 {data['updated_at']}")
        return 0

    written, archive_sync = write_pages(data)
    og_path = generate_og_cafe(data)
    if og_path:
        written.append(og_path)
    print(f"[build_cafe] 생성 완료 {len(written)}개 파일 (기준일 {data['updated_at']})")
    print(f"[build_cafe] 아카이브: 유지 {len(archive_sync['kept'])} · 만료 삭제 {len(archive_sync['removed'])} · 안내 바 {len(archive_sync['banners_added'])} · 전체 {archive_sync['total']}")
    for p in written:
        print(f"  - {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
