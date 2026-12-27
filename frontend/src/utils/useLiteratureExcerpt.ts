import { onBeforeUnmount, onMounted, ref, type Ref } from 'vue'

function elementAt(node: Node) {
  return node instanceof Element ? node : node.parentElement
}

export function useLiteratureExcerpt(root: Ref<HTMLElement | null>) {
  const excerpt = ref<{ text: string; page?: number }>()
  const anchor = ref<{ x: number; y: number; above: boolean }>()
  let located: Range | undefined
  function updatePosition() {
    anchor.value = undefined
    const selection = window.getSelection()
    const container = root.value
    if (!excerpt.value || !container || !selection?.rangeCount || selection.isCollapsed) return
    const range = selection.getRangeAt(0)
    if (!container.contains(range.commonAncestorContainer)) return
    const pdfScroller = elementAt(range.startContainer)?.closest('.paper-ipdf-scroller')
    const bounds = (pdfScroller || container).getBoundingClientRect()
    const top = Math.max(0, bounds.top)
    const bottom = Math.min(window.innerHeight, bounds.bottom)
    const left = Math.max(0, bounds.left)
    const right = Math.min(window.innerWidth, bounds.right)
    const visible = [...range.getClientRects()].filter(rect => rect.width > 0 && rect.height > 0 && rect.bottom > top && rect.top < bottom && rect.right > left && rect.left < right)
    if (!visible.length) return
    const first = visible[0]
    const last = visible[visible.length - 1]
    // Place outside the selection, favoring the end of the highlighted passage.
    // On a clipped or scrolled page the popup disappears instead of lingering.
    const above = last.bottom + 54 > bottom && first.top - 54 >= top
    const edge = above ? first : last
    const x = (Math.max(left, edge.left) + Math.min(right, edge.right)) / 2
    const y = above ? Math.max(top + 44, edge.top - 8) : Math.min(bottom - 44, edge.bottom + 8)
    anchor.value = { x, y, above }
  }
  function updateSelection() {
    excerpt.value = undefined
    anchor.value = undefined
    const selection = window.getSelection()
    if (!root.value || !selection?.rangeCount || selection.isCollapsed) return
    const range = selection.getRangeAt(0)
    if (range === located || !root.value.contains(range.commonAncestorContainer)) return
    located = undefined
    const start = elementAt(range.startContainer)
    const end = elementAt(range.endContainer)
    const abstract = start?.closest('.lit-abstract-text')
    if (abstract?.contains(range.endContainer)) {
      const fragment = range.cloneContents()
      // Keep a single copy of each formula in the plain-text note.
      for (const math of fragment.querySelectorAll('.katex')) {
        const tex = math.querySelector('annotation')?.textContent
        if (tex) math.replaceWith('$' + tex + '$')
      }
      const text = fragment.textContent?.replace(/\s+/g, ' ').trim()
      if (text) excerpt.value = { text }
    } else if (start?.closest('.pdf-text')?.contains(end ?? null)) {
      const page = Number(start.closest<HTMLElement>('[data-page]')?.dataset.page)
      const text = selection.toString().replace(/\s+/g, ' ').trim()
      if (text && page) excerpt.value = { text, page }
    }
    updatePosition()
  }
  onMounted(() => {
    document.addEventListener('selectionchange', updateSelection)
    document.addEventListener('scroll', updatePosition, { capture: true, passive: true })
    window.addEventListener('resize', updatePosition)
  })
  onBeforeUnmount(() => {
    document.removeEventListener('selectionchange', updateSelection)
    document.removeEventListener('scroll', updatePosition, true)
    window.removeEventListener('resize', updatePosition)
  })

  function locate(text: string) {
    const abstract = root.value?.querySelector('.lit-abstract-text')
    if (!abstract) return false
    const walker = document.createTreeWalker(abstract, NodeFilter.SHOW_TEXT)
    const parts: { node: Node; start: number; end: number; formula: boolean }[] = []
    let content = ''
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const math = node.parentElement?.closest('.katex')
      const tex = math?.querySelector('annotation')?.textContent
      if (tex && parts.at(-1)?.node === math) continue
      const start = content.length
      content += tex ? '$' + tex + '$' : node.textContent ?? ''
      parts.push({ node: tex && math ? math : node, start, end: content.length, formula: !!tex })
    }
    const normalized = content.replace(/\s+/g, ' ')
    const start = normalized.indexOf(text)
    if (start < 0) return false
    const offset = (position: number) => {
      let index = 0
      for (let i = 0; i < position; i++) {
        if (/\s/.test(content[index] ?? '')) {
          while (/\s/.test(content[index] ?? '')) index++
        } else index++
      }
      return index
    }
    const from = offset(start)
    const to = offset(start + text.length)
    const first = parts.find(part => part.end > from)
    const last = parts.find(part => part.end >= to)
    if (!first || !last) return false
    const range = document.createRange()
    if (first.formula) range.setStartBefore(first.node)
    else range.setStart(first.node, from - first.start)
    if (last.formula) range.setEndAfter(last.node)
    else range.setEnd(last.node, to - last.start)
    const selection = window.getSelection()
    selection?.removeAllRanges()
    located = range
    selection?.addRange(range)
    const scroll = root.value
    if (scroll) scroll.scrollTop += range.getBoundingClientRect().top - scroll.getBoundingClientRect().top - scroll.clientHeight / 3
    return true
  }

  return { excerpt, anchor, locate }
}
