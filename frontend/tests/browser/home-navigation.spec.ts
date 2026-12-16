import { expect, test } from '@playwright/test'
import { BRAND } from '../../src/i18n/brand'

test('signed-in homepage CTA is not clipped after changing language and scrolling', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.addInitScript(() => localStorage.setItem('astroagent.locale', 'zh-CN'))
  await page.route('**/api/v1/auth/session', route => route.fulfill({
    json: { user: { id: 'nav-fixture', email: 'fixture@example.org', admin: false }, csrf_token: 'fixture', idle_seconds: 3600, absolute_seconds: 7200 },
  }))
  await page.goto('/')
  const footer = page.locator('.home-footer-bottom > span')
  await expect(footer).toContainText(BRAND.productName + ' ' + BRAND.version)
  await page.locator('.home-lang-pill button').last().click()
  await expect(footer).toContainText(BRAND.productNameEn + ' ' + BRAND.version)
  const cta = page.locator('.home-nav-cta')
  await expect(cta).toHaveText('Open Workbench')
  await expect(cta).toHaveAttribute('href', '/workbench')
  await page.evaluate(() => window.scrollTo({ top: 700, behavior: 'instant' }))
  await expect(page.locator('.home-nav-wrap')).toHaveClass(/is-scrolled/)

  for (const width of [1440, 1201, 1200, 1110, 960, 420, 320]) {
    await page.setViewportSize({ width, height: 900 })
    await expect.poll(() => cta.evaluate(el => {
      const bar = el.closest('.home-nav-bar')!.getBoundingClientRect()
      const rect = el.getBoundingClientRect()
      return rect.left >= bar.left && rect.right <= bar.right - 2
    }), { message: 'CTA fits the floating header at ' + width }).toBe(true)
  }
  await page.getByRole('button', { name: 'Toggle navigation menu' }).click()
  await expect(page.getByRole('navigation', { name: 'Mobile homepage navigation' })).toBeVisible()
})
