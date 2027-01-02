// 피넛Pick — Cloudflare Pages Functions middleware
//
// 1) / , /index.html , /events.json , /llms.txt 요청을 날짜별(Asia/Seoul)로 분류·집계해
//    KV 네임스페이스(JUPJUP_STATS)에 저장한다.
//    - AI 봇(User-Agent 패턴) / 검색 봇 / 일반 요청
// 2) GET /api/stats?days=7 로 일별 집계 JSON을 조회한다.
//    - 비인증 공개 요청: 안전한 사이트 집계만(partner·clicked·paths·aiBots·searchBots·aiBotPaths 제외).
//      쿠팡 파트너스 지표와 경쟁사가 긁어 갈 수 있는 상세 텔레메트리는 공개 응답에 절대 싣지 않는다.
//    - 인증된 요청(/report 로그인 시 report.js가 Path=/api/stats로 발급하는 jupjup_stats_auth 서명 쿠키,
//      또는 x-report-key 헤더 = REPORT_KEY): 기존과 동일한 전체 통계를 돌려준다.
// 3) POST(또는 GET) /api/visit — 진짜 브라우저의 DAU(전체·채널별)·채널별 페이지뷰(pvBy)·유입 채널(refBy)을 센다.
//    - 본문 JSON { g: 1, ch: 'main', c: 1, pv: 1, ref: 'https://…', utm: '…', r: '…' } 또는 쿼리 ?g=1&ch=main&c=1&pv=1&ref=…&utm_source=…&r=…
//      (기존처럼 파라미터 없는 GET/POST /api/visit 은 전체 DAU만 +1 하는 하위호환 경로다.)
//    - g=1(또는 pv 없이 채널 없이 미지정): totals.dau +1 (전체 사이트 브라우저당 KST 하루 1회 · localStorage tj_dau_global_YYYY-MM-DD).
//      이 g=1 호출에서만 브라우저가 보낸 Referer·utm_source·?ref 값을 classifyRefBy 로 분류해 refBy[refKey] +1
//      (같은 사이트 내부 이동 Referer 는 제외, 직접 진입은 direct).
//    - ch=허용 채널(DAU_CHANNEL_KEYS: main·hot·food·issue·trend·cafe·quiz·deal·saju·lotto·detail·other): dauBy[ch] +1
//      (채널별 브라우저당 KST 하루 1회 · localStorage tj_dau_ch_{ch}_YYYY-MM-DD).
//      pv=1 이 붙은 새 형식에서는 채널 DAU 를 c=1(또는 g=1)일 때만 올린다 — 같은 날 이미 찍은 채널 DAU 를 페이지뷰마다 다시 올리지 않게.
//    - pv=1: 진짜 브라우저 JS 가 페이지를 열 때마다 1회 보내는 페이지뷰 → pvBy[ch] +1 (허용 채널 밖이면 other). 19) 참고.
//    - ch 만 있는(pv 없는) 기존 요청은 전체 DAU를 다시 올리지 않는다. 쿠키·IP·개인정보는 저장하지 않는다.
// 4) POST(또는 GET) /api/click — '바로 참여하기' 클릭을 익명 집계(totals.clicks, clicked[이벤트 id])한다.
//    짧은 문자열(id ≤40자, title ≤60자)만 받고, 쿠키·IP는 저장하지 않는다.
//    AI·검색 봇 User-Agent가 보낸 클릭 요청은 제외해 진짜 사람 행동 지표로 유지한다.
// 5) POST /api/partner — 쿠팡 파트너스 4개 지표(infeed_click, modal_show, modal_cta, modal_close)를
//    같은 날짜 키·같은 flush 버퍼의 partner 필드에 익명 집계한다(추가 KV 쓰기 0회).
//    허용 값 화이트리스트 외에는 400, AI·검색 봇 User-Agent 요청은 제외한다.
// 6) POST /api/dwell — 페이지를 벗어날 때 보내는 익명 체류시간(초) 1건을
//    같은 날짜 키·같은 flush 버퍼의 dwell 필드({ sumSec, count })에 합산한다(추가 KV 쓰기 0회).
//    본문 ch가 허용 채널(DWELL_CH_KEYS: main·hot·food·issue·trend·cafe·quiz·deal·saju·lotto·detail·other)이면
//    dwellBy[ch]({ sumSec, count })에도 합산한다. ch 없는 구버전 요청은 dwell만 합산(하위호환).
//    본문 {"sec": number, "ch"?: string}가 1~1800(30분 캡) 밖이거나 잘못된 본문이면 400, AI·검색 봇 UA는 제외한다.
//    dwellBy는 인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다.
// 18) [2026-12-27 중단] 서버 HTML GET/HEAD 기준 페이지 조회(foodViews·issueViews·trendViews·cafeViews·hotViews·detailViews)는
//     AWS 크롤러·헤드리스·curl 등 이름 없는 봇 거품이 섞여 +1 호출을 모두 제거했다(기존 KV 값·필드는 과거 기록으로 유지,
//     인증된 /api/stats 에만 실린다). 이후 기간 조회는 아래 19) pvBy 만 쓴다.
// 19) 채널별 페이지뷰(pvBy) — 3)의 /api/visit 본문/쿼리에 pv=1 이 오면(진짜 브라우저 JS 가 페이지를 열 때마다 1회)
//     ch 에 대응하는 pvBy[ch] 를 +1 한다(PV_CH_KEYS: main·hot·food·issue·trend·cafe·quiz·deal·saju·lotto·detail·other, 허용 밖 ch 는 other).
//     같은 /api/visit 요청에 g=1·c=1(채널 DAU)을 함께 실어 추가 요청·추가 KV 쓰기 0회. AI·검색 봇 UA는 제외하고
//     쿠키·IP 는 저장하지 않는다. pvBy 는 인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다.
// 20) 메인(/) SSR 첫 화면 숫자 보정 — index.html의 SSR_STAT_OPEN·SSR_STAT_SUB·SSR_CNT_* 와 SSR_EVENTS 카드 목록은
//     build_seo.py가 만든 시점의 '진행 중' 기준이라, 그 뒤 마감이 지난 이벤트가 있으면 첫 화면에 옛 숫자
//     (예: 23:00·23:30 마감 3건이 지난 뒤에도 432)가 잠깐 보였다가 events.json 로드 후 renderStats()가 429로
//     덮어쓴다(2026-12-27 원민호님 지적). GET / ·/index.html HTML 응답을 요청 시각(now) 기준으로 events.json의
//     마감 시각을 다시 계산해 숫자·부제·탭 카운트를 치환하고, 마감된 이벤트 카드는 SSR 목록에서 뺀다.
//     events.json 내용은 그대로 두고 isolate 메모리 캐시(LIVE_STATS_TTL_MS=60초) 안에서 최소 필드만 읽는다.
//     JS 미실행 크롤러에도 같은 정확한 숫자가 가고, 캐시 헤더(브라우저 max-age=0)에는 손대지 않는다.
// 7) POST /api/ai-prompt-copy — 메인 화면 히어로의 '자동응모 명령어 복사' 버튼 클릭을
//    같은 날짜 키·같은 flush 버퍼의 aiPromptCopy 필드(별도 카운터, clicks·partner와 분리)에 익명 +1 집계한다.
//    추가 KV 쓰기 0회, 쿠키·IP 저장 없음, AI·검색 봇 UA는 제외한다.
// 8) AI 인용 유입 — AI 답변(llms.txt·SKILL.md 인용 링크)에서 들어온 HTML 페이지 방문을 같은 날짜 키·같은 flush 버퍼의
//    refAi 정수에 +1 한다(쿠키·IP 저장 없음, AI·검색 봇 UA 제외, 추가 KV 쓰기 0회).
//    유입 조건: ?ref=ai|llms|skill 가 있거나, Referer 가 알려진 AI 서비스 도메인(chatgpt.com·chat.openai.com·perplexity.ai·
//    claude.ai·gemini.google.com·bard.google.com·copilot.microsoft.com)이거나 'pickle' 을 포함할 때.
//    같은 버퍼의 refAiBy 객체에 출처별(chatgpt·perplexity·claude·gemini·copilot·pickle·llms·skill·ai_unknown) +1 을
//    함께 기록한다. 허용 목록 키만 저장하며(쿼리 문자열 주입 불가), refAiBy 는 인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다.
// 9) GET /api/hot — 최근 7일 참여 클릭이 많은 진행 중 이벤트의 id·rank만 최대 10개 공개한다.
//    클릭 수치·파트너 지표·경로 통계는 절대 싣지 않는다(경쟁사 긁어 가기 방지). /api/stats의 자세한 지표는 계속 REPORT_KEY 뒤에 있다.
// 10) /food/ 하단 CTA 전환(foodCta) — 메인(/)으로 오는 ?ref=food 사람 요청을 foodCta +1 한다
//     (같은 날짜 키·flush 버퍼, 추가 KV 쓰기 0회, 쿠키·IP 저장 없음). foodViews(서버 GET)는 18) 참고로 2026-12-27 중단.
//     refAi와 완전히 별도 카운터이며 인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다.
// 11) /issue/ 하단 CTA 전환(issueCta) — 메인(/)으로 오는 ?ref=issue 사람 요청을 issueCta +1 한다
//     (같은 날짜 키·flush 버퍼, 추가 KV 쓰기 0회, 쿠키·IP 저장 없음). issueViews(서버 GET)는 18) 참고로 2026-12-27 중단.
//     refAi와 완전히 별도 카운터이며 인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다.
// 12) POST /api/pwa — 본문 {"event":"click|installed|share"} 앱 설치(PWA)·공유 버튼 익명 집계.
//     click = 우측 상단 '앱 설치' 버튼 클릭(pwaClick), installed = appinstalled 이벤트(pwaInstalled, 안드로이드·PC 기준),
//     share = 우측 상단 '공유' 버튼 클릭(shareClick).
//     같은 날짜 키·flush 버퍼의 pwaClick·pwaInstalled·shareClick에 +1(추가 KV 쓰기 0회, 쿠키·IP 저장 없음, AI·검색 봇 UA 제외).
//     인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다.
// 13) 유입 채널(refBy) — 위 3)의 /api/visit g=1 호출(진짜 브라우저·브라우저당 KST 하루 1회)에서만
//     같은 날짜 키·flush 버퍼의 refBy[채널]에 +1 한다(추가 KV 쓰기 0회, 쿠키·IP 저장 없음).
//     HTML GET 요청마다 세던 예전 방식은 curl·AI 에이전트의 direct 거품이 섞여 제거했다.
//     허용 키(REF_BY_KEYS)만 저장하며 임의 쿼리/도메인 문자열은 주입할 수 없다.
//     refBy 가 'other'(모르는 외부 Referer 호스트)인 방문은 refHostBy[짧은 호스트 이름]에도 +1 한다.
//     호스트 이름은 소문자·www. 제거·형식 검증 후 하루 최대 REF_HOST_MAX_KEYS(8)개 이름만 두고
//     상한 초과·형식 불일치는 'unknown' 으로 합친다(임의 문자열 주입 불가·키 수 상한 유지·경로/쿼리 저장 안 함).
//     인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다. 기기 비율(deviceBy)은 2026-12-27 삭제했다.
// 16) 채널별 DAU(dauBy) — /api/visit 의 ch 값(DAU_CHANNEL_KEYS 허용 키만)을 KST 오늘 날짜의 dauBy[ch]에 +1.
//     totals.dau(전체)와 별개이며 인증된 /api/stats 의 날짜 레코드·totals 에만 싣는다(공개 응답에는 넣지 않는다).
// 17) 에이전트 고유 출처(agentUniques) — /events.json 비봇 GET 요청의 CF-Connecting-IP + KST 오늘 날짜(+ 환경 시크릿)를
//     단방향 SHA-256 앞 12 hex 로만 해시해 오늘 날짜 고유 해시 집합(상한 MAX_AGENT_HASHES=5,000)으로 중복 제거한다.
//     원본 IP는 저장·로그하지 않으며, bot 키(stats:v1:bot)의 agentHashes(obj)에서 파생한 개수 agentUniques(정수)를
//     인증된 /api/stats 에만 싣는다(응답에는 해시 목록 agentHashes 를 싣지 않는다).
// 14) /trend/ 하단 CTA 전환(trendCta) — 메인(/)으로 오는 ?ref=trend 사람 요청을 trendCta +1 한다
//     (같은 날짜 키·flush 버퍼, 추가 KV 쓰기 0회, 쿠키·IP 저장 없음). trendViews(서버 GET)는 18) 참고로 2026-12-27 중단.
//     refAi와 완전히 별도 카운터이며 인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다.
// 15) /cafe/ 하단 CTA 전환(cafeCta) — 메인(/)으로 오는 ?ref=cafe 사람 요청을 cafeCta +1 한다
//     (같은 날짜 키·flush 버퍼, 추가 KV 쓰기 0회, 쿠키·IP 저장 없음). cafeViews(서버 GET)는 18) 참고로 2026-12-27 중단.
//     refAi와 완전히 별도 카운터이며 인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다.
// 21) 시간별(KST 00~23시) 집계(hourBy) — 기존 날짜 키·flush 버퍼에 시간대별 카운트를 함께 기록한다(새 KV 키·추가 KV 쓰기 0회).
//     - 사람 키(stats:v1:day) hourBy[HH] = { uv, seo }: uv = totals.dau +1 때(전체 방문, /api/visit g=1), seo = 그 방문의 refBy가
//       google·naver_search·naver_blog 일 때 +1.
//     - 봇 키(stats:v1:bot) hourBy[HH] = { feed, home, bots }: feed = /events.json 일반 요청, home = / 일반 요청(응답에서는
//       feed = max(0, feed - home) 로 계산해 일별 estimatedDirectFeed와 같은 정의를 시간대별로 적용), bots = totals.search + totals.ai 가 늘 때 +1.
//     hourBy 는 인증된 /api/stats 응답(days[].hourBy·todaySummary.hourBy)에만 싣고 공개 /api/stats 에는 넣지 않는다.
//     기존 레코드(hourBy 없음)는 {}로 정규화하며 숫자·필드를 손상시키지 않는다.
// 22) 사람 vs 자동화 분리(split) — 2026-12-28 추가. 차단(WAF/403) 없이 분류 집계만 한다. 새 KV 키·추가 KV 쓰기 0회.
//     - /api/visit g=1(전체 DAU 방문)마다 request.cf.asn(클라우드/호스팅 ASN 목록 CLOUD_ASNS) · request.cf.country(해외) ·
//       Sec-Fetch-Site 헤더 없음 · UA(HeadlessChrome·Linux X11·비브라우저)를 가볍게 판별해 같은 날짜 키(사람 키)의
//       split: { human, auto, internal } 에 +1 한다(자체 점검 표시 x-peanut-internal:1·?internal=1·pickle-internal UA 는 internal).
//     - /events.json 일반 요청이 클라우드/호스팅 ASN 에서 오면 같은 봇 키(stats:v1:bot)의 cloudFeed 정수에 +1 한다
//       (totals.cloudFeed = 날짜별 합).
//     - split·cloudFeed 는 인증된 /api/stats 에만 싣고 공개 /api/stats 에는 넣지 않는다. 배포 시점부터 쌓이며
//       split/cloudFeed 필드가 없는 기존 레코드는 '수집 전'으로 표시한다(값 0 과 구분).
// 24) [2027-01-02] 광고·협업 / Peanut Studio 클릭(studioClick) — POST /api/studio-click 본문 {"src":"header"|"about"|"footer"}.
//     메인 우측 상단 '광고·협업' 필(header) · /about/ 상단 Peanut Studio 소개 카드(about) · 푸터 '광고·협업' 링크(footer) 클릭을
//     같은 날짜 키(stats:v1:day:YYYY-MM-DD)·flush 버퍼의 studioClick: { header, about, footer } 에 +1 한다(추가 KV 쓰기 0회,
//     쿠키·IP 저장 없음, AI·검색 봇 UA 제외). 인증된 /api/stats 에만 싣고 공개 /api/stats(toPublicDay)에는 넣지 않는다.
//     화이트리스트 밖 src·잘못된 본문은 400, POST 외 메서드는 405.
// 23) [2026-12-31] 공식 검색·AI 봇(kind === 'ai' || kind === 'search') 집계 경로 확장 —
//     기존 TRACKED_PATHS(/, /index.html, /events.json, /llms.txt)는 그대로 두고(일반 비봇 집계·estimatedDirectFeed·
//     agentHashes·hourBy.feed/home 는 기존 4개 경로만 유지), 공식 봇에 한해 아래도 같은 paths·aiBotPaths·totals 에 센다.
//       · BOT_EXTRA_PATHS: /sitemap.xml · /llms-full.txt · /rss.xml · /robots.txt · /SKILL.md · /quiz.json · /deal.json
//       · HTML 페이지: 경로 끝 '/' 또는 '.html' (/report·/api/·정적 에셋 제외)
//     paths/aiBotPaths 버킷 키는 normalizeBotPath 로 정규화한다 — /e/.../ → /e/, /.../page/N/ → /.../,
//     /food/<slug>/·/cafe/<slug>/ 등 허브 상세 → /<hub>/ (KV 키 수 폭발 방지). GET·HEAD 만.
//
// KV 쓰기·충돌(Race Condition) 보완 — 2026-12-27 Cloudflare Workers Paid($5/월) 전환:
// - 요청마다 KV에 쓰지 않고 Worker isolate 메모리 버퍼에 모은 뒤, 마지막 요청 후 FLUSH_DELAY_MS(2초) 디바운스로
//   하루치 키 하나만 갱신한다(배포·isolate 재시작 시 버퍼 증발 최소화).
// - 그마저도 그 키의 updatedAt 기준 최소 MIN_WRITE_INTERVAL_MS(15초) 간격을 지키고,
//   사람 행동(DAU·클릭 등)은 DAU_MIN_INTERVAL_MS·CLICK_MIN_INTERVAL_MS(10초), 봇·경로는 BOT_MIN_INTERVAL_MS(10초)까지 허용한다.
// - 날짜 키 하나의 UTC 하루 쓰기는 MAX_WRITES_PER_RECORD_UTC_DAY(5,000)회로 상한을 둔다(초반 3,000회까지는 10초 간격).
// - 사람 행동 키(stats:v1:day:YYYY-MM-DD)와 고빈도 봇·경로·에이전트 키(stats:v1:bot:YYYY-MM-DD)를 분리해
//   봇 쓰기가 사람 DAU·클릭을 덮어쓰거나 막지 못하게 격리한다. /api/stats 는 두 키를 투명하게 병합해
//   기존 응답 포맷(과 12/21~12/26 의 예전 통합 레코드)을 그대로 유지한다.
// - KV get/put 실패(무료 한도 초과 429 포함)는 모두 try/catch로 삼켜 사이트 응답에는 영향을 주지 않는다.

const KV_DAY_PREFIX = 'stats:v1:day:';        // 사람 행동(DAU·클릭·파트너·체류·refBy·dauBy·뷰·PWA…) 키
const KV_BOT_PREFIX = 'stats:v1:bot:';        // 고빈도 봇·경로·에이전트 조회(ai·search·general·paths·agentHashes) 키
const KV_DAY_TTL_SECONDS = 90 * 24 * 60 * 60; // 90일 보관
const FLUSH_DELAY_MS = 2000;                  // 마지막 요청 뒤 2초 모아서 flush (Workers Paid · 유실 최소화)
const MIN_WRITE_INTERVAL_MS = 15 * 1000;      // 같은 키 최소 갱신 간격: 15초
const DAU_MIN_INTERVAL_MS = 10 * 1000;        // 사람 DAU가 pending에 있으면 10초 간격까지 허용
const BOT_MIN_INTERVAL_MS = 10 * 1000;        // AI·검색 봇·에이전트가 pending에 있으면 10초 간격까지 허용
const CLICK_MIN_INTERVAL_MS = 10 * 1000;      // 참여 클릭 등 나머지 사람 행동이 pending에 있으면 10초 간격까지 허용
const MAX_WRITES_PER_RECORD_UTC_DAY = 5000;   // 키 1개의 UTC 하루 쓰기 상한 (Workers Paid: KV 쓰기 월 100만 회)
const DAU_PRIORITY_WRITE_CEILING = Math.floor(MAX_WRITES_PER_RECORD_UTC_DAY * 0.6); // 이 횟수 넘으면 15초 간격으로
const MAX_AGENT_HASHES = 5000;                // agentUniques 고유 해시 집합 상한(키별)
const AGENT_HASH_SALT_FALLBACK = 'jupjup-agent-unique-v1'; // 환경 시크릿(REPORT_KEY)이 없을 때만 쓰는 고정 접미사
const MAX_VISIT_BODY_LENGTH = 1024;           // /api/visit 본문 최대 길이
const MAX_CLICKED_KEYS = 50;                  // 날짜별 clicked 맵(이벤트 id별 카운트) 최대 키 수
const MAX_PENDING_CLICKED_KEYS = 200;         // flush 전 isolate 버퍼의 clicked 최대 키 수
const MAX_CLICK_ID_LENGTH = 40;               // /api/click id 최대 길이
const MAX_CLICK_TITLE_LENGTH = 60;            // /api/click title 최대 길이
const MAX_PARTNER_BODY_LENGTH = 512;          // /api/partner 본문 최대 길이
const MAX_DWELL_BODY_LENGTH = 128;            // /api/dwell 본문 최대 길이
const MIN_DWELL_SEC = 1;                      // /api/dwell 최소 체류시간(초)
const MAX_DWELL_SEC = 1800;                   // /api/dwell 최대 체류시간(초, 30분 캡)
const HOT_RANK_DAYS = 7;                      // /api/hot: 최근 7일(KST) 참여 클릭 합산
const HOT_TOP_LIMIT = 10;                     // /api/hot: 최대 10개 (id·rank만 공개 · 클릭 수치 비공개)
const HOT_ACTIVE_TTL_MS = 5 * 60 * 1000;      // /api/hot: /events.json 진행 중 id 목록 캐시 5분
// /api/partner 허용 이벤트 화이트리스트 (이 외 값은 400)
const PARTNER_EVENTS = ['infeed_click', 'modal_show', 'modal_cta', 'modal_close'];
// /api/pwa 허용 이벤트 화이트리스트 (이 외 값은 400) → 집계 필드 이름
const PWA_EVENTS = { click: 'pwaClick', installed: 'pwaInstalled', share: 'shareClick' };
const MAX_PWA_BODY_LENGTH = 128;              // /api/pwa 본문 최대 길이
// /api/alert 허용 이벤트 화이트리스트 (이 외 값은 400) → 집계 필드 이름 (무료 알림 바텀시트 성과 · 2026-12-29 / 네이버 버드 팝업 성과 · 2027-01-03)
const ALERT_EVENTS = { alert_show: 'alertShow', alert_kakao: 'alertKakao', alert_tg: 'alertTg', bird_show: 'birdShow', bird_close: 'birdClose', bird_go: 'birdGo' };
const MAX_ALERT_BODY_LENGTH = 128;            // /api/alert 본문 최대 길이
// 24) /api/studio-click 허용 위치 화이트리스트 (이 외 값은 400) → studioClick[src] 카운터 (광고·협업 / Peanut Studio 클릭 · 2027-01-02)
const STUDIO_CLICK_SRCS = ['header', 'about', 'footer'];
const MAX_STUDIO_CLICK_BODY_LENGTH = 64;      // /api/studio-click 본문 최대 길이
const FAIL_RETRY_BACKOFF_MS = 60 * 1000;      // KV 오류 시 재시도 간격
const BUDGET_RETRY_BACKOFF_MS = 10 * 60 * 1000; // 쓰기 상한 도달 시 재시도 간격
const KST_OFFSET_MS = 9 * 60 * 60 * 1000;
const REPORT_STATS_COOKIE = 'jupjup_stats_auth';   // report.js와 같은 서명 토큰, 쿠키 경로만 /api/stats
const REPORT_AUTH_PREFIX = 'jupjup-report-auth-v1:'; // report.js issueAuthToken/verifyAuthToken과 동일한 서명 메시지
const MAX_REPORT_KEY_LENGTH = 512;
// refAiBy 출처 키 허용 목록 — 이 밖의 값은 절대 KV에 저장하지 않는다(임의 쿼리 주입 방지)
const REF_AI_BY_KEYS = ['chatgpt', 'perplexity', 'claude', 'gemini', 'copilot', 'pickle', 'llms', 'skill', 'ai_unknown'];
// Referer 호스트 → refAiBy 출처 키 (호스트 또는 그 하위 도메인)
const REF_AI_REFERER_HOSTS = [
  ['chatgpt.com', 'chatgpt'],
  ['chat.openai.com', 'chatgpt'],
  ['perplexity.ai', 'perplexity'],
  ['claude.ai', 'claude'],
  ['gemini.google.com', 'gemini'],
  ['bard.google.com', 'gemini'],
  ['copilot.microsoft.com', 'copilot'],
];
// refBy(유입 채널) 허용 키 — 이 밖의 값은 절대 KV에 저장하지 않는다(임의 쿼리/도메인 주입 방지)
const REF_BY_KEYS = ['threads', 'x', 'naver_blog', 'naver_search', 'google', 'daum', 'kakao', 'instagram', 'youtube', 'ai', 'direct', 'other'];
// refHostBy(refBy 'other' 의 Referer 호스트별 내역) — 하루 최대 8개 이름 + 'unknown'(상한 초과·형식 불일치)
const REF_HOST_MAX_KEYS = 8;
const REF_HOST_UNKNOWN = 'unknown';
const REF_HOST_MAX_LEN = 48;
const REF_HOST_RE = /^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?)+$/;
// ?utm_source= 값 → refBy 키 (허용 목록만)
const REF_BY_UTM = {
  threads: 'threads',
  x: 'x',
  twitter: 'x',
  naver_blog: 'naver_blog',
  naver_search: 'naver_search',
  google: 'google',
  daum: 'daum',
  kakao: 'kakao',
  instagram: 'instagram',
  youtube: 'youtube',
};
// dauBy(채널별 DAU) 허용 키 — 이 밖의 값은 절대 KV에 저장하지 않는다
const DAU_CHANNEL_KEYS = ['main', 'hot', 'food', 'issue', 'trend', 'cafe', 'quiz', 'deal', 'saju', 'lotto', 'detail', 'other'];
// dwellBy(채널별 평균 체류시간) 허용 키 — 이 밖의 ch 값은 dwellBy에 저장하지 않는다(전체 dwell에만 합산)
const DWELL_CH_KEYS = ['main', 'hot', 'food', 'issue', 'trend', 'cafe', 'quiz', 'deal', 'saju', 'lotto', 'detail', 'other'];
// pvBy(채널별 페이지뷰) 허용 키 — 이 밖의 ch 값은 pvBy에 저장하지 않고 other로 합산한다
const PV_CH_KEYS = ['main', 'hot', 'food', 'issue', 'trend', 'cafe', 'quiz', 'deal', 'saju', 'lotto', 'detail', 'other'];
// hourBy(시간별 집계) — KST 시각 키 "00"~"23"
const HOUR_KEY_RE = /^(?:0[0-9]|1[0-9]|2[0-3])$/;
const HOUR_FIELDS = ['uv', 'seo', 'feed', 'home', 'bots'];
const HUMAN_HOUR_FIELDS = ['uv', 'seo'];
const BOT_HOUR_FIELDS = ['feed', 'home', 'bots'];
// 검색 유입으로 세는 refBy 키 (report.js searchInflow와 같은 정의)
const SEO_REF_KEYS = ['google', 'naver_search', 'naver_blog'];
// 22) split: 사람 vs 자동화 분리 — 키와 클라우드/호스팅 ASN 목록
const SPLIT_KEYS = ['human', 'auto', 'internal'];
const CLOUD_ASNS = [16509, 14618, 15169, 8075, 13335, 14061, 31898, 63949, 24940, 20473, 10036];

// 실제 추적 경로 → 집계 키 (index.html은 / 로 합산)
const TRACKED_PATHS = new Map([
  ['/', '/'],
  ['/index.html', '/'],
  ['/events.json', '/events.json'],
  ['/llms.txt', '/llms.txt'],
]);

// [2026-12-31] 공식 검색·AI 봇(kind === 'ai' || 'search')에만 추가로 집계하는 고정 경로.
// 일반(비봇) 요청은 여기서 세지 않는다 → general·estimatedDirectFeed·agentHashes·hourBy.feed/home 는 기존 4개 경로 그대로.
const BOT_EXTRA_PATHS = new Map([
  ['/sitemap.xml', '/sitemap.xml'],
  ['/llms-full.txt', '/llms-full.txt'],
  ['/rss.xml', '/rss.xml'],
  ['/robots.txt', '/robots.txt'],
  ['/SKILL.md', '/SKILL.md'],
  ['/quiz.json', '/quiz.json'],
  ['/deal.json', '/deal.json'],
]);
// 정적 에셋 확장자 — 경로 끝 '/'·'.html' 규칙에서 이미 걸러지지만 이중 확인용
const BOT_ASSET_EXT_RE = /\.(?:css|js|mjs|png|jpe?g|gif|svg|ico|webp|avif|woff2?|ttf|otf|eot|map|pdf|zip|json|xml|txt)$/i;
const BOT_HUB_SEGMENTS = ['food', 'cafe', 'issue', 'trend', 'quiz', 'deal'];

// 공식 봇용 집계 경로 정규화 — KV paths/aiBotPaths 키 수 폭발 방지
//   /e/.../ → /e/ · /.../page/N/ → /.../ · /food/<slug>/·/cafe/<slug>/… → /<hub>/ · 그 밖의 깊은 경로 → /<첫 세그먼트>/
function normalizeBotPath(pathname) {
  const p = String(pathname || '/');
  if (p.toLowerCase().endsWith('.html')) return p === '/index.html' ? '/' : p;
  const segs = p.split('/').filter(Boolean);
  if (!segs.length) return '/';
  if (segs[0] === 'e') return '/e/';
  const isPageNum = segs.length >= 3 && segs[segs.length - 2] === 'page' && /^\d+$/.test(segs[segs.length - 1]);
  if (isPageNum) {
    if (BOT_HUB_SEGMENTS.indexOf(segs[0]) >= 0) return '/' + segs[0] + '/';
    return '/' + segs.slice(0, -2).join('/') + '/';
  }
  if (segs[0] === 'month' && segs.length === 2 && /^\d{4}-\d{2}$/.test(segs[1])) return '/month/' + segs[1] + '/';
  if (BOT_HUB_SEGMENTS.indexOf(segs[0]) >= 0) return '/' + segs[0] + '/';
  if (segs[0] === 'brand' && segs.length >= 2) return '/brand/' + segs[1] + '/';
  return '/' + segs[0] + '/';
}

// 공식 검색·AI 봇 전용 확장 집계 경로 — 대상이 아니면 null.
//   ① BOT_EXTRA_PATHS ② HTML 페이지(경로 끝 '/' 또는 '.html', /report·/api/·정적 에셋 제외)
function botTrackedPath(pathname) {
  if (!pathname) return null;
  if (BOT_EXTRA_PATHS.has(pathname)) return BOT_EXTRA_PATHS.get(pathname);
  if (pathname === '/report' || pathname.startsWith('/report/')) return null;
  if (pathname === '/api' || pathname.startsWith('/api/')) return null;
  if (pathname === GOOGLE_VERIFY_PATH) return null;
  const isDirIndex = pathname.endsWith('/');
  const isHtmlFile = pathname.toLowerCase().endsWith('.html');
  if (!isDirIndex && !isHtmlFile) return null; // .css/.js/.png/… 정적 에셋·확장자 없는 비HTML 경로 제외
  if (BOT_ASSET_EXT_RE.test(pathname)) return null;
  return normalizeBotPath(pathname);
}

// 경로·UA → 집계 버킷(2026-12-31 확장). null 이면 집계하지 않는다.
//   · TRACKED_PATHS 4개 경로는 예전처럼 일반·검색·AI 모두 집계
//   · 그 밖의 경로는 공식 검색·AI 봇(kind === 'ai' || 'search')만 botTrackedPath 로 확장 집계(일반 요청은 null)
function trackedBucketFor(pathname, ua) {
  const tracked = TRACKED_PATHS.get(pathname);
  if (tracked) return tracked;
  const kind = classifyUserAgent(ua).kind;
  if (kind !== 'ai' && kind !== 'search') return null;
  return botTrackedPath(pathname);
}

// [표시 이름, User-Agent 소문자 매칭 문자열] — 위에서부터 먼저 맞는 것을 사용
const AI_BOTS = [
  ['GPTBot', 'gptbot'],
  ['OAI-SearchBot', 'oai-searchbot'],
  ['ChatGPT-User', 'chatgpt-user'],
  ['PerplexityBot', 'perplexitybot'],
  ['Perplexity-User', 'perplexity-user'],
  ['ClaudeBot', 'claudebot'],
  ['Claude-User', 'claude-user'],
  ['Claude-SearchBot', 'claude-searchbot'],
  ['Anthropic-AI', 'anthropic-ai'],
  ['Google-Extended', 'google-extended'],
  ['Applebot-Extended', 'applebot-extended'],
  ['Bytespider', 'bytespider'],
  ['CCBot', 'ccbot'],
  ['Amazonbot', 'amazonbot'],
  ['Meta-ExternalAgent', 'meta-externalagent'],
  ['DuckAssistBot', 'duckassistbot'],
  ['cohere-ai', 'cohere-ai'],
  ['MistralAI-User', 'mistralai-user'],
  ['YouBot', 'youbot'],
];

const SEARCH_BOTS = [
  ['Googlebot', 'googlebot'],
  ['Yeti', 'yeti'],
  ['Bingbot', 'bingbot'],
  ['Daumoa', 'daumoa'],
  ['Applebot', 'applebot'],
];

function classifyUserAgent(ua) {
  const s = String(ua || '').toLowerCase();
  for (const [name, needle] of AI_BOTS) {
    if (s.includes(needle)) return { kind: 'ai', name };
  }
  for (const [name, needle] of SEARCH_BOTS) {
    if (s.includes(needle)) return { kind: 'search', name };
  }
  return { kind: 'general', name: '' };
}

function kstDate(ms) {
  return new Date(ms + KST_OFFSET_MS).toISOString().slice(0, 10);
}

// KST 시각(00~23 두 자리 문자열) — kstDate와 같은 KST_OFFSET_MS 기준
function kstHour(ms) {
  const h = new Date(ms + KST_OFFSET_MS).getUTCHours();
  return (h < 10 ? '0' : '') + h;
}

// ── 22) 사람 vs 자동화 분리(split) 유틸 ──
function emptySplit() { return { human: 0, auto: 0, internal: 0 }; }
function normalizeSplit(raw) {
  const s = raw && typeof raw === 'object' ? raw : {};
  const out = emptySplit();
  for (const k of SPLIT_KEYS) {
    const n = Math.floor(Number(s[k]) || 0);
    out[k] = n > 0 ? n : 0;
  }
  return out;
}
function mergeSplit(target, source) {
  const src = normalizeSplit(source);
  if (!target || typeof target !== 'object') target = emptySplit();
  for (const k of SPLIT_KEYS) target[k] = (Number(target[k]) || 0) + src[k];
  return target;
}
function splitTotal(s) {
  const o = s && typeof s === 'object' ? s : {};
  return (Number(o.human) || 0) + (Number(o.auto) || 0) + (Number(o.internal) || 0);
}
function asnNumber(cf) {
  const n = Number(cf && cf.asn);
  return Number.isFinite(n) && n > 0 ? n : 0;
}
function isCloudAsn(cf) {
  const asn = asnNumber(cf);
  return asn > 0 && CLOUD_ASNS.indexOf(asn) >= 0;
}
// /api/visit 방문(g=1)을 사람/자동화로 가볍게 추정한다(차단하지 않음).
//   internal: 자체 점검 표시(x-peanut-internal: 1 · ?internal=1 · pickle/peanut-internal UA)
//   auto    : 클라우드/호스팅 ASN · 해외 국가 · HeadlessChrome/Linux X11 UA · 비브라우저 UA · Sec-Fetch-Site 없음
//   human   : 그 밖의 일반 브라우저(추정)
function classifyVisitOrigin(ua, cf, secFetchSite, internalFlag) {
  if (internalFlag) return 'internal';
  const u = String(ua || '').toLowerCase();
  if (u.includes('peanut-internal') || u.includes('pickle-internal')) return 'internal';
  if (u.includes('headlesschrome') || u.includes('headless') || u.includes('x11; linux') || u.includes('linux x86_64') || u.includes('linux i686')) return 'auto';
  if (u && u.indexOf('mozilla/') < 0) return 'auto';
  if (isCloudAsn(cf)) return 'auto';
  const country = String((cf && cf.country) || '').trim().toUpperCase();
  if (country && country !== 'KR') return 'auto';
  if (!String(secFetchSite || '').trim()) return 'auto';
  return 'human';
}

// ── /api/stats 인증 (/report 로그인과 동일한 REPORT_KEY 서명) ──

function getCookieValue(request, name) {
  const header = (request.headers && request.headers.get('cookie')) || '';
  const parts = header.split(';');
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i];
    const eq = part.indexOf('=');
    if (eq < 0) continue;
    if (part.slice(0, eq).trim() === name) {
      try {
        return decodeURIComponent(part.slice(eq + 1).trim());
      } catch (e) {
        return '';
      }
    }
  }
  return '';
}

function bytesToHex(bytes) {
  let out = '';
  for (let i = 0; i < bytes.length; i++) out += (bytes[i] < 16 ? '0' : '') + bytes[i].toString(16);
  return out;
}

function hexToBytes(hex) {
  if (typeof hex !== 'string' || hex.length === 0 || hex.length % 2 !== 0) return null;
  if (!/^[0-9a-f]+$/.test(hex)) return null;
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return out;
}

async function hmacSha256Hex(secret, message) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw', enc.encode(String(secret)),
    { name: 'HMAC', hash: 'SHA-256' },
    false, ['sign']
  );
  const sig = await crypto.subtle.sign('HMAC', key, enc.encode(String(message)));
  return bytesToHex(new Uint8Array(sig));
}

function timingSafeEqualBytes(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

// report.js가 발급한 토큰 형식(<exp>.<hex hmac>)을 같은 REPORT_KEY로 검증한다.
async function verifyReportToken(secret, token, nowMs) {
  if (typeof token !== 'string' || token.length === 0 || token.length > 160) return false;
  const dot = token.indexOf('.');
  if (dot <= 0) return false;
  const expStr = token.slice(0, dot);
  const sig = token.slice(dot + 1);
  if (!/^[0-9]{9,12}$/.test(expStr)) return false;
  const exp = Number(expStr);
  if (!Number.isFinite(exp) || exp * 1000 <= nowMs) return false;
  const expected = await hmacSha256Hex(secret, REPORT_AUTH_PREFIX + expStr);
  return timingSafeEqualBytes(hexToBytes(expected), hexToBytes(sig));
}

// 제출된 키와 REPORT_KEY를 상수 시간에 비교한다(report.js passwordMatches와 같은 방식).
async function reportKeyMatches(secret, supplied) {
  if (typeof supplied !== 'string' || supplied.length === 0) return false;
  const a = await hmacSha256Hex(secret, 'cmp:' + secret);
  const b = await hmacSha256Hex(secret, 'cmp:' + supplied);
  return timingSafeEqualBytes(hexToBytes(a), hexToBytes(b));
}

// 인증 경로: ① /report 로그인 때 발급되는 jupjup_stats_auth 쿠키 ② x-report-key 헤더(서버 간 호출용)
async function isStatsAuthenticated(request, env) {
  const secret = env && typeof env.REPORT_KEY === 'string' ? env.REPORT_KEY.trim() : '';
  if (!secret) return false;
  try {
    const token = getCookieValue(request, REPORT_STATS_COOKIE);
    if (token && await verifyReportToken(secret, token, Date.now())) return true;
  } catch (e) {
    // 쿠키 검증 실패는 비인증으로 처리
  }
  try {
    const supplied = String((request.headers && request.headers.get('x-report-key')) || '').trim().slice(0, MAX_REPORT_KEY_LENGTH);
    if (supplied && await reportKeyMatches(secret, supplied)) return true;
  } catch (e) {
    // 헤더 검증 실패는 비인증으로 처리
  }
  return false;
}

// 비인증 공개 /api/stats 응답 — 허용된 집계만 남기고 partner·clicked·paths·aiBotPaths·aiBots·searchBots를 제거한다.
const PUBLIC_STATS_NOTE = '피넛Pick Cloudflare Pages Functions 집계의 공개 요약입니다. / , /events.json , /llms.txt 요청을 User-Agent로 AI 봇·검색 봇·일반 요청으로 나눠 날짜별(Asia/Seoul)로 셉니다. totals.dau는 /api/visit(브라우저당 KST 하루 1회, 쿠키·IP 저장 없음)로 센 사람 방문자 수이며 봇 요청은 제외됩니다. totals.clicks는 /api/click(참여 버튼 클릭, 쿠키·IP 저장 없음, AI·검색 봇 제외)으로 센 합계입니다. estimatedDirectFeed는 화면 없이 /events.json만 호출한 건수 추정치(events.json 일반 요청 - 메인 일반 요청, 최소 0)입니다. dwell({sumSec, count})과 avgDwellSec은 /api/dwell로 받은 익명 체류시간(1~1800초, AI·검색 봇 제외) 합산이고, aiPromptCopy는 /api/ai-prompt-copy로 받은 자동응모 명령어 복사 버튼 클릭 수입니다. 상세 지표는 /report 로그인 대시보드에서만 볼 수 있습니다.';

function toPublicDay(d) {
  const src = d || {};
  const t = src.totals || {};
  const dwell = normalizeDwell(src.dwell);
  return {
    date: src.date || '',
    timezone: src.timezone || 'Asia/Seoul',
    updatedAt: src.updatedAt || null,
    totals: {
      ai: Number(t.ai) || 0,
      search: Number(t.search) || 0,
      general: Number(t.general) || 0,
      all: Number(t.all) || 0,
      dau: Number(t.dau) || 0,
      clicks: Number(t.clicks) || 0,
    },
    dwell,
    avgDwellSec: avgDwellSec(dwell),
    aiPromptCopy: Math.max(0, Math.floor(Number(src.aiPromptCopy) || 0)),
    estimatedDirectFeed: Math.max(0, Number(src.estimatedDirectFeed) || 0),
  };
}

function toPublicStats(full) {
  const t = full.totals || {};
  const dwell = normalizeDwell(t.dwell);
  return {
    ok: true,
    site: full.site,
    timezone: full.timezone,
    generatedAt: full.generatedAt,
    today: full.today,
    range: full.range,
    note: PUBLIC_STATS_NOTE,
    totals: {
      ai: Number(t.ai) || 0,
      search: Number(t.search) || 0,
      general: Number(t.general) || 0,
      all: Number(t.all) || 0,
      dau: Number(t.dau) || 0,
      clicks: Number(t.clicks) || 0,
      estimatedDirectFeed: Number(t.estimatedDirectFeed) || 0,
      dwell,
      avgDwellSec: avgDwellSec(dwell),
      aiPromptCopy: Math.max(0, Math.floor(Number(t.aiPromptCopy) || 0)),
    },
    todaySummary: toPublicDay(full.todaySummary),
    days: (full.days || []).map(toPublicDay),
  };
}

function bump(obj, key, n) {
  obj[key] = (obj[key] || 0) + n;
}

// 화면 없이 /events.json만 호출한 건수 추정: (events.json 일반 요청) - (메인 일반 요청), 음수는 0.
function directFeedEstimate(paths) {
  const feed = Number((paths && paths['/events.json'] && paths['/events.json'].general) || 0);
  const home = Number((paths && paths['/'] && paths['/'].general) || 0);
  return Math.max(0, feed - home);
}

// clicked 맵을 많이 clicked 순 상위 limit개 키로 줄인다.
function capClicked(map, maxKeys) {
  const limit = maxKeys || MAX_CLICKED_KEYS;
  const keys = Object.keys(map);
  if (keys.length <= limit) return map;
  keys.sort((a, b) => (map[b] - map[a]) || (a < b ? -1 : (a > b ? 1 : 0)));
  for (let i = limit; i < keys.length; i++) delete map[keys[i]];
  return map;
}

function mergeClicked(target, source, maxKeys) {
  for (const [k, v] of Object.entries(source || {})) {
    const n = Number(v) || 0;
    if (!k || n <= 0) continue;
    const key = String(k).slice(0, MAX_CLICK_ID_LENGTH);
    target[key] = (target[key] || 0) + n;
  }
  return capClicked(target, maxKeys);
}

function normalizeClicked(raw) {
  return mergeClicked({}, raw);
}

function cleanText(value, maxLength) {
  if (typeof value !== 'string') return '';
  return value.replace(/[\u0000-\u001f\u007f]/g, ' ').trim().slice(0, maxLength);
}

function emptyRefAiBy() {
  const out = {};
  for (const k of REF_AI_BY_KEYS) out[k] = 0;
  return out;
}

function normalizeRefAiBy(raw) {
  const out = emptyRefAiBy();
  const src = raw && typeof raw === 'object' ? raw : {};
  for (const k of REF_AI_BY_KEYS) {
    const n = Number(src[k]);
    out[k] = Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }
  return out;
}

function mergeRefAiBy(target, source) {
  const src = source && typeof source === 'object' ? source : {};
  for (const k of REF_AI_BY_KEYS) {
    const n = Number(src[k]);
    if (Number.isFinite(n) && n > 0) bump(target, k, Math.floor(n));
  }
  return target;
}

function refAiByTotal(by) {
  let sum = 0;
  const src = by && typeof by === 'object' ? by : {};
  for (const k of REF_AI_BY_KEYS) sum += Number(src[k]) || 0;
  return sum;
}

function emptyRefBy() {
  const out = {};
  for (const k of REF_BY_KEYS) out[k] = 0;
  return out;
}

function normalizeRefBy(raw) {
  const out = emptyRefBy();
  const src = raw && typeof raw === 'object' ? raw : {};
  for (const k of REF_BY_KEYS) {
    const n = Number(src[k]);
    out[k] = Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }
  return out;
}

function mergeRefBy(target, source) {
  const src = source && typeof source === 'object' ? source : {};
  for (const k of REF_BY_KEYS) {
    const n = Number(src[k]);
    if (Number.isFinite(n) && n > 0) bump(target, k, Math.floor(n));
  }
  return target;
}

function refByTotal(by) {
  let sum = 0;
  const src = by && typeof by === 'object' ? by : {};
  for (const k of REF_BY_KEYS) sum += Number(src[k]) || 0;
  return sum;
}

// Referer URL → hostname (실패하면 ''). 저장은 호스트 이름만(경로·쿼리·IP 없음).
function refererHostOf(referer) {
  const ref = String(referer || '').trim();
  if (!ref) return '';
  try {
    return String(new URL(ref).hostname || '').toLowerCase();
  } catch (e) {
    return '';
  }
}

// Referer 호스트 → 저장용 짧은 이름. 소문자·끝 점 제거·www. 제거 후 형식 검증, 불일치·과길이는 'unknown'.
function normalizeRefHost(host) {
  let h = String(host || '').trim().toLowerCase();
  if (h.endsWith('.')) h = h.slice(0, -1);
  if (h.startsWith('www.')) h = h.slice(4);
  if (!h || h.length > REF_HOST_MAX_LEN || !REF_HOST_RE.test(h)) return REF_HOST_UNKNOWN;
  return h;
}

function normalizeRefHostBy(raw) {
  const out = {};
  const src = raw && typeof raw === 'object' ? raw : {};
  for (const k of Object.keys(src)) {
    const n = Number(src[k]);
    if (!Number.isFinite(n) || n <= 0) continue;
    const key = k === REF_HOST_UNKNOWN ? REF_HOST_UNKNOWN : normalizeRefHost(k);
    out[key] = (out[key] || 0) + Math.floor(n);
  }
  return capRefHostBy(out);
}

// 이름 호스트는 REF_HOST_MAX_KEYS 개까지만 — 넘치면 많은 것부터 남기고 나머지는 unknown 으로 합친다.
function capRefHostBy(map) {
  const named = Object.keys(map).filter((k) => k !== REF_HOST_UNKNOWN);
  if (named.length > REF_HOST_MAX_KEYS) {
    named.sort((a, b) => (map[b] - map[a]) || (a < b ? -1 : (a > b ? 1 : 0)));
    for (let i = REF_HOST_MAX_KEYS; i < named.length; i++) {
      map[REF_HOST_UNKNOWN] = (map[REF_HOST_UNKNOWN] || 0) + map[named[i]];
      delete map[named[i]];
    }
  }
  return map;
}

function mergeRefHostBy(target, source) {
  const src = source && typeof source === 'object' ? source : {};
  for (const k of Object.keys(src)) {
    const n = Number(src[k]) || 0;
    if (n <= 0) continue;
    const key = k === REF_HOST_UNKNOWN ? REF_HOST_UNKNOWN : normalizeRefHost(k);
    bump(target, key, Math.floor(n));
  }
  return capRefHostBy(target);
}

function refHostByTotal(by) {
  let sum = 0;
  const src = by && typeof by === 'object' ? by : {};
  for (const k of Object.keys(src)) sum += Number(src[k]) || 0;
  return sum;
}

// refBy 'other' 로 분류된 방문의 Referer 호스트를 버퍼에 +1 (하루 이름 상한 유지, 초과분은 unknown)
function noteRefHost(part, host) {
  if (!part.refHostBy || typeof part.refHostBy !== 'object') part.refHostBy = {};
  const key = normalizeRefHost(host);
  if (key !== REF_HOST_UNKNOWN && !Object.prototype.hasOwnProperty.call(part.refHostBy, key)) {
    const named = Object.keys(part.refHostBy).filter((k) => k !== REF_HOST_UNKNOWN).length;
    if (named >= REF_HOST_MAX_KEYS) {
      part.refHostBy[REF_HOST_UNKNOWN] = (Number(part.refHostBy[REF_HOST_UNKNOWN]) || 0) + 1;
      return;
    }
  }
  part.refHostBy[key] = (Number(part.refHostBy[key]) || 0) + 1;
}

function emptyDauBy() {
  const out = {};
  for (const k of DAU_CHANNEL_KEYS) out[k] = 0;
  return out;
}

function normalizeDauBy(raw) {
  const out = emptyDauBy();
  const src = raw && typeof raw === 'object' ? raw : {};
  for (const k of DAU_CHANNEL_KEYS) {
    const n = Number(src[k]);
    out[k] = Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }
  return out;
}

function mergeDauBy(target, source) {
  const src = source && typeof source === 'object' ? source : {};
  for (const k of DAU_CHANNEL_KEYS) {
    const n = Number(src[k]);
    if (Number.isFinite(n) && n > 0) bump(target, k, Math.floor(n));
  }
  return target;
}

function dauByTotal(by) {
  let sum = 0;
  const src = by && typeof by === 'object' ? by : {};
  for (const k of DAU_CHANNEL_KEYS) sum += Number(src[k]) || 0;
  return sum;
}

function emptyPvBy() {
  const out = {};
  for (const k of PV_CH_KEYS) out[k] = 0;
  return out;
}

function normalizePvBy(raw) {
  const out = emptyPvBy();
  const src = raw && typeof raw === 'object' ? raw : {};
  for (const k of PV_CH_KEYS) {
    const n = Number(src[k]);
    out[k] = Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }
  return out;
}

function mergePvBy(target, source) {
  const src = source && typeof source === 'object' ? source : {};
  for (const k of PV_CH_KEYS) {
    const n = Number(src[k]);
    if (Number.isFinite(n) && n > 0) bump(target, k, Math.floor(n));
  }
  return target;
}

function pvByTotal(by) {
  let sum = 0;
  const src = by && typeof by === 'object' ? by : {};
  for (const k of PV_CH_KEYS) sum += Number(src[k]) || 0;
  return sum;
}

// hourBy 정규화 — "00"~"23" 시간 키만, 지정한 필드만 0 이상 정수로 남긴다(값이 모두 0인 시간은 뺀다).
function pickHourBy(raw, fields) {
  const out = {};
  const src = raw && typeof raw === 'object' ? raw : {};
  for (const h of Object.keys(src)) {
    if (!HOUR_KEY_RE.test(h)) continue;
    const e = src[h] && typeof src[h] === 'object' ? src[h] : {};
    const o = {};
    let any = false;
    for (const f of fields) {
      const n = Math.floor(Number(e[f]) || 0);
      if (n > 0) { o[f] = n; any = true; }
    }
    if (any) out[h] = o;
  }
  return out;
}

function normalizeHourBy(raw) {
  return pickHourBy(raw, HOUR_FIELDS);
}

function mergeHourBy(target, source) {
  const src = normalizeHourBy(source);
  for (const h of Object.keys(src)) {
    if (!target[h] || typeof target[h] !== 'object') target[h] = {};
    for (const f of Object.keys(src[h])) bump(target[h], f, src[h][f]);
  }
  return target;
}

function hourByTotal(by, fields) {
  let sum = 0;
  const src = by && typeof by === 'object' ? by : {};
  for (const h of Object.keys(src)) {
    if (!HOUR_KEY_RE.test(h)) continue;
    const e = src[h] && typeof src[h] === 'object' ? src[h] : {};
    for (const f of fields) sum += Number(e[f]) || 0;
  }
  return sum;
}

// 버퍼(partial)의 해당 KST 시간대 필드 +1
function noteHour(part, hourKey, field) {
  if (!HOUR_KEY_RE.test(String(hourKey || ''))) return;
  if (!part.hourBy || typeof part.hourBy !== 'object') part.hourBy = {};
  const cur = part.hourBy[hourKey] && typeof part.hourBy[hourKey] === 'object' ? part.hourBy[hourKey] : (part.hourBy[hourKey] = {});
  cur[field] = (Number(cur[field]) || 0) + 1;
}

// 응답용 hourBy — 내부 원천 카운트(home)는 숨기고 feed 는 max(0, feed - home) 로 변환한다.
// 값이 모두 0인 시간은 싣지 않는다.
function publicHourBy(raw) {
  const src = normalizeHourBy(raw);
  const out = {};
  for (const h of Object.keys(src)) {
    const e = src[h];
    const item = {
      uv: Number(e.uv) || 0,
      seo: Number(e.seo) || 0,
      feed: Math.max(0, (Number(e.feed) || 0) - (Number(e.home) || 0)),
      bots: Number(e.bots) || 0,
    };
    if (item.uv + item.seo + item.feed + item.bots > 0) out[h] = item;
  }
  return out;
}

// agentHashes: 오늘 날짜 고유 해시 집합(객체 맵, 키 12 hex · 값 1). 상한 MAX_AGENT_HASHES개.
const AGENT_HASH_RE = /^[0-9a-f]{12}$/;
function normalizeAgentHashes(raw) {
  const out = {};
  const src = raw && typeof raw === 'object' ? raw : {};
  let count = 0;
  for (const k of Object.keys(src)) {
    if (!AGENT_HASH_RE.test(k)) continue;
    out[k] = 1;
    count += 1;
    if (count >= MAX_AGENT_HASHES) break;
  }
  return out;
}

function mergeAgentHashes(target, source) {
  const src = source && typeof source === 'object' ? source : {};
  let count = Object.keys(target).length;
  for (const k of Object.keys(src)) {
    if (count >= MAX_AGENT_HASHES) break;
    if (!AGENT_HASH_RE.test(k) || target[k]) continue;
    target[k] = 1;
    count += 1;
  }
  return target;
}

function agentHashCount(hashes) {
  return Object.keys(hashes && typeof hashes === 'object' ? hashes : {}).length;
}

// 같은 사이트 내부 이동(Referer) — 피넛Pick 도메인과 pages.dev 주소(이전 도메인 todayjupjup.com 포함)
function isInternalRefererHost(host) {
  if (!host) return false;
  return hostMatchesDomain(host, 'peanutpick.com') || hostMatchesDomain(host, 'todayjupjup.com') || host === 'todayjupjup.pages.dev';
}

// google.com · www.google.co.kr · google.de 같은 구글 검색 도메인만
function isGoogleHost(host) {
  const labels = String(host || '').split('.');
  const i = labels.indexOf('google');
  if (i < 0) return false;
  const rest = labels.slice(i + 1);
  if (rest.length === 1) return true;
  if (rest.length === 2) return ['co', 'com', 'or', 'ne'].indexOf(rest[0]) >= 0;
  return false;
}

// Referer 호스트 → refBy 채널 키 (허용 키만)
function classifyRefByHost(host) {
  if (!host) return '';
  if (hostMatchesDomain(host, 'threads.net') || hostMatchesDomain(host, 'threads.com')) return 'threads';
  if (hostMatchesDomain(host, 'x.com') || hostMatchesDomain(host, 'twitter.com') || hostMatchesDomain(host, 't.co')) return 'x';
  if (host === 'blog.naver.com' || host === 'm.blog.naver.com' || host === 'post.naver.com' || host === 'in.naver.com') return 'naver_blog';
  if (hostMatchesDomain(host, 'naver.com')) return 'naver_search';
  if (isGoogleHost(host)) return 'google';
  if (hostMatchesDomain(host, 'daum.net')) return 'daum';
  if (hostMatchesDomain(host, 'kakao.com') || host.includes('kakaotalk')) return 'kakao';
  if (hostMatchesDomain(host, 'instagram.com')) return 'instagram';
  if (hostMatchesDomain(host, 'youtube.com') || hostMatchesDomain(host, 'youtu.be')) return 'youtube';
  return 'other';
}

// 유입 채널 분류. 같은 사이트 내부 이동이면 '' 을 돌려 집계에서 제외한다.
//   ① 내부 Referer → 제외  ② classifyRefAiSource 가 잡은 AI 인용 유입 → ai
//   ③ ?utm_source= 허용 목록 → 해당 키  ④ 외부 Referer 호스트 → 채널 키(모르면 other)
//   ⑤ Referer 없음 → 카카오톡·인스타그램 인앱 UA 면 해당 키, 아니면 direct
function classifyRefBy(utmSource, refValue, referer, ua) {
  const ref = String(referer || '').trim();
  let host = '';
  if (ref) {
    try {
      host = new URL(ref).hostname.toLowerCase();
    } catch (e) {
      host = '';
    }
    if (host && isInternalRefererHost(host)) return '';
  }
  if (classifyRefAiSource(refValue, ref)) return 'ai';
  const utm = String(utmSource || '').trim().toLowerCase();
  if (utm && Object.prototype.hasOwnProperty.call(REF_BY_UTM, utm)) return REF_BY_UTM[utm];
  if (ref) {
    if (!host) return 'other';
    return classifyRefByHost(host);
  }
  const u = String(ua || '').toLowerCase();
  if (u.includes('kakaotalk')) return 'kakao';
  if (u.includes('instagram')) return 'instagram';
  return 'direct';
}

// Referer 호스트가 알려진 AI 서비스 도메인(또는 하위 도메인)인지
function hostMatchesDomain(host, domain) {
  return host === domain || host.endsWith('.' + domain);
}

// AI 인용 유입 출처를 정한다. 없으면 ''.
//   ① Referer 가 알려진 AI 호스트 → 그 키(chatgpt·perplexity·claude·gemini·copilot)
//   ② Referer 에 'pickle' 포함 → pickle
//   ③ ?ref=llms → llms  ④ ?ref=skill → skill  ⑤ ?ref=ai → ai_unknown
//   그 밖의 ref 값은 집계하지 않는다(임의 문자열 주입 방지).
function classifyRefAiSource(refValue, referer) {
  const ref = String(referer || '').trim();
  if (ref) {
    let host = '';
    try {
      host = new URL(ref).hostname.toLowerCase();
    } catch (e) {
      host = '';
    }
    if (host) {
      for (const [domain, key] of REF_AI_REFERER_HOSTS) {
        if (hostMatchesDomain(host, domain)) return key;
      }
    }
    if (ref.toLowerCase().includes('pickle')) return 'pickle';
  }
  const v = String(refValue || '').trim().toLowerCase();
  if (v === 'llms') return 'llms';
  if (v === 'skill') return 'skill';
  if (v === 'ai') return 'ai_unknown';
  return '';
}

function emptyPartner() {
  return { infeed_click: 0, modal_show: 0, modal_cta: 0, modal_close: 0 };
}

function normalizePartner(raw) {
  const p = raw && typeof raw === 'object' ? raw : {};
  const out = emptyPartner();
  for (const k of PARTNER_EVENTS) out[k] = Number(p[k]) || 0;
  return out;
}

function partnerTotal(p) {
  const q = normalizePartner(p);
  let sum = 0;
  for (const k of PARTNER_EVENTS) sum += q[k];
  return sum;
}

function emptyDwell() {
  return { sumSec: 0, count: 0 };
}

function normalizeDwell(raw) {
  const d = raw && typeof raw === 'object' ? raw : {};
  const sumSec = Number(d.sumSec);
  const count = Number(d.count);
  return {
    sumSec: Number.isFinite(sumSec) && sumSec > 0 ? sumSec : 0,
    count: Number.isFinite(count) && count > 0 ? Math.floor(count) : 0,
  };
}

// 평균 체류시간(초, 반올림). 표본이 없으면 null.
function avgDwellSec(dwell) {
  const d = normalizeDwell(dwell);
  return d.count > 0 ? Math.round(d.sumSec / d.count) : null;
}

function emptyDwellBy() {
  const out = {};
  for (const k of DWELL_CH_KEYS) out[k] = emptyDwell();
  return out;
}

function normalizeDwellBy(raw) {
  const out = emptyDwellBy();
  const src = raw && typeof raw === 'object' ? raw : {};
  for (const k of DWELL_CH_KEYS) out[k] = normalizeDwell(src[k]);
  return out;
}

function mergeDwellBy(target, source) {
  const src = source && typeof source === 'object' ? source : {};
  for (const k of DWELL_CH_KEYS) {
    const d = normalizeDwell(src[k]);
    if (!target[k]) target[k] = emptyDwell();
    target[k].sumSec = (Number(target[k].sumSec) || 0) + d.sumSec;
    target[k].count = (Number(target[k].count) || 0) + d.count;
  }
  return target;
}

function dwellByTotal(by) {
  let sum = 0;
  const src = by && typeof by === 'object' ? by : {};
  for (const k of DWELL_CH_KEYS) sum += Number((src[k] && src[k].count) || 0) || 0;
  return sum;
}

// 24) 광고·협업 / Peanut Studio 클릭 — studioClick: { header, about, footer } (허용 위치 키만 저장)
function emptyStudioClick() {
  return { header: 0, about: 0, footer: 0 };
}

function normalizeStudioClick(raw) {
  const s = raw && typeof raw === 'object' ? raw : {};
  const out = emptyStudioClick();
  for (const k of STUDIO_CLICK_SRCS) out[k] = Math.max(0, Math.floor(Number(s[k]) || 0));
  return out;
}

function mergeStudioClick(target, source) {
  const src = normalizeStudioClick(source);
  const out = target && typeof target === 'object' ? target : emptyStudioClick();
  for (const k of STUDIO_CLICK_SRCS) out[k] = Math.max(0, Math.floor(Number(out[k]) || 0)) + src[k];
  return out;
}

function studioClickTotal(sc) {
  const s = normalizeStudioClick(sc);
  let sum = 0;
  for (const k of STUDIO_CLICK_SRCS) sum += s[k];
  return sum;
}

function emptyPartial(date) {
  return {
    date,
    totals: { ai: 0, search: 0, general: 0, dau: 0, clicks: 0 },
    aiBots: {},
    searchBots: {},
    paths: {},
    aiBotPaths: {},
    clicked: {},
    partner: emptyPartner(),
    dwell: emptyDwell(),
    dwellBy: {},
    aiPromptCopy: 0,
    refAi: 0,
    refAiBy: {},
    foodViews: 0,
    foodCta: 0,
    issueViews: 0,
    issueCta: 0,
    trendViews: 0,
    trendCta: 0,
    cafeViews: 0,
    cafeCta: 0,
    hotViews: 0,
    detailViews: 0,
    pwaClick: 0,
    pwaInstalled: 0,
    shareClick: 0,
    alertShow: 0,
    alertKakao: 0,
    alertTg: 0,
    birdShow: 0,
    birdClose: 0,
    birdGo: 0,
    studioClick: emptyStudioClick(),
    refBy: {},
    refHostBy: {},
    dauBy: {},
    pvBy: {},
    hourBy: {},
    agentHashes: {},
    split: emptySplit(),
  };
}

function addToPartial(part, path, kind, name, hourKey) {
  part.totals[kind] += 1;
  const p = part.paths[path] || (part.paths[path] = { ai: 0, search: 0, general: 0 });
  p[kind] += 1;
  if (kind === 'ai') {
    bump(part.aiBots, name, 1);
    const bp = part.aiBotPaths[name] || (part.aiBotPaths[name] = {});
    bump(bp, path, 1);
  } else if (kind === 'search') {
    bump(part.searchBots, name, 1);
  }
  // 21) 시간별 집계 — 검색·AI 봇(bots), 일반 요청은 /events.json(feed)·/(home)을 각각 그 시간대에 +1.
  if (kind === 'ai' || kind === 'search') {
    noteHour(part, hourKey, 'bots');
  } else if (kind === 'general') {
    if (path === '/events.json') noteHour(part, hourKey, 'feed');
    else if (path === '/') noteHour(part, hourKey, 'home');
  }
}

function normalizeDay(raw) {
  const d = raw && typeof raw === 'object' ? raw : {};
  const totals = Object.assign({ ai: 0, search: 0, general: 0, dau: 0, clicks: 0 }, d.totals || {});
  totals.ai = Number(totals.ai) || 0;
  totals.search = Number(totals.search) || 0;
  totals.general = Number(totals.general) || 0;
  totals.dau = Number(totals.dau) || 0;
  totals.clicks = Number(totals.clicks) || 0;
  totals.all = totals.ai + totals.search + totals.general;
  const paths = d.paths || {};
  const dwell = normalizeDwell(d.dwell);
  const dwellBy = normalizeDwellBy(d.dwellBy);
  const aiPromptCopy = Math.max(0, Math.floor(Number(d.aiPromptCopy) || 0));
  const refAi = Math.max(0, Math.floor(Number(d.refAi) || 0));
  const refAiBy = normalizeRefAiBy(d.refAiBy);
  const foodViews = Math.max(0, Math.floor(Number(d.foodViews) || 0));
  const foodCta = Math.max(0, Math.floor(Number(d.foodCta) || 0));
  const issueViews = Math.max(0, Math.floor(Number(d.issueViews) || 0));
  const issueCta = Math.max(0, Math.floor(Number(d.issueCta) || 0));
  const trendViews = Math.max(0, Math.floor(Number(d.trendViews) || 0));
  const trendCta = Math.max(0, Math.floor(Number(d.trendCta) || 0));
  const cafeViews = Math.max(0, Math.floor(Number(d.cafeViews) || 0));
  const cafeCta = Math.max(0, Math.floor(Number(d.cafeCta) || 0));
  const hotViews = Math.max(0, Math.floor(Number(d.hotViews) || 0));
  const detailViews = Math.max(0, Math.floor(Number(d.detailViews) || 0));
  const pwaClick = Math.max(0, Math.floor(Number(d.pwaClick) || 0));
  const pwaInstalled = Math.max(0, Math.floor(Number(d.pwaInstalled) || 0));
  const shareClick = Math.max(0, Math.floor(Number(d.shareClick) || 0));
  const alertShow = Math.max(0, Math.floor(Number(d.alertShow) || 0));
  const alertKakao = Math.max(0, Math.floor(Number(d.alertKakao) || 0));
  const alertTg = Math.max(0, Math.floor(Number(d.alertTg) || 0));
  const birdShow = Math.max(0, Math.floor(Number(d.birdShow) || 0));
  const birdClose = Math.max(0, Math.floor(Number(d.birdClose) || 0));
  const birdGo = Math.max(0, Math.floor(Number(d.birdGo) || 0));
  const studioClick = normalizeStudioClick(d.studioClick);
  const refBy = normalizeRefBy(d.refBy);
  const refHostBy = normalizeRefHostBy(d.refHostBy);
  const dauBy = normalizeDauBy(d.dauBy);
  const pvBy = normalizePvBy(d.pvBy);
  const hourBy = normalizeHourBy(d.hourBy);
  const agentHashes = normalizeAgentHashes(d.agentHashes);
  // 22) split·cloudFeed 는 기록이 있을 때만 싣는다(필드 없음 = 수집 전, 값 0 = 수집 후 0회).
  const hasSplit = !!(d.split && typeof d.split === 'object');
  const split = hasSplit ? normalizeSplit(d.split) : null;
  const hasCloudFeed = typeof d.cloudFeed === 'number' && Number.isFinite(d.cloudFeed);
  const cloudFeed = hasCloudFeed ? Math.max(0, Math.floor(d.cloudFeed)) : null;
  const out = {
    date: d.date || '',
    timezone: 'Asia/Seoul',
    updatedAt: d.updatedAt || null,
    totals,
    clicked: normalizeClicked(d.clicked),
    partner: normalizePartner(d.partner),
    dwell,
    dwellBy,
    avgDwellSec: avgDwellSec(dwell),
    aiPromptCopy,
    refAi,
    refAiBy,
    foodViews,
    foodCta,
    issueViews,
    issueCta,
    trendViews,
    trendCta,
    cafeViews,
    cafeCta,
    hotViews,
    detailViews,
    pwaClick,
    pwaInstalled,
    shareClick,
    alertShow,
    alertKakao,
    alertTg,
    birdShow,
    birdClose,
    birdGo,
    studioClick,
    refBy,
    refHostBy,
    dauBy,
    pvBy,
    hourBy,
    agentHashes,
    agentUniques: agentHashCount(agentHashes),
    estimatedDirectFeed: directFeedEstimate(paths),
    aiBots: d.aiBots || {},
    searchBots: d.searchBots || {},
    paths,
    aiBotPaths: d.aiBotPaths || {},
  };
  if (split) out.split = split;
  if (cloudFeed !== null) out.cloudFeed = cloudFeed;
  return out;
}

// 사람 키(stats:v1:day)와 봇 키(stats:v1:bot) 레코드를 응답용 하루 레코드 하나로 투명하게 병합한다.
// 예전(12/21~12/26) 통합 레코드는 봇 키가 없어도 그 안의 봇 필드가 그대로 살아남는다.
function combineDay(humanRaw, botRaw) {
  const base = normalizeDay(humanRaw || botRaw || {});
  if (botRaw) {
    const bot = normalizeDay(botRaw);
    if (!base.date && bot.date) base.date = bot.date;
    base.totals.ai += bot.totals.ai;
    base.totals.search += bot.totals.search;
    base.totals.general += bot.totals.general;
    base.totals.all = base.totals.ai + base.totals.search + base.totals.general;
    mergeAgentHashes(base.agentHashes, bot.agentHashes);
    // hourBy: 사람 키(uv·seo)와 봇 키(feed·home·bots)를 합친다. humanRaw 가 없으면 base 가 이미 봇 레코드다.
    if (humanRaw) mergeHourBy(base.hourBy, bot.hourBy);
    // 22) cloudFeed 는 봇 키에만 있다. humanRaw 가 없으면 base 가 이미 봇 레코드라 중복 합산하지 않는다.
    if (humanRaw && typeof bot.cloudFeed === 'number') base.cloudFeed = (Number(base.cloudFeed) || 0) + bot.cloudFeed;
    for (const [k, v] of Object.entries(bot.aiBots)) bump(base.aiBots, k, v);
    for (const [k, v] of Object.entries(bot.searchBots)) bump(base.searchBots, k, v);
    for (const [path, counts] of Object.entries(bot.paths)) {
      const cur = base.paths[path] || (base.paths[path] = { ai: 0, search: 0, general: 0 });
      cur.ai += counts.ai || 0;
      cur.search += counts.search || 0;
      cur.general += counts.general || 0;
    }
    for (const [botName, paths] of Object.entries(bot.aiBotPaths)) {
      const cur = base.aiBotPaths[botName] || (base.aiBotPaths[botName] = {});
      for (const [path, n] of Object.entries(paths)) bump(cur, path, n);
    }
    if (bot.updatedAt && (!base.updatedAt || String(bot.updatedAt) > String(base.updatedAt))) base.updatedAt = bot.updatedAt;
  }
  base.agentUniques = agentHashCount(base.agentHashes);
  base.estimatedDirectFeed = directFeedEstimate(base.paths);
  return base;
}

// 응답에 싣지 않는 내부 필드(agentHashes 해시 목록)를 빼고 hourBy 를 응답 형태(uv·seo·feed·bots)로 바꾼 사본.
function stripInternalDay(d) {
  const out = Object.assign({}, d);
  delete out.agentHashes;
  out.hourBy = publicHourBy(d.hourBy);
  return out;
}

function mergeDay(existingRaw, part, date) {
  const base = normalizeDay(existingRaw || { date });
  if (!base.date) base.date = date;
  base.totals.ai += part.totals.ai;
  base.totals.search += part.totals.search;
  base.totals.general += part.totals.general;
  base.totals.dau += Number(part.totals.dau) || 0;
  base.totals.clicks += Number(part.totals.clicks) || 0;
  base.totals.all = base.totals.ai + base.totals.search + base.totals.general;
  mergeClicked(base.clicked, part.clicked);
  const partPartner = normalizePartner(part.partner);
  for (const k of PARTNER_EVENTS) base.partner[k] += partPartner[k];
  const partDwell = normalizeDwell(part.dwell);
  base.dwell.sumSec += partDwell.sumSec;
  base.dwell.count += partDwell.count;
  mergeDwellBy(base.dwellBy, part.dwellBy);
  base.avgDwellSec = avgDwellSec(base.dwell);
  base.aiPromptCopy = Math.max(0, Math.floor(Number(base.aiPromptCopy) || 0)) + Math.max(0, Math.floor(Number(part.aiPromptCopy) || 0));
  base.refAi = Math.max(0, Math.floor(Number(base.refAi) || 0)) + Math.max(0, Math.floor(Number(part.refAi) || 0));
  mergeRefAiBy(base.refAiBy, part.refAiBy);
  base.foodViews = Math.max(0, Math.floor(Number(base.foodViews) || 0)) + Math.max(0, Math.floor(Number(part.foodViews) || 0));
  base.foodCta = Math.max(0, Math.floor(Number(base.foodCta) || 0)) + Math.max(0, Math.floor(Number(part.foodCta) || 0));
  base.issueViews = Math.max(0, Math.floor(Number(base.issueViews) || 0)) + Math.max(0, Math.floor(Number(part.issueViews) || 0));
  base.issueCta = Math.max(0, Math.floor(Number(base.issueCta) || 0)) + Math.max(0, Math.floor(Number(part.issueCta) || 0));
  base.trendViews = Math.max(0, Math.floor(Number(base.trendViews) || 0)) + Math.max(0, Math.floor(Number(part.trendViews) || 0));
  base.trendCta = Math.max(0, Math.floor(Number(base.trendCta) || 0)) + Math.max(0, Math.floor(Number(part.trendCta) || 0));
  base.cafeViews = Math.max(0, Math.floor(Number(base.cafeViews) || 0)) + Math.max(0, Math.floor(Number(part.cafeViews) || 0));
  base.cafeCta = Math.max(0, Math.floor(Number(base.cafeCta) || 0)) + Math.max(0, Math.floor(Number(part.cafeCta) || 0));
  base.hotViews = Math.max(0, Math.floor(Number(base.hotViews) || 0)) + Math.max(0, Math.floor(Number(part.hotViews) || 0));
  base.detailViews = Math.max(0, Math.floor(Number(base.detailViews) || 0)) + Math.max(0, Math.floor(Number(part.detailViews) || 0));
  base.pwaClick = Math.max(0, Math.floor(Number(base.pwaClick) || 0)) + Math.max(0, Math.floor(Number(part.pwaClick) || 0));
  base.pwaInstalled = Math.max(0, Math.floor(Number(base.pwaInstalled) || 0)) + Math.max(0, Math.floor(Number(part.pwaInstalled) || 0));
  base.shareClick = Math.max(0, Math.floor(Number(base.shareClick) || 0)) + Math.max(0, Math.floor(Number(part.shareClick) || 0));
  base.alertShow = Math.max(0, Math.floor(Number(base.alertShow) || 0)) + Math.max(0, Math.floor(Number(part.alertShow) || 0));
  base.alertKakao = Math.max(0, Math.floor(Number(base.alertKakao) || 0)) + Math.max(0, Math.floor(Number(part.alertKakao) || 0));
  base.alertTg = Math.max(0, Math.floor(Number(base.alertTg) || 0)) + Math.max(0, Math.floor(Number(part.alertTg) || 0));
  base.birdShow = Math.max(0, Math.floor(Number(base.birdShow) || 0)) + Math.max(0, Math.floor(Number(part.birdShow) || 0));
  base.birdClose = Math.max(0, Math.floor(Number(base.birdClose) || 0)) + Math.max(0, Math.floor(Number(part.birdClose) || 0));
  base.birdGo = Math.max(0, Math.floor(Number(base.birdGo) || 0)) + Math.max(0, Math.floor(Number(part.birdGo) || 0));
  base.studioClick = mergeStudioClick(base.studioClick, part.studioClick);
  mergeRefBy(base.refBy, part.refBy);
  if (!base.refHostBy) base.refHostBy = {};
  mergeRefHostBy(base.refHostBy, part.refHostBy);
  mergeDauBy(base.dauBy, part.dauBy);
  mergePvBy(base.pvBy, part.pvBy);
  mergeAgentHashes(base.agentHashes, part.agentHashes);
  mergeHourBy(base.hourBy, part.hourBy);
  // 22) split(사람 키) · cloudFeed(봇 키) — 값이 있을 때만 기존 레코드에 합친다(0 인 분리 버퍼가 옛 레코드에 필드를 만들지 않게).
  const partSplit = normalizeSplit(part.split);
  if (splitTotal(partSplit) > 0 || base.split) base.split = mergeSplit(base.split || emptySplit(), partSplit);
  if (typeof part.cloudFeed === 'number') base.cloudFeed = (Number(base.cloudFeed) || 0) + part.cloudFeed;
  base.agentUniques = agentHashCount(base.agentHashes);
  for (const [k, v] of Object.entries(part.aiBots)) bump(base.aiBots, k, v);
  for (const [k, v] of Object.entries(part.searchBots)) bump(base.searchBots, k, v);
  for (const [path, counts] of Object.entries(part.paths)) {
    const cur = base.paths[path] || (base.paths[path] = { ai: 0, search: 0, general: 0 });
    cur.ai += counts.ai;
    cur.search += counts.search;
    cur.general += counts.general;
  }
  for (const [bot, paths] of Object.entries(part.aiBotPaths)) {
    const cur = base.aiBotPaths[bot] || (base.aiBotPaths[bot] = {});
    for (const [path, n] of Object.entries(paths)) bump(cur, path, n);
  }
  base.estimatedDirectFeed = directFeedEstimate(base.paths);
  base.updatedAt = new Date().toISOString();
  return base;
}

// Worker isolate 안에서만 유지되는 버퍼
const pending = new Map(); // date -> partial
let flushTimerScheduled = false;
const lastKnownWriteAt = { human: 0, bot: 0 };  // 이 isolate가 마지막으로 확인한 키별 updatedAt (ms)
let nextRetryAt = 0;       // KV 오류·쓰기 상한으로 다음 flush 시도를 미룰 시각 (ms)

function getPartial(date) {
  let part = pending.get(date);
  if (!part) {
    part = emptyPartial(date);
    pending.set(date, part);
  }
  return part;
}

// partial(요청 버퍼) 두 개를 하나로 합친다. (flush에서 건너뛴 버퍼를 pending에 되돌릴 때 사용)
function addPartial(dst, src) {
  dst.totals.ai += src.totals.ai || 0;
  dst.totals.search += src.totals.search || 0;
  dst.totals.general += src.totals.general || 0;
  dst.totals.dau += Number(src.totals.dau) || 0;
  dst.totals.clicks += Number(src.totals.clicks) || 0;
  if (!dst.clicked) dst.clicked = {};
  mergeClicked(dst.clicked, src.clicked);
  if (!dst.partner) dst.partner = emptyPartner();
  const srcPartner = normalizePartner(src.partner);
  for (const k of PARTNER_EVENTS) dst.partner[k] += srcPartner[k];
  if (!dst.dwell) dst.dwell = emptyDwell();
  const srcDwell = normalizeDwell(src.dwell);
  dst.dwell.sumSec += srcDwell.sumSec;
  dst.dwell.count += srcDwell.count;
  if (!dst.dwellBy) dst.dwellBy = {};
  mergeDwellBy(dst.dwellBy, src.dwellBy);
  dst.aiPromptCopy = (Number(dst.aiPromptCopy) || 0) + (Number(src.aiPromptCopy) || 0);
  dst.refAi = (Number(dst.refAi) || 0) + (Number(src.refAi) || 0);
  if (!dst.refAiBy) dst.refAiBy = {};
  mergeRefAiBy(dst.refAiBy, src.refAiBy);
  dst.foodViews = (Number(dst.foodViews) || 0) + (Number(src.foodViews) || 0);
  dst.foodCta = (Number(dst.foodCta) || 0) + (Number(src.foodCta) || 0);
  dst.issueViews = (Number(dst.issueViews) || 0) + (Number(src.issueViews) || 0);
  dst.issueCta = (Number(dst.issueCta) || 0) + (Number(src.issueCta) || 0);
  dst.trendViews = (Number(dst.trendViews) || 0) + (Number(src.trendViews) || 0);
  dst.trendCta = (Number(dst.trendCta) || 0) + (Number(src.trendCta) || 0);
  dst.cafeViews = (Number(dst.cafeViews) || 0) + (Number(src.cafeViews) || 0);
  dst.cafeCta = (Number(dst.cafeCta) || 0) + (Number(src.cafeCta) || 0);
  dst.hotViews = (Number(dst.hotViews) || 0) + (Number(src.hotViews) || 0);
  dst.detailViews = (Number(dst.detailViews) || 0) + (Number(src.detailViews) || 0);
  dst.pwaClick = (Number(dst.pwaClick) || 0) + (Number(src.pwaClick) || 0);
  dst.pwaInstalled = (Number(dst.pwaInstalled) || 0) + (Number(src.pwaInstalled) || 0);
  dst.shareClick = (Number(dst.shareClick) || 0) + (Number(src.shareClick) || 0);
  dst.alertShow = (Number(dst.alertShow) || 0) + (Number(src.alertShow) || 0);
  dst.alertKakao = (Number(dst.alertKakao) || 0) + (Number(src.alertKakao) || 0);
  dst.alertTg = (Number(dst.alertTg) || 0) + (Number(src.alertTg) || 0);
  dst.birdShow = (Number(dst.birdShow) || 0) + (Number(src.birdShow) || 0);
  dst.birdClose = (Number(dst.birdClose) || 0) + (Number(src.birdClose) || 0);
  dst.birdGo = (Number(dst.birdGo) || 0) + (Number(src.birdGo) || 0);
  if (!dst.studioClick) dst.studioClick = emptyStudioClick();
  mergeStudioClick(dst.studioClick, src.studioClick);
  if (!dst.refBy) dst.refBy = {};
  mergeRefBy(dst.refBy, src.refBy);
  if (!dst.refHostBy) dst.refHostBy = {};
  mergeRefHostBy(dst.refHostBy, src.refHostBy);
  if (!dst.dauBy) dst.dauBy = {};
  mergeDauBy(dst.dauBy, src.dauBy);
  if (!dst.pvBy) dst.pvBy = {};
  mergePvBy(dst.pvBy, src.pvBy);
  if (!dst.agentHashes) dst.agentHashes = {};
  mergeAgentHashes(dst.agentHashes, src.agentHashes);
  if (!dst.hourBy) dst.hourBy = {};
  mergeHourBy(dst.hourBy, src.hourBy);
  if (splitTotal(src.split) > 0) dst.split = mergeSplit(dst.split || emptySplit(), src.split);
  if (typeof src.cloudFeed === 'number') dst.cloudFeed = (Number(dst.cloudFeed) || 0) + src.cloudFeed;
  for (const [k, v] of Object.entries(src.aiBots)) bump(dst.aiBots, k, v);
  for (const [k, v] of Object.entries(src.searchBots)) bump(dst.searchBots, k, v);
  for (const [path, counts] of Object.entries(src.paths)) {
    const cur = dst.paths[path] || (dst.paths[path] = { ai: 0, search: 0, general: 0 });
    cur.ai += counts.ai || 0;
    cur.search += counts.search || 0;
    cur.general += counts.general || 0;
  }
  for (const [bot, paths] of Object.entries(src.aiBotPaths)) {
    const cur = dst.aiBotPaths[bot] || (dst.aiBotPaths[bot] = {});
    for (const [path, n] of Object.entries(paths)) bump(cur, path, n);
  }
  return dst;
}

function restorePending(date, part) {
  addPartial(getPartial(date), part);
}

// 사람 행동(사람 키 stats:v1:day)이 pending 에 있는지
function hasHumanActivity(part) {
  return hourByTotal(part.hourBy, HUMAN_HOUR_FIELDS) > 0 || splitTotal(part.split) > 0 || (part.totals.dau || 0) > 0 || (part.totals.clicks || 0) > 0 || partnerTotal(part.partner) > 0 || normalizeDwell(part.dwell).count > 0 || dwellByTotal(part.dwellBy) > 0 || (Number(part.aiPromptCopy) || 0) > 0 || (Number(part.refAi) || 0) > 0 || refAiByTotal(part.refAiBy) > 0 || (Number(part.foodViews) || 0) > 0 || (Number(part.foodCta) || 0) > 0 || (Number(part.issueViews) || 0) > 0 || (Number(part.issueCta) || 0) > 0 || (Number(part.trendViews) || 0) > 0 || (Number(part.trendCta) || 0) > 0 || (Number(part.cafeViews) || 0) > 0 || (Number(part.cafeCta) || 0) > 0 || (Number(part.hotViews) || 0) > 0 || (Number(part.detailViews) || 0) > 0 || (Number(part.pwaClick) || 0) > 0 || (Number(part.pwaInstalled) || 0) > 0 || (Number(part.shareClick) || 0) > 0 || (Number(part.alertShow) || 0) > 0 || (Number(part.alertKakao) || 0) > 0 || (Number(part.alertTg) || 0) > 0 || (Number(part.birdShow) || 0) > 0 || (Number(part.birdClose) || 0) > 0 || (Number(part.birdGo) || 0) > 0 || studioClickTotal(part.studioClick) > 0 || refByTotal(part.refBy) > 0 || refHostByTotal(part.refHostBy) > 0 || dauByTotal(part.dauBy) > 0 || pvByTotal(part.pvBy) > 0;
}

// 고빈도 봇·경로·에이전트 조회(봇 키 stats:v1:bot)가 pending 에 있는지
function hasBotActivity(part) {
  return (part.totals.ai || 0) + (part.totals.search || 0) + (part.totals.general || 0) > 0 || hourByTotal(part.hourBy, BOT_HOUR_FIELDS) > 0 || agentHashCount(part.agentHashes) > 0 || (Number(part.cloudFeed) || 0) > 0;
}

// 사람 키·봇 키 각각 pending 에 맞는 최소 시도 간격을 돌려준다(없으면 Infinity).
function gateForPending() {
  let humanGate = Infinity;
  let botGate = Infinity;
  for (const part of pending.values()) {
    if (hasBotActivity(part)) botGate = Math.min(botGate, BOT_MIN_INTERVAL_MS);
    if ((part.totals.dau || 0) > 0) humanGate = Math.min(humanGate, DAU_MIN_INTERVAL_MS);
    else if (hasHumanActivity(part)) humanGate = Math.min(humanGate, CLICK_MIN_INTERVAL_MS);
  }
  return { humanGate, botGate };
}

function cloneJson(v) {
  try { return JSON.parse(JSON.stringify(v || {})); } catch (e) { return {}; }
}

// flush 버퍼에서 사람 행동 부분만 떼어 낸다(사람 키 stats:v1:day 용). 없으면 null.
function humanPartOf(part, date) {
  if (!hasHumanActivity(part)) return null;
  const out = emptyPartial(date);
  out.totals.dau = Number(part.totals.dau) || 0;
  out.totals.clicks = Number(part.totals.clicks) || 0;
  out.clicked = cloneJson(part.clicked);
  out.partner = normalizePartner(part.partner);
  out.dwell = normalizeDwell(part.dwell);
  out.dwellBy = cloneJson(part.dwellBy);
  out.aiPromptCopy = Number(part.aiPromptCopy) || 0;
  out.refAi = Number(part.refAi) || 0;
  out.refAiBy = cloneJson(part.refAiBy);
  out.foodViews = Number(part.foodViews) || 0;
  out.foodCta = Number(part.foodCta) || 0;
  out.issueViews = Number(part.issueViews) || 0;
  out.issueCta = Number(part.issueCta) || 0;
  out.trendViews = Number(part.trendViews) || 0;
  out.trendCta = Number(part.trendCta) || 0;
  out.cafeViews = Number(part.cafeViews) || 0;
  out.cafeCta = Number(part.cafeCta) || 0;
  out.hotViews = Number(part.hotViews) || 0;
  out.detailViews = Number(part.detailViews) || 0;
  out.pwaClick = Number(part.pwaClick) || 0;
  out.pwaInstalled = Number(part.pwaInstalled) || 0;
  out.shareClick = Number(part.shareClick) || 0;
  out.alertShow = Number(part.alertShow) || 0;
  out.alertKakao = Number(part.alertKakao) || 0;
  out.alertTg = Number(part.alertTg) || 0;
  out.birdShow = Number(part.birdShow) || 0;
  out.birdClose = Number(part.birdClose) || 0;
  out.birdGo = Number(part.birdGo) || 0;
  out.studioClick = normalizeStudioClick(part.studioClick);
  out.refBy = cloneJson(part.refBy);
  out.refHostBy = cloneJson(part.refHostBy);
  out.dauBy = cloneJson(part.dauBy);
  out.pvBy = cloneJson(part.pvBy);
  out.hourBy = pickHourBy(part.hourBy, HUMAN_HOUR_FIELDS);
  out.split = normalizeSplit(part.split);
  return out;
}

// flush 버퍼에서 봇·경로·에이전트 부분만 떼어 낸다(봇 키 stats:v1:bot 용). 없으면 null.
function botPartOf(part, date) {
  if (!hasBotActivity(part)) return null;
  const out = emptyPartial(date);
  out.totals.ai = Number(part.totals.ai) || 0;
  out.totals.search = Number(part.totals.search) || 0;
  out.totals.general = Number(part.totals.general) || 0;
  out.paths = cloneJson(part.paths);
  out.aiBots = cloneJson(part.aiBots);
  out.searchBots = cloneJson(part.searchBots);
  out.aiBotPaths = cloneJson(part.aiBotPaths);
  out.hourBy = pickHourBy(part.hourBy, BOT_HOUR_FIELDS);
  out.agentHashes = normalizeAgentHashes(part.agentHashes);
  out.cloudFeed = Number(part.cloudFeed) || 0;
  return out;
}

// 한 키(stats:v1:day 또는 stats:v1:bot)를 KV 에서 읽어 합치고 쓴다.
// 반환 { restore, retryAt } — restore=true 면 호출부가 이 부분을 pending 에 되돌린다.
async function flushRecord(kv, key, kind, part, date, now, utcDay) {
  let existing = null;
  try {
    existing = await kv.get(key, 'json');
  } catch (e) {
    // KV 읽기 실패: 기존 기록을 모르면 덮어쓸 수 없으니 이번엔 쓰지 않고 되돌려 둔다.
    return { restore: true, retryAt: now + FAIL_RETRY_BACKOFF_MS };
  }

  const existingUpdatedMs = existing && existing.updatedAt ? (Date.parse(existing.updatedAt) || 0) : 0;
  if (existingUpdatedMs > lastKnownWriteAt[kind]) lastKnownWriteAt[kind] = existingUpdatedMs;

  const meta = existing && existing.meta && typeof existing.meta === 'object' ? existing.meta : {};
  const writesToday = meta.utcDay === utcDay ? (Number(meta.writes) || 0) : 0;

  if (writesToday >= MAX_WRITES_PER_RECORD_UTC_DAY) {
    // 이 키의 UTC 하루 쓰기 상한 도달: 더 쓰지 않고 pending 에 되돌려 둔다.
    return { restore: true, retryAt: now + BUDGET_RETRY_BACKOFF_MS };
  }

  let minInterval = MIN_WRITE_INTERVAL_MS;
  if (writesToday < DAU_PRIORITY_WRITE_CEILING) {
    if (kind === 'bot') minInterval = BOT_MIN_INTERVAL_MS;
    else minInterval = (part.totals.dau || 0) > 0 ? DAU_MIN_INTERVAL_MS : CLICK_MIN_INTERVAL_MS;
  }

  if (now - existingUpdatedMs < minInterval) {
    // 다른 isolate 가 방금 쓴 경우 포함: 아직 갱신 간격 전이므로 되돌려 두고 다음 요청 때 다시 본다.
    return { restore: true, retryAt: 0 };
  }

  try {
    const merged = mergeDay(existing, part, date);
    merged.meta = { utcDay, writes: writesToday + 1 }; // 내부용(응답의 normalizeDay 가 걸러 낸다)
    await kv.put(key, JSON.stringify(merged), { expirationTtl: KV_DAY_TTL_SECONDS });
    lastKnownWriteAt[kind] = Math.max(lastKnownWriteAt[kind], now);
    return { restore: false, retryAt: 0 };
  } catch (e) {
    // KV 쓰기 실패(한도 초과 429 등): 기록을 되돌려 두고 사이트 응답에는 영향을 주지 않는다.
    return { restore: true, retryAt: now + FAIL_RETRY_BACKOFF_MS };
  }
}

async function flushPending(env) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv || pending.size === 0) return;

  // KV I/O 동안 새로 들어온 요청은 새 pending 에 쌓이도록, 지금까지 모은 것만 떼어 낸다.
  const snapshot = Array.from(pending.entries());
  pending.clear();

  const now = Date.now();
  const utcDay = new Date(now).toISOString().slice(0, 10);
  let retryCandidate = 0;
  const markRetry = (t) => { if (!t) return; if (!retryCandidate || t < retryCandidate) retryCandidate = t; };

  for (const [date, part] of snapshot) {
    // 사람 행동은 stats:v1:day, 봇·경로·에이전트는 stats:v1:bot — 서로 다른 키라
    // 고빈도 봇 쓰기가 사람 DAU·클릭을 막거나 덮어쓰지 못한다.
    const human = humanPartOf(part, date);
    if (human) {
      const res = await flushRecord(kv, KV_DAY_PREFIX + date, 'human', human, date, now, utcDay);
      if (res.restore) restorePending(date, human);
      markRetry(res.retryAt);
    }
    const bot = botPartOf(part, date);
    if (bot) {
      const res = await flushRecord(kv, KV_BOT_PREFIX + date, 'bot', bot, date, now, utcDay);
      if (res.restore) restorePending(date, bot);
      markRetry(res.retryAt);
    }
  }

  nextRetryAt = retryCandidate;
}

function scheduleFlush(env, waitUntil) {
  if (flushTimerScheduled || pending.size === 0) return;

  const now = Date.now();
  if (now < nextRetryAt) return;
  const gates = gateForPending();
  const humanDue = gates.humanGate !== Infinity && (now - lastKnownWriteAt.human >= gates.humanGate);
  const botDue = gates.botGate !== Infinity && (now - lastKnownWriteAt.bot >= gates.botGate);
  if (!humanDue && !botDue) return; // 아직 이르다 — 다음 요청이 들어올 때 다시 판단

  if (typeof waitUntil === 'function') {
    flushTimerScheduled = true;
    const wait = new Promise((resolve) => {
      setTimeout(() => {
        flushTimerScheduled = false;
        flushPending(env).then(resolve, resolve);
      }, FLUSH_DELAY_MS);
    });
    try {
      waitUntil(wait);
    } catch (e) {
      flushTimerScheduled = false;
      flushPending(env).catch(() => {});
    }
  } else {
    flushPending(env).catch(() => {});
  }
}

function recordRequest(env, waitUntil, path, ua, cf) {
  if (!env || !env.JUPJUP_STATS) return;
  const now = Date.now();
  const date = kstDate(now);
  const hourKey = kstHour(now);
  const part = getPartial(date);
  const client = classifyUserAgent(ua);
  addToPartial(part, path, client.kind, client.name, hourKey);
  // 22) /events.json 일반 요청이 클라우드/호스팅 ASN 에서 오면 같은 봇 키의 cloudFeed 에 +1(추가 KV 쓰기 0).
  if (path === '/events.json' && client.kind === 'general' && isCloudAsn(cf)) {
    part.cloudFeed = (Number(part.cloudFeed) || 0) + 1;
  }
  scheduleFlush(env, waitUntil);
}

// 사람 방문 DAU(전체·채널별) + 채널별 페이지뷰(pvBy) + 유입 채널(refBy): AI·검색 봇이 아닌 요청만 KST 오늘 날짜에 +1 한다.
//   opts = { global, channel, channelDau, pv, utmSource, refValue, referer }
//   - global  : totals.dau +1, 같은 호출에서 refBy[채널] +1 (진짜 브라우저의 g=1 호출에서만)
//   - channel : dauBy[channel] +1 (DAU_CHANNEL_KEYS 허용 키만. pv=1 새 형식은 channelDau(c=1)·global(g=1)일 때만)
//   - pv      : pvBy[channel] +1 (허용 채널 밖이면 other) — 진짜 브라우저 JS 페이지뷰
function recordVisit(env, waitUntil, ua, opts) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const o = opts && typeof opts === 'object' ? opts : {};
  const now = Date.now();
  const date = kstDate(now);
  const hourKey = kstHour(now);
  const part = getPartial(date);
  let counted = false;
  if (o.global) {
    part.totals.dau = (Number(part.totals.dau) || 0) + 1;
    noteHour(part, hourKey, 'uv'); // 21) 시간별 온 사람(전체 방문)
    counted = true;
    // 22) 사람 vs 자동화 분리 — DAU(g=1) 방문을 클라우드 ASN·국가·헤더·UA 로 가볍게 추정해 누적한다(차단 없음).
    const origin = classifyVisitOrigin(ua, o.cf, o.secFetchSite, o.internalFlag);
    if (!part.split || typeof part.split !== 'object') part.split = emptySplit();
    part.split[origin] = (Number(part.split[origin]) || 0) + 1;
    // 유입 채널(refBy) — 브라우저가 보낸 Referer·utm_source·?ref 값만 분류한다(내부 이동 Referer 는 '' 로 제외).
    const refKey = classifyRefBy(o.utmSource, o.refValue, o.referer, ua);
    if (refKey && REF_BY_KEYS.indexOf(refKey) >= 0) {
      if (!part.refBy) part.refBy = {};
      part.refBy[refKey] = (Number(part.refBy[refKey]) || 0) + 1;
      if (refKey === 'other') noteRefHost(part, refererHostOf(o.referer));
      // 21) 시간별 검색 유입 — 구글·네이버(검색·블로그) 유입만
      if (SEO_REF_KEYS.indexOf(refKey) >= 0) noteHour(part, hourKey, 'seo');
    }
  }
  const channel = String(o.channel || '').trim().toLowerCase();
  const validChannel = channel && DAU_CHANNEL_KEYS.indexOf(channel) >= 0 ? channel : '';
  // pv=1 새 형식은 c=1(채널 DAU) 또는 g=1 일 때만 dauBy +1 — 페이지뷰마다 채널 DAU 가 다시 올라가지 않게 한다.
  // pv 없는 기존 요청은 ch 가 있으면 그대로 +1(하위호환).
  if (validChannel && (o.channelDau || o.global || !o.pv)) {
    if (!part.dauBy) part.dauBy = {};
    part.dauBy[validChannel] = (Number(part.dauBy[validChannel]) || 0) + 1;
    counted = true;
  }
  if (o.pv) {
    const pk = PV_CH_KEYS.indexOf(channel) >= 0 ? channel : 'other';
    if (!part.pvBy || typeof part.pvBy !== 'object') part.pvBy = {};
    part.pvBy[pk] = (Number(part.pvBy[pk]) || 0) + 1;
    counted = true;
  }
  if (counted) scheduleFlush(env, waitUntil);
  return counted;
}

// 에이전트 고유 출처(agentUniques): /events.json 비봇 GET 요청의 IP + KST 날짜(+ 환경 시크릿)를
// 단방향 SHA-256 앞 12 hex 로만 해시한다. 원본 IP 는 저장·로그하지 않는다.
async function hashAgentIp(env, ip, date) {
  const secret = env && typeof env.REPORT_KEY === 'string' && env.REPORT_KEY.trim() ? env.REPORT_KEY.trim() : AGENT_HASH_SALT_FALLBACK;
  const enc = new TextEncoder();
  const bytes = enc.encode(String(ip || '').slice(0, 64) + '|' + date + '|' + secret);
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return bytesToHex(new Uint8Array(digest)).slice(0, 12);
}

// /events.json 비봇 GET 요청을 오늘 날짜 고유 해시 집합(상한 5,000개)으로 중복 제거해 agentUniques 를 센다.
async function recordAgentUnique(env, waitUntil, ua, ip) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  let hash = '';
  try {
    hash = await hashAgentIp(env, ip, date);
  } catch (e) {
    return false;
  }
  if (!AGENT_HASH_RE.test(hash)) return false;
  const part = getPartial(date);
  if (!part.agentHashes) part.agentHashes = {};
  if (!part.agentHashes[hash] && agentHashCount(part.agentHashes) >= MAX_AGENT_HASHES) return false;
  part.agentHashes[hash] = 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// 참여 클릭: AI·검색 봇이 아닌 요청만 KST 오늘 날짜의 clicks를 +1, id가 있으면 clicked[id]도 +1.
// 쿠키·IP·개인정보는 저장하지 않는다. title은 길이 검증만 하고 저장하지 않는다.
function recordClick(env, waitUntil, ua, id) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  part.totals.clicks = (part.totals.clicks || 0) + 1;
  if (id) {
    if (!part.clicked) part.clicked = {};
    mergeClicked(part.clicked, { [id]: 1 }, MAX_PENDING_CLICKED_KEYS);
  }
  scheduleFlush(env, waitUntil);
  return true;
}

// 쿠팡 파트너스 4개 지표: AI·검색 봇이 아닌 요청만 KST 오늘 날짜의 partner[event]를 +1 한다.
// 기존 날짜 키·flush 버퍼를 그대로 쓰므로 추가 KV 쓰기는 없다.
function recordPartner(env, waitUntil, ua, eventName) {
  if (!env || !env.JUPJUP_STATS) return false;
  if (!PARTNER_EVENTS.includes(eventName)) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  if (!part.partner) part.partner = emptyPartner();
  part.partner[eventName] = (part.partner[eventName] || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// 앱 설치(PWA): click(설치 버튼 클릭)·installed(appinstalled 완료)를 AI·검색 봇이 아닌 요청만
// KST 오늘 날짜의 pwaClick·pwaInstalled에 +1 한다. 기존 날짜 키·flush 버퍼를 그대로 쓰므로
// 추가 KV 쓰기는 없고, clicks·partner·dau와 섞이지 않는 별도 카운터다. 쿠키·IP 저장 없음.
function recordPwa(env, waitUntil, ua, eventName) {
  if (!env || !env.JUPJUP_STATS) return false;
  if (!Object.prototype.hasOwnProperty.call(PWA_EVENTS, eventName)) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  const field = PWA_EVENTS[eventName];
  part[field] = (Number(part[field]) || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// 무료 알림 바텀시트 성과(2026-12-29) + 네이버 버드 팝업 성과(2027-01-03): alert_show(노출)·alert_kakao(카카오톡 클릭)·alert_tg(텔레그램 클릭)·bird_show(버드 팝업 노출)·bird_close(버드 팝업 닫기 버튼)·bird_go(버드 팝업 참여 클릭)를
// AI·검색 봇이 아닌 요청만 KST 오늘 날짜의 alertShow·alertKakao·alertTg·birdShow·birdClose·birdGo에 +1 한다. 기존 날짜 키·flush 버퍼를
// 그대로 쓰므로 추가 KV 쓰기는 없고, clicks·partner·pwa와 섞이지 않는 별도 카운터다. 쿠키·IP 저장 없음.
function recordAlert(env, waitUntil, ua, eventName) {
  if (!env || !env.JUPJUP_STATS) return false;
  if (!Object.prototype.hasOwnProperty.call(ALERT_EVENTS, eventName)) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  const field = ALERT_EVENTS[eventName];
  part[field] = (Number(part[field]) || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// 24) 광고·협업 / Peanut Studio 클릭(2027-01-02): header(메인 상단 필)·about(/about/ 소개 카드)·footer(푸터 링크)를
// AI·검색 봇이 아닌 요청만 KST 오늘 날짜의 studioClick[src]에 +1 한다. 기존 날짜 키·flush 버퍼를 그대로 쓰므로
// 추가 KV 쓰기는 없고, clicks·partner·pwa·alert 와 섞이지 않는 별도 카운터다. 쿠키·IP 저장 없음.
function recordStudioClick(env, waitUntil, ua, src) {
  if (!env || !env.JUPJUP_STATS) return false;
  if (STUDIO_CLICK_SRCS.indexOf(src) < 0) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  if (!part.studioClick || typeof part.studioClick !== 'object') part.studioClick = emptyStudioClick();
  part.studioClick[src] = (Number(part.studioClick[src]) || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// 자동응모 명령어 복사(AI 비서 프롬프트 복사): AI·검색 봇이 아닌 요청만 KST 오늘 날짜의
// aiPromptCopy를 +1 한다. 기존 날짜 키·flush 버퍼를 그대로 쓰므로 추가 KV 쓰기는 없고,
// clicks·partner·dau와 섞이지 않는 별도 카운터다. 쿠키·IP 저장 없음.
function recordAiPromptCopy(env, waitUntil, ua) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  part.aiPromptCopy = (Number(part.aiPromptCopy) || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// 체류시간: AI·검색 봇이 아닌 요청만 KST 오늘 날짜의 dwell.sumSec·dwell.count를 누적한다.
// ch가 허용 채널(DWELL_CH_KEYS)이면 dwellBy[ch]에도 합산한다(ch 없는 구버전 요청은 dwell만).
// 기존 날짜 키·flush 버퍼를 그대로 쓰므로 추가 KV 쓰기는 없다. 쿠키·IP 저장 없음.
function recordDwell(env, waitUntil, ua, sec, ch) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  if (!part.dwell) part.dwell = emptyDwell();
  part.dwell.sumSec = (Number(part.dwell.sumSec) || 0) + sec;
  part.dwell.count = (Number(part.dwell.count) || 0) + 1;
  const ck = String(ch || '').trim().toLowerCase();
  if (DWELL_CH_KEYS.indexOf(ck) >= 0) {
    if (!part.dwellBy || typeof part.dwellBy !== 'object') part.dwellBy = {};
    const cur = normalizeDwell(part.dwellBy[ck]);
    cur.sumSec += sec;
    cur.count += 1;
    part.dwellBy[ck] = cur;
  }
  scheduleFlush(env, waitUntil);
  return true;
}

// AI 인용 유입(?ref=ai|llms|skill 또는 AI 서비스 Referer): AI·검색 봇이 아닌 요청만 KST 오늘 날짜의
// refAi(합계)와 refAiBy[source](출처별, 허용 키만)를 +1 한다.
// 기존 날짜 키·flush 버퍼를 그대로 쓰므로 추가 KV 쓰기는 없고, 쿠키·IP 저장 없음.
function recordRefAiVisit(env, waitUntil, ua, source) {
  if (!env || !env.JUPJUP_STATS) return false;
  if (REF_AI_BY_KEYS.indexOf(source) < 0) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  part.refAi = (Number(part.refAi) || 0) + 1;
  if (!part.refAiBy) part.refAiBy = {};
  part.refAiBy[source] = (Number(part.refAiBy[source]) || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// /food/ 하단 CTA 전환(foodCta): 메인(/)으로 오는 ?ref=food 사람 요청만 KST 오늘 날짜의 foodCta를 +1 한다.
// refAi와 섞이지 않는 별도 카운터이며 쿠키·IP 저장 없음.
function recordFoodCta(env, waitUntil, ua) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  part.foodCta = (Number(part.foodCta) || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// /issue/ 하단 CTA 전환(issueCta): 메인(/)으로 오는 ?ref=issue 사람 요청만 KST 오늘 날짜의 issueCta를 +1 한다.
// refAi·foodCta와 섞이지 않는 별도 카운터이며 쿠키·IP 저장 없음.
function recordIssueCta(env, waitUntil, ua) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  part.issueCta = (Number(part.issueCta) || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// /trend/ 하단 CTA 전환(trendCta): 메인(/)으로 오는 ?ref=trend 사람 요청만 KST 오늘 날짜의 trendCta를 +1 한다.
// refAi·foodCta·issueCta와 섞이지 않는 별도 카운터이며 쿠키·IP 저장 없음.
function recordTrendCta(env, waitUntil, ua) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  part.trendCta = (Number(part.trendCta) || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// /cafe/ 하단 CTA 전환(cafeCta): 메인(/)으로 오는 ?ref=cafe 사람 요청만 KST 오늘 날짜의 cafeCta를 +1 한다.
// refAi·foodCta·issueCta·trendCta와 섞이지 않는 별도 카운터이며 쿠키·IP 저장 없음.
function recordCafeCta(env, waitUntil, ua) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  part.cafeCta = (Number(part.cafeCta) || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
}

// AI 인용 유입 집계 대상: 사람이 보는 HTML 페이지 요청만 (API·/report·에셋·비HTML 파일 제외).
function isHtmlVisitPath(pathname) {
  if (!pathname) return false;
  if (pathname.startsWith('/api/') || pathname === '/report' || pathname.startsWith('/report/')) return false;
  if (pathname === GOOGLE_VERIFY_PATH || pathname.startsWith('/assets/')) return false;
  const last = pathname.split('/').pop() || '';
  if (!last) return true; // / , /hot/ , /calendar/ 같은 디렉터리 인덱스
  if (last.includes('.')) return last.toLowerCase().endsWith('.html');
  return true; // pretty URL (/coffee, /e/ev-1)
}

// Google Search Console 소유권 확인 파일 — Cloudflare Pages의 Pretty URLs가 .html → 확장자 없는 주소로 308을 보내므로
// 확인용 .html 주소 자체에서 200으로 답한다.
const GOOGLE_VERIFY_PATH = '/google134ccbf11ce851ce.html';
const GOOGLE_VERIFY_BODY = 'google-site-verification: google134ccbf11ce851ce.html';

const JSON_HEADERS = {
  'content-type': 'application/json; charset=utf-8',
  'cache-control': 'no-store, max-age=0',
  'access-control-allow-origin': '*',
  'x-robots-tag': 'noindex, nofollow',
};

function jsonResponse(body, status) {
  return new Response(JSON.stringify(body, null, 2), { status: status || 200, headers: JSON_HEADERS });
}

async function handleStats(request, env, url) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }

  let days = parseInt(url.searchParams.get('days') || '7', 10);
  if (!Number.isFinite(days) || days < 1) days = 7;
  if (days > 30) days = 30;

  const today = kstDate(Date.now());
  // KV list는 무료 티어가 하루 1,000회뿐이라 쓰지 않고, 오늘(KST) 포함 최근 days일의 날짜 키를
  // 그대로 만들어 병렬 get(무료 티어 하루 100,000회)으로 직접 읽는다. (kv.list 호출 0회)
  const todayUtcMs = Date.parse(today + 'T00:00:00Z');
  const dayKeys = [];
  for (let i = days - 1; i >= 0; i--) {
    dayKeys.push(KV_DAY_PREFIX + new Date(todayUtcMs - i * 24 * 60 * 60 * 1000).toISOString().slice(0, 10));
  }
  const botKeys = dayKeys.map((key) => KV_BOT_PREFIX + key.slice(KV_DAY_PREFIX.length));
  const [raws, botRaws] = await Promise.all([
    Promise.all(dayKeys.map((key) => kv.get(key, 'json').catch(() => null))),
    Promise.all(botKeys.map((key) => kv.get(key, 'json').catch(() => null))),
  ]);

  const dayRecords = [];
  for (let i = 0; i < dayKeys.length; i++) {
    const raw = raws[i];
    const botRaw = botRaws[i];
    if (!raw && !botRaw) continue;
    dayRecords.push(combineDay(raw, botRaw));
  }
  if (!dayRecords.some((d) => d.date === today)) {
    dayRecords.push(normalizeDay({ date: today }));
  }
  dayRecords.sort((a, b) => String(a.date).localeCompare(String(b.date)));

  const totals = { ai: 0, search: 0, general: 0, all: 0, dau: 0, clicks: 0, estimatedDirectFeed: 0, partner: emptyPartner(), dwell: emptyDwell(), dwellBy: emptyDwellBy(), aiPromptCopy: 0, refAi: 0, refAiBy: emptyRefAiBy(), foodViews: 0, foodCta: 0, issueViews: 0, issueCta: 0, trendViews: 0, trendCta: 0, cafeViews: 0, cafeCta: 0, hotViews: 0, detailViews: 0, pwaClick: 0, pwaInstalled: 0, shareClick: 0, alertShow: 0, alertKakao: 0, alertTg: 0, birdShow: 0, birdClose: 0, birdGo: 0, studioClick: emptyStudioClick(), refBy: emptyRefBy(), refHostBy: {}, dauBy: emptyDauBy(), pvBy: emptyPvBy(), split: emptySplit(), cloudFeed: 0 };
  for (const d of dayRecords) {
    if (d.split) mergeSplit(totals.split, d.split);
    if (typeof d.cloudFeed === 'number') totals.cloudFeed += d.cloudFeed;
    totals.ai += d.totals.ai;
    totals.search += d.totals.search;
    totals.general += d.totals.general;
    totals.all += d.totals.all;
    totals.dau += d.totals.dau;
    totals.clicks += d.totals.clicks;
    totals.estimatedDirectFeed += d.estimatedDirectFeed;
    for (const k of PARTNER_EVENTS) totals.partner[k] += d.partner[k];
    totals.dwell.sumSec += d.dwell.sumSec;
    totals.dwell.count += d.dwell.count;
    mergeDwellBy(totals.dwellBy, d.dwellBy);
    totals.hotViews += d.hotViews;
    totals.detailViews += d.detailViews;
    totals.aiPromptCopy += d.aiPromptCopy;
    totals.refAi += d.refAi;
    for (const k of REF_AI_BY_KEYS) totals.refAiBy[k] += d.refAiBy[k] || 0;
    totals.foodViews += d.foodViews;
    totals.foodCta += d.foodCta;
    totals.issueViews += d.issueViews;
    totals.issueCta += d.issueCta;
    totals.trendViews += d.trendViews;
    totals.trendCta += d.trendCta;
    totals.cafeViews += d.cafeViews;
    totals.cafeCta += d.cafeCta;
    totals.pwaClick += d.pwaClick;
    totals.pwaInstalled += d.pwaInstalled;
    totals.shareClick += d.shareClick;
    totals.alertShow += d.alertShow;
    totals.alertKakao += d.alertKakao;
    totals.alertTg += d.alertTg;
    totals.birdShow += d.birdShow;
    totals.birdClose += d.birdClose;
    totals.birdGo += d.birdGo;
    mergeStudioClick(totals.studioClick, d.studioClick);
    for (const k of REF_BY_KEYS) totals.refBy[k] += d.refBy[k] || 0;
    mergeRefHostBy(totals.refHostBy, d.refHostBy);
    for (const k of DAU_CHANNEL_KEYS) totals.dauBy[k] += d.dauBy[k] || 0;
    mergePvBy(totals.pvBy, d.pvBy);
  }
  totals.avgDwellSec = avgDwellSec(totals.dwell);

  const full = {
    ok: true,
    site: 'https://peanutpick.com/',
    timezone: 'Asia/Seoul',
    generatedAt: new Date().toISOString(),
    today,
    range: { days },
    note: '피넛Pick Cloudflare Pages Functions 집계입니다. / , /events.json , /llms.txt 요청을 User-Agent로 AI 봇·검색 봇·일반 요청으로 나눠 날짜별(Asia/Seoul)로 셉니다. totals.dau는 /api/visit(브라우저당 KST 하루 1회, 쿠키·IP 저장 없음)로 센 사람 방문자 수이며, 봇 요청은 제외됩니다. 각 날짜 레코드의 dauBy와 totals.dauBy는 /api/visit의 ch 값으로 센 채널별(main·hot·food·issue·trend·cafe·quiz·deal·saju·lotto·detail·other) 브라우저당 KST 하루 1회 방문 수이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 pvBy와 totals.pvBy는 /api/visit의 pv=1 호출(진짜 브라우저 JS가 페이지 로드마다 1회 보내는 페이지뷰)을 채널별(main·hot·food·issue·trend·cafe·quiz·deal·saju·lotto·detail·other)로 나눈 합이며(AI·검색 봇 제외, 쿠키·IP 저장 없음) 인증된 요청에만 포함됩니다. 서버 HTML GET 기준 foodViews·issueViews·trendViews·cafeViews·hotViews·detailViews는 2026-12-27 크롤러 분리 배포 이후 갱신을 멈춘 과거 기록입니다. totals.clicks와 clicked는 /api/click(참여 버튼 클릭, 쿠키·IP 저장 없음, AI·검색 봇 제외)으로 센 사람 행동 지표입니다. totals.partner와 각 날짜 레코드의 partner(infeed_click·modal_show·modal_cta·modal_close)는 /api/partner로 받은 쿠팡 파트너스 행동을 같은 날짜 키에 함께 합산한 값입니다(추가 KV 쓰기 없음, AI·검색 봇 제외). estimatedDirectFeed는 화면 없이 /events.json만 호출한 건수 추정치( events.json 일반 요청 - 메인 일반 요청, 최소 0)입니다. 각 날짜 레코드의 dwell({sumSec, count})과 avgDwellSec(count>0일 때 sumSec/count 반올림 초, 아니면 null), totals의 dwell·avgDwellSec은 /api/dwell로 받은 익명 체류시간(페이지를 벗어날 때 1회, 1~1800초, AI·검색 봇 제외)을 같은 날짜 키에 함께 합산한 값입니다(추가 KV 쓰기 없음). 각 날짜 레코드의 dwellBy와 totals.dwellBy는 /api/dwell 본문의 ch 값으로 채널별(main·hot·food·issue·trend·cafe·quiz·deal·saju·lotto·detail·other)로 나눈 체류시간({sumSec, count})이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 hotViews와 detailViews, totals의 hotViews·detailViews는 /hot/ HTML 페이지 방문 수와 /e/* 상세 페이지 HTML 방문 수(사람 요청만, 쿠키·IP 저장 없음, AI·검색 봇 제외)를 같은 날짜 키에 함께 합산한 값이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 aiPromptCopy와 totals.aiPromptCopy는 /api/ai-prompt-copy로 받은 자동응모 명령어 복사 버튼 클릭 수(clicks·partner와 분리된 별도 카운터, AI·검색 봇 제외)를 같은 날짜 키에 함께 합산한 값입니다(추가 KV 쓰기 없음). 각 날짜 레코드의 refAi와 totals.refAi는 AI 답변의 ?ref=ai·?ref=llms·?ref=skill 인용 링크 또는 AI 서비스(ChatGPT·Perplexity·Claude·Gemini·Copilot·Pickle) Referer로 유입된 HTML 페이지 방문 수(사람 요청만, 쿠키·IP 저장 없음, AI·검색 봇 제외)를 같은 날짜 키에 함께 합산한 값입니다(추가 KV 쓰기 없음). 각 날짜 레코드의 refAiBy와 totals.refAiBy는 그 유입을 출처별(chatgpt·perplexity·claude·gemini·copilot·pickle·llms·skill·ai_unknown)로 나눈 객체이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 foodViews와 foodCta는 /food/ HTML 페이지 방문 수와 메인으로 오는 ?ref=food 요청 수(사람 요청만, 쿠키·IP 저장 없음, AI·검색 봇 제외)를 같은 날짜 키에 함께 합산한 값이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 issueViews와 issueCta는 /issue/ HTML 페이지 방문 수와 메인으로 오는 ?ref=issue 요청 수(사람 요청만, 쿠키·IP 저장 없음, AI·검색 봇 제외)를 같은 날짜 키에 함께 합산한 값이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 trendViews와 trendCta는 /trend/ HTML 페이지 방문 수와 메인으로 오는 ?ref=trend 요청 수(사람 요청만, 쿠키·IP 저장 없음, AI·검색 봇 제외)를 같은 날짜 키에 함께 합산한 값이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 cafeViews와 cafeCta는 /cafe/ HTML 페이지 방문 수와 메인으로 오는 ?ref=cafe 요청 수(사람 요청만, 쿠키·IP 저장 없음, AI·검색 봇 제외)를 같은 날짜 키에 함께 합산한 값이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 pwaClick과 pwaInstalled, totals의 pwaClick·pwaInstalled는 /api/pwa로 받은 앱 설치(PWA) 버튼 클릭 수와 appinstalled 설치 완료 수(같은 날짜 키에 함께 합산, 추가 KV 쓰기 없음, 쿠키·IP 저장 없음, AI·검색 봇 제외, 안드로이드·PC 기준)이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 shareClick과 totals.shareClick은 /api/pwa의 event=share로 받은 우측 상단 공유 버튼 클릭 수(같은 날짜 키에 함께 합산, 추가 KV 쓰기 없음, 쿠키·IP 저장 없음, AI·검색 봇 제외)이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 refBy와 totals.refBy는 /api/visit의 g=1 호출(진짜 브라우저가 localStorage로 KST 하루 1회 보내는 전체 방문)에서 브라우저가 보낸 Referer·utm_source·?ref 값을 채널별(threads·x·naver_blog·naver_search·google·daum·kakao·instagram·youtube·ai·direct·other)로 분류한 객체(같은 날짜 키에 함께 합산, 추가 KV 쓰기 없음, 쿠키·IP 저장 없음)이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 refHostBy와 totals의 refHostBy는 위 refBy가 other(모르는 외부 Referer 호스트)인 방문을 Referer 호스트 이름별(소문자·www. 제거, 형식 검증, 하루 최대 8개 이름 + 상한 초과·형식 불일치는 unknown)로 나눈 객체이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 agentUniques는 /events.json 비봇 GET 요청의 IP + KST 날짜를 단방향 SHA-256 앞 12 hex 로만 해시해 오늘 날짜 고유 해시 집합으로 중복 제거한 고유 출처 수(추정, 상한 5,000개, 원본 IP 미저장)이며 인증된 요청에만 포함됩니다. 기기 비율(deviceBy)은 2026-12-27 삭제되었습니다. 각 날짜 레코드의 hourBy(인증된 요청에만 포함)는 KST 00~23시 시간대별 집계({uv: 온 사람, seo: 검색 유입(google·naver_search·naver_blog), feed: AI 비서 호출(그 시간대 events.json 일반 요청 − 메인 일반 요청, 최소 0), bots: 검색·AI 봇})이며 같은 날짜 키에 함께 기록됩니다(새 KV 키·추가 KV 쓰기 없음, 배포 시점부터 쌓임, hourBy가 없는 기존 레코드는 빈 객체로 정규화). 집계는 요청 후 약 2초 동안 모았다가 사람 행동 키(stats:v1:day:YYYY-MM-DD)와 봇·경로·에이전트 키(stats:v1:bot:YYYY-MM-DD)에 각각 최소 10~15초 간격으로 KV에 기록되며, KV 전파 지연으로 조회에 최대 60초 정도 걸릴 수 있습니다. 각 날짜 레코드의 split({human, auto, internal})과 totals.split 은 /api/visit 전체 방문(g=1)을 차단 없이 Cloudflare request.cf(클라우드·호스팅 ASN·해외 국가) · Sec-Fetch-Site 헤더 없음 · HeadlessChrome/Linux X11·비브라우저 UA 로 사람(human)·자동화(auto)·내부 점검(internal)으로 나눈 추정치이며 인증된 요청에만 포함됩니다(배포 시점부터 쌓이고, split 필드가 없는 기존 레코드는 수집 전). 각 날짜 레코드의 cloudFeed 와 totals.cloudFeed 는 클라우드·호스팅 ASN 에서 온 /events.json 일반 요청 수이며 인증된 요청에만 포함됩니다(배포 시점부터 쌓이고, cloudFeed 필드가 없는 기존 레코드는 수집 전). 각 날짜 레코드의 alertShow·alertKakao·alertTg와 totals의 같은 필드는 /api/alert로 받은 무료 알림 바텀시트 노출(alert_show)·카카오톡 공지방 버튼 클릭(alert_kakao)·텔레그램 버튼 클릭(alert_tg) 수(같은 날짜 키에 함께 합산, 추가 KV 쓰기 없음, 쿠키·IP 저장 없음, AI·검색 봇 제외)이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 birdShow·birdClose·birdGo와 totals의 같은 필드는 /api/alert로 받은 네이버 버드 선착순 팝업(#ppBirdPopup) 노출(bird_show)·‘닫기’ 버튼 클릭(bird_close)·‘Npay 3,000원 받기’ 참여 클릭(bird_go) 수(같은 날짜 키에 함께 합산, 추가 KV 쓰기 없음, 쿠키·IP 저장 없음, AI·검색 봇 제외, 헤더 ‘무료 알림’으로 팝업을 정리한 경우는 닫기로 세지 않음)이며 인증된 요청에만 포함됩니다. 각 날짜 레코드의 studioClick({header, about, footer})과 totals.studioClick은 /api/studio-click으로 받은 광고·협업 / Peanut Studio 링크 클릭 수(메인 우측 상단 ‘광고·협업’ 필=header · /about/ 상단 Peanut Studio 소개 카드=about · 푸터 ‘광고·협업’ 링크=footer, 같은 날짜 키에 함께 합산, 추가 KV 쓰기 없음, 쿠키·IP 저장 없음, AI·검색 봇 제외)이며 인증된 요청에만 포함됩니다.',
    totals,
    todaySummary: stripInternalDay(dayRecords.find((d) => d.date === today) || normalizeDay({ date: today })),
    days: dayRecords.map(stripInternalDay),
  };

  // 인증된 /report 대시보드만 전체 통계를 받는다. 비인증 공개 요청에는 partner·clicked·paths·aiBotPaths·aiBots·searchBots를 싣지 않는다.
  const authed = await isStatsAuthenticated(request, env);
  return jsonResponse(authed ? full : toPublicStats(full));
}

// ── GET /api/hot — 익명 인기 TOP (최대 10개, id·rank만) ──
// 최근 HOT_RANK_DAYS(7)일 KST 날짜 키의 clicked 맵을 합산해 진행 중 이벤트만 골라 클릭 순 상위 10개의 id·rank를 돌려준다.
// 응답에는 클릭 수치·파트너 지표·경로 통계 등 어떤 집계값도 넣지 않는다.
let hotActiveCache = { at: 0, ids: null };

async function loadActiveEventIds(env, url) {
  const now = Date.now();
  if (hotActiveCache.ids && now - hotActiveCache.at < HOT_ACTIVE_TTL_MS) return hotActiveCache.ids;
  try {
    const target = new URL('/events.json', url.origin).toString();
    let res = null;
    if (env && env.ASSETS && typeof env.ASSETS.fetch === 'function') {
      res = await env.ASSETS.fetch(new Request(target, { method: 'GET' }));
    } else {
      res = await fetch(target, { headers: { accept: 'application/json' } });
    }
    if (!res || !res.ok) return null;
    const data = await res.json();
    const events = data && Array.isArray(data.events) ? data.events : [];
    const ids = new Set();
    for (const ev of events) {
      if (!ev || typeof ev !== 'object' || !ev.id || !ev.deadline) continue;
      const t = /^\d{2}:\d{2}$/.test(String(ev.deadline_time || '')) ? String(ev.deadline_time) : '23:59';
      const dl = Date.parse(String(ev.deadline) + 'T' + t + ':00+09:00');
      if (Number.isFinite(dl) && dl >= now) ids.add(String(ev.id).slice(0, MAX_CLICK_ID_LENGTH));
    }
    hotActiveCache = { at: now, ids };
    return ids;
  } catch (e) {
    return null;
  }
}

async function handleHot(env, url) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  const today = kstDate(Date.now());
  const todayUtcMs = Date.parse(today + 'T00:00:00Z');
  const dayKeys = [];
  for (let i = 0; i < HOT_RANK_DAYS; i++) {
    dayKeys.push(KV_DAY_PREFIX + new Date(todayUtcMs - i * 24 * 60 * 60 * 1000).toISOString().slice(0, 10));
  }
  const [raws, activeIds] = await Promise.all([
    Promise.all(dayKeys.map((key) => kv.get(key, 'json').catch(() => null))),
    loadActiveEventIds(env, url),
  ]);
  // 진행 중 이벤트 목록을 확인할 수 없으면 빈 목록을 돌려준다(페이지의 정적 폴백이 그대로 보임).
  if (!activeIds) return jsonResponse({ ok: true, items: [] }, 200);
  const agg = {};
  for (const raw of raws) {
    if (!raw) continue;
    const clicked = normalizeClicked(raw.clicked);
    for (const [id, n] of Object.entries(clicked)) {
      if (!activeIds.has(id)) continue;
      agg[id] = (agg[id] || 0) + (Number(n) || 0);
    }
  }
  const items = Object.keys(agg)
    .filter((id) => agg[id] > 0)
    .sort((a, b) => (agg[b] - agg[a]) || (a < b ? -1 : (a > b ? 1 : 0)))
    .slice(0, HOT_TOP_LIMIT)
    .map((id, i) => ({ id, rank: i + 1 }));
  return jsonResponse({ ok: true, items }, 200);
}

// POST(또는 GET) /api/visit — 진짜 브라우저의 전체 DAU·채널별 DAU·채널별 페이지뷰(pvBy)·유입 채널(refBy)을 센다.
//   본문 JSON { g: 1, ch: 'main', c: 1, pv: 1, ref: 'https://…', utm: '…', r: '…' } 또는 쿼리 ?g=1&ch=main&c=1&pv=1&ref=…&utm_source=…&r=…
//   - g=1 또는 (pv 없이) 채널 없이 미지정(기존 GET·POST 하위호환): totals.dau +1, refBy 분류
//   - ch 만 지정(pv 없음): dauBy[ch] +1만(전체 DAU는 다시 올리지 않는다)
//   - pv=1: 페이지뷰 pvBy[ch] +1. 이 형식에서는 c=1(또는 g=1)일 때만 dauBy[ch] +1(채널 DAU 중복 방지)
async function handleVisit(request, env, waitUntil, url) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  let body = {};
  if (request.method === 'POST') {
    let raw = '';
    try {
      raw = await request.text();
    } catch (e) {
      raw = '';
    }
    if (raw && raw.length <= MAX_VISIT_BODY_LENGTH) {
      try {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') body = parsed;
      } catch (e) {
        body = {};
      }
    }
  }
  const q = url && url.searchParams ? url.searchParams : new URLSearchParams();
  const firstStr = (...vals) => {
    for (const v of vals) {
      if (typeof v === 'string' && v.trim() !== '') return v;
      if (typeof v === 'number' && Number.isFinite(v)) return String(v);
      if (typeof v === 'boolean') return v ? '1' : '0';
    }
    return '';
  };
  const chRaw = cleanText(firstStr(q.get('ch'), body.ch), 24).toLowerCase();
  const channel = DAU_CHANNEL_KEYS.indexOf(chRaw) >= 0 ? chRaw : '';
  const gRaw = firstStr(q.get('g'), body.g);
  const pvRaw = firstStr(q.get('pv'), body.pv);
  const pvFlag = pvRaw === '1' || pvRaw === 'true';
  const cRaw = firstStr(q.get('c'), body.c);
  const channelDau = cRaw === '1' || cRaw === 'true';
  // g=1: 전체 DAU(+refBy) / g=0: 전체 DAU 안 셈 / g 미지정: pv 없는 기존 요청이고 ch 파라미터가 없을 때만 전체 DAU(하위호환).
  // pv=1 새 형식에서는 ch 로 전체 DAU 를 올리지 않는다. ch 파라미터가 있는데 허용 채널이 아니면 dauBy·pv 모두 other/미집계.
  const globalFlag = gRaw === '1' ? true : (gRaw === '0' ? false : (!pvFlag && chRaw === '' && !channel));
  const referer = cleanText(firstStr(body.ref, q.get('ref')), 300);
  const utmSource = cleanText(firstStr(body.utm, q.get('utm_source')), 40);
  const refValue = cleanText(firstStr(body.r, q.get('r')), 40);

  const ua = request.headers.get('user-agent') || '';
  // 22) 사람 vs 자동화 분리용 신호 — Cloudflare request.cf(국가·ASN)와 Sec-Fetch-Site 헤더, 자체 점검 표시.
  const cf = request.cf || null;
  const secFetchSite = (request.headers && request.headers.get('sec-fetch-site')) || '';
  const internalFlag = firstStr(q.get('internal'), body.internal) === '1' || String((request.headers && request.headers.get('x-peanut-internal')) || '') === '1';
  let counted = false;
  try {
    counted = recordVisit(env, waitUntil, ua, {
      global: globalFlag,
      channel,
      channelDau,
      pv: pvFlag,
      utmSource,
      refValue,
      referer,
      cf,
      secFetchSite,
      internalFlag,
    });
  } catch (e) {
    counted = false;
  }
  return jsonResponse({ ok: true, counted, global: globalFlag, channel, pv: pvFlag, date: kstDate(Date.now()) }, 200);
}

async function handleClick(request, env, waitUntil, url) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  let id = '';
  let title = '';
  if (request.method === 'POST') {
    let raw = '';
    try {
      raw = await request.text();
    } catch (e) {
      raw = '';
    }
    if (raw && raw.length <= 2048) {
      try {
        const body = JSON.parse(raw);
        if (body && typeof body === 'object') {
          id = cleanText(body.id, MAX_CLICK_ID_LENGTH);
          title = cleanText(body.title, MAX_CLICK_TITLE_LENGTH);
        }
      } catch (e) {
        // 잘못된 JSON 본문은 id 없이 클릭 1회로만 센다.
      }
    }
  } else {
    id = cleanText(url.searchParams.get('id') || '', MAX_CLICK_ID_LENGTH);
    title = cleanText(url.searchParams.get('title') || '', MAX_CLICK_TITLE_LENGTH);
  }
  const ua = request.headers.get('user-agent') || '';
  let counted = false;
  try {
    counted = recordClick(env, waitUntil, ua, id);
  } catch (e) {
    counted = false;
  }
  // title은 길이 제한 검증만 하고 저장하지 않는다(응답에도 싣지 않음).
  void title;
  return jsonResponse({ ok: true, counted, date: kstDate(Date.now()) }, 200);
}

// POST /api/partner — 본문 {"event":"infeed_click|modal_show|modal_cta|modal_close"}
// 화이트리스트 외 값·잘못된 본문은 400. AI·검색 봇 UA는 counted:false(집계 제외).
async function handlePartner(request, env, waitUntil) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  let raw = '';
  try {
    raw = await request.text();
  } catch (e) {
    raw = '';
  }
  if (!raw || raw.length > MAX_PARTNER_BODY_LENGTH) {
    return jsonResponse({ ok: false, error: 'Invalid body. Expected {"event":"' + PARTNER_EVENTS.join('|') + '"}' }, 400);
  }
  let eventName = '';
  try {
    const body = JSON.parse(raw);
    if (body && typeof body === 'object' && typeof body.event === 'string') eventName = body.event.trim();
  } catch (e) {
    return jsonResponse({ ok: false, error: 'Invalid JSON body.' }, 400);
  }
  if (!PARTNER_EVENTS.includes(eventName)) {
    return jsonResponse({ ok: false, error: 'Unknown partner event. Allowed: ' + PARTNER_EVENTS.join(', ') }, 400);
  }
  const ua = request.headers.get('user-agent') || '';
  let counted = false;
  try {
    counted = recordPartner(env, waitUntil, ua, eventName);
  } catch (e) {
    counted = false;
  }
  return jsonResponse({ ok: true, counted, event: eventName, date: kstDate(Date.now()) }, 200);
}

// POST /api/pwa — 본문 {"event":"click|installed|share"}
// click = '앱 설치' 버튼 클릭(pwaClick) · installed = appinstalled 이벤트(pwaInstalled, 안드로이드·PC 기준) · share = '공유' 버튼 클릭(shareClick).
// 화이트리스트 외 값·잘못된 본문은 400. AI·검색 봇 UA는 counted:false(집계 제외). 쿠키·IP 저장 없음.
async function handlePwa(request, env, waitUntil) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  let raw = '';
  try {
    raw = await request.text();
  } catch (e) {
    raw = '';
  }
  if (!raw || raw.length > MAX_PWA_BODY_LENGTH) {
    return jsonResponse({ ok: false, error: 'Invalid body. Expected {"event":"' + Object.keys(PWA_EVENTS).join('|') + '"}' }, 400);
  }
  let eventName = '';
  try {
    const body = JSON.parse(raw);
    if (body && typeof body === 'object' && typeof body.event === 'string') eventName = body.event.trim();
  } catch (e) {
    return jsonResponse({ ok: false, error: 'Invalid JSON body.' }, 400);
  }
  if (!Object.prototype.hasOwnProperty.call(PWA_EVENTS, eventName)) {
    return jsonResponse({ ok: false, error: 'Unknown pwa event. Allowed: ' + Object.keys(PWA_EVENTS).join(', ') }, 400);
  }
  const ua = request.headers.get('user-agent') || '';
  let counted = false;
  try {
    counted = recordPwa(env, waitUntil, ua, eventName);
  } catch (e) {
    counted = false;
  }
  return jsonResponse({ ok: true, counted, event: eventName, date: kstDate(Date.now()) }, 200);
}

// POST /api/alert — 본문 {"event":"alert_show"|"alert_kakao"|"alert_tg"|"bird_show"|"bird_close"|"bird_go"} 무료 알림 바텀시트·네이버 버드 팝업 성과 익명 집계.
// 화이트리스트 밖 이벤트·잘못된 본문은 400. AI·검색 봇 UA는 counted:false(집계 제외). 쿠키·IP 저장 없음.
async function handleAlert(request, env, waitUntil) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  let raw = '';
  try {
    raw = await request.text();
  } catch (e) {
    raw = '';
  }
  if (!raw || raw.length > MAX_ALERT_BODY_LENGTH) {
    return jsonResponse({ ok: false, error: 'Invalid body. Expected {"event":"' + Object.keys(ALERT_EVENTS).join('|') + '"}' }, 400);
  }
  let eventName = '';
  try {
    const body = JSON.parse(raw);
    if (body && typeof body === 'object' && typeof body.event === 'string') eventName = body.event.trim();
  } catch (e) {
    return jsonResponse({ ok: false, error: 'Invalid JSON body.' }, 400);
  }
  if (!Object.prototype.hasOwnProperty.call(ALERT_EVENTS, eventName)) {
    return jsonResponse({ ok: false, error: 'Unknown alert event. Allowed: ' + Object.keys(ALERT_EVENTS).join(', ') }, 400);
  }
  const ua = request.headers.get('user-agent') || '';
  let counted = false;
  try {
    counted = recordAlert(env, waitUntil, ua, eventName);
  } catch (e) {
    counted = false;
  }
  return jsonResponse({ ok: true, counted, event: eventName, date: kstDate(Date.now()) }, 200);
}

// POST /api/studio-click — 본문 {"src":"header"|"about"|"footer"} 광고·협업 / Peanut Studio 링크 클릭 익명 집계(2027-01-02).
// 화이트리스트 밖 src·잘못된 본문은 400. AI·검색 봇 UA는 counted:false(집계 제외). 쿠키·IP 저장 없음.
async function handleStudioClick(request, env, waitUntil) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  let raw = '';
  try {
    raw = await request.text();
  } catch (e) {
    raw = '';
  }
  if (!raw || raw.length > MAX_STUDIO_CLICK_BODY_LENGTH) {
    return jsonResponse({ ok: false, error: 'Invalid body. Expected {"src":"' + STUDIO_CLICK_SRCS.join('|') + '"}' }, 400);
  }
  let src = '';
  try {
    const body = JSON.parse(raw);
    if (body && typeof body === 'object' && typeof body.src === 'string') src = body.src.trim();
  } catch (e) {
    return jsonResponse({ ok: false, error: 'Invalid JSON body.' }, 400);
  }
  if (STUDIO_CLICK_SRCS.indexOf(src) < 0) {
    return jsonResponse({ ok: false, error: 'Unknown studio-click src. Allowed: ' + STUDIO_CLICK_SRCS.join(', ') }, 400);
  }
  const ua = request.headers.get('user-agent') || '';
  let counted = false;
  try {
    counted = recordStudioClick(env, waitUntil, ua, src);
  } catch (e) {
    counted = false;
  }
  return jsonResponse({ ok: true, counted, src, date: kstDate(Date.now()) }, 200);
}

// POST /api/ai-prompt-copy — 본문 없음(또는 아무 JSON). '자동응모 명령어 복사' 클릭을 aiPromptCopy에 +1.
// AI·검색 봇 UA는 counted:false(집계 제외), 쿠키·IP 저장 없음.
async function handleAiPromptCopy(request, env, waitUntil) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  const ua = request.headers.get('user-agent') || '';
  let counted = false;
  try {
    counted = recordAiPromptCopy(env, waitUntil, ua);
  } catch (e) {
    counted = false;
  }
  return jsonResponse({ ok: true, counted, date: kstDate(Date.now()) }, 200);
}

// POST /api/dwell — 본문 {"sec": number} (1 <= sec <= 1800, 30분 캡)
// 그 외 값·잘못된 본문은 400. AI·검색 봇 UA는 counted:false(집계 제외).
async function handleDwell(request, env, waitUntil) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  let raw = '';
  try {
    raw = await request.text();
  } catch (e) {
    raw = '';
  }
  if (!raw || raw.length > MAX_DWELL_BODY_LENGTH) {
    return jsonResponse({ ok: false, error: 'Invalid body. Expected {"sec": number} with ' + MIN_DWELL_SEC + ' <= sec <= ' + MAX_DWELL_SEC }, 400);
  }
  let sec = NaN;
  let ch = '';
  try {
    const body = JSON.parse(raw);
    if (body && typeof body === 'object' && typeof body.sec === 'number') sec = body.sec;
    if (body && typeof body === 'object' && typeof body.ch === 'string') ch = cleanText(body.ch, 24).toLowerCase();
  } catch (e) {
    return jsonResponse({ ok: false, error: 'Invalid JSON body.' }, 400);
  }
  if (!Number.isFinite(sec) || sec < MIN_DWELL_SEC || sec > MAX_DWELL_SEC) {
    return jsonResponse({ ok: false, error: 'Invalid sec. Expected a number between ' + MIN_DWELL_SEC + ' and ' + MAX_DWELL_SEC + '.' }, 400);
  }
  // ch는 허용 채널만 dwellBy에 합산한다(그 밖의 값·없음은 전체 dwell에만 합산 — 하위호환).
  const dwellCh = DWELL_CH_KEYS.indexOf(ch) >= 0 ? ch : '';
  const ua = request.headers.get('user-agent') || '';
  let counted = false;
  try {
    counted = recordDwell(env, waitUntil, ua, sec, dwellCh);
  } catch (e) {
    counted = false;
  }
  return jsonResponse({ ok: true, counted, ch: dwellCh, date: kstDate(Date.now()) }, 200);
}

// ── 20) 메인(/) SSR 첫 화면 숫자 보정 — 요청 시각 기준 ──
// index.html의 SSR 마커 값은 build_seo.py가 돌아간 시각의 '진행 중' 기준으로 굳어 있다(정기 빌드 07:00·17:00 등).
// 그 뒤 마감이 지난 이벤트가 있으면 첫 화면에 옛 숫자가 잠깐 보였다가, 브라우저가 events.json을 받은 뒤
// renderStats()가 현재 시각 기준으로 다시 세어 덮어쓴다 → 432→429 깜빡임(2026-12-27 원민호님 지적).
// 그래서 메인 HTML GET 응답을 그대로 내보내지 않고, 요청 시각 기준으로 다시 계산한 값으로 SSR 숫자·부제·탭 카운트를
// 치환하고, 마감된 이벤트의 SSR 카드는 목록에서 뺀다. index.html의 rebuild()/renderStats()/closed7Items()와 같은 규칙이다.
const LIVE_STATS_TTL_MS = 60 * 1000; // events.json 최소 필드 캐시(요청 시각 기준 마감 판정은 매 요청마다 새로 계산)
let liveStatsCache = { at: 0, list: null };

function parseWinnersCount(w) {
  if (!w) return 0;
  const m = String(w).replace(/,/g, '').match(/(\d+)/);
  return m ? parseInt(m[1], 10) : 0;
}

async function loadLiveEventFields(env, url) {
  const now = Date.now();
  if (liveStatsCache.list && now - liveStatsCache.at < LIVE_STATS_TTL_MS) return liveStatsCache.list;
  try {
    const target = new URL('/events.json', url.origin).toString();
    let res = null;
    if (env && env.ASSETS && typeof env.ASSETS.fetch === 'function') {
      res = await env.ASSETS.fetch(new Request(target, { method: 'GET' }));
    } else {
      res = await fetch(target, { headers: { accept: 'application/json' } });
    }
    if (!res || !res.ok) return liveStatsCache.list;
    const data = await res.json();
    const events = data && Array.isArray(data.events) ? data.events : [];
    const list = [];
    for (const ev of events) {
      if (!ev || typeof ev !== 'object' || !ev.id || !ev.deadline) continue;
      const dateStr = String(ev.deadline).trim();
      const rawTime = String(ev.deadline_time || '').trim();
      const timeStr = /^\d{2}:\d{2}$/.test(rawTime) ? rawTime : '23:59';
      const day0 = Date.parse(dateStr + 'T00:00:00+09:00');
      if (!Number.isFinite(day0)) continue;
      // index.html parseDeadline()와 같은 규칙: '24:00'은 다음 날 00:00으로 해석한다.
      const dl = timeStr === '24:00' ? day0 + 86400000 : Date.parse(dateStr + 'T' + timeStr + ':00+09:00');
      if (!Number.isFinite(dl)) continue;
      list.push({
        id: String(ev.id),
        dl,
        day0,
        how: String(ev.how || '').trim(),
        win: parseWinnersCount(ev.winners),
      });
    }
    liveStatsCache = { at: now, list };
    return list;
  } catch (e) {
    return liveStatsCache.list;
  }
}

function computeLiveStats(list, now) {
  const dayStart = Date.parse(kstDate(now) + 'T00:00:00+09:00');
  const weekMs = 7 * 86400000;
  let active = 0, today = 0, soon = 0, highwin = 0, nologin = 0, sns = 0, closed7 = 0;
  for (const ev of list) {
    if (ev.dl >= now) {
      active++;
      const days = Math.round((ev.day0 - dayStart) / 86400000);
      if (days <= 0) today++;
      if (days <= 3) soon++;
      if (ev.win >= 50) highwin++;
      if (ev.how === '무로그인') nologin++;
      else if (ev.how === 'SNS') sns++;
    } else if (now - ev.dl <= weekMs) {
      closed7++;
    }
  }
  return { active, today, soon, highwin, nologin, sns, closed7 };
}

function decodeSsrAttr(s) {
  return String(s)
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&');
}

function replaceSsrMarker(html, name, value) {
  const re = new RegExp('(<!-- ' + name + '_START -->)[\\s\\S]*?(<!-- ' + name + '_END -->)');
  return html.replace(re, (m, a, b) => a + value + b);
}

function refreshIndexLiveStats(html, list, now) {
  const stats = computeLiveStats(list, now);
  const byId = new Map();
  for (const ev of list) byId.set(ev.id, ev);
  let out = html;
  out = replaceSsrMarker(out, 'SSR_STAT_OPEN', String(stats.active));
  out = replaceSsrMarker(out, 'SSR_STAT_SUB', '오늘 마감 ' + stats.today + '건 · 3일 내 마감 ' + stats.soon + '건');
  out = replaceSsrMarker(out, 'SSR_CNT_ALL', String(stats.active));
  out = replaceSsrMarker(out, 'SSR_CNT_NOLOGIN', String(stats.nologin));
  out = replaceSsrMarker(out, 'SSR_CNT_SNS', String(stats.sns));
  out = replaceSsrMarker(out, 'SSR_CNT_SOON', String(stats.soon));
  out = replaceSsrMarker(out, 'SSR_CNT_HIGHWIN', String(stats.highwin));
  out = replaceSsrMarker(out, 'SSR_CNT_CLOSED7', String(stats.closed7));
  // SSR_EVENTS 목록에서 마감된 카드 제거(남은 카드의 순서는 build_seo.py의 main_list_order와 같아 그대로 둔다).
  out = out.replace(/(<!-- SSR_EVENTS_START -->)([\s\S]*?)(<!-- SSR_EVENTS_END -->)/, (m, a, inner, b) => {
    const filtered = inner.replace(/<article class="card" data-id="([^"]*)" data-deadline="[^"]*">[\s\S]*?<\/article>/g, (card, rawId) => {
      const ev = byId.get(decodeSsrAttr(rawId));
      if (!ev || ev.dl < now) return '';
      return card;
    });
    return a + filtered + b;
  });
  return out;
}

// 2026-12-30: 삭제된 이벤트 4건(세종시 공영자전거 어울링 조사·ev-2413·ev-2492·ev-1455).
// Cloudflare Pages의 자산 보존 캐시(데이터센터별 7일)가 배포에서 지운 파일을 계속 200으로 내려줘
// zone Purge(by URL·Everything)로는 지워지지 않는다. Functions에서 먼저 404로 응답해 크롤러·방문자에게
// 삭제를 바로 알린다(자산 보존이 만료된 뒤에도 같은 404 결과).
const GONE_EVENT_PATH_RE = /^\/e\/(?:sejong-eoulling-2026|ev-2413|ev-2492|ev-1455)\/?$/;

export async function onRequest(context) {
  const { request, env, waitUntil, next } = context;

  let url;
  try {
    url = new URL(request.url);
  } catch (e) {
    return next();
  }
  const pathname = url.pathname;

  // 커스텀 도메인(peanutpick.com)으로 301 영구 이전 — 기존 todayjupjup.com·pages.dev·www 주소를
  // 정식 주소로 모은다. GET·HEAD 문서 요청만 보낸다.
  // 예외 1) /api/* — 모든 호스트에서 리다이렉트하지 않는다(기존 API 호환 유지).
  // 예외 2) AI·기계용 엔드포인트(/events.json, /SKILL.md, /llms.txt, /llms-full.txt, /rss.xml) —
  //   구 도메인(todayjupjup.com·www·pages.dev)에서는 301을 안 따라가는 스크립트 유실을 막기 위해
  //   200 OK로 직접 응답한다.
  const host = (url.hostname || '').toLowerCase();
  const isLegacyHost = host === 'todayjupjup.pages.dev' || host === 'todayjupjup.com' || host === 'www.todayjupjup.com';
  const isMachinePath = pathname.startsWith('/api/') ||
    (isLegacyHost && (
      pathname === '/events.json' ||
      pathname === '/SKILL.md' ||
      pathname === '/llms.txt' ||
      pathname === '/llms-full.txt' ||
      pathname === '/rss.xml'
    ));
  if ((isLegacyHost || host === 'www.peanutpick.com') &&
      !isMachinePath &&
      (request.method === 'GET' || request.method === 'HEAD')) {
    return new Response(null, {
      status: 301,
      headers: {
        location: `https://peanutpick.com${pathname}${url.search}`,
        'cache-control': 'public, max-age=3600',
      },
    });
  }

  // 삭제된 이벤트 4건 — Pages 자산 보존 캐시(7일)를 우회해 즉시 404로 응답
  if (GONE_EVENT_PATH_RE.test(pathname)) {
    const headers = {
      'content-type': 'text/html; charset=utf-8',
      'cache-control': 'no-store',
      'x-robots-tag': 'noindex',
    };
    try {
      const res404 = await env.ASSETS.fetch(new Request(new URL('/404.html', url.origin).toString(), { method: 'GET' }));
      if (res404 && res404.status === 200) {
        return new Response(await res404.text(), { status: 404, headers });
      }
    } catch (e) {
      // 404.html 자산을 못 읽으면 아래 간결한 본문으로 응답
    }
    return new Response('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="robots" content="noindex"><title>404 — 삭제된 이벤트 | 피넛Pick</title></head><body><h1>404</h1><p>삭제된 이벤트입니다. <a href="/">피넛Pick 홈으로 가기</a></p></body></html>', { status: 404, headers });
  }

  if (pathname === '/api/stats' || pathname === '/api/stats/') {
    return handleStats(request, env, url);
  }

  if (pathname === '/api/hot' || pathname === '/api/hot/') {
    if (request.method === 'GET' || request.method === 'HEAD') {
      return handleHot(env, url);
    }
    return jsonResponse({ ok: false, error: 'Method Not Allowed' }, 405);
  }

  if (pathname === '/api/visit' || pathname === '/api/visit/') {
    if (request.method === 'POST' || request.method === 'GET') {
      return handleVisit(request, env, waitUntil, url);
    }
    return jsonResponse({ ok: false, error: 'Method Not Allowed' }, 405);
  }

  if (pathname === '/api/click' || pathname === '/api/click/') {
    if (request.method === 'POST' || request.method === 'GET') {
      return handleClick(request, env, waitUntil, url);
    }
    return jsonResponse({ ok: false, error: 'Method Not Allowed' }, 405);
  }

  if (pathname === '/api/partner' || pathname === '/api/partner/') {
    if (request.method === 'POST') {
      return handlePartner(request, env, waitUntil);
    }
    return jsonResponse({ ok: false, error: 'Method Not Allowed' }, 405);
  }

  if (pathname === '/api/dwell' || pathname === '/api/dwell/') {
    if (request.method === 'POST') {
      return handleDwell(request, env, waitUntil);
    }
    return jsonResponse({ ok: false, error: 'Method Not Allowed' }, 405);
  }

  if (pathname === '/api/ai-prompt-copy' || pathname === '/api/ai-prompt-copy/') {
    if (request.method === 'POST') {
      return handleAiPromptCopy(request, env, waitUntil);
    }
    return jsonResponse({ ok: false, error: 'Method Not Allowed' }, 405);
  }

  if (pathname === '/api/pwa' || pathname === '/api/pwa/') {
    if (request.method === 'POST') {
      return handlePwa(request, env, waitUntil);
    }
    return jsonResponse({ ok: false, error: 'Method Not Allowed' }, 405);
  }

  if (pathname === '/api/alert' || pathname === '/api/alert/') {
    if (request.method === 'POST') {
      return handleAlert(request, env, waitUntil);
    }
    return jsonResponse({ ok: false, error: 'Method Not Allowed' }, 405);
  }

  if (pathname === '/api/studio-click' || pathname === '/api/studio-click/') {
    if (request.method === 'POST') {
      return handleStudioClick(request, env, waitUntil);
    }
    return jsonResponse({ ok: false, error: 'Method Not Allowed' }, 405);
  }

  if (pathname === GOOGLE_VERIFY_PATH && (request.method === 'GET' || request.method === 'HEAD')) {
    return new Response(GOOGLE_VERIFY_BODY, {
      status: 200,
      headers: {
        'content-type': 'text/html; charset=utf-8',
        'cache-control': 'public, max-age=0, must-revalidate',
      },
    });
  }

  const tracked = TRACKED_PATHS.get(pathname);
  if ((request.method === 'GET' || request.method === 'HEAD')) {
    const reqUa = request.headers.get('user-agent') || '';
    // [2026-12-31] 공식 검색·AI 봇(kind === 'ai' || 'search')만 추가 경로도 집계.
    // 일반(비봇) 요청은 기존 TRACKED_PATHS 4개 경로에서만 센다(general·estimatedDirectFeed 불변).
    const bucket = trackedBucketFor(pathname, reqUa);
    if (bucket) {
      try {
        recordRequest(env, waitUntil, bucket, reqUa, request.cf || null);
      } catch (e) {
        // 집계 오류가 페이지 응답을 막지 않게 한다.
      }
    }
  }

  // 에이전트 고유 출처(agentUniques) — /events.json 비봇 GET 요청만 IP+날짜 해시(앞 12 hex)로 중복 제거해 센다.
  if (tracked === '/events.json' && (request.method === 'GET' || request.method === 'HEAD')) {
    try {
      await recordAgentUnique(env, waitUntil, request.headers.get('user-agent') || '', request.headers.get('cf-connecting-ip') || '');
    } catch (e) {
      // 집계 오류가 페이지 응답을 막지 않게 한다.
    }
  }

  // AI 인용 유입 — HTML 페이지 GET·HEAD 요청만 refAi(합계)·refAiBy[출처]를 +1.
  // 조건: ?ref=ai|llms|skill 또는 Referer 가 알려진 AI 서비스 도메인/‘pickle’ 포함(사람 UA만).
  if ((request.method === 'GET' || request.method === 'HEAD') && isHtmlVisitPath(pathname)) {
    try {
      const source = classifyRefAiSource(url.searchParams.get('ref'), request.headers.get('referer') || '');
      if (source) {
        recordRefAiVisit(env, waitUntil, request.headers.get('user-agent') || '', source);
      }
    } catch (e) {
      // 집계 오류가 페이지 응답을 막지 않게 한다.
    }
  }

  // /food/ 하단 CTA 전환(foodCta) — 메인(/)으로 오는 ?ref=food 사람 요청만 +1 (refAi와 별도 카운터).
  if ((request.method === 'GET' || request.method === 'HEAD') && tracked === '/' &&
      String(url.searchParams.get('ref') || '').trim().toLowerCase() === 'food') {
    try {
      recordFoodCta(env, waitUntil, request.headers.get('user-agent') || '');
    } catch (e) {
      // 집계 오류가 페이지 응답을 막지 않게 한다.
    }
  }

  // /issue/ 하단 CTA 전환(issueCta) — 메인(/)으로 오는 ?ref=issue 사람 요청만 +1 (refAi와 별도 카운터).
  if ((request.method === 'GET' || request.method === 'HEAD') && tracked === '/' &&
      String(url.searchParams.get('ref') || '').trim().toLowerCase() === 'issue') {
    try {
      recordIssueCta(env, waitUntil, request.headers.get('user-agent') || '');
    } catch (e) {
      // 집계 오류가 페이지 응답을 막지 않게 한다.
    }
  }

  // /trend/ 하단 CTA 전환(trendCta) — 메인(/)으로 오는 ?ref=trend 사람 요청만 +1 (refAi와 별도 카운터).
  if ((request.method === 'GET' || request.method === 'HEAD') && tracked === '/' &&
      String(url.searchParams.get('ref') || '').trim().toLowerCase() === 'trend') {
    try {
      recordTrendCta(env, waitUntil, request.headers.get('user-agent') || '');
    } catch (e) {
      // 집계 오류가 페이지 응답을 막지 않게 한다.
    }
  }

  // /cafe/ 하단 CTA 전환(cafeCta) — 메인(/)으로 오는 ?ref=cafe 사람 요청만 +1 (refAi와 별도 카운터).
  if ((request.method === 'GET' || request.method === 'HEAD') && tracked === '/' &&
      String(url.searchParams.get('ref') || '').trim().toLowerCase() === 'cafe') {
    try {
      recordCafeCta(env, waitUntil, request.headers.get('user-agent') || '');
    } catch (e) {
      // 집계 오류가 페이지 응답을 막지 않게 한다.
    }
  }

  // 메인(/) HTML 첫 화면 숫자 보정(20) — 응답 본문을 읽기 전에 clone을 떠서, 실패하면 원본 응답을 그대로 돌려준다.
  const response = await next();
  if ((pathname === '/' || pathname === '/index.html') && request.method === 'GET' && response && response.status === 200) {
    try {
      const ct = (response.headers.get('content-type') || '').toLowerCase();
      if (ct.includes('text/html')) {
        const list = await loadLiveEventFields(env, url);
        if (list && list.length) {
          const html = await response.clone().text();
          const fixed = refreshIndexLiveStats(html, list, Date.now());
          if (fixed !== html) {
            const headers = new Headers(response.headers);
            headers.delete('content-length');
            headers.delete('content-encoding');
            headers.delete('etag');
            headers.delete('last-modified');
            return new Response(fixed, { status: response.status, statusText: response.statusText, headers });
          }
        }
      }
    } catch (e) {
      // 보정 실패는 페이지를 막지 않는다 — 원본 응답을 그대로 돌려준다.
    }
  }
  return response;
}
