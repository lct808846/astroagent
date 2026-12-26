<script setup lang="ts">
import { surveyFor, surveyGroups } from '../catalogSurvey'
import { preferences } from '../stores/workspacePreferences'
import CatalogSearchPanel from './CatalogSearchPanel.vue'
import CatalogMultiMatch from './CatalogMultiMatch.vue'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { CATALOG_EXPORT_OPTIONS, catalogsApi } from '../api/catalogs'
import type {
  CatalogDetail,
  CatalogEntry,
  CatalogFormat,
  CatalogMatchRequest,
  CatalogMatchResult,
  CatalogRegionItem,
  CatalogRegionSearch,
  CatalogPosition,
  CatalogSearch,
} from '../api/catalogs'
import { useI18n } from '../stores/locale'
import CatalogConversationTarget, { type ConversationDeliveryTarget, type CopiedConversationTarget } from './CatalogConversationTarget.vue'
import CatalogPicker from './CatalogPicker.vue'
import CatalogPreview from './CatalogPreview.vue'
import UiSelect from './UiSelect.vue'

const { bi, intlLocale } = useI18n()

interface ProjectBucket {
  description?: string
  id: string
  name: string
  items: CatalogEntry[]
}

interface CenterPreset {
  label: string
  ra: string
  dec: string
}

const props = withDefaults(
  defineProps<{
    entries: CatalogEntry[]
    mode: 'region' | 'match'
    initialRegion?: CatalogRegionSearch | null
    initialMatch?: CatalogMatchRequest | null
    preferredProjectId?: string
    preferredConversationId?: string
    workbench?: boolean
  }>(),
  {
    initialRegion: null,
    initialMatch: null,
    preferredProjectId: '',
    preferredConversationId: '',
    workbench: false,
  },
)

const emit = defineEmits<{
  error: [unknown]
  notice: [string]
  selectionChange: [ids: string[]]
  copied: [{ projectId: string; conversationId: string; datasetId: string }]
}>()

const busy = ref(false)
const selectedEntries = ref<CatalogEntry[]>([])
const sky = reactive({ ra: '', dec: '', radius: String(preferences.cone) })
const regionEntries = reactive<Record<string, CatalogEntry>>({})
const regional = ref<CatalogRegionItem[]>([])
const regionRequest = ref<CatalogRegionSearch | null>(null)
const currentRegion = ref('')
const regionFormat = ref<CatalogFormat>(preferences.catalogExport)
const regionColumns = reactive<Record<string, string[]>>({})
const statusFor = (id: string) => regional.value.find(item => item.reference.catalog_id === id)?.status ?? 'idle'
const statusLabels = computed(() => ({
  idle: bi('未预览', 'Not previewed'),
  success: bi('查询完成', 'Done'),
  unavailable: bi('星表版本不可用', 'Catalog version unavailable'),
  invalid_coordinates: bi('星表未登记坐标', 'Coordinates not registered'),
  timeout: bi('查询超时', 'Query timed out'),
}))
const match = reactive({ radius: Number(preferences.match), useCone: false })
const radiusPresets = [1, 2, 5, 10] as const
const coneRadiusPresets = ['3', '10', '30'] as const

function newSide() {
  return { id: '', detail: null as CatalogDetail | null, version: 0, longitude: '', latitude: '' }
}

const left = reactive(newSide())
const right = reactive(newSide())
const result = ref<CatalogMatchResult | null>(null)
const activeMatch = ref<CatalogMatchRequest | null>(null)
const matchPolicies = ref<{ download: boolean; copy: boolean } | null>(null)
const format = ref<CatalogFormat>(preferences.catalogExport)
const formatOptions = CATALOG_EXPORT_OPTIONS
const copiedTarget = ref<CopiedConversationTarget | null>(null)

const allEntries = computed(() => [
  ...new Map([...props.entries, ...selectedEntries.value].map(entry => [entry.id, entry])).values(),
])

const projectBuckets = computed<ProjectBucket[]>(() => {
  return surveyGroups(allEntries.value).sort((a, b) => a.name.localeCompare(b.name, intlLocale.value))
})

const pairableProjects = computed(() => projectBuckets.value.filter(bucket => bucket.items.length >= 2))
const regionProjectOptions = computed(() =>
  projectBuckets.value.map(bucket => ({
    value: bucket.id,
    label: bi(
      `${bucket.name}（${bucket.items.length} 张星表）`,
      `${bucket.name} (${bucket.items.length} catalogs)`,
    ),
  })),
)
const pairProjectOptions = computed(() =>
  pairableProjects.value.map(bucket => ({
    value: bucket.id,
    label: bi(
      `${bucket.name}（${bucket.items.length} 张星表）`,
      `${bucket.name} (${bucket.items.length} catalogs)`,
    ),
  })),
)
const activeRegionProjectId = computed(() => {
  const matched = projectBuckets.value.find(bucket => isProjectRegionActive(bucket))
  return matched?.id || ''
})
const selectedRegionList = computed(() => Object.values(regionEntries))
const selectedRegionIds = computed(() => Object.keys(regionEntries))
const selectedRegionCount = computed(() => selectedRegionIds.value.length)
const matchRateText = computed(() => {
  if (!result.value) return ''
  const total = result.value.matched + result.value.unmatched
  if (!total) return ''
  return `${((result.value.matched / total) * 100).toFixed(1)}%`
})

const activePairedProjectId = computed(() => {
  if (!left.id || !right.id) return ''
  const leftEntry = allEntries.value.find(entry => entry.id === left.id)
  const rightEntry = allEntries.value.find(entry => entry.id === right.id)
  if (leftEntry && rightEntry && surveyFor(leftEntry).id === surveyFor(rightEntry).id) {
    return surveyFor(leftEntry).id
  }
  return ''
})

function extractCoords(text?: string | null): { ra: string; dec: string } | null {
  if (!text) return null
  const found = text.match(/\(\s*(-?\d+(?:\.\d+)?)\s*°?\s*[,，]\s*(-?\d+(?:\.\d+)?)\s*°?\s*\)/)
  if (!found) return null
  return { ra: found[1], dec: found[2] }
}

const detectedCenters = computed<CenterPreset[]>(() => {
  const candidates: { label: string; text: string }[] = []
  if (props.mode === 'region') {
    for (const entry of selectedRegionList.value) {
      candidates.push({ label: entry.group_name, text: entry.description || '' })
    }
  } else {
    if (left.detail) {
      candidates.push({
        label: left.detail.entry.group_name,
        text: `${left.detail.data.coverage || ''} ${left.detail.entry.description || ''}`,
      })
    }
    if (right.detail) {
      candidates.push({
        label: right.detail.entry.group_name,
        text: `${right.detail.data.coverage || ''} ${right.detail.entry.description || ''}`,
      })
    }
  }
  const seen = new Set<string>()
  const presets: CenterPreset[] = []
  for (const item of candidates) {
    const coords = extractCoords(item.text)
    if (!coords) continue
    const signature = `${coords.ra},${coords.dec}`
    if (seen.has(signature)) continue
    seen.add(signature)
    presets.push({ label: item.label, ra: coords.ra, dec: coords.dec })
  }
  return presets
})

watch(
  () => [props.mode, selectedRegionIds.value, left.id, right.id] as const,
  ([mode, regionIds, leftId, rightId]) => {
    if (mode === 'region') {
      emit('selectionChange', [...regionIds])
    } else {
      emit('selectionChange', [leftId, rightId].filter(Boolean))
    }
  },
  { immediate: true },
)

function cone() {
  if ([sky.ra, sky.dec, sky.radius].some(value => value === '')) throw new Error(bi('请填写完整的天区中心与半径。', 'Enter full sky center and radius.'))
  return { ra_deg: Number(sky.ra), dec_deg: Number(sky.dec), radius_deg: Number(sky.radius) / 60 }
}

async function perform(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try { await action() } catch (failure) { emit('error', failure) }
  finally { busy.value = false }
}

function applyCenterPreset(preset: CenterPreset) {
  regionFrame.value = 'icrs'
  sky.ra = preset.ra
  sky.dec = preset.dec
}

function fillCenterIfEmpty(entries: CatalogEntry[], force = false) {
  if (props.mode === 'region' && regionFrame.value !== 'icrs') return
  if (!force && sky.ra && sky.dec) return
  for (const entry of entries) {
    const coords = extractCoords(entry.description)
    if (coords) {
      sky.ra = coords.ra
      sky.dec = coords.dec
      return
    }
  }
}

function selectRegion(id: string) {
  const entry = allEntries.value.find(item => item.id === id)
  if (!entry) return
  if (regionEntries[id]) return
  if (Object.keys(regionEntries).length >= 10) {
    emit('notice', bi('单次跨库天区查询最多选择 10 张星表。', 'Cross-catalog sky search supports up to 10 catalogs at once.'))
    return
  }
  regionEntries[id] = entry
  fillCenterIfEmpty([entry], false)
}

function clearRegionEntries() {
  for (const key of Object.keys(regionEntries)) {
    delete regionEntries[key]
  }
  regional.value = []
}

function isProjectRegionActive(bucket: ProjectBucket): boolean {
  const target = bucket.items.slice(0, 10)
  if (!target.length || selectedRegionCount.value !== target.length) return false
  return target.every(item => Boolean(regionEntries[item.id]))
}

function selectProjectForRegion(bucket: ProjectBucket) {
  for (const key of Object.keys(regionEntries)) {
    delete regionEntries[key]
  }
  const picked = bucket.items.slice(0, 10)
  for (const entry of picked) {
    regionEntries[entry.id] = entry
  }
  regional.value = []
  fillCenterIfEmpty(picked, true)
}

function selectProjectByIdForRegion(projectId: string) {
  const bucket = projectBuckets.value.find(item => item.id === projectId)
  if (bucket) selectProjectForRegion(bucket)
}

function pairProjectById(projectId: string) {
  const bucket = pairableProjects.value.find(item => item.id === projectId)
  if (bucket) void pairProject(bucket)
}

function regionColumnNames(entry: CatalogRegionItem): string[] {
  return (entry.result?.columns ?? []).map(column => column.name)
}

function toggleRegionColumn(catalogId: string, column: string) {
  const picked = regionColumns[catalogId] ?? []
  regionColumns[catalogId] = picked.includes(column)
    ? picked.filter(name => name !== column)
    : [...picked, column]
}

function regionExportable() {
  return (regionRequest.value?.catalogs ?? []).filter(ref =>
    !regional.value.some(item => item.reference.catalog_id === ref.catalog_id && item.status !== 'success'))
}

const matchView = ref<'pair' | 'multi'>('pair')
const regionFilterEntries = computed(() => Object.values(regionEntries))

type RegionFrame = CatalogPosition['frame']
const regionFrame = ref<RegionFrame>(props.mode === 'region' ? preferences.frame : 'icrs')
const regionSearches = ref<Record<string, CatalogSearch>>({})
const regionFrameOptions: Array<{ value: RegionFrame; label: string; hint: string }> = [
  { value: 'icrs', label: '赤道 ICRS', hint: '赤经 / 赤纬' },
  { value: 'fk5', label: '赤道 FK5 (J2000)', hint: '赤经 / 赤纬' },
  { value: 'fk4', label: '赤道 FK4 (B1950)', hint: '赤经 / 赤纬（B1950）' },
  { value: 'galactic', label: '银道坐标', hint: '银经 l / 银纬 b' },
  { value: 'ecliptic', label: '黄道坐标 (J2000)', hint: '黄经 λ / 黄纬 β' },
  { value: 'supergalactic', label: '超银道坐标', hint: '超银经 SGL / 超银纬 SGB' },
]
const regionFrameHint = computed(() => regionFrameOptions.find(f => f.value === regionFrame.value)?.hint ?? '')
const expandedRegionFilters = ref<Record<string, boolean>>({})
function isRegionFilterExpanded(id: string): boolean {
  return Boolean(expandedRegionFilters.value[id])
}
function toggleRegionFilter(id: string) {
  expandedRegionFilters.value = {
    ...expandedRegionFilters.value,
    [id]: !expandedRegionFilters.value[id],
  }
}
function regionSearchSummary(id: string): string {
  const s = regionSearches.value[id]
  if (!s) return ''
  const parts: string[] = []
  const cCount = Object.keys(s.constraints ?? {}).length
  if (cCount) parts.push(`${cCount} 条筛选`)
  const compCount = (s.computed ?? []).length
  if (compCount) parts.push(`${compCount} 个计算列`)
  return parts.join(' · ') || '已设条件'
}
function setRegionSearch(id: string, value: CatalogSearch | null) {
  if (value) regionSearches.value[id] = value
  else delete regionSearches.value[id]
}
function regionSearchesPayload(): Record<string, CatalogSearch> {
  return Object.fromEntries(Object.entries(regionSearches.value).filter(([id]) => id in regionEntries))
}
function regionPositionPayload(): CatalogPosition | null {
  if (regionFrame.value === 'icrs') return null
  const c = cone()
  return { frame: regionFrame.value, lon: c.ra_deg, lat: c.dec_deg, shape: 'cone', radius_arcmin: c.radius_deg * 60 }
}

function deliverRegion() {
  return perform(async () => {
    const request = regionRequest.value
    if (!request) return
    await catalogsApi.regionExport({
      ...request,
      catalogs: regionExportable().map(ref => {
        const picked = regionColumns[ref.catalog_id] ?? []
        return { ...ref, columns: picked.length ? picked : null }
      }),
      format: regionFormat.value,
    })
  })
}

async function previewRegionCatalog(id: string) {
  const request = regionRequest.value
  const ref = request?.catalogs.find(item => item.catalog_id === id)
  if (!request || !ref) return
  currentRegion.value = id
  if (regional.value.some(item => item.reference.catalog_id === id)) return
  const entries = await catalogsApi.region({ ...request, catalogs: [ref] })
  if (regionRequest.value === request) regional.value.push(...entries)
}

function runRegion(initial?: CatalogRegionSearch) {
  return perform(async () => {
    regional.value = []
    const request = initial || {
      cone: cone(),
      searches: regionSearchesPayload(),
      conditions: props.initialRegion?.conditions,
      position: regionPositionPayload(),
      catalogs: Object.values(regionEntries).map(entry => ({
        catalog_id: entry.id, version: entry.latest_version,
      })),
    }
    regionRequest.value = JSON.parse(JSON.stringify(request))
    if (request.catalogs.length) await previewRegionCatalog(request.catalogs[0].catalog_id)
  })
}

watch([sky, regionFrame, regionSearches, selectedRegionIds], () => {
  regional.value = []
  regionRequest.value = null
}, { deep: true, flush: 'sync' })

function coordOptions(side: ReturnType<typeof newSide>) {
  return (side.detail?.data.columns ?? [])
    .filter(column => column.unit === 'deg' && ['number', 'integer'].includes(column.kind))
    .map(column => ({ value: column.name, label: column.name }))
}

async function fetchSide(side: ReturnType<typeof newSide>, id: string, version?: number) {
  side.id = id
  side.detail = null
  side.version = 0
  side.longitude = ''
  side.latitude = ''
  const detail = await catalogsApi.detail(id, version)
  side.detail = detail
  selectedEntries.value = [...selectedEntries.value.filter(entry => entry.id !== id), detail.entry]
  side.version = detail.data.version
  side.longitude = detail.data.coordinates?.longitude || ''
  side.latitude = detail.data.coordinates?.latitude || ''
}

function loadSide(side: ReturnType<typeof newSide>, id: string, version?: number) {
  if (!id) return
  result.value = null
  activeMatch.value = null
  return perform(async () => {
    await fetchSide(side, id, version)
  })
}

function pairProject(bucket: ProjectBucket) {
  if (bucket.items.length < 2) return
  result.value = null
  activeMatch.value = null
  const [first, second] = bucket.items
  return perform(async () => {
    await Promise.all([fetchSide(left, first.id), fetchSide(right, second.id)])
    fillCenterIfEmpty([first, second], false)
  })
}

function swapSides() {
  if (busy.value || (!left.id && !right.id)) return
  const snapshot = {
    id: left.id,
    detail: left.detail,
    version: left.version,
    longitude: left.longitude,
    latitude: left.latitude,
  }
  left.id = right.id
  left.detail = right.detail
  left.version = right.version
  left.longitude = right.longitude
  left.latitude = right.latitude
  right.id = snapshot.id
  right.detail = snapshot.detail
  right.version = snapshot.version
  right.longitude = snapshot.longitude
  right.latitude = snapshot.latitude
  result.value = null
  activeMatch.value = null
}

const initialSampleLimits = computed(() => {
  const request = props.initialMatch
  if (!request || request.left.catalog_id !== left.id || request.right.catalog_id !== right.id
      || request.left.version !== left.version || request.right.version !== right.version) return null
  const a = request.left.selection?.row_limit
  const b = request.right.selection?.row_limit
  return a && b ? { left: a, right: b } : null
})

function buildMatch(): CatalogMatchRequest {
  const include = (side: ReturnType<typeof newSide>, rowLimit?: number) => ({
    catalog_id: side.id,
    version: side.version,
    longitude: side.longitude,
    latitude: side.latitude,
    selection: match.useCone || rowLimit
      ? { ...(match.useCone ? { cone: cone() } : {}), descending: false, offset: 0, page_size: 50, row_limit: rowLimit || 20000 }
      : undefined,
  })
  return {
    left: include(left, initialSampleLimits.value?.left),
    right: include(right, initialSampleLimits.value?.right),
    radius_arcsec: match.radius, offset: 0,
  }
}

const matchState = computed(() => JSON.stringify([props.mode, left.id, left.version, left.longitude,
  left.latitude, right.id, right.version, right.longitude, right.latitude, match, sky]))
watch(matchState, () => {
  result.value = null
  activeMatch.value = null
})

function runMatch(initial?: CatalogMatchRequest) {
  return perform(async () => {
    const payload = { ...(initial || buildMatch()), offset: 0 }
    result.value = null
    const state = matchState.value
    const response = await catalogsApi.match(payload)
    if (state !== matchState.value) return
    result.value = response
    activeMatch.value = payload
    const policies = [left.detail?.entry.policy, right.detail?.entry.policy]
    matchPolicies.value = {
      download: policies.every(policy => policy?.allow_download),
      copy: policies.every(policy => policy?.allow_copy),
    }
    copiedTarget.value = null
  })
}

function deliver(action: 'download' | 'copy', target?: ConversationDeliveryTarget) {
  return perform(async () => {
    if (!activeMatch.value) return
    if (action === 'download') {
      await catalogsApi.downloadMatch(activeMatch.value, format.value)
    } else if (target) {
      const dataset = await catalogsApi.copyMatch(activeMatch.value, target.projectId, target.conversationId)
      copiedTarget.value = {
        projectId: target.projectId,
        conversationId: target.conversationId,
        datasetId: dataset.id,
      }
      emit('copied', copiedTarget.value)
      emit('notice', bi(`匹配结果已送入对话「${target.conversationTitle}」。`, `Match results sent to "${target.conversationTitle}".`))
    }
  })
}

function submitBulkMatch() {
  return perform(async () => {
    const match = buildMatch()
    for (const side of [match.left, match.right]) {
      side.selection = { descending: false, offset: 0, page_size: 50, ...side.selection, row_limit: 250000 }
    }
    await catalogsApi.submitTask({ kind: 'match', match, format: format.value })
    emit('notice', bi('已提交匹配任务，可在任务中心查看进度和下载结果。', 'Match task submitted; track progress and download results in Task Center.'))
  })
}

function applyProject(projectId: string) {
  const items = allEntries.value.filter(item => item.group_id === projectId)
  const bucket = projectBuckets.value.find(item => item.id === projectId)
    || { id: projectId, name: items[0]?.group_name || '', items }
  if (!bucket || !bucket.items.length) return
  if (props.mode === 'region') {
    selectProjectForRegion(bucket)
  } else if (bucket.items.length >= 2) {
    void pairProject(bucket)
  } else {
    void loadSide(left, bucket.items[0].id)
  }
}

function toggleFromSidebar(entry: CatalogEntry) {
  if (props.mode === 'region') {
    if (regionEntries[entry.id]) {
      delete regionEntries[entry.id]
    } else {
      selectRegion(entry.id)
    }
    return
  }
  if (!left.id || left.id === entry.id) {
    void loadSide(left, entry.id)
  } else {
    void loadSide(right, entry.id)
  }
}

defineExpose({ applyProject, toggleFromSidebar })

watch(
  () => props.mode,
  mode => {
    const nextFrame = mode === 'region' ? preferences.frame : 'icrs'
    if (regionFrame.value !== nextFrame) Object.assign(sky, { ra: '', dec: '' })
    regionFrame.value = nextFrame
    regional.value = []
    regionRequest.value = null
    result.value = null
    activeMatch.value = null
    copiedTarget.value = null
  },
)

watch(
  () => [props.preferredProjectId, props.mode, projectBuckets.value.length] as const,
  ([projectId, currentMode]) => {
    if (!projectId) return
    if (currentMode === 'region' && !selectedRegionCount.value) {
      applyProject(projectId)
    } else if (currentMode === 'match' && !left.id && !right.id) {
      applyProject(projectId)
    }
  },
  { immediate: true },
)

onMounted(async () => {
  const region = props.initialRegion
  if (props.mode === 'region' && region) {
    regionSearches.value = { ...region.searches }
    regionFrame.value = region.position?.frame ?? 'icrs'
    Object.assign(sky, {
      ra: String(region.position?.lon ?? region.cone.ra_deg),
      dec: String(region.position?.lat ?? region.cone.dec_deg),
      radius: String(region.position?.radius_arcmin ?? region.cone.radius_deg * 60),
    })
    await perform(async () => {
      const details = await Promise.all(region.catalogs.map(item => catalogsApi.detail(item.catalog_id, item.version)))
      for (const detail of details) {
        regionEntries[detail.entry.id] = { ...detail.entry, latest_version: detail.data.version }
      }
    })
    if (Object.keys(regionEntries).length) void runRegion(region)
    return
  }
  const initial = props.initialMatch
  if (props.mode === 'match' && initial) {
    await perform(async () => {
      await Promise.all([
        fetchSide(left, initial.left.catalog_id, initial.left.version),
        fetchSide(right, initial.right.catalog_id, initial.right.version),
      ])
    })
    if (!left.detail || !right.detail) return
    left.longitude = initial.left.longitude || left.longitude
    left.latitude = initial.left.latitude || left.latitude
    right.longitude = initial.right.longitude || right.longitude
    right.latitude = initial.right.latitude || right.latitude
    match.radius = initial.radius_arcsec ?? 2
    const coneValue = initial.left.selection?.cone
    if (coneValue && JSON.stringify(coneValue) === JSON.stringify(initial.right.selection?.cone)) {
      match.useCone = true
      Object.assign(sky, {
        ra: String(coneValue.ra_deg),
        dec: String(coneValue.dec_deg),
        radius: String(coneValue.radius_deg * 60),
      })
    }
    void runMatch(initial)
  }
})
</script>

<template>
  <section
    :class="workbench ? 'catalog-workbench cmp-wb' : 'ui-card catalog-card cmp-embedded'"
    :aria-label="mode === 'region' ? bi('跨库天区查询', 'Cross-Catalog Sky Query') : bi('星表交叉匹配', 'Catalog Cross-Match')"
    :aria-busy="busy"
  >
    <div v-if="!allEntries.length" class="catalog-wb-empty-canvas">
      <p class="ui-empty-inline">
        {{ bi('当前天文数据库尚无已发布的星表，请联系管理员导入星表。', 'No published catalogs in archive yet. Ask an administrator to import one.') }}
      </p>
    </div>

    <!-- Mode 1: Multi-Catalog Region Search -->
    <div v-else-if="mode === 'region'" class="cmp-region-layout">
      <form class="cmp-region-config" @submit.prevent="runRegion()">
        <div class="cmp-config-section">
          <div class="cmp-config-head">
            <h3>{{ bi('选择查询星表', 'Select Catalogs') }}</h3>
            <div class="cmp-config-head-right">
              <span class="ui-pill ui-pill-neutral">{{ selectedRegionCount }} / 10</span>
              <button
                v-if="selectedRegionCount"
                type="button"
                class="cmp-text-btn"
                :disabled="busy"
                @click="clearRegionEntries"
              >
                {{ bi('清空', 'Clear') }}
              </button>
            </div>
          </div>

          <label v-if="regionProjectOptions.length" class="cmp-project-select-row">
            <span class="cmp-helper-label">{{ bi('按分类一键带入', 'Quick-fill by group') }}</span>
            <UiSelect
              :model-value="activeRegionProjectId"
              :options="regionProjectOptions"
              variant="compact"
              full-width
              :disabled="busy"
              :aria-label="bi('按分类一键带入星表', 'Quick-fill catalogs by group')"
              :placeholder="bi('选择数据分类并带入其星表…', 'Select group to load its catalogs…')"
              @update:model-value="selectProjectByIdForRegion"
            />
          </label>
          <small v-if="activeRegionProjectId" class="cmp-pair-hint">
            {{ projectBuckets.find(item => item.id === activeRegionProjectId)?.description }}
          </small>

          <CatalogPicker
            :model-value="''"
            :entries="allEntries"
            :prefer-project-id="preferredProjectId"
            :selected-ids="selectedRegionIds"
            :disabled-ids="selectedRegionIds"
            :disabled="busy || selectedRegionCount >= 10"
            keep-open-on-select
            :aria-label="bi('添加查询星表', 'Add catalog to search')"
            :placeholder="selectedRegionCount >= 10 ? bi('已达到单次 10 张星表上限', 'Max 10 catalogs per query reached') : bi('从全部分类中添加单张星表…', 'Add a catalog from any group…')"
            @update:model-value="selectRegion"
          />

          <ul v-if="selectedRegionCount" class="cmp-selected-list">
            <li v-for="entry in selectedRegionList" :key="entry.id" class="cmp-selected-item">
              <div class="cmp-selected-info">
                <div class="cmp-selected-top">
                  <strong>{{ entry.name }}</strong>
                  <span class="ui-pill ui-pill-neutral catalog-ver-pill">v{{ entry.latest_version }}</span>
                </div>
                <div class="cmp-selected-sub">
                  <span class="cmp-selected-project">{{ entry.group_name }}</span>
                  <code>cat.{{ entry.key }}</code>
                </div>
              </div>
              <button
                type="button"
                class="cmp-remove-icon"
                :aria-label="bi(`移除 ${entry.name}`, `Remove ${entry.name}`)"
                :disabled="busy"
                @click="delete regionEntries[entry.id]"
              >
                ×
              </button>
            </li>
          </ul>
          <p v-else class="ui-empty-inline">
            {{ bi('点击上方分类一键带入，或在左侧目录直接点选星表加入检索。', 'Quick-fill by group above, or click catalogs in the left directory to add them.') }}
          </p>
        </div>

        <!-- search-panel-v74 -->
        <div class="cmp-config-section">
          <div class="cmp-config-head">
            <h3>{{ bi('检索条件（每张星表单独设置）', 'Search Conditions by Catalog') }}</h3>
          </div>
          <p v-if="!selectedRegionCount" class="cmp-rf-hint">选好星表后，可在这里为每张星表设置逐列条件、快捷条件和计算列，规则与单星表筛选查询完全一致。</p>
          <div v-else class="cmp-rf-accordions">
            <div
              v-for="entry in regionFilterEntries"
              :key="entry.id"
              class="cmp-rf-accordion"
              :class="{ 'is-open': isRegionFilterExpanded(String(entry.id)) }"
            >
              <button
                type="button"
                class="cmp-rf-accordion-head"
                :aria-expanded="isRegionFilterExpanded(String(entry.id))"
                @click="toggleRegionFilter(String(entry.id))"
              >
                <span class="cmp-rf-accordion-title">
                  <strong>{{ entry.name }}</strong>
                  <span v-if="regionSearchSummary(String(entry.id))" class="ui-pill ui-pill-accent">
                    {{ regionSearchSummary(String(entry.id)) }}
                  </span>
                </span>
                <svg class="cmp-rf-chevron" viewBox="0 0 20 20" aria-hidden="true">
                  <path d="m6 8 4 4 4-4" />
                </svg>
              </button>
              <div
                class="cmp-rf-accordion-body"
                :class="{ 'is-open': isRegionFilterExpanded(String(entry.id)) }"
                :aria-hidden="!isRegionFilterExpanded(String(entry.id))"
              >
                <div class="cmp-rf-accordion-inner">
                  <CatalogSearchPanel
                    :initial-search="regionSearches[entry.id]"
                    :catalog-id="String(entry.id)"
                    :version="entry.latest_version"
                    :show-position="false"
                    compact
                    @change="setRegionSearch(String(entry.id), $event)"
                  />
                </div>
              </div>
            </div>
          </div>
        </div>
        <div class="cmp-config-section">
          <div class="cmp-config-head">
            <h3>统一天区圆锥</h3>
          </div>
          <!-- region-frame-v74 -->
          <div class="cmp-sp-row">
            <label class="cmp-sp-grow">中心坐标所用坐标系
              <UiSelect v-model="regionFrame" :options="regionFrameOptions" full-width aria-label="中心坐标所用坐标系" />
            </label>
          </div>
          <p v-if="regionFrame !== 'icrs'" class="cmp-rf-hint">{{ bi(`请填写${regionFrameHint}（度）。`, 'Enter the center in degrees.') }}</p>

          <div v-if="detectedCenters.length" class="cmp-center-presets">
            <span class="cmp-helper-label">{{ bi('识别中心', 'Detected Centers') }}</span>
            <button
              v-for="preset in detectedCenters"
              :key="`${preset.ra},${preset.dec}`"
              type="button"
              class="catalog-template-chip"
              :disabled="busy"
              @click="applyCenterPreset(preset)"
            >
              {{ preset.label }} ({{ preset.ra }}°, {{ preset.dec }}°)
            </button>
          </div>

          <div class="cmp-cone-grid">
            <label>
              <span>{{ regionFrame === 'icrs' ? bi('中心赤经 (°)', 'Center RA (deg)') : bi('中心经度 (°)', 'Longitude (deg)') }}</span>
              <input v-model="sky.ra" inputmode="decimal" :placeholder="bi('如 132.83', 'e.g. 132.83')" required />
            </label>
            <label>
              <span>{{ regionFrame === 'icrs' ? bi('中心赤纬 (°)', 'Center Dec (deg)') : bi('中心纬度 (°)', 'Latitude (deg)') }}</span>
              <input v-model="sky.dec" inputmode="decimal" :placeholder="bi('如 11.82', 'e.g. 11.82')" required />
            </label>
            <label class="cmp-cone-radius-field">
              <span>{{ bi('检索半径 (角分)', 'Radius (arcmin)') }}</span>
              <input v-model="sky.radius" inputmode="decimal" :placeholder="bi('如 10', 'e.g. 10')" required />
            </label>
          </div>

          <div class="cmp-radius-presets" role="group" :aria-label="bi('常用半径', 'Common radii')">
            <span class="cmp-helper-label">{{ bi('常用半径', 'Quick radii') }}</span>
            <button
              v-for="r in coneRadiusPresets"
              :key="r"
              type="button"
              class="cmp-mini-chip"
              :aria-pressed="sky.radius === r"
              @click="sky.radius = r"
            >
              {{ r }}′
            </button>
          </div>
        </div>

        <div class="cmp-config-footer">
          <button
            type="submit"
            class="button-primary cmp-submit-full"
            :disabled="busy || !selectedRegionCount"
          >
            {{ busy ? bi('正在检索天区…', 'Searching Sky…') : bi(`查询天区（${selectedRegionCount} 张星表）`, `Search Sky (${selectedRegionCount} catalogs)`) }}
          </button>
        </div>
      </form>

      <section class="cmp-region-results" :aria-label="bi('跨库天区检索结果', 'Cross-Catalog Sky Results')">
        <header class="sql-wb-results-bar">
          <div class="ui-pill-list" aria-live="polite">
            <strong class="sql-wb-results-title">{{ bi('跨库检索结果', 'Cross-Catalog Results') }}</strong>
            <template v-if="regional.length">
              <span class="ui-pill ui-pill-neutral">{{ bi(`${regionRequest?.catalogs.length} 张星表`, `${regionRequest?.catalogs.length} catalogs`) }}</span>
            </template>
            <span v-else class="sql-wb-idle-note">{{ bi('切换星表预览前 50 行', 'Select a catalog to preview its first 50 rows') }}</span>
          </div>
        </header>

        <div class="cmp-region-results-body">
          <div v-if="busy && !regional.length" class="sql-wb-loading-rows" aria-hidden="true">
            <div class="sql-wb-loading-row" />
            <div class="sql-wb-loading-row" />
            <div class="sql-wb-loading-row" />
          </div>

          <template v-else-if="regionRequest">
            <div class="ui-pill-list">
              <button
v-for="catalogRef in regionRequest.catalogs" :key="catalogRef.catalog_id" type="button"
                :disabled="busy" :aria-pressed="currentRegion === catalogRef.catalog_id"
                @click="perform(() => previewRegionCatalog(catalogRef.catalog_id))">
                {{ regionEntries[catalogRef.catalog_id]?.name }}
                {{ statusLabels[statusFor(catalogRef.catalog_id)] }}
              </button>
            </div>
            <div class="sql-wb-delivery-bar">
              <div class="sql-wb-delivery-group">
                <UiSelect v-model="regionFormat" :options="formatOptions" variant="compact" aria-label="天区导出格式" />
                <button
                  type="button"
                  class="button-secondary catalog-mini-btn"
                  :disabled="busy || !regionExportable().length"
                  @click="deliverRegion()"
                >
                  {{ bi('导出全部结果', 'Export All Results') }}
                </button>
              </div>
            </div>
            <article v-for="entry in regional.filter(item => item.reference.catalog_id === currentRegion)" :key="entry.reference.catalog_id" class="cmp-region-result-block">
              <details v-if="regionColumnNames(entry).length" class="cmp-region-columns">
                <summary>
                  {{ bi(`导出字段（${regionColumns[entry.reference.catalog_id]?.length || '全部'}）`, `Export Columns (${regionColumns[entry.reference.catalog_id]?.length || 'All'})`) }}
                </summary>
                <div class="catalog-checks cmp-region-columns-grid">
                  <label
                    v-for="column in regionColumnNames(entry)"
                    :key="column"
                    class="catalog-check-chip"
                  >
                    <input
                      type="checkbox"
                      :checked="regionColumns[entry.reference.catalog_id]?.includes(column) ?? false"
                      @change="toggleRegionColumn(entry.reference.catalog_id, column)"
                    />
                    <span>{{ column }}</span>
                  </label>
                </div>
              </details>
              <div class="cmp-region-result-head">
                <div class="cmp-region-result-title">
                  <span v-if="regionEntries[entry.reference.catalog_id]" class="ui-pill ui-pill-accent">
                    {{ regionEntries[entry.reference.catalog_id].group_name }}
                  </span>
                  <h4>{{ regionEntries[entry.reference.catalog_id]?.name || bi('星表', 'Catalog') }}</h4>
                  <code v-if="regionEntries[entry.reference.catalog_id]">
                    cat.{{ regionEntries[entry.reference.catalog_id].key }}
                  </code>
                </div>
                <span class="ui-pill" :class="entry.result ? 'ui-pill-success' : 'ui-pill-warning'">
                  {{ entry.result ? bi(`预览 ${entry.result.rows.length} 行`, `${entry.result.rows.length} rows shown`) : statusLabels[entry.status] }}
                </span>
              </div>
              <CatalogPreview
                v-if="entry.result"
                :rows="entry.result.rows"
                :columns="entry.result.columns"
                :label="bi('天区查询结果', 'Sky Search Results')"
              />
            </article>
          </template>

          <div v-else class="sql-wb-ready-state">
            <p class="ui-empty-inline">
              {{ bi('在左侧按数据分类选入 1–10 张星表并设置 ICRS 中心坐标，点击「查询天区」即可切换比对各星表的天区覆盖结果。', 'Pick 1–10 catalogs on the left, set an ICRS cone, and click "Search Sky" to compare sky coverage across tables.') }}
            </p>
          </div>
        </div>
      </section>
    </div>

    <!-- Mode 2: Two-Catalog Crossmatch -->
    <div v-else class="cmp-match-layout">
      <!-- multi-switch-v73 -->
      <div class="cmp-match-switch">
        <div class="ui-segmented" role="tablist" :aria-label="bi('交叉匹配方式', 'Cross-match mode')">
          <button type="button" role="tab" :aria-selected="matchView === 'pair'" :aria-pressed="matchView === 'pair'" @click="matchView = 'pair'">{{ bi('两表匹配', 'Pairwise Match') }}</button>
          <button type="button" role="tab" :aria-selected="matchView === 'multi'" :aria-pressed="matchView === 'multi'" @click="matchView = 'multi'">{{ bi('多表匹配（最多 10 张）', 'Multi-Table Match (up to 10)') }}</button>
        </div>
      </div>
      <template v-if="matchView === 'pair'">
      <form class="cmp-match-deck" @submit.prevent="runMatch()">
        <div v-if="pairProjectOptions.length" class="cmp-pair-bar">
          <span class="cmp-helper-label">{{ bi('同分类一键配对', 'Pair within group') }}</span>
          <UiSelect
            class="cmp-pair-select"
            :model-value="activePairedProjectId"
            :options="pairProjectOptions"
            variant="compact"
            :disabled="busy"
            :aria-label="bi('选择分类并一键配对两张星表', 'Select group to pair two catalogs')"
            :placeholder="bi('选择含 2 张以上星表的分类自动填入 A / B…', 'Pick a group with 2+ catalogs to fill A & B…')"
            @update:model-value="pairProjectById"
          />
          <span v-if="activePairedProjectId" class="cmp-pair-hint">{{ pairableProjects.find(item => item.id === activePairedProjectId)?.description }}</span>
          <span v-else class="cmp-pair-hint">{{ bi('亦可直接点击左侧目录星表或下方选择器自由跨分类组合', 'Or click entries in the sidebar / pickers below to pair across groups') }}</span>
        </div>

        <div class="cmp-match-sides">
          <fieldset class="cmp-match-side">
            <div class="cmp-side-head">
              <span class="cmp-side-title">
                <span class="ui-pill ui-pill-accent">A</span>
                <strong>{{ bi('星表 A', 'Catalog A') }}</strong>
              </span>
              <span v-if="left.detail" class="cmp-side-meta">
                {{ bi(`${left.detail.data.row_count} 行`, `${left.detail.data.row_count} rows`) }}
                <template v-if="left.detail.data.coordinates"> · {{ left.detail.data.coordinates.frame.toUpperCase() }}</template>
              </span>
            </div>

            <CatalogPicker
              :model-value="left.id"
              :entries="allEntries"
              :prefer-project-id="right.detail?.entry.group_id || preferredProjectId"
              :disabled="busy"
              :aria-label="bi('选择星表 A', 'Select Catalog A')"
              :placeholder="bi('按分类选择星表 A…', 'Select Catalog A by group…')"
              @update:model-value="id => loadSide(left, id)"
            />

            <template v-if="left.detail">
              <div v-if="left.detail.data.coordinates" class="cmp-side-cols">
                <label>
                  <span>{{ bi('版本', 'Version') }}</span>
                  <UiSelect
                    :model-value="left.version"
                    :options="left.detail.versions.map(version => ({ value: version, label: bi(`第 ${version} 版`, `v${version}`) }))"
                    variant="compact"
                    :aria-label="bi('星表 A 版本', 'Catalog A version')"
                    :disabled="busy"
                    @update:model-value="version => loadSide(left, left.id, version)"
                  />
                </label>
                <label>
                  <span>{{ bi('经度列', 'Longitude') }}</span>
                  <UiSelect v-model="left.longitude" :options="coordOptions(left)" variant="compact" :aria-label="bi('星表 A 经度列', 'Catalog A longitude')" />
                </label>
                <label>
                  <span>{{ bi('纬度列', 'Latitude') }}</span>
                  <UiSelect v-model="left.latitude" :options="coordOptions(left)" variant="compact" :aria-label="bi('星表 A 纬度列', 'Catalog A latitude')" />
                </label>
              </div>
              <p v-else class="ui-empty-inline">{{ bi('此版本未登记坐标，无法参与交叉匹配。', 'This version has no registered coordinates for cross-matching.') }}</p>
            </template>
          </fieldset>

          <button
            type="button"
            class="cmp-swap-btn"
            :aria-label="bi('互换星表 A 与星表 B', 'Swap Catalog A and B')"
            :title="bi('互换星表 A 与星表 B', 'Swap Catalog A and B')"
            :disabled="busy || (!left.id && !right.id)"
            @click="swapSides"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M7 7h11l-3-3M17 17H6l3 3" />
            </svg>
          </button>

          <fieldset class="cmp-match-side">
            <div class="cmp-side-head">
              <span class="cmp-side-title">
                <span class="ui-pill ui-pill-accent">B</span>
                <strong>{{ bi('星表 B', 'Catalog B') }}</strong>
              </span>
              <span v-if="right.detail" class="cmp-side-meta">
                {{ bi(`${right.detail.data.row_count} 行`, `${right.detail.data.row_count} rows`) }}
                <template v-if="right.detail.data.coordinates"> · {{ right.detail.data.coordinates.frame.toUpperCase() }}</template>
              </span>
            </div>

            <CatalogPicker
              :model-value="right.id"
              :entries="allEntries"
              :prefer-project-id="left.detail?.entry.group_id || preferredProjectId"
              :disabled="busy"
              :aria-label="bi('选择星表 B', 'Select Catalog B')"
              :placeholder="bi('按分类选择星表 B…', 'Select Catalog B by group…')"
              @update:model-value="id => loadSide(right, id)"
            />

            <template v-if="right.detail">
              <div v-if="right.detail.data.coordinates" class="cmp-side-cols">
                <label>
                  <span>{{ bi('版本', 'Version') }}</span>
                  <UiSelect
                    :model-value="right.version"
                    :options="right.detail.versions.map(version => ({ value: version, label: bi(`第 ${version} 版`, `v${version}`) }))"
                    variant="compact"
                    :aria-label="bi('星表 B 版本', 'Catalog B version')"
                    :disabled="busy"
                    @update:model-value="version => loadSide(right, right.id, version)"
                  />
                </label>
                <label>
                  <span>{{ bi('经度列', 'Longitude') }}</span>
                  <UiSelect v-model="right.longitude" :options="coordOptions(right)" variant="compact" :aria-label="bi('星表 B 经度列', 'Catalog B longitude')" />
                </label>
                <label>
                  <span>{{ bi('纬度列', 'Latitude') }}</span>
                  <UiSelect v-model="right.latitude" :options="coordOptions(right)" variant="compact" :aria-label="bi('星表 B 纬度列', 'Catalog B latitude')" />
                </label>
              </div>
              <p v-else class="ui-empty-inline">{{ bi('此版本未登记坐标，无法参与交叉匹配。', 'This version has no registered coordinates for cross-matching.') }}</p>
            </template>
          </fieldset>
        </div>

        <div class="cmp-match-controls">
          <div class="cmp-match-params">
            <label class="cmp-radius-input">
              <span>{{ bi('匹配半径', 'Match Radius') }}</span>
              <input v-model.number="match.radius" type="number" min="0.05" max="300" step="any" required />
              <small>{{ bi('角秒', 'arcsec') }}</small>
            </label>

            <div class="cmp-radius-presets" role="group" :aria-label="bi('常用角秒半径', 'Common arcsecond radii')">
              <button
                v-for="r in radiusPresets"
                :key="r"
                type="button"
                class="cmp-mini-chip"
                :aria-pressed="match.radius === r"
                @click="match.radius = r"
              >
                {{ r }}″
              </button>
            </div>

            <label class="catalog-check-chip cmp-cone-toggle">
              <input v-model="match.useCone" type="checkbox" />
              <span>{{ bi('限定共同天区', 'Restrict shared cone') }}</span>
            </label>
          </div>

          <div class="cmp-match-actions">
            <button
              v-if="left.detail?.entry.policy.allow_download && right.detail?.entry.policy.allow_download"
              type="button"
              class="button-secondary"
              :disabled="busy"
              @click="submitBulkMatch"
            >
              {{ bi('提交整表匹配', 'Submit Full-Table Job') }}
            </button>
            <button
              type="submit"
              class="button-primary cmp-match-run-btn"
              :disabled="busy || !left.longitude || !left.latitude || !right.longitude || !right.latitude"
            >
              {{ busy ? bi('正在交叉匹配…', 'Matching…') : bi('开始交叉匹配', 'Run Cross-Match') }}
            </button>
          </div>
        </div>

        <div v-if="match.useCone" class="cmp-inline-cone">
          <div class="cmp-cone-inline-fields">
            <label>
              <span>{{ bi('中心赤经 (ICRS °)', 'Center RA (ICRS deg)') }}</span>
              <input v-model="sky.ra" inputmode="decimal" :placeholder="bi('如 56.75', 'e.g. 56.75')" required />
            </label>
            <label>
              <span>{{ bi('中心赤纬 (ICRS °)', 'Center Dec (ICRS deg)') }}</span>
              <input v-model="sky.dec" inputmode="decimal" :placeholder="bi('如 24.12', 'e.g. 24.12')" required />
            </label>
            <label>
              <span>{{ bi('半径 (角分)', 'Radius (arcmin)') }}</span>
              <input v-model="sky.radius" inputmode="decimal" :placeholder="bi('如 10', 'e.g. 10')" required />
            </label>
          </div>
          <div v-if="detectedCenters.length" class="cmp-center-presets">
            <span class="cmp-helper-label">{{ bi('识别中心', 'Detected Centers') }}</span>
            <button
              v-for="preset in detectedCenters"
              :key="`${preset.ra},${preset.dec}`"
              type="button"
              class="catalog-template-chip"
              @click="applyCenterPreset(preset)"
            >
              {{ preset.label }} ({{ preset.ra }}°, {{ preset.dec }}°)
            </button>
          </div>
        </div>
      </form>

      <section class="cmp-match-results-pane" :aria-label="bi('交叉匹配结果', 'Cross-Match Results')">
        <header class="sql-wb-results-bar">
          <div class="ui-pill-list" aria-live="polite">
            <strong class="sql-wb-results-title">{{ bi('匹配结果', 'Match Results') }}</strong>
            <span v-if="initialSampleLimits" class="ui-pill ui-pill-neutral">
              {{ bi(`${left.id === right.id ? '同源演示 · ' : ''}A 前 ${initialSampleLimits.left} 行 / B 前 ${initialSampleLimits.right} 行`, `${left.id === right.id ? 'Same-source demo · ' : ''}A first ${initialSampleLimits.left} / B first ${initialSampleLimits.right} rows`) }}
            </span>
            <template v-if="result">
              <span class="ui-pill ui-pill-success">{{ bi(`匹配 ${result.matched} 行`, `${result.matched} matched`) }}</span>
              <span class="ui-pill ui-pill-neutral">{{ bi(`未匹配 ${result.unmatched} 行`, `${result.unmatched} unmatched`) }}</span>
              <span v-if="matchRateText" class="ui-pill ui-pill-accent">{{ bi(`匹配率 ${matchRateText}`, `Rate ${matchRateText}`) }}</span>
              <span class="ui-pill ui-pill-mono">{{ bi('角距单位：角秒', 'Separation unit: arcsec') }}</span>
            </template>
            <span v-else-if="left.detail && right.detail" class="sql-wb-idle-note">
              {{ bi(`已就绪：${left.detail.entry.name} × ${right.detail.entry.name} · 半径 ${match.radius}″`, `Ready: ${left.detail.entry.name} × ${right.detail.entry.name} · ${match.radius}″`) }}
            </span>
            <span v-else class="sql-wb-idle-note">{{ bi('最近邻角距匹配', 'Nearest-neighbor separation match') }}</span>
          </div>

          <span v-if="result && result.total_rows > 50" class="ui-pill ui-pill-neutral">{{ bi('仅预览前 50 行', 'First 50 rows only') }}</span>
        </header>

        <div class="sql-wb-results-body">
          <div v-if="busy && !result" class="sql-wb-loading-rows" aria-hidden="true">
            <div class="sql-wb-loading-row" />
            <div class="sql-wb-loading-row" />
            <div class="sql-wb-loading-row" />
          </div>

          <template v-else-if="result">
            <ul v-if="result.warnings.length" class="catalog-warnings cmp-match-warnings">
              <li v-for="warning in result.warnings" :key="warning">{{ warning }}</li>
            </ul>
            <CatalogPreview class="sql-wb-table" :rows="result.rows" :columns="result.columns" :label="bi('交叉匹配结果', 'Cross-Match Results')" />
          </template>

          <div v-else class="sql-wb-ready-state">
            <p class="ui-empty-inline">
              {{ left.detail && right.detail
                ? bi('两张星表坐标列已就绪，点击右上角「开始交叉匹配」执行最近邻匹配。', 'Coordinate columns ready. Click "Run Cross-Match" above to execute nearest-neighbor matching.')
                : bi('点击上方分类快捷配对，或分别从全库星表中选择星表 A 与星表 B（亦可在左侧目录直接点选）。', 'Pair two tables from a group above, pick Catalog A and B below, or click entries in the sidebar.') }}
            </p>
          </div>
        </div>

        <footer v-if="result && (matchPolicies?.download || matchPolicies?.copy)" class="sql-wb-delivery-bar">
          <div v-if="matchPolicies?.download" class="sql-wb-delivery-group">
            <UiSelect v-model="format" :options="formatOptions" variant="compact" :aria-label="bi('匹配导出格式', 'Match export format')" />
            <button type="button" class="sql-wb-page-btn" :disabled="busy" @click="deliver('download')">{{ bi('导出结果', 'Export Results') }}</button>
          </div>
          <div v-if="matchPolicies?.copy" class="sql-wb-delivery-group">
            <CatalogConversationTarget
              :preferred-group-name="left.detail?.entry.group_name || right.detail?.entry.group_name || ''"
              :preferred-project-id="props.preferredProjectId"
              :preferred-conversation-id="props.preferredConversationId"
              :disabled="busy"
              :can-send="Boolean(result.total_rows)"
              button-class="sql-wb-page-btn"
              :copied-target="copiedTarget"
              @send="target => deliver('copy', target)"
              @error="emit('error', $event)"
            />
          </div>
        </footer>
      </section>
      </template>
      <CatalogMultiMatch v-else :entries="allEntries" class="cmp-multi-pane" />
    </div>
  </section>
</template>
