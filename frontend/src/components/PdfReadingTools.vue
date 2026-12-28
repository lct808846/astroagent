<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref } from 'vue'
import { useI18n } from '../stores/locale'
import type { Passage, usePdfTranslation } from '../utils/usePdfTranslation'
import type { Arrangement, PageReader } from '../utils/pdfExport'
import PdfReaderIcon from './PdfReaderIcon.vue'
import TranslationSettings from './TranslationSettings.vue'

const MarkdownAnswer = defineAsyncComponent(() => import('./MarkdownAnswer'))
type Reader = ReturnType<typeof usePdfTranslation>
const props = defineProps<{
  title: string; getPage: PageReader; api: Reader
}>()
const { bi } = useI18n()
const { page, count, job, target, error, notice, read, study } = props.api
const modal = ref<HTMLDialogElement>()
const tool = ref<'export' | 'terms' | 'study'>('export')
const caption = computed(() => tool.value === 'export' ? bi('导出 PDF', 'Export PDF')
  : tool.value === 'terms' ? bi('个人术语库', 'Personal glossary') : bi('AI 精读', 'AI reading'))
const formats = computed(() => [
  { value: 'horizontal', name: bi('左右双语', 'Side by side') },
  { value: 'vertical', name: bi('上下双语', 'Stacked') },
  { value: 'translated', name: bi('纯译文', 'Translated') },
] as const)
const arrangement = ref<Arrangement>('horizontal')
const first = ref(1), last = ref(1), current = ref(0)
const glossaryOpen = ref(false)
const passage = ref<Passage>()
const question = ref('')
const conversation = ref<{ question: string; answer: string; model: string }[]>([])
const asking = ref(false)
let controller: AbortController | undefined
let generation = 0

function close() {
  generation++
  controller?.abort()
  current.value = 0
  asking.value = false
  glossaryOpen.value = false
  modal.value?.close()
}
onBeforeUnmount(close)
function open(view: typeof tool.value, selection?: Passage) {
  tool.value = view
  if (view === 'export') {
    const range = job.value
    const completed = range && range.state === 'complete' && !range.failed.length && !range.skipped.length &&
      page.value >= range.first && page.value <= range.last
    first.value = completed ? range.first : page.value
    last.value = completed ? range.last : page.value
  } else if (view === 'terms') {
    glossaryOpen.value = true
  } else {
    passage.value = selection
    conversation.value = []
    question.value = ''
  }
  modal.value?.showModal()
}
defineExpose({ open })
async function ask(value: string) {
  if (!passage.value || !value.trim() || asking.value) return
  asking.value = true
  const id = generation
  const history = conversation.value.map(t => t.question + '\n' + t.answer).join('\n').slice(-4000)
  try {
    const response = await study(passage.value, value, history)
    if (id !== generation) return
    conversation.value.push({ question: value, answer: response.text, model: response.model })
    question.value = ''
    requestAnimationFrame(() => modal.value?.querySelector('.turn:last-child')?.scrollIntoView({ block: 'nearest' }))
  } catch (e) { if (id === generation) error.value = (e as Error).message }
  finally { if (id === generation) asking.value = false }
}
async function download() {
  if (current.value || first.value < 1 || first.value > last.value || last.value > count.value) return
  const id = generation
  current.value = first.value
  controller = new AbortController()
  const { signal } = controller
  try {
    const { exportPaper } = await import('../utils/pdfExport')
    let supplemented = 0
    const file = await exportPaper({
      title: props.title, first: first.value, last: last.value, arrangement: arrangement.value,
      getPage: props.getPage, signal, progress: n => { if (!signal.aborted) current.value = n },
      read: n => read(n, signal),
      incomplete: n => bi('请先完成第 ' + n + ' 页的翻译', 'Translate page ' + n + ' before exporting'),
      unmapped: n => bi('第 ' + n + ' 页无法完整定位，请检查原文', 'Cannot map every translation on page ' + n),
      supplementTitle: bi('补充译文（保留上方原文排版）', 'Supplementary translation (original layout preserved)'),
      onSupplement: n => { supplemented += n },
    })
    if (id !== generation) return
    const a = document.createElement('a')
    a.href = URL.createObjectURL(file)
    a.download = props.title.replace(/[\\/:*?"<>|]/g, '-').slice(0, 95) + '-' + target.value + '-' + arrangement.value + '-' + first.value + '-' + last.value + '.pdf'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 30000)
    notice.value = supplemented ? bi('PDF 已生成 · ' + supplemented + ' 段补充译文', 'PDF ready · ' + supplemented + ' supplementary passages') : bi('PDF 已生成', 'PDF ready')
    close()
  } catch (e) {
    if (id === generation) error.value = (e as Error).message || bi('PDF 导出失败', 'PDF export failed')
  } finally { if (id === generation) current.value = 0 }
}
</script>

<template>
  <dialog ref="modal" class="catalog-modal-dialog reading-modal" :aria-label="caption" @cancel.prevent="close" @keydown.esc.stop>
    <div class="catalog-modal-header">
      <strong><PdfReaderIcon :name="tool" />{{ caption }}</strong>
      <button type="button" class="plain" :aria-label="bi('关闭', 'Close')" @click="close"><PdfReaderIcon name="close" /></button>
    </div>
    <form v-if="tool === 'export'" @submit.prevent="download">
      <div class="choices">
        <button
v-for="option in formats" :key="option.value" type="button" :disabled="!!current" class="ui-choice-card"
          :aria-pressed="arrangement === option.value" :class="option.value" @click="arrangement = option.value">
          <span class="proof" aria-hidden="true"><i v-if="option.value !== 'translated'">A</i><i>文</i></span>
          {{ option.name }}
        </button>
      </div>
      <div class="row">
        <label>{{ bi('页码范围', 'Page range') }}
          <input v-model.number="first" type="number" required min="1" :max="count" :disabled="!!current" :aria-label="bi('起始页', 'First page')">
        </label>
        <span>–</span>
        <input v-model.number="last" type="number" required :min="first" :max="count" :disabled="!!current" :aria-label="bi('结束页', 'Last page')">
        <small>{{ Math.max(0, last - first + 1) }} {{ bi('页', 'pages') }}</small>
      </div>
      <progress v-if="current" :value="current - first + 1" :max="last - first + 1" />
      <div class="row actions">
        <button type="button" @click="close">{{ bi('取消', 'Cancel') }}</button>
        <button class="button-primary" :disabled="!!current">{{ current ? bi('生成中', 'Building') + ' · ' + current : bi('下载 PDF', 'Download PDF') }}</button>
      </div>
    </form>
    <div v-else-if="tool === 'terms'" class="glossary-panel">
      <TranslationSettings v-if="glossaryOpen" terms-only />
    </div>
    <form v-else @submit.prevent="ask(question)">
      <div class="turns">
        <small>{{ bi('原文', 'Source') }} · P. {{ passage?.page }}</small>
        <blockquote>{{ passage?.text }}</blockquote>
        <article v-for="(turn, i) in conversation" :key="i" class="turn">
          <strong>{{ turn.question }}</strong>
          <MarkdownAnswer :text="turn.answer" />
          <small>{{ turn.model }}</small>
        </article>
      </div>
      <div v-if="!conversation.length" class="row">
        <button type="button" :disabled="asking" @click="ask(bi('解释选段中的核心概念', 'Explain the key concepts'))">{{ bi('解释选段', 'Explain') }}</button>
        <button type="button" :disabled="asking" @click="ask(bi('解析选段公式、符号、单位与适用条件', 'Explain the equation, symbols, units and assumptions'))">{{ bi('公式解析', 'Explain formula') }}</button>
      </div>
      <div class="row">
        <input v-model.trim="question" maxlength="800" :placeholder="bi('结合本页追问…', 'Ask about this page…')" :aria-label="bi('追问', 'Follow up')">
        <button class="button-primary" :disabled="asking || !question">{{ asking ? bi('思考中…', 'Reading…') : bi('提问', 'Ask') }}</button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
.reading-modal .glossary-panel { padding: var(--pane-padding); overflow: auto; min-height: 0 }
.reading-modal form { display: flex; flex-direction: column; min-height: 0; padding: var(--pane-padding); gap: var(--space-4); overflow: auto }
strong, .row, label { display: flex; align-items: center; gap: var(--space-2) }
strong { font-size: var(--r2-title) }
strong svg, .proof i:last-child { color: var(--accent) }
.choices { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-2) }
.choices button { display: grid; justify-items: center; text-align: center; padding: var(--space-3) var(--space-1); border: 1px solid var(--line); color: var(--ink); background: var(--surface-subtle); font-size: var(--r2-small); gap: var(--space-2); min-width: 0 }
.choices button[aria-pressed=true] { border-color: var(--accent); background: var(--accent-soft); color: var(--accent) }
.proof { display: flex; gap: 4px; height: 72px; align-items: center; justify-content: center }
.proof i { width: 38px; height: 53px; border: 1px solid var(--line-strong); background: var(--paper); border-radius: 4px; color: var(--muted); font: 600 16px/1.5 serif; padding: 3px 5px; box-sizing: border-box }
.proof i::after { display: block; content: ''; height: 17px; background: repeating-linear-gradient(currentColor 0 1px, transparent 1px 5px); opacity: .4 }
.vertical .proof { flex-direction: column }
.vertical i { width: 44px; height: 33px; font-size: 12px; line-height: 1.1 }
.vertical i::after { height: 8px; margin-top: 3px }
.row { flex-wrap: wrap; font-size: var(--r2-small) }
.actions { justify-content: flex-end }
.actions button:first-child { margin-right: auto }
.term-list, .turns { overflow-y: auto; min-height: 54px }
.term-list .row { flex-wrap: nowrap; margin-bottom: var(--space-2) }
input:not([type=checkbox]) { min-width: 0; width: 5em; flex: 1; min-height: 40px; border-radius: var(--radius-control); padding-inline: var(--space-2) }
input[type=number] { max-width: 5em }
input[type=checkbox] { accent-color: var(--accent) }
small { color: var(--muted) }
.plain { display: grid; place-items: center; color: var(--muted); padding: 6px; border: none; background: transparent; box-shadow: none }
blockquote { margin: var(--space-2) 0; border-left: 3px solid var(--accent); background: var(--surface-tint); padding: var(--space-3); max-height: 18vh; overflow: auto }
.turn { padding-block: var(--space-3); border-top: 1px solid var(--line) }
.turn strong { font-size: var(--r2-body) }
.turn p, blockquote { line-height: 1.75; overflow-wrap: anywhere; white-space: pre-wrap }
progress { width: 100%; accent-color: var(--accent) }
@media (max-width: 480px) {
  .proof i { width: 26px; padding: 3px }
  .vertical i { width: 36px }
}
</style>
