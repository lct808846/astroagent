<script setup lang="ts">
import { ACCOUNT_SCOPE, optionalProject } from '../api/resourceScope'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import DomainBanner from '../components/DomainBanner.vue'
import { activeDomain } from '../domains'
import WorkspaceHeader from '../components/WorkspaceHeader.vue'
import WorkbenchStarters from '../components/WorkbenchStarters.vue'
import InteractionHints from '../components/InteractionHints.vue'
import ModelSelector from '../components/ModelSelector.vue'
import ModelChangeNotice from '../components/ModelChangeNotice.vue'
import ConversationErrorNotice from '../components/ConversationErrorNotice.vue'
import AttachmentButton from '../components/AttachmentButton.vue'
import AttachmentTray from '../components/AttachmentTray.vue'
import ConversationSidebar from '../components/ConversationSidebar.vue'
import ComposerProjectPicker from '../components/ComposerProjectPicker.vue'
import ComposerContextControls, { type TableSyncItem } from '../components/ComposerContextControls.vue'
import SaveToProjectDialog from '../components/SaveToProjectDialog.vue'
import type { ComputeResultPayload } from '../components/ChatNBodyCard.vue'
import type { PlotResultPayload } from '../components/ChatPlotCard.vue'
import type { TableResultPayload } from '../components/ChatTableAnalysisCard.vue'
import type { ProjectTab } from '../components/ProjectSections.vue'
import { defineAsyncComponent, onMounted, onBeforeUnmount, provide, ref, watch, computed, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useWorkbench } from '../stores/workbench'
import { useModels } from '../stores/models'
import { useAttachments } from '../stores/attachments'
import { useProjects } from '../stores/projects'
import { identityUser } from '../identity-state'
import MarkdownAnswer from '../components/MarkdownAnswer'
import UserMessage from '../components/UserMessage.vue'
const ResultPanel = defineAsyncComponent(() => import('../components/ResultPanel.vue'))
const CreateProjectDialog = defineAsyncComponent(() => import('../components/CreateProjectDialog.vue'))
const LiteratureReceiptCard = defineAsyncComponent(() => import('../components/LiteratureReceiptCard.vue'))
const MemoryReceiptCard = defineAsyncComponent(() => import('../components/MemoryReceiptCard.vue'))
const TurnTracePanel = defineAsyncComponent(() => import('../components/TurnTracePanel.vue'))
const ImageLibrary = defineAsyncComponent(() => import('./ImageLibrary.vue'))
const LiteratureWorkspace = defineAsyncComponent(() => import('./LiteratureWorkspace.vue'))
const CatalogWorkspace = defineAsyncComponent(() => import('./CatalogWorkspace.vue'))
const PapersWorkspace = defineAsyncComponent(() => import('./PapersWorkspace.vue'))
const ChatCatalogCard = defineAsyncComponent(() => import('../components/ChatCatalogCard.vue'))
const NBodyDemoPanel = defineAsyncComponent(() => import('../components/ChatNBodyCard.vue'))
const ProjectResources = defineAsyncComponent(() => import('./ProjectResources.vue'))
const ProjectOverview = defineAsyncComponent(() => import('./ProjectOverview.vue'))
const ProfileWorkspace = defineAsyncComponent(() => import('./ProfileWorkspace.vue'))
import LocalTitleStatus from '../components/LocalTitleStatus.vue'
import { safeLink, type TurnExtraOptions } from '../api'
import { computeApi, type ComputeStatus } from '../api/compute'
import { projectsApi } from '../api/projects'
import { hierarchicalTripleDemo, N_BODY_DEMO } from '../compute-presets'
import { tablesApi } from '../api/tables'
import { deleteConversationResultViews, readResultsPanelStates, saveResultsPanelStates } from '../conversation-panel-state'
import { useAppearance } from '../stores/appearance'
import { BRAND } from '../i18n/brand'
import { useI18n } from '../stores/locale'
import type { ChatAttachment, ChatToolMode, KnowledgeCitation, LiteratureSaveReceipt, MemorySaveReceipt, Project, ResourceRef, SkillResolution, Snapshot, Turn } from '../types'

type Submission = {
  message: string
  files: ChatAttachment[]
  toolMode: ChatToolMode
  projectId: string
  extra?: TurnExtraOptions
}

const store = useWorkbench(), route = useRoute(), router = useRouter()
const catalogRevision = ref(0)
const models = useModels()
const attachments = useAttachments()
const projectsStore = useProjects()
const appearance = useAppearance()
const { bi, intlLocale } = useI18n()
const innerWorkspaceKey = computed(() => {
  if (route.path === '/literature' || route.path.startsWith('/literature/')) return 'literature'
  if (route.path === '/catalogs' || route.path.startsWith('/catalogs/')) return `catalogs-${activeDomain.key}`
  if (route.path === '/images' || route.path.startsWith('/images/')) return 'images'
  if (route.path === '/papers' || route.path.startsWith('/papers/')) return 'papers'
  return 'workbench'
})
const innerTransitionName = computed(() => (appearance.reducedMotion ? '' : 'ws-swap'))
watch(innerWorkspaceKey, (next, prev) => {
  if (prev && next !== prev && typeof document !== 'undefined') {
    document.documentElement.dataset.routeEntry = 'switch'
  }
})
const unarchiving = ref(false)
const dragDepth = ref(0)
const composing = ref(false)
const tableWarning = ref('')
const workbenchToast = ref('')
const DRAFTS_STORAGE_PREFIX = 'astroagent.composer_drafts.v1:'
function draftsStorageKey() {
  return `${DRAFTS_STORAGE_PREFIX}${identityUser.value?.id || 'anon'}`
}
function loadStoredDrafts(): Map<string, string> {
  try {
    const raw = sessionStorage.getItem(draftsStorageKey())
    if (!raw) return new Map()
    const parsed = JSON.parse(raw) as Record<string, unknown>
    if (parsed && typeof parsed === 'object') {
      return new Map(Object.entries(parsed).filter((entry): entry is [string, string] => typeof entry[1] === 'string'))
    }
  } catch { /* Ignore storage unavailability. */ }
  return new Map()
}
function persistStoredDrafts(map: Map<string, string>) {
  try {
    const obj: Record<string, string> = {}
    for (const [k, v] of [...map.entries()].slice(-24)) {
      if (v) obj[k] = v
    }
    sessionStorage.setItem(draftsStorageKey(), JSON.stringify(obj))
  } catch { /* Ignore quota limits. */ }
}
const textDrafts = ref(loadStoredDrafts())
const chatScroll = ref<HTMLElement | null>(null)
const toolMode = ref<ChatToolMode>('auto')
const selectedDocIds = ref<string[]>([])
const selectedVersionIds = ref<string[]>([])
const resourceRefs = ref<ResourceRef[]>([])
const tableSyncItems = ref<TableSyncItem[]>([])
const lastSyncedFiles = new Map<string, { file: File; filename: string; conversationId: string; projectId: string }>()
const draftProjectId = ref('')
const switchingProject = ref(false)
const composerContext = ref<InstanceType<typeof ComposerContextControls> | null>(null)
const composerCreateProjectDialog = ref<{ open: () => Promise<void> } | null>(null)
const saveToProjectDialog = ref<InstanceType<typeof SaveToProjectDialog> | null>(null)
const resultsMounted = ref(false)
const inspectedSnapshot = ref<Snapshot | null>(null)
const inspectedSnapshotTurn = computed<Turn | null>(() => inspectedSnapshot.value ? {
  conversation_id: inspectedSnapshot.value.project_id,
  turn_id: inspectedSnapshot.value.id,
  client_request_id: inspectedSnapshot.value.id,
  revision: 1,
  message: inspectedSnapshot.value.name,
  received_at: inspectedSnapshot.value.created_at,
  execution_status: 'completed',
  trace_status: 'not_recorded',
  response: inspectedSnapshot.value.response,
} : null)
const overviewId = computed(() => typeof route.params.projectId === 'string' ? route.params.projectId : '')
const profileMode = computed(() => route.path === '/profile')
const computeStatus = ref<ComputeStatus | null>(null)
const showNBodyDemo = ref(false)
const nbodyDemoReview = ref<HTMLElement | null>(null)
const nbodyDemo = computed(() => hierarchicalTripleDemo(
  bi('层级三体演示：近双星与远伴星', 'Hierarchical triple demo: inner binary and outer companion'),
  bi('已载入固定的三颗恒星初始条件。请核对或编辑参数，只有点击「确认运行模拟」才会提交任务。', 'Fixed initial conditions for three stars are loaded. Review or edit them; the job is submitted only when you select Confirm & Run.'),
))
const composerPlaceholder = computed(() => {
  if (toolMode.value === 'plot') return bi(
    '描述想绘制的科研图形（可直接基于项目数据表、上文 Gaia/VizieR 数据、附带 FITS/CSV/TSV，或先查天体再出图）…',
    'Describe the figure to plot (using project tables, recent Gaia/VizieR data, FITS/CSV/TSV attachments, or a new target query)…',
  )
  if (toolMode.value === 'compute') return bi(
    '描述 N 体模拟需求，例如：太阳-地球-木星三体演化 12 年，模型将自动填写初始参数…',
    'Describe the N-body experiment, e.g., Sun-Earth-Jupiter 12-yr evolution; initial conditions will be prepared for review…',
  )
  return bi(
    '输入天文问题，或拖入 FITS、VOTable、CSV 数据表…',
    'Ask an astronomy question or drop a FITS, VOTable or CSV table…',
  )
})
const composerHint = computed(() => {
  if (toolMode.value === 'plot') return bi(
    '模型将自动编写绘图配置与脚本供你核对或修改，确认后在无网容器中隔离出图。',
    'Plot configuration and scripts will be drafted for review before isolated offline execution.',
  )
  if (toolMode.value === 'compute') return bi(
    '模型将根据需求自动计算并填写初始条件（AU / yr / M☉），核对或修改后再确认运行。',
    'Initial conditions (AU / yr / M☉) will be drafted for review and edits before running.',
  )
  return bi(
    '模型回答需对照原始数据核查；位置候选源不等于星团成员。',
    'Verify model responses against raw sources; positional candidates do not imply cluster membership.',
  )
})
const editingTurn = ref<number | null>(null), draftBeforeEdit = ref('')
const sending = ref(false)
const failedSubmission = ref<Submission | null>(null)
const input = ref<HTMLTextAreaElement | null>(null)
const compactLayout = ref(false), sidebarCollapsed = ref(false)
const historyToggle = ref<HTMLButtonElement | null>(null)
const resultsToggle = ref<HTMLButtonElement | null>(null)
const resultsPanelStates = readResultsPanelStates()
const restoringResults = ref(true)
const conversationId = computed(() => typeof route.params.id === 'string' ? route.params.id : '')
const currentProject = computed(() => conversationId.value ? projectsStore.projectFor(conversationId.value) : null)
const effectiveProject = computed(() => {
  if (currentProject.value) return currentProject.value
  if (!conversationId.value && draftProjectId.value) {
    return projectsStore.customProjects.find(item => item.id === draftProjectId.value) || null
  }
  return null
})
const activeSpaceProjectId = computed(() => effectiveProject.value?.id || '')
const resultFocusKind = ref<'turn' | 'compute' | 'plot' | 'tables' | 'files' | 'gaia' | 'vizier' | 'ads' | 'simbad'>('turn')
const resultFocusNonce = ref(0)
const resultFocusFileId = ref('')
const resultFocusBatchIndex = ref<number | null>(null)
const resultProjectId = ref('')
const resultProjectScoped = ref(false)
const resultComputeTaskId = ref('')
const resultPlotRunId = ref('')
const resultPlotTitle = ref('')
const resultPlotFiles = ref<string[]>([])
const resultTableDatasetId = ref('')
const resultTableRunId = ref('')
const SIDEBAR_WIDTHS_KEY = 'astroagent.workbench.sidebar_widths.v1'
const MIN_LEFT_SIDEBAR = 188
const MAX_LEFT_SIDEBAR = 440
const DEFAULT_LEFT_SIDEBAR = 248
const MIN_RIGHT_SIDEBAR = 280
const MAX_RIGHT_SIDEBAR = 920
const MIN_CENTER_CHAT = 360

function readSavedSidebarWidths(): { left: number | null; right: number | null } {
  try {
    const raw = localStorage.getItem(SIDEBAR_WIDTHS_KEY)
    if (!raw) return { left: null, right: null }
    const parsed = JSON.parse(raw) as { left?: unknown; right?: unknown }
    const left = typeof parsed.left === 'number' && Number.isFinite(parsed.left) ? Math.round(parsed.left) : null
    const right = typeof parsed.right === 'number' && Number.isFinite(parsed.right) ? Math.round(parsed.right) : null
    return { left, right }
  } catch {
    return { left: null, right: null }
  }
}

const savedWidths = readSavedSidebarWidths()
const leftSidebarWidth = ref<number | null>(savedWidths.left)
const rightSidebarWidth = ref<number | null>(savedWidths.right)
const viewportWidth = ref(typeof window === 'undefined' ? 1440 : window.innerWidth)
const resizingSide = ref<'left' | 'right' | null>(null)
let activeResizeCleanup: (() => void) | null = null

function persistSidebarWidths() {
  try {
    localStorage.setItem(
      SIDEBAR_WIDTHS_KEY,
      JSON.stringify({ left: leftSidebarWidth.value, right: rightSidebarWidth.value }),
    )
  } catch {
    // Ignore storage unavailability.
  }
}

function clampLeftSidebarWidth(raw: number): number {
  const vw = viewportWidth.value
  const rightOpenDocked = !profileMode.value && store.panel === 'results' && vw >= 1440
  const rightReserved = rightOpenDocked ? (rightSidebarWidth.value ?? Math.min(520, Math.max(400, Math.round(vw * 0.34)))) + 10 : 0
  const maxAllowed = Math.max(MIN_LEFT_SIDEBAR, Math.min(MAX_LEFT_SIDEBAR, vw - rightReserved - MIN_CENTER_CHAT - 30))
  return Math.round(Math.min(maxAllowed, Math.max(MIN_LEFT_SIDEBAR, raw)))
}

function clampRightSidebarWidth(raw: number): number {
  const vw = viewportWidth.value
  const leftVisible = !sidebarCollapsed.value && vw >= 981
  const leftReserved = leftVisible ? (leftSidebarWidth.value ?? DEFAULT_LEFT_SIDEBAR) + 10 : 0
  const maxAllowed = vw >= 1440
    ? Math.max(MIN_RIGHT_SIDEBAR, Math.min(MAX_RIGHT_SIDEBAR, vw - leftReserved - MIN_CENTER_CHAT - 30))
    : Math.max(MIN_RIGHT_SIDEBAR, Math.min(MAX_RIGHT_SIDEBAR, vw - leftReserved - 32))
  return Math.round(Math.min(maxAllowed, Math.max(MIN_RIGHT_SIDEBAR, raw)))
}

const workbenchResizeStyle = computed<Record<string, string>>(() => {
  if (compactLayout.value) return {}
  const style: Record<string, string> = {}
  if (leftSidebarWidth.value !== null) {
    style['--sidebar-width'] = `${clampLeftSidebarWidth(leftSidebarWidth.value)}px`
  }
  if (rightSidebarWidth.value !== null) {
    style['--inspector-width'] = `${clampRightSidebarWidth(rightSidebarWidth.value)}px`
  }
  return style
})

function startResize(side: 'left' | 'right', event: PointerEvent) {
  if (event.button !== 0 || compactLayout.value) return
  event.preventDefault()
  activeResizeCleanup?.()
  viewportWidth.value = window.innerWidth
  const target = event.currentTarget as HTMLElement | null
  const panelEl = document.getElementById(side === 'left' ? 'conversation-history' : 'workbench-results')
  const startWidth = panelEl
    ? Math.round(panelEl.getBoundingClientRect().width)
    : (side === 'left' ? (leftSidebarWidth.value ?? DEFAULT_LEFT_SIDEBAR) : (rightSidebarWidth.value ?? 420))
  const startX = event.clientX
  resizingSide.value = side
  document.body.classList.add('workbench-is-resizing')
  try {
    target?.setPointerCapture(event.pointerId)
  } catch {
    // Pointer capture may not be supported on synthetic events.
  }

  const onMove = (moveEvent: PointerEvent) => {
    const delta = moveEvent.clientX - startX
    if (side === 'left') {
      leftSidebarWidth.value = clampLeftSidebarWidth(startWidth + delta)
    } else {
      rightSidebarWidth.value = clampRightSidebarWidth(startWidth - delta)
    }
  }

  const finish = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', finish)
    window.removeEventListener('pointercancel', finish)
    document.body.classList.remove('workbench-is-resizing')
    resizingSide.value = null
    activeResizeCleanup = null
    persistSidebarWidths()
  }

  activeResizeCleanup = finish
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', finish)
  window.addEventListener('pointercancel', finish)
}

function stepResize(side: 'left' | 'right', delta: number) {
  if (compactLayout.value) return
  viewportWidth.value = window.innerWidth
  const panelEl = document.getElementById(side === 'left' ? 'conversation-history' : 'workbench-results')
  const current = panelEl
    ? Math.round(panelEl.getBoundingClientRect().width)
    : (side === 'left' ? (leftSidebarWidth.value ?? DEFAULT_LEFT_SIDEBAR) : (rightSidebarWidth.value ?? 420))
  if (side === 'left') {
    leftSidebarWidth.value = clampLeftSidebarWidth(current + delta)
  } else {
    rightSidebarWidth.value = clampRightSidebarWidth(current + delta)
  }
  persistSidebarWidths()
}

function resetResize(side: 'left' | 'right') {
  if (side === 'left') leftSidebarWidth.value = null
  else rightSidebarWidth.value = null
  persistSidebarWidths()
}

function syncViewportWidth() {
  viewportWidth.value = window.innerWidth
}
const resourceScope = computed(() => conversationId.value
  ? projectsStore.memberships[conversationId.value] || ACCOUNT_SCOPE
  : activeSpaceProjectId.value || ACCOUNT_SCOPE)
const effectiveResultProjectId = computed(() => inspectedSnapshot.value?.project_id || resultProjectId.value || resourceScope.value)
const currentProjectSources = computed(() => effectiveProject.value ? projectsStore.sourceCounts[effectiveProject.value.id] : undefined)
const currentProjectHasInstructions = computed(() => !!(effectiveProject.value?.instructions || effectiveProject.value?.description || '').trim())
const currentProjectTooltip = computed(() => {
  const name = effectiveProject.value?.name
  if (!name) return ''
  return bi(`打开「${name}」项目概览`, `Open project overview for ${name}`)
})
function openProjectManager(projectId: string, tab: ProjectTab = 'overview', snapshotId?: string) {
  if (!projectId) return
  void router.push({
    path: `/projects/${projectId}`,
    query: {
      manage: tab === 'overview' ? undefined : tab,
      snapshot: snapshotId,
    },
  })
}
async function selectSidebarProject(projectId: string) {
  draftProjectId.value = projectId
  projectsStore.setActiveProject(projectId)
  if (compactLayout.value && store.panel === 'history') store.panel = 'chat'
  if (route.path !== '/workbench') {
    await router.push('/workbench')
  }
  await nextTick()
  resizeComposer()
  if (!compactLayout.value) input.value?.focus()
}
async function handleInspectSnapshot(item: Snapshot) {
  inspectedSnapshot.value = item
  store.panel = 'results'
  await nextTick()
  document.getElementById('workbench-results')?.querySelector<HTMLButtonElement>('.result-close')?.focus({ preventScroll: true })
}
function onProjectDeleted(deletedId: string) {
  if (overviewId.value === deletedId) void router.replace('/workbench')
  if (draftProjectId.value === deletedId) draftProjectId.value = ''
  if (inspectedSnapshot.value?.project_id === deletedId) inspectedSnapshot.value = null
  void projectsStore.load(true).catch(() => undefined)
}
watch(() => effectiveProject.value?.id, projectId => {
  if (effectiveProject.value?.id) {
    projectsStore.setActiveProject(effectiveProject.value.id)
  }
  if (projectId && projectsStore.sourceCounts[projectId] === undefined) {
    void projectsStore.refreshSourceCount(projectId).catch(() => undefined)
  }
}, { immediate: true })
async function selectComposerProject(nextProjectId: string) {
  if (switchingProject.value) return
  if (nextProjectId === activeSpaceProjectId.value) return
  switchingProject.value = true
  try {
    await selectSidebarProject(nextProjectId)
  } catch (reason) {
    store.report(reason)
  } finally {
    switchingProject.value = false
  }
}
async function onComposerProjectCreated(payload: { project: Project; uploadedCount: number; startChat: boolean }) {
  if (!payload.startChat) {
    await router.push(`/projects/${payload.project.id}`)
    return
  }
  await selectComposerProject(payload.project.id)
}
const currentArchived = computed(() => !!conversationId.value && store.archived.some(item => item.id === conversationId.value))
async function restoreCurrentConversation() {
  if (!conversationId.value || unarchiving.value) return
  unarchiving.value = true
  try { await store.unarchiveConversation(conversationId.value) }
  catch (reason) { store.report(reason) }
  finally { unarchiving.value = false }
}
const conversationReady = computed(() => !conversationId.value || store.current?.id === conversationId.value)
const modelScope = computed(() => conversationId.value || (draftProjectId.value ? `draft:${draftProjectId.value}` : 'draft'))
const draft = computed({
  get: () => textDrafts.value.get(modelScope.value) ?? '',
  set: (text: string) => {
    if (text) textDrafts.value.set(modelScope.value, text)
    else textDrafts.value.delete(modelScope.value)
    persistStoredDrafts(textDrafts.value)
  },
})
watch(modelScope, () => {
  failedSubmission.value = null
  tableWarning.value = ''
  tableSyncItems.value = []
})
watch(() => activeSpaceProjectId.value, (next, prev) => {
  if (prev && next !== prev) {
    selectedDocIds.value = []
    selectedVersionIds.value = []
    resourceRefs.value = []
  }
})
watch(() => store.panel, panel => {
  if (panel === 'results') resultsMounted.value = true
}, { immediate: true })
const currentModel = computed(() => models.modelFor(modelScope.value, conversationReady.value ? store.turns.at(-1)?.model : undefined))
// Only a completed reply establishes a model change in the timeline.
const conversationTimeline = computed(() => {
  let previous: string | undefined
  return store.turns.map(turn => {
    const replied = turn.execution_status === 'completed' && !!turn.response
    const modelChange = replied && previous && turn.model && previous !== turn.model ? { from: previous, to: turn.model } : null
    if (replied) previous = turn.model || undefined
    return { turn, modelChange }
  })
})
const pendingModelChange = computed(() => {
  const pending = store.pendingTurn
  if (!store.pending || !pending || pending.conversationId !== store.current?.id || !pending.model) return null
  let previous: string | undefined
  for (const turn of store.turns) {
    if (turn.execution_status === 'completed' && turn.response && turn.model) {
      previous = turn.model
    }
  }
  if (!previous || previous === pending.model) return null
  return { from: previous, to: pending.model }
})
function selectModel(id: string) {
  if (id === currentModel.value) return
  models.select(modelScope.value, id)
}
const attachedFiles = computed(() => attachments.ready(modelScope.value))
const attachmentDisabled = computed(() => sending.value || store.running || store.creating || store.loading || !!store.disconnectedRequest)
const submissionReady = computed(() => conversationReady.value && !attachmentDisabled.value
  && !attachments.blocked(modelScope.value) && !!currentModel.value && models.configured && !models.loading)
const canSend = computed(() => submissionReady.value && (!!draft.value.trim() || !!attachedFiles.value.length))
const retryAvailable = computed(() => !!failedSubmission.value && !!store.error && !store.disconnectedRequest)
const failedTurnId = computed(() => {
  if (!store.error || !store.errorTurnId || !conversationReady.value) return ''
  return store.turns.find(turn => turn.turn_id === store.errorTurnId
    && turn.error?.code === store.errorCode && turn.error.message === store.error)?.turn_id || ''
})
function dragFiles(event: DragEvent) { return Array.from(event.dataTransfer?.types || []).includes('Files') }
function dragEnter(event: DragEvent) { if (dragFiles(event)) { event.preventDefault(); if (!attachmentDisabled.value) dragDepth.value++ } }
function dragOver(event: DragEvent) { if (dragFiles(event)) { event.preventDefault(); if (event.dataTransfer) event.dataTransfer.dropEffect = attachmentDisabled.value ? 'none' : 'copy' } }
function dropFiles(event: DragEvent) {
  if (!dragFiles(event)) return
  event.preventDefault(); dragDepth.value = 0
  if (!attachmentDisabled.value) void attachments.add(modelScope.value, Array.from(event.dataTransfer?.files || []))
}
function onComposerPaste(event: ClipboardEvent) {
  if (attachmentDisabled.value) return
  const items = Array.from(event.clipboardData?.items || [])
  const pastedImages: File[] = []
  for (const item of items) {
    if (item.kind === 'file' && item.type.startsWith('image/')) {
      const file = item.getAsFile()
      if (file) pastedImages.push(file)
    }
  }
  if (pastedImages.length) {
    event.preventDefault()
    void attachments.add(modelScope.value, pastedImages)
  }
}
const conversationTitle = computed(() => route.name === 'project-resources' ? bi('项目资源', 'Project resources') : overviewId.value ? bi('项目概览', 'Project overview') : conversationId.value
  ? (store.current?.id === conversationId.value ? store.current.title : store.conversations.find(item => item.id === conversationId.value)?.title) || bi('会话', 'Chat')
  : bi('新会话', 'New Chat'))
const showWelcome = computed(() => conversationReady.value && !store.loading && !store.turns.length && !store.pending
  && (!conversationId.value || !!store.current) && !store.error)
const completedResults = computed(() => store.turns.filter(turn =>
  turn.response && turn.execution_status === 'completed'
  && (turn.response.results?.length || turn.response.literature_results?.length || turn.response.gaia_results?.length || turn.response.vizier_results?.length),
))
let knownResults = new Set<string>()
let restoreFrame = 0, restoreRevision = 0
const historyVisible = computed(() => compactLayout.value ? store.panel === 'history' : !sidebarCollapsed.value)
const mobileOverlayOpen = computed(() => compactLayout.value && (store.panel === 'history' || (!profileMode.value && store.panel === 'results')))
let layoutQuery: MediaQueryList | undefined
function updateLayout() { compactLayout.value = layoutQuery?.matches || false }
function toggleHistory() {
  if (compactLayout.value) {
    const opening = store.panel !== 'history'
    store.panel = opening ? 'history' : 'chat'
    if (opening) {
      void nextTick(() => {
        const drawer = document.getElementById('conversation-history')
        drawer?.querySelector<HTMLElement>('.mobile-drawer-close, .new-conversation, button, a[href]')?.focus({ preventScroll: true })
      })
    } else {
      void nextTick(() => { historyToggle.value?.focus({ preventScroll: true }) })
    }
  } else {
    sidebarCollapsed.value = !sidebarCollapsed.value
  }
}
function closeMobileHistory() {
  if (compactLayout.value && store.panel === 'history') {
    store.panel = 'chat'
    void nextTick(() => { historyToggle.value?.focus({ preventScroll: true }) })
  }
}
function dismissMobileOverlay() {
  if (store.panel === 'results') void closeResults()
  else if (store.panel === 'history') closeMobileHistory()
}
function onWorkbenchKeydown(event: KeyboardEvent) {
  if (event.key !== 'Escape' || !mobileOverlayOpen.value) return
  if (document.querySelector('dialog[open]')) return
  event.preventDefault()
  dismissMobileOverlay()
}
function rememberResults(open: boolean) {
  const id = route.params.id
  if (typeof id !== 'string') return
  resultsPanelStates.delete(id)
  resultsPanelStates.set(id, open)
  saveResultsPanelStates(resultsPanelStates)
}
async function openResults(
  turnId?: string,
  focusKind: 'turn' | 'gaia' | 'vizier' | 'ads' | 'simbad' | 'files' = 'turn',
  batchIndex?: number,
  fileId = '',
) {
  const id = route.params.id
  inspectedSnapshot.value = null
  resultProjectId.value = ''
  resultProjectScoped.value = false
  resultFocusFileId.value = fileId
  resultFocusKind.value = focusKind
  resultFocusBatchIndex.value = typeof batchIndex === 'number' && batchIndex >= 0 ? batchIndex : null
  resultFocusNonce.value++
  if (turnId) store.selectedTurnId = turnId
  rememberResults(true)
  store.panel = 'results'
  await nextTick()
  if (route.params.id === id && store.panel === 'results') document.getElementById('workbench-results')?.querySelector<HTMLButtonElement>('.result-close')?.focus({ preventScroll: true })
}
function handleOpenToolResult(payload: ComputeResultPayload | PlotResultPayload | TableResultPayload) {
  inspectedSnapshot.value = null
  resultProjectId.value = payload.projectId
  resultProjectScoped.value = false
  if (payload.kind === 'compute') {
    resultFocusKind.value = 'compute'
    resultComputeTaskId.value = payload.taskId
  } else if (payload.kind === 'tables') {
    resultFocusKind.value = 'tables'
    resultTableDatasetId.value = payload.datasetId || ''
    resultTableRunId.value = payload.runId || ''
  } else {
    resultFocusKind.value = 'plot'
    resultPlotRunId.value = payload.runId
    resultPlotTitle.value = payload.title
    resultPlotFiles.value = payload.files
  }
  resultFocusNonce.value++
  rememberResults(true)
  store.panel = 'results'
  void nextTick(() => {
    if (store.panel === 'results') document.getElementById('workbench-results')?.querySelector<HTMLButtonElement>('.result-close')?.focus({ preventScroll: true })
  })
}
async function closeResults() {
  const id = route.params.id
  inspectedSnapshot.value = null
  rememberResults(false); store.panel = 'chat'
  await nextTick()
  if (route.params.id !== id || store.panel !== 'chat') return
  if (overviewId.value) {
    document.querySelector<HTMLButtonElement>('.project-view [aria-controls="workbench-results"]')?.focus({ preventScroll: true })
  } else {
    resultsToggle.value?.focus({ preventScroll: true })
  }
}
async function reopenResults() {
  const id = route.params.id
  inspectedSnapshot.value = null
  rememberResults(true)
  store.panel = 'results'
  await nextTick()
  if (route.params.id === id && store.panel === 'results') {
    document.getElementById('workbench-results')?.querySelector<HTMLButtonElement>('.result-close')?.focus({ preventScroll: true })
  }
}
function toggleResults() { if (store.panel === 'results') void closeResults(); else void reopenResults() }
function turnReceipts(turn: Turn): LiteratureSaveReceipt[] {
  const merged: LiteratureSaveReceipt[] = []
  const seen = new Set<string>()
  for (const item of [...(turn.literature_receipts || []), ...(turn.response?.literature_receipts || [])]) {
    if (!seen.has(item.receipt_id)) {
      seen.add(item.receipt_id)
      merged.push(item)
    }
  }
  return merged
}
function turnMemoryReceipts(turn: Turn): MemorySaveReceipt[] {
  const merged: MemorySaveReceipt[] = []
  const seen = new Set<string>()
  for (const item of [...(turn.memory_receipts || []), ...(turn.response?.memory_receipts || [])]) {
    if (item.action !== 'conflict_candidate' && !seen.has(item.receipt_id)) {
      seen.add(item.receipt_id)
      merged.push(item)
    }
  }
  return merged
}
function turnSkillResolution(turn: Turn): SkillResolution | null {
  return turn.skill_resolution || turn.response?.skill_resolution || null
}
const needsInitialBottomScroll = ref(false)
function scrollChatToBottom() {
  const el = chatScroll.value
  if (!el) return
  const prev = el.style.scrollBehavior
  el.style.scrollBehavior = 'auto'
  el.scrollTop = el.scrollHeight
  el.style.scrollBehavior = prev
}
interface TurnSourceItem {
  url: string
  safeUrl: string | null
  provider: string
  badge: string
  label: string
  title: string
  code: string
}
const expandedSourceTurns = ref<Record<string, boolean>>({})
function toggleTurnSources(turnId: string) {
  expandedSourceTurns.value = {
    ...expandedSourceTurns.value,
    [turnId]: !expandedSourceTurns.value[turnId],
  }
}
function firstAuthorSurname(authors?: string[] | null): string {
  const first = authors?.[0]?.trim() || ''
  if (!first) return ''
  if (first.includes(',')) return first.split(',', 1)[0]!.trim()
  const parts = first.split(/\s+/)
  return parts[parts.length - 1] || first
}
function turnSourceItems(turn: Turn): TurnSourceItem[] {
  const res = turn.response
  if (!res?.sources?.length) return []
  const adsMap = new Map<string, { index: number; bibcode: string; title: string; author: string; year: number | null }>()
  let paperOrder = 0
  for (const batch of res.literature_results || []) {
    for (const paper of batch.papers || []) {
      paperOrder += 1
      if (paper.source?.url && !adsMap.has(paper.source.url)) {
        adsMap.set(paper.source.url, {
          index: paperOrder,
          bibcode: paper.bibcode || '',
          title: paper.title || paper.bibcode || bi('ADS 文献', 'ADS Paper'),
          author: firstAuthorSurname(paper.authors),
          year: paper.year ?? null,
        })
      }
    }
  }
  const simbadMap = new Map<string, string>()
  for (const item of res.results || []) {
    if (item.source?.url && !simbadMap.has(item.source.url)) {
      simbadMap.set(item.source.url, item.object_name)
    }
  }
  return res.sources.map(source => {
    const safeUrl = safeLink(source.url)
    const ads = adsMap.get(source.url)
    if (ads) {
      const citation = [ads.author, ads.year].filter(Boolean).join(' ')
      return {
        url: source.url,
        safeUrl,
        provider: 'ADS',
        badge: `#${ads.index}`,
        label: citation ? `${citation}` : (ads.bibcode || bi('ADS 文献', 'ADS Paper')),
        title: ads.title,
        code: ads.bibcode,
      }
    }
    const simbadObj = simbadMap.get(source.url)
    if (simbadObj) {
      return {
        url: source.url,
        safeUrl,
        provider: 'SIMBAD',
        badge: 'SIMBAD',
        label: simbadObj,
        title: bi(`SIMBAD 天体记录：${simbadObj}`, `SIMBAD record: ${simbadObj}`),
        code: '',
      }
    }
    return {
      url: source.url,
      safeUrl,
      provider: source.name,
      badge: source.name,
      label: source.name,
      title: source.url,
      code: '',
    }
  })
}
function turnSourceSummary(items: TurnSourceItem[]): string {
  if (!items.length) return ''
  const providers = Array.from(new Set(items.map(item => item.provider)))
  if (providers.length === 1 && providers[0] === 'ADS') return bi(`原始来源 · ${items.length} 篇 ADS`, `Sources · ${items.length} ADS`)
  if (providers.length === 1) return bi(`原始来源 · ${items.length} 条 ${providers[0]}`, `Sources · ${items.length} ${providers[0]}`)
  return bi(`原始来源 · ${items.length} 条`, `Sources · ${items.length}`)
}
function handleTraceJump(turnId: string, target: { type: string; batchIndex?: number; receiptId?: string; projectId?: string; catalogId?: string; catalogVersion?: string; paperId?: string }) {
  if (target.type === 'paper' && target.paperId) {
    void router.push(`/papers/${encodeURIComponent(target.paperId)}`)
    return
  }
  if (target.type === 'catalog' && target.catalogId) {
    void router.push({ path: `/catalogs/${encodeURIComponent(target.catalogId)}`, query: { version: target.catalogVersion } })
    return
  }
  if (target.type === 'literature') {
    void router.push('/literature')
    return
  }
  if (target.type === 'tables') {
    resultProjectId.value = target.projectId || resourceScope.value
    resultProjectScoped.value = true
    resultFocusKind.value = 'tables'
    resultFocusNonce.value++
    rememberResults(true)
    store.panel = 'results'
    return
  }
  if (target.type === 'compute') {
    if (turnId) store.selectedTurnId = turnId
    resultFocusKind.value = 'compute'
    resultFocusBatchIndex.value = null
    resultFocusNonce.value++
    rememberResults(true)
    store.panel = 'results'
    return
  }
  if (target.type === 'plot') {
    if (turnId) store.selectedTurnId = turnId
    resultFocusKind.value = 'plot'
    resultFocusBatchIndex.value = null
    resultFocusNonce.value++
    rememberResults(true)
    store.panel = 'results'
    return
  }
  if (target.type === 'gaia' || target.type === 'vizier' || target.type === 'ads' || target.type === 'simbad') {
    void openResults(turnId, target.type, target.batchIndex)
    return
  }
  void openResults(turnId)
}
function resizeComposer() {
  const field = input.value
  if (!field) return
  field.style.height = 'auto'
  field.style.height = `${Math.min(144, Math.max(50, field.scrollHeight))}px`
}
watch(draft, async () => { await nextTick(); resizeComposer() })
watch(() => store.panel, async (panel, previous) => {
  // The history drawer overlays the chat; opening it does not resize the composer.
  if (compactLayout.value && (panel === 'history' || previous === 'history')
    && panel !== 'results' && previous !== 'results') return
  await nextTick()
  resizeComposer()
})
watch(() => store.pending, async active => {
  if (!active) return
  await nextTick()
  scrollChatToBottom()
})
watch(
  [() => store.current?.id, () => store.turns.length, chatScroll, () => store.panel],
  () => {
    if (!needsInitialBottomScroll.value) return
    const id = conversationId.value
    if (!id || !chatScroll.value || store.current?.id !== id || !store.turns.length) return
    scrollChatToBottom()
    needsInitialBottomScroll.value = false
  },
  { flush: 'post' },
)
// Desktop reveal leaves typing focus alone; a compact panel needs an accessible return action.
function revealResultsAutomatically() {
  const id = route.params.id
  rememberResults(true)
  store.panel = 'results'
  if (compactLayout.value) void nextTick(() => {
    if (route.params.id === id && store.panel === 'results' && !document.querySelector('dialog[open]')) document.getElementById('workbench-results')?.querySelector<HTMLButtonElement>('.result-close')?.focus({ preventScroll: true })
  })
}
function revealNewResults() {
  if (restoringResults.value || !store.current || store.current.id !== route.params.id) return
  const fresh = completedResults.value.some(turn => !knownResults.has(turn.turn_id))
  for (const turn of completedResults.value) knownResults.add(turn.turn_id)
  if (fresh && !compactLayout.value) revealResultsAutomatically()
}
watch(completedResults, revealNewResults)
let appliedResultPath = ''
watch([() => route.fullPath, () => store.turns, restoringResults], async () => {
  if (appliedResultPath === route.fullPath) return
  appliedResultPath = ''
  const { turn, section, batch, file } = route.query
  if (restoringResults.value || typeof turn !== 'string' || store.current?.id !== route.params.id) return
  if (!store.turns.some(item => item.turn_id === turn)) return
  const kind = section === 'simbad' || section === 'gaia' || section === 'vizier' || section === 'ads' || section === 'files' ? section : 'turn'
  const sourcePath = route.fullPath
  appliedResultPath = sourcePath
  await openResults(turn, kind, typeof batch === 'string' ? Number(batch) : undefined, typeof file === 'string' ? file : '')
  if (route.fullPath !== sourcePath || !section) return
  const query = { ...route.query }
  delete query.turn
  delete query.section
  delete query.batch
  delete query.file
  await router.replace({ path: route.path, query })
})
const newest = computed(() => store.turns.at(-1)?.turn_id)
const showStarters = computed(() => showWelcome.value && !showNBodyDemo.value && !sending.value
  && !currentArchived.value && !store.disconnectedRequest)
let insertedExample: { before: string; after: string } | null = null
watch(modelScope, () => { insertedExample = null })

// Keep the same composer mounted so file attachments and focus survive the move.
watch(showStarters, async (visible, previous) => {
  if (visible || !previous || !sending.value) return
  const form = input.value?.form
  if (!form || document.documentElement.dataset.motion === 'reduced'
    || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const top = form.getBoundingClientRect().top
  await nextTick()
  if (!form.isConnected || !form.animate) return
  const offset = top - form.getBoundingClientRect().top
  if (offset < 0) form.animate(
    [{ transform: `translateY(${offset}px)` }, { transform: 'translateY(0)' }],
    { duration: 280, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' },
  )
})

let preparingConversation = false
async function create() {
  // Share the guard across the sidebar and brand, including router navigation.
  if (preparingConversation || sending.value) return
  if (compactLayout.value && store.panel === 'history') store.panel = 'chat'
  preparingConversation = true
  try {
    const origin = route.fullPath
    draftProjectId.value = ''
    projectsStore.setActiveProject('')
    const id = await store.create(false)
    if (id !== undefined && route.fullPath === origin && route.fullPath !== '/workbench') {
      await router.push('/workbench')
    }
  } finally {
    preparingConversation = false
  }
}
provide('astroagent.create-conversation', create)
async function afterRemoval(ids: string[]) {
  for (const id of ids) { attachments.clear(id); textDrafts.value.delete(id) }
  models.forget(ids)
  for (const id of ids) resultsPanelStates.delete(id)
  saveResultsPanelStates(resultsPanelStates)
  deleteConversationResultViews(ids)
  if (typeof route.params.id === 'string' && ids.includes(route.params.id)) await router.push('/workbench')
}
function send() {
  if (!canSend.value || preparingConversation) return
  const defaultAttachmentPrompt =
    attachedFiles.value.length > 0 && attachedFiles.value.every(item => item.media_type.startsWith('image/'))
      ? '请查看并分析这张图片。'
      : '请阅读附件并概括要点。'
  const extra: TurnExtraOptions = {}
  if (activeSpaceProjectId.value) {
    // Unpinned project conversations use automatic retrieval.
    extra.knowledge_scope = selectedDocIds.value.length ? 'selected' : 'auto'
    if (selectedDocIds.value.length) {
      extra.knowledge_document_ids = [...selectedDocIds.value]
      if (selectedVersionIds.value.length) extra.knowledge_version_ids = [...selectedVersionIds.value]
    }
  }
  if (resourceRefs.value.length) {
    extra.resource_refs = resourceRefs.value.map(item => ({ ...item }))
  }
  return submit({
    message: draft.value.trim() || defaultAttachmentPrompt,
    files: attachedFiles.value,
    toolMode: toolMode.value,
    projectId: activeSpaceProjectId.value,
    extra: Object.keys(extra).length ? extra : undefined,
  }, true)
}
function retry() {
  const submission = failedSubmission.value
  if (!submission || !retryAvailable.value || !submissionReady.value || preparingConversation) return
  return submit(submission, false)
}
function clearSubmittedDraft(scope: string) {
  draft.value = ''
  attachments.clear(scope)
  toolMode.value = 'auto'
  editingTurn.value = null
  draftBeforeEdit.value = ''
}
const syncedTableAttachments = new Set<string>()
const TABLE_ATTACHMENT_RE = /\.(fits|fit|vot|xml|ecsv|csv|tsv)$/i
// The analysis-table API has a separate limit from chat attachments.
const TABLE_IMPORT_BYTES = 10 * 1024 ** 2

async function syncChatTableAttachments(conversationIdValue: string, files: ChatAttachment[]) {
  const tableFiles = files.filter(f => TABLE_ATTACHMENT_RE.test(f.filename))
  if (!tableFiles.length) return
  const failed: string[] = []
  const warn = (names: string[]) => {
    if (conversationId.value !== conversationIdValue) return
    tableWarning.value = bi(
      `附件已解析，以下文件未保存为分析表：${names.join('、')}`,
      `Attachments parsed. These files were not saved as tables: ${names.join(', ')}`,
    )
  }
  const pid = projectsStore.memberships[conversationIdValue] || ACCOUNT_SCOPE
  for (const att of tableFiles) {
    const dedupeKey = `${conversationIdValue}:${pid}:${att.sha256}`
    if (syncedTableAttachments.has(dedupeKey)) continue
    if (att.size > TABLE_IMPORT_BYTES) {
      failed.push(`${att.filename}（${bi('超出分析表 10 MiB 限制', 'exceeds the 10 MiB table limit')}）`)
      continue
    }
    const raw = attachments.rawFile(att.sha256)
    let fileToUpload: File | null = raw ?? null
    if (!fileToUpload && !att.truncated && /\.(csv|tsv)$/i.test(att.filename)) {
      fileToUpload = new File([att.text], att.filename, { type: att.media_type })
    }
    const upsertSyncItem = (next: TableSyncItem) => {
      const idx = tableSyncItems.value.findIndex(item => item.sha256 === next.sha256)
      if (idx >= 0) tableSyncItems.value = tableSyncItems.value.map((item, i) => (i === idx ? next : item))
      else tableSyncItems.value = [...tableSyncItems.value, next]
    }
    if (!fileToUpload) {
      failed.push(att.filename)
      upsertSyncItem({
        sha256: att.sha256,
        filename: att.filename,
        status: 'failed',
        error: bi('源文件已不在当前页面缓存，请重新上传', 'Original file unavailable; re-upload to convert'),
      })
      continue
    }
    lastSyncedFiles.set(att.sha256, { file: fileToUpload, filename: att.filename, conversationId: conversationIdValue, projectId: pid })
    upsertSyncItem({ sha256: att.sha256, filename: att.filename, status: 'uploading' })
    try {
      const ds = await tablesApi.upload(pid, fileToUpload, {
        name: att.filename.replace(/\.[^.]+$/, ''),
        conversationId: conversationIdValue,
        clientRequestId: `att-table:${conversationIdValue}:${att.sha256}`,
      })
      syncedTableAttachments.add(dedupeKey)
      upsertSyncItem({
        sha256: att.sha256,
        filename: att.filename,
        status: ds.lifecycle === 'saved' ? 'saved' : 'converted',
        datasetId: ds.id,
      })
    } catch (err) {
      failed.push(att.filename)
      upsertSyncItem({
        sha256: att.sha256,
        filename: att.filename,
        status: 'failed',
        error: err instanceof Error ? err.message : bi('转表失败', 'Conversion failed'),
      })
    }
  }
  if (failed.length) warn(failed)
}

async function retryTableSync(sha256: string) {
  const cached = lastSyncedFiles.get(sha256)
  if (!cached) return
  tableSyncItems.value = tableSyncItems.value.map(item => (item.sha256 === sha256 ? { ...item, status: 'uploading', error: undefined } : item))
  try {
    const ds = await tablesApi.upload(cached.projectId, cached.file, {
      name: cached.filename.replace(/\.[^.]+$/, ''),
      conversationId: cached.conversationId,
      clientRequestId: `att-table:${cached.conversationId}:${sha256}`,
    })
    syncedTableAttachments.add(`${cached.conversationId}:${cached.projectId}:${sha256}`)
    tableSyncItems.value = tableSyncItems.value.map(item => (item.sha256 === sha256 ? { ...item, status: ds.lifecycle === 'saved' ? 'saved' : 'converted', datasetId: ds.id } : item))
    tableWarning.value = ''
    workbenchToast.value = bi(`已转为分析表：${ds.name}`, `Converted to table: ${ds.name}`)
  } catch (err) {
    tableSyncItems.value = tableSyncItems.value.map(item => (item.sha256 === sha256 ? { ...item, status: 'failed', error: err instanceof Error ? err.message : bi('转表失败', 'Conversion failed') } : item))
  }
}

function saveSyncedTableToProject(item: TableSyncItem) {
  if (!item.datasetId) return
  const sourceScope = resourceScope.value
  void saveToProjectDialog.value?.open({
    title: bi('将附件数据表保存到项目', 'Save Attachment Table to Project'),
    defaultName: item.filename.replace(/\.[^.]+$/, ''),
    defaultProjectId: activeSpaceProjectId.value,
    onSave: async (targetProjectId, name) => {
      const saved = await tablesApi.retain(sourceScope, item.datasetId!, {
        target_project_id: targetProjectId,
        name: name || undefined,
      })
      tableSyncItems.value = tableSyncItems.value.map(entry => (entry.sha256 === item.sha256 ? { ...entry, status: 'saved', datasetId: saved.id } : entry))
      workbenchToast.value = bi(`已保存到项目：${saved.name}`, `Saved to project: ${saved.name}`)
    },
  })
}

async function handleLoadOlderTurns() {
  const el = chatScroll.value
  const prevHeight = el?.scrollHeight ?? 0
  const added = await store.loadOlder()
  if (added > 0 && el) {
    await nextTick()
    el.scrollTop += Math.max(0, el.scrollHeight - prevHeight)
  }
}

function handleChatScroll() {
  const el = chatScroll.value
  if (!el || !store.hasMoreBefore || store.loadingOlder || store.loading) return
  if (el.scrollTop < 120) {
    void handleLoadOlderTurns()
  }
}

function saveTurnAsProjectSnapshot(turn: Turn) {
  if (!turn.conversation_id) return
  void saveToProjectDialog.value?.open({
    title: bi('保存本轮结论到项目快照', 'Save Turn to Project Snapshot'),
    defaultName: (turn.message || '').slice(0, 64),
    defaultProjectId: activeSpaceProjectId.value,
    confirmLabel: bi('保存为项目快照', 'Save Snapshot'),
    onSave: async (targetProjectId, name) => {
      const targetProject = await projectsStore.loadDetail(targetProjectId, true)
      const snap = await projectsApi.save(
        targetProject,
        turn.conversation_id,
        turn.turn_id,
        name || (turn.message || bi('研究快照', 'Research Snapshot')).slice(0, 80),
        `snap:${targetProjectId}:${turn.conversation_id}:${turn.turn_id}`,
      )
      workbenchToast.value = bi(`已保存到项目快照：${snap.name}`, `Saved to project snapshot: ${snap.name}`)
    },
  })
}

function turnCitations(turn: Turn): KnowledgeCitation[] {
  return turn.context?.knowledge_citations || []
}

function openCitationReader(citation: KnowledgeCitation) {
  const pid = activeSpaceProjectId.value || (conversationId.value ? projectsStore.memberships[conversationId.value] : '')
  if (!pid || !citation.document_id || !citation.version_id) return
  const href = router.resolve({
    name: 'pdf-reader',
    query: {
      project: pid,
      document: citation.document_id,
      version: citation.version_id,
      ...(citation.page ? { page: String(citation.page) } : {}),
      ...(citation.line_start ? { lineStart: String(citation.line_start) } : {}),
      ...(citation.line_end ? { lineEnd: String(citation.line_end) } : {}),
      ...(citation.stale ? { stale: '1' } : {}),
    },
  }).href
  window.open(href, '_blank', 'noopener,noreferrer')
}

async function submit(submission: Submission, fromComposer: boolean) {
  const sourceScope = modelScope.value
  const selectedModel = currentModel.value
  sending.value = true
  failedSubmission.value = null
  try {
    let id = conversationId.value
    if (!id) {
      const origin = route.fullPath
      id = (await store.create(true, submission.projectId || undefined)) ?? ''
      if (route.fullPath !== origin) return
      if (!id) {
        if (store.error) {
          if (fromComposer) clearSubmittedDraft(sourceScope)
          failedSubmission.value = submission
        }
        return
      }
      if (fromComposer) {
        textDrafts.value.delete(sourceScope)
        persistStoredDrafts(textDrafts.value)
      }
      models.select(id, selectedModel)
      attachments.move(sourceScope, id)
      await router.push(`/conversations/${id}`)
      if (conversationId.value === id) draftProjectId.value = ''
    }
    const destination = `/conversations/${id}`
    if (route.path !== destination || store.current?.id !== id) return
    if (submission.files.length) {
      await syncChatTableAttachments(id, submission.files)
    }
    if (fromComposer) clearSubmittedDraft(id)
    models.select(id, selectedModel)
    const result = await store.send(submission.message, id, selectedModel, submission.files, submission.toolMode, null, submission.extra)
    if (route.path !== destination || store.current?.id !== id) return
    if (result === 'rejected') failedSubmission.value = submission
    void nextTick(() => input.value?.focus())
  } finally { sending.value = false }
}
function keydown(event: KeyboardEvent) { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && !composing.value) { event.preventDefault(); void send() } }
async function useExample(text: string) {
  const before = insertedExample?.after === draft.value ? insertedExample.before : draft.value
  const after = before ? `${before}\n${text}` : text
  if (after.length > (input.value?.maxLength ?? 4000)) {
    tableWarning.value = bi('剩余字数不足，请缩短草稿后再插入示例。', 'Shorten the draft before inserting this example.')
    return
  }
  insertedExample = { before, after }
  draft.value = after
  await nextTick()
  input.value?.focus()
  input.value?.setSelectionRange(draft.value.length, draft.value.length)
}
async function editQuestion(text: string, revision: number, conversationId: string) {
  if (store.running || store.creating || store.loading || sending.value || store.disconnectedRequest) return
  if (store.current?.id !== conversationId || route.params.id !== conversationId) return
  if (editingTurn.value === null) draftBeforeEdit.value = draft.value
  editingTurn.value = revision; draft.value = text
  await nextTick(); resizeComposer(); input.value?.focus()
  input.value?.setSelectionRange(text.length, text.length)
}
async function cancelEdit() {
  draft.value = draftBeforeEdit.value; draftBeforeEdit.value = ''; editingTurn.value = null
  await nextTick(); resizeComposer(); input.value?.focus()
}
watch(() => route.params.id, () => {
  dragDepth.value = 0; editingTurn.value = null; draftBeforeEdit.value = ''; inspectedSnapshot.value = null
  failedSubmission.value = null
  expandedSourceTurns.value = {}
  resultFocusKind.value = 'turn'
  resultComputeTaskId.value = ''
  resultPlotRunId.value = ''
  resultPlotTitle.value = ''
  resultPlotFiles.value = []
  resultTableDatasetId.value = ''
  resultTableRunId.value = ''
  resultProjectId.value = ''
  resultProjectScoped.value = false
})
watch(() => route.params.id, async id => {
  const revision = ++restoreRevision
  cancelAnimationFrame(restoreFrame)
  restoringResults.value = true
  needsInitialBottomScroll.value = typeof id === 'string' && Boolean(id)
  knownResults = new Set()
  // Apply saved geometry before fetching history; loading must not replay an open animation.
  const isCompactNow = typeof window !== 'undefined' && window.matchMedia('(max-width: 980px)').matches
  store.panel = !isCompactNow && typeof id === 'string' && resultsPanelStates.get(id) === true ? 'results' : 'chat'
  if (typeof id === 'string') {
    if (id !== store.current?.id) await store.load(id)
    if (revision !== restoreRevision) return
    if (store.current?.id === id) {
      if (isCompactNow) {
        store.panel = 'chat'
      } else {
        const open = resultsPanelStates.get(id) ?? (completedResults.value.length > 0)
        store.panel = open ? 'results' : 'chat'
        rememberResults(open)
      }
      knownResults = new Set(completedResults.value.map(turn => turn.turn_id))
    }
  } else {
    store.$patch({ loadToken: store.loadToken + 1, current: null, turns: [], selectedTurnId: '', loading: false })
    store.clearError()
  }
  await nextTick()
  if (revision !== restoreRevision) return
  if (typeof id === 'string' && store.current?.id === id) {
    scrollChatToBottom()
    needsInitialBottomScroll.value = false
  }
  // Paint the restored state with transitions disabled, then allow manual/new-result motion.
  restoreFrame = requestAnimationFrame(() => {
    if (revision !== restoreRevision) return
    restoreFrame = requestAnimationFrame(() => {
      if (revision !== restoreRevision) return
      restoringResults.value = false
      revealNewResults()
    })
  })
}, { immediate: true, flush: 'sync' })
async function applyWorkbenchHandoff() {
  if (route.path !== '/workbench' && !route.path.startsWith('/conversations/')) return
  const q = route.query
  const requestedNBodyDemo = route.path === '/workbench' && q.tool === 'compute' && q.nbody_demo === N_BODY_DEMO
  if (route.path !== '/workbench') showNBodyDemo.value = false
  if (requestedNBodyDemo) {
    showNBodyDemo.value = true
    store.panel = 'chat'
  }
  const requestedTool = q.tool === 'plot' || q.mode === 'plot' ? 'plot' : q.tool === 'compute' ? 'compute' : null
  const requestedResult = q.result === 'compute' || q.result === 'plot' || q.result === 'tables' ? q.result : null
  const requestedComputeTask = typeof q.compute_task === 'string' ? q.compute_task : ''
  const requestedPlotRun = typeof q.plot_run === 'string' ? q.plot_run : ''
  const requestedTableDataset = typeof q.table_dataset === 'string' ? q.table_dataset : ''
  const requestedTableRun = typeof q.table_run === 'string' ? q.table_run : ''
  const requestedProject = typeof q.project === 'string' ? q.project : typeof q.plot_project === 'string' ? q.plot_project : ''
  const requestedDocument = typeof q.document === 'string' ? q.document : ''
  const requestedVersion = typeof q.version === 'string' ? q.version : ''
  const requestedManage = q.manage === 'context' || q.manage === 'snapshots' || q.manage === 'manage' || q.manage === 'data' || q.manage === 'experiments' || q.manage === 'settings' ? q.manage : null
  const requestedSnapshotId = typeof q.snapshot === 'string' ? q.snapshot : ''
  const requestedTurn = typeof q.plot_turn === 'string' ? q.plot_turn : ''
  const requestedPlotSnapshot = typeof q.plot_snapshot === 'string' ? q.plot_snapshot : ''
  const requestedPlotDataset = typeof q.plot_dataset === 'string' ? q.plot_dataset : ''
  const hasToolQuery = !!requestedTool || !!requestedResult || !!requestedComputeTask || !!requestedPlotRun || !!requestedTableDataset || !!requestedTableRun || !!requestedProject || !!requestedDocument || !!requestedVersion || !!requestedManage || !!requestedSnapshotId || !!requestedTurn || !!requestedPlotSnapshot || typeof q.plot_query === 'string' || !!requestedPlotDataset
  if (requestedTool) {
    toolMode.value = requestedTool
  }
  if ((requestedProject || requestedResult) && !conversationId.value) {
    if (requestedProject && requestedProject !== ACCOUNT_SCOPE) {
      await projectsStore.load().catch(() => undefined)
      draftProjectId.value = projectsStore.customProjects.some(item => item.id === requestedProject) ? requestedProject : ''
    } else {
      draftProjectId.value = ''
    }
  }
  if (requestedDocument) {
    selectedDocIds.value = [requestedDocument]
    selectedVersionIds.value = requestedVersion ? [requestedVersion] : []
  }
  if (requestedPlotDataset && !draft.value.trim()) {
    draft.value = `请基于项目绘图数据集 ${requestedPlotDataset} 生成科研绘图脚本（data_source_kind="project_dataset", dataset_id="${requestedPlotDataset}"）：`
  } else if (requestedTurn && !draft.value.trim()) {
    const matched = store.turns.find(t => t.turn_id === requestedTurn)
    const isLatestTurn = Boolean(matched && matched.turn_id === newest.value)
    draft.value = matched && !isLatestTurn
      ? `请基于第 ${matched.revision} 轮的 Gaia DR3 查询结果绘制科研图形：`
      : '请基于刚才的 Gaia DR3 查询结果绘制科研图形：'
    void nextTick(() => input.value?.focus())
  } else if (requestedPlotSnapshot && !draft.value.trim()) {
    draft.value = '请基于当前项目快照的 Gaia DR3 查询结果绘制科研图形：'
    void nextTick(() => input.value?.focus())
  }
  if (hasToolQuery) {
    const cleanQuery = { ...q }
    delete cleanQuery.mode
    delete cleanQuery.tool
    if (requestedNBodyDemo) delete cleanQuery.nbody_demo
    delete cleanQuery.result
    delete cleanQuery.compute_task
    delete cleanQuery.plot_run
    delete cleanQuery.table_dataset
    delete cleanQuery.table_run
    delete cleanQuery.project
    delete cleanQuery.document
    delete cleanQuery.version
    delete cleanQuery.manage
    delete cleanQuery.snapshot
    delete cleanQuery.plot_project
    delete cleanQuery.plot_turn
    delete cleanQuery.plot_query
    delete cleanQuery.plot_dataset
    delete cleanQuery.plot_snapshot
    await router.replace({ path: route.path, query: cleanQuery })
  }
  if (requestedResult) {
    const targetProject = requestedProject || resourceScope.value
    inspectedSnapshot.value = null
    resultProjectId.value = targetProject
    resultProjectScoped.value = !conversationId.value
    resultFocusKind.value = requestedResult
    if (requestedResult === 'compute') resultComputeTaskId.value = requestedComputeTask
    if (requestedResult === 'plot') resultPlotRunId.value = requestedPlotRun
    if (requestedResult === 'tables') {
      resultTableDatasetId.value = requestedTableDataset
      resultTableRunId.value = requestedTableRun
    }
    resultFocusNonce.value++
    rememberResults(true)
    store.panel = 'results'
    return
  }
  const targetProjectId = requestedProject || effectiveProject.value?.id
  if (targetProjectId && (requestedManage || requestedSnapshotId)) {
    const tab = requestedSnapshotId ? 'snapshots' : (requestedManage || 'context')
    openProjectManager(targetProjectId, tab, requestedSnapshotId || undefined)
    return
  }
  if (hasToolQuery) {
    await nextTick()
    resizeComposer()
    if (requestedNBodyDemo) nbodyDemoReview.value?.focus()
    else input.value?.focus()
  }
}
let streamScrollFrame = 0
let resizeComposerFrame = 0
function scheduleResizeComposer() {
  if (resizeComposerFrame) return
  resizeComposerFrame = requestAnimationFrame(() => {
    resizeComposerFrame = 0
    resizeComposer()
  })
}
watch(() => store.pendingTurn?.streamedText, value => {
  if (!value || streamScrollFrame) return
  streamScrollFrame = requestAnimationFrame(() => {
    streamScrollFrame = 0
    const el = chatScroll.value
    if (!el) return
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 140) {
      el.scrollTop = el.scrollHeight
    }
  })
})
watch(() => route.fullPath, () => {
  if (overviewId.value) draftProjectId.value = ''
  if (overviewId.value || inspectedSnapshot.value) {
    store.panel = 'chat'
    inspectedSnapshot.value = null
  }
  if (compactLayout.value && store.panel === 'history') store.panel = 'chat'
  void applyWorkbenchHandoff()
}, { immediate: true })
onMounted(() => {
  layoutQuery = window.matchMedia('(max-width: 980px)')
  updateLayout(); layoutQuery.addEventListener('change', updateLayout)
  window.addEventListener('resize', scheduleResizeComposer, { passive: true })
  window.addEventListener('resize', syncViewportWidth, { passive: true })
  window.addEventListener('keydown', onWorkbenchKeydown)
  resizeComposer()
})
const needsSidebarData = computed(() => !!overviewId.value || route.path === '/workbench' || route.path === '/profile' || route.path.startsWith('/conversations/'))
const needsChatRuntime = computed(() => route.path === '/workbench' || route.path.startsWith('/conversations/'))
watch(needsSidebarData, async active => {
  if (!active) return
  try {
    await Promise.all([store.refreshList(), projectsStore.load()])
    void store.refreshArchived().catch(() => undefined)
  } catch (error) { store.report(error) }
}, { immediate: true })
watch(needsChatRuntime, async active => {
  if (!active) return
  void computeApi.status().then(status => { computeStatus.value = status }).catch(() => undefined)
  try {
    await models.load()
  } catch (error) { store.report(error) }
}, { immediate: true })
onBeforeUnmount(() => {
  restoreRevision++
  cancelAnimationFrame(restoreFrame)
  if (streamScrollFrame) cancelAnimationFrame(streamScrollFrame)
  if (resizeComposerFrame) cancelAnimationFrame(resizeComposerFrame)
  activeResizeCleanup?.()
  layoutQuery?.removeEventListener('change', updateLayout)
  window.removeEventListener('resize', scheduleResizeComposer)
  window.removeEventListener('resize', syncViewportWidth)
  window.removeEventListener('keydown', onWorkbenchKeydown)
})
</script>

<template>
  <div class="workbench-shell-root">
    <InteractionHints />
    <StatusNotice v-model:message="tableWarning" tone="warning" />
    <SuccessToast v-model:message="workbenchToast" />
    <DomainBanner v-if="route.path === '/catalogs' || route.path.startsWith('/catalogs/')" @installed="catalogRevision++" />
    <Transition :name="innerTransitionName" mode="out-in">
      <LiteratureWorkspace v-if="route.path === '/literature' || route.path.startsWith('/literature/')" key="literature" />
      <CatalogWorkspace
        v-else-if="route.path === '/catalogs' || route.path.startsWith('/catalogs/')"
        :key="'catalogs-' + activeDomain.key + '-' + catalogRevision"
      />
      <ImageLibrary v-else-if="route.path === '/images' || route.path.startsWith('/images/')" key="images" />
      <PapersWorkspace v-else-if="route.path === '/papers' || route.path.startsWith('/papers/')" key="papers" />
      <div v-else key="workbench" class="workbench workspace-panes primary-workspace conversation-layout" :style="workbenchResizeStyle" :data-panel="profileMode ? (store.panel === 'history' ? 'history' : 'chat') : store.panel" :data-sidebar-collapsed="sidebarCollapsed" :data-results-open="!profileMode && store.panel==='results'" :data-results-restoring="restoringResults" :data-resizing="resizingSide || undefined">
    <WorkspaceHeader :title="bi('本地科研工作台', 'Research Workbench')" />
    <div
      v-if="mobileOverlayOpen"
      class="mobile-sheet-scrim"
      aria-hidden="true"
      @click="dismissMobileOverlay"
    />
    <ConversationSidebar
      id="conversation-history"
      :active-project-id="overviewId || activeSpaceProjectId"
      :inert="!historyVisible"
      :aria-hidden="!historyVisible"
      @create="create"
      @close="closeMobileHistory"
      @removed="afterRemoval"
      @select-project="selectSidebarProject"
      @manage-project="(id, tab) => openProjectManager(id, tab)"
      @project-deleted="onProjectDeleted"
    />
    <div
      v-if="!compactLayout && !sidebarCollapsed"
      class="workbench-resizer workbench-resizer-left"
      role="separator"
      aria-orientation="vertical"
      :aria-label="bi('拖拽调整左侧边栏宽度（双击恢复默认）', 'Drag to resize left sidebar (double-click to reset)')"
      :title="bi('拖拽调整左侧边栏宽度，双击恢复默认', 'Drag to resize left sidebar; double-click to reset')"
      tabindex="0"
      @pointerdown="startResize('left', $event)"
      @dblclick="resetResize('left')"
      @keydown.left.prevent="stepResize('left', -20)"
      @keydown.right.prevent="stepResize('left', 20)"
      @keydown.home.prevent="resetResize('left')"
    />
    <main class="chat-panel" :inert="mobileOverlayOpen" :aria-hidden="mobileOverlayOpen">
      <header class="chat-heading">
        <button ref="historyToggle" type="button" class="chat-toolbar-button history-toggle" :aria-expanded="historyVisible" aria-controls="conversation-history" :aria-label="historyVisible ? bi('收起会话列表', 'Collapse sidebar') : bi('展开会话列表', 'Expand sidebar')" :title="historyVisible ? bi('收起会话列表', 'Collapse sidebar') : bi('展开会话列表', 'Expand sidebar')" @click="toggleHistory"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3" /><path d="M9 4v16" /><path class="history-toggle-chevron" d="m16 10-2 2 2 2" /></svg></button>
        <h1 :title="profileMode ? bi('个人资料', 'Profile') : conversationTitle">{{ profileMode ? bi('个人资料', 'Profile') : conversationTitle }}</h1>
        <button
          v-if="!profileMode && !overviewId && effectiveProject"
          type="button"
          class="chat-project-pill"
          :data-tooltip="currentProjectTooltip"
          @click="openProjectManager(effectiveProject.id)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7V5a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z" /></svg>
          <span class="chat-project-pill-name">{{ effectiveProject.name }}</span>
          <span v-if="currentProjectSources" class="chat-project-pill-sources">{{ currentProjectSources }} {{ bi('份知识', 'sources') }}</span>
          <span v-else-if="effectiveProject && currentProjectHasInstructions" class="chat-project-pill-sources">{{ bi('已设指令', 'Instructed') }}</span>
        </button>
        <LocalTitleStatus v-if="!profileMode && !overviewId" silent :conversation-id="conversationId" :has-message="!!store.turns.length || store.pending" :submitting="store.pending" />
        <button
          v-if="!profileMode"
          type="button"
          class="chat-toolbar-button mobile-quick-new"
          :disabled="store.creating || store.loading || store.running || !!store.disconnectedRequest"
          :aria-label="bi('新建会话', 'New Chat')"
          :title="bi('新建会话', 'New Chat')"
          @click="create"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
        </button>
        <button
          v-show="!profileMode && !overviewId && store.panel !== 'results'"
          ref="resultsToggle"
          type="button"
          class="chat-toolbar-button results-toggle"
          :aria-expanded="store.panel === 'results'"
          aria-controls="workbench-results"
          :aria-label="bi('打开结果栏', 'Open Results Panel')"
          @click="toggleResults">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <rect x="3" y="4" width="18" height="16" rx="3" />
            <path d="M15 4v16m-8-7 3-2-3-2" />
          </svg>
        </button>
      </header>
      <Transition :name="innerTransitionName" mode="out-in">
        <ProfileWorkspace v-if="profileMode" key="profile" />
        <ProjectResources
          v-else-if="route.name === 'project-resources'"
          :key="'resources-' + overviewId"
          :project-id="overviewId"
        />
        <ProjectOverview
          v-else-if="overviewId"
          :key="overviewId"
          :project-id="overviewId"
          @start="selectSidebarProject(overviewId)"
          @deleted="onProjectDeleted"
          @inspect-snapshot="handleInspectSnapshot"
        />
        <div v-else key="chat-body" class="chat-panel-body" :class="{ 'is-starting': showStarters }">
        <div v-if="currentArchived" class="archived-banner" role="status">
          <span>{{ bi('此会话已归档，当前处于收纳状态。继续发送消息或取消归档将恢复至左侧会话列表。', 'This conversation is archived. Send a message or unarchive to restore it to the sidebar.') }}</span>
          <button type="button" :disabled="unarchiving" @click="restoreCurrentConversation">{{ unarchiving ? bi('正在恢复…', 'Restoring…') : bi('取消归档', 'Unarchive') }}</button>
        </div>
      <div v-if="showStarters" class="starter-heading">
        <h2>{{ bi('今天想研究什么？', 'What would you like to explore?') }}</h2>
        <p>{{ bi('查询天体、分析数据，或开始一次数值实验', 'Look up an object, analyze data or start a simulation.') }}</p>
      </div>
      <div v-show="!showStarters" ref="chatScroll" class="chat-scroll" :aria-busy="store.loading" aria-live="polite" @scroll.passive="handleChatScroll">
        <div v-if="store.hasMoreBefore && store.turns.length" class="load-older-bar">
          <button type="button" class="load-older-btn" :disabled="store.loadingOlder" @click="handleLoadOlderTurns">
            {{ store.loadingOlder ? bi('正在加载更早记录…', 'Loading earlier turns…') : bi(`加载更早记录（已显示 ${store.turns.length} / ${store.totalTurns} 轮）`, `Load earlier turns (${store.turns.length} / ${store.totalTurns})`) }}
          </button>
        </div>
        <div v-if="store.loading && !store.turns.length" class="conversation-loading" role="status">
          <p class="small muted">{{ bi('正在读取会话…', 'Loading conversation…') }}</p>
          <div class="conversation-loading-question" aria-hidden="true"></div>
          <div class="conversation-loading-answer" aria-hidden="true"><span></span><span></span><span></span></div>
        </div>
        <section v-else-if="showNBodyDemo && !conversationId" ref="nbodyDemoReview" class="turn" tabindex="-1" :aria-label="bi('层级三体参数审阅', 'Hierarchical triple parameter review')">
          <NBodyDemoPanel
            :proposal="nbodyDemo"
            :project-id="resourceScope"
            :compute-status="computeStatus"
            @dismiss="showNBodyDemo = false"
            @open-result="handleOpenToolResult"
          />
        </section>
        <template v-for="{ turn, modelChange } in conversationTimeline" :key="turn.turn_id">
          <ModelChangeNotice v-if="modelChange" :from="models.labelFor(modelChange.from)" :to="models.labelFor(modelChange.to)" />
          <article class="turn" :class="{ 'selected-turn':store.selectedTurnId===turn.turn_id }">
            <div class="turn-label"><time class="ui-pill ui-pill-mono" :datetime="turn.received_at">{{ new Date(turn.received_at).toLocaleTimeString(intlLocale,{hour:'2-digit',minute:'2-digit'}) }}</time><span v-if="turn.turn_id!==newest" class="ui-pill ui-pill-neutral">{{ bi('历史记录', 'History') }}</span></div>
            <UserMessage :text="turn.message" :attachments="turn.attachments" :disabled="attachmentDisabled" @edit="editQuestion($event, turn.revision, turn.conversation_id)" />
            <div class="answer">
              <div class="answer-label">
                <span class="mini-star" aria-hidden="true">✳</span>
                <b>{{ BRAND.productNameEn }}</b>
                <span v-if="turn.response && turn.response.status !== 'success'" class="tag" :class="turn.response.status">{{ turn.response.status === 'partial' ? bi('部分完成', 'Partial') : bi('查询未成功', 'Failed') }}</span>
              </div>
              <p v-if="turnSkillResolution(turn)?.clarification_note && turnSkillResolution(turn)?.selection_mode !== 'ambiguous'" class="turn-skill-note">
                {{ turnSkillResolution(turn)!.clarification_note }}
              </p>
              <p v-if="turn.execution_status==='running'" class="thinking-status"><span class="thinking-shimmer-text">{{ bi('正在处理中，可稍候重新进入会话查看最新结果，系统不会自动重发请求。', 'Processing in background. Reopen this conversation later for updated results; requests do not auto-retry.') }}</span></p>
              <ConversationErrorNotice
                v-if="turn.error"
                inline
                :message="turn.error.message"
                :code="turn.error.code"
                :announce="turn.turn_id === failedTurnId"
                :can-retry="turn.turn_id === failedTurnId && retryAvailable"
                :busy="!submissionReady"
                @retry="retry"
              />
              <MarkdownAnswer v-if="turn.response" class="answer-text" :text="turn.response.answer" />
              <div v-if="turn.context?.knowledge_evidence_status === 'insufficient_evidence'" class="turn-evidence-banner" role="status">
                {{ bi('所选项目资料中未检索到足够直接证据，回答未用文档概览冒充依据。', 'Insufficient direct evidence found in the selected project sources.') }}
              </div>
              <div v-if="turnCitations(turn).length" class="turn-citations-strip">
                <button
                  v-for="(cite, cidx) in turnCitations(turn)"
                  :key="`${cite.document_id}:${cite.unit_id || cidx}`"
                  type="button"
                  class="turn-citation-chip"
                  :class="{ 'is-stale': cite.stale }"
                  :title="cite.excerpt || cite.locator"
                  @click="openCitationReader(cite)"
                >
                  <span>{{ cite.filename || cite.document_id.slice(0, 8) }}</span>
                  <small v-if="cite.page">p.{{ cite.page }}</small>
                  <small v-else-if="cite.line_start">L{{ cite.line_start }}<template v-if="cite.line_end && cite.line_end > cite.line_start">-{{ cite.line_end }}</template></small>
                  <small v-else-if="cite.locator">{{ cite.locator }}</small>
                  <em v-if="cite.stale">{{ bi('旧版', 'Stale') }}</em>
                </button>
              </div>
              <ChatCatalogCard
                v-for="(card, index) in (turn.response?.catalog_actions || []).filter(item => !['directory', 'import', 'manage'].includes(item.action))"
                :key="`${turn.turn_id}-catalog-${index}`"
                :card="card"
                :initial-open="turn.turn_id === store.turns.at(-1)?.turn_id"
                :project-id="resourceScope"
                :conversation-id="conversationId"
                :turn-attachments="turn.attachments"
                @copied="payload => {
                  if (payload.conversationId && payload.conversationId !== conversationId) {
                    void router.push({ path: `/conversations/${payload.conversationId}`, query: { project: optionalProject(payload.projectId) || undefined, result: 'tables', table_dataset: payload.datasetId } })
                  } else {
                    handleOpenToolResult({ kind: 'tables', projectId: payload.projectId, datasetId: payload.datasetId })
                  }
                }"
              />
              <LiteratureReceiptCard
                v-for="receipt in turnReceipts(turn)"
                :key="receipt.receipt_id"
                :receipt="receipt"
              />
              <MemoryReceiptCard
                v-for="receipt in turnMemoryReceipts(turn)"
                :key="receipt.receipt_id"
                :receipt="receipt"
              />
              <ConversationErrorNotice v-for="warning in turn.response?.warnings || []" :key="`${warning.code}:${warning.message}`" inline :message="warning.message" :code="warning.code" advisory />
              <div
                v-if="turn.response?.results?.length || turn.response?.literature_results?.length || turn.response?.gaia_results?.length || turn.response?.vizier_results?.length || turn.attachments?.length || turn.response?.sources?.length || (turn.execution_status === 'completed' && turn.response)"
                class="turn-footer-group"
              >
                <div class="turn-footer-actions">
                  <button
                    v-if="turn.response?.results?.length || turn.response?.literature_results?.length || turn.response?.gaia_results?.length || turn.response?.vizier_results?.length || turn.attachments?.length"
                    type="button"
                    class="view-results"
                    @click="openResults(turn.turn_id)"
                  >
                    {{ (turn.response?.results?.length || turn.response?.literature_results?.length || turn.response?.gaia_results?.length || turn.response?.vizier_results?.length) ? bi('核查与导出查询结果', 'Inspect & Export Results') : bi('预览附件', 'Preview Attachments') }}
                    <span aria-hidden="true">→</span>
                  </button>
                  <button
                    v-if="turn.execution_status === 'completed' && turn.response"
                    type="button"
                    class="turn-source-toggle"
                    @click="saveTurnAsProjectSnapshot(turn)"
                  >
                    {{ bi('保存到项目', 'Save to Project') }}
                  </button>
                  <template v-if="turnSourceItems(turn).length === 1">
                    <a
                      v-if="turnSourceItems(turn)[0]!.safeUrl"
                      class="turn-source-pill"
                      :href="turnSourceItems(turn)[0]!.safeUrl!"
                      :title="turnSourceItems(turn)[0]!.title"
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <span>{{ turnSourceItems(turn)[0]!.badge }}</span>
                      <span v-if="turnSourceItems(turn)[0]!.label !== turnSourceItems(turn)[0]!.badge">· {{ turnSourceItems(turn)[0]!.label }}</span>
                      <span aria-hidden="true">↗</span>
                    </a>
                    <span v-else class="turn-source-pill">{{ turnSourceItems(turn)[0]!.url }}</span>
                  </template>
                  <button
                    v-else-if="turnSourceItems(turn).length > 1"
                    type="button"
                    class="turn-source-toggle"
                    :aria-expanded="Boolean(expandedSourceTurns[turn.turn_id])"
                    @click="toggleTurnSources(turn.turn_id)"
                  >
                    <span>{{ turnSourceSummary(turnSourceItems(turn)) }}</span>
                    <svg class="turn-source-chevron" :class="{ 'is-open': expandedSourceTurns[turn.turn_id] }" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
                  </button>
                </div>
                <Transition :name="appearance.reducedMotion ? '' : 'source-reveal'">
                <ul v-if="turnSourceItems(turn).length > 1 && expandedSourceTurns[turn.turn_id]" class="turn-source-list">
                  <li v-for="item in turnSourceItems(turn)" :key="item.url" class="turn-source-row">
                    <span class="ui-pill ui-pill-mono">{{ item.badge }}</span>
                    <div class="turn-source-row-copy">
                      <span class="turn-source-row-title" :title="item.title">{{ item.title }}</span>
                      <span v-if="item.code" class="turn-source-row-code">{{ item.code }}</span>
                    </div>
                    <a
                      v-if="item.safeUrl"
                      class="turn-source-row-link"
                      :href="item.safeUrl"
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {{ item.provider }} ↗
                    </a>
                    <span v-else class="small muted">{{ item.url }}</span>
                  </li>
                </ul>
                </Transition>
              </div>
              <TurnTracePanel
                :trace="turn.run_trace"
                :trace-status="turn.trace_status"
                @jump-result="handleTraceJump(turn.turn_id, $event)"
              />
            </div>
          </article>
        </template>
        <ModelChangeNotice v-if="pendingModelChange" :from="models.labelFor(pendingModelChange.from)" :to="models.labelFor(pendingModelChange.to)" />
        <article v-if="store.pending && store.pendingTurn" class="turn pending-turn" role="status" aria-live="polite">
          <template v-if="store.pendingTurn.conversationId === store.current?.id">
            <div class="turn-label">
              <time class="ui-pill ui-pill-mono" :datetime="store.pendingTurn.sentAt">{{ new Date(store.pendingTurn.sentAt).toLocaleTimeString(intlLocale, { hour: '2-digit', minute: '2-digit' }) }}</time>
            </div>
            <UserMessage :text="store.pendingTurn.message" :attachments="store.pendingTurn.attachments" disabled />
          </template>
          <div class="answer pending-answer">
            <div class="answer-label">
              <span class="mini-star is-thinking" aria-hidden="true">✳</span>
              <b>{{ BRAND.productNameEn }}</b>
            </div>
            <div v-if="store.pendingTurn.streamedText" class="streaming-answer-wrap">
              <MarkdownAnswer class="answer-text" :text="store.pendingTurn.streamedText" streaming />
              <span class="streaming-caret" aria-hidden="true" />
            </div>
            <p v-else class="thinking-status">
              <span class="thinking-shimmer-text">{{ store.pendingTurn.statusLabel || bi('正在处理，请稍候…', 'Processing, please wait…') }}</span>
            </p>
          </div>
        </article>
        <p v-if="store.loading && store.turns.length" class="small muted">{{ bi('正在读取本地记录…', 'Loading local history…') }}</p>
      </div>
      <form class="composer" :class="{ 'composer-dragging': dragDepth > 0, 'composer-plot-mode': toolMode !== 'auto' }" @submit.prevent="send" @dragenter="dragEnter" @dragover="dragOver" @dragleave="dragDepth = Math.max(0, dragDepth - 1)" @drop="dropFiles">
        <ComposerContextControls
          ref="composerContext"
          :project-id="activeSpaceProjectId"
          :disabled="attachmentDisabled"
          :selected-doc-ids="selectedDocIds"
          :selected-version-ids="selectedVersionIds"
          :resource-refs="resourceRefs"
          :table-sync-items="tableSyncItems"
          @update:selected-doc-ids="selectedDocIds = $event"
          @update:selected-version-ids="selectedVersionIds = $event"
          @update:resource-refs="resourceRefs = $event"
          @retry-table-sync="retryTableSync"
          @inspect-table="dsid => handleOpenToolResult({ kind: 'tables', projectId: resourceScope, datasetId: dsid })"
          @save-table-to-project="saveSyncedTableToProject"
        />
        <AttachmentTray :scope="modelScope" :disabled="attachmentDisabled" />
        <p v-if="dragDepth > 0" class="attachment-drop-hint">{{ bi('松开添加附件（支持 FITS / VOTable / ECSV / CSV / TSV、图片及 PDF / Markdown 等）', 'Drop to attach (FITS / VOTable / ECSV / CSV / TSV, images, PDF / Markdown)') }}</p>
        <div v-if="editingTurn!==null" class="composer-editing"><p>{{ bi('正在编辑问题，发送后将追加一条消息。', 'Editing question. Sending appends a new turn.') }}{{ draftBeforeEdit ? bi('取消编辑可恢复原草稿。', ' Cancel to restore your draft.') : '' }}</p><button type="button" :disabled="sending || store.running" @click="cancelEdit">{{ bi('取消编辑', 'Cancel Edit') }}</button></div>
        <label class="sr-only" for="question">{{ bi('天文问题', 'Astronomy Question') }}</label>
        <textarea id="question" ref="input" v-model="draft" rows="2" maxlength="4000" :placeholder="composerPlaceholder" :disabled="store.running || store.creating || sending || !!store.disconnectedRequest" @keydown="keydown" @paste="onComposerPaste" @compositionstart="composing=true" @compositionend="composing=false"></textarea>
        <div v-if="store.disconnectedRequest || (store.error && !failedTurnId)" class="composer-notices">
          <ConversationErrorNotice v-if="store.disconnectedRequest" :message="store.error || bi('断线前的请求状态尚未确认，请先恢复会话。', 'Connection was lost before completion. Recover the conversation first.')" :code="store.errorCode || 'connection_lost'" operation announce>
            <template #actions>
              <button type="button" :disabled="store.pending || store.loading" @click="store.recover()">{{ bi('恢复会话', 'Recover') }}</button>
              <button type="button" :disabled="store.pending || store.loading" @click="store.resendSameRequest()">{{ bi('用原请求编号核对', 'Verify Original Request') }}</button>
            </template>
          </ConversationErrorNotice>
          <ConversationErrorNotice v-else :message="store.error" :code="store.errorCode" operation announce :can-retry="retryAvailable" :busy="!submissionReady" @retry="retry" @dismiss="store.error = ''">
            <template v-if="!conversationReady && conversationId" #actions>
              <button type="button" :disabled="store.loading" @click="store.load(conversationId)">{{ bi('重新读取会话', 'Reload Chat') }}</button>
            </template>
          </ConversationErrorNotice>
        </div>
        <div v-if="models.error || (models.loaded && !models.configured)" class="model-catalog-error" role="status"><span>{{ models.error || bi('服务端尚未配置回答模型。', 'No answering model configured on server.') }}</span></div>
        <div class="composer-bottom">
          <div class="composer-task-tools">
            <ComposerProjectPicker
              :model-value="activeSpaceProjectId"
              :disabled="sending || store.running || store.creating || store.loading || !!store.disconnectedRequest"
              :busy="switchingProject"
              @update:model-value="selectComposerProject"
              @create="composerCreateProjectDialog?.open()"
            />
          </div>
          <div class="composer-tools">
            <ModelSelector
              :model-value="currentModel"
              :disabled="sending || store.running || store.creating || store.loading || !!store.disconnectedRequest"
              :searchable="false"
              @update:model-value="selectModel"
            />
          </div>
          <AttachmentButton
            :scope="modelScope"
            :disabled="attachmentDisabled || switchingProject"
            :has-project="!!activeSpaceProjectId"
            @sources="composerContext?.openSources()"
          />
          <button class="button-primary composer-send" :disabled="!canSend" type="submit" :aria-label="store.running || sending ? bi('正在处理问题', 'Processing question') : bi('发送问题', 'Send question')" :data-tooltip="store.running || sending ? bi('正在处理，请稍候', 'Processing, please wait') : bi('发送问题及附件；Enter 发送，Shift + Enter 换行', 'Send question & attachments (Enter to send, Shift+Enter newline)')">
            <svg v-if="store.running || sending" class="composer-send-spinner" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" /></svg>
            <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5m-5.5 5.5L12 5l5.5 5.5" /></svg>
          </button>
        </div>
        <p>{{ composerHint }}</p>
      </form>
      <WorkbenchStarters v-if="showStarters && toolMode === 'auto'" @choose="useExample" />
        </div>
      </Transition>
    </main>
    <ResultPanel
      v-if="resultsMounted"
      id="workbench-results"
      :visible="!profileMode && store.panel === 'results'"
      :inert="profileMode || store.panel !== 'results'"
      :aria-hidden="profileMode || store.panel !== 'results'"
      :pending="inspectedSnapshot ? false : store.pending"
      :turn="inspectedSnapshotTurn || store.selectedTurn"
      :turns="inspectedSnapshot ? [] : store.turns"
      :conversation-id="conversationId"
      :historical="inspectedSnapshot ? true : (!!store.selectedTurn && store.selectedTurn.turn_id!==newest)"
      :heading="inspectedSnapshot ? bi(`快照：${inspectedSnapshot.name}`, `Snapshot: ${inspectedSnapshot.name}`) : undefined"
      :artifact-path="inspectedSnapshot ? `/api/v1/projects/${inspectedSnapshot.project_id}/snapshots/${inspectedSnapshot.id}/artifacts` : undefined"
      :project-id="effectiveResultProjectId"
      :project-scoped-browse="resultProjectScoped"
      :focus-kind="inspectedSnapshot ? 'turn' : resultFocusKind"
      :focus-nonce="resultFocusNonce"
      :focus-file-id="resultFocusFileId"
      :focus-batch-index="inspectedSnapshot ? null : resultFocusBatchIndex"
      :compute-task-id="resultComputeTaskId"
      :plot-run-id="resultPlotRunId"
      :plot-title="resultPlotTitle"
      :plot-files="resultPlotFiles"
      :table-dataset-id="resultTableDatasetId"
      :table-run-id="resultTableRunId"
      :resizable="!compactLayout"
      dismissible
      @resize-start="startResize('right', $event)"
      @resize-step="stepResize('right', $event)"
      @resize-reset="resetResize('right')"
      @select-turn="store.selectedTurnId = $event"
      @select-compute-task="resultComputeTaskId = $event"
      @select-plot-run="resultPlotRunId = $event"
      @select-table-dataset="resultTableDatasetId = $event"
      @select-table-run="resultTableRunId = $event"
      @close="closeResults"
    />
    <CreateProjectDialog ref="composerCreateProjectDialog" @created="onComposerProjectCreated" />
    <SaveToProjectDialog ref="saveToProjectDialog" />
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.workbench-shell-root {
  width: 100%;
  min-height: 100dvh;
}

.chat-panel-body {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
}

/* Calm outgoing exit matching Homepage -> Workbench cadence — entering views
   mount cleanly at opacity 1 so each element's staggered emergence unfolds naturally. */
.ws-swap-leave-active {
  transition: opacity 210ms cubic-bezier(0.4, 0, 0.2, 1), transform 220ms cubic-bezier(0.4, 0, 0.2, 1);
}

.ws-swap-leave-to {
  opacity: 0;
  transform: translate3d(0, -10px, 0) scale(0.994);
}

.source-reveal-enter-active {
  transition: opacity 200ms var(--ease-out, ease), transform 240ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1));
}

.source-reveal-leave-active {
  transition: opacity 140ms var(--ease-exit, ease), transform 150ms var(--ease-exit, ease);
}

.source-reveal-enter-from,
.source-reveal-leave-to {
  opacity: 0;
  transform: translate3d(0, -6px, 0) scale(0.985);
}

@media (prefers-reduced-motion: reduce) {
  .ws-swap-leave-active,
  .source-reveal-enter-active,
  .source-reveal-leave-active {
    transition-duration: 0.01ms;
  }
}

.turn-skill-note {
  margin: 0 0 10px;
  padding: 8px 11px;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.55;
}
.load-older-bar {
  display: flex;
  justify-content: center;
  padding: 8px 0 14px;
}
.load-older-btn {
  min-height: 30px;
  padding: 0 14px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--ink-secondary);
  font-size: 12px;
  cursor: pointer;
}
.load-older-btn:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--accent) 44%, var(--line));
  color: var(--accent);
}
.turn-evidence-banner {
  margin-top: 8px;
  padding: 8px 11px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--warning, #d97706) 38%, var(--line));
  background: color-mix(in srgb, var(--warning, #d97706) 10%, var(--surface-subtle));
  font-size: 12.5px;
  color: var(--ink);
}
.turn-citations-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.turn-citation-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--accent) 32%, var(--line));
  background: color-mix(in srgb, var(--accent) 8%, var(--surface-card));
  color: var(--ink);
  font-size: 12px;
  cursor: pointer;
}
.turn-citation-chip small {
  color: var(--muted);
  font-family: var(--font-mono);
}
.turn-citation-chip.is-stale {
  border-color: color-mix(in srgb, var(--warning, #d97706) 45%, var(--line));
}
.turn-citation-chip em {
  font-style: normal;
  font-size: 11px;
  color: var(--warning, #d97706);
}
.chat-panel-body.is-starting {
  container: starter / inline-size;
  overflow: auto;
  scrollbar-gutter: stable both-edges;
  padding: clamp(18px, 4dvh, 48px) clamp(12px, 3vw, 36px);
  background: radial-gradient(ellipse at center, color-mix(in srgb, var(--bg) 74%, transparent), transparent 76%);
}
.starter-heading {
  margin: auto auto 24px;
  text-align: center;
  flex: none;
}
.starter-heading h2 {
  margin: 0;
  font-family: var(--font-editorial, Georgia, "Noto Serif SC", serif);
  font-size: clamp(26px, 4cqi, 36px);
  font-weight: 600;
  line-height: 1.4;
  color: var(--ink);
  text-wrap: balance;
}
.starter-heading p {
  margin: 10px 0 0;
  font-size: 14px;
  line-height: 1.65;
  color: var(--muted);
  text-wrap: balance;
}
.chat-panel-body.is-starting > .composer {
  width: 100%;
  max-width: min(820px, var(--reading-max-width, 880px));
  margin: 0 auto;
}
.chat-panel-body.is-starting > .composer:last-child { margin-bottom: auto; }
@container starter (max-width: 540px) {
  .starter-heading { margin-bottom: 16px; }
  .starter-heading p { font-size: 13px; }
}
</style>
