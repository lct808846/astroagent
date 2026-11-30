<script setup lang="ts">
import { computed, ref } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogDetail, CatalogPositionRequest, CatalogRows } from '../api/catalogs'
import CatalogPreview from './CatalogPreview.vue'
import UiSelect from './UiSelect.vue'

const props = defineProps<{ detail: CatalogDetail }>()
const emit = defineEmits<{ error: [unknown] }>()
const positions = ref(''), radius = ref(2)
const mode = ref<CatalogPositionRequest['mode']>('nearest')
const keep = ref(true), loading = ref(false)
const result = ref<CatalogRows | null>(null)
const offset = ref(0)
const active = ref<CatalogPositionRequest | null>(null)
const options = [{ value: 'nearest', label: '最近邻' }, { value: 'all', label: '半径内全部' }] as const
const reference = computed(() => ({ catalog_id: props.detail.entry.id, version: props.detail.data.version }))

async function loadFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  if (file.size > 180000) {
    emit('error', new Error('坐标文件过大，请拆分后再上传。'))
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
        mode: mode.value, keep_unmatched: keep.value, offset: next,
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
      <label>坐标列表（ICRS 十进制度）
        <textarea v-model.trim="positions" maxlength="180000" rows="5" placeholder="ra,dec&#10;56.75,24.12" required />
      </label>
      <label>从文件读取<input type="file" accept=".csv,.tsv,.txt,text/plain,text/csv" @change="loadFile" /></label>
      <div class="catalog-input-row">
        <label>半径（角秒）<input v-model.number="radius" type="number" min="0.05" max="300" step="any" required /></label>
        <label>匹配模式<UiSelect v-model="mode" :options="options" aria-label="坐标匹配模式" /></label>
      </div>
      <div class="catalog-actions">
        <label><input v-model="keep" type="checkbox" />保留未匹配坐标</label>
        <button type="submit" class="button-primary" :disabled="loading">开始匹配</button>
      </div>
    </form>
    <template v-if="result">
      <CatalogPreview :columns="result.columns" :rows="result.rows" label="坐标匹配结果" />
      <div class="catalog-actions">
        <button type="button" :disabled="!offset || loading" @click="run(offset - 50)">上一页</button>
        <button type="button" :disabled="!result.has_more || loading" @click="run(offset + 50)">下一页</button>
        <button v-if="detail.entry.policy.allow_download" type="button" :disabled="loading" @click="run(0, true)">导出匹配结果</button>
      </div>
    </template>
  </div>
</template>
