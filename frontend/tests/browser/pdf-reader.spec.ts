import { expect, test } from '@playwright/test'

const paper = '00000000-0000-0000-0000-000000000071'
const job = '00000000-0000-0000-0000-000000000072'

function pdfFixture() {
  const stream = (color: string) => {
    const command = color + ' rg 0 0 240 300 re f\n'
    return '<< /Length ' + command.length + ' >>\nstream\n' + command + 'endstream'
  }
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 240 300] /Contents 5 0 R >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 240 300] /Contents 6 0 R >>',
    stream('1 0 0'), stream('0 0 1'),
  ]
  let bytes = '%PDF-1.4\n'
  const offsets = [0]
  objects.forEach((object, index) => {
    offsets.push(bytes.length)
    bytes += (index + 1) + ' 0 obj\n' + object + '\nendobj\n'
  })
  const xref = bytes.length
  bytes += 'xref\n0 7\n0000000000 65535 f \n'
  bytes += offsets.slice(1).map(offset => String(offset).padStart(10, '0') + ' 00000 n \n').join('')
  return Buffer.from(bytes + 'trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n' + xref + '\n%%EOF\n')
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('astroagent.locale', 'zh-CN') })
  await page.route('**/api/v1/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/v1/auth/session') return route.fulfill({ json: { user: { id: 'synthetic-reader', email: 'reader@example.org', username: 'Reader', admin: false }, csrf_token: 'fixture', idle_seconds: 3600, absolute_seconds: 7200 } })
    if (path === '/api/v1/papers/' + paper) return route.fulfill({ json: { paper: { can_download: false } } })
    if (path === '/api/v1/papers/' + paper + '/compiles/' + job + '/pdf') {
      return route.fulfill({ headers: { 'content-type': 'application/pdf', 'content-disposition': 'inline; filename="compiled.pdf"' }, body: pdfFixture() })
    }
    return route.fulfill({ json: {} })
  })
})

test('independent PDF.js reader displays local pages and zooms on mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 740 })
  await page.goto('/pdf-reader')
  await expect(page.locator('.pdf-reader h1')).toBeVisible()
  const writes: string[] = []
  page.on('request', req => { if (req.url().includes('/api/') && req.method() !== 'GET') writes.push(req.url()) })
  await page.locator('input[type=file]').setInputFiles({ name: 'two-pages.pdf', mimeType: 'application/pdf', buffer: pdfFixture() })
  const canvas = page.locator('.pdf-reader canvas')
  const pixel = () => canvas.evaluate((el: HTMLCanvasElement) => Array.from(el.getContext('2d')!.getImageData(10, 10, 1, 1).data))
  await expect(canvas).toBeVisible()
  await expect.poll(pixel).toEqual([255, 0, 0, 255])
  await page.locator('.pdf-page-jump input').fill('2')
  await page.locator('.pdf-page-jump input').press('Enter')
  await expect(canvas).toBeVisible()
  await expect.poll(pixel).toEqual([0, 0, 255, 255])
  const state = await canvas.evaluate((el: HTMLCanvasElement) => parseFloat(el.style.width))
  await page.locator('.pdf-zoom-actions button').last().click()
  await expect(canvas).toBeVisible()
  await expect.poll(() => canvas.evaluate((el: HTMLCanvasElement) => parseFloat(el.style.width))).toBeGreaterThan(state)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect(writes).toEqual([])
})

test('compiled PDF uses its protected preview on reload and does not grant download', async ({ page }) => {
  await page.goto('/pdf-reader?paper=' + paper + '&job=' + job)
  await expect(page.locator('.pdf-reader-title p')).toHaveText('compiled.pdf')
  await expect(page.locator('.pdf-reader canvas')).toBeVisible()
  await expect(page.locator('.pdf-reader-actions button')).toHaveCount(1)
  await page.reload()
  await expect(page.locator('.pdf-reader canvas')).toBeVisible()
  await expect(page.locator('.pdf-reader iframe')).toHaveCount(0)
})
