import { preferences } from '../stores/workspacePreferences'
import { useI18n } from '../stores/locale'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import MarkdownIt, { type Token } from 'markdown-it'
import { defineComponent, h, onBeforeUnmount, ref, type VNodeChild } from 'vue'
import { safeLink } from '../api'

type MarkdownInstance = InstanceType<typeof MarkdownIt>
type BlockRule = Parameters<MarkdownInstance['block']['ruler']['before']>[2]
type InlineRule = Parameters<MarkdownInstance['inline']['ruler']['before']>[2]

const ASTRO_MACROS: Record<string, string> = {
  '\\sun': '\\odot',
  '\\earth': '\\oplus',
  '\\arcsec': '^{\\prime\\prime}',
  '\\arcmin': '^{\\prime}',
  '\\farcs': '.\\!^{\\prime\\prime}',
  '\\farcm': '.\\!^{\\prime}',
  '\\fdg': '.\\!^{\\circ}',
}

function isEscaped(src: string, index: number): boolean {
  let backslashes = 0
  for (let i = index - 1; i >= 0 && src.charCodeAt(i) === 0x5c; i--) backslashes++
  return backslashes % 2 === 1
}

const mathBlockRule: BlockRule = (state, startLine, endLine, silent) => {
  const startPos = state.bMarks[startLine]! + state.tShift[startLine]!
  const maxPos = state.eMarks[startLine]!
  if (state.sCount[startLine]! - state.blkIndent >= 4) return false
  const line = state.src.slice(startPos, maxPos)
  let openDelim: string
  let closeDelim: string
  if (line.startsWith('$$')) {
    openDelim = '$$'
    closeDelim = '$$'
  } else if (line.startsWith('\\[')) {
    openDelim = '\\['
    closeDelim = '\\]'
  } else {
    return false
  }

  const afterOpen = line.slice(openDelim.length)
  const sameLineClose = afterOpen.indexOf(closeDelim)
  if (sameLineClose !== -1 && afterOpen.slice(sameLineClose + closeDelim.length).trim() === '') {
    const content = afterOpen.slice(0, sameLineClose).trim()
    if (!content) return false
    if (silent) return true
    state.line = startLine + 1
    const token = state.push('math_block', 'math', 0)
    token.block = true
    token.content = content
    token.map = [startLine, state.line]
    return true
  }

  let nextLine = startLine + 1
  let closingLine = -1
  let closingSlice = ''
  while (nextLine < endLine) {
    const pos = state.bMarks[nextLine]! + state.tShift[nextLine]!
    const end = state.eMarks[nextLine]!
    const text = state.src.slice(pos, end)
    const idx = text.lastIndexOf(closeDelim)
    if (idx !== -1 && !isEscaped(text, idx) && text.slice(idx + closeDelim.length).trim() === '') {
      closingLine = nextLine
      closingSlice = text.slice(0, idx)
      break
    }
    nextLine++
  }
  if (closingLine === -1) return false
  if (silent) return true

  const parts: string[] = []
  if (afterOpen.trim()) parts.push(afterOpen)
  for (let i = startLine + 1; i < closingLine; i++) {
    parts.push(state.src.slice(state.bMarks[i]!, state.eMarks[i]!))
  }
  if (closingSlice.trim()) parts.push(closingSlice)
  const content = parts.join('\n').trim()
  if (!content) return false

  state.line = closingLine + 1
  const token = state.push('math_block', 'math', 0)
  token.block = true
  token.content = content
  token.map = [startLine, state.line]
  return true
}

const mathInlineRule: InlineRule = (state, silent) => {
  const src = state.src
  const pos = state.pos
  const max = state.posMax
  const ch = src.charCodeAt(pos)

  // Match \(...\) or \[...\]
  if (ch === 0x5c && pos + 1 < max) {
    const next = src.charCodeAt(pos + 1)
    const isParen = next === 0x28 // (
    const isBracket = next === 0x5b // [
    if (!isParen && !isBracket) return false
    const closeStr = isParen ? '\\)' : '\\]'
    let idx = pos + 2
    let found = -1
    while (idx < max - 1) {
      const candidate = src.indexOf(closeStr, idx)
      if (candidate === -1 || candidate >= max) break
      if (!isEscaped(src, candidate)) {
        found = candidate
        break
      }
      idx = candidate + 2
    }
    if (found === -1) return false
    const content = src.slice(pos + 2, found).trim()
    if (!content) return false
    if (!silent) {
      const token = state.push(isBracket ? 'math_block' : 'math_inline', 'math', 0)
      token.content = content
    }
    state.pos = found + 2
    return true
  }

  // Match $$...$$ or $...$
  if (ch !== 0x24) return false // '$'
  const isDouble = pos + 1 < max && src.charCodeAt(pos + 1) === 0x24
  if (isDouble) {
    let idx = pos + 2
    let found = -1
    while (idx < max - 1) {
      const candidate = src.indexOf('$$', idx)
      if (candidate === -1 || candidate >= max) break
      if (!isEscaped(src, candidate)) {
        found = candidate
        break
      }
      idx = candidate + 2
    }
    if (found === -1) return false
    const content = src.slice(pos + 2, found).trim()
    if (!content) return false
    if (!silent) {
      const token = state.push('math_block', 'math', 0)
      token.content = content
    }
    state.pos = found + 2
    return true
  }

  // Single $...$ inline math: disallow leading/trailing space or currency followed by digit
  if (pos + 1 >= max) return false
  const afterOpen = src.charCodeAt(pos + 1)
  if (afterOpen === 0x20 || afterOpen === 0x09 || afterOpen === 0x0a || afterOpen === 0x0d || afterOpen === 0x24) {
    return false
  }
  let idx = pos + 1
  let found = -1
  while (idx < max) {
    const code = src.charCodeAt(idx)
    if (code === 0x5c) {
      idx += 2
      continue
    }
    if (code === 0x0a) break
    if (code === 0x24) {
      const beforeClose = src.charCodeAt(idx - 1)
      const afterClose = idx + 1 < max ? src.charCodeAt(idx + 1) : 0
      const precededBySpace = beforeClose === 0x20 || beforeClose === 0x09
      const followedByDigit = afterClose >= 0x30 && afterClose <= 0x39
      const followedByDollar = afterClose === 0x24
      if (!precededBySpace && !followedByDigit && !followedByDollar) {
        found = idx
        break
      }
    }
    idx++
  }
  if (found === -1) return false
  const content = src.slice(pos + 1, found)
  if (!content.trim()) return false
  if (!silent) {
    const token = state.push('math_inline', 'math', 0)
    token.content = content
  }
  state.pos = found + 1
  return true
}

function renderMathHtml(source: string, displayMode: boolean): string {
  try {
    return katex.renderToString(source, {
      displayMode,
      throwOnError: false,
      trust: false,
      strict: 'ignore',
      output: 'htmlAndMathml',
      maxSize: 20,
      maxExpand: 200,
      macros: { ...ASTRO_MACROS },
    })
  } catch {
    return ''
  }
}

const databasePages = new Set(['/api/v1/library/translation-profile/export', '/catalogs', '/agriculture', '/images'])
const databaseId = '[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}'
const linkedResultPath = new RegExp(`^/conversations/${databaseId}\\?result=(?:compute&compute_task|plot&plot_run|tables&table_run)=${databaseId}$`, 'i')
const databaseVersion = '\\?version=[1-9]\\d*'
const databaseDetailPath = new RegExp(`^/(catalogs|agriculture|images)/${databaseId}(?:${databaseVersion})?$`, 'i')
const databaseFilePaths = [
  new RegExp(`^/api/v1/(catalogs|agriculture)/${databaseId}/original${databaseVersion}$`, 'i'),
  new RegExp(`^/api/v1/(catalogs|agriculture)/resources/${databaseId}/download$`, 'i'),
  new RegExp(`^/api/v1/catalogs/tasks/${databaseId}/download$`, 'i'),
  new RegExp(`^/api/v1/images/${databaseId}/(?:download|preview|thumb|cutout\\?[a-z0-9_=&+%.\\-]+)$`, 'i'),
]

const runArtifactContentPath = new RegExp(`^/api/v1/runs/${databaseId}/artifacts/${databaseId}/content(?:\\?download=1)?$`)

function answerLink(value: string): string | null {
  // Catalog citations are local even in historical answers with an invented origin.
  if (/^https?:\/\//i.test(value)) {
    try {
      const url = new URL(value)
      const path = url.pathname + url.search
      if (url.pathname.startsWith('/catalogs/') && databaseDetailPath.test(path)) return path
    } catch {
      return null
    }
  }
  if (runArtifactContentPath.test(value) || linkedResultPath.test(value) || databasePages.has(value) || databaseDetailPath.test(value) || databaseFilePaths.some(path => path.test(value))) {
    return value
  }
  return safeLink(value)
}

const markdown = new MarkdownIt({ html: false, linkify: true, typographer: false })
markdown.linkify.set({ fuzzyLink: false, fuzzyEmail: false, fuzzyIP: false })
markdown.block.ruler.before('fence', 'math_block', mathBlockRule, {
  alt: ['paragraph', 'reference', 'blockquote', 'list'],
})
markdown.inline.ruler.before('escape', 'math_inline', mathInlineRule)
markdown.validateLink = value => answerLink(value) !== null
const tags = new Set(['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'blockquote', 'strong', 'em', 's', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'a'])
type Frame = { tag: string; attributes: Record<string, unknown>; children: VNodeChild[] }

const MATH_CACHE_LIMIT = 256

function getCachedMath(cache: Map<string, string>, key: string): string | undefined {
  const hit = cache.get(key)
  if (hit !== undefined) {
    cache.delete(key)
    cache.set(key, hit)
  }
  return hit
}

function setCachedMath(cache: Map<string, string>, key: string, html: string) {
  if (!html || html.length >= 65536) return
  if (cache.has(key)) cache.delete(key)
  else if (cache.size >= MATH_CACHE_LIMIT) {
    const oldest = cache.keys().next().value
    if (oldest !== undefined) cache.delete(oldest)
  }
  cache.set(key, html)
}

const REFERENCE_LINK_DEF_RE = /^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*\S/m
const LIST_MARKER_RE = /^[ \t]{0,3}(?:[-*+]|\d{1,9}[.)])[ \t]+/
const FENCE_OPEN_RE = /^[ \t]{0,3}(`{3,}|~{3,})/

/**
 * Split streaming markdown into finalized top-level blocks and a mutable tail block.
 * Falls back to a single full block whenever reference-style link definitions are present
 * or a structural construct (fence, display math, list, blockquote, table) may still continue.
 */
function splitStableMarkdownBlocks(text: string): { stable: string[]; tail: string } {
  if (!text || text.length < 360 || REFERENCE_LINK_DEF_RE.test(text)) {
    return { stable: [], tail: text }
  }
  const lines = text.split('\n')
  if (lines.length < 4) return { stable: [], tail: text }

  const stable: string[] = []
  let blockStart = 0
  let fenceChar = ''
  let fenceLen = 0
  let mathClose: '' | '$$' | '\\]' = ''
  let blockHasList = false
  let blockHasQuote = false
  let blockHasTable = false

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!
    const trimmed = line.trim()

    if (fenceChar) {
      const closeMatch = line.match(/^[ \t]{0,3}(`{3,}|~{3,})[ \t]*$/)
      if (closeMatch && closeMatch[1]![0] === fenceChar && closeMatch[1]!.length >= fenceLen) {
        fenceChar = ''
        fenceLen = 0
      }
      continue
    }

    if (mathClose) {
      const closeIdx = line.lastIndexOf(mathClose)
      if (closeIdx !== -1 && !isEscaped(line, closeIdx) && line.slice(closeIdx + mathClose.length).trim() === '') {
        mathClose = ''
      }
      continue
    }

    if (trimmed === '') {
      // Look ahead for the next non-blank line; only freeze when a following block has started.
      let nextIdx = i + 1
      while (nextIdx < lines.length && lines[nextIdx]!.trim() === '') nextIdx++
      if (nextIdx >= lines.length) {
        // Trailing blank lines stay attached to the tail until the next block arrives.
        break
      }
      const nextLine = lines[nextIdx]!
      const nextTrimmed = nextLine.trim()
      const nextIndented = /^(?: {2,}|\t)/.test(nextLine)
      const continuesList = blockHasList && (nextIndented || LIST_MARKER_RE.test(nextLine))
      const continuesQuote = blockHasQuote && nextTrimmed.startsWith('>')
      const continuesTable = blockHasTable && nextTrimmed.startsWith('|')
      if (!nextIndented && !continuesList && !continuesQuote && !continuesTable) {
        const chunk = lines.slice(blockStart, i).join('\n')
        if (chunk.trim()) stable.push(chunk)
        blockStart = nextIdx
        blockHasList = false
        blockHasQuote = false
        blockHasTable = false
        i = nextIdx - 1
      }
      continue
    }

    const fenceMatch = line.match(FENCE_OPEN_RE)
    if (fenceMatch) {
      const marker = fenceMatch[1]!
      const ch = marker[0]!
      if (ch === '~' || !line.slice(line.indexOf(marker) + marker.length).includes('`')) {
        fenceChar = ch
        fenceLen = marker.length
        continue
      }
    }

    if (trimmed.startsWith('$$') || trimmed.startsWith('\\[')) {
      const open = trimmed.startsWith('$$') ? '$$' : '\\['
      const close = open === '$$' ? '$$' : '\\]'
      const after = trimmed.slice(open.length)
      const sameClose = after.indexOf(close)
      if (!(sameClose !== -1 && after.slice(sameClose + close.length).trim() === '')) {
        mathClose = close
      }
      continue
    }

    if (LIST_MARKER_RE.test(line)) blockHasList = true
    if (trimmed.startsWith('>')) blockHasQuote = true
    if (trimmed.startsWith('|') || trimmed.includes(' | ')) blockHasTable = true
  }

  const tail = lines.slice(blockStart).join('\n')
  return { stable, tail }
}

async function copyTextToClipboard(value: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(value)
      return true
    } catch {
      // Fall through to execCommand fallback.
    }
  }
  if (typeof document === 'undefined') return false
  const area = document.createElement('textarea')
  area.value = value
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  area.style.pointerEvents = 'none'
  document.body.appendChild(area)
  area.select()
  let ok: boolean
  try {
    ok = document.execCommand('copy')
  } catch {
    ok = false
  }
  document.body.removeChild(area)
  return ok
}

// eslint-disable-next-line vue/one-component-per-file -- private renderer sharing the markdown copy helpers
const MarkdownCodeBlock = defineComponent({
  name: 'MarkdownCodeBlock',
  props: {
    language: { type: String, required: true },
    code: { type: String, required: true },
  },
  setup(props) {
    const { bi } = useI18n()
    const copied = ref(false)
    let timer: number | null = null

    onBeforeUnmount(() => {
      if (timer !== null) {
        window.clearTimeout(timer)
        timer = null
      }
    })

    async function handleCopy() {
      const ok = await copyTextToClipboard(props.code.replace(/\n$/, ''))
      if (!ok) return
      copied.value = true
      if (timer !== null) window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        copied.value = false
        timer = null
      }, 1800)
    }

    return () => {
      const label = copied.value ? bi('已复制', 'Copied') : bi('复制代码', 'Copy')
      const icon = copied.value
        ? h('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, [h('path', { d: 'M5 13l4 4L19 7' })])
        : h('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, [
            h('rect', { x: '9', y: '9', width: '11', height: '11', rx: '2.5' }),
            h('path', { d: 'M15 9V6.5A2.5 2.5 0 0 0 12.5 4h-6A2.5 2.5 0 0 0 4 6.5v6A2.5 2.5 0 0 0 6.5 15H9' }),
          ])
      return h('div', { class: 'markdown-code' }, [
        h('div', { class: 'markdown-code-label' }, [
          h('span', { class: 'markdown-code-lang' }, props.language),
          h(
            'button',
            {
              type: 'button',
              class: ['markdown-code-copy', { 'is-copied': copied.value }],
              'aria-label': label,
              title: label,
              onClick: handleCopy,
            },
            [icon],
          ),
        ]),
        h('pre', [h('code', props.code)]),
      ])
    }
  },
})

// Build Vue text nodes and a finite set of elements. Never insert raw model HTML into the DOM.
function renderTokens(tokens: Token[], math: Map<string, string>): VNodeChild[] {
  const frames: Frame[] = [{ tag: 'div', attributes: {}, children: [] }]
  const append = (value: VNodeChild) => frames[frames.length - 1]!.children.push(value)
  for (const token of tokens) {
    if (token.type === 'inline') { renderTokens(token.children || [], math).forEach(append); continue }
    if (token.type === 'math_inline' || token.type === 'math_block') {
      if (preferences.math === 'off') { append(token.content); continue }
      const displayMode = token.type === 'math_block'
      const key = (displayMode ? 'block:' : 'inline:') + token.content
      let html = getCachedMath(math, key)
      if (html === undefined) {
        html = renderMathHtml(token.content, displayMode)
        setCachedMath(math, key, html)
      }
      if (html) {
        append(
          h(displayMode ? 'div' : 'span', {
            class: displayMode ? 'markdown-math-display' : 'markdown-math-inline',
            innerHTML: html,
          }),
        )
      } else {
        append(displayMode ? `$$${token.content}$$` : `$${token.content}$`)
      }
      continue
    }
    if (token.type === 'text' || token.type === 'html_inline' || token.type === 'html_block') { append(token.content); continue }
    if (token.type === 'code_inline') {
      const trimmed = token.content.trim()
      const href = /^https?:\/\/\S+$/i.test(trimmed) ? answerLink(trimmed) : null
      if (href && !frames.some(frame => frame.tag === 'a')) {
        append(
          h(
            'a',
            {
              class: 'markdown-code-link',
              href,
              target: '_blank',
              rel: 'noopener noreferrer',
              referrerpolicy: 'no-referrer',
            },
            [h('code', href.startsWith('/catalogs/') ? href : token.content)],
          ),
        )
      } else {
        append(h('code', token.content))
      }
      continue
    }
    if (token.type === 'fence' || token.type === 'code_block') {
      const language = token.info.trim().split(/\s+/)[0] || 'code'
      append(h(MarkdownCodeBlock, { language, code: token.content }))
      continue
    }
    if (token.type === 'image') { append(`[图片：${token.content || '未提供说明'}]`); continue }
    if (token.type === 'softbreak') { append('\n'); continue }
    if (token.type === 'hardbreak') { append(h('br')); continue }
    if (token.type === 'hr') { append(h('hr')); continue }
    if (token.nesting === 1) {
      let tag = tags.has(token.tag) ? token.tag : 'span'
      const attributes: Record<string, unknown> = {}
      if (tag === 'a') {
        const href = answerLink(String(token.attrGet('href') || ''))
        if (href) {
          attributes.href = href
          if (!linkedResultPath.test(href)) {
            attributes.target = '_blank'
            attributes.rel = 'noopener noreferrer'
            attributes.referrerpolicy = 'no-referrer'
          }
        }
        else tag = 'span'
      }
      if (tag === 'ol') {
        const start = Number(token.attrGet('start') || 1)
        if (Number.isSafeInteger(start)) attributes.start = start
      }
      if (tag === 'th' || tag === 'td') {
        const alignment = /^text-align:(left|right|center)$/.exec(String(token.attrGet('style') || ''))
        if (alignment) attributes.style = { textAlign: alignment[1] }
      }
      frames.push({ tag, attributes, children: [] })
    } else if (token.nesting === -1 && frames.length > 1) {
      const frame = frames.pop()!
      const element = h(frame.tag, frame.attributes, frame.children)
      append(frame.tag === 'table' ? h('div', { class: 'markdown-table', tabindex: 0, role: 'region', 'aria-label': '回答中的表格' }, [element]) : element)
    } else if (token.content) append(token.content)
  }
  return frames[0]!.children
}

// eslint-disable-next-line vue/one-component-per-file -- public renderer owns the private code block
export default defineComponent({
  name: 'MarkdownAnswer',
  props: {
    text: { type: String, required: true },
    streaming: { type: Boolean, default: false },
  },
  setup(props) {
    const math = new Map<string, string>()
    let cachedStableBlocks: Array<{ raw: string; nodes: VNodeChild[] }> = []
    let lastFullText = ''
    let lastFullNodes: VNodeChild[] | null = null

    return () => {
      const text = props.text
      if (!props.streaming) {
        cachedStableBlocks = []
        if (lastFullNodes !== null && lastFullText === text) {
          return h('div', { class: 'markdown-answer' }, lastFullNodes)
        }
        const nodes = renderTokens(markdown.parse(text, {}), math)
        lastFullText = text
        lastFullNodes = nodes
        return h('div', { class: 'markdown-answer' }, nodes)
      }

      lastFullNodes = null
      const { stable, tail } = splitStableMarkdownBlocks(text)
      if (!stable.length) {
        cachedStableBlocks = []
        return h('div', { class: 'markdown-answer' }, renderTokens(markdown.parse(text, {}), math))
      }

      const nextCache: Array<{ raw: string; nodes: VNodeChild[] }> = []
      const children: VNodeChild[] = []
      let prefixIntact = true
      for (let i = 0; i < stable.length; i++) {
        const block = stable[i]!
        const prev = prefixIntact ? cachedStableBlocks[i] : undefined
        if (prev && prev.raw === block) {
          nextCache.push(prev)
          children.push(...prev.nodes)
        } else {
          prefixIntact = false
          const nodes = renderTokens(markdown.parse(block, {}), math)
          nextCache.push({ raw: block, nodes })
          children.push(...nodes)
        }
      }
      cachedStableBlocks = nextCache
      if (tail) {
        children.push(...renderTokens(markdown.parse(tail, {}), math))
      }
      return h('div', { class: 'markdown-answer' }, children)
    }
  },
})
