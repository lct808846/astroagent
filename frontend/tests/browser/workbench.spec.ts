import { test, expect } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import path from 'node:path'
import http from 'node:http'

test('production build: conversation, follow-up, complete table, preview, download and restore', async ({ page, browserName, browser }, testInfo) => {
  testInfo.annotations.push({ type: 'browser_version', description: browser.version() })
  const errors: string[] = []; page.on('pageerror', e => errors.push(e.message))
  const failedBundleReads: number[] = []
  page.on('response', response => {
    if (/\/api\/v1\/conversations\/[^/]+\/bundle$/.test(new URL(response.url()).pathname) && response.status() >= 500) {
      failedBundleReads.push(response.status())
    }
  })
  await page.goto('/workbench')
  await expect(page.locator('.starter-heading h2')).toBeVisible()
  if (process.env.ASTROAGENT_RECORD_DIR) { mkdirSync(process.env.ASTROAGENT_RECORD_DIR, { recursive: true }); await page.screenshot({ path: path.join(process.env.ASTROAGENT_RECORD_DIR, `${testInfo.project.name}-empty.png`) }) }
  await page.getByRole('button', { name: '新建会话', exact: true }).click()
  const question = page.getByRole('textbox', { name: '输入问题或任务' })
  await question.fill('合成验收：查询Gaia圆锥100个位置候选源。')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  const canvas = page.getByRole('complementary', { name: '科研画布' })
  await expect(canvas.getByRole('heading', { name: 'Gaia DR4 观测证据' })).toBeVisible()
  await page.locator('summary').filter({ hasText: /查看完整交付表格\s*100 行/ }).click()
  await expect(page.getByRole('cell', { name: '5853498713190525696', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '下一页' }).click()
  await expect(page.getByRole('cell', { name: '5853498713190525716', exact: true })).toBeVisible()
  await page.getByRole('button', { name: /^导出数据包/ }).click()
  const exportDialog = page.getByRole('dialog', { name: '导出数据包与快速预览图' })
  await exportDialog.getByLabel('自行散点图', { exact: true }).check()
  await exportDialog.getByLabel('视差直方图', { exact: true }).check()
  await exportDialog.getByLabel('观测颜色—星等图', { exact: true }).check()
  await exportDialog.getByRole('button', { name: '生成数据包与预览图' }).click()
  await exportDialog.getByRole('tab', { name: /自行散点图\.png/ }).click()
  const plot = exportDialog.getByRole('img', { name: '自行散点图.png', exact: true })
  await expect(plot).toBeVisible()
  if (process.env.ASTROAGENT_RECORD_DIR) { await plot.scrollIntoViewIfNeeded(); await page.screenshot({ path: path.join(process.env.ASTROAGENT_RECORD_DIR, `${testInfo.project.name}-preview.png`) }) }
  const downloadPromise = page.waitForEvent('download')
  await exportDialog.getByRole('button', { name: '下载 ZIP' }).click()
  const file = await downloadPromise; expect(file.suggestedFilename()).toBe('astroagent-results.zip')
  if (process.env.ASTROAGENT_RECORD_DIR) await file.saveAs(path.join(process.env.ASTROAGENT_RECORD_DIR, `${testInfo.project.name}-download.zip`))
  await exportDialog.getByText('关闭', { exact: true }).click()
  await expect(exportDialog).toBeHidden()
  await question.fill('只保留 RUWE≤1.4，其他条件不变，重新查询。')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  const filteredTable = page.locator('summary').filter({ hasText: /查看完整交付表格\s*51 行/ })
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toHaveCount(2)
  const inspect = page.getByRole('button', { name: '在科研画布查看结果', exact: true })
  // The streaming answer can already contain the final sentence while its
  // result row and action are not persisted yet. Wait for the intended turn.
  const followup = page.locator('article.turn').filter({ hasText: '只保留 RUWE≤1.4，其他条件不变，重新查询。' })
  const followupInspect = followup.getByRole('button', { name: '在科研画布查看结果', exact: true })
  await expect(followupInspect).toBeVisible()
  await expect(inspect).toHaveCount(2)
  await followupInspect.click()
  await expect(filteredTable).toBeVisible()
  const url = page.url(); await page.reload(); await expect(filteredTable).toBeVisible()
  expect(page.url()).toBe(url)
  await inspect.first().click()
  await expect(canvas.getByText('历史', { exact: true })).toBeVisible()
  if (process.env.ASTROAGENT_RECORD_DIR) await page.screenshot({ path: path.join(process.env.ASTROAGENT_RECORD_DIR, `${testInfo.project.name}-full.png`) })
  expect(failedBundleReads).toEqual([])
  expect(errors).toEqual([]); expect(browserName).toBe('chromium')
})

test('IME composition, automatic literature lookup, plain text titles, rename and delete', async ({ page }) => {
  await page.goto('/workbench'); await page.getByRole('button', { name: '新建会话', exact: true }).click()
  const input = page.getByRole('textbox', { name: '输入问题或任务' })
  await input.fill('请查找关于合成星团的 ADS 文献')
  await input.dispatchEvent('compositionstart'); await input.dispatchEvent('keydown', { key: 'Enter', isComposing: true })
  await expect(page.getByText('第 1 轮', { exact: true })).toHaveCount(0)
  await input.dispatchEvent('compositionend')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  await expect(page.getByRole('heading', { name: '<img src=x onerror="window.syntheticXss=true"> 合成论文标题' })).toBeVisible()
  expect(await page.evaluate(() => 'syntheticXss' in window)).toBe(false)
  const recentToggle = page.getByRole('button', { name: '最近', exact: true })
  await expect(recentToggle).toBeVisible()
  if (await recentToggle.getAttribute('aria-expanded') === 'false') await recentToggle.click()
  await expect(recentToggle).toHaveAttribute('aria-expanded', 'true')
  const currentActions = page.getByRole('navigation', { name: '本地会话' })
    .locator('.conversation-row.selected .conversation-item')
  await currentActions.click({ button: 'right' })
  await page.getByRole('menuitem', { name: '重命名' }).click(); await page.getByRole('textbox', { name: '会话名称' }).fill('我的文献核查')
  await page.getByRole('button', { name: '保存名称', exact: true }).click()
  await expect(page.getByRole('heading', { name: '我的文献核查' })).toBeVisible()
  await expect(currentActions).toContainText('我的文献核查')
  await page.reload()
  await expect(page.getByRole('heading', { name: '我的文献核查' })).toBeVisible()
  await currentActions.click({ button: 'right' })
  await page.getByRole('menuitem', { name: '删除会话' }).click(); await expect(page.getByRole('dialog')).toBeVisible()
  await page.getByRole('button', { name: '确认删除' }).click(); await expect(page).toHaveURL(new URL('/workbench', page.url()).href)
})

test('narrow viewport has usable panel navigation and no page overflow', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 }); await page.goto('/workbench')
  await page.getByRole('button', { name: '展开会话列表' }).click(); await page.getByRole('button', { name: '新建会话', exact: true }).click()
  const input = page.getByRole('textbox', { name: '输入问题或任务' }); await input.fill('合成Gaia圆锥查询')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: '打开科研画布' }).click()
  await expect(page.getByRole('heading', { name: 'Gaia DR4 观测证据' })).toBeVisible()
  await page.getByRole('button', { name: '收起科研画布' }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  const width = await page.evaluate(() => ({ body: document.body.scrollWidth, viewport: innerWidth })); expect(width.body).toBeLessThanOrEqual(width.viewport)
  if (process.env.ASTROAGENT_RECORD_DIR) await page.screenshot({ path: path.join(process.env.ASTROAGENT_RECORD_DIR, `${testInfo.project.name}-mobile.png`) })
})

test('backend connection error is explicit', async ({ page }) => {
  await page.route('**/api/v1/conversations', route => route.abort())
  await page.goto('/workbench'); await expect(page.getByRole('alert')).toContainText('连接已断开')
})

test('a rejected send clears the composer and retries the original question on explicit action', async ({ page }) => {
  await page.goto('/workbench'); await page.getByRole('button', { name: '新建会话', exact: true }).click()
  const sent: string[] = []
  const originalQuestion = '合成Gaia查询，验证重试'
  const nextDraft = '尚未发送的新草稿'
  await page.route(/\/api\/v1\/conversations\/[^/]+\/runs$/, async route => {
    sent.push(route.request().postDataJSON().message)
    if (sent.length === 1) return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'conversation_service_busy', message: '已有两个请求正在处理', retryable: true } }) })
    return route.continue()
  })
  const question = page.getByRole('textbox', { name: '输入问题或任务' })
  await question.fill(originalQuestion)
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('已有两个请求正在处理')
  await expect(question).toHaveValue('')
  expect(sent).toEqual([originalQuestion])
  await question.fill(nextDraft)
  await page.getByRole('button', { name: '重新发送', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  expect(sent).toEqual([originalQuestion, originalQuestion])
  await expect(question).toHaveValue(nextDraft)
})

test('a late initial list does not clear a send error after navigation', async ({ page, request }) => {
  const created = await (await request.post('/api/v1/conversations', { data: { title: '延迟列表测试' } })).json()
  let release!: () => void, started!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  const waiting = new Promise<void>(resolve => { started = resolve })
  await page.route('**/api/v1/conversations', async route => {
    if (route.request().method() === 'GET') { started(); await gate }
    await route.continue()
  }, { times: 1 })
  try {
    await page.goto(`/conversations/${created.id}`); await waiting
    await expect(page).toHaveURL(/conversations\/[0-9a-f-]+/)
    await page.route(/\/api\/v1\/conversations\/[^/]+\/runs$/, route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'conversation_service_busy', message: '已有两个请求正在处理', retryable: true } }) }))
    await page.getByRole('textbox', { name: '输入问题或任务' }).fill('测试异步加载')
    await page.getByRole('button', { name: '发送问题', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('已有两个请求正在处理')
    const initialList = page.waitForResponse(response => response.request().method() === 'GET' && response.url().endsWith('/api/v1/conversations'))
    release()
    await initialList
    await expect(page.getByRole('alert')).toContainText('已有两个请求正在处理')
  } finally { release() }
})

test('local static proxy keeps its API target and never returns SPA HTML for API errors', async ({ request, baseURL }) => {
  const missing = await request.get('/api/v1/nonexistent')
  expect(missing.status()).toBe(404); expect(missing.headers()['content-type']).toContain('application/json')
  const response = await new Promise<{status:number;body:string}>(resolve => {
    http.get({ host: '127.0.0.1', port: Number(new URL(baseURL!).port), path: '//example.invalid/api/v1/conversations' }, reply => {
      let body = ''; reply.on('data', chunk => body += chunk); reply.on('end', () => resolve({ status: reply.statusCode || 0, body }))
    })
  })
  expect(response.status).toBe(200); expect(Array.isArray(JSON.parse(response.body))).toBe(true)
})

test('new chat stays available during an agent run and background results remain in their originating chat', async ({ page }) => {
  const firstQuestion = '合成 ADS 文献 __wait__ 后台任务'
  const secondDraft = '另一独立会话草稿'
  await page.goto('/workbench')
  const question = page.getByRole('textbox', { name: '输入问题或任务' })
  await question.fill(firstQuestion)
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByRole('button', { name: '停止当前任务' })).toBeVisible()
  const original = page.url()
  expect(original).toMatch(/conversations\/[0-9a-f-]+/)
  const finished = page.waitForResponse(response => /\/api\/v1\/runs\/[^/]+$/.test(new URL(response.url()).pathname) && response.request().method() === 'GET', { timeout: 45000 })
  const newChat = page.locator('.new-conversation')
  await expect(newChat).toBeEnabled()
  await newChat.click()
  await expect(page).toHaveURL(/\/workbench$/)
  await expect(page.getByRole('button', { name: '停止当前任务' })).toHaveCount(0)
  await expect(question).toBeEnabled()
  await question.fill(secondDraft)
  await expect(page.getByRole('button', { name: '发送问题', exact: true })).toBeEnabled()
  await finished
  await expect(question).toHaveValue(secondDraft)
  await expect(page).toHaveURL(/\/workbench$/)
  await expect(page.getByText(firstQuestion, { exact: true })).toHaveCount(0)
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toHaveCount(0)
  const recent = page.getByRole('button', { name: '最近', exact: true })
  if (await recent.getAttribute('aria-expanded') === 'false') await recent.click()
  const originalId = new URL(original).pathname.split('/').pop()!
  const originalRow = page.locator('.conversation-row').filter({ has: page.locator('.conversation-item') })
  // Select the originating row by its preserved title (the submitted question or generated title).
  const bundle = await (await page.request.get('/api/v1/conversations/' + originalId + '/bundle')).json()
  await originalRow.filter({ hasText: bundle.conversation.title }).locator('.conversation-item').click()
  await expect(page).toHaveURL(original)
  await expect(page.getByText(firstQuestion, { exact: true })).toBeVisible()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  await newChat.click()
  await expect(question).toHaveValue(secondDraft)
})
