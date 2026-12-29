#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""허브 페이지 하단 공용 부품 — 2026-12-29 하단 믹스 꼬리물기 3장(B안) 확정.

1) 6개 허브(/food/·/cafe/·/issue/·/trend/·/quiz/·/deal/) 목록·상세 하단의
   '지금 같이 많이 보는 것' 믹스 카드 3장 (build_*.py가 hub_cta.mix_html(hub)로 삽입).
   - 정적 HTML 기본 3장 = 이벤트 2건(서로 다른 events.json 진행 중 이벤트, 허브마다 중복 없이 분산)
     + 다른 허브 1곳(허브별 분산 배정: food→saju, cafe→lotto, issue→quiz, trend→deal, quiz→food, deal→issue).
   - 세 카드는 모두 실제 존재하는 링크(`/e/<id>/?ref=<hub>`, `/quiz/<slug>/?ref=<hub>`,
     `/deal/<slug>/?ref=<hub>`, `/food/<slug>/?ref=<hub>`, `/saju/?ref=<hub>` ...)로
     크롤러·JS 미실행 환경에서도 그대로 노출된다(SEO 정적 링크 100%).
   - 퀴즈 카드는 정답을 절대 노출하지 않는다 — 제목은 `<app> · <subject>`만 쓰고,
     제목에 정답 문자열이 겹치면 그 항목은 건너뛴다.
   - 빌드 시점에 events.json·quiz.json·deal.json·food.json·cafe.json·issue.json·trend.json을
     읽어 주입하므로 07:00·17:00 정기 빌드마다 최신 실제 항목으로 자동 갱신된다(추가 서버/API 비용 0).
   - 페이지 로드 시 인라인 스크립트가 '이벤트 2건 + 현재 허브를 제외한 다른 허브 1곳'을
     풀에서 무작위로 골라 바꿔치기한다(중복 카테고리 금지 · `?ref=<hub>` 유지).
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

# 정적 3번째 카드에 배정하는 다른 허브 (6개 허브에 골고루 분산)
MIX_STATIC_HUB = {
    "food": "saju",
    "cafe": "lotto",
    "issue": "quiz",
    "trend": "deal",
    "quiz": "food",
    "deal": "cafe",
}
# 정적 1·2번째 카드에 배정할 이벤트 수(허브 6곳 × 2건 = 12건, 허브 간 중복 없음)
STATIC_EVENT_COUNT_PER_HUB = 2
EVENT_POOL_SIZE = 12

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


def _event_cards(limit: int, now: datetime, today: date) -> list[tuple[str, str, str, str]]:
    """진행 중 이벤트를 우선순위(오늘 마감 > 무로그인/기프티콘 > 당첨 인원 많은 순)로 정렬해 카드 후보로 뽑는다.

    반환: [(id, tag, title, cta)] — href의 `?ref=<hub>`는 호출부에서 붙인다.
    """
    events = (_load_json("events.json").get("events") or [])
    ongoing = []
    for ev in events:
        if not isinstance(ev, dict) or not ev.get("id") or not ev.get("title"):
            continue
        dl = _parse_deadline(ev)
        if dl is None or dl < now:
            continue
        today_close = dl.date() == today
        how = str(ev.get("how") or "").strip()
        nologin = how == "무로그인"
        reward = str(ev.get("reward") or "")
        cat = str(ev.get("category") or "")
        gifticon = cat in ("giftcard", "coffee") or any(
            k in reward for k in ("기프티콘", "쿠폰", "상품권", "아메리카노", "커피")
        )
        key = (
            0 if today_close else 1,            # 1) 오늘 마감 우선
            0 if (nologin or gifticon) else 1,  # 2) 무로그인/기프티콘
            0 if nologin else 1,                # 3) 무로그인
            0 if gifticon else 1,               # 4) 기프티콘
            -_winners_count(ev),                # 5) 당첨 인원 많은 순
            dl,
            str(ev.get("id")),
        )
        tag = "오늘 마감" if today_close else ("기프티콘" if cat == "giftcard" else "무료 이벤트")
        ongoing.append((key, str(ev.get("id")), tag, " ".join(str(ev.get("title") or "").split())))
    ongoing.sort(key=lambda row: row[0])
    return [(eid, tag, title, "응모 ›") for _, eid, tag, title in ongoing[:limit]]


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


HUB_ORDER = ("food", "cafe", "issue", "trend", "quiz", "deal")
OTHER_HUB_CATS = ("quiz", "deal", "food", "cafe", "issue", "trend", "saju", "lotto")


def _static_events_for_hub(hub: str, now: datetime, today: date) -> list[tuple[str, str, str, str]]:
    """허브별 정적 이벤트 2건 — 상위 12건을 6개 허브에 2건씩 중복 없이 분산(허브 i → 순위 i, i+6)."""
    pool = _event_cards(max(EVENT_POOL_SIZE, len(HUB_ORDER) * STATIC_EVENT_COUNT_PER_HUB), now, today)
    idx = HUB_ORDER.index(hub)
    n = len(HUB_ORDER)
    picked = []
    for k in range(STATIC_EVENT_COUNT_PER_HUB):
        j = (idx + k * n) % len(pool) if pool else None
        if j is not None:
            picked.append(pool[j])
    return picked


def static_cards(hub: str, now: datetime | None = None, today: date | None = None) -> list[dict]:
    """허브의 정적 믹스 카드 3장 → [{href, tag, title, cta}]."""
    now = now or _now_kst()
    today = today or now.date()
    ref = hub
    cards: list[dict] = []
    for eid, tag, title, cta in _static_events_for_hub(hub, now, today):
        cards.append({"href": f"/e/{eid}/?ref={ref}", "tag": tag, "title": title, "cta": cta})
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


def mix_pool(hub: str, now: datetime | None = None, today: date | None = None) -> tuple[list[list[str]], list[list]]:
    """방문자 랜덤 풀 → (이벤트 후보들, [[카테고리, [항목...]], ...] — 현재 허브 제외)."""
    now = now or _now_kst()
    today = today or now.date()
    events = [
        [f"/e/{eid}/?ref={hub}", tag, title, cta]
        for eid, tag, title, cta in _event_cards(EVENT_POOL_SIZE, now, today)
    ]
    hubs: list[list] = []
    for cat in OTHER_HUB_CATS:
        if cat == hub:
            continue
        items = [[f"{path}?ref={hub}", tag, title, cta] for path, tag, title, cta in _other_hub_items(cat, now, today)]
        if items:
            hubs.append([cat, items])
    return events, hubs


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


def assert_mix(text: str, hub: str, label: str, list_page: bool = False) -> None:
    """허브 목록·상세 페이지의 믹스 카드 3장 + 무작위 풀 스크립트 + 옛 CTA/hub-loop 잔존 0건 검증."""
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


def mix_script(hub: str) -> str:
    """페이지 로드 시 믹스 카드 3장을 '서로 다른 이벤트 2건 + 현재 허브를 제외한 다른 허브 1곳'으로
    무작위 교체하는 인라인 스크립트(중복 카테고리 금지 · `?ref=<hub>` 유지).
    JS 미실행 크롤러는 정적 3장을 그대로 본다."""
    events, hubs = mix_pool(hub)
    ev_js = json.dumps(events, ensure_ascii=False).replace("</", "<\\/")
    hub_js = json.dumps(hubs, ensure_ascii=False).replace("</", "<\\/")
    return (
        "<script>\n"
        "(function(){\n"
        f"  var EV={ev_js};\n"
        f"  var HUB={hub_js};\n"
        "  try{\n"
        "    var rows=document.querySelectorAll('.mix .mix-row');\n"
        "    if(rows.length!==3||EV.length<2||!HUB.length)return;\n"
        "    function pick(a){return a[Math.floor(Math.random()*a.length)];}\n"
        "    function shuf(a){var b=a.slice();for(var i=b.length-1;i>0;i--){var j=Math.floor(Math.random()*(i+1));var t=b[i];b[i]=b[j];b[j]=t;}return b;}\n"
        "    function put(el,it){if(!el||!it)return;el.setAttribute('href',it[0]);el.setAttribute('aria-label',it[1]+' — '+it[2]);"
        "var t=el.querySelector('.mix-tag'),ti=el.querySelector('.mix-title'),c=el.querySelector('.mix-cta');"
        "if(t)t.textContent=it[1];if(ti)ti.textContent=it[2];if(c)c.textContent=it[3];}\n"
        "    var evs=shuf(EV).slice(0,2);\n"
        "    var hg=pick(HUB), hi=pick(hg[1]);\n"
        "    put(rows[0],evs[0]); put(rows[1],evs[1]); put(rows[2],hi);\n"
        "  }catch(e){}\n"
        "})();\n"
        "</script>"
    )
