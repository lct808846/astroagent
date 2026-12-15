import { request } from './index'

export type WorkspaceScopeKind = 'project' | 'conversation'

export interface WorkspaceFileVersionInfo {
  id: string
  version: number
  base_version: number
  sha256: string
  size_bytes: number
  mime_type: string
  run_id?: string | null
  step_id?: string | null
  author_kind: 'user' | 'agent' | 'system'
  author_id?: string | null
  added_lines: number
  removed_lines: number
  summary: string
  created_at: string
}

export interface WorkspaceFileItem {
  id: string
  scope_kind: WorkspaceScopeKind
  scope_id: string
  path: string
  current_version: number
  sha256: string
  size_bytes: number
  mime_type: string
  read_only: boolean
  protected_kind: string
  author_kind: 'user' | 'agent' | 'system'
  run_id?: string | null
  step_id?: string | null
  updated_at: string
  created_at: string
}

export interface WorkspaceTreeResponse {
  scope_kind: WorkspaceScopeKind
  scope_id: string
  folders: string[]
  files: WorkspaceFileItem[]
}

export interface WorkspaceFileDetailResponse {
  file: WorkspaceFileItem
  version: number
  content: string
  binary: boolean
  total_lines: number
  start_line: number
  end_line: number
  truncated: boolean
  versions: WorkspaceFileVersionInfo[]
}

export interface WorkspaceFileDiffResponse {
  file_id: string
  path: string
  from_version: number
  to_version: number
  added_lines: number
  removed_lines: number
  diff_text: string
}

export interface WorkspaceSearchMatch {
  file_id: string
  path: string
  version: number
  line_number: number
  excerpt: string
}

export interface WorkspaceSearchResponse {
  query: string
  matches: WorkspaceSearchMatch[]
}

export interface WorkspaceCopyToProjectResponse {
  target_project_id: string
  copied_count: number
  copied_paths: string[]
}

function basePath(scopeKind: WorkspaceScopeKind, scopeId: string): string {
  const segment = scopeKind === 'project' ? 'projects' : 'conversations'
  return `/api/v1/${segment}/${encodeURIComponent(scopeId)}/workspace`
}

export const workspaceApi = {
  tree(scopeKind: WorkspaceScopeKind, scopeId: string) {
    return request<WorkspaceTreeResponse>(`${basePath(scopeKind, scopeId)}/tree`)
  },
  search(scopeKind: WorkspaceScopeKind, scopeId: string, q: string) {
    return request<WorkspaceSearchResponse>(`${basePath(scopeKind, scopeId)}/search?q=${encodeURIComponent(q)}`)
  },
  getFile(scopeKind: WorkspaceScopeKind, scopeId: string, fileId: string, version?: number) {
    const query = version ? `?version=${encodeURIComponent(String(version))}` : ''
    return request<WorkspaceFileDetailResponse>(`${basePath(scopeKind, scopeId)}/files/${encodeURIComponent(fileId)}${query}`)
  },
  writeFile(
    scopeKind: WorkspaceScopeKind,
    scopeId: string,
    body: {
      path: string
      content: string
      expected_version?: number
      summary?: string
      mime_type?: string
    },
  ) {
    return request<WorkspaceFileItem>(`${basePath(scopeKind, scopeId)}/files`, 'POST', body)
  },
  patchFile(
    scopeKind: WorkspaceScopeKind,
    scopeId: string,
    fileId: string,
    body: {
      expected_version: number
      old_text: string
      new_text: string
      summary?: string
    },
  ) {
    return request<WorkspaceFileItem>(
      `${basePath(scopeKind, scopeId)}/files/${encodeURIComponent(fileId)}/patch`,
      'POST',
      body,
    )
  },
  diffFile(scopeKind: WorkspaceScopeKind, scopeId: string, fileId: string, fromVersion: number, toVersion: number) {
    return request<WorkspaceFileDiffResponse>(
      `${basePath(scopeKind, scopeId)}/files/${encodeURIComponent(fileId)}/diff?from_version=${fromVersion}&to_version=${toVersion}`,
    )
  },
  restoreFile(
    scopeKind: WorkspaceScopeKind,
    scopeId: string,
    fileId: string,
    body: { target_version: number; expected_version?: number; summary?: string },
  ) {
    return request<WorkspaceFileItem>(
      `${basePath(scopeKind, scopeId)}/files/${encodeURIComponent(fileId)}/restore`,
      'POST',
      body,
    )
  },
  copyConversationToProject(conversationId: string, targetProjectId: string, fileIds: string[] = []) {
    return request<WorkspaceCopyToProjectResponse>(
      `/api/v1/conversations/${encodeURIComponent(conversationId)}/workspace/copy-to-project`,
      'POST',
      { target_project_id: targetProjectId, file_ids: fileIds },
    )
  },
}
