import { describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent } from 'vue'
import CatalogQueryPane from '../../src/components/CatalogQueryPane.vue'
import { previewCatalog, type CatalogDetail } from '../../src/api/catalogs'

vi.mock('../../src/api/catalogs', async importOriginal => ({
  ...await importOriginal<typeof import('../../src/api/catalogs')>(),
  previewCatalog: vi.fn(),
}))
import { needsLargeCatalogConfirmation } from '../../src/utils/catalogQueryRisk'

const key = 'gaia_dr3_m35_field'
const confirm = (statement: string, rows = 250_000, boundedPreview = true) =>
  needsLargeCatalogConfirmation({ statement, offset: 0 }, key, rows, boundedPreview)

describe('catalog query confirmation', () => {
  it.each([
    'SELECT source_id, ra, dec FROM cat.gaia_dr3_m35_field LIMIT 3',
    'select "source_id", "ra" from "cat"."gaia_dr3_m35_field" limit 3;',
    'SELECT TOP 3 * FROM gaia_dr3_m35_field',
    'SELECT * FROM gaia_dr3_m35_field LIMIT 99999',
  ])('skips confirmation for bounded simple projections: %s', statement => {
    expect(confirm(statement)).toBe(false)
  })

  it.each([
    'SELECT * FROM gaia_dr3_m35_field',
    'SELECT * FROM gaia_dr3_m35_field LIMIT 100000',
    'SELECT * FROM gaia_dr3_m35_field LIMIT 0',
    'SELECT * FROM gaia_dr3_m35_field LIMIT 3 OFFSET 999999',
    'SELECT * FROM gaia_dr3_m35_field ORDER BY ra LIMIT 3',
    'SELECT * FROM gaia_dr3_m35_field WHERE ra > 1 LIMIT 3',
    'SELECT COUNT(*) FROM gaia_dr3_m35_field LIMIT 3',
    'SELECT * FROM other_catalog LIMIT 3',
    'SELECT * FROM gaia_dr3_m35_field JOIN other_catalog ON 1=1 LIMIT 3',
    "SELECT 'LIMIT 3' FROM gaia_dr3_m35_field",
    'SELECT * FROM gaia_dr3_m35_field LIMIT 3; SELECT * FROM other_catalog',
    'SELECT TOP 3 * FROM gaia_dr3_m35_field LIMIT 3',
  ])('retains confirmation for unbounded, complex or uncertain SQL: %s', statement => {
    expect(confirm(statement)).toBe(true)
  })

  it('preserves the form threshold and accounts for legacy full counts', () => {
    expect(needsLargeCatalogConfirmation({ offset: 0, query: { row_limit: 3, offset: 0, descending: false, page_size: 50 } }, key, 250_000)).toBe(false)
    expect(needsLargeCatalogConfirmation({ offset: 0, query: { row_limit: 100_000, offset: 0, descending: false, page_size: 50 } }, key, 250_000)).toBe(true)
    expect(needsLargeCatalogConfirmation({ offset: 0, query: { row_limit: 100_000, offset: 0, descending: false, page_size: 50 } }, key, 3)).toBe(false)
    const statement = 'SELECT * FROM gaia_dr3_m35_field LIMIT 3'
    expect(confirm(statement, 250_000, false)).toBe(true)
    expect(confirm(statement, 3, false)).toBe(false)
  })
})

it('runs the actual SQL pane without prompting for LIMIT 3, but asks for expensive SQL', async () => {
  const ask = vi.fn(async () => false)
  const initialStatement = 'SELECT source_id, ra, dec FROM cat.gaia_dr3_m35_field LIMIT 3'
  vi.mocked(previewCatalog).mockResolvedValue({
    query: { row_limit: 3, page_size: 3, offset: 0, descending: false },
    rows: [['1', '42', '15'], ['2', '43', '16'], ['3', '44', '17']],
    columns: [{ name: 'source_id', kind: 'text', dtype: 'string', missing: 0 }],
    total_rows: 3, returned_rows: 3, preview_limit: 3, limit_reached: true, has_more: false,
    reference: { catalog_id: 'synthetic', version: 1 },
  })
  const detail = {
    entry: { id: 'synthetic', key, policy: { allow_download: false, allow_copy: false } },
    data: { version: 1, row_count: 250_000, columns: [{ name: 'source_id', kind: 'text', dtype: 'string', missing: 0 }] },
  } as unknown as CatalogDetail
  const wrapper = shallowMount(CatalogQueryPane, {
    props: { detail, initialStatement },
    global: {
      plugins: [createPinia()],
      stubs: {
        PreferenceConfirm: defineComponent({ setup(_, { expose }) {
          expose({ ask })
          return () => null
        } }),
      },
    },
  })
  try {
    await flushPromises()
    expect(ask).not.toHaveBeenCalled()
    expect(previewCatalog).toHaveBeenCalledWith('synthetic', 1, { statement: initialStatement, offset: 0 })
    expect(wrapper.text()).toMatch(/预览 3 行|3 rows shown/)

    await wrapper.get('textarea').setValue('SELECT * FROM cat.gaia_dr3_m35_field ORDER BY ra LIMIT 3')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(ask).toHaveBeenCalledOnce()
    expect(previewCatalog).toHaveBeenCalledOnce()
  } finally {
    wrapper.unmount()
    vi.clearAllMocks()
  }
})
