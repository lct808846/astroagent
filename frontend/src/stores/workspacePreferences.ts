import { BRAND } from '../i18n/brand'
import { isShortcut, shortcutDefaults, validShortcut, type Shortcut } from '../utils/workbenchShortcuts'
import { reactive, ref } from 'vue'

// Only fixed, non-sensitive choices are shared by this browser.
export const preferenceKey = 'astroagent.workspace.preferences.v1'
export const choices = {
  home: ['/workbench', '/catalogs', '/images', '/literature', '/papers', 'last', 'recentProject', 'resume'],
  sidebar: ['open', 'closed', 'remember'],
  rememberModel: ['off','on'],
  dateFormat: ['auto','YYYY-MM-DD','DD/MM/YYYY','MM/DD/YYYY'],
  timeFormat: ['auto','24h','12h'],
  zone: ['auto','UTC','Asia/Shanghai','Asia/Tokyo','Europe/London','America/New_York','America/Los_Angeles'],
  rightPanel: ['remember','closed','open'],
  detail: ['auto','简洁','标准','详细'],
  style: ['auto','通用','学术','教学','专业'],
  language: ['auto','中文','English'],
  math: ['on','off'],
  trace: ['off','on'],
  raFormat: ['auto','HMS'],
  decFormat: ['auto','DMS'],
  distance: ['auto','pc','kpc','Mpc','ly'],
  motion: ['auto','mas/yr','arcsec/yr'],
  velocity: ['auto','km/s','m/s'],
  mass: ['auto','M☉','kg'],
  age: ['auto','yr','Myr','Gyr'],
  epoch: ['auto','UTC','JD','MJD'],
  uncertainty: ['auto','±','上下限','独立误差列'],
  source: ['auto','SIMBAD','Gaia','VizieR','ADS'],
  gaia: ['auto','DR4'],
  estimate: ['off','on'],
  confirmLarge: ['on','off'],
  saveQuery: ['off','on'],
  saveSnapshot: ['off','on'],
  engine: ['auto','Python','Gnuplot'],
  journal: ['auto','A&A','ApJ','MNRAS'],
  plotFont: ['auto','DejaVu Sans','DejaVu Serif','STIXGeneral'],
  plotFontSize: ['12','8','9','10','11','14','16'],
  lineWidth: ['0.8','0.5','1','1.2','1.5','2'],
  legend: ['none','best','upper right','upper left','lower right','lower left'],
  plotExport: ['auto','PNG','PDF','SVG','EPS'],
  embedFonts: ['off','on'],
  litSource: ['auto','ADS','arXiv','Crossref'],
  litYears: ['auto','1','3','5','10'],
  litSort: ['auto','相关性','发表时间','引用次数'],
  peer: ['off','on'],
  citationStyle: ['auto','A&A','ApJ','MNRAS','APA','GB/T 7714'],
  abstractLang: ['auto','中文','English'],
  quiet: ['off','22–07','23–08','00–08','全天'],
  queryNotice: ['off','on'],
  filePolicy: ['允许','每次确认','禁止'],
  externalConfirm: ['off','on'],
  ...shortcutDefaults,
  starters: ['on', 'off'],
  follow: ['on', 'off'],
  sound: ['off', 'on'],
  desktop: ['off', 'on'],
  frame: ['icrs', 'fk5', 'galactic', 'ecliptic'],
  angle: ['auto', 'deg', 'arcmin', 'arcsec'],
  digits: ['auto', '3', '4', '5', '6', '7', '8', '9', '10'],
  notation: ['auto', 'scientific', 'decimal'],
  cone: ['10', '1', '3', '5', '15', '30', '60'],
  match: ['2', '0.5', '1', '3', '5', '10'],
  catalogLimit: ['20000', '1000', '5000', '10000', '50000', '100000'],
  catalogExport: ['ecsv', 'csv', 'tsv', 'fits', 'votable', 'json', 'parquet', 'hdf5'],
  journalName: ['ads_macro', 'full_name'],
  bibKey: ['bibcode', 'author_year_title'],
  cadence: ['daily', 'weekly'],
  citationExport: ['bibtex', 'ris'],
  zoteroLimit: ['100', '50', '200'],
  zoteroTag: ['on', 'off'],
  zoteroConflict: ['update_metadata', 'skip'],
  crosshair: ['off', 'on'],
  rows: ['50', '25', '100'],
  dpi: ['200', '150', '300', '600', '1200'],
  colorSafe: ['off', 'on'],
  palette: ['viridis', 'cividis', 'plasma', 'magma'],
  grid: ['on', 'off'],
  ticks: ['out', 'in', 'inout'],
  size: ['8 × 6', '6 × 4.5', '8 × 5', '6 × 6', '3.5 × 2.6', '7 × 5', '2 × 1.5'],
  literatureRows: ['20', '10', '50'],
  importMode: ['identifier', 'manual', 'batch', 'zotero'],
  retrieval: ['auto', 'none'],
  pasteFiles: ['on', 'off'],
  wrapCode: ['off', 'on'],
  tasks: ['off', 'on'],
  autoTranslate: ['off', 'on'],
} as const
export type Pref = keyof typeof choices
type Values = { [K in Pref]: K extends Shortcut | 'size' ? string : typeof choices[K][number] }
export const defaults = Object.fromEntries(Object.entries(choices).map(([k, v]) => [k, v[0]])) as Values
export const saveFailed = ref(false)

function validPreference(key: Pref, value: unknown) {
  if (key === 'size') {
    if (typeof value !== 'string' || !/^\d{1,2}(?:\.\d{1,2})? × \d{1,2}(?:\.\d{1,2})?$/.test(value)) return false
    return value.split(' × ').every(part => Number(part) >= 1.5 && Number(part) <= 16)
  }
  return typeof value === 'string' && (isShortcut(key)
    ? validShortcut(key, value)
    : (choices[key] as readonly string[]).includes(value))
}

function read(key: string): Partial<Values> {
  try {
    const saved = JSON.parse(localStorage.getItem(key) || '{}')
    return Object.fromEntries((Object.keys(choices) as Pref[])
      .filter(k => validPreference(k, saved?.[k]))
      .map(k => [k, saved[k]]))
  } catch { return {} }
}
export const preferences = reactive<Values>({ ...defaults, ...read(preferenceKey) })

try {
  for (const key of Object.keys(localStorage)) {
    if (key.startsWith('astroagent.project.preferences.')) localStorage.removeItem(key)
  }
} catch { /* Ignore storage unavailability. */ }

export function preference<K extends Pref>(key: K): Values[K] {
  return preferences[key]
}
export function selected(key: Pref) {
  return preferences[key]
}
export function changePreference(key: Pref, value: string) {
  if (!validPreference(key, value)) return
  Object.assign(preferences, { [key]: value })
  try {
    localStorage.setItem(preferenceKey, JSON.stringify(preferences))
    saveFailed.value = false
    if (syncing.value && !deviceOnly.has(key)) void sync({ [key]: value })
  } catch { saveFailed.value = true }
}

const syncKey = 'astroagent.workspace.sync'
export const syncing = ref(false)
const deviceOnly = new Set(['saveSnapshot', 'saveQuery', 'confirmLarge', 'desktop', 'tasks', 'queryNotice', 'filePolicy', 'externalConfirm', 'retrieval', 'pasteFiles'])
export function resetAccountPreferences() {
  syncing.value = false
  for (const k of deviceOnly) {
    if (Object.hasOwn(defaults, k)) Object.assign(preferences, { [k]: defaults[k as Pref] })
  }
  try { localStorage.setItem(preferenceKey, JSON.stringify(preferences)) }
  catch { saveFailed.value = true }
}
let queue = Promise.resolve()
export function waitForPreferenceSync() { return queue }
function sync(values?: Partial<Values>) {
  const owner = localStorage.getItem('astroagent.identity.owner')
  queue = queue.then(async () => {
    const { request } = await import('../api')
    const active = () => owner && syncing.value && localStorage.getItem('astroagent.identity.owner') === owner
    if (!active()) return
    const url = '/api/v1/workspace-preferences'
    if (values) {
      await request(url, 'PATCH', { values })
      return
    }
    const remote = await request<{values: Record<string, string>}>(url)
    if (!active()) return
    if (!Object.keys(remote.values).some(key => !key.startsWith('guide'))) {
      await request(url, 'PATCH', { values: Object.fromEntries(Object.entries(preferences).filter(([k]) => !deviceOnly.has(k))) })
    } else {
      for (const k of Object.keys(choices) as Pref[]) {
        if (!deviceOnly.has(k) && validPreference(k, remote.values[k])) Object.assign(preferences, { [k]: remote.values[k] })
      }
      localStorage.setItem(preferenceKey, JSON.stringify(preferences))
    }
  }).catch(() => { saveFailed.value = true })
  return queue
}
export function setSync(enabled: boolean) {
  try {
    syncing.value = enabled
    localStorage.setItem(syncKey, enabled ? 'on' : 'off')
    if (enabled) return sync()
  } catch { saveFailed.value = true }
}
export function restoreSync() {
  try {
    if (localStorage.getItem(syncKey) === 'on') return setSync(true)
    syncing.value = false
  } catch { syncing.value = false }
}

export function startPage() {
  if (preferences.home === 'recentProject' || preferences.home === 'resume') {
    try {
      return localStorage.getItem('astroagent.workspace.' + preferences.home) || '/workbench'
    } catch { return '/workbench' }
  }
  if (preferences.home !== 'last') return preferences.home
  try {
    const last = localStorage.getItem('astroagent.workspace.last')
    if (last && choices.home.some(path => path === last && path !== 'last')) return last
  } catch { /* Use the workbench. */ }
  return '/workbench'
}

export function quietNow() {
  if (preferences.quiet === 'off') return false
  if (preferences.quiet === '全天') return true
  const [start, end] = preferences.quiet.split('–').map(Number)
  const hour = new Date().getHours()
  return hour < end! || (start! > 0 && hour >= start!)
}
export function notifyQuery() {
  if (preferences.queryNotice === 'on') backgroundNotice('星表查询完成', 'Query finished')
}
export function notifyTask(zh: string, en: string) {
  if (preferences.tasks === 'on') backgroundNotice(zh, en)
}

function backgroundNotice(zh: string, en: string) {
  if (quietNow() || typeof document === 'undefined' || !document.hidden || !('Notification' in window) || Notification.permission !== 'granted') return
  try {
    const english = document.documentElement.lang.startsWith('en')
    new Notification((english ? BRAND.productNameEn : BRAND.productName) + ' · ' + (english ? en : zh))
  } catch { /* Unsupported notification constructor. */ }
}

export function notifyReply() {
  if (preferences.desktop === 'on') backgroundNotice('回答已生成', 'Reply ready')
  if (quietNow() || preferences.sound !== 'on' || !window.AudioContext) return
  try {
    const ctx = new AudioContext()
    const oscillator = ctx.createOscillator()
    const volume = ctx.createGain()
    volume.gain.value = 0.05
    volume.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.3)
    oscillator.frequency.value = 660
    oscillator.connect(volume).connect(ctx.destination)
    oscillator.start()
    oscillator.stop(ctx.currentTime + 0.32)
    window.setTimeout(() => void ctx.close(), 600)
  } catch { /* Browser audio may be unavailable. */ }
}
