import { test, expect } from '@playwright/test'

test('explicit N-body request queues PeTar directly and persists its receipt', async ({ page, request }) => {
  const projectResponse = await request.post('/api/v1/projects', { data: { name: '合成计算验收' } })
  expect(projectResponse.status()).toBe(201)
  const project = await projectResponse.json()
  let browserSubmissions = 0
  await page.route('**/api/v1/compute/status', route => route.fulfill({ json: { enabled: true, worker_ready: true, engines: ['rebound', 'petar'] } }))
  page.on('request', entry => {
    if (entry.method() === 'POST' && /\/compute-tasks(?:\/|$)/.test(new URL(entry.url()).pathname)) browserSubmissions++
  })
  const created = await request.post('/api/v1/conversations', { data: { title: '合成计算回执', project_id: project.id } })
  expect(created.status()).toBe(201)
  const conversation = await created.json()
  await page.goto(`/conversations/${conversation.id}?tool=compute`)
  const input = page.getByRole('textbox', { name: '输入问题或任务' })
  await expect(input).toHaveAttribute('placeholder', /描述 N 体模拟需求/)
  await input.fill('__qa_inline_nbody__ 只给双体参数方案，不要运行模拟')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成计算仅给出参数，未提交。')).toBeVisible()
  const receipt = page.getByRole('link', { name: '合成计算已排队' })
  await expect(receipt).toHaveCount(0)
  await input.fill('__qa_inline_nbody__ 请用 PeTar 运行双体 N 体模拟')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(receipt).toHaveAttribute('href', /result=compute&compute_task=[0-9a-f-]+$/)
  await expect(receipt).toHaveCount(1)
  await expect(page.getByRole('button', { name: '确认运行模拟' })).toHaveCount(0)
  await page.reload()
  await expect(receipt).toHaveCount(1)
  expect(browserSubmissions).toBe(0)
})

test('model selection and attachment preview do not send a message', async ({ page }) => {
  let sends = 0
  page.on('request', request => {
    if (request.method() === 'POST' && /\/(?:runs|turns(?:\/stream)?)$/.test(new URL(request.url()).pathname)) sends++
  })
  await page.route('**/api/v1/models', route => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({
      configured: true, default_model: 'deepseek-test',
      models: [{ id: 'deepseek-test', label: 'DeepSeek' }, { id: 'qwen-test', label: 'Qwen' }],
    }),
  }))
  await page.goto('/workbench')
  await page.locator('.composer').getByRole('button', { name: '添加', exact: true }).click()
  const menu = page.getByRole('menu', { name: '添加', exact: true })
  await expect(menu.getByRole('menuitem')).toHaveCount(2)
  await expect(menu.getByRole('menuitem', { name: /项目资料/ })).toBeDisabled()
  const chooser = page.waitForEvent('filechooser')
  await menu.getByRole('menuitem', { name: /文件上传/ }).click()
  await (await chooser).setFiles(['synthetic', 'second', 'third', 'fourth'].map(name => ({
    name: name + '.txt', mimeType: 'text/plain', buffer: Buffer.from('合成附件内容'),
  })))
  await expect(page.getByRole('button', { name: '查看附件文本：fourth.txt' })).toBeVisible()
  await page.getByRole('button', { name: '查看附件文本：synthetic.txt' }).click()
  await expect(page.getByRole('dialog').getByText('合成附件内容')).toBeVisible()
  await page.getByRole('button', { name: '关闭附件预览' }).click()
  await page.getByRole('button', { name: '回答模型：DeepSeek' }).click()
  await page.locator('.chat-scroll').dispatchEvent('scroll')
  await page.getByRole('menuitem', { name: /模型/ }).click()
  await page.getByRole('option', { name: 'Qwen', exact: true }).click()
  await expect(page.getByRole('button', { name: '回答模型：Qwen' })).toBeVisible()
  await page.getByRole('button', { name: '移除附件：synthetic.txt' }).click()
  await expect(page.getByRole('button', { name: '查看附件文本：synthetic.txt' })).toHaveCount(0)
  expect(sends).toBe(0)
})

test('dragged attachment and edited question create separate preserved turns', async ({ page }) => {
  let sends = 0
  page.on('request', request => {
    if (request.method() === 'POST' && /\/(?:runs|turns(?:\/stream)?)$/.test(new URL(request.url()).pathname)) sends++
  })
  await page.goto('/workbench')
  const transfer = await page.evaluateHandle(() => {
    const data = new DataTransfer()
    data.items.add(new File(['合成拖放附件'], 'dragged.txt', { type: 'text/plain' }))
    return data
  })
  await page.locator('form.composer').dispatchEvent('drop', { dataTransfer: transfer })
  await expect(page.getByRole('button', { name: '查看附件文本：dragged.txt' })).toBeVisible()
  const input = page.getByRole('textbox', { name: '输入问题或任务' })
  await input.fill('第一条合成查询')
  expect(sends).toBe(0)
  await page.getByRole('button', { name: '发送问题' }).click()
  await expect(page.locator('.turn').first().getByRole('button', { name: '编辑问题', exact: true })).toBeVisible()
  expect(sends).toBe(1)
  await input.fill('保留的草稿')
  await page.locator('.turn').first().getByRole('button', { name: '编辑问题', exact: true }).click()
  await expect(input).toHaveValue('第一条合成查询')
  await page.getByRole('button', { name: '取消编辑' }).click()
  await expect(input).toHaveValue('保留的草稿')
  await page.locator('.turn').first().getByRole('button', { name: '编辑问题', exact: true }).click()
  await input.fill('编辑后的第二条查询')
  expect(sends).toBe(1)
  await page.getByRole('button', { name: '发送问题' }).click()
  await expect(page.locator('.turn').nth(1).getByRole('button', { name: '编辑问题', exact: true })).toBeVisible()
  await expect(page.locator('.user-message').nth(0)).toHaveText('第一条合成查询')
  await expect(page.locator('.user-message').nth(1)).toHaveText('编辑后的第二条查询')
  expect(sends).toBe(2)
})
