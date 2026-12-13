import { resourceRoot } from './resourceScope'
import { sessionFetch } from '../session-http'
import { ApiError, apiUrl, assertApiConfiguration, request } from './index'
import type {
  AnalysisDataset,
  AnalysisRunRecord,
  AnalysisRunResponse,
  ProjectTablesPage,
  SendToPlotResponse,
  TableBackfillResponse,
  TableExploreExportRequest,
  TableExploreRequest,
  TableExploreResponse,
  TableImportGaiaRequest,
  TableImportVizierTurnRequest,
  TableInspectResponse,
  TablePreviewResponse,
  TableRetainRequest,
  VizierPreset,
  VizierQueryHttpRequest,
  VizierQueryHttpResponse,
} from '../types'

// Mirrors catalog_service.copy_to_project, including retained copies.
export function isCatalogCopy(dataset: AnalysisDataset): boolean {
  return dataset.source === 'derived' && Boolean(dataset.lineage?.origin?.copied_at)
}

export type TableOperatorName = 'stats' | 'filter_derive' | 'coordinates' | 'crossmatch' | 'fit'

const projectRoot = (projectId: string) => `${resourceRoot(projectId)}/tables`

async function parseError(response: Response, fallbackMessage: string): Promise<ApiError> {
  let code = 'table_request_failed'
  let message = fallbackMessage
  try {
    const body = (await response.json()) as { error?: { code?: string; message?: string } }
    if (body.error?.code) code = body.error.code
    if (body.error?.message) message = body.error.message
  } catch {
    // Use fallback message if body is not JSON.
  }
  return new ApiError(code, message, response.status)
}

export async function multipartRequest<T>(path: string, form: FormData, fallbackMessage: string): Promise<T> {
  assertApiConfiguration()
  let response: Response
  try {
    response = await sessionFetch(apiUrl(path), { method: 'POST', body: form, cache: 'no-store' })
  } catch {
    throw new ApiError('table_connection_lost', '请求连接断开，请检查服务后重试。')
  }
  if (!response.ok) throw await parseError(response, fallbackMessage)
  return response.json() as Promise<T>
}

export async function downloadBinary(path: string, defaultFilename: string, payload?: unknown): Promise<void> {
  assertApiConfiguration()
  let response: Response
  try {
    response = await sessionFetch(apiUrl(path), payload === undefined ? { cache: 'no-store' } : {
      cache: 'no-store', method: 'POST', body: JSON.stringify(payload),
      headers: { 'Content-Type': 'application/json' },
    })
  } catch {
    throw new ApiError('table_download_lost', '下载连接已断开，请重试。')
  }
  if (!response.ok) throw await parseError(response, '导出数据表失败。')
  const disposition = response.headers.get('content-disposition') || ''
  let filename = disposition.match(/filename="([^"]+)"/)?.[1] || defaultFilename
  const encodedFilename = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1]?.trim()
  if (encodedFilename) {
    try {
      filename = decodeURIComponent(encodedFilename)
    } catch {
      // Keep the fallback filename if the extended value is malformed.
    }
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const tablesApi = {
  vizierPresets: () => request<VizierPreset[]>('/api/v1/tables/vizier/presets'),
  vizierQuery: (payload: VizierQueryHttpRequest) =>
    request<VizierQueryHttpResponse>('/api/v1/tables/vizier/query', 'POST', payload),
  list: (
    projectId: string,
    options?: { conversationId?: string; savedOnly?: boolean; limit?: number; offset?: number },
  ) => {
    const params = new URLSearchParams()
    if (options?.conversationId) params.set('conversation_id', options.conversationId)
    if (options?.savedOnly) params.set('saved_only', 'true')
    if (options?.limit !== undefined) params.set('limit', String(options.limit))
    if (options?.offset) params.set('offset', String(options.offset))
    const qs = params.toString()
    return request<ProjectTablesPage>(`${projectRoot(projectId)}${qs ? `?${qs}` : ''}`)
  },
  runDetail: (projectId: string, runId: string) =>
    request<AnalysisRunRecord>(`${projectRoot(projectId)}/runs/${encodeURIComponent(runId)}`),
  retain: (projectId: string, datasetId: string, payload?: TableRetainRequest) =>
    request<AnalysisDataset>(
      `${projectRoot(projectId)}/${encodeURIComponent(datasetId)}/retain`,
      'POST',
      payload,
    ),
  backfillConversation: (projectId: string, conversationId: string) =>
    request<TableBackfillResponse>(`${projectRoot(projectId)}/backfill-conversation`, 'POST', {
      conversation_id: conversationId,
    }),
  inspect: (projectId: string, file: File) => {
    const form = new FormData()
    form.set('file', file)
    return multipartRequest<TableInspectResponse>(
      `${projectRoot(projectId)}/inspect`,
      form,
      '预检天文数据表失败。',
    )
  },
  upload: (
    projectId: string,
    file: File,
    options?: {
      name?: string
      hduIndex?: number | null
      selectedColumns?: string[] | null
      conversationId?: string
      clientRequestId?: string
    },
  ) => {
    const form = new FormData()
    form.set('file', file)
    if (options?.name) form.set('name', options.name)
    if (options?.conversationId) form.set('conversation_id', options.conversationId)
    if (options?.clientRequestId) form.set('client_request_id', options.clientRequestId)
    if (options?.hduIndex !== undefined && options.hduIndex !== null) {
      form.set('hdu_index', String(options.hduIndex))
    }
    if (options?.selectedColumns?.length) {
      form.set('selected_columns', JSON.stringify(options.selectedColumns))
    }
    return multipartRequest<AnalysisDataset>(
      `${projectRoot(projectId)}/upload`,
      form,
      '导入天文数据表失败。',
    )
  },
  importFromGaia: (projectId: string, payload: TableImportGaiaRequest) =>
    request<AnalysisDataset>(`${projectRoot(projectId)}/from-gaia`, 'POST', payload),
  importFromVizierTurn: (projectId: string, payload: TableImportVizierTurnRequest) =>
    request<AnalysisDataset>(`${projectRoot(projectId)}/from-vizier`, 'POST', payload),
  detail: (projectId: string, datasetId: string) =>
    request<AnalysisDataset>(`${projectRoot(projectId)}/${encodeURIComponent(datasetId)}`),
  preview: (projectId: string, datasetId: string, offset = 0, limit = 50) =>
    request<TablePreviewResponse>(
      `${projectRoot(projectId)}/${encodeURIComponent(datasetId)}/preview?offset=${offset}&limit=${limit}`,
    ),
  remove: (projectId: string, datasetId: string) =>
    request<void>(`${projectRoot(projectId)}/${encodeURIComponent(datasetId)}`, 'DELETE'),
  runOperator: (projectId: string, operator: TableOperatorName, payload: Record<string, unknown>, conversationId?: string) => {
    const suffix = conversationId ? '?conversation_id=' + encodeURIComponent(conversationId) : ''
    return request<AnalysisRunResponse>(projectRoot(projectId) + '/runs/' + operator + suffix, 'POST', payload)
  },
  sendToPlot: (projectId: string, datasetId: string, name?: string) =>
    request<SendToPlotResponse>(
      `${projectRoot(projectId)}/${encodeURIComponent(datasetId)}/send-to-plot`,
      'POST',
      name ? { name } : {},
    ),
  exportTable: (projectId: string, datasetId: string, format: 'csv' | 'ecsv' | 'fits') =>
    downloadBinary(
      `${projectRoot(projectId)}/${encodeURIComponent(datasetId)}/export?format=${format}`,
      `table.${format}`,
    ),
  exportBundle: (projectId: string, runId: string) =>
    downloadBinary(
      `${projectRoot(projectId)}/runs/${encodeURIComponent(runId)}/bundle`,
      `table-analysis-${runId.slice(0, 8)}.zip`,
    ),
  explore: (projectId: string, datasetId: string, payload: TableExploreRequest) =>
    request<TableExploreResponse>(
      `${projectRoot(projectId)}/${encodeURIComponent(datasetId)}/explore`,
      'POST',
      payload,
    ),
  exportExplore: (
    projectId: string,
    datasetId: string,
    payload: TableExploreExportRequest,
  ) => {
    const ext = payload.format === 'bundle' ? 'zip' : payload.format
    return downloadBinary(
      `${projectRoot(projectId)}/${encodeURIComponent(datasetId)}/explore/export`,
      `project-explore.${ext}`,
      payload,
    )
  },
}
