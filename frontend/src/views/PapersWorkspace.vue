<script setup lang="ts">
import { BRAND } from '../i18n/brand'
import '../papers-workspace.css'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type * as Y from 'yjs'
import PaperAiPanel from '../components/PaperAiPanel.vue'
import PaperCreateDialog from '../components/PaperCreateDialog.vue'
import PaperLatexEditor, {
  type OutlineItem,
  type SelectionDraftPayload,
} from '../components/PaperLatexEditor.vue'
import PaperMembersDialog from '../components/PaperMembersDialog.vue'
import PaperPdfPanel from '../components/PaperPdfPanel.vue'
import PaperReviewPanel from '../components/PaperReviewPanel.vue'
import PaperSettingsDialog, { type PaperSettingsTab } from '../components/PaperSettingsDialog.vue'
import PaperVersionsPanel from '../components/PaperVersionsPanel.vue'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import WorkspaceAccountMenu from '../components/WorkspaceAccountMenu.vue'
import {
  PaperApiError,
  papersApi,
  triggerBlobDownload,
  type PaperAiAction,
  type PaperAiSelectionContext,
  type PaperCommentItem,
  type PaperCompileDiagnostic,
  type PaperCompileJobSummary,
  type PaperDetail,
  type PaperFileEntry,
  type PaperInvitationSummary,
  type PaperRole,
  type PaperSummary,
  type PaperTemplateInfo,
  type PaperTreeConflict,
  type PaperVersionSummary,
} from '../api/papers'
import {
  PaperCollabClient,
  type CollabSyncStatus,
  type PaperCollaboratorPresence,
} from '../utils/paperCollabClient'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import { usePaperSettings } from '../stores/paperSettings'
import { useProjects } from '../stores/projects'

const route = useRoute()
const router = useRouter()
const { bi, intlLocale, locale } = useI18n()
const { settings: paperSettings } = usePaperSettings()
const projectsStore = useProjects()

const paperId = computed(() => (typeof route.params.paperId === 'string' ? route.params.paperId : ''))
const isStudio = computed(() => Boolean(paperId.value))
const currentUserId = computed(() => identityUser.value?.id || '')

// ------------------------------------------------------------------
// Overleaf-Style Dashboard State (/papers)
// ------------------------------------------------------------------
const lobbyLoading = ref(false)
const papers = ref<PaperSummary[]>([])
const pendingInvitations = ref<PaperInvitationSummary[]>([])
const templates = ref<PaperTemplateInfo[]>([])
const compilerReady = ref(false)
type LobbySection = 'all' | 'owned' | 'shared' | 'invites'
const navSection = ref<LobbySection>('all')
const projectFilter = ref(typeof route.query.project === 'string' ? route.query.project : '')
const searchQuery = ref('')
const inviteBusyId = ref('')
const deletePaperDialog = ref<HTMLDialogElement | null>(null)
const deletePaperTarget = ref<PaperSummary | null>(null)
const deletingPaper = ref(false)

// ------------------------------------------------------------------
// Overleaf-Style IDE Studio State (/papers/:paperId)
// ------------------------------------------------------------------
const studioLoading = ref(false)
const detail = ref<PaperDetail | null>(null)
const comments = ref<PaperCommentItem[]>([])
const versions = ref<PaperVersionSummary[]>([])
const activeFileId = ref('')
const openTabIds = ref<string[]>([])
const activeYText = ref<Y.Text | null>(null)
const activeFileSynced = ref(false)
const outlineItems = ref<OutlineItem[]>([])
const outlineCollapsed = ref(false)

const leftSidebarOpen = ref(true)
const reviewOpen = ref(false)
const aiOpen = ref(false)
const historyMode = ref(false)
const layoutMode = ref<'split' | 'editor' | 'pdf'>('split')
const layoutMenuOpen = ref(false)
const fileMenuOpen = ref(false)
type CompactPane = 'files' | 'editor' | 'pdf' | 'review' | 'ai'
const compactPane = ref<CompactPane>('editor')
const compactTools = ref<HTMLDetailsElement | null>(null)

function selectCompactPane(pane: CompactPane) {
  if (pane === 'files') leftSidebarOpen.value = true
  if (pane === 'editor' && layoutMode.value === 'pdf') layoutMode.value = 'split'
  if (pane === 'pdf' && layoutMode.value === 'editor') layoutMode.value = 'split'
  if (pane === 'review' || pane === 'ai') {
    reviewOpen.value = pane === 'review'
    aiOpen.value = pane === 'ai'
  }
  compactPane.value = pane
}

function closeCompactTools() {
  if (compactTools.value) compactTools.value.open = false
}

function closeReviewDrawer() {
  reviewOpen.value = false
  if (compactPane.value === 'review') selectCompactPane('editor')
}

function closeAiDrawer() {
  aiOpen.value = false
  if (compactPane.value === 'ai') selectCompactPane('editor')
}

const syncStatus = ref<CollabSyncStatus>('connecting')
const lastSavedAt = ref<string | null>(null)
const presence = ref<PaperCollaboratorPresence[]>([])
const revokedMessage = ref('')
const compiling = ref(false)
const draftSelection = ref<SelectionDraftPayload | null>(null)
const highlightedCommentId = ref('')

// Inline title edit
const editingTitle = ref(false)
const titleDraft = ref('')

// File CRUD modals & tree conflict
const fileActionDialog = ref<HTMLDialogElement | null>(null)
const fileActionKind = ref<'create' | 'rename' | 'delete' | ''>('')
const fileActionTarget = ref<PaperFileEntry | null>(null)
const filePathInput = ref('')
const fileActionBusy = ref(false)
const fileUploadInput = ref<HTMLInputElement | null>(null)

const treeConflictDialog = ref<HTMLDialogElement | null>(null)
const treeConflict = ref<{
  conflict: PaperTreeConflict
  pendingAction:
    | { kind: 'create'; path: string }
    | { kind: 'rename'; fileId: string; oldPath: string; newPath: string }
    | { kind: 'delete'; fileId: string; path: string }
    | { kind: 'main'; path: string }
} | null>(null)

// Global notices
const error = ref('')
const toast = ref('')

// Child refs
const createDialog = ref<InstanceType<typeof PaperCreateDialog> | null>(null)
const membersDialog = ref<InstanceType<typeof PaperMembersDialog> | null>(null)
const settingsDialog = ref<InstanceType<typeof PaperSettingsDialog> | null>(null)
const aiPanelRef = ref<InstanceType<typeof PaperAiPanel> | null>(null)
const editorRef = ref<InstanceType<typeof PaperLatexEditor> | null>(null)
const pdfPanelRef = ref<InstanceType<typeof PaperPdfPanel> | null>(null)

// Resizable widths
const SPLIT_STORAGE_KEY = 'astroagent.papers.overleaf_split.v3'
const LEGACY_SPLIT_STORAGE_KEY = 'astroagent.papers.overleaf_split.v2'
const DEFAULT_LEFT_WIDTH = 232
const leftWidth = ref(DEFAULT_LEFT_WIDTH)
const pdfWidth = ref<number | null>(null)
const pdfPageWidth = ref(0)
const resizingSide = ref<'left' | 'pdf' | ''>('')
const ideWorkspaceRef = ref<HTMLElement | null>(null)
let resizeCleanup: (() => void) | null = null

let collabClient: PaperCollabClient | null = null
let compilePollTimer: ReturnType<typeof setInterval> | null = null
let studioLoadToken = 0

try {
  const current = localStorage.getItem(SPLIT_STORAGE_KEY)
  const saved = current ?? localStorage.getItem(LEGACY_SPLIT_STORAGE_KEY)
  if (saved) {
    const parsed = JSON.parse(saved) as { left?: number; pdf?: number }
    if (typeof parsed.left === 'number' && parsed.left >= 180 && parsed.left <= 420) leftWidth.value = parsed.left
    if (current && typeof parsed.pdf === 'number' && parsed.pdf >= 300 && parsed.pdf <= 1600) pdfWidth.value = parsed.pdf
  }
} catch { /* ignore */ }

const paper = computed(() => detail.value?.paper || null)
watch(() => paper.value?.id, () => { pdfPageWidth.value = 0 })
const files = computed(() => detail.value?.files || [])
const myRole = computed<PaperRole>(() => paper.value?.role || 'reviewer')
const canWrite = computed(() => myRole.value === 'owner' || myRole.value === 'editor')
const canDownload = computed(() => Boolean(paper.value?.can_download))
const activeFile = computed(() => files.value.find(f => f.id === activeFileId.value) || null)
const openTabs = computed(() => {
  const byId = new Map(files.value.map(f => [f.id, f]))
  const list = openTabIds.value.map(id => byId.get(id)).filter((item): item is PaperFileEntry => Boolean(item))
  if (activeFile.value && !list.some(f => f.id === activeFile.value!.id)) {
    list.push(activeFile.value)
  }
  return list
})
const openCommentCount = computed(() => comments.value.filter(c => c.status === 'open').length)
const latestDiagnostics = computed(() => detail.value?.latest_compile?.diagnostics || [])
const compileErrorCount = computed(() =>
  latestDiagnostics.value.filter(d => d.severity === 'error').length,
)

const filteredLobbyPapers = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  if (!q) return papers.value
  return papers.value.filter(
    p =>
      p.title.toLowerCase().includes(q) ||
      p.main_file.toLowerCase().includes(q) ||
      p.owner_name.toLowerCase().includes(q),
  )
})

const lobbyHeading = computed(() => {
  if (projectFilter.value) {
    const found = projectsStore.customProjects.find(p => p.id === projectFilter.value)
    if (found) return bi(`项目论文 · ${found.name}`, `Project Papers · ${found.name}`)
  }
  if (navSection.value === 'owned') return bi('我的论文', 'Your Papers')
  if (navSection.value === 'shared') return bi('与我共享', 'Shared with You')
  if (navSection.value === 'invites') return bi('待处理的私密邀请', 'Pending Invitations')
  return bi('所有论文', 'All Papers')
})

const ideGridStyle = computed<Record<string, string>>(() => ({
  '--ov-left-width': `${leftWidth.value}px`,
  ...(pdfWidth.value === null ? {} : { '--ov-pdf-width': String(pdfWidth.value) + 'px' }),
  ...(pdfPageWidth.value > 0 ? { '--ov-pdf-page-width': String(pdfPageWidth.value) + 'px' } : {}),
}))

interface FolderGroup {
  folder: string
  items: PaperFileEntry[]
}

const groupedFiles = computed<FolderGroup[]>(() => {
  const map = new Map<string, PaperFileEntry[]>()
  for (const f of files.value) {
    const slash = f.path.lastIndexOf('/')
    const folder = slash === -1 ? '' : f.path.slice(0, slash)
    const bucket = map.get(folder) || []
    bucket.push(f)
    map.set(folder, bucket)
  }
  return Array.from(map.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([folder, items]) => ({ folder, items }))
})

const collapsedFolders = ref<Record<string, boolean>>({})

const uniquePresence = computed(() => {
  const seen = new Map<string, PaperCollaboratorPresence>()
  for (const p of presence.value) seen.set(p.user_id, p)
  return Array.from(seen.values())
})

const syncBadge = computed(() => {
  switch (syncStatus.value) {
    case 'synced':
      return { cls: 'is-ok', text: bi('已保存', 'Saved') }
    case 'saving':
      return { cls: 'is-busy', text: bi('保存中…', 'Saving…') }
    case 'offline_dirty':
      return { cls: 'is-warn', text: bi('离线暂存', 'Offline edits') }
    case 'offline':
      return { cls: 'is-warn', text: bi('重连中…', 'Reconnecting…') }
    case 'readonly':
      return { cls: 'is-review', text: bi('只读审阅', 'Read-only') }
    case 'revoked':
      return { cls: 'is-danger', text: bi('权限撤销', 'Revoked') }
    default:
      return { cls: 'is-neutral', text: bi('连接中…', 'Connecting…') }
  }
})

function roleLabel(role: PaperRole): string {
  if (role === 'owner') return bi('所有者', 'Owner')
  if (role === 'editor') return bi('共同编辑', 'Co-editor')
  return bi('审阅者', 'Reviewer')
}

function fileBasename(path: string): string {
  const idx = path.lastIndexOf('/')
  return idx === -1 ? path : path.slice(idx + 1)
}

function fileBadgeKind(entry: PaperFileEntry): string {
  const lower = entry.path.toLowerCase()
  if (lower.endsWith('.tex') || lower.endsWith('.ltx')) return 'tex'
  if (lower.endsWith('.bib')) return 'bib'
  if (lower.endsWith('.cls') || lower.endsWith('.sty') || lower.endsWith('.bst')) return 'cls'
  if (entry.kind === 'binary') return 'img'
  return 'txt'
}

function formatRelativeTime(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const diffSec = Math.max(0, Math.floor((Date.now() - d.getTime()) / 1000))
  if (diffSec < 60) return bi('刚刚', 'Just now')
  const mins = Math.floor(diffSec / 60)
  if (mins < 60) return bi(`${mins} 分钟前`, `${mins}m ago`)
  const hours = Math.floor(mins / 60)
  if (hours < 24) return bi(`${hours} 小时前`, `${hours}h ago`)
  const days = Math.floor(hours / 24)
  if (days < 30) return bi(`${days} 天前`, `${days}d ago`)
  return d.toLocaleDateString(intlLocale.value)
}

// ------------------------------------------------------------------
// Lobby Loading & Actions
// ------------------------------------------------------------------

let lobbyRequestSeq = 0

async function loadLobby() {
  const seq = ++lobbyRequestSeq
  lobbyLoading.value = true
  error.value = ''
  try {
    const apiScope = navSection.value === 'owned' ? 'owned' : navSection.value === 'shared' ? 'shared' : 'all'
    const res = await papersApi.list({
      project_id: projectFilter.value || undefined,
      scope: apiScope,
    })
    if (seq !== lobbyRequestSeq) return
    papers.value = res.papers
    pendingInvitations.value = res.pending_invitations
    templates.value = res.templates
    compilerReady.value = res.compiler_ready
  } catch (err) {
    if (seq !== lobbyRequestSeq) return
    error.value = err instanceof Error ? err.message : bi('读取论文列表失败。', 'Failed to load papers.')
  } finally {
    if (seq === lobbyRequestSeq) lobbyLoading.value = false
  }
}

function clearProjectFilter() {
  projectFilter.value = ''
  if (typeof route.query.project === 'string' && route.query.project) {
    const rest = { ...route.query }
    delete rest.project
    void router.replace({ path: route.path, query: rest })
  }
}

function selectNavSection(section: LobbySection) {
  navSection.value = section
  if (projectFilter.value) clearProjectFilter()
}

function selectProjectFilter(pid: string) {
  const next = projectFilter.value === pid ? '' : pid
  navSection.value = 'all'
  if (!next) {
    clearProjectFilter()
    return
  }
  projectFilter.value = next
  if (typeof route.query.project === 'string' && route.query.project !== next) {
    void router.replace({ path: route.path, query: { ...route.query, project: next } })
  }
}

async function respondInvite(inv: PaperInvitationSummary, accept: boolean) {
  inviteBusyId.value = inv.id
  error.value = ''
  try {
    if (accept) {
      await papersApi.acceptInvitation(inv.id)
      toast.value = bi(`已接受邀请，正在进入「${inv.paper_title}」…`, `Invitation accepted. Opening "${inv.paper_title}"…`)
      await router.push(`/papers/${inv.paper_id}`)
    } else {
      await papersApi.declineInvitation(inv.id)
      toast.value = bi('已拒绝该论文邀请。', 'Invitation declined.')
      await loadLobby()
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('处理邀请失败。', 'Failed to respond to invitation.')
  } finally {
    inviteBusyId.value = ''
  }
}

function onPaperCreated(created: PaperDetail) {
  toast.value = bi(`论文「${created.paper.title}」已创建。`, `Paper "${created.paper.title}" created.`)
  void router.push(`/papers/${created.paper.id}`)
}

async function quickDownloadLobbySource(item: PaperSummary) {
  if (!item.can_download) return
  try {
    const { blob, filename } = await papersApi.downloadSourceZipBlob(item.id)
    triggerBlobDownload(blob, filename)
    toast.value = bi(`已下载源码包 ${filename}`, `Downloaded ${filename}`)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('下载源码 ZIP 失败。', 'Failed to download source ZIP.')
  }
}

async function openDeletePaper(item: PaperSummary) {
  deletePaperTarget.value = item
  await nextTick()
  deletePaperDialog.value?.showModal()
}

async function confirmDeletePaper() {
  if (!deletePaperTarget.value || deletingPaper.value) return
  deletingPaper.value = true
  try {
    await papersApi.deletePaper(deletePaperTarget.value.id)
    const deletedTitle = deletePaperTarget.value.title
    deletePaperDialog.value?.close()
    deletePaperTarget.value = null
    toast.value = bi(`已删除论文「${deletedTitle}」。`, `Deleted "${deletedTitle}".`)
    await loadLobby()
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('删除论文失败。', 'Failed to delete paper.')
  } finally {
    deletingPaper.value = false
  }
}

// ------------------------------------------------------------------
// Studio Lifecycle & Yjs Collaboration
// ------------------------------------------------------------------

function stopCompilePoll() {
  if (compilePollTimer) {
    clearInterval(compilePollTimer)
    compilePollTimer = null
  }
}

function ensureCompilePolling(job: PaperCompileJobSummary | null) {
  stopCompilePoll()
  if (!job || (job.status !== 'queued' && job.status !== 'running')) return
  const pid = paperId.value
  compilePollTimer = setInterval(async () => {
    if (paperId.value !== pid || !detail.value) {
      stopCompilePoll()
      return
    }
    try {
      const fresh = await papersApi.compileDetail(pid, job.id)
      applyCompileEvent(fresh)
      if (fresh.status !== 'queued' && fresh.status !== 'running') stopCompilePoll()
    } catch {
      stopCompilePoll()
    }
  }, 1500)
}

function applyCompileEvent(compile: PaperCompileJobSummary) {
  if (!detail.value || detail.value.paper.id !== compile.paper_id) return
  detail.value = {
    ...detail.value,
    latest_compile: compile,
    last_successful_compile:
      compile.status === 'succeeded' && compile.has_pdf
        ? compile
        : detail.value.last_successful_compile,
    paper: {
      ...detail.value.paper,
      last_successful_compile_id:
        compile.status === 'succeeded' && compile.has_pdf
          ? compile.id
          : detail.value.paper.last_successful_compile_id,
      last_successful_version_number:
        compile.status === 'succeeded' && compile.has_pdf
          ? compile.version_number
          : detail.value.paper.last_successful_version_number,
      current_version_number: Math.max(
        detail.value.paper.current_version_number,
        compile.version_number,
      ),
    },
  }
  if (compile.status === 'succeeded') {
    compiling.value = false
    stopCompilePoll()
    toast.value = bi(`编译完成（v${compile.version_number}），PDF 预览已同步。`, `Compiled v${compile.version_number}.`)
    void refreshVersions()
  } else if (compile.status === 'failed' || compile.status === 'timeout') {
    compiling.value = false
    stopCompilePoll()
    if (layoutMode.value === 'editor') layoutMode.value = 'split'
  }
}

function teardownCollab() {
  stopCompilePoll()
  if (collabClient) {
    collabClient.destroy()
    collabClient = null
  }
  activeYText.value = null
  activeFileSynced.value = false
  presence.value = []
}

async function selectFile(entry: PaperFileEntry, persistState = true) {
  activeFileId.value = entry.id
  if (!openTabIds.value.includes(entry.id)) {
    openTabIds.value = [...openTabIds.value, entry.id].slice(-8)
  }
  if (entry.kind === 'text' && collabClient) {
    activeFileSynced.value = false
    const { ytext, synced } = collabClient.openFile(entry.id)
    activeYText.value = ytext
    activeFileSynced.value = synced
  } else {
    activeYText.value = null
    activeFileSynced.value = true
  }
  if (persistState && paperId.value) {
    void papersApi.updateUserState(paperId.value, entry.path).catch(() => undefined)
  }
  if (window.innerWidth <= 980) compactPane.value = 'editor'
}

function closeFileTab(fileId: string) {
  const next = openTabIds.value.filter(id => id !== fileId)
  openTabIds.value = next
  if (activeFileId.value === fileId) {
    const fallbackId = next[next.length - 1]
    const fallback = files.value.find(f => f.id === fallbackId) || files.value.find(f => f.is_main) || files.value[0]
    if (fallback) void selectFile(fallback)
  }
}

async function refreshMetadata() {
  if (!paperId.value || revokedMessage.value) return
  try {
    detail.value = await papersApi.detail(paperId.value)
  } catch (err) {
    if (err instanceof PaperApiError && (err.status === 403 || err.status === 404)) {
      revokedMessage.value = err.message
      teardownCollab()
    } else {
      error.value = err instanceof Error ? err.message : bi('读取论文信息失败。', 'Failed to load paper details.')
    }
  }
}

async function refreshComments() {
  if (!paperId.value || revokedMessage.value) return
  try {
    comments.value = await papersApi.listComments(paperId.value)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('读取审阅批注失败。', 'Failed to load review comments.')
  }
}

async function refreshVersions() {
  if (!paperId.value || revokedMessage.value) return
  try {
    versions.value = await papersApi.listVersions(paperId.value)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('读取版本历史失败。', 'Failed to load version history.')
  }
}

async function loadStudio(pid: string) {
  teardownCollab()
  const token = ++studioLoadToken
  studioLoading.value = true
  revokedMessage.value = ''
  error.value = ''
  detail.value = null
  comments.value = []
  versions.value = []
  openTabIds.value = []
  outlineItems.value = []
  draftSelection.value = null
  highlightedCommentId.value = ''
  historyMode.value = false

  try {
    const [d, cList, vList] = await Promise.all([
      papersApi.detail(pid),
      papersApi.listComments(pid),
      papersApi.listVersions(pid),
    ])
    if (token !== studioLoadToken) return
    detail.value = d
    comments.value = cList
    versions.value = vList
    syncStatus.value = d.paper.role === 'reviewer' ? 'readonly' : 'connecting'
    // Open Review pane automatically for reviewers so commenting is effortless
    if (d.paper.role === 'reviewer') reviewOpen.value = true
    ensureCompilePolling(d.latest_compile)

    collabClient = new PaperCollabClient(pid, d.paper.role, {
      onStatusChange: (st, savedAt) => {
        syncStatus.value = st
        if (savedAt) lastSavedAt.value = savedAt
      },
      onFileSynced: fid => {
        if (fid === activeFileId.value) activeFileSynced.value = true
      },
      onPresenceChange: users => {
        presence.value = users
      },
      onTreeChanged: payload => {
        if (!detail.value) return
        const prevActive = activeFileId.value
        detail.value = {
          ...detail.value,
          paper: {
            ...detail.value.paper,
            tree_version: payload.tree_version,
            main_file: payload.main_file || detail.value.paper.main_file,
          },
          files: payload.files,
        }
        const validIds = new Set(payload.files.map(f => f.id))
        openTabIds.value = openTabIds.value.filter(id => validIds.has(id))
        if (!validIds.has(prevActive) && payload.files.length) {
          const fallback = payload.files.find(f => f.is_main) || payload.files[0]!
          void selectFile(fallback, false)
        }
        void refreshComments()
      },
      onCommentEvent: (_action, updated) => {
        const idx = comments.value.findIndex(c => c.id === updated.id)
        if (idx === -1) comments.value = [updated, ...comments.value]
        else comments.value = comments.value.map(c => (c.id === updated.id ? updated : c))
        void refreshVersions()
      },
      onCompileEvent: comp => {
        applyCompileEvent(comp)
      },
      onMembersChanged: () => {
        void refreshMetadata()
      },
      onRoleChanged: (nextRole, nextDl) => {
        if (!detail.value) return
        detail.value = {
          ...detail.value,
          paper: { ...detail.value.paper, role: nextRole, can_download: nextDl },
        }
        toast.value = bi(
          `所有者已将您的权限调整为「${roleLabel(nextRole)}」。`,
          `Your role was updated to ${roleLabel(nextRole)}.`,
        )
      },
      onAccessRevoked: msg => {
        revokedMessage.value = msg
        teardownCollab()
      },
      onError: (_code, msg) => {
        error.value = msg
      },
    })

    const initialPath = d.last_opened_file_path || d.paper.main_file
    const initialFile =
      d.files.find(f => f.path === initialPath) ||
      d.files.find(f => f.is_main) ||
      d.files[0] ||
      null
    if (initialFile) {
      await selectFile(initialFile, false)
    }
  } catch (err) {
    if (token !== studioLoadToken) return
    if (err instanceof PaperApiError && (err.status === 403 || err.status === 404)) {
      revokedMessage.value = err.message
    } else {
      error.value = err instanceof Error ? err.message : bi('无法加载论文工作区。', 'Unable to open paper workspace.')
    }
  } finally {
    if (token === studioLoadToken) studioLoading.value = false
  }
}

// ------------------------------------------------------------------
// IDE Actions
// ------------------------------------------------------------------

const pendingEdit = ref('')
let compileTimer: ReturnType<typeof setTimeout> | undefined
function cancelAutoCompile() {
  clearTimeout(compileTimer)
  pendingEdit.value = ''
}
let dirtyVersion = 0
watch([() => paper.value?.id, () => paperSettings.snapshotMinutes, historyMode], ([id, minutes, history], _, cleanup) => {
  dirtyVersion = 0
  if (!id || !minutes || history) return
  let saving = false
  const timer = setInterval(async () => {
    if (!dirtyVersion || saving || syncStatus.value !== 'synced' || !canWrite.value || paper.value?.id !== id) return
    const revision = dirtyVersion
    saving = true
    try {
      await papersApi.createVersion(id, bi('定时快照','Scheduled snapshot'))
      if (id === paper.value?.id) {
        if (dirtyVersion === revision) dirtyVersion = 0
        void refreshVersions()
      }
    } catch (err) {
      error.value = err instanceof Error ? err.message : bi('定时快照保存失败','Snapshot failed')
    } finally { saving = false }
  }, minutes * 60000)
  cleanup(() => clearInterval(timer))
}, { immediate: true })
function scheduleAutoCompile() {
  dirtyVersion++
  if (!paperSettings.compileDelay || !paper.value) return
  pendingEdit.value = paper.value.id
  armAutoCompile()
}
function armAutoCompile() {
  clearTimeout(compileTimer)
  if (!pendingEdit.value || compiling.value || syncStatus.value !== 'synced') return
  compileTimer = setTimeout(() => {
    if (pendingEdit.value !== paper.value?.id || historyMode.value || syncStatus.value !== 'synced'
      || !paperSettings.compileDelay || compiling.value || !canWrite.value) return
    void compilePaper(true)
  }, paperSettings.compileDelay * 1000)
}
watch([syncStatus, compiling], armAutoCompile)
watch([() => paper.value?.id, () => paperSettings.compileDelay, historyMode], cancelAutoCompile)
function triggerCompile() {
  return compilePaper(false)
}
async function compilePaper(automatic: boolean) {
  if (!paper.value || !canWrite.value || compiling.value) return
  cancelAutoCompile()
  compiling.value = true
  error.value = ''
  if (!automatic) {
    if (historyMode.value) historyMode.value = false
    if (layoutMode.value === 'editor') layoutMode.value = 'split'
    if (window.innerWidth <= 980) compactPane.value = 'pdf'
  }
  try {
    const job = await papersApi.triggerCompile(paper.value.id)
    applyCompileEvent(job)
    ensureCompilePolling(job)
  } catch (err) {
    compiling.value = false
    error.value = err instanceof Error ? err.message : bi('触发编译失败。', 'Failed to start compilation.')
  }
}

async function downloadSourceZip() {
  fileMenuOpen.value = false
  if (!paper.value) return
  try {
    const { blob, filename } = await papersApi.downloadSourceZipBlob(paper.value.id)
    triggerBlobDownload(blob, filename)
    toast.value = bi(`已下载源码包 ${filename}`, `Downloaded ${filename}`)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('下载源码 ZIP 失败。', 'Failed to download source ZIP.')
  }
}

function startEditTitle() {
  if (myRole.value !== 'owner' || !paper.value) return
  titleDraft.value = paper.value.title
  editingTitle.value = true
}

async function saveTitleEdit() {
  if (!paper.value || !editingTitle.value) return
  const trimmed = titleDraft.value.trim()
  editingTitle.value = false
  if (!trimmed || trimmed === paper.value.title) return
  try {
    const updated = await papersApi.update(paper.value.id, { title: trimmed })
    if (detail.value) detail.value = { ...detail.value, paper: updated }
    toast.value = bi('论文标题已更新。', 'Paper title updated.')
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('更新标题失败。', 'Failed to rename paper.')
  }
}

async function openFileDialog(kind: 'create' | 'rename' | 'delete', entry?: PaperFileEntry) {
  fileMenuOpen.value = false
  fileActionKind.value = kind
  fileActionTarget.value = entry || null
  filePathInput.value = kind === 'rename' && entry ? entry.path : kind === 'create' ? 'sections/new.tex' : ''
  await nextTick()
  fileActionDialog.value?.showModal()
}

function applyFileMutation(res: { paper: PaperSummary; files: PaperFileEntry[]; affected_file: PaperFileEntry | null }) {
  if (!detail.value) return
  detail.value = { ...detail.value, paper: res.paper, files: res.files }
  const validIds = new Set(res.files.map(f => f.id))
  openTabIds.value = openTabIds.value.filter(id => validIds.has(id))
  if (res.affected_file) {
    void selectFile(res.affected_file)
  } else if (!validIds.has(activeFileId.value) && res.files.length) {
    const next = res.files.find(f => f.is_main) || res.files[0]!
    void selectFile(next)
  }
}

async function handleTreeConflict(
  err: unknown,
  pendingAction: NonNullable<typeof treeConflict.value>['pendingAction'],
) {
  if (
    err instanceof PaperApiError &&
    err.code === 'tree_version_conflict' &&
    err.conflict &&
    (err.conflict as PaperTreeConflict).kind === 'tree_version_conflict'
  ) {
    const c = err.conflict as PaperTreeConflict
    if (detail.value) {
      detail.value = {
        ...detail.value,
        paper: { ...detail.value.paper, tree_version: c.current_tree_version },
        files: c.files,
      }
    }
    treeConflict.value = { conflict: c, pendingAction }
    fileActionDialog.value?.close()
    await nextTick()
    treeConflictDialog.value?.showModal()
    return true
  }
  return false
}

async function submitFileAction() {
  if (!paper.value || fileActionBusy.value) return
  fileActionBusy.value = true
  error.value = ''
  const tv = paper.value.tree_version
  try {
    if (fileActionKind.value === 'create') {
      const path = filePathInput.value.trim()
      if (!path) return
      const res = await papersApi.createFile(paper.value.id, {
        path,
        content: path.endsWith('.tex') ? '% New section\n' : '',
        expected_tree_version: tv,
      })
      applyFileMutation(res)
      fileActionDialog.value?.close()
      toast.value = bi(`已创建文件 ${path}。`, `Created ${path}.`)
    } else if (fileActionKind.value === 'rename' && fileActionTarget.value) {
      const newPath = filePathInput.value.trim()
      if (!newPath) return
      const res = await papersApi.renameFile(paper.value.id, fileActionTarget.value.id, {
        new_path: newPath,
        expected_tree_version: tv,
      })
      applyFileMutation(res)
      fileActionDialog.value?.close()
      toast.value = bi(`已重命名 / 移动为 ${newPath}。`, `Renamed to ${newPath}.`)
    } else if (fileActionKind.value === 'delete' && fileActionTarget.value) {
      const targetId = fileActionTarget.value.id
      const res = await papersApi.deleteFile(paper.value.id, targetId, tv)
      collabClient?.evictFile(targetId)
      applyFileMutation(res)
      fileActionDialog.value?.close()
      toast.value = bi(`已删除 ${fileActionTarget.value.path}。`, `Deleted ${fileActionTarget.value.path}.`)
    }
  } catch (err) {
    const handled = await handleTreeConflict(
      err,
      fileActionKind.value === 'create'
        ? { kind: 'create', path: filePathInput.value.trim() }
        : fileActionKind.value === 'rename' && fileActionTarget.value
          ? { kind: 'rename', fileId: fileActionTarget.value.id, oldPath: fileActionTarget.value.path, newPath: filePathInput.value.trim() }
          : { kind: 'delete', fileId: fileActionTarget.value?.id || '', path: fileActionTarget.value?.path || '' },
    )
    if (!handled) {
      error.value = err instanceof Error ? err.message : bi('文件操作失败。', 'File operation failed.')
    }
  } finally {
    fileActionBusy.value = false
  }
}

async function setMainFile(entry: PaperFileEntry) {
  if (!paper.value || !canWrite.value || entry.is_main) return
  try {
    const updated = await papersApi.update(paper.value.id, {
      main_file: entry.path,
      expected_tree_version: paper.value.tree_version,
    })
    if (detail.value) {
      detail.value = {
        ...detail.value,
        paper: updated,
        files: detail.value.files.map(f => ({ ...f, is_main: f.path === updated.main_file })),
      }
    }
    toast.value = bi(`已将 ${entry.path} 设为编译主入口。`, `Set ${entry.path} as main entry.`)
  } catch (err) {
    const handled = await handleTreeConflict(err, { kind: 'main', path: entry.path })
    if (!handled) error.value = err instanceof Error ? err.message : bi('切换主编译入口失败。', 'Failed to switch main file.')
  }
}

async function retryAfterTreeConflict() {
  if (!paper.value || !treeConflict.value) return
  const act = treeConflict.value.pendingAction
  treeConflictDialog.value?.close()
  treeConflict.value = null
  const tv = paper.value.tree_version
  try {
    if (act.kind === 'create') {
      const res = await papersApi.createFile(paper.value.id, { path: act.path, expected_tree_version: tv })
      applyFileMutation(res)
      toast.value = bi(`已按最新目录创建 ${act.path}。`, `Created ${act.path}.`)
    } else if (act.kind === 'rename') {
      const res = await papersApi.renameFile(paper.value.id, act.fileId, { new_path: act.newPath, expected_tree_version: tv })
      applyFileMutation(res)
      toast.value = bi(`已按最新目录重命名为 ${act.newPath}。`, `Renamed to ${act.newPath}.`)
    } else if (act.kind === 'delete') {
      const res = await papersApi.deleteFile(paper.value.id, act.fileId, tv)
      collabClient?.evictFile(act.fileId)
      applyFileMutation(res)
      toast.value = bi(`已按最新目录删除 ${act.path}。`, `Deleted ${act.path}.`)
    } else if (act.kind === 'main') {
      const updated = await papersApi.update(paper.value.id, { main_file: act.path, expected_tree_version: tv })
      if (detail.value) {
        detail.value = {
          ...detail.value,
          paper: updated,
          files: detail.value.files.map(f => ({ ...f, is_main: f.path === updated.main_file })),
        }
      }
      toast.value = bi(`已切换编译主入口为 ${act.path}。`, `Switched main entry to ${act.path}.`)
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('重试目录操作失败。', 'Retry failed.')
  }
}

async function onUploadSingleFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0] || null
  input.value = ''
  if (!file || !paper.value || !canWrite.value) return
  try {
    const res = await papersApi.uploadFile(paper.value.id, {
      file,
      path: file.name,
      expected_tree_version: paper.value.tree_version,
    })
    applyFileMutation(res)
    toast.value = bi(`已上传文件 ${file.name}。`, `Uploaded ${file.name}.`)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('上传文件失败。', 'File upload failed.')
  }
}

async function jumpToDiagnostic(diag: PaperCompileDiagnostic) {
  if (historyMode.value) historyMode.value = false
  if (layoutMode.value === 'pdf') layoutMode.value = 'split'
  const target = files.value.find(f => f.path === diag.file) || files.value.find(f => f.is_main) || null
  if (!target) return
  if (activeFileId.value !== target.id) {
    await selectFile(target)
    await nextTick()
  }
  if (diag.line) setTimeout(() => editorRef.value?.jumpToLine(diag.line!), 140)
}

async function jumpToComment(item: PaperCommentItem) {
  highlightedCommentId.value = item.id
  if (historyMode.value) historyMode.value = false
  if (layoutMode.value === 'pdf') layoutMode.value = 'split'
  const target =
    (item.file_id ? files.value.find(f => f.id === item.file_id) : null) ||
    files.value.find(f => f.path === item.file_path) ||
    null
  if (!target || target.kind !== 'text') return
  if (activeFileId.value !== target.id) {
    await selectFile(target)
    await nextTick()
  }
  const line = item.resolved_start_line ?? item.start_line
  const start = item.resolved_start_offset ?? undefined
  const end = item.resolved_end_offset ?? undefined
  setTimeout(() => editorRef.value?.jumpToLine(line, start, end), 120)
}

function jumpToOutline(item: OutlineItem) {
  if (historyMode.value) historyMode.value = false
  if (layoutMode.value === 'pdf') layoutMode.value = 'split'
  if (window.innerWidth <= 980) compactPane.value = 'editor'
  editorRef.value?.jumpToLine(item.line)
}

function onCreateReviewDraft(payload: SelectionDraftPayload) {
  draftSelection.value = payload
  aiOpen.value = false
  reviewOpen.value = true
  if (window.innerWidth <= 980) compactPane.value = 'review'
}

function toggleReviewDrawer() {
  historyMode.value = false
  const next = !reviewOpen.value
  reviewOpen.value = next
  if (next) {
    aiOpen.value = false
    compactPane.value = 'review'
  }
}

function toggleAiDrawer() {
  historyMode.value = false
  const next = !aiOpen.value
  aiOpen.value = next
  if (next) {
    reviewOpen.value = false
    compactPane.value = 'ai'
  }
}

async function onAskAiFromEditor(selection: PaperAiSelectionContext) {
  historyMode.value = false
  reviewOpen.value = false
  aiOpen.value = true
  if (window.innerWidth <= 980) compactPane.value = 'ai'
  await nextTick()
  aiPanelRef.value?.attachSelection(selection)
}

async function onAskAiDiagnoseBuild() {
  historyMode.value = false
  reviewOpen.value = false
  aiOpen.value = true
  if (window.innerWidth <= 980) compactPane.value = 'ai'
  await nextTick()
  void aiPanelRef.value?.sendPrompt(
    bi(
      '请查看最新一次 XeLaTeX 编译诊断日志和对应源码行，解释报错原因，并生成可直接应用或发为建议的修复卡片。',
      'Inspect the latest XeLaTeX compile diagnostics and source lines, explain the errors, and emit actionable fix cards.',
    ),
    null,
  )
}

async function jumpToFileLine(payload: { filePath: string; line: number }) {
  if (historyMode.value) historyMode.value = false
  if (layoutMode.value === 'pdf') layoutMode.value = 'split'
  const target = files.value.find(f => f.path === payload.filePath) || files.value.find(f => f.is_main) || null
  if (!target) return
  if (activeFileId.value !== target.id) {
    await selectFile(target)
    await nextTick()
  }
  setTimeout(() => editorRef.value?.jumpToLine(payload.line), 140)
}

function isStaleCompiledPdf(): boolean {
  const ok = detail.value?.last_successful_compile
  const latest = detail.value?.latest_compile
  if (!ok || !paper.value) return false
  if (latest?.status === 'failed' || latest?.status === 'timeout') return true
  return ok.version_number < paper.value.current_version_number
}

async function handleSynctexForward(payload?: { filePath: string; line: number; column: number }) {
  if (!paperSettings.synctex) return
  const p = paper.value
  const compiled = detail.value?.last_successful_compile
  if (!p || !compiled || !compiled.has_synctex) {
    error.value = bi('当前编译结果尚无 SyncTeX 索引，请先重新编译 PDF。', 'No SyncTeX index for this build. Recompile PDF first.')
    return
  }
  const cursor = payload || editorRef.value?.getCursorPosition()
  if (!cursor) return
  if (layoutMode.value === 'editor') layoutMode.value = 'split'
  try {
    const res = await papersApi.synctexForward(p.id, compiled.id, {
      file: cursor.filePath,
      line: cursor.line,
      column: cursor.column,
    })
    if (!res.found || !res.page || !res.boxes.length) {
      toast.value = bi('该源码行在当前 PDF 中未对应可见排版位置。', 'No PDF box mapped to this source line.')
      return
    }
    await pdfPanelRef.value?.highlightSynctex(res.page, res.boxes)
    if (isStaleCompiledPdf()) {
      error.value = bi('当前为旧版编译映射，重新编译后定位最准确。', 'Showing mapping from an earlier build; recompile for exact SyncTeX sync.')
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('SyncTeX 正向定位失败。', 'SyncTeX forward sync failed.')
  }
}

async function handleSynctexInverse(payload: { page: number; x: number; y: number }) {
  if (!paperSettings.synctex) return
  const p = paper.value
  const compiled = detail.value?.last_successful_compile
  if (!p || !compiled || !compiled.has_synctex) return
  try {
    const res = await papersApi.synctexInverse(p.id, compiled.id, payload)
    if (paper.value?.id !== p.id || detail.value?.last_successful_compile?.id !== compiled.id) return
    if (!res.found || !res.file_path || !res.line || !files.value.some(f => f.path === res.file_path)) {
      toast.value = bi('未能将该 PDF 位置映射到项目源码行。', 'No project source line mapped to this PDF location.')
      return
    }
    await jumpToFileLine({ filePath: res.file_path, line: res.line })
    if (isStaleCompiledPdf()) {
      error.value = bi('当前为旧版编译映射，重新编译后定位最准确。', 'Showing mapping from an earlier build; recompile for exact SyncTeX sync.')
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('SyncTeX 反向定位失败。', 'SyncTeX inverse sync failed.')
  }
}

async function handleAiApplyAction(payload: {
  action: PaperAiAction
  mode: 'direct' | 'review' | 'bibtex' | 'comment'
}) {
  if (!paper.value) return
  const { action, mode } = payload
  try {
    const reqAction =
      mode === 'bibtex'
        ? 'sync_bibtex'
        : mode === 'comment'
          ? 'post_review_note'
          : 'insert_latex_draft'
    const res = await papersApi.applyHandoff(paper.value.id, {
      action: reqAction,
      target_file: action.file_path || activeFile.value?.path || paper.value.main_file,
      bibtex_entries: mode === 'bibtex' ? action.bibtex_entries : '',
      latex_snippet:
        action.kind === 'rewrite_suggestion' ? action.suggested_text : action.snippet,
      insert_mode: mode === 'review' ? 'review_suggestion' : 'before_end_document',
      quote_text: action.quote_text,
      comment_body: action.comment_body || action.rationale || action.title,
      comment_kind: mode === 'review' ? 'suggestion' : 'comment',
      ai_action_id: action.id,
      ai_applied_mode: mode,
    })
    aiPanelRef.value?.markActionApplied(action.id, mode)
    toast.value = res.message
    if (res.comment_id) {
      comments.value = await papersApi.listComments(paper.value.id)
    } else if (res.tree_version && res.tree_version !== paper.value.tree_version) {
      await refreshMetadata()
    }
  } catch (err) {
    aiPanelRef.value?.finishActionBusy()
    error.value = err instanceof Error ? err.message : bi('应用 AI 建议失败。', 'Failed to apply AI action.')
  }
}

function openSettingsTab(tab: PaperSettingsTab = 'editor') {
  void settingsDialog.value?.open(tab)
}

function onCommentUpdated(updated: PaperCommentItem) {
  const idx = comments.value.findIndex(c => c.id === updated.id)
  if (idx === -1) comments.value = [updated, ...comments.value]
  else comments.value = comments.value.map(c => (c.id === updated.id ? updated : c))
  void refreshVersions()
}

function onSelectCommentFromEditor(commentId: string) {
  highlightedCommentId.value = commentId
  aiOpen.value = false
  reviewOpen.value = true
  if (window.innerWidth <= 980) compactPane.value = 'review'
}

async function onManualSnapshotShortcut() {
  fileMenuOpen.value = false
  if (!paper.value || !canWrite.value) return
  try {
    const ver = await papersApi.createVersion(paper.value.id, bi('手动保存快照', 'Manual snapshot'))
    toast.value = bi(`已保存版本快照 v${ver.version_number}。`, `Saved snapshot v${ver.version_number}.`)
    void refreshVersions()
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('保存快照失败。', 'Failed to save snapshot.')
  }
}

async function onVersionRestored() {
  await Promise.all([refreshMetadata(), refreshVersions(), refreshComments()])
}

function onEditorAwareness(payload: Parameters<PaperCollabClient['sendAwareness']>[0]) {
  collabClient?.sendAwareness(payload)
}

function persistSplitWidths() {
  try {
    localStorage.setItem(SPLIT_STORAGE_KEY, JSON.stringify({ left: leftWidth.value, pdf: pdfWidth.value }))
  } catch { /* ignore */ }
}

function resetResize(side: 'left' | 'pdf') {
  if (side === 'left') {
    leftWidth.value = DEFAULT_LEFT_WIDTH
  } else {
    pdfWidth.value = null
  }
  persistSplitWidths()
}

function startResize(side: 'left' | 'pdf', event: PointerEvent) {
  if (event.button !== 0) return
  event.preventDefault()
  resizeCleanup?.()
  const handleEl = event.currentTarget as HTMLElement | null
  try {
    handleEl?.setPointerCapture?.(event.pointerId)
  } catch { /* ignore */ }

  const startX = event.clientX
  const startLeft = leftWidth.value
  const startPdf = ideWorkspaceRef.value?.querySelector<HTMLElement>('.ov-pdf-pane')?.offsetWidth ?? 656
  const totalW = ideWorkspaceRef.value?.clientWidth || window.innerWidth
  const workspace = ideWorkspaceRef.value
  const reviewW = workspace
    ? Array.from(workspace.querySelectorAll<HTMLElement>('.ov-review-drawer'))
        .reduce((width, drawer) => width + drawer.offsetWidth, 0)
    : 0
  const maxLeft = Math.max(260, Math.min(440, Math.floor(totalW * 0.34)))
  const maxPdf = Math.max(300, Math.min(1600, totalW - (leftSidebarOpen.value ? leftWidth.value : 0) - reviewW - 260))

  resizingSide.value = side
  document.body.classList.add('workbench-is-resizing')

  const onMove = (ev: PointerEvent) => {
    const dx = ev.clientX - startX
    if (side === 'left') {
      leftWidth.value = Math.round(Math.max(180, Math.min(maxLeft, startLeft + dx)))
    } else {
      pdfWidth.value = Math.round(Math.max(300, Math.min(maxPdf, startPdf - dx)))
    }
  }
  const onUp = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', onUp)
    try {
      handleEl?.releasePointerCapture?.(event.pointerId)
    } catch { /* ignore */ }
    resizingSide.value = ''
    document.body.classList.remove('workbench-is-resizing')
    resizeCleanup = null
    persistSplitWidths()
  }
  resizeCleanup = onUp
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', onUp)
}

function onGlobalClick(event: MouseEvent) {
  const el = event.target as HTMLElement | null
  if (compactTools.value?.open && !compactTools.value.contains(el)) closeCompactTools()
  if (layoutMenuOpen.value && !el?.closest('.ov-layout-menu-wrap')) layoutMenuOpen.value = false
  if (fileMenuOpen.value && !el?.closest('.ov-file-menu-wrap')) fileMenuOpen.value = false
}

watch(
  () => route.query.project,
  val => {
    const next = typeof val === 'string' ? val : ''
    if (next !== projectFilter.value) projectFilter.value = next
  },
)

watch([navSection, projectFilter], () => {
  if (!isStudio.value) void loadLobby()
})

watch(
  paperId,
  pid => {
    if (pid) void loadStudio(pid)
    else {
      teardownCollab()
      void loadLobby()
    }
  },
  { immediate: true },
)

onMounted(() => {
  void projectsStore.load()
    .then(() => {
      if (projectFilter.value && !projectsStore.customProjects.some(p => p.id === projectFilter.value)) {
        projectFilter.value = ''
      }
    })
    .catch(() => undefined)
  document.addEventListener('click', onGlobalClick)
})

onBeforeUnmount(() => {
  cancelAutoCompile()
  document.removeEventListener('click', onGlobalClick)
  resizeCleanup?.()
  teardownCollab()
})
</script>

<template>
  <div class="workspace-panes papers-workspace" :class="{ 'is-studio': isStudio }">
    <StatusNotice v-if="error" :title="bi('操作未完成', 'Action Incomplete')" :message="error" @dismiss="error = ''" />
    <SuccessToast v-if="toast" :message="toast" @dismiss="toast = ''" />

    <!-- ===============================================================
         FULL-BLEED SIDERFOLIO × OVERLEAF PROJECTS DASHBOARD (/papers)
         =============================================================== -->
    <div v-if="!isStudio" class="ov-dashboard">
      <aside class="ov-dash-sidebar" :aria-label="bi('论文分类导航', 'Paper filters')">
        <div class="ov-rail-header">
          <div class="ov-rail-title-group">
            <span class="ov-rail-badge" aria-hidden="true">
              <svg viewBox="0 0 24 24"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" /><path d="M14 2v6h6M8 13h8M8 17h5" /></svg>
            </span>
            <div class="ov-rail-title-copy">
              <span class="ov-rail-heading">{{ bi('论文协作', 'Paper Studio') }}</span>
            </div>
          </div>
          <button
            type="button"
            class="ov-rail-add-btn"
            :title="bi('新建论文', 'New paper')"
            @click="createDialog?.open('template', projectFilter)"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
          </button>
        </div>

        <div class="ov-rail-body">
          <nav class="ov-dash-nav">
            <button
              type="button"
              class="ov-dash-nav-item"
              :class="{ active: navSection === 'all' && !projectFilter }"
              @click="selectNavSection('all')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5.5v-6.5h-5V21H4a1 1 0 0 1-1-1Z" /></svg>
              <span>{{ bi('所有论文', 'All papers') }}</span>
            </button>
            <button
              type="button"
              class="ov-dash-nav-item"
              :class="{ active: navSection === 'owned' && !projectFilter }"
              @click="selectNavSection('owned')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4" /><path d="M4 20a8 8 0 0 1 16 0" /></svg>
              <span>{{ bi('我的论文', 'Your papers') }}</span>
            </button>
            <button
              type="button"
              class="ov-dash-nav-item"
              :class="{ active: navSection === 'shared' && !projectFilter }"
              @click="selectNavSection('shared')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3.5" /><path d="M2 20a7 7 0 0 1 14 0" /><circle cx="17.5" cy="9.5" r="2.5" /><path d="M18 14.5a5 5 0 0 1 4 5.5" /></svg>
              <span>{{ bi('与我共享', 'Shared with you') }}</span>
            </button>
            <button
              type="button"
              class="ov-dash-nav-item"
              :class="{ active: navSection === 'invites' && !projectFilter }"
              @click="selectNavSection('invites')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3 7 9 6 9-6" /></svg>
              <span>{{ bi('私密邀请', 'Invitations') }}</span>
              <span v-if="pendingInvitations.length" class="ov-nav-count is-warn">{{ pendingInvitations.length }}</span>
            </button>
          </nav>

          <div class="ov-dash-group">
            <div class="ov-dash-group-head">
              <span>{{ bi('科研项目', 'PROJECTS') }}</span>
            </div>
            <div v-if="!projectsStore.customProjects.length" class="ov-dash-empty-note">
              {{ bi('在工作台创建科研项目后，可在此按课题一键归类筛选论文。', 'Research projects created in Workbench appear here for quick filtering.') }}
            </div>
            <div v-else class="ov-dash-tags">
              <button
                v-for="proj in projectsStore.customProjects"
                :key="proj.id"
                type="button"
                class="ov-dash-tag-item"
                :class="{ active: projectFilter === proj.id }"
                @click="selectProjectFilter(proj.id)"
              >
                <span class="ov-tag-dot" aria-hidden="true" />
                <span class="ov-tag-name">{{ proj.name }}</span>
              </button>
            </div>
          </div>
        </div>

        <footer class="workspace-account-footer"><WorkspaceAccountMenu /></footer>
      </aside>

      <main class="ov-dash-main">
        <header class="ov-main-bar">
          <div class="ov-main-bar-left">
            <h1>{{ lobbyHeading }}</h1>
            <span v-if="!compilerReady && !lobbyLoading" class="ui-pill ui-pill-warning">
              <span class="ui-dot" aria-hidden="true" />
              {{ bi('XeLaTeX 编译容器未就绪', 'XeLaTeX Sandbox Offline') }}
            </span>
            <span v-if="projectFilter" class="ui-pill ui-pill-accent">
              {{ projectsStore.customProjects.find(p => p.id === projectFilter)?.name }}
              <button type="button" class="ov-pill-x" :aria-label="bi('清除项目筛选', 'Clear project filter')" @click="clearProjectFilter">×</button>
            </span>
          </div>

          <div class="ov-main-bar-right">
<div v-if="navSection !== 'invites' && papers.length" class="ov-search-box">
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
              <input
                v-model="searchQuery"
                type="search"
                :placeholder="bi('搜索标题、主 .tex 或所有者…', 'Search title, main .tex, or owner…')"
              />
            </div>
          </div>
        </header>

        <div class="ov-mobile-lobby-filters">
          <label>
            <span>{{ bi('论文范围', 'Paper scope') }}</span>
            <select :value="navSection" @change="selectNavSection(($event.target as HTMLSelectElement).value as LobbySection)">
              <option value="all">{{ bi('全部论文', 'All papers') }}</option>
              <option value="owned">{{ bi('我的论文', 'Your papers') }}</option>
              <option value="shared">{{ bi('与我共享', 'Shared with you') }}</option>
              <option value="invites">{{ bi(`私密邀请（${pendingInvitations.length}）`, `Invitations (${pendingInvitations.length})`) }}</option>
            </select>
          </label>
          <label v-if="navSection !== 'invites' && projectsStore.customProjects.length">
            <span>{{ bi('科研项目', 'Research project') }}</span>
            <select :value="projectFilter" @change="selectProjectFilter(($event.target as HTMLSelectElement).value)">
              <option value="">{{ bi('所有项目', 'All projects') }}</option>
              <option v-for="project in projectsStore.customProjects" :key="project.id" :value="project.id">{{ project.name }}</option>
            </select>
          </label>
        </div>

        <div class="ov-dash-scroll">
          <!-- Pending Invitations Section -->
          <section v-if="pendingInvitations.length && (navSection === 'all' || navSection === 'invites')" class="ov-invites-banner">
            <div class="ov-invites-head">
              <b>{{ bi('待您接受的私密论文邀请', 'Private Invitations Waiting for You') }}</b>
              <span class="ui-pill ui-pill-warning">{{ pendingInvitations.length }}</span>
            </div>
            <div class="ov-invites-list">
              <div v-for="inv in pendingInvitations" :key="inv.id" class="ov-invite-row">
                <div class="ov-invite-copy">
                  <div class="ov-invite-title-line">
                    <b>{{ inv.paper_title }}</b>
                    <span class="ui-pill" :class="inv.role === 'editor' ? 'ui-pill-gaia' : 'ui-pill-ads'">
                      {{ roleLabel(inv.role) }}
                    </span>
                    <span v-if="inv.role === 'editor' && inv.can_download" class="ui-pill ui-pill-neutral">{{ bi('可下载', 'Download') }}</span>
                  </div>
                  <span class="small muted">
                    {{ inv.inviter_name }} ({{ inv.inviter_email }})
                    <template v-if="inv.message"> · “{{ inv.message }}”</template>
                  </span>
                </div>
                <div class="ov-invite-btns">
                  <button type="button" class="paper-mini-btn" :disabled="inviteBusyId === inv.id" @click="respondInvite(inv, false)">
                    {{ bi('拒绝', 'Decline') }}
                  </button>
                  <button type="button" class="ov-btn-emerald is-sm" :disabled="inviteBusyId === inv.id" @click="respondInvite(inv, true)">
                    {{ inviteBusyId === inv.id ? bi('正在加入…', 'Joining…') : bi('接受并打开', 'Accept & Open') }}
                  </button>
                </div>
              </div>
            </div>
          </section>

          <div v-if="navSection === 'invites' && !pendingInvitations.length" class="ov-quiet-empty">
            <div class="paper-empty-glyph is-lg" aria-hidden="true">
              <svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3 7 9 6 9-6" /></svg>
            </div>
            <h3>{{ bi('暂无待处理的私密论文邀请', 'No Pending Private Invitations') }}</h3>
            <p class="small muted">{{ bi(`当导师或合作者通过您的 ${BRAND.productName} 账号向您发送审阅或共同编辑邀请时，会在此呈现。`, 'Private review or co-editing invitations sent to your Firmament account will appear here.') }}</p>
          </div>

          <!-- Editorial Onboarding Hero or Clean Overleaf Projects Table -->
          <template v-if="navSection !== 'invites'">
            <div v-if="lobbyLoading" class="ov-table-skeleton" aria-busy="true">
              <div v-for="i in 4" :key="i" class="ov-row-skeleton" />
            </div>

            <div v-else-if="navSection === 'shared' && !filteredLobbyPapers.length && !searchQuery" class="ov-quiet-empty">
              <h3>{{ bi('暂无共享论文', 'No shared papers yet') }}</h3>
              <button type="button" class="button-secondary" @click="selectNavSection('invites')">
                {{ bi('查看私密邀请', 'View invitations') }}
              </button>
            </div>

            <div v-else-if="!filteredLobbyPapers.length && !searchQuery" class="ov-welcome">
              <div class="ov-welcome-copy">
                <h2>{{ bi('开始一篇新论文', 'Start a new paper') }}</h2>
                <p>{{ bi('从内置期刊模板一键新建，或手动导入你已有的 LaTeX 模板项目。', 'Start from a built-in journal template, or import your existing LaTeX project.') }}</p>
              </div>
              <div class="ov-welcome-panels">
                <!-- 左侧：使用内置模板 -->
                <section class="ov-welcome-panel ov-templates-panel" aria-labelledby="ov-templates-title">
                  <div class="ov-panel-head">
                    <span class="ov-panel-icon" aria-hidden="true">
                      <svg viewBox="0 0 24 24"><path d="M3 5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z" /><path d="M8 14h8M8 17h5" /></svg>
                    </span>
                    <div>
                      <h3 id="ov-templates-title">{{ bi('使用内置模板', 'Built-in templates') }}</h3>
                      <p class="small muted">{{ bi('选择期刊模板，开箱即可编译。', 'Pick a journal template and compile right away.') }}</p>
                    </div>
                  </div>
                  <div class="ov-templates-grid">
                    <button
                      v-for="tpl in templates"
                      :key="tpl.key"
                      type="button"
                      class="ov-template-card"
                      @click="createDialog?.open('template', projectFilter, tpl.key)"
                    >
                      <span class="ov-template-card-badge ui-pill ui-pill-accent">{{ tpl.badge }}</span>
                      <strong>{{ locale === 'zh-CN' ? tpl.name : tpl.name_en }}</strong>
                      <span class="ov-template-card-desc small muted">{{ locale === 'zh-CN' ? tpl.description : tpl.description_en }}</span>
                      <span class="ov-template-card-foot">
                        <span class="ov-meta-mono">{{ tpl.main_file }}</span>
                        <span class="small muted">{{ bi(`${tpl.files.length} 个文件`, `${tpl.files.length} files`) }}</span>
                      </span>
                    </button>
                  </div>
                </section>

                <!-- 右侧：手动导入模板 -->
                <section class="ov-welcome-panel ov-import-panel" aria-labelledby="ov-import-title">
                  <div class="ov-panel-head">
                    <span class="ov-panel-icon" aria-hidden="true">
                      <svg viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12" /></svg>
                    </span>
                    <div>
                      <h3 id="ov-import-title">{{ bi('手动上传 LaTeX 项目', 'Import a LaTeX project') }}</h3>
                      <p class="small muted">{{ bi('导入你自己的论文模板压缩包。', 'Bring your own template archive.') }}</p>
                    </div>
                  </div>
                  <button type="button" class="ov-import-panel-btn" @click="createDialog?.open('zip', projectFilter)">
                    <span class="ov-import-glyph" aria-hidden="true">
                      <svg viewBox="0 0 24 24"><path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z" /><path d="M13 2v7h7" /></svg>
                    </span>
                    <span class="ov-import-btn-copy">
                      <strong>{{ bi('手动导入模板', 'Import template') }}</strong>
                      <small>{{ bi('支持 .zip / .tar / .7z 等压缩包', 'Supports .zip / .tar / .7z archives') }}</small>
                    </span>
                    <span class="ov-launch-arrow" aria-hidden="true">→</span>
                  </button>
                  <p class="small muted ov-import-hint">
                    {{ bi('上传包含 .tex 主文件的论文模板压缩包，系统会自动识别主编译入口并安全校验。', 'Upload a template archive containing a .tex main file; the main entry is detected and validated automatically.') }}
                  </p>
                </section>
              </div>
            </div>

            <div v-else-if="!filteredLobbyPapers.length" class="ov-quiet-empty">
              <div class="paper-empty-glyph" aria-hidden="true">
                <svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
              </div>
              <h3>{{ bi('没有匹配当前搜索条件的论文', 'No Matching Papers') }}</h3>
              <p class="small muted">{{ bi('调整搜索关键词或切换左侧分类即可查看其余论文。', 'Adjust your search query or switch filters in the left sidebar.') }}</p>
            </div>

            <div v-else class="ov-table-shell">
              <ul class="ov-mobile-paper-list" :aria-label="bi('论文列表', 'Paper list')">
                <li v-for="item in filteredLobbyPapers" :key="item.id" class="ov-mobile-paper">
                  <RouterLink class="ov-mobile-paper-main" :to="`/papers/${item.id}`">
                    <strong>{{ item.title }}</strong>
                    <span class="ov-mobile-paper-meta">
                      <span>{{ roleLabel(item.role) }}</span>
                      <span>{{ formatRelativeTime(item.updated_at) }}</span>
                      <span v-if="item.last_successful_version_number">PDF v{{ item.last_successful_version_number }}</span>
                      <span v-if="item.open_comment_count">{{ item.open_comment_count }} {{ bi('评阅', 'review') }}</span>
                    </span>
                  </RouterLink>
                  <details v-if="item.can_download || item.role === 'owner'" class="ov-mobile-paper-actions">
                    <summary :aria-label="bi(`${item.title}的更多操作`, `More actions for ${item.title}`)" data-tooltip="">⋯</summary>
                    <div class="ov-mobile-paper-actions-list">
                      <button v-if="item.can_download" type="button" @click="quickDownloadLobbySource(item)">{{ bi('下载源码 ZIP', 'Download source ZIP') }}</button>
                      <button v-if="item.role === 'owner'" type="button" class="is-danger" @click="openDeletePaper(item)">{{ bi('删除论文', 'Delete paper') }}</button>
                    </div>
                  </details>
                </li>
              </ul>
              <div class="ov-table-wrap">
                <table class="ov-papers-table">
                  <thead>
                    <tr>
                      <th class="col-title">{{ bi('论文标题', 'Title') }}</th>
                      <th class="col-owner">{{ bi('所有者', 'Owner') }}</th>
                      <th class="col-compile">{{ bi('版本与 PDF', 'Build') }}</th>
                      <th class="col-modified">{{ bi('最近修改', 'Last modified') }}</th>
                      <th class="col-actions"><span class="sr-only">{{ bi('操作', 'Actions') }}</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="item in filteredLobbyPapers"
                      :key="item.id"
                      class="ov-paper-row"
                      tabindex="0"
                      @click="router.push(`/papers/${item.id}`)"
                      @keydown.enter="router.push(`/papers/${item.id}`)"
                    >
                      <td class="col-title">
                        <div class="ov-row-title-cell">
                          <span class="ov-row-title-text">{{ item.title }}</span>
                          <span class="ov-row-meta-chips">
                            <span class="ov-meta-mono">{{ item.main_file }}</span>
                            <span
                              v-if="item.role !== 'owner'"
                              class="ui-pill"
                              :class="item.role === 'editor' ? 'ui-pill-gaia' : 'ui-pill-ads'"
                            >{{ roleLabel(item.role) }}</span>
                            <span v-if="item.open_comment_count" class="ui-pill ui-pill-warning">
                              {{ item.open_comment_count }} {{ bi('审阅', 'review') }}
                            </span>
                          </span>
                        </div>
                      </td>
                      <td class="col-owner">
                        <span>{{ item.owner_id === currentUserId ? bi('我', 'You') : item.owner_name }}</span>
                      </td>
                      <td class="col-compile">
                        <span class="ov-ver-chip">v{{ item.current_version_number }}</span>
                        <span v-if="item.last_successful_version_number" class="ov-pdf-ok-chip">
                          PDF v{{ item.last_successful_version_number }}
                        </span>
                      </td>
                      <td class="col-modified" :title="new Date(item.updated_at).toLocaleString(intlLocale)">
                        <span>{{ formatRelativeTime(item.updated_at) }}</span>
                        <span v-if="item.member_count > 1" class="small muted"> · {{ item.member_count }} {{ bi('人', 'members') }}</span>
                      </td>
                      <td class="col-actions" @click.stop>
                        <div class="ov-row-actions">
                          <button
                            v-if="item.can_download"
                            type="button"
                            class="ov-row-icon-btn"
                            :title="bi('下载源码 ZIP', 'Download source ZIP')"
                            @click="quickDownloadLobbySource(item)"
                          >
                            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3" /></svg>
                          </button>
                          <button
                            v-if="item.role === 'owner'"
                            type="button"
                            class="ov-row-icon-btn is-danger"
                            :title="bi('删除论文', 'Delete paper')"
                            @click="openDeletePaper(item)"
                          >
                            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15" /></svg>
                          </button>
                        </div>
                      </td>
                    </tr>
                  </tbody>
                </table>
                <p class="ov-table-count">
                  {{ bi(`共显示 ${filteredLobbyPapers.length} / ${papers.length} 篇论文`, `Showing ${filteredLobbyPapers.length} of ${papers.length} papers`) }}
                </p>
              </div>
            </div>
          </template>
        </div>
      </main>

      <PaperCreateDialog ref="createDialog" :templates="templates" :default-project-id="projectFilter" @created="onPaperCreated" />

      <dialog ref="deletePaperDialog" class="project-dialog paper-modal-dialog" @cancel="deletingPaper && $event.preventDefault()">
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2>{{ bi(`删除论文「${deletePaperTarget?.title ?? ''}」？`, `Delete "${deletePaperTarget?.title ?? ''}"?`) }}</h2>
            <p class="small muted">{{ bi('删除后所有协作者将立即断开连接并无法继续读取该论文与产物。', 'All collaborators will be disconnected immediately and lose access to this paper.') }}</p>
          </div>
          <button type="button" class="dialog-close" :disabled="deletingPaper" @click="closeDialogWithMotion(deletePaperDialog)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
          </button>
        </div>
        <div class="paper-modal-body">
          <div class="dialog-actions">
            <button type="button" :disabled="deletingPaper" @click="closeDialogWithMotion(deletePaperDialog)">{{ bi('取消', 'Cancel') }}</button>
            <button type="button" class="button-danger" :disabled="deletingPaper" @click="confirmDeletePaper">
              {{ deletingPaper ? bi('正在删除…', 'Deleting…') : bi('确认删除论文', 'Delete Paper') }}
            </button>
          </div>
        </div>
      </dialog>
    </div>

    <!-- ===============================================================
         OVERLEAF-STYLE LATEX IDE WORKSPACE (/papers/:paperId)
         =============================================================== -->
    <section v-else class="ov-ide-shell">
      <div v-if="revokedMessage" class="paper-revoked-screen">
        <div class="ui-empty-card paper-revoked-card">
          <div class="paper-empty-glyph is-danger" aria-hidden="true">
            <svg viewBox="0 0 24 24"><rect x="3" y="11" width="18" height="11" rx="2" /><path d="M7 11V7a5 5 0 0 1 10 0v4" /></svg>
          </div>
          <h2>{{ bi('无法访问此论文', 'Paper Access Unavailable') }}</h2>
          <p>{{ revokedMessage }}</p>
          <button type="button" class="ov-btn-emerald" @click="router.push('/papers')">
            {{ bi('返回所有论文', 'Back to All Papers') }}
          </button>
        </div>
      </div>

      <template v-else>
        <!-- Unified Integrated Studio Header (Siderfolio-native, zero double-topbar clutter) -->
        <header class="ov-studio-header">
          <div class="ov-studio-header-left">
            <button
              type="button"
              class="ov-back-pill"
              :title="bi('返回论文列表', 'Back to all papers')"
              @click="router.push('/papers')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
              <span>{{ bi('论文', 'Papers') }}</span>
            </button>

            <button
              v-if="!historyMode"
              type="button"
              class="ov-header-icon-btn"
              :class="{ active: leftSidebarOpen }"
              :title="leftSidebarOpen ? bi('收起文件树与文档大纲', 'Hide file tree & outline') : bi('展开文件树与文档大纲', 'Show file tree & outline')"
              @click="leftSidebarOpen = !leftSidebarOpen"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M9 4v16" /></svg>
            </button>

            <span class="ov-head-sep" aria-hidden="true" />

            <template v-if="paper">
              <form v-if="editingTitle" class="paper-title-edit-form" @submit.prevent="saveTitleEdit">
                <input
                  v-model="titleDraft"
                  type="text"
                  maxlength="160"
                  autofocus
                  @blur="saveTitleEdit"
                  @keydown.esc="editingTitle = false"
                />
              </form>
              <button
                v-else
                type="button"
                class="ov-title-trigger"
                :class="{ 'is-editable': myRole === 'owner' }"
                :title="myRole === 'owner' ? bi('点击重命名论文标题', 'Click to rename paper') : paper.title"
                @click="startEditTitle"
              >
                <span class="ov-title-text">{{ paper.title }}</span>
                <svg v-if="myRole === 'owner'" class="ov-title-edit-icon" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12 20h9M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" />
                </svg>
              </button>
              <span class="ov-role-tag" :class="`is-${myRole}`">{{ roleLabel(myRole) }}</span>
            </template>

            <span
              class="ov-save-badge"
              :class="syncBadge.cls"
              :title="lastSavedAt ? bi(`服务器确认保存于 ${new Date(lastSavedAt).toLocaleTimeString(intlLocale)}`, `Confirmed saved at ${new Date(lastSavedAt).toLocaleTimeString(intlLocale)}`) : ''"
            >
              <span class="ui-dot" :class="{ 'is-pulse': syncStatus === 'saving' || syncStatus === 'offline_dirty' }" aria-hidden="true" />
              <span>{{ syncBadge.text }}</span>
            </span>
          </div>

          <div class="ov-studio-header-right">
            <div class="ui-segmented ov-layout-segmented" role="group" :aria-label="bi('视图布局', 'Editor layout')">
              <button
                type="button"
                :class="{ active: !historyMode && layoutMode === 'editor' }"
                :title="bi('仅源码编辑', 'Editor only')"
                @click="historyMode = false; layoutMode = 'editor'"
              >
{{ bi('源码', 'Code') }}
</button>
              <button
                type="button"
                :class="{ active: !historyMode && layoutMode === 'split' }"
                :title="bi('源码与 PDF 分屏', 'Split view')"
                @click="historyMode = false; layoutMode = 'split'"
              >
{{ bi('分屏', 'Split') }}
</button>
              <button
                type="button"
                :class="{ active: !historyMode && layoutMode === 'pdf' }"
                :title="bi('仅 PDF 预览', 'PDF only')"
                @click="historyMode = false; layoutMode = 'pdf'"
              >
PDF
</button>
            </div>

            <button
              type="button"
              class="ov-header-btn is-ai-toggle"
              :class="{ active: aiOpen && !historyMode }"
              :title="bi('打开论文协作 AI 写作助手', 'Open Paper Studio AI Copilot')"
              @click="toggleAiDrawer"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9Z" /><path d="M19 16v4M17 18h4" /></svg>
              <span>{{ bi('AI 助手', 'AI') }}</span>
            </button>

            <button
              type="button"
              class="ov-header-btn"
              :class="{ active: reviewOpen && !historyMode }"
              @click="toggleReviewDrawer"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2Z" /></svg>
              <span>{{ bi('审阅', 'Review') }}</span>
              <span v-if="openCommentCount" class="ov-mini-pill">{{ openCommentCount }}</span>
            </button>

            <button
              type="button"
              class="ov-header-btn"
              :class="{ active: historyMode }"
              @click="historyMode = !historyMode"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></svg>
              <span>{{ bi('历史', 'History') }}</span>
            </button>

            <button
              v-if="paper"
              type="button"
              class="ov-header-icon-btn"
              :title="bi('论文工作区设置（编辑器 / 编译入口 / 协作显示）', 'Paper Studio Settings')"
              @click="settingsDialog?.open()"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09c-.66 0-1.25.4-1.51 1Z" /></svg>
            </button>

            <span class="ov-head-sep" aria-hidden="true" />

            <div v-if="uniquePresence.length" class="paper-presence-stack" :aria-label="bi('在线协作者', 'Online collaborators')">
              <span
                v-for="u in uniquePresence"
                :key="u.user_id"
                class="paper-presence-avatar"
                :style="{ '--presence-color': u.color }"
                :title="`${u.username} (${roleLabel(u.role)})`"
              >
                {{ u.username.slice(0, 1).toUpperCase() }}
              </span>
            </div>

            <button
              v-if="paper"
              type="button"
              class="ov-header-btn is-share"
              :data-tooltip="bi('邀请合作者共同编辑：按成员分配编辑 / 审阅 / 只读权限，支持实时协同。', 'Invite collaborators to edit together with per-member edit / review / view permissions.')"
              @click="membersDialog?.open()"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3.5" /><path d="M2 20a7 7 0 0 1 14 0" /><path d="M19 8v6M16 11h6" /></svg>
              <span>{{ bi('共享', 'Share') }}</span>
            </button>

            <details v-if="paper" ref="compactTools" class="ov-compact-tools" @keydown.esc.stop="closeCompactTools">
              <summary :aria-label="bi('更多论文操作', 'More paper actions')" data-tooltip="">
                <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1" /><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /></svg>
              </summary>
              <div class="ov-compact-tools-list">
                <button type="button" @click="closeCompactTools(); historyMode = !historyMode">{{ historyMode ? bi('返回编辑', 'Back to editing') : bi('版本历史', 'Version history') }}</button>
                <button type="button" @click="closeCompactTools(); membersDialog?.open()">{{ bi('共享与成员', 'Sharing & members') }}</button>
                <button type="button" @click="closeCompactTools(); settingsDialog?.open()">{{ bi('论文设置', 'Paper settings') }}</button>
              </div>
            </details>

            <button
              v-if="paper && canWrite"
              type="button"
              class="ov-recompile-btn"
              :disabled="compiling || detail?.latest_compile?.status === 'queued' || detail?.latest_compile?.status === 'running' || !detail?.compiler_ready"
              :title="!detail?.compiler_ready ? bi('隔离 XeLaTeX 编译容器暂未就绪', 'XeLaTeX sandbox unavailable') : bi('固化当前源码并执行 XeLaTeX 编译 (Ctrl+Enter)', 'Freeze source & compile with XeLaTeX (Ctrl+Enter)')"
              @click="triggerCompile"
            >
              <span v-if="compiling || detail?.latest_compile?.status === 'queued' || detail?.latest_compile?.status === 'running'" class="paper-btn-spinner" aria-hidden="true" />
              <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8" /><path d="M21 3v5h-5" /></svg>
              <span>{{ compiling || detail?.latest_compile?.status === 'queued' || detail?.latest_compile?.status === 'running' ? bi('编译中…', 'Compiling…') : bi('编译 PDF', 'Compile') }}</span>
            </button>
          </div>
        </header>

        <nav v-if="!historyMode && detail && paper && !studioLoading" class="paper-compact-switcher" :aria-label="bi('论文工作区视图', 'Paper workspace views')">
          <div class="ui-segmented ov-compact-5">
            <button type="button" :class="{ active: compactPane === 'files' }" :aria-pressed="compactPane === 'files'" @click="selectCompactPane('files')">{{ bi('文件', 'Files') }}</button>
            <button type="button" :class="{ active: compactPane === 'editor' }" :aria-pressed="compactPane === 'editor'" @click="selectCompactPane('editor')">{{ bi('源码', 'Code') }}</button>
            <button type="button" :class="{ active: compactPane === 'pdf' }" :aria-pressed="compactPane === 'pdf'" @click="selectCompactPane('pdf')">PDF</button>
            <button type="button" :class="{ active: compactPane === 'review' }" :aria-pressed="compactPane === 'review'" @click="selectCompactPane('review')">{{ bi('评阅', 'Review') }}<span v-if="openCommentCount" class="ov-mini-pill">{{ openCommentCount }}</span></button>
            <button type="button" :class="{ active: compactPane === 'ai' }" :aria-pressed="compactPane === 'ai'" @click="selectCompactPane('ai')">AI</button>
          </div>
        </nav>

        <div v-if="studioLoading" class="paper-studio-loading" role="status">
          <span class="thinking-shimmer-text">{{ bi('正在加载论文目录、文档大纲、协同状态与最新 PDF…', 'Loading files, outline, Yjs sync & latest PDF…') }}</span>
        </div>

        <!-- FULL-WIDTH HISTORY & DIFF MODE -->
        <div v-else-if="detail && paper && historyMode" class="ov-history-stage">
          <div class="ov-history-banner">
            <div class="ov-history-banner-copy">
              <b>{{ bi('版本历史与差异比对', 'Version History & Diff Comparison') }}</b>
              <span class="small muted">{{ bi('恢复旧版本时将生成全新版本并同步给所有协作者，完整保留历史追溯链路。', 'Restoring generates a new version and syncs live to all collaborators without erasing history.') }}</span>
            </div>
            <button type="button" class="ov-btn-emerald is-sm" @click="historyMode = false">
              ← {{ bi('返回编辑器', 'Back to Editor') }}
            </button>
          </div>
          <div class="ov-history-body">
            <PaperVersionsPanel
              :paper-id="paper.id"
              :my-role="myRole"
              :tree-version="paper.tree_version"
              :versions="versions"
              @version-created="refreshVersions"
              @version-restored="onVersionRestored"
              @error="msg => (error = msg)"
              @toast="msg => (toast = msg)"
            />
          </div>
        </div>

        <!-- MAIN ALIGNED 3-PANE IDE WORKSPACE -->
        <div
          v-else-if="detail && paper"
          ref="ideWorkspaceRef"
          class="ov-ide-workspace"
          :style="ideGridStyle"
          :data-layout="layoutMode"
          :data-left-open="leftSidebarOpen"
          :data-review-open="reviewOpen"
          :data-ai-open="aiOpen"
          :data-compact-pane="compactPane"
          :data-resizing="resizingSide || undefined"
        >
<!-- LEFT DUAL SIDEBAR: FILE TREE (TOP) + LIVE FILE OUTLINE (BOTTOM) -->
          <aside
            class="ov-left-sidebar"
            :class="{ 'is-collapsed': !leftSidebarOpen }"
            :aria-hidden="!leftSidebarOpen"
            :inert="!leftSidebarOpen"
            :aria-label="bi('文件树与文档大纲', 'File tree and outline')"
          >
            <div class="ov-left-sidebar-inner">
              <div class="ov-tree-section">
                <div class="ov-subpane-head">
                  <b>{{ bi('文件树', 'File tree') }}</b>
                  <div v-if="canWrite" class="paper-tree-tools">
                    <input ref="fileUploadInput" type="file" class="sr-only" @change="onUploadSingleFile" />
                    <button type="button" class="ov-tiny-icon-btn" :title="bi('新建文件', 'New file')" @click="openFileDialog('create')">
                      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
                    </button>
                    <button type="button" class="ov-tiny-icon-btn" :title="bi('上传文件', 'Upload file')" @click="fileUploadInput?.click()">
                      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12" /></svg>
                    </button>
                  </div>
                </div>

                <div class="ov-tree-scroll">
                  <div v-for="group in groupedFiles" :key="group.folder || '__root'" class="paper-folder-group">
                    <button
                      v-if="group.folder"
                      type="button"
                      class="paper-folder-toggle"
                      @click="collapsedFolders = { ...collapsedFolders, [group.folder]: !collapsedFolders[group.folder] }"
                    >
                      <span class="paper-folder-chevron" :class="{ collapsed: !!collapsedFolders[group.folder] }" aria-hidden="true">▾</span>
                      <span class="mono">{{ group.folder }}/</span>
                    </button>
                    <ul v-show="!group.folder || !collapsedFolders[group.folder]" class="paper-file-list">
                      <li
                        v-for="entry in group.items"
                        :key="entry.id"
                        class="paper-file-row"
                        :class="{ active: activeFileId === entry.id }"
                      >
                        <button type="button" class="paper-file-btn" :title="entry.path" @click="selectFile(entry)">
                          <span class="paper-file-ext" :data-ext="fileBadgeKind(entry)">{{ fileBadgeKind(entry) }}</span>
                          <span class="paper-file-name">{{ fileBasename(entry.path) }}</span>
                          <span v-if="entry.is_main" class="paper-main-star" :title="bi('主编译入口', 'Main compile entry')">★</span>
                        </button>
                        <div v-if="canWrite" class="paper-file-hover-actions">
                          <button
                            v-if="!entry.is_main && entry.kind === 'text' && entry.path.toLowerCase().endsWith('.tex')"
                            type="button"
                            class="paper-file-mini-act"
                            :title="bi('设为编译主入口', 'Set as main entry')"
                            @click.stop="setMainFile(entry)"
                          >
★
</button>
                          <button
                            type="button"
                            class="paper-file-mini-act"
                            :title="bi('重命名或移动', 'Rename / Move')"
                            @click.stop="openFileDialog('rename', entry)"
                          >
✎
</button>
                          <button
                            v-if="!entry.is_main"
                            type="button"
                            class="paper-file-mini-act is-danger"
                            :title="bi('删除文件', 'Delete file')"
                            @click.stop="openFileDialog('delete', entry)"
                          >
×
</button>
                        </div>
                      </li>
                    </ul>
                  </div>
                </div>
              </div>

              <!-- LIVE FILE OUTLINE (Bottom Half, toggleable via Settings) -->
              <div v-if="paperSettings.showOutline" class="ov-outline-section" :class="{ collapsed: outlineCollapsed }">
                <button
                  type="button"
                  class="ov-subpane-head ov-outline-toggle"
                  :aria-expanded="!outlineCollapsed"
                  @click="outlineCollapsed = !outlineCollapsed"
                >
                  <span class="ov-outline-head-left">
                    <span class="paper-folder-chevron" :class="{ collapsed: outlineCollapsed }" aria-hidden="true">▾</span>
                    <b>{{ bi('文档大纲', 'File outline') }}</b>
                  </span>
                  <span v-if="outlineItems.length" class="ov-outline-count">{{ outlineItems.length }}</span>
                </button>

                <div v-show="!outlineCollapsed" class="ov-outline-scroll">
                  <div v-if="!outlineItems.length" class="ov-outline-empty">
                    {{ bi('当前文件未检测到 \\section 章节结构。', 'No \\section headings in active file.') }}
                  </div>
                  <ul v-else class="ov-outline-list">
                    <li v-for="item in outlineItems" :key="item.id">
                      <button
                        type="button"
                        class="ov-outline-item"
                        :class="`level-${item.level}`"
                        :title="`L${item.line}: ${item.title}`"
                        @click="jumpToOutline(item)"
                      >
                        <span class="ov-outline-title">{{ item.title }}</span>
                        <span class="ov-outline-line">{{ item.line }}</span>
                      </button>
                    </li>
                  </ul>
                </div>
              </div>
            </div>
          </aside>

          <div
            v-if="leftSidebarOpen"
            class="paper-splitter"
            :class="{ 'is-active': resizingSide === 'left' }"
            role="separator"
            aria-orientation="vertical"
            :aria-label="bi('调整文件树宽度', 'Resize file sidebar')"
            :title="bi('拖拽调整文件树宽度，双击恢复默认', 'Drag to resize sidebar, double-click to reset')"
            @pointerdown="startResize('left', $event)"
            @dblclick="resetResize('left')"
          />

          <!-- CENTER: LATEX CODE EDITOR -->
          <main v-show="layoutMode !== 'pdf'" class="ov-editor-pane">
            <PaperLatexEditor
              ref="editorRef"
              :paper-id="paper.id"
              :file="activeFile"
              :open-tabs="openTabs"
              :ytext="activeYText"
              :readonly="!canWrite"
              :current-user-id="currentUserId"
              :collaborators="presence"
              :comments="comments"
              :diagnostics="latestDiagnostics"
              :sync-ready="activeFileSynced"
              :bibliographies="files.filter(f => f.path.toLowerCase().endsWith('.bib'))"
              :has-synctex="paperSettings.synctex && Boolean(detail.last_successful_compile?.has_synctex)"
              @create-review="onCreateReviewDraft"
              @ask-ai="onAskAiFromEditor"
              @awareness="onEditorAwareness"
              @local-edit="scheduleAutoCompile"
              @compile="triggerCompile"
              @snapshot="onManualSnapshotShortcut"
              @synctex-forward="handleSynctexForward"
              @select-comment="onSelectCommentFromEditor"
              @select-tab="tab => selectFile(tab)"
              @close-tab="closeFileTab"
              @outline-change="items => (outlineItems = items)"
            />
          </main>

          <!-- OPTIONAL CONTEXTUAL REVIEW COLUMN (Silky GPU Slide Drawer) -->
          <aside
            class="ov-review-drawer"
            :class="{ 'is-collapsed': !reviewOpen }"
            :aria-hidden="!reviewOpen"
            :inert="!reviewOpen"
            :aria-label="bi('审阅批注与修改建议', 'Review comments and suggestions')"
          >
            <div class="ov-drawer-inner">
              <div class="ov-subpane-head">
                <b>{{ bi('审阅与修改建议', 'Review & Suggestions') }}</b>
                <button type="button" class="ov-tiny-icon-btn" :aria-label="bi('收起审阅栏', 'Close review panel')" @click="closeReviewDrawer">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
                </button>
              </div>
              <PaperReviewPanel
                :paper-id="paper.id"
                :my-role="myRole"
                :current-user-id="currentUserId"
                :comments="comments"
                :draft-selection="draftSelection"
                :highlighted-comment-id="highlightedCommentId"
                @clear-draft="draftSelection = null"
                @comment-updated="onCommentUpdated"
                @jump-comment="jumpToComment"
                @error="msg => (error = msg)"
                @toast="msg => (toast = msg)"
              />
            </div>
          </aside>

          <!-- OPTIONAL CONTEXTUAL AI ASSISTANT COLUMN (Silky GPU Slide Drawer) -->
          <aside
            class="ov-review-drawer ov-ai-drawer"
            :class="{ 'is-collapsed': !aiOpen }"
            :aria-hidden="!aiOpen"
            :inert="!aiOpen"
            :aria-label="bi('论文协作 AI 写作助手', 'Paper Studio AI Copilot')"
          >
            <div class="ov-drawer-inner">
              <PaperAiPanel
                ref="aiPanelRef"
                :paper-id="paper.id"
                :my-role="myRole"
                :active-file-path="activeFile?.path || paper.main_file"
                :get-active-file-text="() => editorRef?.getCurrentText() ?? null"
                :has-compile-issues="compileErrorCount > 0 || detail.latest_compile?.status === 'failed' || detail.latest_compile?.status === 'timeout'"
                @close="closeAiDrawer"
                @open-settings="tab => openSettingsTab(tab)"
                @apply-action="handleAiApplyAction"
                @jump-file-line="jumpToFileLine"
                @error="msg => (error = msg)"
                @toast="msg => (toast = msg)"
              />
            </div>
          </aside>

          <div
            v-if="layoutMode === 'split'"
            class="paper-splitter"
            :class="{ 'is-active': resizingSide === 'pdf' }"
            role="separator"
            aria-orientation="vertical"
            :aria-label="bi('调整 PDF 预览宽度', 'Resize PDF preview')"
            :title="bi('拖拽调整 PDF 预览宽度，双击恢复默认', 'Drag to resize PDF pane, double-click to reset')"
            @pointerdown="startResize('pdf', $event)"
            @dblclick="resetResize('pdf')"
          />

          <!-- RIGHT: DEDICATED FULL-HEIGHT PDF PREVIEW & COMPILE BAR -->
          <aside v-show="layoutMode !== 'editor'" class="ov-pdf-pane">
            <PaperPdfPanel
              ref="pdfPanelRef"
              :paper-id="paper.id"
              :my-role="myRole"
              :can-download="canDownload"
              :compact-preview-active="compactPane === 'pdf' || layoutMode === 'pdf'"
              :current-version-number="paper.current_version_number"
              :latest-compile="detail.latest_compile"
              :last-successful-compile="detail.last_successful_compile"
              :compiler-ready="detail.compiler_ready"
              :compiling="compiling"
              @compile="triggerCompile"
              @jump-diagnostic="jumpToDiagnostic"
              @download-source="downloadSourceZip"
              @ask-ai-diagnose="onAskAiDiagnoseBuild"
              @synctex-forward-request="() => handleSynctexForward()"
              @synctex-inverse="handleSynctexInverse"
              @page-width="value => (pdfPageWidth = value)"
              @error="msg => (error = msg)"
              @toast="msg => (toast = msg)"
            />
          </aside>
        </div>

        <PaperMembersDialog
          v-if="detail && paper"
          ref="membersDialog"
          :paper-id="paper.id"
          :paper-title="paper.title"
          :my-role="myRole"
          :members="detail.members"
          :invitations="detail.invitations"
          @updated="refreshMetadata"
        />

        <PaperSettingsDialog
          v-if="detail && paper"
          ref="settingsDialog"
          :paper-title="paper.title"
          :main-file="paper.main_file"
          :files="files"
          :my-role="myRole"
          :compiler-ready="detail.compiler_ready"
          @change-main-file="setMainFile"
          @toast="msg => (toast = msg)"
        />

        <!-- FILE CREATE / RENAME / DELETE DIALOG -->
        <dialog ref="fileActionDialog" class="project-dialog paper-modal-dialog" @cancel="fileActionBusy && $event.preventDefault()">
          <div class="dialog-header">
            <div class="dialog-header-copy">
              <h2>
                {{
                  fileActionKind === 'create'
                    ? bi('新建论文文件', 'New Paper File')
                    : fileActionKind === 'rename'
                      ? bi('重命名或移动文件', 'Rename or Move File')
                      : bi(`删除文件「${fileActionTarget?.path ?? ''}」？`, `Delete "${fileActionTarget?.path ?? ''}"?`)
                }}
              </h2>
            </div>
            <button type="button" class="dialog-close" :disabled="fileActionBusy" @click="closeDialogWithMotion(fileActionDialog)">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
            </button>
          </div>
          <form class="paper-modal-body" @submit.prevent="submitFileAction">
            <label v-if="fileActionKind === 'create' || fileActionKind === 'rename'" class="paper-field">
              <span class="paper-field-label">{{ bi('相对路径（可使用子目录，如 sections/method.tex）', 'Relative path (e.g. sections/method.tex)') }}</span>
              <input v-model="filePathInput" type="text" maxlength="240" class="mono" required />
            </label>
            <p v-else class="small muted">
              {{ bi('删除后当前工作区将移除该文件；已保存的历史版本快照中仍保留副本。', 'The file will be removed from the workspace. Historical snapshots keep their copies.') }}
            </p>
            <div class="dialog-actions">
              <button type="button" :disabled="fileActionBusy" @click="closeDialogWithMotion(fileActionDialog)">{{ bi('取消', 'Cancel') }}</button>
              <button
                type="submit"
                :class="fileActionKind === 'delete' ? 'button-danger' : 'ov-btn-emerald'"
                :disabled="fileActionBusy"
              >
                {{
                  fileActionBusy
                    ? bi('处理中…', 'Working…')
                    : fileActionKind === 'delete'
                      ? bi('确认删除', 'Delete')
                      : bi('确认', 'Confirm')
                }}
              </button>
            </div>
          </form>
        </dialog>

        <!-- DIRECTORY TREE CONFLICT DIALOG -->
        <dialog ref="treeConflictDialog" class="project-dialog paper-modal-dialog">
          <div class="dialog-header">
            <div class="dialog-header-copy">
              <h2>{{ bi('目录版本冲突 · 其他协作者刚刚修改了目录', 'Directory Version Conflict') }}</h2>
              <p class="small muted">
                {{ bi('服务端已按目录顺序拦截本次操作，并保留了您的待处理请求供对比核对。', 'Another collaborator updated the file tree. Your pending action is preserved below.') }}
              </p>
            </div>
            <button type="button" class="dialog-close" @click="closeDialogWithMotion(treeConflictDialog)">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
            </button>
          </div>
          <div v-if="treeConflict" class="paper-modal-body">
            <div class="paper-conflict-grid is-two">
              <div class="paper-conflict-pane">
                <span class="ui-pill ui-pill-warning">{{ bi(`您的待处理操作（基于 r${treeConflict.conflict.expected_tree_version}）`, `Pending Action (from r${treeConflict.conflict.expected_tree_version})`) }}</span>
                <p class="mono paper-conflict-summary">
                  <template v-if="treeConflict.pendingAction.kind === 'create'">+ {{ treeConflict.pendingAction.path }}</template>
                  <template v-else-if="treeConflict.pendingAction.kind === 'rename'">{{ treeConflict.pendingAction.oldPath }} → {{ treeConflict.pendingAction.newPath }}</template>
                  <template v-else-if="treeConflict.pendingAction.kind === 'delete'">− {{ treeConflict.pendingAction.path }}</template>
                  <template v-else>★ {{ treeConflict.pendingAction.path }}</template>
                </p>
              </div>
              <div class="paper-conflict-pane">
                <span class="ui-pill ui-pill-accent">{{ bi(`服务端最新目录（r${treeConflict.conflict.current_tree_version}）`, `Latest Server Tree (r${treeConflict.conflict.current_tree_version})`) }}</span>
                <ul class="paper-inspect-tree">
                  <li v-for="f in treeConflict.conflict.files" :key="f.id">
                    <span class="mono">{{ f.path }}</span>
                    <span v-if="f.is_main" class="ui-pill ui-pill-accent">★</span>
                  </li>
                </ul>
              </div>
            </div>
            <div class="dialog-actions">
              <button type="button" @click="treeConflictDialog?.close(); treeConflict = null">{{ bi('放弃操作（保留最新目录）', 'Discard & Keep Latest') }}</button>
              <button type="button" class="ov-btn-emerald" @click="retryAfterTreeConflict">{{ bi('基于最新目录重新执行', 'Retry on Latest Tree') }}</button>
            </div>
          </div>
        </dialog>
      </template>
    </section>
  </div>
</template>
