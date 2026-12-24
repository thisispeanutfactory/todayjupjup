#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""오늘의 줍줍 — events.json 구조화 필드 보강 (type · minutes · steps)

기존에 검증된 필드(title · how · channel · note · category)만 읽어서
진행 중 이벤트(deadline >= 오늘, Asia/Seoul)에 아래 3개 필드를 결정적으로 덧붙인다.

  - type    : "퀴즈" | "설문" | "댓글" | "투표" | "응모" | "선착순"
  - minutes : 예상 참여 시간 정수(1 · 2 · 3 · 5분) — note에 적힌 문항·페이지·소요시간에서 추정
  - steps   : 참여 단계 2~3개 배열 — how · channel · note에 맞춘 짧은 안내

중요:
  * note · title · url · deadline · winners · how · category · org 등 기존 필드는 절대 바꾸지 않는다.
  * 같은 입력이면 항상 같은 출력이 나온다(난수·현재 시각 없음). 다시 실행해도 결과가 같다.
  * 확인되지 않은 값을 지어내지 않는다 — note에 단서가 없으면 유형별 기본값을 쓴다.

CLI:
  python3 enrich_events.py            # today-jupjup/events.json을 보강(다른 필드는 그대로, 들여쓰기 유지)
  python3 enrich_events.py --check    # 파일을 쓰지 않고 보강 결과만 요약 출력
build_seo.py는 매 빌드 때 이 모듈의 enrich_active_events()를 호출하고
events.json을 압축(separators) 형식으로 다시 쓴다.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
EVENT_TYPES = ("퀴즈", "설문", "댓글", "투표", "응모", "선착순")
ALLOWED_MINUTES = (1, 2, 3, 5)

# ── 유형 분류 규칙 (우선순위: 선착순 → 퀴즈 → 투표 → 설문 → 댓글 → 응모) ──

_FIRSTCOME_RE = re.compile(r"선착순|선착\s")
_QUIZ_RE = re.compile(
    r"퀴즈|초성|낱말|가로세로|십자말|빈칸|퍼즐|보물찾기|능력고사|미로\s*탈출|맞혀라|맞히기|"
    r"이모지|수수께끼|짝맞추기|암호|정답(?!\s*상)|OX(?![a-z])|[Qq][Uu][Ii][Zz]"
)
_VOTE_RE = re.compile(r"투표|국민심사|MVP|뽑아\s*주|뽑는")
_SURVEY_RE = re.compile(
    r"설문|만족도|수요\s*조사|수요조사|실태|여론\s*조사|여론조사|인지도|체감도|인식\s*조사|"
    r"정책\s*수요|조사(?!\s*기간)"
)
# '댓글 요건 없이' · '댓글 없이'처럼 댓글을 부정하는 구절은 댓글 신호에서 뺀다.
_COMMENT_NEG_RE = re.compile(r"[^·.]{0,24}댓글[^·.]{0,14}(?:없이|없|불필요)[^·.]{0,24}")


def _has_comment_signal(text: str) -> bool:
    return "댓글" in _COMMENT_NEG_RE.sub("", text)


def classify_type(ev: dict) -> str:
    """title · note · how · channel만으로 유형을 결정적으로 분류한다."""
    title = str(ev.get("title") or "")
    note = str(ev.get("note") or "")
    text = f"{title} {note}"

    if "선착순" in title or (_FIRSTCOME_RE.search(text) and "추첨" not in note):
        # 제목에 "선착순"이 있거나, 메모에 선착순이 있고 추첨이 아닌 경우만 선착순으로 본다
        # (예: '주차별 추첨 99명 + 선착순 2,000명 커피 쿠폰'처럼 추첨이 본 참여인 이벤트는 응모로 둔다)
        return "선착순"
    if _QUIZ_RE.search(title) or _QUIZ_RE.search(note):
        return "퀴즈"
    if _VOTE_RE.search(text):
        return "투표"
    if _SURVEY_RE.search(text):
        return "설문"
    if _has_comment_signal(title) or _has_comment_signal(note):
        return "댓글"
    return "응모"


# ── 예상 소요 시간(분) 추정 ──


def _bucket_minutes(minutes: float) -> int:
    """1 · 2 · 3 · 5 중 가장 가까운(올림) 값."""
    if minutes <= 1:
        return 1
    if minutes <= 2:
        return 2
    if minutes <= 3:
        return 3
    return 5


_MIN_RANGE_RE = re.compile(r"약?\s*(\d+)\s*~\s*(\d+)\s*분")
_MIN_SINGLE_RE = re.compile(
    r"약\s*(\d+(?:\.\d+)?)\s*분|(\d+(?:\.\d+)?)\s*분\s*(?:이내|정도|소요)|(\d+)\s*분이면"
)
_SEC_RE = re.compile(r"(\d+)\s*초\s*(?:제한|이내)")
_QUESTION_RE = re.compile(r"(\d+)\s*문항")
_PAGE_RE = re.compile(r"(\d+)\s*(?:페이지|쪽)")


def estimate_minutes(ev: dict, etype: str) -> int:
    title = str(ev.get("title") or "")
    note = str(ev.get("note") or "")
    text = f"{title} {note}"

    # 1) note에 적힌 명시적 소요시간(예: '약 3분', '1~2분', '10분 이내', '30초 제한')을 먼저 존중한다.
    m = _MIN_RANGE_RE.search(text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return _bucket_minutes((lo + hi) / 2)
    m = _MIN_SINGLE_RE.search(text)
    if m:
        val = float(m.group(1) or m.group(2) or m.group(3))
        return _bucket_minutes(val)
    m = _SEC_RE.search(text)
    if m:
        return 1

    # 2) 문항 수·페이지 수 단서
    qs = [int(x) for x in _QUESTION_RE.findall(text)]
    ps = [int(x) for x in _PAGE_RE.findall(text)]
    by_q = None
    if qs:
        q = max(qs)
        by_q = 1 if q <= 3 else 2 if q <= 8 else 3 if q <= 15 else 5
    by_p = None
    if ps:
        p = max(ps)
        by_p = 1 if p <= 0 else 2 if p == 1 else 3 if p <= 4 else 5
    if by_q is not None or by_p is not None:
        return max(x for x in (by_q, by_p) if x is not None)

    # 3) 유형별 기본값 (단서가 없을 때만)
    if etype == "퀴즈":
        # 설문·의견 조사·회원가입이 함께 있는 퀴즈는 시간이 더 걸린다.
        if re.search(r"설문|의견\s*조사", text) or "회원가입" in note:
            return 3 if "회원가입" in note and re.search(r"조사|설문", text) else 2
        # 가로세로 낱말·퍼즐·암호·영상 퀴즈처럼 손이 더 가는 유형
        if re.search(r"가로세로|낱말|십자말|퍼즐|보물찾기|미로|짝맞추기|암호|영상", text):
            return 2
        return 1
    if etype == "댓글":
        if re.search(r"설문|시청|영상", text):
            return 2
        return 1
    if etype == "투표":
        return 2
    if etype == "설문":
        return 3
    if etype == "선착순":
        return 1
    return 2  # 응모


# ── 참여 단계(steps) 생성 ──


def build_steps(ev: dict, etype: str) -> list[str]:
    how = str(ev.get("how") or "").strip()
    channel = str(ev.get("channel") or "")
    note = str(ev.get("note") or "")
    title = str(ev.get("title") or "")
    text = f"{title} {note}"

    has_form = any(
        k in channel
        for k in ("폼", "Form", "form", "설문", "스모어", "smore", "왈라", "walla", "intraplus", "surveys.kr")
    )
    has_comment = _has_comment_signal(text)
    has_capture = ("캡처" in note) or ("인증 화면" in note) or ("인증샷" in note)
    kakao_channel = "카카오톡 채널" in channel

    if etype == "퀴즈":
        if how == "SNS":
            if has_comment and has_form:
                return ["공식 SNS 계정 팔로우·게시물 확인", "정답 확인 후 댓글 작성", "참여 폼 제출"]
            if has_comment:
                return ["공식 SNS 계정 팔로우·게시물 확인", "정답 확인 후 댓글 작성"]
            return ["공식 SNS 계정 팔로우·게시물 확인", "정답 확인 후 입력", "참여 폼 제출"]
        if how == "본인인증":
            return ["본인인증 후 이벤트 페이지 열기", "정답 확인 후 입력", "제출 완료"]
        if how in ("회원 로그인", "네이버 로그인", "카카오 로그인"):
            return ["공식 사이트 로그인", "정답 확인 후 입력", "제출 완료"]
        if how == "앱":
            return ["앱 로그인 후 이벤트 접속", "정답 확인 후 입력", "제출 완료"]
        # 무로그인(폼·공식 페이지·홈페이지 공통)
        return ["공식 이벤트 페이지 열기", "정답 확인 후 입력", "제출 완료"]

    if etype == "설문":
        if how == "SNS":
            if has_form and (has_capture or has_comment):
                return ["공식 SNS 계정 팔로우·게시물 확인", "설문 응답 및 인증 화면 제출", "제출 완료"]
            if has_form:
                return ["공식 SNS 계정 팔로우·게시물 확인", "설문 응답", "제출 완료"]
            return ["공식 SNS 계정 팔로우·게시물 확인", "설문 응답 후 참여 인증", "제출 완료"]
        if how == "본인인증":
            return ["본인인증 후 공식 사이트 접속", "설문 응답", "제출 완료"]
        if how in ("회원 로그인", "네이버 로그인", "카카오 로그인"):
            return ["공식 사이트 로그인", "설문 응답", "제출 완료"]
        if how == "앱":
            return ["앱 로그인 후 설문 접속", "설문 응답", "제출 완료"]
        if how == "무로그인" and has_form:
            return ["공식 이벤트 페이지 열기", "질문 응답 및 연락처 입력", "제출 완료"]
        return ["공식 이벤트 페이지 열기", "설문 응답 후 연락처 입력", "제출 완료"]

    if etype == "투표":
        if how == "SNS":
            if has_form:
                return ["공식 SNS 계정 팔로우·게시물 확인", "후보 선택 후 참여 폼 제출", "제출 완료"]
            return ["공식 SNS 계정 팔로우·게시물 확인", "후보 선택 후 인증 제출", "제출 완료"]
        if how == "본인인증":
            return ["본인인증 후 공식 사이트 접속", "후보 선택", "투표 제출"]
        if how in ("회원 로그인", "네이버 로그인", "카카오 로그인"):
            return ["공식 사이트 로그인", "후보 선택", "투표 제출"]
        if how == "앱":
            return ["앱 로그인 후 투표 접속", "후보 선택", "투표 제출"]
        return ["공식 이벤트 페이지 열기", "후보 선택 후 연락처 입력", "제출 완료"]

    if etype == "댓글":
        if how == "SNS":
            if has_form:
                return ["공식 SNS 계정 팔로우·게시물 확인", "댓글 작성", "참여 폼 제출"]
            return ["공식 SNS 계정 팔로우·게시물 확인", "게시물 좋아요·댓글 작성"]
        if has_form:
            return ["공식 이벤트 페이지 열기", "댓글 작성", "참여 폼 제출"]
        return ["공식 이벤트 페이지 열기", "댓글 작성", "제출 완료"]

    if etype == "선착순":
        return ["공식 이벤트 페이지 열기", "선착순 참여 신청", "제출 완료"]

    # 응모
    if how == "SNS":
        if has_form and has_capture:
            return ["공식 SNS 계정 팔로우·게시물 확인", "인증 화면 캡처", "참여 폼 제출"]
        if has_form:
            return ["공식 SNS 계정 팔로우·게시물 확인", "참여 내용 작성", "참여 폼 제출"]
        return ["공식 SNS 계정 팔로우·게시물 확인", "참여 인증 후 응모"]
    if how == "카카오 로그인":
        if kakao_channel:
            return ["카카오톡 채널 친구 추가", "이벤트 응모 후 이름·연락처 입력", "제출 완료"]
        return ["카카오 로그인 후 이벤트 접속", "참여 내용 입력", "제출 완료"]
    if how == "본인인증":
        return ["본인인증 후 공식 사이트 접속", "참여 내용 입력", "제출 완료"]
    if how == "앱":
        return ["앱 로그인 후 이벤트 접속", "참여 내용 입력", "제출 완료"]
    if how in ("회원 로그인", "네이버 로그인"):
        return ["공식 사이트 로그인", "참여 내용 입력", "제출 완료"]
    if how == "무로그인":
        if has_form:
            return ["공식 이벤트 페이지 열기", "신청 내용·연락처 입력", "제출 완료"]
        return ["공식 이벤트 페이지 열기", "참여 내용 작성", "제출 완료"]
    return ["공식 이벤트 페이지 열기", "참여 내용 입력", "제출 완료"]


# ── 보강 본체 ──


def _deadline_str(ev: dict) -> str:
    return str(ev.get("deadline") or "")


def is_active_event(ev: dict, today: date) -> bool:
    """deadline(YYYY-MM-DD)이 오늘 이후인 이벤트."""
    return _deadline_str(ev) >= today.isoformat()


def enrich_event(ev: dict) -> bool:
    """이벤트 1건에 type · minutes · steps를 덧붙인다. 기존 필드는 건드리지 않는다."""
    etype = classify_type(ev)
    ev["type"] = etype
    ev["minutes"] = estimate_minutes(ev, etype)
    ev["steps"] = build_steps(ev, etype)
    return True


def enrich_active_events(data: dict, today: date) -> int:
    """data['events'] 중 진행 중(deadline >= today) 이벤트만 유형·시간·단계로 보강한다."""
    count = 0
    for ev in data.get("events") or []:
        if not isinstance(ev, dict):
            continue
        if not is_active_event(ev, today):
            continue
        enrich_event(ev)
        count += 1
    return count


def compact_json(data: dict) -> str:
    """events.json 압축 직렬화 — 공백 제거, 한글은 그대로(ensure_ascii=False)."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def main() -> int:
    ap = argparse.ArgumentParser(description="오늘의 줍줍 events.json 구조화 필드 보강")
    ap.add_argument("--root", default=str(ROOT), help="today-jupjup 폴더")
    ap.add_argument("--as-of", default=None, help="기준 날짜 YYYY-MM-DD (기본: 오늘 KST)")
    ap.add_argument("--check", action="store_true", help="파일을 쓰지 않고 요약만 출력")
    ap.add_argument("--compact", action="store_true", help="events.json을 압축 형식으로 저장")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    path = root / "events.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    today = date.fromisoformat(args.as_of) if args.as_of else datetime.now(KST).date()

    n = enrich_active_events(data, today)
    from collections import Counter

    types = Counter(ev.get("type") for ev in data.get("events") or [] if isinstance(ev, dict) and is_active_event(ev, today))
    mins = Counter(ev.get("minutes") for ev in data.get("events") or [] if isinstance(ev, dict) and is_active_event(ev, today))
    print(f"[enrich_events] 기준일 {today.isoformat()} · 진행 중 {n}건 보강")
    print("  type: " + " · ".join(f"{k} {v}" for k, v in types.most_common()))
    print("  minutes: " + " · ".join(f"{k}분 {v}" for k, v in sorted(mins.items())))

    if not args.check:
        if args.compact:
            path.write_text(compact_json(data) + "\n", encoding="utf-8")
        else:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"  저장: {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
