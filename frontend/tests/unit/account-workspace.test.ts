import { describe, expect, it, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import AccountWorkspace from '../../src/views/AccountWorkspace.vue'
import * as identityState from '../../src/identity-state'

vi.mock('../../src/identity-state', async () => {
  const { ref } = await import('vue')
  return {
    identityUser: ref({
      id: 'u-1',
      email: 'observer@example.org',
      username: 'observer',
      admin: true,


    }),
    sessionPolicy: ref({ idle_seconds: 1800, absolute_seconds: 43200 }),
    identityRequest: vi.fn(),
    refreshIdentity: vi.fn(),
    clearPrivateBrowserData: vi.fn(),
    logout: vi.fn(),
  }
})

describe('AccountWorkspace password and session UI', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    identityState.identityUser.value = {
      id: 'u-1',
      email: 'observer@example.org',
      username: 'observer',
      admin: true,


    }
    vi.mocked(identityState.identityRequest).mockImplementation(async (path: string) => {
      if (path === 'auth/sessions') {
        return [
          {
            current: true,
            created_at: '2026-11-14T10:00:00Z',
            last_seen: '2026-11-14T10:05:00Z',
            expires_at: '2026-11-14T22:00:00Z',
          },
        ] as never
      }
      return { message: 'ok' } as never
    })
  })

  it('does not advertise or offer new MFA enrollment to unbound accounts', async () => {
    const wrapper = mount(AccountWorkspace, { global: { stubs: { RouterLink: true } } })
    await flushPromises()
    expect(wrapper.text()).toContain('observer@example.org')
    expect(wrapper.find('#account-mfa-title').exists()).toBe(false)
    expect(wrapper.find('#account-mfa-switch').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('建议启用多因素身份验证')
    expect(wrapper.text()).not.toContain('多因素验证')
    expect(identityState.identityRequest).not.toHaveBeenCalledWith('auth/totp/enroll', 'POST', {})
    wrapper.unmount()
  })

  it('requires current, new and matching confirmation passwords only', async () => {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value(this: HTMLDialogElement) { this.open = true } })
    Object.defineProperty(HTMLDialogElement.prototype, 'close', { configurable: true, value(this: HTMLDialogElement) { this.open = false } })
    const wrapper = mount(AccountWorkspace, { global: { stubs: { RouterLink: true } } })
    await flushPromises()
    const change = wrapper.findAll('button').find(button => button.text().trim().startsWith('修改'))
    expect(change).toBeDefined()
    await change!.trigger('click')
    await flushPromises()
    const fields = wrapper.findAll('dialog input[type="password"]')
    expect(fields).toHaveLength(3)
    expect(wrapper.find('dialog input[autocomplete="one-time-code"]').exists()).toBe(false)
    const submit = wrapper.find('dialog button.button-primary')
    await fields[0]!.setValue('old-password')
    await fields[1]!.setValue('new-password')
    await fields[2]!.setValue('different-value')
    expect(submit.attributes('disabled')).toBeDefined()
    await fields[2]!.setValue('new-password')
    expect(submit.attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })
})
