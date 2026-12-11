import Dexie, { type Table } from 'dexie'
import { api, isReceipt, isTileManifest, readJson, type IncidentInput, type TileManifest } from './api'

export const SYNC_TAG = 'ner-incident-outbox'
const TILE_CACHE_PREFIX = 'ner-offline-tiles-v2-'
const ACTIVE_PACK = 'active'
const BATCH_FAILURES = new Set([401, 403, 429])

export interface QueuedReport {
  id: string; input: IncidentInput; photo: Blob | null; state: 'pending' | 'sent' | 'failed'
  error?: string; matched?: boolean; createdAt: number; attempts?: number; nextRetryAt?: number
}

export type MapPack = TileManifest & { id: typeof ACTIVE_PACK; cacheName: string }

class FieldDB extends Dexie {
  reports!: Table<QueuedReport, string>
  mapPacks!: Table<MapPack, string>

  constructor() {
    super('ner-field-reports')
    this.version(1).stores({ reports: 'id, state, createdAt' })
    this.version(2).stores({ reports: 'id, state, createdAt', mapPacks: 'id' })
  }
}

export const db = new FieldDB()
let active: Promise<boolean> | undefined

export async function requestSync() {
  if (!('serviceWorker' in navigator)) return
  try {
    const registration = await navigator.serviceWorker.ready
    const sync = (registration as ServiceWorkerRegistration & {
      sync?: { register(tag: string): Promise<void> }
    }).sync
    if (sync) await sync.register(SYNC_TAG)
  } catch (error) {
    console.warn('Background delivery unavailable; the foreground outbox will retry.', error)
  }
}

export async function enqueue(input: IncidentInput, photo: Blob | null, replaceId?: string) {
  await db.transaction('rw', db.reports, async () => {
    if (replaceId && (await db.reports.get(replaceId))?.state !== 'failed') {
      throw new Error('The report is no longer editable.')
    }
    await db.reports.add({ id: input.id, input, photo, state: 'pending', createdAt: Date.now() })
    if (replaceId) await db.reports.delete(replaceId)
  })
  void requestSync()
  if (navigator.onLine) void flushReports().catch(console.warn)
}

function revisePending(id: string, values: Partial<QueuedReport>) {
  return db.reports.where('id').equals(id).and(item => item.state === 'pending').modify(values)
}

async function retryLater(record: QueuedReport, error: string) {
  const attempts = (record.attempts ?? 0) + 1
  await revisePending(record.id, {
    error, attempts, nextRetryAt: Date.now() + Math.min(300_000, 2000 * 2 ** Math.min(8, attempts - 1)),
  })
}

async function flushPending(force: boolean): Promise<boolean> {
  const pending = await db.reports.where('state').equals('pending').toArray()
  for (const record of pending.sort((a, b) => a.createdAt - b.createdAt)) {
    if (!force && (record.nextRetryAt ?? 0) > Date.now()) continue
    const form = new FormData()
    form.set('report', JSON.stringify(record.input))
    if (record.photo) form.set('photo', record.photo, 'field-report.jpg')
    try {
      const response = await fetch('/api/v1/incidents', {
        method: 'POST', body: form, credentials: 'same-origin', signal: AbortSignal.timeout(20_000),
      })
      if (response.ok) {
        const receipt = await readJson(response, isReceipt)
        if (receipt.id !== record.id) throw new Error('Unexpected report receipt')
        await revisePending(record.id, {
          state: 'sent', photo: null, matched: receipt.matched, error: undefined, nextRetryAt: undefined,
        })
        continue
      }
      const body: unknown = await response.json().catch(() => null)
      const error = typeof body === 'object' && body !== null && 'detail' in body && typeof body.detail === 'string'
        ? body.detail : `Upload returned HTTP ${response.status}.`
      if (BATCH_FAILURES.has(response.status) || response.status >= 500 || [408, 425].includes(response.status)) {
        await retryLater(record, error)
        if (BATCH_FAILURES.has(response.status)) break
      } else {
        await revisePending(record.id, { state: 'failed', error, nextRetryAt: undefined })
      }
    } catch (error) {
      await retryLater(record, error instanceof Error ? error.message : 'Upload interrupted')
    }
  }
  return (await db.reports.where('state').equals('pending').count()) === 0
}

export function flushReports(force = false): Promise<boolean> {
  if (!active) {
    active = (navigator.locks
      ? Promise.resolve(navigator.locks.request(SYNC_TAG, () => flushPending(force)))
      : flushPending(force)).finally(() => { active = undefined })
  }
  return active
}

export function startForegroundSync() {
  const retry = () => { if (navigator.onLine) void flushReports().catch(console.warn) }
  window.addEventListener('online', retry)
  window.addEventListener('focus', retry)
  const timer = window.setInterval(retry, 20_000)
  void db.reports.where('state').equals('pending').count().then(count => {
    if (count) void requestSync()
  }).catch(console.warn)
  retry()
  return () => {
    clearInterval(timer)
    window.removeEventListener('online', retry)
    window.removeEventListener('focus', retry)
  }
}

export function activePack() {
  return db.mapPacks.get(ACTIVE_PACK)
}

async function completePack(cache: Cache, urls: string[]) {
  const paths = new Set((await cache.keys()).map(request => new URL(request.url).pathname))
  return urls.every(url => paths.has(url))
}

export async function downloadTiles(onProgress: (done: number, total: number) => void): Promise<MapPack> {
  if (!('caches' in window) || !('serviceWorker' in navigator)) throw new Error('Open this app on HTTPS or localhost.')
  const manifest = await api('/api/v1/offline-tiles', isTileManifest)
  const pack: MapPack = {
    ...manifest, id: ACTIVE_PACK, cacheName: `${TILE_CACHE_PREFIX}${manifest.generation}-${crypto.randomUUID()}`,
  }
  const cache = await caches.open(pack.cacheName)
  let next = 0
  let done = 0
  let promoted = false
  try {
    onProgress(0, pack.urls.length)
    const download = async () => {
      while (next < pack.urls.length) {
        const url = pack.urls[next++]
        const tile = await fetch(`${url}?generation=${pack.generation}`, {
          cache: 'reload', signal: AbortSignal.timeout(30_000), credentials: 'same-origin',
        })
        if (tile.status === 409) throw new Error('The road data changed during this download. Refresh the map pack.')
        if (!tile.ok || !tile.headers.get('content-type')?.includes('x-protobuf')) {
          throw new Error(`Tile download failed (HTTP ${tile.status}).`)
        }
        await cache.put(url, tile)
        onProgress(++done, pack.urls.length)
      }
    }
    const results = await Promise.allSettled(Array.from({ length: 4 }, download))
    const rejected = results.find(result => result.status === 'rejected')
    if (rejected?.status === 'rejected') throw rejected.reason
    if (!(await completePack(cache, pack.urls))) {
      throw new Error('The offline tile pack did not pass its completeness check.')
    }
    const previous = await db.transaction('rw', db.mapPacks, async () => {
      const current = await activePack()
      if (!current || current.generation <= pack.generation) await db.mapPacks.put(pack)
      return current
    })
    if (previous && previous.generation > pack.generation) return previous
    promoted = true
    if (previous && previous.cacheName !== pack.cacheName) {
      await caches.delete(previous.cacheName).catch(console.warn)
    }
    await navigator.storage?.persist?.().catch(() => false)
    return pack
  } finally {
    if (!promoted) await caches.delete(pack.cacheName).catch(console.warn)
  }
}

export async function checkTiles(): Promise<MapPack | undefined> {
  const pack = await activePack()
  if (!pack || !('caches' in window) || !(await caches.has(pack.cacheName))) return
  const cache = await caches.open(pack.cacheName)
  if (await completePack(cache, pack.urls)) return pack
}
