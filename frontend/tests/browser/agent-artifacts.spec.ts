import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import path from 'node:path'

interface Sample {
  title: string
  run_id: string
  preview_url: string
  mime_type: string
  source_file: string
}

test('switch between real PPTX, PDF, DOCX and PNG and download the originals', async ({ page, request }, info) => {
  const dir = process.env.ASTROAGENT_ACCEPTANCE_ARTIFACTS
  test.skip(!dir, 'Requires the isolated fit example and artifact manifest')
  const read = (name: string) => readFileSync(path.join(dir!, path.basename(name)))
  const items: Sample[] = JSON.parse(read('entries.json').toString('utf8'))
  const created = await request.post('/api/v1/conversations', { data: { title: '产物验收' } })
  const cid = (await created.json()).id
  await page.goto('/conversations/' + cid)
  await page.getByRole('textbox', { name: '输入问题或任务' }).fill('合成Gaia查询：文件验收')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  const timeline = await (await request.get('/api/v1/conversations/' + cid + '/timeline')).json()
  const run = timeline.runs[0]
  // Replay the saved authenticated responses without touching a development account.
  let holdPdf = false
  let releasePdf!: () => void
  const pdfGate = new Promise<void>(resolve => { releasePdf = resolve })
  for (const item of items) {
    item.preview_url = item.preview_url.replace(item.run_id, run.id)
    item.run_id = run.id
    await page.route('**' + item.preview_url + '*', async route => {
      if (holdPdf && item.title === 'fit.pdf') await pdfGate
      const text = route.request().url().includes('preview_text')
      return route.fulfill({
        body: read(text ? item.title + '.txt' : item.source_file),
        contentType: text ? 'text/plain;charset=utf-8' : item.mime_type,
      })
    })
  }
  run.artifacts = items
  await page.route('**/api/v1/conversations/' + cid + '/timeline', route => route.fulfill({ json: timeline }))
  await page.route('**/api/v1/runs/' + run.id, route => route.fulfill({ json: run }))
  await page.reload()
  const card = (name: string) => page.locator('.chat-deliverable-meta').filter({ hasText: name }).first()
  const preview = page.locator('.canvas-spotlight .spotlight-img')
  const width = () => preview.evaluate(el => (el as HTMLImageElement).naturalWidth)
  const checkDownload = async (name: string, click: () => Promise<void>) => {
    const item = items.find(f => f.title === name)!
    const [download] = await Promise.all([page.waitForEvent('download'), click()])
    expect(readFileSync(await download.path()).equals(read(item.source_file))).toBe(true)
  }
  await expect(card('fit.pptx')).toBeVisible()
  for (const name of ['fit.docx', 'fit.pdf', 'fit.pptx']) {
    const row = page.locator('.chat-deliverable-card').filter({ hasText: name }).first()
    await checkDownload(name, () => row.locator('.chat-deliverable-download').click())
  }
  await card('fit.pptx').click()
  await expect(page.locator('.chat-figure-grid')).toHaveCount(0)
  const dock = page.locator('.canvas-dock')
  await expect(dock.getByRole('tab')).toHaveCount(3)
  await expect(dock.getByRole('tab', { name: '预览' })).toHaveAttribute('aria-selected', 'true')
  await expect(page.locator('.deck-slide')).toBeVisible()
  await expect(page.locator('.deck-strip button')).toHaveCount(3)
  await page.getByRole('button', { name: '转到第 3 页' }).click()
  await expect(page.locator('.deck-text')).toContainText('斜率')
  await page.screenshot({ animations: 'disabled', path: info.outputPath('deck.png') })
  const panel = page.locator('#workbench-results')
  const originalWidth = (await panel.boundingBox())!.width
  await page.getByRole('button', { name: '最大化画布' }).click()
  await expect.poll(async () => (await panel.boundingBox())!.width).toBeGreaterThan(1200)
  await expect(page.locator('.deck-text')).toContainText('斜率')
  await expect.poll(async () => Math.abs((await dock.getByRole('tab', { name: '预览' }).boundingBox())!.width - await dock.evaluate(el => parseFloat(el.style.getPropertyValue('--sf-pill-w'))))).toBeLessThan(12)
  await page.screenshot({ animations: 'disabled', path: info.outputPath('maximized.png') })
  await page.keyboard.press('Escape')
  await expect.poll(async () => (await panel.boundingBox())!.width).toBe(originalWidth)
  await dock.getByRole('tab', { name: '来源' }).click()
  await expect(panel.locator('button.overview-row').filter({ hasText: /Gaia/i }).first()).toBeVisible()
  await card('fit.pdf').click()
  const canvas = page.locator('.canvas-spotlight canvas').first()
  await expect(canvas).toBeVisible()
  await expect(page.locator('.canvas-spotlight .spotlight-meta')).toContainText('fit.pdf')
  // With both artifacts present, wheel gestures over a PDF must reach the
  // surrounding canvas once the PDF itself cannot scroll any further.
  await page.setViewportSize({ width: 1440, height: 650 })
  const pdfScroll = panel.locator('.paper-mobile-pdf-scroll')
  const canvasBody = panel.locator('.canvas-body')
  await expect.poll(() => canvasBody.evaluate(el => el.scrollHeight - el.clientHeight)).toBeGreaterThan(0)
  await pdfScroll.evaluate(el => { el.scrollTop = el.scrollHeight })
  await canvasBody.evaluate(el => { el.scrollTop = 0 })
  await pdfScroll.hover({ position: { x: 60, y: 25 } })
  const beforeWheel = await canvasBody.evaluate(el => el.scrollTop)
  await page.mouse.wheel(0, 500)
  await expect.poll(() => canvasBody.evaluate(el => el.scrollTop)).toBeGreaterThan(beforeWheel)
  const switcher = panel.getByRole('tablist', { name: '切换焦点产物' })
  await expect(switcher).toBeInViewport()
  await page.screenshot({ animations: 'disabled', path: info.outputPath('fit-pdf-wheel-switcher.png') })
  await switcher.getByRole('tab', { name: /fit.pptx/ }).click()
  await expect(page.locator('.deck-slide')).toBeVisible()
  await card('fit.pdf').click()
  await expect(canvas).toBeVisible()
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.screenshot({ animations: 'disabled', path: info.outputPath('fit-pdf.png') })
  await card('fit.docx').click()
  await expect(page.locator('.canvas-spotlight .run-text')).toContainText('斜率')
  holdPdf = true
  const pendingPdf = page.waitForRequest(req => req.url().endsWith(items.find(f => f.title === 'fit.pdf')!.preview_url))
  await card('fit.pdf').click()
  await pendingPdf
  await card('fit.docx').click()
  releasePdf()
  await expect(page.locator('.canvas-spotlight .run-text')).toContainText('斜率')
  await expect(canvas).toHaveCount(0)
  await card('fit.pdf').click()
  await expect(canvas).toBeVisible()
  await dock.getByRole('tab', { name: /文件/ }).click()
  await expect(panel.getByRole('button', { name: /fit.png/ }).first()).toBeVisible()
  await expect(panel.getByText('fit_preview.png')).toHaveCount(0)
  await expect.poll(() => dock.evaluate(el => parseFloat(el.style.getPropertyValue('--sf-pill-x')))).toBeGreaterThan(100)
  await page.screenshot({ animations: 'disabled', path: info.outputPath('files.png') })
  await panel.getByRole('button', { name: /fit.png/ }).first().click()
  await expect(preview).toBeVisible()
  await expect.poll(width).toBe(640)
  await checkDownload('fit.png', () => page.locator('.spotlight-actions').getByRole('button', { name: '下载', exact: true }).click())
})

test('new PPT task focuses the final deck and keeps intermediate images private to Files', async ({ page, request }, info) => {
  const dir = process.env.ASTROAGENT_ACCEPTANCE_ARTIFACTS
  test.skip(!dir, 'Requires the isolated fit example and artifact manifest')
  const read = (name: string) => readFileSync(path.join(dir!, path.basename(name)))
  const items: Sample[] = JSON.parse(read('entries.json').toString('utf8'))
  const deck = items.filter(item => /\.(pptx|png)$/.test(item.title))
  const created = await request.post('/api/v1/conversations', { data: { title: '自动预览' } })
  const cid = (await created.json()).id
  let imageRequests = 0
  for (const f of deck) {
    await page.route('**/runs/*/artifacts/' + f.preview_url.split('/artifacts/')[1] + '*', route => {
      if (f.title === 'fit.png') imageRequests++
      const text = route.request().url().includes('preview_text')
      return route.fulfill({
        body: read(text ? f.title + '.txt' : f.source_file),
        contentType: text ? 'text/plain;charset=utf-8' : f.mime_type,
      })
    })
  }
  await page.route(/\/api\/v1\/runs\/[\da-f-]+$/, async route => {
    const response = await route.fetch()
    const run = await response.json()
    if (run.conversation_id === cid) {
      run.artifacts = deck.map(item => ({
        ...item, run_id: run.id, preview_url: item.preview_url.replace(item.run_id, run.id),
      }))
    }
    await route.fulfill({ response, json: run })
  })
  await page.goto('/conversations/' + cid)
  const input = page.getByRole('textbox', { name: '输入问题或任务' })
  const send = page.getByRole('button', { name: '发送问题', exact: true })
  await input.fill('合成Gaia查询，制作三页 PPT')
  await send.click()
  await expect(page.locator('.chat-deliverable-card')).toHaveCount(1)
  await expect(page.locator('.deck-slide')).toBeVisible()
  await expect(page.locator('.chat-figure-grid')).toHaveCount(0)
  expect(imageRequests).toBe(0)
  await page.screenshot({ animations: 'disabled', path: info.outputPath('ppt-only.png') })
  await page.getByRole('button', { name: '收起科研画布' }).click()
  await input.fill('合成Gaia查询，再做一份 PPT')
  await send.click()
  await expect(page.locator('.chat-deliverable-card')).toHaveCount(2)
  await expect(page.getByRole('button', { name: '打开科研画布' })).toBeVisible()
  await expect(page.locator('.deck-slide')).toHaveCount(0)
})

test('only a deliberate workspace script handoff reveals execution tools, with no implicit run', async ({ page, request }) => {
  const created = await request.post('/api/v1/conversations', { data: { title: '脚本验收' } })
  const cid = (await created.json()).id
  const file = {
    id: 'example', path: 'scripts/fit.py', current_version: 1, size_bytes: 9, sha256: '1234567890',
    author_kind: 'agent', mime_type: 'text/x-python', updated_at: new Date().toISOString(),
  }
  const api = '**/api/v1/conversations/' + cid
  await page.route(api + '/workspace/tree', route => route.fulfill({ json: { files: [file], folders: ['scripts'] } }))
  await page.route(api + '/workspace/files/example', route => route.fulfill({ json: {
    file, version: 1, content: 'print(42)', binary: false, truncated: false, total_lines: 1, versions: [],
  } }))
  let capabilities = 0
  let executions = 0
  await page.route('**/api/v1/sandbox/capabilities', route => {
    capabilities++
    return route.fulfill({ json: { environments: [] } })
  })
  await page.route(api + '/sandbox/runs', route => route.fulfill({ json: [{ exec_id: 'previous', outputs: [], stdout: 'old-log' }] }))
  await page.route(api + '/sandbox/execute', route => {
    executions++
    return route.fulfill({ json: { exec_id: 'current', exit_code: 0, outputs: [], stdout: '42', wall_ms: 1 } })
  })
  await page.goto('/conversations/' + cid)
  await page.getByRole('button', { name: '打开科研画布' }).click()
  await page.locator('.canvas-dock').getByRole('tab', { name: /文件/ }).click()
  await page.getByRole('button', { name: /scripts\/fit.py/ }).click()
  const handoff = page.getByRole('button', { name: '沙箱运行', exact: true })
  await expect(handoff).toBeVisible()
  await expect(page.locator('.ws-toolbar, .ws-folder-strip, .ws-tree')).toHaveCount(0)
  const back = page.getByRole('button', { name: '返回文件列表' })
  await expect(back).toBeVisible()
  await back.click()
  await expect(page.locator('.ws-viewer')).toHaveCount(0)
  await page.getByRole('button', { name: /scripts\/fit.py/ }).click()
  await expect(handoff).toBeVisible()
  expect(capabilities).toBe(0)
  await handoff.click()
  await expect(page.locator('.sb-code-input')).toHaveValue('print(42)')
  await expect(page.locator('.sb-path-input')).toHaveValue('scripts/fit.py')
  await expect(page.locator('.sb-output')).toHaveCount(0)
  expect(executions).toBe(0)
  await page.getByRole('button', { name: '在隔离沙箱运行' }).click()
  await expect(page.locator('.sb-output pre')).toHaveText('42')
  expect(executions).toBe(1)
})
