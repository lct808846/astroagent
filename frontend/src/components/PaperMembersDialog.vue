<script setup lang="ts">
import { BRAND } from '../i18n/brand'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, ref } from 'vue'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'
import {
  papersApi,
  type PaperInvitationSummary,
  type PaperInviteRole,
  type PaperMemberSummary,
  type PaperRole,
} from '../api/papers'
import { useI18n } from '../stores/locale'

const props = defineProps<{
  paperId: string
  paperTitle: string
  myRole: PaperRole
  members: PaperMemberSummary[]
  invitations: PaperInvitationSummary[]
}>()

const emit = defineEmits<{
  updated: []
}>()

const { bi, intlLocale } = useI18n()

const dialogRef = ref<HTMLDialogElement | null>(null)
const account = ref('')
const inviteRole = ref<PaperInviteRole>('reviewer')
const inviteCanDownload = ref(false)
const inviteMessage = ref('')
const busy = ref(false)
const error = ref('')
const toast = ref('')

const directoryUsers = ref<{ user_id: string; username: string; email: string }[]>([])
const directoryLoading = ref(false)
const directoryQuery = ref('')

async function loadDirectory() {
  const query = directoryQuery.value.trim()
  if (!query || directoryLoading.value) return
  directoryLoading.value = true
  directoryUsers.value = []
  try {
    const res = await papersApi.directoryUsers(query)
    directoryUsers.value = res.items
  } catch {
    directoryUsers.value = []
  } finally {
    directoryLoading.value = false
  }
}

function pickDirectoryUser(id: string) {
  const user = directoryUsers.value.find(u => u.user_id === id)
  if (user) account.value = user.email || user.username
}

const isOwner = computed(() => props.myRole === 'owner')

const roleOptions = computed<UiSelectOption<PaperInviteRole>[]>(() => [
  { value: 'reviewer', label: bi('审阅者 · 阅读预览、批注与提交修改建议', 'Reviewer · Read, comment & suggest edits') },
  { value: 'editor', label: bi('共同编辑者 · 直接编辑正文与触发编译', 'Co-editor · Edit manuscript & compile PDF') },
])

const compactRoleOptions = computed<UiSelectOption<PaperInviteRole>[]>(() => [
  { value: 'reviewer', label: bi('审阅者', 'Reviewer') },
  { value: 'editor', label: bi('共同编辑者', 'Co-editor') },
])

async function open() {
  error.value = ''
  toast.value = ''
  account.value = ''
  inviteRole.value = 'reviewer'
  inviteCanDownload.value = false
  inviteMessage.value = ''
  await nextTick()
  dialogRef.value?.showModal()
  directoryQuery.value = ''
  directoryUsers.value = []
}

function close() {
  if (busy.value) return
  void closeDialogWithMotion(dialogRef.value)
}

async function sendInvite() {
  if (!account.value.trim() || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await papersApi.invite(props.paperId, {
      account: account.value.trim(),
      role: inviteRole.value,
      can_download: inviteRole.value === 'editor' ? inviteCanDownload.value : false,
      message: inviteMessage.value.trim(),
    })
    account.value = ''
    inviteMessage.value = ''
    toast.value = bi('私密邀请已发出，等待对方登录接受。', 'Private invitation sent. Waiting for recipient to accept.')
    emit('updated')
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('发送邀请失败。', 'Failed to send invitation.')
  } finally {
    busy.value = false
  }
}

async function cancelInvite(invId: string) {
  busy.value = true
  error.value = ''
  try {
    await papersApi.revokeInvitation(props.paperId, invId)
    toast.value = bi('已撤回待处理邀请。', 'Pending invitation revoked.')
    emit('updated')
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('撤回邀请失败。', 'Failed to revoke invitation.')
  } finally {
    busy.value = false
  }
}

async function changeMemberRole(member: PaperMemberSummary, nextRole: PaperInviteRole) {
  if (busy.value || member.role === nextRole) return
  busy.value = true
  error.value = ''
  try {
    await papersApi.updateMember(props.paperId, member.user_id, {
      role: nextRole,
      can_download: nextRole === 'editor' ? member.can_download : false,
    })
    toast.value = bi(`已更新 ${member.username} 的协作者角色。`, `Updated role for ${member.username}.`)
    emit('updated')
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('调整角色失败。', 'Failed to update role.')
  } finally {
    busy.value = false
  }
}

async function toggleDownload(member: PaperMemberSummary) {
  if (busy.value || member.role !== 'editor') return
  busy.value = true
  error.value = ''
  try {
    await papersApi.updateMember(props.paperId, member.user_id, {
      can_download: !member.can_download,
    })
    toast.value = !member.can_download
      ? bi(`已授予 ${member.username} 下载 PDF 与源码的权限。`, `Granted download permission to ${member.username}.`)
      : bi(`已收回 ${member.username} 的下载权限。`, `Revoked download permission from ${member.username}.`)
    emit('updated')
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('更新下载权限失败。', 'Failed to update download permission.')
  } finally {
    busy.value = false
  }
}

async function revokeMember(member: PaperMemberSummary) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await papersApi.revokeMember(props.paperId, member.user_id)
    toast.value = bi(`已撤销 ${member.username} 的访问权限并关闭其协作连接。`, `Revoked access for ${member.username} and closed their session.`)
    emit('updated')
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('撤销权限失败。', 'Failed to revoke member.')
  } finally {
    busy.value = false
  }
}

function roleLabel(role: PaperRole): string {
  if (role === 'owner') return bi('所有者', 'Owner')
  if (role === 'editor') return bi('共同编辑者', 'Co-editor')
  return bi('审阅者', 'Reviewer')
}

defineExpose({ open, close })
</script>

<template>
  <dialog ref="dialogRef" class="project-dialog paper-modal-dialog paper-members-dialog" @cancel="busy && $event.preventDefault()">
    <StatusNotice v-if="error" :title="bi('权限操作未完成', 'Permission Action Failed')" :message="error" @dismiss="error = ''" />
    <SuccessToast v-if="toast" :message="toast" @dismiss="toast = ''" />

    <div class="dialog-header">
      <div class="dialog-header-copy">
        <h2>{{ bi('私密邀请与协作者权限', 'Private Invitations & Permissions') }}</h2>
        <p class="small muted">{{ paperTitle }} · {{ bi('论文权限独立于科研项目，撤销后立即断连并禁止读取产物。', 'Independent of project membership. Revoking closes active connections immediately.') }}</p>
      </div>
      <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="close">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
      </button>
    </div>

    <div class="paper-modal-body">
      <form v-if="isOwner" class="paper-invite-form" @submit.prevent="sendInvite">
        <div class="paper-field paper-directory-field">
          <label class="paper-field-label">{{ bi('查找已知账号', 'Find a known account') }}<input v-model="directoryQuery" :placeholder="bi('完整邮箱或用户名', 'Exact email or username')" @keydown.enter.prevent="loadDirectory" /></label>
          <button type="button" :disabled="directoryLoading || !directoryQuery.trim()" @click="loadDirectory">{{ bi('查找', 'Find') }}</button>
          <span class="paper-field-label">{{ bi('从账号中选择', 'Pick from accounts') }}</span>
          <UiSelect
            v-if="directoryUsers.length"
            :model-value="''"
            :options="directoryUsers.map(u => ({ value: u.user_id, label: u.email ? `${u.username}（${u.email}）` : u.username }))"
            :placeholder="bi('选择在线账号…', 'Select an account…')"
            :aria-label="bi('选择要邀请的账号', 'Select account to invite')"
            @update:model-value="pickDirectoryUser($event as string)"
          />
        </div>
        <div class="paper-invite-row">
          <label class="paper-field paper-invite-account">
            <span class="paper-field-label">{{ bi(`受邀 ${BRAND.productName} 账号（邮箱或用户名）`, 'Invitee Firmament Account (Email or Username)') }}</span>
            <input
              v-model="account"
              type="text"
              maxlength="254"
              required
              :placeholder="bi('输入导师或学生的注册邮箱 / 用户名', 'Enter advisor or student email / username')"
            />
          </label>
          <div class="paper-field paper-invite-role">
            <span class="paper-field-label">{{ bi('授予角色', 'Role') }}</span>
            <UiSelect v-model="inviteRole" :options="roleOptions" :aria-label="bi('选择协作者角色', 'Select collaborator role')" />
          </div>
        </div>

        <div v-if="inviteRole === 'editor'" class="paper-toggle-row">
          <label class="paper-checkbox-label">
            <input v-model="inviteCanDownload" type="checkbox" />
            <span>{{ bi('允许该共同编辑者下载编译 PDF 与源码 ZIP', 'Allow this co-editor to download compiled PDF and source ZIP') }}</span>
          </label>
        </div>

        <div class="paper-invite-footer">
          <input
            v-model="inviteMessage"
            type="text"
            maxlength="500"
            class="paper-invite-note"
            :placeholder="bi('附言（可选）：例如「请导师审阅第 2 节方法描述」', 'Optional note, e.g. Please review Section 2 methodology')"
          />
          <button type="submit" class="button-primary" :disabled="busy || !account.trim()">
            {{ busy ? bi('正在发送…', 'Sending…') : bi('发送私密邀请', 'Send Invite') }}
          </button>
        </div>
      </form>

      <section class="paper-roster-section">
        <div class="paper-roster-head">
          <h3>{{ bi('当前成员', 'Active Members') }} ({{ members.length }})</h3>
        </div>
        <ul class="paper-roster-list">
          <li v-for="m in members" :key="m.user_id" class="paper-roster-item">
            <div class="paper-member-identity">
              <span class="paper-avatar-badge" aria-hidden="true">{{ m.username.slice(0, 1).toUpperCase() }}</span>
              <div class="paper-member-text">
                <b>{{ m.username }}</b>
                <span class="small muted">{{ m.email }}</span>
              </div>
            </div>
            <div class="paper-member-controls">
              <template v-if="m.role === 'owner' || !isOwner">
                <span class="ui-pill" :class="m.role === 'owner' ? 'ui-pill-accent' : m.role === 'editor' ? 'ui-pill-gaia' : 'ui-pill-ads'">
                  {{ roleLabel(m.role) }}
                </span>
                <span v-if="m.role === 'editor'" class="ui-pill ui-pill-neutral">
                  {{ m.can_download ? bi('可下载', 'Download') : bi('仅预览', 'Preview only') }}
                </span>
              </template>
              <template v-else>
                <div class="paper-member-role-select">
                  <UiSelect
                    :model-value="m.role"
                    :options="compactRoleOptions"
                    :disabled="busy"
                    :aria-label="bi(`调整 ${m.username} 角色`, `Change role for ${m.username}`)"
                    @update:model-value="val => changeMemberRole(m, val as PaperInviteRole)"
                  />
                </div>
                <button
                  v-if="m.role === 'editor'"
                  type="button"
                  class="paper-mini-toggle"
                  :class="{ active: m.can_download }"
                  :disabled="busy"
                  :title="bi('切换 PDF 与源码下载授权', 'Toggle PDF & source download permission')"
                  @click="toggleDownload(m)"
                >
                  {{ m.can_download ? bi('允许下载', 'Can Download') : bi('禁止下载', 'No Download') }}
                </button>
                <button
                  type="button"
                  class="button-danger paper-mini-btn"
                  :disabled="busy"
                  @click="revokeMember(m)"
                >
                  {{ bi('撤销', 'Revoke') }}
                </button>
              </template>
            </div>
          </li>
        </ul>
      </section>

      <section v-if="isOwner" class="paper-roster-section">
        <div class="paper-roster-head">
          <h3>{{ bi('待对方接受的邀请', 'Pending Invitations') }} ({{ invitations.length }})</h3>
        </div>
        <div v-if="!invitations.length" class="ui-empty-inline">
          <p>{{ bi('当前没有待接受的邀请。', 'No pending invitations.') }}</p>
        </div>
        <ul v-else class="paper-roster-list">
          <li v-for="inv in invitations" :key="inv.id" class="paper-roster-item">
            <div class="paper-member-identity">
              <span class="paper-avatar-badge is-pending" aria-hidden="true">{{ inv.invitee_name.slice(0, 1).toUpperCase() }}</span>
              <div class="paper-member-text">
                <b>{{ inv.invitee_name }}</b>
                <span class="small muted">{{ inv.invitee_email }} · {{ new Date(inv.created_at).toLocaleDateString(intlLocale) }}</span>
              </div>
            </div>
            <div class="paper-member-controls">
              <span class="ui-pill ui-pill-warning">{{ roleLabel(inv.role) }}</span>
              <button type="button" class="paper-mini-btn" :disabled="busy" @click="cancelInvite(inv.id)">
                {{ bi('撤回邀请', 'Cancel') }}
              </button>
            </div>
          </li>
        </ul>
      </section>

      <div class="dialog-actions">
        <button type="button" class="button-primary" :disabled="busy" @click="close">{{ bi('完成', 'Done') }}</button>
      </div>
    </div>
  </dialog>
</template>
