<script setup lang="ts">
import { computed, ref } from 'vue'
import { ApiError } from '../api'
import { projectsApi } from '../api/projects'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import type { Project, ProjectDeletePreview } from '../types'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import StatusNotice from './StatusNotice.vue'

const emit = defineEmits<{ deleted: [projectId: string]; busy: [value: boolean] }>()
const { bi } = useI18n()
const projects = useProjects()
const dialog = ref<HTMLDialogElement | null>(null)
const target = ref<Project | null>(null)
const deletePreview = ref<ProjectDeletePreview | null>(null)
const loadingDeletePreview = ref(false)
const busy = ref(false)
const error = ref('')
let requestId = 0
const keptChatCount = computed(() => deletePreview.value?.preserved?.conversations_detached ?? 0)
const projectDeleteItems = computed(() => {
  const counts = deletePreview.value?.deleted
  if (!counts) return []
  return [
    { key: 'tables', label: bi('数据表', 'Data tables'), count: counts.analysis_datasets },
    { key: 'documents', label: bi('项目文档', 'Project documents'), count: counts.documents },
    { key: 'versions', label: bi('文档版本', 'Document versions'), count: counts.document_versions },
    { key: 'plots', label: bi('绘图记录', 'Plot records'), count: counts.plot_operations },
    { key: 'plot-input', label: bi('绘图数据', 'Plot datasets'), count: counts.plot_datasets },
    { key: 'simulations', label: bi('模拟任务', 'Simulation tasks'), count: counts.compute_tasks },
    { key: 'analyses', label: bi('数据分析记录', 'Data analysis runs'), count: counts.analysis_runs },
    { key: 'snapshots', label: bi('项目快照', 'Project snapshots'), count: counts.snapshots },
    { key: 'replays', label: bi('查询重跑记录', 'Query reruns'), count: counts.reruns },
    { key: 'memories', label: bi('项目记忆', 'Project memories'), count: counts.memories },
    { key: 'suggestions', label: bi('待确认的记忆', 'Pending memories'), count: counts.memory_candidates },
    { key: 'past', label: bi('旧版项目记录', 'Legacy project records'), count: (counts.workflows || 0) + (counts.links || 0) + (counts.rag_answers || 0) },
  ].filter(item => item.count && item.count > 0)
})
const hasProjectDataToExport = computed(() => {
  const items = deletePreview.value?.export_separately
  return Boolean(items && [items.analysis_datasets, items.compute_tasks, items.documents].some(count => count > 0))
})


const canDelete = computed(() => !!target.value && !busy.value && !loadingDeletePreview.value
  && deletePreview.value?.project_id === target.value.id && !deletePreview.value.blocking_active_tasks?.length)

async function loadDeletePreview(project: Project, keepError = false) {
  const id = ++requestId
  if (!keepError) error.value = ''
  deletePreview.value = null
  loadingDeletePreview.value = true
  try {
    const preview = await projectsApi.deletePreview(project.id)
    if (id === requestId) deletePreview.value = preview
  } catch (failure) {
    if (id === requestId) error.value = failure instanceof Error ? failure.message : bi('无法检查删除影响。', 'Could not check what will be deleted.')
  } finally {
    if (id === requestId) loadingDeletePreview.value = false
  }
}

function open(project: Project) {
  if (busy.value || !dialog.value || dialog.value.open) return
  target.value = project
  dialog.value.showModal()
  void loadDeletePreview(project)
}

function close() {
  if (!busy.value) void closeDialogWithMotion(dialog.value)
}

async function remove() {
  const project = target.value
  const preview = deletePreview.value
  if (!canDelete.value || !project || !preview) return
  busy.value = true
  emit('busy', true)
  error.value = ''
  try {
    await projectsApi.delete({ ...project, revision: preview.revision }, preview.preview_digest)
    dialog.value?.close()
    projects.removeLocal(project.id)
    emit('deleted', project.id)
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : bi('项目未能删除。', 'Could not delete the project.')
    if (failure instanceof ApiError && failure.status === 409) await loadDeletePreview(project, true)
  } finally {
    busy.value = false
    emit('busy', false)
  }
}
defineExpose({ open })
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="project-dialog" :aria-label="bi('删除项目', 'Delete project')" @cancel.prevent="close">
      <div class="dialog-header">
        <h2>{{ target ? bi('删除「' + target.name + '」？', 'Delete «' + target.name + '»?') : bi('删除项目？', 'Delete project?') }}</h2>
        <button type="button" class="dialog-close" :disabled="busy" :aria-label="bi('关闭', 'Close')" @click="close">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>
      <form class="project-form" @submit.prevent="remove">
        <StatusNotice v-if="error" :message="error" @dismiss="error = ''" />
          <p v-if="loadingDeletePreview" class="small muted">{{ bi('正在检查删除会影响哪些内容…', 'Checking what will be deleted…') }}</p>
          <div v-else-if="deletePreview" class="delete-preview-box">
            <div v-if="deletePreview.blocking_active_tasks?.length" class="notice danger">
              <strong>{{ bi('存在运行中的活动任务，请先等待完成或取消：', 'Active running tasks block deletion:') }}</strong>
              <ul>
                <li v-for="task in deletePreview.blocking_active_tasks" :key="task">{{ task }}</li>
              </ul>
            </div>
            <p>{{ bi('删除后无法恢复。如果只是暂时不用，可以先归档项目。', 'Deleting this project can’t be undone. Archive it instead if you might need it later.') }}</p>
            <p v-if="keptChatCount">
              {{ bi(`已有的 ${keptChatCount} 个对话不会删除，仍可在会话列表中找到。`, `${keptChatCount} existing ${keptChatCount === 1 ? 'chat will' : 'chats will'} stay in your conversation list.`) }}
            </p>
            <p v-else>{{ bi('这个项目没有对话。', 'This project has no chats.') }}</p>
            <div v-if="projectDeleteItems.length" class="delete-preview-section is-danger">
              <strong>{{ bi('这些项目资料会一起删除', 'These project items will also be deleted') }}</strong>
              <ul>
                <li v-for="item in projectDeleteItems" :key="item.key">{{ item.label }}：{{ item.count }}</li>
              </ul>
            </div>
            <p v-if="hasProjectDataToExport" class="small muted">{{ bi('如果还需要这些数据，请先导出，再删除项目。', 'Export any data you still need before deleting the project.') }}</p>
          </div>
          <p v-else class="small muted">{{ bi('此操作不可撤销；如果只想暂时收纳项目，建议改用「归档项目」。', 'This cannot be undone; consider archiving the project instead.') }}</p>
        <div class="project-actions">
          <button type="button" autofocus :disabled="busy" @click="close">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="button-danger" :disabled="!canDelete">{{ busy ? bi('正在删除…', 'Deleting…') : bi('确认删除', 'Delete') }}</button>
        </div>
      </form>
    </dialog>
  </Teleport>
</template>

<style scoped>
.delete-preview-box { display: grid; gap: 10px; font-size: 13px; }
.delete-preview-section { padding: 8px 10px; border-radius: 8px; background: var(--surface-subtle); border: 1px solid var(--line); }
.delete-preview-section.is-danger { border-color: color-mix(in srgb, var(--danger) 38%, var(--line)); }
.delete-preview-section ul { margin: 4px 0 0; padding-inline-start: 16px; display: grid; gap: 3px; }
</style>
