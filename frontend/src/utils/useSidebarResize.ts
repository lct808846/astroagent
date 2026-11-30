import { computed, onBeforeUnmount, onMounted, ref, type Ref } from 'vue'

interface SidebarResizeOptions {
  storageKey: string
  minWidth: number
  maxWidth: number
  defaultWidth: number
}

export function useSidebarResize(sidebar: Ref<HTMLElement | null>, options: SidebarResizeOptions) {
  const viewport = ref(typeof window === 'undefined' ? 1440 : window.innerWidth)
  const resizing = ref(false)
  let finishDrag: (() => void) | undefined

  function loadWidth() {
    try {
      const value = Number(localStorage.getItem(options.storageKey))
      if (Number.isFinite(value) && value >= options.minWidth) return Math.round(value)
    } catch { /* Keep the default if browser storage is unavailable. */ }
    return null
  }

  const savedWidth = ref(loadWidth())
  const maxWidth = computed(() => Math.max(options.minWidth, Math.min(options.maxWidth, viewport.value - 450)))
  const clampWidth = (width: number) => Math.round(Math.min(maxWidth.value, Math.max(options.minWidth, width)))
  const width = computed(() => viewport.value > 980 && savedWidth.value !== null ? clampWidth(savedWidth.value) : null)
  const visibleWidth = () => sidebar.value?.getBoundingClientRect().width || width.value || options.defaultWidth

  function saveWidth() {
    try {
      if (savedWidth.value === null) localStorage.removeItem(options.storageKey)
      else localStorage.setItem(options.storageKey, String(savedWidth.value))
    } catch { /* Width remains available for the current page. */ }
  }

  function start(event: PointerEvent) {
    if (event.button !== 0 || viewport.value <= 980) return
    event.preventDefault()
    finishDrag?.()
    const handle = event.currentTarget as HTMLElement
    const pointer = event.pointerId, startX = event.clientX, startWidth = visibleWidth()
    resizing.value = true
    document.body.classList.add('workbench-is-resizing')
    try { handle.setPointerCapture(pointer) } catch { /* Window listeners also track the drag. */ }

    const move = (event: PointerEvent) => {
      if (event.pointerId === pointer) savedWidth.value = clampWidth(startWidth + event.clientX - startX)
    }
    const end = (event: PointerEvent) => { if (event.pointerId === pointer) finish() }
    function finish() {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', end)
      window.removeEventListener('pointercancel', end)
      handle.removeEventListener('lostpointercapture', end)
      document.body.classList.remove('workbench-is-resizing')
      resizing.value = false
      finishDrag = undefined
      saveWidth()
    }

    finishDrag = finish
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', end)
    window.addEventListener('pointercancel', end)
    handle.addEventListener('lostpointercapture', end)
  }

  function step(delta: number) {
    if (viewport.value <= 980) return
    savedWidth.value = clampWidth(visibleWidth() + delta)
    saveWidth()
  }

  function reset() {
    savedWidth.value = null
    saveWidth()
  }

  function updateViewport() {
    viewport.value = window.innerWidth
    if (viewport.value <= 980) finishDrag?.()
  }

  onMounted(() => window.addEventListener('resize', updateViewport, { passive: true }))
  onBeforeUnmount(() => {
    finishDrag?.()
    window.removeEventListener('resize', updateViewport)
  })

  return { width, resizing, start, step, reset }
}
