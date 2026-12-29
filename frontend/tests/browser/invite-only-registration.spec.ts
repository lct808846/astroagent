import { expect, test } from '@playwright/test'

for (const inviteOnly of [true, false]) {
  test(`registration follows server-selected ${inviteOnly ? 'invite-only' : 'email'} mode`, async ({ page }) => {
    await page.route('**/api/v1/auth/**', async route => {
      const endpoint = new URL(route.request().url()).pathname
      const json = (value: unknown, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(value) })
      if (endpoint.endsWith('/session')) return json({ error: { message: 'Login required' } }, 401)
      if (endpoint.endsWith('/csrf')) return json({ csrf_token: 'synthetic-csrf', registration_available: true })
      if (endpoint.endsWith('/continue')) return json(inviteOnly ? { action: 'invite_required', email_activation_required: false } : { action: 'invite_required' })
      if (endpoint.endsWith('/register')) {
        const payload = route.request().postDataJSON()
        expect(payload.email).toBe('synthetic@example.org')
        expect(payload.invite_code).toBe('SF-TEST-TEST')
        if (inviteOnly) {
          expect(payload.username).toBe('Observer')
          expect(payload.password).toBe('Synthetic safe password 2026')
          return json({ action: 'pending_review', approval_status: 'pending_review', email: 'synthetic@example.org', message: '注册申请已提交，请等待管理员审核。' })
        }
        expect(payload).not.toHaveProperty('password')
        expect(payload).not.toHaveProperty('username')
        return json({ action: 'activate_sent', message: '验证邮件已发送。', cooldown: 60 })
      }
      return json({})
    })
    await page.goto('/login')
    await page.locator('#identity-email').fill('synthetic@example.org')
    await page.locator('.auth-submit').click()
    await page.locator('#identity-invite-code').fill('SF-TEST-TEST')
    if (inviteOnly) {
      await page.setViewportSize({ width: 390, height: 740 })
      await expect(page.locator('#identity-username')).toBeVisible()
      await page.locator('#identity-username').fill('Observer')
      await page.locator('#identity-password').fill('Synthetic safe password 2026')
      await page.locator('#identity-confirm-password').fill('Different password')
      await page.locator('.auth-submit').click()
      await expect(page.getByText('两次密码不一致')).toBeVisible()
      await page.locator('#identity-confirm-password').fill('Synthetic safe password 2026')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
      await page.locator('.auth-submit').click()
      await expect(page.getByText('注册申请已提交，请等待管理员审核。', { exact: false })).toBeVisible()
      await expect(page.getByText('已验证完成', { exact: false })).toHaveCount(0)
    } else {
      await expect(page.locator('#identity-password')).toHaveCount(0)
      await page.locator('.auth-submit').click()
      await expect(page.getByText('已发送至 synthetic@example.org')).toBeVisible()
    }
  })
}
