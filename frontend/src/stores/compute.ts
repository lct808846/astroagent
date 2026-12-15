import { notifyTask } from './workspacePreferences'
import { defineStore } from 'pinia'
import { computeApi, type ComputeResult, type ComputeTask } from '../api/compute'
import { identityUser } from '../identity-state'

export const ACTIVE_COMPUTE_STATES = new Set<ComputeTask['state']>(['queued', 'running', 'cancelling'])

export function isComputeTaskActive(state: ComputeTask['state'] | undefined | null): boolean {
  return Boolean(state && ACTIVE_COMPUTE_STATES.has(state))
}

export interface ComputeTaskSubscriber {
  onUpdate?: (task: ComputeTask) => void
  onComplete?: (task: ComputeTask, result: ComputeResult | null) => void
  onError?: (error: unknown) => void
}

interface WatchedTaskEntry {
  projectId: string
  taskId: string
  subscribers: Set<ComputeTaskSubscriber>
  lastState?: ComputeTask['state']
}

interface CachedResultEntry {
  updatedAt: string
  data: ComputeResult
}

function taskKey(projectId: string, taskId: string): string {
  return `${projectId}::${taskId}`
}

let pollTimer: ReturnType<typeof setTimeout> | undefined
let visibilityBound = false
const watched = new Map<string, WatchedTaskEntry>()
const inFlightDetails = new Map<string, Promise<ComputeTask>>()
const inFlightResults = new Map<string, Promise<ComputeResult>>()
const notifiedComplete = new Set<string>()
let pollingActive = false

export const useComputeTasks = defineStore('computeTasks', {
  state: () => ({
    ownerKey: '' as string,
    tasks: {} as Record<string, ComputeTask>,
    results: {} as Record<string, CachedResultEntry>,
  }),
  actions: {
    ensureOwner() {
      const user = identityUser.value
      const nextKey = user ? `${user.id}:${user.admin ? '1' : '0'}` : ''
      if (this.ownerKey && this.ownerKey !== nextKey) {
        this.reset()
      }
      this.ownerKey = nextKey
    },
    reset() {
      if (pollTimer) {
        clearTimeout(pollTimer)
        pollTimer = undefined
      }
      pollingActive = false
      watched.clear()
      inFlightDetails.clear()
      inFlightResults.clear()
      notifiedComplete.clear()
      this.tasks = {}
      this.results = {}
      this.unbindVisibility()
    },
    bindVisibility() {
      if (visibilityBound || typeof document === 'undefined') return
      visibilityBound = true
      document.addEventListener('visibilitychange', this.handleVisibilityChange)
    },
    unbindVisibility() {
      if (!visibilityBound || typeof document === 'undefined') return
      visibilityBound = false
      document.removeEventListener('visibilitychange', this.handleVisibilityChange)
    },
    handleVisibilityChange() {
      if (typeof document !== 'undefined' && !document.hidden && watched.size > 0) {
        this.schedulePoll(true)
      }
    },
    upsertTask(projectId: string, task: ComputeTask) {
      this.ensureOwner()
      const key = taskKey(projectId, task.id)
      this.tasks = { ...this.tasks, [key]: task }
      const entry = watched.get(key)
      if (entry) {
        entry.lastState = task.state
        for (const sub of entry.subscribers) {
          sub.onUpdate?.(task)
        }
      }
    },
    getCachedTask(projectId: string, taskId: string): ComputeTask | null {
      this.ensureOwner()
      return this.tasks[taskKey(projectId, taskId)] || null
    },
    getCachedResult(projectId: string, taskId: string, updatedAt?: string): ComputeResult | null {
      this.ensureOwner()
      const cached = this.results[taskKey(projectId, taskId)]
      if (!cached) return null
      if (updatedAt && cached.updatedAt !== updatedAt) return null
      return cached.data
    },
    async fetchDetail(projectId: string, taskId: string, force = false): Promise<ComputeTask> {
      this.ensureOwner()
      const key = taskKey(projectId, taskId)
      const cached = this.tasks[key]
      if (!force && cached && !isComputeTaskActive(cached.state)) {
        return cached
      }
      const existing = inFlightDetails.get(key)
      if (existing) return existing
      const expectedOwner = this.ownerKey
      const req = computeApi.detail(projectId, taskId).then(detail => {
        if (this.ownerKey === expectedOwner) {
          this.tasks = { ...this.tasks, [key]: detail }
        }
        return detail
      }).finally(() => {
        if (inFlightDetails.get(key) === req) inFlightDetails.delete(key)
      })
      inFlightDetails.set(key, req)
      return req
    },
    async fetchResult(projectId: string, taskId: string, updatedAt = '', force = false): Promise<ComputeResult> {
      this.ensureOwner()
      const key = taskKey(projectId, taskId)
      const cached = this.results[key]
      if (!force && cached && (!updatedAt || cached.updatedAt === updatedAt)) {
        return cached.data
      }
      const existing = inFlightResults.get(key)
      if (existing) return existing
      const expectedOwner = this.ownerKey
      const req = computeApi.result(projectId, taskId).then(data => {
        if (this.ownerKey === expectedOwner) {
          const stamp = updatedAt || this.tasks[key]?.updated_at || ''
          this.results = { ...this.results, [key]: { updatedAt: stamp, data } }
        }
        return data
      }).finally(() => {
        if (inFlightResults.get(key) === req) inFlightResults.delete(key)
      })
      inFlightResults.set(key, req)
      return req
    },
    watchTask(projectId: string, taskId: string, subscriber: ComputeTaskSubscriber): () => void {
      this.ensureOwner()
      const key = taskKey(projectId, taskId)
      let entry = watched.get(key)
      if (!entry) {
        entry = {
          projectId,
          taskId,
          subscribers: new Set(),
          lastState: this.tasks[key]?.state,
        }
        watched.set(key, entry)
      }
      entry.subscribers.add(subscriber)
      this.bindVisibility()
      const cached = this.tasks[key]
      if (cached) {
        subscriber.onUpdate?.(cached)
        if (!isComputeTaskActive(cached.state)) {
          // Do not spin the timer for already-settled tasks.
          this.maybePruneEntry(key)
        } else {
          this.schedulePoll(false)
        }
      } else {
        this.schedulePoll(true)
      }
      return () => {
        const current = watched.get(key)
        if (!current) return
        current.subscribers.delete(subscriber)
        if (current.subscribers.size === 0) {
          watched.delete(key)
        }
        if (watched.size === 0) {
          if (pollTimer) {
            clearTimeout(pollTimer)
            pollTimer = undefined
          }
          this.unbindVisibility()
        }
      }
    },
    maybePruneEntry(key: string) {
      const entry = watched.get(key)
      if (!entry) return
      const current = this.tasks[key]
      if (current && !isComputeTaskActive(current.state) && entry.subscribers.size === 0) {
        watched.delete(key)
      }
    },
    schedulePoll(immediate = false) {
      if (pollTimer) {
        clearTimeout(pollTimer)
        pollTimer = undefined
      }
      const hasActive = [...watched.values()].some(entry => {
        const state = this.tasks[taskKey(entry.projectId, entry.taskId)]?.state
        return !state || isComputeTaskActive(state)
      })
      if (!hasActive) return
      const hidden = typeof document !== 'undefined' && document.hidden
      const delay = immediate ? 0 : hidden ? 12000 : 1200
      pollTimer = setTimeout(() => {
        pollTimer = undefined
        void this.pollTick()
      }, delay)
    },
    async pollTick() {
      if (pollingActive) return
      this.ensureOwner()
      const targets = [...watched.entries()].filter(([, entry]) => {
        const state = this.tasks[taskKey(entry.projectId, entry.taskId)]?.state
        return !state || isComputeTaskActive(state)
      })
      if (!targets.length) return
      pollingActive = true
      const expectedOwner = this.ownerKey
      try {
        await Promise.all(targets.map(async ([key, entry]) => {
          try {
            const latest = await this.fetchDetail(entry.projectId, entry.taskId, true)
            if (this.ownerKey !== expectedOwner) return
            const prev = entry.lastState
            entry.lastState = latest.state
            for (const sub of [...entry.subscribers]) {
              sub.onUpdate?.(latest)
            }
            if (prev && isComputeTaskActive(prev) && latest.state === 'failed') notifyTask('计算任务失败', 'Computation failed')
            if (latest.state === 'succeeded') {
              let resultData: ComputeResult | null = null
              try {
                resultData = await this.fetchResult(entry.projectId, entry.taskId, latest.updated_at)
              } catch { /* Subscriber may fetch or report result error directly. */ }
              const notifyKey = `${key}:${latest.updated_at}`
              if (prev && isComputeTaskActive(prev) && !notifiedComplete.has(notifyKey)) {
                notifiedComplete.add(notifyKey)
                notifyTask('计算任务完成', 'Computation finished')
                for (const sub of [...entry.subscribers]) {
                  sub.onComplete?.(latest, resultData)
                }
              }
            }
          } catch (err) {
            if (this.ownerKey !== expectedOwner) return
            for (const sub of [...entry.subscribers]) {
              sub.onError?.(err)
            }
          }
        }))
      } finally {
        pollingActive = false
        if (this.ownerKey === expectedOwner) {
          this.schedulePoll(false)
        }
      }
    },
    async cancelTask(projectId: string, taskId: string): Promise<ComputeTask> {
      this.ensureOwner()
      if (pollTimer) {
        clearTimeout(pollTimer)
        pollTimer = undefined
      }
      const updated = await computeApi.cancel(projectId, taskId)
      this.upsertTask(projectId, updated)
      if (isComputeTaskActive(updated.state)) {
        this.schedulePoll(false)
      }
      return updated
    },
    markNotified(projectId: string, taskId: string, updatedAt = '') {
      notifiedComplete.add(`${taskKey(projectId, taskId)}:${updatedAt}`)
    },
  },
})
