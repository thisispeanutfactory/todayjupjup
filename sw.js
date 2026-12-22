/* 오늘의 줍줍 — 최소 서비스 워커 (앱 설치 요건 충족용)
   - 네트워크 우선(network-first). 온라인일 때는 항상 최신 응답을 그대로 쓴다.
   - /api/* 와 /events.json 은 절대 캐시하지 않고 항상 네트워크로만 보낸다.
   - 오프라인일 때만 정적 자원(아이콘·문서)을 캐시에서 꺼내 보여 준다. */
const CACHE = 'jupjup-pwa-v1';
const PRECACHE = ['/icon-192.png', '/icon-512.png', '/apple-touch-icon.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(PRECACHE))
      .catch(() => {})
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  let url;
  try { url = new URL(req.url); } catch (e) { return; }
  if (url.origin !== self.location.origin) return;

  // 실시간 API와 이벤트 목록은 캐시에 가두지 않는다.
  if (url.pathname.startsWith('/api/') || url.pathname === '/events.json') return;
  if (req.cache === 'no-store') return;

  event.respondWith(
    fetch(req)
      .then((res) => {
        try {
          const cc = res.headers.get('cache-control') || '';
          if (res && res.ok && res.type === 'basic' && !/no-store/i.test(cc)) {
            const copy = res.clone();
            caches.open(CACHE).then((cache) => cache.put(req, copy)).catch(() => {});
          }
        } catch (e) {}
        return res;
      })
      .catch(() => caches.match(req).then((hit) => {
        if (hit) return hit;
        if (req.mode === 'navigate') {
          return caches.match('/').then((rootHit) => rootHit || new Response(
            '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>오늘의 줍줍</title><p style="font-family:system-ui,sans-serif;padding:24px">인터넷 연결을 확인한 뒤 다시 열어 주세요.</p>',
            { status: 200, headers: { 'content-type': 'text/html; charset=utf-8' } }
          ));
        }
        return Response.error();
      }))
  );
});
