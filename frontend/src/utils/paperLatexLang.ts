import { HighlightStyle, StreamLanguage, syntaxHighlighting } from '@codemirror/language'
import { EditorView } from '@codemirror/view'
import { tags } from '@lezer/highlight'

interface LatexState {
  inMath: '' | '$' | '$$' | '\\(' | '\\['
}

const SECTION_COMMANDS = new Set([
  'documentclass',
  'usepackage',
  'title',
  'author',
  'institute',
  'date',
  'abstract',
  'keywords',
  'maketitle',
  'part',
  'chapter',
  'section',
  'subsection',
  'subsubsection',
  'paragraph',
  'begin',
  'end',
  'input',
  'include',
  'bibliography',
  'bibliographystyle',
])

const REF_COMMANDS = new Set([
  'cite',
  'citep',
  'citet',
  'citeauthor',
  'citeyear',
  'ref',
  'eqref',
  'label',
  'url',
  'href',
  'includegraphics',
  'caption',
])

/** Lightweight LaTeX / BibTeX syntax tokenizer tailored for astronomy manuscripts. */
export const latexStreamLanguage = StreamLanguage.define<LatexState>({
  name: 'latex',
  startState: () => ({ inMath: '' }),
  token(stream, state) {
    if (stream.eatSpace()) return null

    // Comments
    if (stream.peek() === '%') {
      stream.skipToEnd()
      return 'comment'
    }

    // Display & inline math delimiters
    if (stream.match('$$')) {
      state.inMath = state.inMath === '$$' ? '' : '$$'
      return 'string'
    }
    if (stream.peek() === '$') {
      stream.next()
      state.inMath = state.inMath === '$' ? '' : '$'
      return 'string'
    }
    if (stream.match('\\[')) {
      state.inMath = '\\['
      return 'string'
    }
    if (stream.match('\\]')) {
      if (state.inMath === '\\[') state.inMath = ''
      return 'string'
    }
    if (stream.match('\\(')) {
      state.inMath = '\\('
      return 'string'
    }
    if (stream.match('\\)')) {
      if (state.inMath === '\\(') state.inMath = ''
      return 'string'
    }

    // BibTeX entry types (@ARTICLE, @BOOK, etc.)
    if (stream.sol() && stream.match(/^@[A-Za-z]+/)) {
      return 'keyword'
    }

    // Control sequences
    if (stream.peek() === '\\') {
      stream.next()
      if (stream.match(/^[A-Za-z@]+\*?/)) {
        const cmd = stream.current().slice(1).replace(/\*$/, '')
        if (SECTION_COMMANDS.has(cmd)) return 'keyword'
        if (REF_COMMANDS.has(cmd)) return 'link'
        return state.inMath ? 'atom' : 'variableName'
      }
      stream.next()
      return 'operator'
    }

    // Braces and brackets
    const ch = stream.peek()
    if (ch === '{' || ch === '}' || ch === '[' || ch === ']') {
      stream.next()
      return 'bracket'
    }
    if (ch === '&' || ch === '^' || ch === '_' || ch === '~') {
      stream.next()
      return 'operator'
    }

    if (state.inMath) {
      if (stream.match(/^[0-9]+(?:\.[0-9]+)?/)) return 'number'
      stream.next()
      return 'string'
    }

    // Consume plain text chunk cleanly
    stream.match(/^[^\\$%{}[\]&^_~\s]+/)
    return null
  },
})

/** Adaptive Editorial Observatory syntax palette driven by CSS variables across all 6 themes. */
export const observatoryLatexHighlight = syntaxHighlighting(
  HighlightStyle.define([
    { tag: tags.comment, color: 'var(--paper-syn-comment)', fontStyle: 'italic' },
    { tag: tags.keyword, color: 'var(--paper-syn-keyword)', fontWeight: '600' },
    { tag: tags.link, color: 'var(--paper-syn-ref)', fontWeight: '500' },
    { tag: tags.variableName, color: 'var(--paper-syn-cmd)' },
    { tag: tags.string, color: 'var(--paper-syn-math)' },
    { tag: tags.atom, color: 'var(--paper-syn-math)', fontWeight: '500' },
    { tag: tags.number, color: 'var(--paper-syn-number)' },
    { tag: tags.bracket, color: 'var(--paper-syn-bracket)' },
    { tag: tags.operator, color: 'var(--paper-syn-operator)' },
  ]),
)

export const observatoryEditorTheme = EditorView.theme({
  '&': {
    height: '100%',
    backgroundColor: 'transparent',
    color: 'var(--ink)',
    fontFamily: 'var(--paper-editor-font, var(--font-mono))',
    fontSize: 'calc(var(--paper-editor-font-size, 13px) * var(--font-scale, 1))',
  },
  '.cm-scroller': {
    overflow: 'auto',
    fontFamily: 'var(--paper-editor-font, var(--font-mono))',
    lineHeight: 'var(--paper-editor-line-height, 1.7)',
    padding: '12px 0 48px',
  },
  '.cm-content': {
    caretColor: 'var(--accent)',
    padding: '0 20px 0 6px',
  },
  '.cm-cursor, .cm-dropCursor': {
    borderLeftColor: 'var(--accent)',
    borderLeftWidth: '2px',
  },
  '.cm-selectionBackground, &.cm-focused .cm-selectionBackground, ::selection': {
    backgroundColor: 'color-mix(in srgb, var(--accent) 22%, transparent)',
  },
  '.cm-gutters': {
    backgroundColor: 'transparent',
    color: 'var(--ink-tertiary)',
    borderRight: '1px solid var(--line)',
    paddingRight: '6px',
    minWidth: '52px',
    userSelect: 'none',
  },
  '.cm-lineNumbers .cm-gutterElement': {
    padding: '0 8px 0 12px',
    fontVariantNumeric: 'tabular-nums',
    fontSize: '11.5px',
  },
  '.cm-activeLine': {
    backgroundColor: 'color-mix(in srgb, var(--accent) 5%, transparent)',
  },
  '.cm-activeLineGutter': {
    backgroundColor: 'transparent',
    color: 'var(--accent)',
    fontWeight: '600',
  },
  '.cm-panels': {
    backgroundColor: 'var(--surface-card)',
    color: 'var(--ink)',
    borderColor: 'var(--line)',
    zIndex: '6',
  },
  '.cm-panels.cm-panels-top': {
    borderBottom: '1px solid var(--line)',
  },
  '.cm-search': {
    display: 'flex',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: '6px',
    padding: '8px 14px',
    fontFamily: 'var(--font-ui)',
    fontSize: '12.5px',
  },
  '.cm-search input.cm-textfield': {
    backgroundColor: 'var(--surface-subtle)',
    color: 'var(--ink)',
    border: '1px solid var(--line-strong)',
    borderRadius: 'var(--radius-control)',
    padding: '4px 9px',
    fontSize: '12.5px',
    outline: 'none',
  },
  '.cm-search input.cm-textfield:focus': {
    borderColor: 'var(--accent)',
    boxShadow: '0 0 0 2px color-mix(in srgb, var(--accent) 22%, transparent)',
  },
  '.cm-search button.cm-button': {
    backgroundImage: 'none',
    backgroundColor: 'var(--surface-subtle)',
    color: 'var(--ink)',
    border: '1px solid var(--line-strong)',
    borderRadius: 'var(--radius-control)',
    padding: '4px 10px',
    fontSize: '12px',
    cursor: 'pointer',
  },
  '.cm-search button.cm-button:hover': {
    borderColor: 'var(--accent)',
    color: 'var(--accent)',
  },
  '.cm-searchMatch': {
    backgroundColor: 'color-mix(in srgb, var(--warning) 28%, transparent)',
    borderRadius: '3px',
  },
  '.cm-searchMatch.cm-searchMatch-selected': {
    backgroundColor: 'color-mix(in srgb, var(--accent) 34%, transparent)',
  },
  '.cm-line.cm-paper-jump-flash': {
    animation: 'paper-line-flash 1.4s cubic-bezier(0.16, 1, 0.3, 1)',
  },
  '.cm-line.cm-paper-error-line': {
    backgroundColor: 'color-mix(in srgb, var(--danger) 10%, transparent)',
  },
  '.cm-paper-comment-mark': {
    backgroundColor: 'color-mix(in srgb, var(--warning) 22%, transparent)',
    borderBottom: '1.5px solid color-mix(in srgb, var(--warning) 62%, transparent)',
    borderRadius: '2px',
  },
  '.cm-paper-suggestion-mark': {
    backgroundColor: 'color-mix(in srgb, var(--accent) 18%, transparent)',
    borderBottom: '1.5px dashed var(--accent)',
    borderRadius: '2px',
  },
  '.cm-paper-remote-selection': {
    borderRadius: '2px',
  },
})
