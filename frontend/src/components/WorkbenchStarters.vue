<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from '../stores/locale'
import { ApiError } from '../api'
import { catalogsApi, type CatalogEntry } from '../api/catalogs'
import { surveyFor } from '../catalogSurvey'
import StatusNotice from './StatusNotice.vue'
import ProjectIcon from './ProjectIcon.vue'

const { bi } = useI18n()
const emit = defineEmits<{ choose: [prompt: string] }>()
const expanded = ref(false)
const tasks = computed(() => [
  {
    icon: 'search', label: bi('星表检索', 'Catalog search'),
    example: 'catalog', prompt: bi('从内置星表提取 10 条记录', 'Read 10 rows from a built-in catalog'),
  },
  {
    icon: 'book', label: bi('文献检索', 'Literature'),
    prompt: bi('在 ADS 中检索双星团动力学演化的研究，按发表日期倒序列出最近 3 篇论文、主要结论和 bibcode。',
      'Find the three latest papers on the dynamical evolution of binary star clusters in ADS. Include key findings and bibcodes.'),
  },
  {
    icon: 'table', label: bi('数据分析', 'Data analysis'),
    example: 'analysis', prompt: bi('统计内置小样本', 'Summarize a small built-in sample'),
  },
  {
    icon: 'compute', label: bi('N 体模拟', 'N-body simulation'),
    prompt: bi('为太阳、地球和木星设计一个为期 12 年的三体模拟，先列出初始条件、单位和积分参数供我确认。',
      'Prepare a 12-year Sun–Earth–Jupiter simulation. Show initial conditions, units and integration parameters for review.'),
  },
  {
    icon: 'presentation', label: bi('PPT 制作', 'Create PPT'),
    prompt: bi('制作一份介绍双星团形成与动力学演化的 8 页科研汇报 PPT，包含示意图、来源和总结，生成可下载的 PPTX 文件。', 'Create an eight-slide research presentation on binary star cluster formation and dynamical evolution, with diagrams, sources, and a downloadable PPTX file.'),
  },
  {
    icon: 'document', label: bi('文档生成', 'Create documents'),
    prompt: bi('撰写一份关于 Gaia 星表在疏散星团研究中应用的简明研究笔记，包含研究背景、方法和注意事项，生成可下载的 Word 和 PDF 文档。', 'Write a concise research note on using Gaia catalogs to study open clusters, with background, methods, caveats, and downloadable Word and PDF documents.'),
  },
] as const)

const more = computed(() => [
  {
    label: bi('天体查询', 'Object lookup'),
    example: 'object', prompt: bi('查看内置星表中的天体位置', 'Look up an object in a built-in catalog'),
  },
  {
    label: bi('科研绘图', 'Plot a figure'),
    example: 'plot', prompt: bi('用内置星表绘制散点图', 'Plot a built-in catalog'),
  },
  {
    label: bi('表格制作', 'Create spreadsheets'),
    prompt: bi('制作一份可下载的 Excel 星团观测记录模板，包含目标名称、坐标、历元、视差、自行、单位和数据来源，预留空白记录，不编造观测数据。', 'Create a downloadable Excel observing log template with target, coordinates, epoch, parallax, proper motion, units, and provenance. Leave data rows blank rather than inventing observations.'),
  },
  {
    label: bi('交互页面生成', 'Create an interactive page'),
    prompt: bi('生成一个可交互的 H-R 图教学页面，支持调整恒星温度和光度，标明单位与示意性质，交付 HTML 文件。', 'Create an interactive H-R diagram teaching page with temperature and luminosity controls, units, and illustrative-data labels. Deliver an HTML file.'),
  },
  {
    label: bi('Gaia DR4 圆锥查询', 'Gaia DR4 cone search'),
    prompt: bi('以 ICRS 赤经 56.75 度、赤纬 24.12 度为中心，查询 5 角分内最近的 100 个 Gaia DR4 位置候选源，不估算距离。',
      'Find the nearest 100 Gaia DR4 sources within 5 arcmin of ICRS RA 56.75°, Dec 24.12° without estimating distances.'),
  },
  {
    label: bi('星表交叉匹配', 'Cross-match catalogs'),
    example: 'match', prompt: bi('查找有匹配结果的星表对', 'Find catalogs with matching sources'),
  },
  {
    label: bi('查看论文进展', 'Manuscript progress'),
    prompt: bi('概括我最新的协作论文，并按时间列出修改人、修改文件和主要变化。',
      'Summarize my latest collaborative paper and list edits by time, author and file.'),
  },
  {
    label: bi('投稿前检查', 'Pre-submission check'),
    prompt: bi('检查协作论文中的未定义引文、未定义标签、缺失插图和残留占位符。',
      'Check my manuscript for undefined citations, undefined labels, missing figures and placeholders.'),
  },
] as const)

const preparing = ref(false)
const error = ref('')
const refFor = (entry: CatalogEntry) => ({ catalog_id: entry.id, version: entry.latest_version })
const labelFor = (entry: CatalogEntry) => 'cat.' + entry.key + ' v' + entry.latest_version
const target = (entry: CatalogEntry) => (entry.target_name || (entry.name + ' ' + entry.key)
  .match(/(?:ngc|ic|m)[ _-]*\d+/i)?.[0] || '').replace(/[ _-]/g, '').toLowerCase()

async function matchingPrompt(entries: CatalogEntry[]) {
  const pairs = entries.flatMap((a, i) => entries.slice(i + 1).map(b => ({
    a, b, priority: (target(a) && target(a) === target(b) ? 4 : 0)
      + (surveyFor(a).id !== surveyFor(b).id ? 2 : 0),
  }))).sort((a, b) => b.priority - a.priority)
  const check = async (a: CatalogEntry, b: CatalogEntry, leftRows: number, rightRows: number) => {
    const payload = {
      left: { ...refFor(a), selection: { row_limit: leftRows, descending: false, offset: 0, page_size: 50 } },
      right: { ...refFor(b), selection: { row_limit: rightRows, descending: false, offset: 0, page_size: 50 } },
      radius_arcsec: 2, offset: 0,
    }
    try {
      const result = await catalogsApi.match(payload)
      if (!result.matched) return ''
      const sameSource = a.id === b.id
      return bi(
        (sameSource
          ? '当前已检查的不同星表样本没有匹配结果。请用真实内置星表 ' + labelFor(a) + ' 的前 ' + leftRows + ' 行与前 ' + rightRows + ' 行作同源交叉匹配演示（不是独立巡天比对）。'
          : '请用真实内置星表 ' + labelFor(a) + ' 的前 ' + leftRows + ' 行与 ' + labelFor(b) + ' 的前 ' + rightRows + ' 行做位置交叉匹配。')
          + '使用 2 角秒半径，调用星表统计匹配工具统计实际匹配数，并生成同参数匹配卡片供用户查看角距离。匹配参数：' + JSON.stringify(payload) + '。不直接认定为同一天体。',
        (sameSource
          ? 'No match was found in the checked samples of distinct catalogs. Demonstrate a same-source cross-match using the first ' + leftRows + ' and first ' + rightRows + ' rows of ' + labelFor(a) + ' (not an independent survey comparison).'
          : 'Cross-match the first ' + leftRows + ' rows of ' + labelFor(a) + ' with the first ' + rightRows + ' rows of ' + labelFor(b) + '.')
          + ' Use a 2 arcsec radius, report actual match counts, and prepare the matching card with these exact parameters for the user to inspect separations: ' + JSON.stringify(payload) + '. Do not identify sources solely by positional matches.')
    } catch (cause) {
      if (!(cause instanceof ApiError) || ![404, 422].includes(cause.status)) throw cause
      return ''
    }
  }
  for (const { a, b } of pairs.slice(0, 8)) {
    const prompt = await check(a, b, 5000, 5000)
    if (prompt) return prompt
  }
  // A sparse local installation may not contain overlapping catalogs. Two
  // explicitly identified, overlapping samples demonstrate the actual matcher
  // without inventing a second survey or altering the stored rows.
  for (const entry of entries.slice(0, 12)) {
    const { data } = await catalogsApi.detail(entry.id, entry.latest_version)
    if (!data.coordinates || data.row_count < 2) continue
    const first = Math.min(50, data.row_count)
    const second = Math.min(20, first - 1)
    const prompt = await check(entry, entry, first, second)
    if (prompt) return prompt
  }
  return ''
}

async function examplePrompt(kind: string) {
  const entries: CatalogEntry[] = []
  for (let page = 1; page <= 4; page++) {
    const result = await catalogsApi.list({ asset_type: 'catalog', allow_model_summary: true, page })
    entries.push(...result.items.filter(item => item.policy.allow_model_summary))
    if (!result.has_more) break
  }
  // Built-in historical releases are valid sources, with their actual
  // versions named. Prefer row-authorized catalogs for facts about objects.
  const rank = (item: CatalogEntry) => Number(item.policy.allow_model_rows) * 2 + Number(surveyFor(item).id === 'Gaia DR4')
  entries.sort((a, b) => rank(b) - rank(a))
  if (kind === 'match') return matchingPrompt(entries.slice(0, 60))
  for (const entry of entries.slice(0, 12)) {
    const { data } = await catalogsApi.detail(entry.id, entry.latest_version)
    if (!data.row_count) continue
    const prefix = bi('仅使用内置天文数据库的 ', 'Use only the built-in catalog ') + labelFor(entry)
    const coords = data.coordinates
    if (kind === 'object' && coords && data.source_id_column) {
      const columns = [data.source_id_column, coords.longitude, coords.latitude]
      const query = {
        columns, row_limit: 1,
        conditions: [{ column: coords.longitude, operator: 'is_not_null' }, { column: coords.latitude, operator: 'is_not_null' }],
      }
      const consent = entry.policy.allow_model_rows
        ? bi('从真实结果列出标识和坐标。', 'Report the identifier and coordinates from the returned row.')
        : bi('此表仅允许模型读取摘要，不向模型返回原始行；请提供天文数据库详情链接。', 'This catalog permits model summaries only. Do not return raw rows to the model; provide the catalog detail link.')
      return prefix + bi('，用 query_database_catalogs 直接查询第一条坐标有效的天体，返回查询结果，注明参考系、历元和来源，不插入手动查询表单。筛选参数：', '. Use query_database_catalogs to query the first object with valid coordinates and return the results with frame, epoch and provenance, without a manual query form. Query parameters: ') + JSON.stringify(query) + '。' + consent
    }
    if (kind === 'catalog') return prefix + bi('，用 query_database_catalogs 直接查询前 10 行，在回答中展示授权结果，说明各列名称和单位，不插入手动查询表单。若不允许模型读取原始行，仅报告授权摘要并给出星表详情链接。', '. Use query_database_catalogs to read the first 10 rows and present authorized results with column names and units, without a manual query form. For summary-only catalogs, report the authorized summary and provide the catalog detail link.')
    const names = (data.columns || []).filter(column => ['integer', 'number'].includes(column.kind)).map(column => column.name)
    const isCmd = names.includes('bp_rp') && names.includes('phot_g_mean_mag')
    const axes = isCmd
      ? ['bp_rp', 'phot_g_mean_mag'] : coords && names.includes(coords.longitude) && names.includes(coords.latitude)
        ? [coords.longitude, coords.latitude] : names.filter(name => name !== data.source_id_column).slice(0, 2)
    if (axes.length < 2 || !axes[0] || !axes[1]) continue
    const [x, y] = axes
    if (kind === 'analysis') return prefix + bi('，取前 50 行，用星表统计工具计算两列的有效值数量、中位数和范围，注明单位。列名：', '. Compute counts, medians and ranges with units using catalog statistics on the first 50 rows for ') + axes.join(', ')
    if (kind === 'plot') {
      const plot = { kind: isCmd ? 'cmd' : 'scatter', x, y, selection: { row_limit: 500 } }
      return prefix + bi('，用 prepare_shared_catalog_action 准备科研绘图卡片，读取前 500 行公开星表数据（无需附件），在卡片中绘制下述图表。不得将仅允许摘要的原始行传给模型。令 action=query，statistics 为下列参数：', '. Use prepare_shared_catalog_action for a science plot card of the first 500 built-in rows (no attachment required). Keep summary-only rows out of model output. Set action=query and statistics to: ') + JSON.stringify(plot)
    }
  }
  return ''
}

async function choose(item: { prompt: string; example?: string }) {
  if (preparing.value) return
  if (!item.example) return emit('choose', item.prompt)
  preparing.value = true
  error.value = ''
  try {
    const prompt = await examplePrompt(item.example)
    if (prompt) emit('choose', prompt)
    else error.value = item.example === 'match'
      ? bi('当前可用样本中未找到 2 角秒内有匹配的星表对。', 'No sampled catalog pair matched within 2 arcsec.')
      : bi('当前没有适合此示例的可读星表。', 'No readable catalog fits this example.')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : bi('无法读取星表。', 'Could not read catalogs.')
  } finally { preparing.value = false }
}
</script>

<template>
  <section class="starters" :aria-label="bi('示例问题', 'Example prompts')">
    <StatusNotice v-if="error" :title="bi('示例暂不可用', 'Example unavailable')" :message="error" @dismiss="error = ''" />
    <small v-if="preparing" role="status">{{ bi('正在核对星表…', 'Checking catalogs…') }}</small>
    <div class="task-grid">
      <button v-for="task in tasks" :key="task.icon" type="button" :title="task.prompt" :disabled="preparing" @click="choose(task)">
        <ProjectIcon :name="task.icon" />{{ task.label }}
      </button>
    </div>
    <button class="more-toggle" type="button" :aria-expanded="expanded" aria-controls="extra-prompts" @click="expanded = !expanded">
      {{ expanded ? bi('收起示例', 'Show less') : bi('查看更多示例', 'More examples') }}
      <ProjectIcon name="next" />
    </button>
    <div v-show="expanded" id="extra-prompts" class="extra-prompts">
      <button v-for="item in more" :key="item.label" type="button" :title="item.prompt" :disabled="preparing" @click="choose(item)">
        {{ item.label }}
      </button>
      <RouterLink :to="{ path: '/catalogs', query: { mode: 'sql' } }">{{ bi('打开 SQL 查询', 'Open SQL editor') }} ↗</RouterLink>
    </div>
  </section>
</template>

<style scoped>
.starters {
  position: relative;
  width: min(100%, 680px);
  margin: 20px auto auto;
  flex: none;
  text-align: center;
}
.task-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.starters button, .extra-prompts a {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--muted);
  font-size: 13px;
  font-weight: 500;
  min-height: 36px;
  padding: 6px 10px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-control);
  box-shadow: none;
  text-decoration: none;
}
.task-grid button {
  color: var(--ink);
  font-size: 14px;
  min-height: 46px;
  background: var(--surface-glass-card);
  border-color: var(--line);
}
.task-grid .project-icon { color: var(--accent); }
.starters :is(button, a):hover {
  color: var(--accent);
  border-color: color-mix(in srgb, var(--accent) 32%, transparent);
  background: var(--accent-soft);
}
.more-toggle { margin-top: 12px; }
.more-toggle .project-icon { width: 14px; transform: rotate(90deg); }
.more-toggle[aria-expanded="true"] .project-icon { transform: rotate(-90deg); }
.extra-prompts {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  padding-bottom: 12px;
}
@container starter (max-width: 540px) {
  .task-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .task-grid button { padding-inline: 4px; font-size: 13px; gap: 6px; }
  .starters { margin-top: 14px; }
}
</style>
