// Compare the server text with the PDF.js text layer. Some embedded math fonts
// expose punctuation in PDF.js. Accept these encodings only in a unique context.
function passageRange(content: string, source: string, offset: number) {
  const normalize = (text: string) => text.normalize('NFKC').replace(/\s/g, '')
  const needle = normalize(source.replace(/\u00ad/g, '-'))
  if (!needle) return null
  const start = content.indexOf(needle, offset)
  if (start >= 0) return { start, end: start + needle.length }
  // Known alternative encodings of embedded scientific fonts, or a discretionary
  // hyphen dropped by PDF.js. Only allow a unique whole-passage match.
  if (needle.length < 12 || !/[≃≲𝓁ϖ\u00ad]/u.test(source)) return null
  const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const encoded = Array.from(source.replace(/\s/g, '')).map(char => {
    if (char === '\u00ad') return '-?'
    const normal = normalize(char)
    const alternatives: Record<string, string> = { '≃': "'", '≲': '.', '𝓁': '`', 'ϖ': '$' }
    const alt = alternatives[char]
    return alt ? '(?:' + escape(normal) + '|' + escape(alt) + ')' : escape(normal)
  }).join('')
  const pattern = new RegExp(encoded, 'gu')
  pattern.lastIndex = offset
  const match = pattern.exec(content)
  if (!match || pattern.exec(content)) return null
  return { start: match.index, end: match.index + match[0].length }
}

export function matchPassages(layer: HTMLElement, sources: string[]) {
  const items = [...layer.querySelectorAll<HTMLElement>('span')].filter(el => !el.children.length)
  return matchFragments(items, el => el.textContent || '', sources)
}

export function matchFragments<T>(items: T[], read: (item: T) => string, sources: string[]) {
  const normalize = (text: string) => text.normalize('NFKC').replace(/[\s\u00ad]/g, '')
  let content = ''
  const spans = items.map(el => {
    const start = content.length
    content += normalize(read(el))
    return { el, start, end: content.length }
  })
  let offset = 0
  return sources.map(source => {
    const matched = passageRange(content, source, offset)
    if (!matched) return []
    offset = matched.end
    return spans.filter(span => span.end > matched.start && span.start < offset).map(span => span.el)
  })
}

export function passageLayout(layer: HTMLElement, matches: HTMLElement[][]) {
  const box = layer.getBoundingClientRect()
  const rows = matches.flatMap((spans, index) => spans.map((span, i) => {
    const rect = span.getBoundingClientRect()
    return { index, first: !i, x: (rect.left - box.left) / box.width,
      top: rect.top - box.top, bottom: rect.bottom - box.top }
  }))
  const starts = rows.filter(row => row.first)
  const columns = starts.filter(row => row.x < .25).length >= 2 &&
    starts.filter(row => row.x >= .49 && row.x < .65).length >= 2
  return { layer, columns, rows }
}

// A single paragraph can run from the bottom of the left column to the top
// of the right one. Compare its individual fragments, never its bounding box.
export function nearestPassage(layout: ReturnType<typeof passageLayout>, y: number, right: boolean) {
  let best = -1
  let distance = Infinity
  for (const row of layout.rows) {
    if (layout.columns && (row.x >= .49) !== right) continue
    const gap = Math.max(row.top - y, y - row.bottom, 0)
    if (gap < distance) {
      best = row.index
      distance = gap
    }
  }
  return best
}
