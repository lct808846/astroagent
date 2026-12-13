import { test, expect } from '@playwright/test'
import path from 'node:path'
import { readFile } from 'node:fs/promises'
import { chooseUiOption } from './ui-select'

test('project sources can be uploaded and exported from project settings', async ({ page, request }) => {
  const project = await (await request.post('/api/v1/projects', { data: { name: '合成文献验收' } })).json()
  try {
    await page.goto(`/projects/${project.id}?manage=data`)
    const raw = Buffer.from('# 合成文献\n银河潮汐 synthetic tidal evidence\n<script>window.injected=true</script>\n')
    await page.getByLabel('选择知识库文件').setInputFiles({ name: 'synthetic.md', mimeType: 'text/markdown', buffer: raw })
    await expect(page.getByRole('button', { name: '下载 synthetic.md' })).toBeEnabled({ timeout: 30000 })
    await page.getByRole('navigation', { name: '项目栏目' }).getByRole('button', { name: '设置', exact: true }).click()
    await expect(page.getByRole('heading', { name: '资料导出', exact: true })).toBeVisible()
    const knowledgeMode = page.getByRole('button', { name: '原文导出方式', exact: true })
    await expect(knowledgeMode).toBeVisible()
    await expect(knowledgeMode).toContainText('保留标题、检索词及记录')
    await chooseUiOption(page, knowledgeMode, /包含全部文献原文/)
    await page.getByRole('button', { name: '导出项目资料 ZIP' }).click()
    const dialog = page.getByRole('dialog').filter({ has: page.getByRole('heading', { name: '导出含文献原文的项目资料？' }) })
    await expect(dialog.getByRole('heading', { name: '导出含文献原文的项目资料？' })).toBeVisible()
    await expect(dialog).toContainText('1 份文档')
    await expect(dialog).toContainText(`${raw.length} 字节`)
    await dialog.getByRole('button', { name: '取消' }).click()
    await chooseUiOption(page, knowledgeMode, /仅元数据/)
    const [response, download] = await Promise.all([
      page.waitForResponse(response => response.url().endsWith(`/projects/${project.id}/archive`) && response.request().method() === 'POST'),
      page.waitForEvent('download'),
      page.getByRole('button', { name: '导出项目资料 ZIP' }).click(),
    ])
    expect(response.status()).toBe(200)
    expect(download.suggestedFilename()).toMatch(/\.zip$/)
  } finally {
    const detail = await (await request.get(`/api/v1/projects/${project.id}`)).json()
    await request.delete(`/api/v1/projects/${project.id}`, { data: { expected_revision: detail.revision, confirm: true } })
  }
})

test('project drawer downloads the original PDF with identical bytes', async ({ page, request }) => {
  const pdfPath = process.env.ASTROAGENT_ACCEPTANCE_PUBLIC_PDF
  test.skip(!pdfPath, 'Public PDF is an explicitly provided local fixture')
  const project = await (await request.post('/api/v1/projects', { data: { name: '公开文献验收' } })).json()
  try {
    await page.goto(`/projects/${project.id}?manage=data`)
    await page.getByLabel('选择知识库文件').setInputFiles(pdfPath!)
    const source = page.getByRole('button', { name: `下载 ${path.basename(pdfPath!)}`, exact: true })
    await expect(source).toBeEnabled({ timeout: 60000 })
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      source.click(),
    ])
    expect(await readFile((await download.path())!)).toEqual(await readFile(pdfPath!))
  } finally {
    const detail = await (await request.get(`/api/v1/projects/${project.id}`)).json()
    await request.delete(`/api/v1/projects/${project.id}`, { data: { expected_revision: detail.revision, confirm: true } })
  }
})

test('long Chinese filename remains usable on a narrow screen', async ({ page, request }, info) => {
  const project = await (await request.post('/api/v1/projects', { data: { name: '长文件名验收' } })).json()
  try {
    await page.setViewportSize({ width: 390, height: 844 })
    await page.goto(`/projects/${project.id}?manage=data`)
    const filename = `${'中文长文件名'.repeat(25)}.md`
    await page.getByLabel('选择知识库文件').setInputFiles({ name: filename, mimeType: 'text/markdown', buffer: Buffer.from('# 合成\n长文件名验收\n') })
    await expect(page.getByText(filename, { exact: true }).first()).toBeVisible({ timeout: 30000 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    if (process.env.ASTROAGENT_RECORD_DIR) await page.screenshot({ path: path.join(process.env.ASTROAGENT_RECORD_DIR, `${info.project.name}-knowledge-long-name.png`) })
  } finally {
    const detail = await (await request.get(`/api/v1/projects/${project.id}`)).json()
    await request.delete(`/api/v1/projects/${project.id}`, { data: { expected_revision: detail.revision, confirm: true } })
  }
})
