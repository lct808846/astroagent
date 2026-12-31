import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
import { PDFDocument } from 'pdf-lib'

interface BrowserDownloadReceipt {
  connected: boolean
  name: string
  retained?: boolean
}

test('chat and canvas downloads survive slow responses and asynchronous consumption for PDF, DOCX, PPTX and XLSX', async ({ page, request }) => {
  test.setTimeout(90000)
  page.setDefaultTimeout(15000)
  // Verify transport and busy state independently of UI transition timing.
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ reducedMotion: true })))
  // Real local Chromium download events and byte checks. The network payloads
  // are isolated transport fixtures; this is not an Office document renderer test.
  const pdf = await PDFDocument.create()
  pdf.addPage()
  const samples = [
    { name: '报告.pdf', type: 'application/pdf', body: Buffer.from(await pdf.save()) },
    { name: '报告.docx', type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', body: Buffer.from('PK fixture DOCX data') },
    { name: '报告.pptx', type: 'application/vnd.openxmlformats-officedocument.presentationml.presentation', body: Buffer.from('PK fixture PPTX data') },
    { name: '报告.xlsx', type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', body: Buffer.from('PK fixture XLSX data') },
  ]
  const created = await request.post('/api/v1/conversations', { data: { title: '下载协议验收' } })
  const cid = (await created.json()).id
  await page.goto('/conversations/' + cid)
  await page.getByRole('textbox', { name: '输入问题或任务' }).fill('合成Gaia查询：下载协议验收')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  const timeline = await (await request.get('/api/v1/conversations/' + cid + '/timeline')).json()
  const run = timeline.runs[0]
  const artifacts = samples.map(sample => {
    const id = randomUUID()
    return {
      id, run_id: run.id, kind: 'file', title: sample.name, path: 'results/' + sample.name,
      mime_type: sample.type, size_bytes: sample.body.length, binary: true, version: 1,
      sha256: '', added_lines: 0, removed_lines: 0, created_at: '',
      preview_url: '/api/v1/runs/' + run.id + '/artifacts/' + id + '/content',
    }
  })
  let pdfDownloadAttempts = 0
  for (let i = 0; i < artifacts.length; i++) {
    const artifact = artifacts[i]!
    const sample = samples[i]!
    await page.route('**' + artifact.preview_url + '*', async route => {
      const url = new URL(route.request().url())
      if (url.searchParams.has('preview_text')) {
        const body = sample.name.endsWith('.xlsx')
          ? JSON.stringify({ sheets: [{ name: 'QA', rows: [['key', 'value'], ['synthetic', 1]] }] })
          : 'Synthetic preview'
        return route.fulfill({ body, contentType: 'text/plain;charset=utf-8' })
      }
      if (i === 0 && url.searchParams.has('download')) {
        pdfDownloadAttempts++
        if (pdfDownloadAttempts === 1) {
          // A proxy or incomplete transfer may deliver a short but 200 response.
          // Never dispatch this as a successful download.
          return route.fulfill({ body: sample.body.subarray(0, 4), contentType: sample.type })
        }
        if (pdfDownloadAttempts === 2) {
          // Exceed the previous cloud-browser 15s observation window. A real
          // download arriving later must still be accepted with exact bytes.
          await new Promise<void>(resolve => setTimeout(resolve, 16000))
        }
      }
      return route.fulfill({
        body: sample.body, contentType: sample.type,
        headers: { 'Content-Disposition': 'attachment; filename="qa-file"' },
      })
    })
  }
  run.artifacts = artifacts
  await page.route('**/api/v1/conversations/' + cid + '/timeline', route => route.fulfill({ json: timeline }))
  await page.route('**/api/v1/runs/' + run.id, route => route.fulfill({ json: run }))
  await page.addInitScript(() => {
    // A Chromium download already accepted by the browser may succeed even
    // if the application revokes the URL immediately. Simulate a slower
    // browser-side consumer to expose that race as a deterministic regression.
    const receipts: BrowserDownloadReceipt[] = []
    Object.assign(window, { artifactDownloadReceipts: receipts })
    const revoked = new Set<string>()
    const revoke = URL.revokeObjectURL
    URL.revokeObjectURL = function (url: string) {
      revoked.add(url)
      return revoke.call(this, url)
    }
    const click = HTMLAnchorElement.prototype.click
    HTMLAnchorElement.prototype.click = function () {
      if (this.href.startsWith('blob:') && this.download) {
        const href = this.href
        const receipt: BrowserDownloadReceipt = { connected: this.isConnected, name: this.download }
        receipts.push(receipt)
        // The production CSP intentionally forbids fetch(blob:); the real
        // saved bytes are verified separately. Observe release timing instead.
        window.setTimeout(() => { receipt.retained = !revoked.has(href) }, 100)
      }
      return click.call(this)
    }
  })
  await page.reload()
  const checkDownload = async (name: string, body: Buffer, trigger: () => Promise<void>) => {
    const [download] = await Promise.all([page.waitForEvent('download', { timeout: 30000 }), trigger()])
    expect(download.suggestedFilename()).toBe(name)
    expect(readFileSync(await download.path()).equals(body)).toBe(true)
    await expect.poll(() => page.evaluate(filename => {
      const receipts = (window as unknown as { artifactDownloadReceipts: BrowserDownloadReceipt[] }).artifactDownloadReceipts
      return receipts.filter(receipt => receipt.name === filename).at(-1)
    }, name)).toMatchObject({ connected: true, retained: true })
  }
  const pdfCard = page.locator('.chat-deliverable-card').filter({ hasText: samples[0]!.name }).first()
  const pdfButton = pdfCard.locator('.chat-deliverable-download')
  const dispatched: string[] = []
  page.on('download', download => { dispatched.push(download.suggestedFilename()) })
  await pdfButton.click()
  await expect(page.getByText('接收到的文件不完整或格式不符，请重新下载。')).toBeVisible()
  await expect(pdfButton).toBeEnabled()
  expect(dispatched).toEqual([])
  for (const sample of samples) {
    const card = page.locator('.chat-deliverable-card').filter({ hasText: sample.name }).first()
    await expect(card).toBeVisible()
    await checkDownload(sample.name, sample.body, async () => {
      const button = card.locator('.chat-deliverable-download')
      await button.click()
      if (sample.name === samples[0]!.name) {
        await expect(button).toBeDisabled()
        await expect(button).toHaveAttribute('aria-busy', 'true')
        await expect(button.locator('.icon-download-spinner')).toBeVisible()
        await page.screenshot({ path: test.info().outputPath('download-busy.png') })
      }
    })
    await card.locator('.chat-deliverable-meta').click()
    await expect(page.locator('.canvas-spotlight .spotlight-meta')).toContainText(sample.name)
    await checkDownload(sample.name, sample.body, () => page.locator('.canvas-spotlight').getByRole('button', { name: '下载原件', exact: true }).click())
  }
  expect(dispatched).toEqual(samples.flatMap(sample => [sample.name, sample.name]))
  expect(pdfDownloadAttempts).toBe(3)

  // On medium-width desktops the open research canvas occupies the same grid
  // cell as the chat. A visible/accessible button can still be hit-tested as
  // part of the canvas if its right edge is covered. Verify a real pointer hit
  // and download while the canvas stays open at both affected widths.
  for (const width of [1280, 1024]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(page.locator('.conversation-layout')).toHaveAttribute('data-results-open', 'true')
    if (width === 1280) {
      // Restore only the old overlapping geometry, not the download implementation.
      // This proves why the visible chat button failed to receive the pointer click.
      const oldLayout = await page.addStyleTag({ content: `
        .conversation-layout.workbench[data-results-open="true"] > .chat-panel { margin-inline-end: 0 !important; }
        .conversation-layout.workbench[data-results-open="true"] > .results-panel { width: min(var(--inspector-width), 100%) !important; }
      ` })
      const covered = page.locator('.chat-deliverable-card').filter({ hasText: '报告.docx' }).first()
        .locator('.chat-deliverable-download')
      await covered.scrollIntoViewIfNeeded()
      await expect(covered).toBeVisible()
      await expect.poll(() => covered.evaluate(element => {
        const rect = element.getBoundingClientRect()
        return Boolean(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)?.closest('.results-panel'))
      })).toBe(true)
      await oldLayout.evaluate(element => element.parentNode?.removeChild(element))
    }
    for (const sample of samples.filter(s => /\.(docx|pptx)$/.test(s.name))) {
      const button = page.locator('.chat-deliverable-card').filter({ hasText: sample.name }).first()
        .locator('.chat-deliverable-download')
      await button.scrollIntoViewIfNeeded()
      await expect.poll(() => button.evaluate(element => {
        const rect = element.getBoundingClientRect()
        const target = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)
        return Boolean(target && element.contains(target))
      })).toBe(true)
      await checkDownload(sample.name, sample.body, () => button.click())
      await expect(page.locator('.conversation-layout')).toHaveAttribute('data-results-open', 'true')
    }
  }
  expect(dispatched).toEqual([
    ...samples.flatMap(sample => [sample.name, sample.name]),
    '报告.docx', '报告.pptx', '报告.docx', '报告.pptx',
  ])
})

test('normal-motion workbench never applies the download spinner animation to the page', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ reducedMotion: false })))
  await page.goto('/workbench')
  await expect(page.getByRole('textbox', { name: '\u8f93\u5165\u95ee\u9898\u6216\u4efb\u52a1' })).toBeVisible()
  const pageMotion = () => page.evaluate(() => ({
    name: getComputedStyle(document.documentElement).animationName,
    transform: getComputedStyle(document.documentElement).transform,
  }))
  expect(await pageMotion()).toEqual({ name: 'none', transform: 'none' })
  // Sample after several animation frames so an accidental continuous root
  // rotation cannot pass by momentarily returning to its initial angle.
  await page.waitForTimeout(350)
  expect(await pageMotion()).toEqual({ name: 'none', transform: 'none' })
})
