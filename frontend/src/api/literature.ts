import { apiUrl, ApiError, assertApiConfiguration, request } from './index'
import { sessionFetch } from '../session-http'
import type {
  LiteratureAttachPdfResponse,
  LiteratureBatchConfirmRequest,
  LiteratureBatchPreviewRequest,
  LiteratureBatchPreviewResponse,
  LiteratureDigestEntryItem,
  LiteratureDigestRunDetail,
  LiteratureDigestRunsResponse,
  LiteratureDigestSaveEntryRequest,
  LiteratureExportRequest,
  LiteratureFetchArxivPdfRequest,
  LiteratureImportConfirmRequest,
  LiteratureImportPreviewRequest,
  LiteratureImportPreviewResponse,
  LiteratureItem,
  LiteratureKnowledgeLinksResponse,
  LiteratureListResponse,
  LiteratureManualAddRequest,
  LiteraturePushToPaperRequest,
  LiteraturePushToPaperResponse,
  LiteratureRelationSaveRequest,
  LiteratureRelationsResponse,
  LiteratureSaveReceipt,
  LiteratureStatusResponse,
  LiteratureSubscriptionCreateRequest,
  LiteratureSubscriptionItem,
  LiteratureSubscriptionsResponse,
  LiteratureSubscriptionUpdateRequest,
  LiteratureUpdateRequest,
  RunTrace,
  ZoteroCollectionsResponse,
  ZoteroConnectionPutRequest,
  ZoteroConnectionStatus,
  ZoteroSyncConfirmRequest,
  ZoteroSyncPreviewRequest,
  ZoteroSyncPreviewResponse,
} from '../types'

const prefix = '/api/v1/literature'

export interface LiteratureListParams {
  q?: string
  year?: number | null
  tag?: string
  page?: number
  subject?: string
  kind?: string
  fmt?: string
  pageSize?: number
}

async function parseErrorMessage(res: Response, fallback: string): Promise<string> {
  try {
    const data = await res.json()
    if (data?.error?.message) return String(data.error.message)
    if (typeof data?.detail === 'string') return data.detail
  } catch { /* ignore */ }
  return fallback
}

export const literatureApi = {
  list(params: LiteratureListParams = {}): Promise<LiteratureListResponse> {
    const query = new URLSearchParams()
    if (params.q && params.q.trim()) query.set('q', params.q.trim())
    if (params.year != null && Number.isFinite(params.year)) query.set('year', String(params.year))
    if (params.tag && params.tag.trim()) query.set('tag', params.tag.trim())
    for (const key of ['subject', 'kind', 'fmt'] as const) {
      const value = params[key]
      if (value) query.set(key, value)
    }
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

  async extractFileImport(file: File, signal?: AbortSignal): Promise<LiteratureImportPreviewResponse> {
    assertApiConfiguration()
    const form = new FormData()
    form.append('file', file)
    const res = await sessionFetch(apiUrl(`${prefix}/import/extract-file`), {
      method: 'POST',
      body: form,
      signal,
    })
    if (!res.ok) {
      throw new ApiError('literature_extract_failed', await parseErrorMessage(res, '识别上传的文献文件失败。'), res.status)
    }
    return (await res.json()) as LiteratureImportPreviewResponse
  },

  confirmImport(payload: LiteratureImportConfirmRequest): Promise<LiteratureSaveReceipt> {
    return request<LiteratureSaveReceipt>(`${prefix}/import/confirm`, 'POST', payload)
  },

  previewBatchImport(payload: LiteratureBatchPreviewRequest): Promise<LiteratureBatchPreviewResponse> {
    return request<LiteratureBatchPreviewResponse>(`${prefix}/import/batch/preview`, 'POST', payload)
  },

  confirmBatchImport(payload: LiteratureBatchConfirmRequest): Promise<LiteratureSaveReceipt> {
    return request<LiteratureSaveReceipt>(`${prefix}/import/batch/confirm`, 'POST', payload)
  },

  async exportFile(payload: LiteratureExportRequest): Promise<{ blob: Blob; filename: string }> {
    assertApiConfiguration()
    const res = await sessionFetch(apiUrl(`${prefix}/export`), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    if (!res.ok) {
      throw new ApiError('literature_export_failed', await parseErrorMessage(res, '导出文献失败。'), res.status)
    }
    const cd = res.headers.get('Content-Disposition') || ''
    const match = cd.match(/filename\*=UTF-8''([^;]+)|filename="([^"]+)"/i)
    const filename = match?.[1]
      ? decodeURIComponent(match[1])
      : match?.[2] || (payload.format === 'ris' ? 'siderfolio-literature.ris' : 'siderfolio-literature.bib')
    return { blob: await res.blob(), filename }
  },

  pushToPaper(payload: LiteraturePushToPaperRequest): Promise<LiteraturePushToPaperResponse> {
    return request<LiteraturePushToPaperResponse>(`${prefix}/push-to-paper`, 'POST', payload)
  },

  pushItemToPaper(itemId: string, payload: LiteraturePushToPaperRequest): Promise<LiteraturePushToPaperResponse> {
    return request<LiteraturePushToPaperResponse>(
      `${prefix}/items/${encodeURIComponent(itemId)}/push-to-paper`,
      'POST',
      payload,
    )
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

  // Zotero Read-Only Sync
  zoteroStatus(): Promise<ZoteroConnectionStatus> {
    return request<ZoteroConnectionStatus>(`${prefix}/zotero/status`)
  },

  connectZotero(payload: ZoteroConnectionPutRequest): Promise<ZoteroConnectionStatus> {
    return request<ZoteroConnectionStatus>(`${prefix}/zotero/connection`, 'PUT', payload)
  },

  disconnectZotero(): Promise<void> {
    return request<void>(`${prefix}/zotero/connection`, 'DELETE')
  },

  zoteroCollections(): Promise<ZoteroCollectionsResponse> {
    return request<ZoteroCollectionsResponse>(`${prefix}/zotero/collections`)
  },

  previewZoteroSync(payload: ZoteroSyncPreviewRequest): Promise<ZoteroSyncPreviewResponse> {
    return request<ZoteroSyncPreviewResponse>(`${prefix}/zotero/sync/preview`, 'POST', payload)
  },

  confirmZoteroSync(payload: ZoteroSyncConfirmRequest): Promise<LiteratureSaveReceipt> {
    return request<LiteratureSaveReceipt>(`${prefix}/zotero/sync/confirm`, 'POST', payload)
  },

  // ADS Citation & Reference Traversal
  relations(
    itemId: string,
    params: {
      kind?: 'citations' | 'references' | 'similar'
      start?: number
      rows?: number
      sort?: 'citation_count_desc' | 'date_desc' | 'relevance'
    } = {},
  ): Promise<LiteratureRelationsResponse> {
    const query = new URLSearchParams()
    if (params.kind) query.set('kind', params.kind)
    if (params.start != null) query.set('start', String(params.start))
    if (params.rows != null) query.set('rows', String(params.rows))
    if (params.sort) query.set('sort', params.sort)
    const suffix = query.toString()
    return request<LiteratureRelationsResponse>(
      `${prefix}/items/${encodeURIComponent(itemId)}/relations${suffix ? `?${suffix}` : ''}`,
    )
  },

  saveRelations(itemId: string, payload: LiteratureRelationSaveRequest): Promise<LiteratureSaveReceipt> {
    return request<LiteratureSaveReceipt>(
      `${prefix}/items/${encodeURIComponent(itemId)}/relations/save`,
      'POST',
      payload,
    )
  },

  // Literature <-> Project Knowledge Links
  knowledgeLinks(itemId: string): Promise<LiteratureKnowledgeLinksResponse> {
    return request<LiteratureKnowledgeLinksResponse>(
      `${prefix}/items/${encodeURIComponent(itemId)}/knowledge-links`,
    )
  },

  async attachLocalPdf(
    itemId: string,
    projectId: string,
    file: File,
    clientRequestId: string,
  ): Promise<LiteratureAttachPdfResponse> {
    assertApiConfiguration()
    const form = new FormData()
    form.append('file', file)
    form.append('project_id', projectId)
    form.append('client_request_id', clientRequestId)
    const res = await sessionFetch(apiUrl(`${prefix}/items/${encodeURIComponent(itemId)}/attach-pdf`), {
      method: 'POST',
      body: form,
    })
    if (!res.ok) {
      throw new ApiError('attach_pdf_failed', await parseErrorMessage(res, '上传 PDF 到项目知识库失败。'), res.status)
    }
    return (await res.json()) as LiteratureAttachPdfResponse
  },

  fetchArxivPdf(itemId: string, payload: LiteratureFetchArxivPdfRequest): Promise<LiteratureAttachPdfResponse> {
    return request<LiteratureAttachPdfResponse>(
      `${prefix}/items/${encodeURIComponent(itemId)}/fetch-arxiv-pdf`,
      'POST',
      payload,
    )
  },

  deleteKnowledgeLink(itemId: string, linkId: string): Promise<void> {
    return request<void>(
      `${prefix}/items/${encodeURIComponent(itemId)}/knowledge-links/${encodeURIComponent(linkId)}`,
      'DELETE',
    )
  },

  // Automated arXiv / ADS Subscriptions & Digests
  listSubscriptions(): Promise<LiteratureSubscriptionsResponse> {
    return request<LiteratureSubscriptionsResponse>(`${prefix}/subscriptions`)
  },

  createSubscription(payload: LiteratureSubscriptionCreateRequest): Promise<LiteratureSubscriptionItem> {
    return request<LiteratureSubscriptionItem>(`${prefix}/subscriptions`, 'POST', payload)
  },

  updateSubscription(
    subscriptionId: string,
    payload: LiteratureSubscriptionUpdateRequest,
  ): Promise<LiteratureSubscriptionItem> {
    return request<LiteratureSubscriptionItem>(
      `${prefix}/subscriptions/${encodeURIComponent(subscriptionId)}`,
      'PATCH',
      payload,
    )
  },

  deleteSubscription(subscriptionId: string): Promise<void> {
    return request<void>(`${prefix}/subscriptions/${encodeURIComponent(subscriptionId)}`, 'DELETE')
  },

  runSubscription(subscriptionId: string): Promise<LiteratureDigestRunDetail> {
    return request<LiteratureDigestRunDetail>(
      `${prefix}/subscriptions/${encodeURIComponent(subscriptionId)}/run`,
      'POST',
    )
  },

  listDigestRuns(subscriptionId?: string, limit = 30): Promise<LiteratureDigestRunsResponse> {
    const query = new URLSearchParams()
    if (subscriptionId) query.set('subscription_id', subscriptionId)
    if (limit) query.set('limit', String(limit))
    const suffix = query.toString()
    return request<LiteratureDigestRunsResponse>(`${prefix}/digests/runs${suffix ? `?${suffix}` : ''}`)
  },

  digestRunDetail(runId: string): Promise<LiteratureDigestRunDetail> {
    return request<LiteratureDigestRunDetail>(`${prefix}/digests/runs/${encodeURIComponent(runId)}`)
  },

  saveDigestEntry(entryId: string, payload: LiteratureDigestSaveEntryRequest): Promise<LiteratureSaveReceipt> {
    return request<LiteratureSaveReceipt>(
      `${prefix}/digests/entries/${encodeURIComponent(entryId)}/save`,
      'POST',
      payload,
    )
  },

  dismissDigestEntry(entryId: string, dismissed = true): Promise<LiteratureDigestEntryItem> {
    return request<LiteratureDigestEntryItem>(
      `${prefix}/digests/entries/${encodeURIComponent(entryId)}/dismiss?dismissed=${dismissed ? 'true' : 'false'}`,
      'POST',
    )
  },

  turnTrace(conversationId: string, turnId: string): Promise<RunTrace> {
    return request<RunTrace>(
      `/api/v1/conversations/${encodeURIComponent(conversationId)}/turns/${encodeURIComponent(turnId)}/trace`,
    )
  },
}
