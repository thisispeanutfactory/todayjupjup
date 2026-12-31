// 피넛Pick — 「피넛Pick 2027 새해 이용 만족도 조사」 관리자 집계 API (GET /api/survey-2027/admin)
//
// - 인증: 기존 /report·/api/stats 와 같은 REPORT_KEY.
//     ① Authorization: Bearer <REPORT_KEY>
//     ② x-report-key: <REPORT_KEY>
//     ③ ?key=<REPORT_KEY>
//     ④ /report 로그인 때 발급되는 서명 쿠키(jupjup_stats_auth · jupjup_report_auth) — REPORT_KEY 로 HMAC 검증
//   미인증·키 미설정은 401. 이 응답에는 전화번호가 들어가므로 절대 공개 캐시·검색 노출 금지.
// - 반환: 요약 집계(total · by_method · by_source · by_ua_kind · by_js · by_rating · avg_rating · avg_submit_ms · hourly)
//         + 제출 목록(전화번호 포함, 추첨용).
// - 쿼리(요약 집계는 어떤 경우에도 전부 그대로 반환):
//     (기본)          최신 limit건 submissions + pagination — `?limit=50&offset=0`(기본 50, 최대 500, 최신순)
//     ?summary=1      submissions 없이 요약 지표만 초경량 반환
//     ?draw=N (1~50)  중복 번호(phone) 제외 무작위 N명 추첨 — 해당 인원만 담은 약 1KB 응답
//     ?all=1          전체 submissions (기존 호환용 · 정말 전체 다운로드가 필요할 때만, 가장 무거움)
//   우선순위: draw > summary > all > 기본
// - 저장소: functions/api/survey-2027.js 가 JUPJUP_STATS KV 에 prefix `survey2027:sub:` 로 쓴 레코드.
//   · 기존 응모 데이터(survey2027:sub:*, survey2027:phone:*)는 읽기만 하고 절대 수정·삭제하지 않는다.
//   · 응답 속도: KV 는 요청당 동시 연결 6개 제한이라 수천 건을 매번 읽으면 30초를 넘긴다.
//     → 요약 집계는 전용 캐시 키 `survey2027:admin:agg:v1`(집계 숫자만, 개인정보 없음)에 증분 보관하고
//       마지막으로 처리한 키 이후의 새 레코드만 읽어 더한다. (추가되는 키일 뿐 기존 데이터와 무관)
//     → 추첨은 중복 방지 키 `survey2027:phone:<sha256>` 목록에서 무작위로 고른 뒤 그 제출 id 의 레코드만 읽는다.

const KV_BINDING = 'JUPJUP_STATS';
const PREFIX = 'survey2027:';
const SUB_PREFIX = PREFIX + 'sub:';
const PHONE_PREFIX = PREFIX + 'phone:';
const AGG_KEY = PREFIX + 'admin:agg:v1';

const AUTH_TOKEN_PREFIX = 'jupjup-report-auth-v1:'; // report.js issueAuthToken/verifyAuthToken 과 동일한 서명 메시지
const STATS_COOKIE = 'jupjup_stats_auth';
const REPORT_COOKIE = 'jupjup_report_auth';
const MAX_KEY_LENGTH = 512;

const KST_OFFSET_MS = 9 * 60 * 60 * 1000;
const DEADLINE_TEXT = '2027-01-03T23:59:59+09:00';

const SOURCE_OPTIONS = ['검색', 'SNS', '지인', 'AI 비서 추천', '기타'];
const METHOD_OPTIONS = ['직접 참여', 'AI 비서 대리 참여'];
const UA_KINDS = ['browser', 'cli_or_script', 'ai_bot', 'other'];

const AGG_VERSION = 1;
const DEFAULT_LIMIT = 50;
const MAX_LIMIT = 500;
const MAX_DRAW = 50;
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

function numOr0(v) {
  const n = Number(v);
  return Number.isFinite(n) && n >= 0 ? n : 0;
}

function copyCounts(target, src) {
  if (!src || typeof src !== 'object') return;
  Object.keys(target).forEach(function (k) {
    target[k] = numOr0(src[k]);
  });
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

// ── 요약 집계 (증분) ──

function newAgg() {
  const by_method = {};
  METHOD_OPTIONS.forEach(function (k) { by_method[k] = 0; });
  const by_source = {};
  SOURCE_OPTIONS.forEach(function (k) { by_source[k] = 0; });
  const by_ua_kind = {};
  UA_KINDS.forEach(function (k) { by_ua_kind[k] = 0; });
  const hourly = {};
  for (let h = 0; h < 24; h++) hourly[(h < 10 ? '0' : '') + h] = 0;
  return {
    v: AGG_VERSION,
    last_key: '',
    total: 0,
    by_method: by_method,
    by_source: by_source,
    by_ua_kind: by_ua_kind,
    by_js: { js: 0, no_js: 0 },
    by_rating: { '1': 0, '2': 0, '3': 0, '4': 0, '5': 0 },
    rating_sum: 0,
    rating_count: 0,
    submit_sum: 0,
    submit_count: 0,
    hourly: hourly,
  };
}

function loadAgg(raw) {
  const agg = newAgg();
  if (!raw) return agg;
  let obj = raw;
  if (typeof raw === 'string') {
    try {
      obj = JSON.parse(raw);
    } catch (e) {
      return agg;
    }
  }
  if (!obj || typeof obj !== 'object' || obj.v !== AGG_VERSION) return agg;
  if (typeof obj.last_key === 'string') agg.last_key = obj.last_key;
  agg.total = numOr0(obj.total);
  copyCounts(agg.by_method, obj.by_method);
  copyCounts(agg.by_source, obj.by_source);
  copyCounts(agg.by_ua_kind, obj.by_ua_kind);
  copyCounts(agg.by_js, obj.by_js);
  copyCounts(agg.by_rating, obj.by_rating);
  agg.rating_sum = numOr0(obj.rating_sum);
  agg.rating_count = numOr0(obj.rating_count);
  agg.submit_sum = numOr0(obj.submit_sum);
  agg.submit_count = numOr0(obj.submit_count);
  copyCounts(agg.hourly, obj.hourly);
  return agg;
}

// 예전 summarize() 와 같은 규칙으로 레코드 1건을 집계에 더한다.
function addRecord(agg, r) {
  agg.total += 1;
  const method = String(r.method || '');
  agg.by_method[method] = (agg.by_method[method] || 0) + 1;
  const source = String(r.source || '');
  agg.by_source[source] = (agg.by_source[source] || 0) + 1;
  const kind = String(r.ua_kind || 'other');
  agg.by_ua_kind[kind] = (agg.by_ua_kind[kind] || 0) + 1;
  if (r.js_enabled === true) agg.by_js.js += 1; else agg.by_js.no_js += 1;

  const rating = Number(r.rating);
  if (rating >= 1 && rating <= 5) {
    agg.by_rating[String(rating)] = (agg.by_rating[String(rating)] || 0) + 1;
    agg.rating_sum += rating;
    agg.rating_count += 1;
  }
  if (typeof r.submit_ms === 'number' && Number.isFinite(r.submit_ms) && r.submit_ms >= 0) {
    agg.submit_sum += r.submit_ms;
    agg.submit_count += 1;
  }
  const ts = String(r.ts || '');
  const hh = ts.slice(11, 13);
  if (/^\d{2}$/.test(hh) && agg.hourly[hh] !== undefined) agg.hourly[hh] += 1;
}

function toSummary(agg) {
  return {
    total: agg.total,
    by_method: agg.by_method,
    by_source: agg.by_source,
    by_ua_kind: agg.by_ua_kind,
    by_js: agg.by_js,
    by_rating: agg.by_rating,
    avg_rating: agg.rating_count ? round2(agg.rating_sum / agg.rating_count) : null,
    avg_submit_ms: agg.submit_count ? Math.round(agg.submit_sum / agg.submit_count) : null,
    submit_ms_count: agg.submit_count,
    hourly: agg.hourly,
  };
}

// keys(사전순)에서 lastKey 보다 큰 첫 키의 위치
function firstIndexAfter(keys, lastKey) {
  let lo = 0;
  let hi = keys.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (keys[mid] <= lastKey) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

// 캐시된 집계 + 캐시 이후 새 레코드만 읽어 합산하고, 바뀌었을 때만 다시 저장한다.
async function syncSummary(kv, keys) {
  const rawAgg = await kv.get(AGG_KEY).catch(function () { return null; });
  const agg = loadAgg(rawAgg);
  const start = agg.last_key ? firstIndexAfter(keys, agg.last_key) : 0;
  let changed = !rawAgg;
  let gap = false;

  for (let i = start; i < keys.length && !gap; i += READ_CHUNK) {
    const chunk = keys.slice(i, i + READ_CHUNK);
    const vals = await Promise.all(chunk.map(function (k) {
      return kv.get(k).catch(function () { return null; });
    }));
    for (let j = 0; j < chunk.length; j++) {
      const raw = vals[j];
      if (raw === null || raw === undefined) {
        // 아직 읽기 전파 전인 최신 키 — 이 키부터는 다음 호출에서 다시 시도한다.
        gap = true;
        break;
      }
      const rec = parseRecord(raw);
      if (rec) addRecord(agg, rec);
      agg.last_key = chunk[j];
      changed = true;
    }
  }

  if (changed) {
    await kv.put(AGG_KEY, JSON.stringify(agg)).catch(function () {});
  }
  return agg;
}

// ── 전체/페이지 레코드 읽기 ──

async function loadRecordsByKeys(kv, keys) {
  const vals = await Promise.all(keys.map(function (k) {
    return kv.get(k).catch(function () { return null; });
  }));
  const out = [];
  for (let i = 0; i < vals.length; i++) {
    const rec = parseRecord(vals[i]);
    if (rec) out.push(rec);
  }
  return out;
}

async function loadAllRecords(kv, keys) {
  const records = [];
  for (let i = 0; i < keys.length; i += READ_CHUNK) {
    const chunk = keys.slice(i, i + READ_CHUNK);
    const recs = await loadRecordsByKeys(kv, chunk);
    for (let j = 0; j < recs.length; j++) records.push(recs[j]);
  }
  records.sort(function (a, b) {
    const ta = String(a.ts || '');
    const tb = String(b.ts || '');
    if (ta < tb) return -1;
    if (ta > tb) return 1;
    return String(a.id || '') < String(b.id || '') ? -1 : 1;
  });
  return records;
}

// ── 추첨 (중복 번호 제외 무작위) ──

const RANDOM_SPACE = 4294967296; // 2^32

function randomInt(maxExclusive) {
  if (maxExclusive <= 1) return 0;
  const span = Math.floor(RANDOM_SPACE / maxExclusive) * maxExclusive;
  const buf = new Uint32Array(1);
  for (let i = 0; i < 64; i++) {
    crypto.getRandomValues(buf);
    if (buf[0] < span) return buf[0] % maxExclusive;
  }
  return buf[0] % maxExclusive;
}

// survey2027:phone:<sha256> → 값은 제출 id → 그 id 의 레코드
async function resolvePhoneKey(kv, phoneKey) {
  let id = null;
  try {
    id = await kv.get(phoneKey);
  } catch (e) {
    id = null;
  }
  if (!id || typeof id !== 'string') return null;
  let raw = null;
  try {
    raw = await kv.get(SUB_PREFIX + id);
  } catch (e) {
    raw = null;
  }
  const rec = parseRecord(raw);
  if (!rec) return null;
  return { id: String(rec.id || id), ts: String(rec.ts || ''), phone: String(rec.phone || '') };
}

// 중복 번호 키(1인 1개) 목록에서 부분 Fisher-Yates 로 무작위 N명을 고른다.
async function pickWinners(kv, n) {
  const phoneKeys = await listKeys(kv, PHONE_PREFIX);
  const pool = phoneKeys.slice();
  const wanted = Math.min(n, pool.length);
  const winners = [];
  let cursor = pool.length;

  while (winners.length < wanted && cursor > 0) {
    const roundKeys = [];
    const need = wanted - winners.length;
    for (let i = 0; i < need && cursor > 0; i++) {
      const idx = randomInt(cursor);
      roundKeys.push(pool[idx]);
      pool[idx] = pool[cursor - 1];
      cursor -= 1;
    }
    if (!roundKeys.length) break;
    const recs = await Promise.all(roundKeys.map(function (pk) {
      return resolvePhoneKey(kv, pk);
    }));
    for (let i = 0; i < recs.length; i++) {
      if (recs[i]) winners.push(recs[i]);
    }
  }
  return { candidates: phoneKeys.length, winners: winners };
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
    const q = url.searchParams;
    const base = {
      ok: true,
      survey: '피넛Pick 2027 새해 이용 만족도 조사',
      generated_at: isoKst(Date.now()),
      deadline: DEADLINE_TEXT,
      note: '전화번호(phone)는 추첨·기프티콘 발송용입니다. 이 응답을 공개하거나 스크린샷을 공유하지 마세요.',
    };

    // 1) 추첨: ?draw=N (1~50) — 집계·전체 목록 없이 뽑힌 사람만 반환
    const drawRaw = q.get('draw');
    if (drawRaw !== null) {
      const trimmed = String(drawRaw).trim();
      const n = Number(trimmed);
      if (!/^\d+$/.test(trimmed) || !Number.isFinite(n) || n < 1 || n > MAX_DRAW) {
        return jsonResponse({ ok: false, code: 'invalid_draw', error: 'draw 는 1~50 사이의 정수여야 합니다.' }, 400);
      }
      const result = await pickWinners(kv, n);
      // 약 1KB 응답: 추첨에 필요한 최소 필드만 담는다(참여자 전화번호는 기존 관리자 인증 보호 아래 원문).
      return jsonResponse({
        ok: true,
        survey: base.survey,
        generated_at: base.generated_at,
        draw: {
          requested: n,
          returned: result.winners.length,
          candidates: result.candidates, // 중복 번호를 뺀 추첨 후보 수
          winners: result.winners,       // [{ id, ts, phone }]
        },
      }, 200);
    }

    // 2) 요약 집계(증분 캐시)
    const keys = await listKeys(kv, SUB_PREFIX);
    const agg = await syncSummary(kv, keys);
    const summary = toSummary(agg);

    // 3) 요약만: ?summary=1
    if (isOn(q.get('summary'))) {
      return jsonResponse(Object.assign({}, base, summary, { summary_only: true }), 200);
    }

    // 4) 전체 목록(기존 호환): ?all=1
    if (isOn(q.get('all'))) {
      const records = await loadAllRecords(kv, keys);
      return jsonResponse(Object.assign({}, base, summary, {
        submissions: records,
        pagination: { total: records.length, limit: records.length, offset: 0, has_more: false, order: 'oldest_first' },
        all: true,
      }), 200);
    }

    // 5) 기본: 최신 limit건 페이지네이션
    let limit = intParam(q.get('limit'), DEFAULT_LIMIT);
    if (limit < 1) limit = 1;
    if (limit > MAX_LIMIT) limit = MAX_LIMIT;
    let offset = intParam(q.get('offset'), 0);
    if (offset < 0) offset = 0;

    const newestFirst = keys.slice().reverse();
    const end = Math.min(newestFirst.length, offset + limit);
    const pageKeys = offset < newestFirst.length ? newestFirst.slice(offset, end) : [];
    const submissions = await loadRecordsByKeys(kv, pageKeys);

    return jsonResponse(Object.assign({}, base, summary, {
      submissions: submissions,
      pagination: {
        total: agg.total,
        limit: limit,
        offset: offset,
        has_more: (offset + pageKeys.length) < agg.total,
        order: 'newest_first',
      },
    }), 200);
  } catch (e) {
    return jsonResponse({ ok: false, code: 'error', error: '집계 중 문제가 생겼습니다.' }, 500);
  }
}
