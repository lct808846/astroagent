<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogResource } from '../api/catalogs'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

const { bi } = useI18n()

defineProps<{ canManage: boolean }>()
const emit = defineEmits<{ error: [unknown] }>()
const items = ref<CatalogResource[]>([])
const category = ref<CatalogResource['category']>('data')
const filter = ref('')
const loading = ref(false)
const editing = ref(false)
const deleteId = ref('')
const categories = computed(() => [
  { value: 'data', label: bi('数据产品', 'Data Products') }, { value: 'code', label: bi('代码与脚本', 'Code & Scripts') },
  { value: 'document', label: bi('文档与教程', 'Docs & Guides') }, { value: 'other', label: bi('其他', 'Other') },
] as const)
const filterOptions = computed(() => [{ value: '', label: bi('全部资源', 'All Resources') }, ...categories.value])

async function run(work: () => Promise<void>) {
  if (loading.value) return
  loading.value = true
  try {
    await work()
    items.value = await catalogsApi.resources()
  } catch (failure) { emit('error', failure) } finally { loading.value = false }
}

function publish(event: SubmitEvent) {
  const form = event.currentTarget as HTMLFormElement
  const payload = new FormData(form)
  payload.set('category', category.value)
  return run(async () => {
    await catalogsApi.uploadResource(payload)
    form.reset()
    editing.value = false
  })
}

function remove() {
  return run(async () => {
    await catalogsApi.removeResource(deleteId.value)
    deleteId.value = ''
  })
}

function download(id: string) {
  return run(() => catalogsApi.downloadResource(id))
}

onMounted(() => run(async () => {}))
</script>

<template>
  <div class="catalog-form">
    <div class="catalog-actions">
      <UiSelect v-model="filter" :options="filterOptions" :aria-label="bi('资源分类', 'Resource category')" />
      <button v-if="canManage" type="button" class="button-secondary" @click="editing = !editing">
        {{ editing ? bi('取消发布', 'Cancel') : bi('发布资源', 'Publish Resource') }}
      </button>
    </div>
    <form v-if="editing" class="catalog-form" @submit.prevent="publish">
      <div class="catalog-input-row">
        <label>{{ bi('资源名称', 'Title') }}<input name="title" maxlength="160" required /></label>
        <label>{{ bi('分类', 'Category') }}<UiSelect v-model="category" :options="categories" :aria-label="bi('发布分类', 'Category')" /></label>
        <label>{{ bi('版本', 'Version') }}<input name="version" maxlength="40" /></label>
      </div>
      <label>{{ bi('文件', 'File') }}<input name="file" type="file" required /></label>
      <label>{{ bi('说明', 'Description') }}<textarea name="description" rows="2" maxlength="2000" /></label>
      <button type="submit" class="button-primary" :disabled="loading">{{ bi('发布文件', 'Publish File') }}</button>
    </form>
    <ul v-if="items.some(item => !filter || item.category === filter)" class="catalog-members">
      <li v-for="item in items.filter(row => !filter || row.category === filter)" :key="item.id">
        <div>
          <strong>{{ item.title }} <small v-if="item.version">{{ item.version }}</small></strong>
          <p>{{ item.filename }} · {{ Math.ceil(item.size / 1024).toLocaleString() }} KiB · {{ bi(`${item.downloads} 次下载`, `${item.downloads} downloads`) }}</p>
          <p v-if="item.description">{{ item.description }}</p>
          <details><summary>SHA-256</summary><code class="catalog-break-code">{{ item.sha256 }}</code></details>
        </div>
        <div class="catalog-actions">
          <button type="button" :disabled="loading" @click="download(item.id)">{{ bi('下载', 'Download') }}</button>
          <button v-if="canManage && deleteId !== item.id" type="button" @click="deleteId = item.id">{{ bi('移除', 'Remove') }}</button>
          <template v-if="canManage && deleteId === item.id">
            <button type="button" @click="deleteId = ''">{{ bi('取消', 'Cancel') }}</button>
            <button type="button" class="button-danger" :disabled="loading" @click="remove">{{ bi('确认移除', 'Confirm Remove') }}</button>
          </template>
        </div>
      </li>
    </ul>
    <p v-else class="ui-empty-inline">{{ loading ? bi('正在加载…', 'Loading…') : bi('暂无此类资源。', 'No resources in this category.') }}</p>
  </div>
</template>
