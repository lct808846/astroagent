import { test, expect } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import path from 'node:path'

test('provider editor, directory, default, key omission, conflict and removal', async ({ page }, info) => {
  let revision = 0
  let providers: Record<string, unknown>[] = []
  const writes: Record<string, unknown>[] = []
  let defaultModel = ''
  let conflict = false
  const catalog = () => ({ revision, providers, default_model: defaultModel })
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url()).pathname
    const method = route.request().method()
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    if (url.endsWith('/auth/session')) return json({ user: { id: 'synthetic-admin', email: 'admin@example.org', username: 'Synthetic admin', admin: true }, csrf_token: 'synthetic-csrf', idle_seconds: 1000, absolute_seconds: 2000 })
    if (url.endsWith('/auth/csrf')) return json({ csrf_token: 'synthetic-csrf' })
    if (url.endsWith('/setup/status')) return json({ ready: true, configured: true, deployment_mode: 'container', database_version: 'synthetic', vector_version: 'synthetic', database_schema: 16, answering_configured: true })
    if (url === '/api/v1/models') return json({ configured: providers.length > 0, default_model: defaultModel, models: providers.flatMap(p => p.models) })
    if (url.endsWith('/model-providers/discover')) return json({ models: [{ id: 'synthetic-a', label: 'Synthetic A' }, { id: 'synthetic-b', label: 'Synthetic B' }, ...Array.from({ length: 38 }, (_, i) => ({ id: `synthetic-bulk-${i}`, label: `Synthetic Bulk ${i}` }))], truncated: true })
    if (url.endsWith('/model-providers/default')) { defaultModel = route.request().postDataJSON().model; revision++; return json(catalog()) }
    if (url.endsWith('/model-providers') && method === 'GET') return json(catalog())
    if (url.endsWith('/model-providers') && method === 'PUT') {
      const body = route.request().postDataJSON()
      writes.push(body)
      if (conflict) { conflict = false; return json({ error: { code: 'provider_revision_changed', message: '配置已被更新，请刷新后重试。' } }, 409) }
      const publicBody = { ...body }
      delete publicBody.api_key
      providers = [{ ...publicBody, key_configured: true, models: body.models.map((m: { id: string }) => ({ ...m, selection_id: m.id })) }]
      defaultModel ||= String(body.models[0]?.id || '')
      revision++
      return json(catalog())
    }
    if (url.includes('/model-providers/') && method === 'DELETE') { providers = []; defaultModel = ''; revision++; return json(catalog()) }
    return route.continue()
  })
  await page.goto('/settings?section=models')
  await page.getByRole('button', { name: '＋ 添加模型服务商', exact: true }).click()
  const editor = page.getByRole('dialog', { name: '添加模型服务商', exact: true })
  await editor.getByLabel('显示名称', { exact: true }).fill('Synthetic provider')
  const protocol = editor.getByRole('button', { name: /^API 协议：/ })
  await protocol.click()
  const choices = editor.getByRole('listbox', { name: 'API 协议' })
  await expect(choices).toBeVisible()
  await expect(choices.getByRole('option', { name: /OpenAI Chat Completions/ })).toBeFocused()
  await page.keyboard.press('End')
  await expect(choices.getByRole('option', { name: /Google Gemini/ })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(editor.getByRole('button', { name: 'API 协议：Google Gemini', exact: true })).toBeVisible()
  await editor.getByLabel('API 地址', { exact: true }).fill('https://models.example.org/v1beta')
  await editor.getByLabel('API 密钥', { exact: true }).fill('synthetic-not-a-credential')
  await expect(editor.getByLabel('API 密钥', { exact: true })).toHaveAttribute('autocomplete', 'off')
  expect(await editor.getByLabel('API 密钥', { exact: true }).evaluate(el => getComputedStyle(el).getPropertyValue('-webkit-text-security'))).toBe('disc')
  for (const width of [1440, 1280, 1024, 768, 681, 680, 390, 320]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const bounds = (await editor.boundingBox())!
    expect(bounds.x).toBeGreaterThanOrEqual(0)
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width + 1)
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await editor.getByRole('button', { name: '获取可用模型', exact: true }).click()
  const picker = page.getByRole('dialog', { name: '选择模型', exact: true })
  await expect(picker).toContainText('本次仅显示已获取的部分')
  await picker.getByLabel('synthetic-a', { exact: true }).check()
  await picker.getByLabel('synthetic-b', { exact: true }).check()
  await picker.getByRole('button', { name: '全选 / 取消', exact: true }).click()
  await expect(picker.locator('.project-actions .settings-footnote')).toHaveText('已选 40')
  await expect(picker.getByRole('checkbox', { checked: true })).toHaveCount(40)
  await page.screenshot({ path: info.outputPath('model-selection-40.png') })
  await picker.getByRole('button', { name: '更新列表', exact: true }).click()
  const addModel = editor.getByRole('button', { name: '＋ 手动添加模型', exact: true })
  await expect(addModel).toBeEnabled()
  await addModel.click()
  await editor.getByLabel('模型 ID', { exact: true }).last().fill('synthetic-manual')
  await editor.getByLabel('显示名称', { exact: true }).last().fill('Synthetic manual')
  await editor.getByRole('button', { name: '保存服务商', exact: true }).click()
  await expect(editor).not.toBeVisible()
  await expect(page.locator('.provider-card')).toContainText('Synthetic provider')
  expect(writes[0]?.protocol).toBe('gemini')
  expect(writes[0]?.models).toHaveLength(41)
  expect(writes[0]?.api_key).toBe('synthetic-not-a-credential')
  await page.locator('.provider-card details').evaluate(el => { (el as HTMLDetailsElement).open = true })
  await page.locator('.provider-models .settings-row').filter({ hasText: 'Synthetic B' }).filter({ has: page.getByText('synthetic-b', { exact: true }) }).getByRole('button', { name: '设为默认', exact: true }).click()
  expect(defaultModel).toBe('synthetic-b')
  await page.getByRole('button', { name: '编辑', exact: true }).click()
  const edit = page.getByRole('dialog', { name: '编辑模型服务商', exact: true })
  await expect(edit.getByLabel('API 密钥', { exact: true })).toHaveValue('')
  conflict = true
  await edit.getByRole('button', { name: '保存服务商', exact: true }).click()
  await expect(edit.getByRole('alert')).toContainText('配置已被更新')
  expect(writes[1]).not.toHaveProperty('api_key')
  await edit.getByRole('button', { name: '关闭服务商编辑', exact: true }).click()
  await page.setViewportSize({ width: 390, height: 740 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  if (process.env.ASTROAGENT_RECORD_DIR) {
    mkdirSync(process.env.ASTROAGENT_RECORD_DIR, { recursive: true })
    await page.screenshot({ path: path.join(process.env.ASTROAGENT_RECORD_DIR, info.project.name + '-provider-mobile.png'), fullPage: true })
  }
  await page.getByRole('button', { name: '删除', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: '删除服务商', exact: true }).click()
  await expect(page.locator('.provider-card')).toHaveCount(0)
  expect(await page.evaluate(() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage))).not.toContain('synthetic-not-a-credential')
})


test('provider card follows the R3 dark and light surface tokens', async ({ page }, info) => {
  const provider = {
    id: 'synthetic-theme-provider', name: 'Synthetic provider', protocol: 'openai_chat',
    base_url: 'https://models.example.org/v1', enabled: true, key_configured: true,
    models: [{ id: 'synthetic-model', label: 'Synthetic model', enabled: true, selection_id: 'synthetic-model' }],
  }
  await page.route('**/api/v1/model-providers', route => route.fulfill({
    json: { revision: 1, providers: [provider], default_model: 'synthetic-model' },
  }))
  await page.route('**/api/v1/admin/model-providers', route => route.fulfill({
    json: { revision: 1, providers: [provider], default_model: 'synthetic-model' },
  }))
  await page.goto('/settings?section=models')
  for (const [theme, surface, line] of [
    ['obsidian', 'rgb(13, 45, 66)', 'rgb(36, 67, 88)'],
    ['emerald', 'rgb(251, 253, 255)', 'rgb(209, 225, 237)'],
  ]) {
    await page.evaluate(value => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: value })), theme)
    await page.reload()
    const card = page.locator('.provider-card')
    await expect(card).toBeVisible()
    await expect(card.getByRole('heading', { name: 'Synthetic provider' })).toBeVisible()
    await expect(card).toHaveCSS('background-color', surface)
    await expect(card).toHaveCSS('border-top-color', line)
    await expect(card).toHaveCSS('opacity', '1')
    await card.screenshot({ path: info.outputPath('provider-card-' + theme + '.png'), animations: 'disabled' })
  }
})

test('MCP switch shows the saved transport and rolls back a rejected change', async ({ page }) => {
  let transport = 'direct'
  let writes = 0
  const status = () => ({
    configured: true, ready: true,
    astronomy_tool_transport: transport,
    mcp_status: transport === 'mcp' ? 'ready' : 'disabled',
    mcp_protocol_version: transport === 'mcp' ? '2026-07-28' : null,
    mcp_tools: transport === 'mcp' ? ['query_simbad', 'search_ads', 'query_gaia'] : [],
  })
  await page.route('**/api/v1/setup/status', route => route.fulfill({ json: status() }))
  await page.route('**/api/v1/setup/astronomy-transport', route => {
    expect(route.request().method()).toBe('PUT')
    if (++writes === 1) {
      return route.fulfill({ status: 409, json: { error: { code: 'transport_switch_busy', message: '合成查询正在执行' } } })
    }
    transport = route.request().postDataJSON().transport
    return route.fulfill({ json: status() })
  })
  await page.goto('/settings?section=general')
  const toggle = page.getByRole('switch', { name: '通过本地 MCP 执行天文查询' })
  await expect(toggle).toBeEnabled()
  await toggle.click()
  await expect(page.getByRole('alert').filter({ hasText: '合成查询正在执行' })).toBeVisible()
  await expect(toggle).not.toBeChecked()
  await toggle.click()
  await expect(page.getByText('MCP 已就绪', { exact: true })).toBeVisible()
  await expect(page.getByText(/协议 2026-07-28 · query_simbad \/ search_ads \/ query_gaia/)).toBeVisible()
  await expect(toggle).toBeChecked()
  await toggle.click()
  await expect(page.getByText('直连模式', { exact: true })).toBeVisible()
  await expect(toggle).not.toBeChecked()
  expect(writes).toBe(3)
})

test('ordinary users can configure personal models without shared or admin access', async ({ page }) => {
  let privilegedReads = 0
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url()).pathname
    const json = (body: unknown) => route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) })
    if (url.endsWith('/auth/session')) return json({ user: { id: 'synthetic-user', email: 'observer@example.org', admin: false }, csrf_token: 'synthetic-csrf' })
    if (url.endsWith('/auth/sessions')) return json([])
    if (url.endsWith('/setup/status') || url.includes('/admin/')) privilegedReads++
    if (url === '/api/v1/models') return json({ configured: false, default_model: '', models: [] })
    if (url === '/api/v1/model-providers') return json({ revision: 0, providers: [], default_model: '' })
    return route.continue()
  })
  await page.goto('/settings?section=models')
  await expect(page.getByRole('button', { name: '＋ 添加模型服务商', exact: true })).toBeEnabled()
  await expect(page.getByRole('tablist', { name: '切换模型配置范围', exact: true })).toHaveCount(0)
  await expect(page.getByRole('link', { name: /管理员控制台/ })).toHaveCount(0)
  expect(privilegedReads).toBe(0)
})

test('automatic naming failures remain readable without starting model jobs', async ({ page }, info) => {
  let jobs = 0
  page.on('request', value => { if (value.method() !== 'GET' && /\/jobs\/|\/rag\/answers/.test(value.url())) jobs++ })
  await page.route('**/api/v1/local-titles', route => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'synthetic_unavailable', message: 'Synthetic local status unavailable' } }) }))
  await page.goto('/settings?section=assistant')
  await expect(page.getByRole('alert').filter({ hasText: 'Synthetic local status unavailable' })).toBeVisible()
  for (const width of [1440, 1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  if (process.env.ASTROAGENT_RECORD_DIR) {
    mkdirSync(process.env.ASTROAGENT_RECORD_DIR, { recursive: true })
    await page.screenshot({ path: path.join(process.env.ASTROAGENT_RECORD_DIR, info.project.name + '-local-titles-error.png'), fullPage: true })
  }
  expect(jobs).toBe(0)
})

test('administrator layout keeps masked metadata, tabs and current-account protection', async ({ page }, info) => {
  await page.route('**/api/v1/**', async route => {
    const url = new URL(route.request().url()).pathname
    const json = (body: unknown) => route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) })
    if (url.endsWith('/auth/session')) return json({ user: { id: 'synthetic-admin', email: 'admin@example.org', admin: true }, csrf_token: 'synthetic-csrf' })
    if (url.endsWith('/admin/overview')) return json({ users: { total: 2, pending: 0, disabled: 0, administrators: 1 }, mail_configured: false, registration_available: false, mail_hour_limit: 30, registration_limit: 30 })
    if (url.endsWith('/admin/users')) return json([{ id: 'synthetic-admin', email: 'a***@example.org', active: true, admin: true }, { id: 'synthetic-user', email: 'o***@example.org', active: true, admin: false }])
    if (url.endsWith('/admin/mail') || url.endsWith('/admin/audit')) return json([])
    return route.continue()
  })
  await page.goto('/admin')
  await expect(page.getByRole('heading', { name: '账号与服务状态', exact: true })).toBeVisible()
  const current = page.getByRole('row').filter({ hasText: 'a***@example.org' })
  await expect(current.getByText('当前账号', { exact: true })).toBeVisible()
  await expect(current.getByRole('button')).toHaveCount(1)
  await expect(current.getByRole('button', { name: '配额', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '下一页', exact: true })).toHaveCount(0)
  for (const width of [1440, 1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
  if (process.env.ASTROAGENT_RECORD_DIR) {
    mkdirSync(process.env.ASTROAGENT_RECORD_DIR, { recursive: true })
    await page.screenshot({ path: path.join(process.env.ASTROAGENT_RECORD_DIR, info.project.name + '-admin-mobile.png'), fullPage: true })
  }
  const mobileSection = page.getByRole('combobox', { name: '管理分区', exact: true })
  const emptyMail = page.getByText('暂无邮件发送队列记录', { exact: true })
  const emptyAudit = page.getByText('暂无安全审计日志', { exact: true })
  await expect(mobileSection).toBeVisible()
  await expect(page.getByRole('navigation', { name: '管理分类', exact: true })).toBeHidden()
  await mobileSection.selectOption({ label: '邮件状态' })
  await expect(mobileSection).toHaveValue('mail')
  await expect(emptyMail).toBeVisible()
  await mobileSection.selectOption({ label: '审计日志' })
  await expect(mobileSection).toHaveValue('audit')
  await expect(emptyAudit).toBeVisible()

  await page.setViewportSize({ width: 1440, height: 900 })
  await expect(mobileSection).toBeHidden()
  await page.getByRole('button', { name: '邮件状态', exact: true }).click()
  await expect(page.getByRole('cell', { name: '暂无邮件发送队列记录', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '审计日志', exact: true }).click()
  await expect(page.getByRole('cell', { name: '暂无安全审计日志', exact: true })).toBeVisible()
})


test('memory has its own settings section, search and persisted switch', async ({ page }, info) => {
  let preferences = { auto_extract: true, cross_session_injection: true, history_retrieval: true, revision: 0, updated_at: null }
  await page.addInitScript(() => localStorage.setItem('astroagent.locale', 'zh-CN'))
  await page.route('**/api/v1/auth/session', route => route.fulfill({ json: { user: { id: 'memory-fixture', email: 'memory@example.org', admin: false }, csrf_token: 'fixture', idle_seconds: 3600, absolute_seconds: 7200 } }))
  await page.route('**/api/v1/auth/csrf', route => route.fulfill({ json: { csrf_token: 'fixture' } }))
  await page.route('**/api/v1/models', route => route.fulfill({ json: { configured: false, default_model: '', models: [] } }))
  await page.route('**/api/v1/model-providers', route => route.fulfill({ json: { revision: 0, providers: [], default_model: '' } }))
  await page.route('**/api/v1/local-titles', route => route.fulfill({ status: 503, json: { error: {code: 'fixture', message: 'Local title fixture' } } }))
  await page.route('**/api/v1/memories/summary', route => route.fulfill({ json: { enabled: preferences.auto_extract, has_memory: false, summary_text: '', sections: [], preferences } }))
  await page.route('**/api/v1/memories/preferences', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: preferences })
    const change = route.request().postDataJSON()
    expect(change.expected_revision).toBe(preferences.revision)
    preferences = { ...preferences, auto_extract: change.auto_extract, cross_session_injection: change.cross_session_injection, history_retrieval: change.history_retrieval, revision: preferences.revision + 1 }
    return route.fulfill({ json: preferences })
  })
  await page.goto('/settings?section=models')
  await expect(page.locator('.settings-detail-heading h2')).toHaveText('模型')
  await expect(page.getByRole('heading', { name: '记忆功能' })).toHaveCount(0)
  await page.getByLabel('搜索设置').fill('jiyi')
  await expect(page.locator('.settings-nav-title').filter({ hasText: /^模型$/ })).toHaveCount(0)
  await page.locator('.settings-nav-item').filter({ has: page.locator('.settings-nav-title', { hasText: /^记忆$/ }) }).click()
  await expect(page).toHaveURL(/section=memory/)
  await expect(page.getByRole('heading', { name: '记忆摘要' })).toBeVisible()
  await expect(page.getByRole('button', { name: '添加记忆' })).toBeVisible()
  await page.getByRole('switch', { name: '开启记忆' }).uncheck()
  await expect.poll(() => preferences.auto_extract || preferences.cross_session_injection || preferences.history_retrieval).toBe(false)
  await page.reload()
  await expect(page.getByRole('switch', { name: '开启记忆' })).not.toBeChecked()
  await page.screenshot({ path: info.outputPath('memory-desktop.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.getByRole('heading', { name: '记忆摘要' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: info.outputPath('memory-mobile.png'), animations: 'disabled' })
})


test('Zotero connection is managed in settings without entering the literature workspace', async ({ page }, info) => {
  let connected = false, collectionReads = 0
  const status = () => connected ? { connected: true, read_only_verified: true, zotero_user_id: '1234567', key_hint: '••••test' } : { connected: false, read_only_verified: false }
  await page.addInitScript(() => localStorage.setItem('astroagent.locale', 'zh-CN'))
  await page.route('**/api/v1/auth/session', route => route.fulfill({ json: { user: { id: 'zotero-connection-fixture', email: 'fixture@example.org', admin: false }, csrf_token: 'fixture', idle_seconds: 3600, absolute_seconds: 7200 } }))
  await page.route('**/api/v1/auth/csrf', route => route.fulfill({ json: { csrf_token: 'fixture' } }))
  await page.route('**/api/v1/models', route => route.fulfill({ json: { configured: false, default_model: '', models: [] } }))
  await page.route('**/api/v1/memories/summary', route => route.fulfill({ json: { enabled: true, has_memory: false, summary_text: '', sections: [] } }))
  await page.route('**/api/v1/literature/zotero/status', route => route.fulfill({ json: status() }))
  await page.route('**/api/v1/literature/zotero/collections', route => { collectionReads++; return route.fulfill({ json: { collections: [] } }) })
  await page.route('**/api/v1/literature/zotero/connection', route => {
    if (route.request().method() === 'DELETE') { connected = false; return route.fulfill({ status: 204 }) }
    expect(route.request().method()).toBe('PUT')
    expect(route.request().postDataJSON()).toEqual({ zotero_user_id: '1234567', api_key: 'synthetic-readonly-test' })
    connected = true
    return route.fulfill({ json: status() })
  })
  await page.goto('/settings')
  await expect(page.locator('.settings-detail-heading h2')).toHaveText('通用设置')
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(page.locator('.settings-detail-heading h2')).toBeVisible()
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/settings?section=privacy')
  const research = page.locator('.settings-nav-group').filter({ has: page.locator('.settings-nav-title', { hasText: /^文献与引用$/ }) })
  await expect(research.locator('.settings-nav-title', { hasText: /^翻译$/ })).toBeVisible()
  await expect(page.locator('.settings-nav-title', { hasText: /^外观$/ })).toBeVisible()
  await page.getByRole('button', { name: '管理连接' }).click()
  const modal = page.getByRole('dialog', { name: 'Zotero 连接' })
  await expect(modal).toBeVisible()
  await expect(modal.getByRole('tablist')).toHaveCount(0)
  await modal.getByLabel('Zotero User ID', { exact: true }).fill('1234567')
  await modal.getByLabel('Zotero 只读 API Key', { exact: true }).fill('synthetic-readonly-test')
  await modal.getByRole('button', { name: '验证并绑定只读密钥' }).click()
  await expect(modal.getByText('Zotero 已绑定', { exact: true })).toBeVisible()
  await expect(modal.getByText('ID: 1234567', { exact: true })).toBeVisible()
  await expect.poll(async () => (await modal.boundingBox())?.height ?? 999).toBeLessThan(320)
  await expect(modal.getByLabel('选择 Zotero 集合')).toHaveCount(0)
  expect(collectionReads).toBe(0)
  await expect(page).toHaveURL(/section=privacy/)
  await page.screenshot({ path: info.outputPath('connection-desktop.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await modal.getByRole('button', { name: '解绑', exact: true }).click()
  await expect(modal.getByLabel('Zotero User ID', { exact: true })).toBeVisible()
  await expect(modal.getByLabel('Zotero 只读 API Key', { exact: true })).toHaveValue('')
  await page.screenshot({ path: info.outputPath('connection-mobile.png'), animations: 'disabled' })
  await modal.getByRole('button', { name: '完成', exact: true }).click()
  await expect(modal).not.toBeVisible()
  await expect(page).toHaveURL(/section=privacy/)
  expect(connected).toBe(false)
  expect(JSON.stringify(await page.evaluate(() => localStorage))).not.toContain('synthetic-readonly-test')
})
