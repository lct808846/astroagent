import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import * as accountApi from '../../src/api'
import AccountDataExport from '../../src/components/AccountDataExport.vue'

afterEach(() => vi.restoreAllMocks())

it('asks for confirmation and does not request data on open or cancel', async () => {
  const download = vi.spyOn(accountApi, 'download').mockResolvedValue()
  const wrapper = mount(AccountDataExport, { global: { plugins: [createPinia()], stubs: ['SuccessToast', 'StatusNotice'] } })
  const dialog = wrapper.get('dialog').element as HTMLDialogElement
  dialog.showModal = () => dialog.setAttribute('open', '')
  dialog.close = () => dialog.removeAttribute('open')
  await wrapper.get('.settings-archive-actions button').trigger('click')
  expect(wrapper.get('dialog').attributes('open')).toBeDefined()
  expect(download).not.toHaveBeenCalled()
  await wrapper.get('button[autofocus]').trigger('click')
  expect(wrapper.get('dialog').attributes('open')).toBeUndefined()
  expect(download).not.toHaveBeenCalled()
  await wrapper.get('.settings-archive-actions button').trigger('click')
  await wrapper.get('.project-actions .button-primary').trigger('click')
  await flushPromises()
  expect(download).toHaveBeenCalledExactlyOnceWith('/api/v1/account/export', expect.stringMatching(/^siderfolio-data-\d{4}-\d{2}-\d{2}\.zip$/))
  expect(wrapper.get('dialog').attributes('open')).toBeUndefined()
  wrapper.unmount()
})
