import { request } from './index'
import type {
  LiteratureImportConfirmRequest,
  LiteratureImportPreviewRequest,
  LiteratureImportPreviewResponse,
  LiteratureItem,
  LiteratureListResponse,
  LiteratureManualAddRequest,
  LiteratureSaveReceipt,
  LiteratureStatusResponse,
  LiteratureUpdateRequest,
  RunTrace,
} from '../types'

const prefix = '/api/v1/literature'

export interface LiteratureListParams {
  q?: string
  year?: number | null
  tag?: string
  page?: number
  pageSize?: number
}

export const literatureApi = {
  list(params: LiteratureListParams = {}): Promise<LiteratureListResponse> {
    const query = new URLSearchParams()
    if (params.q && params.q.trim()) query.set('q', params.q.trim())
    if (params.year != null && Number.isFinite(params.year)) query.set('year', String(params.year))
    if (params.tag && params.tag.trim()) query.set('tag', params.tag.trim())
    if (params.page && params.page > 1) query.set('page', String(params.page))
    if (params.pageSize) query.set('page_size', String(params.pageSize))
    const suffix = query.toString()
    return request<LiteratureListResponse>(`${prefix}/items${suffix ? `?${suffix}` : ''}`)
  },

  status(bibcodes: string[]): Promise<LiteratureStatusResponse> {
    const unique = Array.from(new Set(bibcodes.map(code => code.trim()).filter(Boolean))).slice(0, 50)
    if (!unique.length) {
      return Promise.resolve({ saved: {} })
    }
    return request<LiteratureStatusResponse>(
      `${prefix}/items/status?bibcodes=${encodeURIComponent(unique.join(','))}`,
    )
  },

  detail(itemId: string): Promise<LiteratureItem> {
    return request<LiteratureItem>(`${prefix}/items/${encodeURIComponent(itemId)}`)
  },

  add(payload: LiteratureManualAddRequest): Promise<LiteratureSaveReceipt> {
    return request<LiteratureSaveReceipt>(`${prefix}/items`, 'POST', payload)
  },

  previewImport(payload: LiteratureImportPreviewRequest): Promise<LiteratureImportPreviewResponse> {
    return request<LiteratureImportPreviewResponse>(`${prefix}/import/preview`, 'POST', payload)
  },

  confirmImport(payload: LiteratureImportConfirmRequest): Promise<LiteratureSaveReceipt> {
    return request<LiteratureSaveReceipt>(`${prefix}/import/confirm`, 'POST', payload)
  },

  update(itemId: string, payload: LiteratureUpdateRequest): Promise<LiteratureItem> {
    return request<LiteratureItem>(`${prefix}/items/${encodeURIComponent(itemId)}`, 'PATCH', payload)
  },

  remove(itemId: string, expectedRevision: number): Promise<void> {
    return request<void>(
      `${prefix}/items/${encodeURIComponent(itemId)}?expected_revision=${encodeURIComponent(String(expectedRevision))}`,
      'DELETE',
    )
  },

  turnTrace(conversationId: string, turnId: string): Promise<RunTrace> {
    return request<RunTrace>(
      `/api/v1/conversations/${encodeURIComponent(conversationId)}/turns/${encodeURIComponent(turnId)}/trace`,
    )
  },
}
