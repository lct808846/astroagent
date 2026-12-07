<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, ApiError } from '../api'
import { BRAND } from '../i18n/brand'
import { useI18n } from '../stores/locale'
import type { Turn } from '../types'
import MarkdownAnswer from './MarkdownAnswer'
import StatusNotice from './StatusNotice.vue'

const props = defineProps<{ conversationId: string }>()
const { bi, intlLocale } = useI18n()
const turns = ref<Turn[]>([])
const loading = ref(true)
const failed = ref(false)
const missing = ref(false)
const noticeVisible = ref(false)
const attempt = ref(0)

watch([() => props.conversationId, attempt], async ([id], _, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  turns.value = []
  loading.value = true
  failed.value = false
  missing.value = false
  noticeVisible.value = false
  try {
    const bundle = await api.bundle(id)
    if (current) turns.value = bundle.turns ?? []
  } catch (error) {
    if (!current) return
    failed.value = true
    missing.value = error instanceof ApiError && error.status === 404
    noticeVisible.value = true
  } finally {
    if (current) loading.value = false
  }
}, { immediate: true })
</script>

<template>
  <div class="archive-transcript" :aria-busy="loading">
    <p v-if="loading" class="small muted" role="status">{{ bi('正在读取对话…', 'Loading conversation…') }}</p>
    <template v-else-if="failed">
      <StatusNotice v-if="noticeVisible" :title="bi('无法打开预览', 'Preview Unavailable')" :message="missing ? bi('这条对话已不存在或不可访问。', 'This conversation no longer exists or cannot be accessed.') : bi('暂时无法读取对话，请重试。', 'The conversation could not be loaded. Please try again.')" @dismiss="noticeVisible = false" />
      <button v-if="!missing" type="button" @click="attempt++">{{ bi('重新加载对话', 'Retry Loading') }}</button>
    </template>
    <div v-else-if="!turns.length" class="ui-empty-inline">
      <h3>{{ bi('这条对话还没有消息', 'No Messages in This Conversation') }}</h3>
      <p>{{ bi('归档前未保存任何消息。', 'No messages were saved before this conversation was archived.') }}</p>
    </div>
    <ol v-else class="archive-transcript-turns">
      <li v-for="turn in turns" :key="turn.turn_id" class="archive-transcript-turn">
        <article class="archive-transcript-question">
          <header>
            <strong>{{ bi('你的消息', 'Your Message') }}</strong>
            <time :datetime="turn.received_at">{{ new Date(turn.received_at).toLocaleString(intlLocale) }}</time>
          </header>
          <p v-if="turn.message">{{ turn.message }}</p>
          <ul v-if="turn.attachments?.length" class="ui-pill-list" :aria-label="bi('附件', 'Attachments')">
            <li v-for="(attachment, index) in turn.attachments" :key="`${attachment.sha256}-${index}`" class="ui-pill ui-pill-neutral">{{ attachment.filename }}</li>
          </ul>
        </article>
        <article class="archive-transcript-answer">
          <header><strong>{{ BRAND.productNameEn }}</strong></header>
          <MarkdownAnswer v-if="turn.response?.answer" :text="turn.response.answer" />
          <p v-else class="small muted">{{ bi('这条消息没有保存回复。', 'No reply was saved for this message.') }}</p>
        </article>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.archive-transcript { min-width: 0; }
.archive-transcript-turns { display: grid; gap: var(--space-4); list-style: none; padding: 0; margin: 0; }
.archive-transcript-turn { display: grid; gap: var(--space-3); min-width: 0; }
.archive-transcript-turn + .archive-transcript-turn { border-top: 1px solid var(--line); padding-top: var(--space-4); }
.archive-transcript-turn article { min-width: 0; padding: var(--space-3); overflow-wrap: anywhere; }
.archive-transcript-question { border-radius: var(--radius-control); background: var(--soft); }
.archive-transcript-question p { white-space: pre-wrap; margin: 0; }
.archive-transcript-turn header { display: flex; align-items: baseline; flex-wrap: wrap; justify-content: space-between; gap: var(--space-2); margin-bottom: var(--space-2); }
.archive-transcript-turn time { color: var(--muted); font-size: 12px; }
.archive-transcript-question ul { margin: var(--space-2) 0 0; padding: 0; list-style: none; }
.archive-transcript-answer { overflow-x: auto; }
</style>
