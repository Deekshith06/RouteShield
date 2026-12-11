import { cleanupOutdatedCaches, createHandlerBoundToURL, precacheAndRoute } from 'workbox-precaching'
import { NavigationRoute, registerRoute } from 'workbox-routing'
import { activePack, flushReports, SYNC_TAG } from './db'

declare const self: ServiceWorkerGlobalScope & {
  __WB_MANIFEST: Array<{ url: string; revision: string | null }>
}

self.addEventListener('install', event => event.waitUntil(self.skipWaiting()))
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()))
precacheAndRoute(self.__WB_MANIFEST)
cleanupOutdatedCaches()
registerRoute(new NavigationRoute(createHandlerBoundToURL('/index.html'), {
  allowlist: [/^\/(?:\?.*)?$/, /^\/(?:field-report|operations|dispatch)\/?(?:\?.*)?$/],
}))

registerRoute(({ url, sameOrigin }) => sameOrigin && url.pathname.startsWith('/api/v1/tiles/'),
  async ({ request, url }) => {
    if (!url.searchParams.has('generation') && request.cache !== 'reload') {
      try {
        const pack = await activePack()
        if (pack?.urls.includes(url.pathname)) {
          const cached = await caches.match(url.pathname, { cacheName: pack.cacheName })
          if (cached) return cached
        }
      } catch (error) {
        console.warn('Offline map storage could not be read.', error)
      }
    }
    try {
      return await fetch(request)
    } catch {
      return new Response('Tile unavailable', { status: 503 })
    }
  })


self.addEventListener('sync', ((event: ExtendableEvent & { tag: string }) => {
  if (event.tag === SYNC_TAG) {
    event.waitUntil(flushReports().then(done => {
      if (!done) throw new Error('One or more field reports still need connectivity')
    }))
  }
}) as EventListener)
