const storageKey = 'astroagent.conversations.results-panel.v1'
const limit = 200

export function readResultsPanelStates(): Map<string, boolean> {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(storageKey) || '[]')
    if (!Array.isArray(saved)) return new Map()
    const entries = saved.filter((entry): entry is [string, boolean] => Array.isArray(entry)
      && entry.length === 2 && typeof entry[0] === 'string' && entry[0].length > 0
      && entry[0].length <= 64 && typeof entry[1] === 'boolean')
    return new Map(entries.slice(-limit))
  } catch { return new Map() }
}

export function saveResultsPanelStates(states: Map<string, boolean>) {
  while (states.size > limit) {
    const oldest = states.keys().next().value
    if (oldest === undefined) break
    states.delete(oldest)
  }
  try { localStorage.setItem(storageKey, JSON.stringify([...states])) }
  catch { /* Browser storage may be unavailable; the in-memory states still work. */ }
}

const viewStorageKey = 'astroagent.conversations.results-view.v1'

export type SavedResultViewKey =
  | 'overview'
  | 'sources'
  | 'plan'
  | 'run'
  | 'diff'
  | 'workspace'
  | 'terminal'
  | 'compute'
  | 'plot'
  | 'tables'
  | 'gaia'
  | 'vizier'
  | 'ads'
  | 'simbad'
  | 'files'
  | 'export'

export interface SavedResultViewState {
  view: SavedResultViewKey
  turnId?: string
  runId?: string
  stepId?: string
  artifactId?: string
  gaiaIndex?: number
  vizierIndex?: number
  activeFileId?: string
  activeFileScope?: 'all' | 'figures' | 'uploads'
  computeProjectId?: string
  computeTaskId?: string
  plotProjectId?: string
  plotRunId?: string
  plotTitle?: string
  plotFiles?: string[]
  tableProjectId?: string
  tableDatasetId?: string
  tableRunId?: string
}

const VALID_VIEWS = new Set<SavedResultViewKey>([
  'overview',
  'sources',
  'plan',
  'run',
  'diff',
  'workspace',
  'terminal',
  'compute',
  'plot',
  'tables',
  'gaia',
  'vizier',
  'ads',
  'simbad',
  'files',
  'export',
])

let viewCache: Map<string, SavedResultViewState> | null = null

function optionalString(value: unknown): string | undefined {
  return typeof value === 'string' && value.length > 0 ? value : undefined
}

function optionalNonNegativeInt(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : undefined
}

function normalizeViewState(raw: unknown): SavedResultViewState | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const item = raw as Record<string, unknown>
  if (typeof item.view !== 'string' || !VALID_VIEWS.has(item.view as SavedResultViewKey)) return null
  const scope = item.activeFileScope
  const plotFiles = Array.isArray(item.plotFiles)
    ? item.plotFiles.filter((file): file is string => typeof file === 'string' && file.length > 0)
    : undefined
  return {
    view: item.view as SavedResultViewKey,
    turnId: optionalString(item.turnId),
    runId: optionalString(item.runId),
    stepId: optionalString(item.stepId),
    artifactId: optionalString(item.artifactId),
    gaiaIndex: optionalNonNegativeInt(item.gaiaIndex),
    vizierIndex: optionalNonNegativeInt(item.vizierIndex),
    activeFileId: optionalString(item.activeFileId),
    activeFileScope: scope === 'all' || scope === 'figures' || scope === 'uploads' ? scope : undefined,
    computeProjectId: optionalString(item.computeProjectId),
    computeTaskId: optionalString(item.computeTaskId),
    plotProjectId: optionalString(item.plotProjectId),
    plotRunId: optionalString(item.plotRunId),
    plotTitle: optionalString(item.plotTitle),
    plotFiles: plotFiles && plotFiles.length ? plotFiles : undefined,
    tableProjectId: optionalString(item.tableProjectId),
    tableDatasetId: optionalString(item.tableDatasetId),
    tableRunId: optionalString(item.tableRunId),
  }
}

function ensureViewCache(): Map<string, SavedResultViewState> {
  if (viewCache) return viewCache
  const next = new Map<string, SavedResultViewState>()
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(viewStorageKey) || '[]')
    if (Array.isArray(saved)) {
      for (const entry of saved.slice(-limit)) {
        if (!Array.isArray(entry) || entry.length !== 2) continue
        const [cid, rawState] = entry
        if (typeof cid !== 'string' || cid.length === 0 || cid.length > 64) continue
        const normalized = normalizeViewState(rawState)
        if (normalized) next.set(cid, normalized)
      }
    }
  } catch {
    // Ignore storage unavailability or corrupted data.
  }
  viewCache = next
  return viewCache
}

function flushViewCache(states: Map<string, SavedResultViewState>) {
  while (states.size > limit) {
    const oldest = states.keys().next().value
    if (oldest === undefined) break
    states.delete(oldest)
  }
  try {
    localStorage.setItem(viewStorageKey, JSON.stringify([...states]))
  } catch {
    // Browser storage may be unavailable; in-memory states still work.
  }
}

export function getConversationResultView(conversationId: string): SavedResultViewState | undefined {
  if (!conversationId || conversationId.length > 64) return undefined
  return ensureViewCache().get(conversationId)
}

export function setConversationResultView(conversationId: string, state: SavedResultViewState): void {
  if (!conversationId || conversationId.length > 64 || !VALID_VIEWS.has(state.view)) return
  const cache = ensureViewCache()
  cache.delete(conversationId)
  cache.set(conversationId, state)
  flushViewCache(cache)
}

export function deleteConversationResultViews(conversationIds: string[]): void {
  const cache = ensureViewCache()
  let changed = false
  for (const id of conversationIds) {
    if (cache.delete(id)) changed = true
  }
  if (changed) flushViewCache(cache)
}

// Older chat cards stored their result links for the lifetime of one tab.
// The identity store clears both private storage areas on account changes.
export function readResultLink(key: string): string | null {
  try {
    const value = localStorage.getItem(key)
    if (value) return value
  } catch { /* Session storage may still be available. */ }
  const legacy = sessionStorage.getItem(key)
  if (legacy) saveResultLink(key, legacy)
  return legacy
}

export function saveResultLink(key: string, value: string) {
  try { localStorage.setItem(key, value) }
  catch { sessionStorage.setItem(key, value) }
}

export function readStoredTool(key: string): { projectId?: string; taskId?: string; runId?: string; datasetId?: string } | null {
  try {
    const raw = readResultLink(key)
    return raw ? (JSON.parse(raw) as { projectId?: string; taskId?: string; runId?: string; datasetId?: string }) : null
  } catch {
    return null
  }
}
