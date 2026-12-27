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
  await expect(canvas.getByRole('tab', { name: '来源' })).toHaveAttribute('aria-selected', 'true')
  await canvas.getByRole('button', { name: /Gaia 星表查询/ }).click()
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
  const canvas = page.getByRole('complementary', { name: '科研画布' })
  const sourceTab = canvas.getByRole('tab', { name: '来源' })
  await expect(sourceTab).toHaveAttribute('aria-selected', 'true')
  await expect(canvas.getByRole('button', { name: /NASA ADS 文献检索/ })).toBeVisible()
  await canvas.getByRole('tab', { name: '预览' }).click()
  await expect(canvas.locator('.canvas-prov-pill')).toHaveCount(0)
  await expect(canvas.getByText('暂无生成文件或图表')).toBeVisible()
  await canvas.getByRole('button', { name: '收起科研画布' }).click()
  await page.getByRole('button', { name: '打开科研画布' }).click()
  await expect(sourceTab).toHaveAttribute('aria-selected', 'true')
  await canvas.getByRole('button', { name: /NASA ADS 文献检索/ }).click()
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

test('structured ADS records suppress only duplicate citation links, retaining independent web sources', async ({ page, request }) => {
  const created = await request.post('/api/v1/conversations', { data: { title: '来源去重验收' } })
  expect(created.ok()).toBeTruthy()
  const cid = (await created.json()).id
  await page.goto('/conversations/' + cid)
  await page.getByRole('textbox', { name: '输入问题或任务' }).fill('合成 ADS 文献')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  const url = '/api/v1/conversations/' + cid + '/bundle'
  let recordUrl = ''
  let searchUrl = ''
  const independent = 'https://ui.adsabs.harvard.edu/abs/another-record/abstract'
  const web = 'https://example.test/astronomy-report'
  await page.route('**' + url + '*', async route => {
    const response = await route.fetch()
    const bundle = await response.json()
    const res = bundle.turns.at(-1).response
    const batch = res.literature_results[0]
    recordUrl = new URL(batch.papers[0].source.url).href
    searchUrl = new URL(batch.source.url).href
    res.sources = [
      ...res.sources,
      { ...batch.papers[0].source, name: 'ADS duplicate record' },
      { ...batch.source, name: 'ADS duplicate query' },
      { ...batch.papers[0].source, url: independent, name: '独立 ADS 引用' },
      { ...batch.source, url: web, name: '独立网页引用' },
    ]
    await route.fulfill({ json: bundle })
  })
  await page.reload()
  const panel = page.getByRole('complementary', { name: '科研画布' })
  const open = page.getByRole('button', { name: '打开科研画布' })
  if (await open.isVisible()) await open.click()
  await panel.getByRole('tab', { name: '来源' }).click()
  await expect(panel.getByRole('button', { name: /NASA ADS 文献检索/ })).toBeVisible()
  await expect(panel.getByRole('link', { name: /独立 ADS 引用/ })).toHaveAttribute('href', independent)
  await expect(panel.getByRole('link', { name: /独立网页引用/ })).toHaveAttribute('href', web)
  expect(recordUrl).toBeTruthy()
  expect(searchUrl).toBeTruthy()
  await expect(panel.locator('a.overview-row').filter({ hasText: 'ADS duplicate' })).toHaveCount(0)
  const hrefs = await panel.locator('a.overview-row').evaluateAll(links => links.map(link => (link as HTMLAnchorElement).href))
  expect(hrefs).not.toContain(recordUrl)
  expect(hrefs).not.toContain(searchUrl)
  await panel.getByRole('button', { name: /NASA ADS 文献检索/ }).click()
  await expect(panel.getByRole('link', { name: /ADS 原始记录/ })).toHaveAttribute('href', recordUrl)
  await expect(panel.getByRole('link', { name: /ADS 检索来源/ })).toHaveAttribute('href', searchUrl)
})

test('narrow viewport has usable panel navigation and no page overflow', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 }); await page.goto('/workbench')
  await page.getByRole('button', { name: '展开会话列表' }).click(); await page.getByRole('button', { name: '新建会话', exact: true }).click()
  const input = page.getByRole('textbox', { name: '输入问题或任务' }); await input.fill('合成Gaia圆锥查询')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  await page.getByRole('button', { name: '打开科研画布' }).click()
  await expect(page.getByRole('tab', { name: '来源' })).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('button', { name: /Gaia 星表查询/ }).click()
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
  // Titles may repeat when several background tasks have the same goal.
  const originalRow = page.locator('.conversation-row').filter({
    has: page.locator('input[value="' + originalId + '"]'),
  })
  await originalRow.locator('.conversation-item').click()
  await expect(page).toHaveURL(original)
  await expect(page.getByText(firstQuestion, { exact: true })).toBeVisible()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  await newChat.click()
  await expect(question).toHaveValue(secondDraft)
})


test('starter questions insert natural discovery prompts without an installed catalog or sending a request', async ({ page }) => {
  await page.goto('/workbench')
  await expect(page.locator('.starter-heading h2')).toBeVisible()
  const catalogRequests: string[] = []
  await page.route('**/api/v1/catalogs**', async route => {
    catalogRequests.push(route.request().url())
    await route.abort()
  })
  const question = page.getByRole('textbox', { name: '输入问题或任务' })
  await expect(page.locator('.task-grid button')).toHaveCount(6)
  await page.getByRole('button', { name: '星表检索', exact: true }).click()
  await expect(question).toHaveValue(/天文数据库里有哪些星表/)
  await page.getByRole('button', { name: '数据分析', exact: true }).click()
  await expect(question).toHaveValue(/查看实际字段/)
  await page.getByRole('button', { name: '查看更多示例', exact: true }).click()
  await page.getByRole('button', { name: '星表交叉匹配', exact: true }).click()
  await expect(question).toHaveValue(/如果没有合适星表/)
  expect(catalogRequests).toEqual([])
  await expect(page.locator('article.turn')).toHaveCount(0)
})


for (const viewport of [{ width: 2048, height: 1174 }, { width: 1440, height: 900 }, { width: 390, height: 844 }]) {
  test(`more examples reveal below without moving the opening layout (${viewport.width}×${viewport.height})`, async ({ page }) => {
    await page.setViewportSize(viewport)
    await page.emulateMedia({ reducedMotion: viewport.width === 2048 ? 'no-preference' : 'reduce' })
    await page.goto('/workbench')
    const toggle = page.getByRole('button', { name: '查看更多示例', exact: true })
    await expect(toggle).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    await toggle.evaluate(async element => {
      await Promise.all(element.getAnimations().map(animation => animation.finished.catch(() => null)))
    })
    await toggle.scrollIntoViewIfNeeded()
    const positions = async () => page.locator('.starter-heading, .composer, .task-grid, .more-toggle').evaluateAll(elements =>
      elements.map(element => {
        const r = element.getBoundingClientRect()
        return [r.x, r.y, r.width, r.height]
      }),
    )
    const before = await positions()
    await toggle.click()
    await expect(page.locator('#extra-prompts button')).toHaveCount(5)
    await expect(page.locator('#extra-prompts')).toBeVisible()
    const after = await positions()
    expect(after.length).toBe(before.length)
    after.forEach((r, i) => r.forEach((value, j) => expect(Math.abs(value - before[i][j]), `position element ${i}, dimension ${j}`).toBeLessThanOrEqual(1)))
    await page.locator('#extra-prompts').evaluate(async element => {
      await Promise.all(element.getAnimations().map(animation => animation.finished.catch(() => null)))
    })
    const settled = await positions()
    settled.forEach((r, i) => r.forEach((value, j) => expect(Math.abs(value - before[i][j])).toBeLessThanOrEqual(1)))
    const extra = await page.locator('#extra-prompts').boundingBox()
    const row = await page.locator('.more-toggle').boundingBox()
    expect(extra!.y).toBeGreaterThanOrEqual(row!.y + row!.height - 1)
    // The absolute reveal must not clip the last item on a phone.
    await page.getByRole('button', { name: '星表交叉匹配', exact: true }).scrollIntoViewIfNeeded()
    await expect(page.getByRole('button', { name: '星表交叉匹配', exact: true })).toBeInViewport()
    await page.getByRole('button', { name: '收起示例', exact: true }).scrollIntoViewIfNeeded()
    await page.getByRole('button', { name: '收起示例', exact: true }).click()
    await expect(page.locator('#extra-prompts')).toBeHidden()
  })
}
