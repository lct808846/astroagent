<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { apiUrl } from '../api'
import { papersApi, triggerBlobDownload } from '../api/papers'
import { sessionFetch } from '../session-http'
import { useI18n } from '../stores/locale'
import { takePdfReaderPreview } from '../utils/pdfReaderHandoff'

const PdfCanvas = defineAsyncComponent(() => import('../components/PaperMobilePdf.vue'))
const route = useRoute()
const router = useRouter()
const { bi } = useI18n()
const blob = shallowRef<Blob>()
const textLines = ref<string[]>([])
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
const kbProjectId = computed(() => typeof route.query.project === 'string' && id.test(route.query.project) ? route.query.project : '')
const kbDocumentId = computed(() => typeof route.query.document === 'string' && id.test(route.query.document) ? route.query.document : '')
const kbVersionId = computed(() => typeof route.query.version === 'string' && id.test(route.query.version) ? route.query.version : '')
const targetPage = computed(() => {
  const n = Number(route.query.page)
  return Number.isSafeInteger(n) && n >= 1 ? n : undefined
})
const targetLineStart = computed(() => {
  const n = Number(route.query.lineStart)
  return Number.isSafeInteger(n) && n >= 1 ? n : 0
})
const targetLineEnd = computed(() => {
  const n = Number(route.query.lineEnd)
  return Number.isSafeInteger(n) && n >= 1 ? n : targetLineStart.value
})
const isStaleVersion = computed(() => route.query.stale === '1' || route.query.stale === 'true')
const hasKnowledgeSource = computed(() => Boolean(kbProjectId.value && kbDocumentId.value && kbVersionId.value))
const hasSource = computed(() => 'paper' in route.query || 'job' in route.query || hasKnowledgeSource.value)

watch([paperId, jobId, kbProjectId, kbDocumentId, kbVersionId, hasSource, previewKey, retry], async ([paper, job, pid, did, vid, fromSource, key], _, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  blob.value = undefined
  textLines.value = []
  filename.value = ''
  canDownload.value = false
  failed.value = false
  downloadFailed.value = false
  loading.value = false
  artifactReturn.value = ''
  if (!fromSource) {
    const localPreview = key ? takePdfReaderPreview(key) : undefined
    if (localPreview) {
      blob.value = localPreview.blob
      filename.value = localPreview.filename
      artifactReturn.value = localPreview.returnTo
    }
    return
  }
  if (pid && did && vid) {
    loading.value = true
    artifactReturn.value = `/projects/${pid}`
    try {
      const resp = await sessionFetch(
        apiUrl(`/api/v1/projects/${encodeURIComponent(pid)}/documents/${encodeURIComponent(did)}/versions/${encodeURIComponent(vid)}/content`),
        { cache: 'no-store' },
      )
      if (!resp.ok) throw new Error(String(resp.status))
      const ct = (resp.headers.get('content-type') || '').toLowerCase()
      const disp = resp.headers.get('content-disposition') || ''
      const match = disp.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i)
      const fetchedName = match ? decodeURIComponent(match[1]!) : 'document'
      if (!current) return
      filename.value = fetchedName
      canDownload.value = true
      if (ct.includes('pdf')) {
        blob.value = await resp.blob()
      } else {
        const text = await resp.text()
        if (!current) return
        textLines.value = text.split(/\r?\n/)
        blob.value = new Blob([text], { type: ct || 'text/plain;charset=utf-8' })
        if (targetLineStart.value > 0) {
          await nextTick()
          document.getElementById(`kb-line-${targetLineStart.value}`)?.scrollIntoView({ block: 'center' })
        }
      }
    } catch {
      if (current) failed.value = true
    } finally {
      if (current) loading.value = false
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
  textLines.value = []
  filename.value = file.name
  blob.value = file
  canDownload.value = true
}

async function download() {
  if (!blob.value || !canDownload.value || downloading.value) return
  if (!hasSource.value || hasKnowledgeSource.value) { triggerBlobDownload(blob.value, filename.value || 'document'); return }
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
        <h1>{{ textLines.length ? bi('资料定位阅读器', 'Document Evidence Reader') : bi('PDF 阅读器', 'PDF Reader') }}</h1>
        <p v-if="filename" :title="filename">{{ filename }}<template v-if="targetPage"> · p.{{ targetPage }}</template><template v-else-if="targetLineStart"> · L{{ targetLineStart }}<template v-if="targetLineEnd > targetLineStart">-{{ targetLineEnd }}</template></template></p>
      </div>
      <div class="pdf-reader-actions">
        <input ref="picker" type="file" accept="application/pdf,.pdf" hidden @change="chooseFile" />
        <button type="button" @click="picker?.click()">{{ bi('打开文件', 'Open file') }}</button>
        <button v-if="canDownload" type="button" :disabled="downloading" @click="download">{{ bi('下载', 'Download') }}</button>
      </div>
    </header>
    <p v-if="isStaleVersion" class="pdf-reader-stale-banner" role="status">
      {{ bi('提示：此引用指向历史文档版本，项目中已存在更新版本。', 'Note: This citation points to a previous document version; a newer version exists in the project.') }}
    </p>
    <p v-if="downloadFailed" class="pdf-reader-download-error" role="alert">{{ bi('无法下载原文件。请检查下载权限后再试。', 'Could not download the original. Check your download permission and retry.') }}</p>
    <div v-if="textLines.length" class="pdf-reader-text-view" tabindex="0">
      <div
        v-for="(line, idx) in textLines"
        :id="`kb-line-${idx + 1}`"
        :key="idx"
        class="pdf-reader-text-line"
        :class="{ 'is-highlighted': targetLineStart > 0 && idx + 1 >= targetLineStart && idx + 1 <= targetLineEnd }"
      >
        <span class="pdf-reader-line-no">{{ idx + 1 }}</span>
        <span class="pdf-reader-line-text">{{ line || ' ' }}</span>
      </div>
    </div>
    <PdfCanvas v-else-if="blob" :file="blob" :initial-page="targetPage" standalone />
    <div v-else class="pdf-reader-empty" :aria-busy="loading">
      <p v-if="loading" role="status">{{ bi('正在加载文档…', 'Loading document…') }}</p>
      <template v-else-if="failed">
        <p role="alert">{{ bi('无法打开这份文档。链接可能已失效，或当前账号无权查看。', 'Could not open this document. The link may have expired or your account may not have access.') }}</p>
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
.pdf-reader-stale-banner { margin: 0; padding: 8px 16px; background: color-mix(in srgb, var(--warning, #d97706) 14%, var(--surface-card)); border-bottom: 1px solid var(--line); font-size: 13px; }
.pdf-reader-text-view { flex: 1; overflow: auto; padding: 14px 18px; font-family: var(--font-mono); font-size: 13px; line-height: 1.65; background: var(--surface-card); }
.pdf-reader-text-line { display: grid; grid-template-columns: 48px minmax(0, 1fr); gap: 12px; padding: 1px 8px; border-radius: 4px; }
.pdf-reader-text-line.is-highlighted { background: color-mix(in srgb, var(--accent) 18%, transparent); }
.pdf-reader-line-no { color: var(--muted); text-align: right; user-select: none; }
.pdf-reader-line-text { white-space: pre-wrap; overflow-wrap: anywhere; }
.pdf-reader-empty { display: grid; flex: 1; place-content: center; justify-items: center; gap: 12px; padding: 16px; text-align: center; }
.pdf-reader-empty svg { width: 36px; height: 36px; color: var(--accent); }
.pdf-reader-empty :is(h2,p) { margin: 0; }
.pdf-reader-empty p { color: var(--muted); }
.pdf-reader-download-error { margin: 0; padding: 8px 16px; }
@media (max-width: 480px) { .pdf-reader-header { gap: 6px; padding-inline: 8px; } .pdf-reader-actions button { padding-inline: 7px; } .pdf-reader-back span { position: absolute; clip-path: inset(50%); } }
</style>
