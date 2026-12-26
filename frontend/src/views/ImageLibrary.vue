<script setup lang="ts">
import '../catalog-workspace.css'
import '../image-library.css'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import SaveToProjectDialog from '../components/SaveToProjectDialog.vue'
import SuccessToast from '../components/SuccessToast.vue'
import { request } from '../api'
import StatusNotice from '../components/StatusNotice.vue'
import UiSelect from '../components/UiSelect.vue'
import WorkspaceAccountMenu from '../components/WorkspaceAccountMenu.vue'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import { catalogsApi } from '../api/catalogs'
import {
  FACET_GROUPS, toParams, defaultQuery, downloadImage, getImage, imageFacets, previewUrl, searchImages, thumbUrl,
  cutoutUrl, defaultCutout, downloadCutout, type CutoutBounds, type CutoutQuery,
  type ImageDetail, type ImageFacets, type ImageItem, type ImagePage, type ImageQuery,
} from '../api/images'

const { bi } = useI18n()
const setHeaderInert = inject<((value: boolean) => void) | undefined>('astroagent.set-header-inert', undefined)

const query = reactive<ImageQuery>(defaultQuery())
const route = useRoute()
const router = useRouter()
const selected = ref<string[]>([])
const saveDialog = ref<InstanceType<typeof SaveToProjectDialog>>()
const notice = ref('')
function saveImages(ids: string[]) {
  const batch = [...ids]
  void saveDialog.value?.open({
    title: bi('保存图像到项目', 'Save images to project'),
    showNameInput: false,
    onSave: async projectId => {
      await request('/api/v1/projects/' + projectId + '/images', 'POST', { ids: batch })
      selected.value = selected.value.filter(id => !batch.includes(id))
      notice.value = bi('图像已保存到项目', 'Images saved to project')
    },
  })
}
const result = ref<ImagePage | null>(null)
const facets = ref<ImageFacets | null>(null)
const loading = ref(false)
const error = ref('')
const detail = ref<ImageDetail | null>(null)
const detailLoading = ref(false)

const cut = ref<CutoutQuery>(defaultCutout())
const cropOpen = ref(false)
const cutPreview = ref('')
const cutResult = ref<HTMLElement | null>(null)
let cutPreviewRequest: AbortController | null = null

function clearCutPreview() {
  if (cutPreviewRequest) {
    cutPreviewRequest.abort()
    cutPreviewRequest = null
    cutBusy.value = false
  }
  if (cutPreview.value) URL.revokeObjectURL(cutPreview.value)
  cutPreview.value = ''
}
let searchAbort: AbortController | null = null
let facetAbort: AbortController | null = null
function abortPendingQueries() {
  searchAbort?.abort()
  searchAbort = null
  facetAbort?.abort()
  facetAbort = null
}
onBeforeUnmount(abortPendingQueries)
const cutError = ref('')
const cutBusy = ref(false)
const cutBounds = ref<CutoutBounds | null>(null)
const boundsPending = ref(false)
const previewLoaded = ref(false)

watch(cut, () => {
  clearCutPreview()
  cutError.value = ''
}, { deep: true, flush: 'sync' })
onBeforeUnmount(clearCutPreview)

const boundsUrl = computed(() => {
  const d = detail.value
  if (!cropOpen.value || !d?.has_preview || !d.can_download) return ''
  try { return cutoutUrl(d.id, cut.value, 'bounds') } catch { return '' }
})

watch(boundsUrl, (url, _previous, onCleanup) => {
  cutBounds.value = null
  boundsPending.value = Boolean(url)
  if (!url) return
  const controller = new AbortController()
  const timer = window.setTimeout(async () => {
    try {
      const response = await fetch(url, { credentials: 'include', signal: controller.signal })
      if (response.ok) {
        const bounds = await response.json() as CutoutBounds
        if (!controller.signal.aborted) cutBounds.value = bounds
      }
    } catch { /* Keep the precise form available if the guide cannot be projected. */ }
    finally {
      if (!controller.signal.aborted) boundsPending.value = false
    }
  }, 230)
  onCleanup(() => {
    window.clearTimeout(timer)
    controller.abort()
  })
})

type PreviewPoint = { x: number; y: number }
type PreviewRect = { left: number; top: number; right: number; bottom: number }
const corners = [
  { id: 'nw', zh: '左上角', en: 'top left' },
  { id: 'ne', zh: '右上角', en: 'top right' },
  { id: 'sw', zh: '左下角', en: 'bottom left' },
  { id: 'se', zh: '右下角', en: 'bottom right' },
] as const
type Corner = typeof corners[number]['id']
type SelectionDrag = {
  id: number; start: PreviewPoint; end: PreviewPoint
  resize?: { rect: PreviewRect; corner: Corner }
}
const drag = ref<SelectionDrag | null>(null)

const selectableImage = computed(() => Boolean(
  cropOpen.value && previewLoaded.value && detail.value?.can_download && detail.value.s_xel1 && detail.value.s_xel2,
))
const pixelSize = computed(() => ({ width: detail.value?.s_xel1 || 0, height: detail.value?.s_xel2 || 0 }))
const selectionRect = computed<PreviewRect | null>(() => {
  if (!selectableImage.value) return null
  if (cut.value.mode === 'sky') {
    const b = cutBounds.value
    return b ? { left: b.x_min / b.width, right: b.x_max / b.width,
      top: (b.height - b.y_max) / b.height, bottom: (b.height - b.y_min) / b.height } : null
  }
  const { width, height } = pixelSize.value
  const q = cut.value
  if (![q.x_min, q.x_max, q.y_min, q.y_max].every(v => v.trim() !== '' && Number.isSafeInteger(Number(v)))) return null
  const x1 = Math.max(0, Number(q.x_min)), x2 = Math.min(width, Number(q.x_max))
  const y1 = Math.max(0, Number(q.y_min)), y2 = Math.min(height, Number(q.y_max))
  return x2 > x1 && y2 > y1 ? { left: x1 / width, right: x2 / width,
    top: (height - y2) / height, bottom: (height - y1) / height } : null
})

function pointerPosition(event: PointerEvent, clampToImage = true): PreviewPoint {
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const clamp = (value: number) => clampToImage ? Math.max(0, Math.min(1, value)) : value
  return { x: clamp((event.clientX - rect.left) / rect.width),
    y: clamp((event.clientY - rect.top) / rect.height) }
}

function resizeRect(rect: PreviewRect, corner: Corner, dx: number, dy: number): PreviewRect {
  const { width, height } = pixelSize.value
  const next = { ...rect }
  if (corner.endsWith('w')) next.left = Math.max(0, Math.min(rect.right - 1 / width, rect.left + dx))
  else next.right = Math.min(1, Math.max(rect.left + 1 / width, rect.right + dx))
  if (corner.startsWith('n')) next.top = Math.max(0, Math.min(rect.bottom - 1 / height, rect.top + dy))
  else next.bottom = Math.min(1, Math.max(rect.top + 1 / height, rect.bottom + dy))
  return next
}

function dragRect(selection: SelectionDrag, point: PreviewPoint): PreviewRect {
  const { start, resize } = selection
  if (resize) return resizeRect(resize.rect, resize.corner, point.x - start.x, point.y - start.y)
  return { left: Math.min(start.x, point.x), top: Math.min(start.y, point.y),
    right: Math.max(start.x, point.x), bottom: Math.max(start.y, point.y) }
}

function startSelection(event: PointerEvent) {
  if (!selectableImage.value || !event.isPrimary || event.button !== 0 || cutBusy.value) return
  const start = pointerPosition(event)
  const surface = event.currentTarget as HTMLElement
  const key = (event.target as HTMLElement).closest<HTMLElement>('[data-crop-corner]')?.dataset.cropCorner
  const corner = corners.find(item => item.id === key)
  const resize = corner && selectionRect.value ? { rect: selectionRect.value, corner: corner.id } : undefined
  surface.setPointerCapture(event.pointerId)
  drag.value = { id: event.pointerId, start, end: start, resize }
}

function moveSelection(event: PointerEvent) {
  if (drag.value?.id === event.pointerId) drag.value.end = pointerPosition(event, !drag.value.resize)
}

function cancelSelection(event: PointerEvent) {
  if (drag.value?.id === event.pointerId) drag.value = null
}

function applySelection(rect: PreviewRect, resized: boolean) {
  const { width, height } = pixelSize.value
  if (!width || !height) return
  const min = resized ? Math.round : Math.floor
  const max = resized ? Math.round : Math.ceil
  // FITS pixel Y starts at the bottom; the rendered PNG starts at the top.
  cut.value = {
    ...cut.value, mode: 'pixel',
    x_min: String(min(rect.left * width)),
    x_max: String(max(rect.right * width)),
    y_min: String(min((1 - rect.bottom) * height)),
    y_max: String(max((1 - rect.top) * height)),
  }
}

function finishSelection(event: PointerEvent) {
  const selection = drag.value
  if (!selection || selection.id !== event.pointerId) return
  drag.value = null
  const point = pointerPosition(event, !selection.resize)
  const dx = Math.abs(selection.start.x - point.x)
  const dy = Math.abs(selection.start.y - point.y)
  if (selection.resize ? dx === 0 && dy === 0 : dx < 0.004 || dy < 0.004) return
  applySelection(dragRect(selection, point), Boolean(selection.resize))
}

function nudgeCorner(event: KeyboardEvent, corner: Corner) {
  const rect = selectionRect.value
  if (!rect || cutBusy.value || drag.value) return
  const step = event.shiftKey ? 10 : 1
  const { width, height } = pixelSize.value
  let dx = 0, dy = 0
  if (event.key === 'ArrowLeft') dx = -step / width
  else if (event.key === 'ArrowRight') dx = step / width
  else if (event.key === 'ArrowUp') dy = -step / height
  else if (event.key === 'ArrowDown') dy = step / height
  else return
  event.preventDefault()
  applySelection(resizeRect(rect, corner, dx, dy), true)
}

const cutOutline = computed(() => {
  const selection = drag.value
  const rect = selection ? dragRect(selection, selection.end) : selectionRect.value
  if (!rect || rect.right <= rect.left || rect.bottom <= rect.top) return null
  const percent = (value: number) => String(value * 100) + '%'
  return { left: percent(rect.left), top: percent(rect.top),
    width: percent(rect.right - rect.left), height: percent(rect.bottom - rect.top) }
})

function resetCutout(d: ImageDetail | null) {
  drag.value = null
  cropOpen.value = false
  previewLoaded.value = false
  clearCutPreview()
  cutError.value = ''
  const c = defaultCutout()
  if (d) {
    if (d.s_ra != null) c.ra = String(Number(d.s_ra.toFixed(6)))
    if (d.s_dec != null) c.dec = String(Number(d.s_dec.toFixed(6)))
    if (d.s_fov != null && d.s_fov > 0) c.fov_deg = String(Number((d.s_fov / 4).toFixed(4)))
    if (d.s_xel1 && d.s_xel2) {
      c.x_min = String(Math.round(d.s_xel1 * 0.25))
      c.y_min = String(Math.round(d.s_xel2 * 0.25))
      c.x_max = String(Math.round(d.s_xel1 * 0.75))
      c.y_max = String(Math.round(d.s_xel2 * 0.75))
    }
    if (d.s_ra == null || d.s_dec == null) c.mode = 'pixel'
  }
  cut.value = c
}

function toggleCrop() {
  if (cropOpen.value) {
    cropOpen.value = false
    drag.value = null
    clearCutPreview()
    cutError.value = ''
  } else {
    cut.value = { ...cut.value, mode: 'pixel', x_min: '', y_min: '', x_max: '', y_max: '' }
    cropOpen.value = true
  }
}

async function previewCutout() {
  const imageId = detail.value?.id
  if (!imageId || cutBusy.value) return
  clearCutPreview()
  const controller = new AbortController()
  cutPreviewRequest = controller
  cutError.value = ''
  cutBusy.value = true
  try {
    const res = await fetch(cutoutUrl(imageId, cut.value, 'png'), {
      credentials: 'include',
      signal: controller.signal,
    })
    if (!res.ok) {
      let msg = bi(`裁切失败（${res.status}）。`, `Cutout failed (${res.status}).`)
      try {
        msg = (await res.json())?.error?.message || msg
      } catch { /* Keep the fallback for non-JSON responses. */ }
      throw new Error(msg)
    }
    const blob = await res.blob()
    if (controller.signal.aborted || detail.value?.id !== imageId) return
    if (blob.type !== 'image/png' || !blob.size) {
      throw new Error(bi('未收到有效的裁切预览。', 'No valid cutout preview was returned.'))
    }
    cutPreview.value = URL.createObjectURL(blob)

  } catch (e) {
    if (!controller.signal.aborted && detail.value?.id === imageId) {
      cutError.value = e instanceof Error ? e.message : String(e)
    }
  } finally {
    if (cutPreviewRequest === controller) {
      cutPreviewRequest = null
      cutBusy.value = false
    }
  }
}

async function saveCutout() {
  if (!detail.value) return
  cutError.value = ''
  cutBusy.value = true
  try {
    const base = detail.value.filename.replace(/\.fits?$/i, '')
    await downloadCutout(detail.value.id, cut.value, `${base}_cutout.fits`)
  } catch (e) {
    cutError.value = e instanceof Error ? e.message : String(e)
  } finally {
    cutBusy.value = false
  }
}
const resolving = ref(false)
let resolveVersion = 0
let seq = 0

const hasPosition = computed(() => Boolean(query.ra.trim() || query.dec.trim()))
const matchOptions = computed(() => [
  { value: 'overlaps', label: bi('相交', 'Overlaps') },
  { value: 'center', label: bi('中心在内', 'Center inside') },
  { value: 'covers', label: bi('完全覆盖', 'Covers point') },
] as const)
const sortOptions = computed(() => [
  { value: '', label: bi('默认', 'Default') },
  { value: 'distance', label: bi('距离', 'Distance'), disabled: !hasPosition.value },
  { value: 'obs_date', label: bi('观测时间', 'Obs Date') },
  { value: 'target_name', label: bi('目标名称', 'Target') },
  { value: 't_exptime', label: bi('曝光时间', 'Exposure') },
  { value: 'file_size', label: bi('文件大小', 'File Size') },
  { value: 'created', label: bi('入库时间', 'Ingested') },
])
const orderOptions = computed(() => [
  { value: 'desc', label: bi('降序', 'Desc') },
  { value: 'asc', label: bi('升序', 'Asc') },
] as const)

const visibleGroups = computed(() =>
  FACET_GROUPS.map((g) => {
    const values: { value: string; count: number | null }[] = (facets.value?.facets[g.key] ?? [])
      .map((f) => ({ value: String(f.value), count: f.count }))
    for (const s of query.filters[g.param] ?? []) {
      if (!values.some((v) => v.value === s)) values.push({ value: s, count: null })
    }
    return { ...g, values }
  }).filter((g) => g.values.length > 0),
)

const activeFilterCount = computed(() =>
  Object.values(query.filters).reduce((sum, items) => sum + items.length, 0)
  + (query.q.trim() ? 1 : 0)
  + (query.target_name.trim() ? 1 : 0)
  + (hasPosition.value ? 1 : 0)
  + (query.downloadable_only ? 1 : 0),
)

let facetKey = ''
let facetLoadedKey = ''
let facetRequest: Promise<ImageFacets> | undefined
function loadFacets() {
  const params = toParams(query)
  // F13: facets ignore pagination, sorting, and cone/position parameters.
  for (const field of ['sort', 'order', 'page', 'page_size', 'ra', 'dec', 'radius', 'match']) params.delete(field)
  params.sort()
  const ownerPrefix = `${identityUser.value?.id || ''}:${identityUser.value?.admin ? '1' : '0'}|`
  const key = ownerPrefix + params.toString()
  if (facetKey === key && (facetRequest || facetLoadedKey === key)) return
  facetKey = key
  facetAbort?.abort()
  const controller = new AbortController()
  facetAbort = controller
  // Keep previous facets rendered during refresh so sidebar filter pills do not collapse/flicker.
  const request = imageFacets(query, controller.signal)
  facetRequest = request
  void request.then(value => {
    if (facetRequest === request && !controller.signal.aborted) {
      facets.value = value
      facetLoadedKey = key
    }
  }).catch(() => {
    if (facetRequest === request && !controller.signal.aborted && !error.value) {
      error.value = bi('暂时无法加载筛选统计。', 'Filter counts are temporarily unavailable.')
    }
  }).finally(() => {
    if (facetRequest === request) facetRequest = undefined
    if (facetAbort === controller) facetAbort = null
  })
}

async function load() {
  const mine = ++seq
  searchAbort?.abort()
  const controller = new AbortController()
  searchAbort = controller
  loading.value = true
  error.value = ''
  try {
    loadFacets()
    const p = await searchImages(query, controller.signal)
    if (mine !== seq || controller.signal.aborted) return
    result.value = p
  } catch (e) {
    if (mine !== seq || controller.signal.aborted) return
    error.value = e instanceof Error ? e.message : bi('检索失败。', 'Image search failed.')
  } finally {
    if (searchAbort === controller) searchAbort = null
    if (mine === seq) loading.value = false
  }
}

async function resolveTargetCoords() {
  const name = query.target_name.trim()
  if (!name) { error.value = bi('请先填写目标名称。', 'Enter a target name first.'); return }
  const version = ++resolveVersion
  resolving.value = true
  error.value = ''
  try {
    const res = await catalogsApi.resolveTarget(name)
    if (version !== resolveVersion || name !== query.target_name.trim()) return
    query.ra = String(res.ra_deg)
    query.dec = String(res.dec_deg)
  } catch (e) {
    if (version !== resolveVersion) return
    error.value = e instanceof Error ? e.message : bi('解析目标名称失败。', 'Failed to resolve target coordinates.')
  } finally {
    if (version === resolveVersion) resolving.value = false
  }
}

function search() { query.page = 1; void load() }
function go(delta: number) { query.page += delta; void load() }
function reset() {
  resolveVersion++
  resolving.value = false
  Object.assign(query, defaultQuery())
  if (!filtersOpen.value) void load()
}

function isOn(param: string, value: string) { return (query.filters[param] ?? []).includes(value) }
function toggle(param: string, value: string) {
  const cur = query.filters[param] ?? []
  const next = cur.includes(value) ? cur.filter((v) => v !== value) : [...cur, value]
  if (next.length) query.filters[param] = next
  else delete query.filters[param]
  if (!filtersOpen.value) search()
}

async function openDetail(item: Pick<ImageItem, 'id'>, event?: MouseEvent) {
  const version = ++detailVersion
  detailTrigger = event?.currentTarget instanceof HTMLElement ? event.currentTarget : null
  clearCutPreview()
  detail.value = null
  detailLoading.value = true
  if (phoneLayout.value) void nextTick(() => detailClose.value?.focus({ preventScroll: true }))
  try {
    const loaded = await getImage(item.id)
    if (version !== detailVersion) return
    detail.value = loaded
    resetCutout(loaded)
  } catch (e) {
    if (version !== detailVersion) return
    error.value = e instanceof Error ? e.message : bi('读取详情失败。', 'Failed to load image details.')
    if (phoneLayout.value) closeDetail()
  } finally {
    if (version === detailVersion) detailLoading.value = false
  }
}
function closeDetail(updateRoute = true) {
  detailVersion++
  detail.value = null
  detailLoading.value = false
  resetCutout(null)
  const trigger = detailTrigger
  detailTrigger = null
  if (phoneLayout.value) void nextTick(() => trigger?.focus({ preventScroll: true }))
  if (updateRoute && route.params.imageId) void router.replace('/images')
}

async function download(item: { id: string; filename: string }) {
  try {
    await downloadImage(item.id, item.filename)
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('下载失败。', 'Download failed.')
  }
}

const num = (n: number | null | undefined, d = 3) => (n == null ? '—' : n.toFixed(d))
const date = (s: string | null) => (s ? s.slice(0, 19).replace('T', ' ') : '—')
const rights = (r: string) => (r === 'public' ? bi('公开', 'Public') : r === 'proprietary' ? bi('保护期', 'Proprietary') : r)
const rightsPillClass = (r: string) => (r === 'public' ? 'ui-pill-success' : r === 'proprietary' ? 'ui-pill-warning' : 'ui-pill-neutral')
function size(b: number) {
  if (b >= 1024 ** 3) return `${(b / 1024 ** 3).toFixed(2)} GB`
  if (b >= 1024 ** 2) return `${(b / 1024 ** 2).toFixed(1)} MB`
  return `${Math.max(1, Math.round(b / 1024))} KB`
}
const cell = (v: unknown) => (typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v))
const denied = (i: ImageItem) =>
  i.release_date
    ? bi(`数据保护期至 ${date(i.release_date).slice(0, 10)}，期间不可下载`, `Proprietary until ${date(i.release_date).slice(0, 10)}`)
    : bi('该图像已禁止下载', 'Download disabled for this image')

const phoneLayout = ref(false)
const filtersOpen = ref(false)
const filterToggle = ref<HTMLButtonElement | null>(null)
const filterHeading = ref<HTMLElement | null>(null)
const detailClose = ref<HTMLButtonElement | null>(null)
let phoneQuery: MediaQueryList | undefined
let filterSnapshot: ImageQuery | undefined
let detailVersion = 0
let detailTrigger: HTMLElement | null = null

const overlayOpen = computed(() => phoneLayout.value && (filtersOpen.value || !!detail.value || detailLoading.value))
watch(overlayOpen, value => {
  setHeaderInert?.(value)
}, { immediate: true })

function updatePhoneLayout() {
  phoneLayout.value = phoneQuery?.matches ?? false
  if (!phoneLayout.value && filtersOpen.value) dismissFilters()
}
function showFilters() {
  filterSnapshot = JSON.parse(JSON.stringify(query)) as ImageQuery
  filtersOpen.value = true
  void nextTick(() => filterHeading.value?.focus({ preventScroll: true }))
}
function dismissFilters(apply = false) {
  if (!filtersOpen.value) return
  if (!apply && filterSnapshot) {
    resolveVersion++
    resolving.value = false
    Object.assign(query, filterSnapshot)
    error.value = ''
  }
  filtersOpen.value = false
  filterSnapshot = undefined
  void nextTick(() => filterToggle.value?.focus({ preventScroll: true }))
}
function applyFilters() {
  if (resolving.value) return
  dismissFilters(true)
  search()
}
function onImageEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || event.defaultPrevented || !overlayOpen.value || document.querySelector('dialog[open], :popover-open')) return
  event.preventDefault()
  if (filtersOpen.value) dismissFilters()
  else closeDetail()
}

onMounted(() => {
  phoneQuery = window.matchMedia('(max-width: 860px)')
  updatePhoneLayout()
  phoneQuery.addEventListener('change', updatePhoneLayout)
  window.addEventListener('keydown', onImageEscape)
  void load()
  if (typeof route.params.imageId === 'string' && route.params.imageId) void openDetail({ id: route.params.imageId })
})
watch(() => route.params.imageId, imageId => {
  // The image library is reused between deep links, so mounting alone is insufficient.
  if (typeof imageId === 'string' && imageId) void openDetail({ id: imageId })
  else closeDetail(false)
})
onBeforeUnmount(() => {
  seq++
  facetRequest = undefined
  detailVersion++
  resolveVersion++
  phoneQuery?.removeEventListener('change', updatePhoneLayout)
  window.removeEventListener('keydown', onImageEscape)
  setHeaderInert?.(false)
})
</script>

<template>
  <div class="workbench workspace-panes image-library">
    <SaveToProjectDialog ref="saveDialog" />
    <SuccessToast v-model:message="notice" />
    <div class="image-body">
      <aside id="image-filter-controls" class="image-filters" :class="{ 'is-mobile-open': filtersOpen }" :aria-label="bi('图像检索与分面筛选', 'Image search and facet filters')">
        <header class="image-mobile-filter-head">
          <button type="button" class="image-mobile-back" :aria-label="bi('返回图像列表', 'Back to images')" @click="dismissFilters()">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
          </button>
          <h2 ref="filterHeading" tabindex="-1">{{ bi('图像筛选', 'Image filters') }}</h2>
        </header>
        <div class="image-filters-scroll">
          <StatusNotice v-if="filtersOpen && error" inline :message="error" @dismiss="error = ''" />
          <div class="image-sidebar-head">
            <span class="catalog-sidebar-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24">
                <rect x="3" y="4" width="18" height="16" rx="2.5" />
                <circle cx="9" cy="10" r="1.8" />
                <path d="m21 15-4.5-4.5L7 20" />
              </svg>
            </span>
            <h2>{{ bi('图像检索', 'Image Search') }}</h2>
            <span v-if="activeFilterCount" class="ui-pill ui-pill-accent">{{ activeFilterCount }}</span>
          </div>

          <form class="image-filter-form" @submit.prevent="filtersOpen ? applyFilters() : search()">
            <div class="image-field">
              <label class="field-label" for="img-q">{{ bi('关键词', 'Keyword') }}</label>
              <input id="img-q" v-model.trim="query.q" maxlength="120" :placeholder="bi('目标名、观测号、望远镜…', 'Target, obs ID, facility…')" />
            </div>

            <div class="image-field">
              <label class="field-label" for="img-target">{{ bi('目标名称', 'Target Name') }}</label>
              <div class="image-target-row">
                <input id="img-target" v-model.trim="query.target_name" maxlength="120" :placeholder="bi('例如 M45、NGC 752', 'e.g. M45, NGC 752')" />
                <button type="button" class="button-secondary catalog-mini-btn" :disabled="resolving" @click="resolveTargetCoords">
                  {{ resolving ? bi('解析中…', 'Resolving…') : bi('解析坐标', 'Resolve') }}
                </button>
              </div>
            </div>

            <div class="image-pos">
              <div class="image-field">
                <label class="field-label" for="img-ra">{{ bi('赤经 (°)', 'RA (deg)') }}</label>
                <input id="img-ra" v-model.trim="query.ra" inputmode="decimal" placeholder="0–360" />
              </div>
              <div class="image-field">
                <label class="field-label" for="img-dec">{{ bi('赤纬 (°)', 'Dec (deg)') }}</label>
                <input id="img-dec" v-model.trim="query.dec" inputmode="decimal" placeholder="-90–90" />
              </div>
              <div class="image-field">
                <label class="field-label" for="img-rad">{{ bi('半径 (°)', 'Radius (deg)') }}</label>
                <input id="img-rad" v-model.trim="query.radius" inputmode="decimal" />
              </div>
              <div class="image-field">
                <label class="field-label" for="img-match">{{ bi('空间匹配', 'Match') }}</label>
                <UiSelect id="img-match" v-model="query.match" :options="matchOptions" variant="compact" />
              </div>
            </div>

            <div class="image-pos">
              <div class="image-field">
                <label class="field-label" for="img-sort">{{ bi('排序字段', 'Sort By') }}</label>
                <UiSelect id="img-sort" v-model="query.sort" :options="sortOptions" variant="compact" />
              </div>
              <div class="image-field">
                <label class="field-label" for="img-order">{{ bi('排序方向', 'Order') }}</label>
                <UiSelect id="img-order" v-model="query.order" :options="orderOptions" variant="compact" />
              </div>
            </div>

            <label class="catalog-check-chip image-downloadable-chip">
              <input v-model="query.downloadable_only" type="checkbox" />
              <span>{{ bi('仅看可下载', 'Downloadable only') }}</span>
            </label>

            <div class="image-actions">
              <button type="submit" class="button-primary image-search-submit" :disabled="loading">
                {{ loading ? bi('检索中…', 'Searching…') : bi('检索图像', 'Search') }}
              </button>
              <button type="button" class="button-secondary" :disabled="loading" @click="reset">{{ bi('重置', 'Reset') }}</button>
            </div>
          </form>

          <section v-for="g in visibleGroups" :key="g.key" class="image-facet">
            <h3>{{ g.label }}</h3>
            <div class="image-facet-list">
              <label v-for="v in g.values" :key="v.value" class="image-check" :class="{ 'is-checked': isOn(g.param, v.value) }">
                <input type="checkbox" :checked="isOn(g.param, v.value)" @change="toggle(g.param, v.value)" />
                <span class="image-check-label">{{ v.value }}</span>
                <small v-if="v.count !== null" class="image-check-count">{{ v.count }}</small>
              </label>
            </div>
          </section>
        </div>
        <footer class="image-mobile-filter-footer">
          <button type="button" class="button-secondary" @click="reset">{{ bi('重置', 'Reset') }}</button>
          <button type="button" class="button-primary" :disabled="resolving" @click="applyFilters">{{ bi('应用筛选', 'Apply filters') }}</button>
        </footer>
        <footer class="workspace-account-footer"><WorkspaceAccountMenu /></footer>
      </aside>

      <main class="image-results" :inert="overlayOpen" :aria-busy="loading">
        <header class="workspace-pane-header image-pane-header">
          <div class="image-summary">
            <span class="catalog-section-icon is-accent" aria-hidden="true">
              <svg viewBox="0 0 24 24">
                <rect x="3" y="4" width="18" height="16" rx="2.5" />
                <circle cx="9" cy="10" r="1.8" />
                <path d="m21 15-4.5-4.5L7 20" />
              </svg>
            </span>
            <div>
              <div class="image-summary-title-row">
                <h1>{{ bi('天文图像库', 'Astronomical Image Library') }}</h1>
                <span v-if="result" class="ui-pill ui-pill-accent">{{ bi(`共 ${result.total} 张`, `${result.total} images`) }}</span>
                <span v-if="result?.truncated" class="ui-pill ui-pill-warning">{{ bi('结果已截断，请缩小条件', 'Truncated; narrow filters') }}</span>
                <span v-if="loading" class="ui-pill ui-pill-neutral">{{ bi('加载中…', 'Loading…') }}</span>
              </div>
              <p class="image-summary-sub">{{ bi('遵循 IVOA ObsCore 元数据规范，支持多波段分面检索、FITS 预览与按坐标/像素在线裁切。', 'IVOA ObsCore metadata archive with faceted filtering, FITS previews, and sky/pixel cutouts.') }}</p>
            </div>
          </div>
        </header>

        <div class="image-mobile-toolbar">
          <form class="image-mobile-search" role="search" @submit.prevent="search">
            <input v-model="query.q" type="search" enterkeyhint="search" maxlength="120" :aria-label="bi('搜索图像关键词', 'Search image keywords')" :placeholder="bi('搜索图像关键词', 'Search images')" />
            <button type="submit" :aria-label="bi('搜索', 'Search')">
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="5.5" /><path d="m15 15 4 4" /></svg>
            </button>
          </form>
          <button ref="filterToggle" type="button" class="image-mobile-filter-toggle" :aria-expanded="filtersOpen" aria-controls="image-filter-controls" @click="showFilters">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16M8 5v4m8 1v4m-6 1v4" /></svg>
            <span>{{ bi('筛选', 'Filters') }}</span>
            <span v-if="activeFilterCount" class="image-mobile-filter-count">{{ activeFilterCount }}</span>
          </button>
        </div>
        <div class="image-results-scroll">
          <div v-if="selected.length" class="ui-pill-list">
            <button class="button-primary" @click="saveImages(selected)">{{ bi('保存到项目', 'Save to project') }} · {{ selected.length }}</button>
            <button @click="selected = []">{{ bi('清空选择', 'Clear selection') }}</button>
          </div>
          <StatusNotice v-if="error && !filtersOpen" :title="bi('图像库操作未完成', 'Image Library Error')" :message="error" @dismiss="error = ''" />

          <div v-if="result && !result.items.length && !loading" class="ui-card image-empty-wrap">
            <p class="ui-empty-inline">{{ bi('没有符合当前条件的图像，请尝试放宽检索范围或重置筛选。', 'No images match the active filters. Try widening your search or resetting filters.') }}</p>
          </div>

          <div v-else class="image-grid">
            <article v-for="item in result?.items ?? []" :key="item.id" class="ui-card image-card" :class="{ 'is-selected': detail?.id === item.id }">
              <button type="button" class="image-thumb" :aria-label="bi(`查看 ${item.filename} 的详情`, `Inspect ${item.filename}`)" @click="openDetail(item, $event)">
                <img v-if="item.has_thumb" :src="thumbUrl(item.id)" :alt="item.target_name || item.filename" loading="lazy" />
                <span v-else class="image-no-thumb">{{ bi('无预览', 'No preview') }}</span>
                <span v-if="item.em_filter || item.em_band" class="image-thumb-badge">
                  {{ [item.em_band, item.em_filter].filter(Boolean).join(' · ') }}
                </span>
              </button>
              <div class="image-meta">
                <div class="image-meta-head">
                  <label class="image-selection">
                    <input v-model="selected" type="checkbox" :value="item.id" :aria-label="item.filename" :disabled="selected.length >= 100 && !selected.includes(item.id)" />
                  </label>
                  <button type="button" class="image-title-btn" @click="openDetail(item, $event)">
                    {{ item.target_name || item.filename }}
                  </button>
                </div>
                <small class="image-meta-line">{{ [item.facility_name, item.instrument_name].filter(Boolean).join(' · ') || '—' }}</small>
                <small class="image-meta-line image-meta-nums">
                  {{ num(item.t_exptime, 0) }} s · {{ date(item.obs_date).slice(0, 10) }} · {{ size(item.file_size) }}
                </small>
                <small v-if="item.distance_deg != null" class="image-meta-line image-meta-nums">
                  {{ bi('角距', 'Sep') }} {{ num(item.distance_deg, 4) }}°
                </small>
                <div class="image-row">
                  <span class="ui-pill" :class="rightsPillClass(item.data_rights)">{{ rights(item.data_rights) }}</span>
                  <div class="image-card-actions">
                    <button type="button" class="button-secondary catalog-mini-btn" @click="saveImages([item.id])">{{ bi('保存到项目', 'Save') }}</button>
                    <button type="button" class="button-secondary catalog-mini-btn" @click="openDetail(item, $event)">{{ bi('详情', 'Details') }}</button>
                    <button
                      type="button"
                      class="button-secondary catalog-mini-btn"
                      :disabled="!item.can_download"
                      :title="item.can_download ? '' : denied(item)"
                      @click="download(item)"
                    >
                      {{ bi('下载', 'Download') }}
                    </button>
                  </div>
                </div>
              </div>
            </article>
          </div>

          <nav v-if="result && result.pages > 1" class="pagination" :aria-label="bi('分页导航', 'Pagination')">
            <button type="button" class="button-secondary catalog-mini-btn" :disabled="loading || query.page <= 1" @click="go(-1)">{{ bi('上一页', 'Prev') }}</button>
            <span class="ui-pill ui-pill-neutral">{{ bi(`第 ${result.page} / ${result.pages} 页`, `Page ${result.page} / ${result.pages}`) }}</span>
            <button type="button" class="button-secondary catalog-mini-btn" :disabled="loading || query.page >= result.pages" @click="go(1)">{{ bi('下一页', 'Next') }}</button>
          </nav>
        </div>
      </main>
    </div>

    <Transition name="image-drawer">
      <aside v-if="detail || detailLoading" class="image-detail" :aria-label="bi('图像详情', 'Image details')">
      <header class="image-detail-head">
        <button ref="detailClose" type="button" class="image-mobile-back image-mobile-detail-back" :aria-label="bi('返回图像列表', 'Back to images')" @click="closeDetail()">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
        </button>

        <div class="image-detail-title">
          <h2>{{ detail?.target_name || detail?.filename || bi('加载中…', 'Loading…') }}</h2>
          <div v-if="detail" class="ui-pill-list">
            <span v-if="detail.obs_collection" class="ui-pill ui-pill-ads">{{ detail.obs_collection }}</span>
            <span v-if="detail.em_band || detail.em_filter" class="ui-pill ui-pill-gaia">{{ [detail.em_band, detail.em_filter].filter(Boolean).join(' · ') }}</span>
            <span class="ui-pill" :class="rightsPillClass(detail.data_rights)">{{ rights(detail.data_rights) }}</span>
          </div>
        </div>
        <button v-if="detail" type="button" class="button-secondary" @click="saveImages([detail.id])">{{ bi('保存到项目', 'Save to project') }}</button>
        <button type="button" class="catalog-modal-close" :aria-label="bi('关闭详情', 'Close details')" @click="closeDetail()">×</button>
      </header>

      <div v-if="detailLoading && !detail" class="image-detail-body">
        <p class="ui-empty-inline">{{ bi('正在加载图像元数据与预览…', 'Loading image metadata and preview…') }}</p>
      </div>

      <div v-else-if="detail" class="image-detail-body">
        <figure v-if="detail.has_preview" class="image-source-preview">
          <div class="image-preview-frame image-preview-source">
            <img :key="detail.id" class="image-preview" :src="previewUrl(detail.id)" :alt="detail.target_name || detail.filename" @load="previewLoaded = true" @error="previewLoaded = false" />
            <div
              v-if="selectableImage" class="cutout-selection-surface"
              @pointerdown="startSelection" @pointermove="moveSelection"
              @pointerup="finishSelection" @pointercancel="cancelSelection" @lostpointercapture="cancelSelection">
              <div v-if="cutOutline" class="cutout-outline" :style="cutOutline">
                <template v-if="selectionRect && (!drag || drag.resize)">
                  <button
                    v-for="corner in corners" :key="corner.id" type="button" class="cutout-corner"
                    :class="'cutout-corner--' + corner.id" :data-crop-corner="corner.id" data-tooltip=""
                    :aria-label="bi('调整裁切框' + corner.zh, 'Resize crop from ' + corner.en)"
                    :disabled="cutBusy" @keydown="nudgeCorner($event, corner.id)"></button>
                </template>
              </div>
            </div>
          </div>
          <figcaption v-if="cropOpen && cut.mode === 'sky' && boundsUrl && !boundsPending && !cutOutline" class="cutout-guide">
            {{ bi('无法定位裁切框，请检查输入坐标', 'Cutout could not be located; check the coordinates') }}
          </figcaption>
        </figure>

        <p v-if="cropOpen && selectableImage" class="image-mobile-crop-guide">{{ bi('在图像上拖出裁切范围，可拖动四角微调。', 'Drag on the image to select an area, then drag a corner to adjust.') }}</p>
        <div class="image-detail-actions">
          <button
            v-if="detail.can_download" type="button" class="button-secondary"
            :aria-expanded="cropOpen" aria-controls="image-cutout-panel" :disabled="cutBusy"
            :data-tooltip="bi('在预览图上拖出矩形范围，按天球坐标或像素坐标在线裁切出一小块天区。', 'Drag a rectangle on the preview to cut out a small sky region by sky or pixel coordinates.')"
            @click="toggleCrop">
            {{ cropOpen ? bi('退出裁切', 'Exit Crop') : bi('裁切', 'Crop') }}
          </button>
          <button
type="button" class="button-primary" :disabled="!detail.can_download"
            :data-tooltip="bi('FITS 是天文通用的数据存储格式，下载后可在 SAOImageDS9 等软件中打开。', 'FITS is the standard astronomy data format; open it in tools like SAOImageDS9.')"
            @click="download(detail)">
            {{ bi(`下载原始 FITS（${size(detail.file_size)}）`, `Download FITS (${size(detail.file_size)})`) }}
          </button>
        </div>
        <p v-if="!detail.can_download" class="image-denied-note">{{ denied(detail) }}</p>

        <section v-if="cropOpen && detail.can_download" id="image-cutout-panel" class="cutout-panel">
          <div class="cutout-head">
            <h3>{{ bi('在线 FITS 裁切', 'FITS Cutout') }}</h3>
            <div class="ui-segmented" role="group" :aria-label="bi('裁切坐标模式', 'Cutout coordinate mode')">
              <button
type="button" :aria-pressed="cut.mode === 'sky'" :disabled="detail.s_ra == null"
                :data-tooltip="bi('WCS 世界坐标系：用赤经（RA）与赤纬（Dec）定位天球上的目标。', 'WCS world coordinate system: locate targets by right ascension and declination.')"
                @click="cut.mode = 'sky'">
                {{ bi('天球坐标', 'Sky WCS') }}
              </button>
              <button
type="button" :aria-pressed="cut.mode === 'pixel'"
                :data-tooltip="bi('按图像像素行列范围直接裁切。', 'Cut out by image pixel row/column range.')"
                @click="cut.mode = 'pixel'">
                {{ bi('像素范围', 'Pixels') }}
              </button>
            </div>
          </div>

          <div v-if="cut.mode === 'sky'" class="cutout-fields cutout-fields-sky">
            <label><span>{{ bi('赤经 (°)', 'RA (deg)') }}</span><input v-model="cut.ra" inputmode="decimal" placeholder="0–360" /></label>
            <label><span>{{ bi('赤纬 (°)', 'Dec (deg)') }}</span><input v-model="cut.dec" inputmode="decimal" placeholder="-90–90" /></label>
            <label><span>{{ bi('视场 (°)', 'FoV (deg)') }}</span><input v-model="cut.fov_deg" inputmode="decimal" placeholder="0.05" /></label>
          </div>
          <div v-else class="cutout-fields">
            <label><span>{{ bi('起始 X', 'X Min') }}</span><input v-model="cut.x_min" inputmode="numeric" /></label>
            <label><span>{{ bi('起始 Y', 'Y Min') }}</span><input v-model="cut.y_min" inputmode="numeric" /></label>
            <label><span>{{ bi('结束 X', 'X Max') }}</span><input v-model="cut.x_max" inputmode="numeric" /></label>
            <label><span>{{ bi('结束 Y', 'Y Max') }}</span><input v-model="cut.y_max" inputmode="numeric" /></label>
          </div>

          <p v-if="cut.mode === 'pixel' && detail.s_xel1 && detail.s_xel2" class="cutout-dim-hint">
            {{ bi(`原始尺寸 ${detail.s_xel1} × ${detail.s_xel2} px`, `Full dimensions: ${detail.s_xel1} × ${detail.s_xel2} px`) }}
          </p>

          <div class="cutout-actions">
            <button type="button" class="button-secondary catalog-mini-btn" :disabled="cutBusy" @click="previewCutout">
              {{ cutBusy ? bi('裁切中…', 'Cropping…') : bi('预览裁切图', 'Preview Cutout') }}
            </button>
            <button type="button" class="button-primary catalog-mini-btn" :disabled="cutBusy" @click="saveCutout">
              {{ bi('下载裁切 FITS', 'Download Cutout FITS') }}
            </button>
          </div>
          <StatusNotice v-if="cutError" :title="bi('裁切失败', 'Cutout Failed')" :message="cutError" @dismiss="cutError = ''" />
          <figure v-if="cutPreview" ref="cutResult" class="cutout-result">
            <figcaption>{{ bi('裁切结果', 'Cutout result') }}</figcaption>
            <div class="image-preview-frame cutout-preview-frame">
              <img class="cutout-preview" :src="cutPreview" :alt="bi('裁切预览', 'Cutout preview')" @load="cutResult?.scrollIntoView({ block: 'nearest', behavior: 'instant' })" />
            </div>
          </figure>
        </section>

        <details class="catalog-disclosure image-metadata-disclosure" :open="!phoneLayout">
          <summary>{{ bi('观测元数据', 'Observation metadata') }}</summary>
          <dl class="image-kv-list">
            <div><dt>{{ bi('文件名', 'Filename') }}</dt><dd class="mono">{{ detail.filename }}</dd></div>
            <div><dt>{{ bi('图像集 / 观测号', 'Collection / Obs ID') }}</dt><dd>{{ detail.obs_collection || '—' }} / {{ detail.obs_id || '—' }}</dd></div>
            <div><dt>{{ bi('设施 / 仪器', 'Facility / Instrument') }}</dt><dd>{{ detail.facility_name || '—' }} / {{ detail.instrument_name || '—' }}</dd></div>
            <div><dt>{{ bi('中心坐标', 'Center WCS') }}</dt><dd class="mono">RA {{ num(detail.s_ra, 5) }}°, Dec {{ num(detail.s_dec, 5) }}°</dd></div>
            <div><dt>{{ bi('视场与分辨率', 'Field & Scale') }}</dt><dd class="mono">{{ num(detail.s_fov, 4) }}° · {{ detail.s_xel1 ?? '—' }} × {{ detail.s_xel2 ?? '—' }} px · {{ num(detail.s_pixel_scale, 2) }}″/px</dd></div>
            <div><dt>{{ bi('波段 / 滤光片', 'Band / Filter') }}</dt><dd>{{ detail.em_band || '—' }} / {{ detail.em_filter || '—' }}</dd></div>
            <div><dt>{{ bi('曝光时间', 'Exposure') }}</dt><dd class="mono">{{ num(detail.t_exptime, 1) }} s</dd></div>
            <div><dt>{{ bi('观测时间', 'Obs Date') }}</dt><dd class="mono">{{ date(detail.obs_date) }}</dd></div>
            <div><dt>{{ bi('大气条件', 'Atmosphere') }}</dt><dd class="mono">airmass {{ num(detail.airmass, 3) }} · seeing {{ num(detail.seeing, 2) }}″</dd></div>
            <div><dt>{{ bi('校准级别', 'Calib Level') }}</dt><dd>L{{ detail.calib_level ?? '—' }}</dd></div>
            <div>
              <dt>{{ bi('数据权限', 'Data Rights') }}</dt>
              <dd>{{ rights(detail.data_rights) }}<template v-if="detail.release_date"> · {{ bi('公开日期', 'Release') }} {{ date(detail.release_date).slice(0, 10) }}</template></dd>
            </div>
            <div><dt>SHA-256</dt><dd class="mono image-sha">{{ detail.sha256 || '—' }}</dd></div>
            <div v-if="detail.corners?.length">
              <dt>{{ bi('足迹角点', 'Footprint Corners') }}</dt>
              <dd><div v-for="(c, i) in detail.corners" :key="i" class="mono">{{ num(c[0], 5) }}°, {{ num(c[1], 5) }}°</div></dd>
            </div>
          </dl>
        </details>

        <details class="catalog-disclosure image-fits-disclosure">
          <summary>{{ bi(`FITS 头文件（${Object.keys(detail.fits_header).length} 项）`, `FITS Header (${Object.keys(detail.fits_header).length} cards)`) }}</summary>
          <div class="catalog-disclosure-body">
            <div class="image-fits-table-wrap">
              <table class="catalog-data-table image-fits-table">
                <tbody>
                  <tr v-for="[k, v] in Object.entries(detail.fits_header)" :key="k">
                    <th scope="row"><code>{{ k }}</code></th>
                    <td>{{ cell(v) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </details>
      </div>
    </aside>
    </Transition>
  </div>
</template>
