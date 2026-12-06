<script setup lang="ts">
import { computed, defineAsyncComponent, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { papersApi, triggerBlobDownload } from '../api/papers'
import { useI18n } from '../stores/locale'
import { takePdfReaderPreview } from '../utils/pdfReaderHandoff'

const PdfCanvas = defineAsyncComponent(() => import('../components/PaperMobilePdf.vue'))
const route = useRoute()
const router = useRouter()
const { bi } = useI18n()
const blob = shallowRef<Blob>()
const filename = ref('')
const canDownload = ref(false)
const loading = ref(false)
const failed = ref(false)
const downloadFailed = ref(false)
const downloading = ref(false)
const picker = ref<HTMLInputElement | null>(null)
const retry = ref(0)
const artifactReturn = ref('')
const previewKey = computed(() => typeof route.query.preview === 'string' ? route.query.preview : '')
const id = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i
const paperId = computed(() => typeof route.query.paper === 'string' && id.test(route.query.paper) ? route.query.paper : '')
const jobId = computed(() => typeof route.query.job === 'string' && id.test(route.query.job) ? route.query.job : '')
const hasSource = computed(() => 'paper' in route.query || 'job' in route.query)

watch([paperId, jobId, hasSource, previewKey, retry], async ([paper, job, fromPaper, key], _, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  blob.value = undefined
  filename.value = ''
  canDownload.value = false
  failed.value = false
  downloadFailed.value = false
  loading.value = false
  artifactReturn.value = ''
  if (!fromPaper) {
    const localPreview = key ? takePdfReaderPreview(key) : undefined
    if (localPreview) {
      blob.value = localPreview.blob
      filename.value = localPreview.filename
      artifactReturn.value = localPreview.returnTo
    }
    return
  }
  if (!paper || !job) { failed.value = true; return }
  loading.value = true
  try {
    const [{ blob: preview, filename: name }, detail] = await Promise.all([
      papersApi.previewPdfBlob(paper, job),
      papersApi.detail(paper).catch(() => undefined),
    ])
    if (!current) return
    filename.value = name || 'paper.pdf'
    canDownload.value = detail?.paper.can_download === true
    blob.value = preview
  } catch {
    if (current) failed.value = true
  } finally {
    if (current) loading.value = false
  }
}, { immediate: true })

async function chooseFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (hasSource.value || previewKey.value) await router.replace({ name: 'pdf-reader' })
  failed.value = false
  downloadFailed.value = false
  filename.value = file.name
  blob.value = file
  canDownload.value = true
}

async function download() {
  if (!blob.value || !canDownload.value || downloading.value) return
  if (!hasSource.value) { triggerBlobDownload(blob.value, filename.value); return }
  downloading.value = true
  downloadFailed.value = false
  try {
    const { blob: original, filename: name } = await papersApi.downloadPdfBlob(paperId.value, jobId.value)
    triggerBlobDownload(original, name || 'paper.pdf')
  } catch {
    downloadFailed.value = true
  } finally {
    downloading.value = false
  }
}
</script>

<template>
  <main class="pdf-reader">
    <header class="pdf-reader-header">
      <RouterLink class="pdf-reader-back" :to="artifactReturn || (paperId ? '/papers/' + paperId : '/papers')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 6-6 6 6 6" /></svg>
        <span>{{ artifactReturn ? bi('返回', 'Back') : bi('论文', 'Papers') }}</span>
      </RouterLink>
      <div class="pdf-reader-title">
        <h1>{{ bi('PDF 阅读器', 'PDF Reader') }}</h1>
        <p v-if="filename" :title="filename">{{ filename }}</p>
      </div>
      <div class="pdf-reader-actions">
        <input ref="picker" type="file" accept="application/pdf,.pdf" hidden @change="chooseFile" />
        <button type="button" @click="picker?.click()">{{ bi('打开文件', 'Open file') }}</button>
        <button v-if="canDownload" type="button" :disabled="downloading" @click="download">{{ bi('下载', 'Download') }}</button>
      </div>
    </header>
    <p v-if="downloadFailed" class="pdf-reader-download-error" role="alert">{{ bi('无法下载原文件。请检查下载权限后再试。', 'Could not download the original. Check your download permission and retry.') }}</p>
    <PdfCanvas v-if="blob" :file="blob" standalone />
    <div v-else class="pdf-reader-empty" :aria-busy="loading">
      <p v-if="loading" role="status">{{ bi('正在加载 PDF…', 'Loading PDF…') }}</p>
      <template v-else-if="failed">
        <p role="alert">{{ bi('无法打开这份 PDF。链接可能已失效，或当前账号无权查看。', 'Could not open this PDF. The link may have expired or your account may not have access.') }}</p>
        <button type="button" @click="retry++">{{ bi('重试', 'Retry') }}</button>
      </template>
      <template v-else>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" /><path d="M14 2v6h6M8 13h8m-8 4h8" /></svg>
        <h2>{{ bi('打开一份 PDF', 'Open a PDF') }}</h2>
        <p>{{ bi('文件只在当前浏览器内读取，不会上传。', 'Files are read in this browser only and are not uploaded.') }}</p>
        <button type="button" @click="picker?.click()">{{ bi('选择 PDF', 'Choose PDF') }}</button>
      </template>
    </div>
  </main>
</template>

<style scoped>
.pdf-reader { display: flex; flex-direction: column; height: 100dvh; min-height: 0; background: var(--surface-subtle); color: var(--ink); }
.pdf-reader-header { display: flex; align-items: center; gap: 12px; padding: max(10px, env(safe-area-inset-top)) 16px 10px; border-bottom: 1px solid var(--line); background: var(--surface-card); }
.pdf-reader-back { min-height: 44px; display: inline-flex; align-items: center; gap: 2px; color: inherit; text-decoration: none; white-space: nowrap; }
.pdf-reader-back svg, .pdf-reader-empty svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-linecap: round; stroke-linejoin: round; stroke-width: 1.6; }
.pdf-reader-title { flex: 1; min-width: 0; }
.pdf-reader-title h1 { margin: 0; font-size: 16px; line-height: 1.4; }
.pdf-reader-title p { margin: 2px 0 0; overflow: hidden; color: var(--muted); text-overflow: ellipsis; white-space: nowrap; font-size: 12px; }
.pdf-reader-actions { display: flex; align-items: center; flex: none; gap: 6px; }
.pdf-reader button { min-height: 44px; padding: 6px 11px; border: 1px solid var(--line); border-radius: 9px; color: var(--ink); background: var(--surface-card); cursor: pointer; white-space: nowrap; }
.pdf-reader button:disabled { cursor: wait; opacity: .6; }
.pdf-reader-empty { display: grid; flex: 1; place-content: center; justify-items: center; gap: 12px; padding: 16px; text-align: center; }
.pdf-reader-empty svg { width: 36px; height: 36px; color: var(--accent); }
.pdf-reader-empty :is(h2,p) { margin: 0; }
.pdf-reader-empty p { color: var(--muted); }
.pdf-reader-download-error { margin: 0; padding: 8px 16px; }
@media (max-width: 480px) { .pdf-reader-header { gap: 6px; padding-inline: 8px; } .pdf-reader-actions button { padding-inline: 7px; } .pdf-reader-back span { position: absolute; clip-path: inset(50%); } }
</style>
