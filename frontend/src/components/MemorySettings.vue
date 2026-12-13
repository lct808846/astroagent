<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, onMounted, ref } from 'vue'
import { useI18n } from '../stores/locale'
import { useMemory } from '../stores/memory'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'

const memoryStore = useMemory()
const { bi, intlLocale } = useI18n()

const notice = ref('')
const addDialog = ref<HTMLDialogElement | null>(null)
const formSummary = ref('')
const formValidation = ref('')
const forgettingId = ref('')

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
  const created = await memoryStore.addMemory(text)
  if (created) {
    addDialog.value?.close()
    notice.value = bi('已添加记忆，记忆摘要已自动更新。', 'Memory added and summary updated.')
  }
}

async function forgetMemory(item: { id: string; revision: number }) {
  if (await memoryStore.removeMemory(item.id, item.revision)) {
    forgettingId.value = ''
    notice.value = bi('已删除这条记忆。', 'Memory deleted.')
  }
}

onMounted(() => {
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
          <p>{{ bi('开启后，模型会把值得长期保留的偏好和研究习惯记下来，供以后对话参考。', 'When enabled, the model saves lasting preferences and research habits to use in future chats.') }}</p>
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
        <div class="memory-summary-actions">
          <button
            type="button"
            class="button-primary"
            :disabled="memoryStore.saving"
            @click="openAddDialog"
          >
            {{ bi('添加记忆', 'Add Memory') }}
          </button>
        </div>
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
          <ul v-if="section.entries?.length" class="memory-summary-list">
            <li v-for="entry in section.entries" :key="entry.id">
              <span>{{ entry.text }}</span>
              <span v-if="forgettingId === entry.id" class="memory-forget-actions">
                <button type="button" :disabled="memoryStore.saving" @click="forgettingId = ''">{{ bi('取消', 'Cancel') }}</button>
                <button type="button" class="button-danger" :disabled="memoryStore.saving" @click="forgetMemory(entry)">{{ bi('删除', 'Delete') }}</button>
              </span>
              <button
v-else type="button" class="memory-forget" :disabled="memoryStore.saving"
                :aria-label="bi('删除这条记忆', 'Delete this memory')" @click="forgettingId = entry.id">
×
</button>
            </li>
          </ul>
          <p v-else>{{ section.content }}</p>
        </div>
      </div>

      <p v-else class="ui-empty-inline">
        {{ bi('还没有保存的记忆。你可以手动添加，也可以等模型在聊天中记下有用的信息。', 'No saved memories yet. Add one yourself or let the model remember useful details from chats.') }}
      </p>
    </section>

    <dialog ref="addDialog" class="project-dialog" aria-labelledby="memory-add-title">
      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2 id="memory-add-title">{{ bi('添加记忆', 'Add Memory') }}</h2>
        </div>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" @click="closeDialogWithMotion(addDialog)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>

      <form class="project-form" @submit.prevent="submitAdd">
        <label for="memory-add-content">{{ bi('记忆内容', 'Memory Content') }}</label>
        <textarea
          id="memory-add-content"
          v-model="formSummary"
          rows="4"
          maxlength="600"
          :placeholder="bi('例如：解释计算步骤时，先给直观例子，再给公式。', 'For example: Explain calculations with an example before showing the formula.')"
          required
        />

        <p v-if="formValidation" class="small" style="color: var(--danger); margin: 0;" role="alert">
          {{ formValidation }}
        </p>

        <div class="project-actions">
          <button type="button" @click="closeDialogWithMotion(addDialog)">{{ bi('取消', 'Cancel') }}</button>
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

.memory-summary-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.memory-summary-list {
  margin: 0;
  padding: 0;
  list-style: none;
}
.memory-summary-list li, .memory-forget-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.memory-summary-list li > span:first-child {
  overflow-wrap: anywhere;
}
.memory-forget {
  flex: none;
  border: 0;
  padding: 2px 6px;
  color: var(--muted);
  background: none;
  box-shadow: none;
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
</style>
