self.addEventListener("install",event=>event.waitUntil(self.skipWaiting()));
self.addEventListener("activate",event=>event.waitUntil(self.clients.claim()));
self.addEventListener("fetch",event=>{
    const url=new URL(event.request.url);
    if(event.request.mode!=="navigate"||url.pathname!=="/map.html")return;
    event.respondWith(fetch(event.request).catch(()=>new Response(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>地图服务离线</title><main role="alert" style="padding:2rem;background:#fff0bc;font:18px system-ui"><h1>地图服务已断开</h1><p>请启动本地服务后重试。</p><form action="/map.html"><button>重试</button></form></main></html>',
        {headers:{"Content-Type":"text/html; charset=utf-8"}})));
});
