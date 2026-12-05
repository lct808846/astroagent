import { mount, flushPromises } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import { computeApi, type ComputeTask } from '../../src/api/compute'
import ChatNBodyCard from '../../src/components/ChatNBodyCard.vue'
import { hierarchicalTriple, hierarchicalTripleDemo } from '../../src/compute-presets'

afterEach(() => vi.restoreAllMocks())

it('opens the deterministic triple in an editable review without submitting until confirmation', async () => {
  const proposal = hierarchicalTripleDemo('Triple demo', 'Review before running.')
  expect(proposal.particles).toEqual(hierarchicalTriple().particles)
  expect(proposal.duration).toBe(12)
  expect(proposal.samples).toBe(129)
  const draft = { id: 'draft', revision: 0, parameter_sha256: 'test-hash', name: proposal.name } as ComputeTask
  const create = vi.spyOn(computeApi, 'create').mockResolvedValue(draft)
  const confirm = vi.spyOn(computeApi, 'confirm').mockResolvedValue({ ...draft, state: 'cancelled' })
  const wrapper = mount(ChatNBodyCard, {
    props: { proposal, projectId: 'personal-space' },
    global: { plugins: [createPinia()], stubs: ['UiSelect'] },
  })
  await flushPromises()
  expect(wrapper.find('.tool-edit-panel').exists()).toBe(true)
  expect(wrapper.findAll<HTMLInputElement>('.cell-id input').map(input => input.element.value)).toEqual(['InnerA', 'InnerB', 'OuterC'])
  expect(wrapper.text()).toContain('Review before running.')
  expect(create).not.toHaveBeenCalled()
  expect(confirm).not.toHaveBeenCalled()

  await wrapper.get('.tool-card-actions .button-primary').trigger('click')
  await flushPromises()
  expect(create).toHaveBeenCalledExactlyOnceWith('personal-space', {
    name: proposal.name,
    source: 'template',
    parameters: { particles: proposal.particles, duration: 12, samples: 129, engine: 'petar' },
  })
  expect(confirm).toHaveBeenCalledExactlyOnceWith('personal-space', 'draft', expect.objectContaining({
    confirmed: true,
    expected_revision: 0,
    parameter_sha256: 'test-hash',
  }))
  wrapper.unmount()
})
