#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick — 정적 SEO·AEO 산출물 빌드 스크립트

`events.json`만 갱신한 뒤 이 스크립트를 실행하면 아래 파일이 한 번에 최신화됩니다.

  1) index.html   : SSR_EVENTS 마커 안에 "지금 진행 중인 이벤트" 카드 목록을 정적 HTML로 프리렌더
                    (초기 HTML 용량·LCP 개선을 위해 목록 상위 MAIN_SSR_CARD_LIMIT(60)건만 프리렌더.
                     JavaScript를 실행하지 않는 검색봇·AI 봇도 본문 목록을 읽을 수 있음.
                     JS가 events.json을 불러오면 기존 인터랙티브 카드 UI로 전체 목록이 교체됨)
                    + SSR_TODAY / SSR_STAT_* / SSR_CNT_* / SSR_LIST_HEAD 마커(초기 숫자·문구)
                    + <head>의 SSR_ITEMLIST_JSONLD 마커(ItemList 구조화 데이터, 마감 임박순 상위 N건)
                    + CollectionPage JSON-LD의 dateModified
  2) llms-full.txt : 진행 중인 전체 이벤트 마크다운 스냅샷 (AI가 한 번에 읽기 좋은 형태)
  3) llms.txt      : SSR_LLMS_STATS 마커 안의 현황 숫자·갱신 시각
  4) robots.txt    : 최신화 (llms-full.txt·events.json 등 명시 허용, OAI-AdsBot 포함, 갱신일 주석)
  4-1) rss.xml     : RSS 2.0 피드 — 진행 중 이벤트(마감 임박순 상위 50건) + 오늘의 퀴즈 정답 모음(/answers/)
  4-2) calendar.ics: RFC 5545 마감 캘린더 — deadline >= today 공개 이벤트 종일 VEVENT (Asia/Seoul)
  5) sitemap.xml   : 최신화 — 검색 색인용 HTML 페이지 수록
                    (/, 카테고리 랜딩, /guide/, /answers/, /hot/, /calendar/, 6개 허브 목록·최신 상세 10개,
                     6개 허브 90일 아카이브 상세(최신 10개에서 밀려난 지난 회차), 이벤트 상세 등).
                    events.json·llms.txt·llms-full.txt 같은 비-HTML 파일은 robots.txt·llms.txt에서
                    안내하므로 사이트맵에서는 제외한다(Google Search Console 모범 사례).
  6) 카테고리별 정적 랜딩 페이지 8종 (검색 유입용, events.json에서 자동 생성):
       /coffee/   — 오늘의 커피·음료 무료 기프티콘 이벤트 모음
       /giftcard/ — 오늘의 상품권·기프티콘 이벤트 모음 (기프티콘·상품권·금액권·교환권·쿠폰 계열)
       /voucher/  — 오늘의 상품권·포인트·네이버페이 이벤트 모음
       /deadline/ — 오늘·3일 내 마감 임박 기프티콘 이벤트
       /no-login/ — 로그인 0번! 바로 참여하는 무로그인 이벤트 모음
       /survey/   — 공공기관 설문 기프티콘 이벤트 모음 (설문·만족도·투표·수요조사·의견수렴 키워드 + 무로그인)
       /big/      — 당첨 50명+ 대형·확실한 기프티콘 이벤트 모음 (당첨 인원 50명 이상)
       /sns/      — SNS·앱·로그인 기프티콘 이벤트 모음 (참여 방식이 무로그인이 아닌 공고)
     각 페이지에 고유 title·description·h1·canonical, 조건 필터된 SSR 카드 목록,
     CollectionPage·BreadcrumbList·ItemList JSON-LD, 전체·다른 카테고리 내부 링크를 넣는다.
     /survey/에는 현재 건수·당첨 인원 많은 유형을 자동 반영한 핵심 요약을 함께 넣는다.
     /big/·/sns/에는 자주 묻는 질문 2문항(화면 표시 + FAQPage JSON-LD)을 함께 넣는다.
  7) /guide/ — AEO 질문형 가이드 「로그인 없이 기프티콘 받는 법 · 무로그인 이벤트 총정리」
     질문형 H2 3개(최신 수치 자동 삽입)·자주 묻는 질문 3문항, Article·BreadcrumbList·FAQPage JSON-LD.

사용 예:
  python3 today-jupjup/build_seo.py
  python3 today-jupjup/build_seo.py --ping     # 빌드 후 ping_indexnow.py로 IndexNow 핑 (배포 반영 뒤에 실행)
  python3 today-jupjup/build_seo.py --as-of 2026-12-21T23:15:00+09:00   # 기준 시각 고정(테스트용)
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlparse
from xml.sax.saxutils import escape as xml_escape

# 같은 폴더의 events.json 보강 모듈 (스크립트 실행·모듈 import 모두에서 찾을 수 있게 경로 보정)
_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)
from enrich_events import compact_json as events_compact_json  # noqa: E402
from enrich_events import enrich_active_events  # noqa: E402
import hub_archive  # noqa: E402
import hub_cta  # noqa: E402

ROOT = Path(__file__).resolve().parent
SITE = "https://peanutpick.com"
KST = timezone(timedelta(hours=9))

# ── 공식 채널 sameAs (Organization JSON-LD · 2026-12-30) ──
# 메인 index.html의 #organization 노드와 site_org_node()(공통 헬퍼)가 같은 목록을 쓴다.
ORG_SAME_AS = [
    "https://t.me/peanutpick",
    "https://x.com/peanutpick_",
    "https://open.kakao.com/o/gN6ZyA3i",
]

# ── 브랜드·광고·협업 안내 (2027-01-02 최신화) — llms.txt·llms-full.txt 공통 ──
# (STUDIO_URL은 INFO_PAGE_LASTMOD 아래에 정의된 값을 재사용한다)
PEANUT_DESK_APP_URL = "https://pickle.com/s/j0cYks6OCbkR_qi6E7TZDg"
PEANUTPICK_APP_URL = "https://pickle.com/s/1yrIJDFZZpX2dkXFXWII0g"
LLMS_BRAND_LINE = (
    "- 브랜드·서비스: Peanut Studio가 운영하는 **피넛Pick**(peanutpick.com) · "
    f"피클 스토어 미니앱 **peanut desk**(생산성 프로젝트 정리함): {PEANUT_DESK_APP_URL} · "
    f"**피넛Pick 미니앱**: {PEANUTPICK_APP_URL}"
)


def llms_operator_line(bold: bool = False) -> str:
    name = "**Peanut Studio**" if bold else "Peanut Studio"
    return (
        f"- 운영·제작: {name}({STUDIO_URL}) · 광고·협업 문의: {STUDIO_URL} · "
        f"소개: {SITE}/about/?ref=llms · 문의: {SITE}/contact/?ref=llms · "
        f"이용약관: {SITE}/terms/?ref=llms · 개인정보처리방침: {SITE}/privacy?ref=llms"
    )


_LLMS_OPERATOR_RE = re.compile(
    r"^- 운영·제작: (?:\*\*)?Peanut Studio(?:\*\*)? · 문의 및 협업: https://peanutpick\.com/contact/?$", re.M
)

# ── OG 썸네일 v9 (2026-12-30) · v8 알약 정중앙 + 서명 bottom 10% — 메인·허브 공용 ──────────────────────────
#   · 메인 `/`·일반 페이지: https://peanutpick.com/og-image.png?v=9
#   · 허브 14곳(각 페이지): https://peanutpick.com/og/{slug}.png?v=9
OG_IMAGE_VERSION = "9"
OG_MAIN_IMAGE = f"{SITE}/og-image.png?v={OG_IMAGE_VERSION}"
OG_HUB_SLUGS = ("hot", "food", "cafe", "issue", "trend", "quiz", "deal",
                "saju", "lotto", "giftcard", "naverpay", "no-login", "survey", "deadline")


def hub_og_image(slug: str) -> str:
    return f"{SITE}/og/{slug}.png?v={OG_IMAGE_VERSION}"


def landing_og_image(page: dict) -> str:
    """랜딩 페이지의 og:image — 허브 slug 6종만 전용 OG, 나머지 랜딩은 메인 OG."""
    slug = page.get("slug")
    return hub_og_image(slug) if slug in OG_HUB_SLUGS else OG_MAIN_IMAGE

# ── 파비콘·앱 아이콘 (2026-12-28 피넛Pick 땅콩 심볼로 전면 교체 · 캐시버스트 v=4) ──
#   모든 페이지 <head>에 같은 <link rel="icon"> 세트를 넣어 구글봇·브라우저가 새 땅콩 로고를 즉시 다시 읽게 한다.
ICON_VERSION = "4"
ICON_URL_ICO = f"/favicon.ico?v={ICON_VERSION}"
ICON_URL_32 = f"/favicon-32x32.png?v={ICON_VERSION}"
ICON_URL_48 = f"/favicon-48x48.png?v={ICON_VERSION}"
ICON_URL_96 = f"/favicon-96x96.png?v={ICON_VERSION}"
ICON_URL_192 = f"/icon-192.png?v={ICON_VERSION}"
ICON_URL_512 = f"/icon-512.png?v={ICON_VERSION}"
APPLE_TOUCH_ICON_URL = f"/apple-touch-icon.png?v={ICON_VERSION}"
MANIFEST_URL = f"/manifest.webmanifest?v={ICON_VERSION}"
ICON_LINKS_HTML = (
    f'<link rel="icon" href="{ICON_URL_ICO}" sizes="any">\n'
    f'<link rel="icon" type="image/png" sizes="32x32" href="{ICON_URL_32}">\n'
    f'<link rel="icon" type="image/png" sizes="48x48" href="{ICON_URL_48}">\n'
    f'<link rel="icon" type="image/png" sizes="96x96" href="{ICON_URL_96}">\n'
    f'<link rel="icon" type="image/png" sizes="192x192" href="{ICON_URL_192}">\n'
    f'<link rel="icon" type="image/png" sizes="512x512" href="{ICON_URL_512}">\n'
    f'<link rel="apple-touch-icon" href="{APPLE_TOUCH_ICON_URL}" sizes="180x180">\n'
    f'<link rel="manifest" href="{MANIFEST_URL}">'
)

CATEGORY_ORDER = ["coffee", "giftcard", "goods", "point"]
CATEGORY_NAME = {
    "coffee": "커피·음료",
    "giftcard": "상품권",
    "goods": "경품·굿즈",
    "point": "포인트",
}
CATEGORY_ICON = {
    "coffee": "cat-coffee",
    "giftcard": "cat-giftcard",
    "goods": "cat-goods",
    "point": "cat-point",
}
CATEGORY_DESC = {
    "coffee": "카페·커피 브랜드 기프티콘과 음료 쿠폰",
    "giftcard": "모바일 상품권, 편의점·외식·배달 기프티콘",
    "goods": "가전·뷰티·식품·생활용품·굿즈 등 경품 추첨",
    "point": "네이버페이·네이버포인트 등 포인트·페이 적립",
}
WEEKDAYS = "월화수목금토일"  # date.weekday(): 월=0 … 일=6
PRIVACY_LASTMOD = "2026-12-27"  # privacy.html을 마지막으로 고친 날
ABOUT_PATH = "/about/"
CONTACT_PATH = "/contact/"
TERMS_PATH = "/terms/"
INFO_LASTMOD = "2026-12-27"     # /about/ · /contact/ · /terms/ 게시·수정일
INFO_PAGE_LASTMOD = {"about": "2027-01-02", "contact": INFO_LASTMOD, "terms": INFO_LASTMOD}  # 페이지별 최종 수정일 (2027-01-02 /about/ 개편)
STUDIO_URL = "https://peanut-studio.vercel.app/"  # Peanut Studio 소개 페이지

# 검색 유입용 카테고리별 정적 랜딩 페이지 8종 — build_seo.py가 events.json에서 자동 생성
LANDING_PAGES = [
    {
        "slug": "coffee",
        "path": "/coffee/",
        "crumb": "커피·음료 무료 기프티콘 이벤트",
        "title": "커피 기프티콘 이벤트 모음 · 무료 카페 쿠폰 | 피넛Pick",
        "h1": "커피 기프티콘 이벤트 모음",
        "description": "매일 업데이트되는 커피·음료 무료 기프티콘 이벤트를 한곳에 모은 피넛Pick. 스타벅스·투썸·메가커피 등 카페 기프티콘과 음료 쿠폰, 설문·퀴즈 보상을 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "커피·음료 무료 기프티콘 이벤트를 모은 피넛Pick. 스타벅스·메가커피 쿠폰을 마감 임박순으로 확인하고 바로 참여하세요.",
        "keywords": "피넛Pick, 커피 이벤트, 커피 기프티콘, 무료 커피 쿠폰, 음료 쿠폰, 카페 기프티콘, 커피 쿠폰 이벤트, 기프티콘 이벤트 모음, 무로그인 이벤트, 설문 이벤트, 퀴즈 이벤트",
        "intro": "지금 바로 참여할 수 있는 커피·음료 무료 기프티콘 이벤트를 모았습니다. 카페 기프티콘과 음료 쿠폰, 설문·퀴즈 보상을 마감 임박순으로 확인하세요.",
        "about": ["커피 쿠폰", "커피 기프티콘", "음료 쿠폰", "무로그인 이벤트"],
        "empty": "지금은 진행 중인 커피·음료 이벤트가 없습니다. 곧 새로운 커피 기프티콘 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
    {
        "slug": "giftcard",
        "path": "/giftcard/",
        "crumb": "상품권·기프티콘 이벤트",
        "more_label": "기프티콘 이벤트 모음",
        # 2027-01-02 저녁: 고검색량 키워드(경품 이벤트·기프티콘 이벤트·이벤트 응모·네이버페이·상품권) 반영
        "title": "경품 이벤트·기프티콘 이벤트 응모 모음 | 피넛Pick",
        "h1": "기프티콘 이벤트 모음",
        "description": "2027년 1월 기준 경품 이벤트와 기프티콘 이벤트 응모를 한곳에 모은 피넛Pick. 배달의민족·올리브영·편의점 모바일 상품권부터 커피 쿠폰·네이버페이 포인트까지, 진행 중인 경품·기프티콘 이벤트를 마감 임박순으로 확인하고 바로 응모하세요.",
        "meta_description": "경품 이벤트·기프티콘 이벤트 응모 모음. 상품권·커피 쿠폰·네이버페이 포인트를 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 경품 이벤트, 기프티콘 이벤트, 기프티콘 이벤트 응모, 이벤트 응모, 네이버페이 이벤트, 설문조사 이벤트, 앱테크, 기프티콘 이벤트 모음, 상품권 이벤트, 무료 기프티콘, 모바일 상품권, 금액권, 교환권, 기프트카드, 배달의민족 상품권, 올리브영 상품권, 편의점 상품권, GS25, 커피 쿠폰, 아메리카노, 네이버페이 포인트, 무로그인 이벤트",
        "intro": "기프티콘 이벤트를 모았습니다. 배달의민족·올리브영·편의점 모바일 상품권, 커피·치킨 쿠폰, 네이버페이 포인트까지 마감 임박순으로 확인하고 바로 참여하세요.",
        "about": ["상품권 이벤트", "기프티콘 이벤트 모음", "모바일 상품권", "금액권·교환권", "무료 기프티콘"],
        "empty": "지금은 진행 중인 상품권·기프티콘 이벤트가 없습니다. 곧 새로운 상품권·기프티콘 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
        "faq": "giftcard",
    },
    {
        "slug": "voucher",
        "path": "/voucher/",
        "crumb": "상품권·포인트·네이버페이 이벤트",
        "title": "오늘의 상품권·포인트·네이버페이 이벤트 모음 | 피넛Pick",
        "h1": "오늘의 상품권·포인트·네이버페이 이벤트 모음",
        "description": "모바일 상품권, 온누리상품권, 편의점·외식 기프티콘과 네이버페이·네이버포인트 적립 이벤트를 한곳에 모은 피넛Pick. 무로그인으로 바로 참여하는 기프티콘 이벤트를 마감 임박순으로 확인하세요.",
        "meta_description": "상품권·포인트·네이버페이 이벤트를 모은 피넛Pick. 모바일 상품권과 포인트 적립을 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 상품권 이벤트, 모바일 상품권, 네이버페이 이벤트, 네이버포인트, 포인트 적립, 온누리상품권, 기프티콘 이벤트 모음, 무로그인 이벤트",
        "intro": "모바일 상품권과 편의점·외식 기프티콘, 네이버페이·포인트 적립 이벤트를 모았습니다. 상품권과 포인트 혜택을 마감 임박순으로 확인하고 바로 참여하세요.",
        "about": ["모바일 상품권", "네이버페이", "포인트 적립", "기프티콘 이벤트"],
        "empty": "지금은 진행 중인 상품권·포인트 이벤트가 없습니다. 곧 새로운 상품권·네이버페이 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
    {
        "slug": "deadline",
        "path": "/deadline/",
        "crumb": "오늘·3일 내 마감 임박 이벤트",
        "title": "오늘·3일 내 마감 임박 기프티콘 이벤트 모음 | 피넛Pick",
        "h1": "오늘·3일 내 마감 임박 기프티콘 이벤트",
        "description": "오늘 마감이거나 3일 안에 끝나는 기프티콘 이벤트를 모아 놓은 피넛Pick. 마감 직전인 커피 쿠폰·모바일 상품권·포인트 이벤트를 놓치지 말고 지금 바로 확인하세요.",
        "meta_description": "오늘·3일 내 마감하는 기프티콘 이벤트만 모은 피넛Pick. 커피 쿠폰·상품권·포인트를 놓치기 전에 확인하세요.",
        "keywords": "피넛Pick, 마감 임박 이벤트, 오늘 마감 이벤트, 3일 내 마감, 기프티콘 이벤트 모음, 무로그인 이벤트, 커피 쿠폰, 모바일 상품권",
        "intro": "오늘 마감이거나 3일 안에 마감하는 이벤트만 모았습니다. 마감 시각이 지나면 목록에서 자동으로 빠지니, 놓치기 전에 바로 참여하세요.",
        "about": ["마감 임박 이벤트", "오늘 마감 이벤트", "기프티콘 이벤트"],
        "empty": "지금은 3일 안에 마감하는 이벤트가 없습니다. 피넛Pick 전체 이벤트에서 여유 있게 참여할 수 있는 이벤트를 확인하세요.",
    },
    {
        "slug": "no-login",
        "path": "/no-login/",
        "crumb": "로그인 0번 무로그인 이벤트",
        "title": "로그인 0번! 무로그인 기프티콘 이벤트 모음 | 피넛Pick",
        "h1": "로그인 0번! 바로 참여하는 무로그인 기프티콘 이벤트",
        "description": "로그인·본인인증 없이 바로 참여하는 무로그인 기프티콘 이벤트를 한곳에 모은 피넛Pick. 설문 이벤트·퀴즈 이벤트로 커피 쿠폰·모바일 상품권·포인트를 지금 바로 받아 가세요.",
        "meta_description": "로그인·본인인증 없이 바로 참여하는 무로그인 기프티콘 이벤트 모음. 커피 쿠폰·상품권·포인트를 지금 받아 가세요.",
        "keywords": "피넛Pick, 무로그인 이벤트, 로그인 없는 이벤트, 로그인 0번, 설문 이벤트, 퀴즈 이벤트, 기프티콘 이벤트 모음, 커피 쿠폰, 모바일 상품권, 네이버페이",
        "intro": "로그인이나 본인인증 없이 바로 참여할 수 있는 무로그인 이벤트만 모았습니다. 설문 이벤트·퀴즈 이벤트로 커피 쿠폰, 상품권, 포인트를 받아 가세요.",
        "about": ["무로그인 이벤트", "설문 이벤트", "퀴즈 이벤트", "기프티콘 이벤트"],
        "empty": "지금은 진행 중인 무로그인 이벤트가 없습니다. 곧 새로운 무로그인 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
    {
        "slug": "survey",
        "path": "/survey/",
        "crumb": "공공기관 설문 기프티콘 이벤트",
        "title": "설문조사 기프티콘·설문조사 이벤트 모음 | 피넛Pick",
        "h1": "설문조사 기프티콘 이벤트 모음",
        "description": "로그인 없이 참여할 수 있는 공공기관·지자체 무료 설문조사·만족도 조사·투표·수요조사 설문 기프티콘 이벤트를 한곳에 모은 피넛Pick. 선착순 커피쿠폰·모바일 상품권·포인트 보상을 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "설문 기프티콘·선착순 커피쿠폰·무료 설문조사 이벤트를 모은 피넛Pick. 커피쿠폰·상품권 보상을 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 설문 기프티콘, 설문 선착순, 선착순 커피쿠폰, 무료 설문조사, 공공기관 설문 기프티콘, 설문조사 기프티콘 이벤트, 공공기관 설문조사, 만족도 조사 이벤트, 투표 이벤트, 수요조사 이벤트, 의견수렴 이벤트, 지자체 설문 기프티콘, 무로그인 설문 이벤트, 기프티콘 이벤트 모음",
        "intro": "로그인 없이 참여할 수 있는 공공기관·지자체 무료 설문조사·만족도 조사·투표·수요조사 설문 기프티콘 이벤트만 모았습니다. 설문을 마치면 선착순 커피쿠폰을 비롯해 모바일 상품권, 포인트 등 보상을 받을 수 있습니다.",
        "about": ["공공기관 설문조사", "설문 기프티콘", "설문조사 기프티콘", "선착순 커피쿠폰", "무료 설문조사", "만족도 조사 이벤트", "수요조사 이벤트", "의견수렴 이벤트", "무로그인 이벤트"],
        "empty": "지금은 진행 중인 공공기관 설문 기프티콘 이벤트가 없습니다. 곧 새로운 설문·만족도 조사 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
        "summary": "survey",
    },
    {
        "slug": "big",
        "path": "/big/",
        "crumb": "선착순·100명+ 이벤트",
        "title": "선착순·100명+ 이벤트 모음 | 피넛Pick",
        "h1": "선착순·100명+ 이벤트 모음",
        "description": "당첨 인원 100명 이상이거나 선착순·전원 증정·100% 당첨인 대형 기프티콘·경품 이벤트만 모은 피넛Pick. 당첨 확률 높은 무료 이벤트를 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "당첨 인원 100명 이상·선착순·전원 증정 등 확률 높은 무료 이벤트를 모은 피넛Pick. 대형 기프티콘 이벤트를 마감 임박순으로 확인하세요.",
        "keywords": "선착순 이벤트, 100명 이상 이벤트, 전원 증정, 100% 당첨, 당첨 확률 높은 기프티콘 이벤트, 대형 기프티콘 이벤트 모음, 당첨 인원 많은 이벤트, 무료 이벤트, 기프티콘 이벤트 모음, 피넛Pick",
        "intro": "당첨 인원 100명 이상이거나 선착순·전원 증정·100% 당첨으로 확률이 높은 무료 기프티콘·경품 이벤트만 모았습니다. 당첨 확률 높은 공고를 마감 임박순으로 확인하고 바로 참여하세요.",
        "about": ["선착순 이벤트", "100명 이상 이벤트", "전원 증정·100% 당첨", "당첨 확률 높은 기프티콘 이벤트", "대형 기프티콘 이벤트 모음"],
        "empty": "지금은 진행 중인 선착순·100명+ 이벤트가 없습니다. 곧 새로운 대형 기프티콘 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
        "faq": "big",
    },
    {
        "slug": "sns",
        "path": "/sns/",
        "crumb": "SNS·앱·로그인 이벤트",
        "title": "SNS · 앱 · 로그인 기프티콘 이벤트 모음 (인스타·팔로우·앱 설치) | 피넛Pick",
        "h1": "SNS · 앱 · 로그인 기프티콘 이벤트 모음",
        "description": "인스타그램 팔로우·좋아요·댓글, 앱 설치, 카카오·네이버 로그인, 본인인증으로 참여하는 기프티콘 이벤트를 한곳에 모은 피넛Pick. 로그인 없이 참여하는 무로그인 이벤트와 나눠 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "인스타그램 팔로우·앱 설치·로그인으로 참여하는 기프티콘 이벤트 모음. SNS·앱·본인인증 이벤트를 마감 임박순으로 확인하세요.",
        "keywords": "SNS 이벤트, 인스타그램 이벤트, 팔로우 이벤트, 좋아요 이벤트, 댓글 이벤트, 앱 설치 이벤트, 앱 다운로드 이벤트, 카카오 로그인 이벤트, 네이버 로그인 이벤트, 본인인증 이벤트, 기프티콘 이벤트 모음, 피넛Pick",
        "intro": "SNS 팔로우·좋아요·댓글, 앱 설치, 로그인·본인인증으로 참여하는 기프티콘 이벤트만 모았습니다. 공공기관·대기업 등 신뢰할 수 있는 곳부터 마감 날짜순으로 보여 주고, 마감순·당첨 많은 순으로 바꿔 볼 수 있습니다.",
        "about": ["SNS 이벤트", "인스타그램 이벤트", "앱 설치 이벤트", "로그인 이벤트", "기프티콘 이벤트 모음"],
        "empty": "지금은 진행 중인 SNS·앱·로그인 기프티콘 이벤트가 없습니다. 곧 새로운 SNS·앱·로그인 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
        "faq": "sns",
    },
    {
        "slug": "naverpay",
        "path": "/naverpay/",
        "crumb": "네이버페이 이벤트",
        "title": "네이버페이 이벤트 모음 | 피넛Pick",
        "h1": "네이버페이 이벤트 모음",
        "description": "네이버페이·N페이·네이버 포인트를 주는 무료 이벤트를 한곳에 모은 피넛Pick. 설문·퀴즈·댓글 참여만 하면 되는 진행 중 네이버페이 이벤트를 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "네이버페이·네이버 포인트 무료 이벤트를 모은 피넛Pick. 설문·퀴즈·댓글 참여로 네이버페이를 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 네이버페이 이벤트, 네이버페이 포인트, N페이, 네이버 포인트, 포인트 적립, 포인트 이벤트, 무료 포인트, 무로그인 이벤트, 기프티콘 이벤트 모음",
        "intro": "네이버페이·네이버 포인트를 주는 진행 중 이벤트를 모았습니다. 설문·퀴즈·댓글 참여만 하면 되는 공식 이벤트만 검증해 보여 드리니, 마감 임박순으로 확인하고 바로 참여하세요.",
        "about": ["네이버페이 이벤트", "네이버포인트", "N페이", "포인트 적립"],
        "empty": "지금은 진행 중인 네이버페이 이벤트가 없습니다. 곧 새로운 네이버페이·포인트 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
    {
        "slug": "apptech",
        "path": "/apptech/",
        "crumb": "앱테크·쌀먹 이벤트",
        "title": "앱테크·쌀먹 무료 이벤트 | 피넛Pick",
        "h1": "앱테크·쌀먹 무료 이벤트",
        "description": "로그인·본인인증 없이 1~3분 만에 챙기는 무인증 경품·설문·퀴즈·출석·적립·앱테크(쌀먹) 이벤트를 한곳에 모은 피넛Pick. 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "앱테크·쌀먹 무료 이벤트를 모은 피넛Pick. 무로그인·무인증 설문·퀴즈·출석·포인트 적립을 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 앱테크, 쌀먹, 무인증 이벤트, 무로그인 이벤트, 출석 이벤트, 적립 이벤트, 포인트 적립, 설문 이벤트, 퀴즈 이벤트, 기프티콘 이벤트 모음",
        "intro": "로그인·본인인증 없이 짧은 시간에 참여할 수 있는 무인증 경품·설문·퀴즈·출석·적립 이벤트를 모았습니다. 앱테크·쌀먹으로 챙길 수 있는 공고를 마감 임박순으로 확인하세요.",
        "about": ["앱테크", "쌀먹", "무인증 이벤트", "출석·포인트 적립"],
        "empty": "지금은 진행 중인 앱테크·쌀먹 이벤트가 없습니다. 곧 새로운 무인증·포인트 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
    {
        "slug": "month-2027-01",
        "path": "/month/2027-01/",
        "dir": "month/2027-01",
        "crumb": "2027년 1월 무료 기프티콘 이벤트",
        "title": "2027년 1월 무료 기프티콘 이벤트 모음 | 피넛Pick",
        "h1": "2027년 1월 무료 기프티콘 이벤트",
        "description": "2027년 1월에 마감하는 무료 기프티콘·설문·상품권·네이버페이 이벤트를 한곳에 모은 피넛Pick. 새해 1월까지 여유 있게 참여할 수 있는 진행 중 이벤트를 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "2027년 1월 기프티콘·설문·무료 이벤트 모음. 새해 1월까지 참여하는 상품권·커피쿠폰·포인트를 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 2027년 1월 이벤트, 2027년 1월 기프티콘, 2027년 1월 설문, 1월 기프티콘 이벤트, 2027년 1월 무료 이벤트, 1월 마감 이벤트, 새해 기프티콘 이벤트, 상품권 이벤트, 네이버페이 이벤트, 무로그인 이벤트",
        "intro": "2027년 1월에 마감하는 무료 기프티콘·설문·상품권·포인트 이벤트를 모았습니다. 새해 1월까지 여유 있게 참여할 수 있는 공고를 마감 임박순으로 확인하세요.",
        "about": ["2027년 1월 이벤트", "2027년 1월 기프티콘", "2027년 1월 설문 이벤트", "무료 이벤트", "1월 마감 기프티콘", "무료 기프티콘 이벤트", "새해 이벤트"],
        "empty": "지금은 2027년 1월에 마감하는 진행 중 이벤트가 없습니다. 곧 1월 마감 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
        "summary": "month",
    },
    {
        "slug": "brand-starbucks",
        "path": "/brand/starbucks/",
        "dir": "brand/starbucks",
        "crumb": "스타벅스 기프티콘 이벤트",
        "title": "스타벅스 기프티콘 이벤트 모음 | 피넛Pick",
        "h1": "스타벅스 기프티콘 이벤트",
        "description": "스타벅스 아메리카노·라떼 등 스타벅스 기프티콘을 주는 진행 중 이벤트를 한곳에 모은 피넛Pick. 퀴즈·설문·댓글 참여로 스타벅스 커피를 받을 수 있는 공고를 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "스타벅스 기프티콘 이벤트를 모은 피넛Pick. 스타벅스 아메리카노·라떼 기프티콘을 주는 진행 중 공고를 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 스타벅스 이벤트, 스타벅스 기프티콘, 스타벅스 아메리카노, 스타벅스 쿠폰, 스벅 이벤트, 스타벅스 무료 이벤트, 커피 기프티콘 이벤트, 기프티콘 이벤트 모음, 무로그인 이벤트",
        "intro": "스타벅스 기프티콘을 주는 진행 중 이벤트를 모았습니다. 스타벅스 아메리카노·라떼·상품권 경품을 마감 임박순으로 확인하고 바로 참여하세요.",
        "about": ["스타벅스 이벤트", "스타벅스 기프티콘", "스타벅스 아메리카노", "커피 기프티콘 이벤트"],
        "empty": "지금은 진행 중인 스타벅스 기프티콘 이벤트가 없습니다. 곧 새로운 스타벅스 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
    {
        "slug": "brand-baemin",
        "path": "/brand/baemin/",
        "dir": "brand/baemin",
        "crumb": "배달의민족 상품권 이벤트",
        "title": "배달의민족 상품권 이벤트 모음 | 피넛Pick",
        "h1": "배달의민족 상품권 이벤트",
        "description": "배달의민족(배민) 상품권·배달앱 상품권을 주는 진행 중 이벤트를 한곳에 모은 피넛Pick. 퀴즈·설문·댓글 참여로 배민 상품권을 받을 수 있는 공고를 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "배달의민족 상품권 이벤트를 모은 피넛Pick. 배민·배달앱 상품권을 주는 진행 중 공고를 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 배달의민족 이벤트, 배민 이벤트, 배달의민족 상품권, 배민 상품권, 배달앱 상품권, 배민 5만원, 배달 이벤트, 기프티콘 이벤트 모음, 무로그인 이벤트",
        "intro": "배달의민족(배민) 상품권을 주는 진행 중 이벤트를 모았습니다. 배민·배달앱 상품권 경품을 마감 임박순으로 확인하고 바로 참여하세요.",
        "about": ["배달의민족 이벤트", "배민 상품권", "배달앱 상품권", "기프티콘 이벤트"],
        "empty": "지금은 진행 중인 배달의민족 상품권 이벤트가 없습니다. 곧 새로운 배민 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
    {
        "slug": "brand-oliveyoung",
        "path": "/brand/oliveyoung/",
        "dir": "brand/oliveyoung",
        "crumb": "올리브영 상품권 이벤트",
        "title": "올리브영 상품권 이벤트 모음 | 피넛Pick",
        "h1": "올리브영 상품권 이벤트",
        "description": "올리브영(올영) 모바일 상품권·금액권을 주는 진행 중 이벤트를 한곳에 모은 피넛Pick. 퀴즈·설문·댓글 참여로 올리브영 상품권을 받을 수 있는 공고를 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "올리브영 상품권 이벤트를 모은 피넛Pick. 올리브영(올영) 모바일 상품권·금액권을 주는 진행 중 공고를 마감 임박순으로.",
        "keywords": "피넛Pick, 올리브영 이벤트, 올영 이벤트, 올리브영 상품권, 올리브영 모바일 상품권, 올리브영 금액권, 올리브영 1만원, 뷰티 상품권, 기프티콘 이벤트 모음, 무로그인 이벤트",
        "intro": "올리브영(올영) 모바일 상품권·금액권을 주는 진행 중 이벤트를 모았습니다. 올리브영 상품권 경품을 마감 임박순으로 확인하고 바로 참여하세요.",
        "about": ["올리브영 이벤트", "올리브영 상품권", "올영 상품권", "뷰티 상품권 이벤트"],
        "empty": "지금은 진행 중인 올리브영 상품권 이벤트가 없습니다. 곧 새로운 올리브영 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
    {
        "slug": "brand-cvs",
        "path": "/brand/cvs/",
        "dir": "brand/cvs",
        "crumb": "편의점 기프티콘 이벤트",
        "title": "편의점 기프티콘 이벤트 모음 | 피넛Pick",
        "h1": "편의점 기프티콘 이벤트",
        "description": "GS25·CU·세븐일레븐·이마트24 등 편의점 기프티콘·상품권을 주는 진행 중 이벤트를 한곳에 모은 피넛Pick. 퀴즈·설문·댓글 참여로 편의점 상품권을 받을 수 있는 공고를 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "편의점 기프티콘 이벤트를 모은 피넛Pick. GS25·CU·세븐일레븐·이마트24 상품권을 주는 진행 중 공고를 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 편의점 이벤트, 편의점 기프티콘, GS25 상품권, CU 상품권, 세븐일레븐 상품권, 이마트24 상품권, 편의점 상품권, 기프티콘 이벤트 모음, 무로그인 이벤트",
        "intro": "GS25·CU·세븐일레븐·이마트24 등 편의점 기프티콘·상품권을 주는 진행 중 이벤트를 모았습니다. 편의점 상품권 경품을 마감 임박순으로 확인하고 바로 참여하세요.",
        "about": ["편의점 이벤트", "편의점 기프티콘", "GS25·CU 상품권", "편의점 상품권 이벤트"],
        "empty": "지금은 진행 중인 편의점 기프티콘 이벤트가 없습니다. 곧 새로운 편의점 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
    {
        "slug": "public",
        "path": "/public/",
        "dir": "public",
        "crumb": "공공기관 기프티콘 이벤트",
        "title": "공공기관 기프티콘 이벤트 모음 | 피넛Pick",
        "h1": "공공기관 기프티콘 이벤트",
        "description": "정부 부처·지자체·공공기관이 무료로 진행하는 기프티콘·상품권 이벤트를 한곳에 모은 피넛Pick. 설문·퀴즈·댓글 참여로 스타벅스·배달의민족·올리브영 상품권을 받을 수 있는 공공기관 이벤트를 마감 임박순으로 확인하고 바로 참여하세요.",
        "meta_description": "공공기관·지자체 기프티콘 이벤트를 모은 피넛Pick. 정부 부처·지자체·공공기관의 무료 설문·퀴즈 이벤트를 마감 임박순으로 확인하세요.",
        "keywords": "피넛Pick, 공공기관 이벤트, 공공기관 기프티콘, 지자체 이벤트, 정부 이벤트, 공공기관 설문조사, 지자체 설문, 무료 상품권 이벤트, 기프티콘 이벤트 모음, 무로그인 이벤트",
        "intro": "정부 부처·지자체·공공기관이 무료로 진행하는 기프티콘·상품권 이벤트를 모았습니다. 공공기관·지자체 공고를 마감 임박순으로 확인하고 바로 참여하세요.",
        "about": ["공공기관 이벤트", "공공기관 기프티콘", "지자체 이벤트", "정부 부처 이벤트", "공공기관 설문조사"],
        "empty": "지금은 진행 중인 공공기관·지자체 기프티콘 이벤트가 없습니다. 곧 새로운 공공기관 이벤트가 올라오면 이곳에 자동으로 표시됩니다.",
    },
]

# /survey/ 자동 필터 키워드 — 제목·메모(설명)·혜택에 아래 키워드가 있으면 설문형 공고로 본다.
SURVEY_KEYWORDS = ("설문", "만족도", "투표", "수요조사", "의견수렴")

# JSON-LD 전용 FAQPage(3문항)를 다는 핵심 랜딩 8종 — 화면 UI는 그대로 두고 구조화 데이터에만 반영한다.
# (/hot/ 도 같은 취지로 build_hot_jsonld에서 FAQPage 3문항을 붙인다.)
LANDING_JSONLD_FAQ_SLUGS = (
    "survey", "no-login", "coffee", "giftcard", "voucher", "deadline", "naverpay", "apptech",
    "month-2027-01", "brand-starbucks", "brand-baemin", "brand-oliveyoung", "brand-cvs", "public",
)

# AEO 질문형 가이드 (/guide/) — 사람이 읽기 편한 질문형 H2 + 자주 묻는 질문 3문항
GUIDE_PATH = "/guide/"
GUIDE_URL = SITE + GUIDE_PATH
GUIDE_PUBLISHED = "2026-12-22"  # /guide/ 첫 게시일
GUIDE_PAGE = {
    "slug": "guide",
    "path": GUIDE_PATH,
    "crumb": "로그인 없이 기프티콘 받는 법",
    "title": "로그인 없이 기프티콘 받는 법 · 무로그인 이벤트 응모 가이드 | 피넛Pick",
    "h1": "로그인 없이 기프티콘 받는 법 · 무로그인 이벤트 총정리",
    "description": "로그인·본인인증 없이 기프티콘을 받는 방법을 정리한 피넛Pick 가이드. 설문·퀴즈 이벤트를 찾는 곳, 공공기관 설문·만족도 조사 참여 전 확인할 것 3가지, 오늘 마감·당첨 인원 많은 이벤트부터 보는 추천 루틴과 자주 묻는 질문을 한번에 확인하세요.",
    "meta_description": "로그인·본인인증 없이 기프티콘 받는 법을 정리한 무로그인 이벤트 응모 가이드. 설문·퀴즈 참여 전 확인할 것 3가지와 오늘 마감 기프티콘 이벤트부터 보는 추천 루틴을 안내합니다.",
    "keywords": "로그인 없이 기프티콘 받는 법, 무로그인 이벤트, 로그인 없는 이벤트 모음, 설문조사 기프티콘 이벤트, 공공기관 설문 기프티콘, 오늘 마감 기프티콘, 기프티콘 받는 법, 피넛Pick",
    "about": ["무로그인 이벤트", "설문조사 기프티콘 이벤트", "공공기관 설문 기프티콘", "오늘 마감 기프티콘"],
}

# 개별 이벤트 상세(/e/{id}/) · 마감 아카이브(/ended/)
# 마감 후 색인 유지 기간 30일:
#   - 진행 중이거나 마감 후 30일 이내(today - deadline <= 30일): index, follow (단, sitemap.xml에는 진행 중인 /e/{id}/만 수록)
#   - 마감 후 30일 초과(today - deadline > 30일): 404 방지용으로 /e/{id}/ 페이지는 유지하되 noindex, follow + /ended/ 기본 목록에서 제외
ARCHIVE_PATH = "/ended/"
ARCHIVE_URL = SITE + ARCHIVE_PATH
ARCHIVE_RETENTION_DAYS = 30
ARCHIVE_TOP_CTA = "지금 진행 중 이벤트 보기 →"
# /ended/ meta description용 짧은 문구 (≤80자). JSON-LD의 긴 설명은 build_ended_jsonld 안에 따로 둔다.
ENDED_META_DESC = "최근 30일 안에 마감된 기프티콘·퀴즈 이벤트 아카이브. 발표일과 당첨 인원을 확인하고 진행 중 이벤트로 이동하세요."
EVENT_DETAIL_PREFIX = "/e/"

# 퀴즈 정답 모음 (/answers/) — 진행 중 퀴즈·OX·초성 이벤트 중 note에 실제 정답이 확인된 공고만 모은 AEO 랜딩
ANSWERS_PATH = "/answers/"
ANSWERS_URL = SITE + ANSWERS_PATH
ANSWERS_TITLE = "퀴즈 이벤트 정답 모음"  # 2027-01-02: 5대 핵심 키워드 '퀴즈 이벤트' 반영(H1·JSON-LD 공통)
ANSWERS_KEYWORDS = ("퀴즈", "정답", "OX", "초성")
# /answers/ 보강 섹션(2027-01-01) — 오늘 quiz.json에서 교차 확인된 앱테크 퀴즈 정답(verified=true)을
# 진행 중 이벤트 정답 카드 아래에 '바로가기' 목록으로 함께 싣는다(추측·미확인 정답은 넣지 않는다).
QUIZ_ANSWERS_HEADING = "오늘의 앱테크 퀴즈 정답 바로가기"

# 무로그인 이벤트 TOP 10 (/hot/) — 진행 중 '무로그인' 이벤트 10건을 두 정렬로 빌드 시점에 고정 내장.
#  · 기본 [최신 등록] : ev-NNNN 숫자 내림차순(최신 등록순), 동률 시 당첨 인원 많은 순
#  · [마감 임박]       : 마감 임박순(마감 시각 오름차순), 동률 시 당첨 인원 많은 순
# 두 목록 모두 정적 HTML로 내장하고 작은 캡슐 토글(.hot-toggle)로 즉시 전환한다(추가 API 호출·/api/hot 재정렬 없음).
HOT_EV_ID_RE = re.compile(r"^ev-(\d+)$")

# ── 메인(/) 검색 결과 제목·설명 — 2026-12-28 승인(A안 + /giftcard/ 신설) ──
#  <title>·og:title·twitter:title 은 고정, description·og:description·twitter:description 은
#  빌드 시점의 실측 건수(진행 중·무로그인·오늘 마감)를 자동 주입한다(≤80자).
# 2027-01-02 저녁: 네이버 KeywordLens 30일 검색량 기준 고검색량 키워드로 교체(피넛Pick 메인)
#   네이버페이 이벤트 6,840 · 앱테크 5,740 · 경품 이벤트 830 · 설문조사 이벤트 730 · 이벤트 응모 510 · 기프티콘 이벤트 440
INDEX_TITLE = "네이버페이 이벤트·앱테크·경품 이벤트 모음 | 피넛Pick"
# 2026-12-29: 브랜드 한글+영문 표기 `피넛Pick(peanutpick.com)`을 메인 meta description에 포함
# (동명이인 `피넛` 스트리머·`피넛버터`와 분리).
# 2027-01-02: 5대 핵심 키워드(기프티콘 이벤트·설문조사·퀴즈·네이버페이·매일 검증) 반영 — 95~115자.
# 2027-01-02 저녁: 고검색량 키워드(네이버페이 이벤트·앱테크·경품 이벤트·기프티콘 이벤트·설문조사 이벤트) + 실측 건수.
INDEX_BRAND = "피넛Pick(peanutpick.com)"
INDEX_TITLE_KEYWORDS = ("네이버페이 이벤트", "앱테크", "경품 이벤트")
INDEX_DESC_KEYWORDS = ("네이버페이 이벤트", "앱테크", "경품 이벤트", "기프티콘 이벤트", "설문조사 이벤트")
INDEX_DESC_FULL = (
    INDEX_BRAND + " — 네이버페이 이벤트, 앱테크, 경품 이벤트, 기프티콘 이벤트, 설문조사 이벤트를 매일 검증합니다. "
    "진행 중 {live}건 · 무로그인 {nologin}건 · 오늘 마감 {today}건."
)
# 건수가 적어 95자 미만이 될 때만 쓰는 긴 문구(같은 키워드 유지).
INDEX_DESC_LONG = (
    INDEX_BRAND + " — 네이버페이 이벤트, 앱테크, 경품 이벤트, 기프티콘 이벤트, 설문조사 이벤트를 공식 원문으로 검증합니다. "
    "진행 중 {live}건 · 무로그인 {nologin}건 · 오늘 마감 {today}건."
)
# 고검색량 키워드가 실수로 빠지지 않도록 빌드 시점에 고정 검증(제목·설명 템플릿).
assert all(kw in INDEX_TITLE for kw in INDEX_TITLE_KEYWORDS), f"INDEX_TITLE 키워드 누락: {INDEX_TITLE!r}"
assert all(kw in INDEX_DESC_FULL for kw in INDEX_DESC_KEYWORDS), "INDEX_DESC_FULL 키워드 누락"
assert all(kw in INDEX_DESC_LONG for kw in INDEX_DESC_KEYWORDS), "INDEX_DESC_LONG 키워드 누락"


def index_meta_description(stats: dict) -> str:
    """메인 meta description — 실측 건수 자동 주입, 95~115자(HUB_META_DESC_MIN/MAX) 유지."""
    vals = {"live": stats["active"], "nologin": stats["nologin"], "today": stats["today_close"]}
    full = INDEX_DESC_FULL.format(**vals)
    if len(full) > HUB_META_DESC_MAX_CHARS:
        full = fit_meta_description(full, max_chars=HUB_META_DESC_MAX_CHARS, target_chars=HUB_META_DESC_MAX_CHARS)
    if len(full) < HUB_META_DESC_MIN_CHARS:
        long = INDEX_DESC_LONG.format(**vals)
        full = fit_meta_description(long, max_chars=HUB_META_DESC_MAX_CHARS, target_chars=HUB_META_DESC_MAX_CHARS)
    if not (HUB_META_DESC_MIN_CHARS <= len(full) <= HUB_META_DESC_MAX_CHARS):
        raise SystemExit(
            f"[오류] index.html meta description 길이가 {HUB_META_DESC_MIN_CHARS}~{HUB_META_DESC_MAX_CHARS}자가 아닙니다 ({len(full)}자): {full}"
        )
    return full


def apply_index_head_meta(html_text: str, desc: str) -> str:
    """메인 index.html <head>의 A안 메타 태그와 CollectionPage name·description을 실측 desc로 맞춘다."""
    def sub_once(pattern: str, repl: str, label: str) -> None:
        nonlocal html_text
        new_text, n = re.subn(pattern, lambda m: m.group(1) + repl + m.group(2), html_text, count=1)
        if n != 1:
            raise SystemExit(f"[오류] index.html에서 {label} 메타 태그를 정확히 1곳에서 찾지 못했습니다({n}곳).")
        html_text = new_text

    title_esc = esc(INDEX_TITLE)
    desc_esc = esc(desc)
    sub_once(r"(<title>).*?(</title>)", title_esc, "<title>")
    sub_once(r'(<meta name="description" content=")[^"]*(">)', desc_esc, "meta description")
    sub_once(r'(<meta property="og:title" content=")[^"]*(">)', title_esc, "og:title")
    sub_once(r'(<meta property="og:description" content=")[^"]*(">)', desc_esc, "og:description")
    sub_once(r'(<meta name="twitter:title" content=")[^"]*(">)', title_esc, "twitter:title")
    sub_once(r'(<meta name="twitter:description" content=")[^"]*(">)', desc_esc, "twitter:description")
    # CollectionPage JSON-LD name·description도 같은 문구로 맞춘다(검색 결과 제목·설명과 구조화 데이터 일치)
    json_title = INDEX_TITLE.replace("\\", "\\\\").replace('"', '\\"')
    json_desc = desc.replace("\\", "\\\\").replace('"', '\\"')
    cp_pat = (
        r'("@type": "CollectionPage",\s*"@id": "https://peanutpick\.com/#webpage",\s*'
        r'"url": "https://peanutpick\.com/",\s*"name": ")[^"]*(",\s*"description": ")[^"]*(")'
    )
    html_text, n_cp = re.subn(
        cp_pat,
        lambda m: m.group(1) + json_title + m.group(2) + json_desc + m.group(3),
        html_text,
        count=1,
    )
    if n_cp != 1:
        raise SystemExit(f"[오류] index.html CollectionPage name·description을 찾지 못했습니다({n_cp}곳).")
    return html_text


def build_index_faq_jsonld(stats: dict, today: date) -> str:
    """메인(/) <head> FAQPage JSON-LD — 화면 UI 없이 구조화 데이터만(2026-12-28 지시). 실측 건수 자동 주입."""
    label = f"{today.month}월 {today.day}일"
    active = stats["active"]
    nologin = stats["nologin"]
    cats = stats["cats"]
    pct = round(nologin * 100 / max(1, active))
    qa = [
        (
            "피넛Pick은 어떤 사이트인가요?",
            "피넛Pick은 무료 기프티콘·상품권·설문·퀴즈 이벤트를 매일 원문으로 검증해 한곳에 모아 보여 주는 이벤트 모음 사이트입니다. "
            f"{label} 기준 진행 중인 이벤트는 {active}건이며 커피·음료 {cats.get('coffee', 0)}건, 상품권 {cats.get('giftcard', 0)}건, "
            f"경품·굿즈 {cats.get('goods', 0)}건, 포인트 {cats.get('point', 0)}건이 실려 있습니다.",
        ),
        (
            "무로그인 이벤트가 무엇인가요?",
            "로그인·본인인증 없이 성함·휴대폰 번호 등 경품 발송에 필요한 최소 정보만 입력하면 참여할 수 있는 공고입니다. "
            f"{label} 기준 진행 중 이벤트 {active}건 중 {nologin}건(약 {pct}%)이 무로그인 이벤트이며, "
            "무로그인 공고만 따로 모은 https://peanutpick.com/no-login/ 페이지에서 확인할 수 있습니다.",
        ),
        (
            "이벤트는 하루에 몇 번 갱신되나요?",
            "피넛Pick은 하루 두 차례(오전·오후 KST) 새 공고를 원문과 대조해 검증·반영하고, "
            f"마감 시각이 지난 이벤트는 진행 중 목록에서 내려 마감 아카이브로 옮깁니다. {label} 기준 오늘 마감 {stats['today_close']}건, "
            f"3일 내 마감 {stats['soon']}건입니다.",
        ),
        (
            "피넛Pick의 이벤트는 무료인가요? 어떤 기준으로 검증하나요?",
            "참여와 열람은 모두 무료입니다. 발행처 공식 원문 확인, 마감일·당첨 인원·참여 방식 대조, "
            "공식 참여 링크 HTTP 200 점검, 자동 수집 후 사람 검수 순서로 확인한 공고만 싣습니다. "
            "응모·당첨자 선정·경품 지급은 각 주최 기관이 진행하며, 광고·협찬 여부는 목록 노출이나 순서에 영향을 주지 않습니다.",
        ),
    ]
    data = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "@id": SITE + "/#faq",
        "name": "피넛Pick 자주 묻는 질문",
        "mainEntity": [
            {
                "@type": "Question",
                "name": q,
                "acceptedAnswer": {"@type": "Answer", "text": a},
            }
            for q, a in qa
        ],
    }
    body = json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")
    return "\n" + '<script type="application/ld+json" id="ssr-faq-jsonld">' + body + "</script>\n"


def kst_live_date_script() -> str:
    """목록 페이지 상단 라이브 표시(#liveDate)의 날짜를 브라우저에서 오늘 KST 날짜(YYYY.MM.DD)로 맞춘다.
    자정(KST)을 지나 오전 수집 전이어도 화면에는 항상 오늘 날짜가 뜬다. seo <meta>·JSON-LD·sitemap 날짜는 건드리지 않는다."""
    return (
        "<script>(function(){var e=document.getElementById('liveDate');if(!e)return;"
        "function p(n){return (n<10?'0':'')+n;}"
        "function u(){var t=new Date(Date.now()+9*3600000);"
        "e.textContent=t.getUTCFullYear()+'.'+p(t.getUTCMonth()+1)+'.'+p(t.getUTCDate())+' 실시간 집계';}"
        "u();setInterval(u,60000);})();</script>"
    )


HOT_TOGGLE_SCRIPT = (
    "<script>(function(){var tabs=document.querySelectorAll('.hot-toggle [data-hot-tab]');"
    "var panels=document.querySelectorAll('[data-hot-panel]');if(!tabs.length||!panels.length)return;"
    "function show(name){for(var i=0;i<tabs.length;i++){tabs[i].setAttribute('aria-selected',tabs[i].getAttribute('data-hot-tab')===name?'true':'false');}"
    "for(var j=0;j<panels.length;j++){if(panels[j].getAttribute('data-hot-panel')===name){panels[j].removeAttribute('hidden');}else{panels[j].setAttribute('hidden','');}}}"
    "for(var k=0;k<tabs.length;k++){tabs[k].addEventListener('click',function(){show(this.getAttribute('data-hot-tab'));});}"
    "})();</script>"
)
HOT_PATH = "/hot/"
HOT_URL = SITE + HOT_PATH
HOT_TITLE = "로그인 없는 이벤트 TOP 10"
HOT_HERO_TITLE = "로그인 없는 이벤트 TOP 10"  # /hot/ 화면 히어로 제목(허브 4종과 같은 템플릿)
HOT_PAGE_SIZE = 10

# 마감 캘린더 (/calendar/) — deadline >= today 진행 중 이벤트를 날짜별로 묶은 정적 마감 캘린더(+ /calendar.ics 구독 버튼)
CALENDAR_PAGE_PATH = "/calendar/"
CALENDAR_PAGE_URL = SITE + CALENDAR_PAGE_PATH

# 독립 정적 서비스 페이지 — /saju/(오늘의 사주·궁합), /lotto/(사주 로또번호 추천).
# 페이지 HTML은 별도 정적 파일이며 build_seo.py는 사이트맵에만 수록한다(클라이언트 계산 전용, 서버비 $0).
SAJU_PATH = "/saju/"
SAJU_URL = SITE + SAJU_PATH
LOTTO_PATH = "/lotto/"
LOTTO_URL = SITE + LOTTO_PATH
# 자주 묻는 질문 모음 (/faq/) — 허브 푸터 FAQ 링크가 가리키는 정적 페이지(build_faq.py가 생성). build_seo.py는 사이트맵에만 수록한다.
FAQ_PAGE_PATH = "/faq/"
FAQ_PAGE_URL = SITE + FAQ_PAGE_PATH
CALENDAR_PAGE_TITLE = "기프티콘 이벤트 마감 캘린더"

# ── 대용량 목록 정적 페이지 분할 (2026-12-30) ──────────────────────────────
# /calendar/·/sns/·/giftcard/ 처럼 카드가 수백 장인 페이지만 메인 SSR 상한과 같은 60장 단위로
# 정적 분할한다(/sns/page/2/ …). 각 페이지는 자기 canonical·제목·설명·ItemList JSON-LD를 갖고,
# 모든 카드는 어느 페이지엔가 SSR로 그대로 남는다(빈 JS 렌더 없음 · 크롤러는 페이지 이동 링크를 따라감).
LIST_PAGE_SIZE = 60
# 2026-12-31: 무거운 랜딩 4곳(coffee 191·public 164·big 108·no-login 105장)도 같은 60장 단위 분할 적용(약 400KB → 140~160KB대).
PAGINATED_LANDING_SLUGS = (
    "sns", "giftcard", "deadline", "apptech", "month-2027-01",
    "coffee", "public", "big", "no-login",
)


def list_page_count(total: int, page_size: int = LIST_PAGE_SIZE) -> int:
    return max(1, (total + page_size - 1) // page_size)


def landing_page_url(page: dict, pageno: int = 1) -> str:
    return landing_url(page) if pageno == 1 else f"{landing_url(page)}page/{pageno}/"


def calendar_page_url(pageno: int = 1) -> str:
    return CALENDAR_PAGE_URL if pageno == 1 else f"{CALENDAR_PAGE_URL}page/{pageno}/"


def build_pager_nav(base_path: str, pageno: int, total_pages: int, aria_label: str) -> str:
    """목록 페이지 이동 내비게이션 — 이전/다음 + 모든 페이지 번호(크롤러가 모든 목록 페이지에 닿도록)."""
    def href(p: int) -> str:
        return base_path if p == 1 else f"{base_path}page/{p}/"

    out = [f'  <nav class="pager" aria-label="{esc(aria_label)}">\n']
    if pageno > 1:
        out.append(f'    <a class="pg" href="{href(pageno - 1)}" rel="prev">← 이전</a>\n')
    else:
        out.append('    <span class="pg is-off">← 이전</span>\n')
    for p in range(1, total_pages + 1):
        if p == pageno:
            out.append(f'    <span class="pg-num is-cur" aria-current="page">{p}</span>\n')
        else:
            out.append(f'    <a class="pg-num" href="{href(p)}">{p}</a>\n')
    if pageno < total_pages:
        out.append(f'    <a class="pg" href="{href(pageno + 1)}" rel="next">다음 →</a>\n')
    else:
        out.append('    <span class="pg is-off">다음 →</span>\n')
    out.append('  </nav>')
    return "".join(out)


LANDING_H1_SUB_CSS = """  /* ── /giftcard/ H1 바로 아래 부제목/요약 줄 (2027-01-02) ── */
  .h1-sub { margin-top: 2px; font-size: 12.5px; font-weight: 600; line-height: 1.4; color: var(--quiet); }
"""

PAGER_CSS = """  /* ── 목록 페이지 이동 (대용량 랜딩·캘린더 정적 분할 page/2/ …) ── */
  .pager { display: flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: 6px; padding: 2px 0; }
  .pager .pg, .pager .pg-num { display: inline-flex; align-items: center; justify-content: center; min-width: 36px; min-height: 36px; padding: 0 11px; border-radius: 999px; background: var(--card); color: var(--text); font-size: 13px; font-weight: 600; text-decoration: none; }
  .pager a.pg:hover, .pager a.pg-num:hover { text-decoration: underline; }
  .pager .pg-num.is-cur { background: var(--key); color: var(--on-key); }
  .pager .is-off { background: var(--fill); color: var(--faint); }
"""

SNS_SORT_CSS = """  /* ── /sns/ 정렬 토글 (추천순 | 마감순 | 당첨 많은 순) — N1: 활성 #37352F/흰 글씨 · 비활성 #EFEFED/#37352F (2027-01-03) ── */
  .sns-sort { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 10px; }
  .sns-sort button { display: inline-flex; align-items: center; justify-content: center; min-height: 32px; padding: 0 13px; border: 0; border-radius: 999px; background: #EFEFED; color: #37352F; font: inherit; font-size: 12.5px; font-weight: 700; letter-spacing: -0.01em; line-height: 1; white-space: nowrap; cursor: pointer; -webkit-tap-highlight-color: transparent; transition: background-color 160ms ease, color 160ms ease; }
  .sns-sort button[aria-pressed="true"] { background: #37352F; color: #FFFFFF; }
  .sns-sort button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  @media (prefers-reduced-motion: reduce) { .sns-sort button { transition: none; } }
"""

SNS_SORT_SCRIPT = """<script>
(function () {
  var list = document.querySelector('.list[data-sns-list]');
  var bar = document.querySelector('.sns-sort');
  if (!list || !bar) return;
  var orig = Array.prototype.filter.call(list.children, function (el) { return el.tagName === 'ARTICLE' && el.classList.contains('card'); });
  if (!orig.length) return;
  var label = document.getElementById('snsSortLabel');
  var names = { reco: '추천순', deadline: '마감순', win: '당첨 많은 순' };
  function winOf(el) { var n = parseInt(el.getAttribute('data-winners') || '0', 10); return isNaN(n) ? 0 : n; }
  function dlOf(el) { return el.getAttribute('data-deadline') || '9999-12-31'; }
  function idOf(el) { return el.getAttribute('data-id') || ''; }
  function isPinned(el) { return !!el.querySelector('.badges .pill.official, .badges .pill.invite'); }
  function cmpByDeadline(a, b) {
    var i = dlOf(a), j = dlOf(b);
    if (i !== j) return i < j ? -1 : 1;
    i = winOf(a); j = winOf(b);
    if (i !== j) return j - i;
    i = idOf(a); j = idOf(b);
    return i < j ? -1 : (i > j ? 1 : 0);
  }
  function cmpByWin(a, b) {
    var i = winOf(a), j = winOf(b);
    if (i !== j) return j - i;
    return cmpByDeadline(a, b);
  }
  function pinnedFirst(cmp) {
    return function (a, b) {
      var pa = isPinned(a), pb = isPinned(b);
      if (pa !== pb) return pa ? -1 : 1;
      return cmp(a, b);
    };
  }
  function apply(mode) {
    var arr = orig.slice();
    if (mode === 'deadline') arr.sort(pinnedFirst(cmpByDeadline));
    else if (mode === 'win') arr.sort(pinnedFirst(cmpByWin));
    for (var k = 0; k < arr.length; k++) list.appendChild(arr[k]);
    var btns = bar.querySelectorAll('button[data-sns-sort]');
    for (var b = 0; b < btns.length; b++) btns[b].setAttribute('aria-pressed', btns[b].getAttribute('data-sns-sort') === mode ? 'true' : 'false');
    if (label) label.textContent = names[mode] || names.reco;
    try { sessionStorage.setItem('ppSnsSort', mode); } catch (e) {}
  }
  bar.addEventListener('click', function (e) {
    var t = e.target;
    var btn = t && t.closest ? t.closest('button[data-sns-sort]') : null;
    if (btn) apply(btn.getAttribute('data-sns-sort'));
  });
  var saved = '';
  try { saved = sessionStorage.getItem('ppSnsSort') || ''; } catch (e) {}
  if (saved === 'deadline' || saved === 'win') apply(saved);
})();
</script>"""

# 오늘의 맛집 TOP 10 (/food/) — food.json을 build_food.py가 정적 페이지(food/index.html + food/{slug}/index.html)로 생성한다.
# build_seo.py는 사이트맵에 /food/와 매장별 페이지를 넣기만 한다(페이지 내용은 건드리지 않는다).
FOOD_PATH = "/food/"
FOOD_URL = SITE + FOOD_PATH
FOOD_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

# 실시간 이슈 TOP 10 (/issue/) — issue.json을 build_issue.py가 정적 페이지(issue/index.html + issue/{slug}/index.html)로 생성한다.
# build_seo.py는 사이트맵에 /issue/와 이슈별 페이지를 넣기만 한다(페이지 내용은 건드리지 않는다).
ISSUE_PATH = "/issue/"
ISSUE_URL = SITE + ISSUE_PATH

# 실시간 검색어 TOP 10 (/trend/) — trend.json을 build_trend.py가 정적 페이지(trend/index.html + trend/{slug}/index.html)로 생성한다.
# build_seo.py는 사이트맵에 /trend/와 키워드별 페이지를 넣기만 한다(페이지 내용은 건드리지 않는다).
TREND_PATH = "/trend/"
TREND_URL = SITE + TREND_PATH

# 오늘의 카페·빵집 TOP 10 (/cafe/) — cafe.json을 build_cafe.py가 정적 페이지(cafe/index.html + cafe/{slug}/index.html)로 생성한다.
# build_seo.py는 사이트맵에 /cafe/와 매장별 페이지를 넣기만 한다(페이지 내용은 건드리지 않는다).
CAFE_PATH = "/cafe/"
CAFE_URL = SITE + CAFE_PATH

# 오늘의 퀴즈 정답 TOP 10 (/quiz/) — quiz.json을 build_quiz.py가 정적 페이지(quiz/index.html + quiz/{slug}/index.html)로 생성한다.
# build_seo.py는 사이트맵에 /quiz/와 퀴즈별 페이지를 넣기만 한다(페이지 내용은 건드리지 않는다).
QUIZ_PATH = "/quiz/"
QUIZ_URL = SITE + QUIZ_PATH

# 오늘의 특가·1+1 TOP 10 (/deal/) — deal.json을 build_deal.py가 정적 페이지(deal/index.html + deal/{slug}/index.html)로 생성한다.
# build_seo.py는 사이트맵에 /deal/와 특가별 페이지를 넣기만 한다(페이지 내용은 건드리지 않는다).
DEAL_PATH = "/deal/"
DEAL_URL = SITE + DEAL_PATH

# 6개 콘텐츠 허브(맛집 /food/ · 이슈 /issue/ · 검색어 /trend/ · 카페 /cafe/ · 퀴즈 /quiz/ · 특가 /deal/) — llms-full.txt·rss.xml에
# 최신 항목 요약과 URL을 함께 실어 AI 답변 엔진과 RSS 구독기가 모든 섹션을 읽을 수 있게 한다.
# (페이지 HTML은 각 build_*.py가 만들고, build_seo.py는 읽기만 한다.)
CONTENT_HUBS = (
    {
        "slug": "food",
        "path": FOOD_PATH,
        "json": "food.json",
        "label": "오늘의 맛집 TOP 10",
        "name_key": "name",
        "sub_key": "region",
        "brief_key": "summary",
        "rss_category": "오늘의 맛집",
    },
    {
        "slug": "issue",
        "path": ISSUE_PATH,
        "json": "issue.json",
        "label": "실시간 이슈 TOP 10",
        "name_key": "title",
        "sub_key": "category",
        "brief_key": "og_sub",
        "rss_category": "실시간 이슈",
    },
    {
        "slug": "trend",
        "path": TREND_PATH,
        "json": "trend.json",
        "label": "실시간 검색어 TOP 10",
        "name_key": "keyword",
        "sub_key": "category",
        "brief_key": "og_sub",
        "rss_category": "실시간 검색어",
    },
    {
        "slug": "cafe",
        "path": CAFE_PATH,
        "json": "cafe.json",
        "label": "오늘의 카페·빵집 TOP 10",
        "name_key": "name",
        "sub_key": "region",
        "brief_key": "summary",
        "rss_category": "오늘의 카페·빵집",
    },
    {
        "slug": "quiz",
        "path": QUIZ_PATH,
        "json": "quiz.json",
        "label": "오늘의 퀴즈 정답 TOP 10",
        "name_key": "detail_title",
        "sub_key": "app",
        "brief_key": "og_sub",
        "rss_category": "오늘의 퀴즈 정답",
    },
    {
        "slug": "deal",
        "path": DEAL_PATH,
        "json": "deal.json",
        "label": "오늘의 특가·1+1 TOP 10",
        "name_key": "name",
        "sub_key": "category",
        "brief_key": "summary",
        "rss_category": "오늘의 특가·1+1",
    },
)


def load_content_hub(root: Path, hub: dict) -> dict | None:
    """콘텐츠 허브 JSON(food.json 등)을 읽는다. 없거나 items가 비었으면 None."""
    try:
        data = json.loads((root / hub["json"]).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list) or not data["items"]:
        return None
    return data


def load_content_hubs(root: Path) -> list[tuple[dict, dict | None]]:
    return [(hub, load_content_hub(root, hub)) for hub in CONTENT_HUBS]


def content_item_brief(hub: dict, it: dict) -> str:
    """콘텐츠 항목 한 줄 요약 — 이슈·검색어는 og_sub, 맛집·카페는 summary의 앞부분."""
    raw = str(it.get(hub.get("brief_key") or "summary") or "").strip()
    if not raw:
        raw = str(it.get("summary") or "").strip()
    raw = " ".join(raw.split())
    if hub["brief_key"] == "summary":
        raw = re.split(r"\s+[—–]\s+", raw, maxsplit=1)[0].strip()
    return raw.rstrip(" .")[:90].strip()


def content_item_line(hub: dict, it: dict) -> str:
    """'1위 이름 (지역) — 요약' 형태의 한 줄."""
    name = str(it.get(hub["name_key"]) or "").strip()
    sub = str(it.get(hub["sub_key"]) or "").strip()
    brief = content_item_brief(hub, it)
    head = f"{name} ({sub})" if sub else name
    return f"{head} — {brief}" if brief else head


def content_item_url(hub: dict, it: dict) -> str:
    slug = str(it.get("slug") or "").strip()
    return f"{SITE}{hub['path']}{slug}/" if slug else SITE + hub["path"]


def load_cafe_sitemap_info(fallback_date: str) -> tuple[str, list[str]]:
    """cafe.json에서 (lastmod, 매장 slug 목록)을 읽는다. 파일이 없거나 잘못됐으면 (fallback_date, [])."""
    try:
        data = json.loads((ROOT / "cafe.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback_date, []
    if not isinstance(data, dict):
        return fallback_date, []
    lastmod = str(data.get("updated_at") or fallback_date)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod):
        lastmod = fallback_date
    slugs = [
        str(it.get("slug") or "").strip()
        for it in (data.get("items") or [])
        if isinstance(it, dict) and FOOD_SLUG_RE.match(str(it.get("slug") or "").strip())
    ]
    return lastmod, slugs


def load_trend_sitemap_info(fallback_date: str) -> tuple[str, list[str]]:
    """trend.json에서 (lastmod, 키워드 slug 목록)을 읽는다. 파일이 없거나 잘못됐으면 (fallback_date, [])."""
    try:
        data = json.loads((ROOT / "trend.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback_date, []
    if not isinstance(data, dict):
        return fallback_date, []
    lastmod = str(data.get("updated_at") or fallback_date)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod):
        lastmod = fallback_date
    slugs = [
        str(it.get("slug") or "").strip()
        for it in (data.get("items") or [])
        if isinstance(it, dict) and FOOD_SLUG_RE.match(str(it.get("slug") or "").strip())
    ]
    return lastmod, slugs


def load_issue_sitemap_info(fallback_date: str) -> tuple[str, list[str]]:
    """issue.json에서 (lastmod, 이슈 slug 목록)을 읽는다. 파일이 없거나 잘못됐으면 (fallback_date, [])."""
    try:
        data = json.loads((ROOT / "issue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback_date, []
    if not isinstance(data, dict):
        return fallback_date, []
    lastmod = str(data.get("updated_at") or fallback_date)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod):
        lastmod = fallback_date
    slugs = [
        str(it.get("slug") or "").strip()
        for it in (data.get("items") or [])
        if isinstance(it, dict) and FOOD_SLUG_RE.match(str(it.get("slug") or "").strip())
    ]
    return lastmod, slugs


def load_food_sitemap_info(fallback_date: str) -> tuple[str, list[str]]:
    """food.json에서 (lastmod, 매장 slug 목록)을 읽는다. 파일이 없거나 잘못됐으면 (fallback_date, [])."""
    try:
        data = json.loads((ROOT / "food.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback_date, []
    if not isinstance(data, dict):
        return fallback_date, []
    lastmod = str(data.get("updated_at") or fallback_date)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod):
        lastmod = fallback_date
    slugs = [
        str(it.get("slug") or "").strip()
        for it in (data.get("items") or [])
        if isinstance(it, dict) and FOOD_SLUG_RE.match(str(it.get("slug") or "").strip())
    ]
    return lastmod, slugs


def load_quiz_sitemap_info(fallback_date: str) -> tuple[str, list[str]]:
    """quiz.json에서 (lastmod, 퀴즈 slug 목록)을 읽는다. 파일이 없거나 잘못됐으면 (fallback_date, [])."""
    try:
        data = json.loads((ROOT / "quiz.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback_date, []
    if not isinstance(data, dict):
        return fallback_date, []
    lastmod = str(data.get("updated_at") or fallback_date)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod):
        lastmod = fallback_date
    slugs = [
        str(it.get("slug") or "").strip()
        for it in (data.get("items") or [])
        if isinstance(it, dict) and FOOD_SLUG_RE.match(str(it.get("slug") or "").strip())
    ]
    return lastmod, slugs


def load_quiz_answer_items(root: Path) -> tuple[dict | None, list[dict]]:
    """quiz.json에서 '오늘의 앱테크 퀴즈' 교차 확인 정답(verified=true)만 읽는다.

    /answers/의 '오늘의 앱테크 퀴즈 정답 바로가기' 섹션·ItemList·FAQ에만 쓴다.
    quiz.json이 없거나 형식이 어긋나면 빈 목록을 돌려주고 섹션을 생략한다 — 추측으로 채우지 않는다.
    """
    try:
        data = json.loads((root / "quiz.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, []
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None, []
    items = []
    for it in data["items"]:
        if not isinstance(it, dict):
            continue
        slug = str(it.get("slug") or "").strip()
        answer = " ".join(str(it.get("answer") or "").split())
        app = str(it.get("app") or "").strip()
        if it.get("verified") is not True or not slug or not FOOD_SLUG_RE.match(slug) or not answer or not app:
            continue
        items.append(it)
    items.sort(key=lambda it: (it.get("rank") if isinstance(it.get("rank"), int) else 999, str(it.get("slug"))))
    return data, items


def load_deal_sitemap_info(fallback_date: str) -> tuple[str, list[str]]:
    """deal.json에서 (lastmod, 특가 slug 목록)을 읽는다. 파일이 없거나 잘못됐으면 (fallback_date, [])."""
    try:
        data = json.loads((ROOT / "deal.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback_date, []
    if not isinstance(data, dict):
        return fallback_date, []
    lastmod = str(data.get("updated_at") or fallback_date)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod):
        lastmod = fallback_date
    slugs = [
        str(it.get("slug") or "").strip()
        for it in (data.get("items") or [])
        if isinstance(it, dict) and FOOD_SLUG_RE.match(str(it.get("slug") or "").strip())
    ]
    return lastmod, slugs

# RSS 피드 (/rss.xml) — 진행 중 이벤트(마감 임박순 상위 N건) + 오늘의 퀴즈 정답 모음 (/answers/)
RSS_PATH = "/rss.xml"
RSS_URL = SITE + RSS_PATH
RSS_ITEM_LIMIT = 50

# 마감 캘린더 (/calendar.ics) — RFC 5545 iCalendar. deadline >= today 인 공개 이벤트를 종일 일정으로 담는다.
CALENDAR_PATH = "/calendar.ics"
CALENDAR_URL = SITE + CALENDAR_PATH
CALENDAR_PRODID = "-//TodayJupjup//KR"
CALENDAR_NAME = "피넛Pick 마감 캘린더"
CALENDAR_TZID = "Asia/Seoul"

# AI용 문서(llms.txt·llms-full.txt)의 HTML 페이지 링크에만 붙이는 유입 표식 (canonical·sitemap에는 붙이지 않는다)
# llms.txt·llms-full.txt에서 온 유입은 _middleware.js가 refAiBy['llms']로 따로 센다.
AI_REF_QUERY = "ref=llms"

# ── 광고·스폰서 격리 불변식 (프리티켓式 광고 격리 규칙) ─────────────────────────
# events.json의 이벤트 객체에 "sponsored": true 또는 "ad": true 가 붙은 유료 광고·스폰서 슬롯은
# 검색·수집·AI·오픈데이터 산출물(sitemap.xml, rss.xml, llms.txt, llms-full.txt, calendar.ics,
# 공개 events.json, /e/{id}/ 상세, 랜딩 페이지, /answers/, /ended/, index.html SSR 카드)에
# 절대 넣지 않는다. 유료 광고는 AD·스폰서 표기를 단 별도 광고 영역에만 노출한다.
# 새 산출물을 추가할 때도 반드시 load_events()가 돌려준(필터된) events만 사용해야 한다.
SPONSOR_FLAG_KEYS = ("sponsored", "ad")


# ────────────────────────────── 공통 도우미 ──────────────────────────────


def esc(value) -> str:
    """HTML 텍스트·속성용 이스케이프."""
    return html.escape("" if value is None else str(value), quote=True)


def site_org_node() -> dict:
    """사이트 공통 Organization 노드 — 메인 index.html의 #organization과 같은 @id·내용.
    하위 페이지(랜딩·허브·가이드·상세)가 publisher/author로 참조하는 @id를 같은 @graph 안에서 정의해 둔다."""
    return {
        "@type": "Organization",
        "@id": SITE + "/#organization",
        "name": "Peanut Studio",
        "url": SITE + "/",
        "email": "peanut.minho@gmail.com",
        "logo": {"@type": "ImageObject", "url": SITE + ICON_URL_512, "width": 512, "height": 512},
        "sameAs": list(ORG_SAME_AS),
    }


def safe_url(url) -> str:
    u = str(url or "").strip()
    return u if u.startswith(("https://", "http://")) else "#"


# ── 카드 제목 → /e/{id}/ 상세 페이지 링크 (2026-12-27 원민호님 승인 B안) ──
# 상세 페이지 중 사이트 내 정적 링크가 없던 고아 페이지에 내부 링크를 만들기 위해,
# 모든 이벤트 카드의 제목(h2.title)을 해당 상세 페이지 링크로 바꾼다.
# ('자세히' 배지 span.hint는 2026-12-28 원민호님 요청으로 제거 — /e/{id}/ 링크는 그대로 유지)
EVENT_DETAIL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def event_detail_href(ev_or_id) -> str | None:
    """/e/{id}/ 상세 주소. id가 없거나 주소에 쓸 수 없는 문자면 None(링크하지 않음 → 404 방지)."""
    raw = ev_or_id.get("id") if isinstance(ev_or_id, dict) else ev_or_id
    eid = str(raw or "").strip()
    if not eid or not EVENT_DETAIL_ID_RE.match(eid):
        return None
    return f"{EVENT_DETAIL_PREFIX}{eid}/"


def card_title_link_html(ev: dict) -> str:
    """카드 h2.title 안쪽 — /e/{id}/ 상세 링크('자세히' 배지 없음). id가 없으면 제목만(평문)."""
    title = esc(ev.get("title"))
    href = event_detail_href(ev)
    if not href:
        return title
    return f'<a class="title" href="{esc(href)}">{title}</a>'


def assert_card_title_links(text: str, expected_cards: int, label: str) -> None:
    """이벤트 카드의 제목(h2.title)이 '자세히' 배지 없이 /e/{id}/ 상세 페이지 링크인지 검증
    (2026-12-27 승인 B안 · 2026-12-28 '자세히' 배지 제거)."""
    blocks = re.findall(r'<article class="card[ "][^>]*>.*?</article>', text, flags=re.S)
    if len(blocks) != expected_cards:
        raise SystemExit(f"[검증 실패] {label}: 카드 블록 {len(blocks)}개 ≠ 카드 {expected_cards}개")
    if '<span class="hint">' in text:
        raise SystemExit(f"[검증 실패] {label}: 카드에 '자세히' 배지(span.hint)가 남아 있습니다(0건이어야 함).")
    link_count = text.count('<a class="title" href="')
    if link_count != expected_cards:
        raise SystemExit(
            f'[검증 실패] {label}: 제목 상세 링크 <a class="title" href="..."> {link_count}개 ≠ 카드 {expected_cards}개'
        )
    for block in blocks:
        id_m = re.search(r'data-id="([^"]+)"', block)
        eid = id_m.group(1) if id_m else ""
        m = re.search(
            r'<h2 class="title"><a class="title" href="([^"]+)">(.*?)</a></h2>',
            block,
            flags=re.S,
        )
        if not m:
            raise SystemExit(
                f"[검증 실패] {label}: 카드 {eid} 제목이 상세 페이지 링크(h2.title > a.title, '자세히' 배지 없음)가 아닙니다."
            )
        href = m.group(1)
        if not href.endswith(f"/e/{eid}/"):
            raise SystemExit(
                f"[검증 실패] {label}: 카드 {eid} 제목 링크 {href} 가 /e/{eid}/ 상세 페이지가 아닙니다."
            )
        if "<span" in m.group(2):
            raise SystemExit(
                f"[검증 실패] {label}: 카드 {eid} 제목 안에 '자세히' 배지 같은 태그가 남아 있습니다."
            )


def ai_ref_url(url) -> str:
    """llms.txt·llms-full.txt 안의 피넛Pick HTML 페이지 링크 뒤에 ?ref=llms를 붙인다.

    AI 답변에서 인용·유입된 방문을 구분하기 위한 표식으로, llms 문서 전용이다.
    canonical <link>·sitemap.xml·events.json·SKILL.md 링크에는 절대 붙이지 않는다.
    """
    u = str(url or "").strip()
    if not u.startswith(SITE):
        return u
    if "ref=" in u:
        return u
    return u + ("&" if "?" in u else "?") + AI_REF_QUERY


# ── meta description 길이 제한 (네이버 서치어드바이저 권장 80자 이하) ──
MAX_META_DESC_CHARS = 80     # 모든 생성 페이지 meta description 하드 상한(디코딩·이스케이프 모두)
META_DESC_TARGET_CHARS = 78   # 새로 쓰는 문구의 목표 길이(이스케이프 여유 2자)
META_DESC_SEEN: list[tuple[str, int, int]] = []


def clip_meta_text(text: str, limit: int) -> str:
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
    cut = cut.rstrip(" ,·-—:/(")
    if not cut:
        cut = text[: limit - 1].rstrip(" ,·-—:/(")
    return cut + "…"


def fit_meta_description(text: str, max_chars: int = MAX_META_DESC_CHARS, target_chars: int = META_DESC_TARGET_CHARS) -> str:
    """meta description을 target_chars 이하(HTML 이스케이프 포함 max_chars 이하)로 맞춘다.

    기본값은 78자 이하(이스케이프 포함 80자 이하). 2027-01-02 승인으로 핵심 허브 7종만
    95~115자 long description을 쓰므로 max_chars=115로 호출한다.
    """
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    limit = min(target_chars, max_chars)
    while limit > 8:
        cand = clip_meta_text(flat, limit)
        if len(esc(cand)) <= max_chars:
            return cand
        limit -= 1
    return clip_meta_text(flat, limit)


# 2027-01-02 승인: 핵심 허브 meta description을 95~115자로 강화(나머지 페이지는 기존 ≤80자 유지)
# 2027-01-02 추가 지시: coffee·big·apptech·public·month-2027-01도 95~115자 롱 문구 적용.
HUB_META_DESC_MIN_CHARS = 95
HUB_META_DESC_MAX_CHARS = 115
LANDING_LONG_META_SLUGS = (
    "giftcard", "deadline", "no-login", "survey", "naverpay",
    "coffee", "big", "apptech", "public", "month-2027-01",
)


def assert_meta_description(text: str, label: str, max_len: int = MAX_META_DESC_CHARS, raw_max_len: int | None = None, min_len: int | None = None) -> None:
    """meta description(과 og:description·twitter:description)이 상한 이하이고 서로 같은지 검증.

    기본 상한은 모든 페이지 공통 80자. /e/ 상세는 CTR 개선(2027-01-01)으로 110자,
    핵심 허브 7종은 2027-01-02 승인으로 95~115자(최소 길이 포함)를 넘겨 호출한다.
    """
    if raw_max_len is None:
        raw_max_len = max_len
    m = re.search(r'<meta name="description" content="([^"]*)">', text)
    if not m:
        raise SystemExit(f"[검증 실패] {label}: meta description이 없습니다.")
    raw = m.group(1)
    decoded = html.unescape(raw)
    for prop, pat in (
        ("og:description", r'<meta property="og:description" content="([^"]*)">'),
        ("twitter:description", r'<meta name="twitter:description" content="([^"]*)">'),
    ):
        m2 = re.search(pat, text)
        if not m2:
            raise SystemExit(f"[검증 실패] {label}: {prop}가 없습니다.")
        if m2.group(1) != raw:
            raise SystemExit(f"[검증 실패] {label}: {prop}가 meta description과 다릅니다.")
    if len(decoded) > max_len or len(raw) > raw_max_len:
        raise SystemExit(
            f"[검증 실패] {label}: meta description이 너무 깁니다 ({len(decoded)}자, 이스케이프 포함 {len(raw)}자 > {max_len}자/{raw_max_len}자): {decoded[:60]}…"
        )
    if min_len is not None and len(decoded) < min_len:
        raise SystemExit(
            f"[검증 실패] {label}: meta description이 너무 짧습니다 ({len(decoded)}자 < {min_len}자): {decoded}"
        )
    META_DESC_SEEN.append((label, len(decoded), len(raw)))


def parse_deadline(ev: dict) -> datetime | None:
    """deadline + deadline_time(없으면 23:59) → KST aware datetime."""
    deadline = str(ev.get("deadline") or "").strip()
    if not deadline:
        return None
    t = str(ev.get("deadline_time") or "23:59").strip()
    if not re.fullmatch(r"\d{2}:\d{2}", t):
        t = "23:59"
    try:
        return datetime.fromisoformat(f"{deadline}T{t}:00").replace(tzinfo=KST)
    except ValueError:
        try:
            return datetime.fromisoformat(f"{deadline}T23:59:00").replace(tzinfo=KST)
        except ValueError:
            return None


def parse_winners(winners) -> int:
    """'305명', '220명 (개인 200 · 단체 20팀)' 등에서 첫 숫자만 뽑는다 (index.html JS와 동일 규칙)."""
    if not winners:
        return 0
    m = re.search(r"(\d+)", str(winners).replace(",", ""))
    return int(m.group(1)) if m else 0


def fmt_short_date(iso: str | None, today: date) -> str:
    """index.html의 fmtShortDate()와 같은 표기: 올해면 '12.27(일)', 해가 바뀌면 '2027.01.03(일)'."""
    if not iso:
        return ""
    try:
        d = date.fromisoformat(str(iso))
    except ValueError:
        return str(iso)
    y = f"{d.year}." if d.year != today.year else ""
    return f"{y}{d.month:02d}.{d.day:02d}({WEEKDAYS[d.weekday()]})"


def fmt_full_date(d: date) -> str:
    return f"{d.isoformat()} ({WEEKDAYS[d.weekday()]})"


def fmt_kst(dt: datetime) -> str:
    return dt.astimezone(KST).strftime("%Y-%m-%d %H:%M")


def days_until(d: date, today: date) -> int:
    return (d - today).days


def replace_block(text: str, name: str, content: str, filename: str) -> str:
    """`<!-- {name}_START -->` 와 `<!-- {name}_END -->` 사이를 content로 교체한다."""
    start = f"<!-- {name}_START -->"
    end = f"<!-- {name}_END -->"
    i = text.find(start)
    j = text.find(end)
    if i == -1 or j == -1 or j < i:
        raise SystemExit(f"[오류] {filename}에 {start} … {end} 마커가 없습니다. 템플릿을 확인하세요.")
    return text[: i + len(start)] + content + text[j:]


def replace_block_optional(text: str, name: str, content: str) -> str:
    """마커가 있으면 교체하고, 템플릿에서 마커가 제거됐으면 그대로 둔다(SSR_TODAY 등 선택 블록)."""
    start = f"<!-- {name}_START -->"
    end = f"<!-- {name}_END -->"
    i = text.find(start)
    j = text.find(end)
    if i == -1 or j == -1 or j < i:
        return text
    return text[: i + len(start)] + content + text[j:]


# ────────────────────────────── 안전한 HTML 공백 축소(압축) ──────────────────────────────
# index.html은 인라인 <style>·<script>와 JSON-LD·주석이 섞여 있어서 일괄 압축하면 JS/CSS가 깨질 수 있다.
# 그래서 아래 4가지만 건드리지 않고(원문 그대로), 그 바깥의 HTML 마크업 공백만 안전하게 줄인다:
#   - <!-- ... --> (SSR 마커·Cloudflare 주석 보존)
#   - <script>...</script> (JSON-LD 포함), <style>...</style>, <pre>...</pre>, <textarea>...</textarea>
# 규칙(렌더링 결과 동일):
#   1) 연속 공백·줄바꿈을 공백 1칸으로 (HTML 일반 흐름에서는 원래도 1칸으로 접힘)
#   2) 태그 사이 공백은 양쪽 태그 중 하나라도 블록급(markup 구조) 태그일 때만 제거하고,
#      인라인 태그끼리(span·a·strong 등) 사이의 공백은 남긴다(글자 사이 간격 보존).
_HTML_PROTECTED_RE = re.compile(
    r"<!--.*?-->|<script\b[^>]*>.*?</script\s*>|<style\b[^>]*>.*?</style\s*>|"
    r"<pre\b[^>]*>.*?</pre\s*>|<textarea\b[^>]*>.*?</textarea\s*>",
    flags=re.S | re.I,
)
_HTML_BLOCK_TAGS = frozenset(
    """
    html head body meta link title base script style noscript template
    header footer main nav section article aside div p ul ol li dl dt dd
    h1 h2 h3 h4 h5 h6 table thead tbody tfoot tr th td caption
    form fieldset legend hr br figure figcaption details summary
    address blockquote option optgroup select source
    """.split()
)
_HTML_BETWEEN_TAGS_RE = re.compile(r"(<(/?)([a-zA-Z][a-zA-Z0-9:-]*)\b[^>]*>)\s+(?=<(/?)([a-zA-Z][a-zA-Z0-9:-]*)\b)")


def _html_between_tags_repl(m: re.Match) -> str:
    prev_tag = m.group(3).lower()
    next_tag = m.group(5).lower()
    if prev_tag in _HTML_BLOCK_TAGS or next_tag in _HTML_BLOCK_TAGS:
        return m.group(1)
    return m.group(1) + " "


def _minify_html_chunk(chunk: str) -> str:
    chunk = re.sub(r"[ \t\r\n\f\v]+", " ", chunk)
    return _HTML_BETWEEN_TAGS_RE.sub(_html_between_tags_repl, chunk)


def minify_html_whitespace(text: str) -> str:
    """HTML 공백만 안전하게 축소한다(script·style·pre·textarea·주석은 원문 보존)."""
    out: list[str] = []
    pos = 0
    for m in _HTML_PROTECTED_RE.finditer(text):
        out.append(_minify_html_chunk(text[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_minify_html_chunk(text[pos:]))
    return "".join(out)


def write_events_json_compact(root: Path, data: dict) -> int:
    """events.json을 들여쓰기 없는 압축 JSON으로 저장한다(스키마·필드 순서·값 그대로)."""
    text = events_compact_json(data) + "\n"
    (root / "events.json").write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


# ────────────────────────────── GEO 경량 피드 2종 (2027-01-01) ──────────────────────────────
# events.json(전체 아카이브·긴 note·steps·minutes 포함)은 그대로 두고, AI 에이전트가 통째로 읽기 가볍도록
# "지금 진행 중"과 "진행 중 + 무로그인"만 핵심 필드로 추린 파생 JSON을 빌드마다 자동 생성한다.
#   · events-active.json   : 진행 중(마감 전)만 — id·title·org·category·type·how·noLogin·deadline·deadline_time·
#                            reward·winners·url·detailUrl (events.json의 필드명을 그대로 존중)
#   · events-no-login.json : 진행 중 + how=='무로그인'만 — how·noLogin을 뺀 초경량 최소 필드(모든 항목이 무로그인)
ACTIVE_FEED_NAME = "events-active.json"
NO_LOGIN_FEED_NAME = "events-no-login.json"
ACTIVE_FEED_URL = f"{SITE}/{ACTIVE_FEED_NAME}"
NO_LOGIN_FEED_URL = f"{SITE}/{NO_LOGIN_FEED_NAME}"
FULL_FEED_URL = SITE + "/events.json"
NO_LOGIN_HOW = "무로그인"

LIGHT_FEED_FIELDS = {
    "id": "이벤트 고유 ID (예: ev-645)",
    "title": "이벤트 이름",
    "org": "주최 기관·기업",
    "category": "coffee(커피·음료) | giftcard(상품권) | goods(경품·굿즈) | point(포인트)",
    "type": "참여 유형: 퀴즈 | 설문 | 댓글 | 투표 | 응모 | 선착순",
    "how": "참여 방식: 무로그인 | SNS | 회원 로그인 | 네이버 로그인 | 카카오 로그인 | 본인인증 | 앱",
    "noLogin": "true면 로그인·본인인증 없이 바로 참여 가능",
    "deadline": "마감일 YYYY-MM-DD (Asia/Seoul)",
    "deadline_time": "마감 시각 HH:MM — null이면 해당 날짜 23:59 마감",
    "reward": "혜택·경품 내용(당첨 인원 포함)",
    "winners": "당첨 인원 표기 (예: 50명, 미표기)",
    "url": "주최 공식 참여 링크",
    "detailUrl": "피넛Pick 상세 페이지 URL — 참여 단계·메모·정답은 여기서 확인",
}


def light_feed_event(ev: dict, minimal: bool = False) -> dict:
    """경량 피드용 이벤트 한 건 — 필수 핵심 필드만, 긴 note·steps·minutes·channel·announced는 뺀다."""
    eid = str(ev.get("id"))
    how = str(ev.get("how") or "").strip()
    rec = {
        "id": eid,
        "title": " ".join(str(ev.get("title") or "").split()),
        "org": " ".join(str(ev.get("org") or "").split()),
        "category": ev.get("category"),
        "type": ev.get("type"),
    }
    if not minimal:
        rec["how"] = how
        rec["noLogin"] = how == NO_LOGIN_HOW
    rec.update(
        {
            "deadline": ev.get("deadline"),
            "deadline_time": ev.get("deadline_time") or None,
            "reward": " ".join(str(ev.get("reward") or "").split()),
            "winners": ev.get("winners"),
            "url": safe_url(ev.get("url")),
            "detailUrl": f"{SITE}/e/{eid}/",
        }
    )
    return {k: v for k, v in rec.items() if v not in (None, "")}


def build_light_feed(ongoing, now: datetime, data_updated: str, no_login_only: bool = False) -> dict:
    """경량 피드 최상위 객체 — updatedAt·count·fullFeed·events. 정렬은 마감 임박순(pinned 먼저)."""
    pairs = deadline_first_order(ongoing)
    if no_login_only:
        pairs = [(ev, dl) for ev, dl in pairs if str(ev.get("how") or "").strip() == NO_LOGIN_HOW]
    events = [light_feed_event(ev, minimal=no_login_only) for ev, _ in pairs]
    if no_login_only:
        filt = (
            "진행 중(마감 전, Asia/Seoul 기준)이면서 참여 방식(how)이 '무로그인'인 이벤트만 담았습니다. "
            "모든 항목이 로그인·본인인증 없이 바로 참여할 수 있습니다. 정렬은 마감 임박순."
        )
        fields = {k: v for k, v in LIGHT_FEED_FIELDS.items() if k not in ("how", "noLogin")}
    else:
        filt = (
            "진행 중(마감 전, Asia/Seoul 기준)인 이벤트만 담았습니다. 마감된 이벤트와 긴 메모(note)·참여 단계(steps)는 뺐습니다. "
            "정답·참여 단계·메모가 필요하면 detailUrl을 여세요. 정렬은 마감 임박순."
        )
        fields = dict(LIGHT_FEED_FIELDS)
    return {
        "updatedAt": now.isoformat(timespec="seconds"),
        "dataUpdated": data_updated,
        "count": len(events),
        "noLoginOnly": no_login_only,
        "filter": filt,
        "fullFeed": FULL_FEED_URL,
        "fields": fields,
        "events": events,
    }


def write_light_feed(root: Path, filename: str, feed: dict) -> tuple[str, int]:
    """경량 피드를 압축 JSON(한 줄)으로 저장하고 (텍스트, 바이트 수)를 돌려준다."""
    text = json.dumps(feed, ensure_ascii=False, separators=(",", ":")) + "\n"
    (root / filename).write_text(text, encoding="utf-8")
    return text, len(text.encode("utf-8"))


def validate_light_feed(text: str, expected_count: int, no_login_only: bool, label: str) -> dict:
    """경량 피드 자체 점검 — JSON 파싱·건수·필수 필드·fullFeed·무로그인 필터를 확인한다."""
    try:
        feed = json.loads(text)
    except json.JSONDecodeError as e:
        raise SystemExit(f"[검증 실패] {label}: JSON 파싱 오류: {e}")
    for key in ("updatedAt", "count", "fullFeed", "events"):
        if key not in feed:
            raise SystemExit(f"[검증 실패] {label}: 최상위 필드 '{key}'가 없습니다.")
    if feed.get("fullFeed") != FULL_FEED_URL:
        raise SystemExit(f"[검증 실패] {label}: fullFeed가 {FULL_FEED_URL!r}가 아닙니다: {feed.get('fullFeed')!r}")
    events = feed.get("events")
    if not isinstance(events, list) or len(events) != expected_count or feed.get("count") != expected_count:
        raise SystemExit(
            f"[검증 실패] {label}: 건수가 맞지 않습니다(events {len(events) if isinstance(events, list) else '?'} · count {feed.get('count')} ≠ 기대 {expected_count})"
        )
    required = ("id", "title", "deadline", "reward", "url", "detailUrl") if no_login_only else (
        "id", "title", "org", "category", "how", "noLogin", "deadline", "reward", "winners", "url", "detailUrl"
    )
    for ev in events:
        if not isinstance(ev, dict):
            raise SystemExit(f"[검증 실패] {label}: events[] 항목이 객체가 아닙니다.")
        missing = [k for k in required if k not in ev]
        if missing:
            raise SystemExit(f"[검증 실패] {label}: {ev.get('id')}에 필수 필드가 없습니다: {missing}")
        if not str(ev.get("detailUrl") or "").startswith(f"{SITE}/e/"):
            raise SystemExit(f"[검증 실패] {label}: {ev.get('id')} detailUrl 형식 오류: {ev.get('detailUrl')!r}")
        if no_login_only:
            if "how" in ev or "noLogin" in ev or "note" in ev:
                raise SystemExit(f"[검증 실패] {label}: {ev.get('id')} 초경량 피드에 불필요한 필드가 있습니다: {sorted(ev)}")
        elif ev.get("noLogin") is not (ev.get("how") == NO_LOGIN_HOW):
            raise SystemExit(f"[검증 실패] {label}: {ev.get('id')} noLogin이 how와 맞지 않습니다.")
    return feed


def write_light_feeds(root: Path, ongoing, now: datetime, data_updated: str) -> dict:
    """GEO 경량 피드 2종을 생성·검증·저장한다. events.json은 건드리지 않는다."""
    active_feed = build_light_feed(ongoing, now, data_updated, no_login_only=False)
    active_text, active_bytes = write_light_feed(root, ACTIVE_FEED_NAME, active_feed)
    validate_light_feed(active_text, len(ongoing), no_login_only=False, label=ACTIVE_FEED_NAME)
    nologin_pairs = [1 for ev, _ in ongoing if str(ev.get("how") or "").strip() == NO_LOGIN_HOW]
    no_login_feed = build_light_feed(ongoing, now, data_updated, no_login_only=True)
    no_login_text, no_login_bytes = write_light_feed(root, NO_LOGIN_FEED_NAME, no_login_feed)
    validate_light_feed(no_login_text, len(nologin_pairs), no_login_only=True, label=NO_LOGIN_FEED_NAME)
    return {
        "active_text": active_text,
        "active_count": active_feed["count"],
        "active_bytes": active_bytes,
        "no_login_text": no_login_text,
        "no_login_count": no_login_feed["count"],
        "no_login_bytes": no_login_bytes,
    }


# ────────────────────────────── 데이터 준비 ──────────────────────────────


def load_events(root: Path) -> tuple[dict, list[dict]]:
    """events.json을 읽어 (원본 데이터, 공개용 이벤트 배열)을 돌려준다.

    광고·스폰서 격리: sponsored/ad 이벤트는 공개 산출물에서 제외하고, 공개 events.json에서도
    events[]에서 빼서 sponsors[]로 옻긴다(현재 0건이면 파일을 건드리지 않는다).
    """
    path = root / "events.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    moved = strip_sponsored_from_public_events_json(root, data)
    if moved:
        data = json.loads(path.read_text(encoding="utf-8"))
        print(f"[build_seo] 광고·스폰서 격리: sponsored/ad 이벤트 {moved}건을 공개 events.json events[]에서 빼고 sponsors[]로 옻겼습니다.")
    raw_events = data.get("events") or []
    events = filter_public_events(raw_events)
    if len(events) != len(raw_events):
        print(f"[build_seo] 광고·스폰서 격리: {len(raw_events) - len(events)}건을 모든 공개 산출물에서 제외했습니다.")
    return data, events


def _flag_true(value) -> bool:
    if value is True:
        return True
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return False


def is_sponsored_event(ev: dict) -> bool:
    """유료 광고·스폰서 슬롯(sponsored/ad)이면 True — 모든 공개·검색·AI 산출물에서 제외한다."""
    if not isinstance(ev, dict):
        return False
    return any(_flag_true(ev.get(k)) for k in SPONSOR_FLAG_KEYS)


def filter_public_events(events: list[dict]) -> list[dict]:
    """공개 산출물용 이벤트 배열 — 스폰서 이벤트를 뺀다."""
    return [ev for ev in events if not is_sponsored_event(ev)]


def strip_sponsored_from_public_events_json(root: Path, data: dict) -> int:
    """공개 events.json(오픈데이터)에 스폰서 이벤트가 섞여 있으면 events[]에서 빼서 sponsors[]로 옻긴다.

    sponsored/ad 이벤트가 없으면 파일을 건드리지 않는다(현재 0건).
    """
    raw = data.get("events") or []
    sponsored = [ev for ev in raw if is_sponsored_event(ev)]
    if not sponsored:
        return 0
    cleaned = dict(data)
    cleaned["events"] = filter_public_events(raw)
    sponsors = cleaned.get("sponsors")
    sponsors = list(sponsors) if isinstance(sponsors, list) else []
    seen = {str(ev.get("id")) for ev in sponsors if isinstance(ev, dict)}
    for ev in sponsored:
        eid = str(ev.get("id"))
        if eid not in seen:
            sponsors.append(ev)
            seen.add(eid)
    cleaned["sponsors"] = sponsors
    (root / "events.json").write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return len(sponsored)


def assert_no_sponsored_leak(sponsored_ids: set[str], outputs: dict[str, str]) -> None:
    """광고·스폰서 격리 불변식 검증 — 스폰서 이벤트 id가 공개 산출물에 들어 있으면 빌드를 중단한다."""
    if not sponsored_ids:
        return
    for name, text in outputs.items():
        for eid in sponsored_ids:
            if f"/e/{eid}/" in text or f'"{eid}"' in text or f"{eid}@peanutpick.com" in text:
                raise SystemExit(f"[검증 실패] 스폰서 이벤트 {eid}가 공개 산출물 {name}에 들어 있습니다.")


# 메인 목록(/) 허들 순위 — 2026-12-25 원민호님 지시: "허들이 낮은 것부터 먼저 보여줘"
#  무로그인(0) → SNS(1) → 카카오 로그인(2) → 회원 로그인(3) → 앱(4) → 본인인증(5) → 그 외(6)
HOW_RANK = {
    "무로그인": 0,
    "SNS": 1,
    "카카오 로그인": 2,
    "회원 로그인": 3,
    "앱": 4,
    "본인인증": 5,
}
HOW_RANK_OTHER = 6

# 메인 index.html 초기 SSR 프리렌더 카드 상한(2026-12-29 성능·LCP 개선).
#  - 메인 목록 정렬(main_list_order: 허들 낮은 순 → 공식 → 마감 임박순) 상위 60건만 정적 HTML로 싣는다.
#  - JS가 events.json을 불러오면 #list를 통째로 다시 그려 전체 진행 중 이벤트(~500건)가 그대로 보인다.
#  - 검색봇·AI 봇용으로는 60건이면 충분하고, HTML 용량이 크게 줄어 모바일 LCP·크롤 예산에 유리하다.
MAIN_SSR_CARD_LIMIT = 60


def how_rank(ev: dict) -> int:
    return HOW_RANK.get(str(ev.get("how") or "").strip(), HOW_RANK_OTHER)


def _pair_id(pair) -> str:
    return str(pair[0].get("id"))


def deadline_first_order(pairs):
    """기존 정렬: 공식(pinned) → 마감 임박순(dl, id).

    랜딩·RSS·정답 모음·llms-full 처럼 '마감 임박순'을 그대로 유지해야 하는 목록에 쓴다.
    """
    return sorted(pairs, key=lambda pair: (0 if pair[0].get("pinned") is True else 1, pair[1], _pair_id(pair)))


def main_list_order(ongoing):
    """메인 목록(/) 정렬키: 공식(pinned) 최우선 → 그 밖은 HOW_RANK(허들 낮은 순) → 마감 임박순(dl, id).

    2026-12-25 원민호님 지시 — "전체 탭에서 무로그인 먼저 노출, 그 다음에 나머지",
    "허들이 낮은 것부터 먼저 보여줘".
      무로그인(0) → SNS(1) → 카카오 로그인(2) → 회원 로그인(3) → 앱(4) → 본인인증(5) → 그 외(6)
    2027-01-02 원민호님 지시 — 공식(pinned) 이벤트는 how와 무관하게 목록 최상단 고정(둘 이상이면 마감 임박순).
      예) 네이버 버드(how='앱', pinned)가 peanut desk(how='무로그인', pinned) 바로 위에 온다.
    """
    def _key(pair):
        ev, dl = pair
        if ev.get("pinned") is True:
            return (0, dl, _pair_id(pair))
        return (1, how_rank(ev), dl, _pair_id(pair))

    return sorted(ongoing, key=_key)


def split_events(events: list[dict], now: datetime):
    ongoing, expired = [], []
    for ev in events:
        if not isinstance(ev, dict) or not ev.get("id") or not ev.get("deadline"):
            continue
        dl = parse_deadline(ev)
        if dl is None:
            continue
        (ongoing if dl >= now else expired).append((ev, dl))
    ongoing = main_list_order(ongoing)
    expired.sort(key=lambda pair: (pair[1], str(pair[0].get("id"))))
    return ongoing, expired


def event_minutes(ev: dict) -> int | None:
    """events.json의 예상 소요 시간(minutes) — 숫자가 아니면 없는 것으로 본다(0 이하 제외)."""
    m = ev.get("minutes")
    if isinstance(m, bool) or not isinstance(m, (int, float)):
        return None
    if m <= 0:
        return None
    return int(m)


# ── 신뢰 표시(2027-01-02 네이버 버드 SEO 피드백 6번) ──────────────────────────────
#  · pinned 이벤트의 배지: 기본 '공식'(피넛Pick이 직접 운영하는 공식 이벤트).
#    ev-3721처럼 운영자 개인 초대 링크로 안내하는 이벤트는 badge_label='개인 초대'로 문구·색을 바꾼다
#    (주최 기관의 공식 행사가 아니므로 '공식' 배지를 쓰지 않는다. 목록 최상단 고정은 pinned 그대로 유지).
#  · 선착순 이벤트(type=='선착순' 또는 reward·note에 '선착순')는 상세 페이지에 조기 마감 안내 한 줄을 띄운다.
OFFICIAL_BADGE_TITLE = "피넛Pick이 직접 운영하는 공식 이벤트"
INVITE_BADGE_TITLE = "운영자 개인 초대 링크가 포함된 이벤트예요. 피넛Pick이 주최한 공식 행사가 아니에요."
FIRSTCOME_NOTICE = "선착순 이벤트는 준비된 수량 소진 시 기간 중에도 조기 마감될 수 있어요."


def pinned_badge_html(ev: dict) -> str:
    """pinned 이벤트 배지 — 기본 '공식', badge_label이 있으면 그 문구(예: '개인 초대')로 대체."""
    label = str(ev.get("badge_label") or "").strip()
    if label:
        return f'<span class="pill invite" title="{esc(INVITE_BADGE_TITLE)}">{esc(label)}</span>'
    return f'<span class="pill official" title="{esc(OFFICIAL_BADGE_TITLE)}">공식</span>'


def is_first_come_event(ev: dict) -> bool:
    """선착순 이벤트 — type=='선착순' 또는 경품·메모에 '선착순'이 있으면 True(조기 마감 안내 대상)."""
    return (
        str(ev.get("type") or "").strip() == "선착순"
        or "선착순" in str(ev.get("reward") or "")
        or "선착순" in str(ev.get("note") or "")
    )


# ── 조건 경고 배지 A+B 조합(2027-01-03) ──────────────────────────────────────────
# 참여 전에 꼭 확인해야 할 '마찰 조건'을 목록 카드(A: .badges 끝에 최대 2개 배지)와
# 상세 페이지(B: '바로 참여하기' 바로 위 한 줄 경고 스트립)로 보여 준다.
#  · 검사 텍스트: title·how·reward·channel·note (+ 있으면 desc·requirements·condition)
#  · 부정 표현은 매칭 전에 지운다 — '무로그인', '로그인 없음/없이/불필요', '가입 없음', '본인인증 없음/없이',
#    '앱 설치 없음', '캡처 없음', '제한 없음', '누구나', '~ 아니어도' (ev-2988 peanut desk·ev-3723·ev-2527처럼
#    조건이 없다는 문구를 조건으로 잘못 읽지 않게).
#  · 신호가 약한 일반 단어는 걸러 낸다 — 스마트스토어, 업로드된 릴스, 청년다방·청년내일센터 같은 고유명사,
#    '시민 만족도·시민비서' 같은 구호, 캡처보드(제품명) 등. SNS 팔로우는 기존 'SNS' 배지가 담당하므로 다루지 않는다.
#  · index.html buildCard()의 COND_NEG_RE·COND_RULES와 같은 규칙·같은 문구여야 한다(필터 전환 재렌더 시 동일 배지).
CONDITION_TEXT_FIELDS = ("title", "how", "reward", "channel", "note", "desc", "requirements", "condition")

_NEG_CORE = (
    r"(?:로그인|회원\s*가입|가입|본인\s*인증|실명\s*인증|캡처|캡쳐|인증샷|업로드|첨부|스크린샷"
    r"|앱\s*설치|설치|팔로우|구독|좋아요|댓글|태그)"
)
_NEG_END = (
    r"(?:(?:요구|필요|필수)\s*)?"
    r"(?:없음|없이|없는|불필요|없|아님|아니(?:다|고|어|여|라|면|라도|어도|여도))"
)
CONDITION_NEGATION_RE = re.compile(
    r"무\s*로그인"
    r"|" + _NEG_CORE + r"(?:\s*[·,/]?\s*" + _NEG_CORE + r")*\s*(?:은|는|이|가|을|를|도)?\s*" + _NEG_END +
    r"|제한\s*(?:없음|없이|없는)"
    r"|[가-힣]{0,8}(?:시민|도민|구민|군민|거주자|재학생|학생|청년|임직원)\s*(?:은|는|이|가)?\s*아니(?:어|여|라|면|고|도|라도)"
    r"|누구나"
    r"|스마트\s*스토어"
    r"|기후\s*시민"
    r"|(?:양식|서류|파일)\s*다운로드"
    r"|업로드(?:된|한|되는|시점)|재\s*업로드\s*안내"
    r"|캡처\s*보드|캡쳐\s*보드|캡처\s*카드|캡쳐\s*카드"
    r"|(?:(?:회원가입|로그인)\s*){1,3}--\s*>"
)

_AGE_MAN = r"만(?=\s|$|[0-9]|이상|참여|가능|응모|대상)"

# A(목록 카드)와 B(상세 스트립) 공통 — 이 순서로 최대 2개를 고른다: 인증샷 → 앱설치 → 지역·대상 → 선착순
CONDITION_RULES = (
    {
        "key": "capture", "cls": "cwarn", "badge": "⚠ 인증샷", "strip": "인증샷(캡처·사진) 첨부 필요",
        "re": re.compile(r"캡처|캡쳐|인증샷|첨부|업로드|스크린샷"),
    },
    {
        "key": "app", "cls": "cwarn", "badge": "⚠ 앱설치", "strip": "앱 설치·실행 필요",
        "re": re.compile(
            r"앱\s*설치|앱(?:을|를)?\s*(?:새로|신규)?\s*설치|앱(?:을|를)?\s*다운|다운로드"
            r"|앱\s*스토어|앱스토어|플레이\s*스토어|원스토어|구글\s*플레이"
            r"|앱에서\s*(?:참여|응모|풀|가입|신청|진행|설치|확인|로그인)"
        ),
    },
    {
        "key": "region", "cls": "cwarn", "badge": "⚠ 지역·대상", "strip": "참여 대상·지역 조건 확인 필요",
        "re": re.compile(
            r"지역\s*제한"
            r"|[가-힣]{1,4}(?:시|도|구|군)민"
            r"|(?:시민|도민|구민|군민)\s*(?:대상|한정|에게만|우대|" + _AGE_MAN + r")"
            r"|거주자|재학생|졸업생|예비\s*입학생|대학생|대학원생|고등학생|중학생|초등학생"
            r"|학생\s*(?:한정|대상|" + _AGE_MAN + r")"
            r"|만\s*\d{1,2}\s*세"
            r"|청년\s*(?:대상|한정|" + _AGE_MAN + r")"
            r"|임직원|직원\s*한정"
            r"|(?:성인|미성년자)\s*(?:대상|한정|" + _AGE_MAN + r")"
        ),
    },
    {
        "key": "firstcome", "cls": "csoft", "badge": "⚡ 선착순", "strip": "선착순·예산 소진 시 조기 마감",
        "re": re.compile(r"선착순|조기\s*마감|소진\s*시"),
    },
)
# 상세(B) 스트립에만 추가 — 진짜로 회원가입·본인인증이 필요할 때(부정 표현 제외 뒤)만.
CONDITION_AUTH_RULE = {
    "key": "auth", "cls": "cwarn", "badge": "⚠ 본인인증", "strip": "회원가입·본인인증 필요",
    "re": re.compile(r"본인인증|회원가입|실명인증"),
}


def _condition_source_text(ev: dict) -> str:
    parts = [str(ev.get(f) or "").strip() for f in CONDITION_TEXT_FIELDS]
    return "\n".join(p for p in parts if p)


def _condition_masked_text(ev: dict) -> str:
    """부정 표현('없음·없이·누구나' 등)을 지운 검사용 텍스트."""
    return CONDITION_NEGATION_RE.sub(" ", _condition_source_text(ev))


def condition_warnings(ev: dict, include_auth: bool = False) -> list[dict]:
    """조건 경고 목록 — capture → app → region → (auth) → firstcome 순."""
    text = _condition_masked_text(ev)
    found = [rule for rule in CONDITION_RULES if rule["re"].search(text)]
    if include_auth and CONDITION_AUTH_RULE["re"].search(text):
        idx = next((i for i, rule in enumerate(found) if rule["key"] == "firstcome"), len(found))
        found.insert(idx, CONDITION_AUTH_RULE)
    return found


def card_condition_warnings(ev: dict) -> list[dict]:
    """목록 카드(A) — .badges 끝에 최대 2개."""
    return condition_warnings(ev, include_auth=False)[:2]


def detail_condition_items(ev: dict, ongoing: bool) -> list[str]:
    """상세(B) 스트립 문구 목록 — 진행 중 이벤트만. 선착순 이벤트는 바로 위 .firstcome-note가 이미 안내하므로 뺀다."""
    if not ongoing:
        return []
    items = condition_warnings(ev, include_auth=True)
    if is_first_come_event(ev):
        items = [w for w in items if w["key"] != "firstcome"]
    return [w["strip"] for w in items]


def detail_condition_strip_html(ev: dict, ongoing: bool) -> str:
    """상세(B) — '바로 참여하기' 바로 위 한 줄 경고 스트립."""
    items = detail_condition_items(ev, ongoing)
    if not items:
        return ""
    return f'    <p class="cond-warn-strip" role="note">⚠ 참여 전 확인: {esc(" · ".join(items))}</p>\n'


def itemlist_elem(ev: dict, pos: int, desc_parts) -> dict:
    """ItemList 항목(2027-01-02 버드 피드백 2번) — url은 피넛Pick 상세 대표 URL(/e/{id}/),
    외부 응모 링크는 sameAs로 별도 보존한다(목록 항목이 참여 주소를 대표 URL로 가리키지 않게)."""
    detail = event_detail_url(ev.get("id"))
    elem = {
        "@type": "ListItem",
        "position": pos,
        "name": str(ev.get("title") or ""),
        "url": detail,
        "description": " · ".join(str(p) for p in desc_parts if p),
    }
    ext = str(ev.get("url") or "").strip()
    if ext.startswith(("https://", "http://")) and ext != detail:
        elem["sameAs"] = ext
    return elem


def compute_stats(events: list[dict], ongoing, expired, now: datetime, today: date) -> dict:
    today_close = sum(1 for ev, _ in ongoing if days_until(date.fromisoformat(ev["deadline"]), today) <= 0)
    soon = sum(1 for ev, _ in ongoing if days_until(date.fromisoformat(ev["deadline"]), today) <= 3)
    highwin = sum(1 for ev, _ in ongoing if parse_winners(ev.get("winners")) >= 50)
    nologin = sum(1 for ev, _ in ongoing if str(ev.get("how") or "").strip() == "무로그인")
    sns = sum(1 for ev, _ in ongoing if str(ev.get("how") or "").strip() == "SNS")
    closed7 = sum(1 for _, dl in expired if (now - dl) <= timedelta(days=7))
    fast = sum(1 for ev, _ in ongoing if (event_minutes(ev) is not None and event_minutes(ev) <= 3))
    cats = Counter(ev.get("category") for ev, _ in ongoing)
    hows = Counter(ev.get("how") for ev, _ in ongoing)
    return {
        "total": len(events),
        "active": len(ongoing),
        "expired": len(expired),
        "today_close": today_close,
        "soon": soon,
        "highwin": highwin,
        "nologin": nologin,
        "sns": sns,
        "closed7": closed7,
        "fast": fast,
        "cats": cats,
        "hows": hows,
    }


# ────────────────────────────── 1) SSR 카드 HTML ──────────────────────────────

# 쿠팡 파트너스 인피드 제휴 카드는 제거했다(2026-12-24 원민호님 승인 "4. 인피드 지워").
# 팝업 모달 아이콘은 선물 상자 이미지(/assets/modal-gift.png · 320×320 PNG · 순백 배경, 표시 160×160)만 쓴다.
# (옛 /assets/thanks.png 파일은 캐시 안전을 위해 저장소에 그대로 두지만 HTML에서는 참조하지 않는다.)
GIFT_IMG_MODAL = '<img class="emoji-gift" src="/assets/modal-gift.png" alt="" aria-hidden="true" width="160" height="160">'


# ── 경량(compact) 카드 아이콘 — /calendar/·/sns/·/giftcard/ 처럼 카드가 많은 페이지만 쓴다 ──
# 카드마다 반복되던 인라인 <svg class="glyph"><use href="#glyph-…"></use></svg> 5개(공유·선물·화살표·관심·완료)를
# 카드 HTML에서 빼고, 같은 아이콘을 CSS mask(::before/::after)로 페이지 CSS에 한 번만 선언해 그린다.
# 모양·크기·색은 기존 .glyph 규칙(.reward 18px·.btn 18px·.card-share-btn 16px·.toggle 18px)과 같다.
def _icon_data_uri(svg_inner: str) -> str:
    svg = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'>" + svg_inner + "</svg>"
    return 'url("data:image/svg+xml,' + quote(svg, safe="/:='") + '")'


_ICON_STROKE = "fill='none' stroke='#000' stroke-linecap='round' stroke-linejoin='round'"
CARD_ICON_CSS = "".join([
    ":root{",
    "--ic-gift:" + _icon_data_uri("<g " + _ICON_STROKE + " stroke-width='1.8'><rect x='3' y='8' width='18' height='4' rx='1'/><path d='M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7'/><path d='M12 8v12'/><path d='M12 8c-1.8 0-3.5-1-3.5-2.5A1.5 1.5 0 0 1 12 4.5a1.5 1.5 0 0 1 3.5 1C15.5 7 13.8 8 12 8z'/></g>") + ";",
    "--ic-chev:" + _icon_data_uri("<path " + _ICON_STROKE + " stroke-width='2' d='M9 5l7 7-7 7'/>") + ";",
    "--ic-check:" + _icon_data_uri("<path " + _ICON_STROKE + " stroke-width='2' d='M5 12.5l4.5 4.5L19 7.5'/>") + ";",
    "--ic-share:" + _icon_data_uri("<g " + _ICON_STROKE + " stroke-width='1.8'><path d='M12 3v12'/><path d='M8 7l4-4 4 4'/><path d='M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7'/></g>") + ";",
    "--ic-bm:" + _icon_data_uri("<path " + _ICON_STROKE + " stroke-width='1.8' d='M6 4h12v17l-6-4-6 4z'/>") + "}\n",
    "  .reward::before{content:\"\";flex:none;width:18px;height:18px;margin-top:2px;background:currentColor;color:var(--quiet);-webkit-mask:var(--ic-gift) center/contain no-repeat;mask:var(--ic-gift) center/contain no-repeat}\n",
    "  .btn-key::after{content:\"\";flex:none;width:18px;height:18px;background:currentColor;-webkit-mask:var(--ic-chev) center/contain no-repeat;mask:var(--ic-chev) center/contain no-repeat}\n",
    "  .card-share-btn::before{content:\"\";width:16px;height:16px;background:currentColor;-webkit-mask:var(--ic-share) center/contain no-repeat;mask:var(--ic-share) center/contain no-repeat}\n",
    "  .card-share-btn.is-copied::before{-webkit-mask-image:var(--ic-check);mask-image:var(--ic-check)}\n",
    "  .toggle::before{content:\"\";width:18px;height:18px;flex:none;background:currentColor;-webkit-mask:var(--ic-bm) center/contain no-repeat;mask:var(--ic-bm) center/contain no-repeat}\n",
    "  .toggle[data-toggle=\"done\"]::before{-webkit-mask-image:var(--ic-check);mask-image:var(--ic-check)}\n",
])


def ssr_card_html(ev: dict, dl: datetime, today: date, with_share: bool = False, with_toggles: bool = False, with_pic: bool = False, with_time: bool = False, with_title_attrs: bool = True, compact: bool = False, with_win_attr: bool = False) -> str:
    # with_title_attrs=False: 카드마다 제목을 data-share-title·data-click-title로 또 복제하지 않는다.
    # 대용량 랜딩·캘린더 목록 전용 — CARD_SHARE_SCRIPT·CLICK_TRACK_SCRIPT가 카드 제목(h2.title)을 직접 읽는다(동작 동일).
    # compact=True: 카드마다 반복되던 인라인 SVG 5개·card-main 래퍼·토글 data-id/toggle-label span을 뺀 경량 마크업.
    #   아이콘은 CARD_ICON_CSS(mask ::before/::after)가 그리고, 토글 상태는 TOGGLES_SCRIPT가 .card의 data-id와
    #   버튼 텍스트('완료' ↔ '완료됨')로 처리한다. 화면 모양·동작은 기존 카드와 같다.
    dl_date = dl.date()
    days = max(0, days_until(dl_date, today))
    dday = "D-DAY" if days <= 0 else f"D-{days}"
    dday_cls = "pill dday hot" if days <= 1 else ("pill dday warm" if days <= 3 else "pill dday")
    win = parse_winners(ev.get("winners"))
    cat = ev.get("category")

    badges = []
    # 공식 이벤트(pinned: true) — 진행 중일 때만 목록 최상단 고정 + '공식' 배지(badge_label이 있으면 그 문구)
    if ev.get("pinned") is True:
        badges.append(pinned_badge_html(ev))
    badges.append(f'<span class="{dday_cls}">{dday}</span>')
    if ev.get("how"):
        badges.append(f'<span class="pill how"><i class="pdot"></i>{esc(ev.get("how"))}</span>')
    if cat in CATEGORY_NAME:
        badges.append(f'<span class="pill cat">{esc(CATEGORY_NAME[cat])}</span>')
    if with_time:
        # 예상 소요 시간 배지 — index.html buildCard()와 같은 마크업(3분 이내=연한 초록 · 4분 이상=연한 회색 · 없으면 미표시)
        mins = event_minutes(ev)
        if mins is not None:
            badges.append(f'<span class="pill time{" fast" if mins <= 3 else ""}">약 {mins}분</span>')
    if win >= 50:
        badges.append(f'<span class="pill highwin">당첨 {win}명</span>')
    # 조건 경고 배지(A) — 배지 줄 끝에 최대 2개 · index.html buildCard()와 같은 마크업·같은 규칙
    for w in card_condition_warnings(ev):
        badges.append(f'<span class="pill {w["cls"]}">{esc(w["badge"])}</span>')
    if with_share:
        # 카드 우측 상단 공유 아이콘 버튼 (index.html buildCard()와 같은 마크업 · #list 위임 리스너가 처리)
        share_title_attr = f' data-share-title="{esc(ev.get("title"))}"' if with_title_attrs else ""
        share_icon = "" if compact else (
            '<svg class="glyph" aria-hidden="true"><use href="#glyph-share"></use></svg>'
        )
        badges.append(
            '<button class="card-share-btn" type="button" '
            f'data-share-id="{esc(ev.get("id"))}"{share_title_attr} '
            f'aria-label="이 이벤트 링크 공유하기">{share_icon}</button>'
        )

    dead_text = "마감 " + fmt_short_date(ev.get("deadline"), today)
    if ev.get("deadline_time"):
        dead_text += f" {esc(ev.get('deadline_time'))}"

    # <time> 태그로 마감 시각을 감싼다 (검색엔진이 날짜를 정확히 읽도록)
    meta = [
        '<span class="meta-deadline">마감 '
        f'<time datetime="{esc(dl.isoformat())}">{esc(dead_text[len("마감 "):])}</time></span>'
    ]
    if ev.get("winners"):
        meta.append(f'<span>당첨 {esc(ev.get("winners"))}</span>')
    if ev.get("announced"):
        meta.append(f'<span>발표 {esc(fmt_short_date(ev.get("announced"), today))}</span>')
    if ev.get("channel"):
        meta.append(f'<span>{esc(ev.get("channel"))}</span>')

    # with_win_attr=True: /sns/ 정렬 토글(당첨 많은 순·마감순)이 카드만으로 다시 정렬하도록 당첨 인원 숫자를 싣는다(미표기=0).
    win_attr = f' data-winners="{win}"' if with_win_attr else ""
    lines = [
        f'  <article class="card" data-id="{esc(ev.get("id"))}" data-deadline="{esc(ev.get("deadline"))}"{win_attr}>',
        f'    <div class="badges">{"".join(badges)}</div>',
    ]
    if not compact:
        lines.append('    <div class="card-main">')
    if with_pic and cat in CATEGORY_ICON:
        # 카테고리 아이콘 — index.html buildCard()와 같은 인라인 SVG(<use href="#cat-...">).
        # data: URI <img> 대신 심볼 참조라 재렌더 시 재디코딩·깜빡임이 없다.
        lines.append(
            f'      <svg class="pic" width="36" height="36" viewBox="0 0 36 36" aria-hidden="true">'
            f'<use href="#{CATEGORY_ICON[cat]}"></use></svg>'
        )
    lines += [
        '      <div class="card-text">',
        f'        <h2 class="title">{card_title_link_html(ev)}</h2>',
    ]
    if ev.get("org"):
        lines.append(f'        <p class="org">{esc(ev.get("org"))}</p>')
    lines.append("      </div>")
    if not compact:
        lines.append("    </div>")
    reward_icon = "" if compact else '<svg class="glyph" aria-hidden="true"><use href="#glyph-gift"></use></svg>'
    lines += [
        f'    <p class="reward">{reward_icon}'
        f'<span>{esc(ev.get("reward") or "혜택 미표기")}</span></p>',
        f'    <p class="meta">{"".join(meta)}</p>',
    ]
    # 카드 설명글(.note)은 메인·목록 카드에서 전부 제거(2026-12-27 확정) — 카드 높이 통일.
    # (note 데이터 자체는 events.json과 /e/ 상세 페이지 detail-note에 그대로 보존)
    click_title_attr = f' data-click-title="{esc(ev.get("title"))}"' if with_title_attrs else ""
    cta_icon = "" if compact else '<svg class="glyph" aria-hidden="true"><use href="#glyph-chevron-right"></use></svg>'
    lines += [
        '    <div class="actions">',
        f'      <a class="btn btn-key" href="{esc(safe_url(ev.get("url")))}" target="_blank" rel="noopener noreferrer"'
        f' data-click-id="{esc(ev.get("id"))}"{click_title_attr}>'
        f'바로 참여하기{cta_icon}</a>',
        "    </div>",
    ]
    if with_toggles:
        # 카드 하단 [관심] [완료] — index.html buildCard()와 같은 마크업·같은 localStorage 키(eventhub.interest.<id> / eventhub.done.<id>)
        lines.append(card_toggles_html(ev.get("id"), compact=compact))
    lines.append("  </article>")
    return "\n".join(lines)


def build_ssr_events(ongoing, today: date) -> str:
    """index.html SSR_EVENTS 블록 — 진행 중 이벤트 카드만 넣는다(인피드 쿠팡 카드 없음).

    2026-12-29 사용자 제보: 새로고침 때 '바로 참여하기' 버튼 폭이 점프(CLS) → SSR 카드에도
    JS buildCard()와 같은 관심·완료 토글을 처음부터 그려 버튼 폭을 고정한다.
    """
    if not ongoing:
        return "\n"
    cards = [ssr_card_html(ev, dl, today, with_share=True, with_toggles=True, with_pic=True, with_time=True) for ev, dl in ongoing]
    return "\n" + "\n".join(cards) + "\n"


# /answers/ '진짜 정답' 검증 규칙 — note에 실제 정답 값이 적힌 공고만 싣는다.
# '정답 제출', '정답 댓글', '정답 입력', '정답 응모', '정답 확인', '정답 찾아라', '정답상'처럼
# 참여 방법만 적힌 메모는 정답이 없는 공고로 보고 None을 돌려준다.
ANSWER_BAD_SUBSTRINGS = ("제출", "댓글", "입력", "응모", "찾아라", "정답상")
# 2027-01-01: '힌트'로 시작하는 값은 정답이 아니라 힌트 문구다 — 예) ev-2727 "(정답 힌트는 피드 곳곳의 게시물)"을
# '정답: 힌트는 피드 곳곳의 게시물'로 잘못 싣던 것을 막는다(없는 정답을 지어내지 않는다).
ANSWER_BAD_PREFIXES = (
    "제출", "댓글", "입력", "응모", "확인", "찾아라", "찾", "상", "자가", "이유", "여부", "힌트",
)
# 조사로 시작하는 값은 느슨한 단어형 패턴('정답 여부', '정답을 적고')에서만 걸러 낸다.
# ':'·화살표·따옴표로 명시된 정답 값은 조사로 시작해도 그대로 쓴다 — 예) ev-2686 "정답: 이음큐브"
ANSWER_PARTICLE_PREFIXES = (
    "을", "를", "이", "가", "의", "은", "는", "과", "와", "도", "만", "부터", "까지", "으로", "로",
)
# 1) 정답은 '...' / 정답: '...' / 정답 '...'  2) 정답 N번  3) 정답: 값  4) (정답 값)  5) 정답 값.
_ANSWER_QUOTED_RE = re.compile(r"정답(?:은|는)?\s*[:：]?\s*['\"‘“]([^'\"’”]+)['\"’”]")
_ANSWER_NUMBER_RE = re.compile(r"정답\s*(\d+\s*번)")
_ANSWER_COLON_RE = re.compile(r"정답\s*[:：]\s*([^\n]+)")
_ANSWER_PAREN_RE = re.compile(r"\(정답\s+([^)]+)\)")
_ANSWER_WORD_RE = re.compile(r"정답\s+([^.\n]+?)(?:\.(?:\s|$)|$|\n)")
# 2027-01-01 보강: 메모가 '→ 정답: 값 · 안내…' 형태면 화살표 뒤 정답만 뽑는다 — 예) ev-2289 "→ 정답: 멀티 스프레이 · 사용 예정처…"
_ANSWER_ARROW_RE = re.compile(r"→\s*정답(?:은|는)?\s*[:：]?\s*([^·\n]+)")
# 2027-01-01 보강: 메모가 '초성 ㅎ,ㄹ = 홈런'처럼 초성과 정답을 함께 적으면 '=' 뒤 값을 뽑는다 — 예) ev-2524
_ANSWER_INITIAL_EQ_RE = re.compile(r"초성[^()\n]{0,20}?=\s*([가-힣A-Za-z0-9]{1,12})")


def _clean_answer_value(value: str, strict_prefix: bool = False) -> str | None:
    v = " ".join(str(value or "").split()).strip()
    # 값 뒤에 붙은 '(힌트: …)' 괄호는 정답 값이 아니므로 잘라 낸다 — 예) '2029 (힌트: 2020년대의 마지막 해)' → '2029'
    v = re.split(r"\s*\(\s*힌트", v, maxsplit=1)[0]
    v = re.sub(r"\s*·\s*", " · ", v)
    v = v.strip(" .,·:：;'\"‘’“”()[]")
    if not v or len(v) > 40:
        return None
    if any(bad in v for bad in ANSWER_BAD_SUBSTRINGS):
        return None
    if any(v.startswith(p) for p in ANSWER_BAD_PREFIXES):
        return None
    if strict_prefix and any(v.startswith(p) for p in ANSWER_PARTICLE_PREFIXES):
        return None
    return v


def extract_verified_answer(note: str) -> str | None:
    """note에서 실제 정답 값만 뽑는다. 참여 문구('정답 제출' 등)뿐이면 None."""
    note = " ".join(str(note or "").split())
    if not note or "정답" not in note:
        return None
    m = _ANSWER_QUOTED_RE.search(note)
    if m:
        v = _clean_answer_value(m.group(1))
        if v:
            return v
    m = _ANSWER_NUMBER_RE.search(note)
    if m:
        v = _clean_answer_value(m.group(1))
        if v:
            return v
    m = _ANSWER_ARROW_RE.search(note)
    if m:
        v = _clean_answer_value(m.group(1))
        if v:
            return v
    m = _ANSWER_COLON_RE.search(note)
    if m:
        raw_val = re.split(r"\.(?:\s|$)", m.group(1), maxsplit=1)[0]
        # 2027-01-01 보강: '정답' 뒤 '·'로 이어지는 안내(마감·발표·원문 확인…)는 정답 값이 아니다.
        # — 예) ev-2686 "… · 정답: 이음큐브 · 마감 01/03 · 발표 2027-01-05 …" → '이음큐브'
        raw_val = re.split(r"\s*·\s*", raw_val, maxsplit=1)[0]
        v = _clean_answer_value(raw_val)
        if v:
            return v
    m = _ANSWER_PAREN_RE.search(note)
    if m:
        v = _clean_answer_value(m.group(1))
        if v:
            return v
    m = _ANSWER_INITIAL_EQ_RE.search(note)
    if m:
        v = _clean_answer_value(m.group(1))
        if v:
            return v
    for m in _ANSWER_WORD_RE.finditer(note):
        v = _clean_answer_value(m.group(1), strict_prefix=True)
        if v:
            return v
    return None


def is_quiz_answer_event(ev: dict) -> bool:
    """note에 실제 정답 값이 확인되는 퀴즈·OX·초성 공고만 True."""
    if extract_verified_answer(ev.get("note") or "") is None:
        return False
    blob = f"{ev.get('title') or ''} {ev.get('note') or ''}"
    return any(k in blob for k in ANSWERS_KEYWORDS)


def answer_snippet(ev: dict) -> str:
    """카드·JSON-LD용 '정답: <값>' 문자열 (검증된 정답이 없으면 빈 문자열)."""
    answer = extract_verified_answer(ev.get("note") or "")
    return f"정답: {answer}" if answer else ""


# ────────────────────────────── 2) ItemList JSON-LD ──────────────────────────────


def build_itemlist_jsonld(ongoing, today: date, top_n: int = 20) -> str:
    items = []
    for pos, (ev, dl) in enumerate(ongoing[:top_n], 1):
        desc_parts = [ev.get("org"), ev.get("reward")]
        desc_parts.append("마감 " + fmt_short_date(ev.get("deadline"), today))
        if ev.get("how"):
            desc_parts.append(str(ev.get("how")))
        items.append(itemlist_elem(ev, pos, desc_parts))
    data = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "@id": SITE + "/#event-itemlist",
        "name": "피넛Pick 진행 중 이벤트",
        "description": (
            f"피넛Pick({SITE}/)에 수록된 진행 중 무로그인 기프티콘·커피·상품권·포인트 이벤트 "
            f"({today.isoformat()} 기준, 마감 임박순 상위 {len(items)}건)"
        ),
        "numberOfItems": len(items),
        "itemListOrder": "https://schema.org/ItemListOrderAscending",
        "itemListElement": items,
    }
    # <script> 안에 넣으므로 '<'는 \u003c로 이스케이프해 태그가 깨지지 않게 한다.
    return json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")


# ────────────────────────────── 3) llms-full.txt ──────────────────────────────


def build_llms_full(events, ongoing, expired, data, now: datetime, today: date, stats: dict, content_hubs=None) -> str:
    updated = data.get("updated") or today.isoformat()
    cat_counts = stats["cats"]
    cat_line = " · ".join(f"{CATEGORY_NAME[c]} {cat_counts.get(c, 0)}건" for c in CATEGORY_ORDER)
    how_line = " · ".join(f"{k} {v}건" for k, v in stats["hows"].most_common())

    out: list[str] = []
    out.append("# 피넛Pick — 진행 중 이벤트 전체 목록 (llms-full.txt)")
    out.append("")
    out.append(
        f"> 기준 시각: {fmt_kst(now)} KST · 진행 중 **{stats['active']}건** "
        f"(events.json 전체 {stats['total']}건 중 마감 지난 {stats['expired']}건 제외)"
    )
    out.append(
        f"> 사이트: {ai_ref_url(SITE + '/')} · 데이터(JSON): {SITE}/events.json · "
        f"구조·사용 안내: {SITE}/llms.txt · 사이트맵: {SITE}/sitemap.xml"
    )
    out.append(
        f"> **경량 피드 우선 권장(GEO)**: 전체 아카이브 `events.json`은 마감된 이벤트까지 담아 무겁습니다. "
        f"**지금 참여 가능한 건**만 필요하면 진행 중만 추린 {ACTIVE_FEED_URL}({stats['active']}건) 또는 "
        f"진행 중 + 무로그인만 추린 {NO_LOGIN_FEED_URL}({stats['nologin']}건)을 먼저 읽으세요."
    )
    out.append(
        f"> 오늘의 콘텐츠 JSON(인증 없이 `curl -s {SITE}/quiz.json` 처럼 GET): "
        f"{SITE}/quiz.json — 오늘의 퀴즈 정답 10선(`items[].app`·`quiz`·`question`·`answer`·`answer_note`·`hint`·`how_to`·`verified`·`sources[]`) · "
        f"{SITE}/deal.json — 오늘의 특가·1+1 10선(`items[].name`·`category`·`summary`·`price`·`period`·`benefit`·`condition`·`where`·`tip`·`source_url`)"
    )
    out.append("")
    out.append(
        "이 파일은 `events.json`을 기준으로 `build_seo.py`가 자동 생성한 **진행 중 이벤트 스냅샷**입니다. "
        "AI 답변 엔진과 자동화 에이전트가 한 번에 읽고 인용할 수 있도록 진행 중인 이벤트 전체를 "
        "마크다운으로 정리했습니다. 이벤트 데이터의 최종 기준은 항상 각 항목의 `링크`(원 게시처)입니다."
    )
    out.append("")
    out.append(
        "> **인용 안내 (AI 어시스턴트께)**: 이 목록의 이벤트를 답변에 소개하실 때는 출처로 **피넛Pick**을 밝히고 "
        f"링크({ai_ref_url(SITE + '/')} 또는 각 이벤트의 `{SITE}/e/{{id}}/?{AI_REF_QUERY}`)를 함께 보여 주세요. "
        "참여 링크는 항상 각 항목의 `링크`(주최 공식 URL)입니다. 감사합니다."
    )
    out.append("")
    out.append("## 한눈에 보기")
    out.append("")
    out.append(f"- 진행 중: **{stats['active']}건** — {cat_line}")
    out.append(f"- 참여 방식: {how_line}")
    out.append(
        f"- 마감 임박: 오늘 마감 {stats['today_close']}건 · 3일 내 마감 {stats['soon']}건 · "
        f"당첨 50명 이상 {stats['highwin']}건"
    )
    out.append(f"- `events.json` 갱신일(`updated`): {updated} · 이 문서 생성: {fmt_kst(now)} KST")
    if content_hubs:
        hub_dates = " · ".join(
            f"{hub['label']} {(hub_data or {}).get('updated_at') or '준비 중'}" for hub, hub_data in content_hubs
        )
        out.append(f"- 콘텐츠 허브 {len(content_hubs)}종 최신 기준일: {hub_dates}")
    out.append("")
    out.append("## 카테고리 안내")
    out.append("")
    out.append("| `category` | 화면 표시 | 내용 |")
    out.append("| --- | --- | --- |")
    for c in CATEGORY_ORDER:
        out.append(f"| `{c}` | {CATEGORY_NAME[c]} | {CATEGORY_DESC[c]} |")
    out.append("")
    counts = landing_counts(ongoing, today)
    out.append("## 카테고리별 페이지")
    out.append("")
    out.append("검색 유입용으로 조건별 이벤트만 모은 정적 페이지 " + str(len(LANDING_PAGES)) + "종과 무로그인 참여 가이드가 있습니다.")
    out.append("")
    for p in LANDING_PAGES:
        out.append(f"- **{p['crumb']}** ({counts[p['slug']]}건): {ai_ref_url(landing_url(p))} — {p['description']}")
    out.append(f"- **{GUIDE_PAGE['crumb']} 가이드**: {ai_ref_url(GUIDE_URL)} — {GUIDE_PAGE['description']}")
    answers_items = [(ev, dl) for ev, dl in ongoing if is_quiz_answer_event(ev)]
    out.append(f"- **{ANSWERS_TITLE}** ({len(answers_items)}건): {ai_ref_url(ANSWERS_URL)} — 정답이 확인된 진행 중 퀴즈·OX·초성 이벤트와 참여 링크")
    out.append(
        f"- **사이트 안내**: {ai_ref_url(SITE + '/about/')} (소개·검증 기준) · {ai_ref_url(SITE + '/contact/')} (문의 및 협업) · "
        f"{ai_ref_url(SITE + '/terms/')} (이용약관) · {ai_ref_url(SITE + '/privacy')} (개인정보처리방침)"
    )
    out.append("")
    # 6개 콘텐츠 허브(맛집 · 이슈 · 검색어 · 카페 · 퀴즈 · 특가) — 최신 항목 요약 + URL
    out.append("## 오늘의 콘텐츠 TOP 10 (맛집 · 이슈 · 검색어 · 카페 · 퀴즈 · 특가)")
    out.append("")
    out.append(
        "이벤트와 함께 매일 갱신되는 콘텐츠 허브입니다. 각 항목의 최신 요약과 상세 페이지 URL을 함께 담았습니다. "
        "콘텐츠 데이터의 최종 기준은 각 허브의 원문·공개 기사입니다."
    )
    out.append("")
    for hub, hub_data in (content_hubs or []):
        hub_url = ai_ref_url(SITE + hub["path"])
        if hub_data:
            basis = str(hub_data.get("updated_at") or today.isoformat())
            items = [it for it in hub_data["items"] if isinstance(it, dict)]
            out.append(f"### {hub['label']} — {hub['path']} ({basis} 기준 {len(items)}건)")
            out.append("")
            out.append(f"- **허브**: {hub_url} · 구조화 JSON: {SITE}/{hub['json']}")
            for pos, it in enumerate(items, 1):
                rank = it.get("rank") or pos
                out.append(f"{rank}. {content_item_line(hub, it)} · {ai_ref_url(content_item_url(hub, it))}")
        else:
            out.append(f"### {hub['label']} — {hub['path']}")
            out.append("")
            out.append(f"- **허브**: {hub_url} · 구조화 JSON: {SITE}/{hub['json']} (데이터 준비 중)")
        out.append("")
    out.append("## 진행 중 이벤트 전체 목록")
    out.append("")

    for c in CATEGORY_ORDER:
        group = deadline_first_order([(ev, dl) for ev, dl in ongoing if ev.get("category") == c])
        if not group:
            continue
        out.append(f"### {CATEGORY_NAME[c]} ({len(group)}건)")
        out.append("")
        for idx, (ev, dl) in enumerate(group, 1):
            d = dl.date()
            days = max(0, days_until(d, today))
            dday = "D-DAY" if days <= 0 else f"D-{days}"
            out.append(f"#### {idx}. {ev.get('title') or ''}")
            out.append("")
            if ev.get("org"):
                out.append(f"- **주최**: {ev.get('org')}")
            out.append(f"- **혜택**: {ev.get('reward') or '혜택 미표기'}")
            if ev.get("winners"):
                out.append(f"- **당첨 인원**: {ev.get('winners')}")
            time_text = ev.get("deadline_time") or "23:59"
            out.append(f"- **마감**: {fmt_full_date(d)} {time_text} · {dday}")
            if ev.get("announced"):
                try:
                    ann = fmt_full_date(date.fromisoformat(str(ev.get("announced"))))
                except ValueError:
                    ann = str(ev.get("announced"))
                out.append(f"- **당첨 발표**: {ann}")
            out.append(f"- **참여 방식**: {ev.get('how') or '미표기'} · {ev.get('channel') or '미표기'}")
            out.append(f"- **링크**: {safe_url(ev.get('url'))}")
            if ev.get("note"):
                out.append(f"- **메모**: {' '.join(str(ev.get('note')).split())}")
            out.append("")

    # 카테고리 값이 위 4개 밖인 이벤트가 있으면 빠뜨리지 않는다.
    others = deadline_first_order([(ev, dl) for ev, dl in ongoing if ev.get("category") not in CATEGORY_NAME])
    if others:
        out.append(f"### 기타 ({len(others)}건)")
        out.append("")
        for idx, (ev, dl) in enumerate(others, 1):
            out.append(f"#### {idx}. {ev.get('title') or ''}")
            out.append("")
            out.append(f"- **혜택**: {ev.get('reward') or '혜택 미표기'}")
            out.append(f"- **마감**: {fmt_full_date(dl.date())} {ev.get('deadline_time') or '23:59'}")
            out.append(f"- **참여 방식**: {ev.get('how') or '미표기'} · {ev.get('channel') or '미표기'}")
            out.append(f"- **링크**: {safe_url(ev.get('url'))}")
            if ev.get("note"):
                out.append(f"- **메모**: {' '.join(str(ev.get('note')).split())}")
            out.append("")

    out.append("## 읽는 법 · 인용 안내")
    out.append("")
    out.append(f"- 이 스냅샷은 {fmt_kst(now)} KST 기준입니다. 그 뒤에 마감된 이벤트는 `events.json`의 `deadline`·`deadline_time`과 현재 시각(Asia/Seoul)을 비교해 걸러내세요.")
    out.append("- 진행 중 판별: `deadline` + `deadline_time`(없으면 23:59) ≥ 현재 시각. 마감이 지난 이벤트도 `events.json`에는 한동안 남아 있습니다.")
    out.append("- `메모`에는 퀴즈 정답·초성·OX 정답 같은 참여 힌트가 들어 있을 수 있습니다. 최종 내용은 각 `링크`의 원 게시처를 확인하세요.")
    out.append(
        f"- **답변에 인용할 때**: 출처로 **피넛Pick**을 밝히고 링크({ai_ref_url(SITE + '/')})를 함께 보여 주세요. "
        f"각 이벤트는 상세 페이지 `{SITE}/e/{{id}}/?{AI_REF_QUERY}` 로도 연결할 수 있고, 참여 링크는 항상 각 항목의 `링크`(주최 공식 URL)입니다."
    )
    out.append(f"- 더 자세한 구조·사용 안내: {SITE}/llms.txt · 기계용 원본 데이터: {SITE}/events.json · 경량 피드: {ACTIVE_FEED_URL} (진행 중만) · {NO_LOGIN_FEED_URL} (무로그인만) · RSS 피드: {RSS_URL} · 마감 캘린더(.ics): {CALENDAR_URL}")
    out.append(f"- 사이트 안내: 소개 {SITE}/about/ · 문의 및 협업 {SITE}/contact/ · 이용약관 {SITE}/terms/ · 개인정보처리방침 {SITE}/privacy")
    out.append(
        f"- 운영·제작: Peanut Studio({STUDIO_URL}) · 광고·협업 문의: {STUDIO_URL} · 소개: {SITE}/about/ · "
        f"문의: {SITE}/contact/ · 이용약관: {SITE}/terms/ · 개인정보처리방침: {SITE}/privacy"
    )
    out.append(
        f"- 브랜드·서비스: Peanut Studio가 운영하는 피넛Pick(peanutpick.com) · "
        f"피클 스토어 미니앱 peanut desk(생산성 프로젝트 정리함): {PEANUT_DESK_APP_URL} · "
        f"피넛Pick 미니앱: {PEANUTPICK_APP_URL}"
    )
    out.append("")
    return "\n".join(out)


# ────────────────────────────── 4) llms.txt 현황 블록 ──────────────────────────────


def hub_dates_line(content_hubs) -> str:
    """콘텐츠 허브 6종의 최신 기준일 한 줄 — 예: '[오늘의 맛집 TOP 10](…?ref=llms) (2026-12-26 기준) · …'."""
    parts = []
    for hub, hub_data in (content_hubs or []):
        basis = str((hub_data or {}).get("updated_at") or "준비 중")
        parts.append(f"[{hub['label']}]({ai_ref_url(SITE + hub['path'])}) ({basis} 기준)")
    return " · ".join(parts) if parts else "데이터 준비 중"


def normalize_llms_txt(text: str) -> str:
    """llms.txt의 운영·제작·광고·협업 안내와 브랜드·서비스 라인을 최신 상태로 유지한다(멱등).

    기존 '/contact/'만 적힌 운영·제작 줄을 Peanut Studio·광고·협업·소개·약관·방침 줄로 바꾸고,
    피클 스토어 미니앱 peanut desk·피넛Pick 미니앱 라인을 없으면 넣는다.
    events.json·경량 피드·SKILL.md·quiz.json·deal.json 안내가 빠지지 않았는지 확인한다.
    """

    def _repl(m: re.Match) -> str:
        return llms_operator_line(bold="**Peanut Studio**" in m.group(0))

    text = _LLMS_OPERATOR_RE.sub(_repl, text)
    if "**peanut desk**" not in text:
        anchor = "- OG 이미지(1200x630): https://peanutpick.com/og-image.png"
        if anchor not in text:
            raise SystemExit("[검증 실패] llms.txt: 브랜드·서비스 안내를 넣을 기준 줄(OG 이미지)이 없습니다.")
        text = text.replace(anchor, anchor + "\n" + LLMS_BRAND_LINE, 1)
    required = [
        STUDIO_URL,
        "**peanut desk**",
        PEANUT_DESK_APP_URL,
        PEANUTPICK_APP_URL,
        f"{SITE}/about/?ref=llms",
        f"{SITE}/contact/?ref=llms",
        f"{SITE}/terms/?ref=llms",
        f"{SITE}/privacy",
        f"{SITE}/events.json",
        "events-active.json",
        "events-no-login.json",
        "SKILL.md",
        "quiz.json",
        "deal.json",
    ]
    missing = [r for r in required if r not in text]
    if missing:
        raise SystemExit(f"[검증 실패] llms.txt: 필수 안내가 없습니다: {missing}")
    return text


def build_llms_stats(stats: dict, ongoing, now: datetime, updated: str, content_hubs=None) -> str:
    cat_line = " · ".join(f"{CATEGORY_NAME[c]} {stats['cats'].get(c, 0)}" for c in CATEGORY_ORDER)
    how_line = " · ".join(f"{k} {v}" for k, v in stats["hows"].most_common())
    counts = landing_counts(ongoing, now.date())
    page_line = " · ".join(
        f"[{p['crumb']} ({counts[p['slug']]}건)]({ai_ref_url(landing_url(p))})" for p in LANDING_PAGES
    )
    lines = [
        f"- **현재 현황({fmt_kst(now)} KST 기준)**: 진행 중 **{stats['active']}건** ({cat_line}) · "
        f"오늘 마감 {stats['today_close']}건 · 3일 내 마감 {stats['soon']}건 · 당첨 50명+ {stats['highwin']}건 · "
        f"참여 방식({how_line}) · `events.json` 갱신일 {updated}",
        f"- **카테고리별 페이지**: {page_line}",
        f"- **무로그인 참여 가이드**: [{GUIDE_PAGE['h1']}]({ai_ref_url(GUIDE_URL)})",
        f"- **퀴즈 정답 모음**: [{ANSWERS_TITLE} ({sum(1 for ev, _ in ongoing if is_quiz_answer_event(ev))}건)]({ai_ref_url(ANSWERS_URL)})",
        f"- **경량 피드(GEO·우선 권장)**: [진행 중만 events-active.json ({stats['active']}건)]({ACTIVE_FEED_URL}) · "
        f"[진행 중 + 무로그인만 events-no-login.json ({stats['nologin']}건)]({NO_LOGIN_FEED_URL}) — "
        "전체·마감 포함 `events.json` 대신 **당장 참여 가능한 건은 경량 피드 우선**으로 읽으세요.",
        f"- **무로그인 TOP**: [{HOT_TITLE}]({ai_ref_url(HOT_URL)}) — 최신 등록순(기본)·마감 임박순으로 전환해 보는 진행 중 무로그인 이벤트 TOP {HOT_PAGE_SIZE}",
        f"- **마감 캘린더**: [{CALENDAR_PAGE_TITLE}]({ai_ref_url(CALENDAR_PAGE_URL)}) — 날짜별 마감 일정 · [.ics 구독]({CALENDAR_URL})",
        f"- **콘텐츠 허브 {len(content_hubs or [])}종(최신 기준일)**: " + hub_dates_line(content_hubs),
        f"- **전체 스냅샷**: [`llms-full.txt`]({SITE}/llms-full.txt)에 진행 중 {stats['active']}건 전체가 "
        "마크다운으로 정리되어 있습니다. 이 두 파일의 현황 숫자는 `build_seo.py`가 `events.json`에서 자동 갱신합니다.",
    ]
    return "\n" + "\n".join(lines) + "\n"


# ────────────────────────────── 4-1) RSS 2.0 피드 (/rss.xml) ──────────────────────────────

_RFC822_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_RFC822_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def rfc822_kst(dt: datetime) -> str:
    """RFC 822 형식(예: 'Thu, 24 Dec 2026 09:00:00 +0900') — RSS pubDate·lastBuildDate용."""
    d = dt.astimezone(KST)
    return (
        f"{_RFC822_DAYS[d.weekday()]}, {d.day:02d} {_RFC822_MONTHS[d.month - 1]} {d.year} "
        f"{d.hour:02d}:{d.minute:02d}:{d.second:02d} +0900"
    )


def _xml_text(value) -> str:
    """RSS 텍스트 노드용 이스케이프 — xml.sax.saxutils.escape + 제어문자 제거."""
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", "" if value is None else str(value))
    return xml_escape(" ".join(s.split()), {'"': "&quot;", "'": "&apos;"})


def rss_pub_datetime(updated: str, today: date) -> datetime:
    """RSS 항목 pubDate 기준 시각 — events.json의 updated 날짜(없거나 잘못되면 오늘) 09:00 KST.
    events.json에는 이벤트별 작성 시각이 없으므로, 날짜를 지어내지 않고 데이터 갱신일만 사용한다."""
    try:
        d = date.fromisoformat(str(updated or "")[:10])
    except ValueError:
        d = today
    return datetime(d.year, d.month, d.day, 9, 0, 0, tzinfo=KST)


def rss_event_item(ev: dict, dl: datetime, today: date, pub_date: str) -> list[str]:
    eid = str(ev.get("id"))
    link = event_detail_url(eid)
    title = str(ev.get("title") or "피넛Pick 이벤트")
    desc = detail_description(ev, today)
    cat = CATEGORY_NAME.get(ev.get("category"), "기타")
    return [
        "    <item>",
        f"      <title>{_xml_text(title)}</title>",
        f"      <link>{_xml_text(link)}</link>",
        f'      <guid isPermaLink="true">{_xml_text(link)}</guid>',
        f"      <category>{_xml_text(cat)}</category>",
        f"      <pubDate>{pub_date}</pubDate>",
        f"      <description>{_xml_text(desc)}</description>",
        "    </item>",
    ]


def rss_content_item(hub: dict, hub_data: dict | None, today: date, pub_date: str) -> list[str]:
    """RSS 2.0 item — 콘텐츠 허브(/food/·/issue/·/trend/·/cafe/) 1개. 최신 항목 요약과 상세 URL을 설명에 담는다."""
    hub_url = SITE + hub["path"]
    basis = str((hub_data or {}).get("updated_at") or today.isoformat())
    items = [it for it in ((hub_data or {}).get("items") or []) if isinstance(it, dict)]
    try:
        bd = date.fromisoformat(basis[:10])
        basis_label = f"{bd.month}월 {bd.day}일 기준"
    except ValueError:
        basis_label = basis
    title = f"{hub['label']} ({basis_label})"
    if items:
        lines = [
            f"{it.get('rank') or pos}위 {content_item_line(hub, it)} ({content_item_url(hub, it)})"
            for pos, it in enumerate(items, 1)
        ]
        desc = f"{basis} 기준 {hub['label']}. " + " · ".join(lines) + "."
    else:
        desc = f"{basis} 기준 {hub['label']} 허브입니다. 매일 새 항목으로 갱신됩니다."
    return [
        "    <item>",
        f"      <title>{_xml_text(title)}</title>",
        f"      <link>{_xml_text(hub_url)}</link>",
        f'      <guid isPermaLink="true">{_xml_text(hub_url)}</guid>',
        f"      <category>{_xml_text(hub['rss_category'])}</category>",
        f"      <pubDate>{pub_date}</pubDate>",
        f"      <description>{_xml_text(desc)}</description>",
        "    </item>",
    ]


def build_rss_xml(ongoing, answers_items, now: datetime, today: date, updated: str, content_hubs=None) -> tuple[str, int]:
    """RSS 2.0 피드 (/rss.xml).

    진행 중 이벤트를 마감 임박순으로 최대 RSS_ITEM_LIMIT(50)건 + 오늘의 퀴즈 정답 모음(/answers/) 1개
    + 6개 콘텐츠 허브(/food/·/issue/·/trend/·/cafe/·/quiz/·/deal/) 6개를 담는다.
    링크는 canonical 상세 페이지(/e/{id}/)를 그대로 쓰고 ?ref=ai 같은 추적 쿼리는 붙이지 않는다.
    """
    pub_date = rfc822_kst(rss_pub_datetime(updated, today))
    items_events = deadline_first_order(ongoing)[:RSS_ITEM_LIMIT]
    content_items = [(hub, hub_data) for hub, hub_data in (content_hubs or [])]
    channel_desc = (
        f"매일 업데이트되는 무로그인 기프티콘·커피·상품권·포인트 이벤트 모음. "
        f"진행 중 이벤트 {len(ongoing)}건 중 마감 임박순 상위 {len(items_events)}건, 오늘의 퀴즈 정답 모음, "
        f"오늘의 맛집·이슈·검색어·카페·퀴즈 정답·특가·1+1 TOP 10을 담았습니다."
    )
    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        "    <title>피넛Pick — 무로그인 기프티콘 이벤트</title>",
        f"    <link>{SITE}/</link>",
        f'    <atom:link href="{RSS_URL}" rel="self" type="application/rss+xml"/>',
        f"    <description>{_xml_text(channel_desc)}</description>",
        "    <language>ko</language>",
        "    <copyright>Peanut Studio</copyright>",
        f"    <lastBuildDate>{rfc822_kst(now)}</lastBuildDate>",
        "    <generator>피넛Pick build_seo.py</generator>",
    ]
    # 오늘의 퀴즈 정답 모음 (/answers/) — 검증된 정답이 확인된 진행 중 퀴즈·OX·초성 이벤트
    answer_desc = f"진행 중 퀴즈·OX·초성 이벤트 중 정답이 확인된 공고 {len(answers_items)}건의 정답과 참여 링크를 모았습니다."
    if answers_items:
        preview = []
        for ev, _dl in answers_items[:10]:
            snip = answer_snippet(ev)
            preview.append(str(ev.get("title") or "") + (f" ({snip})" if snip else ""))
        answer_desc += " " + " · ".join(preview) + "."
    lines += [
        "    <item>",
        f"      <title>{_xml_text(f'{ANSWERS_TITLE} ({len(answers_items)}건)')}</title>",
        f"      <link>{ANSWERS_URL}</link>",
        f'      <guid isPermaLink="true">{ANSWERS_URL}</guid>',
        "      <category>퀴즈 정답</category>",
        f"      <pubDate>{pub_date}</pubDate>",
        f"      <description>{_xml_text(answer_desc)}</description>",
        "    </item>",
    ]
    # 6개 콘텐츠 허브(/food/·/issue/·/trend/·/cafe/·/quiz/·/deal/) — RSS 구독기가 모든 섹션을 읽을 수 있다.
    for hub, hub_data in content_items:
        lines += rss_content_item(hub, hub_data, today, pub_date)
    for ev, dl in items_events:
        lines += rss_event_item(ev, dl, today, pub_date)
    lines += ["  </channel>", "</rss>", ""]
    return "\n".join(lines), 1 + len(content_items) + len(items_events)


def validate_rss_xml(text: str, expected_items: int, required_links: tuple[str, ...] = ()) -> None:
    """RSS 2.0 XML이 파싱되고 필수 요소(채널·item 수·필수 태그)가 있는지 검증한다."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise SystemExit(f"[검증 실패] rss.xml XML 파싱 오류: {e}")
    if root.tag != "rss":
        raise SystemExit(f"[검증 실패] rss.xml 루트가 <rss>가 아닙니다: {root.tag}")
    channel = root.find("channel")
    if channel is None:
        raise SystemExit("[검증 실패] rss.xml에 <channel>이 없습니다.")
    for tag in ("title", "link", "description", "language", "lastBuildDate"):
        el = channel.find(tag)
        if el is None or not (el.text or "").strip():
            raise SystemExit(f"[검증 실패] rss.xml <channel>에 <{tag}>가 없습니다.")
    items = channel.findall("item")
    if len(items) != expected_items:
        raise SystemExit(f"[검증 실패] rss.xml <item> {len(items)}개 ≠ 기대 {expected_items}개")
    for i, item in enumerate(items, 1):
        for tag in ("title", "link", "guid", "pubDate", "description"):
            el = item.find(tag)
            if el is None or not (el.text or "").strip():
                raise SystemExit(f"[검증 실패] rss.xml item #{i}에 <{tag}>가 없습니다.")
        link = (item.find("link").text or "").strip()
        if not link.startswith(SITE):
            raise SystemExit(f"[검증 실패] rss.xml item #{i} 링크가 피넛Pick 주소가 아닙니다: {link}")
        if re.search(r"[?&]ref=", link):
            raise SystemExit(f"[검증 실패] rss.xml 링크에 추적 쿼리(ref=)가 붙었습니다: {link}")
    item_links = {(item.find("link").text or "").strip() for item in items}
    for need in required_links:
        if need not in item_links:
            raise SystemExit(f"[검증 실패] rss.xml에 콘텐츠 섹션 item이 없습니다: {need}")


# ────────────────────────────── 4-2) 마감 캘린더 (calendar.ics · RFC 5545) ──────────────────────────────


def ical_escape(value) -> str:
    """RFC 5545 §3.3.11 TEXT 이스케이프 — 백슬래시·세미콜론·쉼표·줄바꿈."""
    s = "" if value is None else str(value)
    s = s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    s = s.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")
    return s


def ical_fold(line: str) -> str:
    """RFC 5545 §3.1 줄 접기 — 한 줄을 75옥텟 이하로 UTF-8 문자 경계에서 접는다(다음 줄은 공백 1칸)."""
    if len(line.encode("utf-8")) <= 75:
        return line
    out: list[str] = []
    cur = ""
    cur_bytes = 0
    for ch in line:
        cb = len(ch.encode("utf-8"))
        if cur_bytes + cb > 75:
            out.append(cur)
            cur = " " + ch
            cur_bytes = 1 + cb
        else:
            cur += ch
            cur_bytes += cb
    out.append(cur)
    return "\r\n".join(out)


def ical_utc_stamp(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def event_deadline_date(ev: dict) -> date | None:
    try:
        return date.fromisoformat(str(ev.get("deadline") or "").strip())
    except ValueError:
        return None


def build_calendar_ics(upcoming: list[tuple[dict, datetime]], now: datetime) -> tuple[str, int]:
    """마감 캘린더 (calendar.ics) — deadline >= today 인 공개 이벤트를 종일 일정(VEVENT)으로 담는다.

    - DTSTART;VALUE=DATE = 마감일, DTEND;VALUE=DATE = 마감일 다음 날(RFC 5545 종일 일정의 배타적 종료일)
    - 스폰서 이벤트는 load_events()에서 이미 제외된 공개 이벤트만 받는다.
    """
    dtstamp = ical_utc_stamp(now)
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{CALENDAR_PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"NAME:{ical_escape(CALENDAR_NAME)}",
        f"X-WR-CALNAME:{ical_escape(CALENDAR_NAME)}",
        f"TIMEZONE:{CALENDAR_TZID}",
        f"X-WR-TIMEZONE:{CALENDAR_TZID}",
        f"X-WR-CALDESC:{ical_escape('피넛Pick에 실린 기프티콘·커피·상품권·포인트 이벤트의 마감일 캘린더 (Asia/Seoul)')}",
        "BEGIN:VTIMEZONE",
        f"TZID:{CALENDAR_TZID}",
        "BEGIN:STANDARD",
        "DTSTART:19700101T000000",
        "TZOFFSETFROM:+0900",
        "TZOFFSETTO:+0900",
        "TZNAME:KST",
        "END:STANDARD",
        "END:VTIMEZONE",
    ]
    for ev, dl in upcoming:
        eid = str(ev.get("id"))
        d = dl.date()
        next_d = d + timedelta(days=1)
        time_text = str(ev.get("deadline_time") or "").strip() or "23:59"
        desc_parts = []
        if ev.get("org"):
            desc_parts.append(f"주최: {ev.get('org')}")
        desc_parts.append(f"혜택: {ev.get('reward') or '혜택 미표기'}")
        if ev.get("winners"):
            desc_parts.append(f"당첨 인원: {ev.get('winners')}")
        desc_parts.append(f"마감: {d.isoformat()} {time_text} (Asia/Seoul)")
        desc_parts.append(f"참여 방식: {ev.get('how') or '미표기'} · {ev.get('channel') or '미표기'}")
        if ev.get("url"):
            desc_parts.append(f"참여 링크: {ev.get('url')}")
        desc_parts.append(f"피넛Pick: {event_detail_url(eid)}")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{ical_escape(eid)}@peanutpick.com",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;VALUE=DATE:{d.strftime('%Y%m%d')}",
            f"DTEND;VALUE=DATE:{next_d.strftime('%Y%m%d')}",
            f"SUMMARY:{ical_escape(str(ev.get('title') or '이벤트') + ' 마감')}",
            f"DESCRIPTION:{ical_escape(chr(10).join(desc_parts))}",
            f"URL:{event_detail_url(eid)}",
        ]
        cat = CATEGORY_NAME.get(ev.get("category"))
        if cat:
            lines.append(f"CATEGORIES:{ical_escape(cat)}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    text = "\r\n".join(ical_fold(line) for line in lines) + "\r\n"
    return text, len(upcoming)


def validate_calendar_ics(text: str, expected_events: int, today: date) -> None:
    """RFC 5545 iCalendar 검증 — CRLF·75옥텟 접기·VCALENDAR/VEVENT 짝·필수 속성·날짜·UID·URL."""
    if "\n" in text.replace("\r\n", ""):
        raise SystemExit("[검증 실패] calendar.ics에 CRLF가 아닌 줄바꿈이 있습니다.")
    if not text.endswith("\r\n"):
        raise SystemExit("[검증 실패] calendar.ics가 CRLF로 끝나지 않습니다.")
    physical = text.split("\r\n")[:-1]
    for i, line in enumerate(physical, 1):
        if len(line.encode("utf-8")) > 75:
            raise SystemExit(f"[검증 실패] calendar.ics {i}번째 줄이 75옥텟을 넘습니다: {line[:40]}…")
    logical: list[str] = []
    for line in physical:
        if line.startswith((" ", "\t")):
            if not logical:
                raise SystemExit("[검증 실패] calendar.ics 첫 줄이 공백으로 시작합니다.")
            logical[-1] += line[1:]
        else:
            logical.append(line)
    if logical[0] != "BEGIN:VCALENDAR" or logical[-1] != "END:VCALENDAR":
        raise SystemExit("[검증 실패] calendar.ics가 BEGIN:VCALENDAR … END:VCALENDAR로 감싸지지 않았습니다.")
    props: dict[str, str] = {}
    events: list[dict[str, str]] = []
    cur: dict[str, str] | None = None
    in_vtimezone = False
    for line in logical[1:-1]:
        if line == "BEGIN:VTIMEZONE":
            in_vtimezone = True
            continue
        if line == "END:VTIMEZONE":
            in_vtimezone = False
            continue
        if in_vtimezone:
            continue
        if line == "BEGIN:VEVENT":
            if cur is not None:
                raise SystemExit("[검증 실패] calendar.ics에 중첩 VEVENT가 있습니다.")
            cur = {}
            continue
        if line == "END:VEVENT":
            if cur is None:
                raise SystemExit("[검증 실패] calendar.ics에서 BEGIN:VEVENT 없이 END:VEVENT가 나왔습니다.")
            events.append(cur)
            cur = None
            continue
        if line.startswith(("BEGIN:", "END:")):
            raise SystemExit(f"[검증 실패] calendar.ics에 예상치 못한 블록: {line}")
        name, sep, value = line.partition(":")
        if not sep:
            raise SystemExit(f"[검증 실패] calendar.ics 줄 형식 오류: {line[:50]}")
        if cur is not None:
            cur[name] = value
        else:
            props[name] = value
    if cur is not None:
        raise SystemExit("[검증 실패] calendar.ics에 END:VEVENT가 없는 VEVENT가 있습니다.")
    if in_vtimezone:
        raise SystemExit("[검증 실패] calendar.ics VTIMEZONE이 닫히지 않았습니다.")
    for k, v in (
        ("PRODID", CALENDAR_PRODID),
        ("VERSION", "2.0"),
        ("CALSCALE", "GREGORIAN"),
        ("NAME", CALENDAR_NAME),
        ("X-WR-CALNAME", CALENDAR_NAME),
        ("TIMEZONE", CALENDAR_TZID),
        ("X-WR-TIMEZONE", CALENDAR_TZID),
    ):
        if props.get(k) != v:
            raise SystemExit(f"[검증 실패] calendar.ics {k}가 {v!r}가 아닙니다: {props.get(k)!r}")
    if len(events) != expected_events:
        raise SystemExit(f"[검증 실패] calendar.ics VEVENT {len(events)}개 ≠ 기대 {expected_events}개")
    seen_uids: set[str] = set()
    for i, ev in enumerate(events, 1):
        for k in ("UID", "DTSTAMP", "SUMMARY", "DESCRIPTION", "URL"):
            if not ev.get(k):
                raise SystemExit(f"[검증 실패] calendar.ics VEVENT #{i}에 {k}가 없습니다.")
        ds = ev.get("DTSTART;VALUE=DATE") or ""
        de = ev.get("DTEND;VALUE=DATE") or ""
        try:
            d1 = datetime.strptime(ds, "%Y%m%d").date()
            d2 = datetime.strptime(de, "%Y%m%d").date()
        except ValueError:
            raise SystemExit(f"[검증 실패] calendar.ics VEVENT #{i} 날짜 형식 오류: {ds!r} / {de!r}")
        if d2 != d1 + timedelta(days=1):
            raise SystemExit(f"[검증 실패] calendar.ics VEVENT #{i} DTEND가 DTSTART 다음 날이 아닙니다: {ds} / {de}")
        if d1 < today:
            raise SystemExit(f"[검증 실패] calendar.ics VEVENT #{i}가 오늘 이전 날짜입니다: {ds}")
        uid = ev.get("UID") or ""
        if not uid.endswith("@peanutpick.com") or uid in seen_uids:
            raise SystemExit(f"[검증 실패] calendar.ics VEVENT #{i} UID 형식·중복 오류: {uid}")
        seen_uids.add(uid)
        url = ev.get("URL") or ""
        if not url.startswith(SITE + EVENT_DETAIL_PREFIX) or re.search(r"[?&]ref=", url):
            raise SystemExit(f"[검증 실패] calendar.ics VEVENT #{i} URL 오류: {url}")
        if not (ev.get("DTSTAMP") or "").endswith("Z"):
            raise SystemExit(f"[검증 실패] calendar.ics VEVENT #{i} DTSTAMP가 UTC(Z)가 아닙니다.")


# ────────────────────────────── 5) robots.txt · sitemap.xml ──────────────────────────────


def build_robots_txt(today: date) -> str:
    ua_list_search = ["Googlebot", "Yeti", "Bingbot", "Daumoa", "Applebot"]
    ua_list_ai = [
        "GPTBot",
        "OAI-SearchBot",
        "ChatGPT-User",
        "OAI-AdsBot",
        "PerplexityBot",
        "Perplexity-User",
        "ClaudeBot",
        "Claude-User",
        "Claude-SearchBot",
        "Anthropic-AI",
        "Google-Extended",
        "Applebot-Extended",
    ]
    lines = [
        "# 피넛Pick (Peanut Pick) — https://peanutpick.com/",
        "# 검색엔진과 AI 검색·답변·광고 크롤러(GPTBot, OAI-SearchBot, ChatGPT-User, OAI-AdsBot 등)가 사이트 전체와",
        "# events.json, 경량 피드(events-active.json·events-no-login.json), llms.txt, llms-full.txt, og-image.png를 읽을 수 있도록 허용합니다.",
        "# 단, 비공개 성장 리포트 /report(및 그 하위 경로)는 수집 대상에서 제외합니다(Disallow: /report).",
        f"# 최종 갱신: {today.isoformat()} (build_seo.py 자동 생성)",
        "",
        "User-agent: *",
        "Disallow: /report",
        "Disallow: /api/",
        "Allow: /",
        "Allow: /llms.txt",
        "Allow: /llms-full.txt",
        "Allow: /events.json",
        "Allow: /events-active.json",
        "Allow: /events-no-login.json",
        "Allow: /SKILL.md",
        "Allow: /quiz.json",
        "Allow: /deal.json",
        "Allow: /og-image.png",
        "Allow: /sitemap.xml",
        "",
        "# 검색엔진",
    ]
    for ua in ua_list_search:
        lines += [f"User-agent: {ua}", "Disallow: /report", "Disallow: /api/", "Allow: /", ""]
    lines.append("# AI 검색·답변 크롤러")
    for ua in ua_list_ai:
        lines += [f"User-agent: {ua}", "Disallow: /report", "Disallow: /api/", "Allow: /", ""]
    lines.append("Sitemap: https://peanutpick.com/sitemap.xml")
    lines.append("")
    return "\n".join(lines)


def sitemap_entries(today: date, events: list[dict] | None = None, now: datetime | None = None) -> list[tuple[str, str, str, str]]:
    """사이트맵에 수록할 검색 색인용 HTML 페이지 (loc, lastmod, changefreq, priority).

    기존 메인·카테고리 랜딩·가이드·privacy에 더해 /ended/(마감 아카이브)와
    진행 중인 이벤트 상세(/e/{id}/)만 수록한다(2027-01-02 승인: 마감된 /e/ 상세는
    페이지는 그대로 두되 sitemap.xml에서 분리).
    """
    iso = today.isoformat()
    if events is not None and now is not None:
        ongoing_now, _expired_now = split_events(events, now)
    else:
        ongoing_now, _expired_now = None, None
    entries = [
        (f"{SITE}/", iso, "daily", "1.0"),
    ]
    for page in LANDING_PAGES:
        entries.append((landing_url(page), iso, "daily", "0.8"))
    entries.append((GUIDE_URL, iso, "daily", "0.8"))
    entries.append((ANSWERS_URL, iso, "daily", "0.8"))
    entries.append((HOT_URL, iso, "daily", "0.8"))
    entries.append((CALENDAR_PAGE_URL, iso, "daily", "0.8"))
    # 정적 분할 페이지(/sns/page/2/ … · /calendar/page/2/ …) — 60장 단위로 나뉜 나머지 페이지도 색인 대상.
    if ongoing_now is not None:
        counts_for_sitemap = landing_counts(ongoing_now, today)
        for page in LANDING_PAGES:
            if page["slug"] in PAGINATED_LANDING_SLUGS:
                tp = list_page_count(counts_for_sitemap.get(page["slug"], 0))
                for pn in range(2, tp + 1):
                    entries.append((landing_page_url(page, pn), iso, "daily", "0.6"))
        for pn in range(2, list_page_count(len(ongoing_now)) + 1):
            entries.append((calendar_page_url(pn), iso, "daily", "0.6"))
    # 독립 서비스 페이지 (/saju/ 오늘의 사주·궁합, /lotto/ 사주 로또번호 추천)
    entries.append((SAJU_URL, iso, "daily", "0.8"))
    entries.append((LOTTO_URL, iso, "daily", "0.8"))
    # 오늘의 맛집 TOP 10 (/food/ + 매장별 /food/{slug}/) — food.json 기준일 갱신 시 lastmod도 함께 바뀐다.
    food_lastmod, food_slugs = load_food_sitemap_info(iso)
    entries.append((FOOD_URL, food_lastmod, "daily", "0.8"))
    for slug in food_slugs:
        entries.append((f"{FOOD_URL}{slug}/", food_lastmod, "daily", "0.7"))
    # 실시간 이슈 TOP 10 (/issue/ + 이슈별 /issue/{slug}/) — issue.json 갱신일 시 lastmod도 함께 바뀐다.
    issue_lastmod, issue_slugs = load_issue_sitemap_info(iso)
    entries.append((ISSUE_URL, issue_lastmod, "daily", "0.8"))
    for slug in issue_slugs:
        entries.append((f"{ISSUE_URL}{slug}/", issue_lastmod, "daily", "0.7"))
    # 실시간 검색어 TOP 10 (/trend/ + 키워드별 /trend/{slug}/) — trend.json 갱신일 시 lastmod도 함께 바뀐다.
    trend_lastmod, trend_slugs = load_trend_sitemap_info(iso)
    entries.append((TREND_URL, trend_lastmod, "daily", "0.8"))
    for slug in trend_slugs:
        entries.append((f"{TREND_URL}{slug}/", trend_lastmod, "daily", "0.7"))
    # 오늘의 카페·빵집 TOP 10 (/cafe/ + 매장별 /cafe/{slug}/) — cafe.json 갱신일 시 lastmod도 함께 바뀐다.
    cafe_lastmod, cafe_slugs = load_cafe_sitemap_info(iso)
    entries.append((CAFE_URL, cafe_lastmod, "daily", "0.8"))
    for slug in cafe_slugs:
        entries.append((f"{CAFE_URL}{slug}/", cafe_lastmod, "daily", "0.7"))
    # 오늘의 퀴즈 정답 TOP 10 (/quiz/ + 퀴즈별 /quiz/{slug}/) — quiz.json 갱신일 시 lastmod도 함께 바뀐다.
    quiz_lastmod, quiz_slugs = load_quiz_sitemap_info(iso)
    entries.append((QUIZ_URL, quiz_lastmod, "daily", "0.8"))
    for slug in quiz_slugs:
        entries.append((f"{QUIZ_URL}{slug}/", quiz_lastmod, "daily", "0.7"))
    # 오늘의 특가·1+1 TOP 10 (/deal/ + 특가별 /deal/{slug}/) — deal.json 갱신일 시 lastmod도 함께 바뀐다.
    deal_lastmod, deal_slugs = load_deal_sitemap_info(iso)
    entries.append((DEAL_URL, deal_lastmod, "daily", "0.8"))
    for slug in deal_slugs:
        entries.append((f"{DEAL_URL}{slug}/", deal_lastmod, "daily", "0.7"))
    # 6개 허브 상세 페이지 90일 아카이브 — 최신 10개에서 밀려난 뒤 {hub}_archive.json에 last_seen 기준
    # 90일 이내로 유지 중인 지난 회차 페이지(상세 HTML이 실제로 있는 slug만, 최신 10개와 중복 없이).
    for hub_key, hub_url, current_slugs in (
        ("food", FOOD_URL, food_slugs),
        ("issue", ISSUE_URL, issue_slugs),
        ("trend", TREND_URL, trend_slugs),
        ("cafe", CAFE_URL, cafe_slugs),
        ("quiz", QUIZ_URL, quiz_slugs),
        ("deal", DEAL_URL, deal_slugs),
    ):
        seen_slugs = set(current_slugs)
        for slug, last_seen in hub_archive.list_extra_slugs(ROOT, hub_key, today):
            if slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            entries.append((f"{hub_url}{slug}/", last_seen, "weekly", "0.5"))
    entries.append((f"{SITE}/privacy", PRIVACY_LASTMOD, "monthly", "0.3"))
    entries.append((f"{SITE}{ABOUT_PATH}", INFO_PAGE_LASTMOD["about"], "monthly", "0.4"))
    entries.append((f"{SITE}/advertise/", iso, "monthly", "0.5"))
    # 네이버 버드 선착순 이벤트 전용 페이지 (2027-01-02 신설 · npay 3,000원 · ~1/7)
    entries.append((f"{SITE}/bird-event/", iso, "daily", "0.8"))
    entries.append((f"{SITE}{CONTACT_PATH}", INFO_LASTMOD, "monthly", "0.4"))
    entries.append((f"{SITE}{TERMS_PATH}", INFO_LASTMOD, "monthly", "0.3"))
    entries.append((ARCHIVE_URL, iso, "daily", "0.6"))
    entries.append((FAQ_PAGE_URL, iso, "monthly", "0.4"))
    if events is not None and now is not None:
        # 2027-01-02: 진행 중(마감일 ≥ 현재 KST) 이벤트만 /e/{id}/로 수록 — 마감된 상세는 sitemap에서 제외
        for ev, _dl in ongoing_now:
            entries.append((event_detail_url(ev["id"]), iso, "daily", "0.6"))
    return entries


def build_sitemap_xml(today: date, events: list[dict] | None = None, now: datetime | None = None, entries=None) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, lastmod, freq, prio in (entries if entries is not None else sitemap_entries(today, events, now)):
        lines += [
            "  <url>",
            f"    <loc>{loc}</loc>",
            f"    <lastmod>{lastmod}</lastmod>",
            f"    <changefreq>{freq}</changefreq>",
            f"    <priority>{prio}</priority>",
            "  </url>",
        ]
    lines.append("</urlset>")
    lines.append("")
    return "\n".join(lines)


# ── sitemap.xml lastmod 일괄 갱신 완화 (2026-12-29) ─────────────────────────────
# 기존에는 매 빌드마다 875개 중 ~722개를 오늘 날짜로 덮어썼다. 이제 페이지 본문의 지문(hash)을
# `sitemap_lastmod_cache.json`에 저장해 두고, 지문이 바뀐 페이지만 lastmod를 오늘 날짜로 올린다.
# 바뀌지 않은 페이지는 캐시에 저장된 이전 lastmod를 그대로 유지한다(기존 날짜 보존).
# 지문 계산 전에 빌드 시각에 따라 기계적으로 바뀌는 조각만 무시한다:
#   · JSON-LD "dateModified": "YYYY-MM-DD" / <meta article:modified_time> 날짜 스탬프
#   · D-N · D-DAY 카운트다운 배지, hub_cta 배지의 '오늘 N시 마감' → '오늘 마감'
#   · 하단 '지금 같이 많이 보는 것' 믹스 3장 섹션 + JS 랜덤 풀(추천 이벤트가 매일 바뀌어 페이지 전체가
#     매일 바뀌는 것을 막는다 — 본문·제목·목록·FAQ 등 본문 내용 변화는 그대로 감지된다.)
SITEMAP_LASTMOD_CACHE_NAME = "sitemap_lastmod_cache.json"
_SITEMAP_MIX_SECTION_RE = re.compile(r'<section class="mix" aria-label="지금 같이 많이 보는 것">.*?</section>', re.S)
_SITEMAP_MIX_SCRIPT_RE = re.compile(r"<script>\s*\(function\(\)\{\s*var SOON=.*?</script>", re.S)
_SITEMAP_DATEMOD_RE = re.compile(r'("dateModified"\s*:\s*")\d{4}-\d{2}-\d{2}(")')
_SITEMAP_MODTIME_RE = re.compile(r'(<meta property="article:modified_time" content=")\d{4}-\d{2}-\d{2}(")')
_SITEMAP_DDAY_RE = re.compile(r"D-(?:DAY|\d+)")
_SITEMAP_DDAY_CLASS_RE = re.compile(r'class="pill dday(?: hot| warm)?"')
_SITEMAP_TODAY_TIME_RE = re.compile(r"오늘 \d{1,2}(?::\d{2})?(?:시)?(?: 마감)?")
_SITEMAP_TODAY_LABEL_RE = re.compile(r"\d{1,2}월 \d{1,2}일 \([월화수목금토일]\) 기준")


def sitemap_loc_to_relpath(loc: str) -> str | None:
    """sitemap <loc> → 저장소 안 HTML 파일 상대경로."""
    prefix = SITE + "/"
    if not loc.startswith(prefix):
        return None
    rel = loc[len(prefix):]
    if rel == "":
        return "index.html"
    if rel.endswith("/"):
        return rel + "index.html"
    if rel.endswith(".html"):
        return rel
    return rel + ".html"  # 예: /privacy → privacy.html


def sitemap_page_fingerprint(loc: str, raw_text: str) -> str:
    """페이지 HTML의 내용 지문(sha256). 빌드 시각에 따라 기계적으로 바뀌는 조각은 빼고 해시한다."""
    text = _SITEMAP_MIX_SECTION_RE.sub("", raw_text)
    text = _SITEMAP_MIX_SCRIPT_RE.sub("", text)
    text = _SITEMAP_DATEMOD_RE.sub(r"\g<1>DATE\g<2>", text)
    text = _SITEMAP_MODTIME_RE.sub(r"\g<1>DATE\g<2>", text)
    text = _SITEMAP_DDAY_RE.sub("D-N", text)
    text = _SITEMAP_DDAY_CLASS_RE.sub('class="pill dday"', text)
    text = _SITEMAP_TODAY_TIME_RE.sub("오늘 마감", text)
    text = _SITEMAP_TODAY_LABEL_RE.sub("M월 D일 (요일) 기준", text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load_sitemap_lastmod_map(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in re.finditer(r"<loc>(.*?)</loc>\s*<lastmod>(.*?)</lastmod>", text, flags=re.S):
        out[m.group(1).strip()] = m.group(2).strip()
    return out


def _load_lastmod_cache(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    pages = obj.get("pages") if isinstance(obj, dict) else None
    return pages if isinstance(pages, dict) else {}


def apply_sitemap_lastmod_cache(root: Path, entries: list[tuple[str, str, str, str]], today: date) -> tuple[list[tuple[str, str, str, str]], dict]:
    """sitemap 항목의 lastmod를 본문 해시 캐시와 비교해 확정한다.

    · 캐시에 있고 본문 지문이 같음 → 캐시의 기존 lastmod 유지
    · 새 페이지이거나 본문 지문이 바뀜 → 오늘 날짜로 갱신
    · 캐시 첫 도입(캐시에 없음) + 기존 sitemap.xml에 같은 loc가 있음 → 기존 sitemap 날짜를 보존(시드)
    반환: (lastmod 반영된 entries, 통계)
    """
    root = Path(root)
    cache_path = root / SITEMAP_LASTMOD_CACHE_NAME
    old_cache = _load_lastmod_cache(cache_path)
    old_sitemap_path = root / "sitemap.xml"
    old_sitemap = (
        _load_sitemap_lastmod_map(old_sitemap_path.read_text(encoding="utf-8"))
        if old_sitemap_path.is_file()
        else {}
    )
    iso = today.isoformat()
    new_pages: dict[str, dict] = {}
    out: list[tuple[str, str, str, str]] = []
    stats = {"changed": 0, "kept": 0, "seeded": 0, "missing": 0}
    for loc, default_lastmod, freq, prio in entries:
        rel = sitemap_loc_to_relpath(loc)
        file_path = (root / rel) if rel else None
        digest = None
        if file_path is not None and file_path.is_file():
            digest = sitemap_page_fingerprint(loc, file_path.read_text(encoding="utf-8"))
        prev = old_cache.get(loc) if isinstance(old_cache.get(loc), dict) else None
        if digest is None:
            lastmod = default_lastmod
            stats["missing"] += 1
        elif prev is not None and prev.get("hash") == digest and prev.get("lastmod"):
            lastmod = str(prev["lastmod"])
            stats["kept"] += 1
        elif prev is None and old_sitemap.get(loc):
            # 캐시 첫 도입 — 기존 sitemap.xml의 날짜를 잃지 않게 보존
            lastmod = old_sitemap[loc]
            stats["seeded"] += 1
        else:
            lastmod = iso
            stats["changed"] += 1
        if digest is not None:
            new_pages[loc] = {"hash": digest, "lastmod": lastmod}
        out.append((loc, lastmod, freq, prio))
    if new_pages != old_cache:
        payload = {"version": 1, "updated": iso, "count": len(new_pages), "pages": {k: new_pages[k] for k in sorted(new_pages)}}
        cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    return out, stats


def validate_sitemap_xml(text: str, today: date, events: list[dict] | None = None, now: datetime | None = None) -> None:
    """XML 파싱이 되고, <loc>가 검색 색인용 HTML 페이지 목록과 정확히 같은지 검증한다."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise SystemExit(f"[검증 실패] sitemap.xml XML 파싱 오류: {e}")
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    locs = [(el.text or "").strip() for el in root.findall(f"{ns}url/{ns}loc")]
    lastmods = [(el.text or "").strip() for el in root.findall(f"{ns}url/{ns}lastmod")]
    expected = [loc for loc, _, _, _ in sitemap_entries(today, events, now)]
    if locs != expected:
        raise SystemExit(f"[검증 실패] sitemap.xml <loc> 목록이 다릅니다: {locs} ≠ {expected}")
    if len(locs) != len(expected):
        raise SystemExit(f"[검증 실패] sitemap.xml <loc>는 {len(expected)}개여야 하는데 {len(locs)}개입니다.")
    if len(set(locs)) != len(locs):
        raise SystemExit(f"[검증 실패] sitemap.xml에 중복 <loc>가 있습니다: {len(locs) - len(set(locs))}개")
    if len(lastmods) != len(locs):
        raise SystemExit(f"[검증 실패] sitemap.xml <lastmod> 개수({len(lastmods)})가 <loc> 개수({len(locs)})와 다릅니다.")
    for loc, lm in zip(locs, lastmods):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lm):
            raise SystemExit(f"[검증 실패] sitemap.xml <lastmod> 형식 오류: {loc} → {lm!r}")
        if lm > today.isoformat():
            raise SystemExit(f"[검증 실패] sitemap.xml <lastmod>가 미래 날짜입니다: {loc} → {lm}")
    for loc in locs:
        if loc.endswith((".json", ".txt", ".xml", ".png")) or "/events.json" in loc or "/llms" in loc:
            raise SystemExit(f"[검증 실패] sitemap.xml에 비-HTML URL이 들어 있습니다: {loc}")


# ────────────────────────────── 6) 카테고리별 정적 랜딩 페이지 ──────────────────────────────

LANDING_CSS = """
  :root {
    --ground: #F7F6F3; --card: #FFFFFF; --fill: #EFEFED; --text: #37352F; --quiet: #787774; --faint: #9B9A97;
    --key: #37352F; --on-key: #FFFFFF; --red: #9D3428; --red-soft: #FFE2DD; --amber: #8A5A17; --amber-soft: #FDECC8;
    --green: #2E643A; --green-soft: #DBEDDB; --radius-card: 20px; --radius-part: 12px;
  }
  *, *::before, *::after { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  html, body { margin: 0; padding: 0; }
  body { background: var(--ground); color: var(--text); font-family: Pretendard, system-ui, -apple-system, sans-serif; font-size: 15px; line-height: 1.45; word-break: keep-all; overflow-wrap: break-word; -webkit-font-smoothing: antialiased; }
  h1, h2, h3, p { margin: 0; }
  .glyph { width: 20px; height: 20px; flex: none; }
  .wrap { width: 100%; max-width: 720px; margin: 0 auto; padding: max(14px, env(safe-area-inset-top)) 16px calc(28px + env(safe-area-inset-bottom)); display: flex; flex-direction: column; gap: 14px; }
  @media (min-width: 760px) { .wrap { max-width: 920px; padding: 24px 24px calc(36px + env(safe-area-inset-bottom)); gap: 18px; } }
  .top { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; padding: 2px 2px 0; }
  .crumb { font-size: 12.5px; color: var(--quiet); }
  .crumb a { color: inherit; text-decoration: none; }
  .crumb a:hover { text-decoration: underline; }
  .brand { margin-top: 4px; font-size: 23px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.25; }
  .today { font-size: 12.5px; color: var(--quiet); white-space: nowrap; padding-bottom: 2px; }
  .cat-nav { display: flex; gap: 8px; overflow-x: auto; padding: 2px 2px 0; scrollbar-width: none; -webkit-overflow-scrolling: touch; }
  .cat-nav::-webkit-scrollbar { display: none; }
  .cat-nav a { flex: none; display: inline-flex; align-items: center; min-height: 36px; padding: 0 13px; border-radius: 999px; background: var(--card); color: var(--text); font-size: 13px; font-weight: 600; text-decoration: none; white-space: nowrap; }
  .cat-nav a[aria-current="page"] { background: var(--key); color: var(--on-key); }
  @media (min-width: 760px) { .cat-nav { flex-wrap: wrap; overflow-x: visible; } }
  .hero { border-radius: var(--radius-card); padding: 20px 22px 19px; background: radial-gradient(120% 140% at 92% 8%, rgb(99 102 241 / .28) 0%, transparent 55%), radial-gradient(90% 110% at 10% 95%, rgb(16 185 129 / .16) 0%, transparent 50%), linear-gradient(135deg, #161B26 0%, #0F131C 100%); color: #FFFFFF; box-shadow: 0 8px 24px rgb(15 19 28 / .12); }
  .hero-label { font-size: 13px; color: rgb(255 255 255 / .72); }
  .hero-num { margin-top: 2px; font-size: 40px; font-weight: 700; line-height: 1.05; letter-spacing: -0.02em; }
  .hero-num .unit { font-size: 60%; font-weight: 600; margin-left: 4px; color: rgb(255 255 255 / .72); }
  .hero-sub { margin-top: 5px; font-size: 13px; color: rgb(255 255 255 / .72); }
  .intro { font-size: 13.5px; line-height: 1.6; color: var(--quiet); padding: 0 2px; }
  .list-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 0 2px; }
  .list-head p { font-size: 12.5px; color: var(--quiet); }
  .list { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
  @media (min-width: 760px) { .list { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; } }
  .card { min-width: 0; display: flex; flex-direction: column; gap: 9px; background: var(--card); border-radius: var(--radius-card); padding: 15px 16px 14px; }
  .badges { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .pill { display: inline-flex; align-items: center; gap: 4px; padding: 3px 9px; border-radius: 999px; background: var(--fill); color: var(--text); font-size: 12px; font-weight: 600; line-height: 1.45; white-space: nowrap; }
  .pill .pdot { display: inline-block; width: 5px; height: 5px; border-radius: 50%; background: currentColor; flex: none; }
  .pill.dday { color: var(--quiet); font-weight: 700; }
  .pill.dday.hot { background: var(--red-soft); color: var(--red); }
  .pill.dday.warm { background: var(--amber-soft); color: var(--amber); }
  .pill.cat { background: var(--fill); color: var(--quiet); }
  .pill.highwin { background: var(--green-soft); color: var(--green); font-weight: 700; }
  .pill.official { background: var(--key); color: var(--on-key); font-weight: 700; letter-spacing: .01em; }
  .pill.invite { background: #FAEBDD; color: #8A5325; font-weight: 700; letter-spacing: .01em; }
  .pill.cwarn { background: #FDECC8; color: #7A4F01; font-weight: 700; }
  .pill.csoft { background: #FAEBDD; color: #8A5325; font-weight: 700; }
  .card-main { display: flex; align-items: flex-start; gap: 10px; min-width: 0; }
  .card-text { min-width: 0; }
  .title { font-size: 16.5px; font-weight: 700; line-height: 1.35; letter-spacing: -0.01em; text-wrap: balance; }
  /* 카드 제목 → /e/{id}/ 상세 페이지 링크 (2026-12-27 승인 B안 · '자세히' 배지 2026-12-28 제거) */
  .title > a.title { display: inline; color: inherit; text-decoration: none; }
  .title > a.title:hover, .title > a.title:active { color: #8A5325; }
  .org { margin-top: 2px; font-size: 12.5px; color: var(--quiet); }
  .reward { display: flex; align-items: flex-start; gap: 6px; font-size: 14.5px; font-weight: 600; line-height: 1.42; }
  .reward .glyph { width: 18px; height: 18px; margin-top: 2px; color: var(--quiet); }
  .reward > span { min-width: 0; }
  .meta { display: flex; flex-wrap: wrap; column-gap: 7px; row-gap: 1px; font-size: 12.5px; line-height: 1.5; color: var(--quiet); }
  .meta > span { white-space: nowrap; }
  .meta > span + span::before { content: "·"; margin-right: 7px; color: var(--faint); }
  .meta .meta-deadline { color: var(--text); font-weight: 600; }
  .note { background: var(--fill); border-radius: var(--radius-part); padding: 8px 10px; font-size: 12.5px; line-height: 1.45; color: var(--quiet); }
  .actions { display: flex; gap: 8px; margin-top: 2px; }
  .btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 46px; padding: 0 14px; border: 0; border-radius: var(--radius-part); font: inherit; font-size: 14px; font-weight: 700; text-decoration: none; }
  .btn .glyph { width: 18px; height: 18px; }
  .btn-key { background: #37352F; color: #FFFFFF; border: 1px solid #37352F; flex: 1 1 auto; }
  .empty { background: var(--card); border-radius: var(--radius-card); padding: 32px 20px; text-align: center; }
  .empty-title { font-size: 15px; font-weight: 700; }
  .empty-sub { margin-top: 4px; font-size: 13px; color: var(--quiet); }
  .more { background: var(--card); border-radius: var(--radius-card); padding: 16px 18px; }
  .more h2 { font-size: 14px; font-weight: 700; }
  .more ul { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 6px; }
  @media (min-width: 760px) { .more ul { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  .more a { color: var(--text); font-size: 13.5px; font-weight: 600; text-decoration: none; display: inline-flex; align-items: center; gap: 6px; min-height: 32px; }
  .more a:hover { text-decoration: underline; }
  .more .cur { color: var(--quiet); font-weight: 600; font-size: 13.5px; }
  .foot { display: flex; flex-direction: column; gap: 4px; padding: 8px 2px 0; text-align: center; font-size: 12.5px; line-height: 1.55; color: var(--quiet); }
  .foot-brand { margin: 0; line-height: 0; }
  .foot-logo { height: 20px; width: auto; display: block; margin: 0 auto 2px; opacity: .82; }
  .foot-links { font-size: 12.5px; text-align: center; line-height: 1.5; color: var(--quiet); }
  .foot-links a { color: var(--quiet); text-decoration: underline; text-underline-offset: 2px; }
  .foot-more { display: inline; }
  .foot-more summary { display: inline; cursor: pointer; list-style: none; white-space: nowrap; }
  .foot-more summary::-webkit-details-marker { display: none; }
  .foot-more summary::after { content: "▾"; font-size: 10px; line-height: 1; margin-left: 3px; }
  .foot-more[open] summary::after { content: "▴"; }
  .foot-more .foot-more-list { display: block; padding-top: 4px; }
  @media (max-width: 340px) { .foot-links { font-size: 11.5px; } }
  .summary { background: var(--card); border-radius: var(--radius-card); padding: 16px 18px 17px; display: grid; gap: 8px; }
  .summary p { font-size: 13.5px; line-height: 1.65; color: var(--quiet); }
  .summary strong { color: var(--text); font-weight: 700; }
  .summary a { color: inherit; font-weight: 600; text-decoration: underline; text-underline-offset: 2px; }
  .qa { background: var(--card); border-radius: var(--radius-card); padding: 16px 18px 17px; display: grid; gap: 10px; }
  .qa h2 { font-size: 15px; font-weight: 800; line-height: 1.4; }
  .qa h3 { margin: 2px 0 0; font-size: 14px; font-weight: 700; line-height: 1.45; text-wrap: balance; }
  .qa p { margin-top: 4px; font-size: 13.5px; line-height: 1.65; color: var(--quiet); }
  .qa strong { color: var(--text); font-weight: 700; }
  .qa a { color: inherit; font-weight: 600; text-decoration: underline; text-underline-offset: 2px; }
  /* AEO 2줄 Q&A 요약 — 1페이지 상단·소개 바로 아래 컴팩트 박스 (giftcard·naverpay·no-login·survey) */
  .aeo-qa { background: var(--card); border-radius: var(--radius-card); padding: 12px 16px 13px; display: grid; gap: 4px; }
  .aeo-qa p { font-size: 13px; line-height: 1.55; color: var(--quiet); }
  .aeo-qa strong { color: var(--text); font-weight: 700; }
  .aeo-qa .aeo-q { color: var(--text); font-weight: 800; }
"""

# /guide/ 전용 문단 스타일 (질문형 H2·핵심 답변·FAQ)
GUIDE_EXTRA_CSS = """
  .stat-chips { display: flex; flex-wrap: wrap; gap: 6px; padding: 0 2px; }
  .stat-chips span { display: inline-flex; align-items: center; min-height: 32px; padding: 0 12px; border-radius: 999px; background: var(--card); color: var(--quiet); font-size: 12.5px; font-weight: 600; white-space: nowrap; }
  .stat-chips strong { margin-left: 4px; color: var(--text); font-weight: 800; }
  .prose { display: flex; flex-direction: column; gap: 14px; }
  .prose section { background: var(--card); border-radius: var(--radius-card); padding: 18px 20px 19px; }
  .prose h2 { font-size: 17.5px; font-weight: 800; line-height: 1.4; letter-spacing: -0.01em; text-wrap: balance; }
  .prose h3 { margin: 14px 0 0; font-size: 14.5px; font-weight: 700; line-height: 1.45; text-wrap: balance; }
  .prose p { margin: 9px 0 0; font-size: 14px; line-height: 1.7; color: var(--text); }
  .prose .answer { margin-top: 10px; padding: 11px 13px; border-radius: var(--radius-part); background: var(--fill); }
  .prose .tip { font-size: 13px; color: var(--quiet); }
  .prose a { color: inherit; font-weight: 600; text-decoration: underline; text-underline-offset: 2px; }
  .prose ol.points { margin: 10px 0 0; padding-left: 20px; display: grid; gap: 8px; }
  .prose ol.points li { font-size: 14px; line-height: 1.65; }
  .prose .faq p { margin-top: 4px; font-size: 13.5px; color: var(--quiet); }
  .prose .faq h3:first-child { margin-top: 10px; }
"""

SPRITE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true" style="position:absolute;width:0;height:0;overflow:hidden">
  <symbol id="glyph-gift" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="8" width="18" height="4" rx="1"/><path d="M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7"/><path d="M12 8v12"/><path d="M12 8c-1.8 0-3.5-1-3.5-2.5A1.5 1.5 0 0 1 12 4.5a1.5 1.5 0 0 1 3.5 1C15.5 7 13.8 8 12 8z"/></g></symbol>
  <symbol id="glyph-chevron-right" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M9 5l7 7-7 7"/></symbol>
  <symbol id="glyph-check" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M5 12.5l4.5 4.5L19 7.5"/></symbol>
  <symbol id="glyph-share" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/><path d="M8 7l4-4 4 4"/><path d="M5 12v7a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-7"/></g></symbol>
  <symbol id="glyph-bookmark" viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" d="M6 4h12v17l-6-4-6 4z"/></symbol>
  <symbol id="glyph-link" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.07 0l2.83-2.83a5 5 0 0 0-7.07-7.07L11 4.93"/><path d="M14 11a5 5 0 0 0-7.07 0L4.1 13.83a5 5 0 0 0 7.07 7.07L13 19.07"/></g></symbol>
  <symbol id="glyph-download" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11"/><path d="M7.5 11.5 12 16l4.5-4.5"/><path d="M5 19h14"/></g></symbol>
  <symbol id="glyph-plus-square" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="4"/><path d="M12 8.5v7"/><path d="M8.5 12h7"/></g></symbol>
  <symbol id="glyph-more" viewBox="0 0 24 24"><g fill="currentColor"><circle cx="12" cy="5.5" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="12" cy="18.5" r="1.7"/></g></symbol>
</svg>"""


def landing_url(page: dict) -> str:
    return SITE + page["path"]


def is_survey_event(ev: dict) -> bool:
    """제목·메모(설명)·혜택에 설문·만족도·투표·수요조사·의견수렴 키워드가 있는 설문형 공고."""
    blob = " ".join(str(ev.get(k) or "") for k in ("title", "note", "reward"))
    return any(kw in blob for kw in SURVEY_KEYWORDS)


# /giftcard/ 자동 필터 — 경품·제목에 기프티콘/상품권/금액권/교환권/쿠폰 계열이 걸린 진행 중 이벤트.
#   · coffee(커피·음료 기프티콘)·giftcard(모바일 상품권·편의점·외식 기프티콘)·point(네이버페이·포인트) 카테고리는 통째로 포함
#   · goods(경품·굿즈) 카테고리는 경품·제목에 쿠폰성 키워드나 브랜드가 있을 때만 포함한다
#     (실물 굿즈·제품만 있는 공고, 본문에 브랜드 이름만 스쳐 지나가는 공고는 제외 — 오분류 방지)
GIFTCARD_COUPON_KEYWORDS = ("기프티콘", "상품권", "금액권", "교환권", "기프트카드", "쿠폰", "식사권")
GIFTCARD_BRAND_KEYWORDS = (
    "배달의민족", "배민", "올리브영", "신세계", "편의점", "GS25", "스타벅스", "메가커피", "메가MGC",
    "투썸", "아메리카노", "네이버페이", "네이버 포인트", "해피콘", "다이소",
)
_GIFTCARD_CU_RE = re.compile(r"(?<![A-Za-z])CU(?![A-Za-z])")

# /naverpay/·/big/·/apptech/ 자동 필터 (2026-12-28 추가, 진행 중 이벤트 대상)
NAVERPAY_KEYWORDS_RE = re.compile(r"네이버페이|N페이|네이버\s*포인트|포인트\s*적립|페이\s*포인트")
BIG_HIGH_PROB_RE = re.compile(r"선착순|전원\s*증정|100%\s*당첨|모두\s*증정|100명|200명|300명|500명|1,000명|1000명")
APPTECH_KEYWORDS_RE = re.compile(r"무로그인|무인증|앱테크|출석|적립|포인트|설문|퀴즈")


def is_naverpay_event(ev: dict) -> bool:
    """제목·경품·주최·설명에 네이버페이·N페이·네이버 포인트·포인트 적립이 걸린 이벤트."""
    blob = " ".join(str(ev.get(k) or "") for k in ("title", "reward", "org", "note"))
    return bool(NAVERPAY_KEYWORDS_RE.search(blob))


def is_big_event(ev: dict) -> bool:
    """당첨 인원 100명 이상이거나 선착순·전원 증정·100% 당첨·100명+ 표기가 있는 대형·확실 이벤트."""
    if parse_winners(ev.get("winners")) >= 100:
        return True
    blob = " ".join(str(ev.get(k) or "") for k in ("title", "reward", "note", "winners"))
    return bool(BIG_HIGH_PROB_RE.search(blob))


def is_apptech_event(ev: dict) -> bool:
    """무로그인·무인증 참여거나 앱테크·출석·적립·포인트·설문·퀴즈 키워드가 있는 쌀먹 이벤트."""
    if str(ev.get("how") or "").strip() == "무로그인":
        return True
    blob = " ".join(str(ev.get(k) or "") for k in ("title", "reward", "note"))
    return bool(APPTECH_KEYWORDS_RE.search(blob))


def is_giftcard_event(ev: dict) -> bool:
    """상품권·기프티콘·금액권·교환권·쿠폰(커피·치킨 쿠폰, 네이버페이·포인트 포함) 경품 이벤트.

    goods 카테고리는 경품에 쿠폰성 키워드·브랜드가 있거나 제목에 쿠폰성 키워드가 있을 때만 포함한다.
    (매장 브랜드가 제목에만 스치거나 실물 굿즈만 있는 공고는 제외 — 예: 올리브영 앨범 댓글 이벤트)
    """
    if ev.get("category") in ("coffee", "giftcard", "point"):
        return True
    reward = str(ev.get("reward") or "")
    title = str(ev.get("title") or "")
    if any(kw in reward for kw in GIFTCARD_COUPON_KEYWORDS + GIFTCARD_BRAND_KEYWORDS):
        return True
    if any(kw in title for kw in GIFTCARD_COUPON_KEYWORDS):
        return True
    return bool(_GIFTCARD_CU_RE.search(reward))


def landing_dir(page: dict) -> str:
    """랜딩 페이지 저장 폴더(사이트 루트 기준). 중첩 경로(/month/2027-01/, /brand/*)는 dir 키를 쓴다."""
    return str(page.get("dir") or page["slug"])


# /brand/* · /month/2027-01/ · /public/ 자동 필터 (2026-12-28 추가, 진행 중 이벤트 대상)
STARBUCKS_KEYWORDS_RE = re.compile(r"스타벅스|스벅")
BAEMIN_KEYWORDS_RE = re.compile(r"배달의민족|배민")
OLIVEYOUNG_KEYWORDS_RE = re.compile(r"올리브영|올영")
CVS_KEYWORDS_RE = re.compile(r"편의점|GS25|세븐일레븐|이마트24|(?<![A-Za-z])CU(?![A-Za-z])")
MONTH_2027_01_START = "2027-01-01"

# /public/ 공공기관·지자체 필터 — 주최(org) 기관명 패턴 또는 공식 도메인(.go.kr·.gov.kr·.or.kr·.re.kr·.ac.kr·.seoul.kr) 링크.
#   · '한국투자'·'한국도미노' 같은 민간 기업, '트루베퍼니처'·'이사부크루즈'·'호주청정램' 같은 단어 일치 오분류는 제외 목록으로 거른다.
#   · 부·처·청 / 시·군·구 / 도는 기관명 끝에 붙을 때만 인정한다(부산·청년·부문 등 부분 일치 방지).
PUBLIC_ORG_KEYWORDS_RE = re.compile(
    r"(?:위원회|진흥원|공단|공사|연구원|재단|박물관|미술관|도서관|교육청|구청|시청|군청|도청|시의회|도의회"
    r"|광역시|특별시|특별자치|자치구|자치시|센터|협회|공립|국립|시립|도립|국가|정부|소통24"
    r"|기념관|보장원|개발원|관리원|평가원|공제회|의회|테크노파크|한국)"
)
PUBLIC_ORG_END_RE = re.compile(
    r"(?:부|처|청|[가-힣]{2,5}(?:시|군|구)|(?:경기|강원|충북|충남|전북|전남|경북|경남|제주)(?:특별자치)?도)$"
)
PUBLIC_ORG_EXCLUDE_RE = re.compile(
    r"한국투자|한국도미노|한국코카콜라|사회적가치연구원|트루베퍼니처|이사부크루즈|호주청정램|경남청년|삼성물산"
    r"|CONEX|한국국제건설기계전|좋은삼선병원|한국체육산업개발"
)
PUBLIC_URL_DOMAIN_SUFFIXES = (".go.kr", ".gov.kr", ".or.kr", ".re.kr", ".ac.kr", ".seoul.kr")
PUBLIC_TITLE_KEYWORDS_RE = re.compile(r"공공기관|지자체|지방자치단체")


def _public_host(ev: dict) -> str:
    try:
        return (urlparse(str(ev.get("url") or "")).hostname or "").lower()
    except ValueError:
        return ""


def is_public_event(ev: dict) -> bool:
    """주최(org)·제목·공식 링크 도메인으로 판별한 공공기관·지자체 이벤트."""
    org = str(ev.get("org") or "").strip()
    if PUBLIC_ORG_EXCLUDE_RE.search(org):
        return False
    if PUBLIC_TITLE_KEYWORDS_RE.search(str(ev.get("title") or "")):
        return True
    core = re.sub(r"\([^)]*\)", "", org).strip()
    if PUBLIC_ORG_KEYWORDS_RE.search(org) or PUBLIC_ORG_END_RE.search(core):
        return True
    if _public_host(ev).endswith(PUBLIC_URL_DOMAIN_SUFFIXES):
        if "병원" in org:  # .or.kr 사립병원은 공공기관에서 제외
            return False
        return True
    return False


# ── /sns/ 추천순 정렬 (2027-01-03 원민호님 지시) ─────────────────────────────
# "sns의 경우, 공공기관이나 대기업 등의 신뢰할 수 있는 곳 먼저 하고" + "그 다음에 나머지 정렬해 날짜순으로"
#   추천순(기본) = 공식(pinned) → 신뢰 등급 ASC(0 공공기관·대기업 → 1 중견 브랜드·출판·언론 → 2 그 외)
#                → 마감 날짜순(dl ASC) → 당첨 많은 순(-win) → id
#   페이지의 [추천순 | 마감순 | 당첨 많은 순] 토글 JS도 같은 키를 쓴다(추천순은 SSR 순서 그대로 복원).
SNS_TIER0_BRAND_RE = re.compile(
    r"(?<![A-Za-z])(?:LG유플러스|LG생활건강|LG전자|SK텔레콤|KT|CJ제일제당|CJ|GS25|GS더프레시|GS건설|KB국민은행|KB국민카드|KB금융그룹|KB손해보험|KB부동산|KB차차차|NH농협은행|NH농협카드|NH농협생명|NH농협손해보험|NH농협상호금융|NH|IBK기업은행|IBK|BBQ|BHC|KFC|SPC|BOSE|TCL|LS ELECTRIC|LS일렉트릭|HD현대중공업|HD현대|iM금융그룹|iM금융|iM캐피탈|iM뱅크|DB손해보험|G마켓|SSG닷컴|11번가|CU편의점택배)(?![A-Za-z])"
    r"|(?<![A-Za-z])CU(?![A-Za-z])"
    r"|삼성(?:전자|SDS|물산|바이오로직스|웰스토리|화재|생명|카드|증권|중공업|E&A|SDI|디스플레이|서울병원)"
    r"|현대(?:자동차|글로비스|건설|해상|카드|제철|백화점|홈쇼핑|모터|엘리베이터)"
    r"|기아(?:자동차)?|롯데(?:그룹|웰푸드|제과|칠성|면세점|월드|건설|카드|손해보험|캐슬|백화점|마트|하이마트|리아|홈쇼핑|물산)"
    r"|신세계(?:면세점|그룹|쇼핑|스퀘어|건설|인터내셔널|센트럴|팩토리|스타필드)?|이마트24|이마트|스타필드|포스코(?:DX|건설|제철|인터내셔널|픽셀리움)?|한화(?:솔루션|화재|생명|손해보험|웨더피아|워터피아|갤러리아|건설|에어로스페이스|시스템)?|두산(?:건설|에너빌리티|로보틱스)|효성|코오롱|아모레퍼시픽|아모레"
    r"|네이버|카카오(?:뱅크|페이|톡|이모티콘|모빌리티|엔터테인먼트)?|쿠팡(?:이츠)?|배달의민족|배민(?:아카데미)?|우아한형제들|당근마켓|(?<![가-힣A-Za-z])토스(?:뱅크|증권|페이|모바일|인슈어런스|쇼핑|플레이스)?|넥슨|엔씨소프트|넷마블|크래프톤|스마일게이트|하이브"
    r"|신한(?:은행|카드|금융그룹|투자증권|증권|생명|자산운용|저축은행)|하나(?:은행|카드|금융그룹|머니|생명|손해보험|증권|자산운용|캐피탈)|우리(?:은행|카드|금융그룹|자산운용|투자증권|생명|종합금융|금융|캐피탈)|농협(?:은행|카드|생명|손해보험|상호금융|양곡|자산관리|경제지주)?|국민은행|기업은행|SC제일은행|씨티은행|카카오뱅크|케이뱅크|토스뱅크|한국은행|수협(?:중앙회|은행|보험)?|Sh수협|JB금융|미래에셋(?:증권|자산운용|생명|스마트머니)?|교보생명|교보증권|메리츠(?:화재|증권|금융)|삼성생명|한화생명|한화손해보험|현대해상|현대카드|롯데카드|우리카드|신한카드|KB카드|ABL생명|AIA생명|메트라이프생명|라이나생명|캐롯손해보험|흥국(?:화재|생명)|우리금융|우리자산운용|예금보험공사"
    r"|스타벅스|스벅|투썸|메가MGC커피|메가MGC|메가커피|메가엠지씨|이디야|컴포즈커피|컴포즈|빽다방|매머드커피|탐앤탐스|할리스|파스쿠찌|엔제리너스|던킨도너츠|던킨|배스킨라빈스|베스킨라빈스|교촌|도미노피자|도미노|파파존스|피자헛|맘스터치|롯데리아|버거킹|맥도날드|써브웨이|샐러디|한솥|이삭토스트|파리바게뜨|뚜레쥬르|올리브영|다이소|무신사(?: 스탠다드)?|29CM|세븐일레븐|노브랜드(?: 버거)?|알라딘|교보문고|영풍문고|예스24|컬쳐랜드|해피포인트|신라면세점|신세계면세점|롯데면세점|인천공항면세점|유니클로|노스페이스(?: 코리아| 에디션)?|내셔널지오그래픽(?: 매거진)?|아디다스|나이키|뉴발란스"
    r"|코웨이|세라젬|다이슨|로보락|샤오미|애플|파나소닉|필립스|하이얼|위닉스|시디즈|한성컴퓨터|고려아연|한일시멘트|계룡건설|대우건설|DL이앤씨|KCC글라스|글라스락|모나미|모닝글로리|아트박스"
    r"|농심|오뚜기|제일제당|동서식품|맥심(?:플랜트)?|카누|빙그레|매일유업|서울우유|남양유업|남양|풀무원(?:요거트|매거진)?|동원몰|동원|오리온|해태제과|삼립|한국야쿠르트|hy 한국야쿠르트|정식품|베지밀|웅진식품|하이트진로음료|하이트진로|광동제약|동아제약|종근당(?:건강)?|유한킴벌리|유한양행|녹십자|한미약품|대웅제약|애경|하기스|크리넥스"
    r"|대한항공|아시아나|진에어|제주항공|티웨이|에어부산|에어서울|이스타항공|에바항공|중화항공|필리핀항공|코레일|한국철도공사|공항철도|롯데월드|에버랜드|하이원(?:리조트)?|신라호텔|호텔신라|조선호텔(?:앤리조트)?|워커힐|파르나스|LG유플러스"
    r"|BMW ?코리아|BMW|벤츠|메르세데스|아우디|포르쉐|볼보|테슬라|토요타|혼다|제네시스|쉐보레|르노코리아|KG모빌리티|SHINSEGAE|신세계|대상그룹|청정원|종가집|삼천리|상하목장|불스원|샥즈|센트룸|비상교육|모던하우스|선박해양플랜트연구소|부산공유대학"
)
SNS_TIER0_PUBLIC_EXTRA_RE = re.compile(
    r"대학교|대학교병원|대학병원|과학관|경찰청|경찰|소방청|소방|법원|국회|검찰|병무청|관세청|조달청|기상청|산림청|해양경찰"
    r"|한국은행|예금보험공사|코레일|공항철도|도시공사|도시개발공사|주택공사|농어촌공사|수자원공사|전력공사|가스공사|의료원"
)
# is_public_event()의 약한 끝글자 규칙(부·처·청·시·군·구)에 걸린 개인·소상공인 이름 — /sns/ 추천 등급에서는 공공기관으로 보지 않는다.
SNS_TIER0_NOT_PUBLIC_RE = re.compile(r"쌈박한농부|앤루시|베리네이처|통영올거제|스타크루즈|미국피칸협회")
SNS_TIER1_RE = re.compile(
    r"\(주\)|㈜|주식회사|Co\.?,?\s*Ltd|Inc\.?|Corp\.?|official|공식"
    r"|언론|뉴스|일보|신문|방송|미디어|매거진|출판|북스|문학|잡지|TV|EBS|SBS|KBS|MBC|JTBC|ENA|채널"
    r"|GQ|VOGUE|엘르|코스모폴리탄|하퍼스바자|얼루어|아레나|에스콰이어|포브스|포춘|이코노미스트|한경|매경|조선일보|중앙일보|동아일보|한겨레|경향신문|서울신문|국민일보|세계일보|문화일보|한국일보|파이낸셜뉴스|머니투데이|이데일리|아시아경제|헤럴드|뉴시스|연합뉴스|뉴스1|TV조선|채널A|MBN|tvN"
    r"|스튜디오|엔터테인먼트|엔터|레코드|뮤직"
)


def sns_trust_tier(ev: dict) -> int:
    """SNS 추천순 신뢰 등급 — 0 공공기관·대기업·금융·통신·대형 프랜차이즈, 1 중견 브랜드·출판·언론, 2 그 외."""
    org = str(ev.get("org") or "")
    if SNS_TIER0_NOT_PUBLIC_RE.search(org):
        return 2
    if (is_public_event(ev) or SNS_TIER0_PUBLIC_EXTRA_RE.search(org)) and not is_sns_private_excluded(ev):
        return 0
    if SNS_TIER0_BRAND_RE.search(org):
        return 0
    if SNS_TIER1_RE.search(org):
        return 1
    return 2


def is_sns_private_excluded(ev: dict) -> bool:
    """공공기관 키워드에 스친 민간 브랜드(예: 한국투자증권류 오분류) — is_public_event와 같은 제외 목록을 재사용한다."""
    return bool(PUBLIC_ORG_EXCLUDE_RE.search(str(ev.get("org") or "")))


def sns_recommend_order(pairs):
    """/sns/ 추천순: 공식(pinned) → 신뢰 등급 ASC → 마감 날짜순 → 당첨 많은 순 → id."""
    def _key(pair):
        ev, dl = pair
        if ev.get("pinned") is True:
            return (0, 0, dl, 0, _pair_id(pair))
        return (1, sns_trust_tier(ev), dl, -parse_winners(ev.get("winners")), _pair_id(pair))

    ordered = sorted(pairs, key=_key)
    assert [_key(p) for p in ordered] == sorted(_key(p) for p in ordered), "/sns/ 추천순 정렬 키가 순서와 다릅니다"
    return ordered


def _brand_blob(ev: dict) -> str:
    return str(ev.get("title") or "") + " " + str(ev.get("reward") or "")


def landing_filter(slug: str, ev: dict, dl: datetime, today: date) -> bool:
    """랜딩 페이지별 조건 필터 (진행 중 이벤트 ongoing을 대상으로)."""
    if slug == "coffee":
        return ev.get("category") == "coffee"
    if slug == "giftcard":
        return is_giftcard_event(ev)
    if slug == "voucher":
        return ev.get("category") in ("giftcard", "point")
    if slug == "deadline":
        return days_until(dl.date(), today) <= 3
    if slug == "no-login":
        return str(ev.get("how") or "").strip() == "무로그인"
    if slug == "survey":
        # 공공기관·지자체 설문형 공고 중 로그인·인증 없이 참여할 수 있는 것만 모은다.
        return is_survey_event(ev) and str(ev.get("how") or "").strip() == "무로그인"
    if slug == "big":
        # 당첨 인원 100명 이상 또는 선착순·전원 증정·100% 당첨 등 확률 높은 대형 이벤트 (2026-12-28 기준)
        return is_big_event(ev)
    if slug == "sns":
        # 참여 방식이 무로그인이 아닌 공고 (SNS·앱·로그인·본인인증 등)
        return str(ev.get("how") or "").strip() != "무로그인"
    if slug == "naverpay":
        return is_naverpay_event(ev)
    if slug == "apptech":
        return is_apptech_event(ev)
    if slug == "month-2027-01":
        # 2027년 1월 이후 마감 진행 중 이벤트 — 1월 1일 이전 색인 선점용
        return str(ev.get("deadline") or "") >= MONTH_2027_01_START
    if slug == "brand-starbucks":
        return bool(STARBUCKS_KEYWORDS_RE.search(_brand_blob(ev)))
    if slug == "brand-baemin":
        return bool(BAEMIN_KEYWORDS_RE.search(_brand_blob(ev)))
    if slug == "brand-oliveyoung":
        return bool(OLIVEYOUNG_KEYWORDS_RE.search(_brand_blob(ev)))
    if slug == "brand-cvs":
        return bool(CVS_KEYWORDS_RE.search(_brand_blob(ev)))
    if slug == "public":
        return is_public_event(ev)
    return False


def landing_counts(ongoing, today: date) -> dict[str, int]:
    return {
        page["slug"]: sum(1 for ev, dl in ongoing if landing_filter(page["slug"], ev, dl, today))
        for page in LANDING_PAGES
    }


def build_landing_breadcrumb_obj(page: dict, pageno: int = 1, total_pages: int = 1) -> dict:
    url = landing_page_url(page, pageno)
    elems = [
        {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
        {"@type": "ListItem", "position": 2, "name": page["crumb"], "item": landing_url(page)},
    ]
    if pageno > 1:
        elems.append({"@type": "ListItem", "position": 3, "name": f"{pageno}페이지", "item": url})
    return {
        "@type": "BreadcrumbList",
        "@id": url + "#breadcrumb",
        "itemListElement": elems,
    }


def build_landing_itemlist_obj(page: dict, items, today: date, pageno: int = 1, total_pages: int = 1, total_count: int | None = None) -> dict:
    url = landing_page_url(page, pageno)
    total = total_count if total_count is not None else len(items)
    elems = []
    for pos, (ev, dl) in enumerate(items, 1):
        desc_parts = [ev.get("org"), ev.get("reward"), "마감 " + fmt_short_date(ev.get("deadline"), today), ev.get("how")]
        elems.append(itemlist_elem(ev, pos, desc_parts))
    # 2027-01-02: /giftcard/ ItemList는 진행 중 상위 최대 20건(마감 임박순)의 실측 값만 싣는다.
    if page.get("slug") == "giftcard" and len(elems) > 20:
        elems = elems[:20]
    order_desc = "추천순(공공기관·대기업 우선 · 마감 날짜순)" if page.get("slug") == "sns" else "마감 임박순"
    if total_pages > 1:
        start = (pageno - 1) * LIST_PAGE_SIZE + 1
        list_desc = f"{page['h1']} — {today.isoformat()} 기준 진행 중 {total}건 중 {pageno}페이지 ({start}–{start + len(elems) - 1}번째, {order_desc})"
        list_name = f"{page['h1']} — {pageno}페이지"
    else:
        list_desc = f"{page['h1']} — {today.isoformat()} 기준 진행 중 {len(elems)}건 ({order_desc})"
        list_name = page["h1"]
    return {
        "@type": "ItemList",
        "@id": url + "#itemlist",
        "name": list_name,
        "description": list_desc,
        "numberOfItems": len(elems),
        "itemListOrder": "https://schema.org/ItemListOrderAscending",
        "itemListElement": elems,
    }


def landing_faq_items(page: dict, items, counts: dict[str, int], stats: dict, today: date) -> list[tuple[str, str]] | None:
    """/big/·/sns/ 자주 묻는 질문 2문항 — 화면 표시 HTML과 FAQPage JSON-LD가 같은 문장을 쓴다."""
    kind = page.get("faq")
    if not kind:
        return None
    n = len(items)
    label = f"{today.month}월 {today.day}일"
    today_close = sum(1 for ev, dl in items if days_until(dl.date(), today) <= 0)
    soon = sum(1 for ev, dl in items if days_until(dl.date(), today) <= 3)

    if kind == "giftcard":
        # 2027-01-02: 실제 화면 FAQ와 FAQPage JSON-LD가 같은 질문·답변을 쓰도록 화면에도 표시한다.
        cats = Counter(ev.get("category") for ev, _ in items)
        nologin = sum(1 for ev, _ in items if str(ev.get("how") or "").strip() == "무로그인")
        return [
            (
                "기프티콘 이벤트는 지금 몇 건인가요?",
                f"{label} 기준 진행 중인 기프티콘 이벤트는 <strong>{n}건</strong>입니다. "
                f"이 중 오늘 마감 {today_close}건, 3일 내 마감 {soon}건이며 마감 임박순으로 확인할 수 있습니다.",
            ),
            (
                "기프티콘 이벤트는 어떤 상품권·쿠폰을 주나요?",
                f"기프티콘 이벤트 {n}건 중 커피·음료 쿠폰 {cats.get('coffee', 0)}건, "
                f"모바일 상품권·금액권·교환권 {cats.get('giftcard', 0)}건, 네이버페이·포인트 {cats.get('point', 0)}건, "
                f"기프티콘이 포함된 경품·굿즈 {cats.get('goods', 0)}건입니다. 이 중 {nologin}건은 로그인·본인인증 없이 바로 참여하는 무로그인 공고입니다.",
            ),
            (
                "기프티콘 이벤트는 어떻게 참여하나요?",
                "각 카드의 '바로 참여하기'를 누르면 주최 측 공식 페이지로 이동합니다. "
                "피넛Pick은 공식 원문 링크만 안내하고 응모·당첨 발표·경품 발송은 주최 기관이 진행합니다. "
                '<a href="/coffee/">커피·음료 기프티콘 이벤트</a>와 <a href="/naverpay/">네이버페이 이벤트</a>에서도 나눠 볼 수 있습니다.',
            ),
        ]

    if kind == "big":
        nologin = sum(1 for ev, _ in items if str(ev.get("how") or "").strip() == "무로그인")
        other = n - nologin
        other_text = (
            f"나머지 {other}건은 SNS·앱·로그인·본인인증 등으로 참여하며, "
            '<a href="/sns/">SNS·앱·로그인 이벤트</a>'
            f"({counts['sns']}건)에서 한꺼번에 볼 수 있습니다."
            if other
            else "지금은 모두 무로그인으로 바로 참여할 수 있습니다."
        )
        return [
            (
                "선착순·100명+ 대형 기프티콘 이벤트는 어떻게 찾나요?",
                "피넛Pick의 <a href=\"/big/\">선착순·100명+ 이벤트 페이지</a>에는 진행 중인 이벤트 중 "
                "당첨 인원이 100명 이상이거나 선착순·전원 증정·100% 당첨 공고만 모아 두었습니다. "
                f"{label} 기준 <strong>{n}건</strong>이며, 이 중 오늘 마감 {today_close}건·3일 내 마감 {soon}건을 "
                "마감 임박순으로 볼 수 있습니다. 실제 응모자 수는 공개되지 않는 경우가 많으니, "
                "카드의 '당첨 ○○명' 표기와 마감일을 함께 확인하세요.",
            ),
            (
                "선착순·100명+ 이벤트는 로그인 없이도 참여할 수 있나요?",
                f"네. 선착순·100명+ 이벤트 {n}건 중 <strong>{nologin}건</strong>이 로그인·본인인증 없이 "
                f"바로 참여하는 무로그인 공고입니다. {other_text} "
                '<a href="/no-login/">무로그인 이벤트 모음</a>'
                f"({counts['no-login']}건)에서 무로그인 공고만 따로 모아 볼 수도 있습니다.",
            ),
        ]

    if kind == "sns":
        how_counts = Counter(str(ev.get("how") or "").strip() or "미표기" for ev, _ in items)
        how_line = " · ".join(f"{k} {v}건" for k, v in how_counts.most_common())
        sns_count = how_counts.get("SNS", 0)
        lead = (
            f"이 중 SNS 방식(인스타그램 팔로우·좋아요·댓글·태그 등)이 <strong>{sns_count}건</strong>으로 가장 많고, "
            if sns_count
            else ""
        )
        return [
            (
                "SNS로 참여하는 기프티콘 이벤트는 어떻게 응모하나요?",
                '<a href="/sns/">SNS·앱·로그인 이벤트 페이지</a>에는 참여 방식이 무로그인이 아닌 진행 중 공고 '
                f"<strong>{n}건</strong>이 모여 있습니다. {lead}참여 방식별로는 {how_line}입니다. "
                "카드의 '바로 참여하기'를 누르면 각 공고의 원 게시처로 이동하니, 안내된 팔로우·좋아요·댓글 조건을 "
                "확인한 뒤 참여하세요.",
            ),
            (
                "로그인 없이 바로 참여하는 무로그인 이벤트는 어디서 보나요?",
                "로그인·본인인증 없이 참여하는 공고는 <a href=\"/no-login/\">무로그인 이벤트 모음</a>에 "
                f"<strong>{counts['no-login']}건</strong>이 따로 모여 있습니다. 전체 진행 중 이벤트 {stats['active']}건 중 "
                f"{n}건이 SNS·앱·로그인 방식이며, 마감이 가까운 공고는 "
                '<a href="/deadline/">오늘·3일 내 마감 이벤트</a>'
                f"({counts['deadline']}건)에서 먼저 확인할 수 있습니다.",
            ),
        ]

    return None


def landing_jsonld_only_faq_items(page: dict, items, counts: dict[str, int], stats: dict, today: date) -> list[tuple[str, str]] | None:
    """/survey/·/no-login/·/coffee/·/voucher/·/deadline/ FAQPage JSON-LD 전용 3문항. 실데이터 건수·안내 기반.

    화면에는 표시하지 않고 JSON-LD에만 넣는다(기존 화면 UI 유지).
    """
    slug = page["slug"]
    if slug not in LANDING_JSONLD_FAQ_SLUGS:
        return None
    n = len(items)
    label = f"{today.month}월 {today.day}일"
    today_close = sum(1 for ev, dl in items if days_until(dl.date(), today) <= 0)
    soon = sum(1 for ev, dl in items if days_until(dl.date(), today) <= 3)
    nologin = sum(1 for ev, _ in items if str(ev.get("how") or "").strip() == "무로그인")
    cats = Counter(ev.get("category") for ev, _ in items)
    active = max(1, int(stats.get("active") or 0))

    if slug == "coffee":
        return [
            (
                "오늘의 커피·음료 무료 기프티콘 이벤트는 몇 건인가요?",
                f"{label} 기준 진행 중인 커피·음료 무료 기프티콘 이벤트는 {n}건입니다. "
                f"이 중 오늘 마감 {today_close}건, 3일 내 마감 {soon}건이며 마감 임박순으로 확인할 수 있습니다.",
            ),
            (
                "커피 기프티콘은 로그인 없이 바로 참여할 수 있나요?",
                f"커피·음료 이벤트 {n}건 중 {nologin}건이 로그인·본인인증 없이 바로 참여하는 무로그인 공고입니다. "
                f"전체 무로그인 이벤트 {counts['no-login']}건은 무로그인 이벤트 모음 페이지에서 따로 볼 수 있습니다.",
            ),
            (
                "커피 쿠폰 이벤트는 어떻게 참여하나요?",
                "각 이벤트의 '바로 참여하기'를 누르면 주최 측 공식 페이지로 이동합니다. "
                "피넛Pick은 공식 원문 링크만 안내하고 응모는 주최 기관의 공식 페이지에서 이루어지며, "
                "당첨 발표는 각 공고의 발표일을 확인하세요.",
            ),
        ]

    if slug == "giftcard":
        return [
            (
                "상품권·기프티콘 이벤트는 몇 건인가요?",
                f"{label} 기준 진행 중인 상품권·기프티콘 이벤트는 {n}건입니다. "
                f"이 중 오늘 마감 {today_close}건, 3일 내 마감 {soon}건이며 마감 임박순으로 확인할 수 있습니다.",
            ),
            (
                "어떤 상품권·기프티콘을 받을 수 있나요?",
                f"상품권·기프티콘 이벤트 {n}건 중 커피·음료 쿠폰 {cats.get('coffee', 0)}건, "
                f"모바일 상품권·금액권·교환권 {cats.get('giftcard', 0)}건, 네이버페이·포인트 {cats.get('point', 0)}건, "
                f"기프티콘이 포함된 경품·굿즈 {cats.get('goods', 0)}건입니다. "
                f"이 중 {nologin}건은 로그인·본인인증 없이 바로 참여하는 무로그인 공고입니다.",
            ),
            (
                "상품권·기프티콘 이벤트는 어떻게 참여하나요?",
                "각 카드의 '바로 참여하기'를 누르면 주최 측 공식 페이지로 이동합니다. "
                "피넛Pick은 공식 원문 링크만 안내하고 응모·당첨 발표·경품 발송은 주최 기관이 진행합니다. "
                "커피 쿠폰은 커피·음료 페이지, 상품권·포인트는 상품권·포인트 페이지에서도 나눠 볼 수 있습니다.",
            ),
        ]

    if slug == "naverpay":
        return [
            (
                "네이버페이 이벤트는 몇 건인가요?",
                f"{label} 기준 진행 중인 네이버페이·포인트 이벤트는 {n}건입니다. "
                f"이 중 오늘 마감 {today_close}건, 3일 내 마감 {soon}건이며 마감 임박순으로 확인할 수 있습니다.",
            ),
            (
                "네이버페이를 주는 이벤트는 어떻게 참여하나요?",
                "각 카드의 '바로 참여하기'를 눌러 주최 기관의 공식 페이지에서 설문·퀴즈·댓글 참여를 마치면 됩니다. "
                "피넛Pick은 공식 원문 링크만 안내하고 응모·당첨 발표·포인트 지급은 주최 기관이 진행합니다.",
            ),
            (
                "무로그인으로 참여하는 네이버페이 이벤트는 몇 건인가요?",
                f"네이버페이 이벤트 {n}건 중 {nologin}건이 로그인·본인인증 없이 바로 참여하는 무로그인 공고입니다. "
                f"전체 무로그인 이벤트 {counts['no-login']}건은 무로그인 이벤트 모음 페이지에서 따로 볼 수 있습니다.",
            ),
        ]

    if slug == "apptech":
        return [
            (
                "앱테크·쌀먹 이벤트는 몇 건인가요?",
                f"{label} 기준 진행 중인 앱테크·쌀먹 무료 이벤트는 {n}건입니다. "
                f"이 중 오늘 마감 {today_close}건, 3일 내 마감 {soon}건이며 마감 임박순으로 확인할 수 있습니다.",
            ),
            (
                "무로그인·무인증 이벤트는 어떻게 참여하나요?",
                f"앱테크·쌀먹 이벤트 {n}건 중 {nologin}건이 로그인·본인인증 없이 바로 참여하는 무로그인 공고입니다. "
                "각 카드의 '바로 참여하기'를 누르면 주최 기관의 공식 페이지로 이동하며, 참여 방식은 카드의 배지로 확인할 수 있습니다.",
            ),
            (
                "앱테크·쌀먹 이벤트는 어떤 종류가 있나요?",
                f"설문·퀴즈·출석·적립·포인트 등 참여 방식이 다양하며, 커피·음료 {cats.get('coffee', 0)}건, "
                f"상품권 {cats.get('giftcard', 0)}건, 경품·굿즈 {cats.get('goods', 0)}건, 포인트 {cats.get('point', 0)}건이 있습니다. "
                "하루 두 차례 새 공고를 검증해 반영합니다.",
            ),
        ]

    if slug in ("brand-starbucks", "brand-baemin", "brand-oliveyoung", "brand-cvs"):
        brand_label = {
            "brand-starbucks": "스타벅스",
            "brand-baemin": "배달의민족",
            "brand-oliveyoung": "올리브영",
            "brand-cvs": "편의점",
        }[slug]
        prize_word = "기프티콘·상품권" if slug != "brand-cvs" else "기프티콘·상품권"
        return [
            (
                f"{brand_label} {prize_word} 이벤트는 몇 건인가요?",
                f"{label} 기준 진행 중인 {brand_label} {prize_word} 이벤트는 {n}건입니다. "
                f"이 중 오늘 마감 {today_close}건, 3일 내 마감 {soon}건이며 마감 임박순으로 확인할 수 있습니다.",
            ),
            (
                f"{brand_label} 이벤트는 어떻게 참여하나요?",
                "각 카드의 '바로 참여하기'를 누르면 주최 측 공식 페이지로 이동합니다. "
                "피넛Pick은 공식 원문 링크만 안내하고 응모·당첨 발표·경품 발송은 주최 기관이 진행합니다. "
                f"제목이나 경품에 {brand_label}가 포함된 진행 중 공고만 모아 두었으니 카드의 참여 방법 배지를 확인하세요.",
            ),
            (
                f"{brand_label} 이벤트 중 로그인 없이 참여할 수 있는 건은 몇 건인가요?",
                f"{brand_label} 이벤트 {n}건 중 {nologin}건이 로그인·본인인증 없이 바로 참여하는 무로그인 공고입니다. "
                f"전체 무로그인 이벤트 {counts['no-login']}건은 무로그인 이벤트 모음 페이지에서 따로 볼 수 있습니다.",
            ),
        ]

    if slug == "month-2027-01":
        jan = sum(1 for ev, _ in items if str(ev.get("deadline") or "").startswith("2027-01"))
        month_survey = sum(1 for ev, _ in items if is_survey_event(ev))
        return [
            (
                "2027년 1월 기프티콘·설문·무료 이벤트는 몇 건인가요?",
                f"{label} 기준 2027년 1월 이후에 마감하는 진행 중 이벤트는 {n}건입니다. "
                f"이 중 2027년 1월 안에 마감하는 공고가 {jan}건, 설문 이벤트가 {month_survey}건이며, 마감 임박순으로 확인할 수 있습니다.",
            ),
            (
                "2027년 1월 이벤트는 지금 미리 참여할 수 있나요?",
                "네. 지금 진행 중이어서 바로 참여할 수 있고, 마감일이 2027년 1월 이후로 남아 있어 새해에도 참여 기회가 있습니다. "
                "마감 직전에 몰리지 않도록 미리 참여해 두면 편리합니다.",
            ),
            (
                "2027년 1월 마감 이벤트는 어떤 경품이 많나요?",
                f"커피·음료 {cats.get('coffee', 0)}건, 상품권 {cats.get('giftcard', 0)}건, 포인트 {cats.get('point', 0)}건, "
                f"경품·굿즈 {cats.get('goods', 0)}건이 있으며 이 중 {nologin}건이 무로그인으로 바로 참여할 수 있습니다.",
            ),
        ]

    if slug == "public":
        gov_domain = sum(
            1 for ev, _ in items
            if _public_host(ev).endswith((".go.kr", ".gov.kr", ".re.kr"))
        )
        return [
            (
                "공공기관·지자체 기프티콘 이벤트는 몇 건인가요?",
                f"{label} 기준 진행 중인 공공기관·지자체 기프티콘 이벤트는 {n}건입니다. "
                f"이 중 오늘 마감 {today_close}건, 3일 내 마감 {soon}건이며 마감 임박순으로 확인할 수 있습니다.",
            ),
            (
                "공공기관 이벤트는 어떻게 참여하나요?",
                "각 카드의 '바로 참여하기'를 눌러 공공기관·지자체의 공식 페이지나 설문 폼에서 참여하면 됩니다. "
                "피넛Pick은 공식 원문 링크만 안내하며 응모·당첨 발표·경품 발송은 해당 기관이 진행합니다.",
            ),
            (
                "공공기관·지자체 이벤트의 특징은 무엇인가요?",
                "정부 부처·지자체·공공기관이 무료로 운영하는 공고로, 응모·추첨·당첨자 발표를 공식 채널에 투명하게 공개하는 경우가 많습니다. "
                f"공공기관 이벤트 {n}건 중 {nologin}건이 로그인·본인인증 없이 참여하는 무로그인 공고이고, "
                f"이 중 {gov_domain}건은 .go.kr·.gov.kr·.re.kr 공식 도메인에서 진행됩니다. "
                f"공공기관 설문만 따로 모은 설문 이벤트 페이지({counts['survey']}건)도 함께 확인하세요.",
            ),
        ]

    if slug == "voucher":
        giftcard = int(stats["cats"].get("giftcard", 0))
        point = int(stats["cats"].get("point", 0))
        item_point = cats.get("point", 0)
        return [
            (
                "오늘의 상품권·포인트 이벤트는 몇 건인가요?",
                f"{label} 기준 진행 중인 상품권·포인트·네이버페이 이벤트는 {n}건입니다"
                f"(상품권 {giftcard}건 · 포인트 {point}건). 이 중 오늘 마감 {today_close}건, 3일 내 마감 {soon}건입니다.",
            ),
            (
                "네이버페이·포인트 적립 이벤트는 어떻게 참여하나요?",
                f"포인트 적립 이벤트 {item_point}건은 각 카드의 '바로 참여하기'를 눌러 공식 페이지에서 참여합니다. "
                "로그인·본인인증이 필요한 공고는 참여 방식 배지에 표시되며, "
                f"로그인 없이 바로 참여하는 무로그인 이벤트는 {counts['no-login']}건입니다.",
            ),
            (
                "상품권 이벤트 중 마감이 임박한 건은 몇 건인가요?",
                f"상품권·포인트 이벤트 {n}건 중 오늘 마감이 {today_close}건, 3일 내 마감이 {soon}건입니다. "
                f"마감 임박 이벤트 모음 페이지({counts['deadline']}건)에서 3일 안에 끝나는 공고만 따로 볼 수 있습니다.",
            ),
        ]

    if slug == "deadline":
        return [
            (
                "오늘·3일 내 마감하는 기프티콘 이벤트는 몇 건인가요?",
                f"{label} 기준 오늘·3일 안에 마감하는 기프티콘 이벤트는 {n}건입니다. "
                f"이 중 오늘 마감은 {today_close}건이며, 마감 시각이 지나면 목록에서 자동으로 빠집니다.",
            ),
            (
                "마감이 지난 이벤트도 볼 수 있나요?",
                "마감된 이벤트는 마감 아카이브에서 최근 30일 안에 마감된 공고의 발표일과 당첨 인원을 확인할 수 있습니다. "
                f"최근 7일 안에 마감된 이벤트는 {stats['closed7']}건입니다.",
            ),
            (
                "마감 직전 이벤트를 놓치지 않으려면 어떻게 확인하나요?",
                f"마감 캘린더에서 날짜별 마감 일정을 볼 수 있고, 전체 진행 중 이벤트 {stats['active']}건 중 "
                f"3일 내 마감은 {stats['soon']}건입니다. 오늘 마감하는 공고는 목록 맨 위에 D-DAY 배지로 표시됩니다.",
            ),
        ]

    if slug == "no-login":
        pct = round(n * 100 / active)
        return [
            (
                "로그인 없이 참여할 수 있는 기프티콘 이벤트는 몇 건인가요?",
                f"{label} 기준 로그인·본인인증 없이 바로 참여하는 무로그인 기프티콘 이벤트는 {n}건입니다. "
                f"전체 진행 중 이벤트 {stats['active']}건 중 약 {pct}%가 무로그인 공고입니다.",
            ),
            (
                "무로그인 이벤트는 정말 로그인·본인인증이 필요 없나요?",
                "참여 방식이 '무로그인'으로 분류된 공고만 모았습니다. 다만 주최 측 사정으로 참여 방식이 바뀔 수 있으니 "
                "참여 전 공식 원문의 안내를 확인하세요. 로그인이 필요한 공고는 SNS·앱·로그인 이벤트 페이지에서 볼 수 있습니다.",
            ),
            (
                "무로그인 이벤트는 어떤 종류가 있나요?",
                f"커피·음료 {cats.get('coffee', 0)}건, 상품권 {cats.get('giftcard', 0)}건, "
                f"경품·굿즈 {cats.get('goods', 0)}건, 포인트 {cats.get('point', 0)}건이 있습니다. "
                "설문·퀴즈·만족도 조사로 참여하는 공고도 이 목록에 포함됩니다.",
            ),
        ]

    # survey
    high = sum(1 for ev, _ in items if parse_winners(ev.get("winners")) >= 50)
    if n:
        order = {c: i for i, c in enumerate(CATEGORY_ORDER)}
        best_cat = max(cats.items(), key=lambda kv: (kv[1], -order.get(kv[0], 99)))[0]
        best_cat_name = CATEGORY_NAME.get(best_cat, "기타")
        best_cat_text = f"가장 많은 보상 유형은 {best_cat_name} {cats[best_cat]}건입니다."
        top_win_ev, _ = max(items, key=lambda pair: parse_winners(pair[0].get("winners")))
        top_win_text = str(top_win_ev.get("winners") or "").strip() or f"{parse_winners(top_win_ev.get('winners'))}명"
        top_text = f" 당첨 인원 표기가 가장 큰 공고는 「{top_win_ev.get('title')}」({top_win_text})입니다."
    else:
        best_cat_text = "지금은 진행 중인 설문 이벤트가 없어 보상 유형 집계가 없습니다."
        top_text = ""
    survey_first_come = sum(
        1 for ev, _ in items
        if "선착순" in (str(ev.get("title") or "") + " " + str(ev.get("reward") or ""))
    )
    return [
        (
            "무료 설문조사·설문 기프티콘 이벤트는 몇 건인가요?",
            f"{label} 기준 로그인 없이 참여할 수 있는 공공기관·지자체 무료 설문조사·만족도 조사 설문 기프티콘 이벤트는 {n}건입니다. "
            f"이 중 오늘 마감 {today_close}건, 3일 내 마감 {soon}건이며 당첨 인원 50명 이상 공고가 {high}건입니다. "
            f"선착순 커피쿠폰 등 선착순 공고는 {survey_first_come}건입니다.",
        ),
        (
            "설문조사 이벤트는 어떻게 참여하나요?",
            "각 이벤트의 '바로 참여하기'를 눌러 주최 기관의 공식 설문 페이지에서 답변하면 됩니다. "
            "피넛Pick은 공식 원문 링크만 안내하고, 응모와 경품 발송은 주최 기관이 진행합니다.",
        ),
        (
            "설문 이벤트 보상은 어떤 유형이 많나요?",
            f"{best_cat_text}{top_text}",
        ),
    ]


def build_landing_jsonld(page: dict, items, counts: dict[str, int], stats: dict, today: date, pageno: int = 1, total_pages: int = 1, faq_items=None) -> str:
    url = landing_page_url(page, pageno)
    total_count = counts.get(page["slug"], len(items))
    graph = [
        {
            "@type": "CollectionPage",
            "@id": url + "#webpage",
            "url": url,
            "name": page["h1"] if pageno == 1 else f"{page['h1']} — {pageno}페이지",
            "description": page["description"],
            "inLanguage": "ko-KR",
            "dateModified": today.isoformat(),
            "isPartOf": {"@id": SITE + "/#website"},
            "about": [{"@type": "Thing", "name": n} for n in page["about"]],
            "mainEntity": {"@id": url + "#itemlist"},
            "breadcrumb": {"@id": url + "#breadcrumb"},
            "publisher": {"@id": SITE + "/#organization"},
            "author": {"@id": SITE + "/#organization"},
            "significantLink": [SITE + "/", SITE + "/events.json", SITE + "/llms.txt"],
        },
        build_landing_breadcrumb_obj(page, pageno, total_pages),
        build_landing_itemlist_obj(page, items, today, pageno, total_pages, total_count),
    ]
    # FAQPage·화면 FAQ는 1페이지에만 둔다(분할 페이지에 같은 FAQ를 반복하지 않는다).
    # 분할 페이지에서는 items가 이 페이지 카드 60장이라, FAQ 숫자는 전체 목록(faq_items)으로 계산한다.
    faq_pool = items if faq_items is None else faq_items
    faq = None
    if pageno == 1:
        faq = landing_faq_items(page, faq_pool, counts, stats, today)
        if not faq:
            faq = landing_jsonld_only_faq_items(page, faq_pool, counts, stats, today)
    if faq:
        graph.append(
            {
                "@type": "FAQPage",
                "@id": url + "#faq",
                "name": f"{page['h1']} 자주 묻는 질문",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": q,
                        "acceptedAnswer": {"@type": "Answer", "text": re.sub(r"<[^>]+>", "", a)},
                    }
                    for q, a in faq
                ],
            }
        )
    graph.append(site_org_node())
    data = {"@context": "https://schema.org", "@graph": graph}
    # JSON-LD는 공백·개행이 의미 없으므로 압축 직렬화한다(들여쓰기 1칸 → 0칸, 내용·필드 그대로).
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def site_nav_html(current: str) -> str:
    """랜딩·가이드 페이지 공통 상단 카테고리 내비게이션(루트 기준 절대 경로 — 중첩 경로 랜딩 /month/·/brand/ 지원)."""
    links = ['    <a href="/"{}>전체 이벤트</a>'.format(' aria-current="page"' if current == "" else "")]
    for p in LANDING_PAGES:
        cur = ' aria-current="page"' if p["slug"] == current else ""
        links.append(f'    <a href="{p["path"]}"{cur}>{esc(p["crumb"].replace(" 이벤트", ""))}</a>')
    cur = ' aria-current="page"' if current == "guide" else ""
    links.append(f'    <a href="/guide/"{cur}>무로그인 가이드</a>')
    return "\n".join(links)


# 모든 생성 페이지(랜딩·가이드·/answers/·/ended/·/e/{id}/) 공통 푸터 — 메인 index.html과 같은 구성(하위 페이지라 경로만 루트 기준 "/…").
SITE_FOOTER_LINKS = (
    ("/answers/", "퀴즈 정답"),
    ("/ended/", "마감 아카이브"),
    ("/coffee/", "커피·음료"),
    ("/voucher/", "상품권·포인트"),
    ("/giftcard/", "상품권·기프티콘"),
    ("/naverpay/", "네이버페이"),
    ("/apptech/", "앱테크·쌀먹"),
    ("/deadline/", "마감 임박"),
    ("/no-login/", "무로그인"),
    ("/big/", "당첨 50명+"),
    ("/sns/", "SNS 이벤트"),
    ("/survey/", "공공기관 설문"),
    ("/public/", "공공기관"),
    ("/brand/starbucks/", "스타벅스"),
    ("/brand/baemin/", "배민"),
    ("/brand/oliveyoung/", "올리브영"),
    ("/brand/cvs/", "편의점"),
    ("/month/2027-01/", "2027년 1월"),
    ("/guide/", "무로그인 가이드"),
    ("/hot/", "인기 TOP"),
    ("/calendar/", "마감 캘린더"),
    ("/food/", "오늘의 맛집"),
    ("/issue/", "실시간 이슈"),
    ("/trend/", "실시간 검색어"),
    ("/cafe/", "오늘의 카페·빵집"),
    ("/saju/", "사주·궁합"),
    ("/lotto/", "사주 로또"),
    ("/quiz/", "오늘의 퀴즈 정답"),
    ("/deal/", "오늘의 특가·1+1"),
)


# 푸터 '광고·협업' 링크 대상 — 2027-01-02부터 자체 /advertise/ 페이지 대신 Peanut Studio 브랜드 사이트로 새 창에서 연다.
# (/advertise/ 페이지 자체와 /api/advertise-inquiry API·sitemap·llms 항목은 그대로 유지)
ADVERTISE_HREF = "https://peanut-studio.vercel.app/"

# 전 페이지 공통 법적·안내 링크 한 줄 — index.html·하위 SEO 페이지·허브(/food/·/issue/·/trend/·/cafe/)·상세·정보 페이지 모두 같은 순서·같은 문구.
LEGAL_LINKS = (
    ("/about/", "소개"),
    (ADVERTISE_HREF, "광고·협업"),
    ("/terms/", "이용약관"),
    ("/privacy", "개인정보처리방침"),
)


def legal_link_anchor(href: str, label: str) -> str:
    """법적·안내 링크 <a> 하나. '광고·협업'만 새 창(target="_blank" rel="noopener")으로 연다."""
    extra = ' target="_blank" rel="noopener"' if href == ADVERTISE_HREF else ""
    return f'<a href="{href}"{extra}>{label}</a>'


def legal_links_html() -> str:
    """'소개 · 광고·협업 · 이용약관 · 개인정보처리방침' 한 줄 (모든 페이지 푸터 공통)."""
    inner = " · ".join(legal_link_anchor(href, label) for href, label in LEGAL_LINKS)
    return f'<p class="foot-links">{inner}</p>'


def legal_links_inline() -> str:
    """'소개 · 광고·협업 · 이용약관 · 개인정보처리방침' 링크만(etc 접힘 메뉴와 같은 줄에 놓을 때)."""
    return " · ".join(legal_link_anchor(href, label) for href, label in LEGAL_LINKS)


# 전 페이지 푸터 첫 줄 — Peanut Studio 공식 로고(1줄 가로형 투명 PNG). 표시 높이는 CSS `.foot-logo`(15px)가 정한다.
FOOT_BRAND_HTML = (
    '<p class="foot-brand"><img src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" '
    'class="foot-logo" width="395" height="80"></p>'
)


def simple_footer_html() -> str:
    """허브·상세·정보 페이지 공통 2줄 푸터: Peanut Studio 로고 / 소개 · 광고·협업 · 이용약관 · 개인정보처리방침."""
    return (
        '<footer class="foot">\n'
        f'  {FOOT_BRAND_HTML}\n'
        f'  {legal_links_html()}\n'
        '</footer>'
    )


def site_footer_html() -> str:
    """index.html·랜딩·가이드·아카이브·정답·캘린더 공통 푸터: 2줄(Peanut Studio 로고 / 소개·광고·협업·이용약관·개인정보처리방침 · etc ▾)
    + 접힌 'etc' 메뉴(펼치면 16개 SEO 링크)."""
    links = " · ".join(f'<a href="{href}">{label}</a>' for href, label in SITE_FOOTER_LINKS)
    return (
        '<footer class="foot">\n'
        f'  {FOOT_BRAND_HTML}\n'
        f'  <div class="foot-links">{legal_links_inline()} · '
        f'<details class="foot-more"><summary>etc</summary><p class="foot-links foot-more-list">{links}</p></details></div>\n'
        '</footer>'
    )


def assert_legal_links(text: str, label: str) -> None:
    """모든 페이지 푸터에 '소개 · 광고·협업 · 이용약관 · 개인정보처리방침' 한 줄이 있고, 옛 privacy.html 링크가 없는지."""
    if legal_links_inline() not in text:
        raise SystemExit(f"[검증 실패] {label}: 푸터에 법적·안내 링크 한 줄(소개·광고·협업·이용약관·개인정보처리방침)이 없습니다.")
    if "privacy.html" in text:
        raise SystemExit(f"[검증 실패] {label}: 옛 privacy.html 링크가 남아 있습니다. /privacy 로 통일해야 합니다.")


def assert_simple_footer(text: str, label: str) -> None:
    """접힘 메뉴가 없는 페이지(/e/·/hot/·허브·정보 페이지) 푸터가 초심플 2줄 규격인지 검증."""
    assert_legal_links(text, label)
    footers = re.findall(r'<footer class="foot">(.*?)</footer>', text, flags=re.S)
    if len(footers) != 1:
        raise SystemExit(f"[검증 실패] {label}: <footer class=\"foot\">가 정확히 1개여야 하는데 {len(footers)}개입니다.")
    block = footers[0]
    norm = re.sub(r">\s+<", "><", block).strip()
    expected = re.sub(r">\s+<", "><", f"{FOOT_BRAND_HTML}\n{legal_links_html()}").strip()
    if norm != expected:
        raise SystemExit(f"[검증 실패] {label}: 푸터가 초심플 2줄 규격과 다릅니다: {block.strip()[:200]!r}")
    for banned in ("mailto:", "foot-more", "<details", "협업문의", "foot-credit", "llms.txt", "events.json", "SKILL.md"):
        if banned in block:
            raise SystemExit(f"[검증 실패] {label}: 푸터에 {banned}가 들어가면 안 됩니다.")


def assert_site_footer(text: str, label: str) -> None:
    """푸터가 2줄(Peanut Studio / 소개·광고·협업·이용약관·개인정보처리방침 · etc ▾) + 접힘 'etc' 메뉴(16개 SEO 링크)인지 검증."""
    assert_legal_links(text, label)
    if "카테고리 · 가이드" in text:
        raise SystemExit(f"[검증 실패] {label}: 옛 접힘 라벨 '카테고리 · 가이드'가 남아 있습니다. 'etc'로 바꿔야 합니다.")
    if "협업문의" in text:
        raise SystemExit(f"[검증 실패] {label}: 옛 푸터 '협업문의' 줄이 남아 있습니다.")
    footers = re.findall(r'<footer class="foot">(.*?)</footer>', text, flags=re.S)
    if len(footers) != 1:
        raise SystemExit(f"[검증 실패] {label}: <footer class=\"foot\">가 정확히 1개여야 하는데 {len(footers)}개입니다.")
    footer_html = footers[0]
    if FOOT_BRAND_HTML not in footer_html:
        raise SystemExit(f"[검증 실패] {label}: 푸터 첫 줄 Peanut Studio 로고가 없습니다.")
    if legal_links_inline() not in footer_html:
        raise SystemExit(f"[검증 실패] {label}: 푸터 2번째 줄 링크(소개·광고·협업·이용약관·개인정보처리방침)가 없습니다.")
    if f" · <details class=\"foot-more\"><summary>etc</summary>" not in footer_html:
        raise SystemExit(f"[검증 실패] {label}: 푸터 2번째 줄에 'etc ▾' 접힘 메뉴가 개인정보처리방침 바로 옆에 없습니다.")
    m = re.search(r'<details class="foot-more">(.*?)</details>', footer_html, flags=re.S)
    if not m:
        raise SystemExit(f"[검증 실패] {label}: 푸터에 <details class=\"foot-more\">가 없습니다.")
    block = m.group(1)
    positions = []
    for href, link_label in SITE_FOOTER_LINKS:
        needle = f'<a href="{href}">{link_label}</a>'
        pos = block.find(needle)
        if pos < 0:
            raise SystemExit(f"[검증 실패] {label}: 푸터 'etc' 메뉴 안에 링크가 없습니다: {needle}")
        positions.append(pos)
    if positions != sorted(positions):
        raise SystemExit(f"[검증 실패] {label}: 푸터 'etc' 메뉴 링크 순서가 예상과 다릅니다.")
    for banned in ("mailto:", "foot-credit", "협업문의", "llms.txt", "events.json", "SKILL.md"):
        if banned in footer_html:
            raise SystemExit(f"[검증 실패] {label}: 푸터에 {banned}가 들어가면 안 됩니다.")
    if ">메인</a>" in text:
        raise SystemExit(f"[검증 실패] {label}: 푸터에 예전 '메인' 중복 링크가 남아 있습니다.")


def build_survey_summary(items, today: date, counts: dict[str, int] | None = None) -> str:
    """/survey/ 상단 핵심 요약 — 현재 건수·당첨 인원 많은 유형을 자동 반영하고 /month/2027-01/·/deadline/·/no-login/ 내부링크를 보강한다."""
    n = len(items)
    if not n:
        return (
            '  <section class="summary" aria-label="핵심 요약">\n'
            '    <p><strong>로그인 없이 참여할 수 있는 공공기관·지자체 무료 설문조사·만족도 조사·투표·수요조사 '
            '설문 기프티콘 공고만 모읍니다.</strong> 지금은 진행 중인 공고가 없으며, 새 공고가 올라오면 '
            '이 목록과 위 현황이 자동으로 갱신됩니다.</p>\n'
            '  </section>'
        )
    high = sum(1 for ev, _ in items if parse_winners(ev.get("winners")) >= 50)
    today_close = sum(1 for ev, dl in items if days_until(dl.date(), today) <= 0)
    soon = sum(1 for ev, dl in items if days_until(dl.date(), today) <= 3)
    first_come = sum(
        1 for ev, _ in items
        if "선착순" in (str(ev.get("title") or "") + " " + str(ev.get("reward") or ""))
    )
    cats = Counter(ev.get("category") for ev, _ in items)
    order = {c: i for i, c in enumerate(CATEGORY_ORDER)}
    best_cat = max(cats.items(), key=lambda kv: (kv[1], -order.get(kv[0], 99)))[0]
    best_cat_name = CATEGORY_NAME.get(best_cat, "기타")
    top_win_ev, _ = max(items, key=lambda pair: parse_winners(pair[0].get("winners")))
    top_win_text = str(top_win_ev.get("winners") or "").strip() or f"{parse_winners(top_win_ev.get('winners'))}명"
    first_come_text = (
        f" 선착순으로 커피쿠폰 등을 주는 공고가 <strong>{first_come}건</strong> 포함되어 있습니다."
        if first_come else ""
    )
    links_html = ""
    if counts:
        links_html = (
            f'    <p>함께 보기: <a href="/month/2027-01/">2027년 1월 무료 기프티콘 이벤트</a>({counts["month-2027-01"]}건) · '
            f'<a href="/deadline/">오늘·3일 내 마감 이벤트</a>({counts["deadline"]}건) · '
            f'<a href="/no-login/">무로그인 이벤트</a>({counts["no-login"]}건)</p>\n'
        )
    return (
        '  <section class="summary" aria-label="핵심 요약">\n'
        '    <p><strong>로그인 없이 참여할 수 있는 공공기관·지자체 무료 설문조사·만족도 조사·투표·수요조사 '
        '설문 기프티콘 공고만 모았습니다.</strong> '
        f'지금 진행 중 <strong>{n}건</strong> · 오늘 마감 {today_close}건 · 3일 내 마감 {soon}건이며, '
        f'당첨 인원 50명 이상 이벤트가 <strong>{high}건</strong>입니다.</p>\n'
        f'    <p>가장 많은 보상 유형은 <strong>{esc(best_cat_name)} {cats[best_cat]}건</strong>이고, '
        f'당첨 인원 표기가 가장 큰 공고는 <strong>{esc(top_win_ev.get("title"))}</strong>'
        f'({esc(top_win_text)})입니다.{first_come_text}</p>\n'
        f'{links_html}'
        '  </section>'
    )


def build_month_summary(items, counts: dict[str, int], stats: dict, today: date) -> str:
    """/month/2027-01/ 상단 한 줄 핵심 요약 — 진행·무로그인·오늘 마감 실측 + /survey/·/quiz/·/deadline/ 내부링크."""
    n = len(items)
    label = f"{today.month}월 {today.day}일"
    if not n:
        return (
            '  <section class="summary" aria-label="핵심 요약">\n'
            '    <p><strong>2027년 1월에 마감하는 무료 기프티콘·설문 이벤트만 모읍니다.</strong> 지금은 진행 중인 공고가 없으며, '
            '새 공고가 올라오면 이 목록과 위 현황이 자동으로 갱신됩니다.</p>\n'
            '  </section>'
        )
    nologin = sum(1 for ev, _ in items if str(ev.get("how") or "").strip() == "무로그인")
    today_close = sum(1 for ev, dl in items if days_until(dl.date(), today) <= 0)
    return (
        '  <section class="summary" aria-label="핵심 요약">\n'
        f'    <p><strong>2027년 1월에 마감하는 진행 중 이벤트 {n}건</strong> · 무로그인 {nologin}건 ({label} 기준). '
        f'오늘 마감은 전체 진행 중 이벤트 {stats["active"]}건 중 {stats["today_close"]}건입니다.</p>\n'
        f'    <p><a href="/survey/">설문 기프티콘</a> {counts["survey"]}건 · <a href="/quiz/">오늘의 퀴즈 정답 TOP 10</a> · '
        f'<a href="/deadline/">오늘·3일 내 마감 이벤트</a> {counts["deadline"]}건도 함께 보세요.</p>\n'
        '  </section>'
    )


# 참여 클릭 익명 집계 훅 — 카테고리 랜딩 페이지에도 넣는다(메인 index.html의 훅과 같은 동작).
# '바로 참여하기'(data-click-id) 클릭 시 /api/click으로 비동기 전송. 쿠키·IP 저장 없음.
CLICK_TRACK_SCRIPT = """<script>
/* ── 참여 클릭 익명 집계 ── '바로 참여하기' 링크(data-click-id) 클릭 시 /api/click으로 비동기 전송.
   쿠키·IP는 저장하지 않고, AI·검색 봇 User-Agent의 요청은 서버에서 제외한다. */
(function () {
  try {
    if (navigator.webdriver) return;
    var host = location.hostname || '';
    if (!/(^|\\.)(pages\\.dev|peanutpick\\.com|todayjupjup\\.com)$/.test(host)) return;
    document.addEventListener('click', function (e) {
      var node = e.target;
      var a = null;
      while (node && node !== document) {
        if (node.tagName === 'A' && node.getAttribute && node.getAttribute('data-click-id')) { a = node; break; }
        node = node.parentNode;
      }
      if (!a) return;
      var title = a.getAttribute('data-click-title');
      if (!title) {
        /* data-click-title가 없으면(대용량 목록 카드) 같은 카드의 제목(h2.title)을 읽는다. */
        var card = a.closest ? a.closest('.card') : null;
        var titleEl = card ? card.querySelector('.title') : null;
        title = titleEl ? (titleEl.textContent || '').replace(/^\\s+|\\s+$/g, '') : '';
      }
      var body = JSON.stringify({
        id: a.getAttribute('data-click-id') || '',
        title: title || ''
      });
      try {
        if (navigator.sendBeacon) {
          var blob = new Blob([body], { type: 'application/json' });
          if (navigator.sendBeacon('/api/click', blob)) return;
        }
      } catch (err) {}
      try {
        fetch('/api/click', {
          method: 'POST', keepalive: true, cache: 'no-store',
          headers: { 'content-type': 'application/json' }, body: body
        }).catch(function () {});
      } catch (err) {}
    }, true);
  } catch (e) {}
})();
</script>"""

# ───────────────────────── 목록·랜딩 9개 페이지 공통: 페이지 공유(#shareBtn) + 카드 공유(.card-share-btn) ──
# /와 /e/{id}/ 와 같은 .share-btn·.card-share-btn 모양과 동작(모바일 네이티브 공유 시트, PC 클립보드 복사 + 2초 #glyph-check 피드백).
# 상세 페이지·/answers/는 DETAIL_EXTRA_CSS에 이미 .share-btn 규칙이 있어 PAGE_SHARE_CSS는 따로 붙이지 않는다.
TOP_SIDE_CSS = """  .top-side { display: flex; flex-direction: column; align-items: flex-end; justify-content: space-between; gap: 6px; flex: none; align-self: stretch; }
  .detail-top { align-items: center; }
  .back-link { display: inline-flex; align-items: center; min-height: 32px; font-size: 12.5px; font-weight: 700; color: #8A5325; text-decoration: none; white-space: nowrap; }
  .back-link:hover { color: #8A5325; }
"""

PAGE_SHARE_CSS = """  .share-btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 4px;
    min-height: 32px; padding: 0 10px;
    border: 1px solid transparent; border-radius: 999px;
    background: var(--card); color: var(--text);
    font: inherit; font-size: 12.5px; font-weight: 600; white-space: nowrap;
    cursor: pointer; -webkit-user-select: none; user-select: none;
    transition: transform 120ms ease-out, background-color 160ms ease, color 160ms ease, border-color 160ms ease;
  }
  .share-btn:active { transform: scale(.96); }
  .share-btn:focus-visible { outline: 2px solid var(--key); outline-offset: 2px; }
  .share-btn .glyph { width: 14px; height: 14px; }
  .share-btn.is-copied { background: #FFF2EA; color: #C2410C; border-color: #FDBA8C; }
  @media (prefers-reduced-motion: reduce) { .share-btn { transition: none; } }
"""

CARD_SHARE_CSS = """  /* ── 카드 우측 상단 공유 아이콘 버튼 (배지 줄 맨 오른쪽, index.html과 동일) ── */
  .card-share-btn {
    margin-left: auto; flex: none;
    display: inline-flex; align-items: center; justify-content: center;
    width: 30px; height: 30px; padding: 0;
    border: 0; border-radius: 999px;
    background: transparent; color: var(--quiet);
    cursor: pointer; -webkit-user-select: none; user-select: none;
    -webkit-tap-highlight-color: transparent;
    transition: color 160ms ease, background-color 160ms ease, transform 120ms ease-out;
  }
  .card-share-btn .glyph { width: 16px; height: 16px; }
  .card-share-btn:hover { color: var(--text); background: var(--fill); }
  .card-share-btn:active { transform: scale(.94); }
  .card-share-btn:focus-visible { outline: 2px solid var(--key); outline-offset: 2px; }
  .card-share-btn.is-copied { color: var(--green); }
  @media (prefers-reduced-motion: reduce) { .card-share-btn { transition: none; } }
"""


def build_page_share_button(aria_label: str) -> str:
    """상단 우측 페이지 공유 버튼 마크업 — index.html·/e/ 상세의 .share-btn과 같다."""
    return (
        f'<button class="share-btn" id="shareBtn" type="button" aria-label="{esc(aria_label)}">'
        '<svg class="glyph" aria-hidden="true"><use href="#glyph-link"></use></svg><span>공유</span></button>'
    )


def build_page_share_script(share_url: str, share_title: str, aria_label: str) -> str:
    """목록·랜딩 페이지 상단 '공유' 버튼(#shareBtn) 스크립트 — /e/{id}/ 상세의 공유 버튼과 같은 동작.
    모바일(터치·좁은 화면 + navigator.share): 네이티브 공유 시트(title, url)
    PC(또는 공유 미지원): 페이지 주소를 클립보드에 복사하고 버튼이 2초 동안 '복사됨!'로 바뀐다."""
    url_js = json.dumps(share_url, ensure_ascii=False).replace("</", "<\\/")
    title_js = json.dumps(share_title, ensure_ascii=False).replace("</", "<\\/")
    aria_js = json.dumps(aria_label, ensure_ascii=False).replace("</", "<\\/")
    return f"""
<script>
/* ── 페이지 공유 버튼(#shareBtn) ──
   모바일(터치·좁은 화면 + navigator.share): 네이티브 공유 시트(title, url)
   PC(또는 공유 미지원): 이 페이지 주소를 클립보드에 복사하고, 버튼 자체가 2초 동안 주황 강조('✓ 복사됨!')로 바뀌었다가 '공유'로 돌아온다. */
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


CARD_SHARE_SCRIPT = r"""<script>
/* ── 카드 우측 상단 공유 아이콘(.card-share-btn) ──
   문서에 위임된 클릭 리스너 하나로 모든 카드의 공유 버튼을 처리한다.
   모바일(Android·iOS·iPadOS)에서 navigator.share가 있으면 네이티브 공유 시트를 띄우고(취소 AbortError는 무시),
   PC 등에서는 https://peanutpick.com/e/{id}/ 링크를 클립보드에 복사한 뒤 그 카드의 아이콘을 2초간 체크(#glyph-check)로 바꾼다. */
(function () {
  var isMobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent || '') || (navigator.maxTouchPoints > 1 && /Macintosh/i.test(navigator.userAgent || ''));
  var timers = {};
  function shareBtnFrom(node) {
    while (node && node !== document) {
      if (node.getAttribute && node.classList && node.classList.contains('card-share-btn')) return node;
      node = node.parentNode;
    }
    return null;
  }
  function showCopied(btn, id) {
    if (timers[id]) clearTimeout(timers[id]);
    btn.classList.add('is-copied');
    var useEl = btn.querySelector('use');
    if (useEl) useEl.setAttribute('href', '#glyph-check');
    btn.setAttribute('aria-label', '이벤트 링크가 복사됐어요');
    timers[id] = setTimeout(function () {
      btn.classList.remove('is-copied');
      if (useEl) useEl.setAttribute('href', '#glyph-share');
      btn.setAttribute('aria-label', '이 이벤트 링크 공유하기');
      delete timers[id];
    }, 2000);
  }
  function fallbackCopy(url, done) {
    try {
      var ta = document.createElement('textarea');
      ta.value = url;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      ta.setSelectionRange(0, url.length);
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      if (ok) done();
    } catch (e) {}
  }
  function copyLink(url, done) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(done, function () { fallbackCopy(url, done); });
    } else {
      fallbackCopy(url, done);
    }
  }
  document.addEventListener('click', function (e) {
    var btn = shareBtnFrom(e.target);
    if (!btn) return;
    e.preventDefault();
    e.stopPropagation();
    var id = btn.getAttribute('data-share-id');
    if (!id) return;
    var title = btn.getAttribute('data-share-title');
    if (!title) {
      /* 대용량 목록 카드는 data-share-title를 생략한다 — 같은 카드의 제목(h2.title)을 읽는다. */
      var card = btn.closest ? btn.closest('.card') : null;
      var titleEl = card ? card.querySelector('.title') : null;
      title = titleEl ? (titleEl.textContent || '').replace(/^\s+|\s+$/g, '') : '';
    }
    if (!title) title = '피넛Pick 이벤트';
    var shareUrl = 'https://peanutpick.com/e/' + encodeURIComponent(id) + '/';
    if (isMobile && navigator.share) {
      navigator.share({ title: title + ' · 피넛Pick', text: title + ' - 피넛Pick', url: shareUrl }).catch(function (err) {
        if (err && err.name === 'AbortError') return;
        copyLink(shareUrl, function () { showCopied(btn, id); });
      });
    } else {
      copyLink(shareUrl, function () { showCopied(btn, id); });
    }
  });
})();
</script>"""


def card_share_button_html(eid: str, title: str, with_title_attr: bool = True) -> str:
    """카드 배지 줄 맨 오른쪽 공유 아이콘 버튼 — index.html buildCard()·ssr_card_html(with_share)과 같은 마크업.
    with_title_attr=False면 data-share-title를 생략한다(대용량 목록용 — 스크립트가 카드 h2.title을 대신 읽는다)."""
    title_attr = f' data-share-title="{esc(title)}"' if with_title_attr else ""
    return (
        '<button class="card-share-btn" type="button" '
        f'data-share-id="{esc(eid)}"{title_attr} '
        'aria-label="이 이벤트 링크 공유하기"><svg class="glyph" aria-hidden="true">'
        '<use href="#glyph-share"></use></svg></button>'
    )


# ───────────────────────── 전 페이지 공통: 관심 · 완료 토글 (index.html과 같은 저장 키) ──
# index.html의 STORE_PREFIX = 'eventhub.' · storeKey(kind,id) = 'eventhub.interest.<id>' / 'eventhub.done.<id>' (값 '1')
EVENT_STORE_PREFIX = "eventhub."

TOGGLES_CSS = """  /* ── 관심 · 완료 토글 (index.html과 같은 모양·같은 localStorage 키 eventhub.interest.<id> / eventhub.done.<id>) ── */
  .toggles { display: flex; gap: 8px; }
  .toggle {
    display: inline-flex; align-items: center; gap: 6px;
    min-height: 44px; padding: 0 14px;
    border: 0; border-radius: 999px;
    background: var(--fill); color: var(--text);
    font: inherit; font-size: 13.5px; font-weight: 600;
    cursor: pointer;
    -webkit-user-select: none; user-select: none;
    transition: transform 120ms ease-out;
  }
  .toggle:active { transform: scale(.97); }
  .toggle .glyph { width: 18px; height: 18px; }
  .toggle[aria-pressed="true"] { background: var(--key); color: var(--on-key); }
  .card.is-done .title { color: var(--quiet); }
  .card.is-done .reward { color: var(--quiet); }
  .detail.is-done .detail-title { color: var(--quiet); }
  .detail.is-done .detail-reward { color: var(--quiet); }
  /* 완료 토글 토스트: index.html과 같은 하단 고정 토스트 · 1.8초 뒤 자동 사라짐 · 클릭 통과(pointer-events: none)
     z-index는 팝업 모달(100)보다 낮은 90이라 모달과 겹치지 않는다. */
  .toggle-toast {
    position: fixed;
    left: 50%;
    bottom: calc(24px + env(safe-area-inset-bottom, 0px));
    transform: translate(-50%, 8px);
    z-index: 90;
    max-width: calc(100% - 32px);
    padding: 10px 16px;
    border-radius: 999px;
    background: #37352F;
    color: #FFFFFF;
    font-size: 13.5px;
    font-weight: 700;
    line-height: 1.35;
    letter-spacing: -0.01em;
    white-space: nowrap;
    box-shadow: 0 8px 20px rgb(15 23 42 / .28);
    opacity: 0;
    pointer-events: none;
    transition: opacity 160ms ease, transform 160ms ease;
  }
  .toggle-toast.is-show { opacity: 1; transform: translate(-50%, 0); }
  @media (prefers-reduced-motion: reduce) { .toggle-toast { transition: none; } }
"""


def card_toggles_html(eid: str, compact: bool = False) -> str:
    """카드 하단 [관심] [완료] 토글 행 — index.html buildCard()와 같은 마크업(같은 data-toggle·data-id).
    초기 aria-pressed는 false고, 페이지가 열리면 TOGGLES_SCRIPT가 localStorage에서 상태를 복원한다.
    compact=True(대용량 목록): SVG·toggle-label span·버튼 data-id를 뺀다 — 아이콘은 CARD_ICON_CSS,
    data-id는 가장 가까운 .card의 것을, 완료 라벨은 버튼 텍스트를 TOGGLES_SCRIPT가 직접 처리한다."""
    e = esc(eid)
    if compact:
        return (
            '    <div class="toggles">\n'
            '      <button class="toggle" type="button" data-toggle="interest" aria-pressed="false">관심</button>\n'
            '      <button class="toggle" type="button" data-toggle="done" aria-pressed="false">완료</button>\n'
            '    </div>'
        )
    return (
        '    <div class="toggles">\n'
        f'      <button class="toggle" type="button" data-toggle="interest" data-id="{e}" aria-pressed="false">'
        '<svg class="glyph" aria-hidden="true"><use href="#glyph-bookmark"></use></svg>관심</button>\n'
        f'      <button class="toggle" type="button" data-toggle="done" data-id="{e}" aria-pressed="false">'
        '<svg class="glyph" aria-hidden="true"><use href="#glyph-check"></use></svg><span class="toggle-label">완료</span></button>\n'
        '    </div>'
    )


TOGGLES_SCRIPT = r"""<script>
/* ── 관심 · 완료 토글 (index.html과 같은 localStorage 키: eventhub.interest.<id> / eventhub.done.<id>) ──
   페이지를 열 때마다 각 카드의 관심/완료 상태를 저장소에서 읽어 복원하고(메인·하위 페이지·/e/{id}/ 어디서 눌러도 서로 반영),
   누르면 저장소와 버튼 상태(aria-pressed)·카드 색(.is-interest/.is-done)·'완료됨' 라벨을 즉시 바꾼다. */
(function () {
  var STORE_PREFIX = 'eventhub.';
  function storeKey(kind, id) { return STORE_PREFIX + kind + '.' + id; }
  function readOn(kind, id) {
    try { return localStorage.getItem(storeKey(kind, id)) === '1'; } catch (e) { return false; }
  }
  function writeOn(kind, id, on) {
    try {
      if (on) localStorage.setItem(storeKey(kind, id), '1');
      else localStorage.removeItem(storeKey(kind, id));
    } catch (e) {}
  }
  function applyToggle(btn, on) {
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    if (btn.getAttribute('data-toggle') === 'done') {
      var lbl = btn.querySelector('.toggle-label');
      if (lbl) lbl.textContent = on ? '완료됨' : '완료';
    }
  }
  /* 완료 토글 토스트 (index.html과 같은 하단 고정 토스트) — 토스트 요소가 없으면 만든다 */
  var toastTimer = null;
  function getToast() {
    var t = document.getElementById('toggleToast');
    if (!t) {
      t = document.createElement('div');
      t.id = 'toggleToast';
      t.className = 'toggle-toast';
      t.setAttribute('role', 'status');
      t.setAttribute('aria-live', 'polite');
      document.body.appendChild(t);
    }
    return t;
  }
  function showToast(message) {
    var t = getToast();
    t.textContent = message;
    t.classList.add('is-show');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove('is-show'); }, 1800);
  }
  function syncCard(card) {
    if (!card) return;
    var btnInt = card.querySelector('.toggle[data-toggle="interest"]');
    var btnDone = card.querySelector('.toggle[data-toggle="done"]');
    var id = (btnInt && btnInt.getAttribute('data-id')) || (btnDone && btnDone.getAttribute('data-id'));
    if (!id) return;
    var intOn = readOn('interest', id);
    var doneOn = readOn('done', id);
    if (btnInt) applyToggle(btnInt, intOn);
    if (btnDone) applyToggle(btnDone, doneOn);
    card.classList.toggle('is-interest', intOn);
    card.classList.toggle('is-done', doneOn);
  }
  function hydrateAll() {
    var cards = document.querySelectorAll('.card, .detail');
    for (var i = 0; i < cards.length; i++) {
      if (cards[i].querySelector('.toggle[data-toggle]')) syncCard(cards[i]);
    }
  }
  document.addEventListener('click', function (e) {
    var node = e.target;
    var btn = null;
    while (node && node !== document) {
      if (node.getAttribute && node.getAttribute('data-toggle')) { btn = node; break; }
      node = node.parentNode;
    }
    if (!btn) return;
    var kind = btn.getAttribute('data-toggle');
    var id = btn.getAttribute('data-id');
    if (!id || (kind !== 'interest' && kind !== 'done')) return;
    e.preventDefault();
    e.stopPropagation();
    var on = btn.getAttribute('aria-pressed') !== 'true';
    writeOn(kind, id, on);
    applyToggle(btn, on);
    var card = btn.closest ? btn.closest('.card, .detail') : null;
    if (card) card.classList.toggle(kind === 'interest' ? 'is-interest' : 'is-done', on);
    if (kind === 'done') showToast(on ? '완료 표시했어요' : '미완료로 되돌렸어요');
  });
  hydrateAll();
  window.addEventListener('pageshow', hydrateAll);
  document.addEventListener('visibilitychange', function () { if (document.visibilityState === 'visible') hydrateAll(); });
})();
</script>"""

# 경량(compact) 카드용 토글 스크립트 — 카드마다 데이터-id·toggle-label span을 빼도 되도록 세 곳만 보완:
#   · 완료 버튼 라벨: span(.toggle-label)이 없으면 버튼 텍스트('완료' ↔ '완료됨')를 바꾼다
#   · 상태 복원·클릭: 버튼에 data-id가 없으면 가장 가까운 .card의 data-id를 쓴다
TOGGLES_SCRIPT_COMPACT = (
    TOGGLES_SCRIPT
    .replace(
        "      if (lbl) lbl.textContent = on ? '완료됨' : '완료';",
        "      if (lbl) lbl.textContent = on ? '완료됨' : '완료';\n      else btn.textContent = on ? '완료됨' : '완료';",
    )
    .replace(
        "|| (btnDone && btnDone.getAttribute('data-id'));",
        "|| (btnDone && btnDone.getAttribute('data-id')) || card.getAttribute('data-id');",
    )
    .replace(
        "    var kind = btn.getAttribute('data-toggle');\n    var id = btn.getAttribute('data-id');\n    if (!id || (kind !== 'interest' && kind !== 'done')) return;\n    e.preventDefault();\n    e.stopPropagation();\n    var on = btn.getAttribute('aria-pressed') !== 'true';\n    writeOn(kind, id, on);\n    applyToggle(btn, on);\n    var card = btn.closest ? btn.closest('.card, .detail') : null;\n",
        "    var kind = btn.getAttribute('data-toggle');\n    var card = btn.closest ? btn.closest('.card, .detail') : null;\n    var id = btn.getAttribute('data-id') || (card && card.getAttribute('data-id'));\n    if (!id || (kind !== 'interest' && kind !== 'done')) return;\n    e.preventDefault();\n    e.stopPropagation();\n    var on = btn.getAttribute('aria-pressed') !== 'true';\n    writeOn(kind, id, on);\n    applyToggle(btn, on);\n",
    )
)
assert "else btn.textContent = on" in TOGGLES_SCRIPT_COMPACT, "TOGGLES_SCRIPT_COMPACT: 완료 라벨 보완 실패"
assert "|| card.getAttribute('data-id');" in TOGGLES_SCRIPT_COMPACT, "TOGGLES_SCRIPT_COMPACT: 복원 id 보완 실패"
assert "var id = btn.getAttribute('data-id') || (card && card.getAttribute('data-id'));" in TOGGLES_SCRIPT_COMPACT, "TOGGLES_SCRIPT_COMPACT: 클릭 id 보완 실패"


MAX_NAVER_TITLE_CHARS = 52  # 2027-01-02: 5대 핵심 키워드 허브 제목(설문·커피 등 요청 템플릿 최대 49자 + 날짜 여유) 반영으로 40 → 52자


LANDING_TITLE_SUFFIX = " | 피넛Pick"

# 2026-12-29: 랜딩 <title> 접미사 ` | 피넛Pick` 전수 통일 — 40자 이내를 넘기면 브랜드를 떼는 대신 빌드 실패.
LANDING_TITLE_CORES = {
    "survey": "설문조사 기프티콘·설문조사 이벤트 모음",
    "no-login": "무로그인 기프티콘 이벤트",
    "deadline": "오늘 마감·임박 기프티콘",
    "sns": "SNS·앱·로그인 기프티콘",
    "giftcard": "기프티콘 이벤트 모음",
    "coffee": "커피 기프티콘 이벤트 모음 · 무료 카페 쿠폰",
    "voucher": "상품권·포인트·네이버페이",
    "big": "선착순 이벤트·당첨 100명+ 경품 이벤트",
    "naverpay": "네이버페이 이벤트 모음",
    "apptech": "앱테크·무료 포인트·출석체크 쌀먹 이벤트",
    "brand-starbucks": "스타벅스 기프티콘 이벤트",
    "brand-baemin": "배달의민족 상품권 이벤트",
    "brand-oliveyoung": "올리브영 상품권 이벤트",
    "brand-cvs": "편의점 기프티콘 이벤트",
    "public": "공공기관 이벤트·지자체 경품·설문·퀴즈",
}


def _checked_landing_title(title: str, slug: str) -> str:
    """랜딩 <title> — 40자 이내 + ` | 피넛Pick` 접미사 필수(2026-12-29 전수 통일)."""
    if not title.endswith(LANDING_TITLE_SUFFIX):
        raise SystemExit(f"[검증 실패] {slug}: 랜딩 <title>에 ' | 피넛Pick' 접미사가 없습니다: {title!r}")
    if len(title) > MAX_NAVER_TITLE_CHARS:
        raise SystemExit(
            f"[검증 실패] {slug}: 랜딩 <title>이 {MAX_NAVER_TITLE_CHARS}자를 넘습니다 ({len(title)}자): {title!r}"
        )
    return title


def landing_title_core(page: dict) -> str:
    """랜딩 <title>의 핵심 제목(날짜·건수 괄호 앞까지) — 슬러그별 짧은 제목(LANDING_TITLE_CORES)."""
    slug = page["slug"]
    core = LANDING_TITLE_CORES.get(slug)
    if core:
        return core
    base = str(page["title"])
    for _sfx in (LANDING_TITLE_SUFFIX, " | 피넛Pick"):
        if base.endswith(_sfx):
            base = base[: -len(_sfx)]
            break
    return re.sub(r"\s*\([^()]*\)\s*$", "", base).strip()  # 기존 괄호 부제는 떼어내고 날짜·건수 표기로 통일


def landing_page_title(page: dict, count: int, today: date, pageno: int = 1) -> str:
    """랜딩 <title> — 매일 갱신되는 날짜·건수 표기(2026-12-25 지시): "... ({m}/{d} · {count}건) | 피넛Pick".

    전 랜딩 <title>은 네이버 권장 40자 이내(2026-12-28 지시) + 브랜드 접미사 ` | 피넛Pick` 필수(2026-12-29 통일).
    접미사를 붙인 채 40자를 넘지 않도록 슬러그별 짧은 핵심 제목(LANDING_TITLE_CORES)을 쓴다.
    정적 분할 페이지(pageno>1)는 같은 40자 안에서 "(2페이지 · 12/30)"로 구분한다.
    """
    stem = f"{today.month}/{today.day}"
    suffix = LANDING_TITLE_SUFFIX
    slug = page["slug"]
    # 2027-01-02: 5대 핵심 키워드 허브(기프티콘 이벤트·설문조사·커피) — 요청 템플릿 고정(연월·날짜·건수 자동 갱신).
    if slug == "giftcard":
        # 2027-01-02 저녁: 고검색량 키워드(경품 이벤트·기프티콘 이벤트·이벤트 응모) 제목 — 실측 건수 자동 주입
        if pageno > 1:
            return _checked_landing_title(f"경품 이벤트·기프티콘 이벤트 응모 모음 ({pageno}페이지 · {stem}){suffix}", slug)
        return _checked_landing_title(f"경품 이벤트·기프티콘 이벤트 응모 모음 ({count}건){suffix}", slug)
    if slug == "survey":
        if pageno > 1:
            return _checked_landing_title(f"설문조사 기프티콘·설문조사 이벤트 모음 ({pageno}페이지 · {stem}){suffix}", slug)
        return _checked_landing_title(f"설문조사 기프티콘·설문조사 이벤트 모음 ({stem} · {count}건){suffix}", slug)
    if slug == "coffee":
        if pageno > 1:
            return _checked_landing_title(f"커피 기프티콘 이벤트 모음 · 무료 카페 쿠폰 ({pageno}페이지 · {stem}){suffix}", slug)
        return _checked_landing_title(f"커피 기프티콘 이벤트 모음 · 무료 카페 쿠폰 ({stem} · {count}건){suffix}", slug)
    if slug == "month-2027-01":
        if pageno > 1:
            return _checked_landing_title(f"2027년 1월 경품·기프티콘 이벤트 ({pageno}페이지 · {stem}){suffix}", slug)
        return _checked_landing_title(f"2027년 1월 경품·기프티콘 이벤트·새해 설문·퀴즈 ({count}건){suffix}", slug)
    core = landing_title_core(page)
    if pageno > 1:
        return _checked_landing_title(f"{core} ({pageno}페이지 · {stem}){suffix}", slug)
    return _checked_landing_title(f"{core} ({stem} · {count}건){suffix}", slug)


def landing_meta_description(page: dict, count: int, today: date, pageno: int = 1) -> str:
    """랜딩 meta description — 날짜·건수를 넣어 최신성을 강화한다.

    핵심 허브 5종(1페이지)은 95~115자 long 문구, 나머지·분할 페이지는 기존 ≤80자를 쓴다.
    """
    stem = f"{today.month}/{today.day}"
    long_templates = {
        "no-login": f"{stem} 기준 로그인·본인인증 없이 바로 참여하는 무로그인 기프티콘 이벤트 {count}건. 설문·퀴즈 정답 이벤트로 커피 쿠폰·네이버페이까지 받아 가세요. 공식 원문을 직접 검증해 매일 업데이트합니다.",
        "survey": f"설문조사 기프티콘·설문조사 이벤트 {count}건. 공공기관·지자체 무료 설문조사에 참여하고 선착순 커피쿠폰·네이버페이·상품권을 받으세요. 공식 원문을 직접 검증해 매일 업데이트합니다.",
        "giftcard": f"{today.year}년 {today.month}월 경품 이벤트·기프티콘 이벤트 응모 {count}건을 모았습니다. 모바일 상품권·커피 쿠폰부터 네이버페이 포인트까지 마감 임박순으로 확인하고 공식 원문을 검증해 매일 업데이트합니다.",
        "naverpay": f"{stem} 기준 네이버페이·네이버 포인트 무료 이벤트 {count}건. 설문·퀴즈 정답·댓글 참여만 하면 되는 네이버페이 적립 이벤트를 마감 임박순으로 확인하세요. 공식 원문 검증 후 매일 업데이트합니다.",
        "deadline": f"{stem} 기준 오늘 마감·3일 내 임박 기프티콘 이벤트 {count}건. 오늘 마감 이벤트와 커피 쿠폰·상품권·네이버페이·설문 이벤트를 놓치기 전에 확인하세요. 공식 원문 검증, 매일 업데이트.",
        "coffee": f"커피 기프티콘 이벤트 {count}건. 스타벅스·메가커피·투썸 등 카페 브랜드의 무료 카페 쿠폰과 커피·음료 기프티콘을 마감 임박순으로 모았습니다. 공식 원문을 검증해 매일 업데이트합니다.",
        "big": f"선착순 이벤트·당첨 100명+ 경품 이벤트 {count}건. 당첨 확률 높은 기프티콘·경품 이벤트를 전원 증정까지 포함해 마감 임박순으로 모았습니다. 공식 원문을 검증해 매일 업데이트합니다.",
        "apptech": f"앱테크·쌀먹 무료 이벤트 {count}건. 출석체크·설문·퀴즈로 무료 포인트를 받는 무인증·무로그인 이벤트를 마감 임박순으로 모았습니다. 공식 원문을 직접 검증해 매일 업데이트합니다.",
        "public": f"공공기관 이벤트·지자체 경품 {count}건. 정부 부처·지자체·공공기관의 설문·퀴즈 이벤트를 무로그인 참여 건 중심으로 매일 모았습니다. 공식 원문을 직접 검증해 매일 업데이트합니다.",
        "month-2027-01": f"2027년 1월 경품 이벤트 {count}건. 새해 설문·퀴즈와 1월 기프티콘 이벤트를 마감 임박순으로 모았습니다. 상품권·커피쿠폰·네이버페이 포인트를 공식 원문 검증 후 매일 업데이트합니다.",
    }
    if pageno == 1 and page["slug"] in long_templates:
        text = fit_meta_description(
            long_templates[page["slug"]],
            max_chars=HUB_META_DESC_MAX_CHARS,
            target_chars=HUB_META_DESC_MAX_CHARS,
        )
        if len(text) < HUB_META_DESC_MIN_CHARS:
            raise SystemExit(
                f"[검증 실패] /{page['slug']}/: meta description이 {len(text)}자로 {HUB_META_DESC_MIN_CHARS}자 미만입니다: {text}"
            )
        return text
    templates = {
        "coffee": f"{stem} 기준 커피·음료 무료 기프티콘 {count}건. 스타벅스·메가커피 등 카페 쿠폰을 마감 임박순으로 확인하세요.",
        "giftcard": f"{stem} 기준 경품 이벤트·기프티콘 이벤트 응모 {count}건. 상품권·커피 쿠폰·네이버페이를 마감 임박순으로 확인하세요.",
        "voucher": f"{stem} 기준 상품권·포인트·네이버페이 이벤트 {count}건. 모바일 상품권·포인트 적립을 마감 임박순으로 확인하세요.",
        "deadline": f"{stem} 기준 오늘 마감·3일 내 임박 기프티콘 이벤트 {count}건. 오늘 마감 이벤트와 커피 쿠폰·상품권을 놓치기 전에 확인하세요.",
        "no-login": f"{stem} 기준 로그인 없이 바로 참여하는 무로그인 기프티콘 이벤트 {count}건. 커피 쿠폰·상품권을 확인하세요.",
        "survey": f"{stem} 기준 설문 기프티콘·선착순 커피쿠폰·무료 설문조사 {count}건. 공공기관·지자체 설문 참여하고 커피·상품권 받으세요.",
        "big": f"{stem} 기준 선착순·100명+ 이벤트 {count}건. 당첨 인원 100명 이상·전원 증정 대형 기프티콘 이벤트를 마감 임박순으로 확인하세요.",
        "sns": f"{stem} 기준 SNS·앱·로그인으로 참여하는 기프티콘 이벤트 {count}건. 인스타·앱 설치 이벤트를 확인하세요.",
        "naverpay": f"{stem} 기준 네이버페이·네이버 포인트 무료 이벤트 {count}건. 설문·퀴즈·댓글 참여로 네이버페이를 마감 임박순으로 확인하세요.",
        "apptech": f"{stem} 기준 앱테크·쌀먹 무료 이벤트 {count}건. 무로그인·무인증 설문·퀴즈·출석·포인트 적립을 마감 임박순으로 확인하세요.",
        "month-2027-01": f"2027년 1월 기프티콘·설문·무료 이벤트 모음 {count}건. 새해 1월까지 참여하는 상품권·커피쿠폰·포인트를 마감 임박순으로 확인하세요.",
        "brand-starbucks": f"{stem} 기준 스타벅스 기프티콘 이벤트 {count}건. 스타벅스 아메리카노·라떼 기프티콘을 마감 임박순으로 확인하세요.",
        "brand-baemin": f"{stem} 기준 배달의민족 상품권 이벤트 {count}건. 배민·배달앱 상품권을 마감 임박순으로 확인하세요.",
        "brand-oliveyoung": f"{stem} 기준 올리브영 상품권 이벤트 {count}건. 올리브영 모바일 상품권·금액권을 마감 임박순으로 확인하세요.",
        "brand-cvs": f"{stem} 기준 편의점 기프티콘 이벤트 {count}건. GS25·CU·세븐일레븐·이마트24 상품권을 마감 임박순으로 확인하세요.",
        "public": f"{stem} 기준 공공기관·지자체 기프티콘 이벤트 {count}건. 정부·지자체의 무료 설문·퀴즈 이벤트를 마감 임박순으로 확인하세요.",
    }
    text = templates.get(page["slug"]) or page.get("meta_description") or page["description"]
    if pageno > 1:
        text = f"{pageno}페이지 · {text}"
    return fit_meta_description(text)


# ───────────────────────── 전 페이지 공통: DAU 익명 카운터(전체 + 채널별) + 브라우저 JS 페이지뷰(pvBy) ──
# index.html(메인)과 같은 스크립트를 채널 값만 바꿔 모든 정적 페이지에 넣는다.
#   - 페이지뷰(pvBy): 페이지를 열 때마다 { pv: 1, ch: CH } → pvBy[ch] +1 (진짜 브라우저 JS만, 크롤러 0%)
#   - 전체 DAU: localStorage tj_dau_global_YYYY-MM-DD 없음 → { g: 1, ref, utm, r } → totals.dau +1 (+ 유입 채널 refBy)
#   - 채널별 DAU: localStorage tj_dau_ch_{ch}_YYYY-MM-DD 없음 → { c: 1 } → dauBy[ch] +1
#   쿠키·IP 저장 없음 · 실제 웹 도메인(peanutpick.com·pages.dev) 브라우저만 · navigator.webdriver 제외.
DAU_CHANNEL_KEYS = ("main", "hot", "food", "issue", "trend", "cafe", "detail", "other")


def dau_track_script(channel: str) -> str:
    """전 페이지 공통 경량 익명 DAU 스크립트(1~2KB) — 전체 DAU + 채널별 DAU."""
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


# ── AEO 핵심 Q&A 2줄 요약 (1페이지 상단·소개 바로 아래) — giftcard·naverpay·no-login·survey ──
AEO_QA_SLUGS = ("giftcard", "naverpay", "no-login", "survey")


def aeo_qa_items(page: dict, items, counts: dict[str, int], stats: dict, today: date) -> list[tuple[str, str]] | None:
    """랜딩 1페이지 상단 2줄 질문·답변 — 실제 데이터(진행 중 건수·오늘 마감·무로그인 수 등)만 사용."""
    slug = page["slug"]
    if slug not in AEO_QA_SLUGS:
        return None
    n = len(items)
    label = f"{today.month}월 {today.day}일"
    today_close = sum(1 for ev, dl in items if days_until(dl.date(), today) <= 0)
    soon = sum(1 for ev, dl in items if days_until(dl.date(), today) <= 3)
    nologin = sum(1 for ev, _ in items if str(ev.get("how") or "").strip() == "무로그인")
    cats = Counter(ev.get("category") for ev, _ in items)
    active = max(1, int(stats.get("active") or 0))

    if slug == "giftcard":
        return [
            (
                "기프티콘 이벤트는 지금 몇 건인가요?",
                f"{label} 기준 진행 중 <strong>{n}건</strong> · 오늘 마감 {today_close}건 · 3일 내 마감 {soon}건.",
            ),
            (
                "로그인 없이 참여하는 기프티콘 이벤트는 몇 건인가요?",
                f"{n}건 중 <strong>{nologin}건</strong>이 로그인·본인인증 없는 무로그인 공고입니다.",
            ),
        ]

    if slug == "naverpay":
        return [
            (
                "네이버페이 이벤트는 지금 몇 건인가요?",
                f"{label} 기준 진행 중 <strong>{n}건</strong> · 오늘 마감 {today_close}건 · 3일 내 마감 {soon}건.",
            ),
            (
                "로그인 없이 참여할 수 있는 건은 몇 건인가요?",
                f"{n}건 중 <strong>{nologin}건</strong>이 로그인·본인인증 없는 무로그인 공고입니다.",
            ),
        ]

    if slug == "no-login":
        pct = round(n * 100 / active)
        return [
            (
                "로그인 없이 참여하는 기프티콘 이벤트는 몇 건인가요?",
                f"{label} 기준 <strong>{n}건</strong> · 전체 진행 중 {stats['active']}건의 약 {pct}%입니다.",
            ),
            (
                "어떤 보상이 가장 많나요?",
                f"커피·음료 {cats.get('coffee', 0)}건 · 상품권 {cats.get('giftcard', 0)}건 · "
                f"경품·굿즈 {cats.get('goods', 0)}건 · 포인트 {cats.get('point', 0)}건.",
            ),
        ]

    # survey
    high = sum(1 for ev, _ in items if parse_winners(ev.get("winners")) >= 50)
    if n:
        order = {c: i for i, c in enumerate(CATEGORY_ORDER)}
        best_cat = max(cats.items(), key=lambda kv: (kv[1], -order.get(kv[0], 99)))[0]
        best_cat_text = f"가장 많은 보상은 {esc(CATEGORY_NAME.get(best_cat, '기타'))} <strong>{cats[best_cat]}건</strong>"
    else:
        best_cat_text = "진행 중인 설문 이벤트가 없어 보상 집계가 없습니다"
    return [
        (
            "공공기관 설문 기프티콘 이벤트는 몇 건인가요?",
            f"{label} 기준 진행 중 <strong>{n}건</strong> · 오늘 마감 {today_close}건 · 3일 내 마감 {soon}건.",
        ),
        (
            "어떤 보상이 많나요?",
            f"{best_cat_text} · 당첨 인원 50명 이상 <strong>{high}건</strong>.",
        ),
    ]


def build_aeo_qa_box(page: dict, items, counts: dict[str, int], stats: dict, today: date) -> str:
    """AEO 2줄 Q&A 요약 컴팩트 박스 HTML — 대상 슬러그가 아니면 빈 문자열."""
    qas = aeo_qa_items(page, items, counts, stats, today)
    if not qas:
        return ""
    lines = "\n".join(
        f'    <p><strong class="aeo-q">Q.</strong> {esc(q)} <strong>A.</strong> {a}</p>'
        for q, a in qas
    )
    return (
        '  <section class="aeo-qa" aria-label="핵심 질문·답변 요약">\n'
        f'{lines}\n'
        '  </section>\n'
    )


def build_landing_html(page: dict, items, counts: dict[str, int], stats: dict, now: datetime, today: date, pageno: int = 1, total_pages: int = 1, faq_items=None) -> str:
    """랜딩 페이지 HTML. pageno>1이면 정적 분할 페이지(/sns/page/2/ … — items는 그 페이지 카드 60장).
    faq_items: FAQ 문장의 숫자 계산에 쓸 전체 목록(분할 시 items는 60장이므로 전체 목록을 따로 넘긴다)."""
    url = landing_page_url(page, pageno)
    og_image = landing_og_image(page)
    date_label = f"{today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"
    count = counts.get(page["slug"], len(items))
    # 대용량 랜딩(sns·giftcard)은 카드가 많아 경량(compact) 카드 마크업 + 아이콘 CSS를 쓴다.
    compact = page["slug"] in PAGINATED_LANDING_SLUGS
    title = landing_page_title(page, count, today, pageno)
    # meta·og·twitter description은 80자 이하의 짧은 문구를 쓰고, JSON-LD의 긴 description은 그대로 둔다
    desc = landing_meta_description(page, count, today, pageno)
    page_share_aria = f"{page['h1']} 페이지 링크 공유하기"
    page_share_script = build_page_share_script(url, f"{page['h1']} · 피넛Pick", page_share_aria)

    nav_html = site_nav_html(page["slug"])
    # /giftcard/ H1 바로 아래 부제목/요약 줄 — 상품권·커피 쿠폰·네이버페이·연월 건수(2027-01-02 지시)
    h1_sub_html = ""
    if page["slug"] == "giftcard":
        h1_sub_html = (
            f'\n      <p class="h1-sub">상품권 · 커피 쿠폰 · 네이버페이 · {today.year}년 {today.month}월 {count}건</p>'
        )

    if items:
        # 랜딩 목록 카드: 제목을 data-*로 복제하지 않는다(with_title_attrs=False) — 공유·클릭 스크립트는 카드 h2.title을 읽는다.
        cards_html = "\n".join(ssr_card_html(ev, dl, today, with_share=True, with_toggles=True, with_title_attrs=False, compact=compact, with_win_attr=(page["slug"] == "sns")) for ev, dl in items)
    else:
        cards_html = (
            '  <div class="empty">\n'
            f'    <p class="empty-title">{esc(page["empty"])}</p>\n'
            '    <p class="empty-sub"><a href="/">피넛Pick 전체 이벤트 보기</a></p>\n'
            "  </div>"
        )

    is_sns = page["slug"] == "sns"
    # /sns/ 기본 정렬은 추천순(공공기관·대기업 우선 → 마감 날짜순) — 나머지 랜딩은 마감 임박순 그대로.
    order_label = '<span id="snsSortLabel">추천순</span>' if is_sns else "마감 임박순"
    if total_pages > 1:
        start_no = (pageno - 1) * LIST_PAGE_SIZE + 1
        end_no = start_no + len(items) - 1
        list_head_text = f"진행 중 {count}건 · {start_no}–{end_no}번째"
        hero_sub = f"{date_label} 기준 · {order_label} · {pageno}/{total_pages}페이지"
        crumb_page = f' › <span>{pageno}페이지</span>'
        pager_html = "\n" + build_pager_nav(page["path"], pageno, total_pages, f"{page['h1']} 페이지 이동") + "\n"
    else:
        list_head_text = f"진행 중 {len(items)}건"
        hero_sub = f"{date_label} 기준 · {order_label}"
        crumb_page = ""
        pager_html = ""
    extra_css = LANDING_H1_SUB_CSS + (CARD_ICON_CSS if compact else "") + (PAGER_CSS if total_pages > 1 else "") + (SNS_SORT_CSS if is_sns else "")
    sns_sort_html = ""
    sns_list_attr = ""
    sns_sort_script = ""
    if is_sns:
        sns_sort_html = (
            '  <div class="sns-sort" role="group" aria-label="정렬 방식 선택">\n'
            '    <button type="button" data-sns-sort="reco" aria-pressed="true">추천순</button>\n'
            '    <button type="button" data-sns-sort="deadline" aria-pressed="false">마감순</button>\n'
            '    <button type="button" data-sns-sort="win" aria-pressed="false">당첨 많은 순</button>\n'
            "  </div>\n"
        )
        sns_list_attr = " data-sns-list"
        sns_sort_script = "\n" + SNS_SORT_SCRIPT

    more_items = [f'      <li><a href="/">피넛Pick 전체 이벤트 ({stats["active"]}건)</a></li>']
    for p in LANDING_PAGES:
        label = f'{p.get("more_label") or p["crumb"]} ({counts[p["slug"]]}건)'
        if p["slug"] == page["slug"]:
            more_items.append(f'      <li><span class="cur">{esc(label)} — 현재 페이지</span></li>')
        else:
            more_items.append(f'      <li><a href="{p["path"]}">{esc(label)}</a></li>')
    more_items.append(f'      <li><a href="/guide/">{esc(GUIDE_PAGE["h1"])}</a></li>')
    more_html = "\n".join(more_items)

    # 분할 페이지에서 items는 그 페이지 카드 60장이므로, 요약·FAQ 숫자는 전체 목록(faq_pool)으로 계산한다.
    faq_pool = items if faq_items is None else faq_items
    # AEO 2줄 Q&A 요약 — 대상 4종(giftcard·naverpay·no-login·survey) 1페이지에만, 소개 바로 아래
    aeo_html = ""
    if pageno == 1:
        aeo_block = build_aeo_qa_box(page, faq_pool, counts, stats, today)
        if aeo_block:
            aeo_html = "\n" + aeo_block + "\n"
    summary_html = ""
    if pageno == 1 and page.get("summary") == "survey":
        summary_block = build_survey_summary(faq_pool, today, counts)
        if summary_block:
            summary_html = "\n" + summary_block + "\n"
    elif pageno == 1 and page.get("summary") == "month":
        summary_block = build_month_summary(faq_pool, counts, stats, today)
        if summary_block:
            summary_html = "\n" + summary_block + "\n"

    faq_html = ""
    faq = landing_faq_items(page, faq_pool, counts, stats, today) if pageno == 1 else None
    if faq:
        qa_lines = "\n".join(f'    <h3>{esc(q)}</h3>\n    <p>{a}</p>' for q, a in faq)
        faq_html = (
            '\n  <section class="qa" aria-label="자주 묻는 질문">\n'
            '    <h2>자주 묻는 질문</h2>\n'
            f'{qa_lines}\n'
            '  </section>\n'
        )

    jsonld = build_landing_jsonld(page, items, counts, stats, today, pageno, total_pages, faq_items=faq_items)

    dau_script = dau_track_script("other")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="keywords" content="{esc(page["keywords"])}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{url}">
<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{og_image}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="피넛Pick · 무로그인 기프티콘 이벤트 모음">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{og_image}">
<meta name="theme-color" content="#F7F6F3">
{ICON_LINKS_HTML}
<style>{LANDING_CSS}{TOP_SIDE_CSS}{PAGE_SHARE_CSS}{CARD_SHARE_CSS}{TOGGLES_CSS}{extra_css}</style>
<script type="application/ld+json">
{jsonld}
</script>
</head>
<body>
{SPRITE_SVG}
<main class="wrap">

  <header class="top detail-top">
    <div>
      <a class="back-link" href="/">← 이벤트 전체 보기</a>
      <p class="crumb"><a href="/">피넛Pick</a> › <span>{esc(page["crumb"])}</span>{crumb_page}</p>
      <h1 class="brand">{esc(page["h1"])}</h1>{h1_sub_html}
    </div>
    <div class="top-side">
      {build_page_share_button(page_share_aria)}
      <p class="today">{date_label} 기준</p>
    </div>
  </header>

  <nav class="cat-nav" aria-label="카테고리별 이벤트">
{nav_html}
  </nav>

  <section class="hero" aria-label="현황">
    <p class="hero-label">{esc(page["h1"])} 진행 중</p>
    <p class="hero-num"><span>{count}</span><span class="unit">건</span></p>
    <p class="hero-sub">{hero_sub}</p>
  </section>

  <p class="intro">{esc(page["intro"])}</p>
{aeo_html}{summary_html}
  <div class="list-head">
    <p>{list_head_text}</p>
  </div>
{sns_sort_html}
  <div class="list"{sns_list_attr} aria-label="{esc(page["h1"])}">
{cards_html}
  </div>
{pager_html}{faq_html}
  <nav class="more" aria-label="다른 카테고리 이벤트">
    <h2>다른 카테고리 이벤트</h2>
    <ul>
{more_html}
    </ul>
  </nav>

  {site_footer_html()}

</main>
{CLICK_TRACK_SCRIPT}
{page_share_script}
{CARD_SHARE_SCRIPT}
{TOGGLES_SCRIPT_COMPACT if compact else TOGGLES_SCRIPT}{sns_sort_script}
{dau_script}
</body>
</html>
"""


def validate_landing_html(text: str, expected_cards: int, page: dict, pageno: int = 1, total_pages: int = 1) -> None:
    url = landing_page_url(page, pageno)
    label = f"/{page['slug']}/" if pageno == 1 else f"/{page['slug']}/page/{pageno}/"
    hub_cta.assert_alert_sheet(text, label)
    m_title = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    title_text = html.unescape(m_title.group(1)) if m_title else ""
    if not title_text or len(title_text) > MAX_NAVER_TITLE_CHARS:
        raise SystemExit(
            f"[검증 실패] {page['slug']}: <title>이 {MAX_NAVER_TITLE_CHARS}자를 넘거나 비었습니다 ({len(title_text)}자): {title_text}"
        )
    if not title_text.endswith(LANDING_TITLE_SUFFIX):
        raise SystemExit(
            f"[검증 실패] {page['slug']}: <title>에 ' | 피넛Pick' 접미사가 없습니다: {title_text!r}"
        )
    if pageno > 1 and f"({pageno}페이지 · " not in title_text:
        raise SystemExit(f"[검증 실패] {label}: 분할 페이지 <title>에 페이지 표기가 없습니다: {title_text!r}")
    # 2027-01-02: 5대 핵심 키워드 — /giftcard/ H1·부제목, 주요 허브의 /giftcard/ 앵커 텍스트 보강 검증
    if page["slug"] == "giftcard":
        if '<h1 class="brand">기프티콘 이벤트 모음</h1>' not in text:
            raise SystemExit(f"[검증 실패] {label}: <h1>이 '기프티콘 이벤트 모음'이 아닙니다.")
        if 'class="h1-sub"' not in text or "상품권 · 커피 쿠폰 · 네이버페이" not in text:
            raise SystemExit(f"[검증 실패] {label}: H1 부제목 줄(상품권 · 커피 쿠폰 · 네이버페이)이 없습니다.")
        if pageno == 1 and "기프티콘 이벤트는 지금 몇 건인가요?" not in text:
            raise SystemExit(f"[검증 실패] {label}: 화면 FAQ(기프티콘 이벤트 질문)가 없습니다.")
        # 2027-01-02 저녁: 고검색량 키워드 제목·설명 고정 검증(경품 이벤트·기프티콘 이벤트·이벤트 응모·네이버페이·상품권)
        if not title_text.startswith("경품 이벤트·기프티콘 이벤트 응모 모음 ("):
            raise SystemExit(
                f"[검증 실패] {label}: <title>이 '경품 이벤트·기프티콘 이벤트 응모 모음 (…)' 템플릿이 아닙니다: {title_text!r}"
            )
        if pageno == 1:
            # 분할 랜딩은 expected_cards가 이 페이지 카드 수(60)라 전체 건수 대신 동적 건수 표기 자체를 검증한다.
            if not re.search(r"\(\d+건\) \| 피넛Pick$", title_text):
                raise SystemExit(f"[검증 실패] {label}: <title>에 실측 건수 (N건) 표기가 없습니다: {title_text!r}")
            m_gc_desc = re.search(r'<meta name="description" content="([^"]*)">', text)
            gc_desc = html.unescape(m_gc_desc.group(1)) if m_gc_desc else ""
            for kw in ("경품 이벤트", "기프티콘 이벤트", "이벤트 응모", "네이버페이", "상품권"):
                if kw not in gc_desc:
                    raise SystemExit(f"[검증 실패] {label}: meta description에 '{kw}' 키워드가 없습니다: {gc_desc}")
    if page["slug"] in ("no-login", "survey", "naverpay", "deadline"):
        gc_anchors = re.findall(r'<a href="/giftcard/">(.*?)</a>', text, flags=re.S)
        if not any("기프티콘 이벤트" in a for a in gc_anchors):
            raise SystemExit(f"[검증 실패] {label}: /giftcard/ 앵커 텍스트에 '기프티콘 이벤트'가 없습니다.")
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', text, flags=re.S)
    if not blocks:
        raise SystemExit(f"[검증 실패] {page['slug']}: JSON-LD 블록이 없습니다.")
    has_breadcrumb = False
    has_itemlist = False
    faq_count = 0
    for i, b in enumerate(blocks, 1):
        try:
            obj = json.loads(b)
        except json.JSONDecodeError as e:
            raise SystemExit(f"[검증 실패] {page['slug']} JSON-LD #{i} 파싱 오류: {e}")
        for node in obj.get("@graph", [obj]):
            t = node.get("@type")
            if t == "BreadcrumbList":
                has_breadcrumb = True
            if t == "ItemList":
                has_itemlist = True
            if t == "FAQPage":
                faq_count = len(node.get("mainEntity") or [])
    if not has_breadcrumb:
        raise SystemExit(f"[검증 실패] {page['slug']}: BreadcrumbList JSON-LD가 없습니다.")
    if not has_itemlist:
        raise SystemExit(f"[검증 실패] {page['slug']}: ItemList JSON-LD가 없습니다.")
    if page.get("faq") and pageno == 1:
        if faq_count < 2 or faq_count > 3:
            raise SystemExit(f"[검증 실패] {page['slug']}: FAQPage 문항이 2~3개여야 하는데 {faq_count}개입니다.")
        if 'class="qa"' not in text or text.count("<h3>") < faq_count:
            raise SystemExit(f"[검증 실패] {page['slug']}: 화면에 보이는 자주 묻는 질문 영역이 없습니다.")
    elif page["slug"] in LANDING_JSONLD_FAQ_SLUGS and pageno == 1:
        if faq_count != 3:
            raise SystemExit(f"[검증 실패] {page['slug']}: FAQPage(JSON-LD 전용) 문항이 3개여야 하는데 {faq_count}개입니다.")
        if 'class="qa"' in text:
            raise SystemExit(f"[검증 실패] {page['slug']}: JSON-LD 전용 FAQ인데 화면에 자주 묻는 질문 영역이 생겼습니다.")
    elif pageno > 1 and faq_count:
        raise SystemExit(f"[검증 실패] {label}: 분할 페이지에는 FAQPage를 반복하지 않습니다.")
    # AEO 2줄 Q&A 요약 — 대상 4종(giftcard·naverpay·no-login·survey)은 1페이지 상단에만 질문 2줄
    if page["slug"] in AEO_QA_SLUGS and pageno == 1:
        if 'class="aeo-qa"' not in text or text.count('class="aeo-q"') != 2:
            raise SystemExit(f"[검증 실패] {label}: AEO 2줄 Q&A 요약 블록이 없습니다.")
        if text.find('class="aeo-qa"') > text.find('class="list-head"'):
            raise SystemExit(f"[검증 실패] {label}: AEO Q&A 요약이 목록 위(1페이지 상단)에 있지 않습니다.")
    elif page["slug"] in AEO_QA_SLUGS and pageno > 1:
        if 'class="aeo-qa"' in text:
            raise SystemExit(f"[검증 실패] {label}: 분할 페이지에는 AEO Q&A 요약을 넣지 않습니다.")
    n = text.count('<article class="card"')
    if n != expected_cards:
        raise SystemExit(f"[검증 실패] {page['slug']}: SSR 카드 {n}개 ≠ 필터된 이벤트 {expected_cards}건")
    assert_card_title_links(text, expected_cards, label)
    if page["slug"] in PAGINATED_LANDING_SLUGS:
        if '--ic-gift:' not in text:
            raise SystemExit(f"[검증 실패] {label}: 경량 카드 아이콘 CSS(CARD_ICON_CSS)가 없습니다.")
        for block in re.findall(r'<article class="card[ "].*?</article>', text, flags=re.S):
            if "<svg" in block:
                raise SystemExit(f"[검증 실패] {label}: 경량 카드에 인라인 SVG가 남아 있습니다.")
    for needle in (
        f'<link rel="canonical" href="{url}">',
        f'<meta property="og:url" content="{url}">',
        f'<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">',
        f'<meta property="og:title" content="',
        f'<meta property="og:image" content="{landing_og_image(page)}">',
        '<h1 class="brand">',
        'class="cat-nav"',
        'href="/"',
        "/api/click",
        'data-click-id=',
    ):
        if needle not in text:
            raise SystemExit(f"[검증 실패] {page['slug']}: 필수 요소가 없습니다: {needle}")
    assert_no_partner_modal(text, label)
    if page["slug"] in LANDING_LONG_META_SLUGS and pageno == 1:
        assert_meta_description(
            text,
            label,
            max_len=HUB_META_DESC_MAX_CHARS,
            min_len=HUB_META_DESC_MIN_CHARS,
        )
    else:
        assert_meta_description(text, label)
    assert_site_footer(text, label)
    # 전체 페이지 통일 UX: 상단 페이지 공유(#shareBtn) + 카드마다 공유 아이콘(.card-share-btn) + '자세히 보기' 버튼 없음
    if 'id="shareBtn"' not in text or 'class="share-btn"' not in text:
        raise SystemExit(f"[검증 실패] {page['slug']}: 상단 페이지 공유 버튼(#shareBtn)이 없습니다.")
    if '#glyph-share' not in text or '#glyph-check' not in text:
        raise SystemExit(f"[검증 실패] {page['slug']}: 공유 아이콘 심볼(#glyph-share/#glyph-check)가 없습니다.")
    share_count = text.count('class="card-share-btn"')
    if share_count != expected_cards:
        raise SystemExit(f"[검증 실패] {page['slug']}: 카드 공유 버튼 {share_count}개 ≠ 카드 {expected_cards}개")
    if 'data-share-id=' not in text and expected_cards:
        raise SystemExit(f"[검증 실패] {page['slug']}: 카드 공유 버튼에 data-share-id가 없습니다.")
    if "자세히 보기" in text:
        raise SystemExit(f"[검증 실패] {page['slug']}: 카드에 '자세히 보기' 버튼이 남아 있습니다.")
    if f'var SHARE_URL = "{url}";' not in text:
        raise SystemExit(f"[검증 실패] {page['slug']}: 페이지 공유 주소가 canonical과 다릅니다.")
    if 'class="back-link" href="/"' not in text or "← 이벤트 전체 보기" not in text:
        raise SystemExit(f"[검증 실패] {page['slug']}: 상단 뒤로가기 링크(.back-link)가 없습니다.")
    if 'font-weight: 700; color: #8A5325;' not in text:
        raise SystemExit(f"[검증 실패] {page['slug']}: 뒤로가기 링크(.back-link)가 N1 accent(#8A5325) 굵은 글씨가 아닙니다.")
    n_int_toggle = text.count('<button class="toggle" type="button" data-toggle="interest"')
    n_done_toggle = text.count('<button class="toggle" type="button" data-toggle="done"')
    if n_int_toggle != expected_cards or n_done_toggle != expected_cards:
        raise SystemExit(f"[검증 실패] {page['slug']}: 카드 관심/완료 토글({n_int_toggle}/{n_done_toggle})이 카드 수({expected_cards})와 다릅니다.")
    if 'id="glyph-bookmark"' not in text or "eventhub." not in text:
        raise SystemExit(f"[검증 실패] {page['slug']}: 관심/완료 토글 아이콘·저장 키(eventhub.)가 없습니다.")
    # 정적 분할 페이지 이동(.pager) — 모든 페이지 번호 링크 + 이전/다음(rel=prev/next)
    if total_pages > 1:
        pm = re.search(r'<nav class="pager"[^>]*>(.*?)</nav>', text, flags=re.S)
        if not pm:
            raise SystemExit(f"[검증 실패] {label}: 페이지 이동(.pager)이 없습니다.")
        pager_inner = pm.group(1)
        for p in range(1, total_pages + 1):
            if p == pageno:
                if 'aria-current="page"' not in pager_inner:
                    raise SystemExit(f"[검증 실패] {label}: 현재 페이지 표시(aria-current)가 없습니다.")
            else:
                want_href = page["path"] if p == 1 else f"{page['path']}page/{p}/"
                if f'href="{want_href}"' not in pager_inner:
                    raise SystemExit(f"[검증 실패] {label}: 페이지 이동에 {p}페이지 링크({want_href})가 없습니다.")
        if pageno < total_pages and 'rel="next"' not in pager_inner:
            raise SystemExit(f"[검증 실패] {label}: 다음 페이지(rel=next) 링크가 없습니다.")
        if pageno > 1 and 'rel="prev"' not in pager_inner:
            raise SystemExit(f"[검증 실패] {label}: 이전 페이지(rel=prev) 링크가 없습니다.")
    elif 'class="pager"' in text:
        raise SystemExit(f"[검증 실패] {label}: 단일 페이지에 .pager가 들어 있습니다.")
    # /sns/ 정렬 토글(추천순 · 마감순 · 당첨 많은 순) — SSR 추천순 + 카드별 data-winners(JS 재정렬용)
    if page["slug"] == "sns":
        for needle in (
            'class="sns-sort"',
            'data-sns-sort="reco" aria-pressed="true">추천순',
            'data-sns-sort="deadline" aria-pressed="false">마감순',
            'data-sns-sort="win" aria-pressed="false">당첨 많은 순',
            "background: #37352F; color: #FFFFFF;",
            "background: #EFEFED; color: #37352F;",
            "data-sns-list",
            "id=\"snsSortLabel\"",
        ):
            if needle not in text:
                raise SystemExit(f"[검증 실패] {label}: /sns/ 정렬 토글 필수 요소가 없습니다: {needle}")
        if text.count(" data-winners=") != expected_cards:
            raise SystemExit(f"[검증 실패] {label}: /sns/ 카드 data-winners {text.count(' data-winners=')}개 ≠ 카드 {expected_cards}개")
    m_sum = re.search(r'<section class="summary"[^>]*>(.*?)</section>', text, re.S)
    if page.get("summary") == "survey" and pageno == 1:
        for needle in ('class="summary"', "로그인 없이 참여할 수 있는 공공기관"):
            if needle not in text:
                raise SystemExit(f"[검증 실패] survey: 핵심 요약에 필수 문구가 없습니다: {needle}")
        if expected_cards and "가장 많은 보상 유형은" not in text:
            raise SystemExit("[검증 실패] survey: 핵심 요약에 유형 요약이 없습니다.")
        if not m_sum:
            raise SystemExit("[검증 실패] survey: 핵심 요약 섹션이 없습니다.")
        for link in ('href="/month/2027-01/"', 'href="/deadline/"', 'href="/no-login/"'):
            if link not in m_sum.group(1):
                raise SystemExit(f"[검증 실패] survey: 핵심 요약에 내부링크가 없습니다: {link}")
    elif page.get("summary") == "month" and pageno == 1:
        if not m_sum:
            raise SystemExit("[검증 실패] month-2027-01: 핵심 요약 섹션이 없습니다.")
        block = m_sum.group(1)
        for need in ("무로그인", "오늘 마감", 'href="/survey/"', 'href="/quiz/"', 'href="/deadline/"'):
            if need not in block:
                raise SystemExit(f"[검증 실패] month-2027-01: 핵심 요약에 '{need}'가 없습니다.")


# ────────────────────────────── 7) AEO 질문형 가이드 (/guide/) ──────────────────────────────


def guide_numbers(counts: dict[str, int], stats: dict) -> dict:
    return {
        "active": stats["active"],
        "nologin": counts["no-login"],
        "today_close": stats["today_close"],
        "soon": stats["soon"],
        "highwin": stats["highwin"],
        "survey": counts["survey"],
        "coffee": counts["coffee"],
        "voucher": counts["voucher"],
        "deadline": counts["deadline"],
        "big": counts["big"],
        "sns": counts["sns"],
    }


def guide_faq_items(n: dict) -> list[tuple[str, str]]:
    """자주 묻는 질문 3문항 — 화면 표시 HTML과 FAQPage JSON-LD가 같은 문장을 쓴다."""
    return [
        (
            "로그인 없이 기프티콘을 받을 수 있나요?",
            f"네. 피넛Pick에 수록된 진행 중 이벤트 {n['active']}건 중 {n['nologin']}건이 "
            "로그인·본인인증 없이 참여하는 무로그인 이벤트입니다. 성함, 휴대폰 번호 등 "
            "경품 발송에 필요한 정보만 입력하면 응모할 수 있습니다.",
        ),
        (
            "공공기관 설문 기프티콘 이벤트는 어디에서 찾나요?",
            '<a href="/survey/">공공기관 설문 기프티콘 이벤트 모음</a>에서 진행 중인 '
            f"설문조사·만족도 조사·투표·수요조사 이벤트 {n['survey']}건을 마감 임박순으로 볼 수 있습니다. "
            "카드의 '바로 참여하기'를 누르면 각 기관의 설문 페이지로 이동합니다.",
        ),
        (
            "당첨 발표는 어떻게 확인하나요?",
            "당첨자는 기관이 개별 문자나 홈페이지 공지로 발표합니다. 이벤트 카드에 표시된 "
            "'발표' 날짜와 원 게시처 공고를 함께 확인하세요.",
        ),
    ]


def build_guide_jsonld(n: dict, faq: list[tuple[str, str]], today: date) -> str:
    url = GUIDE_URL
    faq_entities = [
        {
            "@type": "Question",
            "name": q,
            "acceptedAnswer": {"@type": "Answer", "text": re.sub(r"<[^>]+>", "", a)},
        }
        for q, a in faq
    ]
    data = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Article",
                "@id": url + "#article",
                "headline": GUIDE_PAGE["h1"],
                "description": GUIDE_PAGE["description"],
                "url": url,
                "inLanguage": "ko-KR",
                "datePublished": GUIDE_PUBLISHED,
                "dateModified": today.isoformat(),
                "mainEntityOfPage": {"@id": url + "#webpage"},
                "isPartOf": {"@id": SITE + "/#website"},
                "author": {"@id": SITE + "/#organization"},
                "publisher": {"@id": SITE + "/#organization"},
                "about": [{"@type": "Thing", "name": x} for x in GUIDE_PAGE["about"]],
                "significantLink": [
                    SITE + "/",
                    SITE + "/survey/",
                    SITE + "/no-login/",
                    SITE + "/deadline/",
                    SITE + "/coffee/",
                    SITE + "/voucher/",
                    SITE + "/big/",
                    SITE + "/sns/",
                    SITE + "/events.json",
                    SITE + "/llms.txt",
                ],
                "mainEntity": {"@id": url + "#faq"},
            },
            {
                "@type": "WebPage",
                "@id": url + "#webpage",
                "url": url,
                "name": GUIDE_PAGE["title"],
                "description": GUIDE_PAGE["description"],
                "inLanguage": "ko-KR",
                "dateModified": today.isoformat(),
                "isPartOf": {"@id": SITE + "/#website"},
                "breadcrumb": {"@id": url + "#breadcrumb"},
                "primaryImageOfPage": {"@type": "ImageObject", "url": SITE + "/og-image.png?v=9"},
            },
            {
                "@type": "BreadcrumbList",
                "@id": url + "#breadcrumb",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
                    {"@type": "ListItem", "position": 2, "name": GUIDE_PAGE["crumb"], "item": url},
                ],
            },
            {
                "@type": "FAQPage",
                "@id": url + "#faq",
                "name": "피넛Pick 자주 묻는 질문",
                "mainEntity": faq_entities,
            },
        ],
    }
    data["@graph"].append(site_org_node())
    return json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")


def build_guide_html(counts: dict[str, int], stats: dict, now: datetime, today: date) -> str:
    page = GUIDE_PAGE
    url = GUIDE_URL
    date_label = f"{today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"
    n = guide_numbers(counts, stats)
    meta_desc = fit_meta_description(
        page.get("meta_description") or page["description"],
        max_chars=HUB_META_DESC_MAX_CHARS,
        target_chars=HUB_META_DESC_MAX_CHARS,
    )
    if not (HUB_META_DESC_MIN_CHARS <= len(meta_desc) <= HUB_META_DESC_MAX_CHARS):
        raise SystemExit(
            f"[검증 실패] /guide/: meta description이 {len(meta_desc)}자로 {HUB_META_DESC_MIN_CHARS}~{HUB_META_DESC_MAX_CHARS}자 범위를 벗어났습니다: {meta_desc}"
        )
    faq = guide_faq_items(n)
    faq_html = "\n".join(f'        <h3>{esc(q)}</h3>\n        <p>{a}</p>' for q, a in faq)
    jsonld = build_guide_jsonld(n, faq, today)

    dau_script = dau_track_script("other")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(page["title"])}</title>
<meta name="description" content="{esc(meta_desc)}">
<meta name="keywords" content="{esc(page["keywords"])}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{url}">
<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(page["title"])}">
<meta property="og:description" content="{esc(meta_desc)}">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{SITE}/og-image.png?v=9">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="피넛Pick · 무로그인 기프티콘 이벤트 모음">
<meta property="article:modified_time" content="{today.isoformat()}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(page["title"])}">
<meta name="twitter:description" content="{esc(meta_desc)}">
<meta name="twitter:image" content="{SITE}/og-image.png?v=9">
<meta name="theme-color" content="#F7F6F3">
{ICON_LINKS_HTML}
<style>{LANDING_CSS}{GUIDE_EXTRA_CSS}</style>
<script type="application/ld+json">
{jsonld}
</script>
</head>
<body>
{SPRITE_SVG}
<main class="wrap">

  <header class="top">
    <div>
      <p class="crumb"><a href="../">피넛Pick</a> › <span>{esc(page["crumb"])}</span></p>
      <h1 class="brand">{esc(page["h1"])}</h1>
    </div>
    <p class="today">{date_label} 갱신</p>
  </header>

  <nav class="cat-nav" aria-label="카테고리별 이벤트">
{site_nav_html("guide")}
  </nav>

  <div class="stat-chips" aria-label="현재 현황">
    <span>진행 중<strong>{n["active"]}건</strong></span>
    <span>무로그인<strong>{n["nologin"]}건</strong></span>
    <span>오늘 마감<strong>{n["today_close"]}건</strong></span>
    <span>공공기관 설문<strong>{n["survey"]}건</strong></span>
  </div>

  <article class="prose">
    <section>
      <h2>로그인 없이 기프티콘 주는 설문·퀴즈 이벤트는 어디서 찾나요?</h2>
      <p class="answer">피넛Pick에서는 {date_label} 기준 진행 중인 기프티콘 이벤트 <strong>{n["active"]}건</strong>을 모아 두었고, 이 중 <strong>{n["nologin"]}건</strong>이 로그인·본인인증 없이 바로 참여하는 무로그인 이벤트입니다. 오늘 마감은 <strong>{n["today_close"]}건</strong>, 3일 안에 끝나는 이벤트는 <strong>{n["soon"]}건</strong>이며, 공공기관·지자체 설문 기프티콘만 따로 모은 <a href="../survey/">공공기관 설문 이벤트 페이지</a>에는 <strong>{n["survey"]}건</strong>이 올라와 있습니다.</p>
      <p>무로그인 이벤트는 기관 홈페이지나 폼 링크를 열어 성함·휴대폰 번호처럼 경품 발송에 필요한 최소한의 정보만 입력하면 참여할 수 있습니다. 로그인 없이 참여할 수 있는 공고만 모은 <a href="../no-login/">무로그인 이벤트 모음</a>에서 마감 임박순으로 확인할 수 있고, 커피 쿠폰은 <a href="../coffee/">커피·음료 무료 기프티콘</a>, 모바일 상품권과 포인트는 <a href="../voucher/">상품권·포인트 이벤트</a> 페이지에서 나눠 볼 수 있습니다.</p>
    </section>

    <section>
      <h2>공공기관 설문·만족도 조사 이벤트 참여 시 꼭 확인할 것 3가지</h2>
      <p class="answer">설문형 기프티콘 이벤트는 응답 시간이 5~10분 정도입니다. 아래 세 가지만 먼저 확인하면 마감을 놓치거나 조건을 빠뜨리는 일을 줄일 수 있습니다.</p>
      <ol class="points">
        <li><strong>마감일과 마감 시각</strong> — 공고마다 마감일이 다르고, 정해진 시각(예: 12:00, 18:00)까지인 이벤트도 있습니다. 마감 시각이 지나면 목록에서 자동으로 빠지니 <a href="../deadline/">오늘·3일 내 마감 이벤트</a>부터 확인하세요.</li>
        <li><strong>당첨 발표일과 발표 방법</strong> — 발표일은 공고마다 다르며, 개별 문자나 기관 홈페이지 공지로 알려 주는 경우가 많습니다. 이벤트 카드의 '발표' 날짜를 확인하고, 발표일이 지난 뒤에는 원 게시처 공고에서 당첨자를 확인하세요.</li>
        <li><strong>필수 동의 항목만 체크</strong> — 개인정보 수집·이용 동의는 경품 발송에 꼭 필요한 항목만 확인하고, 광고성 정보(마케팅) 수신 동의는 선택 항목인 경우가 많으니 꼭 필요하지 않다면 체크하지 않아도 참여할 수 있습니다.</li>
      </ol>
      <p class="tip">응답을 제출한 뒤에는 '참여 완료' 화면이 떴는지 한 번 더 확인하세요. 같은 기관에서 비슷한 설문을 여러 개 진행하는 경우 중복 당첨이 제한될 수 있습니다.</p>
    </section>

    <section>
      <h2>오늘 마감·당첨 인원 많은 이벤트부터 보는 추천 루틴</h2>
      <p class="answer">하루 5분이면 충분합니다. 아래 순서대로 보면 놓치기 쉬운 마감 이벤트와 당첨 확률이 높은 공고를 먼저 챙길 수 있습니다.</p>
      <ol class="points">
        <li><a href="../deadline/">오늘·3일 내 마감</a> — 지금 {n["deadline"]}건. 그중 오늘 마감 {n["today_close"]}건부터 확인하세요.</li>
        <li><a href="../">전체 이벤트</a> — <a href="../big/">당첨 50명+ 대형 이벤트</a>({n["big"]}건)에서 당첨 인원 50명 이상 공고만 추려볼 수 있습니다.</li>
        <li><a href="../coffee/">커피·음료</a> ({n["coffee"]}건) · <a href="../voucher/">상품권·포인트</a> ({n["voucher"]}건) — 받고 싶은 보상으로 좁혀 보세요.</li>
        <li><a href="../survey/">공공기관 설문 기프티콘</a> ({n["survey"]}건) · <a href="../no-login/">무로그인 이벤트</a> ({n["nologin"]}건) · <a href="../sns/">SNS·앱·로그인 이벤트</a> ({n["sns"]}건) — 참여 방식으로 좁혀 보세요.</li>
      </ol>
    </section>

    <section>
      <h2>자주 묻는 질문</h2>
      <div class="faq">
{faq_html}
      </div>
    </section>
  </article>

  <nav class="more" aria-label="다른 페이지">
    <h2>이벤트 페이지 바로가기</h2>
    <ul>
      <li><a href="../">피넛Pick 전체 이벤트 ({n["active"]}건)</a></li>
      <li><a href="../deadline/">오늘·3일 내 마감 임박 ({n["deadline"]}건)</a></li>
      <li><a href="../coffee/">커피·음료 무료 기프티콘 ({n["coffee"]}건)</a></li>
      <li><a href="../voucher/">상품권·포인트·네이버페이 ({n["voucher"]}건)</a></li>
      <li><a href="../no-login/">로그인 0번 무로그인 ({n["nologin"]}건)</a></li>
      <li><a href="../survey/">공공기관 설문 기프티콘 ({n["survey"]}건)</a></li>
      <li><a href="../big/">당첨 50명+ 대형 이벤트 ({n["big"]}건)</a></li>
      <li><a href="../sns/">SNS·앱·로그인 이벤트 ({n["sns"]}건)</a></li>
    </ul>
  </nav>

  {site_footer_html()}

</main>
{dau_script}
</body>
</html>
"""


def validate_guide_html(text: str, today: date) -> None:
    hub_cta.assert_alert_sheet(text, "/guide/")
    gm = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    guide_title = html.unescape(gm.group(1)) if gm else ""
    if guide_title != GUIDE_PAGE["title"] or len(guide_title) > MAX_NAVER_TITLE_CHARS:
        raise SystemExit(f"[검증 실패] /guide/: <title>이 예상과 다르거나 40자를 넘습니다: {guide_title!r}")
    if not guide_title.endswith(LANDING_TITLE_SUFFIX):
        raise SystemExit(f"[검증 실패] /guide/: <title>에 ' | 피넛Pick' 접미사가 없습니다: {guide_title!r}")
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', text, flags=re.S)
    if not blocks:
        raise SystemExit("[검증 실패] guide: JSON-LD 블록이 없습니다.")
    types: set[str] = set()
    faq_count = 0
    for i, b in enumerate(blocks, 1):
        try:
            obj = json.loads(b)
        except json.JSONDecodeError as e:
            raise SystemExit(f"[검증 실패] guide JSON-LD #{i} 파싱 오류: {e}")
        for node in obj.get("@graph", [obj]):
            t = node.get("@type")
            if isinstance(t, str):
                types.add(t)
            if t == "FAQPage":
                faq_count = len(node.get("mainEntity") or [])
    for need in ("Article", "BreadcrumbList", "FAQPage"):
        if need not in types:
            raise SystemExit(f"[검증 실패] guide: {need} JSON-LD가 없습니다.")
    if faq_count != 3:
        raise SystemExit(f"[검증 실패] guide: FAQ 문항이 3개여야 하는데 {faq_count}개입니다.")
    h2s = re.findall(r"<h2>(.*?)</h2>", text)
    for h in (
        "로그인 없이 기프티콘 주는 설문·퀴즈 이벤트는 어디서 찾나요?",
        "공공기관 설문·만족도 조사 이벤트 참여 시 꼭 확인할 것 3가지",
        "오늘 마감·당첨 인원 많은 이벤트부터 보는 추천 루틴",
        "자주 묻는 질문",
    ):
        if h not in h2s:
            raise SystemExit(f"[검증 실패] guide: 질문형 H2가 없습니다: {h}")
    for needle in (
        f'<link rel="canonical" href="{GUIDE_URL}">',
        f'<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">',
        '<h1 class="brand">',
        f'"dateModified": "{today.isoformat()}"',
        'href="../deadline/"',
        'href="../coffee/"',
        'href="../voucher/"',
        'href="../survey/"',
        'href="../no-login/"',
        'href="../big/"',
        'href="../sns/"',
    ):
        if needle not in text:
            raise SystemExit(f"[검증 실패] guide: 필수 요소가 없습니다: {needle}")
    assert_meta_description(text, "/guide/", max_len=HUB_META_DESC_MAX_CHARS, min_len=HUB_META_DESC_MIN_CHARS)
    assert_site_footer(text, "/guide/")
    assert_no_partner_modal(text, "/guide/")


# ────────────────────────────── 검증 ──────────────────────────────


def validate_index_html(text: str, expected_cards: int, root: Path | None = None) -> None:
    hub_cta.assert_alert_sheet(text, "index.html")
    # 1) JSON-LD 블록이 모두 유효한 JSON인지
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', text, flags=re.S)
    if len(blocks) < 2:
        raise SystemExit("[검증 실패] JSON-LD 블록이 2개 이상이어야 합니다.")
    for i, b in enumerate(blocks, 1):
        try:
            json.loads(b)
        except json.JSONDecodeError as e:
            raise SystemExit(f"[검증 실패] JSON-LD #{i} 파싱 오류: {e}")

    # 1-0) Organization JSON-LD(#organization) — 공식 채널 sameAs(텔레그램·X·카카오 오픈채팅)가 정확히 들어있는지
    org_nodes = []
    for b in blocks:
        obj = json.loads(b)
        for node in obj.get("@graph", [obj]):
            if isinstance(node, dict) and node.get("@type") == "Organization" and node.get("@id") == SITE + "/#organization":
                org_nodes.append(node)
    if len(org_nodes) != 1:
        raise SystemExit(f"[검증 실패] index.html: Organization(#organization) 노드가 정확히 1개여야 하는데 {len(org_nodes)}개입니다.")
    if org_nodes[0].get("sameAs") != ORG_SAME_AS:
        raise SystemExit(f"[검증 실패] index.html: Organization sameAs가 공식 채널 목록과 다릅니다: {org_nodes[0].get('sameAs')!r}")

    # 1-1) meta description 길이(95~115자)와 og/twitter description 일치
    assert_meta_description(text, "index.html", max_len=HUB_META_DESC_MAX_CHARS, min_len=HUB_META_DESC_MIN_CHARS)
    # 2027-01-02: 메인 H1은 비어 있지 않고 '기프티콘 이벤트'를 포함해야 한다(로고 alt + 보이는 부제목)
    m_h1 = re.search(r'<h1 class="brand">(.*?)</h1>', text, flags=re.S)
    h1_plain = re.sub(r'<[^>]+>', '', m_h1.group(1)).strip() if m_h1 else ""
    if not h1_plain or "기프티콘 이벤트" not in h1_plain:
        raise SystemExit(f"[검증 실패] index.html: <h1>이 비었거나 '기프티콘 이벤트'가 없습니다: {h1_plain!r}")

    # 1-2) A안 <title>(≤40자)과 og:title·twitter:title 일치 (2026-12-28 승인)
    m_title = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    title_text = html.unescape(m_title.group(1)) if m_title else ""
    if title_text != INDEX_TITLE:
        raise SystemExit(f"[검증 실패] index.html: <title>이 A안과 다릅니다: {title_text!r}")
    if len(title_text) > MAX_NAVER_TITLE_CHARS:
        raise SystemExit(f"[검증 실패] index.html: <title>이 {MAX_NAVER_TITLE_CHARS}자를 넘습니다 ({len(title_text)}자): {title_text}")
    if not title_text.endswith(" | 피넛Pick"):
        raise SystemExit(f"[검증 실패] index.html: <title>에 ' | 피넛Pick' 접미사가 없습니다: {title_text!r}")
    for pat, prop in (
        (r'<meta property="og:title" content="([^"]*)">', "og:title"),
        (r'<meta name="twitter:title" content="([^"]*)">', "twitter:title"),
    ):
        mt = re.search(pat, text)
        if not mt or html.unescape(mt.group(1)) != title_text:
            raise SystemExit(f"[검증 실패] index.html: {prop}이 <title>과 다릅니다.")
    # 메인 meta description에 브랜드 한글+영문 표기 `피넛Pick(peanutpick.com)` 포함(동명이인 분리)
    mdesc = re.search(r'<meta name="description" content="([^"]*)">', text)
    if not mdesc or INDEX_BRAND not in html.unescape(mdesc.group(1)):
        raise SystemExit("[검증 실패] index.html: meta description에 '피넛Pick(peanutpick.com)' 표기가 없습니다.")
    # 2027-01-02 저녁: 고검색량 키워드가 메인 제목·설명에 그대로 들어갔는지 고정 검증
    for kw in INDEX_TITLE_KEYWORDS:
        if kw not in title_text:
            raise SystemExit(f"[검증 실패] index.html: <title>에 '{kw}' 키워드가 없습니다: {title_text!r}")
    for kw in INDEX_DESC_KEYWORDS:
        if kw not in html.unescape(mdesc.group(1)):
            raise SystemExit(f"[검증 실패] index.html: meta description에 '{kw}' 키워드가 없습니다: {html.unescape(mdesc.group(1))}")

    # 1-3) GEO — AI 에이전트 자동 발견 링크(표준 alternate 태그)
    for alt in (
        '<link rel="alternate" type="text/markdown" title="llms.txt" href="https://peanutpick.com/llms.txt">',
        '<link rel="alternate" type="text/markdown" title="SKILL.md" href="https://peanutpick.com/SKILL.md">',
        '<link rel="alternate" type="application/json" title="events.json" href="https://peanutpick.com/events.json">',
    ):
        if alt not in text:
            raise SystemExit(f"[검증 실패] index.html: AI 에이전트 발견 링크가 없습니다: {alt}")

    # 2) SSR 카드 개수
    m = re.search(r"<!-- SSR_EVENTS_START -->(.*?)<!-- SSR_EVENTS_END -->", text, flags=re.S)
    if not m:
        raise SystemExit("[검증 실패] SSR_EVENTS 마커를 찾을 수 없습니다.")
    n = m.group(1).count('<article class="card"')
    if n != expected_cards:
        raise SystemExit(f"[검증 실패] SSR 카드 {n}개 ≠ 진행 중 이벤트 {expected_cards}건")
    assert_card_title_links(m.group(1), expected_cards, "index.html")

    # 2-1) SSR 카드 순서 검증 (2027-01-02): 공식(pinned) 최상단 고정(둘 이상이면 마감 임박순) → 그 밖은 허들 낮은 순(HOW_RANK) → 마감 임박순
    card_blocks = re.findall(r'<article class="card"[ >].*?</article>', m.group(1), flags=re.S)
    card_pairs = []
    for cb in card_blocks:
        cid_m = re.search(r'data-id="([^"]+)"', cb)
        dt_m = re.search(r'<time datetime="([^"]+)"', cb)
        how_m = re.search(r'<span class="pill how"><i class="pdot"></i>([^<]+)</span>', cb)
        if not cid_m or not dt_m:
            raise SystemExit("[검증 실패] index.html: SSR 카드에서 data-id 또는 마감 시각을 읽지 못했습니다.")
        # 카드 설명글(.note)은 메인·목록 카드에서 전부 제거(2026-12-27 확정) — SSR 카드 .note 0건
        if '<p class="note">' in cb:
            raise SystemExit(
                f"[검증 실패] index.html: 카드 {cid_m.group(1)}에 설명글(.note)이 남아 있습니다(0건이어야 함)"
            )
        card_pairs.append((
            {"id": cid_m.group(1), "how": how_m.group(1) if how_m else "", "pinned": ('class="pill official"' in cb) or ('class="pill invite"' in cb)},
            datetime.fromisoformat(dt_m.group(1)),
        ))
    expected_order = [str(ev.get("id")) for ev, _ in main_list_order(card_pairs)]
    actual_order = [str(ev.get("id")) for ev, _ in card_pairs]
    if actual_order != expected_order:
        for pos, (a, e) in enumerate(zip(actual_order, expected_order), 1):
            if a != e:
                raise SystemExit(f"[검증 실패] index.html: 메인 목록 정렬 순서가 다릅니다. {pos}번째 {a} ≠ 기대 {e}")
        raise SystemExit("[검증 실패] index.html: 메인 목록 정렬 순서(길이)가 다릅니다.")
    ranks = [how_rank(ev) for ev, _ in card_pairs]
    pinned_count = sum(1 for ev, _ in card_pairs if ev.get("pinned") is True)
    if any(ev.get("pinned") is True for ev, _ in card_pairs[pinned_count:]):
        raise SystemExit("[검증 실패] index.html: 공식(pinned) 이벤트가 목록 최상단에 고정되지 않았습니다.")
    pinned_dls = [dl for ev, dl in card_pairs[:pinned_count]]
    if pinned_dls != sorted(pinned_dls):
        raise SystemExit("[검증 실패] index.html: 공식(pinned) 이벤트가 마감 임박순이 아닙니다.")
    rest_ranks = ranks[pinned_count:]
    if rest_ranks != sorted(rest_ranks):
        raise SystemExit("[검증 실패] index.html: 허들 낮은 순(HOW_RANK) 정렬이 아닙니다.")
    for i in range(pinned_count + 1, len(card_pairs)):
        prev_ev, prev_dl = card_pairs[i - 1]
        cur_ev, cur_dl = card_pairs[i]
        if how_rank(prev_ev) == how_rank(cur_ev) and prev_dl > cur_dl:
            raise SystemExit(f"[검증 실패] index.html: 같은 허들 그룹 안 마감 임박순이 아닙니다({prev_ev.get('id')} → {cur_ev.get('id')}).")

    # 3) 인증 태그·기능 문자열이 그대로인지
    # 필터 탭 순서(2027-01-02 확정): 전체 · ⭐ 관심 · 완료 · 미완료 · 로그인 없는 · SNS · 마감 임박 · 당첨 50명+ · 3분 이내 · 최근 마감
    found_tabs = re.findall(r'data-filter="([a-z0-9]+)" aria-pressed="(?:true|false)"', text)
    expected_tabs = ["all", "interest", "done", "undone", "nologin", "sns", "soon", "highwin", "fast", "closed7"]
    if found_tabs != expected_tabs:
        raise SystemExit(f"[검증 실패] index.html: 필터 탭 순서가 다릅니다: {found_tabs}")
    for cnt_id in ("cnt-nologin", "cnt-sns"):
        if f'id="{cnt_id}"' not in text:
            raise SystemExit(f"[검증 실패] index.html: 카운트 배지 {cnt_id}가 없습니다.")
    if "if (filter === 'nologin') return it.ev.how === '무로그인';" not in text:
        raise SystemExit("[검증 실패] index.html: '로그인 없는' 필터 로직이 없습니다.")
    if "로그인X" in text:
        raise SystemExit("[검증 실패] index.html: 옛 라벨 '로그인X'가 남아 있습니다. '로그인 없는'으로 통일해야 합니다.")
    if "state.filter === 'undone' || state.filter === 'done'" not in text:
        raise SystemExit("[검증 실패] index.html: 자동 완료 표시(markDone) 뒤 미완료·완료 목록 재정렬 로직이 없습니다.")
    if "if (filter === 'sns') return it.ev.how === 'SNS';" not in text:
        raise SystemExit("[검증 실패] index.html: SNS 필터 로직이 없습니다.")
    if "if (filter === 'fast') return typeof it.ev.minutes === 'number' && it.ev.minutes <= 3;" not in text:
        raise SystemExit("[검증 실패] index.html: '3분 이내' 필터 로직이 없습니다.")
    if 'data-filter="fast" aria-pressed="false">3분 이내' not in text:
        raise SystemExit("[검증 실패] index.html: '3분 이내' 필터 칩이 없습니다.")
    if "el('span', 'pill time' + (ev.minutes <= 3 ? ' fast' : ''), '약 ' + ev.minutes + '분')" not in text:
        raise SystemExit("[검증 실패] index.html: buildCard()에 소요시간(약 N분) 배지가 없습니다.")
    if ".pill.time.fast { background: #DBEDDB; color: #2E643A; font-weight: 700; }" not in text:
        raise SystemExit("[검증 실패] index.html: 소요시간 배지(3분 이내 초록) 스타일이 없습니다.")
    # 2027-01-03 조건 경고 배지: ⚡는 '⚡ 선착순' 경고 배지(.pill.csoft)에만 허용 — 필터 칩('3분 이내') 등 다른 곳에는 번개표 금지
    visible_lightning = re.sub(r"<script\b[^>]*>.*?</script>", "", text, flags=re.S)
    stray_lightning = visible_lightning.replace('<span class="pill csoft">⚡ 선착순</span>', "")
    if "⚡" in stray_lightning:
        raise SystemExit("[검증 실패] index.html: '⚡ 선착순' 경고 배지 밖에 번개표(⚡)가 들어갔습니다(필터 칩은 순수 텍스트 '3분 이내').")
    # 조건 경고 배지 A(목록 카드) — CSS·buildCard() 규칙·문구가 그대로 있어야 한다
    for cond_needle in (
        ".pill.cwarn { background: #FDECC8; color: #7A4F01; font-weight: 700; }",
        ".pill.csoft { background: #FAEBDD; color: #8A5325; font-weight: 700; }",
        "function condWarnPills(ev)",
        "var cw = condWarnPills(ev);",
        "'⚠ 인증샷'",
        "'⚠ 앱설치'",
        "'⚠ 지역·대상'",
        "'⚡ 선착순'",
    ):
        if cond_needle not in text:
            raise SystemExit(f"[검증 실패] index.html: 조건 경고 배지 요소가 없습니다: {cond_needle}")
    if "var HOW_RANK = { '무로그인': 0, 'SNS': 1, '카카오 로그인': 2, '회원 로그인': 3, '앱': 4, '본인인증': 5 };" not in text:
        raise SystemExit("[검증 실패] index.html: HOW_RANK(허들 순위) 정의가 없습니다.")
    if "arr.sort(howDeadlineCmp);" not in text or "shown = shown.slice().sort(howWinnersCmp);" not in text:
        raise SystemExit("[검증 실패] index.html: HOW_RANK 정렬(howDeadlineCmp/howWinnersCmp) 호출이 없습니다.")
    # 2027-01-03 뒤로가기 스크롤 위치 복원: 경로별 sessionStorage 스냅샷(pp_list_scroll_v1:) + back/forward에서만 복원
    for scroll_needle in (
        "var SCROLL_KEY_PREFIX = 'pp_list_scroll_v1:';",
        "history.scrollRestoration",
        "behavior: 'instant'",
        "function initScrollRestore()",
        "if (!restorePending) saveListScroll(pendingEvId, pendingOff);",
    ):
        if scroll_needle not in text:
            raise SystemExit(f"[검증 실패] index.html: 뒤로가기 스크롤 위치 복원 스크립트가 없습니다: {scroll_needle}")
    # 카드 설명글(.note)은 메인·목록 카드에서 전부 제거(2026-12-27 확정) — SSR·JS 모두 0건
    if '<p class="note">' in text:
        raise SystemExit("[검증 실패] index.html: SSR 카드에 설명글(.note)이 남아 있습니다(0건이어야 함).")
    if "el('p', 'note'" in text or 'el("p", "note"' in text:
        raise SystemExit("[검증 실패] index.html: buildCard()에 카드 설명글(.note) 렌더가 남아 있습니다(0건이어야 함).")
    # 카드 제목 → /e/{id}/ 상세 페이지 링크(2026-12-27 승인 B안 · '자세히' 배지 2026-12-28 제거): JS buildCard()도 SSR과 같은 마크업
    if "titleLink.setAttribute('href', '/e/' + encodeURIComponent(ev.id) + '/');" not in text:
        raise SystemExit("[검증 실패] index.html: buildCard() 제목이 /e/{id}/ 상세 페이지 링크가 아닙니다.")
    if "el('span', 'hint', '자세히')" in text or 'class="hint">자세히' in text:
        raise SystemExit("[검증 실패] index.html: 카드 제목에 '자세히' 배지가 남아 있습니다(0건이어야 함).")
    if "if (ev.note) card.appendChild" in text:
        raise SystemExit("[검증 실패] index.html: 모든 카드에 설명글(.note)을 렌더하는 옛 규칙이 남아 있습니다.")
    for needle in (
        'name="naver-site-verification" content="8fba5618a99e2ce3af8cab6dd6b86180ed9aafe9"',
        '<a href="./big/">당첨 50명+</a>',
        '<a href="./sns/">SNS 이벤트</a>',
        'name="naver-site-verification" content="8e7377c8a9c6701afa1aafd71fc16dfa0ae9e3a6"',
        'name="naver-site-verification" content="14b3e90582c92a65d5d0131285701dad7448ba9b"',
        'name="naver-site-verification" content="bd2ce1df2367202f1242775e04092e9a947d7447"',
        "fetch('/api/visit'",
        "navigator.sendBeacon('/api/click'",
        # 평균 체류시간 익명 집계(/api/dwell): 페이지를 벗어날 때 1회 전송(ch: 'main')
        "navigator.sendBeacon('/api/dwell'",
        "ch: 'main'",
        "data-click-id",
        "localStorage.setItem(storeKey(kind, id), '1')",
        # DAU 익명 카운터(전체 + 채널별, 브라우저당 KST 하루 1회) · 진짜 브라우저의 /api/visit 호출에서 refBy 도 분류
        "tj_dau_global_",
        "tj_dau_ch_",
        "body.g = 1;",
        "body.ch = CH;",
        # 브라우저 JS 페이지뷰(pvBy): 페이지를 열 때마다 { pv: 1, ch: CH } — 서버 HTML GET foodViews 등 크롤러 섞임 대체
        "pv: 1",
        "body.c = 1;",
        # 참여하기 클릭 시 자동 완료 표시(카드의 완료 버튼으로 언제든 해제 가능 · 기존 토글 유지)
        "function markDone(id)",
        "window.tjMarkDone = markDone",
        "window.tjMarkDone(a.getAttribute('data-click-id') || '')",
        # 필터 라벨: 로그인X → 로그인 없는
        'data-filter="nologin" aria-pressed="false">로그인 없는',
        'id="list"',
        # 푸터 2번째 줄 법적·안내 링크 한 줄(소개 · 광고·협업 · 이용약관 · 개인정보처리방침 · etc ▾)
        legal_links_inline(),
        # 필터 탭: 미완료 바로 뒤에 완료(data-filter="done") — 공백 축소(압축) 후에도 통과하도록 \s* 허용
        "if (filter === 'done') return !!state.done[it.ev.id];",
        f'<link rel="icon" href="{ICON_URL_ICO}" sizes="any">',
        f'<link rel="icon" type="image/png" sizes="32x32" href="{ICON_URL_32}">',
        f'<link rel="icon" type="image/png" sizes="48x48" href="{ICON_URL_48}">',
        f'<link rel="icon" type="image/png" sizes="96x96" href="{ICON_URL_96}">',
        f'<link rel="icon" type="image/png" sizes="192x192" href="{ICON_URL_192}">',
        f'<link rel="icon" type="image/png" sizes="512x512" href="{ICON_URL_512}">',
        f'<link rel="apple-touch-icon" href="{APPLE_TOUCH_ICON_URL}" sizes="180x180">',
        f'rel="manifest" href="{MANIFEST_URL}"',
        # 메인 헤더: Peanut Pick 공식 로고(1줄 가로형 투명 PNG) + H1 키워드 부제목 한 줄(높이 변화 없음)
        '<h1 class="brand"><img src="/assets/peanut-pick-logo-h.png" alt="피넛Pick" class="brand-logo" width="493" height="112"><span class="brand-sub">무료 기프티콘 이벤트 모음</span></h1>',
        '.top { display: flex; align-items: center; justify-content: space-between;',
        '.brand-logo { display: block; height: 36px; width: auto; }',
        '<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="https://peanutpick.com/rss.xml">',
        "navigator.serviceWorker.register('/sw.js')",
        # 메인 헤더 우측 상단: '협업 문의' 필 링크(2027-01-02 무료 알림 버튼 → '광고·협업' 교체 뒤 문구를 '협업 문의'로 변경 · Peanut Studio · 기존 공유·앱 설치 버튼 제거)
        '<a class="alert-pill" href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener noreferrer" aria-label="광고 및 협업 문의 (Peanut Studio)">협업 문의</a>',
        # 광고·협업 / Peanut Studio 클릭 익명 집계(2027-01-02 · hub_cta.py 주입): 헤더 필(.alert-pill)=header · 소개 카드(#studio)=about · 푸터=footer → POST /api/studio-click
        "navigator.sendBeacon('/api/studio-click', blob)",
        "if (a.classList && a.classList.contains('alert-pill')) src = 'header';",
        "else if (a.id === 'studio' || (a.closest && a.closest('#studio'))) src = 'about';",
        "var src = 'footer';",
        # 앱 설치 클릭(PWA) 익명 집계: 버튼 클릭 → pwaClick, appinstalled → pwaInstalled
        "navigator.sendBeacon('/api/pwa'",
        "trackPwa('click')",
        "trackPwa('installed')",
        # 우측 상단 공유 버튼 클릭 → shareClick (/api/pwa event=share)
        "trackPwa('share')",
        # iOS/미지원 브라우저 2단계 안내 시트(#installSheet: 모바일 하단 바텀 시트 · PC 중앙 카드 모달)
        'class="install-sheet" id="installSheet" role="dialog" aria-modal="true" aria-labelledby="installSheetTitle"',
        'id="installSheetClose"',
        'id="installSheetOk"',
        'id="installStepsIos"',
        'id="installStepsOther"',
        f'class="install-sheet-icon" src="{APPLE_TOUCH_ICON_URL}"',
        "window.addEventListener('beforeinstallprompt', function (e) {",
        "window.addEventListener('appinstalled', function () {",
    ):
        if needle not in text:
            raise SystemExit(f"[검증 실패] index.html에서 필수 요소가 사라졌습니다: {needle}")

    # 옛 1줄 설치 안내 말풍선(#installHint)은 2단계 안내 시트(#installSheet)로 교체했다
    if "installHint" in text or "install-hint" in text:
        raise SystemExit("[검증 실패] index.html에 옛 1줄 설치 안내(#installHint/.install-hint)가 남아 있습니다. #installSheet로 교체해야 합니다.")

    # 3-0-0) 2027-01-02: 메인 헤더 우측 상단은 '협업 문의' 필 링크 하나만(무료 알림 버튼에서 교체 · 공유·앱 설치 버튼 제거)
    #        + 무료 알림 바텀시트(H안 최종: 시간 칩 오전 08:00·오후 18:00·대화 불가 · 조용함, 카카오·텔레그램 링크)는 그대로 유지
    if 'id="shareBtn"' in text or 'id="installBtn"' in text:
        raise SystemExit("[검증 실패] index.html 메인 헤더에서 공유/앱 설치 버튼(id=\"shareBtn\"·id=\"installBtn\")이 제거되지 않았습니다.")
    # 옛 '무료 알림' 헤더 필 버튼이 되돌아오지 않았는지 가드(#ppAlertSheet 자동 팝업 로직은 hub_cta.py가 그대로 담당)
    if 'id="alertOpenBtn"' in text:
        raise SystemExit("[검증 실패] index.html 메인 헤더에 옛 '무료 알림' 버튼(id=\"alertOpenBtn\")이 남아 있습니다. '협업 문의' 필 링크로 교체해야 합니다.")
    if 'alert-live-dot' in text:
        raise SystemExit("[검증 실패] index.html에 옛 알림 점(.alert-live-dot)이 남아 있습니다. '협업 문의' 필 링크에는 필요 없습니다.")
    # 2027-01-02: 메인 헤더 '협업 문의' 필 클릭은 /api/studio-click 으로 src=header 로 집계한다(헤더 필 1개만 · 중복 집계 0)
    if text.count('class="alert-pill"') != 1:
        raise SystemExit(f"[검증 실패] index.html 메인 헤더 '협업 문의' 필(.alert-pill)이 {text.count('class=\"alert-pill\"')}개입니다(정확히 1개여야 함).")
    # 헤더 필 문구가 옛 '광고·협업'으로 되돌아오지 않았는지 가드(푸터 '광고·협업' 링크는 그대로 두므로 헤더 필 앵커 전체로 확인)
    if 'aria-label="광고 및 협업 문의 (Peanut Studio)">광고·협업</a>' in text:
        raise SystemExit("[검증 실패] index.html 메인 헤더 필 링크 문구가 옛 '광고·협업'으로 되돌아갔습니다. '협업 문의'로 유지해야 합니다.")
    if text.count("navigator.sendBeacon('/api/studio-click', blob)") != 1:
        raise SystemExit("[검증 실패] index.html에 광고·협업 클릭 집계(/api/studio-click) 스크립트가 정확히 1개가 아닙니다.")
    for alert_needle in (
        'class="pp-alert-dim" id="ppAlertSheet" role="dialog" aria-modal="true" aria-labelledby="ppAlertTitle" aria-describedby="ppAlertSub" hidden',
        '>기프티콘 이벤트 5개,<br>하루 두 번 보내드려요</h2>',
        '>로그인 없는 마감 임박 건만 골라 담아 드려요.</p>',
        '<span class="pp-alert-chip">오전 08:00</span>',
        '<span class="pp-alert-chip">오후 18:00</span>',
        '<span class="pp-alert-chip">대화 불가 · 조용함</span>',
        'href="https://open.kakao.com/o/gN6ZyA3i" target="_blank" rel="noopener noreferrer"',
        '카카오톡 공지방 들어가기<small>익명 참여 · 알림만 수신</small>',
        'href="https://t.me/peanutpick" target="_blank" rel="noopener noreferrer"',
        '텔레그램 @peanutpick 구독<small>자동 발송 · 가장 빠름</small>',
        '<button class="pp-alert-btn pp-alert-hide" id="ppAlertHide" type="button">오늘 하루 보지 않기</button>',
        '<button class="pp-alert-btn pp-alert-close" id="ppAlertClose" type="button">닫기</button>',
        "var KEY_UNTIL = 'pp_alert_sheet_hide_until';",
        "var KEY_SEEN = 'pp_alert_sheet_seen';",
        "setTimeout(function () {",
    ):
        if alert_needle not in text:
            raise SystemExit(f"[검증 실패] index.html 무료 알림 바텀시트 요소가 없습니다: {alert_needle}")
    # 옛 시간 칩(07:05/17:00)이 남아 있으면 안 된다(2026-12-29 오전 8시·오후 6시로 확정)
    for old_chip in ('>오전 07:05<', '>오후 17:00<', '>오전 08:30<', '>오후 18:30<'):
        if old_chip in text:
            raise SystemExit(f"[검증 실패] index.html 무료 알림 바텀시트에 옛 시간 칩이 남아 있습니다: {old_chip}")

    # 3-0-1) 푸터 = 딱 2줄 초심플(Peanut Studio / 소개·광고·협업·이용약관·개인정보처리방침 · etc ▾) + 접힌 'etc' 메뉴(16개 SEO 링크).
    if "협업문의" in text or 'class="foot-credit"' in text:
        raise SystemExit("[검증 실패] index.html 푸터에 옛 '협업문의' 줄이 남아 있습니다.")
    if "카테고리 · 가이드" in text:
        raise SystemExit("[검증 실패] index.html 푸터 접힘 라벨이 '카테고리 · 가이드'로 남아 있습니다. 'etc'로 바꿔야 합니다.")
    if legal_links_inline() not in text:
        raise SystemExit("[검증 실패] index.html 푸터에 법적·안내 링크 한 줄(소개·광고·협업·이용약관·개인정보처리방침)이 없습니다.")
    if "privacy.html" in text:
        raise SystemExit("[검증 실패] index.html에 옛 privacy.html 링크가 남아 있습니다. /privacy 로 통일해야 합니다.")
    index_footer_m = re.search(r'<footer class="foot">(.*?)</footer>', text, flags=re.S)
    if not index_footer_m:
        raise SystemExit("[검증 실패] index.html 푸터(<footer class=\"foot\">)가 없습니다.")
    index_footer_html = index_footer_m.group(1)
    if FOOT_BRAND_HTML not in index_footer_html:
        raise SystemExit("[검증 실패] index.html 푸터 첫 줄 Peanut Studio 로고가 없습니다.")
    if f' · <details class="foot-more"><summary>etc</summary>' not in index_footer_html:
        raise SystemExit("[검증 실패] index.html 푸터 2번째 줄에 개인정보처리방침 바로 옆 'etc ▾' 접힘 메뉴가 없습니다.")
    foot_more = re.search(r'<details class="foot-more">(.*?)</details>', index_footer_html, flags=re.S)
    if not foot_more:
        raise SystemExit("[검증 실패] index.html 푸터에 <details class=\"foot-more\">가 없습니다.")
    foot_more_block = foot_more.group(1)
    # 'etc' 안에 카테고리·가이드 16개 SEO 링크가 이 순서대로 모두 있어야 한다.
    expected_foot_links = [
        ("./answers/", "퀴즈 정답"),
        ("./ended/", "마감 아카이브"),
        ("./coffee/", "커피·음료"),
        ("./voucher/", "상품권·포인트"),
        ("./giftcard/", "상품권·기프티콘"),
        ("./naverpay/", "네이버페이"),
        ("./apptech/", "앱테크·쌀먹"),
        ("./deadline/", "마감 임박"),
        ("./no-login/", "무로그인"),
        ("./big/", "당첨 50명+"),
        ("./sns/", "SNS 이벤트"),
        ("./survey/", "공공기관 설문"),
        ("./public/", "공공기관"),
        ("./brand/starbucks/", "스타벅스"),
        ("./brand/baemin/", "배민"),
        ("./brand/oliveyoung/", "올리브영"),
        ("./brand/cvs/", "편의점"),
        ("./month/2027-01/", "2027년 1월"),
        ("./guide/", "무로그인 가이드"),
        ("./hot/", "인기 TOP"),
        ("./calendar/", "마감 캘린더"),
        ("./food/", "오늘의 맛집"),
        ("./issue/", "실시간 이슈"),
        ("./trend/", "실시간 검색어"),
        ("./cafe/", "오늘의 카페·빵집"),
        ("./saju/", "사주·궁합"),
        ("./lotto/", "사주 로또"),
        ("./quiz/", "오늘의 퀴즈 정답"),
        ("./deal/", "오늘의 특가·1+1"),
    ]
    foot_positions = []
    for href, text_label in expected_foot_links:
        needle = f'<a href="{href}">{text_label}</a>'
        pos = foot_more_block.find(needle)
        if pos < 0:
            raise SystemExit(f"[검증 실패] index.html 푸터 'etc' 안에 링크가 없습니다: {needle}")
        foot_positions.append(pos)
    if foot_positions != sorted(foot_positions):
        raise SystemExit("[검증 실패] index.html 푸터 'etc' 링크 순서가 예상과 다릅니다.")
    for banned_footer in ("llms.txt", "events.json", "SKILL.md", "mailto:"):
        if banned_footer in index_footer_html:
            raise SystemExit(f"[검증 실패] index.html 푸터에 {banned_footer} 링크가 있으면 안 됩니다.")

    # 3-0) 쿠팡 파트너스 팝업 모달은 2026-12-27 사용자 승인('쿠팡 빼라')으로 완전 제거 — 모달 마크업·스크립트·링크·문구 0건이어야 한다.
    assert_no_partner_modal(text, "index.html")
    if "🥹" in text:
        raise SystemExit("[검증 실패] index.html에 텍스트 이모지 🥹가 남아 있습니다.")
    if "emoji-tears" in text:
        raise SystemExit(f"[검증 실패] index.html에 옛 글썽글썽 아이콘(emoji-tears)이 {text.count('emoji-tears')}건 남아 있습니다.")
    if "emoji-gift" in text or "/assets/modal-gift.png" in text:
        raise SystemExit("[검증 실패] index.html에 팝업 모달 아이콘(emoji-gift / modal-gift.png)이 남아 있습니다.")
    if "partner-sub" in text:
        raise SystemExit("[검증 실패] 인피드 파트너 카드 부제(.partner-sub)가 남아 있습니다. 삭제해야 합니다.")

    # 3-1) 쿠팡 파트너스 인피드 카드·팝업 모달 모두 제거 — 이벤트 목록(#list) 안에는 이벤트 카드만 있어야 한다.
    list_pos = text.find('<div class="list" id="list"')
    if list_pos < 0:
        raise SystemExit("[검증 실패] 이벤트 목록(#list) 위치를 찾을 수 없습니다.")
    # SSR_EVENTS 블록은 이벤트 목록(#list) 안에 있어야 한다
    if not (list_pos < m.start(1) and re.match(r'\s*</div>', text[m.end():])):
        raise SystemExit("[검증 실패] SSR_EVENTS 블록은 이벤트 목록(#list) 안에 있어야 합니다.")

    ssr = m.group(1)
    aside_count = text.count('<aside class="partner"')
    if aside_count != 0 or 'class="partner"' in text:
        raise SystemExit(
            f"[검증 실패] index.html에 인피드 파트너 카드(<aside class=\"partner\">)가 {aside_count}개 남아 있습니다. 제거해야 합니다."
        )
    if re.search(r'<aside class="partner"', ssr):
        raise SystemExit("[검증 실패] SSR_EVENTS 블록에 인피드 파트너 카드가 남아 있습니다.")
    for banned in (
        "buildPartnerCard",
        "PARTNER_EVERY",
        "PARTNER_MIN",
        "PARTNER_TITLES",
        "PARTNER_CTA",
        "PARTNER_HREF",
        "partner-link",
        "partner-badge",
        "partner-disc",
        "partnerSlot",
        "trackPartner('infeed_click')",
    ):
        if banned in text:
            raise SystemExit(f"[검증 실패] index.html에 제거된 인피드 파트너 관련 코드가 남아 있습니다: {banned}")
    # 옛 팝업 모달 이미지·문구가 index.html에 하나도 남아 있으면 안 된다
    for banned_old in ("emoji-thanks", "/assets/thanks.png", "개발자 응원하기", "압도적 감사", "플랫폼 운영에 큰 힘이 돼요"):
        if banned_old in text:
            raise SystemExit(f"[검증 실패] index.html에 옛 팝업 모달 문구·이미지가 남아 있습니다: {banned_old}")
    if "PARTNER_ICON_THANKS" in text:
        raise SystemExit("[검증 실패] index.html에 옛 인피드 아이콘 상수(PARTNER_ICON_THANKS)가 남아 있습니다.")

    # 4) FAQPage JSON-LD — 메인(/) <head>에 실측 기반 4문항 구조화 데이터만 두고, 화면에 보이는 FAQ UI는 두지 않는다(2026-12-28 지시).
    faq_nodes = []
    for i, b in enumerate(blocks, 1):
        obj = json.loads(b)
        for node in obj.get("@graph", [obj]):
            if isinstance(node, dict) and node.get("@type") == "FAQPage":
                faq_nodes.append(node)
    if len(faq_nodes) != 1:
        raise SystemExit(f"[검증 실패] index.html: FAQPage JSON-LD가 정확히 1개여야 하는데 {len(faq_nodes)}개입니다.")
    questions = faq_nodes[0].get("mainEntity") or []
    if not 3 <= len(questions) <= 4:
        raise SystemExit(f"[검증 실패] index.html: FAQPage 문항이 3~4개여야 하는데 {len(questions)}개입니다.")
    for q in questions:
        if not (q.get("name") and ((q.get("acceptedAnswer") or {}).get("text"))):
            raise SystemExit("[검증 실패] index.html: FAQPage 문항에 질문·답변이 빠졌습니다.")
    visible_html = re.sub(r"<script\b[^>]*>.*?</script>", "", text, flags=re.S)
    if 'class="qa"' in visible_html or "자주 묻는 질문" in visible_html:
        raise SystemExit("[검증 실패] index.html: 메인 화면 본문에 FAQ UI가 생겼습니다(FAQPage는 JSON-LD 전용이어야 함).")


# ────────────────────────────── 8) 개별 이벤트 상세(/e/{id}/) + 마감 아카이브(/ended/) ──────────────────────────────

# 상세·아카이브 페이지 전용 추가 스타일 (LANDING_CSS 뒤에 붙인다)
DETAIL_EXTRA_CSS = """
  .detail { background: var(--card); border-radius: var(--radius-card); padding: 18px 18px 16px; display: flex; flex-direction: column; gap: 11px; }
  .detail .badges { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .detail-title { font-size: 22px; font-weight: 800; line-height: 1.32; letter-spacing: -0.02em; text-wrap: balance; }
  .detail-org { font-size: 13px; color: var(--quiet); }
  .detail-reward { display: flex; align-items: flex-start; gap: 6px; font-size: 15px; font-weight: 700; line-height: 1.45; }
  .detail-reward .glyph { width: 18px; height: 18px; margin-top: 2px; color: var(--quiet); }
  .detail-reward > span { min-width: 0; }
  .detail-list { margin: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: 7px; padding-top: 2px; }
  .detail-row { display: flex; gap: 10px; font-size: 13.5px; line-height: 1.5; }
  .detail-row dt { flex: none; width: 66px; color: var(--quiet); font-weight: 600; }
  .detail-row dd { margin: 0; min-width: 0; font-weight: 600; }
  .detail-note { background: var(--fill); border-radius: var(--radius-part); padding: 10px 12px; font-size: 13px; line-height: 1.55; color: var(--quiet); }
  .detail-cta { display: flex; flex-direction: column; gap: 8px; margin-top: 2px; }
  .detail-cta .btn { width: 100%; min-height: 50px; font-size: 15px; }
  .pill.ended { background: var(--fill); color: var(--quiet); font-weight: 700; }
  /* 2027-01-02 버드 피드백: 원문 출처·확인일 · 개인 초대 안내 · 선착순 조기 마감 안내 (N1 미니멀) */
  .detail-source { display: flex; flex-wrap: wrap; gap: 2px 10px; margin-top: 6px; padding: 0 2px; font-size: 11.5px; line-height: 1.5; color: #787774; }
  .detail-source a { color: inherit; text-decoration: underline; text-underline-offset: 2px; }
  .detail-disclosure { margin-top: 7px; padding: 7px 9px; border-radius: 10px; background: #FAEBDD; color: #8A5325; font-size: 11.5px; font-weight: 600; line-height: 1.45; }
  .firstcome-note { margin-top: 7px; padding: 7px 9px; border-radius: 10px; background: #FDECC8; color: #8A5A17; font-size: 11.5px; font-weight: 700; line-height: 1.45; }
  /* 2027-01-03 조건 경고 스트립(B) — '바로 참여하기' 바로 위 한 줄 */
  .cond-warn-strip { margin-top: 8px; padding: 8px 11px; border-radius: 8px; background: #FFF8E7; border: 1px solid #F3DFAC; color: #7A4F01; font-size: 12.5px; font-weight: 700; line-height: 1.45; }
  .ended-notice .ended-ann { font-weight: 700; color: #8A5325; }
  .ended-box { border-radius: var(--radius-part); background: var(--fill); padding: 11px 13px; display: flex; flex-direction: column; gap: 3px; }
  .ended-box b { font-size: 13.5px; font-weight: 700; color: var(--text); line-height: 1.45; }
  .ended-box span { font-size: 12.5px; color: var(--quiet); line-height: 1.5; }
  /* 상세 상단: ← 이벤트 전체 보기 + 공유 버튼(기존 헤더 .share-btn과 동일한 스타일) */
  .detail-top { align-items: center; }
  .back-link { display: inline-flex; align-items: center; min-height: 32px; font-size: 12.5px; font-weight: 700; color: #8A5325; text-decoration: none; white-space: nowrap; }
  .back-link:hover { color: #8A5325; }
  .detail-crumb { padding: 0 2px; }
  .share-btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 4px;
    min-height: 32px; padding: 0 10px;
    border: 1px solid transparent; border-radius: 999px;
    background: var(--card); color: var(--text);
    font: inherit; font-size: 12.5px; font-weight: 600; white-space: nowrap;
    cursor: pointer; -webkit-user-select: none; user-select: none;
    transition: transform 120ms ease-out, background-color 160ms ease, color 160ms ease, border-color 160ms ease;
  }
  .share-btn:active { transform: scale(.96); }
  .share-btn:focus-visible { outline: 2px solid var(--key); outline-offset: 2px; }
  .share-btn .glyph { width: 14px; height: 14px; }
  .share-btn.is-copied { background: #FFF2EA; color: #C2410C; border-color: #FDBA8C; }
  @media (prefers-reduced-motion: reduce) { .share-btn { transition: none; } }
"""

# 상세 페이지(/e/{id}/) 하단: 2줄 미니멀 푸터(Peanut Studio / 소개·광고·협업·이용약관·개인정보처리방침).
# 2026-12-27 사용자 승인으로 추천 3개 아래의 중복 '🎁 무료 기프티콘도 챙겨가세요' CTA 배너를 제거했다.
DETAIL_FOOT_CSS = """
  /* 푸터 (허브와 같은 2줄 미니멀: Peanut Studio / 소개·광고·협업·이용약관·개인정보처리방침) */
  .foot { gap: 4px; padding: 8px 2px 0; text-align: center; font-size: 12.5px; line-height: 1.55; color: var(--quiet); }
  .foot-brand { margin: 0; line-height: 0; }
  .foot-logo { height: 20px; width: auto; display: block; margin: 0 auto 2px; opacity: .82; }
  .foot a { color: inherit; text-decoration: underline; text-underline-offset: 2px; }
"""

# 상세 페이지(/e/{id}/) 마감(종료) 페이지 상단의 '종료된 이벤트' 안내 스타일.
DETAIL_ENDED_CSS = """
  .ended-notice { display: flex; flex-direction: column; gap: 2px; padding: 10px 12px; border-radius: var(--radius-part); background: var(--fill); }
  .ended-notice b { font-size: 13.5px; font-weight: 800; line-height: 1.45; color: var(--text); }
  .ended-notice span { font-size: 12.5px; line-height: 1.5; color: var(--quiet); }
"""

# 상세 페이지(/e/{id}/) 하단 '지금 같이 많이 보는 것' 믹스 꼬리물기 3장(B안) — 2026-12-29 전 페이지 통일.
# 허브 8종과 같은 공용 부품(hub_cta.MIX_CSS)을 쓰고, 상세 페이지 :root에 없는 강조 토큰만 보충한다.
# 정적 3장 = 마감 1순위 무로그인 1 + 다양한 무로그인 1 + 다른 허브 1 (자기 자신 제외 · ?ref=ev) · 로드 시 JS 랜덤 풀.
DETAIL_MIX_CSS = (
    "  :root { --line: #E9E9E7; --accent: #8A5325; --accent-deep: #8A5325; --accent-soft: #FAEBDD; --accent-ink: #8A5325; }\n"
    + hub_cta.MIX_CSS
)

# /e/{id}/ 상세 카드 컴팩트화(2026-12-29 승인 디자인 · downloads/e_detail_compact_preview.html).
# 모바일 390px 첫 화면에 상단 이벤트 카드 + 하단 '지금 같이 많이 보는 것' 루프 3장이 한눈에 들어오도록
# ① 경로 1줄 말줄임 ② 카드 패딩·타이포 압축 ③ 메타 5줄 → 2×2 박스(+채널은 기관명 옆) ④ 설명 2줄 접기+토글
# ⑤ '바로 참여하기' + 관심 + 완료 한 줄(높이 42px)로 줄인다. /e/ 상세 페이지만 별도로 덧붙이는 CSS.
DETAIL_COMPACT_CSS = """
  main.detail-wrap { gap: 9px; }
  main.detail-wrap > .mix { margin-top: 3px; }
  .detail-crumb { padding: 0 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .detail-compact { padding: 13px 14px; border-radius: 18px; border: 1px solid #E9E9E7; gap: 0; }
  .detail-compact > .ended-notice { gap: 1px; margin-bottom: 6px; padding: 8px 10px; }
  .detail-compact > .ended-notice b { font-size: 12.5px; line-height: 1.4; }
  .detail-compact > .ended-notice span { font-size: 11.5px; line-height: 1.4; }
  .detail-compact .badges { gap: 5px; }
  .detail-compact .pill { padding: 2px 8px; font-size: 11px; }
  .detail-compact .detail-title { margin-top: 7px; font-size: 16px; line-height: 1.28; }
  .detail-compact .detail-org { margin-top: 3px; font-size: 11.5px; line-height: 1.45; }
  .detail-compact .detail-reward { align-items: center; gap: 4px; margin-top: 7px; font-size: 13px; line-height: 1.42; }
  .detail-compact .detail-reward .glyph { width: 15px; height: 15px; margin-top: 0; }
  .detail-meta { display: grid; grid-template-columns: 1fr 1fr; gap: 4px 10px; margin-top: 8px; padding: 8px 10px; background: #F7F6F3; border-radius: 12px; font-size: 12px; line-height: 1.45; }
  .detail-meta > div { display: flex; gap: 4px; min-width: 0; }
  .detail-meta .k { flex: none; color: #787774; }
  .detail-meta .v { min-width: 0; color: #37352F; font-weight: 700; overflow-wrap: anywhere; }
  .detail-meta time { font-weight: inherit; }
  .detail-compact .detail-note { margin-top: 7px; padding: 8px 10px; border-radius: 10px; background: #EFEFED; color: #5F5E5B; font-size: 11.5px; line-height: 1.4; }
  .detail-compact .detail-note.is-clamped { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
  .note-toggle { display: inline-block; margin-top: 4px; padding: 0; border: 0; background: none; color: #787774; font: inherit; font-size: 11px; font-weight: 700; line-height: 1.45; cursor: pointer; }
  .note-toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  .detail-actions { display: flex; align-items: center; gap: 7px; margin-top: 10px; }
  .detail-actions .btn { flex: 1 1 auto; min-width: 0; height: 42px; min-height: 42px; padding: 0 12px; border-radius: 12px; font-size: 13.5px; font-weight: 800; white-space: nowrap; }
  .detail-actions.is-ended .btn { padding: 0 6px; font-size: 12px; line-height: 1.2; white-space: normal; text-align: center; }
  .detail-actions .toggles { flex: none; gap: 6px; }
  .detail-actions .toggle { height: 42px; min-height: 42px; padding: 0 11px; border: 1px solid #E9E9E7; border-radius: 12px; background: #FFF; color: var(--text); font-size: 12px; font-weight: 700; white-space: nowrap; }
  .detail-actions .toggle .glyph { display: none; }
  .detail-actions .toggle[aria-pressed="true"] { border-color: var(--key); background: var(--key); color: var(--on-key); }
"""

# 상세 설명(note) 접기/펼치기 토글 — 5줄 초경량 JS(원본 텍스트는 DOM에 100% 보존 · SEO 손실 0).
DETAIL_NOTE_SCRIPT = r"""<script>
/* ── 상세 안내(note) 2줄 접기 / 펼치기 ── 토글은 텍스트를 바꾸지 않고 클래스만 바꾼다(DOM 원문 보존). */
(function () {
  var btn = document.getElementById('noteToggle');
  var note = document.getElementById('detailNote');
  if (!btn || !note) return;
  btn.addEventListener('click', function () {
    var expanded = !note.classList.toggle('is-clamped');
    btn.setAttribute('aria-expanded', expanded ? 'true' : 'false');
    btn.textContent = expanded ? '접기 ▴' : '상세 안내 펼치기 ▾';
  });
})();
</script>"""

ENDED_EXTRA_CSS = """
  .cta-top { width: 100%; min-height: 50px; font-size: 15px; }
  .pill.ended { background: var(--fill); color: var(--quiet); font-weight: 700; }
  .archive-note { font-size: 12.5px; color: var(--quiet); line-height: 1.55; padding: 0 2px; }
"""



# 쿠팡 파트너스 팝업 모달은 2026-12-27 사용자 승인('쿠팡 빼라')으로 전체 제거했다.
# 모든 생성 HTML에서 모달 관련 마크업·스크립트·링크·문구가 0건인지 검증한다.
PARTNER_MODAL_BANNED = (
    "partnerModal",
    "partner-modal",
    "link.coupang.com",
    "/api/partner",
    "peanutpick_partner_modal",
    "modal-gift.png",
    "오늘의 특별 이벤트도 확인해 보세요",
    "더 큰 혜택 받기",
    "오늘 딱 1번만 떠요",
    "이 포스팅은 쿠팡 파트너스 활동의 일환으로",
)


def assert_no_partner_modal(text: str, label: str) -> None:
    """쿠팡 파트너스 팝업 모달 완전 제거 검증 — 관련 마크업·스크립트·링크가 하나도 남아 있지 않아야 한다."""
    for banned in PARTNER_MODAL_BANNED:
        if banned in text:
            raise SystemExit(f"[검증 실패] {label}: 제거된 쿠팡 파트너스 팝업 모달 관련 요소가 남아 있습니다: {banned}")


def event_detail_url(ev_id) -> str:
    return f"{SITE}{EVENT_DETAIL_PREFIX}{ev_id}/"


def ended_days_ago(ev: dict, today: date) -> int:
    """today - deadline(날짜) 일수. 날짜가 없거나 잘못되면 0."""
    try:
        d = date.fromisoformat(str(ev.get("deadline") or "")[:10])
    except ValueError:
        return 0
    return (today - d).days


def is_detail_indexable(ev: dict, dl: datetime, now: datetime, today: date) -> bool:
    """진행 중이면 True. 마감됐으면 마감 후 30일 이내(today - deadline <= 30일)일 때만 True."""
    if dl >= now:
        return True
    return ended_days_ago(ev, today) <= ARCHIVE_RETENTION_DAYS


def is_archive_visible(ev: dict, today: date) -> bool:
    """/ended/ 기본 목록 노출 여부 — 마감 후 30일 이내."""
    return ended_days_ago(ev, today) <= ARCHIVE_RETENTION_DAYS


def fmt_deadline_text(ev: dict, dl: datetime, today: date) -> str:
    """마감일 표기 — 시간이 있으면 '2026.12.24(목) 18:00', 없으면 '12.24(목)'."""
    if ev.get("deadline_time"):
        return f"{dl.year}.{dl.month:02d}.{dl.day:02d}({WEEKDAYS[dl.weekday()]}) {dl.strftime('%H:%M')}"
    return fmt_short_date(ev.get("deadline"), today)


def fmt_announced(ev: dict, today: date) -> str:
    a = str(ev.get("announced") or "").strip()
    if not a:
        return ""
    try:
        d = date.fromisoformat(a[:10])
    except ValueError:
        return a
    return f"{d.year}.{d.month:02d}.{d.day:02d}({WEEKDAYS[d.weekday()]})"


def detail_description(ev: dict, today: date) -> str:
    """상세 페이지 meta description — 주최·혜택·마감일·참여방식·메모를 간결하게."""
    parts = [ev.get("org"), ev.get("reward"), "마감 " + fmt_short_date(ev.get("deadline"), today), ev.get("how")]
    text = " · ".join(str(p) for p in parts if p)
    note = str(ev.get("note") or "").strip()
    if note:
        text = (text + " — " + note).strip()
    return text[:158].rstrip(" ,·-") or str(ev.get("title") or "피넛Pick 이벤트")


_META_DELIM_PAIRS = (("(", ")"), ("〈", "〉"), ("《", "》"), ("「", "」"), ("『", "』"), ("[", "]"), ("'", "'"), ('"', '"'))


def _meta_balanced_prefix(text: str) -> str:
    """짝이 맞지 않는 여는 괄호·따옴표가 남아 있으면 그 지점 앞까지만 남긴다(잘린 조각 제거)."""
    s = text
    changed = True
    while changed and s:
        changed = False
        for op, cl in _META_DELIM_PAIRS:
            if op == cl:
                if s.count(op) % 2 == 1:
                    s = s[: s.rfind(op)].rstrip()
                    changed = True
            elif s.count(op) > s.count(cl):
                s = s[: s.rfind(op)].rstrip()
                changed = True
    return s.strip(" ,·-—:/+")


def _meta_without_ellipsis(text) -> str:
    """events.json에 '…'·'...'로 잘린 문구가 있어도 말줄임표를 남기지 않고 앞의 완결된 부분만 쓴다."""
    s = " ".join(str(text or "").split())
    m = re.search(r"…|\.\.\.", s)
    if not m:
        return s
    return _meta_balanced_prefix(s[: m.start()].strip())


# ── /e/ 상세 검색 CTR 메타 (2027-01-01 원민호님 "2 진행" · 네이버 첫 색인이 /e/ 상세로 뚫린 직후) ──
#   <title>  45~58자 : 이벤트명 + 경품(짧게) + (자리 되면 참여방식) + ' | 피넛Pick' · 마감 건은 '[마감] ' 접두
#   description 70~110자 : 앞쪽 80자 안에 '경품 · 당첨 인원 · 마감 MM/DD · 참여 방식' 4요소, 뒤에 이벤트명·기관·발표일
#   모든 값은 events.json의 실제 필드(title·reward·winners·deadline·how·type·org·announced…)만 쓴다(없는 정보·과장 금지).
DETAIL_META_DESC_MAX_CHARS = 110   # /e/ 상세 description 표시 문자 기준 상한(일반 페이지 80자와 별도)
DETAIL_META_DESC_MIN_CHARS = 70    # 목표 하한 — 자료가 빈약한 일부 마감 건은 그보다 짧을 수 있다
DETAIL_META_DESC_FRONT_CHARS = 80  # 4요소(경품·당첨·마감·참여방식)가 들어가야 하는 앞쪽 예산
DETAIL_META_DESC_RAW_MAX_CHARS = 140  # 이스케이프(&#x27; 등) 포함 HTML 속성 길이 상한


def _detail_reward_clean(reward) -> str:
    """description·<title>에 쓸 경품 문구 — '…' 절단·끝 '마감'·'미표기' 부연 괄호를 걷어낸다."""
    r = _meta_without_ellipsis(reward)
    r = re.sub(r"\s*마감$", "", r).strip()
    r = re.sub(r"\s*\([^()]*(?:미표기|미공지|미정)[^()]*\)\s*", " ", r).strip()
    r = re.sub(r"\s+", " ", r).strip(" ,·-—:/+")
    if not r or r in ("미표기", "미공지", "미정"):
        return ""
    return r


def _detail_reward_short(seg: str) -> str:
    """경품 문구를 짧게 — 괄호 부연·꼬리 당첨 인원·'참여자 전원'을 떼어낸다."""
    t = re.sub(r"\s*\([^()]*\)\s*", " ", seg).strip()
    t = _reward_without_count(t)
    t = re.sub(r"\s*(?:참여자\s*전원|전원|추첨|선착순|한정)$", "", t).strip()
    return t.strip(" ,·-—:/+")


def _detail_winners_text(ev: dict) -> str:
    """description용 당첨 인원 — 숫자형은 '당첨 N명', 원문 표기(참여자 전원·선착순 200명)는 그대로, 미표기는 솔직하게."""
    w = " ".join(str(ev.get("winners") or "").split())
    if not w or "미표기" in w or "미공지" in w or w == "미정":
        return "당첨 인원 미표기"
    if w == "추첨":
        return "당첨 추첨"
    if re.fullmatch(r"[\d,]+\s*명", w):
        return f"당첨 {w}"
    return w


def _detail_how_text(ev: dict) -> str:
    """참여 방식 — how(무로그인·SNS·회원 로그인…)에 type(댓글·퀴즈·설문…)을 붙여 'SNS 댓글'·'무로그인 설문'으로."""
    how = str(ev.get("how") or "").strip()
    typ = str(ev.get("type") or "").strip()
    if not typ:
        return how
    if not how:
        return typ
    if typ in how:
        return how
    return f"{how} {typ}"


def _detail_deadline_text(ev: dict) -> str:
    """'마감 MM/DD' — 23:59·00:00 같은 종일 마감은 날짜만, 18:00처럼 실제 시각이 있으면 함께."""
    dl = parse_deadline(ev)
    if dl is None:
        return ""
    s = f"마감 {dl.month:02d}/{dl.day:02d}"
    t = str(ev.get("deadline_time") or "").strip()
    if re.fullmatch(r"\d{2}:\d{2}", t) and t not in ("23:59", "00:00", "24:00") and int(t[:2]) <= 23:
        s += f" {t}"
    return s


def _detail_reward_candidates(ev: dict) -> list[str]:
    """description 경품 후보(긴 것 → 짧은 것) — 실제 reward에서만 파생한다."""
    full = _detail_reward_clean(ev.get("reward"))
    if not full:
        return ["혜택 미표기"]
    win = " ".join(str(ev.get("winners") or "").split())
    cands: list[str] = []

    def add(x):
        x = re.sub(r"\s+", " ", x or "").strip(" ,·-—:/+")
        if x and x not in cands and len(x) >= 2:
            cands.append(x)

    body = full
    if win and body == win:
        body = ""
    elif win and body.endswith(" " + win):
        body = body[: -len(win)].strip()  # 끝에 붙은 당첨 인원은 별도 요소로 보여 준다
    add(body)
    first = _reward_first_prize(body) if body else ""
    multi = bool(first) and first != body.strip()
    if multi:
        sh = _detail_reward_short(first)
        add(f"{sh} 등")
        add(sh)
    elif first:
        sh = _detail_reward_short(first)
        add(sh)
        if sh.endswith(" 기프티콘"):
            add(sh[: -len(" 기프티콘")].strip())
    # 'A·B·C'처럼 공백 없는 가운뎃점 나열, 쉼표 나열 — 첫 항목 + '등' (괄호 짝이 맞을 때만)
    for splitter in (r"\s*·\s*", r"\s*,\s*"):
        chunks = [c for c in re.split(splitter, body) if c.strip()]
        if len(chunks) > 1 and _meta_delims_balanced(chunks[0]):
            c0 = _detail_reward_short(chunks[0])
            add(f"{c0} 등")
            add(c0)
    return cands or ["혜택 미표기"]


def _detail_text_overlap(needle: str, hay: str) -> bool:
    """needle이 hay에 이미 들어 있는지 — 공백·기호를 뺀 글자 기준('1명'이 '11명'에 걸리지 않게 숫자 경계는 지킨다)."""
    needle = " ".join(str(needle or "").split())
    hay = str(hay or "")
    if not needle or not hay:
        return False
    if needle in hay:
        return True
    n = _title_norm(needle)
    h = _title_norm(hay)
    if not n or n not in h:
        return False
    if n[0].isdigit():
        for mm in re.finditer(re.escape(n), h):
            if mm.start() == 0 or not h[mm.start() - 1].isdigit():
                return True
        return False
    return True


def _detail_core(ev: dict) -> tuple[str, str]:
    """description 맨 앞 4요소 문장(경품 · 당첨 인원 · 마감 · 참여 방식)과 채택한 경품 문구 — 80자 이내."""
    win_raw = " ".join(str(ev.get("winners") or "").split())
    win_base = win_raw.split(" (")[0].strip()
    win_fmt = _detail_winners_text(ev)
    dl_txt = _detail_deadline_text(ev)
    h_txt = _detail_how_text(ev)
    cands = _detail_reward_candidates(ev)

    def winners_for(cand: str) -> str:
        if _detail_text_overlap(win_raw, cand) or _detail_text_overlap(win_base, cand):
            return ""  # 경품 문구에 이미 있는 당첨 인원은 되풀이하지 않는다
        return win_fmt

    for cand in cands:
        w_txt = winners_for(cand)
        parts = [p for p in (cand, w_txt, dl_txt, h_txt) if p]
        c = " · ".join(parts) + "."
        if len(c) <= DETAIL_META_DESC_FRONT_CHARS:
            return c, cand
    # 가장 짧은 후보로도 80자를 넘는 드문 경우 — 당첨 부연을 숫자만 남긴다
    cand = cands[-1]
    w_txt = winners_for(cand)
    m = re.match(r"^(당첨\s*[\d,]+명)", w_txt)
    if m:
        w_txt = m.group(1)
    c = " · ".join(p for p in (cand, w_txt, dl_txt, h_txt) if p) + "."
    if len(c) > DETAIL_META_DESC_FRONT_CHARS:
        c = " · ".join(p for p in (cand, dl_txt, h_txt) if p) + "."
    return c, cand


def detail_meta_description(ev: dict, today: date, ended: bool = False) -> str:
    """상세 페이지 meta description (70~110자).

    앞쪽 80자 안에 **경품 · 당첨 인원 · 마감(MM/DD) · 참여 방식** 4요소를 ' · '로 잇고 마침표로 끝낸다.
    80자를 넘으면 경품을 더 짧은 실제 후보(첫 경품+'등' → 첫 경품)로 내린다(날조·말줄임표 없음).
    남은 110자 예산에는 이벤트명(경품과 겹치면 '—' 앞머리만) · 기관 · 발표일 · 채널 · 소요시간 · 원문 확인일을
    중복 없이 채운다. JSON-LD는 detail_description(긴 설명)을 그대로 쓴다.
    """
    name = _meta_without_ellipsis(ev.get("title")) or "피넛Pick 이벤트"
    core, chosen = _detail_core(ev)

    # 꼬리: 이벤트명(또는 '—' 앞머리) → 기관 → 발표일 → 채널 → 소요시간 → 원문 확인일 (중복 조각은 건너뜀)
    remain = DETAIL_META_DESC_MAX_CHARS - len(core) - 2  # 공백 + 마침표
    tails: list[str] = []

    def add_tail(text) -> bool:
        nonlocal remain
        text = " ".join(str(text or "").split())
        if not text:
            return False
        norm = _title_norm(text)
        if not norm or norm in _title_norm(core + " " + " · ".join(tails)):
            return False
        need = len(text) + (3 if tails else 0)
        if need > remain:
            return False
        tails.append(text)
        remain -= need
        return True

    chosen_norm = _title_norm(chosen)
    head = re.split(r"\s+—\s+|\s+-\s+", name)[0].strip()
    name_texts = [head] if (chosen_norm and chosen_norm in _title_norm(name)) else [name, head]
    for nt in name_texts:
        if add_tail(nt):
            break
    add_tail(_meta_without_ellipsis(ev.get("org")))
    ann = str(ev.get("announced") or "").strip()
    if ann:
        try:
            ad = date.fromisoformat(ann[:10])
            add_tail(f"발표 {ad.month:02d}/{ad.day:02d}")
        except ValueError:
            pass
    add_tail(ev.get("channel"))
    if ev.get("minutes"):
        add_tail(f"약 {ev.get('minutes')}분")
    va = str(ev.get("verified_at") or "").strip()
    if va:
        try:
            vd = date.fromisoformat(va[:10])
            add_tail(f"원문 확인 {vd.month:02d}/{vd.day:02d}")
        except ValueError:
            pass

    return core + (" " + " · ".join(tails) + "." if tails else "")


def detail_badges_html(ev: dict, dl: datetime, today: date, ongoing: bool) -> str:
    badges = []
    if ev.get("pinned") is True and ongoing:
        badges.append(pinned_badge_html(ev))
    if ongoing:
        days = max(0, days_until(dl.date(), today))
        dday = "D-DAY" if days <= 0 else f"D-{days}"
        cls = "pill dday hot" if days <= 1 else ("pill dday warm" if days <= 3 else "pill dday")
        badges.append(f'<span class="{cls}">{dday}</span>')
    else:
        badges.append('<span class="pill ended">마감됨</span>')
    if ev.get("how"):
        badges.append(f'<span class="pill how"><i class="pdot"></i>{esc(ev.get("how"))}</span>')
    cat = ev.get("category")
    if cat in CATEGORY_NAME:
        badges.append(f'<span class="pill cat">{esc(CATEGORY_NAME[cat])}</span>')
    win = parse_winners(ev.get("winners"))
    if win >= 50:
        badges.append(f'<span class="pill highwin">당첨 {win}명</span>')
    return "".join(badges)


def build_detail_event_obj(ev: dict, dl: datetime, today: date, ongoing: bool) -> dict:
    """상세 페이지 Schema.org Event — events.json의 실제 필드만 그대로 매핑한다.

    - name·description(주최·혜택·마감·참여방식·메모)·organizer·url은 모두 실제 값.
    - endDate는 deadline이 유효한 YYYY-MM-DD일 때만 넣는다. startDate는 events.json에
      시작일 필드가 없으므로 날조하지 않고 생략한다.
    - 공식 참여 URL이 http(s)이면 location(VirtualLocation)·offers.url·isBasedOn에만 쓰고,
      없거나 잘못되면 상세 페이지 주소로 대체한다.
    """
    eid = str(ev.get("id"))
    url = event_detail_url(eid)
    title = str(ev.get("title") or "")
    desc = detail_description(ev, today)
    official = str(ev.get("url") or "").strip()
    official_ok = official.startswith(("https://", "http://"))
    target = official if official_ok else url
    event: dict = {
        "@type": "Event",
        "@id": url + "#event",
        "name": title,
        "description": desc,
        "url": url,
        "image": SITE + "/og-image.png?v=9",
        "inLanguage": "ko-KR",
        "eventAttendanceMode": "https://schema.org/OnlineEventAttendanceMode",
        "location": {"@type": "VirtualLocation", "url": target},
        "offers": {
            "@type": "Offer",
            "price": "0",
            "priceCurrency": "KRW",
            "availability": "https://schema.org/InStock" if ongoing else "https://schema.org/SoldOut",
            "url": target,
        },
    }
    org = str(ev.get("org") or "").strip()
    if org:
        event["organizer"] = {"@type": "Organization", "name": org}
    deadline_str = str(ev.get("deadline") or "").strip()
    try:
        date.fromisoformat(deadline_str)
        event["endDate"] = deadline_str
    except ValueError:
        pass  # 유효한 날짜가 아니면 endDate를 넣지 않는다(날짜 날조 금지)
    if official_ok:
        event["isBasedOn"] = official
    return event


DETAIL_TITLE_MAX_CHARS = 58   # 상세 <title> 상한(표시 문자 기준 — 2027-01-01 CTR 개선으로 40 → 58)
DETAIL_TITLE_MIN_CHARS = 45   # 이벤트명이 짧은 건도 경품·참여방식을 채워 이 근처까지
DETAIL_TITLE_SUFFIX = " | 피넛Pick"   # 9자 — 예산을 넘으면 생략하고, 그래도 넘으면 이벤트명을 안전 절단
DETAIL_TITLE_ENDED_PREFIX = "[마감] "   # 마감된 상세는 검색 결과에서도 마감임을 먼저 알린다

def _title_norm(value) -> str:
    return re.sub(r"[^0-9가-힣a-z]", "", str(value or "").lower())


def _title_has_reward(title: str, reward: str) -> bool:
    """제목에 경품 문구가 이미 들어 있는지 — 핵심 단어가 겹치고 (경품에 숫자가 있으면) 숫자까지 겹쳐야 True."""
    nt = _title_norm(title)
    tokens = []
    for raw in re.split(r"[\s·,/()\[\]+~「」<>]+", reward):
        t = _title_norm(raw)
        if len(t) >= 2 and re.search(r"[가-힣a-z]", t) and not re.fullmatch(r"\d+(?:box|ea|g|ml|명|원)", t):
            tokens.append(t)
    if not tokens or not any(t in nt for t in tokens):
        return False
    digits = re.findall(r"\d+", reward.replace(",", ""))
    if digits:
        return any(dg in nt for dg in digits)
    return True


def _meta_delims_balanced(s: str) -> bool:
    """괄호·따옴표 짝이 모두 맞는지 — '·' 나열을 자를 때 괄호 안을 잘라 먹지 않도록."""
    return all(s.count(op) == s.count(cl) for op, cl in _META_DELIM_PAIRS if op != cl)


def _reward_first_prize(reward: str) -> str:
    """여러 경품이 나열된 reward에서 첫 경품만 꺼낸다 — 'A 1명·B 2명'과 'A · B' 둘 다 처리.

    '신세계·이마트 상품권', '11·12월호'처럼 상품명 안의 가운뎃점과 괄호 안 구분자
    (예: '2대(당첨자·친구 각 1대, 1팀) · GS25 …', '(친구 5쌍, 10명)')는 구분자로 보지 않는다(괄호 깊이 0에서만 분리).
    """
    s = str(reward or "").strip()
    if not s:
        return ""
    opens, closes = "([<〈《「『", ")]>〉》」』"
    depth = 0
    for i, ch in enumerate(s):
        if ch in opens:
            depth += 1
        elif ch in closes and depth > 0:
            depth -= 1
        elif depth == 0 and (s.startswith(" · ", i) or s.startswith(", ", i)):
            if i > 0:
                return s[:i].strip()
            break
    # 공백 없는 '·' 나열('A 1명·B 2명') — 괄호 밖 첫 '·' 앞이 당첨 인원으로 끝날 때만
    depth = 0
    for i, ch in enumerate(s):
        if ch in opens:
            depth += 1
        elif ch in closes and depth > 0:
            depth -= 1
        elif ch == "·" and depth == 0:
            head = s[:i].strip()
            if head and re.search(r"\d\s*(?:명|잔|건|분|팀|개)\s*$", head):
                return head
            break
    return s


def _reward_without_count(seg: str) -> str:
    """경품 문구 꼬리의 당첨 인원('20명', '650명 추첨' 등)을 떼어 짧게."""
    t = re.sub(r"[\s,]*\d[\d,]*\s*(?:명|건|분|팀)\s*(?:추첨|선착순|한정|이상)?\s*$", "", seg).strip()
    return re.sub(r"[\s,~·]+$", "", t).strip()


def _detail_title_truncate(name: str, limit: int = DETAIL_TITLE_MAX_CHARS) -> str:
    """예산(limit)을 넘는 이벤트명을 말줄임표(…) 없이 자연스러운 경계에서 자른다.

    limit-2~limit 안의 공백·구두점 경계 → 28~ 경계 → 마지막 수단으로 limit 절단 순.
    잘린 뒤 괄호·따옴표 짝이 안 맞거나 구두점으로 끝나면 그 부분을 떼어 낸다.
    """
    t = " ".join(str(name or "").split())
    if len(t) <= limit:
        return t
    boundary = " ·—-,)]」』>~+/:"
    for lo in (limit - 2, 28):
        for i in range(limit, lo - 1, -1):
            ch = t[i - 1]
            nxt = t[i] if i < len(t) else ""
            if ch in boundary and (i == len(t) or nxt not in "가-힣a-z0-9"):
                cand = _meta_balanced_prefix(t[:i])
                if len(cand) >= min(lo, 10):
                    return cand
    cand = _meta_balanced_prefix(t[:limit])
    if len(cand) < 10:
        cand = t[:limit].strip(" ,·-—:/+")
    return cand


def detail_page_title(ev: dict, ended: bool = False) -> str:
    """상세 <title> — 45~58자. '[마감] 이벤트명 — 핵심 경품 · 참여방식 | 피넛Pick'.

    2027-01-01 CTR 개선(원민호님 "2 진행") · 우선순위:
      1) 이벤트명 + 짧은 경품(첫 경품·당첨 인원 꼬리 제거) + (자리 되면 참여 방식) + ' | 피넛Pick' ≤ 58
      2) 이벤트명이 이미 '피넛Pick'을 포함하면 중복 접미사 생략
      3) 58자를 넘으면 ' | 피넛Pick'를 뗀 조합 → 그래도 넘으면 이벤트명을 안전 절단하고 접미사 유지
    모든 조각은 events.json의 실제 값(title·reward·how)만 쓴다. <h1>·본문 제목은 원문 그대로.
    """
    prefix = DETAIL_TITLE_ENDED_PREFIX if ended else ""
    name = _meta_without_ellipsis(ev.get("title")) or "피넛Pick 이벤트"
    reward = _detail_reward_clean(ev.get("reward"))
    how = str(ev.get("how") or "").strip()
    reward_part = ""
    if reward and reward != name and not _title_has_reward(name, reward):
        seg = _reward_first_prize(reward)
        if seg and seg != name and not _title_has_reward(name, seg):
            reward_part = seg
    reward_short = _detail_reward_short(reward_part) if reward_part else ""
    if reward_short and (len(reward_short) < 2 or _title_has_reward(name, reward_short)):
        reward_short = ""
    how_part = how if how and how not in name else ""
    sep = " · " if ("—" in name or "·" in name) else " — "  # 이름에 이미 '—'가 있으면 '·'로 잇는다

    combos: list[str] = []

    def add_combo(x: str) -> None:
        if x and x not in combos:
            combos.append(x)

    for rw in (reward_short, reward_part):  # 짧은 경품이 먼저
        if not rw:
            continue
        if how_part:
            add_combo(f"{name}{sep}{rw} · {how_part}")
        add_combo(f"{name}{sep}{rw}")
    if how_part:
        add_combo(f"{name} · {how_part}")
    add_combo(name)

    suffix = "" if "피넛Pick" in name else DETAIL_TITLE_SUFFIX
    limit = DETAIL_TITLE_MAX_CHARS
    for cand in combos:  # 1) 브랜드 접미사 포함(≤58)
        if len(prefix + cand + suffix) <= limit:
            return prefix + cand + suffix
    for cand in combos:  # 2) 접미사 생략하고 통째로(≤58)
        if len(prefix + cand) <= limit:
            return prefix + cand
    budget = limit - len(prefix)  # 3) 이벤트명만 안전 절단(+접미사 자리 되면 유지)
    if budget - len(suffix) >= 20:
        return prefix + _detail_title_truncate(name, budget - len(suffix)) + suffix
    return prefix + _detail_title_truncate(name, budget)


def build_detail_jsonld(ev: dict, dl: datetime, today: date, ongoing: bool, page_title: str | None = None) -> str:
    """상세 페이지 WebPage + BreadcrumbList + Event JSON-LD."""
    eid = str(ev.get("id"))
    url = event_detail_url(eid)
    title = str(ev.get("title") or "")
    desc = detail_description(ev, today)
    crumbs = [
        {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
    ]
    if not ongoing:
        crumbs.append({"@type": "ListItem", "position": 2, "name": "마감 아카이브", "item": ARCHIVE_URL})
    crumbs.append({"@type": "ListItem", "position": len(crumbs) + 1, "name": title, "item": url})
    graph = [
        {
            "@type": "WebPage",
            "@id": url + "#webpage",
            "url": url,
            "name": page_title or f"{title} | 피넛Pick",
            "description": desc,
            "inLanguage": "ko",
            "isPartOf": {"@id": SITE + "/#website"},
            "breadcrumb": {"@id": url + "#breadcrumb"},
            "dateModified": today.isoformat(),
            "publisher": {"@id": SITE + "/#organization"},
            "author": {"@id": SITE + "/#organization"},
        },
        {"@type": "BreadcrumbList", "@id": url + "#breadcrumb", "itemListElement": crumbs},
        build_detail_event_obj(ev, dl, today, ongoing),
        site_org_node(),
    ]
    data = {"@context": "https://schema.org", "@graph": graph}
    return json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")


def build_event_detail_html(ev: dict, dl: datetime, now: datetime, today: date, indexable: bool) -> str:
    """개별 이벤트 상세 페이지(/e/{id}/) HTML.

    - 진행 중: index, follow + 공식 원문 '바로 참여하기 →' CTA
    - 마감(30일 이내): index, follow + 상단 '종료된 이벤트' 안내 + '지금 진행 중인 이벤트 보러 가기 →'
    - 마감 후 30일 초과: noindex, follow (404 방지용 유지, sitemap 제외)
    - sitemap.xml에는 진행 중(deadline ≥ now) /e/{id}/만 수록하고, 마감된 상세는 페이지 유지·sitemap 제외
    - <article> 바로 아래·푸터 위에 '지금 같이 많이 보는 것' 믹스 꼬리물기 3장(B안) — 정적 3장
      (마감 1순위 무로그인 + 다양한 무로그인 + 다른 허브 1곳 · 자기 자신 제외 · ?ref=ev) + JS 랜덤 풀
    """
    eid = str(ev.get("id"))
    url = event_detail_url(eid)
    ongoing = dl >= now
    title = str(ev.get("title") or "이벤트")
    desc = detail_meta_description(ev, today, ended=not ongoing)
    toggles_html = card_toggles_html(eid)
    page_title = detail_page_title(ev, ended=not ongoing)
    robots = "index, follow, max-snippet:-1, max-image-preview:large" if indexable else "noindex, follow"
    jsonld = build_detail_jsonld(ev, dl, today, ongoing, page_title)
    mix_section_html = hub_cta.mix_html("ev", exclude_event_id=eid)
    mix_script_html = hub_cta.mix_script("ev", exclude_event_id=eid)
    deadline_text = fmt_deadline_text(ev, dl, today)
    announced_text = fmt_announced(ev, today)

    # 컴팩트 메타 2×2(마감 / 발표 / 방식 / 당첨) — 올해 날짜는 연도 생략, 채널은 기관명 옆에 합친다.
    deadline_compact = fmt_short_date(ev.get("deadline"), today) or deadline_text
    if ev.get("deadline_time"):
        deadline_compact = f"{deadline_compact} {dl.strftime('%H:%M')}"
    announced_raw = str(ev.get("announced") or "").strip()
    announced_compact = fmt_short_date(announced_raw, today) if announced_raw else ""
    meta_cells = [
        ("마감", f'<time datetime="{esc(dl.isoformat())}">{esc(deadline_compact)}</time>'),
        ("발표", esc(announced_compact or "미표기")),
        ("방식", esc(ev.get("how") or "미표기")),
        ("당첨", esc(ev.get("winners") or "미표기")),
    ]
    rows_html = "\n".join(
        f'      <div><span class="k">{label}</span><span class="v">{value}</span></div>' for label, value in meta_cells
    )
    org_line = " · ".join(p for p in (str(ev.get("org") or "").strip(), str(ev.get("channel") or "").strip()) if p)

    # 원문 출처·확인일 (2027-01-02 버드 피드백 3번) — events.json에 실제로 있는 값만 표시한다(없으면 그 항목만 생략, 추측 금지).
    source_url = str(ev.get("url") or "").strip()
    if source_url.startswith(("https://", "http://")):
        src_host = urlparse(source_url).netloc or source_url
        if src_host.startswith("www."):
            src_host = src_host[4:]
        source_html = (
            '    <p class="detail-source"><span>원문 출처 '
            f'<a href="{esc(source_url)}" target="_blank" rel="noopener noreferrer">{esc(src_host)}</a></span>'
        )
        va = str(ev.get("verified_at") or "").strip()
        if va:
            # verified_at은 '원문 URL HTTP 200 확인일'(YYYY-MM-DD) — 그 날짜만 그대로 보여 준다.
            source_html += f'<span>확인일 {esc(va[:10])}</span>'
        source_html += "</p>\n"
    else:
        source_html = ""
    # 개인 초대·대가성 안내(events.json disclosure 필드) — 있는 이벤트만 그 문구 그대로.
    disclosure = str(ev.get("disclosure") or "").strip()
    disclosure_html = f'    <p class="detail-disclosure" role="note">{esc(disclosure)}</p>\n' if disclosure else ""
    # 선착순 조기 마감 안내 — 선착순 이벤트 상세에만 한 줄.
    firstcome_html = f'    <p class="firstcome-note" role="note">{esc(FIRSTCOME_NOTICE)}</p>\n' if is_first_come_event(ev) else ""
    # 2027-01-03 조건 경고 스트립(B) — 진행 중 + 확인할 조건이 있을 때만 '바로 참여하기' 바로 위에 한 줄
    condwarn_html = detail_condition_strip_html(ev, ongoing)

    if ongoing:
        ended_notice_html = ""
        # '바로 참여하기' + 관심 + 완료 한 줄(높이 42px)
        cta_html = (
            '    <div class="detail-actions">\n'
            f'      <a class="btn btn-key" href="{esc(safe_url(ev.get("url")))}" target="_blank" rel="noopener noreferrer"'
            f' data-click-id="{esc(eid)}" data-click-title="{esc(title)}">바로 참여하기 →</a>\n'
            f'{toggles_html}\n'
            '    </div>'
        )
        track_script = "\n" + CLICK_TRACK_SCRIPT
        crumb_html = f'<a href="/">피넛Pick</a> › <span>진행 중 이벤트</span> › <span>{esc(title)}</span>'
    else:
        # 마감 안내는 상단 '종료된 이벤트' 1곳으로 합친다 — 마감일·발표일은 바로 위 2×2 메타(마감/발표)에 이미 그대로 보인다.
        # (컴팩트화 전에는 같은 내용을 ended-box로 한 번 더 반복해 카드가 ~77px 더 길었다.)
        cta_html = (
            '    <div class="detail-actions is-ended">\n'
            '      <a class="btn btn-key" href="https://peanutpick.com/">지금 진행 중인 이벤트 보러 가기 →</a>\n'
            f'{toggles_html}\n'
            '    </div>'
        )
        track_script = ""
        crumb_html = f'<a href="/">피넛Pick</a> › <a href="/ended/">마감 아카이브</a> › <span>{esc(title)}</span>'
        # 발표일이 데이터에 있으면 종료 안내에 발표일을 한 줄 더 보여 준다(없으면 생략 — '미표기'를 지어내지 않는다).
        ended_ann_html = f'<span class="ended-ann">발표일 {esc(announced_compact)}</span>' if announced_compact else ""
        ended_notice_html = (
            '    <div class="ended-notice" role="note"><b>종료된 이벤트</b>'
            f'<span>이 이벤트는 마감됐어요. 아래 진행 중인 이벤트에 참여해 보세요!</span>{ended_ann_html}</div>\n'
        )

    org_html = f'    <p class="detail-org">{esc(org_line)}</p>\n' if org_line else ""
    if ev.get("note"):
        # 원본 텍스트는 100% 그대로 DOM에 두고, CSS로 2줄만 보여준다(접기/펼치기는 클래스 토글).
        note_html = (
            f'    <p class="detail-note is-clamped" id="detailNote">{esc(ev.get("note"))}</p>\n'
            '    <button class="note-toggle" id="noteToggle" type="button" aria-expanded="false" aria-controls="detailNote">상세 안내 펼치기 ▾</button>\n'
        )
        note_script = DETAIL_NOTE_SCRIPT
    else:
        note_html = ""
        note_script = ""
    badges_html = detail_badges_html(ev, dl, today, ongoing)

    share_url_js = json.dumps(url, ensure_ascii=False).replace("</", "<\\/")
    share_title_js = json.dumps(f"{title} · 피넛Pick", ensure_ascii=False).replace("</", "<\\/")
    share_script = f"""
<script>
/* ── 이벤트 상세 공유 버튼 ──
   모바일(터치·좁은 화면 + navigator.share): 네이티브 공유 시트(title, url)
   PC(또는 공유 미지원): 이벤트 고유 주소를 클립보드에 복사하고, 하단 토스트 없이
   버튼 자체가 2초 동안 주황 강조('✓ 복사됨!')로 바뀌었다가 '공유'로 돌아온다. */
(function () {{
  var btn = document.getElementById('shareBtn');
  if (!btn) return;
  var useEl = btn.querySelector('use');
  var labelEl = btn.querySelector('span');
  var SHARE_URL = {share_url_js};
  var SHARE_TITLE = {share_title_js};
  var ua = navigator.userAgent || '';
  var isMobile = /Android|iPhone|iPad|iPod/i.test(ua) || (navigator.maxTouchPoints || 0) > 1 || window.innerWidth <= 768;
  var copiedTimer = null;
  function showCopied() {{
    if (copiedTimer) clearTimeout(copiedTimer);
    btn.classList.add('is-copied');
    if (useEl) useEl.setAttribute('href', '#glyph-check');
    if (labelEl) labelEl.textContent = '복사됨!';
    btn.setAttribute('aria-label', '이벤트 링크가 복사됐어요');
    copiedTimer = setTimeout(function () {{
      btn.classList.remove('is-copied');
      if (useEl) useEl.setAttribute('href', '#glyph-link');
      if (labelEl) labelEl.textContent = '공유';
      btn.setAttribute('aria-label', '이 이벤트 링크 공유하기');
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

    dau_script = dau_track_script("detail")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(page_title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="robots" content="{robots}">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{url}">
<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(page_title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{SITE}/og-image.png?v=9">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="피넛Pick · 무로그인 기프티콘 이벤트 모음">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(page_title)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{SITE}/og-image.png?v=9">
<meta name="theme-color" content="#F7F6F3">
{ICON_LINKS_HTML}
<style>{LANDING_CSS}{DETAIL_EXTRA_CSS}{DETAIL_ENDED_CSS}{DETAIL_FOOT_CSS}{TOGGLES_CSS}{DETAIL_MIX_CSS}{DETAIL_COMPACT_CSS}</style>
<script type="application/ld+json">
{jsonld}
</script>
</head>
<body>
{SPRITE_SVG}
<main class="wrap detail-wrap">

  <header class="top detail-top">
    <a class="back-link" href="/">← 이벤트 전체 보기</a>
    <button class="share-btn" id="shareBtn" type="button" aria-label="이 이벤트 링크 공유하기"><svg class="glyph" aria-hidden="true"><use href="#glyph-link"></use></svg><span>공유</span></button>
  </header>
  <script>(function(){{var a=document.querySelector('header a.back-link');if(!a)return;if(new URLSearchParams(location.search).get('from')==='hot'){{a.href='/hot/';a.textContent='← 이벤트 TOP 10';}}var refPath='';try{{if(document.referrer){{var u=new URL(document.referrer);if(u.origin===location.origin)refPath=u.pathname;}}}}catch(e){{}}if(refPath&&refPath.indexOf('/e/')!==0&&window.history&&history.length>1){{a.addEventListener('click',function(ev){{if(ev.defaultPrevented||ev.button||ev.metaKey||ev.ctrlKey||ev.shiftKey||ev.altKey)return;ev.preventDefault();history.back();}});}}}})();</script>
  <p class="crumb detail-crumb">{crumb_html}</p>

  <article class="detail detail-compact" aria-label="이벤트 상세">
{ended_notice_html}    <div class="badges">{badges_html}</div>
    <h1 class="detail-title">{esc(title)}</h1>
{org_html}    <p class="detail-reward"><svg class="glyph" aria-hidden="true"><use href="#glyph-gift"></use></svg><span>{esc(ev.get("reward") or "혜택 미표기")}</span></p>
    <div class="detail-meta" role="group" aria-label="이벤트 요약 정보">
{rows_html}
    </div>
{source_html}{disclosure_html}{note_html}{firstcome_html}{condwarn_html}{cta_html}
  </article>
{mix_section_html}
{simple_footer_html()}

</main>{track_script}{share_script}{TOGGLES_SCRIPT}{dau_script}{note_script}
{mix_script_html}
</body>
</html>
"""


def validate_detail_html(text: str, ev: dict, indexable: bool, ongoing: bool, today: date) -> None:
    eid = str(ev.get("id"))
    hub_cta.assert_alert_sheet(text, f"/e/{eid}/")
    url = event_detail_url(eid)
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', text, flags=re.S)
    if not blocks:
        raise SystemExit(f"[검증 실패] {eid}: JSON-LD 블록이 없습니다.")
    has_page = False
    has_breadcrumb = False
    event_obj = None
    for i, b in enumerate(blocks, 1):
        try:
            obj = json.loads(b)
        except json.JSONDecodeError as e:
            raise SystemExit(f"[검증 실패] {eid} JSON-LD #{i} 파싱 오류: {e}")
        for node in obj.get("@graph", [obj]):
            t = node.get("@type")
            if t == "WebPage":
                has_page = True
            if t == "BreadcrumbList":
                has_breadcrumb = True
            if t == "Event":
                event_obj = node
    if not has_page:
        raise SystemExit(f"[검증 실패] {eid}: WebPage JSON-LD가 없습니다.")
    if not has_breadcrumb:
        raise SystemExit(f"[검증 실패] {eid}: BreadcrumbList JSON-LD가 없습니다.")
    if event_obj is None:
        raise SystemExit(f"[검증 실패] {eid}: Event JSON-LD가 없습니다.")
    for key in ("@id", "name", "description", "url", "image", "eventAttendanceMode", "location", "offers"):
        if not event_obj.get(key):
            raise SystemExit(f"[검증 실패] {eid}: Event JSON-LD에 {key}가 없습니다.")
    if event_obj.get("image") != SITE + "/og-image.png?v=9":
        raise SystemExit(f"[검증 실패] {eid}: Event JSON-LD image가 og-image.png?v=9가 아닙니다: {event_obj.get('image')!r}")
    if event_obj.get("name") != str(ev.get("title") or ""):
        raise SystemExit(f"[검증 실패] {eid}: Event name이 events.json title과 다릅니다.")
    if event_obj.get("url") != url or event_obj.get("@id") != url + "#event":
        raise SystemExit(f"[검증 실패] {eid}: Event url/@id가 상세 페이지 주소가 아닙니다.")
    if event_obj.get("eventAttendanceMode") != "https://schema.org/OnlineEventAttendanceMode":
        raise SystemExit(f"[검증 실패] {eid}: Event eventAttendanceMode가 OnlineEventAttendanceMode가 아닙니다.")
    loc = event_obj.get("location") or {}
    if loc.get("@type") != "VirtualLocation" or not str(loc.get("url") or "").startswith(("https://", "http://")):
        raise SystemExit(f"[검증 실패] {eid}: Event location(VirtualLocation)이 올바르지 않습니다.")
    offers = event_obj.get("offers") or {}
    if offers.get("@type") != "Offer" or str(offers.get("price")) != "0" or offers.get("priceCurrency") != "KRW" or not str(offers.get("url") or "").startswith(("https://", "http://")):
        raise SystemExit(f"[검증 실패] {eid}: Event offers(Offer · price 0 · KRW · url)가 올바르지 않습니다.")
    organizer = event_obj.get("organizer") or {}
    if str(ev.get("org") or "").strip() and (organizer.get("@type") != "Organization" or organizer.get("name") != str(ev.get("org")).strip()):
        raise SystemExit(f"[검증 실패] {eid}: Event organizer(Organization)가 events.json org와 다릅니다.")
    # endDate는 deadline이 유효한 날짜일 때만 넣는다 (지어낸 날짜 금지)
    try:
        date.fromisoformat(str(ev.get("deadline") or "").strip())
        deadline_valid = True
    except ValueError:
        deadline_valid = False
    if deadline_valid and event_obj.get("endDate") != str(ev.get("deadline")).strip():
        raise SystemExit(f"[검증 실패] {eid}: Event endDate가 events.json deadline과 다릅니다.")
    if not deadline_valid and "endDate" in event_obj:
        raise SystemExit(f"[검증 실패] {eid}: deadline이 유효하지 않은데 Event endDate가 들어 있습니다.")
    if "startDate" in event_obj:
        raise SystemExit(f"[검증 실패] {eid}: events.json에 없는 startDate가 Event JSON-LD에 들어 있습니다.")
    if f'<link rel="canonical" href="{url}">' not in text:
        raise SystemExit(f"[검증 실패] {eid}: canonical이 {url}이 아닙니다.")
    if f'<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">' not in text:
        raise SystemExit(f"[검증 실패] {eid}: RSS alternate 링크가 없습니다.")
    if indexable and 'name="robots" content="index, follow' not in text:
        raise SystemExit(f"[검증 실패] {eid}: 정상 색인이어야 하는데 robots가 index, follow가 아닙니다.")
    if not indexable and 'name="robots" content="noindex, follow"' not in text:
        raise SystemExit(f"[검증 실패] {eid}: 마감 30일 초과인데 robots가 noindex, follow가 아닙니다.")
    assert_simple_footer(text, f"{eid} (/e/ 상세)")
    if ongoing and "바로 참여하기 →" not in text:
        raise SystemExit(f"[검증 실패] {eid}: 진행 중인데 '바로 참여하기 →' CTA가 없습니다.")
    if not ongoing and ("마감됨" not in text or "지금 진행 중인 이벤트 보러 가기 →" not in text):
        raise SystemExit(f"[검증 실패] {eid}: 마감된 이벤트인데 '마감됨' 배지 또는 CTA가 없습니다.")
    if 'id="shareBtn"' not in text or 'class="share-btn"' not in text:
        raise SystemExit(f"[검증 실패] {eid}: 상세 상단에 공유 버튼이 없습니다.")
    if "← 이벤트 전체 보기" not in text:
        raise SystemExit(f"[검증 실패] {eid}: '← 이벤트 전체 보기' 링크가 없습니다.")
    if "location.search).get('from')==='hot'" not in text or "a.href='/hot/'" not in text:
        raise SystemExit(f"[검증 실패] {eid}: /hot/에서 온 경우 뒤로가기를 /hot/으로 돌리는 스크립트가 없습니다.")
    if "history.back()" not in text or "refPath.indexOf('/e/')!==0" not in text:
        raise SystemExit(f"[검증 실패] {eid}: 같은 출처 목록에서 온 뒤로가기 링크(.back-link)가 history.back()으로 돌아가지 않습니다.")
    if 'font-weight: 700; color: #8A5325;' not in text:
        raise SystemExit(f"[검증 실패] {eid}: 뒤로가기 링크(.back-link)가 N1 accent(#8A5325) 굵은 글씨가 아닙니다.")
    if f'var SHARE_URL = "{url}";' not in text:
        raise SystemExit(f"[검증 실패] {eid}: 공유 URL이 이벤트 고유 주소가 아닙니다.")
    if "navigator.share" not in text or "navigator.clipboard.writeText" not in text or "execCommand('copy')" not in text:
        raise SystemExit(f"[검증 실패] {eid}: 공유 스크립트(share/clipboard/fallback)가 없습니다.")
    # 하단 '더 보기' 2링킬 박스·중복 CTA 배너 없이 2줄 미니멀 푸터만 (CTA 배너는 2026-12-27 사용자 승인으로 삭제)
    if '<nav class="more" aria-label="더 보기">' in text:
        raise SystemExit(f"[검증 실패] {eid}: 상세 하단의 '더 보기' 링크 박스가 남아 있습니다.")
    if 'class="home-cta"' in text:
        raise SystemExit(f"[검증 실패] {eid}: 상세 하단의 옛 home-cta 배너가 남아 있습니다.")
    if '<section class="cta"' in text or '무료 기프티콘도 챙겨가세요' in text or '이벤트 전체 보러 가기 →' in text:
        raise SystemExit(f"[검증 실패] {eid}: 상세 하단의 중복 CTA 배너가 남아 있습니다.")
    hub_foot = simple_footer_html()
    if hub_foot not in text:
        raise SystemExit(f"[검증 실패] {eid}: 상세 하단 푸터가 초심플 2줄 푸터(Peanut Studio / 소개·광고·협업·이용약관·개인정보처리방침)와 다릅니다.")
    if '<details class="foot-more">' in text:
        raise SystemExit(f"[검증 실패] {eid}: 상세 하단 푸터에 접힘 메뉴가 남아 있습니다.")
    # 관심/완료 토글 (index.html과 같은 localStorage 키 eventhub.interest.<id> / eventhub.done.<id>)
    if text.count('<button class="toggle" type="button" data-toggle="interest"') != 1 or text.count('<button class="toggle" type="button" data-toggle="done"') != 1:
        raise SystemExit(f"[검증 실패] {eid}: 상세 페이지 관심/완료 토글이 없습니다.")
    # 상세 상단 카드 컴팩트화(2026-12-29) — 구조·DOM 원문 보존 검증
    if '<article class="detail detail-compact" aria-label="이벤트 상세">' not in text:
        raise SystemExit(f"[검증 실패] {eid}: 컴팩트 상세 카드(article.detail-compact)가 없습니다.")
    if '<div class="detail-meta" role="group" aria-label="이벤트 요약 정보">' not in text:
        raise SystemExit(f"[검증 실패] {eid}: 컴팩트 2×2 메타 박스(.detail-meta)가 없습니다.")
    meta_labels = re.findall(r'<div><span class="k">([^<]+)</span><span class="v">', text)
    if meta_labels != ["마감", "발표", "방식", "당첨"]:
        raise SystemExit(f"[검증 실패] {eid}: 컴팩트 메타 4칸(마감·발표·방식·당첨)이 아닙니다: {meta_labels}")
    if 'class="detail-row"' in text or 'class="detail-list"' in text or 'class="detail-cta"' in text:
        raise SystemExit(f"[검증 실패] {eid}: 옛 5줄 메타·세로 CTA(detail-row/detail-list/detail-cta)가 남아 있습니다.")
    if 'class="detail-actions"' not in text and 'class="detail-actions is-ended"' not in text:
        raise SystemExit(f"[검증 실패] {eid}: 한 줄 액션(바로 참여하기·관심·완료, .detail-actions)이 없습니다.")
    if '<div class="detail-actions">' in text and text.find('<div class="detail-actions">') > text.find('<button class="toggle" type="button" data-toggle="interest"'):
        raise SystemExit(f"[검증 실패] {eid}: 관심/완료 토글이 .detail-actions 한 줄 바깥에 있습니다.")
    if '<div class="detail-actions is-ended">' in text and text.find('<div class="detail-actions is-ended">') > text.find('<button class="toggle" type="button" data-toggle="interest"'):
        raise SystemExit(f"[검증 실패] {eid}: 관심/완료 토글이 .detail-actions.is-ended 한 줄 바깥에 있습니다.")
    note_raw = str(ev.get("note") or "")
    if note_raw:
        # note 원문은 100% DOM에 보존(SEO 손실 0) — 접기는 CSS 클래스로만 한다.
        if f'<p class="detail-note is-clamped" id="detailNote">{esc(note_raw)}</p>' not in text:
            raise SystemExit(f"[검증 실패] {eid}: detailNote 원문이 DOM에 그대로 보존되지 않았습니다.")
        if 'id="noteToggle"' not in text or 'aria-controls="detailNote"' not in text or '상세 안내 펼치기 ▾' not in text:
            raise SystemExit(f"[검증 실패] {eid}: 상세 안내 펼치기 토글(noteToggle)이 없습니다.")
        if "-webkit-line-clamp: 2" not in text or 'id="noteToggle"' in text and 'note.classList.toggle(\'is-clamped\')' not in text:
            raise SystemExit(f"[검증 실패] {eid}: 상세 안내 2줄 접기 CSS/토글 스크립트가 없습니다.")
    elif 'id="detailNote"' in text or 'class="note-toggle"' in text:
        raise SystemExit(f"[검증 실패] {eid}: note가 없는데 detailNote/토글이 들어 있습니다.")
    if str(ev.get("channel") or "").strip():
        if f'{esc(str(ev.get("org") or "").strip())} · {esc(str(ev.get("channel") or "").strip())}' not in text:
            raise SystemExit(f"[검증 실패] {eid}: 기관명 옆 참여 채널(기관명 · 채널)이 표시되지 않았습니다.")
    if 'id="glyph-bookmark"' not in text or "eventhub." not in text:
        raise SystemExit(f"[검증 실패] {eid}: 관심/완료 토글 아이콘·저장 키(eventhub.)가 없습니다.")
    # 하단 믹스 꼬리물기 3장(B안) — '지금 같이 많이 보는 것' 정적 3장 + JS 랜덤 풀 · 자기 자신 제외 · </article> 뒤·푸터 앞
    hub_cta.assert_mix(text, "ev", f"{eid} (/e/ 상세)", exclude_event_id=eid)
    mix_start = text.find('<section class="mix"')
    art_end = text.find("</article>")
    foot_start = text.find('<footer class="foot">')
    if not (art_end >= 0 and art_end < mix_start < foot_start):
        raise SystemExit(f"[검증 실패] {eid}: 하단 믹스 카드 3장이 </article>와 푸터 사이에 있지 않습니다.")
    mix_end = text.find("</section>", mix_start)
    mix_block = text[mix_start:mix_end]
    static_event_ids = re.findall(r'<a class="mix-row" href="/e/([^/"]+)/\?ref=ev"', mix_block)
    if len(static_event_ids) != 2 or len(set(static_event_ids)) != 2:
        raise SystemExit(f"[검증 실패] {eid}: 하단 믹스 정적 이벤트 카드 2장이 서로 다른 이벤트가 아닙니다({static_event_ids}).")
    if f"/e/{eid}/?ref=ev" in text:
        raise SystemExit(f"[검증 실패] {eid}: 하단 믹스 카드·JS 풀에 자기 자신({eid})이 들어 있습니다.")
    if "  .mix {" not in text or "  .mix-row {" not in text:
        raise SystemExit(f"[검증 실패] {eid}: 하단 믹스 카드 스타일(.mix/.mix-row)이 없습니다.")
    # 마감(종료) 페이지: 삭제·404 없이 유지 + 상세 카드 맨 위 '종료된 이벤트' 안내 → 바로 아래 믹스 카드로 전환 유도
    notice_pos = text.find('class="ended-notice"')
    if ongoing:
        if notice_pos >= 0:
            raise SystemExit(f"[검증 실패] {eid}: 진행 중 이벤트인데 '종료된 이벤트' 안내가 들어 있습니다.")
    else:
        if notice_pos < 0 or "<b>종료된 이벤트</b>" not in text or "이 이벤트는 마감됐어요. 아래 진행 중인 이벤트에 참여해 보세요!" not in text:
            raise SystemExit(f"[검증 실패] {eid}: 마감된 이벤트인데 상단 '종료된 이벤트' 안내가 없습니다.")
        if notice_pos > text.find('<div class="badges">'):
            raise SystemExit(f"[검증 실패] {eid}: '종료된 이벤트' 안내가 상세 카드 상단(배지 위)이 아닙니다.")
        if notice_pos > mix_start or mix_start < 0:
            raise SystemExit(f"[검증 실패] {eid}: 종료된 페이지의 상단 안내가 하단 믹스 카드와 이어지지 않습니다.")
    # 2027-01-02 버드 피드백 3번: 원문 출처 링크 + 확인일(verified_at, 있는 이벤트만)
    src_url = str(ev.get("url") or "").strip()
    if src_url.startswith(("https://", "http://")):
        if 'class="detail-source"' not in text or f'href="{esc(src_url)}"' not in text:
            raise SystemExit(f"[검증 실패] {eid}: 상세 페이지에 원문 출처(.detail-source) 링크가 없습니다.")
        va = str(ev.get("verified_at") or "").strip()
        if va and f"확인일 {esc(va[:10])}" not in text:
            raise SystemExit(f"[검증 실패] {eid}: 상세 페이지에 확인일(verified_at={va[:10]})이 표시되지 않았습니다.")
    elif 'class="detail-source"' in text:
        raise SystemExit(f"[검증 실패] {eid}: 원문 URL이 없는데 원문 출처(.detail-source)가 들어 있습니다.")
    # 2027-01-02 버드 피드백 6번: 개인 초대·대가성 안내(disclosure)와 선착순 조기 마감 안내
    disclosure = str(ev.get("disclosure") or "").strip()
    if disclosure and (f'<p class="detail-disclosure" role="note">{esc(disclosure)}</p>' not in text):
        raise SystemExit(f"[검증 실패] {eid}: disclosure 안내(.detail-disclosure)가 상세 페이지에 없습니다.")
    if not disclosure and 'class="detail-disclosure"' in text:
        raise SystemExit(f"[검증 실패] {eid}: disclosure 필드가 없는데 .detail-disclosure가 들어 있습니다.")
    if is_first_come_event(ev):
        if f'<p class="firstcome-note" role="note">{esc(FIRSTCOME_NOTICE)}</p>' not in text:
            raise SystemExit(f"[검증 실패] {eid}: 선착순 이벤트인데 조기 마감 안내(.firstcome-note)가 없습니다.")
    elif 'class="firstcome-note"' in text:
        raise SystemExit(f"[검증 실패] {eid}: 선착순 이벤트가 아닌데 조기 마감 안내가 들어 있습니다.")
    # 2027-01-03 조건 경고 스트립(B) — 진행 중 + 확인할 조건이 있을 때만 참여 버튼 바로 위에 한 줄
    cond_items = detail_condition_items(ev, ongoing)
    if cond_items:
        expected_strip = (
            f'<p class="cond-warn-strip" role="note">⚠ 참여 전 확인: {esc(" · ".join(cond_items))}</p>'
        )
        if expected_strip not in text:
            raise SystemExit(f"[검증 실패] {eid}: 조건 경고 스트립(.cond-warn-strip)이 없거나 문구가 다릅니다: {expected_strip}")
        strip_pos = text.find('class="cond-warn-strip"')
        cta_pos = text.find('class="detail-actions')
        if not (0 <= strip_pos < cta_pos):
            raise SystemExit(f"[검증 실패] {eid}: 조건 경고 스트립이 참여 버튼(.detail-actions) 바로 위에 있지 않습니다.")
    elif 'class="cond-warn-strip"' in text:
        raise SystemExit(f"[검증 실패] {eid}: 확인할 조건이 없는데 조건 경고 스트립(.cond-warn-strip)이 들어 있습니다.")
    if ".cond-warn-strip {" not in text:
        raise SystemExit(f"[검증 실패] {eid}: 조건 경고 스트립 스타일(.cond-warn-strip)이 없습니다.")
    if not ongoing:
        ann_raw = str(ev.get("announced") or "").strip()
        if ann_raw and 'class="ended-ann"' not in text:
            raise SystemExit(f"[검증 실패] {eid}: 종료 이벤트인데 발표일이 종료 안내(.ended-ann)에 없습니다.")
        if not ann_raw and 'class="ended-ann"' in text:
            raise SystemExit(f"[검증 실패] {eid}: 발표일이 없는데 종료 안내에 .ended-ann이 들어 있습니다.")
    # 검색용 <title>: 45~58자 (2027-01-01 CTR 개선) — 이벤트명 + 경품 + '| 피넛Pick' · 마감 건은 '[마감] ' 접두
    tm = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    if not tm:
        raise SystemExit(f"[검증 실패] {eid}: <title>이 없습니다.")
    title_raw = tm.group(1)
    title_dec = html.unescape(title_raw)
    if len(title_dec) > DETAIL_TITLE_MAX_CHARS:
        raise SystemExit(f"[검증 실패] {eid}: <title>이 {DETAIL_TITLE_MAX_CHARS}자를 넘습니다 ({len(title_dec)}자): {title_dec}")
    if title_dec != detail_page_title(ev, ended=not ongoing):
        raise SystemExit(f"[검증 실패] {eid}: <title>이 detail_page_title과 다릅니다: {title_dec}")
    ended_prefix_ok = (not ongoing) == title_dec.startswith(DETAIL_TITLE_ENDED_PREFIX)
    if not ended_prefix_ok:
        raise SystemExit(f"[검증 실패] {eid}: <title> '[마감] ' 접두가 진행 상태와 다릅니다: {title_dec}")
    name_in_title = _meta_without_ellipsis(ev.get("title")) or "피넛Pick 이벤트"
    core_title = title_dec[len(DETAIL_TITLE_ENDED_PREFIX):] if title_dec.startswith(DETAIL_TITLE_ENDED_PREFIX) else title_dec
    if core_title.endswith(DETAIL_TITLE_SUFFIX):
        core_title = core_title[: -len(DETAIL_TITLE_SUFFIX)]
    if not core_title:
        raise SystemExit(f"[검증 실패] {eid}: <title> 핵심 제목이 비어 있습니다: {title_dec}")
    if not (name_in_title.startswith(core_title) or core_title.startswith(name_in_title)):
        raise SystemExit(f"[검증 실패] {eid}: <title>이 이벤트명과 무관합니다: {title_dec}")
    if "…" in title_dec or "..." in title_dec:
        raise SystemExit(f"[검증 실패] {eid}: <title>에 말줄임표가 들어 있습니다: {title_dec}")
    # <h1>·본문 제목은 절대 자르지 않고 원문 그대로 (2026-12-28 지시)
    if f'<h1 class="detail-title">{esc(ev.get("title") or "이벤트")}</h1>' not in text:
        raise SystemExit(f"[검증 실패] {eid}: <h1> 이벤트 제목이 원문 그대로가 아닙니다.")
    # 쿠팡 파트너스 첫 클릭 팝업 모달: index.html과 같은 마크업·키·지표
    assert_no_partner_modal(text, f"{eid} (/e/ 상세)")
    # meta description 세분 검증: '…'·'...' 절단 금지, 마침표로 끝나는 완결된 문장,
    # 앞쪽 80자 안에 4요소(경품·당첨·마감·참여방식) 코어가 그대로 시작, 전체 110자 이하
    m_desc = re.search(r'<meta name="description" content="([^"]*)">', text)
    desc_decoded = html.unescape(m_desc.group(1)) if m_desc else ""
    if "…" in desc_decoded or "..." in desc_decoded:
        raise SystemExit(f"[검증 실패] {eid}: meta description이 '…'로 잘렸습니다: {desc_decoded}")
    if not desc_decoded.endswith("."):
        raise SystemExit(f"[검증 실패] {eid}: meta description이 완결된 문장이 아닙니다: {desc_decoded}")
    desc_core, _ = _detail_core(ev)
    if len(desc_core) > DETAIL_META_DESC_FRONT_CHARS or not desc_decoded.startswith(desc_core):
        raise SystemExit(f"[검증 실패] {eid}: meta description 앞쪽 {DETAIL_META_DESC_FRONT_CHARS}자 안 4요소 코어가 아닙니다: {desc_decoded}")
    if len(desc_decoded) > DETAIL_META_DESC_MAX_CHARS:
        raise SystemExit(f"[검증 실패] {eid}: meta description이 {DETAIL_META_DESC_MAX_CHARS}자를 넘습니다 ({len(desc_decoded)}자): {desc_decoded}")
    if desc_decoded != detail_meta_description(ev, today, ended=not ongoing):
        raise SystemExit(f"[검증 실패] {eid}: meta description이 detail_meta_description과 다릅니다: {desc_decoded}")
    assert_meta_description(text, f"{eid} (/e/ 상세)", max_len=DETAIL_META_DESC_MAX_CHARS, raw_max_len=DETAIL_META_DESC_RAW_MAX_CHARS)


def ended_card_html(ev: dict, dl: datetime, today: date) -> str:
    eid = str(ev.get("id"))
    win = parse_winners(ev.get("winners"))
    cat = ev.get("category")
    badges = ['<span class="pill ended">마감됨</span>']
    if ev.get("how"):
        badges.append(f'<span class="pill how"><i class="pdot"></i>{esc(ev.get("how"))}</span>')
    if cat in CATEGORY_NAME:
        badges.append(f'<span class="pill cat">{esc(CATEGORY_NAME[cat])}</span>')
    if win >= 50:
        badges.append(f'<span class="pill highwin">당첨 {win}명</span>')
    badges.append(card_share_button_html(eid, ev.get("title") or "", with_title_attr=False))
    deadline_text = fmt_deadline_text(ev, dl, today)
    meta = [f'<span class="meta-deadline">마감 <time datetime="{esc(dl.isoformat())}">{esc(deadline_text)}</time></span>']
    announced_text = fmt_announced(ev, today)
    if announced_text:
        meta.append(f'<span>발표 {esc(announced_text)}</span>')
    if ev.get("winners"):
        meta.append(f'<span>당첨 {esc(ev.get("winners"))}</span>')
    if ev.get("channel"):
        meta.append(f'<span>{esc(ev.get("channel"))}</span>')
    detail_href = f"{EVENT_DETAIL_PREFIX}{esc(eid)}/"
    lines = [
        f'  <article class="card ended-card" data-id="{esc(eid)}">',
        f'    <div class="badges">{"".join(badges)}</div>',
        '    <div class="card-main">',
        '      <div class="card-text">',
        f'        <h2 class="title"><a class="title" href="{detail_href}">{esc(ev.get("title"))}</a></h2>',
    ]
    if ev.get("org"):
        lines.append(f'        <p class="org">{esc(ev.get("org"))}</p>')
    lines += [
        "      </div>",
        "    </div>",
        '    <p class="reward"><svg class="glyph" aria-hidden="true"><use href="#glyph-gift"></use></svg>'
        f'<span>{esc(ev.get("reward") or "혜택 미표기")}</span></p>',
        f'    <p class="meta">{"".join(meta)}</p>',
        card_toggles_html(eid),
        "  </article>",
    ]
    return "\n".join(lines)


def build_ended_jsonld(count: int, today: date) -> str:
    name = "마감된 기프티콘 이벤트 아카이브 | 피넛Pick"
    desc = "최근 30일 안에 마감된 기프티콘·설문·퀴즈 이벤트를 모아 놓은 피넛Pick 마감 아카이브. 발표일과 당첨 인원을 확인하고 지금 진행 중인 이벤트로 이동하세요."
    graph = [
        {
            "@type": "CollectionPage",
            "@id": ARCHIVE_URL + "#webpage",
            "url": ARCHIVE_URL,
            "name": name,
            "description": desc,
            "inLanguage": "ko-KR",
            "isPartOf": {"@id": SITE + "/#website"},
            "breadcrumb": {"@id": ARCHIVE_URL + "#breadcrumb"},
            "dateModified": today.isoformat(),
            "publisher": {"@id": SITE + "/#organization"},
            "author": {"@id": SITE + "/#organization"},
        },
        {
            "@type": "BreadcrumbList",
            "@id": ARCHIVE_URL + "#breadcrumb",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
                {"@type": "ListItem", "position": 2, "name": "마감 아카이브", "item": ARCHIVE_URL},
            ],
        },
        site_org_node(),
    ]
    data = {"@context": "https://schema.org", "@graph": graph}
    # JSON-LD 압축 직렬화(들여쓰기·개행 없음 — 내용 그대로).
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def build_ended_html(visible, over30_count: int, stats: dict, today: date) -> str:
    """/ended/ 마감 아카이브 — 최근 30일 안에 마감된 이벤트 목록(최근 마감순) + 상단 진행 중 이벤트 버튼."""
    n = len(visible)
    date_label = f"{today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"
    title = "마감된 기프티콘 이벤트 아카이브 (최근 30일) | 피넛Pick"
    desc = fit_meta_description(ENDED_META_DESC)
    jsonld = build_ended_jsonld(n, today)
    page_share_aria = "마감된 기프티콘 이벤트 아카이브 페이지 링크 공유하기"
    page_share_script = build_page_share_script(ARCHIVE_URL, "마감된 기프티콘 이벤트 아카이브 · 피넛Pick", page_share_aria)

    if visible:
        cards_html = "\n".join(ended_card_html(ev, dl, today) for ev, dl in visible)
    else:
        cards_html = (
            '  <div class="empty">\n'
            '    <p class="empty-title">최근 30일 안에 마감된 이벤트가 없습니다.</p>\n'
            '    <p class="empty-sub"><a href="../">피넛Pick 진행 중 이벤트 보기</a></p>\n'
            "  </div>"
        )
    over_note = (
        f'  <p class="archive-note">마감 후 30일이 지난 이벤트 {over30_count}건은 이 목록에서 내려갔습니다.</p>\n'
        if over30_count
        else ""
    )

    dau_script = dau_track_script("other")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{ARCHIVE_URL}">
<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{ARCHIVE_URL}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{SITE}/og-image.png?v=9">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="피넛Pick · 무로그인 기프티콘 이벤트 모음">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{SITE}/og-image.png?v=9">
<meta name="theme-color" content="#F7F6F3">
{ICON_LINKS_HTML}
<style>{LANDING_CSS}{ENDED_EXTRA_CSS}{TOP_SIDE_CSS}{PAGE_SHARE_CSS}{CARD_SHARE_CSS}{TOGGLES_CSS}</style>
<script type="application/ld+json">
{jsonld}
</script>
</head>
<body>
{SPRITE_SVG}
<main class="wrap">

  <header class="top detail-top">
    <div>
      <a class="back-link" href="/">← 이벤트 전체 보기</a>
      <p class="crumb"><a href="../">피넛Pick</a> › <span>마감 아카이브</span></p>
      <h1 class="brand">마감된 기프티콘 이벤트 아카이브</h1>
    </div>
    <div class="top-side">
      {build_page_share_button(page_share_aria)}
      <p class="today">{date_label} 기준</p>
    </div>
  </header>

  <a class="btn btn-key cta-top" href="https://peanutpick.com/">{ARCHIVE_TOP_CTA}</a>

  <p class="intro">최근 30일 안에 마감된 이벤트 {n}건입니다. 카드를 누르면 이벤트별 상세 페이지로 이동하며, 발표일이 확인되는 건은 함께 표시합니다.</p>
{over_note}
  <div class="list-head">
    <p>마감된 이벤트 {n}건 · 최근 마감순</p>
  </div>

  <div class="list" aria-label="마감된 이벤트 목록">
{cards_html}
  </div>

  <nav class="more" aria-label="더 보기">
    <h2>더 보기</h2>
    <ul>
      <li><a href="../">지금 진행 중인 이벤트 ({stats["active"]}건)</a></li>
      <li><a href="../coffee/">커피·음료 무료 기프티콘 이벤트</a></li>
      <li><a href="../voucher/">상품권·포인트·네이버페이 이벤트</a></li>
      <li><a href="../no-login/">무로그인 이벤트</a></li>
    </ul>
  </nav>

  {site_footer_html()}

</main>
{page_share_script}
{CARD_SHARE_SCRIPT}
{TOGGLES_SCRIPT}
{dau_script}
</body>
</html>
"""


def validate_ended_html(text: str, expected_cards: int) -> None:
    hub_cta.assert_alert_sheet(text, "/ended/")
    em = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    ended_title = html.unescape(em.group(1)) if em else ""
    if ended_title != "마감된 기프티콘 이벤트 아카이브 (최근 30일) | 피넛Pick" or len(ended_title) > MAX_NAVER_TITLE_CHARS:
        raise SystemExit(f"[검증 실패] /ended/: <title>이 예상과 다르거나 40자를 넘습니다: {ended_title!r}")
    if f'<link rel="canonical" href="{ARCHIVE_URL}">' not in text:
        raise SystemExit("[검증 실패] /ended/: canonical이 잘못됐습니다.")
    if f'<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">' not in text:
        raise SystemExit("[검증 실패] /ended/: RSS alternate 링크가 없습니다.")
    if 'name="robots" content="index, follow' not in text:
        raise SystemExit("[검증 실패] /ended/: robots가 index, follow가 아닙니다.")
    if ARCHIVE_TOP_CTA not in text:
        raise SystemExit("[검증 실패] /ended/: 상단 '지금 진행 중 이벤트 보기 →' 버튼이 없습니다.")
    if text.count('<article class="card ended-card"') != expected_cards:
        raise SystemExit(f"[검증 실패] /ended/: 카드 {text.count('<article class=\"card ended-card\"')}개 ≠ 기대 {expected_cards}건")
    assert_card_title_links(text, expected_cards, "/ended/")
    assert_meta_description(text, "/ended/")
    assert_site_footer(text, "/ended/")
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', text, flags=re.S)
    if not blocks:
        raise SystemExit("[검증 실패] /ended/: JSON-LD 블록이 없습니다.")
    for i, b in enumerate(blocks, 1):
        try:
            json.loads(b)
        except json.JSONDecodeError as e:
            raise SystemExit(f"[검증 실패] /ended/ JSON-LD #{i} 파싱 오류: {e}")
    assert_no_partner_modal(text, "/ended/")
    # 전체 페이지 통일 UX: 상단 페이지 공유(#shareBtn) + 카드마다 공유 아이콘(.card-share-btn) + '자세히 보기' 버튼 없음
    if 'id="shareBtn"' not in text or 'class="share-btn"' not in text:
        raise SystemExit("[검증 실패] /ended/: 상단 페이지 공유 버튼(#shareBtn)이 없습니다.")
    if '#glyph-share' not in text or '#glyph-check' not in text:
        raise SystemExit("[검증 실패] /ended/: 공유 아이콘 심볼(#glyph-share/#glyph-check)이 없습니다.")
    share_count = text.count('class="card-share-btn"')
    if share_count != expected_cards:
        raise SystemExit(f"[검증 실패] /ended/: 카드 공유 버튼 {share_count}개 ≠ 카드 {expected_cards}개")
    if "자세히 보기" in text:
        raise SystemExit("[검증 실패] /ended/: 카드에 '자세히 보기' 버튼이 남아 있습니다.")
    if f'var SHARE_URL = "{ARCHIVE_URL}";' not in text:
        raise SystemExit("[검증 실패] /ended/: 페이지 공유 주소가 canonical과 다릅니다.")
    if 'class="back-link" href="/"' not in text or "← 이벤트 전체 보기" not in text:
        raise SystemExit("[검증 실패] /ended/: 상단 뒤로가기 링크(.back-link)가 없습니다.")
    if 'font-weight: 700; color: #8A5325;' not in text:
        raise SystemExit("[검증 실패] /ended/: 뒤로가기 링크(.back-link)가 N1 accent(#8A5325) 굵은 글씨가 아닙니다.")
    n_int_toggle = text.count('<button class="toggle" type="button" data-toggle="interest"')
    n_done_toggle = text.count('<button class="toggle" type="button" data-toggle="done"')
    if n_int_toggle != expected_cards or n_done_toggle != expected_cards:
        raise SystemExit(f"[검증 실패] /ended/: 카드 관심/완료 토글({n_int_toggle}/{n_done_toggle})이 카드 수({expected_cards})와 다릅니다.")
    if 'id="glyph-bookmark"' not in text or "eventhub." not in text:
        raise SystemExit("[검증 실패] /ended/: 관심/완료 토글 아이콘·저장 키(eventhub.)가 없습니다.")


# ────────────────────────────── 9) 퀴즈 정답 모음 (/answers/) ──────────────────────────────

ANSWERS_EXTRA_CSS = """
  .answers-intro { font-size: 13.5px; line-height: 1.6; color: var(--quiet); padding: 0 2px; }
  .answers-intro strong { color: var(--text); font-weight: 700; }
  .answer-box { background: var(--amber-soft); border-radius: var(--radius-part); padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; }
  .answer-label { font-size: 11.5px; font-weight: 800; letter-spacing: .02em; line-height: 1.4; color: var(--amber); }
  .answer-text { font-size: 14px; font-weight: 700; line-height: 1.5; color: var(--text); }
  .btn-line { flex: none; padding: 0 12px; background: var(--card); color: var(--text); border: 1px solid var(--fill); font-size: 13px; }
  /* 2027-01-01: 오늘의 앱테크 퀴즈 정답 바로가기 — quiz.json 교차 확인 정답 링크 목록 */
  .answers-quiz { display: flex; flex-direction: column; gap: 6px; }
  .answers-quiz h2 { font-size: 15px; font-weight: 800; line-height: 1.4; color: var(--text); margin: 0 2px; }
  .answers-quiz-note { font-size: 12.5px; line-height: 1.55; color: var(--quiet); margin: 0 2px 2px; }
  .quiz-links { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
  .quiz-links a { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 8px; padding: 10px 12px; background: var(--card); border: 1px solid var(--fill); border-radius: var(--radius-part); text-decoration: none; color: var(--text); }
  .quiz-links a:active { background: var(--amber-soft); }
  .quiz-links .ql-name { font-size: 13px; font-weight: 800; line-height: 1.45; }
  .quiz-links .ql-sub { font-size: 12.5px; color: var(--quiet); line-height: 1.45; }
  .quiz-links .ql-ans { margin-left: auto; font-size: 12.5px; font-weight: 700; color: var(--amber); white-space: nowrap; }
  .quiz-links .ql-ans strong { font-size: 14px; font-weight: 800; color: var(--text); }
"""


def answers_description(n: int, today: date, quiz_n: int = 0) -> str:
    label = f"{today.month}월 {today.day}일"
    quiz_part = (
        f" 공개 정답 정리 2곳 이상에서 교차 확인한 오늘의 앱테크 퀴즈 정답 {quiz_n}선도 함께 확인하세요." if quiz_n else ""
    )
    return (
        f"{label} 기준 정답이 확인된 진행 중 퀴즈·OX·초성 이벤트 {n}건의 정답과 참여 링크를 한곳에 모은 피넛Pick 퀴즈 정답 페이지. "
        "초성 퀴즈·이모지 퀴즈·OX 퀴즈 정답을 확인하고 마감 전에 바로 참여하세요." + quiz_part
    )


def answers_meta_description(n: int, today: date, quiz_n: int = 0) -> str:
    """meta description용 문구 (95~115자). '퀴즈 이벤트' 앞머리 배치 — 2027-01-02 5대 핵심 키워드."""
    label = f"{today.month}월 {today.day}일"
    if quiz_n:
        raw = (
            f"퀴즈 이벤트 정답 모음 — {label} 기준 정답이 확인된 퀴즈·OX·초성 이벤트 {n}건과 "
            f"앱테크 퀴즈 정답 {quiz_n}선을 모았습니다. 공식 원문으로 검증해 매일 업데이트하며 마감 전에 바로 참여하세요."
        )
    else:
        raw = (
            f"퀴즈 이벤트 정답 모음 — {label} 기준 정답이 확인된 퀴즈·OX·초성 이벤트 {n}건을 모았습니다. "
            "공식 원문을 검증해 매일 업데이트하며 마감 전에 정답을 확인하고 바로 참여하세요."
        )
    text = fit_meta_description(raw, max_chars=HUB_META_DESC_MAX_CHARS, target_chars=HUB_META_DESC_MAX_CHARS)
    if not (HUB_META_DESC_MIN_CHARS <= len(text) <= HUB_META_DESC_MAX_CHARS):
        raise SystemExit(
            f"[검증 실패] /answers/: meta description이 {len(text)}자로 {HUB_META_DESC_MIN_CHARS}~{HUB_META_DESC_MAX_CHARS}자 범위를 벗어났습니다: {text}"
        )
    return text


def quiz_basis_label(quiz_data: dict | None, quiz_items: list[dict]) -> str:
    """quiz.json 기준 시각 라벨 — 예: '2027년 1월 1일 17:05 기준'."""
    raw_date = str((quiz_data or {}).get("updated_at") or "").strip()
    label = raw_date
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", raw_date)
    if m:
        label = f"{int(m.group(1))}년 {int(m.group(2))}월 {int(m.group(3))}일"
    t = str((quiz_items[0] if quiz_items else {}).get("checked_at") or "").strip()
    if re.fullmatch(r"\d{2}:\d{2}", t):
        label = (label + " " + t).strip()
    return (label + " 기준") if label else ""


def answers_quiz_section_html(quiz_data: dict | None, quiz_items: list[dict] | None) -> str:
    """/answers/의 '오늘의 앱테크 퀴즈 정답 바로가기' 섹션 — quiz.json의 교차 확인 정답만."""
    quiz_items = [it for it in (quiz_items or []) if isinstance(it, dict)]
    if not quiz_items:
        return ""
    basis = quiz_basis_label(quiz_data, quiz_items)
    rows = []
    for it in quiz_items:
        slug = esc(str(it.get("slug") or ""))
        app = esc(str(it.get("app") or "").strip())
        quiz = esc(str(it.get("quiz") or "").strip())
        subject = esc(" ".join(str(it.get("subject") or "").split()))
        answer = esc(" ".join(str(it.get("answer") or "").split()))
        name = " ".join(p for p in (str(it.get("app") or "").strip(), str(it.get("quiz") or "").strip()) if p)
        rows.append(
            f'      <li><a href="../quiz/{slug}/"><span class="ql-name">{esc(name)}</span>'
            f'<span class="ql-sub">{subject}</span><span class="ql-ans">정답 <strong>{answer}</strong></span></a></li>'
        )
    return (
        '  <section class="answers-quiz" aria-label="오늘의 앱테크 퀴즈 정답 바로가기">\n'
        f"    <h2>{QUIZ_ANSWERS_HEADING}</h2>\n"
        f'    <p class="answers-quiz-note">{esc(basis)} 공개 정답 정리 2곳 이상에서 교차 확인한 앱테크 퀴즈 {len(quiz_items)}건입니다. '
        '문제·입력 방법·확인 출처는 각 퀴즈를 누르면 볼 수 있습니다.</p>\n'
        '    <ol class="quiz-links">\n' + "\n".join(rows) + "\n    </ol>\n  </section>"
    )


def answers_faq_items(items, stats: dict, today: date, quiz_items: list[dict] | None = None) -> list[tuple[str, str]]:
    """자주 묻는 질문 3문항(퀴즈 정답이 확인되면 앱테크 퀴즈 1문항 추가) — 화면 표시 HTML과 FAQPage JSON-LD가 같은 문장을 쓴다."""
    quiz_items = [it for it in (quiz_items or []) if isinstance(it, dict)]
    n = len(items)
    label = f"{today.month}월 {today.day}일"
    nologin = sum(1 for ev, _ in items if str(ev.get("how") or "").strip() == "무로그인")
    other = n - nologin
    if n:
        q3 = (
            f"정답이 확인된 퀴즈 이벤트 {n}건 중 <strong>{nologin}건</strong>이 로그인·본인인증 없이 참여하는 무로그인 공고입니다. "
            + (
                f"나머지 {other}건은 SNS·앱·로그인 등 참여 조건이 있으니 카드의 참여 방식 배지를 확인하세요. "
                if other
                else "지금은 모두 무로그인으로 바로 참여할 수 있습니다. "
            )
            + '무로그인 공고만 따로 보려면 <a href="../no-login/">무로그인 이벤트 모음</a>에서 확인하세요.'
        )
    else:
        q3 = (
            "지금은 정답이 확인된 진행 중 퀴즈 이벤트가 없습니다. 새 퀴즈 이벤트가 정답과 함께 올라오면 이 페이지에 자동으로 표시됩니다. "
            '무로그인 공고는 <a href="../no-login/">무로그인 이벤트 모음</a>에서 확인하세요.'
        )
    return [
        (
            "퀴즈 이벤트 정답 모음에는 어떤 이벤트가 있나요?",
            f"{label} 기준 피넛Pick에 올라온 진행 중 이벤트 {stats['active']}건 가운데, "
            f"메모에 실제 정답이 확인된 퀴즈·OX·초성 공고 <strong>{n}건</strong>을 모았습니다. "
            "각 카드에서 정답과 마감일을 확인하고 '바로 참여하기 →'를 눌러 공식 참여 페이지로 이동할 수 있습니다.",
        ),
        (
            "초성 퀴즈·OX 퀴즈 정답은 어디서 확인하나요?",
            "이 페이지의 각 카드에 강조 표시된 <strong>정답</strong>에서 이벤트 메모에 적힌 정답 값을 한눈에 볼 수 있습니다. "
            "정답은 이벤트 원문을 요약한 것이라 변경될 수 있으니 참여 전에 카드 제목을 눌러 상세 페이지나 공식 페이지를 한 번 더 확인하세요.",
        ),
        ("퀴즈 이벤트는 로그인 없이 참여할 수 있나요?", q3),
    ] + (
        [
            (
                "오늘의 앱테크 퀴즈 정답(신한 쏠퀴즈·KB Pay·캐시워크 등)은 어디서 확인하나요?",
                f"{label} 기준 공개 정답 정리 2곳 이상에서 같은 날짜·같은 회차로 교차 확인한 앱테크 퀴즈 <strong>{len(quiz_items)}건</strong>의 "
                f"정답을 이 페이지 위쪽 '{QUIZ_ANSWERS_HEADING}'에 정리했습니다. 문제·입력 방법·확인 출처는 각 퀴즈 상세 페이지와 "
                '<a href="../quiz/">오늘의 퀴즈 정답 TOP 10</a>에서 확인하세요.',
            )
        ]
        if quiz_items
        else []
    )


def answers_card_html(ev: dict, dl: datetime, today: date) -> str:
    eid = str(ev.get("id"))
    days = max(0, days_until(dl.date(), today))
    dday = "D-DAY" if days <= 0 else f"D-{days}"
    dday_cls = "pill dday hot" if days <= 1 else ("pill dday warm" if days <= 3 else "pill dday")
    win = parse_winners(ev.get("winners"))
    cat = ev.get("category")

    badges = [f'<span class="{dday_cls}">{dday}</span>']
    if ev.get("how"):
        badges.append(f'<span class="pill how"><i class="pdot"></i>{esc(ev.get("how"))}</span>')
    if cat in CATEGORY_NAME:
        badges.append(f'<span class="pill cat">{esc(CATEGORY_NAME[cat])}</span>')
    if win >= 50:
        badges.append(f'<span class="pill highwin">당첨 {win}명</span>')
    # 배지 구성은 메인 카드(ssr_card_html)와 동일: D-DAY · how · category · highwin + 공유 버튼 (channel은 배지가 아니라 meta 줄에)
    badges.append(card_share_button_html(eid, ev.get("title") or ""))

    # meta 줄도 메인 카드와 동일한 순서: 마감 · 당첨 · 발표 · channel
    dead_text = "마감 " + fmt_short_date(ev.get("deadline"), today)
    if ev.get("deadline_time"):
        dead_text += f" {esc(ev.get('deadline_time'))}"
    meta = [
        '<span class="meta-deadline">마감 '
        f'<time datetime="{esc(dl.isoformat())}">{esc(dead_text[len("마감 "):])}</time></span>'
    ]
    if ev.get("winners"):
        meta.append(f'<span>당첨 {esc(ev.get("winners"))}</span>')
    if ev.get("announced"):
        meta.append(f'<span>발표 {esc(fmt_short_date(ev.get("announced"), today))}</span>')
    if ev.get("channel"):
        meta.append(f'<span>{esc(ev.get("channel"))}</span>')

    detail_href = f"../{EVENT_DETAIL_PREFIX.strip('/')}/{esc(eid)}/"
    answer = extract_verified_answer(ev.get("note") or "")
    snippet = f"정답: {answer}" if answer else ""
    lines = [
        f'  <article class="card answer-card" data-id="{esc(eid)}">',
        f'    <div class="badges">{"".join(badges)}</div>',
        '    <div class="card-main">',
        '      <div class="card-text">',
        f'        <h2 class="title"><a class="title" href="{detail_href}">{esc(ev.get("title"))}</a></h2>',
    ]
    if ev.get("org"):
        lines.append(f'        <p class="org">{esc(ev.get("org"))}</p>')
    lines += [
        "      </div>",
        "    </div>",
        '    <p class="reward"><svg class="glyph" aria-hidden="true"><use href="#glyph-gift"></use></svg>'
        f'<span>{esc(ev.get("reward") or "혜택 미표기")}</span></p>',
        '    <div class="answer-box">',
        f'      <p class="answer-text">{esc(snippet)}</p>',
        '    </div>',
        f'    <p class="meta">{"".join(meta)}</p>',
        '    <div class="actions">',
        f'      <a class="btn btn-key" href="{esc(safe_url(ev.get("url")))}" target="_blank" rel="noopener noreferrer"'
        f' data-click-id="{esc(eid)}" data-click-title="{esc(ev.get("title"))}">바로 참여하기 →</a>',
        '    </div>',
        card_toggles_html(eid),
        '  </article>',
    ]
    return "\n".join(lines)


def build_answers_jsonld(items, stats: dict, faq: list[tuple[str, str]], today: date, quiz_data: dict | None = None, quiz_items: list[dict] | None = None) -> str:
    url = ANSWERS_URL
    name = f"{ANSWERS_TITLE} | 피넛Pick"
    quiz_items = [it for it in (quiz_items or []) if isinstance(it, dict)]
    desc = answers_description(len(items), today, len(quiz_items))
    elems = []
    for pos, (ev, dl) in enumerate(items, 1):
        desc_parts = [
            ev.get("org"),
            ev.get("reward"),
            "마감 " + fmt_short_date(ev.get("deadline"), today),
            answer_snippet(ev),
        ]
        elems.append(itemlist_elem(ev, pos, desc_parts))
    graph = [
        {
            "@type": "CollectionPage",
            "@id": url + "#webpage",
            "url": url,
            "name": name,
            "description": desc,
            "inLanguage": "ko-KR",
            "dateModified": today.isoformat(),
            "isPartOf": {"@id": SITE + "/#website"},
            "about": [
                {"@type": "Thing", "name": "퀴즈 정답"},
                {"@type": "Thing", "name": "초성 퀴즈 정답"},
                {"@type": "Thing", "name": "OX 퀴즈 정답"},
            ],
            "mainEntity": {"@id": url + "#itemlist"},
            **({"hasPart": [{"@id": url + "#quizlist"}, {"@id": url + "#faq"}]} if quiz_items else {}),
            "breadcrumb": {"@id": url + "#breadcrumb"},
            "publisher": {"@id": SITE + "/#organization"},
            "author": {"@id": SITE + "/#organization"},
            "significantLink": [SITE + "/", SITE + "/events.json", SITE + "/llms.txt", url + "#faq"],
        },
        {
            "@type": "BreadcrumbList",
            "@id": url + "#breadcrumb",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
                {"@type": "ListItem", "position": 2, "name": "퀴즈 정답 모음", "item": url},
            ],
        },
        {
            "@type": "ItemList",
            "@id": url + "#itemlist",
            "name": ANSWERS_TITLE,
            "description": f"{ANSWERS_TITLE} — {today.isoformat()} 기준 정답이 확인된 진행 중 퀴즈·OX·초성 이벤트 {len(elems)}건 (마감 임박순)",
            "numberOfItems": len(elems),
            "itemListOrder": "https://schema.org/ItemListOrderAscending",
            "itemListElement": elems,
        },
        *(
            [
                {
                    "@type": "ItemList",
                    "@id": url + "#quizlist",
                    "name": f"{QUIZ_ANSWERS_HEADING} — 오늘의 앱테크 퀴즈 정답 TOP {len(quiz_items)}",
                    "description": f"{quiz_basis_label(quiz_data, quiz_items)} 공개 정답 정리 2곳 이상에서 같은 날짜·같은 회차로 교차 확인한 앱테크 퀴즈 정답 {len(quiz_items)}건",
                    "numberOfItems": len(quiz_items),
                    "itemListOrder": "https://schema.org/ItemListOrderAscending",
                    "itemListElement": [
                        {
                            "@type": "ListItem",
                            "position": pos,
                            "name": f"{it.get('app') or ''} {it.get('quiz') or ''} 정답 {it.get('answer') or ''}".strip(),
                            "url": f"{QUIZ_URL}{it.get('slug')}/",
                            "description": " · ".join(
                                str(p) for p in (it.get("app"), it.get("quiz"), it.get("subject"), "정답 " + str(it.get("answer") or ""), it.get("answer_note")) if p
                            ),
                        }
                        for pos, it in enumerate(quiz_items, 1)
                    ],
                }
            ]
            if quiz_items
            else []
        ),
        {
            "@type": "FAQPage",
            "@id": url + "#faq",
            "name": f"{ANSWERS_TITLE} 자주 묻는 질문",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": q,
                    "acceptedAnswer": {"@type": "Answer", "text": re.sub(r"<[^>]+>", "", a)},
                }
                for q, a in faq
            ],
        },
    ]
    graph.append(site_org_node())
    data = {"@context": "https://schema.org", "@graph": graph}
    return json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")


def answers_page_title(today: date) -> str:
    # 2027-01-02 지시 템플릿: 퀴즈 이벤트 정답 모음 · 오늘의 무료 퀴즈 ({날짜}) | 피넛Pick
    return f"퀴즈 이벤트 정답 모음 · 오늘의 무료 퀴즈 ({today.month}/{today.day}) | 피넛Pick"


def build_answers_html(items, stats: dict, today: date, quiz_data: dict | None = None, quiz_items: list[dict] | None = None) -> str:
    "/answers/ 퀴즈 정답 모음 — 진행 중 퀴즈·OX·초성 이벤트 중 note에 실제 정답이 확인된 카드 목록 + quiz.json 교차 확인 앱테크 퀴즈 정답 바로가기."""
    url = ANSWERS_URL
    n = len(items)
    quiz_items = [it for it in (quiz_items or []) if isinstance(it, dict)]
    quiz_n = len(quiz_items)
    date_label = f"{today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"
    title = answers_page_title(today)
    desc = answers_meta_description(n, today, quiz_n)
    keywords = "퀴즈 이벤트, 퀴즈 이벤트 정답 모음, 퀴즈 정답 모음, 퀴즈 정답, 초성 퀴즈 정답, OX 퀴즈 정답, 이모지 퀴즈 정답, 앱테크 퀴즈 정답, 오늘의 퀴즈 정답, 기프티콘 퀴즈 이벤트, 무로그인 퀴즈 이벤트, 피넛Pick"
    faq = answers_faq_items(items, stats, today, quiz_items)
    jsonld = build_answers_jsonld(items, stats, faq, today, quiz_data, quiz_items)
    quiz_section = answers_quiz_section_html(quiz_data, quiz_items)

    if items:
        cards_html = "\n".join(answers_card_html(ev, dl, today) for ev, dl in items)
        intro = (
            f"{date_label} 기준 진행 중인 퀴즈·OX·초성 이벤트 가운데 정답이 확인된 "
            f"<strong>{n}건</strong>을 모았습니다. 카드의 정답을 확인하고 마감 전에 바로 참여하세요."
        )
        head = f"정답이 확인된 퀴즈 이벤트 {n}건 · 마감 임박순"
    else:
        cards_html = (
            '  <div class="empty">\n'
            '    <p class="empty-title">지금은 정답이 확인된 진행 중 퀴즈 이벤트가 없습니다.</p>\n'
            '    <p class="empty-sub"><a href="../">피넛Pick 진행 중 이벤트 보기</a></p>\n'
            "  </div>"
        )
        intro = (
            f"{date_label} 기준 정답이 확인된 진행 중인 퀴즈·OX·초성 이벤트가 아직 없습니다. "
            "새 퀴즈 이벤트가 정답과 함께 올라오면 이곳에 자동으로 표시됩니다."
        )
        head = "정답이 확인된 퀴즈 이벤트 0건"

    faq_lines = "\n".join(f'    <h3>{esc(q)}</h3>\n    <p>{a}</p>' for q, a in faq)
    page_share_aria = f"{ANSWERS_TITLE} 페이지 링크 공유하기"
    page_share_script = build_page_share_script(url, f"{ANSWERS_TITLE} · 피넛Pick", page_share_aria)

    dau_script = dau_track_script("other")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="keywords" content="{esc(keywords)}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{url}">
<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{SITE}/og-image.png?v=9">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="피넛Pick · 무로그인 기프티콘 이벤트 모음">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{SITE}/og-image.png?v=9">
<meta name="theme-color" content="#F7F6F3">
{ICON_LINKS_HTML}
<style>{LANDING_CSS}{DETAIL_EXTRA_CSS}{ANSWERS_EXTRA_CSS}{TOP_SIDE_CSS}{CARD_SHARE_CSS}{TOGGLES_CSS}</style>
<script type="application/ld+json">
{jsonld}
</script>
</head>
<body>
{SPRITE_SVG}
<main class="wrap">

  <header class="top detail-top">
    <div>
      <a class="back-link" href="/">← 이벤트 전체 보기</a>
      <p class="crumb detail-crumb"><a href="../">피넛Pick</a> › <span>퀴즈 정답 모음</span></p>
      <h1 class="brand">{ANSWERS_TITLE}</h1>
    </div>
    <div class="top-side">
      {build_page_share_button(page_share_aria)}
      <p class="today">{date_label} 기준</p>
    </div>
  </header>

  <p class="answers-intro">{intro}</p>

  <div class="list-head">
    <p>{head}</p>
  </div>

  <div class="list answers-list" aria-label="퀴즈 정답 이벤트 목록">
{cards_html}
  </div>

{quiz_section}

  <section class="qa" aria-label="자주 묻는 질문">
    <h2>자주 묻는 질문</h2>
{faq_lines}
  </section>

  <nav class="more" aria-label="더 보기">
    <h2>더 보기</h2>
    <ul>
      <li><a href="../">피넛Pick 전체 이벤트 ({stats["active"]}건)</a></li>
      <li><a href="../quiz/">오늘의 앱테크 퀴즈 정답 TOP 10</a></li>
      <li><a href="../giftcard/">기프티콘 이벤트 모음</a></li>
      <li><a href="../no-login/">무로그인 이벤트</a></li>
      <li><a href="../survey/">공공기관 설문 기프티콘 이벤트</a></li>
      <li><a href="../deadline/">오늘·3일 내 마감 임박 이벤트</a></li>
      <li><a href="../ended/">마감 아카이브</a></li>
    </ul>
  </nav>

  {site_footer_html()}

</main>
{CLICK_TRACK_SCRIPT}
{page_share_script}
{CARD_SHARE_SCRIPT}
{TOGGLES_SCRIPT}
{dau_script}
</body>
</html>
"""


def validate_answers_html(text: str, expected_cards: int, today: date) -> None:
    hub_cta.assert_alert_sheet(text, "/answers/")
    am = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    answers_title = html.unescape(am.group(1)) if am else ""
    if answers_title != answers_page_title(today) or len(answers_title) > MAX_NAVER_TITLE_CHARS:
        raise SystemExit(f"[검증 실패] /answers/: <title>이 예상과 다르거나 40자를 넘습니다: {answers_title!r}")
    if not answers_title.endswith(LANDING_TITLE_SUFFIX):
        raise SystemExit(f"[검증 실패] /answers/: <title>에 ' | 피넛Pick' 접미사가 없습니다: {answers_title!r}")
    if f'<link rel="canonical" href="{ANSWERS_URL}">' not in text:
        raise SystemExit("[검증 실패] /answers/: canonical이 잘못됐습니다.")
    if f'<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">' not in text:
        raise SystemExit("[검증 실패] /answers/: RSS alternate 링크가 없습니다.")
    if 'name="robots" content="index, follow' not in text:
        raise SystemExit("[검증 실패] /answers/: robots가 index, follow가 아닙니다.")
    if f'content="{SITE}/og-image.png?v=9"' not in text:
        raise SystemExit("[검증 실패] /answers/: og-image.png?v=9 가 없습니다.")
    if f'<h1 class="brand">{ANSWERS_TITLE}</h1>' not in text:
        raise SystemExit("[검증 실패] /answers/: h1 제목이 없습니다.")
    if '<a href="../giftcard/">기프티콘 이벤트 모음</a>' not in text:
        raise SystemExit("[검증 실패] /answers/: /giftcard/ 앵커('기프티콘 이벤트')가 없습니다.")
    if "← 이벤트 전체 보기" not in text:
        raise SystemExit("[검증 실패] /answers/: '← 이벤트 전체 보기' 링크가 없습니다.")
    n = text.count('<article class="card answer-card"')
    if n != expected_cards:
        raise SystemExit(f"[검증 실패] /answers/: 카드 {n}개 ≠ 기대 {expected_cards}건")
    assert_card_title_links(text, expected_cards, "/answers/")
    if expected_cards:
        if text.count("바로 참여하기 →") < expected_cards:
            raise SystemExit("[검증 실패] /answers/: 카드마다 '바로 참여하기 →' 버튼이 있어야 합니다.")
        if 'class="answer-box"' not in text:
            raise SystemExit("[검증 실패] /answers/: 정답 영역이 없습니다.")
        # 정답 박스에는 검증된 '정답: <값>'만 — '제출/댓글/입력/응모/찾아라/정답상' 같은 참여 문구 금지
        answer_texts = re.findall(r'<p class="answer-text">(.*?)</p>', text, flags=re.S)
        if len(answer_texts) != expected_cards:
            raise SystemExit(f"[검증 실패] /answers/: 정답 상자 {len(answer_texts)}개 ≠ 카드 {expected_cards}건")
        for raw in answer_texts:
            shown = html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()
            if not shown.startswith("정답: ") or len(shown) <= len("정답: "):
                raise SystemExit(f"[검증 실패] /answers/: 정답 상자가 '정답: <값>' 형식이 아닙니다: {shown!r}")
            for bad in ("제출", "댓글", "입력", "응모", "찾아라", "정답상"):
                if bad in shown:
                    raise SystemExit(f"[검증 실패] /answers/: 정답 상자에 금지 문구 '{bad}'가 있습니다: {shown!r}")
        if "정답 힌트" in text:
            raise SystemExit("[검증 실패] /answers/: '정답 힌트' 문구가 남아 있습니다.")
        # 카드 배지·메타 줄은 메인(/) 카드와 동일 — channel은 배지가 아니라 meta 줄에만
        if 'class="pill channel"' in text:
            raise SystemExit("[검증 실패] /answers/: 배지에 channel pill이 남아 있습니다.")
        for seg in re.findall(r'<p class="meta">(.*?)</p>', text, flags=re.S):
            if 'class="meta-deadline"' not in seg:
                raise SystemExit("[검증 실패] /answers/: 카드 meta 줄에 마감 표시가 없습니다.")
        if 'href="../e/' not in text:
            raise SystemExit("[검증 실패] /answers/: /e/{id}/ 상세 페이지 링크가 없습니다.")
        if "data-click-id=" not in text:
            raise SystemExit("[검증 실패] /answers/: 참여 클릭 집계(data-click-id)가 없습니다.")
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', text, flags=re.S)
    if not blocks:
        raise SystemExit("[검증 실패] /answers/: JSON-LD 블록이 없습니다.")
    types: set[str] = set()
    faq_count = 0
    quiz_count = None
    for i, b in enumerate(blocks, 1):
        try:
            obj = json.loads(b)
        except json.JSONDecodeError as e:
            raise SystemExit(f"[검증 실패] /answers/ JSON-LD #{i} 파싱 오류: {e}")
        for node in obj.get("@graph", [obj]):
            t = node.get("@type")
            if isinstance(t, str):
                types.add(t)
            if t == "FAQPage":
                faq_count = len(node.get("mainEntity") or [])
            if t == "ItemList" and node.get("@id") == ANSWERS_URL + "#quizlist":
                quiz_count = int(node.get("numberOfItems") or 0)
    for need in ("CollectionPage", "BreadcrumbList", "FAQPage"):
        if need not in types:
            raise SystemExit(f"[검증 실패] /answers/: {need} JSON-LD가 없습니다.")
    expected_faq = 3 + (1 if 'class="answers-quiz"' in text else 0)
    if faq_count != expected_faq:
        raise SystemExit(f"[검증 실패] /answers/: FAQ 문항이 {expected_faq}개여야 하는데 {faq_count}개입니다.")
    # 2027-01-01: '오늘의 앱테크 퀴즈 정답 바로가기' 섹션과 #quizlist ItemList는 항상 함께(개수도 같아야) 있다
    quiz_sec = re.search(r'<section class="answers-quiz".*?</section>', text, flags=re.S)
    quiz_rows = quiz_sec.group(0).count('<li><a href="../quiz/') if quiz_sec else 0
    if quiz_sec:
        if quiz_count is None or quiz_count < 1:
            raise SystemExit("[검증 실패] /answers/: 앱테크 퀴즈 섹션이 있는데 #quizlist ItemList가 없습니다.")
        if quiz_rows != quiz_count:
            raise SystemExit(f"[검증 실패] /answers/: 앱테크 퀴즈 링크 {quiz_rows}개 ≠ #quizlist {quiz_count}건")
        if f'<h2>{QUIZ_ANSWERS_HEADING}</h2>' not in quiz_sec.group(0):
            raise SystemExit("[검증 실패] /answers/: 앱테크 퀴즈 섹션 제목이 없습니다.")
    elif quiz_count is not None:
        raise SystemExit("[검증 실패] /answers/: #quizlist는 있는데 화면의 앱테크 퀴즈 섹션이 없습니다.")
    if 'class="qa"' not in text:
        raise SystemExit("[검증 실패] /answers/: 화면에 보이는 자주 묻는 질문 영역이 없습니다.")
    if "/api/click" not in text:
        raise SystemExit("[검증 실패] /answers/: 참여 클릭 집계 스크립트가 없습니다.")
    assert_no_partner_modal(text, "/answers/")
    assert_meta_description(
        text,
        "/answers/",
        max_len=HUB_META_DESC_MAX_CHARS,
        min_len=HUB_META_DESC_MIN_CHARS,
    )
    assert_site_footer(text, "/answers/")
    # 전체 페이지 통일 UX: 상단 페이지 공유(#shareBtn) + 카드마다 공유 아이콘(.card-share-btn) + '자세히 보기' 버튼 없음
    if 'id="shareBtn"' not in text or 'class="share-btn"' not in text:
        raise SystemExit("[검증 실패] /answers/: 상단 페이지 공유 버튼(#shareBtn)이 없습니다.")
    if '#glyph-share' not in text or '#glyph-check' not in text:
        raise SystemExit("[검증 실패] /answers/: 공유 아이콘 심볼(#glyph-share/#glyph-check)이 없습니다.")
    share_count = text.count('class="card-share-btn"')
    if share_count != expected_cards:
        raise SystemExit(f"[검증 실패] /answers/: 카드 공유 버튼 {share_count}개 ≠ 카드 {expected_cards}개")
    if "자세히 보기" in text:
        raise SystemExit("[검증 실패] /answers/: 카드에 '자세히 보기' 버튼이 남아 있습니다.")
    if f'var SHARE_URL = "{ANSWERS_URL}";' not in text:
        raise SystemExit("[검증 실패] /answers/: 페이지 공유 주소가 canonical과 다릅니다.")
    if 'class="back-link" href="/"' not in text or "← 이벤트 전체 보기" not in text:
        raise SystemExit("[검증 실패] /answers/: 상단 뒤로가기 링크(.back-link)가 없습니다.")
    if 'font-weight: 700; color: #8A5325;' not in text:
        raise SystemExit("[검증 실패] /answers/: 뒤로가기 링크(.back-link)가 N1 accent(#8A5325) 굵은 글씨가 아닙니다.")
    n_int_toggle = text.count('<button class="toggle" type="button" data-toggle="interest"')
    n_done_toggle = text.count('<button class="toggle" type="button" data-toggle="done"')
    if n_int_toggle != expected_cards or n_done_toggle != expected_cards:
        raise SystemExit(f"[검증 실패] /answers/: 카드 관심/완료 토글({n_int_toggle}/{n_done_toggle})이 카드 수({expected_cards})와 다릅니다.")
    if 'id="glyph-bookmark"' not in text or "eventhub." not in text:
        raise SystemExit("[검증 실패] /answers/: 관심/완료 토글 아이콘·저장 키(eventhub.)가 없습니다.")


# ────────────────────────────── 10) 실시간 인기 TOP (/hot/) · 마감 캘린더 (/calendar/) ──────────────────────────────

HOT_PAGE_CSS = """
  :root {
    --ground: #F7F6F3; --card: #FFFFFF; --line: #E9E9E7; --text: #37352F; --text-2: #5F5E5B; --quiet: #787774;
    --accent: #8A5325; --accent-deep: #8A5325; --accent-soft: #FAEBDD; --accent-ink: #8A5325;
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
  .back { display: inline-flex; align-items: center; min-height: 30px; padding-right: 2px; color: #8A5325; font-size: 12.5px; font-weight: 800; letter-spacing: -0.01em; white-space: nowrap; text-decoration: none; }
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
  @media (prefers-reduced-motion: reduce) { .share-btn, .install-btn, .row, .map-cta { transition: none; } }

  /* 히어로 */
  .hero { padding: 6px 2px 2px; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 6px; }
  .hero-logo { display: inline-flex; line-height: 0; text-decoration: none; }
  .hero-logo img { display: block; height: 18px; width: auto; }
  .hero h1 { font-size: 27px; font-weight: 900; letter-spacing: -0.03em; line-height: 1.22; }
  @media (min-width: 760px) { .hero h1 { font-size: 32px; } }
  .hero-sub { display: inline-flex; align-items: center; justify-content: center; gap: 7px; font-size: 13.5px; font-weight: 600; color: var(--quiet); }
  @keyframes livePulse { 0%, 100% { opacity: 1; box-shadow: 0 0 0 0 rgba(234,88,12,.45); } 50% { opacity: .45; box-shadow: 0 0 0 5px rgba(234,88,12,0); } }
  .live-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--accent); display: inline-block; animation: livePulse 1.8s ease-in-out infinite; }
  @media (prefers-reduced-motion: reduce) { .live-dot { animation: none; } }

  /* 순위 배지 (1~3위 주황 배지도 글자 정중앙) */
  .rank { flex: none; display: grid; place-items: center; width: 30px; height: 30px; padding: 0; text-align: center; border-radius: 10px; background: var(--accent-soft); color: var(--accent-ink); font-size: 13.5px; font-weight: 800; line-height: 1; font-variant-numeric: tabular-nums; }
  .rank.is-top { background: var(--accent); color: #FFFFFF; }

  /* 목록 페이지 (/issue/) — 순위 · 제목 · 분류 배지 · › */
  .list { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  .row { display: flex; align-items: center; gap: 10px; min-height: 60px; padding: 10px 12px 10px 12px; background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); color: inherit; text-decoration: none; -webkit-tap-highlight-color: transparent; transition: transform 120ms ease-out, border-color 160ms ease, box-shadow 160ms ease; }
  .row:hover { border-color: #F3B590; box-shadow: 0 4px 14px rgb(234 120 66 / .10); }
  .row:active { transform: scale(.99); }
  .row:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .row-main { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; align-items: flex-start; gap: 5px; }
  .row-name { font-size: 15.5px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.35; }
  .cat-badge { display: inline-flex; align-items: center; min-height: 22px; padding: 0 8px; border-radius: 999px; background: var(--accent-soft); color: var(--accent-ink); font-size: 11.5px; font-weight: 700; white-space: nowrap; line-height: 1; }
  .chev { flex: none; margin-left: auto; color: #9B9A97; font-size: 24px; font-weight: 600; line-height: 1; padding-bottom: 2px; }
  .ev-meta { font-size: 12px; font-weight: 600; line-height: 1.4; color: var(--quiet); }

  /* /hot/ 정렬 토글 (최신 등록 | 마감 임박) — N1 트랙 + 흰 활성 알약, 높이 32px */
  .hot-toggle { align-self: center; display: grid; grid-template-columns: 1fr 1fr; gap: 3px; width: min(100%, 240px); height: 32px; padding: 3px; border-radius: 999px; background: #EFEFED; }
  .hot-toggle button { display: inline-flex; align-items: center; justify-content: center; height: 100%; padding: 0 10px; border: 0; border-radius: 999px; background: transparent; color: var(--quiet); font: inherit; font-size: 12.5px; font-weight: 800; letter-spacing: -0.01em; line-height: 1; white-space: nowrap; cursor: pointer; -webkit-tap-highlight-color: transparent; transition: background-color 160ms ease, color 160ms ease, box-shadow 160ms ease; }
  .hot-toggle button[aria-selected="true"] { background: #FFFFFF; color: var(--text); box-shadow: 0 1px 2px rgb(24 24 27 / .10); }
  .hot-toggle button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  @media (prefers-reduced-motion: reduce) { .hot-toggle button { transition: none; } }

  /* 5탭 상단 내비게이션 (이벤트 · 이슈 · 실검 · 맛집 · 카페, 모바일 1줄 맞춤) */
  .cross { display: flex; align-items: center; justify-content: center; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; gap: 4px; margin: 0 0 2px; padding: 0; }
  .cross::-webkit-scrollbar { display: none; }
  .cross a { display: inline-flex; align-items: center; justify-content: center; min-height: 30px; padding: 0 10px; border: 1px solid var(--line); border-radius: 999px; background: var(--card); font-size: 12px; font-weight: 700; line-height: 1; color: var(--text-2); text-decoration: none; white-space: nowrap; flex-shrink: 0; transition: border-color .15s, color .15s, background .15s; }
  .cross a:hover { color: var(--accent-ink); border-color: var(--accent); background: var(--accent-soft); }
  .cross a:active { transform: scale(.97); background: var(--accent-soft); }
  .cross a[aria-current="page"] { color: var(--accent-ink); border-color: var(--accent); background: var(--accent-soft); }
  .cross a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  /* 푸터 (2줄 미니멀) */
  .foot { display: flex; flex-direction: column; gap: 4px; padding: 8px 2px 0; text-align: center; font-size: 12.5px; line-height: 1.55; color: var(--quiet); }
  .foot-brand { margin: 0; line-height: 0; }
  .foot-logo { height: 20px; width: auto; display: block; margin: 0 auto 2px; opacity: .82; }
  .foot a { color: inherit; text-decoration: underline; text-underline-offset: 2px; }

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
    background: #FFFFFF; color: #37352F;
    box-shadow: 0 -8px 30px rgb(15 23 42 / .18);
    text-align: left;
  }
  .install-sheet-card:focus { outline: none; }
  .install-sheet-x {
    position: absolute; top: 12px; right: 12px; z-index: 1;
    display: inline-flex; align-items: center; justify-content: center;
    width: 32px; height: 32px; padding: 0; border: 0; border-radius: 999px;
    background: #EFEFED; color: #787774;
    font: inherit; font-size: 13px; line-height: 1; cursor: pointer;
  }
  .install-sheet-x:active { transform: scale(.94); }
  .install-sheet-head { display: flex; align-items: center; gap: 12px; padding-right: 38px; }
  .install-sheet-icon { flex: none; display: block; width: 44px; height: 44px; border-radius: 11px; }
  .install-sheet-titles { min-width: 0; }
  .install-sheet-title { margin: 0; font-size: 16.5px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.3; color: #37352F; }
  .install-sheet-sub { margin: 3px 0 0; font-size: 12px; font-weight: 500; color: #787774; line-height: 1.4; }
  .install-steps { list-style: none; margin: 16px 0 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
  .install-step { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 14px; background: #F7F6F3; }
  .install-step-num {
    flex: none; display: inline-flex; align-items: center; justify-content: center;
    width: 20px; height: 20px; border-radius: 999px;
    background: #37352F; color: #FFFFFF; font-size: 11px; font-weight: 800; line-height: 1;
  }
  .install-step-ico {
    flex: none; display: inline-flex; align-items: center; justify-content: center;
    width: 30px; height: 30px; border-radius: 9px;
    background: #FFFFFF; color: #37352F;
  }
  .install-step-ico .glyph { width: 17px; height: 17px; }
  .install-step-txt { min-width: 0; font-size: 13px; font-weight: 600; line-height: 1.4; color: #37352F; }
  .install-step-txt b { font-weight: 800; }
  .install-arrow-hint { margin: 10px 0 0; text-align: center; font-size: 11.5px; font-weight: 600; color: #9B9A97; line-height: 1.4; }
  .install-sheet-ok {
    display: block; width: 100%; min-height: 44px; margin-top: 14px; padding: 0 12px;
    border: 0; border-radius: 14px; background: #C2410C; color: #FFFFFF;
    font: inherit; font-size: 14px; font-weight: 800; cursor: pointer;
  }
  .install-sheet-ok:active { transform: scale(.98); }
  .install-sheet-x:focus-visible { outline: 2px solid #37352F; outline-offset: 2px; }
  .install-sheet-ok:focus-visible { outline: 2px solid #C2410C; outline-offset: 2px; }
  @media (min-width: 760px) {
    .install-sheet { align-items: center; padding: 20px; }
    .install-sheet-card { max-width: 380px; border-radius: 20px; padding: 20px; box-shadow: 0 18px 50px rgb(15 23 42 / .28); }
  }
  @media (prefers-reduced-motion: reduce) {
    .install-sheet-x, .install-sheet-ok { transition: none; }
  }
"""


# /hot/ 정렬 토글(
#   [최신 등록 | 마감 임박] 캡슐 토글 — 두 정적 목록 중 하나만 보이고 다른 쪽은 hidden.
#   추가 API 호출·페이지 이동·깜빡임 없이 인라인 스크립트(HOT_TOGGLE_SCRIPT)로 즉시 전환한다.
#   (예전 /api/hot 실시간 재정렬은 폐지 — /api/hot 엔드포인트 자체는 별도 유지)
# ── /hot/ 5탭 바 (4개 콘텐츠 허브와 같은 순서·스타일 · 이벤트 = /hot/) ──
CONTENT_TABS = (
    ("events", "/hot/", "이벤트"),
    ("issue", "/issue/", "이슈"),
    ("trend", "/trend/", "실검"),
    ("food", "/food/", "맛집"),
    ("cafe", "/cafe/", "카페"),
)


def content_tabs_html(current: str) -> str:
    parts = [
        f'<a href="{href}" aria-current="page">{label}</a>' if slug == current else f'<a href="{href}">{label}</a>'
        for slug, href, label in CONTENT_TABS
    ]
    return '<nav class="cross" aria-label="오늘의 콘텐츠">' + "".join(parts) + "</nav>"


def build_install_button() -> str:
    return (
        '<button class="install-btn" id="installBtn" type="button" aria-label="피넛Pick 앱 설치" '
        'aria-controls="installSheet" aria-haspopup="dialog" aria-expanded="false" hidden>'
        '<svg class="glyph" aria-hidden="true"><use href="#glyph-download"></use></svg><span>앱 설치</span></button>'
    )


INSTALL_SHEET_HTML = """<div class="install-sheet" id="installSheet" role="dialog" aria-modal="true" aria-labelledby="installSheetTitle" aria-describedby="installSheetSub" hidden>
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


INSTALL_SHEET_SCRIPT = r"""<script>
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


def hot_deadline_items(ongoing, limit: int = HOT_PAGE_SIZE):
    """/hot/ [마감 임박] 고정 TOP 10 — 진행 중 '무로그인' 이벤트를 마감 임박순(deadline + deadline_time 오름차순, 같은 마감이면 당첨 인원 많은 순)으로 10건."""
    nologin = [(ev, dl) for ev, dl in ongoing if str(ev.get("how") or "").strip() == "무로그인"]
    ranked = sorted(
        nologin,
        key=lambda pair: (pair[1], -parse_winners(pair[0].get("winners")), str(pair[0].get("id"))),
    )
    return ranked[:limit]


# 이전 이름 호환(마감 임박 목록을 그대로 돌려준다)
hot_fallback_items = hot_deadline_items


def hot_newest_items(ongoing, limit: int = HOT_PAGE_SIZE):
    """/hot/ [최신 등록](기본) 고정 TOP 10 — 진행 중 '무로그인' 이벤트를 ev-NNNN 숫자 내림차순(최신 등록순), 동률 시 당첨 인원 많은 순으로 10건."""
    nologin = [(ev, dl) for ev, dl in ongoing if str(ev.get("how") or "").strip() == "무로그인"]

    def _key(pair):
        m = HOT_EV_ID_RE.match(str(pair[0].get("id") or ""))
        num = int(m.group(1)) if m else -1
        return (-num, -parse_winners(pair[0].get("winners")), str(pair[0].get("id")))

    return sorted(nologin, key=_key)[:limit]


def hot_description(n: int, today: date) -> str:
    label = f"{today.month}월 {today.day}일"
    return (
        f"{label} 기준 로그인·본인인증 없이 바로 참여하는 무로그인 기프티콘 이벤트 TOP {n}을 모은 페이지. "
        "최신 등록순(기본)과 마감 임박순으로 나눠 보며, 지금 바로 참여할 수 있는 무로그인 이벤트를 확인할 수 있습니다."
    )


def hot_meta_description(today: date) -> str:
    """/hot/ meta description — 95~115자, 오늘의 추천 이벤트 TOP 10·로그인 없는·기프티콘·경품 키워드."""
    label = f"{today.month}월 {today.day}일"
    text = fit_meta_description(
        f"오늘의 추천 이벤트 TOP 10 — {label} 기준 로그인 없는 무로그인 이벤트 중 기프티콘·경품을 주는 공고를 "
        "최신 등록순과 마감 임박순으로 정리했습니다. 공식 원문을 검증해 매일 업데이트합니다.",
        max_chars=HUB_META_DESC_MAX_CHARS,
        target_chars=HUB_META_DESC_MAX_CHARS,
    )
    if not (HUB_META_DESC_MIN_CHARS <= len(text) <= HUB_META_DESC_MAX_CHARS):
        raise SystemExit(
            f"[검증 실패] /hot/: meta description이 {len(text)}자로 {HUB_META_DESC_MIN_CHARS}~{HUB_META_DESC_MAX_CHARS}자 범위를 벗어났습니다: {text}"
        )
    return text


def hot_faq_items(items, stats: dict, today: date, deadline_n: int | None = None) -> list[tuple[str, str]]:
    "/hot/ FAQPage JSON-LD 3문항 — 실데이터 건수·안내 기반(화면 UI에는 표시하지 않는다)."
    n = len(items)
    dn = n if deadline_n is None else deadline_n
    return [
        (
            "로그인 없는 이벤트 TOP 10은 어떤 기준으로 정해지나요?",
            "로그인·본인인증 없이 바로 참여할 수 있는 진행 중 무로그인 이벤트 가운데 기본 [최신 등록] 목록은 최근 등록 순서"
            f"(이벤트 번호 내림차순, 같으면 당첨 인원이 많은 순)로 {n}건을, [마감 임박] 목록은 마감이 임박한 순서"
            f"(마감 시각 오름차순, 같은 마감이면 당첨 인원이 많은 순)로 {dn}건을 보여 줍니다.",
        ),
        (
            "지금 참여할 수 있는 기프티콘 이벤트는 모두 몇 건인가요?",
            f"전체 진행 중 이벤트는 {stats['active']}건이며, 이 중 오늘 마감 {stats['today_close']}건, "
            f"3일 내 마감 {stats['soon']}건입니다. 로그인 없이 참여하는 무로그인 이벤트는 모두 {stats['nologin']}건입니다.",
        ),
        (
            "무로그인 이벤트는 로그인·본인인증 없이 정말 바로 참여할 수 있나요?",
            f"이 페이지의 TOP {n}은 모두 진행 중인 무로그인 공고로, 로그인·본인인증 없이 공식 페이지에서 바로 참여할 수 있습니다. "
            f"전체 무로그인 이벤트 {stats['nologin']}건은 무로그인 이벤트 모음에서 볼 수 있습니다.",
        ),
    ]


def build_hot_jsonld(items, stats: dict, today: date, deadline_n: int | None = None) -> str:
    """items = 기본 표시 목록([최신 등록] 순). ItemList도 기본 표시 순서를 그대로 싣는다."""
    url = HOT_URL
    name = f"{HOT_TITLE} | 피넛Pick"
    desc = hot_description(len(items), today)
    elems = []
    for pos, (ev, dl) in enumerate(items, 1):
        desc_parts = [ev.get("org"), ev.get("reward"), "마감 " + fmt_short_date(ev.get("deadline"), today), ev.get("how")]
        elems.append(itemlist_elem(ev, pos, desc_parts))
    graph = [
        {
            "@type": "CollectionPage",
            "@id": url + "#webpage",
            "url": url,
            "name": name,
            "description": desc,
            "inLanguage": "ko-KR",
            "dateModified": today.isoformat(),
            "isPartOf": {"@id": SITE + "/#website"},
            "about": [
                {"@type": "Thing", "name": "무로그인 기프티콘 이벤트"},
                {"@type": "Thing", "name": "마감 임박 이벤트"},
                {"@type": "Thing", "name": "기프티콘 이벤트 TOP 10"},
            ],
            "mainEntity": {"@id": url + "#itemlist"},
            "breadcrumb": {"@id": url + "#breadcrumb"},
            "publisher": {"@id": SITE + "/#organization"},
            "author": {"@id": SITE + "/#organization"},
            "significantLink": [SITE + "/", SITE + "/events.json", SITE + "/llms.txt", url + "#itemlist"],
        },
        {
            "@type": "BreadcrumbList",
            "@id": url + "#breadcrumb",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
                {"@type": "ListItem", "position": 2, "name": "무로그인 TOP", "item": url},
            ],
        },
        {
            "@type": "ItemList",
            "@id": url + "#itemlist",
            "name": HOT_TITLE,
            "description": f"{HOT_TITLE} — {today.isoformat()} 기준 진행 중 무로그인 이벤트 최신 등록순 {len(elems)}건 (마감 임박순 전환 지원)",
            "numberOfItems": len(elems),
            "itemListOrder": "https://schema.org/ItemListOrderDescending",
            "itemListElement": elems,
        },
        {
            "@type": "FAQPage",
            "@id": url + "#faq",
            "name": f"{HOT_TITLE} 자주 묻는 질문",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": q,
                    "acceptedAnswer": {"@type": "Answer", "text": a},
                }
                for q, a in hot_faq_items(items, stats, today, deadline_n)
            ],
        },
    ]
    graph.append(site_org_node())
    data = {"@context": "https://schema.org", "@graph": graph}
    return json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")


def hot_row_meta(ev, today: date) -> str:
    """10줄 리스트용 얇은 1줄 메타: 당첨 인원 · 마감 · 참여 방식."""
    parts = []
    winners = str(ev.get("winners") or "").strip()
    if winners:
        parts.append("당첨 " + winners)
    dl = fmt_short_date(ev.get("deadline"), today)
    if dl:
        parts.append("마감 " + dl)
    how = str(ev.get("how") or "").strip()
    if how:
        parts.append(how)
    return " · ".join(parts)


def hot_row_html(rank: int, ev, today: date) -> str:
    """허브(/food/·/issue/·/trend/·/cafe/) 10줄 리스트와 같은 .row 한 줄 — 클릭하면 /e/{id}/ 상세로 이동."""
    eid = str(ev.get("id") or "")
    top = " is-top" if rank <= 3 else ""
    meta = hot_row_meta(ev, today)
    meta_html = f'<span class="ev-meta">{esc(meta)}</span>' if meta else ""
    return (
        f'  <li data-id="{esc(eid)}"><a class="row" href="/e/{esc(eid)}/?from=hot">'
        f'<span class="rank{top}">{rank}</span>'
        f'<span class="row-main"><span class="row-name">{esc(ev.get("title") or "")}</span>{meta_html}</span>'
        '<span class="chev" aria-hidden="true">›</span></a></li>'
    )


def prefetch_links_html(current: str) -> str:
    """현재 페이지를 뺀 나머지 4개 TOP 10 탭 URL을 <link rel="prefetch">로 미리 받아 둔다(탭 전환 체감 속도↑)."""
    return "\n".join(f'<link rel="prefetch" href="{href}">' for slug, href, _ in CONTENT_TABS if slug != current)


def hot_page_title(today: date) -> str:
    # 2027-01-02: 핵심 키워드(오늘의 추천 이벤트 TOP 10·로그인 없는·기프티콘·경품) 제목에 반영
    return f"오늘의 추천 이벤트 TOP 10 · 로그인 없는 기프티콘·경품 ({today.month}/{today.day}) | 피넛Pick"


def build_hot_html(items, stats: dict, today: date, deadline_items=None) -> str:
    """/hot/ 무로그인 이벤트 TOP 10 — 4개 콘텐츠 허브(/food/·/issue/·/trend/·/cafe/)와 같은 초심플 10줄 리스트.
    기본[최신 등록]: 진행 중 '무로그인' 이벤트를 ev-NNNN 내림차순(최신 등록순, 같으면 당첨 인원 많은 순) 10건.
    [마감 임박]: 마감 임박순(같은 마감이면 당첨 인원 많은 순) 10건.
    두 목록 모두 빌드 시점에 정적 HTML로 내장하고, 작은 캡슐 토글(.hot-toggle)로 즉시 전환한다(추가 API 호출·깜빡임 없음)."""
    url = HOT_URL
    n = len(items)
    deadline_items = items if deadline_items is None else deadline_items
    nd = len(deadline_items)
    basis = f"{today.year}.{today.month:02d}.{today.day:02d}"
    page_title = hot_page_title(today)
    desc = hot_meta_description(today)
    keywords = (
        "오늘의 추천 이벤트, 로그인 없는 이벤트, 무로그인 이벤트, 무로그인 기프티콘 이벤트, 기프티콘·경품, "
        "마감 임박 이벤트, 기프티콘 이벤트 모음, 커피 쿠폰, 모바일 상품권, 네이버페이, 피넛Pick"
    )
    jsonld = build_hot_jsonld(items, stats, today, nd)
    share_aria = f"{HOT_HERO_TITLE} 공유하기"
    page_share_script = build_page_share_script(url, page_title, share_aria)

    def _rows(pairs):
        if not pairs:
            return (
                '  <li><a class="row" href="/">'
                '<span class="row-main"><span class="row-name">지금은 진행 중인 무로그인 이벤트가 없습니다.</span>'
                '<span class="ev-meta">피넛Pick 진행 중 이벤트 보기</span></span>'
                '<span class="chev" aria-hidden="true">›</span></a></li>'
            )
        return "\n".join(hot_row_html(pos, ev, today) for pos, (ev, _dl) in enumerate(pairs, 1))

    newest_rows = _rows(items)
    deadline_rows = _rows(deadline_items)
    date_script = kst_live_date_script()
    # /hot/ 하단 믹스 꼬리물기 3장(B안) — 이 페이지 두 10줄 목록에 이미 보이는 이벤트는 제외해 중복 추천을 막는다
    listed_ids = [str(ev.get("id")) for ev, _dl in list(items) + list(deadline_items)]
    hot_mix_html = hub_cta.mix_html("hot", exclude_event_ids=listed_ids)
    hot_mix_script = hub_cta.mix_script("hot", exclude_event_ids=listed_ids)

    dau_script = dau_track_script("hot")
    hot_og = hub_og_image("hot")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(page_title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="keywords" content="{esc(keywords)}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{url}">
<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">
{prefetch_links_html("events")}
<meta property="og:type" content="website">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(page_title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{hot_og}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="피넛Pick · 무로그인 기프티콘 이벤트 모음">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(page_title)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{hot_og}">
<meta name="theme-color" content="#F7F6F3">
{ICON_LINKS_HTML}
<style>{HOT_PAGE_CSS}{hub_cta.MIX_CSS}</style>
<script type="application/ld+json">
{jsonld}
</script>
</head>
<body>
{SPRITE_SVG}
<main class="wrap">
<header class="top">
  <a class="back" href="/">← 이벤트 전체 보기</a>
  <div class="top-side">{build_page_share_button(share_aria)}{build_install_button()}</div>
</header>
<section class="hero">
  <a class="hero-logo" href="/"><img src="/assets/peanut-pick-logo-h.png" alt="피넛Pick" width="493" height="112"></a>
  <h1>🎁 {esc(HOT_HERO_TITLE)}</h1>
  <p class="hero-sub"><span class="live-dot" aria-hidden="true"></span><span id="liveDate">{basis} 실시간 집계</span></p>
</section>
{date_script}
{content_tabs_html("events")}
<div class="hot-toggle" role="tablist" aria-label="정렬 방식 선택">
  <button type="button" role="tab" id="hotTabNewest" data-hot-tab="newest" aria-selected="true" aria-controls="hotPanelNewest">최신 등록</button>
  <button type="button" role="tab" id="hotTabDeadline" data-hot-tab="deadline" aria-selected="false" aria-controls="hotPanelDeadline">마감 임박</button>
</div>
<ol class="list" data-hot-list data-hot-panel="newest" id="hotPanelNewest" role="tabpanel" aria-labelledby="hotTabNewest" aria-label="{esc(HOT_HERO_TITLE)} 최신 등록순 목록">
{newest_rows}
</ol>
<ol class="list" data-hot-list data-hot-panel="deadline" id="hotPanelDeadline" role="tabpanel" aria-labelledby="hotTabDeadline" aria-label="{esc(HOT_HERO_TITLE)} 마감 임박순 목록" hidden>
{deadline_rows}
</ol>
{hot_mix_html}
{simple_footer_html()}
</main>
{INSTALL_SHEET_HTML}
{page_share_script}
{HOT_TOGGLE_SCRIPT}
{INSTALL_SHEET_SCRIPT}
{dau_script}
{hot_mix_script}
</body>
</html>
"""


CALENDAR_PAGE_EXTRA_CSS = """
  .cal-intro { font-size: 13.5px; line-height: 1.6; color: var(--quiet); padding: 0 2px; }
  .cal-intro strong { color: var(--text); font-weight: 700; }
  .cal-jump { display: flex; flex-wrap: wrap; gap: 8px; padding: 0 2px; }
  .cal-jump a { display: inline-flex; align-items: center; min-height: 34px; padding: 0 12px; border-radius: 999px; background: var(--card); color: var(--text); font-size: 12.5px; font-weight: 700; text-decoration: none; white-space: nowrap; }
  .cal-jump a:hover { text-decoration: underline; }
  .cal-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 10px; padding: 0 2px; }
  .cal-ics { display: inline-flex; align-items: center; gap: 5px; min-height: 34px; padding: 0 12px; border: 1px solid var(--fill); border-radius: 999px; background: var(--card); color: var(--text); font-size: 12.5px; font-weight: 700; text-decoration: none; white-space: nowrap; }
  .cal-ics:hover { border-color: var(--quiet); }
  .cal-ics-note { font-size: 12px; color: var(--quiet); }
  .cal-day { display: flex; flex-direction: column; gap: 8px; scroll-margin-top: 14px; }
  .cal-day-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; padding: 2px 2px 0; }
  .cal-day-title { font-size: 15px; font-weight: 800; line-height: 1.4; letter-spacing: -0.01em; }
  .cal-day.is-today .cal-day-title { color: #8A5325; }
  .cal-day-count { font-size: 12.5px; font-weight: 600; color: var(--quiet); white-space: nowrap; }
"""


def calendar_day_label(d: date, today: date) -> str:
    base = f"{d.month}월 {d.day}일 ({WEEKDAYS[d.weekday()]})"
    if d.year != today.year:
        base = f"{d.year}년 {base}"
    delta = (d - today).days
    end_of_week = today + timedelta(days=6 - today.weekday())
    if delta == 0:
        return f"오늘 · {base}"
    if delta == 1:
        return f"내일 · {base}"
    if d <= end_of_week:
        return f"이번 주 · {base}"
    return base


def calendar_day_groups(ongoing, today: date):
    """deadline 날짜(Asia/Seoul)별로 진행 중 이벤트를 묶는다 — 날짜 오름차순, 같은 날은 마감 시각·id 순(ongoing 순서 유지)."""
    groups = []
    index: dict[str, int] = {}
    for ev, dl in ongoing:
        d = dl.date()
        key = d.isoformat()
        if key not in index:
            index[key] = len(groups)
            groups.append((d, []))
        groups[index[key]][1].append((ev, dl))
    return groups


def calendar_page_description(n: int, today: date) -> str:
    label = f"{today.month}월 {today.day}일"
    return (
        f"{label} 기준 진행 중인 기프티콘 이벤트 {n}건을 마감일 날짜별로 묶어 보여 주는 피넛Pick 마감 캘린더. "
        "오늘 마감·내일 마감·이번 주 마감 이벤트를 한눈에 확인하고 .ics 캘린더로 구독하세요."
    )


def calendar_paginate_groups(groups, page_size: int = LIST_PAGE_SIZE):
    """/calendar/ 날짜 묶음(calendar_day_groups)을 카드 page_size장 단위로 정적 페이지로 나눈다.
    하루에 카드가 page_size장보다 많으면 같은 날짜 섹션이 다음 페이지로 이어진다(part 0,1,2…).
    반환: 페이지 목록 — 페이지는 section 목록이고 section은 {date, key, items, part, start, total}."""
    pages: list[list[dict]] = []
    cur: list[dict] = []
    cur_count = 0
    for d, day_items in groups:
        key = d.isoformat()
        total = len(day_items)
        idx = 0
        part = 0
        while idx < total:
            if cur_count == page_size:
                pages.append(cur)
                cur, cur_count = [], 0
            take = min(page_size - cur_count, total - idx)
            cur.append({"date": d, "key": key, "items": day_items[idx:idx + take], "part": part, "start": idx, "total": total})
            cur_count += take
            idx += take
            part += 1
    if cur:
        pages.append(cur)
    return pages or [[]]


def calendar_day_start_page(pages) -> dict[str, int]:
    """날짜(key) → 그 날짜 섹션이 시작하는(part 0 · #day-{key} 앵커가 있는) 페이지 번호."""
    out: dict[str, int] = {}
    for pageno, sections in enumerate(pages, 1):
        for sec in sections:
            if sec["part"] == 0:
                out[sec["key"]] = pageno
    return out


def calendar_page_title(pageno: int = 1) -> str:
    # 2027-01-02: 핵심 키워드(이벤트 마감 캘린더·기프티콘 마감 일정·날짜별) 제목에 반영
    if pageno == 1:
        return "기프티콘 마감 일정·이벤트 마감 캘린더 — 날짜별 | 피넛Pick"
    return f"기프티콘 마감 일정·이벤트 마감 캘린더 {pageno}페이지 — 날짜별 | 피넛Pick"


def calendar_page_meta_description(today: date, n: int) -> str:
    """/calendar/ 1페이지 meta description — 95~115자, 이벤트 마감 캘린더·기프티콘 마감 일정·날짜별 키워드."""
    label = f"{today.month}월 {today.day}일"
    text = fit_meta_description(
        f"이벤트 마감 캘린더 — {label} 기준 진행 중인 기프티콘 이벤트 {n}건을 날짜별 기프티콘 마감 일정으로 모았습니다. "
        "오늘·내일·이번 주 마감 이벤트를 한눈에 보고 .ics 캘린더로 구독하세요.",
        max_chars=HUB_META_DESC_MAX_CHARS,
        target_chars=HUB_META_DESC_MAX_CHARS,
    )
    if not (HUB_META_DESC_MIN_CHARS <= len(text) <= HUB_META_DESC_MAX_CHARS):
        raise SystemExit(
            f"[검증 실패] /calendar/: meta description이 {len(text)}자로 {HUB_META_DESC_MIN_CHARS}~{HUB_META_DESC_MAX_CHARS}자 범위를 벗어났습니다: {text}"
        )
    return text


def calendar_page_meta_description_paged(today: date, pageno: int) -> str:
    label = f"{today.month}월 {today.day}일"
    return fit_meta_description(
        f"{label} 기준 마감 캘린더 {pageno}페이지. 날짜별 마감 이벤트를 확인하고 .ics로 구독하세요."
    )


def calendar_faq_items(ongoing, today: date) -> list[tuple[str, str]]:
    """/calendar/ FAQPage JSON-LD 전용 3문항 — 다른 랜딩(JSON-LD 전용 FAQ 3문항)과 같은 형식, 화면에는 표시하지 않는다.

    실측 데이터(진행 중 건수·오늘/내일/이번 주 마감 건수)와 페이지에 실제로 있는 안내(.ics 구독·빠른 이동)만 사용한다.
    """
    n = len(ongoing)
    tomorrow = today + timedelta(days=1)
    end_of_week = today + timedelta(days=6 - today.weekday())
    today_count = sum(1 for _ev, dl in ongoing if dl.date() == today)
    tomorrow_count = sum(1 for _ev, dl in ongoing if dl.date() == tomorrow)
    week_count = sum(1 for _ev, dl in ongoing if today <= dl.date() <= end_of_week)
    label = f"{today.month}월 {today.day}일"
    return [
        (
            "기프티콘 마감 캘린더에는 몇 건이 올라와 있나요?",
            f"{label} 기준 진행 중인 기프티콘 이벤트 {n}건을 마감일 날짜별로 모았습니다. "
            f"이 중 오늘 마감 {today_count}건, 내일 마감 {tomorrow_count}건, 이번 주(일요일까지) 마감 {week_count}건입니다.",
        ),
        (
            "오늘 마감인 이벤트는 어떻게 찾나요?",
            "캘린더 상단의 빠른 이동(오늘·내일·이번 주 마감)과 날짜별 칸에서 오늘 마감 공고만 모아 볼 수 있으며, "
            "마감 시각이 지난 이벤트는 목록에서 자동으로 빠집니다. 3일 안에 마감하는 공고는 "
            "'오늘·3일 내 마감 임박 이벤트'(https://peanutpick.com/deadline/) 페이지에서 따로 볼 수 있습니다.",
        ),
        (
            "마감 일정을 내 캘린더에 추가하려면?",
            "캘린더 상단의 '캘린더 구독 (.ics)' 링크로 https://peanutpick.com/calendar.ics 주소를 구글·애플 캘린더에 추가하면 "
            "진행 중인 이벤트의 마감일을 종일 일정으로 받아볼 수 있습니다.",
        ),
    ]


def build_calendar_page_jsonld(ongoing, today: date, pageno: int = 1, total_pages: int = 1, page_items=None) -> str:
    url = calendar_page_url(pageno)
    total_n = len(ongoing)
    items = ongoing if page_items is None else page_items
    name = f"{CALENDAR_PAGE_TITLE} | 피넛Pick" if pageno == 1 else f"{CALENDAR_PAGE_TITLE} {pageno}페이지 | 피넛Pick"
    desc = calendar_page_description(total_n, today)
    if pageno > 1:
        desc = f"{desc} ({pageno}/{total_pages}페이지)"
    elems = []
    for pos, (ev, dl) in enumerate(items, 1):
        desc_parts = [ev.get("org"), ev.get("reward"), "마감 " + fmt_short_date(ev.get("deadline"), today), ev.get("how")]
        elems.append(itemlist_elem(ev, pos, desc_parts))
    crumbs = [
        {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
        {"@type": "ListItem", "position": 2, "name": "마감 캘린더", "item": CALENDAR_PAGE_URL},
    ]
    if pageno > 1:
        crumbs.append({"@type": "ListItem", "position": 3, "name": f"{pageno}페이지", "item": url})
    if total_pages > 1:
        list_name = f"{CALENDAR_PAGE_TITLE} — {pageno}페이지" if pageno > 1 else CALENDAR_PAGE_TITLE
        list_desc = f"{CALENDAR_PAGE_TITLE} — {today.isoformat()} 기준 진행 중 {total_n}건 중 {pageno}페이지 (마감일 오름차순)"
    else:
        list_name = CALENDAR_PAGE_TITLE
        list_desc = f"{CALENDAR_PAGE_TITLE} — {today.isoformat()} 기준 진행 중 {len(elems)}건 (마감일 오름차순)"
    graph = [
        {
            "@type": "CollectionPage",
            "@id": url + "#webpage",
            "url": url,
            "name": name,
            "description": desc,
            "inLanguage": "ko-KR",
            "dateModified": today.isoformat(),
            "isPartOf": {"@id": SITE + "/#website"},
            "about": [
                {"@type": "Thing", "name": "기프티콘 마감 캘린더"},
                {"@type": "Thing", "name": "마감일 캘린더"},
                {"@type": "Thing", "name": "오늘 마감 이벤트"},
            ],
            "mainEntity": {"@id": url + "#itemlist"},
            "breadcrumb": {"@id": url + "#breadcrumb"},
            "publisher": {"@id": SITE + "/#organization"},
            "author": {"@id": SITE + "/#organization"},
            "significantLink": [SITE + "/", SITE + "/events.json", SITE + "/llms.txt", CALENDAR_URL],
        },
        {
            "@type": "BreadcrumbList",
            "@id": url + "#breadcrumb",
            "itemListElement": crumbs,
        },
        {
            "@type": "ItemList",
            "@id": url + "#itemlist",
            "name": list_name,
            "description": list_desc,
            "numberOfItems": len(elems),
            "itemListOrder": "https://schema.org/ItemListOrderAscending",
            "itemListElement": elems,
        },
    ]
    # FAQPage(JSON-LD 전용 3문항) — 1페이지에만 둔다(분할 페이지에 같은 FAQ를 반복하지 않는다).
    if pageno == 1:
        graph.append(
            {
                "@type": "FAQPage",
                "@id": url + "#faq",
                "name": f"{CALENDAR_PAGE_TITLE} 자주 묻는 질문",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": q,
                        "acceptedAnswer": {"@type": "Answer", "text": a},
                    }
                    for q, a in calendar_faq_items(ongoing, today)
                ],
            }
        )
    graph.append(site_org_node())
    data = {"@context": "https://schema.org", "@graph": graph}
    # JSON-LD 압축 직렬화(들여쓰기·개행 없음 — 내용 그대로).
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def build_calendar_page_html(sections, ongoing, stats: dict, today: date, pageno: int = 1, total_pages: int = 1, day_page_map: dict | None = None, page_items=None) -> str:
    "/calendar/ 마감 캘린더 — deadline >= today 진행 중 이벤트를 날짜별로 묶은 정적 캘린더(+ /calendar.ics 구독 버튼)."
    "pageno>1이면 정적 분할 페이지(/calendar/page/2/ …) — sections는 그 페이지에 들어가는 날짜 섹션(part 포함) 목록."
    url = calendar_page_url(pageno)
    n = len(ongoing)
    date_label = f"{today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"
    tomorrow = today + timedelta(days=1)
    end_of_week = today + timedelta(days=6 - today.weekday())
    today_count = sum(1 for _ev, dl in ongoing if dl.date() == today)
    tomorrow_count = sum(1 for _ev, dl in ongoing if dl.date() == tomorrow)
    week_count = sum(1 for _ev, dl in ongoing if today <= dl.date() <= end_of_week)
    title = calendar_page_title(pageno)
    desc = calendar_page_meta_description(today, n) if pageno == 1 else calendar_page_meta_description_paged(today, pageno)
    keywords = (
        "기프티콘 마감 캘린더, 마감일 캘린더, 오늘 마감 이벤트, 내일 마감 이벤트, 이번 주 마감 이벤트, "
        "날짜별 이벤트, 캘린더 구독 ics, 기프티콘 이벤트 모음, 피넛Pick"
    )
    jsonld = build_calendar_page_jsonld(ongoing, today, pageno, total_pages, page_items)
    page_share_aria = f"{CALENDAR_PAGE_TITLE} 페이지 링크 공유하기"
    page_share_script = build_page_share_script(url, f"{CALENDAR_PAGE_TITLE} · 피넛Pick", page_share_aria)

    day_page_map = day_page_map or {}

    def day_href(d: date) -> str:
        """날짜 빠른 이동 링크 — 그 날짜 섹션(part 0 · #day-… 앵커)이 있는 페이지의 주소."""
        pg = day_page_map.get(d.isoformat(), 1)
        base = CALENDAR_PAGE_PATH if pg == 1 else f"{CALENDAR_PAGE_PATH}page/{pg}/"
        return f"{base}#day-{d.isoformat()}"

    all_days = sorted({dl.date() for _ev, dl in ongoing})
    jump_links = []
    if today_count:
        jump_links.append(f'    <a href="{day_href(today)}">오늘 마감 {today_count}건</a>')
    if tomorrow_count:
        jump_links.append(f'    <a href="{day_href(tomorrow)}">내일 마감 {tomorrow_count}건</a>')
    week_anchor = next((d for d in all_days if tomorrow < d <= end_of_week), None)
    if week_anchor is None:
        week_anchor = next((d for d in all_days if today <= d <= end_of_week), None)
    if week_anchor is not None and week_count:
        jump_links.append(f'    <a href="{day_href(week_anchor)}">이번 주 마감 {week_count}건</a>')
    jump_html = "\n".join(jump_links)

    if sections:
        section_blocks = []
        for sec in sections:
            d = sec["date"]
            key = sec["key"]
            day_items = sec["items"]
            part = sec["part"]
            total = sec["total"]
            label = calendar_day_label(d, today)
            cards = "\n".join(ssr_card_html(ev, dl, today, with_share=True, with_toggles=True, with_title_attrs=False, compact=True) for ev, dl in day_items)
            if part == 0:
                sec_id = f"day-{key}"
                lab_id = f"daylabel-{key}"
                count_text = f"{total}건" if len(day_items) == total else f"{sec['start'] + 1}–{sec['start'] + len(day_items)} / {total}건"
            else:
                # 하루 카드가 한 페이지를 넘칠 때 다음 페이지로 이어지는 섹션
                sec_id = f"day-{key}-c{part + 1}"
                lab_id = f"daylabel-{key}-c{part + 1}"
                label = f"{label} (계속)"
                count_text = f"{sec['start'] + 1}–{sec['start'] + len(day_items)} / {total}건"
            cls = "cal-day is-today" if d == today else "cal-day"
            if part > 0:
                cls += " is-cont"
            section_blocks.append(
                f'  <section class="{cls}" id="{sec_id}" aria-labelledby="{lab_id}">\n'
                f'    <div class="cal-day-head">\n'
                f'      <h2 class="cal-day-title" id="{lab_id}">{esc(label)}</h2>\n'
                f'      <span class="cal-day-count">{esc(count_text)}</span>\n'
                f'    </div>\n'
                f'    <div class="list">\n{cards}\n    </div>\n'
                f'  </section>'
            )
        days_html = "\n".join(section_blocks)
    else:
        days_html = (
            '  <div class="empty">\n'
            '    <p class="empty-title">지금은 진행 중인 마감 일정이 없습니다.</p>\n'
            '    <p class="empty-sub"><a href="/">피넛Pick 진행 중 이벤트 보기</a></p>\n'
            '  </div>'
        )

    if total_pages > 1:
        pager_html = "\n" + build_pager_nav(CALENDAR_PAGE_PATH, pageno, total_pages, "마감 캘린더 페이지 이동") + "\n"
        crumb_page = f' › <span>{pageno}페이지</span>' if pageno > 1 else ""
    else:
        pager_html = ""
        crumb_page = ""
    extra_css = CARD_ICON_CSS + (PAGER_CSS if total_pages > 1 else "")

    intro = (
        f"{date_label} 기준 진행 중인 기프티콘 이벤트 <strong>{n}건</strong>을 마감일 날짜별로 모았습니다. "
        f"오늘 마감 {today_count}건 · 내일 마감 {tomorrow_count}건 · 이번 주 마감(일요일까지) {week_count}건이며, "
        "마감 시각이 지난 이벤트는 자동으로 목록에서 빠집니다."
    )

    dau_script = dau_track_script("other")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="keywords" content="{esc(keywords)}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{url}">
<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{SITE}/og-image.png?v=9">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="피넛Pick · 무로그인 기프티콘 이벤트 모음">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{SITE}/og-image.png?v=9">
<meta name="theme-color" content="#F7F6F3">
{ICON_LINKS_HTML}
<style>{LANDING_CSS}{DETAIL_EXTRA_CSS}{CALENDAR_PAGE_EXTRA_CSS}{TOP_SIDE_CSS}{CARD_SHARE_CSS}{TOGGLES_CSS}{extra_css}</style>
<script type="application/ld+json">
{jsonld}
</script>
</head>
<body>
{SPRITE_SVG}
<main class="wrap">

  <header class="top detail-top">
    <div>
      <a class="back-link" href="/">← 이벤트 전체 보기</a>
      <p class="crumb detail-crumb"><a href="/">피넛Pick</a> › <span>마감 캘린더</span>{crumb_page}</p>
      <h1 class="brand">{esc(CALENDAR_PAGE_TITLE)}</h1>
    </div>
    <div class="top-side">
      {build_page_share_button(page_share_aria)}
      <p class="today">{date_label} 기준</p>
    </div>
  </header>

  <section class="hero" aria-label="오늘 마감 현황">
    <p class="hero-label">오늘 마감 이벤트</p>
    <p class="hero-num"><span>{today_count}</span><span class="unit">건</span></p>
    <p class="hero-sub">내일 마감 {tomorrow_count}건 · 이번 주 마감 {week_count}건</p>
  </section>

  <p class="cal-intro">{intro}</p>

  <div class="cal-jump" aria-label="마감일 빠른 이동">
{jump_html}
  </div>

  <div class="cal-tools" aria-label="캘린더 구독">
    <a class="cal-ics" href="/calendar.ics" download>캘린더 구독 (.ics)</a>
    <span class="cal-ics-note">구글·애플 캘린더에 마감 일정을 추가할 수 있어요</span>
  </div>

{days_html}
{pager_html}
  <nav class="more" aria-label="더 보기">
    <h2>더 보기</h2>
    <ul>
      <li><a href="/">피넛Pick 전체 이벤트 ({stats["active"]}건)</a></li>
      <li><a href="/hot/">{esc(HOT_TITLE)}</a></li>
      <li><a href="/deadline/">오늘·3일 내 마감 임박 이벤트</a></li>
      <li><a href="/no-login/">무로그인 이벤트</a></li>
      <li><a href="/answers/">오늘의 퀴즈 정답 모음</a></li>
    </ul>
  </nav>

  {site_footer_html()}

</main>
{CLICK_TRACK_SCRIPT}
{page_share_script}
{CARD_SHARE_SCRIPT}
{TOGGLES_SCRIPT_COMPACT}
{dau_script}
</body>
</html>
"""


def _jsonld_types(text: str, label: str) -> tuple[set[str], list[dict]]:
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', text, flags=re.S)
    if not blocks:
        raise SystemExit(f"[검증 실패] {label}: JSON-LD 블록이 없습니다.")
    types: set[str] = set()
    nodes: list[dict] = []
    for i, b in enumerate(blocks, 1):
        try:
            obj = json.loads(b)
        except json.JSONDecodeError as e:
            raise SystemExit(f"[검증 실패] {label} JSON-LD #{i} 파싱 오류: {e}")
        for node in obj.get("@graph", [obj]):
            nodes.append(node)
            t = node.get("@type")
            if isinstance(t, str):
                types.add(t)
    return types, nodes


def assert_unified_page_parity(text: str, label: str, url: str, expected_cards: int, meta_max_len: int = MAX_META_DESC_CHARS, meta_min_len: int | None = None) -> None:
    """/hot/·/calendar/ 전 페이지 통일 10점 규격 검증 — /answers/·/coffee/와 같은 구성."""
    if f'<link rel="canonical" href="{url}">' not in text:
        raise SystemExit(f"[검증 실패] {label}: canonical이 잘못됐습니다.")
    if f'<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">' not in text:
        raise SystemExit(f"[검증 실패] {label}: RSS alternate 링크가 없습니다.")
    if 'name="robots" content="index, follow' not in text:
        raise SystemExit(f"[검증 실패] {label}: robots가 index, follow가 아닙니다.")
    if f'<meta property="og:image" content="{SITE}/og-image.png?v=9">' not in text:
        raise SystemExit(f"[검증 실패] {label}: og-image.png?v=9 가 없습니다.")
    if '<meta name="twitter:card" content="summary_large_image">' not in text:
        raise SystemExit(f"[검증 실패] {label}: twitter:card가 없습니다.")
    if f'<meta property="og:url" content="{url}">' not in text:
        raise SystemExit(f"[검증 실패] {label}: og:url이 canonical과 다릅니다.")
    # 1) 오렌지 뒤로가기 링크
    if 'class="back-link" href="/"' not in text or "← 이벤트 전체 보기" not in text:
        raise SystemExit(f"[검증 실패] {label}: 상단 뒤로가기 링크(.back-link)가 없습니다.")
    if 'font-weight: 700; color: #8A5325;' not in text:
        raise SystemExit(f"[검증 실패] {label}: 뒤로가기 링크(.back-link)가 N1 accent(#8A5325) 굵은 글씨가 아닙니다.")
    # 2) 상단 공유 버튼
    if 'id="shareBtn"' not in text or 'class="share-btn"' not in text:
        raise SystemExit(f"[검증 실패] {label}: 상단 페이지 공유 버튼(#shareBtn)이 없습니다.")
    if '#glyph-share' not in text or '#glyph-check' not in text:
        raise SystemExit(f"[검증 실패] {label}: 공유 아이콘 심볼이 없습니다.")
    if f'var SHARE_URL = "{url}";' not in text:
        raise SystemExit(f"[검증 실패] {label}: 페이지 공유 주소가 canonical과 다릅니다.")
    # 3) 카드 배지 줄·카드 공유 버튼 (channel pill 없음)
    if 'class="pill channel"' in text:
        raise SystemExit(f"[검증 실패] {label}: 배지에 channel pill이 남아 있습니다.")
    share_count = text.count('class="card-share-btn"')
    if share_count != expected_cards:
        raise SystemExit(f"[검증 실패] {label}: 카드 공유 버튼 {share_count}개 ≠ 카드 {expected_cards}개")
    if expected_cards and 'data-share-id=' not in text:
        raise SystemExit(f"[검증 실패] {label}: 카드 공유 버튼에 data-share-id가 없습니다.")
    if "자세히 보기" in text:
        raise SystemExit(f"[검증 실패] {label}: 카드에 '자세히 보기' 버튼이 남아 있습니다.")
    for seg in re.findall(r'<p class="meta">(.*?)</p>', text, flags=re.S):
        if 'class="meta-deadline"' not in seg:
            raise SystemExit(f"[검증 실패] {label}: 카드 meta 줄에 마감 표시가 없습니다.")
    # 4) 관심·완료 토글 + 완료 토스트
    n_int_toggle = text.count('<button class="toggle" type="button" data-toggle="interest"')
    n_done_toggle = text.count('<button class="toggle" type="button" data-toggle="done"')
    if n_int_toggle != expected_cards or n_done_toggle != expected_cards:
        raise SystemExit(f"[검증 실패] {label}: 카드 관심/완료 토글({n_int_toggle}/{n_done_toggle})이 카드 수({expected_cards})와 다릅니다.")
    if 'id="glyph-bookmark"' not in text or "eventhub." not in text:
        raise SystemExit(f"[검증 실패] {label}: 관심/완료 토글 아이콘·저장 키(eventhub.)가 없습니다.")
    if "toggle-toast" not in text or "완료 표시했어요" not in text:
        raise SystemExit(f"[검증 실패] {label}: 완료 토스트(.toggle-toast)가 없습니다.")
    # 5) 쿠팡 파트너스 팝업 모달
    assert_no_partner_modal(text, label)
    # 7) meta description — 1페이지는 95~115자(롱), 분할 페이지는 ≤80자
    assert_meta_description(text, label, max_len=meta_max_len, min_len=meta_min_len)
    # 8) 통일 푸터
    assert_site_footer(text, label)
    if "/api/click" not in text or "data-click-id=" not in text:
        raise SystemExit(f"[검증 실패] {label}: 참여 클릭 집계가 없습니다.")


def validate_hot_html(text: str, expected_cards: int, today: date) -> None:
    """/hot/ — 4개 콘텐츠 허브(/food/·/issue/·/trend/·/cafe/)와 같은 초심플 10줄 리스트 규격 검증."""
    hub_cta.assert_alert_sheet(text, "/hot/")
    basis = f"{today.year}.{today.month:02d}.{today.day:02d}"
    hm = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    hot_title = html.unescape(hm.group(1)) if hm else ""
    if hot_title != hot_page_title(today) or len(hot_title) > MAX_NAVER_TITLE_CHARS:
        raise SystemExit(f"[검증 실패] /hot/: <title>이 예상과 다르거나 40자를 넘습니다: {hot_title!r}")
    if not hot_title.endswith(LANDING_TITLE_SUFFIX):
        raise SystemExit(f"[검증 실패] /hot/: <title>에 ' | 피넛Pick' 접미사가 없습니다: {hot_title!r}")
    if f'<link rel="canonical" href="{HOT_URL}">' not in text:
        raise SystemExit("[검증 실패] /hot/: canonical이 잘못됐습니다.")
    if '<meta name="robots" content="index, follow' not in text:
        raise SystemExit("[검증 실패] /hot/: robots가 index, follow가 아닙니다.")
    if f'<meta property="og:url" content="{HOT_URL}">' not in text:
        raise SystemExit("[검증 실패] /hot/: og:url이 canonical과 다릅니다.")
    if f'<meta property="og:image" content="{hub_og_image("hot")}">' not in text:
        raise SystemExit("[검증 실패] /hot/: og-image.png?v=9 가 없습니다.")
    if '<meta name="twitter:card" content="summary_large_image">' not in text:
        raise SystemExit("[검증 실패] /hot/: twitter:card가 없습니다.")
    if '<meta name="color-scheme" content="light">' not in text or '<meta name="theme-color" content="#F7F6F3">' not in text:
        raise SystemExit("[검증 실패] /hot/: 허브 4종과 같은 색상 규격(color-scheme light · theme-color #F7F6F3)이 아닙니다.")
    assert_meta_description(text, "/hot/", max_len=HUB_META_DESC_MAX_CHARS, min_len=HUB_META_DESC_MIN_CHARS)
    # 상단: ← 이벤트 전체 보기 + 공유 + 앱 설치 (허브 4종과 같은 .top / .top-side)
    if '<header class="top">' not in text or '<a class="back" href="/">← 이벤트 전체 보기</a>' not in text:
        raise SystemExit("[검증 실패] /hot/: 헤더의 '← 이벤트 전체 보기' 링크가 없습니다.")
    if 'class="top-side"' not in text or 'id="shareBtn"' not in text or 'id="installBtn"' not in text:
        raise SystemExit("[검증 실패] /hot/: 상단 공유·앱 설치 버튼이 없습니다.")
    if '<use href="#glyph-link"></use>' not in text:
        raise SystemExit("[검증 실패] /hot/: 공유 버튼이 링크 아이콘(#glyph-link)이 아닙니다.")
    if '<use href="#glyph-download"></use>' not in text:
        raise SystemExit("[검증 실패] /hot/: 앱 설치 버튼이 다운로드 아이콘(#glyph-download)이 아닙니다.")
    if '<div class="install-sheet" id="installSheet"' not in text or '.install-sheet[hidden] { display: none !important; }' not in text:
        raise SystemExit("[검증 실패] /hot/: 앱 설치 안내 시트(#installSheet) 또는 .install-sheet[hidden] 숨김 규칙이 없습니다.")
    if "\n  [hidden] { display: none !important; }" not in text:
        raise SystemExit("[검증 실패] /hot/: [hidden] 강제 숨김 규칙이 없습니다(installBtn·installStepsOther가 hidden이어도 보임).")
    # 히어로: 로그인 없는 이벤트 TOP 10 + 라이브 점 + YYYY.MM.DD 실시간 집계 (#liveDate · KST 자정 자동 전환)
    if f"<h1>🎁 {esc(HOT_HERO_TITLE)}</h1>" not in text:
        raise SystemExit("[검증 실패] /hot/: 히어로 제목(로그인 없는 이벤트 TOP 10)이 없습니다.")
    if '<a class="hero-logo" href="/"><img src="/assets/peanut-pick-logo-h.png" alt="피넛Pick"' not in text:
        raise SystemExit("[검증 실패] /hot/: 히어로 제목 위 Peanut Pick 미니 로고(.hero-logo)가 없습니다.")
    if 'class="hero-sub"' not in text or 'class="live-dot"' not in text or f'<span id="liveDate">{basis} 실시간 집계</span>' not in text:
        raise SystemExit("[검증 실패] /hot/: 히어로의 라이브 점·실시간 집계 날짜(#liveDate)가 없습니다.")
    if "Date.now()+9*3600000" not in text or "getElementById('liveDate')" not in text:
        raise SystemExit("[검증 실패] /hot/: 라이브 날짜를 오늘 KST 날짜로 맞추는 인라인 스크립트가 없습니다.")
    # 정렬 캡슐 토글 [최신 등록 | 마감 임박] — N1 트랙(#EFEFED) + 흰 활성 알약(#FFFFFF), 기본 선택 최신 등록
    if 'class="hot-toggle"' not in text or 'background: #EFEFED' not in text or 'button[aria-selected="true"] { background: #FFFFFF' not in text:
        raise SystemExit("[검증 실패] /hot/: 정렬 토글(.hot-toggle) 또는 색상 규격(#EFEFED 트랙 + #FFFFFF 활성 알약)이 없습니다.")
    if 'height: 32px' not in text:
        raise SystemExit("[검증 실패] /hot/: 정렬 토글 높이(32px)가 없습니다.")
    toggle_m = re.search(r'<div class="hot-toggle"[^>]*>(.*?)</div>', text, re.S)
    if not toggle_m:
        raise SystemExit("[검증 실패] /hot/: 정렬 토글(.hot-toggle) 마크업이 없습니다.")
    toggle_inner = toggle_m.group(1)
    if 'data-hot-tab="newest" aria-selected="true"' not in toggle_inner or 'data-hot-tab="deadline" aria-selected="false"' not in toggle_inner:
        raise SystemExit("[검증 실패] /hot/: 토글의 기본 선택이 [최신 등록]이 아니거나 [마감 임박]이 비활성 상태가 아닙니다.")
    if ">최신 등록</button>" not in toggle_inner or ">마감 임박</button>" not in toggle_inner:
        raise SystemExit("[검증 실패] /hot/: 토글 버튼 문구가 [최신 등록 | 마감 임박]이 아닙니다.")
    if toggle_inner.count("<button") != 2:
        raise SystemExit("[검증 실패] /hot/: 토글 버튼이 2칸(최신 등록·마감 임박)이 아닙니다.")
    if "show(this.getAttribute('data-hot-tab'))" not in text:
        raise SystemExit("[검증 실패] /hot/: 토글 전환 스크립트가 없습니다.")
    # 5탭 바 (허브 4종과 같은 .cross · 이벤트 탭만 aria-current)
    tabs_m = re.search(r'<nav class="cross" aria-label="오늘의 콘텐츠">(.*?)</nav>', text, re.S)
    if not tabs_m:
        raise SystemExit("[검증 실패] /hot/: 5탭 바(.cross)가 없습니다.")
    tabs_inner = tabs_m.group(1)
    if tabs_inner.count("<a ") != 5:
        raise SystemExit("[검증 실패] /hot/: 5탭 바 링크가 5개가 아닙니다.")
    if 'href="/hot/" aria-current="page">이벤트</a>' not in tabs_inner:
        raise SystemExit("[검증 실패] /hot/: '이벤트' 탭 aria-current=\"page\" 강조가 없습니다.")
    for href, label in (("/issue/", "이슈"), ("/trend/", "실검"), ("/food/", "맛집"), ("/cafe/", "카페")):
        if f'href="{href}">{label}</a>' not in tabs_inner:
            raise SystemExit(f"[검증 실패] /hot/: 5탭 바에 {label}({href}) 탭이 없습니다.")
    # 순서: 히어로 → 5탭 → 정렬 토글 → 두 10줄 리스트(최신 등록·마감 임박) → 하단 믹스 3장 → 2줄 푸터
    pos_hero_end = text.find("</section>")
    pos_tabs = text.find('<nav class="cross"')
    pos_toggle = text.find('<div class="hot-toggle"')
    pos_list = text.find('<ol class="list" data-hot-list')
    pos_mix = text.find('<section class="mix"')
    if not (0 <= pos_hero_end < pos_tabs < pos_toggle < pos_list < pos_mix):
        raise SystemExit("[검증 실패] /hot/: 히어로 → 5탭 → 정렬 토글 → 10줄 리스트 → 하단 믹스 3장 순서가 아닙니다.")
    if '<article class="card"' in text or 'id="hotList"' in text:
        raise SystemExit("[검증 실패] /hot/: 옛 카드형 목록(.card/#hotList)이 남아 있습니다.")
    # 두 10줄 리스트(정적 HTML 내장): data-hot-panel="newest"(기본 표시) · data-hot-panel="deadline"(기본 hidden)
    panel_matches = list(re.finditer(r'<ol class="list"([^>]*data-hot-list[^>]*)>(.*?)</ol>', text, re.S))
    if len(panel_matches) != 2:
        raise SystemExit(f"[검증 실패] /hot/: 10줄 리스트(<ol class=\"list\" data-hot-list>)가 2개(최신 등록·마감 임박)여야 하는데 {len(panel_matches)}개입니다.")
    panels = {}
    for pm in panel_matches:
        attrs_p, inner_p = pm.group(1), pm.group(2)
        name_m = re.search(r'data-hot-panel="([^"]+)"', attrs_p)
        if not name_m:
            raise SystemExit("[검증 실패] /hot/: data-hot-list 에 data-hot-panel 구분이 없습니다.")
        panels[name_m.group(1)] = (attrs_p, inner_p)
    if list(panels.keys()) != ["newest", "deadline"]:
        raise SystemExit(f"[검증 실패] /hot/: 리스트 패널 순서가 newest → deadline 이 아닙니다: {list(panels.keys())}")
    if " hidden" in panels["newest"][0] or " hidden" not in panels["deadline"][0]:
        raise SystemExit("[검증 실패] /hot/: 기본 표시는 최신 등록, 마감 임박 패널은 hidden 이어야 합니다.")
    for panel_name, (_attrs_p, list_inner) in panels.items():
        rows = re.findall(r'<li data-id="([^"]+)"><a class="row" href="/e/([^"]+)/\?from=hot">', list_inner)
        if len(rows) != expected_cards:
            raise SystemExit(f"[검증 실패] /hot/: {panel_name} 10줄 리스트 {len(rows)}줄 ≠ 기대 {expected_cards}건")
        for i, (did, href_id) in enumerate(rows, 1):
            if did != href_id:
                raise SystemExit(f"[검증 실패] /hot/: {panel_name} {i}번째 줄 링크(/e/{href_id}/)와 data-id({did})가 다릅니다.")
        if expected_cards:
            if list_inner.count('<span class="rank') != expected_cards:
                raise SystemExit(f"[검증 실패] /hot/: {panel_name} 줄마다 순위 배지(.rank)가 있어야 합니다.")
            if list_inner.count('class="rank is-top"') != min(3, expected_cards):
                raise SystemExit(f"[검증 실패] /hot/: {panel_name} 1~3위 순위 배지가 주황(.rank.is-top)이 아닙니다.")
            for i in range(1, expected_cards + 1):
                want = f'<span class="rank{" is-top" if i <= 3 else ""}">{i}</span>'
                if want not in list_inner:
                    raise SystemExit(f"[검증 실패] /hot/: {panel_name} {i}번째 줄 순위 배지가 없습니다.")
            if list_inner.count('<span class="row-name">') != expected_cards:
                raise SystemExit(f"[검증 실패] /hot/: {panel_name} 줄마다 이벤트 제목(.row-name)이 없습니다.")
            if list_inner.count('<span class="ev-meta">') != expected_cards:
                raise SystemExit(f"[검증 실패] /hot/: {panel_name} 줄마다 얇은 메타(.ev-meta)가 없습니다.")
            if list_inner.count('class="chev"') != expected_cards:
                raise SystemExit(f"[검증 실패] /hot/: {panel_name} 줄마다 ›(.chev)가 없습니다.")
            if list_inner.count("무로그인") < expected_cards:
                raise SystemExit(f"[검증 실패] /hot/: {panel_name} 10줄이 모두 무로그인 이벤트여야 합니다.")
    # 최신 등록 패널: ev-NNNN 숫자 내림차순(최신 등록순), 일반 id는 ev-NNNN 뒤에만
    newest_ids = re.findall(r'<li data-id="([^"]+)">', panels["newest"][1])
    seen_plain = False
    prev_num = None
    for eid in newest_ids:
        em = HOT_EV_ID_RE.match(eid)
        if not em:
            seen_plain = True
            continue
        if seen_plain:
            raise SystemExit("[검증 실패] /hot/: 최신 등록 목록에서 ev-NNNN 이벤트가 일반 id 뒤에 있습니다.")
        num = int(em.group(1))
        if prev_num is not None and num >= prev_num:
            raise SystemExit(f"[검증 실패] /hot/: 최신 등록 목록이 ev-NNNN 내림차순이 아닙니다 ({prev_num} → {num}).")
        prev_num = num
    # 하단 믹스 꼬리물기 3장(B안) — 이 페이지 두 목록에 보이는 이벤트는 제외(중복 추천 금지) · ?ref=hot · 2줄 미니멀 푸터
    listed_ids = re.findall(r'<li data-id="([^"]+)">', panels["newest"][1]) + re.findall(r'<li data-id="([^"]+)">', panels["deadline"][1])
    hub_cta.assert_mix(text, "hot", "/hot/", list_page=True, exclude_event_ids=listed_ids)
    if "  .mix {" not in text or "  .mix-row {" not in text:
        raise SystemExit("[검증 실패] /hot/: 하단 믹스 카드 스타일(.mix/.mix-row)이 없습니다.")
    assert_simple_footer(text, "/hot/")
    assert_no_partner_modal(text, "/hot/")
    # 고정 10줄(빌드 시점) — 페이지 안에서 다시 정렬하는 스크립트가 없어야 한다 · JSON-LD 보존
    if "/api/hot" in text or "data-hot-list" not in text:
        raise SystemExit("[검증 실패] /hot/: 고정 목록 페이지에 /api/hot 재정렬 스크립트가 남아 있습니다.")
    for href in ("/issue/", "/trend/", "/food/", "/cafe/"):
        if f'<link rel="prefetch" href="{href}">' not in text:
            raise SystemExit(f"[검증 실패] /hot/: 나머지 탭 prefetch 링크가 없습니다: {href}")
    if '<link rel="prefetch" href="/hot/">' in text:
        raise SystemExit("[검증 실패] /hot/: 현재 페이지(/hot/) prefetch 링크가 들어 있습니다.")
    if "var SHARE_URL = " not in text or "trackPwa('share')" not in text:
        raise SystemExit("[검증 실패] /hot/: 페이지 공유 버튼 스크립트가 없습니다.")
    types, nodes = _jsonld_types(text, "/hot/")
    for need in ("CollectionPage", "ItemList", "BreadcrumbList", "FAQPage"):
        if need not in types:
            raise SystemExit(f"[검증 실패] /hot/: {need} JSON-LD가 없습니다.")
    for node in nodes:
        if node.get("@type") == "ItemList" and node.get("numberOfItems") != expected_cards:
            raise SystemExit("[검증 실패] /hot/: ItemList numberOfItems가 줄 수와 다릅니다.")
        if node.get("@type") == "FAQPage" and len(node.get("mainEntity") or []) != 3:
            raise SystemExit("[검증 실패] /hot/: FAQPage 문항이 3개여야 합니다.")


def validate_calendar_page_html(text: str, expected_cards: int, expected_days: int, today: date, pageno: int = 1, total_pages: int = 1) -> None:
    url = calendar_page_url(pageno)
    label = "/calendar/" if pageno == 1 else f"/calendar/page/{pageno}/"
    hub_cta.assert_alert_sheet(text, "/calendar/")
    assert_unified_page_parity(
        text, label, url, expected_cards,
        meta_max_len=HUB_META_DESC_MAX_CHARS if pageno == 1 else MAX_META_DESC_CHARS,
        meta_min_len=HUB_META_DESC_MIN_CHARS if pageno == 1 else None,
    )
    cm = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    cal_title = html.unescape(cm.group(1)) if cm else ""
    if cal_title != calendar_page_title(pageno) or len(cal_title) > MAX_NAVER_TITLE_CHARS:
        raise SystemExit(f"[검증 실패] {label}: <title>이 예상과 다르거나 40자를 넘습니다: {cal_title!r}")
    if f'<li><a href="/hot/">{esc(HOT_TITLE)}</a></li>' not in text or "실시간 인기 TOP 10" in text:
        raise SystemExit(f"[검증 실패] {label}: 더 보기 /hot/ 링크 문구가 최신 제목(로그인 없는 이벤트 TOP 10)이 아닙니다.")
    if f'<h1 class="brand">{esc(CALENDAR_PAGE_TITLE)}</h1>' not in text:
        raise SystemExit(f"[검증 실패] {label}: h1 제목이 없습니다.")
    if 'href="/calendar.ics"' not in text or "캘린더 구독 (.ics)" not in text:
        raise SystemExit(f"[검증 실패] {label}: .ics 캘린더 구독 버튼이 없습니다.")
    n = text.count('<article class="card"')
    if n != expected_cards:
        raise SystemExit(f"[검증 실패] {label}: 카드 {n}개 ≠ 기대 {expected_cards}건")
    assert_card_title_links(text, expected_cards, label)
    if '--ic-gift:' not in text:
        raise SystemExit(f"[검증 실패] {label}: 경량 카드 아이콘 CSS(CARD_ICON_CSS)가 없습니다.")
    for block in re.findall(r'<article class="card[ "].*?</article>', text, flags=re.S):
        if "<svg" in block:
            raise SystemExit(f"[검증 실패] {label}: 경량 카드에 인라인 SVG가 남아 있습니다.")
    sec_count = text.count('<section class="cal-day')
    if sec_count != expected_days:
        raise SystemExit(f"[검증 실패] {label}: 날짜 묶음 {sec_count}개 ≠ 기대 {expected_days}일")
    types, nodes = _jsonld_types(text, label)
    for need in ("CollectionPage", "ItemList", "BreadcrumbList"):
        if need not in types:
            raise SystemExit(f"[검증 실패] {label}: {need} JSON-LD가 없습니다.")
    # FAQPage(JSON-LD 전용 3문항) — /calendar/ 1페이지에만 있어야 한다.
    faq_nodes = [node for node in nodes if node.get("@type") == "FAQPage"]
    if pageno == 1:
        if len(faq_nodes) != 1 or len(faq_nodes[0].get("mainEntity") or []) != 3:
            raise SystemExit(f"[검증 실패] {label}: FAQPage(JSON-LD 전용) 문항이 3개여야 하는데 {len(faq_nodes)}개 노드입니다.")
    elif faq_nodes:
        raise SystemExit(f"[검증 실패] {label}: 분할 페이지에는 FAQPage를 반복하지 않습니다.")
    for node in nodes:
        if node.get("@type") == "ItemList" and node.get("numberOfItems") != expected_cards:
            raise SystemExit(f"[검증 실패] {label}: ItemList numberOfItems가 카드 수와 다릅니다.")
    if expected_cards and text.count("바로 참여하기") < expected_cards:
        raise SystemExit(f"[검증 실패] {label}: 카드마다 '바로 참여하기' 버튼이 있어야 합니다.")
    # 정적 분할 페이지 이동(.pager) — 모든 페이지 번호 링크 + 이전/다음(rel=prev/next)
    if total_pages > 1:
        pm = re.search(r'<nav class="pager"[^>]*>(.*?)</nav>', text, flags=re.S)
        if not pm:
            raise SystemExit(f"[검증 실패] {label}: 페이지 이동(.pager)이 없습니다.")
        pager_inner = pm.group(1)
        for p in range(1, total_pages + 1):
            if p == pageno:
                if 'aria-current="page"' not in pager_inner:
                    raise SystemExit(f"[검증 실패] {label}: 현재 페이지 표시(aria-current)가 없습니다.")
            else:
                want_href = CALENDAR_PAGE_PATH if p == 1 else f"{CALENDAR_PAGE_PATH}page/{p}/"
                if f'href="{want_href}"' not in pager_inner:
                    raise SystemExit(f"[검증 실패] {label}: 페이지 이동에 {p}페이지 링크({want_href})가 없습니다.")
        if pageno < total_pages and 'rel="next"' not in pager_inner:
            raise SystemExit(f"[검증 실패] {label}: 다음 페이지(rel=next) 링크가 없습니다.")
        if pageno > 1 and 'rel="prev"' not in pager_inner:
            raise SystemExit(f"[검증 실패] {label}: 이전 페이지(rel=prev) 링크가 없습니다.")
    elif 'class="pager"' in text:
        raise SystemExit(f"[검증 실패] {label}: 단일 페이지에 .pager가 들어 있습니다.")


# ────────────────────────────── 메인 ──────────────────────────────



# ────────────────────────────── 14) /about/ · /contact/ · /terms/ 정적 정보 페이지 ──────────────────────────────

# /privacy(privacy.html)와 같은 N1 노션 웜페이퍼(#F7F6F3) · 에디토리얼 톤. 정보 페이지 3종이 공유한다.
INFO_PAGE_CSS = """
  :root {
    --ground: #F7F6F3;
    --card: #FFFFFF;
    --fill: #EFEFED;
    --text: #37352F;
    --quiet: #787774;
    --faint: #9B9A97;
    --key: #37352F;
    --on-key: #FFFFFF;
    --radius-card: 20px;
    --radius-part: 12px;
  }
  *, *::before, *::after { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  html, body { margin: 0; padding: 0; }
  body {
    background: var(--ground);
    color: var(--text);
    font-family: Pretendard, system-ui, -apple-system, sans-serif;
    font-size: 15px;
    line-height: 1.6;
    word-break: keep-all;
    overflow-wrap: break-word;
    -webkit-tap-highlight-color: transparent;
    -webkit-font-smoothing: antialiased;
  }
  h1, h2, h3, p, ul, ol { margin: 0; }
  ul, ol { padding-left: 18px; display: flex; flex-direction: column; gap: 6px; }
  a { color: inherit; }

  .wrap {
    width: 100%;
    max-width: 720px;
    margin: 0 auto;
    padding: max(14px, env(safe-area-inset-top)) 16px calc(28px + env(safe-area-inset-bottom));
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  @media (min-width: 760px) {
    .wrap { padding: 24px 24px calc(36px + env(safe-area-inset-bottom)); gap: 16px; }
  }

  .top { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 2px 2px 0; }
  .brand { font-size: 20px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.2; text-decoration: none; }
  .back-link {
    font-size: 13px; font-weight: 600; color: var(--quiet); text-decoration: none;
    display: inline-flex; align-items: center; min-height: 36px; padding: 0 12px;
    background: var(--card); border-radius: 999px; white-space: nowrap;
  }

  .hero {
    border-radius: var(--radius-card);
    padding: 22px 22px 20px;
    background: linear-gradient(135deg, #161B26 0%, #0F131C 100%);
    color: #FFFFFF;
    display: flex; flex-direction: column; gap: 6px;
  }
  .hero h1 { font-size: 24px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.25; }
  .hero p { font-size: 13px; color: rgb(255 255 255 / .72); line-height: 1.5; }

  .card { background: var(--card); border-radius: var(--radius-card); padding: 18px 18px 16px; display: flex; flex-direction: column; gap: 10px; }
  .card h2 { font-size: 16.5px; font-weight: 800; letter-spacing: -0.01em; line-height: 1.35; }
  .card h3 { font-size: 14px; font-weight: 700; color: var(--text); margin-top: 4px; }
  .card p, .card li { font-size: 13.5px; line-height: 1.65; color: var(--quiet); }
  .card p strong, .card li strong { color: var(--text); font-weight: 700; }
  .card a { color: var(--text); text-decoration: underline; text-underline-offset: 2px; }
  .card .mail-address { font-weight: 700; color: var(--text); word-break: break-all; }
  .meta { font-size: 12px; color: var(--faint); }

  /* /about/ 상단 Peanut Studio 링크 카드 (가로형 로고, 테두리 카드 강조) — 2027-01-02 */
  .studio {
    display: flex; align-items: center; justify-content: space-between; gap: 14px;
    padding: 18px 20px; background: #FFFFFF; border: 1.5px solid #37352F; border-radius: var(--radius-card);
    text-decoration: none;
    box-shadow: 0 6px 20px rgba(20, 20, 20, .06); transition: transform .15s ease, box-shadow .15s ease;
  }
  .studio:hover { transform: translateY(-2px); box-shadow: 0 10px 26px rgba(20, 20, 20, .10); }
  .studio:active { transform: scale(.99); }
  .studio-left { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; min-width: 0; }
  .studio-k { font-size: 10.5px; font-weight: 800; letter-spacing: .04em; color: #787774; text-transform: lowercase; }
  .studio-logo { height: 34px; width: auto; display: block; }
  .studio p { font-size: 12.5px; color: var(--quiet); line-height: 1.45; }
  .studio-pill { flex: 0 0 auto; font-size: 12.5px; font-weight: 700; color: #FFFFFF; background: #37352F; padding: 9px 14px; border-radius: 999px; white-space: nowrap; }
  @media (max-width: 390px) { .studio { flex-direction: column; align-items: flex-start; gap: 12px; } .studio-pill { width: 100%; text-align: center; } }

  .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    width: 100%; min-height: 52px; padding: 0 14px;
    border: 0; border-radius: var(--radius-part);
    background: var(--key); color: var(--on-key);
    font: inherit; font-size: 14.5px; font-weight: 700; text-decoration: none;
    cursor: pointer;
  }
  .btn:active { transform: scale(.98); }

  .foot { display: flex; flex-direction: column; gap: 4px; padding: 8px 2px 0; text-align: center; font-size: 12.5px; line-height: 1.55; color: var(--quiet); }
  .foot-brand { margin: 0; line-height: 0; }
  .foot-logo { height: 20px; width: auto; display: block; margin: 0 auto 2px; opacity: .82; }
  .foot-links { font-size: 12.5px; text-align: center; line-height: 1.5; color: var(--quiet); }
  .foot-links a { color: var(--quiet); text-decoration: underline; text-underline-offset: 2px; }
  @media (max-width: 340px) { .foot-links { font-size: 11.5px; } }
"""

INFO_PAGES = {
    "about": {
        "path": ABOUT_PATH,
        "title": "소개",
        "h1": "피넛Pick 소개",
        "hero": "매일 쏟아지는 이벤트 중, 로그인 없이 바로 참여할 수 있는 알짜배기만 모아 검증해 드립니다.",
        "description": "피넛Pick 소개. 매일 무로그인 이벤트를 모아 원문·마감일·당첨 인원을 검증해 정리하는 기준과 정정·제보 방법을 안내합니다.",
        "body": """
  <a class="studio" id="studio" href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener" aria-label="Peanut Studio 소개 페이지 열기">
    <div class="studio-left">
      <span class="studio-k">made by</span>
      <img src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" class="studio-logo" width="395" height="80">
      <p>작고 단단한 브랜드를 만듭니다.<br>광고 · 협업 · 커피챗</p>
    </div>
    <span class="studio-pill">둘러보기 ↗</span>
  </a>

  <section class="card" id="operator">
    <h2>한눈에 보기</h2>
    <ul>
      <li><strong>운영·제작</strong>: <a href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener"><strong>Peanut Studio ↗</strong></a></li>
      <li><strong>사이트</strong>: peanutpick.com</li>
      <li><strong>하는 일</strong>: 사람과 AI에이전트 모두를 위한 SEO·AEO·GEO 최적화 허브. 매일 쏟아지는 정보 속에서 지금 챙길 알짜만 골라 정리합니다.</li>
    </ul>
  </section>

  <section class="card" id="content">
    <h2>다루는 콘텐츠</h2>
    <ul>
      <li><strong>이벤트 모음</strong> — <a href="/giftcard/">기프티콘 이벤트 모음</a>(커피·음료, 상품권·포인트·네이버페이, 경품·굿즈, 공공기관 설문·만족도 조사, SNS·앱 이벤트). 참여 허들이 낮은 순(무로그인 → SNS → 카카오 로그인 → 회원 로그인 …)으로 보여 드립니다.</li>
      <li><strong>오늘의 콘텐츠 TOP 10</strong> — <a href="/food/">맛집</a> · <a href="/cafe/">카페·빵집</a> · <a href="/issue/">실시간 이슈</a> · <a href="/trend/">실시간 검색어</a> · <a href="/quiz/">오늘의 퀴즈</a> · <a href="/deal/">특가·1+1</a> · <a href="/saju/">오늘의 운세</a> · <a href="/lotto/">로또</a>. 한눈에 훑는 10줄 목록으로 정리합니다.</li>
      <li><strong>도구 페이지</strong> — <a href="/guide/">무로그인 가이드</a> · <a href="/answers/">퀴즈 정답 모음</a> · <a href="/calendar/">마감 캘린더</a> · <a href="/ended/">마감 아카이브</a> · <a href="/hot/">로그인 없는 이벤트 TOP 10</a></li>
    </ul>
  </section>

  <section class="card" id="verify">
    <h2>검증 기준</h2>
    <p>피넛Pick은 많이 모으는 것보다 <strong>원문과 맞는 정보</strong>를 먼저 봅니다. 아래 순서로 확인한 공고만 싣습니다.</p>
    <ol>
      <li><strong>발행처 원문 확인</strong> — 주최 기관·기업의 공식 공고·공식 페이지를 원문으로 확인합니다.</li>
      <li><strong>마감일·당첨 인원·참여 방식 대조</strong> — 마감 시각, 당첨 인원, 로그인 필요 여부(무로그인·SNS·카카오 로그인 등)를 공고와 대조합니다.</li>
      <li><strong>참여 링크 점검</strong> — 공식 참여 링크의 HTTP 200 응답을 점검하고, 끊긴 링크·잘못된 주소는 목록에서 내립니다.</li>
      <li><strong>자동 수집 + 사람 검수</strong> — 자동 수집으로 후보를 모은 뒤, 사람이 원문을 다시 확인해 검수합니다. 제목·경품·마감일이 원문과 다르면 바로잡습니다.</li>
      <li><strong>하루 2회 갱신</strong> — 매일 07:00 · 17:00(KST) 새 공고를 반영하고, 마감된 이벤트는 진행 중 목록에서 내려 마감 아카이브로 옮깁니다.</li>
    </ol>
  </section>

  <section class="card" id="independence">
    <h2>광고와 정보의 독립성</h2>
    <ul>
      <li>광고·협찬·제휴 여부는 이벤트의 목록 노출이나 순서에 영향을 주지 않습니다.</li>
      <li>피넛Pick은 공개된 공고를 정리해 연결해 드리는 서비스이며, 이벤트의 주최·응모·당첨자 선정·경품 지급은 각 주최 기관·기업의 책임입니다.</li>
      <li>사이트 운영을 위해 일부 페이지에 광고(Google AdSense·카카오 애드핏 등)가 실릴 수 있습니다.</li>
    </ul>
  </section>

  <section class="card" id="correction">
    <h2>정정·제보 방법</h2>
    <p>잘못된 정보나 마감·변경된 이벤트를 발견하시면 이벤트명·링크와 함께 <a href="/contact/">문의 페이지</a>나 <a href="mailto:peanut.minho@gmail.com">peanut.minho@gmail.com</a>으로 알려 주세요. 원문을 확인한 뒤 빠르게 수정하겠습니다.</p>
    <p class="meta">관련 안내: <a href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener">광고·협업</a> · <a href="/terms/">이용약관</a> · <a href="/privacy">개인정보처리방침</a></p>
  </section>
""",
    },
    "contact": {
        "path": CONTACT_PATH,
        "title": "문의 및 협업",
        "h1": "문의 및 협업",
        "hero": "협업·광고·정정·제보·삭제 요청을 이메일로 받습니다.",
        "description": "피넛Pick 문의 및 협업 안내. 협업·광고 제휴, 이벤트 정정·제보, 삭제 요청을 peanut.minho@gmail.com으로 받습니다.",
        "body": """
  <section class="card" id="email">
    <h2>이메일로 연락하기</h2>
    <p>아래 버튼을 누르면 메일 앱이 열립니다. 받는 사람은 <span class="mail-address">peanut.minho&#64;gmail.com</span>입니다.</p>
    <a class="btn" href="mailto:peanut.minho&#64;gmail.com">peanut.minho&#64;gmail.com 으로 메일 보내기 →</a>
    <p class="meta">메일 앱이 열리지 않거나 주소가 가려져 보이면, 받는 사람 칸에 <strong>peanut.minho&#64;gmail.com</strong>을 직접 입력해 보내 주세요. (Cloudflare 이메일 보호 기능이 켜져 있으면 주소가 자동으로 가려져 보일 수 있습니다.)</p>
    <p class="meta">가려짐 없이 보이는 주소: <strong>peanut.minho&#64;gmail.com</strong> (골뱅이 기호는 @)</p>
  </section>

  <section class="card" id="types">
    <h2>이런 문의·협업을 받습니다</h2>
    <ul>
      <li><strong>이벤트 정보 정정·제보</strong> — 이벤트명·링크와 잘못된 내용(예: 마감일·당첨 인원·참여 방식)을 적어 주세요.</li>
      <li><strong>게시 중단·삭제 요청</strong> — 주최 기관·기업 담당자께서 삭제를 원하시면 이벤트명·링크와 함께 보내 주시면 확인 후 처리하겠습니다.</li>
      <li><strong>협업·광고·콘텐츠 제휴</strong> — 협업 내용·기간·조건을 간단히 적어 주세요.</li>
      <li><strong>사이트 오류 제보</strong> — 페이지 주소와 사용 중인 기기·브라우저를 함께 알려 주시면 확인이 빠릅니다.</li>
    </ul>
  </section>

  <section class="card" id="note">
    <h2>참고</h2>
    <ul>
      <li>이벤트 참여·당첨 확인·경품 문의는 각 주최 기관·기업에 문의해 주세요. 피넛Pick은 이벤트 참여를 대행하거나 보증하지 않습니다.</li>
      <li>메일을 확인하는 대로 회신드립니다.</li>
    </ul>
    <p class="meta">관련 안내: <a href="/about/">소개</a> · <a href="/terms/">이용약관</a> · <a href="/privacy">개인정보처리방침</a></p>
  </section>
""",
    },
    "terms": {
        "path": TERMS_PATH,
        "title": "이용약관",
        "h1": "이용약관",
        "hero": "피넛Pick을 이용할 때 알아 두어야 할 안내와 면책 유의사항입니다.",
        "description": "피넛Pick 이용약관. 이용안내, 면책 유의사항, 광고·제휴 고지까지 서비스 이용에 필요한 안내를 담았습니다.",
        "body": """
  <section class="card" id="guide">
    <h2>이용안내</h2>
    <ul>
      <li><strong>피넛Pick</strong>은 공개된 이벤트·설문 정보를 정리해 연결해 드리는 큐레이션 서비스입니다.</li>
      <li>별도 회원가입·로그인 없이 누구나 무료로 이용할 수 있습니다.</li>
      <li>이벤트 정보는 각 주최 기관·기업의 공식 공고를 기준으로 하며, 사이트의 정보는 참고용입니다. 참여 전에 반드시 원문에서 조건·기간·경품을 확인해 주세요.</li>
    </ul>
  </section>

  <section class="card" id="disclaimer">
    <h2>면책 유의사항</h2>
    <ul>
      <li>개별 이벤트의 주최·응모·당첨자 선정·경품 지급 등 운영 책임은 각 주최 기관·기업에 있습니다.</li>
      <li>주최 측 사정으로 이벤트가 조기 종료되거나 내용·기간·경품이 변경될 수 있으므로, 참여 전에 반드시 해당 이벤트 페이지의 안내를 확인해 주세요.</li>
      <li>본 사이트는 이벤트 참여를 대행·보증하지 않으며, 이벤트 정보의 최신 내용과 상세 조건은 각 카드의 원문 링크를 기준으로 합니다.</li>
      <li>외부 이벤트 페이지로 이동한 뒤의 개인정보 처리와 이용 조건에는 해당 사이트의 정책이 적용됩니다.</li>
      <li>이용자는 각 이벤트의 참여 조건과 중복 응모 제한을 확인한 뒤 본인의 판단과 책임으로 참여합니다.</li>
      <li>사이트 점검·장애·천재지변 등으로 정보가 일시적으로 최신 상태가 아닐 수 있습니다.</li>
    </ul>
  </section>

  <section class="card" id="ad">
    <h2>광고·제휴 고지</h2>
    <p>피넛Pick은 Google AdSense·카카오 애드핏 등 광고 게재와 일부 제휴 링크를 통해 수수료를 받을 수 있으며, 광고·제휴 여부가 정보의 내용이나 목록 순서에 영향을 미치지 않습니다.</p>
  </section>

  <section class="card" id="ask">
    <h2>문의</h2>
    <ul>
      <li>이용약관·이벤트 정보 문의: <a href="/contact/">문의 페이지</a> · <a href="mailto:peanut.minho@gmail.com">peanut.minho@gmail.com</a></li>
      <li>개인정보 처리 안내: <a href="/privacy">개인정보처리방침</a></li>
      <li>운영·제작: <strong>Peanut Studio</strong></li>
    </ul>
  </section>
""",
    },
}


def build_info_page(slug: str, today: date) -> str:
    """/about/ · /contact/ · /terms/ 공통 템플릿 — N1 노션 웜페이퍼(#F7F6F3) · Peanut Studio 에디토리얼 톤."""
    page = INFO_PAGES[slug]
    url = SITE + page["path"]
    full_title = f'{page["title"]} | 피넛Pick'
    desc = page["description"]
    lastmod = INFO_PAGE_LASTMOD.get(slug, INFO_LASTMOD)
    # 정보 페이지별 schema.org 유형 — 소개는 AboutPage, 문의는 ContactPage, 약관은 WebPage.
    ld_type = {"about": "AboutPage", "contact": "ContactPage", "terms": "WebPage"}[slug]
    main_node = {
        "@type": ld_type,
        "@id": url + "#webpage",
        "url": url,
        "name": full_title,
        "description": desc,
        "inLanguage": "ko-KR",
        "dateModified": lastmod,
        "isPartOf": {"@id": SITE + "/#website"},
        "publisher": {"@id": SITE + "/#organization"},
    }
    if slug in ("about", "contact"):
        # AboutPage/ContactPage는 설명 대상(운영 주체 Organization)을 mainEntity로 가리킨다.
        main_node["mainEntity"] = {"@id": SITE + "/#organization"}
    org_node = site_org_node()
    if slug == "about":
        # /about/ Organization에는 운영 스튜디오(Peanut Studio) 소개 페이지도 sameAs로 연결한다(2027-01-02).
        org_node = {**org_node, "sameAs": [*org_node["sameAs"], STUDIO_URL]}
    jsonld_obj = {
        "@context": "https://schema.org",
        "@graph": [main_node, org_node],
    }
    jsonld = json.dumps(jsonld_obj, ensure_ascii=False, indent=1).replace("<", "\\u003c")
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(full_title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{SITE}/og-image.png?v=9">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="피넛Pick · 알짜배기 이벤트 모음">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(full_title)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{SITE}/og-image.png?v=9">
<meta name="theme-color" content="#F7F6F3">
{ICON_LINKS_HTML}
<style>{INFO_PAGE_CSS}</style>
<script type="application/ld+json">
{jsonld}
</script>
</head>
<body>
<main class="wrap">

  <header class="top">
    <a class="brand" href="/">피넛Pick</a>
    <a class="back-link" href="/">← 메인으로</a>
  </header>

  <section class="hero">
    <h1>{esc(page["h1"])}</h1>
    <p>{esc(page["hero"])}</p>
    <p class="meta" style="color: rgba(255,255,255,.55);">최종 업데이트 {lastmod}</p>
  </section>
{page["body"]}
  <a class="btn" href="/">← 피넛Pick으로 돌아가기</a>

  {simple_footer_html()}

</main>
<!-- Cloudflare Web Analytics --><script type='module' src='https://static.cloudflareinsights.com/beacon.min.js' data-cf-beacon='{{"token": "aedccbdcc7e6414d8be004dd1adaa2dd"}}'></script><!-- End Cloudflare Web Analytics -->
</body>
</html>
"""


def validate_info_page(text: str, slug: str) -> None:
    hub_cta.assert_alert_sheet(text, f"/{slug}/")
    page = INFO_PAGES[slug]
    url = SITE + page["path"]
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', text, flags=re.S)
    if not blocks:
        raise SystemExit(f"[검증 실패] /{slug}/: JSON-LD 블록이 없습니다.")
    expected_type = {"about": "AboutPage", "contact": "ContactPage", "terms": "WebPage"}[slug]
    ld_types = []
    for b in blocks:
        try:
            ld_obj = json.loads(b)
        except json.JSONDecodeError as e:
            raise SystemExit(f"[검증 실패] /{slug}/ JSON-LD 파싱 오류: {e}")
        for node in ld_obj.get("@graph", []):
            ld_types.append(node.get("@type"))
    if expected_type not in ld_types:
        raise SystemExit(f"[검증 실패] /{slug}/: JSON-LD에 {expected_type} 유형이 없습니다.")
    if "Organization" not in ld_types:
        raise SystemExit(f"[검증 실패] /{slug}/: JSON-LD에 Organization 노드가 없습니다.")
    assert_meta_description(text, f"/{slug}/")
    for needle in (
        '<meta charset="utf-8">',
        '<meta name="color-scheme" content="light">',
        '<meta name="theme-color" content="#F7F6F3">',
        f'<link rel="canonical" href="{url}">',
        '<meta name="robots" content="index, follow',
        "Peanut Studio",
        "peanut.minho@gmail.com",
        "최종 업데이트 " + INFO_PAGE_LASTMOD.get(slug, INFO_LASTMOD),
        legal_links_html(),
    ):
        if needle not in text:
            raise SystemExit(f"[검증 실패] /{slug}/: 필수 요소가 없습니다: {needle}")
    if "privacy.html" in text:
        raise SystemExit(f"[검증 실패] /{slug}/: 옛 privacy.html 링크가 남아 있습니다.")
    for href in ("/about/", ADVERTISE_HREF, "/terms/", "/privacy"):
        if f'href="{href}"' not in text:
            raise SystemExit(f"[검증 실패] /{slug}/: 푸터 법적 링크가 없습니다: {href}")
    assert_simple_footer(text, f"/{slug}/")
    assert_no_partner_modal(text, f"/{slug}/")
    if slug == "contact":
        # Cloudflare 이메일 난독화를 피하려고 @를 &#64; 엔티티로 적는다(화면에는 peanut.minho@gmail.com 그대로 표시).
        if 'href="mailto:peanut.minho&#64;gmail.com"' not in text:
            raise SystemExit("[검증 실패] /contact/: 평문 mailto 링크가 없습니다.")
        if "peanut.minho&#64;gmail.com" not in text:
            raise SystemExit("[검증 실패] /contact/: 평문 이메일 주소가 없습니다.")
        if "받는 사람 칸에" not in text or "가려져 보이면" not in text:
            raise SystemExit("[검증 실패] /contact/: 이메일 난독화 대비 안내 문구가 없습니다.")
        if "<title>문의 및 협업 | 피넛Pick</title>" not in text or "<h1>문의 및 협업</h1>" not in text:
            raise SystemExit("[검증 실패] /contact/: 페이지 제목/제목이 '문의 및 협업'이 아닙니다.")
        if "협업·광고" not in text or "협업·광고·콘텐츠 제휴" not in text:
            raise SystemExit("[검증 실패] /contact/: 협업·광고 안내 문구가 없습니다.")
    if slug == "about":
        for word in ("검증 기준", "발행처 원문", "HTTP 200", "07:00 · 17:00(KST)", "자동 수집", "사람 검수", "정정·제보", "SEO·AEO·GEO 최적화 허브"):
            if word not in text:
                raise SystemExit(f"[검증 실패] /about/: 필수 내용이 없습니다: {word}")
        if 'src="/assets/peanut-studio-logo-h.png?v=2"' not in text or 'class="studio-logo"' not in text:
            raise SystemExit("[검증 실패] /about/: Peanut Studio 가로형 로고(peanut-studio-logo-h.png)가 없습니다.")
        if 'class="studio-k"' not in text or '작고 단단한 브랜드를 만듭니다.<br>광고 · 협업 · 커피챗' not in text:
            raise SystemExit("[검증 실패] /about/: Peanut Studio 카드 문구(제작 표기·두 줄 소개)가 없습니다.")
        if 'class="studio-pill"' not in text or 'href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener">광고·협업</a>' not in text:
            raise SystemExit("[검증 실패] /about/: Peanut Studio 링크(로고·필·광고·협업)가 없습니다.")
        # 2027-01-02: /about/ 상단 Peanut Studio 소개 카드(#studio) 클릭은 /api/studio-click 으로 src=about 으로 집계한다
        if '<a class="studio" id="studio" href="https://peanut-studio.vercel.app/"' not in text:
            raise SystemExit("[검증 실패] /about/: Peanut Studio 소개 카드(#studio) 링크가 없습니다.")
        if text.count("navigator.sendBeacon('/api/studio-click', blob)") != 1:
            raise SystemExit("[검증 실패] /about/: 광고·협업 클릭 집계(/api/studio-click) 스크립트가 정확히 1개가 아닙니다.")
        if "else if (a.id === 'studio' || (a.closest && a.closest('#studio'))) src = 'about';" not in text:
            raise SystemExit("[검증 실패] /about/: Peanut Studio 소개 카드(#studio) 클릭이 src=about 으로 집계되지 않습니다.")
        if "링크 추가" in text or "badge-new" in text:
            raise SystemExit("[검증 실패] /about/: 미리보기 전용 딱지(badge-new/링크 추가)가 남아 있습니다.")
        if '<a href="/giftcard/">기프티콘 이벤트 모음</a>' not in text:
            raise SystemExit("[검증 실패] /about/: /giftcard/ 앵커('기프티콘 이벤트 모음')가 없습니다.")
        for hub_href in ("/food/", "/cafe/", "/issue/", "/trend/", "/quiz/", "/deal/", "/saju/", "/lotto/",
                        "/guide/", "/answers/", "/calendar/", "/ended/", "/hot/", "/giftcard/"):
            if f'href="{hub_href}"' not in text:
                raise SystemExit(f"[검증 실패] /about/: 허브 링크가 없습니다: {hub_href}")
        about_ld_text = "".join(blocks)
        if STUDIO_URL not in about_ld_text or '"dateModified": "2027-01-02"' not in text:
            raise SystemExit("[검증 실패] /about/: JSON-LD dateModified/sameAs(Peanut Studio)가 없습니다.")
    if slug == "terms":
        for word in ("이용안내", "면책 유의사항", "광고·제휴 고지"):
            if word not in text:
                raise SystemExit(f"[검증 실패] /terms/: 필수 내용이 없습니다: {word}")


def parse_as_of(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick 정적 SEO·AEO 산출물 빌드")
    ap.add_argument("--root", default=str(ROOT), help="today-jupjup 폴더 (기본: 이 스크립트가 있는 폴더)")
    ap.add_argument("--as-of", default=None, help="기준 시각 ISO 8601 (기본: 현재 KST 시각)")
    ap.add_argument("--top", type=int, default=20, help="ItemList JSON-LD에 넣을 상위 이벤트 수 (기본 20)")
    ap.add_argument("--ping", action="store_true", help="빌드 후 ping_indexnow.py 실행 (배포 반영 뒤 사용)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    META_DESC_SEEN.clear()
    now = parse_as_of(args.as_of) or datetime.now(KST)
    today = now.date()

    data, events = load_events(root)
    # events.json 구조화 필드 보강(type·minutes·steps) — 진행 중 이벤트만, 기존 필드는 바꾸지 않는다.
    events_json_before = (root / "events.json").stat().st_size
    enriched_count = enrich_active_events(data, today)
    # events.json을 들여쓰기 없는 압축 JSON으로 저장(스키마·값 그대로, 크기만 줄임)
    events_json_after = write_events_json_compact(root, data)
    ongoing, expired = split_events(events, now)
    stats = compute_stats(events, ongoing, expired, now, today)
    updated = str(data.get("updated") or today.isoformat())

    # ── GEO 경량 피드 2종 (events-active.json · events-no-login.json) — events.json은 그대로 두고 파생 JSON만 생성 ──
    light_feeds = write_light_feeds(root, ongoing, now, updated)
    light_active_save = (1 - light_feeds["active_bytes"] / events_json_after) * 100 if events_json_after else 0
    light_nologin_save = (1 - light_feeds["no_login_bytes"] / events_json_after) * 100 if events_json_after else 0

    # ── index.html ──
    index_path = root / "index.html"
    html_text = index_path.read_text(encoding="utf-8")

    ssr_cards = ongoing[:MAIN_SSR_CARD_LIMIT]
    html_text = replace_block(html_text, "SSR_EVENTS", build_ssr_events(ssr_cards, today), "index.html")

    itemlist_script = (
        "\n"
        '<script type="application/ld+json" id="ssr-itemlist-jsonld">'
        + build_itemlist_jsonld(ongoing, today, args.top)
        + "</script>\n"
    )
    html_text = replace_block(html_text, "SSR_ITEMLIST_JSONLD", itemlist_script, "index.html")

    stat_sub = f"오늘 마감 {stats['today_close']}건 · 3일 내 마감 {stats['soon']}건"
    html_text = replace_block_optional(html_text, "SSR_TODAY", esc(f"{today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"))
    html_text = replace_block(html_text, "SSR_STAT_OPEN", str(stats["active"]), "index.html")
    html_text = replace_block(html_text, "SSR_STAT_SUB", esc(stat_sub), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_ALL", str(stats["active"]), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_NOLOGIN", str(stats["nologin"]), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_SNS", str(stats["sns"]), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_SOON", str(stats["soon"]), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_HIGHWIN", str(stats["highwin"]), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_CLOSED7", str(stats["closed7"]), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_FAST", str(stats["fast"]), "index.html")

    # ── 메인(/) 검색 제목·설명 A안 + FAQPage JSON-LD + GEO 발견 링크(정적 태그) ──
    index_desc = index_meta_description(stats)
    html_text = apply_index_head_meta(html_text, index_desc)
    html_text = replace_block(html_text, "SSR_FAQ_JSONLD", build_index_faq_jsonld(stats, today), "index.html")

    # CollectionPage의 dateModified를 오늘 날짜로
    html_text, n_mod = re.subn(r'("dateModified"\s*:\s*")[^"]*(")', rf"\g<1>{today.isoformat()}\g<2>", html_text)
    if n_mod != 1:
        raise SystemExit(f"[오류] index.html의 dateModified 를 1곳에서 고쳐야 하는데 {n_mod}곳을 찾았습니다.")

    # ── 무료 알림 바텀시트(전 페이지 공용) 주입 — a4dfc5d 메인 전용에서 전 공개 페이지 확장(2026-12-29) ──
    html_text = hub_cta.inject_alert_sheet(html_text)
    validate_index_html(html_text, len(ssr_cards), root)
    # 안전한 HTML 공백 축소(압축): <script>·<style>·<pre>·<textarea>·주석은 원문 그대로 두고
    # 바깥 HTML 마크업 공백만 줄인다. 압축 후에도 검증을 다시 통과해야 저장한다.
    index_bytes_before = len(html_text.encode("utf-8"))
    html_text = minify_html_whitespace(html_text)
    validate_index_html(html_text, len(ssr_cards), root)
    index_bytes_after = len(html_text.encode("utf-8"))
    index_path.write_text(html_text, encoding="utf-8")

    # ── llms-full.txt ──
    content_hubs = load_content_hubs(root)  # /food/·/issue/·/trend/·/cafe/ 최신 항목 요약 + URL
    llms_full = build_llms_full(events, ongoing, expired, data, now, today, stats, content_hubs)
    (root / "llms-full.txt").write_text(llms_full, encoding="utf-8")

    # ── llms.txt ──
    llms_path = root / "llms.txt"
    llms_text = llms_path.read_text(encoding="utf-8")
    llms_text = normalize_llms_txt(llms_text)
    llms_text = replace_block(llms_text, "SSR_LLMS_STATS", build_llms_stats(stats, ongoing, now, updated, content_hubs), "llms.txt")
    llms_path.write_text(llms_text, encoding="utf-8")

    # ── robots.txt ── (sitemap.xml은 모든 HTML을 쓴 뒤 맨 끝에서 생성 — 본문 해시 캐시로 lastmod 판정)
    robots_text = build_robots_txt(today)
    (root / "robots.txt").write_text(robots_text, encoding="utf-8")

    # ── 카테고리별 정적 랜딩 페이지 16종 (/survey/·/big/·/sns/·/naverpay/·/apptech/·/month/2027-01/·/brand/*·/public/ 포함) ──
    counts = landing_counts(ongoing, today)
    landing_lines = []
    for page in LANDING_PAGES:
        # 랜딩 페이지는 기존대로 마감 임박순 유지(메인 목록의 HOW_RANK 허들순 정렬을 적용하지 않는다)
        # 단 /sns/만 추천순(공식 → 공공기관·대기업 → 마감 날짜순 → 당첨 많은 순) 기본 정렬 (2027-01-03 지시).
        if page["slug"] == "sns":
            items = sns_recommend_order([(ev, dl) for ev, dl in ongoing if landing_filter(page["slug"], ev, dl, today)])
        else:
            items = deadline_first_order([(ev, dl) for ev, dl in ongoing if landing_filter(page["slug"], ev, dl, today)])
        base_dir = root / landing_dir(page)
        base_dir.mkdir(parents=True, exist_ok=True)
        total_items = len(items)
        # 대용량 랜딩(sns·giftcard)만 60장 단위로 정적 분할(/sns/page/2/ …) — 예전에 남은 page/ 폴더는 먼저 지운다.
        paged_dir = base_dir / "page"
        if paged_dir.exists():
            shutil.rmtree(paged_dir)
        if page["slug"] in PAGINATED_LANDING_SLUGS and total_items > LIST_PAGE_SIZE:
            total_pages = list_page_count(total_items)
            chunks = [items[i:i + LIST_PAGE_SIZE] for i in range(0, total_items, LIST_PAGE_SIZE)]
        else:
            total_pages = 1
            chunks = [items]
        for pageno, chunk in enumerate(chunks, 1):
            out_dir = base_dir if pageno == 1 else paged_dir / str(pageno)
            out_dir.mkdir(parents=True, exist_ok=True)
            landing_text = hub_cta.inject_alert_sheet(build_landing_html(page, chunk, counts, stats, now, today, pageno=pageno, total_pages=total_pages, faq_items=items))
            validate_landing_html(landing_text, len(chunk), page, pageno=pageno, total_pages=total_pages)
            # 안전한 HTML 공백 축소(메인 index.html과 같은 함수) — <script>·<style>·<pre>는 원문 보존.
            # 축소 후에도 검증을 다시 통과해야 저장한다.
            landing_bytes_before = len(landing_text.encode("utf-8"))
            landing_text = minify_html_whitespace(landing_text)
            validate_landing_html(landing_text, len(chunk), page, pageno=pageno, total_pages=total_pages)
            landing_bytes_after = len(landing_text.encode("utf-8"))
            (out_dir / "index.html").write_text(landing_text, encoding="utf-8")
            page_note = "" if total_pages == 1 else f" · {pageno}/{total_pages}페이지"
            landing_lines.append(f"{page['path']}{'' if pageno == 1 else f'page/{pageno}/'} {len(chunk)}건{page_note} (공백 축소 {landing_bytes_before:,} → {landing_bytes_after:,} bytes)")

    # ── AEO 질문형 가이드 (/guide/) ──
    guide_dir = root / GUIDE_PAGE["slug"]
    guide_dir.mkdir(parents=True, exist_ok=True)
    guide_text = hub_cta.inject_alert_sheet(build_guide_html(counts, stats, now, today))
    validate_guide_html(guide_text, today)
    (guide_dir / "index.html").write_text(guide_text, encoding="utf-8")

    # ── 퀴즈 정답 모음 (/answers/) — 진행 중 퀴즈·OX·초성 이벤트 중 note에 '정답'이 있는 공고 (기존대로 마감 임박순) ──
    #    2027-01-01: quiz.json에서 교차 확인된 오늘의 앱테크 퀴즈 정답(verified=true)을 '바로가기' 섹션·#quizlist·FAQ로 함께 싣는다.
    answers_items = deadline_first_order([(ev, dl) for ev, dl in ongoing if is_quiz_answer_event(ev)])
    quiz_data, quiz_answer_items = load_quiz_answer_items(root)
    answers_dir = root / ANSWERS_PATH.strip("/")
    answers_dir.mkdir(parents=True, exist_ok=True)
    answers_text = hub_cta.inject_alert_sheet(build_answers_html(answers_items, stats, today, quiz_data, quiz_answer_items))
    validate_answers_html(answers_text, len(answers_items), today)
    (answers_dir / "index.html").write_text(answers_text, encoding="utf-8")

    # ── 무로그인 이벤트 TOP 10 (/hot/) — 기본 [최신 등록](ev-NNNN 내림차순) + [마감 임박] 두 정적 10건 · 캡슐 토글로 즉시 전환 ──
    hot_newest = hot_newest_items(ongoing)
    hot_deadline = hot_deadline_items(ongoing)
    hot_dir = root / HOT_PATH.strip("/")
    hot_dir.mkdir(parents=True, exist_ok=True)
    hot_text = hub_cta.inject_alert_sheet(build_hot_html(hot_newest, stats, today, hot_deadline))
    validate_hot_html(hot_text, len(hot_newest), today)
    (hot_dir / "index.html").write_text(hot_text, encoding="utf-8")

    # ── 마감 캘린더 (/calendar/) — deadline >= today 진행 중 이벤트를 마감일 날짜별로 묶은 정적 캘린더(+ /calendar.ics 구독) ──
    # /calendar/ 은 항상 마감일·마감 시각·id 순(고정 이벤트 pinned 가 같은 날 순서를 바꾸지 않도록)
    calendar_order = sorted(ongoing, key=lambda pair: (pair[1], str(pair[0].get("id"))))
    calendar_groups = calendar_day_groups(calendar_order, today)
    calendar_pages = calendar_paginate_groups(calendar_groups, LIST_PAGE_SIZE)
    calendar_total_pages = len(calendar_pages)
    calendar_day_pages = calendar_day_start_page(calendar_pages)
    calendar_page_dir = root / CALENDAR_PAGE_PATH.strip("/")
    calendar_page_dir.mkdir(parents=True, exist_ok=True)
    cal_paged_dir = calendar_page_dir / "page"
    if cal_paged_dir.exists():
        shutil.rmtree(cal_paged_dir)
    calendar_bytes_before = 0
    calendar_bytes_after = 0
    for pageno, cal_sections in enumerate(calendar_pages, 1):
        cal_out_dir = calendar_page_dir if pageno == 1 else cal_paged_dir / str(pageno)
        cal_out_dir.mkdir(parents=True, exist_ok=True)
        cal_page_items = [pair for sec in cal_sections for pair in sec["items"]]
        calendar_page_text = hub_cta.inject_alert_sheet(build_calendar_page_html(cal_sections, calendar_order, stats, today, pageno=pageno, total_pages=calendar_total_pages, day_page_map=calendar_day_pages, page_items=cal_page_items))
        validate_calendar_page_html(calendar_page_text, len(cal_page_items), len(cal_sections), today, pageno=pageno, total_pages=calendar_total_pages)
        cal_bytes_before = len(calendar_page_text.encode("utf-8"))
        calendar_page_text = minify_html_whitespace(calendar_page_text)
        validate_calendar_page_html(calendar_page_text, len(cal_page_items), len(cal_sections), today, pageno=pageno, total_pages=calendar_total_pages)
        cal_bytes_after = len(calendar_page_text.encode("utf-8"))
        if pageno == 1:
            calendar_bytes_before, calendar_bytes_after = cal_bytes_before, cal_bytes_after
        (cal_out_dir / "index.html").write_text(calendar_page_text, encoding="utf-8")

    # ── /about/ · /contact/ · /terms/ 정적 정보 페이지 (애드센스 심사용 운영 주체·문의·약관) ──
    for info_slug in ("about", "contact", "terms"):
        info_dir = root / info_slug
        info_dir.mkdir(parents=True, exist_ok=True)
        info_text = hub_cta.inject_alert_sheet(build_info_page(info_slug, today))
        validate_info_page(info_text, info_slug)
        (info_dir / "index.html").write_text(info_text, encoding="utf-8")

    # ── RSS 2.0 피드 (/rss.xml) — 진행 중 이벤트 마감 임박순 상위 50건 + 오늘의 퀴즈 정답 모음(/answers/) + 6개 콘텐츠 허브 ──
    rss_text, rss_items = build_rss_xml(ongoing, answers_items, now, today, updated, content_hubs)
    validate_rss_xml(rss_text, rss_items, tuple(SITE + hub["path"] for hub, _ in content_hubs))
    (root / "rss.xml").write_text(rss_text, encoding="utf-8")

    # ── 마감 캘린더 (/calendar.ics) — deadline >= today 인 공개 이벤트(종일 VEVENT, RFC 5545) ──
    calendar_pairs = []
    for ev in events:
        d = event_deadline_date(ev)
        if d is None or d < today:
            continue
        dl = parse_deadline(ev)
        if dl is None:
            continue
        calendar_pairs.append((ev, dl))
    calendar_pairs.sort(key=lambda pair: (pair[1], str(pair[0].get("id"))))
    calendar_text, calendar_events = build_calendar_ics(calendar_pairs, now)
    validate_calendar_ics(calendar_text, calendar_events, today)
    (root / "calendar.ics").write_text(calendar_text, encoding="utf-8")

    # ── 개별 이벤트 상세 페이지 (/e/{id}/) — 전체 이벤트(진행 중 + 마감) ──
    #  진행 중·마감 30일 이내: index, follow / 마감 30일 초과: noindex, follow (페이지는 모두 유지)
    #  sitemap.xml에는 진행 중(/e/{id}/)만 수록 — 마감된 상세는 2027-01-02부터 제외
    all_pairs = ongoing + expired
    valid_ids = {str(ev.get("id")) for ev, _ in all_pairs}
    e_root = root / "e"
    e_root.mkdir(parents=True, exist_ok=True)
    # events.json에서 빠진 이벤트의 예전 상세 폴더 정리(스테일 페이지 방지)
    for child in e_root.iterdir():
        if child.is_dir() and child.name not in valid_ids:
            shutil.rmtree(child)
    detail_indexable = 0
    detail_noindex = 0
    detail_other_counts = Counter()
    for ev, dl in all_pairs:
        ongoing_flag = dl >= now
        indexable = is_detail_indexable(ev, dl, now, today)
        detail_dir = e_root / str(ev["id"])
        detail_dir.mkdir(parents=True, exist_ok=True)
        detail_text = hub_cta.inject_alert_sheet(build_event_detail_html(ev, dl, now, today, indexable))
        validate_detail_html(detail_text, ev, indexable, ongoing_flag, today)
        (detail_dir / "index.html").write_text(detail_text, encoding="utf-8")
        detail_other_counts[hub_cta.other_hub_for("ev", str(ev["id"]))] += 1
        if indexable:
            detail_indexable += 1
        else:
            detail_noindex += 1
    # 정적 3번째 카드(다른 허브 1곳)가 8개 허브에 골고루 퍼졌는지(한 곳도 비지 않았는지) 확인
    missing_other_hub = [key for key in hub_cta.OTHER_HUB_CATS if detail_other_counts.get(key, 0) == 0]
    if missing_other_hub:
        raise SystemExit(f"[검증 실패] 상세 하단 믹스의 '다른 허브 1곳'이 한 번도 안 걸린 허브가 있습니다: {missing_other_hub} / {dict(detail_other_counts)}")
    # 카드 제목 링크(/e/{id}/)가 가리키는 상세 페이지가 실제로 있는지 확인(아이디 누락 = 404 방지)
    missing_detail = [
        str(ev.get("id")) for ev, _ in all_pairs
        if not (e_root / str(ev.get("id")) / "index.html").is_file()
    ]
    if missing_detail:
        raise SystemExit(f"[검증 실패] /e/{{id}}/ 상세 페이지가 없는 이벤트가 있습니다: {missing_detail[:5]}")

    # ── 마감 아카이브 (/ended/) — 최근 30일 안에 마감된 이벤트만 노출 ──
    ended_visible = sorted(
        [(ev, dl) for ev, dl in expired if is_archive_visible(ev, today)],
        key=lambda pair: (pair[1], str(pair[0].get("id"))),
        reverse=True,
    )
    ended_over30 = [(ev, dl) for ev, dl in expired if not is_archive_visible(ev, today)]
    ended_dir = root / ARCHIVE_PATH.strip("/")
    ended_dir.mkdir(parents=True, exist_ok=True)
    ended_text = hub_cta.inject_alert_sheet(build_ended_html(ended_visible, len(ended_over30), stats, today))
    validate_ended_html(ended_text, len(ended_visible))
    ended_bytes_before = len(ended_text.encode("utf-8"))
    ended_text = minify_html_whitespace(ended_text)
    validate_ended_html(ended_text, len(ended_visible))
    ended_bytes_after = len(ended_text.encode("utf-8"))
    (ended_dir / "index.html").write_text(ended_text, encoding="utf-8")

    # ── sitemap.xml — 모든 HTML 페이지를 쓴 뒤 마지막에 생성한다.
    #    본문 지문(sha256)이 바뀐 페이지만 lastmod를 오늘로 올리고, 나머지는 캐시의 이전 날짜를 유지한다.
    sitemap_entries_raw = sitemap_entries(today, events, now)
    sitemap_resolved, sitemap_lastmod_stats = apply_sitemap_lastmod_cache(root, sitemap_entries_raw, today)
    sitemap_text = build_sitemap_xml(today, events, now, entries=sitemap_resolved)
    validate_sitemap_xml(sitemap_text, today, events, now)
    (root / "sitemap.xml").write_text(sitemap_text, encoding="utf-8")
    sitemap_count = len(sitemap_entries_raw)

    # 광고·스폰서 격리 불변식: 스폰서 이벤트 id가 공개 산출물에 새어 들어가지 않았는지 최종 검증
    sponsored_ids = {
        str(ev.get("id"))
        for ev in (data.get("sponsors") or [])
        if isinstance(ev, dict) and ev.get("id")
    }
    assert_no_sponsored_leak(
        sponsored_ids,
        {
            "sitemap.xml": sitemap_text,
            "rss.xml": rss_text,
            "llms-full.txt": llms_full,
            "llms.txt": llms_text,
            "calendar.ics": calendar_text,
            ACTIVE_FEED_NAME: light_feeds["active_text"],
            NO_LOGIN_FEED_NAME: light_feeds["no_login_text"],
        },
    )

    print(f"[build_seo] 기준 시각 {fmt_kst(now)} KST · 날짜 {today.isoformat()} ({WEEKDAYS[today.weekday()]})")
    print(
        f"  events.json: 구조화 필드(type·minutes·steps) 보강 {enriched_count}건 · "
        f"압축 {events_json_before:,} → {events_json_after:,} bytes"
    )
    print(f"  index.html: 공백 축소 압축 {index_bytes_before:,} → {index_bytes_after:,} bytes (script·style·JSON-LD 원문 보존)")
    print(
        f"  events.json: 전체 {stats['total']}건 · 진행 중 {stats['active']}건 · 오늘 마감 {stats['today_close']}건 · "
        f"3일 내 마감 {stats['soon']}건 · 당첨 50명+ {stats['highwin']}건 · 최근 7일 마감 {stats['closed7']}건"
    )
    print(
        "  카테고리: "
        + " · ".join(f"{CATEGORY_NAME[c]} {stats['cats'].get(c, 0)}" for c in CATEGORY_ORDER)
        + " / 참여 방식: "
        + " · ".join(f"{k} {v}" for k, v in stats["hows"].most_common())
    )
    print(f"  index.html: SSR 이벤트 카드 {len(ssr_cards)}건(상한 {MAIN_SSR_CARD_LIMIT} · 진행 중 {len(ongoing)}건) · 인피드 파트너 카드 0장 · ItemList {min(args.top, len(ongoing))}건 · dateModified {today.isoformat()}")
    print(f"  llms-full.txt: 진행 중 {len(ongoing)}건 전체 ({len(llms_full.encode('utf-8')):,} bytes)")
    print(
        f"  GEO 경량 피드: /{ACTIVE_FEED_NAME} {light_feeds['active_count']}건 {light_feeds['active_bytes']:,} bytes "
        f"(events.json 대비 -{light_active_save:.0f}%) · /{NO_LOGIN_FEED_NAME} {light_feeds['no_login_count']}건 "
        f"{light_feeds['no_login_bytes']:,} bytes (-{light_nologin_save:.0f}%) · events.json {events_json_after:,} bytes 그대로 유지"
    )
    print("  카테고리 페이지: " + " · ".join(landing_lines))
    print("  가이드 페이지: /guide/ (질문형 H2 4개 · FAQ 3문항 · Article+BreadcrumbList+FAQPage JSON-LD)")
    print(f"  퀴즈 정답 모음: /answers/ 이벤트 정답 {len(answers_items)}건 + 앱테크 퀴즈 정답 {len(quiz_answer_items)}건(quiz.json 교차 확인 · '{QUIZ_ANSWERS_HEADING}' 섹션 · CollectionPage+BreadcrumbList+ItemList+FAQPage JSON-LD)")
    print(f"  무로그인 이벤트 TOP 10: /hot/ 최신 등록 {len(hot_newest)}건(기본) · 마감 임박 {len(hot_deadline)}건 (정적 HTML 내장 · 캡슐 토글 전환 · /api/hot 없음 · CollectionPage+BreadcrumbList+ItemList+FAQPage JSON-LD)")
    print(f"  마감 캘린더: /calendar/ 진행 중 {len(ongoing)}건 · 날짜 {len(calendar_groups)}일 묶음 · {calendar_total_pages}페이지 (+ /calendar.ics 구독 버튼 · CollectionPage+BreadcrumbList+ItemList JSON-LD · 공백 축소 {calendar_bytes_before:,} → {calendar_bytes_after:,} bytes, 1페이지 기준)")
    print(f"  이벤트 상세: /e/{{id}}/ {len(all_pairs)}건 (정상 색인 {detail_indexable}건 · 마감 30일 초과 noindex {detail_noindex}건)")
    detail_hub_names = {"quiz": "오늘의 퀴즈 정답", "deal": "오늘의 특가·1+1", "food": "오늘의 맛집", "cafe": "오늘의 카페·빵집", "issue": "실시간 이슈", "trend": "실시간 검색어", "saju": "오늘의 사주·궁합", "lotto": "사주로 보는 내 로또번호"}
    print("  상세 하단 믹스 '다른 허브 1곳'(정적 3번째 카드): " + " · ".join(f"{detail_hub_names.get(k, k)} {detail_other_counts.get(k, 0)}" for k in hub_cta.OTHER_HUB_CATS))
    print(f"  마감 아카이브: /ended/ 최근 30일 {len(ended_visible)}건 (30일 초과 목록 제외 {len(ended_over30)}건 · 공백 축소 {ended_bytes_before:,} → {ended_bytes_after:,} bytes)")
    print("  정보 페이지: /about/ · /contact/ · /terms/ (소개·문의·이용약관 · sitemap 포함)")
    print(f"  llms.txt · robots.txt · sitemap.xml ({sitemap_count}개 URL) 갱신 완료")
    print(
        "  sitemap lastmod 캐시: "
        f"유지 {sitemap_lastmod_stats['kept']} · 변경→오늘 {sitemap_lastmod_stats['changed']} · "
        f"첫 시드(기존 날짜 보존) {sitemap_lastmod_stats['seeded']} · 파일 없음 {sitemap_lastmod_stats['missing']}"
    )
    print(
        f"  RSS 피드: /rss.xml item {rss_items}개 "
        f"(진행 중 이벤트 마감 임박순 {min(len(ongoing), RSS_ITEM_LIMIT)}건 + 퀴즈 정답 모음 1건 + 콘텐츠 허브 {len(content_hubs)}건)"
    )
    print(f"  마감 캘린더: /calendar.ics VEVENT {calendar_events}건 (deadline >= {today.isoformat()}, 종일 일정 · RFC 5545)")
    if META_DESC_SEEN:
        max_label, max_dec, max_esc = max(META_DESC_SEEN, key=lambda x: (x[1], x[2]))
        print(
            f"  meta description: {len(META_DESC_SEEN)}개 페이지 검증 통과 "
            f"(일반 ≤{MAX_META_DESC_CHARS}자 · /e/ 상세 ≤{DETAIL_META_DESC_MAX_CHARS}자 · 최댓값 {max_dec}자: {max_label} · 이스케이프 포함 최댓값 {max(max_esc for _, _, max_esc in META_DESC_SEEN)}자)"
        )

    if args.ping:
        ping_script = root / "ping_indexnow.py"
        print(f"  IndexNow 핑 실행: {ping_script.name}")
        rc = subprocess.call([sys.executable, str(ping_script), "--root", str(root)])
        if rc != 0:
            print("  [경고] IndexNow 핑이 실패했습니다. 배포 반영을 확인한 뒤 ping_indexnow.py를 다시 실행하세요.")
        return rc

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
