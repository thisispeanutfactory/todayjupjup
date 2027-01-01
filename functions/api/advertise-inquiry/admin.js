// 피넛Pick — 「광고·제휴 문의」 관리자 조회 API (GET /api/advertise-inquiry/admin)
//
// - 인증: 기존 /report·/api/stats·/api/survey-2027/admin·/api/pm-event/admin 과 같은 REPORT_KEY.
//     ① Authorization: Bearer <REPORT_KEY>
//     ② x-report-key: <REPORT_KEY>
//     ③ ?key=<REPORT_KEY>
//     ④ /report 로그인 때 발급되는 서명 쿠키(jupjup_stats_auth · jupjup_report_auth) — REPORT_KEY 로 HMAC 검증
//   미인증·키 미설정은 401. 이 응답에는 연락처가 들어가므로 절대 공개 캐시·검색 노출 금지.
// - 저장소: functions/api/advertise-inquiry.js 가 JUPJUP_STATS KV 에 prefix `advinq:sub:` 로 쓴 문의 레코드.
//   읽기만 하고 수정·삭제하지 않는다. 레이트 리밋 키(`advinq:rl:*`)는 읽지 않는다.
// - 반환: 요약(total · by_contact_type · with_company · latest_ts) + 문의 목록(contact·company·message 포함, 최신순).
// - 쿼리:
//     (기본)          최신 limit건 submissions + pagination — `?limit=50&offset=0`(기본 50, 최대 500, 최신순)
//     ?summary=1      submissions 없이 요약 지표만
//     ?all=1          전체 submissions (한 번에 다 볼 때)
// - 개인정보 최소화: 요청 IP·쿠키 값은 저장하지 않으며, 이 응답을 공개하거나 스크린샷을 공유하지 않는다.

const KV_BINDING = 'JUPJUP_STATS';
const PREFIX = 'advinq:';
const SUB_PREFIX = PREFIX + 'sub:';

const AUTH_TOKEN_PREFIX = 'jupjup-report-auth-v1:'; // report.js issueAuthToken/verifyAuthToken 과 동일한 서명 메시지
const STATS_COOKIE = 'jupjup_stats_auth';
const REPORT_COOKIE = 'jupjup_report_auth';
const MAX_KEY_LENGTH = 512;

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;
const DEFAULT_LIMIT = 50;
const MAX_LIMIT = 500;
const READ_CHUNK = 30; // 한 번에 KV 에 던지는 get 수(런타임이 동시 6개로 알아서 큐잉)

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

// ── 인증 유틸 (report.js·_middleware.js·survey-2027/admin.js·pm-event/admin.js 와 같은 방식) ──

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

// ── KV 목록 ──

// prefix 로 시작하는 키 전부(사전순 = id 의 시각순). KV list 는 최대 1000개씩 커서로 넘긴다.
async function listKeys(kv, prefix) {
  const keys = [];
  let cursor = undefined;
  for (let page = 0; page < 200; page++) {
    const res = await kv.list(cursor ? { prefix: prefix, cursor: cursor } : { prefix: prefix });
    const list = (res && res.keys) || [];
    for (let i = 0; i < list.length; i++) {
      if (list[i] && list[i].name) keys.push(list[i].name);
    }
    if (!res || res.list_complete || !res.cursor) break;
    cursor = res.cursor;
  }
  return keys;
}

function parseRecord(raw) {
  if (raw === null || raw === undefined) return null;
  try {
    const rec = typeof raw === 'string' ? JSON.parse(raw) : raw;
    if (rec && typeof rec === 'object' && !Array.isArray(rec)) return rec;
  } catch (e) {
    // 손상된 레코드는 건너뛴다
  }
  return null;
}

async function loadRecordsByKeys(kv, keys) {
  const out = [];
  for (let i = 0; i < keys.length; i += READ_CHUNK) {
    const chunk = keys.slice(i, i + READ_CHUNK);
    const vals = await Promise.all(chunk.map(function (k) {
      return kv.get(k).catch(function () { return null; });
    }));
    for (let j = 0; j < vals.length; j++) {
      const rec = parseRecord(vals[j]);
      if (rec) out.push(rec);
    }
  }
  return out;
}

// ── 쿼리 파라미터 ──

function isOn(v) {
  if (v === null || v === undefined) return false;
  const s = String(v).trim().toLowerCase();
  return s === '' || s === '1' || s === 'true' || s === 'yes' || s === 'on';
}

function intParam(v, fallback) {
  if (v === null || v === undefined || String(v).trim() === '') return fallback;
  const n = Number(v);
  if (!Number.isFinite(n)) return fallback;
  return Math.floor(n);
}

function summarize(records) {
  const byContactType = {};
  let withCompany = 0;
  let latestTs = '';
  for (let i = 0; i < records.length; i++) {
    const r = records[i];
    const t = String(r.contact_type || 'other');
    byContactType[t] = (byContactType[t] || 0) + 1;
    if (typeof r.company === 'string' && r.company.trim().length > 0) withCompany += 1;
    const ts = String(r.ts || '');
    if (ts > latestTs) latestTs = ts;
  }
  return { total: records.length, by_contact_type: byContactType, with_company: withCompany, latest_ts: latestTs || null };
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
      { 'www-authenticate': 'Bearer realm="advertise-inquiry-admin"' }
    );
  }

  const kv = env && env[KV_BINDING];
  if (!kv) {
    return jsonResponse({ ok: false, code: 'unavailable', error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }

  try {
    const q = url.searchParams;
    const base = {
      ok: true,
      endpoint: 'advertise-inquiry',
      generated_at: isoKst(Date.now()),
      note: '광고·제휴 문의 접수 목록입니다. 연락처가 들어 있으니 이 응답을 공개하거나 스크린샷을 공유하지 마세요.',
    };

    const keys = await listKeys(kv, SUB_PREFIX);
    // id 가 epochMs 로 시작하므로 사전순 = 오래된 순 → 최신순으로 뒤집는다.
    const newestFirstKeys = keys.slice().reverse();
    const records = await loadRecordsByKeys(kv, newestFirstKeys);
    const summary = summarize(records);

    // 1) 요약만: ?summary=1
    if (isOn(q.get('summary'))) {
      return jsonResponse(Object.assign({}, base, summary, { summary_only: true }), 200);
    }

    // 2) 전체 목록: ?all=1
    if (isOn(q.get('all'))) {
      return jsonResponse(Object.assign({}, base, summary, {
        submissions: records,
        pagination: { total: records.length, limit: records.length, offset: 0, has_more: false, order: 'newest_first' },
        all: true,
      }), 200);
    }

    // 3) 기본: 최신 limit건 페이지네이션
    let limit = intParam(q.get('limit'), DEFAULT_LIMIT);
    if (limit < 1) limit = 1;
    if (limit > MAX_LIMIT) limit = MAX_LIMIT;
    let offset = intParam(q.get('offset'), 0);
    if (offset < 0) offset = 0;

    const pageRecords = offset < records.length ? records.slice(offset, offset + limit) : [];

    return jsonResponse(Object.assign({}, base, summary, {
      submissions: pageRecords,
      pagination: {
        total: records.length,
        limit: limit,
        offset: offset,
        has_more: (offset + pageRecords.length) < records.length,
        order: 'newest_first',
      },
    }), 200);
  } catch (e) {
    return jsonResponse({ ok: false, code: 'error', error: '조회 중 문제가 생겼습니다.' }, 500);
  }
}
