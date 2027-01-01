// 피넛Pick — 「광고·제휴 문의」 접수 API (POST /api/advertise-inquiry)
//
// - 공개 페이지: https://peanutpick.com/advertise/
// - 요청: application/json 또는 application/x-www-form-urlencoded (JS 없는 봇·curl 도 <form> 그대로 제출 가능)
//   필드: contact(필수 · 전화번호 또는 이메일) · company(선택 · 회사/서비스명, 최대 80자) ·
//         message(선택 · 문의 내용, 최대 1000자) · website(honeypot — 사람은 비워 둠, 값이 있으면 저장하지 않고 성공 응답) ·
//         rendered_at(페이지 로드 시각 ms, JS 기록) · js_enabled('1'|'0')
// - 저장: 기존 KV 네임스페이스(jupjup-stats, 바인딩 JUPJUP_STATS)에 prefix `advinq:` 로만 쓴다.
//     advinq:sub:<epochMs>-<rand>  → 문의 레코드 JSON (관리자가 읽는 유일한 곳)
//     advinq:rl:<sha256(ip) 앞 24자> → 레이트 리밋 카운터(TTL 10분) · IP 원문은 저장하지 않는다
// - 응답: Accept/Content-Type 이 JSON 이면 JSON, 아니면 깔끔한 HTML 완료/안내 페이지.
// - 보안: GET 등 다른 메서드는 405 — 공개 GET 으로 문의 목록·연락처를 절대 노출하지 않는다.
//   (관리자 조회는 functions/api/advertise-inquiry/admin.js — REPORT_KEY 인증 필요)
// - 스팸 방지: honeypot 숨김 필드(website) + 서버 유효성 검사 + IP 해시 기준 레이트 리밋(10분에 10건).

const KV_BINDING = 'JUPJUP_STATS';
const PREFIX = 'advinq:';
const SUB_PREFIX = PREFIX + 'sub:';
const RATE_PREFIX = PREFIX + 'rl:';

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;

const MAX_CONTACT_CHARS = 120;
const MAX_COMPANY_CHARS = 80;
const MAX_MESSAGE_CHARS = 1000;
const MAX_UA_CHARS = 200;
const MAX_BODY_CHARS = 20000;
const MAX_RENDER_AGE_MS = 24 * 60 * 60 * 1000; // 페이지 열고 24시간 안에 제출한 것만 submit_ms 로 인정

const RATE_LIMIT_MAX = 10;                 // 같은 IP 에서 10분에 10건까지
const RATE_LIMIT_WINDOW_SEC = 10 * 60;     // 600초

const FORM_VER = 1;
const DONE_MESSAGE = '문의가 접수됐습니다. 확인 후 직접 연락드리겠습니다.';
const RATE_LIMITED_MESSAGE = '짧은 시간에 문의가 여러 번 접수되었습니다. 잠시 후 다시 시도해 주세요.';

// AI 봇·AI 비서가 보내는 User-Agent 매칭(소문자 기준). middleware AI_BOTS + AI 에이전트/비서 계열.
const AI_BOT_NEEDLES = [
  'gptbot', 'oai-searchbot', 'chatgpt-user', 'chatgpt', 'openai',
  'perplexitybot', 'perplexity-user', 'perplexity',
  'claudebot', 'claude-user', 'claude-searchbot', 'anthropic', 'claude',
  'google-extended', 'applebot-extended', 'bytespider', 'ccbot', 'amazonbot',
  'meta-externalagent', 'duckassistbot', 'cohere-ai', 'cohere', 'mistralai', 'mistral',
  'youbot', 'gemini', 'deepseek', 'qwen', 'kimi', 'copilot',
  'pickle', 'muse-assistant',
];

// 스크립트·CLI·헤드리스 브라우저 계열 User-Agent
const SCRIPT_NEEDLES = [
  'curl', 'wget', 'python', 'httpx', 'aiohttp', 'requests', 'urllib',
  'node-fetch', 'undici', 'axios', 'go-http-client', 'okhttp', 'java/',
  'scrapy', 'httpie', 'postman', 'powershell', 'libwww', 'ruby', 'perl', 'php',
  'dart', 'bun/', 'deno', 'headlesschrome', 'phantomjs', 'playwright', 'puppeteer',
  'guzzlehttp', 'node.js', 'fetch',
];

// ── 응답 헤더 ──

const BASE_HEADERS = {
  'cache-control': 'no-store, no-cache, must-revalidate, max-age=0',
  'x-content-type-options': 'nosniff',
  'x-frame-options': 'SAMEORIGIN',
  'referrer-policy': 'strict-origin-when-cross-origin',
  'x-robots-tag': 'noindex, nofollow, noarchive',
};

const HTML_CSP =
  "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; form-action 'self'; base-uri 'none'; frame-ancestors 'self'";

// ── CORS ──
// 브라우저의 다른 출처(예: peanut-studio.vercel.app)에서 POST /api/advertise-inquiry 를 직접 호출할 수 있게
// 정확히 일치하는 출처에만 연다(와일드카드 금지 · GET·관리자 /admin 에는 열지 않는다).
const ALLOWED_ORIGINS = new Set([
  'https://peanut-studio.vercel.app',
  'https://peanutpick.com',
]);

function corsHeadersFor(request) {
  const origin = request.headers.get('origin') || '';
  if (!ALLOWED_ORIGINS.has(origin)) return null;
  return {
    'access-control-allow-origin': origin,
    'access-control-allow-methods': 'POST, OPTIONS',
    'access-control-allow-headers': 'content-type',
    'vary': 'Origin',
  };
}

function jsonResponse(body, status, extraHeaders) {
  return new Response(JSON.stringify(body), {
    status: status || 200,
    headers: Object.assign({}, BASE_HEADERS, {
      'content-type': 'application/json; charset=utf-8',
    }, extraHeaders || {}),
  });
}

function htmlResponse(body, status, extraHeaders) {
  return new Response(body, {
    status: status || 200,
    headers: Object.assign({}, BASE_HEADERS, {
      'content-type': 'text/html; charset=utf-8',
      'content-security-policy': HTML_CSP,
    }, extraHeaders || {}),
  });
}

// ── 유틸 ──

function str(v) {
  if (typeof v === 'string') return v.trim();
  if (typeof v === 'number' && Number.isFinite(v)) return String(v);
  return '';
}

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function bytesToHex(bytes) {
  let out = '';
  for (let i = 0; i < bytes.length; i++) out += (bytes[i] < 16 ? '0' : '') + bytes[i].toString(16);
  return out;
}

function randomHex(byteLen) {
  const arr = new Uint8Array(byteLen);
  crypto.getRandomValues(arr);
  return bytesToHex(arr);
}

async function sha256Hex(text) {
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return bytesToHex(new Uint8Array(buf));
}

function isoKst(ms) {
  return new Date(ms + KST_OFFSET_MS).toISOString().slice(0, 19) + '+09:00';
}

// 전화번호 정규화: 숫자만 남기고(+82 → 0, 10… → 010…) 국내 번호 형태로. 휴대폰·유선 모두 허용(8~15자리).
function normalizePhone(raw) {
  let d = str(raw).replace(/\D/g, '');
  if (d.length === 12 || d.length === 13) {
    if (d.slice(0, 2) === '82') d = '0' + d.slice(2);
  } else if (d.length === 10 && d.slice(0, 2) === '10') {
    d = '0' + d;
  }
  return d;
}

function isValidPhone(normalized) {
  return /^\d{8,15}$/.test(normalized);
}

// 연락처(전화번호 또는 이메일) 판별 — { ok, type, value } 또는 { ok:false, error }.
function classifyContact(raw) {
  const s = str(raw);
  if (!s) return { ok: false, error: '연락처를 입력해 주세요.' };
  if (s.length > MAX_CONTACT_CHARS) return { ok: false, error: '연락처는 120자 이내로 입력해 주세요.' };
  if (s.indexOf('@') >= 0) {
    if (/^[^\s@]{1,64}@[^\s@]+\.[^\s@]{2,}$/.test(s)) return { ok: true, type: 'email', value: s };
    return { ok: false, error: '이메일 주소 형식을 확인해 주세요.' };
  }
  const phone = normalizePhone(s);
  if (isValidPhone(phone)) return { ok: true, type: 'phone', value: phone };
  return { ok: false, error: '연락처를 전화번호 또는 이메일 주소로 입력해 주세요.' };
}

// User-Agent 를 browser / cli_or_script / ai_bot / other 로 추정 분류한다(차단하지 않고 기록만).
function classifyUaKind(ua) {
  const s = String(ua || '').toLowerCase();
  if (!s) return 'other';
  for (let i = 0; i < AI_BOT_NEEDLES.length; i++) {
    if (s.includes(AI_BOT_NEEDLES[i])) return 'ai_bot';
  }
  for (let i = 0; i < SCRIPT_NEEDLES.length; i++) {
    if (s.includes(SCRIPT_NEEDLES[i])) return 'cli_or_script';
  }
  // 일반 브라우저(Chrome·Safari·Firefox·Edge·WebView): Mozilla/5.0 + AppleWebKit/Gecko
  if (s.startsWith('mozilla/5.0') && (s.includes('applewebkit') || s.includes('gecko/'))) return 'browser';
  return 'other';
}

function isJsonClient(request) {
  const accept = (request.headers.get('accept') || '').toLowerCase();
  const ct = (request.headers.get('content-type') || '').toLowerCase();
  return accept.includes('application/json') || ct.includes('application/json');
}

// 본문 파싱: JSON 객체 또는 application/x-www-form-urlencoded → 평면 객체. 실패 시 null.
async function parseBody(request) {
  let raw = '';
  try {
    raw = await request.text();
  } catch (e) {
    return null;
  }
  if (raw.length > MAX_BODY_CHARS) return null;
  const ct = (request.headers.get('content-type') || '').toLowerCase();
  const trimmed = raw.trim();
  if (ct.includes('application/json') || (trimmed.startsWith('{') && !ct.includes('urlencoded'))) {
    try {
      const obj = JSON.parse(trimmed || '{}');
      if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return null;
      return obj;
    } catch (e) {
      return null;
    }
  }
  if (ct.includes('application/x-www-form-urlencoded') || ct === '' || ct.includes('text/plain')) {
    try {
      const p = new URLSearchParams(raw);
      const out = {};
      for (const [k, v] of p.entries()) {
        if (!(k in out)) out[k] = v;
      }
      return out;
    } catch (e) {
      return null;
    }
  }
  // multipart/form-data 등은 이 폼에서 쓰지 않는다 — 400
  return null;
}

// IP 원문은 저장하지 않는다 — sha256 해시 앞 24자로만 레이트 리밋 카운터를 센다.
async function checkRateLimit(kv, request) {
  const ip = String(request.headers.get('cf-connecting-ip') || '').trim();
  if (!ip) return { allowed: true };
  const key = RATE_PREFIX + (await sha256Hex('advinq-rl:' + ip)).slice(0, 24);
  let count = 0;
  try {
    const raw = await kv.get(key);
    count = parseInt(raw || '0', 10) || 0;
  } catch (e) {
    return { allowed: true }; // KV 읽기 실패는 문의 접수를 막지 않는다
  }
  if (count >= RATE_LIMIT_MAX) return { allowed: false };
  try {
    await kv.put(key, String(count + 1), { expirationTtl: RATE_LIMIT_WINDOW_SEC });
  } catch (e) {
    // 카운터 저장 실패는 문의 접수를 막지 않는다
  }
  return { allowed: true };
}

// ── 안내 HTML 페이지 (JS 없는 <form> 제출·오류용) ──

const PAGE_CSS = `
  :root { --ground:#F6EDE3; --card:#FFFFFF; --text:#111214; --quiet:#6B7078; --key:#000000; --on-key:#FFFFFF; }
  *, *::before, *::after { box-sizing:border-box; }
  html, body { margin:0; padding:0; }
  body { background:var(--ground); color:var(--text); font-family:Pretendard, system-ui, -apple-system, sans-serif; font-size:15px; line-height:1.65; word-break:keep-all; overflow-wrap:break-word; -webkit-text-size-adjust:100%; -webkit-font-smoothing:antialiased; }
  .wrap { width:100%; max-width:560px; margin:0 auto; padding:max(16px, env(safe-area-inset-top)) 16px calc(28px + env(safe-area-inset-bottom)); display:flex; flex-direction:column; gap:14px; }
  .top { display:flex; align-items:center; justify-content:space-between; gap:10px; padding:2px; }
  .brand-logo { display:block; height:26px; width:auto; }
  .card { background:var(--card); border-radius:20px; padding:26px 22px; display:flex; flex-direction:column; gap:12px; }
  .ico { width:52px; height:52px; border-radius:50%; display:flex; align-items:center; justify-content:center; font-size:26px; background:#F1EFEA; }
  h1 { margin:0; font-size:20px; line-height:1.4; letter-spacing:-0.02em; }
  p { margin:0; color:var(--quiet); }
  .lead { color:var(--text); font-weight:600; font-size:15.5px; }
  .btn { display:flex; align-items:center; justify-content:center; width:100%; min-height:52px; padding:0 14px; border-radius:14px; background:var(--key); color:var(--on-key); font-size:14.5px; font-weight:700; text-decoration:none; }
  .foot { display:flex; flex-direction:column; gap:4px; padding:8px 2px 0; text-align:center; font-size:12.5px; line-height:1.55; color:var(--quiet); }
  .foot-logo { height:20px; width:auto; display:block; margin:0 auto 2px; opacity:.82; }
  .foot a { color:var(--quiet); text-decoration:underline; text-underline-offset:2px; }
`;

function pageShell(title, inner, backHref, backLabel) {
  return '<!doctype html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n'
    + '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
    + '<meta name="robots" content="noindex, nofollow">\n'
    + '<title>' + esc(title) + ' | 피넛Pick</title>\n'
    + '<style>' + PAGE_CSS + '</style>\n</head>\n<body>\n<main class="wrap">\n'
    + '  <header class="top"><a href="/" aria-label="피넛Pick 홈"><img class="brand-logo" src="/assets/peanut-pick-logo-h.png" alt="피넛Pick" width="493" height="112"></a></header>\n'
    + '  <section class="card">' + inner + '</section>\n'
    + '  <a class="btn" href="' + esc(backHref) + '">' + esc(backLabel) + '</a>\n'
    + '  <footer class="foot"><img class="foot-logo" src="/assets/peanut-studio-logo-h.png" alt="Peanut Studio" width="395" height="80">'
    + '<p>운영·제작 Peanut Studio</p>'
    + '<p><a href="/about/">소개</a> · <a href="https://peanut-studio.vercel.app/" target="_blank" rel="noopener">광고·협업</a> · <a href="/terms/">이용약관</a> · <a href="/privacy">개인정보처리방침</a></p></footer>\n'
    + '</main>\n</body>\n</html>\n';
}

function doneHtml() {
  return pageShell(
    '문의 접수 완료',
    '<div class="ico" aria-hidden="true">✅</div>'
    + '<h1>문의가 접수됐습니다.</h1>'
    + '<p class="lead">확인 후 직접 연락드리겠습니다.</p>'
    + '<p>남겨 주신 연락처로 순서대로 연락드려요.</p>',
    '/advertise/',
    '광고·제휴 안내로 돌아가기'
  );
}

function rateLimitedHtml() {
  return pageShell(
    '잠시 후 다시 시도해 주세요',
    '<div class="ico" aria-hidden="true">⏳</div>'
    + '<h1>잠시 후 다시 시도해 주세요.</h1>'
    + '<p>' + esc(RATE_LIMITED_MESSAGE) + '</p>',
    '/advertise/',
    '광고·제휴 안내로 돌아가기'
  );
}

function errorHtml(message) {
  return pageShell(
    '입력 내용을 확인해 주세요',
    '<div class="ico" aria-hidden="true">✍️</div>'
    + '<h1>입력 내용을 확인해 주세요.</h1>'
    + '<p>' + esc(message) + '</p>',
    '/advertise/',
    '광고·제휴 안내로 돌아가기'
  );
}

function respond(request, status, payload) {
  // payload: { ok, code, error, message, fields }
  // POST 응답에는 허용 출처에 한해 CORS 헤더를 붙인다(거부 출처에는 붙이지 않는다).
  const cors = corsHeadersFor(request) || {};
  if (isJsonClient(request)) return jsonResponse(payload, status, cors);
  if (status >= 200 && status < 300) return htmlResponse(doneHtml(), 200, cors);
  if (payload && payload.code === 'rate_limited') return htmlResponse(rateLimitedHtml(), status, cors);
  return htmlResponse(errorHtml((payload && payload.error) || '입력 내용을 확인해 주세요.'), status, cors);
}

// ── 핸들러 ──

export async function onRequest(context) {
  const { request, env } = context;

  // CORS 프리플라이트(OPTIONS) — 허용 출처에만 204로 CORS 헤더를 돌려준다(그 밖의 출처는 405).
  if (request.method === 'OPTIONS') {
    const cors = corsHeadersFor(request);
    if (!cors) {
      return jsonResponse({ ok: false, code: 'method_not_allowed', error: 'Method Not Allowed' }, 405, { allow: 'POST, OPTIONS' });
    }
    return new Response(null, { status: 204, headers: Object.assign({}, BASE_HEADERS, cors) });
  }

  if (request.method !== 'POST') {
    return jsonResponse(
      { ok: false, code: 'method_not_allowed', error: 'Method Not Allowed' },
      405,
      { allow: 'POST' }
    );
  }

  try {
    const fields = await parseBody(request);
    if (!fields) {
      return respond(request, 400, { ok: false, code: 'invalid', error: '요청 형식을 읽을 수 없습니다.' });
    }

    const nowMs = Date.now();

    // 0) honeypot — 사람은 비워 두는 'website' 필드에 값이 있으면 저장하지 않고 성공으로 응답한다.
    if (str(fields.website)) {
      return respond(request, 200, { ok: true, message: DONE_MESSAGE });
    }

    // 1) 필수값·형식 검증
    const contact = classifyContact(fields.contact);
    const company = str(fields.company).slice(0, MAX_COMPANY_CHARS);
    const message = str(fields.message);

    const errors = {};
    if (!contact.ok) errors.contact = contact.error;
    if (message.length > MAX_MESSAGE_CHARS) errors.message = '문의 내용은 1,000자 이내로 입력해 주세요.';

    const errorKeys = Object.keys(errors);
    if (errorKeys.length) {
      return respond(request, 400, {
        ok: false,
        code: 'invalid',
        error: errors[errorKeys[0]],
        fields: errors,
      });
    }

    const kv = env && env[KV_BINDING];
    if (!kv) {
      return respond(request, 503, { ok: false, code: 'unavailable', error: '지금은 문의를 받을 수 없습니다. 잠시 후 다시 시도해 주세요.' });
    }

    // 2) 레이트 리밋 (IP 해시 기준 · 10분에 10건)
    const rl = await checkRateLimit(kv, request);
    if (!rl.allowed) {
      return respond(request, 429, { ok: false, code: 'rate_limited', error: RATE_LIMITED_MESSAGE });
    }

    // 3) 측정 필드
    const ua = String(request.headers.get('user-agent') || '').slice(0, MAX_UA_CHARS);
    const uaKind = classifyUaKind(ua);
    let refererHost = '';
    try {
      const ref = request.headers.get('referer') || '';
      if (ref) refererHost = new URL(ref).hostname.toLowerCase().slice(0, 80);
    } catch (e) {
      refererHost = '';
    }
    const cf = request.cf || {};
    const cfCountry = String(cf.country || '').trim().toUpperCase().slice(0, 2);

    let submitMs = null;
    const renderedRaw = str(fields.rendered_at);
    if (/^\d{10,16}$/.test(renderedRaw)) {
      const rendered = Number(renderedRaw);
      const diff = nowMs - rendered;
      if (Number.isFinite(diff) && diff >= 0 && diff <= MAX_RENDER_AGE_MS) submitMs = Math.round(diff);
    }
    const jsRaw = fields.js_enabled;
    const jsEnabled = jsRaw === true || jsRaw === 1 || str(jsRaw) === '1';

    const id = String(nowMs).padStart(13, '0') + '-' + randomHex(6);
    const record = {
      id: id,
      ts: isoKst(nowMs),
      form_ver: FORM_VER,
      contact: contact.value,
      contact_type: contact.type,
      company: company,
      message: message,
      ua: ua,
      ua_kind: uaKind,
      referer: refererHost,
      cf_country: cfCountry,
      submit_ms: submitMs,
      js_enabled: jsEnabled,
    };

    // 4) 저장 — 문의 레코드 1건만 쓴다(연락처 원문은 관리자 인증 뒤에서만 읽는다).
    try {
      await kv.put(SUB_PREFIX + id, JSON.stringify(record));
    } catch (e) {
      return respond(request, 503, { ok: false, code: 'unavailable', error: '저장에 실패했습니다. 잠시 후 다시 시도해 주세요.' });
    }

    return respond(request, 200, { ok: true, message: DONE_MESSAGE });
  } catch (e) {
    return respond(request, 500, { ok: false, code: 'error', error: '처리 중 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.' });
  }
}
