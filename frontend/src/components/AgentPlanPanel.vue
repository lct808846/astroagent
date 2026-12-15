<script setup lang="ts">
import { computed, ref } from 'vue'
import { useAgentRuns } from '../stores/agentRuns'
import { useI18n } from '../stores/locale'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'
import type { AgentRunSnapshot } from '../types'

const props = defineProps<{
  conversationId?: string
  runId?: string
}>()

const emit = defineEmits<{
  'plan-approved': [runId: string]
  'inspect-run': [payload: { runId: string; stepId?: string }]
}>()

const { bi } = useI18n()
const agentRuns = useAgentRuns()

const selectedRunId = ref(props.runId || '')
const steeringText = ref('')
const busy = ref(false)
const toast = ref('')

const conversationRuns = computed(() =>
  props.conversationId ? agentRuns.runsForConversation(props.conversationId).map(r => r.snapshot) : [],
)

const runOptions = computed<UiSelectOption<string>[]>(() =>
  conversationRuns.value.map((r, idx) => ({
    value: r.id,
    label: `#${idx + 1} · v${r.plan_version} · ${r.goal.slice(0, 26)}${r.goal.length > 26 ? '…' : ''}`,
  })),
)

const activeRun = computed<AgentRunSnapshot | null>(() => {
  const id = selectedRunId.value || props.runId || conversationRuns.value[conversationRuns.value.length - 1]?.id || ''
  if (!id) return null
  return agentRuns.runsById[id]?.snapshot || conversationRuns.value.find(r => r.id === id) || null
})

const canApprovePlan = computed(() =>
  Boolean(activeRun.value && activeRun.value.mode === 'plan' && activeRun.value.state === 'waiting_approval'),
)

async function handleApprovePlan() {
  if (!activeRun.value || busy.value) return
  busy.value = true
  try {
    await agentRuns.approvePlan(activeRun.value.id)
    toast.value = bi('计划已批准，正在启动执行。', 'Plan approved and execution started.')
    emit('plan-approved', activeRun.value.id)
  } finally {
    busy.value = false
  }
}

async function handleSubmitConstraint() {
  const text = steeringText.value.trim()
  if (!activeRun.value || !text || busy.value) return
  busy.value = true
  try {
    const ok = await agentRuns.supplementRun(activeRun.value.id, text)
    if (ok) {
      steeringText.value = ''
      toast.value = bi('已更新任务计划与约束。', 'Plan and constraints updated.')
    }
  } finally {
    busy.value = false
  }
}

function stepStatusLabel(status: string): string {
  const map: Record<string, [string, string]> = {
    pending: ['待执行', 'Pending'],
    running: ['执行中', 'Running'],
    waiting_approval: ['待授权', 'Waiting approval'],
    waiting_job: ['等待作业', 'Waiting job'],
    completed: ['已完成', 'Completed'],
    failed: ['失败', 'Failed'],
    stale: ['待复核', 'Needs review'],
    skipped: ['已跳过', 'Skipped'],
    cancelled: ['已取消', 'Cancelled'],
  }
  const pair = map[status]
  return pair ? bi(pair[0], pair[1]) : status
}

function stepStatusClass(status: string): string {
  if (status === 'completed') return 'ui-pill-success'
  if (status === 'failed') return 'ui-pill-danger'
  if (status === 'stale' || status === 'waiting_approval' || status === 'waiting_job') return 'ui-pill-warning'
  if (status === 'running') return 'ui-pill-accent'
  return 'ui-pill-neutral'
}
</script>

<template>
  <div class="plan-panel">
    <StatusNotice v-model:message="agentRuns.error" />
    <SuccessToast v-model:message="toast" />

    <div v-if="runOptions.length > 1" class="plan-toolbar">
      <UiSelect
        v-model="selectedRunId"
        :options="runOptions"
        variant="compact"
        :aria-label="bi('选择任务计划', 'Select run plan')"
      />
    </div>

    <p v-if="!activeRun || !activeRun.plan" class="ui-empty-inline">
      {{ activeRun?.state === 'planning' ? bi('正在制定计划…', 'Planning…') : bi('当前任务暂无分步计划。', 'No step-by-step plan for this task.') }}
    </p>

    <template v-else>
      <section class="ui-card plan-card">
        <div class="plan-card-head">
          <div class="ui-pill-list">
            <span class="ui-pill ui-pill-accent">{{ bi(`计划 v${activeRun.plan.version}`, `Plan v${activeRun.plan.version}`) }}</span>
            <span class="ui-pill ui-pill-neutral">{{ bi(`约束 v${activeRun.constraint_version}`, `Constraints v${activeRun.constraint_version}`) }}</span>
            <span class="ui-pill ui-pill-neutral">{{ activeRun.mode }}</span>
          </div>
          <button
            v-if="canApprovePlan"
            type="button"
            class="button-primary plan-approve-btn"
            :disabled="busy"
            @click="handleApprovePlan"
          >
{{ busy ? bi('启动中…', 'Starting…') : bi('批准计划并开始执行', 'Approve & execute plan') }}
</button>
        </div>
        <p class="plan-summary">{{ activeRun.plan.summary }}</p>

        <div v-if="activeRun.constraints.length" class="plan-block">
          <h5>{{ bi('有效约束与禁令', 'Active constraints') }}</h5>
          <ul class="plan-constraints-list">
            <li v-for="(c, idx) in activeRun.constraints" :key="idx">
              <span class="ui-pill ui-pill-warning">{{ c }}</span>
            </li>
          </ul>
        </div>

        <div v-if="activeRun.plan.deliverables.length" class="plan-block">
          <h5>{{ bi('预期交付清单', 'Expected deliverables') }}</h5>
          <ul class="plan-deliverables">
            <li v-for="(item, idx) in activeRun.plan.deliverables" :key="idx">{{ item }}</li>
          </ul>
        </div>
      </section>

      <section class="ui-card plan-card">
        <div class="plan-card-head">
          <h4>{{ bi('执行步骤', 'Planned steps') }}</h4>
          <button
            type="button"
            class="plan-link-btn"
            @click="emit('inspect-run', { runId: activeRun.id })"
          >
{{ bi('查看执行日志 →', 'Open run logs →') }}
</button>
        </div>
        <ol class="plan-steps">
          <li v-for="(step, idx) in activeRun.plan.steps" :key="step.id" class="plan-step-row">
            <div class="plan-step-top">
              <span class="plan-step-idx">{{ idx + 1 }}</span>
              <strong>{{ step.title }}</strong>
              <span class="ui-pill" :class="stepStatusClass(step.status)">{{ stepStatusLabel(step.status) }}</span>
            </div>
            <p v-if="step.expected_output" class="plan-step-output">{{ step.expected_output }}</p>
            <div v-if="step.depends_on?.length" class="plan-step-deps">
              <span class="muted small">{{ bi('依赖：', 'Depends on: ') }}</span>
              <span v-for="dep in step.depends_on" :key="dep" class="ui-pill ui-pill-mono">{{ dep }}</span>
            </div>
          </li>
        </ol>
      </section>

      <section class="ui-card plan-card">
        <h4>{{ bi('补充限制或修订计划', 'Add constraint / revise plan') }}</h4>
        <div class="plan-steer-row">
          <input
            v-model="steeringText"
            type="text"
            maxlength="400"
            :placeholder="bi('例如：只保留有观测依据的参数', 'e.g. Keep only observation-backed parameters')"
            @keydown.enter.prevent="handleSubmitConstraint"
          />
          <button
            type="button"
            class="button-secondary"
            :disabled="busy || !steeringText.trim()"
            @click="handleSubmitConstraint"
          >
{{ bi('保存修订', 'Apply revision') }}
</button>
        </div>
      </section>

      <section v-if="activeRun.plan_revisions?.length" class="ui-card plan-card">
        <h4>{{ bi('计划修订记录', 'Plan revisions') }}</h4>
        <ul class="plan-revisions">
          <li v-for="(rev, idx) in activeRun.plan_revisions" :key="idx" class="plan-rev-row">
            <span class="ui-pill ui-pill-mono">v{{ rev.previous_version }} → v{{ rev.version }}</span>
            <span>{{ rev.added_constraint || bi('根据执行结果调整后续步骤', 'Next steps revised from results') }}</span>
            <span v-if="Array.isArray(rev.stale_step_ids) && rev.stale_step_ids.length" class="ui-pill ui-pill-warning">
              {{ bi(`${rev.stale_step_ids.length} 步待复核`, `${rev.stale_step_ids.length} step(s) marked stale`) }}
            </span>
          </li>
        </ul>
      </section>

      <section v-if="activeRun.frozen_settings?.length" class="ui-card plan-card">
        <h4>{{ bi('任务冻结设置对照', 'Frozen settings audit') }}</h4>
        <div class="plan-settings-wrap">
          <table class="plan-settings-table">
            <thead>
              <tr>
                <th>{{ bi('设置项', 'Setting') }}</th>
                <th>{{ bi('请求值', 'Requested') }}</th>
                <th>{{ bi('实际值', 'Actual') }}</th>
                <th>{{ bi('说明', 'Note') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in activeRun.frozen_settings" :key="item.key">
                <td><code>{{ item.key }}</code></td>
                <td>{{ item.requested }}</td>
                <td>{{ item.actual }}</td>
                <td>{{ item.diff_reason || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.plan-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.plan-toolbar,
.plan-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.plan-card {
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.plan-card h4,
.plan-card h5 {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
}
.plan-card h5 {
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 4px;
}
.plan-summary {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--ink);
}
.plan-approve-btn {
  min-height: 32px;
  padding: 4px 14px;
  font-size: 12.5px;
}
.plan-link-btn {
  border: 0;
  background: transparent;
  box-shadow: none;
  color: var(--accent);
  font-size: 12px;
  font-weight: 550;
  cursor: pointer;
}
.plan-constraints-list,
.plan-deliverables,
.plan-revisions {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.plan-deliverables {
  list-style: disc;
  padding-left: 18px;
  font-size: 12.5px;
  color: var(--ink);
}
.plan-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.plan-step-row {
  padding: 8px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.plan-step-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12.5px;
}
.plan-step-idx {
  width: 20px;
  height: 20px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  display: inline-grid;
  place-items: center;
  font-size: 11px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.plan-step-output {
  margin: 0;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.5;
}
.plan-step-deps {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.plan-steer-row {
  display: flex;
  gap: 8px;
}
.plan-steer-row input {
  flex: 1 1 auto;
  min-width: 0;
}
.plan-rev-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12.5px;
}
.plan-settings-wrap {
  overflow: auto;
}
.plan-settings-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.plan-settings-table th,
.plan-settings-table td {
  padding: 6px 8px;
  border-bottom: 1px solid var(--line);
  text-align: left;
}
.plan-settings-table th {
  color: var(--muted);
  font-weight: 600;
}
</style>
