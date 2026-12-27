import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import WorkbenchStarters from '../../src/components/WorkbenchStarters.vue'
import CatalogInteractivePlots from '../../src/components/CatalogInteractivePlots.vue'
import { catalogsApi, type CatalogDetail, type CatalogEntry } from '../../src/api/catalogs'
import { setActiveLocale } from '../../src/stores/locale'

const entry = (key: string, rows = false): CatalogEntry => ({
  id: key, key, name: key, group_id: 'public', group_name: '公共', latest_version: 1,
  description: '合成验收', tags: [], asset_type: 'catalog', facility: 'Gaia',
  band: 'optical', target_name: 'M45', can_manage: false,
  policy: { allow_model_summary: true, allow_model_rows: rows, allow_copy: true, allow_download: true },
})
const columns = [
  { name: 'source_id', kind: 'identifier', unit: null },
  { name: 'ra', kind: 'number', unit: 'deg' },
  { name: 'dec', kind: 'number', unit: 'deg' },
]
const detail = (e: CatalogEntry) => ({
  entry: e, versions: [1], data: {
    version: 1, row_count: 1000, coordinates: { frame: 'icrs', longitude: 'ra', latitude: 'dec' },
    source_id_column: 'source_id', source_table: 'gaiadr3.gaia_source', columns,
  },
}) as CatalogDetail
function wrapper() { return mount(WorkbenchStarters, { global: { stubs: ['RouterLink', 'StatusNotice'] } }) }
async function choose(name: string) {
  const page = wrapper()
  if (!page.findAll('.task-grid button').some(button => button.text() === name)) await page.get('.more-toggle').trigger('click')
  await page.findAll('button').find(button => button.text() === name)!.trigger('click')
  await flushPromises()
  const emitted = String(page.emitted('choose')?.[0]?.[0] || '')
  page.unmount()
  return emitted
}
beforeEach(() => setActiveLocale('zh-CN'))
afterEach(() => vi.restoreAllMocks())
it('offers discovery-first examples without preloading or assuming an installed catalog', async () => {
  const list = vi.spyOn(catalogsApi, 'list').mockRejectedValue(new Error('Offline'))
  const details = vi.spyOn(catalogsApi, 'detail')
  const matcher = vi.spyOn(catalogsApi, 'match')
  const lookup = await choose('星表检索')
  expect(lookup).toContain('有哪些星表')
  expect(lookup).toContain('10 条实际记录')
  expect(await choose('数据分析')).toContain('实际字段')
  expect(await choose('科研绘图')).toContain('适合绘图的星表')
  expect(await choose('星表交叉匹配')).toContain('如果没有合适星表')
  expect(lookup).not.toMatch(/cat\.|catalog_id|query_database_catalogs/)
  expect(list).not.toHaveBeenCalled()
  expect(details).not.toHaveBeenCalled()
  expect(matcher).not.toHaveBeenCalled()
})

it('keeps examples usable with no project, paper or prior catalog knowledge', async () => {
  expect(await choose('文献检索')).not.toContain('bibcode')
  expect(await choose('N 体模拟')).not.toContain('供我确认')
  setActiveLocale('en')
  expect(await choose('Catalog search')).toContain('What star catalogs are available')
  expect(await choose('Data analysis')).toContain('inspect its actual fields')
  expect(await choose('Cross-match catalogs')).toContain('no suitable pair')
})

it('automatically requests the catalog plot with its exact selected axes and sample', async () => {
  const e = entry('gaia_dr4_m45')
  const request = vi.spyOn(catalogsApi, 'plotData').mockImplementation(() => new Promise(() => {}))
  const page = mount(CatalogInteractivePlots, { props: {
    detail: detail(e), selection: { row_limit: 500, descending: false, offset: 0, page_size: 50 },
    initialPlot: { kind: 'scatter', x: 'ra', y: 'dec', selection: { row_limit: 500, descending: false, offset: 0, page_size: 50 } },
  }, global: { stubs: { UiSelect: { template: '<span />', inheritAttrs: false } } } })
  await flushPromises()
  expect(request).toHaveBeenCalledWith(e.id, 1, expect.objectContaining({
    kind: 'scatter', dim: '2d', x: 'ra', y: 'dec', selection: { row_limit: 500, descending: false, offset: 0, page_size: 50 },
  }))
  page.unmount()
})

it('offers real downloadable PPT, Word/PDF, Excel and interactive HTML prompts without catalog access', async () => {
  const list = vi.spyOn(catalogsApi, 'list')
  expect(await choose('PPT 制作')).toContain('PPTX')
  expect(await choose('文档生成')).toContain('Word 和 PDF')
  expect(await choose('表格制作')).toContain('Excel')
  expect(await choose('交互页面生成')).toContain('HTML')
  expect(list).not.toHaveBeenCalled()
  setActiveLocale('en')
  expect(await choose('Create PPT')).toContain('PPTX')
  expect(await choose('Create documents')).toContain('Word and PDF')
  expect(await choose('Create spreadsheets')).toContain('Excel')
})

it('keeps exactly six primary examples with the other skills accessible under More', async () => {
  const page = wrapper()
  expect(page.findAll('.task-grid button').map(button => button.text())).toEqual([
    '星表检索', '文献检索', '数据分析', 'N 体模拟', 'PPT 制作', '文档生成',
  ])
  const more = page.get('#extra-prompts')
  expect((more.element as HTMLElement).style.display).toBe('none')
  await page.get('.more-toggle').trigger('click')
  expect(page.get('.more-toggle').attributes('aria-expanded')).toBe('true')
  expect((more.element as HTMLElement).style.display).not.toBe('none')
  expect(more.text()).toContain('天体查询')
  expect(more.text()).toContain('科研绘图')
  expect(more.text()).toContain('表格制作')
  expect(more.findAll('button').map(button => button.text())).toEqual(['天体查询', '科研绘图', '表格制作', '交互页面生成', '星表交叉匹配'])
  expect(more.findAll('a')).toHaveLength(0)
  await page.get('.more-toggle').trigger('click')
  expect((more.element as HTMLElement).style.display).toBe('none')
  page.unmount()
})
