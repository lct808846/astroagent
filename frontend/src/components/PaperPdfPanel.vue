<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import {
  papersApi,
  triggerBlobDownload,
  type PaperCompileDiagnostic,
  type PaperCompileJobDetail,
  type PaperCompileJobSummary,
  type PaperRole,
  type PaperSynctexBox,
} from '../api/papers'
import { useI18n } from '../stores/locale'
import { usePaperSettings } from '../stores/paperSettings'

const props = defineProps<{
  paperId: string
  myRole: PaperRole
  canDownload: boolean
  currentVersionNumber: number
  latestCompile: PaperCompileJobSummary | null
  lastSuccessfulCompile: PaperCompileJobSummary | null
  compilerReady: boolean
  compiling: boolean
  logsForcedOpen?: boolean
  compactPreviewActive?: boolean
}>()

const emit = defineEmits<{
  compile: []
  'jump-diagnostic': [diag: PaperCompileDiagnostic]
  'download-source': []
  'ask-ai-diagnose': []
  'synctex-forward-request': []
  'synctex-inverse': [payload: { page: number; x: number; y: number }]
  error: [message: string]
  toast: [message: string]
}>()

const { bi, intlLocale } = useI18n()
const { settings: paperSettings } = usePaperSettings()

const PaperMobilePdf = defineAsyncComponent(() => import('./PaperMobilePdf.vue'))
const PaperInteractivePdf = defineAsyncComponent(() => import('./PaperInteractivePdf.vue'))
const interactivePdfRef = ref<{ highlightBoxes?: (page: number, boxes: PaperSynctexBox[]) => Promise<void> } | null>(null)
const compactPreviewQuery = typeof window !== 'undefined' ? window.matchMedia('(max-width: 980px)') : undefined
const compactPreview = ref(compactPreviewQuery?.matches ?? false)
const updateCompactPreview = (event: MediaQueryListEvent) => { compactPreview.value = event.matches }
onMounted(() => compactPreviewQuery?.addEventListener('change', updateCompactPreview))

const pdfFile = shallowRef<Blob>()
const pdfUrl = ref('')
const pdfJobId = ref('')
const pdfVersionNumber = ref<number | null>(null)
const loadingPdf = ref(false)
const logOpen = ref(false)
const rawLogOpen = ref(false)
const diagFilter = ref<'all' | 'error' | 'warning'>('all')
const logDetail = ref<PaperCompileJobDetail | null>(null)
const loadingLog = ref(false)
let pdfLoadToken = 0

const pdfViewerSrc = computed(() => {
  if (!pdfUrl.value) return ''
  if (paperSettings.pdfFitMode === '100') return `${pdfUrl.value}#zoom=100`
  if (paperSettings.pdfFitMode === 'Fit') return `${pdfUrl.value}#view=Fit`
  return `${pdfUrl.value}#view=FitH`
})
const canCompile = computed(() => props.myRole === 'owner' || props.myRole === 'editor')
const activeCompile = computed(() => props.latestCompile || props.lastSuccessfulCompile)
const isRunning = computed(
  () =>
    props.compiling ||
    props.latestCompile?.status === 'queued' ||
    props.latestCompile?.status === 'running',
)
const latestFailed = computed(
  () => props.latestCompile?.status === 'failed' || props.latestCompile?.status === 'timeout',
)
const isStalePdf = computed(() => {
  if (!props.lastSuccessfulCompile) return false
  if (latestFailed.value) return true
  return props.lastSuccessfulCompile.version_number < props.currentVersionNumber
})
const errorDiags = computed(() =>
  (activeCompile.value?.diagnostics || []).filter(d => d.severity === 'error'),
)
const warnDiags = computed(() =>
  (activeCompile.value?.diagnostics || []).filter(d => d.severity === 'warning'),
)
const filteredDiags = computed(() => {
  const all = activeCompile.value?.diagnostics || []
  if (diagFilter.value === 'error') return all.filter(d => d.severity === 'error')
  if (diagFilter.value === 'warning') return all.filter(d => d.severity === 'warning')
  return all
})

function revokePdfUrl() {
  pdfFile.value = undefined
  if (pdfUrl.value) {
    URL.revokeObjectURL(pdfUrl.value)
    pdfUrl.value = ''
    pdfJobId.value = ''
    pdfVersionNumber.value = null
  }
}

async function loadPdfForJob(job: PaperCompileJobSummary | null) {
  if (!job || !job.has_pdf) {
    pdfLoadToken++
    loadingPdf.value = false
    revokePdfUrl()
    return
  }
  if (pdfJobId.value === job.id && pdfUrl.value) return
  const token = ++pdfLoadToken
  loadingPdf.value = true
  try {
    const { blob, versionNumber } = await papersApi.previewPdfBlob(props.paperId, job.id)
    if (token !== pdfLoadToken) return
    revokePdfUrl()
    pdfFile.value = blob
    pdfUrl.value = URL.createObjectURL(blob)
    pdfJobId.value = job.id
    pdfVersionNumber.value = versionNumber ?? job.version_number
  } catch (err) {
    if (token !== pdfLoadToken) return
    emit('error', err instanceof Error ? err.message : bi('PDF 预览加载失败。', 'Failed to load PDF preview.'))
  } finally {
    if (token === pdfLoadToken) loadingPdf.value = false
  }
}

async function ensureLogDetail() {
  const job = props.latestCompile || props.lastSuccessfulCompile
  if (!job) return
  if (logDetail.value?.id === job.id && logDetail.value.status === job.status) return
  loadingLog.value = true
  try {
    logDetail.value = await papersApi.compileDetail(props.paperId, job.id)
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('读取编译日志失败。', 'Failed to load compile log.'))
  } finally {
    loadingLog.value = false
  }
}

async function toggleLogDrawer() {
  logOpen.value = !logOpen.value
  if (logOpen.value) await ensureLogDetail()
}

async function openLogs() {
  logOpen.value = true
  await ensureLogDetail()
}

async function toggleRawLog() {
  rawLogOpen.value = !rawLogOpen.value
  if (rawLogOpen.value) await ensureLogDetail()
}

async function downloadCurrentPdf() {
  const target = props.lastSuccessfulCompile
  if (!target || !target.has_pdf) return
  try {
    const { blob, filename } = await papersApi.downloadPdfBlob(props.paperId, target.id)
    triggerBlobDownload(blob, filename)
    emit('toast', bi(`已下载编译成品 ${filename}`, `Downloaded ${filename}`))
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('下载 PDF 失败。', 'Failed to download PDF.'))
  }
}

function openPdfInNewTab() {
  if (!pdfUrl.value) return
  window.open(pdfUrl.value, '_blank', 'noopener,noreferrer')
}

watch(
  () => props.lastSuccessfulCompile?.id,
  () => {
    void loadPdfForJob(props.lastSuccessfulCompile)
  },
  { immediate: true },
)

watch(
  () => [props.latestCompile?.id, props.latestCompile?.status] as const,
  ([id, status]) => {
    if (status === 'failed' || status === 'timeout') {
      if (paperSettings.autoOpenLogsOnError) logOpen.value = true
      if (id) void ensureLogDetail()
    } else if (status === 'succeeded') {
      logOpen.value = false
      logDetail.value = null
    }
  },
  { immediate: true },
)

watch(
  () => props.logsForcedOpen,
  forced => {
    if (forced) void openLogs()
  },
)

const hasSynctex = computed(() => Boolean(props.lastSuccessfulCompile?.has_synctex))

async function highlightSynctex(page: number, boxes: PaperSynctexBox[]) {
  logOpen.value = false
  await interactivePdfRef.value?.highlightBoxes?.(page, boxes)
}

onBeforeUnmount(() => {
  pdfLoadToken++
  compactPreviewQuery?.removeEventListener('change', updateCompactPreview)
  revokePdfUrl()
})

defineExpose({ toggleLogDrawer, openLogs, highlightSynctex })
</script>

<template>
  <div class="paper-pdf-panel">
    <!-- Aligned 36px PDF Sub-Header (matches File Tree & Editor Tabs height 1:1) -->
    <div class="ov-pdf-header">
      <div class="ov-pdf-header-left">
        <b class="ov-pdf-pane-title">{{ bi('PDF 预览', 'PDF Preview') }}</b>
        <span
          v-if="lastSuccessfulCompile"
          class="ui-pill ov-pdf-ver-pill"
          :class="isStalePdf ? 'ui-pill-warning' : 'ui-pill-success'"
          :title="latestFailed
            ? bi(`最新源码 v${latestCompile?.version_number} 编译失败，当前保留展示历史成功版 v${pdfVersionNumber ?? lastSuccessfulCompile.version_number}`, `Latest v${latestCompile?.version_number} failed; showing previous successful v${pdfVersionNumber ?? lastSuccessfulCompile.version_number}`)
            : bi(`当前 PDF 对应源码版本 v${pdfVersionNumber ?? lastSuccessfulCompile.version_number}`, `Compiled from source v${pdfVersionNumber ?? lastSuccessfulCompile.version_number}`)"
        >
          <span class="ui-dot" aria-hidden="true" />
          <template v-if="latestFailed">
            {{ bi(`历史 v${pdfVersionNumber ?? lastSuccessfulCompile.version_number} · v${latestCompile?.version_number} 失败`, `Prev v${pdfVersionNumber ?? lastSuccessfulCompile.version_number} · v${latestCompile?.version_number} failed`) }}
          </template>
          <template v-else-if="isStalePdf">
            {{ bi(`PDF v${pdfVersionNumber ?? lastSuccessfulCompile.version_number} · 源码 v${currentVersionNumber}`, `PDF v${pdfVersionNumber ?? lastSuccessfulCompile.version_number} · Src v${currentVersionNumber}`) }}
          </template>
          <template v-else>
            v{{ pdfVersionNumber ?? lastSuccessfulCompile.version_number }}<template v-if="lastSuccessfulCompile.duration_ms"> · {{ (lastSuccessfulCompile.duration_ms / 1000).toFixed(1) }}s</template>
          </template>
        </span>
        <span v-else class="ov-pdf-idle-tag">
          {{ bi('未编译', 'Not compiled') }}
        </span>
      </div>

      <div class="ov-pdf-header-right">
        <button
          v-if="hasSynctex && pdfFile"
          type="button"
          class="ov-pdf-icon-btn"
          :title="bi('从当前源码行定位到 PDF (Ctrl+Shift+J)', 'Sync source cursor to PDF (Ctrl+Shift+J)')"
          @click="emit('synctex-forward-request')"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" /><circle cx="12" cy="12" r="2.2" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3" /></svg>
        </button>

        <button
          type="button"
          class="ov-pdf-icon-btn"
          :class="{ active: logOpen, 'has-error': errorDiags.length > 0 }"
          :disabled="!activeCompile"
          :title="bi('查看编译日志与错误定位', 'Logs and output diagnostics')"
          @click="toggleLogDrawer"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" /><path d="M14 2v6h6M8 13h8M8 17h5" /></svg>
          <span v-if="errorDiags.length" class="ov-badge-dot is-danger">{{ errorDiags.length }}</span>
          <span v-else-if="warnDiags.length" class="ov-badge-dot is-warn">{{ warnDiags.length }}</span>
        </button>

        <button
          type="button"
          class="ov-pdf-icon-btn"
          :disabled="!canDownload || !lastSuccessfulCompile"
          :title="canDownload ? bi('下载编译 PDF', 'Download compiled PDF') : bi('当前角色未获下载授权', 'Download permission not granted')"
          @click="downloadCurrentPdf"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3" /></svg>
        </button>

        <button
          type="button"
          class="ov-pdf-icon-btn"
          :disabled="!canDownload"
          :title="canDownload ? bi('下载完整源码 ZIP', 'Download source ZIP') : bi('当前角色未获下载授权', 'Download permission not granted')"
          @click="emit('download-source')"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 8v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8M23 3H1v5h22V3ZM10 12h4" /></svg>
        </button>

        <button
          v-if="pdfUrl"
          type="button"
          class="ov-pdf-icon-btn"
          :title="bi('在新窗口打开 PDF', 'Open PDF in new tab')"
          @click="openPdfInNewTab"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6M15 3h6v6M10 14 21 3" /></svg>
        </button>
      </div>
    </div>

    <div v-if="isRunning" class="paper-compile-progress" role="status" aria-live="polite">
      <div class="paper-compile-shimmer-bar" aria-hidden="true" />
      <div class="paper-compile-progress-copy">
        <b>{{ bi('隔离 XeLaTeX 编译中…', 'Compiling in offline XeLaTeX sandbox…') }}</b>
        <span class="small muted">{{ bi('已固化源码快照，无网络只读执行 XeLaTeX / BibTeX。', 'Frozen snapshot running XeLaTeX / BibTeX without network access.') }}</span>
      </div>
    </div>

    <!-- Overleaf-Style Full-Pane Logs & Diagnostics View (cleanly toggles with PDF canvas) -->
    <div v-if="logOpen && activeCompile" class="ov-log-panel">
      <div class="ov-log-toolbar">
        <div class="ov-log-toolbar-left">
          <b>{{ latestFailed ? bi('编译报错与定位', 'Compile Errors') : bi('编译日志与诊断', 'Logs & Diagnostics') }}</b>
          <span class="ov-log-meta-chip mono">v{{ activeCompile.version_number }} · {{ activeCompile.main_file }}</span>
          <span v-if="activeCompile.finished_at" class="ov-log-time">
            {{ new Date(activeCompile.finished_at).toLocaleTimeString(intlLocale) }}
          </span>
        </div>
        <div class="ov-log-toolbar-right">
          <button
            v-if="errorDiags.length || warnDiags.length || latestFailed"
            type="button"
            class="paper-mini-btn ov-log-ai-btn"
            @click="emit('ask-ai-diagnose')"
          >
            ✦ {{ bi('AI 诊断修复', 'AI Fix') }}
          </button>
          <button type="button" class="paper-ghost-btn" :class="{ active: rawLogOpen }" @click="toggleRawLog">
            {{ rawLogOpen ? bi('隐藏原始日志', 'Hide Raw') : bi('原始日志', 'Raw Log') }}
          </button>
          <button type="button" class="ov-btn-emerald is-sm" @click="logOpen = false">
            {{ bi('返回 PDF', 'Back to PDF') }}
          </button>
        </div>
      </div>

      <div v-if="activeCompile.diagnostics.length" class="ov-log-filters" role="tablist">
        <button
          type="button"
          class="ov-log-filter-chip"
          :class="{ active: diagFilter === 'all' }"
          @click="diagFilter = 'all'"
        >
          {{ bi('全部', 'All') }}
          <span>{{ activeCompile.diagnostics.length }}</span>
        </button>
        <button
          type="button"
          class="ov-log-filter-chip is-error"
          :class="{ active: diagFilter === 'error' }"
          @click="diagFilter = 'error'"
        >
          {{ bi('错误', 'Errors') }}
          <span>{{ errorDiags.length }}</span>
        </button>
        <button
          type="button"
          class="ov-log-filter-chip is-warning"
          :class="{ active: diagFilter === 'warning' }"
          @click="diagFilter = 'warning'"
        >
          {{ bi('警告', 'Warnings') }}
          <span>{{ warnDiags.length }}</span>
        </button>
      </div>

      <div class="ov-log-body">
        <p v-if="activeCompile.error_summary" class="notice paper-log-summary is-danger">
          {{ activeCompile.error_summary }}
        </p>

        <div v-if="filteredDiags.length" class="ov-diag-list">
          <button
            v-for="(diag, idx) in filteredDiags"
            :key="`${diag.file}-${diag.line}-${idx}`"
            type="button"
            class="ov-diag-card"
            :class="`is-${diag.severity}`"
            @click="emit('jump-diagnostic', diag)"
          >
            <div class="ov-diag-head">
              <span class="ov-diag-sev" :class="`is-${diag.severity}`">
                <i aria-hidden="true" />
                {{ diag.severity === 'error' ? bi('错误', 'Error') : bi('警告', 'Warning') }}
              </span>
              <span class="ov-diag-loc mono">
                {{ diag.file }}<template v-if="diag.line">:{{ diag.line }}</template>
              </span>
              <span class="ov-diag-arrow" aria-hidden="true">→</span>
            </div>
            <p class="ov-diag-msg">{{ diag.message }}</p>
            <code v-if="diag.detail" class="ov-diag-detail">{{ diag.detail }}</code>
          </button>
        </div>

        <div v-else-if="!activeCompile.error_summary" class="ov-log-clean">
          <div class="ov-log-clean-badge" aria-hidden="true">✓</div>
          <b>{{ activeCompile.diagnostics.length ? bi('当前筛选下无诊断条目', 'No entries in this filter') : bi('编译干净通过', 'Clean Build') }}</b>
          <p class="small muted">
            {{ activeCompile.diagnostics.length ? bi('切换上方筛选胶囊可查看其他告警或错误。', 'Switch filters above to view other messages.') : bi('本次 XeLaTeX 编译未产生错误或告警，可随时展开「原始日志」复核。', 'Zero errors or warnings from the final XeLaTeX pass. Open Raw Log anytime to inspect full output.') }}
          </p>
        </div>

        <div v-if="rawLogOpen" class="paper-raw-log-wrap">
          <p v-if="loadingLog" class="small muted">{{ bi('正在加载完整日志…', 'Loading full compile log…') }}</p>
          <pre v-else class="paper-raw-log">{{ logDetail?.log_text || bi('暂无日志输出。', 'No log output.') }}</pre>
        </div>
      </div>
    </div>

    <div v-else class="paper-pdf-canvas">
      <div v-if="loadingPdf" class="ui-empty-inline">
        <p class="thinking-shimmer-text">{{ bi('正在加载编译 PDF 预览…', 'Loading compiled PDF preview…') }}</p>
      </div>
      <PaperMobilePdf
        v-else-if="compactPreview && compactPreviewActive && pdfFile"
        :key="pdfJobId"
        :file="pdfFile"
      />
      <PaperInteractivePdf
        v-else-if="!compactPreview && pdfFile"
        ref="interactivePdfRef"
        :key="pdfJobId"
        :file="pdfFile"
        :has-synctex="hasSynctex"
        :default-fit-mode="paperSettings.pdfFitMode"
        @inverse-jump="payload => emit('synctex-inverse', payload)"
      />
      <div v-else-if="!pdfViewerSrc" class="ui-empty-inline paper-pdf-empty">
        <div class="paper-empty-glyph" aria-hidden="true">
          <svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" /><path d="M14 2v6h6M9 13h6M9 17h4" /></svg>
        </div>
        <p v-if="latestFailed">
          {{ bi('最新编译失败，请点击上方日志图标查看报错并跳转对应源码行。', 'Latest compile failed. Open Logs above to inspect errors and jump to source.') }}
        </p>
        <p v-else-if="!canCompile">
          {{ bi('作者尚未编译生成 PDF，编译完成后将实时呈现在此处。', 'No PDF has been compiled yet. It will appear here automatically once compiled.') }}
        </p>
        <p v-else>
          {{ bi('点击上方绿色「重新编译」按钮（或按 Ctrl+Enter），在隔离 XeLaTeX 环境中生成排版预览。', 'Click "Recompile" above (or press Ctrl+Enter) to generate the typeset PDF in the offline XeLaTeX sandbox.') }}
        </p>
        <button
          v-if="canCompile && compilerReady"
          type="button"
          class="ov-recompile-btn"
          :disabled="isRunning"
          @click="emit('compile')"
        >
          {{ isRunning ? bi('编译中…', 'Compiling…') : bi('立即编译 PDF', 'Compile PDF') }}
        </button>
      </div>
    </div>
  </div>
</template>
