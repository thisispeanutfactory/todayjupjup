#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick — 허브 전용 OG 썸네일 14종 (og/{slug}.png, 1200×630) · v7

  python3 today-jupjup/make_og_hubs.py                # 14종 전부
  python3 today-jupjup/make_og_hubs.py food quiz      # 특정 허브만

메인(make_og.py, v7)과 같은 엔진(레이아웃·폰트·색)을 쓰고 허브마다 카피·알약·우측 카드 2장만 바뀐다.
카피·알약·카드 문구는 downloads/og_v7_style1_all_preview.html의 14개 허브를 1:1 그대로 옮겼다.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import make_og

ROOT = Path(__file__).resolve().parent
OG_DIR = ROOT / "og"
OG_VERSION = "7"   # og:image URL 쿼리 ?v=7 — 메인·전 허브 공통

HUB_OG: dict[str, dict] = {
    "hot": {
        "label": "인기",
        "hl": "지금 가장 많이<br><em>참여하는 인기 이벤트</em>",
        "pills": ["실시간 랭킹", "무로그인", "검증 완료"],
        "cards": [
            {"tag": "HOT 1위", "green": False, "title": "오늘의 1위 무료 커피 이벤트", "sub": "가장 많이 본 페이지"},
            {"tag": "HOT 2위", "green": True, "title": "참여율 급상승 설문 조사", "sub": "모바일 상품권 · 3분 이내"},
        ],
    },
    "food": {
        "label": "맛집",
        "hl": "오늘 서울·전국<br><em>꼭 가볼 맛집 TOP 10</em>",
        "pills": ["수도권 5", "지방 5", "광고 0건"],
        "cards": [
            {"tag": "서울 · 1위", "green": False, "title": "지금 웨이팅 터지는 로컬 맛집", "sub": "시그니처 메뉴 · 대표 가격"},
            {"tag": "지방 · 2위", "green": True, "title": "체인점 뺀 지역 원조 핫플", "sub": "방문 팁 · 피크 시간 정리"},
        ],
    },
    "cafe": {
        "label": "카페",
        "hl": "요즘 뜨는 동네<br><em>카페·빵집 TOP 10</em>",
        "pills": ["로컬 단독", "수도권·지방", "광고 0건"],
        "cards": [
            {"tag": "베이커리 · 1위", "green": False, "title": "오픈런 품절 대란 동네 빵집", "sub": "시그니처 · 구매 팁"},
            {"tag": "로스터리 · 2위", "green": True, "title": "지금 검색 급상승 단독 카페", "sub": "대표 음료 · 가격대"},
        ],
    },
    "issue": {
        "label": "이슈",
        "hl": "오늘 꼭 알아야 할<br><em>실시간 이슈 TOP 10</em>",
        "pills": ["24시간 검증", "핵심 3줄", "중립 요약"],
        "cards": [
            {"tag": "경제 · 생활", "green": False, "title": "오늘 가장 화제인 뉴스 요약", "sub": "배경 · 핵심 포인트 3개"},
            {"tag": "IT · 사회", "green": True, "title": "놓치면 아쉬운 오늘의 소식", "sub": "오전·오후 하루 2번 갱신"},
        ],
    },
    "trend": {
        "label": "실검",
        "hl": "지금 가장 많이<br><em>검색하는 실시간 키워드</em>",
        "pills": ["급상승", "배경 요약", "하루 2회"],
        "cards": [
            {"tag": "급상승 1위", "green": False, "title": "지금 포털 상위권 키워드", "sub": "이유 1줄 · 핵심 정리"},
            {"tag": "급상승 2위", "green": True, "title": "SNS 확산 중인 화제어", "sub": "가짜 뉴스·광고 제외"},
        ],
    },
    "quiz": {
        "label": "퀴즈",
        "hl": "오늘의 퀴즈 정답,<br><em>한 번에 빠르게 확인</em>",
        "pills": ["교차 검증", "쏠퀴즈", "캐시워크"],
        "cards": [
            {"tag": "자정 공개", "green": False, "title": "신한 쏠퀴즈 · KB 스타퀴즈", "sub": "독립 출처 2곳 교차 확인"},
            {"tag": "오늘 정답", "green": True, "title": "캐시워크 · 비트버니 · 토스", "sub": "조기 마감 주의 안내 포함"},
        ],
    },
    "deal": {
        "label": "특가",
        "hl": "오늘 놓치면 아쉬운<br><em>특가 · 1+1 TOP 10</em>",
        "pills": ["편의점 1+1", "카페 할인", "마트·배달"],
        "cards": [
            {"tag": "편의점 · 마트", "green": False, "title": "GS25 · CU · 이마트 행사", "sub": "종료일 남은 알짜만 선별"},
            {"tag": "카페 · 배달", "green": True, "title": "커피 할인 · 배달앱 쿠폰", "sub": "매일 오전 7시 업데이트"},
        ],
    },
    "saju": {
        "label": "사주",
        "hl": "오늘의 사주·운세,<br><em>가볍게 보고 가세요</em>",
        "pills": ["무료 풀이", "생년월일", "저장 없음"],
        "cards": [
            {"tag": "오늘 운세", "green": False, "title": "재물 · 연애 · 직장 한눈에", "sub": "입력값 외부 전송 없음"},
            {"tag": "사주팔자", "green": True, "title": "타고난 성향·오행 분석", "sub": "광고 없는 깔끔한 화면"},
        ],
    },
    "lotto": {
        "label": "로또",
        "hl": "로또·연금복권<br><em>당첨번호 한눈에 확인</em>",
        "pills": ["최신 회차", "당첨금", "번호 추천"],
        "cards": [
            {"tag": "동행복권", "green": False, "title": "최신 회차 1등 번호·당첨금", "sub": "모바일 3초 확인"},
            {"tag": "가벼운 재미", "green": True, "title": "오늘의 행운 번호 뽑기", "sub": "광고·로그인 없이 바로"},
        ],
    },
    "giftcard": {
        "label": "기프티콘",
        "hl": "무료 기프티콘<br><em>이벤트만 모아 보기</em>",
        "pills": ["커피·상품권", "매일 갱신", "마감 임박"],
        "cards": [
            {"tag": "커피 쿠폰", "green": False, "title": "스타벅스·아메리카노 추첨", "sub": "진행 중 공고만 선별"},
            {"tag": "상품권", "green": True, "title": "편의점·배민 모바일 상품권", "sub": "종료 건 자동 제외"},
        ],
    },
    "naverpay": {
        "label": "네이버페이",
        "hl": "네이버페이 포인트<br><em>무료 이벤트 모음</em>",
        "pills": ["Npay 적립", "설문·퀴즈", "검증 완료"],
        "cards": [
            {"tag": "포인트 적립", "green": False, "title": "공공기관·기업 설문 Npay", "sub": "조건·마감일 한눈에"},
            {"tag": "간편 참여", "green": True, "title": "퀴즈·댓글 포인트 이벤트", "sub": "유료 결제 필수 제외"},
        ],
    },
    "no-login": {
        "label": "무로그인",
        "hl": "로그인 없이<br><em>바로 참여하는 이벤트</em>",
        "pills": ["가입 0회", "본인인증 X", "SNS X"],
        "cards": [
            {"tag": "초간편", "green": False, "title": "이름·번호만으로 1분 응모", "sub": "네이버폼 · 구글폼 중심"},
            {"tag": "검증 완료", "green": True, "title": "로그인·인증 걸린 건 제외", "sub": "실제 폼 상태 자동 확인"},
        ],
    },
    "survey": {
        "label": "설문",
        "hl": "3분 이내 끝나는<br><em>설문·리서치 모음</em>",
        "pills": ["공공기관", "만족도 조사", "선착순"],
        "cards": [
            {"tag": "약 1~3분", "green": False, "title": "지자체·기관 정책 설문조사", "sub": "기프티콘·상품권 추첨"},
            {"tag": "무로그인", "green": True, "title": "누구나 참여 가능한 리서치", "sub": "예상 소요 시간 표시"},
        ],
    },
    "deadline": {
        "label": "마감 임박",
        "hl": "오늘·내일 마감되는<br><em>이벤트 총정리</em>",
        "pills": ["오늘 마감", "내일 마감", "놓치기 전"],
        "cards": [
            {"tag": "D-DAY", "green": False, "title": "오늘 밤 자정 종료 이벤트", "sub": "당첨 확률 높은 무로그인"},
            {"tag": "D-1", "green": True, "title": "내일 마감 기프티콘 공고", "sub": "남은 시간 확인하고 참여"},
        ],
    },
}


def hub_og_path(slug: str) -> Path:
    return OG_DIR / f"{slug}.png"


def make_hub(slug: str) -> Path:
    return make_og.render(HUB_OG[slug], hub_og_path(slug))


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick 허브 전용 OG 이미지 14종 (v7)")
    ap.add_argument("slugs", nargs="*", help="만들 허브 slug (생략 시 14종 전부)")
    args = ap.parse_args()
    slugs = args.slugs or list(HUB_OG)
    unknown = [s for s in slugs if s not in HUB_OG]
    if unknown:
        raise SystemExit(f"[오류] 알 수 없는 허브 slug: {unknown}")
    for slug in slugs:
        make_hub(slug)
    print(f"[make_og_hubs v7] 완료: {len(slugs)}종 → {OG_DIR.relative_to(ROOT)}/{{slug}}.png (v={OG_VERSION})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
