interface PendingPdf { key: string; blob: Blob; filename: string; returnTo: string }
let pending: PendingPdf | undefined

// Keep a single private preview in this tab only; never stash bytes in browser storage.
export function stagePdfReaderPreview(blob: Blob, filename: string, returnTo: string): string {
  const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
  pending = { key, blob, filename, returnTo }
  return key
}

export function takePdfReaderPreview(key: string): PendingPdf | undefined {
  if (pending?.key !== key) return undefined
  const result = pending
  pending = undefined
  return result
}
