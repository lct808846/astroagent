<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from '../stores/locale'
import { useLiteratureExcerpt } from '../utils/useLiteratureExcerpt'
import { usePdfTranslation, type Passage } from '../utils/usePdfTranslation'
import { matchPassages, nearestPassage, passageLayout } from '../utils/pdfPassages'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect from './UiSelect.vue'
import LibraryFileMenu from './LibraryFileMenu.vue'
import PdfReadingTools from './PdfReadingTools.vue'
import PdfImmersive from './PdfImmersive.vue'
import PdfReaderIcon from './PdfReaderIcon.vue'

const PaperInteractivePdf = defineAsyncComponent(() => import('./PaperInteractivePdf.vue'))
const props = defineProps<{
  title: string
  pdf: { id: string; file: Blob; page: number }
  notesOpen?: boolean
  noteLabel?: string
}>()
const emit = defineEmits<{ close: []; page: [page: number]; quote: [passage: Passage]; translating: [] }>()
const { bi } = useI18n()
const back = ref<HTMLButtonElement>()
const viewer = ref<InstanceType<typeof PaperInteractivePdf>>()
const body = ref<HTMLElement | null>(null)
const panel = ref<HTMLElement>()
const dialog = ref<HTMLDialogElement>()
const { excerpt, anchor } = useLiteratureExcerpt(body)
const tools = ref<InstanceType<typeof PdfReadingTools>>()
const api = usePdfTranslation(props.pdf.id, props.pdf.page)
const { sheets, page, count, mode, target, width, synced, auto, shown, error, notice, job, result, active, busy, run,
  selected, selecting, selectedModel, translateSelection, clearSelection, copy } = api
const immersive = computed(() => mode.value === 'immersive')
const missing = ref(0)
const scanning = ref<number>()
const getPage = async (n: number) => viewer.value?.getPage(n)
let scanControl: AbortController | undefined
watch([page, target, mode], () => {
  missing.value = 0
  scanControl?.abort()
  scanning.value = undefined
})
watch(immersive, visible => { if (visible) page.value = originalPage.value })
onBeforeUnmount(() => scanControl?.abort())
async function scan() {
  const control = scanControl = new AbortController()
  scanning.value = 0
  try {
    const doc = await getPage(page.value)
    if (!doc) return
    const { scanPage } = await import('../utils/pdfScan')
    const rows = await scanPage(doc, control.signal, value => { if (!control.signal.aborted) scanning.value = value })
    if (control.signal.aborted) return
    if (!rows.length) error.value = bi('没有识别到文字', 'No text recognized')
    else await run('ocr', undefined, undefined, rows)
  } catch {
    if (!control.signal.aborted) error.value = bi('无法识别本页，请检查扫描质量', 'Could not recognize text. Check scan quality.')
  } finally {
    if (!control.signal.aborted) scanning.value = undefined
  }
}
function study(passage: Passage) {
  dismiss()
  tools.value?.open('study', passage)
}
const first = ref(1), last = ref(1)
const originalPage = ref(props.pdf.page)
const focus = ref(-1)
let sourceTarget: number | undefined
let panelTarget: number | undefined
let layout: ReturnType<typeof passageLayout> | undefined
let rightColumn = false
const showSources = ref(false)
const total = computed(() => job.value ? job.value.last - job.value.first + 1 : 0)
const processed = computed(() => total.value - (job.value?.remaining.length || 0))
const source = computed(() => excerpt.value?.page ? { text: excerpt.value.text, page: excerpt.value.page } : undefined)
const compact = ref(false)
const numericRows = computed(() => result.value?.blocks.map(block =>
  block.source === block.translation && /^[\d .,±%−+–:/()-]+$/.test(block.source)
    ? block.source.split(' ') : undefined
))
let observer: ResizeObserver | undefined
let autoTimer: ReturnType<typeof setTimeout>
let matches: HTMLElement[][] = []
let frame = 0
let highlightTimer: ReturnType<typeof setTimeout>
let highlighted: HTMLElement[] = []
function clearHighlight() {
  clearTimeout(highlightTimer)
  for (const span of highlighted) span.classList.remove('linked-passage')
  highlighted = []
}

onMounted(() => {
  back.value?.focus({ preventScroll: true })
  observer = new ResizeObserver(entries => { compact.value = entries[0].contentRect.width < 740 })
  observer.observe(body.value!)
  if (props.notesOpen) mode.value = 'original'
})
onBeforeUnmount(() => {
  clearHighlight()
  observer?.disconnect()
  clearTimeout(autoTimer)
  cancelAnimationFrame(frame)
})
defineExpose({ findExcerpt: (page: number, text: string) => viewer.value?.findExcerpt(page, text) })

watch(() => props.notesOpen, open => { if (open) mode.value = 'original' })
watch(shown, visible => {
  if (visible) { dismiss(); emit('translating') }
  page.value = originalPage.value
})
watch(synced, enabled => { if (enabled) page.value = originalPage.value })
function moveOriginal(number: number) {
  originalPage.value = number
  emit('page', number)
  if (synced.value || immersive.value || !shown.value || compact.value || mode.value === 'translation') page.value = number
}
watch([source, auto, target], () => {
  clearTimeout(autoTimer)
  clearSelection()
  if (auto.value && source.value) autoTimer = setTimeout(() => {
    if (source.value && anchor.value && window.getSelection()?.toString().trim()) void translateSelection(source.value)
  }, 650)
})
function translate() {
  clearTimeout(autoTimer)
  if (source.value) void translateSelection(source.value)
}
function dismiss() {
  window.getSelection()?.removeAllRanges()
  clearSelection()
}
function escape() {
  if (dialog.value?.open) dialog.value.close()
  else if (source.value) dismiss()
  else if (shown.value) mode.value = 'original'
  else emit('close')
}
function quote(passage: Passage) {
  emit('quote', passage)
  dismiss()
}
function range() {
  first.value = 1
  last.value = count.value
  dialog.value?.showModal()
}
function start() {
  if (first.value < 1 || last.value > count.value || first.value > last.value) return
  dialog.value?.close()
  void run('start', first.value, last.value)
}
function navigate(number: number) {
  if (!count.value) return
  page.value = Math.max(1, Math.min(number, count.value))
  if (synced.value || compact.value || mode.value === 'translation') {
    viewer.value?.scrollToPage(page.value, false)
  }
}
function resize(event: PointerEvent) {
  if ((event.currentTarget as HTMLElement).hasPointerCapture(event.pointerId) && body.value) {
    const rect = body.value.getBoundingClientRect()
    width.value = Math.max(30, Math.min(65, Math.round((rect.right - event.clientX) * 100 / rect.width)))
  }
}
function mapText(number: number) {
  if (number !== page.value || immersive.value) return
  const layer = body.value?.querySelector<HTMLElement>('[data-page="' + number + '"] .pdf-text')
  const scan = layer?.parentElement?.querySelector<HTMLElement>('.scan-text')
  matches = scan ? [...scan.querySelectorAll<HTMLElement>('span')].map(item => [item])
    : layer && result.value ? matchPassages(layer, result.value.blocks.map(b => b.source)) : []
  layout = layer && matches.length && layer.clientWidth ? passageLayout(layer, matches) : undefined
  if (layout && highlighted.length && !highlighted[0].isConnected) highlight(focus.value)
}
watch([page, target], () => {
  clearHighlight()
  focus.value = -1
  rightColumn = false
  panelTarget = sourceTarget = undefined
  layout = undefined
  matches = []
  if (panel.value) panel.value.scrollTop = 0
})
watch([result, mode, compact], () => mapText(page.value), { flush: 'post' })
function highlight(index: number) {
  clearHighlight()
  highlighted = matches[index] || []
  for (const span of highlighted) span.classList.add('linked-passage')
  highlightTimer = setTimeout(clearHighlight, 2600)
}
function showBlock(index: number) {
  focus.value = index
  const block = panel.value?.querySelectorAll<HTMLElement>('.pdf-block')[index]
  if (block && panel.value) {
    panel.value.scrollTop += block.getBoundingClientRect().top - panel.value.getBoundingClientRect().top - 16
    panelTarget = panel.value.scrollTop
  }
}
function clickOriginal(event: MouseEvent) {
  if (!shown.value || immersive.value || !window.getSelection()?.isCollapsed) return
  const span = event.target as HTMLElement
  const index = matches.findIndex(spans => spans.includes(span))
  if (index >= 0) {
    sourceTarget = span.closest<HTMLElement>('.paper-ipdf-scroller')?.scrollTop
    setColumn(span.getBoundingClientRect().left)
    showBlock(index)
    highlight(index)
  }
}
function setColumn(x: number) {
  if (!layout?.columns) return
  const rect = layout.layer.getBoundingClientRect()
  rightColumn = x >= rect.left + rect.width * .49
}
function wheelOriginal(event: WheelEvent) {
  if (synced.value && (event.target as Element).closest('.paper-ipdf-scroller')) setColumn(event.clientX)
}
function alignOriginal(index: number) {
  const span = matches[index]?.[0]
  const scroller = span?.closest<HTMLElement>('.paper-ipdf-scroller')
  if (!span || !scroller || !layout) return
  const view = scroller.getBoundingClientRect()
  const pageBox = layout.layer.getBoundingClientRect()
  const rect = span.getBoundingClientRect()
  setColumn(rect.left)
  focus.value = index
  // Keep page edges in view, even when linking to a running header/footer.
  const offset = Math.max(0, Math.min(rect.top - pageBox.top - view.height * .25, pageBox.height - view.height))
  scroller.scrollTop += pageBox.top - view.top + offset
  if (layout.columns && pageBox.width > view.width) {
    scroller.scrollLeft += (rightColumn ? pageBox.right - view.right : pageBox.left - view.left)
  } else if (rect.left < view.left || rect.left > view.right) {
    scroller.scrollLeft += rect.left - view.left - 16
  }
  sourceTarget = scroller.scrollTop
  highlight(index)
}
function followTranslation() {
  const container = panel.value
  if (!synced.value || compact.value || mode.value !== 'parallel' || !container) return
  if (container.scrollTop === panelTarget) return
  panelTarget = undefined
  const box = container.getBoundingClientRect()
  const index = [...container.querySelectorAll('.pdf-block')].findIndex(el => el.getBoundingClientRect().bottom >= box.top + 32)
  if (index < 0 || index === focus.value) return
  alignOriginal(index)
}
function follow(event: Event) {
  const scroller = event.target as HTMLElement
  if (!synced.value || frame || compact.value || mode.value !== 'parallel' || !scroller.classList.contains('paper-ipdf-scroller')) return
  frame = requestAnimationFrame(() => {
    frame = 0
    if (!layout || !synced.value || scroller.scrollTop === sourceTarget) return
    sourceTarget = undefined
    const view = scroller.getBoundingClientRect()
    const y = view.top + view.height * .25 - layout.layer.getBoundingClientRect().top
    const index = nearestPassage(layout, y, rightColumn)
    if (index >= 0 && index !== focus.value) {
      clearHighlight()
      showBlock(index)
    }
  })
}
async function locate(index: number) {
  const passage = result.value?.blocks[index]
  if (!passage) return
  const number = page.value
  clearHighlight()
  if (mode.value === 'translation' || compact.value || number !== originalPage.value) {
    mode.value = compact.value ? 'original' : 'parallel'
    await nextTick()
    viewer.value?.scrollToPage(number, false)
  }
  if (!matches[index]?.[0]?.isConnected || !layout) {
    if (!await viewer.value?.findExcerpt(number, passage.source)) error.value = bi('此段无法精确定位，请对照原文', 'Could not locate this passage precisely')
    return
  }
  alignOriginal(index)
}
</script>

<template>
  <section class="library-pdf" :aria-label="title" @keydown.esc.stop="escape">
    <StatusNotice v-model:message="error" />
    <SuccessToast v-model:message="notice" />
    <header>
      <button ref="back" type="button" @click="emit('close')"><PdfReaderIcon name="left" />{{ bi('返回详情', 'Details') }}</button>
      <strong :title="title">{{ title }}</strong>
      <button v-if="!shown" type="button" @click="mode = api.bilingual.value ? 'parallel' : 'translation'">
        <PdfReaderIcon name="language" />{{ bi('翻译', 'Translate') }}
      </button>
      <div v-else class="view-controls" role="group" :aria-label="bi('阅读模式', 'Reading mode')">
        <button type="button" :aria-label="bi('原文', 'Original')" @click="mode = 'original'"><PdfReaderIcon name="book" /><span>{{ bi('原文', 'Original') }}</span></button>
        <button type="button" :aria-pressed="!immersive" :aria-label="bi('双语对照', 'Parallel')" @click="mode = 'parallel'; if (compact) showSources = true"><PdfReaderIcon name="compare" /><span>{{ bi('对照', 'Parallel') }}</span></button>
        <button type="button" :aria-pressed="immersive" :aria-label="bi('沉浸翻译', 'Immersive translation')" @click="mode = 'immersive'"><PdfReaderIcon name="immerse" /><span>{{ bi('沉浸', 'Immersive') }}</span></button>
      </div>
      <template v-if="shown">
        <button type="button" :title="bi('个人术语库', 'Personal glossary')" :aria-label="bi('个人术语库', 'Personal glossary')" :disabled="active || job?.state === 'paused'" @click="tools?.open('terms')"><PdfReaderIcon name="terms" /></button>
        <button type="button" class="export-button" :disabled="!count" :aria-label="bi('导出 PDF', 'Export PDF')" @click="tools?.open('export')"><PdfReaderIcon name="export" /><span>{{ bi('导出', 'Export') }}</span></button>
      </template>
      <slot />
    </header>
    <PdfReadingTools ref="tools" :api="api" :title="title" :get-page="getPage" />
    <div
      ref="body" class="pdf-body" :class="{ 'only-text': shown && !immersive && (compact || mode === 'translation') }"
      :style="{ '--translation-width': width + '%' }" @scroll.capture.passive="follow" @wheel.passive="wheelOriginal" @click="clickOriginal"
    >
      <PaperInteractivePdf
        ref="viewer" reading :file="pdf.file" :initial-page="pdf.page"
        @page-count="count = $event" @text-ready="mapText"
        @page-change="moveOriginal"
      >
        <template #overlay="{ page: n }">
          <div v-if="!immersive && n === page && result?.blocks[0]?.box" class="pdf-text scan-text">
            <span
v-for="(b, i) in result.blocks" :key="i" :style="b.box && {
              left: b.box[0] * 100 + '%', top: b.box[1] * 100 + '%',
              width: (b.box[2] - b.box[0]) * 100 + '%', height: (b.box[3] - b.box[1]) * 100 + '%',
            }">{{ b.source }}</span>
          </div>
          <PdfImmersive
            v-if="immersive && sheets[n]?.length" :number="n" :blocks="sheets[n]" :get-page="getPage"
            @missing="n === page && (missing = $event)" @error="error = $event"
          />
        </template>
      </PaperInteractivePdf>
      <template v-if="shown">
        <div
          v-if="!compact && mode === 'parallel'" class="workbench-resizer pdf-divider" role="separator" tabindex="0"
          aria-orientation="vertical" :aria-label="bi('调整译文宽度', 'Resize translation')" :aria-valuenow="width"
          :aria-valuemin="30" :aria-valuemax="65"
          @pointerdown.prevent="($event.currentTarget as HTMLElement).setPointerCapture($event.pointerId)" @pointermove="resize"
          @keydown.left.prevent="width = Math.min(65, width + 2)" @keydown.right.prevent="width = Math.max(30, width - 2)" @dblclick="width = 42"
        />
        <aside class="translation" :class="{ 'immersive-bar': immersive }" :aria-label="bi('PDF 译文', 'PDF translation')">
          <div class="translation-tools">
            <div class="tool-row translation-bar">
              <UiSelect
                v-model="target" variant="compact" :disabled="active" :aria-label="bi('翻译语言', 'Target language')"
                :options="[{ value: 'zh', label: bi('简体中文', 'Chinese') }, { value: 'en', label: 'English' }]"
              >
                <template #prefix><PdfReaderIcon name="language" /></template>
              </UiSelect>
              <span v-if="immersive" class="immersive-status">
                <template v-if="scanning !== undefined">OCR · {{ scanning }}%</template>
                <button v-else-if="result?.empty" :disabled="active" type="button" @click="scan">{{ bi('识别并翻译', 'OCR and translate') }}</button>
                <button v-else-if="!active && !busy && job?.state !== 'paused' && (!result?.blocks.length || result.blocks.some(b => !b.translation))" class="button-primary" type="button" @click="run('start')">{{ bi('翻译此页', 'Translate page') }}</button>
                <button v-else-if="missing" type="button" @click="mode = 'parallel'">{{ bi(missing + ' 段请查看对照', missing + ' in parallel view') }}</button>
                <template v-else-if="busy || !result?.blocks.length">{{ bi('正在准备译文…', 'Preparing translation…') }}</template>
                <template v-else>{{ bi('悬停查看原文 · 点击切换', 'Hover for original · Click to toggle') }}</template>
              </span>
              <div v-else class="tool-row page-nav">
                <button type="button" :disabled="page <= 1" :aria-label="bi('译文上一页', 'Previous translated page')" @click="navigate(page - 1)"><PdfReaderIcon name="left" /></button>
                <span>{{ page }} / {{ count }}</span>
                <button type="button" :disabled="page >= count" :aria-label="bi('译文下一页', 'Next translated page')" @click="navigate(page + 1)"><PdfReaderIcon name="right" /></button>
              </div>
              <button v-if="!active && job?.state !== 'paused'" class="all-pages" type="button" :disabled="busy || !count" @click="range">
                <PdfReaderIcon name="book" />{{ bi('全文翻译', 'Full text') }}
              </button>
              <LibraryFileMenu v-if="!immersive" :label="bi('翻译选项', 'Translation options')">
                <button v-if="!compact" type="button" role="menuitem" @click="mode = mode === 'parallel' ? 'translation' : 'parallel'">
                  <PdfReaderIcon name="compare" />{{ mode === 'parallel' ? bi('仅译文', 'Text only') : bi('双语对照', 'Parallel') }}
                </button>
                <button type="button" role="menuitemcheckbox" :aria-checked="showSources" @click="showSources = !showSources">
                  <PdfReaderIcon name="check" :class="{ unchecked: !showSources }" />{{ bi('逐段对照', 'Interleaved') }}
                </button>
                <button type="button" role="menuitemcheckbox" :aria-checked="auto" @click="auto = !auto">
                  <PdfReaderIcon name="check" :class="{ unchecked: !auto }" />{{ bi('划词自动翻译', 'Auto-translate selection') }}
                </button>
              </LibraryFileMenu>
            </div>
            <div v-if="job && (active || job.state === 'paused' || job.skipped.length || job.failed.length)" class="tool-row progress" role="status">
              <span>{{ job.state === 'paused' ? bi('已暂停', 'Paused') : job.state === 'pausing' ? bi('暂停中', 'Pausing') : job.state === 'running' ? bi('翻译中', 'Translating') : bi('已处理', 'Processed') }} {{ processed }} / {{ total }}</span>
              <button v-if="job.state === 'running'" :disabled="busy" @click="run('pause')">{{ bi('暂停', 'Pause') }}</button>
              <button v-if="job.state === 'paused'" :disabled="busy" @click="run('resume')">{{ bi('继续', 'Resume') }}</button>
              <button v-if="job.state === 'complete' && job.failed.length" :disabled="busy" @click="run('retry')">{{ bi('重试失败页', 'Retry failed pages') }} ({{ job.failed.length }})</button>
              <span v-if="job.skipped.length">{{ bi('无文本', 'No text') }} × {{ job.skipped.length }}</span>
              <progress v-if="active" :max="total" :value="processed" />
            </div>
          </div>
          <div v-if="!immersive" ref="panel" class="translated-page" @scroll.passive="followTranslation">
            <div v-if="!result?.blocks.length" class="ui-empty-inline translation-start">
              <svg class="reading-mark" viewBox="0 0 112 88" aria-hidden="true" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">
                <ellipse cx="56" cy="46" rx="51" ry="22" transform="rotate(-23 56 46)" opacity=".3" stroke-dasharray="2 5" />
                <g transform="rotate(-12 45 40)" stroke-width="1.6">
                  <rect x="23" y="9" width="43" height="55" rx="5" fill="var(--paper)" />
                  <path d="M32 22h24m-24 8h19m-19 8h12m-12 8h8" opacity=".7" />
                </g>
                <rect x="45" y="26" width="43" height="53" rx="5" fill="var(--paper)" stroke-width="1.6" />
                <rect x="45" y="26" width="43" height="53" rx="5" fill="var(--accent-soft)" />
                <path d="M54 38h17m-9-4v4m5 0q-2 12-13 17m4-12 9 10m-1 9 6-15 6 15m-10-4h8" stroke-width="2" />
                <path d="M89 7q0 8 8 8-8 0-8 8 0-8-8-8 8 0 8-8Z" fill="currentColor" />
              </svg>
              <template v-if="result?.empty">
                <span>{{ bi('本页没有可提取的文字', 'No extractable text on this page') }}</span>
                <button type="button" class="button-primary" :disabled="active || scanning !== undefined || job?.state === 'paused'" @click="scan">
                  <PdfReaderIcon name="scan" />{{ scanning !== undefined ? 'OCR · ' + scanning + '%' : bi('识别并翻译', 'OCR and translate') }}
                </button>
                <small>{{ bi('在本机识别中英文，再将文字发送至翻译模型', 'Recognize Chinese and English locally, then send text for translation') }}</small>
              </template>
              <span v-else-if="active || job?.state === 'paused' || busy || !count" role="status">{{ job?.state === 'paused' ? bi('翻译已暂停', 'Translation paused') : bi('正在准备译文…', 'Preparing translation…') }}</span>
              <template v-else>
                <button type="button" class="button-primary" @click="run('start')">{{ bi('翻译此页', 'Translate page') }}</button>
                <small>{{ bi('将本页文字发送至翻译模型', 'Send this page’s text to the model') }}</small>
              </template>
            </div>
            <button
              v-if="result?.blocks.some(block => !block.translation) && !active && job?.state !== 'paused' && !job?.failed.includes(page)"
              type="button" class="button-primary" :disabled="busy" @click="run('start')"
            >
              {{ bi('补译此页', 'Translate remaining passages') }}
            </button>
            <section v-for="(block, index) in result?.blocks" :key="index" class="pdf-block" :class="{ focused: focus === index, numeric: numericRows?.[index] }">
              <p v-if="(showSources && !numericRows?.[index]) || !block.translation" class="original-text">{{ block.source }}</p>
              <button v-if="block.translation" type="button" class="translation-text" :title="bi('定位原文', 'Locate original')" @click="locate(index)">
                <template v-if="numericRows?.[index]">
                  <span v-for="(value, cell) in numericRows[index]" :key="cell">{{ (cell ? ' ' : '') + value }}</span>
                </template>
                <template v-else>{{ block.translation }}</template>
              </button>
              <div class="tool-row block-tools">
                <button type="button" :title="bi('定位原文', 'Locate original')" :aria-label="bi('定位原文', 'Locate original')" @click="locate(index)"><PdfReaderIcon name="locate" /></button>
                <button type="button" :title="bi('AI 精读', 'AI reading')" :aria-label="bi('AI 精读', 'AI reading')" @click="study({ text: block.source, page })"><PdfReaderIcon name="study" /></button>
                <button v-if="block.translation" type="button" :title="bi('复制译文', 'Copy translation')" :aria-label="bi('复制译文', 'Copy translation')" @click="copy(block.translation)"><PdfReaderIcon name="copy" /></button>
                <button v-if="noteLabel" type="button" :title="noteLabel" :aria-label="noteLabel" @click="quote({ text: block.source, page, translation: block.translation })"><PdfReaderIcon name="quote" /></button>
              </div>
            </section>
          </div>
          <footer v-if="!immersive" class="translation-footer">
            <small v-if="result" class="model" :title="result.model">{{ result.model }}</small>
            <span v-if="job?.state === 'complete' && total > 1 && !job.failed.length && !job.skipped.length" class="progress finished" role="status">
              <PdfReaderIcon name="check" />{{ processed }} / {{ total }}
            </span>
            <button
              v-if="!compact && mode === 'parallel'" type="button" class="sync-control"
              :aria-pressed="synced" :aria-label="bi('同步滚动', 'Sync scroll')" @click="synced = !synced"
            >
              <PdfReaderIcon name="link" />{{ bi('同步滚动', 'Sync scroll') }}
            </button>
          </footer>
        </aside>
      </template>
    </div>
    <Teleport to="body">
      <div
        v-if="anchor && source && !(shown && !immersive && (compact || mode === 'translation'))" class="pdf-selection" :class="{ expanded: selected, above: anchor.above }"
        :style="{ '--x': anchor.x + 'px', '--y': anchor.y + 'px' }" @mousedown.prevent @keydown.esc.stop="dismiss"
      >
        <p v-if="selected">{{ selected.translation }}</p>
        <div class="tool-row">
          <button v-if="!selected" class="button-primary" type="button" :disabled="selecting" @click="translate"><PdfReaderIcon name="language" />{{ selecting ? bi('翻译中…', 'Translating…') : bi('翻译', 'Translate') }}</button>
          <button v-else type="button" @click="copy(selected.translation!)"><PdfReaderIcon name="copy" />{{ bi('复制译文', 'Copy translation') }}</button>
          <button type="button" @click="study(source)"><PdfReaderIcon name="study" />{{ bi('AI 精读', 'AI reading') }}</button>
          <button v-if="noteLabel" type="button" @click="quote(selected || source)"><PdfReaderIcon name="quote" />{{ noteLabel }}</button>
          <button v-if="selected" type="button" :aria-label="bi('关闭译文', 'Close translation')" @click="dismiss"><PdfReaderIcon name="close" /></button>
        </div>
        <small v-if="selected">{{ selectedModel }}</small>
      </div>
    </Teleport>
    <dialog ref="dialog" class="catalog-modal-dialog" :aria-label="bi('全文翻译', 'Full text translation')">
      <form class="translation-form" @submit.prevent="start">
        <strong class="range-title"><PdfReaderIcon name="book" />{{ bi('翻译页码范围', 'Translate page range') }}</strong>
        <div class="tool-row">
          <input v-model.number="first" type="number" required min="1" :max="count" :aria-label="bi('起始页', 'First page')">
          <span>–</span>
          <input v-model.number="last" type="number" required :min="first" :max="count" :aria-label="bi('结束页', 'Last page')">
          <span>{{ bi('共', 'Total') }} {{ Math.max(0, last - first + 1) }} {{ bi('页', 'pages') }}</span>
        </div>
        <p>{{ result?.model }} · {{ bi('预计每个未缓存页调用模型 1 至数次，仅读取文字。关闭阅读器后继续翻译。', 'Uncached pages send text to the model in one or more calls each. Translation continues when the reader closes.') }}</p>
        <div class="tool-row">
          <button type="button" @click="dialog?.close()">{{ bi('取消', 'Cancel') }}</button>
          <button class="button-primary" type="submit">{{ bi('开始翻译', 'Translate') }}</button>
        </div>
      </form>
    </dialog>
  </section>
</template>

<style scoped>
.library-pdf, .translation {
  min-width: 0;
  min-height: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  background: var(--paper);
  overflow: hidden;
}
header, .tool-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--r2-small);
}
header, .translation-tools { border-bottom: 1px solid var(--line); padding: 7px var(--space-3) }
header :deep(button), .translation-bar button, .translation-bar :deep(.file-more), .pdf-selection button:not(.button-primary) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border: none;
  border-radius: var(--radius-control);
  background: transparent;
  color: var(--muted);
  box-shadow: none;
  transform: none;
}
header :deep(button:hover), .translation-bar :deep(button:hover:not(:disabled)), .pdf-selection button:not(.button-primary):hover {
  color: var(--accent);
  background: var(--accent-soft);
  box-shadow: none;
  transform: none;
}
header strong { padding-inline-start: 14px; border-inline-start: 1px solid var(--line); line-height: 1.5 }
.unchecked { opacity: 0 }
.translation-bar :deep(.ui-select.is-compact .ui-select-trigger) { background: transparent; border: none; padding: 4px; font-size: var(--r2-small); font-weight: 600 }
.translation-bar :deep(.ui-select-prefix-icon) { color: var(--accent) }
.translation-bar :deep(.file-more) { padding: 5px; min-height: 30px }
.translation-bar .page-nav { flex-wrap: nowrap; gap: 0; color: var(--muted); font-variant-numeric: tabular-nums; margin-inline: auto }
.translation-bar .page-nav button { min-width: 28px; padding-inline: 2px }
.translation-bar .all-pages { color: var(--accent); white-space: nowrap; font-weight: 550 }
.translation-bar button:disabled { opacity: .45 }
.translation-start { display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 16px 0 12%; min-height: 100%; gap: var(--space-3); text-align: center }
.translation-start small { color: var(--muted); font-size: var(--r2-small) }
.translation-start button { padding: 8px 22px }
.reading-mark { color: var(--accent); width: 102px; margin-bottom: var(--space-2) }
.range-title { display: flex; align-items: center; gap: 8px; font-size: var(--r2-title) }
.range-title svg { color: var(--accent); width: 22px; height: 22px }
strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
header :deep(button), .tool-row button { flex: none; font-size: inherit; padding: 4px 8px; min-height: 30px }
.pdf-body { display: flex; position: relative; min-height: 0; flex: 1 }
.pdf-body :deep(.linked-passage) { background: rgb(255 192 40 / 38%) }
.pdf-divider { width: 5px; flex: none; cursor: col-resize; touch-action: none; background: var(--surface-subtle); border-right: 1px solid var(--line) }
.pdf-divider:is(:hover,:focus-visible) { background: var(--accent) }
.translation { flex: 0 0 var(--translation-width); color: var(--ink) }
.only-text .translation { position: absolute; inset: 0; z-index: 2 }
.only-text :deep(.paper-ipdf-root) { visibility: hidden }
.translation-tools, .translation-form { display: grid; gap: var(--space-2) }
.tool-row { flex-wrap: wrap; gap: var(--space-1) }
.tool-row [aria-pressed=true], header [aria-pressed=true] { color: var(--accent); background: var(--accent-soft) }
.progress { color: var(--muted) }
.finished { display: inline-flex; gap: 4px; align-items: center; flex: none; font-variant-numeric: tabular-nums }
.finished svg { color: var(--accent) }
progress { width: 100%; height: 4px; accent-color: var(--accent) }
.translated-page { overflow-y: auto; flex: 1; min-height: 0; overscroll-behavior: contain; scrollbar-width: thin; padding: var(--space-3) }
.pdf-block { position: relative; padding: var(--space-3) var(--space-4) 26px; border-radius: 0 var(--radius-control) var(--radius-control) 0; max-width: 74ch; margin-inline: auto; border-inline-start: 3px solid transparent }
.pdf-block.focused { border-color: var(--accent); background: color-mix(in srgb, var(--accent-soft) 55%, transparent) }
.pdf-block.numeric { padding-block: var(--space-1); border-bottom: 1px solid var(--line) }
.numeric .translation-text { display: flex; flex-wrap: wrap; font-variant-numeric: tabular-nums; font-size: var(--r2-small) }
.numeric .translation-text span { flex: 1 0 5ch; text-align: end }
.numeric .translation-text span:first-child { flex-basis: 8ch; text-align: start }
@media (hover: hover) and (pointer: fine) and (min-width: 981px) {
  .pdf-block.numeric { padding-inline-end: 144px }
  .numeric .block-tools { top: 50%; bottom: auto; transform: translateY(-50%) }
}
.original-text { padding-bottom: 7px }
.original-text, .translation-text, .pdf-selection p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.8 }
.original-text, .model, .pdf-selection small { font-size: var(--r2-small); color: var(--muted) }
.translation-text, .translation-text:hover { display: block; text-align: start; width: 100%; background: transparent; border: none; box-shadow: none; padding: 0; font-size: var(--r2-body); font-weight: 400; color: var(--ink); height: auto; transform: none }
.block-tools { position: absolute; right: 8px; bottom: -6px; gap: 0; opacity: 0; transition: opacity 140ms ease }
.pdf-block:is(:hover,:focus-within,.focused) .block-tools { opacity: 1 }
@media (hover: none), (pointer: coarse) {
  .block-tools { position: static; opacity: 1; justify-content: end }
  .pdf-block { padding-bottom: 0 }
}
@media (prefers-reduced-motion: reduce) { .block-tools { transition: none } }
:global([data-motion='reduced']) .block-tools { transition: none }
.block-tools button { color: var(--muted); background: transparent; box-shadow: none; border: 0 }
.block-tools button:hover { color: var(--accent) }
.translation-footer { display: flex; align-items: center; gap: 10px; padding: 9px 16px; min-height: 42px; border-top: 1px solid var(--line); font-size: var(--r2-small) }
.model { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.model::before { content: ''; display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: var(--accent); margin: 0 8px 2px 0 }
.sync-control { display: inline-flex; align-items: center; flex: none; margin-inline-start: auto; gap: 6px; color: var(--muted); cursor: pointer; min-height: 32px; padding: 4px 9px; border: 1px solid var(--line); border-radius: var(--radius-control); background: transparent; box-shadow: none; transform: none }
.sync-control[aria-pressed="true"] { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); font-weight: 600; }
.sync-control:hover:not(:disabled) { border-color: var(--accent); transform: none; box-shadow: none; }
.sync-control:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px }
.translation-form { padding: var(--pane-padding); gap: var(--space-4); overflow: auto }
.translation-form input { width: 6em }
.translation-form p { margin: 0; color: var(--muted); font-size: var(--r2-small) }
.translation-form .tool-row:last-child { justify-content: flex-end }
.pdf-selection {
  position: fixed;
  z-index: 160;
  left: clamp(min(46vw, 152px), var(--x), 100vw - min(46vw, 152px));
  max-width: 94vw;
  top: var(--y);
  transform: translateX(-50%);
  background: var(--paper);
  color: var(--ink);
  border: 1px solid var(--line);
  border-radius: var(--radius-surface);
  padding: var(--space-1);
  box-shadow: var(--shadow-float);
}
.pdf-selection .button-primary { display: inline-flex; gap: 6px; align-items: center; border-radius: var(--radius-control) }
.pdf-selection .tool-row { justify-content: space-between }
.pdf-selection.above { transform: translate(-50%, -100%) }
.pdf-selection.expanded {
  width: min(390px, 94vw);
  left: clamp(min(47vw, 202px), var(--x), 100vw - min(47vw, 202px));
  top: clamp(8px, var(--y), 100dvh - min(44dvh, 320px) - 10px);
  max-height: min(44dvh, 320px);
  overflow: auto;
  padding: var(--space-3);
  transform: translateX(-50%);
}
.pdf-selection.expanded.above { top: max(8px, var(--y) - min(44dvh, 320px)) }
.pdf-selection p { font-size: var(--r2-body); max-height: min(24dvh, 180px); overflow: auto; margin-bottom: var(--space-2) }
@media (max-width: 980px) {
  .translation-bar .page-nav button { min-width: 32px }
  .translation-tools { padding: 4px 6px }
  header { gap: 2px; padding: 4px }
  header strong { padding-inline-start: 6px }
  .block-tools { position: static; opacity: 1; justify-content: end }
  .pdf-block { padding-bottom: 0 }
  .library-pdf :deep(button), .pdf-selection button { min-height: 44px; min-width: 44px }
  .pdf-selection.expanded, .pdf-selection.expanded.above { top: auto; bottom: 10px; left: 50% }
}
.scan-text { position: absolute; inset: 0; pointer-events: none }
.scan-text span { position: absolute; color: transparent; cursor: text; pointer-events: auto; overflow: hidden }
header .view-controls { display: flex; gap: 2px; padding: 3px; background: var(--surface-subtle); border: 1px solid var(--line); border-radius: var(--radius-control) }
header .export-button { color: var(--accent) }
header button:disabled { opacity: .45 }
.pdf-body:has(.immersive-bar) { flex-direction: column }
.immersive-bar { order: -1; flex: none; overflow: visible }
.immersive-bar .translation-bar { flex-wrap: nowrap }
.immersive-status { margin: auto; color: var(--muted); font-size: var(--r2-small); text-align: center }
.immersive-status button { color: var(--accent) }
.immersive-status .button-primary { background: var(--button-primary-bg); color: var(--button-primary-ink) }
.pdf-body:has(.immersive-bar) :deep(.paper-ipdf-scroller) { min-height: 0 }
@media (max-width: 1100px) {
  .view-controls span, .export-button span { display: none }
}
@media (max-width: 620px) {
  header:has(.view-controls) { flex-wrap: wrap; justify-content: space-between }
  header:has(.view-controls) strong { display: none }
  header:has(.view-controls) :deep(button) { font-size: 0; gap: 0; padding-inline: 4px }
  header .view-controls { padding: 1px; gap: 0 }
  .immersive-status { line-height: 1.3 }
  .immersive-bar .translation-bar { flex-wrap: wrap }
  .immersive-status { order: 2; width: 100%; font-size: var(--r2-small) }
  .immersive-bar .all-pages { margin-left: auto }
}
</style>
