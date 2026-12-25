import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkbenchStarterHeading from '../../src/components/WorkbenchStarterHeading.vue'
import { setActiveLocale } from '../../src/stores/locale'

beforeEach(() => {
  vi.useFakeTimers()
  localStorage.clear()
  setActiveLocale('zh-CN')
  vi.spyOn(Math, 'random').mockReturnValue(0)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  setActiveLocale('zh-CN')
})

it.each([new Date(2026, 11, 25, 16), new Date(2026, 11, 26, 9), new Date(2026, 11, 27, 20)])('offers a weekend greeting on %s', (date) => {
  vi.setSystemTime(date)
  const page = mount(WorkbenchStarterHeading)
  expect(page.find('h2').text()).toBe('周末快乐！今天想探索什么？')
  page.unmount()
})
it('preserves the ordinary weekday greeting and rotates after eight minutes', () => {
  vi.setSystemTime(new Date(2026, 11, 24, 15))
  const first = mount(WorkbenchStarterHeading)
  const text = first.find('h2').text()
  expect(text).toBe('周四下午好，接下来研究什么？')
  first.unmount()
  vi.advanceTimersByTime(60_000)
  const second = mount(WorkbenchStarterHeading)
  expect(second.find('h2').text()).toBe(text)
  second.unmount()
  vi.advanceTimersByTime(8 * 60_000)
  const third = mount(WorkbenchStarterHeading)
  expect(third.find('h2').text()).not.toBe(text)
  third.unmount()
})
it('supports Monday and English greeting copy', async () => {
  vi.setSystemTime(new Date(2026, 11, 28, 9))
  const page = mount(WorkbenchStarterHeading)
  expect(page.find('h2').text()).toBe('新的一周，新的探索')
  setActiveLocale('en')
  await page.vm.$nextTick()
  expect(page.find('h2').text()).toBe('A new week, a new exploration')
  page.unmount()
})
