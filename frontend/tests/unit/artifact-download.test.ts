import { afterEach, beforeEach, describe, expect, it, type Mock, vi } from 'vitest'
import { ARTIFACT_BLOB_RETAIN_MS, ARTIFACT_DOWNLOAD_TIMEOUT_MS, downloadArtifact } from '../../src/utils/artifactDownload'
import { sessionFetch } from '../../src/session-http'

vi.mock('../../src/session-http', () => ({ sessionFetch: vi.fn() }))

const source = '/api/v1/runs/run/artifacts/file/content?download=1'
let click: Mock<() => void>
let revoke: ReturnType<typeof vi.fn>
beforeEach(() => {
  vi.useFakeTimers()
  revoke = vi.fn()
  vi.stubGlobal('URL', Object.assign(class extends URL {}, {
    createObjectURL: vi.fn(() => 'blob:artifact-test'),
    revokeObjectURL: revoke,
  }))
  click = vi.fn(function (this: HTMLAnchorElement) {
    expect(this.isConnected).toBe(true)
    expect(this.download).toBe('研究报告.pdf')
    expect(this.href).toBe('blob:artifact-test')
    expect(revoke).not.toHaveBeenCalled()
  })
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(click)
})
afterEach(() => {
  vi.clearAllTimers()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

describe('authenticated artifact downloads', () => {
  it('retains the URL after browser dispatch and removes only the temporary link', async () => {
    const bytes = new Uint8Array([37, 80, 68, 70])
    vi.mocked(sessionFetch).mockResolvedValue(new Response(bytes, {
      headers: { 'Content-Type': 'application/pdf' },
    }))
    await downloadArtifact(source, '研究报告.pdf', { mediaType: 'application/pdf', sizeBytes: bytes.length })
    expect(sessionFetch).toHaveBeenCalledWith(source, { signal: expect.any(AbortSignal) })
    expect(click).toHaveBeenCalledTimes(1)
    expect(document.querySelector('a[download="研究报告.pdf"]')).toBeNull()
    await vi.advanceTimersByTimeAsync(ARTIFACT_BLOB_RETAIN_MS - 1)
    expect(revoke).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(revoke).toHaveBeenCalledExactlyOnceWith('blob:artifact-test')
  })

  it.each([
    { status: 403, body: 'permission denied', type: 'application/json', size: 17, code: 'download_failed' },
    { status: 200, body: '<html>login</html>', type: 'text/html', size: 18, code: 'download_invalid' },
    { status: 206, body: '%PDF', type: 'application/pdf', size: 4, code: 'download_invalid' },
    { status: 200, body: '%PDF', type: 'application/pdf', size: 8, code: 'download_invalid' },
    { status: 200, body: '', type: 'application/pdf', size: 4, code: 'download_invalid' },
  ])('rejects failed, wrong-format or incomplete bytes ($status $type $size)', async ({ status, body, type, size, code }) => {
    vi.mocked(sessionFetch).mockResolvedValue(new Response(body, { status, headers: { 'Content-Type': type } }))
    await expect(downloadArtifact(source, '研究报告.pdf', { mediaType: 'application/pdf', sizeBytes: size })).rejects.toMatchObject({ code })
    expect(click).not.toHaveBeenCalled()
    expect(URL.createObjectURL).not.toHaveBeenCalled()
  })

  it('retains progress during an active transfer whose duration exceeds the stall timeout', async () => {
    let stream!: ReadableStreamDefaultController<Uint8Array>
    let signal: AbortSignal | null | undefined
    vi.mocked(sessionFetch).mockImplementationOnce(async (_, init) => {
      signal = init?.signal
      return new Response(new ReadableStream<Uint8Array>({
        start(controller) {
          stream = controller
          signal?.addEventListener('abort', () => controller.error(new DOMException('Abort', 'AbortError')), { once: true })
        },
      }), { headers: { 'Content-Type': 'application/pdf' } })
    })
    const completed = downloadArtifact(source, '研究报告.pdf', { mediaType: 'application/pdf', sizeBytes: 4 })
    await vi.advanceTimersByTimeAsync(ARTIFACT_DOWNLOAD_TIMEOUT_MS - 1)
    stream.enqueue(new Uint8Array([37, 80]))
    await vi.advanceTimersByTimeAsync(ARTIFACT_DOWNLOAD_TIMEOUT_MS - 1)
    expect(signal?.aborted).toBe(false)
    expect(click).not.toHaveBeenCalled()
    stream.enqueue(new Uint8Array([68, 70]))
    stream.close()
    await completed
    expect(click).toHaveBeenCalledTimes(1)
    const blob = vi.mocked(URL.createObjectURL).mock.calls[0]![0] as Blob
    expect(blob.size).toBe(4)
    expect(blob.type).toBe('application/pdf')
  })

  it('aborts stalled response bodies and allows another request', async () => {
    let signal: AbortSignal | null | undefined
    vi.mocked(sessionFetch).mockImplementationOnce(async (_, init) => {
      signal = init?.signal
      return new Response(new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(new Uint8Array([37, 80]))
          signal?.addEventListener('abort', () => controller.error(new DOMException('Abort', 'AbortError')), { once: true })
        },
      }), { headers: { 'Content-Type': 'application/pdf' } })
    })
    const rejected = expect(downloadArtifact(source, '研究报告.pdf')).rejects.toMatchObject({ code: 'download_timeout' })
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(ARTIFACT_DOWNLOAD_TIMEOUT_MS)
    await rejected
    expect(signal?.aborted).toBe(true)
    expect(click).not.toHaveBeenCalled()
    vi.mocked(sessionFetch).mockResolvedValueOnce(new Response('%PDF', { headers: { 'Content-Type': 'application/pdf' } }))
    await downloadArtifact(source, '研究报告.pdf')
    expect(click).toHaveBeenCalledTimes(1)
  })
})
