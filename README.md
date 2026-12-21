# 오늘의 줍줍 · 이벤트 모음

매일 갱신되는 무로그인 기프티콘·커피·상품권·포인트 이벤트를 한곳에 모은 정적 웹사이트입니다.

- 사이트(대표 주소): https://todayjupjup.pages.dev/
- 이벤트 데이터: [`events.json`](./events.json) (갱신일 `updated`, 이벤트 배열 `events`)
- AI 에이전트·자동화용 안내: [`llms.txt`](./llms.txt)
- 검색엔진용: [`robots.txt`](./robots.txt), [`sitemap.xml`](./sitemap.xml)
- 개인정보처리방침·이용안내: [`privacy.html`](./privacy.html)
- 일별 접속 통계(JSON): https://todayjupjup.pages.dev/api/stats?days=7

`index.html`은 서버 없이 동작하며, 같은 폴더의 `events.json`을 읽어 목록을 표시합니다. Cloudflare Pages(대표 주소)와 GitHub Pages(미러: https://thisispeanutfactory.github.io/todayjupjup/)에 함께 배포됩니다.

## 방문 통계

- **사람 방문자 DAU(익명 카운터)**: `index.html`이 오늘(KST) 처음 연 브라우저에서만 `localStorage` 키(`jupjup_dau_YYYY-MM-DD`)를 확인해 `POST /api/visit`을 1회 호출하고, `functions/_middleware.js`가 봇(AI·검색 UA)이 아닌 요청이면 KST 오늘 날짜의 `totals.dau`를 +1 합니다(쿠키·IP 저장 없음, 15초 배치 flush). `/api/stats`의 `todaySummary`·`days[]`·`totals`에 `dau`가 포함됩니다.
- **참고 집계(Cloudflare Web Analytics)**: `index.html`에 삽입된 Cloudflare Web Analytics 비콘(`beacon.min.js`, 토큰 `aedccbdcc7e6414d8be004dd1adaa2dd`)도 함께 동작하며, Cloudflare 대시보드 → Web analytics → `todayjupjup.pages.dev`에서 확인합니다.
- **AI 봇·검색 봇·일반 요청 일별 집계**: `functions/_middleware.js`(Cloudflare Pages Functions)가 `/`, `/index.html`, `/events.json`, `/llms.txt` 요청을 User-Agent로 분류해 KV 네임스페이스 `jupjup-stats`(바인딩 `JUPJUP_STATS`)에 날짜별(Asia/Seoul)로 기록합니다. 무료 티어 쓰기 한도(1,000회/일)를 지키기 위해 15초 배치로 하루치 키(`stats:v1:day:YYYY-MM-DD`) 하나만 갱신합니다.
- 조회: `GET https://todayjupjup.pages.dev/api/stats?days=7` (최대 30일). 방문 기록: `POST https://todayjupjup.pages.dev/api/visit` (또는 GET).

## 운영

- 운영·제작: Peanut Labs Inc.
- 협업문의: peanut.minho@gmail.com
