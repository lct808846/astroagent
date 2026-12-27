<script setup lang="ts">
import { publicFailureLabel } from '../utils/publicRunErrors'
import { systemActionLabel } from '../utils/systemActionLabels'
import { computed, onUnmounted, ref, watch } from 'vue'
import { useI18n } from '../stores/locale'
import { buildTimelineBlocks, isActiveRunState, useAgentRuns } from '../stores/agentRuns'
import { workspaceApi } from '../api/workspace'
import StatusNotice from './StatusNotice.vue'
import UserMessage from './UserMessage.vue'
import AgentApprovalCard from './AgentApprovalCard.vue'
import type { AgentRunArtifact, AgentRunSnapshot, AgentStep, LegacyTurnTimeline } from '../types'

const props = defineProps<{
  run?: AgentRunSnapshot | null
  legacy?: LegacyTurnTimeline | null
  statusLabel?: string
  reconnecting?: boolean
  defaultOpen?: boolean
  hasAnswer?: boolean
  answerText?: string
}>()

const emit = defineEmits<{
  'open-workspace': []
  'inspect-plan': [payload: { runId: string }]
  'inspect-run': [payload: { runId: string; stepId?: string }]
  'inspect-diff': [payload: { runId: string; artifactId?: string; stepId?: string }]
}>()

const { bi } = useI18n()
const agentRuns = useAgentRuns()
const approvingPlan = ref(false)
const expandedSteps = ref<Record<string, boolean>>({})
const expandedDiffs = ref<Record<string, boolean>>({})
const manualToggle = ref<boolean | null>(null)
const planBoxOpen = ref(true)
const undoOpen = ref(false)
const restoring = ref('')
const restored = ref<Record<string, boolean>>({})
const notice = ref('')
const nowMs = ref(Date.now())

let tickTimer: number | null = null

const IDLE_RUN_STATES = new Set<string>([
  'paused',
  'cancelled',
  'failed',
  'succeeded',
  'partial',
  'waiting_approval',
  'waiting_input',
])
const WORKING_RUN_STATES = new Set<string>([
  'queued',
  'planning',
  'running',
  'verifying',
  'waiting_job',
  'pausing',
  'cancelling',
])

const isLive = computed(() => Boolean(props.run && isActiveRunState(props.run.state)))
const isActivelyWorking = computed(() => Boolean(props.run && WORKING_RUN_STATES.has(props.run.state)))

watch(
  isActivelyWorking,
  (working) => {
    if (tickTimer !== null) {
      window.clearInterval(tickTimer)
      tickTimer = null
    }
    if (working) {
      nowMs.value = Date.now()
      tickTimer = window.setInterval(() => {
        nowMs.value = Date.now()
      }, 1000)
    }
  },
  { immediate: true },
)

watch(isLive, (live, prevLive) => {
  if (!live && prevLive) {
    // Auto-collapse once execution completes so the final result stays front and center.
    manualToggle.value = null
  }
})

onUnmounted(() => {
  if (tickTimer !== null) {
    window.clearInterval(tickTimer)
    tickTimer = null
  }
})

const planSteps = computed(() => props.run?.plan?.steps || [])
const planDoneCount = computed(() => planSteps.value.filter(s => s.status === 'completed').length)
const pendingApprovalCount = computed(() =>
  (props.run?.approvals || []).filter(a => a.status === 'pending').length,
)

const isAwaitingPlanApproval = computed(() =>
  Boolean(props.run && props.run.mode === 'plan' && props.run.state === 'waiting_approval' && props.run.plan),
)

const steps = computed<AgentStep[]>(() => {
  const raw = props.run ? props.run.steps || [] : props.legacy ? props.legacy.steps || [] : []
  return raw.filter(s => s.action !== 'update_plan')
})

const stepById = computed<Record<string, AgentStep>>(() => {
  const map: Record<string, AgentStep> = {}
  for (const s of steps.value) map[s.id] = s
  return map
})

const artifactsByStep = computed<Record<string, AgentRunArtifact[]>>(() => {
  const map: Record<string, AgentRunArtifact[]> = {}
  for (const art of props.run?.artifacts || []) {
    if (!art.step_id) continue
    ;(map[art.step_id] ||= []).push(art)
  }
  return map
})

const blocks = computed(() => {
  if (props.run) return buildTimelineBlocks(props.run)
  if (props.legacy?.steps?.length) {
    return [{
      key: `legacy-${props.legacy.turn_id}`,
      kind: 'steps' as const,
      seq: 0,
      stepIds: props.legacy.steps.map(s => s.id),
    }]
  }
  return []
})

const planConstraints = computed(() => {
  const messages = new Set(blocks.value.flatMap(block => block.kind === 'user' ? [block.text] : []))
  return (props.run?.constraints || []).filter(text => !messages.has(text))
})

// Normalize progress from runs started before the shorter labels were introduced.
const progressLabel = computed(() => {
  const label = props.statusLabel?.split(/模型说明：|本轮已等待/, 1)[0]?.trim() || ''
  if (label === '已取得的结果仍然保留，正在等待模型整理下一步内容。') return '正在整理结果'
  if (label === '正在等待模型输出下一步内容。') return '正在思考'
  return label
    .replace(/^模型正在/, '正在')
    .replace(/[。…]+$/, '')
    .replace(/，(?:尚未开始(?:生成文件|沙箱执行|执行)|等待完整响应|请稍候)$/, '')
})

const fileEvents = computed(() => (props.run?.artifacts || []).filter(a =>
  a.path && (a.source_ref?.type === 'workspace' || a.binary),
))

const changedFiles = computed(() => {
  const byPath = new Map<string, AgentRunArtifact>()
  for (const a of fileEvents.value) {
    if ((byPath.get(a.path)?.version || 0) <= a.version) byPath.set(a.path, a)
  }
  return [...byPath.values()]
})

const undoable = computed(() => changedFiles.value.filter(a =>
  a.source_ref?.file_id && a.version > 1 && !a.binary && !restored.value[a.id],
))

const hasProposedSchedule = computed(() =>
  Boolean(props.run?.project_id && steps.value.some(s => s.action === 'propose_research_schedule')),
)

const hasWorkContent = computed(() =>
  planSteps.value.length > 0
  || blocks.value.length > 0
  || (props.run?.approvals?.length ?? 0) > 0
  || changedFiles.value.length > 0,
)

// Pure chat Q&A streams directly into MarkdownAnswer without Work-mode chrome.
const showWaitingOnly = computed(() =>
  isLive.value && !hasWorkContent.value && !props.hasAnswer,
)

const hasVisibleContent = computed(() =>
  hasWorkContent.value
  || showWaitingOnly.value
  || Boolean(props.run && (props.run.state === 'failed' || props.run.state === 'cancelled') && !props.hasAnswer),
)

const hasSubstantiveAnswerDraft = computed(() => {
  const txt = (props.answerText || '').trim()
  if (!txt) return Boolean(props.hasAnswer && !isLive.value)
  // Auto-collapse during live streaming only once unmistakable final-answer structure arrives
  // (multiple paragraphs, markdown heading/list/table, or >= 180 chars), preventing brief
  // pre-tool commentary notes from triggering a collapse/re-expand flicker.
  return txt.includes('\n\n')
    || /(?:^|\n)(?:#{1,6}\s|[-*•]\s|\d+\.\s|\|)/m.test(txt)
    || txt.length >= 180
})

const isStreamingFinalAnswer = computed(() =>
  Boolean(isLive.value && props.hasAnswer && !runningStep.value && hasSubstantiveAnswerDraft.value),
)

const isOpen = computed(() => {
  if (manualToggle.value !== null) return manualToggle.value
  if (isAwaitingPlanApproval.value || pendingApprovalCount.value > 0) return true
  if (isLive.value) {
    if (isStreamingFinalAnswer.value) return false
    return true
  }
  if ((props.run?.state === 'cancelled' || props.run?.state === 'failed') && !props.hasAnswer) return true
  if (props.defaultOpen !== undefined) return props.defaultOpen
  return false
})

// Keep the same keyed conversation nodes when folding the surrounding work details.
const dialogue = computed(() => blocks.value.filter(b => b.kind === 'user' || b.kind === 'reply'))
const dialogueOnly = computed(() => !isOpen.value && dialogue.value.length > 0)
const visibleBlocks = computed(() => dialogueOnly.value ? dialogue.value : blocks.value)

const elapsedMs = computed<number | null>(() => {
  if (props.run) {
    const startRaw = props.run.started_at || props.run.created_at
    const start = Date.parse(startRaw)
    if (!Number.isFinite(start)) return null

    // Accumulate only active working intervals so stopped, paused, or approval-waiting
    // periods are excluded from the reported duration.
    let total = 0
    let segmentStart: number | null = start

    for (const ev of props.run.events || []) {
      const ts = Date.parse(ev.created_at)
      if (!Number.isFinite(ts)) continue
      const evState = typeof ev.payload?.state === 'string' ? ev.payload.state : ''

      if (ev.type === 'run.finished' || ev.type === 'approval.requested') {
        if (segmentStart !== null) {
          total += Math.max(0, ts - segmentStart)
          segmentStart = null
        }
        continue
      }

      if (ev.type === 'approval.resolved') {
        if (!IDLE_RUN_STATES.has(evState) && segmentStart === null) {
          segmentStart = ts
        }
        continue
      }

      if (ev.type === 'run.state' && evState) {
        if (IDLE_RUN_STATES.has(evState)) {
          if (segmentStart !== null) {
            total += Math.max(0, ts - segmentStart)
            segmentStart = null
          }
        } else if (WORKING_RUN_STATES.has(evState)) {
          if (segmentStart === null) {
            segmentStart = ts
          }
        }
      }
    }

    if (segmentStart !== null) {
      const end = isActivelyWorking.value
        ? nowMs.value
        : Date.parse(props.run.finished_at || props.run.updated_at || startRaw)
      if (Number.isFinite(end)) {
        total += Math.max(0, end - segmentStart)
      }
    } else if (isActivelyWorking.value) {
      const fallbackStart = Date.parse(props.run.updated_at || startRaw)
      if (Number.isFinite(fallbackStart)) {
        total += Math.max(0, nowMs.value - fallbackStart)
      }
    }

    return Math.max(0, total)
  }
  if (props.legacy?.duration_ms != null && Number.isFinite(props.legacy.duration_ms)) {
    return Math.max(0, props.legacy.duration_ms)
  }
  return null
})

function formatElapsed(ms: number): string {
  const totalSec = Math.floor(ms / 1000)
  if (totalSec < 1) return bi('<1秒', '<1s')
  if (totalSec < 60) return bi(`${totalSec}秒`, `${totalSec}s`)
  const mins = Math.floor(totalSec / 60)
  const secs = totalSec % 60
  if (!secs) return bi(`${mins}分钟`, `${mins}m`)
  return bi(`${mins}分钟 ${secs}秒`, `${mins}m ${secs}s`)
}

const runningSteps = computed(() => steps.value.filter(s => s.status === 'running'))
const runningStep = computed(() => runningSteps.value[runningSteps.value.length - 1] || null)

const headerSummary = computed(() => {
  const dur = elapsedMs.value != null ? formatElapsed(elapsedMs.value) : ''
  if (isAwaitingPlanApproval.value) {
    return bi('研究计划待批准', 'Plan awaiting approval')
  }
  if (props.run?.state === 'planning') {
    return dur ? bi(`正在制定计划 · 已用时 ${dur}`, `Planning · ${dur}`) : bi('正在制定计划…', 'Planning…')
  }
  if (isLive.value) {
    if (pendingApprovalCount.value > 0) {
      return dur ? bi(`等待操作确认 · 已用时 ${dur}`, `Awaiting approval · ${dur}`) : bi('等待操作确认', 'Awaiting approval')
    }
    return dur ? bi(`已用时 ${dur}`, `Working · ${dur}`) : bi('正在工作…', 'Working…')
  }
  if (props.run?.state === 'paused') {
    return dur ? bi(`任务已暂停 · 已用时 ${dur}`, `Paused · ${dur}`) : bi('任务已暂停', 'Paused')
  }
  if (props.run?.state === 'cancelled') {
    return dur ? bi(`已停止 · 用时 ${dur}`, `Stopped · ${dur}`) : bi('已停止', 'Stopped')
  }
  if (props.run?.state === 'failed') {
    return dur ? bi(`执行中断 · 用时 ${dur}`, `Interrupted · ${dur}`) : bi('执行中断', 'Interrupted')
  }
  if (props.run?.state === 'partial') {
    return dur ? bi(`用时 ${dur} · 部分完成`, `Worked ${dur} · Partial`) : bi('执行过程 · 部分完成', 'Work process · Partial')
  }
  if (dur) {
    return bi(`用时 ${dur}`, `Worked for ${dur}`)
  }
  return steps.value.length
    ? bi(`执行过程 · ${steps.value.length} 步`, `Work process · ${steps.value.length} steps`)
    : bi('执行过程', 'Work process')
})

const labels = computed<Record<string, string>>(() => ({
  search_web: bi('联网搜索了', 'Searched the web'),
  fetch_web_page: bi('阅读了网页', 'Read web page'),
  astronomy_calculator: bi('计算了天文物理量', 'Computed astrophysics'),
  load_skill: bi('加载了专业技能', 'Loaded skill guide'),
  create_presentation: bi('生成了 PPT 演示文稿', 'Created presentation'),
  create_document: bi('生成了 Word / PDF 报告', 'Created document'),
  create_spreadsheet: bi('生成了 Excel 工作簿', 'Created spreadsheet'),
  workspace_list_files: bi('浏览了目录', 'Listed files'),
  workspace_search_files: bi('搜索了文件', 'Searched files'),
  workspace_read_file: bi('读取了文件', 'Read file'),
  workspace_create_file: bi('创建了文件', 'Created file'),
  workspace_edit_file: bi('编辑了文件', 'Edited file'),
  workspace_apply_patch: bi('应用了补丁', 'Applied patch'),
  workspace_file_diff: bi('查看了文件差异', 'Viewed file diff'),
  workspace_restore_version: bi('恢复了历史版本', 'Restored version'),
  sandbox_capabilities: bi('检查了沙箱环境', 'Checked sandbox'),
  sandbox_execute: bi('运行了代码', 'Ran code'),
  sandbox_run_notebook: bi('运行了 Notebook', 'Ran notebook'),
  propose_research_schedule: bi('生成了定时研究草稿', 'Drafted schedule'),
}))

const liveLabels = computed<Record<string, string>>(() => ({
  search_web: bi('正在联网搜索', 'Searching the web'),
  fetch_web_page: bi('正在阅读网页', 'Reading web page'),
  astronomy_calculator: bi('正在执行天文物理计算', 'Computing astrophysics'),
  load_skill: bi('正在加载专业技能', 'Loading skill guide'),
  create_presentation: bi('正在生成 PPT 演示文稿', 'Creating presentation'),
  create_document: bi('正在生成 Word / PDF 报告', 'Creating document'),
  create_spreadsheet: bi('正在生成 Excel 工作簿', 'Creating spreadsheet'),
  workspace_list_files: bi('正在浏览目录', 'Listing files'),
  workspace_search_files: bi('正在搜索文件', 'Searching files'),
  workspace_read_file: bi('正在读取文件', 'Reading file'),
  workspace_create_file: bi('正在创建文件', 'Creating file'),
  workspace_edit_file: bi('正在编辑文件', 'Editing file'),
  workspace_apply_patch: bi('正在应用补丁', 'Applying patch'),
  workspace_file_diff: bi('正在查看差异', 'Comparing diff'),
  workspace_restore_version: bi('正在恢复版本', 'Restoring version'),
  sandbox_capabilities: bi('正在检查沙箱环境', 'Checking sandbox'),
  sandbox_execute: bi('正在沙箱运行代码', 'Running code'),
  sandbox_run_notebook: bi('正在运行 Notebook', 'Running notebook'),
}))

function stepPublicSummary(step: AgentStep): string {
  if (step.status === 'failed') return publicFailureLabel(step.error_code, step.action, bi)
  // Code execution and its generated file rows already explain the successful result.
  if (step.status === 'completed' && ['sandbox_execute', 'sandbox_run_notebook'].includes(step.action)) return ''
  return step.result_summary || ''
}

function stepLabel(step: AgentStep): string {
  const systemLabel = systemActionLabel(step.action)
  if (systemLabel) return step.status === 'failed' ? systemLabel + bi('（失败）', ' (failed)') : systemLabel
  if (step.status === 'running') {
    return liveLabels.value[step.action] || step.title
  }
  if (step.status === 'failed') {
    return labels.value[step.action] ? `${labels.value[step.action]}${bi('（失败）', ' (failed)')}` : step.title
  }
  const file = stepArtifacts(step).find(a => a.source_ref?.type === 'workspace')
  if (step.status === 'completed' && step.action.startsWith('workspace_') && file) {
    if (step.action === 'workspace_restore_version') return bi('已恢复', 'Restored')
    return file.version === 1 ? bi('已创建', 'Created') : bi('已编辑', 'Edited')
  }
  return labels.value[step.action] || step.title
}

function stepTarget(step: AgentStep): string {
  return step.result_ref?.path || step.target
}

function isCodeTarget(step: AgentStep): boolean {
  return (
    step.action.startsWith('workspace_')
    || step.action.startsWith('sandbox_')
    || step.action === 'create_presentation'
    || step.action === 'create_document'
    || step.action === 'create_spreadsheet'
    || Boolean(step.result_ref?.path)
  )
}

function stepIconKind(step: AgentStep): 'terminal' | 'search' | 'file' | 'edit' | 'chart' | 'astro' {
  const a = step.action
  if (a.startsWith('sandbox_')) return 'terminal'
  if (a === 'search_web' || a.includes('search') || a === 'explore_ads_citations' || a === 'find_shared_catalogs') return 'search'
  if (a === 'fetch_web_page') return 'astro'
  if (a === 'create_presentation' || a === 'create_document' || a === 'create_spreadsheet' || a === 'load_skill') return 'file'
  if (a.includes('read') || a.includes('list') || a.includes('diff') || a === 'inspect_collaborative_paper') return 'file'
  if (a.includes('create') || a.includes('edit') || a.includes('patch') || a.includes('restore') || a === 'prepare_paper_handoff') return 'edit'
  if (a === 'astronomy_calculator' || a.includes('plot') || a.includes('table_analysis') || a.includes('nbody')) return 'chart'
  return 'astro'
}

async function approvePlanInline() {
  if (!props.run || approvingPlan.value) return
  approvingPlan.value = true
  try {
    await agentRuns.approvePlan(props.run.id)
  } finally {
    approvingPlan.value = false
  }
}

function toggleGroup() {
  manualToggle.value = !isOpen.value
}

function toggleStep(stepId: string) {
  expandedSteps.value[stepId] = !expandedSteps.value[stepId]
}

function toggleInlineDiff(stepId: string) {
  expandedDiffs.value[stepId] = !expandedDiffs.value[stepId]
}

function formatDuration(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return ''
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(2)} s`
}

function stepArtifacts(step: AgentStep): AgentRunArtifact[] {
  return artifactsByStep.value[step.id] || []
}

function firstDiffArtifact(step: AgentStep): AgentRunArtifact | null {
  const list = stepArtifacts(step)
  return list.find(a => a.kind === 'diff' || Boolean(a.diff_text) || a.added_lines > 0 || a.removed_lines > 0) || null
}

function formatArgsJson(step: AgentStep): string {
  const att = step.attempts?.[step.attempts.length - 1]
  const args = att?.arguments_summary
  if (!args || !Object.keys(args).length) return ''
  try {
    return JSON.stringify(args, null, 2)
  } catch {
    return ''
  }
}

async function restorePrevious(a: AgentRunArtifact) {
  const run = props.run
  const fileId = a.source_ref?.file_id
  if (!run || !fileId || restoring.value || !undoable.value.includes(a) || isLive.value) return
  restoring.value = a.id
  try {
    await workspaceApi.restoreFile(
      run.project_id ? 'project' : 'conversation',
      run.project_id || run.conversation_id,
      fileId,
      { expected_version: a.version, target_version: a.version - 1 },
    )
    restored.value[a.id] = true
    if (!undoable.value.length) undoOpen.value = false
    emit('open-workspace')
  } catch (err) {
    notice.value = err instanceof Error ? err.message : bi('无法恢复文件', 'Could not restore file')
  } finally {
    restoring.value = ''
  }
}

function outputFiles(step: AgentStep) {
  const isProducer = step.action.startsWith('sandbox_')
    || step.action === 'create_presentation'
    || step.action === 'create_document'
    || step.action === 'create_spreadsheet'
  return stepArtifacts(step).filter(a =>
    a.binary || (a.source_ref?.type === 'workspace' && isProducer && !a.path.startsWith('scripts/')),
  )
}

function latestAttempt(step: AgentStep) {
  return step.attempts?.length ? step.attempts[step.attempts.length - 1] : null
}
</script>

<template>
  <section
    v-if="hasVisibleContent"
    class="work-timeline"
    :class="{
      'is-live': isLive,
      'is-open': isOpen && hasWorkContent,
      'has-answer': Boolean(hasAnswer),
      'is-failed': run?.state === 'failed',
    }"
    aria-live="polite"
  >
    <StatusNotice v-if="notice" v-model:message="notice" />

    <!-- Minimal thinking state before first token or tool call -->
    <div v-if="showWaitingOnly" class="work-thinking-row">
      <span class="work-spin" aria-hidden="true" />
      <span>{{ progressLabel || bi('正在思考', 'Thinking…') }}</span>
    </div>

    <!-- Full Work-Mode Process Stream (ChatGPT / Codex style) -->
    <template v-else>
      <div class="work-head-bar">
        <div
          class="work-toggle"
          role="button"
          tabindex="0"
          :aria-expanded="isOpen"
          @click="toggleGroup"
          @keydown.enter.prevent="toggleGroup"
          @keydown.space.prevent="toggleGroup"
        >
          <span v-if="!isLive && run?.state === 'failed'" class="work-head-dot is-failed" aria-hidden="true">!</span>
          <span class="work-toggle-label">{{ headerSummary }}</span>
          <svg class="work-chevron" :class="{ 'is-open': isOpen }" viewBox="0 0 16 16" aria-hidden="true">
            <path d="m4.25 6.25 3.75 3.75 3.75-3.75" />
          </svg>
        </div>

        <div v-if="reconnecting || run?.state === 'queued'" class="work-head-meta">
          <span v-if="reconnecting" class="work-tag is-warn">{{ bi('重连中', 'Reconnecting') }}</span>
          <span v-else-if="run?.state === 'queued'" class="work-tag">{{ bi('排队中', 'Queued') }}</span>
        </div>
      </div>

      <div class="work-stream-collapse" :class="{ 'is-open': isOpen || dialogueOnly }" :aria-hidden="!isOpen && !dialogueOnly">
        <div class="work-stream-inner">
          <div class="work-stream">
        <template v-for="block in visibleBlocks" :key="block.key">
          <UserMessage v-if="block.kind === 'user'" :text="block.text" :timestamp="block.timestamp" copy-only />
          <p v-else-if="block.kind === 'reply'" class="work-reply">{{ block.text }}</p>
          <p v-else-if="block.kind === 'note'" class="work-note">{{ block.text }}</p>

          <!-- On-Demand Mid-Stream Plan Execution Box -->
          <div v-else-if="block.kind === 'plan' && planSteps.length" class="work-plan-box">
            <div
              class="work-plan-head"
              role="button"
              tabindex="0"
              :aria-expanded="planBoxOpen"
              @click="planBoxOpen = !planBoxOpen"
              @keydown.enter.prevent="planBoxOpen = !planBoxOpen"
              @keydown.space.prevent="planBoxOpen = !planBoxOpen"
            >
              <span class="work-plan-head-left">
                <svg class="work-plan-glyph" viewBox="0 0 16 16" aria-hidden="true">
                  <path d="M3 4.5h1.2M6.2 4.5H13M3 8h1.2M6.2 8H13M3 11.5h1.2M6.2 11.5H13" />
                </svg>
                <span class="work-plan-title">{{ run?.plan?.summary || bi('执行计划', 'Execution plan') }}</span>
                <span class="work-plan-count">{{ planDoneCount }}/{{ planSteps.length }}</span>
              </span>
              <svg class="work-chevron" :class="{ 'is-open': planBoxOpen }" viewBox="0 0 16 16" aria-hidden="true">
                <path d="m4.25 6.25 3.75 3.75 3.75-3.75" />
              </svg>
            </div>

            <div v-if="planBoxOpen" class="work-plan-body">
              <div v-if="isAwaitingPlanApproval" class="work-banner">
                <span class="work-banner-text">{{ bi('计划待批准 · 尚未执行任何写入或模拟', 'Awaiting approval · no changes made yet') }}</span>
                <button
                  type="button"
                  class="button-primary work-banner-btn"
                  :disabled="approvingPlan"
                  @click="approvePlanInline"
                >
{{ approvingPlan ? bi('启动中…', 'Starting…') : bi('批准并执行', 'Approve & run') }}
</button>
              </div>

              <div v-if="planConstraints.length" class="work-constraints">
                <span v-for="c in planConstraints" :key="c" class="work-constraint">{{ c }}</span>
              </div>

              <ol class="work-plan-list" aria-live="polite" aria-relevant="additions text">
                <li
                  v-for="pstep in planSteps"
                  :key="pstep.id"
                  class="work-plan-item"
                  :class="`is-${pstep.status}`"
                >
                  <span class="work-plan-dot" :class="`dot-${pstep.status}`" aria-hidden="true">
                    <svg v-if="pstep.status === 'completed'" viewBox="0 0 16 16"><path d="M3.5 8.2 6.6 11.3 12.6 4.8" /></svg>
                    <span v-else-if="pstep.status === 'running'" class="work-spin is-sm" />
                    <svg v-else-if="pstep.status === 'failed'" viewBox="0 0 16 16"><path d="M8 4.5v4.2M8 11.4h.01" /></svg>
                    <span v-else-if="pstep.status === 'skipped'" class="work-plan-mark">—</span>
                    <span v-else-if="pstep.status === 'stale'" class="work-plan-mark">↻</span>
                  </span>
                  <div class="work-plan-copy">
                    <span class="work-plan-step-title">{{ pstep.title }}</span>
                    <span v-if="isAwaitingPlanApproval && pstep.expected_output" class="work-plan-step-sub">{{ pstep.expected_output }}</span>
                  </div>
                </li>
              </ol>
            </div>
          </div>

          <!-- Compact Flat Tool / Action Rows -->
          <ol v-else-if="block.kind === 'steps' && block.stepIds?.length" class="work-steps">
            <li
              v-for="sid in block.stepIds"
              :key="sid"
              class="work-step"
              :class="'is-' + (stepById[sid]?.status || 'pending')"
            >
              <template v-if="stepById[sid]">
                <div
                  class="work-step-row"
                  role="button"
                  tabindex="0"
                  :aria-expanded="Boolean(expandedSteps[sid])"
                  @click="toggleStep(sid)"
                  @keydown.enter.prevent="toggleStep(sid)"
                  @keydown.space.prevent="toggleStep(sid)"
                >
                  <span class="work-step-left">
                    <span class="work-step-icon" :class="`is-${stepById[sid]!.status}`" aria-hidden="true">
                      <span v-if="stepById[sid]!.status === 'running'" class="work-spin is-sm" />
                      <svg v-else-if="stepById[sid]!.status === 'failed'" viewBox="0 0 16 16">
                        <circle cx="8" cy="8" r="6" />
                        <path d="M8 5v3.5M8 11h.01" />
                      </svg>
                      <svg v-else-if="stepIconKind(stepById[sid]!) === 'terminal'" viewBox="0 0 16 16">
                        <rect x="2" y="3" width="12" height="10" rx="2" />
                        <path d="m5 6.5 2 1.8-2 1.8M8.5 10.1H11" />
                      </svg>
                      <svg v-else-if="stepIconKind(stepById[sid]!) === 'search'" viewBox="0 0 16 16">
                        <circle cx="7" cy="7" r="4.2" />
                        <path d="m10.3 10.3 3.2 3.2" />
                      </svg>
                      <svg v-else-if="stepIconKind(stepById[sid]!) === 'file'" viewBox="0 0 16 16">
                        <path d="M3.5 2.5h6l3 3v8h-9zM9.5 2.5v3h3M5.8 8.2h4.4M5.8 10.8h3.2" />
                      </svg>
                      <svg v-else-if="stepIconKind(stepById[sid]!) === 'edit'" viewBox="0 0 16 16">
                        <path d="m2.8 13.2.8-3.4L10.8 2.6l2.6 2.6-7.2 7.2zM9.3 4.1l2.6 2.6" />
                      </svg>
                      <svg v-else-if="stepIconKind(stepById[sid]!) === 'chart'" viewBox="0 0 16 16">
                        <path d="M2.5 12.8h11M4.5 10.5l2.6-3.2 2.4 1.8 3-4.6" />
                      </svg>
                      <svg v-else viewBox="0 0 16 16">
                        <circle cx="8" cy="8" r="5.5" />
                        <path d="M2.8 8h10.4M8 2.5c1.6 1.5 2.4 3.4 2.4 5.5S9.6 12 8 13.5M8 2.5C6.4 4 5.6 5.9 5.6 8s.8 4 2.4 5.5" />
                      </svg>
                    </span>

                    <span class="work-step-label">{{ runningStep?.id === sid && progressLabel === '等待空闲沙箱，随后自动执行' ? bi('等待空闲沙箱，随后自动执行', 'Waiting for sandbox; will run automatically') : stepLabel(stepById[sid]!) }}</span>
                    <code v-if="stepTarget(stepById[sid]!) && isCodeTarget(stepById[sid]!)" class="work-path-chip" :title="stepTarget(stepById[sid]!)">{{ stepTarget(stepById[sid]!) }}</code>
                    <span v-else-if="stepTarget(stepById[sid]!)" class="work-step-target" :title="stepTarget(stepById[sid]!)">{{ stepTarget(stepById[sid]!) }}</span>
                    <span
                      v-if="stepPublicSummary(stepById[sid]!) && stepById[sid]!.status !== 'running' && (!stepById[sid]!.action.startsWith('workspace_') || stepById[sid]!.status === 'failed')"
                      class="work-step-brief"
                      :title="stepPublicSummary(stepById[sid]!)"
                    >· {{ stepPublicSummary(stepById[sid]!) }}</span>
                  </span>

                  <span class="work-step-right">
                    <span
                      v-if="stepById[sid]!.diff_stats && (stepById[sid]!.diff_stats!.added || stepById[sid]!.diff_stats!.removed)"
                      class="work-diff-stat"
                    >
                      <span class="diff-add">+{{ stepById[sid]!.diff_stats!.added }}</span>
                      <span class="diff-del">−{{ stepById[sid]!.diff_stats!.removed }}</span>
                    </span>
                    <span v-if="stepById[sid]!.duration_ms != null" class="work-step-dur">
                      {{ formatDuration(stepById[sid]!.duration_ms) }}
                    </span>
                    <span
                      v-if="firstDiffArtifact(stepById[sid]!)?.diff_text"
                      role="button"
                      tabindex="0"
                      class="work-step-link"
                      @click.stop="toggleInlineDiff(sid)"
                      @keydown.enter.stop.prevent="toggleInlineDiff(sid)"
                    >{{ expandedDiffs[sid] ? bi('收起', 'Hide') : bi('差异', 'Diff') }}</span>
                  </span>
                </div>

                <!-- Inline Web Source Chips for search_web / fetch_web_page -->
                <div
                  v-if="(stepById[sid]!.action === 'search_web' || stepById[sid]!.action === 'fetch_web_page') && !expandedSteps[sid] && latestAttempt(stepById[sid]!)?.sources?.length"
                  class="work-inline-sources"
                >
                  <a
                    v-for="src in (latestAttempt(stepById[sid]!)?.sources ?? []).slice(0, 4)"
                    :key="src.url + src.label"
                    class="work-source-chip"
                    :href="src.url"
                    target="_blank"
                    rel="noopener noreferrer"
                    @click.stop
                  >{{ src.label }} ↗</a>
                </div>

                <!-- Generated Output Files (workspace & binary sandbox outputs) -->
                <div v-for="file in outputFiles(stepById[sid]!)" :key="file.id" class="work-output-row">
                  <span class="work-output-check" aria-hidden="true">✓</span>
                  <span>{{ bi('已生成', 'Generated') }}</span>
                  <code class="work-path-chip">{{ file.path }}</code>
                  <small v-if="file.binary && !file.preview_url" class="work-output-tag">{{ bi('仅记录', 'Metadata only') }}</small>
                </div>

                <!-- Inline Diff -->
                <div v-if="expandedDiffs[sid] && firstDiffArtifact(stepById[sid]!)?.diff_text" class="work-step-detail">
                  <div class="work-code-block">
                    <div class="work-code-label">{{ firstDiffArtifact(stepById[sid]!)!.path || firstDiffArtifact(stepById[sid]!)!.title }}</div>
                    <pre><code>{{ firstDiffArtifact(stepById[sid]!)!.diff_text }}</code></pre>
                  </div>
                </div>

                <!-- Expandable Step Details -->
                <div v-if="expandedSteps[sid]" class="work-step-detail">
                  <div class="work-detail-meta">
                    <code v-if="stepById[sid]!.status !== 'failed'" class="work-code-tag">{{ stepById[sid]!.action }}</code>
                    <span v-if="stepById[sid]!.current_attempt > 1" class="work-tag">
                      {{ bi(`第 ${stepById[sid]!.current_attempt} 次尝试`, `Attempt ${stepById[sid]!.current_attempt}`) }}
                    </span>
                  </div>

                  <div v-if="latestAttempt(stepById[sid]!)?.query_text" class="work-code-block">
                    <div class="work-code-label">{{ bi('查询语句 / 参数', 'Query / Parameters') }}</div>
                    <pre><code>{{ latestAttempt(stepById[sid]!)!.query_text }}</code></pre>
                  </div>
                  <div v-else-if="stepById[sid]!.status !== 'failed' && formatArgsJson(stepById[sid]!)" class="work-code-block">
                    <div class="work-code-label">{{ bi('参数', 'Parameters') }}</div>
                    <pre><code>{{ formatArgsJson(stepById[sid]!) }}</code></pre>
                  </div>

                  <div v-if="stepById[sid]!.status !== 'failed' && latestAttempt(stepById[sid]!)?.code_text" class="work-code-block">
                    <div class="work-code-label">{{ bi('脚本', 'Script') }}</div>
                    <pre><code>{{ latestAttempt(stepById[sid]!)!.code_text }}</code></pre>
                  </div>

                  <div v-if="stepById[sid]!.status !== 'failed' && latestAttempt(stepById[sid]!)?.stdout_excerpt" class="work-code-block">
                    <div class="work-code-label">{{ bi('输出', 'Stdout') }}</div>
                    <pre><code>{{ latestAttempt(stepById[sid]!)!.stdout_excerpt }}</code></pre>
                  </div>

                  <div v-if="stepById[sid]!.status !== 'failed' && latestAttempt(stepById[sid]!)?.stderr_excerpt" class="work-code-block is-error">
                    <div class="work-code-label">{{ bi('错误输出', 'Stderr') }}</div>
                    <pre><code>{{ latestAttempt(stepById[sid]!)!.stderr_excerpt }}</code></pre>
                  </div>

                  <div v-if="latestAttempt(stepById[sid]!)?.sources?.length" class="work-sources">
                    <a
                      v-for="src in latestAttempt(stepById[sid]!)!.sources"
                      :key="src.url + src.label"
                      class="work-source-link"
                      :href="src.url"
                      target="_blank"
                      rel="noopener noreferrer"
                    >{{ src.label }} ↗</a>
                  </div>
                </div>
              </template>
            </li>
          </ol>
        </template>

        <template v-if="!dialogueOnly">
        <!-- Live Model Thinking / Synthesis Activity Row between or after tool steps -->
        <div v-if="isLive && !runningStep && !pendingApprovalCount && !isAwaitingPlanApproval" class="work-live-status-row">
          <span class="work-spin is-sm" aria-hidden="true" />
          <span>{{ progressLabel || bi('正在等待模型响应', 'Waiting for model…') }}</span>
        </div>

        <!-- Proposed Schedule Notice -->
        <div v-if="hasProposedSchedule && run?.project_id" class="work-banner">
          <span class="work-banner-text">{{ bi('已生成定时研究任务草稿（默认未启用）', 'Schedule draft created (disabled until confirmed)') }}</span>
          <RouterLink
            class="button-primary work-banner-btn"
            :to="{ name: 'project-resources', params: { projectId: run.project_id, resource: 'schedules' } }"
          >{{ bi('前往确认并启用', 'Review & Enable') }}</RouterLink>
        </div>

        <!-- Inline Policy Approvals -->
        <AgentApprovalCard
          v-for="approval in run?.approvals || []"
          :key="approval.id"
          :approval="approval"
        />

        <!-- Workspace File Change Summary & Per-File Undo -->
        <div v-if="run && changedFiles.length" class="work-summary">
          <div class="work-summary-head">
            <span class="work-summary-count">{{ bi(`本次涉及 ${changedFiles.length} 个文件`, `${changedFiles.length} files affected`) }}</span>
            <div class="work-actions">
              <button v-if="changedFiles.some(a => a.source_ref?.file_id)" type="button" class="work-action-btn" @click="emit('open-workspace')">{{ bi('查看文件', 'View files') }}</button>
              <button v-if="fileEvents.some(a => a.kind === 'diff')" type="button" class="work-action-btn" @click="emit('inspect-diff', { runId: run.id })">{{ bi('查看变更', 'View changes') }}</button>
              <button v-if="!isLive && undoable.length" type="button" class="work-action-btn" :aria-expanded="undoOpen" @click="undoOpen = !undoOpen">{{ bi('撤销修改', 'Undo edit') }}</button>
            </div>
          </div>
          <template v-if="undoOpen && !isLive">
            <div v-for="a in undoable" :key="a.id" class="work-undo-row">
              <code class="work-path-chip">{{ a.path }}</code>
              <button type="button" class="work-action-btn" :disabled="!!restoring" @click="restorePrevious(a)">{{ bi('确认恢复到', 'Confirm restore to') }} v{{ a.version - 1 }}</button>
            </div>
          </template>
          <span v-for="a in changedFiles.filter(f => restored[f.id])" :key="a.id" class="work-restored-note">{{ bi('已恢复', 'Restored') }} {{ a.path }} · v{{ a.version - 1 }}</span>
        </div>
        </template>
      </div>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.work-timeline {
  margin: 0 0 10px;
  transition: padding-bottom 240ms cubic-bezier(0.22, 1, 0.36, 1), margin-bottom 240ms cubic-bezier(0.22, 1, 0.36, 1);
}
.work-timeline.is-open.has-answer {
  padding-bottom: 14px;
  margin-bottom: 16px;
  border-bottom: 1px solid color-mix(in srgb, var(--line) 62%, transparent);
}

.work-thinking-row {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--muted);
  padding: 2px 0;
}

.work-live-status-row {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--muted);
  padding: 4px 2px 2px;
}

.work-inline-sources {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 2px 0 4px 24px;
}

.work-source-chip {
  display: inline-flex;
  align-items: center;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 11px;
  color: var(--muted);
  background: var(--surface-subtle);
  border: 1px solid color-mix(in srgb, var(--line) 75%, transparent);
  text-decoration: none;
  transition: color 140ms ease, border-color 140ms ease, background 140ms ease;
}

.work-source-chip:hover {
  color: var(--accent-strong, var(--accent));
  border-color: color-mix(in srgb, var(--accent) 42%, var(--line));
  background: var(--accent-soft);
}

.work-head-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 4px;
}

.work-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 6px 3px 0;
  border-radius: 6px;
  font-size: 13px;
  line-height: 1.4;
  color: var(--muted);
  cursor: pointer;
  user-select: none;
  transition: color 140ms ease;
}
.work-toggle:hover {
  color: var(--ink);
}
.work-toggle:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.work-timeline.is-live .work-toggle {
  color: color-mix(in srgb, var(--ink) 86%, var(--muted));
}
.work-toggle-label {
  font-variant-numeric: tabular-nums;
}
.work-head-dot.is-failed {
  width: 15px;
  height: 15px;
  border-radius: 50%;
  display: inline-grid;
  place-items: center;
  font-size: 11px;
  font-weight: 700;
  color: #dc2626;
  background: color-mix(in srgb, #dc2626 14%, transparent);
  flex: none;
}

.work-chevron {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  transform: rotate(-90deg);
  transition: transform 240ms cubic-bezier(0.22, 1, 0.36, 1);
  opacity: 0.78;
  flex: none;
}
.work-chevron.is-open {
  transform: rotate(0deg);
}

.work-head-meta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex: none;
}
.work-tag {
  font-size: 11px;
  color: var(--muted);
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--surface-subtle);
}
.work-tag.is-warn {
  color: #b45309;
  background: color-mix(in srgb, #f59e0b 14%, transparent);
}
.work-tag.is-err {
  color: #b91c1c;
  background: color-mix(in srgb, #dc2626 12%, transparent);
}

/* Frameless chronological Work Process stream with smooth grid accordion */
.work-stream-collapse {
  display: grid;
  grid-template-rows: 0fr;
  opacity: 0;
  transition:
    grid-template-rows 260ms cubic-bezier(0.22, 1, 0.36, 1),
    opacity 200ms cubic-bezier(0.22, 1, 0.36, 1);
}
.work-stream-collapse.is-open {
  grid-template-rows: 1fr;
  opacity: 1;
}
.work-stream-inner {
  overflow: hidden;
  min-height: 0;
  transform: translateY(-4px);
  transition: transform 260ms cubic-bezier(0.22, 1, 0.36, 1);
}
.work-stream-collapse.is-open > .work-stream-inner {
  transform: translateY(0);
}
@media (prefers-reduced-motion: reduce) {
  .work-timeline,
  .work-chevron,
  .work-stream-collapse,
  .work-stream-inner {
    transition: none !important;
  }
}

.work-stream {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 4px;
}

.work-reply {
  margin: 0;
  color: var(--ink);
  font-size: var(--r2-body);
  line-height: 1.85;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.work-note {
  margin: 0;
  font-size: 14px;
  line-height: 1.72;
  color: color-mix(in srgb, var(--ink) 88%, var(--muted));
  white-space: pre-line;
  overflow-wrap: anywhere;
}

/* On-demand inline Plan Execution Box (mid-stream when triggered) */
.work-plan-box {
  margin: 2px 0;
  border: 1px solid color-mix(in srgb, var(--line) 86%, transparent);
  border-radius: 12px;
  background: color-mix(in srgb, var(--surface-card, var(--surface)) 72%, transparent);
  -webkit-backdrop-filter: blur(10px);
  backdrop-filter: blur(10px);
  overflow: hidden;
}
.work-plan-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 13px;
  cursor: pointer;
  user-select: none;
}
.work-plan-head:hover {
  background: var(--hover-veil, var(--surface-subtle));
}
.work-plan-head-left {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.work-plan-glyph {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: var(--accent);
  stroke-width: 1.8;
  stroke-linecap: round;
  flex: none;
}
.work-plan-title {
  font-size: 13px;
  font-weight: 560;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.work-plan-count {
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
  color: var(--muted);
  flex: none;
}
.work-plan-body {
  border-top: 1px solid color-mix(in srgb, var(--line) 68%, transparent);
  padding: 10px 13px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.work-plan-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.work-plan-item {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  font-size: 13px;
  line-height: 1.48;
}
.work-plan-dot {
  width: 16px;
  height: 16px;
  margin-top: 2px;
  border-radius: 50%;
  border: 1.5px solid var(--line-strong);
  display: inline-grid;
  place-items: center;
  flex: none;
}
.work-plan-dot svg {
  width: 10px;
  height: 10px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2.3;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.work-plan-dot.dot-completed {
  border-color: var(--accent);
  background: var(--accent);
  color: #fff;
}
.work-plan-dot.dot-running {
  border-color: transparent;
}
.work-plan-dot.dot-failed {
  border-color: #dc2626;
  background: color-mix(in srgb, #dc2626 12%, transparent);
  color: #dc2626;
}
.work-plan-dot.dot-skipped,
.work-plan-dot.dot-stale {
  border-color: var(--line-strong);
  color: var(--muted);
  font-size: 10px;
}
.work-plan-item.is-completed .work-plan-step-title,
.work-plan-item.is-skipped .work-plan-step-title {
  color: var(--muted);
}
.work-plan-item.is-running .work-plan-step-title {
  color: var(--ink);
  font-weight: 560;
}
.work-plan-item.is-pending .work-plan-step-title {
  color: color-mix(in srgb, var(--ink) 74%, var(--muted));
}
.work-plan-item.is-failed .work-plan-step-title {
  color: #b91c1c;
}
.work-plan-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.work-plan-step-sub {
  font-size: 11.5px;
  color: var(--muted);
}
.work-plan-mark {
  line-height: 1;
}

.work-banner {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 11px;
  border-radius: 9px;
  background: color-mix(in srgb, var(--accent-soft) 52%, transparent);
}
.work-banner-text {
  font-size: 12.5px;
  color: var(--ink);
}
.work-banner-btn {
  min-height: 28px;
  padding: 4px 12px;
  font-size: 12px;
  border-radius: 999px;
  text-decoration: none;
}
.work-constraints {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.work-constraint {
  font-size: 11.5px;
  color: var(--muted);
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--surface-subtle);
}

/* Flat compact action rows (Codex / ChatGPT Work style) */
.work-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.work-step-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 4px 8px;
  margin-inline: -8px;
  border-radius: 8px;
  cursor: pointer;
  transition: background-color 120ms ease;
}
.work-step-row:hover {
  background: var(--hover-veil, var(--surface-subtle));
}
.work-step-row:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.work-step-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  min-width: 0;
  flex: 1 1 auto;
  font-size: 13px;
  line-height: 1.45;
}
.work-step-icon {
  width: 17px;
  height: 17px;
  display: inline-grid;
  place-items: center;
  color: var(--muted);
  flex: none;
}
.work-step-icon.is-failed {
  color: #dc2626;
}
.work-step-icon svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.65;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.work-step-label {
  color: var(--muted);
  font-weight: 480;
  white-space: nowrap;
}
.work-step.is-running .work-step-label {
  color: var(--ink);
  font-weight: 540;
}
.work-step.is-failed .work-step-label {
  color: #b91c1c;
}
.work-step-target {
  color: color-mix(in srgb, var(--ink) 72%, var(--muted));
  font-size: 12.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 34ch;
}
.work-path-chip {
  background: color-mix(in srgb, var(--ink) 7%, transparent);
  font: 12px/1.45 var(--font-mono);
  color: var(--ink);
  padding: 1px 6px;
  border-radius: 6px;
  overflow-wrap: anywhere;
}
.work-step-brief {
  color: var(--muted);
  font-size: 12.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 40ch;
}
.work-step.is-failed .work-step-brief {
  color: #b91c1c;
}

.work-step-right {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex: none;
  font-size: 11.5px;
  color: var(--muted);
}
.work-diff-stat {
  display: inline-flex;
  gap: 4px;
  font-family: var(--font-mono);
}
.diff-add { color: #16a34a; }
.diff-del { color: #dc2626; }
.work-step-dur {
  font-variant-numeric: tabular-nums;
}
.work-step-link {
  color: var(--accent);
  font-size: 11.5px;
  cursor: pointer;
}
.work-step-link:hover {
  text-decoration: underline;
}

.work-output-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  padding: 3px 0 3px 24px;
  font-size: 12.5px;
  color: var(--muted);
}
.work-output-check {
  color: var(--accent);
  font-weight: 700;
}
.work-output-tag {
  font-size: 11px;
  color: var(--muted);
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--surface-subtle);
}

.work-step-detail {
  margin: 4px 0 8px 24px;
  padding: 8px 11px;
  border-left: 2px solid color-mix(in srgb, var(--line-strong) 82%, transparent);
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.work-detail-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.work-code-tag {
  font-family: var(--font-mono);
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--surface-subtle);
  color: var(--muted);
}
.work-error-text {
  margin: 0;
  font-size: 12px;
  color: #b91c1c;
}
.work-code-block {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.work-code-label {
  font-size: 11px;
  color: var(--muted);
  font-weight: 550;
}
.work-code-block pre {
  margin: 0;
  padding: 7px 9px;
  border-radius: 7px;
  background: var(--surface-subtle);
  font-family: var(--font-mono);
  font-size: 11.5px;
  line-height: 1.45;
  max-height: 220px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
}
.work-code-block.is-error pre {
  color: #b91c1c;
}
.work-sources {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.work-source-link {
  font-size: 11.5px;
  color: var(--accent);
  text-decoration: none;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--accent-soft);
}
.work-source-link:hover {
  text-decoration: underline;
}

/* Workspace File Summary & Undo Controls */
.work-summary {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding-top: 6px;
  font-size: 12.5px;
  color: var(--muted);
}
.work-summary-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.work-summary-count {
  color: var(--ink);
  font-weight: 540;
}
.work-actions,
.work-undo-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.work-action-btn {
  min-height: 26px;
  padding: 3px 9px;
  border-radius: 7px;
  color: var(--ink);
  background: var(--surface-subtle);
  border: 1px solid color-mix(in srgb, var(--line) 90%, transparent);
  box-shadow: none;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.3;
  cursor: pointer;
  transition: color 120ms ease, border-color 120ms ease, background-color 120ms ease;
}
.work-action-btn:hover:not(:disabled) {
  color: var(--accent);
  border-color: color-mix(in srgb, var(--accent) 55%, var(--line));
}
.work-action-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.work-restored-note {
  font-size: 12px;
  color: var(--accent);
}

.work-spin {
  width: 13px;
  height: 13px;
  border-radius: 50%;
  border: 1.8px solid color-mix(in srgb, var(--accent) 26%, transparent);
  border-top-color: var(--accent);
  animation: work-rotate 0.8s linear infinite;
  display: inline-block;
  flex: none;
}
.work-spin.is-sm {
  width: 12px;
  height: 12px;
}
@keyframes work-rotate {
  to { transform: rotate(360deg); }
}

@media (max-width: 640px) {
  .work-step-row {
    flex-wrap: wrap;
    gap: 4px;
  }
  .work-step-left {
    flex-basis: 100%;
  }
  .work-step-right {
    padding-inline-start: 24px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .work-spin {
    animation: none;
  }
}
</style>
