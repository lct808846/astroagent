<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ApiError } from '../api'
import { projectsApi } from '../api/projects'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import type { Conversation, MovePreviewResponse } from '../types'
import StatusNotice from './StatusNotice.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const emit = defineEmits<{
  moved: [{ conversationId: string; sourceProjectId: string | null; targetProjectId: string | null }]
}>()

const { bi } = useI18n()
const projectsStore = useProjects()

const dialogEl = ref<HTMLDialogElement | null>(null)
const conversation = ref<Conversation | null>(null)
const currentProjectId = ref('')
const selectedTarget = ref('')
const preview = ref<MovePreviewResponse | null>(null)
const loadingPreview = ref(false)
const busy = ref(false)
const error = ref('')
let previewSeq = 0

const targetOptions = computed<UiSelectOption<string>[]>(() => {
  const items: UiSelectOption<string>[] = []
  if (currentProjectId.value) {
    items.push({ value: '', label: bi('移出项目（转为独立对话）', 'Remove from project (Standalone chat)') })
  }
  for (const project of projectsStore.customProjects) {
    if (project.id === currentProjectId.value) continue
    items.push({ value: project.id, label: project.name })
  }
  return items
})

const canSubmit = computed(() => {
  if (!conversation.value || busy.value || loadingPreview.value || !preview.value) return false
  if (selectedTarget.value === currentProjectId.value) return false
  if (preview.value.blocking_reasons?.length) return false
  return true
})

const hasImpactItems = computed(() => {
  const p = preview.value
  if (!p) return false
  return Boolean(
    p.ephemeral_tables_to_move > 0 ||
    p.saved_tables_staying > 0 ||
    p.links_to_invalidate > 0 ||
    p.memories_to_pause > 0 ||
    p.candidates_to_remove > 0 ||
    p.summary_to_remove,
  )
})

async function loadPreview() {
  const conv = conversation.value
  if (!conv) return
  if (selectedTarget.value === currentProjectId.value) {
    preview.value = null
    return
  }
  const remove = !selectedTarget.value
  const routeProjectId = remove ? currentProjectId.value : selectedTarget.value
  if (!routeProjectId) {
    preview.value = null
    return
  }
  const seq = ++previewSeq
  loadingPreview.value = true
  error.value = ''
  try {
    const res = await projectsApi.movePreview(routeProjectId, conv.id, remove)
    if (seq === previewSeq) {
      preview.value = res
    }
  } catch (err) {
    if (seq === previewSeq) {
      preview.value = null
      error.value = err instanceof Error ? err.message : bi('读取移动影响预览失败。', 'Failed to load move impact preview.')
    }
  } finally {
    if (seq === previewSeq) loadingPreview.value = false
  }
}

watch(selectedTarget, () => {
  if (dialogEl.value?.open) void loadPreview()
})

async function open(conv: Conversation, preselectTarget?: string) {
  await projectsStore.load().catch(() => undefined)
  conversation.value = conv
  currentProjectId.value = projectsStore.memberships[conv.id] || ''
  error.value = ''
  preview.value = null
  if (preselectTarget !== undefined && preselectTarget !== currentProjectId.value) {
    selectedTarget.value = preselectTarget
  } else {
    selectedTarget.value = targetOptions.value[0]?.value ?? ''
  }
  await nextTick()
  if (dialogEl.value && !dialogEl.value.open) {
    dialogEl.value.showModal()
  }
  await loadPreview()
}

function close() {
  if (busy.value) return
  void closeDialogWithMotion(dialogEl.value)
}

async function submit() {
  const conv = conversation.value
  const p = preview.value
  if (!conv || !canSubmit.value || !p) return
  const targetId = selectedTarget.value || null
  const routeProjectId = p.remove ? currentProjectId.value : selectedTarget.value
  if (!routeProjectId) return
  busy.value = true
  error.value = ''
  try {
    await projectsApi.move(
      routeProjectId,
      conv.id,
      {
        expected_revision: p.expected_revision,
        expected_conversation_revision: p.expected_conversation_revision,
        expected_metadata_revision: p.expected_metadata_revision,
        expected_source_project_id: p.source_project_id,
        expected_source_revision: p.expected_source_revision ?? null,
        expected_preview_digest: p.preview_digest,
      },
      p.remove,
    )
    const nextMemberships = { ...projectsStore.memberships }
    if (targetId) nextMemberships[conv.id] = targetId
    else delete nextMemberships[conv.id]
    projectsStore.memberships = nextMemberships
    if (currentProjectId.value) projectsStore.invalidateProject(currentProjectId.value)
    if (targetId) projectsStore.invalidateProject(targetId)
    const sourceId = currentProjectId.value || null
    void closeDialogWithMotion(dialogEl.value)
    emit('moved', { conversationId: conv.id, sourceProjectId: sourceId, targetProjectId: targetId })
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('移动对话未完成，请重试。', 'Failed to move conversation.')
    if (err instanceof ApiError && err.status === 409) {
      await loadPreview()
    }
  } finally {
    busy.value = false
  }
}

defineExpose({ open, close })
</script>

<template>
  <dialog
    ref="dialogEl"
    class="project-dialog move-conv-dialog"
    :aria-label="bi('移动对话归属', 'Move conversation')"
    @cancel="busy && $event.preventDefault()"
    @click.self="close"
  >
    <div class="dialog-header">
      <div class="dialog-header-copy">
        <h2>{{ currentProjectId ? bi('调整对话项目归属', 'Move Conversation') : bi('将对话移入科研项目', 'Move Chat to Project') }}</h2>
        <p v-if="conversation" class="small muted">{{ conversation.title }}</p>
      </div>
      <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="close">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
      </button>
    </div>

    <div class="project-form move-conv-body">
      <StatusNotice v-if="error" :title="bi('移动对话未完成', 'Move Incomplete')" :message="error" @dismiss="error = ''" />

      <div v-if="!targetOptions.length" class="ui-empty-inline">
        <p>{{ bi('暂无可迁入的其他项目，请先新建科研项目。', 'No target projects available. Create a research project first.') }}</p>
      </div>

      <template v-else>
        <div class="move-conv-field">
          <label>{{ bi('目标归属', 'Destination') }}</label>
          <UiSelect
            v-model="selectedTarget"
            :options="targetOptions"
            :disabled="busy"
            :aria-label="bi('选择目标项目', 'Select destination project')"
          />
        </div>

        <div v-if="loadingPreview" class="move-conv-preview small muted" role="status">
          {{ bi('正在核对关联数据表与记忆影响…', 'Checking linked tables and memory impact…') }}
        </div>

        <div v-else-if="preview" class="move-conv-preview">
          <div v-if="preview.blocking_reasons?.length" class="move-conv-blockers" role="alert">
            <strong>{{ bi('当前存在阻塞项，暂时无法移动：', 'Blocked from moving right now:') }}</strong>
            <ul>
              <li v-for="reason in preview.blocking_reasons" :key="reason">{{ reason }}</li>
            </ul>
          </div>

          <ul v-else-if="hasImpactItems" class="move-conv-impact-list">
            <li v-if="preview.ephemeral_tables_to_move > 0">
              {{ bi(`随对话迁移临时数据表：${preview.ephemeral_tables_to_move} 张`, `Temporary tables moving with chat: ${preview.ephemeral_tables_to_move}`) }}
            </li>
            <li v-if="preview.saved_tables_staying > 0">
              {{ bi(`已保存的项目表留在原项目：${preview.saved_tables_staying} 张`, `Saved tables staying in source project: ${preview.saved_tables_staying}`) }}
            </li>
            <li v-if="preview.links_to_invalidate > 0">
              {{ bi(`原项目内部关联引用将失效：${preview.links_to_invalidate} 处`, `Source project references that will unlink: ${preview.links_to_invalidate}`) }}
            </li>
            <li v-if="preview.memories_to_pause > 0">
              {{ bi(`原项目已确认记忆将暂停生效：${preview.memories_to_pause} 条`, `Source project memories pausing: ${preview.memories_to_pause}`) }}
            </li>
            <li v-if="preview.candidates_to_remove > 0">
              {{ bi(`待确认记忆候选将清除：${preview.candidates_to_remove} 条`, `Pending memory candidates cleared: ${preview.candidates_to_remove}`) }}
            </li>
            <li v-if="preview.summary_to_remove">
              {{ bi('原项目内生成的会话摘要将重建。', 'Project-scoped conversation summary will reset.') }}
            </li>
          </ul>
          <p v-else class="small muted">
            {{ bi('本次移动不涉及关联数据表或项目记忆冲突，消息历史将完整保留。', 'No linked tables or project memories affected; full chat history is preserved.') }}
          </p>
        </div>
      </template>

      <div class="project-actions">
        <button type="button" :disabled="busy" @click="close">{{ bi('取消', 'Cancel') }}</button>
        <button
          type="button"
          class="button-primary"
          :disabled="!canSubmit"
          @click="submit"
        >
          {{ busy ? bi('正在移动…', 'Moving…') : bi('确认移动', 'Confirm Move') }}
        </button>
      </div>
    </div>
  </dialog>
</template>

<style scoped>
.move-conv-dialog {
  max-width: 460px;
}

.move-conv-body {
  display: grid;
  gap: 14px;
}

.move-conv-field {
  display: grid;
  gap: 6px;
}

.move-conv-field label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink-secondary);
}

.move-conv-preview {
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  font-size: 13px;
}

.move-conv-impact-list,
.move-conv-blockers ul {
  margin: 0;
  padding-left: 18px;
  display: grid;
  gap: 5px;
}

.move-conv-blockers {
  color: var(--danger);
  display: grid;
  gap: 6px;
}
</style>
