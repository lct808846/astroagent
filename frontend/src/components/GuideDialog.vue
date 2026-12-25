<script setup lang="ts">
import '../catalog-workspace.css'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useGuides } from '../stores/guides'
import { useAppearance } from '../stores/appearance'
import { useI18n } from '../stores/locale'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import StatusNotice from './StatusNotice.vue'

const route = useRoute()
const { bi } = useI18n()
const { modules, active, owner, current, progress, error, manual, open, load, finish } = useGuides()
const appearance = useAppearance()
const dialog = ref<HTMLDialogElement>()
const step = ref(0)
const paused = ref(false)
const replay = ref(0)
const matched = computed(() => modules.value.find(entry => entry.route.test(route.path)))
const reduced = computed(() => appearance.reducedMotion || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
let returnTo: HTMLElement | null = null
let closing = false

watch([owner, () => matched.value?.key, () => route.path === '/settings' ? route.query.section : ''], async (_, __, cleanup) => {
  let stale = false
  let timer: ReturnType<typeof setTimeout>
  cleanup(() => { stale = true; clearTimeout(timer) })
  if (active.value) {
    dialog.value?.close()
    active.value = ''
  }
  const guide = matched.value
  if (!owner.value || !guide || import.meta.env.VITE_AUTO_GUIDES === '0') return
  if (!await load() || stale || progress[guide.key]) return
  function attempt() {
    if (stale || !guide || active.value || progress[guide.key]) return
    const root = document.querySelector<HTMLElement>(guide.selector)
    if (!root || root.ariaBusy === 'true' || document.hidden || !document.hasFocus()
      || document.querySelector('dialog[open], [role="alertdialog"], .approval-card.is-pending, [popover]:popover-open')
      || document.activeElement?.matches('input[type=file]:focus-visible')) {
      timer = setTimeout(attempt, 450)
      return
    }
    open(guide.key, false)
  }
  timer = setTimeout(attempt, 650)
}, { immediate: true })

watch(active, async name => {
  if (!name) return
  step.value = 0
  paused.value = false
  await nextTick()
  if (name !== active.value || !dialog.value) return
  returnTo = manual.value ? document.activeElement as HTMLElement : document.querySelector<HTMLElement>(current.value!.selector)
  dialog.value.showModal()
  dialog.value.querySelector<HTMLElement>('h2')?.focus()
})
async function dismiss(done = false) {
  if (closing) return
  closing = true
  const name = active.value
  await closeDialogWithMotion(dialog.value)
  closing = false
  if (name !== active.value) return
  void finish(done ? 'completed' : 'skipped')
  if (returnTo?.isConnected) {
    if (!manual.value && !returnTo.hasAttribute('tabindex')) returnTo.tabIndex = -1
    returnTo.focus({ preventScroll: true })
  }
}
onBeforeUnmount(() => dialog.value?.close())
</script>

<template>
  <StatusNotice v-model:message="error" />
  <dialog ref="dialog" class="catalog-modal-dialog" aria-labelledby="module-guide-title" @cancel.prevent="dismiss()">
    <template v-if="current">
      <header class="catalog-modal-header">
        <h2 id="module-guide-title" tabindex="-1">{{ current.title }}</h2>
        <button type="button" @click="dismiss()">{{ bi('跳过', 'Skip') }}</button>
      </header>
      <div class="catalog-modal-body">
        <p>{{ current.intro }}</p>
        <ol>
          <li v-for="([instruction], index) in current.steps" :key="index" :aria-current="index === step ? 'step' : undefined">{{ instruction }}</li>
        </ol>
        <div class="guide-demo" :class="{ paused }" aria-live="polite">
          <strong :key="step + '-' + replay">{{ current.steps[step][1] }}</strong>
        </div>
        <div v-if="!reduced" class="ui-pill-list">
          <button type="button" @click="paused = !paused">{{ paused ? bi('继续演示', 'Resume') : bi('暂停演示', 'Pause') }}</button>
          <button type="button" @click="replay++; paused = false">{{ bi('重播', 'Replay') }}</button>
        </div>
      </div>
      <footer class="ui-pill-list">
        <span class="ui-pill">{{ step + 1 }} / {{ current.steps.length }}</span>
        <button type="button" :disabled="!step" @click="step--">{{ bi('上一步', 'Previous') }}</button>
        <button v-if="step + 1 < current.steps.length" type="button" class="button-primary" @click="step++">{{ bi('下一步', 'Next') }}</button>
        <button v-else type="button" class="button-primary" @click="dismiss(true)">{{ bi('完成', 'Finish') }}</button>
      </footer>
    </template>
  </dialog>
</template>

<style scoped>
ol { margin-block: var(--space-3); padding-inline-start: var(--space-5) }
li { padding: var(--space-2); color: var(--muted) }
li[aria-current] { background: var(--accent-soft); color: var(--accent); border-radius: var(--radius-control); font-weight: 600 }
.guide-demo { display: grid; place-items: center; min-height: 96px; padding: var(--space-3); background: var(--surface-subtle); border-radius: var(--radius-card); margin-bottom: var(--space-2); text-align: center }
.guide-demo strong { font-family: var(--font-mono); white-space: pre-wrap; overflow-wrap: anywhere }
footer { justify-content: flex-end; border-top: 1px solid var(--line); padding: var(--space-3) }
footer span { margin-inline-end: auto }
</style>
