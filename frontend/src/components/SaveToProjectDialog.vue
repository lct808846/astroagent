<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import StatusNotice from './StatusNotice.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

export interface SaveToProjectOpenOptions {
  title?: string
  defaultName?: string
  defaultProjectId?: string
  showNameInput?: boolean
  allowCreateProject?: boolean
  confirmLabel?: string
  onSave: (projectId: string, name: string) => Promise<void>
}

const { bi } = useI18n()
const projectsStore = useProjects()

const dialogEl = ref<HTMLDialogElement | null>(null)
const heading = ref('')
const nameDraft = ref('')
const showName = ref(true)
const confirmText = ref('')
const selectedProjectId = ref('')
const allowCreateProject = ref(true)
const quickCreateName = ref('')
const creatingProject = ref(false)
const busy = ref(false)
const error = ref('')
let saveHandler: ((projectId: string, name: string) => Promise<void>) | null = null

const projectOptions = computed<UiSelectOption<string>[]>(() =>
  projectsStore.customProjects.map(project => ({ value: project.id, label: project.name })),
)

async function open(options: SaveToProjectOpenOptions) {
  await projectsStore.load().catch(() => undefined)
  heading.value = options.title || bi('保存到科研项目', 'Save to Research Project')
  nameDraft.value = options.defaultName || ''
  showName.value = options.showNameInput !== false
  confirmText.value = options.confirmLabel || bi('保存到项目', 'Save to Project')
  saveHandler = options.onSave
  error.value = ''
  quickCreateName.value = ''
  allowCreateProject.value = options.allowCreateProject !== false
  creatingProject.value = allowCreateProject.value && projectsStore.customProjects.length === 0
  const preferred = options.defaultProjectId && projectsStore.customProjects.some(p => p.id === options.defaultProjectId)
    ? options.defaultProjectId
    : projectsStore.activeCustomProjectId || projectsStore.customProjects[0]?.id || ''
  selectedProjectId.value = preferred
  await nextTick()
  if (dialogEl.value && !dialogEl.value.open) {
    dialogEl.value.showModal()
  }
}

function close() {
  if (busy.value) return
  void closeDialogWithMotion(dialogEl.value)
}

async function createQuickProject() {
  const name = quickCreateName.value.trim()
  if (!allowCreateProject.value || !name || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const created = await projectsStore.create(name)
    selectedProjectId.value = created.id
    quickCreateName.value = ''
    creatingProject.value = false
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('新建项目失败。', 'Failed to create project.')
  } finally {
    busy.value = false
  }
}

async function submit() {
  if (busy.value || !saveHandler) return
  if (!selectedProjectId.value) {
    error.value = bi('请先选择一个项目。', 'Select a project first.')
    return
  }
  busy.value = true
  error.value = ''
  try {
    await saveHandler(selectedProjectId.value, nameDraft.value.trim())
    projectsStore.invalidateProject(selectedProjectId.value)
    void closeDialogWithMotion(dialogEl.value)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('保存到项目失败，请重试。', 'Failed to save to project.')
  } finally {
    busy.value = false
  }
}

defineExpose({ open, close })
</script>

<template>
  <dialog
    ref="dialogEl"
    class="project-dialog save-project-dialog"
    :aria-label="heading"
    @cancel="busy && $event.preventDefault()"
    @click.self="close"
  >
    <div class="dialog-header">
      <div class="dialog-header-copy">
        <h2>{{ heading }}</h2>
      </div>
      <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="close">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
      </button>
    </div>

    <form class="project-form save-project-body" @submit.prevent="submit">
      <StatusNotice v-if="error" :title="bi('保存未完成', 'Save Incomplete')" :message="error" @dismiss="error = ''" />

      <div v-if="projectOptions.length && !creatingProject" class="save-project-field">
        <div class="save-project-label-row">
          <label>{{ bi('目标项目', 'Target Project') }}</label>
          <button v-if="allowCreateProject" type="button" class="save-project-inline-btn" :disabled="busy" @click="creatingProject = true">
            {{ bi('＋ 新建项目', '+ New Project') }}
          </button>
        </div>
        <UiSelect
          v-model="selectedProjectId"
          :options="projectOptions"
          :disabled="busy"
          :aria-label="bi('选择目标科研项目', 'Select target research project')"
        />
      </div>

      <div v-else-if="allowCreateProject" class="save-project-field">
        <div class="save-project-label-row">
          <label for="save-project-quick-name">{{ bi('新建科研项目', 'New Research Project') }}</label>
          <button v-if="projectOptions.length" type="button" class="save-project-inline-btn" :disabled="busy" @click="creatingProject = false">
            {{ bi('选择已有项目', 'Use existing') }}
          </button>
        </div>
        <div class="save-project-quick-row">
          <input
            id="save-project-quick-name"
            v-model="quickCreateName"
            maxlength="80"
            :placeholder="bi('例如：M67 疏散星团成员星分析', 'e.g. M67 Open Cluster Membership')"
            :disabled="busy"
          >
          <button type="button" class="button-secondary" :disabled="busy || !quickCreateName.trim()" @click="createQuickProject">
            {{ bi('创建', 'Create') }}
          </button>
        </div>
      </div>

      <p v-else class="ui-empty-inline">{{ bi('暂无可选项目。', 'No projects available.') }}</p>

      <div v-if="showName" class="save-project-field">
        <label for="save-project-item-name">{{ bi('资产名称（可选）', 'Asset Name (optional)') }}</label>
        <input
          id="save-project-item-name"
          v-model="nameDraft"
          maxlength="120"
          :placeholder="bi('留空沿用当前名称', 'Leave blank to keep current name')"
          :disabled="busy"
        >
      </div>

      <div class="project-actions">
        <button type="button" :disabled="busy" @click="close">{{ bi('取消', 'Cancel') }}</button>
        <button type="submit" class="button-primary" :disabled="busy || !selectedProjectId">
          {{ busy ? bi('正在保存…', 'Saving…') : confirmText }}
        </button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
.save-project-dialog {
  max-width: 440px;
}

.save-project-body {
  display: grid;
  gap: 14px;
}

.save-project-field {
  display: grid;
  gap: 6px;
}

.save-project-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.save-project-label-row label,
.save-project-field > label {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink-secondary);
}

.save-project-inline-btn {
  border: none;
  background: transparent;
  color: var(--accent);
  font-size: 12px;
  font-weight: 600;
  padding: 2px 4px;
  cursor: pointer;
}

.save-project-quick-row {
  display: flex;
  gap: 8px;
}

.save-project-quick-row input {
  flex: 1 1 auto;
  min-width: 0;
}
</style>
