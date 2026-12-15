<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useMemory } from '../stores/memory'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'
import StatusNotice from './StatusNotice.vue'
import PreferenceConfirm from './PreferenceConfirm.vue'

const memory = useMemory()
const { bi } = useI18n()
const controls = [
  ['auto_extract', bi('自动提取记忆','Extract memories')],
  ['cross_session_injection', bi('回答时使用跨会话记忆','Use memories across chats')],
  ['history_retrieval', bi('检索其他会话','Retrieve other conversations')],
] as const
const dialog = ref<HTMLDialogElement>()
const confirm = ref<InstanceType<typeof PreferenceConfirm>>()
const days = ref('0')
const enabled = ref(false)
const error = ref('')
type Entry = { id:string; at:string; model?:string; files:number; citations:number; memories:number; history:number }
const records = ref<Entry[]>([])
onMounted(() => {
  void memory.loadSummary()
  try {
    days.value = localStorage.getItem('astroagent.archive.days') || '0'
    enabled.value = localStorage.getItem('astroagent.access.enabled') === 'on'
  } catch { error.value = bi('无法读取本机偏好','Device storage unavailable') }
})
async function archive(value: string) {
  if (value !== '0' && !await confirm.value?.ask(bi(
    '进入工作台时，将自动归档超过 ' + value + ' 天未更新的独立会话。置顶和当前会话保留，可从数据管理恢复。',
    'Archive inactive standalone chats after ' + value + ' days when opening the workbench?'))) return
  try {
    localStorage.setItem('astroagent.archive.days', value)
    days.value = value
  } catch { error.value = bi('无法保存归档偏好','Unable to save archive settings') }
}
async function toggleMemoryPref(field: 'auto_extract' | 'cross_session_injection' | 'history_retrieval', event: Event) {
  const input = event.target as HTMLInputElement
  const next = input.checked
  await memory.setEnabled(next, field)
  input.checked = memory.preferences[field]
}
function toggle() {
  try {
    localStorage.setItem('astroagent.access.enabled', enabled.value ? 'off' : 'on')
    enabled.value = !enabled.value
  } catch { error.value = bi('无法保存记录偏好','Unable to save log settings') }
}
function showLog() {
  try {
    records.value = JSON.parse(localStorage.getItem('astroagent.access.events') || '[]')
    dialog.value?.showModal()
  } catch { error.value = bi('无法读取记录','Cannot read log') }
}
</script>
<template>
  <section class="settings-group">
    <div class="settings-group-head"><h3>{{ bi('数据使用与保留','Data use and retention') }}</h3></div>
    <label v-for="[field, label] in controls" :key="field" class="settings-row">
      <span>{{ label }}</span>
      <input
type="checkbox" role="switch" class="settings-switch" :disabled="memory.loading || memory.saving || !memory.overview"
        :checked="memory.preferences[field]" @change="toggleMemoryPref(field, $event)" />
    </label>
    <div class="settings-row">
      <span>{{ bi('独立会话自动归档','Archive standalone chats') }}</span>
      <UiSelect
:model-value="days" :options="['0','30','90','180','365'].map(value => ({value, label: value === '0' ? bi('关闭','Off') : value + bi(' 天',' days')}))"
        :aria-label="bi('自动归档','Auto archive')" @update:model-value="archive" />
    </div>
    <label class="settings-row">
      <span>{{ bi('本机记录最近 100 次回答的数据使用情况','Log data use for the last 100 replies locally') }}</span>
      <input type="checkbox" class="settings-switch" role="switch" :checked="enabled" @change="toggle" />
    </label>
    <div class="settings-row">
      <button type="button" @click="showLog">{{ bi('查看使用记录','Usage history') }}</button>
      <RouterLink to="/settings?section=skills">{{ bi('工具授权','Tools') }} ↗</RouterLink>
      <RouterLink to="/settings?section=connections">{{ bi('第三方连接','Connections') }} ↗</RouterLink>
    </div>
    <PreferenceConfirm ref="confirm" />
    <dialog ref="dialog" class="project-dialog">
      <div class="dialog-header"><h2>{{ bi('数据使用记录','Data use') }}</h2><button class="dialog-close" @click="dialog?.close()">×</button></div>
      <div class="project-form">
        <p v-if="!records.length" class="ui-empty-inline">{{ bi('暂无记录','No records') }}</p>
        <div v-for="entry in records" :key="entry.at" class="settings-row">
          <RouterLink :to="'/conversations/' + entry.id">{{ new Date(entry.at).toLocaleString() }} · {{ entry.model }}</RouterLink>
          <small>{{ bi('附件 / 引用 / 记忆 / 历史','Files / citations / memories / history') }} · {{ [entry.files, entry.citations, entry.memories, entry.history].join(' / ') }}</small>
        </div>
      </div>
    </dialog>
    <StatusNotice v-model:message="error" />
    <StatusNotice v-model:message="memory.error" />
  </section>
</template>
