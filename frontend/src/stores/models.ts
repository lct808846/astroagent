import { defineStore } from 'pinia'
import { api } from '../api'
import { identityUser } from '../identity-state'
import type { AgentRunCreateRequest, ChatModelOption } from '../types'

export type ReasoningEffort = NonNullable<AgentRunCreateRequest['reasoning_effort']>
const reasoningKey = 'astroagent.models.reasoning-effort.v1'
const reasoningScopesKey = 'astroagent.models.reasoning-scopes.v1'
const effortValues: ReasoningEffort[] = ['auto', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max']
function savedReasoning(): ReasoningEffort {
  try {
    const value = localStorage.getItem(reasoningKey) as ReasoningEffort | null
    return value && effortValues.includes(value) ? value : 'auto'
  } catch { return 'auto' }
}

export function isReasoningEffort(value: unknown): value is ReasoningEffort {
  return typeof value === 'string' && effortValues.includes(value as ReasoningEffort)
}
function reasoningScopes(): Map<string, ReasoningEffort> {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(reasoningScopesKey) || '[]')
    return new Map(Array.isArray(saved) ? saved.filter((item): item is [string, ReasoningEffort] =>
      Array.isArray(item) && item.length === 2 && typeof item[0] === 'string' && isReasoningEffort(item[1])) : [])
  } catch { return new Map() }
}

const preferenceKey = 'astroagent.models.preferences.v1'
let loadedOwner = ''
function preferences(): Map<string, string> {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(preferenceKey) || '[]')
    if (!Array.isArray(saved)) return new Map()
    return new Map(saved.filter((item): item is [string, string] => Array.isArray(item) && item.length === 2
      && typeof item[0] === 'string' && item[0].length <= 100 && typeof item[1] === 'string' && item[1].length <= 128).slice(-200))
  } catch { return new Map() }
}

export const useModels = defineStore('models', {
  state: () => ({ options: [] as ChatModelOption[], defaultModel: '', configured: false, loading: false, loaded: false, error: '', preferences: preferences(), reasoningEffort: savedReasoning(), reasoningScopes: reasoningScopes() }),
  getters: {
    modelFor: state => (scope: string, previous?: string | null): string => {
      const preferred = state.preferences.get(scope) || previous || (scope.startsWith('draft:') ? state.preferences.get('draft') : undefined)
      if (preferred && state.options.some(model => model.id === preferred)) return preferred
      return state.defaultModel
    },
    reasoningFor: state => (scope: string, modelId: string, previous?: ReasoningEffort): ReasoningEffort | undefined => {
      const options = state.options.find(model => model.id === modelId)?.reasoning_efforts ?? []
      if (!options.length) return undefined
      const draft = scope === 'draft' || scope.startsWith('draft:')
      const selected = draft ? state.reasoningEffort : state.reasoningScopes.get(scope) ?? previous ?? 'auto'
      return options.includes(selected) ? selected : 'auto'
    },
    labelFor: state => (id: string): string => id === 'qwen3.8-max' ? id : state.options.find(model => model.id === id)?.label || id,
  },
  actions: {
    ensureOwner() {
      const owner = identityUser.value?.id || ''
      if (owner !== loadedOwner) {
        this.options = []
        this.defaultModel = ''
        this.configured = false
        this.loaded = false
        this.error = ''
        this.preferences = preferences()
        this.reasoningEffort = savedReasoning()
        this.reasoningScopes = reasoningScopes()
        loadedOwner = owner
      }
    },
    async load(force = false) {
      this.ensureOwner()
      if (this.loading || (this.loaded && !force)) return
      this.loading = true; this.error = ''
      try {
        const catalog = await api.models()
        this.options = catalog.models.map(model => model.id === 'qwen3.8-max' ? { ...model, label: model.id } : model)
        this.defaultModel = catalog.default_model
        this.configured = catalog.configured; this.loaded = true
      } catch (error) { this.error = error instanceof Error ? error.message : '模型列表读取失败，请稍后刷新。' }
      finally { this.loading = false }
    },
    select(scope: string, id: string) {
      if (!this.options.some(model => model.id === id)) return
      this.preferences.delete(scope); this.preferences.set(scope, id)
      this.persist()
    },
    selectReasoning(scope: string, modelId: string, value: ReasoningEffort) {
      if (!this.options.find(model => model.id === modelId)?.reasoning_efforts?.includes(value)) return
      this.rememberReasoning(scope, value)
      this.reasoningEffort = value
      try { localStorage.setItem(reasoningKey, value) } catch { /* Remain usable in memory. */ }
    },
    rememberReasoning(scope: string, value: ReasoningEffort | undefined) {
      if (!value || scope === 'draft' || scope.startsWith('draft:')) return
      this.reasoningScopes.set(scope, value)
      this.persistReasoningScopes()
    },
    persistReasoningScopes() {
      try { localStorage.setItem(reasoningScopesKey, JSON.stringify([...this.reasoningScopes])) }
      catch { /* Choices remain usable in memory. */ }
    },
    forget(scopes: string[]) {
      for (const scope of scopes) {
        this.preferences.delete(scope)
        this.reasoningScopes.delete(scope)
      }
      this.persistReasoningScopes()
      this.persist()
    },
    persist() {
      while (this.preferences.size > 200) {
        const first = this.preferences.keys().next().value
        if (first === undefined) break
        this.preferences.delete(first)
      }
      try { localStorage.setItem(preferenceKey, JSON.stringify([...this.preferences])) }
      catch { /* Choices remain usable in memory when browser storage is unavailable. */ }
    },
  },
})
