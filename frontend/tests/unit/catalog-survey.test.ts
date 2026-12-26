import { describe, expect, it, afterEach } from 'vitest'
import { mount } from '@vue/test-utils'
import type { CatalogEntry, CatalogPage } from '../../src/api/catalogs'
import { catalogResultCount, surveyFor, surveyGroups } from '../../src/catalogSurvey'
import { setActiveLocale } from '../../src/stores/locale'
import ExtensionWorkspace from '../../src/views/ExtensionWorkspace.vue'

function entry(name: string, facility = '', tags: string[] = []): CatalogEntry {
  return { name, key: name.replaceAll(' ', '_').toLowerCase(), facility, tags } as CatalogEntry
}

afterEach(() => setActiveLocale('zh-CN'))

describe('catalog survey classification', () => {
  it('classifies 10 entries into source/release categories independently of global counts', () => {
    const entries = [
      ...Array.from({ length: 4 }, (_, i) => entry('Gaia DR3 ' + i)),
      ...Array.from({ length: 3 }, (_, i) => entry('Gaia DR4 ' + i)),
      entry('2MASS M67'),
      entry('other', '', ['2MASS']),
      entry('unknown'),
    ]
    const groups = surveyGroups(entries)
    expect(groups.map(group => [group.id, group.items.length])).toEqual([
      ['Gaia DR3', 4], ['Gaia DR4', 3], ['2MASS', 2], ['unknown', 1],
    ])
    expect(groups.every(group => group.description.length > 0)).toBe(true)
    expect(catalogResultCount({ items: entries.slice(0, 4), groups: [], has_more: true, total_items: 10, counts_by_type: { catalog: 4 } } as CatalogPage)).toBe(10)
    expect(catalogResultCount({ items: [], groups: [], has_more: false, total_items: 0, counts_by_type: { catalog: 10 } } as CatalogPage)).toBe(0)
  })

  it('does not mislabel an ambiguous source or version, and supports metadata-only sources', () => {
    expect(surveyFor(entry('Gaia and 2MASS')).id).toBe('unknown')
    expect(surveyFor(entry('Gaia DR3 versus Gaia DR4')).id).toBe('unknown')
    expect(surveyFor(entry('Metadata source', '', ['Gaia', 'DR4'])).id).toBe('Gaia DR4')
    expect(surveyFor(entry('Gaia DR4 field', 'Gaia DR3')).id).toBe('Gaia DR4')
    expect(surveyFor(entry('Gaia field', '2MASS DR1')).id).toBe('Gaia')
    expect(surveyFor(entry('External source', 'Gaia EDR3')).id).toBe('Gaia EDR3')
    setActiveLocale('en')
    expect(surveyFor(entry('unknown')).name).toBe('Uncategorized')
  })
})

describe('extension database placeholders', () => {
  it('opens each of the three placeholders and returns without a data form', async () => {
    const page = mount(ExtensionWorkspace)
    for (const name of ['低空数据', '生态数据', '医学数据库']) {
      const card = page.findAll('button').find(button => button.text() === name)
      expect(card).toBeDefined()
      await card!.trigger('click')
      expect(page.get('h1').text()).toBe(name)
      expect(page.get('[role=status]').text()).toContain('暂未开放')
      expect(page.findAll('input, form, table')).toHaveLength(0)
      await page.get('button').trigger('click')
      expect(page.get('h1').text()).toBe('扩展数据库')
    }
    page.unmount()
  })
})
