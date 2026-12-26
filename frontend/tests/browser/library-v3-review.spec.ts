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
    json: { user: { id: 'v3-library-fixture', email: 'fixture@example.org', admin, totp_enabled: true, mfa_verified: true }, csrf_token: 'fixture', idle_seconds: 3600, absolute_seconds: 7200 },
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

test('personal and public library overviews, paper palette, navigation and reader', async ({ page }) => {
  await fixture(page, true)
  await page.goto('/literature')
  const personal = page.locator('.literature-workspace')
  await expect(personal.locator('.library-overview')).toBeVisible()
  await expect(personal.locator('.library-overview')).toContainText('个人文献总览')
  await expect(personal.getByRole('heading', { name: '添加第一篇文献' })).toBeVisible()
  await personal.locator('.lit-detail-bar a[href="/library"]').click()
  await expect(page).toHaveURL(/\/library$/)
  const publicLibrary = page.locator('.shared-library')
  const summary = publicLibrary.locator('.library-overview')
  await expect(summary).toBeVisible()
  await expect(summary).toContainText('馆藏总览')
  await expect(summary.getByRole('button', { name: /合成馆藏验收/ })).toBeVisible()
  await expect(summary).toHaveCSS('background-color', 'rgb(247, 246, 242)')
  await expect(summary).toHaveCSS('color', 'rgb(16, 45, 67)')
  const sizes = await publicLibrary.evaluate(el => {
    const rail = el.querySelector('.library-rail')!.getBoundingClientRect()
    const detail = el.querySelector('.library-detail')!.getBoundingClientRect()
    return { rail: rail.width, detail: detail.width }
  })
  expect(sizes.detail).toBeGreaterThan(sizes.rail * 2)
  await summary.getByRole('button', { name: /合成馆藏验收/ }).click()
  await expect(page).toHaveURL(new RegExp('/library/' + editionId + '$'))
  await expect(publicLibrary.getByRole('heading', { name: book.title })).toBeVisible()
  await expect(publicLibrary.locator('article.reading-sheet')).toHaveCSS('background-color', 'rgb(247, 246, 242)')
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
