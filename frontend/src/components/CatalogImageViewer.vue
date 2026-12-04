<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogDetail, ImageColormap, ImageInterval, ImageStretch } from '../api/catalogs'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

const { bi } = useI18n()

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

const intervalOptions = computed<{ value: ImageInterval; label: string }[]>(() => [
  { value: 'zscale', label: bi('ZScale 自动', 'ZScale Auto') },
  { value: 'p995', label: bi('99.5% 分位', '99.5th Percentile') },
  { value: 'p99', label: bi('99% 分位', '99th Percentile') },
  { value: 'minmax', label: bi('全范围 MinMax', 'MinMax Full Range') },
])
const stretchOptions = computed<{ value: ImageStretch; label: string }[]>(() => [
  { value: 'asinh', label: bi('Asinh 双曲正弦', 'Asinh') },
  { value: 'log', label: bi('Log 对数', 'Log') },
  { value: 'linear', label: bi('Linear 线性', 'Linear') },
  { value: 'sqrt', label: bi('Sqrt 平方根', 'Sqrt') },
])
const cmapOptions = computed<{ value: ImageColormap; label: string }[]>(() => [
  { value: 'gray', label: bi('经典灰度', 'Grayscale') },
  { value: 'viridis', label: 'Viridis' },
  { value: 'magma', label: 'Magma' },
  { value: 'inferno', label: 'Inferno' },
])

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
  loadError.value = bi('FITS 图像预览渲染失败。', 'Failed to render FITS image preview.')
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
        <h2>{{ bi('FITS 图像在线查看器', 'Interactive FITS Image Viewer') }}</h2>
        <p class="catalog-section-sub">{{ bi('支持实时调整动态范围、非线形拉伸与伪彩色；以标准天文北向上（North-up）方向渲染。', 'Adjust dynamic interval, non-linear stretch, and colormap in real time; rendered North-up.') }}</p>
      </div>
      <div class="catalog-actions">
        <button v-if="detail.entry.policy.allow_download" type="button" class="button-secondary catalog-mini-btn" :disabled="busy" @click="downloadOriginal">
          {{ bi('下载原始 FITS', 'Download Raw FITS') }}
        </button>
      </div>
    </div>

    <div class="catalog-image-toolbar">
      <label class="catalog-image-control">
        <span>{{ bi('动态区间', 'Interval') }}</span>
        <UiSelect v-model="interval" :options="intervalOptions" variant="compact" :aria-label="bi('动态区间', 'Interval')" />
      </label>
      <label class="catalog-image-control">
        <span>{{ bi('拉伸函数', 'Stretch') }}</span>
        <UiSelect v-model="stretch" :options="stretchOptions" variant="compact" :aria-label="bi('拉伸函数', 'Stretch')" />
      </label>
      <label class="catalog-image-control">
        <span>{{ bi('伪彩色表', 'Colormap') }}</span>
        <UiSelect v-model="cmap" :options="cmapOptions" variant="compact" :aria-label="bi('伪彩色表', 'Colormap')" />
      </label>
      <label class="catalog-check-chip">
        <input v-model="invert" type="checkbox" />
        <span>{{ bi('反色显示', 'Invert') }}</span>
      </label>
      <div class="catalog-zoom-group" :aria-label="bi('图像缩放控制', 'Image zoom controls')">
        <button type="button" class="button-secondary catalog-mini-btn" @click="adjustZoom(-0.25)">−</button>
        <span class="ui-pill ui-pill-mono">{{ Math.round(zoom * 100) }}%</span>
        <button type="button" class="button-secondary catalog-mini-btn" @click="adjustZoom(0.25)">+</button>
        <button type="button" class="button-secondary catalog-mini-btn" @click="resetView">{{ bi('适应画布', 'Fit Canvas') }}</button>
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
        :alt="`${detail.entry.name} ${bi('FITS 预览图像', 'FITS preview image')}`"
        class="catalog-image-canvas"
        draggable="false"
        :style="{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }"
        @load="onImageLoad"
        @error="onImageError"
      />
      <div v-if="loading" class="catalog-image-loading">{{ bi('正在渲染图像…', 'Rendering image…') }}</div>
      <p v-else-if="loadError" class="ui-empty-inline">{{ loadError }}</p>
    </div>

    <div class="ui-pill-list">
      <span v-if="imageMeta.width && imageMeta.height" class="ui-pill ui-pill-mono">
        {{ imageMeta.width }} × {{ imageMeta.height }} px
      </span>
      <span v-if="imageMeta.pixel_scale_arcsec" class="ui-pill ui-pill-mono">
        {{ bi('像元尺度', 'Pixel Scale') }} {{ imageMeta.pixel_scale_arcsec }}″/px
      </span>
      <span v-if="imageMeta.fov_width_deg && imageMeta.fov_height_deg" class="ui-pill ui-pill-neutral">
        {{ bi('视场', 'FOV') }} {{ (Number(imageMeta.fov_width_deg) * 60).toFixed(2) }}′ × {{ (Number(imageMeta.fov_height_deg) * 60).toFixed(2) }}′
      </span>
      <span v-if="imageMeta.filter_name" class="ui-pill ui-pill-accent">{{ bi('滤光片', 'Filter') }} {{ imageMeta.filter_name }}</span>
      <span v-if="imageMeta.exptime !== undefined && imageMeta.exptime !== null" class="ui-pill ui-pill-neutral">
        {{ bi('曝光', 'Exp') }} {{ imageMeta.exptime }} s
      </span>
      <span v-if="imageStats" class="ui-pill ui-pill-neutral">
        {{ bi(`中位像元值 ${imageStats.median} · 范围 [${imageStats.min}, ${imageStats.max}]`, `Median ${imageStats.median} · Range [${imageStats.min}, ${imageStats.max}]`) }}
      </span>
    </div>

    <details v-if="filteredHeaders.length || headerFilter" class="catalog-disclosure">
      <summary>{{ bi(`FITS Header 元数据关键字（${(detail.data.header_cards || []).length} 项）`, `FITS Header Keywords (${(detail.data.header_cards || []).length})`) }}</summary>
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
