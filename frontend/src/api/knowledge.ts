import { maxDocumentBytes } from '../documentLimits'
import { sessionFetch } from '../session-http'
import { ApiError, apiUrl, assertApiConfiguration, request } from './index'
import type { DocumentDetail, DocumentResult, DocumentUpload, DocumentVersion, KnowledgeDocument, KnowledgeOperation } from '../types'

const root = (project: string) => `/api/v1/projects/${project}`
export const knowledgeApi = {
  list: (project: string) => request<KnowledgeDocument[]>(`${root(project)}/documents`),
  detail: (project: string, document: string) => request<DocumentDetail>(`${root(project)}/documents/${document}`),
  operation: (project: string, id: string) => request<KnowledgeOperation>(`${root(project)}/knowledge/operations/${id}`),
  delete: (project: string, document: string, expected_revision: number) => request<void>(`${root(project)}/documents/${document}`, 'DELETE', { expected_revision, confirmed: true }),
}
export async function uploadDocument(project: string, file: File, options: DocumentUpload): Promise<DocumentResult> {
  assertApiConfiguration()
  if (!file.size || file.size > maxDocumentBytes) throw new ApiError('knowledge_file_size', '文件必须非空且不超过100 MiB。')
  const body = new FormData(); body.append('file', file); body.append('options', JSON.stringify(options))
  let response: Response
  try { response = await sessionFetch(apiUrl(`${root(project)}/documents`), { method: 'POST', body, cache: 'no-store' }) }
  catch { throw new ApiError('connection_lost', '上传连接断开。原文件可能已保存；先使用原请求编号核对，不要创建新的请求。') }
  const value = await response.json().catch(() => { throw new ApiError('knowledge_response_unconfirmed', '服务未返回可核对的JSON，请保留原请求编号读取状态。', response.status) })
  if (!response.ok && !(value?.operation?.id && value?.document?.id)) {
    let message = `文档上传失败（${response.status}）`, code = 'knowledge_upload_failed'
    message = value.error?.message || message; code = value.error?.code || code
    throw new ApiError(code, message, response.status)
  }
  return value as DocumentResult
}
export async function originalContent(project: string, document: string, version: DocumentVersion): Promise<Blob> {
  assertApiConfiguration()
  const response = await sessionFetch(apiUrl(`${root(project)}/documents/${document}/versions/${version.id}/content`), { cache: 'no-store' })
  if (!response.ok) {
    let message = '原文件不可用，请核对是否为仅元数据归档或原文已删除。'
    try { const value = await response.json(); message = value.error?.message || message } catch { /* Use safe fallback. */ }
    throw new ApiError('knowledge_original_unavailable', message, response.status)
  }
  if (!(response.headers.get('content-type') || '').startsWith(version.media_type)) throw new ApiError('knowledge_content_type', '返回类型与文件记录不符。')
  const buffer = await response.arrayBuffer()
  if (buffer.byteLength !== version.bytes || await fileHash(buffer) !== version.sha256) throw new ApiError('knowledge_content_corrupt', '原文件长度或哈希不符。')
  return new Blob([buffer], { type: version.media_type })
}
export async function fileHash(bytes: ArrayBuffer): Promise<string> {
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))).map(v => v.toString(16).padStart(2, '0')).join('')
}
