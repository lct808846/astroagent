<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import BrandMark from '../components/BrandMark.vue'
import HomeCaseShowcase from '../components/HomeCaseShowcase.vue'
import HomeMotionVisual from '../components/HomeMotionVisual.vue'
import HomeScientificPlate, { type ScientificPlateId } from '../components/HomeScientificPlate.vue'
import { BRAND } from '../i18n/brand'
import { identityUser } from '../identity-state'
import { useAppearance } from '../stores/appearance'
import { useI18n } from '../stores/locale'

const { locale, isEn, t, bi, setLocale } = useI18n()
const appearance = useAppearance()

type PreviewTab = 'plot' | 'table' | 'nbody' | 'paper'
const activePreview = ref<PreviewTab>('plot')
const showRadio = ref(false)
const stagePaused = ref(false)
const stageHover = ref(false)
const scrolled = ref(false)
const scrollProgress = ref(0)
const heroParallaxX = ref(0)
const heroParallaxY = ref(0)
let heroParallaxRaf = 0
let heroParallaxTargetX = 0
let heroParallaxTargetY = 0
const mobileMenuOpen = ref(false)
const systemReducedMotion = ref(false)
const homeRoot = ref<HTMLElement | null>(null)
const sectionIds = ['overview', 'cases', 'scenarios', 'about'] as const
type SectionHref = `#${(typeof sectionIds)[number]}`
const activeSection = ref<SectionHref>('#overview')

let motionQuery: MediaQueryList | null = null
let stageTimer: ReturnType<typeof setInterval> | null = null
let revealObserver: IntersectionObserver | null = null
let navLockUntil = 0
const pendingReplayTimers = new Map<string, number>()

const instituteName = computed(() => isEn.value ? BRAND.institute.enName : BRAND.institute.zhName)
interface InstituteStats {
  asOf: string
  papers: number
  nationalGrants: number
  awards: number
  jointProjects: number
}

const instituteStats = ref<InstituteStats>({
  asOf: '2026-08',
  papers: 103,
  nationalGrants: 10,
  awards: 4,
  jointProjects: 2,
})

const instituteResults = computed(() => [
  { label: 'papers', count: instituteStats.value.papers },
  { label: 'nationalGrants', count: instituteStats.value.nationalGrants },
  { label: 'awards', count: instituteStats.value.awards },
  { label: 'jointProjects', count: instituteStats.value.jointProjects },
])

const instituteStatsDate = computed(() => {
  const [year, month] = instituteStats.value.asOf.split('-')

  return bi(
    `截至 ${year} 年 ${Number(month)} 月`,
    `As of ${year}-${month}`,
  )
})

let instituteStatsTimer: number | undefined
let instituteStatsRequest: AbortController | undefined

function validInstituteStats(value: unknown): value is InstituteStats {
  if (!value || typeof value !== 'object') return false

  const data = value as Record<string, unknown>

  if (
    typeof data.asOf !== 'string' ||
    !/^\d{4}-(0[1-9]|1[0-2])$/.test(data.asOf)
  ) return false

  return [
    'papers',
    'nationalGrants',
    'awards',
    'jointProjects',
  ].every(key => {
    const n = data[key]

    return typeof n === 'number' &&
      Number.isSafeInteger(n) &&
      n >= 0 &&
      n <= 1000000
  })
}

async function refreshInstituteStats() {
  if (document.hidden) return

  instituteStatsRequest?.abort()

  const request = new AbortController()

  instituteStatsRequest = request

  const timeout = window.setTimeout(
    () => request.abort(),
    10000,
  )

  try {
    const response = await fetch(
      '/home-deep-space/institute-stats.json',
      {
        cache: 'no-store',
        signal: request.signal,
      },
    )

    if (!response.ok) return

    const data: unknown = await response.json()

    if (!validInstituteStats(data)) return

    if (data.asOf < instituteStats.value.asOf) return

    const now = new Date()
    const currentMonth =
      `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`

    if (data.asOf > currentMonth) return

    if (request.signal.aborted) return

    instituteStats.value = {
      asOf: data.asOf,
      papers: data.papers,
      nationalGrants: data.nationalGrants,
      awards: data.awards,
      jointProjects: data.jointProjects,
    }
  } catch {
    // Preserve the last valid snapshot on network or parsing failure.
  } finally {
    window.clearTimeout(timeout)
  }
}

function onInstituteVisibility() {
  if (!document.hidden) void refreshInstituteStats()
}

onMounted(() => {
  void refreshInstituteStats()

  instituteStatsTimer = window.setInterval(
    () => void refreshInstituteStats(),
    5 * 60 * 1000,
  )

  document.addEventListener(
    'visibilitychange',
    onInstituteVisibility,
  )
})

onBeforeUnmount(() => {
  if (instituteStatsTimer !== undefined) {
    window.clearInterval(instituteStatsTimer)
  }

  instituteStatsRequest?.abort()

  document.removeEventListener(
    'visibilitychange',
    onInstituteVisibility,
  )
})

const instituteTopics: ReadonlyArray<{ id: string; sourceUrl?: string }> = [
  { id: 'research', sourceUrl: 'https://www.dali.edu.cn/twy/kxyj/kytd/832dca65a1354de9b509fcd85b8cca1d.htm' },
  { id: 'facilities', sourceUrl: 'https://www.dali.edu.cn/twy/kxyj/kypt/index.htm' },
  { id: 'education', sourceUrl: 'https://www.dali.edu.cn/twy/rcpy/yjs/index.htm' },
  { id: 'collaboration', sourceUrl: 'https://www.dali.edu.cn/twy/xshd/f5ba70b849b8421d9513c330382cc995.htm' },
  { id: 'culture', sourceUrl: BRAND.institute.profileUrl },
  { id: 'location', sourceUrl: 'mailto:iai@dali.edu.cn' },
]
const instituteLayer = ref<'sky' | 'data' | 'agent'>('sky')

const instituteLabObject = 'M42 / ORION NEBULA'

const instituteLayers = computed(() => [
  {
    id: 'sky' as const,
    index: '01',
    title: bi('天文观测', 'Observation'),
    heading: bi('从星光中获取信息', 'Reading the light'),
    desc: bi(
      '从天区与观测图像出发，关联星表中的位置、星等和测光信息。',
      'Connect sky regions and observations with catalog positions, magnitudes and photometry.',
    ),
  },
  {
    id: 'data' as const,
    index: '02',
    title: bi('大数据分析', 'Data Science'),
    heading: bi('从海量数据中提取规律', 'Finding patterns'),
    desc: bi(
      '根据研究问题筛选样本，进行交叉匹配、统计分析与科研绘图。',
      'Filter samples, cross-match catalogs, analyze distributions and create scientific plots.',
    ),
  },
  {
    id: 'agent' as const,
    index: '03',
    title: bi('科研智能体', 'Research Agent'),
    heading: bi('让智能体协助科研工作', 'Assisted research'),
    desc: bi(
      '将数据检索、分析计算和图表生成组织为可追溯的工作流程，由研究者核查结果。',
      'Organize retrieval, analysis and plotting into traceable workflows for researcher review.',
    ),
  },
])

const activeInstituteLayer = computed(() =>
  instituteLayers.value.find(
    item => item.id === instituteLayer.value,
  ) ?? instituteLayers.value[0]!,
)

const motionRestricted = computed(() => appearance.reducedMotion || systemReducedMotion.value)
const stageVisible = ref(true)
const pageVisible = ref(true)
const heroVisible = ref(true)
const heroMedia = ref<HTMLVideoElement | null>(null)
const heroMediaSource = ref('')
const heroMediaReady = ref(false)
const heroPosterReady = ref(false)
let heroObserver: IntersectionObserver | undefined
let stageObserver: IntersectionObserver | undefined
let heroFrameRequest: number | undefined
let heroFrameVideo: HTMLVideoElement | undefined
let heroPaintRaf = 0

function cancelHeroFrame() {
  if (heroFrameRequest !== undefined) {
    heroFrameVideo?.cancelVideoFrameCallback?.(heroFrameRequest)
    heroFrameRequest = undefined
  }
  heroFrameVideo = undefined
  if (heroPaintRaf) cancelAnimationFrame(heroPaintRaf)
  heroPaintRaf = 0
}

function hideHeroMedia() {
  cancelHeroFrame()
  heroMediaReady.value = false
}

function waitForHeroMedia() {
  // Native loop playback briefly enters waiting as it seeks to frame zero.
  // Keep the previously presented picture instead of revealing the poster again.
  // Initial buffering still keeps the video hidden until a real frame arrives.
  if (!heroMediaReady.value) cancelHeroFrame()
}

function revealHeroMedia() {
  const video = heroMedia.value
  if (!video || motionRestricted.value || heroMediaReady.value) return
  cancelHeroFrame()
  const presented = () => {
    heroFrameRequest = undefined
    heroFrameVideo = undefined
    heroPaintRaf = 0
    if (heroMedia.value === video && !motionRestricted.value && video.readyState >= 2 && video.videoWidth > 0) {
      heroMediaReady.value = true
    }
  }
  // A playing event can precede the first composited frame. Keep the real
  // still image on screen until a video frame has actually been presented.
  if (typeof video.requestVideoFrameCallback === 'function') {
    heroFrameVideo = video
    heroFrameRequest = video.requestVideoFrameCallback(presented)
  } else {
    heroPaintRaf = requestAnimationFrame(() => {
      heroPaintRaf = requestAnimationFrame(presented)
    })
  }
}

async function revealHeroPoster(event: Event) {
  const image = event.currentTarget as HTMLImageElement
  const currentSource = image.currentSrc
  try {
    if (typeof image.decode === 'function') await image.decode()
    if (image.isConnected && image.currentSrc === currentSource && image.complete && image.naturalWidth > 0) {
      heroPosterReady.value = true
    }
  } catch {
    heroPosterReady.value = false
  }
}

function selectHeroMedia() {
  const width = window.innerWidth
  const physicalWidth = width * window.devicePixelRatio
  const quality = width <= 720 ? '720' : physicalWidth >= 2560 ? '4k' : '1080'
  heroMediaSource.value = `/home-deep-space/m45-motion-${quality}.mp4?v=2`
}

watch([heroMedia, heroVisible, pageVisible, motionRestricted], () => {
  const video = heroMedia.value
  if (!video || motionRestricted.value) {
    hideHeroMedia()
    return
  }
  if (!heroVisible.value || !pageVisible.value) {
    video.pause()
    return
  }
  video.muted = true
  void video.play().catch(() => {
    // Autoplay may be blocked by browser preferences. Keep the poster visible.
    hideHeroMedia()
  })
}, { flush: 'post' })
function updateVisibility() {
  pageVisible.value = !document.hidden
}
const effectiveStagePaused = computed(() => !stageVisible.value || !pageVisible.value || stagePaused.value || stageHover.value || motionRestricted.value)

watch(locale, (_next, _previous, onCleanup) => {
  if (motionRestricted.value || !homeRoot.value) return

  // Animate copy in place: keep the nav, selected demo and scroll position intact.
  const targets = homeRoot.value.querySelectorAll<HTMLElement>(
    '.home-hero-inner > *, .home-section-head, .home-stage-head',
  )
  const animations: Animation[] = []
  for (const target of targets) {
    const rect = target.getBoundingClientRect()
    if (rect.bottom <= 0 || rect.top >= window.innerHeight) continue
    animations.push(target.animate(
      [{ opacity: 0.35, translate: '0 5px' }, { opacity: 1, translate: '0 0' }],
      { duration: 300, delay: Math.min(animations.length, 4) * 18, easing: 'cubic-bezier(0.22, 1, 0.36, 1)', fill: 'backwards' },
    ))
  }
  onCleanup(() => animations.forEach(animation => animation.cancel()))
}, { flush: 'post' })

const workbenchEntry = computed(() =>
  identityUser.value ? '/workbench' : { path: '/login', query: { next: '/workbench' } },
)

const navLinks = computed(() => [
  { href: '#overview', label: t('home.nav.overview') },
  { href: '#cases', label: t('home.nav.cases') },
  { href: '#scenarios', label: t('home.nav.scenarios') },
  { href: '#about', label: t('home.nav.about') },
])

const heroPillars = computed(() => [
  t('home.hero.pillarDatabase'),
  t('home.hero.pillarAgent'),
  t('home.hero.pillarPapers'),
])

const previewSlides = computed(() => [
  {
    id: 'plot' as const,
    plate: 'plot' as ScientificPlateId,
    label: t('home.preview.tabPlot'),
    metric: '300 DPI · PNG / PDF / ZIP',
    heading: bi('自主筛选数据，在线生成科研图表', 'Filter Data and Plot Online'),
    desc: bi(
      '从已有数据集或导入的星表中选择研究样本，自定义筛选条件和绘图字段，在线生成科研图表，并导出图片、PDF 与绘图脚本。',
      'Choose a sample from a saved dataset or imported catalog. Define filters and plotting fields, create plots online, and export images, PDFs and plotting scripts.',
    ),
    specs: [
      { label: bi('数据来源', 'Input'), value: 'FITS · VOTable · CSV' },
      { label: bi('数据处理', 'Analysis'), value: bi('筛选与拟合', 'Filter and fit') },
      { label: bi('图表导出', 'Export'), value: 'PNG · PDF' },
    ],
  },
  {
    id: 'table' as const,
    plate: 'stats' as ScientificPlateId,
    label: t('home.preview.tabTable'),
    metric: 'R² = 0.9951 · 64-bit ID',
    heading: bi('确定性星表曲线拟合与口径溯源', 'Deterministic Catalog Regression & Provenance'),
    desc: bi(
      '使用服务端 Astropy / SciPy 确定性算子完成多波段测光线性回归，保留 64 位 source_id 精度、ICRS 坐标历元及未校正消光提示。',
      'Server-side Astropy / SciPy operators compute deterministic multi-band regression while preserving 64-bit source_id precision, ICRS frames, and extinction caveats.',
    ),
    specs: [
      { label: bi('决定系数', 'R²'), value: '0.9951' },
      { label: bi('斜率误差', 'Slope'), value: '0.7543 ± 0.0137' },
      { label: 'RMSE / dof', value: '0.1011 / 15' },
    ],
  },
  {
    id: 'nbody' as const,
    plate: 'diagnose' as ScientificPlateId,
    label: t('home.preview.tabNbody'),
    metric: bi('诊断流程', 'Diagnostics workflow'),
    heading: bi('NbodyCP 轨道与能量守恒诊断', 'NbodyCP Orbit & Energy Diagnostics'),
    desc: bi(
      '以层级三星为例，了解 NbodyCP 的工作流程：核对质量、位置与速度，查看轨道演化，再用相对能量偏差检查数值稳定性。此处使用样例数据，非在线 NbodyCP 计算。',
      'Walk through the NbodyCP workflow for a hierarchical triple: review masses, positions, and velocities, inspect orbital evolution, then check numerical stability using relative energy drift. This uses sample data, not a live NbodyCP run.',
    ),
    specs: [
      { label: bi('参考引擎', 'Reference engine'), value: 'NbodyCP' },
      { label: bi('示例系统', 'Sample system'), value: bi('层级三星', 'Hierarchical triple') },
      { label: bi('诊断指标', 'Diagnostic'), value: '|ΔE/E₀|' },
    ],
  },
  {
    id: 'paper' as const,
    plate: 'paper' as ScientificPlateId,
    label: t('home.preview.tabPaper'),
    metric: 'Yjs · A&A · XeLaTeX',
    heading: bi('LaTeX 多人协同、导师批阅与隔离编译', 'Collaborative LaTeX, Advisor Review & Offline Compile'),
    desc: bi(
      '内置 A&A 期刊模板与中文 XeLaTeX 模板，支持 ZIP 项目导入、按账号私密邀请导师批注与修改建议、Yjs 实时合写及无网络沙箱 PDF 预览。',
      'Built-in A&A and Chinese XeLaTeX templates with ZIP import, private advisor comments and edit suggestions, Yjs real-time sync, and offline PDF preview.',
    ),
    specs: [
      { label: bi('协同同步', 'Sync'), value: 'Yjs · Auth WS' },
      { label: bi('编译隔离', 'Compiler'), value: 'XeLaTeX · --no-shell-escape' },
      { label: bi('审阅权限', 'Access'), value: bi('所有者 / 共写 / 审阅', 'Owner / Editor / Reviewer') },
    ],
  },
])

const currentPreviewIndex = computed(() =>
  Math.max(0, previewSlides.value.findIndex(item => item.id === activePreview.value)),
)

const currentPreview = computed(
  () => previewSlides.value[currentPreviewIndex.value] ?? previewSlides.value[0]!,
)

const telemetrySources = [
  'SIMBAD',
  'Gaia DR4',
  'CDS VizieR',
  'NASA ADS',
  'NbodyCP',
  'XeLaTeX · Yjs',
]

const scenarioCards = computed(() => [
  {
    id: 'catalog',
    tone: 'emerald',
    tag: t('home.scenarios.card1.tag'),
    title: t('home.scenarios.card1.title'),
    desc: t('home.scenarios.card1.desc'),
    meta: t('home.scenarios.card1.meta'),
  },
  {
    id: 'nbody',
    tone: 'violet',
    tag: t('home.scenarios.card2.tag'),
    title: t('home.scenarios.card2.title'),
    desc: t('home.scenarios.card2.desc'),
    meta: t('home.scenarios.card2.meta'),
  },
  {
    id: 'literature',
    tone: 'azure',
    tag: t('home.scenarios.card3.tag'),
    title: t('home.scenarios.card3.title'),
    desc: t('home.scenarios.card3.desc'),
    meta: t('home.scenarios.card3.meta'),
  },
  {
    id: 'papers',
    tone: 'amber',
    tag: t('home.scenarios.card4.tag'),
    title: t('home.scenarios.card4.title'),
    desc: t('home.scenarios.card4.desc'),
    meta: t('home.scenarios.card4.meta'),
  },
])

function onHeroPointerMove(event: PointerEvent) {
  if (motionRestricted.value || event.pointerType === 'touch') return
  const target = event.currentTarget as HTMLElement | null
  if (!target) return
  heroParallaxTargetX = event.clientX
  heroParallaxTargetY = event.clientY
  if (!heroParallaxRaf) {
    heroParallaxRaf = requestAnimationFrame(() => {
      heroParallaxRaf = 0
      if (motionRestricted.value) return
      const rect = target.getBoundingClientRect()
      if (rect.width <= 0 || rect.height <= 0) return
      const nx = (heroParallaxTargetX - rect.left) / rect.width - 0.5
      const ny = (heroParallaxTargetY - rect.top) / rect.height - 0.5
      heroParallaxX.value = Math.round(nx * 140) / 10
      heroParallaxY.value = Math.round(ny * 100) / 10
    })
  }
}

function onHeroPointerLeave() {
  if (heroParallaxRaf) {
    cancelAnimationFrame(heroParallaxRaf)
    heroParallaxRaf = 0
  }
  heroParallaxX.value = 0
  heroParallaxY.value = 0
}

function selectPreview(id: PreviewTab) {
  activePreview.value = id
  restartStageTimer()
}

function toggleStagePause() {
  stagePaused.value = !stagePaused.value
}

function closeMobileMenu() {
  mobileMenuOpen.value = false
}

const sections = new Map<string, HTMLElement>()
function updateActiveSection() {
  const root = homeRoot.value
  if (!root || Date.now() < navLockUntil) return
  if (window.scrollY < 120) {
    activeSection.value = '#overview'
    return
  }
  const probeY = window.innerHeight * 0.34
  let current: SectionHref = '#overview'
  for (const id of sectionIds) {
    let el = sections.get(id)
    if (!el?.isConnected) {
      el = root.querySelector<HTMLElement>(`#${id}`) ?? undefined
      if (!el) continue
      sections.set(id, el)
    }
    if (el.getBoundingClientRect().top <= probeY) {
      current = `#${id}`
    }
  }
  activeSection.value = current
}

let scrollFrame = 0
function onScroll() {
  if (!scrollFrame) scrollFrame = requestAnimationFrame(updateScroll)
}
function updateScroll() {
  scrollFrame = 0
  scrolled.value = window.scrollY > 24

  const hero = homeRoot.value?.querySelector<HTMLElement>('#overview')

  if (hero) {
    const depth = motionRestricted.value
      ? 0
      : Math.min(
          1,
          Math.max(
            0,
            window.scrollY / Math.max(1, hero.offsetHeight),
          ),
        )

    hero.style.setProperty(
      '--r2-hero-scale',
      (1 + depth * 0.13).toFixed(4),
    )

    hero.style.setProperty(
      '--r2-hero-shift',
      `${Math.round(depth * 52)}px`,
    )

    hero.style.setProperty(
      '--r2-ring-angle',
      '0deg',
    )

    hero.style.setProperty(
      '--r2-ring-opacity',
      (1 - depth * 0.75).toFixed(3),
    )
  }
  const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight)
  scrollProgress.value = Math.min(1, Math.max(0, window.scrollY / maxScroll))
  if (mobileMenuOpen.value && window.scrollY > 80) {
    mobileMenuOpen.value = false
  }
  updateActiveSection()
}

function clearReplayTimers() {
  for (const timerId of pendingReplayTimers.values()) {
    window.clearTimeout(timerId)
  }
  pendingReplayTimers.clear()
}

function replaySectionElement(el: HTMLElement, key: string, delayMs: number) {
  const existing = pendingReplayTimers.get(key)
  if (existing !== undefined) {
    window.clearTimeout(existing)
    pendingReplayTimers.delete(key)
  }

  const isHero = el.id === 'overview'
  if (motionRestricted.value) {
    if (isHero) el.classList.remove('is-replay-reset')
    else el.classList.add('is-revealed')
    return
  }

  if (isHero) el.classList.add('is-replay-reset')
  else el.classList.remove('is-revealed')
  void el.offsetWidth

  const trigger = () => {
    pendingReplayTimers.delete(key)
    void el.offsetWidth
    if (isHero) el.classList.remove('is-replay-reset')
    else el.classList.add('is-revealed')
  }

  if (delayMs <= 20) {
    const timerId = window.setTimeout(() => {
      window.requestAnimationFrame(trigger)
    }, 16)
    pendingReplayTimers.set(key, timerId)
  } else {
    const timerId = window.setTimeout(trigger, delayMs)
    pendingReplayTimers.set(key, timerId)
  }
}

function navigateSection(href: string, event?: Event, initial = false) {
  closeMobileMenu()
  if (!href.startsWith('#')) return
  const id = href.slice(1)
  const root = homeRoot.value
  const target = root?.querySelector<HTMLElement>(`#${id}`) ?? document.getElementById(id)
  if (!target) return

  event?.preventDefault()
  if (typeof window !== 'undefined' && window.history?.replaceState) {
    window.history.replaceState(null, '', href)
  }
  if ((sectionIds as readonly string[]).includes(id)) {
    activeSection.value = href as SectionHref
    navLockUntil = Date.now() + 680
  }

  const distance = id === 'overview'
    ? Math.abs(window.scrollY)
    : Math.abs(target.getBoundingClientRect().top - 84)

  if (id === 'overview') {
    window.scrollTo({ top: 0, behavior: motionRestricted.value ? 'auto' : 'smooth' })
  } else {
    target.scrollIntoView({ behavior: initial ? 'instant' : motionRestricted.value ? 'auto' : 'smooth', block: 'start' })
  }

  const delayMs = initial || distance < 80 ? 0 : Math.min(280, Math.max(110, Math.round(distance * 0.13)))
  replaySectionElement(target, id, delayMs)

  if (id === 'overview') {
    const stageBand = root?.querySelector<HTMLElement>('.home-stage-band')
    if (stageBand) {
      const stageRect = stageBand.getBoundingClientRect()
      if (stageRect.top + window.scrollY < window.innerHeight * 0.96) {
        replaySectionElement(stageBand, 'stage-band', delayMs + 140)
      }
    }
  }
}

function updateReducedMotion() {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return
  motionQuery ||= window.matchMedia('(prefers-reduced-motion: reduce)')
  systemReducedMotion.value = motionQuery.matches
}

function restartStageTimer() {
  if (stageTimer) {
    clearInterval(stageTimer)
    stageTimer = null
  }
  if (effectiveStagePaused.value) return
  stageTimer = setInterval(() => {
    const list = previewSlides.value
    const nextIdx = (currentPreviewIndex.value + 1) % list.length
    activePreview.value = list[nextIdx]!.id
  }, 6200)
}

function setupScrollReveal() {
  revealObserver?.disconnect()
  revealObserver = null
  const root = homeRoot.value
  if (!root) return
  const hero = root.querySelector<HTMLElement>('#overview')
  const targets = Array.from(root.querySelectorAll<HTMLElement>('[data-reveal]'))
  if (motionRestricted.value || typeof IntersectionObserver === 'undefined') {
    hero?.classList.remove('is-replay-reset')
    targets.forEach(el => el.classList.add('is-revealed'))
    return
  }
  revealObserver = new IntersectionObserver(
    entries => {
      for (const entry of entries) {
        const el = entry.target as HTMLElement
        const key = el.id || el.dataset.revealKey || 'band'
        if (pendingReplayTimers.has(key)) continue

        if (el.id === 'overview') {
          if (!entry.isIntersecting) {
            el.classList.add('is-replay-reset')
          } else {
            el.classList.remove('is-replay-reset')
          }
          continue
        }

        if (
          entry.isIntersecting
          && (entry.intersectionRatio >= 0.08 || entry.boundingClientRect.height >= window.innerHeight * 0.85)
        ) {
          el.classList.add('is-revealed')
        } else if (!entry.isIntersecting) {
          el.classList.remove('is-revealed')
        }
      }
    },
    { threshold: [0, 0.08], rootMargin: '0px' },
  )
  if (hero) revealObserver.observe(hero)
  targets.forEach(el => revealObserver?.observe(el))
}

watch(effectiveStagePaused, () => {
  restartStageTimer()
})

watch(motionRestricted, restricted => {
  if (restricted) {
    clearReplayTimers()
    revealObserver?.disconnect()
    revealObserver = null
    if (homeRoot.value) {
      homeRoot.value.querySelector<HTMLElement>('#overview')?.classList.remove('is-replay-reset')
      homeRoot.value.querySelectorAll<HTMLElement>('[data-reveal]').forEach(el => {
        el.classList.add('is-revealed')
      })
    }
  } else {
    setupScrollReveal()
  }
})

onMounted(() => {
  updateReducedMotion()
  motionQuery?.addEventListener('change', updateReducedMotion)
  if (motionRestricted.value) stagePaused.value = true
  updateScroll()
  updateVisibility()
  selectHeroMedia()
  document.addEventListener('visibilitychange', updateVisibility)
  const hero = homeRoot.value?.querySelector('#overview')
  if (hero && typeof IntersectionObserver !== 'undefined') {
    heroObserver = new IntersectionObserver(([entry]) => {
      if (entry) heroVisible.value = entry.isIntersecting
    })
    heroObserver.observe(hero)
  }
  const stage = homeRoot.value?.querySelector('.home-stage-canvas')
  if (stage && typeof IntersectionObserver !== 'undefined') {
    stageObserver = new IntersectionObserver(([entry]) => {
      if (entry) stageVisible.value = entry.isIntersecting
    })
    stageObserver.observe(stage)
  }
  window.addEventListener('resize', onScroll)
  window.addEventListener('scroll', onScroll, { passive: true })
  setupScrollReveal()
  if (window.location.hash === '#about') navigateSection('#about', undefined, true)
  restartStageTimer()
})

onBeforeUnmount(() => {
  window.removeEventListener('scroll', onScroll)
  window.removeEventListener('resize', onScroll)
  document.removeEventListener('visibilitychange', updateVisibility)
  stageObserver?.disconnect()
  heroObserver?.disconnect()
  cancelHeroFrame()
  heroMedia.value?.pause()
  if (scrollFrame) cancelAnimationFrame(scrollFrame)
  motionQuery?.removeEventListener('change', updateReducedMotion)
  if (stageTimer) clearInterval(stageTimer)
  if (heroParallaxRaf) cancelAnimationFrame(heroParallaxRaf)
  clearReplayTimers()
  revealObserver?.disconnect()
})
</script>

<template>
  <div
    ref="homeRoot"
    class="home-shell is-dark ds-home"
    :class="{ 'is-motion-reduced': motionRestricted }"
  >
    <!-- DeepSeek-Inspired Floating Transparent-to-Pill Navigation -->
    <div class="home-nav-wrap" :class="{ 'is-scrolled': scrolled }">
      <header class="home-nav-bar">
        <span
          class="home-scroll-progress"
          :style="{ transform: `scaleX(${scrollProgress})` }"
          aria-hidden="true"
        />
        <RouterLink to="/" class="home-brand" :aria-label="bi(BRAND.productName, BRAND.productNameEn)" @click="navigateSection('#overview', $event)">
          <span class="home-brand-icon" aria-hidden="true">
            <BrandMark variant="mono" :size="23" />
          </span>
          <span class="home-brand-name">{{ bi(BRAND.productName, BRAND.productNameEn) }}</span>
        </RouterLink>

        <nav class="home-nav-links" :aria-label="bi('首页章节导航', 'Homepage sections')">
          <a
            v-for="link in navLinks"
            :key="link.href"
            :href="link.href"
            :class="{ 'is-active': activeSection === link.href }"
            :aria-current="activeSection === link.href ? 'location' : undefined"
            @click="navigateSection(link.href, $event)"
          >
            {{ link.label }}
          </a>
        </nav>

        <div class="home-nav-actions">
          <!-- DeepSeek-Style Pill Segmented Language Switch -->
          <div
            class="home-lang-pill"
            :class="{ 'is-en': locale === 'en' }"
            role="group"
            :aria-label="t('lang.switchAria')"
          >
            <span class="home-lang-slider" aria-hidden="true" />
            <button
              type="button"
              :aria-pressed="locale === 'zh-CN'"
              @click="setLocale('zh-CN')"
            >
              {{ t('lang.zhShort') }}
            </button>
            <button
              type="button"
              :aria-pressed="locale === 'en'"
              @click="setLocale('en')"
            >
              {{ t('lang.enShort') }}
            </button>
          </div>

          <!-- Primary Nav CTA -->
          <RouterLink :to="workbenchEntry" class="home-nav-cta">
            <span>{{ identityUser ? t('home.nav.enterWorkbench') : t('home.nav.login') }}</span>
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M3.5 8h9M8.75 4.25 12.5 8l-3.75 3.75" />
            </svg>
          </RouterLink>

          <!-- Compact Mobile Menu Trigger -->
          <button
            type="button"
            class="home-icon-btn home-mobile-trigger"
            :aria-expanded="mobileMenuOpen"
            :aria-label="bi('展开导航菜单', 'Toggle navigation menu')"
            @click="mobileMenuOpen = !mobileMenuOpen"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <template v-if="mobileMenuOpen">
                <path d="M6 6l12 12M18 6 6 18" />
              </template>
              <template v-else>
                <path d="M4 8.5h16M4 15.5h16" />
              </template>
            </svg>
          </button>
        </div>
      </header>

      <Transition name="nav-sheet">
        <nav
          v-if="mobileMenuOpen"
          class="home-mobile-sheet"
          :aria-label="bi('移动端首页导航', 'Mobile homepage navigation')"
        >
          <a
            v-for="link in navLinks"
            :key="link.href"
            :href="link.href"
            :class="{ 'is-active': activeSection === link.href }"
            :aria-current="activeSection === link.href ? 'location' : undefined"
            @click="navigateSection(link.href, $event)"
          >
            {{ link.label }}
          </a>
        </nav>
      </Transition>
    </div>

    <main class="home-main">
      <!-- Monumental Atmospheric Hero (DeepSeek + Gemini Editorial Craft, Zero Dialog Box) -->
      <section
        id="overview"
        class="home-hero"
        :style="{
          '--hero-px': `${heroParallaxX}px`,
          '--hero-py': `${heroParallaxY}px`,
          '--r2-tilt-x': `${heroParallaxY}deg`,
          '--r2-tilt-y': `${-heroParallaxX}deg`,
        }"
        @pointermove="onHeroPointerMove"
        @pointerleave="onHeroPointerLeave"
      >
        <figure class="ds-hero-visual">
          <picture>
            <source
              media="(max-width: 720px)"
              :srcset="'/home-deep-space/m45-motion-poster-mobile.jpg?v=2'"
            />
            <img
              :src="'/home-deep-space/m45-motion-poster.jpg?v=2'"
              :alt="bi('M45 昴星团与蓝色反射星云的艺术重建', 'Artistic reconstruction of M45, the Pleiades star cluster')"
              :class="{ 'is-poster-ready': heroPosterReady }"
              width="1920"
              height="1080"
              fetchpriority="high"
              loading="eager"
              decoding="async"
              @load="revealHeroPoster"
              @error="heroPosterReady = false"
            />
          </picture>
          <video
            v-if="heroMediaSource && !motionRestricted"
            ref="heroMedia"
            class="ds-hero-motion"
            :class="{ 'is-ready': heroMediaReady }"
            :src="heroMediaSource"
            preload="metadata"
            muted
            loop
            playsinline
            disablepictureinpicture
            aria-hidden="true"
            @playing="revealHeroMedia"
            @waiting="waitForHeroMedia"
            @emptied="hideHeroMedia"
            @error="hideHeroMedia"
          />

          <div class="ds-hero-shade" aria-hidden="true"></div>

          <div class="ds-hero-reticle" aria-hidden="true">
            <span></span>
          </div>

          <figcaption class="ds-hero-caption">
            <span>01 / MESSIER 45</span>
            <strong>{{ bi('昴星团', 'The Pleiades') }}</strong>
          </figcaption>
        </figure>

        <div class="home-hero-inner">
          <!-- DeepSeek-Style Delicate Announcement Link -->
          <a href="#about" class="home-announcement home-enter-1" @click="navigateSection('#about', $event)">
            <span class="ds-institute-dot" aria-hidden="true"></span>
            <span>{{ t('home.hero.badge', { institute: instituteName }) }}</span>
            <svg class="home-announcement-arrow" viewBox="0 0 16 16" aria-hidden="true">
              <path d="M3.5 8h9M8.75 4.25 12.5 8l-3.75 3.75" />
            </svg>
          </a>

          <!-- Monumental Centered Headline -->
          <h1 class="home-hero-title home-enter-2">
            <span class="home-hero-title-main">{{ t('home.hero.titleLead') }}</span>
            <span class="home-hero-pillars">
              <template v-for="(pillar, idx) in heroPillars" :key="pillar">
                <span v-if="idx > 0" class="home-hero-pillar-sep" aria-hidden="true">·</span>
                <span class="home-hero-pillar"><span class="home-hero-pillar-text">{{ pillar }}</span></span>
              </template>
            </span>
          </h1>

          <p class="home-hero-subtitle home-enter-3">
            {{ t('home.hero.subtitle') }}
          </p>

          <!-- Gemini / DeepSeek Pill Action Row (No Dialog/Input Box) -->
          <div class="home-hero-actions home-enter-4">
            <RouterLink :to="workbenchEntry" class="home-pill-primary">
              <span>{{ identityUser ? t('home.hero.ctaWorkbench') : t('home.hero.ctaLogin') }}</span>
              <svg viewBox="0 0 16 16" aria-hidden="true">
                <path d="M3.5 8h9M8.75 4.25 12.5 8l-3.75 3.75" />
              </svg>
            </RouterLink>

            <a href="#cases" class="home-pill-glass" @click="navigateSection('#cases', $event)">
              <svg viewBox="0 0 18 18" aria-hidden="true">
                <circle cx="9" cy="9" r="7" />
                <polygon points="7.5,6.2 12.4,9 7.5,11.8" fill="currentColor" stroke="none" />
              </svg>
              <span>{{ t('home.hero.ctaCases') }}</span>
            </a>

            <a href="#scenarios" class="home-pill-glass" @click="navigateSection('#scenarios', $event)">
              <svg viewBox="0 0 18 18" aria-hidden="true">
                <ellipse cx="9" cy="9" rx="7.2" ry="3.2" transform="rotate(-24 9 9)" />
                <circle cx="9" cy="9" r="1.6" fill="currentColor" stroke="none" />
              </svg>
              <span>{{ t('home.hero.ctaScenarios') }}</span>
            </a>
          </div>

          <p class="home-hero-note home-enter-5">
            {{
              identityUser
                ? t('home.hero.ctaSignedInAs', { email: identityUser.email })
                : t('home.hero.ctaLoginHint')
            }}
          </p>

          <!-- Quiet Observatory Data Telemetry Strip -->
          <div class="home-telemetry-strip home-enter-5" :aria-label="bi('支持的真实天文数据源与计算引擎', 'Supported real astronomical sources and compute engines')">
            <span v-for="(source, idx) in telemetrySources" :key="source" class="home-telemetry-item">
              <i v-if="idx > 0" class="home-telemetry-sep" aria-hidden="true" />
              <span>{{ source }}</span>
            </span>
          </div>
        </div>
      </section>

      <!-- Gemini-Style Editorial Statement + Frameless Live Artifact Stage -->
      <section class="home-band home-stage-band" data-reveal data-reveal-key="stage-band">
        <div class="home-container">
          <div class="home-editorial-center">
            <h2 class="home-statement">{{ t('home.showcase.statement') }}</h2>
            <p class="home-statement-sub">{{ t('home.showcase.sub') }}</p>

            <!-- Minimal Underline Tab Bar -->
            <div class="home-stage-tabs" role="tablist" :aria-label="bi('切换工作台示例', 'Switch workbench examples')">
              <button
                v-for="slide in previewSlides"
                :key="slide.id"
                type="button"
                role="tab"
                class="home-stage-tab"
                :class="{ 'is-active': activePreview === slide.id }"
                :aria-selected="activePreview === slide.id"
                @click="selectPreview(slide.id)"
              >
                <span>{{ slide.label }}</span>
              </button>
            </div>
          </div>

          <!-- Gemini-Style Luminous Editorial Studio Stage (Full Crisp Output, Zero Cropping) -->
          <div
            class="home-stage-canvas"
            :class="{ 'is-paused': effectiveStagePaused }"
            @mouseenter="stageHover = true"
            @mouseleave="stageHover = false"
          >
            <div class="home-stage-viewport" data-spotlight>
              <div class="home-stage-media-mat">
                <Transition name="stage-dissolve">
                  <div :key="currentPreview.id" class="home-stage-plate-wrap">
                    <HomeScientificPlate :plate="currentPreview.plate" :paused="effectiveStagePaused" preview-placeholder />
                  </div>
                </Transition>
              </div>

              <div class="home-stage-aside">
                <Transition name="stage-copy" mode="out-in">
                  <div :key="currentPreview.id" class="home-stage-copy">
                    <span class="home-stage-badge">{{ currentPreview.metric }}</span>
                    <h3>{{ currentPreview.heading }}</h3>
                    <p>{{ currentPreview.desc }}</p>

                    <dl class="home-stage-specs">
                      <div v-for="spec in currentPreview.specs" :key="spec.label" class="home-stage-spec">
                        <dt>{{ spec.label }}</dt>
                        <dd>{{ spec.value }}</dd>
                      </div>
                    </dl>
                  </div>
                </Transition>
              </div>

              <!-- Gemini-Style Circular Floating Pause/Play Button (Bottom-Right) -->
              <button
                type="button"
                class="home-stage-pause"
                :aria-pressed="stagePaused || motionRestricted"
                :disabled="motionRestricted"
                :aria-label="stagePaused || motionRestricted ? t('home.cases.play') : t('home.cases.pause')"
                :title="stagePaused || motionRestricted ? t('home.cases.play') : t('home.cases.pause')"
                @click="toggleStagePause"
              >
                <svg v-if="stagePaused || motionRestricted" viewBox="0 0 24 24" aria-hidden="true">
                  <polygon points="8,5.5 19,12 8,18.5" fill="currentColor" />
                </svg>
                <svg v-else viewBox="0 0 24 24" aria-hidden="true">
                  <rect x="7" y="5.5" width="3.5" height="13" rx="1.2" fill="currentColor" />
                  <rect x="13.5" y="5.5" width="3.5" height="13" rx="1.2" fill="currentColor" />
                </svg>
              </button>

              <!-- Delicate Synced Progress Hairline -->
              <div class="home-stage-progress" aria-hidden="true">
                <span :key="currentPreview.id" class="home-stage-progress-fill" />
              </div>
            </div>
</div>
        </div>
      </section>

      <!-- Interactive Research Examples -->
      <section id="cases" class="home-band" data-reveal>
        <div class="home-container">
          <div class="home-section-head">
            <span class="home-eyebrow">{{ t('home.cases.eyebrow') }}</span>
            <h2>{{ t('home.cases.title') }}</h2>
            <p>{{ t('home.cases.subtitle') }}</p>
          </div>

          <HomeCaseShowcase class="home-cases-stage" />
        </div>
      </section>

      <!-- Research Scenarios -->
      <section id="scenarios" class="home-band" data-reveal>
        <div class="home-container">
          <div class="home-section-head">
            <span class="home-eyebrow">{{ t('home.scenarios.eyebrow') }}</span>
            <h2>{{ t('home.scenarios.title') }}</h2>
            <p>{{ t('home.scenarios.subtitle') }}</p>
          </div>

          <div class="home-scenario-grid">
            <figure
              class="ds-research-photo"
              :class="{ 'fm-print': !showRadio }"
            >
              <HomeMotionVisual
                :key="showRadio ? 'radio' : 'discovery'"
                :asset="showRadio ? 'radio' : 'discovery'"
                :alt="showRadio ? bi('星空下的射电望远镜', 'Radio telescopes under the night sky') : ''"
                :motion-restricted="motionRestricted"
              />

              <button
                type="button"
                class="fm-switch"
                @click="showRadio = !showRadio"
              >
                {{ showRadio
                  ? bi('看概念图', 'Show artwork')
                  : bi('看望远镜', 'Show telescopes')
                }}

                <span aria-hidden="true">↗</span>
              </button>

              <figcaption aria-live="polite">
                <span>
                  {{ showRadio
                    ? '03 / OBSERVATION'
                    : '03 / DISCOVERY'
                  }}
                </span>

                <strong>
                  {{ showRadio
                    ? bi('从观测到分析', 'From observation to analysis')
                    : bi('从数据中发现规律', 'Finding patterns in data')
                  }}
                </strong>
              </figcaption>
            </figure>
            <article
              v-for="(item, idx) in scenarioCards"
              :key="item.id"
              class="home-scenario-item"
              :style="{ '--reveal-delay': `${idx * 90}ms` }"
            >
              <div class="home-scenario-icon" :class="`tone-${item.tone}`" aria-hidden="true">
                <!-- Observational Catalog & Plot Icon -->
                <svg v-if="item.id === 'catalog'" viewBox="0 0 24 24">
                  <path d="M4 19.5h16M4 4.5v15" />
                  <circle cx="9" cy="14" r="1.6" fill="currentColor" stroke="none" />
                  <circle cx="13.5" cy="10.5" r="1.6" fill="currentColor" stroke="none" />
                  <circle cx="17.8" cy="7.2" r="1.6" fill="currentColor" stroke="none" />
                  <path d="M7.2 15.8 19 6.3" stroke-dasharray="2.5 2.5" />
                </svg>
                <!-- N-Body Dynamics Icon -->
                <svg v-else-if="item.id === 'nbody'" viewBox="0 0 24 24">
                  <ellipse cx="12" cy="12" rx="9" ry="4.2" transform="rotate(-28 12 12)" />
                  <ellipse cx="12" cy="12" rx="9" ry="4.2" transform="rotate(34 12 12)" opacity="0.5" />
                  <circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" />
                  <circle cx="18.6" cy="8.2" r="1.4" fill="currentColor" stroke="none" />
                </svg>
                <!-- Collaborative LaTeX Papers Icon -->
                <svg v-else-if="item.id === 'papers'" viewBox="0 0 24 24">
                  <path d="M12 20h9" />
                  <path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z" />
                  <path d="M4.5 7.5h5M4.5 11.5h3" opacity="0.6" />
                </svg>
                <!-- Literature & Provenance Icon -->
                <svg v-else viewBox="0 0 24 24">
                  <path d="M5.5 4.5h9.5l3.5 3.5v11.5h-13Z" />
                  <path d="M15 4.5V8h3.5M8.5 11.5h7M8.5 15h5" />
                </svg>
              </div>

              <span class="home-scenario-tag">{{ item.tag }}</span>
              <h3>{{ item.title }}</h3>
              <p>{{ item.desc }}</p>
              <span class="home-scenario-flow">{{ item.meta }}</span>
            </article>
          </div>
        </div>
      </section>

      <section id="about" class="home-band home-institute-band" aria-labelledby="home-institute-title" data-reveal>
        <div class="home-container">
          <div class="r2-institute-header">
            <HomeMotionVisual
              class="fm-orbit"
              asset="aphelion"
              alt=""
              :motion-restricted="motionRestricted"
              aria-hidden="true"
            />
            <div>
              <span>04 / RESEARCH INSTITUTE</span>
              <h2>{{ bi('走进天信院', 'Discover IAI') }}</h2>
            </div>

            <a
              :href="BRAND.institute.url"
              target="_blank"
              rel="noopener noreferrer"
            >
              {{ bi('访问研究院官网', 'Institute website') }} ↗
            </a>
          </div>

          <ul class="home-institute-topics" role="list">
            <li v-for="topic in instituteTopics" :key="topic.id" class="home-institute-topic">
              <h3>{{ t(`home.about.${topic.id}.title`) }}</h3>
              <p>{{ t(`home.about.${topic.id}.description`) }}</p>
              <a
                v-if="topic.sourceUrl"
                :href="topic.sourceUrl"
                :target="topic.sourceUrl.startsWith('mailto:') ? undefined : '_blank'"
                rel="noopener noreferrer"
              >
                {{ t(`home.about.${topic.id}.source`) }} <span aria-hidden="true">↗</span>
              </a>
            </li>
          </ul>

          <div class="home-institute-results">
            <div>
              <h3>{{ t('home.about.results.title') }}</h3>
              <p>
                <time :datetime="instituteStats.asOf">{{ instituteStatsDate }}</time>
                <a :href="BRAND.institute.profileUrl" target="_blank" rel="noopener noreferrer">
                  {{ t('home.about.results.source') }} <span aria-hidden="true">↗</span>
                </a>
              </p>
            </div>
            <dl class="home-institute-metrics">
              <div v-for="result in instituteResults" :key="result.label">
                <dt>{{ t(`home.about.results.${result.label}`) }}</dt>
                <dd>{{ result.count }}</dd>
              </div>
            </dl>
          </div>

          <div class="home-institute-feature">
            <div class="home-institute-story">
              <div class="ds-institute-label">
                <span class="ds-index">04</span>
                <span>INSTITUTE / DALI UNIVERSITY</span>
              </div>
              <div>
                <h2 id="home-institute-title">{{ t('home.about.title') }}</h2>
                <p class="home-institute-subtitle" :lang="isEn ? 'zh-CN' : 'en'">
                  {{ isEn ? BRAND.institute.zhName : BRAND.institute.enName }}
                </p>
              </div>
              <p class="r2-institute-focus">
                {{ bi('天文学 × 大数据 × 科研智能体', 'Astronomy × Data Science × AI Agents') }}
              </p>

              <p class="home-institute-intro">
                {{ t('home.about.intro') }}
              </p>

              <p class="r2-institute-mission">
                {{ bi(
                  '苍穹数智系统将天文观测数据、科学计算与科研智能体连接起来，支持从样本筛选、数据分析到科研绘图与论文协作的研究过程。',
                  'Firmament connects astronomical observations, scientific computing and AI agents, supporting sample selection, analysis, visualization and collaborative writing.',
                ) }}
              </p>

              <dl class="home-institute-milestones">
                <div>
                  <dt><time datetime="2010">2010</time></dt>
                  <dd>{{ t('home.about.predecessor') }}</dd>
                </div>
                <div>
                  <dt><time datetime="2023-04">{{ t('home.about.foundedDate') }}</time></dt>
                  <dd>{{ t('home.about.founded') }}</dd>
                </div>
              </dl>

              <a
                :href="BRAND.institute.profileUrl"
                target="_blank"
                rel="noopener noreferrer"
                class="home-institute-link"
              >
                {{ t('home.about.readProfile') }} <span aria-hidden="true">↗</span>
              </a>
            </div>

            <div
              class="r2-lab"
              :data-layer="instituteLayer"
            >
              <div class="r2-lab-visual">
                <HomeMotionVisual
                  asset="orion"
                  :alt="bi('猎户座大星云', 'Orion Nebula')"
                  class="r2-lab-photo"
                  :motion-restricted="motionRestricted"
                />

                <div class="r2-lab-shade" aria-hidden="true"></div>
                <div class="r2-lab-grid" aria-hidden="true"></div>

                <div class="r2-lab-topline">
                  <span>{{ instituteLabObject }}</span>
                  <span>IAI / DALI</span>
                </div>

                <svg
                  v-if="instituteLayer === 'sky'"
                  class="r2-lab-svg"
                  viewBox="0 0 600 420"
                  fill="none"
                  aria-hidden="true"
                >
                  <g stroke="#bdd6ff" stroke-width="1">
                    <circle cx="300" cy="205" r="142" opacity=".38" />
                    <circle
cx="300" cy="205" r="105"
                      stroke-dasharray="3 8" opacity=".48" />

                    <ellipse
                      cx="300" cy="205"
                      rx="220" ry="88"
                      transform="rotate(-25 300 205)"
                      opacity=".33"
                    />

                    <path
                      d="M70 205H235M365 205H530M300 32V155M300 255V380"
                      opacity=".45"
                    />

                    <path
                      d="M244 167V150H261
                         M339 150H356V167
                         M244 243V260H261
                         M339 260H356V243"
                      stroke-width="2"
                    />
                  </g>

                  <circle cx="300" cy="205" r="4" fill="#d3e6ff" />
                  <circle cx="425" cy="140" r="5" fill="#85b3ff" />
                </svg>

                <svg
                  v-else-if="instituteLayer === 'data'"
                  class="r2-lab-svg"
                  viewBox="0 0 600 420"
                  fill="none"
                  aria-hidden="true"
                >
                  <g stroke="#a8caff" opacity=".27">
                    <path d="M95 60V340H520" />
                    <path d="M95 115H520M95 170H520M95 225H520M95 280H520" />
                    <path d="M180 60V340M265 60V340M350 60V340M435 60V340" />
                  </g>

                  <g fill="#a3c9ff">
                    <circle cx="121" cy="288" r="6" />
                    <circle cx="149" cy="268" r="4" />
                    <circle cx="175" cy="284" r="5" />
                    <circle cx="201" cy="239" r="5" />
                    <circle cx="226" cy="251" r="6" />
                    <circle cx="252" cy="212" r="5" />
                    <circle cx="280" cy="218" r="7" />
                    <circle cx="302" cy="190" r="5" />
                    <circle cx="330" cy="170" r="4" />
                    <circle cx="354" cy="179" r="6" />
                    <circle cx="389" cy="135" r="5" />
                    <circle cx="415" cy="147" r="5" />
                    <circle cx="449" cy="103" r="6" />
                    <circle cx="488" cy="91" r="5" />
                  </g>

                  <path
                    d="M110 306L501 86"
                    stroke="#80a9ff"
                    stroke-width="3"
                    stroke-linecap="round"
                  />

                  <path
                    d="M110 280L501 60L501 112L110 332Z"
                    fill="#6596ff"
                    opacity=".12"
                  />
                </svg>

                <svg
                  v-else
                  class="r2-lab-svg"
                  viewBox="0 0 600 420"
                  fill="none"
                  aria-hidden="true"
                >
                  <g stroke="#92bdff" stroke-width="1.5" opacity=".8">
                    <path d="M130 205L240 105L365 105L475 205L365 305H240Z" />
                    <path d="M130 205H475M240 105L365 305M365 105L240 305" />
                    <circle cx="300" cy="205" r="120" opacity=".35" />
                    <circle
cx="300" cy="205" r="158"
                      stroke-dasharray="4 8" opacity=".26" />
                  </g>

                  <g fill="#102450" stroke="#b1d1ff" stroke-width="2">
                    <circle cx="130" cy="205" r="13" />
                    <circle cx="240" cy="105" r="13" />
                    <circle cx="365" cy="105" r="13" />
                    <circle cx="475" cy="205" r="13" />
                    <circle cx="365" cy="305" r="13" />
                    <circle cx="240" cy="305" r="13" />
                  </g>

                  <circle
cx="300" cy="205" r="58" fill="#183982"
                    stroke="#93baff" stroke-width="1.5" />

                  <circle
cx="300" cy="205" r="47"
                    stroke="#b1d1ff" opacity=".5" />

                  <text
                    x="300" y="214"
                    text-anchor="middle"
                    font-size="26"
                    font-weight="600"
                    fill="#ffffff"
                  >AI</text>
                </svg>

                <div class="r2-lab-explanation" aria-live="polite">
                  <span>
                    {{ activeInstituteLayer.index }} /
                    {{ activeInstituteLayer.title }}
                  </span>

                  <h3>{{ activeInstituteLayer.heading }}</h3>

                  <p>{{ activeInstituteLayer.desc }}</p>
                </div>
</div>

              <div
                class="r2-lab-controls"
                role="group"
                :aria-label="bi('选择科研展示主题', 'Select research theme')"
              >
                <button
                  v-for="item in instituteLayers"
                  :key="item.id"
                  type="button"
                  :aria-pressed="instituteLayer === item.id"
                  @click="instituteLayer = item.id"
                >
                  <span>{{ item.index }}</span>
                  <strong>{{ item.title }}</strong>
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>

    <!-- DeepSeek-Inspired Clean Multi-Column Footer -->
    <footer class="home-footer">
      <HomeMotionVisual
        class="home-footer-motion"
        asset="footer"
        alt=""
        :motion-restricted="motionRestricted"
        aria-hidden="true"
      />
      <div class="home-container">
        <div class="home-footer-grid">
          <div class="home-footer-brand">
            <RouterLink to="/" class="home-brand" @click="navigateSection('#overview', $event)">
              <span class="home-brand-icon" aria-hidden="true">
                <BrandMark variant="mono" :size="22" />
              </span>
              <span class="home-brand-name">{{ bi(BRAND.productName, BRAND.productNameEn) }}</span>
            </RouterLink>
            <p class="home-footer-inst">
              {{ isEn ? BRAND.institute.enName : BRAND.institute.zhName }}
            </p>
            <p class="home-footer-sub">
              {{ isEn ? BRAND.institute.zhName : BRAND.institute.enName }}
            </p>
          </div>

          <div class="home-footer-col">
            <h4>{{ bi('页面导航', 'Explore') }}</h4>
            <a
              v-for="link in navLinks"
              :key="link.href"
              :href="link.href"
              @click="navigateSection(link.href, $event)"
            >
              {{ link.label }}
            </a>
          </div>

          <div class="home-footer-col">
            <h4>{{ bi('科研工作台', 'Workbench') }}</h4>
            <RouterLink :to="workbenchEntry">
              {{ identityUser ? t('home.nav.enterWorkbench') : t('home.nav.login') }}
            </RouterLink>
            <RouterLink :to="identityUser ? '/workbench?tool=plot' : { path: '/login', query: { next: '/workbench?tool=plot' } }">
              {{ bi('隔离绘图与分析', 'Isolated Plotting') }}
            </RouterLink>
            <RouterLink :to="identityUser ? '/workbench?tool=compute' : { path: '/login', query: { next: '/workbench?tool=compute' } }">
              {{ bi('N 体数值模拟', 'N-Body Simulation') }}
            </RouterLink>
          </div>

          <div class="home-footer-col">
            <h4>{{ bi('研究院与支持', 'Institute & Support') }}</h4>
            <a :href="BRAND.institute.url" target="_blank" rel="noopener noreferrer">
              {{ t('home.about.visitWebsite') }}
            </a>
            <a :href="`mailto:${BRAND.supportEmail}`">{{ BRAND.supportEmail }}</a>
          </div>
        </div>

        <div class="home-footer-bottom">
          <span>{{ t('home.footer.rights', { version: BRAND.version }) }}</span>
          <button
            type="button"
            class="home-footer-lang"
            @click="setLocale(isEn ? 'zh-CN' : 'en')"
          >
            {{ isEn ? '切换简体中文' : 'Switch to English' }}
          </button>
        </div>
      </div>
    </footer>
  </div>
</template>

<style scoped>
/* ==========================================================================
   Siderfolio Homepage — Editorial Observatory Craft (DeepSeek + Gemini)
   ========================================================================== */
.home-shell {
  --home-canvas: #ffffff;
  --home-surface: #f4f6f9;
  --home-surface-subtle: #f8fafc;
  --home-ink: #0f1b18;
  --home-ink-secondary: #435550;
  --home-muted: #61736e;
  --home-hairline: rgb(15 27 24 / 9%);
  --home-hairline-strong: rgb(15 27 24 / 16%);
  --home-accent: var(--accent, #266450);
  --home-accent-bright: #348a6d;
  --home-plum: var(--brand-institute, #6b2170);
  --home-astro-glow: #38a885;
  --home-astro-glow-b: #6488d8;
  --home-grid-line: rgb(22 52 44 / 4.2%);
  --home-pill-bg: rgb(255 255 255 / 80%);
  --home-pill-border: rgb(15 27 24 / 9%);
  --home-pill-shadow:
    0 12px 36px -10px rgb(15 34 28 / 12%),
    0 2px 8px -2px rgb(15 34 28 / 6%),
    inset 0 1px 0 rgb(255 255 255 / 92%);
  --home-seg-bg: rgb(15 27 24 / 5.5%);
  --home-seg-active: #ffffff;
  --home-seg-shadow: 0 1px 3px rgb(15 27 24 / 12%), 0 0 0 1px rgb(15 27 24 / 4%);
  --home-cta-bg: #10201c;
  --home-cta-hover: #1b3830;
  --home-cta-ink: #ffffff;
  --home-glass-btn-bg: rgb(255 255 255 / 78%);
  --home-glass-btn-hover: #ffffff;
  --home-stage-shadow:
    0 28px 72px -24px rgb(14 34 28 / 16%),
    0 6px 20px -6px rgb(14 34 28 / 7%);
  --home-ease: cubic-bezier(0.22, 1, 0.36, 1);

  position: relative;
  min-height: 100dvh;
  display: flex;
  flex-direction: column;
  background: var(--home-canvas);
  color: var(--home-ink);
  font-family: var(--font-ui);
  -webkit-font-smoothing: antialiased;
  overflow-x: clip;
}

.home-shell.is-dark {
  --home-canvas: #070c10;
  --home-surface: #0f171e;
  --home-surface-subtle: #0b1217;
  --home-ink: #eef5f3;
  --home-ink-secondary: #bccbc7;
  --home-muted: #8a9c97;
  --home-hairline: rgb(230 245 240 / 10%);
  --home-hairline-strong: rgb(230 245 240 / 18%);
  --home-accent: #52c397;
  --home-accent-bright: #75dbb3;
  --home-plum: #c384cf;
  --home-astro-glow: #45b98e;
  --home-astro-glow-b: #5c7fd4;
  --home-grid-line: rgb(210 238 228 / 4%);
  --home-pill-bg: rgb(13 21 28 / 78%);
  --home-pill-border: rgb(230 245 240 / 12%);
  --home-pill-shadow:
    0 18px 44px -12px rgb(0 0 0 / 56%),
    0 2px 10px -2px rgb(0 0 0 / 32%),
    inset 0 1px 0 rgb(255 255 255 / 8%);
  --home-seg-bg: rgb(255 255 255 / 8%);
  --home-seg-active: rgb(255 255 255 / 16%);
  --home-seg-shadow: 0 1px 4px rgb(0 0 0 / 35%), inset 0 1px 0 rgb(255 255 255 / 14%);
  --home-cta-bg: #eef5f3;
  --home-cta-hover: #ffffff;
  --home-cta-ink: #081210;
  --home-glass-btn-bg: rgb(255 255 255 / 7%);
  --home-glass-btn-hover: rgb(255 255 255 / 13%);
  --home-stage-shadow:
    0 32px 84px -22px rgb(0 0 0 / 64%),
    0 8px 24px -6px rgb(0 0 0 / 40%);
}

/* ==========================================================================
   DeepSeek-Style Transparent-to-Pill Floating Top Navigation
   ========================================================================== */
.home-nav-wrap {
  position: fixed;
  top: 0;
  inset-inline: 0;
  z-index: 50;
  padding: 0;
  pointer-events: none;
  transition: padding 420ms var(--home-ease);
}

.home-nav-wrap.is-scrolled {
  padding: 12px 20px 0;
}

.home-nav-bar {
  position: relative;
  overflow: hidden;
  pointer-events: auto;
  width: 100%;
  max-width: 1380px;
  height: 68px;
  margin-inline: auto;
  padding: 0 clamp(20px, 4vw, 48px);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-radius: 0;
  border: 1px solid transparent;
  background: transparent;
  box-shadow: none;
  transition:
    max-width 460ms var(--home-ease),
    height 420ms var(--home-ease),
    padding 420ms var(--home-ease),
    border-radius 420ms var(--home-ease),
    background-color 360ms var(--home-ease),
    border-color 360ms var(--home-ease),
    box-shadow 420ms var(--home-ease);
}

.home-nav-wrap.is-scrolled .home-nav-bar {
  max-width: 1140px;
  height: 52px;
  padding: 0 10px 0 20px;
  border-radius: 999px;
  background: var(--home-pill-bg);
  border-color: var(--home-pill-border);
  box-shadow: var(--home-pill-shadow);
  -webkit-backdrop-filter: blur(24px) saturate(185%);
  backdrop-filter: blur(24px) saturate(185%);
}

.home-brand {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  color: var(--home-ink);
  text-decoration: none;
  flex: none;
  transition: opacity 180ms ease;
}

.home-brand:hover {
  text-decoration: none;
  opacity: 0.86;
}

.home-scroll-progress {
  position: absolute;
  left: 24px;
  right: 24px;
  bottom: 0;
  height: 1.5px;
  border-radius: 999px;
  background: linear-gradient(90deg, var(--home-accent) 0%, var(--home-accent-bright) 58%, var(--home-plum) 100%);
  transform-origin: left center;
  opacity: 0;
  pointer-events: none;
  transition: opacity 260ms var(--home-ease);
}

.home-nav-wrap.is-scrolled .home-scroll-progress {
  opacity: 0.72;
}

.home-brand-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--home-accent);
  transition: transform 360ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1));
}

.home-brand:hover .home-brand-icon {
  transform: rotate(-14deg) scale(1.06);
}

.home-brand-name {
  font-family: var(--font-brand);
  font-size: 20px;
  font-weight: 600;
  letter-spacing: -0.03em;
  line-height: 1;
}

.home-nav-links {
  position: relative;
  display: flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

.home-nav-links[data-pill-ready='true']::before {
  content: '';
  box-sizing: border-box;
  position: absolute;
  top: 0;
  left: 0;
  width: var(--sf-pill-w, 0px);
  height: var(--sf-pill-h, 0px);
  transform: translate3d(var(--sf-pill-x, 0px), var(--sf-pill-y, 0px), 0);
  border-radius: 999px;
  background: var(--home-seg-bg);
  border: 1px solid var(--home-hairline);
  pointer-events: none;
  z-index: 0;
  will-change: transform, width;
}

.home-nav-links[data-pill-animated='true']::before {
  transition:
    transform 320ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1)),
    width 300ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1));
}

.home-nav-links a {
  position: relative;
  z-index: 1;
  padding: 6px 13px;
  border-radius: 999px;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--home-ink-secondary);
  text-decoration: none;
  white-space: nowrap;
  transition: color 200ms ease, background-color 200ms ease;
}

.home-nav-links a:hover {
  text-decoration: none;
  color: var(--home-ink);
  background: var(--home-seg-bg);
}

.home-nav-links a.is-active {
  color: var(--home-ink);
  background: var(--home-seg-bg);
  font-weight: 560;
}

.home-nav-links[data-pill-ready='true'] a.is-active,
.home-nav-links[data-pill-ready='true'] a.is-active:hover {
  background: transparent;
}

.home-nav-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
}

/* DeepSeek-Style Liquid Segmented Language Pill */
.home-lang-pill {
  position: relative;
  display: grid;
  grid-template-columns: 1fr 1fr;
  padding: 3px;
  border-radius: 999px;
  background: var(--home-seg-bg);
  border: 1px solid var(--home-hairline);
}

.home-lang-slider {
  position: absolute;
  top: 3px;
  bottom: 3px;
  left: 3px;
  width: calc(50% - 3px);
  border-radius: 999px;
  background: var(--home-seg-active);
  box-shadow: var(--home-seg-shadow);
  transition: transform 280ms var(--home-ease);
  pointer-events: none;
}

.home-lang-pill.is-en .home-lang-slider {
  transform: translateX(100%);
}

.home-lang-pill button {
  position: relative;
  z-index: 1;
  min-width: 44px;
  min-height: 26px;
  padding: 2px 10px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  box-shadow: none;
  color: var(--home-muted);
  font-size: 12px;
  font-weight: 550;
  line-height: 1;
  transition: color 200ms ease;
}

.home-lang-pill button:hover:not(:disabled) {
  transform: none;
  box-shadow: none;
  background: transparent;
  color: var(--home-ink);
}

.home-lang-pill button[aria-pressed='true'] {
  color: var(--home-ink);
  font-weight: 600;
}

.home-icon-btn {
  display: inline-grid;
  place-items: center;
  width: 34px;
  height: 34px;
  min-height: 34px;
  padding: 0;
  border-radius: 999px;
  border: 1px solid var(--home-hairline);
  background: transparent;
  box-shadow: none;
  color: var(--home-ink-secondary);
  transition: color 200ms ease, background-color 200ms ease, border-color 200ms ease, transform 200ms var(--home-ease);
}

.home-icon-btn:hover:not(:disabled) {
  background: var(--home-seg-bg);
  border-color: var(--home-hairline-strong);
  color: var(--home-ink);
  box-shadow: none;
  transform: none;
}

.home-icon-btn svg {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.75;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform 320ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1));
}

.home-icon-btn:hover:not(:disabled) svg {
  transform: rotate(16deg) scale(1.06);
}

.home-nav-cta {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 34px;
  padding: 0 15px;
  border-radius: 999px;
  background: var(--home-cta-bg);
  color: var(--home-cta-ink);
  font-size: 13px;
  font-weight: 560;
  text-decoration: none;
  white-space: nowrap;
  transition: background-color 220ms ease, transform 220ms var(--home-ease), box-shadow 220ms ease;
}

.home-nav-cta svg {
  width: 13px;
  height: 13px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform 240ms var(--home-ease);
}

.home-nav-cta:hover {
  text-decoration: none;
  background: var(--home-cta-hover);
  color: var(--home-cta-ink);
}

.home-nav-cta:hover svg {
  transform: translateX(2.5px);
}

.home-mobile-trigger {
  display: none;
}

.home-mobile-sheet {
  pointer-events: auto;
  max-width: 960px;
  margin: 8px auto 0;
  padding: 8px;
  border-radius: 20px;
  background: var(--home-pill-bg);
  border: 1px solid var(--home-pill-border);
  box-shadow: var(--home-pill-shadow);
  -webkit-backdrop-filter: blur(24px) saturate(185%);
  backdrop-filter: blur(24px) saturate(185%);
  display: grid;
  gap: 2px;
}

.home-mobile-sheet a {
  padding: 11px 16px;
  border-radius: 12px;
  font-size: 14px;
  font-weight: 500;
  color: var(--home-ink);
  text-decoration: none;
}

.home-mobile-sheet a:hover,
.home-mobile-sheet a.is-active {
  background: var(--home-seg-bg);
  text-decoration: none;
}

.nav-sheet-enter-active,
.nav-sheet-leave-active {
  transition: opacity 220ms var(--home-ease), transform 220ms var(--home-ease);
}

.nav-sheet-enter-from,
.nav-sheet-leave-to {
  opacity: 0;
  transform: translateY(-8px) scale(0.985);
}

/* ==========================================================================
   Monumental Atmospheric Hero (Zero Dialog/Input Box)
   ========================================================================== */
.home-main {
  flex: 1;
}

.home-hero {
  position: relative;
  min-height: clamp(640px, 88svh, 860px);
  padding: clamp(118px, 14.5vh, 160px) clamp(20px, 4vw, 48px) clamp(64px, 8vh, 100px);
  display: grid;
  place-items: center;
  overflow: hidden;
  scroll-margin-top: 0;
}

.home-hero-inner {
  position: relative;
  z-index: 2;
  max-width: 860px;
  width: 100%;
  display: grid;
  justify-items: center;
  text-align: center;
  gap: 22px;
}

.home-announcement {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  padding: 6px 14px 6px 12px;
  border-radius: 999px;
  border: 1px solid var(--home-hairline);
  background: var(--home-glass-btn-bg);
  -webkit-backdrop-filter: blur(14px);
  backdrop-filter: blur(14px);
  color: var(--home-ink-secondary);
  font-size: 12.5px;
  font-weight: 520;
  text-align: start;
  text-decoration: none;
  transition: border-color 220ms ease, color 220ms ease, background-color 220ms ease, transform 240ms var(--home-ease);
}

.home-announcement:hover {
  text-decoration: none;
  color: var(--home-ink);
  border-color: var(--home-hairline-strong);
  background: var(--home-glass-btn-hover);
  transform: translateY(-1px);
}

.home-announcement .home-institute-emblem {
  width: 26px;
}

.home-announcement-arrow {
  width: 13px;
  height: 13px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: 0.7;
  transition: transform 240ms var(--home-ease), opacity 200ms ease;
}

.home-announcement:hover .home-announcement-arrow {
  transform: translateX(3px);
  opacity: 1;
}

.home-hero-title {
  margin: 0;
  font-family: var(--font-editorial);
  font-weight: 600;
  color: var(--home-ink);
  display: grid;
  justify-items: center;
  gap: 10px;
}

.home-hero-title-main {
  font-size: clamp(36px, 5vw, 64px);
  line-height: 1.14;
  letter-spacing: -0.032em;
  text-wrap: balance;
}

.home-hero-pillars {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 6px 12px;
  font-size: clamp(18px, 2.25vw, 31px);
  font-weight: 580;
  line-height: 1.32;
  letter-spacing: -0.02em;
}

.home-hero-pillar {
  display: inline-flex;
  align-items: center;
  white-space: nowrap;
}

.home-hero-pillar-text {
  background: linear-gradient(108deg, var(--home-accent) 8%, #285c88 58%, var(--home-plum) 98%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.home-shell.is-dark .home-hero-pillar-text {
  background: linear-gradient(108deg, #7be6bc 6%, #8ec2ff 56%, #dea4eb 98%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.home-hero-pillar-sep {
  color: color-mix(in srgb, var(--home-accent) 48%, var(--home-muted));
  font-weight: 500;
  user-select: none;
}

.home-shell.is-dark .home-hero-pillar-sep {
  color: color-mix(in srgb, #8ec2ff 52%, var(--home-muted));
}

.home-hero-subtitle {
  margin: 0;
  max-width: 54ch;
  font-size: clamp(15px, 1.3vw, 17px);
  line-height: 1.78;
  color: var(--home-ink-secondary);
  text-wrap: balance;
}

.home-hero-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 6px;
}

.home-pill-primary,
.home-pill-glass {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 46px;
  padding: 0 22px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 560;
  text-decoration: none;
  white-space: nowrap;
  transition:
    transform 260ms var(--home-ease),
    background-color 220ms ease,
    border-color 220ms ease,
    box-shadow 260ms var(--home-ease),
    color 200ms ease;
}

.home-pill-primary {
  background: var(--home-cta-bg);
  color: var(--home-cta-ink);
  box-shadow: 0 10px 28px -10px rgb(14 34 28 / 38%);
}

.home-pill-primary svg,
.home-pill-glass svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.85;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform 240ms var(--home-ease);
}

.home-pill-primary:hover {
  text-decoration: none;
  background: var(--home-cta-hover);
  color: var(--home-cta-ink);
  transform: translateY(-2px);
  box-shadow: 0 16px 34px -12px rgb(14 34 28 / 46%);
}

.home-pill-primary:hover svg {
  transform: translateX(3px);
}

.home-pill-glass {
  border: 1px solid var(--home-hairline-strong);
  background: var(--home-glass-btn-bg);
  -webkit-backdrop-filter: blur(14px);
  backdrop-filter: blur(14px);
  color: var(--home-ink);
}

.home-pill-glass:hover {
  text-decoration: none;
  background: var(--home-glass-btn-hover);
  border-color: color-mix(in srgb, var(--home-accent) 40%, var(--home-hairline-strong));
  color: var(--home-ink);
  transform: translateY(-2px);
}

.home-hero-note {
  margin: 2px 0 0;
  font-size: 12.5px;
  color: var(--home-muted);
}

.home-telemetry-strip {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 8px 14px;
  margin-top: 14px;
  padding-top: 20px;
  border-top: 1px solid var(--home-hairline);
  font-family: var(--font-mono);
  font-size: 11.5px;
  letter-spacing: 0.04em;
  color: var(--home-muted);
}

.home-telemetry-item {
  display: inline-flex;
  align-items: center;
  gap: 14px;
}

.home-telemetry-sep {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: var(--home-hairline-strong);
}

/* Staggered Hero Entrance */
.home-enter-1 { animation: hero-rise 680ms var(--home-ease) 40ms both; }
.home-enter-2 { animation: hero-rise 760ms var(--home-ease) 120ms both; }
.home-enter-3 { animation: hero-rise 760ms var(--home-ease) 200ms both; }
.home-enter-4 { animation: hero-rise 760ms var(--home-ease) 280ms both; }
.home-enter-5 { animation: hero-rise 760ms var(--home-ease) 360ms both; }

.home-hero.is-replay-reset .home-enter-1,
.home-hero.is-replay-reset .home-enter-2,
.home-hero.is-replay-reset .home-enter-3,
.home-hero.is-replay-reset .home-enter-4,
.home-hero.is-replay-reset .home-enter-5 {
  animation: none !important;
  opacity: 0;
  transform: translateY(16px);
}

/* ==========================================================================
   Shared Editorial Section Cadence & Scroll Reveal
   ========================================================================== */
.home-band {
  padding-block: clamp(64px, 8.5vw, 120px);
  scroll-margin-top: 84px;
}

.home-stage-band {
  padding-top: clamp(28px, 4vw, 56px);
}

.home-container {
  width: min(100%, 1180px);
  margin-inline: auto;
  padding-inline: clamp(20px, 4vw, 44px);
}

[data-reveal] {
  opacity: 0;
  transform: translateY(20px);
}

[data-reveal].is-revealed,
.home-shell.is-motion-reduced [data-reveal] {
  opacity: 1;
  transform: none;
}

[data-reveal].is-revealed .home-section-head,
[data-reveal].is-revealed .home-editorial-center {
  animation: home-item-rise 660ms var(--home-ease) 0ms both;
}

[data-reveal].is-revealed .home-stage-canvas,
[data-reveal].is-revealed .home-cases-stage {
  animation: home-item-rise 760ms var(--home-ease) 110ms both;
}

[data-reveal].is-revealed .home-scenario-item {
  animation: home-item-rise 720ms var(--home-ease) calc(100ms + var(--reveal-delay, 0ms)) both;
}

/* Settle the institute card, then bring its sky into focus. */
@media (prefers-reduced-motion: no-preference) {
  .home-shell:not(.is-motion-reduced) .home-institute-band.is-revealed .home-institute-feature {
    animation: institute-card-arrive 720ms var(--home-ease) both;
  }

  .home-shell:not(.is-motion-reduced) .home-institute-band.is-revealed .home-institute-story > * {
    animation: institute-story-arrive 570ms var(--home-ease) var(--institute-beat, 65ms) both;
  }

  .home-institute-story > :nth-child(2) { --institute-beat: 120ms; }
  .home-institute-story > :nth-child(3) { --institute-beat: 175ms; }
  .home-institute-story > :nth-child(4) { --institute-beat: 225ms; }
  .home-institute-story > :nth-child(5) { --institute-beat: 270ms; }

  .home-shell:not(.is-motion-reduced) .home-institute-band.is-revealed :deep(.institute-sky-map) {
    animation: institute-sky-focus 820ms var(--home-ease) 90ms both;
  }

  .home-shell:not(.is-motion-reduced) .home-institute-band.is-revealed :deep(.institute-sky-orbit) {
    animation: institute-orbit-open 760ms var(--home-ease) 150ms both;
  }

  .home-shell:not(.is-motion-reduced) .home-institute-band.is-revealed :deep(.institute-sky-orbit--descending) {
    animation-delay: 220ms;
  }

  .home-shell:not(.is-motion-reduced) .home-institute-band.is-revealed :deep(.institute-sky-flare) {
    animation: institute-stars-light 560ms ease-out 400ms both;
  }
}

@keyframes institute-card-arrive {
  from { opacity: 0; transform: translateY(12px) scale(0.986); }
  to { opacity: 1; transform: none; }
}

@keyframes institute-story-arrive {
  from { opacity: 0; transform: translateY(11px); }
  to { opacity: 1; transform: none; }
}

@keyframes institute-sky-focus {
  from { opacity: 0; transform: translate(-50%, -50%) scale(0.94); }
  to { opacity: 1; transform: translate(-50%, -50%); }
}

@keyframes institute-orbit-open {
  from { opacity: 0; scale: 0.67; }
  to { opacity: 1; scale: 1; }
}

@keyframes institute-stars-light {
  0% { opacity: 0; scale: 0.45; }
  45% { opacity: 1; scale: 1.23; }
  100% { opacity: 1; scale: 1; }
}

.home-institute-band.is-revealed .home-institute-results {
  animation: home-item-rise 720ms var(--home-ease) 100ms both;
}

.home-institute-band.is-revealed .home-institute-topic {
  animation: home-item-rise 720ms var(--home-ease) 170ms both;
}

.home-institute-band.is-revealed .home-institute-topic:nth-child(2) { animation-delay: 225ms; }
.home-institute-band.is-revealed .home-institute-topic:nth-child(3) { animation-delay: 280ms; }
.home-institute-band.is-revealed .home-institute-topic:nth-child(4) { animation-delay: 335ms; }

.home-section-head {
  display: grid;
  gap: 10px;
  margin-bottom: clamp(28px, 3.5vw, 44px);
  max-width: 680px;
}

.home-eyebrow {
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--home-accent);
}

.home-section-head h2 {
  margin: 0;
  font-family: var(--font-editorial);
  font-size: clamp(26px, 3.1vw, 38px);
  font-weight: 600;
  line-height: 1.2;
  letter-spacing: -0.025em;
  color: var(--home-ink);
}

.home-section-head p {
  margin: 0;
  font-size: 15px;
  line-height: 1.72;
  color: var(--home-muted);
}

/* ==========================================================================
   Section 2: Gemini-Style Statement & Frameless Live Artifact Stage
   ========================================================================== */
.home-editorial-center {
  display: grid;
  justify-items: center;
  text-align: center;
  gap: 14px;
  margin-bottom: clamp(28px, 3.5vw, 40px);
}

.home-statement {
  margin: 0;
  max-width: 34ch;
  font-family: var(--font-editorial);
  font-size: clamp(26px, 3.2vw, 40px);
  font-weight: 600;
  line-height: 1.24;
  letter-spacing: -0.028em;
  color: var(--home-ink);
  text-wrap: balance;
}

.home-statement-sub {
  margin: 0;
  max-width: 62ch;
  font-size: 15px;
  line-height: 1.72;
  color: var(--home-muted);
  text-wrap: balance;
}

.home-stage-tabs {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
  border-bottom: 1px solid var(--home-hairline);
}

.home-stage-tabs[data-pill-ready='true']::before {
  content: '';
  box-sizing: border-box;
  position: absolute;
  left: 0;
  bottom: 0;
  width: calc(var(--sf-pill-w, 0px) - 24px);
  height: 2px;
  border-radius: 2px;
  transform: translate3d(calc(var(--sf-pill-x, 0px) + 12px), 0, 0);
  background: linear-gradient(90deg, var(--home-accent), var(--home-accent-bright));
  box-shadow: 0 0 10px color-mix(in srgb, var(--home-accent-bright) 48%, transparent);
  pointer-events: none;
  z-index: 2;
}

.home-stage-tabs[data-pill-animated='true']::before {
  transition:
    transform 340ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1)),
    width 300ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1));
}

.home-stage-tab {
  position: relative;
  z-index: 1;
  padding: 10px 18px 12px;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  color: var(--home-muted);
  font-size: 14px;
  font-weight: 540;
  transition: color 200ms ease;
}

.home-stage-tab:hover:not(:disabled) {
  background: transparent;
  box-shadow: none;
  transform: none;
  color: var(--home-ink);
}

.home-stage-tab.is-active {
  color: var(--home-ink);
  font-weight: 600;
}

.home-stage-tab::after {
  content: '';
  position: absolute;
  left: 14px;
  right: 14px;
  bottom: 0;
  height: 2px;
  border-radius: 2px;
  background: var(--home-accent);
  transform: scaleX(0);
  transition: transform 300ms var(--home-ease);
}

.home-stage-tab.is-active::after {
  transform: scaleX(1);
}

.home-stage-tabs[data-pill-ready='true'] .home-stage-tab::after {
  display: none;
}

.home-stage-canvas {
  max-width: 1040px;
  margin-inline: auto;
  display: grid;
  gap: 16px;
}

.home-stage-viewport {
  position: relative;
  border-radius: clamp(20px, 2.5vw, 28px);
  overflow: hidden;
  padding: clamp(22px, 3.2vw, 40px);
  display: grid;
  grid-template-columns: minmax(0, 0.92fr) minmax(0, 1.08fr);
  gap: clamp(22px, 3.4vw, 44px);
  align-items: center;
  background-color: var(--home-surface);
  background-image:
    var(--sf-pointer-spotlight),
    radial-gradient(circle at 18% 12%, rgb(56 168 133 / 11%), transparent 56%),
    radial-gradient(circle at 86% 88%, rgb(92 140 220 / 10%), transparent 54%);
  border: 1px solid var(--home-hairline);
  box-shadow: var(--home-stage-shadow);
}

.home-stage-media-mat {
  position: relative;
  height: clamp(320px, 38vw, 410px);
  display: grid;
  place-items: center;
}

.home-stage-plate-wrap {
  position: absolute;
  inset: 0;
  display: flex;
}

.home-stage-aside {
  min-width: 0;
  padding-right: 12px;
}

.home-stage-copy {
  display: grid;
  gap: 14px;
  align-content: center;
}

.home-stage-badge {
  justify-self: start;
  display: inline-flex;
  align-items: center;
  padding: 5px 12px;
  border-radius: 999px;
  background: var(--home-canvas);
  border: 1px solid var(--home-hairline-strong);
  color: var(--home-accent);
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.home-stage-copy h3 {
  margin: 0;
  font-family: var(--font-editorial);
  font-size: clamp(21px, 2.1vw, 27px);
  font-weight: 600;
  line-height: 1.28;
  letter-spacing: -0.02em;
  color: var(--home-ink);
  text-wrap: balance;
}

.home-stage-copy p {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.75;
  color: var(--home-ink-secondary);
}

.home-stage-specs {
  margin: 6px 0 0;
  padding-top: 16px;
  border-top: 1px solid var(--home-hairline);
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.home-stage-spec {
  display: grid;
  gap: 4px;
}

.home-stage-spec dt {
  padding: 0;
  border: 0;
  font-size: 11.5px;
  color: var(--home-muted);
}

.home-stage-spec dd {
  margin: 0;
  padding: 0;
  border: 0;
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 600;
  color: var(--home-ink);
  font-variant-numeric: tabular-nums;
}

.home-stage-pause {
  position: absolute;
  right: 18px;
  bottom: 18px;
  z-index: 3;
  width: 38px;
  height: 38px;
  min-height: 38px;
  padding: 0;
  border-radius: 999px;
  border: 1px solid var(--home-hairline-strong);
  background: var(--home-glass-btn-bg);
  -webkit-backdrop-filter: blur(16px);
  backdrop-filter: blur(16px);
  box-shadow: 0 6px 18px rgb(0 0 0 / 10%);
  color: var(--home-ink);
  display: inline-grid;
  place-items: center;
  transition: transform 220ms var(--home-ease), background-color 200ms ease, border-color 200ms ease;
}

.home-stage-pause:hover:not(:disabled) {
  background: var(--home-glass-btn-hover);
  border-color: var(--home-accent);
  box-shadow: 0 8px 22px rgb(0 0 0 / 14%);
  transform: scale(1.06);
}

.home-stage-pause svg {
  width: 14px;
  height: 14px;
}

.home-stage-progress {
  position: absolute;
  inset-inline: 0;
  bottom: 0;
  height: 2.5px;
  background: var(--home-hairline);
}

.home-stage-progress-fill {
  display: block;
  height: 100%;
  width: 100%;
  transform-origin: left center;
  background: linear-gradient(90deg, var(--home-accent-bright), #68a4f0);
  animation: stage-bar 6200ms linear forwards;
}

.home-stage-canvas.is-paused .home-stage-progress-fill {
  animation-play-state: paused;
}


/* Simultaneous Optical Crossfade (Zero White Flash) */
.stage-dissolve-enter-active,
.stage-dissolve-leave-active {
  transition: opacity 420ms var(--home-ease), transform 480ms var(--home-ease), filter 400ms ease;
}

.stage-dissolve-enter-from {
  opacity: 0;
  transform: scale(0.985) translateY(6px);
  filter: blur(3px);
}

.stage-dissolve-leave-to {
  opacity: 0;
  transform: scale(0.99);
  filter: blur(2px);
}

.stage-copy-enter-active,
.stage-copy-leave-active {
  transition: opacity 280ms var(--home-ease), transform 320ms var(--home-ease);
}

.stage-copy-enter-from {
  opacity: 0;
  transform: translateY(8px);
}

.stage-copy-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

/* ==========================================================================
   Section 4: Gemini-Style Unboxed Scenarios Grid
   ========================================================================== */
.home-scenario-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: clamp(28px, 3.6vw, 44px);
}

.home-scenario-item {
  display: grid;
  gap: 12px;
  align-content: start;
  padding-top: 24px;
  border-top: 1px solid var(--home-hairline);
  transition: border-color 260ms ease;
}

.home-scenario-item:hover {
  border-top-color: var(--home-hairline-strong);
}

.home-scenario-icon {
  width: 52px;
  height: 52px;
  border-radius: 16px;
  display: inline-grid;
  place-items: center;
  margin-bottom: 6px;
  transition: transform 320ms var(--home-ease);
}

.home-scenario-item:hover .home-scenario-icon {
  transform: translateY(-3px);
}

.home-scenario-icon svg {
  width: 24px;
  height: 24px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.home-scenario-icon.tone-emerald {
  background: linear-gradient(145deg, rgb(42 138 106 / 14%), rgb(42 138 106 / 5%));
  color: var(--home-accent);
}

.home-scenario-icon.tone-violet {
  background: linear-gradient(145deg, rgb(120 72 168 / 14%), rgb(120 72 168 / 5%));
  color: var(--home-plum);
}

.home-scenario-icon.tone-azure {
  background: linear-gradient(145deg, rgb(52 108 184 / 14%), rgb(52 108 184 / 5%));
  color: #2b63a8;
}

.home-shell.is-dark .home-scenario-icon.tone-azure {
  color: #82b5f8;
}

.home-scenario-icon.tone-amber {
  background: linear-gradient(145deg, rgb(176 118 32 / 14%), rgb(176 118 32 / 5%));
  color: #8a561c;
}

.home-shell.is-dark .home-scenario-icon.tone-amber {
  color: #eab676;
}

.home-scenario-tag {
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 560;
  letter-spacing: 0.04em;
  color: var(--home-muted);
}

.home-scenario-item h3 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: -0.015em;
  color: var(--home-ink);
}

.home-scenario-item p {
  margin: 0;
  font-size: 14px;
  line-height: 1.75;
  color: var(--home-ink-secondary);
}

.home-scenario-flow {
  margin-top: 6px;
  font-size: 12.5px;
  font-weight: 560;
  color: var(--home-accent);
}

/* ==========================================================================
   Section 5: Institute Profile
   ========================================================================== */
.home-institute-band {
  padding-block: clamp(56px, 7vw, 96px);
}

.home-institute-feature {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr);
  border-radius: 24px;
  background: #102b27;
  color: #fff;
  overflow: clip;
}

.home-institute-story {
  display: grid;
  align-content: center;
  justify-items: start;
  gap: clamp(18px, 2.1vw, 24px);
  padding: clamp(26px, 4.2vw, 52px);
}

.home-institute-emblem {
  display: block;
  flex: none;
  width: clamp(54px, 5.5vw, 70px);
  height: auto;
  border-radius: 50%;
  background: white;
}

.home-institute-story h2 {
  margin: 0;
  font-family: var(--font-editorial);
  font-size: clamp(30px, 3.85vw, 52px);
  font-weight: 600;
  line-height: 1.14;
  white-space: pre-line;
  text-wrap: balance;
}

.home-institute-subtitle {
  margin: 12px 0 0;
  color: #bdd5ce;
  font-size: 14px;
  line-height: 1.5;
}

.home-institute-intro {
  max-width: 42ch;
  margin: 0;
  color: #e0ebe7;
  font-size: clamp(15px, 1.35vw, 17px);
  line-height: 1.75;
}

.home-institute-milestones {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: clamp(12px, 2vw, 24px);
  width: 100%;
  margin: 0;
  padding: 0;
  border: 0;
}

.home-institute-milestones > div {
  border-top: 1px solid rgb(220 241 232 / 24%);
  padding-top: 12px;
}

.home-institute-milestones dt {
  margin: 0;
  padding: 0;
  border: 0;
  color: #a9dcc9;
  font-variant-numeric: tabular-nums;
  font-size: clamp(16px, 1.8vw, 24px);
  font-weight: 600;
  line-height: 1.2;
}

.home-institute-milestones dd {
  margin: 5px 0 0;
  padding: 0;
  border: 0;
  color: #e0ebe7;
  font-size: 13px;
  line-height: 1.55;
}

.home-institute-link {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 36px;
  color: #fff;
  font-size: 14px;
  font-weight: 650;
  text-decoration: underline;
  text-decoration-color: rgb(255 255 255 / 42%);
  text-underline-offset: 5px;
}

.home-institute-link:hover {
  color: #a9dcc9;
  text-decoration-color: currentColor;
}

.home-institute-link:focus-visible {
  outline: 2px solid #a9dcc9;
  outline-offset: 3px;
}

.home-institute-results {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 3fr);
  align-items: center;
  gap: 20px 32px;
  margin-top: clamp(24px, 3vw, 40px);
  padding: clamp(18px, 2.5vw, 32px);
  border: 1px solid var(--home-hairline);
  border-radius: 16px;
  background: var(--home-surface-subtle);
}

.home-institute-results h3,
.home-institute-topic h3 {
  margin: 0 0 8px;
  color: var(--home-ink);
  font-size: 18px;
  line-height: 1.4;
}

.home-institute-results p,
.home-institute-topic p {
  margin: 0;
  color: var(--home-ink-secondary);
  font-size: 14px;
  line-height: 1.75;
}

.home-institute-results time {
  display: block;
}

.home-institute-results a,
.home-institute-topic a {
  color: var(--home-accent);
  font-size: 13px;
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.home-institute-results a:focus-visible,
.home-institute-topic a:focus-visible {
  outline: 2px solid var(--home-accent);
  outline-offset: 3px;
}

.home-institute-metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  align-items: start;
  gap: 20px;
  margin: 0;
  padding: 0;
  border: 0;
}

.home-institute-metrics > div {
  display: flex;
  flex-direction: column-reverse;
  gap: 4px;
}

.home-institute-metrics dt,
.home-institute-metrics dd {
  margin: 0;
  padding: 0;
  border: 0;
}

.home-institute-metrics dt {
  color: var(--home-ink-secondary);
  font-size: 13px;
  line-height: 1.5;
}

.home-institute-metrics dd {
  color: var(--home-ink);
  font-size: clamp(26px, 3vw, 38px);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.1;
}

.home-institute-topics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 24px clamp(24px, 4vw, 60px);
  margin: clamp(28px, 4.2vw, 52px) 0 0;
  padding: 0;
  list-style: none;
}

.home-institute-topic {
  border-top: 1px solid var(--home-hairline-strong);
  padding-top: 14px;
}

.home-institute-topic p {
  max-width: 65ch;
}

.home-institute-topic a {
  display: inline-block;
  margin-top: 8px;
}

/* ==========================================================================
   Section 6: DeepSeek-Inspired Airy Multi-Column Footer
   ========================================================================== */
.home-footer {
  border-top: 1px solid var(--home-hairline);
  background: var(--home-surface-subtle);
  padding: clamp(44px, 5vw, 64px) 0 32px;
}

.home-footer-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.5fr) repeat(3, minmax(0, 1fr));
  gap: 32px;
  padding-bottom: 36px;
}

.home-footer-brand {
  display: grid;
  gap: 8px;
  align-content: start;
}

.home-footer-inst {
  margin: 4px 0 0;
  font-size: 13.5px;
  font-weight: 560;
  color: var(--home-ink);
}

.home-footer-sub {
  margin: 0;
  font-size: 12px;
  color: var(--home-muted);
}

.home-footer-col {
  display: grid;
  gap: 10px;
  align-content: start;
}

.home-footer-col h4 {
  margin: 0 0 2px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--home-ink);
}

.home-footer-col a {
  font-size: 13px;
  color: var(--home-muted);
  text-decoration: none;
  transition: color 180ms ease;
}

.home-footer-col a:hover {
  color: var(--home-ink);
  text-decoration: none;
}

.home-footer-bottom {
  padding-top: 22px;
  border-top: 1px solid var(--home-hairline);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--home-muted);
}

.home-footer-lang {
  min-height: 30px;
  padding: 4px 12px;
  border-radius: 999px;
  border: 1px solid var(--home-hairline-strong);
  background: transparent;
  box-shadow: none;
  color: var(--home-ink-secondary);
  font-size: 12px;
  font-weight: 520;
  transition: color 180ms ease, background-color 180ms ease;
}

.home-footer-lang:hover:not(:disabled) {
  background: var(--home-seg-bg);
  color: var(--home-ink);
  box-shadow: none;
  transform: none;
}

/* ==========================================================================
   GPU-Composited Keyframes & Reduced-Motion Discipline
   ========================================================================== */
@keyframes hero-rise {
  from {
    opacity: 0;
    transform: translateY(16px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes home-item-rise {
  from {
    opacity: 0;
    transform: translateY(20px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes aurora-drift-a {
  0% { transform: translate3d(0, 0, 0) scale(1); }
  100% { transform: translate3d(42px, 24px, 0) scale(1.08); }
}

@keyframes aurora-drift-b {
  0% { transform: translate3d(0, 0, 0) scale(1); }
  100% { transform: translate3d(-46px, 28px, 0) scale(1.06); }
}

@keyframes aurora-drift-c {
  0% { transform: translate3d(0, 0, 0) scale(1); }
  100% { transform: translate3d(28px, -22px, 0) scale(1.07); }
}

@keyframes slow-precess {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

@keyframes gentle-wobble {
  from { transform: rotate(-2.5deg); }
  to { transform: rotate(3deg); }
}

@keyframes star-pulse {
  0%, 100% { opacity: 0.14; transform: scale(0.94); }
  50% { opacity: 0.28; transform: scale(1.06); }
}

@keyframes mote-twinkle {
  0%, 100% { opacity: 0.14; transform: scale(0.85); }
  50% { opacity: 0.65; transform: scale(1.25); }
}

@keyframes stage-bar {
  from { transform: scaleX(0); }
  to { transform: scaleX(1); }
}

.home-shell.is-motion-reduced *,
.home-shell.is-motion-reduced *::before,
.home-shell.is-motion-reduced *::after {
  animation: none !important;
  transition-duration: 0.01ms !important;
}

@media (prefers-reduced-motion: reduce) {
  .home-aurora,
  .astro-ring-outer,
  .astro-orbit-group,
  .astro-center-star,
  .star-mote,
  .home-stage-progress-fill,
  .home-enter-1,
  .home-enter-2,
  .home-enter-3,
  .home-enter-4,
  .home-enter-5,
  [data-reveal].is-revealed * {
    animation: none !important;
  }

  [data-reveal],
  .home-hero.is-replay-reset .home-enter-1,
  .home-hero.is-replay-reset .home-enter-2,
  .home-hero.is-replay-reset .home-enter-3,
  .home-hero.is-replay-reset .home-enter-4,
  .home-hero.is-replay-reset .home-enter-5 {
    opacity: 1 !important;
    transform: none !important;
  }
}

/* ==========================================================================
   Responsive Breakpoints
   ========================================================================== */
@media (max-width: 980px) {
  .home-stage-viewport {
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
  }

  .home-stage-aside {
    padding-right: 0;
    padding-bottom: 24px;
  }

  .home-scenario-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 28px;
  }

  .home-footer-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 1200px) {
  .home-nav-links {
    display: none;
  }

  .home-mobile-trigger {
    display: inline-grid;
  }
}

@media (max-width: 860px) {
  .home-institute-results {
    grid-template-columns: minmax(0, 1fr);
  }

  .home-nav-wrap.is-scrolled {
    padding: 10px 12px 0;
  }

  .home-nav-wrap.is-scrolled .home-nav-bar {
    padding: 0 8px 0 14px;
  }
}

@media (max-width: 460px) {
  .home-nav-bar .home-brand-name {
    display: none;
  }

  .home-nav-bar {
    gap: 8px;
  }

  .home-nav-actions {
    gap: 5px;
  }
}

@media (max-width: 640px) {
  .home-institute-feature {
    grid-template-columns: minmax(0, 1fr);
  }

  .home-institute-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .home-institute-topics {
    grid-template-columns: minmax(0, 1fr);
  }

  .home-nav-bar {
    height: 60px;
    padding-inline: 16px;
  }

  .home-brand-name {
    font-size: 18px;
  }

  .home-lang-pill button {
    min-width: 36px;
    padding-inline: 7px;
    font-size: 11.5px;
  }

  .home-nav-cta {
    padding: 0 12px;
    font-size: 12.5px;
  }

  .home-nav-cta svg {
    display: none;
  }

  .home-hero {
    min-height: 580px;
    padding-top: 104px;
    padding-bottom: 52px;
  }

  .home-announcement {
    font-size: 11.5px;
    padding: 5px 12px;
  }

  .home-hero-title {
    gap: 12px;
  }

  .home-hero-title-main {
    font-size: clamp(32px, 8.8vw, 42px);
  }

  .home-hero-pillars {
    gap: 8px;
    font-size: 14.5px;
    line-height: 1.3;
  }

  .home-hero-pillar {
    padding: 5px 13px;
    border-radius: 999px;
    border: 1px solid var(--home-hairline);
    background: var(--home-glass-btn-bg);
    -webkit-backdrop-filter: blur(12px);
    backdrop-filter: blur(12px);
  }

  .home-hero-pillar-sep {
    display: none;
  }

  .home-hero-actions {
    width: 100%;
    flex-direction: column;
  }

  .home-pill-primary,
  .home-pill-glass {
    width: 100%;
  }

  .home-stage-viewport {
    padding: 18px;
  }

  .home-stage-media-mat {
    height: 300px;
  }

  .home-stage-specs {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .home-stage-pause {
    width: 34px;
    height: 34px;
    min-height: 34px;
    right: 12px;
    bottom: 12px;
  }

  .home-footer-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 380px) {
  .home-nav-wrap.is-scrolled {
    padding-inline: 6px;
  }

  .home-nav-bar,
  .home-nav-wrap.is-scrolled .home-nav-bar {
    padding-inline: 8px;
  }

  .home-lang-pill button {
    min-width: 29px;
    padding-inline: 4px;
  }

  .home-nav-cta {
    padding-inline: 9px;
  }
}
</style>

<style scoped src="./home-deep-space.css"></style>
