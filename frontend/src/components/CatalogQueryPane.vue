<script setup lang="ts">
import PreferenceConfirm from './PreferenceConfirm.vue'
import { preference, notifyQuery } from '../stores/workspacePreferences'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import CatalogSearchPanel from './CatalogSearchPanel.vue'
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { ApiError } from '../api'
import { CATALOG_EXPORT_OPTIONS, catalogsApi } from '../api/catalogs'
import type { CatalogDetail, CatalogFormat, CatalogQuery, CatalogQueryInput, CatalogResult, CatalogSearch } from '../api/catalogs'
import { activeDomain } from '../domains'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import SaveToProjectDialog from './SaveToProjectDialog.vue'
import CatalogPreview from './CatalogPreview.vue'
import CatalogPlots from './CatalogPlots.vue'
import CatalogPositionMatch from './CatalogPositionMatch.vue'
import UiSelect from './UiSelect.vue'

const { bi } = useI18n()
const projectsStore = useProjects()
const isAstro = computed(() => activeDomain.key === 'astronomy')

const props = defineProps<{
  detail: CatalogDetail
  initialQuery?: CatalogQuery | null
  initialStatement?: string | null
  projectId?: string
}>()
const emit = defineEmits<{
  error: [unknown]
  notice: [string]
  copied: [{ projectId: string; conversationId: string; datasetId: string }]
}>()
type Condition = NonNullable<CatalogQuery['conditions']>[number]
type Rule = { id: number; column: string; operator: Condition['operator']; value: string; value_max: string }
const modes = computed(() => (isAstro.value
  ? [{ value: 'form', label: bi('筛选查询', 'Filter Query') }, { value: 'sql', label: 'SQL / ADQL' }]
  : [{ value: 'form', label: bi('筛选查询', 'Filter Query') }]))
const mode = ref(props.initialStatement && isAstro.value ? 'sql' : 'form')
const statement = ref(props.initialStatement || `SELECT * FROM cat.${props.detail.entry.key} LIMIT 50`)
const sqlInputRef = ref<HTMLTextAreaElement | null>(null)
const columns = computed(() => (props.detail.data.columns ?? []).map(column => ({ value: column.name, label: column.name })))
const sortOptions = computed(() => [{ value: '', label: bi('原始顺序', 'Original order') }, ...columns.value])
const orderOptions = computed(() => [{ value: 'asc', label: bi('升序', 'Ascending') }, { value: 'desc', label: bi('降序', 'Descending') }])
const startingQuery = props.initialQuery
const form = reactive({
  orderBy: startingQuery?.order_by || '', direction: startingQuery?.descending ? 'desc' : 'asc',
  limit: startingQuery?.row_limit ?? Number(preference('catalogLimit')), useCone: Boolean(startingQuery?.cone),
  ra: startingQuery?.cone ? String(startingQuery.cone.ra_deg) : '',
  dec: startingQuery?.cone ? String(startingQuery.cone.dec_deg) : '',
  radius: startingQuery?.cone ? String(startingQuery.cone.radius_deg * 60) : String(preference('cone')),
})
const selected = ref<string[]>(startingQuery?.columns || [])
const rules = ref<Rule[]>((startingQuery?.conditions || []).map((rule, index) => ({
  ...rule, id: index + 1, value: String(rule.value ?? ''), value_max: String(rule.value_max ?? ''),
})))
let nextRule = rules.value.length
const searchState = ref<CatalogSearch | null>(null)
const searchColumns = computed(() => props.detail.data.columns ?? [])
const searchCatalogId = computed(() => props.detail.entry.id)
const searchVersion = computed(() => props.detail.data.version)
function onSearchChange(value: CatalogSearch | null) {
  searchState.value = value
}
async function searchToSql(value: CatalogSearch | null) {
  try {
    const res = await catalogsApi.searchCompile({
      catalog_id: searchCatalogId.value,
      version: searchVersion.value,
      query: {
        columns: selected.value.length ? [...selected.value] : null,
        conditions: rules.value.map(rule => ({ column: rule.column, operator: rule.operator,
          value: usesValue(rule.operator) ? rule.value : null,
          value_max: rule.operator === 'between' ? rule.value_max : null })),
        order_by: form.orderBy || null,
        descending: form.direction === 'desc',
        row_limit: form.limit,
        search: value,
      },
    })
    statement.value = res.sql
    mode.value = 'sql'
    if (res.notes?.length) emit('notice', '已生成 SQL。' + res.notes.join('；') + '。')
  } catch (e) {
    emit('error', e)
  }
}

function addRule() {
  rules.value.push({ id: ++nextRule, column: columns.value[0]?.value || '', operator: '=', value: '', value_max: '' })
}
const comparisons = computed(() => [
  { value: '=', label: bi('等于', '=') }, { value: '!=', label: bi('不等于', '!=') }, { value: '<', label: bi('小于', '<') },
  { value: '<=', label: bi('小于等于', '<=') }, { value: '>', label: bi('大于', '>') }, { value: '>=', label: bi('大于等于', '>=') },
  { value: 'between', label: bi('介于', 'between') }, { value: 'contains', label: bi('包含文本', 'contains') },
  { value: 'is_null', label: bi('为空', 'is null') }, { value: 'is_not_null', label: bi('非空', 'not null') },
] as const)
const usesValue = (operator: Condition['operator']) => operator !== 'is_null' && operator !== 'is_not_null'
const busy = ref(false)
const addingToProject = ref(false)
const result = ref<CatalogResult | null>(null)
const activeQuery = ref<CatalogQueryInput | null>(null)
const advanced = ref(false)
const projectSave = ref<InstanceType<typeof SaveToProjectDialog> | null>(null)
const copiedTarget = ref<{ projectId: string; datasetId: string } | null>(null)
const format = ref<CatalogFormat>(preference('catalogExport'))
const exportOptions = CATALOG_EXPORT_OPTIONS
const utility = ref<'plots' | 'positions' | ''>('')
const utilityDialog = ref<HTMLDialogElement | null>(null)

async function openUtility(kind: typeof utility.value) {
  utility.value = kind
  await nextTick()
  utilityDialog.value?.showModal()
}
const { id } = props.detail.entry
const { version } = props.detail.data
const queryConfirm = ref<InstanceType<typeof PreferenceConfirm>>()
const savedKey = 'astroagent.catalog.recent.' + id + '.' + version + (props.projectId ? '.' + props.projectId : '')
const saved = ref(false)
function downloadRecord() {
  try {
    const record = localStorage.getItem(savedKey)
    if (!record) return
    const data = JSON.parse(record)
    if (!props.detail.entry.policy.allow_download) delete data.page
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
    link.download = 'catalog-' + id + '-' + version + '.json'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  } catch { emit('error', new Error(bi('无法读取查询记录','Cannot read query'))) }
}

const rangeSummary = computed(() => {
  if (!result.value || !result.value.rows.length) return ''
  const start = (result.value.query.offset ?? 0) + 1
  const end = start + result.value.rows.length - 1
  return bi(`显示第 ${start}–${end} 行`, `Rows ${start}–${end}`)
})

function insertColumnToken(colName: string) {
  const el = sqlInputRef.value
  if (!el) {
    statement.value = `${statement.value} ${colName}`
    return
  }
  const start = el.selectionStart ?? statement.value.length
  const end = el.selectionEnd ?? statement.value.length
  const before = statement.value.slice(0, start)
  const after = statement.value.slice(end)
  const spacer = before && !/[\s,(]$/.test(before) ? ', ' : ''
  statement.value = `${before}${spacer}${colName}${after}`
  const caret = start + spacer.length + colName.length
  void nextTick(() => {
    el.focus()
    el.setSelectionRange(caret, caret)
  })
}

function currentQuery(): CatalogQueryInput {
  if (mode.value === 'sql') return { statement: statement.value, offset: 0 }
  if (form.useCone && [form.ra, form.dec, form.radius].some(value => value === '')) {
    throw new Error(bi('请填写完整的天区中心与半径。', 'Enter full sky center and radius.'))
  }
  return { offset: 0, query: {
    columns: selected.value.length ? [...selected.value] : null,
    conditions: rules.value.map(rule => ({ column: rule.column, operator: rule.operator,
      value: usesValue(rule.operator) ? rule.value : null,
      value_max: rule.operator === 'between' ? rule.value_max : null })),
    order_by: form.orderBy || null,
    descending: form.direction === 'desc',
    row_limit: form.limit,
    search: searchState.value,
    offset: 0,
    page_size: Number(preference('rows')),
    cone: form.useCone ? { ra_deg: Number(form.ra), dec_deg: Number(form.dec), radius_deg: Number(form.radius) / 60 } : null,
  } }
}

async function run(request?: CatalogQueryInput, offset = 0, initial = false) {
  if (busy.value) return
  busy.value = true
  try {
    const query = request || currentQuery()
    const limit = query.query?.row_limit ?? 250000
    if (offset === 0 && (query.statement || props.detail.data.row_count >= 100000) && preference('confirmLarge') === 'on' && limit >= 100000 &&
        !await queryConfirm.value?.ask(bi('大规模查询可能需要较长时间，继续执行？','Large query may take some time. Continue?'))) return
    const input = query.query ? { offset: 0, query: { ...query.query, offset } } : { ...query, offset }
    try {
      result.value = await catalogsApi.query(id, version, input)
      advanced.value = false
    } catch (failure) {
      if (!input.statement || !(failure instanceof ApiError)
          || !['catalog_statement_invalid', 'catalog_table_mismatch'].includes(failure.code)) throw failure
      const data = await catalogsApi.sql(input.statement, offset)
      advanced.value = true
      result.value = {
        reference: { catalog_id: id, version },
        query: { offset, row_limit: 250000, page_size: 50, descending: false },
        columns: data.columns, rows: data.rows,
        total_rows: offset + data.rows.length + (data.has_more ? 1 : 0), truncated: false,
      }
    }
    const snapshot = !advanced.value && props.detail.entry.policy.allow_download && preference('saveSnapshot') === 'on'
    if (!initial && !request && !offset && (preference('saveQuery') === 'on' || snapshot)) {
      try {
        localStorage.setItem(savedKey, JSON.stringify({
          id, version, sha256: props.detail.data.sha256, timestamp: new Date().toISOString(),
          input: preference('saveQuery') === 'on' ? input : undefined,
          scope: advanced.value ? 'cross-catalog' : 'catalog', projectId: props.projectId,
          page: snapshot ? { columns: result.value.columns, rows: result.value.rows, offset } : undefined,
        }))
        saved.value = true
      } catch { emit('error', new Error(bi('本机空间不足，未保存查询记录','Query record not saved'))) }
    }
    if (!initial && !offset && !request) notifyQuery()
    activeQuery.value = input
    copiedTarget.value = null
  } catch (failure) {
    if (!request) {
      result.value = null
      activeQuery.value = null
    }
    emit('error', failure)
  } finally {
    busy.value = false
  }
}

async function deliver(action: 'original' | 'export' | 'archive') {
  if (busy.value) return
  const query = activeQuery.value
  if (action !== 'original' && action !== 'archive' && !query) return
  busy.value = true
  try {
    if (action === 'original') await catalogsApi.downloadOriginal(id, version)
    if (action === 'archive') await catalogsApi.downloadCsv(id, version)
    if (action === 'export' && query) {
      if (advanced.value && query.statement) {
        await catalogsApi.exportSql(query.statement, format.value)
      } else {
        await catalogsApi.export(id, version, query, format.value)
      }
    }
  } catch (failure) {
    emit('error', failure)
  } finally {
    busy.value = false
  }
}

async function addResultsToProject() {
  const query = activeQuery.value
  if (!query || busy.value || addingToProject.value || !result.value?.total_rows || advanced.value || !props.detail.entry.policy.allow_copy) return
  const save = async (projectId: string) => {
    const dataset = await catalogsApi.copy(id, version, query, projectId)
    const target = { projectId, datasetId: dataset.id }
    if (activeQuery.value === query) copiedTarget.value = target
    emit('copied', { ...target, conversationId: '' })
    emit('notice', bi('查询结果已加入项目数据表。', 'Query results added to the project tables.'))
  }
  addingToProject.value = true
  try {
    await projectsStore.load()
    const projects = projectsStore.customProjects
    const target = props.projectId
      ? projects.find(project => project.id === props.projectId)
      : projects.length === 1 ? projects[0] : undefined
    if (target) {
      await save(target.id)
      projectsStore.invalidateProject(target.id)
      return
    }
    await projectSave.value?.open({
      title: bi('将查询结果加入项目', 'Add Query Results to Project'),
      confirmLabel: bi('加入项目', 'Add to Project'),
      defaultProjectId: props.projectId,
      showNameInput: false,
      allowCreateProject: false,
      onSave: save,
    })
  } catch (failure) {
    emit('error', failure)
  } finally {
    addingToProject.value = false
  }
}

onMounted(() => {
  try { saved.value = !!localStorage.getItem(savedKey) } catch { /* Storage unavailable. */ }
  void run(startingQuery ? { query: startingQuery, offset: 0 } : undefined, 0, true)
})
</script>

<template>
  <section class="ui-card catalog-card" :aria-label="bi('查询与预览', 'Query and Preview')">
    <header class="catalog-section-head">
      <div class="catalog-section-heading">
        <span class="catalog-section-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24">
            <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3" />
          </svg>
        </span>
        <div>
          <h2>{{ bi('查询与预览', 'Query & Preview') }}</h2>
          <p class="catalog-section-sub">{{ isAstro ? bi('通过条件筛选器或只读 SQL / ADQL 检索当前星表版本', 'Query this catalog version via filters or read-only SQL / ADQL') : bi('通过逐列条件与筛选器检索当前数据表版本', 'Query this table version via column constraints and filters') }}</p>
        </div>
      </div>
      <div class="catalog-actions">
        <div v-if="modes.length > 1" class="ui-segmented catalog-segmented" :aria-label="bi('查询方式', 'Query mode')">
          <button v-for="item in modes" :key="item.value" type="button" :aria-pressed="mode === item.value" @click="mode = item.value">{{ item.label }}</button>
        </div>
        <button v-if="detail.entry.policy.allow_download" type="button" class="button-secondary" :disabled="busy" @click="deliver('original')">{{ bi('下载原始文件', 'Download Original') }}</button>
        <button v-if="detail.entry.policy.allow_download" type="button" class="button-secondary" :disabled="busy" @click="deliver('archive')">{{ bi('下载整表', 'Download Full Table') }}</button>
        <button type="button" class="button-secondary" @click="openUtility('plots')">{{ bi('统计与绘图', 'Stats & Plots') }}</button>
        <button v-if="isAstro && detail.data.coordinates" type="button" class="button-secondary" @click="openUtility('positions')">{{ bi('匹配坐标列表', 'Match Coordinates') }}</button>
      </div>
    </header>

    <PreferenceConfirm ref="queryConfirm" />
    <p v-if="preference('estimate') === 'on'" class="small muted">
      {{ bi('原表行数', 'Source rows') }} {{ detail.data.row_count }} ·
      {{ mode === 'sql' ? bi('结果规模取决于语句','Size depends on SQL') : bi('最多返回','Up to') + ' ' + Math.min(detail.data.row_count || form.limit, form.limit) }}
    </p>
    <button v-if="saved" type="button" class="button-secondary" @click="downloadRecord">{{ bi('下载上次查询记录','Download last query') }}</button>
    <form class="catalog-form" @submit.prevent="run()">
      <div :key="mode" class="catalog-form catalog-query-mode-content">
        <template v-if="mode === 'form'">
          <CatalogSearchPanel class="cmp-sp-in-pane" :columns="searchColumns" :catalog-id="searchCatalogId" :version="searchVersion" :show-position="isAstro" :show-computed="isAstro" :allow-sql="isAstro" @change="onSearchChange" @to-sql="searchToSql" />
          <div class="catalog-input-row">
            <label>{{ bi('排序字段', 'Sort Column') }}<UiSelect v-model="form.orderBy" :options="sortOptions" :aria-label="bi('排序字段', 'Sort Column')" /></label>
            <label>{{ bi('排序方向', 'Sort Order') }}<UiSelect v-model="form.direction" :options="orderOptions" :disabled="!form.orderBy" :aria-label="bi('排序方向', 'Sort Order')" /></label>
            <label>{{ bi('最多行数', 'Row Limit') }}<input v-model.number="form.limit" type="number" min="1" max="250000" required /></label>
          </div>
          <details class="catalog-disclosure">
            <summary>{{ bi('选择返回字段', 'Select Columns') }}{{ selected.length ? bi(`（已选 ${selected.length} 列）`, ` (${selected.length} selected)`) : bi('（默认全部）', ' (All by default)') }}</summary>
            <div class="catalog-disclosure-body">
              <div class="catalog-checks">
                <label v-for="column in detail.data.columns" :key="column.name" class="catalog-check-chip">
                  <input v-model="selected" type="checkbox" :value="column.name" />
                  <span>{{ column.name }}</span>
                </label>
              </div>
              <small>{{ bi('留空时返回全部字段。', 'Leave empty to return all columns.') }}</small>
            </div>
          </details>
          <div v-if="rules.length" class="catalog-rules-stack">
            <div v-for="(rule, index) in rules" :key="rule.id" class="catalog-condition">
              <UiSelect v-model="rule.column" :options="columns" :aria-label="bi(`条件 ${index + 1} 字段`, `Rule ${index + 1} column`)" />
              <UiSelect v-model="rule.operator" :options="comparisons" :aria-label="bi(`条件 ${index + 1} 运算符`, `Rule ${index + 1} operator`)" />
              <input v-if="usesValue(rule.operator)" v-model="rule.value" :aria-label="bi(`条件 ${index + 1} 值`, `Rule ${index + 1} value`)" maxlength="256" :placeholder="bi('输入筛选值', 'Enter value')" required />
              <input v-if="rule.operator === 'between'" v-model="rule.value_max" :aria-label="bi(`条件 ${index + 1} 上界`, `Rule ${index + 1} upper bound`)" maxlength="256" :placeholder="bi('输入上界', 'Upper bound')" required />
              <button type="button" class="catalog-condition-remove" :aria-label="bi(`移除条件 ${index + 1}`, `Remove rule ${index + 1}`)" @click="rules.splice(index, 1)">{{ bi('移除', 'Remove') }}</button>
            </div>
          </div>
          <div class="catalog-actions">
            <button type="button" class="button-secondary" :disabled="rules.length === 12" @click="addRule">{{ bi('+ 添加筛选条件', '+ Add Filter') }}</button>
            <label v-if="isAstro && detail.data.coordinates" class="catalog-check">
              <input v-model="form.useCone" type="checkbox" />
              <span>{{ bi('按天区圆锥筛选', 'Filter by sky cone') }}</span>
            </label>
          </div>
          <div v-if="form.useCone" class="catalog-cone-box">
            <div class="catalog-input-row">
              <label>{{ bi('中心赤经（ICRS °）', 'Center RA (ICRS deg)') }}<input v-model="form.ra" inputmode="decimal" :placeholder="bi('例如 132.83', 'e.g. 132.83')" required /></label>
              <label>{{ bi('中心赤纬（ICRS °）', 'Center Dec (ICRS deg)') }}<input v-model="form.dec" inputmode="decimal" :placeholder="bi('例如 11.82', 'e.g. 11.82')" required /></label>
              <label>{{ bi('半径（角分）', 'Radius (arcmin)') }}<input v-model="form.radius" inputmode="decimal" :placeholder="bi('例如 3', 'e.g. 3')" required /></label>
            </div>
          </div>
        </template>

        <template v-else>
          <div class="catalog-sql-editor-shell">
            <div class="catalog-sql-editor-bar">
              <div class="ui-pill-list">
                <span class="ui-pill ui-pill-accent">{{ bi('只读 SQL / ADQL', 'Read-only SQL / ADQL') }}</span>
                <span class="ui-pill ui-pill-mono">FROM cat.{{ detail.entry.key }}</span>
              </div>
              <span class="catalog-shortcut-hint">{{ bi('Ctrl + Enter 快速运行', 'Ctrl + Enter to run') }}</span>
            </div>
            <textarea
              ref="sqlInputRef"
              v-model="statement"
              class="catalog-sql catalog-sql-textarea"
              :aria-label="bi('只读查询语句', 'Read-only query statement')"
              rows="4"
              maxlength="4096"
              spellcheck="false"
              required
              @keydown.ctrl.enter.prevent="run()"
              @keydown.meta.enter.prevent="run()"
            />
            <div class="catalog-sql-fields-strip catalog-sql-fields-compact">
              <span class="catalog-sql-helper-label">{{ bi('字段快插', 'Columns') }}</span>
              <button
                v-for="col in detail.data.columns"
                :key="col.name"
                type="button"
                class="catalog-col-chip"
                @click="insertColumnToken(col.name)"
              >
                <code>{{ col.name }}</code>
              </button>
            </div>
          </div>
          <small>{{ bi('支持选列、WHERE、AND、BETWEEN、IS [NOT] NULL、ORDER BY、TOP 或 LIMIT。ICRS 星表支持 CONTAINS 天区条件（半径单位为度）。', 'Supports SELECT columns, WHERE, AND, BETWEEN, IS [NOT] NULL, ORDER BY, TOP / LIMIT, and CONTAINS cone queries in degrees for ICRS catalogs.') }}</small>
        </template>
      </div>

      <div class="catalog-actions">
        <button type="submit" class="button-primary" :disabled="busy">{{ busy ? bi('处理中…', 'Running…') : bi('运行查询', 'Run Query') }}</button>
      </div>
    </form>

    <template v-if="result && activeQuery">
      <div class="catalog-results-block">
        <div class="catalog-heading">
          <div class="ui-pill-list" aria-live="polite">
            <span class="ui-pill ui-pill-success">{{ advanced ? bi(`本页 ${result.rows.length} 行`, `${result.rows.length} rows on page`) : bi(`命中 ${result.total_rows} 行`, `${result.total_rows} matched`) }}</span>
            <span v-if="rangeSummary" class="ui-pill ui-pill-neutral">{{ rangeSummary }}</span>
            <span v-if="result.truncated" class="ui-pill ui-pill-warning">{{ bi(`限定前 ${result.query.row_limit} 行`, `Capped at ${result.query.row_limit} rows`) }}</span>
          </div>
          <div class="catalog-actions">
            <button type="button" :disabled="busy || !result.query.offset" @click="run(activeQuery, Math.max(0, (result.query.offset ?? 0) - (result.query.page_size ?? 50)))">{{ bi('上一页', 'Prev') }}</button>
            <button type="button" :disabled="busy || (result.query.offset ?? 0) + result.rows.length >= Math.min(result.total_rows, result.query.row_limit ?? result.total_rows)" @click="run(activeQuery, (result.query.offset ?? 0) + result.rows.length)">{{ bi('下一页', 'Next') }}</button>
          </div>
        </div>
        <CatalogPreview :columns="result.columns" :rows="result.rows" :label="bi('星表查询结果', 'Catalog Query Results')" />
        <div v-if="advanced || detail.entry.policy.allow_download || detail.entry.policy.allow_copy" class="catalog-actions catalog-delivery">
          <template v-if="advanced || detail.entry.policy.allow_download">
            <UiSelect v-model="format" :options="exportOptions" variant="compact" :aria-label="bi('导出格式', 'Export format')" />
            <button type="button" :disabled="busy" @click="deliver('export')">{{ bi('导出结果', 'Export Results') }}</button>
          </template>
          <template v-if="!advanced && detail.entry.policy.allow_copy">
            <button type="button" :disabled="busy || addingToProject || !result.total_rows" @click="addResultsToProject">
              {{ bi('加入项目', 'Add to Project') }}
            </button>
            <RouterLink
              v-if="copiedTarget"
              class="catalog-inline-link"
              :to="{ path: '/projects/' + copiedTarget.projectId, query: { manage: 'data' } }"
            >{{ bi('打开项目数据表 →', 'Open Project Tables →') }}</RouterLink>
          </template>
        </div>
      </div>
    </template>
    <SaveToProjectDialog ref="projectSave" />
    <Teleport to="body">
      <dialog ref="utilityDialog" class="catalog-modal-dialog" :class="utility === 'plots' ? 'is-xl' : 'is-wide'" :aria-label="bi('星表分析', 'Catalog Analysis')" @close="utility = ''">
        <header class="catalog-modal-header">
          <h2>{{ utility === 'plots' ? bi('统计与绘图', 'Stats & Plots') : bi('坐标列表匹配', 'Coordinate Match') }}</h2>
          <button type="button" class="catalog-modal-close" :aria-label="bi('关闭', 'Close')" @click="closeDialogWithMotion(utilityDialog)">×</button>
        </header>
        <div class="catalog-modal-body">
          <CatalogPlots v-if="utility === 'plots'" :detail="detail" :selection="advanced ? null : result?.query" @error="emit('error', $event)" />
          <CatalogPositionMatch v-else-if="utility === 'positions'" :detail="detail" @error="emit('error', $event)" />
        </div>
      </dialog>
    </Teleport>
  </section>
</template>
