import { sessionFetch } from '../session-http'
import { ApiError, apiUrl, assertApiConfiguration, request } from './index'
import type {
  Comparison,
  MovePreviewResponse,
  Project,
  ProjectDeletePreview,
  ProjectDetail,
  ProjectExperimentsResponse,
  ProjectExportManifest,
  ProjectSummary,
  Rerun,
  RerunRequest,
  Snapshot,
} from '../types'

const prefix = '/api/v1/projects'
export const projectsApi = {
  list: (includeArchived = false) => request<Project[]>(includeArchived ? `${prefix}?include_archived=true` : prefix),
  archived: () => request<Project[]>(`${prefix}/archived`),
  create: (name: string, description = '', options?: { instructions?: string; memory_scope?: 'project_and_global' | 'project_only' }) =>
    request<Project>(prefix, 'POST', {
      name,
      description,
      ...(options?.instructions !== undefined ? { instructions: options.instructions } : {}),
      ...(options?.memory_scope ? { memory_scope: options.memory_scope } : {}),
    }),
  detail: (id: string) => request<ProjectDetail>(`${prefix}/${id}`),
  summary: (id: string) => request<ProjectSummary>(`${prefix}/${id}/summary`),
  memberships: () => request<Record<string, string>>(`${prefix}/memberships`),
  update: (
    p: Project,
    name: string,
    description: string,
    options?: { instructions?: string; memory_scope?: 'project_and_global' | 'project_only'; clear_instructions_review?: boolean },
  ) =>
    request<Project>(`${prefix}/${p.id}`, 'PATCH', {
      expected_revision: p.revision,
      name,
      description,
      ...(options?.instructions !== undefined ? { instructions: options.instructions } : {}),
      ...(options?.memory_scope ? { memory_scope: options.memory_scope } : {}),
      ...(options?.clear_instructions_review ? { clear_instructions_review: true } : {}),
    }),
  archiveProject: (p: Project) => request<Project>(`${prefix}/${p.id}/archive-project`, 'POST', { expected_revision: p.revision }),
  unarchiveProject: (p: Project) => request<Project>(`${prefix}/${p.id}/unarchive-project`, 'POST', { expected_revision: p.revision }),
  deletePreview: (id: string) => request<ProjectDeletePreview>(`${prefix}/${id}/delete-preview`),
  delete: (p: Project, expectedPreviewDigest?: string) =>
    request<void>(`${prefix}/${p.id}`, 'DELETE', {
      expected_revision: p.revision,
      confirm: true,
      ...(expectedPreviewDigest ? { expected_preview_digest: expectedPreviewDigest } : {}),
    }),
  exportManifest: (id: string, formatVersion = 6, knowledgeMode: 'metadata' | 'full' = 'metadata') =>
    request<ProjectExportManifest>(`${prefix}/${id}/export-manifest?format_version=${formatVersion}&knowledge_mode=${knowledgeMode}`),
  movePreview: (id: string, conversation: string, remove = false) =>
    request<MovePreviewResponse>(`${prefix}/${id}/conversations/${conversation}/move-preview`, 'POST', { remove }),
  move: (id: string, conversation: string, body: unknown, remove = false) => request<ProjectDetail>(`${prefix}/${id}/conversations/${conversation}`, remove ? 'DELETE' : 'PUT', body),
  experiments: (id: string) => request<ProjectExperimentsResponse>(`${prefix}/${id}/experiments`),
  listSnapshots: (id: string, limit?: number, offset = 0) => {
    const qs = limit !== undefined ? `?limit=${limit}&offset=${offset}` : ''
    return request<ProjectDetail['snapshots']>(`${prefix}/${id}/snapshots${qs}`)
  },
  listReruns: (id: string, limit?: number, offset = 0) => {
    const qs = limit !== undefined ? `?limit=${limit}&offset=${offset}` : ''
    return request<Rerun[]>(`${prefix}/${id}/reruns${qs}`)
  },
  save: (p: Project, conversation_id: string, turn_id: string, name: string, idempotency_key?: string) =>
    request<Snapshot>(`${prefix}/${p.id}/snapshots`, 'POST', {
      expected_revision: p.revision,
      conversation_id,
      turn_id,
      name,
      ...(idempotency_key ? { idempotency_key } : {}),
    }),
  snapshot: (id: string, snapshot: string) => request<Snapshot>(`${prefix}/${id}/snapshots/${snapshot}`),
  renameSnapshot: (p: Project, id: string, name: string) => request<Snapshot>(`${prefix}/${p.id}/snapshots/${id}`, 'PATCH', { expected_revision: p.revision, name }),
  deleteSnapshot: (p: Project, id: string) => request<void>(`${prefix}/${p.id}/snapshots/${id}`, 'DELETE', { expected_revision: p.revision }),
  compare: (id: string, left_id: string, right_id: string, match_identifiers: boolean) => request<Comparison>(`${prefix}/${id}/comparisons`, 'POST', { left_id, right_id, match_identifiers }),
  rerun: (id: string, snapshot: string, payload: RerunRequest) => request<Rerun>(`${prefix}/${id}/snapshots/${snapshot}/reruns`, 'POST', payload),
}

async function binaryRequest(path: string, body: BodyInit, media: string): Promise<Response> {
  assertApiConfiguration()
  let response: Response
  try { response = await sessionFetch(apiUrl(path), { method: 'POST', headers: { 'Content-Type': media }, body, cache: 'no-store' }) }
  catch { throw new ApiError('connection_lost', '连接已断开。先刷新项目列表核对状态，操作不会自动重试。') }
  if (!response.ok) {
    let message = `项目资料导出失败（${response.status}）`, code = 'project_archive_failed'
    try { const data = await response.json(); message = data.error?.message || message; code = data.error?.code || code } catch { /* Use safe text. */ }
    throw new ApiError(code, message, response.status)
  }
  return response
}
export async function exportProject(project: Project, format_version: 1 | 2 | 3 | 4 | 5 | 6 = 6, knowledge_mode: 'full' | 'metadata' = 'metadata', confirmed_include_originals = false): Promise<void> {
  const response = await binaryRequest(`${prefix}/${project.id}/archive`, JSON.stringify({ expected_revision: project.revision, format_version, knowledge_mode, confirmed_include_originals }), 'application/json')
  if (!(response.headers.get('content-type') || '').includes('application/zip')) throw new ApiError('invalid_archive_response', '服务没有返回项目资料包。')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a'); anchor.href = url; anchor.download = 'astroagent-project.zip'; anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
