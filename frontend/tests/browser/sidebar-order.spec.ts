import { test, expect } from '@playwright/test'

test('project headers can be dragged without moving conversations or changing the selected page', async ({ page, request }) => {
  page.setDefaultTimeout(15000)
  const suffix = Date.now().toString()
  const names = ['合成项目 A ' + suffix, '合成项目 B ' + suffix]
  const projects = []
  for (const name of names) {
    const response = await request.post('/api/v1/projects', { data: { name } })
    expect(response.ok()).toBeTruthy()
    projects.push(await response.json())
  }
  const created = await request.post('/api/v1/conversations', { data: { title: '归属保持不变 ' + suffix, project_id: projects[0].id } })
  expect(created.ok()).toBeTruthy()
  const cid = (await created.json()).id
  await page.goto('/workbench')
  const rows = page.locator('.sidebar-project-row').filter({ hasText: suffix })
  await expect(rows).toHaveCount(2)
  const order = await rows.locator('.sidebar-project-item').allTextContents()
  await rows.nth(1).dragTo(rows.nth(0), { targetPosition: { x: 80, y: 2 } })
  await expect(rows.locator('.sidebar-project-item')).toHaveText([...order].reverse())
  await expect(page).toHaveURL('/workbench')
  await page.reload()
  await expect(rows.locator('.sidebar-project-item')).toHaveText([...order].reverse())
  const actual = await (await request.get('/api/v1/projects/memberships')).json()
  expect(actual[cid]).toBe(projects[0].id)
  const recent = page.locator('.conversation-item').filter({ hasText: '归属保持不变 ' + suffix })
  await expect(recent).toHaveCount(1)
  await expect(recent).toHaveAttribute('draggable', 'false')
})

test('catalog category header drag only changes the sidebar ordering and survives reload', async ({ page }) => {
  page.setDefaultTimeout(15000)
  await page.goto('/workbench')
  const groups = [
    { id: '11111111-1111-4111-8111-111111111111', name: '合成星表分类 A', role: 'member' },
    { id: '22222222-2222-4222-8222-222222222222', name: '合成星表分类 B', role: 'member' },
  ]
  const entries = groups.map((group, i) => ({
    id: String(i + 1).padStart(8, '0') + '-1111-4111-8111-111111111111',
    name: '合成星表 ' + (i + 1), key: 'fixture_' + i, group_id: group.id, group_name: group.name,
    description: 'Synthetic fixture only', latest_version: 1, can_manage: false,
    display_order: i, asset_type: 'catalog', band: '', facility: '', target_name: '', tags: [],
    icrs_ra: null, icrs_dec: null, radius_deg: null, obs_mjd: null,
    policy: { allow_download: false, allow_copy: false, allow_model_summary: false, allow_model_rows: false },
  }))
  let filterRequests = 0
  await page.route('**/api/v1/catalogs?**', route => {
    filterRequests++
    const group = new URL(route.request().url()).searchParams.get('group_id')
    const items = group ? entries.filter(entry => entry.group_id === group) : entries
    return route.fulfill({ json: { items, groups, has_more: false, total_items: items.length, counts_by_type: { catalog: entries.length } } })
  })
  await page.route('**/api/v1/catalogs/index?**', route => route.fulfill({ json: {
    items: entries, groups, counts_by_type: { catalog: entries.length }, total_items: entries.length,
  } }))
  await page.route('**/api/v1/catalogs/facets', route => route.fulfill({ json: { tags: [], facilities: [] } }))
  await page.goto('/catalogs')
  const collections = page.locator('.collection-toggle')
  await expect(collections).toHaveAttribute('aria-expanded', 'false')
  await expect(page.locator('.catalog-tree')).toBeHidden()
  await collections.press('Enter')
  const rows = page.locator('.catalog-tree-project-row')
  const headers = rows.locator('.catalog-tree-project-name')
  const cards = page.locator('.catalog-project-card-name')
  await expect(headers).toHaveText(groups.map(group => group.name), { timeout: 15000 })
  await expect(cards).toHaveText(entries.map(entry => entry.name))
  const beforeRequests = filterRequests
  const beforeURL = page.url()
  await rows.nth(1).dragTo(rows.nth(0), { targetPosition: { x: 80, y: 2 } })
  await expect(headers).toHaveText([...groups].reverse().map(group => group.name))
  await expect(cards).toHaveText(entries.map(entry => entry.name))
  expect(filterRequests).toBe(beforeRequests)
  expect(page.url()).toBe(beforeURL)
  await page.reload()
  await expect(collections).toHaveAttribute('aria-expanded', 'true')
  await expect(headers).toHaveText([...groups].reverse().map(group => group.name))
  const firstFolder = rows.first().locator('.catalog-tree-toggle')
  await expect(firstFolder).toHaveAttribute('aria-expanded', 'false')
  await firstFolder.click()
  await collections.click()
  await page.reload()
  await expect(collections).toHaveAttribute('aria-expanded', 'false')
  await collections.click()
  await expect(firstFolder).toHaveAttribute('aria-expanded', 'true')
  await expect(cards).toHaveText(entries.map(entry => entry.name))
})
