import { describe, expect, it } from 'vitest'
import type { CatalogWorkbenchCard } from '../../src/api/catalogs'
import { visibleChatCatalogCards } from '../../src/utils/chatCatalogCards'

const card = (action: CatalogWorkbenchCard['action'], kind?: string) =>
  ({ action, ...(kind ? { statistics: { kind } } : {}) }) as CatalogWorkbenchCard

describe('conversation catalog result presentation', () => {
  it('omits old and new ordinary query and statistics operation cards', () => {
    expect(visibleChatCatalogCards([card('query'), card('query', 'stats'), card('directory'), card('import'), card('manage')])).toEqual([])
    expect(visibleChatCatalogCards(undefined)).toEqual([])
  })
  it('preserves specialized plot and comparison handoffs', () => {
    const specialized = [card('query', 'scatter'), card('region'), card('match')]
    expect(visibleChatCatalogCards([card('query'), ...specialized])).toEqual(specialized)
  })
})
