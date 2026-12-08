import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { projectsApi } from '../../src/api/projects'
import { resetCsrf, setCsrf } from '../../src/session-http'

beforeEach(() => setCsrf('fixture-csrf'))
afterEach(() => { vi.unstubAllGlobals(); resetCsrf() })
it('preserves the explicit idempotency key and revision in a direct rerun', async () => {
  const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ state: 'running' }), { status: 202, headers: { 'Content-Type': 'application/json' } })); vi.stubGlobal('fetch', fetch)
  const payload = { expected_revision: 4, family: 'gaia' as const, result_index: 0, confirmed: true, client_request_id: 'request-key' }
  await projectsApi.rerun('project', 'snapshot', payload)
  expect(JSON.parse(fetch.mock.calls[0]?.[1].body)).toEqual(payload)
  expect(fetch).toHaveBeenCalledTimes(1)
})
