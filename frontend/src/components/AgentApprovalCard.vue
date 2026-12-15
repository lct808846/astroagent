<script setup lang="ts">
import { computed, ref } from 'vue'
import { useAgentRuns } from '../stores/agentRuns'
import { useI18n } from '../stores/locale'
import type { AgentApprovalRecord } from '../types'

const props = defineProps<{
  approval: AgentApprovalRecord
}>()

const { bi, intlLocale } = useI18n()
const agentRuns = useAgentRuns()
const busy = ref(false)
const rejectReason = ref('')
const showRejectNote = ref(false)

const isPending = computed(() => props.approval.status === 'pending')
const argsPreview = computed(() => {
  const args = props.approval.sanitized_arguments
  if (!args || !Object.keys(args).length) return ''
  try {
    return JSON.stringify(args, null, 2)
  } catch {
    return ''
  }
})

const expiryLabel = computed(() => {
  try {
    return new Intl.DateTimeFormat(intlLocale.value, {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    }).format(new Date(props.approval.expires_at))
  } catch {
    return props.approval.expires_at
  }
})

async function handleDecision(decision: 'approve' | 'reject') {
  if (busy.value || !isPending.value) return
  busy.value = true
  try {
    await agentRuns.decideApproval(
      props.approval.run_id,
      props.approval.id,
      decision,
      decision === 'reject' && rejectReason.value.trim() ? rejectReason.value.trim() : undefined,
    )
    showRejectNote.value = false
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="approval-card" :class="'is-' + approval.status" role="region" :aria-label="bi('待授权操作', 'Approval required')">
    <div class="approval-head">
      <div class="approval-title-group">
        <span
          class="ui-pill"
          :class="approval.status === 'pending' ? 'ui-pill-warning' : approval.status === 'approved' ? 'ui-pill-success' : 'ui-pill-neutral'"
        >
          <template v-if="approval.status === 'pending'">{{ bi('待授权', 'Approval needed') }}</template>
          <template v-else-if="approval.status === 'approved'">{{ bi('已批准', 'Approved') }}</template>
          <template v-else-if="approval.status === 'rejected'">{{ bi('已拒绝', 'Rejected') }}</template>
          <template v-else-if="approval.status === 'expired'">{{ bi('已过期', 'Expired') }}</template>
          <template v-else>{{ bi('已失效', 'Superseded') }}</template>
        </span>
        <strong>{{ approval.tool_name }}</strong>
        <span v-if="approval.target" class="approval-target">{{ approval.target }}</span>
      </div>
      <span v-if="isPending" class="approval-expiry">{{ bi(`有效期至 ${expiryLabel}`, `Expires ${expiryLabel}`) }}</span>
    </div>

    <p v-if="approval.summary" class="approval-summary">{{ approval.summary }}</p>

    <div class="ui-pill-list approval-meta">
      <span v-if="approval.data_scope" class="ui-pill ui-pill-neutral">{{ bi('范围：', 'Scope: ') }}{{ approval.data_scope }}</span>
      <span v-if="approval.estimated_cost" class="ui-pill ui-pill-neutral">{{ bi('开销：', 'Cost: ') }}{{ approval.estimated_cost }}</span>
      <span v-if="approval.arguments_sha256" class="ui-pill ui-pill-mono">sha256:{{ approval.arguments_sha256.slice(0, 10) }}</span>
    </div>

    <p v-if="approval.consequences" class="approval-consequences">{{ approval.consequences }}</p>

    <details v-if="argsPreview" class="approval-args">
      <summary>{{ bi('核对脱敏参数', 'Inspect sanitized arguments') }}</summary>
      <pre><code>{{ argsPreview }}</code></pre>
    </details>

    <div v-if="isPending" class="approval-actions">
      <input
        v-if="showRejectNote"
        v-model="rejectReason"
        type="text"
        maxlength="240"
        class="approval-reject-input"
        :placeholder="bi('可选：说明拒绝原因或替代限制…', 'Optional: reason or alternative constraint…')"
      />
      <div class="approval-buttons">
        <button
          type="button"
          class="button-secondary"
          :disabled="busy"
          @click="showRejectNote ? handleDecision('reject') : (showRejectNote = true)"
        >
{{ showRejectNote ? bi('确认拒绝', 'Confirm reject') : bi('拒绝', 'Reject') }}
</button>
        <button
          type="button"
          class="button-primary"
          :disabled="busy"
          @click="handleDecision('approve')"
        >
{{ busy ? bi('提交中…', 'Submitting…') : bi('批准并执行此步骤', 'Approve & run step') }}
</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.approval-card {
  padding: 12px 14px;
  border-radius: var(--radius-card);
  border: 1px solid color-mix(in srgb, var(--warning) 44%, var(--line));
  background: color-mix(in srgb, var(--warning-soft) 45%, var(--surface-card));
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.approval-card.is-approved {
  border-color: color-mix(in srgb, var(--success) 38%, var(--line));
  background: color-mix(in srgb, var(--success-soft) 28%, var(--surface-card));
}
.approval-card.is-rejected,
.approval-card.is-expired,
.approval-card.is-superseded {
  border-color: var(--line);
  background: var(--surface-subtle);
}
.approval-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.approval-title-group {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13px;
}
.approval-target {
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 11.5px;
}
.approval-expiry {
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.approval-summary,
.approval-consequences {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--ink);
}
.approval-consequences {
  color: var(--muted);
}
.approval-args summary {
  cursor: pointer;
  font-size: 12px;
  color: var(--accent);
}
.approval-args pre {
  margin: 6px 0 0;
  padding: 8px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--paper);
  max-height: 180px;
  overflow: auto;
  font-family: var(--font-mono);
  font-size: 11.5px;
}
.approval-actions {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 4px;
}
.approval-reject-input {
  width: 100%;
  min-height: 34px;
  font-size: 12.5px;
}
.approval-buttons {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}
</style>
