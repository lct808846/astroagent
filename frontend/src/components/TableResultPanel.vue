<script setup lang="ts">
import { preference, preferences } from '../stores/workspacePreferences'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { ACCOUNT_SCOPE } from '../api/resourceScope'
import { isDefaultCollection } from '../domains'
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { catalogsApi, type CatalogDetail, type CatalogGroup } from '../api/catalogs'
import { isCatalogCopy, tablesApi } from '../api/tables'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import type { AnalysisDataset, AnalysisRunRecord, TablePreviewResponse } from '../types'
import DirectPlotDialog, { type PlotPreset } from './DirectPlotDialog.vue'
import ProjectIcon from './ProjectIcon.vue'
import ProjectExplorePanel from './ProjectExplorePanel.vue'
import SaveToProjectDialog from './SaveToProjectDialog.vue'
import type { DirectPlotJob } from '../stores/directPlots'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const props = defineProps<{
  projectId: string
  projectPage?: boolean
  conversationId?: string
  datasetId?: string
  runId?: string
}>()

const emit = defineEmits<{
  changed: []
  'select-dataset': [datasetId: string]
  'select-run': [runId: string]
}>()

const { bi } = useI18n()
const directPlotDialog = ref<InstanceType<typeof DirectPlotDialog> | null>(null)
const saveDialog = ref<InstanceType<typeof SaveToProjectDialog> | null>(null)
const backfilling = ref(false)
const hasMoreDatasets = ref(false)
const datasetLimit = ref(40)

const loading = ref(false)
const busy = ref(false)
const error = ref('')
const toastMessage = ref('')

const isAdmin = computed(() => Boolean(identityUser.value?.admin))
const catalogGroups = ref<CatalogGroup[]>([])
const publishGroupId = ref('')
const publishingCatalog = ref(false)
const publishedByDataset = ref<Record<string, CatalogDetail>>({})
const publishGroupOptions = computed<UiSelectOption<string>[]>(() => [
  { value: '', label: bi('未分类', 'Uncategorized') },
  ...catalogGroups.value.filter(g => !isDefaultCollection(g.name)).map(g => ({ value: g.id, label: g.name })),
])

const datasets = ref<AnalysisDataset[]>([])
const runs = ref<AnalysisRunRecord[]>([])
const selectedDatasetId = ref('')
const activeRunId = ref('')
const activeSubView = ref<'preview' | 'explore' | 'runs'>('preview')

import { displayColumn } from '../utils/scientificDisplay'
const displayColumns = computed(() => preview.value?.columns.map(col => displayColumn(col)) ?? [])
const preview = ref<TablePreviewResponse | null>(null)
const previewOffset = ref(0)
const previewLimit = ref(Number(preference('rows')))
const exportFormats = ['csv', 'ecsv', 'fits'] as const

const deleteDialog = ref<HTMLDialogElement | null>(null)
const deleteTarget = ref<AnalysisDataset | null>(null)

const selectedDataset = computed(
  () => datasets.value.find(d => d.id === selectedDatasetId.value) || null,
)
const catalogCopy = computed(() => !!selectedDataset.value && isCatalogCopy(selectedDataset.value))
const canPublish = computed(() => isAdmin.value && !!selectedDataset.value && !catalogCopy.value)
const pageCount = computed(() => Math.max(1, Math.ceil((selectedDataset.value?.row_count || 0) / previewLimit.value)))
const currentPage = computed(() => Math.floor(previewOffset.value / previewLimit.value) + 1)
const previewGrid = ref<HTMLElement>()
const previewLoading = ref(false)
const highlightedColumn = ref(-1)
const hoverColumn = ref(-1)
watch(() => props.projectId, () => {
  previewLimit.value = Number(preference('rows'))
})

function jumpToPage(event: Event) {
  const input = event.target as HTMLInputElement
  const page = Math.min(pageCount.value, Math.max(1, Math.trunc(input.valueAsNumber) || currentPage.value))
  previewOffset.value = (page - 1) * previewLimit.value
  input.value = String(page)
}

function locateColumn(index: number) {
  const grid = previewGrid.value
  const column = grid?.querySelectorAll('thead th')[index + 1]
  if (!grid || !column) return
  highlightedColumn.value = highlightedColumn.value === index ? -1 : index
  if (highlightedColumn.value === -1) return
  grid.focus({ preventScroll: true })
  column.scrollIntoView({ block: 'nearest', inline: 'center' })
}

const publishedCatalog = computed(() =>
  selectedDatasetId.value ? publishedByDataset.value[selectedDatasetId.value] || null : null,
)
const activeRun = computed(
  () => runs.value.find(r => r.id === activeRunId.value) || runs.value[0] || null,
)
const runOutputDataset = computed(
  () => datasets.value.find(d => d.id === activeRun.value?.output_dataset_id) || null,
)

const sourceLabels = computed<Record<string, string>>(() => ({
  upload: bi('本地上传', 'Local Upload'),
  gaia_turn: 'Gaia',
  gaia_snapshot: bi('Gaia 快照', 'Gaia Snapshot'),
  vizier: 'VizieR',
  derived: bi('派生表', 'Derived'),
}))
const sourcePillClass: Record<string, string> = {
  upload: 'ui-pill-neutral',
  gaia_turn: 'ui-pill-gaia',
  gaia_snapshot: 'ui-pill-gaia',
  vizier: 'ui-pill-accent',
  derived: 'ui-pill-success',
}
const operatorLabels = computed<Record<string, string>>(() => ({
  stats: bi('统计与检验', 'Statistics'),
  filter_derive: bi('筛选与派生列', 'Filter & Derive'),
  coordinates: bi('天球坐标变换', 'Coordinates'),
  crossmatch: bi('天空交叉匹配', 'Cross-Match'),
  fit: bi('科学曲线拟合', 'Curve Fit'),
}))
const pageSizeOptions = computed<UiSelectOption<number>[]>(() => [
  { value: 25, label: bi('25 行/页', '25 rows/page') },
  { value: 50, label: bi('50 行/页', '50 rows/page') },
  { value: 100, label: bi('100 行/页', '100 rows/page') },
])

function formatNum(value: unknown, digits = 4): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  const precision = preference('digits')
  if (preference('notation') === 'scientific') {
    return value.toExponential(precision === 'auto' ? digits : Number(precision) - 1)
  }
  if (preference('notation') === 'decimal') return value.toLocaleString('en-US', {useGrouping: false, maximumSignificantDigits: precision === 'auto' ? 15 : Number(precision)})
  if (precision !== 'auto') return value.toPrecision(Number(precision))
  if (Math.abs(value) >= 1e5 || (value !== 0 && Math.abs(value) < 1e-3)) {
    return value.toExponential(digits)
  }
  return Number(value.toFixed(digits)).toString()
}

function formatShortTime(raw?: string | null): string {
  if (!raw) return ''
  const match = raw.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/)
  return match ? `${match[1]} ${match[2]}` : raw
}

function isRunSuccess(state?: string | null): boolean {
  return state === 'completed' || state === 'succeeded'
}

watch(canPublish, async allowed => {
  if (!allowed || catalogGroups.value.length) return
  try {
    catalogGroups.value = (await catalogsApi.index(undefined, 'catalog')).groups
  } catch (reason) {
    if (canPublish.value) error.value = reason instanceof Error ? reason.message : bi('无法读取分类。', 'Could not load groups.')
  }
})

let loadSeq = 0
async function refresh() {
  const pid = props.projectId
  if (!pid) {
    datasets.value = []
    runs.value = []
    selectedDatasetId.value = ''
    activeRunId.value = ''
    preview.value = null
    hasMoreDatasets.value = false
    return
  }
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    const scopedCid = props.conversationId && props.conversationId !== 'draft' ? props.conversationId : ''
    const page = await tablesApi.list(pid, {
      conversationId: scopedCid || undefined,
      savedOnly: !!props.projectPage && !scopedCid,
      limit: datasetLimit.value,
    })
    if (seq !== loadSeq) return
    let nextDatasets = page.datasets || []
    let nextRuns = page.runs || []
    hasMoreDatasets.value = Boolean(page.has_more_datasets)

    // F19: direct detail fallback when requested dataset/run falls outside the first page.
    if (props.datasetId && !nextDatasets.some(d => d.id === props.datasetId)) {
      const direct = await tablesApi.detail(pid, props.datasetId).catch(() => null)
      if (seq !== loadSeq) return
      if (direct) nextDatasets = [direct, ...nextDatasets]
    }
    if (props.runId && !nextRuns.some(r => r.id === props.runId)) {
      const directRun = await tablesApi.runDetail(pid, props.runId).catch(() => null)
      if (seq !== loadSeq) return
      if (directRun) nextRuns = [directRun, ...nextRuns]
    }

    datasets.value = nextDatasets
    runs.value = nextRuns
    if (props.runId && runs.value.some(r => r.id === props.runId)) {
      activeRunId.value = props.runId
      activeSubView.value = 'runs'
    } else if (!runs.value.some(r => r.id === activeRunId.value)) {
      activeRunId.value = runs.value[0]?.id || ''
    }
    if (props.datasetId && datasets.value.some(d => d.id === props.datasetId)) {
      selectedDatasetId.value = props.datasetId
    } else if (!datasets.value.some(d => d.id === selectedDatasetId.value)) {
      selectedDatasetId.value = datasets.value[0]?.id || ''
    }
  } catch (e) {
    if (seq === loadSeq) {
      error.value = e instanceof Error ? e.message : bi('读取项目数据表失败。', 'Failed to load project tables.')
    }
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function loadMoreTables() {
  datasetLimit.value += 40
  await refresh()
}

async function backfillHistoryTables() {
  const cid = props.conversationId && props.conversationId !== 'draft' ? props.conversationId : ''
  if (!props.projectId || !cid || backfilling.value) return
  backfilling.value = true
  error.value = ''
  try {
    const res = await tablesApi.backfillConversation(props.projectId, cid)
    toastMessage.value = res.synced_count > 0
      ? bi(`已补录 ${res.synced_count} 张历史查询表`, `Backfilled ${res.synced_count} historical query table(s)`)
      : bi('当前对话没有需要补录的历史查询表', 'No missing historical query tables to backfill')
    await refresh()
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('补录历史查询表失败。', 'Failed to backfill historical tables.')
  } finally {
    backfilling.value = false
  }
}

function openSaveDatasetToProject(ds: AnalysisDataset) {
  if (!props.projectId) return
  void saveDialog.value?.open({
    title: bi('将数据表保存到项目', 'Save Table to Project'),
    defaultName: ds.name,
    defaultProjectId: props.projectId === ACCOUNT_SCOPE ? '' : props.projectId,
    confirmLabel: bi('保存到项目', 'Save to Project'),
    onSave: async (targetProjectId, name) => {
      const saved = await tablesApi.retain(props.projectId, ds.id, {
        target_project_id: targetProjectId,
        name: name || undefined,
      })
      toastMessage.value = bi(
        `已保存到项目：${saved.name}${saved.version_label ? ` (${saved.version_label})` : ''}`,
        `Saved to project: ${saved.name}${saved.version_label ? ` (${saved.version_label})` : ''}`,
      )
      emit('changed')
      await refresh()
    },
  })
}

let previewSeq = 0
async function loadPreview() {
  const pid = props.projectId
  const dsid = selectedDatasetId.value
  if (!pid || !dsid) {
    preview.value = null
    return
  }
  const seq = ++previewSeq
  previewLoading.value = true
  if (preview.value?.dataset_id !== dsid) preview.value = null
  try {
    const res = await tablesApi.preview(pid, dsid, previewOffset.value, previewLimit.value)
    if (seq === previewSeq) {
      preview.value = res
      if (previewGrid.value) previewGrid.value.scrollTop = 0
    }
  } catch (e) {
    if (seq === previewSeq) {
      preview.value = null
      error.value = e instanceof Error ? e.message : bi('读取数据表预览失败。', 'Failed to load table preview.')
    }
  } finally {
    if (seq === previewSeq) previewLoading.value = false
  }
}

watch(
  [() => props.projectId, () => props.conversationId],
  () => {
    previewOffset.value = 0
    void refresh()
  },
  { immediate: true },
)

watch(
  () => props.datasetId,
  nextId => {
    if (nextId && datasets.value.some(d => d.id === nextId)) {
      selectedDatasetId.value = nextId
      previewOffset.value = 0
      activeSubView.value = 'preview'
    } else if (nextId) {
      previewOffset.value = 0
      activeSubView.value = 'preview'
      void refresh()
    }
  },
)

watch(
  () => props.runId,
  nextRun => {
    if (nextRun && runs.value.some(r => r.id === nextRun)) {
      activeRunId.value = nextRun
      activeSubView.value = 'runs'
    } else if (nextRun) {
      void refresh()
    }
  },
)

watch(selectedDatasetId, () => {
  previewOffset.value = 0
  highlightedColumn.value = -1
})

watch(
  [selectedDatasetId, previewOffset, previewLimit],
  ([dsid]) => {
    if (!dsid) {
      previewSeq++
      previewLoading.value = false
      preview.value = null
      return
    }
    void loadPreview()
  },
  { immediate: true },
)

function chooseDataset(id: string) {
  selectedDatasetId.value = id
  previewOffset.value = 0
  activeSubView.value = 'preview'
  emit('select-dataset', id)
}

async function askDeleteDataset(ds: AnalysisDataset) {
  deleteTarget.value = ds
  await nextTick()
  deleteDialog.value?.showModal()
}

async function confirmDeleteDataset() {
  if (!props.projectId || !deleteTarget.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await tablesApi.remove(props.projectId, deleteTarget.value.id)
    emit('changed')
    const deletedName = deleteTarget.value.name
    deleteDialog.value?.close()
    deleteTarget.value = null
    toastMessage.value = bi(`已删除数据表「${deletedName}」`, `Deleted table "${deletedName}"`)
    await refresh()
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('删除数据表失败。', 'Failed to delete table.')
  } finally {
    busy.value = false
  }
}

async function openDirectPlot(preset: PlotPreset) {
  if (!props.projectId || busy.value) return
  const target = selectedDataset.value
  if (!target) return
  await directPlotDialog.value?.open(props.projectId, target, preset)
}

function onDirectPlotSubmitted(job: DirectPlotJob) {
  toastMessage.value = bi(`已提交绘图「${job.title}」，完成后可在绘图中查看`, `Plot "${job.title}" submitted; view the outputs in Plots when ready`)
}

async function exportTable(fmt: 'csv' | 'ecsv' | 'fits', targetId?: string) {
  const dsid = targetId || selectedDatasetId.value
  if (!props.projectId || !dsid || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await tablesApi.exportTable(props.projectId, dsid, fmt)
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi(`导出 ${fmt.toUpperCase()} 失败。`, `Failed to export ${fmt.toUpperCase()}.`)
  } finally {
    busy.value = false
  }
}

async function publishToCatalog() {
  const dataset = selectedDataset.value
  if (!props.projectId || !dataset || !canPublish.value || publishingCatalog.value || busy.value) return
  publishingCatalog.value = true
  error.value = ''
  try {
    const detail = await catalogsApi.publishFromProjectTable({
      project_id: props.projectId,
      dataset_id: dataset.id,
      group_id: publishGroupId.value || null,
    })
    publishedByDataset.value = {
      ...publishedByDataset.value,
      [dataset.id]: detail,
    }
    toastMessage.value = bi(`已转存到天文数据库「${detail.entry.name}」· 第 ${detail.data.version} 版`, `Published to catalog "${detail.entry.name}" · v${detail.data.version}`)
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('转存到天文数据库失败。', 'Failed to publish to astronomy catalogs.')
  } finally {
    publishingCatalog.value = false
  }
}

async function downloadBundle(runId: string) {
  if (!props.projectId || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await tablesApi.exportBundle(props.projectId, runId)
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('下载 ZIP 分析包失败。', 'Failed to download analysis ZIP bundle.')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="table-result-panel" :class="{ 'project-table': projectPage }">
    <StatusNotice v-if="error" :title="bi('数据表操作未完成', 'Table Operation Failed')" :message="error" @dismiss="error = ''" />
    <SuccessToast v-model:message="toastMessage" />
    <SaveToProjectDialog ref="saveDialog" />

    <p v-if="loading && !datasets.length && !runs.length" class="small muted" role="status">
      {{ bi('正在读取当前空间数据表与分析记录…', 'Loading space tables and analysis runs…') }}
    </p>

    <div v-else-if="!datasets.length && !runs.length" class="ui-empty-inline">
      <div class="ui-empty-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M3 10h18M9 4v16" /></svg>
      </div>
      <h3>{{ bi('当前空间尚无数据表记录', 'No tables in this space yet') }}</h3>
      <p>{{ bi('在对话中上传 FITS / VOTable / ECSV / CSV / TSV 表格，或让助手检索 Gaia / VizieR 星表后，数据预览与分析产物会自动同步到这里。', 'Upload FITS / VOTable / ECSV / CSV / TSV files in chat or ask the assistant to query Gaia / VizieR catalogs; previews and outputs sync here automatically.') }}</p>
      <button
        v-if="conversationId && conversationId !== 'draft'"
        type="button"
        class="button-secondary"
        :disabled="backfilling"
        @click="backfillHistoryTables"
      >
        {{ backfilling ? bi('正在补录…', 'Backfilling…') : bi('补录历史查询表', 'Backfill Historical Query Tables') }}
      </button>
    </div>

    <template v-else>
      <header v-if="selectedDataset" class="table-header-card">
        <div class="table-selector-row">
          <UiSelect
            v-if="datasets.length > 1"
            class="table-dataset-select"
            variant="compact"
            :model-value="selectedDatasetId"
            :aria-label="bi('切换本项目数据表', 'Switch project table')"
            :options="datasets.map(ds => ({ value: ds.id, label: `${ds.name} (${ds.row_count}×${ds.column_count})` }))"
            @update:model-value="chooseDataset(String($event))"
          />
          <h3 v-else class="table-single-title">{{ selectedDataset.name }}</h3>
          <div v-if="projectPage" class="table-quick-export">
            <ProjectIcon name="download" />
            <span>{{ bi('导出', 'Export') }}</span>
            <button
v-for="fmt in exportFormats" :key="fmt" type="button" :disabled="busy"
              :aria-label="bi('导出为 ', 'Export as ') + fmt.toUpperCase()" @click="exportTable(fmt)">
              {{ fmt.toUpperCase() }}
            </button>
          </div>
          <button
            type="button"
            class="table-icon-danger"
            :aria-label="bi('删除当前数据表', 'Delete current table')"
            :title="bi('删除当前数据表', 'Delete current table')"
            :disabled="busy"
            @click="askDeleteDataset(selectedDataset)"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2m-9 0v13a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V6" /></svg>
          </button>
        </div>

        <div class="table-meta-strip">
          <span class="ui-pill" :class="sourcePillClass[selectedDataset.source] || 'ui-pill-neutral'">
            {{ catalogCopy ? bi('天文数据库', 'Catalog archive') : sourceLabels[selectedDataset.source] || selectedDataset.source }}
          </span>
          <span
            v-if="selectedDataset.lifecycle === 'saved'"
            class="ui-pill ui-pill-success"
          >
            {{ selectedDataset.version_label ? `${bi('已保存', 'Saved')} · ${selectedDataset.version_label}` : bi('已保存到项目', 'Saved to Project') }}
          </span>
          <span v-else class="ui-pill ui-pill-neutral">
            {{ bi('对话临时表', 'Chat Temp') }}
          </span>
          <span v-if="selectedDataset.source_deleted" class="ui-pill ui-pill-warning">
            {{ bi('源对话已删', 'Source chat deleted') }}
          </span>
          <span class="table-meta-text">
            {{ bi(`${selectedDataset.row_count} 行 × ${selectedDataset.column_count} 列`, `${selectedDataset.row_count} rows × ${selectedDataset.column_count} cols`) }}
            <template v-if="selectedDataset.coordinate_frame"> · {{ selectedDataset.coordinate_frame }}</template>
            <template v-if="selectedDataset.ref_epoch"> · {{ selectedDataset.ref_epoch }}</template>
          </span>
          <button
            v-if="!projectPage || selectedDataset.lifecycle !== 'saved'"
            type="button"
            class="table-inline-action"
            :disabled="busy"
            @click="openSaveDatasetToProject(selectedDataset)"
          >
            {{ selectedDataset.lifecycle === 'saved' && projectId !== ACCOUNT_SCOPE ? bi('另存到项目', 'Copy to Project') : bi('保存到项目', 'Save to Project') }}
          </button>
          <button
            v-if="conversationId && conversationId !== 'draft'"
            type="button"
            class="table-inline-action"
            :disabled="backfilling"
            @click="backfillHistoryTables"
          >
            {{ backfilling ? bi('补录中…', 'Backfilling…') : bi('补录历史查询表', 'Backfill History') }}
          </button>
          <button
            v-if="hasMoreDatasets"
            type="button"
            class="table-inline-action"
            :disabled="loading"
            @click="loadMoreTables"
          >
            {{ bi('加载更多表', 'Load More') }}
          </button>
        </div>
      </header>

      <div class="table-segmented" role="tablist" :aria-label="bi('数据表视图切换', 'Table view tabs')">
        <button
          type="button"
          role="tab"
          :class="{ 'is-active': activeSubView === 'preview' }"
          :aria-selected="activeSubView === 'preview'"
          @click="activeSubView = 'preview'"
        >
          <ProjectIcon v-if="projectPage" name="table" />
          {{ bi('数据预览', 'Preview') }}
        </button>
        <button
          type="button"
          role="tab"
          :class="{ 'is-active': activeSubView === 'explore' }"
          :aria-selected="activeSubView === 'explore'"
          @click="activeSubView = 'explore'"
        >
          <ProjectIcon v-if="projectPage" name="plot" />
          {{ bi('绘图与统计', 'Plot & Stats') }}
        </button>
        <button
          type="button"
          role="tab"
          :class="{ 'is-active': activeSubView === 'runs' }"
          :aria-selected="activeSubView === 'runs'"
          @click="activeSubView = 'runs'"
        >
          <ProjectIcon v-if="projectPage" name="clock" />
          {{ bi('分析记录', 'Runs') }}
          <em v-if="runs.length">{{ runs.length }}</em>
        </button>
      </div>

      <!-- SUB-VIEW 1: DATA PREVIEW -->
      <section v-if="activeSubView === 'preview'" class="table-section-stack">
        <template v-if="selectedDataset">
          <div class="table-data-card">
            <div class="table-data-head">
              <span v-if="previewLoading" class="table-data-range" role="status">{{ bi('正在加载…', 'Loading…') }}</span>
              <span v-else class="table-data-range">
                {{ bi(`第 ${previewOffset + 1}–${Math.min(previewOffset + previewLimit, selectedDataset.row_count)} / ${selectedDataset.row_count} 行`, `Rows ${previewOffset + 1}–${Math.min(previewOffset + previewLimit, selectedDataset.row_count)} / ${selectedDataset.row_count}`) }}
              </span>
              <UiSelect
                v-model="previewLimit"
                variant="compact"
                :aria-label="bi('每页显示行数', 'Rows per page')"
                :options="pageSizeOptions"
                @update:model-value="previewOffset = 0"
              />
            </div>

            <div v-if="preview" ref="previewGrid" class="table-data-scroll" :aria-busy="previewLoading" tabindex="0" :aria-label="bi('数据表分页预览', 'Paginated table preview')">
              <table class="table-compact" :class="{ 'with-crosshair': preferences.crosshair === 'on' }" @mouseleave="hoverColumn = -1">
                <thead>
                  <tr>
                    <th v-if="projectPage" class="row-number" scope="col">{{ bi('行号', 'Row') }}</th>
                    <th
v-for="(col, index) in preview.columns" :key="col.name" scope="col" :title="col.description || col.dtype"
                      :class="{ 'selected-column': highlightedColumn === index, 'hover-column': hoverColumn === index }">
                      <span>{{ col.name }}</span>
                      <small v-if="col.unit">{{ displayColumns[index]?.label }}</small>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(row, rIdx) in preview.rows" :key="rIdx">
                    <th v-if="projectPage" class="row-number" scope="row">{{ preview.offset + rIdx + 1 }}</th>
                    <td
v-for="(cell, cIdx) in row" :key="cIdx" class="num"
                      :class="{ 'selected-column': highlightedColumn === cIdx, 'hover-column': hoverColumn === cIdx }"
                      @mouseenter="preferences.crosshair === 'on' && (hoverColumn = cIdx)">
                      <span :title="String(cell ?? '')">{{ displayColumns[cIdx]?.format(cell) }}</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div v-if="selectedDataset.row_count > previewLimit" class="table-pagination">
              <button
                type="button"
                class="table-page-btn"
                :disabled="previewOffset === 0"
                @click="previewOffset = Math.max(0, previewOffset - previewLimit)"
              >
                {{ bi('上一页', 'Prev') }}
              </button>
              <span class="table-page-info" aria-live="polite">
                <input
v-if="projectPage" type="number" min="1" :max="pageCount" :value="currentPage"
                  :aria-label="bi('跳转页码', 'Jump to page')" @change="jumpToPage" @keydown.enter.prevent="jumpToPage">
                <template v-else>{{ currentPage }}</template>
                / {{ pageCount }}
              </span>
              <button
                type="button"
                class="table-page-btn"
                :disabled="previewOffset + previewLimit >= selectedDataset.row_count"
                @click="previewOffset += previewLimit"
              >
                {{ bi('下一页', 'Next') }}
              </button>
            </div>
          </div>

          <div class="table-disclosure-group">
            <details class="table-disclosure">
              <summary>
                <span>{{ bi('列结构与单位', 'Schema & Units') }}</span>
                <span class="table-disclosure-meta">{{ bi(`${selectedDataset.columns.length} 列`, `${selectedDataset.columns.length} cols`) }}</span>
              </summary>
              <div class="table-disclosure-body">
                <div class="table-col-grid">
                  <component
                    :is="projectPage ? 'button' : 'div'"
                    v-for="(col, index) in selectedDataset.columns"
                    :key="col.name"
                    :type="projectPage ? 'button' : undefined"
                    :disabled="projectPage && !preview"
                    :aria-pressed="projectPage ? highlightedColumn === index : undefined"
                    class="table-col-item"
                    :title="col.description || col.dtype"
                    @click="projectPage && locateColumn(index)"
                  >
                    <strong>{{ col.name }}</strong>
                    <span>
                      <template v-if="col.unit">{{ col.unit }} · </template>
                      {{ col.kind }}
                      <template v-if="col.missing"> · {{ bi(`缺 ${col.missing}`, `${col.missing} missing`) }}</template>
                    </span>
                  </component>
                </div>
              </div>
            </details>
          </div>

          <div v-if="!projectPage" class="table-export-card">
            <span class="table-export-title">{{ bi('导出数据表', 'Export Table') }}</span>
            <div class="table-export-pills">
              <button type="button" :disabled="busy" @click="exportTable('csv')">CSV</button>
              <button type="button" :disabled="busy" @click="exportTable('ecsv')">ECSV</button>
              <button type="button" :disabled="busy" @click="exportTable('fits')">FITS</button>
            </div>
          </div>

          <div v-if="canPublish" class="table-export-card table-publish-card">
            <span class="table-export-title">{{ bi('转存到天文数据库', 'Publish to Catalog Archive') }}</span>
            <div class="table-publish-controls">
              <UiSelect
                v-model="publishGroupId"
                variant="compact"
                :aria-label="bi('选择目标分类', 'Select target group')"
                :options="publishGroupOptions"
                :disabled="busy || publishingCatalog"
              />
              <button
                type="button"
                class="button-primary table-publish-btn"
                :disabled="busy || publishingCatalog"
                @click="publishToCatalog"
              >
                {{ publishingCatalog ? bi('正在转存…', 'Publishing…') : bi('一键转存', 'Publish') }}
              </button>
            </div>
            <RouterLink
              v-if="publishedCatalog"
              class="table-publish-link"
              :to="{ path: `/catalogs/${publishedCatalog.entry.id}`, query: { version: publishedCatalog.data.version } }"
            >
              {{ bi(`已入库：${publishedCatalog.entry.name} · v${publishedCatalog.data.version} →`, `Published: ${publishedCatalog.entry.name} · v${publishedCatalog.data.version} →`) }}
            </RouterLink>
          </div>

          <footer v-if="selectedDataset.warnings?.length" class="table-footer-card">
            <details class="table-caveats">
              <summary>
                <span>{{ bi('未自动校正消光、零点或系统误差', 'Extinction, zero-points & systematics not auto-corrected') }}</span>
                <em>{{ bi(`${selectedDataset.warnings.length} 条口径说明`, `${selectedDataset.warnings.length} caveats`) }}</em>
              </summary>
              <ul class="table-caveat-list">
                <li v-for="w in selectedDataset.warnings" :key="w">{{ w }}</li>
              </ul>
            </details>
          </footer>
        </template>
        <div v-else class="ui-empty-inline">
          <h3>{{ bi('暂无可预览的数据表', 'No table selected') }}</h3>
          <p>{{ bi('请切换至「分析记录」查看历史摘要，或在对话中上传新数据表。', 'Switch to "Runs" for history summaries or upload a table in chat.') }}</p>
        </div>
      </section>

      <!-- SUB-VIEW 2: INTERACTIVE 3D/2D PLOTTING & STATISTICS -->
      <section v-else-if="activeSubView === 'explore'" class="table-section-stack">
        <ProjectExplorePanel
          v-if="selectedDataset"
          :project-id="projectId"
          :dataset="selectedDataset"
          :busy="busy"
          @open-direct-plot="openDirectPlot"
        />
        <div v-else class="ui-empty-inline">
          <h3>{{ bi('暂无可绘图的数据表', 'No table available to plot') }}</h3>
          <p>{{ bi('请先导入或上传数据表后再进行三维/二维绘图与统计分析。', 'Import or upload a table first for 3D/2D plotting and statistics.') }}</p>
        </div>
      </section>

      <!-- SUB-VIEW 3: ANALYSIS RUNS & RESULTS -->
      <section v-else class="table-section-stack">
        <div v-if="!runs.length" class="ui-empty-inline">
          <h3>{{ bi('暂无分析运行记录', 'No analysis runs yet') }}</h3>
          <p>{{ bi('在对话中提出统计、筛选、坐标变换、交叉匹配或曲线拟合需求，确认执行后结果与可复现包会保存在这里。', 'Request statistics, filtering, coordinate transforms, cross-matching, or curve fitting in chat; approved outputs and reproducibility bundles are stored here.') }}</p>
        </div>
        <template v-else>
          <UiSelect
            v-if="runs.length > 1"
            variant="compact"
            :model-value="activeRun?.id || ''"
            :aria-label="bi('切换分析运行记录', 'Switch analysis run')"
            :options="runs.map(r => ({ value: r.id, label: `${operatorLabels[r.operator] || r.operator} · ${formatShortTime(r.created_at)}` }))"
            @update:model-value="activeRunId = String($event); emit('select-run', String($event))"
          />

          <article v-if="activeRun" class="table-run-card">
            <header class="table-run-head">
              <div class="ui-pill-list">
                <span class="ui-pill ui-pill-gaia">{{ operatorLabels[activeRun.operator] || activeRun.operator }}</span>
                <span class="ui-pill" :class="isRunSuccess(activeRun.state) ? 'ui-pill-success' : 'ui-pill-danger'">
                  {{ isRunSuccess(activeRun.state) ? bi('已完成', 'Done') : bi('失败', 'Failed') }}
                </span>
              </div>
              <small class="table-run-time">{{ formatShortTime(activeRun.created_at) }}</small>
            </header>

            <div v-if="activeRun.operator === 'fit' && activeRun.summary" class="table-run-kpis">
              <div class="table-run-kpi">
                <span>{{ bi('决定系数 R²', 'R²') }}</span>
                <strong>{{ formatNum(activeRun.summary.r2, 5) }}</strong>
                <small>RMSE {{ formatNum(activeRun.summary.rmse, 4) }} · dof {{ activeRun.summary.dof }}</small>
              </div>
              <div
                v-for="p in ((activeRun.summary.parameters as Array<{ name: string; value: number; err: number }>) || [])"
                :key="p.name"
                class="table-run-kpi"
              >
                <span>{{ p.name }}</span>
                <strong>{{ formatNum(p.value, 5) }}</strong>
                <small>± {{ formatNum(p.err, 5) }}</small>
              </div>
            </div>

            <div v-else-if="activeRun.operator === 'crossmatch' && activeRun.summary" class="table-run-kpis">
              <div class="table-run-kpi">
                <span>{{ bi('匹配源数', 'Matched Sources') }}</span>
                <strong>{{ activeRun.summary.matched_left_rows }}</strong>
                <small>{{ bi(`匹配率 ${formatNum(Number(activeRun.summary.match_rate) * 100, 1)}% · 输出 ${activeRun.summary.output_rows} 行`, `Rate ${formatNum(Number(activeRun.summary.match_rate) * 100, 1)}% · ${activeRun.summary.output_rows} output rows`) }}</small>
              </div>
              <div class="table-run-kpi">
                <span>{{ bi('角距中位 / P90', 'Median / P90 Sep.') }}</span>
                <strong>{{ formatNum(activeRun.summary.sep_median_arcsec, 3) }}"</strong>
                <small>{{ bi(`P90 ${formatNum(activeRun.summary.sep_p90_arcsec, 3)}" · 半径 ${activeRun.summary.radius_arcsec}"`, `P90 ${formatNum(activeRun.summary.sep_p90_arcsec, 3)}" · radius ${activeRun.summary.radius_arcsec}"`) }}</small>
              </div>
            </div>

            <div v-else-if="activeRun.operator === 'stats' && activeRun.summary?.column_stats" class="table-data-scroll">
              <table class="table-compact">
                <thead>
                  <tr>
                    <th>{{ bi('字段', 'Column') }}</th>
                    <th>{{ bi('单位', 'Unit') }}</th>
                    <th>{{ bi('有效 / 缺失', 'Valid / Missing') }}</th>
                    <th>{{ bi('范围', 'Range') }}</th>
                    <th>{{ bi('中位数', 'Median') }}</th>
                    <th>{{ bi('标准差 / IQR', 'Std / IQR') }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="(st, colName) in (activeRun.summary.column_stats as Record<string, Record<string, unknown>>)"
                    :key="colName"
                  >
                    <td><strong>{{ colName }}</strong></td>
                    <td>{{ st.unit || '—' }}</td>
                    <td class="num">{{ st.valid }} / {{ st.missing }}</td>
                    <td class="num">{{ formatNum(st.min) }} ~ {{ formatNum(st.max) }}</td>
                    <td class="num">{{ formatNum(st.median) }}</td>
                    <td class="num">{{ formatNum(st.std) }} / {{ formatNum(st.iqr) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div class="table-disclosure-group">
              <details class="table-disclosure" :open="!['fit', 'crossmatch', 'stats'].includes(activeRun.operator)">
                <summary>
                  <span>{{ bi('完整摘要与参数 JSON', 'Full Summary & Parameters JSON') }}</span>
                  <span class="table-disclosure-meta">{{ bi('结果', 'Output') }}</span>
                </summary>
                <div class="table-disclosure-body">
                  <pre class="table-json-pre">{{ JSON.stringify(activeRun.summary, null, 2) }}</pre>
                </div>
              </details>

              <details v-if="activeRun.software && Object.keys(activeRun.software).length" class="table-disclosure">
                <summary>
                  <span>{{ bi('科学计算版本与哈希', 'Software Versions & Hash') }}</span>
                  <span class="table-disclosure-meta">{{ bi('溯源', 'Provenance') }}</span>
                </summary>
                <div class="table-disclosure-body">
                  <pre class="table-json-pre">{{ JSON.stringify({ request_sha256: activeRun.request_sha256, software: activeRun.software }, null, 2) }}</pre>
                </div>
              </details>
            </div>

            <details v-if="activeRun.warnings?.length" class="table-footer-card table-run-caveats">
              <summary class="table-run-caveats-summary">
                <span>{{ bi('边界与口径说明', 'Scope & Method Caveats') }}</span>
                <em>{{ bi(`${activeRun.warnings.length} 条`, `${activeRun.warnings.length}`) }}</em>
              </summary>
              <ul class="table-caveat-list">
                <li v-for="w in activeRun.warnings" :key="w">{{ w }}</li>
              </ul>
            </details>

            <div class="table-run-actions">
              <button
                v-if="runOutputDataset"
                type="button"
                class="table-run-btn is-accent"
                :disabled="busy"
                @click="chooseDataset(runOutputDataset.id)"
              >
                {{ bi('查看派生表', 'View Derived Table') }}
              </button>
              <button
                type="button"
                class="table-run-btn"
                :disabled="busy"
                @click="downloadBundle(activeRun.id)"
              >
                {{ bi('↓ ZIP 复现包', '↓ ZIP Repro Bundle') }}
              </button>
            </div>
          </article>
        </template>
</section>
    </template>

    <DirectPlotDialog ref="directPlotDialog" @submitted="onDirectPlotSubmitted" />

    <Teleport to="body">
      <dialog ref="deleteDialog" class="project-dialog" :aria-label="bi('删除数据表', 'Delete table')">
        <div class="dialog-header">
          <div class="dialog-header-copy"><h2>{{ bi(`删除数据表「${deleteTarget?.name}」？`, `Delete table "${deleteTarget?.name}"?`) }}</h2></div>
          <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="closeDialogWithMotion(deleteDialog)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
          </button>
        </div>
        <p class="small">{{ bi('将从当前项目中移除该数据表，历史分析运行记录摘要与原对话快照不受影响。', 'Removes this table from the current project. Historical run summaries and original conversation snapshots remain intact.') }}</p>
        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialogWithMotion(deleteDialog)">{{ bi('取消', 'Cancel') }}</button>
          <button type="button" class="button-danger" :disabled="busy" @click="confirmDeleteDataset">
            {{ busy ? bi('删除中…', 'Deleting…') : bi('确认删除', 'Delete') }}
          </button>
        </div>
      </dialog>
    </Teleport>
  </div>
</template>

<style scoped>
.table-data-scroll .table-compact.with-crosshair tbody tr:hover td:not(.selected-column),
.table-data-scroll .table-compact.with-crosshair .hover-column:not(.selected-column) {
  background-color: var(--accent-soft);
}
.table-data-scroll .table-compact.with-crosshair td:hover {
  outline: 1px solid var(--accent);
  outline-offset: -1px;
}
.table-result-panel {
  display: grid;
  gap: 12px;
  padding-top: 4px;
}

.table-header-card {
  display: grid;
  gap: 8px;
  padding: 11px 12px;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-card);
  box-shadow: var(--shadow-card);
}

.table-selector-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.table-dataset-select {
  flex: 1 1 auto;
  min-width: 0;
}

.table-single-title {
  flex: 1 1 auto;
  margin: 0;
  font-size: 13.5px;
  font-weight: 620;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.table-icon-danger {
  width: 30px;
  height: 30px;
  min-height: 30px;
  padding: 0;
  flex: 0 0 30px;
  display: grid;
  place-items: center;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  transition: color 140ms ease, background-color 140ms ease, border-color 140ms ease;
}

.table-icon-danger svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.table-icon-danger:hover:not(:disabled) {
  color: var(--danger);
  background: color-mix(in srgb, var(--danger) 8%, transparent);
  border-color: color-mix(in srgb, var(--danger) 24%, transparent);
}

.table-meta-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
}

.table-meta-text {
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.table-segmented {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 4px;
  padding: 3px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
}

.table-segmented button {
  min-width: 0;
  white-space: normal;
  min-height: 30px;
  padding: 4px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--muted);
  font-size: 12.5px;
  font-weight: 560;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  box-shadow: none;
  transition: background-color 140ms ease, color 140ms ease, border-color 140ms ease;
}

.table-segmented button.is-active {
  background: var(--surface-card);
  border-color: var(--line);
  color: var(--ink);
  box-shadow: var(--shadow-card);
}

.table-segmented button em {
  font-style: normal;
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent) 12%, transparent);
  color: var(--accent);
  font-variant-numeric: tabular-nums;
}

.table-section-stack {
  display: grid;
  gap: 12px;
}

.table-data-card {
  display: grid;
  gap: 8px;
  padding: 11px 12px;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-card);
  box-shadow: var(--shadow-card);
  min-width: 0;
}

.table-data-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.table-data-range {
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.table-data-scroll {
  width: 100%;
  overflow: auto;
  max-height: 340px;
  border-radius: 9px;
  border: 1px solid var(--line);
}

.table-compact {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
  white-space: nowrap;
}

.table-compact th {
  position: sticky;
  top: 0;
  padding: 7px 9px;
  background: var(--surface-subtle);
  color: var(--ink);
  font-weight: 600;
  text-align: left;
  border-bottom: 1px solid var(--line);
  border-right: 1px solid color-mix(in srgb, var(--line) 75%, transparent);
}

.table-compact th small {
  display: block;
  font-weight: 400;
  font-size: 10px;
  color: var(--muted);
}

.table-compact td {
  padding: 6px 9px;
  color: var(--ink);
  border-bottom: 1px solid color-mix(in srgb, var(--line) 70%, transparent);
  border-right: 1px solid color-mix(in srgb, var(--line) 55%, transparent);
  font-family: var(--font-mono);
}

.table-compact td.num {
  font-variant-numeric: tabular-nums;
}

.table-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 2px;
}

.table-page-btn {
  min-height: 28px;
  padding: 0 10px;
  border-radius: 8px;
  font-size: 11.5px;
}

.table-page-info {
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.table-disclosure-group {
  display: grid;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-card);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}

.table-disclosure {
  padding: 0;
  border-top: 0;
}

.table-disclosure + .table-disclosure {
  border-top: 1px solid var(--line);
}

.table-disclosure > summary {
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 13px;
  font-size: 12.5px;
  font-weight: 560;
  color: var(--ink);
  cursor: pointer;
  user-select: none;
  transition: background-color 140ms ease;
}

.table-disclosure > summary::-webkit-details-marker {
  display: none;
}

.table-disclosure > summary::before {
  content: '';
  width: 6px;
  height: 6px;
  border-right: 1.6px solid var(--muted);
  border-bottom: 1.6px solid var(--muted);
  transform: rotate(-45deg);
  transition: transform 160ms ease;
  flex: none;
  margin-right: 2px;
}

.table-disclosure[open] > summary::before {
  transform: rotate(45deg);
}

.table-disclosure > summary > span:first-child {
  flex: 1 1 auto;
}

.table-disclosure > summary:hover {
  background: color-mix(in srgb, var(--accent) 5%, transparent);
}

.table-disclosure-meta {
  font-size: 11px;
  font-weight: 500;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.table-disclosure-body {
  padding: 0 12px 12px;
}

.table-col-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 6px;
}

.table-col-item {
  display: grid;
  gap: 2px;
  padding: 6px 9px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  min-width: 0;
}

.table-col-item strong {
  font-size: 11.5px;
  font-family: var(--font-mono);
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.table-col-item span {
  font-size: 10.5px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.table-export-card {
  display: grid;
  gap: 6px;
  padding: 9px 11px;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-card);
  box-shadow: var(--shadow-card);
  min-width: 0;
}

.table-export-title {
  font-size: 11px;
  font-weight: 560;
  color: var(--muted);
}

.table-export-pills {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 4px;
}

.table-export-pills button {
  min-height: 26px;
  padding: 0 4px;
  border-radius: 7px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--ink);
  font-size: 11px;
  font-weight: 600;
  font-family: var(--font-mono);
  cursor: pointer;
  transition: border-color 140ms ease, color 140ms ease, background-color 140ms ease;
}

.table-export-pills button:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--line));
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 7%, var(--surface-card));
}

.table-footer-card {
  padding: 10px 12px;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
}

.table-caveats {
  padding: 0;
  border-top: 0;
}

.table-caveats > summary,
.table-run-caveats-summary {
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  color: var(--muted);
  cursor: pointer;
  user-select: none;
}

.table-caveats > summary::-webkit-details-marker,
.table-run-caveats-summary::-webkit-details-marker {
  display: none;
}

.table-caveats > summary em,
.table-run-caveats-summary em {
  font-style: normal;
  font-size: 11px;
  color: var(--accent);
  white-space: nowrap;
}

.table-caveat-list {
  margin: 8px 0 0;
  padding-left: 16px;
  display: grid;
  gap: 5px;
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--muted);
}

.table-run-card {
  display: grid;
  gap: 12px;
  padding: 12px;
  border-radius: var(--radius-card);
  border: 1px solid var(--line);
  background: var(--surface-card);
  box-shadow: var(--shadow-card);
}

.table-run-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.table-run-time {
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.table-run-kpis {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.table-run-kpi {
  display: grid;
  gap: 3px;
  padding: 9px 11px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
}

.table-run-kpi span {
  font-size: 11px;
  color: var(--muted);
}

.table-run-kpi strong {
  font-size: 16px;
  font-weight: 660;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.table-run-kpi small {
  font-size: 10.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.table-json-pre {
  margin: 0;
  max-height: 220px;
  overflow: auto;
  font-size: 11px;
  border-radius: 8px;
  border: 1px solid var(--line);
}

.table-run-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.table-run-btn {
  min-height: 32px;
  padding: 0 12px;
  border-radius: 9px;
  border: 1px solid var(--line);
  background: var(--surface-card);
  color: var(--ink);
  font-size: 12px;
  font-weight: 560;
  cursor: pointer;
}

.table-run-btn:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--accent) 42%, var(--line));
  color: var(--accent);
}

.table-run-btn.is-accent {
  border-color: color-mix(in srgb, var(--accent) 36%, var(--line));
  background: color-mix(in srgb, var(--accent) 10%, var(--surface-card));
  color: var(--accent);
}

.table-publish-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.table-publish-controls > :first-child {
  flex: 1 1 130px;
  min-width: 0;
}

.table-publish-btn {
  min-height: 30px;
  padding: 0 12px;
  font-size: 12px;
  flex: none;
}

.table-publish-link {
  font-size: 12px;
  font-weight: 580;
  color: var(--accent);
  text-decoration: none;
}

.table-inline-action {
  min-height: 26px;
  padding: 0 9px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--accent) 34%, var(--line));
  background: color-mix(in srgb, var(--accent) 8%, var(--surface-card));
  color: var(--accent);
  font-size: 11.5px;
  font-weight: 560;
  cursor: pointer;
}

.table-inline-action:hover:not(:disabled) {
  background: color-mix(in srgb, var(--accent) 16%, var(--surface-card));
}

.table-publish-link:hover {
  text-decoration: underline;
}
.project-table {
  container: dataset / inline-size;
  --sheet-pad: clamp(10px, 1.5cqi, 18px);
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
  padding: 0;
}
.project-table :is(.table-header-card, .table-section-stack, .table-data-card) {
  min-width: 0;
  grid-template-columns: minmax(0, 1fr);
}
.project-table .table-header-card {
  padding: 0;
  border: 0;
  background: transparent;
  box-shadow: none;
  gap: 10px;
}
.project-table .table-selector-row { gap: 10px; }
.project-table .table-single-title { font-size: 16px; }
.project-table .table-meta-text { font-size: 12px; }
.table-quick-export {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 12px;
  white-space: nowrap;
}
.table-quick-export .project-icon { width: 16px; color: var(--accent); }
.table-quick-export span { margin-right: 4px; }
.table-quick-export button, .project-table .table-page-btn {
  min-height: 32px;
  padding: 4px 12px;
  font-size: 12px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-control);
  background: var(--surface-card);
  box-shadow: none;
}
.table-quick-export button { font-family: var(--font-mono); }
.project-table .table-segmented {
  background: transparent;
  border: 0;
  border-bottom: 1px solid var(--line-strong);
  border-radius: 0;
  padding: 0;
  gap: 0;
}
.project-table .table-segmented button {
  position: relative;
  min-height: 42px;
  border: 0;
  border-radius: var(--radius-control) var(--radius-control) 0 0;
  box-shadow: none;
  transform: none;
  font-size: 14px;
}
.project-table .table-segmented button::after {
  content: '';
  position: absolute;
  inset: auto 0 -1px;
  height: 2px;
  background: var(--accent);
  transform: scaleX(0);
}
.project-table .table-segmented .is-active::after { transform: scaleX(1); }
.project-table .table-segmented :is(button:hover, .is-active),
.project-table :is(.table-quick-export button, .table-page-btn, .table-col-item):enabled:hover,
.project-table .table-col-item[aria-pressed="true"] {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
}
.project-table .table-data-card {
  gap: 10px;
  padding: 12px var(--sheet-pad);
  box-shadow: var(--specular-top);
}
.project-table .table-data-scroll {
  max-height: clamp(300px, 54dvh, 780px);
  scroll-padding: 46px 0 0 58px;
}
.project-table .table-data-scroll[aria-busy="true"] { opacity: .5; }
.project-table .table-compact {
  border-collapse: separate;
  border-spacing: 0;
  font: 12px/1.5 var(--font-mono);
}
.project-table .table-compact thead th { z-index: 2; }
.project-table .table-compact .row-number {
  left: 0;
  text-align: right;
  width: 1%;
  font-variant-numeric: tabular-nums;
  color: var(--muted);
}
.project-table .table-compact thead .row-number { z-index: 3; }
.project-table .table-compact tbody .row-number { top: auto; z-index: 1; font-weight: 400; }
.project-table .table-compact tbody tr:nth-child(even) { background: color-mix(in srgb, var(--surface-subtle) 48%, transparent); }
.project-table .table-compact tbody tr:hover { background: var(--accent-soft); }
.project-table .table-compact .selected-column {
  background: color-mix(in srgb, var(--accent) 10%, var(--surface-card));
  color: var(--accent);
}
.project-table .table-page-info { display: flex; align-items: center; gap: 7px; font-size: 13px; }
.project-table .table-page-info input {
  width: 6ch;
  min-height: 30px;
  padding: 3px;
  text-align: center;
  font: inherit;
  appearance: textfield;
}
.table-page-info input::-webkit-inner-spin-button { appearance: none; }
.project-table .table-col-item { text-align: left; box-shadow: none; }
.project-table :is(.table-disclosure-group, .table-publish-card, .table-footer-card) {
  background: transparent;
  border: 0;
  border-bottom: 1px solid var(--line-strong);
  border-radius: 0;
  box-shadow: none;
}
.project-table .table-publish-card {
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: 12px;
}
.project-table .table-publish-link { grid-column: 1 / -1; }
.project-table .table-publish-controls { justify-self: end; width: min(100%, 420px); }
.project-table :is(.table-export-title, .table-disclosure > summary) { font-size: 13px; color: var(--ink); }
@container dataset (max-width: 680px) {
  .project-table .table-selector-row { flex-wrap: wrap; }
  .project-table .table-quick-export { order: 1; flex-basis: 100%; }
  .project-table .table-quick-export button { flex: 1; padding-inline: 4px; }
  .project-table .table-publish-card { grid-template-columns: minmax(0, 1fr); }
  .project-table .table-publish-controls { width: 100%; }
  .project-table .table-segmented button { font-size: 12px; gap: 3px; }
}
@container dataset (max-width: 430px) {
  .project-table .table-segmented .project-icon { display: none; }
  .project-table .table-page-btn { padding-inline: 6px; }
  .project-table .table-data-head { flex-wrap: wrap; }
}
@media (prefers-reduced-motion: no-preference) {
  :root:not([data-motion="reduced"]) .project-table .table-segmented button::after {
    transition: transform 210ms ease-out;
  }
}
</style>
