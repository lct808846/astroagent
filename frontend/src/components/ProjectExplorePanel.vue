<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { tablesApi } from '../api/tables'
import type { PlotPreset } from './DirectPlotDialog.vue'
import ProjectIcon from './ProjectIcon.vue'
import { useI18n } from '../stores/locale'
import type {
  AnalysisDataset,
  ExploreChartMode,
  ExploreColumnStat,
  ExploreFilterSpec,
  TableExploreRequest,
  TableExploreResponse,
} from '../types'
import {
  CAMERA_PRESETS,
  DEFAULT_CAMERA_3D,
  OKABE_ITO_PALETTE,
  cameraToMatplotlibAngles,
  drawExploreChart,
  exportCanvasWithMetadataPng,
  formatSciValue,
  type Camera3D,
  type ProjectedHitPoint,
} from '../utils/scientificPlot3d'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

interface RangeFilterDraft {
  id: string
  column: string
  minStr: string
  maxStr: string
}

interface CategoryFilterDraft {
  id: string
  column: string
  values: string[]
}

interface MissingRuleDraft {
  id: string
  column: string
  mode: 'not_null' | 'is_null'
}

const props = defineProps<{
  projectId: string
  dataset: AnalysisDataset
  busy?: boolean
}>()

const { bi } = useI18n()
const emit = defineEmits<{
  'open-direct-plot': [preset: PlotPreset]
}>()

const isMobileViewport = ref(
  typeof window !== 'undefined' && window.matchMedia('(max-width: 768px)').matches,
)
let mediaQuery: MediaQueryList | null = null
function onViewportChange(ev: MediaQueryListEvent) {
  isMobileViewport.value = ev.matches
}

const loading = ref(false)
const exporting = ref(false)
const error = ref('')
const toastMessage = ref('')
const explore = ref<TableExploreResponse | null>(null)

// Axis & mode selection
const requestedMode = ref<ExploreChartMode | null>(null)
const xCol = ref('')
const yCol = ref('')
const zCol = ref('')
const colorCol = ref('')
const orderCol = ref('')
const groupCol = ref('')
const bins = ref(20)
const invertY = ref<boolean | null>(null)

function openScientificPlot() {
  emit('open-direct-plot', {
    mode: effectiveMode.value,
    x: xCol.value,
    y: yCol.value,
    color: groupCol.value ? '' : colorCol.value,
    bins: bins.value,
    invertY: invertY.value,
  })
}

// Filters (unified across chart, stats, and exports)
const rangeFilters = ref<RangeFilterDraft[]>([])
const categoryFilters = ref<CategoryFilterDraft[]>([])
const missingRules = ref<MissingRuleDraft[]>([])
const excludeAxisMissing = ref(false)
const selectedGroups = ref<string[] | null>(null)

// 3D Camera & canvas interaction
const canvasEl = ref<HTMLCanvasElement | null>(null)
const lightboxCanvasEl = ref<HTMLCanvasElement | null>(null)
const lightboxDialog = ref<HTMLDialogElement | null>(null)
const lightboxOpen = ref(false)
const camera = ref<Camera3D>({ ...DEFAULT_CAMERA_3D })
const hitGrid = new Map<string, ProjectedHitPoint[]>()
let drawFrame: number | undefined
let disposed = false
const hoverPoint = ref<ProjectedHitPoint | null>(null)

let dragging = false
let dragShift = false
let lastPointerX = 0
let lastPointerY = 0
let fetchTimer: ReturnType<typeof setTimeout> | undefined
let loadSeq = 0
let resizeObserver: ResizeObserver | null = null

const numericCols = computed(() =>
  props.dataset.columns.filter(c => c.kind === 'number' || c.kind === 'integer'),
)

const allColOptions = computed<UiSelectOption<string>[]>(() =>
  props.dataset.columns.map(c => ({
    value: c.name,
    label: c.unit ? `${c.name} [${c.unit}]` : c.name,
  })),
)

const numericColOptions = computed<UiSelectOption<string>[]>(() =>
  numericCols.value.map(c => ({
    value: c.name,
    label: c.unit ? `${c.name} [${c.unit}]` : c.name,
  })),
)

const optionalNumericOptions = computed<UiSelectOption<string>[]>(() => [
  { value: '', label: '不使用' },
  ...numericColOptions.value,
])

const groupColOptions = computed<UiSelectOption<string>[]>(() => {
  const facets = explore.value?.category_facets || []
  const facetNames = new Set(facets.map(f => f.name))
  const candidates = props.dataset.columns.filter(
    c => facetNames.has(c.name) || c.kind === 'text' || c.kind === 'boolean',
  )
  return [
    { value: '', label: '不分组' },
    ...candidates.map(c => ({
      value: c.name,
      label: c.unit ? `${c.name} [${c.unit}]` : c.name,
    })),
  ]
})

const categoryFacetOptions = computed<UiSelectOption<string>[]>(() =>
  (explore.value?.category_facets || []).map(f => ({
    value: f.name,
    label: `${f.name} (${(f.values || []).length} 类)`,
  })),
)

const allGroupChips = computed(() => {
  if (!groupCol.value || !explore.value) return []
  const activeMap = new Map((explore.value.plot.groups || []).map(g => [g.label, g]))
  const facet = (explore.value.category_facets || []).find(f => f.name === groupCol.value)
  if (!facet) return explore.value.plot.groups || []

  const entries: { label: string; rawCount: number }[] = (facet.values || []).map(val => ({
    label: val,
    rawCount: facet.counts?.[val] ?? 0,
  }))
  if (facet.missing > 0) {
    entries.push({ label: '（缺失）', rawCount: facet.missing })
  }
  entries.sort((a, b) => b.rawCount - a.rawCount)
  return entries.map((entry, idx) => {
    const active = activeMap.get(entry.label)
    return {
      label: entry.label,
      count: active ? active.count : 0,
      color_index: active ? active.color_index : idx,
    }
  })
})

const effectiveMode = computed<ExploreChartMode>(
  () => explore.value?.plot.mode || requestedMode.value || '2d_scatter',
)
const is3DMode = computed(
  () => effectiveMode.value === '3d_scatter' || effectiveMode.value === '3d_trajectory',
)
const hasValid3D = computed(() => Boolean(explore.value?.has_valid_3d))

const modeOptions = computed<UiSelectOption<ExploreChartMode>[]>(() => {
  const opts: UiSelectOption<ExploreChartMode>[] = []
  if (hasValid3D.value) {
    opts.push(
      { value: '3d_scatter', label: '三维散点 (3D)' },
      { value: '3d_trajectory', label: '三维轨迹 (3D)' },
    )
  }
  opts.push(
    { value: '2d_scatter', label: '二维散点 (2D)' },
    { value: '2d_line', label: '二维折线 (2D)' },
    { value: '2d_hist', label: '直方图 (1D)' },
  )
  return opts
})

const missingModeOptions: UiSelectOption<'not_null' | 'is_null'>[] = [
  { value: 'not_null', label: '排除缺失值' },
  { value: 'is_null', label: '仅保留缺失行' },
]

const activeFilterCount = computed(() => {
  let count = 0
  for (const r of rangeFilters.value) {
    if (r.minStr.trim() !== '' || r.maxStr.trim() !== '') count++
  }
  for (const c of categoryFilters.value) {
    if (c.values.length > 0) count++
  }
  count += missingRules.value.length
  if (excludeAxisMissing.value) count++
  if (groupCol.value && selectedGroups.value !== null) count++
  return count
})

function buildRequestPayload(): TableExploreRequest {
  const numeric_ranges: NonNullable<ExploreFilterSpec['numeric_ranges']> = []
  for (const r of rangeFilters.value) {
    if (!r.column) continue
    const minVal = r.minStr.trim() === '' ? null : Number(r.minStr.trim())
    const maxVal = r.maxStr.trim() === '' ? null : Number(r.maxStr.trim())
    if ((minVal !== null && !Number.isFinite(minVal)) || (maxVal !== null && !Number.isFinite(maxVal))) {
      continue
    }
    if (minVal !== null || maxVal !== null) {
      numeric_ranges.push({ column: r.column, min_value: minVal, max_value: maxVal })
    }
  }
  const category_filters: NonNullable<ExploreFilterSpec['category_filters']> = categoryFilters.value
    .filter(c => c.column && c.values.length > 0)
    .map(c => ({ column: c.column, values: c.values }))
  const missing_rules: NonNullable<ExploreFilterSpec['missing_rules']> = missingRules.value
    .filter(m => m.column)
    .map(m => ({ column: m.column, mode: m.mode }))

  const filters: ExploreFilterSpec = {
    numeric_ranges,
    category_filters,
    missing_rules,
    exclude_axis_missing: excludeAxisMissing.value,
    group_column: groupCol.value || null,
    selected_groups: groupCol.value ? selectedGroups.value : null,
  }

  return {
    mode: requestedMode.value,
    x_col: xCol.value || null,
    y_col: yCol.value || null,
    z_col: zCol.value || null,
    color_col: colorCol.value || null,
    order_col: orderCol.value || null,
    bins: bins.value,
    invert_y: invertY.value,
    filters,
  }
}

async function fetchExplore() {
  if (!props.projectId || !props.dataset?.id) return
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const res = await tablesApi.explore(props.projectId, props.dataset.id, buildRequestPayload())
    if (seq !== loadSeq) return
    explore.value = res
    // Sync server-selected defaults when local state is unset
    if (!requestedMode.value) requestedMode.value = res.plot.mode
    if (!xCol.value && res.plot.x_col) xCol.value = res.plot.x_col
    if (!yCol.value && res.plot.y_col) yCol.value = res.plot.y_col
    if (!zCol.value && res.plot.z_col) zCol.value = res.plot.z_col
    if (res.plot.order_col && !orderCol.value) orderCol.value = res.plot.order_col
    if (invertY.value === null) invertY.value = res.plot.invert_y
    await nextTick()
    redraw()
  } catch (e) {
    if (seq === loadSeq) {
      error.value = e instanceof Error ? e.message : '计算科研绘图与统计失败。'
    }
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function scheduleExplore(delayMs = 220) {
  clearTimeout(fetchTimer)
  fetchTimer = setTimeout(() => {
    void fetchExplore()
  }, delayMs)
}

function resetForDataset() {
  clearTimeout(fetchTimer)
  explore.value = null
  xCol.value = ''
  yCol.value = ''
  zCol.value = ''
  colorCol.value = ''
  orderCol.value = ''
  groupCol.value = ''
  selectedGroups.value = null
  rangeFilters.value = []
  categoryFilters.value = []
  missingRules.value = []
  excludeAxisMissing.value = false
  invertY.value = null
  camera.value = { ...DEFAULT_CAMERA_3D }
  hoverPoint.value = null
  const numCount = numericCols.value.length
  // Mobile defaults to 2D view for ergonomic touch reading; desktop tries 3D when >=3 numeric cols.
  requestedMode.value = isMobileViewport.value
    ? numCount >= 2 ? '2d_scatter' : '2d_hist'
    : null
  void fetchExplore()
}

watch(
  () => [props.projectId, props.dataset.id],
  () => {
    resetForDataset()
  },
  { immediate: true },
)

function redraw() {
  if (disposed || drawFrame !== undefined) return
  drawFrame = requestAnimationFrame(() => {
    drawFrame = undefined
    hitGrid.clear()
    hoverPoint.value = null
    const canvas = lightboxOpen.value ? lightboxCanvasEl.value : canvasEl.value
    if (!canvas || !explore.value) return
    const points = drawExploreChart(canvas, explore.value, {
      camera: camera.value,
      ...(lightboxOpen.value ? { title: `${props.dataset.name} · ${effectiveMode.value}` } : {}),
    })
    for (const point of points) {
      const key = `${Math.floor(point.x / 24)},${Math.floor(point.y / 24)}`
      const bucket = hitGrid.get(key)
      if (bucket) bucket.push(point)
      else hitGrid.set(key, [point])
    }
  })
}

watch(camera, redraw, { deep: true })

// Filter helpers
function addRangeFilter() {
  const used = new Set(rangeFilters.value.map(r => r.column))
  const next = numericCols.value.find(c => !used.has(c.name)) || numericCols.value[0]
  if (!next) return
  rangeFilters.value.push({ id: crypto.randomUUID(), column: next.name, minStr: '', maxStr: '' })
}

function removeRangeFilter(id: string) {
  rangeFilters.value = rangeFilters.value.filter(r => r.id !== id)
  scheduleExplore(0)
}

function facetBoundsHint(colName: string): string {
  const facet = (explore.value?.numeric_facets || []).find(f => f.name === colName)
  if (!facet || facet.min === null || facet.min === undefined || facet.max === null || facet.max === undefined) return ''
  const unit = facet.unit ? ` ${facet.unit}` : ''
  return `${formatSciValue(facet.min, 3)} ~ ${formatSciValue(facet.max, 3)}${unit}`
}

function addCategoryFilter() {
  const facets = explore.value?.category_facets || []
  if (!facets.length) return
  const used = new Set(categoryFilters.value.map(c => c.column))
  const next = facets.find(f => !used.has(f.name)) || facets[0]!
  categoryFilters.value.push({
    id: crypto.randomUUID(),
    column: next.name,
    values: (next.values || []).slice(0, 1),
  })
  scheduleExplore(0)
}

function removeCategoryFilter(id: string) {
  categoryFilters.value = categoryFilters.value.filter(c => c.id !== id)
  scheduleExplore(0)
}

function toggleCategoryValue(filter: CategoryFilterDraft, value: string) {
  if (filter.values.includes(value)) {
    filter.values = filter.values.filter(v => v !== value)
  } else {
    filter.values = [...filter.values, value]
  }
  scheduleExplore(120)
}

function addMissingRule() {
  const first = props.dataset.columns[0]
  if (!first) return
  missingRules.value.push({ id: crypto.randomUUID(), column: first.name, mode: 'not_null' })
  scheduleExplore(0)
}

function removeMissingRule(id: string) {
  missingRules.value = missingRules.value.filter(m => m.id !== id)
  scheduleExplore(0)
}

function onGroupColChange(nextGroup: string) {
  groupCol.value = nextGroup
  selectedGroups.value = null
  if (nextGroup) colorCol.value = ''
  scheduleExplore(0)
}

function toggleGroupChip(label: string) {
  const allLabels = allGroupChips.value.map(g => g.label)
  if (selectedGroups.value === null) {
    selectedGroups.value = [label]
  } else if (selectedGroups.value.includes(label)) {
    const remaining = selectedGroups.value.filter(g => g !== label)
    selectedGroups.value = remaining.length === 0 ? null : remaining
  } else {
    const next = [...selectedGroups.value, label]
    selectedGroups.value = next.length >= allLabels.length ? null : next
  }
  scheduleExplore(0)
}

function clearAllFilters() {
  rangeFilters.value = []
  categoryFilters.value = []
  missingRules.value = []
  excludeAxisMissing.value = false
  selectedGroups.value = null
  scheduleExplore(0)
}

// 3D pointer & zoom controls
function onPointerDown(ev: PointerEvent) {
  if (!is3DMode.value) return
  dragging = true
  dragShift = ev.shiftKey
  lastPointerX = ev.clientX
  lastPointerY = ev.clientY
  ;(ev.currentTarget as HTMLElement)?.setPointerCapture?.(ev.pointerId)
}

function onPointerMove(ev: PointerEvent) {
  if (dragging && is3DMode.value) {
    const dx = ev.clientX - lastPointerX
    const dy = ev.clientY - lastPointerY
    lastPointerX = ev.clientX
    lastPointerY = ev.clientY
    if (dragShift) {
      camera.value = {
        ...camera.value,
        panX: camera.value.panX + dx,
        panY: camera.value.panY + dy,
      }
    } else {
      camera.value = {
        ...camera.value,
        yaw: camera.value.yaw + dx * 0.009,
        pitch: Math.max(-Math.PI / 2 + 0.05, Math.min(Math.PI / 2 - 0.05, camera.value.pitch + dy * 0.009)),
      }
    }
    return
  }

  // Hover point inspection
  const target = ev.currentTarget as HTMLCanvasElement
  const rect = target.getBoundingClientRect()
  const mx = ev.clientX - rect.left
  const my = ev.clientY - rect.top
  let best: ProjectedHitPoint | null = null
  let bestDist = 144 // 12px radius
  for (let x = Math.floor((mx - 12) / 24); x <= Math.floor((mx + 12) / 24); x++) {
    for (let y = Math.floor((my - 12) / 24); y <= Math.floor((my + 12) / 24); y++) {
      for (const pt of hitGrid.get(`${x},${y}`) ?? []) {
        const d2 = (pt.x - mx) ** 2 + (pt.y - my) ** 2
        if (d2 < bestDist) {
          bestDist = d2
          best = pt
        }
      }
    }
  }
  hoverPoint.value = best
}

function onPointerUp(ev: PointerEvent) {
  dragging = false
  ;(ev.currentTarget as HTMLElement)?.releasePointerCapture?.(ev.pointerId)
}

function onWheel(ev: WheelEvent) {
  if (!is3DMode.value) return
  ev.preventDefault()
  const factor = ev.deltaY > 0 ? 0.9 : 1.12
  camera.value = {
    ...camera.value,
    zoom: Math.max(0.45, Math.min(3.5, camera.value.zoom * factor)),
  }
}

function zoomBy(factor: number) {
  camera.value = {
    ...camera.value,
    zoom: Math.max(0.45, Math.min(3.5, camera.value.zoom * factor)),
  }
}

function applyCameraPreset(preset: 'iso' | 'xy' | 'xz' | 'yz') {
  camera.value = { ...CAMERA_PRESETS[preset] }
}

async function openLightbox() {
  lightboxOpen.value = true
  await nextTick()
  if (lightboxDialog.value && !lightboxDialog.value.open) {
    lightboxDialog.value.showModal()
  }
  await nextTick()
  redraw()
}

function closeLightbox() {
  dragging = false
  lightboxOpen.value = false
  redraw()
  if (lightboxDialog.value?.open) lightboxDialog.value.close()
}

// Export actions (strictly aligned with active filtered sample)
async function exportPngWithMetadata() {
  if (!explore.value || exporting.value) return
  exporting.value = true
  error.value = ''
  try {
    const title = `${props.dataset.name} · ${effectiveMode.value}`
    const blob = await exportCanvasWithMetadataPng(explore.value, camera.value, title)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${props.dataset.name.slice(0, 32).replace(/[^\w-]+/g, '_')}_${effectiveMode.value}.png`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    toastMessage.value = '已导出附带数据来源、筛选条件与统计口径的 PNG 图表'
  } catch (e) {
    error.value = e instanceof Error ? e.message : '导出 PNG 图表失败。'
  } finally {
    exporting.value = false
  }
}

async function exportServer(format: 'bundle' | 'csv' | 'json') {
  if (exporting.value) return
  exporting.value = true
  error.value = ''
  try {
    const angles = cameraToMatplotlibAngles(camera.value)
    await tablesApi.exportExplore(props.projectId, props.dataset.id, {
      ...buildRequestPayload(),
      format,
      title: `${props.dataset.name} · ${effectiveMode.value}`,
      camera_elev: angles.elev,
      camera_azim: angles.azim,
    })
    toastMessage.value =
      format === 'bundle'
        ? '已导出筛选样本复现包 ZIP（含图表、数据、统计与口径说明）'
        : format === 'csv'
          ? '已导出当前筛选样本 CSV'
          : '已导出统计口径与指标 JSON'
  } catch (e) {
    error.value = e instanceof Error ? e.message : '导出失败。'
  } finally {
    exporting.value = false
  }
}

function dispersionSummary(st: ExploreColumnStat): string {
  if (st.valid === 0) return '—'
  return `σ ${formatSciValue(st.std)} · IQR ${formatSciValue(st.iqr)} · MAD ${formatSciValue(st.mad)}`
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    mediaQuery = window.matchMedia('(max-width: 768px)')
    mediaQuery.addEventListener('change', onViewportChange)
  }
  if (typeof ResizeObserver !== 'undefined' && canvasEl.value) {
    resizeObserver = new ResizeObserver(() => redraw())
    resizeObserver.observe(canvasEl.value)
    if (lightboxCanvasEl.value) resizeObserver.observe(lightboxCanvasEl.value)
  }
})

onBeforeUnmount(() => {
  clearTimeout(fetchTimer)
  mediaQuery?.removeEventListener('change', onViewportChange)
  disposed = true
  if (drawFrame !== undefined) cancelAnimationFrame(drawFrame)
  resizeObserver?.disconnect()
})
</script>

<template>
  <section class="explore-panel" aria-label="科研绘图与统计探索">
    <StatusNotice v-if="error" title="科研绘图与统计异常" :message="error" @dismiss="error = ''" />
    <SuccessToast v-model:message="toastMessage" />

    <!-- Fallback / Mobile guidance -->
    <div v-if="explore?.fallback_reason" class="notice warning explore-notice" role="status">
      {{ explore.fallback_reason }}
    </div>
    <div v-else-if="hasValid3D && isMobileViewport && !is3DMode" class="notice info explore-notice" role="status">
      移动端默认以二维视图展示以保证清晰度，可在下方切换至三维散点或轨迹视图。
    </div>

    <!-- Axis & Mode Configuration -->
    <section class="ui-card explore-controls-card" aria-label="视图与坐标轴映射">
      <header class="explore-section-head explore-plot-head">
        <h3>{{ bi('交互预览', 'Interactive preview') }}</h3>
        <button type="button" class="button-secondary" :disabled="busy || !numericCols.length" @click="openScientificPlot">
          <ProjectIcon name="plot" />
          {{ bi('科研绘图', 'Scientific plot') }} · PNG / PDF
        </button>
      </header>
      <div class="explore-controls-grid">
        <label class="explore-field">
          <span>视图类型</span>
          <UiSelect
            :model-value="effectiveMode"
            variant="compact"
            aria-label="选择图表视图类型"
            :options="modeOptions"
            @update:model-value="requestedMode = $event as ExploreChartMode; scheduleExplore(0)"
          />
        </label>

        <label class="explore-field">
          <span>X 轴</span>
          <UiSelect
            v-model="xCol"
            variant="compact"
            aria-label="X 轴字段"
            :options="numericColOptions"
            @update:model-value="scheduleExplore(0)"
          />
        </label>

        <label v-if="effectiveMode !== '2d_hist'" class="explore-field">
          <span>Y 轴</span>
          <UiSelect
            v-model="yCol"
            variant="compact"
            aria-label="Y 轴字段"
            :options="numericColOptions"
            @update:model-value="scheduleExplore(0)"
          />
        </label>

        <label v-if="is3DMode" class="explore-field">
          <span>Z 轴</span>
          <UiSelect
            v-model="zCol"
            variant="compact"
            aria-label="Z 轴字段"
            :options="numericColOptions"
            @update:model-value="scheduleExplore(0)"
          />
        </label>

        <label v-if="effectiveMode !== '2d_hist'" class="explore-field">
          <span>分组着色</span>
          <UiSelect
            :model-value="groupCol"
            variant="compact"
            aria-label="分组着色字段"
            :options="groupColOptions"
            @update:model-value="onGroupColChange(String($event))"
          />
        </label>

        <label v-if="effectiveMode !== '2d_hist' && !groupCol" class="explore-field">
          <span>连续色标</span>
          <UiSelect
            v-model="colorCol"
            variant="compact"
            aria-label="连续色标字段"
            :options="optionalNumericOptions"
            @update:model-value="scheduleExplore(0)"
          />
        </label>

        <label v-if="effectiveMode === '3d_trajectory' || effectiveMode === '2d_line'" class="explore-field">
          <span>轨迹排序列</span>
          <UiSelect
            v-model="orderCol"
            variant="compact"
            aria-label="轨迹排序列"
            :options="optionalNumericOptions"
            @update:model-value="scheduleExplore(0)"
          />
        </label>

        <label v-if="effectiveMode === '2d_hist'" class="explore-field">
          <span>直方分箱 ({{ bins }})</span>
          <input
            v-model.number="bins"
            type="range"
            min="5"
            max="80"
            @change="scheduleExplore(0)"
          />
        </label>

        <label v-if="effectiveMode === '2d_scatter' || effectiveMode === '2d_line'" class="explore-check">
          <input
            type="checkbox"
            :checked="Boolean(invertY)"
            @change="invertY = ($event.target as HTMLInputElement).checked; scheduleExplore(0)"
          />
          <span>反转 Y 轴（星等）</span>
        </label>
      </div>
    </section>

    <!-- Interactive Chart Stage -->
    <section class="ui-card explore-stage-card" aria-label="交互图形预览">
      <div class="explore-stage-bar">
        <div class="ui-pill-list">
          <span class="ui-pill ui-pill-neutral">
            样本 {{ explore?.filtered_rows ?? dataset.row_count }} / {{ explore?.dataset_total_rows ?? dataset.row_count }}
          </span>
          <span v-if="explore?.plot" class="ui-pill ui-pill-ads">
            有效绘图 {{ explore.plot.plotted_rows }} 点
          </span>
          <span v-if="explore?.plot.downsampled" class="ui-pill ui-pill-warning">
            交互抽样 {{ explore.plot.rendered_points }} 点
          </span>
        </div>

        <div class="explore-stage-tools">
          <template v-if="is3DMode">
            <button type="button" class="explore-tool-btn" title="等轴视角" @click="applyCameraPreset('iso')">等轴</button>
            <button type="button" class="explore-tool-btn" title="XY 俯视" @click="applyCameraPreset('xy')">XY</button>
            <button type="button" class="explore-tool-btn" title="XZ 正视" @click="applyCameraPreset('xz')">XZ</button>
            <button type="button" class="explore-tool-btn" title="YZ 侧视" @click="applyCameraPreset('yz')">YZ</button>
            <button type="button" class="explore-tool-btn" aria-label="放大" @click="zoomBy(1.18)">+</button>
            <button type="button" class="explore-tool-btn" aria-label="缩小" @click="zoomBy(0.85)">−</button>
          </template>
          <button type="button" class="explore-tool-btn" @click="openLightbox">放大查看</button>
        </div>
      </div>

      <div class="explore-canvas-wrap" :aria-busy="loading">
        <canvas
          ref="canvasEl"
          class="explore-canvas"
          :class="{ 'is-3d': is3DMode }"
          @pointerdown="onPointerDown"
          @pointermove="onPointerMove"
          @pointerup="onPointerUp"
          @pointerleave="hoverPoint = null; dragging = false"
          @wheel="onWheel"
        />
        <div v-if="hoverPoint && !lightboxOpen" class="explore-hover-tip" role="status">
          <strong>行 #{{ hoverPoint.rowIndex }}</strong>
          <span v-if="hoverPoint.groupLabel">分组：{{ hoverPoint.groupLabel }}</span>
          <span>{{ explore?.plot.x_col }}: {{ formatSciValue(hoverPoint.dataX) }}{{ explore?.plot.x_unit ? ` ${explore.plot.x_unit}` : '' }}</span>
          <span v-if="explore?.plot.y_col">{{ explore.plot.y_col }}: {{ formatSciValue(hoverPoint.dataY) }}{{ explore.plot.y_unit ? ` ${explore.plot.y_unit}` : '' }}</span>
          <span v-if="hoverPoint.dataZ !== null && explore?.plot.z_col">{{ explore.plot.z_col }}: {{ formatSciValue(hoverPoint.dataZ) }}{{ explore.plot.z_unit ? ` ${explore.plot.z_unit}` : '' }}</span>
        </div>
      </div>

      <div v-if="allGroupChips.length" class="explore-group-legend" aria-label="分组图例与筛选">
        <span class="small muted">分组筛选（点击切换）：</span>
        <button
          v-for="g in allGroupChips"
          :key="g.label"
          type="button"
          class="explore-group-chip"
          :class="{ 'is-active': selectedGroups === null || selectedGroups.includes(g.label) }"
          :aria-pressed="selectedGroups === null || selectedGroups.includes(g.label)"
          @click="toggleGroupChip(g.label)"
        >
          <i :style="{ background: OKABE_ITO_PALETTE[g.color_index % OKABE_ITO_PALETTE.length] }" aria-hidden="true" />
          <span>{{ g.label }}</span>
          <em>{{ g.count }}</em>
        </button>
      </div>

      <p v-if="is3DMode" class="explore-hint">
        拖拽旋转三维视角 · 滚轮或 +/− 缩放 · Shift+拖拽平移
      </p>
    </section>

    <!-- Unified Filters -->
    <section class="ui-card explore-filter-card" aria-label="样本筛选条件">
      <header class="explore-section-head">
        <div>
          <h3>样本筛选</h3>
          <small class="muted">筛选条件同步作用于图形、统计与导出产物</small>
        </div>
        <button v-if="activeFilterCount > 0" type="button" class="explore-clear-btn" @click="clearAllFilters">
          清空筛选 ({{ activeFilterCount }})
        </button>
      </header>

      <div class="explore-filter-actions">
        <button type="button" class="button-secondary" :disabled="!numericCols.length" @click="addRangeFilter">
          + 数值区间
        </button>
        <button
          type="button"
          class="button-secondary"
          :disabled="!(explore?.category_facets?.length)"
          @click="addCategoryFilter"
        >
          + 分类筛选
        </button>
        <button type="button" class="button-secondary" @click="addMissingRule">
          + 缺失值规则
        </button>
        <label class="explore-check">
          <input v-model="excludeAxisMissing" type="checkbox" @change="scheduleExplore(0)" />
          <span>排除当前坐标轴缺失行</span>
        </label>
      </div>

      <!-- Numeric range filter rows -->
      <div v-for="rf in rangeFilters" :key="rf.id" class="explore-filter-row">
        <UiSelect
          v-model="rf.column"
          variant="compact"
          aria-label="数值筛选列"
          :options="numericColOptions"
          @update:model-value="scheduleExplore(0)"
        />
        <input
          v-model="rf.minStr"
          type="number"
          step="any"
          placeholder="最小值"
          aria-label="数值下限"
          @input="scheduleExplore()"
        />
        <span class="muted">~</span>
        <input
          v-model="rf.maxStr"
          type="number"
          step="any"
          placeholder="最大值"
          aria-label="数值上限"
          @input="scheduleExplore()"
        />
        <small class="explore-bounds-hint">{{ facetBoundsHint(rf.column) }}</small>
        <button type="button" class="explore-remove-btn" aria-label="移除该数值筛选" @click="removeRangeFilter(rf.id)">×</button>
      </div>

      <!-- Categorical filter rows -->
      <div v-for="cf in categoryFilters" :key="cf.id" class="explore-cat-row">
        <div class="explore-cat-top">
          <UiSelect
            v-model="cf.column"
            variant="compact"
            aria-label="分类筛选列"
            :options="categoryFacetOptions"
            @update:model-value="cf.values = []; scheduleExplore(0)"
          />
          <button type="button" class="explore-remove-btn" aria-label="移除该分类筛选" @click="removeCategoryFilter(cf.id)">×</button>
        </div>
        <div class="explore-cat-chips">
          <button
            v-for="val in ((explore?.category_facets || []).find(f => f.name === cf.column)?.values || [])"
            :key="val"
            type="button"
            class="explore-group-chip"
            :class="{ 'is-active': cf.values.includes(val) }"
            :aria-pressed="cf.values.includes(val)"
            @click="toggleCategoryValue(cf, val)"
          >
            <span>{{ val }}</span>
            <em>{{ (explore?.category_facets || []).find(f => f.name === cf.column)?.counts?.[val] ?? 0 }}</em>
          </button>
        </div>
      </div>

      <!-- Missing rules -->
      <div v-for="mr in missingRules" :key="mr.id" class="explore-filter-row">
        <UiSelect
          v-model="mr.column"
          variant="compact"
          aria-label="缺失值检查列"
          :options="allColOptions"
          @update:model-value="scheduleExplore(0)"
        />
        <UiSelect
          v-model="mr.mode"
          variant="compact"
          aria-label="缺失值处理方式"
          :options="missingModeOptions"
          @update:model-value="scheduleExplore(0)"
        />
        <button type="button" class="explore-remove-btn" aria-label="移除该缺失值规则" @click="removeMissingRule(mr.id)">×</button>
      </div>
    </section>

    <!-- Statistics Panel -->
    <section v-if="explore" class="ui-card explore-stats-card" aria-label="筛选后样本统计">
      <header class="explore-section-head">
        <div>
          <h3>样本统计面板</h3>
          <small class="muted">{{ explore.provenance.statistical_basis }}</small>
        </div>
      </header>

      <div class="explore-kpi-grid">
        <div class="explore-kpi">
          <span>筛选前总行数</span>
          <strong>{{ explore.dataset_total_rows }}</strong>
        </div>
        <div class="explore-kpi">
          <span>筛选后样本数</span>
          <strong>{{ explore.filtered_rows }}</strong>
        </div>
        <div class="explore-kpi">
          <span>排除样本数</span>
          <strong>{{ explore.excluded_rows }}</strong>
        </div>
        <div class="explore-kpi">
          <span>绘图有效点数</span>
          <strong>{{ explore.plot.plotted_rows }}</strong>
        </div>
      </div>

      <div v-if="(explore.statistics || []).length" class="explore-stats-scroll" tabindex="0">
        <table class="explore-stats-table">
          <thead>
            <tr>
              <th>字段</th>
              <th>单位</th>
              <th>有效</th>
              <th>缺失</th>
              <th>范围 (Min ~ Max)</th>
              <th>中位数</th>
              <th>离散程度 (σ / IQR / MAD)</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="st in (explore.statistics || [])" :key="st.name">
              <td><strong>{{ st.name }}</strong></td>
              <td>{{ st.unit || '—' }}</td>
              <td class="num">{{ st.valid }}</td>
              <td class="num">{{ st.missing }}</td>
              <td class="num">
                <template v-if="st.valid > 0">{{ formatSciValue(st.min) }} ~ {{ formatSciValue(st.max) }}</template>
                <template v-else>—</template>
              </td>
              <td class="num">{{ formatSciValue(st.median) }}</td>
              <td class="num">{{ dispersionSummary(st) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="ui-empty-inline">当前数据表没有可统计的数值列。</p>

      <details v-if="(explore.group_statistics || []).length" class="table-disclosure">
        <summary>
          <span>分组统计明细 ({{ (explore.group_statistics || []).length }} 组)</span>
        </summary>
        <div class="explore-stats-scroll">
          <table class="explore-stats-table">
            <thead>
              <tr>
                <th>分组</th>
                <th>样本数</th>
                <th>字段 (单位)</th>
                <th>有效 / 缺失</th>
                <th>中位数</th>
                <th>范围</th>
                <th>离散 (σ / IQR)</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="grp in explore.group_statistics" :key="grp.group">
                <tr v-for="(col, idx) in grp.columns" :key="`${grp.group}-${col.name}`">
                  <td><strong>{{ idx === 0 ? grp.group : '' }}</strong></td>
                  <td class="num">{{ idx === 0 ? grp.count : '' }}</td>
                  <td>{{ col.name }}{{ col.unit ? ` (${col.unit})` : '' }}</td>
                  <td class="num">{{ col.valid }} / {{ col.missing }}</td>
                  <td class="num">{{ formatSciValue(col.median) }}</td>
                  <td class="num">{{ col.valid > 0 ? `${formatSciValue(col.min)} ~ ${formatSciValue(col.max)}` : '—' }}</td>
                  <td class="num">{{ col.valid > 0 ? `${formatSciValue(col.std)} / ${formatSciValue(col.iqr)}` : '—' }}</td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </details>
    </section>

    <!-- Export with Provenance, Filters & Statistical Basis -->
    <section v-if="explore" class="ui-card explore-export-card" aria-label="图表与统计导出">
      <div class="explore-export-head">
        <div>
          <h3>导出图表与统计</h3>
          <p class="small muted">导出产物自动附带数据来源、筛选条件、样本口径与字段单位。</p>
        </div>
      </div>
      <div class="explore-export-actions">
        <button type="button" class="button-primary" :disabled="exporting" @click="exportPngWithMetadata">
          导出图表 PNG（含口径）
        </button>
        <button type="button" class="button-secondary" :disabled="exporting" @click="exportServer('bundle')">
          导出复现包 ZIP
        </button>
        <button type="button" class="button-secondary" :disabled="exporting" @click="exportServer('csv')">
          筛选后 CSV
        </button>
        <button type="button" class="button-secondary" :disabled="exporting" @click="exportServer('json')">
          统计 JSON
        </button>
      </div>
    </section>

    <!-- Fullscreen / Enlarged View Dialog -->
    <Teleport to="body">
      <dialog ref="lightboxDialog" class="project-dialog explore-lightbox" aria-label="放大查看科研图形" @cancel.prevent="closeLightbox" @click.self="closeLightbox">
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2>{{ dataset.name }} · {{ effectiveMode }}</h2>
            <p class="small muted">{{ (explore?.provenance.filter_summary || []).join('；') }}</p>
          </div>
          <button type="button" class="dialog-close" aria-label="关闭" @click="closeLightbox">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
          </button>
        </div>
        <div class="explore-lightbox-stage">
          <canvas
            ref="lightboxCanvasEl"
            class="explore-canvas is-lightbox"
            :class="{ 'is-3d': is3DMode }"
            @pointerdown="onPointerDown"
            @pointermove="onPointerMove"
            @pointerup="onPointerUp"
            @pointerleave="hoverPoint = null; dragging = false"
            @wheel="onWheel"
          />
          <div v-if="hoverPoint && lightboxOpen" class="explore-hover-tip" role="status">
            <strong>行 #{{ hoverPoint.rowIndex }}</strong>
            <span v-if="hoverPoint.groupLabel">分组：{{ hoverPoint.groupLabel }}</span>
            <span>{{ explore?.plot.x_col }}: {{ formatSciValue(hoverPoint.dataX) }}{{ explore?.plot.x_unit ? ` ${explore.plot.x_unit}` : '' }}</span>
            <span v-if="explore?.plot.y_col">{{ explore.plot.y_col }}: {{ formatSciValue(hoverPoint.dataY) }}{{ explore.plot.y_unit ? ` ${explore.plot.y_unit}` : '' }}</span>
            <span v-if="hoverPoint.dataZ !== null && explore?.plot.z_col">{{ explore.plot.z_col }}: {{ formatSciValue(hoverPoint.dataZ) }}{{ explore.plot.z_unit ? ` ${explore.plot.z_unit}` : '' }}</span>
          </div>
        </div>
      </dialog>
    </Teleport>
  </section>
</template>

<style scoped>
.explore-panel {
  display: grid;
  gap: 12px;
}

.explore-notice {
  font-size: 12.5px;
  padding: 8px 12px;
}

.explore-controls-card,
.explore-stage-card,
.explore-filter-card,
.explore-stats-card,
.explore-export-card {
  padding: 12px;
  display: grid;
  gap: 10px;
}

.explore-controls-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 8px;
  align-items: end;
}

.explore-field {
  display: grid;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}

.explore-field > span {
  font-weight: 560;
}

.explore-check {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--ink);
  cursor: pointer;
}

.explore-stage-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.explore-stage-tools {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.explore-tool-btn {
  min-height: 28px;
  padding: 3px 9px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface-subtle);
  color: var(--ink);
  font-size: 12px;
  cursor: pointer;
}

.explore-tool-btn:hover {
  border-color: var(--accent);
}

.explore-canvas-wrap {
  position: relative;
  width: 100%;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  overflow: hidden;
  background: var(--surface-card);
}

.explore-canvas {
  display: block;
  width: 100%;
  height: 360px;
  touch-action: pan-y;
}

.explore-canvas.is-3d {
  cursor: grab;
  touch-action: none;
}

.explore-canvas.is-3d:active {
  cursor: grabbing;
}

.explore-hover-tip {
  position: absolute;
  left: 10px;
  top: 10px;
  display: grid;
  gap: 2px;
  padding: 6px 10px;
  border-radius: var(--radius-control);
  background: color-mix(in srgb, var(--paper) 92%, transparent);
  border: 1px solid var(--line-strong);
  font-size: 11.5px;
  color: var(--ink);
  pointer-events: none;
  font-variant-numeric: tabular-nums;
}

.explore-hint {
  margin: 0;
  font-size: 11.5px;
  color: var(--muted);
}

.explore-group-legend,
.explore-cat-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.explore-group-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 11.5px;
  cursor: pointer;
}

.explore-group-chip.is-active {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--ink);
}

.explore-group-chip i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}

.explore-group-chip em {
  font-style: normal;
  font-variant-numeric: tabular-nums;
  opacity: 0.78;
}

.explore-section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.explore-section-head h3 {
  margin: 0;
  font-size: 14px;
  color: var(--ink);
}

.explore-plot-head {
  align-items: center;
  flex-wrap: wrap;
}

.explore-plot-head button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.explore-clear-btn {
  border: 1px solid var(--line-strong);
  background: var(--surface-subtle);
  color: var(--ink);
  border-radius: var(--radius-pill);
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
}

.explore-filter-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.explore-filter-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.explore-filter-row input[type='number'] {
  width: 96px;
  padding: 6px 8px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  font-size: 12.5px;
}

.explore-bounds-hint {
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.explore-cat-row {
  display: grid;
  gap: 6px;
  padding: 8px;
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
}

.explore-cat-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.explore-remove-btn {
  border: none;
  background: transparent;
  color: var(--muted);
  font-size: 16px;
  line-height: 1;
  padding: 4px 6px;
  cursor: pointer;
}

.explore-kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}

.explore-kpi {
  padding: 8px 10px;
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  display: grid;
  gap: 2px;
}

.explore-kpi span {
  font-size: 11px;
  color: var(--muted);
}

.explore-kpi strong {
  font-size: 16px;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.explore-stats-scroll {
  overflow-x: auto;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
}

.explore-stats-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.explore-stats-table th,
.explore-stats-table td {
  padding: 7px 10px;
  border-bottom: 1px solid var(--line);
  text-align: left;
  white-space: nowrap;
}

.explore-stats-table th {
  background: var(--surface-subtle);
  color: var(--muted);
  font-weight: 600;
}

.explore-stats-table td.num {
  font-variant-numeric: tabular-nums;
}

.explore-export-head h3 {
  margin: 0;
  font-size: 14px;
}

.explore-export-head p {
  margin: 3px 0 0;
}

.explore-export-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.explore-lightbox[open] {
  width: min(980px, calc(100vw - 24px));
  max-height: 90dvh;
  display: grid;
  gap: 12px;
}

.explore-lightbox-stage {
  position: relative;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  overflow: hidden;
}

.explore-canvas.is-lightbox {
  height: min(68dvh, 580px);
}

@media (max-width: 680px) {
  .explore-kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .explore-canvas {
    height: 300px;
  }
}
</style>
