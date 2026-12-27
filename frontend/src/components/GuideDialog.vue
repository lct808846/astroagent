<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useGuides } from '../stores/guides'
import { useAppearance } from '../stores/appearance'
import { useI18n } from '../stores/locale'
import StatusNotice from './StatusNotice.vue'

const route = useRoute()
const router = useRouter()
const { bi } = useI18n()
const { modules, active, owner, current, progress, error, open, load, finish, consumeReplay, replayKey } = useGuides()
const appearance = useAppearance()
const step = ref(0)
const spotlight = ref({ x: 0, y: 0, w: 0, h: 0, ready: false })
const card = ref<HTMLElement | null>(null)
const reduced = computed(() => appearance.reducedMotion || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
const preparing = ref(false)
let replaying = false
let revision = 0
let previousFocus: HTMLElement | null = null
let target: HTMLElement | null = null
let trackingFrame = 0
let nextLookup = 0

const matched = computed(() => modules.value.find(entry => !entry.manualOnly && entry.route.test(route.path)))
const currentStep = computed(() => current.value?.steps[step.value])

function resolveTarget(selector?: string) {
  if (!selector) return null
  for (const candidate of selector.split(',').map(s => s.trim()).filter(Boolean)) {
    for (const el of document.querySelectorAll<HTMLElement>(candidate)) {
      const style = getComputedStyle(el)
      if (el.getClientRects().length && style.visibility === 'visible' && !el.closest('[inert], [aria-hidden="true"]')) return el
    }
  }
  return null
}

function positionCard() {
  if (!card.value) return
  const c = card.value
  const vw = window.innerWidth, vh = window.innerHeight
  const cw = c.offsetWidth, ch = c.offsetHeight, margin = 12, gap = 14
  const clamp = (value: number, size: number, limit: number) => Math.max(margin, Math.min(value, limit - size - margin))
  let left = (vw - cw) / 2, top = (vh - ch) / 2
  if (spotlight.value.ready) {
    const sp = spotlight.value
    const candidates = [
      { x: sp.x + (sp.w - cw) / 2, y: sp.y + sp.h + gap, fits: vh - sp.y - sp.h >= ch + gap + margin },
      { x: sp.x + (sp.w - cw) / 2, y: sp.y - ch - gap, fits: sp.y >= ch + gap + margin },
      { x: sp.x + sp.w + gap, y: sp.y + (sp.h - ch) / 2, fits: vw - sp.x - sp.w >= cw + gap + margin },
      { x: sp.x - cw - gap, y: sp.y + (sp.h - ch) / 2, fits: sp.x >= cw + gap + margin },
    ]
    const candidate = candidates.find(item => item.fits)
    if (candidate) { left = candidate.x; top = candidate.y }
    // Large targets and narrow screens: use the end with less overlap.
    else top = sp.y + sp.h / 2 < vh / 2 ? vh - ch - margin : margin
  }
  const transform = `translate(${Math.round(clamp(left, cw, vw))}px, ${Math.round(clamp(top, ch, vh))}px)`
  if (c.style.transform !== transform) c.style.transform = transform
}

// getBoundingClientRect follows CSS transforms; intersect with clipping
// ancestors as well as the viewport so we never highlight an invisible area.
function visibleRect(el: HTMLElement) {
  const rect = el.getBoundingClientRect()
  let left = Math.max(0, rect.left), top = Math.max(0, rect.top)
  let right = Math.min(innerWidth, rect.right), bottom = Math.min(innerHeight, rect.bottom)
  for (let parent = el.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
    const style = getComputedStyle(parent)
    if (style.visibility === 'hidden' || Number(style.opacity) === 0) return null
    if (/(hidden|clip|auto|scroll)/.test(style.overflowX) || /(hidden|clip|auto|scroll)/.test(style.overflowY)) {
      const bounds = parent.getBoundingClientRect()
      if (/(hidden|clip|auto|scroll)/.test(style.overflowX)) {
        left = Math.max(left, bounds.left)
        right = Math.min(right, bounds.right)
      }
      if (/(hidden|clip|auto|scroll)/.test(style.overflowY)) {
        top = Math.max(top, bounds.top)
        bottom = Math.min(bottom, bounds.bottom)
      }
    }
  }
  return right - left > 1 && bottom - top > 1 ? { left, top, right, bottom } : null
}

function measure(now: number) {
  if (!active.value || !current.value) return
  // Re-resolve periodically for asynchronously loaded or replaced controls.
  // Reading actual geometry each frame is necessary during CSS transforms,
  // which do not fire scroll/resize or ResizeObserver notifications.
  if (now >= nextLookup || !target?.isConnected) {
    target = resolveTarget(currentStep.value?.target)
    nextLookup = now + 150
  }
  const rect = target ? visibleRect(target) : null
  if (!rect) {
    if (spotlight.value.ready) spotlight.value.ready = false
  } else {
    const x = Math.max(2, rect.left - 6), y = Math.max(2, rect.top - 6)
    const w = Math.min(innerWidth - 2, rect.right + 6) - x
    const h = Math.min(innerHeight - 2, rect.bottom + 6) - y
    const old = spotlight.value
    if (!old.ready || Math.max(Math.abs(old.x - x), Math.abs(old.y - y), Math.abs(old.w - w), Math.abs(old.h - h)) > 0.25) {
      spotlight.value = { x, y, w, h, ready: true }
    }
  }
  positionCard()
  trackingFrame = requestAnimationFrame(measure)
}

function stopTracking() {
  if (trackingFrame) cancelAnimationFrame(trackingFrame)
  trackingFrame = 0
}
function startTracking() {
  stopTracking()
  nextLookup = 0
  trackingFrame = requestAnimationFrame(measure)
}

async function waitForTarget(selector: string, valid: () => boolean, tries = 25) {
  for (let i = 0; i < tries && valid(); i++) {
    const el = resolveTarget(selector)
    if (el) return el
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  return null
}

async function goTo(index: number) {
  const guide = current.value
  if (!guide || index < 0 || index >= guide.steps.length) return
  const token = ++revision
  const valid = () => token === revision && active.value === guide.key
  step.value = index
  preparing.value = false
  stopTracking()
  target = null
  spotlight.value.ready = false
  await nextTick()
  if (!valid()) return
  if (currentStep.value?.prepare === 'open-canvas' && !resolveTarget('.research-canvas-panel')) {
    // Reveal an existing panel only; no model call, creation or file operation.
    resolveTarget('.results-toggle')?.click()
    preparing.value = true
    await waitForTarget('.canvas-dock-wrap, .research-canvas-panel', valid)
    if (!valid()) return
    preparing.value = false
  }
  target = resolveTarget(currentStep.value?.target)
  target?.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: reduced.value ? 'auto' : 'smooth' })
  await nextTick()
  if (valid()) {
    card.value?.focus({ preventScroll: true })
    startTracking()
  }
}

watch(active, async (name, old) => {
  if (!name) {
    revision++
    stopTracking()
    preparing.value = false
    spotlight.value.ready = false
    target = null
    if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true })
    previousFocus = null
    return
  }
  if (!old) previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  step.value = 0
  await nextTick()
  if (name !== active.value) return
  card.value?.focus({ preventScroll: true })
  await goTo(0)
}, { immediate: true })

// Preserve the existing first-visit guide preference. New auxiliary guides are
// manual-only; replay suppresses first-visit scheduling on its destination.
watch([owner, () => matched.value?.key, () => route.path], async (_, __, cleanup) => {
  let stale = false
  let timer: ReturnType<typeof setTimeout>
  cleanup(() => { stale = true; clearTimeout(timer) })
  if (replaying) return
  if (active.value) { active.value = ''; spotlight.value.ready = false }
  const guide = matched.value
  if (!owner.value || !guide || import.meta.env.VITE_AUTO_GUIDES === '0') return
  if (!await load() || stale || progress[guide.key]) return
  function attempt() {
    if (stale || replaying || !guide || active.value || progress[guide.key]) return
    const root = resolveTarget(guide.selector)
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

watch(replayKey, async name => {
  if (!name || replaying) return
  const guide = modules.value.find(m => m.key === name)
  consumeReplay()
  if (!guide) return
  replaying = true
  const user = owner.value
  const from = route.fullPath
  try {
    const start = guide.route.test(route.path) ? route.fullPath : guide.resolveStart ? await guide.resolveStart() : guide.startPath
    if (!user || owner.value !== user || route.fullPath !== from) return
    if (route.fullPath !== start) await router.push(start)
    await nextTick()
    const destination = route.fullPath
    const valid = () => owner.value === user && route.fullPath === destination
    await waitForTarget(guide.selector + (guide.key === 'guideProjects' ? ', .conversation-layout' : ''), valid, 40)
    if (valid() && !active.value) open(name, true)
  } catch {
    if (owner.value === user) error.value = bi('暂时无法打开导览，请稍后重试。', 'Could not open the tour. Try again later.')
  } finally {
    replaying = false
  }
})

function dismiss(done = false) {
  if (!active.value) return
  void finish(done ? 'completed' : 'skipped')
}

function onKeys(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); dismiss(); return }
  if (event.key !== 'Tab' || !card.value) return
  const focusable = [...card.value.querySelectorAll<HTMLElement>('button:not(:disabled), [href], [tabindex="0"]')]
  const first = focusable[0], last = focusable[focusable.length - 1]
  if (!first || !last) return
  if (event.shiftKey && (document.activeElement === first || document.activeElement === card.value)) {
    event.preventDefault(); last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault(); first.focus()
  }
}

onBeforeUnmount(() => {
  revision++
  stopTracking()
})
</script>

<template>
  <StatusNotice v-model:message="error" />
  <Teleport to="body">
    <Transition name="guide-tour-fade">
      <div v-if="active && current && currentStep" class="guide-tour" role="dialog" aria-modal="true" :aria-label="current.title" @keydown="onKeys">
        <div class="guide-tour-mask" :class="{ 'guide-tour-mask-dim': !spotlight.ready }">
          <div
            class="guide-tour-hole" :class="{ ready: spotlight.ready }"
            :style="spotlight.ready ? { left: `${spotlight.x}px`, top: `${spotlight.y}px`, width: `${spotlight.w}px`, height: `${spotlight.h}px` } : undefined" />
        </div>
        <div ref="card" class="guide-tour-card" tabindex="-1">
          <header class="guide-tour-head">
            <h2>{{ current.title }}</h2>
            <span class="guide-tour-count">{{ step + 1 }} / {{ current.steps.length }}</span>
          </header>
          <div class="guide-tour-progress" aria-hidden="true">
            <span v-for="(_, index) in current.steps" :key="index" :class="{ filled: index <= step }" />
          </div>
          <div aria-live="polite">
            <p class="guide-tour-step">{{ currentStep.text }}</p>
            <p v-if="currentStep.hint" class="guide-tour-hint">{{ currentStep.hint }}</p>
          </div>
          <footer class="guide-tour-actions">
            <button type="button" class="button-secondary" @click="dismiss()">{{ bi('跳过', 'Skip') }}</button>
            <div class="guide-tour-nav">
              <button type="button" class="button-secondary" :disabled="!step || preparing" @click="goTo(step - 1)">{{ bi('上一步', 'Back') }}</button>
              <button v-if="step + 1 < current.steps.length" type="button" class="button-primary" :disabled="preparing" @click="goTo(step + 1)">{{ bi('下一步', 'Next') }}</button>
              <button v-else type="button" class="button-primary" @click="dismiss(true)">{{ bi('完成', 'Done') }}</button>
            </div>
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.guide-tour { position: fixed; inset: 0; z-index: 9999; }
.guide-tour-mask { position: absolute; inset: 0; }
.guide-tour-mask-dim { background: rgba(1, 24, 38, 0.48); }
.guide-tour-hole {
  position: absolute;
  border-radius: var(--radius-control);
  pointer-events: none;
  visibility: hidden;
}
.guide-tour-hole.ready { visibility: visible; box-shadow: 0 0 0 9999px rgba(1, 24, 38, 0.58); outline: 2px solid var(--accent); outline-offset: 2px; }
.guide-tour-card {
  position: fixed; left: 0; top: 0; width: min(420px, calc(100vw - 24px));
  max-height: calc(100dvh - 24px); overflow-y: auto; padding: var(--space-4);
  border-radius: var(--radius-dialog); background: var(--surface-card);
  border: 1px solid var(--line-strong); box-shadow: var(--shadow-float); outline: none;
  transform: translate(calc(50vw - 50%), calc(50dvh - 50%));
}
.guide-tour-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
.guide-tour-head h2 { margin: 0; font-size: var(--r2-title); }
.guide-tour-count { color: var(--muted); font-size: var(--r2-small); font-variant-numeric: tabular-nums; white-space: nowrap; }
.guide-tour-progress { display: flex; gap: 4px; margin: var(--space-3) 0 var(--space-4); }
.guide-tour-progress span { flex: 1; height: 3px; border-radius: 2px; background: var(--line); }
.guide-tour-progress span.filled { background: var(--accent); }
.guide-tour-step { font-size: var(--r2-body); line-height: 1.55; margin: 0 0 var(--space-3); }
.guide-tour-hint { font-size: var(--r2-small); color: var(--muted); margin: 0 0 var(--space-3); }
.guide-tour-actions { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); border-top: 1px solid var(--line); padding-top: var(--space-3); }
.guide-tour-nav { display: flex; gap: var(--space-2); }
.guide-tour-fade-enter-active, .guide-tour-fade-leave-active { transition: opacity 180ms ease; }
.guide-tour-fade-enter-from, .guide-tour-fade-leave-to { opacity: 0; }
@media (max-width: 360px) { .guide-tour-actions, .guide-tour-nav { flex-wrap: wrap; } }
@media (prefers-reduced-motion: reduce) { .guide-tour-card, .guide-tour-fade-enter-active, .guide-tour-fade-leave-active { transition: none; } }
:global([data-motion="reduced"]) :is(.guide-tour-card, .guide-tour-fade-enter-active, .guide-tour-fade-leave-active) { transition: none; }
</style>
