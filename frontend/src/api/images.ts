import { apiUrl, request } from './index'
import { downloadBinary } from './tables'

export interface FacetValue { value: string | number; count: number }
export interface ImageFacets { total: number; facets: Record<string, FacetValue[]> }

export interface ImageItem {
  id: string
  filename: string
  target_name: string
  obs_collection: string
  obs_id: string
  facility_name: string
  instrument_name: string
  dataproduct_type: string
  calib_level: number | null
  s_ra: number | null
  s_dec: number | null
  s_fov: number | null
  s_radius: number | null
  s_pixel_scale: number | null
  s_xel1: number | null
  s_xel2: number | null
  t_min: number | null
  t_max: number | null
  t_exptime: number | null
  obs_date: string | null
  em_band: string | null
  em_filter: string | null
  airmass: number | null
  seeing: number | null
  sky_background: number | null
  data_rights: string
  release_date: string | null
  downloadable: boolean
  file_size: number
  store_mode: string
  linked_catalog_id: string | null
  archived: boolean
  created: string
  can_download: boolean
  has_thumb: boolean
  corners: [number, number][]
  distance_deg?: number | null
}

export interface ImageDetail extends ImageItem {
  dataset_id: string | null
  sha256: string
  access_format: string
  s_resolution: number | null
  em_min: number | null
  em_max: number | null
  hdu_index: number
  extra: Record<string, unknown>
  created_by: string
  updated: string
  has_preview: boolean
  fits_header: Record<string, unknown>
  locator?: string
}

export interface ImagePage {
  total: number
  page: number
  page_size: number
  pages: number
  truncated: boolean
  items: ImageItem[]
}

/** key 是分面返回里的名字，param 是检索参数名 */
export const FACET_GROUPS = [
  { key: 'collection', param: 'collection', label: '图像集' },
  { key: 'facility', param: 'facility', label: '设施' },
  { key: 'instrument', param: 'instrument', label: '仪器' },
  { key: 'band', param: 'band', label: '波段' },
  { key: 'filter', param: 'filters', label: '滤光片' },
  { key: 'product', param: 'dataproduct_type', label: '产品类型' },
  { key: 'calib', param: 'calib_level', label: '校准级别' },
  { key: 'rights', param: 'data_rights', label: '数据权限' },
] as const

export interface ImageQuery {
  q: string
  target_name: string
  ra: string
  dec: string
  radius: string
  match: 'center' | 'covers' | 'overlaps'
  downloadable_only: boolean
  sort: string
  order: 'asc' | 'desc'
  page: number
  page_size: number
  filters: Record<string, string[]>
}

export function defaultQuery(): ImageQuery {
  return {
    q: '', target_name: '', ra: '', dec: '', radius: '0.1', match: 'overlaps',
    downloadable_only: false, sort: '', order: 'desc', page: 1, page_size: 24, filters: {},
  }
}

export function toParams(q: ImageQuery): URLSearchParams {
  const p = new URLSearchParams()
  if (q.q.trim()) p.set('q', q.q.trim())
  if (q.target_name.trim()) p.set('target_name', q.target_name.trim())
  const ra = q.ra.trim()
  const dec = q.dec.trim()
  const hasPosition = Boolean(ra || dec)
  if (hasPosition) {
    if (!ra || !dec) throw new Error('赤经和赤纬需要同时填写。')
    const r = Number(ra)
    const d = Number(dec)
    if (!Number.isFinite(r) || r < 0 || r > 360) throw new Error('赤经必须在 0 到 360 度之间。')
    if (!Number.isFinite(d) || d < -90 || d > 90) throw new Error('赤纬必须在 -90 到 90 度之间。')
    p.set('ra', ra)
    p.set('dec', dec)
    const rad = q.radius.trim()
    if (rad) {
      const n = Number(rad)
      if (!Number.isFinite(n) || n < 0 || n > 90) throw new Error('搜索半径必须在 0 到 90 度之间。')
      p.set('radius', rad)
    }
    p.set('match', q.match)
  }
  for (const [key, values] of Object.entries(q.filters)) for (const v of values) p.append(key, v)
  if (q.downloadable_only) p.set('downloadable_only', 'true')
  if (q.sort && (q.sort !== 'distance' || hasPosition)) {
    p.set('sort', q.sort)
    p.set('order', q.order)
  }
  p.set('page', String(q.page))
  p.set('page_size', String(q.page_size))
  return p
}

export const searchImages = (q: ImageQuery, signal?: AbortSignal) =>
  request<ImagePage>(`/api/v1/images/search?${toParams(q).toString()}`, 'GET', undefined, { signal })
export const imageFacets = (q: ImageQuery, signal?: AbortSignal) =>
  request<ImageFacets>(`/api/v1/images/facets?${toParams(q).toString()}`, 'GET', undefined, { signal })
export const getImage = (id: string) => request<ImageDetail>(`/api/v1/images/${id}`)
export const thumbUrl = (id: string) => apiUrl(`/api/v1/images/${id}/thumb`)
export const previewUrl = (id: string) => apiUrl(`/api/v1/images/${id}/preview`)
export const downloadImage = (id: string, filename: string) =>
  downloadBinary(`/api/v1/images/${id}/download`, filename)

export interface CutoutQuery {
  mode: 'sky' | 'pixel'
  ra: string
  dec: string
  fov_deg: string
  x_min: string
  y_min: string
  x_max: string
  y_max: string
}

export function defaultCutout(): CutoutQuery {
  return { mode: 'sky', ra: '', dec: '', fov_deg: '0.05', x_min: '', y_min: '', x_max: '', y_max: '' }
}

/** 校验并转成查询串；不合法直接抛出中文提示 */
export function cutoutParams(q: CutoutQuery, format: 'fits' | 'png' | 'bounds'): URLSearchParams {
  const p = new URLSearchParams()
  const num = (v: string, label: string) => {
    const n = Number(v.trim())
    if (!v.trim() || !Number.isFinite(n)) throw new Error(`${label}必须填写为数字。`)
    return n
  }
  if (q.mode === 'sky') {
    const ra = num(q.ra, '赤经')
    const dec = num(q.dec, '赤纬')
    const fov = num(q.fov_deg, '视场')
    if (ra < 0 || ra > 360) throw new Error('赤经必须在 0 到 360 度之间。')
    if (dec < -90 || dec > 90) throw new Error('赤纬必须在 -90 到 90 度之间。')
    if (fov <= 0 || fov > 60) throw new Error('视场必须大于 0 且不超过 60 度。')
    p.set('ra', String(ra))
    p.set('dec', String(dec))
    p.set('fov_deg', String(fov))
  } else {
    const x1 = num(q.x_min, '起始 X')
    const y1 = num(q.y_min, '起始 Y')
    const x2 = num(q.x_max, '结束 X')
    const y2 = num(q.y_max, '结束 Y')
    if (![x1, y1, x2, y2].every(Number.isSafeInteger)) throw new Error('像素坐标必须为整数。')
    if (x1 >= x2) throw new Error('结束 X 必须大于起始 X。')
    if (y1 >= y2) throw new Error('结束 Y 必须大于起始 Y。')
    p.set('x_min', String(x1))
    p.set('y_min', String(y1))
    p.set('x_max', String(x2))
    p.set('y_max', String(y2))
  }
  p.set('format', format)
  return p
}

export const cutoutUrl = (id: string, q: CutoutQuery, format: 'fits' | 'png' | 'bounds') =>
  apiUrl(`/api/v1/images/${id}/cutout?${cutoutParams(q, format).toString()}`)

export interface CutoutBounds {
  x_min: number
  x_max: number
  y_min: number
  y_max: number
  width: number
  height: number
}

export const downloadCutout = (id: string, q: CutoutQuery, filename: string) =>
  downloadBinary(`/api/v1/images/${id}/cutout?${cutoutParams(q, 'fits').toString()}`, filename)
