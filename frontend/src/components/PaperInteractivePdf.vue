<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import {
  AnnotationMode,
  GlobalWorkerOptions,
  getDocument,
  type PDFDocumentLoadingTask,
  type PDFDocumentProxy,
  type RenderTask,
} from 'pdfjs-dist/legacy/build/pdf.mjs'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'
import type { PaperSynctexBox } from '../api/papers'
import { useI18n } from '../stores/locale'

GlobalWorkerOptions.workerSrc = workerUrl

const props = defineProps<{
  file: Blob
  hasSynctex?: boolean
  defaultFitMode?: 'FitH' | 'Fit' | '100'
}>()

const emit = defineEmits<{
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
const currentPage = ref(1)
const pageInput = ref('1')
const fitMode = ref<'FitH' | 'Fit' | 'custom'>(
  props.defaultFitMode === 'Fit' ? 'Fit' : props.defaultFitMode === '100' ? 'custom' : 'FitH',
)
const customScale = ref(props.defaultFitMode === '100' ? 1.0 : 1.0)
const scrollerRef = ref<HTMLElement | null>(null)
const containerWidth = ref(640)
const containerHeight = ref(800)

// Active forward-jump highlight boxes (auto-clear after pulse)
const highlightState = ref<{ page: number; boxes: PaperSynctexBox[]; token: number } | null>(null)
let highlightTimer: ReturnType<typeof setTimeout> | undefined

// Per-page DOM refs & render tracking
const pageSlotRefs = new Map<number, HTMLElement>()
const canvasRefs = new Map<number, HTMLCanvasElement>()
const renderedScaleByPage = new Map<number, number>()
const activeRenders = new Map<number, RenderTask>()
const visiblePages = new Set<number>()
let resizeObserver: ResizeObserver | undefined
let intersectionObserver: IntersectionObserver | undefined
let loadTask: PDFDocumentLoadingTask | undefined
let pageUpdateFrame = 0
let pendingPageScrollTop: number | undefined

const pageCount = computed(() => pages.value.length)

function effectiveScale(metric: PageMetrics): number {
  const availW = Math.max(240, containerWidth.value - 32)
  const availH = Math.max(260, containerHeight.value - 32)
  if (fitMode.value === 'FitH') {
    return Math.min(2.6, Math.max(0.45, availW / metric.widthPt))
  }
  if (fitMode.value === 'Fit') {
    return Math.min(2.6, Math.max(0.4, Math.min(availW / metric.widthPt, availH / metric.heightPt)))
  }
  return Math.min(2.8, Math.max(0.4, customScale.value))
}

const displayZoomPercent = computed(() => {
  const first = pages.value[0]
  if (!first) return 100
  return Math.round(effectiveScale(first) * 100)
})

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

function cancelAllRenders() {
  for (const task of activeRenders.values()) {
    try { task.cancel() } catch { /* ignore */ }
  }
  activeRenders.clear()
  renderedScaleByPage.clear()
}

async function renderPage(pageNum: number) {
  const doc = pdfDoc.value
  const metric = pages.value[pageNum - 1]
  const canvas = canvasRefs.get(pageNum)
  if (!doc || !metric || !canvas) return

  const scale = effectiveScale(metric)
  const prevScale = renderedScaleByPage.get(pageNum)
  if (prevScale !== undefined && Math.abs(prevScale - scale) < 0.015) return

  const existing = activeRenders.get(pageNum)
  if (existing) {
    try { existing.cancel() } catch { /* ignore */ }
    await existing.promise.catch(() => undefined)
  }

  try {
    const page = await doc.getPage(pageNum)
    if (pdfDoc.value !== doc) return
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
    }
  } catch {
    /* Cancelled or disposed during scale change */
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
    targets.add(1)
    if (pageCount.value > 1) targets.add(2)
  }
  for (const p of targets) {
    void renderPage(p)
  }
}

function zoomIn() {
  const first = pages.value[0]
  const base = first ? effectiveScale(first) : customScale.value
  fitMode.value = 'custom'
  customScale.value = Math.min(2.6, Math.round((base + 0.15) * 100) / 100)
}

function zoomOut() {
  const first = pages.value[0]
  const base = first ? effectiveScale(first) : customScale.value
  fitMode.value = 'custom'
  customScale.value = Math.max(0.45, Math.round((base - 0.15) * 100) / 100)
}

function setFitWidth() {
  fitMode.value = 'FitH'
}

function setFitPage() {
  fitMode.value = 'Fit'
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
      const metrics: PageMetrics[] = []
      for (let i = 1; i <= doc.numPages; i++) {
        const page = await doc.getPage(i)
        const vp = page.getViewport({ scale: 1 })
        metrics.push({ pageNumber: i, widthPt: vp.width, heightPt: vp.height })
      }
      if (!alive) return
      pdfDoc.value = doc
      pages.value = metrics
      currentPage.value = Math.min(currentPage.value, metrics.length) || 1
      pageInput.value = String(currentPage.value)
      loading.value = false
      await nextTick()
      setupIntersectionObserver()
      renderVisibleWindow()
      schedulePageUpdate()
    } catch {
      if (alive) {
        loadError.value = true
        loading.value = false
      }
    }
  },
  { immediate: true },
)

watch([fitMode, customScale, containerWidth, containerHeight], () => {
  if (!pages.value.length) return
  renderedScaleByPage.clear()
  pendingPageScrollTop = undefined
  void nextTick(() => {
    renderVisibleWindow()
    schedulePageUpdate()
  })
})

onMounted(() => {
  if (scrollerRef.value) {
    containerWidth.value = Math.max(240, Math.floor(scrollerRef.value.clientWidth))
    containerHeight.value = Math.max(260, Math.floor(scrollerRef.value.clientHeight))
    resizeObserver = new ResizeObserver(([entry]) => {
      if (!entry) return
      const w = Math.max(240, Math.floor(entry.contentRect.width))
      const h = Math.max(260, Math.floor(entry.contentRect.height))
      if (Math.abs(w - containerWidth.value) >= 8 || Math.abs(h - containerHeight.value) >= 16) {
        containerWidth.value = w
        containerHeight.value = h
      }
      schedulePageUpdate()
    })
    resizeObserver.observe(scrollerRef.value)
  }
})

onBeforeUnmount(() => {
  if (highlightTimer) clearTimeout(highlightTimer)
  if (pageUpdateFrame) cancelAnimationFrame(pageUpdateFrame)
  resizeObserver?.disconnect()
  intersectionObserver?.disconnect()
  cancelAllRenders()
  if (loadTask) void loadTask.destroy().catch(() => undefined)
})

defineExpose({ highlightBoxes, scrollToPage })
</script>

<template>
  <div class="paper-ipdf-root">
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
      </div>

      <div class="ui-segmented paper-ipdf-fit" role="group" :aria-label="bi('页面适应', 'Page fit')">
        <button
          type="button"
          :aria-pressed="fitMode === 'FitH'"
          :title="bi('适合宽度', 'Fit width')"
          @click="setFitWidth"
        >
          {{ bi('适宽', 'Width') }}
        </button>
        <button
          type="button"
          :aria-pressed="fitMode === 'Fit'"
          :title="bi('适合整页', 'Fit page')"
          @click="setFitPage"
        >
          {{ bi('整页', 'Page') }}
        </button>
      </div>

      <span v-if="hasSynctex" class="paper-ipdf-sync-hint" :title="bi('双击 PDF 段落或 Ctrl/Cmd+单击反向跳回源码', 'Double-click or Ctrl/Cmd+click PDF to jump back to LaTeX source')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 11v5m0-8h.01" /></svg>
        <span class="paper-ipdf-sync-label">{{ bi('双击跳回源码', 'Double-click to source') }}</span>
      </span>
    </div>

    <div
      ref="scrollerRef"
      class="paper-ipdf-scroller"
      :aria-busy="loading"
      @scroll.passive="schedulePageUpdate"
      @scrollend="finishPageScroll"
    >
      <div v-if="loadError" class="ui-empty-inline">
        <p>{{ bi('内置 PDF 渲染未完成，可点击右上角在新窗口打开或下载原 PDF。', 'Built-in PDF rendering failed. Open in a new tab or download the PDF above.') }}</p>
      </div>
      <div v-else-if="loading" class="ui-empty-inline">
        <p class="thinking-shimmer-text">{{ bi('正在渲染多页 PDF…', 'Rendering PDF pages…') }}</p>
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
            width: `${Math.floor(m.widthPt * effectiveScale(m))}px`,
            height: `${Math.floor(m.heightPt * effectiveScale(m))}px`,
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
.paper-ipdf-btn svg,
.paper-ipdf-sync-hint svg {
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

.paper-ipdf-fit {
  flex: none;
  gap: 2px;
  padding: 2px;
}
.paper-ipdf-fit > button {
  min-height: 26px;
  padding: 0 6px;
  font-size: 12px;
  cursor: pointer;
}
.paper-ipdf-btn:focus-visible,
.paper-ipdf-fit > button:focus-visible {
  outline-offset: -2px;
}

input.paper-ipdf-page-input:focus {
  border-color: var(--accent);
}

.paper-ipdf-sync-hint {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font-size: 11px;
  color: var(--muted);
}

@container paper-ipdf (max-width: 470px) {
  .paper-ipdf-sync-label {
    display: none;
  }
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
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 14px 12px 24px;
  overscroll-behavior: contain;
}

.paper-ipdf-pages {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
}

.paper-ipdf-page-card {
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
