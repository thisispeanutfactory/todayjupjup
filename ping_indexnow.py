#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick — IndexNow 핑 스크립트 (네이버·Bing 등 검색엔진에 변경 알림)

배포가 끝난 뒤(푸시 후 보통 30초~1분) 실행하세요.

  python3 today-jupjup/ping_indexnow.py            # 글로벌(api.indexnow.org) + 네이버 + Bing에 POST
  python3 today-jupjup/ping_indexnow.py --global-only
  python3 today-jupjup/ping_indexnow.py --events-only --chunk-size 200   # sitemap의 진행 중 /e/{id}/ 전체를 청크로 추가 전송
  python3 today-jupjup/build_seo.py --ping         # 빌드 직후 이 스크립트를 이어서 실행

동작:
  1) today-jupjup/ 폴더에서 `{key}.txt`(16진수 IndexNow 키 파일)를 찾아 내용이 키와 같은지 확인
  2) `https://peanutpick.com/{key}.txt`가 실제로 배포되어 키 문자열을 돌려주는지 확인
  3) IndexNow API(POST JSON)로 URL 목록 전송 — HTTP 200 또는 202면 성공
     · api.indexnow.org(글로벌, 참여 검색엔진 공유) · searchadvisor.naver.com(네이버) · www.bing.com(Bing)
  4) 기본 목록(DEFAULT_PATHS)에 더해, 정적 분할 페이지(`/{slug}/page/N/`·`/month/YYYY-MM/page/N/`)는
     sitemap.xml의 <loc>과 실제 생성된 `page/*/index.html`에서 자동으로 수집해 포함한다(중복 제거).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "peanutpick.com"
SITE = f"https://{HOST}"
KEY_RE = re.compile(r"^[0-9a-fA-F]{8,128}\.txt$")

ENDPOINTS = {
    "global": ("IndexNow 글로벌 (api.indexnow.org)", "https://api.indexnow.org/indexnow"),
    "naver": ("네이버 서치어드바이저 (searchadvisor.naver.com)", "https://searchadvisor.naver.com/indexnow"),
    "bing": ("Bing (www.bing.com)", "https://www.bing.com/indexnow"),
}

# build_seo.py·build_rss가 갱신하는, 실제로 내용이 바뀐 URL들 (카테고리별 정적 랜딩 페이지 7종·가이드·RSS 포함)
DEFAULT_PATHS = [
    "/",
    "/bird-event/",
    "/coffee/",
    "/giftcard/",
    "/voucher/",
    "/deadline/",
    "/no-login/",
    "/survey/",
    "/big/",
    "/sns/",
    "/naverpay/",
    "/apptech/",
    "/month/2027-01/",
    "/brand/starbucks/",
    "/brand/baemin/",
    "/brand/oliveyoung/",
    "/brand/cvs/",
    "/public/",
    "/guide/",
    "/answers/",
    "/hot/",
    "/calendar/",
    "/saju/",
    "/lotto/",
    "/food/",
    "/food.json",
    "/issue/",
    "/issue.json",
    "/trend/",
    "/trend.json",
    "/cafe/",
    "/cafe.json",
    "/quiz/",
    "/quiz.json",
    "/deal/",
    "/deal.json",
    "/ended/",
    "/about/",
    "/advertise/",
    "/contact/",
    "/terms/",
    "/privacy",
    "/llms.txt",
    "/llms-full.txt",
    "/events.json",
    "/events-active.json",
    "/events-no-login.json",
    "/sitemap.xml",
    "/rss.xml",
    "/calendar.ics",
]
OK_CODES = (200, 202)


def food_slug_paths(root: Path) -> list[str]:
    """food.json에 있는 매장별 페이지(/food/{slug}/) 경로 목록. 파일이 없으면 빈 목록."""
    try:
        data = json.loads((root / "food.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    slugs = [str(it.get("slug") or "").strip() for it in (data.get("items") or []) if isinstance(it, dict)]
    return [f"/food/{s}/" for s in slugs if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", s)]


def issue_slug_paths(root: Path) -> list[str]:
    """issue.json에 있는 이슈별 페이지(/issue/{slug}/) 경로 목록. 파일이 없으면 빈 목록."""
    try:
        data = json.loads((root / "issue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    slugs = [str(it.get("slug") or "").strip() for it in (data.get("items") or []) if isinstance(it, dict)]
    return [f"/issue/{s}/" for s in slugs if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", s)]


def trend_slug_paths(root: Path) -> list[str]:
    """trend.json에 있는 키워드별 페이지(/trend/{slug}/) 경로 목록. 파일이 없으면 빈 목록."""
    try:
        data = json.loads((root / "trend.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    slugs = [str(it.get("slug") or "").strip() for it in (data.get("items") or []) if isinstance(it, dict)]
    return [f"/trend/{s}/" for s in slugs if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", s)]


def cafe_slug_paths(root: Path) -> list[str]:
    """cafe.json에 있는 매장별 페이지(/cafe/{slug}/) 경로 목록. 파일이 없으면 빈 목록."""
    try:
        data = json.loads((root / "cafe.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    slugs = [str(it.get("slug") or "").strip() for it in (data.get("items") or []) if isinstance(it, dict)]
    return [f"/cafe/{s}/" for s in slugs if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", s)]


def quiz_slug_paths(root: Path) -> list[str]:
    """quiz.json에 있는 퀴즈별 페이지(/quiz/{slug}/) 경로 목록. 파일이 없으면 빈 목록."""
    try:
        data = json.loads((root / "quiz.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    slugs = [str(it.get("slug") or "").strip() for it in (data.get("items") or []) if isinstance(it, dict)]
    return [f"/quiz/{s}/" for s in slugs if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", s)]


def deal_slug_paths(root: Path) -> list[str]:
    """deal.json에 있는 특가별 페이지(/deal/{slug}/) 경로 목록. 파일이 없으면 빈 목록."""
    try:
        data = json.loads((root / "deal.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    slugs = [str(it.get("slug") or "").strip() for it in (data.get("items") or []) if isinstance(it, dict)]
    return [f"/deal/{s}/" for s in slugs if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", s)]


# 정적 분할 페이지 경로 — `/{slug}/page/N/` 및 `/month/YYYY-MM/page/N/` (예: /giftcard/page/2/, /month/2027-01/page/3/)
SPLIT_PAGE_RE = re.compile(r"^/(?:[^/]+|month/\d{4}-\d{2})/page/[0-9]+/$")


def split_page_paths(root: Path) -> list[str]:
    """정적 분할 페이지(…/page/N/) 경로 목록 — sitemap.xml의 <loc>과 실제 생성된 `page/*/index.html`에서 자동 수집.

    - sitemap.xml: `https://peanutpick.com/{path}` loc 중 분할 페이지 패턴만 추린다.
    - 파일시스템: `{base}/page/{N}/index.html` (예: giftcard/page/2/index.html, month/2027-01/page/3/index.html).
    - 두 출처를 합친 뒤 중복을 제거하고, 사이트 경로 → 페이지 번호 오름차순으로 돌려준다.
    """
    found: set[str] = set()
    # 1) sitemap.xml <loc>
    try:
        sm = (root / "sitemap.xml").read_text(encoding="utf-8")
    except OSError:
        sm = ""
    for m in re.finditer(r"<loc>\s*([^<]+?)\s*</loc>", sm):
        loc = m.group(1).strip()
        if loc.startswith(SITE + "/"):
            p = loc[len(SITE):]
            if SPLIT_PAGE_RE.match(p):
                found.add(p)
    # 2) 실제 생성된 page/*/index.html
    for idx in root.rglob("index.html"):
        try:
            rel = idx.parent.relative_to(root).as_posix()
        except ValueError:
            continue
        p = "/" + rel + "/"
        if SPLIT_PAGE_RE.match(p):
            found.add(p)

    def sort_key(p: str) -> tuple[str, int]:
        base, _, tail = p.rstrip("/").rpartition("/page/")
        try:
            return (base, int(tail))
        except ValueError:
            return (base, 0)

    return sorted(found, key=sort_key)


EVENT_DETAIL_RE = re.compile(r"^/e/[^/]+/$")


def event_detail_paths(root: Path) -> list[str]:
    """sitemap.xml에 수록된 진행 중 이벤트 상세(/e/{id}/) 경로만 수집한다(마감 상세는 sitemap에 없음)."""
    try:
        sm = (root / "sitemap.xml").read_text(encoding="utf-8")
    except OSError:
        sm = ""
    found: set[str] = set()
    for m in re.finditer(r"<loc>\s*([^<]+?)\s*</loc>", sm):
        loc = m.group(1).strip()
        if loc.startswith(SITE + "/"):
            p = loc[len(SITE):]
            if EVENT_DETAIL_RE.match(p):
                found.add(p)
    return sorted(found)


def find_key_file(root: Path) -> tuple[Path, str]:
    candidates = [p for p in root.iterdir() if p.is_file() and KEY_RE.match(p.name)]
    if not candidates:
        raise SystemExit(
            f"[오류] {root} 에서 IndexNow 키 파일({{32자리 16진수}}.txt)을 찾지 못했습니다."
        )
    if len(candidates) > 1:
        names = ", ".join(sorted(p.name for p in candidates))
        raise SystemExit(f"[오류] IndexNow 키 파일이 여러 개입니다: {names}")
    key_file = candidates[0]
    key = key_file.stem
    body = key_file.read_text(encoding="utf-8").strip()
    if body != key:
        raise SystemExit(f"[오류] {key_file.name} 내용이 파일 이름(키)과 다릅니다.")
    return key_file, key


def check_live_key(key: str, timeout: int = 20) -> tuple[bool, str]:
    url = f"{SITE}/{key}.txt"
    req = urllib.request.Request(url, headers={"User-Agent": "peanutpick-indexnow/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            body = res.read(4096).decode("utf-8", "replace").strip()
            ok = res.status == 200 and body == key
            return ok, f"HTTP {res.status} · body={'OK(키 일치)' if body == key else repr(body[:80])}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return False, f"요청 실패: {e}"


def post_json(url: str, payload: dict, timeout: int = 30) -> tuple[int | None, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": f"peanutpick-indexnow/1.0 (+{SITE}/)",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, res.read().decode("utf-8", "replace").strip()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace").strip()
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick IndexNow 핑")
    ap.add_argument("--root", default=str(ROOT), help="today-jupjup 폴더 (기본: 이 스크립트가 있는 폴더)")
    ap.add_argument("--endpoint", action="append", choices=sorted(ENDPOINTS), help="전송할 엔드포인트(여러 번 지정 가능)")
    ap.add_argument("--global-only", action="store_true", help="api.indexnow.org 글로벌 엔드포인트에만 전송")
    ap.add_argument("--skip-key-check", action="store_true", help="라이브 키 파일 확인을 건너뜀")
    ap.add_argument("--events-only", action="store_true", help="기본 목록 대신 sitemap.xml의 진행 중 /e/{id}/ URL만 청크로 나눠 추가 전송")
    ap.add_argument("--chunk-size", type=int, default=200, help="한 요청에 담는 URL 수 (기본 200 · 최대 10000)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    key_file, key = find_key_file(root)
    key_location = f"{SITE}/{key_file.name}"
    paths = list(DEFAULT_PATHS)
    for p in food_slug_paths(root):
        if p not in paths:
            paths.insert(paths.index("/ended/"), p)
    for p in issue_slug_paths(root):
        if p not in paths:
            paths.insert(paths.index("/ended/"), p)
    for p in trend_slug_paths(root):
        if p not in paths:
            paths.insert(paths.index("/ended/"), p)
    for p in cafe_slug_paths(root):
        if p not in paths:
            paths.insert(paths.index("/ended/"), p)
    for p in quiz_slug_paths(root):
        if p not in paths:
            paths.insert(paths.index("/ended/"), p)
    for p in deal_slug_paths(root):
        if p not in paths:
            paths.insert(paths.index("/ended/"), p)
    event_paths: list[str] = []
    if args.events_only:
        event_paths = event_detail_paths(root)
        paths = event_paths
    else:
        split_paths = split_page_paths(root)
        added_split = 0
        for p in split_paths:
            if p not in paths:
                paths.append(p)
                added_split += 1
    urls = [SITE + p for p in paths]

    print(f"[indexnow] 키 파일: {key_file.name} ({len(key)}자)")
    print(f"[indexnow] keyLocation: {key_location}")
    if args.events_only:
        print(f"[indexnow] 진행 중 /e/ URL 수집(sitemap.xml): {len(event_paths)}개")
    else:
        print(f"[indexnow] 분할 페이지 URL 자동 수집: {len(split_paths)}개(신규 추가 {added_split}개)")
    if len(urls) <= 250:
        print(f"[indexnow] 전송 URL {len(urls)}개: " + ", ".join(urls))
    else:
        print(f"[indexnow] 전송 URL {len(urls)}개: " + ", ".join(urls[:3]) + " … (이하 생략)")

    if not args.skip_key_check:
        ok, detail = check_live_key(key)
        print(f"[indexnow] 라이브 키 확인: {'통과' if ok else '실패'} — {detail}")
        if not ok:
            print(
                "[indexnow] 키 파일이 아직 배포되지 않았습니다. GitHub push 후 Cloudflare Pages 배포가 끝난 뒤 다시 실행하세요."
            )
            return 2

    if args.global_only:
        chosen = ["global"]
    elif args.endpoint:
        chosen = args.endpoint
    else:
        chosen = ["global", "naver", "bing"]

    if not urls:
        print("[indexnow] 전송할 URL이 없습니다.")
        return 1
    chunk_size = max(1, min(10000, int(args.chunk_size)))
    chunks = [urls[i:i + chunk_size] for i in range(0, len(urls), chunk_size)]
    if len(chunks) > 1:
        print(f"[indexnow] 청크 분할: {len(urls)}개 URL → {len(chunks)}청크 × {chunk_size}개")

    all_ok = True
    total_requests = 0
    for ci, chunk in enumerate(chunks, 1):
        payload = {"host": HOST, "key": key, "keyLocation": key_location, "urlList": chunk}
        prefix = f"[{ci}/{len(chunks)}] " if len(chunks) > 1 else ""
        for name in chosen:
            label, endpoint = ENDPOINTS[name]
            code, body = post_json(endpoint, payload)
            ok = code in OK_CODES
            all_ok = all_ok and ok
            total_requests += 1
            brief_body = " ".join(body.split())[:200] if body else ""
            print(f"[indexnow] {prefix}{label}: HTTP {code if code is not None else 'ERR'} {'OK' if ok else 'FAIL'}" + (f" — {brief_body}" if brief_body else ""))
        if ci < len(chunks):
            time.sleep(1.0)

    summary = f"총 {len(urls)}개 URL · {len(chunks)}청크 · {total_requests}요청"
    print(f"[indexnow] 결과: {summary} — " + ("모든 엔드포인트가 200/202로 수락했습니다." if all_ok else "일부 엔드포인트가 실패했습니다."))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
