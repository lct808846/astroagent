<script setup lang="ts">
import { computed } from 'vue'
import { identityUser } from '../identity-state'
import { useModels } from '../stores/models'
import type { RunSpan, RunTrace } from '../types'

const props = defineProps<{
  trace?: RunTrace | null
  traceStatus?: 'available' | 'unavailable' | 'not_recorded'
}>()

const emit = defineEmits<{
  'jump-result': [target: { type: string; batchIndex?: number; receiptId?: string; projectId?: string; catalogId?: string; catalogVersion?: string }]
}>()

const modelsStore = useModels()
const canConfigurePricing = computed(() => Boolean(identityUser.value?.admin))
const visible = computed(() => Boolean(props.trace) || props.traceStatus === 'unavailable')

function displayModelName(raw: string | null | undefined): string {
  if (!raw) return ''
  return modelsStore.labelFor(raw)
}

function formatDuration(ms: number | null | undefined) {
  if (ms == null || !Number.isFinite(ms)) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(2)} s`
}

function statusLabel(status: RunSpan['status'] | RunTrace['status']) {
  if (status === 'ok') return '成功'
  if (status === 'partial') return '部分完成'
  if (status === 'not_found') return '无匹配'
  if (status === 'error') return '失败'
  if (status === 'running') return '运行中'
  if (status === 'queued') return '排队中'
  if (status === 'cancelled') return '已取消'
  if (status === 'interrupted') return '已中断'
  return '已跳过'
}

function statusClass(status: RunSpan['status'] | RunTrace['status']) {
  if (status === 'ok') return 'ui-pill-success'
  if (status === 'partial' || status === 'not_found') return 'ui-pill-warning'
  if (status === 'error' || status === 'interrupted') return 'ui-pill-danger'
  return 'ui-pill-neutral'
}

function transportLabel(transport: string | null | undefined) {
  if (transport === 'external_mcp') return '外部 MCP'
  if (transport === 'mcp') return 'MCP'
  if (transport === 'direct') return '直连'
  if (transport === 'internal') return '内置'
  return ''
}

const displaySkillTitle = computed(() => {
  const titles = props.trace?.skill_titles?.filter(Boolean) || []
  if (titles.length) return titles.join(' + ')
  return props.trace?.skill_title || ''
})

function categoryLabel(category: string | null | undefined) {
  const labels: Record<string, string> = {
    auth: '授权拒绝',
    authorization: '授权拒绝',
    validation: '参数校验',
    timeout: '超时',
    rate_limit: '限流',
    budget_exceeded: '调用预算上限',
    upstream: '上游服务异常',
    upstream_error: '上游服务异常',
    not_found: '无匹配',
    mcp_subprocess: 'MCP 子进程异常',
    mcp_protocol: 'MCP 协议异常',
    mcp_transport: 'MCP 传输异常',
    storage: '存储异常',
    internal: '内部异常',
    unknown: '未知异常',
  }
  return category && category !== 'none' ? (labels[category] || category) : ''
}

function jumpLabel(span: RunSpan) {
  const ref = span.result_ref
  if (!ref) return ''
  const kind = String(ref.type || '')
  if (kind === 'literature') return '查看天文文献 →'
  if (kind === 'ads') return '查看 ADS 结果 →'
  if (kind === 'gaia') return '查看 Gaia 结果 →'
  if (kind === 'vizier') return '查看 VizieR 结果 →'
  if (kind === 'simbad') return '查看 SIMBAD 结果 →'
  if (kind === 'compute') return '查看 N 体记录 →'
  if (kind === 'plot') return '查看绘图产物 →'
  if (kind === 'tables') return '打开数据分析 →'
  if (kind === 'catalog') return '打开星表版本 →'
  return ''
}

function triggerJump(span: RunSpan) {
  const ref = span.result_ref
  if (!ref) return
  const rawIndex = ref.index ?? ref.batch_index
  const parsedIndex = rawIndex !== undefined && rawIndex !== null && rawIndex !== '' ? Number(rawIndex) : NaN
  const batchIndex = Number.isInteger(parsedIndex) && parsedIndex >= 0 ? parsedIndex : undefined
  emit('jump-result', {
    type: String(ref.type || ''),
    batchIndex,
    receiptId: typeof ref.receipt_id === 'string' ? ref.receipt_id : undefined,
    projectId: typeof ref.project_id === 'string' ? ref.project_id : undefined,
    catalogId: typeof ref.catalog_id === 'string' ? ref.catalog_id : undefined,
    catalogVersion: typeof ref.version === 'string' ? ref.version : undefined,
  })
}

const tokenSummaryText = computed(() => {
  const usage = props.trace?.usage
  if (!usage) return '用量未报告'
  if (usage.total_tokens != null) {
    return `${usage.total_tokens.toLocaleString()} tokens`
  }
  if (usage.input_tokens != null || usage.output_tokens != null) {
    return `入 ${usage.input_tokens ?? '未知'} / 出 ${usage.output_tokens ?? '未知'}`
  }
  return '用量未报告'
})

const costSummaryText = computed(() => {
  const usage = props.trace?.usage
  if (!usage || usage.usage_source !== 'reported') return '未报告用量'
  if (usage.cost_status !== 'estimated' || usage.estimated_cost == null) {
    return '未配置单价'
  }
  const symbol = usage.currency === 'CNY' ? '¥' : usage.currency === 'USD' ? '$' : `${usage.currency || 'USD'} `
  const digits = usage.estimated_cost < 0.01 ? 5 : usage.estimated_cost < 1 ? 4 : 3
  const version = usage.pricing_version ? `（${usage.pricing_version}）` : ''
  return `${symbol}${usage.estimated_cost.toFixed(digits)}${version}`
})

const needsPricingConfig = computed(() => {
  const usage = props.trace?.usage
  return Boolean(usage && usage.usage_source === 'reported' && usage.cost_status !== 'estimated')
})

const traceSpans = computed(() => props.trace?.spans || [])

const memoryCtx = computed(() => props.trace?.memory_context || null)
const hasMemoryActivity = computed(() => {
  const ctx = memoryCtx.value
  if (!ctx) return false
  return Boolean(
    ctx.memory_count ||
    ctx.history_count ||
    ctx.summary_covered_count ||
    (ctx.degraded_reasons && ctx.degraded_reasons.length),
  )
})

function retrievalModeLabel(mode?: string | null) {
  if (mode === 'hybrid') return '混合检索（词法 + 向量）'
  if (mode === 'lexical_fallback') return '词法降级检索'
  if (mode === 'lexical') return '词法检索'
  return '未启用'
}

function degradedReasonLabel(code: string) {
  const labels: Record<string, string> = {
    memory_vector_index_empty: '记忆向量未索引，已回退词法',
    memory_semantic_unavailable: '语义检索不可用，已回退词法',
    rag_model_not_configured: '未配置本地嵌入模型，已回退词法',
    rag_model_identity_invalid: '嵌入模型核验未通过，已回退词法',
    history_budget_pruned: '部分历史片段已按预算裁剪',
    memory_budget_pruned: '部分低相关记忆已按预算裁剪',
    summary_budget_exceeded: '摘要超出上下文预算，已回退原窗口',
    summary_generation_failed: '摘要生成未完成，已回退原窗口',
    memory_retrieval_failed: '记忆检索异常，已跳过',
    history_retrieval_failed: '跨会话历史检索异常，已跳过',
  }
  return labels[code] || code
}

const hasErrorSpan = computed(() =>
  Boolean(props.trace?.status === 'error' || traceSpans.value.some(span => span.status === 'error')),
)
</script>

<template>
  <details v-if="visible" class="turn-trace-panel">
    <summary class="turn-trace-summary">
      <span class="turn-trace-summary-left">
        <span class="turn-trace-dot" :class="{ 'is-error': hasErrorSpan, 'is-muted': !trace }" aria-hidden="true" />
        <strong class="turn-trace-label">运行追踪</strong>
        <template v-if="trace">
          <span class="turn-trace-inline-meta">
            <span class="turn-trace-mono">{{ formatDuration(trace.duration_ms) }}</span>
            <span class="turn-trace-sep" aria-hidden="true">·</span>
            <span>{{ traceSpans.length }} 阶段</span>
            <template v-if="displaySkillTitle">
              <span class="turn-trace-sep" aria-hidden="true">·</span>
              <span class="turn-trace-transport is-mcp">
                {{ displaySkillTitle }}<template v-if="trace.skill_version && !(trace.skill_titles && trace.skill_titles.length > 1)"> v{{ trace.skill_version }}</template>
              </span>
            </template>
            <template v-if="trace.astronomy_transport">
              <span class="turn-trace-sep" aria-hidden="true">·</span>
              <span class="turn-trace-transport" :class="{ 'is-mcp': trace.astronomy_transport === 'mcp' }">
                {{ transportLabel(trace.astronomy_transport) }}
              </span>
            </template>
            <template v-if="hasMemoryActivity && memoryCtx">
              <span class="turn-trace-sep" aria-hidden="true">·</span>
              <span class="turn-trace-transport">
                <template v-if="memoryCtx.memory_count">记忆 {{ memoryCtx.memory_count }}</template>
                <template v-if="memoryCtx.memory_count && (memoryCtx.history_count || memoryCtx.summary_covered_count)"> / </template>
                <template v-if="memoryCtx.history_count">历史 {{ memoryCtx.history_count }}</template>
                <template v-if="memoryCtx.history_count && memoryCtx.summary_covered_count"> / </template>
                <template v-if="memoryCtx.summary_covered_count">摘要 {{ memoryCtx.summary_covered_count }} 轮</template>
                <template v-if="!memoryCtx.memory_count && !memoryCtx.history_count && !memoryCtx.summary_covered_count">记忆降级</template>
              </span>
            </template>
            <template v-if="trace.usage?.usage_source === 'reported'">
              <span class="turn-trace-sep" aria-hidden="true">·</span>
              <span class="turn-trace-mono">{{ tokenSummaryText }}</span>
            </template>
          </span>
          <span v-if="trace.status !== 'ok'" class="ui-pill" :class="statusClass(trace.status)">
            {{ statusLabel(trace.status) }}
          </span>
        </template>
        <span v-else class="small muted">追踪记录已过期或不可用</span>
      </span>
      <span class="turn-trace-chevron" aria-hidden="true">
        <span>详情</span>
        <svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6" /></svg>
      </span>
    </summary>

    <div v-if="trace" class="turn-trace-body">
      <div class="turn-trace-overview">
        <span>追踪编号 <code>{{ trace.trace_id.slice(0, 8) }}</code></span>
        <span v-if="trace.skill_id || displaySkillTitle">
          技能 <b>{{ displaySkillTitle || trace.skill_id }}</b>
          <template v-if="trace.skill_version && !(trace.skill_titles && trace.skill_titles.length > 1)"> <code>v{{ trace.skill_version }}</code></template>
        </span>
        <span v-if="trace.tool_manifest_sha256">
          工具目录摘要 <code>{{ trace.tool_manifest_sha256.slice(0, 10) }}</code>
        </span>
        <span>
          Token 用量：
          <template v-if="trace.usage?.usage_source === 'reported'">
            输入 <b>{{ trace.usage?.input_tokens ?? '未知' }}</b> · 输出 <b>{{ trace.usage?.output_tokens ?? '未知' }}</b> · 总计 <b>{{ trace.usage?.total_tokens ?? '未知' }}</b>
          </template>
          <template v-else>模型接口未报告 Token 用量</template>
        </span>
        <span>
          估算费用：<b>{{ costSummaryText }}</b>
          <RouterLink
            v-if="needsPricingConfig && canConfigurePricing"
            class="turn-trace-price-link"
            to="/settings?section=models"
          >
            配置单价 →
          </RouterLink>
        </span>
      </div>

      <div v-if="hasMemoryActivity && memoryCtx" class="turn-trace-memory">
        <div class="turn-trace-memory-meta">
          <strong>上下文与记忆</strong>
          <span class="ui-pill ui-pill-neutral">{{ retrievalModeLabel(memoryCtx.retrieval_mode) }}</span>
          <span v-if="memoryCtx.memory_count" class="ui-pill ui-pill-accent">
            已引用记忆 {{ memoryCtx.memory_count }} 条
          </span>
          <span v-if="memoryCtx.skill_assisted_by_memory" class="ui-pill ui-pill-success">
            辅助技能匹配
          </span>
          <span v-if="memoryCtx.summary_covered_count" class="ui-pill ui-pill-neutral">
            已压缩较早 {{ memoryCtx.summary_covered_count }} 轮（{{ memoryCtx.summary_bytes }} B）
          </span>
          <span
            v-for="reason in memoryCtx.degraded_reasons || []"
            :key="reason"
            class="ui-pill ui-pill-warning"
          >
            {{ degradedReasonLabel(reason) }}
          </span>
          <RouterLink v-if="memoryCtx.memory_count" class="turn-trace-price-link" to="/settings?section=memory">
            查看记忆摘要 →
          </RouterLink>
        </div>
        <div v-if="memoryCtx.history_refs?.length" class="turn-trace-history-refs">
          <span class="small muted">跨会话引用：</span>
          <RouterLink
            v-for="href in memoryCtx.history_refs"
            :key="`${href.conversation_id}:${href.turn_id}`"
            class="turn-trace-history-link"
            :to="`/conversations/${encodeURIComponent(href.conversation_id)}?turn=${encodeURIComponent(href.turn_id)}`"
          >
            [{{ href.historical_label }}] {{ href.conversation_title }} · r{{ href.turn_revision }} →
          </RouterLink>
        </div>
      </div>

      <ol v-if="traceSpans.length" class="turn-trace-spans">
        <li v-for="span in traceSpans" :key="span.span_id" class="turn-trace-span" :class="{ 'is-error': span.status === 'error' }">
          <div class="turn-trace-span-top">
            <div class="turn-trace-span-title">
              <span class="ui-pill" :class="statusClass(span.status)">{{ statusLabel(span.status) }}</span>
              <strong>{{ span.name }}</strong>
              <span v-if="span.provider" class="ui-pill ui-pill-neutral">{{ span.provider }}</span>
              <span v-if="span.model" class="ui-pill ui-pill-mono">{{ displayModelName(span.model) }}</span>
              <span v-if="span.transport && span.transport !== 'internal'" class="ui-pill" :class="span.transport === 'mcp' || span.transport === 'external_mcp' ? 'ui-pill-compute' : 'ui-pill-neutral'">
                {{ transportLabel(span.transport) }}
              </span>
              <span v-if="span.protocol_version" class="ui-pill ui-pill-mono">
                {{ span.protocol_version }}
              </span>
            </div>
            <span class="turn-trace-duration">{{ formatDuration(span.duration_ms) }}</span>
          </div>

          <div class="turn-trace-span-meta">
            <span v-if="span.result_count != null">返回 {{ span.result_count }} 项</span>
            <span v-if="span.truncated" class="ui-pill ui-pill-warning">已截断</span>
            <span v-if="span.correlation_id">MCP 关联号 <code>{{ span.correlation_id }}</code></span>
            <span v-if="span.usage?.usage_source === 'reported'">
              Tokens {{ span.usage.total_tokens ?? `${span.usage.input_tokens ?? '?'}/${span.usage.output_tokens ?? '?'}` }}
            </span>
            <span v-if="span.error_code" class="turn-trace-err">
              {{ categoryLabel(span.error_category) ? `${categoryLabel(span.error_category)} · ` : '' }}<code>{{ span.error_code }}</code>
            </span>
            <button
              v-if="jumpLabel(span)"
              type="button"
              class="turn-trace-jump"
              @click="triggerJump(span)"
            >
              {{ jumpLabel(span) }}
            </button>
          </div>
        </li>
      </ol>
      <p v-else class="small muted" style="margin: 0;">本轮未记录工具或模型阶段。</p>
    </div>

    <div v-else class="turn-trace-body">
      <p class="small muted" style="margin: 0;">
        该轮次的运行追踪记录未能保存或已超出保留窗口，原始回答与查询结果不受影响。
      </p>
    </div>
  </details>
</template>

<style scoped>
.turn-trace-panel {
  margin-top: 8px;
  border: 1px solid color-mix(in srgb, var(--line) 90%, transparent);
  border-radius: 11px;
  background: color-mix(in srgb, var(--surface-card) 62%, transparent);
  backdrop-filter: blur(8px);
  overflow: hidden;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.turn-trace-panel:hover,
.turn-trace-panel[open] {
  border-color: color-mix(in srgb, var(--accent) 24%, var(--line));
  background: color-mix(in srgb, var(--surface-card) 78%, transparent);
}

.turn-trace-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 12px;
  cursor: pointer;
  list-style: none;
  font-size: 12px;
  color: var(--ink);
}

.turn-trace-summary::-webkit-details-marker {
  display: none;
}

.turn-trace-memory {
  display: grid;
  gap: 6px;
  padding: 8px 10px;
  margin-bottom: 8px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  font-size: 12px;
}

.turn-trace-memory-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
}

.turn-trace-history-refs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}

.turn-trace-history-link {
  color: var(--accent);
  text-decoration: none;
  font-weight: 540;
}

.turn-trace-history-link:hover {
  text-decoration: underline;
}

.turn-trace-summary:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: -2px;
}

.turn-trace-summary-left {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.turn-trace-label {
  font-weight: 600;
  color: var(--ink);
}

.turn-trace-inline-meta {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.turn-trace-mono {
  font-family: var(--font-mono);
}

.turn-trace-sep {
  opacity: 0.45;
}

.turn-trace-transport {
  font-weight: 560;
}

.turn-trace-transport.is-mcp {
  color: var(--accent);
}

.turn-trace-dot {
  width: 6.5px;
  height: 6.5px;
  border-radius: 50%;
  background: var(--success);
  flex-shrink: 0;
}

.turn-trace-dot.is-error {
  background: var(--danger);
}

.turn-trace-dot.is-muted {
  background: var(--muted);
}

.turn-trace-chevron {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 11.5px;
  color: var(--muted);
}

.turn-trace-chevron svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform 0.18s ease;
}

.turn-trace-panel[open] .turn-trace-chevron svg {
  transform: rotate(180deg);
}

.turn-trace-body {
  padding: var(--space-3);
  border-top: 1px solid var(--line);
  background: var(--surface-card);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.turn-trace-overview {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  font-size: 12px;
  color: var(--muted);
  padding-bottom: 6px;
  border-bottom: 1px dashed var(--line);
}

.turn-trace-price-link {
  margin-left: 6px;
  font-weight: 560;
  color: var(--accent);
  text-decoration: none;
}

.turn-trace-price-link:hover {
  text-decoration: underline;
}

.turn-trace-spans {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.turn-trace-span {
  padding: 8px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.turn-trace-span.is-error {
  border-color: color-mix(in srgb, var(--danger) 35%, transparent);
  background: var(--danger-soft);
}

.turn-trace-span-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.turn-trace-span-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--ink);
}

.turn-trace-duration {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--muted);
}

.turn-trace-span-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--muted);
}

.turn-trace-err {
  color: var(--danger);
}

.turn-trace-jump {
  margin-left: auto;
  padding: 2px 8px;
  min-height: 24px;
  font-size: 12px;
  color: var(--accent);
  background: transparent;
  border: 1px solid color-mix(in srgb, var(--accent) 28%, transparent);
  border-radius: var(--radius-pill);
  cursor: pointer;
}

.turn-trace-jump:hover {
  background: var(--accent-soft);
}

.turn-trace-jump:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}
</style>
