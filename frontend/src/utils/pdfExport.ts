import { PDFDocument, PDFName, PDFHexString, beginText, endText, setFontAndSize, setTextMatrix, showText, setTextRenderingMode, TextRenderingMode, type PDFPage } from 'pdf-lib'
import type { PDFPageProxy } from 'pdfjs-dist/legacy/build/pdf.mjs'
import { composePaper, paperFont, type Block, type Line, type Paper } from './pdfPaper'

export type Arrangement = 'translated' | 'horizontal' | 'vertical'
export type PageReader = (number: number) => Promise<PDFPageProxy | undefined>

// Visible glyphs are painted with the same bundled fonts as the reader. The
// non-painting Unicode layer keeps the flattened, script-free copy searchable.
function searchLayer(doc: PDFDocument) {
  const { context } = doc
  const mapping = context.register(context.flateStream(`/CIDInit /ProcSet findresource begin
12 dict begin begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /PaperUnicode def /CMapType 2 def
1 begincodespacerange <0000> <FFFF> endcodespacerange
1 beginbfrange <0000> <FFFF> <0000> endbfrange
endcmap CMapName currentdict /CMap defineresource pop end end`))
  const cid = context.register(context.obj({
    Type: 'Font', Subtype: 'CIDFontType0', BaseFont: 'STSong-Light', DW: 1000,
    CIDSystemInfo: { Registry: PDFHexString.of('41646F6265'), Ordering: PDFHexString.of('474231'), Supplement: 4 },
  }))
  const font = context.register(context.obj({ Type: 'Font', Subtype: 'Type0', BaseFont: 'STSong-Light',
    Encoding: 'UniGB-UCS2-H', DescendantFonts: [cid], ToUnicode: mapping }))
  return (page: PDFPage, lines: Line[], x: number, y: number) => {
    const name = PDFName.of('PaperSearch')
    page.node.setFontDictionary(name, font)
    page.pushOperators(beginText(), setTextRenderingMode(TextRenderingMode.Invisible))
    for (const line of lines) {
      const text = line.text.replace(/\p{Cc}/gu, ' ')
      if (!text) continue
      const hex = PDFHexString.fromText(text).asString().slice(4)
      page.pushOperators(setFontAndSize(name, line.h),
        setTextMatrix(line.w / (line.h * text.length), 0, 0, 1, x + line.x, page.getHeight() - y - line.y - .84 * line.h),
        showText(PDFHexString.of(hex)))
    }
    page.pushOperators(endText())
  }
}

function paint(ctx: CanvasRenderingContext2D, paper: Paper) {
  ctx.fillStyle = 'white'
  for (const part of paper.regions) {
    for (const r of part.masks) ctx.fillRect(r.x - .6, r.y - .6, r.w + 1.2, r.h + 1.35)
  }
  ctx.fillStyle = 'black'
  for (const part of paper.regions) {
    for (const line of part.lines) {
      ctx.font = (part.heading ? '600 ' : '400 ') + line.h + 'px ' + paperFont
      ctx.fillText(line.text, line.x, line.y + line.h * .84, line.w)
    }
  }
}

async function image(doc: PDFDocument, page: PDFPage, canvas: HTMLCanvasElement, w: number, h: number, x: number, y: number) {
  const blob = await new Promise<Blob>((resolve, reject) => canvas.toBlob(b => b ? resolve(b) : reject(), 'image/jpeg', .94))
  const jpg = await doc.embedJpg(await blob.arrayBuffer())
  page.drawImage(jpg, { x, y: page.getHeight() - y - h, width: w, height: h })
  await jpg.embed()
}

// A page may contain text in a rotated annotation, very tight table cell, or
// embedded font that cannot be safely mapped. Keep the original region visible
// and append the verified translated text rather than silently dropping it.
function supplementaryLines(ctx: CanvasRenderingContext2D, blocks: Block[], missing: number[], width: number, title: string) {
  const font = 11, gap = 15, margin = 24
  const lines: Line[] = []
  let y = margin
  const append = (text: string) => {
    ctx.font = '400 ' + font + 'px ' + paperFont
    let value = ''
    for (const char of Array.from(text)) {
      if (value && ctx.measureText(value + char).width > width - margin * 2) {
        lines.push({ x: margin, y, w: ctx.measureText(value).width, h: font, text: value })
        y += gap; value = ''
      }
      value += char
    }
    if (value) { lines.push({ x: margin, y, w: ctx.measureText(value).width, h: font, text: value }); y += gap }
  }
  append(title)
  y += 7
  for (const index of missing) {
    for (const line of blocks[index].translation.split('\n')) append(line)
    y += 8
  }
  return { lines, height: y + margin }
}

export async function exportPaper(options: {
  title: string; arrangement: Arrangement; first: number; last: number; getPage: PageReader
  read: (n: number) => Promise<Block[]>; progress: (n: number) => void; signal: AbortSignal
  incomplete: (n: number) => string; unmapped: (n: number) => string
  supplementTitle?: string; onSupplement?: (count: number) => void
}) {
  const { title, arrangement, first, last, getPage, read, signal } = options
  const doc = await PDFDocument.create()
  doc.setTitle(title)
  doc.setCreator('AstroAgent')
  const addText = searchLayer(doc)
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d', { alpha: false })!
  for (let n = first; n <= last; n++) {
    signal.throwIfAborted()
    options.progress(n)
    const blocks = await read(n)
    if (!blocks.length || blocks.some(b => !b.translation)) throw new Error(options.incomplete(n))
    const page = await getPage(n)
    if (!page) throw new Error(options.incomplete(n))
    const paper = await composePaper(page, blocks)
    const { width: w, height: h } = paper
    const dx = arrangement === 'horizontal' ? w + 12 : 0
    const dy = arrangement === 'vertical' ? h + 12 : 0
    const supplement = paper.missing.length ? supplementaryLines(ctx, blocks, paper.missing, w + dx, options.supplementTitle || 'Supplementary translation') : null
    const baseHeight = h + dy
    const extension = supplement ? Math.min(supplement.height, 5000) : 0
    const output = doc.addPage([w + dx, baseHeight + extension])
    const scale = Math.min(3, Math.sqrt(6000000 / (w * h)))
    canvas.width = Math.ceil(w * scale)
    canvas.height = Math.ceil(h * scale)
    await page.render({ canvas, viewport: page.getViewport({ scale }), background: 'white', annotationMode: 0 }).promise
    signal.throwIfAborted()
    if (dx || dy) {
      await image(doc, output, canvas, w, h, 0, 0)
      addText(output, paper.source, 0, 0)
    }
    ctx.setTransform(scale, 0, 0, scale, 0, 0)
    paint(ctx, paper)
    await image(doc, output, canvas, w, h, dx, dy)
    addText(output, paper.translated, dx, dy)
    if (supplement) {
      options.onSupplement?.(paper.missing.length)
      // Keep 21 original page associations; only very long supplements overflow
      // onto an additional page instead of creating an invalid giant raster.
      const sw = w + dx
      for (let top = 0; top < supplement.height; top += 5000) {
        signal.throwIfAborted()
        const sh = Math.min(5000, supplement.height - top)
        const targetPage = top === 0 ? output : doc.addPage([sw, sh])
        const yOffset = top === 0 ? baseHeight : 0
        const lines = supplement.lines.filter(line => line.y >= top && line.y < top + sh).map(line => ({ ...line, y: line.y - top }))
        const scale = Math.min(2, Math.sqrt(6000000 / (sw * sh)))
        canvas.width = Math.ceil(sw * scale); canvas.height = Math.ceil(sh * scale)
        ctx.setTransform(scale, 0, 0, scale, 0, 0); ctx.fillStyle = 'white'; ctx.fillRect(0, 0, sw, sh)
        ctx.fillStyle = 'black'
        for (const line of lines) { ctx.font = '400 ' + line.h + 'px ' + paperFont; ctx.fillText(line.text, line.x, line.y + line.h * .84, line.w) }
        await image(doc, targetPage, canvas, sw, sh, 0, yOffset)
        addText(targetPage, lines, 0, yOffset)
      }
    }
    canvas.width = 0
  }
  const bytes = await doc.save()
  signal.throwIfAborted()
  return new Blob([new Uint8Array(bytes)], { type: 'application/pdf' })
}
