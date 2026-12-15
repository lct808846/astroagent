import { expect, test } from '@playwright/test'

test('explicit scatter plot executes the safe template and persists its receipt', async ({ page, request }) => {
  const response = await request.post('/api/v1/projects', { data: { name: '合成绘图验收' } })
  expect(response.status()).toBe(201)
  const project = await response.json()
  let browserSubmissions = 0
  page.on('request', entry => {
    if (['POST', 'PUT'].includes(entry.method()) && /\/plotting\//.test(new URL(entry.url()).pathname)) browserSubmissions++
  })
  await page.goto('/projects/' + project.id + '/plotting')
  const input = page.getByRole('textbox', { name: '输入问题或任务' })
  await expect(input).toHaveAttribute('placeholder', /描述想绘制的科研图形/)
  await input.fill('__qa_inline_plot__ 只给方案，不出图')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('本轮未出图。')).toBeVisible()
  const receipt = page.getByRole('link', { name: '合成绘图已完成' })
  await expect(receipt).toHaveCount(0)
  await input.fill('__qa_inline_plot__ 请绘制 Gaia 自行散点图')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(receipt).toHaveAttribute('href', /result=plot&plot_run=[0-9a-f-]+$/)
  await expect(receipt).toHaveCount(1)
  await expect(page.getByRole('button', { name: '确认执行隔离绘图' })).toHaveCount(0)
  await page.reload()
  await expect(receipt).toHaveCount(1)
  await page.setViewportSize({ width: 390, height: 760 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  expect(browserSubmissions).toBe(0)
})
