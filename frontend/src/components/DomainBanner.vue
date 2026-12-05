<script setup lang="ts">
import { ref, watch } from 'vue'
import { request } from '../api'
import { identityUser } from '../identity-state'
import { activeDomain } from '../domains'
import { useI18n } from '../stores/locale'
import StatusNotice from './StatusNotice.vue'

const { bi } = useI18n()
const emit = defineEmits<{ installed: [] }>()
const installed = ref<boolean | null>(null)
const busy = ref(false)
const msg = ref('')
const error = ref('')

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))

async function check() {
  const key = activeDomain.key
  installed.value = null
  msg.value = ''
  error.value = ''
  if (key === 'astronomy') return
  try {
    const status = await request<{ installed: boolean }>(`${activeDomain.api}/domain-status`)
    if (key === activeDomain.key) installed.value = status.installed
  } catch (e) {
    if (key === activeDomain.key) error.value = errText(e)
  }
}

async function install() {
  const key = activeDomain.key
  busy.value = true
  msg.value = ''
  error.value = ''
  try {
    const r = await request<{ domain_tables: number; astronomy_tables: number; missing: string[] }>(
      `${activeDomain.admin}/install`, 'POST', {},
    )
    if (key !== activeDomain.key) return
    installed.value = true
    msg.value = bi(
      `已创建 ${r.domain_tables} 张表（基准 ${r.astronomy_tables} 张）${r.missing?.length ? `，缺少：${r.missing.join('、')}` : '，结构一致'}`,
      `Created ${r.domain_tables} tables (base ${r.astronomy_tables})${r.missing?.length ? `, missing: ${r.missing.join(', ')}` : ', schema synced'}`,
    )
    emit('installed')
  } catch (e) {
    if (key === activeDomain.key) error.value = errText(e)
  } finally {
    busy.value = false
  }
}

watch(() => activeDomain.key, check, { immediate: true })
</script>

<template>
  <div v-if="activeDomain.key !== 'astronomy'" class="dom-banner" role="status">
    <span class="dom-title">{{ bi(`当前：${activeDomain.label || activeDomain.key}数据库`, `Active: ${activeDomain.label || activeDomain.key} Archive`) }}</span>
    <span class="ui-pill ui-pill-accent">{{ bi('多领域扩展', 'Domain Preview') }}</span>
    <button
      v-if="installed === false && identityUser?.admin"
      type="button"
      class="button-primary dom-install-btn"
      :disabled="busy"
      @click="install"
    >
      {{ busy ? bi('正在安装…', 'Installing…') : bi(`安装${activeDomain.label}数据库`, `Install ${activeDomain.label} Archive`) }}
    </button>
    <span v-else-if="installed === true && !msg" class="ui-pill ui-pill-success">{{ bi('已就绪', 'Ready') }}</span>
    <span v-if="msg" class="dom-msg">{{ msg }}</span>
    <StatusNotice v-if="error" :message="error" @dismiss="error = ''" />
  </div>
</template>

<style scoped>
.dom-banner {
  position: fixed;
  right: 16px;
  bottom: 16px;
  z-index: 50;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  max-width: 440px;
  padding: 9px 14px;
  border: 1px solid var(--line);
  border-radius: var(--radius-surface, 14px);
  background: var(--surface-sidebar, var(--surface-card));
  color: var(--ink);
  backdrop-filter: blur(20px) saturate(155%);
  -webkit-backdrop-filter: blur(20px) saturate(155%);
  box-shadow: var(--shadow-float), inset 0 1px 0 var(--specular-top, transparent);
  font-size: 12.5px;
}
.dom-title {
  font-weight: 600;
  color: var(--ink);
}
.dom-install-btn {
  min-height: 30px;
  padding: 5px 12px;
  font-size: 12px;
}
.dom-msg {
  flex-basis: 100%;
  color: var(--muted);
  font-size: 12px;
}
</style>
