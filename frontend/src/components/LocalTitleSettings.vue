<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { localTitlesApi, type LocalStatus } from '../api/local-titles'
import { useI18n } from '../stores/locale'
import StatusNotice from './StatusNotice.vue'

const { bi } = useI18n()
const state = ref<LocalStatus | null>(null), busy = ref(false), error = ref('')
const labels = computed(() => ({
  disabled: bi('未启用', 'Disabled'),
  unavailable: bi('服务不可用', 'Unavailable'),
  model_missing: bi('模型未注册', 'Model Missing'),
  identity_mismatch: bi('模型身份不符', 'Identity Mismatch'),
  ready: bi('可用', 'Ready'),
  busy: bi('处理中', 'Busy'),
}))
async function act(task: () => Promise<LocalStatus>) {
  if (busy.value) return
  busy.value = true; error.value = ''
  try {
    state.value = await task()
  } catch (e) { error.value = e instanceof Error ? e.message : bi('本地模型状态未确认。', 'Local model status unconfirmed.') }
  finally { busy.value = false }
}
async function toggle(event: Event) {
  const input = event.target as HTMLInputElement
  const previous = state.value
  if (!previous) return
  await act(() => localTitlesApi.preferences(previous, input.checked))
  const preferences = state.value?.preferences
  input.checked = !!(preferences?.enabled && preferences.auto_titles)
}
onMounted(() => { void act(localTitlesApi.status) })
</script>

<template>
  <section class="settings-group local-settings-card">
    <h3>{{ bi('本机模型', 'Local Model') }}</h3>
    <StatusNotice v-if="error" :title="bi('自动命名操作未完成', 'Auto-naming Failed')" :message="error" @dismiss="error = ''" />
    <p v-if="busy" role="status">{{ bi('正在读取或更新本地模型状态…', 'Checking or updating local model status…') }}</p>
    <template v-if="state">
      <div class="settings-row">
        <div>
          <h4>{{ bi('本地小模型', 'Local Small Model') }}</h4>
          <div class="ui-pill-list" style="margin-top: 6px;">
            <span class="ui-pill ui-pill-mono">{{ state.model }}</span>
            <span v-if="state.parameter_size" class="ui-pill ui-pill-compute">{{ state.parameter_size }}</span>
            <span v-if="state.quantization" class="ui-pill ui-pill-neutral">{{ state.quantization }}</span>
          </div>
        </div>
        <span class="ui-pill" :class="state.state === 'ready' ? 'ui-pill-success' : state.state === 'busy' ? 'ui-pill-warning' : 'ui-pill-neutral'"><span class="ui-dot" aria-hidden="true" />{{ labels[state.state] }}</span>
      </div>
      <p class="settings-footnote" role="status">{{ state.message }}</p>
      <label class="settings-row settings-switch-row">
        <div>
          <h4>{{ bi('自动命名会话', 'Auto-name Conversations') }}</h4>
          <p>{{ bi(`提交首条问题后生成简短标题，最多 ${state.title_max_characters ?? 18} 个字符`, `Generate a concise title after the first message (max ${state.title_max_characters ?? 18} chars).`) }}</p>
        </div>
        <input class="settings-switch" type="checkbox" role="switch" :aria-label="bi('自动命名会话', 'Auto-name conversations')" :checked="state.preferences.enabled && state.preferences.auto_titles" :disabled="busy || !state.storage_ready || !state.configured" @change="toggle" />
      </label>
      <p class="settings-footnote">{{ bi('人工名称优先。自动命名失败时保留简短规则标题，不转发到远程模型。', 'Manual titles take priority. Rule-based fallback is used on failure without sending data remotely.') }}</p>
      <details class="settings-maintenance"><summary>{{ bi('模型与运行详情', 'Model & Runtime Details') }}</summary><p>{{ bi('模型摘要', 'Model digest') }} {{ state.model_digest || bi('尚未配置', 'Not configured') }}</p><p>{{ state.resource_hint }}</p></details>
    </template>
    <div class="settings-local-actions"><button type="button" :disabled="busy" @click="act(localTitlesApi.probe)">{{ bi('检查本机模型', 'Check Local Model') }}</button></div>
  </section>
</template>
