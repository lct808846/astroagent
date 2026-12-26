import type { CatalogEntry, CatalogPage } from './api/catalogs'
import { bilingual as bi } from './stores/locale'

const sources: [RegExp, string, string, string][] = [
  [/gaia/i, 'Gaia', '恒星位置、自行与测光', 'Astrometry and photometry'],
  [/2mass|ii\/246\/out/i, '2MASS', '全天近红外测光', 'All-sky near-infrared photometry'],
  [/sdss/i, 'SDSS', '光学成像与光谱', 'Optical imaging and spectroscopy'],
  [/lamost/i, 'LAMOST', '大视场光谱巡天', 'Wide-field spectroscopy'],
  [/allwise|neowise|\bwise\b/i, 'WISE', '红外巡天', 'Infrared survey'],
  [/pan-?starrs|\bps1\b/i, 'Pan-STARRS', '多波段成像', 'Multiband imaging'],
  [/ztf/i, 'ZTF', '时域测光', 'Time-domain photometry'],
]

function uncategorized() {
  return { id: 'unknown', name: bi('未分类', 'Uncategorized'),
    description: bi('无法从名称、设施或标签确定唯一来源或版本', 'No unique survey or release in the name, facility or tags') }
}

export function surveyFor(entry: CatalogEntry) {
  const fields = [entry.name + ' ' + entry.key, entry.facility, (entry.tags || []).join(' ')]
  for (const text of fields) {
    const matches = sources.filter(([pattern]) => pattern.test(text))
    if (matches.length > 1) return uncategorized()
    if (matches.length === 0) continue
    const [, source, zh, en] = matches[0]
    let release = ''
    for (const value of [text, ...fields.filter(field => field !== text)]) {
      const otherSources = sources.filter(([pattern]) => pattern.test(value))
      if (otherSources.some(([, other]) => other !== source)) continue
      const versions = [...new Set([...value.matchAll(/(e?dr)[\s_.-]*(\d+(?:\.\d+)?)/gi)]
        .map(match => match[1].toUpperCase() + match[2]))]
      if (versions.length > 1) return uncategorized()
      if (versions.length === 1) {
        release = versions[0]
        break
      }
    }
    const name = [source, release].filter(Boolean).join(' ')
    return { id: name, name, description: bi(name + ' · ' + zh, name + ' · ' + en) }
  }
  return uncategorized()
}

/** The filtered list count is independent of the global catalog total and pagination. */
export function catalogResultCount(page: CatalogPage | null): number {
  return page?.total_items ?? page?.items.length ?? 0
}

export function surveyGroups(entries: readonly CatalogEntry[]) {
  const groups = new Map<string, ReturnType<typeof surveyFor> & { items: CatalogEntry[] }>()
  for (const entry of entries) {
    const survey = surveyFor(entry)
    const group = groups.get(survey.id)
    if (group) group.items.push(entry)
    else groups.set(survey.id, { ...survey, items: [entry] })
  }
  return [...groups.values()]
}
