<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { plottingApi, savePlotFile, type PlotOperation } from '../api/plotting'
import { useI18n } from '../stores/locale'
import ArtifactFileViewer, { type ArtifactPreviewItem } from './ArtifactFileViewer.vue'
import StatusNotice from './StatusNotice.vue'
import ProjectIcon from './ProjectIcon.vue'
import UiSelect from './UiSelect.vue'

const props = defineProps<{
  projectId: string
  runId?: string
  initialTitle?: string
  initialFiles?: string[]
  allowedRunIds?: string[]
}>()

const emit = defineEmits<{
  'select-run': [runId: string]
}>()

const { bi, intlLocale } = useI18n()
const runs = ref<PlotOperation[]>([])
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const selectedRunId = ref('')

let loadToken = 0

const selectedRun = computed(() =>
  runs.value.find(item => item.id === selectedRunId.value) || runs.value[0] || null,
)

function runTitle(op: PlotOperation) {
  if (op.id === props.runId && props.initialTitle) return props.initialTitle
  const reqTitle = typeof op.request?.title === 'string' ? op.request.title : ''
  return op.proposal?.title || reqTitle || bi(`绘图记录 ${op.id.slice(0, 8)}`, `Plot Run ${op.id.slice(0, 8)}`)
}

function runSubtitle(op: PlotOperation) {
  const parts: string[] = []
  const engine = op.proposal?.engine || (typeof op.runtime?.engine === 'string' ? op.runtime.engine : '')
  if (engine) parts.push(engine === 'gnuplot' ? 'Gnuplot' : 'Python / Matplotlib')
  if (op.completed_at || op.created_at) {
    parts.push(new Date(op.completed_at || op.created_at).toLocaleString(intlLocale.value, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }))
  }
  return parts.join(' · ')
}

function fileDescription(name: string) {
  if (name === 'figure.png') return bi('PNG 栅格图', 'PNG raster figure')
  if (name === 'figure.pdf') return bi('矢量出版级 PDF 图件（支持页内浏览）', 'Publication vector PDF (in-page viewer)')
  if (name === 'script.py') return bi('独立可复现 Python / Matplotlib 脚本', 'Standalone reproducible Python / Matplotlib script')
  if (name === 'script.plt') return bi('独立可复现 Gnuplot 脚本', 'Standalone reproducible Gnuplot script')
  if (name === 'README.md') return bi('复现说明', 'Reproduction guide')
  if (name === 'manifest.json') return bi('文件清单与来源', 'Manifest and provenance')
  if (name === 'original.csv') return bi('原始数据', 'Original data')
  if (name.endsWith('.csv') || name.endsWith('.tsv')) return bi('绘图输入数据表', 'Plot input table')
  return bi('隔离绘图容器产物文件', 'Isolated plotting container artifact')
}

function filePriority(name: string) {
  if (name === 'figure.png') return 0
  if (name === 'figure.pdf') return 1
  if (name === 'script.py' || name === 'script.plt') return 2
  return 3
}

const activeFiles = computed(() => {
  const fromRun = selectedRun.value?.files || []
  const list = fromRun.length
    ? fromRun
    : (selectedRunId.value === props.runId && props.initialFiles?.length ? props.initialFiles : [])
  return [...list].sort((a, b) => filePriority(a) - filePriority(b))
})

const effectiveRunId = computed(() => selectedRun.value?.id || props.runId || '')

const previewItems = computed<ArtifactPreviewItem[]>(() => {
  const runId = effectiveRunId.value
  if (!props.projectId || !runId) return []
  return activeFiles.value.map(name => ({
    id: `${runId}:${name}`,
    name,
    subtitle: fileDescription(name),
    loadBlob: () => plottingApi.output(props.projectId, runId, name),
    onDownload: () => downloadSingle(name),
  }))
})

const figures = computed(() => previewItems.value.filter(item => ['figure.png', 'figure.pdf'].includes(item.name)))
const otherFiles = computed(() => previewItems.value
  .filter(item => !figures.value.includes(item))
  .map(item => ({ value: item.id, label: item.name, description: item.subtitle })))

async function refresh() {
  if (!props.projectId) {
    runs.value = []
    return
  }
  const token = ++loadToken
  loading.value = true
  error.value = ''
  try {
    const page = await plottingApi.page(props.projectId)
    if (token !== loadToken) return
    const allowed = props.allowedRunIds ? new Set([...props.allowedRunIds, ...(props.runId ? [props.runId] : [])]) : null
    const completedRuns = page.operations
      .filter(op => op.kind === 'run' && op.state === 'completed' && (op.files?.length || 0) > 0 && (!allowed || allowed.has(op.id)))
      .sort((a, b) => Date.parse(b.completed_at || b.created_at) - Date.parse(a.completed_at || a.created_at))
    runs.value = completedRuns
    if (props.runId && completedRuns.some(item => item.id === props.runId)) {
      selectedRunId.value = props.runId
    } else if (!selectedRunId.value || !completedRuns.some(item => item.id === selectedRunId.value)) {
      selectedRunId.value = props.runId || completedRuns[0]?.id || ''
    }
  } catch (reason) {
    if (token === loadToken) {
      error.value = reason instanceof Error ? reason.message : bi('无法加载科研绘图记录。', 'Failed to load plotting runs.')
    }
  } finally {
    if (token === loadToken) loading.value = false
  }
}

function chooseRun(id: string) {
  selectedRunId.value = id
  emit('select-run', id)
}

async function downloadBundle() {
  const runId = effectiveRunId.value
  if (!props.projectId || !runId || !activeFiles.value.length) return
  busy.value = true
  error.value = ''
  try {
    const blob = await plottingApi.bundle(props.projectId, runId, activeFiles.value)
    savePlotFile(blob, `astroagent-plot-${runId.slice(0, 8)}.zip`)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : bi('打包下载失败。', 'Failed to download bundle.')
  } finally {
    busy.value = false
  }
}

async function downloadSingle(name: string) {
  const runId = effectiveRunId.value
  if (busy.value || !props.projectId || !runId) return
  busy.value = true
  error.value = ''
  try {
    const blob = await plottingApi.output(props.projectId, runId, name)
    savePlotFile(blob, name)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : bi(`下载 ${name} 失败。`, `Failed to download ${name}.`)
  } finally {
    busy.value = false
  }
}

watch(
  [() => props.projectId, () => props.runId],
  ([, incomingRunId]) => {
    if (incomingRunId) selectedRunId.value = incomingRunId
    void refresh()
  },
  { immediate: true },
)
</script>

<template>
  <div class="plot-result-panel">
    <StatusNotice v-if="error" :title="bi('科研绘图操作未完成', 'Plot Operation Incomplete')" :message="error" @dismiss="error = ''" />

    <div v-if="loading && !previewItems.length" class="plot-empty-card">
      <p>{{ bi('正在加载科研绘图产物…', 'Loading plot outputs…') }}</p>
    </div>

    <div v-else-if="!previewItems.length" class="plot-empty-card">
      <strong>{{ bi('当前空间尚无已生成的科研绘图', 'No scientific plots yet') }}</strong>
      <p>{{ bi('从数据表或对话生成绘图后，可在这里预览图片、下载文件和复现脚本。', 'Create a plot from a table or chat to preview and download its files here.') }}</p>
    </div>

    <template v-else>
      <header class="plot-run-header">
        <div class="plot-run-info">
          <UiSelect
            v-if="runs.length > 1"
            class="plot-run-select"
            variant="compact"
            :model-value="effectiveRunId"
            :aria-label="bi('切换本空间科研绘图记录', 'Switch plot run')"
            :options="runs.map(run => ({ value: run.id, label: runTitle(run), description: runSubtitle(run) }))"
            @update:model-value="chooseRun(String($event))"
          />
          <h3 v-else class="plot-single-title">{{ selectedRun ? runTitle(selectedRun) : (initialTitle || bi('科研绘图产物', 'Plot Outputs')) }}</h3>
          <span class="plot-detail-meta">
            {{ selectedRun ? runSubtitle(selectedRun) : '' }}
            <span v-if="selectedRun && runSubtitle(selectedRun)"> · </span>
            {{ bi(`${activeFiles.length} 个文件`, `${activeFiles.length} files`) }}
          </span>
        </div>
        <button v-if="activeFiles.length > 1" class="button-primary plot-bundle" type="button"
          :disabled="busy" @click="downloadBundle">
          <ProjectIcon name="download" />
          {{ bi('下载全部 ZIP', 'Download ZIP') }}
        </button>
      </header>

      <ArtifactFileViewer :items="previewItems" :download-busy="busy" :initial-id="`${effectiveRunId}:figure.png`">
        <template #picker="{ active, select }">
          <div class="plot-picker" role="group" :aria-label="bi('预览文件', 'Preview file')">
            <button v-for="file in figures" :key="file.id" type="button"
              :aria-pressed="active.id === file.id" :title="file.name" @click="select(file.id)">
              {{ file.name === 'figure.png' ? 'PNG' : 'PDF' }}
            </button>
            <UiSelect v-if="otherFiles.length" variant="compact" class="plot-attachments"
              :model-value="otherFiles.some(file => file.value === active.id) ? active.id : null"
              :aria-label="bi('其他文件', 'Other files')" :options="otherFiles"
              :placeholder="bi(`其他文件（${otherFiles.length}）`, `Other files (${otherFiles.length})`)"
              @update:model-value="select(String($event))" />
          </div>
        </template>
      </ArtifactFileViewer>
    </template>
  </div>
</template>

<style scoped>
.plot-result-panel {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 10px;
}

.plot-run-header, .plot-picker, .plot-bundle {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.plot-run-header {
  justify-content: space-between;
  padding-block: 4px;
}

.plot-run-info {
  display: grid;
  gap: 5px;
  flex: 1 1 220px;
  min-width: 0;
}

.plot-single-title {
  margin: 0;
  font-size: 16px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.plot-bundle { flex-wrap: nowrap; }
.plot-bundle .project-icon { width: 16px; height: 16px; }
.plot-picker { min-width: 0; max-width: 100%; gap: 5px; }
.plot-picker button {
  padding: 0 14px;
  min-height: 32px;
  font-size: 13px;
  font-weight: 600;
  color: var(--muted);
  background: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-control);
  box-shadow: none;
}
.plot-picker button:hover, .plot-picker button[aria-pressed="true"] {
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 10%, transparent);
}
.plot-picker button[aria-pressed="true"] {
  border-color: color-mix(in srgb, var(--accent) 35%, transparent);
}
.plot-attachments { width: 172px; max-width: 100%; }
.plot-result-panel :deep(.afv-image-trigger img) { max-height: var(--plot-preview-height, 440px); }
.plot-result-panel :deep(.afv-action-btn) { min-height: 32px; font-size: 13px; }

.plot-empty-card {
  padding: 28px 16px;
  border: 0;
  background: transparent;
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 6px;
}

.plot-empty-card strong {
  font-size: 13.5px;
  color: var(--text-primary);
}

.plot-empty-card p {
  margin: 0;
  font-size: 12.5px;
  color: var(--text-muted);
  line-height: 1.6;
}

.plot-detail-meta {
  margin: 0;
  font-size: 12px;
  color: var(--text-muted);
}

</style>
