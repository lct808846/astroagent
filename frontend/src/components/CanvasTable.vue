<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

export interface TableSample {
  sheets: { name: string; rows: string[][] }[]
  truncated: boolean
}

const props = defineProps<{ sample: TableSample }>()
const { bi } = useI18n()
const sheet = ref(0)
const filter = ref('')
const sort = ref<{ column: number; direction: number }>()
const options = computed(() => props.sample.sheets.map((s, value) => ({ value, label: s.name })))
const rows = computed(() => props.sample.sheets[sheet.value]?.rows || [])
const columns = computed(() => Math.max(0, ...rows.value.map(row => row.length)))
const collator = new Intl.Collator(undefined, { numeric: true })
const matches = computed(() => {
  const search = filter.value.trim().toLowerCase()
  const entries = rows.value.slice(1).filter(row => !search || row.some(v => v.toLowerCase().includes(search)))
  const order = sort.value
  if (!order) return entries
  return entries.sort((a, b) => {
    const x = a[order.column] || ''
    const y = b[order.column] || ''
    const numeric = x.trim() && y.trim() && Number.isFinite(Number(x)) && Number.isFinite(Number(y))
    const delta = numeric ? Number(x) - Number(y) : 0
    return order.direction * (delta || collator.compare(x, y))
  })
})
function sortColumn(column: number) {
  const current = sort.value
  if (current?.column !== column) sort.value = { column, direction: 1 }
  else if (current.direction > 0) sort.value = { column, direction: -1 }
  else sort.value = undefined
}
watch(sheet, () => {
  sort.value = undefined
  filter.value = ''
})
</script>

<template>
  <div class="sample-table">
    <div class="sample-controls">
      <UiSelect v-if="options.length > 1" v-model="sheet" :options="options" :aria-label="bi('工作表', 'Sheet')" variant="compact" />
      <input v-model="filter" type="search" :aria-label="bi('筛选预览行', 'Filter preview rows')" :placeholder="bi('筛选预览行', 'Filter preview rows')">
      <small>{{ matches.length }} {{ bi('行', 'rows') }}{{ sample.truncated ? bi(' · 部分预览', ' · Partial preview') : '' }}</small>
    </div>
    <div class="sample-scroll">
      <table>
        <thead>
          <tr>
            <th v-for="n in columns" :key="n" scope="col">
              <button type="button" @click="sortColumn(n - 1)">
                {{ rows[0]?.[n - 1] || '#' + n }}
                {{ sort?.column === n - 1 ? (sort.direction === 1 ? '↑' : '↓') : '↕' }}
              </button>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, index) in matches" :key="index">
            <td v-for="n in columns" :key="n">{{ row[n - 1] }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.sample-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 10px; }
.sample-controls input { min-width: 100px; flex: 1; }
.sample-scroll { overflow: auto; max-height: 54vh; }
table { width: 100%; font-variant-numeric: tabular-nums; }
th { position: sticky; top: 0; background: var(--surface-card); }
td { white-space: pre; padding: 6px 10px; font-size: 13px; border-bottom: 1px solid var(--line); }
</style>
