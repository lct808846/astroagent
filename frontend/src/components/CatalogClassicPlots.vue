<script setup lang="ts">
import { computed, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogDetail, CatalogPlotRequest, CatalogPlotResult, CatalogQuery } from '../api/catalogs'
import { activeDomain } from '../domains'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

const { bi, intlLocale } = useI18n()

const props = defineProps<{ detail: CatalogDetail; selection?: CatalogQuery | null }>()
const emit = defineEmits<{ error: [unknown] }>()
const isAstro = computed(() => activeDomain.key === 'astronomy')
const kinds = computed(() => {
  const all = [
    { value: 'stats', label: bi('列统计', 'Column Stats') },
    { value: 'sky', label: bi('天区分布', 'Sky Distribution') },
    { value: 'cmd', label: bi('色星等图', 'CMD') },
    { value: 'scatter', label: bi('散点图', 'Scatter') },
    { value: 'hist', label: bi('直方图', 'Histogram') },
    { value: 'density', label: bi('二维密度', '2D Density') },
  ] as const
  return isAstro.value ? all : all.filter(item => ['stats', 'scatter', 'hist', 'density'].includes(item.value))
})
const fields = computed(() => (props.detail.data.columns || [])
  .filter(col => col.kind === 'integer' || col.kind === 'number')
  .map(col => ({ value: col.name, label: `${col.name}${col.unit ? ` (${col.unit})` : ''}` })))
const kind = ref<CatalogPlotRequest['kind']>('stats')
const x = ref(fields.value.find(field => field.value === 'bp_rp')?.value || fields.value[0]?.value || '')
const y = ref(fields.value.find(field => field.value === 'phot_g_mean_mag')?.value || fields.value[1]?.value || '')
const result = ref<CatalogPlotResult | null>(null)
const current = ref<CatalogPlotRequest['kind']>('stats')
const axisLabels = ref(['', ''])
const busy = ref(false)
const figure = ref<SVGSVGElement | null>(null)
const saving = ref(false)

async function run() {
  if (busy.value) return
  busy.value = true
  try {
    const selection: CatalogQuery = {
      descending: false, offset: 0, page_size: 50, ...props.selection,
      row_limit: props.selection?.row_limit ?? props.detail.data.row_count ?? 20000,
    }
    const request: CatalogPlotRequest = { kind: kind.value, selection }
    if (!['stats', 'sky'].includes(kind.value)) {
      request.x = x.value
      if (kind.value !== 'hist') request.y = y.value
    }
    result.value = await catalogsApi.statistics(props.detail.entry.id, props.detail.data.version, request)
    current.value = request.kind
    const frame = props.detail.data.coordinates?.frame.toUpperCase() || ''
    axisLabels.value = request.kind === 'sky'
      ? [`${frame} ${props.detail.data.coordinates?.longitude || ''} (°)`, `${props.detail.data.coordinates?.latitude || ''} (°)`]
      : [fields.value.find(field => field.value === x.value)?.label || x.value,
          request.kind === 'hist' ? bi('样本数', 'Count') : fields.value.find(field => field.value === y.value)?.label || y.value]
  } catch (failure) { emit('error', failure) } finally { busy.value = false }
}

const graph = computed(() => {
  const xs = result.value?.x || [], ys = result.value?.y || []
  if (!xs.length) return null
  const x0 = Math.min(...xs), x1 = Math.max(...xs)
  const y0 = ys.length ? Math.min(...ys) : 0, y1 = ys.length ? Math.max(...ys) : 0
  const scale = (value: number, min: number, max: number) => max === min ? 0.5 : (value - min) / (max - min)
  const points = xs.map((value, i) => [scale(value, x0, x1), scale(ys[i] ?? 0, y0, y1)])
  const counts = new Map<string, { x: number; y: number; count: number }>()
  const bars = Array<number>(24).fill(0)
  if (current.value === 'density' || current.value === 'hist') {
    for (const [a, b] of points) {
      const bx = Math.min(23, Math.floor(a * 24)), by = Math.min(23, Math.floor(b * 24))
      bars[bx]++
      const key = `${bx}:${by}`
      counts.set(key, { x: bx, y: by, count: (counts.get(key)?.count || 0) + 1 })
    }
  }
  return { points, counts: [...counts.values()], bars, maxBin: Math.max(...bars, 1),
    x0, x1, y0, y1, inverted: current.value === 'cmd' }
})
const num = (value: number | null | undefined) =>
  value == null ? '—' : Number(value).toLocaleString(intlLocale.value, { maximumSignificantDigits: 6 })

async function downloadPlot(format: 'png' | 'svg') {
  const original = figure.value
  if (!original || saving.value || !props.detail.entry.policy.allow_download) return
  const filename = `${props.detail.entry.key}-v${props.detail.data.version}-${current.value}.${format}`
  saving.value = true
  try {
    const copy = original.cloneNode(true) as SVGSVGElement
    const { width, height } = original.viewBox.baseVal
    const style = getComputedStyle(original)
    const shape = original.querySelector('circle, rect')
    copy.setAttribute('width', String(width))
    copy.setAttribute('height', String(height))
    copy.style.color = style.color
    copy.style.fontFamily = style.fontFamily
    const background = document.createElementNS(original.namespaceURI, 'rect')
    background.setAttribute('width', '100%')
    background.setAttribute('height', '100%')
    background.setAttribute('fill', style.backgroundColor)
    const embeddedStyle = document.createElementNS(original.namespaceURI, 'style')
    embeddedStyle.textContent = `text { fill: currentColor; font-size: 13px; }
      g circle, g rect { fill: ${shape ? getComputedStyle(shape).fill : style.color}; }`
    copy.prepend(embeddedStyle, background)
    let file = new Blob([new XMLSerializer().serializeToString(copy)], { type: 'image/svg+xml;charset=utf-8' })
    if (format === 'png') {
      const imageUrl = URL.createObjectURL(file)
      try {
        const image = new Image()
        image.src = imageUrl
        await image.decode()
        const canvas = document.createElement('canvas')
        canvas.width = width * 2
        canvas.height = height * 2
        const context = canvas.getContext('2d')
        if (!context) throw new Error(bi('无法生成 PNG，请尝试下载 SVG。', 'Could not render PNG; try downloading SVG.'))
        context.drawImage(image, 0, 0, canvas.width, canvas.height)
        const png = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, 'image/png'))
        if (!png) throw new Error(bi('无法生成 PNG，请尝试下载 SVG。', 'Could not render PNG; try downloading SVG.'))
        file = png
      } finally { URL.revokeObjectURL(imageUrl) }
    }
    const url = URL.createObjectURL(file)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (failure) {
    emit('error', failure instanceof Error && failure.message.includes('PNG')
      ? failure
      : new Error(bi(`图表保存失败，请重试下载 ${format.toUpperCase()}。`, `Failed to save figure; try downloading ${format.toUpperCase()} again.`)))
  } finally { saving.value = false }
}
</script>

<template>
  <div class="catalog-form">
    <form class="catalog-form" @submit.prevent="run">
      <div class="catalog-input-row">
        <label>{{ bi('分析类型', 'Analysis Type') }}<UiSelect v-model="kind" :options="kinds" :aria-label="bi('分析类型', 'Analysis type')" /></label>
        <label v-if="kind !== 'stats' && kind !== 'sky'">{{ bi('X 轴', 'X Axis') }}<UiSelect v-model="x" :options="fields" :aria-label="bi('X 轴字段', 'X axis column')" /></label>
        <label v-if="kind !== 'stats' && kind !== 'sky' && kind !== 'hist'">{{ bi('Y 轴', 'Y Axis') }}<UiSelect v-model="y" :options="fields" :aria-label="bi('Y 轴字段', 'Y axis column')" /></label>
      </div>
      <div class="catalog-actions">
        <button type="submit" class="button-primary" :disabled="busy">
          {{ busy ? bi('正在处理…', 'Processing…') : kind === 'stats' ? bi('计算统计', 'Compute Stats') : bi('开始绘图', 'Plot') }}
        </button>
      </div>
    </form>
    <template v-if="result">
      <p>{{ bi(`${num(result.samples)} 条记录参与分析 · 筛选命中 ${num(result.total_rows)} 条`, `${num(result.samples)} samples analyzed · ${num(result.total_rows)} rows matched`) }}</p>
      <div v-if="current === 'stats'" class="catalog-result-scroll">
        <table class="catalog-plot-stat-table">
          <thead><tr><th>{{ bi('字段', 'Column') }}</th><th>{{ bi('有效', 'Valid') }}</th><th>{{ bi('缺失', 'Missing') }}</th><th>{{ bi('均值', 'Mean') }}</th><th>{{ bi('标准差', 'Std') }}</th><th>{{ bi('最小值', 'Min') }}</th><th>25%</th><th>{{ bi('中位数', 'Median') }}</th><th>75%</th><th>{{ bi('最大值', 'Max') }}</th></tr></thead>
          <tbody>
            <tr v-for="(stats, field) in result.stats" :key="field">
              <th>{{ field }}</th>
              <td v-for="stat in ['count', 'missing', 'mean', 'std', 'min', 'q1', 'median', 'q3', 'max']" :key="stat">{{ num(stats[stat]) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <svg v-else-if="graph" ref="figure" class="catalog-data-plot" viewBox="0 0 660 380" role="img" :aria-label="`${axisLabels[0]} × ${axisLabels[1]}`">
        <path d="M64 24V319H625" fill="none" stroke="currentColor" />
        <text x="55" y="328" text-anchor="end">{{ num(current === 'hist' ? 0 : graph.inverted ? graph.y1 : graph.y0) }}</text>
        <text x="55" y="30" text-anchor="end">{{ num(current === 'hist' ? graph.maxBin : graph.inverted ? graph.y0 : graph.y1) }}</text>
        <text x="64" y="340">{{ num(graph.x0) }}</text>
        <text x="625" y="340" text-anchor="end">{{ num(graph.x1) }}</text>
        <text x="350" y="366" text-anchor="middle">{{ axisLabels[0] }}</text>
        <text x="15" y="177" text-anchor="middle" transform="rotate(-90 15 177)">{{ axisLabels[1] }}</text>
        <g v-if="current === 'hist'">
          <rect
v-for="(count, index) in graph.bars" :key="index" :x="64 + index * 23.3" :y="319 - 294 * count / graph.maxBin"
            width="22" :height="294 * count / graph.maxBin"><title>{{ bi(`${count} 个样本`, `${count} samples`) }}</title></rect>
        </g>
        <g v-else-if="current === 'density'">
          <rect
v-for="tile in graph.counts" :key="`${tile.x}:${tile.y}`" :x="64 + tile.x * 23.3" :y="319 - (tile.y + 1) * 12.25"
            width="23.3" height="12.25" :opacity="Math.min(1, .25 + Math.sqrt(tile.count / graph.maxBin))"><title>{{ bi(`${tile.count} 个样本`, `${tile.count} samples`) }}</title></rect>
        </g>
        <g v-else>
          <circle
v-for="([px, py], index) in graph.points" :key="index" :cx="64 + px * 560"
            :cy="graph.inverted ? 25 + py * 294 : 319 - py * 294" r="2" opacity=".54">
            <title>{{ num(result.x?.[index]) }}, {{ num(result.y?.[index]) }}</title>
          </circle>
        </g>
      </svg>
      <p v-else class="ui-empty-inline">{{ bi('没有可绘制的有效数值。', 'No plottable numeric values.') }}</p>
      <div v-if="graph && detail.entry.policy.allow_download" class="catalog-actions">
        <button type="button" class="button-secondary" :disabled="saving" @click="downloadPlot('png')">{{ bi('下载 PNG', 'Download PNG') }}</button>
        <button type="button" class="button-secondary" :disabled="saving" @click="downloadPlot('svg')">{{ bi('下载 SVG', 'Download SVG') }}</button>
      </div>
    </template>
  </div>
</template>
