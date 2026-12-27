import { isShortcut } from '../utils/workbenchShortcuts'
import { nextTick } from 'vue'
import { runsApi } from '../api/runs'
import { userProvidersApi } from '../api/model-providers'
import { identityUser } from '../identity-state'
import type { AgentEvent, AgentRunSnapshot } from '../types'
import type { components } from '../types/generated'
import { APPEARANCE_STORAGE_KEY, DEFAULT_APPEARANCE, loadSavedAppearance, useAppearance, type AppearancePreferences } from './appearance'
import { activeLocale, LOCALE_STORAGE_KEY, setActiveLocale } from './locale'
import { useModels } from './models'
import { changePreference, choices, preferenceKey, preferences, saveFailed, waitForPreferenceSync, type Pref } from './workspacePreferences'

type Receipt = components['schemas']['BrowserReceipt']
type Args = Record<string, unknown>
const values = {
  locale: ['zh-CN', 'en'],
  theme: ['obsidian', 'emerald'],
  density: ['compact', 'comfortable', 'spacious'],
  cornerStyle: ['sharp', 'rounded', 'soft'],
  fontScale: ['sm', 'md', 'lg', 'xl'],
  readingWidth: ['narrow', 'standard', 'wide'],
  readingFont: ['sans', 'serif'],
}
const origins = new Set<string>()
const processing = new Map<string, Promise<void>>()

function originKey(owner: string, run: AgentRunSnapshot) {
  return `astroagent.action.${owner}.${run.id}.${run.client_request_id}`
}

export function bindBrowserRun(run: AgentRunSnapshot) {
  const owner = identityUser.value?.id
  if (!owner) return
  const key = originKey(owner, run)
  origins.add(key)
  try { sessionStorage.setItem(key, '1') } catch { /* In-memory scope only. */ }
}

export function releaseBrowserRun(run: AgentRunSnapshot) {
  const owner = identityUser.value?.id
  if (!owner) return
  const key = originKey(owner, run)
  origins.delete(key)
  try {
    if (!sessionStorage.getItem(key)) return
    for (const entry of Object.keys(sessionStorage)) {
      if (entry === key || entry.startsWith(key + '.')) sessionStorage.removeItem(entry)
    }
  } catch { /* Storage disabled. */ }
}

function applyAppearance(args: Args) {
  if (!Object.keys(args).length) throw new Error()
  for (const [key, value] of Object.entries(args)) {
    if (Object.hasOwn(values, key)) {
      if (typeof value !== 'string' || !values[key as keyof typeof values].includes(value)) throw new Error()
    } else if (!Object.hasOwn(DEFAULT_APPEARANCE, key) || typeof value !== 'boolean') throw new Error()
  }
  const { locale, ...patch } = args
  const store = useAppearance()
  if (Object.keys(patch).length) {
    store.$patch(patch as Partial<AppearancePreferences>)
    store.apply()
    const saved = JSON.parse(localStorage.getItem(APPEARANCE_STORAGE_KEY) || '{}')
    const restored = loadSavedAppearance()
    for (const [key, value] of Object.entries(patch)) {
      if (saved[key] !== value || restored[key as keyof AppearancePreferences] !== value) throw new Error()
    }
  }
  if (locale === 'en' || locale === 'zh-CN') {
    setActiveLocale(locale)
    if (localStorage.getItem(LOCALE_STORAGE_KEY) !== locale || document.documentElement.lang !== locale) throw new Error()
  }
}

async function executeAction(kind: unknown, args: Args, receipt: Receipt) {
  if (kind === 'appearance') {
    applyAppearance(args)
  } else if (kind === 'appearance_read') {
    receipt.appearance = { ...useAppearance().$state, locale: activeLocale() }
  } else if (kind === 'preference' || kind === 'preference_read') {
    const key = args.key as Pref
    if (typeof key !== 'string' || !Object.hasOwn(choices, key) || isShortcut(key)
      || ['externalConfirm', 'filePolicy', 'confirmLarge', 'saveQuery', 'saveSnapshot', 'retrieval', 'pasteFiles', 'desktop'].includes(key)) throw new Error()
    const options: readonly string[] = choices[key]
    if (kind === 'preference_read') {
      receipt.choices = [...options]
      receipt.value = preferences[key]
    } else {
      if (typeof args.value !== 'string' || !options.includes(args.value)) throw new Error()
      changePreference(key, args.value)
      await waitForPreferenceSync()
      if (saveFailed.value || JSON.parse(localStorage.getItem(preferenceKey) || '{}')[key] !== args.value) throw new Error()
    }
  } else if (kind === 'default_model') {
    if (typeof args.model !== 'string' || typeof args.revision !== 'number') throw new Error()
    const result = await userProvidersApi.defaultModel(args.model, args.revision)
    if (result.default_model !== args.model) throw new Error()
    const models = useModels()
    await models.load(true)
    if (models.error || models.loading || (args.model && models.defaultModel !== args.model)) throw new Error()
  } else throw new Error()
  await nextTick()
  receipt.ok = true
}

export async function handleBrowserAction(run: AgentRunSnapshot, event: AgentEvent) {
  const owner = identityUser.value?.id
  const data = event.payload
  if (!owner || event.type !== 'browser.request' || event.run_id !== run.id || data?.receipt
    || !['running', 'planning'].includes(run.state) || typeof data?.action_id !== 'string'
    || typeof data.expires_at !== 'number' || data.expires_at * 1000 <= Date.now()) return
  const active = () => {
    try {
      const current = localStorage.getItem('astroagent.identity.owner')
      return identityUser.value?.id === owner && (!current || current === owner)
    } catch { return false }
  }
  if (!active()) return
  const origin = originKey(owner, run)
  const key = origin + '.' + data.action_id
  if (processing.has(key)) return processing.get(key)
  try {
    if (!origins.has(origin) && !sessionStorage.getItem(origin)) return
  } catch { if (!origins.has(origin)) return }
  const receipt: Receipt = { action_id: data.action_id, seq: event.seq, ok: false }
  const task = (async () => {
    try {
      const cached = sessionStorage.getItem(key)
      if (cached) Object.assign(receipt, JSON.parse(cached))
      else {
        await executeAction(data.kind, data.args as Args, receipt)
        sessionStorage.setItem(key, JSON.stringify(receipt))
      }
    } catch { receipt.ok = false }
    for (let attempt = 0; attempt < 3; attempt++) {
      if (!active() || Number(data.expires_at) * 1000 <= Date.now()) return
      try {
        await runsApi.browserReceipt(run.id, receipt)
        return
      } catch { await new Promise(resolve => setTimeout(resolve, 300 * (attempt + 1))) }
    }
  })()
  processing.set(key, task)
  try { await task } finally { processing.delete(key) }
}
