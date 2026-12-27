import type { components } from '../types/generated'
import { ApiError, apiUrl, assertApiConfiguration, request } from './index'
import { sessionFetch } from '../session-http'
import type {
  AgentApprovalDecisionRequest,
  AgentApprovalDecisionResponse,
  AgentEvent,
  AgentRunArtifact,
  AgentRunControlRequest,
  AgentRunControlResponse,
  AgentRunCreateRequest,
  AgentRunSnapshot,
  AgentRunSummary,
  ConversationTimelineResponse,
} from '../types'

export interface RunStreamHandlers {
  onEvent: (event: AgentEvent) => void
  onSync?: (info: { run_id: string; last_seq: number; state: string; terminal: boolean }) => void
  onResyncRequired?: () => void
}

export const runsApi = {
  create(conversationId: string, body: AgentRunCreateRequest): Promise<AgentRunSnapshot> {
    return request<AgentRunSnapshot>(`/api/v1/conversations/${conversationId}/runs`, 'POST', body)
  },

  browserReceipt(runId: string, body: components['schemas']['BrowserReceipt']) {
    return request<{ accepted: boolean }>(`/api/v1/runs/${runId}/browser-receipts`, 'POST', body)
  },

  timeline(conversationId: string): Promise<ConversationTimelineResponse> {
    return request<ConversationTimelineResponse>(`/api/v1/conversations/${conversationId}/timeline`)
  },

  list(params?: {
    conversation_id?: string
    project_id?: string
    state?: string
    limit?: number
  }): Promise<AgentRunSummary[]> {
    const query = new URLSearchParams()
    if (params?.conversation_id) query.set('conversation_id', params.conversation_id)
    if (params?.project_id) query.set('project_id', params.project_id)
    if (params?.state) query.set('state', params.state)
    if (params?.limit) query.set('limit', String(params.limit))
    const suffix = query.toString()
    return request<AgentRunSummary[]>(`/api/v1/runs${suffix ? '?' + suffix : ''}`)
  },

  get(runId: string): Promise<AgentRunSnapshot> {
    return request<AgentRunSnapshot>(`/api/v1/runs/${runId}`)
  },

  control(runId: string, body: AgentRunControlRequest): Promise<AgentRunControlResponse> {
    return request<AgentRunControlResponse>(`/api/v1/runs/${runId}/controls`, 'POST', body)
  },

  decideApproval(
    runId: string,
    approvalId: string,
    body: AgentApprovalDecisionRequest,
  ): Promise<AgentApprovalDecisionResponse> {
    return request<AgentApprovalDecisionResponse>(
      `/api/v1/runs/${runId}/approvals/${approvalId}`,
      'POST',
      body,
    )
  },

  artifacts(runId: string): Promise<AgentRunArtifact[]> {
    return request<AgentRunArtifact[]>(`/api/v1/runs/${runId}/artifacts`)
  },

  async subscribeEvents(
    runId: string,
    afterSeq: number,
    handlers: RunStreamHandlers,
    signal?: AbortSignal,
  ): Promise<void> {
    assertApiConfiguration()
    const path = `/api/v1/runs/${runId}/events?after=${Math.max(0, Math.floor(afterSeq))}`
    let response: Response
    try {
      response = await sessionFetch(apiUrl(path), {
        method: 'GET',
        headers: { Accept: 'text/event-stream' },
        cache: 'no-store',
        signal,
      })
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      throw new ApiError('connection_lost', '事件流连接中断，将自动重试同步。')
    }
    if (!response.ok) {
      let body: { error?: { code?: string; message?: string } } = {}
      try { body = await response.json() } catch { /* Proxy plain text error */ }
      throw new ApiError(body.error?.code || 'run_stream_failed', body.error?.message || `无法订阅任务事件（${response.status}）`, response.status)
    }
    if (!response.body) {
      throw new ApiError('connection_lost', '事件流响应不可读。')
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    let ended = false
    const dispatchBlock = (block: string) => {
      let eventName = ''
      const dataLines: string[] = []
      for (const line of block.split(/\r?\n/)) {
        if (!line || line.startsWith(':')) continue
        if (line.startsWith('event:')) {
          eventName = line.slice(6).trim()
        } else if (line.startsWith('data:')) {
          dataLines.push(line.slice(5).trimStart())
        }
      }
      if (!dataLines.length) return
      let parsed: Record<string, unknown>
      try {
        parsed = JSON.parse(dataLines.join('\n')) as Record<string, unknown>
      } catch {
        return
      }
      if (eventName === 'sync') {
        ended ||= Boolean(parsed.terminal)
        handlers.onSync?.({
          run_id: String(parsed.run_id || runId),
          last_seq: Number(parsed.last_seq || 0),
          state: String(parsed.state || ''),
          terminal: Boolean(parsed.terminal),
        })
        return
      }
      if (eventName === 'resync_required') {
        ended = true
        handlers.onResyncRequired?.()
        return
      }
      if (typeof parsed.seq === 'number' && typeof parsed.type === 'string') {
        ended ||= parsed.type === 'run.finished'
        handlers.onEvent(parsed as unknown as AgentEvent)
      }
    }

    try {
      while (true) {
        const { value, done } = await reader.read()
        if (value) buffer += decoder.decode(value, { stream: !done })
        let boundary = buffer.search(/\r?\n\r?\n/)
        while (boundary !== -1) {
          const block = buffer.slice(0, boundary)
          const sepMatch = buffer.slice(boundary).match(/^\r?\n\r?\n/)
          buffer = buffer.slice(boundary + (sepMatch ? sepMatch[0].length : 2))
          dispatchBlock(block)
          boundary = buffer.search(/\r?\n\r?\n/)
        }
        if (done) break
      }
      if (buffer.trim()) dispatchBlock(buffer)
      // A proxy may close an unfinished SSE response with a clean EOF.
      if (!ended && !signal?.aborted) throw new Error('Incomplete run stream')
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      throw new ApiError('connection_lost', '事件流已断开，正在重连同步。')
    } finally {
      try { reader.releaseLock() } catch { /* Reader already closed */ }
    }
  },
}
