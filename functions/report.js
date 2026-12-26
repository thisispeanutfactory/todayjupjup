// 오늘의 줍줍 — 비공개 성장 리포트 (/report) — Cloudflare Pages Functions
//
// 공개 저장소(thisispeanutfactory/todayjupjup)에 비밀번호 원문을 두지 않는다.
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
const SITE_URL = 'https://todayjupjup.com/';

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
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#F6F7F9">
<title>오늘의 줍줍 성장 리포트 (비공개) · 로그인</title>
<style>
  :root {
    --ground: #F6F7F9; --card: #FFFFFF; --fill: #F1F3F5; --text: #111214; --quiet: #6B7078;
    --accent: #EA7842; --accent-soft: rgb(234 120 66 / .13);
    --red: #B3261E; --red-soft: #FBEAE8; --key: #111214; --on-key: #FFFFFF; --line: rgb(17 18 20 / .08);
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --ground: #101114; --card: #1B1D22; --fill: rgb(255 255 255 / .07); --text: #F4F5F7; --quiet: #B6BAC4;
      --accent: #F08B57; --accent-soft: rgb(240 139 87 / .16);
      --red: #FF9A92; --red-soft: rgb(255 154 146 / .14); --key: #F4F5F7; --on-key: #111214; --line: rgb(255 255 255 / .09);
    }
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
  <h1>오늘의 줍줍<br>성장 리포트</h1>
  <p class="desc">비밀번호를 입력하면 최근 방문·참여·봇 추이가 열립니다.</p>
  ${errorBlock}
  <form method="post" action="/report" autocomplete="off">
    <label for="key">비밀번호</label>
    <input id="key" name="key" type="password" required autofocus autocomplete="current-password" maxlength="256" autocapitalize="off" spellcheck="false">
    <button type="submit">리포트 열기</button>
  </form>
  <p class="foot">이 페이지는 검색·AI에 노출되지 않습니다.<br><a href="${SITE_URL}">← 오늘의 줍줍으로 돌아가기</a></p>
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
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#F5F6F8">
<title>오늘의 줍줍 성장 리포트 (비공개)</title>
<style>
  :root {
    --ground: #F5F6F8;
    --card: #FFFFFF;
    --fill: #F1F3F5;
    --text: #111214;
    --quiet: #6B7280;
    --accent: #2563EB;
    --key: #111214;
    --on-key: #FFFFFF;
    --line: rgb(17 18 20 / .07);
    --grid: rgb(17 18 20 / .09);
    --red: #B3261E;
    --red-soft: #FBEAE8;
    --people: #2563EB;
    --click: #C2410C;
    --bot: #64748B;
    --agent: #7C3AED;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --ground: #0F1013;
      --card: #191B20;
      --fill: rgb(255 255 255 / .06);
      --text: #F3F4F6;
      --quiet: #9CA3AF;
      --accent: #60A5FA;
      --key: #F3F4F6;
      --on-key: #111214;
      --line: rgb(255 255 255 / .08);
      --grid: rgb(255 255 255 / .10);
      --red: #FCA5A5;
      --red-soft: rgb(239 68 68 / .14);
      --people: #60A5FA;
      --click: #FB923C;
      --bot: #94A3B8;
      --agent: #A78BFA;
    }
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
    padding: max(20px, env(safe-area-inset-top)) 18px calc(36px + env(safe-area-inset-bottom));
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 0 2px 4px;
  }
  .head-title { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  h1 { font-size: 21px; font-weight: 800; letter-spacing: -0.025em; line-height: 1.25; }
  .updated { font-size: 12.5px; color: var(--quiet); }

  .head-actions { display: flex; align-items: center; gap: 4px; flex: none; }
  .logout-link {
    font-size: 12px; font-weight: 600; color: var(--quiet);
    text-decoration: none; padding: 8px 6px; white-space: nowrap;
  }
  .logout-link:active { opacity: .6; }

  .icon-btn {
    width: 44px; height: 44px; flex: none;
    display: inline-flex; align-items: center; justify-content: center;
    border: 0; border-radius: 50%;
    background: var(--card); color: var(--text);
    cursor: pointer;
    transition: transform 120ms ease-out;
  }
  .icon-btn:active { transform: scale(.94); }
  .icon-btn svg { width: 18px; height: 18px; }
  .icon-btn.is-loading svg { animation: spin 750ms linear infinite; }
  @keyframes spin { to { transform: rotate(-360deg); } }

  .error {
    background: var(--red-soft); color: var(--red);
    border-radius: 14px; padding: 12px 14px;
    font-size: 13px; font-weight: 600;
  }

  /* 핵심 지표 2×2 + 평균 체류시간 */
  .kpis {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }
  .kpi {
    background: var(--card);
    border-radius: 20px;
    padding: 16px 16px 14px;
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-width: 0;
  }
  .kpi-label {
    display: flex; align-items: center; gap: 5px;
    font-size: 12.5px; font-weight: 600; color: var(--quiet);
    white-space: nowrap;
  }
  .kpi-emoji { font-size: 14px; line-height: 1; }
  .kpi-num {
    display: flex; align-items: baseline; gap: 3px;
    margin-top: 5px;
    font-size: 32px; font-weight: 800; line-height: 1.05; letter-spacing: -0.03em;
  }
  .kpi-num .unit { font-size: 14px; font-weight: 600; color: var(--quiet); letter-spacing: 0; }
  .kpi-people .kpi-num { color: var(--people); }
  .kpi-click .kpi-num { color: var(--click); }
  .kpi-bot .kpi-num { color: var(--bot); }
  .kpi-feed .kpi-num { color: var(--text); }
  .kpi-dwell { grid-column: 1 / -1; flex-direction: row; align-items: center; justify-content: space-between; gap: 12px; }
  .kpi-dwell .kpi-left { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .kpi-dwell .kpi-num { margin-top: 0; font-size: 28px; color: var(--text); white-space: nowrap; }
  .kpi-dwell .kpi-sub { margin-top: 0; }
  .kpi-delta { font-size: 12px; font-weight: 600; color: var(--text); margin-top: 4px; }
  .kpi-sub { font-size: 11.5px; color: var(--quiet); line-height: 1.4; }

  /* 🤖 AI 지표 4분리 — 서로 다른 측정값을 합치지 않고 한 줄씩 따로 표시 */
  .ai-split-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .ai-split-item { display: flex; flex-direction: column; gap: 2px; padding: 11px 0; border-top: 1px solid var(--line); min-width: 0; }
  .ai-split-item:first-child { border-top: 0; padding-top: 2px; }
  .ai-split-item:last-child { padding-bottom: 2px; }
  .ai-split-top { display: flex; align-items: baseline; justify-content: space-between; gap: 4px 10px; flex-wrap: wrap; }
  .ai-split-label { font-size: 13px; font-weight: 700; color: var(--text); }
  .ai-split-num { font-size: 12.5px; color: var(--quiet); white-space: nowrap; }
  .ai-split-num b { font-size: 15px; font-weight: 800; color: var(--text); margin: 0 1px; }
  .ai-split-desc { font-size: 11.5px; color: var(--quiet); line-height: 1.45; }
  .ai-ref-by { display: flex; flex-wrap: wrap; align-items: center; gap: 5px 5px; margin-top: 4px; }
  .ai-ref-prefix { font-size: 11px; font-weight: 600; color: var(--quiet); margin-right: 1px; white-space: nowrap; }
  .ai-ref-chip {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 3px 8px; border-radius: 999px;
    background: var(--fill); color: var(--quiet);
    font-size: 11px; font-weight: 600; line-height: 1.25; white-space: nowrap;
  }
  .ai-ref-chip b { font-weight: 800; color: var(--quiet); }
  .ai-ref-chip.is-on { background: rgb(37 99 235 / .10); color: var(--accent); }
  .ai-ref-chip.is-on b { color: var(--accent); }
  .ai-ref-empty { font-size: 11.5px; color: var(--quiet); }
  @media (prefers-color-scheme: dark) {
    .ai-ref-chip.is-on { background: rgb(96 165 250 / .16); }
  }

  .card {
    background: var(--card);
    border-radius: 20px;
    padding: 18px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    min-width: 0;
  }
  .card-head {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 10px;
  }
  h2 { font-size: 15.5px; font-weight: 700; letter-spacing: -0.015em; line-height: 1.3; }
  .sub-note { font-size: 12px; color: var(--quiet); margin-top: 2px; }

  /* 일별 / 누적 토글 */
  .seg {
    display: inline-flex; flex: none;
    background: var(--fill);
    border-radius: 12px;
    padding: 3px;
    gap: 2px;
  }
  .seg-btn {
    min-height: 44px; min-width: 48px;
    padding: 0 12px;
    border: 0; border-radius: 9px;
    background: transparent; color: var(--quiet);
    font: inherit; font-size: 12.5px; font-weight: 700;
    cursor: pointer;
    transition: background 120ms ease-out, color 120ms ease-out;
  }
  .seg-btn[aria-pressed="true"] { background: var(--card); color: var(--text); box-shadow: 0 1px 3px rgb(0 0 0 / .10); }
  .seg-btn:active { transform: scale(.97); }

  .legend { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 11.5px; color: var(--quiet); }
  .legend span { display: inline-flex; align-items: center; gap: 5px; }
  .legend i { width: 8px; height: 8px; border-radius: 2px; display: inline-block; }
  .legend .dot-people { background: var(--people); }
  .legend .dot-click { background: var(--click); }
  .legend .dot-bot { background: var(--bot); }
  .legend .dot-agent { background: var(--agent); }

  .chart { width: 100%; min-width: 0; min-height: 150px; }

  .chart-svg { display: block; width: 100%; height: auto; }
  .chart-svg text { font-family: inherit; font-size: 10px; fill: var(--quiet); }
  .chart-svg .gridline { stroke: var(--grid); stroke-width: 1; }
  .chart-svg .area-people { fill: var(--people); opacity: .12; }
  .chart-svg .line-people { fill: none; stroke: var(--people); stroke-width: 2.5; stroke-linejoin: round; stroke-linecap: round; }
  .chart-svg .line-click { fill: none; stroke: var(--click); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
  .chart-svg .line-bot { fill: none; stroke: var(--bot); stroke-width: 2; stroke-dasharray: 4 4; stroke-linejoin: round; stroke-linecap: round; }
  .chart-svg .line-agent { fill: none; stroke: var(--agent); stroke-width: 2; stroke-dasharray: 4 4; stroke-linejoin: round; stroke-linecap: round; }
  .chart-svg .sel-guide { stroke: var(--quiet); stroke-width: 1; stroke-dasharray: 2 3; opacity: .55; }
  .chart-svg .dot-people { fill: var(--people); stroke: var(--card); stroke-width: 2; }
  .chart-svg .dot-click { fill: var(--click); stroke: var(--card); stroke-width: 2; }
  .chart-svg .dot-bot { fill: var(--bot); stroke: var(--card); stroke-width: 2; }
  .chart-svg .dot-agent { fill: var(--agent); stroke: var(--card); stroke-width: 2; }

  /* 일별 막대 */
  .bars {
    display: grid;
    grid-template-columns: repeat(14, minmax(0, 1fr));
    gap: 2px;
    align-items: end;
    padding-top: 4px;
  }
  .bar-col { display: flex; flex-direction: column; align-items: center; gap: 5px; min-width: 0; }
  .bar-plot {
    width: 100%; height: 128px;
    display: flex; align-items: flex-end; justify-content: center; gap: 2px;
    padding: 4px 1px 0;
    border-radius: 8px 8px 0 0;
  }
  .bar-col.is-selected .bar-plot { background: var(--fill); }
  .bar {
    display: block; flex: none;
    border-radius: 3px 3px 0 0;
    transition: opacity 120ms ease-out;
  }
  .bar-people { width: 32%; background: var(--people); }
  .bar-click { width: 20%; background: var(--click); }
  .bar-bot { width: 20%; background: var(--bot); }
  .bar-agent { width: 20%; background: var(--agent); }
  .bar.zero { height: 2px !important; opacity: .2; }
  .bar-x {
    font-size: 10.5px; color: var(--quiet);
    padding-bottom: 2px; white-space: nowrap;
  }
  .bar-col.is-today .bar-x,
  .bar-col.is-selected .bar-x { color: var(--text); font-weight: 700; }

  /* 날짜 선택 스트립 */
  .day-strip {
    display: flex;
    gap: 6px;
    overflow-x: auto;
    padding: 2px 2px 4px;
    scrollbar-width: none;
    -webkit-overflow-scrolling: touch;
    min-width: 0;
    scroll-snap-type: x proximity;
  }
  .day-strip::-webkit-scrollbar { display: none; }
  .day-chip {
    flex: 0 0 auto;
    min-width: 48px;
    min-height: 48px;
    padding: 4px 8px;
    border: 0;
    border-radius: 12px;
    background: var(--fill);
    color: var(--quiet);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 1px;
    font: inherit;
    cursor: pointer;
    scroll-snap-align: center;
    transition: transform 120ms ease-out, background 120ms ease-out;
  }
  .day-chip:active { transform: scale(.96); }
  .day-chip[aria-pressed="true"] { background: var(--key); color: var(--on-key); }
  .day-chip-md { font-size: 12px; font-weight: 700; }
  .day-chip-dow { font-size: 10.5px; opacity: .85; }
  .day-chip.is-today .day-chip-md { font-weight: 800; }

  .day-summary {
    background: var(--fill);
    border-radius: 14px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .ds-head { font-size: 12.5px; color: var(--quiet); }
  .ds-head b { color: var(--text); font-weight: 700; }
  .ds-grid { display: flex; flex-wrap: wrap; gap: 6px 14px; }
  .ds-item { display: inline-flex; align-items: baseline; gap: 4px; font-size: 11.5px; color: var(--quiet); white-space: nowrap; }
  .ds-item b { color: var(--text); font-size: 13px; font-weight: 700; }

  /* 🛍️ 쿠팡 파트너스 전환 리포트 */
  .partner-periods { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
  .partner-period { background: var(--fill); border-radius: 14px; padding: 14px 14px 12px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .partner-period-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .partner-period-label { font-size: 12.5px; font-weight: 700; color: var(--quiet); }
  .partner-period-date { font-size: 11.5px; color: var(--quiet); }
  .partner-main { display: flex; flex-direction: column; gap: 1px; }
  .partner-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .partner-block { padding: 10px 12px !important; gap: 6px !important; border-radius: 12px !important; }
  .partner-main-label { font-size: 11px; font-weight: 600; color: var(--quiet); }
  .partner-main-num { font-size: 20px; font-weight: 800; letter-spacing: -0.02em; line-height: 1.15; color: var(--click); }
  .partner-substats { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 5px; }
  .partner-substat { background: var(--card); border-radius: 8px; padding: 5px 7px; display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .partner-substat-label { font-size: 10px; font-weight: 600; color: var(--quiet); white-space: nowrap; }
  .partner-substat b { font-size: 13px; font-weight: 800; letter-spacing: -0.02em; }
  .partner-counts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 6px; }
  .partner-count { display: flex; align-items: baseline; justify-content: space-between; gap: 4px; min-width: 0; }
  .partner-count span { font-size: 10px; font-weight: 600; color: var(--quiet); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .partner-count b { font-size: 12px; font-weight: 700; }
  .partner-note { font-size: 11px; color: var(--quiet); line-height: 1.4; margin: 0; }

  /* 많이 클릭한 이벤트 Top 5 */
  .top-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .top-item {
    display: flex; align-items: center; gap: 10px;
    padding: 11px 0;
    border-top: 1px solid var(--line);
  }
  .top-item:first-child { border-top: 0; padding-top: 2px; }
  .top-rank { flex: none; width: 18px; text-align: center; font-size: 12.5px; font-weight: 700; color: var(--quiet); }
  .top-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
  .top-title { font-size: 13.5px; font-weight: 600; line-height: 1.35; overflow-wrap: break-word; }
  .top-org { font-size: 11.5px; color: var(--quiet); overflow-wrap: break-word; }
  .top-count { flex: none; font-size: 13px; font-weight: 700; color: var(--click); }
  .top-empty { font-size: 12.5px; color: var(--quiet); line-height: 1.55; padding: 2px 0 4px; list-style: none; }

  .footer-links {
    padding: 2px 4px 0;
    text-align: center;
    font-size: 12px;
    color: var(--quiet);
  }
  .footer-links a { color: var(--quiet); text-decoration: underline; text-underline-offset: 2px; }

  /* 서비스별 구역 라벨 — 오늘의 줍줍 (메인) · 콘텐츠 (맛집 · 이슈 · 검색어 · 카페) · 유입 · 기기 · 앱 */
  .group { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .group-label {
    display: flex; align-items: center; gap: 8px;
    margin: 8px 2px -4px;
    font-size: 12px; font-weight: 700; color: var(--quiet);
    letter-spacing: -0.005em; line-height: 1.3;
  }
  .group-label::after { content: ''; flex: 1; height: 1px; background: var(--line); }

  /* 📰 콘텐츠 — 맛집 · 이슈 · 검색어 · 카페 (데스크톱 2×2 grid, 모바일 1열) */
  .content-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
  .content-grid .card { padding: 15px 16px; gap: 8px; }
  .content-grid .ai-split-item { border-top: 0; padding: 2px 0 4px; }

  /* 🧭 유입 · 기기 · 앱 — 얇은 초경량 카드 */
  .card-lite { padding: 13px 16px; border-radius: 16px; gap: 6px; }
  .card-lite h2 { font-size: 13.5px; line-height: 1.3; }
  .lite-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .lite-tag { flex: none; font-size: 10.5px; color: var(--quiet); white-space: nowrap; }
  .lite-line { font-size: 13px; color: var(--quiet); line-height: 1.45; }
  .lite-line b { color: var(--text); font-weight: 700; }
  .lite-sub { font-size: 11.5px; color: var(--quiet); line-height: 1.45; }
  .card-lite .ai-ref-by { margin-top: 0; }
  .gap-note { background: var(--fill); border-radius: 12px; padding: 9px 12px; font-size: 11.5px; color: var(--quiet); line-height: 1.5; }
  .gap-note b { color: var(--text); font-weight: 700; }

  @media (min-width: 760px) {
    .wrap { max-width: 640px; padding-top: 28px; gap: 16px; }
    .kpi-num { font-size: 36px; }
    .bar-plot { height: 150px; }
    .partner-main-num { font-size: 22px; }
    .partner-counts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .content-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
</style>
</head>
<body>
<main class="wrap">

  <header class="head">
    <div class="head-title">
      <h1>오늘의 줍줍 성장 리포트</h1>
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

  <p class="error" id="errorBox" role="alert" hidden></p>

  <p class="group-label" id="groupMain">🎁 오늘의 줍줍 (메인)</p>
  <div class="group" aria-labelledby="groupMain">

  <section class="kpis" aria-label="오늘 핵심 지표">
    <article class="kpi kpi-people">
      <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">👤</span>사람 방문 (전체 DAU)</p>
      <p class="kpi-num"><span id="kpiPeople">–</span><span class="unit">명</span></p>
      <p class="kpi-delta" id="kpiPeopleDelta">어제 –</p>
      <p class="kpi-sub" id="kpiPeopleSub">어제 –명 · 누적 –명</p>
    </article>

    <article class="kpi kpi-click">
      <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">🎯</span>참여 클릭</p>
      <p class="kpi-num"><span id="kpiClicks">–</span><span class="unit">회</span></p>
      <p class="kpi-delta">진짜 사람 행동</p>
      <p class="kpi-sub" id="kpiClicksSub">어제 –회 · 누적 –회</p>
    </article>

    <article class="kpi kpi-bot">
      <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">🤖</span>AI 검색 인용 수집 · 검색 크롤러</p>
      <p class="kpi-num"><span id="kpiBots">–</span><span class="unit">건</span></p>
      <p class="kpi-delta" id="kpiBotsSplit">AI 인용 수집 – · 검색 –</p>
      <p class="kpi-sub" id="kpiBotsSub">누적 –건</p>
    </article>

    <article class="kpi kpi-feed">
      <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">📡</span>개인 AI 자동 조회 (비서 · 추정)</p>
      <p class="kpi-num"><span id="kpiFeed">–</span><span class="unit">회</span></p>
      <p class="kpi-delta">화면 없이 /events.json만 호출한 추정</p>
      <p class="kpi-sub" id="kpiFeedSub">어제 –회 · 누적 –회</p>
      <p class="kpi-sub" id="kpiFeedUniq">고유 출처(추정): 오늘 –곳</p>
    </article>

    <article class="kpi kpi-dwell">
      <div class="kpi-left">
        <p class="kpi-label"><span class="kpi-emoji" aria-hidden="true">⏱️</span>평균 체류시간</p>
        <p class="kpi-sub" id="kpiDwellSub">오늘 표본 –회</p>
      </div>
      <p class="kpi-num"><span id="kpiDwell">–</span></p>
    </article>
  </section>

  <p class="gap-note" id="gapNote" hidden>참고: 12/27 수치는 새벽 공백 구간(01:19~07:45) Cloudflare 실측·추정 보정치 포함 (DAU +25 추정 · 클릭 +142 · 에이전트 호출 +2,700 · 이슈 +241 · 실검 +229 · 카페 +229 · 맛집 +225, 원본 KV 미변경)</p>

  <section class="card card-lite" aria-labelledby="dauByHeading">
    <div class="lite-head">
      <h2 id="dauByHeading">📊 채널별 DAU</h2>
      <span class="lite-tag">브라우저당 KST 하루 1회</span>
    </div>
    <p class="lite-line" id="dauByToday">오늘 –</p>
    <div class="ai-ref-by" id="dauByChips" aria-label="채널별 DAU 오늘 · 14일"><span class="ai-ref-empty">–</span></div>
    <p class="lite-sub">전체 DAU(사람 방문) = 채널을 가리지 않은 브라우저 수 · 채널별 DAU = 그 채널 페이지를 오늘 처음 연 브라우저 수 (메인 · TOP 10 · 맛집 · 이슈 · 실검 · 카페 · 상세 · 기타)</p>
  </section>

  <section class="card ai-split" aria-labelledby="aiSplitHeading">
    <div class="card-head">
      <div>
        <h2 id="aiSplitHeading">🤖 AI 지표 4분리</h2>
        <p class="sub-note">측정 방식이 서로 달라 합치지 않고 따로 표시합니다 · 오늘 / 최근 14일</p>
      </div>
    </div>
    <ul class="ai-split-list">
      <li class="ai-split-item">
        <div class="ai-split-top">
          <span class="ai-split-label">AI 검색 인용 수집 (AEO · 본사)</span>
          <span class="ai-split-num">오늘 <b id="aiSplitBotToday">–</b>건 · 최근 14일 <b id="aiSplitBot14">–</b>건</span>
        </div>
        <p class="ai-split-desc">User-Agent로 구분한 AI 크롤러 요청 (GPTBot·OAI-SearchBot·ChatGPT-User·ClaudeBot 등)</p>
      </li>
      <li class="ai-split-item">
        <div class="ai-split-top">
          <span class="ai-split-label">개인 AI 자동 조회 (비서 · 추정)</span>
          <span class="ai-split-num">오늘 <b id="aiSplitFeedToday">–</b>회 · 최근 14일 <b id="aiSplitFeed14">–</b>회</span>
        </div>
        <p class="ai-split-desc">화면 없이 /events.json만 호출한 요청 추정 (events.json 일반 요청 − 메인 일반 요청)</p>
        <p class="ai-split-desc" id="aiSplitFeedUniq">고유 출처(추정): 오늘 –곳 · 공용·클라우드 IP는 1곳으로 묶여 실제와 다를 수 있어요</p>
      </li>
      <li class="ai-split-item">
        <div class="ai-split-top">
          <span class="ai-split-label">자동응모 명령어 복사</span>
          <span class="ai-split-num">오늘 <b id="aiSplitCopyToday">–</b>회 · 최근 14일 <b id="aiSplitCopy14">–</b>회</span>
        </div>
        <p class="ai-split-desc">메인 화면의 '자동응모 명령어 복사' 버튼을 누른 횟수 (clicks·partner와 분리된 별도 카운터)</p>
      </li>
      <li class="ai-split-item">
        <div class="ai-split-top">
          <span class="ai-split-label">🤖 AI 인용 유입 (?ref=ai)</span>
          <span class="ai-split-num">오늘 <b id="aiSplitRefToday">–</b>명 · 최근 14일 <b id="aiSplitRef14">–</b>명</span>
        </div>
        <p class="ai-split-desc">AI 답변의 ?ref=ai · ?ref=llms · ?ref=skill 인용 링크나 ChatGPT·Perplexity 등 AI 서비스에서 들어온 사람 페이지 방문 (쿠키·IP 저장 없음, AI·검색 봇 제외)</p>
        <div class="ai-ref-by" id="aiSplitRefBy" aria-label="AI 인용 유입 출처별"><span class="ai-ref-empty">–</span></div>
      </li>
    </ul>
  </section>

  <section class="card" aria-labelledby="chartHeading">
    <div class="card-head">
      <div>
        <h2 id="chartHeading">최근 14일 성장 추이</h2>
        <p class="sub-note" id="chartNote">날짜를 누르면 그날 수치가 아래에 표시돼요</p>
      </div>
      <div class="seg" role="group" aria-label="차트 보기 방식">
        <button class="seg-btn" id="viewDaily" type="button" data-view="daily" aria-pressed="true">일별</button>
        <button class="seg-btn" id="viewCum" type="button" data-view="cum" aria-pressed="false">누적</button>
      </div>
    </div>

    <div class="legend" aria-hidden="true">
      <span><i class="dot-people"></i>사람 방문</span>
      <span><i class="dot-click"></i>참여 클릭</span>
      <span><i class="dot-agent"></i>에이전트 호출 (개인 AI 자동 조회)</span>
    </div>

    <div class="chart" id="chart" aria-label="성장 추이 그래프"></div>

    <div class="day-strip" id="dayStrip" role="group" aria-label="날짜 선택"></div>

    <div class="day-summary" id="daySummary" aria-live="polite">불러오는 중…</div>
  </section>

  <section class="card partner-report" aria-labelledby="partnerHeading">
    <div class="card-head">
      <div>
        <h2 id="partnerHeading">🛍️ 쿠팡 파트너스 전환 리포트</h2>
        <p class="sub-note">종합 쿠팡 전환율 = (인피드 클릭 + 팝업 골드박스 클릭) ÷ 사람 방문(DAU)</p>
      </div>
    </div>
    <div class="partner-periods">
      <article class="partner-period" aria-label="오늘 쿠팡 파트너스 전환">
        <div class="partner-period-head">
          <span class="partner-period-label">오늘</span>
          <span class="partner-period-date" id="partnerTodayDate">–</span>
        </div>
        <div class="partner-main">
          <span class="partner-main-label">종합 쿠팡 전환율</span>
          <span class="partner-main-num" id="partnerTodayConv">–</span>
        </div>
        <div class="partner-substats">
          <div class="partner-substat"><span class="partner-substat-label">팝업 전환율</span><b id="partnerTodayModalConv">–</b></div>
          <div class="partner-substat"><span class="partner-substat-label">팝업 닫기율</span><b id="partnerTodayModalClose">–</b></div>
        </div>
        <div class="partner-counts">
          <div class="partner-count"><span>인피드 클릭</span><b id="partnerTodayInfeed">–</b></div>
          <div class="partner-count"><span>팝업 노출</span><b id="partnerTodayShow">–</b></div>
          <div class="partner-count"><span>팝업 골드박스 클릭</span><b id="partnerTodayCta">–</b></div>
          <div class="partner-count"><span>팝업 닫기</span><b id="partnerTodayClose">–</b></div>
        </div>
      </article>
      <article class="partner-period" aria-label="최근 30일 쿠팡 파트너스 전환">
        <div class="partner-period-head">
          <span class="partner-period-label">최근 30일</span>
          <span class="partner-period-date" id="partner30Date">–</span>
        </div>
        <div class="partner-main">
          <span class="partner-main-label">종합 쿠팡 전환율</span>
          <span class="partner-main-num" id="partner30Conv">–</span>
        </div>
        <div class="partner-substats">
          <div class="partner-substat"><span class="partner-substat-label">팝업 전환율</span><b id="partner30ModalConv">–</b></div>
          <div class="partner-substat"><span class="partner-substat-label">팝업 닫기율</span><b id="partner30ModalClose">–</b></div>
        </div>
        <div class="partner-counts">
          <div class="partner-count"><span>인피드 클릭</span><b id="partner30Infeed">–</b></div>
          <div class="partner-count"><span>팝업 노출</span><b id="partner30Show">–</b></div>
          <div class="partner-count"><span>팝업 골드박스 클릭</span><b id="partner30Cta">–</b></div>
          <div class="partner-count"><span>팝업 닫기</span><b id="partner30Close">–</b></div>
        </div>
      </article>
    </div>
    <p class="partner-note">팝업 전환율 = 팝업 골드박스 클릭 ÷ 팝업 노출 · 팝업 닫기율 = 팝업 닫기 ÷ 팝업 노출 · 분모가 0인 비율은 —로 표시됩니다.</p>
  </section>
  </div>

  <p class="group-label" id="groupContent">📰 콘텐츠 (맛집 · 이슈 · 검색어 · 카페)</p>
  <div class="group content-grid" aria-labelledby="groupContent">

  <section class="card food-report" aria-labelledby="foodHeading">
    <div class="card-head">
      <div>
        <h2 id="foodHeading">🍜 오늘의 맛집 (/food/)</h2>
        <p class="sub-note">유입 = /food/ HTML 방문 · 전환 = 하단 '기프티콘 이벤트 보러 가기'(/?ref=food) 클릭</p>
      </div>
    </div>
    <ul class="ai-split-list">
      <li class="ai-split-item">
        <div class="ai-split-top">
          <span class="ai-split-label">오늘 유입 · 하단 버튼 전환 · 전환율</span>
          <span class="ai-split-num"><b id="foodViewsToday">–</b>명 → <b id="foodCtaToday">–</b>회 · 전환율 <b id="foodConvToday">–</b></span>
        </div>
        <p class="ai-split-desc" id="foodReport14">최근 14일 유입 –명 · 전환 –회 · 전환율 –</p>
      </li>
    </ul>
  </section>

  <section class="card food-report" aria-labelledby="issueHeading">
    <div class="card-head">
      <div>
        <h2 id="issueHeading">🔥 실시간 이슈 (/issue/)</h2>
        <p class="sub-note">유입 = /issue/ HTML 방문 · 전환 = 하단 '기프티콘 이벤트 보러 가기'(/?ref=issue) 클릭</p>
      </div>
    </div>
    <ul class="ai-split-list">
      <li class="ai-split-item">
        <div class="ai-split-top">
          <span class="ai-split-label">오늘 유입 · 하단 버튼 전환 · 전환율</span>
          <span class="ai-split-num"><b id="issueViewsToday">–</b>명 → <b id="issueCtaToday">–</b>회 · 전환율 <b id="issueConvToday">–</b></span>
        </div>
        <p class="ai-split-desc" id="issueReport14">최근 14일 유입 –명 · 전환 –회 · 전환율 –</p>
      </li>
    </ul>
  </section>

  <section class="card food-report" aria-labelledby="trendHeading">
    <div class="card-head">
      <div>
        <h2 id="trendHeading">🔎 실시간 검색어 (/trend/)</h2>
        <p class="sub-note">유입 = /trend/ HTML 방문 · 전환 = 하단 '기프티콘 이벤트 보러 가기'(/?ref=trend) 클릭</p>
      </div>
    </div>
    <ul class="ai-split-list">
      <li class="ai-split-item">
        <div class="ai-split-top">
          <span class="ai-split-label">오늘 유입 · 하단 버튼 전환 · 전환율</span>
          <span class="ai-split-num"><b id="trendViewsToday">–</b>명 → <b id="trendCtaToday">–</b>회 · 전환율 <b id="trendConvToday">–</b></span>
        </div>
        <p class="ai-split-desc" id="trendReport14">최근 14일 유입 –명 · 전환 –회 · 전환율 –</p>
      </li>
    </ul>
  </section>

  <section class="card food-report" aria-labelledby="cafeHeading">
    <div class="card-head">
      <div>
        <h2 id="cafeHeading">☕ 오늘의 카페·빵집 (/cafe/)</h2>
        <p class="sub-note">유입 = /cafe/ HTML 방문 · 전환 = 하단 '기프티콘 이벤트 보러 가기'(/?ref=cafe) 클릭</p>
      </div>
    </div>
    <ul class="ai-split-list">
      <li class="ai-split-item">
        <div class="ai-split-top">
          <span class="ai-split-label">오늘 유입 · 하단 버튼 전환 · 전환율</span>
          <span class="ai-split-num"><b id="cafeViewsToday">–</b>명 → <b id="cafeCtaToday">–</b>회 · 전환율 <b id="cafeConvToday">–</b></span>
        </div>
        <p class="ai-split-desc" id="cafeReport14">최근 14일 유입 –명 · 전환 –회 · 전환율 –</p>
      </li>
    </ul>
  </section>
  </div>

  <p class="group-label" id="groupTraffic">🧭 유입 · 앱</p>
  <div class="group" aria-labelledby="groupTraffic">

  <section class="card card-lite" aria-labelledby="refByHeading">
    <h2 id="refByHeading">🧭 유입 채널</h2>
    <p class="lite-line" id="refByToday">오늘 –</p>
    <div class="ai-ref-by" id="refByChips" aria-label="최근 14일 유입 채널별"><span class="ai-ref-empty">–</span></div>
    <p class="lite-sub">진짜 브라우저가 오늘 처음 연 첫 페이지의 Referer 기준 · 직접 = 북마크·주소 입력·앱 실행·메신저 복붙 (Referer 없음) · 사이트 내부 이동 제외</p>
  </section>

  <section class="card card-lite" aria-labelledby="pwaHeading">
    <div class="lite-head">
      <h2 id="pwaHeading">📲 앱 설치 · 공유</h2>
      <span class="lite-tag">appinstalled · 안드로이드·PC</span>
    </div>
    <p class="lite-line">오늘 <b id="pwaClickToday">–</b> 클릭 → <b id="pwaInstalledToday">–</b> 설치 · 설치율 <b id="pwaConvToday">–</b> · 방문자 대비 <b id="pwaVisitConvToday">–</b></p>
    <p class="lite-sub" id="pwaReport14">최근 14일 클릭 – → 설치 – · 설치율 – · 방문자 대비 –</p>
    <p class="lite-sub" id="shareReport14">🔗 공유 클릭 오늘 –회 · 최근 14일 –회</p>
  </section>
  </div>

  <p class="footer-links">
    <a href="${CF_ANALYTICS_URL}" target="_blank" rel="noopener noreferrer">Cloudflare Web Analytics</a>
    <span aria-hidden="true">·</span>
    <a href="${SITE_URL}" target="_blank" rel="noopener noreferrer">오늘의 줍줍</a>
  </p>

</main>

<script>
(function () {
  'use strict';

  var KST = 9 * 60 * 60 * 1000;
  var DOW = '일월화수목금토';
  var RANGE = 14;
  var RANGE_PARTNER30 = 30;
  var state = { data: null, data30: null, titles: {}, series: null, view: 'daily', selected: null, loading: false };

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
  // AI 인용 유입 출처별(refAiBy) — _middleware.js의 REF_AI_BY_KEYS와 같은 순서·표시 이름
  var REF_AI_SOURCES = [
    ['chatgpt', 'ChatGPT'], ['perplexity', 'Perplexity'], ['claude', 'Claude'], ['gemini', 'Gemini'],
    ['copilot', 'Copilot'], ['pickle', 'Pickle'], ['skill', 'SKILL'], ['llms', 'llms'], ['ai_unknown', '미분류']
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
  function sumRefAiBy(by) {
    var s = 0;
    REF_AI_SOURCES.forEach(function (p) { s += num(by && by[p[0]]); });
    return s;
  }
  // 🧭 유입 채널(refBy) — _middleware.js의 REF_BY_KEYS와 같은 순서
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
  function sumRefBy(by) {
    var s = 0;
    REF_BY_SOURCES.forEach(function (p) { s += num(by && by[p[0]]); });
    return s;
  }
  // 📊 채널별 DAU(dauBy) — _middleware.js의 DAU_CHANNEL_KEYS와 같은 순서·표시 이름
  var DAU_CHANNELS = [
    ['main', '메인'], ['hot', 'TOP 10'], ['food', '맛집'], ['issue', '이슈'],
    ['trend', '실검'], ['cafe', '카페'], ['detail', '상세'], ['other', '기타']
  ];
  function normDauBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    DAU_CHANNELS.forEach(function (p) { out[p[0]] = Math.max(0, Math.floor(num(src[p[0]]))); });
    return out;
  }
  function addDauBy(target, src) {
    DAU_CHANNELS.forEach(function (p) { target[p[0]] += num(src && src[p[0]]); });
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
  function fmtDwell(sec) {
    var s = num(sec);
    if (s <= 0) return '-';
    if (s < 60) return Math.round(s) + '초';
    var m = Math.floor(s / 60);
    var r = Math.round(s - m * 60);
    if (r === 60) { m += 1; r = 0; }
    return m + '분' + (r ? ' ' + r + '초' : '');
  }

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
    var clicked = {};
    if (d.clicked && typeof d.clicked === 'object') {
      Object.keys(d.clicked).forEach(function (id) {
        var n = num(d.clicked[id]);
        if (n > 0) clicked[id] = n;
      });
    }
    return {
      date: date,
      dau: num(t.dau),
      clicks: num(t.clicks),
      ai: ai,
      search: search,
      bots: ai + search,
      all: num(t.all),
      feed: feed,
      clicked: clicked,
      partner: normPartner(d.partner),
      dwell: normDwell(d.dwell),
      aiPromptCopy: num(d.aiPromptCopy),
      refAi: num(d.refAi),
      refAiBy: normRefAiBy(d.refAiBy),
      foodViews: num(d.foodViews),
      foodCta: num(d.foodCta),
      issueViews: num(d.issueViews),
      issueCta: num(d.issueCta),
      trendViews: num(d.trendViews),
      trendCta: num(d.trendCta),
      cafeViews: num(d.cafeViews),
      cafeCta: num(d.cafeCta),
      pwaClick: num(d.pwaClick),
      pwaInstalled: num(d.pwaInstalled),
      shareClick: num(d.shareClick),
      refBy: normRefBy(d.refBy),
      dauBy: normDauBy(d.dauBy),
      agentUniques: num(d.agentUniques)
    };
  }

  function buildSeries(data) {
    var today = data.today || new Date(Date.now() + KST).toISOString().slice(0, 10);
    var map = {};
    (data.days || []).forEach(function (d) { if (d && d.date) map[d.date] = d; });
    if (!map[today] && data.todaySummary) map[today] = data.todaySummary;
    var days = [];
    for (var i = RANGE - 1; i >= 0; i--) {
      var date = addDays(today, -i);
      var row = normDay(date, map[date]);
      if (date === '2026-12-27') {
        // 새벽 공백 구간(01:19~07:45) Cloudflare Analytics 실측·추정 보정 (화면 비교용, 원본 KV 미변경)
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
    var c = { dau: 0, clicks: 0, bots: 0, feed: 0, partner: normPartner(null), aiPromptCopy: 0, refAi: 0, foodViews: 0, foodCta: 0, issueViews: 0, issueCta: 0, trendViews: 0, trendCta: 0, cafeViews: 0, cafeCta: 0, pwaClick: 0, pwaInstalled: 0, shareClick: 0 };
    days.forEach(function (d) {
      c.dau += d.dau; c.clicks += d.clicks; c.bots += d.bots; c.feed += d.feed;
      addPartner(c.partner, d.partner);
      c.aiPromptCopy += d.aiPromptCopy;
      c.refAi += d.refAi;
      c.foodViews += d.foodViews;
      c.foodCta += d.foodCta;
      c.issueViews += d.issueViews;
      c.issueCta += d.issueCta;
      c.trendViews += d.trendViews;
      c.trendCta += d.trendCta;
      c.cafeViews += d.cafeViews;
      c.cafeCta += d.cafeCta;
      c.pwaClick += d.pwaClick;
      c.pwaInstalled += d.pwaInstalled;
      c.shareClick += d.shareClick;
      d.cumDau = c.dau; d.cumClicks = c.clicks; d.cumBots = c.bots; d.cumFeed = c.feed;
    });
    return { today: today, days: days, total: c };
  }

  function deltaText(cur, prev) {
    if (prev === 0) return cur === 0 ? '어제와 같음 (0명)' : '어제 0명 → 오늘 처음 기록';
    var diff = cur - prev;
    if (diff === 0) return '어제와 같음';
    var pct = Math.round((diff / prev) * 1000) / 10;
    return '어제 대비 ' + (diff > 0 ? '+' : '') + pct + '%';
  }

  function renderKpis(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var yday = days[days.length - 2] || normDay('', null);
    var totals = (state.data && state.data.totals) || {};

    $('kpiPeople').textContent = fmt(today.dau);
    $('kpiPeopleDelta').textContent = deltaText(today.dau, yday.dau);
    $('kpiPeopleSub').textContent = '어제 ' + fmt(yday.dau) + '명 · 누적 ' + fmt(totals.dau) + '명';

    $('kpiClicks').textContent = fmt(today.clicks);
    $('kpiClicksSub').textContent = '어제 ' + fmt(yday.clicks) + '회 · 누적 ' + fmt(totals.clicks) + '회';

    $('kpiBots').textContent = fmt(today.bots);
    $('kpiBotsSplit').textContent = 'AI 인용 수집 ' + fmt(today.ai) + ' · 검색 ' + fmt(today.search);
    $('kpiBotsSub').textContent = '누적 ' + fmt(num(totals.ai) + num(totals.search)) + '건';

    $('kpiFeed').textContent = fmt(today.feed);
    $('kpiFeedSub').textContent = '어제 ' + fmt(yday.feed) + '회 · 누적 ' + fmt(totals.estimatedDirectFeed) + '회';
    if ($('kpiFeedUniq')) $('kpiFeedUniq').textContent = '고유 출처(추정): 오늘 ' + fmt(today.agentUniques) + '곳';
  }

  function renderDwell(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var dw = today.dwell || normDwell(null);
    $('kpiDwell').textContent = dw.count > 0 ? fmtDwell(Math.round(dw.sumSec / dw.count)) : '-';
    var sub = '오늘 표본 ' + fmt(dw.count) + '회';
    var totals30 = state.data30 && state.data30.totals;
    var dw30 = totals30 ? normDwell(totals30.dwell) : null;
    if (dw30 && dw30.count > 0) sub += ' · 최근 30일 ' + fmtDwell(Math.round(dw30.sumSec / dw30.count));
    $('kpiDwellSub').textContent = sub;
  }

  // AI 지표 4분리 — ①AI 검색 인용 수집 (AEO · 본사) ②개인 AI 자동 조회 (비서 · 추정) ③자동응모 명령어 복사 ④AI 인용 유입 (?ref=ai)
  // 서로 다른 측정값이라 합치지 않고 오늘·최근 14일 합계를 각각 따로 표시한다.
  // ④ 아래에는 최근 14일 refAiBy 출처별 칩(0이 아닌 출처를 앞에 강조)을 한 줄로 보여 준다.
  function renderAiSplit(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var bot14 = 0, feed14 = 0, copy14 = 0, ref14 = 0;
    var refBy = normRefAiBy(null);
    days.forEach(function (d) {
      bot14 += num(d.ai);
      feed14 += num(d.feed);
      copy14 += num(d.aiPromptCopy);
      ref14 += num(d.refAi);
      addRefAiBy(refBy, d.refAiBy);
    });
    $('aiSplitBotToday').textContent = fmt(today.ai);
    $('aiSplitBot14').textContent = fmt(bot14);
    $('aiSplitFeedToday').textContent = fmt(today.feed);
    $('aiSplitFeed14').textContent = fmt(feed14);
    if ($('aiSplitFeedUniq')) $('aiSplitFeedUniq').textContent = '고유 출처(추정): 오늘 ' + fmt(today.agentUniques) + '곳 · 공용·클라우드 IP는 1곳으로 묶여 실제와 다를 수 있어요';
    $('aiSplitCopyToday').textContent = fmt(today.aiPromptCopy);
    $('aiSplitCopy14').textContent = fmt(copy14);
    $('aiSplitRefToday').textContent = fmt(today.refAi);
    $('aiSplitRef14').textContent = fmt(ref14);
    renderRefAiBy(refBy, ref14);
  }

  function renderRefAiBy(by, ref14) {
    var host = $('aiSplitRefBy');
    if (!host) return;
    clear(host);
    var total = sumRefAiBy(by);
    if (total <= 0) {
      var msg = num(ref14) > 0
        ? '최근 14일 ' + fmt(ref14) + '명 유입 · 출처별 집계는 이번 업데이트 이후부터 쌓입니다'
        : '아직 AI 유입 없음';
      host.appendChild(el('span', 'ai-ref-empty', msg));
      return;
    }
    host.appendChild(el('span', 'ai-ref-prefix', '최근 14일 출처별'));
    var on = [], off = [];
    REF_AI_SOURCES.forEach(function (p) {
      var v = num(by[p[0]]);
      (v > 0 ? on : off).push([p[1], v]);
    });
    on.concat(off).forEach(function (row) {
      var chip = el('span', 'ai-ref-chip' + (row[1] > 0 ? ' is-on' : ''));
      chip.appendChild(document.createTextNode(row[0]));
      chip.appendChild(el('b', '', fmt(row[1])));
      host.appendChild(chip);
    });
  }

  // 오늘의 맛집(/food/) 유입·하단 CTA 전환 — 전환율 = foodCta / foodViews * 100 (분모 0이면 –)
  // 🧭 유입 채널 — 오늘 1위 채널 1줄 + 최근 14일 채널별 칩(0건 채널은 숨김)
  function refByRows(by) {
    return REF_BY_SOURCES.map(function (p) { return { label: p[1], n: num(by && by[p[0]]) }; })
      .filter(function (r) { return r.n > 0; })
      .sort(function (a, b) { return b.n - a.n; });
  }
  function renderRefBy(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var tRows = refByRows(today.refBy);
    var tTotal = 0;
    tRows.forEach(function (r) { tTotal += r.n; });
    $('refByToday').textContent = tTotal > 0
      ? '오늘 ' + fmt(tTotal) + '건 · 1위 ' + tRows[0].label + ' ' + fmt(tRows[0].n) + '건 (' + pctText(tRows[0].n, tTotal) + ')'
      : '오늘 유입 기록 없음';

    var agg = normRefBy(null);
    days.forEach(function (d) { addRefBy(agg, d.refBy); });
    var host = $('refByChips');
    if (!host) return;
    clear(host);
    var total = sumRefBy(agg);
    if (total <= 0) {
      host.appendChild(el('span', 'ai-ref-empty', '최근 14일 유입 기록 없음'));
      return;
    }
    host.appendChild(el('span', 'ai-ref-prefix', '최근 14일'));
    refByRows(agg).forEach(function (r) {
      var chip = el('span', 'ai-ref-chip is-on');
      chip.appendChild(document.createTextNode(r.label));
      chip.appendChild(el('b', '', fmt(r.n) + ' · ' + pctText(r.n, total)));
      host.appendChild(chip);
    });
  }

  // 📊 채널별 DAU — 오늘 전체 DAU + 채널별 칩(오늘 · 최근 14일 합계)
  function dauByRows(by) {
    return DAU_CHANNELS.map(function (p) { return { key: p[0], label: p[1], n: num(by && by[p[0]]) }; })
      .filter(function (r) { return r.n > 0; })
      .sort(function (a, b) { return b.n - a.n; });
  }
  function renderDauBy(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var agg = normDauBy(null);
    days.forEach(function (d) { addDauBy(agg, d.dauBy); });
    var tRows = dauByRows(today.dauBy);
    var tSum = 0;
    tRows.forEach(function (r) { tSum += r.n; });
    $('dauByToday').textContent = '오늘 전체 DAU ' + fmt(today.dau) + '명 · 채널별 합 ' + fmt(tSum) + '명'
      + (tRows.length ? ' · 1위 ' + tRows[0].label + ' ' + fmt(tRows[0].n) + '명' : '');
    var host = $('dauByChips');
    if (!host) return;
    clear(host);
    var rows = DAU_CHANNELS.map(function (p) {
      return { label: p[1], n: num(today.dauBy[p[0]]), m: num(agg[p[0]]) };
    }).filter(function (r) { return r.n > 0 || r.m > 0; })
      .sort(function (a, b) { return (b.n - a.n) || (b.m - a.m); });
    if (!rows.length) {
      host.appendChild(el('span', 'ai-ref-empty', '아직 채널별 DAU 기록 없음'));
      return;
    }
    host.appendChild(el('span', 'ai-ref-prefix', '오늘 · 14일'));
    rows.forEach(function (r) {
      var chip = el('span', 'ai-ref-chip' + (r.n > 0 ? ' is-on' : ''));
      chip.appendChild(document.createTextNode(r.label));
      chip.appendChild(el('b', '', fmt(r.n) + '명 · ' + fmt(r.m)));
      host.appendChild(chip);
    });
  }

  // 12/27 01:19~07:45 무료 한도 초과 공백 구간 안내 — 12/27 레코드가 14일 화면에 있을 때만 표시
  function renderGapNote(series) {
    var note = $('gapNote');
    if (!note) return;
    var has = series.days.some(function (d) { return d.date === '2026-12-27'; });
    note.hidden = !has;
  }

  function foodConvText(views, cta) {
    var v = num(views), c = num(cta);
    return v > 0 ? (c / v * 100).toFixed(1) + '%' : '–';
  }
  function renderFood(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var v14 = 0, c14 = 0;
    days.forEach(function (d) { v14 += num(d.foodViews); c14 += num(d.foodCta); });
    $('foodViewsToday').textContent = fmt(today.foodViews);
    $('foodCtaToday').textContent = fmt(today.foodCta);
    $('foodConvToday').textContent = foodConvText(today.foodViews, today.foodCta);
    $('foodReport14').textContent = '최근 14일 유입 ' + fmt(v14) + '명 · 전환 ' + fmt(c14) + '회 · 전환율 ' + foodConvText(v14, c14);
  }

  // 실시간 이슈(/issue/) 유입·하단 CTA 전환 — 전환율 = issueCta / issueViews * 100 (분모 0이면 –)
  function renderIssue(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var v14 = 0, c14 = 0;
    days.forEach(function (d) { v14 += num(d.issueViews); c14 += num(d.issueCta); });
    $('issueViewsToday').textContent = fmt(today.issueViews);
    $('issueCtaToday').textContent = fmt(today.issueCta);
    $('issueConvToday').textContent = foodConvText(today.issueViews, today.issueCta);
    $('issueReport14').textContent = '최근 14일 유입 ' + fmt(v14) + '명 · 전환 ' + fmt(c14) + '회 · 전환율 ' + foodConvText(v14, c14);
  }

  // 실시간 검색어(/trend/) 유입·하단 CTA 전환 — 전환율 = trendCta / trendViews * 100 (분모 0이면 –)
  function renderTrend(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var v14 = 0, c14 = 0;
    days.forEach(function (d) { v14 += num(d.trendViews); c14 += num(d.trendCta); });
    $('trendViewsToday').textContent = fmt(today.trendViews);
    $('trendCtaToday').textContent = fmt(today.trendCta);
    $('trendConvToday').textContent = foodConvText(today.trendViews, today.trendCta);
    $('trendReport14').textContent = '최근 14일 유입 ' + fmt(v14) + '명 · 전환 ' + fmt(c14) + '회 · 전환율 ' + foodConvText(v14, c14);
  }

  // 오늘의 카페·빵집(/cafe/) 유입·하단 CTA 전환 — 전환율 = cafeCta / cafeViews * 100 (분모 0이면 –)
  function renderCafe(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var v14 = 0, c14 = 0;
    days.forEach(function (d) { v14 += num(d.cafeViews); c14 += num(d.cafeCta); });
    $('cafeViewsToday').textContent = fmt(today.cafeViews);
    $('cafeCtaToday').textContent = fmt(today.cafeCta);
    $('cafeConvToday').textContent = foodConvText(today.cafeViews, today.cafeCta);
    $('cafeReport14').textContent = '최근 14일 유입 ' + fmt(v14) + '명 · 전환 ' + fmt(c14) + '회 · 전환율 ' + foodConvText(v14, c14);
  }

  // 📲 앱 설치(PWA) — 설치율 = pwaInstalled / max(pwaClick, 1) · 방문자 대비 설치율 = pwaInstalled / max(dau, 1)
  // (appinstalled 이벤트 기반이라 iOS Safari는 설치가 잡히지 않는다 — 안드로이드·PC 기준)
  function pwaRateText(installed, base) {
    return (num(installed) / Math.max(num(base), 1) * 100).toFixed(1) + '%';
  }
  function renderPwa(series) {
    var days = series.days;
    var today = days[days.length - 1];
    var c14 = 0, i14 = 0, d14 = 0, s14 = 0;
    days.forEach(function (d) { c14 += num(d.pwaClick); i14 += num(d.pwaInstalled); d14 += num(d.dau); s14 += num(d.shareClick); });
    $('pwaClickToday').textContent = fmt(today.pwaClick);
    $('pwaInstalledToday').textContent = fmt(today.pwaInstalled);
    $('pwaConvToday').textContent = pwaRateText(today.pwaInstalled, today.pwaClick);
    $('pwaVisitConvToday').textContent = pwaRateText(today.pwaInstalled, today.dau);
    $('pwaReport14').textContent = '최근 14일 클릭 ' + fmt(c14) + ' → 설치 ' + fmt(i14) + ' · 설치율 ' + pwaRateText(i14, c14) + ' · 방문자 대비 ' + pwaRateText(i14, d14);
    $('shareReport14').textContent = '🔗 공유 클릭 오늘 ' + fmt(today.shareClick) + '회 · 최근 14일 ' + fmt(s14) + '회';
  }

  function renderPartnerPeriod(prefix, p, dau) {
    $(prefix + 'Conv').textContent = pctText(p.infeed_click + p.modal_cta, dau);
    $(prefix + 'ModalConv').textContent = pctText(p.modal_cta, p.modal_show);
    $(prefix + 'ModalClose').textContent = pctText(p.modal_close, p.modal_show);
    $(prefix + 'Infeed').textContent = fmt(p.infeed_click);
    $(prefix + 'Show').textContent = fmt(p.modal_show);
    $(prefix + 'Cta').textContent = fmt(p.modal_cta);
    $(prefix + 'Close').textContent = fmt(p.modal_close);
  }

  function renderPartner(series) {
    var days = series.days;
    var today = days[days.length - 1];
    renderPartnerPeriod('partnerToday', today.partner, today.dau);
    $('partnerTodayDate').textContent = md(today.date) + ' (' + dow(today.date) + ')';
    renderPartner30();
  }

  // 최근 30일 블록은 웹 /report와 같이 api/stats?days=30의 totals(합계)와
  // 실제 집계가 있는 날짜 범위(첫 날 ~ 오늘)를 쓴다. 14일 차트/누적과는 별개 데이터.
  function renderPartner30() {
    var data30 = state.data30;
    if (!data30) {
      renderPartnerPeriod('partner30', normPartner(null), 0);
      $('partner30Date').textContent = '–';
      return;
    }
    var totals = data30.totals || {};
    renderPartnerPeriod('partner30', normPartner(totals.partner), num(totals.dau));

    var days30 = Array.isArray(data30.days) ? data30.days.filter(function (d) { return d && d.date; }) : [];
    days30.sort(function (a, b) { return String(a.date).localeCompare(String(b.date)); });
    var today = data30.today || (data30.todaySummary && data30.todaySummary.date) || '';
    if (!today && days30.length) today = days30[days30.length - 1].date;
    var start = days30.length ? days30[0].date : today;
    $('partner30Date').textContent = (start && today) ? (md(start) + '~' + md(today)) : '–';
  }

  function niceMax(v) {
    if (v <= 5) return Math.max(1, Math.ceil(v));
    var exp = Math.pow(10, Math.floor(Math.log10(v)));
    var f = v / exp;
    var nf = f <= 1 ? 1 : (f <= 2 ? 2 : (f <= 2.5 ? 2.5 : (f <= 5 ? 5 : 10)));
    return nf * exp;
  }

  function svgEl(tag, attrs) {
    var n = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    }
    return n;
  }

  function drawCumulative(series) {
    var host = $('chart');
    var W = Math.max(260, Math.floor(host.clientWidth || 320));
    var H = 190;
    var padL = 38, padR = 12, padT = 14, padB = 24;
    var plotW = W - padL - padR;
    var plotH = H - padT - padB;
    var days = series.days;
    var n = days.length;

    var maxVal = 1;
    days.forEach(function (d) {
      maxVal = Math.max(maxVal, d.cumDau, d.cumClicks, d.cumFeed);
    });
    var top = niceMax(maxVal);

    function x(i) { return padL + (n <= 1 ? 0 : (i / (n - 1)) * plotW); }
    function y(v) { return padT + plotH - (v / top) * plotH; }

    var svg = svgEl('svg', {
      'class': 'chart-svg',
      viewBox: '0 0 ' + W + ' ' + H,
      width: W,
      height: H,
      role: 'img',
      'aria-label': '14일 누적 사람 방문 ' + fmt(series.total.dau) + '명, 누적 참여 클릭 ' + fmt(series.total.clicks) + '회, 누적 에이전트 호출 ' + fmt(series.total.feed) + '회'
    });

    // 가로 그리드 + y축 라벨
    [0, top / 2, top].forEach(function (v) {
      var yy = y(v);
      svg.appendChild(svgEl('line', { 'class': 'gridline', x1: padL, x2: W - padR, y1: yy, y2: yy }));
      var label = svgEl('text', { x: padL - 6, y: yy + 3, 'text-anchor': 'end' });
      label.textContent = fmt(v);
      svg.appendChild(label);
    });

    // 사람 방문 누적 영역
    var peoplePts = days.map(function (d, i) { return x(i).toFixed(1) + ',' + y(d.cumDau).toFixed(1); });
    var baseY = (padT + plotH).toFixed(1);
    var areaD = 'M' + x(0).toFixed(1) + ',' + baseY + ' L' + peoplePts.join(' L ') + ' L' + x(n - 1).toFixed(1) + ',' + baseY + ' Z';
    svg.appendChild(svgEl('path', { 'class': 'area-people', d: areaD }));

    // 선 3개
    function linePath(key) {
      return 'M' + days.map(function (d, i) { return x(i).toFixed(1) + ',' + y(d[key]).toFixed(1); }).join(' L ');
    }
    svg.appendChild(svgEl('path', { 'class': 'line-people', d: linePath('cumDau') }));
    svg.appendChild(svgEl('path', { 'class': 'line-click', d: linePath('cumClicks') }));
    svg.appendChild(svgEl('path', { 'class': 'line-agent', d: linePath('cumFeed') }));

    // 선택된 날짜 표시
    var selIdx = 0;
    for (var i = 0; i < n; i++) { if (days[i].date === state.selected) { selIdx = i; break; } }
    var sx = x(selIdx);
    svg.appendChild(svgEl('line', { 'class': 'sel-guide', x1: sx, x2: sx, y1: padT, y2: padT + plotH }));
    svg.appendChild(svgEl('circle', { 'class': 'dot-people', cx: sx, cy: y(days[selIdx].cumDau), r: 3.5 }));
    svg.appendChild(svgEl('circle', { 'class': 'dot-click', cx: sx, cy: y(days[selIdx].cumClicks), r: 3.5 }));
    svg.appendChild(svgEl('circle', { 'class': 'dot-agent', cx: sx, cy: y(days[selIdx].cumFeed), r: 3.5 }));

    // x축 라벨: 시작 · 중간 · 오늘
    var labels = [
      { i: 0, text: md(days[0].date), anchor: 'start' },
      { i: Math.floor((n - 1) / 2), text: md(days[Math.floor((n - 1) / 2)].date), anchor: 'middle' },
      { i: n - 1, text: '오늘', anchor: 'end' }
    ];
    labels.forEach(function (lb) {
      var t = svgEl('text', { x: x(lb.i), y: H - 6, 'text-anchor': lb.anchor });
      t.textContent = lb.text;
      svg.appendChild(t);
    });

    clear(host);
    host.appendChild(svg);
  }

  function drawDaily(series) {
    var host = $('chart');
    clear(host);
    var days = series.days;
    var maxVal = 1;
    days.forEach(function (d) { maxVal = Math.max(maxVal, d.dau, d.clicks, d.feed); });

    var wrap = el('div', 'bars');
    days.forEach(function (d) {
      var col = el('div', 'bar-col' + (d.date === state.selected ? ' is-selected' : '') + (d.date === series.today ? ' is-today' : ''));
      var plot = el('div', 'bar-plot');
      plot.setAttribute('aria-label', md(d.date) + ' 사람 ' + d.dau + '명, 클릭 ' + d.clicks + '회, 에이전트 호출 ' + d.feed + '회');

      [['people', d.dau], ['click', d.clicks], ['agent', d.feed]].forEach(function (pair) {
        var v = pair[1];
        var bar = el('span', 'bar bar-' + pair[0] + (v <= 0 ? ' zero' : ''));
        if (v > 0) bar.style.height = Math.max(3, Math.round((v / maxVal) * 100)) + '%';
        plot.appendChild(bar);
      });

      col.appendChild(plot);
      col.appendChild(el('span', 'bar-x', String(Number(d.date.slice(8, 10)))));
      wrap.appendChild(col);
    });
    host.appendChild(wrap);
  }

  function drawChart(series) {
    if (!series) return;
    if (state.view === 'daily') drawDaily(series);
    else drawCumulative(series);
  }

  function syncStrip() {
    var btns = $('dayStrip').querySelectorAll('.day-chip');
    Array.prototype.forEach.call(btns, function (b) {
      var on = b.getAttribute('data-date') === state.selected;
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }

  function renderStrip(series) {
    var strip = $('dayStrip');
    clear(strip);
    series.days.forEach(function (d) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'day-chip' + (d.date === series.today ? ' is-today' : '');
      btn.setAttribute('data-date', d.date);
      btn.setAttribute('aria-pressed', d.date === state.selected ? 'true' : 'false');
      btn.setAttribute('aria-label', md(d.date) + ' (' + dow(d.date) + ')' + (d.date === series.today ? ' 오늘' : '') + ' · 사람 ' + d.dau + '명, 클릭 ' + d.clicks + '회');
      btn.appendChild(el('span', 'day-chip-md', md(d.date)));
      btn.appendChild(el('span', 'day-chip-dow', d.date === series.today ? '오늘' : dow(d.date)));
      btn.addEventListener('click', function () {
        state.selected = d.date;
        syncStrip();
        drawChart(series);
        renderSummary(series);
      });
      strip.appendChild(btn);
    });
    // 오늘(오른쪽 끝)이 보이도록 스크롤
    try {
      requestAnimationFrame(function () { strip.scrollLeft = strip.scrollWidth; });
    } catch (e) { strip.scrollLeft = strip.scrollWidth; }
  }

  function renderSummary(series) {
    var box = $('daySummary');
    clear(box);
    var d = null;
    series.days.forEach(function (x) { if (x.date === state.selected) d = x; });
    if (!d) d = series.days[series.days.length - 1];

    var head = el('div', 'ds-head');
    head.appendChild(el('b', '', md(d.date) + ' (' + dow(d.date) + ')' + (d.date === series.today ? ' 오늘' : '')));
    box.appendChild(head);

    var grid = el('div', 'ds-grid');
    [
      ['사람 방문', fmt(d.dau) + '명'],
      ['참여 클릭', fmt(d.clicks) + '회'],
      ['AI 검색 인용 수집 (AEO · 본사)', fmt(d.ai) + '건'],
      ['검색 봇', fmt(d.search) + '건'],
      ['개인 AI 자동 조회 (비서 · 추정)', fmt(d.feed) + '회'],
      ['자동응모 명령어 복사', fmt(d.aiPromptCopy) + '회'],
      ['🤖 AI 인용 유입 (?ref=ai)', fmt(d.refAi) + '명'],
      ['평균 체류', (d.dwell && d.dwell.count > 0) ? fmtDwell(Math.round(d.dwell.sumSec / d.dwell.count)) : '-']
    ].forEach(function (item) {
      var cell = el('span', 'ds-item');
      cell.appendChild(el('span', 'ds-label', item[0]));
      cell.appendChild(el('b', '', item[1]));
      grid.appendChild(cell);
    });
    box.appendChild(grid);
  }

  function renderTop(series) {
    var list = $('topList');
    clear(list);
    var agg = {};
    var totalClicks = 0;
    series.days.forEach(function (d) {
      totalClicks += d.clicks;
      Object.keys(d.clicked || {}).forEach(function (id) {
        agg[id] = (agg[id] || 0) + d.clicked[id];
      });
    });
    var entries = Object.keys(agg).map(function (id) {
      return { id: id, count: agg[id] };
    }).sort(function (a, b) {
      return (b.count - a.count) || (a.id < b.id ? -1 : (a.id > b.id ? 1 : 0));
    }).slice(0, 5);

    if (entries.length === 0) {
      $('topNote').textContent = '최근 14일';
      list.appendChild(el('li', 'top-empty', "클릭 집계 시작됨 — 사용자가 '바로 참여하기'를 누르면 실시간으로 쌓여요."));
      return;
    }

    $('topNote').textContent = '최근 14일 · ' + fmt(totalClicks) + '회';
    entries.forEach(function (en, i) {
      var li = el('li', 'top-item');
      li.appendChild(el('span', 'top-rank', String(i + 1)));
      var info = state.titles[en.id];
      var main = el('div', 'top-main');
      var title = (info && typeof info === 'object' && info.t) ? info.t : (typeof info === 'string' ? info : en.id);
      main.appendChild(el('span', 'top-title', title));
      if (info && typeof info === 'object' && info.o) main.appendChild(el('span', 'top-org', info.o));
      li.appendChild(main);
      li.appendChild(el('span', 'top-count', fmt(en.count) + '회'));
      list.appendChild(li);
    });
  }

  function render() {
    if (!state.data) return;
    var series = buildSeries(state.data);
    state.series = series;
    var exists = state.selected && series.days.some(function (d) { return d.date === state.selected; });
    if (!exists) state.selected = series.today;

    renderKpis(series);
    renderDwell(series);
    renderAiSplit(series);
    renderDauBy(series);
    renderGapNote(series);
    renderRefBy(series);
    renderFood(series);
    renderIssue(series);
    renderTrend(series);
    renderCafe(series);
    renderPwa(series);
    renderPartner(series);
    renderStrip(series);
    drawChart(series);
    renderSummary(series);

    $('updatedAt').textContent = state.data.generatedAt ? fmtTime(state.data.generatedAt) : '방금 업데이트';
  }

  function setView(view) {
    if (view !== 'daily' && view !== 'cum') return;
    state.view = view;
    $('viewDaily').setAttribute('aria-pressed', view === 'daily' ? 'true' : 'false');
    $('viewCum').setAttribute('aria-pressed', view === 'cum' ? 'true' : 'false');
    drawChart(state.series);
  }

  function loadTitles() {
    return fetch('/report?titles=1', { cache: 'no-store', credentials: 'same-origin' })
      .then(function (res) {
        if (res.status === 401) { window.location.href = '/report'; return null; }
        return res.ok ? res.json() : null;
      })
      .then(function (data) {
        if (data && data.ok && data.titles && typeof data.titles === 'object') {
          state.titles = data.titles;
        }
      })
      .catch(function () {});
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

    var statsP = fetchStats(RANGE);
    // 쿠팡 전환율 '최근 30일' 블록 전용 합계. 실패해도 14일 화면은 그대로 그린다.
    var stats30P = fetchStats(RANGE_PARTNER30).catch(function () { return null; });

    Promise.all([statsP, stats30P])
      .then(function (arr) {
        state.data = arr[0];
        state.data30 = arr[1];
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

  $('refreshBtn').addEventListener('click', load);
  $('viewDaily').addEventListener('click', function () { setView('daily'); });
  $('viewCum').addEventListener('click', function () { setView('cum'); });

  var resizeTimer = null;
  window.addEventListener('resize', function () {
    if (resizeTimer) clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      if (state.series) drawChart(state.series);
    }, 150);
  });

  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible' && !state.loading) load();
  });

  load();
})();
</script>
</body>
</html>
`;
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
