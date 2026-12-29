<script setup lang="ts">
import { publicFailureLabel } from '../utils/publicRunErrors'
import { localDate } from '../utils/scientificDisplay'
import { artifactKind, deckPreview, latestArtifacts, primaryArtifact } from '../canvas-artifacts'
import { ACCOUNT_SCOPE } from '../api/resourceScope'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { ArtifactDownloadError, downloadArtifact } from '../utils/artifactDownload'
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { api, apiUrl, download, safeLink } from '../api'
import { literatureApi } from '../api/literature'
import type { SandboxLanguage } from '../api/sandbox'
import { tablesApi } from '../api/tables'
import { workspaceApi, type WorkspaceFileItem } from '../api/workspace'
import { sessionFetch } from '../session-http'
import { useAttachments } from '../stores/attachments'
import { useAgentRuns } from '../stores/agentRuns'
import { useDirectPlots } from '../stores/directPlots'
import { useI18n } from '../stores/locale'
import { getConversationResultView, readStoredTool, setConversationResultView, type SavedResultViewState } from '../conversation-panel-state'
import type { AnalysisDataset, ArtifactInfo, ChatAttachment, Manifest, PlotSpec, Turn } from '../types'
import type { ArtifactPreviewItem } from './ArtifactFileViewer.vue'
import MarkdownAnswer from './MarkdownAnswer'
import SaveToProjectDialog from './SaveToProjectDialog.vue'
import RunFilePreview from './RunFilePreview.vue'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const ArtifactFileViewer = defineAsyncComponent(() => import('./ArtifactFileViewer.vue'))
const ComputeResultPanel = defineAsyncComponent(() => import('./ComputeResultPanel.vue'))
const PlotResultPanel = defineAsyncComponent(() => import('./PlotResultPanel.vue'))
const AgentPlanPanel = defineAsyncComponent(() => import('./AgentPlanPanel.vue'))
const RunDetailInspector = defineAsyncComponent(() => import('./RunDetailInspector.vue'))
const TableResultPanel = defineAsyncComponent(() => import('./TableResultPanel.vue'))
const WorkspaceFileTree = defineAsyncComponent(() => import('./WorkspaceFileTree.vue'))
const SandboxTerminalPanel = defineAsyncComponent(() => import('./SandboxTerminalPanel.vue'))

export type ResultViewKey = 'overview' | 'sources' | 'plan' | 'run' | 'diff' | 'workspace' | 'terminal' | 'compute' | 'plot' | 'tables' | 'gaia' | 'vizier' | 'ads' | 'simbad' | 'files' | 'export'

interface ScopedComputeEntry {
  key: string
  turnId: string
  title: string
  engine: string
  particles: number
  duration: number
  projectId: string
  taskId: string
}

interface ScopedPlotEntry {
  key: string
  turnId: string
  title: string
  engine: string
  chart: string
  projectId: string
  runId: string
  files: string[]
}

interface ScopedTableEntry {
  key: string
  turnId: string
  title: string
  operator: string
  projectId: string
  datasetId: string
  runId: string
}

interface ScopedQueryEntry {
  key: string
  turnId: string
  kind: 'gaia' | 'vizier' | 'ads' | 'simbad'
  title: string
  subtitle: string
}

const props = withDefaults(defineProps<{
  turn: Turn | null
  turns?: Turn[]
  conversationId?: string
  historical: boolean
  artifactPath?: string
  heading?: string
  disableExport?: boolean
  dismissible?: boolean
  pending?: boolean
  visible?: boolean
  projectId?: string
  projectScopedBrowse?: boolean
  focusKind?: 'turn' | 'canvas' | 'plan' | 'run' | 'diff' | 'workspace' | 'terminal' | 'compute' | 'plot' | 'tables' | 'files' | 'gaia' | 'vizier' | 'ads' | 'simbad'
  focusNonce?: number
  focusFileId?: string
  focusBatchIndex?: number | null
  focusRunId?: string
  focusStepId?: string
  focusArtifactId?: string
  computeTaskId?: string
  plotRunId?: string
  plotTitle?: string
  plotFiles?: string[]
  tableDatasetId?: string
  tableRunId?: string
  maximized?: boolean
  resizable?: boolean
}>(), {
  visible: true,
  turns: undefined,
  conversationId: undefined,
  artifactPath: undefined,
  heading: undefined,
  projectId: undefined,
  focusKind: undefined,
  focusNonce: undefined,
  focusFileId: undefined,
  focusBatchIndex: undefined,
  focusRunId: undefined,
  focusStepId: undefined,
  focusArtifactId: undefined,
  computeTaskId: undefined,
  plotRunId: undefined,
  plotTitle: undefined,
  plotFiles: undefined,
  tableDatasetId: undefined,
  tableRunId: undefined,
})

const emit = defineEmits<{
  'update:maximized': [value: boolean]
  close: []
  'resize-start': [event: PointerEvent]
  'resize-step': [delta: number]
  'resize-reset': []
  'select-turn': [turnId: string]
  'select-compute-task': [taskId: string]
  'select-plot-run': [runId: string]
  'select-table-dataset': [datasetId: string]
  'select-table-run': [runId: string]
}>()

const attachmentsStore = useAttachments()
const agentRunsStore = useAgentRuns()
const directPlotsStore = useDirectPlots()
const { bi, intlLocale } = useI18n()
const directPlotToast = ref('')
const saveDialog = ref<InstanceType<typeof SaveToProjectDialog> | null>(null)

const view = ref<ResultViewKey>('overview')
const activeAgentRunId = ref('')
const activeAgentStepId = ref('')
const activeAgentArtifactId = ref('')
const vizierIndex = ref(0)
const vizierPage = ref(0)
const activeFileId = ref('')
const activeFileScope = ref<'all' | 'figures'>('all')
const activeComputeProjectId = ref('')
const activeComputeTaskId = ref('')
const activePlotProjectId = ref('')
const activePlotRunId = ref('')
const activePlotTitle = ref('')
const activePlotFiles = ref<string[]>([])
const activeTableProjectId = ref('')
const activeTableDatasetId = ref('')
const activeTableRunId = ref('')

const page = ref(0)
const index = ref(0)
const kinds = ref<PlotSpec['kind'][]>([])
const artifact = ref<ArtifactInfo | null>(null)
const manifest = ref<Manifest | null>(null)
const exportDialog = ref<HTMLDialogElement | null>(null)
const busy = ref(false)
let generation = 0
const error = ref('')

function openExportDialog() {
  const el = exportDialog.value
  if (!el || el.open) return
  el.showModal()
}

function closeExportDialog() {
  const el = exportDialog.value
  if (el?.open) void closeDialogWithMotion(el)
}


const isStandaloneSnapshot = computed(() => Boolean(props.artifactPath || props.disableExport))
const conversationTurns = computed<Turn[]>(() => {
  if (props.turns !== undefined) return props.turns.filter(t => !props.conversationId || t.conversation_id === props.conversationId)
  return props.turn ? [props.turn] : []
})

const response = computed(() => props.turn?.response)

// V1.9 Personal literature library status & manual saving for ADS results
const savedLiterature = ref<Record<string, string>>({})
const savingPaperKey = ref('')
const literatureNotice = ref<Record<string, { kind: 'success' | 'error'; message: string }>>({})
let statusCheckToken = 0

const allAdsBibcodes = computed(() => {
  const codes: string[] = []
  for (const batch of response.value?.literature_results || []) {
    for (const paper of batch.papers || []) {
      if (paper.bibcode) codes.push(paper.bibcode)
    }
  }
  return Array.from(new Set(codes))
})

const turnLiteratureReceiptKey = computed(() =>
  [...(props.turn?.literature_receipts || []), ...(response.value?.literature_receipts || [])]
    .map(r => `${r.receipt_id}:${r.added_count}:${r.already_saved_count}`)
    .join('|'),
)

async function refreshLiteratureStatus() {
  const codes = allAdsBibcodes.value
  const token = ++statusCheckToken
  if (!codes.length) {
    savedLiterature.value = {}
    return
  }
  try {
    const res = await literatureApi.status(codes)
    if (token === statusCheckToken) {
      savedLiterature.value = res.saved || {}
    }
  } catch {
    // Non-blocking status check; user can still click save manually.
  }
}

function makeRequestUuid(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, ch => {
    const rand = (Math.random() * 16) | 0
    return (ch === 'x' ? rand : (rand & 0x3) | 0x8).toString(16)
  })
}

async function saveAdsPaper(batchIndex: number, paperIndex: number, bibcode: string) {
  if (!props.turn || savingPaperKey.value) return
  const key = `${batchIndex}:${bibcode}`
  savingPaperKey.value = key
  const nextNotice = { ...literatureNotice.value }
  delete nextNotice[key]
  literatureNotice.value = nextNotice
  try {
    const snapshotMatch = props.artifactPath?.match(
      /^\/api\/v1\/projects\/([^/]+)\/snapshots\/([^/]+)\/artifacts$/,
    )
    const receipt = await literatureApi.add({
      client_request_id: makeRequestUuid(),
      batch_index: batchIndex,
      paper_indices: [paperIndex],
      note: '',
      ...(snapshotMatch
        ? { project_id: snapshotMatch[1], snapshot_id: snapshotMatch[2] }
        : { conversation_id: props.turn.conversation_id, turn_id: props.turn.turn_id }),
    })
    const receiptItems = receipt.items || []
    const entry = receiptItems.find(item => item.bibcode === bibcode) || receiptItems[0]
    if (entry?.item_id) {
      savedLiterature.value = { ...savedLiterature.value, [bibcode]: entry.item_id }
      literatureNotice.value = {
        ...literatureNotice.value,
        [key]: {
          kind: 'success',
          message: entry.status === 'already_saved' ? bi('该文献已在您的文献库中。', 'Already in your literature library.') : bi('已加入个人文献库。', 'Added to personal literature library.'),
        },
      }
    } else {
      literatureNotice.value = {
        ...literatureNotice.value,
        [key]: {
          kind: 'error',
          message: entry?.reason || bi('未能通过 ADS 核验，未写入文献库。', 'ADS verification failed; not added.'),
        },
      }
    }
  } catch (reason) {
    literatureNotice.value = {
      ...literatureNotice.value,
      [key]: {
        kind: 'error',
        message: reason instanceof Error ? reason.message : bi('加入文献库失败，请稍后重试。', 'Failed to add paper to library.'),
      },
    }
  } finally {
    savingPaperKey.value = ''
  }
}

watch([allAdsBibcodes, turnLiteratureReceiptKey, () => props.visible], ([, , isVisible]) => {
  literatureNotice.value = {}
  if (!isVisible) return
  void refreshLiteratureStatus()
}, { immediate: true })

const gaia = computed(() => response.value?.gaia_results?.[index.value])
const querySucceeded = computed(() => gaia.value?.status === 'success' || gaia.value?.status === 'not_found')
const hasPlotData = computed(() => gaia.value?.status === 'success' && !!gaia.value.data?.length)
const plotDestination = computed(() => {
  const snapshot = props.artifactPath?.match(/^\/api\/v1\/projects\/([^/]+)\/snapshots\/([^/]+)\/artifacts$/)
  return snapshot
    ? { path: '/workbench', query: { tool: 'plot', project: snapshot[1], plot_snapshot: snapshot[2], plot_query: String(index.value) } }
    : { path: `/conversations/${props.turn?.conversation_id}`, query: { tool: 'plot', plot_turn: props.turn?.turn_id, plot_query: String(index.value) } }
})
const fields = computed(() => (gaia.value?.data?.[0] ? Object.keys(gaia.value.data[0]) : []))
const rows = computed(() => gaia.value?.data?.slice(page.value * 20, (page.value + 1) * 20) || [])
const names = computed<Record<string, string>>(() => ({
  proper_motion: bi('自行散点图', 'Proper Motion Scatter'),
  parallax_histogram: bi('视差直方图', 'Parallax Histogram'),
  observed_cmd: bi('观测颜色—星等图', 'Observed Color-Magnitude Diagram'),
}))
const reasons = computed<Record<string, string>>(() => ({
  insufficient_data: bi('有效数据不足', 'Insufficient valid data'),
  query_not_successful: bi('查询未成功', 'Query unsuccessful'),
  unrepresentable_range: bi('数值范围无法绘制', 'Unrepresentable range'),
  render_failed: bi('图片生成失败', 'Render failed'),
}))
const statLabels = computed<Record<string, string>>(() => ({
  parallax: bi('视差 (parallax)', 'Parallax'),
  pmra: bi('赤经自行 (pmra)', 'PM RA (pmra)'),
  pmdec: bi('赤纬自行 (pmdec)', 'PM Dec (pmdec)'),
  phot_g_mean_mag: bi('G 波段星等', 'G Magnitude'),
  bp_rp: bi('BP − RP 色指数', 'BP − RP Color'),
  radial_velocity: bi('视向速度 (RV)', 'Radial Velocity (RV)'),
}))

// 1. User-uploaded files strictly scoped to THIS conversation (turns + staged composer files)
const conversationUploads = computed<ArtifactPreviewItem[]>(() => {
  // Depend on focusNonce so newly attached/sent items refresh reactively
  void props.focusNonce
  const seen = new Set<string>()
  const list: ArtifactPreviewItem[] = []
  const pushAttachment = (att: ChatAttachment, originLabel: string) => {
    const dedupeKey = `${att.sha256}:${att.filename}`
    if (seen.has(dedupeKey)) return
    seen.add(dedupeKey)
    const raw = attachmentsStore.rawFile(att.sha256)
    const isImageAtt = Boolean(att.media_type?.startsWith('image/') && att.image_data_url)
    list.push({
      id: `upload:${dedupeKey}`,
      name: att.filename,
      subtitle: `${originLabel} · ${formatBytesShort(att.size)}`,
      category: isImageAtt ? 'image' : undefined,
      mediaType: att.media_type,
      url: isImageAtt ? (att.image_data_url ?? undefined) : undefined,
      blob: raw,
      text: att.text,
    })
  }
  if (!isStandaloneSnapshot.value) {
    const scope = props.conversationId || 'draft'
    for (const staged of attachmentsStore.ready(scope)) {
      pushAttachment(staged, bi('待发送附件', 'Staged attachment'))
    }
  }
  for (let i = conversationTurns.value.length - 1; i >= 0; i--) {
    const t = conversationTurns.value[i]!
    const timeLabel = new Date(t.received_at).toLocaleTimeString(intlLocale.value, { hour: '2-digit', minute: '2-digit' })
    for (const att of t.attachments || []) {
      pushAttachment(att, bi(`本对话上传 · ${timeLabel}`, `Uploaded · ${timeLabel}`))
    }
  }
  return list
})

// 2. Model-generated N-body simulations strictly scoped to THIS conversation
const conversationComputeEntries = computed<ScopedComputeEntry[]>(() => {
  void props.focusNonce
  const list: ScopedComputeEntry[] = []
  const seenTasks = new Set<string>()
  for (let i = conversationTurns.value.length - 1; i >= 0; i--) {
    const t = conversationTurns.value[i]!
    const proposals = t.response?.nbody_proposals || []
    proposals.forEach((proposal, idx) => {
      const saved = readStoredTool(`astroagent.chat_nbody.${t.turn_id}.${idx}`)
      const taskId = saved?.taskId || ''
      const projectId = saved?.projectId || props.projectId || ''
      if (taskId) seenTasks.add(taskId)
      list.push({
        key: `nbody:${t.turn_id}:${idx}`,
        turnId: t.turn_id,
        title: proposal.name || bi('N 体模拟', 'N-Body Simulation'),
        engine: proposal.engine === 'petar' ? 'PeTar' : 'REBOUND',
        particles: proposal.particles.length,
        duration: proposal.duration,
        projectId,
        taskId,
      })
    })
  }
  if (props.computeTaskId && !seenTasks.has(props.computeTaskId)) {
    list.unshift({
      key: `nbody-active:${props.computeTaskId}`,
      turnId: props.turn?.turn_id || '',
      title: bi('N 体模拟实验', 'N-Body Experiment'),
      engine: 'REBOUND',
      particles: 0,
      duration: 0,
      projectId: props.projectId || '',
      taskId: props.computeTaskId,
    })
  }
  return list
})

const executedComputeTaskIds = computed(() =>
  conversationComputeEntries.value.map(item => item.taskId).filter(Boolean),
)

const activeConversationScope = computed(() =>
  (props.conversationId ?? props.turn?.conversation_id) || 'draft',
)

const runningDirectPlots = computed(() =>
  directPlotsStore.runningFor(activeConversationScope.value),
)

const activeDirectPlotError = computed(() => {
  const err = directPlotsStore.lastError
  if (!err || err.conversationId !== activeConversationScope.value) return null
  return err
})

// 3. Model-generated & direct scientific plots strictly scoped to THIS conversation
const conversationPlotEntries = computed<ScopedPlotEntry[]>(() => {
  void props.focusNonce
  const list: ScopedPlotEntry[] = []
  const seenRuns = new Set<string>()
  // Do not leak historical draft-scope direct plots into a fresh New Chat canvas.
  if (activeConversationScope.value !== 'draft') {
    for (const direct of directPlotsStore.completedFor(activeConversationScope.value)) {
      if (!direct.runId || seenRuns.has(direct.runId)) continue
      seenRuns.add(direct.runId)
      list.push({
        key: `plot-direct:${direct.runId}`,
        turnId: props.turn?.turn_id || '',
        title: direct.title || bi('科研绘图产物', 'Plot Outputs'),
        engine: 'Python',
        chart: 'figure',
        projectId: direct.projectId || props.projectId || '',
        runId: direct.runId,
        files: direct.files || [],
      })
    }
  }
  for (let i = conversationTurns.value.length - 1; i >= 0; i--) {
    const t = conversationTurns.value[i]!
    const proposals = t.response?.plot_proposals || []
    proposals.forEach((proposal, idx) => {
      const saved = readStoredTool(`astroagent.chat_plot.${t.turn_id}.${idx}`)
      const runId = saved?.runId || ''
      const projectId = saved?.projectId || props.projectId || ''
      if (runId) seenRuns.add(runId)
      list.push({
        key: `plot:${t.turn_id}:${idx}`,
        turnId: t.turn_id,
        title: proposal.title || bi('科研绘图', 'Scientific Plot'),
        engine: proposal.engine === 'gnuplot' ? 'Gnuplot' : 'Python',
        chart: proposal.chart,
        projectId,
        runId,
        files: runId === props.plotRunId && props.plotFiles?.length ? props.plotFiles : [],
      })
    })
  }
  if (props.plotRunId && !seenRuns.has(props.plotRunId)) {
    list.unshift({
      key: `plot-active:${props.plotRunId}`,
      turnId: props.turn?.turn_id || '',
      title: props.plotTitle || bi('科研绘图产物', 'Plot Outputs'),
      engine: 'Python',
      chart: 'figure',
      projectId: props.projectId || '',
      runId: props.plotRunId,
      files: props.plotFiles || [],
    })
  }
  return list
})

const executedPlotRunIds = computed(() =>
  conversationPlotEntries.value.map(item => item.runId).filter(Boolean),
)

// 3b. Model-generated table analysis executions scoped to THIS conversation
const conversationTableEntries = computed<ScopedTableEntry[]>(() => {
  void props.focusNonce
  const cid = activeConversationScope.value
  if (isStandaloneSnapshot.value || cid === 'draft') return []
  const list: ScopedTableEntry[] = []
  const seenRuns = new Set<string>()
  for (let i = conversationTurns.value.length - 1; i >= 0; i--) {
    const t = conversationTurns.value[i]!
    if (t.conversation_id !== cid) continue
    const proposals = t.response?.table_analysis_proposals || []
    proposals.forEach((proposal, idx) => {
      const saved = readStoredTool(`astroagent.chat_table.${t.turn_id}.${idx}`)
      if (!saved?.runId || seenRuns.has(saved.runId)) return
      seenRuns.add(saved.runId)
      list.push({
        key: `table:${t.turn_id}:${idx}`,
        turnId: t.turn_id,
        title: proposal.title || bi('数据表分析', 'Table Analysis'),
        operator: proposal.operator,
        projectId: saved.projectId || proposal.project_id || props.projectId || '',
        datasetId: saved.datasetId || proposal.dataset_id || '',
        runId: saved.runId,
      })
    })
  }
  return list
})

// 4. Astronomical query outputs strictly scoped to THIS conversation
const conversationQueryEntries = computed<ScopedQueryEntry[]>(() => {
  const list: ScopedQueryEntry[] = []
  for (let i = conversationTurns.value.length - 1; i >= 0; i--) {
    const t = conversationTurns.value[i]!
    const res = t.response
    if (!res) continue
    if (res.gaia_results?.length) {
      const totalRows = res.gaia_results.reduce((acc, g) => acc + (g.returned_count || 0), 0)
      list.push({
        key: `gaia:${t.turn_id}`,
        turnId: t.turn_id,
        kind: 'gaia',
        title: bi(`Gaia 星表查询 (${res.gaia_results.length})`, `Gaia Query (${res.gaia_results.length})`),
        subtitle: res.gaia_results.every(g => g.status === 'error')
          ? bi('未取得数据', 'Query failed')
          : bi(`${totalRows} 行测量数据 · 表格与统计`, `${totalRows} rows · table & statistics`),
      })
    }
    if (res.vizier_results?.length) {
      const totalRows = res.vizier_results.reduce((acc, v) => acc + (v.returned_count || 0), 0)
      const firstCat = res.vizier_results[0]?.catalog_id || 'VizieR'
      list.push({
        key: `vizier:${t.turn_id}`,
        turnId: t.turn_id,
        kind: 'vizier',
        title: `VizieR · ${firstCat}${res.vizier_results.length > 1 ? ` (${res.vizier_results.length})` : ''}`,
        subtitle: res.vizier_results.every(g => g.status === 'error')
          ? bi('查询失败，未取得数据', 'Query failed; no data retrieved')
          : bi(`${totalRows} 行星表检索数据`, `${totalRows} catalog rows`),
      })
    }
    if (res.literature_results?.length) {
      const papers = res.literature_results.reduce((acc, l) => acc + (l.papers?.length || 0), 0)
      list.push({
        key: `ads:${t.turn_id}`,
        turnId: t.turn_id,
        kind: 'ads',
        title: bi('NASA ADS 文献检索', 'NASA ADS Literature'),
        subtitle: bi(`${papers} 篇论文元数据与摘要`, `${papers} paper(s) with metadata & abstracts`),
      })
    }
    if (res.results?.length) {
      const firstObj = res.results[0]?.object_name || bi('天体', 'Object')
      list.push({
        key: `simbad:${t.turn_id}`,
        turnId: t.turn_id,
        kind: 'simbad',
        title: `SIMBAD · ${firstObj}${res.results.length > 1 ? bi(` 等 ${res.results.length} 个`, ` +${res.results.length - 1}`) : ''}`,
        subtitle: res.results.every(item => item.status === 'error')
          ? bi('查询失败，未取得数据', 'Query failed; no data retrieved')
          : bi('坐标、天体类型与光谱信息', 'Coordinates, object type & spectrum'),
      })
    }
  }
  return list
})

const quickExportFigureFiles = computed<ArtifactPreviewItem[]>(() =>
  (artifact.value?.figures || []).map(fig => ({
    id: `fig:${fig.figure_id}`,
    name: `${names.value[fig.kind] || fig.kind}.png`,
    subtitle: bi('本轮快速导出图表', 'Quick export figure'),
    category: 'image',
    mediaType: 'image/png',
    url: apiUrl(fig.url),
  })),
)

// Uploaded inputs share the overview tab, but open only after an explicit click.
const attachmentDialog = ref<HTMLDialogElement | null>(null)
const attachmentPreviewId = ref('')
const attachmentPreview = computed(() => conversationUploads.value.find(file => file.id === attachmentPreviewId.value))
const attachmentPreviewItems = computed(() => attachmentPreview.value ? [attachmentPreview.value] : [])

async function openAttachmentPreview(id: string) {
  if (!conversationUploads.value.some(file => file.id === id)) return
  attachmentPreviewId.value = id
  await nextTick()
  if (attachmentPreviewId.value === id && attachmentPreview.value && props.visible && !attachmentDialog.value?.open) {
    attachmentDialog.value?.showModal()
  }
}

function closeAttachmentPreview() {
  if (attachmentDialog.value?.open) void closeDialogWithMotion(attachmentDialog.value)
}

function resetAttachmentPreview() {
  if (!attachmentDialog.value?.open) attachmentPreviewId.value = ''
}

watch(() => props.visible, visible => {
  if (!visible) {
    attachmentDialog.value?.close()
    attachmentPreviewId.value = ''
  }
})
watch(attachmentPreview, file => {
  if (!file && attachmentDialog.value?.open) attachmentDialog.value.close()
})

const hasTurnDataTabs = computed(() =>
  Boolean(
    response.value?.gaia_results?.length ||
    response.value?.vizier_results?.length ||
    response.value?.literature_results?.length ||
    response.value?.results?.length,
  ),
)

const turnDataTabs = computed<Array<{ key: ResultViewKey; label: string; count?: number }>>(() => {
  const list: Array<{ key: ResultViewKey; label: string; count?: number }> = []
  if (response.value?.gaia_results?.length) {
    list.push({ key: 'gaia', label: 'Gaia', count: response.value.gaia_results.length })
  }
  if (response.value?.vizier_results?.length) {
    list.push({ key: 'vizier', label: 'VizieR', count: response.value.vizier_results.length })
  }
  if (response.value?.literature_results?.length) {
    const paperTotal = response.value.literature_results.reduce((acc, q) => acc + (q.papers?.length || 0), 0)
    list.push({ key: 'ads', label: bi('ADS 文献', 'NASA ADS'), count: paperTotal || response.value.literature_results.length })
  }
  if (response.value?.results?.length) {
    list.push({ key: 'simbad', label: 'SIMBAD', count: response.value.results.length })
  }
  if (!props.disableExport && hasTurnDataTabs.value) {
    list.push({ key: 'export', label: bi('导出', 'Export') })
  }
  return list
})

const conversationAgentRuns = computed(() =>
  props.conversationId && !isStandaloneSnapshot.value
    ? agentRunsStore.runsForConversation(props.conversationId).map(item => item.snapshot) : [],
)

const effectiveComputeProjectId = computed(() => activeComputeProjectId.value || props.projectId || ACCOUNT_SCOPE)
const effectiveComputeTaskId = computed(() => activeComputeTaskId.value || props.computeTaskId || executedComputeTaskIds.value[0] || '')
const effectivePlotProjectId = computed(() => activePlotProjectId.value || props.projectId || ACCOUNT_SCOPE)
const effectivePlotRunId = computed(() => activePlotRunId.value || props.plotRunId || executedPlotRunIds.value[0] || '')
const effectiveTableProjectId = computed(() => activeTableProjectId.value || props.projectId || ACCOUNT_SCOPE)
const effectiveTableDatasetId = computed(() => activeTableDatasetId.value || props.tableDatasetId || '')
const effectiveTableRunId = computed(() => activeTableRunId.value || props.tableRunId || '')

const projectDatasets = ref<AnalysisDataset[]>([])
let projectDatasetsSeq = 0

const conversationDatasets = computed(() => {
  const cid = activeConversationScope.value
  if (isStandaloneSnapshot.value || cid === 'draft') return []
  const runIds = new Set(conversationTableEntries.value.map(entry => entry.runId))
  return projectDatasets.value.filter(ds => {
    const origin = ds.lineage.origin?.conversation_id
    if (origin) return origin === cid
    return !!ds.lineage.run_id && runIds.has(ds.lineage.run_id)
  })
})

const workspaceScope = computed<{ kind: 'project' | 'conversation'; id: string } | null>(() => {
  if (props.projectId && props.projectId !== ACCOUNT_SCOPE) {
    return { kind: 'project', id: props.projectId }
  }
  const cid = props.conversationId || props.turn?.conversation_id || ''
  if (cid && !isStandaloneSnapshot.value) {
    return { kind: 'conversation', id: cid }
  }
  return null
})

// --- Research Canvas live workspace sync & visual Spotlight ---
const workspaceFiles = ref<WorkspaceFileItem[]>([])
const workspaceRefreshKey = ref(0)
const selectedWorkspaceFileId = ref('')
const selectedWorkspacePath = ref('')
const sandboxHandoffLanguage = ref<SandboxLanguage | undefined>(undefined)
const sandboxHandoffPath = ref<string | undefined>(undefined)
const sandboxHandoffCode = ref<string | undefined>(undefined)
const sandboxHandoffNonce = ref(0)

const spotlightDocFile = ref<WorkspaceFileItem | null>(null)
const spotlightDocContent = ref('')
const selectedSpotlightKey = ref('')
const previewError = ref('')
const artifactDownloading = ref(false)
const figureBlobUrls = ref<Record<string, string>>({})
const lightboxDialog = ref<HTMLDialogElement | null>(null)
const lightboxItem = ref<{ title: string; subtitle: string; imageUrl: string; downloadUrl: string; pdfUrl?: string } | null>(null)

let wsSyncSeq = 0
let docSyncSeq = 0

function revokeAllFigureBlobs() {
  for (const url of Object.values(figureBlobUrls.value)) {
    URL.revokeObjectURL(url)
  }
  figureBlobUrls.value = {}
}

onBeforeUnmount(() => {
  revokeAllFigureBlobs()
})

interface CanvasFigureItem {
  key: string
  kind: 'sandbox_image' | 'plot_run' | 'quick_export'
  title: string
  subtitle: string
  path?: string
  previewUrl?: string
  downloadUrl?: string
  pdfUrl?: string
  plotEntry?: ScopedPlotEntry
  quickFileId?: string
}

const sandboxRunArtifacts = computed(() =>
  latestArtifacts(conversationAgentRuns.value.flatMap(run => run.artifacts || [])).reverse(),
)
const previewSheets = computed(() => {
  const sheets = new Map<string, string>()
  const ids = new Set<string>()
  for (const deck of sandboxRunArtifacts.value) {
    const sheet = deckPreview(deck, sandboxRunArtifacts.value)
    if (deck.preview_url && sheet?.preview_url) {
      sheets.set(deck.id, sheet.preview_url)
      ids.add(sheet.id)
    }
  }
  return { sheets, ids }
})

const canvasFigures = computed<CanvasFigureItem[]>(() => {
  const list: CanvasFigureItem[] = []
  const pdfByStem = new Map<string, string>()

  for (const art of sandboxRunArtifacts.value) {
    const rawName = (art.path || art.title || '').split('/').pop() || ''
    const lower = `${art.run_id}:${art.step_id || ''}:${rawName.toLowerCase()}`
    if (lower.endsWith('.pdf') && art.preview_url) {
      pdfByStem.set(lower.replace(/\.pdf$/, ''), art.preview_url)
    }
  }

  for (const art of sandboxRunArtifacts.value) {
    const rawName = (art.path || art.title || '').split('/').pop() || ''
    const lower = `${art.run_id}:${art.step_id || ''}:${rawName.toLowerCase()}`
    if (artifactKind(art) !== 'sandbox-fig' || !art.preview_url || previewSheets.value.ids.has(art.id)) continue
    const stem = lower.replace(/\.(png|svg|jpe?g|webp)$/, '')
    list.push({
      key: `sandbox-fig:${art.id}`,
      kind: 'sandbox_image',
      title: art.title || rawName || bi('图件', 'Figure'),
      subtitle: art.path || '',
      path: art.path,
      previewUrl: art.preview_url,
      downloadUrl: art.source_ref?.type === 'catalog_plot' && art.source_ref.allow_download !== 'true'
        ? undefined : `${art.preview_url}?download=1`,
      pdfUrl: pdfByStem.get(stem) ? `${pdfByStem.get(stem)}?download=1` : undefined,
    })
  }

  for (const entry of conversationPlotEntries.value.filter(i => i.runId)) {
    list.push({
      key: `plot-fig:${entry.runId}`,
      kind: 'plot_run',
      title: entry.title,
      subtitle: `${entry.engine} · ${bi('PNG / PDF / 复现脚本', 'PNG / PDF / Script')}`,
      plotEntry: entry,
    })
  }

  for (const fig of quickExportFigureFiles.value) {
    list.push({
      key: `quick-fig:${fig.id}`,
      kind: 'quick_export',
      title: fig.name,
      subtitle: bi('快速诊断图', 'Quick diagnostic figure'),
      previewUrl: fig.url,
      downloadUrl: fig.url,
      quickFileId: fig.id,
    })
  }

  return list
})

const canvasDeliverableArtifacts = computed(() => sandboxRunArtifacts.value.filter(art => artifactKind(art) === 'file'))
const canvasHtmlArtifacts = computed(() => sandboxRunArtifacts.value.filter(art => artifactKind(art) === 'html'))

const primaryMarkdownFile = computed<WorkspaceFileItem | null>(() => {
  const mds = workspaceFiles.value.filter(f => /\.(md|markdown)$/i.test(f.path))
  if (!mds.length) return null
  const score = (f: WorkspaceFileItem) => {
    const p = f.path.toLowerCase()
    if (p.includes('report') || p.includes('summary') || p.includes('综述') || p.includes('报告')) return 3
    if (p.startsWith('results/') || p.startsWith('manuscript/')) return 2
    return 1
  }
  return [...mds].sort((a, b) => score(b) - score(a) || b.updated_at.localeCompare(a.updated_at))[0] || null
})

interface SpotlightCandidate {
  key: string
  kind: 'figure' | 'plot' | 'markdown' | 'html' | 'file'
  sheetUrl?: string
  fileUrl?: string
  fileMediaType?: string
  fileSizeBytes?: number
  label: string
  badge: string
  figure?: CanvasFigureItem
  docFile?: WorkspaceFileItem
  htmlTitle?: string
  htmlUrl?: string
  htmlDownloadUrl?: string
}

const spotlightCandidates = computed<SpotlightCandidate[]>(() => {
  const items: SpotlightCandidate[] = []
  for (const fig of canvasFigures.value) {
    if (fig.kind === 'sandbox_image' || fig.kind === 'quick_export') {
      items.push({
        key: fig.key,
        kind: 'figure',
        label: fig.title,
        badge: fig.title.split('.').pop()?.toUpperCase() || 'IMG',
        figure: fig,
      })
    } else if (fig.kind === 'plot_run') {
      items.push({
        key: fig.key,
        kind: 'plot',
        label: fig.title,
        badge: 'PLOT',
        figure: fig,
      })
    }
  }
  for (const art of canvasDeliverableArtifacts.value) {
    if (!art.preview_url) continue
    items.push({
      key: `file:${art.id}`,
      kind: 'file',
      label: art.path.split('/').pop() || art.title,
      sheetUrl: previewSheets.value.sheets.get(art.id),
      badge: art.mime_type === 'application/pdf' ? 'PDF' : (art.path || art.title).split('.').pop()!.toUpperCase(),
      fileUrl: art.preview_url,
      fileMediaType: art.mime_type,
      fileSizeBytes: art.size_bytes,
    })
  }
  for (const htmlArt of canvasHtmlArtifacts.value) {
    if (!htmlArt.preview_url) continue
    items.push({
      key: `html:${htmlArt.id}`,
      kind: 'html',
      label: htmlArt.title || htmlArt.path.split('/').pop() || 'interactive.html',
      badge: 'HTML',
      htmlTitle: htmlArt.path || htmlArt.title || 'interactive.html',
      htmlUrl: apiUrl(htmlArt.preview_url),
      htmlDownloadUrl: `${htmlArt.preview_url}?download=1`,
      fileMediaType: htmlArt.mime_type,
      fileSizeBytes: htmlArt.size_bytes,
    })
  }
  if (primaryMarkdownFile.value) {
    const name = primaryMarkdownFile.value.path.split('/').pop() || primaryMarkdownFile.value.path
    items.push({
      key: `doc:${primaryMarkdownFile.value.id}`,
      kind: 'markdown',
      label: name,
      badge: 'MD',
      docFile: primaryMarkdownFile.value,
    })
  }
  return items
})

const activeSpotlight = computed<SpotlightCandidate | null>(() => {
  if (!spotlightCandidates.value.length) return null
  if (selectedSpotlightKey.value) {
    const match = spotlightCandidates.value.find(c => c.key === selectedSpotlightKey.value)
    return match || null
  }
  const latest = [...conversationAgentRuns.value].reverse().find(r => r.artifacts.some(artifactKind))
  const primary = latest && primaryArtifact(latest.artifacts)
  return spotlightCandidates.value.find(c => c.key === `${primary && artifactKind(primary)}:${primary?.id}`)
    || spotlightCandidates.value[0] || null
})

interface ProvenanceChip {
  key: string
  tone: 'simbad' | 'gaia' | 'vizier' | 'ads' | 'compute' | 'table'
  badge: string
  label: string
  action: () => void
}

const provenanceChips = computed<ProvenanceChip[]>(() => {
  const chips: ProvenanceChip[] = []
  const simbadNames: string[] = []
  let simbadEntry: ScopedQueryEntry | null = null
  let gaiaRows = 0
  let gaiaEntry: ScopedQueryEntry | null = null
  let vizierRows = 0
  let vizierCat = ''
  let vizierEntry: ScopedQueryEntry | null = null
  let adsPapers = 0
  let adsEntry: ScopedQueryEntry | null = null

  for (const t of conversationTurns.value) {
    const res = t.response
    if (!res) continue
    for (const obj of res.results || []) {
      if (obj.object_name && !simbadNames.includes(obj.object_name)) simbadNames.push(obj.object_name)
    }
    for (const g of res.gaia_results || []) gaiaRows += g.returned_count || 0
    for (const v of res.vizier_results || []) {
      vizierRows += v.returned_count || 0
      if (!vizierCat && v.catalog_id) vizierCat = v.catalog_id
    }
    for (const l of res.literature_results || []) adsPapers += l.papers?.length || 0
  }

  for (const q of conversationQueryEntries.value) {
    if (q.kind === 'simbad' && !simbadEntry) simbadEntry = q
    if (q.kind === 'gaia' && !gaiaEntry) gaiaEntry = q
    if (q.kind === 'vizier' && !vizierEntry) vizierEntry = q
    if (q.kind === 'ads' && !adsEntry) adsEntry = q
  }

  if (simbadEntry) {
    const head = simbadNames[0] || bi('目标天体', 'Target')
    chips.push({
      key: 'prov:simbad',
      tone: 'simbad',
      badge: 'SIMBAD',
      label: simbadNames.length > 1 ? `${head} +${simbadNames.length - 1}` : head,
      action: () => openQueryEntry(simbadEntry!),
    })
  }
  if (gaiaEntry) {
    chips.push({
      key: 'prov:gaia',
      tone: 'gaia',
      badge: response.value?.gaia_results?.[0]?.release || 'Gaia',
      label: bi(`${gaiaRows} 颗源`, `${gaiaRows} sources`),
      action: () => openQueryEntry(gaiaEntry!),
    })
  }
  if (vizierEntry) {
    chips.push({
      key: 'prov:vizier',
      tone: 'vizier',
      badge: 'VizieR',
      label: vizierCat ? `${vizierCat} · ${vizierRows}` : bi(`${vizierRows} 行`, `${vizierRows} rows`),
      action: () => openQueryEntry(vizierEntry!),
    })
  }
  if (adsEntry) {
    chips.push({
      key: 'prov:ads',
      tone: 'ads',
      badge: 'ADS',
      label: bi(`${adsPapers} 篇文献`, `${adsPapers} papers`),
      action: () => openQueryEntry(adsEntry!),
    })
  }
  const firstCompute = conversationComputeEntries.value.find(c => c.taskId)
  if (firstCompute) {
    chips.push({
      key: 'prov:compute',
      tone: 'compute',
      badge: 'N-Body',
      label: firstCompute.title,
      action: () => openComputeEntry(firstCompute),
    })
  }
  if (conversationTableEntries.value.length || conversationDatasets.value.length) {
    const total = conversationTableEntries.value.length + conversationDatasets.value.length
    chips.push({
      key: 'prov:tables',
      tone: 'table',
      badge: bi('数据表', 'Tables'),
      label: bi(`${total} 份`, `${total}`),
      action: () => {
        if (conversationTableEntries.value[0]) openTableEntry(conversationTableEntries.value[0])
        else if (conversationDatasets.value[0]) void openTablesView(conversationDatasets.value[0].project_id ?? ACCOUNT_SCOPE, conversationDatasets.value[0].id)
      },
    })
  }
  return chips
})

const sourceLinks = computed(() => {
  const links = new Map<string, string>()
  // These exact links are already reachable inside structured source details.
  // Never filter by provider or hostname: a distinct web citation must remain.
  const structuredLinks = new Set<string>()
  const remember = (raw: string | undefined) => {
    const url = raw && safeLink(raw)
    if (url) structuredLinks.add(url)
  }
  for (const turn of conversationTurns.value) {
    const res = turn.response
    for (const batch of res?.literature_results || []) {
      remember(batch.source?.url)
      for (const paper of batch.papers || []) remember(paper.source?.url)
    }
    for (const result of res?.gaia_results || []) remember(result.source?.url)
    for (const result of res?.results || []) remember(result.source?.url)
    for (const result of res?.vizier_results || []) remember(result.cds_url)
  }
  for (const turn of [...conversationTurns.value].reverse()) {
    for (const source of turn.response?.sources || []) {
      const url = safeLink(source.url)
      if (!url || links.has(url) || structuredLinks.has(url)) continue
      const title = (source as { title?: string }).title?.trim()
      links.set(url, title || source.name || url)
    }
  }
  return links
})

const fileGroups = computed(() => {
  const items = spotlightCandidates.value.filter(c => c.kind !== 'markdown')
  const data = (item: SpotlightCandidate) => ['CSV', 'TSV', 'XLSX'].includes(item.badge)
  return [
    { title: bi('交付文件', 'Deliverables'), items: items.filter(c => !c.figure && !data(c)) },
    { title: bi('数据表', 'Data tables'), items: items.filter(data) },
    { title: bi('图片与图表', 'Images and figures'), items: items.filter(c => c.figure) },
  ].filter(group => group.items.length)
})
// Uploaded input material must not inflate the generated/workspace file count.
const fileCount = computed(() => workspaceFiles.value.length
  + fileGroups.value.reduce((total, group) => total + group.items.length, 0))
const uploadCount = computed(() => conversationUploads.value.length)
const previewChoices = computed(() => {
  const items = spotlightCandidates.value
  return items.some(c => c.badge === 'PPTX')
    ? items.filter(c => !c.figure || c.key === activeSpotlight.value?.key) : items
})

const isEvidenceView = computed(() =>
  ['gaia', 'vizier', 'ads', 'simbad', 'tables', 'compute', 'export'].includes(view.value),
)

const activeDockKey = computed(() => {
  if (view.value === 'workspace' || view.value === 'terminal') return 'workspace'
  if (['sources', 'gaia', 'vizier', 'simbad', 'ads'].includes(view.value)) return 'sources'
  return 'overview'
})
const showCanvasDock = computed(() => !isStandaloneSnapshot.value && !props.projectScopedBrowse)
const dockTabs = computed(() => [
  { key: 'overview', label: bi('预览', 'Preview'), count: 0 },
  { key: 'workspace', label: bi('文件', 'Files'), count: fileCount.value },
  { key: 'sources', label: bi('来源', 'Sources'), count: 0 },
] as const)
const workspaceExpanded = ref(false)
watch(workspaceExpanded, (open, previous) => {
  if (!open && previous && view.value === 'workspace') void syncCanvasWorkspace()
})
defineExpose({ editing: computed(() => view.value === 'terminal' || (view.value === 'workspace' && workspaceExpanded.value)) })
const bodyElement = ref<HTMLElement>()
watch([view, selectedSpotlightKey], () => { if (bodyElement.value) bodyElement.value.scrollTop = 0 }, { flush: 'post' })

function selectDockTab(tab: 'overview' | 'workspace' | 'sources') {
  if (tab === 'overview') {
    backToOverview()
  } else {
    workspaceExpanded.value = false
    view.value = tab
  }
}

function openWorkspaceFileInCanvas(file: WorkspaceFileItem) {
  workspaceExpanded.value = true
  selectedWorkspaceFileId.value = file.id
  selectedWorkspacePath.value = file.path
  view.value = 'workspace'
}

function handleRunWorkspaceScript(payload: { language: SandboxLanguage; entryPath: string; code: string }) {
  sandboxHandoffLanguage.value = payload.language
  sandboxHandoffPath.value = payload.entryPath
  sandboxHandoffCode.value = payload.code
  sandboxHandoffNonce.value++
  view.value = 'terminal'
}

function workspaceFileBadge(path: string): { tag: string; cls: string } {
  const ext = (path.split('.').pop() || '').toLowerCase()
  if (ext === 'py') return { tag: 'PY', cls: 'is-compute' }
  if (ext === 'md' || ext === 'markdown') return { tag: 'MD', cls: 'is-ads' }
  if (ext === 'csv' || ext === 'tsv') return { tag: ext.toUpperCase(), cls: 'is-gaia' }
  if (ext === 'ipynb') return { tag: 'NB', cls: 'is-compute' }
  if (['png', 'svg', 'jpg', 'jpeg', 'webp'].includes(ext)) return { tag: 'IMG', cls: 'is-image' }
  if (ext === 'pptx') return { tag: 'PPTX', cls: 'is-pptx' }
  if (ext === 'docx') return { tag: 'DOCX', cls: 'is-docx' }
  if (ext === 'xlsx') return { tag: 'XLSX', cls: 'is-xlsx' }
  if (ext === 'html' || ext === 'htm') return { tag: 'HTML', cls: 'is-html' }
  if (ext === 'pdf') return { tag: 'PDF', cls: 'is-pdf' }
  if (ext === 'json') return { tag: 'JSON', cls: 'is-simbad' }
  return { tag: (ext || 'FILE').slice(0, 4).toUpperCase(), cls: 'is-file' }
}

function formatBytesShort(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function openFigureLightbox(fig: CanvasFigureItem) {
  const resolved = figureBlobUrls.value[fig.key] || (fig.kind === 'quick_export' ? fig.previewUrl : '')
  if (!resolved) return
  lightboxItem.value = {
    title: fig.title,
    subtitle: fig.subtitle,
    imageUrl: resolved,
    downloadUrl: fig.downloadUrl || '',
    pdfUrl: fig.pdfUrl,
  }
  lightboxDialog.value?.showModal()
}

function closeFigureLightbox() {
  if (lightboxDialog.value?.open) void closeDialogWithMotion(lightboxDialog.value)
}

async function triggerAuthenticatedDownload(url: string, filename?: string, mediaType?: string, sizeBytes?: number) {
  if (artifactDownloading.value) return
  artifactDownloading.value = true
  previewError.value = ''
  try {
    await downloadArtifact(url, filename || 'artifact', { mediaType, sizeBytes })
  } catch (error) {
    previewError.value = error instanceof ArtifactDownloadError && error.code === 'download_timeout'
      ? bi('产物下载连接超时，请重新点击下载。', 'Artifact download timed out. Please try again.')
      : error instanceof ArtifactDownloadError && error.code === 'download_invalid'
        ? bi('接收到的文件不完整或格式不符，请重新下载。', 'The downloaded file was incomplete or invalid. Please try again.')
        : bi('产物下载失败，请稍后重试。', 'Failed to download artifact.')
  } finally {
    artifactDownloading.value = false
  }
}

async function syncCanvasWorkspace() {
  const seq = ++wsSyncSeq
  if (!props.visible || !workspaceScope.value) {
    if (!workspaceScope.value) {
      workspaceFiles.value = []
      spotlightDocFile.value = null
      spotlightDocContent.value = ''
    }
    return
  }
  try {
    const res = await workspaceApi.tree(workspaceScope.value.kind, workspaceScope.value.id)
    if (seq !== wsSyncSeq) return
    workspaceFiles.value = res.files || []
    workspaceRefreshKey.value++
  } catch {
    // Non-blocking background sync.
  }
}

const runActivityFingerprint = computed(() =>
  conversationAgentRuns.value
    .map(r => `${r.id}:${r.state}:${r.artifacts.length}`)
    .join('|'),
)

watch(
  [workspaceScope, () => props.visible, runActivityFingerprint],
  ([scope], [prev]) => {
    if (scope?.id !== prev?.id || scope?.kind !== prev?.kind) {
      workspaceFiles.value = []
      workspaceExpanded.value = false
      spotlightDocContent.value = ''
    }
    void syncCanvasWorkspace()
  },
  { immediate: true },
)

watch(
  [primaryMarkdownFile, workspaceScope, () => props.visible && view.value === 'overview' && activeSpotlight.value?.kind === 'markdown'],
  async ([doc, scope, vis]) => {
    const seq = ++docSyncSeq
    if (!vis || !doc || !scope) {
      spotlightDocFile.value = null
      spotlightDocContent.value = ''
      return
    }
    if (spotlightDocFile.value?.id === doc.id && spotlightDocFile.value?.current_version === doc.current_version && spotlightDocContent.value) {
      return
    }
    try {
      const detail = await workspaceApi.getFile(scope.kind, scope.id, doc.id)
      if (seq !== docSyncSeq) return
      spotlightDocFile.value = doc
      spotlightDocContent.value = detail.content || ''
    } catch {
      if (seq === docSyncSeq) {
        spotlightDocFile.value = null
        spotlightDocContent.value = ''
      }
    }
  },
  { immediate: true },
)

watch(
  () => props.visible && view.value === 'overview' ? activeSpotlight.value?.figure : undefined,
  async (fig, _, onCleanup) => {
    if (!fig?.previewUrl || figureBlobUrls.value[fig.key]) return
    previewError.value = ''
    const controller = new AbortController()
    const { signal } = controller
    onCleanup(() => controller.abort())
    try {
      const targetUrl = fig.previewUrl.startsWith('http') ? fig.previewUrl : apiUrl(fig.previewUrl)
      const res = await sessionFetch(targetUrl, { signal })
      if (!res.ok) throw new Error(String(res.status))
      const blob = await res.blob()
      if (signal.aborted) return
      figureBlobUrls.value[fig.key] = URL.createObjectURL(blob)
    } catch {
      if (!signal.aborted) previewError.value = bi('无法加载图片', 'Cannot load image')
    }
  },
  { immediate: true },
)

const hasPreviewItems = computed(() =>
  workspaceFiles.value.length > 0 ||
  canvasFigures.value.length > 0 ||
  canvasDeliverableArtifacts.value.length > 0 ||
  canvasHtmlArtifacts.value.length > 0 ||
  uploadCount.value > 0 ||
  conversationComputeEntries.value.some(item => !!item.taskId) ||
  conversationPlotEntries.value.some(item => !!item.runId) ||
  runningDirectPlots.value.length > 0 ||
  conversationTableEntries.value.length > 0 ||
  conversationDatasets.value.length > 0 ||
  Boolean(artifact.value?.figures?.length),
)
const sourceOnly = computed(() => !isStandaloneSnapshot.value && !props.projectScopedBrowse
  && !hasPreviewItems.value && (conversationQueryEntries.value.length > 0 || sourceLinks.value.size > 0))

// On initial or delayed source hydration, show actual source rows instead of
// an empty preview. Explicit Preview clicks remain usable while the pane is open.
watch([() => props.visible, sourceOnly], ([visible, onlySources]) => {
  if (visible && onlySources && view.value === 'overview') view.value = 'sources'
})

const canShowBackToOverview = computed(() =>
  !isStandaloneSnapshot.value
  && !props.projectScopedBrowse
  && !['overview', 'workspace', 'terminal', 'sources'].includes(view.value)
  && !isEvidenceView.value,
)

async function refreshProjectDatasets() {
  if (!props.visible) return
  const pid = effectiveTableProjectId.value
  const seq = ++projectDatasetsSeq
  const cid = activeConversationScope.value
  if (isStandaloneSnapshot.value || cid === 'draft' || !pid) {
    projectDatasets.value = []
    return
  }
  try {
    const page = await tablesApi.list(pid, { conversationId: cid, limit: 40 })
    if (seq === projectDatasetsSeq) {
      projectDatasets.value = page.datasets || []
    }
  } catch {
    if (seq === projectDatasetsSeq) {
      projectDatasets.value = []
    }
  }
}

watch(
  [effectiveTableProjectId, activeConversationScope, isStandaloneSnapshot, () => props.focusNonce, () => props.tableDatasetId, () => props.visible],
  () => {
    void refreshProjectDatasets()
  },
  { immediate: true },
)

function saveCurrentGaiaToProject() {
  if (!props.turn || !gaia.value) return
  const currentTurn = props.turn
  const queryIdx = index.value
  void saveDialog.value?.open({
    title: bi('将 Gaia 查询结果保存到项目', 'Save Gaia Result to Project'),
    defaultName: `${gaia.value.release || 'Gaia DR4'} (${gaia.value.returned_count} rows)`,
    defaultProjectId: props.projectId && props.projectId !== ACCOUNT_SCOPE ? props.projectId : '',
    onSave: async (targetProjectId, name) => {
      const saved = await tablesApi.importFromGaia(targetProjectId, {
        source_kind: 'turn',
        conversation_id: currentTurn.conversation_id,
        turn_id: currentTurn.turn_id,
        query_index: queryIdx,
        name: name || undefined,
        save_as_durable: true,
        idempotency_key: `gaia:${currentTurn.conversation_id}:${currentTurn.turn_id}:${queryIdx}:${targetProjectId}`,
      })
      directPlotToast.value = bi(
        `已保存到项目数据表：${saved.name}${saved.version_label ? ` (${saved.version_label})` : ''}`,
        `Saved to project tables: ${saved.name}${saved.version_label ? ` (${saved.version_label})` : ''}`,
      )
    },
  })
}

function saveCurrentVizierToProject() {
  if (!props.turn || !activeVizier.value) return
  const currentTurn = props.turn
  const queryIdx = vizierIndex.value
  const catId = activeVizier.value.catalog_id
  void saveDialog.value?.open({
    title: bi('将 VizieR 星表保存到项目', 'Save VizieR Result to Project'),
    defaultName: `VizieR ${catId} (${activeVizier.value.returned_count} rows)`,
    defaultProjectId: props.projectId && props.projectId !== ACCOUNT_SCOPE ? props.projectId : '',
    onSave: async (targetProjectId, name) => {
      const saved = await tablesApi.importFromVizierTurn(targetProjectId, {
        conversation_id: currentTurn.conversation_id,
        turn_id: currentTurn.turn_id,
        query_index: queryIdx,
        name: name || undefined,
        save_as_durable: true,
        idempotency_key: `vizier:${currentTurn.conversation_id}:${currentTurn.turn_id}:${queryIdx}:${targetProjectId}`,
      })
      directPlotToast.value = bi(
        `已保存到项目数据表：${saved.name}${saved.version_label ? ` (${saved.version_label})` : ''}`,
        `Saved to project tables: ${saved.name}${saved.version_label ? ` (${saved.version_label})` : ''}`,
      )
    },
  })
}

const dynamicHeading = computed(() => {
  if (props.heading) return props.heading
  if (view.value === 'plan') return bi('任务计划与约束', 'Research Plan & Constraints')
  if (view.value === 'run') return bi('执行记录详情', 'Run Details')
  if (view.value === 'diff') return bi('文件与脚本差异', 'File & Script Diff')
  if (view.value === 'terminal') return bi('运行脚本', 'Run script')
  if (view.value === 'compute') return props.projectScopedBrowse ? bi('空间 N 体模拟记录', 'Space N-Body Runs') : bi('N 体模拟结果', 'N-Body Simulation')
  if (view.value === 'plot') return activePlotTitle.value || props.plotTitle || bi('科研绘图画布', 'Scientific Plot')
  if (view.value === 'tables') return props.projectScopedBrowse ? bi('空间数据表与分析', 'Space Tables & Analysis') : bi('数据表与分析', 'Tables & Analysis')
  if (view.value === 'gaia') return bi((gaia.value?.release || 'Gaia') + ' 观测证据', (gaia.value?.release || 'Gaia') + ' Evidence')
  if (view.value === 'vizier') return bi('VizieR 星表证据', 'VizieR Catalog')
  if (view.value === 'ads') return bi('NASA ADS 学术文献', 'NASA ADS Literature')
  if (view.value === 'simbad') return bi('SIMBAD 天体目标', 'SIMBAD Objects')
  if (view.value === 'files') {
    if (activeFileScope.value === 'figures' || activeFileId.value.startsWith('fig:')) {
      return bi('快速诊断图表', 'Diagnostic Figures')
    }
    return bi('文件预览', 'File Preview')
  }
  if (view.value === 'export') return bi('快速图表与导出', 'Quick Figures & Export')
  return bi('科研画布', 'Research Canvas')
})

function openFile(id: string, scope: 'all' | 'figures' = 'figures') {
  activeFileId.value = id
  activeFileScope.value = scope
  view.value = 'files'
}

function openComputeEntry(entry: ScopedComputeEntry) {
  if (!entry.taskId) return
  activeComputeProjectId.value = entry.projectId
  activeComputeTaskId.value = entry.taskId
  view.value = 'compute'
}

function openPlotEntry(entry: ScopedPlotEntry) {
  if (!entry.runId) return
  activePlotProjectId.value = entry.projectId
  activePlotRunId.value = entry.runId
  activePlotTitle.value = entry.title
  activePlotFiles.value = entry.files
  view.value = 'plot'
}

watch(
  () => directPlotsStore.lastCompleted,
  completed => {
    if (!completed) return
    const job = completed.job
    if (job.conversationId !== activeConversationScope.value || !job.runId) return
    directPlotToast.value = bi(`科研图形「${job.title}」已生成`, `Figure "${job.title}" completed`)
    activePlotProjectId.value = job.projectId
    activePlotRunId.value = job.runId
    activePlotTitle.value = job.title
    activePlotFiles.value = [...job.files]
    emit('select-plot-run', job.runId)
    view.value = 'plot'
  },
)

async function openTablesView(projectId?: string, datasetId?: string, runId?: string) {
  const targetProject = projectId || props.projectId || ACCOUNT_SCOPE
  activeTableProjectId.value = targetProject
  activeTableDatasetId.value = datasetId || ''
  activeTableRunId.value = runId || ''
  view.value = 'tables'
}

function openTableEntry(entry: ScopedTableEntry) {
  void openTablesView(entry.projectId, entry.datasetId, entry.runId)
}

let pendingOverviewTarget: ResultViewKey | null = null

function openQueryEntry(entry: ScopedQueryEntry) {
  if (entry.turnId && entry.turnId !== props.turn?.turn_id) {
    pendingOverviewTarget = entry.kind
    emit('select-turn', entry.turnId)
  } else {
    pendingOverviewTarget = null
  }
  view.value = entry.kind
}

function formatNum(value: number | null | undefined, digits = 3) {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return Number(value.toFixed(digits)).toString()
}
function formatRange(minVal: unknown, maxVal: unknown, unit: string) {
  const hasMin = typeof minVal === 'number' && Number.isFinite(minVal)
  const hasMax = typeof maxVal === 'number' && Number.isFinite(maxVal)
  if (hasMin && hasMax) return `${formatNum(minVal)} ~ ${formatNum(maxVal)} ${unit}`.trim()
  if (hasMin) return `≥ ${formatNum(minVal)} ${unit}`.trim()
  if (hasMax) return `≤ ${formatNum(maxVal)} ${unit}`.trim()
  return ''
}
const gaiaConditions = computed(() => {
  const current = gaia.value
  if (!current) return [] as Array<{ label: string; value: string }>
  const q = (current.query || {}) as Record<string, unknown>
  const items: Array<{ label: string; value: string }> = []
  items.push({ label: bi('数据表', 'Table'), value: `${current.release} · ${current.table}` })
  if (q.mode === 'source_id') {
    items.push({ label: bi('查询模式', 'Query Mode'), value: `source_id: ${String(q.source_id || '—')}` })
  } else {
    items.push({ label: bi('中心坐标 (ICRS)', 'Center (ICRS)'), value: `RA ${formatNum(Number(q.ra_deg), 4)}°, Dec ${formatNum(Number(q.dec_deg), 4)}°` })
    items.push({ label: bi('半径 / 上限', 'Radius / Limit'), value: `${formatNum(Number(q.radius_arcmin), 2)} arcmin · max ${String(q.limit ?? '—')} rows` })
  }
  if (typeof q.ruwe_max === 'number') items.push({ label: bi('RUWE 上限', 'Max RUWE'), value: `≤ ${formatNum(q.ruwe_max, 2)}` })
  if (typeof q.parallax_snr_min === 'number') items.push({ label: bi('视差信噪比', 'Parallax SNR'), value: `ϖ/σϖ ≥ ${formatNum(q.parallax_snr_min, 1)}` })
  const plxRange = formatRange(q.parallax_min, q.parallax_max, 'mas')
  if (plxRange) items.push({ label: bi('视差筛选', 'Parallax Filter'), value: plxRange })
  const pmraRange = formatRange(q.pmra_min, q.pmra_max, 'mas/yr')
  if (pmraRange) items.push({ label: bi('pmRA 筛选', 'pmRA Filter'), value: pmraRange })
  const pmdecRange = formatRange(q.pmdec_min, q.pmdec_max, 'mas/yr')
  if (pmdecRange) items.push({ label: bi('pmDec 筛选', 'pmDec Filter'), value: pmdecRange })
  if (typeof q.g_mag_max === 'number') items.push({ label: bi('G 星等上限', 'Max G Mag'), value: `G ≤ ${formatNum(q.g_mag_max, 2)} mag` })
  return items
})
const gaiaStatRows = computed(() => {
  const stats = gaia.value?.analysis?.statistics
  if (!stats) return [] as Array<{ key: string; label: string; valid: number; total: number; median: string; range: string; unit: string }>
  return Object.entries(stats).map(([key, item]) => ({
    key,
    label: statLabels.value[key] || key,
    valid: item.valid_count,
    total: item.valid_count + item.missing_count,
    median: formatNum(item.median, 3),
    range: item.valid_count ? `${formatNum(item.minimum, 2)} ~ ${formatNum(item.maximum, 2)}` : '—',
    unit: item.unit || '',
  }))
})

function text(value: unknown): string {
  return value === null || value === undefined ? bi('未提供', 'N/A') : typeof value === 'object' ? JSON.stringify(value) : String(value)
}

function formatUtc(raw?: string | null): string {
  if (!raw) return '—'
  const match = raw.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})/)
  if (match) return `${match[1]} ${match[2]} UTC`
  return raw
}

// Source retrieval timestamps are UI metadata, not scientific epochs.
function formatSourceTime(raw?: string | null) {
  if (!raw || !Number.isFinite(new Date(raw).getTime())) return '—'
  return `${localDate(raw, intlLocale.value)} ${localDate(raw, intlLocale.value, true)}`
}

function queryStatusLabel(status?: string): string {
  if (status === 'success') return bi('检索成功', 'Success')
  if (status === 'not_found') return bi('无匹配', 'No Match')
  if (status === 'error') return bi('检索失败', 'Failed')
  return status || bi('未知', 'Unknown')
}

function adsSortLabel(sort?: string): string {
  if (sort === 'citation_count_desc') return bi('按被引降序', 'Citations desc')
  if (sort === 'date_desc') return bi('按日期降序', 'Date desc')
  if (sort === 'relevance') return bi('按相关性', 'Relevance')
  return sort || bi('默认排序', 'Default sort')
}

const showTurnTimestamp = computed(() =>
  Boolean(props.turn?.received_at && view.value === 'export'),
)

const gaiaMirrorLabel = computed(() => {
  const url = gaia.value?.source?.url || ''
  if (url.includes('ari.uni-heidelberg.de')) return bi('ARI 镜像', 'ARI Mirror')
  return ''
})

const activeVizier = computed(() => response.value?.vizier_results?.[vizierIndex.value])
const activeVizierRows = computed(() => activeVizier.value?.rows?.slice(vizierPage.value * 20, (vizierPage.value + 1) * 20) || [])
const vizierMirrorLabel = computed(() => {
  const url = activeVizier.value?.cds_url || activeVizier.value?.source?.url || ''
  if (url.includes('cfa.harvard.edu')) return bi('CfA 镜像', 'CfA Mirror')
  return ''
})

function resetArtifact() {
  generation++
  artifact.value = null
  manifest.value = null
  error.value = ''
}

const persistScopeId = computed(() =>
  isStandaloneSnapshot.value || props.projectScopedBrowse ? '' : (props.conversationId ?? props.turn?.conversation_id ?? ''),
)
const activeScopeKey = computed(() =>
  isStandaloneSnapshot.value
    ? `snap:${props.artifactPath || ''}:${props.turn?.turn_id || ''}`
    : (props.conversationId ?? props.turn?.conversation_id ?? ''),
)
let suppressPersist = false
let hydratedConversationId = ''
let pendingTurnRestoreCid = ''
let lastAppliedTurnCid = ''

function canShowTurnView(targetView: ResultViewKey, turn: Turn | null | undefined): boolean {
  if (!turn?.response) return false
  if (targetView === 'gaia') return Boolean(turn.response.gaia_results?.length)
  if (targetView === 'vizier') return Boolean(turn.response.vizier_results?.length)
  if (targetView === 'ads') return Boolean(turn.response.literature_results?.length)
  if (targetView === 'simbad') return Boolean(turn.response.results?.length)
  if (targetView === 'export') {
    return Boolean(
      !props.disableExport &&
      (
        turn.response.gaia_results?.length ||
        turn.response.vizier_results?.length ||
        turn.response.literature_results?.length ||
        turn.response.results?.length
      ),
    )
  }
  return true
}

function applySavedView(cid: string, saved: SavedResultViewState): 'applied' | 'waiting_turn' | 'fallback' {
  if (saved.view === 'overview' || saved.view === 'sources') {
    view.value = saved.view === 'overview' && sourceOnly.value ? 'sources' : saved.view
    return 'applied'
  }
  if (saved.view === 'plan' || saved.view === 'run' || saved.view === 'diff') {
    activeAgentRunId.value = saved.runId || ''
    activeAgentStepId.value = saved.stepId || ''
    activeAgentArtifactId.value = saved.artifactId || ''
    view.value = saved.view
    return 'applied'
  }
  if (saved.view === 'workspace' || saved.view === 'terminal') {
    view.value = 'workspace'
    return 'applied'
  }
  if (saved.view === 'tables') {
    activeTableProjectId.value = saved.tableProjectId || props.projectId || ACCOUNT_SCOPE
    activeTableDatasetId.value = saved.tableDatasetId || ''
    activeTableRunId.value = saved.tableRunId || ''
    view.value = 'tables'
    return 'applied'
  }
  if (saved.view === 'compute') {
    activeComputeProjectId.value = saved.computeProjectId || props.projectId || ''
    activeComputeTaskId.value = saved.computeTaskId || ''
    view.value = 'compute'
    return 'applied'
  }
  if (saved.view === 'plot') {
    activePlotProjectId.value = saved.plotProjectId || props.projectId || ''
    activePlotRunId.value = saved.plotRunId || ''
    activePlotTitle.value = saved.plotTitle || ''
    activePlotFiles.value = saved.plotFiles ? [...saved.plotFiles] : []
    view.value = 'plot'
    return 'applied'
  }
  if (saved.view === 'files') {
    // Never restore an old expanded attachment into the canvas or reopen its dialog.
    if (saved.activeFileScope === 'uploads' || saved.activeFileId?.startsWith('upload:')
      || (saved.activeFileScope !== 'figures' && !saved.activeFileId?.startsWith('fig:'))) {
      activeFileId.value = ''
      activeFileScope.value = 'all'
      view.value = 'overview'
    } else {
      activeFileId.value = saved.activeFileId || ''
      activeFileScope.value = 'figures'
      view.value = 'files'
    }
    return 'applied'
  }

  const matchingTurns = conversationTurns.value.filter(t => t.conversation_id === cid)
  if (!matchingTurns.length) return 'waiting_turn'
  const targetTurn =
    (saved.turnId ? matchingTurns.find(t => t.turn_id === saved.turnId) : null) ||
    (props.turn?.conversation_id === cid ? props.turn : matchingTurns.at(-1))
  if (!targetTurn || !canShowTurnView(saved.view, targetTurn)) return 'fallback'
  if (props.turn?.turn_id !== targetTurn.turn_id) {
    pendingOverviewTarget = saved.view
    emit('select-turn', targetTurn.turn_id)
  }
  const gaiaLen = targetTurn.response?.gaia_results?.length || 0
  if (saved.gaiaIndex !== undefined && gaiaLen > 0) {
    index.value = Math.min(saved.gaiaIndex, gaiaLen - 1)
  }
  const vizierLen = targetTurn.response?.vizier_results?.length || 0
  if (saved.vizierIndex !== undefined && vizierLen > 0) {
    vizierIndex.value = Math.min(saved.vizierIndex, vizierLen - 1)
  }
  view.value = saved.view
  return 'applied'
}

function persistCurrentView() {
  if (suppressPersist) return
  const cid = persistScopeId.value
  if (!cid) return
  if (props.turn && props.turn.conversation_id !== cid) return
  if (pendingTurnRestoreCid === cid) return
  if (hydratedConversationId !== cid) return
  setConversationResultView(cid, {
    view: view.value,
    turnId: props.turn?.conversation_id === cid ? props.turn.turn_id : undefined,
    runId: activeAgentRunId.value || undefined,
    stepId: activeAgentStepId.value || undefined,
    artifactId: activeAgentArtifactId.value || undefined,
    gaiaIndex: index.value,
    vizierIndex: vizierIndex.value,
    activeFileId: activeFileId.value || undefined,
    activeFileScope: activeFileScope.value,
    computeProjectId: activeComputeProjectId.value || undefined,
    computeTaskId: activeComputeTaskId.value || undefined,
    plotProjectId: activePlotProjectId.value || undefined,
    plotRunId: activePlotRunId.value || undefined,
    plotTitle: activePlotTitle.value || undefined,
    plotFiles: activePlotFiles.value.length ? [...activePlotFiles.value] : undefined,
    tableProjectId: activeTableProjectId.value || undefined,
    tableDatasetId: activeTableDatasetId.value || undefined,
    tableRunId: activeTableRunId.value || undefined,
  })
}

function backToOverview() {
  pendingOverviewTarget = null
  pendingTurnRestoreCid = ''
  view.value = 'overview'
  const cid = persistScopeId.value
  if (cid) {
    hydratedConversationId = cid
    lastAppliedTurnCid = ''
    setConversationResultView(cid, { view: 'overview' })
  }
}

function syncDefaultView() {
  if (props.focusKind === 'canvas') {
    view.value = sourceOnly.value && !props.focusArtifactId ? 'sources' : 'overview'
    if (props.focusArtifactId) {
      const id = props.focusArtifactId
      selectedSpotlightKey.value = id.includes(':') ? id : `file:${id}`
    }
    return
  }
  if (props.focusKind === 'plan' || props.focusKind === 'run' || props.focusKind === 'diff') {
    activeAgentRunId.value = props.focusRunId || conversationAgentRuns.value[conversationAgentRuns.value.length - 1]?.id || ''
    activeAgentStepId.value = props.focusStepId || ''
    activeAgentArtifactId.value = props.focusArtifactId || ''
    view.value = props.focusKind
    return
  }
  if (props.focusKind === 'workspace' || props.focusKind === 'terminal') {
    workspaceExpanded.value = false
    view.value = 'workspace'
    return
  }
  if (props.focusKind === 'compute' && (props.projectScopedBrowse || props.computeTaskId || executedComputeTaskIds.value.length)) {
    // A conversation result follows its hydrated membership; do not freeze a provisional scope.
    activeComputeProjectId.value = props.projectScopedBrowse ? props.projectId || '' : ''
    activeComputeTaskId.value = props.computeTaskId || executedComputeTaskIds.value[0] || ''
    view.value = 'compute'
    return
  }
  if (props.focusKind === 'plot' && (props.projectScopedBrowse || props.plotRunId || executedPlotRunIds.value.length)) {
    activePlotProjectId.value = props.projectId || ''
    activePlotRunId.value = props.plotRunId || executedPlotRunIds.value[0] || ''
    activePlotTitle.value = props.plotTitle || ''
    activePlotFiles.value = props.plotFiles || []
    view.value = 'plot'
    return
  }
  if (props.focusKind === 'tables') {
    activeTableProjectId.value = props.projectId || ACCOUNT_SCOPE
    activeTableDatasetId.value = props.tableDatasetId || ''
    activeTableRunId.value = props.tableRunId || ''
    view.value = 'tables'
    return
  }
  if (props.focusKind === 'files') {
    if (props.focusFileId?.startsWith('upload:')) {
      view.value = 'overview'
      return
    }
    const figure = quickExportFigureFiles.value.find(file => file.id === props.focusFileId)
      || quickExportFigureFiles.value[0]
    if (figure) openFile(figure.id, 'figures')
    else view.value = 'overview'
    return
  }
  if (props.focusKind === 'gaia' && response.value?.gaia_results?.length) {
    const targetIdx = props.focusBatchIndex ?? 0
    index.value = targetIdx >= 0 && targetIdx < response.value.gaia_results.length ? targetIdx : 0
    page.value = 0
    view.value = 'gaia'
    return
  }
  if (props.focusKind === 'vizier' && response.value?.vizier_results?.length) {
    const targetIdx = props.focusBatchIndex ?? 0
    vizierIndex.value = targetIdx >= 0 && targetIdx < response.value.vizier_results.length ? targetIdx : 0
    vizierPage.value = 0
    view.value = 'vizier'
    return
  }
  if (props.focusKind === 'ads' && response.value?.literature_results?.length) {
    view.value = 'ads'
    return
  }
  if (props.focusKind === 'simbad' && response.value?.results?.length) {
    view.value = 'simbad'
    return
  }
  if (isStandaloneSnapshot.value) {
    if (response.value?.gaia_results?.length) { view.value = 'gaia'; return }
    if (response.value?.vizier_results?.length) { view.value = 'vizier'; return }
    if (response.value?.literature_results?.length) { view.value = 'ads'; return }
    if (response.value?.results?.length) { view.value = 'simbad'; return }
  }
  if (props.turn && conversationAgentRuns.value.some(r => r.turn_id === props.turn?.turn_id && primaryArtifact(r.artifacts))) {
    selectedSpotlightKey.value = ''
    view.value = 'overview'
    return
  }
  if (sourceOnly.value) {
    view.value = 'sources'
    return
  }
  if (hasTurnDataTabs.value) {
    const families: ResultViewKey[] = []
    if (response.value?.gaia_results?.length) families.push('gaia')
    if (response.value?.vizier_results?.length) families.push('vizier')
    if (response.value?.literature_results?.length) families.push('ads')
    if (response.value?.results?.length) families.push('simbad')
    if (families.length === 1) {
      view.value = families[0]!
      return
    }
  }
  view.value = 'overview'
}

watch(
  activeScopeKey,
  () => {
    suppressPersist = true
    pendingOverviewTarget = null
    pendingTurnRestoreCid = ''
    lastAppliedTurnCid = ''
    resetArtifact()
    index.value = 0
    page.value = 0
    vizierIndex.value = 0
    vizierPage.value = 0
    kinds.value = []
    activeFileId.value = ''
    activeFileScope.value = 'all'
    activeComputeProjectId.value = ''
    activeComputeTaskId.value = ''
    activePlotProjectId.value = ''
    activePlotRunId.value = ''
    activePlotTitle.value = ''
    activePlotFiles.value = []
    activeTableProjectId.value = ''
    activeTableDatasetId.value = ''
    activeTableRunId.value = ''
    activeAgentRunId.value = ''
    activeAgentStepId.value = ''
    activeAgentArtifactId.value = ''
    selectedSpotlightKey.value = ''
    previewError.value = ''
    lightboxDialog.value?.close()
    lightboxItem.value = null
    attachmentDialog.value?.close()
    attachmentPreviewId.value = ''
    sandboxHandoffCode.value = sandboxHandoffPath.value = sandboxHandoffLanguage.value = undefined
    selectedWorkspaceFileId.value = ''
    selectedWorkspacePath.value = ''
    revokeAllFigureBlobs()

    const cid = persistScopeId.value
    if (cid && ((props.focusKind === 'compute' && props.computeTaskId) || (props.focusKind === 'canvas' && props.focusArtifactId))) {
      syncDefaultView()
      hydratedConversationId = cid
      if (props.turn?.conversation_id === cid) lastAppliedTurnCid = cid
    } else if (cid) {
      const saved = getConversationResultView(cid)
      if (saved) {
        const outcome = applySavedView(cid, saved)
        if (outcome === 'applied') {
          hydratedConversationId = cid
          if (props.turn?.conversation_id === cid) {
            lastAppliedTurnCid = cid
          }
        } else if (outcome === 'waiting_turn') {
          pendingTurnRestoreCid = cid
          hydratedConversationId = ''
          view.value = 'overview'
        } else {
          syncDefaultView()
          hydratedConversationId = cid
          if (props.turn?.conversation_id === cid) {
            lastAppliedTurnCid = cid
          }
        }
      } else if (props.turn?.conversation_id === cid) {
        syncDefaultView()
        hydratedConversationId = cid
        lastAppliedTurnCid = cid
      } else {
        pendingTurnRestoreCid = cid
        hydratedConversationId = ''
        view.value = 'overview'
      }
    } else {
      hydratedConversationId = ''
      syncDefaultView()
    }
    suppressPersist = false
  },
  { immediate: true },
)

watch(
  [activeScopeKey, () => props.turn?.turn_id],
  ([scope], [previousScope]) => {
    // The scope watcher already restored the view if both changed together.
    if (scope !== previousScope) return
    if (!pendingOverviewTarget && !pendingTurnRestoreCid && (
      props.maximized || view.value === 'terminal' || (view.value === 'workspace' && workspaceExpanded.value)
      || !hasTurnDataTabs.value
    )) return
    resetArtifact()
    index.value = 0
    page.value = 0
    vizierIndex.value = 0
    vizierPage.value = 0
    kinds.value = []
    const cid = persistScopeId.value
    if (cid && props.turn && props.turn.conversation_id !== cid) return
    if (pendingOverviewTarget) {
      const target = pendingOverviewTarget
      pendingOverviewTarget = null
      suppressPersist = true
      view.value = target
      if (cid) {
        hydratedConversationId = cid
        lastAppliedTurnCid = cid
      }
      suppressPersist = false
      persistCurrentView()
      return
    }
    if (cid && pendingTurnRestoreCid === cid) {
      if (props.turn?.conversation_id !== cid) return
      pendingTurnRestoreCid = ''
      suppressPersist = true
      const saved = getConversationResultView(cid)
      if (!saved || applySavedView(cid, saved) === 'fallback') {
        syncDefaultView()
      }
      hydratedConversationId = cid
      lastAppliedTurnCid = cid
      suppressPersist = false
      return
    }
    if (cid && hydratedConversationId === cid && props.turn?.conversation_id === cid && lastAppliedTurnCid !== cid) {
      lastAppliedTurnCid = cid
      return
    }
    if (cid && props.turn?.conversation_id === cid) {
      lastAppliedTurnCid = cid
    }
    syncDefaultView()
    if (cid) {
      hydratedConversationId = cid
      persistCurrentView()
    }
  },
)

watch(
  () => props.focusNonce,
  () => {
    pendingTurnRestoreCid = ''
    syncDefaultView()
    const cid = persistScopeId.value
    if (cid) {
      hydratedConversationId = cid
      if (props.turn?.conversation_id === cid) {
        lastAppliedTurnCid = cid
      }
      persistCurrentView()
    }
  },
)

watch(
  [
    view,
    index,
    vizierIndex,
    activeFileId,
    activeFileScope,
    activeComputeProjectId,
    activeComputeTaskId,
    activePlotProjectId,
    activePlotRunId,
    activePlotTitle,
    activePlotFiles,
    activeTableProjectId,
    activeTableDatasetId,
    activeTableRunId,
    activeAgentRunId,
    activeAgentStepId,
    activeAgentArtifactId,
  ],
  () => {
    persistCurrentView()
  },
  { deep: true },
)

watch([index, kinds], resetArtifact, { deep: true })
watch(index, () => { page.value = 0 })
watch(vizierIndex, () => { vizierPage.value = 0 })

async function generate() {
  if (!props.turn) return
  busy.value = true
  error.value = ''
  resetArtifact()
  const token = generation
  const turnId = props.turn.turn_id
  try {
    const plots = hasPlotData.value ? kinds.value.map(kind => ({ kind, gaia_result_index: index.value })) : []
    const generated = props.artifactPath
      ? await api.snapshotArtifact(props.artifactPath, plots)
      : await api.artifact(props.turn.conversation_id, turnId, plots)
    const metadata = await api.manifest(generated.manifest_url)
    if (props.turn?.turn_id === turnId && token === generation) {
      artifact.value = generated
      manifest.value = metadata
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('生成失败', 'Generation failed')
  } finally {
    busy.value = false
  }
}

async function save() {
  if (!artifact.value) return
  try {
    await download(artifact.value.download_url)
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('下载失败', 'Download failed')
    artifact.value = null
  }
}
</script>

<template>
  <aside class="results-panel research-canvas-panel" :class="{ 'canvas-maximized': maximized }" :aria-label="bi('科研画布', 'Research Canvas')">
    <div
      v-if="resizable && !maximized"
      class="workbench-resizer workbench-resizer-right"
      role="separator"
      aria-orientation="vertical"
      :aria-label="bi('拖拽调整科研画布宽度（双击恢复默认）', 'Drag to resize Research Canvas (double-click to reset)')"
      :title="bi('拖拽调整科研画布宽度，双击恢复默认', 'Drag to resize Research Canvas; double-click to reset')"
      tabindex="0"
      @pointerdown="emit('resize-start', $event)"
      @dblclick="emit('resize-reset')"
      @keydown.left.prevent="emit('resize-step', 20)"
      @keydown.right.prevent="emit('resize-step', -20)"
      @keydown.home.prevent="emit('resize-reset')"
    />
    <div class="results-sheet-handle" aria-hidden="true"><span /></div>
    <header class="pane-heading workspace-pane-header results-header canvas-header">
      <div class="results-title-block">
        <h2>{{ dynamicHeading }}</h2>
        <span
          v-if="pending || runningDirectPlots.length"
          class="canvas-live-indicator"
          role="status"
          :title="bi('任务运行中，产物实时同步至科研画布', 'Run active — deliverables sync live')"
        >
          <span class="live-dot" aria-hidden="true" />
        </span>
      </div>
      <div class="results-header-actions">
        <span v-if="historical && view !== 'overview'" class="tag">{{ bi('历史', 'Historical') }}</span>
        <button
          v-if="showCanvasDock && resizable" type="button" class="result-icon-action canvas-maximize"
          :aria-label="maximized ? bi('还原画布', 'Restore canvas') : bi('最大化画布', 'Maximize canvas')"
          :title="maximized ? bi('还原画布', 'Restore canvas') : bi('最大化画布', 'Maximize canvas')"
          @click="emit('update:maximized', !maximized)">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path :d="maximized ? 'M4 9h5V4m6 0v5h5M4 15h5v5m6 0v-5h5' : 'M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5'" />
          </svg>
        </button>
        <button v-if="dismissible" type="button" class="result-icon-action result-close" :aria-label="bi('收起科研画布', 'Close Research Canvas')" :title="bi('收起科研画布', 'Close Research Canvas')" @click="emit('close')">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>
    </header>

    <nav v-if="showCanvasDock" class="canvas-dock-wrap" :aria-label="bi('科研画布视图切换', 'Research Canvas sections')">
      <div class="ui-segmented canvas-dock" role="tablist">
        <button
          v-for="tab in dockTabs" :key="tab.key" type="button" role="tab"
          :aria-selected="activeDockKey === tab.key" :class="{ active: activeDockKey === tab.key }"
          @click="selectDockTab(tab.key)">
          <span>{{ tab.label }}</span>
          <em v-if="tab.count" class="canvas-dock-count">{{ tab.count }}</em>
        </button>
      </div>
    </nav>

    <div ref="bodyElement" class="workspace-pane-body results-body canvas-body">
      <SuccessToast v-model:message="directPlotToast" />
      <StatusNotice v-if="previewError" :message="previewError" @dismiss="previewError = ''" />
      <SaveToProjectDialog ref="saveDialog" />
      <StatusNotice
        v-if="activeDirectPlotError"
        :title="bi(`后台绘图失败：${activeDirectPlotError.title}`, `Background Plot Failed: ${activeDirectPlotError.title}`)"
        :message="activeDirectPlotError.message"
        @dismiss="directPlotsStore.dismissError()"
      />
      <p v-for="job in runningDirectPlots" :key="job.id" class="results-live-banner" role="status">
        <span class="live-dot" aria-hidden="true" />
        <span>{{ bi(`正在渲染「${job.title}」…`, `Rendering "${job.title}"…`) }}</span>
      </p>

      <!-- Inline Evidence Source Switcher (when inside Evidence mode) -->
      <div v-if="isEvidenceView && !isStandaloneSnapshot && provenanceChips.length > 1" class="canvas-evidence-rail" role="navigation" :aria-label="bi('切换观测证据', 'Switch evidence source')">
        <button
          v-for="chip in provenanceChips"
          :key="chip.key"
          type="button"
          class="canvas-prov-pill"
          :class="[
            `is-${chip.tone}`,
            {
              'is-active':
                (chip.tone === 'simbad' && view === 'simbad')
                || (chip.tone === 'gaia' && view === 'gaia')
                || (chip.tone === 'vizier' && view === 'vizier')
                || (chip.tone === 'ads' && view === 'ads')
                || (chip.tone === 'compute' && view === 'compute')
                || (chip.tone === 'table' && view === 'tables'),
            },
          ]"
          @click="chip.action()"
        >
          <span class="canvas-prov-badge">{{ chip.badge }}</span>
          <span class="canvas-prov-label">{{ chip.label }}</span>
        </button>
      </div>

      <!-- Top Utility Strip: Back to Canvas (for deep drilldowns like Plot / Diff / Run / File Viewer) + UTC Timestamp -->
      <div v-if="canShowBackToOverview || showTurnTimestamp" class="results-nav-strip">
        <button v-if="canShowBackToOverview" type="button" class="results-back-btn" @click="backToOverview">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
          <span>{{ bi('返回画布', 'Back to Canvas') }}</span>
        </button>
        <span v-else />
        <time
          v-if="showTurnTimestamp && turn"
          class="results-timestamp"
          :datetime="turn.received_at"
          :title="`${artifactPath ? bi('快照保存', 'Snapshot saved') : bi('接收时间', 'Received')}: ${turn.received_at}`"
        >
          {{ artifactPath ? bi('快照 · ', 'Snapshot · ') : '' }}{{ formatUtc(turn.received_at) }}
        </time>
      </div>

      <!-- RESEARCH CANVAS STAGE (Default Overview) -->
      <template v-if="view === 'overview'">
        <div v-if="!hasPreviewItems" class="canvas-empty-stage">
          <slot name="empty">
            <div class="canvas-reticle" aria-hidden="true">
              <svg viewBox="0 0 56 56">
                <circle cx="28" cy="28" r="21" stroke-dasharray="3 4" opacity="0.45" />
                <circle cx="28" cy="28" r="12" opacity="0.72" />
                <path d="M28 3v8M28 45v8M3 28h8M45 28h8" opacity="0.55" />
                <circle cx="28" cy="28" r="2.4" fill="currentColor" stroke="none" />
              </svg>
            </div>
            <h3>{{ pending ? bi('正在生成研究产物…', 'Generating Research Artifacts…') : bi('科研画布', 'Research Canvas') }}</h3>
            <p class="canvas-empty-sub">{{ bi('暂无生成文件或图表', 'No generated files or figures yet') }}</p>
          </slot>
        </div>

        <div v-else class="canvas-stage">
          <!-- 1. HERO SPOTLIGHT STAGE (Instant Figure / Report Preview) -->
          <section v-if="activeSpotlight" class="canvas-spotlight">
            <template v-if="activeSpotlight.kind === 'file' && activeSpotlight.fileUrl">
              <header class="spotlight-doc-head">
                <div class="spotlight-meta">
                  <strong>{{ activeSpotlight.label }}</strong>
                  <small v-if="activeSpotlight.badge === 'DOCX'">{{ bi('文字预览', 'Text preview') }}</small>
                </div>
                <button type="button" class="spotlight-btn is-accent" :disabled="artifactDownloading" @click="triggerAuthenticatedDownload(activeSpotlight.fileUrl + '?download=1', activeSpotlight.label, activeSpotlight.fileMediaType, activeSpotlight.fileSizeBytes)">
                  {{ artifactDownloading ? bi('下载中…', 'Downloading…') : bi('下载原件', 'Download original') }}
                </button>
              </header>
              <RunFilePreview v-if="visible" :key="activeSpotlight.key" :url="activeSpotlight.fileUrl" :format="activeSpotlight.badge" :sheet-url="activeSpotlight.sheetUrl" />
            </template>
            <template v-else-if="activeSpotlight.kind === 'figure' && activeSpotlight.figure">
              <div class="spotlight-media-frame" @click="openFigureLightbox(activeSpotlight.figure)">
                <img
                  v-if="figureBlobUrls[activeSpotlight.figure.key]"
                  :src="figureBlobUrls[activeSpotlight.figure.key]"
                  :alt="activeSpotlight.figure.title"
                  class="spotlight-img"
                >
                <div v-else class="spotlight-media-placeholder">
                  <span>{{ previewError ? bi('预览不可用', 'Preview unavailable') : bi('正在加载图像…', 'Loading figure…') }}</span>
                </div>
                <span class="spotlight-zoom-hint" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" /></svg>
                </span>
              </div>
              <footer class="spotlight-foot">
                <div class="spotlight-meta">
                  <strong :title="activeSpotlight.figure.title">{{ activeSpotlight.figure.title }}</strong>
                  <small :title="activeSpotlight.figure.subtitle">{{ activeSpotlight.figure.subtitle }}</small>
                </div>
                <div class="spotlight-actions">
                  <button
                    v-if="activeSpotlight.figure.downloadUrl"
                    type="button"
                    class="spotlight-btn"
                    :disabled="artifactDownloading"
                    @click="triggerAuthenticatedDownload(activeSpotlight.figure.downloadUrl!, activeSpotlight.figure.title)"
                  >
{{ bi('下载', 'Download') }}
</button>
                  <button
                    v-if="activeSpotlight.figure.pdfUrl"
                    type="button"
                    class="spotlight-btn"
                    :disabled="artifactDownloading"
                    @click="triggerAuthenticatedDownload(activeSpotlight.figure.pdfUrl!, activeSpotlight.figure.title.replace(/\.[^.]+$/, '.pdf'))"
                  >
PDF
</button>
                  <button
                    type="button"
                    class="spotlight-btn is-accent"
                    @click="openFigureLightbox(activeSpotlight.figure)"
                  >
{{ bi('放大', 'Zoom') }}
</button>
                </div>
              </footer>
            </template>

            <!-- Interactive HTML Sandboxed Preview -->
            <template v-else-if="activeSpotlight.kind === 'html' && activeSpotlight.htmlUrl">
              <header class="spotlight-doc-head">
                <div class="spotlight-meta">
                  <strong :title="activeSpotlight.htmlTitle">{{ activeSpotlight.htmlTitle }}</strong>
                  <small>{{ bi('沙箱隔离交互网页预览', 'Sandboxed interactive HTML preview') }}</small>
                </div>
                <div class="spotlight-actions">
                  <button
                    v-if="activeSpotlight.htmlDownloadUrl"
                    type="button"
                    class="spotlight-btn is-accent"
                    :disabled="artifactDownloading"
                    @click="triggerAuthenticatedDownload(activeSpotlight.htmlDownloadUrl!, (activeSpotlight.htmlTitle || activeSpotlight.label).split('/').pop(), activeSpotlight.fileMediaType, activeSpotlight.fileSizeBytes)"
                  >
{{ bi('下载 HTML', 'Download HTML') }}
</button>
                </div>
              </header>
              <iframe
                class="spotlight-html-frame"
                :src="activeSpotlight.htmlUrl"
                :title="activeSpotlight.label"
                sandbox="allow-scripts"
              />
            </template>

            <!-- PlotResultPanel Run Hero Card -->
            <template v-else-if="activeSpotlight.kind === 'plot' && activeSpotlight.figure?.plotEntry">
              <div class="spotlight-plot-banner">
                <span class="spotlight-plot-tag">{{ activeSpotlight.figure.plotEntry.engine }}</span>
                <h4>{{ activeSpotlight.figure.plotEntry.title }}</h4>
                <p>{{ bi('300 DPI 科研图形、矢量 PDF 与可复现绘图脚本已就绪。', '300 DPI figure, vector PDF, and reproducible script ready.') }}</p>
                <div class="spotlight-actions">
                  <button type="button" class="spotlight-btn is-accent" @click="openPlotEntry(activeSpotlight.figure.plotEntry!)">
                    {{ bi('打开绘图画布', 'Open Plot Canvas') }}
                  </button>
                </div>
              </div>
            </template>

            <!-- Markdown Research Report Editorial Preview -->
            <template v-else-if="activeSpotlight.kind === 'markdown' && activeSpotlight.docFile">
              <header class="spotlight-doc-head">
                <div class="spotlight-meta">
                  <strong :title="activeSpotlight.docFile.path">{{ activeSpotlight.docFile.path }}</strong>
                  <small>v{{ activeSpotlight.docFile.current_version }} · {{ formatBytesShort(activeSpotlight.docFile.size_bytes) }}</small>
                </div>
                <div class="spotlight-actions">
                  <button type="button" class="spotlight-btn is-accent" @click="openWorkspaceFileInCanvas(activeSpotlight.docFile!)">
                    {{ bi('打开画布', 'Open Canvas') }}
                  </button>
                </div>
              </header>
              <div class="spotlight-doc-body" @click="openWorkspaceFileInCanvas(activeSpotlight.docFile!)">
                <MarkdownAnswer v-if="spotlightDocContent" class="answer-text" :text="spotlightDocContent" />
                <p v-else class="ui-empty-inline">{{ bi('正在加载报告预览…', 'Loading report preview…') }}</p>
                <div class="spotlight-doc-fade" aria-hidden="true" />
              </div>
            </template>

            <!-- Multi-Spotlight Switcher Pills -->
            <div v-if="previewChoices.length > 1" class="spotlight-switcher" role="tablist" :aria-label="bi('切换焦点产物', 'Switch spotlight item')">
              <button
                v-for="cand in previewChoices"
                :key="cand.key"
                type="button"
                role="tab"
                class="spotlight-chip"
                :class="{ active: activeSpotlight.key === cand.key }"
                :aria-selected="activeSpotlight.key === cand.key"
                @click="selectedSpotlightKey = cand.key"
              >
                <span class="spotlight-chip-badge">{{ cand.badge }}</span>
                <span class="spotlight-chip-label">{{ cand.label }}</span>
              </button>
            </div>
          </section>

          <section v-if="uploadCount" class="canvas-section canvas-upload-list">
            <header class="canvas-section-head"><span>{{ bi('上传附件', 'Uploaded attachments') }}</span><em>{{ uploadCount }}</em></header>
            <div class="overview-list">
              <button
                v-for="file in conversationUploads"
                :key="file.id"
                type="button"
                class="overview-row"
                @click="openAttachmentPreview(file.id)"
              >
                <span class="overview-row-badge" :class="workspaceFileBadge(file.name).cls">{{ workspaceFileBadge(file.name).tag }}</span>
                <span class="overview-row-copy">
                  <strong>{{ file.name }}</strong>
                  <small>{{ file.subtitle }}</small>
                </span>
                <span class="overview-row-arrow" aria-hidden="true">›</span>
              </button>
            </div>
          </section>

          <p v-if="!activeSpotlight && fileCount" class="ui-empty-inline">
            <button type="button" class="spotlight-btn" @click="selectDockTab('workspace')">{{ bi('查看文件', 'View files') }}</button>
          </p>
          <!-- 4. PLOTS, SIMULATIONS & TABLE RUNS -->
          <section
            v-if="conversationPlotEntries.some(i => i.runId) || conversationComputeEntries.some(i => i.taskId) || conversationTableEntries.length || conversationDatasets.length"
            class="canvas-section"
          >
            <header class="canvas-section-head">
              <span>{{ bi('绘图、模拟与数据表', 'Plots, Simulations & Tables') }}</span>
            </header>
            <div class="overview-list">
              <button
                v-for="item in conversationPlotEntries.filter(i => i.runId)"
                :key="item.key"
                type="button"
                class="overview-row"
                @click="openPlotEntry(item)"
              >
                <span class="overview-row-badge is-plot">{{ bi('图表', 'PLOT') }}</span>
                <span class="overview-row-copy">
                  <strong>{{ item.title }}</strong>
                  <small>{{ item.engine }} · {{ bi('PNG / PDF / 复现脚本', 'PNG / PDF / Script') }}</small>
                </span>
                <span class="overview-row-arrow" aria-hidden="true">›</span>
              </button>
              <button
                v-for="item in conversationComputeEntries.filter(i => i.taskId)"
                :key="item.key"
                type="button"
                class="overview-row"
                @click="openComputeEntry(item)"
              >
                <span class="overview-row-badge is-compute">{{ bi('N体', 'NBODY') }}</span>
                <span class="overview-row-copy">
                  <strong>{{ item.title }}</strong>
                  <small>{{ item.engine }}{{ item.particles ? ` · ${item.particles} ${bi('粒子', 'bodies')} · ${item.duration} yr` : bi(' · 轨道与守恒诊断', ' · orbit & conservation diagnostics') }}</small>
                </span>
                <span class="overview-row-arrow" aria-hidden="true">›</span>
              </button>
              <button
                v-for="item in conversationTableEntries"
                :key="item.key"
                type="button"
                class="overview-row"
                @click="openTableEntry(item)"
              >
                <span class="overview-row-badge is-gaia">{{ bi('表', 'TBL') }}</span>
                <span class="overview-row-copy">
                  <strong>{{ item.title }}</strong>
                  <small>{{ bi('天文数据表', 'Astronomy table') }} · {{ item.operator }}</small>
                </span>
                <span class="overview-row-arrow" aria-hidden="true">›</span>
              </button>
              <button
                v-for="ds in conversationDatasets"
                :key="ds.id"
                type="button"
                class="overview-row"
                @click="openTablesView(ds.project_id ?? ACCOUNT_SCOPE, ds.id)"
              >
                <span class="overview-row-badge is-gaia">{{ bi('表', 'TBL') }}</span>
                <span class="overview-row-copy">
                  <strong>{{ ds.name }}</strong>
                  <small>{{ ds.row_count.toLocaleString(intlLocale) }} {{ bi('行', 'rows') }} · {{ ds.column_count }} {{ bi('列', 'cols') }} · {{ ds.format.toUpperCase() }}</small>
                </span>
                <span class="overview-row-arrow" aria-hidden="true">›</span>
              </button>
            </div>
          </section>
</div>
      </template>

      <!-- V2.7 PLAN, RUN DETAIL & FILE DIFF VIEWS -->
      <section v-else-if="view === 'plan'" class="source-section">
        <AgentPlanPanel
          :conversation-id="conversationId"
          :run-id="activeAgentRunId || focusRunId"
          @inspect-run="payload => { activeAgentRunId = payload.runId; activeAgentStepId = payload.stepId || ''; view = 'run' }"
        />
      </section>

      <section v-else-if="view === 'run' || view === 'diff'" class="source-section">
        <RunDetailInspector
          :mode="view"
          :conversation-id="conversationId"
          :run-id="activeAgentRunId || focusRunId"
          :step-id="activeAgentStepId || focusStepId"
          :artifact-id="activeAgentArtifactId || focusArtifactId"
          @select-mode="payload => {
            if (payload.runId) activeAgentRunId = payload.runId
            activeAgentStepId = payload.stepId || ''
            activeAgentArtifactId = payload.artifactId || ''
            view = payload.mode
          }"
        />
      </section>

      <section v-else-if="view === 'sources'" class="canvas-stage">
        <div v-if="conversationQueryEntries.length" class="overview-list">
          <button v-for="q in conversationQueryEntries" :key="q.key" class="overview-row" type="button" @click="openQueryEntry(q)">
            <span class="overview-row-badge" :class="`is-${q.kind}`">{{ q.kind.toUpperCase() }}</span>
            <span class="overview-row-copy"><strong>{{ q.title }}</strong><small>{{ q.subtitle }}</small></span>
            <span aria-hidden="true">›</span>
          </button>
        </div>
        <div v-if="sourceLinks.size" class="overview-list">
          <a v-for="[url, title] in sourceLinks" :key="url" class="overview-row" :href="url" target="_blank" rel="noopener noreferrer">
            <span class="overview-row-copy"><strong>{{ title }}</strong><small>{{ url }}</small></span>
            <span aria-hidden="true">↗</span>
          </a>
        </div>
        <p v-if="!conversationQueryEntries.length && !sourceLinks.size" class="ui-empty-inline">{{ bi('本会话暂无引用来源', 'No sources in this conversation') }}</p>
      </section>

      <section v-else-if="view === 'workspace'" class="canvas-stage">
        <template v-if="!workspaceExpanded">
          <section v-for="group in fileGroups" :key="group.title" class="canvas-section">
            <header class="canvas-section-head"><span>{{ group.title }}</span><em>{{ group.items.length }}</em></header>
            <div class="overview-list">
              <button v-for="item in group.items" :key="item.key" class="overview-row" type="button" @click="selectedSpotlightKey = item.key; backToOverview()">
                <span class="overview-row-badge" :class="workspaceFileBadge(item.label).cls">{{ item.badge }}</span>
                <span class="overview-row-copy"><strong>{{ item.label }}</strong></span>
                <span class="overview-row-arrow" aria-hidden="true">›</span>
              </button>
            </div>
          </section>
          <section v-if="workspaceFiles.length" class="canvas-section workspace-files">
            <header class="canvas-section-head"><span>{{ bi('脚本与工作区文件', 'Scripts and workspace files') }}</span><em>{{ workspaceFiles.length }}</em></header>
            <div class="overview-list">
              <button
                v-for="file in workspaceFiles"
                :key="file.id"
                type="button"
                class="overview-row"
                @click="openWorkspaceFileInCanvas(file)"
              >
                <span class="overview-row-badge" :class="workspaceFileBadge(file.path).cls">
                  {{ workspaceFileBadge(file.path).tag }}
                </span>
                <span class="overview-row-copy">
                  <strong>{{ file.path }}</strong>
                  <small>v{{ file.current_version }} · {{ formatBytesShort(file.size_bytes) }}{{ file.author_kind === 'agent' ? ' · Agent' : file.author_kind === 'user' ? bi(' · 用户', ' · User') : '' }}</small>
                </span>
                <span class="overview-row-arrow" aria-hidden="true">›</span>
              </button>
            </div>
          </section>
          <p v-if="!fileCount" class="ui-empty-inline">{{ bi('暂无文件', 'No files yet') }}</p>
        </template>
        <button v-if="workspaceExpanded && workspaceScope" type="button" class="canvas-file-back" @click="workspaceExpanded = false">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 6-6 6 6 6M8 12h12" /></svg>
          {{ bi('返回文件列表', 'Back to files') }}
        </button>
        <WorkspaceFileTree
          v-if="workspaceExpanded && workspaceScope"
          :key="`${workspaceScope.kind}:${workspaceScope.id}`"
          :scope-kind="workspaceScope.kind"
          :scope-id="workspaceScope.id"
          :initial-file-id="selectedWorkspaceFileId"
          :initial-path="selectedWorkspacePath"
          :refresh-key="workspaceRefreshKey"
          inspect-only
          @run-in-sandbox="handleRunWorkspaceScript"
        />
      </section>

      <section v-else-if="view === 'terminal' && workspaceScope" class="source-section">
        <button type="button" class="spotlight-btn" @click="view = 'workspace'">{{ bi('返回文件', 'Back to files') }}</button>
        <SandboxTerminalPanel
          :key="`${workspaceScope.kind}:${workspaceScope.id}:${sandboxHandoffNonce}`"
          :scope-kind="workspaceScope.kind"
          :scope-id="workspaceScope.id"
          :initial-language="sandboxHandoffLanguage"
          :initial-entry-path="sandboxHandoffPath"
          :initial-code="sandboxHandoffCode"
          :handoff-nonce="sandboxHandoffNonce"
          @executed="syncCanvasWorkspace"
        />
      </section>

      <!-- PROJECT TABLES & DETERMINISTIC ANALYSIS VIEW -->
      <section v-else-if="view === 'tables' && effectiveTableProjectId" class="source-section">
        <TableResultPanel
          :project-id="effectiveTableProjectId"
          :conversation-id="projectScopedBrowse ? '' : activeConversationScope"
          :dataset-id="effectiveTableDatasetId"
          :run-id="effectiveTableRunId"
          @select-dataset="activeTableDatasetId = $event; emit('select-table-dataset', $event)"
          @select-run="activeTableRunId = $event; emit('select-table-run', $event)"
        />
      </section>

      <!-- N-BODY COMPUTE VIEW (Strictly scoped to THIS conversation unless projectScopedBrowse) -->
      <section v-else-if="view === 'compute' && effectiveComputeProjectId" class="source-section">
        <ComputeResultPanel
          :project-id="effectiveComputeProjectId"
          :task-id="effectiveComputeTaskId"
          :allowed-task-ids="projectScopedBrowse ? undefined : executedComputeTaskIds"
          @select-task="activeComputeTaskId = $event; emit('select-compute-task', $event)"
        />
      </section>

      <!-- SCIENTIFIC PLOT VIEW (Strictly scoped to THIS conversation unless projectScopedBrowse) -->
      <section v-else-if="view === 'plot' && effectivePlotProjectId" class="source-section">
        <PlotResultPanel
          :project-id="effectivePlotProjectId"
          :run-id="effectivePlotRunId"
          :initial-title="activePlotTitle || plotTitle"
          :initial-files="activePlotFiles.length ? activePlotFiles : plotFiles"
          :allowed-run-ids="projectScopedBrowse ? undefined : executedPlotRunIds"
          @select-run="activePlotRunId = $event; emit('select-plot-run', $event)"
        />
      </section>

      <!-- MULTI-FORMAT FILE PREVIEW VIEW -->
      <section v-else-if="view === 'files'" class="source-section">
        <ArtifactFileViewer :items="quickExportFigureFiles" :initial-id="activeFileId" />
      </section>

      <!-- TURN DATA VIEWS (Gaia / ADS / SIMBAD / Export) -->
      <template v-else-if="turn">
        <div v-if="isStandaloneSnapshot && turnDataTabs.length > 1" class="result-tabs" role="tablist" :aria-label="bi('本轮数据视图', 'Turn data views')">
          <button
            v-for="item in turnDataTabs"
            :key="item.key"
            type="button"
            role="tab"
            :aria-selected="view === item.key"
            :class="{ active: view === item.key }"
            @click="view = item.key"
          >
            <span>{{ item.label }}</span>
            <em v-if="item.count !== undefined" class="tab-count">{{ item.count }}</em>
          </button>
        </div>

        <div v-if="turn.error" class="result-advisory-card is-danger" role="alert">
          <span class="result-advisory-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="M12 8v5m0 3.5h.01" /></svg>
          </span>
          <div class="result-advisory-copy">
            <p>{{ publicFailureLabel(turn.error.code, '', bi) }}</p>
          </div>
        </div>
        <div
          v-for="item in response?.warnings || []"
          :key="`${item.code}:${item.message}`"
          class="result-advisory-card is-warning"
          role="status"
        >
          <span class="result-advisory-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="M12 8v4.5m0 3.5h.01" /></svg>
          </span>
          <div class="result-advisory-copy">
            <p>{{ item.message }}</p>
            <code class="result-advisory-code">{{ item.code }}</code>
          </div>
        </div>

        <!-- Gaia -->
        <section v-if="view === 'gaia' && response?.gaia_results?.length" class="source-section catalog-section">
          <label v-if="response.gaia_results.length > 1" class="field-label" for="query-index">{{ bi('Gaia 查询批次', 'Gaia Query Batch') }}</label>
          <UiSelect
            v-if="response.gaia_results.length > 1"
            id="query-index"
            v-model="index"
            variant="compact"
            :aria-label="bi('Gaia 查询批次', 'Gaia Query Batch')"
            :options="response.gaia_results.map((result, i) => ({
              value: i,
              label: bi(
                `第 ${i + 1} 次 · ${result.status === 'success' ? `${result.returned_count} 行 · 成功` : result.status === 'not_found' ? '0 行 · 条件下无匹配' : '未取得数据'}`,
                `Batch #${i + 1} · ${result.status === 'success' ? `${result.returned_count} rows · OK` : result.status === 'not_found' ? '0 rows · No match' : 'Unavailable'}`,
              ),
            })) as UiSelectOption<number>[]"
          />
          <template v-if="gaia">
            <div v-if="gaia.error" class="result-advisory-card" :class="querySucceeded ? 'is-warning' : 'is-danger'" role="alert">
              <span class="result-advisory-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="M12 8v5m0 3.5h.01" /></svg>
              </span>
              <div class="result-advisory-copy">
                <p>{{ publicFailureLabel(gaia.error.code, 'query_gaia', bi) }}</p>
</div>
            </div>
            <p v-if="!querySucceeded" class="catalog-status-note" role="status">
              {{ bi('本次未取得可用数据，不能据此判断视场中没有天体；交付数量与截断状态不适用，可核对条件后重试。', 'No usable data returned; do not infer empty field. Counts and truncation do not apply.') }}
            </p>

            <div class="catalog-metrics">
              <div class="catalog-metric-tile">
                <span class="catalog-metric-label">{{ bi('交付行', 'Returned') }}</span>
                <strong class="catalog-metric-value">{{ querySucceeded ? gaia.returned_count : bi('未取得', 'N/A') }}</strong>
                <span class="catalog-metric-sub">{{ querySucceeded ? bi('当前样本行', 'Sample rows') : bi('暂无有效行', 'No valid rows') }}</span>
              </div>
              <div class="catalog-metric-tile">
                <span class="catalog-metric-label">{{ bi('总命中数', 'Total Hits') }}</span>
                <strong class="catalog-metric-value is-muted">{{ bi('未知', 'Unknown') }}</strong>
                <span class="catalog-metric-sub">{{ bi('未做全库计数', 'No full-sky count') }}</span>
              </div>
              <div
                class="catalog-metric-tile"
                :class="{ 'is-truncated': querySucceeded && (gaia.truncated || gaia.archive_overflow) }"
                :title="gaia.truncated || gaia.archive_overflow ? bi(`视场内符合条件的源多于本次上限，仅返回前 ${gaia.returned_count} 颗，统计不代表全视场总体`, `More matching sources exist; returned top ${gaia.returned_count} only`) : bi('当前检索条件下已全部返回', 'Complete sample under constraints')"
              >
                <span class="catalog-metric-label">{{ bi('返回范围', 'Scope') }}</span>
                <strong class="catalog-metric-value">
                  <span
                    v-if="querySucceeded"
                    class="catalog-scope-dot"
                    :class="gaia.truncated || gaia.archive_overflow ? 'is-warn' : 'is-ok'"
                    aria-hidden="true"
                  />
                  {{ !querySucceeded ? bi('不适用', 'N/A') : gaia.truncated ? bi(`仅前 ${gaia.returned_count} 颗`, `Top ${gaia.returned_count}`) : bi('全部返回', 'Complete') }}
                </strong>
                <span class="catalog-metric-sub">
                  {{ !querySucceeded ? bi('查询未完成', 'Incomplete') : gaia.archive_overflow ? bi('还有更多 · 达服务端上限', 'More rows · archive cap') : gaia.truncated ? bi('视场内还有更多源', 'Truncated sample') : bi('条件内完整样本', 'Full match sample') }}
                </span>
              </div>
            </div>

            <div class="catalog-stats-card">
              <div class="catalog-stats-head">
                <h3>{{ bi('查询条件与样本统计', 'Query Parameters & Statistics') }}</h3>
                <div v-if="gaia.analysis" class="catalog-stats-badges">
                  <span class="catalog-mini-badge">{{ bi('负视差', 'Neg plx') }} {{ gaia.analysis.negative_parallax_count }}</span>
                  <span class="catalog-mini-badge">{{ bi('缺失', 'Missing') }} {{ gaia.analysis.missing_parallax_count }}</span>
                </div>
              </div>
              <dl class="catalog-conditions-grid">
                <template v-for="cond in gaiaConditions" :key="cond.label">
                  <dt>{{ cond.label }}</dt>
                  <dd>{{ cond.value }}</dd>
                </template>
              </dl>
              <div v-if="gaiaStatRows.length" class="catalog-stats-scroll">
                <table class="catalog-stats-table">
                  <thead>
                    <tr>
                      <th>{{ bi('物理量', 'Quantity') }}</th>
                      <th class="num">{{ bi('有效', 'Valid') }}</th>
                      <th class="num">{{ bi('中位数', 'Median') }}</th>
                      <th class="num">{{ bi('最小 ~ 最大', 'Min ~ Max') }}</th>
                      <th>{{ bi('单位', 'Unit') }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="stat in gaiaStatRows" :key="stat.key">
                      <td class="metric-name">{{ stat.label }}</td>
                      <td class="num">{{ stat.valid }}/{{ stat.total }}</td>
                      <td class="num is-strong">{{ stat.median }}</td>
                      <td class="num">{{ stat.range }}</td>
                      <td class="unit">{{ stat.unit }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>

            <div class="catalog-disclosure-group">
              <details v-if="querySucceeded" class="catalog-disclosure">
                <summary>
                  <span>{{ bi('查看完整交付表格', 'View Full Returned Table') }}</span>
                  <span class="catalog-disclosure-meta">{{ gaia.data?.length || 0 }} {{ bi('行', 'rows') }}</span>
                </summary>
                <div class="catalog-disclosure-body">
                  <div class="table-scroll" tabindex="0" :aria-label="bi('Gaia 完整数据表', 'Gaia table')">
                    <table>
                      <thead><tr><th v-for="field in fields" :key="field">{{ field }}<small>{{ gaia.units?.[field] }}</small></th></tr></thead>
                      <tbody><tr v-for="row in rows" :key="row.source_id"><td v-for="field in fields" :key="field">{{ text((row as unknown as Record<string, unknown>)[field]) }}</td></tr></tbody>
                    </table>
                  </div>
                  <div v-if="(gaia.data?.length || 0) > 20" class="pagination">
                    <button type="button" :disabled="page === 0" @click="page--">{{ bi('上一页', 'Prev') }}</button>
                    <span>{{ page + 1 }} / {{ Math.max(1, Math.ceil((gaia.data?.length || 0) / 20)) }}</span>
                    <button type="button" :disabled="(page + 1) * 20 >= (gaia.data?.length || 0)" @click="page++">{{ bi('下一页', 'Next') }}</button>
                  </div>
                </div>
              </details>
              <details class="catalog-disclosure">
                <summary>
                  <span>{{ bi('实际 ADQL 查询语句', 'Executed ADQL Query') }}</span>
                  <span class="catalog-disclosure-meta">TAP</span>
                </summary>
                <div class="catalog-disclosure-body">
                  <pre>{{ gaia.adql }}</pre>
                </div>
              </details>
              <details class="catalog-disclosure">
                <summary>
                  <span>{{ bi('原始条件、单位与统计 JSON', 'Query, Units & Stats JSON') }}</span>
                  <span class="catalog-disclosure-meta">{{ bi('元数据', 'Metadata') }}</span>
                </summary>
                <div class="catalog-disclosure-body">
                  <pre>{{ text({ release: gaia.release, table: gaia.table, query: gaia.query, units: gaia.units, analysis: gaia.analysis }) }}</pre>
                </div>
              </details>
            </div>

            <div v-if="hasPlotData && !disableExport" class="catalog-action-grid">
              <RouterLink class="catalog-action-card is-accent" :to="plotDestination">
                <span class="catalog-action-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M4 19h16M7 15l3.5-4.5 3.5 2.5 4.5-6" /></svg>
                </span>
                <span class="catalog-action-copy">
                  <strong>{{ bi('AI 定制绘图', 'Custom AI Plot') }}</strong>
                  <small>{{ bi('写入对话生成脚本图', 'Draft plot script in chat') }}</small>
                </span>
              </RouterLink>
              <button type="button" class="catalog-action-card" @click="saveCurrentGaiaToProject">
                <span class="catalog-action-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2Z" /><path d="M17 21v-8H7v8M7 3v5h8" /></svg>
                </span>
                <span class="catalog-action-copy">
                  <strong>{{ bi('保存到项目', 'Save to Project') }}</strong>
                  <small>{{ bi('作为项目数据表版本保存', 'Save as versioned project table') }}</small>
                </span>
              </button>
              <button type="button" class="catalog-action-card" @click="openExportDialog">
                <span class="catalog-action-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M12 3v12m-4-4 4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" /></svg>
                </span>
                <span class="catalog-action-copy">
                  <strong>{{ bi('导出数据包', 'Export Data Bundle') }}</strong>
                  <small>{{ bi('CSV、快速图与 ZIP', 'CSV, quick plots & ZIP') }}</small>
                </span>
              </button>
            </div>

            <footer class="catalog-footer-card">
              <div class="catalog-footer-top">
                <div class="catalog-footer-links">
                  <a v-if="safeLink(gaia.source.url)" :href="safeLink(gaia.source.url)!" class="ui-pill ui-pill-gaia" target="_blank" rel="noopener noreferrer">{{ gaia.status === 'error' ? bi('Gaia 查询目标 ↗', 'Gaia Target ↗') : bi('Gaia 来源 ↗', 'Gaia Source ↗') }}</a>
                  <span v-else class="small muted">{{ gaia.source.url }}</span>
                  <span v-if="gaiaMirrorLabel" class="ui-pill ui-pill-neutral">{{ gaiaMirrorLabel }}</span>
                </div>
                <span class="small muted results-source-time" :title="gaia.source.retrieved_at">{{ bi('检索于', 'Retrieved') }} {{ formatSourceTime(gaia.source.retrieved_at) }}</span>
              </div>
              <details v-if="gaia.warnings?.length" class="catalog-caveats">
                <summary>
                  <span>{{ bi('仅描述本次交付样本，位置候选源不等同成员确认', 'Sample-only summary; positional candidates ≠ cluster membership') }}</span>
                  <em>{{ gaia.warnings.length }} {{ bi('条口径说明', 'caveat(s)') }}</em>
                </summary>
                <ul class="catalog-caveat-list">
                  <li v-for="warning in gaia.warnings" :key="warning">{{ warning }}</li>
                </ul>
              </details>
            </footer>
          </template>
        </section>

        <!-- VizieR Catalog -->
        <section v-else-if="view === 'vizier' && response?.vizier_results?.length" class="source-section catalog-section">
          <UiSelect
            v-if="response.vizier_results.length > 1"
            v-model="vizierIndex"
            variant="compact"
            :aria-label="bi('VizieR 查询批次', 'VizieR Query Batch')"
            :options="response.vizier_results.map((result, i) => ({
              value: i,
              label: bi(`第 ${i + 1} 次 · ${result.catalog_id} · ${result.status === 'success' ? `${result.returned_count} 行` : result.status}`, `Batch #${i + 1} · ${result.catalog_id} · ${result.status === 'success' ? `${result.returned_count} rows` : result.status}`),
            })) as UiSelectOption<number>[]"
          />
          <template v-if="activeVizier">
            <div v-if="activeVizier.error" class="result-advisory-card is-danger" role="alert">
              <span class="result-advisory-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="M12 8v5m0 3.5h.01" /></svg>
              </span>
              <div class="result-advisory-copy">
                <p>{{ publicFailureLabel(activeVizier.error.code, 'query_vizier', bi) }}</p>
              </div>
            </div>

            <div class="catalog-metrics">
              <div class="catalog-metric-tile">
                <span class="catalog-metric-label">{{ bi('星表', 'Catalog') }}</span>
                <strong class="catalog-metric-value is-compact" :title="activeVizier.catalog_id">{{ activeVizier.catalog_id }}</strong>
                <span class="catalog-metric-sub">{{ activeVizier.coordinate_frame }} · {{ activeVizier.ref_epoch || bi('历元见元数据', 'See metadata epoch') }}</span>
              </div>
              <div class="catalog-metric-tile">
                <span class="catalog-metric-label">{{ bi('交付行 / 列', 'Rows / Cols') }}</span>
                <strong class="catalog-metric-value">{{ activeVizier.returned_count }}</strong>
                <span class="catalog-metric-sub">{{ activeVizier.columns?.length || 0 }} {{ bi('列星表字段', 'catalog columns') }}</span>
              </div>
              <div
                class="catalog-metric-tile"
                :class="{ 'is-truncated': activeVizier.status === 'success' && (activeVizier.truncated || activeVizier.archive_overflow) }"
                :title="activeVizier.truncated || activeVizier.archive_overflow ? bi(`视场内符合条件的源多于本次上限，仅返回前 ${activeVizier.returned_count} 颗`, `Truncated; top ${activeVizier.returned_count} returned`) : bi('当前检索条件下已全部返回', 'Complete sample returned')"
              >
                <span class="catalog-metric-label">{{ bi('返回范围', 'Scope') }}</span>
                <strong class="catalog-metric-value">
                  <span
                    class="catalog-scope-dot"
                    :class="activeVizier.status !== 'success' ? 'is-warn' : activeVizier.truncated || activeVizier.archive_overflow ? 'is-warn' : 'is-ok'"
                    aria-hidden="true"
                  />
                  {{ activeVizier.status !== 'success' ? queryStatusLabel(activeVizier.status) : activeVizier.truncated ? bi(`仅前 ${activeVizier.returned_count} 颗`, `Top ${activeVizier.returned_count}`) : bi('全部返回', 'Complete') }}
                </strong>
                <span class="catalog-metric-sub">
                  {{ activeVizier.status !== 'success' ? bi('未取得数据', 'Unavailable') : activeVizier.archive_overflow ? bi('还有更多 · 达服务端上限', 'More rows · archive cap') : activeVizier.truncated ? bi('视场内还有更多源', 'Truncated sample') : bi('条件内完整样本', 'Full match sample') }}
                </span>
              </div>
            </div>

            <div v-if="activeVizier.rows?.length" class="catalog-table-card">
              <div class="table-scroll" tabindex="0" :aria-label="bi('VizieR 数据表', 'VizieR table')">
                <table>
                  <thead>
                    <tr>
                      <th v-for="col in activeVizier.columns" :key="col">{{ col }}<small>{{ activeVizier.units?.[col] }}</small></th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(row, rIdx) in activeVizierRows" :key="rIdx">
                      <td v-for="col in activeVizier.columns" :key="col">{{ text(row[col]) }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div v-if="(activeVizier.rows?.length || 0) > 20" class="pagination catalog-table-pagination">
                <button type="button" :disabled="vizierPage === 0" @click="vizierPage--">{{ bi('上一页', 'Prev') }}</button>
                <span>{{ vizierPage + 1 }} / {{ Math.max(1, Math.ceil((activeVizier.rows?.length || 0) / 20)) }}</span>
                <button type="button" :disabled="(vizierPage + 1) * 20 >= (activeVizier.rows?.length || 0)" @click="vizierPage++">{{ bi('下一页', 'Next') }}</button>
              </div>
            </div>

            <div class="catalog-disclosure-group">
              <details class="catalog-disclosure">
                <summary>
                  <span>{{ bi('实际查询式与列单位', 'Executed ADQL & Units') }}</span>
                  <span class="catalog-disclosure-meta">{{ activeVizier.columns?.length || 0 }} {{ bi('列', 'cols') }}</span>
                </summary>
                <div class="catalog-disclosure-body">
                  <pre>{{ activeVizier.adql }}</pre>
                  <pre>{{ text(activeVizier.units) }}</pre>
                </div>
              </details>
            </div>

            <div v-if="activeVizier.status === 'success' && activeVizier.rows?.length && !isStandaloneSnapshot" class="catalog-action-grid">
              <button type="button" class="catalog-action-card is-accent" @click="saveCurrentVizierToProject">
                <span class="catalog-action-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2Z" /><path d="M17 21v-8H7v8M7 3v5h8" /></svg>
                </span>
                <span class="catalog-action-copy">
                  <strong>{{ bi('保存到项目', 'Save to Project') }}</strong>
                  <small>{{ bi('作为项目数据表版本保存', 'Save as versioned project table') }}</small>
                </span>
              </button>
            </div>

            <footer class="catalog-footer-card">
              <div class="catalog-footer-top">
                <div class="catalog-footer-links">
                  <a v-if="safeLink(activeVizier.cds_url)" :href="safeLink(activeVizier.cds_url)!" class="ui-pill ui-pill-simbad" target="_blank" rel="noopener noreferrer">{{ bi('CDS VizieR 目录 ↗', 'CDS VizieR Catalog ↗') }}</a>
                  <span v-else class="ui-pill ui-pill-simbad">{{ activeVizier.catalog_id }}</span>
                  <span v-if="vizierMirrorLabel" class="ui-pill ui-pill-neutral">{{ vizierMirrorLabel }}</span>
                </div>
                <span class="small muted results-source-time" :title="activeVizier.source.retrieved_at">{{ bi('检索于', 'Retrieved') }} {{ formatSourceTime(activeVizier.source.retrieved_at) }}</span>
              </div>
              <details v-if="activeVizier.warnings?.length" class="catalog-caveats">
                <summary>
                  <span>{{ bi('圆锥候选源不等同确认匹配，跨历元需留意自行', 'Cone candidates are not confirmed IDs; mind proper motion') }}</span>
                  <em>{{ activeVizier.warnings.length }} {{ bi('条口径说明', 'caveat(s)') }}</em>
                </summary>
                <ul class="catalog-caveat-list">
                  <li v-for="warning in activeVizier.warnings" :key="warning">{{ warning }}</li>
                </ul>
              </details>
            </footer>
          </template>
        </section>

        <!-- ADS Literature -->
        <section v-else-if="view === 'ads' && response?.literature_results?.length" class="source-section ads-results">
          <article v-for="(result, i) in response.literature_results" :key="i" class="paper-query">
            <header class="ads-query-heading">
              <h3>
{{ response.literature_results.length > 1
                ? bi(`ADS 检索 ${i + 1}`, `ADS Query #${i + 1}`)
                : bi('ADS 检索', 'ADS Query') }}
</h3>
              <span class="ui-pill" :class="result.status === 'success' ? 'ui-pill-success' : result.status === 'not_found' ? 'ui-pill-warning' : 'ui-pill-danger'" :title="result.status">{{ queryStatusLabel(result.status) }}</span>
              <time v-if="i === 0 && turn?.received_at" class="results-source-time" :datetime="turn.received_at">
                {{ artifactPath ? bi('快照', 'Snapshot') : bi('接收', 'Received') }} {{ formatSourceTime(turn.received_at) }}
              </time>
            </header>
            <div class="ads-query-stats">
              <span>{{ bi('本页', 'Shown') }} <strong>{{ result.returned_count }}</strong> / {{ bi('总命中', 'Total') }} <strong>{{ text(result.total_found) }}</strong></span>
              <span :title="result.sort">{{ adsSortLabel(result.sort) }}</span>
            </div>
            <pre>{{ result.query }}</pre>
            <p v-if="result.error" class="notice danger">{{ publicFailureLabel(result.error.code, 'search_ads', bi) }}</p>
            <div class="ads-query-source">
              <a v-if="safeLink(result.source.url)" :href="safeLink(result.source.url)!" class="ui-pill ui-pill-ads" target="_blank" rel="noopener noreferrer">{{ result.status === 'error' ? bi('ADS 查询目标 ↗', 'ADS Target ↗') : bi('ADS 检索来源 ↗', 'ADS Source ↗') }}</a>
              <span v-else class="small muted">{{ result.source.url }}</span>
              <time class="results-source-time" :datetime="result.source.retrieved_at">{{ bi('检索', 'Retrieved') }} {{ formatSourceTime(result.source.retrieved_at) }}</time>
            </div>
            <article v-for="(paper, paperIdx) in result.papers" :key="paper.bibcode" class="paper">
              <div class="ui-pill-list">
                <span class="ui-pill ui-pill-mono">#{{ paperIdx + 1 }}</span>
                <span class="ui-pill ui-pill-ads">{{ paper.year || bi('年份未知', 'Year N/A') }}</span>
                <span v-if="paper.publication" class="ui-pill ui-pill-neutral paper-ellipsis-pill" :title="paper.publication">{{ paper.publication }}</span>
                <span class="ui-pill ui-pill-accent">{{ bi('被引', 'Citations') }} {{ text(paper.citation_count) }}</span>
              </div>
              <h3>{{ paper.title || bi('未提供标题', 'Untitled') }}</h3>
              <p class="small muted paper-authors">{{ paper.authors?.join(', ') || bi('作者未提供', 'Authors N/A') }}</p>
              <div class="ui-pill-list">
                <span class="ui-pill ui-pill-mono paper-ellipsis-pill" :title="paper.bibcode">{{ paper.bibcode }}</span>
                <span v-if="paper.arxiv_id" class="ui-pill ui-pill-mono paper-ellipsis-pill" :title="`arXiv:${paper.arxiv_id}`">arXiv:{{ paper.arxiv_id }}</span>
                <span v-if="paper.doi?.length" class="ui-pill ui-pill-mono paper-ellipsis-pill" :title="`DOI ${paper.doi[0]}`">DOI {{ paper.doi[0] }}</span>
              </div>
              <details><summary>{{ bi('摘要 · 总结仅根据摘要', 'Abstract · Summary strictly abstract-based') }}</summary><p class="abstract">{{ paper.abstract || bi('未提供摘要，不推测结论。', 'No abstract provided.') }}</p></details>
              <div class="paper-actions-row">
                <div class="paper-source-links">
                  <a v-if="safeLink(paper.source.url)" :href="safeLink(paper.source.url)!" class="ui-pill ui-pill-ads" target="_blank" rel="noopener noreferrer">{{ bi('ADS 原始记录 ↗', 'ADS Record ↗') }}</a>
                  <span v-else class="small muted">{{ paper.source.url }}</span>
                  <span class="small muted results-source-time" :title="paper.source.retrieved_at">{{ formatSourceTime(paper.source.retrieved_at) }}</span>
                </div>
                <div v-if="result.status === 'success'" class="paper-library-control">
                  <template v-if="savedLiterature[paper.bibcode]">
                    <span class="ui-pill ui-pill-success">{{ bi('已在文献库', 'In Library') }}</span>
                    <RouterLink
                      class="paper-library-link"
                      :to="`/literature/${encodeURIComponent(savedLiterature[paper.bibcode]!)}`"
                    >
                      {{ bi('查看详情 ↗', 'Details ↗') }}
                    </RouterLink>
                  </template>
                  <button
                    v-else
                    type="button"
                    class="paper-save-btn"
                    :disabled="savingPaperKey !== ''"
                    @click="saveAdsPaper(i, paperIdx + 1, paper.bibcode)"
                  >
                    {{ savingPaperKey === `${i}:${paper.bibcode}` ? bi('正在入库…', 'Saving…') : bi('加入文献库', 'Save to Library') }}
                  </button>
                </div>
              </div>
              <p
                v-if="literatureNotice[`${i}:${paper.bibcode}`]"
                class="paper-save-feedback"
                :class="literatureNotice[`${i}:${paper.bibcode}`]?.kind === 'error' ? 'is-error' : 'is-success'"
                role="status"
              >
                {{ literatureNotice[`${i}:${paper.bibcode}`]?.message }}
              </p>
            </article>
          </article>
        </section>

        <!-- SIMBAD Objects -->
        <section v-else-if="view === 'simbad' && response?.results?.length" class="source-section">
          <article v-for="(result, i) in response.results" :key="i" class="object-result">
            <div class="ui-card-head">
              <h3>{{ result.object_name }}</h3>
              <span class="ui-pill" :class="result.status === 'success' ? 'ui-pill-simbad' : result.status === 'not_found' ? 'ui-pill-warning' : 'ui-pill-danger'" :title="result.status">{{ queryStatusLabel(result.status) }}</span>
            </div>
            <p v-if="result.error" class="notice" :class="{ danger: result.status === 'error' }">{{ publicFailureLabel(result.error.code, 'query_simbad', bi) }}</p>
            <dl v-if="result.data" class="ui-param-grid">
              <div v-for="(value, field) in result.data" :key="field" class="ui-param-tile">
                <dt>{{ field }}</dt>
                <dd>{{ text(value) }}</dd>
              </div>
            </dl>
            <div class="ui-card-head">
              <a v-if="safeLink(result.source.url)" :href="safeLink(result.source.url)!" class="ui-pill ui-pill-simbad" target="_blank" rel="noopener noreferrer">{{ result.status === 'error' ? bi('SIMBAD 查询目标 ↗', 'SIMBAD Target ↗') : bi('SIMBAD 来源 ↗', 'SIMBAD Source ↗') }}</a>
              <span v-else class="small muted">{{ result.source.url }}</span>
              <span class="small muted results-source-time" :title="result.source.retrieved_at">{{ bi('检索于', 'Retrieved') }} {{ formatSourceTime(result.source.retrieved_at) }}</span>
            </div>
          </article>
        </section>

        <!-- Quick Charts & Data Export Bundle -->
        <section v-else-if="view === 'export' && !disableExport" class="export-section ui-card-subtle" :aria-label="bi('图表与下载', 'Figures & Downloads')">
          <h3>{{ bi('快速图表与数据包', 'Quick Figures & Data Bundle') }}</h3>
          <p class="small muted">{{ artifactPath ? bi('基于保存的完整快照。', 'Based on frozen snapshot.') : bi('基于完整查询结果。', 'Based on full query output.') }}{{ bi('图表只描述交付样本。', 'Figures reflect delivered sample only.') }}</p>
          <div v-if="response?.gaia_results?.length" class="plot-options">
            <label v-for="(name, kind) in names" :key="kind" class="ui-chip-toggle">
              <input v-model="kinds" type="checkbox" :value="kind" :disabled="busy || !hasPlotData">
              {{ name }}
            </label>
          </div>
          <div class="export-actions">
            <button :disabled="busy" class="button-secondary" @click="generate">{{ busy ? bi('正在生成…', 'Generating…') : bi('生成预览与数据包', 'Generate Preview & Bundle') }}</button>
            <button v-if="artifact" class="button-primary" @click="save">{{ bi('下载 ZIP', 'Download ZIP') }}</button>
          </div>
          <StatusNotice v-if="error" :title="bi('结果导出未完成', 'Export Failed')" :message="error" @dismiss="error = ''" />
          <template v-if="artifact">
            <p class="small muted">{{ bi('导出', 'Export') }} {{ artifact.export_status === 'partial' ? bi('部分完成', 'partial') : bi('完成', 'complete') }} · {{ artifact.exporter_version }}<br>{{ bi('有效期至', 'Expires') }} {{ artifact.expires_at }}</p>
            <ArtifactFileViewer
              v-if="artifact.figures.length"
              :items="artifact.figures.map(fig => ({ id: fig.figure_id, name: `${names[fig.kind] || fig.kind}.png`, subtitle: bi('快速图表导出', 'Quick export figure'), category: 'image', mediaType: 'image/png', url: apiUrl(fig.url) }))"
              compact
            />
            <template v-if="manifest">
              <p v-for="(plot, i) in manifest.plots" :key="i" class="small">{{ names[String(plot.kind)] }}: {{ plot.status === 'success' ? bi('已生成', 'Generated') : reasons[String(plot.reason)] || bi('未生成', 'Not generated') }}</p>
            </template>
          </template>
        </section>
      </template>
    </div>

    <dialog
      v-if="!disableExport"
      ref="exportDialog"
      class="project-dialog catalog-export-dialog"
      aria-labelledby="catalog-export-dialog-title"
    >
      <header class="catalog-export-head">
        <div>
          <h2 id="catalog-export-dialog-title">{{ bi('导出数据包与快速预览图', 'Export Data Bundle & Preview Plots') }}</h2>
          <p class="small muted">{{ artifactPath ? bi('基于保存的完整快照', 'From saved snapshot') : bi('基于当前检索样本', 'From current query sample') }}{{ bi('，可按需勾选附带诊断图一并打包为 ZIP。', '; select diagnostic figures to include in ZIP.') }}</p>
        </div>
        <button type="button" class="catalog-export-close" :aria-label="bi('关闭', 'Close')" @click="closeExportDialog">×</button>
      </header>
      <div class="catalog-export-body">
        <div v-if="response?.gaia_results?.length" class="plot-options">
          <label v-for="(name, kind) in names" :key="kind" class="ui-chip-toggle">
            <input v-model="kinds" type="checkbox" :value="kind" :disabled="busy || !hasPlotData">
            {{ name }}
          </label>
        </div>
        <StatusNotice v-if="error" :title="bi('结果导出未完成', 'Export Failed')" :message="error" @dismiss="error = ''" />
        <template v-if="artifact">
          <p class="small muted">{{ bi('导出', 'Export') }} {{ artifact.export_status === 'partial' ? bi('部分完成', 'partial') : bi('完成', 'complete') }} · {{ artifact.exporter_version }} · {{ bi('有效期至', 'Expires') }} {{ formatUtc(artifact.expires_at) }}</p>
          <ArtifactFileViewer
            v-if="artifact.figures.length"
            :items="artifact.figures.map(fig => ({ id: fig.figure_id, name: `${names[fig.kind] || fig.kind}.png`, subtitle: bi('快速图表导出', 'Quick export figure'), category: 'image', mediaType: 'image/png', url: apiUrl(fig.url) }))"
            compact
          />
          <div v-if="manifest?.plots?.length" class="catalog-export-manifest">
            <p v-for="(plot, i) in manifest.plots" :key="i" class="small muted">{{ names[String(plot.kind)] }}: {{ plot.status === 'success' ? bi('已生成', 'Generated') : reasons[String(plot.reason)] || bi('未生成', 'Not generated') }}</p>
          </div>
        </template>
        <div class="catalog-export-footer">
          <button type="button" class="button-secondary" @click="closeExportDialog">{{ bi('关闭', 'Close') }}</button>
          <button v-if="artifact" type="button" class="button-secondary" @click="save">{{ bi('下载 ZIP', 'Download ZIP') }}</button>
          <button type="button" :disabled="busy" class="button-primary" @click="generate">{{ busy ? bi('正在生成…', 'Generating…') : artifact ? bi('重新生成', 'Regenerate') : bi('生成数据包与预览图', 'Generate Bundle & Plots') }}</button>
        </div>
      </div>
    </dialog>

    <!-- Full-Resolution Scientific Figure Lightbox -->
    <!-- Uploads have lightweight rows in the overview; the full viewer exists only on demand. -->
    <dialog
      ref="attachmentDialog"
      class="project-dialog canvas-attachment-dialog"
      :aria-label="bi('附件预览', 'Attachment preview')"
      @cancel.prevent="closeAttachmentPreview"
      @close="resetAttachmentPreview"
    >
      <header class="canvas-lightbox-head">
        <h2 class="canvas-attachment-heading" tabindex="-1" autofocus>{{ bi('附件预览', 'Attachment preview') }}</h2>
        <button type="button" class="dialog-close canvas-attachment-close" :aria-label="bi('关闭附件预览', 'Close attachment preview')" data-tooltip="" @click="closeAttachmentPreview">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg>
        </button>
      </header>
      <div v-if="attachmentPreview" class="canvas-attachment-dialog-body">
        <ArtifactFileViewer :key="attachmentPreview.id" :items="attachmentPreviewItems" :initial-id="attachmentPreview.id" />
      </div>
    </dialog>

    <dialog
      ref="lightboxDialog"
      class="project-dialog canvas-lightbox-dialog"
      :aria-label="lightboxItem?.title || bi('图像放大审阅', 'Figure inspection')"
    >
      <template v-if="lightboxItem">
        <header class="canvas-lightbox-head">
          <div class="spotlight-meta">
            <strong>{{ lightboxItem.title }}</strong>
            <small>{{ lightboxItem.subtitle }}</small>
          </div>
          <div class="canvas-lightbox-actions">
            <button
              v-if="lightboxItem.downloadUrl"
              type="button"
              class="spotlight-btn"
              :disabled="artifactDownloading"
              @click="triggerAuthenticatedDownload(lightboxItem.downloadUrl, lightboxItem.title)"
            >
{{ bi('下载图像', 'Download') }}
</button>
            <button
              v-if="lightboxItem.pdfUrl"
              type="button"
              class="spotlight-btn"
              :disabled="artifactDownloading"
              @click="triggerAuthenticatedDownload(lightboxItem.pdfUrl, lightboxItem.title.replace(/\.[^.]+$/, '.pdf'))"
            >
{{ bi('下载 PDF', 'Download PDF') }}
</button>
            <button type="button" class="catalog-export-close" :aria-label="bi('关闭', 'Close')" @click="closeFigureLightbox">×</button>
          </div>
        </header>
        <div class="canvas-lightbox-stage">
          <img :src="lightboxItem.imageUrl" :alt="lightboxItem.title" class="canvas-lightbox-img">
        </div>
      </template>
    </dialog>
  </aside>
</template>

<style scoped>
.results-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.results-title-block {
  min-width: 0;
  display: flex;
  align-items: center;
}

.results-title-block h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.35;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.results-header-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.result-icon-action {
  width: 30px;
  height: 30px;
  min-height: 30px;
  padding: 0;
  margin: 0;
  align-self: center;
  border-radius: 9px;
  border: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--surface-card) 72%, transparent);
  box-shadow: none;
  color: var(--text-secondary);
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: border-color 0.16s ease, color 0.16s ease, background 0.16s ease;
}

.result-icon-action svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.result-icon-action:hover,
.result-icon-action[aria-pressed="true"] {
  border-color: color-mix(in srgb, var(--accent) 52%, var(--border-strong));
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 10%, var(--surface-card));
}

.results-live-banner {
  margin: 0;
  padding: 9px 12px;
  border-radius: 11px;
  border: 1px solid color-mix(in srgb, var(--accent) 26%, var(--border-subtle));
  background: color-mix(in srgb, var(--accent) 8%, var(--surface-card));
  color: var(--text-secondary);
  font-size: 12px;
  display: flex;
  align-items: center;
  gap: 8px;
}

.live-dot {
  position: relative;
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 22%, transparent);
  flex-shrink: 0;
}

.live-dot::after {
  content: '';
  position: absolute;
  inset: -4px;
  border-radius: 999px;
  border: 1.5px solid color-mix(in srgb, var(--accent) 62%, transparent);
  animation: result-live-ripple 1.8s var(--ease-out, cubic-bezier(0.16, 1, 0.3, 1)) infinite;
  pointer-events: none;
}

@keyframes result-live-ripple {
  0% { opacity: 0.85; transform: scale(0.75); }
  100% { opacity: 0; transform: scale(1.9); }
}

@media (prefers-reduced-motion: reduce) {
  .live-dot::after { animation: none; opacity: 0; }
}

.results-nav-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 28px;
}

.results-timestamp {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.results-source-time {
  font-family: var(--font-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.result-advisory-card {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--line) 92%, transparent);
  background: color-mix(in srgb, var(--surface-card) 82%, transparent);
  box-shadow: var(--shadow-card);
}

.result-advisory-card.is-warning {
  border-color: color-mix(in srgb, var(--warning) 24%, var(--line));
}

.result-advisory-card.is-danger {
  border-color: color-mix(in srgb, var(--danger) 28%, var(--line));
}

.result-advisory-icon {
  width: 24px;
  height: 24px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  flex-shrink: 0;
  margin-top: 1px;
}

.result-advisory-card.is-warning .result-advisory-icon {
  background: var(--warning-soft);
  color: var(--warning);
  border: 1px solid color-mix(in srgb, var(--warning) 22%, transparent);
}

.result-advisory-card.is-danger .result-advisory-icon {
  background: var(--danger-soft);
  color: var(--danger);
  border: 1px solid color-mix(in srgb, var(--danger) 24%, transparent);
}

.result-advisory-icon svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.result-advisory-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
}

.result-advisory-copy p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--text-primary);
  word-break: break-word;
}

.result-advisory-code {
  display: inline-flex;
  align-items: center;
  padding: 1px 7px;
  border-radius: 6px;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-muted);
  background: color-mix(in srgb, var(--surface-muted) 86%, transparent);
  border: 1px solid color-mix(in srgb, var(--line) 80%, transparent);
}

.results-back-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 26px;
  padding: 0 9px 0 6px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--border-subtle) 85%, transparent);
  background: color-mix(in srgb, var(--surface-card) 70%, transparent);
  box-shadow: none;
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 560;
  cursor: pointer;
  transition: border-color 0.15s ease, color 0.15s ease, background 0.15s ease;
}

.results-back-btn svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform 200ms var(--ease-out, ease);
}

.results-back-btn:hover {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--border-strong));
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 8%, var(--surface-card));
}

.results-back-btn:hover svg {
  transform: translateX(-2px);
}

.overview-sections {
  display: grid;
  gap: 18px;
  animation: surface-fade-in 240ms var(--ease-out, ease) backwards;
}

.overview-group {
  display: grid;
  gap: 7px;
}

.overview-group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 4px;
  font-size: 11.5px;
  font-weight: 640;
  color: var(--text-muted);
  letter-spacing: 0.02em;
}

.overview-group-head em {
  font-style: normal;
  font-size: 11px;
  font-weight: 660;
  padding: 1px 7px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--surface-muted) 90%, transparent);
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}

.overview-list {
  display: grid;
  gap: 4px;
}

.overview-row {
  width: 100%;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  padding: 9px 11px;
  border-radius: 11px;
  border: 1px solid transparent;
  background: color-mix(in srgb, var(--surface-card) 52%, transparent);
  box-shadow: none;
  text-align: left;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease, transform 0.15s ease;
}

.overview-row:hover {
  background: color-mix(in srgb, var(--surface-card) 88%, transparent);
  border-color: color-mix(in srgb, var(--accent) 30%, var(--border-subtle));
  transform: translateY(-1px);
}

.overview-row-badge {
  min-width: 34px;
  height: 24px;
  padding: 0 6px;
  border-radius: 7px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.03em;
  background: color-mix(in srgb, var(--accent) 12%, var(--surface-muted));
  color: var(--accent);
}

.overview-row-badge.is-pdf {
  background: rgba(239, 68, 68, 0.12);
  color: #dc2626;
}

.overview-row-badge.is-pptx {
  background: rgba(234, 88, 12, 0.14);
  color: #c2410c;
}

.overview-row-badge.is-docx {
  background: rgba(37, 99, 235, 0.13);
  color: #1d4ed8;
}

.overview-row-badge.is-xlsx {
  background: rgba(22, 163, 74, 0.13);
  color: #15803d;
}

.overview-row-badge.is-html {
  background: rgba(124, 58, 237, 0.13);
  color: #6d28d9;
}

.spotlight-html-frame {
  display: block;
  width: 100%;
  height: 360px;
  border: 0;
  background: #ffffff;
}

.overview-row-badge.is-image,
.overview-row-badge.is-plot {
  background: rgba(16, 185, 129, 0.12);
  color: #059669;
}

.overview-row-badge.is-compute {
  background: rgba(99, 102, 241, 0.13);
  color: #4f46e5;
}

.overview-row-badge.is-ads {
  background: rgba(59, 130, 246, 0.12);
  color: #2563eb;
}

.overview-row-badge.is-simbad {
  background: rgba(217, 119, 6, 0.12);
  color: #b45309;
}

.overview-row-copy {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.overview-row-copy strong {
  font-size: 12.5px;
  font-weight: 620;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.overview-row-copy small {
  font-size: 11px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.overview-row-arrow {
  font-size: 16px;
  color: var(--text-muted);
  line-height: 1;
  transition: transform 200ms var(--ease-out, ease), color 180ms ease;
}

.overview-row:hover .overview-row-arrow {
  color: var(--accent);
  transform: translateX(2.5px);
}

.tab-count {
  font-style: normal;
  font-size: 10.5px;
  font-weight: 700;
  padding: 0 5px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent) 14%, transparent);
  color: var(--accent);
  font-variant-numeric: tabular-nums;
}

.results-empty-studio {
  margin: auto 0;
  padding: 40px 20px;
  display: grid;
  justify-items: center;
  text-align: center;
  gap: 8px;
}

.empty-icon-ring {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 10%, var(--surface-card));
  border: 1px solid color-mix(in srgb, var(--accent) 22%, var(--border-subtle));
}

.empty-icon-ring svg {
  width: 19px;
  height: 19px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.results-empty-studio h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 660;
  color: var(--text-primary);
}

.results-empty-studio p {
  margin: 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--text-muted);
  max-width: 280px;
}

.ads-results,
.ads-results .paper-query {
  padding: 0;
  min-width: 0;
}

.ads-results .paper-query + .paper-query {
  margin-top: var(--space-5);
  padding-top: var(--space-4);
  border-top: 1px solid var(--line);
}

.ads-query-heading,
.ads-query-stats,
.ads-query-source {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  color: var(--muted);
  overflow-wrap: anywhere;
}

.ads-query-heading h3 {
  margin: 0;
  font-size: var(--r2-label);
  line-height: 1.4;
  color: var(--ink);
}

.ads-query-heading time,
.ads-query-source time {
  margin-inline-start: auto;
  font-size: calc(12px * var(--font-scale, 1));
}

.ads-query-stats {
  margin-top: var(--space-1);
  font-size: calc(13px * var(--font-scale, 1));
  font-variant-numeric: tabular-nums;
  justify-content: space-between;
}

.ads-query-stats strong {
  color: var(--ink);
  font-weight: 600;
}

.ads-results .paper-query > pre {
  margin: var(--space-2) 0;
  padding: var(--space-2) var(--space-3);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-family: var(--font-mono);
  line-height: 1.55;
}

.paper-ellipsis-pill {
  display: inline-block;
  max-width: 100%;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: middle;
}

.paper-authors {
  overflow-wrap: anywhere;
}

.paper-actions-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 4px;
  min-width: 0;
}

.paper-source-links,
.paper-library-control {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.paper-save-btn {
  padding: 4px 11px;
  min-height: 28px;
  font-size: 12px;
  border-radius: var(--radius-pill);
  border: 1px solid color-mix(in srgb, var(--accent) 38%, transparent);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 550;
  cursor: pointer;
}

.paper-save-btn:hover:not(:disabled) {
  background: color-mix(in srgb, var(--accent) 16%, transparent);
}

.paper-save-btn:disabled {
  opacity: 0.6;
  cursor: wait;
}

.paper-library-link {
  font-size: 12px;
  font-weight: 550;
  color: var(--accent);
  text-decoration: none;
}

.paper-library-link:hover {
  text-decoration: underline;
}

.paper-save-feedback {
  margin: 4px 0 0;
  font-size: 12px;
}

.paper-save-feedback.is-success {
  color: var(--success);
}

.paper-save-feedback.is-error {
  color: var(--danger);
}

.results-sheet-handle {
  display: none;
}

.catalog-section {
  display: grid;
  gap: 12px;
  padding-top: 4px;
}

.catalog-status-note {
  margin: 0;
  padding: 9px 12px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.55;
}

.catalog-action-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.catalog-action-card {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-card);
  color: var(--ink);
  text-align: left;
  text-decoration: none;
  box-shadow: var(--shadow-card);
  cursor: pointer;
  min-width: 0;
  transition: border-color 150ms ease, background-color 150ms ease, transform 120ms ease;
}

.catalog-action-card:hover {
  border-color: color-mix(in srgb, var(--accent) 42%, var(--line));
  background: color-mix(in srgb, var(--accent) 5%, var(--surface-card));
  text-decoration: none;
}

.catalog-action-card:active {
  transform: scale(0.985);
}

.catalog-action-icon {
  width: 30px;
  height: 30px;
  flex: none;
  border-radius: 9px;
  display: grid;
  place-items: center;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--ink-secondary, var(--muted));
}

.catalog-action-card.is-accent .catalog-action-icon {
  border-color: color-mix(in srgb, var(--accent) 26%, transparent);
  background: color-mix(in srgb, var(--accent) 11%, var(--surface-card));
  color: var(--accent);
}

.catalog-action-icon svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.85;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.catalog-action-copy {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.catalog-action-copy strong {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-action-copy small {
  font-size: 11px;
  color: var(--muted);
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-export-dialog {
  width: min(560px, calc(100vw - 32px));
  max-height: calc(100dvh - 48px);
  overflow: auto;
  padding: var(--space-5);
  color: var(--ink);
}

.catalog-export-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.catalog-export-head h2 {
  margin: 0 0 4px;
  font-size: 17px;
  font-weight: 600;
  color: var(--ink);
}

.catalog-export-head p {
  margin: 0;
}

.catalog-export-close {
  width: 32px;
  height: 32px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 9px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--muted);
  font-size: 20px;
  line-height: 1;
  cursor: pointer;
}

.catalog-export-close:hover {
  background: var(--surface-subtle);
  color: var(--ink);
}

.catalog-export-body {
  display: grid;
  gap: 12px;
}

.catalog-export-footer {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 4px;
}

.catalog-export-manifest {
  display: grid;
  gap: 4px;
}

.catalog-export-manifest p {
  margin: 0;
}

.catalog-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin: 0;
}

.catalog-metric-tile {
  display: grid;
  gap: 3px;
  align-content: start;
  padding: 10px 12px;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-card);
  box-shadow: var(--shadow-card);
  min-width: 0;
}

.catalog-metric-tile.is-truncated {
  border-color: color-mix(in srgb, var(--warning) 30%, var(--line));
  background: color-mix(in srgb, var(--warning-soft) 36%, var(--surface-card));
}

.catalog-metric-label {
  font-size: 11px;
  font-weight: 500;
  color: var(--muted);
  line-height: 1.3;
}

.catalog-metric-value {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 16.5px;
  font-weight: 650;
  color: var(--ink);
  line-height: 1.25;
  font-variant-numeric: tabular-nums;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-metric-value.is-muted {
  color: var(--muted);
  font-weight: 600;
}

.catalog-metric-value.is-compact {
  font-size: 13.5px;
  font-family: var(--font-mono);
}

.catalog-metric-sub {
  font-size: 10.5px;
  color: var(--ink-tertiary, var(--muted));
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-scope-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  flex: none;
}

.catalog-scope-dot.is-warn {
  background: var(--warning);
}

.catalog-scope-dot.is-ok {
  background: var(--success);
}

.catalog-stats-card {
  display: grid;
  gap: 12px;
  padding: 13px 14px;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-card);
  box-shadow: var(--shadow-card);
}

.catalog-stats-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.catalog-stats-head h3 {
  margin: 0;
  font-size: 13.5px;
  font-weight: 620;
  color: var(--ink);
}

.catalog-stats-badges {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 5px;
}

.catalog-mini-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.catalog-conditions-grid {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 6px 14px;
  margin: 0;
  padding: 9px 11px;
  border-radius: 9px;
  background: var(--surface-subtle);
  font-size: 12px;
}

.catalog-conditions-grid dt {
  color: var(--muted);
  white-space: nowrap;
}

.catalog-conditions-grid dd {
  margin: 0;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.catalog-stats-scroll {
  overflow-x: auto;
  border-radius: 9px;
  border: 1px solid var(--line);
}

.catalog-stats-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.catalog-stats-table th,
.catalog-stats-table td {
  padding: 7px 9px;
  border-bottom: 1px solid var(--line);
  text-align: left;
  white-space: nowrap;
}

.catalog-stats-table th {
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 11px;
  font-weight: 600;
}

.catalog-stats-table th.num,
.catalog-stats-table td.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.catalog-stats-table td.metric-name {
  color: var(--ink);
  font-weight: 500;
}

.catalog-stats-table td.is-strong {
  color: var(--ink);
  font-weight: 600;
}

.catalog-stats-table td.unit {
  color: var(--muted);
  font-size: 11px;
}

.catalog-stats-table tbody tr:hover td {
  background: color-mix(in srgb, var(--accent) 4%, transparent);
}

.catalog-stats-table tbody tr:last-child td {
  border-bottom: 0;
}

.catalog-table-card {
  display: grid;
  gap: 8px;
}

.catalog-table-pagination {
  padding: 0 2px;
}

.catalog-disclosure-group {
  display: grid;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-card);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}

.catalog-disclosure {
  padding: 0;
  border-top: 0;
}

.catalog-disclosure + .catalog-disclosure {
  border-top: 1px solid var(--line);
}

.catalog-disclosure > summary {
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 13px;
  font-size: 12.5px;
  font-weight: 550;
  color: var(--ink);
  cursor: pointer;
  user-select: none;
  transition: background-color 140ms ease;
}

.catalog-disclosure > summary::-webkit-details-marker {
  display: none;
}

.catalog-disclosure > summary::before {
  content: '';
  width: 6px;
  height: 6px;
  border-right: 1.6px solid var(--muted);
  border-bottom: 1.6px solid var(--muted);
  transform: rotate(-45deg);
  transition: transform 160ms ease;
  flex: none;
  margin-right: 2px;
}

.catalog-disclosure[open] > summary::before {
  transform: rotate(45deg);
}

.catalog-disclosure > summary > span:first-child {
  flex: 1 1 auto;
}

.catalog-disclosure > summary:hover {
  background: color-mix(in srgb, var(--accent) 5%, transparent);
}

.catalog-disclosure-meta {
  font-size: 11px;
  font-weight: 500;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.catalog-disclosure-body {
  padding: 0 12px 12px;
  display: grid;
  gap: 8px;
}

.catalog-disclosure-body pre {
  margin: 0;
  border-radius: 8px;
  border: 1px solid var(--line);
}

.catalog-footer-card {
  display: grid;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
}

.catalog-footer-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.catalog-footer-links {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.catalog-caveats {
  border-top: 1px solid var(--line);
  padding: 8px 0 0;
}

.catalog-caveats > summary {
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  color: var(--muted);
  cursor: pointer;
  user-select: none;
}

.catalog-caveats > summary::-webkit-details-marker {
  display: none;
}

.catalog-caveats > summary em {
  font-style: normal;
  font-size: 11px;
  color: var(--accent);
  white-space: nowrap;
}

.catalog-caveat-list {
  margin: 8px 0 0;
  padding-left: 16px;
  display: grid;
  gap: 5px;
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--muted);
}

/* ==========================================================================
   Research Canvas (科研画布) — Observatory Stage, Dock, Spotlight & Provenance
   ========================================================================== */

.canvas-header .results-title-block {
  gap: 8px;
}

.canvas-live-indicator {
  display: inline-flex;
  align-items: center;
  margin-left: 2px;
}

.canvas-dock-wrap {
  padding: 8px 14px 6px;
  border-bottom: 1px solid var(--line);
  flex: none;
}

.canvas-dock {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 2px;
}

.canvas-dock > button {
  flex: 1 1 0;
  min-width: 0;
  min-height: 30px;
  padding: 4px 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  font-size: 12px;
  font-weight: 560;
  white-space: nowrap;
}

.canvas-dock-count {
  font-style: normal;
  font-size: 10px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  padding: 0 5px;
  line-height: 16px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--ink) 8%, transparent);
  color: var(--muted);
}

.canvas-dock > button.active .canvas-dock-count {
  background: color-mix(in srgb, var(--accent) 16%, transparent);
  color: var(--accent);
}

.canvas-stage {
  display: flex;
  flex-direction: column;
  gap: 16px;
  animation: surface-fade-in 220ms var(--ease-out, ease) backwards;
}

.canvas-spotlight {
  border-radius: var(--radius-card, 12px);
  border: 1px solid var(--line);
  background: var(--surface-card);
  box-shadow: var(--shadow-card);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.spotlight-media-frame {
  position: relative;
  background: #ffffff;
  border-bottom: 1px solid var(--line);
  padding: 10px;
  display: grid;
  place-items: center;
  min-height: 180px;
  max-height: 300px;
  cursor: zoom-in;
  overflow: hidden;
}

.spotlight-img {
  display: block;
  max-width: 100%;
  max-height: 278px;
  width: auto;
  height: auto;
  object-fit: contain;
  border-radius: 4px;
}

.spotlight-media-placeholder {
  font-size: 12px;
  color: var(--muted);
  padding: 40px 0;
}

.spotlight-zoom-hint {
  position: absolute;
  top: 10px;
  right: 10px;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  background: rgb(15 27 24 / 68%);
  color: #ffffff;
  opacity: 0;
  transition: opacity 150ms ease, transform 150ms ease;
  pointer-events: none;
}

.spotlight-zoom-hint svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.spotlight-media-frame:hover .spotlight-zoom-hint {
  opacity: 1;
}

.spotlight-foot,
.spotlight-doc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
}

.spotlight-doc-head {
  border-bottom: 1px solid var(--line);
  background: var(--surface-subtle);
}

.spotlight-meta {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.spotlight-meta strong {
  font-size: 12.5px;
  font-weight: 620;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.spotlight-meta small {
  font-size: 11px;
  color: var(--muted);
  font-family: var(--font-mono);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.spotlight-actions {
  display: flex;
  align-items: center;
  gap: 5px;
  flex: none;
}

.canvas-file-back {
  display: inline-flex;
  align-items: center;
  align-self: flex-start;
  gap: 5px;
  padding: 4px 9px;
  border: 0;
  border-radius: var(--radius-control);
  min-height: 28px;
  color: var(--muted);
  background: transparent;
  font-size: 12px;
  cursor: pointer;
}
.canvas-file-back svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.canvas-file-back:hover {
  color: var(--ink);
  background: var(--surface-subtle);
}
.spotlight-btn {
  padding: 4px 10px;
  min-height: 26px;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  font-size: 11.5px;
  font-weight: 560;
  cursor: pointer;
  box-shadow: none;
  transition: border-color 140ms ease, color 140ms ease, background-color 140ms ease;
}

.spotlight-btn:hover {
  border-color: color-mix(in srgb, var(--accent) 48%, var(--line-strong));
  color: var(--accent);
}

.spotlight-btn.is-accent {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent) 36%, var(--line));
  color: var(--accent);
}

.spotlight-btn.is-accent:hover {
  background: color-mix(in srgb, var(--accent) 18%, var(--surface-card));
}

.spotlight-plot-banner {
  padding: 16px 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 7px;
  background: linear-gradient(
    145deg,
    color-mix(in srgb, var(--accent-soft) 68%, var(--surface-card)) 0%,
    var(--surface-card) 75%
  );
}

.spotlight-plot-tag {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 650;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  border: 1px solid color-mix(in srgb, var(--accent) 26%, transparent);
}

.spotlight-plot-banner h4 {
  margin: 0;
  font-size: 14px;
  font-weight: 620;
  color: var(--ink);
  line-height: 1.4;
}

.spotlight-plot-banner p {
  margin: 0 0 4px;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.55;
}

.spotlight-doc-body {
  position: relative;
  padding: 12px 14px 16px;
  max-height: 220px;
  overflow: hidden;
  cursor: pointer;
  font-size: 12.5px;
  line-height: 1.7;
}

.spotlight-doc-fade {
  position: absolute;
  inset: auto 0 0 0;
  height: 58px;
  background: linear-gradient(180deg, transparent 0%, var(--surface-card) 92%);
  pointer-events: none;
}

.spotlight-switcher {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border-top: 1px solid var(--line);
  background: var(--surface-subtle);
  overflow-x: auto;
  scrollbar-width: thin;
}

.spotlight-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 170px;
  padding: 3px 9px 3px 5px;
  min-height: 25px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-card);
  color: var(--muted);
  font-size: 11.5px;
  cursor: pointer;
  box-shadow: none;
  flex: none;
  transition: border-color 140ms ease, color 140ms ease, background-color 140ms ease;
}

.spotlight-chip.active {
  border-color: color-mix(in srgb, var(--accent) 46%, var(--line));
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 560;
}

.spotlight-chip-badge {
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 999px;
  background: var(--surface-tint);
  color: var(--muted);
}

.spotlight-chip.active .spotlight-chip-badge {
  background: color-mix(in srgb, var(--accent) 18%, transparent);
  color: var(--accent);
}

.spotlight-chip-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.canvas-section {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.canvas-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 3px;
  font-size: 11.5px;
  font-weight: 640;
  color: var(--muted);
  letter-spacing: 0.02em;
}

.canvas-section-head em {
  font-style: normal;
  font-size: 10.5px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--surface-tint);
  color: var(--muted);
}

.canvas-evidence-rail {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.canvas-evidence-rail {
  padding-bottom: 4px;
}

.canvas-prov-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 5px 10px 5px 6px;
  min-height: 29px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-card);
  color: var(--ink);
  font-size: 12px;
  cursor: pointer;
  box-shadow: none;
  transition: transform 140ms ease, border-color 140ms ease, background-color 140ms ease;
}

.canvas-prov-pill:hover {
  transform: translateY(-1px);
  border-color: color-mix(in srgb, var(--accent) 44%, var(--line));
}

.canvas-prov-badge {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
  white-space: nowrap;
}

.canvas-prov-label {
  font-size: 11.5px;
  font-weight: 540;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.canvas-prov-pill.is-gaia .canvas-prov-badge,
.canvas-prov-pill.is-table .canvas-prov-badge {
  background: var(--badge-gaia-bg);
  color: var(--badge-gaia-fg);
}
.canvas-prov-pill.is-gaia.is-active,
.canvas-prov-pill.is-table.is-active {
  border-color: var(--badge-gaia-border);
  background: var(--badge-gaia-bg);
  color: var(--badge-gaia-fg);
}

.canvas-prov-pill.is-simbad .canvas-prov-badge,
.canvas-prov-pill.is-vizier .canvas-prov-badge {
  background: var(--badge-simbad-bg);
  color: var(--badge-simbad-fg);
}
.canvas-prov-pill.is-simbad.is-active,
.canvas-prov-pill.is-vizier.is-active {
  border-color: var(--badge-simbad-border);
  background: var(--badge-simbad-bg);
  color: var(--badge-simbad-fg);
}

.canvas-prov-pill.is-ads .canvas-prov-badge {
  background: var(--badge-ads-bg);
  color: var(--badge-ads-fg);
}
.canvas-prov-pill.is-ads.is-active {
  border-color: var(--badge-ads-border);
  background: var(--badge-ads-bg);
  color: var(--badge-ads-fg);
}

.canvas-prov-pill.is-compute .canvas-prov-badge {
  background: var(--badge-compute-bg);
  color: var(--badge-compute-fg);
}
.canvas-prov-pill.is-compute.is-active {
  border-color: var(--badge-compute-border);
  background: var(--badge-compute-bg);
  color: var(--badge-compute-fg);
}

.canvas-empty-stage {
  margin: auto 0;
  padding: 44px 20px 32px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 10px;
}

.canvas-reticle {
  width: 56px;
  height: 56px;
  display: grid;
  place-items: center;
  color: var(--accent);
}

.canvas-reticle svg {
  width: 52px;
  height: 52px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.4;
  stroke-linecap: round;
}

.canvas-empty-stage h3 {
  margin: 2px 0 0;
  font-size: 15px;
  font-weight: 620;
  color: var(--ink);
  letter-spacing: -0.01em;
}

.canvas-empty-sub {
  margin: 0;
  max-width: 268px;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--muted);
}

.canvas-cap-grid {
  margin-top: 12px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 14px;
  max-width: 296px;
  width: 100%;
  text-align: left;
}

.canvas-cap-item {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 11.5px;
  color: var(--muted);
  white-space: nowrap;
}

.cap-dot {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  flex: none;
}

.cap-dot.is-plot { background: var(--accent); }
.cap-dot.is-file { background: var(--badge-ads-fg, #284a7c); }
.cap-dot.is-gaia { background: var(--badge-simbad-fg, #7d501b); }
.cap-dot.is-compute { background: var(--badge-compute-fg, #4f397a); }

/* User attachments preview independently of the canvas layout. */
.canvas-attachment-dialog {
  width: min(800px, calc(100vw - 28px));
  max-width: 800px;
  max-height: min(88dvh, 900px);
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.canvas-attachment-dialog:not([open]) { display: none; }
.canvas-attachment-dialog-body {
  min-height: 0;
  overflow: auto;
  padding: 12px;
}
.canvas-attachment-dialog .canvas-lightbox-head { flex: none; }
.canvas-attachment-heading:focus { outline: none; }
.canvas-attachment-close {
  width: 32px;
  height: 32px;
  min-height: 32px;
  margin: 0;
  padding: 0;
  border-radius: 50%;
  box-shadow: none;
}
.canvas-attachment-close svg {
  width: 15px;
  height: 15px;
}

/* Scientific Figure Lightbox Dialog */
.canvas-lightbox-dialog {
  width: min(94vw, 1080px);
  max-width: 1080px;
  max-height: 92vh;
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.canvas-lightbox-dialog:not([open]) {
  display: none;
}

.canvas-lightbox-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--line);
}

.canvas-lightbox-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
}

.canvas-lightbox-stage {
  padding: 18px;
  background: #ffffff;
  overflow: auto;
  display: grid;
  place-items: center;
  max-height: calc(92vh - 72px);
}

.canvas-lightbox-img {
  display: block;
  max-width: 100%;
  max-height: calc(92vh - 108px);
  width: auto;
  height: auto;
  object-fit: contain;
}

@media (max-width: 980px) {
  .results-sheet-handle {
    display: flex;
    justify-content: center;
    padding: 8px 0 2px;
    flex: none;
  }

  .results-sheet-handle span {
    width: 38px;
    height: 4px;
    border-radius: 999px;
    background: color-mix(in srgb, var(--muted) 36%, transparent);
  }

  .result-close {
    width: 36px;
    height: 36px;
    min-height: 36px;
  }
}

.canvas-stage summary { cursor: pointer; }
.canvas-stage a.overview-row { text-decoration: none; }
.canvas-maximized .canvas-stage { width: min(100%, 1200px); margin-inline: auto; }
</style>
