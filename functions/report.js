// 피넛pick — 비공개 성장 리포트 (/report) — Cloudflare Pages Functions
//
// 공개 저장소에 비밀번호 원문을 두지 않는다.
// Cloudflare Pages 프로젝트 환경변수(Encrypted Secret) REPORT_KEY 값과
// POST 본문의 비밀번호를 상수 시간 비교해서 일치하면 HttpOnly 서명 쿠키를 30일 발급한다.
//
// - GET  /report              : 쿠키가 유효하면 대시보드 HTML, 아니면 비밀번호 입력 폼만.
//   (인증된 GET /report 응답에 jupjup_stats_auth 쿠키가 없거나 만료됐으면 자동으로 새로 발급한다.)
// - POST /report              : 비밀번호(key) 검증 → 성공 시 서명 쿠키 발급 후 303 → /report.
// - GET  /report?logout=1     : 쿠키 삭제 후 303 → /report (jupjup_stats_auth 쿠키도 함께 삭제).
// - 로그인 성공 시 기존 jupjup_report_auth 쿠키(Path=/report)는 그대로 발급하고, 같은 서명 토큰을
//   Path=/api/stats 인 jupjup_stats_auth 쿠키로도 함께 발급한다. _middleware.js는 이 쿠키(또는 x-report-key 헤더)를
//   REPORT_KEY로 검증해 인증된 /api/stats 요청에만 전체 통계(partner·clicked 등)를 돌려준다.
// - GET  /report?titles=1     : (인증 필요) 이벤트 id → 제목·기관명 JSON. events.json을 ASSETS에서 직접 읽어
//                               /events.json 일반 요청 집계(추정 피드 호출)를 오염시키지 않는다.
//
// 검색·AI 노출 차단: 모든 응답에 X-Robots-Tag: noindex, nofollow, noarchive,
// HTML에 <meta name="robots" content="noindex, nofollow">, robots.txt는 Disallow: /report.
// (sitemap.xml·llms.txt·llms-full.txt에는 넣지 않는다.)

const COOKIE_NAME = 'jupjup_report_auth';
const STATS_COOKIE_NAME = 'jupjup_stats_auth';  // _middleware.js가 읽는 /api/stats 경로 전용 쿠키
const STATS_COOKIE_PATH = '/api/stats';
const COOKIE_MAX_AGE_SEC = 30 * 24 * 60 * 60; // 30일
const AUTH_TOKEN_PREFIX = 'jupjup-report-auth-v1:';
const MAX_SUBMITTED_LENGTH = 512;

const CF_ANALYTICS_URL = 'https://dash.cloudflare.com/580e5b758e9e04a3fab7e8363aaf4599/web-analytics';
const SITE_URL = 'https://peanutpick.com/';

// 모든 응답 공통 헤더 (검색·AI 색인 차단 + 캐시 금지)
const COMMON_HEADERS = {
  'cache-control': 'no-store, no-cache, must-revalidate, max-age=0',
  'x-robots-tag': 'noindex, nofollow, noarchive',
  'referrer-policy': 'no-referrer',
  'x-content-type-options': 'nosniff',
  'x-frame-options': 'DENY',
};

const HTML_CSP =
  "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'";

function htmlResponse(body, status, extraHeaders) {
  return new Response(body, {
    status: status || 200,
    headers: Object.assign({}, COMMON_HEADERS, {
      'content-type': 'text/html; charset=utf-8',
      'content-security-policy': HTML_CSP,
    }, extraHeaders || {}),
  });
}

function jsonResponse(body, status, extraHeaders) {
  return new Response(JSON.stringify(body), {
    status: status || 200,
    headers: Object.assign({}, COMMON_HEADERS, {
      'content-type': 'application/json; charset=utf-8',
    }, extraHeaders || {}),
  });
}

function redirectResponse(location, extraHeaders) {
  const headers = new Headers(Object.assign({}, COMMON_HEADERS, { location }));
  const extra = extraHeaders || {};
  for (const name of Object.keys(extra)) {
    const value = extra[name];
    if (Array.isArray(value)) {
      for (const item of value) headers.append(name, item);
    } else {
      headers.set(name, value);
    }
  }
  return new Response(null, { status: 303, headers });
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// ────────────────────────────── 암호·서명 유틸 ──────────────────────────────

function bytesToHex(bytes) {
  let out = '';
  for (let i = 0; i < bytes.length; i++) {
    out += (bytes[i] < 16 ? '0' : '') + bytes[i].toString(16);
  }
  return out;
}

function hexToBytes(hex) {
  if (typeof hex !== 'string' || hex.length === 0 || hex.length % 2 !== 0) return null;
  if (!/^[0-9a-f]+$/.test(hex)) return null;
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) {
    out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

// 같은 길이의 바이트 배열을 상수 시간에 비교한다.
function timingSafeEqualBytes(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

async function hmacHex(secret, message) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    enc.encode(String(secret)),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const sig = await crypto.subtle.sign('HMAC', key, enc.encode(String(message)));
  return bytesToHex(new Uint8Array(sig));
}

// 제출된 비밀번호와 REPORT_KEY를 상수 시간에 비교한다.
// (입력 길이와 무관하게 같은 길이의 HMAC-SHA256(64자 hex)을 만든 뒤 비교)
async function passwordMatches(expected, supplied) {
  if (typeof expected !== 'string' || expected.length === 0) return false;
  if (typeof supplied !== 'string' || supplied.length === 0) return false;
  const a = await hmacHex(expected, 'cmp:' + expected);
  const b = await hmacHex(expected, 'cmp:' + supplied);
  return timingSafeEqualBytes(hexToBytes(a), hexToBytes(b));
}

async function issueAuthToken(secret, nowMs) {
  const exp = Math.floor(nowMs / 1000) + COOKIE_MAX_AGE_SEC;
  const sig = await hmacHex(secret, AUTH_TOKEN_PREFIX + exp);
  return exp + '.' + sig;
}

async function verifyAuthToken(secret, token, nowMs) {
  if (typeof token !== 'string' || token.length === 0 || token.length > 160) return false;
  const dot = token.indexOf('.');
  if (dot <= 0) return false;
  const expStr = token.slice(0, dot);
  const sig = token.slice(dot + 1);
  if (!/^[0-9]{9,12}$/.test(expStr)) return false;
  const exp = Number(expStr);
  if (!Number.isFinite(exp) || exp * 1000 <= nowMs) return false;
  const expected = await hmacHex(secret, AUTH_TOKEN_PREFIX + expStr);
  return timingSafeEqualBytes(hexToBytes(expected), hexToBytes(sig));
}

function getCookie(request, name) {
  const header = request.headers.get('cookie') || '';
  const parts = header.split(';');
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i];
    const eq = part.indexOf('=');
    if (eq < 0) continue;
    if (part.slice(0, eq).trim() === name) {
      return decodeURIComponent(part.slice(eq + 1).trim());
    }
  }
  return '';
}

function authCookieHeader(token) {
  return COOKIE_NAME + '=' + token + '; Path=/report; Max-Age=' + COOKIE_MAX_AGE_SEC + '; HttpOnly; Secure; SameSite=Lax';
}

function clearCookieHeader() {
  return COOKIE_NAME + '=; Path=/report; Max-Age=0; HttpOnly; Secure; SameSite=Lax';
}

// _middleware.js가 /api/stats에서 검증하는 쿠키 (같은 서명 토큰, 경로만 /api/stats)
function statsCookieHeader(token) {
  return STATS_COOKIE_NAME + '=' + token + '; Path=' + STATS_COOKIE_PATH + '; Max-Age=' + COOKIE_MAX_AGE_SEC + '; HttpOnly; Secure; SameSite=Lax';
}

function clearStatsCookieHeader() {
  return STATS_COOKIE_NAME + '=; Path=' + STATS_COOKIE_PATH + '; Max-Age=0; HttpOnly; Secure; SameSite=Lax';
}

// ────────────────────────────── 비밀번호 입력 화면 ──────────────────────────────

function renderLoginPage(errorMessage) {
  const errorBlock = errorMessage
    ? '<p class="error" role="alert">' + escapeHtml(errorMessage) + '</p>'
    : '';
  return `<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex, nofollow">
<meta name="googlebot" content="noindex, nofollow">
<meta name="color-scheme" content="light">
<meta name="theme-color" content="#F6EDE3">
<title>피넛pick 성장 리포트 (비공개) · 로그인</title>
<style>
  :root {
    --ground: #F6EDE3; --card: #FFFFFF; --fill: #F3E9DC; --text: #1F1A14; --quiet: #7C6F62;
    --accent: #EA7842; --accent-soft: rgb(234 120 66 / .13);
    --red: #B3261E; --red-soft: #FBEAE8; --key: #2A211A; --on-key: #FFF8F0; --line: rgb(43 32 22 / .09);
  }
  *, *::before, *::after { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    min-height: 100vh; min-height: 100dvh;
    background: var(--ground); color: var(--text);
    font-family: Pretendard, system-ui, -apple-system, 'Apple SD Gothic Neo', 'Noto Sans KR', sans-serif;
    font-size: 15px; line-height: 1.5; word-break: keep-all;
    display: flex; align-items: center; justify-content: center;
    padding: 24px 16px; -webkit-font-smoothing: antialiased;
  }
  .card {
    width: 100%; max-width: 400px; background: var(--card); border-radius: 22px;
    padding: 28px 24px 22px; display: flex; flex-direction: column; gap: 12px;
    box-shadow: 0 8px 28px rgb(15 19 28 / .08);
  }
  .eyebrow { display: inline-flex; align-items: center; gap: 6px; align-self: flex-start; font-size: 11.5px; font-weight: 700; padding: 4px 10px; border-radius: 999px; background: var(--accent-soft); color: var(--accent); }
  h1 { margin: 0; font-size: 22px; font-weight: 800; letter-spacing: -0.025em; line-height: 1.25; }
  .desc { margin: 0; font-size: 13.5px; color: var(--quiet); }
  .error { margin: 0; background: var(--red-soft); color: var(--red); border-radius: 12px; padding: 10px 12px; font-size: 12.5px; font-weight: 600; }
  form { display: flex; flex-direction: column; gap: 8px; margin-top: 4px; }
  label { font-size: 12.5px; font-weight: 700; color: var(--quiet); }
  input[type="password"] {
    width: 100%; min-height: 50px; padding: 0 14px; border-radius: 14px;
    border: 1.5px solid var(--line); background: var(--fill); color: var(--text);
    font: inherit; font-size: 16px; outline: none;
  }
  input[type="password"]:focus { border-color: var(--accent); background: var(--card); }
  button {
    margin-top: 4px; min-height: 50px; border: 0; border-radius: 14px;
    background: var(--key); color: var(--on-key); font: inherit; font-size: 15px; font-weight: 700;
    cursor: pointer; transition: transform 120ms ease-out;
  }
  button:active { transform: scale(.97); }
  .foot { margin: 6px 0 0; font-size: 11.5px; color: var(--quiet); line-height: 1.6; text-align: center; }
  .foot a { color: var(--quiet); }
</style>
</head>
<body>
<main class="card">
  <span class="eyebrow">🔐 비공개 페이지</span>
  <h1>피넛pick<br>성장 리포트</h1>
  <p class="desc">비밀번호를 입력하면 최근 방문·참여·봇 추이가 열립니다.</p>
  ${errorBlock}
  <form method="post" action="/report" autocomplete="off">
    <label for="key">비밀번호</label>
    <input id="key" name="key" type="password" required autofocus autocomplete="current-password" maxlength="256" autocapitalize="off" spellcheck="false">
    <button type="submit">리포트 열기</button>
  </form>
  <p class="foot">이 페이지는 검색·AI에 노출되지 않습니다.<br><a href="${SITE_URL}">← 피넛pick으로 돌아가기</a><br>© Peanut Studio</p>
</main>
</body>
</html>`;
}

// ────────────────────────────── 대시보드 화면 ──────────────────────────────

function renderDashboardPage() {
  return `<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex, nofollow">
<meta name="googlebot" content="noindex, nofollow">
<meta name="color-scheme" content="light">
<meta name="theme-color" content="#F6EDE3">
<title>피넛pick 성장 리포트 (비공개)</title>
<style>
  :root {
    --ground: #F6EDE3;
    --card: #FFFFFF;
    --fill: #F3E9DC;
    --fill-2: #FAF4EC;
    --tabbar: #EEE2D3;
    --text: #1F1A14;
    --quiet: #7C6F62;
    --accent: #EA7842;
    --accent-soft: rgb(234 120 66 / .13);
    --key: #2A211A;
    --on-key: #FFF8F0;
    --line: rgb(43 32 22 / .09);
    --grid: rgb(43 32 22 / .12);
    --people: #EA580C;
    --agent: #2563EB;
    --red: #B3261E;
    --red-soft: #FBEAE8;
  }
  *, *::before, *::after { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    background: var(--ground);
    color: var(--text);
    font-family: Pretendard, system-ui, -apple-system, 'Apple SD Gothic Neo', 'Noto Sans KR', sans-serif;
    font-size: 15px;
    line-height: 1.45;
    font-variant-numeric: tabular-nums;
    word-break: keep-all;
    -webkit-tap-highlight-color: transparent;
    -webkit-font-smoothing: antialiased;
  }
  h1, h2, p { margin: 0; padding: 0; }
  [hidden] { display: none !important; }

  .wrap {
    width: 100%;
    max-width: 540px;
    margin: 0 auto;
    padding: max(18px, env(safe-area-inset-top)) 16px calc(30px + env(safe-area-inset-bottom));
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 0 2px 2px; }
  .head-title { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  h1 { font-size: 20px; font-weight: 800; letter-spacing: -0.025em; line-height: 1.25; }
  .updated { font-size: 12px; color: var(--quiet); }
  .head-actions { display: flex; align-items: center; gap: 4px; flex: none; }
  .logout-link { font-size: 12px; font-weight: 600; color: var(--quiet); text-decoration: none; padding: 8px 6px; white-space: nowrap; }
  .logout-link:active { opacity: .6; }
  .icon-btn { width: 42px; height: 42px; flex: none; display: inline-flex; align-items: center; justify-content: center; border: 0; border-radius: 50%; background: var(--card); color: var(--text); cursor: pointer; transition: transform 120ms ease-out; }
  .icon-btn:active { transform: scale(.94); }
  .icon-btn svg { width: 18px; height: 18px; }
  .icon-btn.is-loading svg { animation: spin 750ms linear infinite; }
  @keyframes spin { to { transform: rotate(-360deg); } }
  .error { background: var(--red-soft); color: var(--red); border-radius: 14px; padding: 12px 14px; font-size: 13px; font-weight: 600; }

  /* 2탭 바 [사람 | AI · 봇] — 기본: 사람 */
  .tabs { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px; padding: 4px; background: var(--tabbar); border-radius: 999px; }
  .tab-btn {
    min-height: 42px; border: 0; border-radius: 999px; background: transparent; color: var(--quiet);
    font: inherit; font-size: 14.5px; font-weight: 800; letter-spacing: -0.01em; cursor: pointer;
    transition: background 120ms ease-out, color 120ms ease-out;
  }
  .tab-btn:active { transform: scale(.98); }
  .tab-btn[aria-selected="true"] { background: var(--card); box-shadow: 0 1px 4px rgb(43 32 22 / .10); }
  .tab-btn.tab-people[aria-selected="true"] { color: var(--people); }
  .tab-btn.tab-ai[aria-selected="true"] { color: var(--agent); }

  /* 기간 토글 [1일 | 7일 | 30일] — 두 탭 공통 */
  .range-row { display: flex; align-items: center; justify-content: flex-start; }
  .seg { display: inline-flex; flex: none; background: var(--tabbar); border-radius: 999px; padding: 3px; gap: 2px; }
  .seg-btn { min-height: 36px; min-width: 50px; padding: 0 13px; border: 0; border-radius: 999px; background: transparent; color: var(--quiet); font: inherit; font-size: 12.5px; font-weight: 700; cursor: pointer; transition: background 120ms ease-out, color 120ms ease-out; }
  .seg-btn[aria-pressed="true"] { background: var(--card); color: var(--text); box-shadow: 0 1px 3px rgb(43 32 22 / .10); }
  .seg-btn:active { transform: scale(.96); }

  .panel { display: flex; flex-direction: column; gap: 12px; min-width: 0; }

  /* 탭별 KPI 3개 */
  .kpis { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .kpi { background: var(--card); border-radius: 16px; padding: 13px 11px 11px; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .kpi-label { display: flex; align-items: center; gap: 3px; font-size: 10.5px; font-weight: 600; color: var(--quiet); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .kpi-emoji { font-size: 12px; line-height: 1; }
  .kpi-num { display: flex; align-items: baseline; gap: 2px; margin-top: 4px; font-size: 25px; font-weight: 800; line-height: 1.05; letter-spacing: -0.035em; white-space: nowrap; }
  .kpi-num .unit { font-size: 11.5px; font-weight: 600; color: var(--quiet); letter-spacing: 0; }
  .kpi-delta { font-size: 10.5px; font-weight: 700; color: var(--text); margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .kpi-sub { font-size: 10.5px; font-weight: 700; line-height: 1.3; margin-top: 2px; white-space: normal; overflow-wrap: anywhere; }
  .kpi-delta + .kpi-sub { margin-top: 0; }
  .panel-people .kpi-sub { color: var(--people); }
  .panel-ai .kpi-sub { color: var(--agent); }

  /* 공통 카드 */
  .card { background: var(--card); border-radius: 20px; padding: 16px 16px 14px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
  h2 { font-size: 15px; font-weight: 800; letter-spacing: -0.015em; line-height: 1.3; }
  .sub-note { font-size: 11.5px; color: var(--quiet); margin-top: 2px; line-height: 1.4; }

  .chart { width: 100%; min-width: 0; min-height: 150px; }
  .chart-svg { display: block; width: 100%; height: auto; }
  .chart-svg text { font-family: inherit; font-size: 10px; fill: var(--quiet); }
  .chart-svg .gridline { stroke: var(--grid); stroke-width: 1; }
  .chart-svg .bar-people { fill: var(--people); }
  .chart-svg .bar-agent { fill: var(--agent); }
  .chart-svg .bar-people.is-zero, .chart-svg .bar-agent.is-zero { fill: var(--quiet); opacity: .25; }
  .chart-svg .ax-people { fill: var(--people); font-weight: 700; }
  .chart-svg .ax-agent { fill: var(--agent); font-weight: 700; }

  /* 1일 요약 (가로 막대) */
  .d1 { display: flex; flex-direction: column; gap: 9px; padding: 2px 0; }
  .d1-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .d1-head b { font-size: 13.5px; font-weight: 800; }
  .d1-head span { font-size: 11.5px; font-weight: 700; color: var(--quiet); }
  .d1-row { display: grid; grid-template-columns: 82px minmax(0, 1fr) auto; align-items: center; gap: 8px; }
  .d1-label { font-size: 12px; font-weight: 700; color: var(--quiet); white-space: nowrap; }
  .d1-track { display: block; height: 10px; border-radius: 999px; background: var(--fill); overflow: hidden; }
  .d1-fill { display: block; height: 100%; border-radius: 999px; min-width: 2px; }
  .d1-fill.people { background: var(--people); }
  .d1-fill.agent { background: var(--agent); }
  .d1-val { font-size: 11px; color: var(--quiet); white-space: nowrap; }
  .d1-val b { font-size: 13px; font-weight: 800; color: var(--text); margin-right: 1px; }
  .d1-note { font-size: 10.5px; color: var(--quiet); line-height: 1.45; }

  .period-summary { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 9px; background: var(--fill-2); border-radius: 12px; padding: 8px 10px; font-size: 11px; color: var(--quiet); line-height: 1.45; }
  .period-summary .ps-tag { font-weight: 800; color: var(--text); }
  .period-summary b { color: var(--text); font-weight: 800; }

  /* 어느 페이지에 왔나 표 */
  .table-scroll { width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; }
  .ch-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  .ch-table th, .ch-table td { padding: 8px 3px; border-top: 1px solid var(--line); text-align: right; white-space: nowrap; }
  .ch-table thead th { border-top: 0; padding-top: 0; padding-bottom: 6px; font-size: 11px; font-weight: 700; color: var(--quiet); }
  .ch-table thead th.ch-name, .ch-table tbody th, .ch-table tfoot th { text-align: left; }
  .ch-table tbody th { font-weight: 700; font-size: 12.5px; line-height: 1.3; white-space: normal; padding-right: 6px; }
  .ch-name-p { display: block; font-size: 10.5px; font-weight: 600; color: var(--quiet); }
  .ch-table td b { font-weight: 800; }
  .ch-table td .unit { font-size: 10.5px; color: var(--quiet); font-weight: 600; margin-left: 1px; }
  .ch-table td.is-na { color: var(--quiet); }
  .ch-table tfoot th, .ch-table tfoot td { border-top: 1.5px solid var(--line); padding-top: 9px; font-weight: 800; }
  .ch-table tfoot th { font-size: 11.5px; font-weight: 700; color: var(--quiet); }
  .ch-table tfoot td { color: var(--text); }
  .table-note { font-size: 10.5px; color: var(--quiet); line-height: 1.5; }

  /* 어디서 왔나 */
  .card-lite { border-radius: 18px; padding: 14px 14px 12px; gap: 10px; }
  .lite-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .lite-tag { flex: none; font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 999px; background: var(--accent-soft); color: var(--accent); white-space: nowrap; }
  .lite-sub { font-size: 10px; color: var(--quiet); line-height: 1.45; }
  .ref-list { display: flex; flex-direction: column; gap: 8px; }
  .ref-row { display: grid; grid-template-columns: 72px minmax(0, 1fr) auto; align-items: center; gap: 8px; }
  .ref-label { font-size: 12px; font-weight: 700; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .ref-track { display: block; height: 10px; border-radius: 999px; background: var(--fill); overflow: hidden; }
  .ref-fill { display: block; height: 100%; border-radius: 999px; background: var(--people); min-width: 2px; }
  .ref-val { font-size: 11px; color: var(--quiet); white-space: nowrap; }
  .ref-val b { font-size: 11.5px; font-weight: 800; color: var(--text); margin-right: 1px; }
  .ref-empty { font-size: 11.5px; color: var(--quiet); margin: 0; }

  /* AI · 봇 탭 — 상세 내역 목록 */
  .mix-list { display: flex; flex-direction: column; min-width: 0; }
  .mix-row { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; padding: 9px 0; border-top: 1px solid var(--line); }
  .mix-row:first-child { border-top: 0; padding-top: 1px; }
  .mix-label { font-size: 12.5px; font-weight: 600; color: var(--text); line-height: 1.35; min-width: 0; }
  .mix-val { flex: none; font-size: 12px; font-weight: 700; color: var(--text); white-space: nowrap; }
  .mix-val b { font-size: 13px; font-weight: 800; color: var(--text); }
  .mix-val .unit { font-size: 11px; font-weight: 600; margin-left: 1px; }
  .mix-val .pct { font-size: 10.5px; font-weight: 600; color: var(--quiet); margin-left: 4px; }
  .mix-row.is-primary .mix-val, .mix-row.is-primary .mix-val b { color: var(--agent); }
  .mix-row.is-accent .mix-val, .mix-row.is-accent .mix-val b { color: var(--agent); }
  .mix-row.is-accent .mix-val .pct { color: var(--agent); opacity: .8; }
  .mix-empty { font-size: 11.5px; color: var(--quiet); padding: 2px 0 4px; }
  .mix-src { margin: -5px 0 2px; font-size: 11px; font-weight: 600; color: var(--quiet); line-height: 1.4; text-align: right; }

  .footer-links { padding: 4px 4px 0; text-align: center; font-size: 11.5px; color: var(--quiet); line-height: 1.6; }
  .footer-links a { color: var(--quiet); text-decoration: underline; text-underline-offset: 2px; }

  @media (min-width: 760px) {
    .wrap { max-width: 660px; padding-top: 26px; gap: 14px; }
    .kpi-num { font-size: 29px; }
    .kpi-label { font-size: 11.5px; }
  }
</style>
</head>
<body>
<main class="wrap">

  <header class="head">
    <div class="head-title">
      <h1>피넛pick 성장 리포트</h1>
      <p class="updated" id="updatedAt">불러오는 중…</p>
    </div>
    <div class="head-actions">
      <button class="icon-btn" id="refreshBtn" type="button" aria-label="새로고침">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M3 12a9 9 0 1 0 3-6.7L3 8"></path>
          <path d="M3 3v5h5"></path>
        </svg>
      </button>
      <a class="logout-link" href="/report?logout=1">로그아웃</a>
    </div>
  </header>

  <!-- 최상단 2탭 [사람 | AI · 봇] — 기본: 사람 -->
  <div class="tabs" role="tablist" aria-label="리포트 구분">
    <button class="tab-btn tab-people" id="tabPeople" type="button" role="tab" data-tab="people" aria-selected="true" aria-controls="panelPeople">사람</button>
    <button class="tab-btn tab-ai" id="tabAi" type="button" role="tab" data-tab="ai" aria-selected="false" aria-controls="panelAi">AI · 봇</button>
  </div>

  <!-- 기간 토글 — 두 탭 공통 연동 (/api/stats?days=30 1회 조회) -->
  <div class="range-row">
    <div class="seg" role="group" aria-label="기간 선택">
      <button class="seg-btn" type="button" data-range="1" aria-pressed="false">1일</button>
      <button class="seg-btn" type="button" data-range="7" aria-pressed="false">7일</button>
      <button class="seg-btn" type="button" data-range="30" aria-pressed="true">30일</button>
    </div>
  </div>

  <p class="error" id="errorBox" role="alert" hidden></p>

  <!-- ══ 탭 1: 사람 (크롤러 0% 순수 브라우저 JS 데이터만) ══ -->
  <section class="panel panel-people" id="panelPeople" role="tabpanel" aria-labelledby="tabPeople">

    <div class="kpis">
      <article class="kpi kpi-people">
        <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">👤</span>방문자 (DAU)</p>
        <p class="kpi-num"><span id="kpiDau">–</span><span class="unit">명</span></p>
        <p class="kpi-sub" id="kpiDauSub">–</p>
      </article>
      <article class="kpi kpi-people">
        <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">🔍</span>검색 유입</p>
        <p class="kpi-num"><span id="kpiSearch">–</span><span class="unit">명</span></p>
        <p class="kpi-sub" id="kpiSearchSub">전체 대비 –</p>
      </article>
      <article class="kpi kpi-people">
        <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">⏱️</span>평균 체류</p>
        <p class="kpi-num"><span id="kpiDwell">–</span><span class="unit" id="kpiDwellUnit"></span></p>
        <p class="kpi-sub" id="kpiDwellSub">표본 –회</p>
      </article>
    </div>

    <section class="card" aria-labelledby="chartHeadingPeople">
      <div class="card-head">
        <div>
          <h2 id="chartHeadingPeople">방문자 추이</h2>
          <p class="sub-note" id="chartNotePeople">불러오는 중…</p>
        </div>
      </div>
      <div class="chart" id="chartPeople" aria-label="방문자 추이 그래프"></div>
    </section>

    <section class="card" aria-labelledby="channelHeading">
      <div class="card-head">
        <div>
          <h2 id="channelHeading">어느 페이지에 왔나</h2>
          <p class="sub-note" id="channelSub">불러오는 중…</p>
        </div>
      </div>
      <div class="table-scroll">
        <table class="ch-table">
          <thead>
            <tr>
              <th scope="col" class="ch-name">페이지</th>
              <th scope="col">방문자</th>
              <th scope="col">평균 체류</th>
              <th scope="col">비중</th>
            </tr>
          </thead>
          <tbody id="channelBody"></tbody>
        </table>
      </div>
      <p class="table-note">봇 제외 실제 브라우저 기준 · 채널 중복 방문 포함</p>
    </section>

    <section class="card card-lite" aria-labelledby="refByHeading">
      <div class="lite-head">
        <h2 id="refByHeading">어디서 왔나</h2>
        <span class="lite-tag" id="refByTag">–</span>
      </div>
      <div class="ref-list" id="refByBars" aria-label="어디서 왔나"></div>
      <p class="lite-sub" id="refByFoot">앱 설치 – · 공유 – · 애드핏/애드센스 연동 예정</p>
    </section>
  </section>

  <!-- ══ 탭 2: AI · 봇 (AI·검색봇·크롤러 전용) ══ -->
  <section class="panel panel-ai" id="panelAi" role="tabpanel" aria-labelledby="tabAi" hidden>

    <div class="kpis">
      <article class="kpi kpi-agent" title="AI가 이벤트 목록 긁어간 횟수">
        <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">🤖</span>AI 목록 조회</p>
        <p class="kpi-num"><span id="kpiAgent">–</span><span class="unit">회</span></p>
        <p class="kpi-sub" id="kpiAgentUniq">고유 –곳</p>
      </article>
      <article class="kpi kpi-agent" title="구글·네이버가 훑어간 횟수">
        <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">🔎</span>검색 봇</p>
        <p class="kpi-num"><span id="kpiSearchBot">–</span><span class="unit">회</span></p>
        <p class="kpi-sub" id="kpiSearchBotSub">구글·네이버가 훑어간 횟수</p>
      </article>
      <article class="kpi kpi-agent" title="AI 답변 링크로 방문한 사람">
        <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">🔗</span>AI 답변 유입</p>
        <p class="kpi-num"><span id="kpiRefAi">–</span><span class="unit">명</span></p>
        <p class="kpi-sub" id="kpiRefAiSub">AI 답변 링크로 방문한 사람</p>
      </article>
    </div>

    <section class="card" aria-labelledby="chartHeadingAi">
      <div class="card-head">
        <div>
          <h2 id="chartHeadingAi">AI 조회 추이</h2>
          <p class="sub-note" id="chartNoteAi">불러오는 중…</p>
        </div>
      </div>
      <div class="chart" id="chartAi" aria-label="AI 조회 추이 그래프"></div>
    </section>

    <section class="card" aria-labelledby="botMixHeading">
      <div class="card-head">
        <div>
          <h2 id="botMixHeading">상세 내역</h2>
          <p class="sub-note" id="botMixSub">불러오는 중…</p>
        </div>
      </div>
      <div class="mix-list" id="botMixList"></div>
    </section>
  </section>

  <p class="footer-links">
    <a href="${CF_ANALYTICS_URL}" target="_blank" rel="noopener noreferrer">Cloudflare Web Analytics</a>
    <span aria-hidden="true">·</span>
    <a href="${SITE_URL}" target="_blank" rel="noopener noreferrer">피넛pick</a>
    <span aria-hidden="true">·</span>
    © Peanut Studio
  </p>

</main>

<script>
(function () {
  'use strict';

  var KST = 9 * 60 * 60 * 1000;
  var DOW = '일월화수목금토';
  var WINDOW_DAYS = 30;
  var DEFAULT_RANGE = 30;
  var GAP_FIX_DATE = '2026-12-27';
  var state = { data: null, series: null, range: DEFAULT_RANGE, tab: 'people', rangeDays: [], loading: false };

  function $(id) { return document.getElementById(id); }
  function num(v) { var n = Number(v); return isFinite(n) ? n : 0; }
  function fmt(n) { return String(num(n)).replace(/\\B(?=(\\d{3})+(?!\\d))/g, ','); }
  function clear(node) { while (node && node.firstChild) node.removeChild(node.firstChild); }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }
  function pad2(n) { return n < 10 ? '0' + n : '' + n; }

  function addDays(iso, delta) {
    return new Date(Date.parse(iso + 'T00:00:00Z') + delta * 86400000).toISOString().slice(0, 10);
  }
  function md(iso) { return Number(iso.slice(5, 7)) + '.' + Number(iso.slice(8, 10)); }
  function dow(iso) { return DOW.charAt(new Date(iso + 'T00:00:00Z').getUTCDay()); }
  function fmtTime(iso) {
    var t = Date.parse(iso);
    if (!isFinite(t)) return '방금 업데이트';
    var d = new Date(t + KST);
    return (d.getUTCMonth() + 1) + '월 ' + d.getUTCDate() + '일 ' + pad2(d.getUTCHours()) + ':' + pad2(d.getUTCMinutes()) + ' 업데이트';
  }

  var PARTNER_KEYS = ['infeed_click', 'modal_show', 'modal_cta', 'modal_close'];
  // AI 답변 유입 출처 — _middleware.js의 REF_AI_BY_KEYS와 같은 키·짧은 표시 이름
  var REF_AI_SOURCES = [
    ['skill', 'SKILL'], ['llms', 'llms'], ['chatgpt', 'ChatGPT'], ['perplexity', 'Perplexity'],
    ['claude', 'Claude'], ['gemini', 'Gemini'], ['copilot', 'Copilot'], ['pickle', 'Pickle'], ['ai_unknown', '기타']
  ];
  function normRefAiBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    REF_AI_SOURCES.forEach(function (p) { out[p[0]] = Math.max(0, Math.floor(num(src[p[0]]))); });
    return out;
  }
  function addRefAiBy(target, src) {
    REF_AI_SOURCES.forEach(function (p) { target[p[0]] += num(src && src[p[0]]); });
    return target;
  }
  // 유입 채널(refBy) — _middleware.js의 REF_BY_KEYS와 같은 순서
  var REF_BY_SOURCES = [
    ['threads', 'Threads'], ['x', 'X'], ['naver_blog', '네이버 블로그'], ['naver_search', '네이버 검색'],
    ['google', '구글'], ['daum', '다음'], ['kakao', '카카오톡'], ['instagram', '인스타그램'],
    ['youtube', '유튜브'], ['ai', 'AI 인용'], ['direct', '직접'], ['other', '기타']
  ];
  function normRefBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    REF_BY_SOURCES.forEach(function (p) { out[p[0]] = Math.max(0, Math.floor(num(src[p[0]]))); });
    return out;
  }
  function addRefBy(target, src) {
    REF_BY_SOURCES.forEach(function (p) { target[p[0]] += num(src && src[p[0]]); });
    return target;
  }
  // 어디서 왔나 — 표시 묶음 (네이버 = 네이버 검색 + 네이버 블로그)
  var REF_GROUPS = [
    { label: '구글', keys: ['google'] },
    { label: '네이버', keys: ['naver_search', 'naver_blog'] },
    { label: 'X', keys: ['x'] },
    { label: '스레드', keys: ['threads'] },
    { label: '인스타그램', keys: ['instagram'] },
    { label: '카카오톡', keys: ['kakao'] },
    { label: '유튜브', keys: ['youtube'] },
    { label: '다음', keys: ['daum'] },
    { label: 'AI 인용', keys: ['ai'] },
    { label: '직접', keys: ['direct'] },
    { label: '기타', keys: ['other'] }
  ];
  // 검색 유입 = 구글 + 네이버(검색·블로그)
  function searchInflowCount(by) {
    return num(by && by.google) + num(by && by.naver_search) + num(by && by.naver_blog);
  }
  function refTotal(by) {
    var s = 0;
    REF_GROUPS.forEach(function (g) {
      g.keys.forEach(function (k) { s += num(by && by[k]); });
    });
    return s;
  }
  // 채널별 DAU(dauBy) — _middleware.js의 DAU_CHANNEL_KEYS와 같은 순서
  var DAU_CHANNEL_KEYS = ['main', 'hot', 'food', 'issue', 'trend', 'cafe', 'detail', 'other'];
  function normDauBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    DAU_CHANNEL_KEYS.forEach(function (k) { out[k] = Math.max(0, Math.floor(num(src[k]))); });
    return out;
  }
  function addDauBy(target, src) {
    DAU_CHANNEL_KEYS.forEach(function (k) { target[k] += num(src && src[k]); });
    return target;
  }
  // 채널별 pvBy 집계(진짜 브라우저 JS가 페이지 로드마다 1회) — _middleware.js의 PV_CH_KEYS와 같은 순서
  var PV_CH_KEYS = ['main', 'hot', 'food', 'issue', 'trend', 'cafe', 'detail', 'other'];
  function normPvBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    PV_CH_KEYS.forEach(function (k) { out[k] = Math.max(0, Math.floor(num(src[k]))); });
    return out;
  }
  function addPvBy(target, src) {
    PV_CH_KEYS.forEach(function (k) { target[k] += num(src && src[k]); });
    return target;
  }
  function normPartner(raw) {
    var p = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    PARTNER_KEYS.forEach(function (k) { out[k] = num(p[k]); });
    return out;
  }
  function addPartner(target, src) {
    PARTNER_KEYS.forEach(function (k) { target[k] += num(src && src[k]); });
  }
  function pctText(part, denom) {
    if (!denom) return '—';
    return (Math.round((part / denom) * 1000) / 10).toFixed(1) + '%';
  }
  function normDwell(raw) {
    var d = raw && typeof raw === 'object' ? raw : {};
    return { sumSec: num(d.sumSec), count: num(d.count) };
  }
  // 채널별 체류시간(dwellBy) — _middleware.js의 DWELL_CH_KEYS와 같은 순서
  var DWELL_CH_KEYS = ['main', 'hot', 'food', 'issue', 'trend', 'cafe', 'detail', 'other'];
  function normDwellBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    DWELL_CH_KEYS.forEach(function (k) { out[k] = normDwell(src[k]); });
    return out;
  }
  function addDwellBy(target, src) {
    DWELL_CH_KEYS.forEach(function (k) {
      var d = normDwell(src && src[k]);
      if (!target[k]) target[k] = { sumSec: 0, count: 0 };
      target[k].sumSec += d.sumSec;
      target[k].count += d.count;
    });
    return target;
  }
  // 어느 페이지에 왔나 — 행 7개 (선택 기간 dauBy 합계 · dwellBy 평균)
  var CHANNELS = [
    { key: 'main', name: '메인', sub: '이벤트' },
    { key: 'detail', name: '이벤트 상세', sub: '/e/' },
    { key: 'hot', name: '로그인 없는', sub: '/hot/' },
    { key: 'issue', name: '실시간 이슈', sub: '/issue/' },
    { key: 'food', name: '오늘의 맛집', sub: '/food/' },
    { key: 'cafe', name: '카페·빵집', sub: '/cafe/' },
    { key: 'trend', name: '실시간 검색어', sub: '/trend/' }
  ];

  function normDay(date, raw) {
    var d = raw || {};
    var t = d.totals || {};
    var paths = d.paths || {};
    var ai = num(t.ai);
    var search = num(t.search);
    var feedGeneral = num(paths['/events.json'] && paths['/events.json'].general);
    var homeGeneral = num(paths['/'] && paths['/'].general);
    var feed = (typeof d.estimatedDirectFeed === 'number' && isFinite(d.estimatedDirectFeed))
      ? num(d.estimatedDirectFeed)
      : Math.max(0, feedGeneral - homeGeneral);
    return {
      date: date,
      dau: num(t.dau),
      clicks: num(t.clicks),
      ai: ai,
      search: search,
      general: num(t.general),
      bots: ai + search,
      all: num(t.all),
      feed: feed,
      partner: normPartner(d.partner),
      dwell: normDwell(d.dwell),
      dwellBy: normDwellBy(d.dwellBy),
      aiPromptCopy: num(d.aiPromptCopy),
      refAi: num(d.refAi),
      refAiBy: normRefAiBy(d.refAiBy),
      foodViews: num(d.foodViews),
      issueViews: num(d.issueViews),
      trendViews: num(d.trendViews),
      cafeViews: num(d.cafeViews),
      hotViews: num(d.hotViews),
      detailViews: num(d.detailViews),
      homeGeneral: homeGeneral,
      pwaClick: num(d.pwaClick),
      pwaInstalled: num(d.pwaInstalled),
      shareClick: num(d.shareClick),
      refBy: normRefBy(d.refBy),
      dauBy: normDauBy(d.dauBy),
      pvBy: normPvBy(d.pvBy),
      agentUniques: num(d.agentUniques),
      present: false
    };
  }

  function buildSeries(data) {
    var today = data.today || new Date(Date.now() + KST).toISOString().slice(0, 10);
    var map = {};
    (data.days || []).forEach(function (d) { if (d && d.date) map[d.date] = d; });
    if (!map[today] && data.todaySummary) map[today] = data.todaySummary;
    var days = [];
    for (var i = WINDOW_DAYS - 1; i >= 0; i--) {
      var date = addDays(today, -i);
      var row = normDay(date, map[date]);
      row.present = !!map[date];
      if (date === GAP_FIX_DATE) {
        // 새벽 공백 구간(01:19~07:45) Cloudflare Analytics 실측·추정 보정 (화면 비교용, 원본 KV 미변경 · pvBy는 무보정)
        row.dau += 25;
        row.clicks += 142;
        row.feed += 2700;
        row.foodViews += 225;
        row.issueViews += 241;
        row.trendViews += 229;
        row.cafeViews += 229;
      }
      days.push(row);
    }
    var firstIdx = WINDOW_DAYS - 1;
    for (var j = 0; j < days.length; j++) { if (days[j].present) { firstIdx = j; break; } }
    return { today: today, days: days, firstIdx: firstIdx };
  }

  // 선택 기간(1·7·30일)의 날짜 배열 — 데이터가 있는 첫 날 이전은 잘라낸다 (있는 날만 표시)
  function rangeDays(series, range) {
    var start = Math.max(series.firstIdx, WINDOW_DAYS - range);
    return series.days.slice(start);
  }

  function aggDays(days) {
    var a = {
      dau: 0, clicks: 0, ai: 0, search: 0, general: 0, feed: 0, aiPromptCopy: 0, refAi: 0, refAiBy: normRefAiBy(null),
      foodViews: 0, issueViews: 0, trendViews: 0, cafeViews: 0, homeGeneral: 0,
      hotViews: 0, detailViews: 0, agentUniques: 0,
      pwaClick: 0, pwaInstalled: 0, shareClick: 0, partner: normPartner(null),
      dwell: { sumSec: 0, count: 0 }, dwellBy: normDwellBy(null), refBy: normRefBy(null), dauBy: normDauBy(null), pvBy: normPvBy(null)
    };
    days.forEach(function (d) {
      a.dau += d.dau; a.clicks += d.clicks; a.ai += d.ai; a.search += d.search; a.general += d.general; a.feed += d.feed;
      a.aiPromptCopy += d.aiPromptCopy; a.refAi += d.refAi; a.agentUniques += d.agentUniques;
      addRefAiBy(a.refAiBy, d.refAiBy);
      a.foodViews += d.foodViews; a.issueViews += d.issueViews; a.trendViews += d.trendViews; a.cafeViews += d.cafeViews;
      a.hotViews += d.hotViews; a.detailViews += d.detailViews;
      a.homeGeneral += d.homeGeneral;
      a.pwaClick += d.pwaClick; a.pwaInstalled += d.pwaInstalled; a.shareClick += d.shareClick;
      addPartner(a.partner, d.partner);
      a.dwell.sumSec += d.dwell.sumSec; a.dwell.count += d.dwell.count;
      addDwellBy(a.dwellBy, d.dwellBy);
      addRefBy(a.refBy, d.refBy);
      addDauBy(a.dauBy, d.dauBy);
      addPvBy(a.pvBy, d.pvBy);
    });
    return a;
  }

  function deltaText(cur, prev) {
    if (prev === 0) return cur === 0 ? '어제와 같음' : '어제 0 → 오늘 처음 기록';
    var diff = cur - prev;
    if (diff === 0) return '어제와 같음';
    var pct = Math.round((diff / prev) * 1000) / 10;
    return '어제 대비 ' + (diff > 0 ? '+' : '') + pct + '%';
  }

  function periodShort(days) {
    if (days.length <= 1) return '오늘';
    if (days.length < state.range) return md(days[0].date) + '~' + md(days[days.length - 1].date) + ' · ' + days.length + '일';
    return '최근 ' + state.range + '일';
  }
  function periodPhrase(days) {
    if (days.length <= 1) return '오늘(' + md(days[0].date) + ')';
    return periodShort(days);
  }
  function spanNote(days) {
    var span = md(days[0].date) + ' ~ ' + md(days[days.length - 1].date) + ' · ' + days.length + '일';
    if (days.length < state.range) span += ' (데이터가 있는 날만)';
    return span;
  }

  // ── 탭 1: 사람 KPI 3개 (순수 브라우저 JS · 봇 0%) ──
  function renderPeopleKpis(days) {
    var series = state.series;
    var today = series.days[WINDOW_DAYS - 1];
    var yday = series.days[WINDOW_DAYS - 2] || normDay('', null);
    var agg = aggDays(days);
    var isOne = days.length <= 1;

    // 1일 = 오늘 방문자 + 어제 대비 / 7·30일 = 합계 + 일 평균
    $('kpiDau').textContent = fmt(agg.dau);
    if (isOne) {
      $('kpiDauSub').textContent = deltaText(today.dau, yday.dau);
    } else {
      $('kpiDauSub').textContent = '일 평균 ' + fmt(Math.round(agg.dau / days.length)) + '명';
    }

    // 검색 유입 = 구글 + 네이버
    var searchIn = searchInflowCount(agg.refBy);
    var refAll = refTotal(agg.refBy);
    $('kpiSearch').textContent = fmt(searchIn);
    $('kpiSearchSub').textContent = '전체 대비 ' + pctText(searchIn, refAll);

    // 평균 체류 (초)
    var dw = agg.dwell || normDwell(null);
    if (dw.count > 0) {
      $('kpiDwell').textContent = fmt(Math.round(dw.sumSec / dw.count));
      $('kpiDwellUnit').textContent = '초';
    } else {
      $('kpiDwell').textContent = '–';
      $('kpiDwellUnit').textContent = '';
    }
    $('kpiDwellSub').textContent = '표본 ' + fmt(dw.count) + '회';
  }

  // ── 탭 2: AI · 봇 KPI 3개 ──
  function renderAiKpis(days) {
    var agg = aggDays(days);
    $('kpiAgent').textContent = fmt(agg.feed);
    $('kpiAgentUniq').textContent = '고유 ' + fmt(agg.agentUniques) + '곳';
    $('kpiSearchBot').textContent = fmt(agg.search);
    $('kpiRefAi').textContent = fmt(agg.refAi);
  }

  // ── 그래프 공통 유틸 ──
  function niceMax(v) {
    if (v <= 5) return Math.max(1, Math.ceil(v));
    var exp = Math.pow(10, Math.floor(Math.log10(v)));
    var f = v / exp;
    var nf = f <= 1 ? 1 : (f <= 2 ? 2 : (f <= 2.5 ? 2.5 : (f <= 5 ? 5 : 10)));
    return nf * exp;
  }
  function svgEl(tag, attrs) {
    var n = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) { Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); }); }
    return n;
  }

  // 7일·30일 — 단일 지표 막대 그래프 (사람 = 주황 방문자만 / AI·봇 = 파랑 AI 목록 조회만)
  function drawBarSvg(host, days, opts) {
    var W = Math.max(280, Math.floor(host.clientWidth || 320));
    var H = 188;
    var padR = 12, padT = 14, padB = 22;
    var n = days.length;
    var maxV = 1, sumV = 0;
    days.forEach(function (d) {
      var v = num(d[opts.key]);
      maxV = Math.max(maxV, v);
      sumV += v;
    });
    var top = niceMax(maxV);
    var padL = Math.max(34, 16 + fmt(top).length * 6);
    var plotW = W - padL - padR;
    var plotH = H - padT - padB;
    function cx(i) { return padL + (i + 0.5) * (plotW / n); }

    var svg = svgEl('svg', {
      'class': 'chart-svg',
      viewBox: '0 0 ' + W + ' ' + H,
      width: W,
      height: H,
      role: 'img',
      'aria-label': md(days[0].date) + '~' + md(days[n - 1].date) + ' ' + n + '일 · ' + opts.seriesLabel + ' 합 ' + fmt(sumV) + opts.unit
    });

    [0, 0.5, 1].forEach(function (f) {
      var yy = padT + plotH * (1 - f);
      svg.appendChild(svgEl('line', { 'class': 'gridline', x1: padL, x2: W - padR, y1: yy.toFixed(1), y2: yy.toFixed(1) }));
    });
    var lTop = svgEl('text', { x: padL - 6, y: padT + 4, 'text-anchor': 'end', 'class': 'ax-' + opts.cls });
    lTop.textContent = fmt(top); svg.appendChild(lTop);
    var lBot = svgEl('text', { x: padL - 6, y: padT + plotH + 4, 'text-anchor': 'end' });
    lBot.textContent = '0'; svg.appendChild(lBot);

    var bw = Math.max(2, Math.min(20, (plotW / n) * 0.56));
    days.forEach(function (d, i) {
      var v = num(d[opts.key]);
      var x = cx(i);
      if (v > 0) {
        var h = Math.max(2, (v / top) * plotH);
        var op = n > 1 ? (0.36 + 0.64 * (i / (n - 1))) : 1;
        var rect = svgEl('rect', {
          'class': 'bar-' + opts.cls,
          x: (x - bw / 2).toFixed(1),
          y: (padT + plotH - h).toFixed(1),
          width: bw.toFixed(1),
          height: h.toFixed(1),
          rx: Math.min(3, bw / 2).toFixed(1),
          'fill-opacity': op.toFixed(2)
        });
        var t1 = svgEl('title', null);
        t1.textContent = md(d.date) + ' (' + dow(d.date) + ') · ' + opts.seriesLabel + ' ' + fmt(v) + opts.unit;
        rect.appendChild(t1);
        svg.appendChild(rect);
      } else {
        svg.appendChild(svgEl('rect', {
          'class': 'bar-' + opts.cls + ' is-zero',
          x: (x - bw / 2).toFixed(1),
          y: (padT + plotH - 1.5).toFixed(1),
          width: bw.toFixed(1),
          height: '1.5',
          rx: '0.7'
        }));
      }
    });

    var step = n <= 7 ? 1 : Math.ceil(n / 6);
    var idxs = [];
    for (var k = 0; k < n; k += step) idxs.push(k);
    if (idxs[idxs.length - 1] !== n - 1) {
      if (n - 1 - idxs[idxs.length - 1] < Math.max(1, Math.ceil(step / 2))) idxs[idxs.length - 1] = n - 1;
      else idxs.push(n - 1);
    }
    idxs.forEach(function (i) {
      var t = svgEl('text', { x: cx(i).toFixed(1), y: H - 6, 'text-anchor': 'middle' });
      t.textContent = i === n - 1 ? '오늘' : md(days[i].date);
      svg.appendChild(t);
    });

    host.appendChild(svg);
  }

  // 1일 선택 시 — 오늘 하루 요약 가로 막대 (최근 30일 최고 대비 · 탭 색만 사용)
  function renderDayOne(host, d, deltaLabel, rows, cls, noteText) {
    var box = el('div', 'd1');
    var head = el('div', 'd1-head');
    head.appendChild(el('b', '', md(d.date) + ' (' + dow(d.date) + ') 오늘'));
    head.appendChild(el('span', '', deltaLabel));
    box.appendChild(head);
    rows.forEach(function (row) {
      var r = el('div', 'd1-row');
      r.appendChild(el('span', 'd1-label', row.label));
      var track = el('span', 'd1-track');
      var fill = el('i', 'd1-fill ' + cls);
      var pct = row.max > 0 ? Math.round((row.value / row.max) * 100) : 0;
      fill.style.width = Math.max(row.value > 0 ? 2 : 0, pct) + '%';
      track.appendChild(fill);
      r.appendChild(track);
      var val = el('span', 'd1-val');
      val.appendChild(el('b', '', fmt(row.value)));
      val.appendChild(document.createTextNode(row.unit));
      r.appendChild(val);
      r.setAttribute('aria-label', row.label + ' ' + fmt(row.value) + row.unit + ' · 최근 30일 최고 ' + fmt(row.max));
      box.appendChild(r);
    });
    box.appendChild(el('p', 'd1-note', noteText));
    host.appendChild(box);
  }

  function renderPeopleChart(days) {
    var host = $('chartPeople');
    clear(host);
    var note = $('chartNotePeople');
    var all = state.series.days;
    if (days.length === 1) {
      var d = days[0];
      var yday = all.length >= 2 ? all[all.length - 2] : null;
      var maxDau = 1, maxSearch = 1;
      all.forEach(function (x) {
        maxDau = Math.max(maxDau, x.dau);
        maxSearch = Math.max(maxSearch, searchInflowCount(x.refBy));
      });
      note.textContent = '오늘 1일 요약 (기간 토글로 7일·30일 전환)';
      renderDayOne(host, d, yday ? deltaText(d.dau, yday.dau) : '어제 비교 없음', [
        { label: '방문자', value: d.dau, unit: '명', max: maxDau },
        { label: '검색 유입', value: searchInflowCount(d.refBy), unit: '명', max: maxSearch }
      ], 'people', '막대 = 최근 30일 최고 대비 · 어제 방문자 ' + fmt(yday ? yday.dau : 0) + '명 → 오늘 ' + fmt(d.dau) + '명');
      return;
    }
    note.textContent = spanNote(days);
    drawBarSvg(host, days, { key: 'dau', cls: 'people', unit: '명', seriesLabel: '방문자' });
  }

  function renderAiChart(days) {
    var host = $('chartAi');
    clear(host);
    var note = $('chartNoteAi');
    var all = state.series.days;
    if (days.length === 1) {
      var d = days[0];
      var yday = all.length >= 2 ? all[all.length - 2] : null;
      var maxFeed = 1, maxSearch = 1;
      all.forEach(function (x) {
        maxFeed = Math.max(maxFeed, x.feed);
        maxSearch = Math.max(maxSearch, x.search);
      });
      note.textContent = '오늘 1일 요약 (기간 토글로 7일·30일 전환)';
      renderDayOne(host, d, yday ? deltaText(d.feed, yday.feed) : '어제 비교 없음', [
        { label: 'AI 목록 조회', value: d.feed, unit: '회', max: maxFeed },
        { label: '검색 봇', value: d.search, unit: '회', max: maxSearch }
      ], 'agent', '막대 = 최근 30일 최고 대비 · 어제 AI 목록 조회 ' + fmt(yday ? yday.feed : 0) + '회 → 오늘 ' + fmt(d.feed) + '회');
      return;
    }
    note.textContent = spanNote(days);
    drawBarSvg(host, days, { key: 'feed', cls: 'agent', unit: '회', seriesLabel: 'AI 목록 조회' });
  }

  // ── 어느 페이지에 왔나 ──
  // 비중(0.1% 단위)을 최대잔여법으로 배분 — 표시값 합이 정확히 100.0%가 되게 한다.
  function sharePercents(values) {
    var total = 0;
    var idxs = [];
    values.forEach(function (v, i) {
      if (v !== null && v !== undefined) { idxs.push(i); total += num(v); }
    });
    var out = values.map(function () { return null; });
    if (total <= 0 || !idxs.length) return out;
    var parts = [];
    var used = 0;
    idxs.forEach(function (i) {
      var exact = (num(values[i]) / total) * 1000;
      var f = Math.floor(exact + 1e-9);
      parts.push({ i: i, f: f, r: exact - f });
      used += f;
    });
    var left = 1000 - used;
    var byRem = parts.slice().sort(function (a, b) { return (b.r - a.r) || (a.i - b.i); });
    for (var k = 0; k < left; k++) byRem[k % byRem.length].f += 1;
    parts.forEach(function (p) { out[p.i] = p.f / 10; });
    return out;
  }

  function renderChannelTable(days) {
    var agg = aggDays(days);
    var body = $('channelBody');
    clear(body);

    var visitorVals = CHANNELS.map(function (c) { return num(agg.dauBy[c.key]); });
    var shares = sharePercents(visitorVals);

    CHANNELS.forEach(function (c, i) {
      var tr = el('tr');
      var th = el('th');
      th.setAttribute('scope', 'row');
      th.appendChild(el('span', '', c.name));
      th.appendChild(el('span', 'ch-name-p', c.sub));
      tr.appendChild(th);

      // 방문자 = 선택 기간 그 페이지 방문자 합 (봇 0% 브라우저 JS)
      var td1 = el('td');
      td1.appendChild(el('b', '', fmt(visitorVals[i])));
      td1.appendChild(el('span', 'unit', '명'));
      tr.appendChild(td1);

      // 평균 체류 = 선택 기간 그 페이지 체류시간 평균 (초)
      var chDwell = (agg.dwellBy && agg.dwellBy[c.key]) || normDwell(null);
      var tdD = el('td');
      if (chDwell.count > 0) {
        tdD.appendChild(el('b', '', fmt(Math.round(chDwell.sumSec / chDwell.count))));
        tdD.appendChild(el('span', 'unit', '초'));
      } else {
        tdD.className = 'is-na';
        tdD.textContent = '—';
        tdD.setAttribute('title', '이 기간 체류시간 표본 없음');
      }
      tr.appendChild(tdD);

      // 비중 = 7개 페이지 방문자 합 대비
      var td3 = el('td');
      if (shares[i] === null) {
        td3.className = 'is-na';
        td3.textContent = '—';
      } else {
        td3.appendChild(el('b', '', shares[i].toFixed(1)));
        td3.appendChild(el('span', 'unit', '%'));
      }
      tr.appendChild(td3);
      body.appendChild(tr);
    });

    $('channelSub').textContent = periodPhrase(days) + ' · 페이지별 방문자';
  }

  // ── 어디서 왔나 (선택 기간 · 브라우저 기준 · 0 초과 항목만 가로 바) ──
  function refByGroups(by) {
    return REF_GROUPS.map(function (g, i) {
      var n = 0;
      g.keys.forEach(function (k) { n += num(by && by[k]); });
      return { label: g.label, n: n, i: i };
    }).filter(function (r) { return r.n > 0; })
      .sort(function (a, b) { return (b.n - a.n) || (a.i - b.i); });
  }
  function renderRefBy(days) {
    var agg = aggDays(days);
    var rows = refByGroups(agg.refBy);
    var total = refTotal(agg.refBy);
    var max = rows.length ? rows[0].n : 0;
    $('refByTag').textContent = periodPhrase(days);

    var host = $('refByBars');
    clear(host);
    if (!rows.length) {
      host.appendChild(el('p', 'ref-empty', '아직 유입 기록이 없어요'));
    } else {
      rows.forEach(function (r) {
        var row = el('div', 'ref-row');
        row.appendChild(el('span', 'ref-label', r.label));
        var track = el('span', 'ref-track');
        var fill = el('i', 'ref-fill');
        fill.style.width = (max > 0 ? Math.max(2, Math.round((r.n / max) * 100)) : 0) + '%';
        track.appendChild(fill);
        row.appendChild(track);
        var val = el('span', 'ref-val');
        val.appendChild(el('b', '', fmt(r.n)));
        val.appendChild(document.createTextNode('명 · ' + pctText(r.n, total)));
        row.appendChild(val);
        row.setAttribute('aria-label', r.label + ' ' + fmt(r.n) + '명 ' + pctText(r.n, total));
        host.appendChild(row);
      });
    }

    $('refByFoot').textContent = '앱 설치 ' + fmt(agg.pwaInstalled) + ' · 공유 ' + fmt(agg.shareClick) + ' · 애드핏/애드센스 연동 예정';
  }

  // ── AI · 봇: 상세 내역 (선택 기간 합계 · 딱 4줄) ──
  function renderBotMix(days) {
    var a = aggDays(days);
    var rows = [
      { label: 'AI가 이벤트 목록 긁어간 횟수', value: a.feed, unit: '회', cls: ' is-primary' },
      { label: '구글·네이버가 훑어간 횟수', value: a.search, unit: '회', cls: '' },
      { label: 'AI 검색 인용 수집 횟수', value: a.ai, unit: '회', cls: '' },
      { label: 'AI 답변 링크로 방문한 사람', value: a.refAi, unit: '명', cls: ' is-accent' }
    ];
    var host = $('botMixList');
    clear(host);
    rows.forEach(function (r) {
      var row = el('div', 'mix-row' + r.cls);
      row.appendChild(el('span', 'mix-label', r.label));
      var val = el('span', 'mix-val');
      val.appendChild(el('b', '', fmt(r.value)));
      val.appendChild(el('span', 'unit', r.unit));
      row.appendChild(val);
      host.appendChild(row);
    });

    // 마지막 줄 아래 — 0 초과 출처를 한국어로 짧게 (예: SKILL 6 · llms 4)
    var srcs = REF_AI_SOURCES.map(function (p, i) { return { label: p[1], n: num(a.refAiBy[p[0]]), i: i }; })
      .filter(function (r) { return r.n > 0; })
      .sort(function (x, y) { return (y.n - x.n) || (x.i - y.i); });
    if (srcs.length) {
      var line = el('p', 'mix-src');
      line.textContent = srcs.map(function (r) { return r.label + ' ' + fmt(r.n); }).join(' · ');
      host.appendChild(line);
    }

    $('botMixSub').textContent = periodPhrase(days) + ' 합계';
  }

  // ── 기간 토글 · 탭 전환 반영 ──
  function updateRangeButtons() {
    var btns = document.querySelectorAll('.seg-btn');
    Array.prototype.forEach.call(btns, function (b) {
      var r = Number(b.getAttribute('data-range'));
      b.setAttribute('aria-pressed', r === state.range ? 'true' : 'false');
    });
  }

  function renderRange() {
    if (!state.series) return;
    var days = rangeDays(state.series, state.range);
    state.rangeDays = days;
    updateRangeButtons();
    var isPeople = state.tab !== 'ai';
    $('panelPeople').hidden = !isPeople;
    $('panelAi').hidden = isPeople;
    $('tabPeople').setAttribute('aria-selected', isPeople ? 'true' : 'false');
    $('tabAi').setAttribute('aria-selected', isPeople ? 'false' : 'true');
    if (isPeople) {
      renderPeopleKpis(days);
      renderPeopleChart(days);
      renderChannelTable(days);
      renderRefBy(days);
    } else {
      renderAiKpis(days);
      renderAiChart(days);
      renderBotMix(days);
    }
  }

  function render() {
    if (!state.data) return;
    state.series = buildSeries(state.data);
    $('updatedAt').textContent = state.series.today + ' 기준 · '
      + (state.data.generatedAt ? fmtTime(state.data.generatedAt) : '방금 업데이트');
    renderRange();
  }

  function bindTabs() {
    var btns = document.querySelectorAll('.tab-btn');
    Array.prototype.forEach.call(btns, function (b) {
      b.addEventListener('click', function () {
        var t = b.getAttribute('data-tab');
        if (t !== 'people' && t !== 'ai') return;
        if (state.tab === t) return;
        state.tab = t;
        renderRange();
      });
    });
  }

  function bindRangeButtons() {
    var btns = document.querySelectorAll('.seg-btn');
    Array.prototype.forEach.call(btns, function (b) {
      b.addEventListener('click', function () {
        var r = Number(b.getAttribute('data-range'));
        if (r !== 1 && r !== 7 && r !== 30) return;
        if (state.range === r) return;
        state.range = r;
        renderRange();
      });
    });
  }

  function fetchStats(days) {
    return fetch('/api/stats?days=' + days, { cache: 'no-store', credentials: 'same-origin' })
      .then(function (res) {
        return res.json().catch(function () { return null; }).then(function (data) {
          if (!res.ok || !data || data.ok === false) {
            throw new Error((data && data.message) || ('HTTP ' + res.status));
          }
          return data;
        });
      });
  }

  function load() {
    if (state.loading) return;
    state.loading = true;
    var btn = $('refreshBtn');
    btn.classList.add('is-loading');
    btn.disabled = true;

    fetchStats(DEFAULT_RANGE)
      .then(function (data) {
        state.data = data;
        $('errorBox').hidden = true;
        render();
      })
      .catch(function (err) {
        var box = $('errorBox');
        box.textContent = '통계를 불러오지 못했어요. 잠시 후 다시 눌러 주세요.' + (err && err.message ? ' (' + err.message + ')' : '');
        box.hidden = false;
      })
      .then(function () {
        state.loading = false;
        btn.classList.remove('is-loading');
        btn.disabled = false;
      });
  }

  bindTabs();
  bindRangeButtons();
  $('refreshBtn').addEventListener('click', load);

  var resizeTimer = null;
  window.addEventListener('resize', function () {
    if (resizeTimer) clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      if (!state.series || state.range <= 1) return;
      if (state.tab === 'ai') renderAiChart(state.rangeDays);
      else renderPeopleChart(state.rangeDays);
    }, 150);
  });

  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible' && !state.loading) load();
  });

  load();
})();
</script>
</body>
</html>`;
}

// ────────────────────────────── 요청 처리 ──────────────────────────────

async function handleTitles(env, url) {
  let data = null;
  try {
    let res = null;
    const target = new URL('/events.json', url.origin).toString();
    if (env && env.ASSETS && typeof env.ASSETS.fetch === 'function') {
      res = await env.ASSETS.fetch(new Request(target, { method: 'GET' }));
    } else {
      res = await fetch(target, { headers: { accept: 'application/json' } });
    }
    if (res && res.ok) data = await res.json();
  } catch (e) {
    data = null;
  }

  const events = data && Array.isArray(data.events) ? data.events : [];
  const titles = {};
  for (const ev of events) {
    if (!ev || typeof ev !== 'object' || !ev.id) continue;
    const id = String(ev.id).slice(0, 40);
    titles[id] = {
      t: String(ev.title || '').slice(0, 120),
      o: String(ev.org || '').slice(0, 80),
    };
  }
  return jsonResponse({
    ok: true,
    updated: data && data.updated ? data.updated : null,
    count: Object.keys(titles).length,
    titles,
  }, 200);
}

function getSecret(env) {
  return env && typeof env.REPORT_KEY === 'string' ? env.REPORT_KEY.trim() : '';
}

async function handlePost(request, env, nowMs) {
  const secret = getSecret(env);
  if (!secret) {
    return htmlResponse(renderLoginPage('리포트 인증이 아직 설정되지 않았습니다. (환경변수 REPORT_KEY 없음)'), 503);
  }

  const contentType = (request.headers.get('content-type') || '').toLowerCase();
  let submitted = '';
  try {
    const raw = await request.text();
    if (raw && raw.length <= 4096) {
      if (contentType.indexOf('application/json') !== -1) {
        const body = JSON.parse(raw);
        if (body && typeof body === 'object' && typeof body.key === 'string') submitted = body.key;
      } else {
        const params = new URLSearchParams(raw);
        submitted = params.get('key') || '';
      }
    }
  } catch (e) {
    submitted = '';
  }
  submitted = submitted.trim().slice(0, MAX_SUBMITTED_LENGTH);

  if (!(await passwordMatches(secret, submitted))) {
    return htmlResponse(renderLoginPage('비밀번호가 일치하지 않습니다. 다시 입력해 주세요.'), 401);
  }

  const token = await issueAuthToken(secret, nowMs);
  return redirectResponse('/report', { 'set-cookie': [authCookieHeader(token), statsCookieHeader(token)] });
}

export async function onRequest(context) {
  const { request, env, next } = context;
  const url = new URL(request.url);
  const method = request.method.toUpperCase();

  if (method !== 'GET' && method !== 'HEAD' && method !== 'POST') {
    return new Response('Method Not Allowed', {
      status: 405,
      headers: Object.assign({}, COMMON_HEADERS, { allow: 'GET, HEAD, POST', 'content-type': 'text/plain; charset=utf-8' }),
    });
  }

  const secret = getSecret(env);
  const nowMs = Date.now();

  if (method === 'POST') {
    return handlePost(request, env, nowMs);
  }

  const token = getCookie(request, COOKIE_NAME);
  const authed = secret ? await verifyAuthToken(secret, token, nowMs) : false;

  // 로그아웃: 쿠키를 지우고 비밀번호 화면으로 돌아간다.
  if (url.searchParams.get('logout') === '1') {
    return redirectResponse('/report', { 'set-cookie': [clearCookieHeader(), clearStatsCookieHeader()] });
  }

  // 대시보드가 인기 클릭 이벤트 제목을 붙일 때 쓰는 JSON (인증 필요)
  if (url.searchParams.get('titles') === '1') {
    if (!authed) return jsonResponse({ ok: false, error: 'unauthorized' }, 401);
    return handleTitles(env, url);
  }

  if (!secret) {
    return htmlResponse(renderLoginPage('리포트 인증이 아직 설정되지 않았습니다. (환경변수 REPORT_KEY 없음)'), 503);
  }

  if (!authed) {
    return htmlResponse(renderLoginPage(''), 200);
  }

  // 기존 세션 자동 복구: 예전에 로그인해 jupjup_report_auth 만 있고 jupjup_stats_auth 가 없거나 만료된
  // 브라우저가 인증된 GET /report 를 열면, jupjup_stats_auth 쿠키(Path=/api/stats)를 새로 발급한다.
  // 그래야 대시보드의 /api/stats 요청이 인증되어 쿠팡 파트너스·TOP5·refAiBy 가 '–'로 비지 않는다.
  const extraHeaders = {};
  if (method === 'GET' || method === 'HEAD') {
    let statsToken = '';
    try {
      statsToken = getCookie(request, STATS_COOKIE_NAME);
    } catch (e) {
      statsToken = '';
    }
    const statsValid = statsToken ? await verifyAuthToken(secret, statsToken, nowMs) : false;
    if (!statsValid) {
      extraHeaders['set-cookie'] = statsCookieHeader(await issueAuthToken(secret, nowMs));
    }
  }
  return htmlResponse(renderDashboardPage(), 200, extraHeaders);
}
