import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
import { ApiError, request } from '../../src/api'
import { usePdfTranslation } from '../../src/utils/usePdfTranslation'
import type { components } from '../../src/types/generated'

vi.mock('../../src/api', async importOriginal => ({
  ...await importOriginal<typeof import('../../src/api')>(),
  request: vi.fn(),
}))

const profile = ref<components['schemas']['Profile']>()
vi.mock('../../src/stores/translationProfile', () => ({useTranslationProfile: () => ({profile})}))
const mockedRequest = vi.mocked(request)
type Result = components['schemas']['PdfTranslationResponse']
function response(state: 'running' | 'complete' | null): Result {
  return {
    page: 1, model: 'synthetic', cached: true, empty: false,
    blocks: [{ source: 'A star', translation: '一颗恒星' }],
    job: state ? { first: 1, last: 1, state, remaining: state === 'running' ? [1] : [], failed: [], skipped: [], message: '' } : null,
  }
}

let wrapper: ReturnType<typeof mount> | undefined
let api: ReturnType<typeof usePdfTranslation>
async function setup() {
  wrapper = mount(defineComponent({ setup() {
    api = usePdfTranslation('private:synthetic', 1)
    return () => h('div')
  } }))
  api.mode.value = 'parallel'
  api.count.value = 1
  await nextTick()
  await vi.advanceTimersByTimeAsync(160)
}

beforeEach(() => { vi.useFakeTimers(); localStorage.clear(); profile.value = undefined; mockedRequest.mockReset() })
afterEach(() => { wrapper?.unmount(); vi.useRealTimers(); localStorage.clear() })

it('keeps completed passages during a lost status request, then resumes polling', async () => {
  mockedRequest.mockResolvedValueOnce(response('running'))
    .mockRejectedValueOnce(new ApiError('connection_lost', '连接中断'))
    .mockResolvedValueOnce(response('complete'))
  await setup()
  expect(api.active.value).toBe(true)
  await vi.advanceTimersByTimeAsync(1600)
  expect(api.result.value?.blocks[0].translation).toBe('一颗恒星')
  expect(api.active.value).toBe(true)
  await vi.advanceTimersByTimeAsync(1500)
  expect(api.job.value?.state).toBe('complete')
  expect(api.error.value).toBe('')
  expect(mockedRequest.mock.calls.map(call => (call[2] as { action: string }).action)).toEqual(['status', 'status', 'status'])
})

it('checks status after a lost start receipt instead of submitting the task again', async () => {
  mockedRequest.mockResolvedValueOnce(response(null))
    .mockRejectedValueOnce(new ApiError('connection_lost', '连接中断'))
    .mockResolvedValueOnce(response('complete'))
  await setup()
  await api.run('start', 1, 1)
  await vi.advanceTimersByTimeAsync(1500)
  expect(api.job.value?.state).toBe('complete')
  expect(mockedRequest.mock.calls.map(call => (call[2] as { action: string }).action)).toEqual(['status', 'start', 'status'])
})

it('clears stale translation if file access is revoked, without looping requests', async () => {
  mockedRequest.mockResolvedValueOnce(response('running'))
    .mockRejectedValueOnce(new ApiError('not_found', '文件不可访问', 404))
  await setup()
  await vi.advanceTimersByTimeAsync(1600)
  expect(api.result.value).toBeUndefined()
  await vi.advanceTimersByTimeAsync(20000)
  expect(mockedRequest).toHaveBeenCalledTimes(2)
})


it('preserves completed cached translations when personal terminology changes', async () => {
  profile.value = {revision: 1, model: '', target: 'zh', auto: true, bilingual: true, terms: []}
  mockedRequest.mockResolvedValueOnce({...response('complete'), cache_id: 'previous'})
    .mockResolvedValueOnce({...response('complete'), cache_id: 'updated'})
  await setup()
  profile.value = {...profile.value, revision: 2, terms: [{target: 'zh', source: 'star', translation: '恒星'}]}
  await nextTick()
  await vi.advanceTimersByTimeAsync(2000)
  expect(api.result.value?.blocks[0].translation).toBe('一颗恒星')
  expect(mockedRequest).toHaveBeenCalledTimes(1)
  await api.run('start', 1, 1)
  expect((mockedRequest.mock.calls[1][2] as {cache_id?: string}).cache_id).toBeUndefined()
})
