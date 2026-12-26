<script setup lang="ts">
import { defineAsyncComponent, shallowRef } from 'vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as Y from 'yjs'
import { Annotation, Compartment, EditorState, RangeSetBuilder, StateEffect, StateField } from '@codemirror/state'
import {
  Decoration,
  type DecorationSet,
  drawSelection,
  EditorView,
  gutter,
  GutterMarker,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
  WidgetType,
} from '@codemirror/view'
import { indentUnit } from '@codemirror/language'
import { defaultKeymap, history, historyKeymap, indentWithTab, redo, undo } from '@codemirror/commands'
import { openSearchPanel, search, searchKeymap } from '@codemirror/search'
import {
  papersApi,
  type PaperAiSelectionContext,
  type PaperCommentItem,
  type PaperCompileDiagnostic,
  type PaperFileEntry,
} from '../api/papers'
import type { PaperCollaboratorPresence } from '../utils/paperCollabClient'
import { latexStreamLanguage, observatoryEditorTheme, observatoryLatexHighlight } from '../utils/paperLatexLang'
import { useI18n } from '../stores/locale'
import { usePaperSettings } from '../stores/paperSettings'

export interface SelectionDraftPayload {
  filePath: string
  kind: 'comment' | 'suggestion'
  startOffset: number
  endOffset: number
  startLine: number
  endLine: number
  quoteText: string
  prefixContext: string
  suffixContext: string
}

export interface OutlineItem {
  id: string
  level: 1 | 2 | 3 | 4
  title: string
  line: number
  kind: 'section' | 'abstract' | 'appendix'
}

const props = defineProps<{
  paperId: string
  file: PaperFileEntry | null
  openTabs: PaperFileEntry[]
  ytext: Y.Text | null
  readonly: boolean
  currentUserId: string
  collaborators: PaperCollaboratorPresence[]
  comments: PaperCommentItem[]
  diagnostics: PaperCompileDiagnostic[]
  syncReady: boolean
  bibliographies?: PaperFileEntry[]
  hasSynctex?: boolean
}>()

const emit = defineEmits<{
  'create-review': [payload: SelectionDraftPayload]
  'ask-ai': [payload: PaperAiSelectionContext]
  awareness: [payload: { file_id: string; cursor_line: number | null; cursor_col: number | null; selection_from: number | null; selection_to: number | null }]
  compile: []
  'local-edit': []
  snapshot: []
  'synctex-forward': [payload: { filePath: string; line: number; column: number }]
  'select-comment': [commentId: string]
  'select-tab': [file: PaperFileEntry]
  'close-tab': [fileId: string]
  'outline-change': [items: OutlineItem[]]
}>()

const { bi } = useI18n()
const { settings: paperSettings } = usePaperSettings()
const bibKeys = ref<string[]>([])
watch(() => [paperSettings.citeCompletion, props.paperId, props.bibliographies?.map(f => f.id + f.sha256).join(',')] as const,
  async ([enabled, id], _, cleanup) => {
    let stale = false
    cleanup(() => { stale = true })
    bibKeys.value = []
    if (!enabled) return
    const keys = new Set<string>()
    for (const file of props.bibliographies || []) {
      if (stale) return
      try {
        const { text_content } = await papersApi.getFile(id, file.id)
        for (const m of (text_content || '').matchAll(/@\w+\s*[{(]\s*([^,\s]+)\s*,/g)) keys.add(m[1]!)
      } catch { /* Keep completion available for readable bibliographies. */ }
    }
    if (!stale) bibKeys.value = [...keys]
  }, { immediate: true })
function completePrefix(editor: EditorView) {
  const { state } = editor
  if (state.readOnly || state.selection.ranges.length !== 1 || !state.selection.main.empty) return false
  const pos = state.selection.main.head
  const line = state.sliceDoc(state.doc.lineAt(pos).from, pos)
  const cite = paperSettings.citeCompletion && line.match(/\\(?:cite\w*|nocite)\{(?:[^}]*,\s*)?([^,{}\s]+)$/)
  const command = paperSettings.commandCompletion && line.match(/\\([a-zA-Z]+)$/)
  const prefix = cite ? cite[1] : command && command[1]
  if (!prefix) return false
  const list = cite ? bibKeys.value : ['begin','end','section','subsection','paragraph','caption','label','ref','eqref','cite','citep','citet','includegraphics','textbf','textit','frac','sqrt','mathrm','mathbf','alpha','beta','gamma','delta','lambda','sigma','theta','Omega']
  const candidates = list.filter(key => key.startsWith(prefix))
  if (!candidates.length) return false
  let insert = candidates[0]!
  while (!candidates.every(key => key.startsWith(insert))) insert = insert.slice(0, -1)
  if (insert === prefix) return false
  editor.dispatch({ changes: { from: pos, insert: insert.slice(prefix.length) }, selection: { anchor: pos + insert.length - prefix.length } })
  return true
}
const editorFonts = {
  default: 'var(--font-mono)',
  consolas: 'Consolas, monospace',
  courier: '"Courier New", monospace',
}

const editorHost = ref<HTMLElement | null>(null)
const wrapRef = ref<HTMLElement | null>(null)
const PdfCanvas = defineAsyncComponent(() => import('./PaperMobilePdf.vue'))
const binaryPreviewUrl = ref('')
const binaryPdf = shallowRef<Blob>()
const binaryLoading = ref(false)
const binaryError = ref('')
const cursorMeta = ref({ line: 1, col: 1, selectedChars: 0 })

const selectionBar = ref<{
  visible: boolean
  top: number
  left: number
  payload: Omit<SelectionDraftPayload, 'kind'> | null
}>({ visible: false, top: 0, left: 0, payload: null })

const yjsRemoteAnnotation = Annotation.define<boolean>()
const setDecorationsEffect = StateEffect.define<DecorationSet>()
const setFlashLineEffect = StateEffect.define<number | null>()
const setGutterMarkersEffect = StateEffect.define<Map<number, 'error' | 'warning'>>()

class DiagnosticGutterMarker extends GutterMarker {
  constructor(readonly severity: 'error' | 'warning') {
    super()
  }
  override eq(other: DiagnosticGutterMarker) {
    return other.severity === this.severity
  }
  override toDOM() {
    const el = document.createElement('span')
    el.className = `cm-paper-gutter-mark is-${this.severity}`
    el.textContent = this.severity === 'error' ? '●' : '▲'
    return el
  }
}

const diagGutterField = StateField.define<Map<number, 'error' | 'warning'>>({
  create: () => new Map(),
  update(value, tr) {
    for (const effect of tr.effects) {
      if (effect.is(setGutterMarkersEffect)) return effect.value
    }
    return value
  },
})

const diagGutterExtension = gutter({
  class: 'cm-paper-diag-gutter',
  lineMarker(editorView, line) {
    const map = editorView.state.field(diagGutterField)
    if (!map.size) return null
    const lineNo = editorView.state.doc.lineAt(line.from).number
    const sev = map.get(lineNo)
    return sev ? new DiagnosticGutterMarker(sev) : null
  },
})

const dynamicDecoField = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(value, tr) {
    let next = value.map(tr.changes)
    for (const effect of tr.effects) {
      if (effect.is(setDecorationsEffect)) next = effect.value
    }
    return next
  },
  provide: f => EditorView.decorations.from(f),
})

const flashLineField = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(value, tr) {
    let next = value.map(tr.changes)
    for (const effect of tr.effects) {
      if (effect.is(setFlashLineEffect)) {
        if (effect.value === null) {
          next = Decoration.none
        } else {
          const lineNo = Math.max(1, Math.min(tr.state.doc.lines, effect.value))
          const line = tr.state.doc.line(lineNo)
          next = Decoration.set([
            Decoration.line({ attributes: { class: 'cm-paper-jump-flash' } }).range(line.from),
          ])
        }
      }
    }
    return next
  },
  provide: f => EditorView.decorations.from(f),
})

class RemoteCaretWidget extends WidgetType {
  constructor(readonly label: string, readonly color: string) {
    super()
  }
  override eq(other: RemoteCaretWidget) {
    return other.label === this.label && other.color === this.color
  }
  override toDOM() {
    const wrap = document.createElement('span')
    wrap.className = 'cm-paper-remote-caret'
    wrap.style.setProperty('--remote-color', this.color)
    const flag = document.createElement('span')
    flag.className = 'cm-paper-remote-flag'
    flag.textContent = this.label
    wrap.appendChild(flag)
    return wrap
  }
}

const readOnlyCompartment = new Compartment()
const editableCompartment = new Compartment()
const lineNumbersCompartment = new Compartment()
const spellcheckCompartment = new Compartment()
const wordWrapCompartment = new Compartment()
const activeLineCompartment = new Compartment()
const tabSizeCompartment = new Compartment()
const autoCloseCompartment = new Compartment()

const BRACKET_PAIRS: Record<string, string> = {
  '{': '}',
  '[': ']',
  '(': ')',
  '$': '$',
}
const CLOSING_BRACKETS = new Set(['}', ']', ')'])

const autoCloseBracketsExtension = EditorView.inputHandler.of((edView, from, to, text) => {
  if (edView.state.readOnly || text.length !== 1) return false
  const nextChar = edView.state.doc.sliceString(to, to + 1)
  if ((CLOSING_BRACKETS.has(text) || text === '$') && from === to && nextChar === text) {
    edView.dispatch({ selection: { anchor: to + 1 } })
    return true
  }
  const closeChar = BRACKET_PAIRS[text]
  if (!closeChar) return false
  // Avoid pairing $ when escaped as \$
  if (text === '$' && from > 0 && edView.state.doc.sliceString(from - 1, from) === '\\') {
    return false
  }
  const selected = edView.state.doc.sliceString(from, to)
  edView.dispatch({
    changes: { from, to, insert: `${text}${selected}${closeChar}` },
    selection: { anchor: from + 1, head: from + 1 + selected.length },
  })
  return true
})

let view: EditorView | null = null
let activeYText: Y.Text | null = null
let yObserver: ((event: Y.YTextEvent, tr: Y.Transaction) => void) | null = null
let awarenessTimer: ReturnType<typeof setTimeout> | null = null
let outlineTimer: ReturnType<typeof setTimeout> | null = null
let flashTimer: ReturnType<typeof setTimeout> | null = null
let binaryLoadToken = 0

const isBinaryFile = computed(() => props.file?.kind === 'binary')
const isImageBinary = computed(() => (props.file?.mime_type || '').startsWith('image/'))
const isPdfBinary = computed(() => props.file?.mime_type === 'application/pdf')

function fileBasename(path: string): string {
  const idx = path.lastIndexOf('/')
  return idx === -1 ? path : path.slice(idx + 1)
}

function extractOutlineFromText(source: string): OutlineItem[] {
  const lines = source.split('\n')
  const items: OutlineItem[] = []
  const secRe = /^\s*\\(part|chapter|section|subsection|subsubsection)\*?(?:\[[^\]]*\])?\{([^}]*)\}/
  const absRe = /^\s*\\(abstract\b|begin\{abstract\})/
  for (let i = 0; i < lines.length; i++) {
    const raw = lines[i]!
    const m = raw.match(secRe)
    if (m) {
      const cmd = m[1]!
      const title = (m[2] || '').replace(/\\[a-zA-Z]+\{([^}]*)\}/g, '$1').trim() || cmd
      const level: 1 | 2 | 3 | 4 =
        cmd === 'part' || cmd === 'chapter'
          ? 1
          : cmd === 'section'
            ? 1
            : cmd === 'subsection'
              ? 2
              : 3
      items.push({ id: `l-${i + 1}`, level, title, line: i + 1, kind: 'section' })
      continue
    }
    if (absRe.test(raw)) {
      items.push({ id: `abs-${i + 1}`, level: 1, title: bi('摘要 (Abstract)', 'Abstract'), line: i + 1, kind: 'abstract' })
    }
  }
  return items
}

function scheduleOutlineParse(source: string) {
  if (outlineTimer) clearTimeout(outlineTimer)
  outlineTimer = setTimeout(() => {
    emit('outline-change', extractOutlineFromText(source))
  }, 180)
}

function revokeBinaryUrl() {
  binaryPdf.value = undefined
  if (binaryPreviewUrl.value) {
    URL.revokeObjectURL(binaryPreviewUrl.value)
    binaryPreviewUrl.value = ''
  }
}

async function loadBinaryPreview() {
  revokeBinaryUrl()
  binaryError.value = ''
  emit('outline-change', [])
  const token = ++binaryLoadToken
  if (!props.file || props.file.kind !== 'binary') { binaryLoading.value = false; return }
  binaryLoading.value = true
  try {
    const { blob } = await papersApi.getFileRawBlob(props.paperId, props.file.id)
    if (token !== binaryLoadToken) return
    if (isPdfBinary.value) binaryPdf.value = blob
    else if (isImageBinary.value) binaryPreviewUrl.value = URL.createObjectURL(blob)
  } catch (err) {
    if (token !== binaryLoadToken) return
    binaryError.value = err instanceof Error ? err.message : bi('无法加载文件预览。', 'Unable to preview binary asset.')
  } finally {
    if (token === binaryLoadToken) binaryLoading.value = false
  }
}

function buildDecorationsAndGutter(currentView: EditorView): {
  decos: DecorationSet
  gutterMap: Map<number, 'error' | 'warning'>
} {
  const doc = currentView.state.doc
  const len = doc.length
  const items: { from: number; to: number; deco: Decoration }[] = []
  const gutterMap = new Map<number, 'error' | 'warning'>()
  const filePath = props.file?.path || ''
  const fileId = props.file?.id || ''

  if (paperSettings.showDiagnostics) {
    for (const d of props.diagnostics) {
      if (!d.line || d.file !== filePath) continue
      if (d.severity === 'error') {
        gutterMap.set(d.line, 'error')
      } else if (!gutterMap.has(d.line)) {
        gutterMap.set(d.line, 'warning')
      }
    }

    for (const [lineNo, sev] of gutterMap.entries()) {
      if (sev === 'error' && lineNo >= 1 && lineNo <= doc.lines) {
        const line = doc.line(lineNo)
        items.push({
          from: line.from,
          to: line.from,
          deco: Decoration.line({ attributes: { class: 'cm-paper-error-line' } }),
        })
      }
    }
  }

  if (paperSettings.showReviewMarks) {
    for (const c of props.comments) {
      if (c.status !== 'open' || c.file_path !== filePath || c.anchor_state === 'detached') continue
      const from = c.resolved_start_offset ?? c.start_offset
      const to = c.resolved_end_offset ?? c.end_offset
      if (from >= 0 && to > from && to <= len) {
        items.push({
          from,
          to,
          deco: Decoration.mark({
            class: c.kind === 'suggestion' ? 'cm-paper-suggestion-mark' : 'cm-paper-comment-mark',
            attributes: { 'data-comment-id': c.id },
          }),
        })
      }
    }
  }

  if (paperSettings.showRemoteCursors) {
    for (const peer of props.collaborators) {
      if (peer.user_id === props.currentUserId || peer.active_file_id !== fileId) continue
      if (typeof peer.selection_from === 'number' && typeof peer.selection_to === 'number') {
        const a = Math.max(0, Math.min(len, Math.min(peer.selection_from, peer.selection_to)))
        const b = Math.max(0, Math.min(len, Math.max(peer.selection_from, peer.selection_to)))
        if (b > a) {
          items.push({
            from: a,
            to: b,
            deco: Decoration.mark({
              class: 'cm-paper-remote-selection',
              attributes: { style: `background-color: color-mix(in srgb, ${peer.color} 22%, transparent)` },
            }),
          })
        }
        const head = Math.max(0, Math.min(len, peer.selection_to))
        items.push({
          from: head,
          to: head,
          deco: Decoration.widget({
            widget: new RemoteCaretWidget(peer.username, peer.color),
            side: 1,
          }),
        })
      }
    }
  }

  items.sort((x, y) => x.from - y.from || x.deco.startSide - y.deco.startSide)
  const builder = new RangeSetBuilder<Decoration>()
  for (const entry of items) builder.add(entry.from, entry.to, entry.deco)
  return { decos: builder.finish(), gutterMap }
}

function refreshDecorations() {
  if (!view) return
  const { decos, gutterMap } = buildDecorationsAndGutter(view)
  view.dispatch({
    effects: [setDecorationsEffect.of(decos), setGutterMarkersEffect.of(gutterMap)],
  })
}

function captureCurrentSelection(): Omit<SelectionDraftPayload, 'kind'> | null {
  if (!view || !props.file || props.file.kind !== 'text') return null
  const sel = view.state.selection.main
  const doc = view.state.doc
  if (sel.empty) {
    // Allow clicking toolbar Comment button on current line if nothing selected
    const line = doc.lineAt(sel.head)
    if (!line.text.trim()) return null
    return {
      filePath: props.file.path,
      startOffset: line.from,
      endOffset: line.to,
      startLine: line.number,
      endLine: line.number,
      quoteText: line.text,
      prefixContext: doc.sliceString(Math.max(0, line.from - 64), line.from),
      suffixContext: doc.sliceString(line.to, Math.min(doc.length, line.to + 64)),
    }
  }
  const from = Math.min(sel.from, sel.to)
  const to = Math.max(sel.from, sel.to)
  const quoteText = doc.sliceString(from, to)
  if (!quoteText.trim() || quoteText.length > 18000) return null
  return {
    filePath: props.file.path,
    startOffset: from,
    endOffset: to,
    startLine: doc.lineAt(from).number,
    endLine: doc.lineAt(Math.max(from, to - 1)).number,
    quoteText,
    prefixContext: doc.sliceString(Math.max(0, from - 64), from),
    suffixContext: doc.sliceString(to, Math.min(doc.length, to + 64)),
  }
}

function updateFloatingSelectionBar(currentView: EditorView) {
  const sel = currentView.state.selection.main
  const doc = currentView.state.doc
  const headLine = doc.lineAt(sel.head)
  cursorMeta.value = {
    line: headLine.number,
    col: sel.head - headLine.from + 1,
    selectedChars: Math.abs(sel.to - sel.from),
  }

  if (sel.empty || !props.file || props.file.kind !== 'text' || !wrapRef.value) {
    selectionBar.value = { visible: false, top: 0, left: 0, payload: null }
    return
  }

  const from = Math.min(sel.from, sel.to)
  const to = Math.max(sel.from, sel.to)
  const quoteText = doc.sliceString(from, to)
  if (!quoteText.trim() || quoteText.length > 18000) {
    selectionBar.value = { visible: false, top: 0, left: 0, payload: null }
    return
  }

  const coords = currentView.coordsAtPos(from)
  const hostRect = wrapRef.value.getBoundingClientRect()
  if (!coords) {
    selectionBar.value = { visible: false, top: 0, left: 0, payload: null }
    return
  }

  const top = Math.max(8, coords.top - hostRect.top - 46)
  const left = Math.max(12, Math.min(hostRect.width - 236, coords.left - hostRect.left))

  selectionBar.value = {
    visible: true,
    top,
    left,
    payload: {
      filePath: props.file.path,
      startOffset: from,
      endOffset: to,
      startLine: doc.lineAt(from).number,
      endLine: doc.lineAt(Math.max(from, to - 1)).number,
      quoteText,
      prefixContext: doc.sliceString(Math.max(0, from - 64), from),
      suffixContext: doc.sliceString(to, Math.min(doc.length, to + 64)),
    },
  }
}

function scheduleAwareness(currentView: EditorView) {
  if (!props.file || props.file.kind !== 'text') return
  const fileId = props.file.id
  if (awarenessTimer) clearTimeout(awarenessTimer)
  awarenessTimer = setTimeout(() => {
    const sel = currentView.state.selection.main
    const line = currentView.state.doc.lineAt(sel.head)
    emit('awareness', {
      file_id: fileId,
      cursor_line: line.number,
      cursor_col: sel.head - line.from + 1,
      selection_from: sel.from,
      selection_to: sel.to,
    })
  }, 110)
}

function triggerReview(kind: 'comment' | 'suggestion', fromToolbar = false) {
  const payload = fromToolbar ? captureCurrentSelection() : selectionBar.value.payload
  if (!payload) return
  emit('create-review', { ...payload, kind })
  selectionBar.value = { visible: false, top: 0, left: 0, payload: null }
}

// Overleaf-style LaTeX formatting toolbar commands (live Yjs-compatible)
function runUndo() {
  if (!view || props.readonly) return
  undo(view)
  view.focus()
}

function runRedo() {
  if (!view || props.readonly) return
  redo(view)
  view.focus()
}

function wrapSelection(prefix: string, suffix: string, placeholder = '') {
  if (!view || props.readonly) return
  const sel = view.state.selection.main
  const selected = view.state.doc.sliceString(sel.from, sel.to) || placeholder
  const insert = `${prefix}${selected}${suffix}`
  view.dispatch({
    changes: { from: sel.from, to: sel.to, insert },
    selection: {
      anchor: sel.from + prefix.length,
      head: sel.from + prefix.length + selected.length,
    },
  })
  view.focus()
}

function insertBlockSnippet(snippet: string) {
  if (!view || props.readonly) return
  const sel = view.state.selection.main
  view.dispatch({
    changes: { from: sel.from, to: sel.to, insert: snippet },
    selection: { anchor: sel.from + snippet.length },
  })
  view.focus()
}

function toggleLineComment() {
  if (!view || props.readonly) return
  const doc = view.state.doc
  const sel = view.state.selection.main
  const startLine = doc.lineAt(sel.from).number
  const endLine = doc.lineAt(sel.to).number
  const changes: { from: number; to: number; insert: string }[] = []
  let allCommented = true
  for (let ln = startLine; ln <= endLine; ln++) {
    if (!doc.line(ln).text.trimStart().startsWith('%')) {
      allCommented = false
      break
    }
  }
  for (let ln = startLine; ln <= endLine; ln++) {
    const line = doc.line(ln)
    if (allCommented) {
      const idx = line.text.indexOf('%')
      if (idx >= 0) {
        const removeLen = line.text[idx + 1] === ' ' ? 2 : 1
        changes.push({ from: line.from + idx, to: line.from + idx + removeLen, insert: '' })
      }
    } else {
      changes.push({ from: line.from, to: line.from, insert: '% ' })
    }
  }
  if (changes.length) view.dispatch({ changes })
  view.focus()
}

function destroyEditor() {
  if (activeYText && yObserver) {
    activeYText.unobserve(yObserver)
  }
  activeYText = null
  yObserver = null
  if (view) {
    view.destroy()
    view = null
  }
  selectionBar.value = { visible: false, top: 0, left: 0, payload: null }
}

function mountEditor() {
  destroyEditor()
  if (!editorHost.value || !props.file || props.file.kind !== 'text' || !props.ytext) return

  const ytext = props.ytext
  const initialText = ytext.toString()
  emit('outline-change', extractOutlineFromText(initialText))

  const state = EditorState.create({
    doc: initialText,
    extensions: [
      diagGutterField,
      diagGutterExtension,
      lineNumbersCompartment.of(paperSettings.showLineNumbers ? lineNumbers() : []),
      activeLineCompartment.of(
        paperSettings.highlightActiveLine ? [highlightActiveLine(), highlightActiveLineGutter()] : [],
      ),
      spellcheckCompartment.of(EditorView.contentAttributes.of({ spellcheck: String(paperSettings.spellcheck) })),
      wordWrapCompartment.of(paperSettings.wordWrap ? EditorView.lineWrapping : []),
      tabSizeCompartment.of([
        EditorState.tabSize.of(paperSettings.tabSize),
        indentUnit.of(' '.repeat(paperSettings.tabSize)),
      ]),
      autoCloseCompartment.of(paperSettings.autoCloseBrackets ? autoCloseBracketsExtension : []),
      drawSelection(),
      history(),
      search({ top: true }),
      latexStreamLanguage,
      observatoryLatexHighlight,
      observatoryEditorTheme,
      dynamicDecoField,
      flashLineField,
      readOnlyCompartment.of(EditorState.readOnly.of(props.readonly)),
      editableCompartment.of(EditorView.editable.of(!props.readonly)),
      keymap.of([
        ...defaultKeymap,
        ...historyKeymap,
        ...searchKeymap,
        { key: 'Tab', run: completePrefix },
        indentWithTab,
        {
          key: 'Mod-Enter',
          run: () => {
            emit('compile')
            return true
          },
        },
        {
          key: 'Mod-s',
          run: () => {
            emit('snapshot')
            return true
          },
        },
        {
          key: 'Mod-Shift-j',
          run: () => {
            triggerSynctexForward()
            return true
          },
        },
      ]),
      EditorView.domEventHandlers({
        click: event => {
          const target = event.target as HTMLElement | null
          const markEl = target?.closest<HTMLElement>('[data-comment-id]')
          if (markEl?.dataset.commentId) {
            emit('select-comment', markEl.dataset.commentId)
          }
          return false
        },
      }),
      EditorView.updateListener.of(update => {
        if (update.docChanged) {
          scheduleOutlineParse(update.state.doc.toString())
          if (!update.transactions.some(tr => tr.annotation(yjsRemoteAnnotation))) {
            if (!props.readonly && ytext.doc) {
              ytext.doc.transact(() => {
                let adjust = 0
                update.changes.iterChanges((fromA, toA, _fromB, _toB, inserted) => {
                  const start = fromA + adjust
                  const delLen = toA - fromA
                  const insText = inserted.toString()
                  if (delLen > 0) ytext.delete(start, delLen)
                  if (insText.length > 0) ytext.insert(start, insText)
                  adjust += insText.length - delLen
                })
              }, 'cm-local')
              emit('local-edit')
            }
          }
        }
        if (update.selectionSet || update.docChanged || update.geometryChanged) {
          updateFloatingSelectionBar(update.view)
        }
        if (update.selectionSet) {
          scheduleAwareness(update.view)
        }
      }),
    ],
  })

  view = new EditorView({ state, parent: editorHost.value })
  activeYText = ytext

  yObserver = (event: Y.YTextEvent, tr: Y.Transaction) => {
    if (!view || tr.origin === 'cm-local') return
    const changes: { from: number; to: number; insert: string }[] = []
    let pos = 0
    for (const op of event.delta) {
      if (op.retain) pos += op.retain
      else if (op.delete) {
        changes.push({ from: pos, to: pos + op.delete, insert: '' })
        pos += op.delete
      } else if (op.insert !== undefined) {
        const str = typeof op.insert === 'string' ? op.insert : ''
        changes.push({ from: pos, to: pos, insert: str })
      }
    }
    if (changes.length > 0) {
      view.dispatch({ changes, annotations: yjsRemoteAnnotation.of(true) })
      refreshDecorations()
    }
  }
  ytext.observe(yObserver)
  refreshDecorations()
}

function jumpToLine(lineNo: number, startOffset?: number, endOffset?: number) {
  if (!view) return
  const doc = view.state.doc
  const clampedLine = Math.max(1, Math.min(doc.lines, lineNo))
  const line = doc.line(clampedLine)
  const anchor =
    typeof startOffset === 'number' && startOffset >= 0 && startOffset <= doc.length
      ? startOffset
      : line.from
  const head =
    typeof endOffset === 'number' && endOffset >= anchor && endOffset <= doc.length
      ? endOffset
      : anchor

  view.dispatch({
    selection: { anchor, head },
    effects: [
      EditorView.scrollIntoView(anchor, { y: 'center' }),
      setFlashLineEffect.of(clampedLine),
    ],
  })
  view.focus()
  if (flashTimer) clearTimeout(flashTimer)
  flashTimer = setTimeout(() => {
    view?.dispatch({ effects: setFlashLineEffect.of(null) })
  }, 1500)
}

function openSearch() {
  if (!view) return
  openSearchPanel(view)
  view.focus()
}

function getCurrentText(): string | null {
  if (!view || props.file?.kind !== 'text') return null
  return view.state.doc.toString()
}

function triggerAskAi() {
  const payload = selectionBar.value.payload ?? captureCurrentSelection()
  if (!payload) return
  selectionBar.value.visible = false
  emit('ask-ai', {
    file_path: payload.filePath,
    start_line: payload.startLine,
    end_line: payload.endLine,
    start_offset: payload.startOffset,
    end_offset: payload.endOffset,
    quote_text: payload.quoteText,
    prefix_context: payload.prefixContext,
    suffix_context: payload.suffixContext,
  })
}

watch(
  () => [props.file?.id, props.file?.kind, props.ytext] as const,
  async () => {
    if (props.file?.kind === 'binary') {
      destroyEditor()
      await loadBinaryPreview()
    } else {
      revokeBinaryUrl()
      await nextTick()
      mountEditor()
    }
  },
  { immediate: true },
)

watch(
  () => props.readonly,
  ro => {
    if (!view) return
    view.dispatch({
      effects: [
        readOnlyCompartment.reconfigure(EditorState.readOnly.of(ro)),
        editableCompartment.reconfigure(EditorView.editable.of(!ro)),
      ],
    })
  },
)

watch(
  () => [props.collaborators, props.comments, props.diagnostics] as const,
  () => refreshDecorations(),
  { deep: true },
)

watch(
  () => ({
    showLineNumbers: paperSettings.showLineNumbers,
    highlightActiveLine: paperSettings.highlightActiveLine,
    spellcheck: paperSettings.spellcheck,
    wordWrap: paperSettings.wordWrap,
    tabSize: paperSettings.tabSize,
    autoCloseBrackets: paperSettings.autoCloseBrackets,
    showDiagnostics: paperSettings.showDiagnostics,
    showReviewMarks: paperSettings.showReviewMarks,
    showRemoteCursors: paperSettings.showRemoteCursors,
  }),
  next => {
    if (!view) return
    view.dispatch({
      effects: [
        lineNumbersCompartment.reconfigure(next.showLineNumbers ? lineNumbers() : []),
        activeLineCompartment.reconfigure(
          next.highlightActiveLine ? [highlightActiveLine(), highlightActiveLineGutter()] : [],
        ),
        spellcheckCompartment.reconfigure(EditorView.contentAttributes.of({ spellcheck: String(next.spellcheck) })),
        wordWrapCompartment.reconfigure(next.wordWrap ? EditorView.lineWrapping : []),
        tabSizeCompartment.reconfigure([
          EditorState.tabSize.of(next.tabSize),
          indentUnit.of(' '.repeat(next.tabSize)),
        ]),
        autoCloseCompartment.reconfigure(next.autoCloseBrackets ? autoCloseBracketsExtension : []),
      ],
    })
    refreshDecorations()
  },
)

onMounted(() => {
  if (props.file?.kind === 'text' && props.ytext && !view) {
    mountEditor()
  }
})

onBeforeUnmount(() => {
  if (awarenessTimer) clearTimeout(awarenessTimer)
  if (outlineTimer) clearTimeout(outlineTimer)
  if (flashTimer) clearTimeout(flashTimer)
  revokeBinaryUrl()
  destroyEditor()
})

function getCursorPosition(): { filePath: string; line: number; column: number } | null {
  if (!props.file || props.file.kind !== 'text') return null
  if (!view) return { filePath: props.file.path, line: cursorMeta.value.line || 1, column: cursorMeta.value.col || 1 }
  const head = view.state.selection.main.head
  const ln = view.state.doc.lineAt(head)
  return { filePath: props.file.path, line: ln.number, column: head - ln.from + 1 }
}

function triggerSynctexForward() {
  const pos = getCursorPosition()
  if (pos) emit('synctex-forward', pos)
}

defineExpose({ jumpToLine, openSearch, triggerReview, getCurrentText, getCursorPosition })
</script>

<template>
  <div ref="wrapRef" class="paper-editor-shell">
    <!-- Overleaf-Style Compact Open File Tabs Bar -->
    <div v-if="openTabs.length" class="ov-editor-tabs" role="tablist" :aria-label="bi('已打开的论文文件', 'Open paper files')">
      <div class="ov-tabs-scroll">
        <div
          v-for="tab in openTabs"
          :key="tab.id"
          class="ov-file-tab"
          :class="{ active: file?.id === tab.id }"
          role="tab"
          :aria-selected="file?.id === tab.id"
        >
          <button type="button" class="ov-file-tab-btn" :title="tab.path" @click="emit('select-tab', tab)">
            <span v-if="tab.is_main" class="ov-tab-main-dot" :title="bi('主编译入口', 'Main file')" aria-hidden="true" />
            <span>{{ fileBasename(tab.path) }}</span>
          </button>
          <button
            v-if="openTabs.length > 1"
            type="button"
            class="ov-file-tab-close"
            :aria-label="bi(`关闭 ${tab.path}`, `Close ${tab.path}`)"
            @click.stop="emit('close-tab', tab.id)"
          >
            ×
          </button>
        </div>
      </div>
      <span v-if="file?.kind === 'text'" class="ov-cursor-meta">
        Ln {{ cursorMeta.line }}, Col {{ cursorMeta.col }}
        <template v-if="cursorMeta.selectedChars"> · {{ cursorMeta.selectedChars }}</template>
      </span>
    </div>

    <div v-if="!file" class="ui-empty-inline paper-editor-empty">
      <p>{{ bi('从左侧文件树选择文件以开始编辑或预览。', 'Select a file from the left tree to edit or preview.') }}</p>
    </div>

    <div v-else-if="isBinaryFile" class="paper-binary-viewer">
      <div class="paper-binary-bar">
        <span class="ui-pill ui-pill-mono">{{ file.path }}</span>
        <span class="ui-pill ui-pill-neutral">{{ file.mime_type }}</span>
        <span class="ui-pill ui-pill-mono">{{ (file.size_bytes / 1024).toFixed(1) }} KiB</span>
      </div>
      <div v-if="binaryLoading" class="ui-empty-inline">
        <p>{{ bi('正在加载资源预览…', 'Loading asset preview…') }}</p>
      </div>
      <div v-else-if="binaryError" class="ui-empty-inline">
        <p>{{ binaryError }}</p>
      </div>
      <div v-else-if="isImageBinary && binaryPreviewUrl" class="paper-binary-stage">
        <img :src="binaryPreviewUrl" :alt="file.path" class="paper-binary-image" />
      </div>
      <div v-else-if="isPdfBinary && binaryPdf" class="paper-binary-pdf-stage">
        <PdfCanvas :file="binaryPdf" />
      </div>
      <div v-else class="ui-empty-inline">
        <p>{{ bi('该二进制资源已随论文保管并参与 XeLaTeX 编译，暂不支持浏览器内直接渲染。', 'This binary asset is bundled for XeLaTeX compilation and cannot be rendered inline.') }}</p>
      </div>
    </div>

    <template v-else>
      <!-- Overleaf-Style LaTeX Formatting & Action Toolbar -->
      <div
        v-if="paperSettings.showFormatToolbar"
        class="ov-format-toolbar"
        role="toolbar"
        :aria-label="bi('LaTeX 编辑工具栏', 'LaTeX formatting toolbar')"
      >
        <div class="ov-toolbar-formatting">
          <div class="ov-toolbar-group">
            <button type="button" class="ov-tool-btn" :disabled="readonly" :title="bi('撤销 (Ctrl+Z)', 'Undo (Ctrl+Z)')" @click="runUndo">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 14 4 9l5-5" /><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11" /></svg>
            </button>
            <button type="button" class="ov-tool-btn" :disabled="readonly" :title="bi('重做 (Ctrl+Y)', 'Redo (Ctrl+Y)')" @click="runRedo">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 14 5-5-5-5" /><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13" /></svg>
            </button>
          </div>

          <span class="ov-tool-divider" aria-hidden="true" />

          <div class="ov-toolbar-group">
            <button type="button" class="ov-tool-btn is-text" :disabled="readonly" :title="bi('插入章节 \\section{}', 'Insert \\section{}')" @click="wrapSelection('\\section{', '}', 'Section Title')">§</button>
            <button type="button" class="ov-tool-btn is-text" :disabled="readonly" :title="bi('加粗 \\textbf{}', 'Bold \\textbf{}')" @click="wrapSelection('\\textbf{', '}', 'text')"><b>B</b></button>
            <button type="button" class="ov-tool-btn is-text" :disabled="readonly" :title="bi('斜体 \\textit{}', 'Italic \\textit{}')" @click="wrapSelection('\\textit{', '}', 'text')"><i>I</i></button>
            <button type="button" class="ov-tool-btn is-text" :disabled="readonly" :title="bi('行内公式 $...$', 'Inline math $...$')" @click="wrapSelection('$', '$', 'x')">∑</button>
            <button type="button" class="ov-tool-btn is-text" :disabled="readonly" :title="bi('注释 / 取消注释行', 'Toggle line comment (%)')" @click="toggleLineComment">%</button>
          </div>

          <span class="ov-tool-divider" aria-hidden="true" />

          <div class="ov-toolbar-group">
            <button
              type="button"
              class="ov-tool-btn"
              :disabled="readonly"
              :title="bi('插入文献引用 \\citep{}', 'Insert citation \\citep{}')"
              @click="wrapSelection('\\citep{', '}', 'bibkey')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 11H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h3v6a4 4 0 0 1-4 4M20 11h-4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h3v6a4 4 0 0 1-4 4" /></svg>
            </button>
            <button
              type="button"
              class="ov-tool-btn"
              :disabled="readonly"
              :title="bi('插入插图环境', 'Insert figure environment')"
              @click="insertBlockSnippet('\n\\begin{figure}[htbp]\n  \\centering\n  \\includegraphics[width=0.48\\textwidth]{Fig1.pdf}\n  \\caption{Caption text.}\n  \\label{fig:new}\n\\end{figure}\n')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2" /><circle cx="8.5" cy="10" r="1.5" /><path d="m21 16-5-5-4 4-2-2-5 5" /></svg>
            </button>
            <button
              type="button"
              class="ov-tool-btn"
              :disabled="readonly"
              :title="bi('插入三线表环境', 'Insert table environment')"
              @click="insertBlockSnippet('\n\\begin{table}[htbp]\n  \\centering\n  \\caption{Table caption.}\n  \\label{tab:new}\n  \\begin{tabular}{lcc}\n    \\toprule\n    Column A & Column B & Column C \\\\\n    \\midrule\n    Item 1 & 0.00 & 1.00 \\\\\n    \\bottomrule\n  \\end{tabular}\n\\end{table}\n')"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M3 10h18M9 4v16M15 4v16" /></svg>
            </button>
            <button
              type="button"
              class="ov-tool-btn"
              :title="bi('搜索与替换 (Ctrl+F)', 'Find & Replace (Ctrl+F)')"
              @click="openSearch"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
            </button>
          </div>
        </div>

        <div class="ov-toolbar-right">
          <button
            v-if="hasSynctex"
            type="button"
            :aria-label="bi('定位 PDF', 'To PDF')"
            class="ov-tool-pill"
            :title="bi('定位当前源码行到右侧 PDF (Ctrl+Shift+J)', 'Jump from cursor line to PDF (Ctrl+Shift+J)')"
            @click="triggerSynctexForward"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" /><circle cx="12" cy="12" r="2.2" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3" /></svg>
            <span>{{ bi('定位 PDF', 'To PDF') }}</span>
          </button>
          <button
            type="button"
            :aria-label="bi('批注', 'Comment')"
            class="ov-tool-pill"
            :title="bi('对选中内容或当前行添加批注', 'Comment on selection or current line')"
            @click="triggerReview('comment', true)"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2Z" /></svg>
            <span>{{ bi('批注', 'Comment') }}</span>
          </button>
          <button
            type="button"
            :aria-label="bi('建议', 'Suggest')"
            class="ov-tool-pill is-accent"
            :title="bi('对选中内容或当前行提出改写建议', 'Propose rewrite suggestion')"
            @click="triggerReview('suggestion', true)"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" /></svg>
            <span>{{ bi('建议', 'Suggest') }}</span>
          </button>
          <span class="ov-mode-chip" :class="readonly ? 'is-readonly' : 'is-editing'">
            {{ readonly ? bi('只读审阅', 'Reviewing') : bi('源码编辑', 'Code') }}
          </span>
        </div>
      </div>

      <div class="paper-editor-stage">
        <div v-if="!syncReady" class="paper-editor-sync-veil" role="status">
          <span class="thinking-shimmer-text">{{ bi('正在同步最新协同文稿…', 'Syncing collaborative document…') }}</span>
        </div>
        <div
          ref="editorHost"
          class="paper-cm-host"
          :class="{ 'is-solid-caret': paperSettings.nonBlinkingCursor }"
          :style="{
            '--paper-editor-font': editorFonts[paperSettings.editorFont],
            '--paper-editor-font-size': `${paperSettings.fontSize}px`,
            '--paper-editor-line-height': String(paperSettings.lineHeight),
          }"
        />
      </div>

      <Transition name="paper-float-pill">
        <div
          v-if="selectionBar.visible"
          class="paper-selection-pill"
          :style="{ top: `${selectionBar.top}px`, left: `${selectionBar.left}px` }"
          role="toolbar"
          :aria-label="bi('审阅选区操作', 'Selection review actions')"
        >
          <button type="button" class="paper-sel-btn" @mousedown.prevent @click="triggerReview('comment')">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2Z" /></svg>
            <span>{{ bi('添加批注', 'Comment') }}</span>
          </button>
          <span class="paper-sel-sep" aria-hidden="true" />
          <button type="button" class="paper-sel-btn is-accent" @mousedown.prevent @click="triggerReview('suggestion')">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" /></svg>
            <span>{{ bi('修改建议', 'Suggest Edit') }}</span>
          </button>
          <span class="paper-sel-sep" aria-hidden="true" />
          <button type="button" class="paper-sel-btn is-ai" @mousedown.prevent @click="triggerAskAi">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9Z" /></svg>
            <span>{{ bi('问 AI', 'Ask AI') }}</span>
          </button>
        </div>
      </Transition>
    </template>
  </div>
</template>
