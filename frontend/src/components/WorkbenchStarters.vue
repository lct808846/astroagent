<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from '../stores/locale'
import ProjectIcon from './ProjectIcon.vue'

const { bi } = useI18n()
const emit = defineEmits<{ choose: [prompt: string] }>()
const expanded = ref(false)

// Example prompts describe the user's goal, not the current installation's
// catalog IDs or implementation details. The Agent discovers available data
// and checks the current account's permissions only when the user sends one.
const tasks = computed(() => [
  {
    icon: 'search', label: bi('星表检索', 'Catalog search'),
    prompt: bi('天文数据库里有哪些星表？介绍几张可用星表，并任选一张展示 10 条实际记录。若只能查看摘要，就介绍数据内容和来源。',
      'What star catalogs are available in the astronomy database? Introduce a few and show 10 actual records from one; if only a summary is permitted, describe the data and its source.'),
  },
  {
    icon: 'book', label: bi('文献检索', 'Literature'),
    prompt: bi('帮我查找近几年关于双星团形成与演化的 3 篇研究论文，简要介绍主要结论，并附上文献来源。',
      'Find three recent research papers on binary star cluster formation and evolution. Summarize their main findings and include source links.'),
  },
  {
    icon: 'table', label: bi('数据分析', 'Data analysis'),
    prompt: bi('从天文数据库中挑选一张适合分析的星表，查看实际字段，统计 50 条样本的有效值数量、中位数和范围，并说明结果及单位。',
      'Choose an available star catalog suitable for analysis, inspect its actual fields, and summarize valid counts, medians and ranges for a 50-row sample, with units and interpretation.'),
  },
  {
    icon: 'compute', label: bi('N 体模拟', 'N-body simulation'),
    prompt: bi('运行一个太阳、地球和木星的三体模拟，展示 12 年内的轨道演化，并说明初始条件、单位和计算结果。',
      'Run a 12-year simulation of the Sun, Earth and Jupiter. Show their orbital evolution, initial conditions, units and results.'),
  },
  {
    icon: 'presentation', label: bi('PPT 制作', 'Create PPT'),
    prompt: bi('帮我制作一份 5 页的双星团科研介绍 PPT，解释什么是双星团、形成机制和研究意义，配上合适的示意图，生成可下载的 PPTX。',
      'Create a five-slide research introduction to binary star clusters, explaining what they are, how they form and why they matter, with helpful illustrations and a downloadable PPTX.'),
  },
  {
    icon: 'document', label: bi('文档生成', 'Create documents'),
    prompt: bi('帮我制作一份疏散星团观测与研究入门指南，包含研究方法、常用数据来源和注意事项，生成可下载的 Word 和 PDF 文档。',
      'Create a beginner’s guide to observing and studying open clusters, including research methods, common data sources and caveats. Deliver Word and PDF documents.'),
  },
] as const)

const more = computed(() => [
  {
    label: bi('天体查询', 'Object lookup'),
    prompt: bi('帮我查询昴星团（M45）的基本信息，包括位置、距离和数据来源；不能核实的信息请说明。',
      'Look up the Pleiades (M45), including its position, distance and sources. Flag facts that cannot be verified.'),
  },
  {
    label: bi('科研绘图', 'Plot a figure'),
    prompt: bi('从天文数据库中找一张适合绘图的星表，选择真实且有科学意义的数值字段，绘制散点图，标明单位和有效数据点数。',
      'Find a suitable catalog in the astronomy database and plot actual, scientifically meaningful numeric fields as a scatter plot, with units and valid point count.'),
  },
  {
    label: bi('表格制作', 'Create spreadsheets'),
    prompt: bi('制作一份可下载的 Excel 星团观测记录模板，包含目标名称、坐标、视差、自行、单位和数据来源，预留空白记录。',
      'Create a downloadable Excel observing log with target, coordinates, parallax, proper motion, units and data source. Leave observation rows blank.'),
  },
  {
    label: bi('交互页面生成', 'Create an interactive page'),
    prompt: bi('制作一个可交互的 H-R 图页面，可以调整恒星的温度与光度，标明单位和示意用途，并生成 HTML 文件。',
      'Create an interactive H-R diagram with temperature and luminosity controls, units and illustrative-data labels. Deliver an HTML file.'),
  },
  {
    label: bi('星表交叉匹配', 'Cross-match catalogs'),
    prompt: bi('查看当前有哪些星表，找出覆盖同一天区的两张星表，尝试以 2 角秒半径交叉匹配，报告实际匹配数量；如果没有合适星表，请如实说明。',
      'Discover two available catalogs covering an overlapping sky region, try a 2 arcsec positional cross-match and report actual matches. Explain if no suitable pair is available.'),
  },
] as const)

function choose(item: { prompt: string }) {
  emit('choose', item.prompt)
}
</script>

<template>
  <section class="starters" :aria-label="bi('示例问题', 'Example prompts')">
    <div class="task-grid">
      <button v-for="task in tasks" :key="task.icon" type="button" :title="task.prompt" @click="choose(task)">
        <ProjectIcon :name="task.icon" />{{ task.label }}
      </button>
    </div>
    <button class="more-toggle" type="button" :aria-expanded="expanded" aria-controls="extra-prompts" @click="expanded = !expanded">
      {{ expanded ? bi('收起示例', 'Show less') : bi('查看更多示例', 'More examples') }}
      <ProjectIcon name="next" />
    </button>
    <Transition name="starter-extra">
      <div v-show="expanded" id="extra-prompts" class="extra-prompts">
        <button v-for="item in more" :key="item.label" type="button" :title="item.prompt" @click="choose(item)">
          {{ item.label }}
        </button>
      </div>
    </Transition>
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
.more-toggle { margin-top: 12px; min-inline-size: 154px; }
.more-toggle .project-icon { width: 14px; transform: rotate(90deg); }
.more-toggle[aria-expanded="true"] .project-icon { transform: rotate(-90deg); }
.extra-prompts {
  /* Keep the vertically centered heading, composer and primary examples
     independent of these additional rows. The workbench's scroll area can
     still expose the anchored rows on a short viewport. */
  position: absolute;
  inset-inline: 0;
  top: calc(100% + 8px);
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  padding-bottom: 12px;
}
.starter-extra-enter-active, .starter-extra-leave-active {
  transition: opacity 180ms ease, transform 220ms var(--ease-out, ease);
}
.starter-extra-enter-from, .starter-extra-leave-to {
  opacity: 0;
  transform: translateY(-5px);
}
:global([data-motion='reduced']) :is(.starter-extra-enter-active, .starter-extra-leave-active),
:global([data-motion='off']) :is(.starter-extra-enter-active, .starter-extra-leave-active) {
  transition: none;
}
@media (prefers-reduced-motion: reduce) {
  .starter-extra-enter-active, .starter-extra-leave-active { transition: none; }
}
@container starter (max-width: 540px) {
  .task-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .task-grid button { padding-inline: 4px; font-size: 13px; gap: 6px; }
  .starters { margin-top: 14px; }
}
</style>
