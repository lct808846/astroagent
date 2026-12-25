<script setup lang="ts">
import { BRAND } from '../i18n/brand'
import '../identity.css'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import AdminMcpPanel from '../components/AdminMcpPanel.vue'
import BrandMark from '../components/BrandMark.vue'
import FeedbackPanel from '../components/FeedbackPanel.vue'
import SettingsSelect from '../components/SettingsSelect.vue'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import { identityRequest, identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import type { RegistrationApplicationItem, RegistrationReviewResponse } from '../types'
import type { components } from '../types/generated'

type User = {
  id: string
  email: string
  active: boolean
  disabled?: boolean
  admin: boolean
  approval_status?: 'pending_email' | 'pending_review' | 'approved' | 'rejected'
  created_at?: string
  last_login?: string | null
}
type Mail = {
  id: string
  state: string
  purpose: string
  attempts: number
  error_class: string | null
}
type Audit = {
  id: number
  actor: string | null
  target: string | null
  event: string
  result: string
  reason: string | null
  created_at: string
}
type Overview = {
  users: { total: number; pending: number; disabled: number; administrators: number }
  applications?: { pending_email: number; pending_review: number; approved: number; rejected: number }
  mail_configured: boolean
  registration_available: boolean
  mail_hour_limit: number
  registration_limit: number
  active_invites?: number
}
type AdminTab = 'users' | 'applications' | 'invites' | 'mail' | 'mcp' | 'audit' | 'feedback'
type UserFilter = 'all' | 'active' | 'pending' | 'disabled' | 'admin'
type AppFilter = 'pending_review' | 'all' | 'approved' | 'rejected' | 'pending_email'
type InviteFilter = 'all' | 'active' | 'exhausted' | 'expired'
type AccountUsage = components['schemas']['AccountUsage']
type ComputeCapacity = components['schemas']['ComputeCapacity']
type InviteCodeItem = components['schemas']['InviteCodeItem']
type MailQuotaUsage = components['schemas']['MailQuotaUsage']

const route = useRoute()
const { bi, intlLocale } = useI18n()
const tab = ref<AdminTab>(
  route.query.section === 'applications'
    ? 'applications'
    : route.query.section === 'invites'
      ? 'invites'
      : route.query.section === 'feedback'
        ? 'feedback'
        : route.query.section === 'mcp'
          ? 'mcp'
          : 'users',
)
const page = ref(1)
const overview = ref<Overview | null>(null)
const computeCapacity = ref<ComputeCapacity | null>(null)
const users = ref<User[]>([])
const applications = ref<RegistrationApplicationItem[]>([])
const invites = ref<InviteCodeItem[]>([])
const mails = ref<Mail[]>([])
const mailUsage = ref<MailQuotaUsage[]>([])
const mailPeriods = computed<Record<string, string>>(() => ({ hour: bi('本小时', 'Hourly'), day: bi('今日', 'Daily'), month: bi('本月', 'Monthly') }))
const events = ref<Audit[]>([])
const busy = ref(false)
const error = ref('')
const message = ref('')
const searchQuery = ref('')
const userFilter = ref<UserFilter>('all')
const appFilter = ref<AppFilter>('pending_review')
const inviteFilter = ref<InviteFilter>('all')
const copiedInviteId = ref('')
let copyResetTimer: number | null = null

const dialog = ref<HTMLDialogElement | null>(null)
const target = ref<User | null>(null)
const action = ref('disable')
const reason = ref('account_review')

const reviewDialog = ref<HTMLDialogElement | null>(null)
const reviewTarget = ref<RegistrationApplicationItem | null>(null)
const reviewDecision = ref<'approve' | 'reject'>('approve')
const reviewNote = ref('')
const reviewDialogError = ref('')

const mailDialog = ref<HTMLDialogElement | null>(null)
const retryTarget = ref<Mail | null>(null)
const createInviteDialog = ref<HTMLDialogElement | null>(null)
const inviteDialogError = ref('')
const newInviteCode = ref('')
const newInviteNote = ref('')
const newInviteUsageMode = ref<'single' | 'custom' | 'unlimited'>('single')
const newInviteMaxUses = ref(5)
const newInviteExpiryMode = ref<'never' | '7' | '30' | 'custom'>('never')
const newInviteExpiryDays = ref(14)
const deleteInviteDialog = ref<HTMLDialogElement | null>(null)
const deleteInviteTarget = ref<InviteCodeItem | null>(null)
const deleteInviteError = ref('')
const quotaDialog = ref<HTMLDialogElement | null>(null)
const quotaTarget = ref<User | null>(null)
const quota = ref<AccountUsage | null>(null)
const quotaError = ref('')
const deleteUserDialog = ref<HTMLDialogElement | null>(null)
const deleteUserTarget = ref<User | null>(null)
const deleteUserReason = ref('account_review')
const deleteUserConfirm = ref(false)
const deleteUserError = ref('')
const limitFields = computed(() => [
  { key: 'model_requests', label: bi('每小时模型请求', 'Model Requests / Hour'), min: 1, max: 10000 },
  { key: 'astronomy_queries', label: bi('每小时天文查询', 'Astronomy Queries / Hour'), min: 1, max: 10000 },
  { key: 'storage_mib', label: bi('存储限额（MiB）', 'Storage Limit (MiB)'), min: 32, max: 65536 },
  { key: 'compute_queued', label: bi('计算排队上限', 'Max Queued Compute Jobs'), min: 1, max: 20 },
] as const)

const labels = computed<Record<string, string>>(() => ({
  enable: bi('启用账号', 'Enable Account'),
  disable: bi('禁用账号', 'Disable Account'),
  grant_admin: bi('授予管理员权限', 'Grant Admin Role'),
  revoke_admin: bi('撤销管理员权限', 'Revoke Admin Role'),
}))

const reasonOptions = computed(() => [
  { value: 'account_review', label: bi('账号复核', 'Account Review'), description: bi('日常合规或身份核查调整', 'Routine compliance or identity audit') },
  { value: 'role_assignment', label: bi('权限安排', 'Role Assignment'), description: bi('管理员职责分配或变更', 'Administrator duty change') },
  { value: 'user_request', label: bi('用户申请', 'User Request'), description: bi('响应本人提交的账号变更请求', 'User-initiated account request') },
  { value: 'security_incident', label: bi('安全事件', 'Security Incident'), description: bi('异常登录、凭据泄露或风控处置', 'Anomaly, credential leak, or risk response') },
] as const)

const tabItems = computed<readonly { id: AdminTab; label: string }[]>(() => [
  { id: 'users', label: bi('用户', 'Users') },
  { id: 'applications', label: bi('注册审核', 'Applications') },
  { id: 'invites', label: bi('邀请码', 'Invites') },
  { id: 'mail', label: bi('邮件状态', 'Mail Queue') },
  { id: 'mcp', label: bi('MCP 工具', 'MCP Tools') },
  { id: 'feedback', label: bi('用户反馈管理', 'Feedback') },
  { id: 'audit', label: bi('审计日志', 'Audit Log') },
])

const appFilterItems = computed<readonly { id: AppFilter; label: string }[]>(() => [
  { id: 'pending_review', label: bi('待审核', 'Pending Review') },
  { id: 'all', label: bi('全部', 'All') },
  { id: 'approved', label: bi('已批准', 'Approved') },
  { id: 'rejected', label: bi('已拒绝', 'Rejected') },
  { id: 'pending_email', label: bi('待验证邮箱', 'Pending Email') },
])

const inviteUsageOptions = computed(() => [
  { value: 'single', label: bi('单次有效（1 次）', 'Single Use (1)'), description: bi('仅可用于注册 1 个新账号', 'Can register one account only') },
  { value: 'custom', label: bi('自定义次数', 'Custom Limit'), description: bi('可重复使用直到达到设定次数上限', 'Reusable up to specified limit') },
  { value: 'unlimited', label: bi('不限次数', 'Unlimited'), description: bi('在删除或过期前可持续用于注册', 'Valid until deleted or expired') },
] as const)

const inviteExpiryOptions = computed(() => [
  { value: 'never', label: bi('永不过期', 'Never Expires'), description: bi('除非达到使用上限或手动删除', 'Until usage limit or manual deletion') },
  { value: '7', label: bi('7 天后过期', 'Expires in 7 Days') },
  { value: '30', label: bi('30 天后过期', 'Expires in 30 Days') },
  { value: 'custom', label: bi('自定义天数', 'Custom Days') },
] as const)

const inviteFilterItems = computed<readonly { id: InviteFilter; label: string }[]>(() => [
  { id: 'all', label: bi('全部', 'All') },
  { id: 'active', label: bi('可用', 'Active') },
  { id: 'exhausted', label: bi('已用完', 'Exhausted') },
  { id: 'expired', label: bi('已过期', 'Expired') },
])

const userFilterItems = computed<readonly { id: UserFilter; label: string }[]>(() => [
  { id: 'all', label: bi('全部', 'All') },
  { id: 'active', label: bi('已激活', 'Active') },
  { id: 'pending', label: bi('待激活', 'Pending') },
  { id: 'disabled', label: bi('已禁用', 'Disabled') },
  { id: 'admin', label: bi('管理员', 'Admin') },
])

const quotaPercent = computed(() => {
  if (!overview.value || !overview.value.registration_limit) return 0
  return Math.min(100, (overview.value.users.total / overview.value.registration_limit) * 100)
})

const filteredUsers = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return users.value.filter(u => {
    if (userFilter.value === 'active' && (u.disabled || !u.active)) return false
    if (userFilter.value === 'pending' && (u.disabled || u.active)) return false
    if (userFilter.value === 'disabled' && !u.disabled) return false
    if (userFilter.value === 'admin' && !u.admin) return false
    if (q && !`${u.email} ${u.id}`.toLowerCase().includes(q)) return false
    return true
  })
})

const filteredMails = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  if (!q) return mails.value
  return mails.value.filter(m => `${m.purpose} ${m.state} ${m.error_class || ''} ${m.id}`.toLowerCase().includes(q))
})

const filteredEvents = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  if (!q) return events.value
  return events.value.filter(ev => `${ev.event} ${ev.result} ${ev.target || ''} ${ev.reason || ''}`.toLowerCase().includes(q))
})

const filteredInvites = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return invites.value.filter(item => {
    if (inviteFilter.value !== 'all' && item.status !== inviteFilter.value) return false
    if (q && !`${item.code} ${item.note} ${item.id}`.toLowerCase().includes(q)) return false
    return true
  })
})

const filteredApplications = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  return applications.value.filter(item => {
    if (q && !`${item.email} ${item.username} ${item.invite_code} ${item.applicant_note} ${item.review_note} ${item.id}`.toLowerCase().includes(q)) return false
    return true
  })
})

const visibleCount = computed(() => {
  if (tab.value === 'users') return filteredUsers.value.length
  if (tab.value === 'applications') return filteredApplications.value.length
  if (tab.value === 'invites') return filteredInvites.value.length
  if (tab.value === 'mail') return filteredMails.value.length
  return filteredEvents.value.length
})

const hasMore = computed(() => {
  if (tab.value === 'users') return users.value.length >= 30 && (!overview.value || page.value * 30 < overview.value.users.total)
  if (tab.value === 'applications') return applications.value.length >= 30
  if (tab.value === 'invites') return invites.value.length >= 50
  if (tab.value === 'mail') return mails.value.length >= 30
  return events.value.length >= 50
})

const showPagination = computed(() => page.value > 1 || hasMore.value)

function userInitial(email: string): string {
  const ch = email.trim().charAt(0)
  return ch ? ch.toUpperCase() : 'U'
}

function formatDateTime(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString(intlLocale.value, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatDate(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleDateString(intlLocale.value, { year: 'numeric', month: '2-digit', day: '2-digit' })
}

function mailPurposeLabel(purpose: string): string {
  const map: Record<string, string> = {
    activate: bi('账号激活', 'Account Activation'),
    activation: bi('账号激活', 'Account Activation'),
    reset: bi('密码重置', 'Password Reset'),
    reset_password: bi('密码重置', 'Password Reset'),
    password_reset: bi('密码重置', 'Password Reset'),
    verify: bi('邮箱验证', 'Email Verification'),
    security_alert: bi('安全通知', 'Security Alert'),
    security: bi('安全通知', 'Security Alert'),
    feedback_received: bi('新反馈通知', 'New Feedback Alert'),
    feedback_reply: bi('反馈回复通知', 'Feedback Reply Notice'),
    registration_submitted: bi('注册申请已提交', 'Registration Submitted'),
    registration_approved: bi('注册申请已通过', 'Registration Approved'),
    registration_rejected: bi('注册申请未通过', 'Registration Rejected'),
  }
  return map[purpose] || purpose
}

function userStatusLabel(user: User): string {
  if (user.disabled) return bi('已禁用', 'Disabled')
  if (user.approval_status === 'pending_review') return bi('待审核', 'Pending Review')
  if (user.approval_status === 'rejected') return bi('已拒绝', 'Rejected')
  if (user.approval_status === 'pending_email') return bi('待验证邮箱', 'Pending Email')
  return user.active ? bi('已激活', 'Active') : bi('待激活', 'Pending Activation')
}

function userStatusTone(user: User): string {
  if (user.disabled || user.approval_status === 'rejected') return 'ui-pill-danger'
  if (user.approval_status === 'pending_review' || user.approval_status === 'pending_email') return 'ui-pill-warning'
  return user.active ? 'ui-pill-success' : 'ui-pill-warning'
}

function appStatusLabel(status: RegistrationApplicationItem['status']): string {
  if (status === 'pending_review') return bi('待审核', 'Pending Review')
  if (status === 'approved') return bi('已批准', 'Approved')
  if (status === 'rejected') return bi('已拒绝', 'Rejected')
  return bi('待验证邮箱', 'Pending Email')
}

function appStatusTone(status: RegistrationApplicationItem['status']): string {
  if (status === 'approved') return 'ui-pill-success'
  if (status === 'rejected') return 'ui-pill-danger'
  if (status === 'pending_review') return 'ui-pill-warning'
  return 'ui-pill-neutral'
}

function mailStateTone(state: string): string {
  if (state === 'submitted' || state === 'sent') return 'ui-pill-success'
  if (state === 'failed') return 'ui-pill-danger'
  return 'ui-pill-warning'
}

function auditResultTone(result: string): string {
  if (result === 'ok' || result === 'accepted') return 'ui-pill-success'
  if (result === 'denied' || result === 'failed' || result === 'error') return 'ui-pill-danger'
  return 'ui-pill-neutral'
}

function inviteStatusLabel(status: InviteCodeItem['status']): string {
  if (status === 'active') return bi('可用', 'Active')
  if (status === 'exhausted') return bi('已用完', 'Exhausted')
  return bi('已过期', 'Expired')
}

function inviteStatusTone(status: InviteCodeItem['status']): string {
  if (status === 'active') return 'ui-pill-success'
  if (status === 'expired') return 'ui-pill-warning'
  return 'ui-pill-neutral'
}

async function copyInviteCode(item: InviteCodeItem) {
  try {
    await navigator.clipboard.writeText(item.code)
    copiedInviteId.value = item.id
    if (copyResetTimer !== null) window.clearTimeout(copyResetTimer)
    copyResetTimer = window.setTimeout(() => {
      if (copiedInviteId.value === item.id) copiedInviteId.value = ''
    }, 1800)
  } catch {
    error.value = bi('无法写入剪贴板，请手动选中复制。', 'Could not write to clipboard; please select and copy manually.')
  }
}

async function load() {
  error.value = ''
  busy.value = true
  try {
    overview.value = await identityRequest<Overview>('admin/overview')
    computeCapacity.value = await identityRequest<ComputeCapacity>('admin/capacity').catch(() => null)
    if (tab.value === 'users') users.value = await identityRequest<User[]>('admin/users?page=' + page.value)
    if (tab.value === 'applications') {
      applications.value = await identityRequest<RegistrationApplicationItem[]>(
        `admin/applications?status=${encodeURIComponent(appFilter.value)}&page=${page.value}`,
      )
    }
    if (tab.value === 'invites') invites.value = await identityRequest<InviteCodeItem[]>('admin/invites?page=' + page.value)
    if (tab.value === 'mail') {
      const [queue, usage] = await Promise.all([
        identityRequest<Mail[]>('admin/mail?page=' + page.value),
        identityRequest<MailQuotaUsage[]>('admin/mail/usage'),
      ])
      mails.value = queue
      mailUsage.value = usage
    }
    if (tab.value === 'audit') events.value = await identityRequest<Audit[]>('admin/audit?page=' + page.value)
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('管理状态读取失败。', 'Failed to load admin status.')
  } finally {
    busy.value = false
  }
}

function changeTab(value: AdminTab) {
  tab.value = value
  page.value = 1
  searchQuery.value = ''
  userFilter.value = 'all'
  inviteFilter.value = 'all'
  void load()
}

function changeAppFilter(next: AppFilter) {
  appFilter.value = next
  page.value = 1
  void load()
}

function openReview(item: RegistrationApplicationItem, decision: 'approve' | 'reject') {
  reviewTarget.value = item
  reviewDecision.value = decision
  reviewNote.value = ''
  reviewDialogError.value = ''
  reviewDialog.value?.showModal()
}

async function submitReview() {
  if (!reviewTarget.value || busy.value) return
  const cleanNote = reviewNote.value.trim()
  if (reviewDecision.value === 'reject' && !cleanNote) {
    reviewDialogError.value = bi('拒绝注册申请时请填写审核备注说明原因。', 'Please provide a review note explaining why the application is rejected.')
    return
  }
  busy.value = true
  reviewDialogError.value = ''
  try {
    const res = await identityRequest<RegistrationReviewResponse>(
      `admin/applications/${reviewTarget.value.id}/review`,
      'POST',
      {
        decision: reviewDecision.value,
        note: cleanNote,
        request_id: crypto.randomUUID(),
      },
    )
    message.value = res.message
    reviewDialog.value?.close()
    reviewTarget.value = null
    await load()
  } catch (e) {
    reviewDialogError.value = e instanceof Error ? e.message : bi('审批操作未完成。', 'Review action failed.')
  } finally {
    busy.value = false
  }
}

async function openQuota(user: User) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  quotaError.value = ''
  try {
    quota.value = await identityRequest<AccountUsage>(`admin/users/${user.id}/quota`)
    quotaTarget.value = user
    quotaDialog.value?.showModal()
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('读取账号用量失败。', 'Failed to load account usage.')
  } finally {
    busy.value = false
  }
}

async function saveQuota() {
  if (!quota.value || !quotaTarget.value || busy.value) return
  busy.value = true
  quotaError.value = ''
  try {
    await identityRequest<AccountUsage>(`admin/users/${quotaTarget.value.id}/quota`, 'PUT', quota.value.limits)
    message.value = bi('账号配额已保存。', 'Account quota saved.')
    quotaDialog.value?.close()
  } catch (e) {
    quotaError.value = e instanceof Error ? e.message : bi('保存配额失败。', 'Failed to save quota.')
  } finally {
    busy.value = false
  }
}

function open(user: User, kind: string) {
  target.value = user
  action.value = kind
  reason.value = kind.includes('admin') ? 'role_assignment' : 'account_review'
  dialog.value?.showModal()
}

function closeActionDialog() {
  void closeDialogWithMotion(dialog.value)
}

function openDeleteUser(user: User) {
  if (busy.value || user.id === identityUser.value?.id) return
  deleteUserTarget.value = user
  deleteUserReason.value = 'account_review'
  deleteUserConfirm.value = false
  deleteUserError.value = ''
  deleteUserDialog.value?.showModal()
}

async function closeDeleteUser() {
  if (busy.value) return
  await closeDialogWithMotion(deleteUserDialog.value)
  deleteUserTarget.value = null
  deleteUserConfirm.value = false
  deleteUserError.value = ''
}

async function confirmDeleteUser() {
  if (!deleteUserTarget.value || !deleteUserConfirm.value || busy.value) return
  busy.value = true
  deleteUserError.value = ''
  try {
    const res = await identityRequest('admin/users/' + deleteUserTarget.value.id, 'DELETE', {
      reason: deleteUserReason.value,
    })
    message.value = res.message
    deleteUserDialog.value?.close()
    deleteUserTarget.value = null
    deleteUserConfirm.value = false
    await load()
  } catch (e) {
    deleteUserError.value = e instanceof Error ? e.message : bi('删除账号未完成。', 'Failed to delete account.')
  } finally {
    busy.value = false
  }
}

async function confirm() {
  if (!target.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const result = await identityRequest('admin/users/' + target.value.id, 'PATCH', {
      action: action.value,
      reason: reason.value,
    })
    message.value = result.message
    dialog.value?.close()
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('操作未完成。', 'Operation failed.')
  } finally {
    busy.value = false
  }
}

function openRetryDialog(mail: Mail) {
  retryTarget.value = mail
  mailDialog.value?.showModal()
}

async function confirmRetryMail() {
  if (!retryTarget.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    message.value = (
      await identityRequest('admin/mail/' + retryTarget.value.id + '/retry', 'POST', {})
    ).message
    mailDialog.value?.close()
    retryTarget.value = null
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : bi('重试未完成。', 'Retry failed.')
  } finally {
    busy.value = false
  }
}

function openCreateInvite() {
  newInviteCode.value = ''
  newInviteNote.value = ''
  newInviteUsageMode.value = 'single'
  newInviteMaxUses.value = 5
  newInviteExpiryMode.value = 'never'
  newInviteExpiryDays.value = 14
  inviteDialogError.value = ''
  createInviteDialog.value?.showModal()
}

async function submitCreateInvite() {
  if (busy.value) return
  busy.value = true
  inviteDialogError.value = ''
  try {
    const maxUses =
      newInviteUsageMode.value === 'unlimited'
        ? null
        : newInviteUsageMode.value === 'single'
          ? 1
          : Math.max(1, Math.min(10000, Math.floor(Number(newInviteMaxUses.value) || 1)))
    const expiresInDays =
      newInviteExpiryMode.value === 'never'
        ? null
        : newInviteExpiryMode.value === 'custom'
          ? Math.max(1, Math.min(3650, Math.floor(Number(newInviteExpiryDays.value) || 1)))
          : Number(newInviteExpiryMode.value)
    const created = await identityRequest<InviteCodeItem>('admin/invites', 'POST', {
      code: newInviteCode.value.trim(),
      max_uses: maxUses,
      expires_in_days: expiresInDays,
      note: newInviteNote.value.trim(),
    })
    message.value = bi(`已创建邀请码 ${created.code}`, `Created invite code ${created.code}`)
    createInviteDialog.value?.close()
    await load()
  } catch (e) {
    inviteDialogError.value = e instanceof Error ? e.message : bi('创建邀请码失败。', 'Failed to create invite code.')
  } finally {
    busy.value = false
  }
}

function openDeleteInvite(item: InviteCodeItem) {
  deleteInviteTarget.value = item
  deleteInviteError.value = ''
  deleteInviteDialog.value?.showModal()
}

async function confirmDeleteInvite() {
  if (!deleteInviteTarget.value || busy.value) return
  busy.value = true
  deleteInviteError.value = ''
  try {
    const result = await identityRequest('admin/invites/' + deleteInviteTarget.value.id, 'DELETE', {})
    message.value = result.message
    deleteInviteDialog.value?.close()
    deleteInviteTarget.value = null
    await load()
  } catch (e) {
    deleteInviteError.value = e instanceof Error ? e.message : bi('删除邀请码失败。', 'Failed to delete invite code.')
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  void load()
})

onBeforeUnmount(() => {
  if (copyResetTimer !== null) window.clearTimeout(copyResetTimer)
})
</script>

<template>
  <main class="workspace-panes primary-workspace admin-workspace">
    <header class="topbar workspace-header">
      <div class="workspace-header-main">
        <div class="admin-topbar-left">
          <RouterLink to="/workbench" class="brand">
            <span class="brand-mark" aria-hidden="true">
              <BrandMark variant="mono" :size="19" />
            </span>
            <b>{{ bi(BRAND.productName, 'Firmament') }}</b>
          </RouterLink>
          <span class="admin-topbar-badge">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 5 6v6c0 4.5 3 7.7 7 9 4-1.3 7-4.5 7-9V6l-7-3Z" /><path d="m9.5 12 1.8 1.8L15 10" /></svg>
            {{ bi('管理控制台', 'Admin Console') }}
          </span>
        </div>

        <nav class="workspace-global-nav" :aria-label="bi('控制台导航', 'Admin navigation')">
          <RouterLink to="/settings">{{ bi('本机设置', 'Settings') }}</RouterLink>
          <RouterLink to="/workbench">{{ bi('返回工作台', 'Back to Workbench') }}</RouterLink>
        </nav>
      </div>
    </header>

    <section class="admin-shell-panel" aria-labelledby="admin-page-heading">
      <header class="workspace-pane-header admin-pane-header">
        <div class="admin-header-title-group">
          <span class="admin-header-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="M12 3 5 6v6c0 4.5 3 7.7 7 9 4-1.3 7-4.5 7-9V6l-7-3Z" /><path d="M12 8v4" /><path d="M12 16h.01" /></svg>
          </span>
          <div class="admin-header-copy">
            <div class="admin-header-title-row">
              <h1 id="admin-page-heading">{{ bi('账号与服务状态', 'Accounts & Service Status') }}</h1>
              <span class="ui-pill ui-pill-neutral">{{ bi('隐私隔离 · 不访问科研内容', 'Privacy Isolated · No Research Access') }}</span>
            </div>
            <p class="admin-header-subtitle">{{ bi('仅管理身份状态、邮件投递与安全审计事件，所有敏感变更均记录安全审计日志。', 'Manages identity status, mail delivery, and security audits only. All sensitive actions are recorded in the security audit log.') }}</p>
          </div>
        </div>

        <div v-if="overview" class="ui-pill-list" :aria-label="bi('系统配额策略', 'System quota policies')">
          <span class="ui-pill" :class="overview.registration_available ? 'ui-pill-success' : 'ui-pill-warning'">
            <span class="ui-dot" aria-hidden="true" />
            {{ overview.registration_available ? bi('注册开放', 'Registration Open') : bi('注册暂不可用', 'Registration Closed') }}
          </span>
          <span class="ui-pill ui-pill-mono">{{ bi('配额', 'Quota') }} {{ overview.users.total }} / {{ overview.registration_limit }}</span>
          <span v-if="typeof overview.active_invites === 'number'" class="ui-pill ui-pill-mono">{{ bi('可用邀请码', 'Active Invites') }} {{ overview.active_invites }}</span>
          <span class="ui-pill ui-pill-mono">{{ bi('发信上限', 'Mail Limit') }} {{ overview.mail_hour_limit }}/h</span>
          <span v-if="computeCapacity?.enabled" class="ui-pill" :class="computeCapacity.worker_ready ? 'ui-pill-success' : 'ui-pill-warning'">
            {{ bi(`计算队列 ${computeCapacity.queued} 项排队，${computeCapacity.active} 项执行中`, `Compute queue: ${computeCapacity.queued} queued, ${computeCapacity.active} active`) }}<span v-if="!computeCapacity.worker_ready">{{ bi(' · 执行器未就绪', ' · Worker unavailable') }}</span>
          </span>
        </div>
      </header>

      <div class="admin-scroll">
        <div class="admin-reading">
          <SuccessToast v-model:message="message" />
          <StatusNotice v-if="error && !dialog?.open && !reviewDialog?.open && !createInviteDialog?.open && !deleteInviteDialog?.open && !deleteUserDialog?.open" :title="bi('管理操作未完成', 'Admin action failed')" :message="error" @dismiss="error = ''" />

          <section v-if="overview" class="admin-kpi-grid" :aria-label="bi('核心运行指标', 'Core operational metrics')">
            <article class="admin-kpi-card">
              <div class="admin-kpi-top">
                <span class="admin-kpi-label">{{ bi('账号总数', 'Total Accounts') }}</span>
                <span class="admin-kpi-icon is-accent" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M22 21v-2a4 4 0 0 0-3-3.87" /><path d="M16 3.13a4 4 0 0 1 0 7.75" /></svg>
                </span>
              </div>
              <b class="admin-kpi-value">{{ overview.users.total }}</b>
              <div class="admin-kpi-foot">
                <span class="admin-kpi-sub">{{ bi(`含 ${overview.users.administrators} 位管理员 · 占配额 ${quotaPercent.toFixed(1)}%`, `${overview.users.administrators} admins · ${quotaPercent.toFixed(1)}% of quota`) }}</span>
                <div class="ui-progress" aria-hidden="true">
                  <div class="ui-progress-fill" :style="{ width: `${Math.max(quotaPercent, overview.users.total > 0 ? 2 : 0)}%` }" />
                </div>
              </div>
            </article>

            <article class="admin-kpi-card" :class="{ 'is-warn': (overview.applications?.pending_review || overview.users.pending) > 0 }">
              <div class="admin-kpi-top">
                <span class="admin-kpi-label">{{ bi('待审核 / 待激活', 'Pending Review / Activation') }}</span>
                <span class="admin-kpi-icon" :class="(overview.applications?.pending_review || overview.users.pending) > 0 ? 'is-warning' : 'is-success'" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></svg>
                </span>
              </div>
              <b class="admin-kpi-value">{{ overview.applications?.pending_review ?? overview.users.pending }}</b>
              <div class="admin-kpi-foot">
                <button
                  v-if="(overview.applications?.pending_review || 0) > 0"
                  type="button"
                  class="ui-pill ui-pill-warning admin-kpi-btn"
                  @click="changeTab('applications')"
                >
                  <span class="ui-dot" aria-hidden="true" />
                  {{ bi(`${overview.applications?.pending_review} 条申请待审核 →`, `${overview.applications?.pending_review} pending reviews →`) }}
                </button>
                <span v-else class="ui-pill" :class="overview.users.pending > 0 ? 'ui-pill-warning' : 'ui-pill-success'">
                  <span class="ui-dot" aria-hidden="true" />
                  {{ overview.users.pending > 0 ? bi(`${overview.users.pending} 位待验证/处理`, `${overview.users.pending} pending verification`) : bi('暂无待审核申请', 'No pending applications') }}
                </span>
              </div>
            </article>

            <article class="admin-kpi-card" :class="{ 'is-danger': overview.users.disabled > 0 }">
              <div class="admin-kpi-top">
                <span class="admin-kpi-label">{{ bi('已禁用', 'Disabled') }}</span>
                <span class="admin-kpi-icon" :class="overview.users.disabled > 0 ? 'is-danger' : 'is-neutral'" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="m5.6 5.6 12.8 12.8" /></svg>
                </span>
              </div>
              <b class="admin-kpi-value">{{ overview.users.disabled }}</b>
              <div class="admin-kpi-foot">
                <span class="ui-pill" :class="overview.users.disabled > 0 ? 'ui-pill-danger' : 'ui-pill-neutral'">
                  <span class="ui-dot" aria-hidden="true" />
                  {{ overview.users.disabled > 0 ? bi('已限制访问', 'Access Restricted') : bi('无受限账号', 'No Restricted Accounts') }}
                </span>
              </div>
            </article>

            <article class="admin-kpi-card" :class="overview.mail_configured ? 'is-ok' : 'is-warn'">
              <div class="admin-kpi-top">
                <span class="admin-kpi-label">{{ bi('邮件服务', 'Mail Service') }}</span>
                <span class="admin-kpi-icon" :class="overview.mail_configured ? 'is-success' : 'is-warning'" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2.5" /><path d="m4 7 8 6 8-6" /></svg>
                </span>
              </div>
              <b class="admin-kpi-value">{{ overview.mail_configured ? bi('已配置', 'Configured') : bi('未配置', 'Not Set') }}</b>
              <div class="admin-kpi-foot">
                <span class="ui-pill" :class="overview.mail_configured ? 'ui-pill-success' : 'ui-pill-warning'">
                  <span class="ui-dot" aria-hidden="true" />
                  {{ overview.mail_configured ? bi(`发信通道就绪 · ${overview.mail_hour_limit}/h`, `Delivery ready · ${overview.mail_hour_limit}/h`) : bi('需检查服务端邮件配置', 'Check server mail config') }}
                </span>
              </div>
            </article>
          </section>

          <section class="ui-card admin-ops-card" :aria-label="bi('管理明细', 'Admin details')">
            <div class="admin-ops-toolbar">
              <label class="admin-mobile-section">
                <span>{{ bi('管理分区', 'Admin section') }}</span>
                <select :value="tab" :disabled="busy" @change="changeTab(($event.target as HTMLSelectElement).value as AdminTab)">
                  <option v-for="item in tabItems" :key="item.id" :value="item.id">{{ item.label }}</option>
                </select>
              </label>
              <nav class="ui-segmented" :aria-label="bi('管理分类', 'Admin sections')">
                <button
                  v-for="item in tabItems"
                  :key="item.id"
                  type="button"
                  :aria-pressed="tab === item.id"
                  :disabled="busy"
                  @click="changeTab(item.id)"
                >
                  <svg v-if="item.id === 'users'" class="admin-tab-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /></svg>
                  <svg v-else-if="item.id === 'applications'" class="admin-tab-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 11l3 3L22 4" /><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" /></svg>
                  <svg v-else-if="item.id === 'invites'" class="admin-tab-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="7.5" cy="15.5" r="4.5" /><path d="m21 2-9.6 9.6" /><path d="m15.5 7.5 3 3L22 7l-3-3" /></svg>
                  <svg v-else-if="item.id === 'mail'" class="admin-tab-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2.5" /><path d="m4 7 8 6 8-6" /></svg>
                  <svg v-else-if="item.id === 'mcp'" class="admin-tab-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76Z" /></svg>
                  <svg v-else-if="item.id === 'feedback'" class="admin-tab-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H9l-4 4v-4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Z" /><path d="M8 9h8m-8 4h5" /></svg>
                  <svg v-else class="admin-tab-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z" /><path d="M14 3v6h6" /><path d="M8 13h8" /><path d="M8 17h5" /></svg>
                  {{ item.label }}
                  <span
                    v-if="item.id === 'applications' && (overview?.applications?.pending_review || 0) > 0"
                    class="ui-pill ui-pill-warning admin-tab-badge"
                  >
                    {{ overview?.applications?.pending_review }}
                  </span>
                </button>
              </nav>
            </div>

            <div v-if="tab !== 'feedback' && tab !== 'mcp'" class="admin-subbar">
              <div v-if="tab === 'users'" class="admin-filter-row" role="group" :aria-label="bi('按账号状态筛选', 'Filter by account status')">
                <button
                  v-for="f in userFilterItems"
                  :key="f.id"
                  type="button"
                  class="admin-filter-pill"
                  :aria-pressed="userFilter === f.id"
                  @click="userFilter = f.id"
                >
                  {{ f.label }}
                </button>
              </div>

              <div v-else-if="tab === 'applications'" class="admin-filter-row" role="group" :aria-label="bi('按申请审核状态筛选', 'Filter by review status')">
                <button
                  v-for="f in appFilterItems"
                  :key="f.id"
                  type="button"
                  class="admin-filter-pill"
                  :aria-pressed="appFilter === f.id"
                  @click="changeAppFilter(f.id)"
                >
                  {{ f.label }}
                </button>
              </div>

              <div v-else-if="tab === 'invites'" class="admin-filter-row" role="group" :aria-label="bi('按邀请码状态筛选', 'Filter by invite status')">
                <button
                  v-for="f in inviteFilterItems"
                  :key="f.id"
                  type="button"
                  class="admin-filter-pill"
                  :aria-pressed="inviteFilter === f.id"
                  @click="inviteFilter = f.id"
                >
                  {{ f.label }}
                </button>
              </div>

              <div v-else-if="tab === 'mail' && mailUsage.length" class="admin-filter-row" :aria-label="bi('全站发信配额', 'Sitewide mail quota')">
                <span
                  v-for="item in mailUsage"
                  :key="item.period"
                  class="ui-pill"
                  :class="item.warning ? 'ui-pill-warning' : 'ui-pill-neutral'"
                  :title="bi('重置时间 ', 'Resets at ') + formatDateTime(item.resets_at)"
                >
                  {{ mailPeriods[item.period] }} {{ item.used }} / {{ item.limit }}{{ item.warning ? bi(' · 接近上限', ' · Near limit') : '' }}
                </span>
              </div>

              <div class="admin-ops-controls">
                <label class="admin-search-box">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
                  <input
                    v-model="searchQuery"
                    type="search"
                    :placeholder="tab === 'users' ? bi('筛选邮箱或账号 ID…', 'Filter email or account ID…') : tab === 'applications' ? bi('筛选申请人邮箱、用户名、邀请码或备注…', 'Filter email, username, invite code, or note…') : tab === 'invites' ? bi('筛选邀请码或备注…', 'Filter invite code or note…') : tab === 'mail' ? bi('筛选邮件用途或状态…', 'Filter purpose or status…') : bi('筛选事件、结果或目标…', 'Filter event, result, or target…')"
                    :aria-label="bi('筛选当前列表', 'Filter current list')"
                  />
                </label>
                <span class="ui-pill ui-pill-neutral admin-count-pill">{{ bi(`当前页 ${visibleCount} 条`, `${visibleCount} on page`) }}</span>
                <button v-if="tab === 'invites'" type="button" class="button-primary admin-invite-add-btn" :disabled="busy" @click="openCreateInvite">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
                  {{ bi('新增邀请码', 'New Invite') }}
                </button>
              </div>
            </div>

            <AdminMcpPanel v-if="tab === 'mcp'" />
            <FeedbackPanel v-if="tab === 'feedback'" admin />
            <div v-if="tab !== 'feedback' && tab !== 'mcp'" class="admin-table-wrap">
              <table v-if="tab === 'users'" role="table" class="admin-table">
                <thead role="rowgroup">
                  <tr role="row">
                    <th role="columnheader" scope="col">{{ bi('邮箱与标识', 'Email & ID') }}</th>
                    <th role="columnheader" scope="col">{{ bi('状态', 'Status') }}</th>
                    <th role="columnheader" scope="col">{{ bi('角色', 'Role') }}</th>
                    <th role="columnheader" scope="col">{{ bi('活跃记录', 'Activity') }}</th>
                    <th role="columnheader" scope="col" class="admin-col-actions">{{ bi('操作', 'Actions') }}</th>
                  </tr>
                </thead>
                <tbody role="rowgroup">
                  <tr v-if="!filteredUsers.length" role="row">
                    <td role="cell" colspan="5" class="admin-empty-row">
                      {{ users.length ? bi('当前筛选条件下没有匹配的账号', 'No accounts match the current filter') : bi('暂无账号记录', 'No accounts found') }}
                    </td>
                  </tr>
                  <tr v-for="user in filteredUsers" :key="user.id" role="row">
                    <td role="cell" :data-mobile-label="bi('邮箱与标识', 'Email & ID')">
                      <div class="admin-user-cell">
                        <span class="admin-user-avatar" :class="{ 'is-admin': user.admin, 'is-disabled': user.disabled }" aria-hidden="true">
                          {{ userInitial(user.email) }}
                        </span>
                        <div class="admin-user-meta">
                          <strong class="admin-user-email">{{ user.email }}</strong>
                          <small class="admin-identifier">{{ user.id }}</small>
                        </div>
                      </div>
                    </td>
                    <td role="cell" :data-mobile-label="bi('状态', 'Status')">
                      <span
                        class="ui-pill"
                        :class="userStatusTone(user)"
                      >
                        <span class="ui-dot" aria-hidden="true" />
                        {{ userStatusLabel(user) }}
                      </span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('角色', 'Role')">
                      <span class="ui-pill" :class="user.admin ? 'ui-pill-accent' : 'ui-pill-neutral'">
                        {{ user.admin ? bi('管理员', 'Admin') : bi('用户', 'User') }}
                      </span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('活跃记录', 'Activity')">
                      <div class="admin-activity-cell">
                        <span>{{ user.last_login ? bi(`最近登录 ${formatDateTime(user.last_login)}`, `Last login ${formatDateTime(user.last_login)}`) : bi('暂无登录记录', 'No sign-ins yet') }}</span>
                        <small v-if="user.created_at">{{ bi('创建于 ', 'Created ') }}{{ formatDate(user.created_at) }}</small>
                      </div>
                    </td>
                    <td role="cell" :data-mobile-label="bi('操作', 'Actions')" class="admin-col-actions">
                      <div class="admin-row-actions">
                        <button type="button" :disabled="busy" @click="openQuota(user)">{{ bi('配额', 'Quota') }}</button>
                        <span v-if="user.id === identityUser?.id" class="ui-pill ui-pill-accent">{{ bi('当前账号', 'Current') }}</span>
                        <button
                          v-if="user.id !== identityUser?.id"
                          type="button"
                          :class="user.disabled ? '' : 'admin-btn-subtle-danger'"
                          :disabled="busy || (Boolean(user.disabled) && Boolean(user.approval_status) && user.approval_status !== 'approved')"
                          @click="open(user, user.disabled ? 'enable' : 'disable')"
                        >
                          {{ user.disabled ? bi('启用', 'Enable') : bi('禁用', 'Disable') }}
                        </button>
                        <button
                          v-if="user.id !== identityUser?.id"
                          type="button"
                          :disabled="busy || !user.active || user.disabled || (Boolean(user.approval_status) && user.approval_status !== 'approved')"
                          @click="open(user, user.admin ? 'revoke_admin' : 'grant_admin')"
                        >
                          {{ user.admin ? bi('撤销管理员', 'Revoke Admin') : bi('授予管理员', 'Grant Admin') }}
                        </button>
                        <button
                          v-if="user.id !== identityUser?.id"
                          type="button"
                          class="admin-btn-subtle-danger"
                          :disabled="busy"
                          @click="openDeleteUser(user)"
                        >
                          {{ bi('删除', 'Delete') }}
                        </button>
                      </div>
                    </td>
                  </tr>
                </tbody>
              </table>

              <table v-else-if="tab === 'applications'" role="table" class="admin-table">
                <thead role="rowgroup">
                  <tr role="row">
                    <th role="columnheader" scope="col">{{ bi('申请人', 'Applicant') }}</th>
                    <th role="columnheader" scope="col">{{ bi('邀请码与说明', 'Invite & Note') }}</th>
                    <th role="columnheader" scope="col">{{ bi('审核状态', 'Status') }}</th>
                    <th role="columnheader" scope="col">{{ bi('提交与验证', 'Submitted & Verified') }}</th>
                    <th role="columnheader" scope="col">{{ bi('审核记录', 'Review Record') }}</th>
                    <th role="columnheader" scope="col" class="admin-col-actions">{{ bi('操作', 'Actions') }}</th>
                  </tr>
                </thead>
                <tbody role="rowgroup">
                  <tr v-if="!filteredApplications.length" role="row">
                    <td role="cell" colspan="6" class="admin-empty-row">
                      {{ applications.length ? bi('当前筛选条件下没有匹配的注册申请', 'No matching registration applications') : bi('当前分类下暂无注册申请记录', 'No registration applications in this category') }}
                    </td>
                  </tr>
                  <tr v-for="item in filteredApplications" :key="item.id" role="row">
                    <td role="cell" :data-mobile-label="bi('申请人', 'Applicant')">
                      <div class="admin-user-cell">
                        <span class="admin-user-avatar" aria-hidden="true">
                          {{ userInitial(item.email) }}
                        </span>
                        <div class="admin-user-meta">
                          <strong class="admin-user-email">{{ item.username }} · {{ item.email }}</strong>
                          <small class="admin-identifier">{{ item.id }}</small>
                        </div>
                      </div>
                    </td>
                    <td role="cell" :data-mobile-label="bi('邀请码与说明', 'Invite & Note')">
                      <div class="admin-activity-cell">
                        <span><code class="admin-event-code">{{ item.invite_code || '—' }}</code></span>
                        <small :class="{ muted: !item.applicant_note }">{{ item.applicant_note || bi('未填写申请说明', 'No applicant note') }}</small>
                      </div>
                    </td>
                    <td role="cell" :data-mobile-label="bi('审核状态', 'Status')">
                      <span class="ui-pill" :class="appStatusTone(item.status)">
                        <span class="ui-dot" aria-hidden="true" />
                        {{ appStatusLabel(item.status) }}
                      </span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('提交与验证', 'Submitted & Verified')">
                      <div class="admin-activity-cell">
                        <span>{{ bi('提交 ', 'Submitted ') }}{{ formatDateTime(item.created_at) }}</span>
                        <small>{{ item.email_verified_at ? bi(`验证 ${formatDateTime(item.email_verified_at)}`, `Verified ${formatDateTime(item.email_verified_at)}`) : bi('尚未验证邮箱', 'Email unverified') }}</small>
                      </div>
                    </td>
                    <td role="cell" :data-mobile-label="bi('审核记录', 'Review Record')">
                      <div v-if="item.reviewed_at" class="admin-activity-cell">
                        <span>{{ item.reviewer_email ? bi(`审核人 ${item.reviewer_email}`, `By ${item.reviewer_email}`) : bi('已审核', 'Reviewed') }} · {{ formatDateTime(item.reviewed_at) }}</span>
                        <small v-if="item.review_note">{{ item.review_note }}</small>
                      </div>
                      <span v-else class="muted">—</span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('操作', 'Actions')" class="admin-col-actions">
                      <div v-if="item.status === 'pending_review'" class="admin-row-actions">
                        <button type="button" class="button-primary" :disabled="busy" @click="openReview(item, 'approve')">{{ bi('批准', 'Approve') }}</button>
                        <button type="button" class="admin-btn-subtle-danger" :disabled="busy" @click="openReview(item, 'reject')">{{ bi('拒绝', 'Reject') }}</button>
                      </div>
                      <span v-else class="muted">{{ item.status === 'pending_email' ? bi('等待验证', 'Awaiting verification') : bi('已处理', 'Processed') }}</span>
                    </td>
                  </tr>
                </tbody>
              </table>

              <table v-else-if="tab === 'invites'" role="table" class="admin-table">
                <thead role="rowgroup">
                  <tr role="row">
                    <th role="columnheader" scope="col">{{ bi('邀请码', 'Invite Code') }}</th>
                    <th role="columnheader" scope="col">{{ bi('备注', 'Note') }}</th>
                    <th role="columnheader" scope="col">{{ bi('使用次数', 'Uses') }}</th>
                    <th role="columnheader" scope="col">{{ bi('状态', 'Status') }}</th>
                    <th role="columnheader" scope="col">{{ bi('有效期与创建时间', 'Expiry & Created') }}</th>
                    <th role="columnheader" scope="col" class="admin-col-actions">{{ bi('操作', 'Actions') }}</th>
                  </tr>
                </thead>
                <tbody role="rowgroup">
                  <tr v-if="!filteredInvites.length" role="row">
                    <td role="cell" colspan="6" class="admin-empty-row">
                      {{ invites.length ? bi('当前筛选条件下没有匹配的邀请码', 'No matching invite codes') : bi('暂无邀请码记录，点击右侧「新增邀请码」创建', 'No invite codes yet; click "New Invite" on the right to create one') }}
                    </td>
                  </tr>
                  <tr v-for="invite in filteredInvites" :key="invite.id" role="row">
                    <td role="cell" :data-mobile-label="bi('邀请码', 'Invite Code')">
                      <div class="admin-invite-code-cell">
                        <code class="admin-event-code">{{ invite.code }}</code>
                        <button type="button" class="admin-copy-btn" @click="copyInviteCode(invite)">
                          {{ copiedInviteId === invite.id ? bi('已复制', 'Copied') : bi('复制', 'Copy') }}
                        </button>
                      </div>
                    </td>
                    <td role="cell" :data-mobile-label="bi('备注', 'Note')">
                      <span class="admin-invite-note" :class="{ muted: !invite.note }" :title="invite.note || undefined">
                        {{ invite.note || '—' }}
                      </span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('使用次数', 'Uses')">
                      <span class="ui-pill ui-pill-mono">
                        {{ invite.used_count }} / {{ invite.max_uses === null ? bi('不限', 'Unlimited') : invite.max_uses }}
                      </span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('状态', 'Status')">
                      <span class="ui-pill" :class="inviteStatusTone(invite.status)">
                        <span class="ui-dot" aria-hidden="true" />
                        {{ inviteStatusLabel(invite.status) }}
                      </span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('有效期与创建时间', 'Expiry & Created')">
                      <div class="admin-activity-cell">
                        <span>{{ invite.expires_at ? bi(`过期于 ${formatDateTime(invite.expires_at)}`, `Expires ${formatDateTime(invite.expires_at)}`) : bi('永不过期', 'Never expires') }}</span>
                        <small>{{ bi('创建于 ', 'Created ') }}{{ formatDateTime(invite.created_at) }}<template v-if="invite.last_used_at"> · {{ bi('最近使用 ', 'Last used ') }}{{ formatDateTime(invite.last_used_at) }}</template></small>
                      </div>
                    </td>
                    <td role="cell" :data-mobile-label="bi('操作', 'Actions')" class="admin-col-actions">
                      <div class="admin-row-actions">
                        <button type="button" class="admin-btn-subtle-danger" :disabled="busy" @click="openDeleteInvite(invite)">{{ bi('删除', 'Delete') }}</button>
                      </div>
                    </td>
                  </tr>
                </tbody>
              </table>

              <table v-else-if="tab === 'mail'" role="table" class="admin-table">
                <thead role="rowgroup">
                  <tr role="row">
                    <th role="columnheader" scope="col">{{ bi('用途', 'Purpose') }}</th>
                    <th role="columnheader" scope="col">{{ bi('提交状态', 'State') }}</th>
                    <th role="columnheader" scope="col">{{ bi('尝试', 'Attempts') }}</th>
                    <th role="columnheader" scope="col">{{ bi('诊断类别', 'Diagnostic') }}</th>
                    <th role="columnheader" scope="col" class="admin-col-actions">{{ bi('操作', 'Actions') }}</th>
                  </tr>
                </thead>
                <tbody role="rowgroup">
                  <tr v-if="!filteredMails.length" role="row">
                    <td role="cell" colspan="5" class="admin-empty-row">
                      {{ mails.length ? bi('当前筛选条件下没有匹配的邮件记录', 'No matching mail records') : bi('暂无邮件发送队列记录', 'No mail queue records') }}
                    </td>
                  </tr>
                  <tr v-for="mail in filteredMails" :key="mail.id" role="row">
                    <td role="cell" :data-mobile-label="bi('用途', 'Purpose')">
                      <div class="admin-user-meta">
                        <strong>{{ mailPurposeLabel(mail.purpose) }}</strong>
                        <small v-if="mailPurposeLabel(mail.purpose) !== mail.purpose" class="admin-identifier">{{ mail.purpose }}</small>
                      </div>
                    </td>
                    <td role="cell" :data-mobile-label="bi('提交状态', 'State')">
                      <span class="ui-pill" :class="mailStateTone(mail.state)">
                        <span class="ui-dot" aria-hidden="true" />
                        {{ mail.state }}
                      </span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('尝试', 'Attempts')"><span class="ui-pill ui-pill-mono">{{ mail.attempts }} {{ bi('次', 'tries') }}</span></td>
                    <td role="cell" :data-mobile-label="bi('诊断类别', 'Diagnostic')">
                      <code v-if="mail.error_class" class="admin-event-code">{{ mail.error_class }}</code>
                      <span v-else class="muted">—</span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('操作', 'Actions')" class="admin-col-actions">
                      <button v-if="mail.state === 'failed'" type="button" :disabled="busy" @click="openRetryDialog(mail)">{{ bi('重试', 'Retry') }}</button>
                      <span v-else class="muted">—</span>
                    </td>
                  </tr>
                </tbody>
              </table>

              <table v-else role="table" class="admin-table">
                <thead role="rowgroup">
                  <tr role="row">
                    <th role="columnheader" scope="col">{{ bi('时间', 'Time') }}</th>
                    <th role="columnheader" scope="col">{{ bi('事件', 'Event') }}</th>
                    <th role="columnheader" scope="col">{{ bi('结果', 'Result') }}</th>
                    <th role="columnheader" scope="col">{{ bi('目标', 'Target') }}</th>
                    <th role="columnheader" scope="col">{{ bi('备注', 'Reason') }}</th>
                  </tr>
                </thead>
                <tbody role="rowgroup">
                  <tr v-if="!filteredEvents.length" role="row">
                    <td role="cell" colspan="5" class="admin-empty-row">
                      {{ events.length ? bi('当前筛选条件下没有匹配的审计记录', 'No matching audit records') : bi('暂无安全审计日志', 'No security audit logs') }}
                    </td>
                  </tr>
                  <tr v-for="event in filteredEvents" :key="event.id" role="row">
                    <td role="cell" :data-mobile-label="bi('时间', 'Time')" class="admin-time-cell">{{ formatDateTime(event.created_at) }}</td>
                    <td role="cell" :data-mobile-label="bi('事件', 'Event')"><code class="admin-event-code">{{ event.event }}</code></td>
                    <td role="cell" :data-mobile-label="bi('结果', 'Result')">
                      <span class="ui-pill" :class="auditResultTone(event.result)">
                        <span class="ui-dot" aria-hidden="true" />
                        {{ event.result }}
                      </span>
                    </td>
                    <td role="cell" :data-mobile-label="bi('目标', 'Target')"><span class="admin-identifier">{{ event.target || '—' }}</span></td>
                    <td role="cell" :data-mobile-label="bi('备注', 'Reason')">
                      <span v-if="event.reason" class="ui-pill ui-pill-neutral">{{ event.reason }}</span>
                      <span v-else class="muted">—</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div v-if="tab !== 'feedback' && tab !== 'mcp' && showPagination" class="admin-pagination">
              <button type="button" :disabled="busy || page <= 1" @click="page--; void load()">{{ bi('上一页', 'Previous') }}</button>
              <span class="admin-page-indicator">{{ bi(`第 ${page} 页`, `Page ${page}`) }}</span>
              <button type="button" :disabled="busy || !hasMore" @click="page++; void load()">{{ bi('下一页', 'Next') }}</button>
            </div>
          </section>
        </div>
      </div>
    </section>

    <dialog ref="dialog" class="project-dialog admin-action-dialog">
      <form class="admin-dialog-form" @submit.prevent="confirm">
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2>{{ labels[action] || action }}</h2>
            <p class="dialog-subtitle">{{ bi('此操作会写入安全审计日志，并立即撤销目标账号的旧登录会话。', 'This action is logged in the security audit trail and immediately revokes active sessions for the target account.') }}</p>
          </div>
          <button type="button" class="dialog-close" :aria-label="bi('关闭弹窗', 'Close dialog')" :disabled="busy" @click="closeActionDialog">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </div>

        <div v-if="target" class="admin-dialog-target">
          <span class="admin-user-avatar" :class="{ 'is-admin': target.admin }" aria-hidden="true">{{ userInitial(target.email) }}</span>
          <div class="admin-user-meta">
            <strong>{{ target.email }}</strong>
            <small class="admin-identifier">{{ target.id }}</small>
          </div>
        </div>

        <div class="admin-dialog-field">
          <span class="admin-dialog-label">{{ bi('操作原因', 'Reason') }}</span>
          <SettingsSelect v-model="reason" :label="bi('操作原因', 'Reason')" :options="reasonOptions" :disabled="busy" />
        </div>

        <StatusNotice v-if="error" :title="bi('操作未完成', 'Operation failed')" :message="error" @dismiss="error = ''" />

        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeActionDialog">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="button-primary" :disabled="busy">{{ bi('确认操作', 'Confirm Action') }}</button>
        </div>
      </form>
    </dialog>

    <dialog ref="quotaDialog" class="project-dialog admin-action-dialog" aria-labelledby="account-quota-heading">
      <form v-if="quota && quotaTarget" class="admin-dialog-form" @submit.prevent="saveQuota">
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2 id="account-quota-heading">{{ bi('账号配额', 'Account Quota') }}</h2>
            <p class="dialog-subtitle">{{ quotaTarget.email }}</p>
          </div>
        </div>
        <p class="muted small">{{ bi(`本小时已使用 ${quota.model_requests} 次模型请求、${quota.astronomy_queries} 次天文查询。当前存储 ${(quota.storage_bytes / 1048576).toFixed(1)} MiB。`, `Used this hour: ${quota.model_requests} model requests, ${quota.astronomy_queries} astronomy queries. Current storage: ${(quota.storage_bytes / 1048576).toFixed(1)} MiB.`) }}</p>
        <label v-for="field in limitFields" :key="field.key" class="admin-dialog-field">
          <span class="admin-dialog-label">{{ field.label }}</span>
          <input v-model.number="quota.limits[field.key]" type="number" :min="field.min" :max="field.max" step="1" required :disabled="busy">
        </label>
        <StatusNotice v-if="quotaError" :title="bi('配额保存未完成', 'Failed to save quota')" :message="quotaError" @dismiss="quotaError = ''" />
        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialogWithMotion(quotaDialog)">{{ bi('关闭', 'Close') }}</button>
          <button type="submit" class="button-primary" :disabled="busy">{{ bi('保存配额', 'Save Quota') }}</button>
        </div>
      </form>
    </dialog>

    <dialog ref="mailDialog" class="project-dialog admin-action-dialog">
      <form class="admin-dialog-form" @submit.prevent="confirmRetryMail">
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2>{{ bi('重试投递邮件', 'Retry Mail Delivery') }}</h2>
            <p class="dialog-subtitle">{{ bi('重新提交给邮件服务商不代表用户已实际收到，请结合诊断类别核对。', 'Re-submitting to the mail provider does not guarantee inbox receipt; review diagnostic details as well.') }}</p>
          </div>
          <button type="button" class="dialog-close" :aria-label="bi('关闭弹窗', 'Close dialog')" :disabled="busy" @click="closeDialogWithMotion(mailDialog)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </div>

        <div v-if="retryTarget" class="admin-dialog-target">
          <div class="admin-user-meta">
            <strong>{{ mailPurposeLabel(retryTarget.purpose) }}</strong>
            <small class="admin-identifier">{{ bi(`已尝试 ${retryTarget.attempts} 次`, `${retryTarget.attempts} attempts`) }} · {{ retryTarget.error_class || bi('未知错误', 'Unknown error') }}</small>
          </div>
        </div>

        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialogWithMotion(mailDialog)">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="button-primary" :disabled="busy">{{ bi('确认重试', 'Confirm Retry') }}</button>
        </div>
      </form>
    </dialog>

    <dialog ref="createInviteDialog" class="project-dialog admin-action-dialog" aria-labelledby="create-invite-heading">
      <form class="admin-dialog-form" @submit.prevent="submitCreateInvite">
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2 id="create-invite-heading">{{ bi('新增邀请码', 'Create Invite Code') }}</h2>
            <p class="dialog-subtitle">{{ bi('未注册邮箱提交注册时必须提供可用邀请码，才可发送账号激活邮件。', 'Unregistered emails must provide a valid invite code to request an activation email.') }}</p>
          </div>
          <button type="button" class="dialog-close" :aria-label="bi('关闭弹窗', 'Close dialog')" :disabled="busy" @click="closeDialogWithMotion(createInviteDialog)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </div>

        <label class="admin-dialog-field">
          <span class="admin-dialog-label">{{ bi('自定义邀请码（可选）', 'Custom Invite Code (optional)') }}</span>
          <input
            v-model="newInviteCode"
            type="text"
            :placeholder="bi('留空自动生成随机码（如 SF-XXXX-XXXX）', 'Leave blank for auto-generated code (e.g. SF-XXXX-XXXX)')"
            maxlength="64"
            autocomplete="off"
            spellcheck="false"
            :disabled="busy"
          />
          <small class="admin-dialog-hint">{{ bi('支持 4 至 64 位字母、数字、短横线或下划线，提交时统一转为大写校验。', '4–64 letters, digits, hyphens, or underscores; validated uppercase on submit.') }}</small>
        </label>

        <div class="admin-dialog-field">
          <span class="admin-dialog-label">{{ bi('可用次数', 'Usage Limit') }}</span>
          <SettingsSelect v-model="newInviteUsageMode" :label="bi('可用次数', 'Usage Limit')" :options="inviteUsageOptions" :disabled="busy" />
        </div>

        <label v-if="newInviteUsageMode === 'custom'" class="admin-dialog-field">
          <span class="admin-dialog-label">{{ bi('次数上限', 'Max Uses') }}</span>
          <input v-model.number="newInviteMaxUses" type="number" min="1" max="10000" step="1" required :disabled="busy" />
        </label>

        <div class="admin-dialog-field">
          <span class="admin-dialog-label">{{ bi('有效期', 'Expiration') }}</span>
          <SettingsSelect v-model="newInviteExpiryMode" :label="bi('有效期', 'Expiration')" :options="inviteExpiryOptions" :disabled="busy" />
        </div>

        <label v-if="newInviteExpiryMode === 'custom'" class="admin-dialog-field">
          <span class="admin-dialog-label">{{ bi('有效天数', 'Valid Days') }}</span>
          <input v-model.number="newInviteExpiryDays" type="number" min="1" max="3650" step="1" required :disabled="busy" />
        </label>

        <label class="admin-dialog-field">
          <span class="admin-dialog-label">{{ bi('备注（可选）', 'Note (optional)') }}</span>
          <input
            v-model="newInviteNote"
            type="text"
            :placeholder="bi('例如：发放对象或批次说明', 'e.g., recipient group or batch note')"
            maxlength="120"
            :disabled="busy"
          />
        </label>

        <StatusNotice v-if="inviteDialogError" :title="bi('创建邀请码失败', 'Failed to create invite')" :message="inviteDialogError" @dismiss="inviteDialogError = ''" />

        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialogWithMotion(createInviteDialog)">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="button-primary" :disabled="busy">{{ bi('创建邀请码', 'Create Invite') }}</button>
        </div>
      </form>
    </dialog>

    <dialog ref="deleteInviteDialog" class="project-dialog admin-action-dialog" aria-labelledby="delete-invite-heading">
      <form class="admin-dialog-form" @submit.prevent="confirmDeleteInvite">
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2 id="delete-invite-heading">{{ bi('删除邀请码', 'Delete Invite Code') }}</h2>
            <p class="dialog-subtitle">{{ bi('删除后该邀请码将立即失效，无法再用于发送新账号激活邮件（已发起激活或已注册账号不受影响）。', 'This code will immediately stop working for new registrations (existing or already-activated accounts are unaffected).') }}</p>
          </div>
          <button type="button" class="dialog-close" :aria-label="bi('关闭弹窗', 'Close dialog')" :disabled="busy" @click="closeDialogWithMotion(deleteInviteDialog)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </div>

        <div v-if="deleteInviteTarget" class="admin-dialog-target">
          <div class="admin-user-meta">
            <strong><code class="admin-event-code">{{ deleteInviteTarget.code }}</code></strong>
            <small class="admin-identifier">
              {{ bi(`已使用 ${deleteInviteTarget.used_count} 次`, `Used ${deleteInviteTarget.used_count} times`) }}{{ deleteInviteTarget.note ? ` · ${deleteInviteTarget.note}` : '' }}
            </small>
          </div>
        </div>

        <StatusNotice v-if="deleteInviteError" :title="bi('删除邀请码失败', 'Failed to delete invite')" :message="deleteInviteError" @dismiss="deleteInviteError = ''" />

        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialogWithMotion(deleteInviteDialog)">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="button-primary" :disabled="busy">{{ bi('确认删除', 'Confirm Delete') }}</button>
        </div>
      </form>
    </dialog>

    <dialog ref="reviewDialog" class="project-dialog admin-action-dialog" aria-labelledby="review-app-heading">
      <form class="admin-dialog-form" @submit.prevent="submitReview">
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2 id="review-app-heading">{{ reviewDecision === 'approve' ? bi('批准注册申请', 'Approve Application') : bi('拒绝注册申请', 'Reject Application') }}</h2>
            <p class="dialog-subtitle">
              {{
                reviewDecision === 'approve'
                  ? bi('批准后将启用该账号、开放科研工作台业务访问，并向申请人发送通知邮件。', 'Approving activates the account, enables workbench access, and emails the applicant.')
                  : bi('拒绝后该账号仍不可访问业务功能，审核备注将附带在通知邮件及状态查询中。', 'Rejecting keeps workbench access disabled; your review note is included in the email and status check.')
              }}
            </p>
          </div>
          <button type="button" class="dialog-close" :aria-label="bi('关闭弹窗', 'Close dialog')" :disabled="busy" @click="closeDialogWithMotion(reviewDialog)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </div>

        <div v-if="reviewTarget" class="admin-dialog-target">
          <span class="admin-user-avatar" aria-hidden="true">{{ userInitial(reviewTarget.email) }}</span>
          <div class="admin-user-meta">
            <strong>{{ reviewTarget.username }} · {{ reviewTarget.email }}</strong>
            <small class="admin-identifier">
              {{ bi('邀请码 ', 'Invite ') }}{{ reviewTarget.invite_code || '—' }}{{ reviewTarget.applicant_note ? ` · ${reviewTarget.applicant_note}` : '' }}
            </small>
          </div>
        </div>

        <label class="admin-dialog-field">
          <span class="admin-dialog-label">{{ reviewDecision === 'reject' ? bi('审核备注（拒绝时必填）', 'Review Note (required for rejection)') : bi('审核备注（选填）', 'Review Note (optional)') }}</span>
          <textarea
            v-model="reviewNote"
            rows="3"
            maxlength="300"
            :required="reviewDecision === 'reject'"
            :placeholder="reviewDecision === 'reject' ? bi('请说明拒绝原因，申请人将在通知中看到此说明', 'Explain why the application is rejected (visible to applicant)') : bi('可填写欢迎说明或核查备注', 'Optional welcome note or review memo')"
            :disabled="busy"
          />
        </label>

        <StatusNotice v-if="reviewDialogError" :title="bi('审核操作未完成', 'Review failed')" :message="reviewDialogError" @dismiss="reviewDialogError = ''" />

        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialogWithMotion(reviewDialog)">{{ bi('取消', 'Cancel') }}</button>
          <button
            type="submit"
            :class="reviewDecision === 'approve' ? 'button-primary' : 'button-danger'"
            :disabled="busy"
          >
            {{ reviewDecision === 'approve' ? bi('确认批准', 'Confirm Approve') : bi('确认拒绝', 'Confirm Reject') }}
          </button>
        </div>
      </form>
    </dialog>

    <dialog ref="deleteUserDialog" class="project-dialog admin-action-dialog" aria-labelledby="delete-user-heading" @cancel="closeDeleteUser">
      <form class="admin-dialog-form" @submit.prevent="confirmDeleteUser">
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2 id="delete-user-heading">{{ bi('永久删除账号', 'Permanently Delete Account') }}</h2>
            <p class="dialog-subtitle">{{ bi('删除后将立即撤销该账号所有会话，并同步永久清空其名下全部会话、科研项目、知识库文档、文献收藏、绘图、计算任务、头像与反馈数据，且无法恢复。', 'Immediately revokes all sessions and permanently purges every conversation, project, document, literature item, plot, compute task, avatar, and feedback entry owned by this account. Cannot be undone.') }}</p>
          </div>
          <button type="button" class="dialog-close" :aria-label="bi('关闭弹窗', 'Close dialog')" :disabled="busy" @click="closeDeleteUser">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </div>

        <div v-if="deleteUserTarget" class="admin-dialog-target">
          <span class="admin-user-avatar" :class="{ 'is-admin': deleteUserTarget.admin, 'is-disabled': deleteUserTarget.disabled }" aria-hidden="true">{{ userInitial(deleteUserTarget.email) }}</span>
          <div class="admin-user-meta">
            <strong>{{ deleteUserTarget.email }}</strong>
            <small class="admin-identifier">{{ deleteUserTarget.id }}</small>
          </div>
        </div>

        <div class="admin-dialog-field">
          <span class="admin-dialog-label">{{ bi('操作原因', 'Reason') }}</span>
          <SettingsSelect v-model="deleteUserReason" :label="bi('操作原因', 'Reason')" :options="reasonOptions" :disabled="busy" />
        </div>

        <label class="admin-delete-confirm-check">
          <input v-model="deleteUserConfirm" type="checkbox" :disabled="busy" />
          <span>{{ bi('我已核对目标账号，确认永久删除该账号及其全部科研数据且不可恢复', 'I confirm permanent deletion of this account and all associated research data') }}</span>
        </label>

        <StatusNotice v-if="deleteUserError" :title="bi('删除账号失败', 'Failed to delete account')" :message="deleteUserError" @dismiss="deleteUserError = ''" />

        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDeleteUser">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="button-danger" :disabled="busy || !deleteUserConfirm">
            {{ busy ? bi('正在删除并清理数据…', 'Deleting & purging…') : bi('确认永久删除', 'Permanently Delete') }}
          </button>
        </div>
      </form>
    </dialog>
  </main>
</template>

<style scoped>
.admin-kpi-btn {
  cursor: pointer;
  font: inherit;
}

.admin-tab-badge {
  margin-left: 4px;
  padding: 1px 6px;
  font-size: 11px;
}

.admin-dialog-field textarea {
  width: 100%;
  box-sizing: border-box;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  padding: 8px 10px;
  font: inherit;
}

.admin-delete-confirm-check {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  border: 1px solid color-mix(in srgb, var(--danger) 28%, var(--line));
  background: color-mix(in srgb, var(--danger-soft) 55%, var(--surface-card));
  color: var(--ink);
  font-size: 13px;
  line-height: 1.5;
  cursor: pointer;
}

.admin-delete-confirm-check input[type='checkbox'] {
  width: 16px;
  height: 16px;
  margin-top: 2px;
  flex: none;
  accent-color: var(--danger);
}

.admin-mobile-section { display: none; }
@media (max-width: 680px) {
  .admin-workspace .admin-mobile-section {
    display: grid;
    gap: 5px;
    width: 100%;
    color: var(--muted);
    font-weight: 600;
  }
  .admin-mobile-section select {
    min-height: 44px;
    border: 1px solid var(--line);
    border-radius: 9px;
    background: var(--surface-card);
    color: var(--ink);
    font-size: 16px;
  }
  .admin-workspace .admin-ops-toolbar > .ui-segmented { display: none; }
  .admin-workspace .admin-table-wrap { overflow: visible; border: 0; background: none; }
  .admin-table-wrap .admin-table,
  .admin-table-wrap .admin-table tbody { display: block; min-width: 0; width: 100%; background: transparent; }
  .admin-table-wrap .admin-table thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .admin-table-wrap .admin-table tbody tr {
    display: grid;
    gap: 0;
    margin-block: 0 10px;
    padding: 6px 11px;
    border: 1px solid var(--line);
    border-radius: 12px;
    background: var(--surface-card);
  }
  .admin-table-wrap .admin-table tbody td {
    display: block;
    min-width: 0;
    max-width: 100%;
    padding: 8px 0;
    white-space: normal;
    text-align: start;
    overflow-wrap: anywhere;
  }
  .admin-table-wrap .admin-table tbody td:last-child { border-bottom: 0; }
  .admin-table-wrap .admin-table tbody td.admin-col-actions { width: auto; }
  .admin-table-wrap .admin-table td[data-mobile-label]::before {
    display: block;
    margin-bottom: 3px;
    color: var(--muted);
    font: 600 11px/1.35 var(--font-ui);
    content: attr(data-mobile-label);
  }
  .admin-workspace :is(.admin-filter-pill, .admin-ops-controls button, .admin-ops-controls input, .admin-row-actions button, .admin-table td button) { min-height: 44px; }
  .admin-workspace .admin-ops-controls input { font-size: 16px; }
  .admin-workspace .admin-table td :is(code, .admin-identifier) { white-space: normal; overflow-wrap: anywhere; }
  .admin-workspace .admin-ops-toolbar { align-items: stretch; }
}
</style>
