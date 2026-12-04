<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { clearPrivateBrowserData, identityRequest, identityUser, logout, refreshIdentity } from '../identity-state'
import { useI18n } from '../stores/locale'
import { buildOtpAuthUri, encodeQrCode } from '../utils/qrcode'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import type { RevokeOthersResponse, SessionInfo } from '../types'

const props = withDefaults(defineProps<{
  mode?: 'all' | 'security' | 'account'
}>(), {
  mode: 'all',
})

const { bi, intlLocale } = useI18n()

const showSecurity = computed(() => props.mode === 'all' || props.mode === 'security')
const showAccount = computed(() => props.mode === 'all' || props.mode === 'account')

const busy = ref(false)
const error = ref('')
const message = ref('')

// Profile state
const usernameDraft = ref(identityUser.value?.username || identityUser.value?.email?.split('@')[0] || '')
watch(
  () => identityUser.value?.username,
  val => {
    if (val) usernameDraft.value = val
  },
  { immediate: true },
)

// 2FA / TOTP enrollment state
const dialog = ref<HTMLDialogElement | null>(null)
const panel = ref<'profile' | 'password' | 'mfa-enable' | 'mfa-disable' | 'sessions' | 'revoke' | 'revoke-others' | 'delete-account'>('profile')
const dialogOpen = ref(false)
const sessionsLoading = ref(false), sessionsLoaded = ref(false)
const secret = ref('')
const otpauthUri = ref('')
const confirmCode = ref('')
const confirmCodeInput = ref<HTMLInputElement | null>(null)
const recovery = ref<string[]>([])
const copiedRecovery = ref(false)

// Password change state
const password = ref('')
const nextPassword = ref('')
const code = ref('')

// Self account deletion state
const deleteEmail = ref('')
const deleteEmailMatches = computed(() => {
  const actual = (identityUser.value?.email || '').trim().toLowerCase()
  return Boolean(actual && deleteEmail.value.trim().toLowerCase() === actual)
})

const displayName = computed(() => {
  return (identityUser.value?.username || identityUser.value?.email?.split('@')[0] || bi('Siderfolio 用户', 'Siderfolio User')).trim()
})

const qrCode = computed(() => {
  if (!secret.value) return null
  const uri =
    otpauthUri.value ||
    buildOtpAuthUri(identityUser.value?.email || 'user', secret.value, 'Siderfolio')
  try {
    return encodeQrCode(uri, 3)
  } catch {
    return null
  }
})

const sessions = ref<SessionInfo[]>([])
const selectedSession = ref<SessionInfo | null>(null)
const otherSessionsCount = computed(() => sessions.value.filter(item => !item.current).length)
const anomalousSessionsCount = computed(() => sessions.value.filter(item => item.is_anomalous).length)

const ANOMALY_LABELS = computed<Record<string, string>>(() => ({
  different_location: bi('异地登录', 'New Location'),
  new_network: bi('新网络登录', 'New Network'),
  new_device: bi('新设备登录', 'New Device'),
}))

const DEVICE_TYPE_LABELS = computed<Record<string, string>>(() => ({
  desktop: bi('桌面端', 'Desktop'),
  mobile: bi('移动端', 'Mobile'),
  tablet: bi('平板', 'Tablet'),
  unknown: bi('未知设备', 'Unknown'),
}))

function deviceTitle(item: SessionInfo) {
  if (item.device_name && item.device_name.trim()) return item.device_name
  return item.current ? bi('当前设备（升级前会话）', 'Current Device (Legacy Session)') : bi('其他设备（升级前会话）', 'Other Device (Legacy Session)')
}

function deviceTypeLabel(item: SessionInfo) {
  return DEVICE_TYPE_LABELS.value[item.device_type] || bi('未知设备', 'Unknown')
}

function anomalyTagLabel(reason: string) {
  return ANOMALY_LABELS.value[reason] || reason
}

function systemBrowserSummary(item: SessionInfo) {
  const parts = [item.os, item.browser].filter(value => Boolean(value && value.trim()))
  return parts.length ? parts.join(' · ') : bi('升级前登录，未记录系统与浏览器', 'Legacy session without OS/browser details')
}

function hasNetworkChanged(item: SessionInfo) {
  const ipChanged = Boolean(item.last_ip && item.login_ip && item.last_ip !== item.login_ip)
  const locChanged = Boolean(item.last_location && item.login_location && item.last_location !== item.login_location)
  return ipChanged || locChanged
}

function formatBeijing(iso: string) {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString(intlLocale.value, { timeZone: 'Asia/Shanghai', hour12: false })
}

function formatRelative(iso: string) {
  const ts = new Date(iso).getTime()
  if (Number.isNaN(ts)) return ''
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000))
  if (diffSec < 60) return bi('刚刚活跃', 'Active just now')
  if (diffSec < 3600) return bi(`${Math.floor(diffSec / 60)} 分钟前`, `${Math.floor(diffSec / 60)}m ago`)
  if (diffSec < 86400) return bi(`${Math.floor(diffSec / 3600)} 小时前`, `${Math.floor(diffSec / 3600)}h ago`)
  return bi(`${Math.floor(diffSec / 86400)} 天前`, `${Math.floor(diffSec / 86400)}d ago`)
}

function clearFeedback() {
  error.value = ''
  message.value = ''
}
watch(() => props.mode, clearFeedback)

async function saveProfile() {
  if (busy.value || !usernameDraft.value.trim()) return
  busy.value = true
  clearFeedback()
  try {
    const value = await identityRequest<{ message: string; username: string }>('auth/profile', 'POST', {
      username: usernameDraft.value.trim(),
    })
    message.value = value.message
    await refreshIdentity()
    closeDialog()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '操作未完成。'
  } finally {
    busy.value = false
  }
}

async function enrollTotp() {
  if (busy.value) return
  busy.value = true
  clearFeedback()
  try {
    const value = await identityRequest<{ secret: string; otpauth_uri?: string; message: string }>(
      'auth/totp/enroll',
      'POST',
      {},
    )
    secret.value = value.secret
    otpauthUri.value =
      value.otpauth_uri ||
      buildOtpAuthUri(
        identityUser.value?.email || 'user',
        value.secret,
        'Siderfolio',
        typeof window !== 'undefined' ? `${window.location.origin}/siderfolio-logo.png` : undefined,
      )
    confirmCode.value = ''
    recovery.value = []
    await nextTick()
    confirmCodeInput.value?.focus()
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('无法生成绑定二维码，请稍后重试。', 'Unable to generate authenticator QR code. Please retry.')
  } finally {
    busy.value = false
  }
}

function cancelTotpEnroll() {
  secret.value = ''
  otpauthUri.value = ''
  confirmCode.value = ''
  clearFeedback()
  closeDialog()
}

async function confirmTotp() {
  const sanitized = confirmCode.value.trim()
  if (busy.value || sanitized.length !== 6) return
  busy.value = true
  clearFeedback()
  try {
    const value = await identityRequest<{ recovery_codes: string[]; message: string }>(
      'auth/totp/confirm',
      'POST',
      { code: sanitized },
    )
    recovery.value = value.recovery_codes
    copiedRecovery.value = false
    secret.value = ''
    otpauthUri.value = ''
    confirmCode.value = ''
    message.value = '多因素身份验证已启用，请妥善保存本次恢复码。'
    await refreshIdentity()
    await loadSessions()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '验证码校验未通过，请核对手机验证器时间。'
  } finally {
    busy.value = false
  }
}

async function copyRecoveryCodes() {
  if (!recovery.value.length) return
  try {
    await navigator.clipboard.writeText(recovery.value.join('\n'))
    copiedRecovery.value = true
    setTimeout(() => {
      copiedRecovery.value = false
    }, 2500)
  } catch {
    error.value = '浏览器未授权剪贴板访问，请使用下载功能或手动选择复制。'
  }
}

function downloadRecoveryCodes() {
  if (!recovery.value.length) return
  const lines = [
    'Siderfolio 双因素验证 (2FA) 一次性应急恢复码',
    `账号: ${identityUser.value?.email || ''}`,
    `生成时间: ${new Date().toLocaleString('zh-CN')}`,
    '说明: 每个恢复码仅可使用一次，请离线妥善保管。',
    '----------------------------------------',
    ...recovery.value.map((item, idx) => `${String(idx + 1).padStart(2, '0')}. ${item}`),
    '',
  ]
  const blob = new Blob([lines.join('\n')], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `astroagent-recovery-codes-${(identityUser.value?.email || 'account').split('@')[0]}.txt`
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(url)
}

async function changePassword() {
  if (busy.value || !password.value || nextPassword.value.length < 8) return
  busy.value = true
  clearFeedback()
  try {
    const value = await identityRequest('auth/change-password', 'POST', {
      password: password.value,
      code: code.value.trim(),
      new_password: nextPassword.value,
    })
    message.value = value.message
    password.value = ''
    nextPassword.value = ''
    code.value = ''
    clearPrivateBrowserData()
    window.location.replace('/login')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '密码修改未完成，请核对当前密码与验证码。'
  } finally {
    busy.value = false
  }
}

async function revokeSelectedSession() {
  const selected = selectedSession.value
  if (busy.value || !selected || selected.current) return
  busy.value = true
  clearFeedback()
  try {
    const value = await identityRequest('auth/sessions/revoke', 'POST', {
      session_id: selected.id,
    })
    message.value = value.message
    sessions.value = sessions.value.filter(item => item.id !== selected.id)
    selectedSession.value = null
    panel.value = 'sessions'
    await loadSessions()
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('强制退出所选设备未完成，请稍后重试。', 'Failed to sign out the selected device.')
  } finally {
    busy.value = false
  }
}

async function revokeOtherSessions() {
  if (busy.value || otherSessionsCount.value === 0) return
  busy.value = true
  clearFeedback()
  try {
    const value = await identityRequest<RevokeOthersResponse>('auth/sessions/revoke-others', 'POST', {})
    message.value = value.message
    sessions.value = sessions.value.filter(item => item.current)
    panel.value = 'sessions'
    await loadSessions()
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('强制退出其他设备未完成，请稍后重试。', 'Failed to sign out other devices.')
  } finally {
    busy.value = false
  }
}

async function handleLogout() {
  if (busy.value) return
  busy.value = true
  clearFeedback()
  try {
    await logout()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '退出登录失败。'
  } finally {
    busy.value = false
  }
}

const panelTitle = computed(() => ({
  profile: bi('修改用户名', 'Edit Username'),
  password: bi('修改登录密码', 'Change Password'),
  'mfa-enable': recovery.value.length ? bi('保存恢复码', 'Save Recovery Codes') : bi('启用身份验证器', 'Enable Authenticator'),
  'mfa-disable': bi('关闭多因素身份验证', 'Disable MFA'),
  sessions: bi('已登录设备', 'Signed-in Devices'),
  revoke: bi('强制退出所选设备', 'Sign Out Device'),
  'revoke-others': bi('强制退出其他全部设备', 'Sign Out All Other Devices'),
  'delete-account': bi('永久注销账号', 'Permanently Delete Account'),
})[panel.value])

function selectSession(item: SessionInfo) {
  if (busy.value || item.current) return
  selectedSession.value = item
  clearFeedback()
  panel.value = 'revoke'
}

function openRevokeOthers() {
  if (busy.value || otherSessionsCount.value === 0) return
  selectedSession.value = null
  clearFeedback()
  panel.value = 'revoke-others'
}
async function openPanel(value: typeof panel.value) {
  if (busy.value) return
  clearFeedback()
  panel.value = value
  dialogOpen.value = true
  await nextTick()
  dialog.value?.showModal()
  if (value === 'sessions') void loadSessions()
  if (value === 'mfa-enable' && !secret.value && !recovery.value.length) void enrollTotp()
}
function resetSensitiveInputs() {
  confirmCode.value = ''
  password.value = ''; nextPassword.value = ''; code.value = ''
  deleteEmail.value = ''
  secret.value = ''; otpauthUri.value = ''
}

async function deleteOwnAccount() {
  if (busy.value || !deleteEmailMatches.value) return
  busy.value = true
  clearFeedback()
  try {
    await identityRequest('auth/delete-account', 'POST', {
      confirm_email: deleteEmail.value.trim(),
    })
    resetSensitiveInputs()
    identityUser.value = null
    clearPrivateBrowserData()
    closeDialog()
    window.location.replace('/login')
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('账号注销未完成，请核对确认邮箱后重试。', 'Account deletion failed. Check the confirmation email and try again.')
  } finally {
    busy.value = false
  }
}
function closeDialog() { dialog.value?.close() }
function dialogClosed() { dialogOpen.value = false; selectedSession.value = null; resetSensitiveInputs() }
function toggleMfa(event: Event) {
  const enabled = !!identityUser.value?.totp_enabled
  ;(event.target as HTMLInputElement).checked = enabled
  if (busy.value) return
  void openPanel(enabled ? 'mfa-disable' : 'mfa-enable')
}
async function disableMfa() {
  if (busy.value) return
  busy.value = true; clearFeedback()
  try {
    await identityRequest('auth/totp/disable', 'POST', {})
    resetSensitiveInputs(); recovery.value = []
    clearPrivateBrowserData()
    window.location.replace('/login')
  } catch (e) { error.value = e instanceof Error ? e.message : bi('未能关闭身份验证器，请稍后重试。', 'Failed to disable authenticator. Please try again.') }
  finally { busy.value = false }
}
async function loadSessions() {
  if (sessionsLoading.value) return
  sessionsLoading.value = true
  try {
    sessions.value = await identityRequest<SessionInfo[]>('auth/sessions')
    sessionsLoaded.value = true
  } catch (e) { sessionsLoaded.value = false; error.value = e instanceof Error ? e.message : '登录设备读取失败。' }
  finally { sessionsLoading.value = false }
}
onMounted(() => { void loadSessions() })
</script>
<template>
  <div class="account-preferences">
    <SuccessToast v-model:message="message" />
    <StatusNotice v-if="error && !dialogOpen" :title="bi('账号操作未完成', 'Account Action Failed')" :message="error" @dismiss="error = ''" />

    <template v-if="showSecurity">
      <section class="account-preferences-group" aria-labelledby="account-advice-title">
        <h3 id="account-advice-title">{{ bi('安全建议', 'Security Recommendations') }}</h3>
        <div
          class="account-security-advice"
          :class="!identityUser?.totp_enabled || anomalousSessionsCount > 0 ? 'is-warn' : 'is-ok'"
        >
          <div>
            <template v-if="!identityUser?.totp_enabled">
              <strong>{{ bi('建议启用多因素身份验证 (MFA)', 'Enable Multi-Factor Authentication (MFA)') }}</strong>
              <p>{{ bi('开启身份验证器一次性验证码，可有效防止密码泄露导致的未授权登录。', 'Add one-time authenticator codes to protect your account even if your password is compromised.') }}</p>
            </template>
            <template v-else-if="anomalousSessionsCount > 0">
              <strong>{{ bi(`有 ${anomalousSessionsCount} 台设备存在异常登录标记`, `${anomalousSessionsCount} device(s) flagged with unusual sign-in`) }}</strong>
              <p>{{ bi('异常登录已发送提醒邮件且未强制退出。请核对设备详情，如非本人操作请及时强制退出并修改密码。', 'Review flagged sessions below and sign out any unrecognized device.') }}</p>
              <button type="button" class="account-recovery-reminder" @click="openPanel('sessions')">{{ bi('查看并核对登录设备 →', 'Review Signed-in Devices →') }}</button>
            </template>
            <template v-else>
              <strong>{{ bi('当前没有需要处理的安全建议', 'All Security Checks Passed') }}</strong>
              <p>{{ bi('多设备登录状态正常，异常登录将通过邮件及时通知。', 'Active devices look normal. Unusual sign-ins will trigger email alerts.') }}</p>
            </template>
          </div>
          <span class="account-advice-shield" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">
              <path d="M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6z" />
              <path v-if="identityUser?.totp_enabled && anomalousSessionsCount === 0" d="m9 12 2 2 4-4" />
              <path v-else d="M12 8.5v4m0 3.2h.01" />
            </svg>
          </span>
        </div>
      </section>

      <section class="account-preferences-group" aria-labelledby="account-signin-title">
        <h3 id="account-signin-title">{{ bi('登录方式', 'Sign-in Method') }}</h3>
        <div class="settings-row">
          <div><h4>{{ bi('密码', 'Password') }}</h4><p>{{ bi('管理你的登录密码', 'Manage your account password') }}</p></div>
          <button type="button" class="account-value-action" :disabled="busy" @click="openPanel('password')">{{ bi('修改', 'Change') }}<span aria-hidden="true">›</span></button>
        </div>
      </section>

      <section class="account-preferences-group" aria-labelledby="account-mfa-title">
        <h3 id="account-mfa-title">{{ bi('多因素身份验证 (MFA)', 'Multi-Factor Authentication (MFA)') }}</h3>
        <div class="settings-row settings-switch-row">
          <div><h4><label for="account-mfa-switch">{{ bi('身份验证器应用', 'Authenticator App') }}</label></h4><p id="account-mfa-description">{{ bi('使用身份验证器应用生成的一次性验证码', 'Use time-based one-time codes from an authenticator app') }}</p></div>
          <input id="account-mfa-switch" class="settings-switch" type="checkbox" role="switch" :checked="!!identityUser?.totp_enabled" :disabled="busy" aria-describedby="account-mfa-description account-mfa-policy" @change="toggleMfa" />
        </div>
        <p id="account-mfa-policy" class="settings-footnote">{{ bi('开启时需扫码并验证；关闭后所有旧会话会退出，请重新登录。', 'Enabling requires QR verification; disabling signs out all sessions.') }}</p>
        <button v-if="recovery.length" type="button" class="account-recovery-reminder" @click="openPanel('mfa-enable')">{{ bi('查看并保存本次恢复码 →', 'View & Save Recovery Codes →') }}</button>
      </section>

      <section class="account-preferences-group" aria-labelledby="account-sessions-title">
        <h3 id="account-sessions-title">{{ bi('登录设备与会话', 'Devices & Sessions') }}</h3>
        <div class="settings-row">
          <div>
            <h4>{{ bi('已登录设备', 'Signed-in Devices') }}</h4>
            <p>{{ bi('支持多设备同时登录；查看各设备系统、浏览器、IP、位置详情并可强制登出指定设备', 'Inspect active OS, browser, IP, and location details across devices.') }}</p>
          </div>
          <div class="account-sessions-entry">
            <span v-if="anomalousSessionsCount > 0" class="ui-pill ui-pill-warning">{{ bi('含异常登录', 'Unusual Sign-in') }}</span>
            <button type="button" class="account-value-action" :disabled="busy" @click="openPanel('sessions')">
              {{ sessionsLoading ? bi('正在读取…', 'Loading…') : sessionsLoaded ? bi(`${sessions.length} 台设备`, `${sessions.length} Devices`) : bi('查看设备', 'View Devices') }}<span aria-hidden="true">›</span>
            </button>
          </div>
        </div>
        <div class="settings-row">
          <div><h4>{{ bi('退出当前登录', 'Sign Out Current Device') }}</h4><p>{{ bi('仅结束当前设备上的 Siderfolio 登录会话，其他设备不受影响', 'Sign out only on this device; other devices stay signed in.') }}</p></div>
          <button type="button" :disabled="busy" @click="handleLogout">{{ bi('退出登录', 'Sign Out') }}</button>
        </div>
        <p class="settings-footnote">{{ bi('异常登录（如异地登录、新网络或新设备登录）会向您的邮箱发送包含登录详情的安全提醒，不会自动强制下线任何设备。', 'Unusual sign-ins trigger email alerts without automatically revoking devices.') }}</p>
      </section>
    </template>

    <template v-if="showAccount">
      <section class="account-preferences-group" aria-labelledby="account-details-title">
        <h3 id="account-details-title">{{ bi('详情', 'Account Details') }}</h3>
        <div class="settings-row">
          <div><h4>{{ bi('用户名', 'Username') }}</h4><p>{{ bi('你在科研工作台中的显示名称', 'Your display name in the research workbench') }}</p></div>
          <div class="account-name-value"><span>{{ displayName }}</span><button type="button" class="account-edit-button" :aria-label="bi('编辑用户名', 'Edit username')" :data-tooltip="bi('编辑用户名', 'Edit username')" :disabled="busy" @click="openPanel('profile')"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m16 3 5 5-12 12H4v-5zM14 5l5 5" /></svg></button></div>
        </div>
        <div class="settings-row">
          <div><h4>{{ bi('电子邮箱', 'Email') }}</h4><p>{{ bi('用于登录和接收账号安全通知', 'Used for sign-in and security notifications') }}</p></div>
          <span class="account-detail-value">{{ identityUser?.email }}</span>
        </div>
        <div class="settings-row">
          <div><h4>{{ bi('账户身份', 'Role') }}</h4><p>{{ bi('当前账号在工作台中的权限级别', 'Permission level for this account') }}</p></div>
          <span class="account-detail-value">{{ identityUser?.admin ? bi('管理员', 'Administrator') : bi('普通用户', 'Standard User') }}</span>
        </div>
        <div class="settings-row">
          <div><h4>{{ bi('多因素验证', 'MFA Status') }}</h4><p>{{ bi('账号登录的双重验证状态', 'Two-factor authentication status for sign-in') }}</p></div>
          <span class="account-detail-value">{{ identityUser?.totp_enabled ? bi('已启用', 'Enabled') : bi('未启用', 'Disabled') }}</span>
        </div>
      </section>

      <section class="account-preferences-group" aria-labelledby="account-close-title">
        <h3 id="account-close-title">{{ bi('注销账号', 'Delete Account') }}</h3>
        <div class="settings-row">
          <div>
            <h4>{{ bi('永久注销当前账号', 'Permanently Delete Account') }}</h4>
            <p>{{ bi('注销后将同步永久删除你的账号资料、全部会话、科研项目、知识库文档、绘图与计算任务、文献收藏、头像及反馈记录，且无法恢复。', 'Permanently erases your account along with all conversations, projects, knowledge docs, plots, compute tasks, literature, avatar, and feedback. This cannot be undone.') }}</p>
          </div>
          <button type="button" class="button-danger" :disabled="busy" @click="openPanel('delete-account')">
            {{ bi('注销账号', 'Delete Account') }}
          </button>
        </div>
        <p class="settings-footnote">{{ bi('若你是系统当前最后一位有效管理员，需先授予其他账号管理员权限后方可注销。', 'If you are the last active administrator, grant admin rights to another account before closing yours.') }}</p>
      </section>
    </template>

    <dialog ref="dialog" class="project-dialog account-preferences-dialog" :class="{ 'account-dialog-wide': panel === 'sessions' || panel === 'mfa-enable' }" aria-labelledby="account-panel-title" @close="dialogClosed" @cancel="busy && $event.preventDefault()">
      <header class="account-dialog-heading"><h2 id="account-panel-title">{{ panelTitle }}</h2><button type="button" class="account-dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="closeDialog">×</button></header>
      <StatusNotice v-if="error && dialogOpen" :title="bi('操作未完成', 'Action Failed')" :message="error" @dismiss="error = ''" />

      <form v-if="panel === 'profile'" class="identity-form" @submit.prevent="saveProfile">
        <label>{{ bi('用户名', 'Username') }}<input v-model="usernameDraft" type="text" autocomplete="nickname" maxlength="32" required :disabled="busy" /></label>
        <p class="settings-footnote">{{ bi('1–32 个字符，用于工作台与个人菜单。', '1–32 characters for workbench display.') }}</p>
        <div class="project-actions"><button type="button" :disabled="busy" @click="closeDialog">{{ bi('取消', 'Cancel') }}</button><button class="button-primary" :disabled="busy || !usernameDraft.trim()">{{ busy ? bi('正在保存…', 'Saving…') : bi('保存用户名', 'Save Username') }}</button></div>
      </form>
      <form v-else-if="panel === 'password'" class="identity-form" @submit.prevent="changePassword">
        <p>{{ bi('修改后所有旧会话会退出，请使用新密码重新登录。', 'All active sessions will be signed out after changing your password.') }}</p>
        <label>{{ bi('当前密码', 'Current Password') }}<input v-model="password" type="password" autocomplete="current-password" maxlength="128" required :disabled="busy" /></label>
        <label>{{ bi('新密码（至少 8 位）', 'New Password (min 8 chars)') }}<input v-model="nextPassword" type="password" autocomplete="new-password" minlength="8" maxlength="128" required :disabled="busy" /></label>
        <label v-if="identityUser?.totp_enabled">{{ bi('验证码或恢复码', 'Verification or Recovery Code') }}<input v-model="code" type="text" autocomplete="one-time-code" maxlength="80" required :disabled="busy" /></label>
        <div class="project-actions"><button type="button" :disabled="busy" @click="closeDialog">{{ bi('取消', 'Cancel') }}</button><button class="button-primary" :disabled="busy || !password || nextPassword.length < 8 || (!!identityUser?.totp_enabled && !code.trim())">{{ busy ? bi('正在修改…', 'Updating…') : bi('修改密码并退出', 'Update Password & Sign Out') }}</button></div>
      </form>

      <template v-else-if="panel === 'mfa-enable'">
        <div v-if="recovery.length" class="account-recovery-workbench">
          <p>{{ bi('恢复码仅显示一次。每个恢复码只能使用一次，请离线保存；不要与他人分享。', 'Recovery codes are shown once. Save them securely offline; each works once.') }}</p>
          <div class="account-recovery-grid" role="list" :aria-label="bi('一次性恢复码', 'One-time recovery codes')"><div v-for="(item, idx) in recovery" :key="item" class="account-recovery-chip" role="listitem"><span class="account-recovery-index">{{ String(idx + 1).padStart(2, '0') }}</span><code>{{ item }}</code></div></div>
          <div class="project-actions"><button type="button" @click="copyRecoveryCodes">{{ copiedRecovery ? bi('已复制', 'Copied') : bi('复制恢复码', 'Copy Codes') }}</button><button type="button" @click="downloadRecoveryCodes">{{ bi('下载恢复码', 'Download') }}</button><button type="button" class="button-primary" @click="recovery = []; closeDialog()">{{ bi('我已保存', 'I Saved Them') }}</button></div>
        </div>
        <form v-else-if="secret" class="identity-form" @submit.prevent="confirmTotp">
          <p>{{ bi('在手机身份验证器中扫描二维码，再输入 6 位验证码完成启用。', 'Scan the QR code in your authenticator app and enter the 6-digit code.') }}</p>
          <div class="account-mfa-setup">
            <div class="account-mfa-qr"><svg v-if="qrCode" :viewBox="'0 0 ' + qrCode.viewBoxSize + ' ' + qrCode.viewBoxSize" role="img" :aria-label="bi('身份验证器绑定二维码', 'Authenticator QR code')" shape-rendering="crispEdges"><rect width="100%" height="100%" fill="#fff" /><path :d="qrCode.path" fill="#183228" /></svg><p class="settings-footnote">{{ bi('10 分钟内有效，请勿分享', 'Expires in 10 minutes') }}</p></div>
            <div class="account-mfa-verify"><p>{{ bi('支持标准 TOTP 验证器，如 Microsoft Authenticator、Google Authenticator。', 'Supports standard TOTP apps such as Google or Microsoft Authenticator.') }}</p><details class="account-manual-key"><summary>{{ bi('无法扫码？手动输入密钥', 'Enter key manually') }}</summary><code>{{ secret }}</code><p>{{ bi('基于时间，30 秒周期，6 位验证码。', 'Time-based, 30s period, 6 digits.') }}</p></details><label for="totp-confirm-code">{{ bi('6 位动态验证码', '6-Digit Code') }}</label><input id="totp-confirm-code" ref="confirmCodeInput" v-model="confirmCode" type="text" inputmode="numeric" pattern="[0-9]{6}" autocomplete="one-time-code" minlength="6" maxlength="6" required :disabled="busy" /></div>
          </div>
          <div class="project-actions"><button type="button" :disabled="busy" @click="cancelTotpEnroll">{{ bi('取消', 'Cancel') }}</button><button class="button-primary" :disabled="busy || !/^[0-9]{6}$/.test(confirmCode.trim())">{{ busy ? bi('正在验证…', 'Verifying…') : bi('验证并启用', 'Verify & Enable') }}</button></div>
        </form>
        <div v-else class="identity-form">
          <p v-if="busy" role="status">{{ bi('正在生成身份验证器二维码…', 'Generating authenticator QR code…') }}</p>
          <p v-else>{{ bi('未能生成身份验证器二维码，可重试或关闭弹窗。', 'Could not generate the authenticator QR code. Retry or close this dialog.') }}</p>
          <div class="project-actions">
            <button type="button" :disabled="busy" @click="closeDialog">{{ bi('取消', 'Cancel') }}</button>
            <button v-if="!busy" type="button" class="button-primary" @click="enrollTotp">{{ bi('重新生成二维码', 'Retry QR Code') }}</button>
          </div>
        </div>
      </template>
      <form v-else-if="panel === 'mfa-disable'" class="identity-form" @submit.prevent="disableMfa">
        <p>{{ bi('关闭后登录将不再要求动态验证码，现有恢复码会失效，所有旧会话会退出。', 'Disabling MFA invalidates recovery codes and signs out all sessions.') }}</p>
        <div class="project-actions"><button type="button" :disabled="busy" @click="closeDialog">{{ bi('取消', 'Cancel') }}</button><button class="button-danger" :disabled="busy">{{ busy ? bi('正在关闭…', 'Disabling…') : bi('关闭 MFA 并退出', 'Disable MFA & Sign Out') }}</button></div>
      </form>
      <div v-else-if="panel === 'sessions'" class="account-session-detail">
        <div class="account-session-toolbar">
          <span class="small muted">
            {{ sessionsLoaded ? bi(`共 ${sessions.length} 台设备在线${otherSessionsCount > 0 ? `（含其他 ${otherSessionsCount} 台）` : '（仅当前设备）'}`, `${sessions.length} active device(s)`) : bi('正在同步登录设备…', 'Syncing devices…') }}
          </span>
          <div v-if="otherSessionsCount > 0" class="account-session-toolbar-actions">
            <button
              type="button"
              class="button-danger"
              :disabled="busy || sessionsLoading"
              @click="openRevokeOthers"
            >
              {{ bi('退出其他全部设备', 'Sign Out Others') }}
            </button>
          </div>
        </div>
        <p v-if="sessionsLoading && !sessions.length" role="status" class="small muted">{{ bi('正在读取登录设备详情…', 'Loading device details…') }}</p>
        <div v-else-if="sessionsLoaded && sessions.length" class="account-session-list">
          <article
            v-for="item in sessions"
            :key="item.id"
            class="account-device-card"
            :class="{ 'is-current': item.current, 'is-anomalous': item.is_anomalous }"
          >
            <div class="account-device-head">
              <span class="account-device-icon" aria-hidden="true">
                <svg v-if="item.device_type === 'mobile'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="7" y="2.5" width="10" height="19" rx="2.2" />
                  <path d="M11 18.5h2" />
                </svg>
                <svg v-else-if="item.device_type === 'tablet'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="4" y="3" width="16" height="18" rx="2.2" />
                  <path d="M11 18h2" />
                </svg>
                <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="3" y="4" width="18" height="12" rx="2" />
                  <path d="M8 20h8M12 16v4" />
                </svg>
              </span>
              <div class="account-device-title-wrap">
                <h4>{{ deviceTitle(item) }}</h4>
                <div class="ui-pill-list">
                  <span v-if="item.current" class="ui-pill ui-pill-success">{{ bi('当前设备', 'Current') }}</span>
                  <span class="ui-pill ui-pill-neutral">{{ deviceTypeLabel(item) }}</span>
                  <span v-if="item.mfa_verified" class="ui-pill ui-pill-accent">{{ bi('已通过 MFA', 'MFA Verified') }}</span>
                  <span
                    v-for="reason in item.anomaly_reasons || []"
                    :key="reason"
                    class="ui-pill ui-pill-warning"
                  >
                    {{ anomalyTagLabel(reason) }}
                  </span>
                </div>
              </div>
              <span v-if="item.current" class="ui-pill ui-pill-success account-device-status">{{ bi('当前使用', 'In Use') }}</span>
              <button
                v-else
                type="button"
                class="button-danger account-device-revoke"
                :disabled="busy || sessionsLoading"
                :aria-label="bi(`强制退出 ${deviceTitle(item)}`, `Sign out ${deviceTitle(item)}`)"
                @click="selectSession(item)"
              >
                {{ bi('强制退出', 'Sign Out') }}
              </button>
            </div>
            <dl class="account-device-meta">
              <div>
                <dt>{{ bi('系统与浏览器', 'OS & Browser') }}</dt>
                <dd>{{ systemBrowserSummary(item) }}</dd>
              </div>
              <div>
                <dt>{{ bi('登录位置与 IP', 'Location & IP') }}</dt>
                <dd>
                  <span>{{ item.login_location || bi('位置未记录', 'Unknown') }}</span>
                  <code v-if="item.login_ip" class="account-device-ip">{{ item.login_ip }}</code>
                </dd>
              </div>
              <div v-if="hasNetworkChanged(item)">
                <dt>{{ bi('最近活动网络', 'Latest Network') }}</dt>
                <dd>
                  <span>{{ item.last_location || bi('位置未记录', 'Unknown') }}</span>
                  <code v-if="item.last_ip" class="account-device-ip">{{ item.last_ip }}</code>
                </dd>
              </div>
              <div>
                <dt>{{ bi('登录时间（北京时间）', 'Signed In (CST)') }}</dt>
                <dd class="tabular">{{ formatBeijing(item.created_at) }}</dd>
              </div>
              <div>
                <dt>{{ bi('最近活动', 'Last Active') }}</dt>
                <dd class="tabular">{{ formatRelative(item.last_seen) }} · {{ formatBeijing(item.last_seen) }}</dd>
              </div>
            </dl>
            <details v-if="item.user_agent" class="account-device-ua">
              <summary>{{ bi('原始浏览器标识 (User-Agent)', 'User-Agent') }}</summary>
              <code>{{ item.user_agent }}</code>
            </details>
          </article>
        </div>
        <p v-else-if="sessionsLoaded">{{ bi('没有读取到有效登录设备。', 'No active sessions found.') }}</p>
        <p class="settings-footnote">{{ bi('支持多设备同时登录；当前设备不能在此强退，其他设备可单独或一键强制退出。检测到异地、新网络或新设备登录时会发邮件告知，不会自动强制下线。', 'Multiple devices are supported. Other devices can be revoked individually or all at once.') }}</p>
      </div>
      <form v-else-if="panel === 'revoke'" class="identity-form" @submit.prevent="revokeSelectedSession">
        <p>{{ bi('仅强制退出所选设备，当前设备及其他已登录设备保持在线。', 'Sign out only the selected device.') }}</p>
        <div v-if="selectedSession" class="account-revoke-preview">
          <strong>{{ deviceTitle(selectedSession) }}</strong>
          <p>{{ bi('系统与浏览器', 'OS & Browser') }}: {{ systemBrowserSummary(selectedSession) }}</p>
          <p>{{ bi('登录位置与 IP', 'Location & IP') }}: {{ selectedSession.login_location || bi('位置未记录', 'Unknown') }}<template v-if="selectedSession.login_ip"> · <code>{{ selectedSession.login_ip }}</code></template></p>
          <p>{{ bi('登录时间', 'Signed In') }}: {{ formatBeijing(selectedSession.created_at) }}</p>
        </div>
        <div class="project-actions"><button type="button" :disabled="busy" @click="panel = 'sessions'; selectedSession = null; clearFeedback()">{{ bi('取消', 'Cancel') }}</button><button class="button-danger" :disabled="busy || !selectedSession || !!selectedSession.current">{{ busy ? bi('正在退出…', 'Signing Out…') : bi('确认强制退出', 'Confirm Sign Out') }}</button></div>
      </form>
      <form v-else-if="panel === 'revoke-others'" class="identity-form" @submit.prevent="revokeOtherSessions">
        <p>{{ bi(`将强制退出除当前设备外的其余 ${otherSessionsCount} 台已登录设备，当前设备保持登录。`, `Sign out ${otherSessionsCount} other device(s)? Current device stays active.`) }}</p>
        <div class="project-actions"><button type="button" :disabled="busy" @click="panel = 'sessions'; clearFeedback()">{{ bi('取消', 'Cancel') }}</button><button class="button-danger" :disabled="busy || otherSessionsCount === 0">{{ busy ? bi('正在退出…', 'Signing Out…') : bi(`退出其他 ${otherSessionsCount} 台设备`, `Sign Out ${otherSessionsCount} Device(s)`) }}</button></div>
      </form>
      <form v-else-if="panel === 'delete-account'" class="identity-form" @submit.prevent="deleteOwnAccount">
        <p class="notice danger">{{ bi('此操作不可撤销。确认后将立即注销当前账号，并同步清空该账号下的全部会话、项目、知识库文件、文献库、绘图、模拟任务与本地存储文件。', 'This action is irreversible. Your account and all conversations, projects, documents, literature, plots, compute tasks, and local files will be permanently erased.') }}</p>
        <label>
          {{ bi('输入当前账号邮箱以确认', 'Type your account email to confirm') }}
          <input
            v-model="deleteEmail"
            type="email"
            autocomplete="off"
            :placeholder="identityUser?.email || ''"
            maxlength="254"
            required
            :disabled="busy"
          />
        </label>
        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialog">{{ bi('取消', 'Cancel') }}</button>
          <button
            type="submit"
            class="button-danger"
            :disabled="busy || !deleteEmailMatches"
          >
            {{ busy ? bi('正在注销并清理数据…', 'Deleting account & data…') : bi('确认永久注销账号', 'Permanently Delete Account') }}
          </button>
        </div>
      </form>
    </dialog>
  </div>
</template>
