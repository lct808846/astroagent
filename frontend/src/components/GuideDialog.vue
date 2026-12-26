<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useGuides, type GuideStep } from '../stores/guides'
import { useAppearance } from '../stores/appearance'
import { useI18n } from '../stores/locale'
import { papersApi } from '../api/papers'
import StatusNotice from './StatusNotice.vue'

const route = useRoute()
const router = useRouter()
const { bi } = useI18n()
const { modules, active, owner, current, progress, error, open, load, finish, consumeReplay, replayKey } = useGuides()
const appearance = useAppearance()
const step = ref(0)
const spotlight = ref({ x: 0, y: 0, w: 0, h: 0, ready: false })
const arrow = ref({ x: 0, y: 0, ready: false })
const card = ref<HTMLElement | null>(null)
const reduced = computed(() => appearance.reducedMotion || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
const actionBusy = ref(false)
// 跨路由连续导览期间（执行 action 跳转），暂停 matched 变化对 active 的重置。
const transitioning = ref(false)
let target: HTMLElement | null = null
let arrowTarget: HTMLElement | null = null
let closing = false

const matched = computed(() => modules.value.find(entry => entry.route.test(route.path)))

function resolveTarget(selector?: string) {
  if (!selector) return null
  for (const candidate of selector.split(',').map(s => s.trim()).filter(Boolean)) {
    const el = document.querySelector<HTMLElement>(candidate)
    if (el && el.getClientRects().length && el.offsetParent !== null) return el
  }
  return null
}

function measure() {
  const guide = current.value
  if (!guide) { spotlight.value.ready = false; arrow.value.ready = false; return }
  if (!target?.isConnected) {
    spotlight.value.ready = false
    centerCard()
    measureArrow()
    return
  }
  const rect = target.getBoundingClientRect()
  const pad = 8
  spotlight.value = {
    x: rect.left - pad,
    y: rect.top - pad,
    w: rect.width + pad * 2,
    h: rect.height + pad * 2,
    ready: true,
  }
  positionCard()
  measureArrow()
}

// Dashed arrow from the card toward an element that cannot be box-highlighted.
function measureArrow() {
  const guide = current.value
  const arrowSel = guide?.steps[step.value]?.arrow
  if (!arrowSel) { arrow.value.ready = false; return }
  const el = resolveTarget(arrowSel)
  arrowTarget = el
  if (!el) { arrow.value.ready = false; return }
  const r = el.getBoundingClientRect()
  arrow.value = { x: r.left + r.width / 2, y: r.top + r.height / 2, ready: true }
}

function positionCard() {
  if (!card.value || !spotlight.value.ready) return
  const c = card.value
  const sp = spotlight.value
  const margin = 16
  const cw = c.offsetWidth, ch = c.offsetHeight
  const vw = window.innerWidth, vh = window.innerHeight
  // Prefer below the target; fall back to above when there is no room.
  let top = sp.y + sp.h + 12
  if (top + ch > vh - margin && sp.y - ch - 12 > margin) top = sp.y - ch - 12
  top = Math.max(margin, Math.min(top, vh - ch - margin))
  let left = Math.max(margin, Math.min(sp.x + sp.w / 2 - cw / 2, vw - cw - margin))
  c.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`
}

// Center the card when there is no box-highlightable target (fallback).
function centerCard() {
  if (!card.value) return
  const c = card.value
  const vw = window.innerWidth, vh = window.innerHeight
  c.style.transform = `translate(${Math.round((vw - c.offsetWidth) / 2)}px, ${Math.round((vh - c.offsetHeight) / 2)}px)`
}

// Poll until a selector resolves (used after an action navigates to a new route).
function waitForSelector(selector: string | undefined, maxTries = 60): Promise<HTMLElement | null> {
  return new Promise(resolve => {
    if (!selector) return resolve(null)
    let tries = 0
    const check = () => {
      const el = resolveTarget(selector)
      if (el || ++tries >= maxTries) return resolve(el)
      setTimeout(check, 200)
    }
    check()
  })
}

// Execute a step's side-effect (cross-route guided tours), then return whether
// the next step can be measured normally. Returns false when the action cannot
// complete (e.g. no project exists) so the dialog can fall back to a hint card.
async function runStepAction(action: NonNullable<GuideStep['action']>): Promise<boolean> {
  if (action === 'create-demo-paper') {
    // Reuse an existing demo paper if the user already has one, so the tour
    // does not accumulate duplicate samples on repeated replays.
    let demoId = ''
    try {
      const owned = await papersApi.list({ scope: 'owned' })
      demoId = owned.papers.find(p => p.template_key === 'demo')?.id || ''
    } catch { /* fall through to create */ }
    if (!demoId) {
      const created = await papersApi.createFromTemplate({
        title: '',
        description: '',
        template_key: 'demo',
        project_id: null,
      })
      demoId = created.paper.id
    }
    await router.push(`/papers/${demoId}`)
    return true
  }
  return true
}

async function goTo(index: number) {
  const guide = current.value
  if (!guide) return
  step.value = index
  const stepDef = guide.steps[index]
  target = null
  arrowTarget = null
  arrow.value.ready = false
  // Side-effect steps (cross-route tours): run the action, then auto-advance.
  if (stepDef?.action && !actionBusy.value) {
    actionBusy.value = true
    transitioning.value = true
    let ok: boolean
    try {
      ok = await runStepAction(stepDef.action)
    } catch {
      ok = false
    }
    actionBusy.value = false
    transitioning.value = false
    if (!ok) {
      // Action could not complete (e.g. no project): stay here as a hint card.
      spotlight.value.ready = false
      arrowTarget = null
      requestAnimationFrame(centerCard)
      return
    }
    // Wait for the next step's target to render on the new route, then advance.
    const nextDef = guide.steps[index + 1]
    if (nextDef?.target) await waitForSelector(nextDef.target, 60)
    await goTo(index + 1)
    return
  }
  await nextTick()
  target = resolveTarget(stepDef?.target)
  if (target) {
    target.scrollIntoView({ block: 'center', behavior: reduced.value ? 'auto' : 'smooth' })
    requestAnimationFrame(measure)
    requestAnimationFrame(measure)
  } else {
    // No box target: fall back to a centered card (optionally with a dashed arrow).
    spotlight.value.ready = false
    arrowTarget = resolveTarget(stepDef?.arrow)
    if (arrowTarget) arrowTarget.scrollIntoView({ block: 'center', behavior: reduced.value ? 'auto' : 'smooth' })
    requestAnimationFrame(measureArrow)
    requestAnimationFrame(centerCard)
  }
}

watch(active, async name => {
  if (!name) { spotlight.value.ready = false; arrow.value.ready = false; target = null; return }
  await nextTick()
  if (name !== active.value) return
  await goTo(0)
}, { immediate: true })

// First-visit auto-open: wait for the module to render, then open if unread.
watch([owner, () => matched.value?.key, () => route.path === '/settings' ? route.query.section : ''], async (_, __, cleanup) => {
  let stale = false
  let timer: ReturnType<typeof setTimeout>
  cleanup(() => { stale = true; clearTimeout(timer) })
  if (transitioning.value) return
  if (active.value) { active.value = ''; spotlight.value.ready = false }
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

// Replay from the guide directory: navigate to the module, then force-open.
watch(replayKey, async name => {
  if (!name) return
  const guide = modules.value.find(m => m.key === name)
  if (!guide) return
  consumeReplay()
  if (!guide.route.test(route.path)) {
    const start = guide.resolveStart ? await guide.resolveStart() : guide.startPath
    await router.push(start)
    await nextTick()
  }
  // Wait briefly for the module shell to render, then open even if the step
  // target is not yet present (the dialog falls back to a centered card).
  let tries = 0
  const openWhenReady = () => {
    if (tries++ > 40) { if (!active.value) open(name, true); return }
    if (document.querySelector('dialog[open]')) { setTimeout(openWhenReady, 150); return }
    if (active.value) return
    open(name, true)
  }
  setTimeout(openWhenReady, 250)
})

async function dismiss(done = false) {
  if (closing) return
  closing = true
  spotlight.value.ready = false
  arrow.value.ready = false
  target = null
  // finish captures the active guide before clearing it and saving progress.
  void finish(done ? 'completed' : 'skipped')
  closing = false
}
onBeforeUnmount(() => {
  spotlight.value.ready = false
  window.removeEventListener('resize', measure)
  window.removeEventListener('scroll', measure, true)
})

window.addEventListener('resize', measure)
window.addEventListener('scroll', measure, true)
</script>

<template>
  <StatusNotice v-model:message="error" />
  <Teleport to="body">
    <div v-if="active && current" class="guide-tour" role="dialog" aria-modal="true" :aria-label="current.title">
      <div class="guide-tour-mask" :class="{ 'guide-tour-mask-dim': !spotlight.ready }">
        <div
          class="guide-tour-hole"
          :class="{ ready: spotlight.ready }"
          :style="spotlight.ready ? { left: `${spotlight.x}px`, top: `${spotlight.y}px`, width: `${spotlight.w}px`, height: `${spotlight.h}px` } : undefined"
        />
      </div>
      <svg
        v-if="arrow.ready"
        class="guide-tour-arrow"
        aria-hidden="true"
        :style="{ left: `${arrow.x}px`, top: `${arrow.y}px` }"
      >
        <line x1="0" y1="0" x2="0" y2="-40" />
        <path d="M-5 -34 L0 -46 L5 -34" fill="none" />
      </svg>
      <div ref="card" class="guide-tour-card">
        <header class="guide-tour-head">
          <span class="ui-pill ui-pill-accent">{{ step + 1 }} / {{ current.steps.length }}</span>
          <h2>{{ current.title }}</h2>
        </header>
        <p class="guide-tour-intro">{{ current.intro }}</p>
        <p class="guide-tour-step">{{ current.steps[step].text }}</p>
        <p v-if="current.steps[step].hint" class="guide-tour-hint">{{ current.steps[step].hint }}</p>
        <p v-if="actionBusy" class="guide-tour-busy" role="status">
          <span class="ui-dot is-pulse" aria-hidden="true" />
          {{ bi('正在准备演示内容…', 'Preparing the demo…') }}
        </p>
        <footer class="guide-tour-actions">
          <button type="button" class="button-secondary" :disabled="actionBusy" @click="dismiss()">{{ bi('跳过', 'Skip') }}</button>
          <div class="guide-tour-nav">
            <button type="button" class="button-secondary" :disabled="!step || actionBusy" @click="goTo(step - 1)">{{ bi('上一步', 'Back') }}</button>
            <button v-if="step + 1 < current.steps.length" type="button" class="button-primary" :disabled="actionBusy" @click="goTo(step + 1)">{{ bi('下一步', 'Next') }}</button>
            <button v-else type="button" class="button-primary" :disabled="actionBusy" @click="dismiss(true)">{{ bi('完成', 'Done') }}</button>
          </div>
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.guide-tour { position: fixed; inset: 0; z-index: 9999; }
.guide-tour-mask { position: absolute; inset: 0; }
.guide-tour-mask-dim { background: rgba(1, 24, 38, 0.34); }
.guide-tour-hole {
  position: absolute;
  border-radius: var(--radius-card);
  box-shadow: 0 0 0 0 rgba(1, 24, 38, 0);
  transition: box-shadow 260ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1)), left 260ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1)), top 260ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1)), width 260ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1)), height 260ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1));
  pointer-events: none;
  visibility: hidden;
}
.guide-tour-hole.ready {
  visibility: visible;
  box-shadow: 0 0 0 9999px rgba(1, 24, 38, 0.62);
  outline: 2px solid var(--accent);
  outline-offset: 3px;
}
.guide-tour-arrow {
  position: fixed;
  pointer-events: none;
  z-index: 10001;
  width: 24px;
  height: 52px;
  transform: translate(-12px, -52px);
  color: var(--accent);
  filter: drop-shadow(0 1px 2px rgba(1, 24, 38, 0.35));
}
.guide-tour-arrow line, .guide-tour-arrow path {
  stroke: currentColor;
  stroke-width: 2.5;
  stroke-dasharray: 6 5;
  stroke-linecap: round;
}
.guide-tour-arrow path { stroke-dasharray: none; }
.guide-tour-card {
  position: fixed;
  left: 0;
  top: 0;
  width: min(420px, calc(100vw - 32px));
  max-height: calc(100dvh - 32px);
  overflow-y: auto;
  padding: var(--space-4);
  border-radius: var(--radius-dialog);
  background: var(--surface-card);
  border: 1px solid var(--line-strong);
  box-shadow: var(--shadow-float);
  transition: transform 260ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1));
}
.guide-tour-head { display: flex; align-items: center; gap: var(--space-3); margin-bottom: var(--space-2); }
.guide-tour-head h2 { margin: 0; font-size: var(--r2-title); }
.guide-tour-intro { color: var(--muted); margin: 0 0 var(--space-3); }
.guide-tour-step { font-size: var(--r2-body); margin: 0 0 var(--space-3); line-height: 1.55; }
.guide-tour-hint { font-size: var(--r2-small); color: var(--muted); margin: -var(--space-2) 0 var(--space-3); padding: var(--space-2) var(--space-3); background: var(--surface-muted); border-radius: var(--radius-card); }
.guide-tour-busy { display: flex; align-items: center; gap: var(--space-2); font-size: var(--r2-small); color: var(--accent); margin: 0 0 var(--space-3); }
.guide-tour-actions { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); border-top: 1px solid var(--line); padding-top: var(--space-3); }
.guide-tour-nav { display: flex; gap: var(--space-2); }
@media (max-width: 360px) {
  .guide-tour-actions, .guide-tour-nav { flex-wrap: wrap; }
}
@media (prefers-reduced-motion: reduce) {
  .guide-tour-card, .guide-tour-hole { transition: none; }
}
:global([data-motion="reduced"]) .guide-tour-card, :global([data-motion="reduced"]) .guide-tour-hole { transition: none; }
</style>
