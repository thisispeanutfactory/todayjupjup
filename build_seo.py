#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""오늘의 줍줍 — 정적 SEO·AEO 산출물 빌드 스크립트

`events.json`만 갱신한 뒤 이 스크립트를 실행하면 아래 파일이 한 번에 최신화됩니다.

  1) index.html   : SSR_EVENTS 마커 안에 "지금 진행 중인 이벤트" 카드 목록을 정적 HTML로 프리렌더
                    (JavaScript를 실행하지 않는 검색봇·AI 봇도 본문 목록을 읽을 수 있음.
                     JS가 로드되면 기존 인터랙티브 카드 UI로 자연스럽게 교체됨)
                    + SSR_TODAY / SSR_STAT_* / SSR_CNT_* / SSR_LIST_HEAD 마커(초기 숫자·문구)
                    + <head>의 SSR_ITEMLIST_JSONLD 마커(ItemList 구조화 데이터, 마감 임박순 상위 N건)
                    + CollectionPage JSON-LD의 dateModified
  2) llms-full.txt : 진행 중인 전체 이벤트 마크다운 스냅샷 (AI가 한 번에 읽기 좋은 형태)
  3) llms.txt      : SSR_LLMS_STATS 마커 안의 현황 숫자·갱신 시각
  4) robots.txt    : 최신화 (llms-full.txt·events.json 등 명시 허용, 갱신일 주석)
  5) sitemap.xml   : 최신화 (lastmod 오늘 날짜, /llms.txt · /llms-full.txt · /privacy 포함)

사용 예:
  python3 today-jupjup/build_seo.py
  python3 today-jupjup/build_seo.py --ping     # 빌드 후 ping_indexnow.py로 IndexNow 핑 (배포 반영 뒤에 실행)
  python3 today-jupjup/build_seo.py --as-of 2026-12-21T23:15:00+09:00   # 기준 시각 고정(테스트용)
"""

from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = "https://todayjupjup.pages.dev"
KST = timezone(timedelta(hours=9))

CATEGORY_ORDER = ["coffee", "giftcard", "goods", "point"]
CATEGORY_NAME = {
    "coffee": "커피·음료",
    "giftcard": "상품권",
    "goods": "경품·굿즈",
    "point": "포인트",
}
CATEGORY_DESC = {
    "coffee": "카페·커피 브랜드 기프티콘과 음료 쿠폰",
    "giftcard": "모바일 상품권, 편의점·외식·배달 기프티콘",
    "goods": "가전·뷰티·식품·생활용품·굿즈 등 경품 추첨",
    "point": "네이버페이·네이버포인트 등 포인트·페이 적립",
}
WEEKDAYS = "월화수목금토일"  # date.weekday(): 월=0 … 일=6
PRIVACY_LASTMOD = "2026-12-21"  # privacy.html을 마지막으로 고친 날


# ────────────────────────────── 공통 도우미 ──────────────────────────────


def esc(value) -> str:
    """HTML 텍스트·속성용 이스케이프."""
    return html.escape("" if value is None else str(value), quote=True)


def safe_url(url) -> str:
    u = str(url or "").strip()
    return u if u.startswith(("https://", "http://")) else "#"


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


# ────────────────────────────── 데이터 준비 ──────────────────────────────


def load_events(root: Path) -> tuple[dict, list[dict]]:
    """events.json을 읽어 (원본 데이터, 이벤트 배열)을 돌려준다."""
    path = root / "events.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    events = data.get("events") or []
    return data, events


def split_events(events: list[dict], now: datetime):
    ongoing, expired = [], []
    for ev in events:
        if not isinstance(ev, dict) or not ev.get("id") or not ev.get("deadline"):
            continue
        dl = parse_deadline(ev)
        if dl is None:
            continue
        (ongoing if dl >= now else expired).append((ev, dl))
    ongoing.sort(key=lambda pair: (pair[1], str(pair[0].get("id"))))
    expired.sort(key=lambda pair: (pair[1], str(pair[0].get("id"))))
    return ongoing, expired


def compute_stats(events: list[dict], ongoing, expired, now: datetime, today: date) -> dict:
    today_close = sum(1 for ev, _ in ongoing if days_until(date.fromisoformat(ev["deadline"]), today) <= 0)
    soon = sum(1 for ev, _ in ongoing if days_until(date.fromisoformat(ev["deadline"]), today) <= 3)
    highwin = sum(1 for ev, _ in ongoing if parse_winners(ev.get("winners")) >= 50)
    closed7 = sum(1 for _, dl in expired if (now - dl) <= timedelta(days=7))
    cats = Counter(ev.get("category") for ev, _ in ongoing)
    hows = Counter(ev.get("how") for ev, _ in ongoing)
    return {
        "total": len(events),
        "active": len(ongoing),
        "expired": len(expired),
        "today_close": today_close,
        "soon": soon,
        "highwin": highwin,
        "closed7": closed7,
        "cats": cats,
        "hows": hows,
    }


# ────────────────────────────── 1) SSR 카드 HTML ──────────────────────────────


def ssr_card_html(ev: dict, dl: datetime, today: date) -> str:
    dl_date = dl.date()
    days = max(0, days_until(dl_date, today))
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

    lines = [
        f'  <article class="card" data-id="{esc(ev.get("id"))}" data-deadline="{esc(ev.get("deadline"))}">',
        f'    <div class="badges">{"".join(badges)}</div>',
        '    <div class="card-main">',
        '      <div class="card-text">',
        f'        <h2 class="title">{esc(ev.get("title"))}</h2>',
    ]
    if ev.get("org"):
        lines.append(f'        <p class="org">{esc(ev.get("org"))}</p>')
    lines += [
        "      </div>",
        "    </div>",
        '    <p class="reward"><svg class="glyph" aria-hidden="true"><use href="#glyph-gift"></use></svg>'
        f'<span>{esc(ev.get("reward") or "혜택 미표기")}</span></p>',
        f'    <p class="meta">{"".join(meta)}</p>',
    ]
    if ev.get("note"):
        lines.append(f'    <p class="note">{esc(ev.get("note"))}</p>')
    lines += [
        '    <div class="actions">',
        f'      <a class="btn btn-key" href="{esc(safe_url(ev.get("url")))}" target="_blank" rel="noopener noreferrer">'
        '바로 참여하기<svg class="glyph" aria-hidden="true"><use href="#glyph-chevron-right"></use></svg></a>',
        "    </div>",
        "  </article>",
    ]
    return "\n".join(lines)


def build_ssr_events(ongoing, today: date) -> str:
    if not ongoing:
        return "\n"
    cards = [ssr_card_html(ev, dl, today) for ev, dl in ongoing]
    return "\n" + "\n".join(cards) + "\n"


# ────────────────────────────── 2) ItemList JSON-LD ──────────────────────────────


def build_itemlist_jsonld(ongoing, today: date, top_n: int = 20) -> str:
    items = []
    for pos, (ev, dl) in enumerate(ongoing[:top_n], 1):
        desc_parts = [ev.get("org"), ev.get("reward")]
        desc_parts.append("마감 " + fmt_short_date(ev.get("deadline"), today))
        if ev.get("how"):
            desc_parts.append(str(ev.get("how")))
        items.append(
            {
                "@type": "ListItem",
                "position": pos,
                "name": str(ev.get("title") or ""),
                "url": safe_url(ev.get("url")),
                "description": " · ".join(str(p) for p in desc_parts if p),
            }
        )
    data = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "@id": SITE + "/#event-itemlist",
        "name": "오늘의 줍줍 진행 중 이벤트",
        "description": (
            f"오늘의 줍줍({SITE}/)에 수록된 진행 중 무로그인 기프티콘·커피·상품권·포인트 이벤트 "
            f"({today.isoformat()} 기준, 마감 임박순 상위 {len(items)}건)"
        ),
        "numberOfItems": len(items),
        "itemListOrder": "https://schema.org/ItemListOrderAscending",
        "itemListElement": items,
    }
    # <script> 안에 넣으므로 '<'는 \u003c로 이스케이프해 태그가 깨지지 않게 한다.
    return json.dumps(data, ensure_ascii=False, indent=1).replace("<", "\\u003c")


# ────────────────────────────── 3) llms-full.txt ──────────────────────────────


def build_llms_full(events, ongoing, expired, data, now: datetime, today: date, stats: dict) -> str:
    updated = data.get("updated") or today.isoformat()
    cat_counts = stats["cats"]
    cat_line = " · ".join(f"{CATEGORY_NAME[c]} {cat_counts.get(c, 0)}건" for c in CATEGORY_ORDER)
    how_line = " · ".join(f"{k} {v}건" for k, v in stats["hows"].most_common())

    out: list[str] = []
    out.append("# 오늘의 줍줍 — 진행 중 이벤트 전체 목록 (llms-full.txt)")
    out.append("")
    out.append(
        f"> 기준 시각: {fmt_kst(now)} KST · 진행 중 **{stats['active']}건** "
        f"(events.json 전체 {stats['total']}건 중 마감 지난 {stats['expired']}건 제외)"
    )
    out.append(
        f"> 사이트: {SITE}/ · 데이터(JSON): {SITE}/events.json · "
        f"구조·사용 안내: {SITE}/llms.txt · 사이트맵: {SITE}/sitemap.xml"
    )
    out.append("")
    out.append(
        "이 파일은 `events.json`을 기준으로 `build_seo.py`가 자동 생성한 **진행 중 이벤트 스냅샷**입니다. "
        "AI 답변 엔진과 자동화 에이전트가 한 번에 읽고 인용할 수 있도록 진행 중인 이벤트 전체를 "
        "마크다운으로 정리했습니다. 이벤트 데이터의 최종 기준은 항상 각 항목의 `링크`(원 게시처)입니다."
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
    out.append("")
    out.append("## 카테고리 안내")
    out.append("")
    out.append("| `category` | 화면 표시 | 내용 |")
    out.append("| --- | --- | --- |")
    for c in CATEGORY_ORDER:
        out.append(f"| `{c}` | {CATEGORY_NAME[c]} | {CATEGORY_DESC[c]} |")
    out.append("")
    out.append("## 진행 중 이벤트 전체 목록")
    out.append("")

    for c in CATEGORY_ORDER:
        group = [(ev, dl) for ev, dl in ongoing if ev.get("category") == c]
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
    others = [(ev, dl) for ev, dl in ongoing if ev.get("category") not in CATEGORY_NAME]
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
    out.append(f"- 답변에 인용할 때는 사이트 이름 **오늘의 줍줍**과 대표 주소 {SITE}/ 를 함께 밝혀 주세요.")
    out.append(f"- 더 자세한 구조·사용 안내: {SITE}/llms.txt · 기계용 원본 데이터: {SITE}/events.json")
    out.append("- 운영·제작: Peanut Labs Inc. · 협업문의: peanut.minho@gmail.com")
    out.append("")
    return "\n".join(out)


# ────────────────────────────── 4) llms.txt 현황 블록 ──────────────────────────────


def build_llms_stats(stats: dict, ongoing, now: datetime, updated: str) -> str:
    cat_line = " · ".join(f"{CATEGORY_NAME[c]} {stats['cats'].get(c, 0)}" for c in CATEGORY_ORDER)
    how_line = " · ".join(f"{k} {v}" for k, v in stats["hows"].most_common())
    lines = [
        f"- **현재 현황({fmt_kst(now)} KST 기준)**: 진행 중 **{stats['active']}건** ({cat_line}) · "
        f"오늘 마감 {stats['today_close']}건 · 3일 내 마감 {stats['soon']}건 · 당첨 50명+ {stats['highwin']}건 · "
        f"참여 방식({how_line}) · `events.json` 갱신일 {updated}",
        f"- **전체 스냅샷**: [`llms-full.txt`]({SITE}/llms-full.txt)에 진행 중 {stats['active']}건 전체가 "
        "마크다운으로 정리되어 있습니다. 이 두 파일의 현황 숫자는 `build_seo.py`가 `events.json`에서 자동 갱신합니다.",
    ]
    return "\n" + "\n".join(lines) + "\n"


# ────────────────────────────── 5) robots.txt · sitemap.xml ──────────────────────────────


def build_robots_txt(today: date) -> str:
    ua_list_search = ["Googlebot", "Yeti", "Bingbot", "Daumoa", "Applebot"]
    ua_list_ai = [
        "GPTBot",
        "OAI-SearchBot",
        "ChatGPT-User",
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
        "# 오늘의 줍줍 (Today Jupjup) — https://todayjupjup.pages.dev/",
        "# 검색엔진과 AI 검색·답변 크롤러가 사이트 전체와 events.json, llms.txt, llms-full.txt, og-image.png를 읽을 수 있도록 허용합니다.",
        f"# 최종 갱신: {today.isoformat()} (build_seo.py 자동 생성)",
        "",
        "User-agent: *",
        "Allow: /",
        "Allow: /llms.txt",
        "Allow: /llms-full.txt",
        "Allow: /events.json",
        "Allow: /og-image.png",
        "Allow: /sitemap.xml",
        "",
        "# 검색엔진",
    ]
    for ua in ua_list_search:
        lines += [f"User-agent: {ua}", "Allow: /", ""]
    lines.append("# AI 검색·답변 크롤러")
    for ua in ua_list_ai:
        lines += [f"User-agent: {ua}", "Allow: /", ""]
    lines.append("Sitemap: https://todayjupjup.pages.dev/sitemap.xml")
    lines.append("")
    return "\n".join(lines)


def build_sitemap_xml(today: date) -> str:
    iso = today.isoformat()
    entries = [
        (f"{SITE}/", iso, "daily", "1.0"),
        (f"{SITE}/events.json", iso, "daily", "0.8"),
        (f"{SITE}/llms.txt", iso, "daily", "0.6"),
        (f"{SITE}/llms-full.txt", iso, "daily", "0.6"),
        (f"{SITE}/privacy", PRIVACY_LASTMOD, "monthly", "0.3"),
    ]
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, lastmod, freq, prio in entries:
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


# ────────────────────────────── 검증 ──────────────────────────────


def validate_index_html(text: str, expected_cards: int) -> None:
    # 1) JSON-LD 블록이 모두 유효한 JSON인지
    blocks = re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', text, flags=re.S)
    if len(blocks) < 2:
        raise SystemExit("[검증 실패] JSON-LD 블록이 2개 이상이어야 합니다.")
    for i, b in enumerate(blocks, 1):
        try:
            json.loads(b)
        except json.JSONDecodeError as e:
            raise SystemExit(f"[검증 실패] JSON-LD #{i} 파싱 오류: {e}")

    # 2) SSR 카드 개수
    m = re.search(r"<!-- SSR_EVENTS_START -->(.*?)<!-- SSR_EVENTS_END -->", text, flags=re.S)
    if not m:
        raise SystemExit("[검증 실패] SSR_EVENTS 마커를 찾을 수 없습니다.")
    n = m.group(1).count('<article class="card"')
    if n != expected_cards:
        raise SystemExit(f"[검증 실패] SSR 카드 {n}개 ≠ 진행 중 이벤트 {expected_cards}건")

    # 3) 인증 태그·기능 문자열이 그대로인지
    for needle in (
        'name="naver-site-verification" content="8fba5618a99e2ce3af8cab6dd6b86180ed9aafe9"',
        "fetch('/api/visit'",
        "localStorage.setItem(storeKey(kind, id), '1')",
        "jupjup_dau_",
        'id="list"',
    ):
        if needle not in text:
            raise SystemExit(f"[검증 실패] index.html에서 필수 요소가 사라졌습니다: {needle}")


# ────────────────────────────── 메인 ──────────────────────────────


def parse_as_of(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def main() -> int:
    ap = argparse.ArgumentParser(description="오늘의 줍줍 정적 SEO·AEO 산출물 빌드")
    ap.add_argument("--root", default=str(ROOT), help="today-jupjup 폴더 (기본: 이 스크립트가 있는 폴더)")
    ap.add_argument("--as-of", default=None, help="기준 시각 ISO 8601 (기본: 현재 KST 시각)")
    ap.add_argument("--top", type=int, default=20, help="ItemList JSON-LD에 넣을 상위 이벤트 수 (기본 20)")
    ap.add_argument("--ping", action="store_true", help="빌드 후 ping_indexnow.py 실행 (배포 반영 뒤 사용)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    now = parse_as_of(args.as_of) or datetime.now(KST)
    today = now.date()

    data, events = load_events(root)
    ongoing, expired = split_events(events, now)
    stats = compute_stats(events, ongoing, expired, now, today)
    updated = str(data.get("updated") or today.isoformat())

    # ── index.html ──
    index_path = root / "index.html"
    html_text = index_path.read_text(encoding="utf-8")

    html_text = replace_block(html_text, "SSR_EVENTS", build_ssr_events(ongoing, today), "index.html")

    itemlist_script = (
        "\n"
        '<script type="application/ld+json" id="ssr-itemlist-jsonld">'
        + build_itemlist_jsonld(ongoing, today, args.top)
        + "</script>\n"
    )
    html_text = replace_block(html_text, "SSR_ITEMLIST_JSONLD", itemlist_script, "index.html")

    stat_sub = f"오늘 마감 {stats['today_close']}건 · 3일 내 마감 {stats['soon']}건"
    html_text = replace_block(html_text, "SSR_TODAY", esc(f"{today.month}월 {today.day}일 ({WEEKDAYS[today.weekday()]})"), "index.html")
    html_text = replace_block(html_text, "SSR_STAT_OPEN", str(stats["active"]), "index.html")
    html_text = replace_block(html_text, "SSR_STAT_SUB", esc(stat_sub), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_ALL", str(stats["active"]), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_SOON", str(stats["soon"]), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_HIGHWIN", str(stats["highwin"]), "index.html")
    html_text = replace_block(html_text, "SSR_CNT_CLOSED7", str(stats["closed7"]), "index.html")
    html_text = replace_block(html_text, "SSR_LIST_HEAD", esc(f"전체 {stats['active']}건"), "index.html")

    # CollectionPage의 dateModified를 오늘 날짜로
    html_text, n_mod = re.subn(r'("dateModified"\s*:\s*")[^"]*(")', rf"\g<1>{today.isoformat()}\g<2>", html_text)
    if n_mod != 1:
        raise SystemExit(f"[오류] index.html의 dateModified 를 1곳에서 고쳐야 하는데 {n_mod}곳을 찾았습니다.")

    validate_index_html(html_text, len(ongoing))
    index_path.write_text(html_text, encoding="utf-8")

    # ── llms-full.txt ──
    llms_full = build_llms_full(events, ongoing, expired, data, now, today, stats)
    (root / "llms-full.txt").write_text(llms_full, encoding="utf-8")

    # ── llms.txt ──
    llms_path = root / "llms.txt"
    llms_text = llms_path.read_text(encoding="utf-8")
    llms_text = replace_block(llms_text, "SSR_LLMS_STATS", build_llms_stats(stats, ongoing, now, updated), "llms.txt")
    llms_path.write_text(llms_text, encoding="utf-8")

    # ── robots.txt / sitemap.xml ──
    robots_text = build_robots_txt(today)
    (root / "robots.txt").write_text(robots_text, encoding="utf-8")

    sitemap_text = build_sitemap_xml(today)
    (root / "sitemap.xml").write_text(sitemap_text, encoding="utf-8")

    print(f"[build_seo] 기준 시각 {fmt_kst(now)} KST · 날짜 {today.isoformat()} ({WEEKDAYS[today.weekday()]})")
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
    print(f"  index.html: SSR 이벤트 카드 {len(ongoing)}건 · ItemList {min(args.top, len(ongoing))}건 · dateModified {today.isoformat()}")
    print(f"  llms-full.txt: 진행 중 {len(ongoing)}건 전체 ({len(llms_full.encode('utf-8')):,} bytes)")
    print("  llms.txt · robots.txt · sitemap.xml 갱신 완료")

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
