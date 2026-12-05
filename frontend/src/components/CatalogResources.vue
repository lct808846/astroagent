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

const visibleItems = computed(() => items.value.filter(item => !filter.value || item.category === filter.value))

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
  <div class="catalog-resources">
    <div class="resource-toolbar">
      <div>
        <h3>{{ bi('资源库', 'Resource Library') }}</h3>
        <p class="resource-muted">{{ bi('按分类查找数据产品、脚本和文档。', 'Find data products, scripts, and documents by category.') }}</p>
      </div>
      <div class="resource-toolbar-actions">
        <div class="resource-filter">
          <UiSelect v-model="filter" :options="filterOptions" :aria-label="bi('资源分类', 'Resource category')" />
        </div>
        <button v-if="canManage && !editing" type="button" class="button-secondary resource-publish" @click="editing = true">
          {{ bi('＋ 发布资源', '+ Publish Resource') }}
        </button>
      </div>
    </div>

    <form v-if="editing" class="resource-editor" @submit.prevent="publish">
      <div class="resource-editor-heading">
        <h3>{{ bi('发布新资源', 'Publish a Resource') }}</h3>
        <p class="resource-muted">{{ bi('填写基本信息并选择一个文件。', 'Add the resource details and select a file.') }}</p>
      </div>
      <label class="resource-field resource-wide">
        <span>{{ bi('资源名称', 'Title') }}</span>
        <input name="title" maxlength="160" required />
      </label>
      <label class="resource-field">
        <span>{{ bi('分类', 'Category') }}</span>
        <UiSelect v-model="category" :options="categories" :aria-label="bi('发布分类', 'Publish category')" />
      </label>
      <label class="resource-field">
        <span>{{ bi('版本（选填）', 'Version (optional)') }}</span>
        <input name="version" maxlength="40" placeholder="v1.0" />
      </label>
      <label class="resource-field resource-wide">
        <span>{{ bi('资源文件', 'Resource file') }}</span>
        <input class="resource-file" name="file" type="file" required />
      </label>
      <label class="resource-field resource-wide">
        <span>{{ bi('说明（选填）', 'Description (optional)') }}</span>
        <textarea name="description" rows="3" maxlength="2000" :placeholder="bi('简述资源内容或使用方法', 'Briefly describe the resource or how to use it')" />
      </label>
      <div class="resource-footer resource-wide">
        <button type="button" class="button-secondary" :disabled="loading" @click="editing = false">{{ bi('取消发布', 'Cancel') }}</button>
        <button type="submit" class="button-primary" :disabled="loading">{{ bi('发布文件', 'Publish File') }}</button>
      </div>
    </form>

    <ul v-if="visibleItems.length" class="catalog-members">
      <li v-for="item in visibleItems" :key="item.id">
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
    <div v-else-if="!editing" class="resource-empty" role="status">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7h7l2 2h9v10H3zM3 7V5h7l2 2h9v2" /></svg>
      <strong>{{ loading ? bi('正在加载…', 'Loading…') : bi('暂无此类资源', 'No resources in this category') }}</strong>
      <p v-if="!loading" class="resource-muted">{{ filter ? bi('试试切换资源分类。', 'Try another category.') : bi('发布的资源会显示在这里。', 'Published resources will appear here.') }}</p>
    </div>
  </div>
</template>

<style scoped>
.catalog-resources {
  display: grid;
  gap: 16px;
}

.resource-toolbar,
.resource-toolbar-actions,
.resource-footer {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
}

.resource-toolbar {
  justify-content: space-between;
  padding-block-end: 12px;
  border-block-end: 1px solid var(--line);
}

.resource-toolbar > :first-child {
  flex: 1 1 190px;
}

.resource-toolbar-actions {
  flex: 0 1 auto;
  flex-wrap: nowrap;
  justify-content: flex-end;
  gap: 8px;
  max-inline-size: 100%;
}

.resource-filter {
  flex: 0 1 154px;
  inline-size: 154px;
  min-inline-size: 0;
}

.resource-publish {
  flex: none;
  min-block-size: 36px;
  white-space: nowrap;
  color: var(--accent);
}

@media (max-width: 480px) {
  .resource-toolbar-actions {
    flex: 1 1 100%;
    justify-content: space-between;
  }

  .resource-filter {
    flex: 1 1 auto;
  }
}

.resource-toolbar h3,
.resource-editor h3,
.resource-muted {
  margin: 0;
}

.resource-toolbar h3,
.resource-editor h3 {
  font-size: 15px;
  color: var(--ink);
}

.resource-muted {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.55;
}

.resource-toolbar h3 + p,
.resource-editor h3 + p {
  margin-block-start: 4px;
}

.resource-editor {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  padding: clamp(12px, 2vw, 18px);
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface-subtle);
}

.resource-field {
  display: grid;
  gap: 5px;
  min-inline-size: 0;
  color: var(--ink);
  font-size: 13px;
}

.resource-field :is(input, textarea) {
  inline-size: 100%;
  min-inline-size: 0;
}

.resource-field textarea {
  min-block-size: 76px;
  resize: vertical;
}

.resource-editor-heading,
.resource-wide {
  grid-column: 1 / -1;
}

.resource-file {
  padding: 8px 10px;
  border: 1px dashed var(--line-strong);
  border-radius: var(--radius-card);
  background: var(--paper);
}

.resource-footer {
  justify-content: flex-end;
  padding-block-start: 10px;
  border-block-start: 1px solid var(--line);
}

.resource-empty {
  display: grid;
  justify-items: center;
  gap: 6px;
  padding: 26px 14px;
  border: 1px dashed var(--line);
  border-radius: var(--radius-card);
  background: var(--surface-subtle);
  text-align: center;
}

.resource-empty svg {
  inline-size: 23px;
  block-size: 23px;
  margin-block-end: 4px;
  fill: none;
  stroke: var(--accent);
  stroke-width: 1.5;
  stroke-linejoin: round;
}

@media (max-width: 480px) {
  .resource-editor {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
