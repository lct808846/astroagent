<script setup lang="ts">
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
  preferredGroupName?: string
  preferredProjectId?: string
  preferredConversationId?: string
  disabled?: boolean
  canSend?: boolean
  buttonLabel?: string
  buttonClass?: string
  copiedTarget?: CopiedConversationTarget | null
}>(), {
  preferredGroupName: '',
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

const projectOptions = computed<UiSelectOption<string>[]>(() =>
  projects.copyProjectOptions.map(option => ({
    value: option.value,
    label: option.value === projects.defaultProjectId
      ? bi('个人空间（默认）', 'Personal Space (Default)')
      : option.label,
  })),
)

const projectConversations = computed(() => {
  if (!projectId.value) return []
  const isDefault = projectId.value === projects.defaultProjectId
  return workbench.conversations.filter(item => {
    const owner = projects.memberships[item.id]
    if (isDefault) return !owner || owner === projects.defaultProjectId
    return owner === projectId.value
  })
})

const conversationOptions = computed<UiSelectOption<string>[]>(() =>
  projectConversations.value.map(conv => ({
    value: conv.id,
    label: conv.title || bi('未命名对话', 'Untitled Chat'),
  })),
)

watch(
  [
    () => projects.projects,
    () => props.preferredProjectId,
    () => props.preferredGroupName,
    () => projects.defaultProjectId,
    () => projects.activeCustomProjectId,
  ],
  ([list, preferredPid, groupName, defaultId, activeCustom]) => {
    if (!list.length) return
    if (userPickedProject.value && projectId.value && list.some(item => item.id === projectId.value)) {
      return
    }
    if (preferredPid && list.some(item => item.id === preferredPid)) {
      projectId.value = preferredPid
      return
    }
    if (groupName) {
      const matched = list.find(item => item.name.trim().toLowerCase() === groupName.trim().toLowerCase())
      if (matched) {
        projectId.value = matched.id
        return
      }
    }
    if (!projectId.value || !list.some(item => item.id === projectId.value)) {
      projectId.value = activeCustom || defaultId || list[0]?.id || ''
    }
  },
  { immediate: true },
)

watch(
  [projectId, projectConversations, () => props.preferredConversationId],
  ([pid, list, preferredCid]) => {
    if (!pid || !list.length) {
      conversationId.value = ''
      return
    }
    if (preferredCid && list.some(item => item.id === preferredCid)) {
      if (!conversationId.value || !list.some(item => item.id === conversationId.value)) {
        conversationId.value = preferredCid
        return
      }
    }
    if (conversationId.value && list.some(item => item.id === conversationId.value)) {
      return
    }
    conversationId.value = list[0]?.id || ''
  },
  { immediate: true },
)

function onSelectProject(value: string) {
  projectId.value = value
  userPickedProject.value = true
  conversationId.value = ''
}

function handleSend() {
  if (props.disabled || !props.canSend || !projectId.value || !conversationId.value) return
  const matched = projectConversations.value.find(item => item.id === conversationId.value)
  if (!matched) return
  emit('send', {
    projectId: projectId.value,
    conversationId: matched.id,
    conversationTitle: matched.title || bi('未命名对话', 'Untitled Chat'),
  })
}

onMounted(() => {
  void projects.loadWithDefault().catch(failure => emit('error', failure))
  void workbench.refreshList().catch(() => undefined)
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
      :to="{
        path: `/conversations/${copiedTarget.conversationId}`,
        query: { project: copiedTarget.projectId, result: 'tables', table_dataset: copiedTarget.datasetId },
      }"
    >
      {{ bi('打开该对话 →', 'Open Conversation →') }}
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
