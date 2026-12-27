import { afterEach, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import WorkspacePreferences from '../../src/components/WorkspacePreferences.vue'
import { setActiveLocale } from '../../src/stores/locale'
import { changePreference } from '../../src/stores/workspacePreferences'

afterEach(() => {
  changePreference('autoTranslate', 'off')
  setActiveLocale('zh-CN')
})

it.each([
  ['zh-CN', '文献自动翻译', '摘要会自动翻译为中文'],
  ['en', 'Auto-translate literature', 'literature abstracts are auto-translated to Chinese'],
] as const)('keeps the translation help in its own setting row (%s)', async (locale, label, text) => {
  setActiveLocale(locale)
  changePreference('autoTranslate', 'on')
  const wrapper = mount(WorkspacePreferences, {
    props: { section: 'startup' },
    global: { plugins: [createPinia()], stubs: ['UiSelect', 'StatusNotice', 'RouterLink'] },
  })
  const row = wrapper.findAll('.pref-row').find(item => item.find('h4').exists() && item.get('h4').text() === label)!
  const toggle = row.get('input[role="switch"]')
  expect(row.get('#auto-translate-description').text()).toContain(text)
  expect(toggle.attributes('aria-describedby')).toBe('auto-translate-description')
  expect(wrapper.get('.pref-sync-row').text()).not.toContain(text)
  await toggle.setValue(false)
  expect(row.find('#auto-translate-description').exists()).toBe(false)
  expect(toggle.attributes('aria-describedby')).toBeUndefined()
  await toggle.setValue(true)
  expect(row.get('#auto-translate-description').text()).toContain(text)
  wrapper.unmount()
})
