import { test, expect } from '@playwright/test'

test('sidebar star table sorting appears immediately, never clears rows while saving, and rolls back on failure', async ({ page }) => {
  page.setDefaultTimeout(15000)
  const groups = [{ id: '11111111-1111-4111-8111-111111111111', name: '合成排序分类', role: 'admin' }]
  const entries = [0, 1].map(i => ({
    id: String(i + 1).padStart(8, '0') + '-1111-4111-8111-111111111111',
    name: '合成排序星表 ' + (i + 1), key: 'sort_fixture_' + i, group_id: groups[0]!.id,
    group_name: groups[0]!.name, description: 'Synthetic fixture only', latest_version: 1,
    can_manage: true, display_order: i + 1, asset_type: 'catalog', band: '', facility: '', target_name: '', tags: [],
    icrs_ra: null, icrs_dec: null, radius_deg: null, obs_mjd: null,
    policy: { allow_download: false, allow_copy: false, allow_model_summary: false, allow_model_rows: false },
  }))
  let serverOrder = [...entries]
  let directoryReads = 0, writes = 0, indexReads = 0, rejectWrite = false
  let releaseWrite!: () => void, releaseIndex!: () => void
  const writeGate = new Promise<void>(resolve => { releaseWrite = resolve })
  const indexGate = new Promise<void>(resolve => { releaseIndex = resolve })
  await page.route('**/api/v1/catalogs?**', route => {
    directoryReads++
    return route.fulfill({ json: { items: serverOrder, groups, has_more: false, total_items: 2, counts_by_type: { catalog: 2 } } })
  })
  await page.route('**/api/v1/catalogs/index?**', async route => {
    indexReads++
    if (writes === 1) await indexGate
    return route.fulfill({ json: { items: serverOrder, groups, counts_by_type: { catalog: 2 }, total_items: 2 } })
  })
  await page.route('**/api/v1/catalogs/*/order', async route => {
    writes++
    if (rejectWrite) return route.fulfill({ status: 409, json: { error: { code: 'catalog_order_changed', message: '合成顺序冲突' } } })
    await writeGate
    serverOrder = [entries[1]!, entries[0]!].map((entry, i) => ({ ...entry, display_order: i + 1 }))
    return route.fulfill({ status: 204, body: '' })
  })
  await page.route('**/api/v1/catalogs/facets', route => route.fulfill({ json: { tags: [], facilities: [] } }))
  await page.goto('/workbench')
  await page.goto('/catalogs')
  await page.locator('.collection-toggle').click()
  const group = page.locator('.catalog-tree-group').filter({ hasText: '合成排序分类' })
  const toggle = group.locator('.catalog-tree-toggle')
  await expect(toggle).toBeVisible({ timeout: 20000 })
  if (await toggle.getAttribute('aria-expanded') !== 'true') await toggle.click()
  const names = group.locator('.catalog-directory-item strong')
  const rows = group.locator('.catalog-tree-children li').filter({ has: page.locator('.catalog-directory-item') })
  const cards = page.locator('.catalog-project-card-name')
  await expect(names).toHaveText(entries.map(entry => entry.name))
  await expect(cards).toHaveText(entries.map(entry => entry.name))
  const beforeReads = directoryReads
  const initialIndexReads = indexReads
  await rows.nth(1).locator('button').dragTo(rows.nth(0), { targetPosition: { x: 50, y: 2 } })
  await expect.poll(() => writes).toBe(1)
  // The POST remains deliberately unresolved; the visible rows must have moved already.
  await expect(names).toHaveText([entries[1]!.name, entries[0]!.name])
  await expect(group.getByText('加载中…', { exact: true })).toHaveCount(0)
  await expect(cards).toHaveText(entries.map(entry => entry.name))
  releaseWrite()
  await expect.poll(() => indexReads).toBe(initialIndexReads + 1)
  // Even an unresolved background index fetch must not replace visible rows with a loader.
  await expect(names).toHaveText([entries[1]!.name, entries[0]!.name])
  await expect(group.getByText('加载中…', { exact: true })).toHaveCount(0)
  await expect(cards).toHaveText(entries.map(entry => entry.name))
  expect(directoryReads).toBe(beforeReads)
  // The next drag remains available even while the preceding quiet index
  // verification is unresolved. Failed second write rolls back.
  rejectWrite = true
  await rows.nth(1).locator('button').dragTo(rows.nth(0), { targetPosition: { x: 50, y: 2 } })
  await expect.poll(() => writes).toBe(2)
  await expect(names).toHaveText([entries[1]!.name, entries[0]!.name])
  const refreshed = page.waitForResponse(response => response.url().includes('/catalogs/index?') && response.ok())
  releaseIndex()
  await refreshed
  await expect(names).toHaveText([entries[1]!.name, entries[0]!.name])
  await expect(group.getByText('加载中…', { exact: true })).toHaveCount(0)
  await expect(cards).toHaveText(entries.map(entry => entry.name))
  expect(directoryReads).toBe(beforeReads)
})
