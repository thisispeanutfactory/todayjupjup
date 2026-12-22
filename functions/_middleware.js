// 오늘의 줍줍 — Cloudflare Pages Functions middleware
//
// 1) / , /index.html , /events.json , /llms.txt 요청을 날짜별(Asia/Seoul)로 분류·집계해
//    KV 네임스페이스(JUPJUP_STATS)에 저장한다.
//    - AI 봇(User-Agent 패턴) / 검색 봇 / 일반 요청
// 2) GET /api/stats?days=7 로 일별 집계 JSON을 조회한다.
// 3) POST(또는 GET) /api/visit — 봇이 아닌 방문 요청이면 KST 오늘 날짜의 KV 버퍼(totals.dau)를 +1 한다.
//    (index.html이 브라우저당 하루 한 번 localStorage 키로 호출한다. 쿠키·IP·개인정보는 저장하지 않는다.)
//
// KV 무료 티어(쓰기 1,000회/일, 00:00 UTC 초기화)를 넉넉히 지키기 위한 쓰기 절약:
// - 요청마다 KV에 쓰지 않고 Worker isolate 메모리 버퍼에 모은 뒤, 마지막 요청 후 15초 디바운스로
//   하루치 키(stats:v1:day:YYYY-MM-DD) 하나만 갱신한다.
// - 그마저도 그 날짜 키의 updatedAt 기준 최소 MIN_WRITE_INTERVAL_MS(3분) 간격을 지켜서 쓴다.
//   (요청이 계속 몰려도 하루 최대 약 480회, 실제 트래픽에서는 그보다 훨씬 적음)
// - 대시보드 핵심 지표는 더 자주 보이도록 예외를 둔다: AI·검색 봇 요청이 pending에 있으면
//   BOT_MIN_INTERVAL_MS(30초), 사람 DAU가 pending에 있으면 DAU_MIN_INTERVAL_MS(90초) 간격까지 허용.
// - 날짜 키 하나의 UTC 하루 쓰기는 MAX_WRITES_PER_RECORD_UTC_DAY(350)회로 상한을 둔다.
//   (DAU 조기 반영은 UTC 하루 210회까지만 허용하고 그 뒤로는 3분 간격으로 돌아간다)
//   한 UTC 하루에는 KST 날짜 키가 최대 2개만 걸치므로 하루 총량 ≤ 700회 < 1,000회.
// - KV get/put 실패(무료 한도 초과 429 포함)는 모두 try/catch로 삼켜 사이트 응답에는 영향을 주지 않는다.

const KV_DAY_PREFIX = 'stats:v1:day:';
const KV_DAY_TTL_SECONDS = 90 * 24 * 60 * 60; // 90일 보관
const FLUSH_DELAY_MS = 15000;                 // 마지막 요청 뒤 15초 모아서 flush (waitUntil 30초 한도 안)
const MIN_WRITE_INTERVAL_MS = 3 * 60 * 1000;  // 같은 날짜 키 최소 갱신 간격: 3분
const DAU_MIN_INTERVAL_MS = 90 * 1000;        // 사람 DAU가 pending에 있으면 90초 간격까지 허용
const BOT_MIN_INTERVAL_MS = 30 * 1000;        // AI·검색 봇이 pending에 있으면 30초 간격까지 허용
const MAX_WRITES_PER_RECORD_UTC_DAY = 350;    // 날짜 키 1개의 UTC 하루 쓰기 상한
const DAU_PRIORITY_WRITE_CEILING = Math.floor(MAX_WRITES_PER_RECORD_UTC_DAY * 0.6); // 이 횟수 넘으면 DAU도 3분 간격으로
const FAIL_RETRY_BACKOFF_MS = 60 * 1000;      // KV 오류 시 재시도 간격
const BUDGET_RETRY_BACKOFF_MS = 10 * 60 * 1000; // 쓰기 상한 도달 시 재시도 간격
const KST_OFFSET_MS = 9 * 60 * 60 * 1000;

// 실제 추적 경로 → 집계 키 (index.html은 / 로 합산)
const TRACKED_PATHS = new Map([
  ['/', '/'],
  ['/index.html', '/'],
  ['/events.json', '/events.json'],
  ['/llms.txt', '/llms.txt'],
]);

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

function bump(obj, key, n) {
  obj[key] = (obj[key] || 0) + n;
}

function emptyPartial(date) {
  return {
    date,
    totals: { ai: 0, search: 0, general: 0, dau: 0 },
    aiBots: {},
    searchBots: {},
    paths: {},
    aiBotPaths: {},
  };
}

function addToPartial(part, path, kind, name) {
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
}

function normalizeDay(raw) {
  const d = raw && typeof raw === 'object' ? raw : {};
  const totals = Object.assign({ ai: 0, search: 0, general: 0, dau: 0 }, d.totals || {});
  totals.ai = Number(totals.ai) || 0;
  totals.search = Number(totals.search) || 0;
  totals.general = Number(totals.general) || 0;
  totals.dau = Number(totals.dau) || 0;
  totals.all = totals.ai + totals.search + totals.general;
  return {
    date: d.date || '',
    timezone: 'Asia/Seoul',
    updatedAt: d.updatedAt || null,
    totals,
    aiBots: d.aiBots || {},
    searchBots: d.searchBots || {},
    paths: d.paths || {},
    aiBotPaths: d.aiBotPaths || {},
  };
}

function mergeDay(existingRaw, part, date) {
  const base = normalizeDay(existingRaw || { date });
  if (!base.date) base.date = date;
  base.totals.ai += part.totals.ai;
  base.totals.search += part.totals.search;
  base.totals.general += part.totals.general;
  base.totals.dau += Number(part.totals.dau) || 0;
  base.totals.all = base.totals.ai + base.totals.search + base.totals.general;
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
  base.updatedAt = new Date().toISOString();
  return base;
}

// Worker isolate 안에서만 유지되는 버퍼
const pending = new Map(); // date -> partial
let flushTimerScheduled = false;
let lastKnownWriteAt = 0;  // 이 isolate가 마지막으로 확인한 날짜 키 updatedAt (ms)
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

// pending에 봇·DAU가 섞여 있으면 그에 맞는 최소 시도 간격을 돌려준다.
function gateForPending() {
  let gate = MIN_WRITE_INTERVAL_MS;
  for (const part of pending.values()) {
    if ((part.totals.ai || 0) + (part.totals.search || 0) > 0) return BOT_MIN_INTERVAL_MS;
    if ((part.totals.dau || 0) > 0) gate = Math.min(gate, DAU_MIN_INTERVAL_MS);
  }
  return gate;
}

async function flushPending(env) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv || pending.size === 0) return;

  // KV I/O 동안 새로 들어온 요청은 새 pending에 쌓이도록, 지금까지 모은 것만 떼어 낸다.
  const snapshot = Array.from(pending.entries());
  pending.clear();

  const now = Date.now();
  const utcDay = new Date(now).toISOString().slice(0, 10);
  let retryCandidate = 0;
  const markRetry = (t) => { if (!retryCandidate || t < retryCandidate) retryCandidate = t; };

  for (const [date, part] of snapshot) {
    const key = KV_DAY_PREFIX + date;
    let existing = null;
    try {
      existing = await kv.get(key, 'json');
    } catch (e) {
      // KV 읽기 실패: 기존 기록을 모르면 덮어쓸 수 없으니 이번엔 쓰지 않고 되돌려 둔다.
      restorePending(date, part);
      markRetry(now + FAIL_RETRY_BACKOFF_MS);
      continue;
    }

    const existingUpdatedMs = existing && existing.updatedAt ? (Date.parse(existing.updatedAt) || 0) : 0;
    if (existingUpdatedMs > lastKnownWriteAt) lastKnownWriteAt = existingUpdatedMs;

    const meta = existing && existing.meta && typeof existing.meta === 'object' ? existing.meta : {};
    const writesToday = meta.utcDay === utcDay ? (Number(meta.writes) || 0) : 0;
    const hasBot = (part.totals.ai || 0) + (part.totals.search || 0) > 0;
    const hasDau = (part.totals.dau || 0) > 0;
    let minInterval = MIN_WRITE_INTERVAL_MS;
    if (hasBot) minInterval = BOT_MIN_INTERVAL_MS;
    else if (hasDau && writesToday < DAU_PRIORITY_WRITE_CEILING) minInterval = DAU_MIN_INTERVAL_MS;

    if (writesToday >= MAX_WRITES_PER_RECORD_UTC_DAY) {
      // 이 날짜 키의 UTC 하루 쓰기 상한 도달: 더 쓰지 않고 pending에 되돌려 둔다.
      restorePending(date, part);
      markRetry(now + BUDGET_RETRY_BACKOFF_MS);
      continue;
    }

    if (now - existingUpdatedMs < minInterval) {
      // 다른 isolate가 방금 쓴 경우 포함: 아직 갱신 간격 전이므로 되돌려 두고 다음 요청 때 다시 본다.
      restorePending(date, part);
      continue;
    }

    try {
      const merged = mergeDay(existing, part, date);
      merged.meta = { utcDay, writes: writesToday + 1 }; // 내부용(응답의 normalizeDay가 걸러 낸다)
      await kv.put(key, JSON.stringify(merged), { expirationTtl: KV_DAY_TTL_SECONDS });
      lastKnownWriteAt = Math.max(lastKnownWriteAt, now);
    } catch (e) {
      // KV 쓰기 실패(무료 한도 초과 429 등): 기록을 되돌려 두고 사이트 응답에는 영향을 주지 않는다.
      restorePending(date, part);
      markRetry(now + FAIL_RETRY_BACKOFF_MS);
    }
  }

  nextRetryAt = retryCandidate;
}

function scheduleFlush(env, waitUntil) {
  if (flushTimerScheduled || pending.size === 0) return;

  const now = Date.now();
  if (now < nextRetryAt) return;
  const gateMs = gateForPending();
  if (now - lastKnownWriteAt < gateMs) return; // 아직 이르다 — 다음 요청이 들어올 때 다시 판단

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

function recordRequest(env, waitUntil, path, ua) {
  if (!env || !env.JUPJUP_STATS) return;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  const client = classifyUserAgent(ua);
  addToPartial(part, path, client.kind, client.name);
  scheduleFlush(env, waitUntil);
}

// 사람 방문 DAU: AI·검색 봇이 아닌 요청만 KST 오늘 날짜의 dau를 +1 한다.
function recordVisit(env, waitUntil, ua) {
  if (!env || !env.JUPJUP_STATS) return false;
  const client = classifyUserAgent(ua);
  if (client.kind !== 'general') return false;
  const date = kstDate(Date.now());
  const part = getPartial(date);
  part.totals.dau = (part.totals.dau || 0) + 1;
  scheduleFlush(env, waitUntil);
  return true;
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
  let keys = [];
  try {
    const listed = await kv.list({ prefix: KV_DAY_PREFIX, limit: 1000 });
    keys = listed.keys.map((k) => k.name).sort();
  } catch (e) {
    keys = [];
  }
  const recentKeys = keys.slice(-days);

  const dayRecords = [];
  for (const key of recentKeys) {
    try {
      const raw = await kv.get(key, 'json');
      if (raw) dayRecords.push(normalizeDay(raw));
    } catch (e) {
      // 건너뛴다
    }
  }
  if (!dayRecords.some((d) => d.date === today)) {
    dayRecords.push(normalizeDay({ date: today }));
  }
  dayRecords.sort((a, b) => String(a.date).localeCompare(String(b.date)));

  const totals = { ai: 0, search: 0, general: 0, all: 0, dau: 0 };
  for (const d of dayRecords) {
    totals.ai += d.totals.ai;
    totals.search += d.totals.search;
    totals.general += d.totals.general;
    totals.all += d.totals.all;
    totals.dau += d.totals.dau;
  }

  return jsonResponse({
    ok: true,
    site: 'https://todayjupjup.pages.dev/',
    timezone: 'Asia/Seoul',
    generatedAt: new Date().toISOString(),
    today,
    range: { days },
    note: '오늘의 줍줍 Cloudflare Pages Functions 집계입니다. / , /events.json , /llms.txt 요청을 User-Agent로 AI 봇·검색 봇·일반 요청으로 나눠 날짜별(Asia/Seoul)로 셉니다. totals.dau는 /api/visit(브라우저당 KST 하루 1회, 쿠키·IP 저장 없음)로 센 사람 방문자 수이며, 봇 요청은 제외됩니다. 집계는 요청 후 약 15초 동안 모았다가 날짜별 키에 최소 3분 간격으로 KV에 기록되며(사람 DAU 90초·봇 요청 30초 간격까지 허용), KV 전파 지연으로 조회에 최대 60초 정도 걸릴 수 있습니다.',
    totals,
    todaySummary: dayRecords.find((d) => d.date === today),
    days: dayRecords,
  });
}

function handleVisit(request, env, waitUntil) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv) {
    return jsonResponse({ ok: false, error: 'KV binding JUPJUP_STATS is not configured.' }, 503);
  }
  const ua = request.headers.get('user-agent') || '';
  let counted = false;
  try {
    counted = recordVisit(env, waitUntil, ua);
  } catch (e) {
    counted = false;
  }
  return jsonResponse({ ok: true, counted, date: kstDate(Date.now()) }, 200);
}

export async function onRequest(context) {
  const { request, env, waitUntil, next } = context;

  let url;
  try {
    url = new URL(request.url);
  } catch (e) {
    return next();
  }
  const pathname = url.pathname;

  if (pathname === '/api/stats' || pathname === '/api/stats/') {
    return handleStats(request, env, url);
  }

  if (pathname === '/api/visit' || pathname === '/api/visit/') {
    if (request.method === 'POST' || request.method === 'GET') {
      return handleVisit(request, env, waitUntil);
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
  if (tracked && (request.method === 'GET' || request.method === 'HEAD')) {
    try {
      recordRequest(env, waitUntil, tracked, request.headers.get('user-agent') || '');
    } catch (e) {
      // 집계 오류가 페이지 응답을 막지 않게 한다.
    }
  }

  return next();
}
