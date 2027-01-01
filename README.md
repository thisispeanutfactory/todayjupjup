# 피넛Pick · 이벤트 모음

매일 갱신되는 무로그인 기프티콘·커피·상품권·포인트 이벤트를 한곳에 모은 정적 웹사이트입니다.

- 사이트(대표 주소): https://peanutpick.com/
- 카테고리별 페이지·가이드(검색 유입용 정적 랜딩, 자동 생성):
  - ☕ [커피·음료 무료 기프티콘 이벤트 모음](https://peanutpick.com/coffee/)
  - 🎫 [상품권·포인트·네이버페이 이벤트 모음](https://peanutpick.com/voucher/)
  - ⏳ [오늘·3일 내 마감 임박 기프티콘 이벤트](https://peanutpick.com/deadline/)
  - 🔓 [로그인 0번! 무로그인 기프티콘 이벤트 모음](https://peanutpick.com/no-login/)
  - 📋 [공공기관 설문 기프티콘 이벤트 모음](https://peanutpick.com/survey/)
  - 🏆 [당첨 확률 높은 대형 기프티콘 이벤트 모음](https://peanutpick.com/big/) (당첨 50명+ · FAQPage JSON-LD)
  - 📣 [SNS · 앱 · 로그인 기프티콘 이벤트 모음](https://peanutpick.com/sns/) (무로그인이 아닌 참여 방식 · FAQPage JSON-LD)
  - 💡 [로그인 없이 기프티콘 받는 법 · 무로그인 이벤트 총정리](https://peanutpick.com/guide/) (질문형 AEO 가이드, FAQPage JSON-LD)
  - 🎁 [무로그인 이벤트 TOP 10](https://peanutpick.com/hot/) (진행 중 무로그인 이벤트 정적 10줄 × 2 — 기본 [최신 등록] ev-NNNN 내림차순 · [마감 임박] 마감순 · 작은 캡슐 토글로 즉시 전환 · 맛집·이슈·실검·카페 허브와 같은 템플릿)
  - 📅 [기프티콘 이벤트 마감 캘린더](https://peanutpick.com/calendar/) (오늘·내일·이번 주·날짜별 마감 일정 + [.ics 구독](https://peanutpick.com/calendar.ics))
- 이벤트 데이터: [`events.json`](./events.json) (갱신일 `updated`, 이벤트 배열 `events`)
- AI 에이전트·자동화용 안내: [`llms.txt`](./llms.txt)
- 진행 중 전체 이벤트 마크다운 스냅샷(자동 생성): [`llms-full.txt`](./llms-full.txt)
- 소셜 미리보기 이미지: [`og-image.png`](./og-image.png) (1200×630)
- 검색엔진용: [`robots.txt`](./robots.txt), [`sitemap.xml`](./sitemap.xml)
- IndexNow 키 파일: [`93cdee2aefb557e4f5a21ce47d74dd58.txt`](./93cdee2aefb557e4f5a21ce47d74dd58.txt)
- 개인정보처리방침: [`privacy.html`](./privacy.html) (`/privacy` · 광고·제3자 쿠키 고지 포함)
- 사이트 안내 정적 페이지: [`/about/`](./about/index.html) · [`/contact/`](./contact/index.html) · [`/terms/`](./terms/index.html) (하루 2회 자동 갱신, 푸터 공통 링크 `소개 · 문의 · 이용약관 · 개인정보처리방침`)
- 없는 주소용 404 페이지: [`404.html`](./404.html) (Cloudflare Pages의 index.html 폴백을 끄고 실제 404 응답)
- 일별 접속 통계(JSON): https://peanutpick.com/api/stats?days=7 (비인증 공개 요청은 요약 집계만 — 아래 ‘방문 통계’의 공개 범위 참고)

`index.html`은 서버 없이 동작하며, 같은 폴더의 `events.json`을 읽어 목록을 표시합니다. Cloudflare Pages(대표 주소)와 GitHub Pages(미러)에 함께 배포됩니다.

## SEO·AEO 빌드 (events.json 갱신 후 실행)

`events.json`을 갱신한 뒤 아래를 실행하면 `index.html`의 프리렌더 목록·`ItemList` JSON-LD, 카테고리별 랜딩 페이지 7종(`/coffee/`, `/voucher/`, `/deadline/`, `/no-login/`, `/survey/`, `/big/`, `/sns/`), AEO 가이드(`/guide/`), `llms-full.txt`, `llms.txt`, `robots.txt`, `sitemap.xml`이 한 번에 최신화됩니다.

```bash
python3 today-jupjup/build_seo.py           # 빌드만
python3 today-jupjup/build_seo.py --ping    # 빌드 후 IndexNow 핑까지 (배포 반영 뒤에 실행)
```

- **`build_seo.py`**: 진행 중 이벤트(마감 시각 기준)를 `<!-- SSR_EVENTS_START --> … <!-- SSR_EVENTS_END -->` 안에 `<article class="card">` 시맨틱 HTML로 프리렌더하고(JS가 로드되면 기존 인터랙티브 카드 UI로 교체), `<!-- SSR_ITEMLIST_JSONLD_START -->` 마커에 `ItemList` 구조화 데이터(마감 임박순 상위 20건), 카테고리별 정적 랜딩 페이지 7종(`/coffee/` 커피·음료, `/voucher/` 상품권·포인트·네이버페이, `/deadline/` 오늘·3일 내 마감 임박, `/no-login/` 무로그인, `/survey/` 공공기관 설문 기프티콘 — 설문·만족도·투표·수요조사·의견수렴 키워드 + 무로그인 참여 공고, 현재 건수·당첨 인원 많은 유형 자동 요약 포함, `/big/` 당첨 50명+ 대형 이벤트 — 당첨 인원 50명 이상, `/sns/` SNS·앱·로그인 이벤트 — 참여 방식이 무로그인이 아닌 공고, 두 페이지 모두 자주 묻는 질문 2문항 · FAQPage JSON-LD 포함), AEO 질문형 가이드(`/guide/` — 질문형 H2 3개·FAQ 3문항, 최신 수치 자동 삽입, `Article`·`BreadcrumbList`·`FAQPage` JSON-LD), `llms-full.txt`, `llms.txt`의 `SSR_LLMS_STATS` 마커, `robots.txt`, `sitemap.xml`(HTML 10페이지)을 갱신한다. `--as-of 2026-12-25T09:30:00+09:00`처럼 기준 시각을 고정해 시험할 수 있다.
- **`make_og.py`**: `og-image.png`(1200×630)를 다시 만든다(Pretendard 폰트가 있으면 사용, 없으면 Noto Sans CJK KR).
- **`ping_indexnow.py`**: IndexNow 핑 전송. 라이브 키 파일(`https://peanutpick.com/93cdee2aefb557e4f5a21ce47d74dd58.txt`)이 키를 돌려주는지 확인한 뒤 글로벌(`api.indexnow.org`)·네이버(`searchadvisor.naver.com/indexnow`)·Bing(`www.bing.com/indexnow`)에 `/`, `/coffee/`, `/voucher/`, `/deadline/`, `/no-login/`, `/survey/`, `/big/`, `/sns/`, `/guide/`, `/answers/`, `/hot/`, `/calendar/`, `/ended/`, `/llms.txt`, `/llms-full.txt`, `/events.json`, `/sitemap.xml`, `/rss.xml`, `/calendar.ics`을 알린다. **반드시 GitHub push → Cloudflare Pages 배포 반영(보통 약 1분) 뒤에 실행**한다. `--global-only`는 글로벌 엔드포인트에만 보낸다.

진행 중 이벤트를 프리렌더한 회차의 기준 시각·통계는 `llms-full.txt`와 `llms.txt`의 현황 줄에 남는다.

## 방문 통계

- **사람 방문자 DAU(익명 카운터 · 전체 + 채널별) + 브라우저 JS 페이지뷰(pvBy)**: 전 페이지(`index.html`·`/hot/`·`/e/`·랜딩·`/food/`·`/issue/`·`/trend/`·`/cafe/`)의 공통 스크립트(1~2KB)가 실제 웹 도메인(`peanutpick.com`·`pages.dev`) 브라우저에서만, 페이지를 열 때마다 `/api/visit`을 호출합니다(쿠키·IP 저장 없음, `navigator.webdriver` 제외). ① 전체 DAU: `localStorage` 키 `tj_dau_global_YYYY-MM-DD`가 없으면 `{ g: 1, ref, utm, r }`를 보내고 `totals.dau`를 KST 하루 1회 +1 ② 채널별 DAU: `tj_dau_ch_{채널}_YYYY-MM-DD`가 없으면 `{ c: 1 }`을 보내 `dauBy[채널]`을 하루 1회 +1 ③ 페이지뷰(pvBy): DAU 조건과 무관하게 **페이지 로드마다** `{ pv: 1, ch }`를 같은 `/api/visit` 요청에 실어 보내 `pvBy[채널]`을 +1(진짜 브라우저 JS만 · 크롤러·헤드리스·curl 0% · 추가 요청·추가 KV 쓰기 0회) — 채널은 `main`(메인) · `hot`(TOP 10) · `food` · `issue` · `trend` · `cafe` · `detail`(`/e/` 상세) · `other`(랜딩·가이드 등) 8종 화이트리스트. `dauBy`·`pvBy`는 인증된 `/api/stats`의 날짜 레코드·`totals`에만 포함되고 공개 응답에는 넣지 않습니다. `functions/_middleware.js`는 AI·검색 봇 UA를 제외하며, 기존처럼 파라미터 없는 `GET`/`POST /api/visit`은 전체 DAU만 +1 하는 하위호환 경로입니다(`pv` 없는 기존 `{ ch }` 요청도 그대로 `dauBy[ch]` +1).
- **참여 클릭 익명 집계**: `index.html`과 카테고리 랜딩 페이지(`/coffee/` 등)의 `바로 참여하기` 링크(`data-click-id`·`data-click-title`)를 누르면 `navigator.sendBeacon('/api/click', blob)`(또는 `fetch(..., { keepalive: true })`)로 `POST /api/click`에 `{ id, title }`(id ≤40자·title ≤60자)를 보냅니다. `functions/_middleware.js`가 봇(AI·검색 UA)이 아닌 요청만 KST 오늘 날짜의 `totals.clicks`를 +1하고 `clicked[이벤트 id]`를 +1 합니다(많이 클릭한 순 상위 50개 키 상한, 쿠키·IP 저장 없음). `/api/stats`의 `days[]`·`todaySummary`에 `totals.clicks`·`clicked`·`estimatedDirectFeed`(=`events.json` 일반 요청 − `메인` 일반 요청, 최소 0인 화면 없이 피드만 호출한 건수 추정)가, `totals`에 `clicks`·`estimatedDirectFeed` 합계가 포함됩니다.
- **인기 TOP(`/api/hot`)**: `GET /api/hot`은 최근 7일(KST) `clicked` 맵을 합산해 진행 중 이벤트(`events.json`의 `deadline` 기준) 상위 10개를 `{ ok: true, items: [{ id, rank }] }`로 돌려줍니다. 응답에는 클릭 수치·파트너 지표·경로 통계를 넣지 않으며, `/api/stats`의 상세 지표는 계속 `REPORT_KEY` 뒤에 있습니다. `/api/hot` 엔드포인트는 그대로 유지되지만, `/hot/` 페이지는 빌드 시점에 고른 진행 중 무로그인 이벤트 10건을 두 정렬로 정적 HTML에 내장해 보여 줍니다 — 기본 [최신 등록](ev-NNNN 내림차순, 같으면 당첨 인원 많은 순)과 [마감 임박](마감순, 같으면 당첨 인원 많은 순)을 작은 캡슐 토글(.hot-toggle)로 추가 API 호출·깜빡임 없이 즉시 전환합니다(/api/hot 재정렬 스크립트 없음).
- **`?ref=ai` AI 인용 유입 집계**: AI 답변의 `?ref=ai` 인용 링크로 들어온 HTML 페이지 GET·HEAD 요청을 `functions/_middleware.js`가 AI·검색 봇 UA를 제외하고 KST 오늘 날짜 키의 `refAi` 정수에 +1 합니다(쿠키·IP 저장 없음, 추가 KV 쓰기 없음). `refAi`는 인증된 `/api/stats`(`totals.refAi`·`days[].refAi`·`todaySummary.refAi`)에만 포함되고 공개 응답에는 들어가지 않으며, `/report`의 `🧭 유입 채널` 카드 안 `🤖 AI 인용 유입`(1일/7일/30일 토글 기간 합계·출처별 칩)과 1일 요약에 표시됩니다. `refAiBy` 출처별 내역은 0보다 큰 항목만 칩으로 보여 줍니다.
- **평균 체류시간 익명 집계(채널별 dwellBy)**: `index.html`·`/hot/`·`/e/`·랜딩·`/food/`·`/issue/`·`/trend/`·`/cafe/` 전 페이지가 페이지를 벗어날 때(`visibilitychange: hidden` 또는 `pagehide` 최초 1회, 페이지 로드당 1회) 활성 체류 시간을 초로 반올림해 `navigator.sendBeacon('/api/dwell', blob)`(실패 시 `fetch(..., { keepalive: true })`)으로 `POST /api/dwell`에 `{ sec, ch }`(1~1800초, 30분 캡, 60초 이상 머물면 1800으로 캡 · `ch`는 페이지 채널 `main`·`hot`·`food`·`issue`·`trend`·`cafe`·`detail`·`other`)를 보냅니다. `functions/_middleware.js`가 봇(AI·검색 UA)이 아닌 요청만 KST 오늘 날짜 키의 `dwell`(`{ sumSec, count }`)에 합산하고, `ch`가 허용 채널(`DWELL_CH_KEYS`)이면 `dwellBy[ch]`(`{ sumSec, count }`)에도 합산합니다(`ch` 없는 구버전 요청은 `dwell`만 · 추가 KV 쓰기 없음, 쿠키·IP 저장 없음). `/api/stats`의 각 날짜 레코드·`todaySummary`·`totals`에 `dwell`·`dwellBy`·`avgDwellSec`(=`count > 0 ? Math.round(sumSec / count) : null`)이 포함되고, `dwellBy`는 인증된 응답에만 실립니다. 웹 `/report`의 `📊 채널 한눈에 보기` 표 `평균 체류` 열(선택 기간 `dwellBy[ch]` 합 ÷ 표본 수, 초 반올림, 표본 없으면 —)에 표시됩니다. 잘못된 값은 400입니다.
- **기간 조회 = 채널별 페이지뷰(pvBy)**: `/report`의 `📊 채널 한눈에 보기` 표 `기간 조회`·`비중(%)` 열은 진짜 브라우저 JS가 페이지 로드마다 1회 보내는 `/api/visit` `pv=1` 호출을 채널별(`main`·`hot`·`food`·`issue`·`trend`·`cafe`·`detail`·`other`)로 합산한 `pvBy[채널]`입니다(AI·검색 봇 UA 제외, 같은 날짜 키·flush 버퍼, 추가 KV 쓰기 0회, 쿠키·IP 저장 없음). `pvBy`는 인증된 `/api/stats`의 날짜 레코드·`todaySummary`·`totals`에만 포함되고 비인증 공개 응답에는 넣지 않으며, 서버 HTML GET 기준 `foodViews`·`issueViews`·`trendViews`·`cafeViews`·`hotViews`·`detailViews`(2026-12-27 크롤러 분리 이전 값)는 과거 기록으로만 남겨 pvBy에 섞지 않습니다.
- **참고 집계(Cloudflare Web Analytics)**: `index.html`에 삽입된 Cloudflare Web Analytics 비콘(`beacon.min.js`, 토큰 `aedccbdcc7e6414d8be004dd1adaa2dd`)도 함께 동작하며, Cloudflare 대시보드 → Web analytics → `peanutpick.com`에서 확인합니다.
- **AI 봇·검색 봇·일반 요청 일별 집계**: `functions/_middleware.js`(Cloudflare Pages Functions)가 `/`, `/index.html`, `/events.json`, `/llms.txt` 요청만 User-Agent로 분류해 KV 네임스페이스 `jupjup-stats`(바인딩 `JUPJUP_STATS`)에 날짜별(Asia/Seoul)로 기록합니다. 정적 파일(`.js`·`.css`·`.png` 등)과 `/api/stats` 조회는 집계하지 않으며 KV 쓰기도 하지 않습니다.
- **버퍼·충돌 보완(2026-12-27 Cloudflare Workers Paid $5/월 전환)**: 요청은 Worker isolate 메모리에 모았다가 마지막 요청 뒤 **2초** 디바운스로 KV에 씁니다. 키는 **사람 행동 `stats:v1:day:YYYY-MM-DD`**(`dau`·`dauBy`·`pvBy`·`clicks`·`clicked`·`partner`·`dwell`·`refBy`·`pwa`·`shareClick`·`aiPromptCopy`·`refAi`)와 **고빈도 봇·경로·에이전트 `stats:v1:bot:YYYY-MM-DD`**(`totals.ai`·`search`·`general`·`paths`·`aiBots`·`searchBots`·`aiBotPaths`·`agentHashes`)로 분리해 봇 쓰기가 사람 DAU·클릭을 막거나 덮어쓰지 못합니다. 키마다 `updatedAt` 기준 최소 15초 간격(사람 DAU·클릭·봇 요청은 10초 간격까지 허용, UTC 하루 쓰기 상한 키당 5,000회·초반 3,000회까지 10초 간격)을 지킵니다. `/api/stats`는 두 키를 투명하게 병합해 기존 응답 포맷과 12/21~12/26의 예전 통합 레코드를 그대로 유지합니다. KV 오류는 모두 삼켜 사이트 응답은 항상 정상으로 나갑니다.
- **유입 채널(refBy) · 에이전트 고유 출처(agentUniques)**: `refBy`는 HTML GET마다 세던 예전 방식(curl·AI 에이전트 `direct` 거품)을 제거하고, 진짜 브라우저의 `/api/visit` `g=1` 호출에서만 브라우저가 보낸 Referer(`document.referrer`)·`utm_source`·`?ref` 값을 채널별(`threads`·`x`·`naver_blog`·`naver_search`·`google`·`daum`·`kakao`·`instagram`·`youtube`·`ai`·`direct`·`other`)로 분류해 +1 합니다(내부 이동 Referer 제외). `agentUniques`는 `/events.json` 비봇 GET 요청의 `CF-Connecting-IP` + KST 날짜(+ `REPORT_KEY` 시크릿)를 단방향 SHA-256 앞 12 hex로만 해시해 오늘 날짜 고유 해시 집합(상한 5,000개, 원본 IP 미저장)으로 중복 제거한 고유 출처 수(추정)이며 인증된 `/api/stats`의 날짜 레코드(`agentUniques`)에만 포함됩니다(해시 목록 `agentHashes`는 응답에 싣지 않음). 기기 비율(`deviceBy`)과 `/report`의 `모바일 / PC 비율` 카드는 2026-12-27 삭제했습니다.
- 조회: `GET https://peanutpick.com/api/stats?days=7` (최대 30일). 방문 기록: `POST https://peanutpick.com/api/visit` (JSON `{ g?, ch?, c?, pv?, ref?, utm?, r? }` 또는 쿼리 `?g=1&ch=main&c=1&pv=1&ref=…&utm_source=…&r=…`, 파라미터 없는 GET·POST는 전체 DAU만 +1 · `pv=1`이면 `pvBy[ch]` 페이지뷰 +1). 참여 클릭 기록: `POST https://peanutpick.com/api/click` (JSON `{ id?, title? }`) 또는 `GET /api/click?id=...`. 체류시간 기록: `POST https://peanutpick.com/api/dwell` (JSON `{ sec, ch? }`, 1~1800 · `ch`는 허용 채널만 `dwellBy`에 합산).

- **`/api/stats` 공개 범위와 인증**: 비인증 공개 요청에는 `ok`·`site`·`timezone`·`generatedAt`·`today`·`range`·`note`·`totals`(`ai`·`search`·`general`·`all`·`dau`·`clicks`·`estimatedDirectFeed`·`dwell`·`avgDwellSec`·`aiPromptCopy`)와 같은 필드만 남긴 날짜 레코드(`todaySummary`·`days[]`)가 돌아옵니다. 쿠팡 파트너스(`partner`)·이벤트별 클릭 순위(`clicked`)·경로/봇 상세(`paths`·`aiBotPaths`·`aiBots`·`searchBots`)는 비인증 응답에 절대 포함되지 않습니다. `/report`에 로그인하면 `jupjup_stats_auth` 쿠키(Path=/api/stats, 같은 REPORT_KEY 서명)가 함께 발급되어 대시보드의 `/api/stats` 요청이 전체 통계를 받습니다. 서버 간 호출은 `x-report-key: <REPORT_KEY>` 헤더를 보내면 전체 통계를 받습니다.
- **보안·캐시 헤더(`_headers`)**: `/*`에 `X-Frame-Options: SAMEORIGIN`·`X-Content-Type-Options: nosniff`·`Referrer-Policy`·`Strict-Transport-Security`·`Permissions-Policy`와 HTML 기본 캐시(`public, max-age=0, s-maxage=60, must-revalidate`)를, `/events.json`·`/events-active.json`·`/events-no-login.json`·`/rss.xml`·`/calendar.ics`·`/sitemap.xml`·`/llms.txt`·`/llms-full.txt`·`/SKILL.md`는 `public, max-age=60, s-maxage=300, stale-while-revalidate=600`, `/assets/*`는 24시간, `/og-image.png`는 `max-age=3600, s-maxage=86400`을 둡니다. 공개 AI·피드 경로 8개(`/events.json`·`/events-active.json`·`/events-no-login.json`·`/llms.txt`·`/llms-full.txt`·`/SKILL.md`·`/rss.xml`·`/calendar.ics`)에는 `Access-Control-Allow-Origin: *`·`Access-Control-Allow-Methods: GET, HEAD, OPTIONS`를 둡니다(`/api/*`·`/report`에는 붙이지 않음). Pages Functions가 만든 응답(`/api/*`·`/report`)에는 `_headers`가 적용되지 않으므로 API의 `no-store`는 그대로입니다.

## 운영

- 운영·제작: Peanut Studio
- 문의 및 협업: https://peanutpick.com/contact/
