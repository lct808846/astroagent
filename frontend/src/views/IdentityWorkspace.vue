<script setup lang="ts">
import { startPage } from '../stores/workspacePreferences'
import '../identity.css'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import BrandMark from '../components/BrandMark.vue'
import StatusNotice from '../components/StatusNotice.vue'
import { BRAND } from '../i18n/brand'
import { identityError, identityRequest, identityUser, logout, refreshIdentity, safeReturn } from '../identity-state'
import { useAppearance } from '../stores/appearance'
import { useI18n } from '../stores/locale'
import type { ApplicationStatusResponse } from '../types'

const route = useRoute(), router = useRouter()
const appearance = useAppearance()
const { locale, t, bi, setLocale } = useI18n()
const isDark = computed(() => appearance.resolvedPreset.mode === 'dark')

function toggleLightDark(event?: MouseEvent) {
  appearance.setTheme(isDark.value ? appearance.lightTheme : appearance.darkTheme, event)
}
const email = ref(''), inviteCode = ref(''), applicantNote = ref(''), username = ref(''), password = ref(''), confirmPassword = ref(''), code = ref('')
const showPassword = ref(false), showConfirmPassword = ref(false)
const busy = ref(false), error = ref(''), message = ref(''), resentNotice = ref('')
const pendingReviewEmail = ref('')
const appStatus = ref<ApplicationStatusResponse | null>(null)
const errorField = ref<'email' | 'invite' | 'username' | 'password' | 'confirm' | 'code' | ''>('')
const setupToken = ref(''), linkToken = ref('')
const loginStep = ref<'email' | 'invite' | 'password' | 'code'>('email')
const totpRequired = ref(false)
const resendCooldown = ref(0)
let cooldownTimer: ReturnType<typeof setInterval> | null = null
let authChannel: BroadcastChannel | null = null
const inviteInput = ref<HTMLInputElement | null>(null)
const passwordInput = ref<HTMLInputElement | null>(null)
const codeInput = ref<HTMLInputElement | null>(null)

const mode = computed(() => ['activate', 'resend', 'forgot-password', 'reset-password', 'application-status'].includes(route.path.slice(1)) ? route.path.slice(1) : 'login')
const inviteMode = computed(() => mode.value === 'login' && loginStep.value === 'invite')
const statusLookupMode = computed(() => mode.value === 'application-status')
const title = computed(() => {
  if (pendingReviewEmail.value) return t('auth.title.pendingReview')
  if (statusLookupMode.value) return t('auth.title.applicationStatus')
  if (message.value) return ['activate', 'reset-password'].includes(mode.value) ? t('auth.title.passwordDone') : t('auth.title.checkInbox')
  if (mode.value === 'activate' && setupToken.value) return t('auth.title.activateSetup')
  if (inviteMode.value) return t('auth.title.invite')
  if (mode.value === 'activate') return t('auth.title.activate')
  if (mode.value === 'resend') return t('auth.title.resend')
  if (mode.value === 'forgot-password') return t('auth.title.forgot')
  if (mode.value === 'reset-password') return t('auth.title.reset')
  return t('auth.title.login')
})
const statusText = computed(() => {
  if (!message.value) return ''
  if (['login', 'resend', 'forgot-password'].includes(mode.value)) {
    return email.value
      ? bi(`已发送至 ${email.value}`, `Sent to ${email.value}`)
      : bi('邮件已发送', 'Email sent')
  }
  return message.value
})
const emailMode = computed(() => (mode.value === 'login' && loginStep.value === 'email') || ['resend', 'forgot-password'].includes(mode.value) || (statusLookupMode.value && !appStatus.value && !identityUser.value))
const passwordMode = computed(() => (mode.value === 'login' && loginStep.value === 'password') || mode.value === 'reset-password' || !!setupToken.value || (statusLookupMode.value && !appStatus.value && !identityUser.value))
const codeMode = computed(() => mode.value === 'login' && loginStep.value === 'code')

// With the out-in transition, the next pane mounts only after the old one leaves.
watch([inviteInput, passwordInput, codeInput], ([invite, password, code]) => {
  if (mode.value !== 'login') return
  const field = loginStep.value === 'invite' ? invite
    : loginStep.value === 'password' ? password
      : loginStep.value === 'code' ? code : null
  field?.focus()
}, { flush: 'post' })

function clearCooldown() {
  if (cooldownTimer) { clearInterval(cooldownTimer); cooldownTimer = null }
  resendCooldown.value = 0
}
function startCooldown(seconds = 60) {
  clearCooldown()
  resendCooldown.value = seconds
  cooldownTimer = setInterval(() => {
    if (resendCooldown.value <= 1) clearCooldown()
    else resendCooldown.value -= 1
  }, 1000)
}
async function enterPasswordStep(targetEmail: string, totp = false) {
  clearCooldown()
  if (route.path !== '/login') await router.replace('/login')
  error.value = ''; errorField.value = ''; message.value = ''; resentNotice.value = ''
  inviteCode.value = ''; password.value = ''; confirmPassword.value = ''; code.value = ''
  showPassword.value = false; showConfirmPassword.value = false
  setupToken.value = ''; linkToken.value = ''
  if (targetEmail) email.value = targetEmail
  totpRequired.value = totp
  loginStep.value = 'password'
}
function onStorageSignal(event: StorageEvent) {
  if (event.key === 'astroagent.identity.logged_in' && event.newValue) {
    window.location.replace(safeReturn(route.query.next ?? startPage()))
    return
  }
  if (event.key !== 'astroagent.identity.password_ready' || !event.newValue) return
  try {
    const data = JSON.parse(event.newValue) as { email?: string; totp_enabled?: boolean }
    void enterPasswordStep(data.email || email.value, Boolean(data.totp_enabled))
  } catch { /* ignore malformed storage event */ }
}
onMounted(() => {
  window.addEventListener('storage', onStorageSignal)
  if (typeof BroadcastChannel !== 'undefined') {
    authChannel = new BroadcastChannel('astroagent.identity.channel')
    authChannel.onmessage = (event: MessageEvent<{ type?: string; email?: string; totp_enabled?: boolean }>) => {
      if (event.data?.type === 'logged_in') {
        window.location.replace(safeReturn(route.query.next ?? startPage()))
      } else if (event.data?.type === 'password_ready') {
        window.focus()
        setTimeout(() => window.focus(), 120)
        void enterPasswordStep(event.data.email || email.value, Boolean(event.data.totp_enabled))
      }
    }
  }
})
onBeforeUnmount(() => {
  clearCooldown()
  window.removeEventListener('storage', onStorageSignal)
  authChannel?.close()
  authChannel = null
})
function resetToEmail() {
  error.value = ''; errorField.value = ''; message.value = ''; resentNotice.value = ''; pendingReviewEmail.value = ''; appStatus.value = null; inviteCode.value = ''; applicantNote.value = ''; password.value = ''; confirmPassword.value = ''; code.value = ''
  showPassword.value = false; showConfirmPassword.value = false
  loginStep.value = 'email'; totpRequired.value = false; clearCooldown()
  if (route.path !== '/login') void router.push('/login')
}
async function loadApplicationStatus() {
  if (!identityUser.value) return
  busy.value = true; error.value = ''
  try {
    appStatus.value = await identityRequest<ApplicationStatusResponse>('auth/application-status')
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('无法获取申请状态。', 'Unable to load application status.')
  } finally {
    busy.value = false
  }
}
function appStatusLabel(status: ApplicationStatusResponse['status']) {
  if (status === 'pending_review') return bi('待管理员审核', 'Pending Admin Review')
  if (status === 'approved') return bi('审核已通过', 'Approved')
  if (status === 'rejected') return bi('申请未通过', 'Rejected')
  return bi('待验证邮箱', 'Pending Email Verification')
}
function formatStatusDate(raw?: string | null) {
  if (!raw) return '—'
  const date = new Date(raw)
  if (Number.isNaN(date.getTime())) return raw
  return date.toLocaleString(locale.value === 'en' ? 'en-US' : 'zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}
async function enterWorkbenchFromStatus() {
  await refreshIdentity()
  window.location.replace('/workbench')
}
async function resendInline() {
  if (busy.value || resendCooldown.value > 0 || !email.value) return
  busy.value = true; error.value = ''; errorField.value = ''; resentNotice.value = ''
  try {
    const endpoint = mode.value === 'forgot-password' ? 'auth/forgot-password' : 'auth/resend'
    await identityRequest(endpoint, 'POST', { email: email.value, request_id: crypto.randomUUID() })
    resentNotice.value = bi('已重新发送', 'Email resent')
    startCooldown(60)
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('操作未完成。', 'Operation did not complete.')
  } finally {
    busy.value = false
  }
}
watch(() => route.fullPath, () => {
  error.value = ''; errorField.value = ''; message.value = ''; resentNotice.value = ''; pendingReviewEmail.value = ''; inviteCode.value = ''; applicantNote.value = ''; password.value = ''; confirmPassword.value = ''; code.value = ''; setupToken.value = ''
  showPassword.value = false; showConfirmPassword.value = false
  if (route.path !== '/login') { loginStep.value = 'email'; totpRequired.value = false }
  if (route.path !== '/application-status') { appStatus.value = null }
  clearCooldown()
  linkToken.value = new URLSearchParams(window.location.hash.slice(1)).get('token') || ''
  if (window.location.hash) window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search)
  if (route.path === '/application-status' && identityUser.value) {
    void loadApplicationStatus()
  }
}, { immediate: true })
watch(identityUser, current => {
  if (route.path === '/application-status' && current && !appStatus.value) {
    void loadApplicationStatus()
  }
})
async function submit() {
  if (busy.value) return
  error.value = ''; errorField.value = ''; resentNotice.value = ''
  if (emailMode.value) {
    const trimmed = email.value.trim()
    if (!trimmed) { error.value = bi('请输入邮箱地址', 'Please enter your email address'); errorField.value = 'email'; return }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) { error.value = bi('请输入有效的邮箱地址', 'Please enter a valid email address'); errorField.value = 'email'; return }
    email.value = trimmed
  }
  if (inviteMode.value) {
    const trimmedInvite = inviteCode.value.trim()
    if (!trimmedInvite) {
      error.value = bi('请输入邀请码', 'Please enter your invite code')
      errorField.value = 'invite'
      return
    }
    inviteCode.value = trimmedInvite
  }
  if (passwordMode.value) {
    if (mode.value === 'activate') {
      const trimmedName = username.value.trim()
      if (!trimmedName) {
        error.value = bi('请输入用户名', 'Please enter a username')
        errorField.value = 'username'
        return
      }
      if (trimmedName.length > 32) {
        error.value = bi('用户名不能超过 32 个字符', 'Username cannot exceed 32 characters')
        errorField.value = 'username'
        return
      }
      username.value = trimmedName
    }
    if (!password.value) {
      error.value = (mode.value === 'login' || statusLookupMode.value) ? bi('请输入密码', 'Please enter your password') : bi('请输入新密码', 'Please enter a new password')
      errorField.value = 'password'
      return
    }
    if (mode.value !== 'login' && !statusLookupMode.value) {
      if (password.value.length < 8) {
        error.value = bi('密码至少 8 位', 'Password must be at least 8 characters')
        errorField.value = 'password'
        return
      }
      if (!confirmPassword.value) {
        error.value = bi('请确认密码', 'Please confirm your password')
        errorField.value = 'confirm'
        return
      }
      if (password.value !== confirmPassword.value) {
        error.value = bi('两次密码不一致', 'Passwords do not match')
        errorField.value = 'confirm'
        return
      }
    }
  }
  if (codeMode.value && !code.value.trim()) {
    error.value = bi('请输入验证码', 'Please enter your verification code')
    errorField.value = 'code'
    return
  }
  busy.value = true; message.value = ''
  try {
    if (mode.value === 'login' && loginStep.value === 'email') {
      const value = await identityRequest<{ action: string; totp_enabled?: boolean; message?: string; cooldown?: number }>('auth/continue', 'POST', { email: email.value, request_id: crypto.randomUUID() })
      if (value.action === 'login') {
        loginStep.value = 'password'
        totpRequired.value = Boolean(value.totp_enabled)
      } else if (value.action === 'invite_required') {
        error.value = ''; errorField.value = ''; inviteCode.value = ''
        loginStep.value = 'invite'
      } else {
        message.value = value.message || bi('验证邮件已发送。', 'Verification email sent.')
        startCooldown(value.cooldown ?? 60)
      }
    } else if (statusLookupMode.value) {
      appStatus.value = await identityRequest<ApplicationStatusResponse>('auth/application-status', 'POST', {
        email: email.value,
        password: password.value,
      })
      password.value = ''
    } else if (mode.value === 'login' && loginStep.value === 'invite') {
      const value = await identityRequest<{ action?: string; message?: string; cooldown?: number }>('auth/register', 'POST', {
        email: email.value,
        request_id: crypto.randomUUID(),
        invite_code: inviteCode.value.trim(),
        note: applicantNote.value.trim(),
      })
      message.value = value.message || bi('验证邮件已发送，请查收邮件并按提示继续操作。', 'Verification email sent. Please check your inbox.')
      startCooldown(value.cooldown ?? 60)
    } else if (mode.value === 'login') {
      const value = await identityRequest<{ action?: string; message?: string; approval_status?: string }>('auth/login', 'POST', {
        email: email.value,
        password: password.value,
        code: loginStep.value === 'code' ? code.value : '',
      })
      if (value.action === 'totp_required') {
        error.value = ''; errorField.value = ''; code.value = ''
        totpRequired.value = true
        loginStep.value = 'code'
        return
      }
      if (value.action === 'application_status') {
        await refreshIdentity()
        await router.replace('/application-status')
        return
      }
      await refreshIdentity()
      authChannel?.postMessage({ type: 'logged_in', ts: Date.now() })
      try {
        localStorage.setItem('astroagent.identity.logged_in', String(Date.now()))
        localStorage.removeItem('astroagent.identity.logged_in')
      } catch { /* ignore storage quota errors */ }
      window.location.replace(safeReturn(route.query.next ?? startPage()))
    } else if (mode.value === 'activate' && !setupToken.value) {
      const value = await identityRequest<{ setup_token: string }>('auth/activate/confirm', 'POST', { token: linkToken.value })
      linkToken.value = ''; setupToken.value = value.setup_token
    } else if (mode.value === 'activate' || mode.value === 'reset-password') {
      const value = await identityRequest<{ message: string; email?: string; totp_enabled?: boolean; approval_status?: string }>('auth/' + (mode.value === 'activate' ? 'activate/complete' : 'reset-password'), 'POST', {
        token: setupToken.value || linkToken.value,
        password: password.value,
        ...(mode.value === 'activate' ? { username: username.value.trim() } : {}),
      })
      if (mode.value === 'activate' && value.approval_status === 'pending_review') {
        pendingReviewEmail.value = value.email || email.value
        email.value = pendingReviewEmail.value
        setupToken.value = ''
        return
      }
      const payload = { type: 'password_ready', email: value.email || email.value, totp_enabled: Boolean(value.totp_enabled), ts: Date.now() }
      authChannel?.postMessage(payload)
      try {
        localStorage.setItem('astroagent.identity.password_ready', JSON.stringify(payload))
        localStorage.removeItem('astroagent.identity.password_ready')
      } catch { /* ignore storage quota errors */ }
      window.close()
      await enterPasswordStep(payload.email, payload.totp_enabled)
    } else {
      const value = await identityRequest('auth/' + mode.value, 'POST', { email: email.value, request_id: crypto.randomUUID() })
      message.value = value.message
      startCooldown(60)
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('操作未完成。', 'Operation did not complete.')
    if (inviteMode.value) errorField.value = 'invite'
    else if (emailMode.value) errorField.value = 'email'
    else if (codeMode.value) errorField.value = 'code'
    else if (passwordMode.value) errorField.value = 'password'
  }
  finally { busy.value = false }
}
</script>

<template>
  <main class="auth-screen" :class="{ 'is-dark': isDark }">
    <div class="auth-cosmos" aria-hidden="true">
      <div class="auth-grid-mesh" />
      <div class="auth-aurora auth-aurora-a" />
      <div class="auth-aurora auth-aurora-b" />
      <div class="auth-aurora auth-aurora-c" />

      <div class="auth-astrolabe">
        <svg viewBox="0 0 760 540" fill="none">
          <circle cx="380" cy="270" r="204" class="auth-ring-outer" />
          <circle cx="380" cy="270" r="142" class="auth-ring-inner" />
          <ellipse
            cx="380"
            cy="270"
            rx="288"
            ry="102"
            transform="rotate(-18 380 270)"
            class="auth-orbit-tilt"
          />
        </svg>
      </div>

      <div class="auth-starfield">
        <span class="auth-mote am1" />
        <span class="auth-mote am2" />
        <span class="auth-mote am3" />
        <span class="auth-mote am4" />
        <span class="auth-mote am5" />
        <span class="auth-mote am6" />
      </div>
    </div>

    <!-- Full-Width DeepSeek-Style Top Header Matching Homepage -->
    <header class="auth-topbar">
      <div class="auth-nav-left">
        <RouterLink to="/" class="auth-brand">
          <span class="auth-brand-icon" aria-hidden="true">
            <BrandMark variant="mono" :size="23" />
          </span>
          <span class="auth-brand-name">{{ bi(BRAND.productName, BRAND.productNameEn) }}</span>
        </RouterLink>
        <span class="auth-nav-divider" aria-hidden="true" />
        <RouterLink to="/" class="auth-home-link">
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M12.5 8h-9M7.25 4.25 3.5 8l3.75 3.75" />
          </svg>
          <span>{{ t('auth.backHome') }}</span>
        </RouterLink>
      </div>

      <div class="auth-nav-right">
        <div
          class="auth-lang-pill"
          :class="{ 'is-en': locale === 'en' }"
          role="group"
          :aria-label="t('lang.switchAria')"
        >
          <span class="auth-lang-slider" aria-hidden="true" />
          <button type="button" :aria-pressed="locale === 'zh-CN'" @click="setLocale('zh-CN')">
            {{ t('lang.zhShort') }}
          </button>
          <button type="button" :aria-pressed="locale === 'en'" @click="setLocale('en')">
            {{ t('lang.enShort') }}
          </button>
        </div>

        <button
          type="button"
          class="auth-theme-btn"
          :aria-label="isDark ? t('home.theme.toLight') : t('home.theme.toDark')"
          :title="isDark ? t('home.theme.toLight') : t('home.theme.toDark')"
          @click="toggleLightDark($event)"
        >
          <svg v-if="isDark" viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2.5v2M12 19.5v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2.5 12h2M19.5 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
          </svg>
          <svg v-else viewBox="0 0 24 24" aria-hidden="true">
            <path d="M20.5 13.2A8.5 8.5 0 1 1 10.8 3.5a6.6 6.6 0 0 0 9.7 9.7Z" />
          </svg>
        </button>
      </div>
    </header>

    <div class="auth-center-stage">
      <figure class="fm-sky" aria-hidden="true">
        <img
          src="/firmament-r3/images/observatory-trails.jpg"
          alt=""
        />
        <figcaption>
          <span>FIRMAMENT</span>
          <small>{{ bi('天文数据与科研智能体', 'Astronomical data and research agents') }}</small>
        </figcaption>
      </figure>
      <section class="auth-card" :aria-busy="busy">
        <span class="auth-emblem" aria-hidden="true">
          <BrandMark variant="emblem" :size="50" />
        </span>

      <Transition :name="appearance.reducedMotion ? '' : 'auth-step'" mode="out-in">
      <div v-if="pendingReviewEmail" key="pending" class="auth-status-view" role="status">
        <h1>{{ title }}</h1>
        <p class="auth-status-desc">
          {{
            bi(
              `邮箱 ${pendingReviewEmail} 已验证完成。您的注册申请已提交至管理员审核，审核通过后将通过邮件通知并开放业务访问。`,
              `Email ${pendingReviewEmail} has been verified. Your registration application is awaiting administrator review.`,
            )
          }}
        </p>
        <div class="auth-status-actions">
          <RouterLink class="auth-submit auth-link-btn" to="/application-status">
            {{ bi('查询申请状态', 'Check Application Status') }}
          </RouterLink>
          <button type="button" class="auth-ghost-link" @click="resetToEmail">
            {{ bi('返回登录', 'Back to Sign In') }}
          </button>
        </div>
      </div>

      <div v-else-if="statusLookupMode && appStatus" key="app-status" class="auth-status-view" role="status">
        <h1>{{ title }}</h1>
        <div class="auth-app-status-card">
          <div class="auth-app-status-head">
            <span class="auth-app-badge" :class="`is-${appStatus.status}`">
              {{ appStatusLabel(appStatus.status) }}
            </span>
            <span class="auth-app-email">{{ appStatus.email }}</span>
          </div>
          <dl class="auth-app-meta">
            <div><dt>{{ bi('用户名', 'Username') }}</dt><dd>{{ appStatus.username }}</dd></div>
            <div v-if="appStatus.invite_code"><dt>{{ bi('邀请码', 'Invite Code') }}</dt><dd><code>{{ appStatus.invite_code }}</code></dd></div>
            <div><dt>{{ bi('提交时间', 'Submitted') }}</dt><dd>{{ formatStatusDate(appStatus.submitted_at) }}</dd></div>
            <div v-if="appStatus.email_verified_at"><dt>{{ bi('邮箱验证', 'Verified') }}</dt><dd>{{ formatStatusDate(appStatus.email_verified_at) }}</dd></div>
            <div v-if="appStatus.applicant_note"><dt>{{ bi('申请说明', 'Applicant Note') }}</dt><dd>{{ appStatus.applicant_note }}</dd></div>
            <div v-if="appStatus.reviewed_at"><dt>{{ bi('审核时间', 'Reviewed') }}</dt><dd>{{ formatStatusDate(appStatus.reviewed_at) }}</dd></div>
            <div v-if="appStatus.review_note"><dt>{{ bi('审核备注', 'Review Note') }}</dt><dd>{{ appStatus.review_note }}</dd></div>
          </dl>
        </div>
        <div class="auth-status-actions">
          <button
            v-if="appStatus.status === 'approved' && identityUser"
            type="button"
            class="auth-submit"
            @click="enterWorkbenchFromStatus"
          >
            {{ bi('进入科研工作台 →', 'Open Workbench →') }}
          </button>
          <RouterLink
            v-else-if="appStatus.status === 'approved'"
            class="auth-submit auth-link-btn"
            to="/login"
          >
            {{ bi('前往登录 →', 'Go to Sign In →') }}
          </RouterLink>
          <button
            v-if="identityUser"
            type="button"
            class="auth-secondary-btn"
            :disabled="busy"
            @click="logout"
          >
            {{ bi('退出登录', 'Sign Out') }}
          </button>
          <button
            v-else
            type="button"
            class="auth-ghost-link"
            @click="appStatus = null; password = ''"
          >
            {{ bi('查询其他账号', 'Check Another Account') }}
          </button>
        </div>
      </div>

      <div v-else-if="message" key="message" class="auth-status-view" role="status">
        <h1>{{ title }}</h1>
        <p class="auth-status-desc">{{ statusText }}</p>

        <StatusNotice v-if="error" :title="bi('操作未完成', 'Action Incomplete')" :message="error" @dismiss="error = ''" />
        <p v-if="resentNotice" class="auth-resent-tip">{{ resentNotice }}</p>

        <button
          v-if="['activate', 'reset-password'].includes(mode)"
          type="button"
          class="auth-submit"
          @click="resetToEmail"
        >
          {{ bi('前往登录', 'Go to Sign In') }}
        </button>
        <div v-else class="auth-status-actions">
          <button
            type="button"
            class="auth-secondary-btn"
            :disabled="busy || resendCooldown > 0"
            @click="resendInline"
          >
            {{
              busy
                ? bi('发送中…', 'Sending…')
                : resendCooldown > 0
                  ? bi(`重新发送 (${resendCooldown}s)`, `Resend (${resendCooldown}s)`)
                  : bi('重新发送', 'Resend')
            }}
          </button>
          <button type="button" class="auth-ghost-link" @click="resetToEmail">{{ bi('更换邮箱', 'Use another email') }}</button>
        </div>
      </div>

      <div v-else :key="`form-${mode}-${loginStep}`" class="auth-step-pane">
        <h1>{{ title }}</h1>
        <p v-if="inviteMode" class="auth-step-hint">
          {{ bi('该邮箱尚未注册，请输入管理员提供的邀请码提交申请。完成邮箱验证后需等待管理员审核通过，方可开放业务访问。', 'This email is not registered yet. Enter an invite code to submit an application. After email verification, an administrator must approve access.') }}
        </p>
        <p v-else-if="statusLookupMode" class="auth-step-hint">
          {{ bi('输入注册时使用的邮箱与密码，即可查询当前审核进度与审核结果。', 'Enter your registered email and password to view your application review status.') }}
        </p>

        <StatusNotice
          v-if="identityError || (error && !errorField)"
          :title="bi('认证提示', 'Authentication Notice')"
          :message="error || identityError"
          @dismiss="error = ''; identityError = ''"
        />

        <form class="auth-form" novalidate @submit.prevent="submit">
          <div v-if="mode === 'login' && (loginStep === 'invite' || loginStep === 'password' || loginStep === 'code')" class="auth-account-chip">
            <span class="auth-account-email">{{ email }}</span>
            <button type="button" class="auth-edit-btn" :disabled="busy" @click="resetToEmail">{{ bi('编辑', 'Edit') }}</button>
          </div>

          <div v-if="emailMode" class="auth-field" :class="{ 'has-error': errorField === 'email' }">
            <label for="identity-email" class="auth-sr-only">{{ bi('邮箱', 'Email') }}</label>
            <div class="auth-input-shell">
              <input
                id="identity-email"
                v-model="email"
                type="email"
                :placeholder="bi('邮箱', 'Email')"
                :aria-invalid="errorField === 'email' ? 'true' : undefined"
                autocomplete="username"
                maxlength="254"
                required
                :disabled="busy"
                @input="if (errorField === 'email') { error = ''; errorField = '' }"
              />
            </div>
            <p v-if="error && errorField === 'email'" class="auth-field-error" role="alert">{{ error }}</p>
          </div>

          <div v-if="inviteMode" class="auth-field" :class="{ 'has-error': errorField === 'invite' }">
            <label for="identity-invite-code" class="auth-sr-only">{{ bi('邀请码', 'Invite code') }}</label>
            <div class="auth-input-shell">
              <input
                id="identity-invite-code"
                ref="inviteInput"
                v-model="inviteCode"
                type="text"
                class="auth-code-input"
                :placeholder="bi('请输入邀请码（如 SF-XXXX-XXXX）', 'Enter invite code (e.g. SF-XXXX-XXXX)')"
                autocomplete="off"
                spellcheck="false"
                maxlength="64"
                required
                :aria-invalid="errorField === 'invite' ? 'true' : undefined"
                :disabled="busy"
                @input="if (errorField === 'invite') { error = ''; errorField = '' }"
              />
            </div>
            <p v-if="error && errorField === 'invite'" class="auth-field-error" role="alert">{{ error }}</p>
          </div>

          <div v-if="inviteMode" class="auth-field">
            <label for="identity-applicant-note" class="auth-sr-only">{{ bi('申请说明（选填）', 'Applicant note (optional)') }}</label>
            <div class="auth-input-shell">
              <input
                id="identity-applicant-note"
                v-model="applicantNote"
                type="text"
                :placeholder="bi('申请说明（选填，如所在单位或研究方向）', 'Application note (optional, e.g. affiliation or research topic)')"
                maxlength="300"
                :disabled="busy"
              />
            </div>
          </div>

          <div v-if="passwordMode && mode === 'activate'" class="auth-field" :class="{ 'has-error': errorField === 'username' }">
            <label for="identity-username" class="auth-sr-only">{{ bi('用户名', 'Username') }}</label>
            <div class="auth-input-shell">
              <input
                id="identity-username"
                v-model="username"
                type="text"
                :placeholder="bi('用户名', 'Username')"
                autocomplete="nickname"
                maxlength="32"
                required
                :aria-invalid="errorField === 'username' ? 'true' : undefined"
                :disabled="busy"
                @input="if (errorField === 'username') { error = ''; errorField = '' }"
              />
            </div>
            <p v-if="error && errorField === 'username'" class="auth-field-error" role="alert">{{ error }}</p>
          </div>

          <div v-if="passwordMode" class="auth-field" :class="{ 'has-error': errorField === 'password' }">
            <label for="identity-password" class="auth-sr-only">{{ mode === 'login' ? bi('密码', 'Password') : bi('新密码', 'New password') }}</label>
            <div class="auth-input-shell">
              <input
                id="identity-password"
                ref="passwordInput"
                v-model="password"
                :type="showPassword ? 'text' : 'password'"
                :placeholder="mode === 'login' || statusLookupMode ? bi('密码', 'Password') : bi('新密码（至少 8 位）', 'New password (min 8 chars)')"
                :autocomplete="mode === 'login' || statusLookupMode ? 'current-password' : 'new-password'"
                :minlength="mode === 'login' || statusLookupMode ? undefined : 8"
                maxlength="128"
                required
                :aria-invalid="errorField === 'password' ? 'true' : undefined"
                :disabled="busy"
                @input="if (errorField === 'password') { error = ''; errorField = '' }"
              />
              <button
                type="button"
                class="auth-eye-btn"
                :aria-label="showPassword ? bi('隐藏密码', 'Hide password') : bi('显示密码', 'Show password')"
                :disabled="busy"
                @click="showPassword = !showPassword"
              >
                <svg v-if="showPassword" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3l18 18" /><path d="M10.6 10.7a2 2 0 0 0 2.7 2.7" /><path d="M9.9 5.2A10.7 10.7 0 0 1 12 5c5.5 0 9.4 4.3 10 7-.3 1.1-1.2 2.8-2.8 4.2" /><path d="M6.6 6.7C4.2 8.2 2.5 10.5 2 12c.6 2.7 4.5 7 10 7 1.7 0 3.2-.4 4.5-1.1" /></svg>
                <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.8-7 10-7 10 7 10 7-3.8 7-10 7S2 12 2 12Z" /><circle cx="12" cy="12" r="3" /></svg>
              </button>
            </div>
            <p v-if="error && errorField === 'password'" class="auth-field-error" role="alert">{{ error }}</p>
          </div>

          <div v-if="passwordMode && mode !== 'login' && !statusLookupMode" class="auth-field" :class="{ 'has-error': errorField === 'confirm' }">
            <label for="identity-confirm-password" class="auth-sr-only">{{ bi('确认密码', 'Confirm password') }}</label>
            <div class="auth-input-shell">
              <input
                id="identity-confirm-password"
                v-model="confirmPassword"
                :type="showConfirmPassword ? 'text' : 'password'"
                :placeholder="bi('确认密码', 'Confirm password')"
                autocomplete="new-password"
                minlength="8"
                maxlength="128"
                required
                :aria-invalid="errorField === 'confirm' ? 'true' : undefined"
                :disabled="busy"
                @input="if (errorField === 'confirm') { error = ''; errorField = '' }"
              />
              <button
                type="button"
                class="auth-eye-btn"
                :aria-label="showConfirmPassword ? bi('隐藏确认密码', 'Hide confirm password') : bi('显示确认密码', 'Show confirm password')"
                :disabled="busy"
                @click="showConfirmPassword = !showConfirmPassword"
              >
                <svg v-if="showConfirmPassword" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3l18 18" /><path d="M10.6 10.7a2 2 0 0 0 2.7 2.7" /><path d="M9.9 5.2A10.7 10.7 0 0 1 12 5c5.5 0 9.4 4.3 10 7-.3 1.1-1.2 2.8-2.8 4.2" /><path d="M6.6 6.7C4.2 8.2 2.5 10.5 2 12c.6 2.7 4.5 7 10 7 1.7 0 3.2-.4 4.5-1.1" /></svg>
                <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.8-7 10-7 10 7 10 7-3.8 7-10 7S2 12 2 12Z" /><circle cx="12" cy="12" r="3" /></svg>
              </button>
            </div>
            <p v-if="error && errorField === 'confirm'" class="auth-field-error" role="alert">{{ error }}</p>
          </div>

          <div v-if="codeMode" class="auth-field" :class="{ 'has-error': errorField === 'code' }">
            <label for="identity-code" class="auth-sr-only">{{ bi('验证码或恢复码（已启用时填写）', 'Verification or recovery code') }}</label>
            <div class="auth-input-shell">
              <input
                id="identity-code"
                ref="codeInput"
                v-model="code"
                class="auth-code-input"
                :placeholder="bi('验证码或恢复码', 'Verification or recovery code')"
                autocomplete="one-time-code"
                maxlength="80"
                required
                :aria-invalid="errorField === 'code' ? 'true' : undefined"
                :disabled="busy"
                @input="if (errorField === 'code') { error = ''; errorField = '' }"
              />
            </div>
            <p v-if="error && errorField === 'code'" class="auth-field-error" role="alert">{{ error }}</p>
          </div>

          <button
            type="submit"
            class="auth-submit"
            :disabled="busy || ((mode === 'activate' || mode === 'reset-password') && !setupToken && !linkToken)"
          >
            <span v-if="busy" class="auth-spinner" aria-hidden="true" />
            {{
              busy
                ? bi('请稍候…', 'Please wait…')
                : mode === 'activate' && !setupToken
                  ? bi('确认邮箱并继续', 'Confirm Email & Continue')
                  : inviteMode
                    ? bi('提交申请并发送验证邮件', 'Submit & Send Verification')
                    : statusLookupMode
                      ? bi('查询申请状态', 'Check Status')
                      : mode === 'login'
                        ? bi('继续', 'Continue')
                        : passwordMode
                          ? bi('保存密码', 'Save Password')
                          : bi('继续', 'Continue')
            }}
          </button>

          <div v-if="mode === 'login' && loginStep === 'email'" class="auth-alt-action">
            <RouterLink to="/application-status" class="auth-ghost-link">{{ bi('查询注册申请进度', 'Check application status') }}</RouterLink>
          </div>
          <div v-else-if="mode === 'login' && loginStep === 'password'" class="auth-alt-action">
            <RouterLink to="/forgot-password" class="auth-ghost-link">{{ bi('忘记密码？', 'Forgot password?') }}</RouterLink>
          </div>
          <div v-else-if="inviteMode" class="auth-alt-action">
            <button type="button" class="auth-ghost-link" :disabled="busy" @click="resetToEmail">{{ bi('返回更换邮箱', 'Use another email') }}</button>
          </div>
          <div v-else-if="mode === 'forgot-password' || mode === 'resend' || statusLookupMode" class="auth-alt-action">
            <RouterLink to="/login" class="auth-ghost-link">{{ bi('返回登录', 'Back to sign in') }}</RouterLink>
          </div>
        </form>
      </div>
      </Transition>
      </section>
    </div>

    <p class="auth-institute-foot">{{ t('auth.instituteFoot') }}</p>
  </main>
</template>

<style scoped>
.auth-step-pane {
  width: 100%;
  display: grid;
  justify-items: center;
  gap: 20px;
  min-width: 0;
}

.auth-step-enter-active {
  transition:
    opacity 240ms var(--ease-out, cubic-bezier(0.16, 1, 0.3, 1)),
    transform 280ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1));
}

.auth-step-leave-active {
  transition:
    opacity 150ms var(--ease-exit, cubic-bezier(0.4, 0, 0.2, 1)),
    transform 160ms var(--ease-exit, cubic-bezier(0.4, 0, 0.2, 1));
}

.auth-step-enter-from {
  opacity: 0;
  transform: translate3d(0, 10px, 0) scale(0.985);
}

.auth-step-leave-to {
  opacity: 0;
  transform: translate3d(0, -8px, 0) scale(0.99);
}

@media (prefers-reduced-motion: reduce) {
  .auth-step-enter-active,
  .auth-step-leave-active {
    transition: none;
  }
}

.auth-link-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  text-decoration: none;
}

.auth-app-status-card {
  width: 100%;
  padding: 14px;
  border-radius: 14px;
  border: 1px solid var(--auth-line);
  background: var(--auth-surface-subtle);
  display: grid;
  gap: 10px;
  text-align: left;
}

.auth-app-status-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.auth-app-email {
  font-size: 13px;
  color: var(--auth-ink-secondary);
  word-break: break-all;
}

.auth-app-badge {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
}

.auth-app-badge.is-pending_review {
  background: rgb(217 119 6 / 14%);
  color: #b45309;
  border: 1px solid rgb(217 119 6 / 30%);
}

.auth-app-badge.is-approved {
  background: rgb(22 163 74 / 14%);
  color: #15803d;
  border: 1px solid rgb(22 163 74 / 30%);
}

.auth-app-badge.is-rejected {
  background: rgb(220 38 38 / 12%);
  color: #b91c1c;
  border: 1px solid rgb(220 38 38 / 28%);
}

.auth-app-badge.is-pending_email {
  background: rgb(37 99 235 / 12%);
  color: #1d4ed8;
  border: 1px solid rgb(37 99 235 / 28%);
}

.auth-screen.is-dark .auth-app-badge.is-pending_review { color: #fcd34d; }
.auth-screen.is-dark .auth-app-badge.is-approved { color: #86efac; }
.auth-screen.is-dark .auth-app-badge.is-rejected { color: #fca5a5; }
.auth-screen.is-dark .auth-app-badge.is-pending_email { color: #93c5fd; }

.auth-app-meta {
  margin: 0;
  display: grid;
  gap: 6px;
  font-size: 12.5px;
}

.auth-app-meta > div {
  display: grid;
  grid-template-columns: 76px minmax(0, 1fr);
  gap: 8px;
}

.auth-app-meta dt {
  color: var(--auth-muted);
}

.auth-app-meta dd {
  margin: 0;
  color: var(--auth-ink);
  word-break: break-word;
}
</style>
