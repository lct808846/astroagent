<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  schedulesApi,
  type AgentDeliveryItem,
  type AgentScheduleItem,
  type AgentSchedulePreviewResponse,
  type ScheduleCadence,
  type ScheduleOutputTemplate,
} from '../api/schedules'
import { useI18n } from '../stores/locale'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const props = defineProps<{ projectId: string }>()
const emit = defineEmits<{ changed: [] }>()

const { bi } = useI18n()

const schedules = ref<AgentScheduleItem[]>([])
const loading = ref(false)
const busyId = ref('')
const selectedScheduleId = ref('')
const deliveries = ref<AgentDeliveryItem[]>([])
const activeDelivery = ref<AgentDeliveryItem | null>(null)
const error = ref('')
const toast = ref('')

// Create schedule modal state
const createDialog = ref<HTMLDialogElement | null>(null)
const formName = ref('')
const formCadence = ref<ScheduleCadence>('weekly')
const formTimezone = ref(Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Shanghai')
const formHour = ref(9)
const formMinute = ref(0)
const formWeekday = ref(0)
const formDayOfMonth = ref(1)
const formQuery = ref('')
const formTemplate = ref<ScheduleOutputTemplate>('literature_digest')
const formSources = ref<string[]>(['ads'])
const formChannels = ref<('in_app' | 'browser' | 'email')[]>(['in_app'])
const formConstraints = ref('')
const preview = ref<AgentSchedulePreviewResponse | null>(null)
const saving = ref(false)

const cadenceOptions = computed<UiSelectOption<ScheduleCadence>[]>(() => [
  { value: 'once', label: bi('单次执行', 'Once') },
  { value: 'daily', label: bi('每日', 'Daily') },
  { value: 'weekly', label: bi('每周', 'Weekly') },
  { value: 'monthly', label: bi('每月', 'Monthly') },
])

const weekdayOptions = computed<UiSelectOption<number>[]>(() => [
  { value: 0, label: bi('周一', 'Monday') },
  { value: 1, label: bi('周二', 'Tuesday') },
  { value: 2, label: bi('周三', 'Wednesday') },
  { value: 3, label: bi('周四', 'Thursday') },
  { value: 4, label: bi('周五', 'Friday') },
  { value: 5, label: bi('周六', 'Saturday') },
  { value: 6, label: bi('周日', 'Sunday') },
])

const timezoneOptions = computed<UiSelectOption<string>[]>(() => {
  const local = Intl.DateTimeFormat().resolvedOptions().timeZone
  const base = ['Asia/Shanghai', 'UTC', 'America/New_York', 'Europe/London', 'Asia/Tokyo']
  const list = local && !base.includes(local) ? [local, ...base] : base
  return list.map(tz => ({ value: tz, label: tz }))
})

const templateOptions = computed<UiSelectOption<ScheduleOutputTemplate>[]>(() => [
  { value: 'literature_digest', label: bi('增量文献追踪报告', 'Literature Digest Report') },
  { value: 'catalog_monitor', label: bi('星表与数据表更新监测', 'Catalog Monitor Report') },
  { value: 'research_report', label: bi('综合周期科研进展报告', 'Periodic Research Report') },
])

const diffLines = computed(() => {
  const raw = activeDelivery.value?.diff_text || ''
  if (!raw) return []
  return raw.split('\n').map((text, idx) => ({
    key: idx,
    text,
    kind: text.startsWith('+++') || text.startsWith('---') || text.startsWith('@@')
      ? 'meta'
      : text.startsWith('+')
        ? 'add'
        : text.startsWith('-')
          ? 'del'
          : 'ctx',
  }))
})

async function loadSchedules() {
  if (!props.projectId) return
  loading.value = true
  try {
    schedules.value = await schedulesApi.list(props.projectId)
    if (selectedScheduleId.value && schedules.value.some(s => s.id === selectedScheduleId.value)) {
      await loadDeliveries(selectedScheduleId.value)
    } else if (schedules.value.length) {
      await loadDeliveries(schedules.value[0]!.id)
    } else {
      selectedScheduleId.value = ''
      deliveries.value = []
      activeDelivery.value = null
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('无法加载定时研究任务。', 'Failed to load schedules.')
  } finally {
    loading.value = false
  }
}

async function loadDeliveries(scheduleId: string) {
  selectedScheduleId.value = scheduleId
  try {
    const list = await schedulesApi.deliveries(props.projectId, scheduleId)
    deliveries.value = list
    activeDelivery.value = list[0] ?? null
  } catch {
    deliveries.value = []
    activeDelivery.value = null
  }
}

function parsedConstraints(): string[] {
  return formConstraints.value
    .split(/[;\n；]+/)
    .map(s => s.trim())
    .filter(Boolean)
}

async function refreshPreview() {
  if (!props.projectId) return
  try {
    preview.value = await schedulesApi.preview(props.projectId, {
      cadence: formCadence.value,
      timezone: formTimezone.value,
      hour: Number(formHour.value),
      minute: Number(formMinute.value),
      weekday: formWeekday.value,
      day_of_month: Number(formDayOfMonth.value),
      sources: formSources.value.length ? formSources.value : ['ads'],
      output_template: formTemplate.value,
      constraints: parsedConstraints(),
    })
  } catch {
    preview.value = null
  }
}

function openCreateDialog() {
  formName.value = ''
  formQuery.value = ''
  formConstraints.value = ''
  formCadence.value = 'weekly'
  formHour.value = 9
  formMinute.value = 0
  formWeekday.value = 0
  formSources.value = ['ads']
  formChannels.value = ['in_app']
  createDialog.value?.showModal()
  void refreshPreview()
}

function closeCreateDialog() {
  if (createDialog.value?.open) void closeDialogWithMotion(createDialog.value)
}

function toggleSource(src: string) {
  if (formSources.value.includes(src)) {
    if (formSources.value.length > 1) {
      formSources.value = formSources.value.filter(s => s !== src)
    }
  } else {
    formSources.value = [...formSources.value, src]
  }
  void refreshPreview()
}

function toggleChannel(ch: 'in_app' | 'browser' | 'email') {
  if (formChannels.value.includes(ch)) {
    if (formChannels.value.length > 1) {
      formChannels.value = formChannels.value.filter(c => c !== ch)
    }
  } else {
    formChannels.value = [...formChannels.value, ch]
  }
}

async function createSchedule() {
  if (!formName.value.trim() || saving.value) return
  saving.value = true
  try {
    const created = await schedulesApi.create(props.projectId, {
      name: formName.value.trim(),
      cadence: formCadence.value,
      timezone: formTimezone.value,
      hour: Number(formHour.value),
      minute: Number(formMinute.value),
      weekday: formCadence.value === 'weekly' ? formWeekday.value : null,
      day_of_month: formCadence.value === 'monthly' ? Number(formDayOfMonth.value) : null,
      sources: formSources.value,
      query_spec: formQuery.value.trim() ? { query: formQuery.value.trim(), rows: 10 } : {},
      constraints: parsedConstraints(),
      output_template: formTemplate.value,
      channels: formChannels.value,
      enabled: true,
    })
    closeCreateDialog()
    toast.value = bi(`已创建定时任务「${created.name}」`, `Created schedule "${created.name}"`)
    emit('changed')
    await loadSchedules()
    await loadDeliveries(created.id)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('创建定时任务失败。', 'Failed to create schedule.')
  } finally {
    saving.value = false
  }
}

async function confirmSchedule(item: AgentScheduleItem) {
  busyId.value = item.id
  try {
    await schedulesApi.confirm(props.projectId, item.id)
    toast.value = bi(`已确认并启用「${item.name}」`, `Confirmed and enabled "${item.name}"`)
    emit('changed')
    await loadSchedules()
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('启用失败。', 'Failed to confirm schedule.')
  } finally {
    busyId.value = ''
  }
}

async function toggleEnabled(item: AgentScheduleItem) {
  busyId.value = item.id
  try {
    if (item.enabled) {
      await schedulesApi.pause(props.projectId, item.id)
      toast.value = bi(`已暂停定时计划「${item.name}」`, `Paused "${item.name}"`)
    } else {
      await schedulesApi.resume(props.projectId, item.id)
      toast.value = bi(`已恢复定时计划「${item.name}」`, `Resumed "${item.name}"`)
    }
    emit('changed')
    await loadSchedules()
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('状态切换失败。', 'Toggle failed.')
  } finally {
    busyId.value = ''
  }
}

async function runNow(item: AgentScheduleItem) {
  busyId.value = item.id
  try {
    const delivery = await schedulesApi.runNow(props.projectId, item.id)
    toast.value = bi(`已生成版本化报告 v${delivery.report_version}（${delivery.summary}）`, `Delivered v${delivery.report_version}`)
    emit('changed')
    await loadSchedules()
    await loadDeliveries(item.id)
    activeDelivery.value = delivery
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('立即执行失败。', 'Manual run failed.')
  } finally {
    busyId.value = ''
  }
}

async function removeSchedule(item: AgentScheduleItem) {
  busyId.value = item.id
  try {
    await schedulesApi.remove(props.projectId, item.id)
    toast.value = bi(`已删除定时计划「${item.name}」`, `Deleted "${item.name}"`)
    emit('changed')
    await loadSchedules()
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('删除失败。', 'Delete failed.')
  } finally {
    busyId.value = ''
  }
}

watch(
  [formCadence, formTimezone, formHour, formMinute, formWeekday, formDayOfMonth, formTemplate],
  () => {
    if (createDialog.value?.open) void refreshPreview()
  },
)

watch(() => props.projectId, () => { void loadSchedules() }, { immediate: true })
</script>

<template>
  <div class="sch-panel">
    <StatusNotice v-model:message="error" />
    <SuccessToast v-model:message="toast" />

    <header class="sch-head">
      <div class="sch-head-meta">
        <span>{{ bi(`${schedules.length} 个定时计划`, `${schedules.length} schedules`) }}</span>
      </div>
      <button type="button" class="sch-btn is-primary" @click="openCreateDialog">
        {{ bi('新建定时研究任务', 'New Schedule') }}
      </button>
    </header>

    <p v-if="loading && !schedules.length" class="ui-empty-inline">{{ bi('正在加载定时任务…', 'Loading schedules…') }}</p>
    <p v-else-if="!schedules.length" class="ui-empty-inline">
      {{ bi('尚无定时研究任务。可新建每周文献追踪、星表增量监测或自动版本化报告，并写入项目工作区。', 'No research schedules yet. Create a recurring literature or catalog monitor to generate versioned reports.') }}
    </p>

    <div v-else class="sch-grid">
      <div class="sch-list">
        <article
          v-for="item in schedules"
          :key="item.id"
          class="sch-card"
          :class="{ active: selectedScheduleId === item.id, draft: !item.confirmed }"
          @click="loadDeliveries(item.id)"
        >
          <header class="sch-card-head">
            <strong>{{ item.name }}</strong>
            <span class="sch-badge" :class="!item.confirmed ? 'is-warn' : item.enabled ? 'is-on' : 'is-off'">
              {{ !item.confirmed ? bi('待确认', 'Needs Confirmation') : item.enabled ? bi('已启用', 'Enabled') : bi('已暂停', 'Paused') }}
            </span>
          </header>
          <div class="sch-meta">
            <span>{{ item.cadence }} · {{ String(item.hour).padStart(2, '0') }}:{{ String(item.minute).padStart(2, '0') }} ({{ item.timezone }})</span>
            <span v-if="item.next_run_at">{{ bi('下次：', 'Next: ') }}{{ item.next_run_at.slice(0, 16).replace('T', ' ') }} UTC</span>
            <span v-if="item.last_report_version">v{{ item.last_report_version }}</span>
          </div>
          <div v-if="item.constraints.length" class="sch-tags">
            <span v-for="c in item.constraints" :key="c" class="sch-tag">{{ c }}</span>
          </div>
          <p v-if="item.last_error" class="sch-err-line">{{ item.last_error }}</p>
          <footer class="sch-actions" @click.stop>
            <button
              v-if="!item.confirmed"
              type="button"
              class="sch-btn is-primary"
              :disabled="busyId === item.id"
              @click="confirmSchedule(item)"
            >
              {{ bi('确认并启用', 'Confirm & Enable') }}
            </button>
            <button
              v-else
              type="button"
              class="sch-btn"
              :disabled="busyId === item.id"
              @click="toggleEnabled(item)"
            >
              {{ item.enabled ? bi('暂停计划', 'Pause') : bi('恢复计划', 'Resume') }}
            </button>
            <button
              type="button"
              class="sch-btn"
              :disabled="busyId === item.id"
              @click="runNow(item)"
            >
              {{ busyId === item.id ? bi('执行中…', 'Running…') : bi('立即执行一次', 'Run Now') }}
            </button>
            <button
              type="button"
              class="sch-btn is-danger"
              :disabled="busyId === item.id"
              @click="removeSchedule(item)"
            >
              {{ bi('删除', 'Delete') }}
            </button>
          </footer>
        </article>
      </div>

      <!-- Deliveries & Versioned Report Diff -->
      <section class="sch-deliveries">
        <h4>{{ bi('交付历史与版本差异', 'Deliveries & Version Diff') }}</h4>
        <p v-if="!deliveries.length" class="ui-empty-inline">
          {{ bi('该计划尚无交付记录。点击「立即执行一次」可生成首份带 provenance.json 的版本化报告。', 'No deliveries yet. Click "Run Now" to produce the first versioned report with provenance.json.') }}
        </p>
        <template v-else>
          <div class="sch-del-tabs">
            <button
              v-for="d in deliveries"
              :key="d.id"
              type="button"
              class="sch-del-pill"
              :class="{ active: activeDelivery?.id === d.id }"
              @click="activeDelivery = d"
            >
              v{{ d.report_version }} · {{ d.status }} · +{{ d.new_items_count }}
            </button>
          </div>
          <div v-if="activeDelivery" class="sch-del-detail">
            <div class="sch-del-summary">
              <strong>{{ activeDelivery.summary }}</strong>
              <small>{{ activeDelivery.created_at.slice(0, 19).replace('T', ' ') }} UTC</small>
            </div>
            <div class="sch-del-files">
              <code v-if="activeDelivery.report_path">{{ activeDelivery.report_path }}</code>
              <code v-if="activeDelivery.provenance_path">{{ activeDelivery.provenance_path }}</code>
              <code v-if="activeDelivery.bibtex_path">{{ activeDelivery.bibtex_path }}</code>
            </div>
            <p v-if="activeDelivery.unavailable_sources.length" class="sch-err-line">
              {{ bi('本次不可用来源（游标未推进）：', 'Unavailable sources (cursor held): ') }}{{ activeDelivery.unavailable_sources.join(', ') }}
            </p>
            <div v-if="diffLines.length" class="sch-diff">
              <header>v{{ activeDelivery.diff_from_version }} → v{{ activeDelivery.report_version }}</header>
              <pre><span v-for="line in diffLines" :key="line.key" class="sch-diff-line" :class="`is-${line.kind}`">{{ line.text }}</span></pre>
            </div>
          </div>
        </template>
      </section>
    </div>

    <!-- Create Schedule Dialog -->
    <dialog ref="createDialog" class="sch-dialog" @click="e => { if (e.target === createDialog) closeCreateDialog() }">
      <form class="sch-dialog-form" @submit.prevent="createSchedule">
        <h3>{{ bi('新建长期定时研究任务', 'New Research Schedule') }}</h3>
        <label class="sch-field">
          <span>{{ bi('任务名称', 'Name') }}</span>
          <input v-model="formName" type="text" required :placeholder="bi('例如：每周双星团动力学新论文追踪', 'e.g. Weekly Binary Cluster Literature Tracker')">
        </label>
        <div class="sch-row">
          <div class="sch-field">
            <span>{{ bi('频率', 'Cadence') }}</span>
            <UiSelect v-model="formCadence" :options="cadenceOptions" :aria-label="bi('频率', 'Cadence')" />
          </div>
          <div class="sch-field">
            <span>{{ bi('时区', 'Timezone') }}</span>
            <UiSelect v-model="formTimezone" :options="timezoneOptions" :aria-label="bi('时区', 'Timezone')" />
          </div>
        </div>
        <div class="sch-row">
          <label class="sch-field">
            <span>{{ bi('小时 (0-23)', 'Hour') }}</span>
            <input v-model.number="formHour" type="number" min="0" max="23">
          </label>
          <label class="sch-field">
            <span>{{ bi('分钟 (0-59)', 'Minute') }}</span>
            <input v-model.number="formMinute" type="number" min="0" max="59">
          </label>
          <div v-if="formCadence === 'weekly'" class="sch-field">
            <span>{{ bi('星期', 'Weekday') }}</span>
            <UiSelect v-model="formWeekday" :options="weekdayOptions" :aria-label="bi('星期', 'Weekday')" />
          </div>
          <label v-if="formCadence === 'monthly'" class="sch-field">
            <span>{{ bi('每月日期 (1-28)', 'Day of month') }}</span>
            <input v-model.number="formDayOfMonth" type="number" min="1" max="28">
          </label>
        </div>
        <div class="sch-field">
          <span>{{ bi('报告模板', 'Report template') }}</span>
          <UiSelect v-model="formTemplate" :options="templateOptions" :aria-label="bi('报告模板', 'Report template')" />
        </div>
        <label class="sch-field">
          <span>{{ bi('ADS 检索式或研究主题', 'ADS query or topic') }}</span>
          <input v-model="formQuery" type="text" placeholder="abs:&quot;binary star cluster&quot; OR abs:&quot;open cluster&quot;">
        </label>
        <div class="sch-field">
          <span>{{ bi('数据源', 'Sources') }}</span>
          <div class="sch-checks">
            <label><input type="checkbox" :checked="formSources.includes('ads')" @change="toggleSource('ads')"> NASA ADS</label>
            <label><input type="checkbox" :checked="formSources.includes('tables')" @change="toggleSource('tables')"> {{ bi('项目数据表/星表', 'Project Tables') }}</label>
          </div>
        </div>
        <div class="sch-field">
          <span>{{ bi('交付通知渠道', 'Notification channels') }}</span>
          <div class="sch-checks">
            <label><input type="checkbox" :checked="formChannels.includes('in_app')" @change="toggleChannel('in_app')"> {{ bi('站内', 'In-app') }}</label>
            <label><input type="checkbox" :checked="formChannels.includes('browser')" @change="toggleChannel('browser')"> {{ bi('浏览器', 'Browser') }}</label>
            <label><input type="checkbox" :checked="formChannels.includes('email')" @change="toggleChannel('email')"> {{ bi('邮件', 'Email') }}</label>
          </div>
        </div>
        <label class="sch-field">
          <span>{{ bi('强制继承约束（分号分隔，可选）', 'Inherited constraints (optional)') }}</span>
          <input v-model="formConstraints" type="text" :placeholder="bi('例如：不要跑模拟；仅使用真实观测数据', 'e.g. No simulations; observation-backed only')">
        </label>
        <div v-if="preview" class="sch-preview">
          <strong>{{ bi('未来 3 次预计触发（含时区/DST 校验）', 'Next 3 scheduled triggers') }}</strong>
          <ul>
            <li v-for="t in preview.next_runs_local" :key="t">{{ t }}</li>
          </ul>
        </div>
        <footer class="sch-dialog-actions">
          <button type="button" class="sch-btn" @click="closeCreateDialog">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="sch-btn is-primary" :disabled="!formName.trim() || saving">
            {{ saving ? bi('保存中…', 'Saving…') : bi('确认创建并启用', 'Confirm & Enable') }}
          </button>
        </footer>
      </form>
    </dialog>
  </div>
</template>

<style scoped>
.sch-panel { display: flex; flex-direction: column; gap: 14px; }
.sch-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.sch-head-meta { font-size: 13px; color: var(--muted); }
.sch-grid { display: grid; grid-template-columns: minmax(280px, 1fr) minmax(0, 1.2fr); gap: 14px; align-items: start; }
@media (max-width: 860px) { .sch-grid { grid-template-columns: minmax(0, 1fr); } }
.sch-list { display: grid; gap: 10px; }
.sch-card {
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface);
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  cursor: pointer;
}
.sch-card.active { border-color: var(--accent); background: color-mix(in srgb, var(--accent-soft) 45%, var(--surface)); }
.sch-card-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.sch-badge { padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }
.sch-badge.is-on { background: color-mix(in srgb, var(--accent) 16%, transparent); color: var(--accent); }
.sch-badge.is-off { background: var(--surface-subtle); color: var(--muted); }
.sch-badge.is-warn { background: color-mix(in srgb, #d97706 18%, transparent); color: #b45309; }
.sch-meta { display: flex; flex-wrap: wrap; gap: 8px; font-size: 12px; color: var(--muted); }
.sch-tags { display: flex; flex-wrap: wrap; gap: 5px; }
.sch-tag { padding: 2px 7px; border-radius: 6px; background: var(--surface-subtle); font-size: 11px; color: var(--ink); }
.sch-err-line { margin: 0; font-size: 12px; color: #b91c1c; }
.sch-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.sch-btn {
  padding: 5px 11px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface);
  color: var(--ink);
  font-size: 12px;
  font-weight: 550;
  cursor: pointer;
}
.sch-btn.is-primary { background: var(--accent); border-color: var(--accent); color: #fff; }
.sch-btn.is-danger { color: #b91c1c; border-color: color-mix(in srgb, #dc2626 35%, var(--line)); }
.sch-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.sch-deliveries {
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface);
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.sch-deliveries h4 { margin: 0; font-size: 13.5px; }
.sch-del-tabs { display: flex; flex-wrap: wrap; gap: 6px; }
.sch-del-pill {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 11.5px;
  cursor: pointer;
}
.sch-del-pill.active { border-color: var(--accent); background: var(--accent-soft); color: var(--accent); font-weight: 600; }
.sch-del-detail { display: flex; flex-direction: column; gap: 8px; }
.sch-del-summary { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; font-size: 13px; }
.sch-del-summary small { color: var(--muted); font-family: var(--font-mono); font-size: 11px; }
.sch-del-files { display: flex; flex-wrap: wrap; gap: 6px; }
.sch-del-files code { padding: 2px 7px; border-radius: 6px; background: var(--surface-subtle); font-size: 11.5px; }
.sch-diff { border: 1px solid var(--line); border-radius: var(--radius-control); background: var(--surface-subtle); overflow: hidden; }
.sch-diff header { padding: 4px 9px; font-size: 11px; font-weight: 600; color: var(--muted); border-bottom: 1px solid var(--line); }
.sch-diff pre { margin: 0; max-height: 260px; overflow: auto; font-family: var(--font-mono); font-size: 11.5px; line-height: 1.45; }
.sch-diff-line { display: block; padding: 0 6px; }
.sch-diff-line.is-add { background: color-mix(in srgb, #16a34a 14%, transparent); }
.sch-diff-line.is-del { background: color-mix(in srgb, #dc2626 14%, transparent); }
.sch-diff-line.is-meta { color: var(--muted); font-weight: 600; }
.sch-dialog {
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-modal, 16px);
  background: var(--glass-surface, var(--surface));
  backdrop-filter: blur(18px);
  color: var(--ink);
  padding: 18px;
  width: min(560px, 94vw);
}
.sch-dialog-form { display: flex; flex-direction: column; gap: 11px; }
.sch-dialog-form h3 { margin: 0; font-size: 16px; }
.sch-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; }
.sch-field { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; }
.sch-field input[type="text"],
.sch-field input[type="number"] {
  padding: 7px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface);
  color: var(--ink);
  font-size: 12.5px;
}
.sch-checks { display: flex; flex-wrap: wrap; gap: 12px; font-size: 12.5px; }
.sch-preview {
  padding: 8px 10px;
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
  font-size: 12px;
}
.sch-preview ul { margin: 5px 0 0; padding-left: 18px; font-family: var(--font-mono); font-size: 11.5px; }
.sch-dialog-actions { display: flex; justify-content: flex-end; gap: 8px; }
</style>
