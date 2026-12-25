// Decker Field App service worker: opens offline and keeps map tiles you have viewed.
const SHELL='de-shell-v1',LIBS='de-libs-v1',TILES='de-tiles-v1';
const CORE=['./','./index.html','./manifest.webmanifest','./icon-192.png','./icon-512.png'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(SHELL).then(c=>c.addAll(CORE)).then(()=>self.skipWaiting()))});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>![SHELL,LIBS,TILES].includes(k)).map(k=>caches.delete(k)))).then(()=>self.clients.claim()))});
self.addEventListener('fetch',e=>{const r=e.request;if(r.method!=='GET')return;const u=new URL(r.url);
 if(u.origin===location.origin){e.respondWith(fetch(r).then(res=>{const cp=res.clone();caches.open(SHELL).then(c=>c.put(r,cp));return res}).catch(()=>caches.match(r).then(m=>m||caches.match('./index.html'))));return}
 if(['unpkg.com','www.gstatic.com','fonts.googleapis.com','fonts.gstatic.com'].includes(u.hostname)){e.respondWith(caches.match(r).then(m=>m||fetch(r).then(res=>{const cp=res.clone();caches.open(LIBS).then(c=>c.put(r,cp));return res})));return}
 if(u.hostname==='orthos.its.ny.gov'||u.hostname==='tile.openstreetmap.org'||((u.hostname==='fwspublicservices.wim.usgs.gov'||u.hostname==='gisservices.dec.ny.gov'||u.hostname==='hazards.fema.gov')&&u.pathname.endsWith('/export'))){e.respondWith(caches.open(TILES).then(c=>c.match(r).then(m=>m||fetch(r).then(res=>{c.put(r,res.clone());return res}))));return}
});
