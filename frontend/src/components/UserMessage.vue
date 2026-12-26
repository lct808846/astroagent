<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { useI18n } from '../stores/locale'
import { localDate } from '../utils/scientificDisplay'
import AttachmentPreview from './AttachmentPreview.vue'
import StatusNotice from './StatusNotice.vue'
import type { ChatAttachment } from '../types'

const props = defineProps<{
  text: string
  disabled?: boolean
  attachments?: ChatAttachment[]
  timestamp?: string
  copyOnly?: boolean
}>()
defineEmits<{ edit: [text: string] }>()
const { bi, intlLocale } = useI18n()
const copied = ref(false), copying = ref(false), error = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
async function copy() {
  if (copying.value) return
  copying.value = true; copied.value = false; error.value = ''
  if (timer) clearTimeout(timer)
  try {
    await navigator.clipboard.writeText(props.text)
    copied.value = true
    timer = setTimeout(() => { copied.value = false }, 2000)
  } catch { error.value = bi('复制未完成，请选中问题文字后手动复制。', 'Copy failed. Select and copy text manually.') }
  finally { copying.value = false }
}
onBeforeUnmount(() => { if (timer) clearTimeout(timer) })
</script>

<template>
  <div class="user-message-block">
    <div v-if="attachments?.length" class="message-attachments"><AttachmentPreview v-for="(attachment, index) in attachments" :key="`${attachment.sha256}-${index}`" :attachment="attachment" /></div>
    <div class="user-message">{{ text }}</div>
    <div class="user-message-actions">
      <time v-if="timestamp" :datetime="timestamp">{{ localDate(timestamp, intlLocale, true) }}</time>
      <span v-if="copied" class="message-action-feedback" role="status">{{ bi('已复制', 'Copied') }}</span>
      <button type="button" :aria-label="bi('复制问题', 'Copy question')" :title="bi('复制问题', 'Copy question')" :disabled="copying" @click="copy"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="3" /><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" /></svg></button>
      <button v-if="!copyOnly" type="button" :aria-label="bi('编辑问题', 'Edit question')" :title="bi('编辑后作为新消息发送', 'Edit and resend as new message')" :disabled="disabled" @click="$emit('edit', text)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14.5 5.5 4 4M4 20l4.5-1 12-12a2.8 2.8 0 0 0-4-4l-12 12L4 20Zm7 0h9" /></svg></button>
    </div>
    <StatusNotice v-if="error" :title="bi('复制未完成', 'Copy Failed')" :message="error" @dismiss="error = ''" />
  </div>
</template>
