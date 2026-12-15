import { reactive, watch } from 'vue'
import type { PaperAiEditPref, PaperAiLanguagePref } from '../api/papers'

export type PaperTabSize = 2 | 4
export type PaperFontSize = 12 | 13 | 14 | 15 | 16
export type PaperLineHeight = 1.5 | 1.7 | 1.9

export interface PaperStudioSettings {
  // Editor
  editorFont: 'default' | 'consolas' | 'courier'
  snapshotMinutes: number
  synctex: boolean
  commandCompletion: boolean
  citeCompletion: boolean
  compileDelay: number
  pdfZoom: number
  defaultTemplate: 'aa' | 'zh_astro'
  spellcheck: boolean
  wordWrap: boolean
  autoCloseBrackets: boolean
  showLineNumbers: boolean
  highlightActiveLine: boolean
  showDiagnostics: boolean
  nonBlinkingCursor: boolean
  tabSize: PaperTabSize
  fontSize: PaperFontSize
  lineHeight: PaperLineHeight
  // Compiler & PDF
  autoOpenLogsOnError: boolean
  // Workspace & Collaboration
  showOutline: boolean
  showFormatToolbar: boolean
  showRemoteCursors: boolean
  showReviewMarks: boolean
  // AI Assistant (seamless model switching preserving thread context)
  aiModelId: string
  aiLanguage: PaperAiLanguagePref
  aiAllowExternalSearch: boolean
  aiEditPreference: PaperAiEditPref
}

const STORAGE_KEY = 'astroagent.paper_studio.settings.v1'

export const DEFAULT_PAPER_SETTINGS: PaperStudioSettings = {
  editorFont: 'default',
  snapshotMinutes: 0,
  synctex: true,
  commandCompletion: false,
  citeCompletion: false,
  compileDelay: 0,
  pdfZoom: 100,
  defaultTemplate: 'aa',
  spellcheck: false,
  wordWrap: true,
  autoCloseBrackets: true,
  showLineNumbers: true,
  highlightActiveLine: true,
  showDiagnostics: true,
  nonBlinkingCursor: false,
  tabSize: 2,
  fontSize: 13,
  lineHeight: 1.7,
  autoOpenLogsOnError: true,
  showOutline: true,
  showFormatToolbar: true,
  showRemoteCursors: true,
  showReviewMarks: true,
  aiModelId: '',
  aiLanguage: 'auto',
  aiAllowExternalSearch: true,
  aiEditPreference: 'review_first',
}

function loadInitialSettings(): PaperStudioSettings {
  const base: PaperStudioSettings = { ...DEFAULT_PAPER_SETTINGS }
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return base
    const parsed = JSON.parse(raw) as Partial<PaperStudioSettings>
    if (parsed.editorFont === 'consolas' || parsed.editorFont === 'courier') base.editorFont = parsed.editorFont
    if (typeof parsed.snapshotMinutes === 'number' && [0, 5, 15, 30, 60].includes(parsed.snapshotMinutes)) base.snapshotMinutes = parsed.snapshotMinutes
    for (const key of ['commandCompletion', 'citeCompletion', 'synctex'] as const) {
      if (typeof parsed[key] === 'boolean') base[key] = parsed[key]
    }
    if (typeof parsed.compileDelay === 'number' && [0, 5, 15, 30, 60].includes(parsed.compileDelay)) base.compileDelay = parsed.compileDelay
    if (typeof parsed.pdfZoom === 'number' && [75, 90, 100, 125, 150].includes(parsed.pdfZoom)) base.pdfZoom = parsed.pdfZoom
    if (parsed.defaultTemplate === 'zh_astro') base.defaultTemplate = 'zh_astro'
    if (typeof parsed.spellcheck === 'boolean') base.spellcheck = parsed.spellcheck
    if (typeof parsed.wordWrap === 'boolean') base.wordWrap = parsed.wordWrap
    if (typeof parsed.autoCloseBrackets === 'boolean') base.autoCloseBrackets = parsed.autoCloseBrackets
    if (typeof parsed.showLineNumbers === 'boolean') base.showLineNumbers = parsed.showLineNumbers
    if (typeof parsed.highlightActiveLine === 'boolean') base.highlightActiveLine = parsed.highlightActiveLine
    if (typeof parsed.showDiagnostics === 'boolean') base.showDiagnostics = parsed.showDiagnostics
    if (typeof parsed.nonBlinkingCursor === 'boolean') base.nonBlinkingCursor = parsed.nonBlinkingCursor
    if (parsed.tabSize === 2 || parsed.tabSize === 4) base.tabSize = parsed.tabSize
    if ([12, 13, 14, 15, 16].includes(Number(parsed.fontSize))) {
      base.fontSize = Number(parsed.fontSize) as PaperFontSize
    }
    if ([1.5, 1.7, 1.9].includes(Number(parsed.lineHeight))) {
      base.lineHeight = Number(parsed.lineHeight) as PaperLineHeight
    }
    if (typeof parsed.autoOpenLogsOnError === 'boolean') base.autoOpenLogsOnError = parsed.autoOpenLogsOnError
    if (typeof parsed.showOutline === 'boolean') base.showOutline = parsed.showOutline
    if (typeof parsed.showFormatToolbar === 'boolean') base.showFormatToolbar = parsed.showFormatToolbar
    if (typeof parsed.showRemoteCursors === 'boolean') base.showRemoteCursors = parsed.showRemoteCursors
    if (typeof parsed.showReviewMarks === 'boolean') base.showReviewMarks = parsed.showReviewMarks
    if (typeof parsed.aiModelId === 'string' && parsed.aiModelId.length <= 128) {
      base.aiModelId = parsed.aiModelId
    }
    if (parsed.aiLanguage === 'auto' || parsed.aiLanguage === 'zh' || parsed.aiLanguage === 'en_academic') {
      base.aiLanguage = parsed.aiLanguage
    }
    if (typeof parsed.aiAllowExternalSearch === 'boolean') {
      base.aiAllowExternalSearch = parsed.aiAllowExternalSearch
    }
    if (parsed.aiEditPreference === 'review_first' || parsed.aiEditPreference === 'direct_first') {
      base.aiEditPreference = parsed.aiEditPreference
    }
  } catch {
    // Ignore malformed localStorage entries
  }
  return base
}

const state = reactive<PaperStudioSettings>(loadInitialSettings())

watch(
  state,
  value => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(value))
    } catch {
      // Ignore storage quota errors
    }
  },
  { deep: true },
)

export function resetPaperSettings(): void {
  Object.assign(state, DEFAULT_PAPER_SETTINGS)
}

export function usePaperSettings(): {
  settings: PaperStudioSettings
  reset: () => void
} {
  return {
    settings: state,
    reset: resetPaperSettings,
  }
}
