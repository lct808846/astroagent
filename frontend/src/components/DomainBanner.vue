<script setup lang="ts">
import { ref, watch } from 'vue'
import { ApiError, request } from '../api/index'
import { identityRequest, identityUser } from '../identity-state'
import { activeDomain } from '../domains'

// v77：非天文领域的提示条与安装入口。
// 安装接口位于 /api/v1/admin/ 下，与其他管理操作一样需要 5 分钟内的重新认证。
const installed = ref<boolean | null>(null)
const busy = ref(false)
const msg = ref('')
const needReauth = ref(false)
const password = ref('')
const code = ref('')

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))

async function check() {
  installed.value = null
  msg.value = ''
  needReauth.value = false
  if (activeDomain.key === 'astronomy') return
  try {
    const r: any = await request(`${activeDomain.api}/domain-status`)
    installed.value = !!r?.installed
  } catch (e) {
    msg.value = errText(e)
  }
}

async function install() {
  busy.value = true
  msg.value = ''
  try {
    const r: any = await request(`${activeDomain.admin}/install`, 'POST', {})
    installed.value = true
    needReauth.value = false
    msg.value = `已创建 ${r.domain_tables} 张表（天文 ${r.astronomy_tables} 张）` +
      (r.missing?.length ? `，缺少：${r.missing.join('、')}` : '，结构一致')
    setTimeout(() => location.reload(), 2500)
  } catch (e) {
    if (e instanceof ApiError && e.code === 'reauth_required') {
      needReauth.value = true
      msg.value = '管理操作需要重新认证，验证后 5 分钟内有效。'
    } else {
      msg.value = errText(e)
    }
  } finally {
    busy.value = false
  }
}

async function reauthAndInstall() {
  if (!password.value) {
    msg.value = '请输入密码。'
    return
  }
  busy.value = true
  msg.value = ''
  try {
    await identityRequest('auth/reauthenticate', 'POST', {
      password: password.value,
      code: identityUser.value?.totp_enabled ? code.value : '',
    })
  } catch (e) {
    msg.value = errText(e) || '重新认证失败。'
    busy.value = false
    return
  } finally {
    password.value = ''
    code.value = ''
  }
  busy.value = false
  await install()
}

watch(() => activeDomain.key, check, { immediate: true })
</script>

<template>
  <div v-if="activeDomain.key !== 'astronomy'" class="dom-banner" role="status">
    <strong>当前：{{ activeDomain.label || activeDomain.key }}数据库</strong>
    <span class="dom-tag">扩展领域演示</span>
    <button v-if="installed === false && !needReauth" type="button" class="dom-btn" :disabled="busy" @click="install">
      {{ busy ? '正在安装…' : `安装${activeDomain.label}数据库` }}
    </button>
    <form v-if="needReauth" class="dom-reauth" @submit.prevent="reauthAndInstall">
      <input v-model="password" type="password" autocomplete="current-password" placeholder="管理员密码" :disabled="busy" />
      <input v-if="identityUser?.totp_enabled" v-model="code" inputmode="numeric" autocomplete="one-time-code" maxlength="80" placeholder="验证码" :disabled="busy" />
      <button type="submit" class="dom-btn" :disabled="busy">{{ busy ? '处理中…' : '验证并安装' }}</button>
      <button type="button" class="dom-btn dom-ghost" :disabled="busy" @click="needReauth = false; msg = ''">取消</button>
    </form>
    <span v-if="msg" class="dom-msg">{{ msg }}</span>
  </div>
</template>

<style scoped>
.dom-banner { position: fixed; right: 16px; bottom: 16px; z-index: 50; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; max-width: 440px; padding: 8px 12px; border: 1px solid var(--line, #d5dcdc); border-radius: 10px; background: var(--surface, #fff); box-shadow: 0 4px 14px rgba(0, 0, 0, 0.08); font-size: 12px; }
.dom-tag { padding: 1px 6px; border-radius: 6px; background: rgba(47, 125, 109, 0.12); color: #2f7d6d; }
.dom-btn { padding: 4px 10px; border: 1px solid currentColor; border-radius: 8px; background: transparent; font: inherit; cursor: pointer; }
.dom-ghost { border-color: transparent; opacity: 0.7; }
.dom-reauth { flex-basis: 100%; display: flex; flex-wrap: wrap; gap: 6px; }
.dom-reauth input { flex: 1 1 120px; min-width: 0; padding: 4px 8px; border: 1px solid var(--line, #d5dcdc); border-radius: 8px; font: inherit; }
.dom-msg { flex-basis: 100%; opacity: 0.8; }
</style>
