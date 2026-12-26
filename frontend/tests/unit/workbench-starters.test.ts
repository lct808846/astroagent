import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import WorkbenchStarters from '../../src/components/WorkbenchStarters.vue'
import CatalogInteractivePlots from '../../src/components/CatalogInteractivePlots.vue'
import { catalogsApi, type CatalogDetail, type CatalogEntry, type CatalogMatchResult } from '../../src/api/catalogs'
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
const result = (matched: number): CatalogMatchResult => ({ matched, unmatched: 50 - matched, total_rows: 50, rows: [], columns: [], warnings: [] })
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
it('uses the actual readable historical built-in catalog for object, table, analysis and plot examples', async () => {
  const e = entry('gaia_dr3_m45_field')
  vi.spyOn(catalogsApi, 'list').mockResolvedValue({ items: [e], groups: [], has_more: false, total_items: 1 })
  vi.spyOn(catalogsApi, 'detail').mockResolvedValue(detail(e))
  const object = await choose('天体查询')
  expect(object).toContain('cat.gaia_dr3_m45_field v1')
  expect(object).toContain('"row_limit":1')
  expect(object).toContain('仅允许模型读取摘要')
  const lookup = await choose('星表检索')
  expect(lookup).toContain('前 10 行')
  expect(lookup).not.toContain('SIMBAD')
  expect(lookup).toContain('query_database_catalogs')
  expect(object).toContain('query_database_catalogs')
  expect(await choose('数据分析')).toContain('前 50 行')
  const plot = await choose('科研绘图')
  expect(plot).toContain('直接使用前 500 行数据绘制散点图')
  expect(plot).toContain('横轴为 ra，纵轴为 dec')
  expect(plot).toContain('展示实际图像和有效数据点数')
  expect(plot).not.toContain('绘图卡片')
})
it('only emits a cross-match example after verifying matches, and labels the same-source fallback', async () => {
  const a = entry('gaia_dr4_m45')
  const b = entry('gaia_dr4_ngc869')
  vi.spyOn(catalogsApi, 'list').mockResolvedValue({ items: [a, b], groups: [], has_more: false, total_items: 2 })
  vi.spyOn(catalogsApi, 'detail').mockImplementation(async id => detail(id === a.id ? a : b))
  const matcher = vi.spyOn(catalogsApi, 'match').mockResolvedValueOnce(result(0)).mockResolvedValueOnce(result(20))
  const match = await choose('星表交叉匹配')
  expect(matcher).toHaveBeenCalledTimes(2)
  expect(matcher.mock.calls[1]?.[0].left.selection?.row_limit).toBe(50)
  expect(matcher.mock.calls[1]?.[0].right.selection?.row_limit).toBe(20)
  expect(match).toContain('同源交叉匹配演示（不是独立巡天比对）')
  expect(match).toContain('"radius_arcsec":2')
})
it('prefers a verified distinct pair when one is available', async () => {
  const a = entry('gaia_dr4_m45')
  const b = entry('2mass_m45')
  vi.spyOn(catalogsApi, 'list').mockResolvedValue({ items: [a, b], groups: [], has_more: false, total_items: 2 })
  vi.spyOn(catalogsApi, 'detail').mockImplementation(async id => detail(id === a.id ? a : b))
  const matcher = vi.spyOn(catalogsApi, 'match').mockResolvedValue(result(10))
  const match = await choose('星表交叉匹配')
  expect(matcher).toHaveBeenCalledTimes(1)
  expect(match).toContain('cat.gaia_dr4_m45')
  expect(match).toContain('cat.2mass_m45')
  expect(match).not.toContain('同源交叉匹配')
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
  expect(more.text()).toContain('交互页面生成')
  await page.get('.more-toggle').trigger('click')
  expect((more.element as HTMLElement).style.display).toBe('none')
  page.unmount()
})
