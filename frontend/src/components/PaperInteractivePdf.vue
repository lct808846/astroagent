<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import {
  AnnotationMode,
  TextLayer,
  GlobalWorkerOptions,
  getDocument,
  type PDFDocumentLoadingTask,
  type PDFDocumentProxy,
  type RenderTask,
} from 'pdfjs-dist/legacy/build/pdf.mjs'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'
import StatusNotice from './StatusNotice.vue'
import type { PaperSynctexBox } from '../api/papers'
import { usePaperSettings } from '../stores/paperSettings'
import { useI18n } from '../stores/locale'

GlobalWorkerOptions.workerSrc = workerUrl

const props = defineProps<{
  file: Blob
  hasSynctex?: boolean
  reading?: boolean
  initialPage?: number
}>()

const emit = defineEmits<{
  'page-change': [page: number]
  'page-count': [count: number]
  'text-ready': [page: number]
  'page-width': [width: number]
  'inverse-jump': [payload: { page: number; x: number; y: number }]
}>()

const { bi } = useI18n()

interface PageMetrics {
  pageNumber: number
  widthPt: number
  heightPt: number
}

const pdfDoc = shallowRef<PDFDocumentProxy>()
const pages = ref<PageMetrics[]>([])
const loading = ref(true)
const loadError = ref(false)
const renderError = ref('')
const currentPage = ref(props.initialPage || 1)
watch(currentPage, page => emit('page-change', page))
const pageInput = ref('1')
const { settings } = usePaperSettings()
const customScale = ref(settings.pdfZoom / 100)
watch(() => settings.pdfZoom, zoom => { if (!props.reading) customScale.value = zoom / 100 })
const scrollerRef = ref<HTMLElement | null>(null)
const fitWidth = ref(!!props.reading)
function fitPage() {
  const width = scrollerRef.value?.clientWidth
  const page = pages.value[currentPage.value - 1]
  if (!width || !page) return
  fitWidth.value = true
  customScale.value = Math.min(2.6, Math.max(.1, (width - 28) / page.widthPt))
}

// Active forward-jump highlight boxes (auto-clear after pulse)
const highlightState = ref<{ page: number; boxes: PaperSynctexBox[]; token: number } | null>(null)
let highlightTimer: ReturnType<typeof setTimeout> | undefined

// Per-page DOM refs & render tracking
const pageSlotRefs = new Map<number, HTMLElement>()
const canvasRefs = new Map<number, HTMLCanvasElement>()
const renderedScaleByPage = new Map<number, number>()
const renderRequests = new Map<number, { scale: number; done: Promise<void> }>()
const activeRenders = new Map<number, RenderTask>()
const visiblePages = new Set<number>()
let resizeObserver: ResizeObserver | undefined
let fitResizeTimer: ReturnType<typeof setTimeout> | undefined
let intersectionObserver: IntersectionObserver | undefined
let loadTask: PDFDocumentLoadingTask | undefined
let pageUpdateFrame = 0
let pendingPageScrollTop: number | undefined
let pendingHighlight: { page: number; boxes: PaperSynctexBox[] } | null = null

const pageCount = computed(() => pages.value.length)

const displayZoomPercent = computed(() => Math.round(customScale.value * 100))

function setPageSlotRef(pageNum: number, el: unknown) {
  if (el instanceof HTMLElement) {
    pageSlotRefs.set(pageNum, el)
    intersectionObserver?.observe(el)
  } else {
    const prev = pageSlotRefs.get(pageNum)
    if (prev) intersectionObserver?.unobserve(prev)
    pageSlotRefs.delete(pageNum)
  }
}

function setCanvasRef(pageNum: number, el: unknown) {
  if (el instanceof HTMLCanvasElement) {
    canvasRefs.set(pageNum, el)
  } else {
    canvasRefs.delete(pageNum)
  }
}

// Keep text selectable only in the library, with the same lifetime as its canvas.
const textLayers = new Map<number, TextLayer>()
function clearText(page: number) {
  textLayers.get(page)?.cancel()
  textLayers.delete(page)
  pageSlotRefs.get(page)?.querySelector('.pdf-text')?.replaceChildren()
}

function cancelAllRenders() {
  for (const page of textLayers.keys()) clearText(page)
  renderRequests.clear()
  for (const task of activeRenders.values()) {
    try { task.cancel() } catch { /* ignore */ }
  }
  activeRenders.clear()
  renderedScaleByPage.clear()
}

function renderPage(pageNum: number): Promise<void> {
  const scale = customScale.value
  const pending = renderRequests.get(pageNum)
  if (pending?.scale === scale) return pending.done
  const valid = () => renderRequests.get(pageNum)?.done === done && customScale.value === scale
  const done: Promise<void> = paintPage(pageNum, valid).finally(() => {
    if (renderRequests.get(pageNum)?.done === done) renderRequests.delete(pageNum)
  })
  renderRequests.set(pageNum, { scale, done })
  return done
}

async function paintPage(pageNum: number, valid: () => boolean) {
  const doc = pdfDoc.value
  const metric = pages.value[pageNum - 1]
  const canvas = canvasRefs.get(pageNum)
  if (!doc || !metric || !canvas) return

  const scale = customScale.value
  const prevScale = renderedScaleByPage.get(pageNum)
  if (prevScale !== undefined && Math.abs(prevScale - scale) < 0.015) return

  const existing = activeRenders.get(pageNum)
  if (existing) {
    try { existing.cancel() } catch { /* ignore */ }
    await existing.promise.catch(() => undefined)
  }

  try {
    const page = await doc.getPage(pageNum)
    if (pdfDoc.value !== doc || !valid() || canvasRefs.get(pageNum) !== canvas) return
    const natural = page.getViewport({ scale: 1 })
    if (metric.widthPt !== natural.width || metric.heightPt !== natural.height) {
      const scroller = scrollerRef.value
      const anchor = pageSlotRefs.get(currentPage.value)
      const beforeTop = anchor?.getBoundingClientRect().top
      metric.widthPt = natural.width
      metric.heightPt = natural.height
      if (scroller && anchor && beforeTop !== undefined && pendingPageScrollTop === undefined) {
        await nextTick()
        if (pdfDoc.value === doc && scrollerRef.value === scroller && anchor.isConnected) {
          scroller.scrollTop += anchor.getBoundingClientRect().top - beforeTop
        }
      }
    }
    if (!valid()) return
    if (props.reading) clearText(pageNum)
    const viewport = page.getViewport({ scale })
    const dpr = Math.min(
      window.devicePixelRatio || 1,
      2,
      Math.sqrt(5_000_000 / Math.max(1, viewport.width * viewport.height)),
    )
    canvas.width = Math.max(1, Math.floor(viewport.width * dpr))
    canvas.height = Math.max(1, Math.floor(viewport.height * dpr))
    canvas.style.width = `${Math.floor(viewport.width)}px`
    canvas.style.height = `${Math.floor(viewport.height)}px`
    const task = page.render({
      canvas,
      viewport,
      transform: [dpr, 0, 0, dpr, 0, 0],
      annotationMode: AnnotationMode.DISABLE,
      background: '#ffffff',
    })
    activeRenders.set(pageNum, task)
    await task.promise
    if (activeRenders.get(pageNum) === task) {
      activeRenders.delete(pageNum)
      renderedScaleByPage.set(pageNum, scale)
      const container = pageSlotRefs.get(pageNum)?.querySelector<HTMLElement>('.pdf-text')
      if (props.reading && valid() && container) {
        container.style.setProperty('--total-scale-factor', String(scale * page.userUnit))
        const layer = new TextLayer({ textContentSource: page.streamTextContent(), container, viewport })
        textLayers.set(pageNum, layer)
        void layer.render().then(() => {
          if (textLayers.get(pageNum) === layer) emit('text-ready', pageNum)
        }).catch(() => { /* Canvas remains readable without text. */ })
      }
    }
  } catch {
    if (props.reading && valid() && pdfDoc.value === doc) {
      activeRenders.delete(pageNum)
      renderError.value = bi('无法显示第 ' + pageNum + ' 页', 'Could not display page ' + pageNum)
    }
  }
}

function renderVisibleWindow() {
  const targets = new Set<number>()
  for (const p of visiblePages) {
    targets.add(p)
    if (p > 1) targets.add(p - 1)
    if (p < pageCount.value) targets.add(p + 1)
  }
  if (!targets.size && pageCount.value > 0) {
    targets.add(currentPage.value)
    if (currentPage.value < pageCount.value) targets.add(currentPage.value + 1)
  }
  // Keep a one-page margin beyond the preloaded window to avoid churn at boundaries.
  const keep = new Set(targets)
  keep.add(currentPage.value)
  for (const p of targets) { keep.add(p - 1); keep.add(p + 1) }
  for (const p of new Set([...renderRequests.keys(), ...activeRenders.keys(), ...renderedScaleByPage.keys()])) {
    if (keep.has(p)) continue
    renderRequests.delete(p)
    activeRenders.get(p)?.cancel()
    activeRenders.delete(p)
    renderedScaleByPage.delete(p)
    if (props.reading) clearText(p)
    const canvas = canvasRefs.get(p)
    if (canvas) { canvas.width = 0; canvas.height = 0 }
  }
  for (const p of targets) {
    void renderPage(p)
  }
}

function zoomIn() {
  fitWidth.value = false
  customScale.value = Math.min(2.6, Math.round((customScale.value + 0.15) * 100) / 100)
}

function zoomOut() {
  fitWidth.value = false
  customScale.value = Math.max(props.reading ? .1 : .45, Math.round((customScale.value - 0.15) * 100) / 100)
}

function scrollPreviewTo(scroller: HTMLElement, top: number, behavior: 'auto' | 'smooth') {
  if (pageUpdateFrame) cancelAnimationFrame(pageUpdateFrame)
  pageUpdateFrame = 0
  const target = Math.max(0, Math.min(top, scroller.scrollHeight - scroller.clientHeight))
  pendingPageScrollTop = 'onscrollend' in scroller && Math.abs(scroller.scrollTop - target) > 1
    ? target
    : undefined
  scroller.scrollTo({ top: target, behavior })
}

function scrollToPage(pageNum: number, smooth = true) {
  const clamped = Math.max(1, Math.min(pageCount.value || 1, Math.floor(pageNum)))
  currentPage.value = clamped
  pageInput.value = String(clamped)
  const scroller = scrollerRef.value
  const slot = pageSlotRefs.get(clamped)
  if (scroller && slot) {
    const top = scroller.scrollTop + slot.getBoundingClientRect().top - scroller.getBoundingClientRect().top
    scrollPreviewTo(scroller, top, smooth ? 'smooth' : 'auto')
  }
  void renderPage(clamped)
}

function onPageInputCommit() {
  const parsed = Number.parseInt(pageInput.value, 10)
  if (!Number.isNaN(parsed) && parsed >= 1 && parsed <= pageCount.value) {
    scrollToPage(parsed, true)
  } else {
    pageInput.value = String(currentPage.value)
  }
}

function emitInverseAtEvent(pageNum: number, event: MouseEvent) {
  if (!props.hasSynctex) return
  const metric = pages.value[pageNum - 1]
  const target = event.currentTarget as HTMLElement | null
  if (!metric || !target) return
  const rect = target.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return
  const relX = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width))
  const relY = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))
  emit('inverse-jump', {
    page: pageNum,
    x: relX * metric.widthPt,
    y: relY * metric.heightPt,
  })
}

function onPageClick(pageNum: number, event: MouseEvent) {
  if ((event.ctrlKey || event.metaKey) && props.hasSynctex) {
    event.preventDefault()
    emitInverseAtEvent(pageNum, event)
  }
}

function onPageDblClick(pageNum: number, event: MouseEvent) {
  if (!props.hasSynctex) return
  event.preventDefault()
  emitInverseAtEvent(pageNum, event)
}

async function highlightBoxes(pageNum: number, boxes: PaperSynctexBox[]) {
  if (!pageNum || !boxes.length) return
  if (loading.value || !pageCount.value) {
    pendingHighlight = { page: pageNum, boxes }
    return
  }
  pendingHighlight = null
  const clamped = Math.max(1, Math.min(pageCount.value || pageNum, pageNum))
  currentPage.value = clamped
  pageInput.value = String(clamped)
  const token = Date.now()
  highlightState.value = { page: clamped, boxes, token }
  if (highlightTimer) clearTimeout(highlightTimer)
  highlightTimer = setTimeout(() => {
    if (highlightState.value?.token === token) highlightState.value = null
  }, 3400)

  await nextTick()
  await renderPage(clamped)
  await nextTick()
  const scroller = scrollerRef.value
  const slot = pageSlotRefs.get(clamped)
  if (scroller && slot) {
    const primary = boxes[0]!
    const rect = slot.getBoundingClientRect()
    const slotTop = scroller.scrollTop + rect.top - scroller.getBoundingClientRect().top
    const targetY = slotTop + primary.y_ratio * rect.height - scroller.clientHeight * 0.35
    scrollPreviewTo(scroller, targetY, 'smooth')
  }
}

function schedulePageUpdate() {
  if (pageUpdateFrame || pendingPageScrollTop !== undefined || loading.value) return
  pageUpdateFrame = requestAnimationFrame(() => {
    pageUpdateFrame = 0
    const scroller = scrollerRef.value
    if (!scroller?.clientHeight) return
    const viewportTop = scroller.getBoundingClientRect().top + scroller.clientTop
    const viewportBottom = viewportTop + scroller.clientHeight

    // Skip pages above the actual viewport, then compare only the pages on screen.
    let first = 1
    let end = pageCount.value + 1
    while (first < end) {
      const middle = Math.floor((first + end) / 2)
      const rect = pageSlotRefs.get(middle)?.getBoundingClientRect()
      if (!rect) return
      if (rect.bottom <= viewportTop) first = middle + 1
      else end = middle
    }

    let bestPage = currentPage.value
    let bestHeight = 0
    for (let page = first; page <= pageCount.value; page++) {
      const rect = pageSlotRefs.get(page)?.getBoundingClientRect()
      if (!rect || rect.top >= viewportBottom) break
      const visibleHeight = Math.min(rect.bottom, viewportBottom) - Math.max(rect.top, viewportTop)
      if (visibleHeight > bestHeight) {
        bestHeight = visibleHeight
        bestPage = page
      }
    }
    if (bestPage !== currentPage.value) {
      currentPage.value = bestPage
      pageInput.value = String(bestPage)
    }
  })
}

function finishPageScroll() {
  if (pendingPageScrollTop === undefined) return
  const target = pendingPageScrollTop
  pendingPageScrollTop = undefined
  const scroller = scrollerRef.value
  if (scroller && Math.abs(scroller.scrollTop - target) > 1) schedulePageUpdate()
}

function setupIntersectionObserver() {
  intersectionObserver?.disconnect()
  if (!scrollerRef.value) return
  intersectionObserver = new IntersectionObserver(
    entries => {
      for (const entry of entries) {
        const p = Number((entry.target as HTMLElement).dataset.page || 0)
        if (!p) continue
        if (entry.isIntersecting) {
          visiblePages.add(p)
        } else {
          visiblePages.delete(p)
        }
      }
      renderVisibleWindow()
    },
    {
      root: scrollerRef.value,
      rootMargin: '220px 0px',
      threshold: [0.05, 0.25, 0.5, 0.75],
    },
  )
  for (const el of pageSlotRefs.values()) {
    intersectionObserver.observe(el)
  }
}

watch(
  () => props.file,
  async (blob, _, onCleanup) => {
    let alive = true
    onCleanup(() => {
      alive = false
      intersectionObserver?.disconnect()
      intersectionObserver = undefined
      cancelAllRenders()
      if (loadTask) {
        void loadTask.destroy().catch(() => undefined)
        loadTask = undefined
      }
    })
    cancelAllRenders()
    pdfDoc.value = undefined
    pages.value = []
    visiblePages.clear()
    pendingPageScrollTop = undefined
    loadError.value = false
    loading.value = true

    try {
      const data = await blob.arrayBuffer()
      if (!alive) return
      loadTask = getDocument({ data, useWasm: false, useSystemFonts: true })
      const doc = await loadTask.promise
      if (!alive) return
      const target = Math.max(1, Math.min(currentPage.value, doc.numPages))
      const initial = await doc.getPage(target)
      if (!alive) return
      const viewport = initial.getViewport({ scale: 1 })
      let widest = Math.ceil(viewport.width)
      pdfDoc.value = doc
      pages.value = Array.from({ length: doc.numPages }, (_, index) => ({
        pageNumber: index + 1, widthPt: viewport.width, heightPt: viewport.height,
      }))
      emit('page-count', doc.numPages)
      emit('page-width', widest)
      currentPage.value = target
      pageInput.value = String(target)
      if (fitWidth.value) fitPage()
      loading.value = false
      await nextTick()
      if (!alive) return
      scrollToPage(target, false)
      setupIntersectionObserver()
      await renderPage(target)
      if (!alive) return
      schedulePageUpdate()
      if (pendingHighlight) {
        const queued = pendingHighlight
        pendingHighlight = null
        void highlightBoxes(queued.page, queued.boxes)
      }

      // The library may contain long books. Measure their pages on demand.
      if (props.reading) return

      // Fill in mixed page sizes after first paint, keeping the visible page anchored.
      for (let start = 1; start <= doc.numPages && alive; start += 8) {
        await new Promise(resolve => setTimeout(resolve, 16))
        if (!alive) return
        const batch: PageMetrics[] = []
        for (let i = start; i < start + 8 && i <= doc.numPages; i++) {
          if (i === target) continue
          const page = await doc.getPage(i).catch(() => null)
          if (!alive) return
          if (!page) continue
          const vp = page.getViewport({ scale: 1 })
          widest = Math.max(widest, Math.ceil(vp.width))
          const previous = pages.value[i - 1]
          if (previous && (previous.widthPt !== vp.width || previous.heightPt !== vp.height)) {
            batch.push({ pageNumber: i, widthPt: vp.width, heightPt: vp.height })
          }
        }
        if (!batch.length) continue
        const anchor = pageSlotRefs.get(currentPage.value)
        const before = anchor?.getBoundingClientRect().top
        for (const metric of batch) pages.value[metric.pageNumber - 1] = metric
        await nextTick()
        if (!alive) return
        if (anchor && before !== undefined && scrollerRef.value && pendingPageScrollTop === undefined) {
          scrollerRef.value.scrollTop += anchor.getBoundingClientRect().top - before
        }
      }
      if (alive && widest > Math.ceil(viewport.width)) emit('page-width', widest)
    } catch {
      if (alive) {
        loadError.value = true
        loading.value = false
      }
    }
  },
  { immediate: true },
)

watch(customScale, (nextScale, prevScale) => {
  if (!pages.value.length) return
  const scroller = scrollerRef.value
  const anchor = pageSlotRefs.get(currentPage.value)
  let relOffset = 0
  if (scroller && anchor && prevScale && prevScale > 0) {
    const sRect = scroller.getBoundingClientRect()
    const aRect = anchor.getBoundingClientRect()
    relOffset = aRect.height > 0 ? Math.max(0, Math.min(1, (sRect.top - aRect.top) / aRect.height)) : 0
  }
  if (pageUpdateFrame) cancelAnimationFrame(pageUpdateFrame)
  pageUpdateFrame = 0
  renderedScaleByPage.clear()
  pendingPageScrollTop = undefined
  void nextTick(() => {
    if (scroller && anchor && anchor.isConnected) {
      const sRect = scroller.getBoundingClientRect()
      const aRect = anchor.getBoundingClientRect()
      const targetTop = scroller.scrollTop + (aRect.top - sRect.top) + relOffset * aRect.height
      scroller.scrollTo({ top: targetTop, behavior: 'instant' })
    }
    renderVisibleWindow()
    schedulePageUpdate()
  })
})

onMounted(() => {
  if (scrollerRef.value) {
    resizeObserver = new ResizeObserver(() => {
      // While reading panes animate between widths, preserve the rendered PDF;
      // fit it only after resizing settles to avoid cancelling renders every frame.
      if (fitResizeTimer) clearTimeout(fitResizeTimer)
      if (fitWidth.value) {
        if (props.reading) fitResizeTimer = setTimeout(() => { if (fitWidth.value) fitPage() }, 90)
        else fitPage()
      }
      schedulePageUpdate()
    })
    resizeObserver.observe(scrollerRef.value)
  }
})

onBeforeUnmount(() => {
  if (highlightTimer) clearTimeout(highlightTimer)
  if (pageUpdateFrame) cancelAnimationFrame(pageUpdateFrame)
  if (fitResizeTimer) clearTimeout(fitResizeTimer)
  resizeObserver?.disconnect()
  intersectionObserver?.disconnect()
  cancelAllRenders()
  if (loadTask) void loadTask.destroy().catch(() => undefined)
})

// Notes can refer to different attachments. Verify the excerpt against the
// current file before navigating instead of relying on the page number alone.
async function findExcerpt(pageNumber: number, text: string) {
  const doc = pdfDoc.value
  if (!doc || pageNumber < 1 || pageNumber > doc.numPages) return false
  const normalize = (value: string) => value.normalize('NFKC').replace(/\s/g, '')
  try {
    const page = await doc.getPage(pageNumber)
    const content = await page.getTextContent()
    const pageText = normalize(content.items.map(item => 'str' in item ? item.str : '').join(''))
    const needle = normalize(text)
    if (!needle || !pageText.includes(needle) || pdfDoc.value !== doc) return false
    scrollToPage(pageNumber, false)
    return true
  } catch {
    return false
  }
}

defineExpose({ highlightBoxes, scrollToPage, findExcerpt, getPage: (n: number) => pdfDoc.value?.getPage(n) })
</script>

<template>
  <div class="paper-ipdf-root">
    <StatusNotice v-if="renderError" v-model:message="renderError" />
    <div v-if="pageCount > 0" class="paper-ipdf-toolbar" role="toolbar" :aria-label="bi('PDF 缩放与分页控制', 'PDF zoom and page controls')">
      <div class="paper-ipdf-group" role="group" :aria-label="bi('翻页', 'Page navigation')">
        <button
          type="button"
          class="paper-ipdf-btn"
          :disabled="currentPage <= 1"
          :title="bi('上一页', 'Previous page')"
          :aria-label="bi('上一页', 'Previous page')"
          @click="scrollToPage(currentPage - 1)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 6-6 6 6 6" /></svg>
        </button>
        <div class="paper-ipdf-page-box">
          <input
            v-model="pageInput"
            type="text"
            inputmode="numeric"
            class="paper-ipdf-page-input"
            :aria-label="bi('当前页码', 'Current page')"
            @keydown.enter="onPageInputCommit"
            @blur="onPageInputCommit"
          />
          <span class="paper-ipdf-page-total">/ {{ pageCount }}</span>
        </div>
        <button
          type="button"
          class="paper-ipdf-btn"
          :disabled="currentPage >= pageCount"
          :title="bi('下一页', 'Next page')"
          :aria-label="bi('下一页', 'Next page')"
          @click="scrollToPage(currentPage + 1)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
        </button>
      </div>

      <div class="paper-ipdf-group paper-ipdf-zoom" role="group" :aria-label="bi('缩放', 'Zoom')">
        <button type="button" class="paper-ipdf-btn" :title="bi('缩小', 'Zoom out')" :aria-label="bi('缩小', 'Zoom out')" @click="zoomOut">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14" /></svg>
        </button>
        <span class="paper-ipdf-zoom-val">{{ displayZoomPercent }}%</span>
        <button type="button" class="paper-ipdf-btn" :title="bi('放大', 'Zoom in')" :aria-label="bi('放大', 'Zoom in')" @click="zoomIn">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-7-7v14" /></svg>
        </button>
        <button v-if="reading" type="button" class="paper-ipdf-btn fit-page" :aria-pressed="fitWidth" :title="bi('适宽', 'Fit width')" :aria-label="bi('适宽', 'Fit width')" @click="fitPage">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 5v14M21 5v14M6 12h12m-9-3-3 3 3 3m6-6 3 3-3 3" /></svg>
        </button>
      </div>
    </div>

    <div
      ref="scrollerRef"
      :tabindex="reading ? 0 : undefined"
      class="paper-ipdf-scroller"
      :aria-busy="loading"
      @scroll.passive="schedulePageUpdate"
      @scrollend="finishPageScroll"
    >
      <StatusNotice v-if="loadError && reading" :message="bi('无法打开 PDF，请检查文件', 'Unable to open this PDF')" />
      <div v-else-if="loadError" class="ui-empty-inline">
        <p>{{ bi('内置 PDF 渲染未完成，可点击右上角在新窗口打开或下载原 PDF。', 'Built-in PDF rendering failed. Open in a new tab or download the PDF above.') }}</p>
      </div>
      <div v-else-if="loading" class="ui-empty-inline">
        <p class="thinking-shimmer-text">{{ bi('正在加载 PDF', 'Rendering PDF pages…') }}</p>
      </div>
      <div v-else class="paper-ipdf-pages">
        <div
          v-for="m in pages"
          :key="m.pageNumber"
          :ref="el => setPageSlotRef(m.pageNumber, el)"
          :data-page="m.pageNumber"
          class="paper-ipdf-page-card"
          :class="{ 'is-synctex-ready': hasSynctex }"
          :style="{
            width: `${Math.floor(m.widthPt * customScale)}px`,
            height: `${Math.floor(m.heightPt * customScale)}px`,
          }"
          @click="onPageClick(m.pageNumber, $event)"
          @dblclick="onPageDblClick(m.pageNumber, $event)"
        >
          <canvas
            :ref="el => setCanvasRef(m.pageNumber, el)"
            class="paper-ipdf-canvas"
            role="img"
            :aria-label="bi(`PDF 第 ${m.pageNumber} 页`, `PDF page ${m.pageNumber}`)"
          />
          <div v-if="reading" class="pdf-text" />
          <slot name="overlay" :page="m.pageNumber" />
          <template v-if="highlightState && highlightState.page === m.pageNumber">
            <div
              v-for="(box, bIdx) in highlightState.boxes"
              :key="`${highlightState.token}-${bIdx}`"
              class="paper-synctex-highlight"
              :style="{
                left: `${box.x_ratio * 100}%`,
                top: `${box.y_ratio * 100}%`,
                width: `${box.w_ratio * 100}%`,
                height: `${box.h_ratio * 100}%`,
              }"
              aria-hidden="true"
            />
          </template>
          <span class="paper-ipdf-page-badge">{{ m.pageNumber }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.paper-ipdf-root {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  min-width: 0;
  background: var(--surface-subtle);
  container: paper-ipdf / inline-size;
}

.paper-ipdf-toolbar {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-1) var(--space-2);
  padding: var(--space-1) var(--space-2);
  border-bottom: 1px solid var(--line);
  background: var(--surface-card);
  flex-wrap: wrap;
}

.paper-ipdf-group {
  display: inline-flex;
  align-items: center;
  flex: none;
}

.paper-ipdf-zoom {
  position: relative;
  padding-inline-start: var(--space-2);
}
.paper-ipdf-zoom::before {
  content: '';
  position: absolute;
  inset-block: 5px;
  inset-inline-start: 0;
  border-inline-start: 1px solid var(--line);
}

.paper-ipdf-btn {
  inline-size: 28px;
  block-size: 28px;
  min-height: 0;
  padding: 0;
  display: inline-grid;
  place-items: center;
  border: 0;
  border-radius: var(--radius-control);
  background: transparent;
  box-shadow: none;
  color: var(--muted);
  cursor: pointer;
}
.paper-ipdf-btn:hover:not(:disabled) {
  background: var(--surface-tint);
  box-shadow: none;
  color: var(--ink);
  transform: none;
}
.paper-ipdf-btn:disabled {
  cursor: not-allowed;
}
.paper-ipdf-btn svg {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.paper-ipdf-page-box {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding-inline: 2px;
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

input.paper-ipdf-page-input {
  inline-size: 34px;
  block-size: 26px;
  min-height: 0;
  padding: 0 2px;
  text-align: center;
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: inherit;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
  box-shadow: none;
}

.paper-ipdf-zoom-val {
  min-inline-size: 38px;
  text-align: center;
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
}

.paper-ipdf-btn:focus-visible {
  outline-offset: -2px;
}

input.paper-ipdf-page-input:focus {
  border-color: var(--accent);
}

@container paper-ipdf (max-width: 340px) {
  .paper-ipdf-toolbar {
    gap: var(--space-1);
    padding-inline: var(--space-1);
  }

  .paper-ipdf-zoom {
    padding-inline-start: var(--space-1);
  }

  .paper-ipdf-btn {
    inline-size: 24px;
  }

  input.paper-ipdf-page-input {
    inline-size: 30px;
  }
}

.paper-ipdf-scroller {
  overflow-anchor: none;
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 14px 12px 24px;
  overscroll-behavior: contain;
}

.paper-ipdf-pages {
  display: flex;
  flex-direction: column;
  align-items: safe center;
  gap: 14px;
}

/* Page anchors must have their final geometry on the next Vue tick.
   Even a shortened global transition otherwise yields the old page height. */
.paper-ipdf-page-card, .paper-ipdf-canvas { transition-property: none !important }
.paper-ipdf-page-card {
  box-sizing: content-box;
  position: relative;
  background: #ffffff;
  border-radius: 6px;
  box-shadow: var(--shadow-card);
  border: 1px solid var(--line);
  overflow: hidden;
  flex-shrink: 0;
}
.paper-ipdf-page-card.is-synctex-ready {
  cursor: crosshair;
}

.paper-ipdf-canvas {
  display: block;
  user-select: none;
}

.fit-page { margin-inline-start: 2px }
.fit-page[aria-pressed=true], .fit-page[aria-pressed=true]:hover:not(:disabled) { color: var(--accent); background: var(--accent-soft); box-shadow: none; transform: none }
.pdf-text {
  position: absolute;
  inset: 0;
  overflow: clip;
  line-height: 1;
  text-align: initial;
  letter-spacing: normal;
  word-spacing: normal;
  text-size-adjust: none;
  -webkit-text-size-adjust: none;
  transform-origin: 0 0;
  --min-font-size: 1;
  --scale-round-x: 1px;
  --scale-round-y: 1px;
}
.pdf-text[data-main-rotation="90"] { transform: rotate(90deg) translateY(-100%) }
.pdf-text[data-main-rotation="180"] { transform: rotate(180deg) translate(-100%, -100%) }
.pdf-text[data-main-rotation="270"] { transform: rotate(270deg) translateX(-100%) }
.pdf-text :deep(:is(span, br)) {
  position: absolute;
  color: transparent;
  white-space: pre;
  cursor: text;
  user-select: text;
  -webkit-user-select: text;
  transform-origin: 0 0;
  font-size: calc(var(--total-scale-factor) * var(--min-font-size) * var(--font-height, 0px));
  transform: rotate(var(--rotate, 0deg)) scaleX(var(--scale-x, 1)) scale(calc(1 / var(--min-font-size)));
}
.pdf-text :deep(span::selection) { background: rgb(48 140 220 / 30%); color: transparent }

.paper-ipdf-page-badge {
  position: absolute;
  right: 8px;
  bottom: 6px;
  padding: 1px 7px;
  border-radius: 999px;
  background: rgb(16 32 28 / 68%);
  color: #ffffff;
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
  pointer-events: none;
  user-select: none;
  opacity: 0.72;
}

.paper-synctex-highlight {
  position: absolute;
  border-radius: 4px;
  background: color-mix(in srgb, var(--accent) 22%, transparent);
  border: 1.5px solid var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent);
  pointer-events: none;
  animation: sf-synctex-pulse 3.2s var(--ease-out) forwards;
}

@keyframes sf-synctex-pulse {
  0% {
    opacity: 0;
    transform: scale(0.98);
  }
  12% {
    opacity: 1;
    transform: scale(1);
  }
  75% {
    opacity: 0.92;
  }
  100% {
    opacity: 0;
  }
}

@media (prefers-reduced-motion: reduce) {
  .paper-synctex-highlight {
    animation: none;
    opacity: 0.85;
  }
}
:global([data-motion='reduced']) .paper-synctex-highlight {
  animation: none;
  opacity: 0.85;
}
</style>
