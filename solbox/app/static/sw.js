/* 솔박스 서비스 워커 (PC·휴대폰 "앱으로 설치"). 서버 주소 맨 위(/sw.js)에서 `routers/pwa.py` 가 내려준다.
   하는 일은 하나: 화면 이동(GET)이 서버에 닿지 못하면 미리 받아 둔 "연결할 수 없어요" 화면을 보인다.
   화면·자료는 저장하지 않는다 (로그인한 사람의 화면이 기기에 남지 않게). POST·HTMX·파일 받기는 건드리지 않는다. */
"use strict";
var CACHE = "solbox-offline-__VERSION__";
var OFFLINE = "/static/offline.html";

self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(CACHE)
    .then(function (c) { return c.add(new Request(OFFLINE, { cache: "reload" })); })
    .then(function () { return self.skipWaiting(); }));
});

self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k.indexOf("solbox-") === 0 && k !== CACHE; })
      .map(function (k) { return caches.delete(k); }));
  }).then(function () {
    // 화면 이동 요청을 워커가 깨어나기를 기다리지 않고 바로 서버로 보낸다 (navigation preload, 속도 개선 2026-12-10).
    // 워커가 잠들어 있다 깨는 동안(PC 에 따라 수십~수백 ms) 메뉴를 눌러도 요청이 출발하지 않았다
    if (self.registration.navigationPreload) return self.registration.navigationPreload.enable().catch(function () {});
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener("fetch", function (e) {
  var req = e.request;
  if (req.mode !== "navigate" || req.method !== "GET") return;  // 화면 이동만. 나머지는 브라우저가 그대로 처리한다
  e.respondWith(Promise.resolve(e.preloadResponse).then(function (pre) { return pre || fetch(req); }).catch(function () {
    return caches.match(OFFLINE).then(function (r) { return r || Response.error(); });
  }));
});
