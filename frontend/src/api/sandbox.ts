import { request } from './index'
import type { WorkspaceScopeKind } from './workspace'

export type SandboxLanguage = 'python' | 'jupyter' | 'r' | 'c' | 'cpp' | 'fortran'

export interface SandboxEnvironmentStatus {
  name: string
  available: boolean
  version: string
  isolation: string
  reason: string
}

export interface SandboxCapabilitiesResponse {
  sandbox_ready: boolean
  image_id: string
  isolation: string
  environments: SandboxEnvironmentStatus[]
}

export interface SandboxOutputFile {
  path: string
  sha256: string
  size_bytes: number
  workspace_file_id?: string | null
  workspace_version?: number | null
}

export interface SandboxExecuteRequest {
  language: SandboxLanguage
  code: string
  entry_path?: string
  input_file_ids?: string[]
  save_outputs?: boolean
  run_id?: string
  step_id?: string
  parent_exec_id?: string
}

export interface SandboxExecuteResponse {
  exec_id: string
  attempt: number
  language: SandboxLanguage
  command: string
  cwd: string
  exit_code: number
  wall_ms: number
  peak_rss_kb: number
  stdout: string
  stderr: string
  versions: Record<string, string>
  image_id: string
  isolation: string
  outputs: SandboxOutputFile[]
  created_at: string
}

function basePath(scopeKind: WorkspaceScopeKind, scopeId: string): string {
  const segment = scopeKind === 'project' ? 'projects' : 'conversations'
  return `/api/v1/${segment}/${encodeURIComponent(scopeId)}/sandbox`
}

export const sandboxApi = {
  capabilities() {
    return request<SandboxCapabilitiesResponse>('/api/v1/sandbox/capabilities')
  },
  execute(scopeKind: WorkspaceScopeKind, scopeId: string, body: SandboxExecuteRequest) {
    return request<SandboxExecuteResponse>(`${basePath(scopeKind, scopeId)}/execute`, 'POST', body)
  },
  listRuns(scopeKind: WorkspaceScopeKind, scopeId: string) {
    return request<SandboxExecuteResponse[]>(`${basePath(scopeKind, scopeId)}/runs`)
  },
}
