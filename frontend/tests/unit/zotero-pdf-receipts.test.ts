import { flushPromises, shallowMount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import PrivateLibraryFiles from '../../src/components/PrivateLibraryFiles.vue'
import { literatureApi } from '../../src/api/literature'
import { request } from '../../src/api'
import type { LiteratureItem } from '../../src/types'
import { setActiveLocale } from '../../src/stores/locale'

vi.mock('../../src/api', async importOriginal => ({
  ...await importOriginal<typeof import('../../src/api')>(),
  request: vi.fn(),
}))
vi.mock('../../src/api/literature', async importOriginal => ({
  ...await importOriginal<typeof import('../../src/api/literature')>(),
  literatureApi: { fetchFulltext: vi.fn() },
}))

afterEach(() => {
  vi.clearAllMocks()
  setActiveLocale('zh-CN')
})

it('keeps successful PDFs and offers one independent Zotero retry, with per-file failure details', async () => {
  setActiveLocale('zh-CN')
  const original = { id: 'en', format: 'pdf', book: { title: 'Original' } }
  const translated = { id: 'zh', format: 'pdf', book: { title: '中文译文' } }
  const state = (files: unknown[]) => ({ files, links: [], classification: null })
  vi.mocked(request).mockResolvedValueOnce(state([original]))
    .mockResolvedValueOnce(state([original, translated]))
    .mockResolvedValueOnce(state([original, translated]))
  vi.mocked(literatureApi.fetchFulltext).mockResolvedValueOnce({
    item_id: 'paper',
    file_id: 'en',
    duplicate: false,
    files: [
      { file_id: 'en', duplicate: true, filename: 'Original.pdf', attachment_key: 'ENPDF1' },
      { file_id: 'zh', duplicate: false, filename: '中文译文.pdf', attachment_key: 'ZHPDF1' },
    ],
    failures: [
      { attachment_key: 'bad', filename: 'Broken.pdf', code: 'library_invalid',
        message: '无法解析文档', retryable: false },
    ],
  }).mockResolvedValueOnce({
    item_id: 'paper',
    file_id: 'en',
    duplicate: true,
    files: [
      { file_id: 'en', duplicate: true, filename: 'Original.pdf' },
      { file_id: 'zh', duplicate: true, filename: '中文译文.pdf' },
    ],
    failures: [],
  })
  const item = { id: 'paper', arxiv_id: '2404.12255', external_refs: { zotero_item_key: 'PARENT1' } } as unknown as LiteratureItem
  const wrapper = shallowMount(PrivateLibraryFiles, {
    props: { item, shared: false },
    global: { stubs: ['RouterLink'] },
  })
  try {
    await flushPromises()
    expect(wrapper.get('.file-starters button').text()).toBe('同步 Zotero 附件')
    await wrapper.get('.file-starters button').trigger('click')
    await flushPromises()
    expect(literatureApi.fetchFulltext).toHaveBeenCalledWith('paper', 'auto')
    expect(wrapper.findComponent({ name: 'SuccessToast' }).props('message')).toBe('PDF 新增 1 份，已存在 1 份')
    expect(wrapper.findComponent({ name: 'StatusNotice' }).props('message')).toContain('1 份附件未保存：Broken.pdf · 无法解析文档')
    expect(wrapper.findAllComponents({ name: 'LibraryReader' })).toHaveLength(2)
    expect(wrapper.emitted('changed')).toHaveLength(1)
    await wrapper.get('.file-starters button').trigger('click')
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SuccessToast' }).props('message')).toBe('PDF 新增 0 份，已存在 2 份')
    expect(wrapper.findComponent({ name: 'StatusNotice' }).props('message')).toBe('')
    expect(wrapper.findAllComponents({ name: 'LibraryReader' })).toHaveLength(2)
    expect(wrapper.emitted('changed')).toHaveLength(2)
  } finally { wrapper.unmount() }
})
