import { beforeEach, afterEach, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { runsApi } from '../../src/api/runs'
import { identityUser } from '../../src/identity-state'
import { useAgentRuns } from '../../src/stores/agentRuns'
import { bindBrowserRun, handleBrowserAction } from '../../src/stores/browserActions'
import { loadSavedAppearance, useAppearance } from '../../src/stores/appearance'
import { loadSavedLocale } from '../../src/stores/locale'
import type { AgentRunSnapshot, AgentEvent } from '../../src/types'

const snapshot = () => ({
  id: crypto.randomUUID(), conversation_id: crypto.randomUUID(), client_request_id: crypto.randomUUID(),
  state: 'running', last_seq: 0, goal: '合成任务', events: [], steps: [], artifacts: [], approvals: [],
} as unknown as AgentRunSnapshot)
function event(run: AgentRunSnapshot, args: Record<string, unknown>, seq = 1, kind = 'appearance') {
  return { run_id: run.id, seq, type: 'browser.request', summary: '', created_at: '',
    payload: { args, kind, action_id: crypto.randomUUID(), expires_at: Date.now() / 1000 + 25 } } as AgentEvent
}
beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.clear()
  sessionStorage.clear()
  identityUser.value = { id: 'synthetic', email: 'test@example.org', admin: false }
  vi.spyOn(runsApi, 'browserReceipt').mockResolvedValue({ accepted: true })
})
afterEach(() => { identityUser.value = null; vi.restoreAllMocks() })

it('applies only the initiating run, verifies persistence, and never replays a completed language switch', async () => {
  const store = useAgentRuns()
  const a = snapshot()
  const b = snapshot()
  bindBrowserRun(a)
  store.upsertSnapshot(a)
  store.upsertSnapshot(b)
  store.applyEvent(b.id, event(b, { theme: 'emerald' }))
  expect(runsApi.browserReceipt).not.toHaveBeenCalled()
  const action = event(a, { theme: 'emerald', reducedMotion: true, fontScale: 'lg' })
  store.applyEvent(a.id, action)
  await vi.waitFor(() => expect(runsApi.browserReceipt).toHaveBeenCalledWith(a.id, expect.objectContaining({ ok: true, seq: 1 })))
  expect(document.documentElement.dataset).toMatchObject({ themeMode: 'light', motion: 'reduced', astroMotion: 'off', fontScale: 'lg' })
  expect(loadSavedAppearance()).toMatchObject({ theme: 'emerald', reducedMotion: true })
  const en = event(a, { locale: 'en' }, 2)
  await handleBrowserAction(a, en)
  expect(document.documentElement.lang).toBe('en')
  expect(loadSavedLocale()).toBe('en')
  await handleBrowserAction(a, event(a, { locale: 'zh-CN' }, 3))
  await handleBrowserAction(a, en)
  expect(loadSavedLocale()).toBe('zh-CN')
  expect(document.documentElement.lang).toBe('zh-CN')
})

it('rejects unsafe settings, failed storage and expired actions', async () => {
  const run = snapshot()
  bindBrowserRun(run)
  await handleBrowserAction(run, event(run, { api_key: 'never', theme: 'emerald' }))
  expect(useAppearance().theme).toBe('obsidian')
  await handleBrowserAction(run, event(run, { key: 'externalConfirm', value: 'off' }, 2, 'preference'))
  const expired = event(run, { theme: 'emerald' })
  expired.payload!.expires_at = 1
  await handleBrowserAction(run, expired)
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota') })
  await handleBrowserAction(run, event(run, { theme: 'emerald' }, 3))
  expect(vi.mocked(runsApi.browserReceipt).mock.calls.map(call => call[1].ok)).toEqual([false, false, false])
})

it('validates preference choices, owner changes, shortcuts, and retries a lost receipt without replaying writes', async () => {
  const run = snapshot()
  bindBrowserRun(run)
  const spy = vi.mocked(runsApi.browserReceipt)
  spy.mockRejectedValueOnce(new Error('lost response'))
  const change = event(run, { key: 'dateFormat', value: 'YYYY-MM-DD' }, 1, 'preference')
  await Promise.all([handleBrowserAction(run, change), handleBrowserAction(run, change)])
  expect(spy).toHaveBeenCalledTimes(2)
  expect(spy.mock.calls[1]?.[1]).toMatchObject({ ok: true, seq: 1 })
  await handleBrowserAction(run, event(run, { key: 'dateFormat' }, 2, 'preference_read'))
  expect(spy.mock.calls[2]?.[1]).toMatchObject({ ok: true, value: 'YYYY-MM-DD' })
  await handleBrowserAction(run, event(run, { key: 'sendKey', value: 'Enter' }, 3, 'preference'))
  expect(spy.mock.calls[3]?.[1].ok).toBe(false)
  localStorage.setItem('astroagent.identity.owner', 'other')
  await handleBrowserAction(run, event(run, { theme: 'emerald' }, 4))
  expect(spy).toHaveBeenCalledTimes(4)
  expect(useAppearance().theme).toBe('obsidian')
})
