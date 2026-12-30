// 피넛Pick — 「피넛Pick 2027 새해 이용 만족도 조사」 관리자 집계 API (GET /api/survey-2027/admin)
//
// - 인증: 기존 /report·/api/stats 와 같은 REPORT_KEY.
//     ① Authorization: Bearer <REPORT_KEY>
//     ② x-report-key: <REPORT_KEY>
//     ③ ?key=<REPORT_KEY>
//     ④ /report 로그인 때 발급되는 서명 쿠키(jupjup_stats_auth · jupjup_report_auth) — REPORT_KEY 로 HMAC 검증
//   미인증·키 미설정은 401. 이 응답에는 전화번호가 들어가므로 절대 공개 캐시·검색 노출 금지.
// - 반환: 요약 집계(total · by_method · by_source · by_ua_kind · by_js · avg_rating · avg_submit_ms · hourly)
//         + 전체 제출 목록(전화번호 포함, 추첨용).
// - 저장소: functions/api/survey-2027.js 가 JUPJUP_STATS KV 에 prefix `survey2027:sub:` 로 쓴 레코드.

const KV_BINDING = 'JUPJUP_STATS';
const SUB_PREFIX = 'survey2027:sub:';

const AUTH_TOKEN_PREFIX = 'jupjup-report-auth-v1:'; // report.js issueAuthToken/verifyAuthToken 과 동일한 서명 메시지
const STATS_COOKIE = 'jupjup_stats_auth';
const REPORT_COOKIE = 'jupjup_report_auth';
const MAX_KEY_LENGTH = 512;

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;
const DEADLINE_TEXT = '2027-01-03T23:59:59+09:00';

const SOURCE_OPTIONS = ['검색', 'SNS', '지인', 'AI 비서 추천', '기타'];
const METHOD_OPTIONS = ['직접 참여', 'AI 비서 대리 참여'];
const UA_KINDS = ['browser', 'cli_or_script', 'ai_bot', 'other'];

const COMMON_HEADERS = {
  'cache-control': 'no-store, no-cache, must-revalidate, max-age=0',
  'x-robots-tag': 'noindex, nofollow, noarchive',
  'referrer-policy': 'no-referrer',
  'x-content-type-options': 'nosniff',
  'x-frame-options': 'DENY',
};

function jsonResponse(body, status, extraHeaders) {
  return new Response(JSON.stringify(body), {
    status: status || 200,
    headers: Object.assign({}, COMMON_HEADERS, {
      'content-type': 'application/json; charset=utf-8',
    }, extraHeaders || {}),
  });
}

// ── 인증 유틸 (report.js·_middleware.js 와 같은 방식) ──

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

async function reportKeyMatches(secret, supplied) {
  if (typeof supplied !== 'string' || supplied.length === 0) return false;
  const a = await hmacSha256Hex(secret, 'cmp:' + secret);
  const b = await hmacSha256Hex(secret, 'cmp:' + supplied);
  return timingSafeEqualBytes(hexToBytes(a), hexToBytes(b));
}

// report.js 가 발급한 토큰 형식(<exp>.<hex hmac>)을 같은 REPORT_KEY 로 검증한다.
async function verifyReportToken(secret, token, nowMs) {
  if (typeof token !== 'string' || token.length === 0 || token.length > 160) return false;
  const dot = token.indexOf('.');
  if (dot <= 0) return false;
  const expStr = token.slice(0, dot);
  const sig = token.slice(dot + 1);
  if (!/^[0-9]{9,12}$/.test(expStr)) return false;
  const exp = Number(expStr);
  if (!Number.isFinite(exp) || exp * 1000 <= nowMs) return false;
  const expected = await hmacSha256Hex(secret, AUTH_TOKEN_PREFIX + expStr);
  return timingSafeEqualBytes(hexToBytes(expected), hexToBytes(sig));
}

async function isAuthorized(request, env, url) {
  const secret = env && typeof env.REPORT_KEY === 'string' ? env.REPORT_KEY.trim() : '';
  if (!secret) return false;

  const candidates = [];
  const authHeader = (request.headers.get('authorization') || '').trim();
  const m = /^Bearer\s+(.+)$/i.exec(authHeader);
  if (m) candidates.push(m[1].trim());
  const xKey = request.headers.get('x-report-key');
  if (xKey) candidates.push(String(xKey).trim());
  const qKey = url.searchParams.get('key');
  if (qKey) candidates.push(String(qKey).trim());

  for (let i = 0; i < candidates.length; i++) {
    const supplied = candidates[i].slice(0, MAX_KEY_LENGTH);
    if (!supplied) continue;
    try {
      if (await reportKeyMatches(secret, supplied)) return true;
    } catch (e) {
      // 다음 인증 경로 시도
    }
  }

  const cookies = [STATS_COOKIE, REPORT_COOKIE];
  for (let i = 0; i < cookies.length; i++) {
    try {
      const token = getCookieValue(request, cookies[i]);
      if (token && await verifyReportToken(secret, token, Date.now())) return true;
    } catch (e) {
      // 쿠키 검증 실패는 비인증으로 처리
    }
  }
  return false;
}

function isoKst(ms) {
  return new Date(ms + KST_OFFSET_MS).toISOString().slice(0, 19) + '+09:00';
}

function round2(n) {
  return Math.round(n * 100) / 100;
}

async function listSubmissionKeys(kv) {
  const keys = [];
  let cursor = undefined;
  for (let page = 0; page < 200; page++) {
    const res = await kv.list(cursor ? { prefix: SUB_PREFIX, cursor } : { prefix: SUB_PREFIX });
    const list = (res && res.keys) || [];
    for (let i = 0; i < list.length; i++) {
      if (list[i] && list[i].name) keys.push(list[i].name);
    }
    if (!res || res.list_complete || !res.cursor) break;
    cursor = res.cursor;
  }
  return keys;
}

function summarize(records) {
  const by_method = {};
  METHOD_OPTIONS.forEach(function (k) { by_method[k] = 0; });
  const by_source = {};
  SOURCE_OPTIONS.forEach(function (k) { by_source[k] = 0; });
  const by_ua_kind = {};
  UA_KINDS.forEach(function (k) { by_ua_kind[k] = 0; });
  const by_rating = { '1': 0, '2': 0, '3': 0, '4': 0, '5': 0 };
  const by_js = { js: 0, no_js: 0 };
  const hourly = {};
  for (let h = 0; h < 24; h++) hourly[(h < 10 ? '0' : '') + h] = 0;

  let ratingSum = 0;
  let ratingCount = 0;
  let submitSum = 0;
  let submitCount = 0;

  for (let i = 0; i < records.length; i++) {
    const r = records[i] || {};
    const method = String(r.method || '');
    by_method[method] = (by_method[method] || 0) + 1;
    const source = String(r.source || '');
    by_source[source] = (by_source[source] || 0) + 1;
    const kind = String(r.ua_kind || 'other');
    by_ua_kind[kind] = (by_ua_kind[kind] || 0) + 1;
    if (r.js_enabled === true) by_js.js += 1; else by_js.no_js += 1;

    const rating = Number(r.rating);
    if (rating >= 1 && rating <= 5) {
      by_rating[String(rating)] = (by_rating[String(rating)] || 0) + 1;
      ratingSum += rating;
      ratingCount += 1;
    }
    if (typeof r.submit_ms === 'number' && Number.isFinite(r.submit_ms) && r.submit_ms >= 0) {
      submitSum += r.submit_ms;
      submitCount += 1;
    }
    const ts = String(r.ts || '');
    const hh = ts.slice(11, 13);
    if (/^\d{2}$/.test(hh) && hourly[hh] !== undefined) hourly[hh] += 1;
  }

  return {
    total: records.length,
    by_method: by_method,
    by_source: by_source,
    by_ua_kind: by_ua_kind,
    by_js: by_js,
    by_rating: by_rating,
    avg_rating: ratingCount ? round2(ratingSum / ratingCount) : null,
    avg_submit_ms: submitCount ? Math.round(submitSum / submitCount) : null,
    submit_ms_count: submitCount,
    hourly: hourly,
  };
}

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);

  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return jsonResponse({ ok: false, code: 'method_not_allowed', error: 'Method Not Allowed' }, 405, { allow: 'GET' });
  }

  let authorized = false;
  try {
    authorized = await isAuthorized(request, env, url);
  } catch (e) {
    authorized = false;
  }
  if (!authorized) {
    return jsonResponse(
      { ok: false, code: 'unauthorized', error: 'Unauthorized' },
      401,
      { 'www-authenticate': 'Bearer realm="survey-2027-admin"' }
    );
  }

  const kv = env && env[KV_BINDING];
  if (!kv) {
    return jsonResponse({ ok: false, code: 'unavailable', error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }

  try {
    const keys = await listSubmissionKeys(kv);
    const records = [];
    const CHUNK = 20;
    for (let i = 0; i < keys.length; i += CHUNK) {
      const chunk = keys.slice(i, i + CHUNK);
      const vals = await Promise.all(chunk.map(function (k) {
        return kv.get(k).catch(function () { return null; });
      }));
      for (let j = 0; j < chunk.length; j++) {
        const raw = vals[j];
        if (!raw) continue;
        try {
          const rec = typeof raw === 'string' ? JSON.parse(raw) : raw;
          if (rec && typeof rec === 'object') records.push(rec);
        } catch (e) {
          // 손상된 레코드는 건너뛴다
        }
      }
    }

    records.sort(function (a, b) {
      const ta = String(a.ts || '');
      const tb = String(b.ts || '');
      if (ta < tb) return -1;
      if (ta > tb) return 1;
      return String(a.id || '') < String(b.id || '') ? -1 : 1;
    });

    const summary = summarize(records);
    return jsonResponse(Object.assign({
      ok: true,
      survey: '피넛Pick 2027 새해 이용 만족도 조사',
      generated_at: isoKst(Date.now()),
      deadline: DEADLINE_TEXT,
      note: '전화번호(phone)는 추첨·기프티콘 발송용입니다. 이 응답을 공개하거나 스크린샷을 공유하지 마세요.',
    }, summary, { submissions: records }), 200);
  } catch (e) {
    return jsonResponse({ ok: false, code: 'error', error: '집계 중 문제가 생겼습니다.' }, 500);
  }
}
