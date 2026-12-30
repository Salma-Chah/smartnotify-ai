// SmartNotify AI Service Worker — caches ONLY non-private app shell & static Vite assets.
// NEVER caches /api/* responses, tokens, messages, drafts, or attachments.
// NEVER triggers any message send.

const SHELL_CACHE = 'smartnotify-shell-v3';
const SHELL_ASSETS = [
  '/manifest.webmanifest',
  '/icon.svg',
  '/icon-180.png',
  '/icon-192.png',
  '/icon-512.png',
];
const OFFLINE_FALLBACK = '/index.html';

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) => cache.addAll([...SHELL_ASSETS, OFFLINE_FALLBACK]))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== SHELL_CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  // Strict privacy guard: NEVER cache API routes, cross-origin requests, or non-GET requests.
  if (
    event.request.method !== 'GET' ||
    url.origin !== self.location.origin ||
    url.pathname.startsWith('/api/')
  ) {
    return;
  }

  // Navigation & root index requests use NETWORK-FIRST so new builds appear immediately,
  // falling back to cached shell index.html only when offline.
  if (event.request.mode === 'navigate' || url.pathname === '/' || url.pathname === '/index.html') {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          if (response && response.ok && response.type === 'basic') {
            const copy = response.clone();
            caches.open(SHELL_CACHE).then((cache) => cache.put(OFFLINE_FALLBACK, copy));
          }
          return response;
        })
        .catch(() => caches.match(OFFLINE_FALLBACK))
    );
    return;
  }

  // Cache-first ONLY for hashed Vite assets (/assets/*) and static icons/manifest.
  const isStaticAsset =
    url.pathname.startsWith('/assets/') || SHELL_ASSETS.includes(url.pathname);

  if (isStaticAsset) {
    event.respondWith(
      caches.match(event.request).then((cached) => {
        if (cached) return cached;
        return fetch(event.request).then((response) => {
          if (response && response.ok && response.type === 'basic') {
            const copy = response.clone();
            caches.open(SHELL_CACHE).then((cache) => cache.put(event.request, copy));
          }
          return response;
        });
      })
    );
    return;
  }
});

self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'LOGOUT') {
    event.waitUntil(
      caches.keys().then((keys) =>
        Promise.all(keys.filter((k) => k !== SHELL_CACHE).map((k) => caches.delete(k)))
      )
    );
  }
});

// Minimal lockscreen notification — zero sensitive content exposed before session unlock.
self.addEventListener('push', (event) => {
  let title = 'SmartNotify AI';
  let body = 'Nouveau message important ou rappel à vérifier dans SmartNotify.';
  try {
    const data = event.data ? event.data.json() : null;
    if (data && typeof data.title === 'string') title = data.title.slice(0, 80);
    if (data && typeof data.body === 'string') body = data.body.slice(0, 140);
  } catch {
    // Keep minimal privacy-preserving default text.
  }
  event.waitUntil(
    self.registration.showNotification(title, {
      body,
      icon: '/icon-192.png',
      badge: '/icon-192.png',
      tag: 'smartnotify-notice',
    })
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  event.waitUntil(self.clients.openWindow('/'));
});
