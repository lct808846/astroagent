<script setup lang="ts">
import { computed, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogDetail, CatalogPositionRequest, CatalogRows } from '../api/catalogs'
import { useI18n } from '../stores/locale'
import CatalogPreview from './CatalogPreview.vue'
import UiSelect from './UiSelect.vue'

const { bi } = useI18n()

const props = defineProps<{ detail: CatalogDetail }>()
const emit = defineEmits<{ error: [unknown] }>()
const positions = ref(''), radius = ref(2)
const mode = ref<CatalogPositionRequest['mode']>('nearest')
const keep = ref(true), loading = ref(false)
const result = ref<CatalogRows | null>(null)
const offset = ref(0)
const active = ref<CatalogPositionRequest | null>(null)
const options = computed(() => [{ value: 'nearest', label: bi('最近邻', 'Nearest neighbor') }, { value: 'all', label: bi('半径内全部', 'All within radius') }] as const)
const reference = computed(() => ({ catalog_id: props.detail.entry.id, version: props.detail.data.version }))
// colfilter-v1
type PosFilter = { column: string; min_value: number | string | null; max_value: number | string | null; text_contains: string }
const filters = ref<PosFilter[]>([])
const filterColumns = computed(() => props.detail.data.columns ?? [])
function isNumericColumn(name: string) {
  const kind = String(filterColumns.value.find(c => c.name === name)?.kind ?? '')
  return kind === 'number' || kind === 'integer'
}
function addFilter() {
  if (filters.value.length < 10) filters.value.push({ column: filterColumns.value[0]?.name ?? '', min_value: null, max_value: null, text_contains: '' })
}
function toNum(v: unknown) { return v === null || v === undefined || v === '' ? null : Number(v) }
function cleanFilters() {
  return filters.value
    .filter(f => f.column)
    .map(f => isNumericColumn(f.column)
      ? { column: f.column, min_value: toNum(f.min_value), max_value: toNum(f.max_value), text_contains: null }
      : { column: f.column, min_value: null, max_value: null, text_contains: f.text_contains || null })
    .filter(f => f.min_value !== null || f.max_value !== null || f.text_contains)
}

async function loadFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  if (file.size > 180000) {
    emit('error', new Error(bi('坐标文件过大，请拆分后再上传。', 'Coordinate file too large; please split and retry.')))
    input.value = ''
    return
  }
  positions.value = await file.text()
}

async function run(next = 0, download = false) {
  if (loading.value) return
  loading.value = true
  try {
    if (download && active.value) await catalogsApi.exportPositions(active.value)
    else {
      const payload = next && active.value ? { ...active.value, offset: next } : {
        reference: reference.value, positions: positions.value, radius_arcsec: radius.value,
        mode: mode.value, keep_unmatched: keep.value, offset: next, column_filters: cleanFilters(),
      }
      result.value = await catalogsApi.positionMatch(payload)
      active.value = payload
      offset.value = next
    }
  } catch (failure) { emit('error', failure) } finally { loading.value = false }
}
</script>

<template>
  <div class="catalog-form">
    <form class="catalog-form" @submit.prevent="run()">
      <label>{{ bi('坐标列表（ICRS 十进制度）', 'Coordinates (ICRS decimal degrees)') }}
        <textarea v-model.trim="positions" maxlength="180000" rows="5" placeholder="ra,dec&#10;56.75,24.12" required />
      </label>
      <label>{{ bi('从文件读取', 'Load from file') }}<input type="file" accept=".csv,.tsv,.txt,text/plain,text/csv" @change="loadFile" /></label>
      <div class="catalog-input-row">
        <label>{{ bi('半径（角秒）', 'Radius (arcsec)') }}<input v-model.number="radius" type="number" min="0.05" max="300" step="any" required /></label>
        <label>{{ bi('匹配模式', 'Match Mode') }}<UiSelect v-model="mode" :options="options" :aria-label="bi('坐标匹配模式', 'Coordinate match mode')" /></label>
      </div>
      <!-- colfilter-v1 -->
      <fieldset style="border:1px solid #ccc;border-radius:6px;padding:8px;margin:4px 0">
        <legend style="font-size:12px">匹配结果的列筛选（只保留满足全部条件的候选体，最多 10 条）</legend>
        <div v-for="(f, i) in filters" :key="i" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:4px">
          <select v-model="f.column">
            <option v-for="c in filterColumns" :key="c.name" :value="c.name">{{ c.name }}{{ c.unit ? ' [' + c.unit + ']' : '' }}</option>
          </select>
          <template v-if="isNumericColumn(f.column)">
            <input v-model.number="f.min_value" type="number" step="any" placeholder="最小值（可空）" style="width:120px" />
            <span>≤ 值 ≤</span>
            <input v-model.number="f.max_value" type="number" step="any" placeholder="最大值（可空）" style="width:120px" />
          </template>
          <input v-else v-model.trim="f.text_contains" placeholder="包含文本" style="width:160px" />
          <button type="button" class="button-secondary" @click="filters.splice(i, 1)">删除</button>
        </div>
        <button type="button" class="button-secondary" :disabled="filters.length >= 10 || !filterColumns.length" @click="addFilter">+ 添加条件</button>
      </fieldset>
      <div class="catalog-actions">
        <label><input v-model="keep" type="checkbox" />{{ bi('保留未匹配坐标', 'Keep unmatched coordinates') }}</label>
        <button type="submit" class="button-primary" :disabled="loading">{{ bi('开始匹配', 'Run Match') }}</button>
      </div>
    </form>
    <template v-if="result">
      <CatalogPreview :columns="result.columns" :rows="result.rows" :label="bi('坐标匹配结果', 'Position Match Results')" />
      <div class="catalog-actions">
        <button type="button" :disabled="!offset || loading" @click="run(offset - 50)">{{ bi('上一页', 'Prev') }}</button>
        <button type="button" :disabled="!result.has_more || loading" @click="run(offset + 50)">{{ bi('下一页', 'Next') }}</button>
        <button v-if="detail.entry.policy.allow_download" type="button" :disabled="loading" @click="run(0, true)">{{ bi('导出匹配结果', 'Export Results') }}</button>
      </div>
    </template>
  </div>
</template>
