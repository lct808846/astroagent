import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import { api, ApiError } from '../../src/api'
import ArchivedTranscript from '../../src/components/ArchivedTranscript.vue'
import type { ConversationBundle, Turn } from '../../src/types'

afterEach(() => vi.restoreAllMocks())

function bundle(id: string, turns: Turn[] = []): ConversationBundle {
  return {
    conversation: { id, title: 'Synthetic Archive', metadata_revision: 0, revision: 0, created_at: '', updated_at: '', turns: [] },
    turns,
    has_more_before: false,
  }
}

function show(id: string) {
  return mount(ArchivedTranscript, {
    props: { conversationId: id },
    global: { plugins: [createPinia()], stubs: ['StatusNotice'] },
  })
}

it('renders saved messages without a composer or a state-changing request', async () => {
  const get = vi.spyOn(api, 'bundle').mockResolvedValue(bundle('archived', [{
    conversation_id: 'archived',
    turn_id: 'turn',
    revision: 1,
    client_request_id: 'synthetic',
    message: 'Synthetic question',
    execution_status: 'completed',
    received_at: '2026-01-01T08:00:00Z',
    trace_status: 'not_recorded',
    response: { status: 'success', answer: '**Synthetic answer**', results: [] },
  }]))
  const send = vi.spyOn(api, 'submitStream')
  const unarchive = vi.spyOn(api, 'unarchive')
  const remove = vi.spyOn(api, 'delete')
  const wrapper = show('archived')
  expect(wrapper.attributes('aria-busy')).toBe('true')
  await flushPromises()
  expect(wrapper.text()).toContain('Synthetic question')
  expect(wrapper.find('.archive-transcript-answer strong:last-child').exists()).toBe(true)
  expect(wrapper.get('.markdown-answer').text()).toBe('Synthetic answer')
  expect(wrapper.find('form, textarea, input').exists()).toBe(false)
  expect(get).toHaveBeenCalledExactlyOnceWith('archived')
  expect(send).not.toHaveBeenCalled()
  expect(unarchive).not.toHaveBeenCalled()
  expect(remove).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('ignores an older request and distinguishes an empty archive from a failed read', async () => {
  let finish: ((result: ConversationBundle) => void) | undefined
  const get = vi.spyOn(api, 'bundle')
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    .mockRejectedValueOnce(new ApiError('offline', 'Offline', 503))
    .mockResolvedValueOnce(bundle('new'))
  const wrapper = show('old')
  await wrapper.setProps({ conversationId: 'new' })
  await flushPromises()
  finish?.(bundle('old'))
  await flushPromises()
  expect(wrapper.find('.ui-empty-inline').exists()).toBe(false)
  await wrapper.get('button').trigger('click')
  await flushPromises()
  expect(get).toHaveBeenCalledTimes(3)
  expect(wrapper.find('.ui-empty-inline').exists()).toBe(true)
  wrapper.unmount()
})
