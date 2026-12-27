import { expect, test } from '@playwright/test'

test('image collection filters, saves multiple images, searches project, and opens mobile detail', async ({ page, request }) => {
  const created = await request.post('/api/v1/projects', { data: { name: '图像收藏合成验收' } })
  expect(created.status()).toBe(201)
  const { id: projectId } = await created.json()
  const fixtures = [
    { id: '8bd6a478-d31e-46b9-ac36-f1d854fc6450', filename: 'qa-01.fits', target_name: 'QA M45', em_band: 'optical', s_ra: 56.75 },
    { id: '8bd6a478-d31e-46b9-ac36-f1d854fc6451', filename: 'qa-02.fits', target_name: 'QA M42', em_band: 'infrared', s_ra: 83.82 },
    { id: '8bd6a478-d31e-46b9-ac36-f1d854fc6452', filename: 'qa-other.fits', target_name: 'OTHER', em_band: 'radio', s_ra: 122.5 },
  ].map(row => ({
    obs_collection: 'Synthetic', obs_id: 'test', facility_name: 'QA', instrument_name: 'QA',
    dataproduct_type: 'image', calib_level: 2, s_dec: 23.1, s_fov: 0.1, s_radius: 0.05,
    s_pixel_scale: 0.2, s_xel1: 100, s_xel2: 100, t_min: null, t_max: null, t_exptime: 20,
    obs_date: '2026-12-01T00:00:00Z', em_filter: 'G', airmass: 1.2, seeing: 0.2,
    sky_background: null, data_rights: 'public', release_date: null, downloadable: true,
    file_size: 4096, store_mode: 'local', linked_catalog_id: null, archived: false,
    created: '2026-12-01T00:00:00Z', can_download: true, has_thumb: false, corners: [],
    ...row,
  }))
  const refs = new Map<string, string>()
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/v1/images/search?*', async route => {
    const q = new URL(route.request().url()).searchParams.get('q') || ''
    const items = fixtures.filter(row => row.target_name.toLowerCase().includes(q.toLowerCase()))
    await route.fulfill({ json: { items, total: items.length, page: 1, page_size: 24, pages: 1, truncated: false } })
  })
  let filteredFacetRequests = 0
  await page.route('**/api/v1/images/facets?*', route => {
    const q = new URL(route.request().url()).searchParams.get('q')
    if (q === 'QA' && ++filteredFacetRequests === 1) return route.fulfill({ status: 503, json: {} })
    return route.fulfill({ json: { total: 3, facets: {} } })
  })
  await page.route('**/api/v1/images/*', async route => {
    const id = new URL(route.request().url()).pathname.split('/').at(-1)
    const image = fixtures.find(row => row.id === id)
    if (!image) return route.fallback()
    await route.fulfill({ json: { ...image, has_preview: false, fits_header: {}, sha256: 'a'.repeat(64) } })
  })
  await page.route(`**/api/v1/projects/${projectId}/images`, async route => {
    if (route.request().method() === 'POST') {
      const change = route.request().postDataJSON() as { ids: string[]; remove?: boolean; note?: string }
      for (const id of change.ids) {
        if (change.remove) refs.delete(id)
        else refs.set(id, change.note ?? refs.get(id) ?? '')
      }
      return route.fulfill({ json: { total: refs.size } })
    }
    return route.fulfill({ json: { items: fixtures.filter(row => refs.has(row.id)).map(row => ({
      ...row, note: refs.get(row.id), changed: false,
    })), unavailable: [] } })
  })
  try {
    await page.goto('/images')
    await expect(page.locator('.image-card')).toHaveCount(3)
    await page.locator('#img-q').fill('QA')
    await page.getByRole('button', { name: '检索图像', exact: true }).click()
    await expect(page.locator('.image-card')).toHaveCount(2)
    await expect(page.getByText('暂时无法加载筛选统计。')).toBeVisible()
    await page.getByRole('button', { name: '检索图像', exact: true }).click()
    await expect.poll(() => filteredFacetRequests).toBe(2)
    await page.getByRole('checkbox', { name: fixtures[0].filename }).check()
    await page.getByRole('checkbox', { name: fixtures[1].filename }).check()
    await page.getByRole('button', { name: '保存到项目 · 2', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '保存图像到项目' })
    await expect(dialog).toBeVisible()
    await page.mouse.click(4, 4)
    await page.waitForTimeout(350)
    await expect(dialog).toBeVisible()
    // The fixture may contain existing projects, so explicitly select our own.
    await dialog.getByRole('button', { name: '选择目标科研项目' }).click()
    await page.getByRole('option', { name: '图像收藏合成验收', exact: true }).click()
    await dialog.getByRole('button', { name: '保存到项目', exact: true }).click()
    await expect(dialog).not.toBeVisible()
    expect([...refs.keys()].sort()).toEqual(fixtures.slice(0, 2).map(row => row.id).sort())

    await page.goto(`/projects/${projectId}/resources/images`)
    const collection = page.locator('.project-images')
    await expect(collection.locator('article')).toHaveCount(2)
    await collection.getByPlaceholder('目标、波段、日期、坐标或备注').fill('infrared')
    await expect(collection.locator('article')).toHaveCount(1)
    const article = collection.locator('article')
    await article.getByPlaceholder('备注或标签').fill('QA private note')
    await article.getByRole('button', { name: '保存备注', exact: true }).click()
    await expect.poll(() => refs.get(fixtures[1].id)).toBe('QA private note')
    await collection.getByPlaceholder('目标、波段、日期、坐标或备注').fill('QA private note')
    await expect(collection.locator('article')).toHaveCount(1)

    await page.setViewportSize({ width: 390, height: 844 })
    await article.getByRole('link', { name: fixtures[1].target_name }).click()
    await expect(page).toHaveURL('/images/' + fixtures[1].id)
    const detail = page.getByRole('complementary', { name: '图像详情' })
    await expect(detail.getByRole('heading', { name: fixtures[1].target_name })).toBeVisible()
    await detail.getByRole('button', { name: '保存到项目', exact: true }).click()
    await expect(dialog).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(dialog).not.toBeVisible()
    await expect(detail).toBeVisible()
    await detail.getByRole('button', { name: '返回图像列表' }).click()
    await expect(page).toHaveURL('/images')
    await expect(detail).not.toBeVisible()
    await page.goto(`/projects/${projectId}/resources/images`)
    await expect(collection.locator('article')).toHaveCount(2)
    await collection.locator('article').filter({ hasText: fixtures[1].target_name })
      .getByRole('button', { name: '移出项目', exact: true }).click()
    await expect(collection.locator('article')).toHaveCount(1)
    expect(refs.has(fixtures[1].id)).toBe(false)
    expect(errors).toEqual([])
  } finally {
    const response = await request.get(`/api/v1/projects/${projectId}`)
    if (response.ok()) await request.delete(`/api/v1/projects/${projectId}`, {
      data: { expected_revision: (await response.json()).revision, confirm: true },
    })
  }
})
