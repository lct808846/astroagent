<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter, type RouteLocationRaw } from 'vue-router'
import { download } from '../api'
import { projectsApi } from '../api/projects'
import { readStoredTool } from '../conversation-panel-state'
import { useDirectPlots } from '../stores/directPlots'
import { useI18n } from '../stores/locale'
import { useWorkbench } from '../stores/workbench'
import type { Project } from '../types'
import type { components } from '../types/generated'
import StatusNotice from './StatusNotice.vue'

type Chat = components['schemas']['ProjectChatResults']
type Item = components['schemas']['ProjectResultItem']
interface Row {
  key: string
  title: string
  chat: string
  detail?: string
  to?: RouteLocationRaw
  artifact?: string
}

const props = defineProps<{ project: Project; disabled: boolean }>()
const emit = defineEmits<{ close: [] }>()
const router = useRouter()
const { bi } = useI18n()
const direct = useDirectPlots()
const workbench = useWorkbench()
const chats = ref<Chat[]>([])
const loading = ref(true)
const error = ref('')
const failed = ref(false)

watch([() => props.project.id, () => props.project.revision, () => workbench.current?.revision, () => workbench.pending], async (_, __, onCleanup) => {
  let active = true
  onCleanup(() => { active = false })
  loading.value = true
  failed.value = false
  error.value = ''
  try {
    const data = await projectsApi.conversationResults(props.project.id)
    if (active) chats.value = data
  } catch (reason) {
    if (active) {
      chats.value = []
      failed.value = true
      error.value = reason instanceof Error ? reason.message : bi('读取对话结果失败。', 'Could not load chat results.')
    }
  } finally {
    if (active) loading.value = false
  }
}, { immediate: true })

const groups = computed(() => {
  const labels = {
    simbad: 'SIMBAD', gaia: 'Gaia DR3', vizier: 'VizieR', ads: bi('ADS 文献', 'ADS literature'),
    tables: bi('数据表与分析', 'Tables & analysis'), compute: bi('N 体模拟', 'N-body simulations'),
    plot: bi('科研绘图', 'Scientific plots'), files: bi('对话附件', 'Attachments'),
    export: bi('快速图表与导出包', 'Figures & exports'),
  }
  const rows = new Map<Item['kind'], Map<string, Row>>()
  function add(kind: Item['kind'], row: Row) {
    const category = rows.get(kind) ?? new Map<string, Row>()
    if (!category.has(row.key)) category.set(row.key, row)
    rows.set(kind, category)
  }
  function resultRoute(kind: string, ids: Record<string, string>): RouteLocationRaw {
    return { path: '/workbench', query: { project: props.project.id, result: kind, ...ids } }
  }
  for (const chat of chats.value) {
    const cid = chat.conversation_id
    for (const item of chat.items ?? []) {
      const { kind, title, turn_id: turn } = item
      const index = item.index ?? 0
      const resource = item.resource_id || ''
      const row: Row = { key: `${cid}/${turn}/${kind}/${index}`, title, chat: chat.title }
      if (kind === 'export') {
        row.key = resource
        row.artifact = resource
        const figures: Record<string, string> = {
          proper_motion: bi('自行散点图', 'Proper motion'), parallax_histogram: bi('视差直方图', 'Parallax histogram'),
          observed_cmd: bi('颜色–星等图', 'Color–magnitude diagram'), ZIP: bi('查询结果导出包', 'Query export bundle'),
        }
        row.title = figures[title] || title
      } else if (kind === 'compute' || kind === 'plot' || kind === 'tables') {
        const prefix = { compute: 'nbody', plot: 'plot', tables: 'table' }[kind]
        const dataset = item.status === 'dataset'
        const saved = dataset ? null : readStoredTool(`astroagent.chat_${prefix}.${turn}.${index}`)
        if ((saved?.projectId || item.project_id || props.project.id) !== props.project.id) continue
        const run = saved?.runId || ''
        const id = kind === 'compute' ? saved?.taskId : kind === 'plot' ? run : saved?.datasetId || resource
        if (!id && !run) continue
        row.key = `${cid}/${kind}/${run || id}`
        row.to = resultRoute(kind, kind === 'compute' ? { compute_task: id! } : kind === 'plot' ? { plot_run: run } : { table_dataset: id || '', table_run: run })
      } else {
        const query: Record<string, string> = { turn, section: kind, batch: String(index) }
        if (kind === 'files') {
          query.file = `upload:${resource}:${title}`
          row.key = `${cid}/${query.file}`
        }
        row.to = { path: `/conversations/${cid}`, query }
      }
      if (item.status === 'error') row.detail = bi('查询失败', 'Query failed')
      else if (item.status === 'not_found') row.detail = bi('无匹配', 'No matches')
      else if (item.count != null) row.detail = kind === 'ads' ? bi(`${item.count} 篇`, `${item.count} papers`) : bi(`${item.count} 行`, `${item.count} rows`)
      add(kind, row)
    }
    for (const job of direct.completedFor(cid)) {
      if (job.projectId !== props.project.id) continue
      add('plot', { key: `${cid}/plot/${job.runId}`, title: job.title, chat: chat.title, to: resultRoute('plot', { plot_run: job.runId }) })
    }
    for (const job of direct.runningFor(cid)) {
      if (job.projectId === props.project.id) add('plot', { key: job.id, title: job.title, chat: chat.title, detail: bi('绘图中', 'Rendering') })
    }
  }
  return (Object.keys(labels) as Item['kind'][]).filter(kind => rows.has(kind)).map(kind => ({
    kind, label: labels[kind], rows: [...rows.get(kind)!.values()],
  }))
})

async function openRow(row: Row) {
  if (props.disabled) return
  if (row.to) {
    emit('close')
    await router.push(row.to)
  } else if (row.artifact) {
    const figure = row.artifact.includes('/figures/')
    const path = `/api/v1/artifacts/${row.artifact}${figure ? '' : '/download'}`
    try {
      await download(path, figure ? `${row.title}.png` : 'astroagent-results.zip', figure ? 'image/png' : 'application/zip')
    } catch (reason) {
      error.value = reason instanceof Error ? reason.message : bi('下载失败。', 'Download failed.')
    }
  }
}
</script>

<template>
  <section class="project-chat-results" :aria-label="bi('项目对话结果', 'Project chat results')" :aria-busy="loading">
    <h3 class="ui-card-title">{{ bi('项目对话结果', 'Project chat results') }}</h3>
    <StatusNotice v-if="error" :title="bi('项目对话结果', 'Project chat results')" :message="error" @dismiss="error = ''" />
    <p v-if="loading && !groups.length" class="small muted" role="status">{{ bi('正在读取对话结果…', 'Loading chat results…') }}</p>
    <p v-else-if="!groups.length && !failed" class="small muted">{{ bi('项目对话中还没有结果。', 'No results in this project’s chats yet.') }}</p>
    <details v-for="(group, index) in groups" :key="group.kind" :open="index === 0" class="ui-card result-category">
      <summary><strong>{{ group.label }}</strong><span class="ui-pill ui-pill-neutral">{{ group.rows.length }}</span></summary>
      <button v-for="row in group.rows" :key="row.key" type="button" class="project-result-row" :disabled="disabled || (!row.to && !row.artifact)" @click="openRow(row)">
        <span><strong>{{ row.title }}</strong><small>{{ row.chat }}<template v-if="row.detail"> · {{ row.detail }}</template></small></span>
        <span aria-hidden="true">{{ row.artifact ? '↓' : row.to ? '→' : '' }}</span>
      </button>
    </details>
  </section>
</template>

<style scoped>
.project-chat-results { display: grid; gap: 8px; min-width: 0; }
.project-chat-results > :is(h3, p) { margin: 0; }
.result-category { padding: 0 14px; min-width: 0; }
.result-category summary { padding: 12px 0; cursor: pointer; }
.result-category summary strong { margin-inline-end: 8px; }
.project-result-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; width: 100%; padding: 9px 0; text-align: start; border: 0; border-top: 1px solid var(--line); border-radius: 0; background: transparent; box-shadow: none; }
.project-result-row > span:first-child { min-width: 0; overflow-wrap: anywhere; }
.project-result-row small { display: block; color: var(--muted); }
.project-result-row:hover:not(:disabled) { color: var(--accent); }
</style>
