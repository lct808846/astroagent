<script setup lang="ts">
import { ACCOUNT_SCOPE } from '../api/resourceScope'
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import { useWorkbench } from '../stores/workbench'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

export interface ConversationDeliveryTarget {
  projectId: string
  conversationId: string
  conversationTitle: string
}

export interface CopiedConversationTarget {
  projectId: string
  conversationId: string
  datasetId: string
}

const props = withDefaults(defineProps<{
  preferredProjectId?: string
  preferredConversationId?: string
  disabled?: boolean
  canSend?: boolean
  buttonLabel?: string
  buttonClass?: string
  copiedTarget?: CopiedConversationTarget | null
}>(), {
  preferredProjectId: '',
  preferredConversationId: '',
  disabled: false,
  canSend: true,
  buttonLabel: '',
  buttonClass: '',
  copiedTarget: null,
})

const emit = defineEmits<{
  send: [target: ConversationDeliveryTarget]
  error: [unknown]
}>()

const { bi } = useI18n()
const projects = useProjects()
const workbench = useWorkbench()

const projectId = ref('')
const conversationId = ref('')
const userPickedProject = ref(false)

const projectOptions = computed<UiSelectOption<string>[]>(() => [
  { value: ACCOUNT_SCOPE, label: bi('独立对话', 'Independent chats') },
  ...projects.projects.map(project => ({ value: project.id, label: project.name })),
])

const projectConversations = computed(() => {
  if (!projectId.value || !projects.loaded) return []
  return workbench.conversations.filter(item =>
    (projects.memberships[item.id] || ACCOUNT_SCOPE) === projectId.value,
  )
})

const conversationOptions = computed<UiSelectOption<string>[]>(() => {
  const list: UiSelectOption<string>[] = []
  if (projectId.value && projectId.value !== ACCOUNT_SCOPE) {
    list.push({ value: '__project_only__', label: bi('仅存入项目数据表（不关联对话）', 'Save to project tables only') })
  }
  for (const conv of projectConversations.value) {
    list.push({
      value: conv.id,
      label: conv.title || bi('未命名对话', 'Untitled Chat'),
    })
  }
  return list
})

watch(
  [
    () => projectOptions.value,
    () => props.preferredProjectId,
    () => projects.activeCustomProjectId,
  ],
  ([list, preferredPid, activeCustom]) => {
    if (!list.length) {
      projectId.value = ''
      userPickedProject.value = false
      return
    }
    if (userPickedProject.value && projectId.value && list.some(item => item.value === projectId.value)) {
      return
    }
    if (preferredPid && list.some(item => item.value === preferredPid)) {
      projectId.value = preferredPid
      return
    }
    userPickedProject.value = false
    projectId.value = activeCustom || ACCOUNT_SCOPE
  },
  { immediate: true },
)

watch(
  [projectId, projectConversations, () => props.preferredConversationId],
  ([pid, list, preferredCid]) => {
    if (!pid) {
      conversationId.value = ''
      return
    }
    if (preferredCid && list.some(item => item.id === preferredCid)) {
      if (!conversationId.value || !list.some(item => item.id === conversationId.value)) {
        conversationId.value = preferredCid
        return
      }
    }
    if (conversationId.value === '__project_only__' && pid !== ACCOUNT_SCOPE) return
    if (conversationId.value && list.some(item => item.id === conversationId.value)) {
      return
    }
    conversationId.value = pid !== ACCOUNT_SCOPE && list.length === 0 ? '__project_only__' : ''
  },
  { immediate: true },
)

function onSelectProject(value: string) {
  projectId.value = value
  userPickedProject.value = true
  conversationId.value = value !== ACCOUNT_SCOPE ? '__project_only__' : ''
}

function handleSend() {
  if (props.disabled || !props.canSend || !projectId.value) return
  if (conversationId.value === '__project_only__' && projectId.value !== ACCOUNT_SCOPE) {
    emit('send', {
      projectId: projectId.value,
      conversationId: '',
      conversationTitle: projects.labelFor(projectId.value) || bi('科研项目', 'Project'),
    })
    return
  }
  if (!conversationId.value) return
  const matched = projectConversations.value.find(item => item.id === conversationId.value)
  if (!matched) return
  emit('send', {
    projectId: projectId.value,
    conversationId: matched.id,
    conversationTitle: matched.title || bi('未命名对话', 'Untitled Chat'),
  })
}

onMounted(() => {
  void projects.load().catch(failure => emit('error', failure))
  void workbench.refreshList().catch(failure => emit('error', failure))
})
</script>

<template>
  <span class="catalog-conv-target">
    <UiSelect
      :model-value="projectId"
      :options="projectOptions"
      variant="compact"
      :disabled="disabled"
      :placeholder="bi('选择项目', 'Select project')"
      :aria-label="bi('目标项目', 'Target project')"
      @update:model-value="onSelectProject"
    />
    <UiSelect
      v-model="conversationId"
      class="catalog-conv-select"
      :options="conversationOptions"
      variant="compact"
      :disabled="disabled || !projectId || !conversationOptions.length"
      :placeholder="conversationOptions.length ? bi('选择对话', 'Select chat') : bi('该项目暂无对话', 'No chats in project')"
      :aria-label="bi('目标对话', 'Target conversation')"
    />
    <button
      type="button"
      :class="buttonClass"
      :disabled="disabled || !canSend || !projectId || !conversationId"
      @click="handleSend"
    >
      {{ buttonLabel || bi('送入对话', 'Send to Chat') }}
    </button>
    <RouterLink
      v-if="copiedTarget"
      class="catalog-inline-link"
      :to="copiedTarget.conversationId
        ? {
            path: `/conversations/${copiedTarget.conversationId}`,
            query: { project: copiedTarget.projectId === ACCOUNT_SCOPE ? undefined : copiedTarget.projectId, result: 'tables', table_dataset: copiedTarget.datasetId },
          }
        : {
            path: `/projects/${copiedTarget.projectId}`,
            query: { manage: 'data' },
          }"
    >
      {{ copiedTarget.conversationId ? bi('打开该对话 →', 'Open Conversation →') : bi('打开项目资料 →', 'Open Project Data →') }}
    </RouterLink>
  </span>
</template>

<style scoped>
.catalog-conv-target {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.catalog-conv-select {
  max-width: 240px;
}
</style>
