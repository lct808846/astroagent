import { test, expect } from '@playwright/test'

test('a stopped task stays visible after leaving the workbench and instantly finishing on Continue', async ({ page, request }) => {
  const created = await (await request.post('/api/v1/conversations', { data: { title: '暂停恢复验收' } })).json()
  const cid = created.id as string
  const question = '合成Gaia查询：暂停恢复验收'
  await page.goto('/conversations/' + cid)
  await page.getByRole('textbox', { name: '输入问题或任务' }).fill(question)
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  const timeline = await (await request.get('/api/v1/conversations/' + cid + '/timeline')).json()
  const original = timeline.runs[0]
  const rid = original.id as string
  const stopped = { ...original, state: 'cancelled', last_seq: original.last_seq + 1, answer_text: '' }
  const finished = { ...original, state: 'succeeded', last_seq: original.last_seq + 3,
    turn_id: '00000000-0000-4000-8000-000000000001', answer_text: '恢复后的完成结果' }
  const bundle = await (await request.get('/api/v1/conversations/' + cid + '/bundle')).json()
  const resumedBundle = { ...bundle, turns: bundle.turns.map((turn: Record<string, unknown>) =>
    turn.turn_id === original.turn_id ? { ...turn, turn_id: finished.turn_id, response: {
      ...(turn.response as object), answer: finished.answer_text,
    } } : turn) }
  let didResume = false
  let resumeCalls = 0
  let releaseBundle!: () => void
  const bundleGate = new Promise<void>(resolve => { releaseBundle = resolve })
  await page.route('**/api/v1/conversations/' + cid + '/timeline', route =>
    route.fulfill({ json: { ...timeline, runs: [didResume ? finished : stopped] } }))
  await page.route('**/api/v1/runs/' + rid, route =>
    route.fulfill({ json: didResume ? finished : stopped }))
  await page.route('**/api/v1/runs/' + rid + '/controls', route => {
    const body = route.request().postDataJSON()
    if (body.action === 'resume') { didResume = true; resumeCalls++ }
    return route.fulfill({ json: { id: 'control', run_id: rid, action: body.action, control_request_id: body.control_request_id,
      status: 'applied', constraint_version: 1, run_state: didResume ? 'queued' : 'cancelled', created_at: '' } })
  })
  await page.route(new RegExp('/api/v1/conversations/' + cid + '/bundle(?:\\?|$)'), async route => {
    if (!didResume) return route.fulfill({ json: bundle })
    await bundleGate
    return route.fulfill({ json: resumedBundle })
  })
  try {
    await page.goto('/catalogs')
    await page.goto('/conversations/' + cid)
    const resume = page.getByRole('button', { name: '从上次中断处继续任务' })
    await expect(resume).toBeVisible()
    await resume.click()
    // The accepted run is sufficient to render the question and result while
    // the server's refreshed conversation bundle is intentionally delayed.
    await expect(page.getByText('恢复后的完成结果', { exact: true })).toBeVisible()
    await expect(page.locator('.chat-scroll').getByText(question, { exact: true })).toBeVisible()
    await expect(page.locator('.starter-heading')).not.toBeVisible()
    expect(resumeCalls).toBe(1)
    releaseBundle()
    await expect(page.getByText('恢复后的完成结果', { exact: true })).toHaveCount(1)
    await expect(page.getByRole('button', { name: '发送问题', exact: true })).toBeVisible()
  } finally { releaseBundle() }
})
