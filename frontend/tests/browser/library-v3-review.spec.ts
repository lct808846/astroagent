import { expect, test, type Page } from '@playwright/test'

const key = 'd9ed8b47-8e0a-46fc-9f79-7ca914d01a90'
const editionId = 'd9ed8b47-8e0a-46fc-9f79-7ca914d01a91'
const book = { title: '合成馆藏验收', authors: 'Synthetic author', identifier: 'QA-2026', edition: '1', kind: 'article', subjects: ['astronomy'] }
const file = { id: key, format: 'txt', size: 32, sha256: 'a'.repeat(64), identifier: book.identifier }
const edition = { id: editionId, work_id: editionId, revision: 1, book, files: [file], item_id: null }
const inspection = { ...file, book, evidence: { astronomy: 'synthetic' }, vocabulary: 'test', missing: [] }
const initialSubmission = { ...file, book, rights: '', revision: 1, status: 'pending', submitter: 'QA投稿人', reason: '', submitted_at: '2026-12-26T00:00:00Z', edition_id: null, evidence: {}, vocabulary: 'test' }

async function fixture(page: Page, admin: boolean, initiallyPending = true) {
  await page.addInitScript(() => localStorage.setItem('astroagent.locale', 'zh-CN'))
  await page.route('**/api/v1/auth/session', route => route.fulfill({
    json: { user: { id: 'v3-library-fixture', email: 'fixture@example.org', admin }, csrf_token: 'fixture', idle_seconds: 3600, absolute_seconds: 7200 },
  }))
  await page.route('**/api/v1/domains', route => route.fulfill({ json: { items: [] } }))
  await page.route('**/api/v1/library/translation-profile', route => route.fulfill({
    json: { revision: 0, model: '', target: 'zh', auto: false, bilingual: true, terms: [] },
  }))
  await page.route('**/api/v1/library/status', route => route.fulfill({ json: { public: true, private: true } }))
  await page.route(/\/api\/v1\/literature\/items(?:\?.*)?$/, route => route.fulfill({
    json: { items: [], total: 0, page: 1, page_size: 20, has_more: false, available_years: [], available_tags: [] },
  }))
  await page.route(/\/api\/v1\/library\/editions(?:\?.*)?$/, route => route.fulfill({ json: { items: [edition], has_more: false, total: 1 } }))
  await page.route('**/api/v1/library/editions/' + editionId, route => route.fulfill({ json: edition }))
  await page.route('**/api/v1/library/files/' + key + '/preview?**', route => route.fulfill({
    json: { text: '合成在线阅读原文', chapters: ['正文'] },
  }))
  let submission = initiallyPending ? { ...initialSubmission } : undefined
  await page.route(/\/api\/v1\/(?:admin\/)?library\/submissions(?:\/mine)?\?.*$/, route => {
    const status = new URL(route.request().url()).searchParams.get('status')
    const items = submission && (!status || submission.status === status) ? [submission] : []
    return route.fulfill({ json: { items, total: items.length, has_more: false } })
  })
  await page.route('**/api/v1/library/inspect', route => route.fulfill({ json: inspection }))
  await page.route('**/api/v1/library/submissions', route => {
    expect(route.request().method()).toBe('POST')
    expect(route.request().postData()).toContain('"rights":""')
    expect(route.request().postData()).toContain('"confirmed":true')
    submission = { ...initialSubmission }
    return route.fulfill({ json: { id: key, revision: 1 } })
  })
  await page.route('**/api/v1/admin/library/submissions/' + key + '/decision', route => {
    const payload = route.request().postDataJSON()
    expect(payload.action).toBe('return')
    expect(payload.reason).toBe('合成退回原因')
    submission = { ...initialSubmission, status: 'returned', reason: payload.reason }
    return route.fulfill({ json: { edition_id: null } })
  })
  await page.route('**/api/v1/library/submissions/' + key + '/withdraw?**', route => {
    expect(new URL(route.request().url()).searchParams.get('revision')).toBe('1')
    submission = { ...initialSubmission, status: 'withdrawn', revision: 2 }
    return route.fulfill({ json: { revision: 2 } })
  })
}

for (const [theme, paper, ink] of [
  ['obsidian', 'rgb(9, 38, 56)', 'rgb(229, 242, 250)'],
  ['emerald', 'rgb(251, 253, 255)', 'rgb(16, 45, 66)'],
]) {
  test(`personal overview and document import follow the ${theme} workspace`, async ({ page }) => {
    await personalFixture(page)
    await page.addInitScript(theme => {
      localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme }))
    }, theme)
    await page.goto('/literature')
    const overview = page.locator('.library-overview')
    await expect(overview).toHaveCSS('background-color', paper)
    await expect(overview.locator('.reading-entry strong')).toHaveCSS('color', ink)
    await expect(overview).toContainText('1 篇')
    const rail = page.locator('.lit-list-pane')
    await expect(rail.getByRole('button', { name: /文献总览|上传文档/ })).toHaveCount(0)
    await rail.locator('.lit-header-import-btn').click()
    await page.getByRole('button', { name: '上传文档', exact: true }).click()
    await expect(page.getByRole('dialog', { name: '上传个人文献' })).toBeVisible()
  })
}

test('personal and public library overviews, paper palette, navigation and reader', async ({ page }) => {
  await fixture(page, true)
  await page.goto('/literature')
  const personal = page.locator('.literature-workspace')
  await expect(personal.locator('.library-overview')).toBeVisible()
  await expect(personal.locator('.library-overview')).toHaveAccessibleName('个人文献总览')
  await expect(personal.locator('.library-overview')).toHaveCSS('background-color', 'rgb(9, 38, 56)')
  await expect(personal.getByRole('heading', { name: '添加第一篇文献' })).toBeVisible()
  await personal.locator('.lit-detail-bar a[href="/library"]').click()
  await expect(page).toHaveURL(/\/library$/)
  const publicLibrary = page.locator('.shared-library')
  const summary = publicLibrary.locator('.library-overview')
  await expect(summary).toBeVisible()
  await expect(summary).toContainText('馆藏总览')
  await expect(summary.getByRole('button', { name: /合成馆藏验收/ })).toBeVisible()
  await expect(summary).toHaveCSS('background-color', 'rgb(9, 38, 56)')
  await expect(summary).toHaveCSS('color', 'rgb(229, 242, 250)')
  const sizes = await publicLibrary.evaluate(el => {
    const rail = el.querySelector('.library-rail')!.getBoundingClientRect()
    const detail = el.querySelector('.library-detail')!.getBoundingClientRect()
    return { rail: rail.width, detail: detail.width }
  })
  expect(sizes.detail).toBeGreaterThan(sizes.rail * 2)
  await summary.getByRole('button', { name: /合成馆藏验收/ }).click()
  await expect(page).toHaveURL(new RegExp('/library/' + editionId + '$'))
  await expect(publicLibrary.getByRole('heading', { name: book.title })).toBeVisible()
  await expect(publicLibrary.locator('article.reading-sheet')).toHaveCSS('background-color', 'rgb(9, 38, 56)')
  await publicLibrary.getByRole('button', { name: '在线阅读', exact: true }).click()
  const reader = page.getByRole('dialog', { name: '在线阅读' })
  await expect(reader).toContainText('合成在线阅读原文')
  await reader.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(reader).toBeHidden()
  await publicLibrary.locator('.library-detail-header a[href="/literature"]').click()
  await expect(personal).toBeVisible()
  await personal.locator('.lit-detail-bar a[href="/library"]').click()
  await expect(summary).toBeVisible()
  // A completed delayed render from the previous view cannot redirect to the personal library.
  await expect(page).toHaveURL(/\/library$/)
})

test('review return action, submitter and filters remain accessible in empty results', async ({ page }) => {
  await fixture(page, true)
  await page.goto('/library')
  const publicLibrary = page.locator('.shared-library')
  await publicLibrary.getByRole('button', { name: '审核', exact: true }).click()
  const overview = publicLibrary.locator('.library-overview')
  await expect(overview).toContainText('审核管理')
  await expect(overview).toContainText('投稿人 · QA投稿人')
  await overview.getByRole('button', { name: '待审核', exact: true }).click()
  await overview.getByRole('button', { name: /合成馆藏验收/ }).click()
  await expect(publicLibrary.locator('article.reading-sheet')).toContainText('投稿人 · QA投稿人')
  await publicLibrary.getByRole('button', { name: '退回', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '退回' })
  await dialog.getByLabel('处理原因').fill('合成退回原因')
  await dialog.getByRole('button', { name: /确认.*退回/ }).click()
  await expect(dialog).toBeHidden()
  await expect(overview).toContainText('暂无匹配记录')
  await overview.getByRole('button', { name: '已退回', exact: true }).click()
  await expect(overview).toContainText('合成馆藏验收')
  await expect(overview).toContainText('投稿人 · QA投稿人')
})

test('member can submit without a distribution note and withdraw pending submission', async ({ page }) => {
  await fixture(page, false, false)
  await page.goto('/library')
  const publicLibrary = page.locator('.shared-library')
  await publicLibrary.getByRole('button', { name: '投稿', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '投稿到公共图书馆' })
  await dialog.locator('input[type=file]').setInputFiles({ name: 'sample.txt', mimeType: 'text/plain', buffer: Buffer.from('Synthetic test data') })
  const rights = dialog.getByLabel('传播授权依据（选填）')
  await expect(rights).toBeVisible()
  await expect(rights).not.toHaveAttribute('required', '')
  await expect(rights).toHaveValue('')
  const submit = dialog.getByRole('button', { name: '提交审核' })
  await expect(submit).toBeDisabled()
  await dialog.getByLabel('我有权向全部站内成员共享以上书目和文件。').check()
  await submit.click()
  await expect(dialog).toBeHidden()
  const overview = publicLibrary.locator('.library-overview')
  await expect(overview).toContainText('我的投稿')
  await expect(overview).toContainText('QA投稿人')
  await overview.getByRole('button', { name: /合成馆藏验收/ }).click()
  await publicLibrary.getByRole('button', { name: '撤回投稿' }).click()
  await expect(overview).toContainText('合成馆藏验收')
  await overview.getByRole('button', { name: '已撤回', exact: true }).click()
  await overview.getByRole('button', { name: /合成馆藏验收/ }).click()
  await expect(publicLibrary.getByRole('button', { name: '撤回投稿' })).toHaveCount(0)
  await expect(publicLibrary.getByRole('button', { name: '修改并重提' })).toBeVisible()
})


// Measure the real visible control rather than a hidden compact/desktop copy.
// In every route the leading toolbar slot must remain stable as details load.
async function spaceSwitchGeometry(page: Page) {
  const current = new URL(page.url()).pathname.startsWith('/library') ? '/library' : '/literature'
  // Route URL can change before the async page has mounted. Measure only
  // the active destination's navigation, not the previous route's DOM.
  const nav = page.locator('.literature-space-nav:visible').filter({
    has: page.locator(`a[href="${current}"][aria-current="page"]`),
  })
  await expect(nav).toHaveCount(1)
  await expect(nav).toBeVisible()
  return nav.evaluate(el => {
    const rect = el.getBoundingClientRect()
    const toolbar = el.closest('header')!.getBoundingClientRect()
    return {
      x: rect.x, y: rect.y, width: rect.width,
      left: rect.left - toolbar.left, top: rect.top - toolbar.top,
      right: rect.right, toolbarRight: toolbar.right,
    }
  })
}

const paperId = 'd9ed8b47-8e0a-46fc-9f79-7ca914d01a92'
const paper = {
  id: paperId, bibcode: '2026A&A...123A...1S', provider: 'ADS',
  title: '合成个人文献验收', authors: ['Synthetic author'], year: 2026,
  publication: 'Astronomy and Astrophysics', citation_count: 8,
  abstract: 'Synthetic abstract.', note: '', tags: [], revision: 1,
  doi: ['10.0000/synthetic-literal-long-identifier'], doi_urls: ['https://example.org/synthetic'],
  arxiv_id: '2612.12345', created_at: '2026-12-26T00:00:00Z',
  updated_at: '2026-12-26T00:00:00Z',
}

async function personalFixture(page: Page) {
  await fixture(page, true)
  await page.route(/\/api\/v1\/literature\/items(?:\?.*)?$/, route => route.fulfill({
    json: { items: [paper], total: 1, page: 1, page_size: 20, has_more: false, available_years: [2026], available_tags: [] },
  }))
  await page.route('**/api/v1/literature/items/' + paperId, route => route.fulfill({ json: paper }))
  await page.route('**/api/v1/literature/items/' + paperId + '/files', route => route.fulfill({
    json: { files: [], links: [], classification: null },
  }))
  await page.route('**/api/v1/literature/items/' + paperId + '/knowledge-links', route => route.fulfill({
    json: { item_id: paperId, links: [] },
  }))
  await page.route('**/api/v1/literature/items/' + paperId + '/relations?**', route => route.fulfill({
    json: { papers: [], has_more: false, kind: 'citations', rows: 10, sort: 'citation_count_desc',
      source_bibcode: paper.bibcode, source_item_id: paperId, ads_search_url: 'https://example.org/', total: 0 },
  }))
}

for (const theme of ['emerald', 'obsidian'] as const) {
  test(`personal literature compact toolbar has stable hover in ${theme}`, async ({ page }) => {
    await page.addInitScript(selected => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: selected, reducedMotion: true })), theme)
    await personalFixture(page)
    await page.goto('/literature/' + paperId)
    const actions = page.locator('.lit-detail-bar-actions button')
    await expect(actions).toHaveCount(3)
    await expect(actions.first()).toBeVisible()
    const danger = actions.last()
    const dangerColor = await danger.evaluate(el => getComputedStyle(el).color)
    for (const action of await actions.all()) {
      await page.mouse.move(50, 50)
      await expect(action).toBeVisible()
      const geometry = (await action.boundingBox())!
      await action.hover()
      await expect(action).toHaveCSS('box-shadow', 'none')
      await expect(action).toHaveCSS('transform', 'none')
      const hovered = (await action.boundingBox())!
      expect(hovered.y).toBeCloseTo(geometry.y, 1)
      expect(hovered.height).toBeCloseTo(geometry.height, 1)
      expect(hovered.width).toBeCloseTo(geometry.width, 1)
    }
    await expect(danger).toHaveCSS('color', dangerColor)
    await page.keyboard.press('Tab')
    await actions.first().focus()
    await expect(actions.first()).toHaveCSS('outline-offset', '-3px')
  })
}

for (const theme of ['emerald', 'obsidian'] as const) {
  test(`space switch stays at the leading toolbar slot across all four desktop views (${theme})`, async ({ page }) => {
    await page.addInitScript(selected => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: selected, reducedMotion: true })), theme)
    await personalFixture(page)
    await page.goto('/literature')
    const initial = await spaceSwitchGeometry(page)
    expect(initial.left).toBeLessThan(28)
    await page.goto('/literature/' + paperId)
    await expect(page.locator('.lit-bib-copy')).toBeVisible()
    const detail = await spaceSwitchGeometry(page)
    expect(detail.x).toBeCloseTo(initial.x, 0)
    expect(detail.y).toBeCloseTo(initial.y, 0)
    expect(detail.width).toBeCloseTo(initial.width, 0)
    const metadataX = await page.locator('.lit-detail-bar-meta').evaluate(el => el.getBoundingClientRect().left)
    expect(metadataX).toBeGreaterThan(detail.right)
    // Preserve the resized pane's position through the shared sidebar-width preference.
    await page.locator('.lit-sidebar-resizer').press('ArrowRight')
    await expect.poll(async () => (await spaceSwitchGeometry(page)).x - detail.x).toBeCloseTo(20, 0)
    const resized = await spaceSwitchGeometry(page)
    await page.locator('.literature-space-nav:visible a[href="/library"]').click()
    await expect(page.locator('.shared-library .library-overview')).toBeVisible()
    const publicList = await spaceSwitchGeometry(page)
    expect(publicList.x).toBeCloseTo(resized.x, 0)
    expect(publicList.y).toBeCloseTo(resized.y, 0)
    expect(publicList.width).toBeCloseTo(resized.width, 0)
    await page.goto('/library/' + editionId)
    await expect(page.locator('.shared-library').getByRole('heading', { name: book.title })).toBeVisible()
    const publicDetail = await spaceSwitchGeometry(page)
    expect(publicDetail.x).toBeCloseTo(resized.x, 0)
    expect(publicDetail.y).toBeCloseTo(resized.y, 0)
    // Narrow the reading pane: secondary tools may scroll, the switch must not.
    await page.setViewportSize({ width: 1050, height: 900 })
    await page.goto('/literature/' + paperId)
    await expect(page.locator('.lit-detail-tools')).toBeVisible()
    const narrow = await spaceSwitchGeometry(page)
    expect(narrow.left).toBeCloseTo(initial.left, 0)
    expect(narrow.top).toBeCloseTo(initial.top, 0)
    expect(narrow.right).toBeLessThan(narrow.toolbarRight)
    const strip = await page.locator('.lit-detail-tools').evaluate(el => ({ client: el.clientWidth, scroll: el.scrollWidth }))
    expect(strip.scroll).toBeGreaterThan(strip.client)
  })
}

test('space switch stays visible in the same mobile header position on list and detail', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: 'emerald', reducedMotion: true })))
  await personalFixture(page)
  await page.goto('/literature')
  const list = await spaceSwitchGeometry(page)
  expect(list.left).toBeLessThan(20)
  await expect(page.getByRole('button', { name: '+ 导入' })).toBeVisible()
  await page.goto('/literature/' + paperId)
  await expect(page.getByRole('button', { name: '返回文献列表' })).toBeVisible()
  const detail = await spaceSwitchGeometry(page)
  expect(detail.x).toBeCloseTo(list.x, 0)
  expect(detail.y).toBeCloseTo(list.y, 0)
  await page.locator('.literature-space-nav:visible a[href="/library"]').click()
  await expect(page).toHaveURL(/\/library$/)
  await expect(page.locator('.shared-library .library-space-mobile')).toBeVisible()
  await expect.poll(async () => (await spaceSwitchGeometry(page)).x).toBeCloseTo(list.x, 0)
  await expect.poll(async () => (await spaceSwitchGeometry(page)).y).toBeCloseTo(list.y, 0)
  await page.goto('/library/' + editionId)
  await expect(page.locator('.shared-library').getByRole('heading', { name: book.title })).toBeVisible()
  const publicDetail = await spaceSwitchGeometry(page)
  expect(publicDetail.x).toBeCloseTo(list.x, 0)
  expect(publicDetail.y).toBeCloseTo(list.y, 0)
  await page.getByRole('button', { name: '返回列表', exact: true }).click()
  await expect(page).toHaveURL(/\/library$/)
  await expect(page.locator('.library-space-mobile')).toBeVisible()
})

test('library overview card, heading and entry fade in in order and respect reduced motion', async ({ page }) => {
  await personalFixture(page)
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: 'emerald', reducedMotion: false })))
  for (const path of ['/literature', '/library']) {
    await page.goto(path)
    const overview = page.locator('.library-overview')
    const heading = overview.locator('.overview-heading')
    const row = overview.locator('.overview-list > li').first()
    await expect(row).toBeVisible()
    for (const element of [overview, heading, row]) await expect(element).toHaveCSS('animation-name', 'sf-emerge')
    const delays = await Promise.all([overview, heading, row].map(element => element.evaluate(el => parseFloat(getComputedStyle(el).animationDelay))))
    expect(delays[0]).toBeLessThan(delays[1])
    expect(delays[1]).toBeLessThan(delays[2])
  }
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/literature')
  const overview = page.locator('.library-overview')
  await expect(overview.locator('.overview-list > li').first()).toBeVisible()
  for (const element of [overview, overview.locator('.overview-heading'), overview.locator('.overview-list > li').first()]) {
    await expect(element).toHaveCSS('animation-name', 'none')
  }
})

test('multi-attachment menus receive keyboard focus, stay in viewport, and act on the selected file', async ({ page }) => {
  await personalFixture(page)
  await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: 'emerald', reducedMotion: true })))
  const firstId = 'd9ed8b47-8e0a-46fc-9f79-7ca914d01a93'
  const secondId = 'd9ed8b47-8e0a-46fc-9f79-7ca914d01a94'
  let files = [firstId, secondId].map((id, i) => ({
    id, format: 'pdf', size: (i + 1) * 1024, sha256: 'a'.repeat(64),
    book: { ...book, title: `${i ? 'Second' : 'First'}-${'LongFilename-'.repeat(12)}.pdf` },
  }))
  const deletes: string[] = []
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/v1/literature/items/' + paperId + '/files', route => route.fulfill({
    json: { files, links: [], classification: { kind: 'article', subjects: ['astronomy'] } },
  }))
  await page.route('**/api/v1/literature/files/*', route => {
    expect(route.request().method()).toBe('DELETE')
    const id = new URL(route.request().url()).pathname.split('/').at(-1)!
    deletes.push(id)
    files = files.filter(file => file.id !== id)
    return route.fulfill({ json: {} })
  })
  await page.goto('/literature/' + paperId)
  const attachments = page.locator('.private-files .attachment')
  await expect(attachments).toHaveCount(2)
  for (const width of [1440, 1000, 800, 390]) {
    await page.setViewportSize({ width, height: 900 })
    const attachment = attachments.nth(1)
    const trigger = attachment.locator('.file-more')
    await trigger.scrollIntoViewIfNeeded()
    await expect.poll(() => attachment.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
    await trigger.click()
    const menu = page.locator('.library-file-menu:popover-open')
    await expect(menu).toBeVisible()
    await expect(menu.getByRole('menuitem').first()).toBeFocused()
    await expect.poll(() => menu.evaluate(el => {
      const rect = el.getBoundingClientRect()
      return rect.left >= 7 && rect.right <= innerWidth - 7 && rect.top >= 7 && rect.bottom <= innerHeight - 7
    })).toBe(true)
    await page.keyboard.press('End')
    await expect(menu.getByRole('menuitem', { name: '删除附件', exact: true })).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(menu).toBeHidden()
  }
  await attachments.nth(1).locator('.file-more').click()
  await page.locator('.library-file-menu:popover-open').getByRole('menuitem', { name: '删除附件', exact: true }).click()
  await page.getByRole('dialog', { name: '删除附件', exact: true }).getByRole('button', { name: '确认删除' }).click()
  await expect(attachments).toHaveCount(1)
  expect(deletes).toEqual([secondId])
  expect(files.map(file => file.id)).toEqual([firstId])
  expect(errors).toEqual([])
})


test('compact library index, sortable metadata and multi-selection preserve navigation', async ({ page }) => {
  await personalFixture(page)
  await page.setViewportSize({ width: 1500, height: 900 })
  const second = { ...paper, id: 'd9ed8b47-8e0a-46fc-9f79-7ca914d01a98', title: paper.title + ' 2', year: 2020 }
  await page.route(/\/api\/v1\/literature\/items(?:\?.*)?$/, route => route.fulfill({
    json: { items: [paper, second], total: 2, page: 1, page_size: 20, has_more: false, available_years: [2026, 2020], available_tags: [] },
  }))
  await page.goto('/literature')
  const overview = page.locator('.library-overview')
  const rows = overview.locator('.reading-entry')
  await expect(rows).toHaveCount(2)
  const heights = await page.locator('.lit-index-row').evaluateAll(elements => elements.map(el => el.getBoundingClientRect().height))
  expect(heights).toHaveLength(2)
  expect(heights.every(value => value >= 40 && value <= 64)).toBeTruthy()
  const ratio = await overview.evaluate(el => el.getBoundingClientRect().width / el.closest('main')!.getBoundingClientRect().width)
  expect(ratio).toBeGreaterThan(.9)
  await overview.getByRole('button', { name: '按标题排序' }).click()
  await expect(rows.first().locator('strong')).toHaveText(paper.title)
  await overview.getByRole('button', { name: '按标题排序' }).click()
  await expect(rows.first().locator('strong')).toHaveText(second.title)
  await page.getByRole('button', { name: '多选', exact: true }).click()
  await overview.getByRole('checkbox', { name: '选择 ' + paper.title, exact: true }).check()
  await expect(overview.getByRole('checkbox', { name: '选择 ' + paper.title, exact: true })).toBeChecked()
  await expect(page).toHaveURL(/\/literature$/)
  await rows.first().click()
  await expect(overview.getByRole('checkbox', { name: '选择 ' + second.title })).toBeChecked()
  await page.getByRole('button', { name: '完成多选', exact: true }).click()
  await rows.last().click()
  await expect(page).toHaveURL(new RegExp('/literature/' + paperId + '$'))
  await expect(page.locator('.lit-bib-copy')).toBeVisible()
  await page.goto('/library')
  await expect(page.locator('.shared-library .library-overview')).toBeVisible()
  const publicHeight = await page.locator('.lit-index-row').first().evaluate(el => el.getBoundingClientRect().height)
  expect(publicHeight).toBeGreaterThanOrEqual(40)
  expect(publicHeight).toBeLessThanOrEqual(64)
})


test('public detail has a centered reading sheet, aligned filters and compact management menu', async ({ page }) => {
  await fixture(page, true)
  await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: 'emerald', reducedMotion: true })))
  await page.setViewportSize({ width: 2048, height: 1174 })
  await page.goto('/library/' + editionId)
  const rail = page.locator('.library-rail')
  const main = page.locator('.library-record-main')
  const tools = page.locator('.library-record-tools')
  await expect(main.getByRole('heading', { name: book.title })).toBeVisible()
  await expect(rail.locator('.library-overview-button')).toBeHidden()
  await expect(page.getByRole('button', { name: '返回列表', exact: true })).toHaveCount(1)
  const filters = await rail.locator('.lit-library-filter-group .ui-select-trigger').evaluateAll(elements => elements.map(el => { const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width } }))
  expect(filters).toHaveLength(3)
  expect(filters[0].y).toBeCloseTo(filters[2].y, 0)
  expect(filters[0].width).toBeCloseTo(filters[2].width, 0)
  const sheet = await main.boundingBox(), pane = await page.locator('.library-detail-body').boundingBox()
  expect(sheet && pane && sheet.width >= 1000 && sheet.width <= 1040).toBeTruthy()
  expect(sheet && pane && Math.abs(sheet.x + sheet.width / 2 - pane.x - pane.width / 2) < 16).toBeTruthy()
  await expect(main.locator('.library-record-collection')).toBeVisible()
  await expect(page.locator('aside.library-record-tools')).toHaveCount(0)
  await expect(main.getByRole('button', { name: '在线阅读' })).toHaveClass(/button-primary/)
  await expect(main.getByRole('button', { name: '下载 TXT' })).toHaveClass(/button-secondary/)
  await expect(tools.getByRole('button', { name: '加入个人文献库' })).toHaveClass(/button-secondary/)
  const management = main.getByRole('button', { name: '馆藏管理' })
  await expect(management).toBeVisible()
  await expect(page.getByRole('menuitem', { name: '编辑书目' })).toBeHidden()
  await management.click()
  const menu = page.getByRole('menu', { name: '馆藏管理' })
  await expect(menu).toBeVisible()
  await expect(menu.getByRole('menuitem', { name: '合并版本' })).toBeVisible()
  await expect(menu.getByRole('menuitem', { name: '下架' })).toBeVisible()
  await menu.getByRole('menuitem', { name: '编辑书目' }).click()
  await expect(page.getByRole('dialog', { name: '编辑书目' })).toBeVisible()
  await expect(menu).toBeHidden()
  await page.getByRole('dialog', { name: '编辑书目' }).getByRole('button', { name: '取消', exact: true }).click()
  await expect(page.getByRole('dialog', { name: '编辑书目' })).toBeHidden()
  await page.setViewportSize({ width: 390, height: 844 })
  const mobileMain = await main.boundingBox(), mobileTools = await tools.boundingBox()
  expect(mobileMain && mobileTools && mobileTools.x >= mobileMain.x && mobileTools.x + mobileTools.width <= mobileMain.x + mobileMain.width).toBeTruthy()
  expect(await page.locator('.library-detail-body').evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy()
  await management.click()
  await expect(menu.getByRole('menuitem', { name: '编辑书目' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(menu).toBeHidden()
  await page.getByRole('button', { name: '返回列表', exact: true }).click()
  await expect(page).toHaveURL(/\/library$/)
  await expect(rail.locator('.library-overview-button')).toBeVisible()
})


test('public detail shows only supplied bibliography and no management for a non-admin', async ({ page }) => {
  await fixture(page, false)
  await page.route('**/api/v1/library/editions/' + editionId, route => route.fulfill({
    json: { ...edition, book: { ...book, identifier: '10.1234/example', edition: '' } },
  }))
  await page.goto('/library/' + editionId)
  const main = page.locator('.library-record-main')
  await expect(main).toHaveCSS('background-color', 'rgb(9, 38, 56)')
  await expect(main.locator('dt')).toHaveText('DOI')
  await expect(main.locator('dd')).toHaveText('10.1234/example')
  await expect(main.getByRole('heading', { name: '摘要', exact: true })).toHaveCount(0)
  await expect(main.getByRole('button', { name: '馆藏管理' })).toHaveCount(0)
  await expect(main.getByRole('button', { name: '加入个人文献库' })).toBeVisible()
})

test('public multi-format record defaults to PDF without removing other reading choices', async ({ page }) => {
  await fixture(page, false)
  await page.route('**/api/v1/library/editions/' + editionId, route => route.fulfill({
    json: { ...edition, files: [file, { ...file, id: editionId, format: 'pdf' }] },
  }))
  await page.goto('/library/' + editionId)
  const main = page.locator('.library-record-main')
  await expect(main.getByRole('button', { name: '阅读 PDF' })).toHaveClass(/button-primary/)
  await expect(main.getByRole('button', { name: '下载 PDF' })).toBeVisible()
  await main.getByRole('button', { name: '格式', exact: true }).click()
  await page.getByRole('option', { name: /TXT/ }).click()
  await expect(main.getByRole('button', { name: '在线阅读' })).toHaveClass(/button-primary/)
  await expect(main.getByRole('button', { name: '下载 TXT' })).toBeVisible()
})

test('excerpt action follows selected passage and disappears on deselection', async ({ page }) => {
  await personalFixture(page)
  await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: 'emerald', reducedMotion: true })))
  await page.goto('/literature/' + paperId)
  const abstract = page.locator('.lit-abstract-text')
  await expect(abstract).toBeVisible()
  const selected = await abstract.evaluate(el => {
    const node = document.createTreeWalker(el, NodeFilter.SHOW_TEXT).nextNode()!
    const range = document.createRange(); range.setStart(node, 0); range.setEnd(node, 9)
    const selection = window.getSelection()!; selection.removeAllRanges(); selection.addRange(range)
    const r = range.getBoundingClientRect(); return { x: r.x + r.width / 2, top: r.top, bottom: r.bottom }
  })
  const action = page.getByRole('button', { name: '摘录到笔记' })
  await expect(action).toBeVisible()
  const rect = await action.boundingBox()
  expect(rect && Math.abs(rect.x + rect.width / 2 - selected.x) < 25).toBeTruthy()
  expect(rect && Math.min(Math.abs(rect.y - selected.bottom), Math.abs(rect.y + rect.height - selected.top)) < 20).toBeTruthy()
  await page.evaluate(() => window.getSelection()?.removeAllRanges())
  await expect(action).toBeHidden()
  await abstract.evaluate(el => { const range = document.createRange(); range.selectNodeContents(el); window.getSelection()?.addRange(range) })
  await expect(action).toBeVisible()
  await action.click()
  await expect(page.getByPlaceholder('写下想法…')).toHaveValue(/Synthetic abstract/)
  await expect(action).toBeHidden()
})


test('public literature detail enters in order and reduced motion disables it', async ({ page }) => {
  await fixture(page, true)
  await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: 'emerald', reducedMotion: false })))
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await page.goto('/library')
  await page.locator('.library-overview .reading-entry').click()
  const primary = page.locator('.library-record-main'), tools = page.locator('.library-record-tools')
  const fileSection = page.locator('.library-record-files')
  for (const element of [primary, tools, fileSection]) await expect(element).toHaveCSS('animation-name', 'sf-emerge')
  const mainDelay = await primary.evaluate(el => parseFloat(getComputedStyle(el).animationDelay))
  const toolsDelay = await tools.evaluate(el => parseFloat(getComputedStyle(el).animationDelay))
  expect(mainDelay).toBeLessThan(toolsDelay)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/library/' + editionId)
  for (const element of [primary, tools, fileSection]) await expect(element).toHaveCSS('animation-name', 'none')
})

// A real, selectable, two-page PDF. Model and account responses stay synthetic.
function readingPdf() {
  const stream = [
    'BT /F1 16 Tf 32 446 Td (Synthetic cluster study) Tj',
    '/F1 9 Tf 0 -20 Td (Astrometry    /    Research notes                                    01) Tj',
    '/F1 11 Tf 0 -38 Td (The mean parallax is 0.325 mas.) Tj',
    '0 -28 Td (We use a synthetic sample of stars to illustrate how) Tj',
    '0 -16 Td (proper motions can be used to identify members of) Tj',
    '0 -16 Td (an open cluster in the Galactic disk.) Tj',
    '/F1 13 Tf 0 -38 Td (1. Data and methods) Tj',
    '/F1 11 Tf 0 -26 Td (Each star is described by its position, parallax and) Tj',
    '0 -16 Td (two components of proper motion. We keep the) Tj',
    '0 -16 Td (uncertainties of all measurements.) Tj',
    '0 -28 Td (The sample is simulated and does not represent an) Tj',
    '0 -16 Td (observed cluster.) Tj ET',
  ].join(' ')
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',
    ...Array(2).fill('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 360 500] /Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>'),
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    '<< /Length ' + stream.length + ' >>\nstream\n' + stream + '\nendstream',
  ]
  let data = '%PDF-1.4\n'
  const offsets = objects.map((object, i) => {
    const start = data.length
    data += (i + 1) + ' 0 obj\n' + object + '\nendobj\n'
    return String(start).padStart(10, '0') + ' 00000 n \n'
  })
  return Buffer.from(data + 'xref\n0 7\n0000000000 65535 f \n' + offsets.join('') + 'trailer\n<< /Root 1 0 R /Size 7 >>\nstartxref\n' + data.length + '\n%%EOF\n')
}

for (const scope of ['public', 'private']) {
  test('PDF translation and bilingual notes in ' + scope, async ({ page }, info) => {
    await personalFixture(page)
    if (scope === 'public') await page.addInitScript(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: 'emerald', reducedMotion: true })))
    let glossary = { revision: 0, target: 'zh', model: '', auto: false, bilingual: true, terms: [{ source: 'parallax', translation: '视差', target: 'zh' }] }
    await page.route('**/api/v1/library/translation-profile', route => {
      if (route.request().method() === 'PUT') {
        const patch = route.request().postDataJSON()
        expect(patch.revision).toBe(glossary.revision)
        expect(patch.remove).toBeUndefined()
        glossary = { ...glossary, revision: glossary.revision + 1, terms: [...glossary.terms, ...patch.add] }
      }
      return route.fulfill({ json: glossary })
    })
    const pdf = { ...file, format: 'pdf', book }
    await page.route(/\/api\/v1\/library\/editions(?:\?.*)?$/, route => route.fulfill({ json: { items: [{ ...edition, files: [pdf] }], total: 1, has_more: false } }))
    await page.route('**/api/v1/library/editions/' + editionId, route => route.fulfill({ json: { ...edition, files: [pdf] } }))
    await page.route('**/api/v1/literature/items/' + paperId + '/files', route => route.fulfill({ json: { files: [pdf], links: [], classification: null } }))
    await page.route('**/api/v1/library/files/' + key + '/preview?**', route => route.fulfill({ contentType: 'application/pdf', body: readingPdf() }))
    await page.route('**/api/v1/literature/library-links', route => route.fulfill({ json: { item_id: paperId } }))
    let saved = ''
    await page.route('**/api/v1/literature/items/' + paperId, route => {
      if (route.request().method() === 'PATCH') saved = route.request().postDataJSON().note
      return route.fulfill({ json: { ...paper, note: saved } })
    })
    const blocks = [
      { source: 'Synthetic cluster study', translation: '合成星团研究' },
      { source: 'The mean parallax is 0.325 mas.', translation: '平均视差为 0.325 mas。' },
      { source: 'We use a synthetic sample of stars to illustrate how proper motions can be used to identify members of an open cluster in the Galactic disk.', translation: '我们以合成的恒星样本为例，展示如何利用自行识别银河系盘中疏散星团的成员星。' },
      { source: '1. Data and methods', translation: '1. 数据与方法' },
      { source: 'Each star is described by its position, parallax and two components of proper motion. We keep the uncertainties of all measurements.', translation: '我们用位置、视差和两个自行分量描述每颗恒星，并保留所有测量值的不确定度。' },
      { source: 'The sample is simulated and does not represent an observed cluster.', translation: '该样本由模拟生成，不代表实际观测到的星团。' },
    ]
    let full = false, translated = false
    let state = 'running'
    await page.route('**/api/v1/library/translations/' + scope + '/' + key, route => {
      const payload = route.request().postDataJSON()
      if (payload.action === 'start') {
        translated = true
        full = payload.first === 1 && payload.last === 2
      }
      if (payload.action === 'pause') state = 'paused'
      if (payload.action === 'resume') state = 'complete'
      const job = full ? { state, first: 1, last: 2, remaining: state === 'complete' ? [] : [2], skipped: [], failed: [], message: '' } : null
      const selection = payload.action === 'selection'
      const records = selection ? [blocks[0]] : translated ? blocks : []
      return route.fulfill({ json: { blocks: records, job, model: 'Synthetic', empty: false, cached: false, page: payload.page } })
    })
    await page.goto(scope === 'public' ? '/library/' + editionId : '/literature/' + paperId)
    await page.getByRole('button', { name: /^阅读 PDF/ }).first().click()
    const line = page.locator('[data-page="1"] .pdf-text span').first()
    await expect(line).toHaveText(blocks[0].source)
    await line.evaluate(el => {
      const range = document.createRange()
      range.selectNodeContents(el)
      window.getSelection()!.removeAllRanges()
      window.getSelection()!.addRange(range)
    })
    const tools = page.locator('.pdf-selection')
    await tools.getByRole('button', { name: '翻译', exact: true }).click()
    await expect(tools).toContainText(blocks[0].translation)
    await page.screenshot({ path: info.outputPath('selection.png'), animations: 'disabled' })
    await tools.getByRole('button', { name: '关闭译文' }).click()
    const reader = page.locator('.library-pdf')
    await reader.getByRole('button', { name: '翻译', exact: true }).click()
    await expect(reader.getByRole('button', { name: '翻译此页' })).toBeVisible()
    await reader.getByRole('button', { name: '个人术语库' }).click()
    const glossaryDialog = page.getByRole('dialog', { name: '个人术语库' })
    await expect(glossaryDialog.getByText('视差', { exact: true })).toBeVisible()
    for (const name of ['编辑', '删除', '导入 CSV', '导出 CSV']) {
      await expect(glossaryDialog.getByRole('button', { name, exact: true })).toHaveCount(0)
    }
    await glossaryDialog.getByRole('button', { name: '新增术语' }).click()
    const addDialog = page.getByRole('dialog', { name: '新增术语' })
    await addDialog.getByLabel('原文', { exact: true }).fill('stellar orbit')
    await addDialog.getByLabel('译文', { exact: true }).fill('恒星轨道')
    await addDialog.getByRole('button', { name: '保存' }).click()
    await expect(glossaryDialog.getByText('恒星轨道', { exact: true })).toBeVisible()
    await glossaryDialog.getByLabel('搜索术语').fill('stellar')
    await expect(glossaryDialog.getByText('视差', { exact: true })).toHaveCount(0)
    await expect(glossaryDialog.getByText('恒星轨道', { exact: true })).toBeVisible()
    await page.screenshot({ path: info.outputPath('reading-glossary.png'), animations: 'disabled' })
    await glossaryDialog.getByRole('button', { name: '关闭', exact: true }).click()
    await expect(reader.getByRole('button', { name: '翻译此页' })).toBeVisible()
    await expect(reader.locator('.model')).toHaveText('Synthetic')
    await expect(reader.locator('.paper-ipdf-zoom-val')).not.toHaveText('260%')
    const fitWidth = reader.getByRole('button', { name: '适宽' })
    const zoomIn = reader.getByRole('button', { name: '放大' })
    await expect(fitWidth).toHaveAttribute('aria-pressed', 'true')
    expect((await fitWidth.boundingBox())?.height).toBe((await zoomIn.boundingBox())?.height)
    expect((await fitWidth.boundingBox())?.width).toBe((await zoomIn.boundingBox())?.width)
    await fitWidth.hover()
    await expect(fitWidth).toHaveCSS('box-shadow', 'none')
    await zoomIn.click()
    await expect(fitWidth).toHaveAttribute('aria-pressed', 'false')
    await fitWidth.click()
    await expect(fitWidth).toHaveAttribute('aria-pressed', 'true')
    await page.screenshot({ path: info.outputPath('entry.png') })
    await reader.getByRole('button', { name: '翻译此页' }).click()
    const paragraphs = reader.locator('.translation-text')
    await expect(paragraphs.nth(1)).toHaveText(blocks[1].translation)
    await paragraphs.first().click()
    await expect(line).toHaveClass(/linked-passage/)
    await expect(reader.locator('.pdf-block.focused')).toContainText(blocks[0].translation)
    const sync = reader.getByRole('button', { name: '同步滚动', exact: true })
    await expect(sync).toHaveAttribute('aria-pressed', 'true')
    await expect(sync).toHaveText('同步滚动')
    const onBackground = await sync.evaluate(el => getComputedStyle(el).backgroundColor)
    await sync.click()
    await expect(sync).toHaveAttribute('aria-pressed', 'false')
    await expect(sync).toHaveText('同步滚动')
    expect(await sync.evaluate(el => getComputedStyle(el).backgroundColor)).not.toBe(onBackground)
    await reader.getByRole('button', { name: '译文下一页' }).click()
    await expect(reader.locator('.translation-tools')).toContainText('2 / 2')
    await expect(reader.getByLabel('当前页码')).toHaveValue('1')
    await sync.click()
    await expect(sync).toHaveAttribute('aria-pressed', 'true')
    await expect(sync).toHaveText('同步滚动')
    await expect(reader.locator('.translation-tools')).toContainText('1 / 2')
    await expect(paragraphs.nth(1)).toHaveText(blocks[1].translation)
    await reader.getByRole('button', { name: '全文翻译' }).click()
    await page.getByRole('button', { name: '开始翻译' }).click()
    await expect.poll(() => full).toBe(true)
    await reader.getByRole('button', { name: '暂停', exact: true }).click()
    await reader.getByRole('button', { name: '继续', exact: true }).click()
    await expect(reader.locator('.progress')).toContainText('2 / 2')
    await reader.getByRole('button', { name: '翻译选项' }).click()
    await page.getByRole('menuitemcheckbox', { name: '逐段对照' }).click()
    await expect(reader.locator('.original-text').first()).toHaveText(blocks[0].source)
    await paragraphs.nth(2).click()
    await expect(reader.locator('.pdf-block.focused')).toContainText(blocks[2].translation)
    await page.mouse.move(45, 35)
    await expect(line).not.toHaveClass(/linked-passage/)
    await expect(reader.locator('.linked-passage').first()).toContainText('We use')
    await page.screenshot({ path: info.outputPath('parallel.png'), animations: 'disabled' })
    await reader.getByRole('button', { name: '沉浸翻译' }).click()
    const overlay = reader.locator('[data-page="1"] .immersive-sheet [data-block="0"]').first()
    await expect(overlay).toContainText(blocks[0].translation)
    await overlay.click()
    await expect(overlay).toHaveAttribute('aria-pressed', 'true')
    await overlay.click()
    await expect(overlay).toHaveAttribute('aria-pressed', 'false')
    await reader.getByRole('button', { name: '导出 PDF' }).click()
    const dialog = page.getByRole('dialog', { name: '导出 PDF' })
    await expect(dialog.getByRole('button', { name: '左右双语' })).toHaveAttribute('aria-pressed', 'true')
    await dialog.getByRole('button', { name: '上下双语' }).click()
    await dialog.getByLabel('结束页').fill('1')
    const download = page.waitForEvent('download', { timeout: 7000 })
    await dialog.getByRole('button', { name: '下载 PDF' }).click()
    expect((await download).suggestedFilename()).toMatch(/vertical-1-1\.pdf$/)
    await reader.getByRole('button', { name: '双语对照' }).click()
    await reader.locator('.block-tools').first().getByRole('button', { name: /摘录/ }).click()
    const quote = '> [PDF p. 1] Synthetic cluster study\n合成星团研究'
    if (scope === 'private') {
      await expect(page.getByPlaceholder('写下想法…')).toHaveValue(new RegExp('Synthetic cluster study\\n合成星团研究'))
      await expect(reader.locator('.translation')).toBeHidden()
    } else {
      await expect.poll(() => saved).toContain(quote)
      await page.setViewportSize({ width: 390, height: 844 })
      await expect(reader.locator('.paper-ipdf-root')).toBeHidden()
      await reader.getByRole('button', { name: '译文下一页' }).click()
      await expect(reader.locator('.translation-tools')).toContainText('2 / 2')
      await expect(paragraphs.nth(1)).toHaveText(blocks[1].translation)
      await expect(page.getByText('已摘录到个人笔记', { exact: true })).toBeHidden({ timeout: 12000 })
      await page.screenshot({ path: info.outputPath('mobile.png') })
      await reader.getByRole('button', { name: '返回详情' }).click()
      await page.getByRole('button', { name: /^阅读 PDF/ }).first().click()
      await expect(reader.locator('.translation-tools')).toContainText('2 / 2')
      await expect(paragraphs.nth(1)).toHaveText(blocks[1].translation)
    }
  })
}
