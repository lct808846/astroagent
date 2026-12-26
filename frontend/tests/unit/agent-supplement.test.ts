import { beforeEach, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import AgentRunTimeline from '../../src/components/AgentRunTimeline.vue'
import { useAgentRuns } from '../../src/stores/agentRuns'
import type { AgentRunSnapshot, AgentEvent } from '../../src/types'

beforeEach(() => { setActivePinia(createPinia()); useAgentRuns().reset() })

const receipt = {
  run_id: 'synthetic-supplement', seq: 1, type: 'message.note', payload: { action: 'supplement', message: '改成简洁版' },
  summary: '已收到补充指令：改成简洁版', created_at: '2026-12-26T09:18:00Z',
} as AgentEvent

const reply = {
  run_id: 'synthetic-supplement', seq: 2, type: 'message.note', payload: { kind: 'supplement_reply', text: '好的，接下来改成简洁版。' },
  summary: '好的，接下来改成简洁版。', created_at: '',
} as AgentEvent

function snapshot(events: AgentEvent[] = []): AgentRunSnapshot {
  return {
    id: 'synthetic-supplement', conversation_id: 'conversation', state: 'running', events,
    last_seq: events.at(-1)?.seq || 0, answer_text: '', steps: [], approvals: [],
  } as unknown as AgentRunSnapshot
}

it('does not clear the main draft on the independent user supplement receipt and reply', () => {
  const store = useAgentRuns()
  const run = store.upsertSnapshot(snapshot())
  store.runsById[run.snapshot.id]!.draftAnswer = '原任务当前草稿'
  store.applyEvent(run.snapshot.id, receipt)
  store.applyEvent(run.snapshot.id, reply)
  expect(store.runsById[run.snapshot.id]?.draftAnswer).toBe('原任务当前草稿')
  expect(store.runsById[run.snapshot.id]?.snapshot.events).toContainEqual(reply)
})

it('keeps user bubbles and replies in order when the timeline folds and reopens', async () => {
  const note = { ...receipt, seq: 3, payload: { text: '正在核对材料。' } }
  const revise = { ...receipt, seq: 4, payload: { action: 'revise', message: '继续' } }
  const wrapper = mount(AgentRunTimeline, {
    props: { run: snapshot([receipt, reply, note, revise]), hasAnswer: true, answerText: '### 原任务已在持续撰写', defaultOpen: false },
    global: { stubs: ['RouterLink'] },
  })
  try {
    const messages = () => wrapper.findAll('.user-message, .work-reply, .work-note').map(el => el.text())
    expect(wrapper.get('.work-toggle').attributes('aria-expanded')).toBe('false')
    expect(messages()).toEqual(['改成简洁版', reply.summary, '继续'])
    expect(wrapper.get('.user-message-actions time').attributes('datetime')).toBe(receipt.created_at)
    expect(wrapper.get('.user-message-actions').findAll('button')).toHaveLength(1)
    await wrapper.get('.work-toggle').trigger('click')
    expect(messages()).toEqual(['改成简洁版', reply.summary, '正在核对材料。', '继续'])
    expect(wrapper.text()).not.toContain('已收到补充指令')
    await wrapper.get('.work-toggle').trigger('click')
    expect(messages()).toEqual(['改成简洁版', reply.summary, '继续'])
  } finally { wrapper.unmount() }
})

it('restores a truncated historical message from its own revision after completion', () => {
  const text = '要求'.repeat(220) + '\n保留最后一段'
  const run = snapshot([{
    ...receipt, payload: { action: 'revise', message: text.slice(0, 400), constraint_version: 2 },
  }, reply])
  run.state = 'succeeded'
  run.constraint_version = 3
  run.constraints = ['原有要求', text, '新要求']
  const wrapper = mount(AgentRunTimeline, { props: { run, hasAnswer: true } })
  try {
    expect(wrapper.get('.user-message').text()).toBe(text)
    expect(wrapper.get('.work-reply').text()).toBe(reply.summary)
  } finally { wrapper.unmount() }
})
