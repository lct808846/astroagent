<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogDetail, SpectrumPreviewResponse } from '../api/catalogs'
import { useI18n } from '../stores/locale'
import CatalogConversationTarget, { type ConversationDeliveryTarget, type CopiedConversationTarget } from './CatalogConversationTarget.vue'

const { bi } = useI18n()

const props = defineProps<{ detail: CatalogDetail }>()
const emit = defineEmits<{ error: [unknown]; notice: [string] }>()

const copiedTarget = ref<CopiedConversationTarget | null>(null)

const loading = ref(false)
const busy = ref(false)
const spectrum = ref<SpectrumPreviewResponse | null>(null)
const showLines = ref(true)
const showErrors = ref(true)
const redshift = ref(0)
const headerFilter = ref('')

const canvasRef = ref<HTMLCanvasElement | null>(null)
const containerRef = ref<HTMLDivElement | null>(null)

const xRange = ref<[number, number] | null>(null)
const hoverIndex = ref<number | null>(null)
const dragState = ref<{ active: boolean; startX: number; currentX: number }>({
  active: false,
  startX: 0,
  currentX: 0,
})

let resizeObserver: ResizeObserver | null = null
let loadRevision = 0

const hasErrors = computed(() =>
  Boolean(spectrum.value?.error && spectrum.value.error.some(val => val !== null && Number.isFinite(val))),
)

const supportsAngstromLines = computed(() => {
  const unit = (spectrum.value?.wavelength_unit || '').toLowerCase()
  return unit === '' || unit.includes('angstrom') || unit === 'a' || unit === 'å'
})

const visibleLines = computed(() => {
  if (!showLines.value || !spectrum.value || !supportsAngstromLines.value) return []
  const z = Number.isFinite(redshift.value) ? redshift.value : 0
  const [minW, maxW] = currentBounds.value
  return (spectrum.value.spectral_lines ?? [])
    .map(line => ({
      ...line,
      observed: line.wavelength_angstrom * (1 + z),
    }))
    .filter(line => line.observed >= minW && line.observed <= maxW)
})

const currentBounds = computed<[number, number]>(() => {
  if (!spectrum.value || !spectrum.value.wavelength.length) return [0, 1]
  if (xRange.value) return xRange.value
  const w = spectrum.value.wavelength
  return [w[0], w[w.length - 1]]
})

const hoverPoint = computed(() => {
  if (hoverIndex.value === null || !spectrum.value) return null
  const idx = hoverIndex.value
  const w = spectrum.value.wavelength[idx]
  const f = spectrum.value.flux[idx]
  const err = spectrum.value.error?.[idx] ?? null
  if (w === undefined || f === undefined) return null
  const z = Number.isFinite(redshift.value) ? redshift.value : 0
  const rest = 1 + z !== 0 ? w / (1 + z) : w
  return { wavelength: w, restWavelength: rest, flux: f, error: err }
})

const filteredHeaders = computed(() => {
  const cards = spectrum.value?.header_cards || props.detail.data.header_cards || []
  const q = headerFilter.value.trim().toLowerCase()
  if (!q) return cards
  return cards.filter(card =>
    card.key.toLowerCase().includes(q)
    || card.value.toLowerCase().includes(q)
    || card.comment.toLowerCase().includes(q),
  )
})

async function fetchSpectrum() {
  const rev = ++loadRevision
  loading.value = true
  try {
    const data = await catalogsApi.spectrum(props.detail.entry.id, props.detail.data.version)
    if (rev !== loadRevision) return
    spectrum.value = data
    redshift.value = typeof data.redshift === 'number' && Number.isFinite(data.redshift) ? data.redshift : 0
    xRange.value = null
    hoverIndex.value = null
    await nextTick()
    drawCanvas()
  } catch (failure) {
    if (rev === loadRevision) emit('error', failure)
  } finally {
    if (rev === loadRevision) loading.value = false
  }
}

function resetZoom() {
  xRange.value = null
  drawCanvas()
}

function drawCanvas() {
  const canvas = canvasRef.value
  const container = containerRef.value
  const data = spectrum.value
  if (!canvas || !container || !data || !data.wavelength.length) return

  const dpr = window.devicePixelRatio || 1
  const rect = container.getBoundingClientRect()
  const width = Math.max(320, Math.floor(rect.width))
  const height = 340
  canvas.width = Math.floor(width * dpr)
  canvas.height = Math.floor(height * dpr)
  canvas.style.width = `${width}px`
  canvas.style.height = `${height}px`

  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, width, height)

  const dark = document.documentElement.getAttribute('data-theme-mode') === 'dark'
  const inkColor = dark ? '#e2e8f0' : '#0f172a'
  const mutedColor = dark ? 'rgba(148, 163, 184, 0.85)' : 'rgba(71, 85, 105, 0.85)'
  const gridColor = dark ? 'rgba(148, 163, 184, 0.14)' : 'rgba(15, 23, 42, 0.08)'
  const lineColor = dark ? '#60a5fa' : '#2563eb'
  const errFill = dark ? 'rgba(96, 165, 250, 0.18)' : 'rgba(37, 99, 235, 0.14)'

  const padLeft = 64
  const padRight = 20
  const padTop = 30
  const padBottom = 42
  const plotW = Math.max(40, width - padLeft - padRight)
  const plotH = Math.max(40, height - padTop - padBottom)

  const [minW, maxW] = currentBounds.value
  const waves = data.wavelength
  const fluxes = data.flux
  const errs = data.error

  const visibleIdx: number[] = []
  let minY = Infinity
  let maxY = -Infinity
  for (let i = 0; i < waves.length; i++) {
    const w = waves[i]
    if (w < minW || w > maxW) continue
    visibleIdx.push(i)
    const f = fluxes[i]
    if (f < minY) minY = f
    if (f > maxY) maxY = f
  }
  if (!visibleIdx.length) return

  if (!Number.isFinite(minY) || !Number.isFinite(maxY)) return
  if (Math.abs(maxY - minY) < 1e-12) {
    const delta = Math.abs(minY) * 0.1 || 1
    minY -= delta
    maxY += delta
  } else {
    const padY = (maxY - minY) * 0.08
    minY -= padY
    maxY += padY
  }

  const xOf = (w: number) => padLeft + ((w - minW) / Math.max(1e-9, maxW - minW)) * plotW
  const yOf = (f: number) => padTop + (1 - (f - minY) / Math.max(1e-12, maxY - minY)) * plotH

  // Grid & axes
  ctx.strokeStyle = gridColor
  ctx.lineWidth = 1
  const yTicks = 5
  ctx.font = '11px ui-monospace, SFMono-Regular, Menlo, monospace'
  ctx.fillStyle = mutedColor
  ctx.textAlign = 'right'
  ctx.textBaseline = 'middle'
  for (let i = 0; i <= yTicks; i++) {
    const val = minY + ((maxY - minY) * i) / yTicks
    const py = yOf(val)
    ctx.beginPath()
    ctx.moveTo(padLeft, py)
    ctx.lineTo(width - padRight, py)
    ctx.stroke()
    const label = Math.abs(val) >= 1e4 || (val !== 0 && Math.abs(val) < 1e-2) ? val.toExponential(2) : val.toFixed(2)
    ctx.fillText(label, padLeft - 8, py)
  }

  const xTicks = 6
  ctx.textAlign = 'center'
  ctx.textBaseline = 'top'
  for (let i = 0; i <= xTicks; i++) {
    const val = minW + ((maxW - minW) * i) / xTicks
    const px = xOf(val)
    ctx.beginPath()
    ctx.moveTo(px, padTop)
    ctx.lineTo(px, height - padBottom)
    ctx.stroke()
    ctx.fillText(val.toFixed(1), px, height - padBottom + 8)
  }

  // Axis labels
  ctx.fillStyle = mutedColor
  ctx.font = '11.5px system-ui, -apple-system, sans-serif'
  ctx.textAlign = 'center'
  ctx.fillText(bi(`波长 (${data.wavelength_unit || 'Angstrom'})`, `Wavelength (${data.wavelength_unit || 'Angstrom'})`), padLeft + plotW / 2, height - 16)

  // Clip plot region
  ctx.save()
  ctx.beginPath()
  ctx.rect(padLeft, padTop, plotW, plotH)
  ctx.clip()

  // Error band
  if (showErrors.value && hasErrors.value && errs) {
    ctx.fillStyle = errFill
    ctx.beginPath()
    for (let k = 0; k < visibleIdx.length; k++) {
      const idx = visibleIdx[k]
      const e = errs[idx] ?? 0
      const px = xOf(waves[idx])
      const py = yOf(fluxes[idx] + e)
      if (k === 0) ctx.moveTo(px, py)
      else ctx.lineTo(px, py)
    }
    for (let k = visibleIdx.length - 1; k >= 0; k--) {
      const idx = visibleIdx[k]
      const e = errs[idx] ?? 0
      ctx.lineTo(xOf(waves[idx]), yOf(fluxes[idx] - e))
    }
    ctx.closePath()
    ctx.fill()
  }

  // Spectrum trace
  ctx.strokeStyle = lineColor
  ctx.lineWidth = 1.5
  ctx.beginPath()
  for (let k = 0; k < visibleIdx.length; k++) {
    const idx = visibleIdx[k]
    const px = xOf(waves[idx])
    const py = yOf(fluxes[idx])
    if (k === 0) ctx.moveTo(px, py)
    else ctx.lineTo(px, py)
  }
  ctx.stroke()

  // Spectral lines overlay
  let lastLabelX = -100
  for (const line of visibleLines.value) {
    const px = xOf(line.observed)
    const color = line.kind === 'balmer' ? '#f59e0b' : line.kind === 'emission' ? '#10b981' : '#ec4899'
    ctx.strokeStyle = color
    ctx.lineWidth = 1
    ctx.setLineDash([4, 4])
    ctx.beginPath()
    ctx.moveTo(px, padTop)
    ctx.lineTo(px, padTop + plotH)
    ctx.stroke()
    ctx.setLineDash([])
    if (px - lastLabelX >= 42) {
      ctx.fillStyle = color
      ctx.font = '600 10.5px system-ui, -apple-system, sans-serif'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'bottom'
      ctx.fillText(line.name, px, padTop + 14)
      lastLabelX = px
    }
  }

  // Drag zoom highlight
  if (dragState.value.active) {
    const x1 = Math.max(padLeft, Math.min(dragState.value.startX, dragState.value.currentX))
    const x2 = Math.min(width - padRight, Math.max(dragState.value.startX, dragState.value.currentX))
    ctx.fillStyle = dark ? 'rgba(96, 165, 250, 0.16)' : 'rgba(37, 99, 235, 0.12)'
    ctx.fillRect(x1, padTop, Math.max(1, x2 - x1), plotH)
  }

  // Hover crosshair
  if (hoverIndex.value !== null && waves[hoverIndex.value] !== undefined) {
    const hw = waves[hoverIndex.value]
    const hf = fluxes[hoverIndex.value]
    if (hw >= minW && hw <= maxW) {
      const px = xOf(hw)
      const py = yOf(hf)
      ctx.strokeStyle = mutedColor
      ctx.lineWidth = 1
      ctx.setLineDash([2, 3])
      ctx.beginPath()
      ctx.moveTo(px, padTop)
      ctx.lineTo(px, padTop + plotH)
      ctx.stroke()
      ctx.setLineDash([])
      ctx.fillStyle = inkColor
      ctx.beginPath()
      ctx.arc(px, py, 3.5, 0, Math.PI * 2)
      ctx.fill()
    }
  }

  ctx.restore()

  // Border around plot area
  ctx.strokeStyle = gridColor
  ctx.strokeRect(padLeft, padTop, plotW, plotH)
}

function pointerToWavelength(clientX: number): number | null {
  const canvas = canvasRef.value
  if (!canvas || !spectrum.value) return null
  const rect = canvas.getBoundingClientRect()
  const x = clientX - rect.left
  const padLeft = 64
  const padRight = 20
  const plotW = Math.max(40, rect.width - padLeft - padRight)
  const frac = Math.max(0, Math.min(1, (x - padLeft) / plotW))
  const [minW, maxW] = currentBounds.value
  return minW + frac * (maxW - minW)
}

function findNearestIndex(targetW: number): number | null {
  const waves = spectrum.value?.wavelength
  if (!waves?.length) return null
  let lo = 0
  let hi = waves.length - 1
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (waves[mid] < targetW) lo = mid + 1
    else hi = mid
  }
  if (lo > 0 && Math.abs(waves[lo - 1] - targetW) < Math.abs(waves[lo] - targetW)) return lo - 1
  return lo
}

function onPointerDown(event: PointerEvent) {
  if (event.button !== 0 || !canvasRef.value) return
  const rect = canvasRef.value.getBoundingClientRect()
  dragState.value = { active: true, startX: event.clientX - rect.left, currentX: event.clientX - rect.left }
}

function onPointerMove(event: PointerEvent) {
  const canvas = canvasRef.value
  if (!canvas) return
  const rect = canvas.getBoundingClientRect()
  if (dragState.value.active) {
    dragState.value.currentX = event.clientX - rect.left
  }
  const wave = pointerToWavelength(event.clientX)
  hoverIndex.value = wave !== null ? findNearestIndex(wave) : null
  drawCanvas()
}

function onPointerUp() {
  if (!dragState.value.active || !canvasRef.value) return
  const { startX, currentX } = dragState.value
  dragState.value.active = false
  if (Math.abs(currentX - startX) >= 10) {
    const rect = canvasRef.value.getBoundingClientRect()
    const padLeft = 64
    const padRight = 20
    const plotW = Math.max(40, rect.width - padLeft - padRight)
    const [minW, maxW] = currentBounds.value
    const f1 = Math.max(0, Math.min(1, (Math.min(startX, currentX) - padLeft) / plotW))
    const f2 = Math.max(0, Math.min(1, (Math.max(startX, currentX) - padLeft) / plotW))
    const nextMin = minW + f1 * (maxW - minW)
    const nextMax = minW + f2 * (maxW - minW)
    if (nextMax > nextMin) xRange.value = [nextMin, nextMax]
  }
  drawCanvas()
}

function onWheelZoom(event: WheelEvent) {
  if (!spectrum.value) return
  const centerW = pointerToWavelength(event.clientX)
  if (centerW === null) return
  const full = spectrum.value.wavelength
  const fullMin = full[0]
  const fullMax = full[full.length - 1]
  const [curMin, curMax] = currentBounds.value
  const factor = event.deltaY < 0 ? 0.78 : 1.28
  const span = Math.max((fullMax - fullMin) * 0.005, Math.min(fullMax - fullMin, (curMax - curMin) * factor))
  const ratio = (centerW - curMin) / Math.max(1e-9, curMax - curMin)
  let nextMin = centerW - ratio * span
  let nextMax = nextMin + span
  if (nextMin < fullMin) { nextMin = fullMin; nextMax = Math.min(fullMax, fullMin + span) }
  if (nextMax > fullMax) { nextMax = fullMax; nextMin = Math.max(fullMin, fullMax - span) }
  xRange.value = nextMax - nextMin >= (fullMax - fullMin) * 0.995 ? null : [nextMin, nextMax]
  drawCanvas()
}

async function runAction(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try { await task() } catch (failure) { emit('error', failure) }
  finally { busy.value = false }
}

function downloadOriginal() {
  return runAction(() => catalogsApi.downloadOriginal(props.detail.entry.id, props.detail.data.version))
}

function copyToConversation(target: ConversationDeliveryTarget) {
  return runAction(async () => {
    const saved = await catalogsApi.copy(
      props.detail.entry.id,
      props.detail.data.version,
      null,
      target.projectId,
      target.conversationId,
    )
    copiedTarget.value = {
      projectId: target.projectId,
      conversationId: target.conversationId,
      datasetId: saved.id,
    }
    emit('notice', bi(`已将光谱数据表送入对话「${target.conversationTitle}」。`, `Sent spectrum table to "${target.conversationTitle}".`))
  })
}

watch(() => [props.detail.entry.id, props.detail.data.version], () => {
  copiedTarget.value = null
  void fetchSpectrum()
}, { immediate: true })
watch([showLines, showErrors, redshift], () => { drawCanvas() })

onMounted(() => {
  if (typeof ResizeObserver !== 'undefined' && containerRef.value) {
    resizeObserver = new ResizeObserver(() => drawCanvas())
    resizeObserver.observe(containerRef.value)
  }
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})
</script>

<template>
  <section class="ui-card catalog-card" :aria-busy="loading || busy">
    <div class="catalog-heading">
      <div>
        <h2>{{ bi('交互式光谱预览', 'Interactive Spectrum Viewer') }}</h2>
        <p class="catalog-section-sub">{{ bi('支持鼠标框选与滚轮缩放波长范围；可开启典型吸收/发射线标注并调节红移 z 进行对齐。', 'Drag to zoom or use scroll wheel across wavelengths; toggle emission/absorption lines and tune redshift z.') }}</p>
      </div>
      <div class="catalog-actions">
        <button v-if="xRange" type="button" class="button-secondary catalog-mini-btn" @click="resetZoom">
          {{ bi('重置缩放', 'Reset Zoom') }}
        </button>
        <button v-if="detail.entry.policy.allow_download" type="button" class="button-secondary catalog-mini-btn" :disabled="busy" @click="downloadOriginal">
          {{ bi('下载原始光谱', 'Download Raw Spectrum') }}
        </button>
      </div>
    </div>

    <div class="catalog-spectrum-controls">
      <div class="catalog-checks">
        <label class="catalog-check-chip">
          <input v-model="showLines" type="checkbox" :disabled="!supportsAngstromLines" />
          <span>{{ bi('特征谱线标注', 'Spectral Line Markers') }}</span>
        </label>
        <label v-if="hasErrors" class="catalog-check-chip">
          <input v-model="showErrors" type="checkbox" />
          <span>{{ bi('显示误差带 (±1σ)', 'Error Band (±1σ)') }}</span>
        </label>
      </div>

      <div v-if="supportsAngstromLines && showLines" class="catalog-redshift-control">
        <label class="catalog-redshift-label">
          <span>{{ bi('红移 z', 'Redshift z') }}</span>
          <input v-model.number="redshift" type="range" min="-0.01" max="1.5" step="0.0005" :aria-label="bi('调节红移', 'Adjust redshift')" />
          <input v-model.number="redshift" type="number" min="-0.05" max="10" step="0.0001" class="catalog-redshift-num" :aria-label="bi('红移数值', 'Redshift value')" />
        </label>
        <button type="button" class="catalog-mini-btn button-secondary" @click="redshift = 0">{{ bi('静止系 z=0', 'Rest frame z=0') }}</button>
      </div>
    </div>

    <div ref="containerRef" class="catalog-spectrum-stage">
      <p v-if="loading && !spectrum" class="ui-empty-inline">{{ bi('正在加载光谱曲线…', 'Loading spectrum curve…') }}</p>
      <canvas
        v-else-if="spectrum"
        ref="canvasRef"
        class="catalog-spectrum-canvas"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointerleave="hoverIndex = null; dragState.active = false; drawCanvas()"
        @dblclick="resetZoom"
        @wheel.prevent="onWheelZoom"
      />
      <p v-else class="ui-empty-inline">{{ bi('暂未加载光谱数据。', 'No spectrum data loaded yet.') }}</p>
    </div>

    <div class="catalog-spectrum-readout">
      <span v-if="hoverPoint" class="ui-pill ui-pill-mono">
        λ = {{ hoverPoint.wavelength.toFixed(2) }} {{ spectrum?.wavelength_unit }}
        <template v-if="Math.abs(redshift) > 1e-6"> · {{ bi('静止系', 'Rest') }} {{ hoverPoint.restWavelength.toFixed(2) }}</template>
        · Flux = {{ Math.abs(hoverPoint.flux) < 1e-2 && hoverPoint.flux !== 0 ? hoverPoint.flux.toExponential(3) : hoverPoint.flux.toFixed(4) }}
        <template v-if="hoverPoint.error !== null"> ± {{ hoverPoint.error.toExponential(2) }}</template>
      </span>
      <span v-else class="ui-pill ui-pill-neutral">{{ bi('悬停光谱曲线查看坐标读数，拖拽区间或滚轮可放大细节', 'Hover curve for readouts; drag range or scroll to zoom') }}</span>
      <span v-if="visibleLines.length" class="ui-pill ui-pill-accent">{{ bi(`当前视口标注 ${visibleLines.length} 条特征谱线`, `${visibleLines.length} spectral lines in view`) }}</span>
    </div>

    <div v-if="detail.entry.policy.allow_copy" class="catalog-actions catalog-copy-bar">
      <span class="catalog-copy-label">{{ bi('送入项目对话分析 / 拟合：', 'Send to project chat for analysis / fitting:') }}</span>
      <CatalogConversationTarget
        :preferred-group-name="detail.entry.group_name"
        :disabled="busy"
        :can-send="Boolean(spectrum)"
        button-class="button-primary catalog-mini-btn"
        :button-label="bi('送入对话', 'Send to Chat')"
        :copied-target="copiedTarget"
        @send="copyToConversation"
        @error="emit('error', $event)"
      />
    </div>

    <details v-if="filteredHeaders.length || headerFilter" class="catalog-disclosure">
      <summary>{{ bi(`FITS Header 元数据关键字（${(spectrum?.header_cards || detail.data.header_cards || []).length} 项）`, `FITS Header Keywords (${(spectrum?.header_cards || detail.data.header_cards || []).length})`) }}</summary>
      <div class="catalog-disclosure-body">
        <input v-model="headerFilter" type="search" :placeholder="bi('筛选 Header 关键字或值…', 'Filter header keyword or value…')" class="catalog-header-filter" />
        <div class="catalog-table-wrap">
          <table class="catalog-data-table">
            <thead>
              <tr>
                <th scope="col">{{ bi('关键字', 'Keyword') }}</th>
                <th scope="col">{{ bi('值', 'Value') }}</th>
                <th scope="col">{{ bi('说明', 'Comment') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(card, index) in filteredHeaders" :key="`${card.key}-${index}`">
                <th scope="row"><code>{{ card.key }}</code></th>
                <td><code>{{ card.value }}</code></td>
                <td>{{ card.comment || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </details>
  </section>
</template>
