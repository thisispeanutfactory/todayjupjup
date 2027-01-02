#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick — /faq/ 자주 묻는 질문 모음 정적 페이지 빌더 (2026-12-28).

허브 페이지의 푸터 'FAQ' 링크가 가리키는 페이지. 각 허브 빌더
(build_cafe/food/issue/trend/quiz/deal.py)의 FAQPage JSON-LD 문항·답변 함수와
사주(/saju/)·로또(/lotto/)의 화면 FAQ를 그대로 모아 허브별로 보여 준다.
(허브 페이지의 FAQPage JSON-LD는 각 허브 페이지에 그대로 남아 있다.)

사용 예:
  python3 today-jupjup/build_faq.py
  python3 today-jupjup/build_faq.py --check
"""

from __future__ import annotations

import argparse
import html
import json
import re
from datetime import date
from pathlib import Path

import build_cafe
import build_deal
import build_food
import build_issue
import build_quiz
import build_trend
import hub_cta

ROOT = Path(__file__).resolve().parent
SITE = "https://peanutpick.com"
FAQ_PATH = "/faq/"
FAQ_URL = SITE + FAQ_PATH
FAQ_DIR = ROOT / "faq"
ORG_ID = SITE + "/#organization"
SITE_ID = SITE + "/#website"
RSS_URL = SITE + "/rss.xml"

PAGE_TITLE = "FAQ·응모 방법·당첨 확인 자주 묻는 질문 | 피넛Pick"
META_DESC = "피넛Pick FAQ — 자주 묻는 질문으로 응모 방법·당첨 확인·갱신 주기·선정 기준을 안내합니다. 카페·맛집·이슈·실검·퀴즈·특가·사주·로또 허브의 이용 방법을 모았습니다."
MAX_TITLE = 40
# 2027-01-02: /faq/ meta description 95~115자로 강화
MIN_META_DESC = 95
MAX_META_DESC = 115

# 사주·로또는 별도 빌더가 없는 정적 페이지 — 화면 FAQ(이용안내 안)와 같은 문장
SAJU_FAQ = [
    ("태어난 시간을 모르면 어떻게 하나요?", "시간을 모르면 시주를 빼고 연주·월주·일주와 오행으로 계산합니다."),
    ("음력 생일도 입력할 수 있나요?", "네. 양력/음력 선택과 윤달을 반영해 양력으로 바꾼 뒤 만세력으로 계산합니다."),
    ("입력한 정보는 저장되나요?", "아니요. 모든 계산은 브라우저 안에서만 이루어지며 서버로 전송·저장되지 않습니다."),
]
LOTTO_FAQ = [
    ("같은 날 같은 입력이면 번호가 같은가요?", "네. 같은 날(한국 시간) 같은 입력으로 다시 뽑으면 같은 조합이 나오고, '다른 조합 뽑기'를 누르면 새 조합이 나옵니다."),
    ("로또 당첨을 보장하나요?", "아니요. 참고용 번호이며 당첨을 보장하지 않습니다."),
]

FAQ_CSS = """
  :root {
    --ground: #F7F6F3; --card: #FFFFFF; --line: #E9E9E7; --text: #37352F; --text-2: #5F5E5B; --quiet: #787774;
    --accent: #8A5325; --accent-deep: #8A5325; --accent-soft: #FAEBDD; --accent-ink: #8A5325; --radius-card: 18px;
  }
  *, *::before, *::after { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  html, body { margin: 0; padding: 0; }
  body { background: var(--ground); color: var(--text); font-family: Pretendard, "Pretendard Variable", system-ui, -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif; font-size: 15px; line-height: 1.5; word-break: keep-all; overflow-wrap: break-word; -webkit-font-smoothing: antialiased; }
  h1, h2, h3, p, ul { margin: 0; }
  .wrap { width: 100%; max-width: 720px; margin: 0 auto; padding: max(12px, env(safe-area-inset-top)) 16px calc(30px + env(safe-area-inset-bottom)); display: flex; flex-direction: column; gap: 14px; }
  @media (min-width: 760px) { .wrap { padding: 26px 24px calc(40px + env(safe-area-inset-bottom)); gap: 18px; } }
  .top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .brand { display: inline-flex; line-height: 0; text-decoration: none; }
  .brand img { display: block; height: 20px; width: auto; }
  .top-note { font-size: 12px; font-weight: 700; color: var(--quiet); white-space: nowrap; }
  .hero { padding: 8px 2px 2px; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 6px; }
  .hero h1 { font-size: 27px; font-weight: 900; letter-spacing: -0.03em; line-height: 1.22; }
  @media (min-width: 760px) { .hero h1 { font-size: 32px; } }
  .hero p { font-size: 13.5px; color: var(--quiet); line-height: 1.6; }
  .jump { display: flex; flex-wrap: wrap; justify-content: center; gap: 6px; }
  .jump a { display: inline-flex; align-items: center; min-height: 30px; padding: 0 10px; border: 1px solid var(--line); border-radius: 999px; background: var(--card); font-size: 12px; font-weight: 700; line-height: 1; color: var(--text-2); text-decoration: none; }
  .jump a:hover { color: var(--accent-ink); border-color: var(--accent); background: var(--accent-soft); }
  .faq-sec { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); padding: 16px 16px 14px; display: flex; flex-direction: column; gap: 10px; }
  .faq-sec h2 { font-size: 16px; font-weight: 900; letter-spacing: -0.02em; line-height: 1.35; }
  .faq-sec h2 a { color: inherit; text-decoration: none; }
  .faq-sec h2 a:hover { text-decoration: underline; text-underline-offset: 3px; }
  .faq-sec h2 .go { color: var(--accent-deep); font-size: 12.5px; font-weight: 800; margin-left: 4px; }
  .qa + .qa { border-top: 1px solid var(--line); padding-top: 10px; }
  .qa h3 { font-size: 13.5px; font-weight: 800; line-height: 1.5; color: var(--text); }
  .qa p { margin-top: 4px; font-size: 13px; line-height: 1.65; color: var(--quiet); }
  .foot { display: flex; flex-direction: column; gap: 4px; padding: 8px 2px 0; text-align: center; font-size: 12.5px; line-height: 1.55; color: var(--quiet); }
  .foot-brand { margin: 0; line-height: 0; }
  .foot-logo { height: 20px; width: auto; display: block; margin: 0 auto 2px; opacity: .82; }
  .foot a { color: inherit; text-decoration: underline; text-underline-offset: 2px; }
"""

FOOTER_HTML = (
    '<footer class="foot">\n'
    '  <p class="foot-brand"><img src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" class="foot-logo" width="395" height="80"></p>\n'
    '  <p class="foot-links"><a href="/about/">소개</a> · <a href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener">광고·협업</a> · <a href="/terms/">이용약관</a> · '
    '<a href="/privacy">개인정보처리방침</a> · <a href="/faq/">FAQ</a></p>\n'
    '</footer>'
)


def esc(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def collect_sections() -> list[dict]:
    """허브별 FAQ 문항·답변 — 각 허브 빌더의 FAQPage JSON-LD 함수를 그대로 쓴다."""
    cafe = json.loads((ROOT / "cafe.json").read_text(encoding="utf-8"))
    food = json.loads((ROOT / "food.json").read_text(encoding="utf-8"))
    issue = json.loads((ROOT / "issue.json").read_text(encoding="utf-8"))
    trend = json.loads((ROOT / "trend.json").read_text(encoding="utf-8"))
    quiz = json.loads((ROOT / "quiz.json").read_text(encoding="utf-8"))
    deal = json.loads((ROOT / "deal.json").read_text(encoding="utf-8"))
    return [
        {"slug": "cafe", "path": "/cafe/", "name": "오늘의 카페·빵집 TOP 10", "items": build_cafe.cafe_faq_items(cafe)},
        {"slug": "food", "path": "/food/", "name": "오늘의 맛집 TOP 10", "items": build_food.food_faq_items(food)},
        {"slug": "issue", "path": "/issue/", "name": "실시간 이슈 TOP 10", "items": build_issue.issue_faq_items(issue)},
        {"slug": "trend", "path": "/trend/", "name": "실시간 검색어 TOP 10", "items": build_trend.trend_faq_items(trend)},
        {"slug": "quiz", "path": "/quiz/", "name": "오늘의 퀴즈 정답 TOP 10", "items": build_quiz.quiz_faq_items(quiz)},
        {"slug": "deal", "path": "/deal/", "name": "오늘의 특가·1+1 TOP 10", "items": build_deal.deal_faq_items(deal)},
        {"slug": "saju", "path": "/saju/", "name": "오늘의 사주·궁합", "items": SAJU_FAQ},
        {"slug": "lotto", "path": "/lotto/", "name": "사주로 보는 내 로또번호", "items": LOTTO_FAQ},
    ]


def build_faq_page(sections: list[dict], today: date) -> str:
    iso = today.isoformat()
    all_qa = []
    for sec in sections:
        for q, a in sec["items"]:
            all_qa.append((q, a))
    jsonld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "CollectionPage",
                "@id": FAQ_URL + "#webpage",
                "url": FAQ_URL,
                "name": PAGE_TITLE,
                "description": META_DESC,
                "inLanguage": "ko-KR",
                "dateModified": iso,
                "isPartOf": {"@id": SITE_ID},
                "breadcrumb": {"@id": FAQ_URL + "#breadcrumb"},
                "publisher": {"@id": ORG_ID},
                "author": {"@id": ORG_ID},
            },
            {
                "@type": "BreadcrumbList",
                "@id": FAQ_URL + "#breadcrumb",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
                    {"@type": "ListItem", "position": 2, "name": "자주 묻는 질문 (FAQ)", "item": FAQ_URL},
                ],
            },
            {
                "@type": "FAQPage",
                "@id": FAQ_URL + "#faq",
                "name": "피넛Pick 자주 묻는 질문",
                "mainEntity": [
                    {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
                    for q, a in all_qa
                ],
            },
            {
                "@type": "Organization",
                "@id": ORG_ID,
                "name": "Peanut Studio",
                "url": SITE + "/",
                "email": "peanut.minho@gmail.com",
                "logo": {"@type": "ImageObject", "url": SITE + "/icon-512.png?v=4", "width": 512, "height": 512},
            },
        ],
    }
    jsonld_text = json.dumps(jsonld, ensure_ascii=False, indent=1).replace("<", "\\u003c")

    jump = "".join(f'<a href="{esc(s["path"])}">{esc(s["name"].replace(" TOP 10", ""))}</a>' for s in sections)
    blocks = []
    for sec in sections:
        qa_html = "\n".join(
            f'    <div class="qa">\n      <h3>{esc(q)}</h3>\n      <p>{esc(a)}</p>\n    </div>' for q, a in sec["items"]
        )
        blocks.append(
            f'  <section class="faq-sec" id="{esc(sec["slug"])}">\n'
            f'    <h2><a href="{esc(sec["path"])}">{esc(sec["name"])}<span class="go"> →</span></a></h2>\n'
            f'{qa_html}\n'
            f'  </section>'
        )
    blocks_html = "\n".join(blocks)

    return hub_cta.inject_alert_sheet(f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>{esc(PAGE_TITLE)}</title>
<meta name="description" content="{esc(META_DESC)}">
<meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large">
<meta name="application-name" content="피넛Pick">
<link rel="canonical" href="{FAQ_URL}">
<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="피넛Pick">
<meta property="og:title" content="{esc(PAGE_TITLE)}">
<meta property="og:description" content="{esc(META_DESC)}">
<meta property="og:url" content="{FAQ_URL}">
<meta property="og:locale" content="ko_KR">
<meta property="og:image" content="{SITE}/og-image.png?v=9">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="피넛Pick · 자주 묻는 질문">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(PAGE_TITLE)}">
<meta name="twitter:description" content="{esc(META_DESC)}">
<meta name="twitter:image" content="{SITE}/og-image.png?v=9">
<meta name="theme-color" content="#F7F6F3">
<link rel="icon" href="/favicon.ico?v=4" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png?v=4">
<link rel="icon" type="image/png" sizes="48x48" href="/favicon-48x48.png?v=4">
<link rel="icon" type="image/png" sizes="96x96" href="/favicon-96x96.png?v=4">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png?v=4">
<link rel="icon" type="image/png" sizes="512x512" href="/icon-512.png?v=4">
<link rel="apple-touch-icon" href="/apple-touch-icon.png?v=4" sizes="180x180">
<link rel="manifest" href="/manifest.webmanifest?v=4">
<style>{FAQ_CSS}{hub_cta.MIX_CSS}</style>
<script type="application/ld+json">
{jsonld_text}
</script>
</head>
<body>
<main class="wrap">
<header class="top">
  <a class="brand" href="/" aria-label="피넛Pick 홈으로"><img src="/assets/peanut-pick-logo-h.png" alt="피넛Pick" width="493" height="112"></a>
  <span class="top-note">{iso} 기준</span>
</header>
<section class="hero">
  <h1>자주 묻는 질문 (FAQ)</h1>
  <p>피넛Pick 콘텐츠 허브의 선정 기준, 갱신 주기, 이용 방법을 허브별로 모았습니다.</p>
</section>
<nav class="jump" aria-label="허브별 FAQ 바로가기">{jump}</nav>
{blocks_html}
{hub_cta.mix_html("faq")}
{FOOTER_HTML}
</main>
{hub_cta.mix_script("faq")}
</body>
</html>
""")


def validate_faq_page(text: str, sections: list[dict], today: date) -> None:
    hub_cta.assert_alert_sheet(text, "/faq/")
    for sec in sections:
        if f'id="{sec["slug"]}"' not in text:
            raise SystemExit(f"[검증 실패] /faq/: {sec['slug']} 섹션이 없습니다.")
        for q, a in sec["items"]:
            if f"<h3>{esc(q)}</h3>" not in text or f"<p>{esc(a)}</p>" not in text:
                raise SystemExit(f"[검증 실패] /faq/: 문항이 빠졌습니다: {q!r}")
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
    if not m:
        raise SystemExit("[검증 실패] /faq/: JSON-LD가 없습니다.")
    graph = json.loads(m.group(1)).get("@graph") or []
    types = [n.get("@type") for n in graph]
    if types.count("FAQPage") != 1:
        raise SystemExit("[검증 실패] /faq/: JSON-LD FAQPage가 정확히 1개여야 합니다.")
    faq = next(n for n in graph if n.get("@type") == "FAQPage")
    total = sum(len(s["items"]) for s in sections)
    if len(faq.get("mainEntity") or []) != total:
        raise SystemExit(f"[검증 실패] /faq/: FAQPage 문항 수({len(faq.get('mainEntity') or [])})가 {total}가 아닙니다.")
    faq_base = hub_cta.strip_alert_sheet(text)
    if faq_base.count('<script type="application/ld+json">') != 1 or faq_base.count("<script") != 2:
        raise SystemExit("[검증 실패] /faq/: 스크립트가 JSON-LD 1개 + 하단 믹스 랜덤 풀 1개가 아닙니다.")
    # 하단 믹스 꼬리물기 3장(B안) — ?ref=faq · 무로그인 100% · 옛 .cta 잔존 0건
    hub_cta.assert_mix(text, "faq", "/faq/", list_page=True)
    if "  .mix {" not in text or "  .mix-row {" not in text:
        raise SystemExit("[검증 실패] /faq/: 하단 믹스 카드 스타일(.mix/.mix-row)이 없습니다.")
    if 'href="/faq/"' not in text:
        raise SystemExit("[검증 실패] /faq/: 푸터 FAQ 링크가 없습니다.")
    for banned in ("privacy.html",):
        if banned in text:
            raise SystemExit(f"[검증 실패] /faq/: 금지 문구 {banned}")
    if len(PAGE_TITLE) > MAX_TITLE or not (MIN_META_DESC <= len(META_DESC) <= MAX_META_DESC):
        raise SystemExit(
            f"[검증 실패] /faq/: 제목({len(PAGE_TITLE)}자)/설명({len(META_DESC)}자) 길이 기준 위반"
        )
    if not PAGE_TITLE.endswith(" | 피넛Pick"):
        raise SystemExit(f"[검증 실패] /faq/: 제목에 ' | 피넛Pick' 접미사가 없습니다: {PAGE_TITLE!r}")
    m_title = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    if not m_title or html.unescape(m_title.group(1)) != PAGE_TITLE:
        raise SystemExit(f"[검증 실패] /faq/: <title>이 PAGE_TITLE과 다릅니다: {html.unescape(m_title.group(1)) if m_title else ''!r}")
    for kw in ("피넛Pick FAQ", "응모 방법", "당첨 확인", "자주 묻는 질문"):
        if kw not in META_DESC:
            raise SystemExit(f"[검증 실패] /faq/: meta description에 '{kw}'가 빠졌습니다: {META_DESC!r}")
    for prop, pat in (
        ("og:description", r'<meta property="og:description" content="([^"]*)">'),
        ("twitter:description", r'<meta name="twitter:description" content="([^"]*)">'),
    ):
        mm = re.search(pat, text)
        if not mm or html.unescape(mm.group(1)) != META_DESC:
            raise SystemExit(f"[검증 실패] /faq/: {prop}이 meta description과 다릅니다.")


def build() -> str:
    today = date.today()
    sections = collect_sections()
    text = build_faq_page(sections, today)
    validate_faq_page(text, sections, today)
    return text


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick — /faq/ 자주 묻는 질문 모음 빌드")
    ap.add_argument("--check", action="store_true", help="파일을 쓰지 않고 검증만 한다")
    args = ap.parse_args()
    text = build()
    if args.check:
        print("[build_faq] 검증 통과")
        return 0
    FAQ_DIR.mkdir(parents=True, exist_ok=True)
    (FAQ_DIR / "index.html").write_text(text, encoding="utf-8")
    print(f"[build_faq] 생성 완료: faq/index.html ({len(text)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
