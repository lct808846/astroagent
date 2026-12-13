<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from '../stores/locale'
import ProjectIcon from './ProjectIcon.vue'

const { bi } = useI18n()
const emit = defineEmits<{ choose: [prompt: string] }>()
const expanded = ref(false)
const tasks = computed(() => [
  {
    icon: 'orbit', label: bi('天体查询', 'Object lookup'),
    prompt: bi('用 SIMBAD 查询 M45 的天体类型、常用别名和 ICRS 坐标，注明来源。',
      'Look up M45 in SIMBAD and report its type, aliases and ICRS coordinates with sources.'),
  },
  {
    icon: 'search', label: bi('星表检索', 'Catalog search'),
    prompt: bi('以 M45 为中心，在 VizieR 的 2MASS 点源星表（II/246/out）中检索 5 角分内的 50 个候选源，列出 J、H、K 星等。',
      'Search VizieR 2MASS (II/246/out) for 50 sources within 5 arcmin of M45 and list J, H and K magnitudes.'),
  },
  {
    icon: 'book', label: bi('文献检索', 'Literature'),
    prompt: bi('在 ADS 中检索双星团动力学演化的研究，按发表日期倒序列出最近 3 篇论文、主要结论和 bibcode。',
      'Find the three latest papers on the dynamical evolution of binary star clusters in ADS. Include key findings and bibcodes.'),
  },
  {
    icon: 'table', label: bi('数据分析', 'Data analysis'),
    prompt: bi('检查所附数据表的列名和单位，统计各列的缺失值，并给出数值列的中位数和四分位数。',
      'Inspect the attached table’s columns and units, count missing values and summarize numeric columns with medians and quartiles.'),
  },
  {
    icon: 'plot', label: bi('科研绘图', 'Plot a figure'),
    prompt: bi('查询 M67 中心 10 角分内的 Gaia DR3 源，用 BP−RP 和 G 星等绘制颜色星等图，亮星在上。标注筛选条件，不做成员判定。',
      'Plot Gaia DR3 BP−RP versus G for sources within 10 arcmin of M67, brightest at the top. Report filters without assuming membership.'),
  },
  {
    icon: 'compute', label: bi('N 体模拟', 'N-body simulation'),
    prompt: bi('为太阳、地球和木星设计一个为期 12 年的三体模拟，先列出初始条件、单位和积分参数供我确认。',
      'Prepare a 12-year Sun–Earth–Jupiter simulation. Show initial conditions, units and integration parameters for review.'),
  },
] as const)

const more = computed(() => [
  {
    label: bi('Gaia DR3 圆锥查询', 'Gaia DR3 cone search'),
    prompt: bi('以 ICRS 赤经 56.75 度、赤纬 24.12 度为中心，查询 5 角分内最近的 100 个 Gaia DR3 位置候选源，不估算距离。',
      'Find the nearest 100 Gaia DR3 sources within 5 arcmin of ICRS RA 56.75°, Dec 24.12° without estimating distances.'),
  },
  {
    label: bi('星表交叉匹配', 'Cross-match catalogs'),
    prompt: bi('查询天文数据库中 M67 星表在赤经 132.83 度、赤纬 11.82 度附近 3 角分内的源，并准备 2MASS 与 Gaia DR3 交叉匹配。',
      'Query M67 sources within 3 arcmin of RA 132.83°, Dec 11.82° and prepare a 2MASS and Gaia DR3 cross-match.'),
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
])
</script>

<template>
  <section class="starters" :aria-label="bi('示例问题', 'Example prompts')">
    <div class="task-grid">
      <button v-for="task in tasks" :key="task.icon" type="button" :title="task.prompt" @click="emit('choose', task.prompt)">
        <ProjectIcon :name="task.icon" />{{ task.label }}
      </button>
    </div>
    <button class="more-toggle" type="button" :aria-expanded="expanded" aria-controls="extra-prompts" @click="expanded = !expanded">
      {{ expanded ? bi('收起示例', 'Show less') : bi('查看更多示例', 'More examples') }}
      <ProjectIcon name="next" />
    </button>
    <div v-show="expanded" id="extra-prompts" class="extra-prompts">
      <button v-for="item in more" :key="item.label" type="button" :title="item.prompt" @click="emit('choose', item.prompt)">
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
  position: absolute;
  inset: 100% 0 auto;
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
