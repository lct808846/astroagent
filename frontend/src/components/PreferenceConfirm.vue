<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { useI18n } from '../stores/locale'
const { bi } = useI18n()
const dialog = ref<HTMLDialogElement>()
const question = ref('')
let resolve: ((accepted: boolean) => void) | undefined
function finish(accepted: boolean) {
  resolve?.(accepted)
  resolve = undefined
  dialog.value?.close()
}
function ask(text: string) {
  if (!dialog.value || resolve) return Promise.resolve(false)
  question.value = text
  dialog.value.showModal()
  return new Promise<boolean>(done => { resolve = done })
}
onBeforeUnmount(() => finish(false))
defineExpose({ ask })
</script>
<template>
  <dialog ref="dialog" class="project-dialog" :aria-label="question" @cancel.prevent="finish(false)">
    <div class="dialog-header"><h2>{{ bi('确认操作', 'Confirm') }}</h2></div>
    <div class="project-form">
      <p>{{ question }}</p>
      <div class="dialog-actions">
        <button type="button" autofocus @click="finish(false)">{{ bi('取消','Cancel') }}</button>
        <button type="button" class="button-primary" @click="finish(true)">{{ bi('继续','Continue') }}</button>
      </div>
    </div>
  </dialog>
</template>
