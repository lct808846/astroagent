<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import { projectsApi } from '../api/projects'
import { conversationExport, orderedConversations, readPinnedConversations, saveConversationExport, savePinnedConversations } from '../conversation-tools'
import { useProjects } from '../stores/projects'
import { useI18n } from '../stores/locale'
import { useWorkbench } from '../stores/workbench'
import type { Conversation, Project } from '../types'
import BrandMark from './BrandMark.vue'
import CreateProjectDialog from './CreateProjectDialog.vue'
import MoveConversationDialog from './MoveConversationDialog.vue'
import ProjectDeleteDialog from './ProjectDeleteDialog.vue'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import WorkspaceAccountMenu from './WorkspaceAccountMenu.vue'

const props = defineProps<{ activeProjectId?: string }>()
const emit = defineEmits<{
  create: []
  close: []
  removed: [ids: string[]]
  'select-project': [projectId: string]
  'manage-project': [projectId: string, tab: 'context' | 'snapshots' | 'manage']
  'project-deleted': [projectId: string]
}>()
const store = useWorkbench(), projectsStore = useProjects(), router = useRouter(), route = useRoute()
const { bi, intlLocale } = useI18n()
const recentKey = 'astroagent.workbench.sidebar.recent.v1'
const projectsKey = 'astroagent.workbench.sidebar.projects.v1'
const expandedKey = 'astroagent.workbench.sidebar.expandedProjects.v1'
const recentOpen = ref(false)
const recentToggledByUser = ref(false)
const projectsOpen = ref(true)
const expandedProjects = ref<Record<string, boolean>>({})
type ConversationEntry = 'project' | 'recent'
const openedConversationEntry = ref<{ id: string; section: ConversationEntry } | null>(null)
try {
  const storedRecent = localStorage.getItem(recentKey)
  recentOpen.value = storedRecent === 'open'
  if (storedRecent === 'open' || storedRecent === 'closed') recentToggledByUser.value = true
  projectsOpen.value = localStorage.getItem(projectsKey) !== 'closed'
  const saved: unknown = JSON.parse(localStorage.getItem(expandedKey) || '[]')
  if (Array.isArray(saved)) {
    expandedProjects.value = Object.fromEntries(
      saved.filter(id => typeof id === 'string').slice(0, 20).map(id => [id, true]),
    )
  }
} catch { /* Use collapsed groups when browser storage is unavailable. */ }
watch([projectsOpen, recentOpen], ([projects, recent]) => {
  try {
    localStorage.setItem(projectsKey, projects ? 'open' : 'closed')
    localStorage.setItem(recentKey, recent ? 'open' : 'closed')
  } catch { /* Keep the current state in memory. */ }
})
watch(expandedProjects, expanded => {
  const ids = Object.keys(expanded).filter(id => expanded[id])
  try {
    localStorage.setItem(expandedKey, JSON.stringify(ids.slice(-20)))
  } catch { /* Keep the current state in memory. */ }
})
const compactDrawer = ref(false), accountView = ref(false)
const accountBack = ref<HTMLButtonElement | null>(null), historyBottom = ref<HTMLElement | null>(null)
let drawerMedia: MediaQueryList | undefined

function updateDrawerMode() {
  compactDrawer.value = drawerMedia?.matches ?? false
  if (!compactDrawer.value) accountView.value = false
}

function showAccountView() {
  if (!compactDrawer.value || store.panel !== 'history') return
  closeMenu(false)
  closeProjectMenu(false)
  accountView.value = true
  void nextTick(() => accountBack.value?.focus({ preventScroll: true }))
}

function returnFromAccount() {
  accountView.value = false
  void nextTick(() => historyBottom.value?.querySelector<HTMLButtonElement>('.sidebar-user-card')?.focus({ preventScroll: true }))
}

function handleDrawerEscape(event: KeyboardEvent) {
  if (accountView.value) {
    event.preventDefault()
    event.stopPropagation()
    returnFromAccount()
  } else if (selecting.value) stopSelection()
  else emit('close')
}
const expandedAllProjects = ref<Record<string, boolean>>({})
const pins = ref<string[]>(readPinnedConversations()), selecting = ref(false), selected = ref<string[]>([])
const recentVisible = computed(() => recentOpen.value || selecting.value)
const selectionToggle = ref<HTMLButtonElement | null>(null), selectionExit = ref<HTMLButtonElement | null>(null)
const busy = ref(false), message = ref(''), error = ref('')
const actionToast = ref('')
const scrolling = ref(false)
const listScroller = ref<HTMLElement | null>(null), listContent = ref<HTMLElement | null>(null)
const scrollMetrics = ref({ height: 0, content: 0, offset: 0 }), draggingScrollbar = ref(false)
const listScrollable = computed(() => scrollMetrics.value.content > scrollMetrics.value.height + 1)
const thumbHeight = computed(() => {
  const { height, content } = scrollMetrics.value
  return Math.min(height, Math.max(32, Math.min(96, height * height / Math.max(1, content))))
})
const thumbTop = computed(() => {
  const { height, content, offset } = scrollMetrics.value
  return Math.max(0, Math.min(height - thumbHeight.value, offset / Math.max(1, content - height) * (height - thumbHeight.value)))
})
let listObserver: ResizeObserver | undefined
let scrollDrag: { pointer: number; y: number; offset: number } | null = null
let scrollTimer: ReturnType<typeof setTimeout> | undefined
let measureFrame = 0
function isCoarsePointer() {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches
}
function measureList() {
  const element = listScroller.value
  if (!element) return
  const height = element.clientHeight
  const content = element.scrollHeight
  const offset = element.scrollTop
  const prev = scrollMetrics.value
  if (prev.height !== height || prev.content !== content || prev.offset !== offset) {
    scrollMetrics.value = { height, content, offset }
  }
}
function scheduleMeasureList() {
  if (measureFrame) return
  measureFrame = requestAnimationFrame(() => {
    measureFrame = 0
    measureList()
  })
}
function revealScrollbar() {
  if (isCoarsePointer() && !scrollDrag) return
  scheduleMeasureList()
  if (!scrolling.value) scrolling.value = true
  clearTimeout(scrollTimer)
  scrollTimer = setTimeout(() => { scrolling.value = false }, 900)
}
function beginScrollDrag(event: PointerEvent) {
  const element = listScroller.value
  if (event.button !== 0 || !element) return
  event.preventDefault()
  const rail = event.currentTarget as HTMLElement
  measureList()
  if (!(event.target instanceof Element && event.target.closest('.history-scroll-thumb'))) {
    const travel = scrollMetrics.value.height - thumbHeight.value
    element.scrollTop = Math.max(0, event.clientY - rail.getBoundingClientRect().top - thumbHeight.value / 2) / Math.max(1, travel) * (element.scrollHeight - element.clientHeight)
  }
  scrollDrag = { pointer: event.pointerId, y: event.clientY, offset: element.scrollTop }
  draggingScrollbar.value = true
  rail.setPointerCapture(event.pointerId)
  revealScrollbar()
}
function moveScrollDrag(event: PointerEvent) {
  if (!scrollDrag || scrollDrag.pointer !== event.pointerId || !listScroller.value) return
  const { height, content } = scrollMetrics.value
  listScroller.value.scrollTop = scrollDrag.offset + (event.clientY - scrollDrag.y) / Math.max(1, height - thumbHeight.value) * (content - height)
  revealScrollbar()
}
function endScrollDrag(event: PointerEvent) {
  if (!scrollDrag || scrollDrag.pointer !== event.pointerId) return
  scrollDrag = null; draggingScrollbar.value = false
  const rail = event.currentTarget as HTMLElement
  if (rail.hasPointerCapture(event.pointerId)) rail.releasePointerCapture(event.pointerId)
  revealScrollbar()
}
const menuId = ref(''), menu = ref<HTMLElement | null>(null), menuPosition = ref({ left: '0px', top: '0px' })
const projectMenuId = ref(''), projectMenu = ref<HTMLElement | null>(null), projectMenuPosition = ref({ left: '0px', top: '0px' })
const dialog = ref<HTMLDialogElement | null>(null), action = ref<'' | 'rename' | 'delete' | 'export'>('')
const createProjectDialog = ref<InstanceType<typeof CreateProjectDialog> | null>(null)
const moveDialog = ref<InstanceType<typeof MoveConversationDialog> | null>(null)
const projectDeleteDialog = ref<InstanceType<typeof ProjectDeleteDialog> | null>(null)
const targets = ref<Conversation[]>([]), title = ref('')
let menuTrigger: HTMLButtonElement | null = null
let projectMenuTrigger: HTMLButtonElement | null = null
const conversations = computed(() => orderedConversations(store.conversations, pins.value))
const menuTarget = computed(() => store.conversations.find(item => item.id === menuId.value))
const projectMenuTarget = computed(() => projectsStore.customProjects.find(item => item.id === projectMenuId.value))
const locked = computed(() => busy.value || store.creating)
const projectOrder = ref<string[]>([])
const projectOrderKey = computed(() => projectsStore.ownerId
  ? 'astroagent.workbench.sidebar.projectOrder.v1:' + projectsStore.ownerId
  : '')
watch(projectOrderKey, key => {
  projectOrder.value = []
  if (!key) return
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(key) || '[]')
    if (Array.isArray(saved)) projectOrder.value = saved.filter(id => typeof id === 'string')
  } catch { /* Keep server order when storage is unavailable. */ }
}, { immediate: true })

function rememberProjectOrder(ids: string[]) {
  projectOrder.value = ids
  const key = projectOrderKey.value
  if (key) {
    try { localStorage.setItem(key, JSON.stringify(ids)) } catch { /* In-memory order still applies. */ }
  }
}

watch(
  [projectOrderKey, () => projectsStore.loaded, () => projectsStore.customProjects.map(project => project.id)],
  ([key, loaded, ids]) => {
    if (!key || !loaded) return
    const known = new Set(projectOrder.value)
    const added = ids.filter(id => !known.has(id))
    // API refreshes sort by last update. Freeze the current sidebar order, including before the first drag.
    if (added.length) rememberProjectOrder([...projectOrder.value, ...added])
  },
  { immediate: true },
)

const orderedProjects = computed(() => {
  const order = new Map(projectOrder.value.map((id, index) => [id, index]))
  return [...projectsStore.customProjects].sort((a, b) =>
    (order.get(a.id) ?? Number.MAX_SAFE_INTEGER) - (order.get(b.id) ?? Number.MAX_SAFE_INTEGER))
})
const dragSource = ref<{ kind: 'project' | 'chat'; id: string } | null>(null)
const dragTarget = ref<{ id: string; edge: 'before' | 'after' | 'into' } | null>(null)

function clearSidebarDrag() {
  dragSource.value = null
  dragTarget.value = null
}

function beginSidebarDrag(event: DragEvent, kind: 'project' | 'chat', id: string) {
  if (locked.value || selecting.value || !event.dataTransfer || (kind === 'chat' && store.running)) {
    event.preventDefault()
    return
  }
  dragSource.value = { kind, id }
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('application/x-astroagent-sidebar', kind)
}

function canDropOnProject(id: string) {
  const from = dragSource.value
  if (!from || locked.value || selecting.value) return false
  return from.kind === 'project' ? from.id !== id : !store.running && projectsStore.memberships[from.id] !== id
}

function dragOverProject(event: DragEvent, id: string) {
  if (!canDropOnProject(id) || !dragSource.value) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  const row = event.currentTarget as HTMLElement
  const bounds = row.getBoundingClientRect()
  const edge = dragSource.value.kind === 'chat' ? 'into'
    : event.clientY < bounds.top + bounds.height / 2 ? 'before' : 'after'
  if (dragTarget.value?.id !== id || dragTarget.value.edge !== edge) dragTarget.value = { id, edge }
}

function leaveProjectRow(event: DragEvent, id: string) {
  const row = event.currentTarget as HTMLElement
  if (event.relatedTarget instanceof Node && row.contains(event.relatedTarget)) return
  if (dragTarget.value?.id === id) dragTarget.value = null
}

function dropOnProject(event: DragEvent, id: string) {
  const from = dragSource.value
  const target = dragTarget.value
  if (!from || !target || target.id !== id || !canDropOnProject(id)) return
  event.preventDefault()
  clearSidebarDrag()
  if (from.kind === 'chat') {
    void moveDroppedConversation(from.id, id)
    return
  }
  const ids = [...new Set([...projectOrder.value, ...orderedProjects.value.map(project => project.id)])]
    .filter(pid => pid !== from.id)
  const index = ids.indexOf(id)
  if (index === -1) return
  ids.splice(index + (target.edge === 'after' ? 1 : 0), 0, from.id)
  rememberProjectOrder(ids)
}

async function moveDroppedConversation(conversationId: string, targetProjectId: string) {
  if (locked.value || store.running) return
  const owner = projectsStore.ownerId
  const sourceProjectId = projectsStore.memberships[conversationId] || null
  if (!owner || sourceProjectId === targetProjectId || !store.conversations.some(chat => chat.id === conversationId)) return
  busy.value = true
  error.value = ''
  try {
    const preview = await projectsApi.movePreview(targetProjectId, conversationId)
    if (projectsStore.ownerId !== owner) return
    if (preview.remove || preview.conversation_id !== conversationId
      || (preview.source_project_id || null) !== sourceProjectId
      || (projectsStore.memberships[conversationId] || null) !== sourceProjectId) {
      throw new Error(bi('对话归属已变化，请重新拖动。', 'The chat’s project changed. Drag it again.'))
    }
    if (preview.blocking_reasons?.length) {
      throw new Error(preview.blocking_reasons.join(bi('；', '; ')))
    }
    await projectsApi.move(targetProjectId, conversationId, {
      expected_revision: preview.expected_revision,
      expected_conversation_revision: preview.expected_conversation_revision,
      expected_metadata_revision: preview.expected_metadata_revision,
      expected_source_project_id: sourceProjectId,
      expected_source_revision: preview.expected_source_revision ?? null,
      expected_preview_digest: preview.preview_digest,
    })
    if (projectsStore.ownerId !== owner) return
    projectsStore.memberships = { ...projectsStore.memberships, [conversationId]: targetProjectId }
    if (sourceProjectId) projectsStore.invalidateProject(sourceProjectId)
    projectsStore.invalidateProject(targetProjectId)
    onConversationMoved({ conversationId, sourceProjectId, targetProjectId })
  } catch (failure) {
    if (projectsStore.ownerId === owner) {
      error.value = failure instanceof Error ? failure.message : bi('未能移动对话。', 'Could not move the chat.')
    }
  } finally {
    busy.value = false
  }
}

function closeMenu(focus = true) {
  const trigger = menuTrigger
  menuId.value = ''
  if (focus && trigger?.isConnected) trigger.focus({ preventScroll: true })
}
function closeProjectMenu(focus = true) {
  const trigger = projectMenuTrigger
  projectMenuId.value = ''
  if (focus && trigger?.isConnected) trigger.focus({ preventScroll: true })
}
async function openMenu(event: MouseEvent, id: string) {
  closeProjectMenu(false)
  if (menuId.value === id) { closeMenu(); return }
  menuTrigger = event.currentTarget as HTMLButtonElement
  menuId.value = id
  const rect = menuTrigger.getBoundingClientRect()
  menuPosition.value = { left: `${Math.max(8, Math.min(rect.right - 210, window.innerWidth - 218))}px`, top: `${Math.max(8, Math.min(rect.bottom + 6, window.innerHeight - 300))}px` }
  await nextTick()
  menu.value?.querySelector<HTMLElement>('button:not(:disabled), a')?.focus({ preventScroll: true })
}
async function openProjectMenu(event: MouseEvent, id: string) {
  closeMenu(false)
  if (projectMenuId.value === id) { closeProjectMenu(); return }
  projectMenuTrigger = event.currentTarget as HTMLButtonElement
  projectMenuId.value = id
  const rect = projectMenuTrigger.getBoundingClientRect()
  projectMenuPosition.value = { left: `${Math.max(8, Math.min(rect.right - 216, window.innerWidth - 224))}px`, top: `${Math.max(8, Math.min(rect.bottom + 6, window.innerHeight - 400))}px` }
  await nextTick()
  projectMenu.value?.querySelector<HTMLElement>('button:not(:disabled), a')?.focus({ preventScroll: true })
}
function menuKey(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); closeMenu(); return }
  const items = Array.from(menu.value?.querySelectorAll<HTMLElement>('button:not(:disabled), a') || [])
  const index = items.indexOf(document.activeElement as HTMLElement)
  if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    event.preventDefault()
    const position = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
    items[position]?.focus({ preventScroll: true })
  }
}
function projectMenuKey(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); closeProjectMenu(); return }
  const items = Array.from(projectMenu.value?.querySelectorAll<HTMLElement>('button:not(:disabled), a') || [])
  const index = items.indexOf(document.activeElement as HTMLElement)
  if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    event.preventDefault()
    const position = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
    items[position]?.focus({ preventScroll: true })
  }
}
function outside(event: PointerEvent) {
  if (!menuId.value && !projectMenuId.value) return
  if (event.target instanceof Node && !menu.value?.contains(event.target) && !menuTrigger?.contains(event.target)) closeMenu(false)
  if (event.target instanceof Node && !projectMenu.value?.contains(event.target) && !projectMenuTrigger?.contains(event.target)) closeProjectMenu(false)
}
function dismissMenu(event: Event) {
  if (!menuId.value && !projectMenuId.value) return
  if (event.target instanceof Node) {
    if (menu.value?.contains(event.target) || projectMenu.value?.contains(event.target)) return
    const trigger = menuId.value ? menuTrigger : projectMenuTrigger
    // A result or chat pane can finish scrolling without moving this fixed menu’s anchor.
    if (event.type === 'scroll' && trigger) {
      if (!event.target.contains(trigger)) return
      if (event.target instanceof Element) {
        const anchor = trigger.getBoundingClientRect(), viewport = event.target.getBoundingClientRect()
        if (viewport.height > 0 && (anchor.bottom <= viewport.top || anchor.top >= viewport.bottom)) {
          closeMenu(false)
          closeProjectMenu(false)
          return
        }
      }
      const rect = trigger.getBoundingClientRect()
      if (menuId.value) menuPosition.value = { left: `${Math.max(8, Math.min(rect.right - 210, window.innerWidth - 218))}px`, top: `${Math.max(8, Math.min(rect.bottom + 6, window.innerHeight - 300))}px` }
      else projectMenuPosition.value = { left: `${Math.max(8, Math.min(rect.right - 216, window.innerWidth - 224))}px`, top: `${Math.max(8, Math.min(rect.bottom + 6, window.innerHeight - 400))}px` }
      return
    }
  }
  closeMenu(false)
  closeProjectMenu(false)
}
function menuBlur(event: FocusEvent) {
  if (!(event.relatedTarget instanceof Node) || !menu.value?.contains(event.relatedTarget)) closeMenu(false)
}
function projectMenuBlur(event: FocusEvent) {
  if (!(event.relatedTarget instanceof Node) || !projectMenu.value?.contains(event.relatedTarget)) closeProjectMenu(false)
}
function persistPins(value: string[]) {
  pins.value = value
  if (!savePinnedConversations(value)) message.value = bi('浏览器无法保存置顶偏好，本次页面内仍有效。', 'Unable to save pinned preferences in browser storage; kept for this session.')
}
function togglePin() {
  const id = menuId.value
  if (!id) return
  persistPins(pins.value.includes(id) ? pins.value.filter(value => value !== id) : [id, ...pins.value])
  closeMenu()
}
async function openDialog(kind: 'rename' | 'delete' | 'export', values?: Conversation[]) {
  if (locked.value) return
  const choices = values || (menuTarget.value ? [menuTarget.value] : [])
  if (!choices.length) return
  targets.value = choices.map(value => ({ ...value }))
  title.value = choices[0]?.title || ''
  action.value = kind; error.value = ''; message.value = ''
  if (kind === 'delete') actionToast.value = ''
  closeMenu()
  await nextTick()
  dialog.value?.showModal()
}
async function openCreateProject() {
  if (locked.value) return
  error.value = ''; message.value = ''
  closeMenu(false)
  await createProjectDialog.value?.open()
}
async function onProjectCreated(payload: { project: Project; uploadedCount: number; startChat: boolean }) {
  projectsOpen.value = true
  if (payload.startChat) startProjectChat(payload.project.id)
  else chooseProject(payload.project.id)
}
function chooseProject(projectId: string) {
  closeProjectMenu(false)
  expandedProjects.value = { ...expandedProjects.value, [projectId]: true }
  emit('close')
  void router.push(`/projects/${projectId}`)
}
function manageProjectFromMenu(tab: 'context' | 'snapshots' | 'manage') {
  const id = projectMenuId.value
  if (!id) return
  closeProjectMenu(false)
  emit('manage-project', id, tab)
}
function visibleProjectConversations(projectId: string) {
  const all = projectConversations(projectId)
  if (expandedAllProjects.value[projectId] || all.length <= 6) return all
  const current = all.find(chat => chat.id === route.params.id)
  const first = all.slice(0, 6)
  return current && !first.includes(current) ? [...first.slice(0, 5), current] : first
}
const groupedConversations = computed(() => {
  const byProject = new Map<string, typeof conversations.value>()
  const standalone: typeof conversations.value = []
  for (const item of conversations.value) {
    const id = projectsStore.memberships[item.id]
    if (!id) {
      standalone.push(item)
      continue
    }
    const group = byProject.get(id)
    if (group) group.push(item)
    else byProject.set(id, [item])
  }
  return { byProject, standalone }
})
function projectConversations(projectId: string) {
  return groupedConversations.value.byProject.get(projectId) ?? []
}
watch(
  [() => projectsStore.loaded, () => projectsStore.customProjects.length, () => store.conversations.length],
  ([loaded, projectCount, convCount]) => {
    if (loaded && projectCount === 0 && convCount > 0 && !recentToggledByUser.value) {
      recentOpen.value = true
    }
  },
  { immediate: true },
)

async function openMoveConversation(conv?: Conversation) {
  const target = conv || menuTarget.value
  if (!target || locked.value) return
  closeMenu(false)
  await moveDialog.value?.open(target)
}

function onConversationMoved(payload: { conversationId: string; sourceProjectId: string | null; targetProjectId: string | null }) {
  if (payload.targetProjectId) {
    expandedProjects.value = { ...expandedProjects.value, [payload.targetProjectId]: true }
    actionToast.value = bi('已将对话移入所选项目。', 'Moved conversation into project.')
  } else {
    actionToast.value = bi('已将对话移出项目，转为独立对话。', 'Removed conversation from project.')
  }
}

function deleteProjectFromMenu() {
  const target = projectMenuTarget.value
  if (!target || locked.value) return
  closeProjectMenu()
  projectDeleteDialog.value?.open(target)
}

async function archiveProjectFromMenu() {
  const target = projectMenuTarget.value
  if (!target || locked.value) return
  closeProjectMenu(false)
  busy.value = true
  error.value = ''
  try {
    await projectsStore.archiveProject(target.id)
    actionToast.value = bi(`已归档项目「${target.name}」，可在「设置 → 数据管理」中恢复。`, `Archived project "${target.name}". Restore in Settings → Data.`)
    if (route.path === `/projects/${target.id}`) await router.push('/workbench')
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('归档项目失败，请重试。', 'Failed to archive project.')
  } finally {
    busy.value = false
  }
}
watch(() => props.activeProjectId, id => {
  if (id && expandedProjects.value[id] === undefined) {
    expandedProjects.value = { ...expandedProjects.value, [id]: true }
  }
}, { immediate: true })
function toggleProjects() {
  projectsOpen.value = !projectsOpen.value
  if (!projectsOpen.value) closeProjectMenu(false)
}
function toggleProjectExpand(projectId: string) {
  expandedProjects.value = { ...expandedProjects.value, [projectId]: !expandedProjects.value[projectId] }
}
function startProjectChat(projectId: string) {
  if (locked.value || store.running || store.loading || store.disconnectedRequest) return
  expandedProjects.value = { ...expandedProjects.value, [projectId]: true }
  emit('close')
  emit('select-project', projectId)
}
async function archiveOne(id = menuId.value) {
  if (locked.value || !id) return
  const item = store.conversations.find(value => value.id === id)
  if (!item) return
  busy.value = true; error.value = ''; message.value = ''; actionToast.value = ''
  closeMenu(false)
  try {
    const wasOpen = route.params.id === id
    await store.archiveConversation(id)
    persistPins(pins.value.filter(value => value !== id))
    actionToast.value = bi('会话已归档，可在「设置 → 数据管理」中恢复。', 'Conversation archived. Restore in Settings → Data.')
    if (wasOpen) await router.push('/workbench')
  } catch (e) { error.value = e instanceof Error ? e.message : bi('归档会话失败，请稍后重试。', 'Failed to archive conversation.') }
  finally { busy.value = false }
}
async function archiveSelected() {
  if (!selected.value.length || locked.value || store.running) return
  const ids = [...selected.value]
  busy.value = true; error.value = ''; message.value = ''; actionToast.value = ''
  const archivedIds: string[] = [], failures: string[] = []
  try {
    for (const id of ids) {
      const item = store.conversations.find(value => value.id === id)
      try {
        await store.archiveConversation(id)
        archivedIds.push(id)
      } catch (e) { failures.push(`${item?.title || id}: ${e instanceof Error ? e.message : bi('归档失败', 'Archive failed')}`) }
    }
    persistPins(pins.value.filter(id => !archivedIds.includes(id)))
    selected.value = ids.filter(id => !archivedIds.includes(id))
    if (!selected.value.length) selecting.value = false
    if (archivedIds.length) actionToast.value = bi(`已归档 ${archivedIds.length} 个会话，可在「设置 → 数据管理」中恢复。`, `Archived ${archivedIds.length} conversation(s). Restore in Settings → Data.`)
    error.value = failures.join('\n')
    if (typeof route.params.id === 'string' && archivedIds.includes(route.params.id)) await router.push('/workbench')
  } finally { busy.value = false }
}
async function enterSelection(ids: string[] = []) {
  selected.value = ids; selecting.value = true; closeMenu(false)
  await nextTick()
  selectionExit.value?.focus({ preventScroll: true })
}
function startSelection() { void enterSelection(menuId.value ? [menuId.value] : []) }
function stopSelection() {
  selecting.value = false; selected.value = []
  void nextTick(() => selectionToggle.value?.focus({ preventScroll: true }))
}
function toggleRecent() {
  recentToggledByUser.value = true
  recentOpen.value = !recentOpen.value
  if (!recentOpen.value) closeMenu(false)
}
function activeConversationEntry(id: string, section: ConversationEntry) {
  if (route.params.id !== id || selecting.value) return false
  const projectId = projectsStore.memberships[id]
  const projectVisible = Boolean(projectsOpen.value && projectId && expandedProjects.value[projectId])
  const recentVisibleNow = recentVisible.value
  const opened = openedConversationEntry.value
  if (opened?.id === id && (opened.section === 'project' ? projectVisible : recentVisibleNow)) {
    return opened.section === section
  }
  return section === (projectVisible ? 'project' : 'recent')
}
function openProjectConversation(event: MouseEvent, id: string) {
  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.defaultPrevented) return
  openedConversationEntry.value = { id, section: 'project' }
  emit('close')
}
function chooseConversation(id: string) {
  if (selecting.value) {
    selected.value = selected.value.includes(id) ? selected.value.filter(value => value !== id) : [...selected.value, id]
  } else {
    openedConversationEntry.value = { id, section: 'recent' }
    emit('close')
    if (route.params.id !== id) void router.push(`/conversations/${id}`)
  }
}
const selectionPinned = computed(() => selected.value.length > 0 && selected.value.every(id => pins.value.includes(id)))
function pinSelected() {
  if (!selected.value.length || locked.value) return
  persistPins(selectionPinned.value ? pins.value.filter(id => !selected.value.includes(id)) : [...selected.value, ...pins.value.filter(id => !selected.value.includes(id))])
}
function deleteSelected() { void openDialog('delete', conversations.value.filter(value => selected.value.includes(value.id))) }
function closeDialog() { if (!busy.value) void closeDialogWithMotion(dialog.value) }

async function execute() {
  if (locked.value || !targets.value.length) return
  busy.value = true; error.value = ''
  try {
    const target = targets.value[0]!
    if (action.value === 'rename') {
      if (!title.value.trim()) return
      const value = await api.rename(target.id, title.value.trim(), target.metadata_revision)
      store.conversations = store.conversations.map(item => item.id === value.id ? value : item)
      if (store.current?.id === value.id) { store.current.title = value.title; store.current.metadata_revision = value.metadata_revision }
      message.value = bi('会话已重命名。', 'Conversation renamed.')
    } else if (action.value === 'export') {
      const value = await conversationExport(target.id)
      saveConversationExport(target.id, value)
      message.value = bi('已导出会话 JSON，请核对内容后自行分享。', 'Conversation JSON exported. Review contents before sharing.')
    } else if (action.value === 'delete') {
      const removed: string[] = [], failures: string[] = []
      // Each server-confirmed deletion is reflected immediately; failed items stay selected.
      for (const item of targets.value) {
        try {
          await api.delete(item.id)
          removed.push(item.id)
          store.conversations = store.conversations.filter(value => value.id !== item.id)
          if (store.current?.id === item.id) { store.loadToken++; store.current = null; store.turns = []; store.selectedTurnId = '' }
          if (store.disconnectedRequest?.id === item.id) store.disconnectedRequest = null
        } catch (e) { failures.push(`${item.title}: ${e instanceof Error ? e.message : bi('删除状态未确认，请重新进入页面核对', 'Delete status unverified. Refresh to check.')}`) }
      }
      persistPins(pins.value.filter(id => !removed.includes(id)))
      selected.value = targets.value.filter(value => !removed.includes(value.id)).map(value => value.id)
      if (!selected.value.length) selecting.value = false
      if (removed.length) actionToast.value = bi(`已删除 ${removed.length} 个会话。`, `Deleted ${removed.length} conversation(s).`)
      error.value = failures.join('\n')
      emit('removed', removed)
    }
    dialog.value?.close()
    try { await store.refreshList() } catch (e) { error.value = `${error.value ? error.value + '\n' : ''}${e instanceof Error ? e.message : bi('会话列表同步失败，请稍后重试', 'Failed to refresh conversation list.')}` }
  } catch (e) { error.value = e instanceof Error ? e.message : bi('操作未确认，请稍后重试或重新进入页面核对。', 'Action unverified. Please reload and check.') }
  finally { busy.value = false }
}
watch(() => route.fullPath, () => { accountView.value = false; closeMenu(false); closeProjectMenu(false); if (!busy.value) dialog.value?.close() })
watch(() => store.panel, panel => { if (panel !== 'history') accountView.value = false })
watch(() => store.conversations, items => {
  selected.value = selected.value.filter(id => items.some(item => item.id === id))
  const remainingPins = pins.value.filter(id => items.some(item => item.id === id))
  if (remainingPins.length !== pins.value.length) persistPins(remainingPins)
  if (menuId.value && !items.some(item => item.id === menuId.value)) closeMenu(false)
})
onMounted(() => {
  if (typeof window.matchMedia === 'function') {
    drawerMedia = window.matchMedia('(max-width: 980px)')
    updateDrawerMode()
    drawerMedia.addEventListener('change', updateDrawerMode)
  }
  void projectsStore.load().catch(() => undefined)
  listObserver = new ResizeObserver(scheduleMeasureList)
  if (listScroller.value) listObserver.observe(listScroller.value)
  if (listContent.value) listObserver.observe(listContent.value)
  measureList()
  document.addEventListener('pointerdown', outside)
  window.addEventListener('resize', dismissMenu, { passive: true })
  window.addEventListener('scroll', dismissMenu, { capture: true, passive: true })
})
onBeforeUnmount(() => {
  drawerMedia?.removeEventListener('change', updateDrawerMode)
  listObserver?.disconnect()
  scrollDrag = null
  if (measureFrame) { cancelAnimationFrame(measureFrame); measureFrame = 0 }
  clearTimeout(scrollTimer)
  document.removeEventListener('pointerdown', outside)
  window.removeEventListener('resize', dismissMenu)
  window.removeEventListener('scroll', dismissMenu, true)
  dialog.value?.close()
})
</script>

<template>
  <aside class="history-panel" :class="{ 'is-selecting': selecting, 'is-scrolling': scrolling, 'is-dragging-scrollbar': draggingScrollbar }" :aria-label="bi('会话列表', 'Conversations')" @keydown.esc="handleDrawerEscape">
    <div class="mobile-drawer-head">
      <div v-if="accountView" class="mobile-drawer-account-head">
        <button ref="accountBack" type="button" class="history-icon-button mobile-drawer-account-back" :aria-label="bi('返回项目与会话', 'Back to projects and chats')" @click="returnFromAccount">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 6-6 6 6 6m-6-6h11" /></svg>
        </button>
        <b>{{ bi('账号', 'Account') }}</b>
      </div>
      <div v-else class="mobile-drawer-brand">
        <span class="mobile-drawer-emblem" aria-hidden="true">
          <BrandMark variant="mono" :size="16" />
        </span>
        <b>{{ bi('苍穹系统', 'Firmament') }}</b>
        <span class="mobile-drawer-sub">{{ bi('项目与会话', 'Projects & Chats') }}</span>
      </div>
      <button type="button" class="history-icon-button mobile-drawer-close" :aria-label="bi('关闭会话列表', 'Close sidebar')" @click="emit('close')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
      </button>
    </div>
    <div v-show="!accountView" class="history-top">
      <Transition name="history-mode">
        <button v-if="!selecting" key="create" class="new-conversation" :inert="selecting" :disabled="locked || store.loading || store.running || !!store.disconnectedRequest" @click="emit('create')"><span aria-hidden="true">＋</span>{{ store.creating ? bi('正在准备…', 'Preparing…') : bi('新建会话', 'New Chat') }}</button>
        <div v-else key="selection" class="history-selection-heading" :inert="!selecting"><span>{{ bi('选择会话', 'Select Chats') }} <small>{{ selected.length ? bi(`已选 ${selected.length} 个`, `${selected.length} selected`) : '' }}</small></span><button ref="selectionExit" class="history-icon-button" :disabled="locked" :aria-label="bi('退出多选', 'Exit selection')" :data-tooltip="bi('退出多选', 'Exit selection')" @click="stopSelection"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg></button></div>
      </Transition>
    </div>
    <div v-show="!accountView" class="history-scroll-shell">
      <div ref="listScroller" class="history-scroll" tabindex="0" :aria-label="bi('滚动浏览会话', 'Scroll conversations')" @scroll.passive="revealScrollbar">
        <div ref="listContent" class="history-scroll-content">
          <section v-if="!selecting" class="sidebar-projects" :aria-label="bi('科研项目', 'Research Projects')">
            <div class="history-list-heading">
              <button type="button" class="sidebar-section-toggle" :aria-expanded="projectsOpen" aria-controls="sidebar-project-list" @click="toggleProjects">
                <span class="history-label">{{ bi('项目', 'Projects') }}</span>
                <svg class="sidebar-chevron sidebar-section-chevron" :class="{ open: projectsOpen }" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
              </button>
              <button type="button" class="history-icon-button sidebar-projects-add" :disabled="locked || projectsStore.customProjects.length >= 20" :aria-label="bi('新建科研项目', 'New project')" :data-tooltip="bi('新建科研项目', 'New research project')" @click="openCreateProject">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
              </button>
            </div>
            <div id="sidebar-project-list" class="sidebar-disclosure" :inert="!projectsOpen">
              <div class="sidebar-disclosure-body">
                <div class="sidebar-project-list">
                  <div v-for="project in orderedProjects" :key="project.id">
                    <div
                      class="sidebar-project-row"
                      :class="{ 'on-overview': route.path === `/projects/${project.id}` }"
                      @dragover="dragOverProject($event, project.id)"
                      @dragleave="leaveProjectRow($event, project.id)"
                      @drop="dropOnProject($event, project.id)"
                    >
                      <button
                        type="button"
                        class="history-icon-button sidebar-project-expand"
                        :disabled="!projectConversations(project.id).length"
                        :aria-expanded="!!expandedProjects[project.id] && !!projectConversations(project.id).length"
                        :aria-controls="`sidebar-project-conversations-${project.id}`"
                        :aria-label="expandedProjects[project.id] ? bi(`收起「${project.name}」的对话`, `Collapse ${project.name}`) : bi(`展开「${project.name}」的对话`, `Expand ${project.name}`)"
                        @click="toggleProjectExpand(project.id)"
                      >
                        <svg viewBox="0 0 24 24" aria-hidden="true">
                          <path d="M3 17V6a2 2 0 0 1 2-2h5l2 2h6a2 2 0 0 1 2 2v2" />
                          <path v-if="expandedProjects[project.id] && projectConversations(project.id).length" d="M3 17l2-6a2 2 0 0 1 2-1h14a1 1 0 0 1 1 1.4l-2.4 7A2 2 0 0 1 17.7 20H5a2 2 0 0 1-2-3Z" />
                          <path v-else d="M20 10v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-1" />
                        </svg>
                      </button>
                      <button
                        type="button"
                        class="sidebar-project-item"
                        :draggable="!locked && !selecting"
                        @dragstart="beginSidebarDrag($event, 'project', project.id)"
                        @dragend="clearSidebarDrag"
                        data-tooltip-truncated
                        :aria-current="route.path === `/projects/${project.id}` ? 'page' : undefined"
                        @click="chooseProject(project.id)"
                      >
                        <span data-tooltip-source>{{ project.name }}</span>
                      </button>
                      <button
                        type="button"
                        class="history-icon-button sidebar-project-action"
                        :disabled="locked || store.running || store.loading || !!store.disconnectedRequest"
                        :aria-label="bi(`在「${project.name}」中新建对话`, `New chat in ${project.name}`)"
                        :data-tooltip="bi(`在「${project.name}」中新建对话`, `New chat in ${project.name}`)"
                        @click="startProjectChat(project.id)"
                      >
                        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
                      </button>
                      <button
                        type="button"
                        class="history-icon-button sidebar-project-action"
                        :disabled="locked"
                        :aria-label="bi(`项目操作：${project.name}`, `Project options: ${project.name}`)"
                        aria-haspopup="menu"
                        :aria-expanded="projectMenuId === project.id"
                        :data-tooltip="bi('项目指令、知识、快照与管理', 'Instructions, knowledge, snapshots & settings')"
                        @click="openProjectMenu($event, project.id)"
                      >
                        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1.6" fill="currentColor" stroke="none" /><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none" /><circle cx="19" cy="12" r="1.6" fill="currentColor" stroke="none" /></svg>
                      </button>
                    </div>
                    <div
                      v-if="expandedProjects[project.id] && projectConversations(project.id).length"
                      :id="`sidebar-project-conversations-${project.id}`"
                      class="sidebar-disclosure"
                    >
                      <div class="sidebar-disclosure-body">
                        <div class="sidebar-project-chats">
                          <div
                            v-for="chat in visibleProjectConversations(project.id)"
                            :key="chat.id"
                            class="sidebar-project-chat-row"
                          >
                            <RouterLink v-slot="{ href, navigate }" :to="`/conversations/${chat.id}`" custom>
                              <a
                                :href="href"
                                class="sidebar-project-chat-link"
                                :draggable="!locked && !selecting && !store.running"
                                @dragstart="beginSidebarDrag($event, 'chat', chat.id)"
                                @dragend="clearSidebarDrag"
                                :class="{ selected: activeConversationEntry(chat.id, 'project') }"
                                :aria-current="activeConversationEntry(chat.id, 'project') ? 'page' : undefined"
                                data-tooltip-truncated
                                @pointerenter="store.prefetch(chat.id)"
                                @click="openProjectConversation($event, chat.id); navigate($event)"
                              >
                                <span data-tooltip-source>{{ chat.title }}</span>
                              </a>
                            </RouterLink>
                            <button
                              type="button"
                              class="history-icon-button sidebar-project-chat-more-btn"
                              :aria-label="bi(`会话操作：${chat.title}`, `Chat actions: ${chat.title}`)"
                              aria-haspopup="menu"
                              :aria-expanded="menuId === chat.id"
                              :disabled="locked"
                              @click.stop="openMenu($event, chat.id)"
                            >
                              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1.5" fill="currentColor" stroke="none" /><circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none" /><circle cx="19" cy="12" r="1.5" fill="currentColor" stroke="none" /></svg>
                            </button>
                          </div>
                          <button
                            v-if="projectConversations(project.id).length > 6 && !expandedAllProjects[project.id]"
                            type="button"
                            class="sidebar-project-chat-more"
                            @click="expandedAllProjects = { ...expandedAllProjects, [project.id]: true }"
                          >
                            {{ bi(`展开全部 ${projectConversations(project.id).length} 个对话`, `Show all ${projectConversations(project.id).length} chats`) }}
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                  <p v-if="!projectsStore.customProjects.length" class="sidebar-empty">{{ bi('暂无项目', 'No projects yet') }}</p>
                </div>
              </div>
            </div>
          </section>
          <div class="history-list-heading sidebar-recent-heading">
            <button type="button" class="sidebar-section-toggle sidebar-recent-toggle" :aria-expanded="recentVisible" aria-controls="recent-conversations" :disabled="selecting" @click="toggleRecent">
              <span class="history-label">{{ bi('最近', 'Recent') }}</span>
              <svg class="sidebar-chevron sidebar-section-chevron" :class="{ open: recentVisible }" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
            </button>
            <Transition name="history-control"><button v-if="store.conversations.length && !selecting" ref="selectionToggle" class="history-icon-button history-manage" :inert="selecting" :disabled="locked" :aria-label="bi('多选管理会话', 'Manage conversations')" :data-tooltip="bi('多选管理会话', 'Select conversations')" @click="enterSelection()"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="6" r="1.5" /><circle cx="5" cy="12" r="1.5" /><circle cx="5" cy="18" r="1.5" /><path d="M11 6h9M11 12h9M11 18h9" /></svg></button></Transition>
          </div>
          <p v-if="message" class="sidebar-feedback" role="status">{{ message }}</p>
          <StatusNotice v-if="error && !dialog?.open" :title="bi('会话操作未完成', 'Conversation Action Incomplete')" :message="error" @dismiss="error = ''" />
          <div id="recent-conversations" class="sidebar-disclosure" :inert="!recentVisible">
            <div class="sidebar-disclosure-body">
              <nav class="conversation-list" :aria-label="bi('本地会话', 'Local conversations')">
            <div v-for="conversation in conversations" :key="conversation.id" class="conversation-row" :class="{selected:selecting ? selected.includes(conversation.id) : activeConversationEntry(conversation.id, 'recent')}">
              <div class="conversation-choice-slot" :inert="!selecting" :aria-hidden="!selecting"><input v-model="selected" type="checkbox" :value="conversation.id" :aria-label="bi(`选择会话 ${conversation.title}`, `Select ${conversation.title}`)" :disabled="locked || !selecting"></div>
              <button class="conversation-item" :draggable="!locked && !selecting && !store.running" @dragstart="beginSidebarDrag($event, 'chat', conversation.id)" @dragend="clearSidebarDrag" :class="{selected:activeConversationEntry(conversation.id, 'recent')}" :aria-current="activeConversationEntry(conversation.id, 'recent') ? 'page' : undefined" :aria-pressed="selecting ? selected.includes(conversation.id) : undefined" :disabled="locked" data-tooltip-truncated @pointerenter="!selecting && store.prefetch(conversation.id)" @click="chooseConversation(conversation.id)">
                <span><b data-tooltip-source>{{ conversation.title }}</b><small><span v-if="pins.includes(conversation.id)" class="conversation-pinned">{{ bi('置顶 · ', 'Pinned · ') }}</span>{{ new Date(conversation.updated_at).toLocaleDateString(intlLocale) }}</small></span>
              </button>
              <div class="conversation-more-slot" :inert="selecting" :aria-hidden="selecting">
                <button class="conversation-more" data-tooltip="" :aria-label="bi(`会话操作：${conversation.title}`, `Chat actions: ${conversation.title}`)" aria-haspopup="menu" :aria-expanded="menuId===conversation.id" :disabled="locked || selecting" @click="openMenu($event, conversation.id)">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1.6" /><circle cx="12" cy="12" r="1.6" /><circle cx="19" cy="12" r="1.6" /></svg>
                </button>
              </div>
            </div>
              </nav>
              <p v-if="!store.conversations.length" class="sidebar-empty sidebar-recent-empty">{{ bi('暂无最近会话', 'No recent chats') }}</p>
            </div>
          </div>
        </div>
      </div>
      <div v-if="listScrollable" class="history-scrollbar" aria-hidden="true" @pointerdown="beginScrollDrag" @pointermove="moveScrollDrag" @pointerup="endScrollDrag" @pointercancel="endScrollDrag" @lostpointercapture="endScrollDrag"><span class="history-scroll-thumb" :style="{ height: `${thumbHeight}px`, transform: `translateY(${thumbTop}px)` }"></span></div>
    </div>
    <div ref="historyBottom" class="history-bottom" :class="{ 'is-account-view': accountView }">
      <Transition name="history-mode">
        <div v-if="selecting" key="actions" class="history-batch-actions" :inert="!selecting" :aria-label="bi('批量管理会话', 'Batch conversation actions')">
          <button :disabled="locked || !selected.length" @click="pinSelected"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 3 7 7-4 1-4 5-2-2-6 6m6-6-3-3 5-4z" /></svg>{{ selectionPinned ? bi('取消置顶', 'Unpin') : bi('置顶', 'Pin') }}</button>
          <button :disabled="locked || !selected.length || store.running" @click="archiveSelected"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 5h18v4H3zM5 9v10h14V9M10 13h4" /></svg>{{ bi('归档', 'Archive') }}</button>
          <button class="selection-delete" :disabled="locked || !selected.length || store.running" :aria-label="bi('删除所选会话', 'Delete selected chats')" @click="deleteSelected"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7" /></svg>{{ bi('删除', 'Delete') }}</button>
        </div>
        <WorkspaceAccountMenu v-else key="footer" :mode="compactDrawer ? (accountView ? 'drawer-page' : 'drawer-trigger') : undefined" :inert="selecting" @open-drawer-page="showAccountView" @navigate="emit('close')" />
      </Transition>
    </div>

    <Teleport to="body">
      <div v-if="menuTarget" ref="menu" class="conversation-menu" role="menu" :aria-label="bi('会话操作', 'Chat actions')" :style="menuPosition" @keydown="menuKey" @focusout="menuBlur">
        <button role="menuitem" @click="openDialog('rename')"><span aria-hidden="true">✎</span>{{ bi('重命名', 'Rename') }}</button>
        <button role="menuitem" :title="bi('置顶顺序保存在当前浏览器', 'Pin order is stored locally in this browser')" @click="togglePin"><span aria-hidden="true">↟</span>{{ pins.includes(menuId) ? bi('取消置顶', 'Unpin') : bi('置顶', 'Pin') }}</button>
        <button
          role="menuitem"
          :disabled="(store.running && store.current?.id===menuId) || (!projectsStore.memberships[menuId] && !projectsStore.customProjects.length)"
          @click="openMoveConversation()"
        >
          <span aria-hidden="true">⇄</span>{{ projectsStore.memberships[menuId] ? bi('调整所属项目 / 移出', 'Move / Remove from Project') : bi('移入项目', 'Move to Project') }}
        </button>
        <button role="menuitem" :disabled="store.running && store.current?.id===menuId" @click="archiveOne()"><span aria-hidden="true">⌸</span>{{ bi('归档会话', 'Archive') }}</button>
        <button role="menuitem" @click="openDialog('export')"><span aria-hidden="true">↓</span>{{ bi('导出会话 JSON', 'Export JSON') }}</button>
        <button role="menuitem" @click="startSelection"><span aria-hidden="true">☷</span>{{ bi('多选整理', 'Select Multiple') }}</button>
        <button role="menuitem" class="danger" :disabled="store.running && store.current?.id===menuId" @click="openDialog('delete')"><span aria-hidden="true">×</span>{{ bi('删除会话', 'Delete') }}</button>
      </div>
      <div v-if="projectMenuTarget" ref="projectMenu" class="conversation-menu" role="menu" :aria-label="bi(`项目操作：${projectMenuTarget.name}`, `Project options: ${projectMenuTarget.name}`)" :style="projectMenuPosition" @keydown="projectMenuKey" @focusout="projectMenuBlur">
        <button role="menuitem" @click="manageProjectFromMenu('context')"><span aria-hidden="true">✎</span>{{ bi('指令与项目知识', 'Instructions & Knowledge') }}</button>
        <button role="menuitem" @click="manageProjectFromMenu('snapshots')"><span aria-hidden="true">◈</span>{{ bi('实验、快照与复核', 'Experiments & Snapshots') }}</button>
        <button role="menuitem" @click="manageProjectFromMenu('manage')"><span aria-hidden="true">▤</span>{{ bi('设置与离线导出', 'Settings & Offline Export') }}</button>
        <div class="conversation-menu-divider" role="separator"></div>
        <RouterLink role="menuitem" :to="{ path: '/papers', query: { project: projectMenuTarget.id } }" @click="closeProjectMenu(false)"><span aria-hidden="true">❖</span>{{ bi('论文协作', 'Papers') }}</RouterLink>
        <RouterLink role="menuitem" :to="{ path: '/workbench', query: { project: projectMenuTarget.id, result: 'tables' } }" @click="closeProjectMenu(false)"><span aria-hidden="true">◫</span>{{ bi('数据表与分析', 'Tables & Analysis') }}</RouterLink>
        <RouterLink role="menuitem" :to="{ path: '/workbench', query: { project: projectMenuTarget.id, result: 'compute' } }" @click="closeProjectMenu(false)"><span aria-hidden="true">◌</span>{{ bi('N 体计算记录', 'N-Body Runs') }}</RouterLink>
        <div class="conversation-menu-divider" role="separator"></div>
        <button role="menuitem" @click="archiveProjectFromMenu"><span aria-hidden="true">⌸</span>{{ bi('归档项目', 'Archive Project') }}</button>
        <button role="menuitem" class="danger" @click="deleteProjectFromMenu"><span aria-hidden="true">×</span>{{ bi('永久删除项目', 'Delete Project') }}</button>
      </div>
    </Teleport>
    <CreateProjectDialog ref="createProjectDialog" @created="onProjectCreated" />
    <ProjectDeleteDialog ref="projectDeleteDialog" @deleted="emit('project-deleted', $event)" @busy="busy = $event" />
    <MoveConversationDialog ref="moveDialog" @moved="onConversationMoved" />
    <dialog ref="dialog" class="project-dialog conversation-dialog" :aria-label="action==='rename' ? bi('重命名会话', 'Rename chat') : action==='export' ? bi('导出会话', 'Export chat') : bi('删除会话', 'Delete chat')" @cancel="busy && $event.preventDefault()" @close="action=''">
      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2>{{ action==='rename' ? bi('重命名会话', 'Rename Chat') : action==='export' ? bi('导出这份会话？', 'Export this conversation?') : bi(`删除 ${targets.length} 个会话？`, `Delete ${targets.length} conversation(s)?`) }}</h2>
        </div>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="closeDialog">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>
      <form class="project-form" @submit.prevent="execute">
        <template v-if="action==='rename'">
          <label for="sidebar-conversation-title">{{ bi('会话名称', 'Title') }}</label>
          <input id="sidebar-conversation-title" v-model="title" maxlength="80" required autofocus :disabled="busy">
        </template>
        <template v-else-if="action==='export'">
          <p><strong>{{ targets[0]?.title }}</strong></p>
          <p>{{ bi('将下载包含问题、回答、来源和保存结果的 JSON，可能含私人内容。请核对后自行分享。', 'Downloads a JSON containing questions, answers, sources, and saved results. Review before sharing.') }}</p>
          <p class="small muted">{{ bi('此文件为单次会话离线副本（不可再导入恢复）；完整项目数据可在项目设置导出 ZIP 离线包。运行中的会话需等待完成。', 'This file is a single-chat offline copy (not re-importable); export full project ZIP packages from Project Settings.') }}</p>
        </template>
        <template v-else>
          <ul><li v-for="target in targets" :key="target.id">{{ target.title }}</li></ul>
          <p>{{ bi('将永久删除所选会话、消息，以及在这些会话中导入或生成的数据表。独立导入项目的表、项目快照和已下载文件不受影响。', 'This permanently deletes the selected chats, their messages, and tables imported or generated in them. Standalone project tables, snapshots, and downloaded files remain.') }}</p>
        </template>
        <StatusNotice v-if="error" :title="bi('会话操作未完成', 'Conversation Action Incomplete')" :message="error" @dismiss="error = ''" />
        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialog">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" :class="action==='delete' ? 'button-danger' : 'button-primary'" :disabled="busy || (action==='rename' && !title.trim())">{{ busy ? bi('正在处理…', 'Processing…') : action==='rename' ? bi('保存名称', 'Save') : action==='export' ? bi('确认下载 JSON', 'Download JSON') : bi('确认删除', 'Delete') }}</button>
        </div>
      </form>
    </dialog>
    <SuccessToast v-model:message="actionToast" />
  </aside>
</template>

<style scoped>
/* Only this middle region scrolls; fixed controls never share its scrollbar. */
aside.history-panel.history-panel { overflow: hidden; --selection-duration: 200ms; --selection-easing: cubic-bezier(.2, .7, .3, 1); }
.mobile-drawer-head {
  display: none;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 0 2px 12px;
  margin-bottom: 10px;
  border-bottom: 1px solid var(--line);
}
.mobile-drawer-brand {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.mobile-drawer-emblem {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: var(--accent-soft);
  border: 1px solid color-mix(in srgb, var(--accent) 26%, var(--line));
  color: var(--accent);
}
.mobile-drawer-emblem svg { width: 16px; height: 16px; display: block; }
.mobile-drawer-brand b { font-size: 15px; font-weight: 650; color: var(--ink); letter-spacing: -0.02em; }
.mobile-drawer-sub {
  font-size: 11px;
  color: var(--muted);
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--surface-tint);
}
.mobile-drawer-close {
  width: 34px;
  height: 34px;
  min-height: 34px;
  border-radius: 9px;
  color: var(--muted);
}
@media (max-width: 980px) {
  .mobile-drawer-head { display: flex; }

  /* Avoid overlapping filtered layers moving with the Android drawer. */
  aside.history-panel.history-panel {
    /* The fixed top/bottom insets own the height as browser chrome changes. */
    height: auto;
    contain: paint;
    isolation: isolate;
    background: var(--surface-card);
  }
  aside.history-panel.history-panel,
  aside.history-panel.history-panel :deep(*) {
    -webkit-backdrop-filter: none;
    backdrop-filter: none;
  }
  /* Keep mobile chrome on the same paint path before and after opening. */
  :global(.conversation-layout.workbench > .workspace-header),
  :global(.conversation-layout.workbench > .chat-panel .chat-heading),
  :global(.conversation-layout.workbench > .chat-panel .composer) {
    -webkit-backdrop-filter: none;
    backdrop-filter: none;
  }
  :global(.conversation-layout.workbench[data-panel="history"] > .mobile-sheet-scrim) {
    -webkit-backdrop-filter: none;
    backdrop-filter: none;
    animation: none;
  }
  .mobile-drawer-account-head {
    display: flex;
    align-items: center;
    gap: 6px;
    color: var(--ink);
    font-size: 16px;
  }
  .mobile-drawer-account-back {
    min-width: 44px;
    min-height: 44px;
  }
  .history-bottom.is-account-view {
    display: block;
    flex: 1 1 auto;
    min-height: 0;
    margin: 0;
    padding: 2px 0;
    border: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
  }
}
@media (max-width: 980px) and (prefers-reduced-motion: no-preference) {
  :root:not([data-motion='reduced'], [data-motion='off']) .conversation-layout[data-panel="history"] > .history-panel .mobile-drawer-emblem svg {
    animation: mobile-drawer-emblem-in 180ms var(--history-easing) both;
  }
}
@keyframes mobile-drawer-emblem-in {
  from { transform: scale(.9); }
  to { transform: none; }
}
.history-top { display: grid; flex: none; height: 40px; }
.history-top > * { grid-area: 1 / 1; min-width: 0; }
.history-top .new-conversation { width: 100%; height: 40px; min-height: 40px; margin: 0; }
.history-selection-heading { display: flex; min-height: 40px; align-items: center; justify-content: space-between; gap: 8px; color: var(--ink); font-size: 14px; }
.history-selection-heading small { margin-left: 6px; font-size: 11px; color: var(--muted); }
.history-scroll-shell { position: relative; flex: 1 1 0; min-height: 0; margin-top: 14px; }
.history-scroll { width: 100%; height: 100%; min-height: 0; overflow: auto; overscroll-behavior-y: contain; scrollbar-width: none; padding-right: 6px; }
.history-scroll::-webkit-scrollbar { display: none; width: 0; height: 0; }
.sidebar-projects {
  --project-text-inset: 32px;
  margin-bottom: 10px;
}
.history-list-heading {
  min-height: 36px;
  padding-inline: 0 3px;
  gap: var(--space-1);
}
.sidebar-section-toggle {
  display: inline-flex;
  flex: 1;
  min-width: 0;
  align-items: center;
  justify-content: flex-start;
  gap: var(--space-1);
  min-height: 34px;
  padding: 4px 8px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--muted);
  box-shadow: none;
  transform: none;
  outline-offset: -2px;
}
.sidebar-section-toggle:hover:not(:disabled),
.sidebar-section-toggle:active:not(:disabled) {
  background: transparent;
  color: var(--ink);
  border: 0;
  box-shadow: none;
  transform: none;
}
.sidebar-section-toggle .history-label {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
  letter-spacing: normal;
  color: inherit;
}
.history-list-heading .history-icon-button { flex: none; }
.sidebar-chevron {
  width: 14px;
  height: 14px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform 220ms var(--selection-easing), opacity 160ms ease;
}
.sidebar-chevron.open { transform: rotate(90deg); }
@media (hover: hover) and (pointer: fine) {
  .history-list-heading:not(:hover, :focus-within) .history-icon-button,
  .history-list-heading:not(:hover, :focus-within) .sidebar-chevron.open,
  .sidebar-project-row:not(:hover, :focus-within, :has([aria-haspopup="menu"][aria-expanded="true"])) .sidebar-project-action {
    opacity: 0;
    pointer-events: none;
  }
}
/* Clip the list as its grid track contracts. Keep the content mounted so
   interrupted opens and closes can reverse from the current position. */
.sidebar-disclosure {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: 0fr;
  transition: grid-template-rows 240ms var(--selection-easing);
}
.sidebar-disclosure:not([inert]) {
  grid-template-rows: 1fr;
  transition-duration: 320ms;
}
.sidebar-disclosure-body {
  min-block-size: 0;
  overflow: hidden;
  opacity: 0;
  transform: translateY(-6px);
  transition: opacity 160ms ease, transform 220ms var(--selection-easing);
}
.sidebar-disclosure:not([inert]) > .sidebar-disclosure-body {
  opacity: 1;
  transform: none;
  transition: opacity 240ms ease 35ms, transform 300ms var(--selection-easing);
}
@media (prefers-reduced-motion: no-preference) {
  #recent-conversations .conversation-item {
    translate: 0 -5px;
    transition: translate 160ms ease, color 150ms ease;
  }
  #recent-conversations:not([inert]) .conversation-item {
    translate: none;
    transition: translate 280ms var(--selection-easing) var(--row-delay, 90ms), color 150ms ease;
  }
  #recent-conversations .conversation-row:first-child { --row-delay: 0ms; }
  #recent-conversations .conversation-row:nth-child(2) { --row-delay: 30ms; }
  #recent-conversations .conversation-row:nth-child(3) { --row-delay: 60ms; }
}
.sidebar-project-row {
  display: flex;
  align-items: center;
  min-height: 32px;
  padding-inline: 2px;
  border-radius: 8px;
}
.sidebar-project-row:hover,
.sidebar-project-chat-link:hover {
  background: color-mix(in srgb, var(--ink) 5%, transparent);
}
.sidebar-project-row.on-overview,
.sidebar-project-item[draggable="true"]:active,
.sidebar-project-chat-link[draggable="true"]:active,
.conversation-item[draggable="true"]:active { cursor: grabbing; }
.sidebar-project-chat-link.selected {
  background: color-mix(in srgb, var(--ink) 9%, transparent);
}
.sidebar-project-row .history-icon-button {
  flex: none;
  width: 26px;
  height: 28px;
  padding: 4px;
  outline-offset: -2px;
}
.sidebar-project-row .sidebar-project-expand { margin-inline-end: 4px; }
.sidebar-project-row .sidebar-project-expand:disabled { opacity: 1; cursor: default; }
.sidebar-project-row .sidebar-project-action svg { width: 15px; height: 15px; }
.sidebar-project-item,
.sidebar-project-item:is(:hover, :active):not(:disabled),
.sidebar-project-chat-more,
.sidebar-project-chat-more:is(:hover, :active):not(:disabled) {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  min-width: 0;
  min-height: 32px;
  padding: 0;
  border: 0;
  border-radius: 8px;
  background-color: transparent;
  background-image: none;
  color: var(--ink);
  font-size: 13px;
  font-weight: 500;
  text-align: left;
  box-shadow: none;
  transform: none;
  outline-offset: -2px;
}
.sidebar-project-item { flex: 1; }
.sidebar-project-item span,
.sidebar-project-chat-link span {
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sidebar-project-chat-link,
.sidebar-project-chat-more,
.sidebar-project-chat-more:is(:hover, :active):not(:disabled) {
  display: flex;
  align-items: center;
  min-height: 32px;
  width: 100%;
  padding-inline: var(--project-text-inset) 8px;
  border-radius: 8px;
  color: var(--ink);
  font-size: 13px;
  text-decoration: none;
  outline-offset: -2px;
}
.sidebar-project-chat-link:hover { text-decoration: none; color: var(--ink); }
.sidebar-project-chat-more { color: var(--muted); }
.sidebar-project-chat-more:hover:not(:disabled) { background-color: var(--accent-soft); }
.sidebar-empty { margin: 0; padding: 6px 10px; color: var(--muted); font-size: 12px; line-height: 1.5; }
.history-icon-button { display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; min-height: 28px; padding: 5px; margin: 0; border: 0; border-radius: 7px; background: transparent; box-shadow: none; color: var(--muted); transform: none; }
.history-icon-button:hover:not(:disabled), .history-icon-button:active:not(:disabled) { color: var(--accent); background: var(--accent-soft); border: 0; box-shadow: none; transform: none; }
.history-icon-button svg, .history-batch-actions svg { width: 18px; height: 18px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
.conversation-item { padding-left: 10px; }
.conversation-row { display: grid; grid-template-columns: 0px minmax(0, 1fr) 34px; align-items: center; transition: grid-template-columns var(--selection-duration) var(--selection-easing), background-color 150ms ease, box-shadow 150ms ease; }
.is-selecting .conversation-row { grid-template-columns: 34px minmax(0, 1fr) 0px; }
.conversation-choice-slot, .conversation-more-slot { display: flex; align-items: center; justify-content: center; min-width: 0; overflow: hidden; transition: opacity var(--selection-duration) ease, transform var(--selection-duration) var(--selection-easing); }
.conversation-choice-slot { opacity: 0; transform: translateX(-6px); pointer-events: none; }
.is-selecting .conversation-choice-slot { opacity: 1; transform: translateX(0); pointer-events: auto; }
.conversation-more-slot { opacity: 1; transform: translateX(0); padding-right: 3px; }
.is-selecting .conversation-more-slot { opacity: 0; transform: translateX(6px); pointer-events: none; }
.conversation-choice-slot > input { display: block; appearance: none; width: 18px; height: 18px; margin: 0 0 0 6px; border: 1px solid var(--line-strong); border-radius: 50%; padding: 0; background: var(--paper); cursor: pointer; transition: border-color 160ms ease, background-color 160ms ease, box-shadow 160ms ease; }
.conversation-choice-slot > input:checked { border-color: var(--accent); background: var(--accent); box-shadow: inset 0 0 0 4px var(--paper); }
.history-bottom { position: relative; display: grid; flex: none; min-height: 54px; margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--line); }
.history-bottom > * { grid-area: 1 / 1; min-width: 0; margin-top: 0; }
.history-batch-actions { display: flex; flex: none; margin-top: 0; padding-top: 4px; }
.history-batch-actions button { display: inline-flex; flex: 1; align-items: center; justify-content: center; gap: 6px; min-width: 0; min-height: 34px; padding: 6px 4px; border: 0; border-radius: 7px; background: transparent; box-shadow: none; transform: none; font-size: 12px; color: var(--muted); }
.history-batch-actions button:hover:not(:disabled), .history-batch-actions button:active:not(:disabled) { border: 0; background: var(--accent-soft); box-shadow: none; transform: none; color: var(--ink); }
.history-batch-actions button + button { border-left: 1px solid var(--line); border-radius: 0; }
.history-batch-actions .selection-delete:not(:disabled) { color: var(--danger); }
.history-mode-enter-active, .history-mode-leave-active, .history-control-enter-active, .history-control-leave-active { transition: opacity var(--selection-duration) ease, transform var(--selection-duration) var(--selection-easing); }
.history-mode-enter-from { opacity: 0; transform: translateY(6px); }
.history-mode-leave-to { opacity: 0; transform: translateY(-6px); }
.history-control-enter-from, .history-control-leave-to { opacity: 0; transform: scale(.9); }
.history-mode-leave-active, .history-control-leave-active { pointer-events: none; }
/* Overlay rail keeps the content width constant; a short thumb maps the full range. */
.history-scrollbar { position: absolute; top: 0; bottom: 0; right: 0; width: 8px; opacity: 0; pointer-events: none; transition: opacity 160ms ease; touch-action: none; user-select: none; }
.history-scroll-thumb { position: absolute; top: 0; right: 1px; width: 4px; border-radius: 999px; background: var(--scrollbar-thumb); }
.history-scroll-shell:hover .history-scrollbar,
.history-scroll-shell:focus-within .history-scrollbar,
.is-scrolling .history-scrollbar,
.is-dragging-scrollbar .history-scrollbar { opacity: 1; pointer-events: auto; }
.history-scrollbar:hover .history-scroll-thumb { background: var(--scrollbar-hover); }
.is-dragging-scrollbar .history-scroll-thumb { background: var(--scrollbar-active); }
.sidebar-project-chat-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 26px;
  align-items: center;
  gap: 2px;
}
.sidebar-project-chat-more-btn {
  width: 26px;
  height: 26px;
  opacity: 0.72;
}
.sidebar-project-chat-row:hover .sidebar-project-chat-more-btn,
.sidebar-project-chat-more-btn[aria-expanded="true"] {
  opacity: 1;
}
@media (prefers-reduced-motion: reduce) {
  .sidebar-disclosure, .sidebar-disclosure:not([inert]), .sidebar-chevron,
  .sidebar-disclosure-body, .sidebar-disclosure:not([inert]) > .sidebar-disclosure-body,
  .history-scrollbar, .conversation-row, .conversation-choice-slot, .conversation-more-slot,
  .conversation-choice-slot > input, .history-mode-enter-active, .history-mode-leave-active,
  .history-control-enter-active, .history-control-leave-active { transition: none; }
}
@media (forced-colors: active) {
  .history-scroll { scrollbar-width: auto; }
  .history-scroll::-webkit-scrollbar { display: block; width: 8px; }
  .history-scrollbar { display: none; }
  .conversation-choice-slot > input { appearance: auto; }
}
</style>
