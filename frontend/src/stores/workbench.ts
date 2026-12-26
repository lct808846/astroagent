import { notifyReply } from './workspacePreferences'
import { defineStore } from 'pinia'
import { api, ApiError, type BundlePageOptions, type TurnExtraOptions } from '../api'
import { identityUser } from '../identity-state'
import { useProjects } from './projects'
import type { ArchivedConversation, ChatAttachment, ChatToolMode, Conversation, ConversationBundle, ConversationDetail, Turn } from '../types'

interface CachedConversation {
  detail: ConversationDetail
  turns: Turn[]
  etag: string
  hasMoreBefore: boolean
  oldestOrdinal: number | null
  totalTurns: number
}

const DEFAULT_BUNDLE_LIMIT = 30
const MAX_CACHED_CONVERSATIONS = 20
let cacheOwnerId = ''
const conversationCache = new Map<string, CachedConversation>()
const inFlightBundles = new Map<string, Promise<{ bundle: ConversationBundle | null; etag?: string; notModified: boolean }>>()

function ensureCacheOwner(): string {
  const owner = identityUser.value?.id || ''
  if (owner !== cacheOwnerId) {
    conversationCache.clear()
    inFlightBundles.clear()
    cacheOwnerId = owner
  }
  return owner
}

function fetchBundlePageDeduped(
  id: string,
  options: BundlePageOptions = { limit: DEFAULT_BUNDLE_LIMIT },
): Promise<{ bundle: ConversationBundle | null; etag?: string; notModified: boolean }> {
  const owner = ensureCacheOwner()
  const key = `${id}|${options.limit ?? ''}|${options.beforeOrdinal ?? ''}|${options.aroundTurnId ?? ''}|${options.ifNoneMatch ?? ''}`
  const existing = inFlightBundles.get(key)
  if (existing) return existing
  // A stream may finish while a route switch is fetching a running snapshot.
  const promise: ReturnType<typeof fetchBundlePageDeduped> = api.bundlePage(id, options).then(result => {
    if (owner === ensureCacheOwner() && inFlightBundles.get(key) !== promise) {
      return fetchBundlePageDeduped(id, options)
    }
    return result.notModified ? { ...result, bundle: null } : result
  }).finally(() => {
    if (inFlightBundles.get(key) === promise) inFlightBundles.delete(key)
  })
  inFlightBundles.set(key, promise)
  return promise
}

function readCached(id: string): CachedConversation | undefined {
  if (!ensureCacheOwner()) return undefined
  const entry = conversationCache.get(id)
  if (!entry) return undefined
  // Refresh LRU position.
  conversationCache.delete(id)
  conversationCache.set(id, entry)
  return entry
}

function writeCached(
  id: string,
  detail: ConversationDetail,
  turns: Turn[],
  meta: { etag?: string; hasMoreBefore?: boolean; oldestOrdinal?: number | null; totalTurns?: number } = {},
) {
  if (!ensureCacheOwner()) return
  const prev = conversationCache.get(id)
  conversationCache.delete(id)
  conversationCache.set(id, {
    detail,
    turns,
    etag: meta.etag ?? prev?.etag ?? '',
    hasMoreBefore: meta.hasMoreBefore ?? prev?.hasMoreBefore ?? false,
    oldestOrdinal: meta.oldestOrdinal !== undefined ? meta.oldestOrdinal : (prev?.oldestOrdinal ?? null),
    totalTurns: meta.totalTurns ?? Math.max(prev?.totalTurns ?? 0, turns.length),
  })
  while (conversationCache.size > MAX_CACHED_CONVERSATIONS) {
    const oldest = conversationCache.keys().next().value
    if (oldest) conversationCache.delete(oldest)
    else break
  }
}

function evictCached(id: string) {
  conversationCache.delete(id)
  for (const key of inFlightBundles.keys()) {
    if (key.startsWith(id + '|')) inFlightBundles.delete(key)
  }
}

export interface PendingTurnState {
  requestId: string
  conversationId: string
  message: string
  attachments: ChatAttachment[]
  model?: string
  toolMode?: ChatToolMode
  skillId?: string | null
  sentAt: string
  streamedText: string
  statusLabel: string
  statusPhase: string
}

function streamEvents(turn: PendingTurnState) {
  let frame: number | undefined
  let buffer = ''
  function flush() {
    if (frame !== undefined) cancelAnimationFrame(frame)
    frame = undefined
    if (buffer) turn.streamedText += buffer
    buffer = ''
  }
  return {
    flush,
    onDelta(text: string) {
      if (!turn.streamedText || typeof requestAnimationFrame === 'undefined') {
        turn.streamedText += text
        return
      }
      buffer += text
      frame ??= requestAnimationFrame(flush)
    },
    onReset() {
      buffer = ''
      flush()
      turn.streamedText = ''
    },
  }
}

export const useWorkbench = defineStore('workbench', {
  state: () => ({
    conversations: [] as Conversation[],
    archived: [] as ArchivedConversation[],
    current: null as ConversationDetail | null,
    turns: [] as Turn[],
    hasMoreBefore: false,
    oldestOrdinal: null as number | null,
    totalTurns: 0,
    loadingOlder: false,
    selectedTurnId: '',
    pending: false,
    unreadReplies: new Map<string, string>(),
    pendingTurn: null as null | PendingTurnState,
    creating: false,
    loading: false,
    loadToken: 0,
    error: '',
    errorCode: '',
    errorTurnId: '',
    panel: 'chat' as 'chat' | 'history' | 'results',
    disconnectedRequest: null as null | {
      id: string
      message: string
      requestId: string
      revision: number
      model?: string
      attachments?: ChatAttachment[]
      toolMode?: ChatToolMode
      skillId?: string | null
      extra?: TurnExtraOptions
    },
  }),
  getters: {
    selectedTurn: state => state.turns.find(t => t.turn_id === state.selectedTurnId) || null,
    running: state => state.pending || state.turns.some(t => t.execution_status === 'running'),
    // Agent runs are scoped by conversation. Only creation and unresolved legacy streams lock navigation.
    creationBlocked: state => state.creating || state.loading || state.pending || !!state.disconnectedRequest,
  },
  actions: {
    finishStream(turn: Turn) {
      const id = turn.conversation_id
      evictCached(id)
      if (turn.execution_status === 'completed') {
        this.unreadReplies.set(id, turn.turn_id)
        try {
          if (localStorage.getItem('astroagent.access.enabled') === 'on') {
            const list = JSON.parse(localStorage.getItem('astroagent.access.events') || '[]')
            const entry = {
              id, at: turn.received_at, model: turn.model, files: turn.attachments?.length || 0,
              citations: turn.context?.knowledge_citations?.length || 0,
              memories: turn.context?.memory_context?.memory_count || 0,
              history: turn.context?.memory_context?.history_count || 0,
            }
            localStorage.setItem('astroagent.access.events', JSON.stringify([entry, ...list].slice(0, 100)))
          }
        } catch { /* Storage is optional. */ }
        notifyReply()
      }
    },
    clearError() { this.error = ''; this.errorCode = ''; this.errorTurnId = '' },
    report(error: unknown) {
      this.error = error instanceof Error ? error.message : '操作未完成，请重试。'
      this.errorCode = error instanceof ApiError ? error.code : 'unexpected_error'
      this.errorTurnId = error instanceof ApiError ? error.turnId || '' : ''
    },
    async refreshList() {
      const values = await api.list()
      const previous = new Map(this.conversations.map(value => [value.id, value]))
      if (this.current && this.current.metadata_revision > (previous.get(this.current.id)?.metadata_revision ?? -1)) previous.set(this.current.id, this.current)
      this.conversations = values.map(value => {
        const current = previous.get(value.id)
        return current && current.metadata_revision > value.metadata_revision
          ? { ...value, title: current.title, metadata_revision: current.metadata_revision }
          : value
      })
      if (this.current) {
        const saved = this.conversations.find(value => value.id === this.current?.id)
        if (saved && saved.metadata_revision >= this.current.metadata_revision) {
          this.current.title = saved.title; this.current.metadata_revision = saved.metadata_revision
        }
      }
    },
    async refreshArchived() {
      this.archived = await api.archived()
    },
    async archiveConversation(id: string) {
      const archived = await api.archive(id)
      evictCached(id)
      this.conversations = this.conversations.filter(item => item.id !== id)
      this.archived = [archived, ...this.archived.filter(item => item.id !== id)]
      if (this.current?.id === id) {
        this.loadToken++
        this.current = null
        this.turns = []
        this.hasMoreBefore = false
        this.oldestOrdinal = null
        this.totalTurns = 0
        this.selectedTurnId = ''
      }
      return archived
    },
    async unarchiveConversation(id: string) {
      const restored = await api.unarchive(id)
      evictCached(id)
      this.archived = this.archived.filter(item => item.id !== id)
      await this.refreshList()
      return restored
    },
    prefetch(id: string) {
      if (!id || this.pendingTurn?.conversationId === id || readCached(id)) return
      const owner = ensureCacheOwner()
      if (!owner) return
      void fetchBundlePageDeduped(id, { limit: DEFAULT_BUNDLE_LIMIT })
        .then(res => {
          if (ensureCacheOwner() !== owner || !res.bundle) return
          writeCached(id, res.bundle.conversation, res.bundle.turns || [], {
            etag: res.etag || res.bundle.etag || '',
            hasMoreBefore: Boolean(res.bundle.has_more_before),
            oldestOrdinal: res.bundle.oldest_ordinal ?? null,
            totalTurns: res.bundle.total_turns ?? (res.bundle.turns || []).length,
          })
        })
        .catch(() => undefined)
    },
    async load(id: string, forceFresh = false, aroundTurnId?: string) {
      const token = ++this.loadToken
      const cached = forceFresh || aroundTurnId ? undefined : readCached(id)
      if (cached) {
        this.current = cached.detail
        this.turns = cached.turns
        this.hasMoreBefore = cached.hasMoreBefore
        this.oldestOrdinal = cached.oldestOrdinal
        this.totalTurns = cached.totalTurns
        if (!cached.turns.some(t => t.turn_id === this.selectedTurnId)) {
          this.selectedTurnId = cached.turns.at(-1)?.turn_id || ''
        }
        this.loading = false
        this.clearError()
      } else {
        if (id !== this.current?.id) {
          this.current = null
          this.turns = []
          this.hasMoreBefore = false
          this.oldestOrdinal = null
          this.totalTurns = 0
          this.selectedTurnId = ''
          this.loading = true
        }
        this.clearError()
      }
      try {
        const res = await fetchBundlePageDeduped(id, {
          limit: DEFAULT_BUNDLE_LIMIT,
          aroundTurnId,
          ifNoneMatch: !forceFresh && !aroundTurnId && cached?.etag ? cached.etag : undefined,
        })
        if (token !== this.loadToken) return
        if (res.notModified && cached) {
          return
        }
        const bundled = res.bundle
        if (!bundled) return
        const detail = bundled.conversation
        const turns = bundled.turns || []
        // A slower detail response must not replace a title already refreshed or edited.
        const known = [this.current, this.conversations.find(value => value.id === id)]
          .filter((value): value is Conversation => !!value && value.id === id)
          .sort((left, right) => right.metadata_revision - left.metadata_revision)[0]
        if (known && known.metadata_revision > detail.metadata_revision) {
          detail.title = known.title; detail.metadata_revision = known.metadata_revision
        }
        this.current = detail
        // Bundle carries the authoritative metadata revision, and the sidebar
        // may still be showing the older list while its refresh is in flight.
        this.conversations = this.conversations.map(item => item.id === id && detail.metadata_revision >= item.metadata_revision
          ? { ...item, title: detail.title, metadata_revision: detail.metadata_revision }
          : item)
        this.turns = turns
        this.hasMoreBefore = Boolean(bundled.has_more_before)
        this.oldestOrdinal = bundled.oldest_ordinal ?? null
        this.totalTurns = bundled.total_turns ?? turns.length
        writeCached(id, detail, turns, {
          etag: res.etag || bundled.etag || '',
          hasMoreBefore: this.hasMoreBefore,
          oldestOrdinal: this.oldestOrdinal,
          totalTurns: this.totalTurns,
        })
        if (aroundTurnId && turns.some(t => t.turn_id === aroundTurnId)) {
          this.selectedTurnId = aroundTurnId
        } else if (!turns.some(t => t.turn_id === this.selectedTurnId)) {
          this.selectedTurnId = turns.at(-1)?.turn_id || ''
        }
        if (this.disconnectedRequest?.id === id && turns.some(t => t.client_request_id === this.disconnectedRequest?.requestId)) this.disconnectedRequest = null
      } catch (error) {
        if (token === this.loadToken && !cached) this.report(error)
      } finally {
        if (token === this.loadToken) this.loading = false
      }
    },
    async loadOlder(): Promise<number> {
      const id = this.current?.id
      if (!id || !this.hasMoreBefore || this.loadingOlder || this.oldestOrdinal == null) return 0
      const token = this.loadToken
      this.loadingOlder = true
      try {
        const res = await fetchBundlePageDeduped(id, {
          limit: DEFAULT_BUNDLE_LIMIT,
          beforeOrdinal: this.oldestOrdinal,
        })
        if (token !== this.loadToken || this.current?.id !== id || !res.bundle) return 0
        const older = res.bundle.turns || []
        const existingIds = new Set(this.turns.map(t => t.turn_id))
        const freshOlder = older.filter(t => !existingIds.has(t.turn_id))
        if (freshOlder.length) {
          this.turns = [...freshOlder, ...this.turns]
        }
        this.hasMoreBefore = Boolean(res.bundle.has_more_before)
        this.oldestOrdinal = res.bundle.oldest_ordinal ?? this.oldestOrdinal
        this.totalTurns = res.bundle.total_turns ?? Math.max(this.totalTurns, this.turns.length)
        writeCached(id, this.current, this.turns, {
          hasMoreBefore: this.hasMoreBefore,
          oldestOrdinal: this.oldestOrdinal,
          totalTurns: this.totalTurns,
        })
        return freshOlder.length
      } catch (error) {
        if (token === this.loadToken) this.report(error)
        return 0
      } finally {
        if (token === this.loadToken) this.loadingOlder = false
      }
    },
    async jumpToTurn(turnId: string): Promise<boolean> {
      if (!turnId || !this.current?.id) return false
      if (this.turns.some(t => t.turn_id === turnId)) {
        this.selectedTurnId = turnId
        return true
      }
      await this.load(this.current.id, true, turnId)
      return this.turns.some(t => t.turn_id === turnId)
    },
    invalidateConversation(id: string) { evictCached(id) },
    async create(persist = true, projectId?: string) {
      if (this.creationBlocked) return
      // A local draft has no server identity. Avoid scanning other chats for empty drafts.
      if (!persist) {
        this.panel = 'chat'
        return null
      }
      if (!this.running && this.current && this.current.title === '新会话' && !this.current.revision &&
          !this.current.turns.length && !this.turns.length &&
          (useProjects().memberships[this.current.id] || '') === (projectId || '')) {
        this.panel = 'chat'
        return this.current.id
      }
      this.creating = true
      const token = ++this.loadToken
      let createdId: string | undefined
      try {
        const conversation = projectId
          ? await useProjects().startConversationDetail(projectId)
          : await api.create()
        createdId = conversation.id
        // Keep a confirmed creation even if refreshing the sidebar fails afterward.
        if (token === this.loadToken) {
          this.current = { ...conversation, turns: [] }
          this.turns = []
          this.hasMoreBefore = false
          this.oldestOrdinal = null
          this.totalTurns = 0
          this.selectedTurnId = ''
          this.panel = 'chat'
          this.clearError()
        }
        await this.refreshList()
        return createdId
      } catch (error) {
        if (token === this.loadToken) this.report(error)
        return createdId
      } finally { this.creating = false }
    },
    async send(
      message: string,
      expectedConversationId?: string,
      model?: string,
      attachments: ChatAttachment[] = [],
      toolMode?: ChatToolMode,
      skillId?: string | null,
      extra?: TurnExtraOptions,
    ) {
      if (!this.current || this.running || this.creating || this.loading || !message.trim()) return
      if (expectedConversationId && this.current.id !== expectedConversationId) return
      if (this.disconnectedRequest) { this.report(new ApiError('connection_lost', '上一条请求的状态尚未核对，请先恢复会话。')); return }
      this.pending = true; this.clearError()
      const id = this.current.id
      const request = {
        id,
        message: message.trim(),
        requestId: crypto.randomUUID(),
        revision: this.current.revision,
        model,
        attachments: attachments.map(item => ({ ...item, warnings: [...(item.warnings || [])] })),
        toolMode,
        skillId: skillId ?? null,
        extra,
      }
      this.pendingTurn = { requestId: request.requestId, conversationId: id, message: request.message, attachments: request.attachments, model: request.model, toolMode: request.toolMode, skillId: request.skillId, sentAt: new Date().toISOString(), streamedText: '', statusLabel: '正在处理，请稍候…', statusPhase: 'thinking' }
      let submitted = false
      const stream = streamEvents(this.pendingTurn)
      try {
        const turn = await api.submitStream(id, request.message, request.requestId, request.revision, request.model, request.attachments, request.toolMode, {
          onStatus: status => {
            if (!this.pendingTurn || this.pendingTurn.conversationId !== id) return
            if (status.label) this.pendingTurn.statusLabel = status.label
            if (status.phase) this.pendingTurn.statusPhase = status.phase
          },
          onDelta: stream.onDelta,
          onReset: stream.onReset,
        }, request.skillId, request.extra).finally(stream.flush)
        submitted = true
        this.finishStream(turn)
        this.archived = this.archived.filter(item => item.id !== id)
        if (this.current?.id === id) {
          const existingIdx = this.turns.findIndex(item => item.turn_id === turn.turn_id)
          const nextTurns = existingIdx >= 0
            ? this.turns.map((item, idx) => (idx === existingIdx ? turn : item))
            : [...this.turns, turn]
          const nextSummary = {
            turn_id: turn.turn_id,
            revision: turn.revision,
            message: turn.message,
            model: turn.model ?? null,
            execution_status: turn.execution_status,
            received_at: turn.received_at,
            completed_at: turn.completed_at ?? null,
            response_status: turn.response?.status ?? null,
          }
          const nextDetail: ConversationDetail = {
            ...this.current,
            revision: Math.max(this.current.revision, turn.revision),
            updated_at: turn.completed_at || turn.received_at,
            turns: existingIdx >= 0
              ? this.current.turns.map((item, idx) => (idx === existingIdx ? nextSummary : item))
              : [...this.current.turns, nextSummary],
          }
          this.current = nextDetail
          this.turns = nextTurns
          if (existingIdx < 0) this.totalTurns = Math.max(this.totalTurns + 1, nextTurns.length)
          writeCached(id, nextDetail, nextTurns, {
            etag: '',
            hasMoreBefore: this.hasMoreBefore,
            oldestOrdinal: this.oldestOrdinal,
            totalTurns: this.totalTurns,
          })
          this.selectedTurnId = turn.turn_id
          this.pendingTurn = null
        }
        void this.refreshList().catch(() => undefined)
      } catch (error) {
        const unconfirmed = !submitted && error instanceof ApiError && error.code === 'connection_lost'
        if (unconfirmed) this.disconnectedRequest = request
        if (this.current?.id === id) {
          if (error instanceof ApiError && error.turnId) this.selectedTurnId = error.turnId
          await this.load(id, true)
        }
        if (error instanceof ApiError && error.code === 'generation_stopped') return
        if (unconfirmed && !this.disconnectedRequest) return
        this.report(error)
        if (!submitted && !unconfirmed) return 'rejected'
      } finally { this.pending = false; this.pendingTurn = null }
    },
    async recover() {
      const id = this.disconnectedRequest?.id || this.current?.id
      this.clearError()
      if (id) await this.load(id, true)
      try { await this.refreshList() } catch (error) { this.report(error) }
    },
    async resendSameRequest() {
      const saved = this.disconnectedRequest
      if (!saved || this.pending) return
      this.pending = true
      this.pendingTurn = { requestId: saved.requestId, conversationId: saved.id, message: saved.message, attachments: saved.attachments || [], model: saved.model, toolMode: saved.toolMode, sentAt: new Date().toISOString(), streamedText: '', statusLabel: '正在处理，请稍候…', statusPhase: 'thinking' }
      const stream = streamEvents(this.pendingTurn)
      try {
        // Explicit user action reuses the original key and revision, never generates a duplicate.
        const turn = await api.submitStream(saved.id, saved.message, saved.requestId, saved.revision, saved.model, saved.attachments, saved.toolMode, {
          onStatus: status => {
            if (!this.pendingTurn || this.pendingTurn.conversationId !== saved.id) return
            if (status.label) this.pendingTurn.statusLabel = status.label
            if (status.phase) this.pendingTurn.statusPhase = status.phase
          },
          onDelta: stream.onDelta,
          onReset: stream.onReset,
        }, saved.skillId, saved.extra).finally(stream.flush)
        this.finishStream(turn)
        this.disconnectedRequest = null
        if (this.current?.id === saved.id) {
          this.selectedTurnId = turn.turn_id
          this.turns = [...this.turns.filter(item => item.turn_id !== turn.turn_id), turn]
          this.pendingTurn = null
          await this.load(saved.id, true)
        }
        void this.refreshList().catch(() => undefined)
      } catch (error) { this.report(error) } finally { this.pending = false; this.pendingTurn = null }
    },
    async rename(title: string) {
      if (!this.current) return
      try { await api.rename(this.current.id, title, this.current.metadata_revision); evictCached(this.current.id); await this.load(this.current.id, true); await this.refreshList() } catch (error) { this.report(error) }
    },
    async remove() {
      if (!this.current) return
      const targetId = this.current.id
      try {
        await api.delete(targetId)
        this.unreadReplies.delete(targetId)
        evictCached(targetId)
        this.current = null
        this.turns = []
        this.hasMoreBefore = false
        this.oldestOrdinal = null
        this.totalTurns = 0
        this.selectedTurnId = ''
        await this.refreshList()
      } catch (error) { this.report(error) }
    },
  },
})
