import type { CatalogQueryInput } from '../api/catalogs'

const LARGE_ROW_COUNT = 100_000

// Only recognize a small, literal, single-catalog projection. This is a
// conservative UI cost hint, not SQL validation or an authorization decision.
function simpleProjectionLimit(statement: string, catalogKey: string): number | null {
  const tokens: string[] = []
  const lexer = /\s+|"(?:[^"]|"")*"|[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+|[*,.;]/gy
  let position = 0
  while (position < statement.length) {
    lexer.lastIndex = position
    const token = lexer.exec(statement)
    if (!token) return null
    position = lexer.lastIndex
    if (token[0].trim()) tokens.push(token[0])
    if (tokens.length > 320) return null
  }

  let index = 0
  const accept = (expected: string) => {
    if (tokens[index]?.toUpperCase() !== expected) return false
    index++
    return true
  }
  const identifier = () => {
    const token = tokens[index]
    if (!token) return null
    if (token.startsWith('"')) {
      index++
      return token.slice(1, -1).replaceAll('""', '"')
    }
    if (!/^[A-Za-z_][A-Za-z_0-9]*$/.test(token)) return null
    index++
    return token
  }
  const integer = () => {
    const token = tokens[index]
    if (!token || !/^[0-9]+$/.test(token)) return null
    index++
    const value = Number(token)
    return Number.isSafeInteger(value) && value > 0 ? value : null
  }

  if (!accept('SELECT')) return null
  let limit: number | null = null
  const top = accept('TOP')
  if (top && (limit = integer()) === null) return null
  if (!accept('*')) {
    if (identifier() === null) return null
    while (accept(',')) if (identifier() === null) return null
  }
  if (!accept('FROM')) return null
  let table = identifier()?.toLowerCase()
  if (table === 'cat' && accept('.')) table = identifier()?.toLowerCase()
  if (table !== catalogKey) return null
  if (accept('LIMIT')) {
    if (top || (limit = integer()) === null) return null
  }
  accept(';')
  return index === tokens.length ? limit : null
}

export function needsLargeCatalogConfirmation(
  input: CatalogQueryInput,
  catalogKey: string,
  rowCount: number,
  boundedPreview = import.meta.env.VITE_CATALOG_PREVIEW !== '0',
): boolean {
  if (input.statement) {
    const limit = simpleProjectionLimit(input.statement, catalogKey)
    // Legacy query mode counts all matching rows even for a small LIMIT.
    // The bounded preview path instead reads at most the requested first page.
    return limit === null || limit >= LARGE_ROW_COUNT
      || (!boundedPreview && rowCount >= LARGE_ROW_COUNT)
  }
  return rowCount >= LARGE_ROW_COUNT && (input.query?.row_limit ?? 250_000) >= LARGE_ROW_COUNT
}
