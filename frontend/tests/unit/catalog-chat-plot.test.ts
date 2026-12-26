import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ChatDeliverableCards from '../../src/components/ChatDeliverableCards.vue'
import { sessionFetch } from '../../src/session-http'
import type { AgentRunArtifact } from '../../src/types'

vi.mock('../../src/session-http', () => ({ sessionFetch: vi.fn() }))

const previewUrl = '/api/v1/runs/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/artifacts/bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb/content'
function figure(download: boolean): AgentRunArtifact {
  return {
    id: 'plot', run_id: 'run', kind: 'figure', title: 'catalog-scatter.png',
    path: 'plots/catalog-scatter.png', mime_type: 'image/png', preview_url: previewUrl,
    source_ref: { type: 'catalog_plot', allow_download: String(download) },
    added_lines: 0, removed_lines: 0, binary: true, created_at: '', sha256: '', size_bytes: 3, version: 1,
  }
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.mocked(sessionFetch).mockResolvedValue({ ok: true, blob: async () => new Blob(['PNG']) } as Response)
  vi.stubGlobal('URL', Object.assign(class extends URL {}, {
    createObjectURL: vi.fn(() => 'blob:synthetic-plot'), revokeObjectURL: vi.fn(),
  }))
})
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks() })

it('automatically displays the real figure without a compute button and hides restricted downloads', async () => {
  const wrapper = mount(ChatDeliverableCards, { props: { artifacts: [figure(false)], runId: 'run' } })
  try {
    await flushPromises()
    expect(sessionFetch).toHaveBeenCalledTimes(1)
    expect(vi.mocked(sessionFetch).mock.calls[0]?.[0]).toContain(previewUrl)
    expect(wrapper.get('.chat-figure-thumb img').attributes('src')).toBe('blob:synthetic-plot')
    expect(wrapper.findAll('.chat-figure-icon-btn')).toHaveLength(1)
    const canvas = wrapper.get('.chat-figure-icon-btn')
    expect(canvas.text()).toMatch(/科研画布|Canvas/)
    await canvas.trigger('click')
    expect(wrapper.emitted('open-canvas')?.[0]).toEqual([{
      runId: 'run', artifactId: 'plot', spotlightKey: 'sandbox-fig:plot',
    }])
    expect(wrapper.text()).not.toContain('执行')
  } finally { wrapper.unmount() }
})

it('offers a download only for a chart whose source permits it', async () => {
  const wrapper = mount(ChatDeliverableCards, { props: { artifacts: [figure(true)] } })
  try {
    await flushPromises()
    expect(wrapper.get('.chat-figure-thumb img').attributes('src')).toBe('blob:synthetic-plot')
    expect(wrapper.findAll('.chat-figure-icon-btn')).toHaveLength(2)
    expect(wrapper.get('.chat-figure-btns .is-primary').text()).toMatch(/下载原图|Download/)
  } finally { wrapper.unmount() }
})

it('uses one download action per file and opens the file through its name', async () => {
  const file = (id: string, name: string): AgentRunArtifact => ({
    ...figure(true), id, path: 'results/' + name, title: name, source_ref: { type: 'workspace' },
    mime_type: name.endsWith('.pdf') ? 'application/pdf' : 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  })
  const pdf = file('pdf', 'notes.pdf')
  const pptx = file('pptx', 'talk.pptx')
  const wrapper = mount(ChatDeliverableCards, { props: { artifacts: [pdf, pptx], runId: 'run' } })
  try {
    expect(wrapper.findAll('.chat-deliverable-stack')).toHaveLength(1)
    expect(wrapper.findAll('.chat-deliverable-card')).toHaveLength(2)
    expect(wrapper.findAll('.chat-deliverable-actions button')).toHaveLength(2)
    const row = wrapper.findAll('.chat-deliverable-meta')[0]!
    expect(row.attributes('aria-label')).toContain('notes.pdf')
    await row.trigger('click')
    expect(wrapper.emitted('open-canvas')?.[0]).toEqual([{
      runId: 'run', artifactId: 'pdf', spotlightKey: '',
    }])
    expect(wrapper.findAll('.chat-deliverable-download')[1]!.attributes('aria-label')).toContain('talk.pptx')
  } finally { wrapper.unmount() }
})
