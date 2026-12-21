// 오늘의 줍줍 — Cloudflare Pages Functions middleware
//
// 1) / , /index.html , /events.json , /llms.txt 요청을 날짜별(Asia/Seoul)로 분류·집계해
//    KV 네임스페이스(JUPJUP_STATS)에 저장한다.
//    - AI 봇(User-Agent 패턴) / 검색 봇 / 일반 요청
// 2) GET /api/stats?days=7 로 일별 집계 JSON을 조회한다.
// 3) POST(또는 GET) /api/visit — 봇이 아닌 방문 요청이면 KST 오늘 날짜의 KV 버퍼(totals.dau)를 +1 한다.
//    (index.html이 브라우저당 하루 한 번 localStorage 키로 호출한다. 쿠키·IP·개인정보는 저장하지 않는다.)
//
// KV 무료 티어(쓰기 1,000회/일)를 지키기 위해 요청마다 KV에 쓰지 않고,
// Worker isolate 메모리 버퍼에 모았다가 15초 배치(ctx.waitUntil)로 하루치 키 하나만 갱신한다.

const KV_DAY_PREFIX = 'stats:v1:day:';
const KV_DAY_TTL_SECONDS = 90 * 24 * 60 * 60; // 90일 보관
const FLUSH_DELAY_MS = 15000;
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
const pending = new Map();
let flushScheduled = false;

async function flushPending(env) {
  const kv = env && env.JUPJUP_STATS;
  if (!kv || pending.size === 0) return;
  const snapshot = Array.from(pending.entries());
  pending.clear();
  for (const [date, part] of snapshot) {
    const key = KV_DAY_PREFIX + date;
    try {
      const existing = await kv.get(key, 'json');
      const merged = mergeDay(existing, part, date);
      await kv.put(key, JSON.stringify(merged), { expirationTtl: KV_DAY_TTL_SECONDS });
    } catch (e) {
      // 집계 실패가 사이트 응답에 영향을 주지 않도록 조용히 넘긴다.
    }
  }
}

function getPartial(date) {
  let part = pending.get(date);
  if (!part) {
    part = emptyPartial(date);
    pending.set(date, part);
  }
  return part;
}

function scheduleFlush(env, waitUntil) {
  if (flushScheduled) return;

  if (typeof waitUntil === 'function') {
    flushScheduled = true;
    const wait = new Promise((resolve) => {
      setTimeout(() => {
        flushScheduled = false;
        flushPending(env).then(resolve, resolve);
      }, FLUSH_DELAY_MS);
    });
    try {
      waitUntil(wait);
    } catch (e) {
      flushScheduled = false;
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
    note: '오늘의 줍줍 Cloudflare Pages Functions 집계입니다. / , /events.json , /llms.txt 요청을 User-Agent로 AI 봇·검색 봇·일반 요청으로 나눠 날짜별(Asia/Seoul)로 셉니다. totals.dau는 /api/visit(브라우저당 KST 하루 1회, 쿠키·IP 저장 없음)로 센 사람 방문자 수이며, 봇 요청은 제외됩니다. 집계는 요청 후 약 15초 배치로 KV에 기록되며, KV 전파 지연으로 조회에 최대 60초 정도 걸릴 수 있습니다.',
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
