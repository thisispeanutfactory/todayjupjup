// 오늘의 줍줍 — 비공개 성장 리포트 (/report) — Cloudflare Pages Functions
//
// 공개 저장소(thisispeanutfactory/todayjupjup)에 비밀번호 원문을 두지 않는다.
// Cloudflare Pages 프로젝트 환경변수(Encrypted Secret) REPORT_KEY 값과
// POST 본문의 비밀번호를 상수 시간 비교해서 일치하면 HttpOnly 서명 쿠키를 30일 발급한다.
//
// - GET  /report              : 쿠키가 유효하면 대시보드 HTML, 아니면 비밀번호 입력 폼만.
// - POST /report              : 비밀번호(key) 검증 → 성공 시 서명 쿠키 발급 후 303 → /report.
// - GET  /report?logout=1     : 쿠키 삭제 후 303 → /report.
// - GET  /report?titles=1     : (인증 필요) 이벤트 id → 제목·기관명 JSON. events.json을 ASSETS에서 직접 읽어
//                               /events.json 일반 요청 집계(추정 피드 호출)를 오염시키지 않는다.
//
// 검색·AI 노출 차단: 모든 응답에 X-Robots-Tag: noindex, nofollow, noarchive,
// HTML에 <meta name="robots" content="noindex, nofollow">, robots.txt는 Disallow: /report.
// (sitemap.xml·llms.txt·llms-full.txt에는 넣지 않는다.)

const COOKIE_NAME = 'jupjup_report_auth';
const COOKIE_MAX_AGE_SEC = 30 * 24 * 60 * 60; // 30일
const AUTH_TOKEN_PREFIX = 'jupjup-report-auth-v1:';
const MAX_SUBMITTED_LENGTH = 512;

const CF_ANALYTICS_URL = 'https://dash.cloudflare.com/580e5b758e9e04a3fab7e8363aaf4599/web-analytics';
const SITE_URL = 'https://todayjupjup.pages.dev/';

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
  return new Response(null, {
    status: 303,
    headers: Object.assign({}, COMMON_HEADERS, { location }, extraHeaders || {}),
  });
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
<meta name="theme-color" content="#F6F7F9">
<title>오늘의 줍줍 성장 리포트 (비공개)</title>
<style>
  :root {
    --ground: #F6F7F9; --card: #FFFFFF; --fill: #F1F3F5; --text: #111214; --quiet: #6B7078; --faint: #9AA0A8;
    --line: rgb(17 18 20 / .07);
    --people: #2563EB; --click: #EA7842; --accent-soft: rgb(234 120 66 / .13);
    --ai: #7C3AED; --search: #64748B;
    --red: #B3261E; --red-soft: #FBEAE8; --key: #111214; --on-key: #FFFFFF;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --ground: #101114; --card: #1B1D22; --fill: rgb(255 255 255 / .07); --text: #F4F5F7; --quiet: #B6BAC4; --faint: #7E8490;
      --line: rgb(255 255 255 / .08);
      --people: #60A5FA; --click: #F08B57; --accent-soft: rgb(240 139 87 / .16);
      --ai: #A78BFA; --search: #94A3B8;
      --red: #FF9A92; --red-soft: rgb(255 154 146 / .14); --key: #F4F5F7; --on-key: #111214;
    }
  }
  *, *::before, *::after { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  body {
    background: var(--ground); color: var(--text);
    font-family: Pretendard, system-ui, -apple-system, 'Apple SD Gothic Neo', 'Noto Sans KR', sans-serif;
    font-size: 15px; line-height: 1.45; font-variant-numeric: tabular-nums; word-break: keep-all;
    -webkit-font-smoothing: antialiased; -webkit-tap-highlight-color: transparent;
  }
  h1, h2, h3, p { margin: 0; }
  [hidden] { display: none !important; }

  .wrap {
    width: 100%; max-width: 1200px; margin: 0 auto;
    padding: max(16px, env(safe-area-inset-top)) 16px calc(32px + env(safe-area-inset-bottom));
    display: flex; flex-direction: column; gap: 14px;
  }
  @media (min-width: 900px) { .wrap { padding: 28px 28px 44px; gap: 18px; } }

  .head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; padding: 2px 2px 0; }
  .head-title { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  h1 { font-size: 21px; font-weight: 800; letter-spacing: -0.025em; line-height: 1.25; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  @media (min-width: 900px) { h1 { font-size: 28px; } }
  .badge { font-size: 11.5px; font-weight: 700; padding: 3px 9px; border-radius: 999px; background: var(--accent-soft); color: var(--click); letter-spacing: 0; }
  .updated { font-size: 12.5px; color: var(--quiet); }
  .head-actions { display: flex; gap: 8px; flex: none; }
  .btn-ghost {
    display: inline-flex; align-items: center; justify-content: center; gap: 5px;
    min-height: 40px; padding: 0 14px; border-radius: 12px; border: 0;
    background: var(--card); color: var(--text); font: inherit; font-size: 13px; font-weight: 600;
    text-decoration: none; cursor: pointer; transition: transform 120ms ease-out, opacity 120ms ease-out;
  }
  .btn-ghost:active { transform: scale(.96); }
  .btn-ghost.is-loading { opacity: .55; pointer-events: none; }

  .error { background: var(--red-soft); color: var(--red); border-radius: 14px; padding: 12px 14px; font-size: 13px; font-weight: 600; }

  .kpis { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  @media (min-width: 900px) { .kpis { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; } }
  .kpi { background: var(--card); border-radius: 18px; padding: 16px 16px 14px; display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .kpi-label { font-size: 12.5px; font-weight: 600; color: var(--quiet); display: flex; align-items: center; gap: 5px; white-space: nowrap; }
  .kpi-num { display: flex; align-items: baseline; gap: 3px; margin-top: 4px; font-size: 30px; font-weight: 800; line-height: 1.05; letter-spacing: -0.03em; }
  @media (min-width: 900px) { .kpi-num { font-size: 36px; } }
  .kpi-num .unit { font-size: 13px; font-weight: 600; color: var(--quiet); letter-spacing: 0; }
  .kpi-people .kpi-num { color: var(--people); }
  .kpi-click .kpi-num { color: var(--click); }
  .kpi-sub { font-size: 11.5px; color: var(--quiet); line-height: 1.4; }

  .mini-kpis { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
  @media (max-width: 640px) { .mini-kpis { grid-template-columns: 1fr; } }
  .mini { background: var(--card); border-radius: 14px; padding: 12px 14px; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .mini-label { font-size: 12px; font-weight: 600; color: var(--quiet); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .mini b { font-size: 20px; font-weight: 800; letter-spacing: -0.02em; }
  .mini-sub { font-size: 11.5px; color: var(--quiet); }

  .card { background: var(--card); border-radius: 18px; padding: 18px; display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  @media (min-width: 900px) { .card { padding: 20px 22px; } }
  .card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  h2 { font-size: 16px; font-weight: 700; letter-spacing: -0.015em; line-height: 1.3; }
  .sub-note { font-size: 12px; color: var(--quiet); margin-top: 2px; }
  .seg { display: inline-flex; background: var(--fill); border-radius: 12px; padding: 3px; gap: 2px; flex: none; }
  .seg-btn { min-height: 36px; padding: 0 12px; border: 0; border-radius: 9px; background: transparent; color: var(--quiet); font: inherit; font-size: 12.5px; font-weight: 700; cursor: pointer; transition: background 120ms ease-out, color 120ms ease-out; }
  .seg-btn[aria-pressed="true"] { background: var(--card); color: var(--text); box-shadow: 0 1px 3px rgb(0 0 0 / .10); }

  .legend { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 11.5px; color: var(--quiet); min-height: 16px; }
  .legend span { display: inline-flex; align-items: center; gap: 5px; }
  .legend i { width: 9px; height: 9px; border-radius: 2px; display: inline-block; }

  .chart { width: 100%; min-width: 0; overflow-x: auto; }
  .bars { display: grid; grid-template-columns: repeat(14, minmax(0, 1fr)); gap: 4px; align-items: end; }
  .bar-col { display: flex; flex-direction: column; align-items: center; gap: 4px; min-width: 0; padding: 0; border: 0; background: transparent; color: inherit; font: inherit; cursor: pointer; border-radius: 10px 10px 0 0; }
  .bar-val { font-size: 10px; font-weight: 700; color: var(--quiet); line-height: 1.1; min-height: 11px; white-space: nowrap; }
  .bar-plot { width: 100%; height: 150px; display: flex; flex-direction: column-reverse; align-items: center; justify-content: flex-start; padding: 0 2px; border-radius: 8px 8px 0 0; }
  @media (min-width: 900px) { .bar-plot { height: 190px; } }
  .bar-col.is-selected .bar-plot { background: var(--fill); }
  .bar { display: block; flex: none; width: 62%; max-width: 28px; border-radius: 4px 4px 0 0; }
  .bar-dau { background: var(--people); }
  .bar-clicks { background: var(--click); }
  .bar-ai { background: var(--ai); }
  .bar-search { background: var(--search); }
  .bar-plot .bar-search:not(:last-child) { border-radius: 0; }
  .bar.is-zero { height: 2px; opacity: .25; }
  .bar-x { font-size: 10.5px; color: var(--quiet); padding-bottom: 4px; white-space: nowrap; }
  .bar-col.is-today .bar-x, .bar-col.is-selected .bar-x { color: var(--text); font-weight: 700; }
  @media (max-width: 480px) {
    .bars { gap: 2px; }
    .bar-val { font-size: 8.5px; letter-spacing: -0.02em; }
    .bar-x { font-size: 9.5px; }
    .bar-plot { height: 128px; }
    .bar { width: 78%; }
  }

  .chart-foot { background: var(--fill); border-radius: 12px; padding: 10px 12px; font-size: 12px; color: var(--quiet); line-height: 1.6; display: flex; flex-wrap: wrap; gap: 2px 14px; align-items: baseline; }
  .chart-foot b { color: var(--text); font-weight: 700; }
  .chart-foot .cf-head { color: var(--text); font-weight: 700; }

  .cols { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
  @media (min-width: 900px) { .cols { grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); gap: 18px; align-items: start; } }

  .top-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .top-item { display: flex; align-items: flex-start; gap: 10px; padding: 10px 0; border-top: 1px solid var(--line); }
  .top-item:first-child { border-top: 0; padding-top: 0; }
  .top-rank { flex: none; width: 20px; text-align: right; font-size: 12.5px; font-weight: 700; color: var(--faint); padding-top: 1px; }
  .top-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .top-title { font-size: 13.5px; font-weight: 600; line-height: 1.35; overflow-wrap: anywhere; }
  .top-meta { font-size: 11.5px; color: var(--quiet); overflow-wrap: anywhere; }
  .top-count { flex: none; font-size: 13px; font-weight: 800; color: var(--click); padding-top: 1px; }
  .top-empty { font-size: 12.5px; color: var(--quiet); line-height: 1.55; padding: 2px 0 4px; list-style: none; }

  .bot-cols { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
  @media (max-width: 520px) { .bot-cols { grid-template-columns: 1fr; } }
  h3 { font-size: 12.5px; font-weight: 700; color: var(--quiet); margin: 0 0 6px; }
  .bot-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; }
  .bot-item { display: flex; flex-direction: column; gap: 3px; padding: 6px 0; border-top: 1px solid var(--line); }
  .bot-item:first-child { border-top: 0; }
  .bot-row { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .bot-name { font-size: 12.5px; font-weight: 600; overflow-wrap: anywhere; }
  .bot-num { font-size: 12px; color: var(--quiet); white-space: nowrap; }
  .bot-num b { font-size: 13px; color: var(--text); font-weight: 800; }
  .bot-bar { height: 4px; border-radius: 999px; background: var(--fill); overflow: hidden; }
  .bot-bar i { display: block; height: 100%; border-radius: 999px; }
  .bot-ai .bot-bar i { background: var(--ai); }
  .bot-search .bot-bar i { background: var(--search); }
  .bot-empty { font-size: 12px; color: var(--quiet); padding: 4px 0; list-style: none; }

  .links { display: flex; flex-wrap: wrap; gap: 8px; }
  .btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 46px; padding: 0 18px; border-radius: 14px; background: var(--key); color: var(--on-key); font-size: 13.5px; font-weight: 700; text-decoration: none; }
  .btn-alt { background: var(--card); color: var(--text); }
  .hint { font-size: 12px; color: var(--quiet); padding: 0 4px; line-height: 1.6; }

  /* 🛍️ 쿠팡 파트너스 전환 리포트 */
  .partner-periods { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; }
  @media (min-width: 720px) { .partner-periods { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; } }
  .partner-period { background: var(--fill); border-radius: 14px; padding: 14px 14px 12px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .partner-period-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
  .partner-period-label { font-size: 12.5px; font-weight: 700; color: var(--quiet); }
  .partner-period-date { font-size: 11.5px; color: var(--faint); }
  .partner-main { display: flex; flex-direction: column; gap: 1px; }
  .partner-main-label { font-size: 12px; font-weight: 600; color: var(--quiet); }
  .partner-main-num { font-size: 32px; font-weight: 800; letter-spacing: -0.03em; line-height: 1.15; color: var(--click); }
  @media (min-width: 900px) { .partner-main-num { font-size: 38px; } }
  .partner-substats { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .partner-substat { background: var(--card); border-radius: 10px; padding: 8px 10px; display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .partner-substat-label { font-size: 11px; font-weight: 600; color: var(--quiet); white-space: nowrap; }
  .partner-substat b { font-size: 17px; font-weight: 800; letter-spacing: -0.02em; }
  .partner-counts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px 10px; }
  @media (min-width: 480px) { .partner-counts { grid-template-columns: repeat(4, minmax(0, 1fr)); } }
  .partner-count { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .partner-count span { font-size: 10.5px; font-weight: 600; color: var(--quiet); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .partner-count b { font-size: 14.5px; font-weight: 800; }
</style>
</head>
<body>
<main class="wrap">

  <header class="head">
    <div class="head-title">
      <h1>오늘의 줍줍 성장 리포트 <span class="badge">비공개</span></h1>
      <p class="updated" id="updatedAt">불러오는 중…</p>
    </div>
    <div class="head-actions">
      <button class="btn-ghost" id="refreshBtn" type="button">↻ 새로고침</button>
      <a class="btn-ghost" href="/report?logout=1">로그아웃</a>
    </div>
  </header>

  <p class="error" id="errorBox" role="alert" hidden></p>

  <section class="kpis" aria-label="핵심 지표">
    <article class="kpi kpi-people">
      <p class="kpi-label">👤 오늘 사람 방문</p>
      <p class="kpi-num"><span id="kpiTodayDau">–</span><span class="unit">명</span></p>
      <p class="kpi-sub" id="kpiTodayDauSub">어제 –명</p>
    </article>
    <article class="kpi kpi-click">
      <p class="kpi-label">🎯 오늘 참여 클릭</p>
      <p class="kpi-num"><span id="kpiTodayClicks">–</span><span class="unit">회</span></p>
      <p class="kpi-sub" id="kpiTodayClicksSub">어제 –회</p>
    </article>
    <article class="kpi kpi-people">
      <p class="kpi-label">👤 최근 30일 사람 방문</p>
      <p class="kpi-num"><span id="kpi30Dau">–</span><span class="unit">명</span></p>
      <p class="kpi-sub" id="kpi30DauSub">일평균 –명</p>
    </article>
    <article class="kpi kpi-click">
      <p class="kpi-label">🎯 최근 30일 참여 클릭</p>
      <p class="kpi-num"><span id="kpi30Clicks">–</span><span class="unit">회</span></p>
      <p class="kpi-sub" id="kpi30ClicksSub">일평균 –회</p>
    </article>
  </section>

  <section class="mini-kpis" aria-label="보조 지표">
    <div class="mini">
      <span class="mini-label">🤖 AI 봇 30일 누적</span>
      <b id="kpiAi30">–</b>
      <span class="mini-sub" id="kpiAiToday">오늘 –건</span>
    </div>
    <div class="mini">
      <span class="mini-label">🔍 검색 봇 30일 누적</span>
      <b id="kpiSearch30">–</b>
      <span class="mini-sub" id="kpiSearchToday">오늘 –건</span>
    </div>
    <div class="mini">
      <span class="mini-label">📡 /events.json 직접 조회 추정</span>
      <b id="kpiFeed30">–</b>
      <span class="mini-sub" id="kpiFeedToday">오늘 –회</span>
    </div>
  </section>

  <section class="card partner-report" aria-labelledby="partnerReportHeading">
    <div class="card-head">
      <div>
        <h2 id="partnerReportHeading">🛍️ 쿠팡 파트너스 전환 리포트</h2>
        <p class="sub-note">종합 쿠팡 전환율 = (인피드 클릭 + 팝업 골드박스 클릭) ÷ 사람 방문(DAU) · 팝업 전환율 = 팝업 골드박스 클릭 ÷ 팝업 노출</p>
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
    <p class="sub-note">팝업 닫기율 = 팝업 닫기 ÷ 팝업 노출 · 분모가 0인 비율은 —로 표시됩니다.</p>
  </section>

  <section class="card" aria-labelledby="chartHeading">
    <div class="card-head">
      <div>
        <h2 id="chartHeading">최근 14일 일별 추이</h2>
        <p class="sub-note">막대를 누르면 그날 상세가 아래에 표시됩니다</p>
      </div>
      <div class="seg" role="group" aria-label="차트 지표 선택">
        <button class="seg-btn" type="button" data-metric="dau" aria-pressed="true">사람 방문</button>
        <button class="seg-btn" type="button" data-metric="clicks" aria-pressed="false">참여 클릭</button>
        <button class="seg-btn" type="button" data-metric="bots" aria-pressed="false">봇</button>
      </div>
    </div>
    <div class="legend" id="chartLegend"></div>
    <div class="chart" id="chart" aria-label="최근 14일 일별 막대 차트"></div>
    <div class="chart-foot" id="chartFoot">불러오는 중…</div>
  </section>

  <div class="cols">
    <section class="card" aria-labelledby="topHeading">
      <div class="card-head">
        <div>
          <h2 id="topHeading">인기 클릭 이벤트 Top 10</h2>
          <p class="sub-note" id="topNote">최근 30일 · ‘바로 참여하기’ 클릭 기준</p>
        </div>
      </div>
      <ol class="top-list" id="topList"></ol>
    </section>

    <section class="card" aria-labelledby="botsHeading">
      <div class="card-head">
        <div>
          <h2 id="botsHeading">봇별 상세</h2>
          <p class="sub-note">최근 30일 합계 · 오늘 건수</p>
        </div>
      </div>
      <div class="bot-cols">
        <div>
          <h3>🤖 AI 봇</h3>
          <ul class="bot-list" id="aiBotList"></ul>
        </div>
        <div>
          <h3>🔍 검색 봇</h3>
          <ul class="bot-list" id="searchBotList"></ul>
        </div>
      </div>
    </section>
  </div>

  <section class="links" aria-label="바로가기">
    <a class="btn" href="${CF_ANALYTICS_URL}" target="_blank" rel="noopener noreferrer">Cloudflare Web Analytics 열기 · 유입 출처 확인</a>
    <a class="btn btn-alt" href="${SITE_URL}" target="_blank" rel="noopener noreferrer">오늘의 줍줍 열기 →</a>
  </section>

  <p class="hint">기준 시간대 Asia/Seoul · 집계는 요청 후 약 15초 모아 최소 3분 간격으로 반영되어 조회에 최대 60초쯤 걸릴 수 있어요. · 사람 방문은 브라우저당 하루 1회(DAU), 참여 클릭은 ‘바로 참여하기’ 클릭 수이며 AI·검색 봇 요청은 제외됩니다.</p>

</main>

<script>
(function () {
  'use strict';

  var KST = 9 * 60 * 60 * 1000;
  var DOW = '일월화수목금토';
  var RANGE = 14;
  var state = { data: null, titles: {}, metric: 'dau', selected: null, loading: false };

  function $(id) { return document.getElementById(id); }
  function num(v) { var n = Number(v); return isFinite(n) ? n : 0; }
  function fmt(n) {
    var s = String(Math.round(num(n)));
    var neg = s.charAt(0) === '-';
    if (neg) s = s.slice(1);
    var out = '';
    var c = 0;
    for (var i = s.length - 1; i >= 0; i--) {
      out = s.charAt(i) + out;
      c++;
      if (c % 3 === 0 && i > 0) out = ',' + out;
    }
    return (neg ? '-' : '') + out;
  }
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
  function md(iso) { return Number(iso.slice(5, 7)) + '/' + Number(iso.slice(8, 10)); }
  function dow(iso) { return DOW.charAt(new Date(iso + 'T00:00:00Z').getUTCDay()); }
  function fmtTime(iso) {
    var t = Date.parse(iso);
    if (!isFinite(t)) return '방금 업데이트';
    var d = new Date(t + KST);
    return (d.getUTCMonth() + 1) + '월 ' + d.getUTCDate() + '일 ' + pad2(d.getUTCHours()) + ':' + pad2(d.getUTCMinutes()) + ' 업데이트';
  }

  var PARTNER_KEYS = ['infeed_click', 'modal_show', 'modal_cta', 'modal_close'];
  function normPartner(raw) {
    var p = raw && typeof raw === 'object' ? raw : {};
    var out = {};
    PARTNER_KEYS.forEach(function (k) { out[k] = num(p[k]); });
    return out;
  }
  function addPartner(target, src) {
    PARTNER_KEYS.forEach(function (k) { target[k] += num(src && src[k]); });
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
    var aiBots = {};
    if (d.aiBots && typeof d.aiBots === 'object') {
      Object.keys(d.aiBots).forEach(function (k) { var n = num(d.aiBots[k]); if (n > 0) aiBots[k] = n; });
    }
    var searchBots = {};
    if (d.searchBots && typeof d.searchBots === 'object') {
      Object.keys(d.searchBots).forEach(function (k) { var n = num(d.searchBots[k]); if (n > 0) searchBots[k] = n; });
    }
    return {
      date: date,
      dau: num(t.dau), clicks: num(t.clicks),
      ai: ai, search: search, bots: ai + search,
      general: num(t.general), all: num(t.all), feed: feed,
      clicked: clicked, aiBots: aiBots, searchBots: searchBots,
      partner: normPartner(d.partner)
    };
  }

  function buildModel(data) {
    var today = data.today || new Date(Date.now() + KST).toISOString().slice(0, 10);
    var map = {};
    (data.days || []).forEach(function (d) { if (d && d.date) map[d.date] = d; });
    if (data.todaySummary && data.todaySummary.date) map[data.todaySummary.date] = data.todaySummary;
    var all = [];
    for (var i = 29; i >= 0; i--) {
      var date = addDays(today, -i);
      all.push(normDay(date, map[date]));
    }
    var sum = { dau: 0, clicks: 0, ai: 0, search: 0, bots: 0, feed: 0, general: 0, partner: normPartner(null) };
    var aiBots = {}, searchBots = {}, clicked = {};
    all.forEach(function (d) {
      sum.dau += d.dau; sum.clicks += d.clicks; sum.ai += d.ai; sum.search += d.search;
      sum.bots += d.bots; sum.feed += d.feed; sum.general += d.general;
      addPartner(sum.partner, d.partner);
      Object.keys(d.aiBots).forEach(function (k) { aiBots[k] = (aiBots[k] || 0) + d.aiBots[k]; });
      Object.keys(d.searchBots).forEach(function (k) { searchBots[k] = (searchBots[k] || 0) + d.searchBots[k]; });
      Object.keys(d.clicked).forEach(function (k) { clicked[k] = (clicked[k] || 0) + d.clicked[k]; });
    });
    return {
      today: today, all: all, last14: all.slice(-RANGE),
      sum30: sum, todayDay: all[all.length - 1], ydayDay: all[all.length - 2],
      aiBots: aiBots, searchBots: searchBots, clicked: clicked
    };
  }

  function deltaText(cur, prev, unit) {
    if (prev === 0) return cur === 0 ? '어제와 같음 (0' + unit + ')' : '어제 0' + unit + ' → 오늘 처음 기록';
    var diff = cur - prev;
    if (diff === 0) return '어제와 같음';
    var pct = Math.round((diff / prev) * 1000) / 10;
    return '어제 대비 ' + (diff > 0 ? '+' : '') + pct + '%';
  }

  function renderKpis(m) {
    var t = m.todayDay, y = m.ydayDay, s = m.sum30;
    $('kpiTodayDau').textContent = fmt(t.dau);
    $('kpiTodayDauSub').textContent = '어제 ' + fmt(y.dau) + '명 · ' + deltaText(t.dau, y.dau, '명');
    $('kpiTodayClicks').textContent = fmt(t.clicks);
    $('kpiTodayClicksSub').textContent = '어제 ' + fmt(y.clicks) + '회 · ' + deltaText(t.clicks, y.clicks, '회');
    $('kpi30Dau').textContent = fmt(s.dau);
    $('kpi30DauSub').textContent = '일평균 ' + fmt(Math.round(s.dau / 30)) + '명 · 오늘 ' + fmt(t.dau) + '명';
    $('kpi30Clicks').textContent = fmt(s.clicks);
    $('kpi30ClicksSub').textContent = '일평균 ' + fmt(Math.round(s.clicks / 30 * 10) / 10) + '회 · 오늘 ' + fmt(t.clicks) + '회';

    $('kpiAi30').textContent = fmt(s.ai) + '건';
    $('kpiAiToday').textContent = '오늘 ' + fmt(t.ai) + '건';
    $('kpiSearch30').textContent = fmt(s.search) + '건';
    $('kpiSearchToday').textContent = '오늘 ' + fmt(t.search) + '건';
    $('kpiFeed30').textContent = fmt(s.feed) + '회';
    $('kpiFeedToday').textContent = '오늘 ' + fmt(t.feed) + '회 · 일반 조회 ' + fmt(t.general) + '건';
  }

  function renderLegend() {
    var box = $('chartLegend');
    clear(box);
    var items = [];
    if (state.metric === 'dau') items = [['var(--people)', '사람 방문 (DAU, 명)']];
    else if (state.metric === 'clicks') items = [['var(--click)', '참여 클릭 (회)']];
    else items = [['var(--ai)', 'AI 봇 (건)'], ['var(--search)', '검색 봇 (건)']];
    items.forEach(function (it) {
      var s = el('span');
      var i = el('i');
      i.style.background = it[0];
      s.appendChild(i);
      s.appendChild(document.createTextNode(it[1]));
      box.appendChild(s);
    });
  }

  function pctText(part, denom) {
    if (!denom) return '—';
    return (Math.round((part / denom) * 1000) / 10).toFixed(1) + '%';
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

  function renderPartner(m) {
    renderPartnerPeriod('partnerToday', m.todayDay.partner, m.todayDay.dau);
    renderPartnerPeriod('partner30', m.sum30.partner, m.sum30.dau);
    $('partnerTodayDate').textContent = md(m.today) + ' (' + dow(m.today) + ')';
    $('partner30Date').textContent = md(m.all[0].date) + '~' + md(m.today);
  }

  function metricValue(d) {
    if (state.metric === 'dau') return d.dau;
    if (state.metric === 'clicks') return d.clicks;
    return d.bots;
  }

  function renderChart(m) {
    renderLegend();
    var host = $('chart');
    clear(host);
    var days = m.last14;
    var maxVal = 1;
    days.forEach(function (d) { maxVal = Math.max(maxVal, metricValue(d)); });

    var wrap = el('div', 'bars');
    days.forEach(function (d) {
      var val = metricValue(d);
      var col = document.createElement('button');
      col.type = 'button';
      col.className = 'bar-col' + (d.date === state.selected ? ' is-selected' : '') + (d.date === m.today ? ' is-today' : '');
      var label = md(d.date) + ' (' + dow(d.date) + ') · 사람 ' + fmt(d.dau) + '명 · 클릭 ' + fmt(d.clicks) + '회 · AI 봇 ' + fmt(d.ai) + '건 · 검색 봇 ' + fmt(d.search) + '건';
      col.setAttribute('aria-label', label);
      col.setAttribute('title', label);
      col.addEventListener('click', function () {
        state.selected = d.date;
        renderChart(m);
        renderDayDetail(m);
      });

      col.appendChild(el('span', 'bar-val', val > 0 ? fmt(val) : ''));
      var plot = el('div', 'bar-plot');

      if (state.metric === 'bots') {
        if (d.bots <= 0) {
          plot.appendChild(el('span', 'bar bar-ai is-zero'));
        } else {
          if (d.search > 0) {
            var sb = el('span', 'bar bar-search' + (d.ai > 0 ? '' : ''));
            sb.style.height = Math.max(2, Math.round((d.search / maxVal) * 100)) + '%';
            plot.appendChild(sb);
          }
          if (d.ai > 0) {
            var ab = el('span', 'bar bar-ai');
            ab.style.height = Math.max(2, Math.round((d.ai / maxVal) * 100)) + '%';
            plot.appendChild(ab);
          }
        }
      } else {
        var bar = el('span', 'bar bar-' + state.metric + (val <= 0 ? ' is-zero' : ''));
        if (val > 0) bar.style.height = Math.max(3, Math.round((val / maxVal) * 100)) + '%';
        plot.appendChild(bar);
      }

      col.appendChild(plot);
      col.appendChild(el('span', 'bar-x', d.date === m.today ? '오늘' : String(Number(d.date.slice(8, 10)))));
      wrap.appendChild(col);
    });
    host.appendChild(wrap);
  }

  function renderDayDetail(m) {
    var box = $('chartFoot');
    clear(box);
    var d = null;
    m.all.forEach(function (x) { if (x.date === state.selected) d = x; });
    if (!d) d = m.todayDay;
    var head = el('span', 'cf-head', md(d.date) + ' (' + dow(d.date) + ')' + (d.date === m.today ? ' 오늘' : ''));
    box.appendChild(head);
    [
      ['사람 방문', fmt(d.dau) + '명'],
      ['참여 클릭', fmt(d.clicks) + '회'],
      ['AI 봇', fmt(d.ai) + '건'],
      ['검색 봇', fmt(d.search) + '건'],
      ['피드 단독 호출', fmt(d.feed) + '회'],
      ['일반 조회', fmt(d.general) + '건']
    ].forEach(function (it) {
      var s = el('span');
      s.appendChild(document.createTextNode(it[0] + ' '));
      s.appendChild(el('b', '', it[1]));
      box.appendChild(s);
    });
  }

  function renderTop(m) {
    var list = $('topList');
    clear(list);
    var ids = Object.keys(m.clicked).sort(function (a, b) {
      return (m.clicked[b] - m.clicked[a]) || (a < b ? -1 : (a > b ? 1 : 0));
    }).slice(0, 10);

    $('topNote').textContent = '최근 30일 · ‘바로 참여하기’ 클릭 기준 · 총 ' + fmt(m.sum30.clicks) + '회';

    if (ids.length === 0) {
      list.appendChild(el('li', 'top-empty', '최근 30일 동안 기록된 참여 클릭이 없어요. 방문자가 ‘바로 참여하기’를 누르면 여기에 쌓입니다.'));
      return;
    }
    ids.forEach(function (id, i) {
      var info = state.titles[id] || null;
      var li = el('li', 'top-item');
      li.appendChild(el('span', 'top-rank', String(i + 1)));
      var main = el('div', 'top-main');
      main.appendChild(el('span', 'top-title', info && info.t ? info.t : id));
      var meta = info && info.o ? info.o : (info ? '' : '제목 미매칭 · ' + id);
      if (meta) main.appendChild(el('span', 'top-meta', meta));
      li.appendChild(main);
      li.appendChild(el('span', 'top-count', fmt(m.clicked[id]) + '회'));
      list.appendChild(li);
    });
  }

  function renderBots(listId, map, cls, total) {
    var list = $(listId);
    clear(list);
    var names = Object.keys(map).sort(function (a, b) {
      return (map[b] - map[a]) || (a < b ? -1 : (a > b ? 1 : 0));
    });
    if (names.length === 0) {
      list.appendChild(el('li', 'bot-empty', '최근 30일 기록이 없어요.'));
      return;
    }
    names.forEach(function (name) {
      var li = el('li', 'bot-item ' + cls);
      var row = el('div', 'bot-row');
      row.appendChild(el('span', 'bot-name', name));
      var numEl = el('span', 'bot-num');
      numEl.appendChild(el('b', '', fmt(map[name]) + '건'));
      numEl.appendChild(document.createTextNode(' · 오늘 ' + fmt(state.todayBots && state.todayBots[name] || 0) + '건'));
      row.appendChild(numEl);
      li.appendChild(row);
      var bar = el('div', 'bot-bar');
      var fill = el('i');
      var pct = total > 0 ? Math.max(3, Math.round((map[name] / total) * 100)) : 0;
      fill.style.width = pct + '%';
      bar.appendChild(fill);
      li.appendChild(bar);
      list.appendChild(li);
    });
  }

  function render() {
    if (!state.data) return;
    var m = buildModel(state.data);
    state.model = m;
    if (!state.selected || !m.all.some(function (d) { return d.date === state.selected; })) {
      state.selected = m.today;
    }
    state.todayBots = {};
    Object.keys(m.todayDay.aiBots).forEach(function (k) { state.todayBots[k] = (state.todayBots[k] || 0) + m.todayDay.aiBots[k]; });
    Object.keys(m.todayDay.searchBots).forEach(function (k) { state.todayBots[k] = (state.todayBots[k] || 0) + m.todayDay.searchBots[k]; });

    renderKpis(m);
    renderPartner(m);
    renderChart(m);
    renderDayDetail(m);
    renderTop(m);
    renderBots('aiBotList', m.aiBots, 'bot-ai', m.sum30.ai);
    renderBots('searchBotList', m.searchBots, 'bot-search', m.sum30.search);

    var upd = state.data.generatedAt ? fmtTime(state.data.generatedAt) : '방금 업데이트';
    $('updatedAt').textContent = upd + ' · 기준일 ' + (state.data.today || m.today) + ' (KST)';
  }

  function load() {
    if (state.loading) return;
    state.loading = true;
    var btn = $('refreshBtn');
    btn.classList.add('is-loading');
    btn.disabled = true;

    var statsP = fetch('/api/stats?days=30', { cache: 'no-store', credentials: 'same-origin' })
      .then(function (res) {
        return res.json().catch(function () { return null; }).then(function (data) {
          if (!res.ok || !data || data.ok === false) {
            throw new Error((data && data.message) || ('HTTP ' + res.status));
          }
          return data;
        });
      });

    var titlesP = fetch('/report?titles=1', { cache: 'no-store', credentials: 'same-origin' })
      .then(function (res) {
        if (res.status === 401) { window.location.href = '/report'; return null; }
        return res.ok ? res.json() : null;
      })
      .catch(function () { return null; });

    Promise.all([statsP, titlesP])
      .then(function (arr) {
        state.data = arr[0];
        if (arr[1] && arr[1].ok && arr[1].titles) state.titles = arr[1].titles;
        $('errorBox').hidden = true;
        render();
      })
      .catch(function (err) {
        var box = $('errorBox');
        box.textContent = '통계를 불러오지 못했어요. 잠시 후 새로고침을 눌러 주세요.' + (err && err.message ? ' (' + err.message + ')' : '');
        box.hidden = false;
      })
      .then(function () {
        state.loading = false;
        btn.classList.remove('is-loading');
        btn.disabled = false;
      });
  }

  $('refreshBtn').addEventListener('click', load);
  Array.prototype.forEach.call(document.querySelectorAll('.seg-btn'), function (b) {
    b.addEventListener('click', function () {
      state.metric = b.getAttribute('data-metric') || 'dau';
      Array.prototype.forEach.call(document.querySelectorAll('.seg-btn'), function (x) {
        x.setAttribute('aria-pressed', x === b ? 'true' : 'false');
      });
      if (state.model) renderChart(state.model);
    });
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
  return redirectResponse('/report', { 'set-cookie': authCookieHeader(token) });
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
    return redirectResponse('/report', { 'set-cookie': clearCookieHeader() });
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

  return htmlResponse(renderDashboardPage(), 200);
}
