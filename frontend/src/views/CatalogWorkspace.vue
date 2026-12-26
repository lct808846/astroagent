<script setup lang="ts">
import { catalogResultCount, surveyFor, surveyGroups } from '../catalogSurvey'
import { preferences } from '../stores/workspacePreferences'
import '../catalog-workspace.css'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { activeDomain, isDefaultCollection } from '../domains'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { bandLabel as localizeBandLabel, bandOptions, catalogsApi } from '../api/catalogs'
import type {
  CatalogBand,
  CatalogDetail,
  CatalogEntry,
  CatalogGroup,
  CatalogIndexEntry,
  CatalogPage,
  TargetResolveResult,
} from '../api/catalogs'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import CatalogComparison from '../components/CatalogComparison.vue'
import CatalogManagement from '../components/CatalogManagement.vue'
import CatalogOnlineImport from '../components/CatalogOnlineImport.vue'
import CatalogPolicyActions from '../components/CatalogPolicyActions.vue'
import CatalogQueryPane from '../components/CatalogQueryPane.vue'
import CatalogSqlWorkbench from '../components/CatalogSqlWorkbench.vue'
import CatalogTaskCenter from '../components/CatalogTaskCenter.vue'
import CatalogResources from '../components/CatalogResources.vue'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import UiDatePicker from '../components/UiDatePicker.vue'
import UiSelect from '../components/UiSelect.vue'
import CatalogFilterChoices from '../components/CatalogFilterChoices.vue'
import WorkspaceAccountMenu from '../components/WorkspaceAccountMenu.vue'
import { useSidebarResize } from '../utils/useSidebarResize'
import { sourceQueryRadiusArcmin } from '../utils/catalogScope'

const { bi, locale, intlLocale } = useI18n()
const setHeaderInert = inject<((value: boolean) => void) | undefined>('astroagent.set-header-inert', undefined)
const bandOptionItems = computed(() => bandOptions(locale.value))

type WorkspaceMode = 'directory' | 'sql' | 'region' | 'match'
type ModalKind = 'project' | 'import' | 'online' | 'tasks' | 'resources'

interface ProjectTreeNode {
  id: string
  name: string
  items: CatalogEntry[]
}

function loadExpansion(key: string): Record<string, boolean> {
  if (!key) return {}
  try {
    const raw = localStorage.getItem(key)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return Object.fromEntries(
        Object.entries(parsed).filter((entry): entry is [string, boolean] => typeof entry[1] === 'boolean'),
      )
    }
  } catch { /* Ignore storage unavailability */ }
  return {}
}

function saveExpansion(key: string, state: Record<string, boolean>) {
  if (!key) return
  try {
    localStorage.setItem(key, JSON.stringify(state))
  } catch { /* Ignore storage unavailability */ }
}

const route = useRoute(), router = useRouter()
const page = ref(1)
const filterBand = ref<CatalogBand>('')
// filters-v2
const filterTags = ref<string[]>([])
const filterFacility = ref<string[]>([])
const filterTargetName = ref('')
const obsDateFrom = ref('')
const obsDateTo = ref('')
const filterAllowDownload = ref(false)
const filterAllowCopy = ref(false)
const filterAllowModelSummary = ref(false)
const filterAllowModelRows = ref(false)
const facetTags = ref<string[]>([])
const facetFacilities = ref<string[]>([])
async function loadFilterFacets() {
  try {
    const res = await catalogsApi.facets()
    facetTags.value = [...(res.tags || [])]
    facetFacilities.value = [...(res.facilities || [])]
  } catch { /* 候选值加载失败不影响主流程 */ }
}
loadFilterFacets()
function dateToMjd(dateStr: string): number | undefined {
  if (!dateStr) return undefined
  const ms = Date.parse(dateStr + 'T00:00:00Z')
  return Number.isNaN(ms) ? undefined : ms / 86400000 + 40587
}
const filterCategoryId = ref('')
const selectedProjectId = ref('')

// Sky-cone & target-name aggregated search
const targetQuery = ref('')
const resolvingTarget = ref(false)
const resolvedTarget = ref<TargetResolveResult | null>(null)
const skyRa = ref<string | number>('')
const skyDec = ref<string | number>('')
const skyRadiusArcmin = ref<string | number>('30')
const activeCone = ref<{ ra_deg: number; dec_deg: number; radius_deg: number } | null>(null)

function trimNumericInput(value: string | number | null | undefined): string {
  return value === null || value === undefined ? '' : String(value).trim()
}

const canApplySkyCone = computed(
  () => trimNumericInput(skyRa.value) !== '' && trimNumericInput(skyDec.value) !== '',
)

const directoryFilters = computed(() => ({
  group_id: filterCategoryId.value || undefined,
  asset_type: 'catalog' as const,
  band: filterBand.value || undefined,
  ra_deg: activeCone.value?.ra_deg,
  dec_deg: activeCone.value?.dec_deg,
  radius_deg: activeCone.value?.radius_deg,
  tags: filterTags.value.length ? filterTags.value : undefined,
  facility: filterFacility.value.length ? filterFacility.value : undefined,
  target_name: filterTargetName.value.trim() || undefined,
  obs_mjd_min: dateToMjd(obsDateFrom.value),
  obs_mjd_max: dateToMjd(obsDateTo.value),
  allow_download: filterAllowDownload.value || undefined,
  allow_copy: filterAllowCopy.value || undefined,
  allow_model_summary: filterAllowModelSummary.value || undefined,
  allow_model_rows: filterAllowModelRows.value || undefined,
}))
const directoryFilterKey = computed(() => JSON.stringify(directoryFilters.value))
const directory = ref<CatalogPage | null>(null)
const appliedDirectoryFilterKey = ref('')
const isFilterSwitch = ref(false)
const discoveryPortal = ref<HTMLElement | null>(null)
const catalogGrid = ref<HTMLElement | null>(null)
let portalEnteredAt = 0
// The last original filter starts at 520ms; cards follow on the same page timeline.
const catalogCardEntryAtMs = 540

watch([discoveryPortal, catalogGrid], ([portal, grid], [previousPortal]) => {
  if (!portal) return
  if (portal !== previousPortal) portalEnteredAt = performance.now()
  if (!grid || isFilterSwitch.value) return
  // The cards join the existing entrance, instead of waiting again after a slow response.
  const remaining = Math.max(0, catalogCardEntryAtMs - (performance.now() - portalEnteredAt))
  grid.style.setProperty('--catalog-results-start', Math.round(remaining) + 'ms')
}, { flush: 'post' })
const allCatalogEntries = ref<CatalogEntry[]>([])
const indexedGroups = ref(new Map<string, CatalogEntry[]>())
const indexComplete = ref(false)
const busyGroups = ref(new Set<string>())
type CatalogOrderChange = {
  dragged: CatalogEntry
  group: { id: string; name: string }
  anchorId?: string
  placement: 'before' | 'after' | 'end'
}
const reorderBusy = ref(false)
const optimisticOrder = ref<CatalogOrderChange | null>(null)
const rawTreeEntries = computed(() => indexComplete.value
  ? allCatalogEntries.value : Array.from(indexedGroups.value.values()).flat())

function applyIndexOrder(items: CatalogEntry[], change: CatalogOrderChange): CatalogEntry[] {
  const { dragged, group, anchorId, placement } = change
  // Clone only the affected sidebar entries. Do not mutate directory card objects.
  const ordered = items.filter(item => item.group_id === group.id && item.id !== dragged.id)
    .sort((a, b) => (a.display_order ?? Number.MAX_SAFE_INTEGER) - (b.display_order ?? Number.MAX_SAFE_INTEGER))
  const anchor = anchorId ? ordered.findIndex(item => item.id === anchorId) : -1
  const position = anchor < 0 ? ordered.length : anchor + (placement === 'after' ? 1 : 0)
  ordered.splice(position, 0, { ...dragged, group_id: group.id, group_name: group.name })
  return [
    ...items.filter(item => item.id !== dragged.id && item.group_id !== group.id),
    ...ordered.map((item, i) => ({ ...item, display_order: i + 1 })),
  ]
}

const treeEntries = computed(() => optimisticOrder.value
  ? applyIndexOrder(rawTreeEntries.value, optimisticOrder.value) : rawTreeEntries.value)
const detail = ref<CatalogDetail | null>(null)
const sourceRequestRadius = computed(() => isAstro.value && detail.value
  ? sourceQueryRadiusArcmin(detail.value.data.coverage, detail.value.data.origin_query, detail.value.data.institution)
  : null)

function catalogDescription(entry: CatalogEntry): string {
  // The original M67 description describes the first import, not later versions.
  return isAstro.value && entry.key === 'twomass_m67'
    ? bi('M67 天区的 2MASS 近红外点源样本。', '2MASS near-infrared point sources in the M67 field.')
    : entry.description
}
const error = ref(''), toast = ref('')
const loading = ref(false), loadingDetail = ref(false)
const mode = ref<WorkspaceMode>(parseMode(route.query.mode))
const toolProjectId = ref('')
const sqlCatalogId = ref('')
const sqlVersion = ref<number | undefined>()
const comparisonRef = ref<InstanceType<typeof CatalogComparison> | null>(null)
const comparisonSelectedIds = ref<string[]>([])
const copiedKey = ref(false)
const activeTaskCount = ref(0)

function formatSkyRadius(radiusDeg: number | null | undefined): string {
  if (radiusDeg === null || radiusDeg === undefined || !Number.isFinite(radiusDeg)) return ''
  if (radiusDeg < 175 && preferences.angle !== 'auto') {
    const [factor, symbol] = { deg: [1, '°'], arcmin: [60, '′'], arcsec: [3600, '″'] }[preferences.angle] as [number, string]
    return String(Number((radiusDeg * factor).toPrecision(5))) + symbol
  }
  if (radiusDeg < 1) return `${(radiusDeg * 60).toFixed(1)}′`
  if (radiusDeg >= 175) return bi(`${radiusDeg.toFixed(1)}° · 全天`, `${radiusDeg.toFixed(1)}° · All-sky`)
  if (radiusDeg >= 10) return `${radiusDeg.toFixed(1)}°`
  return `${radiusDeg.toFixed(2)}°`
}

const sidebarRef = ref<HTMLElement | null>(null)
const { width: sidebarWidth, resizing: resizingSidebar, start: startSidebarResize, step: stepSidebarResize, reset: resetSidebarResize } = useSidebarResize(sidebarRef, {
  storageKey: 'astroagent.catalog.sidebar_width.v1',
  minWidth: 210,
  maxWidth: 480,
  defaultWidth: 286,
})

const modalDialog = ref<HTMLDialogElement | null>(null)
const modalKind = ref<ModalKind | null>(null)
const modalGroupId = ref('')
const modalLockGroup = ref(false)
const modalExisting = ref<CatalogDetail | null>(null)
const modalNonce = ref(0)

const projectActionDialog = ref<HTMLDialogElement | null>(null)
const projectActionKind = ref<'rename' | 'delete' | null>(null)
const projectActionTarget = ref<ProjectTreeNode | null>(null)
const renameDraft = ref('')
const projectActionBusy = ref(false)

const projectMenuRef = ref<HTMLElement | null>(null)
const projectMenuId = ref('')
const projectMenuPosition = ref<{ left: string; top: string }>({ left: '0px', top: '0px' })
let projectMenuTrigger: HTMLElement | null = null

const catalogId = computed(() => typeof route.params.catalogId === 'string' ? route.params.catalogId : '')
const isAdmin = computed(() => Boolean(identityUser.value?.admin))
const groups = computed(() => directory.value?.groups || [])
const isAstro = computed(() => activeDomain.key === 'astronomy')
const domainLabel = computed(() => (isAstro.value ? '天文' : activeDomain.label || activeDomain.key))
const tableWord = computed(() => (isAstro.value ? '星表' : '数据表'))
const uncategorizedId = computed(() => groups.value.find(group => isDefaultCollection(group.name))?.id)
const groupLabel = (name: string) => isDefaultCollection(name) ? bi('未分类', 'Uncategorized') : name
const toolModes = computed(() => [
  { value: 'sql', label: bi('SQL 查询', 'SQL Query'), tip: bi('用 SQL 语句对单个星表进行筛选、统计与导出。', 'Filter, aggregate and export a single catalog with SQL.') },
  { value: 'region', label: bi('跨库查询', 'Sky Query'), tip: bi('按天区坐标与半径，一次检索多个星表（锥形检索）。', 'Search multiple catalogs by sky position and radius (cone search).') },
  { value: 'match', label: bi('交叉匹配', 'Cross-Match'), tip: bi('按坐标把两个星表中的同一天体对应起来。', 'Match objects across two catalogs by sky position.') },
] as const)
const groupFilterOptions = computed(() => [
  { value: '', label: bi('全部分类', 'All Groups') },
  ...groups.value.map(group => ({ value: group.id, label: groupLabel(group.name) })),
])
const versionOptions = computed(() => detail.value?.versions.map(value => ({ value, label: bi(`第 ${value} 版`, `v${value}`) })) || [])

const totalCatalogCount = computed(() => catalogResultCount(directory.value))

function isSidebarCatalogActive(entryId: string): boolean {
  if (mode.value === 'sql') return (sqlCatalogId.value || catalogId.value) === entryId
  if (mode.value === 'region' || mode.value === 'match') return false
  return catalogId.value === entryId
}

const surveyExpansionKey = computed(() => identityUser.value?.id && isAstro.value
  ? `astroagent.catalog.sidebar.surveys.v1:${identityUser.value.id}`
  : '')
const surveyExpansion = ref<Record<string, boolean>>({})
watch(surveyExpansionKey, key => {
  surveyExpansion.value = loadExpansion(key)
}, { immediate: true, flush: 'sync' })

const surveysOpen = computed(() => surveyExpansion.value.root ?? true)
const projectExpansionKey = computed(() => identityUser.value?.id
  ? `astroagent.catalog.sidebar.collections.v1:${identityUser.value.id}:${activeDomain.key}`
  : '')
const expandedProjects = ref<Record<string, boolean>>({})
watch(projectExpansionKey, key => {
  expandedProjects.value = loadExpansion(key)
}, { immediate: true, flush: 'sync' })
const collectionsOpen = computed(() => !isAstro.value || expandedProjects.value.root === true)

function toggleCollections() {
  expandedProjects.value.root = !collectionsOpen.value
  saveExpansion(projectExpansionKey.value, expandedProjects.value)
  if (collectionsOpen.value) void readCatalogIndex()
  else closeProjectMenu()
}

const surveys = computed(() => indexComplete.value
  ? surveyGroups(allCatalogEntries.value.filter(entry => entry.asset_type === 'catalog')) : [])

function toggleSurvey(key = 'root') {
  const expanded = key === 'root' ? !surveysOpen.value : !surveyExpansion.value[key]
  surveyExpansion.value[key] = expanded
  saveExpansion(surveyExpansionKey.value, surveyExpansion.value)
  if (key === 'root' && expanded) void loadEntries()
}

function surveyChildLabel(text: string, survey: string): string {
  const prefix = survey + ' · '
  return text.startsWith(prefix) ? text.slice(prefix.length).trim() || text : text
}

const baseProjectTree = computed<ProjectTreeNode[]>(() => {
  const byGroup = new Map<string, CatalogEntry[]>()
  for (const entry of treeEntries.value) {
    const bucket = byGroup.get(entry.group_id) || []
    bucket.push(entry)
    byGroup.set(entry.group_id, bucket)
  }
  for (const bucket of byGroup.values()) {
    bucket.sort((a, b) => (a.display_order ?? Number.MAX_SAFE_INTEGER) - (b.display_order ?? Number.MAX_SAFE_INTEGER))
  }
  const nodes: ProjectTreeNode[] = []
  const seen = new Set<string>()
  for (const group of groups.value) {
    seen.add(group.id)
    const groupItems = byGroup.get(group.id) || []
    nodes.push({ id: group.id, name: groupLabel(group.name), items: groupItems })
  }
  for (const [groupId, groupItems] of byGroup.entries()) {
    if (seen.has(groupId)) continue
    nodes.push({ id: groupId, name: groupLabel(groupItems[0].group_name), items: groupItems })
  }
  return nodes
})

// Category header order is a personal sidebar preference, not a change to
// a shared catalog, its ownership, or the ordering of the result grid.
const categoryOrder = ref<string[]>([])
const categoryOrderKey = computed(() => identityUser.value?.id
  ? `astroagent.catalog.sidebar.categoryOrder.v1:${identityUser.value.id}:${activeDomain.key}`
  : '')
watch(categoryOrderKey, key => {
  categoryOrder.value = []
  if (!key) return
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) || '[]')
    if (Array.isArray(value)) categoryOrder.value = value.filter(id => typeof id === 'string')
  } catch { /* Keep directory order if browser storage is unavailable. */ }
}, { immediate: true, flush: 'sync' })

function rememberCategoryOrder(ids: string[]) {
  categoryOrder.value = ids
  if (!categoryOrderKey.value) return
  try { localStorage.setItem(categoryOrderKey.value, JSON.stringify(ids)) }
  catch { /* In-memory order is still available. */ }
}

watch(() => baseProjectTree.value.map(group => group.id), ids => {
  const known = new Set(categoryOrder.value)
  const added = ids.filter(id => !known.has(id))
  if (added.length) rememberCategoryOrder([...categoryOrder.value, ...added])
}, { immediate: true })

const projectTree = computed(() => {
  const order = new Map(categoryOrder.value.map((id, index) => [id, index]))
  return [...baseProjectTree.value].sort((a, b) =>
    (order.get(a.id) ?? Number.MAX_SAFE_INTEGER) - (order.get(b.id) ?? Number.MAX_SAFE_INTEGER))
})

const activeSelectedCollection = computed(() =>
  groups.value.map(group => ({ ...group, name: groupLabel(group.name) })).find(group => group.id === filterCategoryId.value) || null,
)
const displayedAssets = computed(() => directory.value?.items || [])

const projectMenuTarget = computed(() =>
  projectTree.value.find(project => project.id === projectMenuId.value) || null,
)

const phoneMode = ref(false)
const phoneDirectoryOpen = ref(false)
watch(() => phoneMode.value && phoneDirectoryOpen.value, value => {
  setHeaderInert?.(value)
}, { immediate: true })
const phoneAccountOpen = ref(false)
const phoneFiltersOpen = ref(false)
const phoneToolsOpen = ref(false)
const phoneToolsDialog = ref<HTMLDialogElement | null>(null)

function openPhoneTools() {
  const dialog = phoneToolsDialog.value
  if (!dialog || dialog.open) return
  dialog.showModal()
  phoneToolsOpen.value = true
}
async function closePhoneTools() {
  await closeDialogWithMotion(phoneToolsDialog.value)
  phoneToolsOpen.value = false
}
const phoneDirectoryTrigger = ref<HTMLButtonElement | null>(null)
const phoneDirectoryClose = ref<HTMLButtonElement | null>(null)
const phoneAccountBack = ref<HTMLButtonElement | null>(null)
const phoneCatalogScroll = ref<HTMLElement | null>(null)
let phoneMedia: MediaQueryList | undefined

function syncPhoneMode() {
  phoneMode.value = phoneMedia?.matches ?? false
  if (!phoneMode.value) {
    phoneDirectoryOpen.value = false
    phoneAccountOpen.value = false
    closePhoneTools()
  }
}

function closePhoneDirectory(restore = true) {
  if (!phoneDirectoryOpen.value) return
  phoneDirectoryOpen.value = false
  phoneAccountOpen.value = false
  if (restore) void nextTick(() => phoneDirectoryTrigger.value?.focus({ preventScroll: true }))
}
function openPhoneDirectory() {
  closePhoneTools()
  phoneDirectoryOpen.value = true
  void nextTick(() => phoneDirectoryClose.value?.focus({ preventScroll: true }))
}
function handlePhoneDrawerKey(event: KeyboardEvent) {
  if (!phoneDirectoryOpen.value || document.querySelector('dialog[open]') || projectMenuTarget.value) return
  if (event.key === 'Escape') {
    event.preventDefault()
    if (phoneAccountOpen.value) backFromPhoneAccount()
    else closePhoneDirectory()
  } else if (event.key === 'Tab') {
    const focusable = [...(sidebarRef.value?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], select:not(:disabled), input:not(:disabled)') ?? [])]
      .filter(element => element.tabIndex >= 0 && element.getClientRects().length > 0)
    const first = focusable[0], last = focusable.at(-1)
    if ((!event.shiftKey && document.activeElement === last) || (event.shiftKey && document.activeElement === first)) {
      event.preventDefault()
      ;(event.shiftKey ? last : first)?.focus()
    }
  }
}

function openPhoneAccount() {
  phoneAccountOpen.value = true
  void nextTick(() => phoneAccountBack.value?.focus({ preventScroll: true }))
}
function backFromPhoneAccount() {
  phoneAccountOpen.value = false
  void nextTick(() => sidebarRef.value?.querySelector<HTMLElement>('.sidebar-user-card')?.focus({ preventScroll: true }))
}

function setPhoneCatalogPage(next: number) {
  page.value = next
  phoneCatalogScroll.value?.scrollTo({ top: 0, behavior: 'instant' })
}

const phoneSortBusy = ref(false)
const phoneMoveGroup = ref('')
const phoneSortNeighbors = computed(() => {
  const entry = detail.value?.entry
  const entries = projectTree.value.find(node => node.id === entry?.group_id)?.items || []
  const index = entries.findIndex(item => item.id === entry?.id)
  return {
    before: index > 0 ? entries[index - 1] : undefined,
    after: index >= 0 ? entries[index + 1] : undefined,
  }
})
watch(detail, result => {
  phoneMoveGroup.value = result?.entry.group_id || ''
  if (result?.entry.can_manage) void loadEntries(result.entry.group_id)
})

async function reorderPhoneCatalog(direction: 'up' | 'down' | 'group') {
  const result = detail.value
  if (!result?.entry.can_manage || phoneSortBusy.value || reorderBusy.value) return
  const targetGroup = groups.value.find(group => group.id === phoneMoveGroup.value)
  const anchor = direction === 'up' ? phoneSortNeighbors.value.before : phoneSortNeighbors.value.after
  if (direction === 'group' ? !targetGroup || targetGroup.id === result.entry.group_id : !anchor) return
  phoneSortBusy.value = true
  try {
    const group = direction === 'group' && targetGroup
      ? targetGroup : { id: result.entry.group_id, name: result.entry.group_name }
    await persistCatalogOrder({
      dragged: result.entry, group,
      anchorId: direction === 'group' ? undefined : anchor?.id,
      placement: direction === 'group' ? 'end' : direction === 'up' ? 'before' : 'after',
    }, 'grid')
    toast.value = direction === 'group' ? bi('已移动到所选分类。', 'Moved to selected group.') : bi('已更新分类内顺序。', 'Updated group order.')
  } catch (failure) { showError(failure) }
  finally { phoneSortBusy.value = false }
}

const draggingEntry = ref<CatalogEntry | null>(null)
const draggingCategoryId = ref('')
const categoryOrderTarget = ref<{ id: string; edge: 'before' | 'after' } | null>(null)
const categoryDropTarget = ref('')
type CatalogDropSurface = 'sidebar' | 'grid'
const entryDropTarget = ref<{ id: string; placement: 'before' | 'after'; surface: CatalogDropSurface } | null>(null)

function entryDropClass(id: string, surface: CatalogDropSurface) {
  const target = entryDropTarget.value
  return target?.id === id && target.surface === surface ? 'catalog-drop-' + target.placement : undefined
}
let categoryExpandTimer: ReturnType<typeof setTimeout> | undefined
let pendingCategoryExpand = ''

function clearCategoryOrderDrag() {
  draggingCategoryId.value = ''
  categoryOrderTarget.value = null
}

function beginCategoryOrderDrag(event: DragEvent, groupId: string) {
  if (phoneMode.value || !event.dataTransfer || projectTree.value.length < 2) {
    event.preventDefault()
    return
  }
  stopCategoryDrag()
  draggingCategoryId.value = groupId
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('application/x-astroagent-catalog-group', groupId)
}

function categoryOrderEdge(event: DragEvent): 'before' | 'after' {
  const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect()
  return event.clientY < bounds.top + bounds.height / 2 ? 'before' : 'after'
}

function dragOverCategoryRow(event: DragEvent, groupId: string) {
  if (!draggingCategoryId.value) {
    allowCategoryDrop(event, groupId)
    return
  }
  if (draggingCategoryId.value === groupId) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  categoryOrderTarget.value = { id: groupId, edge: categoryOrderEdge(event) }
}

function leaveCategoryRow(event: DragEvent, groupId: string) {
  leaveDropTarget(event, () => {
    if (categoryOrderTarget.value?.id === groupId) categoryOrderTarget.value = null
    categoryDropTarget.value = ''
  })
}

function dropOnCategoryRow(event: DragEvent, group: ProjectTreeNode) {
  const from = draggingCategoryId.value
  if (!from) {
    void moveToCategory(event, group, 'sidebar')
    return
  }
  if (from === group.id || event.dataTransfer?.getData('application/x-astroagent-catalog-group') !== from) return
  event.preventDefault()
  const edge = categoryOrderEdge(event)
  clearCategoryOrderDrag()
  const ids = [...new Set([...categoryOrder.value, ...projectTree.value.map(item => item.id)])].filter(id => id !== from)
  const target = ids.indexOf(group.id)
  if (target < 0) return
  ids.splice(target + (edge === 'after' ? 1 : 0), 0, from)
  rememberCategoryOrder(ids)
}

function startCategoryDrag(event: DragEvent, entry: CatalogEntry) {
  if (!entry.can_manage || !event.dataTransfer || reorderBusy.value) {
    event.preventDefault()
    return
  }
  clearCategoryOrderDrag()
  draggingEntry.value = entry
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('application/x-siderfolio-catalog', entry.id)
}

function stopCategoryDrag() {
  draggingEntry.value = null
  categoryDropTarget.value = ''
  entryDropTarget.value = null
  clearTimeout(categoryExpandTimer)
  pendingCategoryExpand = ''
}

function allowCategoryDrop(event: DragEvent, targetId: string) {
  if (!draggingEntry.value) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  categoryDropTarget.value = targetId
  entryDropTarget.value = null
  if (!isProjectExpanded(targetId) && pendingCategoryExpand !== targetId) {
    clearTimeout(categoryExpandTimer)
    pendingCategoryExpand = targetId
    categoryExpandTimer = setTimeout(() => {
      if (draggingEntry.value && categoryDropTarget.value === targetId) setProjectExpanded(targetId, true)
      pendingCategoryExpand = ''
    }, 480)
  }
}

function allowEntryDrop(event: DragEvent, target: CatalogEntry, surface: CatalogDropSurface) {
  if (!draggingEntry.value || draggingEntry.value.id === target.id) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  clearTimeout(categoryExpandTimer)
  pendingCategoryExpand = ''
  categoryDropTarget.value = ''
  const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const placement = event.clientY < bounds.top + bounds.height / 2 ? 'before' : 'after'
  const current = entryDropTarget.value
  if (current?.id !== target.id || current.surface !== surface || current.placement !== placement) {
    entryDropTarget.value = { id: target.id, surface, placement }
  }
}

function leaveDropTarget(event: DragEvent, clear: () => void) {
  const inside = event.relatedTarget instanceof Node && (event.currentTarget as HTMLElement).contains(event.relatedTarget)
  if (!inside) clear()
}

function leaveEntryDrop(event: DragEvent, id: string, surface: CatalogDropSurface) {
  leaveDropTarget(event, () => {
    if (entryDropTarget.value?.id === id && entryDropTarget.value.surface === surface) entryDropTarget.value = null
  })
}

async function moveToCategory(event: DragEvent, category: ProjectTreeNode, surface: CatalogDropSurface, anchor?: CatalogEntry) {
  const dragged = draggingEntry.value
  if (!dragged || anchor?.id === dragged.id || event.dataTransfer?.getData('application/x-siderfolio-catalog') !== dragged.id) return
  // As for category headings, use the actual insertion position rather
  // than a hover target that can be cleared by native dragleave.
  const placement = anchor ? categoryOrderEdge(event) : 'after'
  event.preventDefault()
  stopCategoryDrag()
  if (reorderBusy.value) return
  try {
    await persistCatalogOrder({
      dragged, group: category, anchorId: anchor?.id, placement: anchor ? placement : 'end',
    }, surface)
  } catch (failure) { showError(failure) }
}

function moveBesideCard(event: DragEvent, target: CatalogEntry) {
  const category = projectTree.value.find(node => node.id === target.group_id)
  if (category) void moveToCategory(event, category, 'grid', target)
}

const modalTitle = computed(() => {
  if (modalKind.value === 'project') return bi('新建数据分类', 'New Data Group')
  if (modalKind.value === 'online') return bi('在线导入星表', 'Online Catalog Import')
  if (modalKind.value === 'tasks') return bi('任务中心', 'Task Center')
  if (modalKind.value === 'resources') return bi('资源下载', 'Resource Downloads')
  if (modalExisting.value) return bi(`发布新版本 · ${modalExisting.value.entry.name}`, `Publish New Version · ${modalExisting.value.entry.name}`)
  const target = groups.value.find(group => group.id === modalGroupId.value)
  return modalLockGroup.value && target
    ? bi(`导入${tableWord.value} · ${target.name}`, `Import Table · ${target.name}`)
    : bi(`导入${tableWord.value}`, isAstro.value ? 'Import Catalog' : 'Import Table')
})

let copyTimer: ReturnType<typeof setTimeout> | undefined
let listRevision = 0, indexRevision = 0, detailRevision = 0

function parseMode(value: unknown): WorkspaceMode {
  if (value === 'sql' || value === 'region' || value === 'match') return value
  return 'directory'
}

function showError(failure: unknown) {
  error.value = failure instanceof Error ? failure.message : bi('操作未完成，请重试。', 'Operation failed; please retry.')
}

// Share overlapping directory and tree reads, without caching across writes.
const pendingPages = new Map<string, Promise<CatalogPage>>()
function catalogPage(filters: typeof directoryFilters.value | { asset_type: 'catalog'; group_id?: string }, number: number) {
  const key = JSON.stringify([filters, number])
  const pending = pendingPages.get(key)
  if (pending) return pending
  const task = catalogsApi.list({ ...filters, page: number }).finally(() => {
    if (pendingPages.get(key) === task) pendingPages.delete(key)
  })
  pendingPages.set(key, task)
  return task
}

const indexRequests = new Map<string, Promise<void>>()

function indexEntryToCatalogEntry(item: CatalogIndexEntry & { tags?: string[] }): CatalogEntry {
  const existing = directory.value?.items.find(entry => entry.id === item.id)
    || allCatalogEntries.value.find(entry => entry.id === item.id)
    || indexedGroups.value.get(item.group_id)?.find(entry => entry.id === item.id)
  if (existing) {
    return {
      ...existing,
      group_id: item.group_id,
      group_name: item.group_name,
      key: item.key,
      name: item.name,
      tags: item.tags ?? existing.tags,
      asset_type: item.asset_type,
      display_order: item.display_order ?? existing.display_order ?? null,
      latest_version: item.latest_version,
      can_manage: item.can_manage,
      band: item.band || existing.band,
      facility: item.facility || existing.facility,
      target_name: item.target_name || existing.target_name,
    }
  }
  return {
    id: item.id,
    group_id: item.group_id,
    group_name: item.group_name,
    key: item.key,
    name: item.name,
    description: '',
    tags: item.tags ?? [],
    latest_version: item.latest_version,
    can_manage: item.can_manage,
    display_order: item.display_order ?? null,
    asset_type: item.asset_type,
    band: item.band || '',
    facility: item.facility || '',
    target_name: item.target_name || '',
    icrs_ra: null,
    icrs_dec: null,
    radius_deg: null,
    obs_mjd: null,
    policy: {
      allow_download: false,
      allow_copy: false,
      allow_model_summary: false,
      allow_model_rows: false,
    },
  }
}

function invalidateIndex() {
  indexRevision++
  pendingPages.clear()
  indexRequests.clear()
  busyGroups.value.clear()
  indexedGroups.value.clear()
  indexComplete.value = false
  allCatalogEntries.value = []
}

// A reorder is a write followed by a quiet reconciliation, not a directory
// navigation. Keep the mounted rows visible throughout, and fence old reads
// which started before the write so they cannot snap the ordering back.
async function persistCatalogOrder(change: CatalogOrderChange, surface: CatalogDropSurface) {
  if (reorderBusy.value) return
  reorderBusy.value = true
  optimisticOrder.value = change
  const { dragged, group, anchorId, placement } = change
  const changesGroup = dragged.group_id !== group.id
  const affected = [...new Set([dragged.group_id, group.id])]
  // Fence older index reads at the start of each new gesture. This also
  // lets a second sort proceed while the previous quiet read is still pending.
  const revision = ++indexRevision
  pendingPages.clear()
  indexRequests.clear()
  busyGroups.value = new Set()
  try {
    await catalogsApi.reorder(dragged.id, anchorId
      ? { anchor_id: anchorId, placement: placement === 'end' ? 'after' : placement }
      : { group_id: group.id, placement: 'end' })
    if (revision !== indexRevision) return

    // Commit the optimistic order to the currently loaded cache. All older
    // reads must be ignored, but unrelated existing groups stay mounted.
    pendingPages.clear()
    const next = applyIndexOrder(rawTreeEntries.value, change)
    if (indexComplete.value) {
      allCatalogEntries.value = next
    } else {
      const groupsNext = new Map(indexedGroups.value)
      for (const id of affected) groupsNext.set(id, next.filter(item => item.group_id === id))
      indexedGroups.value = groupsNext
    }
    optimisticOrder.value = null
    if (changesGroup && detail.value?.entry.id === dragged.id) {
      const result = detail.value
      detail.value = { ...result, entry: { ...result.entry, group_id: group.id, group_name: group.name } }
    }
    // Avoid a redundant load on the already cached destination.
    setProjectExpanded(group.id, true)

    const filteredGroup = filterCategoryId.value
    const visibleMembershipChanged = changesGroup && (!filteredGroup
      || filteredGroup === dragged.group_id || filteredGroup === group.id)

    const reconcile = Promise.all(affected.map(async id => {
      try {
        const result = await catalogsApi.index(id, 'catalog')
        if (revision !== indexRevision) return
        const items = result.items.filter(item => item.asset_type === 'catalog' && item.group_id === id)
          .map(indexEntryToCatalogEntry)
        if (indexComplete.value) {
          allCatalogEntries.value = [...allCatalogEntries.value.filter(item => item.group_id !== id), ...items]
        } else {
          const groupsNext = new Map(indexedGroups.value)
          groupsNext.set(id, items)
          indexedGroups.value = groupsNext
        }
      } catch {
        // The write succeeded. Keep the committed order and never clear the
        // visible list or report a failed write just because this read failed.
        // The next directory visit rechecks canonical server state.
      }
    }))
    // The write is complete: do not make the next drag wait for this read.
    void Promise.all([reconcile, ...(surface === 'grid' || visibleMembershipChanged ? [readDirectory()] : [])])
      .then(() => { if (revision === indexRevision) void readCatalogIndex() })
  } finally {
    // A failed write restores the original cache by dropping the overlay.
    optimisticOrder.value = null
    reorderBusy.value = false
  }
}

// Single-shot lightweight index read (F01); an empty group key requests all entries for SQL/cross-catalog tools.
function loadEntries(group = ''): Promise<void> {
  if (indexComplete.value || (group && indexedGroups.value.has(group))) return Promise.resolve()
  const pending = indexRequests.get('') || indexRequests.get(group)
  if (pending) return pending
  const revision = indexRevision
  busyGroups.value.add(group)
  const task = (async () => {
    const result = await catalogsApi.index(group || undefined, 'catalog')
    if (revision !== indexRevision || indexComplete.value) return
    const items = result.items.filter(item => item.asset_type === 'catalog').map(indexEntryToCatalogEntry)
    if (group) {
      const next = new Map(indexedGroups.value)
      next.set(group, items)
      indexedGroups.value = next
    } else {
      allCatalogEntries.value = items
      indexedGroups.value = new Map()
      indexComplete.value = true
    }
  })().catch(failure => {
    if (revision === indexRevision) showError(failure)
  }).finally(() => {
    if (revision !== indexRevision) return
    indexRequests.delete(group)
    busyGroups.value.delete(group)
  })
  indexRequests.set(group, task)
  return task
}

async function readCatalogIndex() {
  if (indexComplete.value) return
  if (mode.value !== 'directory' || (isAstro.value && surveysOpen.value)) return loadEntries()
  const ids = collectionsOpen.value
    ? groups.value.filter(group => isProjectExpanded(group.id)).map(group => group.id)
    : []
  if (detail.value?.entry.can_manage) ids.push(detail.value.entry.group_id)
  await Promise.all(ids.map(loadEntries))
}

async function readDirectory() {
  const revision = ++listRevision
  const indexAtRead = indexRevision
  const filters = directoryFilters.value
  const filterKey = directoryFilterKey.value
  loading.value = true
  try {
    const result = await catalogPage(filters, page.value)
    if (revision === listRevision) {
      if (appliedDirectoryFilterKey.value !== filterKey) {
        isFilterSwitch.value = directory.value !== null && mode.value === 'directory' && !catalogId.value
        appliedDirectoryFilterKey.value = filterKey
      }
      directory.value = result
      if (indexAtRead === indexRevision && !reorderBusy.value
        && page.value === 1 && filterKey === JSON.stringify({ asset_type: 'catalog' })) {
        if (!result.has_more) {
          allCatalogEntries.value = result.items
          indexComplete.value = true
          indexedGroups.value.clear()
        }
      }
      void readCatalogIndex()
    }
  } catch (failure) {
    if (revision === listRevision) showError(failure)
  } finally { if (revision === listRevision) loading.value = false }
}

async function readDetail(id: string, version?: number) {
  const revision = ++detailRevision
  detail.value = null
  if (!id) { loadingDetail.value = false; return }
  loadingDetail.value = true
  try {
    const result = await catalogsApi.detail(id, version)
    if (revision === detailRevision) {
      detail.value = result
      if (result.entry.asset_type === 'catalog') {
        sqlCatalogId.value = result.entry.id
        sqlVersion.value = result.data.version
      }
    }
  } catch (failure) {
    if (revision === detailRevision) showError(failure)
  } finally { if (revision === detailRevision) loadingDetail.value = false }
}

watch(directoryFilterKey, () => {
  if (page.value === 1) void readDirectory()
  else page.value = 1
})
watch(page, readDirectory, { immediate: true })
watch(() => route.query.mode, value => {
  mode.value = parseMode(value)
  if (mode.value !== 'directory') void readCatalogIndex()
})
watch([catalogId, () => route.query.version], ([id, value]) => {
  const version = typeof value === 'string' && /^[1-9]\d*$/.test(value) ? Number(value) : undefined
  if (!route.query.mode) mode.value = 'directory'
  if (id) {
    sqlCatalogId.value = id
    sqlVersion.value = version
  }
  void readDetail(id, version)
}, { immediate: true })
watch([mode, catalogId], ([activeMode, id]) => {
  if (activeMode !== 'directory' || id) isFilterSwitch.value = false
})

async function resolveTargetName() {
  const name = targetQuery.value.trim()
  if (!name || resolvingTarget.value) return
  resolvingTarget.value = true
  error.value = ''
  try {
    const res = await catalogsApi.resolveTarget(name)
    resolvedTarget.value = res
    skyRa.value = res.ra_deg.toFixed(5)
    skyDec.value = res.dec_deg.toFixed(5)
    applySkyCone(true)
    toast.value = bi(`已从 SIMBAD 解析 ${res.main_id}（RA ${res.ra_deg.toFixed(4)}°, Dec ${res.dec_deg.toFixed(4)}°）`, `Resolved ${res.main_id} via SIMBAD (RA ${res.ra_deg.toFixed(4)}°, Dec ${res.dec_deg.toFixed(4)}°)`)
  } catch (failure) {
    showError(failure)
  } finally {
    resolvingTarget.value = false
  }
}

function applySkyCone(fromTarget = false) {
  const raText = trimNumericInput(skyRa.value)
  const decText = trimNumericInput(skyDec.value)
  const radText = trimNumericInput(skyRadiusArcmin.value)
  if (!raText || !decText) {
    showError(new Error(bi('请先输入 RA 与 Dec 坐标。', 'Enter RA and Dec coordinates first.')))
    return
  }
  const ra = Number(raText)
  const dec = Number(decText)
  const radArcmin = radText ? Number(radText) : 30
  if (!Number.isFinite(ra) || ra < 0 || ra >= 360 || !Number.isFinite(dec) || dec < -90 || dec > 90) {
    showError(new Error(bi('请输入合法的 ICRS 坐标：赤经 [0, 360)，赤纬 [-90, 90]。', 'Enter valid ICRS coordinates: RA in [0, 360), Dec in [-90, 90].')))
    return
  }
  if (!Number.isFinite(radArcmin) || radArcmin <= 0 || radArcmin > 10800) {
    showError(new Error(bi('查询半径须大于 0 且不超过 10800 角分（180°）。', 'Search radius must be between 0 and 10,800 arcmin (180°).')))
    return
  }
  if (!fromTarget) resolvedTarget.value = null
  error.value = ''
  activeCone.value = {
    ra_deg: ra,
    dec_deg: dec,
    radius_deg: Number((radArcmin / 60.0).toFixed(6)),
  }
}

function clearSkyCone() {
  targetQuery.value = ''
  resolvedTarget.value = null
  skyRa.value = ''
  skyDec.value = ''
  activeCone.value = null
}

const hasAdvancedFilters = computed(() => Boolean(
  filterTags.value.length
  || filterFacility.value.length
  || filterTargetName.value.trim()
  || obsDateFrom.value
  || obsDateTo.value
  || filterAllowDownload.value
  || filterAllowCopy.value
  || filterAllowModelSummary.value
  || filterAllowModelRows.value,
))

const hasAnyFilter = computed(() => Boolean(
  filterBand.value || filterCategoryId.value || activeCone.value || hasAdvancedFilters.value,
))

function clearAdvancedFilters() {
  filterTags.value = []
  filterFacility.value = []
  filterTargetName.value = ''
  obsDateFrom.value = ''
  obsDateTo.value = ''
  filterAllowDownload.value = false
  filterAllowCopy.value = false
  filterAllowModelSummary.value = false
  filterAllowModelRows.value = false
}

function clearAllFilters() {
  filterBand.value = ''
  filterCategoryId.value = ''
  clearSkyCone()
  clearAdvancedFilters()
}

function canOpenProjectMenu(project: ProjectTreeNode): boolean {
  return project.id !== uncategorizedId.value
    && (isAdmin.value || (isAstro.value && ((!indexComplete.value && !indexedGroups.value.has(project.id)) || project.items.length > 0)))
}

function closeProjectMenu(restoreFocus = false) {
  if (!projectMenuId.value) return
  projectMenuId.value = ''
  if (restoreFocus && projectMenuTrigger?.isConnected) {
    const trigger = projectMenuTrigger
    void nextTick(() => trigger.focus({ preventScroll: true }))
  }
}

async function openProjectContextMenu(event: MouseEvent, project: ProjectTreeNode) {
  if (!canOpenProjectMenu(project)) return
  event.preventDefault()
  const row = event.currentTarget as HTMLElement
  const trigger = row.querySelector<HTMLButtonElement>('.catalog-tree-project-btn') ?? row
  const rect = trigger.getBoundingClientRect()
  const keyboard = !event.clientX && !event.clientY
  const x = keyboard ? rect.left + 12 : event.clientX
  const y = keyboard ? rect.bottom : event.clientY
  const id = project.id
  projectMenuTrigger = trigger
  projectMenuId.value = id
  projectMenuPosition.value = { left: `${Math.round(x)}px`, top: `${Math.round(y)}px` }
  await loadEntries(id)
  if (projectMenuId.value !== id) return
  await nextTick()
  const menuEl = projectMenuRef.value
  if (!menuEl) return
  const items = menuEl.querySelectorAll<HTMLButtonElement>('button[role="menuitem"]')
  if (!items.length) {
    closeProjectMenu(false)
    return
  }
  projectMenuPosition.value = {
    left: `${Math.max(8, Math.min(x, window.innerWidth - menuEl.offsetWidth - 8))}px`,
    top: `${Math.max(8, Math.min(y, window.innerHeight - menuEl.offsetHeight - 8))}px`,
  }
  items[0]?.focus({ preventScroll: true })
}

function handleProjectMenuKey(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    closeProjectMenu(true)
    return
  }
  if (event.key === 'Tab') {
    closeProjectMenu(false)
    return
  }
  if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    event.preventDefault()
    const items = Array.from(projectMenuRef.value?.querySelectorAll<HTMLButtonElement>('button[role="menuitem"]') || [])
    if (!items.length) return
    const idx = items.indexOf(document.activeElement as HTMLButtonElement)
    const next = event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? items.length - 1
        : (idx + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
    items[next]?.focus({ preventScroll: true })
  }
}

function handleProjectMenuBlur(event: FocusEvent) {
  if (!(event.relatedTarget instanceof Node) || !projectMenuRef.value?.contains(event.relatedTarget)) {
    closeProjectMenu(false)
  }
}

function handleOutsideMenuPointer(event: PointerEvent) {
  if (!projectMenuId.value) return
  const target = event.target as Node | null
  if (target && !projectMenuRef.value?.contains(target)) {
    closeProjectMenu(false)
  }
}

function handleViewportDismiss() {
  if (projectMenuId.value) closeProjectMenu(false)
}

onMounted(() => {
  phoneMedia = window.matchMedia('(max-width: 768px)')
  syncPhoneMode()
  phoneMedia.addEventListener('change', syncPhoneMode)
  window.addEventListener('keydown', handlePhoneDrawerKey)
  if (mode.value !== 'directory') void readCatalogIndex()
  void catalogsApi.tasks()
    .then(list => { activeTaskCount.value = list.filter(task => task.state === 'queued' || task.state === 'running').length })
    .catch(() => {})
  document.addEventListener('pointerdown', handleOutsideMenuPointer, true)
  window.addEventListener('resize', handleViewportDismiss, { passive: true })
  window.addEventListener('scroll', handleViewportDismiss, { capture: true, passive: true })
})
onBeforeUnmount(() => {
  phoneMedia?.removeEventListener('change', syncPhoneMode)
  window.removeEventListener('keydown', handlePhoneDrawerKey)
  clearTimeout(copyTimer)
  clearTimeout(categoryExpandTimer)
  listRevision++
  indexRevision++
  detailRevision++
  document.removeEventListener('pointerdown', handleOutsideMenuPointer, true)
  window.removeEventListener('resize', handleViewportDismiss)
  window.removeEventListener('scroll', handleViewportDismiss, true)
  setHeaderInert?.(false)
})

function goOverview(projectFilterId = '') {
  closePhoneDirectory()
  closePhoneTools()
  mode.value = 'directory'
  selectedProjectId.value = projectFilterId
  filterCategoryId.value = projectFilterId
  if (route.path !== '/catalogs' || route.query.mode || route.query.version) {
    void router.push({ path: '/catalogs' })
  }
}

function isProjectExpanded(id: string) {
  return Boolean(expandedProjects.value[id])
}

function setProjectExpanded(id: string, expanded: boolean) {
  expandedProjects.value = { ...expandedProjects.value, [id]: expanded }
  saveExpansion(projectExpansionKey.value, expandedProjects.value)
  if (expanded) void loadEntries(id)
}

function toggleProjectCollapse(id: string) {
  setProjectExpanded(id, !isProjectExpanded(id))
}

function focusProject(id: string) {
  goOverview(id)
}

async function openProjectAction(kind: 'rename' | 'delete', project: ProjectTreeNode) {
  closeProjectMenu(false)
  projectActionKind.value = kind
  projectActionTarget.value = project
  renameDraft.value = project.name
  await nextTick()
  if (projectActionDialog.value && !projectActionDialog.value.open) {
    projectActionDialog.value.showModal()
  }
}

async function closeProjectAction() {
  if (projectActionBusy.value) return
  if (projectActionDialog.value?.open) await closeDialogWithMotion(projectActionDialog.value)
  projectActionKind.value = null
  projectActionTarget.value = null
  renameDraft.value = ''
}

async function submitProjectAction() {
  if (projectActionBusy.value || !projectActionTarget.value || !projectActionKind.value) return
  const target = projectActionTarget.value
  const kind = projectActionKind.value
  projectActionBusy.value = true
  try {
    if (kind === 'rename') {
      const nextName = renameDraft.value.trim()
      if (!nextName || nextName === target.name) {
        projectActionBusy.value = false
        closeProjectAction()
        return
      }
      await catalogsApi.renameGroup(target.id, nextName)
      toast.value = bi(`已将分类重命名为「${nextName}」。`, `Renamed group to "${nextName}".`)
      if (detail.value?.entry.group_id === target.id) {
        void readDetail(detail.value.entry.id, detail.value.data.version)
      }
    } else {
      await catalogsApi.deleteGroup(target.id)
      toast.value = bi(`已删除数据分类「${target.name}」。`, `Deleted group "${target.name}".`)
      if (selectedProjectId.value === target.id) selectedProjectId.value = ''
      if (filterCategoryId.value === target.id) filterCategoryId.value = ''
      const nextExpanded = { ...expandedProjects.value }
      delete nextExpanded[target.id]
      expandedProjects.value = nextExpanded
      saveExpansion(projectExpansionKey.value, nextExpanded)
    }
    projectActionBusy.value = false
    closeProjectAction()
    invalidateIndex()
    void readDirectory()
    void readCatalogIndex()
  } catch (failure) {
    projectActionBusy.value = false
    showError(failure)
  }
}

function selectToolMode(next: 'sql' | 'region' | 'match') {
  if (mode.value === next) {
    mode.value = 'directory'
    if (route.query.mode) {
      const query = { ...route.query }
      delete query.mode
      void router.replace({ path: route.path, query })
    }
    return
  }
  mode.value = next
  void readCatalogIndex()
  if (route.query.mode !== next) {
    void router.replace({ path: route.path, query: { ...route.query, mode: next } })
  }
}

function openCatalog(id: string, version?: number) {
  mode.value = 'directory'
  return router.push({ path: `/catalogs/${id}`, query: version ? { version } : {} })
}

function handleDirectoryClick(entry: CatalogEntry) {
  closePhoneDirectory()
  if (mode.value === 'sql' && entry.asset_type === 'catalog') {
    sqlCatalogId.value = entry.id
    sqlVersion.value = undefined
    return
  }
  if ((mode.value === 'region' || mode.value === 'match') && entry.asset_type === 'catalog') {
    comparisonRef.value?.toggleFromSidebar(entry)
    return
  }
  void openCatalog(entry.id)
}

async function openToolForProject(next: 'region' | 'match', projectId: string) {
  toolProjectId.value = projectId
  mode.value = next
  if (route.query.mode !== next) {
    void router.replace({ path: route.path, query: { ...route.query, mode: next } })
  }
  await readCatalogIndex()
  if (mode.value !== next || toolProjectId.value !== projectId) return
  await nextTick()
  comparisonRef.value?.applyProject(projectId)
}

function openSqlFor(id?: string, version?: number) {
  if (id) {
    sqlCatalogId.value = id
    sqlVersion.value = version
  } else if (detail.value && detail.value.entry.asset_type === 'catalog') {
    sqlCatalogId.value = detail.value.entry.id
    sqlVersion.value = detail.value.data.version
  }
  mode.value = 'sql'
  if (route.query.mode !== 'sql') {
    void router.replace({ path: route.path, query: { ...route.query, mode: 'sql' } })
  }
}

function handleSqlCatalogSelect(id: string, version?: number) {
  sqlCatalogId.value = id
  sqlVersion.value = version
}

async function openModal(kind: ModalKind, groupIdValue?: string, existingDetail: CatalogDetail | null = null) {
  modalKind.value = kind
  modalLockGroup.value = Boolean(groupIdValue)
  modalGroupId.value = groupIdValue || existingDetail?.entry.group_id || ''
  modalExisting.value = existingDetail
  modalNonce.value++
  await nextTick()
  if (modalDialog.value && !modalDialog.value.open) {
    modalDialog.value.showModal()
  }
}

async function closeModal() {
  if (modalDialog.value?.open) await closeDialogWithMotion(modalDialog.value)
  modalKind.value = null
  modalExisting.value = null
}

async function copyQueryKey(key: string) {
  try {
    await navigator.clipboard.writeText(`cat.${key}`)
    copiedKey.value = true
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { copiedKey.value = false }, 1600)
  } catch { /* Ignore clipboard unavailability */ }
}

async function published(value: CatalogDetail) {
  closeModal()
  toast.value = bi(`已发布，当前查看第 ${value.data.version} 版。`, `Published; viewing v${value.data.version}.`)
  invalidateIndex()
  void readDirectory()
  void readCatalogIndex()
  await openCatalog(value.entry.id, value.data.version)
}

function handleCollectionCreated(created: CatalogGroup) {
  closeModal()
  selectedProjectId.value = created.id
  filterCategoryId.value = created.id
  setProjectExpanded(created.id, true)
  void readDirectory()
}

async function updateDetailView() {
  if (detail.value) await readDetail(detail.value.entry.id, detail.value.data.version)
  invalidateIndex()
  void readDirectory()
  void readCatalogIndex()
  toast.value = bi('已更新数据设置。', 'Catalog settings updated.')
}

async function archive() {
  await router.push('/catalogs')
  invalidateIndex()
  void readDirectory()
  void readCatalogIndex()
  toast.value = isAstro.value ? bi('已归档该天文数据。', 'Astronomical asset archived.') : `已归档该${domainLabel.value}数据。`
}

function bandLabel(band: string): string {
  return localizeBandLabel(band, locale.value)
}
</script>

<template>
  <div class="workbench workspace-panes catalog-workspace">
    <div
      class="catalog-layout"
      :style="sidebarWidth === null ? undefined : { '--catalog-sidebar-width': `${sidebarWidth}px` }"
      :data-resizing="resizingSidebar ? 'left' : undefined"
    >
      <div v-if="phoneMode && phoneDirectoryOpen" class="catalog-phone-scrim" aria-hidden="true" @click="closePhoneDirectory()" />
      <aside id="catalog-phone-directory" ref="sidebarRef" class="catalog-directory" :class="{ 'is-phone-open': phoneDirectoryOpen }" :inert="phoneMode && !phoneDirectoryOpen" :role="phoneMode ? 'dialog' : undefined" :aria-modal="phoneMode && phoneDirectoryOpen ? true : undefined" :aria-label="isAstro ? bi('天文数据库目录', 'Catalog archive directory') : domainLabel + '数据库目录'" :aria-busy="loading">
        <div v-show="!phoneAccountOpen" class="catalog-sidebar-body">
          <div class="catalog-sidebar-head">
            <button
              type="button"
              class="catalog-sidebar-title catalog-sidebar-home"
              :title="isAstro ? bi('返回天文数据库检索首页', 'Back to Catalog Archive Home') : '返回' + domainLabel + '数据库检索首页'"
              @click="goOverview('')"
            >
              <span class="catalog-sidebar-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24">
                  <ellipse cx="12" cy="5.5" rx="7.5" ry="3" />
                  <path d="M4.5 5.5v6.5c0 1.66 3.36 3 7.5 3s7.5-1.34 7.5-3V5.5" />
                  <path d="M4.5 12v6.5c0 1.66 3.36 3 7.5 3s7.5-1.34 7.5-3V12" />
                </svg>
              </span>
              <h1>{{ isAstro ? bi('天文数据库', 'Astronomical Catalogs') : domainLabel + '数据库' }}</h1>
            </button>
            <button ref="phoneDirectoryClose" type="button" class="catalog-phone-btn catalog-phone-close" :aria-label="bi('关闭分类目录', 'Close groups')" @click="closePhoneDirectory()">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg>
            </button>
          </div>

          <div v-if="isAdmin" class="catalog-search-wrap">
            <div class="catalog-sidebar-actions">
              <button
                type="button"
                class="catalog-sidebar-action-btn is-accent"
                @click="openModal('import')"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12 3v12m0 0-4-4m4 4 4-4" />
                  <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
                </svg>
                <span>{{ bi('导入' + tableWord, 'Import') }}</span>
              </button>
              <button
                type="button"
                class="catalog-sidebar-action-btn"
                @click="openModal('project')"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M3 7V5a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
                  <path d="M12 10v6M9 13h6" />
                </svg>
                <span>{{ bi('新建分类', 'New Group') }}</span>
              </button>
            </div>
          </div>

          <div class="catalog-directory-scroll">
            <div v-if="loading && !directory" class="catalog-skeleton-stack" aria-hidden="true">
              <div class="catalog-skeleton-item" />
              <div class="catalog-skeleton-item" />
              <div class="catalog-skeleton-item" />
            </div>

            <template v-else-if="directory">
              <details v-if="isAstro" class="survey-browser" :open="surveysOpen">
                <summary class="catalog-directory-heading" @click.prevent="toggleSurvey()">
                  {{ bi('巡天来源', 'Surveys') }}
                  <svg class="survey-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5" /></svg>
                </summary>
                <div v-if="busyGroups.has('')" class="catalog-tree-empty-leaf" role="status">{{ bi('加载中…', 'Loading…') }}</div>
                <div v-else-if="indexComplete && !surveys.length" class="catalog-tree-empty-leaf">{{ bi('暂无巡天数据', 'No survey data') }}</div>
                <details
                  v-for="survey in surveys"
                  :key="survey.id"
                  class="survey-group"
                  :open="surveyExpansion[survey.id] ?? false"
                >
                  <summary class="survey-heading" @click.prevent="toggleSurvey(survey.id)">
                    <svg class="survey-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5" /></svg>
                    <svg class="catalog-tree-folder-icon" viewBox="0 0 24 24" aria-hidden="true">
                      <circle cx="12" cy="12" r="7" />
                      <ellipse cx="12" cy="12" rx="11" ry="3.5" transform="rotate(-35 12 12)" />
                    </svg>
                    <span class="catalog-tree-project-name">{{ survey.name }}</span>
                  </summary>
                  <div class="survey-items">
                    <span class="survey-description">{{ surveyChildLabel(survey.description, survey.name) }}</span>
                    <button
                      v-for="item in survey.items"
                      :key="item.id"
                      type="button"
                      class="survey-item"
                      :title="item.name"
                      :aria-label="item.name"
                      :aria-pressed="isSidebarCatalogActive(item.id)"
                      @click="handleDirectoryClick(item)"
                    >
                      <svg class="catalog-tree-folder-icon" viewBox="0 0 24 24" aria-hidden="true">
                        <rect x="3" y="4" width="18" height="16" rx="2" />
                        <path d="M3 9h18M3 14.5h18M9 9v11" />
                      </svg>
                      <span>{{ surveyChildLabel(item.name, survey.name) }}</span>
                    </button>
                  </div>
                </details>
              </details>
              <button
                v-if="isAstro"
                type="button"
                class="catalog-directory-heading collection-toggle"
                :aria-expanded="collectionsOpen"
                @click="toggleCollections"
              >
                {{ bi('管理分组', 'Managed collections') }}
                <svg class="survey-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m7 10 5 5 5-5" /></svg>
              </button>
              <div v-if="!projectTree.length && !loading" v-show="collectionsOpen" class="catalog-sidebar-empty">
                <p class="ui-empty-inline">{{ bi('当前数据库暂无已发布' + tableWord + '。', 'No published catalogs in archive yet.') }}</p>
              </div>

              <div v-else v-show="collectionsOpen" class="catalog-tree" role="tree" :aria-label="bi('按分类组织的星表目录', 'Catalogs grouped by collection')">
                <section
                  v-for="project in projectTree"
                  :key="project.id"
                  class="catalog-tree-group"
                  :class="{ 'is-focused': !catalogId && mode === 'directory' && selectedProjectId === project.id }"
                >
                  <div
                    class="catalog-tree-project-row"
                    :class="{
                      'catalog-category-drop-target': categoryDropTarget === project.id,
                      'catalog-drop-before': categoryOrderTarget?.id === project.id && categoryOrderTarget.edge === 'before',
                      'catalog-drop-after': categoryOrderTarget?.id === project.id && categoryOrderTarget.edge === 'after',
                    }"
                    :draggable="!phoneMode && projectTree.length > 1"
                    @dragstart="beginCategoryOrderDrag($event, project.id)"
                    @dragend="clearCategoryOrderDrag"
                    @dragover="dragOverCategoryRow($event, project.id)"
                    @dragleave="leaveCategoryRow($event, project.id)"
                    @drop="dropOnCategoryRow($event, project)"
                    @contextmenu="openProjectContextMenu($event, project)"
                  >
                    <button
                      type="button"
                      class="catalog-tree-toggle"
                      :aria-expanded="isProjectExpanded(project.id)"
                      :aria-label="`${isProjectExpanded(project.id) ? bi('收起', 'Collapse') : bi('展开', 'Expand')} ${project.name}`"
                      @click="toggleProjectCollapse(project.id)"
                    >
                      <svg :class="{ 'is-collapsed': !isProjectExpanded(project.id) }" viewBox="0 0 24 24" aria-hidden="true">
                        <path d="m7 10 5 5 5-5" />
                      </svg>
                    </button>

                    <button
                      type="button"
                      class="catalog-tree-project-btn"
                      :aria-pressed="!catalogId && mode === 'directory' && selectedProjectId === project.id"
                      :aria-haspopup="canOpenProjectMenu(project) ? 'menu' : undefined"
                      :aria-expanded="canOpenProjectMenu(project) ? projectMenuId === project.id : undefined"
                      @click="focusProject(project.id)"
                    >
                      <svg class="catalog-tree-folder-icon" viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M3 7V5a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
                      </svg>
                      <span class="catalog-tree-project-name">{{ project.name }}</span>
                    </button>
                  </div>

                  <div
                    class="catalog-tree-disclosure"
                    :class="{ 'is-open': isProjectExpanded(project.id) }"
                    :inert="!isProjectExpanded(project.id)"
                    :aria-hidden="!isProjectExpanded(project.id)"
                  >
                    <div class="catalog-tree-disclosure-inner">
                      <TransitionGroup tag="ul" name="catalog-entry-order" class="catalog-tree-children">
                        <li v-if="!project.items.length && (busyGroups.has(project.id) || busyGroups.has(''))" key="loading" class="catalog-tree-empty-leaf">{{ bi('加载中…', 'Loading…') }}</li>
                        <li v-else-if="!project.items.length" key="empty" class="catalog-tree-empty-leaf">{{ bi('暂无' + tableWord, 'Empty') }}</li>
                        <li
                          v-for="entry in project.items" :key="entry.id"
                          :class="entryDropClass(entry.id, 'sidebar')"
                          @dragover.stop="allowEntryDrop($event, entry, 'sidebar')"
                          @dragleave="leaveEntryDrop($event, entry.id, 'sidebar')"
                          @drop.stop="moveToCategory($event, project, 'sidebar', entry)"
                        >
                          <button
                            type="button"
                            class="catalog-directory-item"
                            :aria-pressed="isSidebarCatalogActive(entry.id)"
                            :draggable="entry.can_manage && !phoneMode"
                            @dragstart="startCategoryDrag($event, entry)"
                            @dragend="stopCategoryDrag"
                            @click="handleDirectoryClick(entry)"
                          >
                            <span class="catalog-dir-top">
                              <strong>{{ entry.name }}</strong>
                              <span class="ui-pill ui-pill-neutral catalog-ver-pill">v{{ entry.latest_version }}</span>
                            </span>
                            <span class="catalog-dir-sub">
                              <code>cat.{{ entry.key }}</code>
                              <template v-if="entry.facility"> · {{ entry.facility }}</template>
                            </span>
                          </button>
                        </li>
                      </TransitionGroup>
                    </div>
                  </div>
                </section>
              </div>
            </template>
          </div>

          <div v-if="directory && (page > 1 || directory.has_more)" class="catalog-sidebar-footer">
            <button type="button" :disabled="loading || page <= 1" @click="page--">{{ bi('上一页', 'Prev') }}</button>
            <small>{{ bi(`第 ${page} 页`, `Page ${page}`) }}</small>
            <button type="button" :disabled="loading || !directory.has_more" @click="page++">{{ bi('下一页', 'Next') }}</button>
          </div>
        </div>
        <div v-if="phoneMode && phoneAccountOpen" class="catalog-phone-account">
          <button ref="phoneAccountBack" type="button" class="catalog-phone-btn" @click="backFromPhoneAccount">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
            {{ bi('返回分类目录', 'Back to groups') }}
          </button>
          <WorkspaceAccountMenu mode="drawer-page" @navigate="closePhoneDirectory(false)" />
        </div>
        <footer v-show="!phoneAccountOpen" class="workspace-account-footer">
          <WorkspaceAccountMenu :mode="phoneMode ? 'drawer-trigger' : undefined" @open-drawer-page="openPhoneAccount" @navigate="closePhoneDirectory(false)" />
        </footer>
      </aside>

      <div
        class="workbench-resizer catalog-sidebar-resizer"
        role="separator"
        aria-orientation="vertical"
        :aria-label="bi('拖拽调整左侧边栏宽度（双击恢复默认）', 'Resize sidebar (double-click to reset)')"
        :title="bi('拖拽调整左侧边栏宽度，双击恢复默认', 'Resize sidebar, double-click to reset')"
        tabindex="0"
        @pointerdown="startSidebarResize"
        @dblclick="resetSidebarResize"
        @keydown.left.prevent="stepSidebarResize(-20)"
        @keydown.right.prevent="stepSidebarResize(20)"
        @keydown.home.prevent="resetSidebarResize"
      />

      <main class="catalog-shell" :inert="phoneMode && phoneDirectoryOpen" :aria-busy="loadingDetail">
        <header class="workspace-pane-header catalog-pane-header">
          <div class="catalog-phone-controls">
            <button
              v-if="catalogId || mode !== 'directory'"
              type="button"
              class="catalog-phone-btn"
              @click="goOverview(filterCategoryId)"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
              {{ bi('返回目录', 'Catalogs') }}
            </button>
            <button
              v-else
              ref="phoneDirectoryTrigger"
              type="button"
              class="catalog-phone-btn"
              aria-controls="catalog-phone-directory"
              :aria-expanded="phoneDirectoryOpen"
              @click="openPhoneDirectory"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h7l2 2h9v12H3z" /></svg>
              {{ bi('分类目录', 'Groups') }}
            </button>
            <button
              type="button"
              class="catalog-phone-btn is-primary"
              aria-controls="catalog-phone-tools"
              aria-haspopup="dialog"
              :aria-expanded="phoneToolsOpen"
              @click="openPhoneTools"
            >
              {{ toolModes.find(item => item.value === mode)?.label || bi('工具与资源', 'Tools & Resources') }}
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
            </button>
          </div>
          <dialog
            v-if="phoneMode"
            id="catalog-phone-tools"
            ref="phoneToolsDialog"
            class="catalog-phone-tools"
            aria-labelledby="catalog-phone-tools-title"
            @click.self="closePhoneTools"
            @close="phoneToolsOpen = false"
          >
            <div class="catalog-phone-tools-content">
              <header class="catalog-phone-tools-heading">
                <h2 id="catalog-phone-tools-title">{{ bi('工具与资源', 'Tools & Resources') }}</h2>
                <button type="button" :aria-label="bi('关闭工具', 'Close tools')" data-tooltip="" autofocus @click="closePhoneTools">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg>
                </button>
              </header>
              <div class="catalog-phone-tools-list">
                <template v-if="isAstro">
                  <button
                    v-for="item in toolModes"
                    :key="item.value"
                    type="button"
                    :aria-pressed="mode === item.value"
                    @click="async () => { await closePhoneTools(); selectToolMode(item.value) }"
                  >
                    <span>{{ item.label }}</span>
                    <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="mode === item.value ? 'm5 12 4 4 10-10' : 'm9 6 6 6-6 6'" /></svg>
                  </button>
                  <button type="button" @click="closePhoneTools(); openModal('tasks')">
                    <span>{{ bi('任务中心', 'Tasks') }}</span>
                    <span v-if="activeTaskCount" class="catalog-task-badge">{{ activeTaskCount }}</span>
                    <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
                  </button>
                </template>
                <button type="button" @click="closePhoneTools(); openModal('resources')">
                  <span>{{ bi('资源下载', 'Resources') }}</span>
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
                </button>
                <button v-if="detail" type="button" @click="copyQueryKey(detail.entry.key)">
                  <span>{{ copiedKey ? bi('已复制', 'Copied') : bi('复制表标识', 'Copy table key') }}</span>
                </button>
              </div>
            </div>
          </dialog>
          <div v-if="isAstro" class="ui-segmented catalog-segmented" role="tablist" :aria-label="bi('数据库分析工具', 'Catalog analysis tools')">
            <button
              v-for="item in toolModes"
              :key="item.value"
              type="button"
              role="tab"
              :aria-selected="mode === item.value"
              :aria-pressed="mode === item.value"
              :data-tooltip="item.tip"
              @click="selectToolMode(item.value)"
            >
              <svg v-if="item.value === 'sql'" class="catalog-tab-icon" viewBox="0 0 24 24" aria-hidden="true">
                <polyline points="4 17 10 11 4 5" />
                <line x1="12" y1="19" x2="20" y2="19" />
              </svg>
              <svg v-else-if="item.value === 'region'" class="catalog-tab-icon" viewBox="0 0 24 24" aria-hidden="true">
                <circle cx="12" cy="12" r="8" />
                <circle cx="12" cy="12" r="3" />
                <path d="M12 2v3M12 19v3M2 12h3M19 12h3" />
              </svg>
              <svg v-else class="catalog-tab-icon" viewBox="0 0 24 24" aria-hidden="true">
                <circle cx="8.5" cy="12" r="5.5" />
                <circle cx="15.5" cy="12" r="5.5" />
              </svg>
              <span>{{ item.label }}</span>
            </button>
          </div>

          <div class="catalog-pane-context">
            <button v-if="isAstro" type="button" class="button-secondary catalog-mini-btn catalog-task-btn" @click="openModal('tasks')">
              <span>{{ bi('任务中心', 'Tasks') }}</span>
              <span v-if="activeTaskCount" class="catalog-task-badge">{{ activeTaskCount }}</span>
            </button>
            <button type="button" class="button-secondary catalog-mini-btn" @click="openModal('resources')">{{ bi('资源下载', 'Resources') }}</button>
            <template v-if="mode === 'directory' && detail">
              <button type="button" class="catalog-back-overview-btn" @click="goOverview('')">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
                <span>{{ bi('返回全库', 'All Catalogs') }}</span>
              </button>
              <button
                type="button"
                class="catalog-key-chip"
                :title="bi('点击复制标识 ', 'Copy key ') + (detail.entry.asset_type === 'catalog' ? 'cat.' : '') + detail.entry.key"
                @click="copyQueryKey(detail.entry.key)"
              >
                <code>{{ detail.entry.asset_type === 'catalog' ? `cat.${detail.entry.key}` : detail.entry.key }}</code>
                <span>{{ copiedKey ? bi('已复制', 'Copied') : bi('复制', 'Copy') }}</span>
              </button>
            </template>
            <button
              v-else-if="mode !== 'directory' || selectedProjectId"
              type="button"
              class="catalog-back-overview-btn"
              @click="goOverview('')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
              <span>{{ isAstro ? bi('天文数据库', 'Astronomical Catalogs') : domainLabel + '数据库' }}</span>
            </button>
          </div>
        </header>

        <div ref="phoneCatalogScroll" class="catalog-scroll" :class="{ 'is-tool-workbench': mode !== 'directory' }">
          <template v-if="mode === 'directory'">
            <div class="catalog-main">
              <template v-if="detail">
                <section :key="`${detail.entry.id}:${detail.data.version}`" class="ui-card catalog-card catalog-hero-card" :aria-label="bi('数据详情', 'Catalog Detail')">
                  <nav class="catalog-breadcrumb" :aria-label="bi('数据路径', 'Breadcrumb')">
                    <button type="button" class="catalog-crumb-link" @click="goOverview('')">{{ isAstro ? bi('天文数据库', 'Astronomical Catalogs') : domainLabel + '数据库' }}</button>
                    <span aria-hidden="true">/</span>
                    <button type="button" class="catalog-crumb-link" @click="focusProject(detail.entry.group_id)">
                      {{ groupLabel(detail.entry.group_name) }}
                    </button>
                    <span aria-hidden="true">/</span>
                    <span class="catalog-crumb-current">{{ detail.entry.name }}</span>
                  </nav>

                  <div class="catalog-heading">
                    <div class="catalog-title-block">
                      <div class="catalog-title-row">
                        <h2>{{ detail.entry.name }}</h2>
                        <span class="ui-pill ui-pill-accent">{{ isAstro ? surveyFor(detail.entry).description : groupLabel(detail.entry.group_name) }}</span>
                      </div>
                      <p class="catalog-desc">{{ catalogDescription(detail.entry) }}</p>
                    </div>
                    <div class="catalog-actions">
                      <UiSelect
                        :model-value="detail.data.version"
                        :options="versionOptions"
                        variant="compact"
                        :aria-label="bi('星表版本', 'Catalog version')"
                        @update:model-value="version => openCatalog(catalogId, version)"
                      />
                    </div>
                  </div>

                  <div v-if="phoneMode && isAstro" class="catalog-phone-detail-quick">
                    <button type="button" class="catalog-phone-btn is-primary" @click="openSqlFor(detail.entry.id, detail.data.version)">{{ bi('查询这张星表', 'Query this catalog') }}</button>
                  </div>
                  <details v-if="phoneMode && detail.entry.can_manage" class="catalog-disclosure catalog-phone-arrange">
                    <summary>{{ bi('调整分类与顺序', 'Move or reorder') }}</summary>
                    <div class="catalog-phone-arrange-body">
                      <label class="catalog-phone-select">
                        <span>{{ bi('移动到分类', 'Move to group') }}</span>
                        <UiSelect v-model="phoneMoveGroup" :options="groupFilterOptions.filter(item => item.value)" :disabled="phoneSortBusy" />
                      </label>
                      <button type="button" class="catalog-phone-btn is-primary" :disabled="phoneSortBusy || !phoneMoveGroup || phoneMoveGroup === detail.entry.group_id" @click="reorderPhoneCatalog('group')">{{ bi('移动', 'Move') }}</button>
                      <button type="button" class="catalog-phone-btn" :disabled="phoneSortBusy || !phoneSortNeighbors.before" @click="reorderPhoneCatalog('up')">{{ bi('上移一位', 'Move up') }}</button>
                      <button type="button" class="catalog-phone-btn" :disabled="phoneSortBusy || !phoneSortNeighbors.after" @click="reorderPhoneCatalog('down')">{{ bi('下移一位', 'Move down') }}</button>
                    </div>
                  </details>
                  <div class="ui-kpi-grid catalog-kpi-grid">
                    <article class="ui-kpi-card">
                      <span class="ui-kpi-label">{{ bi('查询表名', 'SQL Table Key') }}</span>
                      <b class="ui-kpi-value catalog-kpi-mono">cat.{{ detail.entry.key }}</b>
                      <span class="ui-kpi-sub">{{ isAstro ? bi('只读 SQL / ADQL 标识', 'Read-only SQL / ADQL table') : bi('数据表标识', 'Table key') }}</span>
                    </article>
                    <article class="ui-kpi-card">
                      <span class="ui-kpi-label">{{ bi('数据规模', 'Table Size') }}</span>
                      <b class="ui-kpi-value">{{ detail.data.row_count.toLocaleString(intlLocale) }} {{ bi('行', 'rows') }}</b>
                      <span class="ui-kpi-sub">{{ bi(`${detail.data.columns?.length ?? 0} 列`, `${detail.data.columns?.length ?? 0} cols`) }} · {{ detail.data.format.toUpperCase() }}</span>
                    </article>
                    <article v-if="isAstro" class="ui-kpi-card">
                      <span class="ui-kpi-label">{{ bi('参考系与历元', 'Frame & Epoch') }}</span>
                      <b class="ui-kpi-value">{{ detail.data.coordinate_frame || bi('未知', 'Unknown') }}</b>
                      <span class="ui-kpi-sub">{{ bi('参考历元', 'Epoch') }} {{ detail.data.reference_epoch || bi('未知', 'Unknown') }}</span>
                    </article>
                    <article class="ui-kpi-card">
                      <span class="ui-kpi-label">{{ isAstro ? bi('源编号与坐标', 'Source ID & Coords') : bi('源编号', 'Source ID') }}</span>
                      <b class="ui-kpi-value catalog-kpi-mono">{{ detail.data.source_id_column }}</b>
                      <span v-if="isAstro" class="ui-kpi-sub">
                        {{ detail.data.coordinates ? `${detail.data.coordinates.longitude} / ${detail.data.coordinates.latitude} (deg)` : bi('未登记天区坐标', 'No sky coordinates') }}
                      </span>
                    </article>
                  </div>

                  <div class="ui-pill-list catalog-meta-pills">
                    <span class="ui-pill ui-pill-ads">{{ detail.data.institution }} · {{ detail.data.source_table }}</span>
                    <span v-if="detail.entry.band" class="ui-pill ui-pill-neutral">{{ bandLabel(detail.entry.band) }}</span>
                    <span v-if="detail.entry.facility" class="ui-pill ui-pill-neutral">{{ detail.entry.facility }}</span>
                    <span v-if="isAstro && detail.data.version === detail.entry.latest_version && detail.entry.icrs_ra !== null && detail.entry.icrs_ra !== undefined" class="ui-pill ui-pill-mono">
                      {{ bi('中心', 'Center') }} {{ detail.entry.icrs_ra.toFixed(2) }}°, {{ detail.entry.icrs_dec?.toFixed(2) }}°<template v-if="detail.entry.radius_deg"> · {{ bi('数据覆盖半径', 'Data Coverage Radius') }} {{ formatSkyRadius(detail.entry.radius_deg) }}</template>
                    </span>
                    <span v-if="sourceRequestRadius !== null" class="ui-pill ui-pill-mono">
                      {{ bi('取数半径', 'Source Query Radius') }} {{ sourceRequestRadius.toLocaleString(intlLocale, { minimumFractionDigits: 1, maximumFractionDigits: 6 }) }}′
                    </span>
                    <span class="ui-pill ui-pill-neutral">{{ bi('日期', 'Date') }} {{ detail.data.collected_on }}</span>
                    <span v-if="detail.entry.policy.allow_download" class="ui-pill ui-pill-success">{{ bi('允许导出下载', 'Download Allowed') }}</span>
                    <span v-if="detail.entry.policy.allow_copy" class="ui-pill ui-pill-gaia">{{ bi('允许送入项目对话', 'Copy to Chat Allowed') }}</span>
                    <span v-if="detail.entry.policy.allow_model_summary" class="ui-pill ui-pill-compute">{{ bi('允许 AI 读取摘要', 'AI Summary Allowed') }}</span>
                    <span v-for="tag in detail.entry.tags" :key="tag" class="ui-pill ui-pill-neutral"># {{ tag }}</span>
                  </div>

                  <details v-if="detail.data.warnings?.length" class="catalog-data-notes">
                    <summary>
                      <span class="catalog-data-notes-label">
                        <span class="catalog-data-notes-dot" aria-hidden="true"></span>
                        {{ bi('数据使用说明', 'Data usage notes') }}
                      </span>
                      <span class="catalog-data-notes-meta">
                        {{ bi(`${detail.data.warnings.length} 条说明`, detail.data.warnings.length === 1 ? '1 note' : `${detail.data.warnings.length} notes`) }}
                        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>
                      </span>
                    </summary>
                    <ul class="catalog-data-notes-list">
                      <li v-for="warning in detail.data.warnings" :key="warning">{{ warning }}</li>
                    </ul>
                  </details>

                  <div class="catalog-disclosures">
                    <details class="catalog-disclosure">
                      <summary>{{ bi('来源引用、取数条件与文件校验', 'Citation, Scope & Checksum') }}</summary>
                      <div class="catalog-disclosure-body">
                        <dl class="catalog-provenance">
                          <div><dt>{{ bi('引用', 'Citation') }}</dt><dd>{{ detail.data.citation }}</dd></div>
                          <div><dt>{{ bi('原始范围与取数条件', 'Original Scope & Query Conditions') }}</dt><dd>{{ detail.data.coverage }}</dd></div>
                          <div><dt>{{ bi('原始文件 SHA-256', 'Original SHA-256') }}</dt><dd><code>{{ detail.data.sha256 }}</code></dd></div>
                        </dl>
                        <a
                          v-if="detail.data.source_url"
                          class="catalog-inline-link"
                          :href="detail.data.source_url"
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          {{ bi('打开原始档案说明 ↗', 'Open Source Archive Docs ↗') }}
                        </a>
                      </div>
                    </details>

                    <details v-if="detail.data.columns?.length" class="catalog-disclosure">
                      <summary>{{ bi(`字段字典（${detail.data.columns.length} 列）`, `Column Dictionary (${detail.data.columns.length} cols)`) }}</summary>
                      <div class="catalog-disclosure-body">
                        <div class="catalog-table-wrap" tabindex="0" :aria-label="bi('字段字典', 'Column dictionary')">
                          <table class="catalog-data-table">
                            <thead>
                              <tr>
                                <th scope="col">{{ bi('字段', 'Column') }}</th>
                                <th scope="col">{{ bi('类型', 'Type') }}</th>
                                <th scope="col">{{ bi('单位', 'Unit') }}</th>
                                <th scope="col">{{ bi('说明', 'Description') }}</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr v-for="field in detail.data.columns" :key="field.name">
                                <th scope="row"><code>{{ field.name }}</code></th>
                                <td><span class="ui-pill ui-pill-mono">{{ field.dtype }}</span></td>
                                <td>{{ field.unit || '—' }}</td>
                                <td>{{ field.description || '—' }}</td>
                              </tr>
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </details>

                    <details v-if="detail.entry.can_manage" class="catalog-disclosure">
                      <summary>{{ bi('管理员维护 · 策略、元信息与版本管理', 'Admin Maintenance · Policy, Metadata & Versions') }}</summary>
                      <div class="catalog-disclosure-body">
                        <CatalogPolicyActions
                          :detail="detail"
                          :groups="groups"
                          @error="showError"
                          @notice="toast = $event"
                          @changed="updateDetailView"
                          @publish="openModal('import', detail.entry.group_id, detail)"
                          @archived="archive"
                        />
                      </div>
                    </details>
                  </div>
                </section>

                <CatalogQueryPane
                  :key="`${detail.entry.id}:${detail.data.version}`"
                  :detail="detail"
                  @error="showError"
                  @notice="toast = $event"
                />
              </template>
              <!-- Unified Global Catalog Discovery Portal -->
              <section v-else ref="discoveryPortal" class="ui-card catalog-card catalog-overview-card" :aria-label="bi(isAstro ? '天文星表目录' : domainLabel + '数据表目录', 'Catalog Directory')">
                <header class="catalog-dir-header">
                  <div class="catalog-dir-header-left">
                    <span class="catalog-section-icon is-accent" aria-hidden="true">
                      <svg viewBox="0 0 24 24">
                        <ellipse cx="12" cy="5.5" rx="7.5" ry="3" />
                        <path d="M4.5 5.5v6.5c0 1.66 3.36 3 7.5 3s7.5-1.34 7.5-3V5.5" />
                        <path d="M4.5 12v6.5c0 1.66 3.36 3 7.5 3s7.5-1.34 7.5-3V12" />
                      </svg>
                    </span>
                    <div class="catalog-dir-title-wrap">
                      <div class="catalog-dir-title-row">
                        <h2>{{ activeSelectedCollection ? activeSelectedCollection.name : (isAstro ? bi('天文数据库', 'Astronomical Catalogs') : domainLabel + '数据库') }}</h2>
                        <span class="ui-pill ui-pill-neutral">{{ bi(`${groups.filter(group => group.id !== uncategorizedId).length} 个分类`, `${groups.filter(group => group.id !== uncategorizedId).length} groups`) }}</span>
                        <span class="ui-pill ui-pill-accent">{{ bi(`${totalCatalogCount} 张${tableWord}`, `${totalCatalogCount} catalogs`) }}</span>
                      </div>
                      <p class="catalog-section-sub">
                        {{ isAstro ? bi('全库星表开放只读检索。支持输入天体名或天区坐标一键查找匹配星表，管理员统一负责星表入库与分类维护。', 'All archived catalogs support read-only querying. Search by object name or ICRS cone; administrators manage ingestion and collections.') : bi('全库数据表开放只读检索，支持逐列筛选、统计与绘图。', 'Browse and filter published tables, calculate statistics, and plot results.') }}
                      </p>
                    </div>
                  </div>
</header>

                <!-- Sky-Cone + Target-Name Aggregated Search -->
                <div class="catalog-phone-filterbar">
                  <label class="catalog-phone-select">
                    <span>{{ bi('分类', 'Group') }}</span>
                    <UiSelect :model-value="filterCategoryId" :options="groupFilterOptions" @update:model-value="focusProject" />
                  </label>
                  <button
                    type="button"
                    class="catalog-phone-btn"
                    :class="{ 'is-primary': hasAnyFilter }"
                    aria-controls="catalog-phone-filters"
                    :aria-expanded="phoneFiltersOpen"
                    @click="phoneFiltersOpen = !phoneFiltersOpen"
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M6 12h12m-9 5h6" /></svg>
                    {{ bi('筛选', 'Filters') }}
                  </button>
                </div>
                <div class="catalog-phone-result-meta">
                  <span>{{ bi(`本页 ${displayedAssets.length} 张${tableWord}`, `${displayedAssets.length} on this page`) }}</span>
                  <button v-if="hasAnyFilter" type="button" class="catalog-phone-reset" @click="clearAllFilters(); selectedProjectId = ''">{{ bi('清除筛选', 'Reset filters') }}</button>
                </div>
                <div id="catalog-phone-filters" class="catalog-filter-stack" :class="{ 'is-phone-open': phoneFiltersOpen }">
                  <div v-if="isAstro" class="catalog-sky-search-bar">
                    <form class="catalog-target-resolver" @submit.prevent="resolveTargetName">
                      <label class="catalog-sky-field catalog-sky-target">
                        <span>{{ bi('天体名称', 'Object Name') }}</span>
                        <input
                          v-model="targetQuery"
                          type="text"
                          :placeholder="bi('如 M45、M67、NGC 752', 'e.g. M45, M67, NGC 752')"
                          maxlength="128"
                        />
                      </label>
                      <button type="submit" class="button-secondary catalog-mini-btn" :disabled="resolvingTarget || !targetQuery.trim()">
                        {{ resolvingTarget ? bi('解析中…', 'Resolving…') : bi('解析并搜索', 'Resolve & Search') }}
                      </button>
                    </form>

                    <form v-if="isAstro" class="catalog-sky-coords" novalidate @submit.prevent="applySkyCone()">
                      <label class="catalog-sky-field">
                        <span>RA (°)</span>
                        <input v-model="skyRa" type="number" step="any" min="0" max="360" placeholder="0–360" />
                      </label>
                      <label class="catalog-sky-field">
                        <span>Dec (°)</span>
                        <input v-model="skyDec" type="number" step="any" min="-90" max="90" placeholder="-90–90" />
                      </label>
                      <label class="catalog-sky-field catalog-sky-radius">
                        <span>{{ bi('半径 (′)', 'Radius (′)') }}</span>
                        <input v-model="skyRadiusArcmin" type="number" step="any" min="0.01" max="10800" />
                      </label>
                      <button
type="submit" class="button-primary catalog-mini-btn" :disabled="!canApplySkyCone"
                        :data-tooltip="bi('按天区中心（RA/Dec）与半径做锥形检索，一次匹配多个星表中该范围内的天体。', 'Cone search: match objects across catalogs within a sky position and radius.')">
                        {{ bi('天区检索', 'Sky Search') }}
                      </button>
                      <button v-if="activeCone" type="button" class="button-secondary catalog-mini-btn" @click="clearSkyCone">
                        {{ bi('清除天区', 'Clear Cone') }}
                      </button>
                    </form>
                  </div>

                  <div v-if="resolvedTarget || activeCone" class="ui-pill-list">
                    <span v-if="resolvedTarget" class="ui-pill ui-pill-ads">
                      SIMBAD: {{ resolvedTarget.main_id }}
                      <template v-if="resolvedTarget.otype"> · {{ resolvedTarget.otype }}</template>
                      <template v-if="resolvedTarget.sp_type"> · {{ resolvedTarget.sp_type }}</template>
                    </span>
                    <span v-if="activeCone" class="ui-pill ui-pill-success">
                      {{ bi(`天区激活：(${activeCone.ra_deg.toFixed(4)}°, ${activeCone.dec_deg.toFixed(4)}°) · 半径 ${(activeCone.radius_deg * 60).toFixed(1)}′`, `Active Cone: (${activeCone.ra_deg.toFixed(4)}°, ${activeCone.dec_deg.toFixed(4)}°) · radius ${(activeCone.radius_deg * 60).toFixed(1)}′`) }}
                    </span>
                  </div>

                  <!-- Faceted Filters: Collection + Band + Tag/Facility Pickers -->
                  <div class="catalog-facet-bar">
                    <span class="ui-pill ui-pill-neutral">{{ bi(`当前匹配 ${displayedAssets.length} 张${tableWord}`, `${displayedAssets.length} matching ${isAstro ? 'catalogs' : 'tables'}`) }}</span>

                    <div class="catalog-facet-selects">
                      <UiSelect
                        v-model="filterCategoryId"
                        class="catalog-desktop-group-filter"
                        :options="groupFilterOptions"
                        variant="compact"
                        :aria-label="bi('按数据分类筛选', 'Filter by group')"
                      />
                      <UiSelect
                        v-if="isAstro"
                        v-model="filterBand"
                        :options="bandOptionItems"
                        variant="compact"
                        :aria-label="bi('按波段筛选', 'Filter by band')"
                      />
                      <CatalogFilterChoices v-model="filterTags" :values="facetTags" :label="bi('标签筛选', 'Tags')" hide-picked />
                      <CatalogFilterChoices v-if="isAstro" v-model="filterFacility" :values="facetFacilities" :label="bi('观测设施', 'Facilities')" hide-picked />
                      <button
                        v-if="hasAnyFilter"
                        type="button"
                        class="button-secondary catalog-mini-btn"
                        @click="clearAllFilters"
                      >
                        {{ bi('重置筛选', 'Reset Filters') }}
                      </button>
                    </div>
                  </div>

                  <div v-if="filterTags.length || (isAstro && filterFacility.length)" class="catalog-active-chips" role="list" :aria-label="bi('已选标签与设施筛选', 'Active tag and facility filters')">
                    <span class="catalog-active-chips-label">{{ bi('已选条件', 'Active') }}</span>
                    <button
                      v-for="tag in filterTags"
                      :key="`tag:${tag}`"
                      type="button"
                      class="ui-pill ui-pill-accent catalog-filter-chip"
                      :aria-label="bi(`移除标签 ${tag}`, `Remove tag ${tag}`)"
                      @click="filterTags = filterTags.filter(item => item !== tag)"
                    >
                      <span class="catalog-filter-chip-prefix">#</span>
                      <span>{{ tag }}</span>
                      <span class="catalog-filter-chip-x" aria-hidden="true">×</span>
                    </button>
                    <button
                      v-for="fac in (isAstro ? filterFacility : [])"
                      :key="`fac:${fac}`"
                      type="button"
                      class="ui-pill ui-pill-gaia catalog-filter-chip"
                      :aria-label="bi(`移除观测设施 ${fac}`, `Remove facility ${fac}`)"
                      @click="filterFacility = filterFacility.filter(item => item !== fac)"
                    >
                      <span class="catalog-filter-chip-prefix">{{ bi('设施', 'Facility') }}</span>
                      <span>{{ fac }}</span>
                      <span class="catalog-filter-chip-x" aria-hidden="true">×</span>
                    </button>
                  </div>

                  <div class="catalog-advanced-filters">
                    <div v-if="isAstro" class="catalog-advanced-inputs">
                      <label class="catalog-advanced-field">
                        <span>{{ bi('目标天体名', 'Target Name') }}</span>
                        <input v-model.trim="filterTargetName" :placeholder="bi('如 M45、M67', 'e.g. M45, M67')" />
                      </label>
                      <div class="catalog-advanced-field catalog-advanced-date-range">
                        <span>{{ bi('观测时间范围', 'Observation Date Range') }}</span>
                        <div class="catalog-date-pair">
                          <UiDatePicker
                            v-model="obsDateFrom"
                            :max="obsDateTo || undefined"
                            :range-start="obsDateFrom"
                            :range-end="obsDateTo"
                            :placeholder="bi('起始日期', 'Start date')"
                            :aria-label="bi('起始观测日期', 'Start observation date')"
                          />
                          <span class="catalog-date-sep" aria-hidden="true">—</span>
                          <UiDatePicker
                            v-model="obsDateTo"
                            :min="obsDateFrom || undefined"
                            :range-start="obsDateFrom"
                            :range-end="obsDateTo"
                            :placeholder="bi('结束日期', 'End date')"
                            :aria-label="bi('结束观测日期', 'End observation date')"
                          />
                        </div>
                      </div>
                    </div>
                    <div class="catalog-checks catalog-advanced-checks">
                      <label class="catalog-check-chip">
                        <input v-model="filterAllowDownload" type="checkbox" />
                        <span>{{ bi('仅可下载', 'Downloadable') }}</span>
                      </label>
                      <label class="catalog-check-chip">
                        <input v-model="filterAllowCopy" type="checkbox" />
                        <span>{{ bi('仅可复制到项目', 'Copyable to Project') }}</span>
                      </label>
                      <label class="catalog-check-chip">
                        <input v-model="filterAllowModelSummary" type="checkbox" />
                        <span>{{ bi('仅支持模型摘要', 'AI Summary') }}</span>
                      </label>
                      <label class="catalog-check-chip">
                        <input v-model="filterAllowModelRows" type="checkbox" />
                        <span>{{ bi('仅支持模型逐行读取', 'AI Row Access') }}</span>
                      </label>
                    </div>
                  </div>
</div>

                <p v-if="loadingDetail || (loading && !directory)" class="ui-empty-inline">{{ bi('正在检索' + domainLabel + '数据库…', 'Searching catalog archive…') }}</p>

                <div
                  v-else-if="displayedAssets.length"
                  :key="appliedDirectoryFilterKey"
                  ref="catalogGrid"
                  class="catalog-project-grid"
                  :data-filter-switch="isFilterSwitch || undefined"
                >
                  <article
                    v-for="(entry, index) in displayedAssets"
                    :key="entry.id"
                    class="catalog-project-card"
                    :class="entryDropClass(entry.id, 'grid')"
                    :style="{ '--catalog-card-index': index }"
                    :draggable="entry.can_manage && !phoneMode"
                    @dragstart="startCategoryDrag($event, entry)"
                    @dragend="stopCategoryDrag"
                    @dragover.stop="filterCategoryId && allowEntryDrop($event, entry, 'grid')"
                    @dragleave="leaveEntryDrop($event, entry.id, 'grid')"
                    @drop.stop="filterCategoryId && moveBesideCard($event, entry)"
                  >
                    <button
                      type="button"
                      class="catalog-project-card-body"
                      @click="openCatalog(entry.id)"
                    >
                      <div class="catalog-project-card-top">
                        <strong class="catalog-project-card-name">{{ entry.name }}</strong>
                        <span class="ui-pill ui-pill-neutral catalog-ver-pill">v{{ entry.latest_version }}</span>
                      </div>

                      <p class="catalog-asset-desc">{{ catalogDescription(entry) }}</p>

                      <div class="ui-pill-list catalog-asset-meta-pills">
                        <span class="ui-pill ui-pill-neutral">{{ isAstro ? surveyFor(entry).description : groupLabel(entry.group_name) }}</span>
                        <span v-if="entry.band" class="ui-pill ui-pill-neutral">{{ bandLabel(entry.band) }}</span>
                        <span v-if="entry.facility" class="ui-pill ui-pill-ads">{{ entry.facility }}</span>
                        <span v-if="entry.icrs_ra !== null && entry.icrs_ra !== undefined" class="ui-pill ui-pill-mono">
                          {{ entry.icrs_ra.toFixed(2) }}°, {{ entry.icrs_dec?.toFixed(2) }}°
                        </span>
                        <span v-if="entry.radius_deg" class="ui-pill ui-pill-mono">
                          {{ bi('数据覆盖半径', 'Data Coverage Radius') }} {{ formatSkyRadius(entry.radius_deg) }}
                        </span>
                      </div>
                    </button>

                    <footer class="catalog-project-card-foot">
                      <code class="catalog-project-key-pill">cat.{{ entry.key }}</code>
                    </footer>
                  </article>
                </div>

                <div
                  v-else
                  :key="`empty:${appliedDirectoryFilterKey}`"
                  class="catalog-overview-empty"
                  :data-filter-switch="isFilterSwitch || undefined"
                >
                  <p class="ui-empty-inline">
                    {{ hasAnyFilter
                      ? (isAstro ? bi('当前组合筛选条件下没有匹配的星表，可尝试放大天区半径或重置筛选。', 'No catalogs match the active filters. Try widening the cone radius or resetting filters.') : bi('当前筛选条件下没有匹配的数据表，可尝试重置筛选。', 'No tables match the active filters. Try resetting filters.'))
                      : `${bi(`${domainLabel}数据库尚无已发布${tableWord}。`, `No published ${isAstro ? 'catalogs' : 'tables'} in archive yet.`)}${isAdmin ? bi(`可从侧栏导入${tableWord}。`, `Import a ${isAstro ? 'catalog' : 'table'} from the sidebar.`) : ''}` }}
                  </p>
                </div>
                <nav v-if="directory && (page > 1 || directory.has_more)" class="catalog-phone-pagination" :aria-label="bi('目录分页', 'Catalog pages')">
                  <button type="button" class="catalog-phone-btn" :disabled="page <= 1 || loading" @click="setPhoneCatalogPage(page - 1)">{{ bi('上一页', 'Previous') }}</button>
                  <span>{{ bi(`第 ${page} 页`, `Page ${page}`) }}</span>
                  <button type="button" class="catalog-phone-btn" :disabled="!directory.has_more || loading" @click="setPhoneCatalogPage(page + 1)">{{ bi('下一页', 'Next') }}</button>
                </nav>
              </section>
            </div>
          </template>

          <CatalogSqlWorkbench
            v-else-if="mode === 'sql'"
            :entries="allCatalogEntries"
            :active-catalog-id="sqlCatalogId || (detail?.entry.asset_type === 'catalog' ? catalogId : '')"
            :active-version="sqlVersion"
            :preferred-project-id="selectedProjectId || toolProjectId || detail?.entry.group_id || ''"
            @error="showError"
            @notice="toast = $event"
            @select-catalog="handleSqlCatalogSelect"
            @open-detail="(id, version) => openCatalog(id, version)"
          />

          <CatalogComparison
            v-else
            ref="comparisonRef"
            workbench
            :mode="mode"
            :entries="allCatalogEntries"
            :preferred-project-id="toolProjectId || selectedProjectId || detail?.entry.group_id || ''"
            @error="showError"
            @notice="toast = $event"
            @selection-change="comparisonSelectedIds = $event"
          />
        </div>
      </main>
    </div>

    <Teleport to="body">
      <div
        v-if="projectMenuTarget"
        ref="projectMenuRef"
        class="conversation-menu catalog-project-menu"
        role="menu"
        :aria-label="bi(`分类操作：${projectMenuTarget.name}`, `Group actions: ${projectMenuTarget.name}`)"
        :style="projectMenuPosition"
        @keydown="handleProjectMenuKey"
        @focusout="handleProjectMenuBlur"
      >
        <template v-if="isAdmin">
          <button
            type="button"
            role="menuitem"
            @click="() => { const id = projectMenuTarget!.id; closeProjectMenu(false); void openModal('import', id) }"
          >
            <span aria-hidden="true">＋</span>{{ bi(`导入${tableWord}到该分类`, 'Import to Group') }}
          </button>
          <button
            type="button"
            role="menuitem"
            @click="openProjectAction('rename', projectMenuTarget)"
          >
            <span aria-hidden="true">✎</span>{{ bi('重命名分类', 'Rename Group') }}
          </button>
          <div v-if="projectMenuTarget.items.some(e => e.asset_type === 'catalog')" class="conversation-menu-divider" role="separator" />
        </template>
        <template v-if="projectMenuTarget.items.some(e => e.asset_type === 'catalog')">
          <button
            v-if="isAstro"
            type="button"
            role="menuitem"
            @click="() => { const first = projectMenuTarget!.items.find(e => e.asset_type === 'catalog')!; closeProjectMenu(false); openSqlFor(first.id) }"
          >
            <span aria-hidden="true">▸</span>{{ bi('SQL 查询分类星表', 'SQL Query Group Catalogs') }}
          </button>
          <button
            v-if="isAstro"
            type="button"
            role="menuitem"
            @click="() => { const id = projectMenuTarget!.id; closeProjectMenu(false); void openToolForProject('region', id) }"
          >
            <span aria-hidden="true">⊕</span>{{ bi('跨库天区查询', 'Cross-Catalog Sky Query') }}
          </button>
          <button
            v-if="isAstro && (projectMenuTarget.items.filter(e => e.asset_type === 'catalog').length >= 2)"
            type="button"
            role="menuitem"
            @click="() => { const id = projectMenuTarget!.id; closeProjectMenu(false); void openToolForProject('match', id) }"
          >
            <span aria-hidden="true">∞</span>{{ bi('星表交叉匹配', 'Cross-Match Catalogs') }}
          </button>
        </template>
        <template v-if="isAdmin">
          <div class="conversation-menu-divider" role="separator" />
          <button
            type="button"
            role="menuitem"
            class="danger"
            @click="openProjectAction('delete', projectMenuTarget)"
          >
            <span aria-hidden="true">×</span>{{ bi('删除分类', 'Delete Group') }}
          </button>
        </template>
      </div>

      <dialog ref="projectActionDialog" class="catalog-modal-dialog" :aria-label="projectActionKind === 'rename' ? bi('重命名数据分类', 'Rename group') : bi('删除数据分类', 'Delete group')" @cancel.prevent="closeProjectAction">
        <header class="catalog-modal-header">
          <h2>{{ projectActionKind === 'rename' ? bi('重命名数据分类', 'Rename Group') : bi('删除数据分类', 'Delete Group') }}</h2>
          <button type="button" class="catalog-modal-close" :aria-label="bi('关闭弹窗', 'Close modal')" :disabled="projectActionBusy" @click="closeProjectAction">×</button>
        </header>
        <form class="catalog-modal-body catalog-dialog-inner" @submit.prevent="submitProjectAction">
          <template v-if="projectActionKind === 'rename'">
            <label>
              {{ bi('新分类名称', 'New Group Name') }}
              <input v-model.trim="renameDraft" maxlength="128" required autofocus :disabled="projectActionBusy" />
            </label>
            <small>{{ bi('重命名后该分类下的星表查询表名（cat.*）保持不变。', 'Table SQL keys (cat.*) under this group remain unchanged.') }}</small>
          </template>
          <template v-else-if="projectActionTarget">
            <p>{{ bi('确认删除数据分类', 'Delete catalog group') }} <strong>{{ projectActionTarget.name }}</strong>?</p>
            <small>{{ bi('仅允许删除未包含星表或归档版本记录的空分类。', 'Only empty groups without catalogs or archived versions can be deleted.') }}</small>
          </template>
          <div class="catalog-actions catalog-dialog-actions">
            <button type="button" :disabled="projectActionBusy" @click="closeProjectAction">{{ bi('取消', 'Cancel') }}</button>
            <button
              type="submit"
              :class="projectActionKind === 'delete' ? 'button-danger' : 'button-primary'"
              :disabled="projectActionBusy || (projectActionKind === 'rename' && !renameDraft.trim())"
            >
              {{ projectActionBusy ? bi('处理中…', 'Working…') : projectActionKind === 'rename' ? bi('保存名称', 'Save Name') : bi('确认删除', 'Confirm Delete') }}
            </button>
          </div>
        </form>
      </dialog>

      <dialog ref="modalDialog" class="catalog-modal-dialog" :class="{ 'is-wide': modalKind !== 'project' }" :aria-label="modalTitle" @cancel.prevent="closeModal">
        <header class="catalog-modal-header">
          <h2>{{ modalTitle }}</h2>
          <button type="button" class="catalog-modal-close" :aria-label="bi('关闭弹窗', 'Close modal')" @click="closeModal">×</button>
        </header>
        <div class="catalog-modal-body">
          <div v-if="isAstro && modalKind === 'import' && !modalExisting" class="catalog-actions">
            <button type="button" class="button-secondary" @click="modalKind = 'online'">{{ bi('从外部数据库导入', 'Import from External Archive') }}</button>
          </div>
          <CatalogOnlineImport
v-if="modalKind === 'online'" :groups="groups" @error="showError"
            @submitted="modalKind = 'tasks'; toast = bi('已提交导入任务。', 'Import task submitted.')" />
          <CatalogTaskCenter
v-else-if="modalKind === 'tasks'" @error="showError"
            @notice="toast = $event"
            @count-change="activeTaskCount = $event"
            @imported="() => { invalidateIndex(); void readDirectory(); void readCatalogIndex() }" />
          <CatalogResources v-else-if="modalKind === 'resources'" :can-manage="isAdmin" @error="showError" />
          <CatalogManagement
            v-else-if="modalKind === 'import' || modalKind === 'project'"
            :key="`${modalKind}:${modalGroupId}:${modalExisting?.entry.id || ''}:${modalNonce}`"
            embedded-dialog
            :lock-group="modalLockGroup"
            :only-section="modalKind"
            :groups="groups"
            :initial-group-id="modalGroupId"
            :existing="modalExisting"
            @error="showError"
            @notice="toast = $event"
            @changed="() => { invalidateIndex(); void readDirectory(); void readCatalogIndex() }"
            @project-created="handleCollectionCreated"
            @published="published"
          />
        </div>
      </dialog>
    </Teleport>

    <StatusNotice v-if="error" :title="bi(domainLabel + '数据库操作未完成', 'Catalog Operation Failed')" :message="error" @dismiss="error = ''" />
    <SuccessToast v-model:message="toast" />
  </div>
</template>
