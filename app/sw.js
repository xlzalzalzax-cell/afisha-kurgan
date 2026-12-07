/* Service worker: офлайн-оболочка и быстрые повторы.
   Стратегия: свои файлы — сначала сеть (чтобы обновления доезжали сразу),
   кэш — только когда сети нет. Иконки и Leaflet — из кэша, они не меняются.
   Версия подставляется при публикации (tools/deploy/publish.py), чтобы
   установленное приложение подхватывало новую сборку. */

const VERSION = 'afisha-kurgan-__BUILD__';
const SHELL = [
  './',
  './index.html',
  './manifest.webmanifest',
  './css/app.css',
  './js/store.js',
  './js/map.js',
  './js/app.js',
  './data/data.js',
  './vendor/leaflet/leaflet.js',
  './vendor/leaflet/leaflet.css',
  './icons/icon-192.png',
  './icons/icon-512.png',
];

const IMMUTABLE = /\/(vendor|icons)\//;

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(VERSION)
      .then((cache) => cache.addAll(SHELL))
      .catch(() => undefined)
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => !k.startsWith(VERSION)).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);

  // Тайлы карты: сеть, при ошибке — кэш (офлайн-карта остаётся хотя бы частично)
  if (url.hostname.endsWith('tile.openstreetmap.org') || url.hostname.endsWith('basemaps.cartocdn.com')) {
    event.respondWith(
      caches.open(`${VERSION}-tiles`).then((cache) =>
        fetch(req)
          .then((res) => { cache.put(req, res.clone()); return res; })
          .catch(() => cache.match(req)),
      ),
    );
    return;
  }

  if (url.origin !== location.origin) return;

  // Leaflet и иконки не меняются — отдаём из кэша, экономим запросы
  if (IMMUTABLE.test(url.pathname)) {
    event.respondWith(
      caches.match(req).then((cached) => cached || fetch(req).then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(VERSION).then((cache) => cache.put(req, copy));
        }
        return res;
      }).catch(() => cached)),
    );
    return;
  }

  // Всё остальное: сначала сеть, кэш — только если сети нет
  const isNavigate = req.mode === 'navigate';
  event.respondWith(
    (async () => {
      try {
        const res = await fetch(req);
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(VERSION).then((cache) => cache.put(isNavigate ? './index.html' : req, copy)).catch(() => undefined);
        }
        return res;
      } catch (_) {
        const cached = await caches.match(isNavigate ? './index.html' : req, { ignoreSearch: true });
        return cached || (await caches.match('./index.html')) || Response.error();
      }
    })(),
  );
});

/* Push-напоминания: показываем уведомление и открываем событие по клику */
self.addEventListener('push', (event) => {
  let data = { title: 'Афиша Кургана', body: '', url: './' };
  try {
    if (event.data) data = { ...data, ...event.data.json() };
  } catch (_) { /* текст вместо JSON */ }

  event.waitUntil(
    self.registration.showNotification(data.title, {
      body: data.body,
      icon: './icons/icon-192.png',
      badge: './icons/icon-192.png',
      data: { url: data.url || './' },
      vibrate: [80, 40, 80],
      actions: [{ action: 'open', title: 'Открыть' }, { action: 'unsub', title: 'Не напоминать' }],
    }),
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();

  if (event.action === 'unsub') {
    event.waitUntil((async () => {
      try {
        const reg = await self.registration.pushManager.getSubscription();
        if (reg) {
          await fetch('/api/push/unsubscribe', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ endpoint: reg.endpoint }),
          });
          await reg.unsubscribe();
        }
        try { localStorage.removeItem('afisha-push-endpoint'); } catch (_) { /* noop */ }
      } catch (_) { /* нет сети — отпишемся позже */ }
    })());
    return;
  }

  const url = (event.notification.data && event.notification.data.url) || './';
  event.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
      for (const client of list) {
        if ('focus' in client) {
          client.navigate(url);
          return client.focus();
        }
      }
      return clients.openWindow(url);
    }),
  );
});
