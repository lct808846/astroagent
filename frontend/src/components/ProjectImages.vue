<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { request } from '../api'
import { thumbUrl, downloadImage, type ImageItem } from '../api/images'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'

type SavedImage = ImageItem & { note: string; changed: boolean }
const props = defineProps<{ projectId: string }>()
const emit = defineEmits<{ changed: [] }>()
const { bi } = useI18n()
const projects = useProjects()
const items = ref<SavedImage[]>([])
const unavailable = ref<string[]>([])
const query = ref('')
const error = ref('')
const notice = ref('')
const busy = ref(false)
const compact = ref(false)
let generation = 0
onBeforeUnmount(() => { generation++ })
const path = computed(() => '/api/v1/projects/' + props.projectId + '/images')
const filtered = computed(() => items.value.filter(item => [
  item.filename, item.target_name, item.obs_collection, item.obs_date, item.em_band,
  item.em_filter, item.s_ra, item.s_dec, item.note,
].join(' ').toLowerCase().includes(query.value.trim().toLowerCase())))
function report(e: unknown) { error.value = (e as Error).message }
watch(path, async url => {
  const token = ++generation
  error.value = ''
  items.value = []
  unavailable.value = []
  busy.value = true
  try {
    const res = await request<{ items: SavedImage[]; unavailable: string[] }>(url)
    if (token !== generation) return
    items.value = res.items
    unavailable.value = res.unavailable
  } catch (e) { if (token === generation) report(e) }
  finally { if (token === generation) busy.value = false }
}, { immediate: true })
async function change(id: string, note?: string) {
  if (busy.value) return
  const token = generation
  const idOfProject = props.projectId
  const url = path.value
  busy.value = true
  try {
    await request(url, 'POST', { ids: [id], remove: note === undefined, note })
    projects.invalidateProject(idOfProject)
    if (token !== generation) return
    if (note === undefined) {
      items.value = items.value.filter(row => row.id !== id)
      unavailable.value = unavailable.value.filter(key => key !== id)
    }
    emit('changed')
    notice.value = bi('项目图像已更新', 'Project images updated')
  } catch (e) { if (token === generation) report(e) }
  finally { if (token === generation) busy.value = false }
}
</script>

<template>
  <section class="project-images">
    <StatusNotice v-model:message="error" />
    <SuccessToast v-model:message="notice" />
    <div class="ui-pill-list">
      <input v-model="query" type="search" :placeholder="bi('目标、波段、日期、坐标或备注', 'Target, band, date, coordinates or note')" />
      <button :aria-pressed="compact" @click="compact = !compact">{{ compact ? bi('缩略图', 'Grid') : bi('列表', 'List') }}</button>
      <RouterLink to="/images">{{ bi('浏览图像库', 'Browse images') }} ↗</RouterLink>
    </div>
    <p v-if="busy && !items.length" role="status" class="ui-empty-inline">{{ bi('正在读取图像…', 'Loading images…') }}</p>
    <p v-else-if="!filtered.length && !unavailable.length && !error" class="ui-empty-inline">{{ bi('没有匹配的项目图像', 'No matching images') }}</p>
    <div class="collection" :class="{ compact }">
      <article v-for="row in filtered" :key="row.id" class="ui-card">
        <RouterLink :to="'/images/' + row.id">
          <img v-if="!compact && row.has_thumb" loading="lazy" :src="thumbUrl(row.id)" :alt="row.filename" />
          {{ row.target_name || row.filename }}
        </RouterLink>
        <small>{{ [row.obs_collection, row.em_band, row.em_filter, row.obs_date].filter(Boolean).join(' · ') }}</small>
        <strong v-if="row.changed">{{ bi('原图已更新', 'Source has changed') }}</strong>
        <input v-model="row.note" maxlength="500" :placeholder="bi('备注或标签', 'Note or tags')" />
        <div class="ui-pill-list">
          <button :disabled="busy" @click="change(row.id, row.note)">{{ bi('保存备注', 'Save note') }}</button>
          <button v-if="row.can_download" @click="downloadImage(row.id, row.filename).catch(report)">{{ bi('下载', 'Download') }}</button>
          <button :disabled="busy" @click="change(row.id)">{{ bi('移出项目', 'Remove') }}</button>
        </div>
      </article>
      <button v-for="id in unavailable" :key="id" :disabled="busy" @click="change(id)">{{ bi('移除不可用引用', 'Remove unavailable reference') }} · {{ id.slice(0, 8) }}</button>
    </div>
  </section>
</template>

<style scoped>
.project-images { width: 100%; overflow: auto; padding: var(--space-3); }
.collection, article { display: grid; gap: var(--space-3); margin-top: var(--space-3); }
.collection { grid-template-columns: repeat(auto-fill, minmax(min(100%, 280px), 1fr)); }
.compact { grid-template-columns: 1fr; }
article { padding: var(--space-3); min-width: 0; align-content: start; overflow-wrap: anywhere; }
input { min-width: 0; flex: 1; }
img { width: 100%; height: 180px; object-fit: contain; display: block; }
small { color: var(--muted); }
</style>
