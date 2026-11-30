<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogResource } from '../api/catalogs'
import UiSelect from './UiSelect.vue'

defineProps<{ canManage: boolean }>()
const emit = defineEmits<{ error: [unknown] }>()
const items = ref<CatalogResource[]>([])
const category = ref<CatalogResource['category']>('data')
const filter = ref('')
const loading = ref(false)
const editing = ref(false)
const deleteId = ref('')
const categories = [
  { value: 'data', label: '数据产品' }, { value: 'code', label: '代码与脚本' },
  { value: 'document', label: '文档与教程' }, { value: 'other', label: '其他' },
] as const
const filterOptions = [{ value: '', label: '全部资源' }, ...categories]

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
      <UiSelect v-model="filter" :options="filterOptions" aria-label="资源分类" />
      <button v-if="canManage" type="button" class="button-secondary" @click="editing = !editing">
        {{ editing ? '取消发布' : '发布资源' }}
      </button>
    </div>
    <form v-if="editing" class="catalog-form" @submit.prevent="publish">
      <div class="catalog-input-row">
        <label>资源名称<input name="title" maxlength="160" required /></label>
        <label>分类<UiSelect v-model="category" :options="categories" aria-label="发布分类" /></label>
        <label>版本<input name="version" maxlength="40" /></label>
      </div>
      <label>文件<input name="file" type="file" required /></label>
      <label>说明<textarea name="description" rows="2" maxlength="2000" /></label>
      <button type="submit" class="button-primary" :disabled="loading">发布文件</button>
    </form>
    <ul v-if="items.some(item => !filter || item.category === filter)" class="catalog-members">
      <li v-for="item in items.filter(row => !filter || row.category === filter)" :key="item.id">
        <div>
          <strong>{{ item.title }} <small v-if="item.version">{{ item.version }}</small></strong>
          <p>{{ item.filename }} · {{ Math.ceil(item.size / 1024).toLocaleString() }} KiB · {{ item.downloads }} 次下载</p>
          <p v-if="item.description">{{ item.description }}</p>
          <details><summary>SHA-256</summary><code class="catalog-break-code">{{ item.sha256 }}</code></details>
        </div>
        <div class="catalog-actions">
          <button type="button" :disabled="loading" @click="download(item.id)">下载</button>
          <button v-if="canManage && deleteId !== item.id" type="button" @click="deleteId = item.id">移除</button>
          <template v-if="canManage && deleteId === item.id">
            <button type="button" @click="deleteId = ''">取消</button>
            <button type="button" class="button-danger" :disabled="loading" @click="remove">确认移除</button>
          </template>
        </div>
      </li>
    </ul>
    <p v-else class="ui-empty-inline">{{ loading ? '正在加载…' : '暂无此类资源。' }}</p>
  </div>
</template>
