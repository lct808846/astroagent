import { beforeEach, afterEach, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { runsApi } from '../../src/api/runs'
import { useAgentRuns } from '../../src/stores/agentRuns'
import type { AgentRunSnapshot, AgentEvent, AgentRunControlResponse } from '../../src/types'

function snapshot(state: AgentRunSnapshot['state'], seq: number, answer = ''): AgentRunSnapshot {
  return {
    id: 'synthetic-resume', conversation_id: 'resume-conversation', client_request_id: 'same-request',
    state, last_seq: seq, goal: '原来的问题', turn_id: state === 'running' ? null : 'saved-turn',
    answer_text: answer, events: [], steps: [], approvals: [], artifacts: [],
  } as unknown as AgentRunSnapshot
}

beforeEach(() => { setActivePinia(createPinia()); useAgentRuns().reset() })
afterEach(() => vi.restoreAllMocks())

it('refreshes a resumed run which already finished before the control GET returned', async () => {
  const store = useAgentRuns()
  store.upsertSnapshot(snapshot('cancelled', 10))
  vi.spyOn(runsApi, 'control').mockResolvedValue({ status: 'applied', run_state: 'queued' } as AgentRunControlResponse)
  vi.spyOn(runsApi, 'get').mockResolvedValue(snapshot('succeeded', 14, '恢复成功'))
  const finished = vi.fn()
  const subscribe = vi.spyOn(store, 'subscribeRun')
  expect(await store.resumeRun('synthetic-resume', finished)).toBe(true)
  expect(finished).toHaveBeenCalledOnce()
  expect(finished.mock.calls[0]?.[0].state).toBe('succeeded')
  expect(store.runsById['synthetic-resume']?.draftAnswer).toBe('恢复成功')
  expect(store.runsById['synthetic-resume']?.settling).toBe(true)
  expect(subscribe).not.toHaveBeenCalled()
})

it('ignores the old cancelled snapshot when navigation hydration returns after resume', async () => {
  const store = useAgentRuns()
  const old = snapshot('cancelled', 10, '旧草稿')
  store.upsertSnapshot(old)
  let release!: (value: Awaited<ReturnType<typeof runsApi.timeline>>) => void
  vi.spyOn(runsApi, 'timeline').mockImplementation(() => new Promise(resolve => { release = resolve }))
  const hydration = store.hydrateConversation('resume-conversation')
  vi.spyOn(runsApi, 'control').mockResolvedValue({ status: 'applied', run_state: 'queued' } as AgentRunControlResponse)
  const resumed = snapshot('running', 12)
  resumed.events = [{ seq: 11, run_id: 'synthetic-resume', type: 'run.state', summary: '', created_at: '', payload: { state: 'queued', resumed: true } }]
  vi.spyOn(runsApi, 'get').mockResolvedValue(resumed)
  vi.spyOn(store, 'subscribeRun').mockImplementation(() => {})
  expect(await store.resumeRun('synthetic-resume')).toBe(true)
  release({ conversation_id: 'resume-conversation', runs: [old], legacy_turns: [] })
  await hydration
  expect(store.activeRunForConversation('resume-conversation')?.snapshot.state).toBe('running')
  expect(store.runsById['synthetic-resume']?.lastSeq).toBe(12)
  expect(store.runsById['synthetic-resume']?.draftAnswer).toBe('')
})

it('does not rerender or finalize an old completion after the same task resumes', async () => {
  const store = useAgentRuns()
  store.upsertSnapshot(snapshot('running', 9))
  let release!: (value: AgentRunSnapshot) => void
  vi.spyOn(runsApi, 'get').mockImplementationOnce(() => new Promise(resolve => { release = resolve }))
    .mockResolvedValueOnce(snapshot('running', 12))
  const oldFinished = vi.fn()
  store.applyEvent('synthetic-resume', {
    seq: 10, run_id: 'synthetic-resume', type: 'run.finished', summary: '', payload: { state: 'cancelled', turn_id: 'saved-turn' }, created_at: '',
  } as AgentEvent, oldFinished)
  vi.spyOn(runsApi, 'control').mockResolvedValue({ status: 'applied', run_state: 'queued' } as AgentRunControlResponse)
  vi.spyOn(store, 'subscribeRun').mockImplementation(() => {})
  expect(await store.resumeRun('synthetic-resume')).toBe(true)
  release(snapshot('cancelled', 10))
  await Promise.resolve()
  expect(oldFinished).not.toHaveBeenCalled()
  expect(store.activeRunForConversation('resume-conversation')?.snapshot.state).toBe('running')
})
