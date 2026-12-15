import { preference, preferences } from '../stores/workspacePreferences'

type Column = { name: string; unit?: string | null; description?: string | null }
const units = {
  distance: { pc: 1, kpc: 1e3, Mpc: 1e6, ly: 1 / 3.2615637771674333 },
  motion: { 'mas/yr': 1, 'arcsec/yr': 1000 },
  mass: { 'M☉': 1.98847e30, kg: 1 },
  velocity: { 'km/s': 1000, 'm/s': 1 },
  age: { yr: 1, Myr: 1e6, Gyr: 1e9 },
}
function sexagesimal(value: number, hours: boolean) {
  const ticks = Math.round(Math.abs(value) * 3600000 / (hours ? 15 : 1))
  const pad = (v: number) => String(v).padStart(2, '0')
  return (hours ? '' : value < 0 || Object.is(value, -0) ? '−' : '+')
    + pad(Math.floor(ticks / 3600000) % (hours ? 24 : 360)) + ':'
    + pad(Math.floor(ticks / 60000) % 60) + ':' + ((ticks % 60000) / 1000).toFixed(3).padStart(6, '0')
}

export function displayColumn(col: Column) {
  const raw = col.unit?.trim() || ''
  let unit = raw
  let convert = (n: number): string | number => n
  const key = col.name.toLowerCase()
  if (raw === 'deg' && /^(ra|raj2000|ra_deg|ra_icrs)$/.test(key) && preference('raFormat') === 'HMS') {
    unit = 'h:m:s'
    convert = n => sexagesimal(n, true)
  } else if (raw === 'deg' && /^(dec|dej2000|dec_deg|de_icrs)$/.test(key) && preference('decFormat') === 'DMS') {
    unit = '°:′:″'
    convert = n => sexagesimal(n, false)
  } else if (['JD','MJD'].includes(raw) && preference('epoch') !== 'auto'
    && (preference('epoch') !== 'UTC' || /(?:^|[^a-z])utc(?:$|[^a-z])/i.test(key + ' ' + (col.description || '')))) {
    unit = preference('epoch')
    convert = n => {
      const mjd = raw === 'JD' ? n - 2400000.5 : n
      if (unit !== 'UTC') return unit === 'JD' ? mjd + 2400000.5 : mjd
      const date = new Date((mjd - 40587) * 86400000)
      return Number.isFinite(date.getTime()) ? date.toISOString() : '—'
    }
  } else {
    for (const group of Object.keys(units) as (keyof typeof units)[]) {
      const table: Record<string, number> = units[group]
      const target = preference(group)
      const source = raw === 'solMass' ? 'M☉' : raw.replace(/ yr-1$/, '/yr').replace(/ s-1$/, '/s')
      if (Object.hasOwn(table, source) && target !== 'auto' && target !== source) {
        unit = target
        const factor = table[source]! / table[target]!
        convert = n => n * factor
        break
      }
    }
  }
  const precision = preference('digits')
  const notation = preference('notation')
  const label = unit === raw ? raw : raw + ' → ' + unit
  function format(value: unknown) {
    if (value == null || value === '') return '—'
    const original = String(value)
    if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(original) || !Number.isFinite(Number(value))) return original
    if (unit === raw && (!raw || /(^|_)id$/.test(key) || (precision === 'auto' && notation === 'auto'))) return original
    const n = convert(Number(value))
    if (typeof n === 'string') return n
    if (!Number.isFinite(n)) return '—'
    if (notation === 'scientific') return n.toExponential(precision === 'auto' ? 5 : Number(precision) - 1)
    if (notation === 'decimal') return n.toLocaleString('en-US', {useGrouping: false, maximumSignificantDigits: precision === 'auto' ? 15 : Number(precision)})
    return precision === 'auto' ? String(Number(n.toPrecision(14))) : n.toPrecision(Number(precision))
  }
  return { label, format }
}

export function localDate(value: string, locale: string, time = false) {
  const timeZone = preferences.zone === 'auto' ? undefined : preferences.zone
  const date = new Date(value)
  if (time) return date.toLocaleTimeString(locale, { timeZone, hour: '2-digit', minute: '2-digit',
    hour12: preferences.timeFormat === 'auto' ? undefined : preferences.timeFormat === '12h' })
  if (preferences.dateFormat === 'auto') return date.toLocaleDateString(locale, { timeZone })
  const parts = new Intl.DateTimeFormat('en', {timeZone, year:'numeric', month:'2-digit', day:'2-digit'}).formatToParts(date)
  const part = (type: string) => parts.find(p => p.type === type)?.value || ''
  return preferences.dateFormat.replace('YYYY', part('year')).replace('MM', part('month')).replace('DD', part('day'))
}
