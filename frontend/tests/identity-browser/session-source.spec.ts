import { test, expect } from '@playwright/test'
test('real container source consistency, profile and password session survive page navigation', async ({ page, context }, info) => {
  const email = info.project.name + '-source-final@example.org'
  const password = 'Synthetic nebula entropy 2048'
  await page.goto('/login')
  await page.getByLabel('邮箱', { exact: true }).fill(email)
  await page.getByRole('button', { name: '继续', exact: true }).click()
  await page.getByLabel('密码', { exact: true }).fill(password)
  await page.getByRole('button', { name: '继续', exact: true }).click()
  await expect(page).toHaveURL('http://127.0.0.1:5174/workbench')
  const cookie = (await context.cookies()).find(c => c.name === 'astroagent_session')!
  expect(cookie.httpOnly).toBe(true)
  expect(cookie.expires).toBeGreaterThan(Date.now() / 1000)
  for (const [route, canonical] of [
    ['/account', '/settings?section=account'],
    ['/projects', '/workbench'],
    ['/', '/'],
  ]) {
    await page.goto(route)
    await expect(page).toHaveURL('http://127.0.0.1:5174' + canonical)
    expect((await page.request.get('/api/v1/auth/session')).status()).toBe(200)
  }
  const spoof = await page.request.get('/api/v1/auth/session', { headers: {
    'X-Astroagent-Client-Address': '203.0.113.42', 'X-Forwarded-For': '203.0.113.43',
  } })
  expect(spoof.status()).toBe(200)
  await page.goto('/account')
  const username = 'QA ' + info.project.name + ' Observer'
  await page.getByRole('button', { name: '编辑用户名', exact: true }).click()
  await page.getByRole('dialog').getByLabel('用户名', { exact: true }).fill(username)
  await page.getByRole('button', { name: '保存用户名', exact: true }).click()
  await expect(page.getByRole('dialog')).not.toBeVisible()
  await page.reload()
  await expect(page.getByRole('region', { name: '详情', exact: true }).getByText(username, { exact: true })).toBeVisible()
  await expect(page.locator('#account-mfa-switch')).toHaveCount(0)
  await page.goto('/')
  expect((await page.request.get('/api/v1/auth/session')).status()).toBe(200)
  await page.goto('/account')
  await page.getByRole('button', { name: '退出登录', exact: true }).click()
  await expect(page).toHaveURL('http://127.0.0.1:5174/login')
  expect((await page.request.get('/api/v1/auth/session')).status()).toBe(401)
})
