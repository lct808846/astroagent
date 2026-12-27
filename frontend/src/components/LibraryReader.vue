<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { apiUrl } from '../api'
import { root, type LibraryFile } from '../api/library'
import { sessionFetch } from '../session-http'
import { useI18n } from '../stores/locale'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import UiSelect from './UiSelect.vue'
import StatusNotice from './StatusNotice.vue'

const emit = defineEmits<{ openPdf: [id: string, file: Blob] }>()
const props = withDefaults(defineProps<{ files: LibraryFile[]; scope?: 'public' | 'private' | 'submission'; primary?: boolean }>(), { scope: 'public' })
const { bi, intlLocale } = useI18n()
const selected = ref('')
const file = computed(() => props.files.find(f => f.id === selected.value)
  ?? (props.primary ? props.files.find(f => f.format === 'pdf') : undefined) ?? props.files[0])
function fileSize(bytes: number) {
  const unit = bytes >= 1048576 ? 'MiB' : 'KiB'
  const size = bytes / (unit === 'MiB' ? 1048576 : 1024)
  return size.toLocaleString(intlLocale.value, { maximumFractionDigits: 2 }) + ' ' + unit
}
const choices = computed(() => props.files.map(f => ({
  value: f.id, label: f.format.toUpperCase() + ' · ' + fileSize(f.size),
})))
const dialog = ref<HTMLDialogElement>()
const chapters = ref<string[]>([])
const chapter = ref(0)
const font = ref(18)
const text = ref('')
const error = ref('')
const loading = ref(false)
let controller: AbortController | undefined
function clear() {
  controller?.abort()
  text.value = ''
  chapters.value = []
  loading.value = false
}
watch(() => file.value?.id, () => { dialog.value?.close(); clear() })
onBeforeUnmount(clear)

async function read(download = false, index = 0) {
  if (!file.value) return
  controller?.abort()
  const job = controller = new AbortController()
  const current = file.value
  loading.value = true
  try {
    const url = root + '/files/' + current.id + (download ? '/download' : '/preview')
    const response = await sessionFetch(apiUrl(url + '?scope=' + props.scope + '&chapter=' + index), { signal: job.signal })
    if (!response.ok) throw new Error(bi('无法读取此文件。', 'The file is unavailable.'))
    if (download) {
      const blob = await response.blob()
      if (job.signal.aborted) return
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = current.id + '.' + current.format
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 1000)
      return
    }
    if (current.format === 'pdf') {
      const blob = await response.blob()
      if (job.signal.aborted) return
      emit('openPdf', props.scope + ':' + current.id, blob)
      return
    }
    const data = await response.json()
    if (job.signal.aborted) return
    chapters.value = data.chapters
    chapter.value = index
    text.value = data.text
    if (!job.signal.aborted && !dialog.value?.open) dialog.value?.showModal()
  } catch (e) {
    if (!job.signal.aborted) error.value = (e as Error).message
  } finally {
    if (!job.signal.aborted) loading.value = false
  }
}
</script>

<template>
  <div v-if="file" :class="{ 'ui-pill-list': !$slots.controls }">
    <slot name="controls" :read="read" :loading="loading" :size="fileSize(file.size)">
      <UiSelect v-if="files.length > 1" :model-value="file.id" :options="choices" :aria-label="bi('格式', 'Format')" @change="selected = $event" />
      <span v-else class="ui-pill ui-pill-neutral">{{ choices[0].label }}</span>
      <button type="button" :class="{ 'button-primary': primary }" :disabled="loading" @click="read()">{{ file.format === 'pdf' ? bi('阅读 PDF', 'Read PDF') : bi('在线阅读', 'Read online') }}</button>
      <button type="button" :class="{ 'button-secondary': primary }" :disabled="loading" @click="read(true)">{{ bi('下载', 'Download') }} {{ file.format.toUpperCase() }}</button>
    </slot>
    <StatusNotice v-model:message="error" />
    <dialog v-if="file.format !== 'pdf'" ref="dialog" class="catalog-modal-dialog is-xl" :aria-label="bi('在线阅读', 'Reader')" @close="clear">
      <header class="catalog-modal-header">
        <div v-if="chapters.length" class="ui-pill-list">
          <UiSelect :model-value="chapter" :disabled="loading" :aria-label="bi('目录', 'Contents')" :options="chapters.map((label, value) => ({ label, value }))" @change="read(false, $event)" />
          <button :disabled="!chapter || loading" @click="read(false, chapter - 1)">{{ bi('上一章', 'Previous') }}</button>
          <button :disabled="chapter + 1 >= chapters.length || loading" @click="read(false, chapter + 1)">{{ bi('下一章', 'Next') }}</button>
          <button :disabled="font <= 14" @click="font -= 2">A−</button>
          <button :disabled="font >= 32" @click="font += 2">A+</button>
        </div>
        <button type="button" @click="closeDialogWithMotion(dialog)">{{ bi('关闭', 'Close') }}</button>
      </header>
      <article :key="chapter" :style="{ fontSize: font + 'px' }">{{ text }}</article>
    </dialog>
  </div>
</template>

<style scoped>
article { white-space: pre-wrap; overflow: auto; padding: var(--pane-padding); line-height: 1.85; width: min(100%, 76ch); margin-inline: auto; overflow-wrap: anywhere }
dialog[open] { height: min(86dvh, 820px) }
header { flex-wrap: wrap }
header > div { max-width: 100% }
</style>
