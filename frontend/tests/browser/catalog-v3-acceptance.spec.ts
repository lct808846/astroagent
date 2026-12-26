import { test, expect } from '@playwright/test'

const publicSurvey = { id: '11111111-1111-4111-8111-111111111111', name: '公开巡天', role: 'member' }
const otherGroup = { id: '22222222-2222-4222-8222-222222222222', name: '其他集合', role: 'member' }

const entries = [
  ...Array.from({ length: 4 }, (_, i) => ({ name: 'Gaia DR3 fixture ' + i, tags: [] })),
  ...Array.from({ length: 3 }, (_, i) => ({ name: 'Gaia DR4 · fixture ' + i, tags: [] })),
  ...Array.from({ length: 2 }, (_, i) => ({ name: 'Infrared fixture ' + i, tags: ['2MASS'] })),
  { name: 'Unknown fixture', tags: [] },
  { name: 'LAMOST fixture 0', tags: [] },
  { name: 'LAMOST fixture 1', tags: [] },
].map((entry, i) => {
  const group = i < 10 ? publicSurvey : otherGroup
  return {
    ...entry, id: String(i + 1).padStart(8, '0') + '-1111-4111-8111-111111111111',
    name: entry.name, key: `fixture_${i}`, group_id: group.id, group_name: group.name,
    description: 'Synthetic acceptance fixture only', latest_version: 1, can_manage: false,
    display_order: i, asset_type: 'catalog', band: '', facility: '', target_name: '',
    icrs_ra: null, icrs_dec: null, radius_deg: null, obs_mjd: null,
    policy: { allow_download: false, allow_copy: false, allow_model_summary: false, allow_model_rows: false },
  }
})

test('catalog filtered count and complete survey classifications', async ({ page }) => {
  await page.goto('/workbench')
  await page.route('**/api/v1/catalogs?**', route => {
    const group = new URL(route.request().url()).searchParams.get('group_id')
    const rows = group ? entries.filter(entry => entry.group_id === group) : entries
    // Intentionally return only four full cards; the count and categories must
    // use the authoritative total and the complete lightweight index.
    return route.fulfill({ json: {
      items: rows.slice(0, 4), groups: [publicSurvey, otherGroup], has_more: rows.length > 4,
      total_items: rows.length, counts_by_type: { catalog: entries.length },
    } })
  })
  await page.route('**/api/v1/catalogs/index?**', route => route.fulfill({ json: {
    items: entries, groups: [publicSurvey, otherGroup], counts_by_type: { catalog: entries.length },
    total_items: entries.length,
  } }))
  await page.route('**/api/v1/catalogs/facets', route => route.fulfill({ json: { tags: [], facilities: [] } }))
  await page.goto('/catalogs')
  await expect(page.locator('.catalog-dir-title-row')).toContainText('12 张星表')
  const survey = page.locator('.survey-browser')
  const heading = (name: string) => survey.locator('.survey-heading').filter({
    has: page.getByText(name, { exact: true }),
  })
  for (const [name, count] of [['Gaia DR3', '4'], ['Gaia DR4', '3'], ['2MASS', '2'], ['未分类', '1']]) {
    await expect(heading(name)).toBeVisible()
    await expect(heading(name)).toHaveText(name)
    await expect(survey.locator('.survey-group').filter({ has: page.getByText(name, { exact: true }) })
      .locator('.survey-item')).toHaveCount(Number(count))
  }
  await heading('2MASS').click()
  await expect(survey.getByText('全天近红外测光', { exact: true })).toBeVisible()
  await heading('Gaia DR4').click()
  await expect(survey.getByRole('button', { name: 'Gaia DR4 · fixture 0' })).toHaveText('fixture 0')
  await page.locator('.collection-toggle').click()
  await page.locator('.catalog-tree-project-btn').filter({ hasText: publicSurvey.name }).click()
  await expect(page.locator('.catalog-dir-title-row')).toContainText('10 张星表')
})

test('survey section and single release remember disclosure independently', async ({ page }) => {
  await page.goto('/workbench')
  const items = entries.filter(entry => entry.name.startsWith('Gaia DR4')).slice(0, 2)
  const json = {
    items, groups: [publicSurvey], has_more: false, total_items: items.length,
    counts_by_type: { catalog: items.length },
  }
  await page.route('**/api/v1/catalogs?**', route => route.fulfill({ json }))
  await page.route('**/api/v1/catalogs/index?**', route => route.fulfill({ json }))
  await page.route('**/api/v1/catalogs/facets', route => route.fulfill({ json: { tags: [], facilities: [] } }))
  await page.goto('/catalogs')
  const section = page.locator('.survey-browser')
  const heading = section.locator('.catalog-directory-heading')
  const release = section.locator('.survey-group')
  await expect(section).toHaveJSProperty('open', true)
  await expect(release).toHaveJSProperty('open', false)
  await release.locator('summary').press('Enter')
  await expect(release.locator('.survey-item').first()).toBeVisible()
  await heading.click()
  await page.reload()
  await expect(section).toHaveJSProperty('open', false)
  await heading.click()
  await expect(release.locator('.survey-item').first()).toBeVisible()
  await release.locator('summary').click()
  await page.reload()
  await expect(section).toHaveJSProperty('open', true)
  await expect(release).toHaveJSProperty('open', false)
})

test('extension database exposes three placeholders and no data ingestion', async ({ page }) => {
  await page.goto('/extensions')
  const panel = page.locator('.extensions')
  await expect(panel.getByRole('heading', { name: '扩展数据库' })).toBeVisible()
  for (const name of ['低空数据', '生态数据', '医学数据库']) {
    await panel.getByRole('button', { name, exact: true }).click()
    await expect(panel.getByRole('heading', { name, exact: true })).toBeVisible()
    await expect(panel.getByRole('status')).toContainText('暂未开放')
    await expect(panel.locator('input, form, table')).toHaveCount(0)
    await panel.getByRole('button', { name: '返回', exact: true }).click()
  }
})
