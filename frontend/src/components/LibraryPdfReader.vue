<script setup lang="ts">
import { defineAsyncComponent, onMounted, ref } from 'vue'
import { useI18n } from '../stores/locale'

const PaperInteractivePdf = defineAsyncComponent(() => import('./PaperInteractivePdf.vue'))
defineProps<{ title: string; pdf: { file: Blob; page: number } }>()
defineEmits<{ close: []; page: [page: number] }>()
const { bi } = useI18n()
const back = ref<HTMLButtonElement>()
const viewer = ref<InstanceType<typeof PaperInteractivePdf>>()
onMounted(() => back.value?.focus({ preventScroll: true }))
defineExpose({ findExcerpt: (page: number, text: string) => viewer.value?.findExcerpt(page, text) })
</script>

<template>
  <section class="library-pdf" :aria-label="title" @keydown.esc.stop="$emit('close')">
    <header>
      <button ref="back" type="button" @click="$emit('close')">← {{ bi('返回详情', 'Details') }}</button>
      <strong :title="title">{{ title }}</strong>
      <slot />
    </header>
    <PaperInteractivePdf ref="viewer" reading :file="pdf.file" :initial-page="pdf.page" @page-change="$emit('page', $event)" />
  </section>
</template>

<style scoped>
.library-pdf {
  min-width: 0;
  min-height: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  background: var(--paper);
  overflow: hidden;
}
header {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--line);
  font-size: var(--r2-small);
}
strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
header :deep(button) { flex: none; font-size: inherit; }
@media (max-width: 980px) {
  .library-pdf :deep(button) { min-height: 44px; min-width: 44px }
}
</style>
