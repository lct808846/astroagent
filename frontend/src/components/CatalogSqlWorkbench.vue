<script setup lang="ts">
import { preferences } from '../stores/workspacePreferences'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ApiError } from '../api'
import { CATALOG_EXPORT_OPTIONS, catalogsApi } from '../api/catalogs'
import type { CatalogDetail, CatalogEntry, CatalogFormat, CatalogQueryInput, CatalogResult } from '../api/catalogs'
import { useI18n } from '../stores/locale'
import CatalogConversationTarget, { type ConversationDeliveryTarget, type CopiedConversationTarget } from './CatalogConversationTarget.vue'
import CatalogPicker from './CatalogPicker.vue'
import CatalogPreview from './CatalogPreview.vue'
import UiSelect from './UiSelect.vue'

const { bi } = useI18n()

interface SqlTemplate {
  id: string
  label: string
  sql: string
}

interface SqlHistoryItem {
  sql: string
  catalogKey: string
  totalRows: number
  elapsedMs: number
  ranAt: string
}

const props = defineProps<{
  entries: CatalogEntry[]
  activeCatalogId?: string
  activeVersion?: number
  preferredProjectId?: string
}>()

const emit = defineEmits<{
  error: [unknown]
  notice: [string]
  selectCatalog: [id: string, version?: number]
  openDetail: [id: string, version?: number]
}>()

const selectedId = ref(props.activeCatalogId || '')
const selectedVersion = ref<number | undefined>(props.activeVersion)
const detail = ref<CatalogDetail | null>(null)
const loadingDetail = ref(false)
const busy = ref(false)
const statement = ref('')
const editorRef = ref<HTMLTextAreaElement | null>(null)
const gutterRef = ref<HTMLElement | null>(null)
const result = ref<CatalogResult | null>(null)
const activeQuery = ref<CatalogQueryInput | null>(null)
const advanced = ref(false)
const elapsedMs = ref<number | null>(null)
const history = ref<SqlHistoryItem[]>([])
const inspectorTab = ref<'schema' | 'history'>('schema')
const columnFilter = ref('')
const format = ref<CatalogFormat>(preferences.catalogExport)
const copiedTarget = ref<CopiedConversationTarget | null>(null)
const copiedKey = ref(false)

const exportOptions = CATALOG_EXPORT_OPTIONS

let detailRevision = 0
let copyTimer: ReturnType<typeof setTimeout> | undefined
let lastLoadedKey = ''

const versionOptions = computed(() =>
  detail.value?.versions.map(version => ({ value: version, label: bi(`第 ${version} 版`, `v${version}`) })) || [],
)

const lineCount = computed(() => Math.max(5, statement.value.split('\n').length))

const defaultConeCenter = computed(() => {
  const sources = [detail.value?.data.coverage || '', detail.value?.entry.description || '']
  for (const text of sources) {
    const match = text.match(/\(\s*(-?\d+(?:\.\d+)?)\s*°?\s*[,，]\s*(-?\d+(?:\.\d+)?)\s*°?\s*\)/)
    if (match) return { ra: match[1], dec: match[2] }
  }
  return { ra: '132.83', dec: '11.82' }
})

const templates = computed<SqlTemplate[]>(() => {
  const current = detail.value
  if (!current) return []
  const key = current.entry.key
  const cols = current.data.columns ?? []
  const coordCols = new Set(
    current.data.coordinates ? [current.data.coordinates.longitude, current.data.coordinates.latitude] : [],
  )
  const previewCols = cols.slice(0, 6).map(col => col.name).join(', ')
  const sortCol =
    cols.find(col => ['number', 'integer'].includes(col.kind) && !coordCols.has(col.name))?.name
    || cols.find(col => ['number', 'integer'].includes(col.kind))?.name
    || cols[0]?.name
  const list: SqlTemplate[] = [
    {
      id: 'preview',
      label: bi('前 50 行预览', 'First 50 rows'),
      sql: `SELECT * FROM cat.${key}\nLIMIT 50`,
    },
  ]
  if (sortCol) {
    list.push({
      id: 'ordered',
      label: bi(`按 ${sortCol} 升序`, `Order by ${sortCol}`),
      sql: `SELECT ${previewCols}\nFROM cat.${key}\nWHERE ${sortCol} IS NOT NULL\nORDER BY ${sortCol} ASC\nLIMIT 50`,
    })
  }
  if (current.data.coordinates?.frame === 'icrs') {
    const { longitude, latitude } = current.data.coordinates
    const { ra, dec } = defaultConeCenter.value
    list.push({
      id: 'cone',
      label: bi('ICRS 天区圆锥', 'ICRS Sky Cone'),
      sql: `SELECT ${previewCols}\nFROM cat.${key}\nWHERE 1 = CONTAINS(POINT(${longitude}, ${latitude}), CIRCLE(${ra}, ${dec}, 0.08))\nLIMIT 100`,
    })
  }
  if (cols.length) {
    const target = sortCol || cols[0].name
    list.push({
      id: 'notnull',
      label: bi('非空筛选', 'Non-null Filter'),
      sql: `SELECT *\nFROM cat.${key}\nWHERE ${target} IS NOT NULL\nLIMIT 50`,
    })
  }
  return list
})

const adqlSnippets = computed(() => {
  const current = detail.value
  const coords = current?.data.coordinates
  const { ra, dec } = defaultConeCenter.value
  const items = [
    { label: 'BETWEEN', snippet: 'BETWEEN 10 AND 15' },
    { label: 'IS NOT NULL', snippet: 'IS NOT NULL' },
    { label: 'ORDER BY', snippet: 'ORDER BY ' },
  ]
  if (coords?.frame === 'icrs') {
    items.unshift({
      label: 'CONTAINS(CIRCLE)',
      snippet: `1 = CONTAINS(POINT(${coords.longitude}, ${coords.latitude}), CIRCLE(${ra}, ${dec}, 0.08))`,
    })
  }
  return items
})

const filteredColumns = computed(() => {
  const cols = detail.value?.data.columns || []
  const q = columnFilter.value.trim().toLowerCase()
  if (!q) return cols
  return cols.filter(col =>
    col.name.toLowerCase().includes(q)
    || (col.unit || '').toLowerCase().includes(q)
    || (col.description || '').toLowerCase().includes(q),
  )
})

const rangeSummary = computed(() => {
  if (!result.value || !result.value.rows.length) return ''
  const start = (result.value.query.offset ?? 0) + 1
  const end = start + result.value.rows.length - 1
  return bi(`第 ${start}–${end} 行`, `Rows ${start}–${end}`)
})

const canPrev = computed(() => Boolean(result.value && (result.value.query.offset ?? 0) > 0))
const canNext = computed(() => {
  if (!result.value) return false
  const limit = Math.min(result.value.total_rows, result.value.query.row_limit ?? result.value.total_rows)
  return (result.value.query.offset ?? 0) + result.value.rows.length < limit
})

function coordRole(colName: string): string {
  const coords = detail.value?.data.coordinates
  if (!coords) return ''
  if (coords.longitude === colName) return 'RA'
  if (coords.latitude === colName) return 'Dec'
  return ''
}

function formatKindLabel(kind: string): string {
  if (kind === 'number') return 'float'
  if (kind === 'integer') return 'int'
  if (kind === 'boolean') return 'bool'
  return 'text'
}

async function loadCatalog(id: string, version?: number) {
  const revision = ++detailRevision
  if (!id) {
    detail.value = null
    result.value = null
    activeQuery.value = null
    loadingDetail.value = false
    return
  }
  loadingDetail.value = true
  try {
    const loaded = await catalogsApi.detail(id, version)
    if (revision !== detailRevision) return
    detail.value = loaded
    selectedId.value = loaded.entry.id
    selectedVersion.value = loaded.data.version
    columnFilter.value = ''
    if (loaded.entry.key !== lastLoadedKey || !statement.value.trim()) {
      statement.value = `SELECT * FROM cat.${loaded.entry.key}\nLIMIT 50`
      result.value = null
      activeQuery.value = null
      elapsedMs.value = null
      lastLoadedKey = loaded.entry.key
    }
  } catch (failure) {
    if (revision === detailRevision) emit('error', failure)
  } finally {
    if (revision === detailRevision) loadingDetail.value = false
  }
}

watch(
  () => [props.activeCatalogId, props.activeVersion] as const,
  ([id, version]) => {
    if (id && (id !== selectedId.value || (version && version !== selectedVersion.value))) {
      void loadCatalog(id, version)
    }
  },
)

watch(
  () => props.entries,
  entries => {
    if (!entries.length) return
    const existing = entries.find(entry => entry.id === selectedId.value)
    if (!existing) {
      const preferred =
        entries.find(entry => entry.id === props.activeCatalogId)
        || (props.preferredProjectId ? entries.find(entry => entry.group_id === props.preferredProjectId) : undefined)
        || entries[0]
      void loadCatalog(preferred.id, preferred.id === props.activeCatalogId ? props.activeVersion : undefined)
    }
  },
  { immediate: true },
)

function chooseCatalog(id: string) {
  if (!id) return
  emit('selectCatalog', id)
  void loadCatalog(id)
}

function chooseVersion(version: number) {
  if (!selectedId.value) return
  emit('selectCatalog', selectedId.value, version)
  void loadCatalog(selectedId.value, version)
}

function applyTemplate(sql: string, runImmediately = false) {
  statement.value = sql
  if (runImmediately) {
    void execute(0)
    return
  }
  void nextTick(() => editorRef.value?.focus())
}

function insertToken(token: string, raw = false) {
  const el = editorRef.value
  if (!el) {
    statement.value = statement.value ? `${statement.value} ${token}` : token
    return
  }
  const start = el.selectionStart ?? statement.value.length
  const end = el.selectionEnd ?? statement.value.length
  const before = statement.value.slice(0, start)
  const after = statement.value.slice(end)
  const spacer = raw
    ? (before && !/[\s(]$/.test(before) ? ' ' : '')
    : (before && !/[\s,(]$/.test(before) ? ', ' : '')
  statement.value = `${before}${spacer}${token}${after}`
  const caret = start + spacer.length + token.length
  void nextTick(() => {
    el.focus()
    el.setSelectionRange(caret, caret)
  })
}

function onEditorKeydown(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault()
    void execute(0)
    return
  }
  if (event.key === 'Tab') {
    event.preventDefault()
    const el = editorRef.value
    if (!el) return
    const start = el.selectionStart ?? 0
    const end = el.selectionEnd ?? 0
    statement.value = `${statement.value.slice(0, start)}  ${statement.value.slice(end)}`
    void nextTick(() => {
      el.setSelectionRange(start + 2, start + 2)
    })
  }
}

function syncGutterScroll() {
  if (editorRef.value && gutterRef.value) {
    gutterRef.value.scrollTop = editorRef.value.scrollTop
  }
}

async function copyTableKey() {
  if (!detail.value) return
  try {
    await navigator.clipboard.writeText(`cat.${detail.value.entry.key}`)
    copiedKey.value = true
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { copiedKey.value = false }, 1600)
  } catch { /* Ignore clipboard errors */ }
}

async function execute(offset = 0) {
  if (busy.value || !detail.value) return
  const text = statement.value.trim()
  if (!text) return
  busy.value = true
  const startedAt = performance.now()
  try {
    const input: CatalogQueryInput = { statement: text, offset }
    let data: CatalogResult
    try {
      data = await catalogsApi.query(detail.value.entry.id, detail.value.data.version, input)
      advanced.value = false
    } catch (failure) {
      if (!(failure instanceof ApiError) || !['catalog_statement_invalid', 'catalog_table_mismatch'].includes(failure.code)) throw failure
      const output = await catalogsApi.sql(text, offset)
      advanced.value = true
      data = {
        reference: { catalog_id: detail.value.entry.id, version: detail.value.data.version },
        query: { offset, row_limit: 250000, page_size: 50, descending: false },
        columns: output.columns, rows: output.rows,
        total_rows: offset + output.rows.length + (output.has_more ? 1 : 0),
        truncated: false,
      }
    }
    result.value = data
    activeQuery.value = input
    const ms = Math.max(1, Math.round(performance.now() - startedAt))
    elapsedMs.value = ms
    copiedTarget.value = null
    if (offset === 0) {
      const now = new Date()
      const ranAt = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}:${String(now.getSeconds()).padStart(2, '0')}`
      history.value = [
        { sql: text, catalogKey: detail.value.entry.key, totalRows: data.total_rows, elapsedMs: ms, ranAt },
        ...history.value.filter(item => item.sql !== text),
      ].slice(0, 10)
    }
  } catch (failure) {
    if (offset === 0) {
      result.value = null
      activeQuery.value = null
      elapsedMs.value = null
    }
    emit('error', failure)
  } finally {
    busy.value = false
  }
}

async function deliver(action: 'export' | 'copy', target?: ConversationDeliveryTarget) {
  if (busy.value || !detail.value || !activeQuery.value) return
  busy.value = true
  try {
    if (action === 'export') {
      if (advanced.value && activeQuery.value.statement) {
        await catalogsApi.exportSql(activeQuery.value.statement, format.value)
      } else {
        await catalogsApi.export(detail.value.entry.id, detail.value.data.version, activeQuery.value, format.value)
      }
    } else if (target) {
      const dataset = await catalogsApi.copy(
        detail.value.entry.id,
        detail.value.data.version,
        activeQuery.value,
        target.projectId,
        target.conversationId,
      )
      copiedTarget.value = {
        projectId: target.projectId,
        conversationId: target.conversationId,
        datasetId: dataset.id,
      }
      emit('notice', bi(`SQL 查询结果已送入对话「${target.conversationTitle}」。`, `SQL results sent to "${target.conversationTitle}".`))
    }
  } catch (failure) {
    emit('error', failure)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  if (props.activeCatalogId && !detail.value) {
    void loadCatalog(props.activeCatalogId, props.activeVersion)
  }
})

onBeforeUnmount(() => {
  clearTimeout(copyTimer)
})
</script>

<template>
  <section class="catalog-workbench sql-wb" :aria-label="bi('只读 SQL 查询工作区', 'Read-only SQL Query Workbench')" :aria-busy="loadingDetail || busy">
    <div v-if="!entries.length" class="catalog-wb-empty-canvas">
      <p class="ui-empty-inline">
        {{ bi('当前天文数据库尚无已发布的星表，请联系管理员导入星表。', 'No published catalogs in archive yet. Ask an administrator to import one.') }}
      </p>
    </div>

    <template v-else>
      <header class="sql-wb-toolbar">
        <div class="sql-wb-target-group">
          <CatalogPicker
            class="sql-wb-picker"
            :model-value="selectedId"
            :entries="entries"
            :prefer-project-id="preferredProjectId"
            :disabled="loadingDetail || busy"
            :aria-label="bi('按分类选择 SQL 查询目标星表', 'Select target catalog for SQL query')"
            :placeholder="bi('按分类选择星表…', 'Select catalog by group…')"
            @update:model-value="chooseCatalog"
          />
          <UiSelect
            v-if="detail"
            :model-value="selectedVersion"
            :options="versionOptions"
            variant="compact"
            :disabled="loadingDetail || busy"
            :aria-label="bi('选择星表版本', 'Select catalog version')"
            @update:model-value="chooseVersion"
          />
          <button
            v-if="detail"
            type="button"
            class="catalog-key-chip"
            :title="bi('点击复制表名 cat.' + detail.entry.key, 'Click to copy table name cat.' + detail.entry.key)"
            @click="copyTableKey"
          >
            <code>cat.{{ detail.entry.key }}</code>
            <span>{{ copiedKey ? bi('已复制', 'Copied') : bi('复制', 'Copy') }}</span>
          </button>
          <button
            v-if="detail"
            type="button"
            class="sql-wb-meta-btn"
            @click="emit('openDetail', detail.entry.id, detail.data.version)"
          >
            {{ bi('元数据', 'Metadata') }}
          </button>
        </div>

        <div class="sql-wb-run-group">
          <button
            type="button"
            class="button-secondary sql-wb-reset-btn"
            :disabled="busy || !templates.length"
            @click="applyTemplate(templates[0].sql)"
          >
            {{ bi('重置示例', 'Reset Example') }}
          </button>
          <button
            type="button"
            class="button-primary sql-wb-run-btn"
            :disabled="busy || !detail || !statement.trim()"
            @click="execute(0)"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <polygon points="6 4 20 12 6 20 6 4" />
            </svg>
            <span>{{ busy ? bi('执行中…', 'Running…') : bi('运行 SQL', 'Run SQL') }}</span>
            <kbd v-if="!busy">Ctrl ↵</kbd>
          </button>
        </div>
      </header>

      <div v-if="detail" class="sql-wb-body">
        <div class="sql-wb-main">
          <div class="sql-wb-editor-pane">
            <div class="sql-wb-editor-bar">
              <div class="sql-wb-templates" role="group" :aria-label="bi('快捷 SQL 模板', 'Quick SQL templates')">
                <span class="ui-pill ui-pill-accent">SQL / ADQL</span>
                <button
                  v-for="tpl in templates"
                  :key="tpl.id"
                  type="button"
                  class="catalog-template-chip"
                  :disabled="busy"
                  @click="applyTemplate(tpl.sql)"
                >
                  {{ tpl.label }}
                </button>
              </div>
              <span class="sql-wb-limit-hint">{{ bi('只读 · 单次上限 5 秒', 'Read-only · 5s max') }}</span>
            </div>

            <div class="sql-wb-code-wrap">
              <div ref="gutterRef" class="sql-wb-gutter" aria-hidden="true">
                <span v-for="n in lineCount" :key="n">{{ n }}</span>
              </div>
              <textarea
                ref="editorRef"
                v-model="statement"
                class="catalog-sql sql-wb-textarea"
                :aria-label="bi('只读 SQL 查询语句', 'Read-only SQL statement')"
                rows="6"
                maxlength="4096"
                spellcheck="false"
                :placeholder="bi('例如：SELECT * FROM cat.twomass_m67 LIMIT 50', 'e.g. SELECT * FROM cat.twomass_m67 LIMIT 50')"
                @keydown="onEditorKeydown"
                @scroll="syncGutterScroll"
              />
            </div>
          </div>

          <section class="sql-wb-results-pane" :aria-label="bi('SQL 查询结果', 'SQL Query Results')">
            <header class="sql-wb-results-bar">
              <div class="ui-pill-list" aria-live="polite">
                <strong class="sql-wb-results-title">{{ bi('查询结果', 'Results') }}</strong>
                <template v-if="result && activeQuery">
                  <span class="ui-pill ui-pill-success">{{ advanced ? bi(`本页 ${result.rows.length} 行`, `${result.rows.length} rows`) : bi(`命中 ${result.total_rows} 行`, `${result.total_rows} matched`) }}</span>
                  <span v-if="rangeSummary" class="ui-pill ui-pill-neutral">{{ rangeSummary }}</span>
                  <span v-if="result.truncated" class="ui-pill ui-pill-warning">{{ bi(`限定前 ${result.query.row_limit} 行`, `Capped at ${result.query.row_limit} rows`) }}</span>
                  <span v-if="elapsedMs !== null" class="ui-pill ui-pill-mono">{{ elapsedMs }} ms</span>
                </template>
                <span v-else class="sql-wb-idle-note">
                  {{ bi(`${detail.entry.group_name} · ${detail.data.row_count} 行 · ${detail.data.columns?.length ?? 0} 列`, `${detail.entry.group_name} · ${detail.data.row_count} rows · ${detail.data.columns?.length ?? 0} cols`) }}
                </span>
              </div>

              <div class="catalog-actions">
                <template v-if="result && activeQuery">
                  <button
                    type="button"
                    class="sql-wb-page-btn"
                    :disabled="busy || !canPrev"
                    @click="execute(Math.max(0, (result.query.offset ?? 0) - (result.query.page_size ?? 50)))"
                  >
                    {{ bi('上一页', 'Prev') }}
                  </button>
                  <button
                    type="button"
                    class="sql-wb-page-btn"
                    :disabled="busy || !canNext"
                    @click="execute((result.query.offset ?? 0) + result.rows.length)"
                  >
                    {{ bi('下一页', 'Next') }}
                  </button>
                </template>
                <button
                  v-else
                  type="button"
                  class="sql-wb-page-btn"
                  :disabled="busy || !statement.trim()"
                  @click="execute(0)"
                >
                  {{ bi('立即执行预览', 'Run Preview') }}
                </button>
              </div>
            </header>

            <div class="sql-wb-results-body">
              <div v-if="busy && !result" class="sql-wb-loading-rows" aria-hidden="true">
                <div class="sql-wb-loading-row" />
                <div class="sql-wb-loading-row" />
                <div class="sql-wb-loading-row" />
              </div>

              <CatalogPreview
                v-else-if="result && activeQuery"
                class="sql-wb-table"
                :columns="result.columns"
                :rows="result.rows"
                :label="bi('SQL 查询结果', 'SQL Query Results')"
              />

              <div v-else class="sql-wb-ready-state">
                <p class="ui-empty-inline">
                  {{ bi('编辑上方 SQL / ADQL 或点击右侧字段名快速插入，按 ', 'Edit SQL / ADQL above or click a column on the right to insert, then press ') }}<code>Ctrl + Enter</code>{{ bi(' 执行只读检索。', ' to run read-only query.') }}
                </p>
              </div>
            </div>

            <footer
              v-if="result && activeQuery && (advanced || detail.entry.policy.allow_download || detail.entry.policy.allow_copy)"
              class="sql-wb-delivery-bar"
            >
              <div v-if="advanced || detail.entry.policy.allow_download" class="sql-wb-delivery-group">
                <UiSelect v-model="format" :options="exportOptions" variant="compact" :aria-label="bi('SQL 结果导出格式', 'SQL export format')" />
                <button type="button" class="sql-wb-page-btn" :disabled="busy" @click="deliver('export')">{{ bi('导出结果', 'Export Results') }}</button>
              </div>
              <div v-if="!advanced && detail.entry.policy.allow_copy" class="sql-wb-delivery-group">
                <CatalogConversationTarget
                  :preferred-group-name="detail.entry.group_name"
                  :disabled="busy"
                  :can-send="Boolean(result.total_rows)"
                  button-class="sql-wb-page-btn"
                  :copied-target="copiedTarget"
                  @send="target => deliver('copy', target)"
                  @error="emit('error', $event)"
                />
              </div>
            </footer>
          </section>
        </div>

        <aside class="sql-wb-inspector" :aria-label="bi('星表字段结构与运行历史', 'Catalog schema and history')">
          <div class="sql-wb-inspector-head">
            <div class="ui-segmented sql-wb-inspector-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                :aria-selected="inspectorTab === 'schema'"
                :aria-pressed="inspectorTab === 'schema'"
                @click="inspectorTab = 'schema'"
              >
                {{ bi('字段', 'Columns') }} ({{ detail.data.columns?.length ?? 0 }})
              </button>
              <button
                type="button"
                role="tab"
                :aria-selected="inspectorTab === 'history'"
                :aria-pressed="inspectorTab === 'history'"
                @click="inspectorTab = 'history'"
              >
                {{ bi('历史', 'History') }} ({{ history.length }})
              </button>
            </div>
          </div>

          <div v-if="inspectorTab === 'schema'" class="sql-wb-inspector-body">
            <div class="sql-wb-table-summary">
              <span class="ui-pill ui-pill-neutral">{{ bi(`${detail.data.row_count} 行 · ${detail.data.columns?.length ?? 0} 列`, `${detail.data.row_count} rows · ${detail.data.columns?.length ?? 0} cols`) }}</span>
              <span v-if="detail.data.coordinates" class="ui-pill ui-pill-gaia">
                {{ detail.data.coordinates.frame.toUpperCase() }} ({{ detail.data.coordinates.longitude }}, {{ detail.data.coordinates.latitude }})
              </span>
            </div>

            <label v-if="(detail.data.columns?.length ?? 0) > 6" class="sql-wb-col-search">
              <span class="catalog-sr-only">{{ bi('筛选字段', 'Filter columns') }}</span>
              <input v-model="columnFilter" type="search" :placeholder="bi('筛选字段名或单位…', 'Filter column or unit…')" />
            </label>

            <div class="sql-wb-col-hint">{{ bi('点击字段名插入光标位置', 'Click column name to insert at cursor') }}</div>

            <ul class="sql-wb-col-list">
              <li v-for="col in filteredColumns" :key="col.name">
                <button
                  type="button"
                  class="sql-wb-col-item"
                  :title="`${bi('插入', 'Insert')} ${col.name}${col.description ? ' — ' + col.description : ''}`"
                  @click="insertToken(col.name)"
                >
                  <span class="sql-wb-col-top">
                    <span class="sql-wb-col-name">
                      <code>{{ col.name }}</code>
                      <span v-if="coordRole(col.name)" class="sql-wb-coord-badge">{{ coordRole(col.name) }}</span>
                    </span>
                    <span class="sql-wb-col-type">
                      {{ formatKindLabel(col.kind) }}<template v-if="col.unit"> · {{ col.unit }}</template>
                    </span>
                  </span>
                  <span v-if="col.description" class="sql-wb-col-desc">{{ col.description }}</span>
                </button>
              </li>
              <li v-if="!filteredColumns.length" class="sql-wb-col-empty">
                <p class="ui-empty-inline">{{ bi('没有匹配的字段。', 'No matching columns.') }}</p>
              </li>
            </ul>

            <div class="sql-wb-snippets">
              <span class="sql-wb-col-hint">{{ bi('常用 ADQL 片段', 'Common ADQL Snippets') }}</span>
              <div class="sql-wb-snippet-list">
                <button
                  v-for="item in adqlSnippets"
                  :key="item.label"
                  type="button"
                  class="catalog-col-chip"
                  @click="insertToken(item.snippet, true)"
                >
                  <code>{{ item.label }}</code>
                </button>
              </div>
            </div>
          </div>

          <div v-else class="sql-wb-inspector-body">
            <ul v-if="history.length" class="sql-wb-history-list">
              <li v-for="(item, idx) in history" :key="idx" class="sql-wb-history-item">
                <button
                  type="button"
                  class="sql-wb-history-load"
                  :title="item.sql"
                  @click="applyTemplate(item.sql)"
                >
                  <code>{{ item.sql.replace(/\s+/g, ' ') }}</code>
                  <small>{{ item.ranAt }} · {{ bi(`命中 ${item.totalRows} 行`, `${item.totalRows} rows`) }} · {{ item.elapsedMs }} ms</small>
                </button>
                <button
                  type="button"
                  class="sql-wb-history-run"
                  :aria-label="bi('重新运行此 SQL', 'Re-run this SQL')"
                  :title="bi('重新运行', 'Re-run')"
                  :disabled="busy"
                  @click="applyTemplate(item.sql, true)"
                >
                  ▶
                </button>
              </li>
            </ul>
            <p v-else class="ui-empty-inline">
              {{ bi('本会话还没有运行记录，执行 SQL 后会自动保留最近 10 条语句。', 'No query history yet in this session. Up to 10 recent statements are kept automatically.') }}
            </p>
          </div>
        </aside>
      </div>
    </template>
  </section>
</template>
