<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from '../stores/locale'

type DayPeriod = 'late_night' | 'early_morning' | 'morning' | 'noon' | 'afternoon' | 'evening' | 'night'

interface StarterCopyItem {
  headingZh: string
  headingEn: string
  subtitleZh: string
  subtitleEn: string
}

interface StoredStarterHeading {
  updatedAt: number
  day: number
  period: DayPeriod
  index: number
}

const REFRESH_WINDOW_MS = 8 * 60 * 1000
const STORAGE_KEY = 'astroagent.starter_heading.v2'

const ZH_WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'] as const
const EN_WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'] as const

const { bi } = useI18n()

function resolvePeriod(date: Date): DayPeriod {
  const minutes = date.getHours() * 60 + date.getMinutes()
  if (minutes < 5 * 60) return 'late_night'
  if (minutes < 8 * 60) return 'early_morning'
  if (minutes < 11 * 60 + 30) return 'morning'
  if (minutes < 13 * 60 + 30) return 'noon'
  if (minutes < 18 * 60) return 'afternoon'
  if (minutes < 22 * 60) return 'evening'
  return 'night'
}

function buildCopyPool(date: Date): { items: StarterCopyItem[]; periodCount: number; period: DayPeriod; day: number } {
  const day = date.getDay()
  const dayZh = ZH_WEEKDAYS[day] ?? '今天'
  const dayEn = EN_WEEKDAYS[day] ?? 'today'
  const period = resolvePeriod(date)

  const periodItems: Record<DayPeriod, StarterCopyItem[]> = {
    early_morning: [
      {
        headingZh: `${dayZh}清晨好，今天想研究什么？`,
        headingEn: `Early ${dayEn} morning — what shall we explore?`,
        subtitleZh: '开启今天的研究：查询天体、检索星表，或延续项目进度',
        subtitleEn: 'Start your day: look up targets, query catalogs, or resume a project.',
      },
      {
        headingZh: '清晨安静，先看哪份星表数据？',
        headingEn: 'A quiet morning — which catalog shall we inspect first?',
        subtitleZh: '拖入 FITS / VOTable / CSV，即刻统计字段分布与缺失值',
        subtitleEn: 'Drop in FITS, VOTable, or CSV files for instant column summaries.',
      },
      {
        headingZh: `${dayZh}早安，准备推进哪个课题？`,
        headingEn: `Good ${dayEn} morning — which topic is first on your desk?`,
        subtitleZh: '在 ADS 追踪最新天文文献，顺手整理可复用的 BibTeX 引用',
        subtitleEn: 'Track recent astrophysics papers in ADS and organize BibTeX entries.',
      },
    ],
    morning: [
      {
        headingZh: `${dayZh}上午好，今天想研究什么？`,
        headingEn: `Good ${dayEn} morning — what would you like to explore?`,
        subtitleZh: '查询天体、分析数据，或开始一次数值实验',
        subtitleEn: 'Look up an object, analyze data, or start a numerical experiment.',
      },
      {
        headingZh: `这个${dayZh}上午，先从哪颗天体查起？`,
        headingEn: `Which target shall we look up this ${dayEn} morning?`,
        subtitleZh: '检索内置星表与 Gaia DR4，所有结果自动保留溯源信息',
        subtitleEn: 'Query built-in catalogs and Gaia DR4 with full provenance preserved.',
      },
      {
        headingZh: '上午精力正好，打算攻克哪个问题？',
        headingEn: 'Fresh morning focus — which research question is up next?',
        subtitleZh: '设计一次 N 体轨道积分，先核对初始条件、单位与积分参数',
        subtitleEn: 'Design an N-body integration with reviewed initial conditions and units.',
      },
      {
        headingZh: `${dayZh}上午，想分析数据还是查文献？`,
        headingEn: `Data analysis or literature search this ${dayEn} morning?`,
        subtitleZh: '结合项目知识库与长期笔记，快速衔接上一次的研究脉络',
        subtitleEn: 'Combine project sources and research notes to pick up right where you left off.',
      },
    ],
    noon: [
      {
        headingZh: `${dayZh}中午好，顺手想查点什么？`,
        headingEn: `Good ${dayEn} midday — anything quick to look up?`,
        subtitleZh: '查一颗天体、扫一眼文献摘要，或快速校验表格字段',
        subtitleEn: 'Check a target, scan paper abstracts, or inspect table columns.',
      },
      {
        headingZh: '午间片刻，今天还在琢磨哪个方向？',
        headingEn: 'Midday check-in — what idea are you exploring today?',
        subtitleZh: '查询天体坐标、星等与别名，一键保存至科研项目留档',
        subtitleEn: 'Check coordinates, magnitudes, and aliases and save directly to your project.',
      },
      {
        headingZh: `${dayZh}午间，要整理星表还是看篇论文？`,
        headingEn: `Catalog check or paper reading this ${dayEn} noon?`,
        subtitleZh: '在 ADS 检索最新相关工作，快速比对关键结论与数据来源',
        subtitleEn: 'Search ADS for related findings and compare key conclusions and sources.',
      },
    ],
    afternoon: [
      {
        headingZh: `${dayZh}下午好，接下来研究什么？`,
        headingEn: `Good ${dayEn} afternoon — what are we working on next?`,
        subtitleZh: '查询天体、分析数据，或开始一次数值实验',
        subtitleEn: 'Look up an object, analyze data, or launch a numerical experiment.',
      },
      {
        headingZh: `这个${dayZh}下午，想先画张科学图吗？`,
        headingEn: `Ready to plot a science figure this ${dayEn} afternoon?`,
        subtitleZh: '基于 Gaia DR4 或本地数据表绘制颜色星等图与分布图，支持一键入稿',
        subtitleEn: 'Plot Gaia DR4 or local tables into publication-ready figures for your paper.',
      },
      {
        headingZh: `${dayZh}下午，要交叉匹配哪几份星表？`,
        headingEn: `Which catalogs shall we cross-match this ${dayEn} afternoon?`,
        subtitleZh: '在天文数据库与本地表之间执行只读 SQL / 空间匹配并留存快照',
        subtitleEn: 'Run read-only SQL or sky cross-matches across catalogs with saved snapshots.',
      },
      {
        headingZh: '下午时段，想推进哪项数值模拟？',
        headingEn: 'Which simulation shall we run this afternoon?',
        subtitleZh: '配置多体引力演化参数，实时跟踪轨迹、能量守恒与误差诊断',
        subtitleEn: 'Configure N-body dynamics and track orbits, energy conservation, and diagnostics.',
      },
    ],
    evening: [
      {
        headingZh: `${dayZh}晚上好，准备研究什么？`,
        headingEn: `Good ${dayEn} evening — what would you like to explore?`,
        subtitleZh: '查询天体、分析数据，或开始一次数值实验',
        subtitleEn: 'Look up an object, analyze data, or start a numerical experiment.',
      },
      {
        headingZh: '夜幕降临，今晚想观测哪片天区的数据？',
        headingEn: 'Night has fallen — which sky region shall we inspect tonight?',
        subtitleZh: '按天体名或 ICRS 坐标检索多波段星表，对比光学与近红外测光',
        subtitleEn: 'Search multi-band catalogs by object or ICRS coordinates and compare photometry.',
      },
      {
        headingZh: `这个${dayZh}晚上，想梳理哪些研究进展？`,
        headingEn: `Which research threads shall we review this ${dayEn} evening?`,
        subtitleZh: '回顾最新文献检索、实验记录与协作论文修改，延续项目主线',
        subtitleEn: 'Review recent literature, experiment logs, and collaborative paper revisions.',
      },
      {
        headingZh: `${dayZh}晚上，要查文献还是跑一组分析？`,
        headingEn: `Literature check or data run this ${dayEn} evening?`,
        subtitleZh: '拖入观测数据表即可统计分布、筛选样本并生成可复现图表',
        subtitleEn: 'Drop in observational tables for statistics, filtering, and reproducible plots.',
      },
    ],
    night: [
      {
        headingZh: `${dayZh}夜深了，今晚还想验证哪个想法？`,
        headingEn: `Late ${dayEn} night — which idea are you testing tonight?`,
        subtitleZh: '安心整理星表、核对文献或润色论文，所有结果都会自动留档',
        subtitleEn: 'Organize catalogs, verify citations, or refine drafts — every result is archived.',
      },
      {
        headingZh: `静谧的${dayZh}夜晚，从哪条线索继续？`,
        headingEn: `A quiet ${dayEn} night — which thread shall we continue?`,
        subtitleZh: '查询天体参数、检查论文引文与图表，让收尾工作井井有条',
        subtitleEn: 'Check target parameters, citations, and figures to wrap up cleanly.',
      },
      {
        headingZh: '夜间科研，还有哪组数据需要收尾？',
        headingEn: 'Late-night session — which dataset needs a final pass?',
        subtitleZh: '复核星表筛选条件与计算快照，随时生成离线备份或同步至论文',
        subtitleEn: 'Double-check table filters and snapshots, or sync outputs straight to a manuscript.',
      },
    ],
    late_night: [
      {
        headingZh: `${dayZh}深夜了，还在推演哪个问题？`,
        headingEn: `Deep into ${dayEn} night — what problem are you working through?`,
        subtitleZh: '深夜科研辛苦了，查询天体、核对数据或保存快照交给工作台协助',
        subtitleEn: 'Take it steady — let the workbench handle lookups, checks, and snapshots.',
      },
      {
        headingZh: '凌晨时分，有什么灵感先记下来查一查？',
        headingEn: 'Small hours inspiration — what shall we check right now?',
        subtitleZh: '快速验证天体坐标、检索关键论文或起草一段数值实验参数',
        subtitleEn: 'Quickly verify coordinates, pull key papers, or sketch simulation parameters.',
      },
      {
        headingZh: `${dayZh}深夜，想先把哪段分析跑完？`,
        headingEn: `Which analysis would you like to finish this ${dayEn} night?`,
        subtitleZh: '提交后台计算与数据整理任务，稍后再打开也能完整查看结果',
        subtitleEn: 'Run background analysis or compute tasks and review full results whenever you return.',
      },
    ],
  }

  const sharedItems: StarterCopyItem[] = [
    {
      headingZh: '宇宙很大，今天从哪里开始？',
      headingEn: 'The universe is vast. Where shall we begin?',
      subtitleZh: '从天体、数据到科研文献，每一个问题都是探索的起点',
      subtitleEn: 'From celestial objects to research papers, every question is a starting point.',
    },
    {
      headingZh: '今天也一起保持好奇',
      headingEn: 'Stay curious, and keep exploring',
      subtitleZh: '发现新线索，验证一个猜想，或整理已有的研究成果',
      subtitleEn: 'Find a new lead, test an idea, or organize your findings.',
    },
    {
      headingZh: '今天想探索哪片星空的数据？',
      headingEn: 'Which corner of the sky shall we explore today?',
      subtitleZh: '将星表检索、科研绘图、N 体模拟与协作论文串联在同一个工作台',
      subtitleEn: 'Connect catalog queries, plotting, N-body runs, and collaborative papers in one workspace.',
    },
    {
      headingZh: '有什么天文问题，我们可以一起验证？',
      headingEn: 'Which astronomy question shall we verify together?',
      subtitleZh: '每一条查询保留坐标、历元、筛选条件与原始文献链接，结果可追溯',
      subtitleEn: 'Every query preserves coordinates, epochs, filters, and primary source links.',
    },
  ]

  // Give timely human greetings priority on entry without dropping research suggestions.
  const weekend = day === 0 || day === 6 || (day === 5 && ['afternoon', 'evening', 'night'].includes(period))
  const startOfWeek = day === 1 && ['early_morning', 'morning'].includes(period)
  const occasionItems: StarterCopyItem[] = weekend ? [
    {
      headingZh: '周末快乐！今天想探索什么？',
      headingEn: 'Happy weekend! What would you like to explore?',
      subtitleZh: '放慢脚步，读一篇感兴趣的论文，或探索一个新的天文问题',
      subtitleEn: 'Take your time with an interesting paper or a new astronomy question.',
    },
    {
      headingZh: day === 5 ? '辛苦了一周，周末愉快！' : '愿你有个轻松愉快的周末',
      headingEn: day === 5 ? 'Have a lovely weekend!' : 'Hope you are having a lovely weekend',
      subtitleZh: '不妨整理一下科研灵感，或从一颗感兴趣的天体开始',
      subtitleEn: 'Collect your research ideas or start with an object that piques your curiosity.',
    },
    {
      headingZh: '周末的星空，藏着什么新发现？',
      headingEn: 'What discoveries await under the weekend sky?',
      subtitleZh: '查阅文献、探索星表，按自己的节奏继续研究',
      subtitleEn: 'Read, explore catalogs, and continue at your own pace.',
    },
  ] : startOfWeek ? [
    {
      headingZh: '新的一周，新的探索',
      headingEn: 'A new week, a new exploration',
      subtitleZh: '从一个新问题开始，也可以继续上周的研究',
      subtitleEn: 'Start with a fresh question or pick up last week’s research.',
    },
    {
      headingZh: '周一好！今天有什么新想法？',
      headingEn: 'Happy Monday! What is on your mind today?',
      subtitleZh: '让灵感变成一次查询、数据分析或数值实验',
      subtitleEn: 'Turn an idea into a query, an analysis, or a numerical experiment.',
    },
  ] : []

  const currentPeriodItems = periodItems[period]
  return {
    items: [...occasionItems, ...currentPeriodItems, ...sharedItems],
    periodCount: occasionItems.length || currentPeriodItems.length,
    period,
    day,
  }
}

let memoryFallback: StoredStarterHeading | null = null

function readStoredState(): StoredStarterHeading | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return memoryFallback
    const parsed = JSON.parse(raw) as Partial<StoredStarterHeading>
    if (
      typeof parsed.updatedAt === 'number'
      && typeof parsed.day === 'number'
      && typeof parsed.period === 'string'
      && typeof parsed.index === 'number'
    ) {
      return parsed as StoredStarterHeading
    }
  } catch {
    // Fall back to in-memory cache when storage is unavailable.
  }
  return memoryFallback
}

function saveStoredState(state: StoredStarterHeading) {
  memoryFallback = state
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state))
  } catch {
    // Keep the in-memory copy if browser storage rejects writes.
  }
}

function selectCopyOnEntry(): StarterCopyItem {
  const now = new Date()
  const nowMs = now.getTime()
  const { items, periodCount, period, day } = buildCopyPool(now)
  const stored = readStoredState()

  if (
    stored
    && stored.day === day
    && stored.period === period
    && stored.index >= 0
    && stored.index < items.length
    && nowMs - stored.updatedAt < REFRESH_WINDOW_MS
  ) {
    return items[stored.index]!
  }

  let nextIndex: number
  if (!stored || stored.day !== day || stored.period !== period) {
    nextIndex = Math.floor(Math.random() * periodCount)
  } else if (items.length > 1) {
    const candidates: number[] = []
    for (let i = 0; i < items.length; i += 1) {
      if (i !== stored.index) candidates.push(i)
    }
    nextIndex = candidates[Math.floor(Math.random() * candidates.length)] ?? 0
  } else {
    nextIndex = 0
  }

  saveStoredState({
    updatedAt: nowMs,
    day,
    period,
    index: nextIndex,
  })
  return items[nextIndex]!
}

const selectedCopy = selectCopyOnEntry()
const headingText = computed(() => bi(selectedCopy.headingZh, selectedCopy.headingEn))
const subtitleText = computed(() => bi(selectedCopy.subtitleZh, selectedCopy.subtitleEn))

// The editorial font is divided into unicode-range WOFF2 files. A cold reload
// can otherwise show the system serif before all glyphs for this greeting arrive.
const headingFontState = ref<'loading' | 'ready' | 'fallback'>('loading')
const editorialHeadingFont = '600 36px "Noto Serif SC Variable"'

watch(headingText, (text, _previous, onCleanup) => {
  const fonts = typeof document === 'undefined' ? undefined : document.fonts
  if (!fonts?.check || !fonts.load) {
    headingFontState.value = 'fallback'
    return
  }
  try {
    if (fonts.check(editorialHeadingFont, text)) {
      headingFontState.value = 'ready'
      return
    }
  } catch {
    headingFontState.value = 'fallback'
    return
  }

  // Reserve the title's layout while loading just the displayed glyphs.
  // If fonts are unavailable, lock to the system serif for this text rather
  // than showing a fallback and swapping to another typeface seconds later.
  headingFontState.value = 'loading'
  let active = true
  const finish = (state: 'ready' | 'fallback') => {
    if (!active) return
    active = false
    clearTimeout(timeout)
    headingFontState.value = state
  }
  const timeout = setTimeout(() => finish('fallback'), 4000)
  onCleanup(() => {
    active = false
    clearTimeout(timeout)
  })
  try {
    void fonts.load(editorialHeadingFont, text)
      .then(() => finish('ready'), () => finish('fallback'))
  } catch {
    finish('fallback')
  }
}, { immediate: true })

</script>

<template>
  <div class="starter-heading">
    <h2 :data-font-state="headingFontState">{{ headingText }}</h2>
    <p>{{ subtitleText }}</p>
  </div>
</template>

<style scoped>
.starter-heading {
  margin: auto auto 24px;
  max-width: min(760px, 100%);
  text-align: center;
  flex: none;
}

.starter-heading h2 {
  margin: 0;
  font-family: var(--font-editorial, Georgia, "Noto Serif SC", serif);
  font-size: clamp(26px, 4cqi, 36px);
  font-weight: 600;
  line-height: 1.4;
  color: var(--ink);
  text-wrap: balance;
}

.starter-heading h2[data-font-state="loading"] {
  visibility: hidden;
}

.starter-heading h2[data-font-state="fallback"] {
  font-family: "Songti SC", "Source Han Serif SC", "Noto Serif SC", Georgia, serif !important;
}

.starter-heading p {
  margin: 10px 0 0;
  font-size: 14px;
  line-height: 1.65;
  color: var(--muted);
  text-wrap: balance;
}

@container starter (max-width: 540px) {
  .starter-heading {
    margin-bottom: 16px;
  }

  .starter-heading p {
    font-size: 13px;
  }
}
</style>
