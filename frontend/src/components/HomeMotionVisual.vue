<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{
  asset: 'aphelion' | 'discovery' | 'radio' | 'orion' | 'footer' | 'login'
  alt: string
  motionRestricted: boolean
}>()

const systemRestricted = ref(
  typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches,
)
const restricted = computed(() => props.motionRestricted || systemRestricted.value)
let motionQuery: MediaQueryList | undefined

function onMotionPreference() {
  systemRestricted.value = motionQuery?.matches ?? false
}

const root = ref<HTMLElement | null>(null)
const media = ref<HTMLVideoElement | null>(null)
const visible = ref(false)
const seen = ref(false)
const pageVisible = ref(true)
const ready = ref(false)
const posterReady = ref(false)
const source = ref('')
const offsetX = ref(0)
const offsetY = ref(0)
const poster = computed(() => `/home-deep-space/${props.asset}-motion-poster.jpg`)
let observer: IntersectionObserver | undefined
let parent: HTMLElement | null = null
let pointerFrame = 0
let pointerX = 0
let pointerY = 0
let frameRequest: number | undefined
let frameVideo: HTMLVideoElement | undefined
let paintRaf = 0

function cancelPendingFrame() {
  if (frameRequest !== undefined) {
    frameVideo?.cancelVideoFrameCallback?.(frameRequest)
    frameRequest = undefined
  }
  frameVideo = undefined
  if (paintRaf) cancelAnimationFrame(paintRaf)
  paintRaf = 0
}

function hideMedia() {
  cancelPendingFrame()
  ready.value = false
}

function waitForMedia() {
  // Once a frame has been presented, waiting (including a native loop seek)
  // is temporary; don't flash the static poster. Emptied/error still reset it.
  if (!ready.value) cancelPendingFrame()
}

function revealMedia() {
  const video = media.value
  if (!video || restricted.value || ready.value) return
  cancelPendingFrame()
  const presented = () => {
    frameRequest = undefined
    frameVideo = undefined
    paintRaf = 0
    if (media.value === video && !restricted.value && video.readyState >= 2 && video.videoWidth > 0) {
      ready.value = true
    }
  }
  // The playback event alone does not mean the compositor has a video frame.
  // Keep the still artwork visible until initial playback or a new source presents a frame.
  if (typeof video.requestVideoFrameCallback === 'function') {
    frameVideo = video
    frameRequest = video.requestVideoFrameCallback(presented)
  } else {
    paintRaf = requestAnimationFrame(() => {
      paintRaf = requestAnimationFrame(presented)
    })
  }
}

async function revealPoster(event: Event) {
  const image = event.currentTarget as HTMLImageElement
  const currentSource = image.currentSrc
  try {
    // A baseline JPEG can expose its still-undecoded white rows on a slow connection.
    if (typeof image.decode === 'function') await image.decode()
    if (image.isConnected && image.currentSrc === currentSource && image.complete && image.naturalWidth > 0) {
      posterReady.value = true
    }
  } catch {
    posterReady.value = false
  }
}

function selectSource() {
  const bounds = root.value?.getBoundingClientRect()
  const physicalSize = Math.max(bounds?.width ?? 0, bounds?.height ?? 0) * window.devicePixelRatio
  const quality = window.innerWidth <= 720 ? '720' : physicalSize >= 2400 ? '4k' : '1080'
  source.value = `/home-deep-space/${props.asset}-motion-${quality}.mp4`
}

function onVisibility() {
  pageVisible.value = !document.hidden
}

function onPointerMove(event: PointerEvent) {
  if (restricted.value || event.pointerType === 'touch' || !parent) return
  pointerX = event.clientX
  pointerY = event.clientY
  if (pointerFrame) return
  pointerFrame = requestAnimationFrame(() => {
    pointerFrame = 0
    if (!parent) return
    const rect = parent.getBoundingClientRect()
    const nx = (pointerX - rect.left) / Math.max(1, rect.width) - 0.5
    const ny = (pointerY - rect.top) / Math.max(1, rect.height) - 0.5
    offsetX.value = Math.max(-1, Math.min(1, nx * 2)) * Math.min(22, rect.width * .028)
    offsetY.value = Math.max(-1, Math.min(1, ny * 2)) * Math.min(15, rect.height * .028)
  })
}

function resetPointer() {
  if (pointerFrame) cancelAnimationFrame(pointerFrame)
  pointerFrame = 0
  offsetX.value = 0
  offsetY.value = 0
}

watch([media, visible, pageVisible, restricted], () => {
  const video = media.value
  if (restricted.value) resetPointer()
  if (!video || restricted.value) {
    hideMedia()
    return
  }
  if (!visible.value || !pageVisible.value) {
    video.pause()
    return
  }
  video.muted = true
  void video.play().catch(() => {
    if (media.value === video) hideMedia()
  })
}, { flush: 'post' })

onMounted(() => {
  onVisibility()
  motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
  motionQuery.addEventListener('change', onMotionPreference)
  onMotionPreference()
  parent = root.value?.parentElement ?? null
  parent?.addEventListener('pointermove', onPointerMove, { passive: true })
  parent?.addEventListener('pointerleave', resetPointer)
  document.addEventListener('visibilitychange', onVisibility)
  if (root.value && typeof IntersectionObserver !== 'undefined') {
    observer = new IntersectionObserver(([entry]) => {
      if (!entry) return
      visible.value = entry.isIntersecting
      if (entry.isIntersecting && !seen.value) {
        selectSource()
        seen.value = true
      }
    })
    observer.observe(root.value)
  } else {
    selectSource()
    seen.value = true
    visible.value = true
  }
})

onBeforeUnmount(() => {
  observer?.disconnect()
  motionQuery?.removeEventListener('change', onMotionPreference)
  parent?.removeEventListener('pointermove', onPointerMove)
  parent?.removeEventListener('pointerleave', resetPointer)
  document.removeEventListener('visibilitychange', onVisibility)
  cancelPendingFrame()
  media.value?.pause()
  resetPointer()
})
</script>

<template>
  <div
    ref="root"
    class="home-motion-visual"
    :class="{ 'is-motion-static': restricted }"
    :style="{ '--motion-x': `${offsetX}px`, '--motion-y': `${offsetY}px` }"
  >
    <img
      :src="poster"
      :alt="alt"
      :class="{ 'is-poster-ready': posterReady }"
      :loading="asset === 'login' ? 'eager' : 'lazy'"
      decoding="async"
      @load="revealPoster"
      @error="posterReady = false"
    />
    <video
      v-if="seen && source && !restricted"
      ref="media"
      :class="{ 'is-ready': ready }"
      :src="source"
      preload="metadata"
      muted
      loop
      playsinline
      disablepictureinpicture
      aria-hidden="true"
      @playing="revealMedia"
      @waiting="waitForMedia"
      @emptied="hideMedia"
      @error="hideMedia"
    />
  </div>
</template>

<style scoped>
.home-motion-visual {
  overflow: hidden;
  background: #011826;
  pointer-events: none;
}

.home-motion-visual :is(img, video) {
  position: absolute;
  inset: -4%;
  width: 108%;
  height: 108%;
  max-width: none;
  object-fit: cover;
  object-position: inherit;
  display: block;
  transform: translate3d(var(--motion-x, 0px), var(--motion-y, 0px), 0);
  transition: transform 360ms cubic-bezier(.2, .65, .3, 1), opacity 240ms ease;
}

.home-motion-visual img {
  background: #011826;
  visibility: hidden;
  opacity: 0;
}

.home-motion-visual img.is-poster-ready {
  visibility: visible;
  opacity: 1;
}

.home-motion-visual video {
  background: #011826;
  visibility: hidden;
  opacity: 0;
}

.home-motion-visual video.is-ready {
  visibility: visible;
  opacity: 1;
}

.home-motion-visual.is-motion-static :is(img, video) {
  inset: 0;
  width: 100%;
  height: 100%;
  transform: none;
  transition: none;
}

@media (prefers-reduced-motion: reduce) {
  .home-motion-visual :is(img, video) {
    inset: 0;
    width: 100%;
    height: 100%;
    transform: none;
    transition: none;
  }
}
</style>
