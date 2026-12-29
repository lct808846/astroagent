import { apiUrl } from '../api'
import { sessionFetch } from '../session-http'

export const ARTIFACT_DOWNLOAD_TIMEOUT_MS = 120_000
export const ARTIFACT_BLOB_RETAIN_MS = 30_000

export class ArtifactDownloadError extends Error {
  constructor(readonly code: 'download_timeout' | 'download_failed' | 'download_invalid') {
    super(code)
  }
}

interface AttachmentExpectation {
  mediaType?: string
  sizeBytes?: number
}

/** Keep Blob URLs alive until the browser has had time to acquire the download. */
export function saveArtifactBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename || 'artifact'
  anchor.hidden = true
  document.body.appendChild(anchor)
  try {
    anchor.click()
  } finally {
    anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), ARTIFACT_BLOB_RETAIN_MS)
  }
}

/** GET through the same authenticated session; do not download error responses as files. */
export async function downloadArtifact(url: string, filename: string, expected: AttachmentExpectation = {}) {
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), ARTIFACT_DOWNLOAD_TIMEOUT_MS)
  try {
    const res = await sessionFetch(url.startsWith('http') ? url : apiUrl(url), { signal: controller.signal })
    if (!res.ok) throw new ArtifactDownloadError('download_failed')
    const contentType = res.headers.get('content-type')?.split(';', 1)[0]?.trim().toLowerCase()
    const mediaType = expected.mediaType?.split(';', 1)[0]?.trim().toLowerCase()
    if (res.redirected
      || (contentType === 'text/html' && mediaType !== 'text/html' && !/\.html?$/i.test(filename))
      || (contentType === 'application/json' && mediaType !== 'application/json' && !/\.json$/i.test(filename))
      || (mediaType && contentType && contentType !== mediaType && contentType !== 'application/octet-stream')) {
      throw new ArtifactDownloadError('download_invalid')
    }
    const blob = await res.blob()
    if ((expected.sizeBytes !== undefined && expected.sizeBytes >= 0 && blob.size !== expected.sizeBytes)
      || (!blob.size && expected.sizeBytes !== 0)) {
      throw new ArtifactDownloadError('download_invalid')
    }
    saveArtifactBlob(blob, filename)
  } catch (error) {
    if (controller.signal.aborted) throw new ArtifactDownloadError('download_timeout')
    if (error instanceof ArtifactDownloadError) throw error
    throw new ArtifactDownloadError('download_failed')
  } finally {
    window.clearTimeout(timeout)
  }
}
