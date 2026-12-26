<script setup lang="ts">
import { onBeforeUnmount, ref, useId } from 'vue'
import { useI18n } from '../stores/locale'

defineProps<{ label: string; disabled?: boolean }>()
const { bi } = useI18n()
const id = useId()
const button = ref<HTMLButtonElement>()
const menu = ref<HTMLElement>()
const open = ref(false)
let focusFrame = 0

function position() {
  const anchor = button.value?.getBoundingClientRect()
  const panel = menu.value
  if (!anchor || !panel || !panel.matches(':popover-open')) return
  const width = panel.offsetWidth
  const height = panel.offsetHeight
  if (anchor.bottom < 0 || anchor.top > window.innerHeight) {
    panel.hidePopover()
    return
  }
  const y = anchor.bottom + 6 + height <= window.innerHeight - 8
    ? anchor.bottom + 6 : anchor.top - 6 - height
  panel.style.top = Math.max(8, Math.min(y, window.innerHeight - height - 8)) + 'px'
  panel.style.left = Math.max(8, Math.min(anchor.right - width, window.innerWidth - width - 8)) + 'px'
  panel.style.opacity = '1'
}

function stopTracking() {
  cancelAnimationFrame(focusFrame)
  focusFrame = 0
  window.removeEventListener('resize', position)
  window.removeEventListener('scroll', position, true)
}

function prepare() {
  if (menu.value) menu.value.style.opacity = '0'
}

function toggle() {
  open.value = !!menu.value?.matches(':popover-open')
  if (!open.value) return stopTracking()
  position()
  // The native popover completes its own focus restoration after toggle.
  // Focus after layout, once the panel is visible and the show operation has ended.
  focusFrame = requestAnimationFrame(() => {
    if (!menu.value?.matches(':popover-open')) return
    position()
    menu.value.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({ preventScroll: true })
  })
  window.addEventListener('resize', position)
  window.addEventListener('scroll', position, true)
}

function navigate(event: KeyboardEvent) {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  if (!menu.value) return
  const items = Array.from(menu.value.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'))
  if (!items.length) return
  const index = items.indexOf(document.activeElement as HTMLButtonElement)
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
    : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
  items[next]?.focus()
}

function onMenuClick(event: MouseEvent) {
  if (event.target instanceof Element && event.target.closest('button')) dismiss()
}

function dismiss() {
  if (menu.value?.matches(':popover-open')) menu.value.hidePopover()
  button.value?.focus({ preventScroll: true })
}
onBeforeUnmount(stopTracking)
</script>

<template>
  <button
    ref="button" type="button" class="file-icon-action file-more" :disabled="disabled"
    :popovertarget="id" :aria-controls="id" :aria-expanded="open" aria-haspopup="menu" :aria-label="label"
    :title="bi('更多操作', 'More actions')">
    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
      <circle v-for="x in [5, 12, 19]" :key="x" :cx="x" cy="12" r="1.8" />
    </svg>
  </button>
  <Teleport to="body">
    <div
      :id="id" ref="menu" popover="auto" role="menu" :aria-label="label" class="library-file-menu"
      @beforetoggle="prepare" @toggle="toggle"
      @keydown="navigate" @keydown.tab="dismiss" @click.capture="onMenuClick">
      <slot />
    </div>
  </Teleport>
</template>

<style scoped>
.file-more[aria-expanded="true"] { background: var(--accent-soft); color: var(--accent); }
.library-file-menu {
  position: fixed;
  inset: auto;
  margin: 0;
  width: max-content;
  box-sizing: border-box;
  padding: 6px;
  max-width: calc(100vw - 16px);
  max-height: calc(100dvh - 16px);
  overflow: auto;
  border: 1px solid var(--line-strong);
  border-radius: calc(var(--radius-control) + 6px);
  background: var(--surface-glass-float);
  backdrop-filter: blur(28px) saturate(160%);
  box-shadow: var(--shadow-float);
  color: var(--ink);
}
.library-file-menu :slotted(button) {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 8px 12px;
  background: transparent;
  border: 0;
  box-shadow: none;
  border-radius: var(--radius-control);
  text-align: start;
  font-size: var(--r2-small);
  transform: none;
}
.library-file-menu :slotted(button:is(:hover, :focus-visible)) { background: var(--accent-soft); color: var(--accent); }
.library-file-menu :slotted(button.remove-file) { color: var(--danger); }
.library-file-menu :slotted(button.remove-file:is(:hover, :focus-visible)) { background: var(--danger-soft); }
.library-file-menu :slotted(hr) { margin: 4px 6px; border: none; border-top: 1px solid var(--line); }
@media (pointer: coarse) {
  .library-file-menu :slotted(button) { min-height: 44px; }
}
</style>
