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

test('the workbench renders padded artifact links and downloads through the body link', async ({ page, context }) => {
  const artifactPath = '/api/v1/runs/3e007237-c5e1-46d6-96af-81e845fbe9d9/artifacts/f2ea5a6b-7526-48b9-89ad-267062944776/content'
  await context.route(url => url.pathname === artifactPath && url.search === '?download=1', route =>
    route.fulfill({ status: 200, headers: { 'content-disposition': 'attachment; filename="qa-plot.png"' }, contentType: 'image/png', body: 'synthetic artifact download' }),
  )
  await page.goto('/workbench')
  await page.getByRole('textbox', { name: '\u8f93\u5165\u95ee\u9898\u6216\u4efb\u52a1' }).fill('__qa_artifact_links__')
  await page.getByRole('button', { name: '\u53d1\u9001\u95ee\u9898', exact: true }).click()
  await expect(page.getByRole('link', { name: 'Artifact preview' })).toHaveAttribute('href', artifactPath)
  const link = page.getByRole('link', { name: 'Download PNG' })
  await expect(link).toHaveAttribute('href', artifactPath + '?download=1')
  const response = context.waitForEvent('response', item => new URL(item.url()).pathname === artifactPath && item.request().method() === 'GET')
  await link.click()
  expect((await response).headers()['content-disposition']).toContain('qa-plot.png')
})
