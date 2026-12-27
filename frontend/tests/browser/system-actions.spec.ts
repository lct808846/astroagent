import { expect, test } from '@playwright/test'

test('browser action stream updates the originating workbench and survives reload', async ({ page }) => {
  const id = '505e708f-4d44-4560-a415-53272befe761'
  const runId = 'c6f35857-0a44-44fe-9aee-7f133c213441'
  const now = new Date().toISOString()
  const chat = { id, title: '合成测试', revision: 0, metadata_revision: 0, created_at: now, updated_at: now }
  const receipts: boolean[] = []
  const errors: string[] = []
  page.on('pageerror', err => errors.push(err.message))
  const actions = [{ theme: 'emerald', reducedMotion: true, fontScale: 'lg' }, { locale: 'en' }, { locale: 'zh-CN' }]
  const events = actions.map((args, i) => ({
    run_id: runId, type: 'browser.request', seq: i + 1, created_at: now, summary: '',
    payload: { args, kind: 'appearance', action_id: crypto.randomUUID(), expires_at: Date.now() / 1000 + 55 },
  }))
  let run: Record<string, unknown> | undefined
  await page.route('**/api/v1/**', async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    const json = (data: unknown) => route.fulfill({ json: data })
    if (path.endsWith('/auth/session')) return json({
      user: { id: 'synthetic', email: 'qa@example.org', admin: false, approval_status: 'approved' },
      idle_seconds: 100000, absolute_seconds: 100000, csrf_token: 'synthetic',
    })
    if (path.endsWith('/auth/csrf')) return json({ csrf_token: 'synthetic' })
    if (path.endsWith('/workspace-preferences')) return json({ values: { guideAgent: 'completed' } })
    if (path.endsWith('/models')) return json({ models: [{ id: 'synthetic', label: 'Synthetic' }], default_model: 'synthetic', configured: true })
    if (path.endsWith('/conversations')) return json([chat])
    if (path.endsWith('/bundle')) return json({ conversation: chat, turns: [], total_turns: 0 })
    if (path.endsWith('/timeline')) return json({ conversation_id: id, runs: [], legacy_turns: [] })
    if (path.endsWith('/runs') && req.method() === 'POST') {
      run = { id: runId, conversation_id: id, client_request_id: req.postDataJSON().client_request_id,
        goal: req.postDataJSON().message, state: 'running', created_at: now, updated_at: now, last_seq: 0,
        events: [], steps: [], approvals: [], artifacts: [], mode: 'agent' }
      return json(run)
    }
    if (path.endsWith('/events')) {
      const event = events[receipts.length]
      if (!event) return route.fulfill({ body: '', contentType: 'text/event-stream' })
      return route.fulfill({ contentType: 'text/event-stream', body: 'event: browser.request\ndata: ' + JSON.stringify(event) + '\n\n' })
    }
    if (path.endsWith('/browser-receipts')) {
      const body = req.postDataJSON()
      if (events[receipts.length]?.payload.action_id === body.action_id) receipts.push(body.ok)
      return json({ accepted: true })
    }
    if (path.endsWith(runId)) return json({ ...run, last_seq: receipts.length, events: [], state: receipts.length === 3 ? 'succeeded' : 'running' })
    if (path.endsWith('/memberships')) return json({})
    if (path.endsWith('/skills')) return json({ skills: [], preferences: { disabled_skill_ids: [] } })
    return json([])
  })
  await page.goto('/conversations/' + id)
  const input = page.getByRole('textbox', { name: '输入问题或任务' })
  await input.fill('把主题切换为浅色，关闭动画效果。把界面语言切换为英文，再恢复中文。')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  const root = page.locator('html')
  await expect(root).toHaveAttribute('data-theme-mode', 'light')
  await expect(root).toHaveAttribute('data-motion', 'reduced')
  await expect(root).toHaveAttribute('lang', 'en', { timeout: 15000 })
  await expect(root).toHaveAttribute('lang', 'zh-CN', { timeout: 15000 })
  expect(receipts).toEqual([true, true, true])
  await page.reload()
  await expect(input).toBeVisible()
  await expect(root).toHaveAttribute('data-theme-mode', 'light')
  await expect(root).toHaveAttribute('data-motion', 'reduced')
  await expect(root).toHaveAttribute('data-font-scale', 'lg')
  await expect(root).toHaveAttribute('lang', 'zh-CN')
  expect(errors).toEqual([])
})
