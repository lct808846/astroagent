import { optionalProject } from './resourceScope'
import { activeDomain } from '../domains'
import { ApiError, request } from './index'
import { downloadBinary, multipartRequest } from './tables'
import type { Locale } from '../i18n/messages'
import type { components, paths } from '../types/generated'

type Schema = components['schemas']
export type CatalogEntry = Schema['CatalogEntry']
export type CatalogIndexEntry = Schema['CatalogIndexEntry']
export type CatalogIndexResponse = Schema['CatalogIndexResponse']
export type AssetType = CatalogEntry['asset_type']
export type CatalogGroup = Schema['CatalogGroup']
export type CatalogVersion = Schema['CatalogVersion']
export type CatalogDetail = Schema['CatalogDetail']
export type CatalogPage = Schema['CatalogPage']
export type CatalogQuery = Schema['CatalogQuery']
export type CatalogQueryInput = Schema['CatalogQueryInput']
export type CatalogResult = Schema['CatalogPreview'] & { ordered?: boolean }
export type CatalogMatchRequest = Schema['CatalogMatchRequest']
export type CatalogMatchResult = Schema['CatalogMatchResult']
export type CatalogRegionItem = Schema['CatalogRegionPreview']
export type CatalogRegionSearch = Schema['CatalogRegionSearch']
export type CatalogSearch = Schema['CatalogSearch']
export type CatalogPosition = Schema['CatalogPosition']
export type CatalogMultiMatchSide = Omit<Schema['CatalogMultiMatchSide'], 'selection'> & {
  selection?: Partial<CatalogQuery>
}
export type CatalogMultiMatchRequest = Omit<Schema['CatalogMultiMatchRequest'], 'primary' | 'secondaries'> & {
  primary: CatalogMultiMatchSide
  secondaries: CatalogMultiMatchSide[]
}
export type CatalogMultiMatchResult = Schema['CatalogMultiMatchResult']
export type CatalogPolicy = Schema['CatalogPolicy']
export type CatalogPublish = Schema['CatalogPublish']
type ProjectTableInput = Schema['CatalogFromProjectTable']
type OptionalProjectTableFields = 'band' | 'facility' | 'target_name'
export type CatalogFromProjectTable = Omit<ProjectTableInput, OptionalProjectTableFields>
  & Partial<Pick<ProjectTableInput, OptionalProjectTableFields>>
export type CatalogBand = NonNullable<CatalogPublish['band']>
export type CatalogAssetUpdate = Schema['CatalogAssetUpdate']
export type CatalogInspectResponse = Schema['CatalogInspectResponse']
export type CatalogWorkbenchCard = Schema['CatalogWorkbenchCard']
export type SpectrumPreviewResponse = Schema['SpectrumPreviewResponse']
export type TargetResolveResult = Schema['TargetResolveResult']
export type CatalogColumn = Schema['TableColumnMeta']
export type CatalogFormat = NonNullable<Schema['CatalogExport']['format']>
export type CatalogRows = Schema['CatalogRows']
type PlotSeries = (number | null)[]
type PlotGrid = { x_edges: number[]; y_edges: number[]; counts: number[][] }
type PlotHistogram = { edges: number[]; counts: PlotSeries }
export type CatalogPlotData = {
  kind: Schema['CatalogPlotDataRequest']['kind']
  dim: '2d' | '3d'
  total_rows: number
  read_rows: number
  plotted: number
  axes: Record<'x' | 'y' | 'z', string | null>
  labels: Record<string, string>
  invert_x: boolean
  invert_y: boolean
  outline: number[][] | null
  x: number[] | null
  y: number[] | null
  z: number[] | null
  c: PlotSeries | null
  s: PlotSeries | null
  ex: PlotSeries | null
  ey: PlotSeries | null
  cat: string[] | null
  hist: PlotHistogram | null
  grid: PlotGrid | null
  categories: { column: string; values: [string, number][] } | null
  stats: {
    columns: string[]
    summary: Record<string, Record<string, number | null>>
    corr: PlotSeries[]
    groups: { value: string; count: number; median: number | null; mean: number | null }[]
  } | null
  warnings: string[]
}
export type CatalogPositionRequest = Schema['CatalogPositionRequest']
export type CatalogRemoteImport = Schema['CatalogRemoteImport']
export type CatalogTask = Schema['CatalogTask']
export type CatalogTaskRequest = Schema['CatalogTaskRequest']
export type CatalogResource = Schema['CatalogResource']
export const CATALOG_EXPORT_OPTIONS: readonly { value: CatalogFormat; label: string }[] = [
  { value: 'ecsv', label: 'ECSV' }, { value: 'csv', label: 'CSV' },
  { value: 'tsv', label: 'TSV' }, { value: 'fits', label: 'FITS' },
  { value: 'votable', label: 'VOTable' }, { value: 'json', label: 'JSON' },
  { value: 'parquet', label: 'Parquet' }, { value: 'hdf5', label: 'HDF5' },
]
type ImagePreviewQuery = NonNullable<paths['/api/v1/catalogs/{catalog_id}/image-preview']['get']['parameters']['query']>
export type ImageInterval = NonNullable<ImagePreviewQuery['interval']>
export type ImageStretch = NonNullable<ImagePreviewQuery['stretch']>
export type ImageColormap = NonNullable<ImagePreviewQuery['cmap']>

export interface CatalogListFilter {
  tags?: string[]
  facility?: string[]
  target_name?: string
  obs_mjd_min?: number
  obs_mjd_max?: number
  allow_download?: boolean
  allow_copy?: boolean
  allow_model_summary?: boolean
  allow_model_rows?: boolean

  search?: string
  group_id?: string
  asset_type?: AssetType | ''
  band?: CatalogBand
  ra_deg?: number
  dec_deg?: number
  radius_deg?: number
  page?: number
}

const root = () => `${activeDomain.api}`
const item = (id: string) => `${root()}/${encodeURIComponent(id)}`
const versioned = (id: string, version: number, action: string) => `${item(id)}/${action}?version=${version}`
const group = (id: string) => `${root()}/groups/${encodeURIComponent(id)}`

export const BAND_OPTIONS: readonly { value: CatalogBand; label: string }[] = [
  { value: '', label: '全部波段' },
  { value: 'optical', label: '光学 Optical' },
  { value: 'nir', label: '近红外 NIR' },
  { value: 'mir', label: '中红外 MIR' },
  { value: 'fir', label: '远红外 FIR' },
  { value: 'uv', label: '紫外 UV' },
  { value: 'xray', label: 'X 射线 X-ray' },
  { value: 'radio', label: '射电 Radio' },
  { value: 'multi', label: '多波段 Multi' },
  { value: 'other', label: '其他波段' },
]

export const BAND_OPTIONS_EN: readonly { value: CatalogBand; label: string }[] = [
  { value: '', label: 'All Bands' },
  { value: 'optical', label: 'Optical' },
  { value: 'nir', label: 'Near-IR (NIR)' },
  { value: 'mir', label: 'Mid-IR (MIR)' },
  { value: 'fir', label: 'Far-IR (FIR)' },
  { value: 'uv', label: 'UV' },
  { value: 'xray', label: 'X-ray' },
  { value: 'radio', label: 'Radio' },
  { value: 'multi', label: 'Multi-band' },
  { value: 'other', label: 'Other' },
]

export const BAND_LABELS: Record<string, string> = Object.fromEntries(
  BAND_OPTIONS.filter(item => item.value).map(item => [item.value, item.label]),
)

export const BAND_LABELS_EN: Record<string, string> = Object.fromEntries(
  BAND_OPTIONS_EN.filter(item => item.value).map(item => [item.value, item.label]),
)

export const ASSET_TYPE_LABELS: Record<AssetType, string> = {
  catalog: '星表',
  spectrum: '光谱',
  image: '图像',
}

export const ASSET_TYPE_LABELS_EN: Record<AssetType, string> = {
  catalog: 'Catalog',
  spectrum: 'Spectrum',
  image: 'Image',
}

export function bandOptions(locale: Locale): readonly { value: CatalogBand; label: string }[] {
  return locale === 'en' ? BAND_OPTIONS_EN : BAND_OPTIONS
}

export function bandLabel(band: string, locale: Locale): string {
  return (locale === 'en' ? BAND_LABELS_EN : BAND_LABELS)[band] || band
}

export function assetTypeLabel(type: AssetType, locale: Locale): string {
  return (locale === 'en' ? ASSET_TYPE_LABELS_EN : ASSET_TYPE_LABELS)[type] || type
}

const boundedPreview = import.meta.env.VITE_CATALOG_PREVIEW !== '0'
const resultPath = (path: string) => root() + (boundedPreview ? '/preview/' : '/') + path

function legacyPreview(result: Schema['CatalogResult']): CatalogResult {
  const limit = Math.min(50, result.query.row_limit)
  const rows = result.rows.slice(0, limit)
  return {
    ...result, rows, returned_rows: rows.length, preview_limit: limit,
    limit_reached: rows.length === result.query.row_limit,
    has_more: Math.min(result.total_rows, result.query.row_limit) > rows.length,
  }
}

export const catalogsApi = {
  sql: (statement: string) => request<CatalogRows & { ordered?: boolean; total_rows?: number | null }>(
    resultPath('sql'), 'POST', { statement, offset: 0 },
  ),
  exportSql: (statement: string, format: CatalogFormat) =>
    downloadBinary(`${root()}/sql/export`, 'catalog-sql.zip', { statement, format }),
  tasks: () => request<CatalogTask[]>(`${root()}/tasks`),
  task: (id: string) => request<CatalogTask>(`${root()}/tasks/${encodeURIComponent(id)}`),
  deleteTask: (id: string) => request<void>(`${root()}/tasks/${encodeURIComponent(id)}`, 'DELETE'),
  submitTask: (payload: CatalogTaskRequest) => request<CatalogTask>(`${root()}/tasks`, 'POST', payload),
  taskDownload: (id: string) => downloadBinary(`${root()}/tasks/${encodeURIComponent(id)}/download`, 'catalog-result.zip'),
  plotData: (id: string, version: number, payload: unknown) =>
    request<CatalogPlotData>(versioned(id, version, 'plot-data'), 'POST', payload),
  positionMatch: (payload: CatalogPositionRequest) => request<CatalogRows>(resultPath('position-match'), 'POST', payload),
  exportPositions: (payload: CatalogPositionRequest) =>
    downloadBinary(`${root()}/position-match/export`, 'position-match.zip', payload),
  downloadCsv: (id: string, version: number) => downloadBinary(versioned(id, version, 'csv-archive'), 'catalog.csv.gz'),
  resources: () => request<CatalogResource[]>(`${root()}/resources`),
  uploadResource: (form: FormData) => multipartRequest<CatalogResource>(`${root()}/resources`, form, '资源发布失败。'),
  downloadResource: (id: string) => downloadBinary(`${root()}/resources/${encodeURIComponent(id)}/download`, 'resource'),
  removeResource: (id: string) => request<void>(`${root()}/resources/${encodeURIComponent(id)}`, 'DELETE'),
  list: (filterOrSearch: CatalogListFilter | string = '', pageArg = 1) => {
    const params = typeof filterOrSearch === 'string'
      ? { search: filterOrSearch, page: pageArg }
      : filterOrSearch
    const qs = new URLSearchParams()
    if (params.search?.trim()) qs.set('search', params.search.trim())
    if (params.group_id) qs.set('group_id', params.group_id)
    if (params.asset_type) qs.set('asset_type', params.asset_type)
    if (params.band) qs.set('band', params.band)
    if (params.ra_deg !== undefined && params.dec_deg !== undefined && params.radius_deg !== undefined) {
      qs.set('ra_deg', String(params.ra_deg))
      qs.set('dec_deg', String(params.dec_deg))
      qs.set('radius_deg', String(params.radius_deg))
    }
    if (params.tags?.length) params.tags.forEach(t => qs.append('tags', t))
    if (params.facility?.length) params.facility.forEach(f => qs.append('facility', f))
    if (params.target_name?.trim()) qs.set('target_name', params.target_name.trim())
    if (params.obs_mjd_min !== undefined) qs.set('obs_mjd_min', String(params.obs_mjd_min))
    if (params.obs_mjd_max !== undefined) qs.set('obs_mjd_max', String(params.obs_mjd_max))
    if (params.allow_download) qs.set('allow_download', 'true')
    if (params.allow_copy) qs.set('allow_copy', 'true')
    if (params.allow_model_summary) qs.set('allow_model_summary', 'true')
    if (params.allow_model_rows) qs.set('allow_model_rows', 'true')
    qs.set('page', String(params.page ?? 1))
    return request<CatalogPage>(`${root()}?${qs.toString()}`)
  },
  index: (group_id?: string, asset_type: AssetType | '' = 'catalog') => {
    const qs = new URLSearchParams()
    if (group_id) qs.set('group_id', group_id)
    if (asset_type) qs.set('asset_type', asset_type)
    const suffix = qs.toString()
    return request<CatalogIndexResponse>(`${root()}/index${suffix ? `?${suffix}` : ''}`)
  },
  facets: () => request<{ tags: string[]; facilities: string[] }>(`${root()}/facets`),
  resolveTarget: (target_name: string) => request<TargetResolveResult>('/api/v1/catalogs/resolve-target', 'POST', { target_name }),
  detail: (id: string, version?: number) => request<CatalogDetail>(item(id) + (version ? `?version=${version}` : '')),
  query: async (id: string, version: number, query: CatalogQueryInput) => {
    if (boundedPreview) return request<CatalogResult>(versioned(id, version, 'preview'), 'POST', query)
    return legacyPreview(await request<Schema['CatalogResult']>(versioned(id, version, 'query'), 'POST', query))
  },
  spectrum: (id: string, version: number) => request<SpectrumPreviewResponse>(versioned(id, version, 'spectrum')),
  imagePreviewUrl: (
    id: string,
    version: number,
    options: { interval?: ImageInterval; stretch?: ImageStretch; cmap?: ImageColormap; invert?: boolean } = {},
  ) => {
    const qs = new URLSearchParams({
      version: String(version),
      interval: options.interval || 'zscale',
      stretch: options.stretch || 'asinh',
      cmap: options.cmap || 'gray',
      invert: String(Boolean(options.invert)),
    })
    return `${item(id)}/image-preview?${qs.toString()}`
  },
  region: async (payload: CatalogRegionSearch): Promise<CatalogRegionItem[]> => {
    if (boundedPreview) return request<CatalogRegionItem[]>(resultPath('region'), 'POST', payload)
    const items = await request<Schema['CatalogRegionItem'][]>(resultPath('region'), 'POST', payload)
    return items.map(item => ({ ...item, result: item.result ? legacyPreview(item.result) : null }))
  },
  regionColumns: (payload: Schema['CatalogLocator']) =>
    request<Schema['CatalogLocator'] & { columns: CatalogColumn[]; longitude: string | null; latitude: string | null }>(
      `${root()}/region/columns`, 'POST', payload,
    ),
  searchCompile: (payload: Omit<Schema['CatalogSearchCompile'], 'query'> & { query: Partial<CatalogQuery> }) =>
    request<{ sql: string; notes: string[] }>(`${root()}/search/compile`, 'POST', payload),
  regionExport: (payload: Omit<CatalogRegionSearch, 'catalogs'> & {
    catalogs: { catalog_id: string; version: number; columns: string[] | null }[]
    cone: CatalogRegionSearch['cone']
    format: CatalogFormat
  }) => downloadBinary(`${root()}/region/export`, 'region-search.zip', payload),
  match: (payload: CatalogMatchRequest) => request<CatalogMatchResult>(resultPath('match'), 'POST', payload),
  matchMulti: (payload: CatalogMultiMatchRequest) => request<CatalogMultiMatchResult>(resultPath('match/multi'), 'POST', payload),
  downloadMatch: (match: CatalogMatchRequest, format: CatalogFormat) => downloadBinary(`${root()}/match/export`, 'crossmatch.zip', { match, format }),
  matchMultiExport: (match: CatalogMultiMatchRequest, format: CatalogFormat) => downloadBinary(`${root()}/match/multi/export`, 'crossmatch.zip', { match, format }),
  copyMatch: (match: CatalogMatchRequest, project_id: string, conversation_id?: string) =>
    request<Schema['AnalysisDataset']>(
      `${root()}/match/copy`,
      'POST',
      { match, project_id: optionalProject(project_id), conversation_id },
    ),
  publishFromProjectTable: (payload: CatalogFromProjectTable) =>
    request<CatalogDetail>(`${root()}/from-project-table`, 'POST', { ...payload, project_id: optionalProject(payload.project_id) }),
  downloadOriginal: (id: string, version: number) => downloadBinary(versioned(id, version, 'original'), 'original-file'),
  export: (id: string, version: number, query: CatalogQueryInput, format: CatalogFormat) => downloadBinary(versioned(id, version, 'export'), 'catalog-result.zip', { query, format }),
  copy: (id: string, version: number, query: CatalogQueryInput | null, project_id: string, conversation_id?: string) =>
    request<Schema['AnalysisDataset']>(
      versioned(id, version, 'copy'),
      'POST',
      { query, project_id: optionalProject(project_id), conversation_id },
    ),
  archive: (id: string) => request<void>(`${item(id)}/archive`, 'POST'),
  policy: (id: string, payload: CatalogPolicy) => request<CatalogDetail>(`${item(id)}/policy`, 'PUT', payload),
  updateMetadata: (id: string, payload: CatalogAssetUpdate) => request<CatalogDetail>(item(id), 'PATCH', payload),
  reorder: (id: string, payload: Schema['CatalogReorder']) => request<void>(`${item(id)}/order`, 'POST', payload),
  createGroup: (name: string) => request<CatalogGroup>(`${root()}/groups`, 'POST', { name }),
  renameGroup: (id: string, name: string) => request<CatalogGroup>(group(id), 'PATCH', { name }),
  deleteGroup: (id: string) => request<void>(group(id), 'DELETE'),
  inspectFile: (file: File) => {
    const form = new FormData()
    form.set('file', file)
    return multipartRequest<CatalogInspectResponse>(`${root()}/inspect`, form, '预检文件失败。')
  },
  inspect: (_id: string, file: File) => {
    const form = new FormData()
    form.set('file', file)
    return multipartRequest<CatalogInspectResponse>(`${root()}/inspect`, form, '预检文件失败。')
  },
  publish: (file: File, payload: CatalogPublish) => {
    const form = new FormData()
    form.set('file', file)
    form.set('metadata', JSON.stringify(payload))
    return multipartRequest<CatalogDetail>(`${root()}/publish`, form, '发布天文数据失败。')
  },
}

export async function previewCatalog(id: string, version: number, input: CatalogQueryInput): Promise<CatalogResult> {
  try {
    return await catalogsApi.query(id, version, input)
  } catch (error) {
    if (!input.statement || !(error instanceof ApiError)
      || !['catalog_statement_invalid', 'catalog_table_mismatch'].includes(error.code)) throw error
    const output = await catalogsApi.sql(input.statement)
    return {
      ...output, ordered: output.ordered ?? false, total_rows: output.total_rows ?? null,
      preview_limit: 50, returned_rows: output.rows.length, reference: { catalog_id: id, version }, limit_reached: false,
      query: { offset: 0, row_limit: 250000, page_size: 50, descending: false },
    } satisfies CatalogResult
  }
}
