import { createWorker, OEM } from 'tesseract.js'
import type { PDFPageProxy } from 'pdfjs-dist/legacy/build/pdf.mjs'
import type { components } from '../types/generated'

// Tesseract may introduce spaces between CJK characters. Restore continuous
// words without changing Latin words, units, decimals or measurement spacing.
export function normalizeOcrText(text: string) {
  return text.trim().replace(/\s+/g, ' ')
    .replace(/(?<=\p{Script=Han}) +(?=\p{Script=Han})/gu, '')
    .replace(/ +(?=[，。；：！？、])/gu, '')
}

export async function scanPage(page: PDFPageProxy, signal: AbortSignal, update: (percent: number) => void) {
  const { width, height } = page.getViewport({ scale: 1 })
  const viewport = page.getViewport({ scale: Math.min(3, Math.sqrt(6400000 / (width * height))) })
  const canvas = document.createElement('canvas')
  canvas.width = Math.ceil(viewport.width)
  canvas.height = Math.ceil(viewport.height)
  await page.render({ canvas, viewport }).promise
  signal.throwIfAborted()
  const worker = await createWorker('eng+chi_sim', OEM.LSTM_ONLY, {
    workerPath: '/ocr/worker.min.js', corePath: '/ocr/tesseract-core-lstm.wasm.js',
    langPath: '/ocr', cacheMethod: 'none', workerBlobURL: false,
    logger: m => { if (m.status === 'recognizing text') update(Math.round(m.progress * 100)) },
  })
  try {
    signal.throwIfAborted()
    const { data } = await worker.recognize(canvas, {}, { blocks: true })
    signal.throwIfAborted()
    const rows: components['schemas']['PdfScan'][] = []
    for (const block of data.blocks || []) {
      for (const p of block.paragraphs) {
        const { x0, y0, x1, y1 } = p.bbox
        const text = normalizeOcrText(p.text)
        if (text && x1 > x0 && y1 > y0) rows.push({ text, box: [
          x0 / canvas.width, y0 / canvas.height, x1 / canvas.width, y1 / canvas.height,
        ] })
      }
    }
    return rows
  } finally {
    await worker.terminate()
  }
}
