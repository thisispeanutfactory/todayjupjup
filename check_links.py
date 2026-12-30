#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""피넛Pick — 정중한(폴라이트) 깨진 링크 점검기

`events.json`의 진행 중 이벤트(deadline >= 오늘, Asia/Seoul) 공식 URL만 순서대로 확인한다.

지키는 원칙:
  * 한 번에 한 URL씩, 요청 사이 0.5~1초 간격, timeout 8초, 실제 브라우저와 같은 User-Agent.
  * 먼저 HEAD 요청 → 405/501(또는 403)이면 GET으로 한 번 더 확인.
  * 403 · 429 · timeout · 연결 오류 · 인스타그램/네이버폼 같은 로그인 벽은
    절대 '깨진 링크'로 보지 않는다(확인 불가로만 기록).
  * '깨진 링크'는 HTTP 404 또는 410을 HEAD에서 받은 뒤 GET으로 한 번 더 확인해
    두 번 모두 404/410인 경우에만 confirmed_dead로 기록한다.

사용:
  python3 today-jupjup/check_links.py
  python3 today-jupjup/check_links.py --out scratch/dead_links_2026-12-24.json
  python3 today-jupjup/check_links.py --resume            # 기존 결과 파일의 확인 완료 id는 건너뛰고 이어서 확인
  python3 today-jupjup/check_links.py --limit 40 --timeout 8 --delay 0.7
  python3 today-jupjup/check_links.py --stamp-verified    # HTTP 200(ok) 확인된 진행 중 이벤트에만 events.json verified_at=오늘 기록

결과(JSON): 확인 시각 · 기준일 · 분류별 집계 · 확정 깨진 링크 목록(confirmed_dead) · 전체 결과(results[])

--stamp-verified 원칙:
  * 오늘 이 스크립트로 classification == 'ok'(2xx)을 확인한 진행 중 이벤트에만 events.json의 verified_at에
    오늘 날짜(YYYY-MM-DD, Asia/Seoul)를 기록한다.
  * blocked(401·403·429) · client_error · server_error · timeout · network_error · confirmed_dead 건에는
    절대 verified_at을 쓰지 않는다(기존 값도 그대로 보존).
"""

from __future__ import annotations

import argparse
import http.client
import json
import random
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT.parent

# 실제 데스크톱 브라우저와 같은 요청 헤더 (일부 기관 사이트가 봇 UA·짧은 UA를 403으로 막는다)
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BASE_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    "Upgrade-Insecure-Requests": "1",
}

# 로그인 벽이 흔한 호스트 — 200/302가 아닌 응답(403·429 등)도 '깨진 링크 아님(확인 불가)'로 표시해 두기만 한다.
LOGIN_WALL_HOSTS = (
    "instagram.com",
    "form.naver.com",
    "blog.naver.com",
    "naver.me",
    "youtube.com",
    "docs.google.com",
    "forms.gle",
    "smore.im",
    "kakao.com",
)

# 분류 이름
CLS_OK = "ok"                    # 2xx (리다이렉트를 거쳐 최종 2xx 포함)
CLS_BLOCKED = "blocked"          # 401·403·429 등 봇·로그인 차단 (깨진 링크 아님)
CLS_CLIENT_OTHER = "client_error"  # 400·405·406 등 404/410이 아닌 4xx (깨진 링크 아님)
CLS_SERVER = "server_error"      # 5xx (일시 장애 가능 — 깨진 링크 아님)
CLS_TIMEOUT = "timeout"          # 시간 초과 (확인 불가)
CLS_NETWORK = "network_error"    # DNS·TLS·연결 오류 (확인 불가)
CLS_DEAD = "confirmed_dead"      # 404/410을 HEAD·GET 두 번 모두 확인


def now_kst() -> datetime:
    return datetime.now(KST)


def _opener() -> urllib.request.OpenerDirector:
    ctx = ssl.create_default_context()
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        urllib.request.HTTPRedirectHandler(),
    )


def _request(opener, url: str, method: str, timeout: float) -> tuple[int | None, str, str | None]:
    """(status, final_url, error) — 리다이렉트는 자동으로 따라간다."""
    headers = dict(BASE_HEADERS)
    if method == "GET":
        headers["Range"] = "bytes=0-2047"  # 본문은 앞쪽만 받고 닫는다(서버 부담 최소화)
    req = urllib.request.Request(url, method=method, headers=headers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            try:
                if method == "GET":
                    resp.read(2048)
            except Exception:
                pass
            return int(getattr(resp, "status", resp.getcode())), resp.geturl(), None
    except urllib.error.HTTPError as e:
        final = e.geturl() if hasattr(e, "geturl") else url
        try:
            e.close()
        except Exception:
            pass
        return int(e.code), final, None
    except (socket.timeout, TimeoutError) as e:
        return None, url, f"timeout: {e}"
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower():
            return None, url, f"timeout: {reason}"
        return None, url, f"network: {reason}"
    except (http.client.HTTPException, ssl.SSLError, ConnectionError, OSError) as e:
        return None, url, f"network: {type(e).__name__}: {e}"


def _classify_status(status: int) -> str:
    if 200 <= status < 300:
        return CLS_OK
    if status in (401, 403, 429, 451, 999):
        return CLS_BLOCKED
    if 400 <= status < 500:
        return CLS_CLIENT_OTHER
    if 500 <= status < 600:
        return CLS_SERVER
    return CLS_CLIENT_OTHER


def check_url(opener, url: str, timeout: float) -> dict:
    """URL 하나를 정중하게 확인한다. 404/410은 GET으로 한 번 더 확인한 뒤에만 confirmed_dead."""
    host = urlparse(url).netloc.lower()
    login_wall_host = any(host == h or host.endswith("." + h) for h in LOGIN_WALL_HOSTS)
    rec = {
        "url": url,
        "host": host,
        "status": None,
        "final_url": url,
        "method": "HEAD",
        "classification": None,
        "login_wall_host": login_wall_host,
        "note": "",
    }

    status, final, err = _request(opener, url, "HEAD", timeout)
    if err:
        rec["classification"] = CLS_TIMEOUT if err.startswith("timeout") else CLS_NETWORK
        rec["note"] = err
        return rec
    rec["status"], rec["final_url"] = status, final

    # HEAD를 막는 서버(405/501)와 봇 차단(403)은 GET으로 한 번 더 본다(깨진 링크인지 아닌지 확인용).
    if status in (405, 501, 403):
        time.sleep(0.3)
        st2, fin2, err2 = _request(opener, url, "GET", timeout)
        rec["method"] = "HEAD→GET"
        if err2:
            rec["classification"] = CLS_TIMEOUT if err2.startswith("timeout") else CLS_NETWORK
            rec["note"] = f"HEAD {status} → GET 실패: {err2}"
            return rec
        if 200 <= st2 < 300:
            rec["status"], rec["final_url"] = st2, fin2
            rec["classification"] = CLS_OK
            rec["note"] = f"HEAD {status} → GET {st2} (HEAD를 막는 서버)"
            return rec
        rec["status"], rec["final_url"] = st2, fin2
        rec["classification"] = _classify_status(st2)
        rec["note"] = f"HEAD {status} → GET {st2}"
        return rec

    if status in (404, 410):
        # 확정 전 GET 1회 재확인 — 같은 결과일 때만 깨진 링크로 확정한다.
        time.sleep(0.4)
        st2, fin2, err2 = _request(opener, url, "GET", timeout)
        rec["method"] = "HEAD+GET(확인)"
        if err2:
            rec["classification"] = CLS_TIMEOUT if err2.startswith("timeout") else CLS_NETWORK
            rec["note"] = f"HEAD {status} → GET 확인 실패({err2}) — 확정 보류"
            return rec
        if st2 in (404, 410):
            rec["status"], rec["final_url"] = st2, fin2
            rec["classification"] = CLS_DEAD
            rec["note"] = f"HEAD {status} · GET {st2} 모두 확인"
        elif 200 <= st2 < 300:
            rec["status"], rec["final_url"] = st2, fin2
            rec["classification"] = CLS_OK
            rec["note"] = f"HEAD {status} 였지만 GET {st2} — 깨진 링크 아님"
        else:
            rec["status"], rec["final_url"] = st2, fin2
            rec["classification"] = _classify_status(st2)
            rec["note"] = f"HEAD {status} → GET {st2} — 깨진 링크로 확정하지 않음"
        return rec

    rec["classification"] = _classify_status(status)
    if rec["classification"] == CLS_BLOCKED:
        rec["note"] = f"HTTP {status} · 차단/로그인 벽 가능 — 깨진 링크 아님"
    elif rec["classification"] == CLS_OK and final != url:
        rec["note"] = "리다이렉트 후 2xx"
    return rec


def load_active_events(data: dict, today: date) -> list[dict]:
    out = []
    for ev in data.get("events") or []:
        if not isinstance(ev, dict):
            continue
        dl = str(ev.get("deadline") or "")
        url = str(ev.get("url") or "").strip()
        if dl < today.isoformat():
            continue
        if not url.startswith(("http://", "https://")):
            continue
        out.append(ev)
    out.sort(key=lambda e: (str(e.get("deadline")), str(e.get("id"))))
    return out


def build_payload(today: date, results: list[dict], started: str, finished: str | None, args) -> dict:
    summary = Counter(r["classification"] for r in results)
    confirmed = [
        {
            "id": r["id"],
            "title": r["title"],
            "deadline": r["deadline"],
            "url": r["url"],
            "status": r["status"],
            "note": r["note"],
        }
        for r in results
        if r["classification"] == CLS_DEAD
    ]
    return {
        "generated_at": finished or now_kst().isoformat(timespec="seconds"),
        "started_at": started,
        "basis_date": today.isoformat(),
        "scope": "events.json 진행 중 이벤트(deadline >= basis_date) 공식 URL",
        "policy": {
            "delay_sec": args.delay,
            "timeout_sec": args.timeout,
            "method": "HEAD → (405/501/403) GET 재확인 → 404/410은 GET 1회 추가 확인 후에만 confirmed_dead",
            "never_dead": ["403", "429", "timeout", "network_error", "5xx", "로그인 벽(인스타그램·네이버폼 등)"],
        },
        "checked": len(results),
        "summary": {
            "ok": summary.get(CLS_OK, 0),
            "blocked_or_login_wall": summary.get(CLS_BLOCKED, 0),
            "client_error_other": summary.get(CLS_CLIENT_OTHER, 0),
            "server_error": summary.get(CLS_SERVER, 0),
            "timeout": summary.get(CLS_TIMEOUT, 0),
            "network_error": summary.get(CLS_NETWORK, 0),
            "confirmed_dead": summary.get(CLS_DEAD, 0),
        },
        "confirmed_dead": confirmed,
        "results": results,
    }


def write_payload(out_path: Path, payload: dict) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(out_path)


def stamp_verified_events(root: Path, results: list[dict], today: date) -> tuple[int, int, int]:
    """오늘 HTTP 2xx(ok)로 확인된 진행 중 이벤트에만 events.json `verified_at` = today 기록.

    - classification == 'ok' 이고 checked_at(또는 확인 시각)이 오늘인 결과만 대상.
    - blocked · timeout · network_error · 4xx · 5xx · confirmed_dead 건은 건드리지 않는다(기존 verified_at 보존).
    - events.json은 build_seo.py와 같은 압축 JSON 형식(공백 없음 · 한글 그대로)으로 원자적 저장.
    반환: (새로 기록, 이미 오늘로 기록돼 있던 수, ok 아님으로 미기록)
    """
    ok_ids: set[str] = set()
    for r in results:
        if not isinstance(r, dict) or r.get("classification") != CLS_OK:
            continue
        eid = str(r.get("id") or "")
        if not eid:
            continue
        checked_at = str(r.get("checked_at") or "")
        if checked_at[:10] != today.isoformat():
            continue  # 오늘 확인한 결과만 신뢰(이전 날짜 --resume 결과는 제외)
        ok_ids.add(eid)

    path = root / "events.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    stamped = kept = skipped = 0
    for ev in data.get("events") or []:
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get("id") or "")
        if eid in ok_ids:
            if ev.get("verified_at") == today.isoformat():
                kept += 1
            else:
                ev["verified_at"] = today.isoformat()
                stamped += 1
        else:
            skipped += 1
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return stamped, kept, skipped


def main() -> int:
    ap = argparse.ArgumentParser(description="피넛Pick 공식 이벤트 URL 정중한 깨진 링크 점검")
    ap.add_argument("--root", default=str(ROOT), help="today-jupjup 폴더 (기본: 이 스크립트가 있는 폴더)")
    ap.add_argument("--out", default=None, help="결과 JSON 경로 (기본: <workspace>/scratch/dead_links_<오늘>.json)")
    ap.add_argument("--as-of", default=None, help="기준 날짜 YYYY-MM-DD (기본: 오늘 KST)")
    ap.add_argument("--timeout", type=float, default=8.0, help="요청 timeout 초 (기본 8)")
    ap.add_argument("--delay", type=float, default=0.7, help="요청 사이 평균 대기 초 (기본 0.7, 0.5~1.0 범위)")
    ap.add_argument("--limit", type=int, default=0, help="이번 실행에서 확인할 최대 건수 (0=전체)")
    ap.add_argument("--resume", action="store_true", help="기존 결과 파일에서 확인 완료된 id는 건너뛴다")
    ap.add_argument("--deadline-filter", default=None, help="(선택) 이 날짜 이후 마감만 확인, YYYY-MM-DD")
    ap.add_argument("--stamp-verified", action="store_true", help="오늘 HTTP 200(ok) 확인된 진행 중 이벤트에만 events.json verified_at=오늘 날짜 기록")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    today = date.fromisoformat(args.as_of) if args.as_of else now_kst().date()
    out_path = Path(args.out) if args.out else (WORKSPACE / "scratch" / f"dead_links_{today.isoformat()}.json")

    data = json.loads((root / "events.json").read_text(encoding="utf-8"))
    active = load_active_events(data, today)
    if args.deadline_filter:
        active = [e for e in active if str(e.get("deadline") or "") >= args.deadline_filter]

    existing: dict[str, dict] = {}
    started = now_kst().isoformat(timespec="seconds")
    if args.resume and out_path.exists():
        try:
            prev = json.loads(out_path.read_text(encoding="utf-8"))
            started = prev.get("started_at") or started
            for r in prev.get("results") or []:
                if isinstance(r, dict) and r.get("id"):
                    existing[str(r["id"])] = r
        except Exception:
            existing = {}

    opener = _opener()
    results_by_id: dict[str, dict] = dict(existing)
    todo = [ev for ev in active if str(ev.get("id")) not in existing]
    if args.limit and args.limit > 0:
        todo = todo[: args.limit]

    print(f"[check_links] 기준일 {today.isoformat()} · 진행 중 {len(active)}건 · 이미 확인 {len(existing)}건 · 이번 확인 {len(todo)}건")
    dead_found = 0
    for idx, ev in enumerate(todo, 1):
        eid = str(ev.get("id"))
        url = str(ev.get("url") or "").strip()
        rec = check_url(opener, url, args.timeout)
        rec.update({"id": eid, "title": str(ev.get("title") or ""), "deadline": str(ev.get("deadline") or "")})
        rec["checked_at"] = now_kst().isoformat(timespec="seconds")
        results_by_id[eid] = rec
        if rec["classification"] == CLS_DEAD:
            dead_found += 1
            print(f"  [{idx}/{len(todo)}] DEAD {rec['status']} · {eid} · {url}")
        elif idx % 20 == 0 or idx == len(todo):
            print(f"  [{idx}/{len(todo)}] {rec['classification']} · 누적 확정 404/410 {dead_found}건")
        # 진행 상황 체크포인트(중단해도 --resume으로 이어서)
        ordered = [
            results_by_id[str(e.get("id"))]
            for e in active
            if str(e.get("id")) in results_by_id
        ]
        write_payload(out_path, build_payload(today, ordered, started, None, args))
        if idx < len(todo):
            time.sleep(max(0.0, args.delay + random.uniform(-0.2, 0.3)))

    ordered = [results_by_id[str(e.get("id"))] for e in active if str(e.get("id")) in results_by_id]
    payload = build_payload(today, ordered, started, now_kst().isoformat(timespec="seconds"), args)
    write_payload(out_path, payload)

    print(f"[check_links] 완료 {payload['checked']}/{len(active)}건 · 결과 저장 {out_path}")
    print("  요약: " + " · ".join(f"{k} {v}" for k, v in payload["summary"].items()))
    if payload["confirmed_dead"]:
        print("  확정 404/410:")
        for d in payload["confirmed_dead"]:
            print(f"    - {d['id']} · HTTP {d['status']} · {d['url']}")
    else:
        print("  확정 404/410: 0건")
    if args.stamp_verified:
        stamped, kept, skipped = stamp_verified_events(root, payload["results"], today)
        print(
            f"[check_links] verified_at 기록: 새로 {stamped}건 · 이미 오늘 기록 {kept}건 · ok 아님(미기록) {skipped}건 "
            f"(기준일 {today.isoformat()})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
