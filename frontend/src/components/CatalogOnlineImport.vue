<script setup lang="ts">
import { DEFAULT_COLLECTION_NAME } from '../domains'
import { computed, reactive, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogGroup, CatalogRemoteImport, CatalogTask } from '../api/catalogs'
import UiSelect from './UiSelect.vue'

const props = defineProps<{
  groups: CatalogGroup[]
  prepared?: CatalogRemoteImport[]
  initialCategory?: string
  status?: 'idle' | 'active' | 'failed' | 'imported'
}>()
const emit = defineEmits<{ submitted: [CatalogTask]; error: [unknown] }>()
const sources = [
  { value: 'gaia', label: 'Gaia Archive' },
  { value: 'vizier', label: 'CDS VizieR' },
  { value: 'sdss', label: 'SDSS DR17' },
  { value: 'tap', label: 'TAP 数据源' },
] as const
const categories = computed(() => [
  { value: '', label: '未分类' },
  ...props.groups.filter(item => item.name !== DEFAULT_COLLECTION_NAME).map(item => ({ value: item.name, label: item.name })),
])
const form = reactive<CatalogRemoteImport>({
  source: 'gaia', query: '', source_table: '', key: '', name: '',
  category: props.initialCategory || '', endpoint: '', max_rows: 10000,
})
const pending = ref<CatalogRemoteImport[]>([])
const busy = ref(false)
const queue = computed(() => props.prepared || pending.value)
const submitDisabled = computed(
  () => busy.value || (Boolean(props.prepared) && (props.status === 'active' || props.status === 'imported')),
)
const submitLabel = computed(() => {
  if (busy.value) return '正在提交…'
  if (!props.prepared) return '确认导入'
  if (props.status === 'active') return '导入进行中…'
  if (props.status === 'failed') return '重新提交导入'
  return '确认导入'
})

function add() {
  const { source, endpoint, category, name, key, query, source_table, max_rows } = form
  pending.value.push({
    source, endpoint: source === 'tap' ? endpoint : null, category: category || null,
    name, key, query, source_table, max_rows,
  })
  Object.assign(form, { name: '', key: '', query: '', source_table: '' })
}

async function submit() {
  if (!queue.value.length || submitDisabled.value) return
  busy.value = true
  try {
    const task = await catalogsApi.submitTask({ kind: 'import', imports: queue.value, format: 'ecsv' })
    if (!props.prepared) pending.value = []
    emit('submitted', task)
  } catch (failure) { emit('error', failure) } finally { busy.value = false }
}
</script>

<template>
  <div class="catalog-form">
    <form v-if="!prepared" class="catalog-form" @submit.prevent="add">
      <div class="catalog-input-row">
        <label>数据源<UiSelect v-model="form.source" :options="sources" aria-label="数据源" /></label>
        <label>导入分类<UiSelect v-model="form.category" :options="categories" aria-label="导入分类" /></label>
      </div>
      <label v-if="form.source === 'tap'">已获准的 TAP 查询地址<input v-model.trim="form.endpoint" type="url" required /></label>
      <div class="catalog-input-row">
        <label>来源表名<input v-model.trim="form.source_table" maxlength="128" required /></label>
        <label>星表名称<input v-model.trim="form.name" maxlength="128" required /></label>
        <label>查询名称<input v-model.trim="form.key" pattern="[a-z][a-z0-9_]{0,47}" maxlength="48" required /></label>
      </div>
      <label>{{ form.source === 'sdss' ? 'SQL 语句' : 'ADQL 语句' }}
        <textarea v-model.trim="form.query" rows="4" maxlength="12000" required />
      </label>
      <div class="catalog-actions">
        <label>最多行数<input v-model.number="form.max_rows" type="number" min="1" max="250000" required /></label>
        <button type="submit" class="button-secondary" :disabled="pending.length >= 12">加入导入列表</button>
      </div>
    </form>
    <template v-if="queue.length">
      <ul class="catalog-members">
        <li v-for="(item, index) in queue" :key="index">
          <details>
            <summary>{{ item.name }} · {{ item.source }} · {{ item.category || '未分类' }}</summary>
            <p><code>{{ item.query }}</code></p>
          </details>
          <button v-if="!prepared" type="button" class="button-secondary" @click="pending.splice(index, 1)">移除</button>
        </li>
      </ul>
      <div v-if="!prepared || status !== 'imported'" class="catalog-actions">
        <button
          type="button"
          class="button-primary"
          :disabled="submitDisabled"
          @click="submit"
        >
          {{ submitLabel }}
        </button>
      </div>
    </template>
  </div>
</template>
