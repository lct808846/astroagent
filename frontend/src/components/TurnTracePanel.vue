<script setup lang="ts">
import { preferences } from '../stores/workspacePreferences'
import { computed } from 'vue'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import { useModels } from '../stores/models'
import type { RunSpan, RunTrace } from '../types'

const props = defineProps<{
  trace?: RunTrace | null
  traceStatus?: 'available' | 'unavailable' | 'not_recorded'
}>()

const emit = defineEmits<{
  'jump-result': [target: { type: string; batchIndex?: number; receiptId?: string; projectId?: string; catalogId?: string; catalogVersion?: string; paperId?: string; stepId?: string }]
}>()

const { bi, intlLocale } = useI18n()
const modelsStore = useModels()
const canConfigurePricing = computed(() =>
  Boolean(identityUser.value?.admin || props.trace?.usage?.model?.startsWith('u:')),
)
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
  if (status === 'ok') return bi('成功', 'OK')
  if (status === 'partial') return bi('部分完成', 'Partial')
  if (status === 'not_found') return bi('无匹配', 'No Match')
  if (status === 'error') return bi('失败', 'Failed')
  if (status === 'running') return bi('运行中', 'Running')
  if (status === 'queued') return bi('排队中', 'Queued')
  if (status === 'cancelled') return bi('已取消', 'Cancelled')
  if (status === 'interrupted') return bi('已中断', 'Interrupted')
  return bi('已跳过', 'Skipped')
}

function statusClass(status: RunSpan['status'] | RunTrace['status']) {
  if (status === 'ok') return 'ui-pill-success'
  if (status === 'partial' || status === 'not_found') return 'ui-pill-warning'
  if (status === 'error' || status === 'interrupted') return 'ui-pill-danger'
  return 'ui-pill-neutral'
}

function transportLabel(transport: string | null | undefined) {
  if (transport === 'external_mcp') return bi('外部 MCP', 'External MCP')
  if (transport === 'mcp') return 'MCP'
  if (transport === 'direct') return bi('直连', 'Direct')
  if (transport === 'internal') return bi('内置', 'Internal')
  return ''
}

const displaySkillTitle = computed(() => {
  const titles = props.trace?.skill_titles?.filter(Boolean) || []
  if (titles.length) return titles.join(' + ')
  return props.trace?.skill_title || ''
})

function categoryLabel(category: string | null | undefined) {
  const labels: Record<string, string> = {
    auth: bi('授权拒绝', 'Auth denied'),
    authorization: bi('授权拒绝', 'Auth denied'),
    validation: bi('参数校验', 'Validation error'),
    timeout: bi('超时', 'Timeout'),
    rate_limit: bi('限流', 'Rate limited'),
    budget_exceeded: bi('调用预算上限', 'Budget exceeded'),
    upstream: bi('上游服务异常', 'Upstream error'),
    upstream_error: bi('上游服务异常', 'Upstream error'),
    not_found: bi('无匹配', 'Not found'),
    mcp_subprocess: bi('MCP 子进程异常', 'MCP process error'),
    mcp_protocol: bi('MCP 协议异常', 'MCP protocol error'),
    mcp_transport: bi('MCP 传输异常', 'MCP transport error'),
    storage: bi('存储异常', 'Storage error'),
    internal: bi('内部异常', 'Internal error'),
    unknown: bi('未知异常', 'Unknown error'),
  }
  return category && category !== 'none' ? (labels[category] || category) : ''
}

function jumpLabel(span: RunSpan) {
  const ref = span.result_ref
  if (!ref) return ''
  const kind = String(ref.type || '')
  if (kind === 'literature') return bi('查看天文文献 →', 'Open Literature →')
  if (kind === 'ads') return bi('查看 ADS 结果 →', 'Open ADS →')
  if (kind === 'gaia') return bi('查看 Gaia 结果 →', 'Open Gaia →')
  if (kind === 'vizier') return bi('查看 VizieR 结果 →', 'Open VizieR →')
  if (kind === 'simbad') return bi('查看 SIMBAD 结果 →', 'Open SIMBAD →')
  if (kind === 'compute') return bi('查看 N 体记录 →', 'Open N-Body →')
  if (kind === 'plot') return bi('查看绘图产物 →', 'Open Plot →')
  if (kind === 'tables') return bi('打开数据分析 →', 'Open Tables →')
  if (kind === 'catalog') return bi('打开星表版本 →', 'Open Catalog →')
  if (kind === 'paper') return bi('打开论文协作 →', 'Open Paper →')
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
    paperId: typeof ref.paper_id === 'string' ? ref.paper_id : undefined,
  })
}

const tokenSummaryText = computed(() => {
  const usage = props.trace?.usage
  if (!usage) return bi('用量未报告', 'Usage N/A')
  if (usage.total_tokens != null) {
    return `${usage.total_tokens.toLocaleString(intlLocale.value)} tokens`
  }
  if (usage.input_tokens != null || usage.output_tokens != null) {
    return `${bi('入', 'In')} ${usage.input_tokens ?? '?'} / ${bi('出', 'Out')} ${usage.output_tokens ?? '?'}`
  }
  return bi('用量未报告', 'Usage N/A')
})

const costSummaryText = computed(() => {
  const usage = props.trace?.usage
  if (!usage || usage.usage_source !== 'reported') return bi('未报告用量', 'Usage N/A')
  if (usage.cost_status !== 'estimated' || usage.estimated_cost == null) {
    return bi('未配置单价', 'No rate configured')
  }
  const symbol = usage.currency === 'CNY' ? '¥' : usage.currency === 'USD' ? '$' : `${usage.currency || 'USD'} `
  const digits = usage.estimated_cost < 0.01 ? 5 : usage.estimated_cost < 1 ? 4 : 3
  const version = usage.pricing_version ? ` (${usage.pricing_version})` : ''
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
  if (mode === 'hybrid') return bi('混合检索（词法 + 向量）', 'Hybrid (Lexical + Vector)')
  if (mode === 'lexical_fallback') return bi('词法降级检索', 'Lexical Fallback')
  if (mode === 'lexical') return bi('词法检索', 'Lexical')
  return bi('未启用', 'Disabled')
}

function degradedReasonLabel(code: string) {
  const labels: Record<string, string> = {
    memory_vector_index_empty: bi('记忆向量未索引，已回退词法', 'Memory vectors empty; using lexical'),
    memory_semantic_unavailable: bi('语义检索不可用，已回退词法', 'Semantic unavailable; using lexical'),
    rag_model_not_configured: bi('未配置本地嵌入模型，已回退词法', 'Embedding model unconfigured; lexical only'),
    rag_model_identity_invalid: bi('嵌入模型核验未通过，已回退词法', 'Embedding mismatch; lexical only'),
    history_budget_pruned: bi('部分历史片段已按预算裁剪', 'History snippets pruned to budget'),
    memory_budget_pruned: bi('部分低相关记忆已按预算裁剪', 'Memory items pruned to budget'),
    summary_budget_exceeded: bi('摘要超出上下文预算，已回退原窗口', 'Summary exceeded budget; fell back'),
    summary_generation_failed: bi('摘要生成未完成，已回退原窗口', 'Summary generation failed; fell back'),
    memory_retrieval_failed: bi('记忆检索异常，已跳过', 'Memory retrieval error; skipped'),
    history_retrieval_failed: bi('跨会话历史检索异常，已跳过', 'History retrieval error; skipped'),
  }
  return labels[code] || code
}

const hasErrorSpan = computed(() =>
  Boolean(props.trace?.status === 'error' || traceSpans.value.some(span => span.status === 'error')),
)
</script>

<template>
  <details v-if="visible" :open="preferences.trace === 'on'" class="turn-trace-panel">
    <summary class="turn-trace-summary">
      <span class="turn-trace-summary-left">
        <span class="turn-trace-dot" :class="{ 'is-error': hasErrorSpan, 'is-muted': !trace }" aria-hidden="true" />
        <strong class="turn-trace-label">{{ bi('运行追踪', 'Run Trace') }}</strong>
        <template v-if="trace">
          <span class="turn-trace-inline-meta">
            <span class="turn-trace-mono">{{ formatDuration(trace.duration_ms) }}</span>
            <span class="turn-trace-sep" aria-hidden="true">·</span>
            <span>{{ traceSpans.length }} {{ bi('阶段', 'spans') }}</span>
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
                <template v-if="memoryCtx.memory_count">{{ bi('记忆', 'Mem') }} {{ memoryCtx.memory_count }}</template>
                <template v-if="memoryCtx.memory_count && (memoryCtx.history_count || memoryCtx.summary_covered_count)"> / </template>
                <template v-if="memoryCtx.history_count">{{ bi('历史', 'Hist') }} {{ memoryCtx.history_count }}</template>
                <template v-if="memoryCtx.history_count && memoryCtx.summary_covered_count"> / </template>
                <template v-if="memoryCtx.summary_covered_count">{{ bi('摘要', 'Sum') }} {{ memoryCtx.summary_covered_count }}</template>
                <template v-if="!memoryCtx.memory_count && !memoryCtx.history_count && !memoryCtx.summary_covered_count">{{ bi('记忆降级', 'Mem fallback') }}</template>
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
        <span v-else class="small muted">{{ bi('追踪记录已过期或不可用', 'Trace expired or unavailable') }}</span>
      </span>
      <span class="turn-trace-chevron" aria-hidden="true">
        <span>{{ bi('详情', 'Details') }}</span>
        <svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6" /></svg>
      </span>
    </summary>

    <div v-if="trace" class="turn-trace-body">
      <div class="turn-trace-overview">
        <span>{{ bi('追踪编号', 'Trace ID') }} <code>{{ trace.trace_id.slice(0, 8) }}</code></span>
        <span v-if="trace.skill_id || displaySkillTitle">
          {{ bi('技能', 'Skill') }} <b>{{ displaySkillTitle || trace.skill_id }}</b>
          <template v-if="trace.skill_version && !(trace.skill_titles && trace.skill_titles.length > 1)"> <code>v{{ trace.skill_version }}</code></template>
        </span>
        <span v-if="trace.tool_manifest_sha256">
          {{ bi('工具目录摘要', 'Tool Manifest') }} <code>{{ trace.tool_manifest_sha256.slice(0, 10) }}</code>
        </span>
        <span>
          {{ bi('Token 用量：', 'Tokens: ') }}
          <template v-if="trace.usage?.usage_source === 'reported'">
            {{ bi('输入', 'In') }} <b>{{ trace.usage?.input_tokens ?? bi('未知', '?') }}</b> · {{ bi('输出', 'Out') }} <b>{{ trace.usage?.output_tokens ?? bi('未知', '?') }}</b> · {{ bi('总计', 'Total') }} <b>{{ trace.usage?.total_tokens ?? bi('未知', '?') }}</b>
          </template>
          <template v-else>{{ bi('模型接口未报告 Token 用量', 'Not reported by provider') }}</template>
        </span>
        <span>
          {{ bi('估算费用：', 'Est. Cost: ') }}<b>{{ costSummaryText }}</b>
          <RouterLink
            v-if="needsPricingConfig && canConfigurePricing"
            class="turn-trace-price-link"
            to="/settings?section=models"
          >
            {{ bi('配置单价 →', 'Set Pricing →') }}
          </RouterLink>
        </span>
      </div>

      <div v-if="hasMemoryActivity && memoryCtx" class="turn-trace-memory">
        <div class="turn-trace-memory-meta">
          <strong>{{ bi('上下文与记忆', 'Context & Memory') }}</strong>
          <span class="ui-pill ui-pill-neutral">{{ retrievalModeLabel(memoryCtx.retrieval_mode) }}</span>
          <span v-if="memoryCtx.memory_count" class="ui-pill ui-pill-accent">
            {{ bi(`已引用记忆 ${memoryCtx.memory_count} 条`, `${memoryCtx.memory_count} memory item(s)`) }}
          </span>
          <span v-if="memoryCtx.skill_assisted_by_memory" class="ui-pill ui-pill-success">
            {{ bi('辅助技能匹配', 'Memory-assisted skill') }}
          </span>
          <span v-if="memoryCtx.summary_covered_count" class="ui-pill ui-pill-neutral">
            {{ bi(`已压缩较早 ${memoryCtx.summary_covered_count} 轮（${memoryCtx.summary_bytes} B）`, `Summarized ${memoryCtx.summary_covered_count} turn(s) (${memoryCtx.summary_bytes} B)`) }}
          </span>
          <span
            v-for="reason in memoryCtx.degraded_reasons || []"
            :key="reason"
            class="ui-pill ui-pill-warning"
          >
            {{ degradedReasonLabel(reason) }}
          </span>
          <RouterLink v-if="memoryCtx.memory_count" class="turn-trace-price-link" to="/settings?section=memory">
            {{ bi('查看记忆摘要 →', 'View Memory →') }}
          </RouterLink>
        </div>
        <div v-if="memoryCtx.history_refs?.length" class="turn-trace-history-refs">
          <span class="small muted">{{ bi('跨会话引用：', 'Cross-chat refs:') }}</span>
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
              <span v-if="span.step_id" class="ui-pill ui-pill-mono">
                {{ span.step_id }}
              </span>
              <span v-if="span.protocol_version" class="ui-pill ui-pill-mono">
                {{ span.protocol_version }}
              </span>
            </div>
            <span class="turn-trace-duration">{{ formatDuration(span.duration_ms) }}</span>
          </div>

          <div class="turn-trace-span-meta">
            <span v-if="span.result_count != null">{{ bi(`返回 ${span.result_count} 项`, `${span.result_count} item(s)`) }}</span>
            <span v-if="span.truncated" class="ui-pill ui-pill-warning">{{ bi('已截断', 'Truncated') }}</span>
            <span v-if="span.correlation_id">{{ bi('MCP 关联号', 'Correlation ID') }} <code>{{ span.correlation_id }}</code></span>
            <span v-if="span.usage?.usage_source === 'reported'">
              Tokens {{ span.usage.total_tokens ?? `${span.usage.input_tokens ?? '?'}/${span.usage.output_tokens ?? '?'}` }}
            </span>
            <span v-if="span.error_code" class="turn-trace-err">
              {{ categoryLabel(span.error_category) ? `${categoryLabel(span.error_category)} · ` : '' }}<code>{{ span.error_code }}</code>
            </span>
            <button
              v-if="span.step_id"
              type="button"
              class="turn-trace-jump"
              @click="emit('jump-result', { type: 'run', stepId: span.step_id })"
            >
              {{ bi('定位时间线步骤 →', 'Locate timeline step →') }}
            </button>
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
      <p v-else class="small muted" style="margin: 0;">{{ bi('本轮未记录工具或模型阶段。', 'No tool or model spans recorded.') }}</p>
    </div>

    <div v-else class="turn-trace-body">
      <p class="small muted" style="margin: 0;">
        {{ bi('该轮次的运行追踪记录未能保存或已超出保留窗口，原始回答与查询结果不受影响。', 'Trace unavailable or pruned beyond retention; answers and query results remain unaffected.') }}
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
