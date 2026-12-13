import { resourceRoot } from './resourceScope'
import { identityUser } from '../identity-state'
import { apiUrl, download, request } from './index'
import type { components, paths } from '../types/generated'

export type ComputeTask = components['schemas']['ComputeTask']
export type ComputeList = components['schemas']['ComputeList']
export type ComputeStatus = components['schemas']['ComputeStatus']
export type ComputeDraft = components['schemas']['ComputeDraft']
export type ComputeConfirm = components['schemas']['ComputeConfirm']
export type ComputeCompareResponse = components['schemas']['ComputeCompareResponse']
export type ComputeResult =
  paths['/api/v1/projects/{project_id}/compute-tasks/{task_id}/result']['get']['responses'][200]['content']['application/json']
export type ComputeParameters = components['schemas']['SimulationParameters']
export type PlotKind = 'snapshot' | 'trajectory' | 'energy'

let handoff: { project: string; description: string; model?: string } | undefined
export function setComputeHandoff(project: string, description: string, model?: string) {
  handoff = { project, description: description.slice(0, 6000), model }
}
export function takeComputeHandoff(project: string) {
  if (handoff?.project !== project) return
  const value = handoff
  handoff = undefined
  return value
}

const base = (project: string) => `${resourceRoot(project)}/compute-tasks`
const path = (project: string, id: string) => `${base(project)}/${encodeURIComponent(id)}`

// Share only in-flight reads. Never keep a task or result beyond the request.
const details = new Map<string, Promise<ComputeTask>>()
function detailKey(project: string, id: string) {
  const user = identityUser.value
  return JSON.stringify([user?.id, user?.admin, user?.approval_status, project, id])
}
function taskDetail(project: string, id: string) {
  const key = detailKey(project, id)
  const pending = details.get(key)
  if (pending) return pending
  const read = request<ComputeTask>(path(project, id)).finally(() => {
    if (details.get(key) === read) details.delete(key)
  })
  details.set(key, read)
  return read
}
function afterTaskWrite<T>(project: string, id: string, write: Promise<T>) {
  const key = detailKey(project, id)
  details.delete(key)
  return write.finally(() => { details.delete(key) })
}

export const computeApi = {
  status: () => request<ComputeStatus>('/api/v1/compute/status'),
  list: (project: string) => request<ComputeList>(base(project)),
  create: (project: string, draft: ComputeDraft) => request<ComputeTask>(base(project), 'POST', draft),
  detail: taskDetail,
  confirm: (project: string, id: string, confirmation: ComputeConfirm) =>
    afterTaskWrite(project, id, request<ComputeTask>(`${path(project, id)}/confirm`, 'POST', confirmation)),
  cancel: (project: string, id: string) => afterTaskWrite(project, id, request<ComputeTask>(`${path(project, id)}/cancel`, 'POST')),
  copy: (project: string, id: string) => request<ComputeTask>(`${path(project, id)}/copy`, 'POST'),
  compare: (project: string, left_task_id: string, right_task_id: string) =>
    request<ComputeCompareResponse>(`${base(project)}/compare`, 'POST', { left_task_id, right_task_id }),
  saveToProject: (project: string, id: string, target_project_id: string, name?: string) =>
    request<ComputeTask>(`${path(project, id)}/save-to-project`, 'POST', { target_project_id, ...(name ? { name } : {}) }),
  remove: (project: string, id: string) => afterTaskWrite(project, id, request<void>(path(project, id), 'DELETE')),
  result: (project: string, id: string) => request<ComputeResult>(`${path(project, id)}/result`),
  plot: (project: string, id: string, kind: PlotKind, sample?: number) =>
    apiUrl(`${path(project, id)}/plots/${kind}${sample === undefined ? '' : `?sample=${sample}`}`),
  snapshots: (project: string, id: string) =>
    download(`${path(project, id)}/snapshots`, `astroagent-snapshots-${id}.csv`, 'text/csv'),
  download(project: string, id: string, plots: PlotKind[], snapshotIndex: number) {
    const query = new URLSearchParams()
    plots.forEach(plot => query.append('plots', plot))
    if (plots.includes('snapshot')) query.set('sample', String(snapshotIndex))
    return download(`${path(project, id)}/archive?${query}`, `astroagent-experiment-${id}.zip`)
  },
}
