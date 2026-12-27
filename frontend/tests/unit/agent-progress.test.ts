import { beforeEach, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import AgentRunTimeline from '../../src/components/AgentRunTimeline.vue'
import { useAgentRuns } from '../../src/stores/agentRuns'
import type { AgentRunSnapshot, AgentEvent } from '../../src/types'

beforeEach(() => { setActivePinia(createPinia()); useAgentRuns().reset() })

function snapshot(events: AgentEvent[], state: AgentRunSnapshot['state'] = 'running'): AgentRunSnapshot {
  return {
    id: 'synthetic-progress', conversation_id: 'conversation', state, events,
    last_seq: events.at(-1)?.seq || 0, answer_text: '', steps: [], approvals: [],
  } as unknown as AgentRunSnapshot
}

function event(seq: number, type: AgentEvent['type'], payload: Record<string, unknown>): AgentEvent {
  return { seq, type, payload, summary: '', created_at: '' } as AgentEvent
}

it('restores the latest truthful model preparation status after revisiting a run', () => {
  const store = useAgentRuns()
  const preparation = event(2, 'step.progress', { label: '模型正在撰写报告内容，尚未开始生成文件。' })
  const heartbeat = event(3, 'step.progress', { label: '模型仍在准备文档，本轮已等待 30 秒。' })
  const first = store.upsertSnapshot(snapshot([preparation]))
  expect(first.statusLabel).toBe(preparation.payload?.label)
  const restored = store.upsertSnapshot(snapshot([preparation, heartbeat]))
  expect(restored.statusLabel).toBe(heartbeat.payload?.label)
  expect(store.upsertSnapshot(snapshot([preparation])).statusLabel).toBe(heartbeat.payload?.label)
  expect(store.upsertSnapshot(snapshot([preparation, heartbeat], 'succeeded')).statusLabel).toBe('')
})

it('uses the actual started step rather than a prior model preparation label', () => {
  const store = useAgentRuns()
  expect(store.upsertSnapshot(snapshot([
    event(1, 'step.progress', { label: '正在准备参数' }),
    event(2, 'step.started', { title: '生成 Word / PDF 报告', target: 'report.docx' }),
  ])).statusLabel).toBe('生成 Word / PDF 报告 · report.docx')
})


it('keeps legacy progress labels concise without repeating the model preamble or wait counter', async () => {
  const run = snapshot([event(1, 'message.note', { text: '已获得检索材料。' })])
  const wrapper = mount(AgentRunTimeline, {
    props: { run, statusLabel: '模型正在撰写报告内容与组织文档参数，尚未开始生成文件。 模型说明：已获得检索材料。 本轮已等待 30 秒，尚未收到完整响应。', defaultOpen: true },
    global: { stubs: ['RouterLink'] },
  })
  try {
    expect(wrapper.get('.work-live-status-row').text()).toBe('正在撰写报告内容与组织文档参数')
    await wrapper.setProps({ statusLabel: '模型正在准备计算代码或运行参数，尚未开始沙箱执行。' })
    expect(wrapper.get('.work-live-status-row').text()).toBe('正在准备计算代码或运行参数')
    await wrapper.setProps({ statusLabel: '本轮已等待 30 秒，尚未收到完整响应。' })
    expect(wrapper.text()).not.toContain('本轮已等待')
    expect(wrapper.text()).not.toContain('尚未收到完整响应')
    expect(wrapper.text()).toContain('已获得检索材料')
  } finally { wrapper.unmount() }
})


it('displays independent model commentary before any tool has started, then restores it from history', async () => {
  const note = event(1, 'message.note', { kind: 'commentary', text: '我先核实双星团的真实文献。' })
  const run = snapshot([note])
  const wrapper = mount(AgentRunTimeline, {
    props: { run, statusLabel: '正在准备工具参数', defaultOpen: true },
    global: { stubs: ['RouterLink'] },
  })
  try {
    expect(wrapper.get('.work-note').text()).toBe(note.payload?.text)
    expect(wrapper.get('.work-live-status-row').text()).toBe('正在准备工具参数')
    expect(wrapper.findAll('.work-step')).toHaveLength(0)
    const restored = snapshot([note, event(2, 'step.progress', { label: '正在等待模型响应' })])
    await wrapper.setProps({ run: restored, statusLabel: '正在等待模型响应' })
    expect(wrapper.findAll('.work-note')).toHaveLength(1)
    expect(wrapper.get('.work-note').text()).toBe(note.payload?.text)
  } finally { wrapper.unmount() }
})

it('keeps the answer draft and orders commentary independently of tool events', () => {
  const store = useAgentRuns()
  const run = store.upsertSnapshot(snapshot([]))
  store.runsById[run.snapshot.id]!.draftAnswer = '当前回答'
  const note = event(1, 'message.note', { kind: 'commentary', text: '继续核查数据。' })
  store.applyEvent(run.snapshot.id, note)
  expect(store.runsById[run.snapshot.id]?.draftAnswer).toBe('当前回答')
  expect(store.runsById[run.snapshot.id]?.snapshot.events).toContainEqual(note)
})


it('shows generated paths in the timeline without inline download links', () => {
  const run = snapshot([])
  run.steps = [{
    id: 'generated-step', action: 'sandbox_execute', status: 'completed',
    title: '运行代码', target: 'python', current_attempt: 1, attempts: [],
    result_summary: 'Exit 0 · 生成 2 个产物',
  }] as unknown as AgentRunSnapshot['steps']
  run.artifacts = [
    { id: 'preview', step_id: 'generated-step', path: 'figures/plot.png', title: 'plot.png',
      source_ref: { type: 'workspace' }, binary: true, preview_url: '/api/test/plot' },
    { id: 'metadata', step_id: 'generated-step', path: 'figures/metadata.png',
      source_ref: { type: 'workspace' }, binary: true },
  ] as unknown as AgentRunSnapshot['artifacts']
  const wrapper = mount(AgentRunTimeline, { props: { run, defaultOpen: true }, global: { stubs: ['RouterLink'] } })
  try {
    const rows = wrapper.findAll('.work-output-row')
    expect(rows).toHaveLength(2)
    expect(wrapper.text()).not.toContain('Exit 0')
    expect(wrapper.text()).not.toContain('生成 2 个产物')
    expect(wrapper.get('.work-step-row').text()).toContain('运行了代码')
    expect(rows[0]?.text()).toContain('figures/plot.png')
    expect(rows[0]?.find('a').exists()).toBe(false)
    expect(rows[1]?.text()).toContain('仅记录')
    expect(wrapper.findAll('.work-output-dl')).toHaveLength(0)
  } finally { wrapper.unmount() }
})

it('shows that a busy sandbox is waiting rather than failing its running code step', () => {
  const run = snapshot([])
  run.steps = [{
    id: 'queued-code', action: 'sandbox_execute', status: 'running',
    title: '运行代码', target: 'python', current_attempt: 1, attempts: [],
  }] as unknown as AgentRunSnapshot['steps']
  const wrapper = mount(AgentRunTimeline, {
    props: { run, defaultOpen: true, statusLabel: '等待空闲沙箱，随后自动执行' },
    global: { stubs: ['RouterLink'] },
  })
  try {
    expect(wrapper.get('.work-step-label').text()).toContain('等待空闲沙箱')
    expect(wrapper.find('.work-step.is-failed').exists()).toBe(false)
  } finally { wrapper.unmount() }
})

it('retains the public failure status on code execution errors', () => {
  const run = snapshot([])
  run.steps = [{
    id: 'failed-code', action: 'sandbox_execute', status: 'failed',
    title: '运行代码', target: 'python', current_attempt: 1, attempts: [],
    result_summary: 'Exit 1 · private diagnostic', error_code: 'execution_failed',
  }] as unknown as AgentRunSnapshot['steps']
  const wrapper = mount(AgentRunTimeline, { props: { run, defaultOpen: true }, global: { stubs: ['RouterLink'] } })
  try {
    expect(wrapper.get('.work-step-row').text()).toContain('失败')
    expect(wrapper.get('.work-step-brief').text()).toContain('操作未完成')
    expect(wrapper.text()).not.toContain('private diagnostic')
  } finally { wrapper.unmount() }
})

it('isolates concurrent streams and drops replayed deltas after reconnect', async () => {
  const store = useAgentRuns()
  const a = snapshot([])
  const b = { ...snapshot([]), id: 'another', conversation_id: 'second' }
  store.upsertSnapshot(a)
  store.upsertSnapshot(b)
  const first = { ...event(1, 'message.delta', { text: '甲' }), run_id: a.id }
  store.applyEvent(a.id, first)
  store.applyEvent(b.id, first)
  store.applyEvent(b.id, { ...first, run_id: b.id, payload: { text: '乙' } })
  store.upsertSnapshot(snapshot([first]))
  store.applyEvent(a.id, first)
  await new Promise(resolve => setTimeout(resolve, 40))
  expect(store.runsById[a.id]?.draftAnswer).toBe('甲')
  expect(store.runsById[b.id]?.draftAnswer).toBe('乙')
})
