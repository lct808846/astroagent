import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import ConversationSidebar from '../../src/components/ConversationSidebar.vue'
import WorkspaceAccountMenu from '../../src/components/WorkspaceAccountMenu.vue'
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
    await wrapper.get('.sidebar-recent-toggle').trigger('click')
    await wrapper.get('.conversation-item').trigger('contextmenu')
    results.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(wrapper.find('[role="menu"]').exists()).toBe(true)
    wrapper.get('.history-scroll').element.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(wrapper.find('[role="menu"]').exists()).toBe(true)
    const scroller = wrapper.get('.history-scroll').element
    const bounds = new DOMRect(0, 50, 200, 500)
    vi.spyOn(scroller, 'getBoundingClientRect').mockReturnValue(bounds)
    vi.spyOn(wrapper.get('.conversation-item').element, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 24, 24))
    scroller.dispatchEvent(new Event('scroll'))
    await flushPromises()
    expect(wrapper.find('[role="menu"]').exists()).toBe(false)
    await wrapper.get('.conversation-item').trigger('contextmenu')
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

it('opens the compact account view in the drawer and returns to conversations with Escape', async () => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/workbench', component: { template: '<div />' } }],
  })
  await router.push('/workbench')
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('matchMedia', vi.fn(() => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })))
  vi.spyOn(useProjects(), 'load').mockResolvedValue(undefined)
  const store = useWorkbench()
  store.panel = 'history'
  const wrapper = shallowMount(ConversationSidebar, { global: { plugins: [router, pinia] } })
  Object.defineProperty(wrapper.get('dialog').element, 'close', { value: vi.fn() })
  try {
    await flushPromises()
    const account = wrapper.getComponent(WorkspaceAccountMenu)
    expect(account.props('mode')).toBe('drawer-trigger')
    account.vm.$emit('open-drawer-page')
    await flushPromises()
    expect(account.props('mode')).toBe('drawer-page')
    expect(wrapper.get('.history-scroll-shell').attributes('style')).toContain('display: none')
    expect(wrapper.get('.history-bottom').classes()).toContain('is-account-view')
    await wrapper.get('.mobile-drawer-account-back').trigger('keydown', { key: 'Escape' })
    expect(account.props('mode')).toBe('drawer-trigger')
    expect(wrapper.get('.history-scroll-shell').attributes('style') ?? '').not.toContain('display: none')
    expect(wrapper.emitted('close')).toBeUndefined()
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  }
})

it('renders mobile account actions as plain navigation without a browser popover', async () => {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/workbench', component: { template: '<div />' } }],
  })
  await router.push('/workbench')
  const wrapper = shallowMount(WorkspaceAccountMenu, {
    props: { mode: 'drawer-trigger' },
    global: { plugins: [router, pinia], stubs: { RouterLink: true } },
  })
  try {
    await wrapper.get('.sidebar-user-card').trigger('click')
    expect(wrapper.emitted('open-drawer-page')).toHaveLength(1)
    expect(wrapper.find('[popover]').exists()).toBe(false)
    await wrapper.setProps({ mode: 'drawer-page' })
    expect(wrapper.get('[role="navigation"]').findAll('router-link-stub').map(link => link.attributes('to'))).toEqual(['/', '/profile', '/feedback', '/settings'])
    expect(wrapper.find('[popover]').exists()).toBe(false)
    expect(wrapper.find('.sidebar-user-card').exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})
