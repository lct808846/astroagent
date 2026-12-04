<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogTask } from '../api/catalogs'
import { useI18n } from '../stores/locale'

const { bi, intlLocale } = useI18n()

const props = defineProps<{ filterKeys?: string[]; compactEmpty?: boolean }>()
const emit = defineEmits<{
  error: [unknown]
  imported: []
  notice: [string]
  countChange: [number]
  tasksChange: [CatalogTask[]]
}>()
const tasks = ref<CatalogTask[]>([])
const filter = ref<'all' | 'active' | 'failed'>('all')
const loading = ref(true)
const clearingFailed = ref(false)
const busyId = ref('')
const nowMs = ref(Date.now())
const trackedInFlight = new Map<string, CatalogTask>()
const dismissedIds = new Set<string>()
let timer: ReturnType<typeof setTimeout> | undefined
let tickTimer: ReturnType<typeof setInterval> | undefined
let mounted = true

const filterKeySet = computed(() => new Set((props.filterKeys || []).map(key => key.trim()).filter(Boolean)))

function matchesScope(task: CatalogTask): boolean {
  if (!filterKeySet.value.size) return true
  return task.kind === 'import' && (task.import_keys || []).some(key => filterKeySet.value.has(key))
}

const states = computed<Record<CatalogTask['state'], string>>(() => ({
  queued: bi('排队中', 'Queued'),
  running: bi('处理中', 'Running'),
  succeeded: bi('已完成', 'Done'),
  failed: bi('失败', 'Failed'),
}))
const kinds = computed<Record<string, string>>(() => ({
  import: bi('外部导入', 'Remote Import'),
  match: bi('整表匹配', 'Full Match'),
  query: bi('星表查询', 'Catalog Query'),
  sql: bi('SQL 查询', 'SQL Query'),
}))

const activeTasks = computed(() => tasks.value.filter(task => task.state === 'queued' || task.state === 'running'))
const runningCount = computed(() => tasks.value.filter(task => task.state === 'running').length)
const queuedCount = computed(() => tasks.value.filter(task => task.state === 'queued').length)
const failedTasks = computed(() => tasks.value.filter(task => task.state === 'failed'))
const filteredTasks = computed(() => {
  if (filter.value === 'active') return activeTasks.value
  if (filter.value === 'failed') return failedTasks.value
  return tasks.value
})

function formatTaskTitle(task: CatalogTask): string {
  if (task.title) return task.title
  return kinds.value[task.kind] || task.kind
}

function formatDuration(createdIso: string): string {
  const sec = Math.max(0, Math.floor((nowMs.value - new Date(createdIso).getTime()) / 1000))
  if (sec < 60) return `${sec}s`
  const min = Math.floor(sec / 60)
  return `${min}m ${sec % 60}s`
}

function progressPercent(task: CatalogTask): number | null {
  if (!task.progress_total || task.progress_done === null || task.progress_done === undefined) return null
  return Math.max(4, Math.min(100, Math.round((task.progress_done / task.progress_total) * 100)))
}

async function handleDisappearedTasks(nextIds: Set<string>) {
  const vanished = [...trackedInFlight.entries()].filter(([id]) => !nextIds.has(id))
  for (const [id, prev] of vanished) {
    trackedInFlight.delete(id)
    if (dismissedIds.has(id)) {
      dismissedIds.delete(id)
      continue
    }
    try {
      const latest = await catalogsApi.task(id)
      if (!mounted) return
      if (latest.state === 'succeeded') {
        if (latest.kind === 'import') {
          emit('imported')
          emit('notice', bi(`${formatTaskTitle(latest)} 已完成并入库。`, `${formatTaskTitle(latest)} completed and archived.`))
        } else if (latest.has_download) {
          await catalogsApi.taskDownload(id)
          emit('notice', bi(`${formatTaskTitle(latest)} 已完成，正在下载结果。`, `${formatTaskTitle(latest)} completed; downloading results.`))
        } else {
          emit('notice', bi(`${formatTaskTitle(latest)} 已完成。`, `${formatTaskTitle(latest)} completed.`))
        }
      }
    } catch {
      if (prev.kind === 'import') emit('imported')
    }
  }
}

async function load() {
  clearTimeout(timer)
  try {
    const loaded = (await catalogsApi.tasks()).filter(task => task.state !== 'succeeded' && matchesScope(task))
    if (!mounted) return
    const nextIds = new Set(loaded.map(task => task.id))
    await handleDisappearedTasks(nextIds)
    for (const task of loaded) {
      if (task.state === 'queued' || task.state === 'running') {
        trackedInFlight.set(task.id, task)
      }
    }
    tasks.value = loaded
    emit('countChange', activeTasks.value.length)
    emit('tasksChange', loaded)
    if (filter.value === 'failed' && !failedTasks.value.length) filter.value = 'all'
    if (filter.value === 'active' && !activeTasks.value.length) filter.value = 'all'
  } catch (failure) {
    if (mounted) emit('error', failure)
  } finally {
    loading.value = false
    if (mounted && activeTasks.value.length) {
      timer = setTimeout(load, 2500)
    }
  }
}

async function removeTask(task: CatalogTask) {
  if (busyId.value || task.state === 'running') return
  busyId.value = task.id
  dismissedIds.add(task.id)
  try {
    await catalogsApi.deleteTask(task.id)
    tasks.value = tasks.value.filter(item => item.id !== task.id)
    emit('countChange', activeTasks.value.length)
    emit('tasksChange', tasks.value)
    emit('notice', task.state === 'queued' ? bi('已取消排队任务。', 'Queued task cancelled.') : bi('已移除失败记录。', 'Failed entry removed.'))
  } catch (failure) {
    dismissedIds.delete(task.id)
    emit('error', failure)
  } finally {
    busyId.value = ''
  }
}

async function clearFailed() {
  if (clearingFailed.value || !failedTasks.value.length) return
  clearingFailed.value = true
  try {
    const targets = [...failedTasks.value]
    for (const item of targets) {
      dismissedIds.add(item.id)
      await catalogsApi.deleteTask(item.id)
    }
    tasks.value = tasks.value.filter(item => item.state !== 'failed')
    if (filter.value === 'failed') filter.value = 'all'
    emit('countChange', activeTasks.value.length)
    emit('tasksChange', tasks.value)
    emit('notice', bi(`已清理 ${targets.length} 条失败记录。`, `Cleared ${targets.length} failed entries.`))
  } catch (failure) {
    emit('error', failure)
  } finally {
    clearingFailed.value = false
  }
}

defineExpose({ reload: load })

onMounted(() => {
  void load()
  tickTimer = setInterval(() => {
    if (runningCount.value) nowMs.value = Date.now()
  }, 1000)
})

onUnmounted(() => {
  mounted = false
  clearTimeout(timer)
  if (tickTimer) clearInterval(tickTimer)
})
</script>

<template>
  <div v-if="!compactEmpty || tasks.length" class="task-center" :aria-busy="loading">
    <div v-if="tasks.length" class="task-center-summary">
      <div class="ui-pill-list">
        <span v-if="runningCount" class="ui-pill ui-pill-accent task-center-live-pill">
          <i class="task-center-dot" aria-hidden="true" />
          {{ bi('处理中', 'Running') }} {{ runningCount }}
        </span>
        <span v-if="queuedCount" class="ui-pill ui-pill-neutral">{{ bi('排队中', 'Queued') }} {{ queuedCount }}</span>
        <span v-if="failedTasks.length" class="ui-pill ui-pill-danger">{{ bi('失败', 'Failed') }} {{ failedTasks.length }}</span>
      </div>

      <div class="task-center-toolbar">
        <div v-if="activeTasks.length && failedTasks.length" class="ui-segmented task-center-filter" role="tablist" :aria-label="bi('任务状态筛选', 'Filter tasks by status')">
          <button type="button" :aria-pressed="filter === 'all'" @click="filter = 'all'">{{ bi('全部', 'All') }} {{ tasks.length }}</button>
          <button type="button" :aria-pressed="filter === 'active'" @click="filter = 'active'">{{ bi('进行中', 'Active') }} {{ activeTasks.length }}</button>
          <button type="button" :aria-pressed="filter === 'failed'" @click="filter = 'failed'">{{ bi('失败', 'Failed') }} {{ failedTasks.length }}</button>
        </div>
        <button
          v-if="failedTasks.length"
          type="button"
          class="button-secondary catalog-mini-btn"
          :disabled="clearingFailed"
          @click="clearFailed"
        >
          {{ clearingFailed ? bi('清理中…', 'Clearing…') : bi('清空失败', 'Clear Failed') }}
        </button>
      </div>
    </div>

    <ul v-if="filteredTasks.length" class="task-center-list">
      <li v-for="task in filteredTasks" :key="task.id" class="task-center-item" :class="`is-${task.state}`">
        <div class="task-center-item-main">
          <div class="task-center-item-top">
            <span class="ui-pill ui-pill-neutral">{{ kinds[task.kind] || task.kind }}</span>
            <strong class="task-center-item-title">{{ formatTaskTitle(task) }}</strong>
            <span
              class="ui-pill"
              :class="task.state === 'running' ? 'ui-pill-accent' : task.state === 'failed' ? 'ui-pill-danger' : 'ui-pill-neutral'"
            >
              {{ states[task.state] }}
            </span>
          </div>

          <div class="task-center-item-meta">
            <span v-if="task.detail">{{ task.detail }}</span>
            <span class="task-center-time">{{ new Date(task.created).toLocaleString(intlLocale, { hour12: false }) }}</span>
            <span v-if="task.state === 'running'" class="task-center-time">{{ bi(`已运行 ${formatDuration(task.created)}`, `Elapsed ${formatDuration(task.created)}`) }}</span>
            <span v-if="task.progress_total" class="task-center-time">
              {{ bi('进度', 'Progress') }} {{ task.progress_done ?? 0 }} / {{ task.progress_total }}
            </span>
          </div>

          <div v-if="task.state === 'running'" class="task-center-progress" aria-hidden="true">
            <div
              class="task-center-progress-bar"
              :class="{ 'is-indeterminate': progressPercent(task) === null }"
              :style="progressPercent(task) !== null ? { width: `${progressPercent(task)}%` } : undefined"
            />
          </div>

          <p v-if="task.state === 'failed' && task.message" class="task-center-error">
            {{ task.message }}
          </p>
        </div>

        <div class="task-center-item-actions">
          <button
            v-if="task.state === 'queued' || task.state === 'failed'"
            type="button"
            class="button-secondary catalog-mini-btn"
            :disabled="busyId === task.id || clearingFailed"
            @click="removeTask(task)"
          >
            {{ busyId === task.id ? bi('处理中…', 'Working…') : task.state === 'queued' ? bi('取消排队', 'Cancel') : bi('移除', 'Remove') }}
          </button>
          <span v-else class="task-center-running-note">{{ bi('执行中…', 'Running…') }}</span>
        </div>
      </li>
    </ul>

    <p v-else class="ui-empty-inline">
      {{ loading ? bi('正在读取后台任务…', 'Loading background tasks…') : bi('当前没有进行中或异常的后台任务。任务完成后会自动移除。', 'No active or failed background tasks. Completed tasks clear automatically.') }}
    </p>
  </div>
</template>
