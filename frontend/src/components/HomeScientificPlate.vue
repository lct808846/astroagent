<script setup lang="ts">
import { useI18n } from '../stores/locale'

export type ScientificPlateId = 'import' | 'stats' | 'plot' | 'setup' | 'review' | 'diagnose' | 'paper'

withDefaults(
  defineProps<{
    plate: ScientificPlateId
    paused?: boolean
    compact?: boolean
    previewPlaceholder?: boolean
  }>(),
  {
    paused: false,
    compact: false,
  },
)

const { bi } = useI18n()

const m45Points = [
  { x: 64, y: 42 },
  { x: 82, y: 50 },
  { x: 96, y: 60 },
  { x: 118, y: 74 },
  { x: 132, y: 84 },
  { x: 152, y: 97 },
  { x: 174, y: 112 },
  { x: 190, y: 121 },
  { x: 206, y: 131 },
  { x: 228, y: 145 },
  { x: 252, y: 159 },
  { x: 274, y: 173 },
  { x: 294, y: 185 },
  { x: 316, y: 196 },
  { x: 334, y: 208 },
]

const tableRows = [
  { id: '5853498710037763559', ra: '56.6250°', dec: '+24.1200°', g: '11.150' },
  { id: '5853498710037763560', ra: '56.6356°', dec: '+24.1247°', g: '11.540' },
  { id: '5853498710037763561', ra: '56.6441°', dec: '+24.1231°', g: '11.930' },
  { id: '5853498710037763562', ra: '56.6578°', dec: '+24.1173°', g: '12.320' },
  { id: '5853498710037763563', ra: '56.6772°', dec: '+24.1151°', g: '12.710' },
]

const nbodyRows = [
  { name: 'Star-A', mass: '0.80 M☉', pos: '(-1.168, 0, 0)', vel: '(0, -3.541, 0)', tone: 'sky' },
  { name: 'Star-B', mass: '0.60 M☉', pos: '(-0.468, 0, 0)', vel: '(0, +3.076, 0)', tone: 'amber' },
  { name: 'Star-C', mass: '0.40 M☉', pos: '(+3.036, 0, 0)', vel: '(0, +2.455, 0)', tone: 'mint' },
]

const residualBars = [
  { x: 56, h: 12, up: true },
  { x: 78, h: 8, up: false },
  { x: 100, h: 15, up: true },
  { x: 122, h: 6, up: false },
  { x: 144, h: 11, up: false },
  { x: 166, h: 9, up: true },
  { x: 188, h: 14, up: false },
  { x: 210, h: 7, up: true },
  { x: 232, h: 10, up: true },
  { x: 254, h: 13, up: false },
  { x: 276, h: 6, up: true },
  { x: 298, h: 9, up: false },
  { x: 320, h: 8, up: true },
]
</script>

<template>
  <div
    class="sci-plate"
    :class="[`plate-${plate}`, { 'is-paused': paused, 'is-compact': compact }]"
  >
    <!-- 1. Catalog Import & Schema Verification Plate -->
    <div v-if="plate === 'import'" class="plate-surface plate-light-sheet">
      <div class="plate-head">
        <span class="plate-kicker">{{ bi('M45 派生星表 · 17 × 13', 'M45 DERIVED CATALOG · 17 × 13') }}</span>
        <span class="plate-tag is-mint">ICRS · 64-BIT ID</span>
      </div>

      <div class="plate-table-wrap">
        <div class="plate-scanline" aria-hidden="true" />
        <table class="plate-table">
          <thead>
            <tr>
              <th>source_id</th>
              <th>ra</th>
              <th>dec</th>
              <th>G_mag</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, idx) in tableRows" :key="row.id" :class="{ 'is-highlight': idx === 1 }">
              <td class="col-id">{{ row.id }}</td>
              <td>{{ row.ra }}</td>
              <td>{{ row.dec }}</td>
              <td class="col-val">{{ row.g }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="plate-foot">
        <span class="plate-chip">FITS / ECSV / VOTable</span>
        <span class="plate-chip is-warn">{{ bi('保留未校正消光口径提示', 'Extinction caveat preserved') }}</span>
      </div>
    </div>

    <!-- 2. Deterministic Stats & Curve Fit Plate -->
    <div v-else-if="plate === 'stats'" class="plate-surface plate-light-sheet">
      <div class="plate-head">
        <span class="plate-kicker">{{ bi('ASTROPY / SCIPY 确定性拟合', 'ASTROPY / SCIPY DETERMINISTIC FIT') }}</span>
        <span class="plate-tag is-mint">SHA-256 VERIFIED</span>
      </div>

      <div class="plate-stats-kpis">
        <div class="plate-stat-cell">
          <span>R²</span>
          <strong>0.9951</strong>
        </div>
        <div class="plate-stat-cell">
          <span>slope (a)</span>
          <strong>0.7543 <small>± 0.0137</small></strong>
        </div>
        <div class="plate-stat-cell">
          <span>RMSE / dof</span>
          <strong>0.1011 <small>/ 15</small></strong>
        </div>
      </div>

      <div class="plate-svg-box">
        <svg viewBox="0 0 380 148" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="fitBandGrad" x1="48" y1="22" x2="342" y2="108" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stop-color="var(--plate-accent)" stop-opacity="0.16" />
              <stop offset="100%" stop-color="var(--plate-plum)" stop-opacity="0.12" />
            </linearGradient>
          </defs>
          <!-- Regression band & line -->
          <polygon points="48,16 344,98 344,114 48,30" fill="url(#fitBandGrad)" />
          <line x1="48" y1="23" x2="344" y2="106" class="svg-fit-line" />
          <g v-for="(pt, i) in m45Points.slice(0, 12)" :key="i">
            <circle :cx="42 + i * 26" :cy="22 + i * 7.4 + ((i % 3) - 1) * 2.4" r="3" class="svg-dot" />
          </g>
          <!-- Residual baseline -->
          <line x1="44" y1="126" x2="344" y2="126" class="svg-axis-hair" />
          <g v-for="bar in residualBars" :key="bar.x">
            <rect
              :x="bar.x"
              :y="bar.up ? 126 - bar.h : 126"
              width="7"
              :height="bar.h"
              rx="2"
              :class="bar.up ? 'svg-res-up' : 'svg-res-down'"
            />
          </g>
          <text x="44" y="144" class="svg-mono-lbl">intercept b = 1.7035 ± 0.1967</text>
          <text x="344" y="144" text-anchor="end" class="svg-mono-lbl">residuals (mag)</text>
        </svg>
      </div>
    </div>

    <!-- 3. Publication Scientific Plot & Isolated Sandbox Bundle Plate -->
    <div v-else-if="plate === 'plot'" class="plate-surface plate-light-sheet">
      <div class="plate-head">
        <span class="plate-kicker">{{ bi('昂星团 M45 · 光学—近红外星等对比', 'PLEIADES M45 · OPTICAL–NIR MAGNITUDE') }}</span>
        <span class="plate-tag is-mint">300 DPI · --network none</span>
      </div>

      <div class="plate-svg-box is-tall">
        <svg viewBox="0 0 400 246" fill="none" aria-hidden="true">
          <!-- Plot coordinate grid -->
          <g class="svg-grid">
            <line v-for="gy in [34, 72, 110, 148, 186, 218]" :key="`y-${gy}`" x1="52" :y1="gy" x2="374" :y2="gy" />
            <line v-for="gx in [52, 116, 180, 244, 308, 374]" :key="`x-${gx}`" :x1="gx" y1="22" :x2="gx" y2="218" />
          </g>
          <!-- Axes border -->
          <rect x="52" y="22" width="322" height="196" rx="2" class="svg-frame" />

          <!-- Confidence envelope -->
          <polygon points="58,34 342,202 342,214 58,46" class="svg-conf-band" />
          <!-- Fitted trend line -->
          <path d="M58 40 L342 208" class="svg-fit-line is-animated" />

          <!-- Observed data points with error whiskers -->
          <g v-for="(pt, idx) in m45Points" :key="idx" class="svg-point-group" :style="{ '--pt-delay': `${idx * 70}ms` }">
            <line :x1="pt.x" :y1="pt.y - 6" :x2="pt.x" :y2="pt.y + 6" class="svg-errbar" />
            <circle :cx="pt.x" :cy="pt.y" r="3.6" class="svg-scatter-dot" />
          </g>

          <!-- Axis Labels -->
          <text x="44" y="38" text-anchor="end" class="svg-axis-lbl">11</text>
          <text x="44" y="114" text-anchor="end" class="svg-axis-lbl">14</text>
          <text x="44" y="190" text-anchor="end" class="svg-axis-lbl">17</text>
          <text x="116" y="234" text-anchor="middle" class="svg-axis-lbl">11.5</text>
          <text x="212" y="234" text-anchor="middle" class="svg-axis-lbl">13.5</text>
          <text x="308" y="234" text-anchor="middle" class="svg-axis-lbl">15.5</text>
          <text x="213" y="245" text-anchor="middle" class="svg-axis-title">Jmag (2MASS)</text>
          <text x="16" y="120" text-anchor="middle" transform="rotate(-90 16 120)" class="svg-axis-title">phot_g_mean_mag</text>
        </svg>
      </div>

      <div class="plate-foot">
        <span class="plate-chip">figure.png</span>
        <span class="plate-chip">figure.pdf</span>
        <span class="plate-chip">script.py</span>
        <span class="plate-chip">manifest.json</span>
        <span class="plate-chip is-solid">ZIP</span>
      </div>
    </div>

    <!-- 4. N-Body Physical Initial Geometry Plate -->
    <div v-else-if="plate === 'setup'" class="plate-surface plate-dark-space">
      <div class="plate-head is-dark">
        <span class="plate-kicker">G = 4π² AU³ M☉⁻¹ yr⁻² · COM FRAME</span>
        <span class="plate-tag is-cosmos">{{ bi('轨道样例', 'Orbit Sample') }}</span>
      </div>

      <div class="plate-svg-box is-tall">
        <svg viewBox="0 0 400 228" fill="none" aria-hidden="true">
          <defs>
            <radialGradient id="setupGlow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stop-color="#52c397" stop-opacity="0.22" />
              <stop offset="100%" stop-color="#52c397" stop-opacity="0" />
            </radialGradient>
          </defs>
          <circle cx="176" cy="114" r="96" fill="url(#setupGlow)" />
          <!-- Coordinate crosshairs -->
          <line x1="24" y1="114" x2="376" y2="114" class="space-axis" />
          <line x1="176" y1="18" x2="176" y2="210" class="space-axis" />

          <!-- Outer eccentric orbit -->
          <ellipse cx="204" cy="114" rx="142" ry="82" class="space-outer-orbit" />
          <!-- Inner binary orbit -->
          <circle cx="152" cy="114" r="34" class="space-inner-orbit" />

          <!-- Distance annotation a_out -->
          <line x1="152" y1="114" x2="346" y2="114" class="space-measure" />
          <text x="252" y="106" text-anchor="middle" class="space-mono">a_out = 3.2 AU · e = 0.22</text>
          <text x="152" y="164" text-anchor="middle" class="space-mono">a_in = 0.7 AU</text>

          <!-- Inner binary Star-A & Star-B -->
          <g class="space-inner-spin">
            <circle cx="124" cy="114" r="6.5" fill="#58b8ff" />
            <circle cx="178" cy="114" r="5.2" fill="#f5ad4e" />
            <path d="M124 104 L124 84" stroke="#58b8ff" stroke-width="1.4" stroke-linecap="round" />
            <path d="M178 124 L178 142" stroke="#f5ad4e" stroke-width="1.4" stroke-linecap="round" />
          </g>

          <!-- Outer companion Star-C at apocenter with velocity vector -->
          <circle cx="346" cy="114" r="4.8" fill="#58dfab" />
          <path d="M346 106 L346 72" stroke="#58dfab" stroke-width="1.5" stroke-linecap="round" />
          <polygon points="346,66 342.5,74 349.5,74" fill="#58dfab" />

          <text x="116" y="78" text-anchor="end" class="space-lbl-sky">A · 0.8 M☉</text>
          <text x="190" y="148" class="space-lbl-amber">B · 0.6 M☉</text>
          <text x="352" y="68" text-anchor="end" class="space-lbl-mint">C · 0.4 M☉</text>
        </svg>
      </div>

      <div class="plate-foot is-dark">
        <span class="plate-chip is-dark">M_tot = 1.8 M☉</span>
        <span class="plate-chip is-dark">t = 5.2 yr · 129 frames</span>
      </div>
    </div>

    <!-- 5. Parameter Table Review & Human Approval Plate -->
    <div v-else-if="plate === 'review'" class="plate-surface plate-light-sheet">
      <div class="plate-head">
        <span class="plate-kicker">{{ bi('人工参数审阅表 · 执行前核对', 'PARAMETER REVIEW GATE · PRE-RUN') }}</span>
        <span class="plate-tag is-plum">E₀ = -23.721</span>
      </div>

      <div class="plate-review-list">
        <div v-for="body in nbodyRows" :key="body.name" class="plate-body-row">
          <div class="plate-body-id">
            <i class="body-dot" :class="`dot-${body.tone}`" aria-hidden="true" />
            <strong>{{ body.name }}</strong>
            <span>{{ body.mass }}</span>
          </div>
          <div class="plate-body-vec">
            <span>r {{ body.pos }}</span>
            <span>v {{ body.vel }}</span>
          </div>
        </div>
      </div>

      <div class="plate-approval-bar">
        <div class="approval-left">
          <span class="approval-check" aria-hidden="true">✓</span>
          <span>{{ bi('参数与单位口径已确认 · 队列等待隔离执行', 'Parameters & units verified · Ready for isolated queue') }}</span>
        </div>
        <span class="plate-chip">AU · yr · M☉</span>
      </div>
    </div>

    <!-- 6. Hierarchical Triple Orbit & Energy Conservation Diagnostics Plate -->
    <div v-else-if="plate === 'diagnose'" class="plate-surface plate-dark-space">
      <div class="plate-head is-dark">
        <span class="plate-kicker">{{ previewPlaceholder ? bi('NbodyCP · 层级三星', 'NbodyCP · Hierarchical Triple') : 'HIERARCHICAL TRIPLE ORBITS (t = 5.2 yr)' }}</span>
        <span class="plate-tag is-cosmos">{{ previewPlaceholder ? bi('示例数据', 'Demo data') : '|ΔE/E₀| = 1.20e-13' }}</span>
      </div>

      <div class="plate-svg-box is-tall">
        <svg viewBox="0 0 400 236" fill="none" aria-hidden="true">
          <!-- Faint polar grid -->
          <g class="space-axis" opacity="0.55">
            <line x1="28" y1="96" x2="372" y2="96" />
            <line x1="200" y1="14" x2="200" y2="178" />
          </g>

          <!-- Outer Star C orbital path -->
          <ellipse cx="204" cy="96" rx="116" ry="74" class="diag-orbit-c" />

          <!-- Epicyclic inner binary rosette trails (Star A & Star B) -->
          <g transform="translate(184 96)" class="diag-rosette">
            <circle cx="18" cy="-12" r="24" class="diag-loop-a" />
            <circle cx="-6" cy="-20" r="24" class="diag-loop-b" />
            <circle cx="-22" cy="-2" r="24" class="diag-loop-a" />
            <circle cx="-12" cy="20" r="24" class="diag-loop-b" />
            <circle cx="14" cy="18" r="24" class="diag-loop-a" />
            <circle cx="24" cy="2" r="24" class="diag-loop-b" />
            <circle cx="2" cy="12" r="18" class="diag-loop-a" opacity="0.72" />
            <circle cx="-14" cy="-10" r="18" class="diag-loop-b" opacity="0.72" />
          </g>

          <!-- Live orbiting markers -->
          <g class="diag-marker-c">
            <circle cx="272" cy="36" r="4.4" fill="#58dfab" />
            <circle cx="272" cy="36" r="9" fill="#58dfab" opacity="0.22" />
          </g>
          <circle cx="176" cy="112" r="4.2" fill="#58b8ff" />
          <circle cx="152" cy="108" r="3.8" fill="#f5ad4e" />

          <!-- Legend top right -->
          <g transform="translate(274 16)">
            <circle cx="4" cy="5" r="2.6" fill="#58b8ff" />
            <text x="12" y="8" class="space-mono">Star-A (0.8 M☉)</text>
            <circle cx="4" cy="18" r="2.6" fill="#f5ad4e" />
            <text x="12" y="21" class="space-mono">Star-B (0.6 M☉)</text>
            <circle cx="4" cy="31" r="2.6" fill="#58dfab" />
            <text x="12" y="34" class="space-mono">Star-C (0.4 M☉)</text>
          </g>

          <!-- Bottom Energy Conservation Strip -->
          <line x1="28" y1="194" x2="372" y2="194" class="space-axis" />
          <polyline
            points="28,214 66,211 104,215 142,209 180,213 218,208 256,212 294,209 332,211 372,208"
            class="diag-energy-curve"
          />
          <text x="28" y="231" class="space-mono">{{ previewPlaceholder ? bi('能量偏差示意', 'Illustrative energy drift') : 'Energy drift |ΔE/E₀| ≤ 1.2000e-13' }}</text>
          <text x="372" y="231" text-anchor="end" class="space-mono">{{ previewPlaceholder ? bi('示意数据', 'Illustrative data') : '1.428 s · 129 snapshots' }}</text>
        </svg>
      </div>
    </div>

    <!-- 7. Collaborative LaTeX Manuscript, Advisor Review & Offline XeLaTeX PDF Plate -->
    <div v-else-if="plate === 'paper'" class="plate-surface plate-light-sheet">
      <div class="plate-head">
        <span class="plate-kicker">{{ bi('A&A · XELATEX + YJS 实时论文协同', 'A&A · XELATEX + YJS COLLABORATIVE PAPER') }}</span>
        <span class="plate-tag is-mint">--no-shell-escape · v4 PDF</span>
      </div>

      <div class="plate-paper-split">
        <!-- Left: Live Collaborative LaTeX Editor + Advisor Suggestion -->
        <div class="plate-paper-code">
          <div class="plate-paper-bar">
            <span class="plate-paper-file">main.tex</span>
            <span class="plate-paper-peers">
              <i class="peer-dot is-emerald" />
              <i class="peer-dot is-azure" />
              <span>{{ bi('已保存', 'Saved') }}</span>
            </span>
          </div>
          <div class="plate-paper-lines">
            <div class="p-line"><b>1</b><code><span class="tok-kw">\documentclass</span>{aa}</code></div>
            <div class="p-line"><b>18</b><code><span class="tok-kw">\section</span>{Introduction}</code></div>
            <div class="p-line is-suggest">
              <b>21</b>
              <code>
                Cluster members <span class="tok-ref">\citep</span>{2018A&amp;A...616A...1G}
                <span class="plate-caret is-emerald" aria-hidden="true"><em>{{ bi('学生', 'Co-author') }}</em></span>
              </code>
            </div>
            <div class="p-line"><b>24</b><code><span class="tok-kw">\includegraphics</span>{Fig1.pdf}</code></div>
          </div>
          <div class="plate-paper-review-pill">
            <span class="plate-review-badge">{{ bi('导师建议 · v3', 'Advisor · v3') }}</span>
            <span class="plate-review-del">late-type star</span>
            <span class="plate-review-add">solar-type member</span>
          </div>
        </div>

        <!-- Right: Typeset Two-Column A&A PDF Vector Miniature -->
        <div class="plate-paper-pdf">
          <div class="plate-pdf-sheet">
            <div class="pdf-journal-rule">
              <span>Astronomy &amp; Astrophysics</span>
              <span>v4</span>
            </div>
            <div class="pdf-title-bars">
              <span class="bar-lg" />
              <span class="bar-md" />
            </div>
            <div class="pdf-cols">
              <div class="pdf-col">
                <span class="bar-s" /><span class="bar-s" /><span class="bar-s w80" />
                <div class="pdf-mini-fig" aria-hidden="true">
                  <svg viewBox="0 0 80 42" fill="none">
                    <rect x="4" y="4" width="72" height="34" rx="2" stroke="currentColor" stroke-opacity="0.22" stroke-width="0.9" />
                    <path d="M10 32 L68 10" stroke="var(--plate-accent)" stroke-width="1.3" stroke-dasharray="2 2" />
                    <circle cx="16" cy="29" r="1.8" fill="var(--plate-accent)" />
                    <circle cx="31" cy="23" r="1.8" fill="var(--plate-accent)" />
                    <circle cx="48" cy="18" r="1.8" fill="var(--plate-plum)" />
                    <circle cx="62" cy="12" r="1.8" fill="var(--plate-accent)" />
                  </svg>
                </div>
                <span class="bar-s" /><span class="bar-s w70" />
              </div>
              <div class="pdf-col">
                <span class="bar-s" /><span class="bar-s w85" /><span class="bar-s" />
                <span class="bar-s w65" /><span class="bar-s" /><span class="bar-s" />
                <span class="bar-s w80" /><span class="bar-s" /><span class="bar-s w70" />
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="plate-foot">
        <span class="plate-chip">aa.cls</span>
        <span class="plate-chip">xeCJK</span>
        <span class="plate-chip">Yjs Sync</span>
        <span class="plate-chip is-warn">{{ bi('私密审阅权限', 'Private Review') }}</span>
        <span class="plate-chip is-solid">PDF · ZIP</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.sci-plate {
  --plate-bg: var(--home-canvas, #ffffff);
  --plate-subtle: var(--home-surface, #f4f6f9);
  --plate-ink: var(--home-ink, #0f1b18);
  --plate-muted: var(--home-muted, #61736e);
  --plate-line: var(--home-hairline, rgb(15 27 24 / 9%));
  --plate-accent: var(--home-accent, #266450);
  --plate-plum: var(--home-plum, #6b2170);

  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
}

.plate-surface {
  flex: 1;
  width: 100%;
  height: 100%;
  border-radius: 18px;
  padding: clamp(16px, 2.2vw, 24px);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 14px;
  overflow: hidden;
  border: 1px solid var(--plate-line);
}

.sci-plate.is-compact .plate-surface {
  padding: 14px;
  gap: 10px;
  border-radius: 14px;
}

.plate-light-sheet {
  background: var(--plate-bg);
  color: var(--plate-ink);
}

.plate-dark-space {
  background:
    radial-gradient(circle at 22% 18%, rgb(46 164 128 / 15%), transparent 56%),
    radial-gradient(circle at 82% 84%, rgb(110 68 176 / 16%), transparent 54%),
    #0b131e;
  border-color: rgb(210 236 255 / 12%);
  color: #edf5f4;
}

.plate-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.plate-kicker {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--plate-muted);
}

.plate-head.is-dark .plate-kicker {
  color: rgb(206 226 238 / 72%);
}

.plate-tag {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
  white-space: nowrap;
}

.plate-tag.is-mint {
  background: color-mix(in srgb, var(--plate-accent) 12%, transparent);
  color: var(--plate-accent);
}

.plate-tag.is-plum {
  background: color-mix(in srgb, var(--plate-plum) 12%, transparent);
  color: var(--plate-plum);
}

.plate-tag.is-cosmos {
  background: rgb(88 223 171 / 14%);
  color: #7eecc0;
  border: 1px solid rgb(88 223 171 / 24%);
}

/* Catalog Table Plate */
.plate-table-wrap {
  position: relative;
  border-radius: 12px;
  border: 1px solid var(--plate-line);
  background: var(--plate-subtle);
  overflow: hidden;
  flex: 1;
  display: flex;
  align-items: center;
}

.plate-scanline {
  position: absolute;
  inset-inline: 0;
  height: 28px;
  top: 0;
  background: linear-gradient(180deg, transparent, color-mix(in srgb, var(--plate-accent) 12%, transparent), transparent);
  pointer-events: none;
  animation: plate-scan 4.8s ease-in-out infinite;
}

.plate-table {
  width: 100%;
  border-collapse: collapse;
  background: transparent;
  font-family: var(--font-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.sci-plate.is-compact .plate-table {
  font-size: 9.5px;
}

.plate-table th,
.plate-table td {
  padding: 8px 10px;
  border: 0;
  border-bottom: 1px solid var(--plate-line);
  background: transparent;
  color: var(--plate-ink);
  text-align: left;
  white-space: nowrap;
}

.sci-plate.is-compact .plate-table th,
.sci-plate.is-compact .plate-table td {
  padding: 5px 6px;
}

.plate-table th {
  font-size: 10px;
  font-weight: 600;
  color: var(--plate-muted);
  position: static;
}

.plate-table tr:last-child td {
  border-bottom: 0;
}

.plate-table tr.is-highlight td {
  background: color-mix(in srgb, var(--plate-accent) 8%, transparent);
}

.plate-table .col-id {
  color: var(--plate-muted);
}

.plate-table .col-val {
  color: var(--plate-accent);
  font-weight: 600;
}

/* Stats KPIs Row */
.plate-stats-kpis {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.plate-stat-cell {
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--plate-subtle);
  border: 1px solid var(--plate-line);
  display: grid;
  gap: 4px;
}

.sci-plate.is-compact .plate-stat-cell {
  padding: 7px 8px;
}

.plate-stat-cell span {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--plate-muted);
}

.plate-stat-cell strong {
  font-family: var(--font-mono);
  font-size: 15px;
  font-weight: 650;
  color: var(--plate-ink);
  font-variant-numeric: tabular-nums;
}

.sci-plate.is-compact .plate-stat-cell strong {
  font-size: 12px;
}

.plate-stat-cell small {
  font-size: 10.5px;
  font-weight: 500;
  color: var(--plate-muted);
}

/* SVG Stage Boxes */
.plate-svg-box {
  flex: 1;
  min-height: 0;
  display: grid;
  place-items: center;
}

.plate-svg-box svg {
  width: 100%;
  height: 100%;
  max-height: 280px;
  display: block;
}

.sci-plate.is-compact .plate-svg-box svg {
  max-height: 165px;
}

.svg-grid line {
  stroke: var(--plate-line);
  stroke-width: 1;
}

.svg-frame {
  stroke: color-mix(in srgb, var(--plate-ink) 22%, transparent);
  stroke-width: 1;
}

.svg-axis-hair {
  stroke: color-mix(in srgb, var(--plate-ink) 20%, transparent);
  stroke-width: 1;
  stroke-dasharray: 3 3;
}

.svg-conf-band {
  fill: color-mix(in srgb, var(--plate-accent) 13%, transparent);
}

.svg-fit-line {
  stroke: var(--plate-accent);
  stroke-width: 2;
  stroke-linecap: round;
}

.svg-fit-line.is-animated {
  stroke-dasharray: 360;
  animation: draw-line 3.2s cubic-bezier(0.22, 1, 0.36, 1) infinite alternate;
}

.svg-dot,
.svg-scatter-dot {
  fill: #3e6fd8;
}

.svg-errbar {
  stroke: color-mix(in srgb, #3e6fd8 42%, transparent);
  stroke-width: 1.2;
}

.svg-point-group {
  animation: dot-breathe 4.2s ease-in-out var(--pt-delay, 0ms) infinite;
}

.svg-res-up {
  fill: color-mix(in srgb, var(--plate-accent) 72%, transparent);
}

.svg-res-down {
  fill: color-mix(in srgb, var(--plate-plum) 64%, transparent);
}

.svg-axis-lbl,
.svg-mono-lbl {
  fill: var(--plate-muted);
  font-family: var(--font-mono);
  font-size: 9.5px;
}

.svg-axis-title {
  fill: var(--plate-ink);
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 600;
}

/* N-Body Dark Space Plate Styles */
.space-axis {
  stroke: rgb(206 230 245 / 14%);
  stroke-width: 1;
}

.space-outer-orbit {
  stroke: rgb(88 223 171 / 48%);
  stroke-width: 1.4;
  stroke-dasharray: 4 5;
}

.space-inner-orbit {
  stroke: rgb(88 184 255 / 45%);
  stroke-width: 1.2;
}

.space-measure {
  stroke: rgb(230 244 255 / 26%);
  stroke-width: 1;
  stroke-dasharray: 2 3;
}

.space-inner-spin {
  transform-origin: 152px 114px;
  animation: spin-orbit 14s linear infinite;
}

.space-mono {
  fill: rgb(210 232 242 / 72%);
  font-family: var(--font-mono);
  font-size: 9.5px;
}

.space-lbl-sky { fill: #7cc9ff; font-family: var(--font-mono); font-size: 9.5px; }
.space-lbl-amber { fill: #f9be70; font-family: var(--font-mono); font-size: 9.5px; }
.space-lbl-mint { fill: #7eecc0; font-family: var(--font-mono); font-size: 9.5px; }

.diag-orbit-c {
  stroke: rgb(88 223 171 / 72%);
  stroke-width: 1.7;
}

.diag-loop-a {
  stroke: rgb(88 184 255 / 66%);
  stroke-width: 1.2;
}

.diag-loop-b {
  stroke: rgb(245 173 78 / 64%);
  stroke-width: 1.2;
}

.diag-rosette {
  transform-origin: 184px 96px;
  animation: spin-orbit 36s linear infinite;
}

.diag-marker-c {
  transform-origin: 204px 96px;
  animation: spin-orbit 22s linear infinite;
}

.diag-energy-curve {
  stroke: #58dfab;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-dasharray: 380;
  animation: draw-line 4s ease-in-out infinite alternate;
}

/* Parameter Review Gate Plate */
.plate-review-list {
  display: grid;
  gap: 8px;
  flex: 1;
  align-content: center;
}

.plate-body-row {
  padding: 11px 14px;
  border-radius: 12px;
  background: var(--plate-subtle);
  border: 1px solid var(--plate-line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.sci-plate.is-compact .plate-body-row {
  padding: 7px 9px;
}

.plate-body-id {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-family: var(--font-mono);
  font-size: 12px;
}

.plate-body-id span {
  color: var(--plate-muted);
  font-size: 11px;
}

.body-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: none;
}

.dot-sky { background: #3b9eff; }
.dot-amber { background: #e8962e; }
.dot-mint { background: #269d73; }

.plate-body-vec {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--plate-muted);
  font-variant-numeric: tabular-nums;
}

.sci-plate.is-compact .plate-body-vec {
  font-size: 9.5px;
  gap: 6px;
}

.plate-approval-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 10px;
  border-top: 1px solid var(--plate-line);
  font-size: 11.5px;
  color: var(--plate-muted);
}

.approval-left {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.approval-check {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: color-mix(in srgb, var(--plate-accent) 16%, transparent);
  color: var(--plate-accent);
  font-size: 11px;
  font-weight: 700;
  display: inline-grid;
  place-items: center;
  flex: none;
}

/* Footer Chips */
.plate-foot {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.plate-chip {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--plate-line);
  background: var(--plate-subtle);
  color: var(--plate-muted);
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.4;
}

.plate-chip.is-warn {
  color: var(--plate-plum);
  border-color: color-mix(in srgb, var(--plate-plum) 24%, transparent);
  background: color-mix(in srgb, var(--plate-plum) 8%, transparent);
}

.plate-chip.is-solid {
  background: var(--plate-accent);
  border-color: var(--plate-accent);
  color: #ffffff;
  font-weight: 600;
}

.plate-chip.is-dark {
  background: rgb(255 255 255 / 7%);
  border-color: rgb(255 255 255 / 14%);
  color: rgb(224 240 246 / 82%);
}

/* Collaborative Paper Plate */
.plate-paper-split {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 1.24fr 0.92fr;
  gap: 12px;
  align-items: stretch;
}

.plate-paper-code {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 11px;
  border-radius: 12px;
  border: 1px solid var(--plate-line);
  background: var(--plate-subtle);
  overflow: hidden;
}

.plate-paper-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--plate-muted);
  padding-bottom: 6px;
  border-bottom: 1px solid var(--plate-line);
}

.plate-paper-file {
  font-weight: 650;
  color: var(--plate-ink);
}

.plate-paper-peers {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.peer-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  display: inline-block;
}

.peer-dot.is-emerald {
  background: var(--plate-accent);
}

.peer-dot.is-azure {
  background: #3672bf;
}

.plate-paper-lines {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 1.5;
}

.p-line {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr);
  gap: 6px;
  padding: 2px 4px;
  border-radius: 4px;
}

.p-line b {
  font-weight: 500;
  color: var(--plate-muted);
  opacity: 0.65;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.p-line code {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--plate-ink);
}

.p-line.is-suggest {
  background: color-mix(in srgb, var(--plate-accent) 11%, transparent);
}

.tok-kw {
  color: var(--plate-accent);
  font-weight: 600;
}

.tok-ref {
  color: #2b63a8;
}

.plate-caret {
  position: relative;
  display: inline-block;
  width: 1.5px;
  height: 11px;
  margin-left: 3px;
  vertical-align: middle;
  background: var(--plate-accent);
  animation: dot-breathe 1.6s ease-in-out infinite;
}

.plate-caret em {
  position: absolute;
  top: -13px;
  left: -1px;
  font-style: normal;
  font-family: var(--font-ui);
  font-size: 8.5px;
  font-weight: 600;
  padding: 0 4px;
  border-radius: 3px;
  background: var(--plate-accent);
  color: #ffffff;
  white-space: nowrap;
}

.plate-paper-review-pill {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  padding: 6px 8px;
  border-radius: 8px;
  border: 1px solid var(--plate-line);
  background: var(--plate-bg);
  font-size: 9.5px;
}

.plate-review-badge {
  font-weight: 650;
  color: var(--plate-plum);
}

.plate-review-del {
  font-family: var(--font-mono);
  text-decoration: line-through;
  color: #b42318;
  opacity: 0.78;
}

.plate-review-add {
  font-family: var(--font-mono);
  color: var(--plate-accent);
  font-weight: 600;
}

.plate-paper-pdf {
  display: flex;
  align-items: stretch;
  justify-content: center;
  padding: 8px;
  border-radius: 12px;
  border: 1px solid var(--plate-line);
  background: var(--plate-subtle);
}

.plate-pdf-sheet {
  flex: 1;
  background: var(--plate-bg);
  border-radius: 6px;
  border: 1px solid var(--plate-line);
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  box-shadow: 0 6px 16px -10px rgb(15 27 24 / 24%);
}

.pdf-journal-rule {
  display: flex;
  justify-content: space-between;
  font-family: var(--font-mono);
  font-size: 8.5px;
  color: var(--plate-muted);
  padding-bottom: 4px;
  border-bottom: 1px solid var(--plate-line);
}

.pdf-title-bars {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
}

.pdf-title-bars .bar-lg {
  width: 82%;
  height: 5px;
  border-radius: 99px;
  background: color-mix(in srgb, var(--plate-ink) 72%, transparent);
}

.pdf-title-bars .bar-md {
  width: 54%;
  height: 3.5px;
  border-radius: 99px;
  background: color-mix(in srgb, var(--plate-muted) 45%, transparent);
}

.pdf-cols {
  flex: 1;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.pdf-col {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.pdf-col .bar-s {
  display: block;
  height: 3px;
  width: 100%;
  border-radius: 99px;
  background: color-mix(in srgb, var(--plate-muted) 26%, transparent);
}

.pdf-col .bar-s.w85 { width: 85%; }
.pdf-col .bar-s.w80 { width: 80%; }
.pdf-col .bar-s.w70 { width: 70%; }
.pdf-col .bar-s.w65 { width: 65%; }

.pdf-mini-fig {
  margin: 3px 0;
  color: var(--plate-ink);
}

.pdf-mini-fig svg {
  display: block;
  width: 100%;
  height: auto;
}

/* Motion & Pause Handling */
.sci-plate.is-paused *,
.sci-plate.is-compact * {
  animation-play-state: paused !important;
}

.sci-plate.is-compact .plate-scanline {
  display: none;
}

@keyframes plate-scan {
  0%, 100% { transform: translateY(28px); opacity: 0.4; }
  50% { transform: translateY(156px); opacity: 0.9; }
}

@keyframes draw-line {
  0% { stroke-dashoffset: 120; }
  100% { stroke-dashoffset: 0; }
}

@keyframes dot-breathe {
  0%, 100% { opacity: 0.78; }
  50% { opacity: 1; }
}

@keyframes spin-orbit {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

@media (prefers-reduced-motion: reduce) {
  .sci-plate * {
    animation: none !important;
  }

  .plate-scanline {
    display: none;
  }
}
</style>
