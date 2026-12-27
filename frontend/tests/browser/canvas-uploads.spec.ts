import { expect, test } from '@playwright/test'

for (const hasGenerated of [false, true]) {
  test(`uploaded attachments are separate from ${hasGenerated ? 'Agent output' : 'empty results'} without changing canvas opening`, async ({ page, request }, info) => {
    const created = await request.post('/api/v1/conversations', { data: { title: '附件分类验收' } })
    expect(created.ok()).toBeTruthy()
    const cid = (await created.json()).id
    const api = '**/api/v1/conversations/' + cid
    const now = new Date().toISOString()
    const turn = {
      conversation_id: cid, turn_id: 'synthetic-upload-turn', revision: 1, client_request_id: 'synthetic-request',
      message: '请描述这张图片', execution_status: 'completed', received_at: now, completed_at: now,
      context: { warnings: [], included_turn_ids: [], omitted_turn_ids: [], referenced_results: [] },
      attachments: [{
        filename: 'user-input.png', media_type: 'image/png', size: 68, sha256: 'a'.repeat(64), text: '上传图片',
        image_data_url: 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/ls8AAAAASUVORK5CYII=',
        warnings: [], truncated: false,
      }, ...(hasGenerated ? [{
        filename: 'notes.txt', media_type: 'text/plain', size: 17, sha256: 'c'.repeat(64), text: '合成附件内容', warnings: [], truncated: false,
      }] : [])],
      response: { status: 'success', answer: '这是测试图片。', results: [], gaia_results: [], vizier_results: [], literature_results: [], sources: [], warnings: [] },
    }
    await page.route(api + '/bundle*', async route => {
      const response = await route.fetch()
      const bundle = await response.json()
      await route.fulfill({ json: {
        ...bundle, turns: [turn], total_turns: 1,
        conversation: { ...bundle.conversation, turns: [turn] },
      } })
    })
    const generatedFile = {
      id: 'generated-script', path: 'scripts/analysis.py', current_version: 1, size_bytes: 9, sha256: 'b'.repeat(64),
      author_kind: 'agent', mime_type: 'text/x-python', updated_at: now,
    }
    await page.route(api + '/workspace/tree', route => route.fulfill({ json: {
      files: hasGenerated ? [generatedFile] : [], folders: hasGenerated ? ['scripts'] : [],
    } }))
    await page.goto('/conversations/' + cid)
    await expect(page.getByText('这是测试图片。', { exact: false })).toBeVisible()
    const open = page.getByRole('button', { name: '打开科研画布' })
    await expect(open).toBeVisible()
    await open.click()
    const panel = page.locator('#workbench-results')
    const dock = panel.locator('.canvas-dock')
    await expect(dock.getByRole('tab')).toHaveCount(3)
    await expect(dock.getByRole('tab', { name: /附件/ })).toHaveCount(0)
    await expect(dock.getByRole('tab', { name: '预览' })).toHaveAttribute('aria-selected', 'true')
    await expect(panel.locator('.canvas-upload-list .canvas-section-head')).toHaveText(hasGenerated ? /上传附件\s*2/ : /上传附件\s*1/)
    const files = dock.getByRole('tab', { name: /文件/ })
    await expect(files).toHaveText(hasGenerated ? /文件\s*1/ : /^文件$/)
    if (!hasGenerated) {
      await expect(panel.getByRole('button', { name: '查看文件' })).toHaveCount(0)
    }
    const row = panel.locator('.canvas-upload-list').getByRole('button', { name: /user-input.png/ })
    await expect(row).toBeVisible()
    await expect(panel.getByRole('button', { name: '返回画布' })).toHaveCount(0)
    const dialog = page.getByRole('dialog', { name: '附件预览' })
    await expect(dialog).toHaveCount(0)
    await expect(panel.locator('.afv-image-wrap img')).toHaveCount(0)
    if (!hasGenerated) await page.screenshot({ animations: 'disabled', path: info.outputPath('compact-overview.png') })
    await row.click()
    await expect(dialog).toBeVisible()
    await expect(dialog.getByRole('heading', { name: '附件预览' })).toBeFocused()
    const close = dialog.getByRole('button', { name: '关闭附件预览' })
    await expect(close).toHaveAttribute('data-tooltip', '')
    await expect(close).not.toBeFocused()
    const shape = await close.boundingBox()
    expect(Math.abs(shape!.width - shape!.height)).toBeLessThan(0.5)
    await page.mouse.click(4, 4)
    await page.waitForTimeout(350)
    await expect(dialog).toBeVisible()
    await close.hover()
    await page.waitForTimeout(650)
    await expect(page.locator('.app-tooltip[data-visible="true"]')).toHaveCount(0)
    await page.keyboard.press('Tab')
    await expect(close).toBeFocused()
    const image = dialog.locator('.afv-image-wrap img')
    await expect(image).toHaveAttribute('alt', 'user-input.png')
    await expect(image).toBeVisible()
    if (!hasGenerated) await page.screenshot({ animations: 'disabled', path: info.outputPath('attachment-dialog.png') })
    await expect(dialog.getByText('scripts/analysis.py')).toHaveCount(0)
    await dialog.getByRole('button', { name: '关闭附件预览' }).click()
    await expect(dialog).toHaveCount(0)
    await expect(row).toBeVisible()
    await expect(panel.locator('.afv-image-wrap img')).toHaveCount(0)
    const chatAttachment = page.getByRole('button', { name: '查看图片附件：user-input.png' })
    await chatAttachment.click()
    const chatDialog = page.locator('dialog.attachment-preview-dialog[open]')
    await expect(chatDialog).toBeVisible()
    await expect(chatDialog.locator('footer')).toHaveCount(0)
    await expect(chatDialog.getByRole('button', { name: '关闭', exact: true })).toHaveCount(0)
    const chatClose = chatDialog.getByRole('button', { name: '关闭附件预览' })
    const chatShape = await chatClose.boundingBox()
    expect(Math.abs(chatShape!.width - chatShape!.height)).toBeLessThan(0.5)
    await expect(chatClose).toHaveCSS('border-radius', '50%')
    await expect(chatClose).toHaveAttribute('data-tooltip', '')
    await expect(chatDialog.getByRole('heading')).toBeFocused()
    await page.mouse.click(4, 4)
    await page.waitForTimeout(350)
    await expect(chatDialog).toBeVisible()
    await chatDialog.getByRole('button', { name: '关闭附件预览' }).click()
    await expect(chatDialog).toHaveCount(0)
    if (hasGenerated) {
      await panel.locator('.canvas-upload-list').getByRole('button', { name: /notes.txt/ }).click()
      await expect(dialog.getByText('合成附件内容')).toBeVisible()
      await expect(dialog.locator('.afv-image-wrap img')).toHaveCount(0)
      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)
    }
    await files.click()
    await expect(panel.getByText('user-input.png')).toHaveCount(0)
    await expect(panel.getByRole('button', { name: '管理工作区文件' })).toHaveCount(0)
    await expect(panel.locator('.ws-toolbar, .ws-folder-strip, .ws-tree')).toHaveCount(0)
    if (hasGenerated) {
      await expect(panel.getByRole('button', { name: /scripts\/analysis.py/ })).toBeVisible()
    } else {
      await expect(panel.getByText('暂无文件')).toBeVisible()
    }
    await dock.getByRole('tab', { name: '预览' }).click()
    await expect(row).toBeVisible()
    await expect(dialog).toHaveCount(0)
    // Opening a legacy saved upload view must not reopen the previous large preview.
    await page.evaluate(({ cid, id }) => {
      localStorage.setItem('astroagent.conversations.results-view.v1', JSON.stringify([[cid, { view: 'files', activeFileScope: 'uploads', activeFileId: id }]]))
    }, { cid, id: 'upload:' + 'a'.repeat(64) + ':user-input.png' })
    await page.reload()
    await expect(row).toBeVisible()
    await expect(dialog).toHaveCount(0)
    await expect(panel.getByRole('button', { name: '返回画布' })).toHaveCount(0)
    await page.getByRole('button', { name: '收起科研画布' }).click()
    await expect(open).toBeVisible()
  })
}

test('project workspace still supports full file management', async ({ page, request }) => {
  const response = await request.post('/api/v1/projects', { data: { name: '项目文件管理验收' } })
  expect(response.ok()).toBeTruthy()
  const project = await response.json()
  const id = project.id || project.project?.id
  await page.goto('/projects/' + id + '/resources/workspace')
  await expect(page.locator('.ws-toolbar')).toBeVisible()
  await expect(page.getByRole('button', { name: '新建文件', exact: true })).toBeVisible()
  await expect(page.locator('.ws-folder-strip')).toBeVisible()
  await page.getByRole('button', { name: '新建文件', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('新建工作区文件')).toBeVisible()
  const input = dialog.getByRole('textbox', { name: '相对路径' })
  await input.fill('scripts/keep-me.py')
  await page.mouse.click(4, 4)
  await page.waitForTimeout(350)
  await expect(dialog).toBeVisible()
  await expect(input).toHaveValue('scripts/keep-me.py')
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await expect(dialog).toHaveCount(0)
})

test('conversation and project archive dialogs remain open when clicking outside', async ({ page }) => {
  await page.goto('/settings?section=data')
  for (const label of ['已归档会话', '已归档项目']) {
    const heading = page.getByRole('heading', { name: label, exact: true })
    await expect(heading).toBeVisible()
    const button = page.getByRole('button', { name: '管理归档', exact: true }).nth(label === '已归档会话' ? 0 : 1)
    await button.click()
    const dialog = page.getByRole('dialog', { name: label })
    await expect(dialog).toBeVisible()
    await page.mouse.click(4, 4)
    await page.waitForTimeout(350)
    await expect(dialog).toBeVisible()
    await dialog.getByRole('button', { name: '关闭', exact: true }).click()
    await expect(dialog).toHaveCount(0)
  }
})
