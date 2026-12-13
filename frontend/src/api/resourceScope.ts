// UI selection only. Account requests never send a placeholder project ID.
export const ACCOUNT_SCOPE = 'account'

export function optionalProject(scope?: string | null) {
  return !scope || scope === ACCOUNT_SCOPE ? null : scope
}

export function resourceRoot(scope?: string | null) {
  const project = optionalProject(scope)
  return project ? `/api/v1/projects/${encodeURIComponent(project)}` : '/api/v1/account'
}
