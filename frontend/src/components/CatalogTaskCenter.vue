<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogTask } from '../api/catalogs'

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

const states: Record<CatalogTask['state'], string> = {
  queued: '排队中',
  running: '处理中',
  succeeded: '已完成',
  failed: '失败',
}
const kinds: Record<string, string> = {
  import: '外部导入',
  match: '整表匹配',
  query: '星表查询',
  sql: 'SQL 查询',
}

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
  return kinds[task.kind] || task.kind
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
          emit('notice', `${formatTaskTitle(latest)} 已完成并入库。`)
        } else if (latest.has_download) {
          await catalogsApi.taskDownload(id)
          emit('notice', `${formatTaskTitle(latest)} 已完成，正在下载结果。`)
        } else {
          emit('notice', `${formatTaskTitle(latest)} 已完成。`)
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
    emit('notice', task.state === 'queued' ? '已取消排队任务。' : '已移除失败记录。')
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
    emit('notice', `已清理 ${targets.length} 条失败记录。`)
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
          处理中 {{ runningCount }}
        </span>
        <span v-if="queuedCount" class="ui-pill ui-pill-neutral">排队中 {{ queuedCount }}</span>
        <span v-if="failedTasks.length" class="ui-pill ui-pill-danger">失败 {{ failedTasks.length }}</span>
      </div>

      <div class="task-center-toolbar">
        <div v-if="activeTasks.length && failedTasks.length" class="ui-segmented task-center-filter" role="tablist" aria-label="任务状态筛选">
          <button type="button" :aria-pressed="filter === 'all'" @click="filter = 'all'">全部 {{ tasks.length }}</button>
          <button type="button" :aria-pressed="filter === 'active'" @click="filter = 'active'">进行中 {{ activeTasks.length }}</button>
          <button type="button" :aria-pressed="filter === 'failed'" @click="filter = 'failed'">失败 {{ failedTasks.length }}</button>
        </div>
        <button
          v-if="failedTasks.length"
          type="button"
          class="button-secondary catalog-mini-btn"
          :disabled="clearingFailed"
          @click="clearFailed"
        >
          {{ clearingFailed ? '清理中…' : '清空失败' }}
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
            <span class="task-center-time">{{ new Date(task.created).toLocaleString('zh-CN', { hour12: false }) }}</span>
            <span v-if="task.state === 'running'" class="task-center-time">已运行 {{ formatDuration(task.created) }}</span>
            <span v-if="task.progress_total" class="task-center-time">
              进度 {{ task.progress_done ?? 0 }} / {{ task.progress_total }}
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
            {{ busyId === task.id ? '处理中…' : task.state === 'queued' ? '取消排队' : '移除' }}
          </button>
          <span v-else class="task-center-running-note">执行中…</span>
        </div>
      </li>
    </ul>

    <p v-else class="ui-empty-inline">
      {{ loading ? '正在读取后台任务…' : '当前没有进行中或异常的后台任务。任务完成后会自动移除。' }}
    </p>
  </div>
</template>
