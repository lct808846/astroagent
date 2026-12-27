import { systemActionLabel } from '../utils/systemActionLabels'
import { bindBrowserRun, handleBrowserAction, releaseBrowserRun } from './browserActions'
import { defineStore } from 'pinia'
import { runsApi } from '../api/runs'
import { identityUser } from '../identity-state'
import { notifyReply } from './workspacePreferences'
import type {
  AgentApprovalRecord,
  AgentEvent,
  AgentPlanSnapshot,
  AgentRunArtifact,
  AgentRunCreateRequest,
  AgentRunSnapshot,
  AgentRunState,
  AgentRunSummary,
  AgentStep,
  ChatAttachment,
  DiffStats,
  LegacyTurnTimeline,
} from '../types'

const TERMINAL_STATES = new Set<AgentRunState>(['succeeded', 'partial', 'failed', 'cancelled'])
const ACTIVE_STATES = new Set<AgentRunState>([
  'queued',
  'planning',
  'running',
  'verifying',
  'waiting_input',
  'waiting_approval',
  'waiting_job',
  'pausing',
  'cancelling',
])

export type ConversationActivityKind = '' | 'running' | 'waiting_approval' | 'waiting_input' | 'failed' | 'unread'

export type TimelineBlock = {
  key: string
  seq: number
} & (
  | { kind: 'user'; text: string; timestamp: string }
  | { kind: 'note' | 'reply'; text: string }
  | { kind: 'steps'; stepIds: string[] }
  | { kind: 'plan' }
)

export interface LiveRunState {
  snapshot: AgentRunSnapshot
  lastSeq: number
  draftAnswer: string
  statusLabel: string
  connected: boolean
  reconnecting: boolean
  stopping: boolean
  settling: boolean
  attachments?: ChatAttachment[]
}

let activeOwner = ''
const controllers = new Map<string, AbortController>()
const reconnectTimers = new Map<string, number>()
const pendingDeltaTimers = new Map<string, number>()
const pendingDeltaBuffers = new Map<string, string>()

function cursorStorageKey(runId: string): string {
  const owner = identityUser.value?.id || 'anon'
  return `astroagent.run.cursor.${owner}.${runId}`
}

function saveCursor(runId: string, seq: number): void {
  try {
    sessionStorage.setItem(cursorStorageKey(runId), String(seq))
  } catch { /* Storage unavailable */ }
}

function stopRunStream(runId: string): void {
  const ctrl = controllers.get(runId)
  if (ctrl) {
    ctrl.abort()
    controllers.delete(runId)
  }
  const timer = reconnectTimers.get(runId)
  if (timer !== undefined) {
    window.clearTimeout(timer)
    reconnectTimers.delete(runId)
  }
  clearQueuedText(runId)
}

function clearQueuedText(runId: string) {
  const raf = pendingDeltaTimers.get(runId)
  if (raf !== undefined) {
    cancelAnimationFrame(raf)
    pendingDeltaTimers.delete(runId)
  }
  pendingDeltaBuffers.delete(runId)
}

function stopAllStreams(): void {
  for (const runId of [...controllers.keys()]) stopRunStream(runId)
  for (const runId of [...reconnectTimers.keys()]) stopRunStream(runId)
  for (const id of pendingDeltaTimers.keys()) clearQueuedText(id)
}

export function isTerminalRunState(state: AgentRunState | string | undefined): boolean {
  return Boolean(state && TERMINAL_STATES.has(state as AgentRunState))
}

export function isActiveRunState(state: AgentRunState | string | undefined): boolean {
  return Boolean(state && ACTIVE_STATES.has(state as AgentRunState))
}

export function buildTimelineBlocks(snapshot: AgentRunSnapshot): TimelineBlock[] {
  const blocks: TimelineBlock[] = []
  const seenSteps = new Set<string>()
  const hiddenStepIds = new Set<string>(
    (snapshot.steps || []).filter(s => s.action === 'update_plan').map(s => s.id),
  )
  const hasPlanSteps = Boolean(snapshot.plan?.steps?.length)
  let planInserted = false

  const pushStep = (stepId: string, seq: number) => {
    if (hiddenStepIds.has(stepId) || seenSteps.has(stepId)) return
    seenSteps.add(stepId)
    const last = blocks[blocks.length - 1]
    if (last && last.kind === 'steps' && last.stepIds) {
      last.stepIds.push(stepId)
    } else {
      blocks.push({ key: `steps-${seq}-${stepId}`, kind: 'steps', seq, stepIds: [stepId] })
    }
  }

  for (const ev of snapshot.events) {
    if (ev.type === 'message.note') {
      if (ev.payload?.action === 'supplement' || ev.payload?.action === 'revise') {
        const message = typeof ev.payload.message === 'string' ? ev.payload.message.trim() : ''
        const original = message || ev.summary.replace(/^已收到补充指令[：:]\s*/, '').trim()
        // Earlier event payloads kept only the first 400 characters. Each revision
        // appends one full constraint, after any inherited from a previous run.
        const version = ev.payload.constraint_version
        const full = typeof version === 'number' && version <= snapshot.constraint_version
          ? snapshot.constraints?.at(version - snapshot.constraint_version - 1)
          : undefined
        if (original) {
          blocks.push({
            key: `user-${ev.seq}`, kind: 'user', seq: ev.seq, timestamp: ev.created_at,
            text: full?.startsWith(original) ? full : original,
          })
        }
        continue
      }
      const text = typeof ev.payload?.text === 'string' ? ev.payload.text.trim() : ev.summary.trim()
      if (text) {
        const kind = ev.payload?.kind === 'supplement_reply' ? 'reply' : 'note'
        blocks.push({ key: `note-${ev.seq}`, kind, seq: ev.seq, text })
      }
    } else if (ev.type === 'plan.updated') {
      if (!planInserted && hasPlanSteps) {
        planInserted = true
        blocks.push({ key: 'plan', kind: 'plan', seq: ev.seq })
      }
    } else if (
      ev.step_id &&
      (ev.type === 'step.started' || ev.type === 'step.completed' || ev.type === 'step.failed')
    ) {
      if (ev.payload?.action === 'update_plan') {
        hiddenStepIds.add(ev.step_id)
        continue
      }
      pushStep(ev.step_id, ev.seq)
    }
  }

  // Fallback if snapshot has a plan whose initial plan.updated event wasn't in snapshot.events.
  if (!planInserted && hasPlanSteps) {
    if (snapshot.mode === 'plan') {
      blocks.unshift({ key: 'plan', kind: 'plan', seq: 0 })
    } else {
      blocks.push({ key: 'plan', kind: 'plan', seq: 99999 })
    }
  }

  // Ensure any step present in snapshot.steps appears even if events were truncated.
  for (const step of snapshot.steps || []) {
    if (step.action === 'update_plan') continue
    pushStep(step.id, step.ordinal + 100000)
  }
  return blocks
}

export const useAgentRuns = defineStore('agentRuns', {
  state: () => ({
    runsById: {} as Record<string, LiveRunState>,
    runIdsByConversation: {} as Record<string, string[]>,
    legacyByConversation: {} as Record<string, Record<string, LegacyTurnTimeline>>,
    summaries: [] as AgentRunSummary[],
    loadingConversation: {} as Record<string, boolean>,
    error: '' as string,
  }),

  getters: {
    runsForConversation: (state) => (conversationId: string): LiveRunState[] => {
      const ids = state.runIdsByConversation[conversationId] || []
      return ids.map(id => state.runsById[id]).filter((item): item is LiveRunState => Boolean(item))
    },

    activeRunForConversation: (state) => (conversationId: string): LiveRunState | null => {
      const ids = state.runIdsByConversation[conversationId] || []
      for (let i = ids.length - 1; i >= 0; i -= 1) {
        const item = state.runsById[ids[i]!]
        if (item && isActiveRunState(item.snapshot.state)) return item
      }
      return null
    },

    runForTurn: (state) => (conversationId: string, turnId: string, clientRequestId?: string): LiveRunState | null => {
      const ids = state.runIdsByConversation[conversationId] || []
      for (const id of ids) {
        const item = state.runsById[id]
        if (item && item.snapshot.turn_id === turnId) return item
      }
      if (clientRequestId) {
        for (const id of ids) {
          const item = state.runsById[id]
          if (item && !item.snapshot.turn_id && item.snapshot.client_request_id === clientRequestId) {
            return item
          }
        }
      }
      return null
    },

    legacyForTurn: (state) => (conversationId: string, turnId: string): LegacyTurnTimeline | null => {
      return state.legacyByConversation[conversationId]?.[turnId] || null
    },

    conversationActivity: (state) => (conversationId: string): ConversationActivityKind => {
      const localRuns = (state.runIdsByConversation[conversationId] || [])
        .map(id => state.runsById[id]?.snapshot)
        .filter((item): item is AgentRunSnapshot => Boolean(item))
      const candidates: Array<{ state: AgentRunState; unread: boolean; pending_approvals?: number }> = localRuns.length
        ? localRuns
        : state.summaries.filter(s => s.conversation_id === conversationId)

      if (candidates.some(r => r.state === 'waiting_approval' || (r.pending_approvals || 0) > 0)) return 'waiting_approval'
      if (candidates.some(r => r.state === 'waiting_input')) return 'waiting_input'
      if (candidates.some(r => isActiveRunState(r.state))) return 'running'
      if (candidates.some(r => r.unread && r.state === 'failed')) return 'failed'
      if (candidates.some(r => r.unread && (r.state === 'succeeded' || r.state === 'partial'))) return 'unread'
      return ''
    },
  },

  actions: {
    ensureOwner(): void {
      const owner = identityUser.value?.id || ''
      if (owner !== activeOwner) {
        stopAllStreams()
        this.runsById = {}
        this.runIdsByConversation = {}
        this.legacyByConversation = {}
        this.summaries = []
        this.loadingConversation = {}
        this.error = ''
        activeOwner = owner
      }
    },

    reset(): void {
      stopAllStreams()
      this.runsById = {}
      this.runIdsByConversation = {}
      this.legacyByConversation = {}
      this.summaries = []
      this.loadingConversation = {}
      this.error = ''
      activeOwner = ''
    },

    async refreshSummaries(): Promise<void> {
      this.ensureOwner()
      if (!identityUser.value) return
      try {
        const owner = activeOwner
        const summaries = await runsApi.list({ limit: 80 })
        if (owner !== activeOwner || identityUser.value?.id !== owner) return
        this.summaries = summaries.map(item => {
          const current = this.summaries.find(s => s.id === item.id)
          return current && current.last_seq > item.last_seq ? current : item
        })
      } catch {
        // Non-fatal background sync for sidebar badges.
      }
    },

    upsertSnapshot(snapshot: AgentRunSnapshot): LiveRunState {
      this.ensureOwner()
      const existing = this.runsById[snapshot.id]
      const incomingSeq = Math.max(snapshot.last_seq || 0, snapshot.events.at(-1)?.seq || 0)
      // Timeline hydration or the previous completion fetch may have started
      // before a resume. Never replace the newer run with an older snapshot.
      if (existing && incomingSeq < existing.lastSeq) return existing
      // Rebuild draft answer from delta events after last reset if still running.
      let draftAnswer = snapshot.answer_text || ''
      if (!draftAnswer && isActiveRunState(snapshot.state)) {
        let buf = ''
        for (const ev of snapshot.events) {
          if (ev.type === 'message.reset' || (ev.type === 'run.state' && ev.payload?.resumed)) buf = ''
          else if (ev.type === 'message.delta' && typeof ev.payload?.text === 'string') buf += ev.payload.text
        }
        draftAnswer = buf
      }

      const lastSeq = Math.max(
        snapshot.last_seq || 0,
        existing?.lastSeq || 0,
        snapshot.events.length ? snapshot.events[snapshot.events.length - 1]!.seq : 0,
      )
      saveCursor(snapshot.id, lastSeq)

      // Restore the most recent actual progress when reopening/reconnecting to
      // a running task; the live status is not merely a client-side spinner.
      const lastProgress = [...snapshot.events].reverse().find(ev =>
        ev.type === 'step.progress' || ev.type === 'step.started' || ev.type === 'run.state',
      )
      const snapshotStatus = lastProgress?.type === 'step.started'
        ? [lastProgress.payload?.title || lastProgress.summary, lastProgress.payload?.target].filter(Boolean).join(' · ')
        : String(lastProgress?.payload?.label || lastProgress?.summary || '')

      const draftReset = snapshot.events.some(ev =>
        ev.seq > (existing?.lastSeq || 0)
        && (ev.type === 'message.reset' || (ev.type === 'run.state' && ev.payload?.resumed)),
      ) || (existing && !isActiveRunState(existing.snapshot.state) && isActiveRunState(snapshot.state))
      // The authoritative replay already contains these deltas. A queued frame
      // must not append them a second time to the replacement snapshot.
      if (draftAnswer || draftReset || isTerminalRunState(snapshot.state)) clearQueuedText(snapshot.id)
      const next: LiveRunState = {
        snapshot,
        lastSeq,
        draftAnswer: draftAnswer || (draftReset ? '' : existing?.draftAnswer || ''),
        statusLabel: isActiveRunState(snapshot.state)
          ? (lastSeq > (existing?.lastSeq || 0) ? snapshotStatus : existing?.statusLabel || snapshotStatus)
          : '',
        connected: existing?.connected ?? false,
        reconnecting: existing?.reconnecting ?? false,
        stopping: snapshot.state === 'cancelling' || Boolean(existing?.stopping),
        settling: Boolean(existing?.settling) && isTerminalRunState(snapshot.state),
        attachments: existing?.attachments,
      }
      this.runsById[snapshot.id] = next

      const list = this.runIdsByConversation[snapshot.conversation_id] || []
      if (!list.includes(snapshot.id)) {
        this.runIdsByConversation[snapshot.conversation_id] = [...list, snapshot.id]
      }
      this.syncSummaryFromSnapshot(snapshot)
      if (isTerminalRunState(snapshot.state)) releaseBrowserRun(snapshot)
      for (const ev of snapshot.events) {
        if (ev.type === 'browser.request') void handleBrowserAction(snapshot, ev)
      }
      return next
    },

    syncSummaryFromSnapshot(snapshot: AgentRunSnapshot): void {
      const summary: AgentRunSummary = {
        id: snapshot.id,
        conversation_id: snapshot.conversation_id,
        project_id: snapshot.project_id,
        turn_id: snapshot.turn_id,
        parent_run_id: snapshot.parent_run_id,
        client_request_id: snapshot.client_request_id,
        mode: snapshot.mode,
        state: snapshot.state,
        goal: snapshot.goal,
        constraint_version: snapshot.constraint_version,
        plan_version: snapshot.plan_version,
        last_seq: snapshot.last_seq,
        unread: snapshot.unread,
        step_count: snapshot.steps.length,
        completed_step_count: snapshot.steps.filter(s => s.status === 'completed').length,
        pending_approvals: snapshot.approvals.filter(a => a.status === 'pending').length,
        error_code: snapshot.error_code,
        error_message: snapshot.error_message,
        created_at: snapshot.created_at,
        updated_at: snapshot.updated_at,
        started_at: snapshot.started_at,
        finished_at: snapshot.finished_at,
      }
      const idx = this.summaries.findIndex(item => item.id === snapshot.id)
      if (idx >= 0) this.summaries[idx] = summary
      else this.summaries = [summary, ...this.summaries]
    },

    async hydrateConversation(
      conversationId: string,
      onRunFinished?: (snapshot: AgentRunSnapshot) => void,
    ): Promise<void> {
      this.ensureOwner()
      if (!conversationId || this.loadingConversation[conversationId]) return
      const owner = activeOwner
      this.loadingConversation[conversationId] = true
      try {
        const data = await runsApi.timeline(conversationId)
        if (owner !== activeOwner || data.conversation_id !== conversationId) return
        const ids: string[] = []
        for (const run of data.runs) {
          this.upsertSnapshot(run)
          ids.push(run.id)
        }
        // Preserve any optimistic/active local run not yet returned.
        const prev = this.runIdsByConversation[conversationId] || []
        for (const id of prev) {
          if (!ids.includes(id) && this.runsById[id]) ids.push(id)
        }
        this.runIdsByConversation[conversationId] = ids

        const legacyMap: Record<string, LegacyTurnTimeline> = {}
        for (const item of data.legacy_turns) {
          legacyMap[item.turn_id] = item
        }
        this.legacyByConversation[conversationId] = legacyMap

        for (const run of data.runs) {
          if (isActiveRunState(this.runsById[run.id]?.snapshot.state)) {
            this.subscribeRun(run.id, onRunFinished)
          }
        }
      } catch {
        // Leave existing UI functional if timeline fetch fails transiently.
      } finally {
        if (owner === activeOwner) this.loadingConversation[conversationId] = false
      }
    },

    async startRun(
      conversationId: string,
      body: AgentRunCreateRequest,
      onRunFinished?: (snapshot: AgentRunSnapshot) => void,
    ): Promise<AgentRunSnapshot> {
      this.ensureOwner()
      this.error = ''
      const owner = identityUser.value?.id
      const snapshot = await runsApi.create(conversationId, body)
      if (owner && owner === identityUser.value?.id && snapshot.client_request_id === body.client_request_id) bindBrowserRun(snapshot)
      const live = this.upsertSnapshot(snapshot)
      if (body.attachments?.length) live.attachments = body.attachments
      if (!isTerminalRunState(snapshot.state)) {
        this.subscribeRun(snapshot.id, onRunFinished)
      } else {
        onRunFinished?.(snapshot)
      }
      return snapshot
    },

    async cancelRun(runId: string): Promise<void> {
      const live = this.runsById[runId]
      if (!live || isTerminalRunState(live.snapshot.state)) return
      live.stopping = true
      try {
        await runsApi.control(runId, {
          control_request_id: crypto.randomUUID(),
          action: 'cancel',
        })
      } catch (err) {
        live.stopping = false
        this.error = err instanceof Error ? err.message : '无法停止当前任务。'
      }
    },

    markSettled(runId: string): void {
      const target = this.runsById[runId]
      if (target) target.settling = false
    },

    setRunAttachments(runId: string, attachments?: ChatAttachment[]): void {
      const target = this.runsById[runId]
      if (target && attachments?.length) target.attachments = attachments
    },

    async resumeRun(runId: string, onRunFinished?: (snapshot: AgentRunSnapshot) => void): Promise<boolean> {
      this.error = ''
      try {
        await runsApi.control(runId, {
          control_request_id: crypto.randomUUID(),
          action: 'resume',
        })
        stopRunStream(runId)
        const snap = await runsApi.get(runId)
        const live = this.upsertSnapshot(snap)
        live.stopping = false
        if (isTerminalRunState(live.snapshot.state)) {
          // A short resume can already be finished when GET returns. Refresh
          // the conversation just as on the SSE completion path.
          live.settling = true
          onRunFinished?.(live.snapshot)
        } else {
          live.settling = false
          this.subscribeRun(runId, onRunFinished)
        }
        return true
      } catch (err) {
        this.error = err instanceof Error ? err.message : '无法继续任务执行。'
        return false
      }
    },

    async approvePlan(runId: string, onRunFinished?: (snapshot: AgentRunSnapshot) => void): Promise<void> {
      try {
        await runsApi.control(runId, {
          control_request_id: crypto.randomUUID(),
          action: 'approve_plan',
        })
        const snap = await runsApi.get(runId)
        this.upsertSnapshot(snap)
        if (!isTerminalRunState(snap.state)) this.subscribeRun(runId, onRunFinished)
      } catch (err) {
        this.error = err instanceof Error ? err.message : '无法批准计划并启动执行。'
      }
    },

    async supplementRun(runId: string, message: string): Promise<boolean> {
      const clean = message.trim()
      if (!clean) return false
      const live = this.runsById[runId]
      try {
        await runsApi.control(runId, {
          control_request_id: crypto.randomUUID(),
          action: 'revise',
          message: clean,
          expected_version: live?.snapshot.constraint_version,
        })
        const fresh = await runsApi.get(runId)
        this.upsertSnapshot(fresh)
        return true
      } catch (err) {
        this.error = err instanceof Error ? err.message : '无法提交补充指令。'
        return false
      }
    },

    async decideApproval(
      runId: string,
      approvalId: string,
      decision: 'approve' | 'reject',
      reason?: string,
    ): Promise<boolean> {
      try {
        const res = await runsApi.decideApproval(runId, approvalId, { decision, reason })
        const live = this.runsById[runId]
        if (live) {
          const idx = live.snapshot.approvals.findIndex(a => a.id === approvalId)
          if (idx >= 0) live.snapshot.approvals[idx] = res.approval
          live.snapshot.state = res.run_state
          this.syncSummaryFromSnapshot(live.snapshot)
        }
        return true
      } catch (err) {
        this.error = err instanceof Error ? err.message : '审批提交失败。'
        return false
      }
    },

    async markConversationRead(conversationId: string): Promise<void> {
      const ids = this.runIdsByConversation[conversationId] || []
      const unreadIds = new Set<string>()
      for (const id of ids) {
        const live = this.runsById[id]
        if (live && live.snapshot.unread && isTerminalRunState(live.snapshot.state)) {
          unreadIds.add(id)
          live.snapshot.unread = false
          this.syncSummaryFromSnapshot(live.snapshot)
        }
      }
      for (const summary of this.summaries) {
        if (summary.conversation_id === conversationId && summary.unread && isTerminalRunState(summary.state)) {
          unreadIds.add(summary.id)
          summary.unread = false
        }
      }
      for (const id of unreadIds) {
        void runsApi.control(id, {
          control_request_id: crypto.randomUUID(),
          action: 'mark_read',
        }).catch(() => {})
      }
    },

    applyEvent(runId: string, ev: AgentEvent, onRunFinished?: (snapshot: AgentRunSnapshot) => void): void {
      const live = this.runsById[runId]
      if (!live || (ev.run_id && ev.run_id !== runId) || ev.seq <= live.lastSeq) return
      if (ev.type === 'browser.request') void handleBrowserAction(live.snapshot, ev)
      live.lastSeq = Math.max(live.lastSeq, ev.seq)
      live.snapshot.last_seq = live.lastSeq
      live.snapshot.updated_at = ev.created_at
      saveCursor(runId, live.lastSeq)

      if (ev.type !== 'message.delta') {
        live.snapshot.events.push(ev)
      }

      if (ev.type === 'message.delta') {
        const chunk = typeof ev.payload?.text === 'string' ? ev.payload.text : ''
        if (chunk) {
          const prev = pendingDeltaBuffers.get(runId) || ''
          pendingDeltaBuffers.set(runId, prev + chunk)
          if (!pendingDeltaTimers.has(runId)) {
            const flush = () => {
              pendingDeltaTimers.delete(runId)
              const text = pendingDeltaBuffers.get(runId) || ''
              pendingDeltaBuffers.delete(runId)
              const target = this.runsById[runId]
              if (target && text) target.draftAnswer += text
            }
            if (typeof requestAnimationFrame === 'function') {
              pendingDeltaTimers.set(runId, requestAnimationFrame(flush))
            } else {
              flush()
            }
          }
        }
        return
      }

      if (ev.type === 'message.note') {
        // Public commentary and steering notes have their own timeline entries.
        // Only legacy unmarked preambles replace the answer draft.
        if (ev.payload?.action === 'supplement' || ev.payload?.action === 'revise'
          || ev.payload?.kind === 'supplement_reply' || ev.payload?.kind === 'commentary') return
        const raf = pendingDeltaTimers.get(runId)
        if (raf !== undefined) {
          cancelAnimationFrame(raf)
          pendingDeltaTimers.delete(runId)
        }
        pendingDeltaBuffers.delete(runId)
        live.draftAnswer = ''
        return
      }

      if (ev.type === 'message.reset') {
        // Flush and clear ONLY the live answer draft; never erase completed timeline events!
        const raf = pendingDeltaTimers.get(runId)
        if (raf !== undefined) {
          cancelAnimationFrame(raf)
          pendingDeltaTimers.delete(runId)
        }
        pendingDeltaBuffers.delete(runId)
        live.draftAnswer = ''
        return
      }

      if (ev.type === 'step.progress') {
        live.statusLabel = systemActionLabel(String(ev.payload?.tool || '')) || String(ev.payload?.label || ev.summary || '')
        return
      }

      if (ev.type === 'plan.updated') {
        const p = ev.payload || {}
        if (p.plan && typeof p.plan === 'object') {
          const plan = p.plan as AgentPlanSnapshot
          if (plan.version < live.snapshot.plan_version) return
          if (p.revision_diff && typeof p.revision_diff === 'object') {
            live.snapshot.plan_revisions = [
              ...(live.snapshot.plan_revisions || []), p.revision_diff as Record<string, unknown>,
            ].slice(-20)
          }
          live.snapshot.plan = plan
          live.snapshot.plan_version = plan.version
          live.snapshot.constraints = [...(plan.constraints || [])]
        }
        if (Array.isArray(p.stale_step_ids)) {
          const staleSet = new Set(p.stale_step_ids.map(String))
          for (const step of live.snapshot.steps ?? []) {
            if (staleSet.has(step.id)) step.status = 'stale'
          }
        }
        if (typeof p.state === 'string') {
          live.snapshot.state = p.state as AgentRunState
        }
        this.syncSummaryFromSnapshot(live.snapshot)
        return
      }

      if (ev.type === 'approval.requested' && ev.payload?.approval) {
        const app = ev.payload.approval as AgentApprovalRecord
        const idx = live.snapshot.approvals.findIndex(a => a.id === app.id)
        if (idx >= 0) live.snapshot.approvals[idx] = app
        else live.snapshot.approvals.push(app)
        live.snapshot.state = 'waiting_approval'
        if (ev.step_id) {
          const step = live.snapshot.steps.find(s => s.id === ev.step_id)
          if (step) step.status = 'waiting_approval'
        }
        this.syncSummaryFromSnapshot(live.snapshot)
        return
      }

      if (ev.type === 'approval.resolved') {
        const p = ev.payload || {}
        const appId = String(p.approval_id || '')
        const target = live.snapshot.approvals.find(a => a.id === appId)
        if (target && typeof p.status === 'string') {
          target.status = p.status as AgentApprovalRecord['status']
          target.decided_at = ev.created_at
        }
        if (typeof p.state === 'string') {
          live.snapshot.state = p.state as AgentRunState
        }
        this.syncSummaryFromSnapshot(live.snapshot)
        return
      }

      if (ev.type === 'run.state') {
        const nextState = ev.payload?.state as AgentRunState | undefined
        if (nextState) live.snapshot.state = nextState
        if (ev.payload?.resumed) {
          const raf = pendingDeltaTimers.get(runId)
          if (raf !== undefined) cancelAnimationFrame(raf)
          pendingDeltaTimers.delete(runId)
          pendingDeltaBuffers.delete(runId)
          live.draftAnswer = ''
          live.snapshot.answer_text = ''
          live.snapshot.turn_id = null
          live.snapshot.finished_at = null
          live.snapshot.error_code = null
          live.snapshot.error_message = null
          live.settling = false
          live.stopping = false
        }
        if (ev.payload?.plan_approved) live.snapshot.mode = 'agent'
        if (ev.summary) live.statusLabel = ev.summary
        this.syncSummaryFromSnapshot(live.snapshot)
        return
      }

      if (ev.type === 'step.started' && ev.step_id) {
        const p = ev.payload || {}
        const stepId = ev.step_id
        const existingStep = live.snapshot.steps.find(s => s.id === stepId)
        const target = String(p.target || '')
        const title = systemActionLabel(String(p.action || '')) || String(p.title || ev.summary || p.action || '执行步骤')
        live.statusLabel = `${title}${target ? ' · ' + target : ''}`
        if (existingStep) {
          existingStep.status = 'running'
          existingStep.error_message = existingStep.error_code = null
          existingStep.result_count = existingStep.result_summary = null
          existingStep.current_attempt = Number(p.attempt || ev.attempt || 1)
          existingStep.title = title
          existingStep.target = target
        } else {
          const step: AgentStep = {
            id: stepId,
            ordinal: Number(p.ordinal ?? live.snapshot.steps.length),
            plan_version: live.snapshot.plan_version,
            kind: (p.kind as AgentStep['kind']) || 'tool',
            action: String(p.action || 'tool'),
            title,
            target,
            status: 'running',
            current_attempt: Number(p.attempt || ev.attempt || 1),
            depends_on: [],
            artifact_ids: [],
            started_at: ev.created_at,
            ended_at: null,
            duration_ms: null,
            error_code: null,
            error_message: null,
            expected_output: null,
            result_count: null,
            result_ref: null,
            result_summary: null,
            diff_stats: null,
            trace_span_id: null,
            truncated: null,
            attempts: [{
              id: `${stepId}-${ev.attempt || 1}`,
              step_id: stepId,
              attempt: Number(p.attempt || ev.attempt || 1),
              status: 'running',
              tool_name: String(p.action || 'tool'),
              tool_version: '',
              arguments_summary: (p.arguments_summary as Record<string, unknown>) || {},
              query_text: typeof p.query_text === 'string' ? p.query_text : null,
              sources: [],
              started_at: ev.created_at,
            }],
          }
          live.snapshot.steps.push(step)
        }
        this.syncSummaryFromSnapshot(live.snapshot)
        return
      }

      if ((ev.type === 'step.completed' || ev.type === 'step.failed') && ev.step_id) {
        const p = ev.payload || {}
        const step = live.snapshot.steps.find(s => s.id === ev.step_id)
        const isFailed = ev.type === 'step.failed'
        if (step) {
          step.status = isFailed ? 'failed' : 'completed'
          step.duration_ms = typeof p.duration_ms === 'number' ? p.duration_ms : step.duration_ms
          step.result_summary = typeof p.result_summary === 'string' ? p.result_summary : step.result_summary
          step.result_count = isFailed ? null : typeof p.result_count === 'number' ? p.result_count : step.result_count
          step.truncated = typeof p.truncated === 'boolean' ? p.truncated : step.truncated
          step.diff_stats = (p.diff_stats as DiffStats | null) ?? step.diff_stats
          step.trace_span_id = typeof p.trace_span_id === 'string' ? p.trace_span_id : step.trace_span_id
          step.result_ref = (p.result_ref as Record<string, string> | null) ?? step.result_ref
          step.error_code = typeof p.error_code === 'string' ? p.error_code : step.error_code
          step.error_message = typeof p.error_message === 'string' ? p.error_message : step.error_message
          step.ended_at = ev.created_at
          if (Array.isArray(p.artifact_ids)) {
            step.artifact_ids = p.artifact_ids.map(String)
          }
          const att = step.attempts[step.attempts.length - 1]
          if (att) {
            att.status = isFailed ? 'failed' : 'completed'
            att.duration_ms = step.duration_ms
            att.result_summary = step.result_summary
            if (Array.isArray(p.sources) && p.sources.length) {
              att.sources = p.sources as Array<Record<string, string>>
            }
            att.error_code = step.error_code
            att.error_message = step.error_message
            att.ended_at = ev.created_at
          }
        }
        this.syncSummaryFromSnapshot(live.snapshot)
        return
      }

      if ((ev.type === 'artifact.created' || ev.type === 'artifact.changed') && ev.payload?.artifact) {
        const art = ev.payload.artifact as Record<string, unknown>
        const artId = String(art.id || '')
        if (artId && !live.snapshot.artifacts.some(a => a.id === artId)) {
          const item: AgentRunArtifact = {
            id: artId,
            run_id: runId,
            step_id: ev.step_id || null,
            attempt: ev.attempt || null,
            kind: (art.kind as AgentRunArtifact['kind']) || 'file',
            path: String(art.path || ''),
            title: String(art.title || ev.summary || '产物'),
            version: Number(art.version || 1),
            sha256: String(art.sha256 || ''),
            size_bytes: Number(art.size_bytes || 0),
            mime_type: String(art.mime_type || 'text/plain'),
            added_lines: Number(art.added_lines || 0),
            removed_lines: Number(art.removed_lines || 0),
            preview_url: typeof art.preview_url === 'string' ? art.preview_url : null,
            source_ref: (art.source_ref as Record<string, string> | null) ?? null,
            binary: Boolean(art.binary),
            created_at: ev.created_at,
          }
          live.snapshot.artifacts.push(item)
        }
        return
      }

      if (ev.type === 'run.finished') {
        const pendingText = pendingDeltaBuffers.get(runId) || ''
        if (pendingText) {
          live.draftAnswer += pendingText
          pendingDeltaBuffers.delete(runId)
        }
        const p = ev.payload || {}
        const finalState = (p.state as AgentRunState) || 'succeeded'
        live.snapshot.state = finalState
        // Stop active indicators immediately, even if fetching the final snapshot fails.
        if (finalState === 'failed' || finalState === 'cancelled') {
          for (const step of live.snapshot.steps ?? []) {
            if (step.status === 'running') step.status = finalState
            for (const attempt of step.attempts ?? []) {
              if (attempt.status === 'running') attempt.status = finalState
            }
          }
          for (const item of live.snapshot.plan?.steps ?? []) {
            if (item.status === 'running') item.status = finalState
          }
        }
        if (typeof p.turn_id === 'string') live.snapshot.turn_id = p.turn_id
        if (typeof p.answer_text === 'string' && p.answer_text) {
          live.snapshot.answer_text = p.answer_text
          live.draftAnswer = p.answer_text
        }
        if (typeof p.error_code === 'string') live.snapshot.error_code = p.error_code
        if (typeof p.error_message === 'string') live.snapshot.error_message = p.error_message
        live.snapshot.finished_at = ev.created_at
        releaseBrowserRun(live.snapshot)
        live.snapshot.unread = finalState !== 'cancelled'
        live.connected = false
        live.reconnecting = false
        live.stopping = false
        live.settling = true
        live.statusLabel = ''
        stopRunStream(runId)
        this.syncSummaryFromSnapshot(live.snapshot)
        if (finalState === 'succeeded' || finalState === 'partial') notifyReply()
        // Fetch authoritative snapshot (includes full attempts, diffs, usage & trace_id).
        void runsApi.get(runId).then(full => {
          const accepted = this.upsertSnapshot(full)
          if (isTerminalRunState(accepted.snapshot.state)) onRunFinished?.(accepted.snapshot)
        }).catch(() => {
          const current = this.runsById[runId]
          if (current && isTerminalRunState(current.snapshot.state)) onRunFinished?.(current.snapshot)
        })
      }
    },

    subscribeRun(runId: string, onRunFinished?: (snapshot: AgentRunSnapshot) => void, attempt = 0): void {
      this.ensureOwner()
      if (controllers.has(runId)) return
      const live = this.runsById[runId]
      if (!live || isTerminalRunState(live.snapshot.state)) return

      const ctrl = new AbortController()
      controllers.set(runId, ctrl)
      live.connected = true
      live.reconnecting = attempt > 0

      void runsApi.subscribeEvents(
        runId,
        live.lastSeq,
        {
          onEvent: (ev) => {
            if (controllers.get(runId) === ctrl) this.applyEvent(runId, ev, onRunFinished)
          },
          onSync: (info) => {
            const target = this.runsById[runId]
            if (controllers.get(runId) !== ctrl || !target || info.last_seq < target.lastSeq) return
            target.lastSeq = Math.max(target.lastSeq, info.last_seq)
            if (info.terminal) {
              stopRunStream(runId)
              void runsApi.get(runId).then(full => {
                const accepted = this.upsertSnapshot(full)
                if (isTerminalRunState(accepted.snapshot.state)) onRunFinished?.(accepted.snapshot)
              }).catch(() => {})
            }
          },
          onResyncRequired: () => {
            if (controllers.get(runId) !== ctrl) return
            stopRunStream(runId)
            void runsApi.get(runId).then(full => {
              const accepted = this.upsertSnapshot(full)
              if (!isTerminalRunState(accepted.snapshot.state)) {
                this.subscribeRun(runId, onRunFinished, 0)
              } else {
                onRunFinished?.(accepted.snapshot)
              }
            }).catch(() => {})
          },
        },
        ctrl.signal,
      ).catch(() => {
        if (ctrl.signal.aborted) return
        controllers.delete(runId)
        const target = this.runsById[runId]
        if (!target || isTerminalRunState(target.snapshot.state)) return
        target.connected = false
        target.reconnecting = true
        const delay = Math.min(8000, 900 * Math.pow(1.7, attempt))
        const timer = window.setTimeout(() => {
          reconnectTimers.delete(runId)
          // Snapshot-first reconciliation on reconnect so no events or steps are ever missed/duplicated.
          void runsApi.get(runId).then(full => {
            const accepted = this.upsertSnapshot(full)
            if (!isTerminalRunState(accepted.snapshot.state)) {
              this.subscribeRun(runId, onRunFinished, attempt + 1)
            } else {
              onRunFinished?.(accepted.snapshot)
            }
          }).catch(() => {
            if (attempt < 6) this.subscribeRun(runId, onRunFinished, attempt + 1)
            else if (this.runsById[runId]) this.runsById[runId]!.reconnecting = false
          })
        }, delay)
        reconnectTimers.set(runId, timer)
      }).finally(() => {
        if (controllers.get(runId) === ctrl) {
          controllers.delete(runId)
        }
        const target = this.runsById[runId]
        if (target && isTerminalRunState(target.snapshot.state)) {
          target.connected = false
          target.reconnecting = false
        }
      })
    },
  },
})
