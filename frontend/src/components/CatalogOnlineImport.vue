<script setup lang="ts">
import { isDefaultCollection } from '../domains'
import { computed, reactive, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogGroup, CatalogRemoteImport, CatalogTask } from '../api/catalogs'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

const { bi } = useI18n()

const props = defineProps<{
  groups: CatalogGroup[]
  prepared?: CatalogRemoteImport[]
  initialCategory?: string
  status?: 'idle' | 'active' | 'failed' | 'imported'
}>()
const emit = defineEmits<{ submitted: [CatalogTask]; error: [unknown] }>()
const sources = computed(() => [
  { value: 'gaia', label: 'Gaia Archive' },
  { value: 'vizier', label: 'CDS VizieR' },
  { value: 'sdss', label: 'SDSS DR17' },
  { value: 'tap', label: bi('TAP 数据源', 'TAP Endpoint') },
] as const)
const categories = computed(() => [
  { value: '', label: bi('未分类', 'Uncategorized') },
  ...props.groups.filter(item => !isDefaultCollection(item.name)).map(item => ({ value: item.name, label: item.name })),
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
  if (busy.value) return bi('正在提交…', 'Submitting…')
  if (!props.prepared) return bi('确认导入', 'Confirm Import')
  if (props.status === 'active') return bi('导入进行中…', 'Importing…')
  if (props.status === 'failed') return bi('重新提交导入', 'Retry Import')
  return bi('确认导入', 'Confirm Import')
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
        <label>{{ bi('数据源', 'Source') }}<UiSelect v-model="form.source" :options="sources" :aria-label="bi('数据源', 'Source')" /></label>
        <label>{{ bi('导入分类', 'Category') }}<UiSelect v-model="form.category" :options="categories" :aria-label="bi('导入分类', 'Category')" /></label>
      </div>
      <label v-if="form.source === 'tap'">{{ bi('已获准的 TAP 查询地址', 'Approved TAP URL') }}<input v-model.trim="form.endpoint" type="url" required /></label>
      <div class="catalog-input-row">
        <label>{{ bi('来源表名', 'Source Table') }}<input v-model.trim="form.source_table" maxlength="128" required /></label>
        <label>{{ bi('星表名称', 'Catalog Name') }}<input v-model.trim="form.name" maxlength="128" required /></label>
        <label>{{ bi('查询名称', 'Query Key') }}<input v-model.trim="form.key" pattern="[a-z][a-z0-9_]{0,47}" maxlength="48" required /></label>
      </div>
      <label>{{ form.source === 'sdss' ? bi('SQL 语句', 'SQL Statement') : bi('ADQL 语句', 'ADQL Statement') }}
        <textarea v-model.trim="form.query" rows="4" maxlength="12000" required />
      </label>
      <div class="catalog-actions">
        <label>{{ bi('最多行数', 'Max Rows') }}<input v-model.number="form.max_rows" type="number" min="1" max="250000" required /></label>
        <button type="submit" class="button-secondary" :disabled="pending.length >= 12">{{ bi('加入导入列表', 'Add to Queue') }}</button>
      </div>
    </form>
    <template v-if="queue.length">
      <ul class="catalog-members">
        <li v-for="(item, index) in queue" :key="index">
          <details>
            <summary>{{ item.name }} · {{ item.source }} · {{ item.category || bi('未分类', 'Uncategorized') }}</summary>
            <p><code>{{ item.query }}</code></p>
          </details>
          <button v-if="!prepared" type="button" class="button-secondary" @click="pending.splice(index, 1)">{{ bi('移除', 'Remove') }}</button>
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
