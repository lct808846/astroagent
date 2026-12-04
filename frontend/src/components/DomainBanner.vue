<script setup lang="ts">
import { ref, watch } from 'vue'
import { request } from '../api'
import { identityUser } from '../identity-state'
import { activeDomain } from '../domains'
import StatusNotice from './StatusNotice.vue'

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
    msg.value = `已创建 ${r.domain_tables} 张表（天文 ${r.astronomy_tables} 张）` +
      (r.missing?.length ? `，缺少：${r.missing.join('、')}` : '，结构一致')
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
    <strong>当前：{{ activeDomain.label || activeDomain.key }}数据库</strong>
    <span class="dom-tag">扩展领域演示</span>
    <button v-if="installed === false && identityUser?.admin" type="button" class="dom-btn" :disabled="busy" @click="install">
      {{ busy ? '正在安装…' : `安装${activeDomain.label}数据库` }}
    </button>
    <span v-if="msg" class="dom-msg">{{ msg }}</span>
    <StatusNotice v-if="error" :message="error" @dismiss="error = ''" />
  </div>
</template>

<style scoped>
.dom-banner { position: fixed; right: 16px; bottom: 16px; z-index: 50; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; max-width: 440px; padding: 8px 12px; border: 1px solid var(--line, #d5dcdc); border-radius: 10px; background: var(--surface, #fff); box-shadow: 0 4px 14px rgba(0, 0, 0, 0.08); font-size: 12px; }
.dom-tag { padding: 1px 6px; border-radius: 6px; background: rgba(47, 125, 109, 0.12); color: #2f7d6d; }
.dom-btn { padding: 4px 10px; border: 1px solid currentColor; border-radius: 8px; background: transparent; font: inherit; cursor: pointer; }
.dom-msg { flex-basis: 100%; opacity: 0.8; }
</style>
