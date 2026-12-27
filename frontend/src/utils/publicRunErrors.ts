// User-facing failure text must never be copied from model/tool diagnostics.
export function publicFailureLabel(code: string | null | undefined, action: string, bi: (zh: string, en: string) => string): string {
  const key = (code || '').toLowerCase()
  if (key === 'simbad_timeout' || key === 'simbad_unavailable') {
    return action === 'query_vizier'
      ? bi('目标名称解析暂时不可用，未取得数据。', 'Target name resolution unavailable; no data retrieved.')
      : bi('SIMBAD 暂时不可用，未取得数据。', 'SIMBAD temporarily unavailable; no data retrieved.')
  }
  if (key === 'skill_not_found') return bi('所选技能不可用。', 'Selected skill unavailable.')
  if (key === 'vizier_object_unresolved') return bi('未能解析目标坐标。', 'Target coordinates could not be resolved.')
  if (['policy_denied', 'forbidden', 'permission_denied', 'unauthorized'].includes(key)) return bi('当前操作未获授权。', 'Operation not authorized.')
  if (key.includes('rate_limit') || key.includes('quota')) return bi('服务请求暂时受限，请稍后重试。', 'Service temporarily rate-limited.')
  if (key.includes('timeout')) return bi('服务响应超时，未完成操作。', 'Service timed out.')
  if (key.includes('not_found')) return bi('未找到匹配结果。', 'No matching results.')
  if (['interrupted', 'generation_stopped', 'cancelled', 'lease_lost'].includes(key)) return bi('操作已中断。', 'Operation interrupted.')
  if (['validation_error', 'invalid_arguments', 'invalid_tool_arguments'].includes(key)) return bi('操作参数未通过校验。', 'Operation parameters were invalid.')
  if (/^(query_|search_|fetch_|explore_)/.test(action)) return bi('查询未完成，未取得数据。', 'Query did not complete; no data retrieved.')
  return bi('操作未完成，已保留可用结果。', 'Operation incomplete; available results retained.')
}
