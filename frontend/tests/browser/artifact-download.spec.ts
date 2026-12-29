import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
import { PDFDocument } from 'pdf-lib'

interface BrowserDownloadReceipt {
  connected: boolean
  name: string
  retained?: boolean
}

test('chat and canvas downloads survive asynchronous consumption for PDF, DOCX, PPTX and XLSX', async ({ page, request }) => {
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
  for (let i = 0; i < artifacts.length; i++) {
    const artifact = artifacts[i]!
    const sample = samples[i]!
    await page.route('**' + artifact.preview_url + '*', route => {
      const url = new URL(route.request().url())
      if (url.searchParams.has('preview_text')) {
        const body = sample.name.endsWith('.xlsx')
          ? JSON.stringify({ sheets: [{ name: 'QA', rows: [['key', 'value'], ['synthetic', 1]] }] })
          : 'Synthetic preview'
        return route.fulfill({ body, contentType: 'text/plain;charset=utf-8' })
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
    const [download] = await Promise.all([page.waitForEvent('download'), trigger()])
    expect(download.suggestedFilename()).toBe(name)
    expect(readFileSync(await download.path()).equals(body)).toBe(true)
    await expect.poll(() => page.evaluate(filename => {
      const receipts = (window as unknown as { artifactDownloadReceipts: BrowserDownloadReceipt[] }).artifactDownloadReceipts
      return receipts.filter(receipt => receipt.name === filename).at(-1)
    }, name)).toMatchObject({ connected: true, retained: true })
  }
  for (const sample of samples) {
    const card = page.locator('.chat-deliverable-card').filter({ hasText: sample.name }).first()
    await expect(card).toBeVisible()
    await checkDownload(sample.name, sample.body, () => card.locator('.chat-deliverable-download').click())
    await card.locator('.chat-deliverable-meta').click()
    await expect(page.locator('.canvas-spotlight .spotlight-meta')).toContainText(sample.name)
    await checkDownload(sample.name, sample.body, () => page.locator('.canvas-spotlight').getByRole('button', { name: '下载原件', exact: true }).click())
  }
})
