import { test, expect } from '@playwright/test'

test('responsive panels preserve drafts without sending', async ({ page }) => {
  let sends = 0
  page.on('request', request => { if (request.method() === 'POST' && /\/(?:runs|turns)$|\/rag\/(answers|indexes)$/.test(new URL(request.url()).pathname)) sends++ })
  await page.goto('/workbench')
  for (const width of [1440, 1439, 1200, 1024, 981, 980, 768, 681, 680, 390, 320]) {
    await page.setViewportSize({ width, height: 740 })
    if (width <= 768) {
      const workspaceToggle = page.getByRole('button', { name: '切换功能', exact: true })
      await expect(workspaceToggle).toBeVisible()
      await expect(page.getByRole('link', { name: '设置', exact: true })).toBeVisible()
      await workspaceToggle.click()
      const workspaceDialog = page.getByRole('dialog', { name: '切换功能', exact: true })
      await expect(workspaceDialog.getByRole('link', { name: '查询工作台', exact: true })).toBeVisible()
      await workspaceDialog.getByRole('button', { name: '关闭', exact: true }).click()
    } else {
      await expect(page.getByRole('navigation', { name: '全局导航' })).toBeVisible()
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const question = page.getByRole('textbox', { name: '输入问题或任务' })
    await question.fill('面板切换保留的测试问题')
    await page.getByRole('button', { name: /打开(?:科研画布|结果栏)/ }).click()
    await expect(page.getByRole('complementary', { name: '科研画布' })).toBeVisible()
    await page.getByRole('button', { name: '收起科研画布' }).click()
    await expect(question).toHaveValue('面板切换保留的测试问题')
  }
  expect(sends).toBe(0)
  await page.goto('/projects')
  await expect(page.getByRole('navigation', { name: '当前项目导航' })).toHaveCount(0)
})

test('keyboard controls work with reduced motion and forced colors', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 700 })
  await page.emulateMedia({ reducedMotion: 'reduce', forcedColors: 'active' })
  await page.goto('/workbench')
  const open = page.getByRole('button', { name: /打开(?:科研画布|结果栏)/ })
  await open.focus()
  await expect(open).toBeFocused()
  await page.keyboard.press('Enter')
  const close = page.getByRole('button', { name: '收起科研画布' })
  await expect(close).toBeVisible()
  await close.focus()
  await page.keyboard.press('Space')
  await expect(page.getByRole('textbox', { name: '输入问题或任务' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})
