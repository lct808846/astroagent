import { bilingual as bi } from './stores/locale'
import type { ProjectSummary } from './types'

export function projectResources(summary: ProjectSummary | null) {
  const counts: Record<string, number> = summary?.counts || {}
  return [
    { icon: 'data', label: bi('文件工作区', 'Workspace'), count: counts.workspace_files, id: 'workspace' },
    { icon: 'clock', label: bi('定时研究', 'Schedules'), count: counts.schedules, id: 'schedules' },
    { icon: 'book', label: bi('知识库', 'Knowledge'), count: counts.documents, id: 'knowledge' },
    { icon: 'images', label: bi('图像', 'Images'), count: counts.images, id: 'images' },
    { icon: 'table', label: bi('数据表', 'Tables'), count: counts.saved_tables ?? counts.tables, id: 'tables' },
    { icon: 'plot', label: bi('绘图', 'Plots'), count: counts.plots, id: 'plot' },
    { icon: 'compute', label: bi('模拟任务', 'Simulations'), count: counts.compute_tasks, id: 'compute' },
    { icon: 'snapshot', label: bi('快照', 'Snapshots'), count: counts.snapshots, id: 'snapshots' },
    { icon: 'paper', label: bi('论文', 'Papers'), count: counts.papers, id: 'papers' },
  ] as const
}

export type ProjectResource = ReturnType<typeof projectResources>[number]['id']

export function resourceLink(projectId: string, resource: ProjectResource, item?: string) {
  return { name: 'project-resources', params: { projectId, resource }, query: { item } }
}
