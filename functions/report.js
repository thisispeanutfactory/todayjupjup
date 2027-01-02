// 피넛Pick — 비공개 성장 리포트 (/report) — Cloudflare Pages Functions
//
// 공개 저장소에 비밀번호 원문을 두지 않는다.
// Cloudflare Pages 프로젝트 환경변수(Encrypted Secret) REPORT_KEY 값과
// POST 본문의 비밀번호를 상수 시간 비교해서 일치하면 HttpOnly 서명 쿠키를 30일 발급한다.
//
// - GET  /report              : 쿠키가 유효하면 대시보드 HTML, 아니면 비밀번호 입력 폼만.
//   (인증된 GET /report 응답에 jupjup_stats_auth 쿠키가 없거나 만료됐으면 자동으로 새로 발급한다.)
// - POST /report              : 비밀번호(key) 검증 → 성공 시 서명 쿠키 발급 후 303 → /report.
// - GET  /report?logout=1     : 쿠키 삭제 후 303 → /report (jupjup_stats_auth 쿠키도 함께 삭제 — 구 Path=/api/stats 쿠키 포함).
// - 로그인 성공 시 기존 jupjup_report_auth 쿠키(Path=/report)는 그대로 발급하고, 같은 서명 토큰을
//   Path=/api 인 jupjup_stats_auth 쿠키로도 함께 발급한다. _middleware.js는 이 쿠키(또는 x-report-key 헤더)를
//   REPORT_KEY로 검증해 인증된 /api/stats 요청에만 전체 통계(partner·clicked 등)를 돌려주고,
//   /api/survey-2027/admin · /api/pm-event/admin 관리자 API도 같은 쿠키로 인증한다.
// - GET  /report?titles=1     : (인증 필요) 이벤트 id → 제목·기관명 JSON. events.json을 ASSETS에서 직접 읽어
//                               /events.json 일반 요청 집계(추정 피드 호출)를 오염시키지 않는다.
//
// 검색·AI 노출 차단: 모든 응답에 X-Robots-Tag: noindex, nofollow, noarchive,
// HTML에 <meta name="robots" content="noindex, nofollow">, robots.txt는 Disallow: /report.
// (sitemap.xml·llms.txt·llms-full.txt에는 넣지 않는다.)

const COOKIE_NAME = 'jupjup_report_auth';
const STATS_COOKIE_NAME = 'jupjup_stats_auth';  // _middleware.js(/api/stats)·관리자 API(/api/survey-2027/admin, /api/pm-event/admin)가 읽는 /api 경로 쿠키
const STATS_COOKIE_PATH = '/api';
const LEGACY_STATS_COOKIE_PATH = '/api/stats'; // 예전에 발급된 좁은 경로 쿠키 — 로그인·세션 복구·로그아웃 때 함께 삭제한다.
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
  const headers = new Headers(Object.assign({}, COMMON_HEADERS, {
    'content-type': 'text/html; charset=utf-8',
    'content-security-policy': HTML_CSP,
  }));
  const extra = extraHeaders || {};
  for (const name of Object.keys(extra)) {
    const value = extra[name];
    if (Array.isArray(value)) {
      for (const item of value) headers.append(name, item);
    } else {
      headers.set(name, value);
    }
  }
  return new Response(body, { status: status || 200, headers });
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

// _middleware.js(/api/stats)와 관리자 API가 검증하는 쿠키 (같은 서명 토큰, 경로만 /api)
function statsCookieHeader(token) {
  return STATS_COOKIE_NAME + '=' + token + '; Path=' + STATS_COOKIE_PATH + '; Max-Age=' + COOKIE_MAX_AGE_SEC + '; HttpOnly; Secure; SameSite=Lax';
}

function clearStatsCookieHeader() {
  return STATS_COOKIE_NAME + '=; Path=' + STATS_COOKIE_PATH + '; Max-Age=0; HttpOnly; Secure; SameSite=Lax';
}

// 예전 배포가 Path=/api/stats 로 남긴 쿠키 — 같은 이름이라 남아 있으면 함께 전송되므로 지운다.
function clearLegacyStatsCookieHeader() {
  return STATS_COOKIE_NAME + '=; Path=' + LEGACY_STATS_COOKIE_PATH + '; Max-Age=0; HttpOnly; Secure; SameSite=Lax';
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
<title>피넛Pick 성장 리포트 (비공개) · 로그인</title>
<link rel="icon" href="/favicon.ico?v=4" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png?v=4">
<link rel="icon" type="image/png" sizes="48x48" href="/favicon-48x48.png?v=4">
<link rel="icon" type="image/png" sizes="96x96" href="/favicon-96x96.png?v=4">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png?v=4">
<link rel="icon" type="image/png" sizes="512x512" href="/icon-512.png?v=4">
<link rel="apple-touch-icon" href="/apple-touch-icon.png?v=4" sizes="180x180">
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
  h1 { margin: 0; line-height: 0; }
  .login-logo { display: block; height: 28px; width: auto; max-width: 100%; align-self: flex-start; flex: none; margin-top: 2px; }
  .foot-studio { display: block; height: 16px; width: auto; margin: 10px auto 0; opacity: .7; }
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
  <span class="eyebrow">🔐 비공개</span>
  <h1><img class="login-logo" src="/assets/peanut-pick-logo-h.png" alt="피넛Pick" width="493" height="112"></h1>
  <p class="desc">비밀번호를 입력하면 최근 방문·유입·봇 추이가 열립니다.</p>
  ${errorBlock}
  <form method="post" action="/report" autocomplete="off">
    <label for="key">비밀번호</label>
    <input id="key" name="key" type="password" required autofocus autocomplete="current-password" maxlength="256" autocapitalize="off" spellcheck="false">
    <button type="submit">리포트 열기</button>
  </form>
  <p class="foot"><a href="${SITE_URL}">← 메인으로 돌아가기</a><img class="foot-studio" src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" width="395" height="80"></p>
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
<title>피넛Pick 성장 리포트 (비공개)</title>
<link rel="icon" href="/favicon.ico?v=4" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png?v=4">
<link rel="icon" type="image/png" sizes="48x48" href="/favicon-48x48.png?v=4">
<link rel="icon" type="image/png" sizes="96x96" href="/favicon-96x96.png?v=4">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png?v=4">
<link rel="icon" type="image/png" sizes="512x512" href="/icon-512.png?v=4">
<link rel="apple-touch-icon" href="/apple-touch-icon.png?v=4" sizes="180x180">
<style>
  :root {
    --bg: #F6EDE3;
    --card: #FFFFFF;
    --soft: #FAF6F1;
    --line: #E7DFD5;
    --text: #1C1917;
    --sub: #57534E;
    --muted: #8C837A;
    --orange: #EA7842;
    --orange-soft: #FCECE2;
    --blue: #2563EB;
    --blue-soft: #EAF1FE;
    --green-ink: #15803D;
    --green-soft: #E8F6EC;
    --gray-soft: #F3F1EE;
    --red: #B3261E;
    --red-soft: #FBEAE8;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: Pretendard, -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Noto Sans KR", sans-serif;
    line-height: 1.45;
    -webkit-font-smoothing: antialiased;
    -webkit-tap-highlight-color: transparent;
    word-break: keep-all;
  }
  h1, h2, p { margin: 0; padding: 0; }
  [hidden] { display: none !important; }
  .wrap { max-width: 680px; margin: 0 auto; padding: max(18px, env(safe-area-inset-top)) 16px calc(40px + env(safe-area-inset-bottom)); }

  /* 헤더 */
  .head { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 14px; }
  .brand { min-width: 0; }
  .sr-logo { line-height: 0; font-size: 0; }
  .head-logo { display: block; height: 26px; width: auto; max-width: 100%; }
  .head-actions { display: flex; align-items: center; gap: 10px; flex: none; margin-left: auto; }
  .updated { font-size: 11px; color: var(--muted); white-space: nowrap; }
  .logout-link { font-size: 11.5px; font-weight: 600; color: var(--muted); text-decoration: none; padding: 6px 12px 6px 2px; white-space: nowrap; border-right: 1px solid var(--line); margin-right: 2px; }
  .logout-link:active { opacity: .6; }
  @media (max-width: 430px) {
    .head { gap: 6px; }
    .head-actions { gap: 7px; }
    .logout-link { padding: 6px 9px 6px 0; margin-right: 0; }
    .updated { font-size: 10.5px; }
  }
  @media (max-width: 380px) {
    .head-actions { gap: 6px; }
    .logout-link { padding-right: 7px; }
    .updated { font-size: 10px; }
  }
  .icon-btn {
    width: 34px; height: 34px; flex: none; display: inline-flex; align-items: center; justify-content: center;
    border: 1px solid var(--line); border-radius: 50%; background: var(--card); color: var(--text); cursor: pointer;
  }
  .icon-btn:active { transform: scale(.94); }
  .icon-btn svg { width: 15px; height: 15px; }
  .icon-btn.is-loading svg { animation: spin 750ms linear infinite; }
  @keyframes spin { to { transform: rotate(-360deg); } }
  .error { background: var(--red-soft); color: var(--red); border-radius: 14px; padding: 11px 14px; font-size: 12.5px; font-weight: 600; margin-bottom: 10px; }

  /* 어제까지 요약 (잘한 점 · 부족한 점 · 인사이트) */
  .pulse {
    background: var(--card); border: 1px solid var(--line); border-left: 4px solid var(--orange);
    border-radius: 14px; padding: 12px 15px; margin-bottom: 14px; font-size: 13px; line-height: 1.5;
  }
  .pulse .tag {
    display: inline-block; font-size: 10.5px; font-weight: 800; color: #B45309;
    background: var(--orange-soft); padding: 2px 7px; border-radius: 999px; margin-bottom: 4px;
  }
  .pulse b { font-weight: 800; }
  .pulse-date { font-size: 10.5px; font-weight: 700; color: var(--muted); margin: 0 0 4px; }
  .pulse-row { display: flex; align-items: flex-start; gap: 8px; padding: 6px 0; border-top: 1px dashed var(--line); }
  .pulse-row .pk {
    flex: none; min-width: 52px; text-align: center; font-size: 10.5px; font-weight: 800;
    padding: 2px 6px; border-radius: 999px; margin-top: 1px; white-space: nowrap;
  }
  .pulse-row .pk.good { background: var(--green-soft); color: var(--green-ink); }
  .pulse-row .pk.weak { background: var(--red-soft); color: var(--red); }
  .pulse-row .pk.insight { background: var(--orange-soft); color: #B45309; }
  .pulse-row .pt { min-width: 0; color: var(--text); }

  .sec { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin: 26px 2px 10px; flex-wrap: wrap; }
  .sec h2 { margin: 0; font-size: 15.5px; font-weight: 800; letter-spacing: -0.02em; }
  .sec p { margin: 0; font-size: 11.5px; color: var(--muted); }
  .pill { display: inline-block; font-size: 10px; font-weight: 700; padding: 2px 7px; border-radius: 999px; vertical-align: middle; margin-left: 5px; }
  .pill.human { background: var(--orange-soft); color: #B45309; }
  .pill.ai { background: var(--blue-soft); color: #1D4ED8; }
  .pill.live { background: var(--green-soft); color: var(--green-ink); }
  .pill.plan { background: var(--gray-soft); color: var(--sub); }

  .card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 16px; margin-bottom: 10px; }
  .kpis { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-bottom: 10px; }
  .kpis.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  @media (max-width: 560px) {
    .kpis, .kpis.two, .two-col { grid-template-columns: 1fr !important; }
  }
  .kpi { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 15px; display: flex; flex-direction: column; min-width: 0; }
  .kpi .lbl { font-size: 12px; font-weight: 700; color: var(--sub); }
  .kpi .val { font-size: 27px; font-weight: 800; letter-spacing: -0.03em; margin: 3px 0 1px; font-variant-numeric: tabular-nums; }
  .kpi .val small { font-size: 13px; font-weight: 600; color: var(--muted); margin-left: 2px; }
  .kpi .val small.yday { font-size: 11.5px; font-weight: 600; color: var(--muted); margin-left: 4px; white-space: nowrap; }
  .kpi .sub { font-size: 11.5px; font-weight: 700; color: var(--green-ink); margin-bottom: 8px; }
  .kpi .sub.muted { color: var(--muted); font-weight: 600; }
  .kpi .src { font-size: 10.5px; color: var(--muted); margin-top: auto; padding-top: 7px; border-top: 1px dashed var(--line); }
  .kpi .src code, .gloss code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 10px; }

  /* 예상 광고 수익 줄 */
  .rev-strip {
    display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
    background: var(--soft); border: 1px solid var(--line); border-radius: 14px;
    padding: 12px 15px; margin-bottom: 10px; font-size: 12.5px;
  }
  .rev-strip strong { font-size: 15px; font-weight: 800; color: var(--text); }
  .rev-strip small { display: block; font-size: 10.5px; color: var(--muted); }
  .rev-strip .goal { font-size: 11.5px; color: var(--sub); font-weight: 700; }

  /* 미니 막대 (7일) */
  .chart-head { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 10px; gap: 8px; flex-wrap: wrap; }
  .chart-head .t { font-size: 13.5px; font-weight: 800; }
  .chart-head .s { font-size: 11px; color: var(--muted); }
  .chart-head .s .sub-chunk { display: inline-block; white-space: nowrap; }
  .chart-head .s .sub-chunk + .sub-chunk::before { content: '· '; color: var(--muted); }
  .s-badge { display: inline-block; white-space: nowrap; margin-left: 6px; font-size: 10px; font-weight: 700; padding: 1px 7px; border-radius: 999px; background: var(--orange-soft); color: #B45309; vertical-align: 1px; }
  .s-badge.ai { background: var(--blue-soft); color: #1D4ED8; }
  .bars7 {
    display: grid; grid-template-columns: repeat(7, 1fr); gap: 8px; align-items: end; height: 92px; padding-top: 10px;
  }
  /* 7일 막대 열: 숫자 · 막대 · 요일 3행 그리드. 막대 높이(%)는 2번째 행(1fr) 기준으로 계산해야
     큰 값들이 열 전체 기준 %로 넘쳐서 바닥에서 잘린 채 똑같은 높이로 보이지 않는다(2026-12-29 수정). */
  .bcol { display: grid; grid-template-rows: auto minmax(0, 1fr) auto; justify-items: center; align-items: center; gap: 5px; height: 100%; min-width: 0; }
  .bcol .num { font-size: 10px; font-weight: 700; color: var(--muted); font-variant-numeric: tabular-nums; }
  .bcol.today .num { color: var(--text); }
  .bcol .bar { width: 100%; max-width: 34px; border-radius: 7px 7px 3px 3px; background: #F1DFD2; min-height: 6px; align-self: end; }
  .bcol.today .bar { background: var(--orange); }
  .bcol.ai .bar { background: #DCE7FD; }
  .bcol.ai.today .bar { background: var(--blue); }
  .bcol .day { font-size: 10.5px; color: var(--muted); }
  .bcol.today .day { color: var(--text); font-weight: 800; }

  /* 30일 막대 + Y축 */
  .b30-wrap { display: grid; grid-template-columns: 46px 1fr; gap: 6px; align-items: stretch; margin-top: 8px; }
  .b30-yaxis {
    display: flex; flex-direction: column; justify-content: space-between; text-align: right;
    font-size: 9.5px; font-weight: 600; color: var(--muted); padding-bottom: 16px; line-height: 1; font-variant-numeric: tabular-nums;
  }
  .b30-plot { position: relative; min-width: 0; }
  .b30-grid { position: absolute; left: 0; right: 0; top: 0; bottom: 16px; display: flex; flex-direction: column; justify-content: space-between; pointer-events: none; }
  .b30-grid i { display: block; border-top: 1px dashed #ECE4DA; }
  .b30-grid i:last-child { border-top: 1px solid #DDD4C8; }
  .bars30 {
    position: relative; z-index: 1; display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr);
    gap: 2px; align-items: end; height: 108px;
  }
  .bars30 .bcol { height: 100%; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; gap: 4px; }
  .bars30 .bar { width: 100%; max-width: 30px; border-radius: 3px 3px 1px 1px; background: #EFE1D3; min-height: 3px; }
  .bars30 .bcol.today .bar { background: var(--orange); }
  .bars30 .day { font-size: 9px; color: var(--muted); white-space: nowrap; height: 12px; line-height: 12px; }
  .bars30 .bcol.today .day { color: var(--text); font-weight: 800; }
  .bars30.ai .bar { background: #CFE0FC; }
  .bars30.ai .bcol.today .bar { background: var(--blue); }

  /* 유입 경로 4줄 */
  .row-bar { display: grid; grid-template-columns: 122px 1fr 72px; align-items: center; gap: 10px; font-size: 12.5px; margin-bottom: 9px; }
  .row-bar:last-child { margin-bottom: 0; }
  .track { background: #F3EFEA; height: 9px; border-radius: 999px; overflow: hidden; }
  .fill { height: 100%; border-radius: 999px; background: var(--orange); }
  .rnum { text-align: right; font-weight: 700; font-variant-numeric: tabular-nums; }

  /* 표 */
  .tbl-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
  .tbl-title { font-size: 13.5px; font-weight: 800; }
  .tbl-sub { font-size: 11px; color: var(--muted); }
  .mini-seg { display: inline-flex; background: #F3EFEA; padding: 2px; border-radius: 999px; gap: 2px; }
  .mini-seg button { border: 0; background: transparent; color: var(--sub); font-size: 11px; font-weight: 700; padding: 5px 10px; border-radius: 999px; cursor: pointer; white-space: nowrap; }
  .mini-seg button.active { background: #fff; color: var(--text); box-shadow: 0 1px 2px rgba(0,0,0,.06); }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th { font-size: 11px; font-weight: 700; color: var(--muted); text-align: left; padding: 0 4px 8px; border-bottom: 1px solid var(--line); }
  th.r, td.r { text-align: right; font-variant-numeric: tabular-nums; }
  td { padding: 8px 4px; border-bottom: 1px solid #F3EEE8; vertical-align: middle; }
  tr:last-child td { border-bottom: 0; }
  .pbar { display: inline-block; width: 42px; height: 5px; background: #F3EFEA; border-radius: 999px; overflow: hidden; vertical-align: middle; margin-left: 6px; }
  .pbar i { display: block; height: 100%; background: var(--orange); border-radius: 999px; }
  .ch-path { font-size: 10.5px; color: var(--muted); margin-left: 4px; }
  .table-note { font-size: 10.5px; color: var(--muted); line-height: 1.5; margin-top: 8px; }

  /* 2열 목록 */
  .two-col { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .lrow { display: flex; justify-content: space-between; align-items: center; padding: 8px 0; border-bottom: 1px solid #F3EEE8; font-size: 12.5px; gap: 8px; }
  .lrow:first-child { padding-top: 0; }
  .lrow:last-child { border-bottom: 0; padding-bottom: 0; }
  .lrow small { display: block; font-size: 10.5px; color: var(--muted); }
  .lrow b { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .lrow .lrow-na { font-size: 11px; font-weight: 600; color: var(--muted); }
  .lrow-note { font-size: 10.5px; color: var(--muted); line-height: 1.5; margin-top: 8px; }

  /* 통합 추이 그래프 */
  .combo-card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 16px; margin-bottom: 10px; }
  .combo-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
  .combo-title { font-size: 14px; font-weight: 800; letter-spacing: -0.02em; }
  .combo-sub { font-size: 11px; color: var(--muted); }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }
  .chip {
    display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--line); background: var(--soft); color: var(--sub);
    font-size: 11.5px; font-weight: 700; padding: 4px 10px; border-radius: 999px; cursor: pointer; user-select: none;
  }
  .chip .sw { width: 8px; height: 8px; border-radius: 999px; display: inline-block; }
  .chip.off { opacity: .38; }
  .svg-wrap { width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; }
  svg.combo { width: 100%; height: auto; display: block; min-width: 300px; }
  .combo-hint { font-size: 10.5px; color: var(--muted); margin-top: 8px; display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; align-items: center; }
  .combo-focus-wrap { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .combo-reset { border: 1px solid var(--line); background: var(--soft); color: var(--text); font-size: 10.5px; font-weight: 700; padding: 2px 9px; border-radius: 999px; cursor: pointer; }
  .combo-reset:hover { background: #EFE6DC; }
  .combo-readout {
    display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px;
    margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--line); font-size: 11.5px;
  }
  @media (max-width: 520px) { .combo-readout { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  .ro-item { background: var(--soft); border-radius: 10px; padding: 7px 9px; min-width: 0; }
  .ro-item span { display: block; font-size: 10.5px; color: var(--muted); }
  .ro-item b { font-size: 13px; font-weight: 800; font-variant-numeric: tabular-nums; }
  .ro-sw { display: inline-block; width: 7px; height: 7px; border-radius: 999px; margin-right: 4px; }

  /* 오늘의 처방 */
  .rx-list { display: flex; flex-direction: column; gap: 9px; }
  .rx { background: var(--card); border: 1px solid var(--line); border-radius: 15px; padding: 13px 15px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
  .rx-body { flex: 1; min-width: 200px; }
  .rx-body .why { font-size: 11px; font-weight: 700; color: var(--muted); margin-bottom: 3px; }
  .rx-body .do { font-size: 13px; font-weight: 700; color: var(--text); }
  .btn-copy { border: 1px solid var(--line); background: var(--soft); color: var(--text); font-size: 11.5px; font-weight: 700; padding: 7px 12px; border-radius: 10px; cursor: pointer; white-space: nowrap; }
  .btn-copy:hover { background: #EFE6DC; }
  .toast {
    position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%) translateY(14px);
    background: #1C1917; color: #fff; font-size: 12.5px; font-weight: 700; padding: 9px 16px; border-radius: 999px;
    opacity: 0; pointer-events: none; transition: .18s ease; box-shadow: 0 8px 24px rgba(0,0,0,.18); z-index: 10;
  }
  .toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }

  details.gloss { margin-top: 16px; background: #EFE7DD; border-radius: 12px; padding: 10px 14px; font-size: 12px; color: var(--sub); }
  details.gloss summary { cursor: pointer; font-weight: 700; color: var(--text); list-style: none; }
  details.gloss summary::-webkit-details-marker { display: none; }
  details.gloss ul { margin: 8px 0 0; padding-left: 16px; line-height: 1.65; }

  footer.report-foot { text-align: center; margin-top: 26px; padding: 4px 0; }
  footer.report-foot img { display: block; height: 18px; width: auto; margin: 0 auto; opacity: .72; }
</style>
</head>
<body>
<div class="wrap">

  <header class="head">
    <div class="brand">
      <h1 class="sr-logo"><img class="head-logo" src="/assets/peanut-pick-logo-h.png" alt="Peanut Pick 리포트" width="493" height="112"></h1>
    </div>
    <div class="head-actions">
      <a class="logout-link" href="/report?logout=1">로그아웃</a>
      <span class="updated" id="updatedAt">불러오는 중…</span>
      <button class="icon-btn" id="refreshBtn" type="button" aria-label="새로고침">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M3 12a9 9 0 1 0 3-6.7L3 8"></path>
          <path d="M3 3v5h5"></path>
        </svg>
      </button>
    </div>
  </header>

  <p class="error" id="errorBox" role="alert" hidden></p>

  <!-- 어제까지 요약 (잘한 점 · 부족한 점 · 인사이트) -->
  <div class="pulse">
    <span class="tag" id="pulse-tag">어제 기준 3줄 요약</span>
    <div id="pulse-text">불러오는 중…</div>
  </div>

  <!-- 통합 추이 그래프: 오늘 / 7일 / 30일 / 월별 + 지표 칩 -->
  <div class="combo-card" id="combo-section">
    <div class="combo-head">
      <div>
        <div class="combo-title">한눈에 보는 전체 추이</div>
        <div class="combo-sub">켜 둔 지표의 실제 숫자 기준으로 Y축 자동 맞춤 (큰 숫자를 끄면 작은 선이 크게 보여요)</div>
      </div>
      <div class="mini-seg" id="combo-range">
        <button type="button" data-cr="today">오늘</button>
        <button class="active" type="button" data-cr="7d">7일</button>
        <button type="button" data-cr="30d">30일</button>
        <button type="button" data-cr="monthly">월별</button>
      </div>
    </div>

    <div class="chips" id="combo-chips">
      <button class="chip" type="button" data-s="uv"><i class="sw" style="background:#EA7842"></i>온 사람</button>
      <button class="chip" type="button" data-s="seo"><i class="sw" style="background:#16A34A"></i>검색 유입</button>
      <button class="chip" type="button" data-s="ai"><i class="sw" style="background:#2563EB"></i>AI 비서 호출</button>
      <button class="chip" type="button" data-s="bot"><i class="sw" style="background:#7C3AED"></i>검색·AI 봇</button>
    </div>

    <div class="svg-wrap">
      <svg class="combo" id="combo-svg" viewBox="0 0 680 210" aria-label="통합 추이 그래프"></svg>
    </div>

    <div class="combo-readout" id="combo-readout"></div>
    <div class="combo-hint">
      <span id="combo-range-note">불러오는 중…</span>
      <span class="combo-focus-wrap"><span id="combo-focus-lbl">기간 전체 합계 · 점을 누르면 하루치</span><button type="button" id="combo-focus-reset" class="combo-reset" style="display:none;">전체 합계로</button></span>
    </div>
  </div>

  <!-- 1. 사람 -->
  <div class="sec" style="align-items:center;">
    <div>
      <h2>1. 지금 돈 되는 숫자 <span class="pill human">사람</span></h2>
      <p style="margin-top:2px;">애드센스 · 제휴 수익과 직결</p>
    </div>
    <div class="mini-seg" id="range">
      <button class="active" type="button" data-r="1">오늘</button>
      <button type="button" data-r="7">7일</button>
      <button type="button" data-r="30">30일</button>
      <button type="button" data-r="monthly">월별</button>
    </div>
  </div>

  <div class="kpis">
    <div class="kpi">
      <div class="lbl"><span id="k-uv-lbl">오늘 온 사람</span> <span class="pill live">실측</span></div>
      <div class="val"><span id="k-uv">–</span><small>명</small><small class="yday" id="k-uv-yday"></small></div>
      <div class="sub" id="k-uv-d">–</div>
      <div class="src">브라우저 실행 기기 수 (JS 집계)</div>
    </div>
    <div class="kpi">
      <div class="lbl">검색으로 온 사람 <span class="pill live">실측</span></div>
      <div class="val"><span id="k-seo">–</span><small>명</small></div>
      <div class="sub" id="k-seo-d">–</div>
      <div class="src">Google·Naver 검색 결과 클릭 유입</div>
    </div>
    <div class="kpi">
      <div class="lbl">평균 머문 시간 <span class="pill live">실측</span></div>
      <div class="val"><span id="k-dw">–</span><small id="k-dw-unit"></small></div>
      <div class="sub muted" id="k-dw-d">표본 –회 기준</div>
      <div class="src">열고 닫기까지 평균 체류 시간</div>
    </div>
  </div>

  <div class="rev-strip">
    <div>
      <strong id="k-rev">예상 광고 수익 · –</strong>
      <small id="k-rev-sub">페이지뷰가 쌓이면 가정 RPM 2,000원으로 환산해 보여드려요</small>
    </div>
    <div class="goal">목표까지 가시화</div>
  </div>

  <!-- 온 사람 추이 (7일 / 30일) -->
  <div class="card">
    <div class="chart-head" style="align-items:center;">
      <div>
        <span class="t" id="bars-human-title">최근 7일 온 사람 추이</span>
        <span class="s" style="margin-left:6px;" id="bars-human-sub">불러오는 중…</span>
        <span class="s-badge" id="bars-human-badge"></span>
      </div>
      <div class="mini-seg" id="bars-human-range">
        <button type="button" data-hr="today">오늘</button>
        <button class="active" type="button" data-hr="7">7일</button>
        <button type="button" data-hr="30">30일</button>
        <button type="button" data-hr="monthly">월별</button>
      </div>
    </div>
    <div class="bars7" id="bars-human"></div>
  </div>

  <!-- 어디서 들어왔나 (카톡 · 직접 입력 · 모르는 유입까지 분리 · 사람 섹션 기간 연동) -->
  <div class="card">
    <div class="chart-head">
      <span class="t">어디서 들어왔나</span>
      <span class="s" id="src-sub">불러오는 중…</span>
    </div>
    <div id="src-bars" aria-label="어디서 들어왔나"></div>
    <p class="table-note" id="src-host-note">–</p>
  </div>

  <!-- 어떤 페이지가 먹히나 (정렬 토글 · 사람 섹션 기간 연동) -->
  <div class="card">
    <div class="tbl-head">
      <div>
        <div class="tbl-title">어떤 페이지가 먹히나</div>
        <div class="tbl-sub" id="ch-sub">불러오는 중…</div>
      </div>
      <div class="mini-seg" id="sort">
        <button class="active" type="button" data-s="uv">사람 많은 순</button>
        <button type="button" data-s="dwell">오래 머문 순</button>
      </div>
    </div>
    <table>
      <thead><tr><th>페이지</th><th class="r">온 사람</th><th class="r">머문 시간</th><th class="r">비중</th></tr></thead>
      <tbody id="ch-body"></tbody>
    </table>
    <p class="table-note" id="ch-note">–</p>
  </div>

  <!-- 무료 알림 바텀시트 성과 (2026-12-29) — 노출(alert_show)·카톡 클릭(alert_kakao)·텔레 클릭(alert_tg) -->
  <div class="card" id="alert-card">
    <div class="chart-head">
      <span class="t">무료 알림 팝업 성과</span>
      <span class="s" id="alert-sub">오늘 · 최근 7일</span>
    </div>
    <table>
      <thead><tr><th>기간</th><th class="r">노출</th><th class="r">카톡 클릭</th><th class="r">텔레 클릭</th><th class="r">전환율</th></tr></thead>
      <tbody id="alert-body"><tr><td colspan="5">불러오는 중…</td></tr></tbody>
    </table>
    <p class="table-note">무료 알림 바텀시트가 화면에 표시된 횟수(alert_show)와 카카오톡·텔레그램 버튼 클릭(alert_kakao · alert_tg) 기준 · 전환율 = (카톡+텔레) ÷ 노출</p>
  </div>

  <!-- 네이버 버드 선착순 팝업 성과 (2027-01-03) — 노출(bird_show)·참여 클릭(bird_go)·닫기(bird_close) → /api/alert -->
  <div class="card" id="bird-card">
    <div class="chart-head">
      <span class="t">🐥 네이버 버드 팝업 성과</span>
      <span class="s" id="bird-sub">오늘 · 최근 7일 · 전체(최근 30일)</span>
    </div>
    <table>
      <thead><tr><th>기간</th><th class="r">노출</th><th class="r">참여 클릭</th><th class="r">닫기</th><th class="r">참여율</th><th class="r">닫기율</th></tr></thead>
      <tbody id="bird-body"><tr><td colspan="6">불러오는 중…</td></tr></tbody>
    </table>
    <p class="table-note">네이버 버드 선착순 팝업(#ppBirdPopup)이 화면에 표시된 횟수(bird_show) · 'Npay 3,000원 받기 →' 클릭(bird_go) · '닫기' 버튼 클릭(bird_close) 기준 · 참여율 = 참여 클릭 ÷ 노출 · 닫기율 = 닫기 ÷ 노출 · 헤더 '무료 알림'으로 팝업을 정리한 경우는 닫기로 세지 않음 · /api/alert 익명 집계(쿠키·IP 저장 없음, AI·검색 봇 제외)</p>
  </div>

  <!-- 광고·협업 / Peanut Studio 클릭 (2027-01-02) — 상단 필(header) · /about/ 소개 카드(about) · 푸터(footer) → /api/studio-click -->
  <div class="card" id="studio-card">
    <div class="chart-head">
      <span class="t">광고·협업 · Peanut Studio 클릭</span>
      <span class="s" id="studio-sub">오늘 · 최근 7일</span>
    </div>
    <table>
      <thead><tr><th>기간</th><th class="r">합계</th><th class="r">상단 버튼</th><th class="r">소개 카드</th><th class="r">푸터</th></tr></thead>
      <tbody id="studio-body"><tr><td colspan="5">불러오는 중…</td></tr></tbody>
    </table>
    <p class="table-note">메인 우측 상단 '광고·협업' 필(header) · /about/ 상단 Peanut Studio 소개 카드(about) · 푸터 '광고·협업' 링크(footer) 클릭 수 · /api/studio-click 익명 집계(쿠키·IP 저장 없음, AI·검색 봇 제외)</p>
  </div>

  <!-- 2. AI · 검색 봇 -->
  <div class="sec" style="align-items:center;">
    <div>
      <h2>2. 앞으로 큰 값이 되는 숫자 <span class="pill ai">AI · 검색 봇</span></h2>
      <p style="margin-top:2px;">AI 생태계가 우리 DB를 얼마나 신뢰하는지</p>
    </div>
    <div class="mini-seg" id="ai-kpi-range" role="group" aria-label="KPI 기간" title="위 두 KPI 카드의 기간 (추이 그래프 기간은 아래 [오늘|7일|30일|월별] 토글)">
      <button class="active" type="button" data-ak="1">오늘</button>
      <button type="button" data-ak="7">7일</button>
      <button type="button" data-ak="30">30일</button>
      <button type="button" data-ak="monthly">월별</button>
    </div>
  </div>

  <div class="kpis two">
    <div class="kpi">
      <div class="lbl">AI 비서가 목록 읽어간 횟수 <span class="pill live">실측</span></div>
      <div class="val"><span id="k-ai-feed">–</span><small>회</small></div>
      <div class="sub" id="k-ai-feed-d">–</div>
      <div class="src" id="k-ai-feed-src"><code>/events.json</code> 등 기계용 파일 응답 횟수</div>
    </div>
    <div class="kpi">
      <div class="lbl">검색·AI 봇이 글 수집한 횟수 <span class="pill live">실측</span></div>
      <div class="val"><span id="k-bots">–</span><small>회</small></div>
      <div class="sub" id="k-bots-d">–</div>
      <div class="src">User-Agent가 알려진 공식 봇인 요청</div>
    </div>
  </div>

  <!-- AI 비서 호출 추이 (7일 / 30일) -->
  <div class="card">
    <div class="chart-head" style="align-items:center;">
      <div>
        <span class="t" id="bars-ai-title">최근 7일 AI 비서 호출 추이</span>
        <span class="s" style="margin-left:6px;" id="bars-ai-sub">불러오는 중…</span>
        <span class="s-badge ai" id="bars-ai-badge"></span>
      </div>
      <div class="mini-seg" id="bars-ai-range">
        <button type="button" data-ar="today">오늘</button>
        <button class="active" type="button" data-ar="7">7일</button>
        <button type="button" data-ar="30">30일</button>
        <button type="button" data-ar="monthly">월별</button>
      </div>
    </div>
    <div class="bars7" id="bars-ai"></div>
  </div>

  <div class="two-col">
    <div class="card" style="margin-bottom:0;">
      <div class="tbl-title">어떤 회사가 왔나 <span class="pill live">실측</span></div>
      <div class="tbl-sub" id="bot-company-sub" style="margin-bottom:8px;">User-Agent로 확인된 봇 회사</div>
      <div id="botCompanyList"></div>
      <p class="lrow-note" id="botCompanyNote"></p>
    </div>

    <div class="card" style="margin-bottom:0;">
      <div class="tbl-title">어떤 데이터를 가져갔나 <span class="pill live">일부 실측</span></div>
      <div class="tbl-sub" id="bot-data-sub" style="margin-bottom:8px;">서버가 경로별로 세는 요청</div>
      <div id="botDataList"></div>
      <p class="lrow-note" id="botDataNote"></p>
    </div>
  </div>

  <!-- 3. 오늘의 처방 -->
  <div class="sec">
    <h2>3. 오늘의 처방 <span class="pill plan">자동 제안</span></h2>
    <p>숫자 보고 바로 다음 할 일로 연결</p>
  </div>

  <div class="rx-list" id="rx-list"></div>

  <!-- 용어·출처 접힘 설명 -->
  <details class="gloss">
    <summary>이 숫자는 정확히 어디서 온 건가요? (눌러서 보기 ▾)</summary>
    <ul>
      <li><b>온 사람</b>: 브라우저가 페이지를 열 때 보내는 비콘(<code>/api/visit</code>)으로 셉니다. 쿠키·IP 저장 없음, AI·검색 봇 제외.</li>
      <li><b>검색으로 온 사람</b>: 구글·네이버(검색·블로그)에서 넘어온 방문(Referer·utm 기준).</li>
      <li><b>AI 추천 링크</b>: AI 서비스 Referer 또는 <code>?ref=ai</code>로 들어온 방문입니다.</li>
      <li><b>카톡</b>: 카카오톡 인앱 UA·kakao.com Referer·<code>utm_source=kakao</code>로 들어온 방문. <b>직접 입력</b>은 Referer 없이 주소창·북마크·앱에서 바로 들어온 방문입니다(카톡·인스타 인앱은 각각 카톡·인스타그램으로 분류).</li>
      <li><b>기타 (모르는 유입)</b>: 구글·네이버·AI·X·카톡 등 알려진 채널로 분류되지 않는 외부 Referer 호스트입니다. 호스트 이름은 소문자·<code>www.</code> 제거 후 형식 검증을 거쳐 하루 최대 8개 이름만 저장하고, 상한을 넘거나 형식이 맞지 않으면 <code>unknown</code>으로 합칩니다(경로·쿼리·IP 저장 없음).</li>
      <li><b>평균 머문 시간</b>: 페이지를 떠날 때 1회 보내는 익명 체류 시간(<code>/api/dwell</code>)의 평균(1~1800초).</li>
      <li><b>AI 비서 호출</b>: 화면 없이 <code>/events.json</code>만 요청한 건수 추정치(events.json 일반 요청 − 메인 일반 요청).</li>
      <li><b>통합 추이 마지막 점</b>: 7일·30일(과 오늘 시간별) 그래프에서 마지막 점(오늘·현재 시각)은 아직 진행 중이라 어제→오늘 구간을 점선, 점은 속 빈 원으로 표시합니다.</li>
      <li><b>통합 추이 하단 4칸</b>: 기본은 지금 고른 기간 전체의 합계입니다. 그래프의 점(날짜·시간)을 누르면 그 시점 하루치(시간별은 그 시간) 값으로 바뀌고, 같은 점을 다시 누르거나 「전체 합계로」를 누르면 합계로 돌아옵니다. 기간 토글을 바꾸면 다시 그 기간의 전체 합계로 시작합니다.</li>
      <li><b>12월 28일 00시 보정</b>: 시간별 집계(hourBy)를 12월 28일 00:32에 배포해 그 전에 들어온 12월 28일 방문이 00시 칸에 빠졌습니다. 그날만 00시 칸에 (하루 합계 − 시간별 합) 나머지를 더해 <b>[오늘]</b>과 하단 합계가 실시간 온 사람 수와 맞도록 했습니다(다른 날짜에는 적용 안 함).</li>
      <li><b>시간별 추이(오늘)</b>: 「한눈에 보는 전체 추이」의 <b>[오늘]</b>은 KST 00~23시 시간대별 값입니다. 온 사람(전체 방문)·검색 유입(구글·네이버 검색·블로그 유입)은 사람 기록에, AI 비서 호출(events.json 일반 요청 − 메인 일반 요청)·검색·AI 봇은 봇 기록에 같은 날짜 키의 <code>hourBy</code>로 함께 저장합니다(추가 KV 쓰기 없음, 배포 시점부터 쌓임, 인증된 요청에만 노출).</li>
      <li><b>2번 섹션 KPI 기간</b>: 「AI 비서가 목록 읽어간 횟수」·「검색·AI 봇이 글 수집한 횟수」의 큰 숫자는 섹션 오른쪽 <b>[오늘|7일|30일]</b> 토글로 고르는 기간 값입니다(기본 오늘). 아래 추이 그래프의 <b>[7일|30일]</b> 토글과 '어떤 회사가 왔나'·'어떤 데이터를 가져갔나'는 그래프 기간에 따로 연동됩니다.</li>
      <li><b>AI 답변 유입</b>: AI 답변의 <code>?ref=ai</code>·<code>llms</code>·<code>skill</code> 링크나 AI 서비스 Referer로 들어온 HTML 방문 수(오늘의 처방 근거로 사용).</li>
      <li><b>검색·AI 봇</b>: User-Agent가 알려진 공식 봇(Googlebot·Yeti·GPTBot·ClaudeBot 등) 요청.</li>
      <li><b>어떤 회사가 왔나</b>: User-Agent로 분류한 봇별 합계입니다. 개인 AI 비서의 목록 조회는 User-Agent가 브라우저와 같아 회사 구분이 안 돼 합계로만 셉니다.</li>
      <li><b>단골 서버(3일+ 재방문)</b>: 아직 저장하지 않습니다 — 추후 수집.</li>
      <li><b>데이터 파일별 조회</b>: 서버가 세는 경로는 <code>/</code> · <code>/events.json</code> · <code>/llms.txt</code> 3개입니다. quiz.json·deal.json 등은 추후 수집.</li>
      <li><b>예상 광고 수익</b>: 페이지뷰 × 가정 RPM 2,000원 참고치입니다. 자정 직후 하루 평균이 깎이지 않도록 오늘(진행 중)은 빼고 완료된 날짜의 페이지뷰로 하루 평균을 냅니다. 애드센스 승인 후 실측으로 자동 교체.</li>
      <li><b>12월 27일 새벽 보정</b>: 01:19~07:45 무료 한도 초과 구간은 Cloudflare 실측으로 보정해 화면에 반영합니다(온 사람 +25 · AI 호출 +2,700 등, 원본 KV 무변경).</li>
    </ul>
  </details>

  <footer class="report-foot">
    <img src="/assets/peanut-studio-logo-h.png?v=2" alt="Peanut Studio" width="395" height="80">
  </footer>
</div>

<div class="toast" id="toast">지시 문구 복사했어요</div>

<script>
(function () {
  'use strict';

  var KST = 9 * 60 * 60 * 1000;
  var DOW = '일월화수목금토';
  var WINDOW_DAYS = 30;
  var FETCH_DAYS = 30;
  var GAP_FIX_DATE = '2026-12-27';

  var state = {
    data: null, series: null, loading: false,
    peopleRange: 1, peopleSort: 'uv',
    comboRange: '7d', comboActive: { uv: true, seo: true, ai: true, bot: true }, comboFocus: null,
    humanBars: 7, aiRange: 7, aiKpiRange: 1
  };

  function $(id) { return document.getElementById(id); }
  function num(v) { var n = Number(v); return isFinite(n) ? n : 0; }
  function fmt(n) { return String(Math.round(num(n))).replace(/\\B(?=(\\d{3})+(?!\\d))/g, ','); }
  function clear(node) { while (node && node.firstChild) node.removeChild(node.firstChild); }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }
  function svgEl(tag, attrs) {
    var n = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) { Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); }); }
    return n;
  }
  function pad2(n) { return n < 10 ? '0' + n : '' + n; }
  function addDays(iso, delta) { return new Date(Date.parse(iso + 'T00:00:00Z') + delta * 86400000).toISOString().slice(0, 10); }
  function dateLabel(iso) { return Number(iso.slice(5, 7)) + '.' + Number(iso.slice(8, 10)); }
  // 축 라벨용 두 자리 월.일 (12.01 … 12.28)
  function dateLabel2(iso) { return iso.slice(5, 7) + '.' + iso.slice(8, 10); }
  function dow(iso) { return DOW.charAt(new Date(iso + 'T00:00:00Z').getUTCDay()); }
  function fmtTime(iso) {
    var t = Date.parse(iso);
    if (!isFinite(t)) return '방금 업데이트';
    var d = new Date(t + KST);
    return (d.getUTCMonth() + 1) + '월 ' + d.getUTCDate() + '일 ' + pad2(d.getUTCHours()) + ':' + pad2(d.getUTCMinutes()) + ' 업데이트';
  }
  function trim1(x) { return (Math.round(x * 10) / 10).toString(); }
  function signedPct(cur, prev) {
    if (!prev) return null;
    var pct = Math.round(((cur - prev) / prev) * 1000) / 10;
    return (pct > 0 ? '+' : '') + pct + '%';
  }

  // ── 유입 채널(refBy) — _middleware.js의 REF_BY_KEYS와 같은 순서 ──
  var REF_BY_SOURCES = ['threads', 'x', 'naver_blog', 'naver_search', 'google', 'daum', 'kakao', 'instagram', 'youtube', 'ai', 'direct', 'other'];
  function normRefBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    REF_BY_SOURCES.forEach(function (k) { out[k] = Math.max(0, Math.floor(num(src[k]))); });
    return out;
  }
  function addRefBy(target, src) { REF_BY_SOURCES.forEach(function (k) { target[k] += num(src && src[k]); }); return target; }
  function searchInflow(by) { return num(by && by.google) + num(by && by.naver_search) + num(by && by.naver_blog); }
  function refTotal(by) {
    var s = 0;
    REF_BY_SOURCES.forEach(function (k) { s += num(by && by[k]); });
    return s;
  }
  // 모르는 유입(기타)의 Referer 호스트별 내역 — _middleware.js refHostBy (하루 최대 8개 이름 + unknown)
  function normRefHostBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    Object.keys(src).forEach(function (k) {
      var v = Math.floor(num(src[k]));
      if (v > 0) out[String(k).slice(0, 48)] = v;
    });
    return out;
  }
  function addRefHostBy(target, src) {
    Object.keys(src || {}).forEach(function (k) { target[k] = (target[k] || 0) + num(src[k]); });
    return target;
  }

  // ── 사람 vs 자동화 분리(split) · 데이터 수집기(클라우드, cloudFeed) — _middleware.js와 같은 키 ──
  // 기록이 없는 날(split/cloudFeed 필드 자체가 없음)은 '수집 전', 값 0은 수집 후 0명·0회로 구분한다.
  function normSplit(raw) {
    var s = raw && typeof raw === 'object' ? raw : {};
    return { human: Math.max(0, Math.floor(num(s.human))), auto: Math.max(0, Math.floor(num(s.auto))), internal: Math.max(0, Math.floor(num(s.internal))) };
  }

  // ── AI 답변 유입 출처(refAiBy) ──
  var REF_AI_SOURCES = ['skill', 'llms', 'chatgpt', 'perplexity', 'claude', 'gemini', 'copilot', 'pickle', 'ai_unknown'];
  function normRefAiBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    REF_AI_SOURCES.forEach(function (k) { out[k] = Math.max(0, Math.floor(num(src[k]))); });
    return out;
  }

  // ── 광고·협업 / Peanut Studio 클릭(studioClick) — _middleware.js와 같은 키 (header · about · footer) ──
  var STUDIO_SRCS = ['header', 'about', 'footer'];
  function normStudioClick(raw) {
    var s = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    STUDIO_SRCS.forEach(function (k) { out[k] = Math.max(0, Math.floor(num(s[k]))); });
    return out;
  }
  function studioClickSum(c) { return num(c && c.header) + num(c && c.about) + num(c && c.footer); }
  function addStudioClick(target, src) {
    STUDIO_SRCS.forEach(function (k) { target[k] += num(src && src[k]); });
    return target;
  }

  // ── 채널별 dauBy · dwellBy · pvBy — _middleware.js와 같은 키 ──
  var CH_KEYS = ['main', 'hot', 'food', 'issue', 'trend', 'cafe', 'quiz', 'deal', 'saju', 'lotto', 'detail', 'other'];
  function zeroMap() { var o = {}; CH_KEYS.forEach(function (k) { o[k] = 0; }); return o; }
  function normCountMap(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = zeroMap();
    CH_KEYS.forEach(function (k) { out[k] = Math.max(0, Math.floor(num(src[k]))); });
    return out;
  }
  function addCountMap(target, src) { CH_KEYS.forEach(function (k) { target[k] += num(src && src[k]); }); return target; }
  function normDwell(raw) { var d = raw && typeof raw === 'object' ? raw : {}; return { sumSec: Math.max(0, num(d.sumSec)), count: Math.max(0, num(d.count)) }; }
  function normDwellBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    CH_KEYS.forEach(function (k) { out[k] = normDwell(src[k]); });
    return out;
  }
  function addDwellBy(target, src) {
    CH_KEYS.forEach(function (k) {
      var d = normDwell(src && src[k]);
      target[k].sumSec += d.sumSec;
      target[k].count += d.count;
    });
    return target;
  }
  function avgSec(dw) { return dw && dw.count > 0 ? Math.round(dw.sumSec / dw.count) : null; }

  // ── 시간별 집계(hourBy) — _middleware.js hourBy { "00".."23": { uv, seo, feed, bots } } ──
  function normHourBy(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    Object.keys(src).forEach(function (k) {
      if (!/^(0[0-9]|1[0-9]|2[0-3])$/.test(k)) return;
      var e = src[k] && typeof src[k] === 'object' ? src[k] : {};
      out[k] = {
        uv: Math.max(0, Math.floor(num(e.uv))),
        seo: Math.max(0, Math.floor(num(e.seo))),
        feed: Math.max(0, Math.floor(num(e.feed))),
        bots: Math.max(0, Math.floor(num(e.bots)))
      };
    });
    return out;
  }

  // 봇 이름 맵 (aiBots · searchBots)
  function normBotMap(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    Object.keys(src).forEach(function (k) {
      var name = String(k).slice(0, 48);
      var v = Math.max(0, Math.floor(num(src[k])));
      if (v > 0) out[name] = (out[name] || 0) + v;
    });
    return out;
  }
  function addBotMap(target, src) {
    if (!src || typeof src !== 'object') return target;
    Object.keys(src).forEach(function (k) { target[k] = (target[k] || 0) + num(src[k]); });
    return target;
  }
  // aiBotPaths: { 봇이름: { 경로: n } } → 경로별 합계만 보관
  var BOT_PATH_KEYS = ['/', '/events.json', '/llms.txt'];
  function normBotPaths(raw) {
    var src = raw && typeof raw === 'object' ? raw : {};
    var out = { '/': 0, '/events.json': 0, '/llms.txt': 0 };
    Object.keys(src).forEach(function (bot) {
      var p = src[bot];
      if (!p || typeof p !== 'object') return;
      BOT_PATH_KEYS.forEach(function (k) { out[k] += Math.max(0, num(p[k])); });
    });
    return out;
  }
  function addBotPaths(target, src) { BOT_PATH_KEYS.forEach(function (k) { target[k] += num(src && src[k]); }); return target; }

  // 봇 → [회사, 설명]
  var BOT_INFO = {
    'Googlebot': ['Google', '구글 검색 등록'],
    'Applebot': ['Apple', '애플 검색·Siri'],
    'Yeti': ['Naver', '네이버 검색 등록'],
    'Bingbot': ['Microsoft', '빙 검색 등록'],
    'Daumoa': ['Kakao', '다음 검색 등록'],
    'GPTBot': ['OpenAI', '학습·수집'],
    'OAI-SearchBot': ['OpenAI', 'ChatGPT 답변 인용'],
    'ChatGPT-User': ['OpenAI', 'ChatGPT 사용자 대신 조회'],
    'PerplexityBot': ['Perplexity', '퍼플렉시티 답변 인용'],
    'Perplexity-User': ['Perplexity', '사용자 대신 조회'],
    'ClaudeBot': ['Anthropic', '학습·수집'],
    'Claude-User': ['Anthropic', 'Claude 사용자 대신 조회'],
    'Claude-SearchBot': ['Anthropic', 'Claude 검색 인용'],
    'Anthropic-AI': ['Anthropic', '앤스로픽'],
    'Google-Extended': ['Google', '구글 AI 학습'],
    'Applebot-Extended': ['Apple', '애플 AI 학습'],
    'Bytespider': ['ByteDance', '틱톡 모회사'],
    'CCBot': ['CommonCrawl', '공개 크롤'],
    'Amazonbot': ['Amazon', '아마존'],
    'Meta-ExternalAgent': ['Meta', '메타 AI'],
    'DuckAssistBot': ['DuckDuckGo', '덕덕고 AI'],
    'cohere-ai': ['Cohere', '코히어'],
    'MistralAI-User': ['Mistral', '미스트랄'],
    'YouBot': ['You.com', '유닷컴']
  };
  function botInfo(name) { return BOT_INFO[name] || ['기타 봇', 'User-Agent로 기록됨']; }

  // 화면에 보이는 11개 페이지 (다 쓰는 페이지 포함)
  var CHANNELS = [
    { key: 'main', name: '메인', path: '/' },
    { key: 'detail', name: '이벤트 상세', path: '/e/' },
    { key: 'hot', name: '로그인 없는', path: '/hot/' },
    { key: 'issue', name: '실시간 이슈', path: '/issue/' },
    { key: 'food', name: '오늘의 맛집', path: '/food/' },
    { key: 'cafe', name: '카페·빵집', path: '/cafe/' },
    { key: 'trend', name: '실시간 검색어', path: '/trend/' },
    { key: 'quiz', name: '퀴즈 정답', path: '/quiz/' },
    { key: 'deal', name: '특가·1+1', path: '/deal/' },
    { key: 'saju', name: '사주·궁합', path: '/saju/' },
    { key: 'lotto', name: '사주 로또', path: '/lotto/' }
  ];

  function normDay(date, raw) {
    var d = raw || {};
    var t = d.totals || {};
    var paths = d.paths || {};
    var ai = num(t.ai);
    var search = num(t.search);
    var feedGeneral = num(paths['/events.json'] && paths['/events.json'].general);
    var homeGeneral = num(paths['/'] && paths['/'].general);
    var llmsGeneral = num(paths['/llms.txt'] && paths['/llms.txt'].general);
    var feed = (typeof d.estimatedDirectFeed === 'number' && isFinite(d.estimatedDirectFeed))
      ? num(d.estimatedDirectFeed)
      : Math.max(0, feedGeneral - homeGeneral);
    return {
      date: date,
      dau: num(t.dau), clicks: num(t.clicks), ai: ai, search: search, bots: ai + search,
      general: num(t.general), all: num(t.all), feed: feed,
      feedGeneral: feedGeneral, llmsGeneral: llmsGeneral, homeGeneral: homeGeneral,
      dwell: normDwell(d.dwell), dwellBy: normDwellBy(d.dwellBy),
      aiPromptCopy: num(d.aiPromptCopy), refAi: num(d.refAi), refAiBy: normRefAiBy(d.refAiBy),
      pwaClick: num(d.pwaClick), pwaInstalled: num(d.pwaInstalled), shareClick: num(d.shareClick),
      alertShow: num(d.alertShow), alertKakao: num(d.alertKakao), alertTg: num(d.alertTg),
      birdShow: num(d.birdShow), birdClose: num(d.birdClose), birdGo: num(d.birdGo),
      studioClick: normStudioClick(d.studioClick),
      refBy: normRefBy(d.refBy), refHostBy: normRefHostBy(d.refHostBy), dauBy: normCountMap(d.dauBy), pvBy: normCountMap(d.pvBy),
      hourBy: normHourBy(d.hourBy),
      split: normSplit(d.split), splitHas: !!(d.split && typeof d.split === 'object'),
      cloudFeed: (typeof d.cloudFeed === 'number' && isFinite(d.cloudFeed)) ? Math.max(0, Math.floor(num(d.cloudFeed))) : null,
      agentUniques: num(d.agentUniques),
      aiBots: normBotMap(d.aiBots), searchBots: normBotMap(d.searchBots), aiBotPaths: normBotPaths(d.aiBotPaths),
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
      if (date === GAP_FIX_DATE && row.present) {
        // 새벽 공백 구간(01:19~07:45) Cloudflare 실측·추정 보정 (화면 비교용, 원본 KV 미변경 · pvBy는 무보정)
        row.dau += 25;
        row.feed += 2700;
      }
      days.push(row);
    }
    var firstIdx = WINDOW_DAYS - 1;
    for (var j = 0; j < days.length; j++) { if (days[j].present) { firstIdx = j; break; } }
    return { today: today, days: days, firstIdx: firstIdx };
  }

  function rangeDays(series, range) {
    var start = Math.max(series.firstIdx, WINDOW_DAYS - range);
    return series.days.slice(start);
  }
  // 직전 동일 기간 (데이터가 있는 날만)
  function prevRangeDays(series, range) {
    var end = Math.max(series.firstIdx, WINDOW_DAYS - range);
    var start = Math.max(series.firstIdx, WINDOW_DAYS - range * 2);
    if (start >= end) return [];
    return series.days.slice(start, end);
  }
  function presentDays(series) { return series.days.filter(function (d) { return d.present; }); }
  function pvTotal(pvBy) { var s = 0; CH_KEYS.forEach(function (k) { s += num(pvBy && pvBy[k]); }); return s; }

  // ── 월별 묶음 · 기간 헬퍼 (모든 기간 토글: 오늘 | 7일 | 30일 | 월별) ──
  function monthKey(date) { return String(date).slice(0, 7); }
  function monthGroups(series) {
    var list = presentDays(series);
    var groups = [], idx = {};
    list.forEach(function (d) {
      var key = monthKey(d.date);
      if (!(key in idx)) {
        idx[key] = groups.length;
        groups.push({
          key: key,
          label: Number(key.slice(5, 7)) + '월',
          fullLabel: key.slice(0, 4) + '년 ' + Number(key.slice(5, 7)) + '월',
          days: []
        });
      }
      groups[idx[key]].days.push(d);
    });
    return groups;
  }
  function currentMonthGroup(series) {
    var groups = monthGroups(series);
    var tk = monthKey(series.today);
    for (var i = groups.length - 1; i >= 0; i--) { if (groups[i].key === tk) return groups[i]; }
    return groups.length ? groups[groups.length - 1] : null;
  }
  // 사람 섹션(#range)의 기간 → 날짜 배열. 'monthly'는 기록된 이번 달(없으면 최근 기록 월) 합계.
  function peopleDays(series, range) {
    if (range === 'monthly') { var g = currentMonthGroup(series); return g ? g.days : []; }
    return rangeDays(series, range);
  }
  // AI 섹션 그래프/회사/데이터(#bars-ai-range)의 기간 → 날짜 배열. 'today'는 오늘 하루 행.
  function aiRangeDays(series, mode) {
    if (mode === 'today') return [series.days[WINDOW_DAYS - 1]];
    if (mode === 'monthly') { var g = currentMonthGroup(series); return g ? g.days : []; }
    return rangeDays(series, mode);
  }
  // AI KPI(#ai-kpi-range)의 기간 → 날짜 배열. 1=오늘 / 7 / 30 / 'monthly'
  function aiKpiDays(series, p) {
    if (p === 1) return [series.days[WINDOW_DAYS - 1]];
    if (p === 'monthly') { var g = currentMonthGroup(series); return g ? g.days : []; }
    return rangeDays(series, p);
  }
  // '최근 7일 합계' · '오늘 합계' · '12월 합계' 처럼 기간 합계 문구
  function periodSumPhrase(series, mode) {
    if (mode === 'today') return '오늘 합계';
    if (mode === 'monthly') { var g = currentMonthGroup(series); return (g ? g.label : '이번 달') + ' 합계'; }
    return '최근 ' + mode + '일 합계';
  }
  function monthSummaryText(groups) {
    if (!groups.length) return '기록 없음';
    var totalDays = 0;
    groups.forEach(function (g) { totalDays += g.days.length; });
    if (groups.length === 1) return groups[0].fullLabel + ' · ' + totalDays + '일 집계됨';
    var first = groups[0], last = groups[groups.length - 1];
    var lastTxt = first.key.slice(0, 4) === last.key.slice(0, 4) ? last.label : last.fullLabel;
    return first.fullLabel + ' ~ ' + lastTxt + ' · ' + groups.length + '개월 · ' + totalDays + '일 집계됨';
  }

  function emptyAgg() {
    return {
      dau: 0, clicks: 0, ai: 0, search: 0, bots: 0, general: 0, feed: 0,
      feedGeneral: 0, llmsGeneral: 0, homeGeneral: 0,
      aiPromptCopy: 0, refAi: 0, refAiBy: normRefAiBy(null), agentUniques: 0,
      pwaClick: 0, pwaInstalled: 0, shareClick: 0,
      alertShow: 0, alertKakao: 0, alertTg: 0,
      birdShow: 0, birdClose: 0, birdGo: 0,
      studioClick: normStudioClick(null),
      dwell: { sumSec: 0, count: 0 }, dwellBy: normDwellBy(null), refBy: normRefBy(null), refHostBy: {},
      dauBy: zeroMap(), pvBy: zeroMap(), aiBots: {}, searchBots: {},
      split: { human: 0, auto: 0, internal: 0 }, splitHas: false, cloudFeed: 0, cloudFeedHas: false,
      aiBotPaths: { '/': 0, '/events.json': 0, '/llms.txt': 0 }
    };
  }
  function aggDays(days) {
    var a = emptyAgg();
    (days || []).forEach(function (d) {
      a.dau += d.dau; a.clicks += d.clicks; a.ai += d.ai; a.search += d.search; a.bots += d.bots;
      a.general += d.general; a.feed += d.feed;
      a.feedGeneral += d.feedGeneral; a.llmsGeneral += d.llmsGeneral; a.homeGeneral += d.homeGeneral;
      a.aiPromptCopy += d.aiPromptCopy; a.refAi += d.refAi; a.agentUniques += d.agentUniques;
      REF_AI_SOURCES.forEach(function (k) { a.refAiBy[k] += num(d.refAiBy[k]); });
      a.pwaClick += d.pwaClick; a.pwaInstalled += d.pwaInstalled; a.shareClick += d.shareClick;
      a.alertShow += d.alertShow; a.alertKakao += d.alertKakao; a.alertTg += d.alertTg;
      a.birdShow += d.birdShow; a.birdClose += d.birdClose; a.birdGo += d.birdGo;
      addStudioClick(a.studioClick, d.studioClick);
      a.dwell.sumSec += d.dwell.sumSec; a.dwell.count += d.dwell.count;
      addDwellBy(a.dwellBy, d.dwellBy); addRefBy(a.refBy, d.refBy); addRefHostBy(a.refHostBy, d.refHostBy);
      addCountMap(a.dauBy, d.dauBy); addCountMap(a.pvBy, d.pvBy);
      a.split.human += num(d.split.human); a.split.auto += num(d.split.auto); a.split.internal += num(d.split.internal);
      if (d.splitHas) a.splitHas = true;
      if (d.cloudFeed !== null && d.cloudFeed !== undefined) { a.cloudFeed += num(d.cloudFeed); a.cloudFeedHas = true; }
      addBotMap(a.aiBots, d.aiBots); addBotMap(a.searchBots, d.searchBots);
      addBotPaths(a.aiBotPaths, d.aiBotPaths);
    });
    return a;
  }

  function spanNote(days) {
    if (!days.length) return '데이터 없음';
    var span = dateLabel(days[0].date) + ' ~ ' + dateLabel(days[days.length - 1].date) + ' · ' + days.length + '일';
    return span;
  }
  function periodPhrase(days, range) {
    if (!days.length) return '데이터 없음';
    if (range === 'monthly') {
      var mk = monthKey(days[days.length - 1].date);
      return Number(mk.slice(5, 7)) + '월(' + dateLabel(days[0].date) + '~' + dateLabel(days[days.length - 1].date) + ' · ' + days.length + '일)';
    }
    if (days.length === 1 && (!range || range === 1)) return '오늘(' + dateLabel(days[0].date) + ')';
    if (range && days.length < range) return '최근 ' + range + '일 중 기록 있는 ' + days.length + '일(' + dateLabel(days[0].date) + '~' + dateLabel(days[days.length - 1].date) + ')';
    return '최근 ' + days.length + '일(' + dateLabel(days[0].date) + '~' + dateLabel(days[days.length - 1].date) + ')';
  }

  // ── 축 스케일 (실제 숫자 기준 nice 눈금) ──
  function axisScale(maxVal) {
    if (maxVal <= 0) return { top: 4, step: 1 };
    var rough = maxVal / 4;
    var exp = Math.pow(10, Math.floor(Math.log10(rough)));
    var f = rough / exp;
    var nf = f <= 1 ? 1 : (f <= 2 ? 2 : (f <= 2.5 ? 2.5 : (f <= 5 ? 5 : 10)));
    var step = nf * exp;
    var top = Math.ceil(maxVal / step) * step;
    if (top < maxVal) top += step;
    return { top: top, step: step };
  }
  function tickFmt(v, top) {
    if (v === 0) return '0';
    if (top >= 10000) return trim1(v / 10000) + '만';
    if (top >= 1000) return trim1(v / 1000) + 'k';
    return fmt(v);
  }

  // ══════════════════════════ 어제까지 요약 (잘한 점 · 부족한 점 · 인사이트) ══════════════════════════
  // 진행 중인 오늘은 빼고, 완료된 가장 최근 날(prevDay)과 그 직전 완료일(prev2Day)의 실측만 비교한다.
  function topDwellChannels(agg, limit) {
    var rows = [];
    CHANNELS.forEach(function (c) {
      var avg = avgSec(agg.dwellBy[c.key]);
      if (avg !== null) rows.push({ name: c.name, path: c.path, avg: avg, uv: num(agg.dauBy[c.key]) });
    });
    rows.sort(function (a, b) { return b.avg - a.avg; });
    return rows.slice(0, limit);
  }
  // 완료된 날(오늘 이전 · 기록 있음) 최신순
  function completedDaysDesc(s) {
    var out = [];
    for (var i = s.days.length - 1; i >= 0; i--) {
      var d = s.days[i];
      if (d.present && d.date < s.today) out.push(d);
    }
    return out;
  }
  // 최근 7개 완료일 중 최고값인지 (비교할 날이 3일 이상일 때만)
  function pulseIsRecord(list, val, getter) {
    if (!list || list.length < 3 || !(val > 0)) return false;
    for (var i = 0; i < list.length; i++) { if (getter(list[i]) > val) return false; }
    return true;
  }
  function pulsePctNum(cur, prev) {
    if (!prev) return null;
    return Math.round(((cur - prev) / prev) * 1000) / 10;
  }
  function pulseOneDecimal(x) { return Math.round(x * 10) / 10; }

  function buildPulseModel(s) {
    var done = completedDaysDesc(s);
    if (!done.length) return null;
    var d1 = done[0];
    var d2 = done[1] || null;
    var a1 = aggDays([d1]);
    var rb = a1.refBy;
    var seoOf = function (d) { return searchInflow(d.refBy); };
    var seo = searchInflow(rb);
    var total = refTotal(rb);
    var google = num(rb.google);
    var naverSearch = num(rb.naver_search);
    var naverBlog = num(rb.naver_blog);
    var naver = naverSearch + naverBlog;
    var direct = num(rb.direct);
    var share = total > 0 ? pulseOneDecimal(seo / total * 100) : null;
    var directShare = total > 0 ? pulseOneDecimal(direct / total * 100) : null;
    var dwellAvg = avgSec(d1.dwell);
    var topDw = topDwellChannels(a1, 2);
    var topPage = null;
    CHANNELS.forEach(function (c) {
      var uv = num(a1.dauBy[c.key]);
      if (!topPage || uv > topPage.uv) topPage = { name: c.name, path: c.path, uv: uv };
    });
    var hubs = [];
    CHANNELS.forEach(function (c) {
      if (c.key === 'main' || c.key === 'detail') return;
      hubs.push({ name: c.name, path: c.path, uv: num(a1.dauBy[c.key]) });
    });
    var weakHubs = hubs.filter(function (h) { return h.uv < 10; });
    var zeroHubs = hubs.filter(function (h) { return h.uv === 0; });
    hubs.sort(function (a, b) { return b.uv - a.uv; });
    var last7 = done.slice(0, 7);
    return {
      d1: d1, d2: d2, done: done, last7: last7,
      isAdjacent: !!(d2 && addDays(d1.date, -1) === d2.date),
      dau: d1.dau, dau2: d2 ? d2.dau : null,
      seo: seo, seo2: d2 ? seoOf(d2) : null,
      feed: d1.feed, feed2: d2 ? d2.feed : null,
      bots: d1.bots, bots2: d2 ? d2.bots : null,
      dwellAvg: dwellAvg, dwell2: d2 ? avgSec(d2.dwell) : null,
      topDw: topDw, topPage: topPage,
      hubs: hubs, weakHubs: weakHubs, zeroHubs: zeroHubs, topHub: hubs.length ? hubs[0] : null,
      seoTotal: total, share: share, directShare: directShare,
      google: google, naver: naver, naverSearch: naverSearch, naverBlog: naverBlog, direct: direct,
      record: {
        dau: pulseIsRecord(last7, d1.dau, function (d) { return d.dau; }),
        seo: pulseIsRecord(last7, seo, seoOf),
        feed: pulseIsRecord(last7, d1.feed, function (d) { return d.feed; }),
        bots: pulseIsRecord(last7, d1.bots, function (d) { return d.bots; }),
        dwell: pulseIsRecord(last7, dwellAvg || 0, function (d) { return avgSec(d.dwell) || 0; })
      }
    };
  }

  // 잘한 점 후보 — 완료일 실측에서 가장 긍정적인 지표 1가지를 점수로 고른다.
  function pulseCandidatesGood(m) {
    var out = [];
    var p2 = (m.d2 && !m.isAdjacent) ? dateLabel(m.d2.date) : '그저께';
    function push(type, score, parts) { out.push({ type: type, score: score, parts: parts }); }
    // 1) 온 사람
    if (m.d2 && m.dau2 > 0 && m.dau > m.dau2) {
      push('dau', Math.min(pulsePctNum(m.dau, m.dau2), 500) + Math.log(m.dau + 1) / Math.LN10 * 10 + (m.record.dau ? 20 : 0), [
        '온 사람은 ', { b: fmt(m.dau) + '명' }, '으로 ' + p2 + '(' + fmt(m.dau2) + '명)보다 ', { b: signedPct(m.dau, m.dau2) },
        ' 늘' + (m.record.dau ? '며 최근 7일 중 가장 많았어요.' : '었어요.')
      ]);
    } else if (m.record.dau) {
      push('dau', 100 + Math.log(m.dau + 1) / Math.LN10 * 10, ['온 사람 ', { b: fmt(m.dau) + '명' }, '은 최근 7일 중 가장 많았어요.']);
    }
    // 2) 검색 유입
    if (m.d2 && m.seo2 > 0 && m.seo > m.seo2) {
      push('seo', Math.min(pulsePctNum(m.seo, m.seo2), 500) + Math.log(m.seo + 1) / Math.LN10 * 10 + (m.record.seo ? 20 : 0), [
        '검색 유입은 ', { b: fmt(m.seo) + '명' }, '으로 ' + p2 + '(' + fmt(m.seo2) + '명)보다 ', { b: signedPct(m.seo, m.seo2) },
        ' 늘' + (m.record.seo ? '며 최근 7일 중 가장 많았어요.' : '었어요.')
      ]);
    } else if (m.d2 && m.seo2 === 0 && m.seo > 0) {
      push('seo', 80 + Math.min(m.seo, 50) * 2, [
        '검색 유입은 ', { b: fmt(m.seo) + '명' }, '으로 ' + p2 + '(0명)보다 늘었어요.'
      ]);
    } else if (m.record.seo) {
      push('seo', 95 + Math.log(m.seo + 1) / Math.LN10 * 10, ['검색 유입은 ', { b: fmt(m.seo) + '명' }, '으로 최근 7일 중 가장 많았어요.']);
    }
    // 3) AI 비서 호출
    if (m.d2 && m.feed2 > 0 && m.feed > m.feed2) {
      push('feed', Math.min(pulsePctNum(m.feed, m.feed2), 500) + Math.log(m.feed + 1) / Math.LN10 * 10 + (m.record.feed ? 20 : 0), [
        'AI 비서 호출은 ', { b: fmt(m.feed) + '회' }, '로 ' + p2 + '(' + fmt(m.feed2) + '회)보다 ', { b: signedPct(m.feed, m.feed2) },
        ' 늘' + (m.record.feed ? '며 최근 7일 중 가장 많았어요.' : '었어요.')
      ]);
    } else if (m.record.feed) {
      push('feed', 105 + Math.log(m.feed + 1) / Math.LN10 * 10, ['AI 비서 호출은 ', { b: fmt(m.feed) + '회' }, '로 최근 7일 중 가장 많았어요.']);
    }
    // 4) 평균 체류 시간
    if (m.dwellAvg !== null && m.record.dwell && m.dwellAvg >= 25) {
      push('dwell', 90 + (m.dwellAvg >= 40 ? 15 : 0) + m.dwellAvg * 0.2, [
        '평균 체류 시간은 ', { b: m.dwellAvg + '초' }, '로 최근 7일 중 가장 길었어요.'
      ]);
    } else if (m.dwellAvg !== null && m.dwell2 !== null && m.dwellAvg > m.dwell2 && m.dwellAvg >= 30) {
      push('dwell', 70 + (m.dwellAvg - m.dwell2), [
        '평균 체류 시간은 ', { b: m.dwellAvg + '초' }, '로 ' + p2 + '(' + m.dwell2 + '초)보다 길었어요.'
      ]);
    }
    // 5) 검색·AI 봇
    if (m.d2 && m.bots2 > 0 && m.bots > m.bots2) {
      push('bots', (Math.min(pulsePctNum(m.bots, m.bots2), 500) + Math.log(m.bots + 1) / Math.LN10 * 10) * 0.7, [
        '검색·AI 봇 방문은 ', { b: fmt(m.bots) + '회' }, '로 ' + p2 + '(' + fmt(m.bots2) + '회)보다 ', { b: signedPct(m.bots, m.bots2) }, ' 늘었어요.'
      ]);
    }
    if (!out.length) {
      out.push({
        type: 'none', score: 0,
        parts: m.d2
          ? ['온 사람 ', { b: fmt(m.dau) + '명' }, ' · AI 비서 호출 ', { b: fmt(m.feed) + '회' }, ' — ' + p2 + '보다 늘어난 지표가 없었어요.']
          : ['온 사람 ', { b: fmt(m.dau) + '명' }, ' · AI 비서 호출 ', { b: fmt(m.feed) + '회' }, '로 마감했어요.']
      });
    }
    return out;
  }

  // 부족한 점 후보 — 완료일 실측에서 가장 약한 지표 1가지를 점수로 고른다.
  function pulseCandidatesWeak(m) {
    var out = [];
    var p2 = (m.d2 && !m.isAdjacent) ? dateLabel(m.d2.date) : '그저께';
    function push(type, score, parts) { out.push({ type: type, score: score, parts: parts }); }
    // 1) 온 사람 감소
    if (m.d2 && m.dau2 > 0 && m.dau < m.dau2) {
      push('dau', Math.min(Math.abs(pulsePctNum(m.dau, m.dau2)), 100), [
        '온 사람은 ', { b: fmt(m.dau) + '명' }, '으로 ' + p2 + '(' + fmt(m.dau2) + '명)보다 ', { b: signedPct(m.dau, m.dau2) }, ' 줄었어요.'
      ]);
    }
    // 2) 검색 유입 비중 낮음 / 3) 네이버 검색 유입 0
    if (m.share !== null && m.share < 10) {
      var shareTxt = (m.share === 0 ? '0' : pulseOneDecimal(m.share)) + '%';
      var seoScore = m.share < 5 ? (90 - m.share * 4) : (65 - m.share * 2);
      push('seo', seoScore, [
        '검색 유입은 ', { b: fmt(m.seo) + '명' }, '으로 전체 유입의 ', { b: shareTxt },
        ' — 구글 ' + fmt(m.google) + '명 · 네이버 ' + fmt(m.naver) + '명에 그쳤어요.'
      ]);
    } else if (m.share !== null && m.naverSearch === 0 && (m.google > 0 || m.naverBlog > 0)) {
      push('naver', 55, [
        '네이버 검색 유입은 ', { b: '0명' }, ' — 검색 유입 ' + fmt(m.seo) + '명 중 구글 ' + fmt(m.google) + '명이에요.'
      ]);
    }
    // 4) AI 비서 호출 감소
    if (m.d2 && m.feed2 > 0 && m.feed < m.feed2) {
      push('feed', Math.min(Math.abs(pulsePctNum(m.feed, m.feed2)), 100) * 0.8, [
        'AI 비서 호출은 ', { b: fmt(m.feed) + '회' }, '로 ' + p2 + '(' + fmt(m.feed2) + '회)보다 ', { b: signedPct(m.feed, m.feed2) }, ' 줄었어요.'
      ]);
    }
    // 5) 검색·AI 봇 감소
    if (m.d2 && m.bots2 > 0 && m.bots < m.bots2) {
      push('bots', Math.min(Math.abs(pulsePctNum(m.bots, m.bots2)), 100) * 0.35, [
        '검색·AI 봇 수집은 ', { b: fmt(m.bots) + '회' }, '로 ' + p2 + '(' + fmt(m.bots2) + '회)보다 ', { b: signedPct(m.bots, m.bots2) }, ' 줄었어요.'
      ]);
    }
    // 6) 체류 시간 짧음
    if (m.dwellAvg !== null && m.dwellAvg < 30) {
      push('dwell', (30 - m.dwellAvg) * 2, [
        '평균 체류 시간은 ', { b: m.dwellAvg + '초' }, '로 짧은 편이에요.'
      ]);
    }
    // 7) 허브 방문 한 자릿수
    if (m.weakHubs.length >= 5) {
      var hN = m.hubs.length;
      var wN = m.weakHubs.length;
      var parts;
      if (wN === hN) {
        parts = ['허브 ', { b: hN + '곳' }, ' 모두 방문 10명 미만' + (m.topHub && m.topHub.uv > 0 ? '(최다 ' + m.topHub.name + ' ' + m.topHub.uv + '명)' : '') + '이에요.'];
      } else {
        var zeros = m.zeroHubs.slice(0, 3).map(function (h) { return h.name; }).join('·');
        parts = ['허브 ', { b: hN + '곳' }, ' 중 ', { b: wN + '곳' }, '이 방문 10명 미만' + (m.zeroHubs.length ? ' — ' + zeros + ' 0명' : '') + '이에요.'];
      }
      push('hubs', 45 + wN * 4, parts);
    }
    if (!out.length) {
      out.push({ type: 'none', score: 0, parts: [m.d2 ? p2 + '보다 뚜렷하게 약해진 지표는 없었어요.' : '뚜렷하게 약한 지표는 없었어요.'] });
    }
    return out;
  }

  // 인사이트 — 잘한 점·부족한 점을 엮어 오늘 바로 할 일 1줄.
  function buildPulseInsight(pos, weak, m) {
    var shareTxt = m.share === null ? null : ((m.share === 0 ? '0' : pulseOneDecimal(m.share)) + '%');
    var action;
    if (weak.type === 'seo') {
      action = m.naverSearch === 0
        ? '오늘은 네이버 서치어드바이저 sitemap.xml 재수집과 상위 페이지 제목·설명 키워드 보강부터.'
        : '오늘은 상위 페이지 제목·설명 키워드 보강으로 검색 유입 비중(' + shareTxt + ')을 올려보세요.';
    } else if (weak.type === 'naver') {
      action = '오늘은 네이버 서치어드바이저 sitemap.xml 재수집부터.';
    } else if (weak.type === 'hubs') {
      action = '오늘은 ' + (m.topHub && m.topHub.uv > 0 ? m.topHub.name + '(' + m.topHub.path + ' ' + m.topHub.uv + '명)' : '허브') + ' 제목·설명을 먼저 다듬어 보세요.';
    } else if (weak.type === 'dau') {
      action = '오늘은 메인 첫 화면 카드와 참여 버튼을 먼저 점검하세요.';
    } else if (weak.type === 'feed') {
      action = '오늘은 SKILL.md·llms.txt의 조회 예시와 events.json 링크를 점검하세요.';
    } else if (weak.type === 'dwell') {
      action = '오늘은 ' + (m.topPage && m.topPage.uv > 0 ? m.topPage.name + '(' + m.topPage.path + ')' : '상위 랜딩') + '에서 이벤트 상세로 이어지는 링크를 한 번 더 점검하세요.';
    } else if (weak.type === 'bots') {
      action = '오늘은 sitemap.xml 재제출과 robots.txt·llms.txt를 확인하세요.';
    } else {
      action = ((pos.type === 'none' && m.d2) ? '어제와 그저께 사이에 뚜렷한 변화는 없었어요 — ' : '') + '오늘은 상위 페이지 제목·설명 키워드를 한 번 점검해 보세요.';
    }
    var lead = '';
    if (weak.type === 'seo' && pos.type === 'dau' && m.directShare !== null) lead = '온 사람은 늘었지만 유입의 ' + m.directShare + '%가 직접 입력이에요 — ';
    else if (weak.type === 'seo' && pos.type === 'feed') lead = 'AI 비서 호출이 늘어난 만큼 검색 유입이 받쳐주면 좋아요 — ';
    else if (weak.type === 'seo' && pos.type === 'dwell') lead = '체류는 길지만 검색 유입 비중은 ' + shareTxt + '뿐이에요 — ';
    else if (weak.type === 'seo' && pos.type === 'seo') lead = '검색 유입이 늘고 있지만 아직 전체의 ' + shareTxt + '예요 — ';
    else if (pos.type === 'dau') lead = '온 사람이 늘어난 지금, ';
    else if (pos.type === 'seo') lead = '검색 유입이 올라온 지금, ';
    else if (pos.type === 'feed') lead = 'AI 비서 호출이 늘어난 지금, ';
    else if (pos.type === 'dwell') lead = '체류 시간이 길어진 지금, ';
    else if (pos.type === 'bots') lead = '봇 수집이 늘어난 지금, ';
    return lead + action;
  }

  function pulsePickBest(list) {
    var best = null;
    (list || []).forEach(function (c) { if (!best || c.score > best.score) best = c; });
    return best;
  }
  function appendPulseRow(host, cls, label, parts) {
    var row = el('div', 'pulse-row');
    row.appendChild(el('span', 'pk ' + cls, label));
    var pt = el('span', 'pt');
    (parts || []).forEach(function (p) {
      if (typeof p === 'string') pt.appendChild(document.createTextNode(p));
      else if (p && p.b) pt.appendChild(el('b', '', p.b));
    });
    row.appendChild(pt);
    host.appendChild(row);
  }

  function renderPulse() {
    var s = state.series;
    var host = $('pulse-text');
    var tag = $('pulse-tag');
    clear(host);
    var m = buildPulseModel(s);
    if (!m) {
      if (tag) tag.textContent = '완료된 하루 기준 요약';
      host.appendChild(document.createTextNode('아직 완료된 하루 기록이 없어 어제 기준 요약을 만들 수 없어요.'));
      return;
    }
    var d1 = m.d1;
    var isYday = addDays(s.today, -1) === d1.date;
    if (tag) tag.textContent = (isYday ? '어제(' + dateLabel(d1.date) + ')' : dateLabel(d1.date)) + ' 기준 3줄 요약';
    host.appendChild(el('div', 'pulse-date',
      dateLabel(d1.date) + ' (' + dow(d1.date) + ') 완료 기준' +
      (m.d2 ? ' · ' + (m.isAdjacent ? '그저께 ' : '직전 기록일 ') + dateLabel(m.d2.date) + ' 대비' : '')));
    var pos = pulsePickBest(pulseCandidatesGood(m));
    var weak = pulsePickBest(pulseCandidatesWeak(m));
    appendPulseRow(host, 'good', '잘한 점', pos.parts);
    appendPulseRow(host, 'weak', '부족한 점', weak.parts);
    appendPulseRow(host, 'insight', '인사이트', [buildPulseInsight(pos, weak, m)]);
  }

  // ══════════════════════════ 통합 추이 그래프 ══════════════════════════
  var COMBO_SERIES = [
    { key: 'uv', label: '온 사람', color: '#EA7842', unit: '명' },
    { key: 'seo', label: '검색 유입', color: '#16A34A', unit: '명' },
    { key: 'ai', label: 'AI 비서 호출', color: '#2563EB', unit: '회' },
    { key: 'bot', label: '검색·AI 봇', color: '#7C3AED', unit: '회' }
  ];

  // hourBy 수집을 2026-12-28 00:32 KST에 배포해, 그 전에 들어온 12-28 방문은 하루 합계(dau 등)에는 있지만
  // hourBy["00"]에는 빠져 있다. 그 날짜만 00시 칸에 (하루 합계 − 시간별 합) 나머지를 더해 맞춘다.
  var HOUR_FIX_DATE = '2026-12-28';

  // 오늘(KST) 시간별 행(0..curH) — comboData()의 'today'와 #bars-human/#bars-ai의 'today'가 함께 쓴다.
  function todayHourlyRows(day, curH) {
    var hourBy = (day && day.hourBy) || {};
    var rows = [];
    var sumUv = 0, sumSeo = 0, sumFeed = 0, sumBots = 0;
    for (var h = 0; h <= curH; h++) {
      var e = hourBy[pad2(h)] || {};
      var r = { uv: num(e.uv), seo: num(e.seo), feed: num(e.feed), bots: num(e.bots) };
      sumUv += r.uv; sumSeo += r.seo; sumFeed += r.feed; sumBots += r.bots;
      rows.push(r);
    }
    if (day && day.date === HOUR_FIX_DATE && rows.length) {
      rows[0].uv += Math.max(0, num(day.dau) - sumUv);
      rows[0].seo += Math.max(0, searchInflow(day.refBy) - sumSeo);
      rows[0].feed += Math.max(0, num(day.feed) - sumFeed);
      rows[0].bots += Math.max(0, num(day.bots) - sumBots);
    }
    return rows;
  }

  // 오늘(KST) 시간별 추이 — 00시부터 지금 시간까지, hourBy가 비면 0으로 그린다(가짜 숫자 없음).
  function todayHourlyData() {
    var s = state.series;
    var today = s.today;
    var day = null;
    for (var i = s.days.length - 1; i >= 0; i--) {
      if (s.days[i].date === today) { day = s.days[i]; break; }
    }
    if (!day && state.data && state.data.todaySummary) day = normDay(today, state.data.todaySummary);
    var curH = new Date(Date.now() + KST).getUTCHours();
    var rows = todayHourlyRows(day, curH);
    var out = { labels: [], full: [], uv: [], seo: [], ai: [], bot: [], note: '', any: false, curH: curH };
    for (var h = 0; h <= curH; h++) {
      var key = pad2(h);
      var r = rows[h];
      if (r.uv + r.seo + r.feed + r.bots > 0) out.any = true;
      out.labels.push(key + '시');
      out.full.push('오늘 ' + key + '시');
      out.uv.push(r.uv); out.seo.push(r.seo); out.ai.push(r.feed); out.bot.push(r.bots);
    }
    out.note = '오늘 ' + pad2(curH) + '시까지 · KST 시간별' + (out.any ? '' : ' · 시간별 집계는 배포 시점부터 쌓여요');
    return out;
  }

  function comboData() {
    var s = state.series;
    if (state.comboRange === 'today') return todayHourlyData();
    if (state.comboRange === 'monthly') {
      var list = presentDays(s);
      var groups = [], idx = {};
      list.forEach(function (d) {
        var key = d.date.slice(0, 7);
        if (!(key in idx)) { idx[key] = groups.length; groups.push({ key: key, label: Number(key.slice(5, 7)) + '월', days: [] }); }
        groups[idx[key]].days.push(d);
      });
      var mo = { labels: [], full: [], uv: [], seo: [], ai: [], bot: [], note: '' };
      groups.forEach(function (g) {
        var a = aggDays(g.days);
        mo.labels.push(g.label);
        mo.full.push(g.label + ' (' + dateLabel(g.days[0].date) + '~' + dateLabel(g.days[g.days.length - 1].date) + ' · ' + g.days.length + '일)');
        mo.uv.push(a.dau); mo.seo.push(searchInflow(a.refBy)); mo.ai.push(a.feed); mo.bot.push(a.bots);
      });
      mo.note = '월별 · 현재 ' + groups.length + '개월 집계됨' + (groups.length ? ' (' + mo.full[0] + ')' : '');
      return mo;
    }
    var want = state.comboRange === '7d' ? 7 : 30;
    var days = rangeDays(s, want);
    var out = { labels: [], full: [], uv: [], seo: [], ai: [], bot: [], note: '' };
    days.forEach(function (d) {
      out.labels.push(state.comboRange === '7d' ? dow(d.date) : dateLabel2(d.date));
      out.full.push(dateLabel2(d.date) + ' (' + dow(d.date) + ')');
      out.uv.push(d.dau);
      out.seo.push(searchInflow(d.refBy));
      out.ai.push(d.feed);
      out.bot.push(d.bots);
    });
    out.note = spanNote(days) + (days.length < want ? ' · 데이터가 있는 날만' : '');
    return out;
  }

  function setComboChips() {
    var chips = document.querySelectorAll('#combo-chips .chip');
    Array.prototype.forEach.call(chips, function (c) {
      var k = c.getAttribute('data-s');
      if (state.comboActive[k]) c.classList.remove('off'); else c.classList.add('off');
    });
  }

  // 기본(comboFocus === null)은 기간 전체 합계, 점을 누르면 그 시점 값.
  function comboTotalLabel() {
    if (state.comboRange === 'today') return '오늘 전체 합계 · 점을 누르면 시간치';
    if (state.comboRange === 'monthly') return '월별 전체 합계 · 점을 누르면 그 달';
    return '기간 전체 합계 · 점을 누르면 하루치';
  }

  function drawCombo() {
    var d = comboData();
    var n = d.labels.length;
    var svg = $('combo-svg');
    clear(svg);
    $('combo-range-note').textContent = d.note;
    var resetBtn = $('combo-focus-reset');
    if (!n) {
      $('combo-readout').textContent = '';
      $('combo-focus-lbl').textContent = comboTotalLabel();
      if (resetBtn) resetBtn.style.display = 'none';
      return;
    }
    if (state.comboFocus !== null && (state.comboFocus < 0 || state.comboFocus >= n)) state.comboFocus = null;
    var isFocus = state.comboFocus !== null;

    var W = 680, H = 210, PL = 46, PR = 20, PT = 18, PB = 30;
    var pw = W - PL - PR, ph = H - PT - PB;
    function xAt(i) { return PL + (n === 1 ? pw / 2 : (pw * i) / (n - 1)); }

    // 켜 둔 칩의 실제 최댓값으로만 Y축 스케일
    var rawMax = 0;
    COMBO_SERIES.forEach(function (sr) {
      if (!state.comboActive[sr.key]) return;
      d[sr.key].forEach(function (v) { if (v > rawMax) rawMax = v; });
    });
    var sc = rawMax > 0 ? axisScale(rawMax * 1.05) : { top: 4, step: 1 };
    var yMax = sc.top;

    // 눈금선 + 실제 숫자 라벨
    for (var v = 0; v <= yMax + 1e-9; v += sc.step) {
      var y = PT + ph * (1 - v / yMax);
      svg.appendChild(svgEl('line', { x1: PL, x2: W - PR, y1: y.toFixed(1), y2: y.toFixed(1), stroke: v === 0 ? '#DDD4C8' : '#F1EBE3', 'stroke-width': 1, 'stroke-dasharray': v === 0 ? 'none' : '3,3' }));
      var lab = svgEl('text', { x: PL - 7, y: (y + 3.5).toFixed(1), 'text-anchor': 'end', 'font-size': '10', 'font-weight': '600', fill: '#8C837A' });
      lab.textContent = tickFmt(v, yMax);
      svg.appendChild(lab);
    }

    // 선택 시점 세로 점선 (점을 눌러 선택했을 때만 · 기본 합계 보기에서는 없음)
    if (isFocus) {
      var fx = xAt(state.comboFocus);
      svg.appendChild(svgEl('line', { x1: fx.toFixed(1), y1: PT, x2: fx.toFixed(1), y2: H - PB, stroke: '#1C1917', 'stroke-opacity': '.18', 'stroke-dasharray': '3,3', 'stroke-width': '1.2' }));
    }

    // 오늘(진행 중) 표시: 7일·30일·오늘 시간별 모드의 마지막 점
    var isProgress = state.comboRange === '7d' || state.comboRange === '30d' || state.comboRange === 'today';
    var lastIsProgress = isProgress && n >= 1;
    function lineD(list) {
      return list.map(function (pt, i) { return (i === 0 ? 'M' : 'L') + pt[0].toFixed(1) + ',' + pt[1].toFixed(1); }).join(' ');
    }

    COMBO_SERIES.forEach(function (sr) {
      if (!state.comboActive[sr.key]) return;
      var arr = d[sr.key];
      var pts = arr.map(function (val, i) { return [xAt(i), PT + ph * (1 - val / yMax)]; });
      if (lastIsProgress && n >= 2) {
        // 완료된 날 구간은 실선, 어제→오늘(또는 이전 시각→현재 시각) 마지막 구간만 점선(진행 중)
        if (n >= 3) svg.appendChild(svgEl('path', { d: lineD(pts.slice(0, n - 1)), fill: 'none', stroke: sr.color, 'stroke-width': '2.6', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
        svg.appendChild(svgEl('path', { d: lineD([pts[n - 2], pts[n - 1]]), fill: 'none', stroke: sr.color, 'stroke-width': '2.6', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'stroke-dasharray': '4,4', 'opacity': '0.7' }));
      } else {
        svg.appendChild(svgEl('path', { d: lineD(pts), fill: 'none', stroke: sr.color, 'stroke-width': '2.6', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
      }
      pts.forEach(function (pt, i) {
        var hollow = lastIsProgress && i === n - 1;
        var c = hollow
          ? svgEl('circle', { cx: pt[0].toFixed(1), cy: pt[1].toFixed(1), r: i === state.comboFocus ? '5' : '3.4', fill: '#fff', stroke: sr.color, 'stroke-width': '2.2' })
          : svgEl('circle', { cx: pt[0].toFixed(1), cy: pt[1].toFixed(1), r: i === state.comboFocus ? '4.8' : '2.8', fill: sr.color, stroke: '#fff', 'stroke-width': '1.5' });
        var tt = svgEl('title', null);
        tt.textContent = d.full[i] + ' · ' + sr.label + ' ' + fmt(arr[i]) + sr.unit + (hollow ? ' (진행 중)' : '');
        c.appendChild(tt);
        svg.appendChild(c);
      });
    });

    // X 라벨 + 클릭 영역
    var every = Math.max(1, Math.ceil(n / 7));
    d.labels.forEach(function (lbl, i) {
      var x = xAt(i);
      var isF = i === state.comboFocus;
      if (i === 0 || i === n - 1 || i % every === 0 || isF) {
        var t = svgEl('text', { x: x.toFixed(1), y: H - 8, 'text-anchor': 'middle', 'font-size': '11', 'font-weight': isF ? '800' : '600', fill: isF ? '#1C1917' : '#8C837A' });
        t.textContent = lbl;
        svg.appendChild(t);
      }
      var cw = n === 1 ? pw : pw / (n - 1);
      var x0 = Math.max(PL - 4, x - cw / 2);
      var w0 = Math.min(W - PR, x + cw / 2) - x0;
      var r = svgEl('rect', { x: x0.toFixed(1), y: 0, width: Math.max(4, w0).toFixed(1), height: H, fill: 'transparent', style: 'cursor:pointer' });
      (function (idx) { r.addEventListener('click', function () { state.comboFocus = (state.comboFocus === idx) ? null : idx; drawCombo(); }); })(i);
      svg.appendChild(r);
    });

    if (!isFocus) {
      $('combo-focus-lbl').textContent = comboTotalLabel();
    } else {
      var focusSuffix = '';
      if (state.comboFocus === n - 1 && lastIsProgress) focusSuffix = state.comboRange === 'today' ? ' (진행 중)' : ' (오늘 · 진행 중)';
      $('combo-focus-lbl').textContent = '선택 시점: ' + d.full[state.comboFocus] + focusSuffix;
    }
    if (resetBtn) resetBtn.style.display = isFocus ? '' : 'none';

    var ro = $('combo-readout');
    clear(ro);
    COMBO_SERIES.forEach(function (sr) {
      var val = 0;
      if (isFocus) val = num(d[sr.key][state.comboFocus]);
      else d[sr.key].forEach(function (v) { val += num(v); });
      var item = el('div', 'ro-item');
      if (!state.comboActive[sr.key]) item.style.opacity = '0.35';
      var lab2 = el('span');
      var sw = el('i', 'ro-sw');
      sw.style.background = sr.color;
      lab2.appendChild(sw);
      lab2.appendChild(document.createTextNode(sr.label));
      item.appendChild(lab2);
      item.appendChild(el('b', '', fmt(val) + sr.unit));
      ro.appendChild(item);
    });
  }

  // ══════════════════════════ 1. 사람 섹션 ══════════════════════════
  function setActive(group, attr, value) {
    var btns = document.querySelectorAll(group + ' button');
    Array.prototype.forEach.call(btns, function (b) {
      var on = String(b.getAttribute(attr)) === String(value);
      if (on) b.classList.add('active'); else b.classList.remove('active');
    });
  }

  function renderPeopleKpis() {
    var s = state.series;
    var range = state.peopleRange;
    var days = peopleDays(s, range);
    var agg = aggDays(days);
    var today = s.days[WINDOW_DAYS - 1];
    var yday = s.days[WINDOW_DAYS - 2] || normDay('', null);
    var isOne = range === 1;
    var isMonthly = range === 'monthly';

    $('k-uv-lbl').textContent = isOne ? '오늘 온 사람' : (isMonthly ? (currentMonthGroup(s) ? currentMonthGroup(s).label : '이번 달') + ' 온 사람' : '최근 ' + range + '일 온 사람');
    $('k-uv').textContent = fmt(agg.dau);
    var ydayTxt = $('k-uv-yday');
    if (isOne) {
      // 오늘은 진행 중이라 증감률 대신 어제 인원을 숫자 옆에 옅게 붙이고, 보조 줄은 '오늘 진행 중'
      ydayTxt.textContent = '(어제 ' + fmt(yday.dau) + '명)';
      $('k-uv-d').textContent = '오늘 진행 중';
    } else {
      ydayTxt.textContent = '';
      var sub = '일 평균 ' + fmt(Math.round(agg.dau / Math.max(1, days.length))) + '명';
      if (isMonthly) {
        if (days.length) sub += ' · ' + dateLabel(days[0].date) + '~' + dateLabel(days[days.length - 1].date) + ' ' + days.length + '일 집계';
      } else {
        var prevDays = prevRangeDays(s, range);
        if (prevDays.length === range) {
          var p = signedPct(agg.dau, aggDays(prevDays).dau);
          if (p) sub += ' · 이전 기간 대비 ' + p;
        }
      }
      $('k-uv-d').textContent = sub;
    }

    var seoIn = searchInflow(agg.refBy);
    $('k-seo').textContent = fmt(seoIn);
    $('k-seo-d').textContent = '구글 ' + fmt(num(agg.refBy.google)) + ' · 네이버 ' + fmt(num(agg.refBy.naver_search) + num(agg.refBy.naver_blog));

    var dwAvg = avgSec(agg.dwell);
    if (dwAvg !== null) { $('k-dw').textContent = fmt(dwAvg); $('k-dw-unit').textContent = '초'; }
    else { $('k-dw').textContent = '–'; $('k-dw-unit').textContent = ''; }
    $('k-dw-d').textContent = '표본 ' + fmt(agg.dwell.count) + '회 기준';

    // 예상 광고 수익 — 실제 페이지뷰(pvBy) 기준, 가정 RPM 2,000원.
    // 자정 직후엔 오늘 페이지뷰가 몇 분치뿐이라 하루 평균을 깎으므로 오늘(진행 중)은 빼고 완료된 날짜만으로 계산한다.
    var todayDate = s.today;
    var doneDays = days.filter(function (d) { return d.date < todayDate && pvTotal(d.pvBy) > 0; });
    var revNote = '(오늘 제외) ';
    if (!doneDays.length && isOne) {
      // '오늘' 선택 시: 오늘을 뺀 가장 최근 완료일(어제 등) 하루 기준
      var prevDone = s.days.filter(function (d) { return d.date < todayDate && pvTotal(d.pvBy) > 0; });
      if (prevDone.length) {
        doneDays = [prevDone[prevDone.length - 1]];
        revNote = '전일(' + dateLabel(doneDays[0].date) + ') 기준 · 오늘은 진행 중이라 제외 · ';
      }
    }
    var revPv = 0;
    doneDays.forEach(function (d) { revPv += pvTotal(d.pvBy); });
    if (revPv > 0 && doneDays.length > 0) {
      var daily = revPv / doneDays.length;
      var monthPv = Math.round(daily * 30);
      var won = monthPv * 2; // RPM 2,000원 = 페이지뷰 1회당 2원
      var wonTxt = won >= 10000 ? trim1(won / 10000) + '만 원' : fmt(won) + '원';
      $('k-rev').textContent = '예상 광고 수익 · 월 약 ' + wonTxt;
      $('k-rev-sub').textContent = revNote + '페이지뷰 ' + fmt(revPv) + '회(완료 ' + doneDays.length + '일) → 하루 ' + fmt(Math.round(daily)) + '회 × 30일 × 가정 RPM 2,000원 · 애드센스 승인 후 실측으로 교체';
    } else {
      $('k-rev').textContent = '예상 광고 수익 · 아직 완료된 하루 기록이 없어요';
      $('k-rev-sub').textContent = '완료된 하루의 페이지뷰가 쌓이면 가정 RPM 2,000원으로 환산해 보여드려요(오늘 진행 중인 날은 제외)';
    }

    // 어디서 들어왔나 — 직접·카톡·모르는 유입까지 나눠서
    var rb = agg.refBy;
    var g = num(rb.google);
    var nv = num(rb.naver_search) + num(rb.naver_blog);
    var aiRef = num(rb.ai);
    var xRef = num(rb.x);
    var kk = num(rb.kakao);
    var snsOther = num(rb.threads) + num(rb.instagram) + num(rb.youtube) + num(rb.daum);
    var direct = num(rb.direct);
    var other = num(rb.other);
    var total = refTotal(rb);
    var rows = [
      { label: '구글 검색', n: g },
      { label: '네이버 검색', n: nv },
      { label: 'AI 추천 링크', n: aiRef },
      { label: 'X', n: xRef },
      { label: '카톡', n: kk }
    ];
    if (snsOther > 0) rows.push({ label: 'SNS 기타 (스레드·인스타·유튜브·다음)', n: snsOther });
    rows.push({ label: '직접 입력', n: direct });
    rows.push({ label: '기타 (모르는 유입)', n: other });

    var maxN = 1;
    rows.forEach(function (r) { if (r.n > maxN) maxN = r.n; });
    // 사람 vs 자동화 분리 2행 — 기존 행과 눈금(maxN)·순서·스타일은 그대로 두고 아래에만 붙인다. 기록 없는 날은 '수집 전'.
    rows.push({ label: '일반 직접(사람 추정)', n: agg.splitHas ? num(agg.split.human) : 0, na: !agg.splitHas });
    rows.push({ label: '자동화 브라우저(클라우드·Linux)', n: agg.splitHas ? num(agg.split.auto) : 0, na: !agg.splitHas });
    var srcHost = $('src-bars');
    clear(srcHost);
    rows.forEach(function (r) {
      var row = el('div', 'row-bar');
      row.appendChild(el('div', '', r.label));
      var track = el('div', 'track');
      var fill = el('div', 'fill');
      fill.style.width = (!r.na && r.n > 0 ? Math.min(100, Math.max(2, Math.round(r.n / maxN * 100))) : 0) + '%';
      track.appendChild(fill);
      row.appendChild(track);
      if (r.na) {
        var naCell = el('div', 'rnum', '수집 전');
        naCell.style.color = 'var(--muted)'; naCell.style.fontWeight = '600';
        row.appendChild(naCell);
        row.setAttribute('aria-label', r.label + ' 수집 전');
      } else {
        row.appendChild(el('div', 'rnum', fmt(r.n) + '명'));
        row.setAttribute('aria-label', r.label + ' ' + fmt(r.n) + '명');
      }
      srcHost.appendChild(row);
    });
    $('src-sub').textContent = periodPhrase(days, range) + ' · 총 ' + fmt(total) + '건';

    // 모르는 유입(기타)의 Referer 호스트 내역 — refHostBy (새로 쌓이는 항목)
    var hostMap = agg.refHostBy || {};
    var hostKeys = Object.keys(hostMap).filter(function (k) { return num(hostMap[k]) > 0; });
    if (hostKeys.length) {
      hostKeys.sort(function (a, b) { return (hostMap[b] - hostMap[a]) || (a < b ? -1 : (a > b ? 1 : 0)); });
      var hparts = hostKeys.slice(0, 5).map(function (k) { return (k === 'unknown' ? '이름 불명' : k) + ' ' + fmt(hostMap[k]) + '회'; });
      $('src-host-note').textContent = '모르는 유입 호스트 · ' + hparts.join(' · ') + (hostKeys.length > 5 ? ' 외 ' + (hostKeys.length - 5) + '곳' : '');
    } else if (other > 0) {
      $('src-host-note').textContent = '모르는 유입 ' + fmt(other) + '명은 호스트 내역 전에 쌓인 기록이에요 — 새 유입부터 Referer 호스트 이름을 짧게 기록해 여기에 표시돼요.';
    } else {
      $('src-host-note').textContent = '모르는 유입(기타) 없음';
    }
  }

  // 무료 알림 바텀시트 성과 — 오늘 · 최근 7일 (alert_show · alert_kakao · alert_tg → /api/alert)
  function renderAlertCard() {
    var s = state.series;
    var body = $('alert-body');
    if (!s || !body) return;
    var todayRow = s.days[WINDOW_DAYS - 1];
    var weekDays = s.days.slice(-7);
    var wk = aggDays(weekDays);
    var rows = [
      { label: '오늘 (' + dateLabel(s.today) + ')', show: todayRow.alertShow, kakao: todayRow.alertKakao, tg: todayRow.alertTg },
      { label: '최근 7일', show: wk.alertShow, kakao: wk.alertKakao, tg: wk.alertTg }
    ];
    clear(body);
    rows.forEach(function (r) {
      var tr = el('tr');
      tr.appendChild(el('td', '', r.label));
      tr.appendChild(el('td', 'r', fmt(r.show)));
      tr.appendChild(el('td', 'r', fmt(r.kakao)));
      tr.appendChild(el('td', 'r', fmt(r.tg)));
      var show = num(r.show), clicks = num(r.kakao) + num(r.tg);
      var rate = show > 0 ? trim1(clicks / show * 100) + '%' : '–';
      tr.appendChild(el('td', 'r', rate));
      body.appendChild(tr);
    });
    var sub = $('alert-sub');
    if (sub) {
      sub.textContent = (num(wk.alertShow) > 0 || num(todayRow.alertShow) > 0)
        ? '노출 대비 클릭 전환율 = (카톡+텔레) ÷ 노출'
        : '아직 기록 없음 — 배포 직후 첫 팝업부터 집계';
    }
  }

  // 네이버 버드 선착순 팝업 성과 — 오늘 · 최근 7일 · 전체(최근 30일) (bird_show · bird_go · bird_close → /api/alert)
  function renderBirdCard() {
    var s = state.series;
    var body = $('bird-body');
    if (!s || !body) return;
    var todayRow = s.days[WINDOW_DAYS - 1];
    var wk = aggDays(s.days.slice(-7));
    var all = aggDays(s.days);
    var rows = [
      { label: '오늘 (' + dateLabel(s.today) + ')', show: todayRow.birdShow, go: todayRow.birdGo, close: todayRow.birdClose },
      { label: '최근 7일', show: wk.birdShow, go: wk.birdGo, close: wk.birdClose },
      { label: '전체 (최근 30일)', show: all.birdShow, go: all.birdGo, close: all.birdClose }
    ];
    clear(body);
    rows.forEach(function (r) {
      var tr = el('tr');
      tr.appendChild(el('td', '', r.label));
      tr.appendChild(el('td', 'r', fmt(r.show)));
      tr.appendChild(el('td', 'r', fmt(r.go)));
      tr.appendChild(el('td', 'r', fmt(r.close)));
      var show = num(r.show), go = num(r.go), cl = num(r.close);
      tr.appendChild(el('td', 'r', show > 0 ? trim1(go / show * 100) + '%' : '–'));
      tr.appendChild(el('td', 'r', show > 0 ? trim1(cl / show * 100) + '%' : '–'));
      body.appendChild(tr);
    });
    var sub = $('bird-sub');
    if (sub) {
      sub.textContent = num(all.birdShow) > 0
        ? '참여율 = 참여 클릭 ÷ 노출 · 닫기율 = 닫기 ÷ 노출'
        : '아직 기록 없음 — 배포 직후 첫 노출부터 집계';
    }
  }

  // 광고·협업 / Peanut Studio 클릭 — 오늘 · 최근 7일 (header · about · footer → /api/studio-click)
  function renderStudioCard() {
    var s = state.series;
    var body = $('studio-body');
    if (!s || !body) return;
    var todayRow = s.days[WINDOW_DAYS - 1];
    var wk = aggDays(s.days.slice(-7));
    var rows = [
      { label: '오늘 (' + dateLabel(s.today) + ')', c: todayRow.studioClick },
      { label: '최근 7일', c: wk.studioClick }
    ];
    clear(body);
    rows.forEach(function (r) {
      var tr = el('tr');
      tr.appendChild(el('td', '', r.label));
      tr.appendChild(el('td', 'r', fmt(studioClickSum(r.c))));
      tr.appendChild(el('td', 'r', fmt(num(r.c.header))));
      tr.appendChild(el('td', 'r', fmt(num(r.c.about))));
      tr.appendChild(el('td', 'r', fmt(num(r.c.footer))));
      body.appendChild(tr);
    });
    var sub = $('studio-sub');
    if (sub) {
      sub.textContent = studioClickSum(wk.studioClick) > 0
        ? '합계 = 상단 버튼 + 소개 카드 + 푸터'
        : '아직 기록 없음 — 배포 직후 첫 클릭부터 집계';
    }
  }

  function renderChannelTable() {
    var s = state.series;
    var range = state.peopleRange;
    var days = peopleDays(s, range);
    var agg = aggDays(days);

    var rows = CHANNELS.map(function (c, i) {
      var uv = num(agg.dauBy[c.key]);
      var avg = avgSec(agg.dwellBy[c.key]);
      return { name: c.name, path: c.path, uv: uv, dwell: avg, idx: i };
    });
    // 비중 = 표 전체(11개 페이지) 온 사람 합 대비 해당 페이지 비율
    var totalUv = 0;
    rows.forEach(function (r) { totalUv += r.uv; });
    function shareText(uv) {
      if (totalUv <= 0) return '—';
      if (uv <= 0) return '0%';
      var share = (uv / totalUv) * 100;
      if (share < 0.1) return '<0.1%';
      if (share < 10) {
        var one = share.toFixed(1);
        return (one === '10.0' ? '10' : one) + '%';
      }
      return Math.round(share) + '%';
    }

    if (state.peopleSort === 'dwell') {
      rows.sort(function (a, b) {
        var da = a.dwell === null ? -1 : a.dwell, db = b.dwell === null ? -1 : b.dwell;
        return (db - da) || (b.uv - a.uv) || (a.idx - b.idx);
      });
    } else {
      rows.sort(function (a, b) {
        var da = a.dwell === null ? -1 : a.dwell, db = b.dwell === null ? -1 : b.dwell;
        return (b.uv - a.uv) || (db - da) || (a.idx - b.idx);
      });
    }
    var maxV = 1;
    rows.forEach(function (r) { if (r.uv > maxV) maxV = r.uv; });

    var body = $('ch-body');
    clear(body);
    rows.forEach(function (r) {
      var tr = el('tr');
      var tdName = el('td');
      tdName.appendChild(el('b', '', r.name));
      tdName.appendChild(el('span', 'ch-path', r.path));
      tr.appendChild(tdName);

      var tdUv = el('td', 'r');
      tdUv.appendChild(document.createTextNode(fmt(r.uv) + '명'));
      var pbar = el('span', 'pbar');
      var fill = el('i');
      fill.style.width = (r.uv > 0 ? Math.max(3, Math.round(r.uv / maxV * 100)) : 0) + '%';
      pbar.appendChild(fill);
      tdUv.appendChild(pbar);
      tr.appendChild(tdUv);

      var tdDw = el('td', 'r', r.dwell === null ? '—' : r.dwell + '초');
      tr.appendChild(tdDw);

      var share = shareText(r.uv);
      var tdShare = el('td', 'r', share);
      tdShare.style.fontWeight = '700';
      tdShare.style.color = share === '—' ? '#8C837A' : 'var(--sub)';
      tr.appendChild(tdShare);
      body.appendChild(tr);
    });

    $('ch-sub').textContent = periodPhrase(days, range) + ' 기준 · ' + rows.length + '개 페이지';
    $('ch-note').textContent = '온 사람 = 페이지별 브라우저 방문(중복 포함) · 머문 시간 = 페이지를 떠날 때 보낸 평균 체류 · 비중 = 표 전체 방문 중 해당 페이지 비율';
  }

  // ══════════════════════════ 막대 그래프 ══════════════════════════
  function renderBars7(host, days, key, cls) {
    host.className = 'bars7';
    host.style.gridTemplateColumns = 'repeat(' + Math.max(1, days.length) + ', minmax(0, 1fr))';
    clear(host);
    var max = 1;
    days.forEach(function (d) { if (num(d[key]) > max) max = num(d[key]); });
    days.forEach(function (d, i) {
      var v = num(d[key]);
      var isToday = i === days.length - 1;
      var col = el('div', 'bcol' + (cls ? ' ' + cls : '') + (isToday ? ' today' : ''));
      col.setAttribute('title', dateLabel(d.date) + ' (' + dow(d.date) + ') · ' + fmt(v) + (cls === 'ai' ? '회' : '명'));
      col.appendChild(el('div', 'num', fmt(v)));
      var bar = el('div', 'bar');
      bar.style.height = (v > 0 ? Math.max(8, Math.round(v / max * 100)) : 0) + '%';
      col.appendChild(bar);
      col.appendChild(el('div', 'day', dow(d.date)));
      host.appendChild(col);
    });
  }

  // 30일 막대 라벨 간격: 라벨 폭 약 24px 기준으로 최대 6개(첫날 + 균등 간격 + 마지막 오늘)만 고른다.
  //   인접 라벨(또는 오늘 라벨)과 너무 가까우면 건너뛴다.
  function bar30LabelIndices(n, plotW) {
    if (n <= 1) return [0];
    var colW = (plotW > 0 ? plotW : 260) / n;
    var minGap = Math.max(1, Math.ceil(24 / Math.max(1, colW))); // 약 24px 라벨 폭
    var maxLabels = 6;
    var step = Math.max(minGap, Math.ceil((n - 1) / (maxLabels - 1)));
    var idx = [0];
    for (var i = step; i <= n - 2; i += step) {
      if ((n - 1) - i < minGap) break; // 마지막 라벨과 너무 가까움
      if (i - idx[idx.length - 1] < minGap) continue;
      idx.push(i);
      if (idx.length >= maxLabels - 1) break;
    }
    idx.push(n - 1);
    return idx;
  }

  // 동적 막대 그래프(30일 · 오늘 시간별 · 월별 공용) — items: [{ v, lbl, title, highlight }]
  function renderBarsDynamic(host, items, cls, unit) {
    host.className = 'b30-wrap';
    // renderBars7이 남긴 인라인 grid-template-columns(repeat(N,…))가 .b30-wrap(46px 1fr)을 덮지 않게 지운다.
    host.style.gridTemplateColumns = '';
    clear(host);
    var n = items.length;
    if (!n) return;
    var max = 1;
    items.forEach(function (it) { if (num(it.v) > max) max = num(it.v); });
    var sc = axisScale(max * 1.05);
    var top = sc.top;

    var yax = el('div', 'b30-yaxis');
    yax.appendChild(el('span', '', fmt(top) + unit));
    yax.appendChild(el('span', '', fmt(Math.round(top / 2))));
    yax.appendChild(el('span', '', '0'));
    host.appendChild(yax);

    var plot = el('div', 'b30-plot');
    var grid = el('div', 'b30-grid');
    for (var gi = 0; gi < 5; gi++) grid.appendChild(el('i'));
    plot.appendChild(grid);

    var bars = el('div', 'bars30' + (cls === 'ai' ? ' ai' : ''));
    // 실제 막대 수로 전체 폭을 고르게 채운다(고정 30칸 X)
    bars.style.gridTemplateColumns = 'repeat(' + n + ', minmax(0, 1fr))';
    var hostW = Number(host.clientWidth) || 0;
    var plotW = hostW > 60 ? hostW - 52 : 300; // 46px 축 + 6px 간격
    var labelIdx = bar30LabelIndices(n, plotW);
    var labelSet = {};
    labelIdx.forEach(function (i) { labelSet[i] = true; });
    items.forEach(function (it, i) {
      var v = num(it.v);
      var col = el('div', 'bcol' + (it.highlight ? ' today' : ''));
      col.setAttribute('title', it.title);
      var bar = el('div', 'bar');
      bar.style.height = (v > 0 ? Math.max(3, Math.round(v / top * 100)) : 0) + '%';
      col.appendChild(bar);
      col.appendChild(el('div', 'day', labelSet[i] ? it.lbl : ''));
      bars.appendChild(col);
    });
    plot.appendChild(bars);
    host.appendChild(plot);
  }

  function renderBarsDays(host, days, key, cls, unit) {
    var n = days.length;
    var items = days.map(function (d, i) {
      var v = num(d[key]);
      return {
        v: v,
        lbl: dateLabel2(d.date),
        title: dateLabel2(d.date) + ' (' + dow(d.date) + ')' + (i === n - 1 ? ' · 오늘' : '') + ' · ' + fmt(v) + unit,
        highlight: i === n - 1
      };
    });
    renderBarsDynamic(host, items, cls, unit);
  }

  // 오늘 시간별(hourBy) 막대 items — field: 'dau' | 'feed'
  function hourlyBarItems(hourField, unit) {
    var hr = todayHourlyData();
    var arr = hourField === 'feed' ? hr.ai : hr.uv;
    var items = arr.map(function (v, h) {
      return {
        v: v,
        lbl: pad2(h) + '시',
        title: '오늘 ' + pad2(h) + '시 · ' + fmt(v) + unit,
        highlight: h === arr.length - 1
      };
    });
    return { items: items, any: hr.any, curH: hr.curH };
  }

  // 월별 막대 items — key: 'dau' | 'feed'
  function monthBarItems(series, key, unit) {
    var groups = monthGroups(series);
    return groups.map(function (g, i) {
      var a = aggDays(g.days);
      var v = key === 'feed' ? a.feed : a.dau;
      return {
        v: v,
        lbl: g.label,
        title: g.fullLabel + ' (' + dateLabel(g.days[0].date) + '~' + dateLabel(g.days[g.days.length - 1].date) + ' · ' + g.days.length + '일) · ' + fmt(v) + unit,
        highlight: i === groups.length - 1
      };
    });
  }

  // 부제를 덩어리(줄바꿈 단위)로 나눠 쓴다 — 줄바꿈 때 '·'만 홀로 떨어지지 않게 한다.
  function setSubChunks(subId, parts) {
    var sub = $(subId);
    clear(sub);
    parts.forEach(function (p, i) {
      if (i > 0) sub.appendChild(document.createTextNode(' '));
      sub.appendChild(el('span', 'sub-chunk', p));
    });
  }
  function setBarsSub(subId, days, mode) {
    var parts = [spanNote(days)];
    if (days.length < mode) parts.push('데이터가 있는 날만');
    setSubChunks(subId, parts);
  }
  function setBadge(node, text) {
    node.textContent = text || '';
    node.style.display = text ? '' : 'none';
  }

  function renderHumanBars() {
    if (!state.series) return;
    var s = state.series;
    var mode = state.humanBars;
    var host = $('bars-human');
    var badge = $('bars-human-badge');
    if (mode === 'today') {
      var hb = hourlyBarItems('dau', '명');
      $('bars-human-title').textContent = '오늘 온 사람 추이 (시간별)';
      var parts = ['오늘 00시 ~ ' + pad2(hb.curH) + '시', 'KST 시간별'];
      if (!hb.any) parts.push('시간별 집계는 배포 시점부터 쌓여요');
      setSubChunks('bars-human-sub', parts);
      setBadge(badge, hb.any ? '현재 ' + pad2(hb.curH) + '시까지' : '');
      renderBarsDynamic(host, hb.items, '', '명');
      return;
    }
    if (mode === 'monthly') {
      var mg = monthGroups(s);
      $('bars-human-title').textContent = '월별 온 사람 추이';
      setSubChunks('bars-human-sub', [monthSummaryText(mg)]);
      setBadge(badge, '');
      renderBarsDynamic(host, monthBarItems(s, 'dau', '명'), '', '명');
      return;
    }
    var days = rangeDays(s, mode);
    $('bars-human-title').textContent = '최근 ' + mode + '일 온 사람 추이';
    setBarsSub('bars-human-sub', days, mode);
    setBadge(badge, '오늘 막대 강조');
    if (mode === 7) renderBars7(host, days, 'dau', '');
    else renderBarsDays(host, days, 'dau', '', '명');
  }

  function renderAiBars() {
    if (!state.series) return;
    var s = state.series;
    var mode = state.aiRange;
    var host = $('bars-ai');
    var badge = $('bars-ai-badge');
    if (mode === 'today') {
      var hb = hourlyBarItems('feed', '회');
      $('bars-ai-title').textContent = '오늘 AI 비서 호출 추이 (시간별)';
      var parts = ['오늘 00시 ~ ' + pad2(hb.curH) + '시', 'KST 시간별'];
      if (!hb.any) parts.push('시간별 집계는 배포 시점부터 쌓여요');
      setSubChunks('bars-ai-sub', parts);
      setBadge(badge, hb.any ? '현재 ' + pad2(hb.curH) + '시까지' : '');
      renderBarsDynamic(host, hb.items, 'ai', '회');
      return;
    }
    if (mode === 'monthly') {
      var mg = monthGroups(s);
      $('bars-ai-title').textContent = '월별 AI 비서 호출 추이';
      setSubChunks('bars-ai-sub', [monthSummaryText(mg)]);
      setBadge(badge, '');
      renderBarsDynamic(host, monthBarItems(s, 'feed', '회'), 'ai', '회');
      return;
    }
    var days = rangeDays(s, mode);
    $('bars-ai-title').textContent = '최근 ' + mode + '일 AI 비서 호출 추이';
    setBarsSub('bars-ai-sub', days, mode);
    setBadge(badge, '오늘 막대 강조');
    if (mode === 7) renderBars7(host, days, 'feed', 'ai');
    else renderBarsDays(host, days, 'feed', 'ai', '회');
  }

  // ══════════════════════════ 2. AI · 검색 봇 섹션 ══════════════════════════
  function renderAiKpis() {
    var s = state.series;
    var p = state.aiKpiRange; // KPI 기간: 1=오늘(기본) / 7 / 30 / 'monthly'
    var agg = aggDays(aiKpiDays(s, p));
    var gAgg = aggDays(aiRangeDays(s, state.aiRange)); // 추이 그래프·회사·데이터 토글 기간
    var today = s.days[WINDOW_DAYS - 1];

    $('k-ai-feed').textContent = fmt(agg.feed);
    $('k-ai-feed-src').textContent = (p === 1
      ? '오늘 값 · ' + periodSumPhrase(s, state.aiRange) + ' ' + fmt(gAgg.feed) + '회'
      : periodSumPhrase(s, p)) + ' · /events.json 등 기계용 파일 응답 횟수';

    var sub = $('k-ai-feed-d');
    clear(sub);
    sub.appendChild(document.createTextNode('오늘 고유 출처 ' + fmt(today.agentUniques) + '곳 · 단골 서버(3일+) '));
    sub.appendChild(el('span', 'pill plan', '추후 수집'));

    $('k-bots').textContent = fmt(agg.bots);
    $('k-bots-d').textContent = p === 1
      ? '오늘 검색 봇 ' + fmt(today.search) + ' · AI 봇 ' + fmt(today.ai) + ' · ' + periodSumPhrase(s, state.aiRange) + ' ' + fmt(gAgg.bots) + '회'
      : '검색 봇 ' + fmt(agg.search) + ' · AI 봇 ' + fmt(agg.ai) + ' · ' + periodSumPhrase(s, p) + ' ' + fmt(agg.bots) + '회';
  }

  function renderBotCompany() {
    var days = aiRangeDays(state.series, state.aiRange);
    var agg = aggDays(days);
    var host = $('botCompanyList');
    clear(host);
    var map = {};
    [agg.searchBots, agg.aiBots].forEach(function (m) {
      Object.keys(m).forEach(function (k) { if (num(m[k]) > 0) map[k] = (map[k] || 0) + num(m[k]); });
    });
    var list = Object.keys(map).map(function (k) { return { name: k, n: map[k] }; })
      .sort(function (a, b) { return (b.n - a.n) || (a.name < b.name ? -1 : (a.name > b.name ? 1 : 0)); });

    $('bot-company-sub').textContent = 'User-Agent로 확인된 봇 회사 · ' + periodSumPhrase(state.series, state.aiRange);
    if (!list.length) {
      host.appendChild(el('div', 'lrow', '이 기간 기록된 봇이 없어요'));
    } else {
      var top = list.slice(0, 6);
      var rest = list.slice(6);
      top.forEach(function (r) {
        var info = botInfo(r.name);
        var row = el('div', 'lrow');
        var left = el('div');
        left.appendChild(el('strong', '', r.name));
        left.appendChild(el('small', '', info[0] + ' · ' + info[1]));
        row.appendChild(left);
        row.appendChild(el('b', '', fmt(r.n) + '회'));
        host.appendChild(row);
      });
      clear($('botCompanyNote'));
      var note = $('botCompanyNote');
      var noteTxt = '합산 = 검색 봇 ' + fmt(agg.search) + '회 + AI 봇 ' + fmt(agg.ai) + '회. 개인 AI 비서 목록 조회(' + fmt(agg.feed) + '회 추정)는 User-Agent가 브라우저와 같아 회사 구분이 안 돼요.';
      if (rest.length) noteTxt += ' 그 밖에 ' + rest.map(function (r) { return r.name + ' ' + fmt(r.n); }).join(' · ') + '.';
      note.textContent = noteTxt;
    }
  }

  function renderBotData() {
    var days = aiRangeDays(state.series, state.aiRange);
    var agg = aggDays(days);
    var host = $('botDataList');
    clear(host);
    var rows = [
      { name: 'events.json', desc: '무료 이벤트 전체 목록', n: agg.feedGeneral },
      { name: 'llms.txt', desc: 'AI 에이전트용 안내서', n: agg.llmsGeneral },
      { name: '메인 HTML /', desc: '사람·봇 합산 일반 요청', n: agg.homeGeneral },
      { name: 'quiz.json', desc: '오늘의 퀴즈 정답 10선', n: null },
      { name: 'deal.json', desc: '오늘의 특가·1+1 10선', n: null },
      { name: 'food.json · cafe.json', desc: '맛집·카페 TOP 10', n: null },
      { name: 'issue.json · trend.json', desc: '이슈·실검 TOP 10', n: null },
      { name: '데이터 수집기(클라우드)', desc: '클라우드 ASN(AWS·GCP 등) events.json 요청', n: agg.cloudFeedHas ? agg.cloudFeed : null, naText: agg.cloudFeedHas ? '' : '수집 전' }
    ];
    rows.forEach(function (r) {
      var row = el('div', 'lrow');
      var left = el('div');
      left.appendChild(el('strong', '', r.name));
      left.appendChild(el('small', '', r.desc));
      row.appendChild(left);
      if (r.n === null) row.appendChild(el('span', 'lrow-na', r.naText || '추후 수집'));
      else row.appendChild(el('b', '', fmt(r.n) + '회'));
      host.appendChild(row);
    });
    $('bot-data-sub').textContent = '서버가 경로별로 세는 요청 · ' + periodSumPhrase(state.series, state.aiRange);
    var botTotal = agg.aiBotPaths['/'] + agg.aiBotPaths['/events.json'] + agg.aiBotPaths['/llms.txt'];
    var note = '서버가 경로를 세는 파일은 / · /events.json · /llms.txt 3개뿐이라 나머지는 추후 수집으로 표시해요.';
    if (botTotal > 0) {
      note += ' AI 봇만 따로 보면 / ' + fmt(agg.aiBotPaths['/']) + '회 · events.json ' + fmt(agg.aiBotPaths['/events.json']) + '회 · llms.txt ' + fmt(agg.aiBotPaths['/llms.txt']) + '회.';
    }
    $('botDataNote').textContent = note;
  }

  // ══════════════════════════ 3. 오늘의 처방 ══════════════════════════
  function buildPrescriptions() {
    var s = state.series;
    var today = s.days[WINDOW_DAYS - 1];
    var yday = s.days[WINDOW_DAYS - 2] || normDay('', null);
    var last7 = rangeDays(s, 7);
    var a7 = aggDays(last7);
    var out = [];

    // 1) 체류 1위 페이지
    var dwellTop = topDwellChannels(aggDays([today]), 1);
    if (!dwellTop.length) dwellTop = topDwellChannels(a7, 1);
    if (dwellTop.length) {
      var ch = dwellTop[0];
      var chDef = CHANNELS.filter(function (c) { return c.name === ch.name; })[0] || { path: ch.path };
      if (ch.uv > 0 && ch.uv < 30) {
        out.push({
          why: '이유 · ' + ch.name + '(' + chDef.path + ') 체류 ' + ch.avg + '초로 1위인데 방문자 ' + ch.uv + '명뿐',
          do: chDef.path === '/saju/' ? '제목·설명에 "무료 만세력·오늘의 운세" 키워드 보강' : ch.name + ' 페이지 제목·설명에 핵심 키워드 보강',
          copy: '피넛Pick ' + chDef.path + ' 제목과 설명에 핵심 키워드 보강해줘'
        });
      } else {
        out.push({
          why: '이유 · ' + ch.name + '(' + chDef.path + ') 체류 ' + ch.avg + '초로 1위 · 방문자 ' + ch.uv + '명',
          do: ch.name + ' 상단에서 바로 다음 페이지(이벤트 상세)로 이어지는 링크를 한 번 더 점검',
          copy: '피넛Pick ' + chDef.path + ' 상단에서 이벤트 상세로 가는 링크 위치 점검해줘'
        });
      }
    }

    // 2) AI 비서 호출 · AI 답변 유입
    if (a7.feed > 0 || a7.refAi > 0) {
      out.push({
        why: '이유 · 최근 7일 AI 비서 호출 ' + fmt(a7.feed) + '회(오늘 ' + fmt(today.feed) + '회) · AI 답변 유입 ' + fmt(a7.refAi) + '명',
        do: 'SKILL.md·llms.txt 상단에 quiz.json·deal.json 조회 예시 추가',
        copy: 'SKILL.md와 llms.txt 상단에 quiz.json, deal.json 조회 예시 추가해줘'
      });
    }

    // 3) 검색 유입
    var seo7 = searchInflow(a7.refBy);
    var total7 = refTotal(a7.refBy);
    var g7 = num(a7.refBy.google);
    var ns7 = num(a7.refBy.naver_search);
    var nb7 = num(a7.refBy.naver_blog);
    if (total7 > 0) {
      var share = total7 > 0 ? (Math.round(seo7 / total7 * 1000) / 10) : 0;
      var doTxt, copyTxt;
      if (ns7 === 0) {
        doTxt = '네이버 검색 유입 0 — 서치어드바이저에서 sitemap.xml 재수집 요청';
        copyTxt = '네이버 서치어드바이저에서 sitemap.xml 재수집 요청해줘';
      } else {
        doTxt = '검색 유입 상위 페이지 제목·설명 키워드 보강';
        copyTxt = '검색 유입 상위 페이지 제목·설명 키워드 보강해줘';
      }
      out.push({
        why: '이유 · 최근 7일 검색 유입 ' + fmt(seo7) + '명(전체 ' + fmt(total7) + '건의 ' + share + '%) · 구글 ' + fmt(g7) + ' · 네이버 ' + fmt(ns7 + nb7),
        do: doTxt,
        copy: copyTxt
      });
    }

    // 4) 사람 추이 (데이터가 적을 때 보강)
    if (out.length < 3 && yday.dau > 0) {
      var pct = signedPct(today.dau, yday.dau);
      out.push({
        why: '이유 · 오늘 온 사람 ' + fmt(today.dau) + '명 (어제 ' + fmt(yday.dau) + '명' + (pct ? ' · ' + pct : '') + ')',
        do: '오늘의 줍줍 카드가 처음 화면에 바로 보이는지 점검',
        copy: '오늘의 줍줍 카드가 메인 첫 화면에 바로 보이는지 점검해줘'
      });
    }

    return out.slice(0, 3);
  }

  function renderPrescriptions() {
    var host = $('rx-list');
    clear(host);
    var items = buildPrescriptions();
    if (!items.length) {
      host.appendChild(el('div', 'rx', '아직 처방을 만들 데이터가 없어요.'));
      return;
    }
    items.forEach(function (it) {
      var card = el('div', 'rx');
      var body = el('div', 'rx-body');
      body.appendChild(el('div', 'why', it.why));
      body.appendChild(el('div', 'do', it.do));
      card.appendChild(body);
      var btn = el('button', 'btn-copy', '지시 복사');
      btn.setAttribute('type', 'button');
      btn.setAttribute('data-copy', it.copy);
      btn.addEventListener('click', function () { copyText(it.copy); });
      card.appendChild(btn);
      host.appendChild(card);
    });
  }

  // ══════════════════════════ 복사 · 토스트 ══════════════════════════
  var toastTimer = null;
  function showToast(msg) {
    var t = $('toast');
    if (!t) return;
    t.textContent = msg;
    t.classList.add('show');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove('show'); }, 1800);
  }
  function fallbackCopy(text) {
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      if (typeof document.execCommand === 'function') document.execCommand('copy');
      document.body.removeChild(ta);
    } catch (e) {}
  }
  function copyText(text) {
    function done() { showToast('지시 문구 복사했어요'); }
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        navigator.clipboard.writeText(text).then(done, function () { fallbackCopy(text); done(); });
        return;
      }
    } catch (e) {}
    fallbackCopy(text);
    done();
  }

  // ══════════════════════════ 전체 렌더 ══════════════════════════
  function renderPeopleSection() {
    renderPeopleKpis();
    renderChannelTable();
  }
  function renderAiSection() {
    renderAiKpis();
    renderBotCompany();
    renderBotData();
  }
  function renderAll() {
    if (!state.data) return;
    state.series = buildSeries(state.data);
    $('updatedAt').textContent = state.data.generatedAt ? fmtTime(state.data.generatedAt) : state.series.today + ' 기준';
    renderPulse();
    setComboChips();
    drawCombo();
    renderPeopleSection();
    renderAlertCard();
    renderBirdCard();
    renderStudioCard();
    renderHumanBars();
    renderAiSection();
    renderAiBars();
    renderPrescriptions();
  }

  // ══════════════════════════ 이벤트 ══════════════════════════
  function bindGroup(selector, attr, fn) {
    var btns = document.querySelectorAll(selector);
    Array.prototype.forEach.call(btns, function (b) {
      b.addEventListener('click', function () { fn(b.getAttribute(attr)); });
    });
  }

  function bindAll() {
    bindGroup('#range button', 'data-r', function (v) {
      var p = v === 'monthly' ? 'monthly' : Number(v);
      if (p !== 1 && p !== 7 && p !== 30 && p !== 'monthly') return;
      state.peopleRange = p;
      setActive('#range', 'data-r', p);
      renderPeopleSection();
    });
    bindGroup('#bars-human-range button', 'data-hr', function (v) {
      state.humanBars = v === 'today' ? 'today' : (v === 'monthly' ? 'monthly' : (Number(v) === 30 ? 30 : 7));
      setActive('#bars-human-range', 'data-hr', state.humanBars);
      renderHumanBars();
    });
    bindGroup('#bars-ai-range button', 'data-ar', function (v) {
      state.aiRange = v === 'today' ? 'today' : (v === 'monthly' ? 'monthly' : (Number(v) === 30 ? 30 : 7));
      setActive('#bars-ai-range', 'data-ar', state.aiRange);
      renderAiSection();
      renderAiBars();
    });
    bindGroup('#ai-kpi-range button', 'data-ak', function (v) {
      var p = v === 'monthly' ? 'monthly' : Number(v);
      state.aiKpiRange = (p === 7 || p === 30 || p === 'monthly') ? p : 1;
      setActive('#ai-kpi-range', 'data-ak', state.aiKpiRange);
      renderAiKpis();
    });
    bindGroup('#sort button', 'data-s', function (v) {
      state.peopleSort = v === 'dwell' ? 'dwell' : 'uv';
      setActive('#sort', 'data-s', state.peopleSort);
      renderChannelTable();
    });
    bindGroup('#combo-range button', 'data-cr', function (v) {
      if (v !== 'today' && v !== '7d' && v !== '30d' && v !== 'monthly') return;
      state.comboRange = v;
      state.comboFocus = null;
      setActive('#combo-range', 'data-cr', v);
      drawCombo();
    });
    var fr = $('combo-focus-reset');
    if (fr) fr.addEventListener('click', function () { state.comboFocus = null; drawCombo(); });
    var chips = document.querySelectorAll('#combo-chips .chip');
    Array.prototype.forEach.call(chips, function (c) {
      c.addEventListener('click', function () {
        var k = c.getAttribute('data-s');
        state.comboActive[k] = !state.comboActive[k];
        setComboChips();
        drawCombo();
      });
    });
    var rb = $('refreshBtn');
    if (rb) rb.addEventListener('click', load);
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
    if (btn) { btn.classList.add('is-loading'); btn.disabled = true; }

    fetchStats(FETCH_DAYS)
      .then(function (data) {
        state.data = data;
        $('errorBox').hidden = true;
        renderAll();
      })
      .catch(function (err) {
        var box = $('errorBox');
        box.textContent = '통계를 불러오지 못했어요. 잠시 후 다시 눌러 주세요.' + (err && err.message ? ' (' + err.message + ')' : '');
        box.hidden = false;
      })
      .then(function () {
        state.loading = false;
        if (btn) { btn.classList.remove('is-loading'); btn.disabled = false; }
      });
  }

  bindAll();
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
  return redirectResponse('/report', { 'set-cookie': [authCookieHeader(token), clearLegacyStatsCookieHeader(), statsCookieHeader(token)] });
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
    return redirectResponse('/report', { 'set-cookie': [clearCookieHeader(), clearStatsCookieHeader(), clearLegacyStatsCookieHeader()] });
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
  // 브라우저가 인증된 GET /report 를 열면, jupjup_stats_auth 쿠키(Path=/api)를 새로 발급한다.
  // 그래야 대시보드의 /api/stats 요청이 인증되어 쿠팡 파트너스·TOP5·refAiBy 가 '–'로 비지 않고,
  // 관리자 API(/api/survey-2027/admin, /api/pm-event/admin)도 같은 쿠키로 통과한다.
  // (/api 쿠키는 /report 요청에 실려 오지 않으므로, 인증된 GET /report 마다 새 토큰을 받아 만료를 30일 연장한다.)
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
      extraHeaders['set-cookie'] = [clearLegacyStatsCookieHeader(), statsCookieHeader(await issueAuthToken(secret, nowMs))];
    }
  }
  return htmlResponse(renderDashboardPage(), 200, extraHeaders);
}
