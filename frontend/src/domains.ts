import { reactive } from 'vue'

// v77：多领域。天文为默认领域，其他领域来自 /api/v1/domains。
export const DEFAULT_COLLECTION_NAME = '公共天文数据库'

export function isDefaultCollection(name?: string | null) {
  return name === DEFAULT_COLLECTION_NAME || (!!name && name === activeDomain.defaultCollection)
}

export interface DomainInfo {
  key: string
  label: string
  nav_label: string
  literature_label?: string
  api_prefix: string
  default_collection_name: string
  features: string[]
}

const ASTRONOMY = { key: 'astronomy', label: '天文', api: '/api/v1/catalogs', admin: '/api/v1/admin/catalogs', defaultCollection: DEFAULT_COLLECTION_NAME }
const STORE_KEY = 'siderfolio.domain'
const adminOf = (api: string) => '/api/v1/admin/' + api.replace(/\/+$/, '').split('/').pop()
const infoFor = (d: DomainInfo) => ({ key: d.key, label: d.label, api: d.api_prefix, admin: adminOf(d.api_prefix), defaultCollection: d.default_collection_name })

export const domainNav = reactive({ catalogs: '天文数据库', literature: '天文文献', loaded: false })
export const extraDomains = reactive<DomainInfo[]>([])
export const activeDomain = reactive({ ...ASTRONOMY })

function readSaved() { try { return sessionStorage.getItem(STORE_KEY) || '' } catch { return '' } }
const saved = readSaved()
if (saved && saved !== 'astronomy' && saved !== 'agriculture' && /^[a-z][a-z0-9_]{1,31}$/.test(saved)) {
  Object.assign(activeDomain, { key: saved, label: '', api: '/api/v1/' + saved, admin: '/api/v1/admin/' + saved, defaultCollection: '' })
}

export function switchDomain(key: string) {
  const d = extraDomains.find(x => x.key === key)
  Object.assign(activeDomain, key === 'astronomy' || !d ? ASTRONOMY : infoFor(d))
  try { sessionStorage.setItem(STORE_KEY, activeDomain.key) } catch { /* 忽略 */ }
}

let pending: Promise<void> | null = null
export function loadDomains(): Promise<void> {
  if (!pending) {
    pending = fetch('/api/v1/domains', { credentials: 'include' })
      .then(r => { if (!r.ok) throw new Error(String(r.status)); return r.json() })
      .then((data: { domains?: DomainInfo[] } | null) => {
        const list = data?.domains ?? []
        const a = list.find(x => x.key === 'astronomy')
        if (a) {
          domainNav.catalogs = a.nav_label || domainNav.catalogs
          domainNav.literature = a.literature_label || domainNav.literature
        }
        extraDomains.splice(0, extraDomains.length, ...list.filter(x => x.key !== 'astronomy' && x.key !== 'agriculture'))
        if (activeDomain.key !== 'astronomy') switchDomain(activeDomain.key)
        domainNav.loaded = true
      })
      .catch(() => { pending = null })
  }
  return pending
}
