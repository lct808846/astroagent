// Compare the server text with the PDF.js text layer. Some embedded math fonts
// expose punctuation in PDF.js. Accept these encodings only in a unique context.
function passageStart(content: string, needle: string, offset: number) {
  const exact = content.indexOf(needle, offset)
  if (exact >= 0 || needle.length < 12 || !/[≃≲]/.test(needle)) return exact
  const encoded = needle.replace(/≃/g, "'").replace(/≲/g, '.')
  const start = content.indexOf(encoded, offset)
  return start >= 0 && content.indexOf(encoded, start + 1) < 0 ? start : -1
}

export function matchPassages(layer: HTMLElement, sources: string[]) {
  const normalize = (text: string) => text.normalize('NFKC').replace(/[\s\u00ad]/g, '')
  let content = ''
  const spans = [...layer.querySelectorAll<HTMLElement>('span')].filter(el => !el.children.length).map(el => {
    const start = content.length
    content += normalize(el.textContent || '')
    return { el, start, end: content.length }
  })
  let offset = 0
  return sources.map(source => {
    const needle = normalize(source.replace(/\u00ad/g, '-'))
    if (!needle) return []
    const start = passageStart(content, needle, offset)
    if (start < 0) return []
    offset = start + needle.length
    return spans.filter(span => span.end > start && span.start < offset).map(span => span.el)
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
