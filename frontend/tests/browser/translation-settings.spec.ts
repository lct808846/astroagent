import { test, expect } from '@playwright/test'
import type { components } from '../../src/types/generated'

test('translation preferences, glossary CRUD, importing and exporting, external changes', async ({ page }, info) => {
  type Profile = components['schemas']['Profile']
  let profile: Profile = { revision: 0, target: 'zh', model: '', auto: false, bilingual: true, terms: [] }
  await page.addInitScript(() => localStorage.setItem('astroagent.locale', 'zh-CN'))
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname
    const json = (value: unknown) => route.fulfill({ json: value })
    if (path.endsWith('/auth/session')) return json({ user: { id: 'translation-fixture', email: 'fixture@example.org', admin: false }, csrf_token: 'fixture', idle_seconds: 3600, absolute_seconds: 7200 })
    if (path.endsWith('/auth/csrf')) return json({ csrf_token: 'fixture' })
    if (path.endsWith('/setup/status')) return json({ ready: true, answering_configured: true })
    if (path === '/api/v1/models') return json({ configured: true, default_model: 'default', models: [{ id: 'default', label: 'Default' }, { id: 'dedicated', label: 'Dedicated' }] })
    if (path.endsWith('/translation-profile/export')) return route.fulfill({
      contentType: 'text/csv', headers: { 'content-disposition': 'attachment; filename="terms.csv"' },
      body: 'source,translation,target\n' + profile.terms!.map(t => [t.source, t.translation, t.target].join(',')).join('\n'),
    })
    if (path.endsWith('/translation-profile')) {
      if (route.request().method() === 'PUT') {
        const body = route.request().postDataJSON() as components['schemas']['Change']
        expect(body.revision).toBe(profile.revision)
        const { add, remove, csv_text, revision: _, ...changes } = body
        void _
        const terms = (profile.terms ?? []).filter(t => !remove || t.source !== remove.source || t.target !== remove.target)
        if (add) terms.push(...add)
        if (csv_text) {
          expect(csv_text).toBe('source,translation\ntidal radius,潮汐半径\n')
          terms.push({ source: 'tidal radius', translation: '潮汐半径', target: 'zh' })
        }
        profile = { ...profile, ...changes, terms, revision: profile.revision! + 1 } as Profile
      }
      return json(profile)
    }
    return route.continue()
  })
  await page.goto('/settings?section=translation')
  await expect(page.getByRole('heading', { name: '翻译偏好' })).toBeVisible()
  await page.getByRole('switch', { name: '自动翻译' }).check()
  await expect.poll(() => profile.auto).toBe(true)
  await page.getByRole('switch', { name: '双语对照' }).uncheck()
  await expect.poll(() => profile.bilingual).toBe(false)
  await page.getByRole('button', { name: /^翻译模型/ }).click()
  await page.getByRole('option', { name: 'Dedicated' }).click()
  await expect.poll(() => profile.model).toBe('dedicated')
  const addTerm = page.getByRole('button', { name: '新增术语' })
  await expect(page.getByRole('button', { name: '展开术语库' })).toHaveAttribute('aria-expanded', 'false')
  await expect(page.getByLabel('搜索术语')).toHaveCount(0)
  await page.getByRole('button', { name: '展开术语库' }).click()
  await expect(page.getByLabel('搜索术语')).toBeVisible()
  await expect(addTerm).toHaveCSS('box-shadow', 'none')
  await addTerm.hover()
  await expect(addTerm).toHaveCSS('box-shadow', 'none')
  await expect(addTerm).toHaveCSS('transform', 'none')
  expect((await addTerm.boundingBox())?.height).toBe((await page.getByRole('button', { name: '导入 CSV' }).boundingBox())?.height)
  await addTerm.click()
  await expect(page.getByRole('dialog', { name: '新增术语' })).toBeVisible()
  await page.getByLabel('原文', { exact: true }).fill('proper motion')
  await page.getByLabel('译文', { exact: true }).fill('自行')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText('proper motion', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '编辑', exact: true }).click()
  await page.getByLabel('译文', { exact: true }).fill('天体自行')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText('天体自行', { exact: true })).toBeVisible()
  const importButton = page.getByRole('button', { name: '导入 CSV' })
  await importButton.hover()
  await expect(importButton).toHaveCSS('box-shadow', 'none')
  await expect(importButton).toHaveCSS('transform', 'none')
  const fileChooser = page.waitForEvent('filechooser')
  await importButton.click()
  await (await fileChooser).setFiles({ name: 'terms.csv', mimeType: 'text/csv', buffer: Buffer.from('source,translation\ntidal radius,潮汐半径\n') })
  await expect(importButton).not.toBeFocused()
  await expect(page.getByText('潮汐半径', { exact: true })).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 CSV' }).click()
  expect((await download).suggestedFilename()).toBe('terms.csv')
  await page.getByLabel('搜索术语').fill('proper')
  await expect(page.getByText('tidal radius', { exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '删除', exact: true }).click()
  await page.getByRole('button', { name: '确认删除' }).click()
  await expect(page.getByText('proper motion', { exact: true })).toHaveCount(0)
  await page.getByLabel('搜索术语').fill('')
  profile = { ...profile, revision: profile.revision! + 1, terms: [...profile.terms!, {source:'binary cluster', translation:'双星团', target:'zh'}] }
  await expect(page.getByText('双星团', { exact: true })).toBeVisible({ timeout: 10000 })
  await page.screenshot({ path: info.outputPath('translation-desktop.png') })
  await page.getByRole('button', { name: '收起术语库' }).click()
  await expect(page.getByLabel('搜索术语')).toHaveCount(0)
  await expect(page.getByText('双星团', { exact: true })).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('translation-collapsed.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '展开术语库' }).click()
  await expect(page.getByText('双星团', { exact: true })).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: info.outputPath('translation-mobile.png') })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.evaluate(() => localStorage.setItem('astroagent.appearance.v1', JSON.stringify({ theme: 'emerald' })))
  await page.reload()
  await page.getByRole('button', { name: '展开术语库' }).click()
  await expect(page.getByText('双星团', { exact: true })).toBeVisible()
  await expect(page.locator('.settings-group.terms')).toHaveCSS('color', 'rgb(16, 45, 66)')
  await expect(addTerm).toHaveCSS('box-shadow', 'none')
  await addTerm.hover()
  await expect(addTerm).toHaveCSS('box-shadow', 'none')
  await expect(addTerm).toHaveCSS('transform', 'none')
  await importButton.hover()
  await expect(importButton).toHaveCSS('box-shadow', 'none')
  await expect(importButton).toHaveCSS('transform', 'none')
  await page.mouse.move(0, 0)
  await page.screenshot({ path: info.outputPath('translation-light.png'), animations: 'disabled' })
})
