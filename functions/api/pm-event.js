// 피넛Pick — 「peanut desk 출시 기념 퀴즈 이벤트」 응모 API (POST /api/pm-event)
//
// - 공개 페이지: https://peanutpick.com/pm-event/
// - 요청: application/json 또는 application/x-www-form-urlencoded (JS 없는 봇·curl 도 <form> 그대로 제출 가능)
//   필드: quiz(필수 · 퀴즈 정답, 공백 제거 후 비교) · review(선택, 한 줄 사용후기 최대 200자) ·
//         phone(010 휴대폰, 필수) · pickle_id(필수 · 피클 아이디, 앞 @ 유무 무관 · 소문자 정규화 · /^[a-z0-9._-]{2,32}$/) ·
//         consent(필수 동의) · rendered_at(페이지 로드 시각 ms) · js_enabled('1'|'0')
// - 정답 검증은 이 서버에서만 한다. 공개 페이지 HTML·이 응답 어디에도 정답 평문을 싣지 않는다.
//     정답 비교: String(quiz).replace(/\s+/g, '') === '내대화로프로젝트정리하기'
// - 저장: 기존 KV 네임스페이스(jupjup-stats, 바인딩 JUPJUP_STATS)에 prefix `pmevent:` 로만 쓴다.
//     pmevent:sub:<epochMs>-<rand>  → 응모 레코드 JSON (관리자가 읽는 유일한 곳)
//     pmevent:phone:<sha256>        → 같은 번호 중복 방지 키 (1인 1회 · 중복 시 409)
//     pmevent:pid:<sha256>          → 같은 피클 아이디 중복 방지 키 (1인 1회 · 중복 시 409)
//     신규 레코드는 form_ver: 2 · pickle_id: "@<normalized>" 를 포함한다(기존 v1 레코드는 그대로 둔다).
// - 응답: Accept/Content-Type 이 JSON 이면 JSON, 아니면 깔끔한 HTML 완료/안내 페이지.
// - 보안: GET 등 다른 메서드는 405 — 공개 GET 으로 응모 목록·전화번호를 절대 노출하지 않는다.
//   (관리자 조회는 functions/api/pm-event/admin.js — REPORT_KEY 인증 필요)
// - 마감: 2027-01-14 23:59:59 KST(UTC+9) 이후 제출 차단(403 closed).
// - 발표: 2027-01-15 · 스타벅스 아메리카노 T 기프티콘 10명 · 개인정보 보유 2027-01-22 까지.

const KV_BINDING = 'JUPJUP_STATS';
const PREFIX = 'pmevent:';
const SUB_PREFIX = PREFIX + 'sub:';
const PHONE_PREFIX = PREFIX + 'phone:';
const PICKLE_ID_PREFIX = PREFIX + 'pid:';

const DEADLINE_MS = Date.parse('2027-01-14T23:59:59+09:00'); // = 2027-01-14T14:59:59Z
const KST_OFFSET_MS = 9 * 60 * 60 * 1000;

// 퀴즈 정답 — 공백을 모두 제거한 뒤 비교한다. (HTML·응답에 절대 싣지 않는다)
const ANSWER_NORM = '내대화로프로젝트정리하기';

const MAX_REVIEW_CHARS = 200;
const MAX_UA_CHARS = 200;
const MAX_BODY_CHARS = 20000;
const MAX_RENDER_AGE_MS = 24 * 60 * 60 * 1000; // 페이지 열고 24시간 안에 제출한 것만 submit_ms 로 인정

const FORM_VER = 2;
const DONE_MESSAGE = '참여해 주셔서 감사합니다! 2027년 1월 15일(금)에 당첨자 10분께 문자로 기프티콘을 보내드립니다.';
const DUPLICATE_MESSAGE = '이미 참여하신 번호입니다.';
const DUPLICATE_PICKLE_MESSAGE = '이미 이 피클 아이디로 참여하셨습니다.';
const PICKLE_ID_FORMAT_MESSAGE = '피클 아이디 형식을 확인해 주세요. (예: @peanut)';
const CLOSED_MESSAGE = '이벤트가 마감되었습니다. (마감: 2027년 1월 14일(목) 23:59)';
const WRONG_ANSWER_MESSAGE = '정답이 조금 다른 것 같아요. peanut desk 첫 화면 큰 버튼 문구를 다시 확인해 주세요.';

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

// 한국 휴대폰 번호 정규화: 숫자만 남기고(+82 → 0, 10… → 010…) 010XXXXXXXX(10~11자리) 형식으로.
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
  return /^010\d{7,8}$/.test(normalized);
}

// 피클 아이디 정규화: 앞 공백·앞 @ 제거 → 소문자. (저장은 "@" + normalized)
function normalizePickleId(raw) {
  return str(raw).toLowerCase().replace(/^@+/, '');
}

function isValidPickleId(normalized) {
  return /^[a-z0-9._-]{2,32}$/.test(normalized);
}

// 퀴즈 정답 비교 — 공백(스페이스·탭·줄바꿈·전각 공백 등 \s)을 모두 제거한 뒤 정확히 같은지.
function normalizeAnswer(raw) {
  return str(raw).replace(/\s+/g, '');
}

function isCorrectAnswer(normalized) {
  return normalized.length > 0 && normalized === ANSWER_NORM;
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
    '참여 완료',
    '<div class="ico" aria-hidden="true">🎉</div>'
    + '<h1>참여해 주셔서 감사합니다!</h1>'
    + '<p class="lead">2027년 1월 15일(금)에 당첨자 10분께 문자로 기프티콘을 보내드립니다.</p>'
    + '<p>응모해 주신 휴대폰 번호로 당첨 안내 문자를 보내드려요. 1인 1회 참여할 수 있습니다.</p>',
    '/pm-event/',
    '이벤트 페이지로 돌아가기'
  );
}

function duplicateHtml() {
  return pageShell(
    '이미 참여하신 번호입니다',
    '<div class="ico" aria-hidden="true">✅</div>'
    + '<h1>이미 참여하신 번호입니다.</h1>'
    + '<p>이 이벤트는 휴대폰 번호당 1회 참여할 수 있어요. 이미 응모가 완료되었습니다.</p>'
    + '<p>당첨 안내는 2027년 1월 15일(금)에 문자로 보내드립니다.</p>',
    '/pm-event/',
    '이벤트 페이지로 돌아가기'
  );
}

function duplicatePickleHtml() {
  return pageShell(
    '이미 이 피클 아이디로 참여하셨습니다',
    '<div class="ico" aria-hidden="true">✅</div>'
    + '<h1>이미 이 피클 아이디로 참여하셨습니다.</h1>'
    + '<p>이 이벤트는 피클 아이디당 1회 참여할 수 있어요. 이미 응모가 완료되었습니다.</p>'
    + '<p>당첨 안내는 2027년 1월 15일(금)에 문자로 보내드립니다.</p>',
    '/pm-event/',
    '이벤트 페이지로 돌아가기'
  );
}

function closedHtml() {
  return pageShell(
    '이벤트 마감',
    '<div class="ico" aria-hidden="true">⏰</div>'
    + '<h1>이벤트가 마감되었습니다.</h1>'
    + '<p>참여 기간(2026.12.31 ~ 2027.01.14 23:59)이 끝났습니다. 다음에 더 좋은 이벤트로 찾아올게요.</p>',
    '/',
    '피넛Pick 홈으로 가기'
  );
}

function errorHtml(message) {
  return pageShell(
    '입력 내용을 확인해 주세요',
    '<div class="ico" aria-hidden="true">✍️</div>'
    + '<h1>입력 내용을 확인해 주세요.</h1>'
    + '<p>' + esc(message) + '</p>',
    '/pm-event/',
    '이벤트 페이지로 돌아가기'
  );
}

function respond(request, status, payload) {
  // payload: { ok, code, error, message, fields }
  if (isJsonClient(request)) return jsonResponse(payload, status);
  if (status >= 200 && status < 300) return htmlResponse(doneHtml(), 200);
  if (payload && payload.code === 'duplicate') {
    if (payload.field === 'pickle_id') return htmlResponse(duplicatePickleHtml(), status);
    return htmlResponse(duplicateHtml(), status);
  }
  if (payload && payload.code === 'closed') return htmlResponse(closedHtml(), status);
  return htmlResponse(errorHtml((payload && payload.error) || '입력 내용을 확인해 주세요.'), status);
}

// ── 핸들러 ──

export async function onRequest(context) {
  const { request, env } = context;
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

    // 1) 서버 마감 시각 체크 (2027-01-14 23:59:59 KST 이후 차단)
    if (nowMs > DEADLINE_MS) {
      return respond(request, 403, { ok: false, code: 'closed', error: CLOSED_MESSAGE });
    }

    // 2) 필수값·형식 검증
    const quizNorm = normalizeAnswer(fields.quiz);
    const reviewRaw = str(fields.review);
    const phone = normalizePhone(fields.phone);
    const pickleId = normalizePickleId(fields.pickle_id);
    const consentRaw = fields.consent;
    const consent = consentRaw === true || consentRaw === 1 || consentRaw === '1'
      || str(consentRaw).toLowerCase() === 'on' || str(consentRaw).toLowerCase() === 'true'
      || str(consentRaw).toLowerCase() === 'yes';

    const errors = {};
    if (!quizNorm) errors.quiz = '퀴즈 정답을 적어 주세요.';
    if (reviewRaw.length > MAX_REVIEW_CHARS) errors.review = '한 줄 사용후기는 200자 이내로 적어 주세요.';
    if (!isValidPhone(phone)) errors.phone = '휴대폰 번호를 010으로 시작하는 올바른 번호로 입력해 주세요.';
    if (!isValidPickleId(pickleId)) errors.pickle_id = PICKLE_ID_FORMAT_MESSAGE;
    if (!consent) errors.consent = '개인정보 수집·이용 동의가 필요합니다.';

    const errorKeys = Object.keys(errors);
    if (errorKeys.length) {
      return respond(request, 400, {
        ok: false,
        code: 'invalid',
        error: errors[errorKeys[0]],
        fields: errors,
      });
    }

    // 3) 퀴즈 정답 판정 (서버에서만 · 공백 제거 후 정확 비교)
    if (!isCorrectAnswer(quizNorm)) {
      return respond(request, 400, {
        ok: false,
        code: 'wrong_answer',
        error: WRONG_ANSWER_MESSAGE,
        fields: { quiz: WRONG_ANSWER_MESSAGE },
      });
    }

    const kv = env && env[KV_BINDING];
    if (!kv) {
      return respond(request, 503, { ok: false, code: 'unavailable', error: '지금은 참여를 받을 수 없습니다. 잠시 후 다시 시도해 주세요.' });
    }

    // 4) 중복 전화번호 확인 (번호 정규화 → sha256 해시 키 · 중복이면 409)
    const phoneHash = await sha256Hex(phone);
    const dupKey = PHONE_PREFIX + phoneHash;
    let existing = null;
    try {
      existing = await kv.get(dupKey);
    } catch (e) {
      existing = null; // KV 읽기 실패는 중복 아님으로 보고 계속(제출을 막지 않음)
    }
    if (existing !== null && existing !== undefined) {
      return respond(request, 409, { ok: false, code: 'duplicate', error: DUPLICATE_MESSAGE });
    }

    // 4b) 중복 피클 아이디 확인 (정규화된 아이디 → sha256 해시 키 · 중복이면 409)
    const pickleHash = await sha256Hex(pickleId);
    const pickleDupKey = PICKLE_ID_PREFIX + pickleHash;
    let existingPickle = null;
    try {
      existingPickle = await kv.get(pickleDupKey);
    } catch (e) {
      existingPickle = null; // KV 읽기 실패는 중복 아님으로 보고 계속(제출을 막지 않음)
    }
    if (existingPickle !== null && existingPickle !== undefined) {
      return respond(request, 409, {
        ok: false,
        code: 'duplicate',
        field: 'pickle_id',
        error: DUPLICATE_PICKLE_MESSAGE,
      });
    }

    // 5) 측정 필드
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
      pickle_id: '@' + pickleId,
      quiz_ok: true,
      review: reviewRaw,
      phone: phone,
      ua: ua,
      ua_kind: uaKind,
      referer: refererHost,
      cf_country: cfCountry,
      submit_ms: submitMs,
      js_enabled: jsEnabled,
    };

    // 6) 저장 — 응모 레코드 먼저, 이어서 중복 방지 키
    try {
      await kv.put(SUB_PREFIX + id, JSON.stringify(record));
      await kv.put(dupKey, id);
      await kv.put(pickleDupKey, id);
    } catch (e) {
      return respond(request, 503, { ok: false, code: 'unavailable', error: '저장에 실패했습니다. 잠시 후 다시 시도해 주세요.' });
    }

    return respond(request, 200, { ok: true, message: DONE_MESSAGE });
  } catch (e) {
    return respond(request, 500, { ok: false, code: 'error', error: '처리 중 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.' });
  }
}
