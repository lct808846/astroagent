<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import StatusNotice from './StatusNotice.vue'
import { knowledgeApi } from '../api/knowledge'
import { tablesApi } from '../api/tables'
import { useI18n } from '../stores/locale'
import type { AnalysisDataset, KnowledgeDocument, ResourceRef } from '../types'

export interface TableSyncItem {
  sha256: string
  filename: string
  status: 'uploading' | 'converted' | 'saved' | 'failed'
  datasetId?: string
  error?: string
}

const props = defineProps<{
  projectId: string
  disabled?: boolean
  selectedDocIds: string[]
  selectedVersionIds: string[]
  resourceRefs: ResourceRef[]
  tableSyncItems: TableSyncItem[]
}>()

const emit = defineEmits<{
  'update:selectedDocIds': [ids: string[]]
  'update:selectedVersionIds': [ids: string[]]
  'update:resourceRefs': [refs: ResourceRef[]]
  'retry-table-sync': [sha256: string]
  'inspect-table': [datasetId: string]
  'save-table-to-project': [item: TableSyncItem]
}>()

const { bi } = useI18n()

const docs = ref<KnowledgeDocument[]>([])
const datasets = ref<AnalysisDataset[]>([])
const dialog = ref<HTMLDialogElement | null>(null)
const loading = ref(false)
const error = ref('')
let loadSeq = 0

const readyDocs = computed(() =>
  docs.value.filter(doc => doc.state === 'ready' || doc.state === 'partial'),
)

async function refreshContextOptions(pid: string) {
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  const [docList, tablePage] = await Promise.allSettled([
    knowledgeApi.list(pid),
    tablesApi.list(pid, { savedOnly: true, limit: 30 }),
  ])
  if (seq !== loadSeq) return
  loading.value = false
  docs.value = docList.status === 'fulfilled' ? docList.value : []
  datasets.value = tablePage.status === 'fulfilled' ? (tablePage.value.datasets ?? []) : []
  if ([docList, tablePage].some(item => item.status === 'rejected')) {
    error.value = bi('部分项目资料读取失败，请重新打开资料面板。', 'Some project sources failed to load. Reopen this panel to retry.')
  }
}

function openSources() {
  if (!props.projectId || props.disabled || !dialog.value) return
  dialog.value.showModal()
  void refreshContextOptions(props.projectId)
}

defineExpose({ openSources })

watch(() => props.projectId, () => {
  loadSeq++
  dialog.value?.close()
  docs.value = []
  datasets.value = []
  error.value = ''
}, { immediate: true })

watch([() => props.projectId, () => props.selectedDocIds], ([pid, ids]) => {
  if (pid && ids.length && !dialog.value?.open && !docs.value.length) void refreshContextOptions(pid)
}, { immediate: true })

function toggleDoc(docId: string) {
  const index = props.selectedDocIds.indexOf(docId)
  const has = index >= 0
  const nextDocs = has
    ? props.selectedDocIds.filter(id => id !== docId)
    : [...props.selectedDocIds, docId]
  const verId = has && props.selectedVersionIds.length === props.selectedDocIds.length
    ? props.selectedVersionIds[index]
    : docs.value.find(doc => doc.id === docId)?.current_version_id
  const nextVers = has
    ? props.selectedVersionIds.filter(id => id !== verId)
    : verId && !props.selectedVersionIds.includes(verId)
      ? [...props.selectedVersionIds, verId]
      : [...props.selectedVersionIds]
  emit('update:selectedDocIds', nextDocs)
  emit('update:selectedVersionIds', nextDocs.length ? nextVers : [])
}

function toggleResource(item: ResourceRef) {
  const index = props.resourceRefs.findIndex(ref => ref.kind === item.kind && ref.id === item.id)
  if (index >= 0) removeResourceRef(index)
  else emit('update:resourceRefs', [...props.resourceRefs, item])
}

function removeResourceRef(idx: number) {
  emit('update:resourceRefs', props.resourceRefs.filter((_, i) => i !== idx))
}

function docName(id: string): string {
  return docs.value.find(doc => doc.id === id)?.filename || id.slice(0, 8)
}
</script>

<template>
  <div v-if="selectedDocIds.length || resourceRefs.length || tableSyncItems.length" class="composer-ctx-wrap">
    <!-- P12: Staged attachment table conversion status -->
    <div v-if="tableSyncItems.length" class="composer-table-sync-strip">
      <div v-for="item in tableSyncItems" :key="item.sha256" class="composer-sync-chip" :class="`is-${item.status}`">
        <span class="composer-sync-name">{{ item.filename }}</span>
        <span class="composer-sync-state">
          {{
            item.status === 'uploading'
              ? bi('上传成功 · 转表中…', 'Uploaded · Converting…')
              : item.status === 'saved'
                ? bi('已保存为项目表', 'Saved to Project')
                : item.status === 'converted'
                  ? bi('已转分析表', 'Table Ready')
                  : item.error || bi('转表失败', 'Table conversion failed')
          }}
        </span>
        <button
          v-if="item.status === 'failed'"
          type="button"
          class="composer-sync-action"
          :disabled="disabled"
          @click="emit('retry-table-sync', item.sha256)"
        >
          {{ bi('仅重试转表', 'Retry Table') }}
        </button>
        <button
          v-if="(item.status === 'converted' || item.status === 'saved') && item.datasetId"
          type="button"
          class="composer-sync-action"
          @click="emit('inspect-table', item.datasetId)"
        >
          {{ bi('查看表', 'View Table') }}
        </button>
        <button
          v-if="item.status === 'converted' && item.datasetId"
          type="button"
          class="composer-sync-action"
          @click="emit('save-table-to-project', item)"
        >
          {{ bi('保存到项目', 'Save to Project') }}
        </button>
      </div>
    </div>

    <div v-if="selectedDocIds.length || resourceRefs.length" class="composer-ctx-row">
      <span
        v-for="docId in selectedDocIds"
        :key="`doc:${docId}`"
        class="composer-ref-tag"
      >
        {{ docName(docId) }}
        <button type="button" :aria-label="bi('移除资料', 'Remove source')" :disabled="disabled" @click="toggleDoc(docId)">×</button>
      </span>

      <span
        v-for="(refItem, idx) in resourceRefs"
        :key="`${refItem.kind}:${refItem.id}:${refItem.version_label || ''}`"
        class="composer-ref-tag is-resource"
      >
        @{{ refItem.name || refItem.id.slice(0, 8) }}<template v-if="refItem.version_label"> ({{ refItem.version_label }})</template>
        <button type="button" :aria-label="bi('移除引用', 'Remove ref')" :disabled="disabled" @click="removeResourceRef(idx)">×</button>
      </span>
    </div>
  </div>
  <Teleport to="body">
    <dialog ref="dialog" class="project-dialog composer-sources" :aria-label="bi('项目资料', 'Project sources')"
      @cancel.prevent="closeDialogWithMotion(dialog)">
      <div class="dialog-header">
        <h2>{{ bi('项目资料', 'Project sources') }}</h2>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" @click="closeDialogWithMotion(dialog)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>
      <StatusNotice v-model:message="error" />
      <div class="source-list" :aria-busy="loading">
        <p v-if="loading" class="ui-empty-inline" role="status">{{ bi('正在读取资料…', 'Loading sources…') }}</p>
        <template v-else>
          <label v-for="doc in readyDocs" :key="doc.id" class="source-choice">
            <input type="checkbox" :checked="selectedDocIds.includes(doc.id)" :disabled="disabled" @change="toggleDoc(doc.id)">
            <span>{{ doc.filename }}</span>
          </label>
          <p v-if="!readyDocs.length && !error" class="ui-empty-inline">{{ bi('暂无可用文档', 'No available documents') }}</p>
          <h3 v-if="datasets.length">{{ bi('引用项目数据表', 'Cite project tables') }}</h3>
          <label v-for="ds in datasets" :key="'table:' + ds.id" class="source-choice">
            <input type="checkbox" :disabled="disabled" :checked="resourceRefs.some(item => item.kind === 'table' && item.id === ds.id)"
              @change="toggleResource({ kind: 'table', id: ds.id, version_label: ds.version_label || undefined, name: ds.name, sha256: ds.data_sha256 })">
            <span>{{ bi('数据表', 'Table') }} · {{ ds.name }}</span>
            <small>{{ ds.version_label || `${ds.row_count}×${ds.column_count}` }}</small>
          </label>
        </template>
      </div>
      <div class="dialog-actions">
        <button type="button" class="button-primary" @click="closeDialogWithMotion(dialog)">{{ bi('完成', 'Done') }}</button>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.composer-ctx-wrap {
  display: grid;
  gap: 6px;
  padding: 12px 14px 0;
  max-height: 24dvh;
  overflow-y: auto;
}

.composer-ctx-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.composer-ref-tag {
  max-width: 100%;
  overflow-wrap: anywhere;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--accent) 11%, var(--surface-subtle));
  border: 1px solid color-mix(in srgb, var(--accent) 28%, var(--line));
  font-size: 11.5px;
  color: var(--ink);
}

.composer-ref-tag button {
  border: 0;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  padding: 0 2px;
  font-size: 13px;
  line-height: 1;
}

.composer-sources { max-height: calc(100dvh - 32px); overflow-y: auto; }
.composer-sources h3 { font-size: 14px; margin: var(--space-3) 0; }
.source-choice { display: flex; align-items: center; gap: var(--space-2); }
.source-list { max-height: 46dvh; overflow-y: auto; overscroll-behavior: contain; }
.source-choice { padding: 10px; border-radius: var(--radius-control); cursor: pointer; }
.source-choice:hover, .source-choice:has(:checked) { background: var(--accent-soft); }
.source-choice span { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.source-choice small { color: var(--muted); overflow-wrap: anywhere; max-width: 35%; }
.source-choice input { accent-color: var(--accent); }

.composer-table-sync-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.composer-sync-chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 4px 10px;
  border-radius: 9px;
  font-size: 12px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
}

.composer-sync-chip.is-failed {
  border-color: color-mix(in srgb, var(--danger) 42%, var(--line));
  color: var(--danger);
}

.composer-sync-chip.is-saved,
.composer-sync-chip.is-converted {
  border-color: color-mix(in srgb, var(--accent) 34%, var(--line));
}

.composer-sync-name {
  font-weight: 600;
}

.composer-sync-state {
  color: var(--muted);
}

.composer-sync-chip.is-failed .composer-sync-state {
  color: inherit;
}

.composer-sync-action {
  border: 0;
  background: transparent;
  color: var(--accent);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  padding: 0 2px;
}
</style>
