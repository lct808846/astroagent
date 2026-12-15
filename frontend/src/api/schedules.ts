import { request } from './index'

export type ScheduleCadence = 'once' | 'daily' | 'weekly' | 'monthly'
export type ScheduleOutputTemplate = 'literature_digest' | 'catalog_monitor' | 'research_report'

export interface ScheduleBudget {
  max_steps: number
  max_tool_calls: number
  max_wall_seconds: number
}

export interface AgentScheduleItem {
  id: string
  project_id: string
  conversation_id?: string | null
  name: string
  enabled: boolean
  confirmed: boolean
  timezone: string
  cadence: ScheduleCadence
  hour: number
  minute: number
  weekday?: number | null
  day_of_month?: number | null
  end_at?: string | null
  sources: string[]
  query_spec: Record<string, unknown>
  constraints: string[]
  output_template: ScheduleOutputTemplate
  channels: string[]
  budget: ScheduleBudget
  next_run_at?: string | null
  last_run_id?: string | null
  last_report_version: number
  consecutive_failures: number
  last_error: string
  proposed_by_run_id?: string | null
  created_at: string
  updated_at: string
}

export interface AgentSchedulePreviewResponse {
  timezone: string
  next_runs_utc: string[]
  next_runs_local: string[]
  auto_actions: string[]
}

export interface AgentDeliveryItem {
  id: string
  schedule_id: string
  scheduled_for_utc: string
  run_id?: string | null
  report_version: number
  notification_key: string
  status: 'succeeded' | 'partial' | 'failed' | 'skipped'
  summary: string
  new_items_count: number
  verified_sources: string[]
  unavailable_sources: string[]
  report_path: string
  provenance_path: string
  bibtex_path: string
  diff_from_version: number
  diff_text: string
  coverage_start: string
  coverage_end: string
  created_at: string
}

export interface AgentScheduleCreatePayload {
  name: string
  cadence: ScheduleCadence
  timezone: string
  hour: number
  minute: number
  weekday?: number | null
  day_of_month?: number | null
  end_at?: string | null
  sources: string[]
  query_spec: Record<string, unknown>
  constraints: string[]
  output_template: ScheduleOutputTemplate
  channels: ('in_app' | 'browser' | 'email')[]
  enabled?: boolean
}

function base(projectId: string) {
  return `/api/v1/projects/${encodeURIComponent(projectId)}/schedules`
}

export const schedulesApi = {
  list(projectId: string) {
    return request<AgentScheduleItem[]>(base(projectId))
  },
  preview(projectId: string, body: {
    cadence: ScheduleCadence
    timezone: string
    hour: number
    minute: number
    weekday?: number | null
    day_of_month?: number | null
    end_at?: string | null
    sources: string[]
    output_template: ScheduleOutputTemplate
    constraints: string[]
  }) {
    return request<AgentSchedulePreviewResponse>(`${base(projectId)}/preview`, 'POST', body)
  },
  create(projectId: string, body: AgentScheduleCreatePayload) {
    return request<AgentScheduleItem>(base(projectId), 'POST', body)
  },
  confirm(projectId: string, scheduleId: string) {
    return request<AgentScheduleItem>(`${base(projectId)}/${encodeURIComponent(scheduleId)}/confirm`, 'POST')
  },
  pause(projectId: string, scheduleId: string) {
    return request<AgentScheduleItem>(`${base(projectId)}/${encodeURIComponent(scheduleId)}/pause`, 'POST')
  },
  resume(projectId: string, scheduleId: string) {
    return request<AgentScheduleItem>(`${base(projectId)}/${encodeURIComponent(scheduleId)}/resume`, 'POST')
  },
  runNow(projectId: string, scheduleId: string) {
    return request<AgentDeliveryItem>(`${base(projectId)}/${encodeURIComponent(scheduleId)}/run-now`, 'POST')
  },
  remove(projectId: string, scheduleId: string) {
    return request<void>(`${base(projectId)}/${encodeURIComponent(scheduleId)}`, 'DELETE')
  },
  deliveries(projectId: string, scheduleId: string) {
    return request<AgentDeliveryItem[]>(`${base(projectId)}/${encodeURIComponent(scheduleId)}/deliveries`)
  },
}
