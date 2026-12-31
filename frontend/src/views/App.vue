<script setup lang="ts">
import { keyCombination } from '../utils/workbenchShortcuts'
import { visibleChatCatalogCards } from '../utils/chatCatalogCards'
import { preferences } from '../stores/workspacePreferences'
import { ACCOUNT_SCOPE, optionalProject } from '../api/resourceScope'
import { responsePreferences } from '../stores/researchProfile'
import { localDate } from '../utils/scientificDisplay'
import PreferenceConfirm from '../components/PreferenceConfirm.vue'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import DomainBanner from '../components/DomainBanner.vue'
import ExtensionWorkspace from './ExtensionWorkspace.vue'
import { activeDomain } from '../domains'
import WorkspaceHeader from '../components/WorkspaceHeader.vue'
import WorkbenchStarterHeading from '../components/WorkbenchStarterHeading.vue'
import WorkbenchStarters from '../components/WorkbenchStarters.vue'
import InteractionHints from '../components/InteractionHints.vue'
import ModelSelector from '../components/ModelSelector.vue'
import UiSelect from '../components/UiSelect.vue'
import ModelChangeNotice from '../components/ModelChangeNotice.vue'
import ConversationErrorNotice from '../components/ConversationErrorNotice.vue'
import AttachmentButton from '../components/AttachmentButton.vue'
import AttachmentTray from '../components/AttachmentTray.vue'
import { readPinnedConversations } from '../conversation-tools'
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
import { isReasoningEffort, useModels, type ReasoningEffort } from '../stores/models'
import { useAttachments } from '../stores/attachments'
import { useProjects } from '../stores/projects'
import { identityUser } from '../identity-state'
import MarkdownAnswer from '../components/MarkdownAnswer'
import UserMessage from '../components/UserMessage.vue'
const RunDetailInspector = defineAsyncComponent(() => import('../components/RunDetailInspector.vue'))
const ResultPanel = defineAsyncComponent(() => import('../components/ResultPanel.vue'))
const CreateProjectDialog = defineAsyncComponent(() => import('../components/CreateProjectDialog.vue'))
const LiteratureReceiptCard = defineAsyncComponent(() => import('../components/LiteratureReceiptCard.vue'))
const MemoryReceiptCard = defineAsyncComponent(() => import('../components/MemoryReceiptCard.vue'))
const TurnTracePanel = defineAsyncComponent(() => import('../components/TurnTracePanel.vue'))
const ImageLibrary = defineAsyncComponent(() => import('./ImageLibrary.vue'))
const LibraryWorkspace = defineAsyncComponent(() => import('./LibraryWorkspace.vue'))
const LiteratureWorkspace = defineAsyncComponent(() => import('./LiteratureWorkspace.vue'))
const CatalogWorkspace = defineAsyncComponent(() => import('./CatalogWorkspace.vue'))
const PapersWorkspace = defineAsyncComponent(() => import('./PapersWorkspace.vue'))
const ChatCatalogCard = defineAsyncComponent(() => import('../components/ChatCatalogCard.vue'))
const NBodyDemoPanel = defineAsyncComponent(() => import('../components/ChatNBodyCard.vue'))
const ProjectResources = defineAsyncComponent(() => import('./ProjectResources.vue'))
const ProjectOverview = defineAsyncComponent(() => import('./ProjectOverview.vue'))
const ProfileWorkspace = defineAsyncComponent(() => import('./ProfileWorkspace.vue'))
import LocalTitleStatus from '../components/LocalTitleStatus.vue'
import { request as apiRequest, safeLink, type TurnExtraOptions } from '../api'
import { computeApi, type ComputeStatus } from '../api/compute'
import { hierarchicalTripleDemo, N_BODY_DEMO } from '../compute-presets'
import { tablesApi } from '../api/tables'
import { knowledgeApi, originalContent } from '../api/knowledge'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import type { ArtifactPreviewItem } from '../components/ArtifactFileViewer.vue'
import { triggerBlobDownload } from '../api/papers'
const CitationFileViewer = defineAsyncComponent(() => import('../components/ArtifactFileViewer.vue'))
import { deleteConversationResultViews, readResultsPanelStates, saveResultsPanelStates } from '../conversation-panel-state'
import { useAppearance } from '../stores/appearance'
import { isActiveRunState, useAgentRuns, type LiveRunState } from '../stores/agentRuns'
import { BRAND } from '../i18n/brand'
import { useI18n } from '../stores/locale'
import AgentRunTimeline from '../components/AgentRunTimeline.vue'
import { artifactKind, primaryArtifact } from '../canvas-artifacts'
import ChatDeliverableCards from '../components/ChatDeliverableCards.vue'
import type { AgentRunSnapshot, ChatAttachment, ChatToolMode, KnowledgeCitation, LegacyTurnTimeline, LiteratureSaveReceipt, MemorySaveReceipt, Project, ResourceRef, SkillResolution, Snapshot, Turn } from '../types'

type Submission = {
  message: string
  files: ChatAttachment[]
  toolMode: ChatToolMode
  projectId: string
  extra?: TurnExtraOptions
}

const store = useWorkbench(), route = useRoute(), router = useRouter()
const agentRuns = useAgentRuns()
const catalogRevision = ref(0)
const models = useModels()
const attachments = useAttachments()
const projectsStore = useProjects()
const appearance = useAppearance()
const { bi, intlLocale } = useI18n()
const innerWorkspaceKey = computed(() => {
  if (route.path === '/extensions') return 'extensions'
  if (route.path === '/library' || route.path.startsWith('/library/')) return 'library'
  if (route.path === '/literature' || route.path.startsWith('/literature/')) return 'literature'
  if (route.path === '/catalogs' || route.path.startsWith('/catalogs/')) return `catalogs-${activeDomain.key}`
  if (route.path === '/images' || route.path.startsWith('/images/')) return 'images'
  if (route.path === '/papers' || route.path.startsWith('/papers/')) return 'papers'
  return 'workbench'
})
const innerHeaderInert = ref(false)
provide('astroagent.set-header-inert', (value: boolean) => {
  innerHeaderInert.value = value
})
const shellHeaderTitle = computed(() => {
  if (route.path === '/literature' || route.path.startsWith('/literature/')) return bi('个人文献库', 'Personal library')
  if (route.path === '/library' || route.path.startsWith('/library/')) return bi('公共图书馆', 'Shared library')
  if (route.path === '/catalogs' || route.path.startsWith('/catalogs/')) {
    return activeDomain.key === 'astronomy'
      ? bi('天文数据库', 'Astronomical Catalogs')
      : `${activeDomain.label || activeDomain.key}数据库`
  }
  if (route.path === '/extensions') return bi('扩展数据库', 'Extensions')
  if (route.path === '/images' || route.path.startsWith('/images/')) return bi('天文图像库', 'Astronomical Image Library')
  if (route.path === '/papers' || route.path.startsWith('/papers/')) return bi('论文协作', 'Paper Studio')
  return bi('本地科研工作台', 'Research Workbench')
})
const innerTransitionName = computed(() => (appearance.reducedMotion ? '' : 'ws-swap'))
watch(innerWorkspaceKey, (next, prev) => {
  innerHeaderInert.value = false
  if (prev && next !== prev && typeof document !== 'undefined') {
    document.documentElement.dataset.routeEntry = 'switch'
  }
})
const unarchiving = ref(false)
const dragDepth = ref(0)
const composing = ref(false)
const confirmSend = ref<InstanceType<typeof PreferenceConfirm>>()
const finder = ref<HTMLDialogElement>()
const term = ref('')
const matches = computed(() => [
  ...projectsStore.customProjects.map(p => ({ title: p.name, path: '/projects/' + p.id })),
  ...store.conversations.map(c => ({ title: c.title, path: '/conversations/' + c.id })),
].filter(x => x.title.toLowerCase().includes(term.value.trim().toLowerCase())).slice(0, 50))
const tableWarning = ref('')
const workbenchToast = ref('')
const copiedAnswerTurnId = ref('')
const copyAnswerError = ref('')
let copyAnswerTimer: ReturnType<typeof setTimeout> | undefined

async function copyAnswer(turn: Turn) {
  const text = turn.response?.answer
  if (!text) return
  copyAnswerError.value = ''
  if (copyAnswerTimer) clearTimeout(copyAnswerTimer)
  try {
    await navigator.clipboard.writeText(text)
    copiedAnswerTurnId.value = turn.turn_id
    copyAnswerTimer = setTimeout(() => {
      if (copiedAnswerTurnId.value === turn.turn_id) copiedAnswerTurnId.value = ''
    }, 2000)
  } catch {
    copyAnswerError.value = bi('复制未完成，请选中回复文字后手动复制。', 'Copy failed. Select and copy text manually.')
  }
}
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
const attachmentButton = ref<InstanceType<typeof AttachmentButton> | null>(null)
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
    '输入任何问题、天文检索或报告 / PPT 制作需求，或拖入数据文件…',
    'Ask anything, query astronomical data, create a report or deck, or drop files…',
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
  return ''
})
const editingTurn = ref<number | null>(null), draftBeforeEdit = ref('')
const sending = ref(false)
const failedSubmission = ref<Submission | null>(null)
const input = ref<HTMLTextAreaElement | null>(null)
const compactLayout = ref(false), sidebarCollapsed = ref(false)
watch(() => preferences.sidebar, mode => {
  sidebarCollapsed.value = mode === 'closed'
  if (mode === 'remember') {
    try { sidebarCollapsed.value = localStorage.getItem('astroagent.workspace.collapsed') === '1' } catch { /* Storage disabled. */ }
  }
}, { immediate: true })
watch(sidebarCollapsed, collapsed => {
  if (preferences.sidebar !== 'remember') return
  try { localStorage.setItem('astroagent.workspace.collapsed', collapsed ? '1' : '0') } catch { /* Storage disabled. */ }
})
const historyToggle = ref<HTMLButtonElement | null>(null)
const resultsToggle = ref<HTMLButtonElement | null>(null)
const resultsPanelStates = readResultsPanelStates()
const restoringResults = ref(true)
const conversationId = computed(() => typeof route.params.id === 'string' ? route.params.id : '')
const linkedConversationComputeTask = computed(() =>
  conversationId.value && route.query.result === 'compute' && typeof route.query.compute_task === 'string'
    ? route.query.compute_task : '',
)
const currentProject = computed(() => conversationId.value ? projectsStore.projectFor(conversationId.value) : null)
const effectiveProject = computed(() => {
  if (currentProject.value) return currentProject.value
  if (!conversationId.value && draftProjectId.value) {
    return projectsStore.customProjects.find(item => item.id === draftProjectId.value) || null
  }
  return null
})
const activeSpaceProjectId = computed(() => effectiveProject.value?.id || '')
const canvasMaximized = ref(false)
const resultPanel = ref<{ editing: boolean }>()
const resultFocusKind = ref<'turn' | 'canvas' | 'plan' | 'run' | 'diff' | 'workspace' | 'terminal' | 'compute' | 'plot' | 'tables' | 'files' | 'gaia' | 'vizier' | 'ads' | 'simbad'>('turn')
const resultFocusNonce = ref(0)
const resultFocusFileId = ref('')
const resultFocusBatchIndex = ref<number | null>(null)
const resultFocusRunId = ref('')
const resultFocusStepId = ref('')
const resultFocusArtifactId = ref('')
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
const MIN_RIGHT_SIDEBAR = 260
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
  const rightOpenMedium = !profileMode.value && store.panel === 'results' && vw >= 981 && vw < 1440
  const rightReserved = rightOpenDocked ? (rightSidebarWidth.value ?? Math.min(520, Math.max(400, Math.round(vw * 0.34)))) + 10 : rightOpenMedium ? MIN_RIGHT_SIDEBAR + 10 : 0
  const maxAllowed = Math.max(MIN_LEFT_SIDEBAR, Math.min(MAX_LEFT_SIDEBAR, vw - rightReserved - MIN_CENTER_CHAT - 30))
  return Math.round(Math.min(maxAllowed, Math.max(MIN_LEFT_SIDEBAR, raw)))
}

function clampRightSidebarWidth(raw: number): number {
  const vw = viewportWidth.value
  const leftVisible = !sidebarCollapsed.value && vw >= 981
  const leftReserved = leftVisible ? clampLeftSidebarWidth(leftSidebarWidth.value ?? DEFAULT_LEFT_SIDEBAR) + 10 : 0
  const maxAllowed = Math.max(MIN_RIGHT_SIDEBAR, vw - leftReserved - MIN_CENTER_CHAT - 30)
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

  let moved = false
  const onMove = (moveEvent: PointerEvent) => {
    const delta = moveEvent.clientX - startX
    if (!moved && Math.abs(delta) < 2) return
    moved = true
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
    if (moved) persistSidebarWidths()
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
  if (conversationId.value || sending.value || switchingProject.value) return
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
  if (!payload.startChat || conversationId.value) {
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
}, { immediate: true })
watch(() => store.panel, panel => {
  if (panel === 'results') resultsMounted.value = true
}, { immediate: true })
const currentModel = computed(() => models.modelFor(modelScope.value, conversationReady.value ? store.turns.at(-1)?.model : undefined))
const reasoningOptions = computed(() => {
  const labels: Record<ReasoningEffort, string> = {
    auto: bi('自动', 'Auto'), minimal: bi('极低', 'Minimal'), low: bi('低', 'Low'),
    medium: bi('中', 'Medium'), high: bi('高', 'High'),
    xhigh: bi('超高', 'Extra high'), max: bi('最高', 'Max'),
  }
  return (models.options.find(item => item.id === currentModel.value)?.reasoning_efforts ?? [])
    .map(value => ({ value, label: labels[value] }))
})
const currentReasoning = computed<ReasoningEffort | undefined>(() => {
  // Restore existing conversations from their actual run settings, not another chat's draft default.
  const latest = conversationId.value && conversationReady.value
    ? agentRuns.runsForConversation(conversationId.value)
      .map(run => run.snapshot)
      .filter(run => run.frozen_settings.some(setting => setting.key === 'reasoning_effort' && isReasoningEffort(setting.requested)))
      .sort((a, b) => b.created_at.localeCompare(a.created_at))[0]
    : undefined
  const previous = latest?.frozen_settings.find(setting => setting.key === 'reasoning_effort')?.requested
  return models.reasoningFor(modelScope.value, currentModel.value, isReasoningEffort(previous) ? previous : undefined)
})
function selectReasoning(value: ReasoningEffort) {
  models.selectReasoning(modelScope.value, currentModel.value, value)
}

const activeLiveRun = computed(() => {
  if (!conversationId.value || !conversationReady.value) return null
  return agentRuns.activeRunForConversation(conversationId.value)
})
const displayLiveRun = computed(() => {
  if (activeLiveRun.value) return activeLiveRun.value
  const cid = conversationId.value
  if (!cid || !conversationReady.value) return null
  const runs = agentRuns.runsForConversation(cid)
  const latest = runs.length ? runs[runs.length - 1] : null
  if (!latest) return null
  const tid = latest.snapshot.turn_id
  const requestId = latest.snapshot.client_request_id
  // A resumed run can finish before its conversation bundle is refreshed. Keep
  // the actual run visible until the corresponding saved turn is available.
  if (store.turns.some(turn =>
    (tid && turn.turn_id === tid) || (!tid && requestId && turn.client_request_id === requestId),
  )) return null
  return latest
})
const queuedRunCount = computed(() => {
  if (!conversationId.value || !conversationReady.value) return 0
  return agentRuns
    .runsForConversation(conversationId.value)
    .filter(r => r.snapshot.state === 'queued' && r.snapshot.id !== activeLiveRun.value?.snapshot.id)
    .length
})

const visiblePending = computed(() => {
  if (activeLiveRun.value) return null
  const pending = store.pendingTurn
  if (!pending || pending.conversationId !== conversationId.value || !conversationReady.value) return null
  const saved = store.turns.find(turn => turn.client_request_id === pending.requestId)
  return saved && saved.execution_status !== 'running' ? null : pending
})

const processingHere = computed(() => {
  if (activeLiveRun.value) return true
  if (store.pendingTurn) return !!visiblePending.value
  return store.turns.some(turn => turn.execution_status === 'running') || sending.value
})

function markVisibleReplyRead() {
  const id = conversationId.value
  if (!id || document.hidden || !conversationReady.value || mobileOverlayOpen.value) return
  void agentRuns.markConversationRead(id)
  const replyId = store.unreadReplies.get(id)
  if (!replyId) return
  if (store.turns.some(turn => turn.turn_id === replyId && turn.execution_status === 'completed')) {
    store.unreadReplies.delete(id)
  }
}

interface UnifiedTimelineEntry {
  key: string
  turn: Turn | null
  run: LiveRunState | null
  legacy: LegacyTurnTimeline | null
  isLive: boolean
  isActive: boolean
  timestamp: string
  userText: string
  userAttachments?: ChatAttachment[]
  answerText: string
  isStreamingAnswer: boolean
  modelChange: { from: string; to: string } | null
}

const turnAliasKeys = new Map<string, string>()
const runAliasKeys = new Map<string, string>()
const resumingRun = ref(false)
const resumingTurnId = ref('')

function stableEntryKey(turn: Turn | null, run: LiveRunState | null): string {
  const runId = run?.snapshot.id
  const turnId = turn?.turn_id
  const existing = (runId && runAliasKeys.get(runId))
    || (turnId && turnAliasKeys.get(turnId))
  if (existing) {
    if (runId) runAliasKeys.set(runId, existing)
    if (turnId) turnAliasKeys.set(turnId, existing)
    return existing
  }
  const reqId = turn?.client_request_id || run?.snapshot.client_request_id
  const key = reqId ? `req:${reqId}` : runId ? `run:${runId}` : `turn:${turnId || 'unknown'}`
  if (runId) runAliasKeys.set(runId, key)
  if (turnId) turnAliasKeys.set(turnId, key)
  return key
}

// Single unified timeline for persisted turns and active/settling runs so Vue keeps the
// exact same <article> / <UserMessage> / <AgentRunTimeline> DOM nodes across Stop, Continue,
// and Finish without unmounting or replaying entrance animations.
const unifiedTimeline = computed<UnifiedTimelineEntry[]>(() => {
  const cid = conversationId.value
  const live = displayLiveRun.value
  const active = activeLiveRun.value
  const activeReqIds = new Set<string>()
  const activeTurnIds = new Set<string>()
  if (visiblePending.value?.requestId) activeReqIds.add(visiblePending.value.requestId)
  if (live?.snapshot.client_request_id) activeReqIds.add(live.snapshot.client_request_id)
  if (live?.snapshot.turn_id) activeTurnIds.add(live.snapshot.turn_id)
  if (live && resumingTurnId.value) activeTurnIds.add(resumingTurnId.value)

  const turns = (activeReqIds.size || activeTurnIds.size || live)
    ? store.turns.filter(turn =>
      !activeReqIds.has(turn.client_request_id)
      && !activeTurnIds.has(turn.turn_id)
      && !(live && turn.execution_status === 'running'),
    )
    : store.turns

  let previous: string | undefined
  const items: UnifiedTimelineEntry[] = turns.map(turn => {
    const replied = turn.execution_status === 'completed' && !!turn.response
    const modelChange = replied && previous && turn.model && previous !== turn.model ? { from: previous, to: turn.model } : null
    if (replied) previous = turn.model || undefined
    const run = cid ? agentRuns.runForTurn(cid, turn.turn_id, turn.client_request_id) : null
    const legacy = cid && !run ? agentRuns.legacyForTurn(cid, turn.turn_id) : null
    return {
      key: stableEntryKey(turn, run),
      turn,
      run,
      legacy,
      isLive: false,
      isActive: false,
      timestamp: run?.snapshot.created_at || turn.received_at,
      userText: turn.message,
      userAttachments: turn.attachments,
      answerText: turn.response?.answer || '',
      isStreamingAnswer: false,
      modelChange,
    }
  })

  if (live) {
    const liveModel = live.snapshot.model || undefined
    const liveModelChange = previous && liveModel && previous !== liveModel
      ? { from: previous, to: liveModel }
      : null
    const isActive = Boolean(active && active.snapshot.id === live.snapshot.id)
    const answerText = live.draftAnswer || live.snapshot.answer_text || ''
    items.push({
      key: stableEntryKey(null, live),
      turn: null,
      run: live,
      legacy: null,
      isLive: true,
      isActive,
      timestamp: live.snapshot.created_at,
      userText: live.snapshot.goal,
      userAttachments: live.attachments,
      answerText,
      isStreamingAnswer: isActive && Boolean(answerText),
      modelChange: liveModelChange,
    })
  }

  return items
})
const pendingModelChange = computed(() => {
  const pending = visiblePending.value
  if (!pending?.model) return null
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
const attachmentDisabled = computed(() => sending.value || processingHere.value || store.creating || store.loading || !!store.disconnectedRequest)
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
  if (preferences.pasteFiles === 'off') return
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
const showWelcome = computed(() => conversationReady.value && !store.loading && !unifiedTimeline.value.length && !visiblePending.value && !resumingRun.value
  && (!conversationId.value || !!store.current) && !store.error)
function turnArtifact(turn: Turn) {
  const snapshot = agentRuns.runForTurn(turn.conversation_id, turn.turn_id, turn.client_request_id)?.snapshot
  return snapshot && ['succeeded', 'partial'].includes(snapshot.state)
    ? primaryArtifact(snapshot.artifacts) : undefined
}

const completedResults = computed(() => store.turns.filter(turn => {
  const response = turn.response
  return turnArtifact(turn) || (turn.execution_status === 'completed' && response && (
    response.results?.length || response.literature_results?.length
    || response.gaia_results?.length || response.vizier_results?.length
  ))
}))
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
function stopActiveRun() {
  const live = activeLiveRun.value
  if (live) {
    void agentRuns.cancelRun(live.snapshot.id)
    return
  }
  const running = visiblePending.value
  if (running) {
    void apiRequest('/api/v1/conversations/' + running.conversationId + '/streams/' + running.requestId + '/stop', 'POST')
      .catch(error => store.report(error))
  }
}

const resumableStoppedRun = computed(() => {
  const cid = conversationId.value
  if (!cid || activeLiveRun.value || visiblePending.value) return null
  const runs = agentRuns.runsForConversation(cid)
  const latest = runs.length ? runs[runs.length - 1] : null
  if (!latest) return null
  if (latest.snapshot.state !== 'cancelled' && latest.snapshot.state !== 'paused') return null
  const lastTurn = store.turns.length ? store.turns[store.turns.length - 1] : null
  if (lastTurn && latest.snapshot.turn_id && lastTurn.turn_id !== latest.snapshot.turn_id) return null
  return latest
})

async function continueStoppedRun() {
  const target = resumableStoppedRun.value
  const cid = conversationId.value
  if (!target || !cid || resumingRun.value) return
  const stoppedTurnId = target.snapshot.turn_id || ''
  const stoppedTurn = stoppedTurnId ? store.turns.find(t => t.turn_id === stoppedTurnId) : null
  if (stoppedTurn?.attachments?.length) {
    agentRuns.setRunAttachments(target.snapshot.id, stoppedTurn.attachments)
  }
  // Ensure the run inherits the exact DOM key of its stopped turn before transitioning to live.
  stableEntryKey(stoppedTurn || null, target)
  resumingRun.value = true
  resumingTurnId.value = stoppedTurnId
  try {
    const ok = await agentRuns.resumeRun(target.snapshot.id, snapshot => {
      void handleAgentRunFinished(snapshot)
    })
    if (ok && isActiveRunState(agentRuns.runsById[target.snapshot.id]?.snapshot.state)) {
      // The server rolls back the stopped turn and maintains the real revision.
      // Do not delete the local turn or decrement the revision speculatively:
      // a quickly finished resume, or a late bundle, may contain the new turn.
      store.invalidateConversation(cid)
      if (conversationId.value === cid && store.current?.id === cid) {
        await store.load(cid, true)
      }
    }
  } finally {
    resumingRun.value = false
    resumingTurnId.value = ''
  }
}

async function queueNextMessage() {
  const text = draft.value.trim()
  const cid = conversationId.value
  if (!text || !cid || sending.value) return
  draft.value = ''
  sending.value = true
  try {
    await agentRuns.startRun(
      cid,
      {
        message: text,
        client_request_id: crypto.randomUUID(),
        expected_revision: store.current?.revision,
        mode: 'agent',
        model: currentModel.value || undefined,
        reasoning_effort: currentReasoning.value,
        tool_mode: toolMode.value || undefined,
        knowledge_scope: 'auto',
        response_preferences: '',
      },
      snapshot => { void handleAgentRunFinished(snapshot) },
    )
    workbenchToast.value = bi('已加入当前会话队列，将在当前任务结束后自动开始。', 'Queued behind the active run.')
  } catch (err) {
    store.report(err)
  } finally {
    sending.value = false
  }
}

function openPlanInspector(payload: { runId: string }) {
  inspectedSnapshot.value = null
  resultFocusKind.value = 'plan'
  resultFocusRunId.value = payload.runId
  resultFocusStepId.value = ''
  resultFocusArtifactId.value = ''
  resultFocusNonce.value++
  rememberResults(true)
  store.panel = 'results'
}

const runDetailsDialog = ref<HTMLDialogElement | null>(null)
const runDetailsSelection = ref<{ conversationId: string; runId: string; stepId?: string; artifactId?: string; mode: 'run' | 'diff' } | null>(null)

async function openRunInspector(payload: { runId: string; stepId?: string }) {
  if (!conversationId.value) return
  runDetailsSelection.value = { conversationId: conversationId.value, runId: payload.runId, stepId: payload.stepId, mode: 'run' }
  await nextTick()
  if (runDetailsSelection.value?.runId === payload.runId && !runDetailsDialog.value?.open) runDetailsDialog.value?.showModal()
}
function closeRunDetails() { void closeDialogWithMotion(runDetailsDialog.value) }
function changeRunDetails(payload: { mode: 'run' | 'diff'; runId?: string; stepId?: string; artifactId?: string }) {
  if (!runDetailsSelection.value) return
  runDetailsSelection.value = { ...runDetailsSelection.value, ...payload, runId: payload.runId || runDetailsSelection.value.runId }
}
watch(() => route.path, () => {
  runDetailsDialog.value?.close()
  runDetailsSelection.value = null
})

function openRunWorkspace() {
  inspectedSnapshot.value = null
  resultFocusKind.value = 'workspace'
  resultFocusNonce.value++
  rememberResults(true)
  store.panel = 'results'
}

function openDiffInspector(payload: { runId: string; artifactId?: string; stepId?: string }) {
  inspectedSnapshot.value = null
  resultFocusKind.value = 'diff'
  resultFocusRunId.value = payload.runId
  resultFocusStepId.value = payload.stepId || ''
  resultFocusArtifactId.value = payload.artifactId || ''
  resultFocusNonce.value++
  rememberResults(true)
  store.panel = 'results'
}

function openDeliverableCanvas(payload: { runId: string; artifactId?: string; spotlightKey?: string }) {
  inspectedSnapshot.value = null
  resultFocusKind.value = 'canvas'
  resultFocusRunId.value = payload.runId
  resultFocusStepId.value = ''
  resultFocusArtifactId.value = payload.spotlightKey || payload.artifactId || ''
  resultFocusNonce.value++
  rememberResults(true)
  store.panel = 'results'
}

async function handleAgentRunFinished(snapshot: AgentRunSnapshot) {
  // Invalidate the originating chat even if another chat is now selected.
  store.invalidateConversation(snapshot.conversation_id)
  try {
    if (conversationId.value === snapshot.conversation_id) {
      const currentLive = agentRuns.runsById[snapshot.id]
      if (currentLive && isActiveRunState(currentLive.snapshot.state)) return
      await store.load(snapshot.conversation_id, true)
      if (conversationId.value === snapshot.conversation_id && store.current?.id === snapshot.conversation_id) {
        markVisibleReplyRead()
        if (!snapshot.turn_id && snapshot.state === 'failed' && snapshot.error_message) {
          agentRuns.error = snapshot.error_message
        }
      }
    }
  } finally {
    agentRuns.markSettled(snapshot.id)
  }
  const changes = snapshot.steps.filter(step => step.status === 'completed').map(step => step.action)
  if (changes.some(action => /^system_(project_|conversation_|workspace_copy|dataset_to_project|simulation_to_project|literature_to_project|edition_to_project|snapshot_|catalog_copy)/.test(action))) {
    projectsStore.invalidateProject()
    void projectsStore.load(true).catch(error => store.report(error))
    if (projectsStore.archivedLoaded) void projectsStore.loadArchived(true).catch(error => store.report(error))
  }
  if (changes.includes('system_conversation_archive')) void store.refreshArchived().catch(error => store.report(error))
  if (changes.includes('system_memory_update') || changes.includes('system_remember')) {
    const { useMemory } = await import('../stores/memory')
    await useMemory().loadSummary()
  }
  void store.refreshList().catch(error => store.report(error))
}

function onWorkbenchKeydown(event: KeyboardEvent) {
  if (canvasMaximized.value && event.key === 'Escape') {
    if (!event.defaultPrevented && !document.querySelector('dialog[open], :popover-open')) {
      event.preventDefault()
      canvasMaximized.value = false
    }
    return
  }
  const running = activeLiveRun.value || visiblePending.value
  if (running && !event.defaultPrevented && !event.repeat && !event.isComposing && !composing.value
    && !mobileOverlayOpen.value && !document.querySelector('dialog[open], :popover-open')
    && keyCombination(event) === preferences.stopKey) {
    event.preventDefault()
    stopActiveRun()
    return
  }
  if (event.key === 'Escape') {
    if (!mobileOverlayOpen.value || document.querySelector('dialog[open]')) return
    event.preventDefault()
    dismissMobileOverlay()
    return
  }
  if (!needsChatRuntime.value || event.defaultPrevented || event.repeat || event.isComposing || composing.value
    || event.getModifierState?.('AltGraph') || document.querySelector('dialog[open], :popover-open')) return
  const target = event.target
  if (target instanceof HTMLElement && (target.isContentEditable || target.closest('input, textarea, select'))
    && !((event.altKey || event.ctrlKey || event.metaKey) && target === input.value)) return

  const key = keyCombination(event)
  if (key === preferences.settingsKey) {
    void router.push('/settings')
  } else if (key === preferences.projectKey && !sending.value) {
    void composerCreateProjectDialog.value?.open()
  } else if (key === preferences.searchKey) {
    term.value = ''
    finder.value?.showModal()
  } else if (key === preferences.focusKey && input.value && !input.value.disabled) {
    input.value.focus()
  } else if (key === preferences.sidebarKey) {
    toggleHistory()
  } else if (key === preferences.resultsKey) {
    toggleResults()
  } else if (key === preferences.newChatKey && !attachmentDisabled.value && !switchingProject.value) {
    void create()
  } else if (key === preferences.uploadKey && !attachmentDisabled.value && !switchingProject.value) {
    attachmentButton.value?.pickFile()
  } else if (key === preferences.sourcesKey && activeSpaceProjectId.value && !attachmentDisabled.value && !switchingProject.value) {
    composerContext.value?.openSources()
  } else if (key === preferences.topKey && chatScroll.value && !showStarters.value) {
    chatScroll.value.scrollTop = 0
  } else if (key === preferences.bottomKey && !showStarters.value) {
    scrollChatToBottom()
  } else {
    return
  }
  event.preventDefault()
}
watch([conversationId, () => store.panel, () => route.path], () => { canvasMaximized.value = false })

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
  // A deliberate click on a specific answer keeps the one-result shortcut;
  // automatic opening of the whole canvas instead uses the source index.
  const explicitTurn = turnId && focusKind === 'turn' ? store.turns.find(turn => turn.turn_id === turnId) : undefined
  const res = explicitTurn?.response
  const families = (['gaia', 'vizier', 'ads', 'simbad'] as const).filter(kind =>
    kind === 'gaia' ? res?.gaia_results?.length : kind === 'vizier' ? res?.vizier_results?.length
      : kind === 'ads' ? res?.literature_results?.length : res?.results?.length,
  )
  resultFocusKind.value = explicitTurn && !turnArtifact(explicitTurn) && families.length === 1 ? families[0]! : focusKind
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
    if (source.name === 'Web') {
      let host: string
      try {
        host = new URL(source.url).hostname.replace(/^www\./, '') || 'Web'
      } catch {
        host = 'Web'
      }
      const titleText = ((source as { title?: string | null }).title || '').trim()
      return {
        url: source.url,
        safeUrl,
        provider: 'Web',
        badge: host,
        label: titleText ? titleText.slice(0, 42) : host,
        title: titleText || source.url,
        code: host,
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
  if (providers.length === 1 && providers[0] === 'ADS') return bi(`来源 · ${items.length} 篇 ADS`, `Sources · ${items.length} ADS`)
  if (providers.length === 1 && providers[0] === 'Web') return bi(`联网来源 · ${items.length} 条网页`, `Web Sources · ${items.length}`)
  if (providers.length === 1) return bi(`来源 · ${items.length} 条 ${providers[0]}`, `Sources · ${items.length} ${providers[0]}`)
  return bi(`来源 · ${items.length} 条`, `Sources · ${items.length}`)
}
function handleTraceJump(turnId: string, target: { type: string; batchIndex?: number; receiptId?: string; projectId?: string; catalogId?: string; catalogVersion?: string; paperId?: string; stepId?: string }) {
  if (target.type === 'run') {
    const linked = conversationId.value ? agentRuns.runForTurn(conversationId.value, turnId) : null
    const candidates = conversationId.value && target.stepId
      ? agentRuns.runsForConversation(conversationId.value).filter(item => item.snapshot.steps.some(step => step.id === target.stepId))
      : []
    const fallback = candidates.length === 1 ? candidates[0] : null
    const runId = linked?.snapshot.id || fallback?.snapshot.id || ''
    if (runId) {
      openRunInspector({ runId, stepId: target.stepId })
      return
    }
  }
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
watch([conversationId, () => store.unreadReplies.get(conversationId.value), () => store.turns, mobileOverlayOpen],
  markVisibleReplyRead, { flush: 'post' })
watch(visiblePending, async active => {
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
  const fresh = completedResults.value.filter(turn => !knownResults.has(turn.turn_id)).at(-1)
  for (const turn of completedResults.value) knownResults.add(turn.turn_id)
  if (!fresh || fresh.turn_id !== store.turns.at(-1)?.turn_id || compactLayout.value || inspectedSnapshot.value || canvasMaximized.value
    || preferences.rightPanel === 'closed' || resultsPanelStates.get(store.current.id) === false
    || (store.panel === 'results' && resultPanel.value?.editing)) return
  const art = turnArtifact(fresh)
  store.selectedTurnId = fresh.turn_id
  if (art) {
    openDeliverableCanvas({ runId: art.run_id, spotlightKey: `${artifactKind(art)}:${art.id}` })
    return
  }
  resultFocusKind.value = 'turn'
  resultFocusBatchIndex.value = null
  resultFocusNonce.value++
  revealResultsAutomatically()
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
  const form = input.value?.form
  if (!form || document.documentElement.dataset.motion === 'reduced'
    || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  if (visible && previous === false) {
    await nextTick()
    if (!form.isConnected || !form.animate) return
    form.animate(
      [
        { opacity: 0, transform: 'translate3d(0, 22px, 0) scale(0.992)' },
        { opacity: 1, transform: 'none' },
      ],
      { duration: 600, delay: 340, easing: 'cubic-bezier(0.16, 1, 0.3, 1)', fill: 'backwards' },
    )
    return
  }
  if (visible || !previous || !sending.value) return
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
  if (activeLiveRun.value && draft.value.trim()) {
    const text = draft.value.trim()
    draft.value = ''
    void agentRuns.supplementRun(activeLiveRun.value.snapshot.id, text)
    return
  }
  if (!canSend.value || preparingConversation) return
  const defaultAttachmentPrompt =
    attachedFiles.value.length > 0 && attachedFiles.value.every(item => item.media_type.startsWith('image/'))
      ? '请查看并分析这张图片。'
      : '请阅读附件并概括要点。'
  const extra: TurnExtraOptions = {}
  const guidance = responsePreferences()
  if (guidance) extra.response_preferences = guidance
  if (activeSpaceProjectId.value) {
    extra.knowledge_scope = selectedDocIds.value.length ? 'selected' : preferences.retrieval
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

const userScrolledUp = ref(false)
const hasNewStreamUpdates = ref(false)
let lastProgrammaticScrollAt = 0

function jumpToLatestStream() {
  userScrolledUp.value = false
  hasNewStreamUpdates.value = false
  const el = chatScroll.value
  if (!el) return
  lastProgrammaticScrollAt = performance.now()
  el.scrollTo({
    top: el.scrollHeight,
    behavior: appearance.reducedMotion ? 'auto' : 'smooth',
  })
}

function handleChatScroll() {
  const el = chatScroll.value
  if (!el) return
  const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
  if (distFromBottom <= 80) {
    userScrolledUp.value = false
    hasNewStreamUpdates.value = false
  } else if (distFromBottom > 140 && performance.now() - lastProgrammaticScrollAt > 140) {
    userScrolledUp.value = true
  }
  if (!store.hasMoreBefore || store.loadingOlder || store.loading) return
  if (el.scrollTop < 120) {
    void handleLoadOlderTurns()
  }
}

function turnCitations(turn: Turn): KnowledgeCitation[] {
  return turn.context?.knowledge_citations || []
}

const citationDialog = ref<HTMLDialogElement | null>(null)
const citationSelection = ref<KnowledgeCitation | null>(null)
const citationFileItems = ref<ArtifactPreviewItem[]>([])

async function openCitationPreview(citation: KnowledgeCitation) {
  const pid = citation.project_id || activeSpaceProjectId.value || (conversationId.value ? projectsStore.memberships[conversationId.value] : '')
  if (!pid || !citation.document_id || !citation.version_id) return
  citationSelection.value = citation
  let source: Promise<Blob> | undefined
  const load = () => source ||= (async () => {
    const detail = await knowledgeApi.detail(pid, citation.document_id)
    const version = detail.versions.find(item => item.id === citation.version_id)
    if (!version?.content_available) throw new Error(bi('此版本原文件不可用。', 'The original file for this version is unavailable.'))
    return originalContent(pid, citation.document_id, version)
  })()
  const name = citation.filename || citation.title || 'document'
  citationFileItems.value = [{
    id: citation.version_id + ':' + citation.unit_id,
    name,
    subtitle: citation.locator,
    category: /\.pdf$/i.test(name) || citation.page ? 'pdf' : 'text',
    initialPage: citation.page || undefined,
    loadBlob: load,
    onDownload: async () => {
      try { triggerBlobDownload(await load(), name) }
      catch (err) { tableWarning.value = err instanceof Error ? err.message : bi('无法获取原文件。', 'Could not retrieve the original file.') }
    },
  }]
  await nextTick()
  if (citationDialog.value && !citationDialog.value.open) citationDialog.value.showModal()
}

function clearCitationPreview() {
  citationSelection.value = null
  citationFileItems.value = []
}

async function submit(submission: Submission, fromComposer: boolean) {
  const sourceScope = modelScope.value
  const selectedModel = currentModel.value
  const selectedReasoning = currentReasoning.value
  sending.value = true
  failedSubmission.value = null
  try {
    const files = submission.files.length > 0
    if (files && preferences.filePolicy === '禁止') {
      tableWarning.value = bi('已禁止发送附件，请先移除附件。','Remove attachments before sending.')
      return
    }
    if ((files && preferences.filePolicy === '每次确认') || preferences.externalConfirm === 'on') {
      const path = route.fullPath
      const approved = await confirmSend.value?.ask(files
        ? bi('发送消息和附件给所选模型？本轮可能使用外部服务。','Send attachments to the model? External services may be used.')
        : bi('发送本轮消息并允许按需查询外部数据库？','Send this message and allow external queries if needed?'))
      if (!approved || path !== route.fullPath || sourceScope !== modelScope.value) return
    }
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
      models.rememberReasoning(id, selectedReasoning)
      attachments.move(sourceScope, id)
      await router.push(`/conversations/${id}`)
      if (conversationId.value === id) draftProjectId.value = ''
    }
    const destination = `/conversations/${id}`
    if (route.path !== destination || store.current?.id !== id) return
    if (submission.files.length) {
      await syncChatTableAttachments(id, submission.files)
    }
    if (route.path !== destination || store.current?.id !== id) return
    if (fromComposer) clearSubmittedDraft(id)
    models.select(id, selectedModel)
    models.rememberReasoning(id, selectedReasoning)
    if (preferences.rememberModel === 'on' && !submission.projectId) models.select('draft', selectedModel)
    try {
      await agentRuns.startRun(
        id,
        {
          message: submission.message,
          client_request_id: crypto.randomUUID(),
          expected_revision: store.current?.revision,
          mode: 'agent',
          attachments: submission.files,
          model: selectedModel || undefined,
          reasoning_effort: selectedReasoning,
          tool_mode: submission.toolMode || undefined,
          knowledge_scope: submission.extra?.knowledge_scope ?? 'auto',
          knowledge_document_ids: submission.extra?.knowledge_document_ids,
          knowledge_version_ids: submission.extra?.knowledge_version_ids,
          memory_scope: submission.extra?.memory_scope,
          resource_refs: submission.extra?.resource_refs,
          response_preferences: submission.extra?.response_preferences ?? '',
        },
        snapshot => { void handleAgentRunFinished(snapshot) },
      )
      await nextTick()
      if (route.path === destination && store.current?.id === id) jumpToLatestStream()
    } catch (err) {
      if (route.path === destination && store.current?.id === id) {
        store.report(err)
        failedSubmission.value = submission
      }
    }
    if (route.path !== destination || store.current?.id !== id) return
    void nextTick(() => input.value?.focus())
  } finally { sending.value = false }
}
function keydown(event: KeyboardEvent) {
  if (event.isComposing || composing.value || event.repeat || event.getModifierState?.('AltGraph')) return
  const key = keyCombination(event)
  if (key !== preferences.sendKey && !(preferences.sendKey === 'Ctrl+Enter' && key === 'Meta+Enter')) return
  event.preventDefault()
  void send()
}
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
  if (processingHere.value || store.creating || store.loading || sending.value || store.disconnectedRequest) return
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
  turnAliasKeys.clear()
  runAliasKeys.clear()
  resumingTurnId.value = ''
  dragDepth.value = 0; editingTurn.value = null; draftBeforeEdit.value = ''; inspectedSnapshot.value = null
  failedSubmission.value = null
  expandedSourceTurns.value = {}
  resultFocusKind.value = 'turn'
  resultFocusRunId.value = ''
  resultFocusStepId.value = ''
  resultFocusArtifactId.value = ''
  userScrolledUp.value = false
  hasNewStreamUpdates.value = false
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
    void agentRuns.hydrateConversation(id, snapshot => { void handleAgentRunFinished(snapshot) })
    if (revision !== restoreRevision) return
    if (store.current?.id === id) {
      if (linkedConversationComputeTask.value) {
        // The explicit handoff, not saved panel preferences, owns opening this link.
        store.panel = resultComputeTaskId.value === linkedConversationComputeTask.value ? 'results' : 'chat'
      } else if (isCompactNow) {
        store.panel = 'chat'
      } else {
        const open = preferences.rightPanel === 'remember'
          ? resultsPanelStates.get(id) ?? (completedResults.value.length > 0)
          : preferences.rightPanel === 'open'
        store.panel = open ? 'results' : 'chat'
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
  if (linkedConversationComputeTask.value) {
    // Resolve a conversation's membership before opening its compute result.
    // Never pin the personal-space fallback or accept a query-string project override.
    const targetPath = route.fullPath
    try {
      await projectsStore.load()
    } catch (error) {
      if (route.fullPath === targetPath) store.report(error)
      return
    }
    if (route.fullPath !== targetPath || !projectsStore.loaded) return
    inspectedSnapshot.value = null
    resultProjectId.value = ''
    resultProjectScoped.value = false
    resultFocusKind.value = 'compute'
    resultComputeTaskId.value = requestedComputeTask
    resultFocusNonce.value++
    rememberResults(true)
    store.panel = 'results'
    // Keep the resource locator on reload instead of relying on local canvas history.
    return
  }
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
      ? `请基于第 ${matched.revision} 轮的 Gaia 查询结果绘制科研图形：`
      : '请基于刚才的 Gaia 查询结果绘制科研图形：'
    void nextTick(() => input.value?.focus())
  } else if (requestedPlotSnapshot && !draft.value.trim()) {
    draft.value = '请基于当前项目快照的 Gaia 查询结果绘制科研图形：'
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
watch(
  [() => visiblePending.value?.streamedText, () => activeLiveRun.value?.draftAnswer, () => activeLiveRun.value?.lastSeq],
  ([legacyText, liveText, liveSeq]) => {
    if (!legacyText && !liveText && !liveSeq) return
    if (userScrolledUp.value) {
      hasNewStreamUpdates.value = true
      return
    }
    if (preferences.follow === 'off' || streamScrollFrame) return
    streamScrollFrame = requestAnimationFrame(() => {
      streamScrollFrame = 0
      const el = chatScroll.value
      if (!el || userScrolledUp.value) return
      lastProgrammaticScrollAt = performance.now()
      el.scrollTop = el.scrollHeight
    })
  },
)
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
  markVisibleReplyRead()
  document.addEventListener('visibilitychange', markVisibleReplyRead)
  window.addEventListener('keydown', onWorkbenchKeydown)
  resizeComposer()
})
const needsSidebarData = computed(() => !!overviewId.value || route.path === '/workbench' || route.path === '/profile' || route.path.startsWith('/conversations/'))
const needsChatRuntime = computed(() => route.path === '/workbench' || route.path.startsWith('/conversations/'))
watch(needsSidebarData, async active => {
  if (!active) return
  try {
    await Promise.all([store.refreshList(), projectsStore.load(), agentRuns.refreshSummaries()])
    const days = Number(localStorage.getItem('astroagent.archive.days'))
    if ([30, 90, 180, 365].includes(days) && projectsStore.loaded) {
      const pinned = new Set(readPinnedConversations())
      const cutoff = Date.now() - days * 86400000
      const candidates = store.conversations.filter(c => Date.parse(c.updated_at) < cutoff
        && !projectsStore.memberships[c.id] && !pinned.has(c.id))
      for (const c of candidates) {
        if (store.pending || !needsSidebarData.value || Number(localStorage.getItem('astroagent.archive.days')) !== days) break
        const activity = agentRuns.conversationActivity(c.id)
        if (activity === 'running' || activity === 'waiting_approval' || activity === 'waiting_input') continue
        if (c.id !== route.params.id && c.id !== store.current?.id && !store.unreadReplies.has(c.id)) await store.archiveConversation(c.id)
      }
    }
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
  document.removeEventListener('visibilitychange', markVisibleReplyRead)
  if (copyAnswerTimer) clearTimeout(copyAnswerTimer)
  window.removeEventListener('keydown', onWorkbenchKeydown)
})
</script>

<template>
  <div class="workbench-shell-root" :class="{ 'workbench-overlay-open': mobileOverlayOpen }">
    <InteractionHints />
    <StatusNotice v-model:message="tableWarning" tone="warning" />
    <StatusNotice v-model:message="agentRuns.error" />
    <StatusNotice v-model:message="copyAnswerError" />
    <SuccessToast v-model:message="workbenchToast" />
    <DomainBanner v-if="route.path === '/catalogs' || route.path.startsWith('/catalogs/')" @installed="catalogRevision++" />
    <WorkspaceHeader :title="shellHeaderTitle" :inert="innerHeaderInert || mobileOverlayOpen" />
    <Transition :name="innerTransitionName" mode="out-in">
      <LibraryWorkspace v-if="innerWorkspaceKey === 'library'" key="library" />
      <LiteratureWorkspace v-else-if="route.path === '/literature' || route.path.startsWith('/literature/')" key="literature" />
      <CatalogWorkspace
        v-else-if="route.path === '/catalogs' || route.path.startsWith('/catalogs/')"
        :key="'catalogs-' + activeDomain.key + '-' + catalogRevision"
      />
      <ExtensionWorkspace v-else-if="route.path === '/extensions'" key="extensions" />
      <ImageLibrary v-else-if="route.path === '/images' || route.path.startsWith('/images/')" key="images" />
      <PapersWorkspace v-else-if="route.path === '/papers' || route.path.startsWith('/papers/')" key="papers" />
      <div v-else key="workbench" class="workbench workspace-panes primary-workspace conversation-layout" :style="workbenchResizeStyle" :data-panel="profileMode ? (store.panel === 'history' ? 'history' : 'chat') : store.panel" :data-sidebar-collapsed="sidebarCollapsed" :data-results-open="!profileMode && store.panel==='results'" :data-results-restoring="restoringResults" :data-resizing="resizingSide || undefined">
    <div
      v-if="mobileOverlayOpen"
      class="mobile-sheet-scrim"
      aria-hidden="true"
      @click="dismissMobileOverlay"
    />
    <ConversationSidebar
      id="conversation-history"
      :active-project-id="overviewId || activeSpaceProjectId"
      :inert="!historyVisible || canvasMaximized"
      :aria-hidden="!historyVisible"
      @create="create"
      @close="closeMobileHistory"
      @removed="afterRemoval"
      @select-project="selectSidebarProject"
      @manage-project="(id, tab) => openProjectManager(id, tab)"
      @project-deleted="onProjectDeleted"
    />
    <div
      v-if="!compactLayout && !sidebarCollapsed && !canvasMaximized"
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
    <main class="chat-panel" :inert="mobileOverlayOpen || canvasMaximized" :aria-hidden="mobileOverlayOpen">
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
        <LocalTitleStatus v-if="!profileMode && !overviewId" silent :conversation-id="conversationId" :has-message="!!store.turns.length || !!visiblePending" :submitting="!!visiblePending" />
        <button
          v-if="!profileMode"
          type="button"
          class="chat-toolbar-button mobile-quick-new"
          :disabled="store.creationBlocked"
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
          :aria-label="bi('打开科研画布', 'Open Research Canvas')"
          :title="bi('打开科研画布', 'Open Research Canvas')"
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
      <WorkbenchStarterHeading v-if="showStarters" />
      <div v-show="!showStarters" ref="chatScroll" class="chat-scroll" :class="{ 'wrap-code': preferences.wrapCode === 'on' }" :aria-busy="store.loading" aria-live="polite" @scroll.passive="handleChatScroll">
        <div v-if="store.hasMoreBefore && store.turns.length" class="load-older-bar">
          <button type="button" class="load-older-btn" :disabled="store.loadingOlder" @click="handleLoadOlderTurns">
            {{ store.loadingOlder ? bi('正在加载更早记录…', 'Loading earlier turns…') : bi(`加载更早记录（已显示 ${store.turns.length} / ${store.totalTurns} 轮）`, `Load earlier turns (${store.turns.length} / ${store.totalTurns})`) }}
          </button>
        </div>
        <div v-if="store.loading && !unifiedTimeline.length" class="conversation-loading" role="status">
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
        <template v-for="entry in unifiedTimeline" :key="entry.key">
          <ModelChangeNotice v-if="entry.modelChange" :from="models.labelFor(entry.modelChange.from)" :to="models.labelFor(entry.modelChange.to)" />
          <article class="turn" :class="{ 'selected-turn': entry.turn && store.selectedTurnId === entry.turn.turn_id }">
            <div class="turn-label">
              <time class="ui-pill ui-pill-mono" :datetime="entry.timestamp">{{ localDate(entry.timestamp, intlLocale, true) }}</time>
            </div>
            <UserMessage
              :text="entry.userText"
              :attachments="entry.userAttachments"
              :disabled="entry.isLive || attachmentDisabled"
              @edit="entry.turn && editQuestion($event, entry.turn.revision, entry.turn.conversation_id)"
            />
            <div class="answer" :class="{ 'pending-answer': entry.isLive }">
              <div class="answer-label">
                <span class="mini-star" :class="{ 'is-thinking': entry.isActive }" aria-hidden="true">✳</span>
                <b>{{ BRAND.productNameEn }}</b>
                <span v-if="entry.turn?.response && entry.turn.response.status !== 'success'" class="tag" :class="entry.turn.response.status">{{ entry.turn.response.status === 'partial' ? bi('部分完成', 'Partial') : bi('查询未成功', 'Failed') }}</span>
              </div>
              <p v-if="entry.turn && turnSkillResolution(entry.turn)?.clarification_note && turnSkillResolution(entry.turn)?.selection_mode !== 'ambiguous'" class="turn-skill-note">
                {{ turnSkillResolution(entry.turn)!.clarification_note }}
              </p>
              <AgentRunTimeline
                v-if="entry.run || entry.legacy"
                :run="entry.run?.snapshot"
                :legacy="entry.legacy"
                :status-label="entry.isActive ? entry.run?.statusLabel : ''"
                :reconnecting="entry.isActive ? entry.run?.reconnecting : false"
                :default-open="false"
                :has-answer="Boolean(entry.answerText)"
                :answer-text="entry.answerText"
                @inspect-plan="openPlanInspector"
                @inspect-run="openRunInspector"
                @open-workspace="openRunWorkspace"
                @inspect-diff="openDiffInspector"
              />
              <p v-if="entry.turn && entry.turn.execution_status==='running'" class="thinking-status"><span class="thinking-shimmer-text">{{ bi('正在处理中，可稍候重新进入会话查看最新结果，系统不会自动重发请求。', 'Processing in background. Reopen this conversation later for updated results; requests do not auto-retry.') }}</span></p>
              <ConversationErrorNotice
                v-if="entry.turn?.error && entry.turn.error.code !== 'generation_stopped'"
                inline
                :message="entry.turn.error.message"
                :code="entry.turn.error.code"
                :announce="entry.turn.turn_id === failedTurnId"
                :can-retry="entry.turn.turn_id === failedTurnId && retryAvailable"
                :busy="!submissionReady"
                @retry="retry"
              />
              <div v-if="entry.answerText" class="streaming-answer-wrap">
                <MarkdownAnswer class="answer-text" :text="entry.answerText" :streaming="entry.isStreamingAnswer" />
                <span v-if="entry.isStreamingAnswer" class="streaming-caret" aria-hidden="true" />
              </div>
              <ChatDeliverableCards
                v-if="entry.run?.snapshot.artifacts?.length && !entry.isActive"
                :artifacts="entry.run.snapshot.artifacts"
                :goal="[entry.userText, ...(entry.run.snapshot.constraints || [])].join('\n')"
                :run-id="entry.run.snapshot.id"
                @open-canvas="openDeliverableCanvas"
              />
              <template v-if="entry.turn">
                <div v-if="entry.turn.context?.knowledge_evidence_status === 'insufficient_evidence'" class="turn-evidence-banner" role="status">
                  {{ bi('所选项目资料中未检索到足够直接证据，回答未用文档概览冒充依据。', 'Insufficient direct evidence found in the selected project sources.') }}
                </div>
                <div v-if="turnCitations(entry.turn).length" class="turn-citations-strip">
                  <button
                    v-for="(cite, cidx) in turnCitations(entry.turn)"
                    :key="`${cite.document_id}:${cite.unit_id || cidx}`"
                    type="button"
                    class="turn-citation-chip"
                    :class="{ 'is-stale': cite.stale }"
                    :title="cite.excerpt || cite.locator"
                    @click="openCitationPreview(cite)"
                  >
                    <span>{{ cite.filename || cite.document_id.slice(0, 8) }}</span>
                    <small v-if="cite.page">p.{{ cite.page }}</small>
                    <small v-else-if="cite.line_start">L{{ cite.line_start }}<template v-if="cite.line_end && cite.line_end > cite.line_start">-{{ cite.line_end }}</template></small>
                    <small v-else-if="cite.locator">{{ cite.locator }}</small>
                    <em v-if="cite.stale">{{ bi('旧版', 'Stale') }}</em>
                  </button>
                </div>
                <ChatCatalogCard
                  v-for="(card, index) in visibleChatCatalogCards(entry.turn.response?.catalog_actions)"
                  :key="`${entry.turn.turn_id}-catalog-${index}`"
                  :card="card"
                  :initial-open="entry.turn.turn_id === store.turns.at(-1)?.turn_id"
                  :project-id="resourceScope"
                  :conversation-id="conversationId"
                  :turn-attachments="entry.turn.attachments"
                  @copied="payload => {
                    if (payload.conversationId && payload.conversationId !== conversationId) {
                      void router.push({ path: `/conversations/${payload.conversationId}`, query: { project: optionalProject(payload.projectId) || undefined, result: 'tables', table_dataset: payload.datasetId } })
                    } else {
                      handleOpenToolResult({ kind: 'tables', projectId: payload.projectId, datasetId: payload.datasetId })
                    }
                  }"
                />
                <LiteratureReceiptCard
                  v-for="receipt in turnReceipts(entry.turn)"
                  :key="receipt.receipt_id"
                  :receipt="receipt"
                />
                <MemoryReceiptCard
                  v-for="receipt in turnMemoryReceipts(entry.turn)"
                  :key="receipt.receipt_id"
                  :receipt="receipt"
                />
                <ConversationErrorNotice v-for="warning in entry.turn.response?.warnings || []" :key="`${warning.code}:${warning.message}`" inline :message="warning.message" :code="warning.code" advisory />
                <div
                  v-if="Boolean(entry.turn.response?.answer) || turnSourceItems(entry.turn).length > 0"
                  class="turn-footer-group"
                >
                  <div class="turn-footer-actions">
                    <button
                      v-if="entry.turn.response?.answer"
                      type="button"
                      class="answer-copy-btn"
                      :class="{ 'is-copied': copiedAnswerTurnId === entry.turn.turn_id }"
                      :aria-label="copiedAnswerTurnId === entry.turn.turn_id ? bi('已复制', 'Copied') : bi('复制回复', 'Copy reply')"
                      :title="copiedAnswerTurnId === entry.turn.turn_id ? bi('已复制', 'Copied') : bi('复制回复', 'Copy reply')"
                      @click="copyAnswer(entry.turn)"
                    >
                      <svg v-if="copiedAnswerTurnId === entry.turn.turn_id" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 13l4 4L19 7" /></svg>
                      <svg v-else viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="3" /><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" /></svg>
                    </button>
                    <span v-if="copiedAnswerTurnId === entry.turn.turn_id" class="message-action-feedback" role="status">{{ bi('已复制', 'Copied') }}</span>
                    <button
                      v-if="entry.turn.response?.results?.length
                        || entry.turn.response?.literature_results?.length
                        || entry.turn.response?.gaia_results?.length
                        || entry.turn.response?.vizier_results?.length"
                      type="button"
                      class="view-results"
                      :aria-label="bi('在科研画布查看结果', 'Inspect results in Research Canvas')"
                      :title="bi('在科研画布查看结果', 'Inspect results in Research Canvas')"
                      @click="openResults(entry.turn.turn_id)"
                    >
                      <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2.5" /><path d="M15 4v16" /></svg>
                      <span>{{ bi('科研画布', 'Canvas') }}</span>
                    </button>
                    <template v-if="turnSourceItems(entry.turn).length === 1">
                      <a
                        v-if="turnSourceItems(entry.turn)[0]!.safeUrl"
                        class="turn-source-pill"
                        :href="turnSourceItems(entry.turn)[0]!.safeUrl!"
                        :title="turnSourceItems(entry.turn)[0]!.title"
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        <span>{{ turnSourceItems(entry.turn)[0]!.badge }}</span>
                        <span v-if="turnSourceItems(entry.turn)[0]!.label !== turnSourceItems(entry.turn)[0]!.badge">· {{ turnSourceItems(entry.turn)[0]!.label }}</span>
                        <span aria-hidden="true">↗</span>
                      </a>
                      <span v-else class="turn-source-pill">{{ turnSourceItems(entry.turn)[0]!.url }}</span>
                    </template>
                    <button
                      v-else-if="turnSourceItems(entry.turn).length > 1"
                      type="button"
                      class="turn-source-toggle"
                      :aria-expanded="Boolean(expandedSourceTurns[entry.turn.turn_id])"
                      @click="toggleTurnSources(entry.turn.turn_id)"
                    >
                      <span>{{ turnSourceSummary(turnSourceItems(entry.turn)) }}</span>
                      <svg class="turn-source-chevron" :class="{ 'is-open': expandedSourceTurns[entry.turn.turn_id] }" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
                    </button>
                  </div>
                  <Transition :name="appearance.reducedMotion ? '' : 'source-reveal'">
                  <ul v-if="turnSourceItems(entry.turn).length > 1 && expandedSourceTurns[entry.turn.turn_id]" class="turn-source-list">
                    <li v-for="item in turnSourceItems(entry.turn)" :key="item.url" class="turn-source-row">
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
                  v-if="entry.turn.error?.code !== 'generation_stopped'"
                  :trace="entry.turn.run_trace"
                  :trace-status="entry.turn.trace_status"
                  @jump-result="handleTraceJump(entry.turn.turn_id, $event)"
                />
              </template>
            </div>
          </article>
        </template>
        <ModelChangeNotice v-if="pendingModelChange && !displayLiveRun" :from="models.labelFor(pendingModelChange.from)" :to="models.labelFor(pendingModelChange.to)" />
        <article v-if="visiblePending && !displayLiveRun" class="turn pending-turn" role="status" aria-live="polite">
          <div class="turn-label">
            <time class="ui-pill ui-pill-mono" :datetime="visiblePending.sentAt">{{ localDate(visiblePending.sentAt, intlLocale, true) }}</time>
          </div>
          <UserMessage :text="visiblePending.message" :attachments="visiblePending.attachments" disabled />
          <div class="answer pending-answer">
            <div class="answer-label">
              <span class="mini-star is-thinking" aria-hidden="true">✳</span>
              <b>{{ BRAND.productNameEn }}</b>
            </div>
            <div v-if="visiblePending.streamedText" class="streaming-answer-wrap">
              <MarkdownAnswer class="answer-text" :text="visiblePending.streamedText" streaming />
              <span class="streaming-caret" aria-hidden="true" />
            </div>
            <p v-else class="thinking-status">
              <span class="thinking-shimmer-text">{{ visiblePending.statusLabel || bi('正在处理，请稍候…', 'Processing, please wait…') }}</span>
            </p>
          </div>
        </article>
        <p v-if="store.loading && store.turns.length" class="small muted">{{ bi('正在读取本地记录…', 'Loading local history…') }}</p>
      </div>
      <div class="jump-latest-wrap">
        <Transition :name="appearance.reducedMotion ? '' : 'jump-latest'">
          <button
            v-if="!showStarters && userScrolledUp"
            type="button"
            class="jump-latest-btn"
            :class="{ 'has-updates': hasNewStreamUpdates && (activeLiveRun || visiblePending) }"
            :aria-label="hasNewStreamUpdates && (activeLiveRun || visiblePending) ? bi('有新内容，回到底部', 'New updates, scroll to bottom') : bi('回到底部', 'Scroll to bottom')"
            :title="hasNewStreamUpdates && (activeLiveRun || visiblePending) ? bi('有新内容 · 回到底部', 'New updates · Scroll to bottom') : bi('回到底部', 'Scroll to bottom')"
            @click="jumpToLatestStream"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14m0 0-5.5-5.5M12 19l5.5-5.5" /></svg>
            <span v-if="hasNewStreamUpdates && (activeLiveRun || visiblePending)" class="jump-latest-dot" aria-hidden="true" />
          </button>
        </Transition>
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
        <div v-if="editingTurn!==null" class="composer-editing"><p>{{ bi('正在编辑问题，发送后将追加一条消息。', 'Editing question. Sending appends a new turn.') }}{{ draftBeforeEdit ? bi('取消编辑可恢复原草稿。', ' Cancel to restore your draft.') : '' }}</p><button type="button" :disabled="sending || processingHere" @click="cancelEdit">{{ bi('取消编辑', 'Cancel Edit') }}</button></div>
        <label class="sr-only" for="question">{{ bi('输入问题或任务', 'Ask a question or task') }}</label>
        <textarea id="question" ref="input" v-model="draft" rows="2" maxlength="4000" :placeholder="activeLiveRun ? bi('任务执行中：输入补充限制或修订要求并发送…', 'Run active: enter a supplementary constraint or revision…') : composerPlaceholder" :disabled="(!activeLiveRun && processingHere) || store.creating || sending || !!store.disconnectedRequest" @keydown="keydown" @paste="onComposerPaste" @compositionstart="composing=true" @compositionend="composing=false"></textarea>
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
          <div v-if="!conversationId" class="composer-task-tools">
            <ComposerProjectPicker
              :model-value="activeSpaceProjectId"
              :disabled="sending || processingHere || store.creating || store.loading || !!store.disconnectedRequest"
              :busy="switchingProject"
              @update:model-value="selectComposerProject"
              @create="composerCreateProjectDialog?.open()"
            />
          </div>
          <div class="composer-tools">
            <ModelSelector
              :model-value="currentModel"
              :disabled="sending || processingHere || store.creating || store.loading || !!store.disconnectedRequest"
              :searchable="false"
              @update:model-value="selectModel"
            />
            <UiSelect
              v-if="reasoningOptions.length"
              :model-value="currentReasoning"
              :options="reasoningOptions"
              :aria-label="bi('思考强度', 'Reasoning effort')"
              :menu-title="bi('思考强度', 'Reasoning effort')"
              variant="pill"
              :disabled="sending || processingHere || store.creating || store.loading || !!store.disconnectedRequest"
              @update:model-value="selectReasoning"
            />
          </div>
          <AttachmentButton
            ref="attachmentButton"
            :scope="modelScope"
            :disabled="attachmentDisabled || switchingProject"
            :has-project="!!activeSpaceProjectId"
            @sources="composerContext?.openSources()"
          />
          <span v-if="queuedRunCount > 0" class="composer-queue-pill" role="status">
            {{ bi(`排队 × ${queuedRunCount}`, `Queued × ${queuedRunCount}`) }}
          </span>
          <button
            v-if="activeLiveRun && draft.trim()"
            type="submit"
            class="button-secondary composer-steer-btn"
            :disabled="sending"
          >
{{ bi('补充当前任务', 'Revise Run') }}
</button>
          <button
            v-if="activeLiveRun && draft.trim()"
            type="button"
            class="button-secondary composer-steer-btn"
            :disabled="sending"
            @click="queueNextMessage"
          >
{{ bi('排队下一条', 'Queue Next') }}
</button>
          <button
            v-if="activeLiveRun || visiblePending"
            type="button"
            class="button-danger composer-stop"
            :disabled="Boolean(activeLiveRun?.stopping)"
            :aria-label="bi('停止当前任务', 'Stop active run')"
            :data-tooltip="bi('停止当前任务', 'Stop active run') + ' (' + preferences.stopKey + ')'"
            @click="stopActiveRun"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" /></svg>
          </button>
          <button
            v-else-if="resumableStoppedRun && !draft.trim() && !attachedFiles.length && !processingHere"
            type="button"
            class="button-primary composer-send composer-resume"
            :disabled="resumingRun"
            :aria-label="bi('从上次中断处继续任务', 'Continue stopped run')"
            :data-tooltip="bi('从上次中断处继续任务', 'Continue from where it stopped')"
            @click="continueStoppedRun"
          >
            <svg v-if="resumingRun" class="composer-send-spinner" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" /></svg>
            <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l11-6.5z" fill="currentColor" stroke="none" /></svg>
          </button>
          <button v-else class="button-primary composer-send" :disabled="!canSend" type="submit" :aria-label="processingHere ? bi('正在处理问题', 'Processing question') : bi('发送问题', 'Send question')" :data-tooltip="processingHere ? bi('正在处理，请稍候', 'Processing, please wait') : bi('发送问题及附件', 'Send question & attachments') + ' (' + preferences.sendKey + ')'">
            <svg v-if="processingHere" class="composer-send-spinner" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" /></svg>
            <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5m-5.5 5.5L12 5l5.5 5.5" /></svg>
          </button>
        </div>
        <p v-if="composerHint">{{ composerHint }}</p>
      </form>
      <WorkbenchStarters v-if="showStarters && preferences.starters === 'on' && toolMode === 'auto'" @choose="useExample" />
        </div>
      </Transition>
    </main>
    <div
      v-if="!compactLayout && !profileMode && store.panel === 'results'"
      class="workbench-resizer workbench-resizer-right-gap"
      role="separator"
      aria-orientation="vertical"
      :aria-label="bi('拖拽调整科研画布宽度（双击恢复默认）', 'Drag to resize Research Canvas (double-click to reset)')"
      :title="bi('拖拽调整科研画布宽度，双击恢复默认', 'Drag to resize Research Canvas; double-click to reset')"
      tabindex="0"
      @pointerdown="startResize('right', $event)"
      @dblclick="resetResize('right')"
      @keydown.left.prevent="stepResize('right', 20)"
      @keydown.right.prevent="stepResize('right', -20)"
      @keydown.home.prevent="resetResize('right')"
    />
    <ResultPanel
      v-if="resultsMounted"
      id="workbench-results"
      ref="resultPanel"
      v-model:maximized="canvasMaximized"
      :visible="!profileMode && store.panel === 'results'"
      :inert="profileMode || store.panel !== 'results'"
      :aria-hidden="profileMode || store.panel !== 'results'"
      :pending="!inspectedSnapshot && Boolean(activeLiveRun || visiblePending)"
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
      :focus-run-id="inspectedSnapshot ? '' : resultFocusRunId"
      :focus-step-id="inspectedSnapshot ? '' : resultFocusStepId"
      :focus-artifact-id="inspectedSnapshot ? '' : resultFocusArtifactId"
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
    <dialog
      ref="runDetailsDialog"
      class="project-dialog independent-run-details"
      :aria-label="bi('执行记录详情', 'Run details')"
      @cancel.prevent="closeRunDetails"
      @close="runDetailsSelection = null"
    >
      <header class="dialog-header independent-run-heading">
        <h2 tabindex="-1" autofocus>{{ bi('执行记录详情', 'Run details') }}</h2>
        <button type="button" class="dialog-close" :aria-label="bi('关闭执行记录', 'Close run details')" data-tooltip="" @click="closeRunDetails">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg>
        </button>
      </header>
      <div v-if="runDetailsSelection" class="independent-run-body">
        <RunDetailInspector
          :conversation-id="runDetailsSelection.conversationId"
          :run-id="runDetailsSelection.runId"
          :step-id="runDetailsSelection.stepId"
          :artifact-id="runDetailsSelection.artifactId"
          :mode="runDetailsSelection.mode"
          @select-mode="changeRunDetails"
        />
      </div>
    </dialog>
    <dialog ref="citationDialog" class="project-dialog citation-preview-dialog" :aria-label="bi('引用资料', 'Cited source')" @close="clearCitationPreview">
      <div class="dialog-header">
        <h2>{{ bi('引用资料', 'Cited source') }}</h2>
        <button class="dialog-close" :aria-label="bi('关闭','Close')" @click="closeDialogWithMotion(citationDialog)">×</button>
      </div>
      <template v-if="citationSelection">
        <p v-if="citationSelection.stale" class="small muted">{{ bi('此引用对应旧版本资料。', 'This citation refers to an older version.') }}</p>
        <p v-if="citationSelection.excerpt" class="citation-preview-excerpt">{{ citationSelection.excerpt }}</p>
        <CitationFileViewer v-if="citationFileItems.length" :key="citationFileItems[0]?.id" :items="citationFileItems" />
      </template>
    </dialog>
    <PreferenceConfirm ref="confirmSend" />
    <dialog ref="finder" class="project-dialog" :aria-label="bi('搜索项目与会话','Search projects and chats')">
      <div class="dialog-header">
        <input v-model="term" autofocus type="search" :placeholder="bi('搜索项目与会话','Search projects and chats')" @keydown.enter.prevent="matches[0] && (finder?.close(), router.push(matches[0].path))" />
        <button class="dialog-close" :aria-label="bi('关闭','Close')" @click="finder?.close()">×</button>
      </div>
      <div class="project-form">
        <RouterLink v-for="item in matches" :key="item.path" :to="item.path" @click="finder?.close()">{{ item.title }}</RouterLink>
        <p v-if="!matches.length" class="ui-empty-inline">{{ bi('没有匹配内容','No results') }}</p>
      </div>
    </dialog>
    <CreateProjectDialog ref="composerCreateProjectDialog" @created="onComposerProjectCreated" />
    <SaveToProjectDialog ref="saveToProjectDialog" />
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.independent-run-details {
  width: min(980px, calc(100vw - 28px));
  max-height: min(88dvh, 920px);
  max-width: 980px;
  padding: 0;
  overflow: hidden;
}
.independent-run-details[open] { display: flex; flex-direction: column; }
.independent-run-heading { margin: 0; padding: 16px 20px; border-bottom: 1px solid var(--line); flex: none; }
.independent-run-heading h2:focus { outline: none; }
.independent-run-heading .dialog-close { margin: 0; border-radius: 50%; }
.independent-run-body { padding: 16px 20px; min-height: 0; overflow: auto; }

.citation-preview-dialog {
  width: min(980px, calc(100vw - 32px));
  max-height: min(86dvh, 820px);
  overflow: auto;
}
.citation-preview-excerpt {
  border-inline-start: 2px solid var(--accent);
  padding-inline-start: 12px;
  color: var(--muted);
  white-space: pre-wrap;
}
.citation-preview-dialog :deep(.afv-stage) { min-height: min(55dvh, 560px); }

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
.chat-panel-body.is-starting > .composer {
  width: 100%;
  max-width: min(820px, var(--reading-max-width, 880px));
  margin: 0 auto;
}
.chat-panel-body.is-starting > .composer:last-child { margin-bottom: auto; }
.jump-latest-wrap {
  position: relative;
  height: 0;
  display: flex;
  justify-content: center;
  z-index: 6;
  pointer-events: none;
}
.jump-latest-btn {
  position: absolute;
  bottom: 12px;
  pointer-events: auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  /* Override the shared button min-height (36px) to preserve a true circle. */
  box-sizing: border-box;
  width: 34px;
  height: 34px;
  min-width: 34px;
  min-height: 34px;
  max-width: 34px;
  max-height: 34px;
  aspect-ratio: 1;
  padding: 0;
  border-radius: 50%;
  border: 1px solid var(--line-strong);
  background: var(--surface-glass-float, var(--surface-card));
  -webkit-backdrop-filter: blur(18px) saturate(165%);
  backdrop-filter: blur(18px) saturate(165%);
  color: var(--ink);
  box-shadow:
    0 6px 20px -6px rgb(15 27 24 / 22%),
    0 2px 6px -1px rgb(15 27 24 / 8%),
    inset 0 1px 0 var(--inset-highlight);
  cursor: pointer;
  transition:
    transform 180ms var(--ease-spring, var(--ease-out)),
    border-color 160ms var(--ease-out),
    color 160ms var(--ease-out),
    background-color 160ms var(--ease-out),
    box-shadow 180ms var(--ease-out);
}
.jump-latest-btn svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform 180ms var(--ease-out);
}
.jump-latest-btn:hover {
  border-color: color-mix(in srgb, var(--accent) 42%, var(--line));
  background: var(--surface-card);
  color: var(--accent);
  box-shadow:
    0 10px 24px -8px color-mix(in srgb, var(--accent) 32%, transparent),
    0 3px 8px -2px rgb(15 27 24 / 10%),
    inset 0 1px 0 var(--inset-highlight);
  transform: translateY(-1.5px);
}
.jump-latest-btn:hover svg {
  transform: translateY(1.5px);
}
.jump-latest-btn:active {
  transform: translateY(0) scale(0.95);
}
.jump-latest-btn.has-updates {
  border-color: color-mix(in srgb, var(--accent) 36%, var(--line));
  color: var(--accent);
}
.jump-latest-dot {
  position: absolute;
  top: 2px;
  right: 2px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 0 2px var(--paper);
}
.jump-latest-enter-active,
.jump-latest-leave-active {
  transition: opacity 180ms var(--ease-out), transform 220ms var(--ease-spring, var(--ease-out));
}
.jump-latest-enter-from,
.jump-latest-leave-to {
  opacity: 0;
  transform: translateY(8px) scale(0.88);
}
.composer-stop {
  width: 34px;
  height: 34px;
  min-height: 34px;
  padding: 0;
  border-radius: 50%;
  display: inline-grid;
  place-items: center;
}
.composer-stop svg {
  width: 14px;
  height: 14px;
}
.composer-steer-btn {
  min-height: 32px;
  padding: 4px 12px;
  font-size: 12px;
  border-radius: var(--radius-pill);
}
.composer-queue-pill {
  padding: 3px 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line-strong);
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
}
</style>
