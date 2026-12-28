import type { PDFPageProxy } from 'pdfjs-dist/legacy/build/pdf.mjs'
import type { components } from '../types/generated'
import { matchFragments } from './pdfPassages'

export type Block = components['schemas']['PdfParagraph']
export type Rect = { x: number; y: number; w: number; h: number }
export type Line = Rect & { text: string; rotated?: boolean }
export type Region = Rect & { masks: Rect[]; lines: Line[]; index: number; heading: boolean }
export type Paper = { width: number; height: number; regions: Region[]; source: Line[]; translated: Line[]; missing: number[] }
export const paperFont = '"Noto Sans SC Variable", "PingFang SC", "Microsoft YaHei", sans-serif'

function union(a: Rect, b: Rect): Rect {
  const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y)
  return { x, y, w: Math.max(a.x + a.w, b.x + b.w) - x, h: Math.max(a.y + a.h, b.y + b.h) - y }
}

// A paragraph can continue at the top of the opposite column. Keep each
// contiguous run separate, so no mask crosses the gutter or an intervening plot.
export function runs(items: Line[]) {
  const rows: Rect[] = []
  for (const item of items) {
    const prev = rows.at(-1)
    if (prev && Math.abs(item.y + item.h - prev.y - prev.h) < Math.max(prev.h, item.h) * .48 &&
      item.x >= prev.x - 1 && item.x - prev.x - prev.w < item.h * 3) {
      Object.assign(prev, union(prev, item))
    } else rows.push({ ...item })
  }
  const groups: Rect[][] = []
  for (const row of rows) {
    const group = groups.at(-1)
    const last = group?.at(-1)
    if (group && last && row.y > last.y + last.h * .35 && row.y < last.y + last.h * 1.85 &&
      Math.abs(row.x - last.x) < Math.max(last.h, row.h) * 3.5) group.push(row)
    else groups.push([row])
  }
  return groups
}

function fit(ctx: CanvasRenderingContext2D, value: string, rect: Rect, size: number, heading: boolean) {
  const tokens = value.trim().match(/[a-zA-Z0-9.,+%−-]+|\S|\s+/gu) || []
  const weight = heading ? 600 : 400
  for (let font = size; font >= Math.min(5, size * .5); font -= .2) {
    ctx.font = weight + ' ' + font + 'px ' + paperFont
    const lines: string[] = []
    let line = '', used = 0
    let step = font * 1.26
    const capacity = Math.max(1, 1 + Math.floor((rect.h - font + .35) / step))
    for (const token of tokens) {
      const parts = ctx.measureText(token).width > rect.w ? Array.from(token) : [token]
      for (const part of parts) {
        const width = ctx.measureText(part).width
        if (used + width > rect.w && line) {
          if (/^[，、。；：！？）》】”’％,.;:!?%)]/.test(part)) {
            line += part
            used += width
            continue
          }
          const opener = line.match(/[（《【“‘(]$/)?.[0] || ''
          lines.push(line.slice(0, line.length - opener.length).trimEnd())
          line = opener
          used = ctx.measureText(opener).width
        }
        if (line || part.trim()) { line += part; used += width }
      }
      if (lines.length >= capacity) break
    }
    if (lines.length >= capacity) continue
    if (line.trim()) lines.push(line.trimEnd())
    if (lines.length > 1) step = Math.min(font * 1.62, (rect.h - font) / (lines.length - 1))
    const top = rect.y + Math.max(0, (rect.h - (lines.length - 1) * step - font) / 2)
    return lines.map((text, i) => ({ x: rect.x, y: top + i * step, w: Math.min(rect.w, ctx.measureText(text).width), h: font, text }))
  }
  return []
}

export function splitText(value: string, weights: number[]) {
  const cells = value.trim().split(/\s+/)
  if (cells.length === weights.length) return cells
  const chars = Array.from(value)
  let used = 0
  const total = weights.reduce((a, b) => a + b, 0)
  return weights.map((weight, index) => {
    const start = used
    if (index === weights.length - 1) return chars.slice(start).join('')
    used += Math.round(chars.length * weight / total)
    const near = chars.slice(Math.max(start, used - 6), used + 6)
    const boundary = near.findIndex(c => /[。！？；]/.test(c))
    if (boundary >= 0) used = Math.max(start, used - 6) + boundary + 1
    while (used < chars.length && (/[，。、；：！？）】]/.test(chars[used]) ||
      (/[a-z0-9]/i.test(chars[used - 1]) && /[a-z0-9]/i.test(chars[used])))) used++
    return chars.slice(start, used).join('')
  })
}

export async function composePaper(page: PDFPageProxy, blocks: Block[]): Promise<Paper> {
  const view = page.getViewport({ scale: 1 })
  const { width, height } = view
  const ctx = document.createElement('canvas').getContext('2d')!
  await document.fonts.load('12px ' + paperFont, blocks.map(b => b.translation).join('')).catch(() => {})
  const content = await page.getTextContent()
  const source: Line[] = []
  for (const item of content.items) {
    if (!('str' in item) || !item.str.trim() || !item.width) continue
    const [x, baseline] = view.convertToViewportPoint(item.transform[4], item.transform[5])
    const h = item.height * page.userUnit
    const w = item.width * page.userUnit
    if (h && w) source.push({ x, y: baseline - .82 * h, w, h, text: item.str, rotated: Math.abs(item.transform[1]) > .15 * h || Math.abs(item.transform[2]) > .15 * h })
  }
  const matched = matchFragments(source, item => item.text, blocks.map(block => block.source))
  const owners = new Map<Line, number>()
  for (const items of matched) for (const item of items) owners.set(item, (owners.get(item) || 0) + 1)
  const regions: Region[] = [], missing: number[] = []
  const replaced = new Map<Line, Line[]>()
  for (const [index, block] of blocks.entries()) {
    if (!block.translation) continue
    let items = matched[index]
    if (block.box) {
      const [x, y, r, b] = block.box
      items = [{ x: x * width, y: y * height, w: (r - x) * width, h: (b - y) * height, text: block.source }]
      source.push(...items)
    }
    // Correct only matched mathematical glyphs in the searchable text layer.
    // The visible equation still comes directly from the source page.
    for (const [glyph, encoded] of [['≃', "'"], ['≲', '.'], ['𝓁', '`'], ['ϖ', '$']]) {
      if (!block.source.includes(glyph) || items.some(item => item.text.includes(glyph))) continue
      const matches = items.filter(item => item.text.trim() === encoded)
      if (matches.length === 1) matches[0].text = glyph
    }
    if (block.translation === block.source) continue
    if (!items.length || view.rotation && !block.box || items.some(item => item.rotated || (owners.get(item) || 0) > 1)) { missing.push(index); continue }
    // Preserve stand-alone equations, as well as the right-aligned values of table rows.
    if (/[=≃∑∫]/u.test(block.source) && !/[A-Za-z]{5}/.test(block.source)) {
      // A short equation stays visible in the original typography, but if the
      // model provided a distinct translation it must not disappear from export.
      const normal = (value: string) => value.normalize('NFKC').replace(/\s/g, '')
      if (normal(block.translation) !== normal(block.source)) missing.push(index)
      continue
    }
    let value = block.translation
    const tail = items.at(-1)!
    if (items.length > 1 && /^[\d .,]+$/.test(tail.text) && value.endsWith(tail.text) &&
      tail.x - items.at(-2)!.x - items.at(-2)!.w > tail.h * 3 && Math.abs(items[0].y - tail.y) < tail.h) {
      value = value.slice(0, -tail.text.length)
      items = items.slice(0, -1)
    }
    const groups = runs(items)
    const pieces = splitText(value, groups.map(rows => rows.reduce((n, row) => n + row.w, 0)))
    const heading = /^\d+(?:\.\d+)*\.\s+[A-Z]/.test(block.source)
    const fragments = groups.map((masks, j) => {
      const rect = masks.reduce(union)
      const size = Math.min(heading ? 17 : 12, Math.max(...masks.map(line => line.h)) * (masks.length > 2 ? 1.08 : .96))
      // Two-level table headers often share a single translation block.
      const header = masks.length === 2 && pieces[j].match(/^(.+?[)）])\s+(.+\s.+)$/u)
      const inset = masks.length > 2 ? Math.min(3, rect.h * .045) : 0
      const flow = { ...rect, y: rect.y + inset, h: rect.h - inset * 2 }
      let lines: Line[]
      if (header) {
        const cells = items.filter(item => Math.abs(item.y - masks[1].y) < item.h * .4)
        const labels = header[2].replace(/(\d)\s+(?=[\u4e00-\u9fff])/gu, '$1').split(/\s+/)
        const title = fit(ctx, header[1], masks[0], size, heading)
        const fields = cells.map((cell, i) => fit(ctx, labels[i] || '', cell, size, heading))
        if (title.length && cells.length === labels.length && fields.every(field => field.length === 1)) {
          for (const [i, field] of fields.entries()) field[0].x += (cells[i].w - field[0].w) / 2
          lines = [...title, ...fields.flat()]
        } else {
          lines = fit(ctx, pieces[j], flow, size, heading)
        }
      } else {
        lines = fit(ctx, pieces[j], flow, size, heading)
      }
      return { ...rect, index, masks, heading, lines }
    })
    if (fragments.some(f => !f.lines.length)) missing.push(index)
    else {
      regions.push(...fragments)
      for (const item of items) replaced.set(item, [])
      replaced.set(items[0], fragments.flatMap(f => f.lines))
    }
  }
  const translated = source.flatMap(item => replaced.get(item) ?? [item])
  // Some chart labels are fragmented into individual letters by the server PDF
  // parser. Keep the visible original and retain any invariant tokens omitted
  // by the PDF.js text layer in the searchable output, without drawing duplicates.
  const normalize = (value: string) => value.normalize('NFKC').replace(/[\s\u00ad]/g, '')
  const searchText = normalize(translated.map(line => line.text).join(''))
  for (const block of blocks) {
    if (!block.translation || block.source !== block.translation || searchText.includes(normalize(block.translation))) continue
    translated.push({ x: 12, y: height - 12, w: Math.min(width - 24, Math.max(8, block.translation.length * 5)), h: 8, text: block.translation })
  }
  return { width, height, regions, source, translated, missing }
}
