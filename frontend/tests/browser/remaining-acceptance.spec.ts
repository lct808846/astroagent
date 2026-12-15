import { test, expect, type APIRequestContext } from '@playwright/test'
import { readFile } from 'node:fs/promises'

async function conversation(request: APIRequestContext, title: string) {
  const response = await request.post('/api/v1/conversations', { data: { title } })
  expect(response.status()).toBe(201)
  return response.json()
}

test('clipboard preserves the question and reports a denied copy', async ({ page, request }) => {
  const item = await conversation(request, '复制验收')
  const question = '合成查询第一行\n第二行 Gaia 5853498713190525696'
  const turn = await request.post(`/api/v1/conversations/${item.id}/turns`, { data: { message: question, client_request_id: crypto.randomUUID(), expected_revision: 0 } })
  expect(turn.status()).toBe(200)
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (value: string) => {
      const state = window as unknown as { copied: string; rejectCopy: boolean }
      if (state.rejectCopy) throw new Error('denied')
      state.copied = value
    } } })
  })
  await page.goto(`/conversations/${item.id}`)
  const bubble = await page.locator('.user-message').boundingBox()
  const container = await page.locator('.user-message-block').boundingBox()
  expect(bubble).not.toBeNull(); expect(container).not.toBeNull()
  expect(Math.abs((bubble!.x + bubble!.width) - (container!.x + container!.width))).toBeLessThan(4)
  await page.locator('.turn').first().getByRole('button', { name: '复制问题', exact: true }).click()
  expect(await page.evaluate(() => (window as unknown as { copied: string }).copied)).toBe(question)
  await page.evaluate(() => { (window as unknown as { rejectCopy: boolean }).rejectCopy = true })
  await page.locator('.turn').first().getByRole('button', { name: '复制问题', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('复制未完成')
})

test('pending response does not open results and manual close survives refresh', async ({ page }) => {
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  await page.route(/\/api\/v1\/conversations\/[^/]+\/runs$/, async route => { await gate; await route.continue() }, { times: 1 })
  try {
    await page.goto('/workbench')
    await page.getByRole('textbox', { name: '输入问题或任务' }).fill('合成 Gaia 查询')
    await page.getByRole('button', { name: '发送问题' }).click()
    await expect(page.getByText('正在处理，请稍候…')).toBeVisible()
    await expect(page.locator('.conversation-layout')).toHaveAttribute('data-results-open', 'false')
    release()
    await page.getByRole('button', { name: '核查与导出查询结果' }).click()
    await expect(page.getByRole('button', { name: '收起科研画布' })).toBeVisible()
    await page.getByRole('button', { name: '收起科研画布' }).click()
    await page.reload()
    await expect(page.locator('.conversation-layout')).toHaveAttribute('data-results-open', 'false')
  } finally { release() }
})

test('rename, pin and export a noncurrent conversation; cancel deletion', async ({ page, request }) => {
  const suffix = crypto.randomUUID().slice(0, 8)
  const firstTitle = `当前验收会话-${suffix}`, otherTitle = `其他验收会话-${suffix}`, renamedTitle = `已改名验收会话-${suffix}`
  const first = await conversation(request, firstTitle)
  const other = await conversation(request, otherTitle)
  const otherTurn = await request.post(`/api/v1/conversations/${other.id}/turns`, { data: { message: '导出验收问题', client_request_id: crypto.randomUUID(), expected_revision: 0 } })
  expect(otherTurn.status()).toBe(200)
  await page.goto(`/conversations/${first.id}`)
  const recentToggle = page.getByRole('button', { name: '最近', exact: true })
  await expect(recentToggle).toBeVisible()
  if (await recentToggle.getAttribute('aria-expanded') === 'false') await recentToggle.click()
  await expect(recentToggle).toHaveAttribute('aria-expanded', 'true')
  await page.getByRole('navigation', { name: '本地会话' }).getByText(otherTitle, { exact: true }).hover()
  await page.locator('.conversation-item').filter({ hasText: otherTitle }).click({ button: 'right' })
  await page.getByRole('menuitem', { name: '重命名' }).click()
  await page.getByRole('textbox', { name: '会话名称' }).fill(renamedTitle)
  await page.getByRole('button', { name: '保存名称' }).click()
  await expect(page.getByRole('heading', { name: firstTitle })).toBeVisible()
  await page.getByRole('navigation', { name: '本地会话' }).getByText(renamedTitle, { exact: true }).hover()
  await page.locator('.conversation-item').filter({ hasText: renamedTitle }).click({ button: 'right' })
  await page.getByRole('menuitem', { name: '置顶', exact: true }).click()
  await expect(page.locator('.conversation-row').first()).toContainText(renamedTitle)
  await page.getByRole('navigation', { name: '本地会话' }).getByText(renamedTitle, { exact: true }).hover()
  await page.locator('.conversation-item').filter({ hasText: renamedTitle }).click({ button: 'right' })
  await page.getByRole('menuitem', { name: '导出会话 JSON' }).click()
  const downloaded = page.waitForEvent('download')
  await page.getByRole('button', { name: '确认下载 JSON' }).click()
  const file = await downloaded
  const body = JSON.parse(await readFile((await file.path())!, 'utf8'))
  expect(body.conversation.id).toBe(other.id)
  expect(body.conversation.title).toBe(renamedTitle)
  expect(body.turns).toHaveLength(1)
  expect(body.turns[0].message).toBe('导出验收问题')
  await page.locator('.sidebar-recent-heading').hover()
  await page.getByRole('button', { name: '多选管理会话' }).click()
  await page.getByLabel(`选择会话 ${renamedTitle}`).check()
  await page.getByRole('button', { name: '删除所选会话' }).click()
  await expect(page.getByRole('dialog')).toContainText(renamedTitle)
  await page.getByRole('dialog').getByRole('button', { name: '取消' }).click()
  expect((await request.get(`/api/v1/conversations/${other.id}`)).status()).toBe(200)
})

test('settings refresh failure clears the previous ready status', async ({ page }) => {
  let calls = 0
  await page.route('**/api/v1/setup/status', async route => {
    calls++
    if (calls === 1) await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ configured: true, ready: true, message: '合成数据库已就绪', code: 'ready', database_version: 'test', database_schema: 6, vector_version: 'test' }) })
    else await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'database_unavailable', message: '合成读取失败', retryable: true } }) })
  })
  await page.goto('/settings?section=general')
  await expect(page.getByText('业务数据库已就绪', { exact: true })).toBeVisible()
  // The redesigned settings page reads status on entry; browser refresh is the
  // available retry trigger after the separate status-refresh control was removed.
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('合成读取失败')
  await expect(page.getByText('本机状态未确认', { exact: true })).toBeVisible()
  await expect(page.getByText('业务数据库已就绪')).toHaveCount(0)
})

test('bulk deletion preserves the failed item and returns after deleting the current item', async ({ page, request }) => {
  const suffix = crypto.randomUUID().slice(0, 8)
  const currentTitle = `待删当前-${suffix}`, failedTitle = `失败保留-${suffix}`
  const current = await conversation(request, currentTitle)
  const failed = await conversation(request, failedTitle)
  await page.route(`**/api/v1/conversations/${failed.id}`, async route => {
    if (route.request().method() === 'DELETE') await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'synthetic_failure', message: '合成删除失败', retryable: true } }) })
    else await route.continue()
  })
  await page.goto(`/conversations/${current.id}`)
  const selectChats = page.getByRole('button', { name: '多选管理会话' })
  await expect(selectChats).toBeEnabled()
  await selectChats.focus()
  await expect(selectChats).toBeFocused()
  await selectChats.press('Enter')
  await page.getByLabel(`选择会话 ${currentTitle}`).check()
  await page.getByLabel(`选择会话 ${failedTitle}`).check()
  await page.getByRole('button', { name: '删除所选会话' }).click()
  await expect(page.getByRole('dialog')).toContainText(currentTitle)
  await expect(page.getByRole('dialog')).toContainText(failedTitle)
  await page.getByRole('button', { name: '确认删除' }).click()
  await expect(page).toHaveURL(/\/workbench$/)
  await expect(page.getByRole('alert')).toContainText('合成删除失败')
  await expect(page.getByLabel(`选择会话 ${failedTitle}`)).toBeChecked()
  expect((await request.get(`/api/v1/conversations/${current.id}`)).status()).toBe(404)
  expect((await request.get(`/api/v1/conversations/${failed.id}`)).status()).toBe(200)
})

test('project navigation survives direct load and refresh without sending requests', async ({ page, request }) => {
  const response = await request.post('/api/v1/projects', { data: { name: `导航-${crypto.randomUUID().slice(0, 8)}` } })
  expect(response.status()).toBe(201)
  const project = await response.json()
  let writes = 0
  page.on('request', entry => {
    if (entry.method() === 'POST' && /\/(?:runs|turns)$|\/rag\/(answers|indexes)$/.test(new URL(entry.url()).pathname)) writes++
  })
  await page.goto(`/projects/${project.id}?manage=context`)
  await expect(page.getByRole('heading', { name: project.name, exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: '资料与数据' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('region', { name: '资料与数据' })).toBeVisible()
  await page.goto(`/projects/${project.id}/overview`)
  await expect(page.locator('.overview-chats')).toBeVisible()
  for (const suffix of ['/workflows', '/knowledge', '/rag', '/workflows/old-run', '/knowledge/old-doc']) {
    await page.goto(`/projects/${project.id}${suffix}`)
    await expect(page).toHaveURL(/\/workbench(?:\?|$)/)
    await expect(page.getByRole('textbox', { name: '输入问题或任务' })).toBeVisible()
  }
  expect(writes).toBe(0)
})

test('low-height compact layout keeps focused controls visible and input scrollable', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 500 })
  await page.emulateMedia({ reducedMotion: 'reduce', forcedColors: 'active' })
  await page.goto('/workbench')
  const input = page.getByRole('textbox', { name: '输入问题或任务' })
  await input.fill(Array.from({ length: 18 }, (_, index) => `合成测试第 ${index + 1} 行`).join('\n'))
  await input.focus()
  await expect(input).toBeFocused()
  const inputState = await input.evaluate(node => ({ height: node.clientHeight, scroll: node.scrollHeight, hidden: !!node.closest('[inert], [aria-hidden="true"]') }))
  expect(inputState.hidden).toBe(false)
  expect(inputState.scroll).toBeGreaterThan(inputState.height)
  await page.getByRole('button', { name: /打开(?:科研画布|结果栏)/ }).click()
  const close = page.getByRole('button', { name: '收起科研画布' })
  await expect(close).toBeVisible()
  await close.focus()
  expect(await close.evaluate(node => !!node.closest('[inert], [aria-hidden="true"]'))).toBe(false)
  await page.keyboard.press('Enter')
  await expect(input).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('reduced transparency disables large background blur', async ({ page }) => {
  const session = await page.context().newCDPSession(page)
  await session.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-transparency', value: 'reduce' }] })
  await page.goto('/workbench')
  expect(await page.evaluate(() => matchMedia('(prefers-reduced-transparency: reduce)').matches)).toBe(true)
  const header = page.locator('.workspace-header')
  const composer = page.locator('.composer')
  await expect(header).toHaveCSS('backdrop-filter', 'none')
  await expect(composer).toHaveCSS('backdrop-filter', 'none')
  await expect(page.getByRole('textbox', { name: '输入问题或任务' })).toBeVisible()
})

test('appearance performance settings persist and can be restored on a narrow screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/settings?section=appearance')
  await page.getByRole('button', { name: '一键性能模式' }).click()
  const root = page.locator('html')
  await expect(root).toHaveAttribute('data-glass', 'off')
  await expect(root).toHaveAttribute('data-astro-backdrop', 'off')
  await expect(root).toHaveAttribute('data-motion', 'reduced')
  await page.reload()
  await expect(root).toHaveAttribute('data-glass', 'off')
  await page.getByRole('button', { name: '恢复全部视觉质感' }).click()
  await expect(root).toHaveAttribute('data-glass', 'on')
  await expect(root).toHaveAttribute('data-astro-backdrop', 'on')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('sidebar toggles across compact and desktop boundaries without losing draft', async ({ page }) => {
  await page.goto('/workbench')
  for (const width of [980, 981, 1439, 1440]) {
    await page.setViewportSize({ width, height: 600 })
    await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))
    const input = page.getByRole('textbox', { name: '输入问题或任务' })
    await input.fill('侧栏切换时保留的草稿')
    const toggle = page.locator('.history-toggle')
    const initial = await toggle.getAttribute('aria-expanded')
    await toggle.click()
    await expect(toggle).toHaveAttribute('aria-expanded', initial === 'true' ? 'false' : 'true')
    expect(await page.evaluate(() => !!document.activeElement?.closest('[inert], [aria-hidden="true"]'))).toBe(false)
    if (width <= 980) await page.getByRole('button', { name: '关闭会话列表', exact: true }).click()
    else await toggle.click()
    await expect(input).toHaveValue('侧栏切换时保留的草稿')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
})
