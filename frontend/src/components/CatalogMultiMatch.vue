<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'

type Operator = '=' | '!=' | '<' | '<=' | '>' | '>=' | 'between' | 'contains' | 'is_null' | 'is_not_null'
type Rule = { id: number; column: string; operator: Operator; value: string; value_max: string }
type Side = { id: string; radius: number | string | null; extra: string[]; rules: Rule[]; columns: string[]; loading: boolean }

const props = defineProps<{ entries: any[] }>()
const api = catalogsApi as any
const MAX_TABLES = 10
const operators: Array<{ value: Operator; label: string }> = [
  { value: '=', label: '等于' }, { value: '!=', label: '不等于' },
  { value: '<', label: '小于' }, { value: '<=', label: '小于等于' },
  { value: '>', label: '大于' }, { value: '>=', label: '大于等于' },
  { value: 'between', label: '介于' }, { value: 'contains', label: '包含文本' },
  { value: 'is_null', label: '为空' }, { value: 'is_not_null', label: '不为空' },
]
const radius = ref<number | string>(2)
const sides = reactive<Side[]>([newSide(), newSide()])
const busy = ref(false)
const error = ref('')
const result = ref<any>(null)
const active = ref<any>(null)
const offset = ref(0)
let ruleSeq = 0

const catalogs = computed(() =>
  (props.entries ?? [])
    .filter((e: any) => !e?.asset_type || e.asset_type === 'catalog')
    .map((e: any) => ({ id: String(e.id), version: e.latest_version, label: String(e.name ?? e.title ?? e.key ?? e.id) })),
)

function newSide(): Side {
  return { id: '', radius: null, extra: [], rules: [], columns: [], loading: false }
}
function entryOf(id: string) {
  return catalogs.value.find(e => e.id === id)
}
function message(e: unknown) {
  const x = e as any
  return String(x?.message ?? x?.detail ?? e)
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
  if (typeof api.regionColumns !== 'function') {
    error.value = '缺少列信息接口 regionColumns，请把安装脚本的输出发给开发者。'
    return
  }
  side.loading = true
  try {
    const res = await api.regionColumns({ catalog_id: entry.id, version: entry.version })
    side.columns = (res?.columns ?? []).map((c: any) => String(c?.name ?? c)).filter(Boolean)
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
function sidePayload(side: Side, primary: boolean) {
  const entry = entryOf(side.id)!
  const body: Record<string, unknown> = {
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
function buildPayload() {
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
  if (typeof api.matchMulti !== 'function') {
    error.value = '缺少多表匹配接口 matchMulti，请把安装脚本的输出发给开发者。'
    return
  }
  busy.value = true
  try {
    result.value = await api.matchMulti({ ...payload, offset: next })
    active.value = { ...payload, offset: 0 }
    offset.value = next
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
async function exportResult() {
  if (!active.value || busy.value || typeof api.matchMultiExport !== 'function') return
  busy.value = true
  try {
    await api.matchMultiExport({ match: { ...active.value, offset: 0 }, format: 'ecsv' })
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="cmp-mm">
    <p class="cmp-rf-hint">
      第 1 张为主表，其余每张副表各自用主表坐标做最近邻匹配。结果行数等于主表（筛选后）行数，未匹配上的副表列留空；
      副表列名冲突时自动加 t2_、t3_… 前缀，每张副表的匹配距离列为 tN_sep_arcsec。筛选条件在匹配之前执行。
    </p>
    <div class="cmp-mm-bar">
      <label>默认匹配半径（角秒）<input v-model.number="radius" type="number" min="0.05" max="300" step="any" /></label>
    </div>
    <div v-for="(side, i) in sides" :key="i" class="cmp-rf-table">
      <div class="cmp-rf-title">
        <strong>{{ i === 0 ? '主表 t1' : '副表 t' + (i + 1) }}</strong>
        <button v-if="i > 0 && sides.length > 2" type="button" class="sql-wb-page-btn" @click="sides.splice(i, 1)">移除</button>
      </div>
      <div class="cmp-rf-row">
        <select v-model="side.id" aria-label="选择星表" @change="onPick(side)">
          <option value="">请选择星表</option>
          <option v-for="e in catalogs" :key="e.id" :value="e.id">{{ e.label }}</option>
        </select>
        <input v-if="i > 0" v-model.number="side.radius" type="number" min="0.05" max="300" step="any" placeholder="本表半径（角秒，留空用默认）" />
      </div>
      <p v-if="side.loading" class="cmp-rf-hint">正在读取列信息…</p>
      <template v-if="side.columns.length">
        <p class="cmp-rf-hint">附带输出的列（按住 Ctrl 多选，最多 20 列；不选则只输出 ID 和坐标）</p>
        <select v-model="side.extra" multiple size="4" class="cmp-mm-multi" aria-label="附带输出的列">
          <option v-for="name in side.columns" :key="name" :value="name">{{ name }}</option>
        </select>
        <div v-for="rule in side.rules" :key="rule.id" class="cmp-rf-row">
          <select v-model="rule.column" aria-label="筛选列">
            <option v-for="name in side.columns" :key="name" :value="name">{{ name }}</option>
          </select>
          <select v-model="rule.operator" aria-label="运算符">
            <option v-for="op in operators" :key="op.value" :value="op.value">{{ op.label }}</option>
          </select>
          <input v-if="usesValue(rule.operator)" v-model="rule.value" maxlength="256" :placeholder="rule.operator === 'between' ? '下界' : '值'" />
          <input v-if="rule.operator === 'between'" v-model="rule.value_max" maxlength="256" placeholder="上界" />
          <button type="button" class="sql-wb-page-btn" @click="side.rules.splice(side.rules.indexOf(rule), 1)">删除</button>
        </div>
        <div class="cmp-rf-row">
          <button type="button" class="sql-wb-page-btn" :disabled="side.rules.length >= 12" @click="addRule(side)">+ 筛选条件</button>
        </div>
      </template>
    </div>
    <div class="cmp-mm-actions">
      <button type="button" class="button-secondary" :disabled="sides.length >= MAX_TABLES" @click="sides.push(newSide())">
        + 添加副表（{{ sides.length }} / {{ MAX_TABLES }}）
      </button>
      <button type="button" class="button-primary" :disabled="busy" @click="run(0)">开始多表匹配</button>
    </div>
    <p v-if="error" class="cmp-mm-error">{{ error }}</p>
    <template v-if="result">
      <p class="cmp-mm-summary">共 {{ result.total_rows }} 行；在全部副表中都匹配上的有 {{ result.matched }} 行。</p>
      <ul class="cmp-rf-hint">
        <li v-for="t in result.per_table" :key="t.index">
          t{{ t.index }} {{ t.catalog }}：
          <template v-if="t.role === 'primary'">主表 {{ t.rows }} 行</template>
          <template v-else>匹配上 {{ t.matched }} 行（半径 {{ t.radius_arcsec }}″，参与匹配 {{ t.rows }} 行）</template>
        </li>
      </ul>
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
      <div class="cmp-mm-actions">
        <button type="button" class="sql-wb-page-btn" :disabled="!offset || busy" @click="run(offset - 50)">上一页</button>
        <button type="button" class="sql-wb-page-btn" :disabled="offset + 50 >= result.total_rows || busy" @click="run(offset + 50)">下一页</button>
        <button type="button" class="sql-wb-page-btn" :disabled="busy" @click="exportResult">导出匹配结果</button>
      </div>
    </template>
  </div>
</template>
