import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ApiError, request } from '../api'
import { root } from '../api/library'
import { identityUser } from '../identity-state'
import { useTranslationProfile } from '../stores/translationProfile'
import { useI18n } from '../stores/locale'
import type { components } from '../types/generated'

type Command = components['schemas']['PdfTranslationRequest']
export type PdfTerm = components['schemas']['PdfTerm']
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
  const mode = ref<'original' | 'parallel' | 'translation' | 'immersive'>('original')
  const glossaryKey = 'astroagent.pdfTerms:' + identityUser.value?.id
  const glossary = ref<PdfTerm[]>([])
  const { profile } = useTranslationProfile()
  const bilingual = computed(() => profile.value?.bilingual ?? true)
  const sheets = ref<Record<number, Result['blocks']>>({})
  const auto = ref(false), synced = ref(true), width = ref(42)
  const shown = computed(() => mode.value !== 'original')
  const error = ref(''), notice = ref('')
  const result = ref<Result>()
  const job = computed(() => result.value?.job)
  const active = computed(() => job.value?.state === 'running' || job.value?.state === 'pausing')
  const busy = ref(false)
  let lastJobNotice = '', lastPollingError = '', transientFailures = 0
  const selected = ref<Passage>()
  const selecting = ref(false)
  const selectedModel = ref('')
  let serial = 0, selectionId = 0
  let cacheId: string | null | undefined
  let initialProfile = true
  const autoAttempted = new Set<string>()
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    glossary.value = JSON.parse(localStorage.getItem(glossaryKey) || '[]')
    const saved = JSON.parse(localStorage.getItem(key) || '{}')
    if (saved.mode === 'parallel' || saved.mode === 'translation' || saved.mode === 'immersive') mode.value = saved.mode
    if (saved.target === 'en') target.value = 'en'
    if (saved.width >= 30 && saved.width <= 65) width.value = saved.width
    auto.value = saved.auto === true
    synced.value = saved.synced !== false
  } catch { /* Preferences are optional. */ }
  watch(profile, (value, previous) => {
    if (!value) return
    // Apply global defaults on open, but never hide a currently running/paused job.
    if (active.value || job.value?.state === 'paused') return
    if (previous?.target !== value.target) target.value = value.target
    if (previous?.auto !== value.auto) auto.value = !!value.auto
    if (previous?.bilingual !== value.bilingual && ['parallel', 'translation'].includes(mode.value)) {
      mode.value = value.bilingual ? 'parallel' : 'translation'
    }
    // Preserve completed/pinned translations when the personal glossary changes.
    // Explicit start/selection use the latest profile; do not silently replay completed work.
    if (previous?.revision !== value.revision && !cacheId) {
      cacheId = undefined
      glossary.value = [...glossary.value]
    }
    if (initialProfile && value.auto && mode.value === 'original') {
      mode.value = value.bilingual ? 'parallel' : 'translation'
    }
    initialProfile = false
  })
  watch([mode, target, width, auto, synced], () => {
    try {
      localStorage.setItem(key, JSON.stringify({ mode: mode.value, target: target.value, width: width.value, auto: auto.value, synced: synced.value }))
    } catch { /* Storage may be disabled. */ }
  })

  function saveGlossary(terms: PdfTerm[]) {
    localStorage.setItem(glossaryKey, JSON.stringify(terms))
    glossary.value = terms
  }
  function send(data: Partial<Command>, signal?: AbortSignal) {
    const pinned = ['start', 'selection', 'study'].includes(data.action ?? '') ? undefined : cacheId
    return request<Result>(path, 'POST', { page: page.value, target: target.value, glossary: profile.value ? [] : glossary.value, cache_id: pinned, ...data }, { signal })
  }
  async function read(number: number, signal?: AbortSignal) {
    return (await send({ action: 'status', page: number }, signal)).blocks
  }
  async function study(passage: Passage, question: string, history: string) {
    const data = await send({ action: 'study', page: passage.page, text: passage.text, question, history })
    return { model: data.model, text: data.blocks[0].translation }
  }
  watch([result, mode], ([data, display], _, cleanup) => {
    if (display !== 'immersive') { sheets.value = {}; return }
    if (!data || data.page !== page.value) return
    const n = data.page
    sheets.value[n] = data.blocks
    for (const old of Object.keys(sheets.value)) if (Math.abs(Number(old) - n) > 1) delete sheets.value[Number(old)]
    const controller = new AbortController()
    cleanup(() => controller.abort())
    for (const neighbor of [n - 1, n + 1]) {
      if (neighbor < 1 || neighbor > count.value || sheets.value[neighbor]?.length) continue
      void read(neighbor, controller.signal).then(blocks => {
        if (!controller.signal.aborted) sheets.value[neighbor] = blocks
      }).catch(() => { /* The current page reports its own read errors. */ })
    }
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
      const data = await send({ action: 'selection', page: passage.page, text: passage.text })
      if (seq !== selectionId) return
      selectedModel.value = data.model
      selected.value = { ...passage, translation: data.blocks[0].translation }
    } catch (e) {
      if (seq === selectionId) error.value = (e as Error).message
    } finally {
      if (seq === selectionId) selecting.value = false
    }
  }
  async function run(action: Command['action'] = 'status', first?: number, last?: number, scan?: Command['scan']) {
    clearTimeout(timer)
    const seq = ++serial
    busy.value = true
    if (action === 'start') cacheId = undefined
    if (action === 'start' || action === 'retry' || action === 'resume') {
      lastJobNotice = ''
      lastPollingError = ''
      transientFailures = 0
      error.value = ''
    }
    try {
      const data = await send({ action, first, last, scan })
      if (seq !== serial) return
      result.value = data
      if (data.cache_id) cacheId = data.cache_id
      transientFailures = 0
      if (lastPollingError && error.value === lastPollingError) error.value = ''
      lastPollingError = ''
      const notice = data.job?.message || (data.job?.state === 'complete' && data.job.failed.length
        ? bi('部分段落未能翻译，可重试失败页', 'Some passages failed. Retry failed pages.') : '')
      if (notice && notice !== lastJobNotice) error.value = notice
      else if (!notice && lastJobNotice && error.value === lastJobNotice) error.value = ''
      lastJobNotice = notice
      if (active.value && shown.value) timer = setTimeout(() => run(), 1600)
      else if (action === 'status' && auto.value && shown.value && (!data.job || data.job.state === 'complete') && !data.cached) {
        const attempt = target.value + ':' + page.value + ':' + (profile.value?.revision ?? 0)
        if (!autoAttempted.has(attempt)) {
          autoAttempted.add(attempt)
          timer = setTimeout(() => run('start'), 160)
        }
      }
    } catch (e) {
      if (seq === serial) {
        const message = (e as Error).message
        const transient = e instanceof ApiError && (e.status === 0 || e.status === 429 || e.status >= 500)
        // An interrupted status request does not interrupt the server task. Keep completed
        // passages visible and poll status only; never replay start/retry/resume automatically.
        if (transient && shown.value) {
          if (message !== lastPollingError) error.value = message
          lastPollingError = message
          transientFailures++
          timer = setTimeout(() => run(), Math.min(15000, 1500 * 2 ** Math.min(transientFailures - 1, 4)))
        } else {
          error.value = message
          if (action === 'status' || action === 'prioritize') { result.value = undefined; sheets.value = {} }
          else if (shown.value) timer = setTimeout(() => run(), 1500)
        }
      }
    } finally {
      if (seq === serial) busy.value = false
    }
  }
  watch([page, target, shown, count, glossary], ([, lang, visible, total], previous) => {
    serial++
    clearTimeout(timer)
    busy.value = false
    transientFailures = 0
    lastPollingError = ''
    if (previous[1] !== lang || previous[4] !== glossary.value) {
      cacheId = undefined
      sheets.value = {}
      clearSelection()
      lastJobNotice = ''
    }
    const prioritize = previous[1] === lang && previous[4] === glossary.value && active.value && job.value?.remaining.includes(page.value)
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
  return { bilingual, glossary, saveGlossary, sheets, read, study, page, count, mode, target, width, synced, auto, shown, error, notice, job, result, active, busy, run,
    selected, selecting, selectedModel, translateSelection, clearSelection, copy }
}
