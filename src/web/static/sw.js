/* Al-Narjis service worker, served at /sw.js so its scope is the whole site.
 *
 * Deliberately small. It does two things:
 *   1. makes the site installable as an app (home-screen icon, full screen);
 *   2. shows /static/offline.html when a page cannot be reached.
 *
 * It never stores pages, API responses, webhooks, payment or portal pages:
 * every page, price and payment status still comes live from the server. The
 * only thing it keeps is the offline page itself.
 *
 * Kill switch: if this worker ever misbehaves in production, set KILL = true
 * and deploy. Browsers fetch /sw.js without the HTTP cache, so on the next
 * visit every installed copy deletes its cache and unregisters itself.
 */
'use strict';

var VERSION = 'narjis-pwa-v1';
var KILL = false;
var OFFLINE_URL = '/static/offline.html';

self.addEventListener('install', function (event) {
  if (KILL) {
    self.skipWaiting();
    return;
  }
  event.waitUntil(
    caches.open(VERSION)
      .then(function (cache) {
        // cache: 'reload' skips the HTTP cache so a new VERSION gets the new page.
        return cache.add(new Request(OFFLINE_URL, { cache: 'reload' }));
      })
      .then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys()
      .then(function (keys) {
        return Promise.all(
          keys
            .filter(function (key) { return KILL || key !== VERSION; })
            .map(function (key) { return caches.delete(key); })
        );
      })
      .then(function () {
        if (KILL) return self.registration.unregister();
        var preload = self.registration.navigationPreload;
        return Promise.resolve(preload ? preload.enable() : null)
          .then(function () { return self.clients.claim(); });
      })
  );
});

self.addEventListener('fetch', function (event) {
  if (KILL) return;
  var request = event.request;
  // Only top-level page loads. Scripts, styles, images, API and form posts
  // are left entirely to the browser and the server.
  if (request.method !== 'GET' || request.mode !== 'navigate') return;
  if (new URL(request.url).origin !== self.location.origin) return;

  event.respondWith(
    Promise.resolve(event.preloadResponse)
      .then(function (preloaded) { return preloaded || fetch(request); })
      .catch(function () {
        return caches.match(OFFLINE_URL).then(function (page) {
          return page || Response.error();
        });
      })
  );
});
