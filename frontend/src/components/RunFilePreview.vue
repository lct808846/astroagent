<script setup lang="ts">
import { type Component, ref, shallowRef, watch } from 'vue'
import { apiUrl } from '../api'
import { sessionFetch } from '../session-http'
import { useI18n } from '../stores/locale'
import CanvasTable, { type TableSample } from './CanvasTable.vue'
import DeckPreview from './DeckPreview.vue'
import StatusNotice from './StatusNotice.vue'

const PdfPreview = shallowRef<Component>()
const props = defineProps<{ url: string; format: string; sheetUrl?: string }>()
const { bi } = useI18n()
const pdf = shallowRef<Blob>()
const table = shallowRef<TableSample>()
const text = ref('')
const error = ref('')
const loading = ref(false)

watch(() => [props.url, props.format], async (_, __, onCleanup) => {
  const controller = new AbortController()
  const { signal } = controller
  onCleanup(() => controller.abort())
  pdf.value = table.value = undefined
  loading.value = false
  text.value = error.value = ''
  const isPdf = props.format === 'PDF'
  const isTable = ['XLSX', 'CSV', 'TSV'].includes(props.format)
  if (!isTable && !isPdf && !['DOCX', 'PPTX'].includes(props.format)) return
  loading.value = true
  try {
    const [res, viewer] = await Promise.all([
      sessionFetch(apiUrl(props.url + (isPdf ? '' : '?preview_text=true')), { signal }),
      isPdf ? import('./PaperMobilePdf.vue') : undefined,
    ])
    if (!res.ok) throw new Error(String(res.status))
    const blob = await res.blob()
    if (isPdf) {
      if ((await blob.slice(0, 5).text()) !== '%PDF-') throw new Error('Invalid PDF')
      if (!signal.aborted && viewer) {
        PdfPreview.value = viewer.default
        pdf.value = blob
      }
    } else {
      if (!blob.type.startsWith('text/plain')) throw new Error('Invalid preview')
      const body = await blob.text()
      if (signal.aborted) return
      if (isTable) {
        const sample = JSON.parse(body)
        if (!Array.isArray(sample?.sheets) || !sample.sheets.length) throw new Error('Invalid table')
        table.value = sample
      } else text.value = body
    }
  } catch {
    if (!signal.aborted) error.value = bi('无法预览此文件，请下载原件查看。', 'Preview unavailable. Download the original file.')
  } finally {
    if (!signal.aborted) loading.value = false
  }
}, { immediate: true })
</script>

<template>
  <StatusNotice v-if="error" :message="error" />
  <p v-else-if="loading" class="ui-empty-inline" role="status">{{ bi('正在加载预览…', 'Loading preview…') }}</p>
  <PdfPreview v-else-if="pdf && PdfPreview" class="run-pdf" :file="pdf" standalone chain-scroll />
  <CanvasTable v-else-if="table" :sample="table" />
  <DeckPreview v-else-if="text && format === 'PPTX'" :text="text" :sheet-url="sheetUrl" />
  <div v-else-if="text" class="run-text">{{ text }}</div>
  <p v-else class="ui-empty-inline">{{ bi('请下载原文件查看。', 'Download the file to view it.') }}</p>
</template>

<style scoped>
.run-pdf { flex: none; height: min(58vh, 640px); }
.run-text { max-height: 52vh; overflow: auto; padding: var(--space-4); white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; }
</style>
