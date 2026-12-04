<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { papersApi, type PaperSummary } from '../api/papers'
import { plottingApi, type PlotOperation } from '../api/plotting'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import type { PaperWorkbenchCard } from '../types'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const props = defineProps<{
  card: PaperWorkbenchCard
  projectId?: string
}>()

const { bi } = useI18n()
const projectsStore = useProjects()

const papers = ref<PaperSummary[]>([])
const loadingPapers = ref(false)
const plotRuns = ref<PlotOperation[]>([])
const resolvedPlotProjectId = ref(props.card.plot_project_id || props.projectId || '')

const selectedPaperId = ref(props.card.paper_id || '')
const targetFile = ref(props.card.target_file || (props.card.action === 'sync_bibtex' ? 'references.bib' : 'main.tex'))
const insertMode = ref<'append' | 'before_end_document' | 'review_suggestion'>(
  props.card.insert_mode || 'before_end_document',
)
const selectedPlotRunId = ref(props.card.plot_run_id || '')
const plotFileName = ref<'figure.pdf' | 'figure.png'>(props.card.plot_file_name || 'figure.pdf')
const figureTargetPath = ref(props.card.figure_target_path || '')
const bibtexDraft = ref(props.card.bibtex_entries || '')
const latexDraft = ref(props.card.latex_snippet || '')
const commentBodyDraft = ref(props.card.comment_body || '')
const newPaperTitle = ref(props.card.new_paper_title || '')
const templateKey = ref<'aa' | 'zh_astro'>(props.card.template_key || 'aa')

const expanded = ref(true)
const busy = ref(false)
const applied = ref(false)
const appliedPaperId = ref('')
const appliedPaperTitle = ref('')
const appliedMessage = ref('')
const error = ref('')
const toast = ref('')

const actionBadge = computed(() => {
  switch (props.card.action) {
    case 'sync_bibtex':
      return bi('BibTeX 同步', 'BibTeX Sync')
    case 'insert_latex_draft':
      return bi('LaTeX 入稿', 'LaTeX Draft')
    case 'attach_plot_figure':
      return bi('科研图表入稿', 'Attach Figure')
    case 'post_review_note':
      return bi('发送审阅批注', 'Review Note')
    case 'create_paper_from_research':
      return bi('一键起稿新论文', 'New Paper Draft')
    default:
      return bi('论文协作', 'Paper Studio')
  }
})

const selectedPaper = computed(() => papers.value.find(p => p.id === selectedPaperId.value) || null)
const canWriteSelected = computed(
  () => selectedPaper.value?.role === 'owner' || selectedPaper.value?.role === 'editor',
)

const paperOptions = computed<UiSelectOption<string>[]>(() =>
  papers.value.map(p => ({
    value: p.id,
    label: `${p.title} (${p.main_file} · ${p.role === 'reviewer' ? bi('仅审阅', 'Reviewer') : bi('可编辑', 'Writable')})`,
  })),
)

const insertModeOptions = computed<UiSelectOption<'before_end_document' | 'append' | 'review_suggestion'>[]>(() => {
  const opts: UiSelectOption<'before_end_document' | 'append' | 'review_suggestion'>[] = []
  if (canWriteSelected.value || !selectedPaper.value) {
    opts.push(
      { value: 'before_end_document', label: bi('插入 \\end{document} 之前', 'Before \\end{document}') },
      { value: 'append', label: bi('追加至文件末尾', 'Append to end of file') },
    )
  }
  opts.push({ value: 'review_suggestion', label: bi('发为多人审阅改写建议', 'Post as Review Suggestion') })
  return opts
})

const templateOptions = computed<UiSelectOption<'aa' | 'zh_astro'>[]>(() => [
  { value: 'aa', label: 'Astronomy & Astrophysics (A&A)' },
  { value: 'zh_astro', label: bi('中文天文科研论文（XeLaTeX）', 'Chinese Astronomy (XeLaTeX)') },
])

const plotFormats = [
  { value: 'figure.pdf', label: () => bi('矢量 PDF（figure.pdf，期刊推荐）', 'Vector PDF (figure.pdf)') },
  { value: 'figure.png', label: () => bi('高清位图 PNG（figure.png）', 'High-Res PNG (figure.png)') },
] as const

const selectedPlotRun = computed(() => plotRuns.value.find(op => op.id === selectedPlotRunId.value))
const plotFormatOptions = computed<UiSelectOption<'figure.pdf' | 'figure.png'>[]>(() =>
  plotFormats
    .filter(item => !selectedPlotRun.value || selectedPlotRun.value.files?.includes(item.value))
    .map(item => ({ value: item.value, label: item.label() })),
)

watch(plotFormatOptions, options => {
  const first = options[0]
  if (first && !options.some(item => item.value === plotFileName.value)) plotFileName.value = first.value
})

watch(selectedPaper, paper => {
  if (paper?.role === 'reviewer' && props.card.action === 'insert_latex_draft') {
    insertMode.value = 'review_suggestion'
  }
})

const plotRunOptions = computed<UiSelectOption<string>[]>(() =>
  plotRuns.value.map(op => {
    const title = op.proposal?.title || op.id.slice(0, 8)
    const files = op.files?.join(', ') || ''
    return {
      value: op.id,
      label: files ? `${title} (${files})` : title,
    }
  }),
)

const submitLabel = computed(() => {
  if (busy.value) return bi('正在同步…', 'Syncing…')
  switch (props.card.action) {
    case 'sync_bibtex':
      return bi('去重写入 .bib', 'Append to .bib')
    case 'insert_latex_draft':
      return insertMode.value === 'review_suggestion'
        ? bi('发为审阅建议', 'Post Suggestion')
        : bi('同步写入论文', 'Sync to Paper')
    case 'attach_plot_figure':
      return bi('导入图表并写入代码', 'Import Figure & Insert LaTeX')
    case 'post_review_note':
      return bi('发送至论文审阅', 'Send Review Note')
    case 'create_paper_from_research':
      return bi('一键创建协作论文', 'Create Collaborative Paper')
    default:
      return bi('确认执行', 'Confirm')
  }
})

const canSubmit = computed(() => {
  if (busy.value || applied.value) return false
  if (props.card.action === 'create_paper_from_research') return true
  if (!selectedPaperId.value) return false
  if (props.card.action === 'sync_bibtex') return canWriteSelected.value && Boolean(bibtexDraft.value.trim())
  if (props.card.action === 'attach_plot_figure') {
    return canWriteSelected.value && Boolean(resolvedPlotProjectId.value && selectedPlotRun.value?.files?.includes(plotFileName.value))
  }
  if (props.card.action === 'insert_latex_draft') {
    if (insertMode.value !== 'review_suggestion' && !canWriteSelected.value) return false
    return Boolean(latexDraft.value.trim())
  }
  if (props.card.action === 'post_review_note') return Boolean(commentBodyDraft.value.trim())
  return true
})

async function loadTargets() {
  loadingPapers.value = true
  try {
    const res = await papersApi.list({ scope: 'all' })
    papers.value = res.papers
    if (!selectedPaperId.value && res.papers.length === 1) {
      selectedPaperId.value = res.papers[0]!.id
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('读取论文列表失败。', 'Failed to load papers.')
  } finally {
    loadingPapers.value = false
  }

  if (props.card.action === 'attach_plot_figure' || props.card.plot_run_id) {
    let pid = resolvedPlotProjectId.value || projectsStore.activeProjectId || projectsStore.defaultProjectId || ''
    if (!pid) {
      try {
        pid = (await projectsStore.ensureDefault()).id
      } catch (err) {
        error.value = err instanceof Error ? err.message : bi('读取绘图项目失败。', 'Failed to load plot project.')
      }
    }
    resolvedPlotProjectId.value = pid
    if (pid) {
      try {
        const page = await plottingApi.page(pid)
        const runs = (page.operations || []).filter(
          op => op.kind === 'run' && op.state === 'completed' &&
            plotFormats.some(format => op.files?.includes(format.value)),
        )
        plotRuns.value = runs
        if (!runs.some(run => run.id === selectedPlotRunId.value) && runs.length) {
          selectedPlotRunId.value = runs[0]!.id
        }
      } catch (err) {
        error.value = err instanceof Error ? err.message : bi('读取科研绘图失败。', 'Failed to load plots.')
      }
    }
  }
}

async function copyPreview() {
  const content = props.card.action === 'sync_bibtex'
    ? bibtexDraft.value
    : props.card.action === 'post_review_note'
      ? commentBodyDraft.value
      : latexDraft.value
  if (!content.trim()) return
  try {
    await navigator.clipboard.writeText(content)
    toast.value = bi('已复制到剪贴板。', 'Copied to clipboard.')
  } catch {
    error.value = bi('剪贴板复制被浏览器阻止。', 'Clipboard copy was blocked.')
  }
}

async function confirmSync() {
  if (!canSubmit.value) return
  busy.value = true
  error.value = ''
  try {
    if (props.card.action === 'create_paper_from_research') {
      const created = await papersApi.createFromResearch({
        title: newPaperTitle.value.trim(),
        description: props.card.new_paper_description || props.card.summary || '',
        template_key: templateKey.value,
        project_id: props.projectId || projectsStore.activeProjectId || null,
        latex_snippet: latexDraft.value,
        bibtex_entries: bibtexDraft.value,
        plot_project_id: selectedPlotRunId.value ? resolvedPlotProjectId.value : null,
        plot_run_id: selectedPlotRunId.value || null,
        plot_file_name: plotFileName.value,
        figure_target_path: figureTargetPath.value.trim(),
        figure_caption: props.card.figure_caption || '',
        figure_label: props.card.figure_label || '',
      })
      applied.value = true
      appliedPaperId.value = created.paper.id
      appliedPaperTitle.value = created.paper.title
      appliedMessage.value = bi(`已创建协作论文《${created.paper.title}》。`, `Created paper "${created.paper.title}".`)
      toast.value = appliedMessage.value
    } else {
      const res = await papersApi.applyHandoff(selectedPaperId.value, {
        action: props.card.action,
        target_file: targetFile.value.trim() || 'main.tex',
        bibtex_entries: bibtexDraft.value,
        latex_snippet: latexDraft.value,
        insert_mode: insertMode.value,
        quote_text: props.card.quote_text || '',
        comment_body: commentBodyDraft.value || props.card.summary || props.card.title,
        comment_kind: props.card.comment_kind || 'comment',
        plot_project_id: resolvedPlotProjectId.value || null,
        plot_run_id: selectedPlotRunId.value || null,
        plot_file_name: plotFileName.value,
        figure_target_path: figureTargetPath.value.trim(),
        figure_caption: props.card.figure_caption || '',
        figure_label: props.card.figure_label || '',
      })
      applied.value = true
      appliedPaperId.value = res.paper_id
      appliedPaperTitle.value = res.paper_title
      appliedMessage.value = res.message
      toast.value = res.message
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('同步至论文协作失败。', 'Paper handoff failed.')
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  void loadTargets()
})
</script>

<template>
  <section class="chat-paper-card" :class="{ 'is-applied': applied }">
    <SuccessToast v-model:message="toast" />
    <StatusNotice
      v-if="error"
      :title="bi('论文同步未完成', 'Paper Sync Failed')"
      :message="error"
      @dismiss="error = ''"
    />

    <header class="chat-paper-head">
      <div class="chat-paper-head-left">
        <span class="ui-pill ui-pill-gaia">{{ actionBadge }}</span>
        <strong>{{ card.title }}</strong>
        <span v-if="applied" class="ui-pill ui-pill-success">✓ {{ bi('已同步', 'Synced') }}</span>
      </div>
      <button
        type="button"
        class="paper-ghost-btn"
        @click="expanded = !expanded"
      >
        {{ expanded ? bi('收起', 'Collapse') : bi('展开核对', 'Inspect') }}
      </button>
    </header>

    <p v-if="card.summary" class="chat-paper-summary">{{ card.summary }}</p>

    <div v-if="expanded" class="chat-paper-body">
      <!-- Target Paper Selector (all actions except create_paper_from_research) -->
      <div v-if="card.action !== 'create_paper_from_research'" class="chat-paper-grid">
        <label class="chat-paper-field">
          <span>{{ bi('目标协作论文', 'Target Paper') }}</span>
          <UiSelect
            v-if="paperOptions.length"
            v-model="selectedPaperId"
            :options="paperOptions"
            :disabled="applied || busy"
            variant="compact"
            :placeholder="bi('选择目标论文…', 'Select target paper…')"
            :aria-label="bi('选择目标协作论文', 'Select target collaborative paper')"
          />
          <div v-else class="chat-paper-empty-hint">
            {{ loadingPapers ? bi('正在读取论文清单…', 'Loading papers…') : bi('暂无协作论文，可先前往「论文协作」创建。', 'No collaborative papers yet.') }}
          </div>
        </label>

        <label class="chat-paper-field">
          <span>{{ bi('目标文件', 'Target File') }}</span>
          <input
            v-model="targetFile"
            type="text"
            class="mono"
            :disabled="applied || busy"
            :placeholder="card.action === 'sync_bibtex' ? 'references.bib' : 'main.tex'"
          />
        </label>
      </div>

      <!-- Create Paper Options -->
      <div v-else class="chat-paper-grid">
        <label class="chat-paper-field">
          <span>{{ bi('新建论文标题（可留空自动命名）', 'Paper Title (optional)') }}</span>
          <input
            v-model="newPaperTitle"
            type="text"
            :disabled="applied || busy"
            :placeholder="bi('留空将按模板与日期自动命名', 'Auto-named if left blank')"
          />
        </label>

        <label class="chat-paper-field">
          <span>{{ bi('LaTeX 模板', 'LaTeX Template') }}</span>
          <UiSelect
            v-model="templateKey"
            :options="templateOptions"
            :disabled="applied || busy"
            variant="compact"
            :aria-label="bi('选择新建论文模板', 'Select paper template')"
          />
        </label>
      </div>

      <!-- Insert Mode for insert_latex_draft -->
      <div v-if="card.action === 'insert_latex_draft'" class="chat-paper-grid is-single">
        <label class="chat-paper-field">
          <span>{{ bi('写入方式', 'Write Mode') }}</span>
          <UiSelect
            v-model="insertMode"
            :options="insertModeOptions"
            :disabled="applied || busy"
            variant="compact"
            :aria-label="bi('选择 LaTeX 写入方式', 'Select LaTeX write mode')"
          />
        </label>
      </div>

      <!-- Plot Run Picker for attach_plot_figure -->
      <div v-if="card.action === 'attach_plot_figure'" class="chat-paper-grid">
        <label class="chat-paper-field">
          <span>{{ bi('选择已生成的科研绘图', 'Completed Scientific Plot') }}</span>
          <UiSelect
            v-if="plotRunOptions.length"
            v-model="selectedPlotRunId"
            :options="plotRunOptions"
            :disabled="applied || busy"
            variant="compact"
            :placeholder="bi('选择绘图运行记录…', 'Select a completed plot run…')"
            :aria-label="bi('选择要导入的科研绘图', 'Select completed plot run')"
          />
          <div v-else class="chat-paper-empty-hint">
            {{ bi('请先确认执行上方科研绘图卡片生成 figure.pdf 后，再点击此处的导入按钮。', 'Run the scientific plot card above first to generate figure.pdf.') }}
          </div>
        </label>

        <label class="chat-paper-field">
          <span>{{ bi('图表格式', 'Figure Format') }}</span>
          <UiSelect
            v-model="plotFileName"
            :options="plotFormatOptions"
            :disabled="applied || busy"
            variant="compact"
            :aria-label="bi('选择导入图表格式', 'Select figure format')"
          />
        </label>

        <label class="chat-paper-field is-span-2">
          <span>{{ bi('论文内保存路径', 'Path inside Paper') }}</span>
          <input
            v-model="figureTargetPath"
            type="text"
            class="mono"
            :disabled="applied || busy"
            placeholder="figures/siderfolio_plot.pdf"
          />
        </label>
      </div>

      <!-- Editable Code / Content Preview -->
      <label v-if="card.action === 'sync_bibtex' || (card.action === 'create_paper_from_research' && bibtexDraft)" class="chat-paper-field">
        <span>{{ bi('BibTeX 内容预览（支持核对微调）', 'BibTeX Preview (editable)') }}</span>
        <textarea v-model="bibtexDraft" rows="6" class="mono chat-paper-code" :disabled="applied || busy" />
      </label>

      <label
        v-if="card.action === 'insert_latex_draft' || card.action === 'attach_plot_figure' || (card.action === 'create_paper_from_research' && latexDraft)"
        class="chat-paper-field"
      >
        <span>{{ bi('LaTeX 源码预览（支持核对微调）', 'LaTeX Preview (editable)') }}</span>
        <textarea v-model="latexDraft" rows="6" class="mono chat-paper-code" :disabled="applied || busy" />
      </label>

      <label v-if="card.action === 'post_review_note'" class="chat-paper-field">
        <span>{{ bi('审阅批注内容', 'Review Note Body') }}</span>
        <textarea v-model="commentBodyDraft" rows="4" class="chat-paper-code" :disabled="applied || busy" />
      </label>

      <ul v-if="card.source_notes?.length" class="chat-paper-notes">
        <li v-for="(note, i) in card.source_notes" :key="i">{{ note }}</li>
      </ul>
    </div>

    <footer class="chat-paper-footer">
      <div class="chat-paper-footer-left">
        <span v-if="appliedMessage" class="chat-paper-done-msg">{{ appliedMessage }}</span>
        <RouterLink
          v-if="applied && appliedPaperId"
          :to="`/papers/${appliedPaperId}`"
          class="chat-paper-open-link"
        >
          {{ bi(`打开《${appliedPaperTitle || '论文'}》→`, `Open "${appliedPaperTitle || 'Paper'}" →`) }}
        </RouterLink>
        <RouterLink
          v-else-if="selectedPaperId"
          :to="`/papers/${selectedPaperId}`"
          class="chat-paper-open-link is-muted"
        >
          {{ bi('前往论文工作区 →', 'Open Paper Studio →') }}
        </RouterLink>
      </div>

      <div class="chat-paper-footer-right">
        <button
          v-if="bibtexDraft || latexDraft || commentBodyDraft"
          type="button"
          class="paper-ghost-btn"
          @click="copyPreview"
        >
          {{ bi('复制代码', 'Copy') }}
        </button>
        <button
          v-if="!applied"
          type="button"
          class="ov-btn-emerald is-sm"
          :disabled="!canSubmit"
          @click="confirmSync"
        >
          {{ submitLabel }}
        </button>
      </div>
    </footer>
  </section>
</template>
