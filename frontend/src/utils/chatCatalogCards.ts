import type { CatalogWorkbenchCard } from '../api/catalogs'

// Read-only catalog queries and simple statistics are already answered by the
// model. Do not replay the legacy manual search form, including on reload.
export function visibleChatCatalogCards(cards?: CatalogWorkbenchCard[] | null): CatalogWorkbenchCard[] {
  return (cards || []).filter(card =>
    card.action === 'region' || card.action === 'match' ||
    (card.action === 'query' && Boolean(card.statistics && card.statistics.kind !== 'stats')),
  )
}
