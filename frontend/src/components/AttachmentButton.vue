<script setup lang="ts">
import { onBeforeUnmount, ref, useId, watch } from 'vue'
import { attachmentAccept } from '../api/attachments'
import { useAttachments } from '../stores/attachments'
import { useI18n } from '../stores/locale'

const props = defineProps<{
  scope: string
  disabled?: boolean
  hasProject: boolean
}>()
const emit = defineEmits<{ sources: [] }>()
const store = useAttachments()
const { bi } = useI18n()
const picker = ref<HTMLInputElement | null>(null)
const trigger = ref<HTMLButtonElement | null>(null)
const menu = ref<HTMLElement | null>(null)
const menuId = useId()
const open = ref(false)

function preparePosition() {
  requestAnimationFrame(() => {
    if (menu.value?.matches(':popover-open')) position()
  })
}

function position() {
  const button = trigger.value?.getBoundingClientRect()
  const form = trigger.value?.form?.getBoundingClientRect()
  const el = menu.value
  if (!button || !form || !el) return
  const gap = 12
  const margin = 12
  const maxLeft = window.innerWidth - el.offsetWidth - margin
  const maxTop = window.innerHeight - el.offsetHeight - margin
  const left = form.right - el.offsetWidth
  const above = button.top - gap - el.offsetHeight
  const below = button.bottom + gap
  const top = above < margin && below <= maxTop ? below : above
  el.style.left = `${Math.max(margin, Math.min(left, maxLeft))}px`
  el.style.top = `${Math.max(margin, Math.min(top, maxTop))}px`
}

function focusItem(last = false) {
  const items = menu.value?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')
  if (items?.length) items[last ? items.length - 1 : 0].focus({ preventScroll: true })
}

function toggle() {
  if (!menu.value) return
  open.value = menu.value.matches(':popover-open')
  if (open.value) {
    position()
    focusItem()
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
  } else {
    stopTracking()
  }
}

function stopTracking() {
  window.removeEventListener('resize', position)
  window.removeEventListener('scroll', position, true)
}

function close() {
  if (menu.value?.matches(':popover-open')) menu.value.hidePopover()
}

function choose(action: 'file' | 'sources') {
  close()
  trigger.value?.focus({ preventScroll: true })
  if (action === 'file') picker.value?.click()
  else emit('sources')
}

function change(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!props.disabled && files.length) void store.add(props.scope, files)
}

defineExpose({ pickFile: () => choose('file') })
watch(() => [props.scope, props.disabled, props.hasProject], close)
onBeforeUnmount(stopTracking)
</script>

<template>
  <input ref="picker" type="file" class="sr-only" tabindex="-1" :accept="attachmentAccept" multiple :disabled="disabled" :aria-label="bi('选择附件', 'Select files')" @change="change">
  <button
    ref="trigger" class="attachment-add" type="button" :disabled="disabled" :popovertarget="menuId"
    aria-haspopup="menu" :aria-expanded="open" :aria-controls="menuId"
    :aria-label="bi('添加', 'Add')" :data-tooltip="open ? '' : bi('添加', 'Add')"
  >
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12h16M12 4v16" /></svg>
  </button>
  <Teleport to="body">
    <div
      :id="menuId" ref="menu" class="composer-add-menu" popover="auto" role="menu"
      :aria-label="bi('添加', 'Add')" @beforetoggle="preparePosition" @toggle="toggle"
      @keydown.down.prevent="focusItem(true)" @keydown.up.prevent="focusItem()"
      @keydown.home.prevent="focusItem()" @keydown.end.prevent="focusItem(true)"
      @keydown.tab="close"
    >
      <button type="button" role="menuitem" :disabled="disabled" @click="choose('file')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m21.4 11-9.2 9.2a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5" /></svg>
        {{ bi('文件上传', 'Upload files') }}
      </button>
      <button type="button" role="menuitem" aria-haspopup="dialog" :disabled="!hasProject || disabled" @click="choose('sources')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 18V6a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v2M3 18l2.5-8H22l-2.5 9H5a2 2 0 0 1-2-1Z" /></svg>
        {{ bi('项目资料', 'Project sources') }}
        <svg v-if="hasProject" class="add-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
      </button>
    </div>
  </Teleport>
</template>
