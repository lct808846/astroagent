import { isIdentityPage } from '../identity-state'

export type RouteChunkKey =
  | 'home'
  | 'workbench'
  | 'catalogs'
  | 'images'
  | 'literature'
  | 'papers'
  | 'settings'
  | 'admin'
  | 'identity'
  | 'feedback'
  | 'pdf-reader'

const CHUNK_LOADERS: Record<RouteChunkKey, () => Promise<unknown>> = {
  home: () => import('../views/HomeWorkspace.vue'),
  workbench: () => import('../views/App.vue'),
  catalogs: () => import('../views/CatalogWorkspace.vue'),
  images: () => import('../views/ImageLibrary.vue'),
  literature: () => import('../views/LiteratureWorkspace.vue'),
  papers: () => import('../views/PapersWorkspace.vue'),
  settings: () => import('../views/SettingsWorkspace.vue'),
  admin: () => import('../views/AdminWorkspace.vue'),
  identity: () => import('../views/IdentityWorkspace.vue'),
  feedback: () => import('../views/FeedbackWorkspace.vue'),
  'pdf-reader': () => import('../views/PdfReaderWorkspace.vue'),
}

const loadedChunks = new Set<RouteChunkKey>()
const inFlightChunks = new Map<RouteChunkKey, Promise<unknown>>()

export function routeChunkKeyForPath(path: string): RouteChunkKey {
  if (path === '/') return 'home'
  if (isIdentityPage(path)) return 'identity'
  if (path === '/settings' || path === '/account') return 'settings'
  if (path.startsWith('/admin')) return 'admin'
  if (path === '/pdf-reader') return 'pdf-reader'
  if (path === '/feedback') return 'feedback'
  if (path === '/catalogs' || path.startsWith('/catalogs/')) return 'catalogs'
  if (path === '/images' || path.startsWith('/images/')) return 'images'
  if (path === '/literature' || path.startsWith('/literature/')) return 'literature'
  if (path === '/papers' || path.startsWith('/papers/')) return 'papers'
  return 'workbench'
}

export function isChunkLoaded(key: RouteChunkKey): boolean {
  return loadedChunks.has(key)
}

export function warmRouteChunk(key: RouteChunkKey, options: { respectSaveData?: boolean; maxConcurrent?: number } = {}): Promise<void> {
  if (loadedChunks.has(key)) return Promise.resolve()
  const existing = inFlightChunks.get(key)
  if (existing) return existing.then(() => undefined, () => undefined)
  if (options.respectSaveData !== false) {
    const connection = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection
    if (connection?.saveData) return Promise.resolve()
  }
  if (options.maxConcurrent !== undefined && inFlightChunks.size >= options.maxConcurrent) {
    return Promise.resolve()
  }
  const loader = CHUNK_LOADERS[key]
  const task = loader()
    .then(() => {
      loadedChunks.add(key)
    })
    .catch(() => undefined)
    .finally(() => {
      if (inFlightChunks.get(key) === task) inFlightChunks.delete(key)
    })
  inFlightChunks.set(key, task)
  return task
}

/**
 * Preload the target route's async view chunk(s) before committing a route transition
 * so <Transition mode="out-in"> never renders an empty frame while fetching JS/CSS.
 */
export async function preloadRouteForPath(path: string, timeoutMs = 1500): Promise<void> {
  const key = routeChunkKeyForPath(path)
  const needed: RouteChunkKey[] = [key]
  // Inner workspace pages are rendered inside App.vue, so warm App alongside them.
  if (key === 'catalogs' || key === 'images' || key === 'literature' || key === 'papers') {
    needed.unshift('workbench')
  }
  const tasks = needed.map(item => warmRouteChunk(item, { respectSaveData: false }))
  if (!tasks.length) return
  await Promise.race([
    Promise.all(tasks),
    new Promise<void>(resolve => setTimeout(resolve, timeoutMs)),
  ])
}
