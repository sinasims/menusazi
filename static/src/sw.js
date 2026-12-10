/* Service Worker for منوسازی / MenuSazi PWA
 *
 * Features:
 * - Offline-first caching for static assets (CSS, JS, fonts, images)
 * - Network-first for API calls and dynamic content
 * - Cache-first for menu pages with stale-while-revalidate
 * - Push notifications for order status updates
 * - Background sync for offline orders
 * - Automatic update detection and prompt
 *
 * Version: increment on every deploy to force cache update
 */
const SW_VERSION = '20261209-1';
const CACHE_NAME = `menusazi-v${SW_VERSION}`;
const STATIC_CACHE = `menusazi-static-v${SW_VERSION}`;
const DYNAMIC_CACHE = `menusazi-dynamic-v${SW_VERSION}`;
const IMAGE_CACHE = `menusazi-images-v${SW_VERSION}`;
const FONT_CACHE = `menusazi-fonts-v${SW_VERSION}`;

// Assets to precache on install
const PRECACHE_URLS = [
    '/',
    '/static/dist/output.css',
    '/static/src/csp-actions.js',
    '/static/fonts/Vazirmatn-Regular.woff2',
    '/static/fonts/Vazirmatn-Bold.woff2',
    '/static/fonts/Vazirmatn-SemiBold.woff2',
    '/static/fonts/Vazirmatn-Black.woff2',
    '/static/favicon/favicon.svg',
    '/static/favicon/favicon-96x96.png',
    '/static/favicon/favicon.ico',
    '/static/favicon/apple-touch-icon.png',
    '/static/favicon/web-app-manifest-192x192.png',
    '/static/favicon/web-app-manifest-512x512.png',
    '/static/vendor/gsap.min.js',
    '/static/vendor/ScrollTrigger.min.js',
];

// Maximum entries per cache (prevent unlimited growth)
const CACHE_LIMITS = {
    [DYNAMIC_CACHE]: 100,
    [IMAGE_CACHE]: 200,
    [FONT_CACHE]: 20,
};

// --------------------------------------------------------------------------- //
// Helpers
// --------------------------------------------------------------------------- //

async function limitCache(cacheName, maxEntries) {
    const cache = await caches.open(cacheName);
    const keys = await cache.keys();
    if (keys.length > maxEntries) {
        // Delete oldest entries (FIFO)
        await cache.delete(keys[0]);
        // Recurse if still over limit (should only need one iteration)
        return limitCache(cacheName, maxEntries);
    }
}

function isStaticAsset(url) {
    return url.pathname.startsWith('/static/') ||
           url.pathname.startsWith('/media/') ||
           url.pathname.match(/\.(css|js|woff2?|png|jpg|jpeg|webp|svg|ico|glb)$/i);
}

function isApiCall(url) {
    return url.pathname.startsWith('/api/');
}

function isMenuPage(url) {
    // Public menu pages: /m/<slug>/ or /m/<slug>/<path>
    return url.pathname.match(/^\/m\/[^/]+\//);
}

function isDashboardPage(url) {
    return url.pathname.startsWith('/dashboard/');
}

// --------------------------------------------------------------------------- //
// Install: precache static assets
// --------------------------------------------------------------------------- //
self.addEventListener('install', (event) => {
    console.log('[SW] Installing version', SW_VERSION);
    event.waitUntil(
        (async () => {
            const cache = await caches.open(STATIC_CACHE);
            try {
                await cache.addAll(PRECACHE_URLS);
                console.log('[SW] Precached', PRECACHE_URLS.length, 'assets');
            } catch (err) {
                console.error('[SW] Precaching failed:', err);
            }
            // Activate immediately
            await self.skipWaiting();
        })()
    );
});

// --------------------------------------------------------------------------- //
// Activate: clean old caches
// --------------------------------------------------------------------------- //
self.addEventListener('activate', (event) => {
    console.log('[SW] Activating version', SW_VERSION);
    event.waitUntil(
        (async () => {
            const cacheNames = await caches.keys();
            await Promise.all(
                cacheNames
                    .filter((name) => name.startsWith('menusazi-') && name !== CACHE_NAME && name !== STATIC_CACHE && name !== DYNAMIC_CACHE && name !== IMAGE_CACHE && name !== FONT_CACHE)
                    .map((name) => {
                        console.log('[SW] Deleting old cache:', name);
                        return caches.delete(name);
                    })
            );
            // Claim all clients immediately
            await self.clients.claim();
        })()
    );
});

// --------------------------------------------------------------------------- //
// Fetch: routing based on request type
// --------------------------------------------------------------------------- //
self.addEventListener('fetch', (event) => {
    const { request } = event;
    const url = new URL(request.url);

    // Skip non-GET requests (except for background sync POST)
    if (request.method !== 'GET' && request.method !== 'POST') {
        return;
    }

    // Skip cross-origin requests
    if (url.origin !== location.origin) {
        return;
    }

    // Skip service worker registration requests
    if (url.pathname === '/sw.js' || url.pathname.includes('serviceworker')) {
        return;
    }

    // Strategy selection based on request type
    if (isStaticAsset(url)) {
        // Static assets: cache-first with background update
        event.respondWith(cacheFirst(request, STATIC_CACHE));
        return;
    }

    if (isApiCall(url)) {
        // API calls: network-first with offline fallback
        event.respondWith(networkFirstWithOfflineFallback(request, DYNAMIC_CACHE));
        return;
    }

    if (isMenuPage(url) || url.pathname === '/') {
        // Menu pages and home: stale-while-revalidate
        event.respondWith(staleWhileRevalidate(request, DYNAMIC_CACHE));
        return;
    }

    if (isDashboardPage(url)) {
        // Dashboard: network-first (always fresh)
        event.respondWith(networkFirst(request, DYNAMIC_CACHE));
        return;
    }

    // Default: network-first
    event.respondWith(networkFirst(request, DYNAMIC_CACHE));
});

// --------------------------------------------------------------------------- //
// Caching Strategies
// --------------------------------------------------------------------------- //

// Cache-first: serve from cache, update in background
async function cacheFirst(request, cacheName) {
    const cache = await caches.open(cacheName);
    const cached = await cache.match(request);
    if (cached) {
        // Serve cached, update in background
        fetchAndCache(request, cacheName).catch(() => {});
        return cached;
    }
    // Not in cache, fetch and store
    return fetchAndCache(request, cacheName);
}

// Network-first: try network, fall back to cache
async function networkFirst(request, cacheName) {
    const cache = await caches.open(cacheName);
    try {
        const response = await fetch(request);
        if (response.ok) {
            cache.put(request, response.clone());
            await limitCache(cacheName, CACHE_LIMITS[cacheName] || 50);
        }
        return response;
    } catch (err) {
        const cached = await cache.match(request);
        if (cached) return cached;
        return offlineFallback(request);
    }
}

// Stale-while-revalidate: serve cached immediately, update in background
async function staleWhileRevalidate(request, cacheName) {
    const cache = await caches.open(cacheName);
    const cached = await cache.match(request);

    const fetchPromise = fetch(request).then((response) => {
        if (response.ok) {
            cache.put(request, response.clone());
            limitCache(cacheName, CACHE_LIMITS[cacheName] || 50);
        }
        return response;
    }).catch(() => cached); // fallback to cached if network fails

    return cached || fetchPromise;
}

// Network-first with offline fallback page
async function networkFirstWithOfflineFallback(request, cacheName) {
    const cache = await caches.open(cacheName);
    try {
        const response = await fetch(request);
        if (response.ok) {
            cache.put(request, response.clone());
            await limitCache(cacheName, CACHE_LIMITS[cacheName] || 50);
        }
        return response;
    } catch (err) {
        const cached = await cache.match(request);
        if (cached) return cached;

        // Offline fallback for API calls
        if (request.headers.get('Accept')?.includes('application/json')) {
            return new Response(JSON.stringify({
                error: 'offline',
                message: 'شما آفلاین هستید. داده‌ها در دسترس نیستند.',
                cached: false
            }), {
                status: 503,
                headers: { 'Content-Type': 'application/json' }
            });
        }
        return offlineFallback(request);
    }
}

// Fetch and cache helper
async function fetchAndCache(request, cacheName) {
    const cache = await caches.open(cacheName);
    const response = await fetch(request);
    if (response.ok) {
        cache.put(request, response.clone());
        await limitCache(cacheName, CACHE_LIMITS[cacheName] || 50);
    }
    return response;
}

// Offline fallback page
function offlineFallback(request) {
    if (request.mode === 'navigate') {
        return caches.match('/offline/') || new Response(
            `<!DOCTYPE html>
            <html lang="fa" dir="rtl">
            <head>
                <meta charset="utf-8">
                <meta name="viewport" content="width=device-width, initial-scale=1">
                <title>آفلاین — منوسازی</title>
                <style>
                    body { font-family: system-ui; text-align: center; padding: 2rem; direction: rtl; }
                    .offline { max-width: 400px; margin: 0 auto; }
                    h1 { color: #6d4031; }
                    button { background: #6d4031; color: white; border: none; padding: 0.75rem 1.5rem; border-radius: 8px; font-size: 1rem; cursor: pointer; }
                </style>
            </head>
            <body>
                <div class="offline">
                    <svg width="80" height="80" viewBox="0 0 24 24" fill="none" stroke="#6d4031" stroke-width="1.5" style="margin-bottom: 1rem;">
                        <path d="M1 1l22 22M23 1l-22 22"/>
                        <path d="M16.72 11.06A10.94 10.94 0 0 1 19 12.55"/>
                        <path d="M5 12.55a10.94 10.94 0 0 1 5.17-2.39"/>
                        <path d="M10.71 5.05A16 16 0 0 1 22.58 9"/>
                        <path d="M1.42 9a16 16 0 0 1 15.28 4.5"/>
                    </svg>
                    <h1>شما آفلاین هستید</h1>
                    <p>این صفحه بدون اتصال به اینترنت در دسترس نیست.</p>
                    <button onclick="window.location.reload()">تلاش مجدد</button>
                </div>
            </body>
            </html>`,
            { headers: { 'Content-Type': 'text/html; charset=utf-8' } }
        );
    }
    // For other requests, return a generic offline response
    return new Response('آفلاین', { status: 503 });
}

// --------------------------------------------------------------------------- //
// Push Notifications
// --------------------------------------------------------------------------- //
self.addEventListener('push', (event) => {
    if (!event.data) return;

    const data = event.data.json();
    const options = {
        body: data.body || 'سفارش شما به‌روز شد',
        icon: '/static/favicon/web-app-manifest-192x192.png',
        badge: '/static/favicon/favicon-96x96.png',
        vibrate: [200, 100, 200],
        data: data.data || {},
        actions: data.actions || [],
        requireInteraction: true,
        tag: data.tag || 'order-update',
        renotify: true,
    };

    event.waitUntil(
        self.registration.showNotification(data.title || 'منوسازی', options)
    );
});

self.addEventListener('notificationclick', (event) => {
    event.notification.close();

    const data = event.notification.data || {};
    const url = data.url || '/dashboard/orders/';

    event.waitUntil(
        clients.matchAll({ type: 'window', includeUncontrolled: true })
            .then((clientList) => {
                // Try to focus existing window
                for (const client of clientList) {
                    if (client.url.includes(url) && 'focus' in client) {
                        return client.focus();
                    }
                }
                // Open new window
                return clients.openWindow(url);
            })
    );
});

// --------------------------------------------------------------------------- //
// Background Sync (for offline orders)
// --------------------------------------------------------------------------- //
self.addEventListener('sync', (event) => {
    if (event.tag === 'sync-orders') {
        event.waitUntil(syncOrders());
    }
});

async function syncOrders() {
    // Get pending orders from IndexedDB (would need client-side coordination)
    // For now, just notify that sync happened
    console.log('[SW] Background sync triggered');
    const clients = await self.clients.matchAll();
    clients.forEach((client) => {
        client.postMessage({ type: 'SYNC_COMPLETE' });
    });
}

// --------------------------------------------------------------------------- //
// Message handling (from client)
// --------------------------------------------------------------------------- //
self.addEventListener('message', (event) => {
    if (event.data?.type === 'SKIP_WAITING') {
        self.skipWaiting();
    }
    if (event.data?.type === 'GET_VERSION') {
        event.ports[0].postMessage({ version: SW_VERSION });
    }
    if (event.data?.type === 'CACHE_MENU') {
        // Cache a specific menu page for offline access
        const menuUrl = event.data.url;
        if (menuUrl) {
            event.waitUntil(
                caches.open(DYNAMIC_CACHE).then((cache) => fetch(menuUrl).then((res) => cache.put(menuUrl, res)))
            );
        }
    }
});

// --------------------------------------------------------------------------- //
// Periodic background sync (if supported)
// --------------------------------------------------------------------------- //
self.addEventListener('periodicsync', (event) => {
    if (event.tag === 'sync-menu') {
        event.waitUntil(updateMenuCache());
    }
});

async function updateMenuCache() {
    // Could fetch and cache featured menus periodically
    console.log('[SW] Periodic menu cache update');
}

// --------------------------------------------------------------------------- //
// console.log('[SW] Service Worker loaded:', SW_VERSION);
