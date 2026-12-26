import { expect, test } from '@playwright/test'

test('skipping and completing a tour persist across reloads and allow manual replay', async ({ page }) => {
  const values: Record<string, string> = {}
  const writes: Record<string, string>[] = []
  const pageErrors: string[] = []
  page.on('pageerror', error => pageErrors.push(error.message))
  // Synthetic account and preferences: never alter a real user's tour progress.
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    let data: unknown = {}
    if (path.endsWith('/auth/session')) data = {
      user: { id: 'synthetic-guide', email: 'qa@example.org', username: 'QA', admin: false, approval_status: 'approved' },
      idle_seconds: 100000, absolute_seconds: 100000, csrf_token: 'synthetic',
    }
    else if (path.endsWith('/auth/csrf')) data = { csrf_token: 'synthetic' }
    else if (path.endsWith('/workspace-preferences/alerts')) data = { mail: { topics: [], minutes: 1440 }, ready: false }
    else if (path.endsWith('/workspace-preferences')) {
      if (route.request().method() === 'PATCH') {
        const update = route.request().postDataJSON().values as Record<string, string>
        writes.push(update)
        Object.assign(values, update)
      }
      data = { values }
    } else if (path.endsWith('/library/status')) data = { private: true, public: true }
    else if (/conversations|projects|catalogs|models|schedules|auth\/sessions/.test(path)) data = []
    await route.fulfill({ json: data })
  })
  await page.addInitScript(() => {
    localStorage.setItem('astroagent.identity.owner', 'synthetic-guide')
    localStorage.setItem('astroagent.locale', 'zh-CN')
    localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: 'emerald', reducedMotion: true }))
  })
  await page.goto('/workbench')
  const tour = page.locator('.guide-tour')
  await expect(tour).toBeVisible({ timeout: 15000 })
  await tour.getByRole('button', { name: '跳过', exact: true }).click()
  await expect.poll(() => values.guideAgent).toBe('skipped')
  await page.reload()
  await expect(page.locator('.conversation-layout')).toBeVisible()
  // Wait for the auto-open timer, not just the initial render.
  await page.waitForTimeout(1600)
  await expect(tour).toHaveCount(0)
  await page.goto('/settings?section=guides')
  const card = page.locator('.guide-card').filter({ has: page.getByRole('heading', { name: '智能体使用', exact: true }) })
  await card.getByRole('button', { name: '重播界面巡游' }).click()
  await expect(tour).toBeVisible({ timeout: 15000 })
  await page.setViewportSize({ width: 390, height: 600 })
  await tour.getByRole('button', { name: '下一步' }).click()
  await tour.getByRole('button', { name: '下一步' }).click()
  await expect.poll(() => tour.locator('.guide-tour-card').evaluate(element => {
    const rect = element.getBoundingClientRect()
    return rect.left >= 0 && rect.right <= innerWidth + 1 && rect.top >= 0 && rect.bottom <= innerHeight + 1
  })).toBe(true)
  await tour.getByRole('button', { name: '完成', exact: true }).click()
  await expect.poll(() => values.guideAgent).toBe('completed')
  await page.reload()
  await expect(page.locator('.conversation-layout')).toBeVisible()
  await page.waitForTimeout(1600)
  await expect(tour).toHaveCount(0)
  expect(writes).toEqual([{ guideAgent: 'skipped' }, { guideAgent: 'completed' }])
  expect(pageErrors).toEqual([])
})
