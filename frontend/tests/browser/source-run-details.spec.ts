import { expect, test } from '@playwright/test'

test('source results stay under Sources and trace steps open independent detail without raw recovery instructions', async ({ page, request }) => {
  const created = await request.post('/api/v1/conversations', { data: { title: '来源及执行记录验收' } })
  expect(created.ok()).toBeTruthy()
  const cid = (await created.json()).id
  await page.goto('/conversations/' + cid)
  await page.getByRole('textbox', { name: '输入问题或任务' }).fill('合成Gaia查询')
  await page.getByRole('button', { name: '发送问题', exact: true }).click()
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  const api = '**/api/v1/conversations/' + cid
  await expect.poll(async () => {
    const data = await (await request.get('/api/v1/conversations/' + cid + '/timeline')).json()
    return data.runs[0]?.state
  }).toMatch(/succeeded|partial|failed/)
  const timeline = await (await request.get('/api/v1/conversations/' + cid + '/timeline')).json()
  const run = timeline.runs[0]
  const privateText = 'INTERNAL_ONLY_SYNTHETIC_AGENT_RECOVERY_DIRECTIVE'
  const error = { code: 'simbad_timeout', message: privateText, retryable: true }
  const now = new Date().toISOString()
  // The synthetic fixture supplies a completed answer directly, without real tool steps.
  const step = {
    id: 'synthetic-failed-step', ordinal: 1, plan_version: 1, kind: 'tool', action: 'query_simbad',
    title: '查询 SIMBAD', target: 'QA target', status: 'failed', current_attempt: 1, result_summary: privateText,
    error_message: privateText, error_code: error.code, artifact_ids: [], depends_on: [],
    duration_ms: 125, started_at: now, ended_at: now, attempts: [],
  }
  run.steps = [step]
  run.step_count = 1
  run.completed_step_count = 0
  await page.route(api + '/timeline', route => route.fulfill({ json: timeline }))
  await page.route('**/api/v1/runs/' + run.id, route => route.fulfill({ json: run }))
  await page.route(api + '/bundle*', async route => {
    const response = await route.fetch()
    const bundle = await response.json()
    const turn = bundle.turns.at(-1)
    turn.response.answer += '\n\n[历史星表](https://sky-dy.example/catalogs/890c6a5c-1e1a-43b1-b475-0ce24e8b61a9?version=1)'
    turn.trace_status = 'available'
    turn.run_trace = {
      trace_id: 'synthetic-trace', conversation_id: cid, turn_id: turn.turn_id, status: 'partial',
      started_at: now, duration_ms: 2000, spans: [{ span_id: 'synthetic-span', step_id: step.id,
        kind: 'tool_simbad', name: 'SIMBAD 查询', status: 'error', error_category: 'timeout', error_code: error.code, duration_ms: 125, started_at: now }],
    }
    turn.response.results = [{ object_name: 'QA target', status: 'error', error, source: { name: 'SIMBAD', url: 'https://example.test/simbad', retrieved_at: now }, data: null }]
    turn.response.vizier_results = [{
      catalog_id: 'QA/example', catalog_title: 'Synthetic', status: 'error', query: {}, adql: '', cds_url: 'https://example.test/vizier',
      returned_count: 0, columns: [], units: {}, rows: [], warnings: [], coordinate_frame: 'ICRS', ref_epoch: null, error,
      source: { name: 'VizieR', url: 'https://example.test/vizier', retrieved_at: now },
    }]
    await route.fulfill({ json: bundle })
  })
  await page.reload()
  await expect(page.getByRole('link', { name: '历史星表' })).toHaveAttribute('href', '/catalogs/890c6a5c-1e1a-43b1-b475-0ce24e8b61a9?version=1')
  await expect(page.getByText('合成验收结果已返回。', { exact: false })).toBeVisible()
  const panel = page.locator('#workbench-results')
  const open = page.getByRole('button', { name: '打开科研画布' })
  if (await open.isVisible()) await open.click()
  const dock = panel.locator('.canvas-dock')
  await dock.getByRole('tab', { name: '来源' }).click()
  await panel.getByRole('button', { name: /VizieR.*QA\/example/ }).click()
  await expect(dock.getByRole('tab', { name: '来源' })).toHaveAttribute('aria-selected', 'true')
  await expect(panel.getByText('目标名称解析暂时不可用，未取得数据。')).toBeVisible()
  await expect(page.getByText(privateText, { exact: false })).toHaveCount(0)
  await dock.getByRole('tab', { name: '来源' }).click()
  await panel.getByRole('button', { name: /SIMBAD.*QA target/ }).click()
  await expect(dock.getByRole('tab', { name: '来源' })).toHaveAttribute('aria-selected', 'true')
  await expect(panel.getByText('SIMBAD 暂时不可用，未取得数据。')).toBeVisible()
  await expect(panel.locator('.results-timestamp')).toHaveCount(0)
  await expect(panel.locator('.results-source-time').filter({ hasText: '检索于' })).toHaveCount(1)
  await dock.getByRole('tab', { name: '预览' }).click()
  await expect(dock.getByRole('tab', { name: '预览' })).toHaveAttribute('aria-selected', 'true')
  await page.getByRole('button', { name: '收起科研画布' }).click()
  await expect(open).toBeVisible()
  const summary = page.locator('.turn-trace-summary').first()
  await summary.click()
  const locate = page.getByRole('button', { name: /定位时间线步骤/ }).first()
  await expect(locate).toBeVisible()
  await locate.click()
  const dialog = page.getByRole('dialog', { name: '执行记录详情' })
  await expect(dialog).toBeVisible()
  await expect(dialog.locator('.run-step-box')).toHaveCount(1)
  await expect(dialog.getByText('SIMBAD 暂时不可用，未取得数据。')).toBeVisible()
  await expect(dialog.getByText(privateText, { exact: false })).toHaveCount(0)
  await expect(page.locator('.conversation-layout')).toHaveAttribute('data-results-open', 'false')
  await page.mouse.click(4, 4)
  await page.waitForTimeout(350)
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: '关闭执行记录' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(open).toBeVisible()
})
