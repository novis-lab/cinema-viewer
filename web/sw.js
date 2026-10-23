const CACHE='cinema-viewer-0.8.0';
const CORE=['/','/assets/discovery.js?v=0.8.0','/assets/discovery.css?v=0.8.0','/assets/features.js?v=0.8.0','/assets/floating.js?v=0.8.0','/assets/app.css?v=0.8.0','/assets/app.js?v=0.8.0','/assets/player.js?v=0.8.0','/assets/storage.js?v=0.8.0','/manifest.webmanifest','/icons/icon-192.png','/icons/icon-512.png'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(CACHE).then(c=>c.addAll(CORE)));});
self.addEventListener('message',e=>{if(e.data?.type==='SKIP_WAITING')self.skipWaiting();});
self.addEventListener('activate',e=>e.waitUntil((async()=>{for(const k of await caches.keys())if(k.startsWith('cinema-viewer-')&&k!==CACHE)await caches.delete(k);await self.clients.claim();})()));
self.addEventListener('fetch',e=>{
  const url=new URL(e.request.url);
  if(e.request.method!=='GET'||url.origin!==location.origin||url.pathname.startsWith('/api/'))return;
  e.respondWith((async()=>{
    try{const r=await fetch(e.request,{cache:'no-cache'});if(r.ok){const c=await caches.open(CACHE);await c.put(e.request,r.clone());}return r;}
    catch{return (await caches.match(e.request))||(e.request.mode==='navigate'?await caches.match('/'):null)||Response.error();}
  })());
});
