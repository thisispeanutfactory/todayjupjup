#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""허브 페이지 하단 공용 부품 — 2026-12-29 하단 믹스 꼬리물기 3장(B안) + 무로그인 전용 이벤트 선정 규칙.

1) 허브 8종(/food/·/cafe/·/issue/·/trend/·/quiz/·/deal/·/saju/·/lotto/) 목록·상세 하단의
   '지금 같이 많이 보는 것' 믹스 카드 3장 (build_*.py·build_interactive.py가 hub_cta.mix_html(hub)로 삽입).
   - 정적 HTML 기본 3장 =
     · 슬롯 1: 마감 1순위 무로그인 이벤트(오늘 마감 → 가장 임박한 마감). 배지 `오늘 마감` / `마감 임박`.
     · 슬롯 2: 오늘 마감이 아닌 여유 있는 무로그인 이벤트를 허브마다 중복 없이 다양하게 배분
       (카테고리 라운드로빈 · 당첨 인원 많은 순 · 최신 등록순). 배지 `기프티콘` / `무로그인` / `무료 이벤트`.
     · 슬롯 3: 다른 허브 1곳(8개 허브 정적 순환 배정: food→saju, cafe→lotto, issue→quiz, trend→deal,
       quiz→food, deal→cafe, saju→issue, lotto→trend).
   - 이벤트 후보는 **진행 중(마감 전) + 무로그인(events.json `how == "무로그인"`)만** 사용한다(엄격 필터).
   - 세 카드는 모두 실제 존재하는 링크(`/e/<id>/?ref=<hub>`, `/quiz/<slug>/?ref=<hub>`,
     `/deal/<slug>/?ref=<hub>`, `/food/<slug>/?ref=<hub>`, `/saju/?ref=<hub>` ...)로
     크롤러·JS 미실행 환경에서도 그대로 노출된다(SEO 정적 링크 100%).
   - 퀴즈 카드는 정답을 절대 노출하지 않는다 — 제목은 `<app> · <subject>`만 쓰고,
     제목에 정답 문자열이 겹치면 그 항목은 건너뛴다.
   - 빌드 시점에 events.json·quiz.json·deal.json·food.json·cafe.json·issue.json·trend.json을
     읽어 주입하므로 07:00·17:00 정기 빌드마다 최신 실제 항목으로 자동 갱신된다(추가 서버/API 비용 0).
   - 페이지 로드 시 인라인 스크립트가 '마감 임박 무로그인 풀(SOON) 1건 + 다양한 여유 무로그인 풀(DIVERSE) 1건
     + 현재 허브를 제외한 다른 허브 1곳'을 무작위로 골라 바꿔치기한다(이벤트 중복 금지 · `?ref=<hub>` 유지).
2) FAQ 페이지(/faq/)의 기존 하단 CTA 배너(cta_html)는 그대로 둔다(이번 교체 범위 밖).
"""

from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))

MIX_HEAD = "지금 같이 많이 보는 것"

# 정적 3번째 카드에 배정하는 다른 허브 (8개 허브 전체가 정적 링크로 1회씩 골고루 연결)
MIX_STATIC_HUB = {
    "food": "saju",
    "cafe": "lotto",
    "issue": "quiz",
    "trend": "deal",
    "quiz": "food",
    "deal": "cafe",
    "saju": "issue",
    "lotto": "trend",
}
# 슬롯 2(다양한 무로그인 이벤트)를 허브마다 중복 없이 배분하는 8개 허브 순서
HUB_ORDER = ("food", "cafe", "issue", "trend", "quiz", "deal", "saju", "lotto")
# 방문자 랜덤 풀 크기 — 마감 임박 무로그인(soon) / 다양한 여유 무로그인(diverse)
SOON_POOL_SIZE = 12
DIVERSE_POOL_SIZE = 24

# ── 기존 FAQ 페이지용 하단 CTA 배너 (변경 없음) ────────────────────────────────
# (문구, 버튼, 목적지 경로) 4종 — 디자인 A(흰 카드 + 주황 버튼) 그대로
CTA_VARIANTS = (
    ("🎁 무료 기프티콘도 챙겨가세요", "기프티콘 이벤트 보러 가기 →", "/giftcard/"),
    ("⏰ 오늘 마감인 이벤트도 있어요", "오늘 마감 이벤트 보러 가기 →", "/deadline/"),
    ("🆕 오늘 새로 올라온 이벤트", "기프티콘 이벤트 보러 가기 →", "/hot/"),
    ("🔓 로그인 없이 되는 이벤트 모음", "무로그인 이벤트 보러 가기 →", "/no-login/"),
)
DEFAULT_CTA_INDEX = 0


def cta_html(ref: str) -> str:
    """FAQ 페이지 하단 CTA 배너 정적 기본값(기존 그대로)."""
    text, button, path = CTA_VARIANTS[DEFAULT_CTA_INDEX]
    return (
        '<section class="cta" aria-label="피넛pick 이벤트">'
        f'<p class="cta-text">{text}</p>'
        f'<a class="cta-btn" href="{path}?ref={ref}">{button}</a>'
        "</section>"
    )


# ── 믹스 꼬리물기 3장 (B안) ──────────────────────────────────────────────────
MIX_CSS = """
  .mix { display: flex; flex-direction: column; }
  .mix-head { margin: 0 2px 7px; font-size: 12px; font-weight: 800; line-height: 1.45; color: var(--quiet); }
  .mix-list { display: flex; flex-direction: column; gap: 7px; }
  .mix-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-width: 0; padding: 11px 13px; background: var(--card); border: 1px solid var(--line); border-radius: 13px; color: var(--text); text-decoration: none; transition: border-color 140ms ease, transform 120ms ease-out; }
  .mix-row:hover { border-color: #D6CFC5; }
  .mix-row:active { transform: scale(.99); }
  .mix-row:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .mix-main { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; align-items: flex-start; }
  .mix-tag { display: inline-block; margin-bottom: 3px; padding: 1.5px 6px; border-radius: 6px; background: var(--accent-soft); color: var(--accent-ink); font-size: 10.5px; font-weight: 800; line-height: 1.45; }
  .mix-title { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; font-size: 13.5px; font-weight: 700; line-height: 1.35; word-break: keep-all; }
  .mix-cta { flex: none; font-size: 12px; font-weight: 800; color: var(--accent-ink); white-space: nowrap; }
  @media (prefers-reduced-motion: reduce) { .mix-row { transition: none; } }
"""


@lru_cache(maxsize=16)
def _load_json(name: str) -> dict:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def _esc(value) -> str:
    return html.escape(str(value or ""), quote=True)


def _now_kst() -> datetime:
    return datetime.now(KST)


def _parse_deadline(ev: dict) -> datetime | None:
    """deadline + deadline_time(없으면 23:59) → KST aware datetime (build_seo.parse_deadline과 같은 규칙)."""
    deadline = str(ev.get("deadline") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", deadline):
        return None
    t = str(ev.get("deadline_time") or "23:59").strip()
    if not re.fullmatch(r"\d{2}:\d{2}", t):
        t = "23:59"
    try:
        return datetime.fromisoformat(f"{deadline}T{t}:00").replace(tzinfo=KST)
    except ValueError:
        return None


def _winners_count(ev: dict) -> int:
    m = re.search(r"(\d+)", str(ev.get("winners") or "").replace(",", ""))
    return int(m.group(1)) if m else 0


def _is_no_login(ev: dict) -> bool:
    """무로그인 이벤트 판별 — events.json 참여 방식(how)이 정확히 '무로그인'인 건만(엄격)."""
    return str(ev.get("how") or "").strip() == "무로그인"


def _recency(ev: dict) -> int:
    """최신 등록 순 — ev-1234 형식 id의 숫자(클수록 나중에 등록)."""
    m = re.fullmatch(r"ev-(\d+)", str(ev.get("id") or ""))
    return int(m.group(1)) if m else 0


def _event_tag(cat: str, today_close: bool, slot: str) -> str:
    """카드 배지.
    - 슬롯 1(마감 1순위): 오늘 마감이면 `오늘 마감`, 아니면 `마감 임박`.
    - 슬롯 2(다양한 무로그인): `기프티콘`(giftcard) · `무로그인`(point) · `무료 이벤트`(coffee·goods 등).
    """
    if slot == "soon":
        return "오늘 마감" if today_close else "마감 임박"
    if cat == "giftcard":
        return "기프티콘"
    if cat == "point":
        return "무로그인"
    return "무료 이벤트"


def _no_login_events(now: datetime) -> list[dict]:
    """진행 중(마감 전) + 무로그인(how == '무로그인') 이벤트만 추린다."""
    today = now.date()
    out: list[dict] = []
    for ev in (_load_json("events.json").get("events") or []):
        if not isinstance(ev, dict) or not ev.get("id") or not ev.get("title"):
            continue
        if not _is_no_login(ev):
            continue
        dl = _parse_deadline(ev)
        if dl is None or dl < now:
            continue
        out.append({
            "id": str(ev["id"]),
            "ev": ev,
            "dl": dl,
            "today_close": dl.date() == today,
            "winners": _winners_count(ev),
            "cat": str(ev.get("category") or ""),
            "recency": _recency(ev),
        })
    return out


def _mix_pools(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """무로그인 진행 이벤트 → (soon, diverse) — 두 풀은 서로 겹치지 않는다.

    - soon   : 마감 1순위 — 마감(날짜+시간) 오름차순 상위 SOON_POOL_SIZE건(오늘 마감이 먼저).
    - diverse: 오늘 마감·soon을 뺀 여유 있는 무로그인 이벤트. 카테고리별로
               '당첨 인원 많은 순 → 최신 등록순 → 마감 임박순' 정렬 후 카테고리를 번갈아
               라운드로빈으로 뽑아 배지·카테고리가 한쪽으로 쏠리지 않게 최대 DIVERSE_POOL_SIZE건.
    """
    soon = sorted(rows, key=lambda r: (r["dl"], r["id"]))[:SOON_POOL_SIZE]
    soon_ids = {r["id"] for r in soon}
    rest = [r for r in rows if r["id"] not in soon_ids and not r["today_close"]]
    cats = ["giftcard", "coffee", "point", "goods"]
    cats += sorted({r["cat"] for r in rest} - set(cats))
    groups = {
        cat: sorted(
            (r for r in rest if r["cat"] == cat),
            key=lambda r: (-r["winners"], -r["recency"], r["dl"], r["id"]),
        )
        for cat in cats
    }
    diverse: list[dict] = []
    round_idx = 0
    while len(diverse) < DIVERSE_POOL_SIZE:
        added = False
        for cat in cats:
            if round_idx < len(groups[cat]):
                diverse.append(groups[cat][round_idx])
                added = True
                if len(diverse) >= DIVERSE_POOL_SIZE:
                    break
        if not added:
            break
        round_idx += 1
    if not diverse:
        # 여유 있는 무로그인 이벤트가 없으면(오늘 마감뿐이면) 슬롯 1을 뺀 나머지로라도 채운다.
        diverse = sorted(rows, key=lambda r: (r["dl"], -r["winners"], r["id"]))[1:]
    return soon, diverse


def _event_card(row: dict, ref: str, slot: str) -> dict:
    ev = row["ev"]
    return {
        "href": f"/e/{row['id']}/?ref={ref}",
        "tag": _event_tag(row["cat"], row["today_close"], slot),
        "title": " ".join(str(ev.get("title") or "").split()),
        "cta": "응모 ›",
    }


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def _quiz_leaks_answer(it: dict, title: str) -> bool:
    """카드 제목(title)에 정답이 새어 나오는지 검사. O/X 같은 1글자 정답은 문자열 포함으로 판별하지 않고,
    '정답 O' 같은 직접 표기만 막는다."""
    answer = str(it.get("answer") or "").strip()
    if not answer:
        return True
    if len(answer) <= 1:
        return f"정답 {answer}" in title or f"정답{answer}" in title
    return _norm(answer) in _norm(title)


def _other_hub_items(cat: str, now: datetime, today: date) -> list[tuple[str, str, str, str]]:
    """다른 허브 카테고리 후보 → [(path, tag, title, cta)] (path에는 slug까지, ref는 호출부에서 붙임)."""
    if cat == "quiz":
        out = []
        for it in sorted(_load_json("quiz.json").get("items") or [], key=lambda x: int(x.get("rank") or 99)):
            title = f"{it.get('app') or ''} · {it.get('subject') or ''}".strip()
            if _quiz_leaks_answer(it, title):
                continue
            out.append((f"/quiz/{it.get('slug')}/", "오늘의 퀴즈", title, "정답 보기 ›"))
            if len(out) >= 3:
                break
        return out
    if cat == "deal":
        out = []
        for it in sorted(_load_json("deal.json").get("items") or [], key=lambda x: int(x.get("rank") or 99)):
            out.append((f"/deal/{it.get('slug')}/", "특가 · 1+1", str(it.get("name") or ""), "확인 ›"))
            if len(out) >= 3:
                break
        return out
    if cat == "food":
        out = []
        for it in sorted(_load_json("food.json").get("items") or [], key=lambda x: int(x.get("rank") or 99)):
            out.append((f"/food/{it.get('slug')}/", "오늘의 맛집", str(it.get("name") or ""), "보기 ›"))
            if len(out) >= 3:
                break
        return out
    if cat == "cafe":
        out = []
        for it in sorted(_load_json("cafe.json").get("items") or [], key=lambda x: int(x.get("rank") or 99)):
            out.append((f"/cafe/{it.get('slug')}/", "오늘의 카페·빵집", str(it.get("name") or ""), "보기 ›"))
            if len(out) >= 3:
                break
        return out
    if cat == "issue":
        out = []
        for it in sorted(_load_json("issue.json").get("items") or [], key=lambda x: int(x.get("rank") or 99)):
            out.append((f"/issue/{it.get('slug')}/", "실시간 이슈", str(it.get("short") or it.get("title") or ""), "보기 ›"))
            if len(out) >= 3:
                break
        return out
    if cat == "trend":
        out = []
        for it in sorted(_load_json("trend.json").get("items") or [], key=lambda x: int(x.get("rank") or 99)):
            out.append((f"/trend/{it.get('slug')}/", "실시간 검색어", str(it.get("short") or it.get("keyword") or ""), "보기 ›"))
            if len(out) >= 3:
                break
        return out
    if cat == "saju":
        return [("/saju/", "오늘의 사주", "무료로 내 사주 보기", "보기 ›")]
    if cat == "lotto":
        return [("/lotto/", "행운 번호", "오늘의 행운 번호 뽑기", "뽑기 ›")]
    return []


OTHER_HUB_CATS = ("quiz", "deal", "food", "cafe", "issue", "trend", "saju", "lotto")


def static_cards(hub: str, now: datetime | None = None, today: date | None = None) -> list[dict]:
    """허브의 정적 믹스 카드 3장 → [{href, tag, title, cta}].

    슬롯 1 = 마감 1순위 무로그인 이벤트(오늘 마감 → 가장 임박한 마감)
    슬롯 2 = 허브별로 중복 없이 돌아가는 다양한 무로그인 이벤트(오늘 마감 아님)
    슬롯 3 = 다른 허브 1곳
    """
    now = now or _now_kst()
    today = today or now.date()
    ref = hub
    rows = _no_login_events(now)
    soon, diverse = _mix_pools(rows)
    if not soon or not diverse:
        raise SystemExit(f"[검증 실패] hub_cta: {hub} 허브에 넣을 진행 중 무로그인 이벤트가 부족합니다.")
    cards: list[dict] = [
        _event_card(soon[0], ref, "soon"),
        _event_card(diverse[HUB_ORDER.index(hub) % len(diverse)], ref, "diverse"),
    ]
    other = MIX_STATIC_HUB[hub]
    items = _other_hub_items(other, now, today)
    if not items:
        # 데이터가 비어 있으면 다른 허브로 대체(빌드 안정성)
        for alt in OTHER_HUB_CATS:
            if alt == other or alt == hub:
                continue
            items = _other_hub_items(alt, now, today)
            if items:
                break
    if items:
        path, tag, title, cta = items[0]
        cards.append({"href": f"{path}?ref={ref}", "tag": tag, "title": title, "cta": cta})
    if len(cards) < 3:
        raise SystemExit(f"[검증 실패] hub_cta: {hub} 허브 믹스 카드가 3장이 아닙니다({len(cards)}장).")
    return cards


def _row_html(card: dict) -> str:
    tag, title, cta, href = _esc(card["tag"]), _esc(card["title"]), _esc(card["cta"]), _esc(card["href"])
    return (
        f'    <a class="mix-row" href="{href}" aria-label="{tag} — {title}">\n'
        '      <span class="mix-main">\n'
        f'        <span class="mix-tag">{tag}</span>\n'
        f'        <span class="mix-title">{title}</span>\n'
        '      </span>\n'
        f'      <span class="mix-cta">{cta}</span>\n'
        '    </a>'
    )


def mix_html(hub: str) -> str:
    """허브 하단 '지금 같이 많이 보는 것' 정적 3장 (실데이터 링크 3개)."""
    cards = static_cards(hub)
    rows = "\n".join(_row_html(c) for c in cards)
    return (
        f'<section class="mix" aria-label="{MIX_HEAD}">\n'
        f'  <p class="mix-head">{MIX_HEAD}</p>\n'
        '  <div class="mix-list">\n'
        f"{rows}\n"
        "  </div>\n"
        "</section>"
    )


def _js_item(card: dict) -> list[str]:
    return [card["href"], card["tag"], card["title"], card["cta"]]


def mix_pool(hub: str, now: datetime | None = None, today: date | None = None) -> tuple[list[list[str]], list[list[str]], list[list]]:
    """방문자 랜덤 풀 → (soon, diverse, hubs).

    - soon   : 마감 임박 무로그인 이벤트(오늘 마감 먼저, 마감 이른 순)
    - diverse: 오늘 마감·soon을 뺀 다양한 여유 무로그인 이벤트(카테고리 라운드로빈)
    - hubs   : 현재 허브를 제외한 나머지 7개 허브의 항목 [[카테고리, [항목...]], ...]
    """
    now = now or _now_kst()
    today = today or now.date()
    rows = _no_login_events(now)
    soon, diverse = _mix_pools(rows)
    soon_js = [_js_item(_event_card(r, hub, "soon")) for r in soon]
    diverse_js = [_js_item(_event_card(r, hub, "diverse")) for r in diverse]
    hubs: list[list] = []
    for cat in OTHER_HUB_CATS:
        if cat == hub:
            continue
        items = [[f"{path}?ref={hub}", tag, title, cta] for path, tag, title, cta in _other_hub_items(cat, now, today)]
        if items:
            hubs.append([cat, items])
    return soon_js, diverse_js, hubs


def assert_no_quiz_leak(text: str, label: str) -> None:
    """믹스 카드(정적 HTML + JS 풀)의 퀴즈 항목 제목에 정답이 새어 나오지 않았는지 검사."""
    items = _load_json("quiz.json").get("items") or []
    for it in items:
        slug = re.escape(str(it.get("slug") or ""))
        if not slug:
            continue
        static_re = rf'href="/quiz/{slug}/\?ref=[a-z]+" aria-label="[^"]*">.*?<span class="mix-title">(.*?)</span>'
        for m in re.finditer(static_re, text, re.S):
            title = html.unescape(m.group(1))
            if _quiz_leaks_answer(it, title):
                raise SystemExit(f"[검증 실패] {label}: 퀴즈 카드에 정답이 노출됐습니다({it.get('slug')}).")
        js_re = rf'\["/quiz/{slug}/\?ref=[a-z]+",\s*"오늘의 퀴즈",\s*"((?:[^"\\]|\\.)*)"'
        for m in re.finditer(js_re, text):
            try:
                title = json.loads('"' + m.group(1) + '"')
            except ValueError:
                title = m.group(1)
            if _quiz_leaks_answer(it, title):
                raise SystemExit(f"[검증 실패] {label}: JS 풀의 퀴즈 카드에 정답이 노출됐습니다({it.get('slug')}).")


def _event_map() -> dict[str, dict]:
    return {
        str(ev.get("id")): ev
        for ev in (_load_json("events.json").get("events") or [])
        if isinstance(ev, dict) and ev.get("id")
    }


def assert_no_login_mix(hub: str, label: str) -> None:
    """믹스 카드(정적 HTML 2장 + JS 랜덤 풀)의 이벤트가 전부 진행 중 무로그인(how == '무로그인')인지,
    정적 이벤트 2장이 서로 다른 이벤트인지 검사한다."""
    evmap = _event_map()
    expected = mix_html(hub)
    script = mix_script(hub)
    static_ids = re.findall(r'<a class="mix-row" href="/e/([^/"]+)/\?ref=[a-z]+"', expected)
    pool_ids = re.findall(r'"/e/([^/"]+)/\?ref=[a-z]+"', script)
    if len(static_ids) != 2:
        raise SystemExit(f"[검증 실패] {label}: 정적 믹스 이벤트 카드가 2장이 아닙니다({static_ids}).")
    if len(set(static_ids)) != len(static_ids):
        raise SystemExit(f"[검증 실패] {label}: 정적 믹스 이벤트 카드 2장이 같은 이벤트입니다({static_ids}).")
    if not pool_ids:
        raise SystemExit(f"[검증 실패] {label}: JS 랜덤 풀에 무로그인 이벤트가 없습니다.")
    if len(set(pool_ids)) != len(pool_ids):
        raise SystemExit(f"[검증 실패] {label}: JS 랜덤 풀에 같은 이벤트가 중복으로 들어 있습니다.")
    for eid in static_ids + pool_ids:
        ev = evmap.get(eid)
        if ev is None:
            raise SystemExit(f"[검증 실패] {label}: 믹스 이벤트({eid})가 events.json에 없습니다.")
        if not _is_no_login(ev):
            raise SystemExit(f"[검증 실패] {label}: 믹스 이벤트({eid})가 무로그인이 아닙니다(how={ev.get('how')!r}).")


def assert_mix(text: str, hub: str, label: str, list_page: bool = False) -> None:
    """허브 목록·상세 페이지의 믹스 카드 3장 + 무작위 풀 스크립트 + 무로그인 이벤트 100% + 옛 CTA/hub-loop 잔존 0건 검증."""
    if text.count('<section class="mix"') != 1 or mix_html(hub) not in text:
        raise SystemExit(f"[검증 실패] {label}: 하단 '지금 같이 많이 보는 것' 믹스 카드 3장이 아닙니다.")
    if mix_script(hub) not in text:
        raise SystemExit(f"[검증 실패] {label}: 믹스 카드 무작위 풀 스크립트가 없습니다.")
    for stale in ('<section class="cta"', 'class="hub-loop', 'class="cta-btn"', 'class="cta-text"'):
        if stale in text:
            raise SystemExit(f"[검증 실패] {label}: 옛 하단 CTA·허브 블록({stale})이 남아 있습니다.")
    if list_page:
        pos_mix = text.find('<section class="mix"')
        pos_foot = text.find('<footer class="foot">')
        if not (0 <= pos_mix < pos_foot):
            raise SystemExit(f"[검증 실패] {label}: 하단 순서가 믹스 카드 → 푸터가 아닙니다.")
    assert_no_quiz_leak(text, label)
    assert_no_login_mix(hub, label)


def mix_script(hub: str) -> str:
    """페이지 로드 시 믹스 카드 3장을 '마감 임박 무로그인 1건 + 다양한 여유 무로그인 1건
    + 현재 허브를 제외한 다른 허브 1곳'으로 무작위 교체하는 인라인 스크립트
    (이벤트 중복 금지 · `?ref=<hub>` 유지). JS 미실행 크롤러는 정적 3장을 그대로 본다."""
    soon, diverse, hubs = mix_pool(hub)
    soon_js = json.dumps(soon, ensure_ascii=False).replace("</", "<\\/")
    div_js = json.dumps(diverse, ensure_ascii=False).replace("</", "<\\/")
    hub_js = json.dumps(hubs, ensure_ascii=False).replace("</", "<\\/")
    return (
        "<script>\n"
        "(function(){\n"
        f"  var SOON={soon_js};\n"
        f"  var DIVERSE={div_js};\n"
        f"  var HUB={hub_js};\n"
        "  try{\n"
        "    var rows=document.querySelectorAll('.mix .mix-row');\n"
        "    if(rows.length!==3||!SOON.length||!DIVERSE.length||!HUB.length)return;\n"
        "    function pick(a){return a[Math.floor(Math.random()*a.length)];}\n"
        "    function put(el,it){if(!el||!it)return;el.setAttribute('href',it[0]);el.setAttribute('aria-label',it[1]+' — '+it[2]);"
        "var t=el.querySelector('.mix-tag'),ti=el.querySelector('.mix-title'),c=el.querySelector('.mix-cta');"
        "if(t)t.textContent=it[1];if(ti)ti.textContent=it[2];if(c)c.textContent=it[3];}\n"
        "    var a=pick(SOON);\n"
        "    var dv=DIVERSE.filter(function(x){return x[0]!==a[0];});\n"
        "    if(!dv.length)dv=DIVERSE;\n"
        "    var b=pick(dv);\n"
        "    var hg=pick(HUB), hi=pick(hg[1]);\n"
        "    put(rows[0],a); put(rows[1],b); put(rows[2],hi);\n"
        "  }catch(e){}\n"
        "})();\n"
        "</script>"
    )
