#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick — 「오늘의 퀴즈 정답 TOP 10」 정적 페이지 빌드 스크립트

`quiz.json`(당일 확인된 한국 앱테크 퀴즈 정답 10건)을 읽어 아래 정적 SSR HTML을 생성합니다.
JavaScript 없이도 검색엔진·AI 봇이 전체 내용을 읽을 수 있고, 정답 복사 버튼만 가벼운 JS로 동작합니다.

  - quiz/index.html          : 목록 페이지 (앱·퀴즈명 · 문제 핵심 요약 · 정답 칩 + 1클릭 복사 버튼)
  - quiz/{slug}/index.html   : 퀴즈별 상세 페이지 10개 (문제 요약 · 정답 크게 + 복사 · 확인 날짜 · 외부 링크 0건)
  - og-quiz.png              : 목록·상세 공용 OG 이미지 (1200x630, 메인 og-image.png DNA)
  - quiz_archive.json        : hub_archive.py 90일 아카이브 (지난 회차 상세 페이지 1줄 안내 바 자동 삽입)

사용 예:
  python3 today-jupjup/build_quiz.py
  python3 today-jupjup/build_quiz.py --check   # 생성 없이 검증만
"""

from __future__ import annotations

import argparse
import html
import json
import re
from datetime import date
from pathlib import Path

import hub_archive
import hub_cta

ROOT = Path(__file__).resolve().parent
SITE = "https://peanutpick.com"
QUIZ_PATH = "/quiz/"
QUIZ_URL = SITE + QUIZ_PATH
QUIZ_JSON = ROOT / "quiz.json"
QUIZ_DIR = ROOT / "quiz"
OG_IMAGE_BASE = SITE + "/og/quiz.png"
OG_IMAGE_ALT = "오늘의 퀴즈 정답 TOP 10 · 앱테크 퀴즈 정답 10선 1클릭 복사"
# 메인 index.html의 Organization/WebSite와 같은 @id
ORG_ID = SITE + "/#organization"
SITE_ID = SITE + "/#website"
RSS_URL = SITE + "/rss.xml"
RSS_LINK_TAG = f'<link rel="alternate" type="application/rss+xml" title="피넛Pick" href="{RSS_URL}">'
MAX_TITLE = 40
MAX_META_DESC = 80
# 2027-01-02 승인: 핵심 허브 /quiz/ 목록 meta description만 95~115자로 강화(상세 페이지는 ≤80자 유지)
LIST_META_DESC_MIN = 95
LIST_META_DESC_MAX = 115
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
WEEKDAYS_KO = ("월", "화", "수", "목", "금", "토", "일")

# hub_archive.py는 그대로 재사용한다. 지난 회차 안내 바 문구용 허브 이름만 런타임에 등록.
hub_archive.HUB_LABELS.setdefault("quiz", "오늘의 퀴즈 정답")

REQUIRED_ITEM_KEYS = (
    "rank", "slug", "app", "quiz", "subject", "detail_title", "round", "question",
    "question_detail", "answer", "answer_note", "hint", "checked_at", "how_to",
    "og_sub", "memo", "verified", "sources",
)

SPRITE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true" style="position:absolute;width:0;height:0;overflow:hidden">
  <symbol id="glyph-copy" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="2.5"/><path d="M15 9V6.5A2.5 2.5 0 0 0 12.5 4h-6A2.5 2.5 0 0 0 4 6.5v6A2.5 2.5 0 0 0 6.5 15H9"/></g></symbol>
</svg>"""

QUIZ_CSS = """
  :root {
    --ground: #F6EDE3; --card: #FFFFFF; --line: #EBDED0; --text: #18181B; --text-2: #4B443D; --quiet: #75695E; --faint: #9A9086;
    --accent: #EA7842; --accent-deep: #D9642C; --accent-key: #E05A2B; --accent-soft: #FCE9DC; --accent-ink: #A64A17;
    --radius-card: 18px;
  }
  *, *::before, *::after { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  html, body { margin: 0; padding: 0; }
  body { background: var(--ground); color: var(--text); font-family: Pretendard, "Pretendard Variable", system-ui, -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif; font-size: 15px; line-height: 1.5; word-break: keep-all; overflow-wrap: break-word; -webkit-font-smoothing: antialiased; -webkit-tap-highlight-color: transparent; }
  h1, h2, h3, p, ol, ul, dl, dt, dd { margin: 0; }
  a { color: inherit; }
  .glyph { width: 15px; height: 15px; flex: none; }
  .wrap { width: 100%; max-width: 720px; margin: 0 auto; padding: max(14px, env(safe-area-inset-top)) 16px calc(30px + env(safe-area-inset-bottom)); display: flex; flex-direction: column; gap: 14px; }
  @media (min-width: 760px) { .wrap { padding: 24px 24px calc(40px + env(safe-area-inset-bottom)); gap: 18px; } }

  .top { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 2px 2px 0; }
  .brand { display: inline-flex; line-height: 0; text-decoration: none; }
  .brand img { display: block; height: 20px; width: auto; }
  .top-note { font-size: 12px; font-weight: 700; color: var(--quiet); white-space: nowrap; }
  .back { display: inline-flex; align-items: center; min-height: 30px; color: var(--accent-key); font-size: 12.5px; font-weight: 800; letter-spacing: -0.01em; text-decoration: none; white-space: nowrap; }
  .back:hover { text-decoration: underline; text-underline-offset: 3px; }

  .hero { padding: 10px 4px 2px; text-align: center; display: flex; flex-direction: column; gap: 5px; }
  .hero h1 { font-size: 25px; font-weight: 800; letter-spacing: -0.025em; line-height: 1.25; }
  .hero p { font-size: 13px; color: var(--quiet); line-height: 1.5; }
  .hero p.hero-more { margin-top: 2px; font-size: 12.5px; }
  .hero p.hero-more a { color: var(--accent-ink); font-weight: 700; text-decoration: underline; text-underline-offset: 2px; }
  @media (min-width: 760px) { .hero h1 { font-size: 28px; } }

  .list { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 10px; }
  .qcard { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); padding: 13px 14px 12px; display: flex; flex-direction: column; gap: 7px; }
  .q-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; min-height: 22px; }
  .q-rank { display: grid; place-items: center; width: 22px; height: 22px; border-radius: 7px; background: var(--accent-soft); color: var(--accent-ink); font-size: 11.5px; font-weight: 800; line-height: 1; font-variant-numeric: tabular-nums; }
  .q-rank.is-top { background: var(--accent); color: #18181B; }
  .q-app { font-size: 13px; font-weight: 800; letter-spacing: -0.01em; color: var(--text); }
  .q-quiz { font-size: 12px; font-weight: 600; color: var(--quiet); }
  .q-time { margin-left: auto; font-size: 11.5px; font-weight: 600; color: var(--faint); white-space: nowrap; }
  .q-title { font-size: 16.5px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.35; }
  .q-title a { text-decoration: none; }
  .q-title a:hover { text-decoration: underline; text-underline-offset: 3px; }
  .q-title a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  .q-q { font-size: 13.5px; line-height: 1.55; color: var(--text-2); }
  .q-foot { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 1px; }
  .ans-chip { display: inline-flex; align-items: center; gap: 6px; min-height: 34px; padding: 0 12px; border: 1px solid #F6CDB3; border-radius: 12px; background: var(--accent-soft); color: var(--accent-ink); font-size: 12px; font-weight: 700; line-height: 1.2; }
  .ans-chip-val { font-size: 15.5px; font-weight: 800; letter-spacing: -0.01em; color: #8A3A10; word-break: break-all; }
  .copy-btn { display: inline-flex; align-items: center; justify-content: center; gap: 4px; min-height: 34px; padding: 0 12px; border: 1px solid var(--accent-key); border-radius: 12px; background: var(--accent-key); color: #FFFFFF; font: inherit; font-size: 12.5px; font-weight: 800; line-height: 1; white-space: nowrap; cursor: pointer; -webkit-tap-highlight-color: transparent; transition: transform 120ms ease-out, background-color 160ms ease, border-color 160ms ease; }
  .copy-btn:hover { background: #C94C1F; border-color: #C94C1F; }
  .copy-btn:active { transform: scale(.97); }
  .copy-btn:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }
  .copy-btn.is-copied { background: #1F7A4D; border-color: #1F7A4D; }
  .more { margin-left: auto; font-size: 12.5px; font-weight: 700; color: var(--quiet); text-decoration: none; white-space: nowrap; }
  .more:hover { color: var(--accent-ink); }

  .card { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-card); }
  .info { padding: 0; overflow: hidden; }
  .info summary { list-style: none; cursor: pointer; padding: 11px 16px; display: flex; align-items: center; justify-content: center; gap: 6px; font-size: 12px; font-weight: 700; color: var(--quiet); user-select: none; -webkit-tap-highlight-color: transparent; }
  .info summary::-webkit-details-marker { display: none; }
  .info summary::after { content: "▾"; font-size: 10px; color: var(--faint); transition: transform .18s ease; }
  .info[open] summary::after { transform: rotate(180deg); }
  .info-body { padding: 12px 18px 16px; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 10px; }
  .info-body p { font-size: 13px; line-height: 1.65; color: var(--quiet); }
  .faq { display: flex; flex-direction: column; gap: 4px; }
  .faq h3 { font-size: 13px; font-weight: 800; color: var(--text); line-height: 1.5; margin-top: 6px; }
  .faq h3:first-child { margin-top: 0; }

  .cta-link { display: flex; align-items: center; justify-content: center; min-height: 50px; border-radius: 14px; background: var(--card); border: 1px solid var(--line); font-size: 14px; font-weight: 800; text-decoration: none; }
  .cta-link:hover { text-decoration: underline; text-underline-offset: 3px; }

  /* 5탭 상단 내비게이션 (이벤트 · 이슈 · 실검 · 맛집 · 카페) — 다른 허브와 같은 부품 */
  .cross { display: flex; align-items: center; justify-content: center; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; gap: 4px; margin: 0 0 2px; padding: 0; }
  .cross::-webkit-scrollbar { display: none; }
  .cross a { display: inline-flex; align-items: center; justify-content: center; min-height: 30px; padding: 0 10px; border: 1px solid var(--line); border-radius: 999px; background: var(--card); font-size: 12px; font-weight: 700; line-height: 1; color: var(--text-2); text-decoration: none; white-space: nowrap; flex-shrink: 0; transition: border-color .15s, color .15s, background .15s; }
  .cross a:hover { color: var(--accent-ink); border-color: var(--accent); background: var(--accent-soft); }
  .cross a:active { transform: scale(.97); background: var(--accent-soft); }
  .cross a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

  /* 하단 믹스 카드 CSS는 hub_cta.MIX_CSS를 함께 삽입한다 */

  /* 상세 페이지 */
  .detail { display: flex; flex-direction: column; gap: 12px; }
  .d-head { display: flex; flex-direction: column; gap: 6px; padding: 8px 4px 2px; text-align: center; }
  .d-kicker { font-size: 12px; font-weight: 700; color: var(--quiet); line-height: 1.4; }
  .d-title { font-size: 23px; font-weight: 800; letter-spacing: -0.025em; line-height: 1.28; text-wrap: balance; }
  @media (min-width: 760px) { .d-title { font-size: 27px; } }
  .answer-card { background: var(--card); border: 1px solid var(--line); border-radius: 22px; padding: 22px 18px 18px; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 7px; }
  .answer-label { font-size: 12px; font-weight: 800; color: var(--quiet); letter-spacing: 0.02em; }
  .answer-big { font-size: 38px; font-weight: 900; letter-spacing: -0.03em; line-height: 1.15; color: var(--accent-key); word-break: break-all; }
  @media (min-width: 760px) { .answer-big { font-size: 44px; } }
  .answer-note { font-size: 12.5px; color: var(--quiet); line-height: 1.5; }
  .answer-date { margin-top: 2px; font-size: 11.5px; font-weight: 600; color: var(--faint); }
  .copy-btn.big { min-height: 46px; padding: 0 22px; border-radius: 999px; font-size: 14px; margin-top: 6px; }
  .copy-btn.big .glyph { width: 16px; height: 16px; }
  .q-block { padding: 16px 18px 15px; display: flex; flex-direction: column; gap: 8px; }
  .card-title { font-size: 13px; font-weight: 800; color: var(--quiet); letter-spacing: 0.01em; }
  .q-text { font-size: 14px; line-height: 1.7; color: var(--text); }
  .q-hint { font-size: 12.5px; font-weight: 700; color: var(--accent-ink); background: var(--accent-soft); border-radius: 10px; padding: 7px 10px; line-height: 1.5; }
  .facts { display: flex; flex-direction: column; }
  .fact { padding: 10px 0; display: flex; flex-direction: column; gap: 3px; }
  .fact:first-child { padding-top: 2px; }
  .fact + .fact { border-top: 1px solid var(--line); }
  .fact dt { font-size: 12px; font-weight: 800; color: var(--quiet); }
  .fact dd { font-size: 13.5px; line-height: 1.65; color: var(--text); }

  .foot { display: flex; flex-direction: column; gap: 4px; padding: 8px 2px 0; text-align: center; font-size: 12.5px; line-height: 1.55; color: var(--quiet); }
  .foot-brand { margin: 0; line-height: 0; }
  .foot-logo { height: 20px; width: auto; display: block; margin: 0 auto 2px; opacity: .82; }
  .foot-links { text-align: center; line-height: 1.5; }
  .foot-links a { color: var(--quiet); text-decoration: underline; text-underline-offset: 2px; }
  @media (max-width: 340px) { .foot-links { font-size: 11.5px; } }
  @media (prefers-reduced-motion: reduce) { .copy-btn, .info summary::after { transition: none; } }
"""

def cta_html() -> str:
    """허브 하단 '지금 같이 많이 보는 것' 믹스 카드 3장(정적 기본값) — 로드 시 mix_script가 무작위로 바꾼다."""
    return hub_cta.mix_html("quiz")


FOOTER_HTML = """<footer class="foot">
  <p class="foot-brand"><img src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" class="foot-logo" width="395" height="80"></p>
  <p class="foot-links"><a href="/about/">소개</a> · <a href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener">광고·협업</a> · <a href="/terms/">이용약관</a> · <a href="/privacy">개인정보처리방침</a> · <a href="/faq/">FAQ</a></p>
</footer>"""
LEGAL_LINKS_HTML = '<p class="foot-links"><a href="/about/">소개</a> · <a href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener">광고·협업</a> · <a href="/terms/">이용약관</a> · <a href="/privacy">개인정보처리방침</a> · <a href="/faq/">FAQ</a></p>'
FOOT_BRAND_HTML = '<p class="foot-brand"><img src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" class="foot-logo" width="395" height="80"></p>'

COPY_SCRIPT = r"""<script>
(function () {
  function fallbackCopy(text) {
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      ta.setSelectionRange(0, text.length);
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch (e) { return false; }
  }
  function copyText(text, done) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () {
        if (fallbackCopy(text)) done();
      });
    } else if (fallbackCopy(text)) {
      done();
    }
  }
  var btns = document.querySelectorAll('[data-copy]');
  for (var i = 0; i < btns.length; i++) {
    (function (btn) {
      var label = btn.querySelector('.copy-label');
      var orig = label ? label.textContent : '';
      var timer = null;
      btn.addEventListener('click', function () {
        var val = btn.getAttribute('data-copy') || '';
        copyText(val, function () {
          btn.classList.add('is-copied');
          if (label) label.textContent = '복사됨!';
          if (timer) clearTimeout(timer);
          timer = setTimeout(function () {
            btn.classList.remove('is-copied');
            if (label) label.textContent = orig;
            timer = null;
          }, 1600);
        });
      });
    })(btns[i]);
  }
})();
</script>"""


# ───────────────────────── 공통: DAU 익명 카운터(전체 + 채널별) + 브라우저 JS 페이지뷰(pvBy) ──
# deal·food·cafe 빌더와 같은 스크립트를 채널 값만 'quiz'로 바꿔 넣는다.
# (functions/_middleware.js의 DAU_CHANNEL_KEYS·DWELL_CH_KEYS·PV_CH_KEYS에 'quiz' 허용.)
DAU_CHANNEL = "quiz"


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


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def fmt_date(iso: str) -> str:
    """'2026-12-27' → '2026.12.27'."""
    try:
        y, m, d = str(iso).split("-")
        return f"{y}.{m}.{d}"
    except ValueError:
        return str(iso)


def md_short(iso: str) -> str:
    """'2026-12-27' → '12.27'."""
    try:
        _y, m, d = str(iso).split("-")
        return f"{m}.{d}"
    except ValueError:
        return str(iso)


def weekday_ko(iso: str) -> str:
    return WEEKDAYS_KO[date.fromisoformat(str(iso)).weekday()]


def og_image_url(data: dict) -> str:
    return f"{OG_IMAGE_BASE}?v=9"


def list_meta_description(data: dict) -> str:
    basis = fmt_date(data["updated_at"])
    # 2026-12-29 지시(GSC 실측: '쏠퀴즈 정답' 24시간 1위 노출·0클릭): '신한 쏠퀴즈 정답·오늘의퀴즈·캐시워크 돈버는퀴즈'를 맨 앞에 배치
    # 2026-12-28 지시: 캐시워크 돈버는퀴즈·토스 행운퀴즈·신한 쏠퀴즈·카카오페이 퀴즈타임·비트버니 퀴즈·오퀴즈 정답 키워드 보강
    # 2027-01-02 승인: 95~115자로 강화 — 매일 업데이트·공식 원문 교차 검증 문구 포함
    candidates = [
        "오늘의 신한 쏠퀴즈·오늘의퀴즈·캐시워크 돈버는퀴즈·비트버니·토스·KB Pay·오퀴즈 정답을 복사해 바로 입력하세요. 매일 업데이트되는 퀴즈 정답을 공식 원문으로 교차 검증합니다.",
        f"{basis} 신한 쏠퀴즈 정답·오늘의퀴즈·캐시워크 돈버는퀴즈·비트버니·토스·KB Pay·오퀴즈 정답을 복사해 바로 입력하세요. 매일 업데이트되는 퀴즈 정답을 공식 원문으로 교차 검증합니다.",
    ]
    for text in candidates:
        n = len(esc(text))
        if LIST_META_DESC_MIN <= n <= LIST_META_DESC_MAX and text.endswith("."):
            return text
    raise SystemExit(
        f"[검증 실패] 목록 페이지 meta description을 {LIST_META_DESC_MIN}~{LIST_META_DESC_MAX}자로 만들지 못했습니다."
    )


def detail_meta_description(data: dict, it: dict) -> str:
    basis = fmt_date(data["updated_at"])
    d = date.fromisoformat(data["updated_at"])
    md = f"{d.month}월 {d.day}일"
    candidates = [
        f"{it['app']} {it['subject']} 정답은 {it['answer']}입니다. {md} 확인, 복사해서 바로 입력하세요.",
        f"{it['app']} {it['quiz']} 정답은 {it['answer']}입니다. {md} 확인한 정답을 복사해 바로 입력하세요.",
        f"{it['app']} {it['quiz']} 정답 {it['answer']}. {basis} 확인.",
    ]
    for text in candidates:
        text = re.sub(r"\s+", " ", text).strip()
        if len(esc(text)) <= MAX_META_DESC and text.endswith(".") and "…" not in text:
            return text
    raise SystemExit(f"[검증 실패] {it['slug']}: 상세 meta description을 80자 이하로 만들지 못했습니다.")


def quiz_faq_items(data: dict) -> list[tuple[str, str]]:
    """목록 페이지 FAQPage JSON-LD·이용안내용 3문항 — quiz.json 실데이터 기반."""
    items = data["items"]
    basis = fmt_date(data["updated_at"])
    top3 = ", ".join(f"{it['rank']}위 {it['app']} {it['answer']}" for it in items[:3])
    return [
        (
            "오늘 신한 쏠퀴즈 정답은 언제 업데이트되나요?",
            "피넛Pick은 매일 오전·오후 두 차례 신한 쏠퀴즈·캐시워크 돈버는퀴즈·비트버니·토스·KB Pay·오퀴즈 정답을 새로 확인해 "
            "이 목록에 올립니다. 같은 날짜·같은 회차의 정답이 공개된 정리 2곳 이상에서 일치한 것만 싣고, 추측이나 전날 정답은 "
            f"올리지 않으며, 이 목록은 {basis} 기준입니다.",
        ),
        (
            "오늘의 퀴즈 정답은 어디서 바로 보나요?",
            "이 페이지 목록의 각 퀴즈 카드에서 정답 칩을 보거나 '복사' 버튼을 눌러 정답을 복사한 뒤 해당 앱에 붙여넣으면 됩니다. "
            "문제 요약과 참여 방법은 카드의 '자세히'에서 열리는 퀴즈별 상세 페이지에서 확인할 수 있습니다.",
        ),
        (
            "오늘 1~3위 퀴즈 정답은 무엇인가요?",
            f"이번 목록 1~3위는 {top3}입니다. 문제 요약과 참여 방법은 각 상세 페이지에서 확인할 수 있습니다.",
        ),
    ]


# 5개 콘텐츠 허브 상단 5탭(이벤트=/hot/ · 이슈 · 실검 · 맛집 · 카페) — 다른 허브와 같은 부품
CROSS_LINKS = (
    ("events", "/hot/", "이벤트"),
    ("issue", "/issue/", "이슈"),
    ("trend", "/trend/", "실검"),
    ("food", "/food/", "맛집"),
    ("cafe", "/cafe/", "카페"),
)


def cross_links_html() -> str:
    return (
        '<nav class="cross" aria-label="오늘의 콘텐츠">'
        + "".join(f'<a href="{href}">{label}</a>' for _slug, href, label in CROSS_LINKS)
        + "</nav>"
    )


def assert_cross_links(text: str, label: str) -> None:
    m = re.search(r'<nav class="cross"[^>]*>(.*?)</nav>', text, re.S)
    if not m:
        raise SystemExit(f"[검증 실패] {label}: 상단 5탭(.cross)이 없습니다.")
    found = set(re.findall(r'href="(/(?:[a-z]+/)?)"', m.group(1)))
    expected = {href for _, href, _ in CROSS_LINKS}
    if found != expected:
        raise SystemExit(f"[검증 실패] {label}: 상단 5탭 링크가 5개 섹션이 아닙니다: {sorted(found)}")
    if 'aria-current="page"' in m.group(1):
        raise SystemExit(f"[검증 실패] {label}: 목록에 없는 탭에 aria-current가 붙어 있습니다.")
    if text.find('<nav class="cross"') > text.find('<section class="mix"'):
        raise SystemExit(f"[검증 실패] {label}: 상단 5탭이 하단 믹스 카드보다 아래에 있습니다.")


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
    """AI 답변 엔진이 그대로 인용하기 좋은 한 문단 요약 — 기준일·1~3위·확인 원칙."""
    items = data["items"]
    basis = fmt_date(data["updated_at"])
    top3 = ", ".join(f"{it['rank']}위 {it['app']} '{it['answer']}'" for it in items[:3])
    return (
        f"{basis} 기준 오늘의 퀴즈 정답 TOP 10은 {top3}입니다. "
        "신한 쏠퀴즈·캐시워크 돈버는퀴즈·비트버니·토스·KB Pay·오퀴즈 정답처럼 같은 날짜·같은 회차의 정답이 "
        "공개된 정리 2곳 이상에서 일치한 정답만 골라 매일 새로 갱신합니다."
    )


def jsonld_script(data: dict) -> str:
    body = json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")
    return f'<script type="application/ld+json">\n{body}\n</script>'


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
<style>{QUIZ_CSS}{hub_cta.AEO_QA_CSS}{hub_cta.MIX_CSS}</style>
{jsonld}
</head>"""


def list_row_html(it: dict) -> str:
    top = " is-top" if int(it["rank"]) <= 3 else ""
    slug = esc(it["slug"])
    return (
        f'  <li><article class="qcard">'
        f'<div class="q-head"><span class="q-rank{top}">{esc(it["rank"])}</span>'
        f'<span class="q-app">{esc(it["app"])}</span><span class="q-quiz">{esc(it["quiz"])}</span>'
        f'<span class="q-time">{esc(it["round"])}</span></div>'
        f'<h2 class="q-title"><a href="/quiz/{slug}/">{esc(it["subject"])}</a></h2>'
        f'<p class="q-q">{esc(it["question"])}</p>'
        '<div class="q-foot">'
        f'<span class="ans-chip"><span class="ans-chip-label">정답</span><strong class="ans-chip-val">{esc(it["answer"])}</strong></span>'
        f'<button class="copy-btn" type="button" data-copy="{esc(it["answer"])}" aria-label="{esc(it["app"])} {esc(it["quiz"])} 정답 {esc(it["answer"])} 복사">'
        '<svg class="glyph" aria-hidden="true"><use href="#glyph-copy"></use></svg><span class="copy-label">복사</span></button>'
        f'<a class="more" href="/quiz/{slug}/" aria-label="{esc(it["subject"])} 자세히 보기">자세히 ›</a>'
        '</div></article></li>'
    )


def list_seo_title(data: dict) -> str:
    """목록 <title> — 40자 이내 + ` | 피넛Pick` 접미사(2026-12-29 통일).

    GSC 실측 24시간 1위 노출 키워드 `쏠퀴즈 정답`(71회 · 0클릭)을 앞에 두고
    `오늘의 퀴즈`·`캐시워크`·`토스`·`KB Pay` 검색어를 함께 노출한다(37자).
    """
    return "쏠퀴즈 정답·오늘의 퀴즈·캐시워크·토스·KB Pay | 피넛Pick"


def list_hero(data: dict) -> tuple[str, str]:
    """목록 상단 h1·한 줄 요약 — 검색 의도(오늘의 퀴즈 정답·신한 쏠퀴즈·캐시워크 돈버는퀴즈·비트버니·토스·KB Pay)에 직격."""
    base = str(data.get("headline") or data.get("title") or "오늘의 퀴즈 정답").strip()
    h1 = base if "TOP 10" in base else f"{base} TOP 10"
    subtitle = "신한 쏠퀴즈·캐시워크 돈버는퀴즈·비트버니·토스·KB Pay·오퀴즈 정답을 매일 오전·오후 새로 갱신합니다."
    return h1, subtitle


def aeo_qa_items(data: dict) -> list[tuple[str, str]]:
    "/quiz/ 상단 AEO 2줄 Q&A 요약 — 실측 데이터(기준일·정답 수·1위 정답)만 사용."""
    items = data.get("items") or []
    basis = fmt_date(data["updated_at"])
    qas = [
        (
            "오늘의 퀴즈 정답은 몇 개인가요?",
            f"{basis} 기준 <strong>{len(items)}개</strong> 앱테크 퀴즈 정답 · 공개 정리 2곳 이상 교차 확인.",
        )
    ]
    if items:
        top = items[0]
        qas.append(
            (
                "1위 퀴즈 정답은 무엇인가요?",
                f"<strong>{esc(top.get('app'))} {esc(top.get('quiz'))}</strong> — {esc(top.get('answer'))}.",
            )
        )
    return qas


def build_list_page(data: dict) -> str:
    headline, subtitle = list_hero(data)
    title_text = data.get("title") or "오늘의 퀴즈 정답"
    basis = fmt_date(data["updated_at"])
    items = data["items"]
    page_title = list_seo_title(data)
    description = list_meta_description(data)
    faq = quiz_faq_items(data)
    summary = hub_summary(data)
    aeo_html = hub_cta.aeo_qa_html(aeo_qa_items(data))
    jsonld_obj = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "CollectionPage",
                "@id": QUIZ_URL + "#webpage",
                "url": QUIZ_URL,
                "name": f"{title_text} TOP 10 ({basis})",
                "description": summary,
                "inLanguage": "ko-KR",
                "dateModified": data["updated_at"],
                "isPartOf": {"@id": SITE_ID},
                "about": [
                    {"@type": "Thing", "name": "오늘의 퀴즈 정답"},
                    {"@type": "Thing", "name": "신한 쏠퀴즈 정답"},
                    {"@type": "Thing", "name": "캐시워크 돈버는퀴즈"},
                    {"@type": "Thing", "name": "KB Pay 퀴즈"},
                    {"@type": "Thing", "name": "앱테크 퀴즈 정답"},
                    {"@type": "Thing", "name": "퀴즈 정답 TOP 10"},
                ],
                "image": og_image_url(data),
                "mainEntity": {"@id": QUIZ_URL + "#itemlist"},
                "breadcrumb": {"@id": QUIZ_URL + "#breadcrumb"},
                "publisher": {"@id": ORG_ID},
                "author": {"@id": ORG_ID},
                "significantLink": [SITE + "/", SITE + "/quiz.json", SITE + "/llms.txt", QUIZ_URL + "#itemlist"],
            },
            {
                "@type": "BreadcrumbList",
                "@id": QUIZ_URL + "#breadcrumb",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
                    {"@type": "ListItem", "position": 2, "name": f"{title_text} TOP 10", "item": QUIZ_URL},
                ],
            },
            {
                "@type": "ItemList",
                "@id": QUIZ_URL + "#itemlist",
                "name": f"{title_text} TOP 10 ({basis})",
                "description": description,
                "url": QUIZ_URL,
                "image": og_image_url(data),
                "numberOfItems": len(items),
                "itemListOrder": "https://schema.org/ItemListOrderAscending",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": it["rank"],
                        "url": f"{QUIZ_URL}{it['slug']}/",
                        "name": f"{it['app']} {it['quiz']} — {it['subject']}",
                        "description": f"정답: {it['answer']}. {it['question']} ({basis} 확인)",
                    }
                    for it in items
                ],
            },
            {
                "@type": "FAQPage",
                "@id": QUIZ_URL + "#faq",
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
            site_org_node(),
        ],
    }
    rows = "\n".join(list_row_html(it) for it in items)
    dau_script = dau_track_script(DAU_CHANNEL)
    return hub_cta.inject_alert_sheet(f"""<!doctype html>
<html lang="ko">
{head_html(title=page_title, description=description, canonical=QUIZ_URL, og_type="website", jsonld=jsonld_script(jsonld_obj), og_image=og_image_url(data))}
<body>
{SPRITE_SVG}
<main class="wrap">
<header class="top">
  <a class="brand" href="/" aria-label="피넛Pick 홈으로"><img src="/assets/peanut-pick-logo-h.png" alt="피넛Pick" width="493" height="112"></a>
  <span class="top-note">{esc(basis)} 기준</span>
</header>
<section class="hero">
  <h1>{esc(headline)}</h1>
  <p>{esc(subtitle)}</p>
  <p class="hero-more">퀴즈 정답과 함께 <a href="/giftcard/">기프티콘 이벤트 모음</a>도 확인해 보세요.</p>
</section>
{aeo_html}
{cross_links_html()}
<ol class="list" aria-label="{esc(title_text)} TOP 10">
{rows}
</ol>
{cta_html()}
{FOOTER_HTML}
</main>
{COPY_SCRIPT}
{dau_script}
{hub_cta.mix_script("quiz")}
</body>
</html>
""")


def build_detail_page(data: dict, it: dict) -> str:
    title_text = data.get("title") or "오늘의 퀴즈 정답"
    basis = fmt_date(data["updated_at"])
    weekday = weekday_ko(data["updated_at"])
    page_url = f"{QUIZ_URL}{it['slug']}/"
    page_title = f"{it['detail_title']} ({md_short(data['updated_at'])})"
    description = detail_meta_description(data, it)
    jsonld_obj = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Article",
                "@id": page_url + "#article",
                "headline": it["detail_title"],
                "description": description,
                "url": page_url,
                "image": og_image_url(data),
                "datePublished": data["updated_at"],
                "dateModified": data["updated_at"],
                "articleSection": "오늘의 퀴즈 정답",
                "inLanguage": "ko-KR",
                "keywords": [it["app"], it["quiz"], "퀴즈 정답", "오늘의 퀴즈 정답"],
                "isPartOf": {"@id": QUIZ_URL + "#itemlist"},
                "about": [
                    {"@type": "Thing", "name": it["app"]},
                    {"@type": "Thing", "name": it["subject"]},
                ],
                "publisher": {"@id": ORG_ID},
                "author": {"@id": ORG_ID},
                "mainEntityOfPage": {"@type": "WebPage", "@id": page_url},
            },
            {
                "@type": "BreadcrumbList",
                "@id": page_url + "#breadcrumb",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "피넛Pick", "item": SITE + "/"},
                    {"@type": "ListItem", "position": 2, "name": f"{title_text} TOP 10", "item": QUIZ_URL},
                    {"@type": "ListItem", "position": 3, "name": it["detail_title"], "item": page_url},
                ],
            },
            site_org_node(),
        ],
    }
    dau_script = dau_track_script(DAU_CHANNEL)
    return hub_cta.inject_alert_sheet(f"""<!doctype html>
<html lang="ko">
{head_html(title=page_title, description=description, canonical=page_url, og_type="article", jsonld=jsonld_script(jsonld_obj), og_image=og_image_url(data))}
<body>
{SPRITE_SVG}
<main class="wrap">
<header class="top">
  <a class="back" href="/quiz/">← 오늘의 퀴즈 정답</a>
  <a class="brand" href="/" aria-label="피넛Pick 홈으로"><img src="/assets/peanut-pick-logo-h.png" alt="피넛Pick" width="493" height="112"></a>
</header>
{cross_links_html()}
<article class="detail">
  <header class="d-head">
    <p class="d-kicker">{esc(it["app"])} · {esc(it["quiz"])} · {esc(it["round"])}</p>
    <h1 class="d-title">{esc(it["detail_title"])}</h1>
  </header>
  <section class="answer-card" aria-label="오늘의 정답">
    <p class="answer-label">오늘의 정답</p>
    <p class="answer-big">{esc(it["answer"])}</p>
    <p class="answer-note">{esc(it["answer_note"])}</p>
    <button class="copy-btn big" type="button" data-copy="{esc(it["answer"])}" aria-label="정답 {esc(it["answer"])} 복사">
      <svg class="glyph" aria-hidden="true"><use href="#glyph-copy"></use></svg><span class="copy-label">정답 복사</span>
    </button>
    <p class="answer-date">{esc(basis)} ({esc(weekday)}) {esc(it["checked_at"])} 확인</p>
  </section>
  <section class="card q-block">
    <h2 class="card-title">문제 요약</h2>
    <p class="q-text">{esc(it["question_detail"])}</p>
    <p class="q-hint">힌트 · {esc(it["hint"])}</p>
  </section>
  <section class="card q-block">
    <h2 class="card-title">확인 정보</h2>
    <dl class="facts">
      <div class="fact"><dt>확인 날짜</dt><dd>{esc(basis)} ({esc(weekday)}) {esc(it["checked_at"])}</dd></div>
      <div class="fact"><dt>참여 방법</dt><dd>{esc(it["how_to"])}</dd></div>
      <div class="fact"><dt>유의사항</dt><dd>회차별 보상 예산이 소진되면 조기 마감될 수 있어요. 입력 전 앱 화면의 문제 문구를 한 번 더 확인해 주세요.</dd></div>
    </dl>
  </section>
  <a class="cta-link" href="/quiz/">← 오늘의 퀴즈 정답 전체 보기</a>
  {cta_html()}
</article>
{FOOTER_HTML}
</main>
{COPY_SCRIPT}
{dau_script}
{hub_cta.mix_script("quiz")}
</body>
</html>
""")


# ───────────────────────────── 검증 ─────────────────────────────

def meta_description_of(text: str) -> str:
    m = re.search(r'<meta name="description" content="([^"]*)">', text)
    if not m:
        raise SystemExit("[검증 실패] meta description이 없습니다.")
    return html.unescape(m.group(1))


def og_of(text: str, prop: str) -> str:
    m = re.search(rf'<meta (?:property|name)="{re.escape(prop)}" content="([^"]*)">', text)
    if not m:
        raise SystemExit(f"[검증 실패] {prop} 메타가 없습니다.")
    return html.unescape(m.group(1))


def title_of(text: str) -> str:
    m = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    if not m:
        raise SystemExit("[검증 실패] <title>이 없습니다.")
    return html.unescape(m.group(1))


def validate_item(it: dict, index: int) -> None:
    for key in REQUIRED_ITEM_KEYS:
        val = it.get(key)
        if key in ("rank", "verified", "sources"):
            continue
        if not str(val or "").strip():
            raise SystemExit(f"[검증 실패] quiz.json {index}번 항목에 '{key}'가 없습니다.")
    if not isinstance(it.get("rank"), int) or isinstance(it.get("rank"), bool):
        raise SystemExit(f"[검증 실패] quiz.json {index}번 항목의 rank가 정수가 아닙니다.")
    if it.get("verified") is not True:
        raise SystemExit(f"[검증 실패] quiz.json {index}번 항목의 verified가 true가 아닙니다.")
    if not SLUG_RE.match(it["slug"]):
        raise SystemExit(f"[검증 실패] slug 형식 오류: {it['slug']!r}")
    if not TIME_RE.match(str(it["checked_at"])):
        raise SystemExit(f"[검증 실패] {it['slug']}: checked_at 형식 오류: {it['checked_at']!r}")
    if len(str(it["answer"])) > 24:
        raise SystemExit(f"[검증 실패] {it['slug']}: answer가 너무 깁니다: {it['answer']!r}")
    if "…" in str(it["answer"]) or "|" in str(it["detail_title"]):
        raise SystemExit(f"[검증 실패] {it['slug']}: answer/detail_title에 금지 문자가 있습니다.")
    if len(str(it["og_sub"])) > 20:
        raise SystemExit(f"[검증 실패] {it['slug']}: og_sub는 20자 이하여야 합니다: {it['og_sub']!r}")
    if len(str(it["question"])) > 60:
        raise SystemExit(f"[검증 실패] {it['slug']}: question은 60자 이하여야 합니다.")
    sources = it.get("sources")
    if not isinstance(sources, list) or len(sources) < 2:
        raise SystemExit(f"[검증 실패] {it['slug']}: sources는 2곳 이상이어야 합니다(교차 확인 필수).")
    for s in sources:
        if not isinstance(s, dict) or not str(s.get("name") or "").strip() or not str(s.get("url") or "").startswith("https://"):
            raise SystemExit(f"[검증 실패] {it['slug']}: sources 항목 형식 오류: {s!r}")
    if "확인" not in str(it["memo"]) and "일치" not in str(it["memo"]) and "교차" not in str(it["memo"]):
        raise SystemExit(f"[검증 실패] {it['slug']}: memo에 확인 근거가 적혀 있지 않습니다.")


def validate_data(data: dict) -> None:
    for key in ("title", "headline", "subtitle", "updated_at", "collected_at", "note"):
        if not str(data.get(key) or "").strip():
            raise SystemExit(f"[검증 실패] quiz.json 최상위 '{key}'가 없습니다.")
    if not DATE_RE.match(str(data["updated_at"])):
        raise SystemExit(f"[검증 실패] updated_at 형식 오류: {data['updated_at']!r}")
    date.fromisoformat(data["updated_at"])
    if not str(data["collected_at"]).startswith(str(data["updated_at"])):
        raise SystemExit("[검증 실패] collected_at 날짜가 updated_at과 다릅니다.")
    items = data.get("items") or []
    if len(items) != 10:
        raise SystemExit(f"[검증 실패] items는 10개여야 하는데 {len(items)}개입니다.")
    for i, it in enumerate(items):
        validate_item(it, i + 1)
    ranks = [it["rank"] for it in items]
    if ranks != list(range(1, 11)):
        raise SystemExit(f"[검증 실패] rank는 1~10 순서여야 합니다: {ranks}")
    slugs = [it["slug"] for it in items]
    if len(set(slugs)) != len(slugs):
        raise SystemExit(f"[검증 실패] slug 중복: {slugs}")
    keys = [(it["app"], it["quiz"], it["subject"]) for it in items]
    if len(set(keys)) != len(keys):
        raise SystemExit("[검증 실패] app·quiz·subject 조합이 중복됩니다.")
    for it in items:
        final_title = f"{it['detail_title']} ({md_short(data['updated_at'])})"
        if len(final_title) > MAX_TITLE:
            raise SystemExit(f"[검증 실패] {it['slug']}: 상세 <title>이 {len(final_title)}자로 {MAX_TITLE}자를 넘습니다: {final_title}")
        if "| 피넛Pick" in final_title or "| 피넛pick" in final_title:
            raise SystemExit(f"[검증 실패] {it['slug']}: detail_title에 브랜드 접미사가 들어 있습니다.")


def _assert_title_common(text: str, expected_title: str, label: str, require_suffix: bool = False) -> None:
    title = title_of(text)
    if title != expected_title:
        raise SystemExit(f"[검증 실패] {label}: <title>이 예상과 다릅니다: {title!r} != {expected_title!r}")
    if len(title) > MAX_TITLE:
        raise SystemExit(f"[검증 실패] {label}: <title>이 {len(title)}자로 {MAX_TITLE}자를 넘습니다.")
    for prop in ("og:title", "twitter:title"):
        if og_of(text, prop) != title:
            raise SystemExit(f"[검증 실패] {label}: {prop}이 <title>과 다릅니다.")
    if require_suffix:
        if not title.endswith(" | 피넛Pick"):
            raise SystemExit(f"[검증 실패] {label}: <title>에 ' | 피넛Pick' 접미사가 없습니다: {title!r}")
        if "| 피넛pick" in title:
            raise SystemExit(f"[검증 실패] {label}: 구 표기 '| 피넛pick' 타이틀 접미사가 남아 있습니다: {title!r}")
        if title.count("| 피넛Pick") > 1:
            raise SystemExit(f"[검증 실패] {label}: '| 피넛Pick' 접미사가 두 번 붙었습니다: {title!r}")
    elif "| 피넛Pick" in title or "| 피넛pick" in title:
        raise SystemExit(f"[검증 실패] {label}: 타이틀에 브랜드 접미사가 붙어 있습니다.")


def _assert_meta_common(text: str, label: str, max_len: int = MAX_META_DESC) -> str:
    desc = meta_description_of(text)
    if len(desc) > max_len:
        raise SystemExit(f"[검증 실패] {label}: meta description이 {len(desc)}자로 {max_len}자를 넘습니다: {desc}")
    if "…" in desc:
        raise SystemExit(f"[검증 실패] {label}: meta description이 '…'로 잘렸습니다: {desc}")
    if not desc.endswith("."):
        raise SystemExit(f"[검증 실패] {label}: meta description이 완결된 문장이 아닙니다: {desc}")
    if og_of(text, "og:description") != desc or og_of(text, "twitter:description") != desc:
        raise SystemExit(f"[검증 실패] {label}: og/twitter description이 meta description과 다릅니다.")
    if og_of(text, "og:site_name") != "피넛Pick" or og_of(text, "og:locale") != "ko_KR":
        raise SystemExit(f"[검증 실패] {label}: og:site_name/og:locale 오류.")
    if og_of(text, "twitter:card") != "summary_large_image":
        raise SystemExit(f"[검증 실패] {label}: twitter:card 오류.")
    return desc


def _assert_shared(text: str, label: str, og_image: str) -> None:
    if '<meta name="color-scheme" content="light">' not in text:
        raise SystemExit(f"[검증 실패] {label}: color-scheme light 메타가 없습니다.")
    if "--ground: #F6EDE3" not in text:
        raise SystemExit(f"[검증 실패] {label}: 웜크림 배경(#F6EDE3)이 없습니다.")
    if "prefers-color-scheme: dark" in text:
        raise SystemExit(f"[검증 실패] {label}: 다크모드 규칙이 들어 있습니다.")
    if og_of(text, "og:image") != og_image or og_of(text, "twitter:image") != og_image:
        raise SystemExit(f"[검증 실패] {label}: og:image·twitter:image가 og-quiz.png 주소와 다릅니다.")
    if "| 피넛pick" in text:
        raise SystemExit(f"[검증 실패] {label}: 구 표기 '| 피넛pick' 타이틀 접미사가 들어 있습니다.")
    if FOOT_BRAND_HTML not in text or LEGAL_LINKS_HTML not in text or "협업문의" in text:
        raise SystemExit(f"[검증 실패] {label}: Peanut Studio 2줄 푸터가 없습니다.")
    if "privacy.html" in text:
        raise SystemExit(f"[검증 실패] {label}: 옛 privacy.html 링크가 남아 있습니다.")
    if "<dt>출처</dt>" in text:
        raise SystemExit(f"[검증 실패] {label}: <dt>출처</dt> 줄이 들어 있습니다.")
    if hub_archive.ARCHIVE_BANNER_ATTR in text:
        raise SystemExit(f"[검증 실패] {label}: 최신 10개 페이지에 지난 회차 안내 바가 들어 있습니다.")
    if '<main class="wrap">\n' not in text:
        raise SystemExit(f"[검증 실패] {label}: <main class=\"wrap\"> 마커가 없습니다.")
    if "<script src" in text:
        raise SystemExit(f"[검증 실패] {label}: 외부 스크립트가 있습니다.")
    if hub_cta.strip_alert_sheet(text).count("<script") != 4:
        raise SystemExit(f"[검증 실패] {label}: JSON-LD·정답 복사·DAU 비콘·배너 루프 스크립트 외의 JS가 없어야 합니다.")
    if "tj_dau_global_" not in text or f"var CH = '{DAU_CHANNEL}';" not in text or "sendDwell" not in text or "pv: 1" not in text:
        raise SystemExit(f"[검증 실패] {label}: DAU 스크립트(채널 {DAU_CHANNEL})가 없습니다.")
    # 피클 앱(미니앱) 역유입 필 버튼(공식 승인 링크 1개)과 푸터 '광고·협업'(Peanut Studio, 2027-01-01 b35e375)만 예외
    _ext_text = (
        hub_cta.strip_alert_sheet(text)
        .replace(hub_cta.app_cta_html(), "")
        .replace(
            '<a href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener">광고·협업</a>', ""
        )
    )
    if re.search(r'<a\b[^>]*href="https?://', _ext_text):
        raise SystemExit(f"[검증 실패] {label}: 외부로 나가는 클릭 링크가 있습니다.")
    for banned in ("쿠팡", "coupang", "partner-modal", "partnerModal"):
        if banned.lower() in text.lower():
            raise SystemExit(f"[검증 실패] {label}: 금지 요소({banned})가 들어 있습니다.")
    for navy in ("#0F172A", "#1E293B", "background:#0f172a", "background: #0f172a"):
        if navy.lower() in text.lower():
            raise SystemExit(f"[검증 실패] {label}: 어두운 네이비 박스({navy})가 들어 있습니다.")
    if RSS_LINK_TAG not in text:
        raise SystemExit(f"[검증 실패] {label}: RSS alternate 링크가 없습니다.")
    if 'id="glyph-copy"' not in text or 'data-copy="' not in text:
        raise SystemExit(f"[검증 실패] {label}: 정답 복사 버튼/아이콘이 없습니다.")
    if "navigator.clipboard" not in text:
        raise SystemExit(f"[검증 실패] {label}: 정답 복사 스크립트가 없습니다.")
    assert_cross_links(text, label)


def validate_list_html(text: str, data: dict) -> None:
    hub_cta.assert_alert_sheet(text, "/quiz/")
    hub_cta.assert_aeo_qa(text, "/quiz/", '<ol class="list"')
    basis = fmt_date(data["updated_at"])
    title_text = data.get("title") or "오늘의 퀴즈 정답"
    expected_title = list_seo_title(data)
    _assert_title_common(text, expected_title, "목록 페이지", require_suffix=True)
    desc = _assert_meta_common(text, "목록 페이지", max_len=LIST_META_DESC_MAX)
    if len(desc) < LIST_META_DESC_MIN:
        raise SystemExit(
            f"[검증 실패] 목록 페이지 meta description이 {len(desc)}자로 {LIST_META_DESC_MIN}자 미만입니다: {desc}"
        )
    # 2026-12-29: /quiz/ meta description 앞부분에 실제 검색어 배치(신한 쏠퀴즈·오늘의퀴즈·캐시워크 돈버는퀴즈·비트버니·토스·KB Pay·오퀴즈)
    for kw in ("신한 쏠퀴즈", "오늘의퀴즈", "캐시워크 돈버는퀴즈", "비트버니", "토스", "KB Pay", "오퀴즈 정답"):
        if kw not in desc:
            raise SystemExit(f"[검증 실패] 목록 페이지 meta description에 '{kw}'가 없습니다: {desc}")
    if not desc.startswith("오늘의 신한 쏠퀴즈·오늘의퀴즈·캐시워크 돈버는퀴즈"):
        raise SystemExit(f"[검증 실패] 목록 페이지 meta description 앞부분에 핵심 검색어가 전진 배치되지 않았습니다: {desc}")
    hero_h1, hero_sub = list_hero(data)
    for kw in ("신한 쏠퀴즈", "캐시워크 돈버는퀴즈", "비트버니", "토스", "KB Pay"):
        if kw not in hero_sub:
            raise SystemExit(f"[검증 실패] 목록 페이지 상단 한 줄 요약에 '{kw}'가 없습니다: {hero_sub}")
    if not title_of(text).startswith("쏠퀴즈 정답"):
        raise SystemExit(f"[검증 실패] 목록 페이지 <title>이 '쏠퀴즈 정답'으로 시작하지 않습니다: {title_of(text)!r}")
    if f'<link rel="canonical" href="{QUIZ_URL}">' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 canonical 오류.")
    _assert_shared(text, "목록 페이지", og_image_url(data))

    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
    if not m:
        raise SystemExit("[검증 실패] 목록 페이지 JSON-LD가 없습니다.")
    graph = json.loads(m.group(1)).get("@graph") or []
    types = [node.get("@type") for node in graph]
    for need in ("CollectionPage", "ItemList", "BreadcrumbList", "FAQPage", "Organization"):
        if types.count(need) != 1:
            raise SystemExit(f"[검증 실패] 목록 페이지 JSON-LD에 {need}가 정확히 1개여야 합니다: {types}")
    page_node = next(n for n in graph if n.get("@type") == "CollectionPage")
    if page_node.get("dateModified") != data["updated_at"]:
        raise SystemExit("[검증 실패] 목록 페이지 CollectionPage dateModified가 updated_at과 다릅니다.")
    if (page_node.get("publisher") or {}).get("@id") != ORG_ID or (page_node.get("author") or {}).get("@id") != ORG_ID:
        raise SystemExit("[검증 실패] 목록 페이지 CollectionPage publisher/author가 Organization을 가리키지 않습니다.")
    crumbs = next(n for n in graph if n.get("@type") == "BreadcrumbList")
    if len(crumbs.get("itemListElement") or []) != 2:
        raise SystemExit("[검증 실패] 목록 페이지 BreadcrumbList가 2단계가 아닙니다.")
    itemlist = next(n for n in graph if n.get("@type") == "ItemList")
    if itemlist.get("numberOfItems") != 10 or len(itemlist.get("itemListElement") or []) != 10:
        raise SystemExit("[검증 실패] 목록 페이지 ItemList가 10개가 아닙니다.")
    if itemlist.get("image") != og_image_url(data):
        raise SystemExit("[검증 실패] 목록 페이지 ItemList image가 og-quiz.png 주소와 다릅니다.")
    for it, el in zip(data["items"], itemlist.get("itemListElement") or []):
        if el.get("url") != f"{QUIZ_URL}{it['slug']}/" or el.get("position") != it["rank"]:
            raise SystemExit(f"[검증 실패] 목록 페이지 ItemList 항목 오류: {it['slug']}")
    faq_node = next(n for n in graph if n.get("@type") == "FAQPage")
    faq = quiz_faq_items(data)
    if len(faq_node.get("mainEntity") or []) != 3:
        raise SystemExit("[검증 실패] 목록 페이지 FAQPage 문항이 3개가 아닙니다.")
    if any((n.get("@id") != ORG_ID) for n in graph if n.get("@type") == "Organization"):
        raise SystemExit("[검증 실패] 목록 페이지 Organization @id 오류.")

    if '<a class="brand" href="/" aria-label="피넛Pick 홈으로"><img src="/assets/peanut-pick-logo-h.png" alt="피넛Pick"' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 상단 Peanut Pick 미니 로고가 없습니다.")
    if f'<span class="top-note">{esc(basis)} 기준</span>' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 기준일 문구가 없습니다.")
    if f'<h1>{esc(hero_h1)}</h1>' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 중앙 헤더 h1이 없습니다.")
    if f'<p>{esc(hero_sub)}</p>' not in text:
        raise SystemExit("[검증 실패] 목록 페이지 부제가 없습니다.")
    if '<a href="/giftcard/">기프티콘 이벤트 모음</a>' not in text:
        raise SystemExit("[검증 실패] 목록 페이지에 /giftcard/ 앵커('기프티콘 이벤트 모음')가 없습니다.")
    if text.count("<h1") != 1:
        raise SystemExit(f"[검증 실패] 목록 페이지 h1이 1개가 아닙니다: {text.count('<h1')}개")
    if text.count('<article class="qcard">') != 10 or text.count('class="ans-chip"') != 10:
        raise SystemExit("[검증 실패] 목록 페이지 카드/정답 칩이 10개가 아닙니다.")
    if text.count('data-copy="') != 10:
        raise SystemExit("[검증 실패] 목록 페이지 정답 복사 버튼이 10개가 아닙니다.")
    for it in data["items"]:
        slug = esc(it["slug"])
        if f'href="/quiz/{slug}/"' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지에 상세 링크가 없습니다: {it['slug']}")
        for needle, what in (
            (f'<span class="q-app">{esc(it["app"])}</span>', "앱명"),
            (f'<span class="q-quiz">{esc(it["quiz"])}</span>', "퀴즈명"),
            (f'<h2 class="q-title"><a href="/quiz/{slug}/">{esc(it["subject"])}</a></h2>', "문제 제목"),
            (f'<p class="q-q">{esc(it["question"])}</p>', "문제 요약"),
            (f'<strong class="ans-chip-val">{esc(it["answer"])}</strong>', "정답 칩"),
            (f'data-copy="{esc(it["answer"])}"', "복사 버튼"),
        ):
            if needle not in text:
                raise SystemExit(f"[검증 실패] 목록 페이지 {it['slug']} {what}가 없습니다.")
        if f'<span class="q-time">{esc(it["round"])}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지 {it['slug']} 회차 표시가 없습니다.")
        for s in it["sources"]:
            if s["url"] in text:
                raise SystemExit(f"[검증 실패] 목록 페이지에 출처 URL이 노출되어 있습니다: {it['slug']}")
    for rank in (1, 2, 3):
        if f'<span class="q-rank is-top">{rank}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지 {rank}위 강조 배지가 없습니다.")
    for rank in range(4, 11):
        if f'<span class="q-rank">{rank}</span>' not in text:
            raise SystemExit(f"[검증 실패] 목록 페이지 {rank}위 배지가 없습니다.")
    if '<details class="card info">' in text or "<summary>이용안내</summary>" in text or "이용안내" in text:
        raise SystemExit("[검증 실패] 목록 페이지에 이용안내 블록이 남아 있습니다(제거 대상).")
    hub_cta.assert_mix(text, "quiz", "목록 페이지", list_page=True)
    if 'class="faqbox"' in text or '<summary>자주 묻는 질문</summary>' in text:
        raise SystemExit("[검증 실패] 목록 페이지에 화면용 FAQ 박스가 남아 있습니다(푸터 FAQ 링크만).")
    if "무료 기프티콘 이벤트도 보러 가기" in text or 'class="cta-link" href="/"' in text:
        raise SystemExit("[검증 실패] 목록 페이지에 옛 CTA 문구가 남아 있습니다.")


def validate_detail_html(text: str, data: dict, it: dict) -> None:
    hub_cta.assert_alert_sheet(text, f"/quiz/{it.get('slug')}/")
    basis = fmt_date(data["updated_at"])
    weekday = weekday_ko(data["updated_at"])
    page_url = f"{QUIZ_URL}{it['slug']}/"
    expected_title = f"{it['detail_title']} ({md_short(data['updated_at'])})"
    _assert_title_common(text, expected_title, it["slug"])
    _assert_meta_common(text, it["slug"])
    if f'<link rel="canonical" href="{page_url}">' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: canonical 오류.")
    _assert_shared(text, it["slug"], og_image_url(data))

    if f'<a class="back" href="/quiz/">← 오늘의 퀴즈 정답</a>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 목록으로 가는 뒤로가기 링크가 없습니다.")
    if f'<p class="d-kicker">{esc(it["app"])} · {esc(it["quiz"])} · {esc(it["round"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 상세 kicker가 없습니다.")
    if f'<h1 class="d-title">{esc(it["detail_title"])}</h1>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 상세 h1이 detail_title과 다릅니다.")
    if f'<p class="answer-big">{esc(it["answer"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 큰 정답 표시가 없습니다.")
    if text.count('data-copy="') != 1 or f'data-copy="{esc(it["answer"])}"' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 정답 복사 버튼이 정확히 1개가 아닙니다.")
    if f'<p class="answer-note">{esc(it["answer_note"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 정답 입력 메모가 없습니다.")
    if f'<p class="q-text">{esc(it["question_detail"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 문제 원문 요약이 없습니다.")
    if f'<p class="q-hint">힌트 · {esc(it["hint"])}</p>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 힌트 줄이 없습니다.")
    check_line = f"{esc(basis)} ({esc(weekday)}) {esc(it['checked_at'])}"
    if f'<p class="answer-date">{check_line} 확인</p>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 확인 날짜(정답 카드)가 없습니다.")
    if f'<div class="fact"><dt>확인 날짜</dt><dd>{check_line}</dd></div>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 확인 날짜(확인 정보)가 없습니다.")
    if f'<div class="fact"><dt>참여 방법</dt><dd>{esc(it["how_to"])}</dd></div>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 참여 방법이 없습니다.")
    if "출처" in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 상세 페이지에 '출처' 문구가 들어 있습니다.")
    for s in it["sources"]:
        if s["url"] in text or esc(s["url"]) in text:
            raise SystemExit(f"[검증 실패] {it['slug']}: 상세 페이지에 출처 URL이 노출되어 있습니다.")
    if 'href="/quiz/">← 오늘의 퀴즈 정답 전체 보기</a>' not in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 하단 목록 링크가 없습니다.")
    hub_cta.assert_mix(text, "quiz", it["slug"])
    if "무료 기프티콘 이벤트도 보러 가기" in text:
        raise SystemExit(f"[검증 실패] {it['slug']}: 옛 CTA 문구가 남아 있습니다.")

    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
    if not m:
        raise SystemExit(f"[검증 실패] {it['slug']}: JSON-LD가 없습니다.")
    graph = json.loads(m.group(1)).get("@graph") or []
    types = [node.get("@type") for node in graph]
    if types.count("Article") != 1 or types.count("BreadcrumbList") != 1 or types.count("Organization") != 1:
        raise SystemExit(f"[검증 실패] {it['slug']}: 상세 JSON-LD 구성이 Article·BreadcrumbList·Organization이 아닙니다: {types}")
    art = next(n for n in graph if n.get("@type") == "Article")
    if art.get("headline") != it["detail_title"] or art.get("dateModified") != data["updated_at"]:
        raise SystemExit(f"[검증 실패] {it['slug']}: Article headline/dateModified가 다릅니다.")
    if (art.get("publisher") or {}).get("@id") != ORG_ID or (art.get("isPartOf") or {}).get("@id") != QUIZ_URL + "#itemlist":
        raise SystemExit(f"[검증 실패] {it['slug']}: Article publisher/isPartOf 연결 오류.")
    crumbs = next(n for n in graph if n.get("@type") == "BreadcrumbList").get("itemListElement") or []
    if len(crumbs) != 3 or crumbs[-1].get("item") != page_url or crumbs[1].get("item") != QUIZ_URL:
        raise SystemExit(f"[검증 실패] {it['slug']}: BreadcrumbList(3단계) 오류.")


def write_pages(data: dict) -> tuple[list[Path], dict]:
    """quiz/ 폴더를 새로 쓰되, 최신 10개에서 밀려난 상세 페이지는 90일 아카이브로 유지한다."""
    QUIZ_DIR.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    list_html = build_list_page(data)
    list_path = QUIZ_DIR / "index.html"
    list_path.write_text(list_html, encoding="utf-8")
    written.append(list_path)
    valid_slugs = []
    for it in data["items"]:
        slug = it["slug"]
        valid_slugs.append(slug)
        page_html = build_detail_page(data, it)
        out_dir = QUIZ_DIR / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "index.html"
        out_path.write_text(page_html, encoding="utf-8")
        written.append(out_path)
    archive_sync = hub_archive.sync_archive(ROOT, "quiz", QUIZ_DIR, valid_slugs, data["updated_at"])
    return written, archive_sync


def generate_og_quiz(data: dict) -> Path | None:
    """og-quiz.png — 메인·맛집·카페·이슈·실검과 같은 웜크림 #F6EDE3 공용 OG DNA."""
    try:
        from og_render import render_og
    except ImportError:
        return None
    top3 = data["items"][:3]
    palette = [("#FCEBE0", "#C2551F"), ("#E8ECFF", "#4353C6"), ("#E2F5EE", "#197C59")]
    cards = []
    for idx, it in enumerate(top3):
        bg, fg = palette[idx]
        name = it["answer"] if len(it["answer"]) <= 14 else it["answer"][:14] + "…"
        sub = it["og_sub"] if len(it["og_sub"]) <= 20 else it["og_sub"][:20] + "…"
        cards.append(dict(badge="정답", tag=it["app"], name=name, sub=sub, badge_bg=bg, badge_fg=fg))
    out = ROOT / "og-quiz.png"
    render_og(
        out,
        line1="매일 업데이트하는",
        line2="오늘의 퀴즈 정답 TOP 10",
        subs=["앱테크 퀴즈 정답 10선 · 1클릭 복사"],
        url="peanutpick.com/quiz",
        cards=cards,
    )
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick — 오늘의 퀴즈 정답 TOP 10 정적 페이지 빌드")
    ap.add_argument("--check", action="store_true", help="파일을 쓰지 않고 quiz.json·생성 HTML 검증만 한다")
    args = ap.parse_args()

    data = json.loads(QUIZ_JSON.read_text(encoding="utf-8"))
    validate_data(data)
    list_html = build_list_page(data)
    validate_list_html(list_html, data)
    for it in data["items"]:
        detail_html = build_detail_page(data, it)
        validate_detail_html(detail_html, data, it)

    if args.check:
        print(f"[build_quiz] 검증 통과: {len(data['items'])}개 항목 · 갱신일 {data['updated_at']}")
        return 0

    written, archive_sync = write_pages(data)
    og_path = generate_og_quiz(data)
    if og_path:
        written.append(og_path)
    print(f"[build_quiz] 생성 완료 {len(written)}개 파일 (갱신일 {data['updated_at']})")
    print(
        f"[build_quiz] 아카이브: 유지 {len(archive_sync['kept'])} · 만료 삭제 {len(archive_sync['removed'])} · "
        f"안내 바 {len(archive_sync['banners_added'])} · 전체 {archive_sync['total']}"
    )
    for p in written:
        print(f"  - {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
