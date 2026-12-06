<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import HomeScientificPlate, { type ScientificPlateId } from './HomeScientificPlate.vue'
import { N_BODY_DEMO } from '../compute-presets'
import { identityUser } from '../identity-state'
import { useAppearance } from '../stores/appearance'
import { useI18n } from '../stores/locale'

type CaseId = 'data-plot' | 'nbody-diag'
type ViewMode = 'animated' | 'static'

interface CaseMetric {
  label: string
  value: string
}

interface CaseStep {
  id: ScientificPlateId
  title: string
  tag: string
  summary: string
  metrics: CaseMetric[]
  caption: string
}

interface CaseSpec {
  id: CaseId
  shortLabel: string
  title: string
  courseTask: string
  deliverables: string[]
  ctaLabel: string
  targetQuery: { tool: 'plot' | 'compute' }
  steps: CaseStep[]
}

const { t, bi } = useI18n()
const appearance = useAppearance()

const activeCaseId = ref<CaseId>('data-plot')
const viewMode = ref<ViewMode>('animated')
const activeStepIndex = ref(0)
const systemReducedMotion = ref(false)
const userPaused = ref(false)
const zoomDialog = ref<HTMLDialogElement | null>(null)
const zoomedItem = ref<{ plate: ScientificPlateId; title: string; caption: string } | null>(null)

let motionQuery: MediaQueryList | null = null
let autoplayTimer: ReturnType<typeof setInterval> | null = null

const STEP_DURATION_MS = 5400

const motionRestricted = computed(() => appearance.reducedMotion || systemReducedMotion.value)
const isPaused = computed(() => userPaused.value || motionRestricted.value || viewMode.value === 'static')

const cases = computed<CaseSpec[]>(() => [
  {
    id: 'data-plot',
    shortLabel: bi('案例一 · 数据分析与出图', 'Case 1 · Data & Plotting'),
    title: bi(
      '课程数据 → 绘图与统计 → 下载图表',
      'Course Data → Plotting & Statistics → Download Figures',
    ),
    courseTask: bi(
      '《实测天体物理与天文大数据处理》实验三：疏散星团 M45 多波段测光数据交叉匹配、线性回归检验与出版级图表导出',
      'Observational Astrophysics & Big Data Lab 3: M45 multi-band photometry cross-match, linear regression, and publication figure export',
    ),
    deliverables: [
      'derived_table.ecsv',
      'regression_summary.json',
      'figure.png (300 DPI)',
      'figure.pdf',
      'script.py',
      'manifest.json',
      'bundle.zip',
    ],
    ctaLabel: bi('在工作台运行绘图与分析', 'Try Plotting in Workbench'),
    targetQuery: { tool: 'plot' },
    steps: [
      {
        id: 'import',
        title: bi('课程数据导入与校验', 'Course Data Import & Verification'),
        tag: bi('数据源', 'Dataset'),
        summary: bi(
          '导入课程 FITS / VOTable / CSV 星表或从天文数据库复制快照，保留 64 位 source_id 字符串精度、ICRS 坐标与各列单位口径。',
          'Import FITS / VOTable / CSV datasets or copy catalog snapshots while preserving 64-bit source_id precision, ICRS frame, and column units.',
        ),
        metrics: [
          { label: bi('样本规模', 'Sample'), value: '17 × 13' },
          { label: bi('坐标框架', 'Frame'), value: 'ICRS' },
          { label: 'source_id', value: bi('64 位保真', '64-bit exact') },
        ],
        caption: bi('系统自动提示未校正消光与零点误差，避免科学误判。', 'Automatically surfaces extinction and zero-point caveats.'),
      },
      {
        id: 'stats',
        title: bi('确定性统计与科学拟合', 'Deterministic Stats & Curve Fit'),
        tag: bi('回归拟合', 'Regression'),
        summary: bi(
          '由后端 Astropy / SciPy 算子完成光学—近红外星等线性回归检验，输出决定系数、斜率截距标准误差与可复现溯源哈希。',
          'Server-side Astropy / SciPy operators compute deterministic optical-NIR magnitude regression with uncertainty intervals and provenance hash.',
        ),
        metrics: [
          { label: 'R²', value: '0.9951' },
          { label: 'slope (a)', value: '0.7543 ± 0.0137' },
          { label: 'RMSE / dof', value: '0.1011 / 15' },
        ],
        caption: bi('严禁模型口算数值，全部统计量均附带软件版本与 SHA-256 哈希。', 'Zero LLM mental math; every metric records solver versions and SHA-256.'),
      },
      {
        id: 'plot',
        title: bi('隔离绘图与图表打包下载', 'Isolated Plotting & Bundle Export'),
        tag: bi('产物导出', 'Export'),
        summary: bi(
          '生成可审阅的 Matplotlib 脚本并在无网络只读容器中出图，在结果栏预览 300 DPI 图表并一键下载 PNG、PDF、脚本与 ZIP 包。',
          'Review generated Matplotlib scripts, execute inside a network-disabled container, inspect 300 DPI PNGs, and export PNG/PDF/script/ZIP.',
        ),
        metrics: [
          { label: bi('分辨率', 'Resolution'), value: '300 DPI + PDF' },
          { label: bi('运行隔离', 'Sandbox'), value: '--network none' },
          { label: bi('打包文件', 'Bundle'), value: '7 files + ZIP' },
        ],
        caption: bi('下载产物包含原始数据、派生数据、绘图脚本与 manifest.json。', 'Exports raw CSV, derived data, script.py, and manifest.json.'),
      },
    ],
  },
  {
    id: 'nbody-diag',
    shortLabel: bi('案例二 · N 体模拟与诊断', 'Case 2 · N-Body & Diagnostics'),
    title: bi(
      '数值实验设定 → 参数审阅 → 轨迹与误差诊断',
      'Numerical Setup → Parameter Review → Orbit & Error Diagnostics',
    ),
    courseTask: bi(
      '《计算天体物理与动力学模拟》实验二：层级三星系统（内双星 + 外伴星）PeTar 数值积分与能量守恒误差诊断',
      'Computational Astrophysics Lab 2: Hierarchical triple star system integration with PeTar and energy conservation error diagnostics',
    ),
    deliverables: [
      bi('已审阅初始条件 (AU/yr/M☉)', 'Reviewed ICs (AU/yr/M☉)'),
      'orbits.png',
      'snapshots.csv (129 frames)',
      bi('能量误差曲线 (1.20e-13)', 'Energy Error Plot (1.20e-13)'),
      'experiment_bundle.zip',
    ],
    ctaLabel: bi('在工作台发起 N 体实验', 'Launch N-Body Setup'),
    targetQuery: { tool: 'compute' },
    steps: [
      {
        id: 'setup',
        title: bi('实验物理条件设定', 'Physical Setup & Initial Model'),
        tag: bi('物理建模', 'Setup'),
        summary: bi(
          '在质心系按 G = 4π² AU³ M☉⁻¹ yr⁻² 设定内双星（0.8 + 0.6 M☉，a_in = 0.7 AU）与外伴星（0.4 M☉，a_out = 3.2 AU，e_out = 0.22）。',
          'Configure center-of-mass conditions (G = 4π² AU³ M☉⁻¹ yr⁻²) for an inner binary (0.8 + 0.6 M☉, a_in = 0.7 AU) and outer companion (0.4 M☉, a_out = 3.2 AU, e_out = 0.22).',
        ),
        metrics: [
          { label: bi('积分引擎', 'Engine'), value: 'PeTar · SDAR' },
          { label: bi('总质量', 'Total Mass'), value: '1.8 M☉' },
          { label: bi('积分时长', 'Duration'), value: '5.2 yr · 129 frames' },
        ],
        caption: bi('草案生成后不会自动提交，须先经过参数审阅。', 'Drafts never execute automatically until explicitly reviewed.'),
      },
      {
        id: 'review',
        title: bi('参数表人工审阅与执行确认', 'Parameter Table Review & Approval'),
        tag: bi('参数审阅', 'Review'),
        summary: bi(
          '核对每个粒子的质量、三维位置 (x, y, z) 与速度 (vx, vy, vz)，支持在线微调初值或要求模型修订后，再确认送入隔离计算队列。',
          'Inspect each body’s mass, position (x, y, z), and velocity (vx, vy, vz); edit values directly or refine before queuing the isolated compute job.',
        ),
        metrics: [
          { label: 'Star-A / B', value: '0.8 / 0.6 M☉' },
          { label: 'Star-C', value: '0.4 M☉ @ 3.036 AU' },
          { label: bi('总能量 E₀', 'Total E₀'), value: '-23.721' },
        ],
        caption: bi('每次重跑保留独立任务 ID 与参数快照，绝不覆盖旧实验。', 'Each run keeps an immutable task ID and parameter snapshot.'),
      },
      {
        id: 'diagnose',
        title: bi('轨道轨迹与能量守恒诊断', 'Orbit Trajectory & Energy Diagnostics'),
        tag: bi('误差诊断', 'Diagnostics'),
        summary: bi(
          '在同一面板查看三体二维轨道图、位置快照与能量相对偏差 |ΔE/E₀|，核对数值稳定性（1.2000e-13）并导出快照 CSV 与实验 ZIP。',
          'Inspect 2D orbital trajectories, time snapshots, and relative energy drift |ΔE/E₀| (1.2000e-13), then export snapshots.csv and experiment ZIP.',
        ),
        metrics: [
          { label: bi('计算耗时', 'Runtime'), value: '1.428 s' },
          { label: bi('最大能量偏差', 'Max |ΔE/E₀|'), value: '1.2000e-13' },
          { label: bi('绝对误差', 'Abs Error'), value: '2.8000e-12' },
        ],
        caption: bi('支持一键切换轨道轨迹、位置快照与能量偏差视图。', 'Switch smoothly between trajectories, snapshots, and energy error charts.'),
      },
    ],
  },
])

const activeCase = computed(() => cases.value.find(c => c.id === activeCaseId.value) ?? cases.value[0]!)
const activeStep = computed(() => activeCase.value.steps[activeStepIndex.value] ?? activeCase.value.steps[0]!)

function entryLinkFor(caseSpec: CaseSpec) {
  const target = caseSpec.id === 'nbody-diag'
    ? `/workbench?tool=compute&nbody_demo=${N_BODY_DEMO}`
    : `/workbench?tool=${caseSpec.targetQuery.tool}`
  if (identityUser.value) return target
  return { path: '/login', query: { next: target } }
}

function selectCase(id: CaseId) {
  activeCaseId.value = id
  activeStepIndex.value = 0
}

function selectStep(index: number) {
  const total = activeCase.value.steps.length
  activeStepIndex.value = ((index % total) + total) % total
  restartTimer()
}

function togglePause() {
  userPaused.value = !userPaused.value
}

function restartTimer() {
  if (autoplayTimer) {
    clearInterval(autoplayTimer)
    autoplayTimer = null
  }
  if (isPaused.value) return
  autoplayTimer = setInterval(() => {
    const total = activeCase.value.steps.length
    activeStepIndex.value = (activeStepIndex.value + 1) % total
  }, STEP_DURATION_MS)
}

async function openZoom(step: CaseStep) {
  zoomedItem.value = {
    plate: step.id,
    title: `${activeCase.value.title} — ${step.title}`,
    caption: step.caption,
  }
  await nextTick()
  if (zoomDialog.value && !zoomDialog.value.open) {
    zoomDialog.value.showModal()
  }
}

async function closeZoom() {
  await closeDialogWithMotion(zoomDialog.value)
  zoomedItem.value = null
}

function onZoomBackdropClick(event: MouseEvent) {
  if (event.target === zoomDialog.value) closeZoom()
}

function updateReducedMotion() {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
  motionQuery ||= window.matchMedia('(prefers-reduced-motion: reduce)')
  systemReducedMotion.value = motionQuery.matches
}

watch([isPaused, activeCaseId], () => {
  restartTimer()
})

onMounted(() => {
  updateReducedMotion()
  motionQuery?.addEventListener('change', updateReducedMotion)
  if (motionRestricted.value) userPaused.value = true
  restartTimer()
})

onBeforeUnmount(() => {
  if (autoplayTimer) clearInterval(autoplayTimer)
  motionQuery?.removeEventListener('change', updateReducedMotion)
})
</script>

<template>
  <div class="case-editorial" :class="{ 'is-paused': isPaused }">
    <!-- Top Bar: Gemini Underline Case Tabs + Display Mode Pill Controls -->
    <div class="case-bar">
      <div class="case-underline-tabs" role="tablist" :aria-label="bi('选择课程案例', 'Select course case')">
        <button
          v-for="item in cases"
          :key="item.id"
          type="button"
          role="tab"
          class="case-tab-btn"
          :class="{ 'is-active': activeCaseId === item.id }"
          :aria-selected="activeCaseId === item.id"
          @click="selectCase(item.id)"
        >
          {{ item.shortLabel }}
        </button>
      </div>

      <div class="case-controls">
        <div
          class="case-mode-pill"
          :class="{ 'is-static': viewMode === 'static' }"
          role="group"
          :aria-label="bi('展示方式', 'Display mode')"
        >
          <span class="case-mode-slider" aria-hidden="true" />
          <button
            type="button"
            :aria-pressed="viewMode === 'animated'"
            @click="viewMode = 'animated'"
          >
            {{ t('home.cases.modeAnimated') }}
          </button>
          <button
            type="button"
            :aria-pressed="viewMode === 'static'"
            @click="viewMode = 'static'"
          >
            {{ t('home.cases.modeStatic') }}
          </button>
        </div>

        <button
          v-if="viewMode === 'animated'"
          type="button"
          class="case-pause-pill"
          :aria-pressed="isPaused"
          :disabled="motionRestricted"
          @click="togglePause"
        >
          <svg v-if="isPaused" viewBox="0 0 24 24" aria-hidden="true">
            <polygon points="7,5 19,12 7,19" fill="currentColor" />
          </svg>
          <svg v-else viewBox="0 0 24 24" aria-hidden="true">
            <rect x="6.5" y="5" width="3.8" height="14" rx="1.2" fill="currentColor" />
            <rect x="13.7" y="5" width="3.8" height="14" rx="1.2" fill="currentColor" />
          </svg>
          <span>{{ isPaused ? t('home.cases.play') : t('home.cases.pause') }}</span>
        </button>
      </div>
    </div>

    <!-- Course Assignment, Deliverables & Direct Workbench Entry -->
    <div class="case-summary-band">
      <div class="case-summary-head">
        <div class="case-title-block">
          <h3>{{ activeCase.title }}</h3>
          <p class="case-task-line">
            <span class="case-meta-key">{{ t('home.cases.courseTaskLabel') }}</span>
            <span>{{ activeCase.courseTask }}</span>
          </p>
        </div>

        <RouterLink class="case-launch-pill" :to="entryLinkFor(activeCase)">
          <span>{{ activeCase.ctaLabel }}</span>
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M3.5 8h9M8.75 4.25 12.5 8l-3.75 3.75" />
          </svg>
        </RouterLink>
      </div>

      <div class="case-deliverables-row">
        <span class="case-meta-key">{{ t('home.cases.artifactsLabel') }}</span>
        <div class="case-chips">
          <span v-for="file in activeCase.deliverables" :key="file" class="case-mono-chip">
            {{ file }}
          </span>
        </div>
      </div>
    </div>

    <!-- Mode A: Animated Editorial Walkthrough -->
    <div v-if="viewMode === 'animated'" class="case-walkthrough">
      <!-- Left: Vertical Interactive Step Rail -->
      <div class="case-rail">
        <div class="case-step-list" role="tablist" :aria-label="bi('案例步骤', 'Case steps')">
          <div
            v-for="(step, idx) in activeCase.steps"
            :key="step.id"
            class="case-step-row"
            :class="{ 'is-active': activeStepIndex === idx }"
          >
            <button
              type="button"
              role="tab"
              class="case-step-trigger"
              :aria-selected="activeStepIndex === idx"
              @click="selectStep(idx)"
            >
              <span class="case-step-num">0{{ idx + 1 }}</span>
              <span class="case-step-title-col">
                <span class="case-step-title">{{ step.title }}</span>
                <span class="case-step-tag">{{ step.tag }}</span>
              </span>
            </button>

            <!-- Active Step Detail Expansion -->
            <div v-if="activeStepIndex === idx" class="case-step-detail">
              <p class="case-step-desc">{{ step.summary }}</p>

              <!-- Precision Miniature Telemetry Schematic (Pauses Cleanly) -->
              <div class="case-mini-telemetry" aria-hidden="true">
                <svg v-if="activeCaseId === 'data-plot'" viewBox="0 0 340 52" fill="none">
                  <line x1="28" y1="22" x2="312" y2="22" class="tele-track" />
                  <line x1="28" y1="22" x2="312" y2="22" class="tele-pulse" />
                  <g v-for="(nodeX, i) in [32, 170, 308]" :key="nodeX">
                    <circle
                      :cx="nodeX"
                      cy="22"
                      r="8"
                      :class="['tele-node', { 'is-now': activeStepIndex === i }]"
                    />
                  </g>
                  <text x="32" y="46" text-anchor="middle" class="tele-label">ECSV</text>
                  <text x="170" y="46" text-anchor="middle" class="tele-label">R² = 0.9951</text>
                  <text x="308" y="46" text-anchor="middle" class="tele-label">300 DPI</text>
                </svg>
                <svg v-else viewBox="0 0 340 52" fill="none">
                  <g transform="translate(46 26)">
                    <ellipse rx="34" ry="18" class="tele-orbit-ring" />
                    <circle r="7" class="tele-orbit-inner" />
                    <circle cx="2.5" cy="0" r="2" class="tele-star-a" />
                    <g class="tele-orbit-spin">
                      <circle cx="34" cy="0" r="2.6" class="tele-star-c" />
                    </g>
                  </g>
                  <polyline
                    points="116,33 146,24 176,29 206,18 236,23 266,14 316,18"
                    class="tele-energy-line"
                  />
                  <text x="116" y="47" class="tele-label">t = 5.2 yr · PeTar</text>
                  <text x="234" y="47" class="tele-label">|ΔE/E₀| 1.2e-13</text>
                </svg>
              </div>

              <dl class="case-metrics">
                <div v-for="m in step.metrics" :key="m.label" class="case-metric">
                  <dt>{{ m.label }}</dt>
                  <dd>{{ m.value }}</dd>
                </div>
              </dl>
            </div>

            <!-- Synced Progress Hairline Along Active Step Bottom -->
            <div v-if="activeStepIndex === idx" class="case-step-progress" aria-hidden="true">
              <span :key="`${activeCaseId}-${idx}`" class="case-step-progress-bar" />
            </div>
          </div>
        </div>

        <div class="case-rail-foot">
          <span class="case-status-whisper">
            <i class="case-status-dot" :class="{ 'is-live': !isPaused }" aria-hidden="true" />
            {{ isPaused ? t('home.cases.pausedBadge') : t('home.cases.playingBadge') }}
            · {{ t('home.cases.stepLabel', { n: activeStepIndex + 1 }) }} / 3
          </span>
          <div class="case-step-arrows">
            <button type="button" class="case-arrow-btn" :aria-label="t('home.cases.prevStep')" @click="selectStep(activeStepIndex - 1)">
              ←
            </button>
            <button type="button" class="case-arrow-btn" :aria-label="t('home.cases.nextStep')" @click="selectStep(activeStepIndex + 1)">
              →
            </button>
          </div>
        </div>
      </div>

      <!-- Right: Luminous Vector Scientific Plate Stage -->
      <div class="case-visual-col">
        <div class="case-visual-frame">
          <div class="case-plate-stage">
            <Transition name="case-dissolve">
              <div :key="`${activeCaseId}-${activeStep.id}`" class="case-plate-layer">
                <HomeScientificPlate :plate="activeStep.id" :paused="isPaused" />
              </div>
            </Transition>
          </div>

          <!-- Floating Translucent Controls (Gemini Style) -->
          <div class="case-float-controls">
            <button
              type="button"
              class="case-circle-btn"
              :aria-pressed="isPaused"
              :disabled="motionRestricted"
              :aria-label="isPaused ? t('home.cases.play') : t('home.cases.pause')"
              :title="isPaused ? t('home.cases.play') : t('home.cases.pause')"
              @click="togglePause"
            >
              <svg v-if="isPaused" viewBox="0 0 24 24" aria-hidden="true">
                <polygon points="8,5.5 19,12 8,18.5" fill="currentColor" />
              </svg>
              <svg v-else viewBox="0 0 24 24" aria-hidden="true">
                <rect x="7" y="5.5" width="3.5" height="13" rx="1.2" fill="currentColor" />
                <rect x="13.5" y="5.5" width="3.5" height="13" rx="1.2" fill="currentColor" />
              </svg>
            </button>

            <button
              type="button"
              class="case-circle-btn"
              :aria-label="t('home.cases.zoomHint')"
              :title="t('home.cases.zoomHint')"
              @click="openZoom(activeStep)"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M14.5 5.5h4v4M9.5 18.5h-4v-4M18.5 5.5l-5 5M5.5 18.5l5-5" />
              </svg>
            </button>
          </div>
        </div>

        <p class="case-visual-caption">{{ activeStep.caption }}</p>
      </div>
    </div>

    <!-- Mode B: Unboxed Static Step-by-Step Overview (Zero Animation) -->
    <div v-else class="case-static-grid">
      <article v-for="(step, idx) in activeCase.steps" :key="step.id" class="case-static-col">
        <button
          type="button"
          class="case-static-media"
          :title="t('home.cases.zoomHint')"
          @click="openZoom(step)"
        >
          <HomeScientificPlate :plate="step.id" paused compact />
          <span class="case-static-zoom" aria-hidden="true">↗</span>
        </button>

        <div class="case-static-meta">
          <span class="case-step-num">0{{ idx + 1 }}</span>
          <span class="case-step-tag">{{ step.tag }}</span>
        </div>

        <h4>{{ step.title }}</h4>
        <p class="case-static-summary">{{ step.summary }}</p>

        <dl class="case-metrics is-compact">
          <div v-for="m in step.metrics" :key="m.label" class="case-metric">
            <dt>{{ m.label }}</dt>
            <dd>{{ m.value }}</dd>
          </div>
        </dl>

        <p class="case-static-caption">{{ step.caption }}</p>
      </article>
    </div>

    <!-- Native Modal Zoom Lightbox -->
    <dialog
      ref="zoomDialog"
      class="case-zoom-dialog"
      :aria-label="zoomedItem?.title || ''"
      @click="onZoomBackdropClick"
      @close="zoomedItem = null"
    >
      <header class="case-zoom-head">
        <strong>{{ zoomedItem?.title }}</strong>
        <button
          type="button"
          class="case-zoom-close"
          :aria-label="t('home.cases.closeZoom')"
          @click="closeZoom"
        >
          ×
        </button>
      </header>
      <div v-if="zoomedItem" class="case-zoom-body">
        <div class="case-zoom-plate">
          <HomeScientificPlate :plate="zoomedItem.plate" :paused="isPaused" />
        </div>
        <p class="case-zoom-caption">{{ zoomedItem.caption }}</p>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.case-editorial {
  --cs-ease: cubic-bezier(0.22, 1, 0.36, 1);
  border-radius: clamp(20px, 2.5vw, 28px);
  border: 1px solid var(--home-hairline, var(--line));
  background: var(--home-surface, var(--surface-subtle));
  padding: clamp(20px, 3.4vw, 42px);
  display: grid;
  gap: clamp(22px, 2.8vw, 32px);
}

/* Top Underline Tabs & Mode Controls */
.case-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  border-bottom: 1px solid var(--home-hairline, var(--line));
  padding-bottom: 14px;
}

.case-underline-tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  margin-bottom: -15px;
}

.case-tab-btn {
  position: relative;
  padding: 10px 16px 15px;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  color: var(--home-muted, var(--muted));
  font-size: 14px;
  font-weight: 540;
  white-space: nowrap;
  transition: color 200ms ease;
}

.case-tab-btn:hover:not(:disabled) {
  background: transparent;
  box-shadow: none;
  transform: none;
  color: var(--home-ink, var(--ink));
}

.case-tab-btn.is-active {
  color: var(--home-ink, var(--ink));
  font-weight: 600;
}

.case-tab-btn::after {
  content: '';
  position: absolute;
  left: 14px;
  right: 14px;
  bottom: 0;
  height: 2px;
  border-radius: 2px;
  background: var(--home-accent, var(--accent));
  transform: scaleX(0);
  transition: transform 300ms var(--cs-ease);
}

.case-tab-btn.is-active::after {
  transform: scaleX(1);
}

.case-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.case-mode-pill {
  position: relative;
  display: grid;
  grid-template-columns: 1fr 1fr;
  padding: 3px;
  border-radius: 999px;
  border: 1px solid var(--home-hairline, var(--line));
  background: var(--home-seg-bg, rgb(15 27 24 / 5%));
}

.case-mode-slider {
  position: absolute;
  top: 3px;
  bottom: 3px;
  left: 3px;
  width: calc(50% - 3px);
  border-radius: 999px;
  background: var(--home-seg-active, #fff);
  box-shadow: var(--home-seg-shadow, 0 1px 3px rgb(0 0 0 / 10%));
  transition: transform 280ms var(--cs-ease);
  pointer-events: none;
}

.case-mode-pill.is-static .case-mode-slider {
  transform: translateX(100%);
}

.case-mode-pill button {
  position: relative;
  z-index: 1;
  min-height: 28px;
  padding: 4px 12px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  box-shadow: none;
  color: var(--home-muted, var(--muted));
  font-size: 12px;
  font-weight: 540;
  white-space: nowrap;
}

.case-mode-pill button:hover:not(:disabled) {
  background: transparent;
  box-shadow: none;
  transform: none;
  color: var(--home-ink, var(--ink));
}

.case-mode-pill button[aria-pressed='true'] {
  color: var(--home-ink, var(--ink));
  font-weight: 600;
}

.case-pause-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  padding: 4px 13px;
  border-radius: 999px;
  border: 1px solid var(--home-hairline-strong, var(--line-strong));
  background: var(--home-glass-btn-bg, #fff);
  box-shadow: none;
  color: var(--home-ink, var(--ink));
  font-size: 12px;
  font-weight: 550;
  transition: background-color 180ms ease, border-color 180ms ease;
}

.case-pause-pill:hover:not(:disabled) {
  background: var(--home-glass-btn-hover, #fff);
  border-color: var(--home-accent, var(--accent));
  box-shadow: none;
  transform: none;
}

.case-pause-pill svg {
  width: 13px;
  height: 13px;
  flex: none;
}

/* Course Metadata Band */
.case-summary-band {
  display: grid;
  gap: 16px;
  padding-bottom: 22px;
  border-bottom: 1px solid var(--home-hairline, var(--line));
}

.case-summary-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
}

.case-title-block {
  display: grid;
  gap: 8px;
  max-width: 720px;
  min-width: 0;
}

.case-title-block h3 {
  margin: 0;
  font-family: var(--font-editorial);
  font-size: clamp(20px, 2.2vw, 26px);
  font-weight: 600;
  line-height: 1.28;
  letter-spacing: -0.02em;
  color: var(--home-ink, var(--ink));
}

.case-task-line {
  margin: 0;
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--home-ink-secondary, var(--muted));
}

.case-meta-key {
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--home-accent, var(--accent));
  white-space: nowrap;
}

.case-launch-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 40px;
  padding: 0 18px;
  border-radius: 999px;
  background: var(--home-cta-bg, var(--accent));
  color: var(--home-cta-ink, #fff);
  font-size: 13px;
  font-weight: 560;
  text-decoration: none;
  white-space: nowrap;
  flex: none;
  transition: transform 240ms var(--cs-ease), background-color 200ms ease;
}

.case-launch-pill svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform 240ms var(--cs-ease);
}

.case-launch-pill:hover {
  text-decoration: none;
  background: var(--home-cta-hover, var(--accent-hover));
  color: var(--home-cta-ink, #fff);
  transform: translateY(-1px);
}

.case-launch-pill:hover svg {
  transform: translateX(3px);
}

.case-deliverables-row {
  display: flex;
  align-items: center;
  gap: 10px 14px;
  flex-wrap: wrap;
}

.case-chips {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.case-mono-chip {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--home-hairline, var(--line));
  background: var(--home-canvas, #fff);
  color: var(--home-ink-secondary, var(--ink));
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.5;
}

/* Mode A: Animated Editorial Walkthrough */
.case-walkthrough {
  display: grid;
  grid-template-columns: minmax(0, 0.92fr) minmax(0, 1.08fr);
  gap: clamp(22px, 3.2vw, 40px);
  align-items: start;
}

.case-rail {
  display: grid;
  gap: 16px;
}

.case-step-list {
  display: grid;
}

.case-step-row {
  position: relative;
  border-bottom: 1px solid var(--home-hairline, var(--line));
  transition: background-color 220ms ease;
}

.case-step-row:first-child {
  border-top: 1px solid var(--home-hairline, var(--line));
}

.case-step-trigger {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 16px 6px;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  text-align: left;
  color: var(--home-muted, var(--muted));
  transition: color 200ms ease;
}

.case-step-trigger:hover:not(:disabled) {
  background: transparent;
  box-shadow: none;
  transform: none;
  color: var(--home-ink, var(--ink));
}

.case-step-row.is-active .case-step-trigger {
  color: var(--home-ink, var(--ink));
}

.case-step-num {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--home-muted, var(--muted));
  transition: color 200ms ease;
}

.case-step-row.is-active .case-step-num {
  color: var(--home-accent, var(--accent));
}

.case-step-title-col {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  flex: 1;
  min-width: 0;
}

.case-step-title {
  font-size: 15.5px;
  font-weight: 600;
  line-height: 1.35;
}

.case-step-tag {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--home-muted, var(--muted));
  flex: none;
}

.case-step-detail {
  padding: 0 6px 18px 34px;
  display: grid;
  gap: 14px;
  animation: detail-fade 320ms var(--cs-ease);
}

.case-step-desc {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.72;
  color: var(--home-ink-secondary, var(--muted));
}

/* Precision Miniature Telemetry Schematic */
.case-mini-telemetry {
  padding: 8px 10px;
  border-radius: 12px;
  background: var(--home-canvas, #fff);
  border: 1px solid var(--home-hairline, var(--line));
}

.case-mini-telemetry svg {
  width: 100%;
  height: 50px;
  display: block;
}

.tele-track {
  stroke: var(--home-hairline-strong, var(--line-strong));
  stroke-width: 1.5;
}

.tele-pulse {
  stroke: var(--home-accent, var(--accent));
  stroke-width: 2;
  stroke-dasharray: 10 10;
  animation: tele-dash 2s linear infinite;
}

.tele-node {
  fill: var(--home-canvas, #fff);
  stroke: var(--home-hairline-strong, var(--line-strong));
  stroke-width: 1.8;
  transition: fill 260ms ease, stroke 260ms ease;
}

.tele-node.is-now {
  fill: var(--home-accent, var(--accent));
  stroke: var(--home-accent, var(--accent));
}

.tele-label {
  fill: var(--home-muted, var(--muted));
  font-family: var(--font-mono);
  font-size: 9.5px;
}

.tele-orbit-ring {
  stroke: var(--home-hairline-strong, var(--line-strong));
  stroke-width: 1.2;
  stroke-dasharray: 3 4;
}

.tele-orbit-inner {
  stroke: var(--home-accent, var(--accent));
  stroke-width: 1.4;
}

.tele-star-a {
  fill: var(--home-accent, var(--accent));
}

.tele-star-c {
  fill: var(--home-plum, var(--brand-institute, var(--accent)));
}

.tele-orbit-spin {
  transform-origin: 0 0;
  animation: tele-orbit 6.4s linear infinite;
}

.tele-energy-line {
  stroke: var(--home-accent, var(--accent));
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-dasharray: 240;
  animation: tele-draw 3.8s ease-in-out infinite alternate;
}

.case-editorial.is-paused .tele-pulse,
.case-editorial.is-paused .tele-orbit-spin,
.case-editorial.is-paused .tele-energy-line,
.case-editorial.is-paused .case-step-progress-bar {
  animation-play-state: paused;
}

.case-metrics {
  margin: 0;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.case-metric {
  display: grid;
  gap: 3px;
}

.case-metric dt {
  padding: 0;
  border: 0;
  font-size: 11px;
  color: var(--home-muted, var(--muted));
}

.case-metric dd {
  margin: 0;
  padding: 0;
  border: 0;
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-weight: 600;
  color: var(--home-ink, var(--ink));
  font-variant-numeric: tabular-nums;
}

/* Synced Linear Progress Hairline */
.case-step-progress {
  position: absolute;
  inset-inline: 0;
  bottom: -1px;
  height: 2px;
  background: transparent;
  overflow: hidden;
}

.case-step-progress-bar {
  display: block;
  width: 100%;
  height: 100%;
  transform-origin: left center;
  background: linear-gradient(90deg, var(--home-accent, var(--accent)), var(--home-plum, var(--accent)));
  animation: step-fill 5400ms linear forwards;
}

.case-rail-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.case-status-whisper {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--home-muted, var(--muted));
  font-variant-numeric: tabular-nums;
}

.case-status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--home-muted, var(--muted));
}

.case-status-dot.is-live {
  background: var(--home-accent, var(--accent));
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--home-accent, var(--accent)) 22%, transparent);
}

.case-step-arrows {
  display: inline-flex;
  gap: 6px;
}

.case-arrow-btn {
  width: 34px;
  height: 34px;
  min-height: 34px;
  padding: 0;
  border-radius: 999px;
  border: 1px solid var(--home-hairline-strong, var(--line-strong));
  background: var(--home-canvas, #fff);
  box-shadow: none;
  color: var(--home-ink, var(--ink));
  font-size: 14px;
  display: inline-grid;
  place-items: center;
  transition: border-color 180ms ease, background-color 180ms ease;
}

.case-arrow-btn:hover:not(:disabled) {
  border-color: var(--home-accent, var(--accent));
  background: var(--home-canvas, #fff);
  box-shadow: none;
  transform: none;
}

/* Right: Luminous Studio Visual Stage (Full Crisp Output, Zero Flash Crossfade) */
.case-visual-col {
  display: grid;
  gap: 12px;
}

.case-visual-frame {
  position: relative;
  border-radius: 20px;
  overflow: hidden;
  border: 1px solid var(--home-hairline, var(--line));
  background: var(--home-canvas, #fff);
  box-shadow: 0 18px 46px -22px rgb(12 30 24 / 14%);
  height: clamp(320px, 38vw, 410px);
}

.case-plate-stage {
  position: relative;
  width: 100%;
  height: 100%;
}

.case-plate-layer {
  position: absolute;
  inset: 0;
  display: flex;
}

.case-plate-layer :deep(.plate-surface) {
  border: 0;
  border-radius: 0;
}

.case-float-controls {
  position: absolute;
  right: 14px;
  bottom: 14px;
  z-index: 3;
  display: flex;
  align-items: center;
  gap: 8px;
}

.case-circle-btn {
  width: 36px;
  height: 36px;
  min-height: 36px;
  padding: 0;
  border-radius: 999px;
  border: 1px solid rgb(255 255 255 / 22%);
  background: rgb(11 20 18 / 68%);
  -webkit-backdrop-filter: blur(14px);
  backdrop-filter: blur(14px);
  box-shadow: 0 6px 18px rgb(0 0 0 / 24%);
  color: #ffffff;
  display: inline-grid;
  place-items: center;
  transition: transform 200ms var(--cs-ease), background-color 180ms ease;
}

.case-circle-btn:hover:not(:disabled) {
  background: rgb(11 20 18 / 88%);
  border-color: rgb(255 255 255 / 38%);
  box-shadow: 0 8px 22px rgb(0 0 0 / 32%);
  transform: scale(1.06);
}

.case-circle-btn svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.case-visual-caption {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--home-muted, var(--muted));
}

/* Simultaneous Optical Crossfade (Zero Blank Flash) */
.case-dissolve-enter-active,
.case-dissolve-leave-active {
  transition: opacity 380ms var(--cs-ease), transform 440ms var(--cs-ease), filter 360ms ease;
}

.case-dissolve-enter-from {
  opacity: 0;
  transform: scale(0.986) translateY(5px);
  filter: blur(2.5px);
}

.case-dissolve-leave-to {
  opacity: 0;
  transform: scale(0.992);
  filter: blur(2px);
}

/* Mode B: Static Step-by-Step Unboxed 3-Column Grid */
.case-static-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: clamp(20px, 2.8vw, 32px);
}

.case-static-col {
  display: grid;
  gap: 10px;
  align-content: start;
}

.case-static-media {
  position: relative;
  width: 100%;
  height: 248px;
  padding: 0;
  border-radius: 16px;
  overflow: hidden;
  border: 1px solid var(--home-hairline, var(--line));
  background: transparent;
  box-shadow: none;
  margin-bottom: 4px;
  text-align: left;
  transition: border-color 220ms ease, transform 260ms var(--cs-ease);
}

.case-static-media:hover:not(:disabled) {
  box-shadow: 0 12px 28px -14px rgb(12 30 24 / 18%);
  transform: translateY(-2px);
  border-color: var(--home-hairline-strong, var(--line-strong));
  background: transparent;
}

.case-static-media :deep(.plate-surface) {
  border: 0;
  border-radius: 0;
}

.case-static-zoom {
  position: absolute;
  right: 10px;
  bottom: 10px;
  width: 26px;
  height: 26px;
  border-radius: 999px;
  background: rgb(11 20 18 / 64%);
  color: #ffffff;
  font-size: 12px;
  display: grid;
  place-items: center;
  -webkit-backdrop-filter: blur(10px);
  backdrop-filter: blur(10px);
}

.case-static-meta {
  display: flex;
  align-items: center;
  gap: 10px;
}

.case-static-col h4 {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  line-height: 1.35;
  color: var(--home-ink, var(--ink));
}

.case-static-summary {
  margin: 0;
  font-size: 13px;
  line-height: 1.68;
  color: var(--home-ink-secondary, var(--muted));
}

.case-metrics.is-compact {
  padding-top: 10px;
  border-top: 1px solid var(--home-hairline, var(--line));
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.case-metrics.is-compact dd {
  font-size: 11.5px;
}

.case-static-caption {
  margin: 2px 0 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--home-muted, var(--muted));
}

/* Native Modal Zoom Lightbox */
.case-zoom-dialog {
  width: min(94vw, 1080px);
  max-width: 1080px;
  padding: 0;
  border-radius: 22px;
  border: 1px solid var(--home-hairline-strong, var(--line-strong));
  background: var(--home-canvas, var(--surface-card));
  color: var(--home-ink, var(--ink));
  box-shadow: 0 32px 90px -16px rgb(0 0 0 / 45%);
  overflow: hidden;
}

.case-zoom-dialog::backdrop {
  background: rgb(8 14 16 / 68%);
  -webkit-backdrop-filter: blur(12px);
  backdrop-filter: blur(12px);
}

.case-zoom-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 16px 20px;
  border-bottom: 1px solid var(--home-hairline, var(--line));
}

.case-zoom-head strong {
  font-size: 14px;
  font-weight: 600;
}

.case-zoom-close {
  width: 32px;
  height: 32px;
  min-height: 32px;
  padding: 0;
  border-radius: 999px;
  border: 1px solid var(--home-hairline-strong, var(--line-strong));
  background: transparent;
  box-shadow: none;
  color: var(--home-ink, var(--ink));
  font-size: 18px;
  line-height: 1;
  display: inline-grid;
  place-items: center;
}

.case-zoom-close:hover:not(:disabled) {
  background: var(--home-seg-bg, var(--soft));
  box-shadow: none;
  transform: none;
}

.case-zoom-body {
  padding: 18px 20px 22px;
  display: grid;
  gap: 12px;
}

.case-zoom-plate {
  width: 100%;
  height: min(66dvh, 480px);
}

.case-zoom-caption {
  margin: 0;
  font-size: 13px;
  color: var(--home-muted, var(--muted));
  text-align: center;
}

/* Animations */
@keyframes detail-fade {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: translateY(0); }
}

@keyframes step-fill {
  from { transform: scaleX(0); }
  to { transform: scaleX(1); }
}

@keyframes tele-dash {
  to { stroke-dashoffset: -40; }
}

@keyframes tele-orbit {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

@keyframes tele-draw {
  from { stroke-dashoffset: 180; }
  to { stroke-dashoffset: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .tele-pulse,
  .tele-orbit-spin,
  .tele-energy-line,
  .case-step-progress-bar,
  .case-step-detail {
    animation: none !important;
  }
}

/* Responsive */
@media (max-width: 980px) {
  .case-walkthrough {
    grid-template-columns: minmax(0, 1fr);
  }

  .case-visual-col {
    order: -1;
  }

  .case-static-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 28px;
  }
}

@media (max-width: 640px) {
  .case-editorial {
    padding: 18px;
    border-radius: 20px;
  }

  .case-underline-tabs {
    width: 100%;
    margin-bottom: -15px;
    overflow-x: auto;
  }

  .case-tab-btn {
    padding: 8px 10px 13px;
    font-size: 13px;
  }

  .case-step-detail {
    padding-left: 0;
  }

  .case-metrics,
  .case-metrics.is-compact {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .case-launch-pill {
    width: 100%;
    justify-content: center;
  }
}
</style>
