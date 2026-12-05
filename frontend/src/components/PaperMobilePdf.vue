<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { AnnotationMode, GlobalWorkerOptions, getDocument, type PDFDocumentProxy, type PDFDocumentLoadingTask, type RenderTask } from 'pdfjs-dist/legacy/build/pdf.mjs'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'
import { useI18n } from '../stores/locale'

const props = defineProps<{ file: Blob }>()
const { bi } = useI18n()
GlobalWorkerOptions.workerSrc = workerUrl

const pdf = shallowRef<PDFDocumentProxy>()
const pageNumber = ref(1)
const pageCount = ref(0)
const zoomed = ref(false)
const error = ref(false)
const loading = ref(true)
const width = ref(0)
const scroller = ref<HTMLElement | null>(null)
const canvas = ref<HTMLCanvasElement | null>(null)
let resize: ResizeObserver | undefined
let render: RenderTask | undefined

watch(() => props.file, async (file, _, onCleanup) => {
  let alive = true
  let current: PDFDocumentLoadingTask | undefined
  onCleanup(() => {
    alive = false
    render?.cancel()
    if (current) void current.destroy().catch(() => undefined)
  })
  pdf.value = undefined
  pageNumber.value = 1
  pageCount.value = 0
  error.value = false
  loading.value = true
  try {
    const data = await file.arrayBuffer()
    if (!alive) return
    // Render bytes already fetched by the authenticated preview endpoint.
    // This canvas viewer does not run annotations, actions or document scripts.
    current = getDocument({ data, useWasm: false, useSystemFonts: true })
    const document = await current.promise
    if (!alive) return
    pageCount.value = document.numPages
    pdf.value = document
  } catch {
    if (alive) {
      error.value = true
      loading.value = false
    }
  }
}, { immediate: true })

watch([pdf, pageNumber, zoomed, width], async ([document, number, enlarged, available], _, onCleanup) => {
  if (!document || available < 1) return
  let alive = true
  let current: RenderTask | undefined
  onCleanup(() => {
    alive = false
    current?.cancel()
  })
  const preceding = render
  preceding?.cancel()
  if (preceding) await preceding.promise.catch(() => undefined)
  if (!alive) return
  error.value = false
  loading.value = true
  try {
    const page = await document.getPage(number)
    await nextTick()
    const element = canvas.value
    if (!alive || !element) return
    const intrinsic = page.getViewport({ scale: 1 })
    const viewport = page.getViewport({ scale: Math.min(1, available / intrinsic.width) * (enlarged ? 1.6 : 1) })
    const density = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(4_000_000 / (viewport.width * viewport.height)))
    element.width = Math.max(1, Math.floor(viewport.width * density))
    element.height = Math.max(1, Math.floor(viewport.height * density))
    element.style.width = viewport.width + 'px'
    element.style.height = viewport.height + 'px'
    current = page.render({ canvas: element, viewport, transform: [density, 0, 0, density, 0, 0], annotationMode: AnnotationMode.DISABLE, background: '#fff' })
    render = current
    await current.promise
  } catch {
    if (alive) error.value = true
  } finally {
    if (render === current) render = undefined
    if (alive) loading.value = false
  }
}, { flush: 'post' })

watch(pageNumber, () => scroller.value?.scrollTo({ top: 0, left: 0, behavior: 'instant' }))
onMounted(() => {
  if (!scroller.value) return
  resize = new ResizeObserver(([entry]) => {
    if (entry) width.value = Math.max(0, Math.floor(entry.contentRect.width))
  })
  resize.observe(scroller.value)
})
onBeforeUnmount(() => {
  resize?.disconnect()
  render?.cancel()
})
</script>

<template>
  <section class="paper-mobile-pdf" :aria-label="bi('内置 PDF 预览', 'Built-in PDF preview')">
    <div v-if="pageCount" class="paper-mobile-pdf-controls">
      <button type="button" :disabled="pageNumber <= 1" :aria-label="bi('上一页', 'Previous page')" @click="pageNumber--">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 6-6 6 6 6" /></svg>
      </button>
      <span aria-live="polite">{{ pageNumber }} / {{ pageCount }}</span>
      <button type="button" :disabled="pageNumber >= pageCount" :aria-label="bi('下一页', 'Next page')" @click="pageNumber++">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
      </button>
      <button type="button" class="paper-mobile-pdf-zoom" :aria-pressed="zoomed" @click="zoomed = !zoomed">
        {{ zoomed ? bi('适合宽度', 'Fit width') : bi('放大', 'Zoom in') }}
      </button>
    </div>
    <div ref="scroller" class="paper-mobile-pdf-scroll" :aria-busy="loading">
      <p v-if="error" class="paper-mobile-pdf-message" role="status">
        {{ bi('暂时无法显示这一页。可使用上方的下载按钮查看原文件。', 'This page did not render. Use the download button above to view the original.') }}
      </p>
      <p v-else-if="loading" class="paper-mobile-pdf-message" role="status">
        {{ bi('正在绘制 PDF…', 'Rendering PDF…') }}
      </p>
      <canvas v-show="!loading && !error" ref="canvas" role="img" :aria-label="bi('PDF 第 ' + pageNumber + ' 页', 'PDF page ' + pageNumber)" />
    </div>
  </section>
</template>

<style scoped>
.paper-mobile-pdf { display: flex; flex: 1; flex-direction: column; min-height: 0; min-width: 0; }
.paper-mobile-pdf-controls {
  display: flex; align-items: center; gap: 4px; padding: 3px 12px;
  border-bottom: 1px solid var(--line); background: var(--surface-card);
  color: var(--ink); font-size: 13px; font-variant-numeric: tabular-nums;
}
.paper-mobile-pdf-controls > button {
  min-width: 44px; min-height: 44px; display: inline-grid; place-items: center;
  border: 0; border-radius: 9px; color: var(--ink); background: transparent;
}
.paper-mobile-pdf-controls svg { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.8; }
.paper-mobile-pdf-zoom { margin-inline-start: auto; }
.paper-mobile-pdf-scroll { flex: 1; min-height: 0; overflow: auto; overscroll-behavior: contain; scrollbar-gutter: stable; padding: 8px; }
.paper-mobile-pdf-scroll canvas { display: block; max-width: none; margin-inline: auto; background: #fff; }
.paper-mobile-pdf-message { padding: 18px 12px; text-align: center; font-size: 13px; color: var(--muted); }
</style>
