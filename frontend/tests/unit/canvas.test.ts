import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, expect, it } from 'vitest'
import TurnTracePanel from '../../src/components/TurnTracePanel.vue'
import CanvasTable from '../../src/components/CanvasTable.vue'
import { primaryArtifact, wantsSeparateFigures } from '../../src/canvas-artifacts'
import type { AgentRunArtifact, RunTrace } from '../../src/types'

beforeEach(() => { setActivePinia(createPinia()) })

it('shows reported totals without adding cache hits to input or inventing missing usage', async () => {
  const trace = {
    trace_id: 'example', status: 'partial', duration_ms: 91740,
    usage: { usage_source: 'reported', total_tokens: 168458, input_tokens: 160000, output_tokens: 8458, cached_input_tokens: 10000 },
    spans: [{ span_id: 'a', status: 'error', name: 'SIMBAD', error_category: 'timeout' }],
  } as unknown as RunTrace
  const wrapper = mount(TurnTracePanel, { props: { trace }, global: { stubs: ['RouterLink'] } })
  const summary = wrapper.get('summary')
  expect(summary.text()).toContain('168,458 tokens')
  expect(summary.text()).toContain('SIMBAD')
  expect(summary.text()).not.toContain('10,000')
  expect(wrapper.get('.turn-trace-body').text()).toContain('10,000')
  await wrapper.setProps({ trace: { ...trace, usage: null } })
  expect(summary.text()).toMatch(/用量未报告|Usage N\/A/)
})

it('chooses the latest deck over its preview, raw images and other files', () => {
  const files = ['fig.png', 'report.pdf', 'deck_preview.png', 'deck.pptx', 'deck.pptx']
    .map((path, version) => ({ id: String(version), version, path, preview_url: '/preview', run_id: 'abc' } as AgentRunArtifact))
  expect(primaryArtifact(files)?.id).toBe('4')
  expect(primaryArtifact(files.slice(0, 1))?.id).toBe('0')
})

it('filters and sorts table previews without rounding the Gaia source ID', async () => {
  const rows = [['source_id', 'v'], ['5853498713190525697', '-1.7'], ['5853498713190525696', '2.3']]
  const wrapper = mount(CanvasTable, { props: { sample: { sheets: [{ name: 'Gaia', rows }], truncated: false } } })
  await wrapper.get('th button').trigger('click')
  expect(wrapper.get('tbody tr td').text()).toBe('5853498713190525696')
  await wrapper.get('input').setValue('697')
  expect(wrapper.findAll('tbody tr')).toHaveLength(1)
  expect(wrapper.get('tbody tr td').text()).toBe('5853498713190525697')
})

it('respects the latest explicit request for standalone assets', () => {
  expect(wantsSeparateFigures('制作 PPT，内含插图和图表')).toBe(false)
  expect(wantsSeparateFigures('制作 PPT，同时单独输出原图')).toBe(true)
  expect(wantsSeparateFigures('PPT 和原图\n只要 PPT')).toBe(false)
  expect(wantsSeparateFigures('PPT\nAlso send images separately')).toBe(true)
})


it('marks model usage as partial when a model call did not report tokens', () => {
  const trace = {
    trace_id: 'partial-usage', status: 'ok', duration_ms: 1000,
    usage: { usage_source: 'reported', total_tokens: 120, input_tokens: 100, output_tokens: 20 },
    spans: [
      { span_id: 'a', kind: 'model', name: 'first', status: 'ok', usage: { usage_source: 'reported', total_tokens: 120 } },
      { span_id: 'b', kind: 'model', name: 'retry', status: 'error', usage: { usage_source: 'unknown' } },
      { span_id: 'c', kind: 'tool_web_search', name: 'search', status: 'ok' },
    ],
  } as unknown as RunTrace
  const wrapper = mount(TurnTracePanel, { props: { trace }, global: { stubs: ['RouterLink'] } })
  const detail = wrapper.get('.turn-trace-body').text()
  expect(detail).toContain('1/2')
  expect(detail).toMatch(/部分调用未报告|Some calls lack usage/)
  expect(wrapper.get('summary').text()).toContain('120 tokens')
})
