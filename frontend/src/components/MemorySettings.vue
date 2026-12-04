<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useI18n } from '../stores/locale'
import { useMemory } from '../stores/memory'
import { useProjects } from '../stores/projects'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const memoryStore = useMemory()
const projectsStore = useProjects()
const { bi, intlLocale } = useI18n()

const notice = ref('')
const addDialog = ref<HTMLDialogElement | null>(null)
const formScope = ref<'global' | 'project'>('global')
const formProjectId = ref('')
const formSummary = ref('')
const formValidation = ref('')

const hasProjects = computed(() => projectsStore.customProjects.length > 0)

const scopeOptions = computed<UiSelectOption<string>[]>(() => [
  { value: 'global', label: bi('全局个人（适用于所有会话）', 'Global Personal (All Conversations)') },
  ...projectsStore.customProjects.map(p => ({
    value: `project:${p.id}`,
    label: bi(`项目 · ${p.name}`, `Project · ${p.name}`),
  })),
])

const selectedScopeKey = computed({
  get: () => (formScope.value === 'project' && formProjectId.value ? `project:${formProjectId.value}` : 'global'),
  set: (value: string) => {
    if (value.startsWith('project:')) {
      formScope.value = 'project'
      formProjectId.value = value.slice('project:'.length)
    } else {
      formScope.value = 'global'
      formProjectId.value = ''
    }
  },
})

const updatedLabel = computed(() => {
  const raw = memoryStore.overview?.updated_at
  if (!raw) return ''
  const dt = new Date(raw)
  if (Number.isNaN(dt.getTime())) return ''
  const formatted = dt.toLocaleString(intlLocale.value, { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
  return bi(`更新于 ${formatted}`, `Updated ${formatted}`)
})

async function toggleMemory(event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  const ok = await memoryStore.setEnabled(checked)
  if (ok) {
    notice.value = checked
      ? bi('已开启记忆功能。', 'Memory enabled.')
      : bi('已关闭记忆功能，关闭期间不会学习或向模型发送记忆。', 'Memory disabled. No memories will be learned or sent.')
  } else {
    ;(event.target as HTMLInputElement).checked = memoryStore.enabled
  }
}

async function openAddDialog() {
  formScope.value = 'global'
  formProjectId.value = ''
  formSummary.value = ''
  formValidation.value = ''
  await nextTick()
  addDialog.value?.showModal()
}

async function submitAdd() {
  const text = formSummary.value.trim()
  if (text.length < 2) {
    formValidation.value = bi('请输入至少 2 个字符的记忆内容。', 'Please enter at least 2 characters.')
    return
  }
  formValidation.value = ''
  const created = await memoryStore.addMemory({
    scope: formScope.value,
    project_id: formScope.value === 'project' ? formProjectId.value : null,
    summary: text,
    verification_status: 'manual',
    conflict_resolution: 'keep_both',
  })
  if (created) {
    addDialog.value?.close()
    notice.value = bi('已添加记忆，记忆摘要已自动更新。', 'Memory added and summary updated.')
  }
}

onMounted(() => {
  void projectsStore.load().catch(() => undefined)
  void memoryStore.loadSummary()
})
</script>

<template>
  <div class="memory-settings">
    <SuccessToast v-model:message="notice" />
    <StatusNotice
      v-if="memoryStore.error"
      :title="bi('记忆设置操作未完成', 'Memory Settings Failed')"
      :message="memoryStore.error"
      @dismiss="memoryStore.error = ''"
    />

    <section class="settings-group" aria-labelledby="memory-toggle-title">
      <div class="settings-group-head">
        <h3 id="memory-toggle-title">{{ bi('记忆功能', 'Memory') }}</h3>
        <span class="ui-pill" :class="memoryStore.enabled ? 'ui-pill-success' : 'ui-pill-neutral'">
          <span class="ui-dot" aria-hidden="true" />
          {{ memoryStore.enabled ? bi('已开启', 'Enabled') : bi('已关闭', 'Disabled') }}
        </span>
      </div>
      <label class="settings-row settings-switch-row">
        <div>
          <h4>{{ bi('开启记忆', 'Enable Memory') }}</h4>
          <p>{{ bi('在跨会话对话中自动延续你的研究背景、常用工具与偏好，并按需参考历史上下文', 'Carry your research background, preferred tools, and context across conversations.') }}</p>
        </div>
        <input
          class="settings-switch"
          type="checkbox"
          role="switch"
          :aria-label="bi('开启记忆', 'Enable memory')"
          :checked="memoryStore.enabled"
          :disabled="memoryStore.saving || memoryStore.loading"
          @change="toggleMemory"
        />
      </label>
    </section>

    <section class="settings-group" aria-labelledby="memory-summary-title">
      <div class="settings-group-head">
        <div>
          <h3 id="memory-summary-title">{{ bi('记忆摘要', 'Memory Summary') }}</h3>
          <p v-if="updatedLabel" class="small muted">{{ updatedLabel }}</p>
        </div>
        <button
          type="button"
          class="button-primary"
          :disabled="memoryStore.saving"
          @click="openAddDialog"
        >
          {{ bi('添加记忆', 'Add Memory') }}
        </button>
      </div>

      <p v-if="memoryStore.loading && !memoryStore.overview" class="settings-loading" role="status">
        {{ bi('正在整理记忆摘要…', 'Loading memory summary…') }}
      </p>

      <div v-else-if="memoryStore.overview?.has_memory && memoryStore.overview.sections?.length" class="memory-summary-body">
        <div
          v-for="section in memoryStore.overview.sections"
          :key="section.title"
          class="memory-summary-block"
        >
          <h4>{{ section.title }}</h4>
          <p>{{ section.content }}</p>
        </div>
      </div>

      <p v-else class="memory-summary-empty">
        {{ bi('暂无记忆摘要。开启记忆功能后，Siderfolio 会在对话中自动整理你的研究方向与常用工具，你也可以点击右上角「添加记忆」直接补充。', 'No memory summary yet. Once enabled, Siderfolio synthesizes your research interests automatically, or you can add a note manually.') }}
      </p>

      <p class="settings-footnote">
        {{ bi('记忆摘要由系统综合生成，不展示逐条原始记录；对话中的明确指令始终优先。', 'Summaries are synthesized automatically; explicit instructions in chat always take precedence.') }}
      </p>
    </section>

    <dialog ref="addDialog" class="project-dialog" aria-labelledby="memory-add-title">
      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2 id="memory-add-title">{{ bi('添加记忆', 'Add Memory') }}</h2>
          <p class="dialog-subtitle">{{ bi('补充希望 Siderfolio 在后续对话中记住的研究背景、工具习惯或偏好。', 'Add research context, tool habits, or preferences for future conversations.') }}</p>
        </div>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" @click="addDialog?.close()">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>

      <form class="project-form" @submit.prevent="submitAdd">
        <template v-if="hasProjects">
          <label for="memory-add-scope">{{ bi('适用范围', 'Scope') }}</label>
          <UiSelect
            id="memory-add-scope"
            v-model="selectedScopeKey"
            :aria-label="bi('适用范围', 'Scope')"
            :options="scopeOptions"
          />
        </template>

        <label for="memory-add-content">{{ bi('记忆内容', 'Memory Content') }}</label>
        <textarea
          id="memory-add-content"
          v-model="formSummary"
          rows="4"
          maxlength="600"
          :placeholder="bi('例如：我主要研究不同外部环境下的双星团动力学演化，常用 Python、Matplotlib 与 PeTar。', 'e.g., I study binary star cluster dynamics using Python, Matplotlib, and PeTar.')"
          required
        />

        <p v-if="formValidation" class="small" style="color: var(--danger); margin: 0;" role="alert">
          {{ formValidation }}
        </p>

        <div class="project-actions">
          <button type="button" @click="addDialog?.close()">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="button-primary" :disabled="memoryStore.saving">
            {{ memoryStore.saving ? bi('正在保存…', 'Saving…') : bi('保存记忆', 'Save Memory') }}
          </button>
        </div>
      </form>
    </dialog>
  </div>
</template>

<style scoped>
.memory-settings {
  display: grid;
  gap: 16px;
}

.memory-summary-body {
  display: grid;
  gap: 14px;
  padding: 14px 0 6px;
}

.memory-summary-block {
  display: grid;
  gap: 4px;
}

.memory-summary-block h4 {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
}

.memory-summary-block p {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.75;
  color: var(--muted);
  word-break: break-word;
}

.memory-summary-empty {
  margin: 12px 0 4px;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--muted);
}
</style>
