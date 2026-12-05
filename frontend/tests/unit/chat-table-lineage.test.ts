import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { tablesApi } from '../../src/api/tables'
import { resetCsrf, setCsrf } from '../../src/session-http'

beforeEach(() => setCsrf('synthetic-csrf'))
afterEach(() => { vi.unstubAllGlobals(); resetCsrf() })
const mockFetch = () => vi.fn(async () => Response.json({}))

it('records the chat for dialogue imports without changing standalone project uploads', async () => {
  const fetch = mockFetch()
  vi.stubGlobal('fetch', fetch)
  const file = new File(['ra,dec\n0,0'], 'synthetic.csv')
  await tablesApi.upload('project', file, { conversationId: 'chat-1' })
  await tablesApi.upload('project', file)
  const requests = fetch.mock.calls as unknown as [string, RequestInit][]
  expect((requests[0]?.[1].body as FormData).get('conversation_id')).toBe('chat-1')
  expect((requests[1]?.[1].body as FormData).has('conversation_id')).toBe(false)
})

it('sends analysis ownership without changing the operator payload', async () => {
  const fetch = mockFetch()
  vi.stubGlobal('fetch', fetch)
  await tablesApi.runOperator('project', 'filter_derive', { save_derived: true }, 'chat-1')
  const requests = fetch.mock.calls as unknown as [string, RequestInit][]
  expect(requests[0]?.[0]).toContain('/tables/runs/filter_derive?conversation_id=chat-1')
  expect(JSON.parse(requests[0]?.[1].body as string)).toEqual({ save_derived: true })
})
