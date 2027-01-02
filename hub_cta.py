#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""전 페이지 하단 공용 부품 — 2026-12-29 하단 믹스 꼬리물기 3장(B안) + 무로그인 전용 이벤트 선정 규칙.

적용 범위(2026-12-29 '전부 B안으로 싹 통일'):
  · 허브 8종(/food/·/cafe/·/issue/·/trend/·/quiz/·/deal/·/saju/·/lotto/) 목록·상세 68페이지 — ref=<hub>
  · /e/{id}/ 이벤트 상세 전체 — ref=ev · exclude_event_id=<보고 있는 이벤트 id>(자기 자신 제외)
  · 허브 90일 아카이브 지난 회차 상세 — ref=<hub> · seed=<slug>(페이지마다 다른 허브 1곳)
  · /faq/ — ref=faq · seed="faq"
  · /hot/ — ref=hot · exclude_event_ids=<그 페이지 10줄 목록에 이미 보이는 이벤트 id들>(중복 추천 방지)

1) 각 페이지 하단의 '지금 같이 많이 보는 것' 믹스 카드 3장
   (build_*.py·build_interactive.py·build_seo.py·build_faq.py·hub_archive.py가 hub_cta.mix_html(ref, ...)로 삽입).
   - 정적 HTML 기본 3장 =
     · 슬롯 1: 마감 1순위 무로그인 이벤트(오늘 마감 → 가장 임박한 마감).
     · 슬롯 2: 오늘 마감이 아닌 여유 있는 무로그인 이벤트를 허브마다 중복 없이 다양하게 배분
       (카테고리 라운드로빈 · 당첨 인원 많은 순 · 최신 등록순).
     · 슬롯 3: 다른 허브 1곳(8개 허브 정적 순환 배정: food→saju, cafe→lotto, issue→quiz, trend→deal,
       quiz→food, deal→cafe, saju→issue, lotto→trend).
   - 카드 배지 = 맨 앞 `이벤트 · ` 꼭지 + 실측 숫자만 쓰는 '숫자·긴급도 훅'(2026-12-29 3차 튜닝 · events.json 필드 그대로):
     · 모든 이벤트 카드(정적 슬롯 1·2 + JS 풀 SOON·DIVERSE) 배지는 `이벤트 · `로 시작한다.
       예: `이벤트 · 오늘 18시 마감 · 100명` / `이벤트 · D-2 · 3,320명` / `이벤트 · 기프티콘 · 100명`.
     · 오늘 마감: deadline_time이 있으면 `오늘 18시 마감`(정각) / `오늘 23:59 마감`, 없으면 `오늘 마감`.
     · 여유 마감: 남은 7일 이내는 `D-2` 같은 남은 일수, 그보다 여유 있으면 유형
       (`기프티콘` / `무로그인` / `무료` — `무료 이벤트`는 꼭지와 겹치지 않게 `무료`로만: `이벤트 · 무료 · 300명`).
     · 당첨 인원: events.json `winners`에 숫자가 있을 때만 ` · 300명` / ` · 3,320명` 결합
       (`미표기`·`추첨`처럼 숫자가 없으면 붙이지 않는다 — reward 금액 등을 인원으로 지어내지 않음).
     · 길이 상한 28자(390px 모바일 한 줄) — 넘을 때만 `오늘 N시 마감` → `오늘 N시`로 축약(`이벤트 · 오늘 18시 · 100명`).
     · 슬롯 3(다른 허브 1곳)은 기존 배지 그대로(퀴즈 정답 비노출).
   - 「본 건 빼기」 브라우저 메모리(2026-12-29 2차 튜닝 ② · localStorage 키 `pp_mix_seen_v1`):
     · 페이지 로드 시 현재 페이지 key(`/e/<id>/`면 이벤트 id, 허브·아카이브면 허브 key)를,
       `.mix-row` 클릭 시 그 카드가 가리키는 대상(이벤트 id 또는 허브 key)을 바로 `seen`에 기록
       (최신 40건 · ts 24시간 TTL · try/catch로 사생활 보호 모드·차단 브라우저에서도 에러 0).
     · SOON·DIVERSE·HUB 풀에서 `seen`에 없는 항목을 최우선으로 고르고, 미열람 항목이 다 떨어지면
       해당 풀 전체로 자연스럽게 폴백(현재 페이지 자기 자신·현재 3장 내 중복 금지 규칙은 그대로).
     · 검색 봇/JS 미실행 환경에는 기존 정적 HTML 3장이 그대로 노출된다.
   - 이벤트 후보는 **진행 중(마감 전) + 무로그인(events.json `how == "무로그인"`)만** 사용한다(엄격 필터).
   - 세 카드 모두 실제 존재하는 링크로, 크롤러·JS 미실행 환경에서도 그대로 노출된다(SEO 정적 링크 100%).
     · 이벤트 카드(슬롯 1·2)는 개별 이벤트 `/e/<id>/?ref=<hub>`(바로 응모).
     · 다른 허브 카드(슬롯 3·JS HUB 풀)는 2026-12-29 4차부터 개별 상세(`/<hub>/<slug>/`) 대신
       **TOP 10 전체 목록** `/food/?ref=<hub>` · `/cafe/?ref=<hub>` · `/issue/?ref=<hub>` · `/trend/?ref=<hub>` ·
       `/quiz/?ref=<hub>` · `/deal/?ref=<hub>` · `/saju/?ref=<hub>` · `/lotto/?ref=<hub>`로 보낸다.
       제목은 각 허브 페이지의 원래 타이틀 그대로 — `오늘의 맛집 TOP 10` · `오늘의 카페·빵집 TOP 10` ·
       `실시간 이슈 TOP 10` · `실시간 검색어 TOP 10` · `오늘의 퀴즈 정답 TOP 10` · `오늘의 특가 · 1+1 TOP 10` ·
       `오늘의 사주` · `사주 로또번호` (2026-12-29 5차: 개별 항목명 + ` 외 TOP 10` 접미사 제거).
   - 퀴즈 카드는 정답을 절대 노출하지 않는다 — 제목은 허브 타이틀 `오늘의 퀴즈 정답 TOP 10`만 쓰고,
     quiz.json 정답 문자열이 제목에 겹치면 빌드 검증에서 막는다.
   - 빌드 시점에 events.json·quiz.json·deal.json·food.json·cafe.json·issue.json·trend.json을
     읽어 주입하므로 07:00·17:00 정기 빌드마다 최신 실제 항목으로 자동 갱신된다(추가 서버/API 비용 0).
   - 페이지 로드 시 인라인 스크립트가 '마감 임박 무로그인 풀(SOON) 1건 + 다양한 여유 무로그인 풀(DIVERSE) 1건
     + 다른 허브 1곳'을 무작위로 골라 바꿔치기한다(이벤트 중복 금지 · `?ref=<ref>` 유지).
   - 허브 8종이 아닌 ref(ev·faq·hot·아카이브 slug)는 정적 슬롯 2·3을 안정 해시(seed)로 배정해
     페이지마다 다른 무로그인 이벤트·다른 허브가 골고루 걸리게 한다(같은 seed = 항상 같은 결과).
   - exclude_event_id(단일)/exclude_event_ids(복수)에 넣은 이벤트는 정적 슬롯 1·2와 JS 풀(SOON·DIVERSE)
     어디에도 나오지 않는다(이벤트 상세 = 자기 자신 제외, /hot/ = 목록 중복 제외).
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
# 여유 마감 이벤트를 `D-N` 남은 일수 훅으로 보여 줄 최대 일수(그보다 여유 있으면 유형 배지)
DDAY_HOOK_MAX_DAYS = 7
# 이벤트 카드 배지 맨 앞 꼭지(2026-12-29 3차 — 루프 이벤트 카드 모두 '이벤트' 표시)
EVENT_TAG_PREFIX = "이벤트 · "
# 배지 길이 상한(390px 모바일 한 줄) — 넘으면 빌드 실패(꼭지 '이벤트 · ' 7자 포함)
MAX_TAG_CHARS = 28
# 「본 건 빼기」 localStorage 키(JS 안에서도 같은 문자열을 쓴다)
SEEN_STORAGE_KEY = "pp_mix_seen_v1"

# ── 믹스 꼬리물기 3장 (B안) ──────────────────────────────────────────────────
MIX_CSS = """
  .mix { display: flex; flex-direction: column; }
  .mix-head { margin: 0 2px 7px; font-size: 12px; font-weight: 800; line-height: 1.45; color: var(--quiet); }
  .mix-list { display: flex; flex-direction: column; gap: 7px; }
  .mix-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-width: 0; padding: 11px 13px; background: var(--card); border: 1px solid var(--line); border-radius: 13px; color: var(--text); text-decoration: none; transition: border-color 140ms ease, transform 120ms ease-out; }
  .mix-row:hover { border-color: #E3E2DF; }
  .mix-row:active { transform: scale(.99); }
  .mix-row:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .mix-main { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; align-items: flex-start; }
  .mix-tag { display: inline-block; margin-bottom: 3px; padding: 1.5px 6px; border-radius: 6px; background: var(--accent-soft); color: var(--accent-ink); font-size: 10.5px; font-weight: 800; line-height: 1.45; }
  .mix-title { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; font-size: 13.5px; font-weight: 700; line-height: 1.35; word-break: keep-all; }
  .mix-cta { flex: none; font-size: 12px; font-weight: 800; color: var(--accent-ink); white-space: nowrap; }
  @media (prefers-reduced-motion: reduce) { .mix-row { transition: none; } }
"""


# ── AEO 2줄 Q&A 요약 박스 — 허브 8종(/food/·/cafe/·/quiz/·/deal/·/issue/·/trend/·/saju/·/lotto/) 상단 컴팩트 ──
# 스타일·구조는 build_seo.py 랜딩 1페이지의 .aeo-qa(giftcard·naverpay·no-login·survey · 2026-12-30 c8ca651)와 같다.
# 허브 페이지는 각 build_*.py가 만들며, 상단(hero 아래·목록 위)에 2줄만 둔다 — 스크롤 없이 아래 목록이 바로 보이게.
AEO_QA_CSS = """  /* AEO 2줄 Q&A 요약 — 허브 상단 컴팩트 박스 (랜딩 .aeo-qa와 같은 스타일) */
  .aeo-qa { background: var(--card); border-radius: var(--radius-card); padding: 12px 16px 13px; display: grid; gap: 4px; }
  .aeo-qa p { font-size: 13px; line-height: 1.55; color: var(--quiet); }
  .aeo-qa strong { color: var(--text); font-weight: 700; }
  .aeo-qa .aeo-q { color: var(--text); font-weight: 800; }
"""


def aeo_qa_html(qas) -> str:
    """(질문, 답) 2개를 허브 상단 .aeo-qa 박스 HTML로 — 질문은 esc, 답은 이미 esc·<strong> 강조가 들어간 HTML 조각."""
    if not qas:
        return ""
    lines = "\n".join(
        f'  <p><strong class="aeo-q">Q.</strong> {_esc(q)} <strong>A.</strong> {a}' for q, a in qas
    )
    return f'<section class="aeo-qa" aria-label="핵심 질문·답변 요약">\n{lines}\n</section>'


def assert_aeo_qa(text: str, label: str, before: str) -> None:
    """허브 상단 .aeo-qa 2줄 요약 — 질문 2개·목록/폼보다 위에 있어야 한다(빌드가 조용히 빠뜨리지 않게)."""
    if 'class="aeo-qa"' not in text or text.count('class="aeo-q"') != 2:
        raise SystemExit(f"[검증 실패] {label}: AEO 2줄 Q&A 요약(.aeo-qa)이 2줄로 있지 않습니다.")
    pos = text.find('class="aeo-qa"')
    pos_before = text.find(before)
    if pos_before < 0 or pos > pos_before:
        raise SystemExit(f"[검증 실패] {label}: AEO Q&A 요약이 목록({before}) 위에 있지 않습니다.")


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


def _hash_ref(value: str) -> int:
    """빌드마다 같은 결과가 나오는 안정 해시(FNV-1a 32bit — Python hash()는 실행마다 달라짐)."""
    h = 2166136261
    for b in str(value).encode("utf-8"):
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return h


def _normalize_excludes(exclude_event_id=None, exclude_event_ids=None) -> frozenset[str]:
    """제외할 이벤트 id 집합 — 단일(exclude_event_id) + 복수(exclude_event_ids) 모두 지원."""
    out: set[str] = set()
    if exclude_event_id not in (None, ""):
        out.add(str(exclude_event_id))
    for eid in (exclude_event_ids or ()):
        if eid not in (None, ""):
            out.add(str(eid))
    return frozenset(out)


def _resolve_seed(seed, exclude_event_id=None) -> str | None:
    """비허브 ref(ev·faq·hot·아카이브 slug)의 정적 슬롯 배정 씨앗 — 없으면 이벤트 id를 쓴다."""
    if seed is not None and str(seed) != "":
        return str(seed)
    if exclude_event_id not in (None, ""):
        return str(exclude_event_id)
    return None


def _recency(ev: dict) -> int:
    """최신 등록 순 — ev-1234 형식 id의 숫자(클수록 나중에 등록)."""
    m = re.fullmatch(r"ev-(\d+)", str(ev.get("id") or ""))
    return int(m.group(1)) if m else 0


def _deadline_time_str(ev: dict) -> str:
    """events.json `deadline_time`이 실제 HH:MM일 때만 돌려준다(없으면 "")."""
    t = str(ev.get("deadline_time") or "").strip()
    return t if re.fullmatch(r"\d{2}:\d{2}", t) else ""


def _winners_badge(ev: dict) -> str:
    """배지용 당첨 인원 숫자 — events.json `winners` 필드에 실제 숫자가 있을 때만(예: `3,320명`).

    `미표기`·`추첨`처럼 숫자가 없으면 빈 문자열. reward의 금액(5만원 등)을 인원으로 오인하지 않도록
    winners 필드만 본다(지어낸 숫자 0).
    """
    m = re.search(r"\d+", str(ev.get("winners") or "").replace(",", ""))
    if not m:
        return ""
    n = int(m.group(0))
    if n <= 0:
        return ""
    return f"{n:,}명"


def _event_tag(row: dict) -> str:
    """이벤트 카드 배지 — `이벤트 · ` 꼭지 + 실측 숫자만 쓰는 숫자·긴급도 훅(2026-12-29 3차 튜닝).

    · 꼭지: 모든 이벤트 카드 배지 맨 앞에 `이벤트 · `.
    · 오늘 마감: deadline_time이 있으면 `오늘 18시 마감`(정각) / `오늘 23:59 마감`, 없으면 `오늘 마감`.
    · 여유 마감: 남은 7일 이내는 `D-2` 남은 일수, 그보다 여유 있으면 유형(`기프티콘`/`무로그인`/`무료`).
    · 당첨 인원: winners에 숫자가 검증될 때만 ` · 300명` / ` · 3,320명` 결합.
    · 길이 상한(28자)을 넘을 때만 `오늘 N시 마감` → `오늘 N시`로 축약하고, 그래도 넘으면 인원을 뺀다.
    """
    if row["today_close"]:
        t = row.get("dl_time") or ""
        if t:
            hh, mm = t.split(":")
            base = f"오늘 {int(hh)}시 마감" if mm == "00" else f"오늘 {hh}:{mm} 마감"
        else:
            base = "오늘 마감"
    elif 1 <= row["days_left"] <= DDAY_HOOK_MAX_DAYS:
        base = f"D-{row['days_left']}"
    elif row["cat"] == "giftcard":
        base = "기프티콘"
    elif row["cat"] == "point":
        base = "무로그인"
    else:
        # '무료 이벤트'를 그대로 쓰면 `이벤트 · 무료 이벤트 · 300명`처럼 '이벤트'가 겹친다 → '무료'로만.
        base = "무료"
    w = _winners_badge(row["ev"])
    tag = f"{EVENT_TAG_PREFIX}{base} · {w}" if w else f"{EVENT_TAG_PREFIX}{base}"
    if len(tag) > MAX_TAG_CHARS and base.endswith(" 마감"):
        # 너무 길 때만 자연스럽게 축약: `이벤트 · 오늘 18시 마감 · 100명` → `이벤트 · 오늘 18시 · 100명`
        base = base[: -len(" 마감")]
        tag = f"{EVENT_TAG_PREFIX}{base} · {w}" if w else f"{EVENT_TAG_PREFIX}{base}"
    if len(tag) > MAX_TAG_CHARS and w:
        tag = f"{EVENT_TAG_PREFIX}{base}"
    if len(tag) > MAX_TAG_CHARS:
        raise SystemExit(f"[검증 실패] hub_cta: 배지가 {MAX_TAG_CHARS}자를 넘습니다({len(tag)}자): {tag!r}")
    return tag


def _no_login_events(now: datetime, exclude_ids: frozenset[str] = frozenset()) -> list[dict]:
    """진행 중(마감 전) + 무로그인(how == '무로그인') 이벤트만 추린다(exclude_ids 제외)."""
    today = now.date()
    out: list[dict] = []
    for ev in (_load_json("events.json").get("events") or []):
        if not isinstance(ev, dict) or not ev.get("id") or not ev.get("title"):
            continue
        if str(ev["id"]) in exclude_ids:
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
            "days_left": (dl.date() - today).days,
            "dl_time": _deadline_time_str(ev),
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


def _event_card(row: dict, ref: str) -> dict:
    ev = row["ev"]
    return {
        "href": f"/e/{row['id']}/?ref={ref}",
        "tag": _event_tag(row),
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


# 다른 허브 카드(정적 슬롯 3 + JS HUB 풀) — 각 허브 페이지의 원래 타이틀 그대로 · 목록 루트로 이동.
# (path, tag, title, cta) — 배지는 제목과 겹치지 않게 짧은 꼭지로 둔다(2026-12-29 5차).
OTHER_HUB_CARDS = {
    "food": ("/food/", "큐레이션", "오늘의 맛집 TOP 10", "보기 ›"),
    "cafe": ("/cafe/", "큐레이션", "오늘의 카페·빵집 TOP 10", "보기 ›"),
    "issue": ("/issue/", "화제", "실시간 이슈 TOP 10", "보기 ›"),
    "trend": ("/trend/", "인기", "실시간 검색어 TOP 10", "보기 ›"),
    "quiz": ("/quiz/", "풀이", "오늘의 퀴즈 정답 TOP 10", "정답 보기 ›"),
    "deal": ("/deal/", "할인", "오늘의 특가 · 1+1 TOP 10", "확인 ›"),
    "saju": ("/saju/", "운세", "오늘의 사주", "보기 ›"),
    "lotto": ("/lotto/", "행운 번호", "사주 로또번호", "뽑기 ›"),
}


def _other_hub_items(cat: str, now: datetime, today: date) -> list[tuple[str, str, str, str]]:
    """다른 허브 카테고리 후보 → [(path, tag, title, cta)] (path는 TOP 10 전체 목록 루트, ref는 호출부에서 붙임).

    2026-12-29 4차: TOP 10 허브 카드는 개별 상세(`/<hub>/<slug>/`)가 아니라
    TOP 10 전체 목록(`/<hub>/`)으로 보낸다.
    5차: 개별 항목명 + ` 외 TOP 10`을 빼고 각 허브 페이지의 원래 타이틀 그대로 쓴다.
    """
    card = OTHER_HUB_CARDS.get(cat)
    return [card] if card else []


OTHER_HUB_CATS = ("quiz", "deal", "food", "cafe", "issue", "trend", "saju", "lotto")


def other_hub_for(hub: str, seed: str | None = None) -> str:
    """정적 3번째 카드(다른 허브 1곳)로 걸 허브 키.

    - seed가 없는 허브 8종: MIX_STATIC_HUB 고정 순환(food→saju, cafe→lotto, … lotto→trend).
    - seed가 있는 페이지(이벤트 상세=이벤트 id · 아카이브 상세=slug)와 그 외 ref(faq·hot):
      seed(또는 ref 문자열)의 안정 해시로 8개 허브에 고르게 분산한다(같은 seed = 항상 같은 허브).
    """
    if seed is None and hub in MIX_STATIC_HUB:
        return MIX_STATIC_HUB[hub]
    return OTHER_HUB_CATS[_hash_ref(f"hub-loop:{seed if seed is not None else hub}") % len(OTHER_HUB_CATS)]


def _slot2_index(hub: str, seed: str | None, n: int) -> int:
    """정적 2번째 카드(다양한 무로그인 이벤트)로 걸 diverse 풀 인덱스."""
    if seed is None and hub in HUB_ORDER:
        return HUB_ORDER.index(hub) % n
    return _hash_ref(f"mix:{seed if seed is not None else hub}") % n


def static_cards(
    hub: str,
    now: datetime | None = None,
    today: date | None = None,
    exclude_event_id: str | None = None,
    exclude_event_ids=None,
    seed: str | None = None,
) -> list[dict]:
    """정적 믹스 카드 3장 → [{href, tag, title, cta}].

    슬롯 1 = 마감 1순위 무로그인 이벤트(오늘 마감 → 가장 임박한 마감)
    슬롯 2 = 허브별로(비허브 ref는 seed 해시로) 중복 없이 돌아가는 다양한 무로그인 이벤트(오늘 마감 아님)
    슬롯 3 = 다른 허브 1곳
    exclude_event_id / exclude_event_ids 로 지정한 이벤트는 슬롯 1·2에서 빠진다(자기 자신·목록 중복 제외).
    """
    now = now or _now_kst()
    today = today or now.date()
    ref = hub
    seed = _resolve_seed(seed, exclude_event_id)
    excl = _normalize_excludes(exclude_event_id, exclude_event_ids)
    rows = _no_login_events(now, excl)
    soon, diverse = _mix_pools(rows)
    if not soon or not diverse:
        raise SystemExit(f"[검증 실패] hub_cta: {hub} 허브에 넣을 진행 중 무로그인 이벤트가 부족합니다.")
    cards: list[dict] = [
        _event_card(soon[0], ref),
        _event_card(diverse[_slot2_index(hub, seed, len(diverse))], ref),
    ]
    other = other_hub_for(hub, seed)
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


def mix_html(
    hub: str,
    now: datetime | None = None,
    today: date | None = None,
    exclude_event_id: str | None = None,
    exclude_event_ids=None,
    seed: str | None = None,
) -> str:
    """하단 '지금 같이 많이 보는 것' 정적 3장 (실데이터 링크 3개)."""
    cards = static_cards(
        hub, now=now, today=today,
        exclude_event_id=exclude_event_id, exclude_event_ids=exclude_event_ids, seed=seed,
    )
    rows = "\n".join(_row_html(c) for c in cards)
    return (
        f'<section class="mix" aria-label="{MIX_HEAD}">\n'
        f'  <p class="mix-head">{MIX_HEAD}</p>\n'
        '  <div class="mix-list">\n'
        f"{rows}\n"
        "  </div>\n"
        "</section>\n"
    )


def _js_item(card: dict) -> list[str]:
    return [card["href"], card["tag"], card["title"], card["cta"]]


def mix_pool(
    hub: str,
    now: datetime | None = None,
    today: date | None = None,
    exclude_event_id: str | None = None,
    exclude_event_ids=None,
) -> tuple[list[list[str]], list[list[str]], list[list]]:
    """방문자 랜덤 풀 → (soon, diverse, hubs).

    - soon   : 마감 임박 무로그인 이벤트(오늘 마감 먼저, 마감 이른 순)
    - diverse: 오늘 마감·soon을 뺀 다양한 여유 무로그인 이벤트(카테고리 라운드로빈)
    - hubs   : 현재 허브를 제외한 나머지 7개 허브의 항목 [[카테고리, [항목...]], ...]
               (허브 8종이 아닌 ref=ev·faq·hot은 8개 허브 전부)
    exclude_event_id / exclude_event_ids 로 지정한 이벤트는 두 풀 모두에서 빠진다.
    """
    now = now or _now_kst()
    today = today or now.date()
    excl = _normalize_excludes(exclude_event_id, exclude_event_ids)
    rows = _no_login_events(now, excl)
    soon, diverse = _mix_pools(rows)
    soon_js = [_js_item(_event_card(r, hub)) for r in soon]
    diverse_js = [_js_item(_event_card(r, hub)) for r in diverse]
    hubs: list[list] = []
    for cat in OTHER_HUB_CATS:
        if cat == hub:
            continue
        items = [[f"{path}?ref={hub}", tag, title, cta] for path, tag, title, cta in _other_hub_items(cat, now, today)]
        if items:
            hubs.append([cat, items])
    return soon_js, diverse_js, hubs


def assert_no_quiz_leak(text: str, label: str) -> None:
    """믹스 카드(정적 HTML + JS 풀)의 퀴즈 항목 제목에 정답이 새어 나오지 않았는지 검사.

    2026-12-29 4차부터 퀴즈 카드 링크는 TOP 10 전체 목록(`/quiz/?ref=<hub>`)이라 제목만으로 검사한다.
    """
    items = _load_json("quiz.json").get("items") or []
    static_re = r'href="/quiz/\?ref=[a-z]+" aria-label="[^"]*">.*?<span class="mix-title">(.*?)</span>'
    for m in re.finditer(static_re, text, re.S):
        title = html.unescape(m.group(1))
        for it in items:
            if _quiz_leaks_answer(it, title):
                raise SystemExit(f"[검증 실패] {label}: 퀴즈 카드에 정답이 노출됐습니다({it.get('slug')}).")
    js_re = r'\["/quiz/\?ref=[a-z]+",\s*"오늘의 퀴즈",\s*"((?:[^"\\]|\\.)*)"'
    for m in re.finditer(js_re, text):
        try:
            title = json.loads('"' + m.group(1) + '"')
        except ValueError:
            title = m.group(1)
        for it in items:
            if _quiz_leaks_answer(it, title):
                raise SystemExit(f"[검증 실패] {label}: JS 풀의 퀴즈 카드에 정답이 노출됐습니다({it.get('slug')}).")


def _event_map() -> dict[str, dict]:
    return {
        str(ev.get("id")): ev
        for ev in (_load_json("events.json").get("events") or [])
        if isinstance(ev, dict) and ev.get("id")
    }


def assert_no_login_mix(
    hub: str,
    label: str,
    exclude_event_id: str | None = None,
    exclude_event_ids=None,
    seed: str | None = None,
) -> None:
    """믹스 카드(정적 HTML 이벤트 2장 + JS 랜덤 풀)의 이벤트가 전부 진행 중 무로그인(how == '무로그인')인지,
    정적 이벤트 2장이 서로 다른 이벤트인지, 제외한 이벤트(자기 자신·목록 중복)가 섞이지 않았는지 검사한다."""
    evmap = _event_map()
    expected = mix_html(hub, exclude_event_id=exclude_event_id, exclude_event_ids=exclude_event_ids, seed=seed)
    script = mix_script(hub, exclude_event_id=exclude_event_id, exclude_event_ids=exclude_event_ids)
    static_ids = re.findall(r'<a class="mix-row" href="/e/([^/"]+)/\?ref=[a-z]+"', expected)
    pool_ids = re.findall(r'"/e/([^/"]+)/\?ref=[a-z]+"', script)
    excl = _normalize_excludes(exclude_event_id, exclude_event_ids)
    if len(static_ids) != 2:
        raise SystemExit(f"[검증 실패] {label}: 정적 믹스 이벤트 카드가 2장이 아닙니다({static_ids}).")
    if len(set(static_ids)) != len(static_ids):
        raise SystemExit(f"[검증 실패] {label}: 정적 믹스 이벤트 카드 2장이 같은 이벤트입니다({static_ids}).")
    if not pool_ids:
        raise SystemExit(f"[검증 실패] {label}: JS 랜덤 풀에 무로그인 이벤트가 없습니다.")
    if len(set(pool_ids)) != len(pool_ids):
        raise SystemExit(f"[검증 실패] {label}: JS 랜덤 풀에 같은 이벤트가 중복으로 들어 있습니다.")
    for eid in static_ids + pool_ids:
        if eid in excl:
            raise SystemExit(f"[검증 실패] {label}: 믹스 카드에 제외해야 할 이벤트({eid})가 들어 있습니다.")
        ev = evmap.get(eid)
        if ev is None:
            raise SystemExit(f"[검증 실패] {label}: 믹스 이벤트({eid})가 events.json에 없습니다.")
        if not _is_no_login(ev):
            raise SystemExit(f"[검증 실패] {label}: 믹스 이벤트({eid})가 무로그인이 아닙니다(how={ev.get('how')!r}).")
        dl = _parse_deadline(ev)
        if dl is None or dl.date() < _now_kst().date():
            raise SystemExit(f"[검증 실패] {label}: 믹스 이벤트({eid})가 이미 마감됐습니다(deadline={ev.get('deadline')!r}).")


def assert_mix(
    text: str,
    hub: str,
    label: str,
    list_page: bool = False,
    exclude_event_id: str | None = None,
    exclude_event_ids=None,
    seed: str | None = None,
) -> None:
    """페이지 하단 믹스 카드 3장 + 무작위 풀 스크립트 + 무로그인 이벤트 100% + 옛 CTA/hub-loop 잔존 0건 검증."""
    expected_html = mix_html(hub, exclude_event_id=exclude_event_id, exclude_event_ids=exclude_event_ids, seed=seed)
    expected_script = mix_script(hub, exclude_event_id=exclude_event_id, exclude_event_ids=exclude_event_ids)
    if text.count('<section class="mix"') != 1 or expected_html not in text:
        raise SystemExit(f"[검증 실패] {label}: 하단 '지금 같이 많이 보는 것' 믹스 카드 3장이 아닙니다.")
    if expected_script not in text:
        raise SystemExit(f"[검증 실패] {label}: 믹스 카드 무작위 풀 스크립트가 없습니다.")
    for stale in (
        '<section class="cta"',
        'class="hub-loop',
        'class="cta-btn"',
        'class="cta-text"',
        '이런 것도 구경해 보세요',
        '로그인 없이 바로 참여할 수 있는 이벤트',
    ):
        if stale in text:
            raise SystemExit(f"[검증 실패] {label}: 옛 하단 CTA·허브 블록({stale})이 남아 있습니다.")
    if list_page:
        pos_mix = text.find('<section class="mix"')
        pos_foot = text.find('<footer class="foot">')
        if not (0 <= pos_mix < pos_foot):
            raise SystemExit(f"[검증 실패] {label}: 하단 순서가 믹스 카드 → 푸터가 아닙니다.")
    assert_no_quiz_leak(text, label)
    assert_no_login_mix(hub, label, exclude_event_id=exclude_event_id, exclude_event_ids=exclude_event_ids, seed=seed)


def mix_script(
    hub: str,
    now: datetime | None = None,
    today: date | None = None,
    exclude_event_id: str | None = None,
    exclude_event_ids=None,
) -> str:
    """페이지 로드 시 믹스 카드 3장을 '마감 임박 무로그인 1건 + 다양한 여유 무로그인 1건
    + 다른 허브 1곳'으로 무작위 교체하는 인라인 스크립트
    (이벤트 중복 금지 · `?ref=<ref>` 유지). JS 미실행 크롤러는 정적 3장을 그대로 본다.

    + 2026-12-29 2차 튜닝 ② 「본 건 빼기」 메모리(localStorage 키 `pp_mix_seen_v1` · 최신 40건 · 24시간 TTL):
      · 페이지 로드 시 현재 페이지 key(ev 상세=이벤트 id · 허브/아카이브=허브 key)를 `seen`에 기록
      · `.mix-row` 클릭 시 그 카드의 대상(이벤트 id 또는 허브 key)을 즉시 `seen`에 기록
      · SOON·DIVERSE·HUB 풀에서 `seen`에 없는 항목을 최우선으로 고르고, 다 떨어지면 풀 전체로 폴백
      · try/catch로 감싸 사생활 보호 모드·localStorage 차단 브라우저에서도 에러가 나지 않는다(메모리 내 폴백).
    """
    soon, diverse, hubs = mix_pool(hub, now=now, today=today, exclude_event_id=exclude_event_id, exclude_event_ids=exclude_event_ids)
    soon_js = json.dumps(soon, ensure_ascii=False).replace("</", "<\\/")
    div_js = json.dumps(diverse, ensure_ascii=False).replace("</", "<\\/")
    hub_js = json.dumps(hubs, ensure_ascii=False).replace("</", "<\\/")
    # 현재 페이지 key — /e/<id>/면 이벤트 id, 허브(·아카이브)면 허브 key, 그 외(faq·hot)는 null
    if hub == "ev" and exclude_event_id not in (None, ""):
        cur_js = json.dumps(str(exclude_event_id), ensure_ascii=False).replace("</", "<\\/")
    elif hub in OTHER_HUB_CATS:
        cur_js = json.dumps(hub, ensure_ascii=False)
    else:
        cur_js = "null"
    return (
        "<script>\n"
        "(function(){\n"
        f"  var SOON={soon_js};\n"
        f"  var DIVERSE={div_js};\n"
        f"  var HUB={hub_js};\n"
        f"  var CUR={cur_js};\n"
        "  try{\n"
        "    var rows=document.querySelectorAll('.mix .mix-row');\n"
        "    if(rows.length!==3||!SOON.length||!DIVERSE.length||!HUB.length)return;\n"
        f"    var K='{SEEN_STORAGE_KEY}',TTL=86400000,MAX=40,seen={{}};\n"
        "    try{\n"
        "      var raw=JSON.parse(localStorage.getItem(K)||'{}');\n"
        "      if(!raw||typeof raw!=='object')raw={};\n"
        "      var t0=Date.now();\n"
        "      for(var sk in raw){if(Object.prototype.hasOwnProperty.call(raw,sk)&&typeof raw[sk]==='number'&&raw[sk]<=t0&&t0-raw[sk]<TTL)seen[sk]=raw[sk];}\n"
        "    }catch(e){}\n"
        "    function mark(k){\n"
        "      if(!k)return;\n"
        "      try{\n"
        "        seen[k]=Date.now();\n"
        "        var ks=Object.keys(seen);\n"
        "        if(ks.length>MAX){ks.sort(function(a,b){return seen[a]-seen[b];});for(var i=0;i<ks.length-MAX;i++)delete seen[ks[i]];}\n"
        "        var out={};for(var j=0;j<ks.length;j++){if(seen[ks[j]])out[ks[j]]=seen[ks[j]];}\n"
        "        localStorage.setItem(K,JSON.stringify(out));\n"
        "      }catch(e){}\n"
        "    }\n"
        "    function evId(u){var m=/^\\/e\\/([^\\/]+)\\//.exec(u||'');return m?m[1]:null;}\n"
        "    function hubOf(u){var m=/^\\/(quiz|deal|food|cafe|issue|trend|saju|lotto)\\//.exec(u||'');return m?m[1]:null;}\n"
        "    function keyOf(u){return evId(u)||hubOf(u);}\n"
        "    mark(CUR);\n"
        "    function pick(a){return a[Math.floor(Math.random()*a.length)];}\n"
        "    function fresh(a,f){var u=a.filter(function(x){return !seen[f(x)];});return u.length?u:a;}\n"
        "    function put(el,it){if(!el||!it)return;el.setAttribute('href',it[0]);el.setAttribute('aria-label',it[1]+' — '+it[2]);"
        "var t=el.querySelector('.mix-tag'),ti=el.querySelector('.mix-title'),c=el.querySelector('.mix-cta');"
        "if(t)t.textContent=it[1];if(ti)ti.textContent=it[2];if(c)c.textContent=it[3];}\n"
        "    var sa=fresh(SOON,function(x){return evId(x[0]);});\n"
        "    var da=fresh(DIVERSE,function(x){return evId(x[0]);});\n"
        "    var ha=fresh(HUB,function(g){return g[0];});\n"
        "    var a=pick(sa);\n"
        "    var dv=da.filter(function(x){return x[0]!==a[0];});\n"
        "    if(!dv.length)dv=DIVERSE;\n"
        "    var b=pick(dv);\n"
        "    var hg=pick(ha), hi=pick(hg[1]);\n"
        "    put(rows[0],a); put(rows[1],b); put(rows[2],hi);\n"
        "    for(var n=0;n<rows.length;n++){rows[n].addEventListener('click',function(){mark(keyOf(this.getAttribute('href')));});}\n"
        "  }catch(e){}\n"
        "})();\n"
        "</script>"
    )


# ────────────────────────────── 무료 알림 바텀시트 (H안 최종 · 2026-12-29) — 공개 HTML 전체 공용 ──────────────────────────────
# a4dfc5d에서 메인(/)에만 들어간 #ppAlertSheet를 모든 공개 HTML(랜딩 16종 · /guide/ · /answers/ · /hot/ ·
# /calendar/ · /about/ · /contact/ · /terms/ · /e/{id}/ · /ended/ · 콘텐츠 허브 6종 + 90일 아카이브 · /faq/ ·
# /saju/ · /lotto/ · /privacy · 404)에 공통 주입한다. 페이지를 새로 쓰는 모든 빌더가 hub_cta.inject_alert_sheet()를
# 거치므로 07:00·17:00 정기 재생성에도 누락되지 않는다.
#  - B안 중앙 팝업 카드(2026-12-29 사용자 B 선택): 딤 rgba(28,25,23,0.46) · 카드 #F7F6F3 · radius 24px · max-width 390px · 핸들 숨김 · color-scheme light
#  - 제목 '기프티콘 이벤트 5개, / 하루 두 번 보내드려요' · 부제 '로그인 없는 마감 임박 건만 골라 담아 드려요.'
#  - 칩: 오전 08:00 · 오후 18:00 · 대화 불가 · 조용함 (2026-12-29 19:38 사용자 최종 확정)
#  - 카카오톡 https://open.kakao.com/o/gN6ZyA3i · 텔레그램 https://t.me/peanutpick (공식 SVG · target=_blank rel=noopener noreferrer)
#  - 동일 도메인 1회 통제: localStorage pp_alert_sheet_hide_until(다음 자정 epoch ms) · sessionStorage pp_alert_sheet_seen(세션 내 1회)
#  - 첫 진입 페이지에서 0.4초 뒤 1회 자동 오픈. 헤더 '무료 알림'(#alertOpenBtn)은 메인(/)에만 있고, 없어도 자동 오픈은 안전하게 동작한다.
ALERT_HEAD_START = "<!-- PP_ALERT_SHEET_HEAD:START -->"
ALERT_HEAD_END = "<!-- PP_ALERT_SHEET_HEAD:END -->"
ALERT_BODY_START = "<!-- PP_ALERT_SHEET:START -->"
ALERT_BODY_END = "<!-- PP_ALERT_SHEET:END -->"

ALERT_KAKAO_URL = "https://open.kakao.com/o/gN6ZyA3i"
ALERT_TELEGRAM_URL = "https://t.me/peanutpick"
ALERT_CHIPS = ("오전 08:00", "오후 18:00", "대화 불가 · 조용함")
# 옛 시간 칩(07:05/17:00/08:30/18:30)이 남아 있으면 검증 실패
ALERT_OLD_CHIP_HTML = (
    ">오전 07:05<", ">오후 17:00<", ">오전 07:00<", ">오후 17:30<", ">오전 08:30<", ">오후 18:30<",
)
# 옛 문구(2026-12-29 이전 시안)가 남아 있으면 검증 실패
ALERT_OLD_COPY = (
    "매일 무로그인 알짜 5선",
    "놓치지 말고 받아 보세요",
    "오전·오후 하루 2번",
    "마감 임박 이벤트만",
    "중복 없이 조용히 보내드려요",
    "로그인 없는 알짜",
)

ALERT_SHEET_CSS = r"""  /* ── 무료 알림 팝업 카드 (B안 중앙 정렬 · 2026-12-29) ──
     라이트 고정 컬러(#F7F6F3 · #37352F · #FEE500 · #26A5E4) — 시스템 다크모드와 무관하게 시안 색 그대로. */
  .pp-alert-dim[hidden] { display: none !important; }
  .pp-alert-dim {
    position: fixed; inset: 0; z-index: 70;
    display: flex; align-items: center; justify-content: center;
    padding: 16px;
    background: rgba(28,25,23,0.46);
    opacity: 0; transition: opacity 200ms ease;
    overscroll-behavior: contain;
    color-scheme: light;
  }
  .pp-alert-dim.is-open { opacity: 1; }
  /* B안 · 화면 정중앙 팝업 카드(PC·모바일 공통) — popIn scale(.93)→1 */
  .pp-alert-sheet {
    width: 100%; max-width: 390px; margin: 0 auto;
    background: #F7F6F3; color: #37352F;
    border-radius: 24px;
    padding: 26px 24px 20px;
    text-align: center;
    box-shadow: 0 24px 60px rgba(0,0,0,0.28);
    transform: scale(0.93); opacity: 0;
    transition: transform 180ms ease-out, opacity 180ms ease-out;
  }
  .pp-alert-dim.is-open .pp-alert-sheet { transform: scale(1); opacity: 1; }
  .pp-alert-sheet:focus { outline: none; }
  .pp-alert-handle { display: none; width: 40px; height: 4px; border-radius: 999px; background: #E9E9E7; margin: 0 auto 18px; }
  .pp-alert-title { margin: 0; font-size: 19px; font-weight: 900; color: #37352F; letter-spacing: -0.02em; line-height: 1.3; }
  .pp-alert-sub { margin: 6px 0 0; font-size: 13px; color: #5F5E5B; line-height: 1.45; }
  .pp-alert-chips { display: flex; flex-wrap: wrap; justify-content: center; gap: 6px; margin: 13px 0 18px; }
  .pp-alert-chip { font-size: 11px; font-weight: 700; color: #5F5E5B; background: #EFEFED; padding: 4px 10px; border-radius: 999px; white-space: nowrap; }
  .pp-alert-cta {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 15px 17px; border-radius: 16px; text-decoration: none;
    margin-bottom: 10px; font-weight: 800; font-size: 14.5px; line-height: 1.3;
    -webkit-tap-highlight-color: transparent;
    transition: transform 120ms ease-out, filter 140ms ease;
  }
  .pp-alert-cta:active { transform: scale(.985); }
  .pp-alert-cta.kakao { background: #FEE500; color: #191919; }
  .pp-alert-cta.tg { background: #26A5E4; color: #FFFFFF; }
  .pp-alert-cta.kakao:hover { filter: brightness(0.97); }
  .pp-alert-cta.tg:hover { filter: brightness(1.04); }
  .pp-alert-cta.kakao:focus-visible { outline: 2px solid #37352F; outline-offset: 2px; }
  .pp-alert-cta.tg:focus-visible { outline: 2px solid #26A5E4; outline-offset: 2px; }
  .pp-alert-cta small { display: block; font-size: 11.5px; font-weight: 500; opacity: 0.78; margin-top: 2px; }
  .pp-alert-cta-left { display: flex; align-items: center; gap: 11px; min-width: 0; }
  .pp-alert-ico { width: 36px; height: 36px; border-radius: 11px; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }
  .pp-alert-cta.kakao .pp-alert-ico { background: rgba(25,25,25,0.09); }
  .pp-alert-cta.tg .pp-alert-ico { background: rgba(255,255,255,0.22); }
  .pp-alert-arrow { font-size: 18px; opacity: 0.7; flex: none; }
  .pp-alert-foot { display: flex; align-items: center; justify-content: space-between; margin-top: 10px; padding: 0 4px; font-size: 12.5px; font-weight: 600; color: #787774; }
  .pp-alert-btn { border: 0; background: none; padding: 6px 4px; margin: 0; font: inherit; font-weight: 600; color: #787774; cursor: pointer; -webkit-tap-highlight-color: transparent; }
  .pp-alert-btn.pp-alert-close { color: #5F5E5B; font-weight: 700; }
  .pp-alert-btn:active { opacity: 0.6; }
  .pp-alert-btn:focus-visible { outline: 2px solid #37352F; outline-offset: 2px; border-radius: 6px; }
  @media (prefers-reduced-motion: reduce) {
    .pp-alert-dim, .pp-alert-sheet, .pp-alert-cta { transition: none; }
  }

"""


# ── peanut desk 출시 기념 중앙 팝업 (2027-01-14 23:59:59 KST까지 · 2027-01-15 00:00 KST 자동 복귀) ──
# 원민호님 승인 시안(downloads/pm_popup_preview.html) 톤 그대로 — 흰 카드 · 중앙 정렬 · 버튼(닫기 / 참여하기 →)으로만 닫힘.
#  - 노출: KST(UTC+9) 날짜가 PM_POPUP_KST_END(2027-01-14, 종료일 포함) 이하인 동안. 그 기간은 자동 오픈만 이 팝업 하나로 뜬다(겹침 없음).
#    · 우측 상단 '무료 알림' 필(#alertOpenBtn)은 원래 라벨·기능 그대로 — 직접 누르면 언제든 기존 무료 알림 바텀시트(#ppAlertSheet)가 열린다(12/31 'peanut desk 이벤트' 라벨 변경분 원복).
#  - 복귀: 2027-01-15 00:00:00 KST부터는 스크립트의 KST 날짜 분기로 기존 무료 알림 팝업 자동 오픈이 코드 재배포 없이 그대로 돌아온다.
PM_POPUP_KST_END = "2027-01-14"

PM_POPUP_CSS = r"""  /* ── peanut desk 출시 기념 중앙 팝업 (2027-01-14 23:59:59 KST까지 · 2027-01-15 00:00 KST 자동 복귀) ──
     라이트 고정 컬러(#fff · #191f28 · #37352f) — 시스템 다크모드와 무관하게 시안 색 그대로. */
  .pp-pm-dim[hidden] { display: none !important; }
  .pp-pm-dim {
    position: fixed; inset: 0; z-index: 72;
    display: flex; align-items: center; justify-content: center;
    padding: 20px;
    background: rgba(15, 23, 42, 0.48);
    -webkit-backdrop-filter: blur(2px); backdrop-filter: blur(2px);
    overscroll-behavior: contain;
    opacity: 0; transition: opacity 200ms ease;
    color-scheme: light;
  }
  .pp-pm-dim.is-open { opacity: 1; }
  .pp-pm-card {
    width: 100%; max-width: 340px; margin: 0 auto;
    background: #fff; color: #191f28;
    border-radius: 20px; padding: 24px 22px 18px;
    text-align: center;
    box-shadow: 0 18px 44px rgba(15, 23, 42, 0.22);
    transform: scale(0.93); opacity: 0;
    transition: transform 180ms ease-out, opacity 180ms ease-out;
  }
  .pp-pm-dim.is-open .pp-pm-card { transform: scale(1); opacity: 1; }
  .pp-pm-card:focus { outline: none; }
  .pp-pm-badge {
    display: inline-block; padding: 5px 10px; border-radius: 999px;
    background: #EFEFED; color: #37352f;
    font-size: 11px; font-weight: 700; letter-spacing: -0.01em;
    margin-bottom: 12px;
  }
  .pp-pm-title { margin: 0 0 8px; font-size: 20px; font-weight: 800; letter-spacing: -0.03em; line-height: 1.3; color: #191f28; }
  .pp-pm-desc { margin: 0 0 12px; font-size: 13.5px; line-height: 1.55; color: #4e5968; }
  .pp-pm-desc strong { font-weight: 700; color: #191f28; }
  .pp-pm-meta { margin: 0 0 18px; font-size: 11.5px; color: #8b95a1; }
  .pp-pm-actions { display: grid; grid-template-columns: 1fr 1.6fr; gap: 8px; }
  .pp-pm-btn {
    display: flex; align-items: center; justify-content: center;
    border: 0; border-radius: 12px; padding: 13px 10px;
    font: inherit; font-size: 14px; font-weight: 700; line-height: 1.2;
    cursor: pointer; text-decoration: none;
    -webkit-tap-highlight-color: transparent;
    transition: transform 120ms ease-out;
  }
  .pp-pm-btn:active { transform: scale(.985); }
  .pp-pm-close { background: #f2f4f6; color: #4e5968; }
  .pp-pm-go { background: #37352f; color: #fff; }
  .pp-pm-close:focus-visible, .pp-pm-go:focus-visible { outline: 2px solid #191f28; outline-offset: 2px; }
  .pp-pm-note { margin: 12px 0 0; font-size: 10.5px; color: #b0b8c1; }
  @media (prefers-reduced-motion: reduce) {
    .pp-pm-dim, .pp-pm-card, .pp-pm-btn { transition: none; }
  }

"""

PM_POPUP_MARKUP = r"""<!-- peanut desk 출시 기념 팝업 (2027-01-14 23:59:59 KST까지 · 버튼으로만 닫힘 · 2027-01-15 00:00 KST 자동 복귀) --> <div class="pp-pm-dim" id="ppPmPopup" hidden><div class="pp-pm-card" role="dialog" aria-modal="true" aria-label="peanut desk 출시 기념 · 스벅 아메리카노 10잔 드려요 ☕" tabindex="-1"><div class="pp-pm-badge">출시 기념 · peanut desk</div><h2 class="pp-pm-title">스벅 아메리카노<br>10잔 드려요 ☕</h2><p class="pp-pm-desc">피클 AI 대화가 한 방에 섞여 답답해<br>직접 만든 정리함이에요.<br>퀴즈 하나만 맞히면 <strong>10초 만에 응모 끝!</strong></p><p class="pp-pm-meta">~ 2027-01-14 마감 · 1/15 개별 문자 발표</p><div class="pp-pm-actions"><button class="pp-pm-btn pp-pm-close" id="ppPmClose" type="button">닫기</button><a class="pp-pm-btn pp-pm-go" id="ppPmGo" href="/pm-event/">참여하기 →</a></div><p class="pp-pm-note">2027-01-14 마감 안내 · 버튼으로만 닫힘</p></div></div>"""


# ── 네이버 버드 선착순 이벤트 중앙 팝업 (2027-01-02 임시 교체 — 2027-01-07 23:59:59 KST까지) ──
# 원민호님 지시(2027-01-02): "20명 다 찰 때까지는 팝업으로 띄어" → 지금은 peanut desk 팝업(#ppPmPopup) 대신
# 이 팝업(#ppBirdPopup)이 첫 방문 자동 오픈으로 뜬다. 카드 톤은 peanut desk 팝업과 같은 N1(흰 카드 · 차콜 버튼).
#  - 복귀 방법(둘 중 아무 때나, 코드 삭제 없음):
#      · 네이버 버드 초대 링크 2개(합 20명)가 모두 마감되면 BIRD_POPUP_ACTIVE = False로 바꾸고
#        build_seo.py + build_interactive.py(+ 허브 페이지 재주입)를 다시 돌린다 → peanut desk 팝업(≤2027-01-14)이 그대로 복귀.
#      · 또는 날짜 안전장치: BIRD_POPUP_KST_END('2027-01-07')가 지나면 1/8 00:00 KST부터 재배포 없이 peanut desk 팝업으로 자동 복귀(≤1/14) → 1/15 00:00 KST부터 무료 알림 팝업.
#  - 닫기는 '닫기' 버튼으로만(딤 클릭·Esc 없음 — 원민호님 규칙 유지).
#  - 닫힘 기억은 새 세션 키 pp_bird_popup_dismissed_v1 — 이미 peanut desk 팝업을 닫은(pp_pm_popup_seen='1') 방문자도 버드 팝업은 한 번 본다.
BIRD_POPUP_ACTIVE = True
BIRD_POPUP_KST_END = "2027-01-07"
BIRD_POPUP_URL = "/bird-event/"
BIRD_POPUP_SEEN_KEY = "pp_bird_popup_dismissed_v1"

BIRD_POPUP_MARKUP = r"""<!-- 네이버 버드 선착순 이벤트 중앙 팝업 (BIRD_POPUP_ACTIVE=True · 2027-01-07 23:59:59 KST까지 · 버튼으로만 닫힘 · 20명 마감 시 BIRD_POPUP_ACTIVE=False로 peanut desk 팝업 복귀) --> <div class="pp-pm-dim" id="ppBirdPopup" hidden><div class="pp-pm-card" role="dialog" aria-modal="true" aria-label="깜짝 이벤트! 네이버 버드 선착순 이벤트 · 선착순 10명 100% 지급" tabindex="-1"><div class="pp-pm-badge">깜짝 이벤트 · Npay 3,000원</div><h2 class="pp-pm-title">가입만 해도<br>3,000원 확정</h2><p class="pp-pm-desc">추첨 없이 선착순 10명 100% 지급(1/8 오전). 마감 시 자동으로 닫혀요.</p><div class="pp-pm-actions"><button class="pp-pm-btn pp-pm-close" id="ppBirdClose" type="button">닫기</button><a class="pp-pm-btn pp-pm-go" id="ppBirdGo" href="/bird-event/">Npay 3,000원 받기 →</a></div><p class="pp-pm-note">~ 2027-01-07 마감 · 버튼으로만 닫힘</p></div></div>"""


ALERT_SHEET_MARKUP = r"""<!-- 무료 알림 바텀시트 (H안 최종 · 2026-12-29): 첫 방문 0.4초 뒤 자동 1회 · 헤더 '무료 알림' 버튼으로 언제든 다시 열기 · 딤/닫기/Esc로 닫기 --> <div class="pp-alert-dim" id="ppAlertSheet" role="dialog" aria-modal="true" aria-labelledby="ppAlertTitle" aria-describedby="ppAlertSub" hidden><div class="pp-alert-sheet" tabindex="-1"><div class="pp-alert-handle" aria-hidden="true"></div><h2 class="pp-alert-title" id="ppAlertTitle">기프티콘 이벤트 5개,<br>하루 두 번 보내드려요</h2><p class="pp-alert-sub" id="ppAlertSub">로그인 없는 마감 임박 건만 골라 담아 드려요.</p><div class="pp-alert-chips"><span class="pp-alert-chip">오전 08:00</span><span class="pp-alert-chip">오후 18:00</span><span class="pp-alert-chip">대화 불가 · 조용함</span></div><a class="pp-alert-cta kakao" href="https://open.kakao.com/o/gN6ZyA3i" target="_blank" rel="noopener noreferrer"><span class="pp-alert-cta-left"><span class="pp-alert-ico" aria-hidden="true"><svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 3C6.48 3 2 6.58 2 11c0 2.83 1.87 5.31 4.68 6.72-.2.74-.74 2.68-.85 3.1-.13.52.19.51.4.37.16-.11 2.61-1.77 3.67-2.49.68.1 1.38.15 2.1.15 5.52 0 10-3.58 10-8s-4.48-8-10-8z"/></svg></span><span>카카오톡 공지방 들어가기<small>익명 참여 · 알림만 수신</small></span></span><span class="pp-alert-arrow" aria-hidden="true">→</span></a><a class="pp-alert-cta tg" href="https://t.me/peanutpick" target="_blank" rel="noopener noreferrer"><span class="pp-alert-cta-left"><span class="pp-alert-ico" aria-hidden="true"><svg width="19" height="19" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M21.8 4.2 18.6 19.3c-.24 1.07-.88 1.33-1.78.83l-4.92-3.63-2.37 2.28c-.26.26-.48.48-.99.48l.35-5.01 9.12-8.24c.4-.35-.09-.55-.62-.2L6.1 12.92 1.24 11.4c-1.06-.33-1.08-1.06.22-1.57L20.44 2.5c.88-.32 1.65.21 1.36 1.7z"/></svg></span><span>텔레그램 @peanutpick 구독<small>자동 발송 · 가장 빠름</small></span></span><span class="pp-alert-arrow" aria-hidden="true">→</span></a><div class="pp-alert-foot"><button class="pp-alert-btn pp-alert-hide" id="ppAlertHide" type="button">오늘 하루 보지 않기</button><button class="pp-alert-btn pp-alert-close" id="ppAlertClose" type="button">닫기</button></div></div></div>"""

ALERT_SHEET_SCRIPT = r"""<script>
/* ── 무료 알림 바텀시트 (H안 최종 · 2026-12-29) + 네이버 버드 선착순 팝업(2027-01-07까지 · 임시 교체) + peanut desk 출시 기념 팝업 (2027-01-14 23:59:59 KST까지) ──
   KST(UTC+9) 오늘 날짜 분기 — 코드 재배포 없이 자동 전환:
     · 2027-01-07까지(BIRD_POPUP_ACTIVE=True · #ppBirdPopup 마크업이 있을 때만): 첫 방문 자동 오픈은 네이버 버드 선착순 중앙 팝업(#ppBirdPopup)만 띄운다(원민호님 2027-01-02 "20명 다 찰 때까지는 팝업으로 띄어").
        - 첫 방문: sessionStorage pp_bird_popup_dismissed_v1 미설정이면 0.4초 뒤 한 번 자동으로 연다. '닫기'(#ppBirdClose) 버튼으로만 닫힌다(딤 클릭·Esc 없음). 'Npay 3,000원 받기 →'는 /bird-event/ 링크.
        - peanut desk 팝업을 이미 닫은 방문자(pp_pm_popup_seen='1')도 새 키라 버드 팝업은 한 번 본다.
     · 2027-01-14까지(종료일 포함 · 버드 팝업이 없거나 기간이 지난 뒤): 첫 방문 자동 오픈은 기존 '무료 알림' 팝업 대신 peanut desk 출시 기념 중앙 팝업(#ppPmPopup)만 띄운다.
        - 첫 방문: sessionStorage pp_pm_popup_seen 미설정이면 0.4초 뒤 한 번 자동으로 연다.
        - '닫기'(#ppPmClose) 버튼으로만 닫힌다(딤 클릭·Esc 없음). '참여하기 →'는 /pm-event/ 링크.
        - 헤더 '무료 알림' 필(#alertOpenBtn, 메인 전용)은 원래 라벨·기능 그대로다 — 직접 누르면 언제든 기존 무료 알림 바텀시트(#ppAlertSheet)가 열린다.
     · 2027-01-15 00:00:00 KST부터: 기존 무료 알림 팝업 자동 오픈이 그대로 복귀한다.
        - 첫 방문: localStorage pp_alert_sheet_hide_until(만료·미설정) & sessionStorage pp_alert_sheet_seen 미설정이면
          0.4초 뒤 한 번 부드럽게 자동으로 열고 sessionStorage pp_alert_sheet_seen='1' 기록.
        - 헤더 '무료 알림'(#alertOpenBtn): 언제 눌러도 다시 연다.
        - '오늘 하루 보지 않기'(#ppAlertHide): pp_alert_sheet_hide_until = 다음 자정(ms) 저장 후 닫기.
        - '닫기'(#ppAlertClose): 세션 내 닫기. 딤 클릭·Esc 키로는 닫지 않는다(버튼 전용).
     자동 오픈은 한쪽만 연다(birdDay면 버드 팝업만 · pmDay면 peanut desk 팝업만 · 아니면 무료 알림만) — 겹침 없음. */
(function () {
  var dim = document.getElementById('ppAlertSheet');
  var pmDim = document.getElementById('ppPmPopup');
  var birdDim = document.getElementById('ppBirdPopup');
  var openBtn = document.getElementById('alertOpenBtn');
  if (!dim && !pmDim && !birdDim) return;

  /* KST(UTC+9) 오늘 날짜 — 2027-01-07(종료일 포함)까지 네이버 버드 팝업(임시 교체), 2027-01-14까지 peanut desk 팝업, 2027-01-15 00:00 KST부터 기존 무료 알림 팝업 자동 복귀. */
  var BIRD_POPUP_KST_END = '2027-01-07';
  var PM_POPUP_KST_END = '2027-01-14';
  var kstToday = '';
  try { kstToday = new Date(Date.now() + 9 * 60 * 60 * 1000).toISOString().slice(0, 10); } catch (e) { kstToday = ''; }
  var birdDay = !!kstToday && (kstToday <= BIRD_POPUP_KST_END) && !!birdDim;
  var pmDay = !!kstToday && (kstToday <= PM_POPUP_KST_END) && !!pmDim && !birdDay;

  var sheet = dim ? dim.querySelector('.pp-alert-sheet') : null;
  var hideBtn = document.getElementById('ppAlertHide');
  var closeBtn = document.getElementById('ppAlertClose');
  var KEY_UNTIL = 'pp_alert_sheet_hide_until';
  var KEY_SEEN = 'pp_alert_sheet_seen';
  var ANIM_MS = 220;
  var closeTimer = null;
  var lastFocus = null;
  var kakaoCta = dim ? dim.querySelector('.pp-alert-cta.kakao') : null;
  var tgCta = dim ? dim.querySelector('.pp-alert-cta.tg') : null;

  var pmCard = pmDim ? pmDim.querySelector('.pp-pm-card') : null;
  var pmCloseBtn = document.getElementById('ppPmClose');
  var pmGoBtn = document.getElementById('ppPmGo');
  var KEY_PM_SEEN = 'pp_pm_popup_seen';
  var pmCloseTimer = null;
  var pmLastFocus = null;

  var birdCard = birdDim ? birdDim.querySelector('.pp-pm-card') : null;
  var birdCloseBtn = document.getElementById('ppBirdClose');
  var birdGoBtn = document.getElementById('ppBirdGo');
  var KEY_BIRD_SEEN = 'pp_bird_popup_dismissed_v1';
  var birdCloseTimer = null;
  var birdLastFocus = null;

  /* 무료 알림 바텀시트 + 네이버 버드 팝업 성과 집계 — /api/alert(Worker KV) → /report '무료 알림 팝업 성과'·'🐥 네이버 버드 팝업 성과' 카드.
     alert_show: 바텀시트가 실제로 열려 화면에 표시될 때 1회 · alert_kakao/alert_tg: 각 버튼 클릭 시 1회.
     bird_show: 네이버 버드 팝업이 실제로 열려 화면에 표시될 때 1회 · bird_close: '닫기' 버튼 클릭 시 1회(헤더 링크로 정리하는 dismissBirdNow는 세지 않음) · bird_go: 'Npay 3,000원 받기 →' 클릭 시 1회.
     비차단(sendBeacon → 실패 시 fetch keepalive) · 오류는 조용히 무시하고 링크 이동을 막지 않는다. */
  function trackAlert(ev) {
    try {
      var payload = JSON.stringify({ event: ev });
      if (navigator.sendBeacon) {
        var blob = new Blob([payload], { type: 'application/json' });
        if (navigator.sendBeacon('/api/alert', blob)) return;
      }
      if (window.fetch) {
        fetch('/api/alert', { method: 'POST', body: payload, headers: { 'content-type': 'application/json' }, keepalive: true, credentials: 'same-origin' }).catch(function () {});
      }
    } catch (e) {}
  }

  function lsGet(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { window.localStorage.setItem(k, v); } catch (e) {} }
  function ssGet(k) { try { return window.sessionStorage.getItem(k); } catch (e) { return null; } }
  function ssSet(k, v) { try { window.sessionStorage.setItem(k, v); } catch (e) {} }

  function isOpen() { return !!dim && !dim.hidden; }
  function isPmOpen() { return !!pmDim && !pmDim.hidden; }
  function isBirdOpen() { return !!birdDim && !birdDim.hidden; }

  function open() {
    if (!dim) return;
    if (isPmOpen() && pmDim.classList.contains('is-open')) return; /* peanut desk 팝업이 화면에 떠 있을 때만 겹침 방지 — pmDay여도 헤더 '무료 알림'으로 직접 열 수 있다 */
    if (isBirdOpen() && birdDim.classList.contains('is-open')) return; /* 네이버 버드 팝업이 화면에 떠 있을 때만 겹침 방지 */
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = null; }
    if (isOpen() && dim.classList.contains('is-open')) return;
    ssSet(KEY_SEEN, '1');
    lastFocus = document.activeElement;
    dim.hidden = false;
    void dim.offsetWidth; /* reflow → 열림 전환 */
    dim.classList.add('is-open');
    if (openBtn) openBtn.setAttribute('aria-expanded', 'true');
    trackAlert('alert_show');
    if (sheet) { try { sheet.focus({ preventScroll: true }); } catch (e) {} }
  }

  function close() {
    if (!dim || dim.hidden) return;
    dim.classList.remove('is-open');
    if (openBtn) openBtn.setAttribute('aria-expanded', 'false');
    if (closeTimer) clearTimeout(closeTimer);
    closeTimer = setTimeout(function () {
      closeTimer = null;
      dim.hidden = true;
      if (lastFocus && typeof lastFocus.focus === 'function') {
        try { lastFocus.focus({ preventScroll: true }); } catch (e) {}
      }
      lastFocus = null;
    }, ANIM_MS);
  }

  function hideToday() {
    var now = new Date();
    /* 오늘 하루 보지 않기 → 다음 자정(로컬)까지 */
    var until = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 0, 0, 0, 0).getTime();
    lsSet(KEY_UNTIL, String(until));
    ssSet(KEY_SEEN, '1');
    close();
  }

  /* ── peanut desk 출시 기념 중앙 팝업 (2027-01-14 23:59:59 KST까지 · 버튼으로만 닫힘) ── */
  function openPm() {
    if (!pmDim || !pmDay) return;
    if (isOpen()) close();
    if (pmCloseTimer) { clearTimeout(pmCloseTimer); pmCloseTimer = null; }
    if (isPmOpen() && pmDim.classList.contains('is-open')) return;
    ssSet(KEY_PM_SEEN, '1');
    pmLastFocus = document.activeElement;
    pmDim.hidden = false;
    void pmDim.offsetWidth; /* reflow → 열림 전환 */
    pmDim.classList.add('is-open');
    if (openBtn) openBtn.setAttribute('aria-expanded', 'true');
    if (pmCard) { try { pmCard.focus({ preventScroll: true }); } catch (e) {} }
  }

  function closePm() {
    if (!pmDim || pmDim.hidden) return;
    pmDim.classList.remove('is-open');
    if (openBtn) openBtn.setAttribute('aria-expanded', 'false');
    if (pmCloseTimer) clearTimeout(pmCloseTimer);
    pmCloseTimer = setTimeout(function () {
      pmCloseTimer = null;
      pmDim.hidden = true;
      if (pmLastFocus && typeof pmLastFocus.focus === 'function') {
        try { pmLastFocus.focus({ preventScroll: true }); } catch (e) {}
      }
      pmLastFocus = null;
    }, ANIM_MS);
  }

  /* 헤더 '무료 알림'을 직접 눌렀을 때: peanut desk 팝업이 (닫힘 애니메이션 포함) 떠 있으면 즉시 정리하고 무료 알림 시트를 연다. */
  function dismissPmNow() {
    if (!pmDim || pmDim.hidden) return;
    if (pmCloseTimer) { clearTimeout(pmCloseTimer); pmCloseTimer = null; }
    pmDim.classList.remove('is-open');
    pmDim.hidden = true;
  }

  /* ── 네이버 버드 선착순 중앙 팝업 (2027-01-07 23:59:59 KST까지 · 버튼으로만 닫힘 · 임시 교체) ── */
  function openBird() {
    if (!birdDim || !birdDay) return;
    if (isOpen()) close();
    if (birdCloseTimer) { clearTimeout(birdCloseTimer); birdCloseTimer = null; }
    if (isBirdOpen() && birdDim.classList.contains('is-open')) return;
    ssSet(KEY_BIRD_SEEN, '1');
    birdLastFocus = document.activeElement;
    birdDim.hidden = false;
    void birdDim.offsetWidth; /* reflow → 열림 전환 */
    birdDim.classList.add('is-open');
    if (openBtn) openBtn.setAttribute('aria-expanded', 'true');
    trackAlert('bird_show');
    if (birdCard) { try { birdCard.focus({ preventScroll: true }); } catch (e) {} }
  }

  function closeBird() {
    if (!birdDim || birdDim.hidden) return;
    birdDim.classList.remove('is-open');
    if (openBtn) openBtn.setAttribute('aria-expanded', 'false');
    if (birdCloseTimer) clearTimeout(birdCloseTimer);
    birdCloseTimer = setTimeout(function () {
      birdCloseTimer = null;
      birdDim.hidden = true;
      if (birdLastFocus && typeof birdLastFocus.focus === 'function') {
        try { birdLastFocus.focus({ preventScroll: true }); } catch (e) {}
      }
      birdLastFocus = null;
    }, ANIM_MS);
  }

  /* 헤더 '무료 알림'을 직접 눌렀을 때: 네이버 버드 팝업이 (닫힘 애니메이션 포함) 떠 있으면 즉시 정리하고 무료 알림 시트를 연다. */
  function dismissBirdNow() {
    if (!birdDim || birdDim.hidden) return;
    if (birdCloseTimer) { clearTimeout(birdCloseTimer); birdCloseTimer = null; }
    birdDim.classList.remove('is-open');
    birdDim.hidden = true;
  }

  /* ── 기존 무료 알림 바텀시트 — 헤더 '무료 알림'(#alertOpenBtn)은 기간과 무관하게 원래 라벨 그대로, 누르면 언제든 이 시트가 열린다. ── */
  if (openBtn) openBtn.addEventListener('click', function () {
    if (isPmOpen()) dismissPmNow(); /* peanut desk 팝업이 떠 있으면 정리하고 무료 알림 시트를 연다 */
    if (isBirdOpen()) dismissBirdNow(); /* 네이버 버드 팝업이 떠 있으면 정리하고 무료 알림 시트를 연다 */
    open();
  });
  if (hideBtn) hideBtn.addEventListener('click', hideToday);
  if (closeBtn) closeBtn.addEventListener('click', close);
  if (kakaoCta) kakaoCta.addEventListener('click', function () { trackAlert('alert_kakao'); });
  if (tgCta) tgCta.addEventListener('click', function () { trackAlert('alert_tg'); });
  /* 바깥 배경(딤) 클릭 · Esc 키 닫기 핸들러 없음 — 시트 안 '닫기' / '오늘 하루 보지 않기' 버튼으로만 닫힌다. */

  if (birdDay) {
    /* 2027-01-07까지(원민호님 2027-01-02 지시 · 20명 마감 시 BIRD_POPUP_ACTIVE=False로 즉시 복귀): 첫 방문이면 0.4초 뒤 네이버 버드 선착순 중앙 팝업(#ppBirdPopup)만 자동으로 연다(peanut desk·무료 알림 자동 오픈은 쉰다). */
    if (birdCloseBtn) birdCloseBtn.addEventListener('click', function () { trackAlert('bird_close'); closeBird(); });
    if (birdGoBtn) birdGoBtn.addEventListener('click', function () { trackAlert('bird_go'); ssSet(KEY_BIRD_SEEN, '1'); });
    /* 첫 방문: 이번 세션에 아직 닫지 않았으면 0.4초 뒤 한 번 자동으로 연다(peanut desk 키 pp_pm_popup_seen과 별개 키). */
    if (ssGet(KEY_BIRD_SEEN) !== '1') {
      setTimeout(function () {
        if (!isBirdOpen() && !isOpen()) openBird(); /* 사용자가 먼저 연 무료 알림 시트를 덮지 않는다 */
      }, 400);
    }
    return; /* 무료 알림 자동 오픈만 쉰다 — 헤더 '무료 알림' 클릭 리스너는 위에서 이미 붙였다 */
  }

  if (pmDay) {
    /* 2027-01-14까지: 첫 방문이면 0.4초 뒤 peanut desk 출시 기념 중앙 팝업(#ppPmPopup)만 자동으로 연다(무료 알림 자동 오픈은 쉰다). */
    if (pmCloseBtn) pmCloseBtn.addEventListener('click', closePm);
    if (pmGoBtn) pmGoBtn.addEventListener('click', function () { ssSet(KEY_PM_SEEN, '1'); });
    /* 첫 방문: 이번 세션에 아직 닫지 않았으면 0.4초 뒤 한 번 자동으로 연다. */
    if (ssGet(KEY_PM_SEEN) !== '1') {
      setTimeout(function () {
        if (!isPmOpen() && !isOpen()) openPm(); /* 사용자가 먼저 연 무료 알림 시트를 덮지 않는다 */
      }, 400);
    }
    return; /* 무료 알림 자동 오픈만 쉰다 — 헤더 '무료 알림' 클릭 리스너는 위에서 이미 붙였다 */
  }

  /* ── 2027-01-15 00:00:00 KST부터: 기존 무료 알림 팝업 첫 방문 자동 1회 오픈 복귀 ── */
  /* 첫 방문 자동 1회 오픈: 오늘 하루 보지 않기(자정까지) 또는 이번 세션에 이미 본 경우 생략 */
  var untilRaw = lsGet(KEY_UNTIL);
  var until = untilRaw ? parseInt(untilRaw, 10) : 0;
  var hiddenToday = isFinite(until) && until > Date.now();
  if (!hiddenToday && ssGet(KEY_SEEN) !== '1') {
    setTimeout(function () {
      if (!isOpen()) open();
    }, 400);
  }
})();
</script>"""

# ── 광고·협업 / Peanut Studio 클릭 익명 집계 (2027-01-02) — 전 공개 페이지 공용 ──
# 메인 우측 상단 '광고·협업' 필(.alert-pill) → src 'header' · /about/ 상단 Peanut Studio 소개 카드(#studio) → src 'about' ·
# 그 밖의 푸터 '광고·협업' 링크(https://peanut-studio.vercel.app/) → src 'footer'.
# 리스너 하나가 클릭마다 위치별로 src 를 딱 하나만 골라 POST /api/studio-click 으로 비동기 전송한다(중복 집계 0).
# 새 탭(target=_blank) 열기 동작은 건드리지 않고, 쿠키·IP 저장 없음 · AI·검색 봇 User-Agent 는 서버에서 제외한다.
STUDIO_CLICK_SCRIPT = r"""<script>
/* ── 광고·협업 / Peanut Studio 클릭 익명 집계 ──
   메인 우측 상단 '광고·협업' 필(.alert-pill) → header · /about/ 상단 Peanut Studio 소개 카드(#studio) → about ·
   푸터 '광고·협업' 링크(https://peanut-studio.vercel.app/) → footer 로 나눠 /api/studio-click 으로 비동기 전송한다.
   클릭 하나에 src 는 하나만 고르므로 중복 집계가 없다. 쿠키·IP는 저장하지 않고, AI·검색 봇 User-Agent의 요청은 서버에서 제외한다. */
(function () {
  try {
    if (navigator.webdriver) return;
    var host = location.hostname || '';
    if (!/(^|\.)(pages\.dev|peanutpick\.com|todayjupjup\.com)$/.test(host)) return;
    document.addEventListener('click', function (e) {
      var node = e.target;
      var a = null;
      var STUDIO = 'https://peanut-studio.vercel.app';
      while (node && node !== document) {
        if (node.tagName === 'A' && node.getAttribute) {
          var href = node.getAttribute('href') || '';
          if (href.indexOf(STUDIO) === 0 && /^([/?#]|$)/.test(href.slice(STUDIO.length))) { a = node; break; }
        }
        node = node.parentNode;
      }
      if (!a) return;
      var src = 'footer';
      if (a.classList && a.classList.contains('alert-pill')) src = 'header';
      else if (a.id === 'studio' || (a.closest && a.closest('#studio'))) src = 'about';
      var body = JSON.stringify({ src: src });
      try {
        if (navigator.sendBeacon) {
          var blob = new Blob([body], { type: 'application/json' });
          if (navigator.sendBeacon('/api/studio-click', blob)) return;
        }
      } catch (err) {}
      try {
        fetch('/api/studio-click', {
          method: 'POST', keepalive: true, cache: 'no-store',
          headers: { 'content-type': 'application/json' }, body: body
        }).catch(function () {});
      } catch (err) {}
    }, true);
  } catch (e) {}
})();
</script>"""

_ALERT_HEAD_RE = re.compile(r"<!-- PP_ALERT_SHEET_HEAD:START -->.*?<!-- PP_ALERT_SHEET_HEAD:END -->", re.S)
_ALERT_BODY_RE = re.compile(r"<!-- PP_ALERT_SHEET:START -->.*?<!-- PP_ALERT_SHEET:END -->", re.S)


def alert_sheet_head_block() -> str:
    """<head> 끝에 넣는 CSS 블록(마커 포함) — 무료 알림 팝업 + 2027-01-14까지 노출되는 peanut desk 팝업 CSS."""
    return (
        f'{ALERT_HEAD_START}<style id="pp-alert-sheet-css">\n'
        f"{ALERT_SHEET_CSS}"
        f"</style><style id=\"pp-pm-popup-css\">\n"
        f"{PM_POPUP_CSS}"
        f"</style>{ALERT_HEAD_END}"
    )


def alert_sheet_body_block() -> str:
    """</body> 앞에 넣는 마크업 + 스크립트 블록(마커 포함) — 무료 알림 팝업 + peanut desk 팝업 + (임시) 네이버 버드 팝업 + KST 날짜 분기 스크립트 + 광고·협업 클릭 집계."""
    return (
        f"{ALERT_BODY_START}\n"
        f"{ALERT_SHEET_MARKUP}\n"
        f"{PM_POPUP_MARKUP}\n"
        f"{(BIRD_POPUP_MARKUP + chr(10)) if BIRD_POPUP_ACTIVE else ''}"
        f"{ALERT_SHEET_SCRIPT}\n"
        f"{STUDIO_CLICK_SCRIPT}\n"
        f"{ALERT_BODY_END}"
    )


def strip_alert_sheet(text: str) -> str:
    """주입된 무료 알림 바텀시트 블록(CSS·마크업·JS)을 뺀 나머지 HTML(검증기용)."""
    return _ALERT_BODY_RE.sub("", _ALERT_HEAD_RE.sub("", text))


def inject_alert_sheet(text: str) -> str:
    """공개 HTML 한 장에 무료 알림 바텀시트(CSS + 마크업 + JS)를 멱등하게 주입한다.

    - 마커가 이미 있으면 마커 사이만 최신 블록으로 교체(여러 번 실행해도 결과가 같다).
    - 없으면 </head> 바로 앞에 CSS, </body> 바로 앞에 마크업+JS 블록을 넣는다.
    - 마커 없이 #ppAlertSheet가 이미 들어 있으면(이중 주입) 오류로 멈춘다.
    """
    head_block = alert_sheet_head_block()
    body_block = alert_sheet_body_block()
    if ALERT_HEAD_START in text:
        if not _ALERT_HEAD_RE.search(text):
            raise SystemExit("[검증 실패] 무료 알림 바텀시트 <head> 마커가 짝이 맞지 않습니다.")
        text = _ALERT_HEAD_RE.sub(lambda _m: head_block, text, count=1)
    else:
        if 'id="ppAlertSheet"' in text or 'id="pp-alert-sheet-css"' in text:
            raise SystemExit("[검증 실패] 무료 알림 바텀시트가 마커 없이 이미 들어 있습니다(이중 주입 방지).")
        idx = text.rfind("</head>")
        if idx < 0:
            raise SystemExit("[검증 실패] 무료 알림 바텀시트 주입 위치(</head>)를 찾지 못했습니다.")
        text = text[:idx] + head_block + "\n" + text[idx:]
    if ALERT_BODY_START in text:
        if not _ALERT_BODY_RE.search(text):
            raise SystemExit("[검증 실패] 무료 알림 바텀시트 <body> 마커가 짝이 맞지 않습니다.")
        text = _ALERT_BODY_RE.sub(lambda _m: body_block, text, count=1)
    else:
        if 'id="ppAlertSheet"' in text:
            raise SystemExit("[검증 실패] 무료 알림 바텀시트가 마커 없이 이미 들어 있습니다(이중 주입 방지).")
        idx = text.rfind("</body>")
        if idx < 0:
            raise SystemExit("[검증 실패] 무료 알림 바텀시트 주입 위치(</body>)를 찾지 못했습니다.")
        text = text[:idx] + body_block + "\n" + text[idx:]
    return text


def assert_alert_sheet(text: str, label: str) -> None:
    """무료 알림 바텀시트가 정확히 1개(중복 0) 들어 있고, 최종 확정 문구·링크·키를 쓰는지 검증한다."""
    for needle in (
        ALERT_HEAD_START, ALERT_HEAD_END, ALERT_BODY_START, ALERT_BODY_END,
        '<style id="pp-alert-sheet-css">',
        'class="pp-alert-dim" id="ppAlertSheet" role="dialog" aria-modal="true" aria-labelledby="ppAlertTitle" aria-describedby="ppAlertSub" hidden',
        '>기프티콘 이벤트 5개,<br>하루 두 번 보내드려요</h2>',
        '>로그인 없는 마감 임박 건만 골라 담아 드려요.</p>',
        '<span class="pp-alert-chip">오전 08:00</span>',
        '<span class="pp-alert-chip">오후 18:00</span>',
        '<span class="pp-alert-chip">대화 불가 · 조용함</span>',
        f'href="{ALERT_KAKAO_URL}" target="_blank" rel="noopener noreferrer"',
        f'href="{ALERT_TELEGRAM_URL}" target="_blank" rel="noopener noreferrer"',
        '<button class="pp-alert-btn pp-alert-hide" id="ppAlertHide" type="button">오늘 하루 보지 않기</button>',
        '<button class="pp-alert-btn pp-alert-close" id="ppAlertClose" type="button">닫기</button>',
        "var KEY_UNTIL = 'pp_alert_sheet_hide_until';",
        "var KEY_SEEN = 'pp_alert_sheet_seen';",
        "background: rgba(28,25,23,0.46);",
        "background: #F7F6F3; color: #37352F;",
        "background: #E9E9E7;",
        "color-scheme: light;",
        "background: #FEE500; color: #191919;",
        "background: #26A5E4; color: #FFFFFF;",
        # ── 2027-01-14(종료일 포함)까지 peanut desk 팝업 (KST 날짜 분기 · 2027-01-15 자동 복귀) ──
        '<style id="pp-pm-popup-css">',
        'class="pp-pm-dim" id="ppPmPopup" hidden',
        '<div class="pp-pm-card" role="dialog" aria-modal="true"',
        '>출시 기념 · peanut desk</div>',
        '>스벅 아메리카노<br>10잔 드려요 ☕</h2>',
        '<button class="pp-pm-btn pp-pm-close" id="ppPmClose" type="button">닫기</button>',
        '<a class="pp-pm-btn pp-pm-go" id="ppPmGo" href="/pm-event/">참여하기 →</a>',
        '<p class="pp-pm-note">2027-01-14 마감 안내 · 버튼으로만 닫힘</p>',
        "var PM_POPUP_KST_END = '2027-01-14';",
        "var pmDay = !!kstToday && (kstToday <= PM_POPUP_KST_END) && !!pmDim && !birdDay;",
        "var KEY_PM_SEEN = 'pp_pm_popup_seen';",
        # ── 2027-01-02 임시 교체: 네이버 버드 선착순 중앙 팝업 (BIRD_POPUP_ACTIVE=True · 2027-01-07까지 · 닫기는 닫기 버튼으로만) ──
        "var BIRD_POPUP_KST_END = '2027-01-07';",
        "var birdDay = !!kstToday && (kstToday <= BIRD_POPUP_KST_END) && !!birdDim;",
        "var KEY_BIRD_SEEN = 'pp_bird_popup_dismissed_v1';",
        "function openBird() {",
        "function closeBird() {",
        "function dismissBirdNow() {",
        # 헤더 '무료 알림' 필은 원래 라벨·기능 그대로(12/31 peanut desk 라벨 변경분 원복)
        "if (openBtn) openBtn.addEventListener('click', function () {",
        "function dismissPmNow() {",
        # ── 광고·협업 / Peanut Studio 클릭 익명 집계 (2027-01-02) — header · about · footer → POST /api/studio-click ──
        "var STUDIO = 'https://peanut-studio.vercel.app';",
        "if (href.indexOf(STUDIO) === 0 && /^([/?#]|$)/.test(href.slice(STUDIO.length))) { a = node; break; }",
        "var src = 'footer';",
        "if (a.classList && a.classList.contains('alert-pill')) src = 'header';",
        "else if (a.id === 'studio' || (a.closest && a.closest('#studio'))) src = 'about';",
        "navigator.sendBeacon('/api/studio-click', blob)",
        "fetch('/api/studio-click', {",
    ):
        if needle not in text:
            raise SystemExit(f"[검증 실패] {label}: 무료 알림 바텀시트 요소가 없습니다: {needle}")
    # ── 네이버 버드 선착순 중앙 팝업 (2027-01-02 임시 교체) — BIRD_POPUP_ACTIVE일 때만 마크업이 들어간다 ──
    if BIRD_POPUP_ACTIVE:
        for needle in (
            'class="pp-pm-dim" id="ppBirdPopup" hidden',
            'aria-label="깜짝 이벤트! 네이버 버드 선착순 이벤트 · 선착순 10명 100% 지급"',
            '>깜짝 이벤트 · Npay 3,000원</div>',
            '>가입만 해도<br>3,000원 확정</h2>',
            '>추첨 없이 선착순 10명 100% 지급(1/8 오전). 마감 시 자동으로 닫혀요.</p>',
            '<button class="pp-pm-btn pp-pm-close" id="ppBirdClose" type="button">닫기</button>',
            '<a class="pp-pm-btn pp-pm-go" id="ppBirdGo" href="/bird-event/">Npay 3,000원 받기 →</a>',
            '<p class="pp-pm-note">~ 2027-01-07 마감 · 버튼으로만 닫힘</p>',
            "if (birdDay) {",
            "if (ssGet(KEY_BIRD_SEEN) !== '1') {",
            # 네이버 버드 팝업 성과 집계 (2027-01-03) — /api/alert 이벤트 3종(기존 알림 카운터와 같은 날짜 키·버퍼)
            "trackAlert('bird_show');",
            "birdCloseBtn.addEventListener('click', function () { trackAlert('bird_close'); closeBird(); });",
            "birdGoBtn.addEventListener('click', function () { trackAlert('bird_go'); ssSet(KEY_BIRD_SEEN, '1'); });",
        ):
            if needle not in text:
                raise SystemExit(f"[검증 실패] {label}: 네이버 버드 팝업 요소가 없습니다: {needle}")
    for banned in (
        "PM_POPUP_KST_DATE",
        "peanut desk 이벤트",
        "12/31 하루 한정",
        "openBtn.addEventListener('click', openPm)",
        "openBtn.setAttribute('aria-controls', 'ppPmPopup')",
    ):
        if banned in text:
            raise SystemExit(f"[검증 실패] {label}: 원복 전 옛 팝업 코드/문구가 남아 있습니다: {banned}")
    counts = {
        'id="ppAlertSheet"': text.count('id="ppAlertSheet"'),
        'style id="pp-alert-sheet-css"': text.count('id="pp-alert-sheet-css"'),
        'id="ppAlertHide"': text.count('id="ppAlertHide"'),
        'id="ppAlertClose"': text.count('id="ppAlertClose"'),
        ALERT_HEAD_START: text.count(ALERT_HEAD_START),
        ALERT_BODY_START: text.count(ALERT_BODY_START),
        'id="ppPmPopup"': text.count('id="ppPmPopup"'),
        'style id="pp-pm-popup-css"': text.count('id="pp-pm-popup-css"'),
        'id="ppPmClose"': text.count('id="ppPmClose"'),
        'id="ppPmGo"': text.count('id="ppPmGo"'),
        'id="ppBirdPopup"': text.count('id="ppBirdPopup"') if BIRD_POPUP_ACTIVE else 0,
        'id="ppBirdClose"': text.count('id="ppBirdClose"') if BIRD_POPUP_ACTIVE else 0,
        'id="ppBirdGo"': text.count('id="ppBirdGo"') if BIRD_POPUP_ACTIVE else 0,
    }
    if not BIRD_POPUP_ACTIVE:
        if 'id="ppBirdPopup"' in text:
            raise SystemExit(f"[검증 실패] {label}: BIRD_POPUP_ACTIVE=False인데 네이버 버드 팝업 마크업이 남아 있습니다.")
        if 'id="ppBirdClose"' in text or 'id="ppBirdGo"' in text:
            raise SystemExit(f"[검증 실패] {label}: BIRD_POPUP_ACTIVE=False인데 네이버 버드 팝업 버튼이 남아 있습니다.")
    for key, n in counts.items():
        if n != 1:
            raise SystemExit(f"[검증 실패] {label}: 무료 알림 바텀시트 '{key}'가 {n}개입니다(정확히 1개여야 함).")
    for old in ALERT_OLD_CHIP_HTML:
        if old in text:
            raise SystemExit(f"[검증 실패] {label}: 무료 알림 바텀시트에 옛 시간 칩이 남아 있습니다: {old}")
    for old in ALERT_OLD_COPY:
        if old in text:
            raise SystemExit(f"[검증 실패] {label}: 무료 알림 바텀시트에 옛 문구가 남아 있습니다: {old}")
