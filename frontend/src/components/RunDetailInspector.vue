<script setup lang="ts">
import { publicFailureLabel } from '../utils/publicRunErrors'
import { systemActionLabel } from '../utils/systemActionLabels'
import { computed, ref, watch } from 'vue'
import { runsApi } from '../api/runs'
import { useAgentRuns } from '../stores/agentRuns'
import { useI18n } from '../stores/locale'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'
import type { AgentRunArtifact, AgentRunSnapshot, AgentStep } from '../types'

const props = defineProps<{
  mode: 'run' | 'diff'
  conversationId?: string
  runId?: string
  stepId?: string
  artifactId?: string
}>()

const emit = defineEmits<{
  'select-mode': [payload: { mode: 'run' | 'diff'; runId?: string; stepId?: string; artifactId?: string }]
}>()

const { bi, intlLocale } = useI18n()
const agentRuns = useAgentRuns()

const selectedRunId = ref(props.runId || '')
const selectedStepId = ref(props.stepId || '')
const selectedArtifactId = ref(props.artifactId || '')
const diffViewTab = ref<'diff' | 'full'>('diff')

const fetchedRun = ref<AgentRunSnapshot | null>(null)
const error = ref('')
const toast = ref('')

const conversationRuns = computed(() =>
  props.conversationId ? agentRuns.runsForConversation(props.conversationId).map(r => r.snapshot) : [],
)

const activeRun = computed<AgentRunSnapshot | null>(() => {
  const id = selectedRunId.value || props.runId || conversationRuns.value[conversationRuns.value.length - 1]?.id || ''
  if (!id) return null
  const storeSnap = agentRuns.runsById[id]?.snapshot
  if (fetchedRun.value && fetchedRun.value.id === id) {
    // Prefer whichever has newer last_seq so live updates stay fresh.
    if (storeSnap && storeSnap.last_seq > fetchedRun.value.last_seq) return storeSnap
    return fetchedRun.value
  }
  return storeSnap || conversationRuns.value.find(r => r.id === id) || null
})

const runOptions = computed<UiSelectOption<string>[]>(() =>
  conversationRuns.value.map((r, idx) => ({
    value: r.id,
    label: `#${idx + 1} · ${r.goal.slice(0, 32)}${r.goal.length > 32 ? '…' : ''}`,
  })),
)

const stepFilterOptions = computed<UiSelectOption<string>[]>(() => [
  { value: '', label: bi('全部步骤', 'All steps') },
  ...(activeRun.value?.steps || []).map(s => ({
    value: s.id,
    label: `${s.title}${s.target ? ' · ' + s.target.slice(0, 24) : ''}`,
  })),
])

const diffArtifacts = computed<AgentRunArtifact[]>(() => {
  const list = activeRun.value?.artifacts || []
  return list.filter(a => a.kind === 'diff' || Boolean(a.diff_text) || Boolean(a.after_content))
})

const artifactOptions = computed<UiSelectOption<string>[]>(() =>
  diffArtifacts.value.map(a => ({
    value: a.id,
    label: `${a.path || a.title} (v${a.version})`,
  })),
)

const activeArtifact = computed<AgentRunArtifact | null>(() => {
  const list = diffArtifacts.value
  if (!list.length) return null
  if (selectedArtifactId.value) {
    const found = list.find(a => a.id === selectedArtifactId.value)
    if (found) return found
  }
  if (selectedStepId.value) {
    const byStep = list.find(a => a.step_id === selectedStepId.value)
    if (byStep) return byStep
  }
  return list[0] || null
})

const activeStep = computed<AgentStep | null>(() => {
  if (!activeRun.value || !selectedStepId.value) return null
  return activeRun.value.steps.find(s => s.id === selectedStepId.value) || null
})

interface DiffRow {
  kind: 'meta' | 'hunk' | 'add' | 'del' | 'ctx'
  oldNum: string
  newNum: string
  text: string
}

const parsedDiffRows = computed<DiffRow[]>(() => {
  const text = activeArtifact.value?.diff_text || ''
  if (!text) return []
  const rows: DiffRow[] = []
  let oldLine = 0
  let newLine = 0
  for (const raw of text.split(/\r?\n/)) {
    if (raw.startsWith('---') || raw.startsWith('+++')) {
      rows.push({ kind: 'meta', oldNum: '', newNum: '', text: raw })
      continue
    }
    const hunk = raw.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/)
    if (hunk) {
      oldLine = Number(hunk[1])
      newLine = Number(hunk[2])
      rows.push({ kind: 'hunk', oldNum: '…', newNum: '…', text: raw })
      continue
    }
    if (raw.startsWith('+')) {
      rows.push({ kind: 'add', oldNum: '', newNum: String(newLine++), text: raw.slice(1) })
    } else if (raw.startsWith('-')) {
      rows.push({ kind: 'del', oldNum: String(oldLine++), newNum: '', text: raw.slice(1) })
    } else {
      const content = raw.startsWith(' ') ? raw.slice(1) : raw
      if (oldLine || newLine || content) {
        rows.push({
          kind: 'ctx',
          oldNum: oldLine ? String(oldLine++) : '',
          newNum: newLine ? String(newLine++) : '',
          text: content,
        })
      }
    }
  }
  return rows
})

function stateLabel(state: string): string {
  const map: Record<string, [string, string]> = {
    queued: ['排队中', 'Queued'],
    planning: ['规划中', 'Planning'],
    running: ['执行中', 'Running'],
    verifying: ['验证中', 'Verifying'],
    waiting_input: ['待补充', 'Waiting input'],
    waiting_approval: ['待授权', 'Waiting approval'],
    waiting_job: ['等待外部作业', 'Waiting job'],
    pausing: ['暂停中', 'Pausing'],
    paused: ['已暂停', 'Paused'],
    cancelling: ['停止中', 'Stopping'],
    cancelled: ['已停止', 'Stopped'],
    succeeded: ['已完成', 'Succeeded'],
    partial: ['部分完成', 'Partial'],
    failed: ['失败', 'Failed'],
  }
  const pair = map[state]
  return pair ? bi(pair[0], pair[1]) : state
}

function statePillClass(state: string): string {
  if (state === 'succeeded') return 'ui-pill-success'
  if (state === 'failed') return 'ui-pill-danger'
  if (state === 'partial' || state === 'waiting_approval' || state === 'waiting_input') return 'ui-pill-warning'
  if (state === 'running' || state === 'planning' || state === 'verifying') return 'ui-pill-accent'
  return 'ui-pill-neutral'
}

function formatDuration(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(2)} s`
}

function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  try {
    return new Intl.DateTimeFormat(intlLocale.value, {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    }).format(new Date(iso))
  } catch {
    return iso
  }
}

async function loadRun(runId: string) {
  if (!runId) return
  error.value = ''
  try {
    const snap = await runsApi.get(runId)
    fetchedRun.value = snap
    agentRuns.upsertSnapshot(snap)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('无法加载运行详情。', 'Unable to load run details.')
  }
}

async function copyText(content: string, label: string) {
  try {
    await navigator.clipboard.writeText(content)
    toast.value = label
  } catch {
    error.value = bi('剪贴板不可用，请手动复制。', 'Clipboard unavailable.')
  }
}

watch(() => props.runId, (next) => {
  if (next) selectedRunId.value = next
})
watch(() => props.stepId, (next) => {
  selectedStepId.value = next || ''
})
watch(() => props.artifactId, (next) => {
  if (next) selectedArtifactId.value = next
})

watch(
  () => activeRun.value?.id,
  (id) => {
    if (id) void loadRun(id)
  },
  { immediate: true },
)
</script>

<template>
  <div class="run-inspector">
    <StatusNotice v-model:message="error" />
    <SuccessToast v-model:message="toast" />

    <div v-if="runOptions.length > 1" class="run-inspector-toolbar">
      <UiSelect
        v-model="selectedRunId"
        :options="runOptions"
        variant="compact"
        :aria-label="bi('选择任务运行', 'Select run')"
      />
    </div>

    <p v-if="!activeRun" class="ui-empty-inline">
      {{ bi('当前会话尚无持久化任务运行记录。', 'No persistent run records for this conversation yet.') }}
    </p>

    <template v-else-if="mode === 'diff'">
      <div class="run-diff-header">
        <UiSelect
          v-if="artifactOptions.length > 1"
          v-model="selectedArtifactId"
          :options="artifactOptions"
          variant="compact"
          :aria-label="bi('选择差异产物', 'Select diff artifact')"
        />
        <div v-else-if="activeArtifact" class="run-diff-title">
          <span class="ui-pill ui-pill-mono">{{ activeArtifact.path || activeArtifact.title }}</span>
          <span class="ui-pill ui-pill-neutral">v{{ activeArtifact.version }}</span>
        </div>

        <div v-if="activeArtifact" class="run-diff-controls">
          <div class="ui-segmented" role="tablist">
            <button
              type="button"
              role="tab"
              :aria-selected="diffViewTab === 'diff'"
              @click="diffViewTab = 'diff'"
            >
{{ bi('差异', 'Diff') }}
</button>
            <button
              type="button"
              role="tab"
              :aria-selected="diffViewTab === 'full'"
              @click="diffViewTab = 'full'"
            >
{{ bi('完整内容', 'Full') }}
</button>
          </div>
          <button
            type="button"
            class="run-mini-btn"
            @click="copyText(diffViewTab === 'diff' ? (activeArtifact.diff_text || '') : (activeArtifact.after_content || ''), bi('已复制到剪贴板', 'Copied'))"
          >
{{ bi('复制', 'Copy') }}
</button>
        </div>
      </div>

      <p v-if="!activeArtifact" class="ui-empty-inline">
        {{ bi('本次运行未产生文件或脚本差异。', 'No file or script diffs recorded for this run.') }}
      </p>

      <template v-else>
        <div class="ui-pill-list run-diff-meta">
          <span class="ui-pill ui-pill-success">+{{ activeArtifact.added_lines }}</span>
          <span class="ui-pill ui-pill-danger">−{{ activeArtifact.removed_lines }}</span>
          <span v-if="activeArtifact.sha256" class="ui-pill ui-pill-mono">sha256:{{ activeArtifact.sha256.slice(0, 12) }}</span>
          <span class="ui-pill ui-pill-neutral">{{ activeArtifact.size_bytes.toLocaleString(intlLocale) }} B</span>
        </div>

        <div v-if="diffViewTab === 'diff' && parsedDiffRows.length" class="diff-table-wrap">
          <table class="diff-table">
            <tbody>
              <tr v-for="(row, idx) in parsedDiffRows" :key="idx" :class="'diff-row-' + row.kind">
                <td class="diff-num">{{ row.oldNum }}</td>
                <td class="diff-num">{{ row.newNum }}</td>
                <td class="diff-sign">
                  <template v-if="row.kind === 'add'">+</template>
                  <template v-else-if="row.kind === 'del'">−</template>
                </td>
                <td class="diff-code">{{ row.text }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <pre v-else class="diff-full-code"><code>{{ activeArtifact.after_content || activeArtifact.diff_text || '' }}</code></pre>
      </template>
    </template>

    <template v-else>
      <section class="ui-card run-summary-card">
        <div class="ui-pill-list">
          <span class="ui-pill" :class="statePillClass(activeRun.state)">{{ stateLabel(activeRun.state) }}</span>
          <span class="ui-pill ui-pill-neutral">{{ activeRun.mode }}</span>
          <span class="ui-pill ui-pill-mono">{{ activeRun.id.slice(0, 8) }}</span>
          <span class="ui-pill ui-pill-neutral">
            {{ bi(`步骤 ${activeRun.completed_step_count}/${activeRun.step_count}`, `Steps ${activeRun.completed_step_count}/${activeRun.step_count}`) }}
          </span>
          <span v-if="activeRun.usage?.total_tokens != null" class="ui-pill ui-pill-neutral">
            {{ activeRun.usage.total_tokens.toLocaleString(intlLocale) }} tokens
          </span>
        </div>
        <p class="run-goal-text">{{ activeRun.goal }}</p>
        <p v-if="activeRun.error_message" class="run-error-inline">{{ publicFailureLabel(activeRun.error_code, '', bi) }}</p>
      </section>

      <section class="ui-card run-section-card">
        <div class="run-section-head">
          <h4>{{ bi('步骤与尝试历史', 'Steps & attempts') }}</h4>
          <UiSelect
            v-if="stepFilterOptions.length > 1"
            v-model="selectedStepId"
            :options="stepFilterOptions"
            variant="compact"
            :aria-label="bi('按步骤筛选', 'Filter by step')"
          />
        </div>
        <p v-if="!activeRun.steps.length" class="ui-empty-inline">
          {{ bi('本次运行未调用外部工具或代码步骤。', 'No tool or code steps recorded in this run.') }}
        </p>
        <div v-else class="run-steps-stack">
          <div
            v-for="step in (activeStep ? [activeStep] : activeRun.steps)"
            :key="step.id"
            class="run-step-box"
          >
            <div class="run-step-box-head">
              <strong>{{ systemActionLabel(step.action) || step.title }}</strong>
              <span v-if="step.target" class="run-step-box-target">{{ step.target }}</span>
              <span class="ui-pill ui-pill-neutral">{{ formatDuration(step.duration_ms) }}</span>
            </div>
            <p v-if="step.status === 'failed' || step.result_summary" class="run-step-box-summary">{{ step.status === 'failed' ? publicFailureLabel(step.error_code, step.action, bi) : step.result_summary }}</p>
            <div v-if="step.attempts?.length" class="run-attempts-list">
              <div v-for="att in step.attempts" :key="att.id" class="run-attempt-row">
                <span class="ui-pill ui-pill-mono">#{{ att.attempt }}</span>
                <span class="ui-pill ui-pill-neutral">{{ att.status }}</span>
                <span class="muted small">{{ formatTime(att.started_at) }}</span>
                <span v-if="att.retry_reason" class="muted small">{{ bi('正在重试', 'Retrying') }}</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section v-if="activeRun.artifacts.length" class="ui-card run-section-card">
        <div class="run-section-head">
          <h4>{{ bi('关联产物与差异', 'Artifacts & diffs') }}</h4>
        </div>
        <ul class="run-artifacts-list">
          <li v-for="art in activeRun.artifacts" :key="art.id" class="run-artifact-row">
            <div class="run-artifact-info">
              <span class="ui-pill ui-pill-mono">{{ art.kind }}</span>
              <strong>{{ art.path || art.title }}</strong>
              <span v-if="art.added_lines || art.removed_lines" class="run-artifact-stat">
                <span class="diff-add">+{{ art.added_lines }}</span>
                <span class="diff-del">−{{ art.removed_lines }}</span>
              </span>
            </div>
            <button
              v-if="art.diff_text || art.after_content"
              type="button"
              class="run-mini-btn"
              @click="emit('select-mode', { mode: 'diff', runId: activeRun.id, artifactId: art.id, stepId: art.step_id || undefined })"
            >
{{ bi('查看差异', 'Open diff') }}
</button>
          </li>
        </ul>
      </section>
    </template>
  </div>
</template>

<style scoped>
.run-inspector {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.run-inspector-toolbar,
.run-diff-header,
.run-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.run-section-head h4 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}
.run-summary-card,
.run-section-card {
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.run-goal-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--ink);
  word-break: break-word;
}
.run-error-inline {
  margin: 0;
  font-size: 12.5px;
  color: var(--danger);
}
.run-steps-stack {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.run-step-box {
  padding: 8px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.run-step-box-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12.5px;
}
.run-step-box-target {
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 11.5px;
  word-break: break-all;
}
.run-step-box-summary {
  margin: 0;
  font-size: 12.5px;
  color: var(--muted);
}
.run-attempts-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.run-attempt-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 11.5px;
}
.run-artifacts-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.run-artifact-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
}
.run-artifact-info {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12.5px;
  min-width: 0;
}
.run-artifact-stat {
  display: inline-flex;
  gap: 4px;
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
}
.diff-add { color: var(--success); font-weight: 600; }
.diff-del { color: var(--danger); font-weight: 600; }
.run-log-tools {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.run-log-search {
  width: 150px;
  min-height: 30px;
  height: 30px;
  padding: 2px 8px;
  font-size: 12px;
}
.run-logs-box {
  max-height: 280px;
  overflow: auto;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  background: var(--paper);
  font-family: var(--font-mono);
  font-size: 11.5px;
  line-height: 1.55;
}
.run-log-line {
  display: grid;
  grid-template-columns: 36px 52px minmax(0, 1fr);
  gap: 6px;
  padding: 4px 8px;
  border-bottom: 1px solid var(--line);
}
.run-log-line:last-child {
  border-bottom: 0;
}
.run-log-line.stream-stderr {
  background: var(--danger-soft);
  color: var(--danger);
}
.run-log-seq {
  color: var(--muted);
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.run-log-stream {
  color: var(--muted);
  font-size: 11px;
}
.run-log-content {
  white-space: pre-wrap;
  word-break: break-word;
}
.run-logs-more {
  display: flex;
  justify-content: center;
}
.run-diff-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.run-diff-controls {
  display: flex;
  align-items: center;
  gap: 8px;
}
.run-diff-meta {
  font-variant-numeric: tabular-nums;
}
.diff-table-wrap {
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  overflow: auto;
  max-height: 520px;
  background: var(--paper);
}
.diff-table {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--font-mono);
  font-size: 11.5px;
  line-height: 1.55;
}
.diff-table td {
  padding: 1px 6px;
  vertical-align: top;
}
.diff-num {
  width: 34px;
  text-align: right;
  color: var(--muted);
  user-select: none;
  font-variant-numeric: tabular-nums;
  border-right: 1px solid var(--line);
}
.diff-sign {
  width: 16px;
  text-align: center;
  user-select: none;
  font-weight: 700;
}
.diff-code {
  white-space: pre-wrap;
  word-break: break-word;
}
.diff-row-add {
  background: var(--success-soft);
  color: var(--ink);
}
.diff-row-add .diff-sign { color: var(--success); }
.diff-row-del {
  background: var(--danger-soft);
  color: var(--ink);
}
.diff-row-del .diff-sign { color: var(--danger); }
.diff-row-hunk,
.diff-row-meta {
  background: var(--surface-subtle);
  color: var(--muted);
}
.diff-full-code {
  margin: 0;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  background: var(--paper);
  max-height: 520px;
  overflow: auto;
  font-family: var(--font-mono);
  font-size: 11.5px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
}
.run-mini-btn {
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  border-radius: var(--radius-control);
  padding: 3px 10px;
  min-height: 28px;
  font-size: 12px;
  font-weight: 550;
  cursor: pointer;
}
.run-mini-btn:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}
</style>
