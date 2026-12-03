<script setup lang="ts">
import CatalogSearchPanel from './CatalogSearchPanel.vue'
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ApiError } from '../api'
import { CATALOG_EXPORT_OPTIONS, catalogsApi } from '../api/catalogs'
import type { CatalogDetail, CatalogFormat, CatalogQuery, CatalogQueryInput, CatalogResult } from '../api/catalogs'
import { useProjects } from '../stores/projects'
import CatalogPreview from './CatalogPreview.vue'
import CatalogPlots from './CatalogPlots.vue'
import CatalogPositionMatch from './CatalogPositionMatch.vue'
import UiSelect from './UiSelect.vue'

const props = defineProps<{ detail: CatalogDetail; initialQuery?: CatalogQuery | null; initialStatement?: string | null }>()
const emit = defineEmits<{ error: [unknown]; notice: [string]; copied: [{ projectId: string; datasetId: string }] }>()
type Condition = NonNullable<CatalogQuery['conditions']>[number]
type Rule = { id: number; column: string; operator: Condition['operator']; value: string; value_max: string }
const modes = [{ value: 'form', label: '筛选查询' }, { value: 'sql', label: 'SQL / ADQL' }]
const mode = ref(props.initialStatement ? 'sql' : 'form')
const statement = ref(props.initialStatement || `SELECT * FROM cat.${props.detail.entry.key} LIMIT 50`)
const sqlInputRef = ref<HTMLTextAreaElement | null>(null)
const columns = computed(() => (props.detail.data.columns ?? []).map(column => ({ value: column.name, label: column.name })))
const sortOptions = computed(() => [{ value: '', label: '原始顺序' }, ...columns.value])
const orderOptions = [{ value: 'asc', label: '升序' }, { value: 'desc', label: '降序' }]
const startingQuery = props.initialQuery
const form = reactive({
  orderBy: startingQuery?.order_by || '', direction: startingQuery?.descending ? 'desc' : 'asc',
  limit: startingQuery?.row_limit ?? 20000, useCone: Boolean(startingQuery?.cone),
  ra: startingQuery?.cone ? String(startingQuery.cone.ra_deg) : '',
  dec: startingQuery?.cone ? String(startingQuery.cone.dec_deg) : '',
  radius: startingQuery?.cone ? String(startingQuery.cone.radius_deg * 60) : '10',
})
const selected = ref<string[]>(startingQuery?.columns || [])
const rules = ref<Rule[]>((startingQuery?.conditions || []).map((rule, index) => ({
  ...rule, id: index + 1, value: String(rule.value ?? ''), value_max: String(rule.value_max ?? ''),
})))
let nextRule = rules.value.length
// search-panel-v74
const searchState = ref<any>(null)
const searchColumns = computed(() => (((props.detail as any)?.data?.columns ?? []) as any[]))
const searchCatalogId = computed(() => String((props.detail as any)?.entry?.id ?? ''))
const searchVersion = computed(() => Number((props.detail as any)?.data?.version ?? (props.detail as any)?.version ?? (props.detail as any)?.entry?.latest_version ?? 1))
function onSearchChange(value: any) {
  searchState.value = value
}
async function searchToSql(value: any) {
  const api = catalogsApi as any
  if (typeof api.searchCompile !== 'function') {
    emit('error', new Error('缺少 searchCompile 接口'))
    return
  }
  try {
    const res = await api.searchCompile({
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
    mode.value = 'sql' as any
    if (res.notes?.length) emit('notice', '已生成 SQL。' + res.notes.join('；') + '。')
  } catch (e) {
    emit('error', e)
  }
}

function addRule() {
  rules.value.push({ id: ++nextRule, column: columns.value[0]?.value || '', operator: '=', value: '', value_max: '' })
}
const comparisons = [
  { value: '=', label: '等于' }, { value: '!=', label: '不等于' }, { value: '<', label: '小于' },
  { value: '<=', label: '小于等于' }, { value: '>', label: '大于' }, { value: '>=', label: '大于等于' },
  { value: 'between', label: '介于' }, { value: 'contains', label: '包含文本' },
  { value: 'is_null', label: '为空' }, { value: 'is_not_null', label: '非空' },
] as const
const usesValue = (operator: Condition['operator']) => operator !== 'is_null' && operator !== 'is_not_null'
const busy = ref(false)
const result = ref<CatalogResult | null>(null)
const activeQuery = ref<CatalogQueryInput | null>(null)
const advanced = ref(false)
const copiedProject = ref('')
const copiedTable = ref('')
const format = ref<CatalogFormat>('ecsv')
const exportOptions = CATALOG_EXPORT_OPTIONS
const utility = ref<'plots' | 'positions' | ''>('')
const utilityDialog = ref<HTMLDialogElement | null>(null)

async function openUtility(kind: typeof utility.value) {
  utility.value = kind
  await nextTick()
  utilityDialog.value?.showModal()
}
const projects = useProjects()
const projectId = ref('')
const projectOptions = computed(() => projects.copyProjectOptions)
watch(
  [() => projects.projects, () => projects.defaultProjectId, () => projects.activeCustomProjectId],
  ([list, defaultId, activeCustom]) => {
    if (!list.length) return
    if (projectId.value && list.some(project => project.id === projectId.value)) return
    const matched = list.find(project => project.name.trim().toLowerCase() === props.detail.entry.group_name.trim().toLowerCase())
    projectId.value = activeCustom || matched?.id || defaultId || list[0]?.id || ''
  },
  { immediate: true },
)
const { id } = props.detail.entry
const { version } = props.detail.data

const rangeSummary = computed(() => {
  if (!result.value || !result.value.rows.length) return ''
  const start = (result.value.query.offset ?? 0) + 1
  const end = start + result.value.rows.length - 1
  return `显示第 ${start}–${end} 行`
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
    throw new Error('请填写完整的天区中心与半径。')
  }
  return { offset: 0, query: {
    columns: selected.value.length ? [...selected.value] : null,
    conditions: rules.value.map(rule => ({ column: rule.column, operator: rule.operator,
      value: usesValue(rule.operator) ? rule.value : null,
      value_max: rule.operator === 'between' ? rule.value_max : null })),
    order_by: form.orderBy || null,
    descending: form.direction === 'desc',
    row_limit: form.limit,
    ...({ search: searchState.value } as {}),
    offset: 0,
    page_size: 50,
    cone: form.useCone ? { ra_deg: Number(form.ra), dec_deg: Number(form.dec), radius_deg: Number(form.radius) / 60 } : null,
  } }
}

async function run(request?: CatalogQueryInput, offset = 0) {
  if (busy.value) return
  busy.value = true
  try {
    const query = request || currentQuery()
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
    activeQuery.value = input
    copiedProject.value = ''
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

async function deliver(action: 'original' | 'export' | 'copy' | 'archive') {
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
    if (action === 'copy' && query) {
      const dataset = await catalogsApi.copy(id, version, query, projectId.value)
      copiedProject.value = projectId.value
      copiedTable.value = dataset.id
      emit('copied', { projectId: projectId.value, datasetId: dataset.id })
      emit('notice', '已保存到项目数据表。')
    }
  } catch (failure) {
    emit('error', failure)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  void run(startingQuery ? { query: startingQuery, offset: 0 } : undefined)
  if (props.detail.entry.policy.allow_copy) {
    void projects.loadWithDefault().catch(failure => emit('error', failure))
  }
})
</script>

<template>
  <section class="ui-card catalog-card" aria-label="查询与预览">
    <header class="catalog-section-head">
      <div class="catalog-section-heading">
        <span class="catalog-section-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24">
            <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3" />
          </svg>
        </span>
        <div>
          <h2>查询与预览</h2>
          <p class="catalog-section-sub">通过条件筛选器或只读 SQL / ADQL 检索当前星表版本</p>
        </div>
      </div>
      <div class="catalog-actions">
        <div class="ui-segmented catalog-segmented" aria-label="查询方式">
          <button v-for="item in modes" :key="item.value" type="button" :aria-pressed="mode === item.value" @click="mode = item.value">{{ item.label }}</button>
        </div>
        <button v-if="detail.entry.policy.allow_download" type="button" class="button-secondary" :disabled="busy" @click="deliver('original')">下载原始文件</button>
        <button v-if="detail.entry.policy.allow_download" type="button" class="button-secondary" :disabled="busy" @click="deliver('archive')">下载整表</button>
        <button type="button" class="button-secondary" @click="openUtility('plots')">统计与绘图</button>
        <button v-if="detail.data.coordinates" type="button" class="button-secondary" @click="openUtility('positions')">匹配坐标列表</button>
      </div>
    </header>

    <form class="catalog-form" @submit.prevent="run()">
      <template v-if="mode === 'form'">
        <CatalogSearchPanel class="cmp-sp-in-pane" :columns="searchColumns" :catalog-id="searchCatalogId" :version="searchVersion" allow-sql @change="onSearchChange" @to-sql="searchToSql" />
        <div class="catalog-input-row">
          <label>排序字段<UiSelect v-model="form.orderBy" :options="sortOptions" aria-label="排序字段" /></label>
          <label>排序方向<UiSelect v-model="form.direction" :options="orderOptions" :disabled="!form.orderBy" aria-label="排序方向" /></label>
          <label>最多行数<input v-model.number="form.limit" type="number" min="1" max="250000" required /></label>
        </div>
        <details class="catalog-disclosure">
          <summary>选择返回字段{{ selected.length ? `（已选 ${selected.length} 列）` : '（默认全部）' }}</summary>
          <div class="catalog-disclosure-body">
            <div class="catalog-checks">
              <label v-for="column in detail.data.columns" :key="column.name" class="catalog-check-chip">
                <input v-model="selected" type="checkbox" :value="column.name" />
                <span>{{ column.name }}</span>
              </label>
            </div>
            <small>留空时返回全部字段。</small>
          </div>
        </details>
        <div v-if="rules.length" class="catalog-rules-stack">
          <div v-for="(rule, index) in rules" :key="rule.id" class="catalog-condition">
            <UiSelect v-model="rule.column" :options="columns" :aria-label="`条件 ${index + 1} 字段`" />
            <UiSelect v-model="rule.operator" :options="comparisons" :aria-label="`条件 ${index + 1} 运算符`" />
            <input v-if="usesValue(rule.operator)" v-model="rule.value" :aria-label="`条件 ${index + 1} 值`" maxlength="256" placeholder="输入筛选值" required />
            <input v-if="rule.operator === 'between'" v-model="rule.value_max" :aria-label="`条件 ${index + 1} 上界`" maxlength="256" placeholder="输入上界" required />
            <button type="button" class="catalog-condition-remove" :aria-label="`移除条件 ${index + 1}`" @click="rules.splice(index, 1)">移除</button>
          </div>
        </div>
        <div class="catalog-actions">
          <button type="button" class="button-secondary" :disabled="rules.length === 12" @click="addRule">+ 添加筛选条件</button>
          <label v-if="detail.data.coordinates" class="catalog-check">
            <input v-model="form.useCone" type="checkbox" />
            <span>按天区圆锥筛选</span>
          </label>
        </div>
        <div v-if="form.useCone" class="catalog-cone-box">
          <div class="catalog-input-row">
            <label>中心赤经（ICRS °）<input v-model="form.ra" inputmode="decimal" placeholder="例如 132.83" required /></label>
            <label>中心赤纬（ICRS °）<input v-model="form.dec" inputmode="decimal" placeholder="例如 11.82" required /></label>
            <label>半径（角分）<input v-model="form.radius" inputmode="decimal" placeholder="例如 3" required /></label>
          </div>
        </div>
      </template>

      <template v-else>
        <div class="catalog-sql-editor-shell">
          <div class="catalog-sql-editor-bar">
            <div class="ui-pill-list">
              <span class="ui-pill ui-pill-accent">只读 SQL / ADQL</span>
              <span class="ui-pill ui-pill-mono">FROM cat.{{ detail.entry.key }}</span>
            </div>
            <span class="catalog-shortcut-hint">Ctrl + Enter 快速运行</span>
          </div>
          <textarea
            ref="sqlInputRef"
            v-model="statement"
            class="catalog-sql catalog-sql-textarea"
            aria-label="只读查询语句"
            rows="4"
            maxlength="4096"
            spellcheck="false"
            required
            @keydown.ctrl.enter.prevent="run()"
            @keydown.meta.enter.prevent="run()"
          />
          <div class="catalog-sql-fields-strip catalog-sql-fields-compact">
            <span class="catalog-sql-helper-label">字段快插</span>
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
        <small>支持选列、WHERE、AND、BETWEEN、IS [NOT] NULL、ORDER BY、TOP 或 LIMIT。ICRS 星表支持 CONTAINS 天区条件（半径单位为度）。</small>
      </template>

      <div class="catalog-actions">
        <button type="submit" class="button-primary" :disabled="busy">{{ busy ? '处理中…' : '运行查询' }}</button>
      </div>
    </form>

    <template v-if="result && activeQuery">
      <div class="catalog-results-block">
        <div class="catalog-heading">
          <div class="ui-pill-list" aria-live="polite">
            <span class="ui-pill ui-pill-success">{{ advanced ? `本页 ${result.rows.length} 行` : `命中 ${result.total_rows} 行` }}</span>
            <span v-if="rangeSummary" class="ui-pill ui-pill-neutral">{{ rangeSummary }}</span>
            <span v-if="result.truncated" class="ui-pill ui-pill-warning">限定前 {{ result.query.row_limit }} 行</span>
          </div>
          <div class="catalog-actions">
            <button type="button" :disabled="busy || !result.query.offset" @click="run(activeQuery, Math.max(0, (result.query.offset ?? 0) - (result.query.page_size ?? 50)))">上一页</button>
            <button type="button" :disabled="busy || (result.query.offset ?? 0) + result.rows.length >= Math.min(result.total_rows, result.query.row_limit ?? result.total_rows)" @click="run(activeQuery, (result.query.offset ?? 0) + result.rows.length)">下一页</button>
          </div>
        </div>
        <CatalogPreview :columns="result.columns" :rows="result.rows" label="星表查询结果" />
        <div v-if="advanced || detail.entry.policy.allow_download || detail.entry.policy.allow_copy" class="catalog-actions catalog-delivery">
          <template v-if="advanced || detail.entry.policy.allow_download">
            <UiSelect v-model="format" :options="exportOptions" variant="compact" aria-label="导出格式" />
            <button type="button" :disabled="busy" @click="deliver('export')">导出结果</button>
          </template>
          <template v-if="!advanced && detail.entry.policy.allow_copy">
            <UiSelect v-model="projectId" :options="projectOptions" variant="compact" placeholder="选择项目" aria-label="目标项目" />
            <button type="button" :disabled="busy || !projectId || !result.total_rows" @click="deliver('copy')">送入项目</button>
            <RouterLink v-if="copiedProject" class="catalog-inline-link" :to="{ path: '/', query: { project: copiedProject, result: 'tables', table_dataset: copiedTable } }">打开项目数据表 →</RouterLink>
          </template>
        </div>
      </div>
    </template>
    <Teleport to="body">
      <dialog ref="utilityDialog" class="catalog-modal-dialog is-wide" aria-label="星表分析" @close="utility = ''">
        <header class="catalog-modal-header">
          <h2>{{ utility === 'plots' ? '统计与绘图' : '坐标列表匹配' }}</h2>
          <button type="button" class="catalog-modal-close" aria-label="关闭" @click="utilityDialog?.close()">×</button>
        </header>
        <div class="catalog-modal-body">
          <CatalogPlots v-if="utility === 'plots'" :detail="detail" :selection="advanced ? null : result?.query" @error="emit('error', $event)" />
          <CatalogPositionMatch v-else-if="utility === 'positions'" :detail="detail" @error="emit('error', $event)" />
        </div>
      </dialog>
    </Teleport>
  </section>
</template>
