import type { TableExploreResponse } from '../types'

export interface Camera3D {
  yaw: number
  pitch: number
  zoom: number
  panX: number
  panY: number
}

export const DEFAULT_CAMERA_3D: Camera3D = {
  yaw: -0.78,
  pitch: 0.42,
  zoom: 1,
  panX: 0,
  panY: 0,
}

export const CAMERA_PRESETS: Record<'iso' | 'xy' | 'xz' | 'yz', Camera3D> = {
  iso: { ...DEFAULT_CAMERA_3D },
  xy: { yaw: 0, pitch: Math.PI / 2 - 0.001, zoom: 1, panX: 0, panY: 0 },
  xz: { yaw: 0, pitch: 0.001, zoom: 1, panX: 0, panY: 0 },
  yz: { yaw: -Math.PI / 2, pitch: 0.001, zoom: 1, panX: 0, panY: 0 },
}

export const OKABE_ITO_PALETTE = [
  '#0072B2',
  '#D55E00',
  '#009E73',
  '#CC79A7',
  '#E69F00',
  '#56B4E9',
  '#8C564B',
  '#475569',
]

export interface ProjectedHitPoint {
  x: number
  y: number
  dataX: number
  dataY: number
  dataZ: number | null
  rowIndex: number
  groupLabel?: string
  colorVal?: number | null
  color: string
}

export interface DrawChartOptions {
  camera: Camera3D
  forExport?: boolean
  title?: string
  width?: number
  height?: number
  dpr?: number
}

interface PaletteTheme {
  bg: string
  axis: string
  grid: string
  text: string
  muted: string
  accent: string
}

function readThemePalette(canvas: HTMLCanvasElement, forExport?: boolean): PaletteTheme {
  if (forExport || typeof window === 'undefined') {
    return {
      bg: '#ffffff',
      axis: '#334155',
      grid: 'rgba(148, 163, 184, 0.35)',
      text: '#0f172a',
      muted: '#475569',
      accent: '#0072B2',
    }
  }
  const style = getComputedStyle(canvas)
  const rootStyle = getComputedStyle(document.documentElement)
  const bg = style.backgroundColor && style.backgroundColor !== 'rgba(0, 0, 0, 0)'
    ? style.backgroundColor
    : rootStyle.getPropertyValue('--surface-card').trim() || '#ffffff'
  const text = rootStyle.getPropertyValue('--ink').trim() || '#1f3530'
  const muted = rootStyle.getPropertyValue('--muted').trim() || '#5f736b'
  const line = rootStyle.getPropertyValue('--line-strong').trim() || '#bfd0c6'
  return {
    bg,
    axis: muted,
    grid: line,
    text,
    muted,
    accent: '#0072B2',
  }
}

export function formatSciValue(value: number | null | undefined, digits = 4): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  if (Math.abs(value) >= 1e5 || (value !== 0 && Math.abs(value) < 1e-3)) {
    return value.toExponential(Math.max(1, digits - 1))
  }
  return Number(value.toFixed(digits)).toString()
}

function viridisColor(t: number): string {
  const clamped = Math.max(0, Math.min(1, t))
  const stops: [number, number, number][] = [
    [68, 1, 84],
    [59, 82, 139],
    [33, 145, 140],
    [94, 201, 98],
    [253, 231, 37],
  ]
  const scaled = clamped * (stops.length - 1)
  const i = Math.min(stops.length - 2, Math.floor(scaled))
  const f = scaled - i
  const a = stops[i]!
  const b = stops[i + 1]!
  const r = Math.round(a[0] + (b[0] - a[0]) * f)
  const g = Math.round(a[1] + (b[1] - a[1]) * f)
  const bl = Math.round(a[2] + (b[2] - a[2]) * f)
  return `rgb(${r}, ${g}, ${bl})`
}

function niceBounds(values: number[], invert = false): [number, number] {
  if (!values.length) return [0, 1]
  let min = values[0]!
  let max = values[0]!
  for (let i = 1; i < values.length; i++) {
    const v = values[i]!
    if (v < min) min = v
    if (v > max) max = v
  }
  const span = max - min
  const pad = span > 0 ? span * 0.06 : Math.max(Math.abs(min) * 0.08, 0.5)
  return invert ? [max + pad, min - pad] : [min - pad, max + pad]
}

function axisLabelWithUnit(name?: string | null, unit?: string | null): string {
  if (!name) return ''
  return unit ? `${name} (${unit})` : name
}

function projectPoint(
  nx: number,
  ny: number,
  nz: number,
  cam: Camera3D,
  cx: number,
  cy: number,
  scale: number,
) {
  const cosY = Math.cos(cam.yaw)
  const sinY = Math.sin(cam.yaw)
  const x1 = nx * cosY - ny * sinY
  const y1 = nx * sinY + ny * cosY

  const cosP = Math.cos(cam.pitch)
  const sinP = Math.sin(cam.pitch)
  const y2 = y1 * cosP - nz * sinP
  const z2 = y1 * sinP + nz * cosP

  const perspective = 3.6 / Math.max(1.2, 3.6 - y2 * 0.65)
  return {
    sx: cx + cam.panX + x1 * scale * cam.zoom * perspective,
    sy: cy + cam.panY - z2 * scale * cam.zoom * perspective,
    depth: y2,
  }
}

export function cameraToMatplotlibAngles(cam: Camera3D): { elev: number; azim: number } {
  const elev = Math.max(-89, Math.min(89, (cam.pitch * 180) / Math.PI))
  const azim = (((cam.yaw * 180) / Math.PI - 90 + 180) % 360) - 180
  return { elev, azim }
}

function resolvePointColors(data: TableExploreResponse): {
  colors: string[]
  cMin: number | null
  cMax: number | null
} {
  const plot = data.plot
  const n = (plot.x ?? []).length
  const colors = new Array<string>(n).fill(OKABE_ITO_PALETTE[0]!)
  if (plot.group_col && plot.group_indices) {
    for (let i = 0; i < n; i++) {
      const idx = plot.group_indices[i] ?? 0
      colors[i] = OKABE_ITO_PALETTE[idx % OKABE_ITO_PALETTE.length]!
    }
    return { colors, cMin: null, cMax: null }
  }
  if (plot.color_col && plot.color_values) {
    const finite = plot.color_values.filter((v): v is number => v !== null && Number.isFinite(v))
    if (finite.length) {
      const cMin = Math.min(...finite)
      const cMax = Math.max(...finite)
      const span = cMax - cMin || 1
      for (let i = 0; i < n; i++) {
        const val = plot.color_values[i]
        colors[i] = val !== null && val !== undefined && Number.isFinite(val)
          ? viridisColor((val - cMin) / span)
          : '#94a3b8'
      }
      return { colors, cMin, cMax }
    }
  }
  return { colors, cMin: null, cMax: null }
}

function drawColorbar(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  cMin: number,
  cMax: number,
  label: string,
  theme: PaletteTheme,
) {
  for (let row = 0; row < h; row++) {
    const t = 1 - row / Math.max(1, h - 1)
    ctx.fillStyle = viridisColor(t)
    ctx.fillRect(x, y + row, w, 1.5)
  }
  ctx.strokeStyle = theme.grid
  ctx.lineWidth = 1
  ctx.strokeRect(x, y, w, h)
  ctx.fillStyle = theme.muted
  ctx.font = '11px system-ui, -apple-system, sans-serif'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'top'
  ctx.fillText(formatSciValue(cMax, 3), x + w + 6, y)
  ctx.textBaseline = 'bottom'
  ctx.fillText(formatSciValue(cMin, 3), x + w + 6, y + h)
  ctx.save()
  ctx.translate(x + w / 2, y - 8)
  ctx.textAlign = 'center'
  ctx.textBaseline = 'bottom'
  ctx.fillStyle = theme.text
  ctx.fillText(label.slice(0, 22), 0, 0)
  ctx.restore()
}

export function drawExploreChart(
  canvas: HTMLCanvasElement,
  data: TableExploreResponse,
  options: DrawChartOptions,
): ProjectedHitPoint[] {
  const rectWidth = options.width ?? (canvas.clientWidth || 640)
  const rectHeight = options.height ?? (canvas.clientHeight || 420)
  const dpr = options.dpr ?? (typeof window !== 'undefined' ? Math.min(2, window.devicePixelRatio || 1) : 1)
  const pixelWidth = Math.max(1, Math.round(rectWidth * dpr))
  const pixelHeight = Math.max(1, Math.round(rectHeight * dpr))
  if (canvas.width !== pixelWidth) canvas.width = pixelWidth
  if (canvas.height !== pixelHeight) canvas.height = pixelHeight
  const ctx = canvas.getContext('2d')
  if (!ctx) return []

  ctx.save()
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, rectWidth, rectHeight)
  const theme = readThemePalette(canvas, options.forExport)
  ctx.fillStyle = theme.bg
  ctx.fillRect(0, 0, rectWidth, rectHeight)

  const plot = data.plot
  const px = plot.x ?? []
  const py = plot.y ?? []
  const pz = plot.z ?? null
  const pGroups = plot.groups ?? []
  const pRowIndices = plot.row_indices ?? []
  const hits: ProjectedHitPoint[] = []

  if (options.title) {
    ctx.fillStyle = theme.text
    ctx.font = '600 14px system-ui, -apple-system, sans-serif'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'top'
    ctx.fillText(options.title, rectWidth / 2, 12)
  }

  if (!px.length) {
    ctx.fillStyle = theme.muted
    ctx.font = '13px system-ui, -apple-system, sans-serif'
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText('当前筛选条件下没有可绘制的有效样本点', rectWidth / 2, rectHeight / 2)
    ctx.restore()
    return hits
  }

  const { colors, cMin, cMax } = resolvePointColors(data)
  const hasColorbar = cMin !== null && cMax !== null && Boolean(plot.color_col)
  const rightReserve = hasColorbar ? 78 : 22
  const topReserve = options.title ? 40 : 20

  if ((plot.mode === '3d_scatter' || plot.mode === '3d_trajectory') && pz) {
    const [xMin, xMax] = niceBounds(px)
    const [yMin, yMax] = niceBounds(py)
    const [zMin, zMax] = niceBounds(pz)
    const norm = (v: number, lo: number, hi: number) => (hi === lo ? 0 : ((v - lo) / (hi - lo)) * 2 - 1)
    const cx = (rectWidth - rightReserve + 20) / 2
    const cy = topReserve + (rectHeight - topReserve - 26) / 2
    const scale = Math.min(rectWidth - rightReserve - 40, rectHeight - topReserve - 54) * 0.34

    // Bounding cube corners
    const corners: [number, number, number][] = [
      [-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
      [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1],
    ]
    const projCorners = corners.map(([x, y, z]) => projectPoint(x, y, z, options.camera, cx, cy, scale))
    const edges: [number, number][] = [
      [0, 1], [1, 2], [2, 3], [3, 0],
      [4, 5], [5, 6], [6, 7], [7, 4],
      [0, 4], [1, 5], [2, 6], [3, 7],
    ]
    ctx.strokeStyle = theme.grid
    ctx.lineWidth = 1
    for (const [a, b] of edges) {
      const pa = projCorners[a]!
      const pb = projCorners[b]!
      ctx.beginPath()
      ctx.moveTo(pa.sx, pa.sy)
      ctx.lineTo(pb.sx, pb.sy)
      ctx.stroke()
    }

    // Highlight X, Y, Z primary axes from (-1,-1,-1)
    const axisSpecs: { end: number; label: string; lo: number; hi: number; color: string }[] = [
      { end: 1, label: axisLabelWithUnit(plot.x_col, plot.x_unit), lo: xMin, hi: xMax, color: '#0284c7' },
      { end: 3, label: axisLabelWithUnit(plot.y_col, plot.y_unit), lo: yMin, hi: yMax, color: '#059669' },
      { end: 4, label: axisLabelWithUnit(plot.z_col, plot.z_unit), lo: zMin, hi: zMax, color: '#d97706' },
    ]
    const origin = projCorners[0]!
    ctx.font = '11px system-ui, -apple-system, sans-serif'
    for (const ax of axisSpecs) {
      const endP = projCorners[ax.end]!
      ctx.strokeStyle = ax.color
      ctx.lineWidth = 1.6
      ctx.beginPath()
      ctx.moveTo(origin.sx, origin.sy)
      ctx.lineTo(endP.sx, endP.sy)
      ctx.stroke()
      const midX = (origin.sx + endP.sx) / 2
      const midY = (origin.sy + endP.sy) / 2
      const dx = endP.sx - origin.sx
      const dy = endP.sy - origin.sy
      const len = Math.hypot(dx, dy) || 1
      const nxOff = (-dy / len) * 14
      const nyOff = (dx / len) * 14
      ctx.fillStyle = theme.text
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(ax.label, midX + nxOff, midY + nyOff)

      ctx.fillStyle = theme.muted
      ctx.font = '10px system-ui, -apple-system, sans-serif'
      ctx.fillText(formatSciValue(ax.hi, 3), endP.sx + (dx / len) * 10, endP.sy + (dy / len) * 10)
      ctx.font = '11px system-ui, -apple-system, sans-serif'
    }

    const projected = px.map((xv, i) => {
      const yv = py[i]!
      const zv = pz[i]!
      const p = projectPoint(
        norm(xv, xMin, xMax),
        norm(yv, yMin, yMax),
        norm(zv, zMin, zMax),
        options.camera,
        cx,
        cy,
        scale,
      )
      const gIdx = plot.group_indices?.[i]
      const groupLabel = gIdx !== undefined ? pGroups.find(g => g.color_index === gIdx)?.label : undefined
      return {
        i,
        sx: p.sx,
        sy: p.sy,
        depth: p.depth,
        dataX: xv,
        dataY: yv,
        dataZ: zv,
        rowIndex: pRowIndices[i] ?? i + 1,
        groupLabel,
        colorVal: plot.color_values?.[i] ?? null,
        color: colors[i]!,
      }
    })

    if (plot.mode === '3d_trajectory') {
      const buckets = new Map<number, typeof projected>()
      for (const pt of projected) {
        const key = plot.group_indices ? (plot.group_indices[pt.i] ?? 0) : 0
        const list = buckets.get(key)
        if (list) list.push(pt)
        else buckets.set(key, [pt])
      }
      ctx.lineWidth = 1.6
      for (const [key, pts] of buckets.entries()) {
        if (pts.length < 2) continue
        ctx.strokeStyle = plot.group_col
          ? OKABE_ITO_PALETTE[key % OKABE_ITO_PALETTE.length]!
          : theme.accent
        ctx.globalAlpha = 0.85
        ctx.beginPath()
        ctx.moveTo(pts[0]!.sx, pts[0]!.sy)
        for (let k = 1; k < pts.length; k++) {
          ctx.lineTo(pts[k]!.sx, pts[k]!.sy)
        }
        ctx.stroke()
      }
      ctx.globalAlpha = 1
    }

    const sorted = [...projected].sort((a, b) => a.depth - b.depth)
    for (const pt of sorted) {
      ctx.fillStyle = pt.color
      ctx.globalAlpha = plot.mode === '3d_trajectory' ? 0.92 : 0.84
      ctx.beginPath()
      ctx.arc(pt.sx, pt.sy, plot.mode === '3d_trajectory' ? 3.2 : 3.4, 0, Math.PI * 2)
      ctx.fill()
      hits.push({
        x: pt.sx,
        y: pt.sy,
        dataX: pt.dataX,
        dataY: pt.dataY,
        dataZ: pt.dataZ,
        rowIndex: pt.rowIndex,
        groupLabel: pt.groupLabel,
        colorVal: pt.colorVal,
        color: pt.color,
      })
    }
    ctx.globalAlpha = 1
  } else {
    // 2D chart modes
    const leftPad = 68
    const bottomPad = 48
    const plotW = Math.max(80, rectWidth - leftPad - rightReserve)
    const plotH = Math.max(80, rectHeight - topReserve - bottomPad)
    const x0 = leftPad
    const y0 = topReserve

    if (plot.mode === '2d_hist') {
      const bins = Math.max(5, Math.min(80, plot.bins || 20))
      const minV = Math.min(...px)
      const maxV = Math.max(...px)
      const span = maxV - minV || 1
      const counts = new Array<number>(bins).fill(0)
      for (const v of px) {
        const idx = Math.min(bins - 1, Math.max(0, Math.floor(((v - minV) / span) * bins)))
        counts[idx]!++
      }
      const maxC = Math.max(1, ...counts)
      ctx.strokeStyle = theme.grid
      ctx.lineWidth = 1
      for (let t = 0; t <= 4; t++) {
        const gy = y0 + plotH - (t / 4) * plotH
        ctx.beginPath()
        ctx.moveTo(x0, gy)
        ctx.lineTo(x0 + plotW, gy)
        ctx.stroke()
      }
      const barW = plotW / bins
      ctx.fillStyle = OKABE_ITO_PALETTE[0]!
      for (let i = 0; i < bins; i++) {
        const bh = (counts[i]! / maxC) * plotH
        ctx.fillRect(x0 + i * barW + 1, y0 + plotH - bh, Math.max(1, barW - 2), bh)
      }
      drawAxes2D(
        ctx,
        x0,
        y0,
        plotW,
        plotH,
        minV,
        maxV,
        0,
        maxC,
        axisLabelWithUnit(plot.x_col, plot.x_unit),
        '样本数 (Count)',
        theme,
      )
    } else {
      const [xMin, xMax] = niceBounds(px)
      const [yLo, yHi] = niceBounds(py, plot.invert_y)
      const mapX = (v: number) => (xMax === xMin ? x0 + plotW / 2 : x0 + ((v - xMin) / (xMax - xMin)) * plotW)
      const mapY = (v: number) => (yHi === yLo ? y0 + plotH / 2 : y0 + plotH - ((v - yLo) / (yHi - yLo)) * plotH)

      ctx.strokeStyle = theme.grid
      ctx.lineWidth = 1
      for (let t = 0; t <= 4; t++) {
        const gx = x0 + (t / 4) * plotW
        const gy = y0 + (t / 4) * plotH
        ctx.beginPath()
        ctx.moveTo(gx, y0)
        ctx.lineTo(gx, y0 + plotH)
        ctx.stroke()
        ctx.beginPath()
        ctx.moveTo(x0, gy)
        ctx.lineTo(x0 + plotW, gy)
        ctx.stroke()
      }

      if (plot.mode === '2d_line') {
        const buckets = new Map<number, number[]>()
        for (let i = 0; i < px.length; i++) {
          const key = plot.group_indices ? (plot.group_indices[i] ?? 0) : 0
          const list = buckets.get(key)
          if (list) list.push(i)
          else buckets.set(key, [i])
        }
        ctx.lineWidth = 1.6
        for (const [key, indices] of buckets.entries()) {
          if (indices.length < 2) continue
          ctx.strokeStyle = plot.group_col
            ? OKABE_ITO_PALETTE[key % OKABE_ITO_PALETTE.length]!
            : theme.accent
          ctx.beginPath()
          ctx.moveTo(mapX(px[indices[0]!]!), mapY(py[indices[0]!]!))
          for (let k = 1; k < indices.length; k++) {
            const idx = indices[k]!
            ctx.lineTo(mapX(px[idx]!), mapY(py[idx]!))
          }
          ctx.stroke()
        }
      }

      for (let i = 0; i < px.length; i++) {
        const sx = mapX(px[i]!)
        const sy = mapY(py[i]!)
        const gIdx = plot.group_indices?.[i]
        const groupLabel = gIdx !== undefined ? pGroups.find(g => g.color_index === gIdx)?.label : undefined
        ctx.fillStyle = colors[i]!
        ctx.globalAlpha = 0.85
        ctx.beginPath()
        ctx.arc(sx, sy, 3.2, 0, Math.PI * 2)
        ctx.fill()
        hits.push({
          x: sx,
          y: sy,
          dataX: px[i]!,
          dataY: py[i]!,
          dataZ: null,
          rowIndex: pRowIndices[i] ?? i + 1,
          groupLabel,
          colorVal: plot.color_values?.[i] ?? null,
          color: colors[i]!,
        })
      }
      ctx.globalAlpha = 1

      drawAxes2D(
        ctx,
        x0,
        y0,
        plotW,
        plotH,
        xMin,
        xMax,
        yLo,
        yHi,
        axisLabelWithUnit(plot.x_col, plot.x_unit),
        axisLabelWithUnit(plot.y_col, plot.y_unit),
        theme,
      )
    }
  }

  if (hasColorbar && cMin !== null && cMax !== null) {
    drawColorbar(
      ctx,
      rectWidth - 58,
      topReserve + 22,
      12,
      Math.max(90, rectHeight - topReserve - 90),
      cMin,
      cMax,
      axisLabelWithUnit(plot.color_col, plot.color_unit),
      theme,
    )
  }

  ctx.restore()
  return hits
}

function drawAxes2D(
  ctx: CanvasRenderingContext2D,
  x0: number,
  y0: number,
  plotW: number,
  plotH: number,
  xMin: number,
  xMax: number,
  yMin: number,
  yMax: number,
  xLabel: string,
  yLabel: string,
  theme: PaletteTheme,
) {
  ctx.strokeStyle = theme.axis
  ctx.lineWidth = 1.2
  ctx.beginPath()
  ctx.moveTo(x0, y0)
  ctx.lineTo(x0, y0 + plotH)
  ctx.lineTo(x0 + plotW, y0 + plotH)
  ctx.stroke()

  ctx.fillStyle = theme.muted
  ctx.font = '11px system-ui, -apple-system, sans-serif'
  ctx.textAlign = 'center'
  ctx.textBaseline = 'top'
  for (let t = 0; t <= 4; t++) {
    const val = xMin + (t / 4) * (xMax - xMin)
    ctx.fillText(formatSciValue(val, 3), x0 + (t / 4) * plotW, y0 + plotH + 6)
  }
  ctx.textAlign = 'right'
  ctx.textBaseline = 'middle'
  for (let t = 0; t <= 4; t++) {
    const val = yMin + (t / 4) * (yMax - yMin)
    ctx.fillText(formatSciValue(val, 3), x0 - 8, y0 + plotH - (t / 4) * plotH)
  }

  ctx.fillStyle = theme.text
  ctx.font = '600 12px system-ui, -apple-system, sans-serif'
  ctx.textAlign = 'center'
  ctx.textBaseline = 'bottom'
  ctx.fillText(xLabel, x0 + plotW / 2, y0 + plotH + 40)

  ctx.save()
  ctx.translate(16, y0 + plotH / 2)
  ctx.rotate(-Math.PI / 2)
  ctx.textAlign = 'center'
  ctx.textBaseline = 'top'
  ctx.fillText(yLabel, 0, 0)
  ctx.restore()
}

export async function exportCanvasWithMetadataPng(
  data: TableExploreResponse,
  camera: Camera3D,
  title: string,
): Promise<Blob> {
  const width = 1240
  const chartHeight = 720
  const prov = data.provenance
  const plot = data.plot
  const statMap = new Map((data.statistics ?? []).map(s => [s.name, s]))

  const axisStats = [plot.x_col, plot.y_col, plot.z_col]
    .filter((c): c is string => Boolean(c))
    .map(name => statMap.get(name))
    .filter((s): s is NonNullable<typeof s> => Boolean(s))
    .map(st => {
      const unit = st.unit ? ` (${st.unit})` : ''
      return `${st.name}${unit}: 有效 ${st.valid} / 缺失 ${st.missing} · 范围 [${formatSciValue(st.min)}, ${formatSciValue(st.max)}] · 中位数 ${formatSciValue(st.median)} · σ=${formatSciValue(st.std)} / IQR=${formatSciValue(st.iqr)}`
    })

  const lines = [
    `数据来源：${prov.dataset_name} (${prov.source}) · 坐标系 ${prov.coordinate_frame || '未标注'} · 历元 ${prov.ref_epoch || '未标注'} · SHA-256 ${prov.data_sha256.slice(0, 12)}`,
    `筛选条件：${(prov.filter_summary ?? []).join('；')}`,
    `样本数量：筛选前 ${data.dataset_total_rows} 行 → 筛选后 ${data.filtered_rows} 行（排除 ${data.excluded_rows} 行）· 绘图有效点 ${plot.plotted_rows}`,
    ...axisStats.map(s => `统计指标：${s}`),
    `统计口径：${prov.statistical_basis} · 导出时间 ${prov.generated_at}`,
  ]

  const footerHeight = 36 + lines.length * 24
  const totalHeight = chartHeight + footerHeight

  const chartCanvas = document.createElement('canvas')
  drawExploreChart(chartCanvas, data, {
    camera,
    forExport: true,
    title,
    width,
    height: chartHeight,
    dpr: 1,
  })

  const out = document.createElement('canvas')
  out.width = width * 2
  out.height = totalHeight * 2
  const ctx = out.getContext('2d')
  if (!ctx) throw new Error('无法创建导出画布。')
  ctx.scale(2, 2)
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, width, totalHeight)
  ctx.drawImage(chartCanvas, 0, 0, width, chartHeight)

  ctx.fillStyle = '#f8fafc'
  ctx.fillRect(0, chartHeight, width, footerHeight)
  ctx.strokeStyle = '#cbd5e1'
  ctx.lineWidth = 1
  ctx.beginPath()
  ctx.moveTo(0, chartHeight)
  ctx.lineTo(width, chartHeight)
  ctx.stroke()

  ctx.fillStyle = '#1e293b'
  ctx.font = '12.5px system-ui, -apple-system, sans-serif'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'top'
  lines.forEach((line, idx) => {
    ctx.fillText(line, 28, chartHeight + 18 + idx * 24, width - 56)
  })

  const blob = await new Promise<Blob | null>(resolve => out.toBlob(resolve, 'image/png'))
  if (!blob) throw new Error('无法生成 PNG 图像。')
  return blob
}
