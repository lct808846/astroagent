import { request } from './index'
import type {
  ManualMemoryCreateRequest,
  MemoryItem,
  MemoryPreferences,
  MemoryPreferencesUpdate,
  MemorySummaryOverview,
} from '../types'

export const memoryApi = {
  summary: () => request<MemorySummaryOverview>('/api/v1/memories/summary'),
  preferences: () => request<MemoryPreferences>('/api/v1/memories/preferences'),
  updatePreferences: (payload: MemoryPreferencesUpdate) =>
    request<MemoryPreferences>('/api/v1/memories/preferences', 'PUT', payload),
  create: (payload: ManualMemoryCreateRequest) =>
    request<MemoryItem>('/api/v1/memories', 'POST', payload),
  remove: (id: string, expectedRevision?: number) => {
    const qs = expectedRevision !== undefined ? `?expected_revision=${expectedRevision}` : ''
    return request<void>(`/api/v1/memories/${encodeURIComponent(id)}${qs}`, 'DELETE')
  },
}
