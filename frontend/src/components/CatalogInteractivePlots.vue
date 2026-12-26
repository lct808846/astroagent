<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogColumn, CatalogDetail, CatalogPlotData, CatalogQuery, CatalogWorkbenchCard } from '../api/catalogs'
import { activeDomain } from '../domains'
import UiSelect from './UiSelect.vue'

const props = defineProps<{ detail: CatalogDetail; selection?: CatalogQuery | null; initialPlot?: CatalogWorkbenchCard['statistics'] }>()
const emit = defineEmits<{ error: [unknown] }>()
const isAstronomy = computed(() => activeDomain.key === 'astronomy')

const KINDS = [
  { value: 'sky', label: '天区分布' },
  { value: 'space', label: '三维空间分布' },
  { value: 'cmd', label: '色星等图 / HR 图' },
  { value: 'kinematics', label: '运动学' },
  { value: 'variable', label: '变星（周期-振幅）' },
  { value: 'scatter', label: '散点图' },
  { value: 'hist', label: '直方图' },
  { value: 'density', label: '二维密度 / 密度曲面' },
  { value: 'stats', label: '列统计' },
]
const plotKinds = computed(() => isAstronomy.value
  ? KINDS : KINDS.filter(option => ['scatter', 'hist', 'density', 'stats'].includes(option.value)))
const HINT: Record<string, string> = {
  sky: '三维为可旋转天球；二维可选 Aitoff / Mollweide / Hammer 投影，或改为密度图。',
  space: '由视差计算距离，画银河系直角坐标 X / Y / Z（等比例）。',
  cmd: '颜色 × 星等，星等轴自动倒置；三维时可加第三个量。',
  kinematics: '自行，或换算为切向速度；三维时加视向速度。',
  variable: 'log 周期 × 振幅 × 星等，可按变星分类筛选。',
  scatter: '任意列；颜色和点大小可对应其他列，自动匹配误差列画误差棒。',
  hist: '一维分布，可累积、归一化。',
  density: '二维为热图，三维为密度曲面（高度为计数）。',
  stats: '分位数、缺失率、相关系数，可按分类分组。',
}
const SHOW: Record<string, string[]> = {
  sky: ['frame', 'projection', 'skyDensity', 'absB', 'color', 'category', 'keep'],
  space: ['origin', 'plx', 'absB', 'color', 'category', 'clip', 'keep'],
  cmd: ['x', 'y', 'z', 'colorMinus', 'extinction', 'absolute', 'plx', 'absB', 'color', 'category', 'relErr', 'clip', 'keep'],
  kinematics: ['absolute', 'requireRv', 'plx', 'absB', 'color', 'category', 'clip', 'keep'],
  variable: ['x', 'y', 'z', 'absolute', 'plx', 'absB', 'color', 'category', 'relErr', 'clip', 'keep'],
  scatter: ['x', 'y', 'z', 'color', 'size', 'log', 'absB', 'category', 'relErr', 'clip', 'keep'],
  hist: ['x', 'log', 'bins', 'cumul', 'category', 'relErr', 'clip'],
  density: ['x', 'y', 'log', 'bins', 'norm', 'category', 'relErr', 'clip'],
  stats: ['x', 'y', 'z', 'color', 'category'],
}
const DIMS = new Set(['sky', 'space', 'cmd', 'kinematics', 'variable', 'scatter', 'density'])
const AXN: Record<string, string[]> = {
  cmd: ['颜色（X）', '星等（Y）', '第三个量（Z）'],
  variable: ['周期（X，自动取对数）', '振幅（Y）', '星等（Z）'],
  scatter: ['X 轴', 'Y 轴', 'Z 轴'],
  hist: ['统计字段', '', ''],
  density: ['X 轴', 'Y 轴', ''],
  stats: ['字段 1', '字段 2', '字段 3'],
}
const FRAMES = [{ value: 'galactic', label: '银道坐标' }, { value: 'icrs', label: '赤道 ICRS' }, { value: 'ecliptic', label: '黄道坐标' }]
const PROJ = [{ value: 'aitoff', label: 'Aitoff' }, { value: 'mollweide', label: 'Mollweide' }, { value: 'hammer', label: 'Hammer' }, { value: 'cartesian', label: '直角（经纬度）' }]
const ORIGINS = [{ value: 'sun', label: '日心' }, { value: 'galaxy', label: '银心' }]
const MAX_POINT_OPTIONS = [
  { value: 5000, label: '5,000 点' },
  { value: 20000, label: '20,000 点' },
  { value: 50000, label: '50,000 点' },
] as const
const STAT_KEYS = ['count', 'missing_rate', 'mean', 'std', 'min', 'p05', 'p25', 'median', 'p75', 'p95', 'max']
const VIR = [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]]
const CAT = ['#2f7d6d', '#d1495b', '#edae49', '#00798c', '#7b5ea7', '#8d6a3f', '#3d5a80', '#e07a5f', '#6a994e', '#bc4749']
const PT = '#2f7d6d'
const AX = '#8a9a9a'
const TX = '#33403f'

const f = reactive({
  kind: (props.initialPlot?.kind || (isAstronomy.value ? 'sky' : 'scatter')) as string, dim: props.initialPlot ? '2d' : '3d', x: '', y: '', z: '', color: '', size: '', colorMinus: '', extinction: '', category: '',
  frame: 'galactic', projection: 'aitoff', skyDensity: false, origin: 'sun', absolute: false, requireRv: false,
  plxZp: '-0.017', plxSnrMin: '', maxDist: '', absBMin: '', relErr: '', clip: '', keepMissing: false,
  logX: false, logY: false, logZ: false, bins: 40, cumulative: false, normalize: false, maxPoints: 50000,
})
const picked = ref<string[]>([])
const res = ref<CatalogPlotData | null>(null)
const busy = ref(false)
const constraintText = ref('')
const selMask = ref<Uint8Array | null>(null)
const view = reactive({ yaw: -0.7, pitch: 0.4, zoom: 1 })
const canvas = ref<HTMLCanvasElement | null>(null)
const wrap = ref<HTMLDivElement | null>(null)
let lastReq: Record<string, unknown> = {}
let SX = new Float32Array(0)
let SY = new Float32Array(0)
type Drag = { mode: 'box' | 'rotate'; x0: number; y0: number; x1: number; y1: number; yaw: number; pitch: number }
type ColorBar = [min: number, max: number, label: string]
type Axis = [label: string | undefined, min: number, max: number]
let drag: Drag | null = null
let frameReq = 0
let ro: ResizeObserver | null = null

const cols = computed(() => (props.detail.data.columns ?? []).filter(column => column.name))
function isNum(c: CatalogColumn) { return ['number', 'integer', 'float', 'int'].includes(String(c?.kind ?? '').toLowerCase()) }
function opt(c: CatalogColumn) { return { value: c.name, label: c.unit ? `${c.name} (${c.unit})` : c.name } }
const axisOpts = computed(() => [{ value: '', label: ['cmd', 'variable'].includes(f.kind) ? '（自动识别）' : '（不选）' }, ...cols.value.filter(isNum).map(opt)])
const numOpts = computed(() => [{ value: '', label: '（不选）' }, ...cols.value.filter(isNum).map(opt)])
const txtOpts = computed(() => [{ value: '', label: f.kind === 'variable' ? '（自动识别）' : '（不选）' }, ...cols.value.filter(c => !isNum(c)).map(opt)])
const has = (k: string) => (SHOW[f.kind] ?? []).includes(k)
const dimOk = computed(() => DIMS.has(f.kind))
const use3d = computed(() => dimOk.value && f.dim === '3d')
const absLabel = computed(() => (f.kind === 'kinematics' ? '换算为切向速度 km/s（需要视差）' : '使用绝对星等（由视差计算）'))
const is3d = computed(() => !!res.value && res.value.dim === '3d' && !!res.value.z && !res.value.grid && !res.value.hist)
const selCount = computed(() => { const m = selMask.value; let n = 0; if (m) for (let i = 0; i < m.length; i++) n += m[i]; return n })
const catVals = computed(() => res.value?.categories?.values ?? [])
const catColor = computed(() => { const m: Record<string, string> = {}; catVals.value.forEach((v, k) => { m[v[0]] = CAT[k % CAT.length] }); return m })

function n(v: unknown) { const t = String(v ?? '').trim(); if (!t) return null; const x = Number(t); return Number.isFinite(x) ? x : null }
function payload() {
  const dim = DIMS.has(f.kind) ? f.dim : '2d'
  const p: Record<string, unknown> = { kind: f.kind, dim, selection: { ...(props.selection ?? {}) }, max_points: f.maxPoints }
  const put = (k: string, v: unknown) => { if (v !== null && v !== undefined && v !== '') p[k] = v }
  if (has('x')) put('x', f.x)
  if (has('y')) put('y', f.y)
  if (has('z') && (dim === '3d' || f.kind === 'stats')) put('z', f.z)
  if (has('color')) put('color', f.color)
  if (has('size')) put('size', f.size)
  if (has('colorMinus')) put('color_minus', f.colorMinus)
  if (has('extinction')) put('extinction', f.extinction)
  if (has('category')) { put('category', f.category); if (picked.value.length) p.categories = [...picked.value] }
  if (has('frame')) put('frame', f.frame)
  if (has('projection')) put('projection', f.projection)
  if (has('skyDensity') && dim === '2d') p.sky_density = f.skyDensity
  if (has('origin')) put('origin', f.origin)
  if (has('absolute')) p.absolute = f.absolute
  if (has('requireRv')) p.require_rv = f.requireRv
  if (has('plx')) { put('plx_zero_point', n(f.plxZp)); put('plx_snr_min', n(f.plxSnrMin)); put('max_dist_pc', n(f.maxDist)) }
  if (has('absB')) put('abs_b_min', n(f.absBMin))
  if (has('relErr')) { const r = n(f.relErr); if (r !== null) p.rel_err_max = r / 100 }
  if (has('clip')) put('sigma_clip', n(f.clip))
  if (has('keep')) p.keep_missing_color = f.keepMissing
  if (has('log')) { p.log_x = f.logX; p.log_y = f.logY; p.log_z = f.logZ && dim === '3d' }
  if (has('bins')) p.bins = Math.min(200, Math.max(5, Math.round(Number(f.bins) || 40)))
  if (has('cumul')) { p.cumulative = f.cumulative; p.normalize = f.normalize }
  if (has('norm')) p.normalize = f.normalize
  return p
}
async function run() {
  if (busy.value) return
  busy.value = true; selMask.value = null; constraintText.value = ''
  try {
    lastReq = payload()
    res.value = await catalogsApi.plotData(props.detail.entry.id, props.detail.data.version, lastReq)
    await nextTick(); requestRender()
  } catch (failure) {
    emit('error', failure)
  } finally {
    busy.value = false
  }
}

// ---------- 绘图工具 ----------
function clamp(v: number, a: number, b: number) { return Math.min(b, Math.max(a, v)) }
function cmap(t: number) {
  const u = clamp(Number.isFinite(t) ? t : 0, 0, 1) * 4, i = Math.min(3, Math.floor(u)), w = u - i, a = VIR[i], b = VIR[i + 1]
  return `rgb(${Math.round(a[0] + (b[0] - a[0]) * w)},${Math.round(a[1] + (b[1] - a[1]) * w)},${Math.round(a[2] + (b[2] - a[2]) * w)})`
}
function range(a: (number | null)[] | null, pad = true): number[] {
  let lo = Infinity, hi = -Infinity
  for (const v of a ?? []) if (v !== null && v !== undefined && Number.isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v }
  if (!Number.isFinite(lo)) { lo = 0; hi = 1 }
  if (lo === hi) { lo -= 0.5; hi += 0.5 }
  const p = pad ? (hi - lo) * 0.03 : 0
  return [lo - p, hi + p]
}
function ticks(lo: number, hi: number, k = 5) {
  const step0 = (hi - lo) / k, mag = Math.pow(10, Math.floor(Math.log10(step0))), e = step0 / mag
  const step = (e >= 7.5 ? 10 : e >= 3.5 ? 5 : e >= 1.5 ? 2 : 1) * mag, out: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9 && out.length < 20; v += step) out.push(Number(v.toFixed(10)))
  return out
}
function fmt(v: unknown) {
  const x = Number(v); if (!Number.isFinite(x)) return ''
  return Math.abs(x) >= 1e5 || (Math.abs(x) < 1e-3 && x !== 0) ? x.toExponential(1) : String(Number(x.toPrecision(4)))
}
function seg(g: CanvasRenderingContext2D, a: number[], b: number[]) { g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke() }
function styler(r: CatalogPlotData) {
  const cnt = r.x?.length ?? 0
  let col: (i: number) => string = () => PT
  let bar: ColorBar | null = null
  const colors = r.c, categories = r.cat, sizes = r.s
  if (colors) {
    const [lo, hi] = range(colors, false)
    col = i => { const value = colors[i]; return value == null ? '#b9bdbd' : cmap((value - lo) / (hi - lo)) }
    bar = [lo, hi, r.labels.c ?? '']
  } else if (categories) {
    const palette = catColor.value
    col = i => palette[categories[i]] ?? '#999'
  }
  let size: (i: number) => number = () => (cnt > 20000 ? 1.5 : cnt > 3000 ? 2 : 3)
  if (sizes) {
    const [lo, hi] = range(sizes, false)
    size = i => { const value = sizes[i]; return value == null ? 1.5 : 1.5 + 4.5 * (value - lo) / (hi - lo) }
  }
  return { col, size, bar }
}
function frame2d(W: number, H: number, rx: number[], ry: number[], invX: boolean, invY: boolean, bar: boolean, outline: boolean) {
  const M = { l: 62, r: bar ? 82 : 18, t: 14, b: 44 }
  const pw = W - M.l - M.r, ph = H - M.t - M.b
  if (outline) {
    const s = Math.min(pw / 5.8, ph / 2.9), ox = M.l + pw / 2, oy = M.t + ph / 2
    return { M, pw, ph, rx, ry, X: (v: number) => ox + v * s, Y: (v: number) => oy - v * s }
  }
  return {
    M, pw, ph, rx, ry,
    X: (v: number) => M.l + (invX ? rx[1] - v : v - rx[0]) / (rx[1] - rx[0]) * pw,
    Y: (v: number) => M.t + (invY ? v - ry[0] : ry[1] - v) / (ry[1] - ry[0]) * ph,
  }
}
function axes2d(g: CanvasRenderingContext2D, fr: ReturnType<typeof frame2d>, lx: string, ly: string, outline: number[][] | null) {
  g.strokeStyle = AX; g.fillStyle = TX; g.lineWidth = 1
  if (outline) {
    g.beginPath(); outline.forEach((q, k) => { const x = fr.X(q[0]), y = fr.Y(q[1]); if (k) g.lineTo(x, y); else g.moveTo(x, y) }); g.closePath(); g.stroke()
    g.strokeStyle = 'rgba(120,135,135,0.35)'
    seg(g, [fr.X(-2.83), fr.Y(0)], [fr.X(2.83), fr.Y(0)]); seg(g, [fr.X(0), fr.Y(-1.42)], [fr.X(0), fr.Y(1.42)])
    g.textAlign = 'center'; g.textBaseline = 'top'
    g.fillText('0°', fr.X(0), fr.Y(0) + 4); g.fillText('+180°', fr.X(-2.6), fr.Y(0) + 4); g.fillText('−180°', fr.X(2.6), fr.Y(0) + 4)
    g.fillText(lx + ' / ' + ly, fr.M.l + fr.pw / 2, fr.M.t + fr.ph + 24)
    return
  }
  const { M, pw, ph } = fr
  g.strokeRect(M.l, M.t, pw, ph)
  g.textAlign = 'center'; g.textBaseline = 'top'
  for (const v of ticks(Math.min(fr.rx[0], fr.rx[1]), Math.max(fr.rx[0], fr.rx[1]))) { const x = fr.X(v); seg(g, [x, M.t + ph], [x, M.t + ph + 4]); g.fillText(fmt(v), x, M.t + ph + 6) }
  g.fillText(lx, M.l + pw / 2, M.t + ph + 24)
  g.textAlign = 'right'; g.textBaseline = 'middle'
  for (const v of ticks(Math.min(fr.ry[0], fr.ry[1]), Math.max(fr.ry[0], fr.ry[1]))) { const y = fr.Y(v); seg(g, [M.l - 4, y], [M.l, y]); g.fillText(fmt(v), M.l - 6, y) }
  g.save(); g.translate(14, M.t + ph / 2); g.rotate(-Math.PI / 2); g.textAlign = 'center'; g.fillText(ly, 0, 0); g.restore()
}
function colorBar(g: CanvasRenderingContext2D, W: number, H: number, bar: ColorBar) {
  const x = W - 62, top = 22, h = H - 90
  for (let i = 0; i < h; i++) { g.fillStyle = cmap(1 - i / h); g.fillRect(x, top + i, 12, 1) }
  g.fillStyle = TX; g.textAlign = 'left'; g.textBaseline = 'middle'
  g.fillText(fmt(bar[1]), x + 16, top); g.fillText(fmt(bar[0]), x + 16, top + h)
  g.textAlign = 'center'; g.textBaseline = 'top'; g.fillText(String(bar[2] ?? '').slice(0, 12), x + 6, top + h + 10)
}
function highlight(g: CanvasRenderingContext2D) {
  const m = selMask.value
  if (!m || m.length !== SX.length) return
  g.strokeStyle = '#d1495b'; g.lineWidth = 1.2
  for (let i = 0; i < m.length; i++) if (m[i]) g.strokeRect(SX[i] - 2.5, SY[i] - 2.5, 5, 5)
  g.lineWidth = 1
}
function projector(W: number, H: number, bar: boolean) {
  const cw = Math.cos(view.yaw), sw = Math.sin(view.yaw), cp = Math.cos(view.pitch), sp = Math.sin(view.pitch)
  const w = W - (bar ? 82 : 0), sc = Math.min(w, H) * 0.3 * view.zoom, cx = w / 2, cy = H / 2
  return (x: number, y: number, z: number) => {
    const x1 = x * cw - y * sw, y1 = x * sw + y * cw
    return [cx + x1 * sc, cy - (z * cp - y1 * sp) * sc, y1 * cp + z * sp]
  }
}
function axis3(g: CanvasRenderingContext2D, a: number[], b: number[], spec: Axis) {
  seg(g, a, b)
  g.fillStyle = TX; g.textAlign = 'center'; g.textBaseline = 'middle'
  g.fillText(fmt(spec[1]), a[0], a[1] + 12); g.fillText(fmt(spec[2]), b[0], b[1] + 12)
  g.font = 'bold 12px sans-serif'; g.fillText(String(spec[0] ?? ''), (a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - 14); g.font = '12px sans-serif'
}
function cube(g: CanvasRenderingContext2D, P: ReturnType<typeof projector>, ax: Axis, ay: Axis, az: Axis) {
  g.strokeStyle = 'rgba(120,135,135,0.3)'; g.lineWidth = 1
  for (const a of [-1, 1]) for (const b of [-1, 1]) { seg(g, P(-1, a, b), P(1, a, b)); seg(g, P(a, -1, b), P(a, 1, b)); seg(g, P(a, b, -1), P(a, b, 1)) }
  g.strokeStyle = AX; g.lineWidth = 1.5
  axis3(g, P(-1, -1, -1), P(1, -1, -1), ax)
  axis3(g, P(1, -1, -1), P(1, 1, -1), ay)
  axis3(g, P(-1, -1, -1), P(-1, -1, 1), az)
  g.lineWidth = 1
}
function graticule(g: CanvasRenderingContext2D, P: ReturnType<typeof projector>, label: string) {
  const sph = (l: number, b: number) => { const L = l * Math.PI / 180, B = b * Math.PI / 180; return [Math.cos(B) * Math.cos(L), Math.cos(B) * Math.sin(L), Math.sin(B)] }
  const ring = (pts: number[][], strong: boolean) => {
    g.strokeStyle = strong ? 'rgba(80,100,100,0.6)' : 'rgba(90,110,110,0.22)'
    g.beginPath(); pts.forEach((q, k) => { const p = P(q[0], q[1], q[2]); if (k) g.lineTo(p[0], p[1]); else g.moveTo(p[0], p[1]) }); g.stroke()
  }
  for (const b of [-60, -30, 0, 30, 60]) ring(Array.from({ length: 61 }, (_, k) => sph(k * 6, b)), b === 0)
  for (let l = 0; l < 360; l += 30) ring(Array.from({ length: 31 }, (_, k) => sph(l, -90 + k * 6)), l === 0)
  g.fillStyle = TX; g.textAlign = 'center'; g.textBaseline = 'middle'
  for (const l of [0, 90, 180, 270]) { const q = sph(l, 0); const p = P(q[0] * 1.12, q[1] * 1.12, q[2] * 1.12); g.fillText(l + '°', p[0], p[1]) }
  const np = P(0, 0, 1.12), sp = P(0, 0, -1.12)
  g.fillText('+90°', np[0], np[1]); g.fillText('−90°', sp[0], sp[1])
  g.textAlign = 'left'; g.fillText(label, 10, 14)
}

// ---------- 各类图 ----------
function drawPoints2d(g: CanvasRenderingContext2D, W: number, H: number, r: CatalogPlotData) {
  if (!r.x || !r.y) return
  const st = styler(r)
  const fr = frame2d(W, H, range(r.x), range(r.y), !!r.invert_x, !!r.invert_y, !!st.bar, !!r.outline)
  axes2d(g, fr, r.labels?.x ?? '', r.labels?.y ?? '', r.outline)
  const cnt = r.x.length
  SX = new Float32Array(cnt); SY = new Float32Array(cnt)
  for (let i = 0; i < cnt; i++) { SX[i] = fr.X(r.x[i]); SY[i] = fr.Y(r.y[i]) }
  if ((r.ex || r.ey) && cnt <= 5000) {
    g.strokeStyle = 'rgba(80,90,90,0.35)'
    for (let i = 0; i < cnt; i++) {
      const ex = r.ex?.[i], ey = r.ey?.[i]
      if (ex) seg(g, [fr.X(r.x[i] - ex), SY[i]], [fr.X(r.x[i] + ex), SY[i]])
      if (ey) seg(g, [SX[i], fr.Y(r.y[i] - ey)], [SX[i], fr.Y(r.y[i] + ey)])
    }
  }
  for (let i = 0; i < cnt; i++) { const s = st.size(i); g.fillStyle = st.col(i); g.fillRect(SX[i] - s / 2, SY[i] - s / 2, s, s) }
  highlight(g)
  if (st.bar) colorBar(g, W, H, st.bar)
}
function drawPoints3d(g: CanvasRenderingContext2D, W: number, H: number, r: CatalogPlotData) {
  if (!r.x || !r.y || !r.z) return
  const st = styler(r)
  const sky = r.kind === 'sky', cmd = r.kind === 'cmd'
  let rx = range(r.x), ry = range(r.y), rz = range(r.z)
  if (sky) { rx = [-1.05, 1.05]; ry = [-1.05, 1.05]; rz = [-1.05, 1.05] }
  if (r.kind === 'space') {
    const half = Math.max(rx[1] - rx[0], ry[1] - ry[0], rz[1] - rz[0]) / 2
    const cx = (rx[0] + rx[1]) / 2, cy = (ry[0] + ry[1]) / 2, cz = (rz[0] + rz[1]) / 2
    rx = [cx - half, cx + half]; ry = [cy - half, cy + half]; rz = [cz - half, cz + half]
  }
  const N = (v: number, a: number[], inv = false) => { const t = ((v - a[0]) / (a[1] - a[0])) * 2 - 1; return inv ? -t : t }
  const P = projector(W, H, !!st.bar)
  if (sky) graticule(g, P, r.labels?.frame ?? '')
  else if (cmd) cube(g, P, [r.labels?.x, rx[0], rx[1]], [r.labels?.z, rz[0], rz[1]], [r.labels?.y, ry[1], ry[0]])
  else cube(g, P, [r.labels?.x, rx[0], rx[1]], [r.labels?.y, r.invert_y ? ry[1] : ry[0], r.invert_y ? ry[0] : ry[1]], [r.labels?.z, rz[0], rz[1]])
  const cnt = r.x.length
  SX = new Float32Array(cnt); SY = new Float32Array(cnt)
  const D = new Float32Array(cnt)
  for (let i = 0; i < cnt; i++) {
    const p = cmd ? P(N(r.x[i], rx), N(r.z[i], rz), N(r.y[i], ry, true)) : P(N(r.x[i], rx), N(r.y[i], ry, !!r.invert_y), N(r.z[i], rz))
    SX[i] = p[0]; SY[i] = p[1]; D[i] = p[2]
  }
  const order = Array.from({ length: cnt }, (_, i) => i)
  if (cnt <= 30000) order.sort((a, b) => D[a] - D[b])
  for (const i of order) { const s = st.size(i); g.fillStyle = st.col(i); g.fillRect(SX[i] - s / 2, SY[i] - s / 2, s, s) }
  highlight(g)
  if (st.bar) colorBar(g, W, H, st.bar)
}
function gridMax(C: number[][]) { let m = 0; for (const row of C) for (const v of row) if (v > m) m = v; return m }
function drawHeat(g: CanvasRenderingContext2D, W: number, H: number, r: CatalogPlotData) {
  const G = r.grid
  if (!G) return
  const xe = G.x_edges, ye = G.y_edges, C = G.counts, mx = gridMax(C)
  const fr = frame2d(W, H, [xe[0], xe[xe.length - 1]], [ye[0], ye[ye.length - 1]], !!r.invert_x, !!r.invert_y, true, !!r.outline)
  for (let i = 0; i < C.length; i++) for (let j = 0; j < C[i].length; j++) {
    const v = C[i][j]; if (!v || !mx) continue
    const x0 = fr.X(xe[i]), x1 = fr.X(xe[i + 1]), y0 = fr.Y(ye[j]), y1 = fr.Y(ye[j + 1])
    g.fillStyle = cmap(Math.log1p(v / mx * 100) / Math.log1p(100))
    g.fillRect(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0) + 0.5, Math.abs(y1 - y0) + 0.5)
  }
  axes2d(g, fr, r.labels?.x ?? '', r.labels?.y ?? '', r.outline)
  colorBar(g, W, H, [0, mx, lastReq.normalize ? '比例(对数色阶)' : '计数(对数色阶)'])
  SX = new Float32Array(0); SY = new Float32Array(0)
}
function drawSurface(g: CanvasRenderingContext2D, W: number, H: number, r: CatalogPlotData) {
  const G = r.grid
  if (!G) return
  const xe = G.x_edges, ye = G.y_edges, C = G.counts, nx = C.length, ny = C[0]?.length ?? 0, mx = gridMax(C)
  const P = projector(W, H, true)
  cube(g, P, [r.labels?.x, xe[0], xe[nx]], [r.labels?.y, ye[0], ye[ny]], [lastReq.normalize ? '比例' : '计数', 0, mx])
  if (nx < 2 || ny < 2 || !mx) { SX = new Float32Array(0); SY = new Float32Array(0); return }
  const t = (v: number) => Math.log1p((v || 0) / mx * 100) / Math.log1p(100)
  const cx = (i: number) => -1 + (2 * i + 1) / nx, cy = (j: number) => -1 + (2 * j + 1) / ny
  const quads: { pts: number[][]; d: number; c: number }[] = []
  for (let i = 0; i < nx - 1; i++) for (let j = 0; j < ny - 1; j++) {
    const h = [t(C[i][j]), t(C[i + 1][j]), t(C[i + 1][j + 1]), t(C[i][j + 1])]
    const pts = [P(cx(i), cy(j), h[0] * 2 - 1), P(cx(i + 1), cy(j), h[1] * 2 - 1), P(cx(i + 1), cy(j + 1), h[2] * 2 - 1), P(cx(i), cy(j + 1), h[3] * 2 - 1)]
    quads.push({ pts, d: (pts[0][2] + pts[1][2] + pts[2][2] + pts[3][2]) / 4, c: (h[0] + h[1] + h[2] + h[3]) / 4 })
  }
  quads.sort((a, b) => a.d - b.d)
  g.strokeStyle = 'rgba(255,255,255,0.18)'
  for (const q of quads) {
    g.fillStyle = cmap(q.c); g.beginPath(); g.moveTo(q.pts[0][0], q.pts[0][1])
    for (let k = 1; k < 4; k++) g.lineTo(q.pts[k][0], q.pts[k][1])
    g.closePath(); g.fill(); g.stroke()
  }
  colorBar(g, W, H, [0, mx, '计数(对数色阶)'])
  SX = new Float32Array(0); SY = new Float32Array(0)
}
function drawHist(g: CanvasRenderingContext2D, W: number, H: number, r: CatalogPlotData) {
  if (!r.hist) return
  const e = r.hist.edges, c = r.hist.counts
  let mx = 1e-12; for (const v of c) if (v !== null && v > mx) mx = v
  const fr = frame2d(W, H, [e[0], e[e.length - 1]], [0, mx * 1.05], false, false, false, false)
  g.fillStyle = 'rgba(47,125,109,0.75)'
  for (let i = 0; i < c.length; i++) {
    const x0 = fr.X(e[i]), x1 = fr.X(e[i + 1]), y = fr.Y(c[i] ?? 0)
    g.fillRect(x0, y, Math.max(1, x1 - x0 - 1), fr.M.t + fr.ph - y)
  }
  axes2d(g, fr, r.labels?.x ?? '', (lastReq.cumulative ? '累积' : '') + (lastReq.normalize ? '比例' : '计数'), null)
  SX = new Float32Array(0); SY = new Float32Array(0)
}
function render() {
  frameReq = 0
  const cv = canvas.value, r = res.value
  if (!cv || !r || r.stats) return
  const H = 520, dpr = window.devicePixelRatio || 1
  cv.style.height = H + 'px'
  const W = Math.max(320, wrap.value?.clientWidth ?? 640)
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); cv.style.width = W + 'px'
  const g = cv.getContext('2d'); if (!g) return
  g.setTransform(dpr, 0, 0, dpr, 0, 0)
  g.fillStyle = '#fff'; g.fillRect(0, 0, W, H); g.font = '12px sans-serif'; g.lineWidth = 1
  if (r.hist) drawHist(g, W, H, r)
  else if (r.grid) { if (r.dim === '3d' && r.kind !== 'sky') drawSurface(g, W, H, r); else drawHeat(g, W, H, r) }
  else if (r.x && r.x.length) { if (is3d.value) drawPoints3d(g, W, H, r); else drawPoints2d(g, W, H, r) }
  else { g.fillStyle = TX; g.textAlign = 'center'; g.fillText('没有可绘制的点，请放宽条件。', W / 2, H / 2); SX = new Float32Array(0); SY = new Float32Array(0) }
  if (drag?.mode === 'box') {
    g.setLineDash([4, 3]); g.strokeStyle = '#d1495b'
    g.strokeRect(Math.min(drag.x0, drag.x1), Math.min(drag.y0, drag.y1), Math.abs(drag.x1 - drag.x0), Math.abs(drag.y1 - drag.y0))
    g.setLineDash([])
  }
}
function requestRender() { if (!frameReq) frameReq = requestAnimationFrame(render) }

// ---------- 交互 ----------
function pt(e: MouseEvent) { const b = canvas.value!.getBoundingClientRect(); return { x: e.clientX - b.left, y: e.clientY - b.top } }
function onDown(e: MouseEvent) {
  if (!res.value || e.button !== 0) return
  const p = pt(e)
  drag = { mode: is3d.value || (res.value.grid && res.value.dim === '3d') ? (e.shiftKey ? 'box' : 'rotate') : 'box', x0: p.x, y0: p.y, x1: p.x, y1: p.y, yaw: view.yaw, pitch: view.pitch }
}
function onMove(e: MouseEvent) {
  if (!drag || !canvas.value) return
  const p = pt(e); drag.x1 = p.x; drag.y1 = p.y
  if (drag.mode === 'rotate') { view.yaw = drag.yaw + (p.x - drag.x0) * 0.01; view.pitch = clamp(drag.pitch + (p.y - drag.y0) * 0.01, -1.5, 1.5) }
  requestRender()
}
function onUp() {
  if (!drag) return
  const d = drag; drag = null
  if (d.mode === 'box' && SX.length && Math.abs(d.x1 - d.x0) + Math.abs(d.y1 - d.y0) > 6) {
    const x0 = Math.min(d.x0, d.x1), x1 = Math.max(d.x0, d.x1), y0 = Math.min(d.y0, d.y1), y1 = Math.max(d.y0, d.y1)
    const m = new Uint8Array(SX.length)
    for (let i = 0; i < SX.length; i++) if (SX[i] >= x0 && SX[i] <= x1 && SY[i] >= y0 && SY[i] <= y1) m[i] = 1
    selMask.value = m; constraintText.value = ''
  }
  requestRender()
}
function onWheel(e: WheelEvent) {
  if (!res.value || !(is3d.value || (res.value.grid && res.value.dim === '3d'))) return
  e.preventDefault()
  view.zoom = clamp(view.zoom * Math.exp(-e.deltaY * 0.001), 0.3, 6); requestRender()
}
function clearSel() { selMask.value = null; constraintText.value = ''; requestRender() }
function resetView() { view.yaw = -0.7; view.pitch = 0.4; view.zoom = 1; requestRender() }

// ---------- 框选结果与导出 ----------
function rawAxes() {
  const r = res.value, q = lastReq, o: Partial<Record<'x' | 'y' | 'z', { col: string | null; pow10?: boolean }>> = {}
  if (!r) return o
  if (r.kind === 'scatter') { if (!q.log_x) o.x = { col: r.axes.x }; if (!q.log_y) o.y = { col: r.axes.y }; if (r.z && !q.log_z) o.z = { col: r.axes.z } }
  if (r.kind === 'cmd') { if (!q.color_minus) o.x = { col: r.axes.x }; if (!q.absolute && !q.extinction) o.y = { col: r.axes.y }; if (r.z) o.z = { col: r.axes.z } }
  if (r.kind === 'variable') { o.x = { col: r.axes.x, pow10: true }; o.y = { col: r.axes.y }; if (r.z && !q.absolute) o.z = { col: r.axes.z } }
  return o
}
function selToConstraints() {
  const r = res.value, m = selMask.value
  if (!r || !m) return
  const map = rawAxes(), lines: string[] = []
  for (const key of ['x', 'y', 'z'] as const) {
    const spec = map[key]
    const values = r[key]
    if (!spec?.col || !values) continue
    let lo = Infinity, hi = -Infinity
    for (let i = 0; i < m.length; i++) if (m[i]) { const v = values[i]; if (v !== undefined && v < lo) lo = v; if (v !== undefined && v > hi) hi = v }
    if (!Number.isFinite(lo)) continue
    if (spec.pow10) { lo = Math.pow(10, lo); hi = Math.pow(10, hi) }
    lines.push(`${spec.col}: ${Number(lo.toPrecision(7))}..${Number(hi.toPrecision(7))}`)
  }
  constraintText.value = lines.length ? lines.join('\n') : '当前坐标轴是计算得到的量（对数、绝对星等、坐标投影等），不能直接转成原始列的条件。'
  if (lines.length) navigator.clipboard?.writeText(constraintText.value).catch(() => {})
}
function download(name: string, href: string) { const a = document.createElement('a'); a.href = href; a.download = name; a.click() }
function exportPng() { if (canvas.value) download(`${props.detail?.entry?.key ?? 'catalog'}-${res.value?.kind ?? 'plot'}.png`, canvas.value.toDataURL('image/png')) }
function exportCsv(onlySel = false) {
  const r = res.value
  if (!r) return
  const lines: string[] = []
  if (r.hist) {
    lines.push('bin_low,bin_high,count')
    const { counts, edges } = r.hist
    counts.forEach((c, i) => lines.push(`${edges[i]},${edges[i + 1]},${c ?? ''}`))
  } else if (r.grid) {
    const G = r.grid
    lines.push('x_low,x_high,y_low,y_high,count')
    G.counts.forEach((row, i) => row.forEach((c, j) => lines.push(`${G.x_edges[i]},${G.x_edges[i + 1]},${G.y_edges[j]},${G.y_edges[j + 1]},${c ?? ''}`)))
  } else if (r.x) {
    const keys = (['x', 'y', 'z', 'c', 's', 'cat'] as const).filter(k => Array.isArray(r[k]))
    lines.push(keys.map(k => JSON.stringify(r.labels?.[k] || k)).join(','))
    const m = selMask.value
    for (let i = 0; i < r.x.length; i++) {
      if (onlySel && !(m && m[i])) continue
      lines.push(keys.map(k => { const v = r[k]?.[i]; return v === null || v === undefined ? '' : k === 'cat' ? JSON.stringify(String(v)) : String(v) }).join(','))
    }
  } else return
  const url = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' }))
  download(`${props.detail?.entry?.key ?? 'catalog'}-${r.kind}${onlySel ? '-selected' : ''}.csv`, url)
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}
function showStat(v: number | null | undefined, k: string) {
  if (v === null || v === undefined) return '—'
  return k === 'missing_rate' ? (v * 100).toFixed(1) + '%' : k === 'count' ? String(v) : fmt(v)
}
function corrBg(v: number | null) { return v === null ? '' : `background: rgba(${v > 0 ? '47,125,109' : '209,73,91'},${Math.abs(v) * 0.45})` }

watch(() => f.kind, k => {
  picked.value = []; selMask.value = null; constraintText.value = ''
  const nums = cols.value.filter(isNum).map(c => c.name)
  if (k === 'cmd' || k === 'variable') { f.x = ''; f.y = ''; f.z = '' }
  if ((k === 'scatter' || k === 'density') && !f.x) f.x = nums[0] ?? ''
  if ((k === 'scatter' || k === 'density') && !f.y) f.y = nums[1] ?? ''
  if (k === 'hist' && !f.x) f.x = nums[0] ?? ''
}, { immediate: true })
watch(() => f.category, () => { picked.value = [] })
onMounted(() => {
  window.addEventListener('mousemove', onMove)
  window.addEventListener('mouseup', onUp)
  if (wrap.value && typeof ResizeObserver !== 'undefined') { ro = new ResizeObserver(() => requestRender()); ro.observe(wrap.value) }
  if (props.initialPlot) {
    f.x = props.initialPlot.x || f.x
    f.y = props.initialPlot.y || f.y
    void run()
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('mousemove', onMove)
  window.removeEventListener('mouseup', onUp)
  ro?.disconnect()
  if (frameReq) cancelAnimationFrame(frameReq)
})
</script>

<template>
  <div class="p3">
    <aside class="p3-side">
      <div class="p3-side-scroll">
        <div class="p3-group p3-group-primary">
          <label class="p3-f">图表类型<UiSelect v-model="f.kind" :options="plotKinds" aria-label="图表类型" /></label>
          <p class="p3-hint">{{ HINT[f.kind] }}</p>
          <div v-if="dimOk" class="ui-segmented p3-seg" role="group" aria-label="绘图维度">
            <button type="button" :aria-pressed="f.dim === '3d'" @click="f.dim = '3d'">三维 3D</button>
            <button type="button" :aria-pressed="f.dim === '2d'" @click="f.dim = '2d'">二维 2D</button>
          </div>
        </div>

        <div v-if="has('frame') || has('origin')" class="p3-group">
          <h4>坐标设置</h4>
          <label v-if="has('frame')" class="p3-f">坐标系<UiSelect v-model="f.frame" :options="FRAMES" aria-label="坐标系" /></label>
          <label v-if="has('projection') && !use3d" class="p3-f">投影<UiSelect v-model="f.projection" :options="PROJ" aria-label="投影" /></label>
          <label v-if="has('skyDensity') && !use3d" class="p3-chk"><input v-model="f.skyDensity" type="checkbox" /><span>改为密度图</span></label>
          <label v-if="has('origin')" class="p3-f">原点<UiSelect v-model="f.origin" :options="ORIGINS" aria-label="原点" /></label>
        </div>

        <div v-if="has('x') || has('y') || has('z')" class="p3-group">
          <h4>坐标轴</h4>
          <label v-if="has('x')" class="p3-f">{{ AXN[f.kind]?.[0] }}<UiSelect v-model="f.x" :options="axisOpts" aria-label="X" /></label>
          <label v-if="has('colorMinus')" class="p3-f">减去（颜色 = X − 此列，可不选）<UiSelect v-model="f.colorMinus" :options="numOpts" aria-label="颜色相减" /></label>
          <label v-if="has('y')" class="p3-f">{{ AXN[f.kind]?.[1] }}<UiSelect v-model="f.y" :options="axisOpts" aria-label="Y" /></label>
          <label v-if="has('z') && (use3d || f.kind === 'stats')" class="p3-f">{{ AXN[f.kind]?.[2] }}<UiSelect v-model="f.z" :options="axisOpts" aria-label="Z" /></label>
          <label v-if="has('extinction')" class="p3-f">消光改正列（从星等中减去）<UiSelect v-model="f.extinction" :options="numOpts" aria-label="消光" /></label>
          <div v-if="has('log')" class="p3-row">
            <label class="p3-chk"><input v-model="f.logX" type="checkbox" /><span>X 取对数</span></label>
            <label v-if="f.kind !== 'hist'" class="p3-chk"><input v-model="f.logY" type="checkbox" /><span>Y 取对数</span></label>
            <label v-if="use3d && f.kind === 'scatter'" class="p3-chk"><input v-model="f.logZ" type="checkbox" /><span>Z 取对数</span></label>
          </div>
        </div>

        <div v-if="has('color') || has('size')" class="p3-group">
          <h4>颜色与大小</h4>
          <label v-if="has('color')" class="p3-f">按列着色<UiSelect v-model="f.color" :options="numOpts" aria-label="着色" /></label>
          <label v-if="has('size')" class="p3-f">按列定点大小<UiSelect v-model="f.size" :options="numOpts" aria-label="点大小" /></label>
          <label v-if="has('keep') && f.color" class="p3-chk"><input v-model="f.keepMissing" type="checkbox" /><span>着色列缺失时保留（灰色）</span></label>
        </div>

        <div v-if="isAstronomy && (has('absolute') || has('plx') || has('requireRv') || has('absB'))" class="p3-group">
          <h4>天体物理条件</h4>
          <label v-if="has('absolute')" class="p3-chk"><input v-model="f.absolute" type="checkbox" /><span>{{ absLabel }}</span></label>
          <label v-if="has('requireRv')" class="p3-chk"><input v-model="f.requireRv" type="checkbox" /><span>必须有视向速度</span></label>
          <div v-if="has('plx')" class="p3-grid">
            <label class="p3-f">视差零点 (mas)<input v-model="f.plxZp" /></label>
            <label class="p3-f">视差信噪比 ≥<input v-model="f.plxSnrMin" placeholder="如 5" /></label>
            <label class="p3-f">最大距离 (pc)<input v-model="f.maxDist" placeholder="不限" /></label>
          </div>
          <label v-if="has('absB')" class="p3-f">银纬 |b| ≥ (°)<input v-model="f.absBMin" placeholder="不限，如 20 可排除银盘" /></label>
        </div>

        <div v-if="has('relErr') || has('clip') || has('bins')" class="p3-group">
          <h4>质量与统计</h4>
          <div class="p3-grid">
            <label v-if="has('relErr')" class="p3-f">相对误差 ≤ (%)<input v-model="f.relErr" placeholder="不限" /></label>
            <label v-if="has('clip')" class="p3-f">离群剔除 (倍 σ)<input v-model="f.clip" placeholder="不剔除，如 3" /></label>
            <label v-if="has('bins')" class="p3-f">分箱数<input v-model.number="f.bins" type="number" min="5" max="200" /></label>
          </div>
          <div class="p3-row">
            <label v-if="has('cumul')" class="p3-chk"><input v-model="f.cumulative" type="checkbox" /><span>累积</span></label>
            <label v-if="has('cumul') || has('norm')" class="p3-chk"><input v-model="f.normalize" type="checkbox" /><span>归一化</span></label>
          </div>
        </div>

        <div v-if="has('category')" class="p3-group">
          <h4>分类筛选</h4>
          <label class="p3-f">分类列<UiSelect v-model="f.category" :options="txtOpts" aria-label="分类列" /></label>
          <template v-if="catVals.length">
            <p class="p3-hint">勾选后点「开始绘图」生效；都不勾选表示全部。</p>
            <div class="p3-cats">
              <label v-for="v in catVals" :key="v[0]" class="p3-chk">
                <input v-model="picked" type="checkbox" :value="v[0]" />
                <span class="p3-dot" :style="{ background: catColor[v[0]] }" /><span>{{ v[0] }}（{{ v[1] }}）</span>
              </label>
            </div>
          </template>
        </div>

        <div class="p3-group">
          <label class="p3-f">最多读取点数
            <UiSelect v-model="f.maxPoints" :options="MAX_POINT_OPTIONS" aria-label="最多读取点数" />
          </label>
          <p class="p3-hint">样本沿用当前查询条件。</p>
        </div>
      </div>

      <footer class="p3-side-footer">
        <button type="button" class="button-primary p3-go" :disabled="busy" @click="run">
          {{ busy ? '正在处理…' : f.kind === 'stats' ? '计算统计' : '开始绘图' }}
        </button>
      </footer>
    </aside>

    <section class="p3-main">
      <template v-if="res">
        <div class="p3-stage-head">
          <div class="ui-pill-list">
            <span class="ui-pill ui-pill-neutral">符合条件 {{ res.total_rows }} 行</span>
            <span class="ui-pill ui-pill-neutral">读取 {{ res.read_rows }} 行</span>
            <span class="ui-pill ui-pill-success">参与绘图 {{ res.plotted }} 行</span>
          </div>
          <div v-if="!res.stats" class="p3-stage-actions">
            <button v-if="res.dim === '3d'" type="button" class="button-secondary catalog-mini-btn" @click="resetView">重置视角</button>
            <template v-if="detail.entry.policy.allow_download">
              <button type="button" class="button-secondary catalog-mini-btn" @click="exportPng">导出 PNG</button>
              <button type="button" class="button-secondary catalog-mini-btn" @click="exportCsv(false)">导出 CSV</button>
            </template>
          </div>
        </div>
        <p v-for="w in res.warnings" :key="w" class="p3-warn">{{ w }}</p>
      </template>

      <div v-else class="p3-empty-stage">
        <svg class="p3-empty-icon" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M4 19V5" />
          <path d="M4 19h16" />
          <circle cx="9" cy="14" r="1.5" />
          <circle cx="13" cy="10" r="1.5" />
          <circle cx="17" cy="7.5" r="1.5" />
          <circle cx="16" cy="14.5" r="1.5" />
        </svg>
        <p class="ui-empty-inline">在左侧选好图表类型与参数后，点击左下角「开始绘图」生成交互式 2D / 3D 视图。</p>
      </div>

      <div v-show="res && !res.stats" ref="wrap" class="p3-canvas">
        <canvas ref="canvas" @mousedown="onDown" @wheel="onWheel" @dblclick="clearSel" />
      </div>
      <div v-if="res && !res.stats" class="p3-bar">
        <span class="p3-hint">{{ is3d || (res.grid && res.dim === '3d') ? '拖动旋转 · 滚轮缩放 · Shift + 拖动框选 · 双击清除选择' : '拖动框选 · 双击清除选择' }}</span>
      </div>
      <div v-if="res && res.cat && !res.c" class="p3-legend">
        <span v-for="v in catVals" :key="v[0]" class="ui-pill ui-pill-neutral"><span class="p3-dot" :style="{ background: catColor[v[0]] }" />{{ v[0] }}</span>
      </div>
      <div v-if="selCount" class="p3-bar p3-sel-bar">
        <span class="ui-pill ui-pill-accent">已选 {{ selCount }} 个点</span>
        <button type="button" class="button-secondary catalog-mini-btn" @click="selToConstraints">复制为检索条件</button>
        <button v-if="detail.entry.policy.allow_download" type="button" class="button-secondary catalog-mini-btn" @click="exportCsv(true)">导出选中 CSV</button>
        <button type="button" class="button-secondary catalog-mini-btn" @click="clearSel">清除选择</button>
      </div>
      <pre v-if="constraintText" class="p3-pre">{{ constraintText }}</pre>

      <div v-if="res && res.stats" class="p3-stats">
        <table>
          <thead><tr><th>列</th><th>有效</th><th>缺失率</th><th>均值</th><th>标准差</th><th>最小</th><th>P5</th><th>P25</th><th>中位数</th><th>P75</th><th>P95</th><th>最大</th></tr></thead>
          <tbody>
            <tr v-for="c in res.stats.columns" :key="c"><td><code>{{ c }}</code></td><td v-for="k in STAT_KEYS" :key="k">{{ showStat(res.stats.summary[c]?.[k], k) }}</td></tr>
          </tbody>
        </table>
        <template v-if="res.stats.columns.length > 1">
          <h4>相关系数（Pearson）</h4>
          <table>
            <thead><tr><th /><th v-for="c in res.stats.columns" :key="c">{{ c }}</th></tr></thead>
            <tbody>
              <tr v-for="(row, i) in res.stats.corr" :key="i">
                <th>{{ res.stats.columns[i] }}</th>
                <td v-for="(v, j) in row" :key="j" :style="corrBg(v)">{{ v === null ? '—' : v.toFixed(3) }}</td>
              </tr>
            </tbody>
          </table>
        </template>
        <template v-if="res.stats.groups.length">
          <h4>按 {{ res.categories?.column }} 分组（{{ res.stats.columns[0] }}）</h4>
          <table>
            <thead><tr><th>分类</th><th>数量</th><th>中位数</th><th>均值</th></tr></thead>
            <tbody><tr v-for="gp in res.stats.groups" :key="gp.value"><td>{{ gp.value }}</td><td>{{ gp.count }}</td><td>{{ showStat(gp.median, '') }}</td><td>{{ showStat(gp.mean, '') }}</td></tr></tbody>
          </table>
        </template>
      </div>
    </section>
  </div>
</template>

<style scoped>
.p3 {
  display: grid;
  grid-template-columns: 312px minmax(0, 1fr);
  gap: 16px;
  flex: 1 1 auto;
  min-height: 0;
  height: 100%;
}
.p3-side {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border: 1px solid var(--line);
  border-radius: var(--radius-card, 12px);
  background: var(--surface-card, var(--paper));
  overflow: hidden;
}
.p3-side-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.p3-side-footer {
  flex: none;
  padding: 12px;
  border-top: 1px solid var(--line);
  background: var(--surface-subtle);
}
.p3-main {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: var(--radius-card, 12px);
  background: var(--surface-card, var(--paper));
  overflow-y: auto;
}
.p3-stage-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.p3-stage-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.p3-empty-stage {
  flex: 1 1 auto;
  min-height: 360px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  text-align: center;
  padding: 24px;
}
.p3-empty-icon {
  width: 36px;
  height: 36px;
  fill: none;
  stroke: var(--muted);
  stroke-width: 1.5;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: 0.65;
}
.p3-f { display: flex; flex-direction: column; gap: 5px; font-size: 12px; font-weight: 500; color: var(--muted); }
.p3-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.p3-row, .p3-cats { display: flex; flex-wrap: wrap; gap: 6px 12px; }
.p3-chk { display: inline-flex !important; flex-direction: row !important; align-items: center; gap: 6px; width: auto !important; font-size: 12px; color: var(--ink); white-space: nowrap; cursor: pointer; }
.p3-chk input { width: auto !important; margin: 0; flex: 0 0 auto; accent-color: var(--accent); }
.p3 input:not([type="checkbox"]) { min-width: 0; min-height: 36px; height: 36px; padding: 6px 10px; border: 1px solid var(--line-strong); border-radius: var(--radius-control, 8px); background: var(--paper); color: var(--ink); font: 400 13px/1.4 var(--font-ui); }
.p3-group { display: flex; flex-direction: column; gap: 8px; padding: 10px 12px; border: 1px solid var(--line); border-radius: var(--radius-control, 10px); background: var(--surface-subtle); }
.p3-group h4, .p3-stats h4 { margin: 0; font-size: 12.5px; font-weight: 600; color: var(--ink); }
.p3-hint { margin: 0; font-size: 12px; color: var(--muted); line-height: 1.5; }
.p3-warn { margin: 0; padding: 7px 10px; border-radius: var(--radius-control, 8px); border: 1px solid var(--line); border-left: 3px solid var(--warning); background: var(--warning-soft); font-size: 12px; color: var(--warning); }
.p3-seg { align-self: flex-start; }
.p3-go { width: 100%; }
.p3-stage-head,
.p3-warn,
.p3-bar,
.p3-legend,
.p3-pre {
  flex: none;
}
.p3-canvas {
  flex: 1 1 auto;
  min-height: 220px;
  width: 100%;
  overflow: auto;
  overscroll-behavior: contain;
  border: 1px solid var(--line);
  border-radius: var(--radius-control, 10px);
  background: #ffffff;
}
.p3-canvas canvas { display: block; cursor: crosshair; }
.p3-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 12px; }
.p3-sel-bar { padding: 8px 10px; border: 1px solid var(--line); border-radius: var(--radius-control, 8px); background: var(--surface-subtle); }
.p3-legend { display: flex; flex-wrap: wrap; gap: 6px; font-size: 12px; }
.p3-dot { display: inline-block; width: 9px; height: 9px; margin-right: 4px; border-radius: 50%; vertical-align: -1px; }
.p3-pre { margin: 0; padding: 8px 10px; border: 1px solid var(--line); border-radius: var(--radius-control, 8px); background: var(--surface-subtle); color: var(--ink); font-family: var(--font-mono); font-size: 12px; white-space: pre-wrap; }
.p3-stats { flex: 1 1 auto; min-height: 0; overflow: auto; }
.p3-stats table { width: 100%; margin-bottom: 14px; border-collapse: collapse; font-family: var(--font-ui); font-size: 12.5px; font-variant-numeric: tabular-nums; background: var(--paper); }
.p3-stats th, .p3-stats td { padding: 7px 10px; border-bottom: 1px solid var(--line); border-right: 0; font-family: var(--font-ui); text-align: right; white-space: nowrap; }
.p3-stats thead th { background: var(--surface-subtle); color: var(--muted); font-weight: 600; }
.p3-stats td:first-child, .p3-stats th:first-child { text-align: left; }
@media (max-width: 860px) {
  .p3 { grid-template-columns: 1fr; height: auto; }
  .p3-side-scroll { max-height: none; }
}
</style>
