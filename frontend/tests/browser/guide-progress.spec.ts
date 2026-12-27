import { expect, test, type Page } from '@playwright/test'

async function setupGuide(page: Page, locale = 'zh-CN', theme = 'emerald', reducedMotion = true) {
  const values: Record<string, string> = {}
  const writes: Record<string, string>[] = []
  const pageErrors: string[] = []
  const resourceWrites: string[] = []
  page.on('pageerror', error => pageErrors.push(error.message))
  // Synthetic account and preferences: never alter a real user's tour progress.
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    let data: unknown = {}
    if (/\/(papers|projects)(\/|$)/.test(path) && !['GET', 'HEAD'].includes(route.request().method())) resourceWrites.push(path)
    if (path.endsWith('/auth/session')) data = {
      user: { id: 'synthetic-guide', email: 'qa@example.org', username: 'QA', admin: false, approval_status: 'approved' },
      idle_seconds: 100000, absolute_seconds: 100000, csrf_token: 'synthetic',
    }
    else if (path.endsWith('/auth/csrf')) data = { csrf_token: 'synthetic' }
    else if (path.endsWith('/workspace-preferences/alerts')) data = { mail: { topics: [], minutes: 1440 }, ready: false }
    else if (path.endsWith('/workspace-preferences')) {
      if (route.request().method() === 'PATCH') {
        const update = route.request().postDataJSON().values as Record<string, string>
        writes.push(update)
        Object.assign(values, update)
      }
      data = { values }
    } else if (path.endsWith('/library/status')) data = { private: true, public: true }
    else if (path.endsWith('/models')) data = { models: [{ id: 'synthetic', label: 'Synthetic' }], default_model: 'synthetic', configured: true }
    else if (path.endsWith('/literature/items')) data = { items: [{ id: 'qa-paper', bibcode: '2026QA....1', title: 'Synthetic literature', authors: ['QA'], year: 2026, publication: 'QA', doi: [], tags: [], note: '', revision: 1 }], total: 1, page: 1, page_size: 20, has_more: false, available_years: [2026], available_tags: [] }
    else if (path.endsWith('/library/editions')) data = { items: [{ id: 'qa-edition', work_id: 'qa-edition', revision: 1, book: { title: 'Synthetic public paper', authors: 'QA', identifier: 'QA', edition: '1', kind: 'article', subjects: ['astronomy'] }, files: [], item_id: null }], has_more: false, total: 1 }
    else if (path.endsWith('/images/search')) data = { items: [{ id: 'qa-image', filename: 'qa.fits', target_name: 'QA', obs_collection: 'Synthetic', data_rights: 'public', em_band: 'optical', has_thumb: false, can_download: true, file_size: 100, corners: [], s_ra: 56.7, s_dec: 23.1, s_fov: 0.1, obs_date: '2026-12-01T00:00:00Z' }], total: 1, page: 1, page_size: 24, pages: 1, truncated: false }
    else if (path.endsWith('/images/facets')) data = { total: 1, facets: {} }
    else if (path.endsWith('/catalogs') || path.endsWith('/catalogs/index')) data = { items: [], groups: [], has_more: false, total_items: 0, counts_by_type: { catalog: 0 } }
    else if (path.endsWith('/catalogs/facets')) data = { tags: [], facilities: [] }
    else if (path.endsWith('/papers')) data = { papers: [], pending_invitations: [], templates: [], compiler_ready: false }
    else if (/conversations|projects|catalogs|models|schedules|auth\/sessions/.test(path)) data = []
    await route.fulfill({ json: data })
  })
  await page.addInitScript(({ locale, theme, reducedMotion }) => {
    localStorage.setItem('astroagent.identity.owner', 'synthetic-guide')
    localStorage.setItem('astroagent.locale.v1', locale)
    localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme, reducedMotion }))
  }, { locale, theme, reducedMotion })
  return { values, writes, pageErrors, resourceWrites }
}

test('skipping and completing a tour persist across reloads and allow manual replay', async ({ page }, testInfo) => {
  const { values, writes, pageErrors } = await setupGuide(page)
  await page.goto('/workbench')
  const tour = page.locator('.guide-tour')
  await expect(tour).toBeVisible({ timeout: 15000 })
  await tour.getByRole('button', { name: '跳过', exact: true }).click()
  await expect.poll(() => values.guideAgent).toBe('skipped')
  await page.reload()
  await expect(page.locator('.conversation-layout')).toBeVisible()
  // Wait for the auto-open timer, not just the initial render.
  await page.waitForTimeout(1600)
  await expect(tour).toHaveCount(0)
  await page.goto('/settings?section=guides')
  const card = page.locator('.guide-card').filter({ has: page.getByRole('heading', { name: '智能体使用', exact: true }) })
  await card.getByRole('button', { name: '开始导览' }).click()
  await expect(tour).toBeVisible({ timeout: 15000 })
  await page.setViewportSize({ width: 390, height: 600 })
  await tour.getByRole('button', { name: '下一步' }).click()
  await tour.getByRole('button', { name: '下一步' }).click()
  await tour.getByRole('button', { name: '下一步' }).click()
  await expect.poll(() => tour.locator('.guide-tour-card').evaluate(element => {
    const rect = element.getBoundingClientRect()
    return rect.left >= 0 && rect.right <= innerWidth + 1 && rect.top >= 0 && rect.bottom <= innerHeight + 1
  })).toBe(true)
  await tour.getByRole('button', { name: '完成', exact: true }).click()
  await expect.poll(() => values.guideAgent).toBe('completed')
  await page.reload()
  await expect(page.locator('.conversation-layout')).toBeVisible()
  await page.waitForTimeout(1600)
  await expect(tour).toHaveCount(0)
  await page.setViewportSize({ width: 1440, height: 900 })
  await expect(page.locator('.starters')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('workbench-v287.png') })
  expect(writes).toEqual([{ guideAgent: 'skipped' }, { guideAgent: 'completed' }])
  expect(pageErrors).toEqual([])
})


test('guide hub groups nine modules; search covers actual functionality and no step-list buttons remain', async ({ page }, testInfo) => {
  await setupGuide(page)
  await page.goto('/settings?section=guides')
  await expect(page.locator('.guide-card')).toHaveCount(9)
  await expect(page.locator('.guide-group')).toHaveCount(3)
  await expect.poll(() => page.locator('.guide-grid').first().evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(3)
  await expect(page.getByRole('button', { name: '查看步骤' })).toHaveCount(0)
  await page.screenshot({ path: testInfo.outputPath('guide-directory-light.png') })
  const search = page.getByRole('searchbox', { name: '搜索指引' })
  await search.fill('DR4')
  await expect(page.locator('.guide-card')).toHaveCount(1)
  await expect(page.locator('.guide-card')).toContainText('天文数据库')
  await search.fill('not-a-feature')
  await expect(page.getByText('没有匹配的指引')).toBeVisible()
  await search.fill('')
  await page.setViewportSize({ width: 390, height: 844 })
  await expect.poll(() => page.locator('.guide-grid').first().evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').length)).toBe(1)
  await page.screenshot({ path: testInfo.outputPath('guide-directory-mobile.png') })
})

test('empty projects and papers tours do not create resources, and canvas opens only during its manual tour', async ({ page }, testInfo) => {
  const { values, resourceWrites, pageErrors } = await setupGuide(page, 'zh-CN', 'obsidian')
  values.guideAgent = 'completed'
  const tour = page.locator('.guide-tour')
  const start = async (title: string) => {
    await page.goto('/settings?section=guides')
    await page.locator('.guide-card').filter({ has: page.getByRole('heading', { name: title, exact: true }) }).getByRole('button', { name: '开始导览' }).click()
    await expect(tour.getByRole('heading', { name: title })).toBeVisible()
  }
  await start('科研项目')
  await expect(page).toHaveURL(/workbench/)
  await tour.getByRole('button', { name: '下一步' }).click()
  await expect(tour).toContainText('尚未创建项目')
  await tour.getByRole('button', { name: '下一步' }).click()
  await tour.getByRole('button', { name: '完成' }).click()
  await expect.poll(() => values.guideProjects).toBe('completed')
  await start('论文协作')
  await tour.getByRole('button', { name: '下一步' }).click()
  await expect(tour).toContainText('不会自动创建样例论文')
  await tour.getByRole('button', { name: '下一步' }).click()
  await tour.getByRole('button', { name: '完成' }).click()
  await expect.poll(() => values.guidePapers).toBe('completed')
  await expect(page).toHaveURL(/\/papers$/)
  await start('科研画布')
  await expect(page.locator('.research-canvas-panel')).toHaveCount(0)
  await tour.getByRole('button', { name: '下一步' }).click()
  await expect(page.locator('.canvas-dock-wrap')).toBeVisible()
  await expect(tour.locator('.guide-tour-hole')).toHaveClass(/ready/)
  await expect.poll(() => page.evaluate(() => !!document.activeElement?.closest('.guide-tour-card'))).toBe(true)
  await page.screenshot({ path: testInfo.outputPath('guide-canvas-dark.png') })
  await page.keyboard.press('Escape')
  await expect(tour).toHaveCount(0)
  await expect.poll(() => values.guideCanvas).toBe('skipped')
  expect(resourceWrites).toEqual([])
  expect(pageErrors).toEqual([])
})

test('English dark guide hub keeps the same modules and responsive layout', async ({ page }, testInfo) => {
  await setupGuide(page, 'en', 'obsidian')
  await page.goto('/settings?section=guides')
  await expect(page.getByRole('heading', { name: 'Research Canvas', exact: true })).toBeVisible()
  await expect(page.locator('.guide-card')).toHaveCount(9)
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'obsidian')
  await page.screenshot({ path: testInfo.outputPath('guide-directory-dark-en.png') })
})

test('about page consistently identifies the affiliated research institute', async ({ page }) => {
  await setupGuide(page)
  await page.goto('/settings?section=about')
  await expect(page.locator('.settings-main p').filter({ hasText: /^研究院归属与品牌信息$/ })).toBeVisible()
  await expect(page.getByRole('heading', { name: '项目信息与研究院品牌' })).toBeVisible()
  await expect(page.locator('.settings-brand-inst')).toHaveText('大理大学天文与信息研究院')
  await expect(page.getByRole('link', { name: '研究院官网 ↗' })).toHaveAttribute('href', 'https://www.dali.edu.cn/twy/')
  await expect(page.getByText(/学院归属|学院品牌|学院官网|依托学院/)).toHaveCount(0)
})


const alignmentCases = [
  { title: '智能体使用', targets: ['#question', '.composer-bottom', '.composer', '.results-toggle'] },
  { title: '科研画布', targets: ['.results-toggle, .research-canvas-panel', '.canvas-dock-wrap', '.canvas-dock [role=tab]:last-child'] },
  { title: '科研项目', targets: ['.sidebar-projects-add, .sidebar-projects, .history-toggle', '', ''] },
  { title: '天文数据库', targets: ['.catalog-sky-search-bar, .catalog-directory, .catalog-overview-card', '.catalog-segmented, .catalog-pane-context', ''] },
  { title: '天文图像库', targets: ['.image-filter-form, .image-mobile-search, .image-mobile-filter-toggle', '.image-card', ''] },
  { title: '扩展数据库', targets: ['.extensions > div', '.extensions .ui-card'] },
  { title: '个人文献库', targets: ['.lit-header-import-btn', '.literature-workspace .lit-row, .library-overview .reading-entry', ''] },
  { title: '公共图书馆', targets: ['.library-rail .lit-filters', '.library-row, .library-overview .reading-entry', ''] },
  { title: '论文协作', targets: ['.ov-rail-add-btn, .ov-dash-main', '', ''] },
]

async function checkAlignment(page: Page, selector: string) {
  if (!selector) {
    await expect(page.locator('.guide-tour-hole')).not.toHaveClass(/ready/)
    return
  }
  await expect.poll(() => page.evaluate(selector => {
    const candidates = selector.split(',').flatMap(part => [...document.querySelectorAll<HTMLElement>(part.trim())])
    const el = candidates.find(el => el.getClientRects().length > 0 && getComputedStyle(el).visibility === 'visible' && !el.closest('[inert], [aria-hidden="true"]'))
    const hole = document.querySelector<HTMLElement>('.guide-tour-hole.ready')
    if (!el || !hole) return 9999
    const actual = hole.getBoundingClientRect(), rect = el.getBoundingClientRect()
    // Compare the four edges of the clamped visible target, including padding.
    let left = Math.max(0, rect.left), top = Math.max(0, rect.top), right = Math.min(innerWidth, rect.right), bottom = Math.min(innerHeight, rect.bottom)
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const st = getComputedStyle(p), b = p.getBoundingClientRect()
      if (/(hidden|clip|auto|scroll)/.test(st.overflowX)) { left = Math.max(left, b.left); right = Math.min(right, b.right) }
      if (/(hidden|clip|auto|scroll)/.test(st.overflowY)) { top = Math.max(top, b.top); bottom = Math.min(bottom, b.bottom) }
    }
    return Math.max(Math.abs(actual.left - Math.max(2, left - 6)), Math.abs(actual.top - Math.max(2, top - 6)), Math.abs(actual.right - Math.min(innerWidth - 2, right + 6)), Math.abs(actual.bottom - Math.min(innerHeight - 2, bottom + 6)))
  }, selector), { timeout: 8000 }).toBeLessThanOrEqual(2)
}

for (const [theme, width, height] of [['emerald', 1440, 900], ['obsidian', 390, 844]] as const) {
  for (const scenario of alignmentCases) {
    test(`spotlight follows ${scenario.title} with animations enabled (${width})`, async ({ page }, testInfo) => {
      const { values, pageErrors } = await setupGuide(page, 'zh-CN', theme, false)
      values.guideAgent = 'completed'
      await page.setViewportSize({ width, height })
      await page.goto('/settings?section=guides')
      await page.locator('.guide-card').filter({ has: page.getByRole('heading', { name: scenario.title, exact: true }) }).getByRole('button', { name: '开始导览' }).click()
      const tour = page.locator('.guide-tour')
      await expect(tour).toBeVisible()
      for (const [index, selector] of scenario.targets.entries()) {
        await expect(tour.locator('.guide-tour-count')).toHaveText(`${index + 1} / ${scenario.targets.length}`)
        // Wait past staggered entry; a one-shot rect would still be stale.
        await page.waitForTimeout(index === 0 ? 1300 : 200)
        if (width === 390 && selector && !await page.locator(selector).first().isVisible()) {
          // Mobile may hide a desktop detail/rail; it must remain textual.
          const ready = await tour.locator('.guide-tour-hole').evaluate(el => el.classList.contains('ready'))
          if (ready) await checkAlignment(page, selector)
          else await expect(tour.locator('.guide-tour-card')).toBeVisible()
        } else await checkAlignment(page, selector)
        if (scenario.title === '个人文献库' && index === 0 && width === 1440) {
          // Deterministically reproduce transform movement without scroll or resize.
          await page.locator('.lit-header-import-btn').evaluate(el => el.animate(
            [{ transform: 'translate(0,0)' }, { transform: 'translate(-18px,28px)' }], { duration: 450, fill: 'forwards' }))
          await page.waitForTimeout(550)
          await checkAlignment(page, selector)
          await page.locator('.lit-header-import-btn').evaluate(el => el.getAnimations().forEach(animation => animation.cancel()))
          await checkAlignment(page, selector)
          await page.screenshot({ path: testInfo.outputPath('literature-aligned.png') })
        }
        await tour.getByRole('button', { name: index + 1 === scenario.targets.length ? '完成' : '下一步', exact: true }).click()
      }
      await expect(tour).toHaveCount(0)
      expect(pageErrors).toEqual([])
    })
  }
}
