import { test, expect } from '@playwright/test'

test('reasoning selector follows model capability and sends the actual requested level', async ({ page }) => {
  const conversations = new Map<string, string>()
  const sent: Array<{ model?: string; reasoning_effort?: string }> = []
  await page.route('**/api/v1/models', route => route.fulfill({
    json: { configured: true, default_model: 'synthetic-model', models: [
      { id: 'synthetic-model', label: 'Synthetic reasoning', icon: 'deepseek', reasoning_efforts: ['auto', 'low', 'high', 'max'] },
      { id: 'synthetic-plain', label: 'Synthetic plain', icon: 'openai', reasoning_efforts: [] },
    ] },
  }))
  page.on('request', request => {
    if (request.method() === 'POST' && /\/conversations\/[^/]+\/runs$/.test(new URL(request.url()).pathname))
      sent.push(request.postDataJSON())
  })
  await page.goto('/workbench')
  const selector = page.getByRole('button', { name: '思考强度', exact: true })
  await expect(selector).toHaveText('自动')
  const modelIcon = page.locator('.model-selector-trigger [data-model-icon="deepseek"] img')
  await expect(modelIcon).toBeVisible()
  await expect.poll(() => modelIcon.evaluate((el: HTMLImageElement) => el.naturalWidth)).toBeGreaterThan(0)
  await expect(modelIcon).toHaveAttribute('src', '/model-icons/deepseek.svg')
  for (const [value, label] of [['auto', '自动'], ['low', '低'], ['high', '高'], ['max', '最高']]) {
    await page.getByRole('button', { name: '新建会话', exact: true }).click()
    await selector.click()
    await page.getByRole('option', { name: label, exact: true }).click()
    await expect(selector).toHaveText(label)
    await page.getByRole('textbox', { name: '输入问题或任务' }).fill('合成验收：查询Gaia圆锥100个位置候选源。')
    await page.getByRole('button', { name: '发送问题', exact: true }).click()
    await expect.poll(() => sent.at(-1)?.reasoning_effort).toBe(value)
    await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
    await expect(selector).toBeEnabled()
    conversations.set(value, new URL(page.url()).pathname)
  }
  expect(sent.map(x => x.reasoning_effort)).toEqual(['auto', 'low', 'high', 'max'])
  // The last global choice is max, but existing chats retain their own values.
  for (const [value, label] of [['low', '低'], ['high', '高'], ['auto', '自动'], ['max', '最高']]) {
    await page.goto(conversations.get(value)!)
    await expect(selector).toHaveText(label)
  }
  // Simulate an existing chat created before per-conversation preferences were introduced.
  await page.evaluate(() => localStorage.removeItem('astroagent.models.reasoning-scopes.v1'))
  await page.goto(conversations.get('low')!)
  await expect(selector).toHaveText('低')
  await page.goto(conversations.get('high')!)
  await expect(selector).toHaveText('高')
  // A selection without sending must persist only for this chat, including reload.
  await selector.click()
  await page.getByRole('option', { name: '最高', exact: true }).click()
  await page.reload()
  await expect(selector).toHaveText('最高')
  await page.goto(conversations.get('low')!)
  await expect(selector).toHaveText('低')
  await page.getByRole('button', { name: '新建会话', exact: true }).click()
  await expect(selector).toHaveText('最高')
  await page.reload()
  await expect(selector).toHaveText('最高')
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(selector).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const alignment = await page.evaluate(() => {
      const box = (selector: string) => document.querySelector(selector)!.getBoundingClientRect()
      const model = box('.model-selector-trigger'), effort = box('.composer-tools .ui-select-trigger')
      const icon = box('.model-selector-trigger .model-brand-icon'), text = box('.model-selector-name')
      const center = (rect: DOMRect) => rect.y + rect.height / 2
      return { centers: Math.max(Math.abs(center(model) - center(effort)), Math.abs(center(icon) - center(text))), heights: Math.abs(model.height - effort.height) }
    })
    expect(alignment.centers).toBeLessThanOrEqual(1)
    expect(alignment.heights).toBeLessThanOrEqual(1)
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.getByRole('button', { name: '回答模型：Synthetic reasoning' }).click()
  await page.getByRole('menuitem', { name: /模型/ }).click()
  await page.getByRole('option', { name: 'Synthetic plain', exact: true }).click()
  await expect(selector).toHaveCount(0)
  await expect(page.locator('.model-selector-trigger [data-model-icon="openai"]')).toBeVisible()
})
