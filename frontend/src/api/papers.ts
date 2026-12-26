import { apiUrl, ApiError, assertApiConfiguration } from './index'
import { sessionFetch } from '../session-http'

export type PaperRole = 'owner' | 'editor' | 'reviewer'
export type PaperInviteRole = 'editor' | 'reviewer'
export type PaperInvitationStatus = 'pending' | 'accepted' | 'declined' | 'revoked'
export type PaperFileKind = 'text' | 'binary'
export type PaperCompileStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'timeout'
export type PaperVersionReason = 'init' | 'import' | 'manual' | 'compile' | 'restore' | 'suggestion'
export type PaperCommentKind = 'comment' | 'suggestion'
export type PaperCommentStatus = 'open' | 'resolved' | 'accepted' | 'rejected'
export type PaperAnchorState = 'exact' | 'shifted' | 'detached'
export type PaperAiActionKind = 'rewrite_suggestion' | 'insert_snippet' | 'append_bibtex' | 'create_review_comment'
export type PaperAiLanguagePref = 'auto' | 'zh' | 'en_academic'
export type PaperAiEditPref = 'review_first' | 'direct_first'
export type PaperWorkbenchActionKind =
  | 'sync_bibtex'
  | 'insert_latex_draft'
  | 'attach_plot_figure'
  | 'post_review_note'
  | 'create_paper_from_research'

export interface PaperAiSelectionContext {
  file_path: string
  start_line: number
  end_line: number
  start_offset?: number | null
  end_offset?: number | null
  quote_text: string
  prefix_context?: string
  suffix_context?: string
}

export interface PaperAiAction {
  id: string
  kind: PaperAiActionKind
  title: string
  rationale: string
  file_path: string
  quote_text: string
  suggested_text: string
  snippet: string
  bibtex_entries: string
  comment_body: string
  start_line: number | null
  end_line: number | null
  applied: boolean
  applied_mode: string | null
}

export interface PaperAiToolTrace {
  tool: string
  label: string
  summary: string
  status: 'ok' | 'error'
}

export interface PaperAiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  model: string | null
  model_label: string | null
  model_usage?: { input_tokens?: number; output_tokens?: number; total_tokens?: number } | null
  created_at: string
  selection: PaperAiSelectionContext | null
  tool_traces: PaperAiToolTrace[]
  actions: PaperAiAction[]
}

export interface PaperAiThreadResponse {
  paper_id: string
  last_model: string | null
  updated_at: string | null
  messages: PaperAiMessage[]
}

export interface PaperAiChatRequest {
  message: string
  model?: string | null
  active_file_path?: string | null
  active_file_content?: string | null
  selection?: PaperAiSelectionContext | null
  language_pref?: PaperAiLanguagePref
  allow_external_search?: boolean
  edit_preference?: PaperAiEditPref
}

export interface PaperHandoffApplyRequest {
  action: 'sync_bibtex' | 'insert_latex_draft' | 'attach_plot_figure' | 'post_review_note'
  target_file: string
  bibtex_entries?: string
  latex_snippet?: string
  insert_mode?: 'append' | 'before_end_document' | 'review_suggestion'
  quote_text?: string
  comment_body?: string
  comment_kind?: PaperCommentKind
  plot_project_id?: string | null
  plot_run_id?: string | null
  plot_file_name?: 'figure.pdf' | 'figure.png'
  figure_target_path?: string
  figure_caption?: string
  figure_label?: string
  ai_action_id?: string | null
  ai_applied_mode?: string | null
}

export interface PaperHandoffApplyResponse {
  status: 'applied'
  paper_id: string
  paper_title: string
  action: string
  target_file: string
  message: string
  added_keys: string[]
  skipped_keys: string[]
  uploaded_figure_path: string | null
  comment_id: string | null
  tree_version: number | null
}

export interface PaperHandoffCreateRequest {
  title?: string
  description?: string
  template_key?: 'aa' | 'apj' | 'mnras' | 'raa' | 'zh_astro'
  project_id?: string | null
  latex_snippet?: string
  bibtex_entries?: string
  plot_project_id?: string | null
  plot_run_id?: string | null
  plot_file_name?: 'figure.pdf' | 'figure.png'
  figure_target_path?: string
  figure_caption?: string
  figure_label?: string
}

export interface PaperAiStreamHandlers {
  onStatus?: (status: { phase?: string; tool?: string | null; label?: string }) => void
  onToolTrace?: (trace: PaperAiToolTrace) => void
  onAction?: (action: PaperAiAction) => void
  onDelta?: (text: string) => void
  onReset?: () => void
  signal?: AbortSignal
}

export interface PaperTemplateInfo {
  key: string
  name: string
  name_en: string
  description: string
  description_en: string
  main_file: string
  engine: 'xelatex'
  badge: string
  files: string[]
}

export interface PaperMemberSummary {
  user_id: string
  email: string
  username: string
  avatar_url: string
  role: PaperRole
  can_download: boolean
  joined_at: string
}

export interface PaperInvitationSummary {
  id: string
  paper_id: string
  paper_title: string
  inviter_id: string
  inviter_name: string
  inviter_email: string
  invitee_id: string
  invitee_name: string
  invitee_email: string
  role: PaperInviteRole
  can_download: boolean
  status: PaperInvitationStatus
  message: string
  created_at: string
  responded_at: string | null
}

export interface PaperSummary {
  id: string
  title: string
  description: string
  owner_id: string
  owner_name: string
  owner_project_id: string | null
  template_key: string
  main_file: string
  compiler: 'xelatex'
  tree_version: number
  role: PaperRole
  can_download: boolean
  current_version_number: number
  last_successful_compile_id: string | null
  last_successful_version_number: number | null
  member_count: number
  open_comment_count: number
  created_at: string
  updated_at: string
}

export interface PaperFileEntry {
  id: string
  path: string
  kind: PaperFileKind
  mime_type: string
  size_bytes: number
  sha256: string
  is_main: boolean
  updated_at: string
  updated_by: string | null
}

export interface PaperFileContent {
  id: string
  paper_id: string
  path: string
  kind: PaperFileKind
  mime_type: string
  size_bytes: number
  sha256: string
  text_content: string | null
  yjs_seq: number
  tree_version: number
  updated_at: string
  updated_by: string | null
}

export interface PaperCompileDiagnostic {
  file: string
  line: number | null
  severity: 'error' | 'warning'
  code: string
  message: string
  detail: string
}

export interface PaperCompileJobSummary {
  id: string
  paper_id: string
  version_id: string
  version_number: number
  main_file: string
  engine: 'xelatex'
  status: PaperCompileStatus
  triggered_by: string
  triggered_by_name: string
  has_pdf: boolean
  has_synctex?: boolean
  pdf_size_bytes: number | null
  pdf_sha256: string | null
  error_summary: string
  diagnostics: PaperCompileDiagnostic[]
  duration_ms: number | null
  compiler_meta: Record<string, unknown>
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface PaperSynctexBox {
  page: number
  x_pt: number
  y_pt: number
  width_pt: number
  height_pt: number
  x_ratio: number
  y_ratio: number
  w_ratio: number
  h_ratio: number
}

export interface PaperSynctexForwardResponse {
  found: boolean
  file_path: string
  requested_line: number
  matched_line: number | null
  page: number | null
  boxes: PaperSynctexBox[]
}

export interface PaperSynctexInverseResponse {
  found: boolean
  page: number
  x_pt: number
  y_pt: number
  file_path: string | null
  line: number | null
  column: number | null
  match_precision: 'exact' | 'nearest' | null
}

export interface PaperCompileJobDetail extends PaperCompileJobSummary {
  log_text: string
}

export interface PaperVersionSummary {
  id: string
  paper_id: string
  version_number: number
  parent_version_id: string | null
  label: string
  reason: PaperVersionReason
  tree_version: number
  tree_sha256: string
  main_file: string
  created_by: string
  created_by_name: string
  file_count: number
  created_at: string
}

export interface PaperDetail {
  paper: PaperSummary
  files: PaperFileEntry[]
  members: PaperMemberSummary[]
  invitations: PaperInvitationSummary[]
  last_opened_file_path: string | null
  latest_compile: PaperCompileJobSummary | null
  last_successful_compile: PaperCompileJobSummary | null
  compiler_ready: boolean
  current_version: PaperVersionSummary | null
}

export interface PaperListResponse {
  papers: PaperSummary[]
  pending_invitations: PaperInvitationSummary[]
  templates: PaperTemplateInfo[]
  compiler_ready: boolean
}

export interface PaperImportInspectEntry {
  path: string
  kind: PaperFileKind
  size_bytes: number
  mime_type: string
  has_documentclass: boolean
  has_begin_document: boolean
  candidate_score: number
}

export interface PaperImportInspectResponse {
  suggested_title: string
  total_files: number
  total_bytes: number
  entries: PaperImportInspectEntry[]
  candidate_main_files: string[]
  recommended_main_file: string
  warnings: string[]
}

export interface PaperFileMutationResponse {
  paper: PaperSummary
  files: PaperFileEntry[]
  affected_file: PaperFileEntry | null
}

export interface PaperVersionFileDiff {
  path: string
  status: 'added' | 'removed' | 'modified' | 'unchanged'
  kind: PaperFileKind
  old_size_bytes: number | null
  new_size_bytes: number | null
  unified_diff: string
  old_text: string | null
  new_text: string | null
}

export interface PaperVersionDiffResponse {
  from_version: PaperVersionSummary
  to_version: PaperVersionSummary
  files: PaperVersionFileDiff[]
}

export interface PaperCommentReply {
  id: string
  comment_id: string
  author_id: string
  author_name: string
  author_email: string
  author_avatar_url: string
  body: string
  created_at: string
}

export interface PaperCommentItem {
  id: string
  paper_id: string
  file_id: string | null
  file_path: string
  kind: PaperCommentKind
  status: PaperCommentStatus
  author_id: string
  author_name: string
  author_email: string
  author_avatar_url: string
  base_version_id: string
  base_version_number: number
  start_offset: number
  end_offset: number
  start_line: number
  end_line: number
  quote_text: string
  prefix_context: string
  suffix_context: string
  anchor_state: PaperAnchorState
  resolved_start_offset: number | null
  resolved_end_offset: number | null
  resolved_start_line: number | null
  resolved_end_line: number | null
  body: string
  suggested_text: string | null
  resolved_by: string | null
  resolved_by_name: string | null
  resolved_at: string | null
  applied_version_id: string | null
  applied_version_number: number | null
  replies: PaperCommentReply[]
  created_at: string
  updated_at: string
}

export interface PaperCommentHistoryAnchor {
  comment_id: string
  file_path: string
  base_version_id: string
  base_version_number: number
  start_line: number
  end_line: number
  quote_text: string
  surrounding_excerpt: string
  excerpt_start_line: number
  excerpt_end_line: number
}

export interface PaperTreeConflict {
  kind: 'tree_version_conflict'
  expected_tree_version: number
  current_tree_version: number
  files: PaperFileEntry[]
}

export interface PaperSuggestionConflict {
  kind: 'suggestion_anchor_conflict'
  comment_id: string
  file_path: string
  base_version_number: number
  quote_text: string
  suggested_text: string
  current_excerpt: string
  current_start_line?: number
  current_end_line?: number
  reason: string
}

export class PaperApiError extends ApiError {
  constructor(
    code: string,
    message: string,
    status = 0,
    public conflict?: PaperTreeConflict | PaperSuggestionConflict | Record<string, unknown>,
  ) {
    super(code, message, status)
  }
}

async function paperRequest<T>(path: string, method = 'GET', payload?: unknown): Promise<T> {
  assertApiConfiguration()
  let response: Response
  try {
    response = await sessionFetch(apiUrl(path), {
      method,
      headers: payload === undefined ? {} : { 'Content-Type': 'application/json' },
      body: payload === undefined ? undefined : JSON.stringify(payload),
      cache: 'no-store',
    })
  } catch {
    throw new PaperApiError('connection_lost', '网络连接中断，请稍后重试。', 0)
  }
  if (!response.ok) {
    let body: {
      error?: { code?: string; message?: string }
      conflict?: PaperTreeConflict | PaperSuggestionConflict
    } = {}
    try {
      body = await response.json()
    } catch {
      /* ignore non-json */
    }
    throw new PaperApiError(
      body.error?.code || 'paper_request_failed',
      body.error?.message || `服务暂不可用（${response.status}）`,
      response.status,
      body.conflict,
    )
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

async function paperUpload<T>(path: string, formData: FormData): Promise<T> {
  assertApiConfiguration()
  let response: Response
  try {
    response = await sessionFetch(apiUrl(path), {
      method: 'POST',
      body: formData,
      cache: 'no-store',
    })
  } catch {
    throw new PaperApiError('connection_lost', '上传连接中断，请检查网络后重试。', 0)
  }
  if (!response.ok) {
    let body: {
      error?: { code?: string; message?: string }
      conflict?: PaperTreeConflict | PaperSuggestionConflict
    } = {}
    try {
      body = await response.json()
    } catch {
      /* ignore */
    }
    throw new PaperApiError(
      body.error?.code || 'paper_upload_failed',
      body.error?.message || `上传失败（${response.status}）`,
      response.status,
      body.conflict,
    )
  }
  return response.json() as Promise<T>
}

async function paperBlob(path: string): Promise<{ blob: Blob; filename: string; versionNumber: number | null }> {
  assertApiConfiguration()
  let response: Response
  try {
    response = await sessionFetch(apiUrl(path), { method: 'GET', cache: 'no-store' })
  } catch {
    throw new PaperApiError('connection_lost', '下载或预览连接中断，请稍后重试。', 0)
  }
  if (!response.ok) {
    let body: { error?: { code?: string; message?: string } } = {}
    try {
      body = await response.json()
    } catch {
      /* ignore */
    }
    throw new PaperApiError(
      body.error?.code || 'paper_download_failed',
      body.error?.message || `文件获取失败（${response.status}）`,
      response.status,
    )
  }
  const cd = response.headers.get('content-disposition') || ''
  let filename = 'download'
  const utf8Match = cd.match(/filename\*=UTF-8''([^;\r\n]+)/i)
  if (utf8Match?.[1]) {
    try {
      filename = decodeURIComponent(utf8Match[1])
    } catch {
      filename = utf8Match[1]
    }
  } else {
    const basicMatch = cd.match(/filename="([^"]+)"/i)
    if (basicMatch?.[1]) filename = basicMatch[1]
  }
  const verHeader = response.headers.get('x-paper-version-number')
  const versionNumber = verHeader ? Number(verHeader) : null
  const blob = await response.blob()
  return { blob, filename, versionNumber: Number.isFinite(versionNumber) ? versionNumber : null }
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1500)
}

export function buildPaperWsUrl(paperId: string): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${protocol}//${window.location.host}/api/v1/papers/${encodeURIComponent(paperId)}/ws`
}

export const papersApi = {
  list(params?: { project_id?: string; scope?: 'all' | 'owned' | 'shared' }) {
    const query = new URLSearchParams()
    if (params?.project_id) query.set('project_id', params.project_id)
    if (params?.scope && params.scope !== 'all') query.set('scope', params.scope)
    const qs = query.toString()
    return paperRequest<PaperListResponse>(`/api/v1/papers${qs ? `?${qs}` : ''}`)
  },

  createFromTemplate(payload: {
    title: string
    description?: string
    template_key: string
    project_id?: string | null
  }) {
    return paperRequest<PaperDetail>('/api/v1/papers/from-template', 'POST', {
      title: payload.title,
      description: payload.description ?? '',
      template_key: payload.template_key,
      project_id: payload.project_id || null,
    })
  },

  inspectZip(file: File) {
    const fd = new FormData()
    fd.append('file', file, file.name)
    return paperUpload<PaperImportInspectResponse>('/api/v1/papers/import/inspect', fd)
  },

  importZip(payload: {
    file: File
    title: string
    description?: string
    main_file: string
    project_id?: string | null
  }) {
    const fd = new FormData()
    fd.append('file', payload.file, payload.file.name)
    fd.append('title', payload.title)
    fd.append('description', payload.description ?? '')
    fd.append('main_file', payload.main_file)
    if (payload.project_id) fd.append('project_id', payload.project_id)
    return paperUpload<PaperDetail>('/api/v1/papers/import', fd)
  },

  detail(paperId: string) {
    return paperRequest<PaperDetail>(`/api/v1/papers/${paperId}`)
  },

  update(
    paperId: string,
    payload: { title?: string; description?: string; main_file?: string; expected_tree_version?: number },
  ) {
    return paperRequest<PaperSummary>(`/api/v1/papers/${paperId}`, 'PATCH', payload)
  },

  deletePaper(paperId: string) {
    return paperRequest<void>(`/api/v1/papers/${paperId}`, 'DELETE')
  },

  updateUserState(paperId: string, lastFilePath: string) {
    return paperRequest<void>(`/api/v1/papers/${paperId}/state`, 'PUT', {
      last_file_path: lastFilePath,
    })
  },

  getFile(paperId: string, fileId: string) {
    return paperRequest<PaperFileContent>(`/api/v1/papers/${paperId}/files/${fileId}`)
  },

  getFileRawBlob(paperId: string, fileId: string) {
    return paperBlob(`/api/v1/papers/${paperId}/files/${fileId}/raw`)
  },

  createFile(paperId: string, payload: { path: string; content?: string; expected_tree_version: number }) {
    return paperRequest<PaperFileMutationResponse>(`/api/v1/papers/${paperId}/files`, 'POST', {
      path: payload.path,
      content: payload.content ?? '',
      expected_tree_version: payload.expected_tree_version,
    })
  },

  uploadFile(paperId: string, payload: { file: File; path: string; expected_tree_version: number }) {
    const fd = new FormData()
    fd.append('file', payload.file, payload.file.name)
    fd.append('path', payload.path)
    fd.append('expected_tree_version', String(payload.expected_tree_version))
    return paperUpload<PaperFileMutationResponse>(`/api/v1/papers/${paperId}/files/upload`, fd)
  },

  saveFile(paperId: string, fileId: string, content: string) {
    return paperRequest<PaperFileContent>(`/api/v1/papers/${paperId}/files/${fileId}`, 'PUT', {
      content,
    })
  },

  renameFile(paperId: string, fileId: string, payload: { new_path: string; expected_tree_version: number }) {
    return paperRequest<PaperFileMutationResponse>(
      `/api/v1/papers/${paperId}/files/${fileId}/rename`,
      'PATCH',
      payload,
    )
  },

  deleteFile(paperId: string, fileId: string, expectedTreeVersion: number) {
    return paperRequest<PaperFileMutationResponse>(
      `/api/v1/papers/${paperId}/files/${fileId}/delete`,
      'POST',
      { expected_tree_version: expectedTreeVersion },
    )
  },

  invite(
    paperId: string,
    payload: { account: string; role: PaperInviteRole; can_download: boolean; message?: string },
  ) {
    return paperRequest<PaperInvitationSummary>(`/api/v1/papers/${paperId}/invitations`, 'POST', {
      account: payload.account,
      role: payload.role,
      can_download: payload.can_download,
      message: payload.message ?? '',
    })
  },

  revokeInvitation(paperId: string, invitationId: string) {
    return paperRequest<void>(`/api/v1/papers/${paperId}/invitations/${invitationId}`, 'DELETE')
  },

  directoryUsers(q = '') {
    const query = q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ''
    return paperRequest<{ items: { user_id: string; username: string; email: string }[] }>(
      `/api/v1/papers/directory/users${query}`,
    )
  },

  acceptInvitation(invitationId: string) {
    return paperRequest<PaperInvitationSummary>(
      `/api/v1/papers/invitations/${invitationId}/accept`,
      'POST',
    )
  },

  declineInvitation(invitationId: string) {
    return paperRequest<PaperInvitationSummary>(
      `/api/v1/papers/invitations/${invitationId}/decline`,
      'POST',
    )
  },

  updateMember(
    paperId: string,
    memberUserId: string,
    payload: { role?: PaperInviteRole; can_download?: boolean },
  ) {
    return paperRequest<PaperMemberSummary>(
      `/api/v1/papers/${paperId}/members/${encodeURIComponent(memberUserId)}`,
      'PATCH',
      payload,
    )
  },

  revokeMember(paperId: string, memberUserId: string) {
    return paperRequest<void>(
      `/api/v1/papers/${paperId}/members/${encodeURIComponent(memberUserId)}`,
      'DELETE',
    )
  },

  listVersions(paperId: string) {
    return paperRequest<PaperVersionSummary[]>(`/api/v1/papers/${paperId}/versions`)
  },

  createVersion(paperId: string, label = '') {
    return paperRequest<PaperVersionSummary>(`/api/v1/papers/${paperId}/versions`, 'POST', {
      label,
    })
  },

  diffVersions(paperId: string, fromVersionId: string, toVersionId?: string | null) {
    const q = new URLSearchParams({ from_version_id: fromVersionId })
    if (toVersionId) q.set('to_version_id', toVersionId)
    return paperRequest<PaperVersionDiffResponse>(`/api/v1/papers/${paperId}/versions/diff?${q}`)
  },

  restoreVersion(
    paperId: string,
    versionId: string,
    payload?: { label?: string; expected_tree_version?: number },
  ) {
    return paperRequest<PaperVersionSummary>(
      `/api/v1/papers/${paperId}/versions/${versionId}/restore`,
      'POST',
      payload ?? {},
    )
  },

  listComments(paperId: string) {
    return paperRequest<PaperCommentItem[]>(`/api/v1/papers/${paperId}/comments`)
  },

  createComment(
    paperId: string,
    payload: {
      file_path: string
      kind: PaperCommentKind
      start_offset: number
      end_offset: number
      start_line: number
      end_line: number
      quote_text: string
      prefix_context?: string
      suffix_context?: string
      body?: string
      suggested_text?: string | null
    },
  ) {
    return paperRequest<PaperCommentItem>(`/api/v1/papers/${paperId}/comments`, 'POST', payload)
  },

  replyComment(paperId: string, commentId: string, body: string) {
    return paperRequest<PaperCommentItem>(
      `/api/v1/papers/${paperId}/comments/${commentId}/replies`,
      'POST',
      { body },
    )
  },

  resolveComment(paperId: string, commentId: string, resolved: boolean) {
    return paperRequest<PaperCommentItem>(
      `/api/v1/papers/${paperId}/comments/${commentId}/resolve`,
      'POST',
      { resolved },
    )
  },

  commentHistoryAnchor(paperId: string, commentId: string) {
    return paperRequest<PaperCommentHistoryAnchor>(
      `/api/v1/papers/${paperId}/comments/${commentId}/history-anchor`,
    )
  },

  decideSuggestion(
    paperId: string,
    commentId: string,
    payload: {
      decision: 'accept' | 'reject'
      force_replace?: boolean
      manual_start_offset?: number
      manual_end_offset?: number
    },
  ) {
    return paperRequest<PaperCommentItem>(
      `/api/v1/papers/${paperId}/comments/${commentId}/decision`,
      'POST',
      payload,
    )
  },

  listCompiles(paperId: string) {
    return paperRequest<PaperCompileJobSummary[]>(`/api/v1/papers/${paperId}/compiles`)
  },

  triggerCompile(paperId: string, payload?: { main_file?: string; timeout_seconds?: number }) {
    return paperRequest<PaperCompileJobSummary>(
      `/api/v1/papers/${paperId}/compiles`,
      'POST',
      payload ?? {},
    )
  },

  compileDetail(paperId: string, jobId: string) {
    return paperRequest<PaperCompileJobDetail>(`/api/v1/papers/${paperId}/compiles/${jobId}`)
  },

  synctexForward(paperId: string, jobId: string, params: { file: string; line: number; column?: number }) {
    const q = new URLSearchParams({
      file: params.file,
      line: String(params.line),
      column: String(params.column ?? 0),
    })
    return paperRequest<PaperSynctexForwardResponse>(
      `/api/v1/papers/${paperId}/compiles/${jobId}/synctex/forward?${q}`,
    )
  },

  synctexInverse(paperId: string, jobId: string, params: { page: number; x: number; y: number }) {
    const q = new URLSearchParams({
      page: String(params.page),
      x: params.x.toFixed(2),
      y: params.y.toFixed(2),
    })
    return paperRequest<PaperSynctexInverseResponse>(
      `/api/v1/papers/${paperId}/compiles/${jobId}/synctex/inverse?${q}`,
    )
  },

  previewPdfBlob(paperId: string, jobId: string) {
    return paperBlob(`/api/v1/papers/${paperId}/compiles/${jobId}/pdf`)
  },

  downloadPdfBlob(paperId: string, jobId: string) {
    return paperBlob(`/api/v1/papers/${paperId}/compiles/${jobId}/download`)
  },

  downloadSourceZipBlob(paperId: string, versionId?: string) {
    const qs = versionId ? `?version_id=${encodeURIComponent(versionId)}` : ''
    return paperBlob(`/api/v1/papers/${paperId}/download/source${qs}`)
  },

  getAiThread(paperId: string) {
    return paperRequest<PaperAiThreadResponse>(`/api/v1/papers/${paperId}/ai/thread`)
  },

  clearAiThread(paperId: string) {
    return paperRequest<PaperAiThreadResponse>(`/api/v1/papers/${paperId}/ai/thread`, 'DELETE')
  },

  async streamAiTurn(
    paperId: string,
    payload: PaperAiChatRequest,
    handlers: PaperAiStreamHandlers = {},
  ): Promise<{ user_message: PaperAiMessage; assistant_message: PaperAiMessage; thread: PaperAiThreadResponse }> {
    assertApiConfiguration()
    let response: Response
    try {
      response = await sessionFetch(apiUrl(`/api/v1/papers/${paperId}/ai/stream`), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
        },
        body: JSON.stringify(payload),
        cache: 'no-store',
        signal: handlers.signal,
      })
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        throw new ApiError('aborted', '已取消本次生成。')
      }
      throw new ApiError('connection_lost', '论文 AI 助手连接已断开，请重试。')
    }
    if (!response.ok) {
      let body: { error?: { code?: string; message?: string } } = {}
      try { body = await response.json() } catch { /* plain text */ }
      throw new ApiError(
        body.error?.code || 'paper_ai_failed',
        body.error?.message || `论文 AI 助手暂不可用（${response.status}）`,
        response.status,
      )
    }
    if (!response.body) {
      throw new ApiError('paper_ai_empty', '未收到论文 AI 助手响应流。')
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''
    let donePayload: {
      user_message: PaperAiMessage
      assistant_message: PaperAiMessage
      thread: PaperAiThreadResponse
    } | null = null
    let streamError: ApiError | null = null

    const processFrame = (rawFrame: string) => {
      const lines = rawFrame.split(/\r?\n/)
      let eventName = 'message'
      const dataLines: string[] = []
      for (const line of lines) {
        if (!line || line.startsWith(':')) continue
        if (line.startsWith('event:')) eventName = line.slice(6).trim()
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).replace(/^ /, ''))
      }
      if (!dataLines.length) return
      let parsed: Record<string, unknown>
      try { parsed = JSON.parse(dataLines.join('\n')) as Record<string, unknown> } catch { return }
      if (eventName === 'delta') {
        const text = typeof parsed.text === 'string' ? parsed.text : ''
        if (text) handlers.onDelta?.(text)
      } else if (eventName === 'status') {
        handlers.onStatus?.({
          phase: typeof parsed.phase === 'string' ? parsed.phase : undefined,
          tool: typeof parsed.tool === 'string' ? parsed.tool : null,
          label: typeof parsed.label === 'string' ? parsed.label : undefined,
        })
      } else if (eventName === 'tool_trace') {
        handlers.onToolTrace?.(parsed as unknown as PaperAiToolTrace)
      } else if (eventName === 'action') {
        handlers.onAction?.(parsed as unknown as PaperAiAction)
      } else if (eventName === 'reset') {
        handlers.onReset?.()
      } else if (eventName === 'done') {
        donePayload = parsed as unknown as {
          user_message: PaperAiMessage
          assistant_message: PaperAiMessage
          thread: PaperAiThreadResponse
        }
      } else if (eventName === 'error') {
        const errObj = (parsed.error || {}) as { code?: string; message?: string }
        const status = typeof parsed.status === 'number' ? parsed.status : 502
        streamError = new ApiError(
          errObj.code || 'paper_ai_failed',
          errObj.message || '论文 AI 助手未能完成本次回复。',
          status,
        )
      }
    }

    try {
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        let sepIndex = buffer.indexOf('\n\n')
        while (sepIndex !== -1) {
          const frame = buffer.slice(0, sepIndex)
          buffer = buffer.slice(sepIndex + 2)
          if (frame.trim()) processFrame(frame)
          sepIndex = buffer.indexOf('\n\n')
        }
      }
      buffer += decoder.decode()
      if (buffer.trim()) processFrame(buffer)
    } finally {
      reader.releaseLock()
    }

    if (streamError) throw streamError
    if (!donePayload) throw new ApiError('paper_ai_incomplete', '流式回复提前中断，请重试。')
    return donePayload
  },

  applyHandoff(paperId: string, payload: PaperHandoffApplyRequest) {
    return paperRequest<PaperHandoffApplyResponse>(
      `/api/v1/papers/${paperId}/handoff/apply`,
      'POST',
      payload,
    )
  },

  createFromResearch(payload: PaperHandoffCreateRequest) {
    return paperRequest<PaperDetail>('/api/v1/papers/handoff/create-from-research', 'POST', payload)
  },
}
