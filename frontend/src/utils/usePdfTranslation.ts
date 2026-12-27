import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { request } from '../api'
import { root } from '../api/library'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import type { components } from '../types/generated'

type Command = components['schemas']['PdfTranslationRequest']
type Result = components['schemas']['PdfTranslationResponse']
export type Passage = { text: string; page: number; translation?: string }

export function pdfQuote(passage: Passage) {
  const clean = (text: string) => text.replace(/\u00ad/g, '').replace(/\s+/g, ' ').trim()
  return '> [PDF p. ' + passage.page + '] ' + clean(passage.text)
    + (passage.translation ? '\n' + clean(passage.translation) : '') + '\n'
}

export function usePdfTranslation(id: string, initial: number) {
  const { bi } = useI18n()
  const [scope, file] = id.split(':')
  const path = root + '/translations/' + encodeURIComponent(scope) + '/' + encodeURIComponent(file)
  const key = 'astroagent.translation:' + identityUser.value?.id + ':' + id
  const page = ref(initial), count = ref(0), target = ref<Command['target']>('zh')
  const mode = ref<'original' | 'parallel' | 'translation'>('original')
  const auto = ref(false), synced = ref(true), width = ref(42)
  const shown = computed(() => mode.value !== 'original')
  const error = ref(''), notice = ref('')
  const result = ref<Result>()
  const job = computed(() => result.value?.job)
  const active = computed(() => job.value?.state === 'running' || job.value?.state === 'pausing')
  const busy = ref(false)
  let dismissedFailure = false
  const selected = ref<Passage>()
  const selecting = ref(false)
  const selectedModel = ref('')
  let serial = 0, selectionId = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    const saved = JSON.parse(localStorage.getItem(key) || '{}')
    if (saved.mode === 'parallel' || saved.mode === 'translation') mode.value = saved.mode
    if (saved.target === 'en') target.value = 'en'
    if (saved.width >= 30 && saved.width <= 65) width.value = saved.width
    auto.value = saved.auto === true
    synced.value = saved.synced !== false
  } catch { /* Preferences are optional. */ }
  watch([mode, target, width, auto, synced], () => {
    try {
      localStorage.setItem(key, JSON.stringify({ mode: mode.value, target: target.value, width: width.value, auto: auto.value, synced: synced.value }))
    } catch { /* Storage may be disabled. */ }
  })

  function clearSelection() {
    selectionId++
    selecting.value = false
    selected.value = undefined
  }
  async function translateSelection(passage: Passage) {
    if (passage.text.length > 4000) {
      error.value = bi('选区超过 4000 字，请分段翻译', 'Select up to 4,000 characters')
      return
    }
    const seq = ++selectionId
    selecting.value = true
    selected.value = undefined
    try {
      const data = await request<Result>(path, 'POST', { action: 'selection', page: passage.page, text: passage.text, target: target.value })
      if (seq !== selectionId) return
      selectedModel.value = data.model
      selected.value = { ...passage, translation: data.blocks[0].translation }
    } catch (e) {
      if (seq === selectionId) error.value = (e as Error).message
    } finally {
      if (seq === selectionId) selecting.value = false
    }
  }
  async function run(action: Command['action'] = 'status', first?: number, last?: number) {
    clearTimeout(timer)
    const seq = ++serial
    busy.value = true
    if (action === 'start' || action === 'retry' || action === 'resume') dismissedFailure = false
    try {
      const data = await request<Result>(path, 'POST', { action, page: page.value, target: target.value, first, last })
      if (seq !== serial) return
      result.value = data
      if (data.job?.message) error.value = data.job.message
      else if (data.job?.state === 'complete' && data.job.failed.length && !dismissedFailure) {
        dismissedFailure = true
        error.value = bi('部分段落未能翻译，可重试失败页', 'Some passages failed. Retry failed pages.')
      }
      if (active.value && shown.value) timer = setTimeout(() => run(), 1600)
    } catch (e) {
      if (seq === serial) {
        error.value = (e as Error).message
        if (action === 'status' || action === 'prioritize') result.value = undefined
        else if (shown.value) timer = setTimeout(() => run(), 1500)
      }
    } finally {
      if (seq === serial) busy.value = false
    }
  }
  watch([page, target, shown, count], ([, lang, visible, total], previous) => {
    serial++
    clearTimeout(timer)
    busy.value = false
    if (previous[1] !== lang) clearSelection()
    const prioritize = previous[1] === lang && active.value && job.value?.remaining.includes(page.value)
    result.value = undefined
    if (visible && total) timer = setTimeout(() => run(prioritize ? 'prioritize' : 'status'), 160)
  })
  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text)
      notice.value = bi('已复制译文', 'Translation copied')
    } catch { error.value = bi('复制失败，请检查剪贴板权限', 'Unable to copy. Check clipboard permissions.') }
  }
  onBeforeUnmount(() => { serial++; clearSelection(); clearTimeout(timer) })
  return { page, count, mode, target, width, synced, auto, shown, error, notice, job, result, active, busy, run,
    selected, selecting, selectedModel, translateSelection, clearSelection, copy }
}
