import { request } from './index'
import type { SetupStatus } from '../types'

export const setupApi = {
  status: () => request<SetupStatus>('/api/v1/setup/status'),
  setAstronomyTransport: (transport: 'direct' | 'mcp') => request<SetupStatus>('/api/v1/setup/astronomy-transport', 'PUT', { transport }),
}
