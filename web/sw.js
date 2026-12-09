const shell = 'butaca-shell-v15';
const snapshot = 'butaca-guide-v1';
const path = name => new URL(name, self.registration.scope).href;
const guide = path('guide.json');
const assets = ['', 'index.html','butaca-edic76.css','butaca-edic76.mjs','tmdb-logo.svg','galeria-manifest.webmanifest','icon-192.png','icon-512.png','butaca-cover.webp'].map(path);
self.addEventListener('install', event => {
  event.waitUntil(caches.open(shell).then(cache => cache.addAll(assets)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(key => key.startsWith('butaca-') && ![shell,snapshot].includes(key))
    .map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
async function fetchGuide(request) {
  const cache=await caches.open(snapshot);
  try {
    const response=await fetch(request,{signal:AbortSignal.timeout(18000)});
    if (!response.ok) throw new Error('Sense cartellera');
    const data=await response.clone().json();
    if (!Array.isArray(data?.films)||!Number.isFinite(Date.parse(data.as_of))||!Number.isFinite(Date.parse(data.before))) {
      throw new Error('Format de la cartellera incorrecte');
    }
    await cache.put(guide,response.clone());
    return response;
  } catch {
    const saved=await cache.match(guide);
    if (!saved) return Response.error();
    const headers=new Headers(saved.headers);
    headers.set('X-Butaca-Cached','1');
    return new Response(saved.body,{status:200,headers});
  }
}
self.addEventListener('fetch', event => {
  const {request}=event;
  if (request.method!=='GET') return;
  if (request.url===guide) event.respondWith(fetchGuide(request));
  else if (request.mode==='navigate' && [path(''),path('index.html'),path('nova'),path('cine')].includes(
    request.url.split('?')[0])) {
    event.respondWith(fetch(request,{cache:'reload'}).catch(()=>caches.open(shell).then(cache=>cache.match(path('index.html')))));
  } else if (assets.includes(request.url)) {
    event.respondWith(caches.open(shell).then(cache=>cache.match(request)).then(saved=>saved||fetch(request)));
  }
});
