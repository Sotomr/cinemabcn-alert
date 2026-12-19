importScripts('./guide.js');

const shellVersion = 'dev';
const shell = 'butaca-shell-' + shellVersion;
const {snapshot, valid} = globalThis.ButacaGuide;
const path = name => new URL(name, self.registration.scope).href;
const guide = path('guide.json');
const index = path('index.html');
const assets = ['index.html','style.css','app.mjs','guide.js','manifest.webmanifest','icon-192.png','icon-512.png','tmdb-logo.svg','butaca-cover.webp'].map(path);

self.addEventListener('install', event => {
  const requests = assets.map(url => new Request(url, {cache:'reload'}));
  event.waitUntil(caches.open(shell).then(cache => cache.addAll(requests)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(key => key.startsWith('butaca-shell-') && key !== shell)
    .map(key => caches.delete(key)))).then(() => self.clients.claim()));
});

async function validResponse(response) {
  try {
    return valid(await response.clone().json());
  } catch {
    return false;
  }
}

async function fetchGuide(request) {
  const cache = await caches.open(snapshot).catch(() => null);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 6000);
  let error = 'network';
  try {
    const response = await fetch(request, {cache:'no-store', signal:controller.signal});
    if (response.ok) {
      if (await validResponse(response)) {
        await cache?.put(guide, response.clone()).catch(() => {});
        return response;
      }
      if (!controller.signal.aborted) error = 'invalid';
    }
  } catch {
    // Serve the last valid guide if the request fails.
  } finally {
    clearTimeout(timeout);
  }

  const headers = new Headers({'X-Butaca-Error':error});
  const saved = await cache?.match(guide).catch(() => null);
  if (!saved || !await validResponse(saved)) {
    return new Response(null, {status:error === 'invalid' ? 502 : 503, headers});
  }
  for (const [name, value] of saved.headers) headers.set(name, value);
  headers.set('X-Butaca-Error', error);
  headers.set('X-Butaca-Cached', '1');
  return new Response(saved.body, {status:200, headers});
}

async function fetchShell(request, url) {
  const cache = await caches.open(shell);
  if (shellVersion === 'dev') {
    try {
      const response = await fetch(request, {cache:'no-store'});
      if (response.ok) return response;
    } catch {
      // The unpackaged shell still has an offline copy.
    }
  }
  return (await cache.match(url)) || fetch(request);
}

self.addEventListener('fetch', event => {
  const {request} = event;
  if (request.method !== 'GET') return;
  if (request.url === guide) {
    event.respondWith(fetchGuide(request));
  } else if (assets.includes(request.url)) {
    event.respondWith(fetchShell(request, request.url));
  } else if (request.mode === 'navigate' && request.url.startsWith(self.registration.scope)) {
    const url = new URL(request.url);
    url.search = '';
    if (url.href === path('') || url.href === index) {
      event.respondWith(fetchShell(request, index));
    } else {
      event.respondWith(fetch(request).catch(() => caches.open(shell).then(cache => cache.match(index))));
    }
  }
});
