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

# ── 피클 앱(미니앱) 역유입 필 버튼 (B안 · 하단 작은 버튼 · 2026-12-29) ──────────────
# 믹스 3장 바로 아래·푸터 위에 붙는 작은 알약 버튼. mix_html()이 함께 출력하므로
# 이 모듈을 쓰는 모든 페이지(허브 8종 · /e/ 상세 · 아카이브 · /faq/ · /hot/)에 자동 반영된다.
APP_CTA_URL = "https://pickle.com/s/1yrIJDFZZpX2dkXFXWII0g"
APP_CTA_TEXT = "피클 앱에서 이벤트 자동 챙기기 ↗"
APP_CTA_CLASS = "pp-app-cta"
# 공식 피넛Pick 로고 이미지(512px 앱 아이콘 · 배경 #F6EDE3 = 버튼 배경과 같은 값) · 16px 표시
APP_CTA_ICON_SRC = "/icon-512.png?v=4"
APP_CTA_ICON_CLASS = "pp-app-ico"
APP_CTA_ICON_HTML = f'<img src="{APP_CTA_ICON_SRC}" alt="" width="16" height="16" class="{APP_CTA_ICON_CLASS}">'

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
  /* ── 피클 앱(미니앱) 역유입 필 버튼 (B안 · 하단 작은 버튼) — 사이트는 라이트 전용(color-scheme light) ── */
  .pp-app-cta { display: flex; align-items: center; justify-content: center; gap: 6px; width: fit-content; max-width: 100%; margin: 14px auto 0; padding: 10px 16px; border: 1px solid #E4D7C7; border-radius: 999px; background: #F6EDE3; color: #4B443D; font-size: 12.5px; font-weight: 700; line-height: 1.35; text-align: center; text-decoration: none; word-break: keep-all; transition: border-color 140ms ease, transform 120ms ease-out; }
  .pp-app-ico { width: 16px; height: 16px; border-radius: 4px; flex-shrink: 0; mix-blend-mode: darken; display: block; }
  .pp-app-cta:hover { border-color: #D6C7B4; }
  .pp-app-cta:active { transform: scale(.99); }
  .pp-app-cta:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  @media (prefers-reduced-motion: reduce) { .pp-app-cta { transition: none; } }
"""


def app_cta_html() -> str:
    """피클 앱(미니앱) 스토어 페이지로 보내는 B안 필 버튼 1개 — 믹스 3장 바로 아래·푸터 위."""
    return f'<a class="{APP_CTA_CLASS}" href="{APP_CTA_URL}" target="_blank" rel="noopener">{APP_CTA_ICON_HTML}{APP_CTA_TEXT}</a>'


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
        f"{app_cta_html()}"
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
    if text.count(f'href="{APP_CTA_URL}"') != 1 or text.count(f'class="{APP_CTA_CLASS}"') != 1:
        raise SystemExit(f"[검증 실패] {label}: 피클 앱 역유입 필 버튼이 정확히 1개가 아닙니다.")
    if text.find(f'class="{APP_CTA_CLASS}"') < text.find('<section class="mix"'):
        raise SystemExit(f"[검증 실패] {label}: 피클 앱 필 버튼이 믹스 카드 3장 아래에 있지 않습니다.")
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
