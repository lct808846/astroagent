/**
 * Siderfolio 4.0 Motion Engine
 * - Delegated pointer-tracked optical spotlight (zero extra DOM nodes, GPU/RAF throttled)
 * - Universal magnetic sliding pill indicators via CSS ::before pseudo-elements
 * - View Transitions API radial theme wave with graceful fallback
 */

const SPOTLIGHT_SELECTOR = [
  '[data-spotlight]',
  '.ui-card-interactive',
  '.ui-choice-card',
  '.welcome-launch-card',
  '.theme-card',
  '.catalog-project-card',
  '.image-card',
  '.ov-launch-card',
  '.profile-stat-cell',
  '.admin-kpi-card',
].join(', ')

const SLIDING_TRACK_SELECTOR = [
  '.ui-segmented',
  '.workspace-mode-switch',
  '.panel-switcher',
  '.results-panel .result-tabs',
  '.workspace-global-nav',
  '.home-nav-links',
  '.home-stage-tabs',
].join(', ')

const ACTIVE_ITEM_SELECTOR =
  ':scope > :is(button, a):is([aria-pressed="true"], [aria-selected="true"], [aria-current="page"], .active, .is-active)'

type ViewTransitionLike = {
  ready: Promise<void>
  finished: Promise<void>
}

type DocumentWithViewTransition = Document & {
  startViewTransition?: (callback: () => void | Promise<void>) => ViewTransitionLike
}

let initialized = false
let activeSpotEl: HTMLElement | null = null
let pendingSpotX = 0
let pendingSpotY = 0
let spotRaf = 0
let trackSyncRaf = 0
let delayedTrackTimer: ReturnType<typeof setTimeout> | null = null
let lastGlobalNavPill: { x: number; y: number; w: number; h: number; ts: number } | null = null

export function isMotionReduced(): boolean {
  if (typeof document === 'undefined' || typeof window === 'undefined') return true
  if (document.documentElement.dataset.motion === 'reduced') return true
  return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}

function isSpotlightAllowed(): boolean {
  if (typeof document === 'undefined' || typeof window === 'undefined') return false
  if (isMotionReduced()) return false
  if (document.documentElement.dataset.shadows === 'off') return false
  if (window.matchMedia?.('(pointer: coarse)').matches) return false
  return true
}

function clearSpotlight() {
  if (spotRaf) {
    cancelAnimationFrame(spotRaf)
    spotRaf = 0
  }
  if (activeSpotEl) {
    delete activeSpotEl.dataset.spotActive
    activeSpotEl = null
  }
}

function commitSpotlightFrame() {
  spotRaf = 0
  if (!activeSpotEl || !activeSpotEl.isConnected || !isSpotlightAllowed()) {
    clearSpotlight()
    return
  }
  const rect = activeSpotEl.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) {
    clearSpotlight()
    return
  }
  const x = Math.round((pendingSpotX - rect.left) * 10) / 10
  const y = Math.round((pendingSpotY - rect.top) * 10) / 10
  activeSpotEl.style.setProperty('--sf-mx', `${x}px`)
  activeSpotEl.style.setProperty('--sf-my', `${y}px`)
  activeSpotEl.dataset.spotActive = 'true'
}

function handlePointerMove(event: PointerEvent) {
  if (event.pointerType === 'touch' || !isSpotlightAllowed()) {
    if (activeSpotEl) clearSpotlight()
    return
  }
  const target = event.target instanceof Element ? event.target.closest<HTMLElement>(SPOTLIGHT_SELECTOR) : null
  if (target !== activeSpotEl) {
    if (activeSpotEl) delete activeSpotEl.dataset.spotActive
    activeSpotEl = target
  }
  if (!target) return
  pendingSpotX = event.clientX
  pendingSpotY = event.clientY
  if (!spotRaf) {
    spotRaf = requestAnimationFrame(commitSpotlightFrame)
  }
}

function roundSubpixel(value: number): number {
  return Math.round(value * 20) / 20
}

function measureActivePillRect(
  track: HTMLElement,
  active: HTMLElement,
): { x: number; y: number; w: number; h: number } | null {
  if (active.offsetParent !== track || active.offsetWidth <= 0 || active.offsetHeight <= 0) {
    return null
  }
  const activeStyle = window.getComputedStyle(active)
  if (activeStyle.transform && activeStyle.transform !== 'none') {
    return {
      x: active.offsetLeft,
      y: active.offsetTop,
      w: active.offsetWidth,
      h: active.offsetHeight,
    }
  }
  const trackRect = track.getBoundingClientRect()
  const activeRect = active.getBoundingClientRect()
  if (trackRect.width <= 0 || trackRect.height <= 0 || activeRect.width <= 0 || activeRect.height <= 0) {
    return null
  }
  const scaleX = track.offsetWidth > 0 ? trackRect.width / track.offsetWidth : 1
  const scaleY = track.offsetHeight > 0 ? trackRect.height / track.offsetHeight : 1
  if (Math.abs(scaleX - 1) > 0.02 || Math.abs(scaleY - 1) > 0.02) {
    return {
      x: active.offsetLeft,
      y: active.offsetTop,
      w: active.offsetWidth,
      h: active.offsetHeight,
    }
  }
  return {
    x: roundSubpixel(activeRect.left - trackRect.left - track.clientLeft + track.scrollLeft),
    y: roundSubpixel(activeRect.top - trackRect.top - track.clientTop + track.scrollTop),
    w: roundSubpixel(activeRect.width),
    h: roundSubpixel(activeRect.height),
  }
}

function setPillValue(track: HTMLElement, name: string, value: string) {
  if (track.style.getPropertyValue(name) !== value) track.style.setProperty(name, value)
}

function syncTrack(track: HTMLElement, measured: ReturnType<typeof measureActivePillRect>) {
  if (!measured) {
    delete track.dataset.pillReady
    delete track.dataset.pillAnimated
    return
  }

  const { x, y, w, h } = measured

  const wasReady = track.dataset.pillReady === 'true'
  const isGlobalNav = track.classList.contains('workspace-global-nav')

  if (
    !wasReady
    && isGlobalNav
    && lastGlobalNavPill
    && Date.now() - lastGlobalNavPill.ts < 1400
    && (Math.abs(lastGlobalNavPill.x - x) > 2 || Math.abs(lastGlobalNavPill.w - w) > 2)
  ) {
    // Carry the active capsule from the previous route's topbar position so the pill glides across route swaps.
    setPillValue(track, '--sf-pill-x', `${lastGlobalNavPill.x}px`)
    setPillValue(track, '--sf-pill-y', `${lastGlobalNavPill.y}px`)
    setPillValue(track, '--sf-pill-w', `${lastGlobalNavPill.w}px`)
    setPillValue(track, '--sf-pill-h', `${lastGlobalNavPill.h}px`)
    track.dataset.pillReady = 'true'
    lastGlobalNavPill = { x, y, w, h, ts: Date.now() }
    requestAnimationFrame(() => {
      if (!track.isConnected || track.dataset.pillReady !== 'true' || isMotionReduced()) return
      track.dataset.pillAnimated = 'true'
      requestAnimationFrame(() => {
        if (!track.isConnected) return
        setPillValue(track, '--sf-pill-x', `${x}px`)
        setPillValue(track, '--sf-pill-y', `${y}px`)
        setPillValue(track, '--sf-pill-w', `${w}px`)
        setPillValue(track, '--sf-pill-h', `${h}px`)
      })
    })
    return
  }

  setPillValue(track, '--sf-pill-x', `${x}px`)
  setPillValue(track, '--sf-pill-y', `${y}px`)
  setPillValue(track, '--sf-pill-w', `${w}px`)
  setPillValue(track, '--sf-pill-h', `${h}px`)

  if (isGlobalNav) {
    lastGlobalNavPill = { x, y, w, h, ts: Date.now() }
  }

  if (!wasReady) {
    track.dataset.pillReady = 'true'
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        if (track.isConnected && track.dataset.pillReady === 'true' && !isMotionReduced()) {
          track.dataset.pillAnimated = 'true'
        }
      })
    })
  }
}

const dirtyTracks = new Set<HTMLElement>()
let syncAll = false
const followUpDirtyTracks = new Set<HTMLElement>()
let followUpSyncAll = false
const observedTracks = new WeakSet<HTMLElement>()
let trackResizeObserver: ResizeObserver | null = null

function observeTrack(track: HTMLElement) {
  if (!trackResizeObserver || observedTracks.has(track)) return
  observedTracks.add(track)
  trackResizeObserver.observe(track)
}

export function registerSlidingTrack(track: HTMLElement | null): () => void {
  if (!track) return () => {}
  observeTrack(track)
  scheduleTrackSync(false, track)
  return () => {
    trackResizeObserver?.unobserve(track)
    observedTracks.delete(track)
    dirtyTracks.delete(track)
    followUpDirtyTracks.delete(track)
  }
}

function updateTracks(tracks: Iterable<HTMLElement>) {
  const reduced = isMotionReduced()
  const measurements = []
  for (const track of tracks) {
    if (!track.isConnected) continue
    observeTrack(track)
    const active = reduced ? null : track.querySelector<HTMLElement>(ACTIVE_ITEM_SELECTOR)
    measurements.push({ track, rect: active ? measureActivePillRect(track, active) : null })
  }
  for (const { track, rect } of measurements) syncTrack(track, rect)
}

export function syncSlidingIndicators() {
  if (typeof document === 'undefined') return
  updateTracks(document.querySelectorAll<HTMLElement>(SLIDING_TRACK_SELECTOR))
}

function scheduleTrackSync(followUp = false, track?: HTMLElement) {
  if (typeof window === 'undefined') return
  if (track) {
    observeTrack(track)
    dirtyTracks.add(track)
  } else {
    syncAll = true
  }
  if (!trackSyncRaf) {
    trackSyncRaf = requestAnimationFrame(() => {
      trackSyncRaf = 0
      if (syncAll) syncSlidingIndicators()
      else updateTracks(dirtyTracks)
      dirtyTracks.clear()
      syncAll = false
    })
  }
  if (followUp) {
    if (track) followUpDirtyTracks.add(track)
    else followUpSyncAll = true
    if (delayedTrackTimer) clearTimeout(delayedTrackTimer)
    delayedTrackTimer = setTimeout(() => {
      delayedTrackTimer = null
      const batchAll = followUpSyncAll
      const batchTracks = batchAll ? [] : [...followUpDirtyTracks]
      followUpSyncAll = false
      followUpDirtyTracks.clear()
      if (batchAll) {
        scheduleTrackSync(false)
      } else {
        for (const item of batchTracks) {
          if (item.isConnected) scheduleTrackSync(false, item)
        }
      }
    }, 260)
  }
}

function markChangedTracks(mutations: MutationRecord[]) {
  for (const mutation of mutations) {
    if (mutation.target instanceof Element) {
      const track = mutation.target.closest<HTMLElement>(SLIDING_TRACK_SELECTOR)
      if (track) scheduleTrackSync(false, track)
    }
    for (const node of mutation.addedNodes) {
      if (!(node instanceof HTMLElement)) continue
      if (node.matches(SLIDING_TRACK_SELECTOR)) scheduleTrackSync(false, node)
      for (const child of node.querySelectorAll<HTMLElement>(SLIDING_TRACK_SELECTOR)) {
        scheduleTrackSync(false, child)
      }
    }
  }
}

export function initMotionEngine() {
  if (initialized || typeof window === 'undefined' || typeof document === 'undefined') return
  initialized = true

  if (typeof ResizeObserver !== 'undefined') {
    trackResizeObserver = new ResizeObserver(entries => {
      for (const entry of entries) {
        if (entry.target instanceof HTMLElement && entry.target.isConnected) {
          scheduleTrackSync(false, entry.target)
        }
      }
    })
  }

  document.addEventListener('pointermove', handlePointerMove, { passive: true })
  document.addEventListener('pointerleave', clearSpotlight, { passive: true })
  window.addEventListener('blur', clearSpotlight, { passive: true })
  window.addEventListener('resize', () => scheduleTrackSync(false), { passive: true })
  document.addEventListener('click', event => {
    if (!(event.target instanceof Element)) return
    const navTrack = event.target.closest<HTMLElement>('.workspace-global-nav')
    if (navTrack) {
      const currentActive = navTrack.querySelector<HTMLElement>(ACTIVE_ITEM_SELECTOR)
      const measured = currentActive ? measureActivePillRect(navTrack, currentActive) : null
      if (measured) {
        lastGlobalNavPill = { ...measured, ts: Date.now() }
      }
    }
    const track = event.target.closest<HTMLElement>(SLIDING_TRACK_SELECTOR)
    if (track) scheduleTrackSync(true, track)
  }, { passive: true })

  if (typeof MutationObserver !== 'undefined') {
    const bodyObserver = new MutationObserver(markChangedTracks)
    if (document.body) {
      bodyObserver.observe(document.body, {
        subtree: true,
        childList: true,
        attributes: true,
        attributeFilter: ['aria-pressed', 'aria-selected', 'aria-current', 'class'],
      })
    }

    const rootObserver = new MutationObserver(() => {
      if (!isSpotlightAllowed()) clearSpotlight()
      scheduleTrackSync(true)
    })
    rootObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-motion', 'data-shadows', 'data-density', 'data-font-scale', 'data-radius', 'data-theme', 'lang'],
    })
  }

  const reducedMotionQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)')
  reducedMotionQuery?.addEventListener?.('change', () => {
    if (!isSpotlightAllowed()) clearSpotlight()
    scheduleTrackSync(false)
  })

  if (document.fonts?.ready) {
    void document.fonts.ready.then(() => scheduleTrackSync(false))
  }

  scheduleTrackSync(true)
}

export type ThemeTransitionOrigin =
  | Event
  | MouseEvent
  | { clientX?: number; clientY?: number; x?: number; y?: number }
  | null
  | undefined

function extractOriginPoint(origin: ThemeTransitionOrigin): { x: number; y: number } {
  const fallback = {
    x: typeof window !== 'undefined' ? window.innerWidth * 0.5 : 0,
    y: typeof window !== 'undefined' ? window.innerHeight * 0.25 : 0,
  }
  if (!origin) return fallback
  const clientX = 'clientX' in origin ? origin.clientX : ('x' in origin ? origin.x : undefined)
  const clientY = 'clientY' in origin ? origin.clientY : ('y' in origin ? origin.y : undefined)
  if (typeof clientX === 'number' && typeof clientY === 'number' && (clientX > 0 || clientY > 0)) {
    return { x: clientX, y: clientY }
  }
  if (origin instanceof Event) {
    const el = origin.currentTarget instanceof Element
      ? origin.currentTarget
      : origin.target instanceof Element
        ? origin.target
        : null
    if (el) {
      const rect = el.getBoundingClientRect()
      if (rect.width > 0 || rect.height > 0) {
        return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 }
      }
    }
  }
  return fallback
}

export function runThemeViewTransition(applyChange: () => void, origin?: ThemeTransitionOrigin) {
  if (typeof document === 'undefined' || typeof window === 'undefined') {
    applyChange()
    return
  }
  const doc = document as DocumentWithViewTransition
  if (
    typeof doc.startViewTransition !== 'function'
    || isMotionReduced()
    || document.visibilityState !== 'visible'
  ) {
    applyChange()
    return
  }

  const { x, y } = extractOriginPoint(origin)
  const endRadius = Math.hypot(
    Math.max(x, window.innerWidth - x),
    Math.max(y, window.innerHeight - y),
  )

  const root = document.documentElement
  root.dataset.themeTransitioning = 'true'
  try {
    const transition = doc.startViewTransition(() => {
      applyChange()
    })
    void transition.ready
      .then(() => {
        root.animate(
          {
            clipPath: [
              `circle(0px at ${x}px ${y}px)`,
              `circle(${endRadius}px at ${x}px ${y}px)`,
            ],
          },
          {
            duration: 480,
            easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
            pseudoElement: '::view-transition-new(root)',
          },
        )
      })
      .catch(() => {
        /* Ignore cancelled view transitions during rapid switches. */
      })
    void transition.finished
      .catch(() => {
        /* Ignore cancelled transition promise. */
      })
      .finally(() => {
        delete root.dataset.themeTransitioning
      })
  } catch {
    delete root.dataset.themeTransitioning
    applyChange()
  }
}
