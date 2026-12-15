<script setup lang="ts">
import { preferences } from '../stores/workspacePreferences'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, onMounted, ref } from 'vue'
import { safeLink } from '../api'
import { literatureApi } from '../api/literature'
import type {
  LiteratureDigestEntryItem,
  LiteratureDigestRunDetail,
  LiteratureDigestRunSummary,
  LiteratureSubscriptionItem,
} from '../types'
import { useI18n } from '../stores/locale'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const emit = defineEmits<{
  toast: [message: string]
  error: [message: string]
  'library-changed': []
  'open-item': [itemId: string]
}>()

const { bi, intlLocale } = useI18n()

const ARXIV_CATS = [
  'astro-ph.SR',
  'astro-ph.GA',
  'astro-ph.CO',
  'astro-ph.EP',
  'astro-ph.HE',
  'astro-ph.IM',
  'astro-ph',
]

const subscriptions = ref<LiteratureSubscriptionItem[]>([])
const maxSubscriptions = ref(10)
const emailAvailable = ref(false)
const loadingSubs = ref(false)

const runs = ref<LiteratureDigestRunSummary[]>([])
const activeRunId = ref('')
const activeRunDetail = ref<LiteratureDigestRunDetail | null>(null)
const loadingRuns = ref(false)
const loadingDetail = ref(false)
const runningSubId = ref('')
const savingEntryId = ref('')
const filterSubId = ref('')

// Create / Edit Subscription Dialog
const subDialogRef = ref<HTMLDialogElement | null>(null)
const editingSubId = ref('')
const formName = ref('')
const formSourceType = ref<'arxiv' | 'ads'>('arxiv')
const formCategories = ref<string[]>(['astro-ph.GA'])
const formKeywords = ref('')
const formAdsQuery = ref('')
const formCadence = ref<'daily' | 'weekly'>('daily')
const formHourUtc = ref<number>(0)
const formWeekdayUtc = ref<number>(1)
const formEmailEnabled = ref(false)
const formAiSummary = ref(false)
const savingSub = ref(false)

const sourceOptions = computed<UiSelectOption<'arxiv' | 'ads'>[]>(() => [
  { value: 'arxiv', label: 'arXiv Atom API' },
  { value: 'ads', label: 'NASA ADS' },
])

const cadenceOptions = computed<UiSelectOption<'daily' | 'weekly'>[]>(() => [
  { value: 'daily', label: bi('每日一次', 'Daily') },
  { value: 'weekly', label: bi('每周一次', 'Weekly') },
])

const weekdayOptions = computed<UiSelectOption<number>[]>(() => [
  { value: 0, label: bi('周一 (UTC)', 'Monday (UTC)') },
  { value: 1, label: bi('周二 (UTC)', 'Tuesday (UTC)') },
  { value: 2, label: bi('周三 (UTC)', 'Wednesday (UTC)') },
  { value: 3, label: bi('周四 (UTC)', 'Thursday (UTC)') },
  { value: 4, label: bi('周五 (UTC)', 'Friday (UTC)') },
  { value: 5, label: bi('周六 (UTC)', 'Saturday (UTC)') },
  { value: 6, label: bi('周日 (UTC)', 'Sunday (UTC)') },
])

const hourOptions = computed<UiSelectOption<number>[]>(() => {
  const offsetHours = -Math.round(new Date().getTimezoneOffset() / 60)
  return Array.from({ length: 24 }, (_, h) => {
    const localH = (h + offsetHours + 24) % 24
    const utcStr = `${String(h).padStart(2, '0')}:00 UTC`
    const locStr = `${String(localH).padStart(2, '0')}:00`
    return { value: h, label: `${locStr} (${utcStr})` }
  })
})

const subFilterOptions = computed<UiSelectOption<string>[]>(() => [
  { value: '', label: bi('全部订阅', 'All subscriptions') },
  ...subscriptions.value.map(s => ({ value: s.id, label: s.name })),
])

const activeCount = computed(() => subscriptions.value.filter(s => s.enabled).length)

function formatTime(val?: string | null) {
  if (!val) return '—'
  const d = new Date(val)
  if (Number.isNaN(d.getTime())) return val
  return d.toLocaleString(intlLocale.value, {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function emailStatusLabel(status: string) {
  if (status === 'queued') return bi('邮件已入队', 'Email queued')
  if (status === 'delivered_in_app_quota_deferred') return bi('配额保护·仅站内', 'In-app only (SMTP guard)')
  if (status === 'delivered_in_app_daily_limit') return bi('今日已达邮件上限', 'Daily mail cap')
  if (status === 'skipped_empty') return bi('无新增未发信', 'Empty skipped')
  return ''
}

async function loadAll() {
  loadingSubs.value = true
  loadingRuns.value = true
  try {
    const [subRes, runsRes] = await Promise.all([
      literatureApi.listSubscriptions(),
      literatureApi.listDigestRuns(filterSubId.value || undefined, 30),
    ])
    subscriptions.value = subRes.subscriptions || []
    maxSubscriptions.value = subRes.max_subscriptions ?? 10
    emailAvailable.value = Boolean(subRes.email_available)
    runs.value = runsRes.runs || []
    if (runs.value.length && (!activeRunId.value || !runs.value.some(r => r.id === activeRunId.value))) {
      await openRun(runs.value[0]!.id)
    } else if (!runs.value.length) {
      activeRunId.value = ''
      activeRunDetail.value = null
    }
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('加载前沿追踪数据失败。', 'Failed to load tracking subscriptions.'))
  } finally {
    loadingSubs.value = false
    loadingRuns.value = false
  }
}

async function openRun(runId: string) {
  activeRunId.value = runId
  loadingDetail.value = true
  try {
    activeRunDetail.value = await literatureApi.digestRunDetail(runId)
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('读取简报详情失败。', 'Failed to load digest detail.'))
  } finally {
    loadingDetail.value = false
  }
}

async function onFilterChange(subId: string) {
  filterSubId.value = subId
  loadingRuns.value = true
  try {
    const runsRes = await literatureApi.listDigestRuns(subId || undefined, 30)
    runs.value = runsRes.runs || []
    if (runs.value.length) await openRun(runs.value[0]!.id)
    else {
      activeRunId.value = ''
      activeRunDetail.value = null
    }
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('筛选简报失败。', 'Failed to filter digests.'))
  } finally {
    loadingRuns.value = false
  }
}

async function openSubDialog(existing?: LiteratureSubscriptionItem) {
  if (existing) {
    editingSubId.value = existing.id
    formName.value = existing.name
    formSourceType.value = existing.source_type
    formCategories.value = [...(existing.arxiv_categories || [])]
    formKeywords.value = existing.keywords || ''
    formAdsQuery.value = existing.ads_query || ''
    formCadence.value = existing.cadence
    formHourUtc.value = existing.schedule_hour_utc
    formWeekdayUtc.value = existing.schedule_weekday_utc ?? 0
    formEmailEnabled.value = Boolean(existing.email_enabled)
    formAiSummary.value = Boolean(existing.ai_summary_enabled)
  } else {
    editingSubId.value = ''
    formName.value = ''
    formSourceType.value = preferences.litSource === 'ADS' ? 'ads' : 'arxiv'
    formCategories.value = ['astro-ph.GA']
    formKeywords.value = ''
    formAdsQuery.value = ''
    formCadence.value = preferences.cadence
    formHourUtc.value = (8 + Math.round(new Date().getTimezoneOffset() / 60) + 24) % 24
    formWeekdayUtc.value = 0
    formEmailEnabled.value = false
    formAiSummary.value = false
  }
  await nextTick()
  if (subDialogRef.value && !subDialogRef.value.open) {
    subDialogRef.value.showModal()
  }
}

function closeSubDialog() {
  if (savingSub.value) return
  if (subDialogRef.value?.open) void closeDialogWithMotion(subDialogRef.value)
}

function toggleCategory(cat: string) {
  if (formCategories.value.includes(cat)) {
    formCategories.value = formCategories.value.filter(c => c !== cat)
  } else if (formCategories.value.length < 6) {
    formCategories.value = [...formCategories.value, cat]
  }
}

async function saveSubscription() {
  if (savingSub.value || !formName.value.trim()) return
  savingSub.value = true
  try {
    if (editingSubId.value) {
      await literatureApi.updateSubscription(editingSubId.value, {
        name: formName.value.trim(),
        arxiv_categories: formSourceType.value === 'arxiv' ? formCategories.value : undefined,
        keywords: formSourceType.value === 'arxiv' ? formKeywords.value.trim() : undefined,
        ads_query: formSourceType.value === 'ads' ? formAdsQuery.value.trim() : undefined,
        cadence: formCadence.value,
        schedule_hour_utc: formHourUtc.value,
        schedule_weekday_utc: formCadence.value === 'weekly' ? formWeekdayUtc.value : null,
        email_enabled: formEmailEnabled.value,
        ai_summary_enabled: formAiSummary.value,
      })
      emit('toast', bi('订阅规则已更新', 'Subscription updated'))
    } else {
      await literatureApi.createSubscription({
        name: formName.value.trim(),
        source_type: formSourceType.value,
        arxiv_categories: formSourceType.value === 'arxiv' ? formCategories.value : [],
        keywords: formSourceType.value === 'arxiv' ? formKeywords.value.trim() : '',
        ads_query: formSourceType.value === 'ads' ? formAdsQuery.value.trim() : '',
        cadence: formCadence.value,
        schedule_hour_utc: formHourUtc.value,
        schedule_weekday_utc: formCadence.value === 'weekly' ? formWeekdayUtc.value : null,
        email_enabled: formEmailEnabled.value,
        ai_summary_enabled: formAiSummary.value,
        enabled: true,
      })
      emit('toast', bi('已创建前沿追踪订阅', 'Subscription created'))
    }
    subDialogRef.value?.close()
    await loadAll()
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('保存订阅失败。', 'Failed to save subscription.'))
  } finally {
    savingSub.value = false
  }
}

async function toggleSubEnabled(sub: LiteratureSubscriptionItem) {
  try {
    await literatureApi.updateSubscription(sub.id, { enabled: !sub.enabled })
    emit('toast', !sub.enabled ? bi('已启用订阅', 'Subscription enabled') : bi('已暂停订阅', 'Subscription paused'))
    await loadAll()
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('更新订阅状态失败。', 'Failed to toggle subscription.'))
  }
}

async function removeSub(sub: LiteratureSubscriptionItem) {
  try {
    await literatureApi.deleteSubscription(sub.id)
    emit('toast', bi(`已删除订阅「${sub.name}」`, `Deleted "${sub.name}"`))
    await loadAll()
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('删除订阅失败。', 'Failed to delete subscription.'))
  }
}

async function runSubNow(sub: LiteratureSubscriptionItem) {
  if (runningSubId.value) return
  runningSubId.value = sub.id
  try {
    const detail = await literatureApi.runSubscription(sub.id)
    activeRunDetail.value = detail
    activeRunId.value = detail.run.id
    emit(
      'toast',
      detail.run.new_count > 0
        ? bi(`检查完成，新增 ${detail.run.new_count} 篇论文`, `Found ${detail.run.new_count} new papers`)
        : bi('本期无新增论文', 'No new papers this run'),
    )
    await loadAll()
    await openRun(detail.run.id)
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('检查更新失败。', 'Failed to run subscription.'))
  } finally {
    runningSubId.value = ''
  }
}

async function saveEntry(entry: LiteratureDigestEntryItem) {
  if (savingEntryId.value) return
  savingEntryId.value = entry.id
  try {
    const receipt = await literatureApi.saveDigestEntry(entry.id, {
      client_request_id: crypto.randomUUID(),
      tags: [],
    })
    const savedId = receipt.items?.[0]?.item_id
    if (savedId && activeRunDetail.value) {
      activeRunDetail.value = {
        ...activeRunDetail.value,
        entries: (activeRunDetail.value.entries ?? []).map(e =>
          e.id === entry.id ? { ...e, saved_item_id: savedId, dismissed: false } : e,
        ),
      }
      emit('toast', bi('已一键收藏入个人文献库', 'Saved to literature library'))
      emit('library-changed')
    }
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('收藏简报条目失败。', 'Failed to save entry.'))
  } finally {
    savingEntryId.value = ''
  }
}

async function dismissEntry(entry: LiteratureDigestEntryItem) {
  try {
    const updated = await literatureApi.dismissDigestEntry(entry.id, !entry.dismissed)
    if (activeRunDetail.value) {
      activeRunDetail.value = {
        ...activeRunDetail.value,
        entries: (activeRunDetail.value.entries ?? []).map(e => (e.id === entry.id ? updated : e)),
      }
    }
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('操作失败。', 'Action failed.'))
  }
}

onMounted(() => {
  void loadAll()
})
</script>

<template>
  <div class="frontiers-grid">
    <!-- Left Column: Subscriptions -->
    <section class="ui-card frontiers-col">
      <header class="frontiers-head">
        <div class="frontiers-head-title">
          <h2>{{ bi('前沿追踪订阅', 'Tracking Subscriptions') }}</h2>
          <span class="ui-pill ui-pill-neutral">{{ activeCount }} / {{ maxSubscriptions }}</span>
        </div>
        <button type="button" class="button-primary frontiers-sm-btn" @click="openSubDialog()">
          + {{ bi('新建订阅', 'New') }}
        </button>
      </header>

      <div v-if="loadingSubs" class="ui-empty-inline">
        <p class="thinking-shimmer-text">{{ bi('正在加载订阅规则…', 'Loading subscriptions…') }}</p>
      </div>

      <div v-else-if="!subscriptions.length" class="ui-empty-inline">
        <p>{{ bi('尚未创建追踪订阅，可按 arXiv 分类或 ADS 检索式定时汇总最新论文。', 'No subscriptions yet. Track arXiv categories or ADS queries on a schedule.') }}</p>
        <button type="button" class="button-primary frontiers-sm-btn" @click="openSubDialog()">
          + {{ bi('创建第一条订阅', 'Create first subscription') }}
        </button>
      </div>

      <ul v-else class="frontiers-sub-list">
        <li v-for="sub in subscriptions" :key="sub.id" class="frontiers-sub-card">
          <div class="frontiers-sub-top">
            <span class="ui-pill" :class="sub.source_type === 'arxiv' ? 'ui-pill-compute' : 'ui-pill-ads'">
              {{ sub.source_type === 'arxiv' ? 'arXiv' : 'ADS' }}
            </span>
            <span class="ui-pill" :class="sub.enabled ? 'ui-pill-success' : 'ui-pill-neutral'">
              {{ sub.enabled ? bi('已启用', 'Active') : bi('已暂停', 'Paused') }}
            </span>
            <span v-if="sub.email_enabled" class="ui-pill ui-pill-neutral">{{ bi('邮件', 'Email') }}</span>
            <span v-if="sub.ai_summary_enabled" class="ui-pill ui-pill-accent">{{ bi('AI 导读', 'AI Guide') }}</span>
          </div>

          <strong class="frontiers-sub-name">{{ sub.name }}</strong>
          <p class="frontiers-sub-query">
            <template v-if="sub.source_type === 'arxiv'">
              {{ (sub.arxiv_categories ?? []).join(', ') }}<template v-if="sub.keywords"> · {{ sub.keywords }}</template>
            </template>
            <template v-else>{{ sub.ads_query }}</template>
          </p>

          <p class="frontiers-sub-schedule">
            {{ sub.cadence === 'daily' ? bi('每日', 'Daily') : bi('每周', 'Weekly') }}
            · {{ bi('上次', 'Last') }} {{ formatTime(sub.last_run_at) }}
            · {{ bi('下次', 'Next') }} {{ formatTime(sub.next_run_at) }}
          </p>

          <p v-if="sub.last_error" class="frontiers-sub-err">{{ sub.last_error }}</p>

          <div class="frontiers-sub-actions">
            <button
              type="button"
              class="button-secondary frontiers-xs-btn"
              :disabled="runningSubId === sub.id"
              @click="runSubNow(sub)"
            >
              {{ runningSubId === sub.id ? bi('检查中…', 'Running…') : bi('立即检查更新', 'Check Now') }}
            </button>
            <button type="button" class="frontiers-ghost-btn" @click="toggleSubEnabled(sub)">
              {{ sub.enabled ? bi('暂停', 'Pause') : bi('启用', 'Enable') }}
            </button>
            <button type="button" class="frontiers-ghost-btn" @click="openSubDialog(sub)">
              {{ bi('编辑', 'Edit') }}
            </button>
            <button type="button" class="frontiers-ghost-btn is-danger" @click="removeSub(sub)">
              {{ bi('删除', 'Delete') }}
            </button>
          </div>
        </li>
      </ul>
    </section>

    <!-- Right Column: Digest Inbox -->
    <section class="ui-card frontiers-col frontiers-inbox">
      <header class="frontiers-head">
        <div class="frontiers-head-title">
          <h2>{{ bi('站内科研简报箱', 'Digest Inbox') }}</h2>
          <span class="ui-pill ui-pill-neutral">{{ runs.length }} {{ bi('期', 'runs') }}</span>
        </div>
        <UiSelect
          :model-value="filterSubId"
          variant="pill"
          :options="subFilterOptions"
          :aria-label="bi('按订阅筛选简报', 'Filter digests by subscription')"
          @update:model-value="v => onFilterChange(String(v))"
        />
      </header>

      <div v-if="loadingRuns" class="ui-empty-inline">
        <p class="thinking-shimmer-text">{{ bi('正在加载简报记录…', 'Loading digests…') }}</p>
      </div>

      <div v-else-if="!runs.length" class="ui-empty-inline">
        <p>{{ bi('暂无简报记录，点击左侧订阅的「立即检查更新」即可获取最新论文。', 'No digest runs yet. Click "Check Now" on a subscription to fetch updates.') }}</p>
      </div>

      <div v-else class="frontiers-inbox-split">
        <ul class="frontiers-run-tabs">
          <li v-for="r in runs" :key="r.id">
            <button
              type="button"
              class="frontiers-run-tab"
              :class="{ active: activeRunId === r.id }"
              @click="openRun(r.id)"
            >
              <div class="frontiers-run-tab-top">
                <b>{{ r.subscription_name }}</b>
                <span class="ui-pill" :class="r.status === 'succeeded' ? 'ui-pill-success' : r.status === 'failed' ? 'ui-pill-danger' : 'ui-pill-neutral'">
                  {{ r.status === 'succeeded' ? `+${r.new_count}` : r.status === 'empty' ? bi('无新增', 'Empty') : bi('失败', 'Failed') }}
                </span>
              </div>
              <small>{{ formatTime(r.created_at) }}<template v-if="emailStatusLabel(r.email_status)"> · {{ emailStatusLabel(r.email_status) }}</template></small>
            </button>
          </li>
        </ul>

        <div class="frontiers-run-body">
          <div v-if="loadingDetail" class="ui-empty-inline">
            <p class="thinking-shimmer-text">{{ bi('正在读取简报明细…', 'Loading entries…') }}</p>
          </div>
          <template v-else-if="activeRunDetail">
            <div v-if="activeRunDetail.run.summary_markdown" class="frontiers-ai-guide">
              <div class="frontiers-ai-guide-head">
                <span class="ui-pill ui-pill-accent">{{ bi('模型导读（非原文摘要）', 'AI Guide (Not Original Abstract)') }}</span>
                <span v-if="activeRunDetail.run.summary_model_label" class="small muted">
                  {{ activeRunDetail.run.summary_model_label }}
                </span>
              </div>
              <p class="frontiers-ai-guide-text">{{ activeRunDetail.run.summary_markdown.replace(/^\*\*[^*]+\*\*\s*/, '') }}</p>
            </div>

            <div v-if="!activeRunDetail.entries?.length" class="ui-empty-inline">
              <p>
                {{
                  activeRunDetail.run.error_message ||
                  bi('本期检查未发现新命中论文（已自动过滤历史重复条目）。', 'No new papers in this run (previous entries deduplicated).')
                }}
              </p>
            </div>

            <ul v-else class="frontiers-entry-list">
              <li
                v-for="e in activeRunDetail.entries"
                :key="e.id"
                class="frontiers-entry-card"
                :class="{ 'is-dismissed': e.dismissed }"
              >
                <div class="frontiers-entry-meta">
                  <span v-if="e.year" class="ui-pill ui-pill-ads">{{ e.year }}</span>
                  <span v-if="e.arxiv_id" class="ui-pill ui-pill-mono">arXiv:{{ e.arxiv_id }}</span>
                  <span v-if="e.bibcode" class="ui-pill ui-pill-mono">{{ e.bibcode }}</span>
                  <span v-for="cat in (e.categories ?? []).slice(0, 3)" :key="cat" class="ui-pill ui-pill-neutral">{{ cat }}</span>
                </div>
                <a
                  v-if="safeLink(e.url)"
                  :href="safeLink(e.url) ?? undefined"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="frontiers-entry-title"
                >
                  {{ e.title }}
                </a>
                <strong v-else class="frontiers-entry-title">{{ e.title }}</strong>
                <p class="frontiers-entry-authors">
                  {{ (e.authors ?? []).slice(0, 5).join(', ') }}{{ (e.authors?.length ?? 0) > 5 ? ' et al.' : '' }}
                </p>
                <p v-if="e.ai_guide_note" class="frontiers-entry-ai-note">
                  <strong>{{ bi('模型导读：', 'AI guide: ') }}</strong>{{ e.ai_guide_note }}
                </p>
                <details v-if="e.abstract" class="frontiers-entry-abstract">
                  <summary>{{ bi('查看原文摘要', 'Original abstract') }}</summary>
                  <p>{{ e.abstract }}</p>
                </details>
                <div class="frontiers-entry-actions">
                  <button
                    v-if="e.saved_item_id"
                    type="button"
                    class="frontiers-saved-btn"
                    @click="emit('open-item', e.saved_item_id!)"
                  >
                    {{ bi('已收藏 · 查看', 'Saved · Open') }}
                  </button>
                  <button
                    v-else
                    type="button"
                    class="button-primary frontiers-xs-btn"
                    :disabled="savingEntryId === e.id"
                    @click="saveEntry(e)"
                  >
                    {{ savingEntryId === e.id ? bi('收藏中…', 'Saving…') : bi('+ 收藏入库', '+ Save') }}
                  </button>
                  <button type="button" class="frontiers-ghost-btn" @click="dismissEntry(e)">
                    {{ e.dismissed ? bi('取消忽略', 'Restore') : bi('忽略', 'Dismiss') }}
                  </button>
                </div>
              </li>
            </ul>
          </template>
        </div>
      </div>
    </section>

    <!-- Subscription Modal Dialog -->
    <Teleport to="body">
      <dialog
        ref="subDialogRef"
        class="project-dialog frontiers-sub-dialog"
        aria-labelledby="frontiers-sub-dialog-title"
        @cancel="savingSub && $event.preventDefault()"
      >
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2 id="frontiers-sub-dialog-title">
              {{ editingSubId ? bi('编辑前沿追踪订阅', 'Edit Subscription') : bi('新建前沿追踪订阅', 'New Tracking Subscription') }}
            </h2>
          </div>
          <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="savingSub" @click="closeSubDialog">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
          </button>
        </div>

        <form class="frontiers-form" @submit.prevent="saveSubscription">
          <div class="frontiers-field">
            <label for="sub-name">{{ bi('订阅名称', 'Subscription Name') }}</label>
            <input
              id="sub-name"
              v-model="formName"
              maxlength="80"
              required
              :placeholder="bi('例如：Gaia 疏散星团与星协每日追踪', 'e.g. Gaia Open Clusters Daily')"
            />
          </div>

          <div v-if="!editingSubId" class="frontiers-field">
            <label>{{ bi('数据源', 'Source') }}</label>
            <UiSelect v-model="formSourceType" :options="sourceOptions" :aria-label="bi('选择数据源', 'Select source')" />
          </div>

          <template v-if="formSourceType === 'arxiv'">
            <div class="frontiers-field">
              <label>{{ bi('arXiv 学科分类（最多 6 个）', 'arXiv Categories (up to 6)') }}</label>
              <div class="frontiers-cat-chips">
                <button
                  v-for="cat in ARXIV_CATS"
                  :key="cat"
                  type="button"
                  class="frontiers-cat-chip"
                  :class="{ active: formCategories.includes(cat) }"
                  :aria-pressed="formCategories.includes(cat)"
                  @click="toggleCategory(cat)"
                >
                  {{ cat }}
                </button>
              </div>
            </div>
            <div class="frontiers-field">
              <label for="sub-kw">{{ bi('关键词 / 作者过滤（可选）', 'Keywords / Author Filter (optional)') }}</label>
              <input
                id="sub-kw"
                v-model="formKeywords"
                maxlength="200"
                :placeholder="bi('例如：open cluster Gaia parallax', 'e.g. open cluster Gaia parallax')"
              />
            </div>
          </template>

          <div v-else class="frontiers-field">
            <label for="sub-ads">{{ bi('NASA ADS 检索式', 'NASA ADS Query') }}</label>
            <input
              id="sub-ads"
              v-model="formAdsQuery"
              maxlength="300"
              required
              :placeholder="bi('例如：abs:&quot;open cluster&quot; AND abs:Gaia', 'e.g. abs:&quot;open cluster&quot; AND abs:Gaia')"
            />
          </div>

          <div class="frontiers-row-2">
            <div class="frontiers-field">
              <label>{{ bi('频率', 'Cadence') }}</label>
              <UiSelect v-model="formCadence" :options="cadenceOptions" :aria-label="bi('选择频率', 'Select cadence')" />
            </div>
            <div class="frontiers-field">
              <label>{{ bi('检查时段（本地 / UTC）', 'Schedule Hour (Local / UTC)') }}</label>
              <UiSelect v-model="formHourUtc" :options="hourOptions" :aria-label="bi('选择时段', 'Select schedule hour')" />
            </div>
          </div>

          <div v-if="formCadence === 'weekly'" class="frontiers-field">
            <label>{{ bi('每周星期', 'Day of Week') }}</label>
            <UiSelect v-model="formWeekdayUtc" :options="weekdayOptions" :aria-label="bi('选择星期', 'Select weekday')" />
          </div>

          <label class="frontiers-check">
            <input v-model="formAiSummary" type="checkbox" />
            <span>{{ bi('启用 AI 中文导读（仅对本期前 10 篇新论文生成，与原文摘要分开展示）', 'Enable AI research guide (top 10 new papers, labeled separately)') }}</span>
          </label>

          <label class="frontiers-check" :class="{ disabled: !emailAvailable }">
            <input v-model="formEmailEnabled" type="checkbox" :disabled="!emailAvailable" />
            <span>
              {{
                emailAvailable
                  ? bi('有新论文时同步发送邮件简报（受 70% 配额保护）', 'Also send email digest when new papers arrive')
                  : bi('邮件简报（需站点启用 SMTP 且邮箱已验证）', 'Email digest (requires verified email & SMTP)')
              }}
            </span>
          </label>
        </form>

        <div class="dialog-actions">
          <button type="button" :disabled="savingSub" @click="closeSubDialog">{{ bi('取消', 'Cancel') }}</button>
          <button
            type="button"
            class="button-primary"
            :disabled="savingSub || !formName.trim() || (formSourceType === 'arxiv' ? !formCategories.length : !formAdsQuery.trim())"
            @click="saveSubscription"
          >
            {{ savingSub ? bi('保存中…', 'Saving…') : bi('保存订阅', 'Save Subscription') }}
          </button>
        </div>
      </dialog>
    </Teleport>
  </div>
</template>

<style scoped>
.frontiers-grid {
  display: grid;
  grid-template-columns: minmax(300px, 380px) minmax(0, 1fr);
  gap: 14px;
  padding: 16px;
  height: 100%;
  min-height: 0;
  overflow: auto;
}
@media (max-width: 980px) {
  .frontiers-grid {
    grid-template-columns: 1fr;
  }
}
.frontiers-col {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
  animation: sf-emerge 420ms var(--sf-ease-emerge, var(--ease-out)) backwards;
}

.frontiers-col:nth-child(2) {
  animation-delay: 70ms;
}

:root[data-motion='reduced'] .frontiers-col {
  animation: none;
}

@media (prefers-reduced-motion: reduce) {
  .frontiers-col {
    animation: none;
  }
}
.frontiers-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.frontiers-head-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.frontiers-head-title h2 {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--ink);
}
.frontiers-sm-btn {
  min-height: 32px;
  padding: 5px 12px;
  font-size: 12.5px;
}
.frontiers-xs-btn {
  min-height: 28px;
  padding: 4px 10px;
  font-size: 12px;
}
.frontiers-sub-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.frontiers-sub-card {
  padding: 12px;
  border-radius: 10px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.frontiers-sub-top {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.frontiers-sub-name {
  font-size: 14px;
  color: var(--ink);
}
.frontiers-sub-query {
  margin: 0;
  font-size: 12px;
  font-family: var(--font-mono);
  color: var(--muted);
  word-break: break-word;
}
.frontiers-sub-schedule {
  margin: 0;
  font-size: 11.5px;
  color: var(--ink-tertiary);
}
.frontiers-sub-err {
  margin: 0;
  font-size: 12px;
  color: var(--danger);
}
.frontiers-sub-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding-top: 4px;
}
.frontiers-ghost-btn {
  border: 1px solid var(--line);
  background: transparent;
  color: var(--muted);
  border-radius: 7px;
  padding: 4px 8px;
  font-size: 12px;
  cursor: pointer;
}
.frontiers-ghost-btn:hover {
  color: var(--ink);
  border-color: var(--line-strong);
}
.frontiers-ghost-btn.is-danger:hover {
  color: var(--danger);
  border-color: var(--danger);
}
.frontiers-inbox-split {
  display: grid;
  grid-template-columns: minmax(190px, 240px) minmax(0, 1fr);
  gap: 12px;
  min-height: 0;
  flex: 1;
}
@media (max-width: 780px) {
  .frontiers-inbox-split {
    grid-template-columns: 1fr;
  }
}
.frontiers-run-tabs {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.frontiers-run-tab {
  width: 100%;
  text-align: left;
  padding: 9px 10px;
  border-radius: 9px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--ink);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.frontiers-run-tab.active {
  background: var(--accent-soft);
  border-color: var(--accent);
}
.frontiers-run-tab-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: 13px;
}
.frontiers-run-tab small {
  font-size: 11px;
  color: var(--muted);
}
.frontiers-run-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.frontiers-ai-guide {
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--accent-soft);
  border-left: 3px solid var(--accent);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.frontiers-ai-guide-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.frontiers-ai-guide-text {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--ink);
  white-space: pre-wrap;
}
.frontiers-entry-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.frontiers-entry-card {
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.frontiers-entry-card.is-dismissed {
  opacity: 0.55;
}
.frontiers-entry-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.frontiers-entry-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  text-decoration: none;
  line-height: 1.45;
}
a.frontiers-entry-title:hover {
  color: var(--accent);
}
.frontiers-entry-authors {
  margin: 0;
  font-size: 12px;
  color: var(--muted);
}
.frontiers-entry-ai-note {
  margin: 0;
  font-size: 12.5px;
  color: var(--ink);
  padding: 6px 10px;
  border-radius: 8px;
  background: var(--surface-card);
  border-left: 2px solid var(--accent);
}
.frontiers-entry-abstract {
  font-size: 12.5px;
  color: var(--muted);
}
.frontiers-entry-abstract summary {
  cursor: pointer;
  color: var(--accent);
  font-weight: 500;
}
.frontiers-entry-abstract p {
  margin: 6px 0 0;
  line-height: 1.65;
  color: var(--ink);
}
.frontiers-entry-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-top: 2px;
}
.frontiers-saved-btn {
  min-height: 28px;
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 7px;
  border: 1px solid var(--line);
  background: var(--success-soft);
  color: var(--success);
  font-weight: 500;
  cursor: pointer;
}
.frontiers-sub-dialog {
  width: min(560px, calc(100vw - 32px));
}
.frontiers-form {
  padding: 16px 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.frontiers-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.frontiers-field label {
  font-size: 13px;
  font-weight: 500;
  color: var(--ink);
}
.frontiers-row-2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.frontiers-cat-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.frontiers-cat-chip {
  padding: 5px 10px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 12px;
  font-family: var(--font-mono);
  cursor: pointer;
}
.frontiers-cat-chip.active {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 600;
}
.frontiers-check {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--ink);
  cursor: pointer;
}
.frontiers-check.disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
</style>
