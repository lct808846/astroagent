import { expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import MarkdownAnswer from '../../src/components/MarkdownAnswer'

it('renders headings, emphasis, lists and wide tables while retaining numeric identifiers', () => {
  const wrapper = mount(MarkdownAnswer, { props: { text: '# 查询结果\n\n**位置候选源**\n\n- 不代表成员\n\n| source_id | RA |\n| --- | ---: |\n| 5853498713190525696 | 56.74710 |' } })
  expect(wrapper.find('h1').text()).toBe('查询结果')
  expect(wrapper.find('strong').text()).toBe('位置候选源')
  expect(wrapper.find('li').text()).toBe('不代表成员')
  expect(wrapper.find('[role="region"] table').exists()).toBe(true)
  expect(wrapper.find('td').text()).toBe('5853498713190525696')
})

it('does not create model-provided HTML, scripts, images or unsafe links', () => {
  const wrapper = mount(MarkdownAnswer, { props: { text: '<script>alert(1)</script>\n\n<img src=x onerror=alert(1)>\n\n[坏链接](javascript:alert%281%29)\n\n![追踪](https://example.org/track.png)' } })
  expect(wrapper.find('script').exists()).toBe(false)
  expect(wrapper.find('img').exists()).toBe(false)
  expect(wrapper.find('a').exists()).toBe(false)
  expect(wrapper.text()).toContain('<script>')
})

it('keeps code literal and adds isolation attributes to clickable external references', () => {
  const wrapper = mount(MarkdownAnswer, { props: { text: '```html\n<img src=x>\n```\n\n[来源](https://example.org/paper)' } })
  expect(wrapper.find('pre code').text()).toContain('<img src=x>')
  expect(wrapper.find('img').exists()).toBe(false)
  expect(wrapper.find('a').attributes('rel')).toBe('noopener noreferrer')
  expect(wrapper.find('a').attributes('referrerpolicy')).toBe('no-referrer')
})

it('renders only the exact read-only conversation result links', () => {
  const conversation = '00000000-0000-4000-8000-000000000123'
  const item = '00000000-0000-4000-8000-000000000456'
  const base = `/conversations/${conversation}`
  const allowed = [
    `${base}?result=compute&compute_task=${item}`,
    `${base}?result=plot&plot_run=${item}`,
    `${base}?result=tables&table_run=${item}`,
  ]
  const disallowed = [
    `${base}?result=unknown&id=${item}`,
    `${base}?result=compute&plot_run=${item}`,
    `${allowed[1]}&extra=1`,
    '/settings',
  ]
  const text = [...allowed, ...disallowed].map((url, index) => `[Result ${index}](${url})`).join('\n\n')
  const links = mount(MarkdownAnswer, { props: { text } }).findAll('a')
  expect(links.map(link => link.attributes('href'))).toEqual(allowed)
  expect(links.every(link => !link.attributes('target'))).toBe(true)
})

it('links to exact run artifact previews and downloads even with Markdown padding', () => {
  const run = '3e007237-c5e1-46d6-96af-81e845fbe9d9'
  const artifact = 'f2ea5a6b-7526-48b9-89ad-267062944776'
  const path = `/api/v1/runs/${run}/artifacts/${artifact}/content`
  const download = `${path}?download=1`
  const text = [
    `[Preview]( ${path} ) · [Download PNG]( ${download} )`,
    `[Not an artifact]( /api/v1/runs/bad/artifacts/${artifact}/content )`,
    `[Wrong endpoint]( ${path}/edit )`,
    `[Extra query]( ${download}&extra=1 )`,
    `[Fragment]( ${path}#another )`,
    '[An arbitrary API link]( /api/v1/users/me )',
    '[A malicious link]( javascript:alert%281%29 )',
  ].join('\n\n')
  const wrapper = mount(MarkdownAnswer, { props: { text } })
  const links = wrapper.findAll('a')
  expect(links.map(link => [link.text(), link.attributes('href')])).toEqual([
    ['Preview', path],
    ['Download PNG', download],
  ])
  expect(links.every(link => link.attributes('rel') === 'noopener noreferrer')).toBe(true)
  expect(wrapper.text()).toContain('[Wrong endpoint]')
})

it('resolves catalog citations locally and preserves historical versions', () => {
  const path = '/catalogs/890c6a5c-1e1a-43b1-b475-0ce24e8b61a9'
  const text = '[当前](' + path + ') [历史](https://sky-dy.example' + path + '?version=1)'
  const wrapper = mount(MarkdownAnswer, { props: { text } })
  expect(wrapper.findAll('a').map(a => a.attributes('href'))).toEqual([path, path + '?version=1'])
})
