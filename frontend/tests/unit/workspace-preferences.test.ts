import { afterEach, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import WorkspacePreferences from '../../src/components/WorkspacePreferences.vue'
import TranslationSettings from '../../src/components/TranslationSettings.vue'
import { setActiveLocale } from '../../src/stores/locale'

vi.mock('../../src/stores/translationProfile', async () => {
  const { ref } = await import('vue')
  const profile = ref({ revision: 0, target: 'zh', model: '', auto: true, bilingual: true, terms: [] })
  return {
    profilePath: '/api/v1/library/translation-profile',
    useTranslationProfile: () => ({
      profile, failure: ref(''), saving: ref(false),
      change: async (patch: { auto?: boolean }) => { Object.assign(profile.value, patch); return true },
    }),
  }
})
afterEach(() => setActiveLocale('zh-CN'))

it.each([
  ['zh-CN', '自动翻译', '打开文献时自动翻译摘要'],
  ['en', 'Auto-translate', 'Translate abstracts'],
] as const)('keeps translation preferences exclusively in their new setting section (%s)', async (locale, label, text) => {
  setActiveLocale(locale)
  const global = { plugins: [createPinia()], stubs: ['UiSelect', 'StatusNotice', 'RouterLink'] }
  const startup = mount(WorkspacePreferences, { props: { section: 'startup' }, global })
  expect(startup.find('#auto-translate-description').exists()).toBe(false)
  const wrapper = mount(TranslationSettings, { global })
  const toggle = wrapper.get('input[aria-label="' + label + '"]')
  await toggle.setValue(true)
  expect(wrapper.get('#auto-translate-description').text()).toContain(text)
  expect(toggle.attributes('aria-describedby')).toBe('auto-translate-description')
  await toggle.setValue(false)
  expect(wrapper.find('#auto-translate-description').exists()).toBe(false)
  expect(toggle.attributes('aria-describedby')).toBeUndefined()
  wrapper.unmount()
  startup.unmount()
})
