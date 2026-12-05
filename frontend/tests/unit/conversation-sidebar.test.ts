import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import ConversationSidebar from '../../src/components/ConversationSidebar.vue'
import SuccessToast from '../../src/components/SuccessToast.vue'
import { api } from '../../src/api'
import { useProjects } from '../../src/stores/projects'
import { useWorkbench } from '../../src/stores/workbench'

it('shows the archive confirmation in the top toast, not inline in the sidebar', async () => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/workbench', component: { template: '<div />' } }],
  })
  await router.push('/workbench')
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const projects = useProjects()
  vi.spyOn(projects, 'load').mockResolvedValue(undefined)
  const store = useWorkbench()
  store.conversations = [{
    id: 'synthetic-chat', title: 'Synthetic chat', created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z', metadata_revision: 0, revision: 0,
  }]
  const archive = vi.spyOn(api, 'archive').mockResolvedValue({
    ...store.conversations[0]!, archived_at: '2026-01-01T00:00:00Z',
  })
  const wrapper = shallowMount(ConversationSidebar, {
    attachTo: document.body,
    global: { plugins: [router, pinia], stubs: { teleport: true } },
  })
  Object.defineProperty(wrapper.get('dialog').element, 'close', { value: vi.fn() })
  const results = document.createElement('section')
  document.body.append(results)
  try {
    await wrapper.get('.conversation-more').trigger('click')
    results.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(wrapper.find('[role="menu"]').exists()).toBe(true)
    wrapper.get('.history-scroll').element.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(wrapper.find('[role="menu"]').exists()).toBe(true)
    const scroller = wrapper.get('.history-scroll').element
    const bounds = new DOMRect(0, 50, 200, 500)
    vi.spyOn(scroller, 'getBoundingClientRect').mockReturnValue(bounds)
    vi.spyOn(wrapper.get('.conversation-more').element, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 24, 24))
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    await wrapper.get('.conversation-more').trigger('click')
    const menu = wrapper.get('[role="menu"]')
    expect(menu.text()).not.toMatch(/移入科研项目|Move to Project/)
    expect(menu.text()).toMatch(/重命名|Rename/)
    expect(menu.text()).toMatch(/删除会话|Delete/)
    const action = wrapper.findAll('[role="menuitem"]').find(button => /归档|Archive/.test(button.text()))
    expect(action).toBeDefined()
    await action!.trigger('click')
    await flushPromises()
    expect(archive).toHaveBeenCalledWith('synthetic-chat')
    expect(wrapper.getComponent(SuccessToast).props('message')).toMatch(/归档|archived/)
    expect(wrapper.find('.sidebar-feedback').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    results.remove()
    vi.unstubAllGlobals()
  }
})
