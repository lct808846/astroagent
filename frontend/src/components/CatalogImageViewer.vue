<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogDetail, ImageColormap, ImageInterval, ImageStretch } from '../api/catalogs'
import UiSelect from './UiSelect.vue'

const props = defineProps<{ detail: CatalogDetail }>()
const emit = defineEmits<{ error: [unknown]; notice: [string] }>()

const interval = ref<ImageInterval>('zscale')
const stretch = ref<ImageStretch>('asinh')
const cmap = ref<ImageColormap>('gray')
const invert = ref(false)
const zoom = ref(1)
const pan = ref({ x: 0, y: 0 })
const dragging = ref(false)
const dragOrigin = ref({ x: 0, y: 0, panX: 0, panY: 0 })
const loading = ref(true)
const loadError = ref('')
const busy = ref(false)
const headerFilter = ref('')

const intervalOptions: readonly { value: ImageInterval; label: string }[] = [
  { value: 'zscale', label: 'ZScale 自动' },
  { value: 'p995', label: '99.5% 分位' },
  { value: 'p99', label: '99% 分位' },
  { value: 'minmax', label: '全范围 MinMax' },
]
const stretchOptions: readonly { value: ImageStretch; label: string }[] = [
  { value: 'asinh', label: 'Asinh 双曲正弦' },
  { value: 'log', label: 'Log 对数' },
  { value: 'linear', label: 'Linear 线性' },
  { value: 'sqrt', label: 'Sqrt 平方根' },
]
const cmapOptions: readonly { value: ImageColormap; label: string }[] = [
  { value: 'gray', label: '经典灰度' },
  { value: 'viridis', label: 'Viridis' },
  { value: 'magma', label: 'Magma' },
  { value: 'inferno', label: 'Inferno' },
]

const imageMeta = computed(() => props.detail.data.image_meta || {})
const imageStats = computed(() => {
  const stats = imageMeta.value.stats
  if (!stats || typeof stats !== 'object' || !('median' in stats) || !('min' in stats) || !('max' in stats)) return null
  const { median, min, max } = stats
  return typeof median === 'number' && typeof min === 'number' && typeof max === 'number'
    ? { median, min, max }
    : null
})
const previewUrl = computed(() =>
  catalogsApi.imagePreviewUrl(props.detail.entry.id, props.detail.data.version, {
    interval: interval.value,
    stretch: stretch.value,
    cmap: cmap.value,
    invert: invert.value,
  }),
)

const filteredHeaders = computed(() => {
  const cards = props.detail.data.header_cards || []
  const q = headerFilter.value.trim().toLowerCase()
  if (!q) return cards
  return cards.filter(card =>
    card.key.toLowerCase().includes(q)
    || card.value.toLowerCase().includes(q)
    || card.comment.toLowerCase().includes(q),
  )
})

watch(previewUrl, () => {
  loading.value = true
  loadError.value = ''
})

function onImageLoad() {
  loading.value = false
  loadError.value = ''
}

function onImageError() {
  loading.value = false
  loadError.value = 'FITS 图像预览渲染失败。'
  emit('error', new Error(loadError.value))
}

function resetView() {
  zoom.value = 1
  pan.value = { x: 0, y: 0 }
}

function adjustZoom(delta: number) {
  const next = Math.max(0.5, Math.min(6, Number((zoom.value + delta).toFixed(2))))
  zoom.value = next
  if (next <= 1) pan.value = { x: 0, y: 0 }
}

function onWheelZoom(event: WheelEvent) {
  adjustZoom(event.deltaY < 0 ? 0.2 : -0.2)
}

function onPointerDown(event: PointerEvent) {
  if (event.button !== 0 || zoom.value <= 1) return
  dragging.value = true
  dragOrigin.value = { x: event.clientX, y: event.clientY, panX: pan.value.x, panY: pan.value.y }
}

function onPointerMove(event: PointerEvent) {
  if (!dragging.value) return
  pan.value = {
    x: dragOrigin.value.panX + (event.clientX - dragOrigin.value.x),
    y: dragOrigin.value.panY + (event.clientY - dragOrigin.value.y),
  }
}

function onPointerUp() {
  dragging.value = false
}

async function downloadOriginal() {
  if (busy.value) return
  busy.value = true
  try {
    await catalogsApi.downloadOriginal(props.detail.entry.id, props.detail.data.version)
  } catch (failure) {
    emit('error', failure)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="ui-card catalog-card" :aria-busy="loading || busy">
    <div class="catalog-heading">
      <div>
        <h2>FITS 图像在线查看器</h2>
        <p class="catalog-section-sub">支持实时调整动态范围、非线形拉伸与伪彩色；以标准天文北向上（North-up）方向渲染。</p>
      </div>
      <div class="catalog-actions">
        <button v-if="detail.entry.policy.allow_download" type="button" class="button-secondary catalog-mini-btn" :disabled="busy" @click="downloadOriginal">
          下载原始 FITS
        </button>
      </div>
    </div>

    <div class="catalog-image-toolbar">
      <label class="catalog-image-control">
        <span>动态区间</span>
        <UiSelect v-model="interval" :options="intervalOptions" variant="compact" aria-label="动态区间" />
      </label>
      <label class="catalog-image-control">
        <span>拉伸函数</span>
        <UiSelect v-model="stretch" :options="stretchOptions" variant="compact" aria-label="拉伸函数" />
      </label>
      <label class="catalog-image-control">
        <span>伪彩色表</span>
        <UiSelect v-model="cmap" :options="cmapOptions" variant="compact" aria-label="伪彩色表" />
      </label>
      <label class="catalog-check-chip">
        <input v-model="invert" type="checkbox" />
        <span>反色显示</span>
      </label>
      <div class="catalog-zoom-group" aria-label="图像缩放控制">
        <button type="button" class="button-secondary catalog-mini-btn" @click="adjustZoom(-0.25)">−</button>
        <span class="ui-pill ui-pill-mono">{{ Math.round(zoom * 100) }}%</span>
        <button type="button" class="button-secondary catalog-mini-btn" @click="adjustZoom(0.25)">+</button>
        <button type="button" class="button-secondary catalog-mini-btn" @click="resetView">适应画布</button>
      </div>
    </div>

    <div
      class="catalog-image-stage"
      :class="{ 'is-pannable': zoom > 1, 'is-dragging': dragging }"
      @wheel.prevent="onWheelZoom"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointerleave="onPointerUp"
      @dblclick="resetView"
    >
      <img
        :src="previewUrl"
        :alt="`${detail.entry.name} FITS 预览图像`"
        class="catalog-image-canvas"
        draggable="false"
        :style="{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }"
        @load="onImageLoad"
        @error="onImageError"
      />
      <div v-if="loading" class="catalog-image-loading">正在渲染图像…</div>
      <p v-else-if="loadError" class="ui-empty-inline">{{ loadError }}</p>
    </div>

    <div class="ui-pill-list">
      <span v-if="imageMeta.width && imageMeta.height" class="ui-pill ui-pill-mono">
        {{ imageMeta.width }} × {{ imageMeta.height }} px
      </span>
      <span v-if="imageMeta.pixel_scale_arcsec" class="ui-pill ui-pill-mono">
        像元尺度 {{ imageMeta.pixel_scale_arcsec }}″/px
      </span>
      <span v-if="imageMeta.fov_width_deg && imageMeta.fov_height_deg" class="ui-pill ui-pill-neutral">
        视场 {{ (Number(imageMeta.fov_width_deg) * 60).toFixed(2) }}′ × {{ (Number(imageMeta.fov_height_deg) * 60).toFixed(2) }}′
      </span>
      <span v-if="imageMeta.filter_name" class="ui-pill ui-pill-accent">滤光片 {{ imageMeta.filter_name }}</span>
      <span v-if="imageMeta.exptime !== undefined && imageMeta.exptime !== null" class="ui-pill ui-pill-neutral">
        曝光 {{ imageMeta.exptime }} s
      </span>
      <span v-if="imageStats" class="ui-pill ui-pill-neutral">
        中位像元值 {{ imageStats.median }} · 范围 [{{ imageStats.min }}, {{ imageStats.max }}]
      </span>
    </div>

    <details v-if="filteredHeaders.length || headerFilter" class="catalog-disclosure">
      <summary>FITS Header 元数据关键字（{{ (detail.data.header_cards || []).length }} 项）</summary>
      <div class="catalog-disclosure-body">
        <input v-model="headerFilter" type="search" placeholder="筛选 Header 关键字或值…" class="catalog-header-filter" />
        <div class="catalog-table-wrap">
          <table class="catalog-data-table">
            <thead>
              <tr>
                <th scope="col">关键字</th>
                <th scope="col">值</th>
                <th scope="col">说明</th>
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
