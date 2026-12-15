<script setup lang="ts">
import { preferences } from '../stores/workspacePreferences'
import { computed, reactive, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogEntry, CatalogMultiMatchRequest, CatalogMultiMatchResult, CatalogMultiMatchSide } from '../api/catalogs'
import { useI18n } from '../stores/locale'
import CatalogFilterChoices from './CatalogFilterChoices.vue'
import StatusNotice from './StatusNotice.vue'
import UiSelect from './UiSelect.vue'

const { bi } = useI18n()

type Operator = '=' | '!=' | '<' | '<=' | '>' | '>=' | 'between' | 'contains' | 'is_null' | 'is_not_null'
type Rule = { id: number; column: string; operator: Operator; value: string; value_max: string }
type Side = { id: string; radius: number | string | null; extra: string[]; rules: Rule[]; columns: string[]; loading: boolean }

const props = defineProps<{ entries: CatalogEntry[] }>()
const MAX_TABLES = 10
const radiusPresets = [1, 2, 5, 10] as const
const operators: Array<{ value: Operator; label: string }> = [
  { value: '=', label: '等于' }, { value: '!=', label: '不等于' },
  { value: '<', label: '小于' }, { value: '<=', label: '小于等于' },
  { value: '>', label: '大于' }, { value: '>=', label: '大于等于' },
  { value: 'between', label: '介于' }, { value: 'contains', label: '包含文本' },
  { value: 'is_null', label: '为空' }, { value: 'is_not_null', label: '不为空' },
]
const radius = ref<number | string>(Number(preferences.match))
const sides = reactive<Side[]>([newSide(), newSide()])
const busy = ref(false)
const error = ref('')
const result = ref<CatalogMultiMatchResult | null>(null)
const active = ref<CatalogMultiMatchRequest | null>(null)
const offset = ref(0)
let ruleSeq = 0

const catalogs = computed(() =>
  (props.entries ?? [])
    .filter(entry => entry.asset_type === 'catalog')
    .map(entry => ({ id: entry.id, version: entry.latest_version, label: entry.name })),
)
const catalogOptions = computed(() => [
  { value: '', label: bi('请选择星表', 'Select catalog') },
  ...catalogs.value.map(entry => ({ value: entry.id, label: entry.label })),
])

function newSide(): Side {
  return { id: '', radius: null, extra: [], rules: [], columns: [], loading: false }
}
function entryOf(id: string) {
  return catalogs.value.find(e => e.id === id)
}
function message(e: unknown) {
  return e instanceof Error ? e.message : String(e)
}
function usesValue(op: Operator) {
  return op !== 'is_null' && op !== 'is_not_null'
}
function toNum(v: unknown) {
  return v === null || v === undefined || v === '' ? null : Number(v)
}
async function onPick(side: Side) {
  side.columns = []
  side.extra = []
  side.rules = []
  const entry = entryOf(side.id)
  if (!entry) return
  side.loading = true
  try {
    const res = await catalogsApi.regionColumns({ catalog_id: entry.id, version: entry.version })
    side.columns = res.columns.map(column => column.name)
  } catch (e) {
    error.value = message(e)
  } finally {
    side.loading = false
  }
}
function addRule(side: Side) {
  if (side.rules.length < 12) {
    side.rules.push({ id: ++ruleSeq, column: side.columns[0] ?? '', operator: '=', value: '', value_max: '' })
  }
}
function conditionsOf(side: Side) {
  return side.rules
    .filter(r => r.column && (!usesValue(r.operator) || r.value !== '') && (r.operator !== 'between' || r.value_max !== ''))
    .map(r => ({
      column: r.column,
      operator: r.operator,
      value: usesValue(r.operator) ? r.value : null,
      value_max: r.operator === 'between' ? r.value_max : null,
    }))
}
function sidePayload(side: Side, primary: boolean): CatalogMultiMatchSide {
  const entry = entryOf(side.id)!
  const body: CatalogMultiMatchSide = {
    catalog_id: entry.id,
    version: entry.version,
    selection: { conditions: conditionsOf(side) },
    extra_columns: side.extra.slice(0, 20),
  }
  if (!primary) {
    const r = toNum(side.radius)
    if (r !== null) body.radius_arcsec = r
  }
  return body
}
function buildPayload(): CatalogMultiMatchRequest | null {
  if (sides.some(s => !s.id || !entryOf(s.id))) {
    error.value = '请为每一行选择星表。'
    return null
  }
  if (new Set(sides.map(s => s.id)).size !== sides.length) {
    error.value = '同一张星表不能重复选择。'
    return null
  }
  return {
    primary: sidePayload(sides[0], true),
    secondaries: sides.slice(1).map(s => sidePayload(s, false)),
    radius_arcsec: toNum(radius.value) ?? 2,
    offset: 0,
  }
}
async function run(next = 0) {
  if (busy.value) return
  error.value = ''
  const payload = next && active.value ? active.value : buildPayload()
  if (!payload) return
  busy.value = true
  try {
    result.value = await catalogsApi.matchMulti({ ...payload, offset: next })
    active.value = { ...payload, offset: 0 }
    offset.value = next
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
async function exportResult() {
  if (!active.value || busy.value) return
  busy.value = true
  try {
    await catalogsApi.matchMultiExport({ ...active.value, offset: 0 }, 'ecsv')
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="cmp-mm">
    <section class="cmp-mm-deck">
      <p class="cmp-rf-hint cmp-mm-intro">
        {{ bi('以主表 t1 坐标为基准，依次与各副表做最近邻匹配；列名冲突时自动加 t2_、t3_… 前缀，匹配角距记为 tN_sep_arcsec。', 'Matches each secondary table against primary table t1 by nearest neighbor; conflicting columns receive t2_, t3_ prefixes.') }}
      </p>

      <div class="cmp-mm-grid">
        <div v-for="(side, i) in sides" :key="i" class="cmp-mm-card">
          <div class="cmp-rf-title">
            <div class="cmp-rf-title-left">
              <span class="ui-pill" :class="i === 0 ? 'ui-pill-accent' : 'ui-pill-neutral'">{{ i === 0 ? 't1' : `t${i + 1}` }}</span>
              <strong>{{ i === 0 ? bi('主表', 'Primary Table') : bi(`副表 ${i}`, `Secondary ${i}`) }}</strong>
            </div>
            <button v-if="i > 0 && sides.length > 2" type="button" class="catalog-condition-remove" @click="sides.splice(i, 1)">{{ bi('移除', 'Remove') }}</button>
          </div>
          <div class="cmp-rf-row">
            <UiSelect v-model="side.id" :options="catalogOptions" :aria-label="bi('选择星表', 'Select catalog')" full-width @change="onPick(side)" />
            <input v-if="i > 0" v-model.number="side.radius" class="cmp-mm-side-rad" type="number" min="0.05" max="300" step="any" :placeholder="bi('单独半径 (″)', 'Radius (″)')" />
          </div>
          <p v-if="side.loading" class="cmp-rf-hint">{{ bi('正在读取列信息…', 'Loading columns…') }}</p>
          <template v-if="side.columns.length">
            <div class="cmp-mm-extras">
              <CatalogFilterChoices v-model="side.extra" :values="side.columns" :limit="20" :label="bi('附带输出列（默认 ID 与坐标）', 'Extra columns (optional)')" />
            </div>
            <div v-for="rule in side.rules" :key="rule.id" class="cmp-rf-row">
              <UiSelect v-model="rule.column" :options="side.columns.map(name => ({ value: name, label: name }))" :aria-label="bi('筛选列', 'Column')" variant="compact" />
              <UiSelect v-model="rule.operator" :options="operators" :aria-label="bi('运算符', 'Operator')" variant="compact" />
              <input v-if="usesValue(rule.operator)" v-model="rule.value" maxlength="256" :placeholder="rule.operator === 'between' ? bi('下界', 'Min') : bi('值', 'Value')" />
              <input v-if="rule.operator === 'between'" v-model="rule.value_max" maxlength="256" :placeholder="bi('上界', 'Max')" />
              <button type="button" class="catalog-condition-remove" @click="side.rules.splice(side.rules.indexOf(rule), 1)">{{ bi('删除', 'Delete') }}</button>
            </div>
            <div class="cmp-rf-row">
              <button type="button" class="button-secondary catalog-mini-btn" :disabled="side.rules.length >= 12" @click="addRule(side)">{{ bi('+ 添加筛选条件', '+ Add Filter') }}</button>
            </div>
          </template>
        </div>
      </div>

      <div class="cmp-match-controls cmp-mm-footer">
        <div class="cmp-match-params">
          <label class="cmp-radius-input">
            <span>{{ bi('默认匹配半径', 'Default Radius') }}</span>
            <input v-model.number="radius" type="number" min="0.05" max="300" step="any" />
            <small>{{ bi('角秒', 'arcsec') }}</small>
          </label>
          <div class="cmp-radius-presets" role="group" :aria-label="bi('常用角秒半径', 'Common radii')">
            <button
              v-for="r in radiusPresets"
              :key="r"
              type="button"
              class="cmp-mini-chip"
              :aria-pressed="Number(radius) === r"
              @click="radius = r"
            >
              {{ r }}″
            </button>
          </div>
        </div>

        <div class="cmp-match-actions">
          <button type="button" class="button-secondary" :disabled="sides.length >= MAX_TABLES" @click="sides.push(newSide())">
            {{ bi(`+ 添加副表（${sides.length} / ${MAX_TABLES}）`, `+ Add Table (${sides.length}/${MAX_TABLES})`) }}
          </button>
          <button type="button" class="button-primary cmp-match-run-btn" :disabled="busy" @click="run(0)">
            {{ busy ? bi('正在匹配…', 'Matching…') : bi('开始多表匹配', 'Run Multi-Table Match') }}
          </button>
        </div>
      </div>
    </section>

    <StatusNotice v-if="error" :title="bi('多表匹配未完成', 'Multi-Match Failed')" :message="error" @dismiss="error = ''" />

    <section v-if="result" class="cmp-mm-results">
      <div class="cmp-mm-results-head">
        <div class="ui-pill-list">
          <strong class="sql-wb-results-title">{{ bi('多表匹配结果', 'Multi-Match Results') }}</strong>
          <span class="ui-pill ui-pill-neutral">{{ bi(`共 ${result.total_rows} 行`, `${result.total_rows} rows`) }}</span>
          <span class="ui-pill ui-pill-success">{{ bi(`全部副表命中 ${result.matched} 行`, `${result.matched} matched all`) }}</span>
        </div>
        <div class="cmp-match-actions">
          <button type="button" class="button-secondary catalog-mini-btn" :disabled="!offset || busy" @click="run(offset - 50)">{{ bi('上一页', 'Prev') }}</button>
          <button type="button" class="button-secondary catalog-mini-btn" :disabled="offset + 50 >= result.total_rows || busy" @click="run(offset + 50)">{{ bi('下一页', 'Next') }}</button>
          <button type="button" class="button-secondary catalog-mini-btn" :disabled="busy" @click="exportResult">{{ bi('导出匹配结果', 'Export Results') }}</button>
        </div>
      </div>
      <div class="ui-pill-list cmp-mm-per-table">
        <span v-for="t in result.per_table" :key="String(t.index)" class="ui-pill ui-pill-neutral">
          t{{ t.index }} {{ t.catalog }}：
          <template v-if="t.role === 'primary'">{{ bi(`主表 ${t.rows} 行`, `${t.rows} rows`) }}</template>
          <template v-else>{{ bi(`命中 ${t.matched} / ${t.rows} 行（${t.radius_arcsec}″）`, `${t.matched}/${t.rows} (${t.radius_arcsec}″)`) }}</template>
        </span>
      </div>
      <p v-for="w in result.warnings" :key="w" class="cmp-rf-hint">{{ w }}</p>
      <div class="cmp-mm-table-wrap">
        <table class="cmp-mm-table">
          <thead>
            <tr><th v-for="c in result.columns" :key="c.name">{{ c.name }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="(row, ri) in result.rows" :key="ri">
              <td v-for="(cell, ci) in row" :key="ci">{{ cell ?? '' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>
