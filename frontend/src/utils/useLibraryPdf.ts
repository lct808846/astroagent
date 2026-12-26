import { shallowRef, watch, type WatchSource } from 'vue'
import { identityUser } from '../identity-state'

export function useLibraryPdf(record: WatchSource) {
  const pdf = shallowRef<{ id: string; file: Blob; page: number }>()
  const pageKey = (id: string) => 'astroagent.library.page:' + identityUser.value?.id + ':' + id

  function openPdf(id: string, file: Blob) {
    let page = 1
    try {
      const saved = Number(localStorage.getItem(pageKey(id)))
      if (Number.isSafeInteger(saved) && saved > 0) page = saved
    } catch { /* Storage may be disabled. */ }
    pdf.value = { id, file, page }
  }

  function rememberPage(page: number) {
    if (!pdf.value) return
    try { localStorage.setItem(pageKey(pdf.value.id), String(page)) } catch { /* Optional preference. */ }
  }

  function closePdf() { pdf.value = undefined }
  watch(record, closePdf)
  return { pdf, openPdf, rememberPage, closePdf }
}
