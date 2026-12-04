<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import { fetchProfileSummary, uploadProfileAvatar, deleteProfileAvatar, type ModelUsageEntry, type ProfileSummary } from '../api/profile'
import { identityRequest, identityUser, refreshIdentity } from '../identity-state'
import { useI18n } from '../stores/locale'

const { bi, intlLocale } = useI18n()

const MAX_AVATAR_BYTES = 5 * 1024 * 1024

const summary = ref<ProfileSummary | null>(null)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const message = ref('')

const avatarInput = ref<HTMLInputElement | null>(null)
const avatarBroken = ref(false)

const editingName = ref(false)
const nameInput = ref<HTMLInputElement | null>(null)
const usernameDraft = ref('')

const displayName = computed(() => {
  return (summary.value?.account.username || identityUser.value?.username || identityUser.value?.email?.split('@')[0] || 'Siderfolio 用户').trim()
})

const avatarText = computed(() => (displayName.value.slice(0, 2) || 'AA').toUpperCase())
const avatarUrl = computed(() => {
  if (avatarBroken.value) return ''
  return summary.value?.account.avatar_url || identityUser.value?.avatar_url || ''
})

watch(
  () => [summary.value?.account.avatar_url, identityUser.value?.avatar_url],
  () => { avatarBroken.value = false },
)

const totalResearchQueries = computed(() => {
  const ws = summary.value?.workspace
  if (!ws) return 0
  return ws.simbad_queries + ws.ads_queries + ws.gaia_queries
})

const storagePercent = computed(() => {
  const ws = summary.value?.workspace
  if (!ws || !ws.budget_bytes) return 0
  return Math.min(100, (ws.used_bytes / ws.budget_bytes) * 100)
})

function formatBytes(value?: number | null) {
  if (value == null) return '—'
  if (value < 1024) return `${value} B`
  const unit = value < 1024 ** 2 ? 'KiB' : value < 1024 ** 3 ? 'MiB' : 'GiB'
  const size = value / 1024 ** (unit === 'KiB' ? 1 : unit === 'MiB' ? 2 : 3)
  return `${size.toLocaleString(intlLocale.value, { maximumFractionDigits: 1 })} ${unit}`
}

function formatDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleDateString(intlLocale.value, { timeZone: 'Asia/Shanghai' })
}

function formatDateTime(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString(intlLocale.value, { timeZone: 'Asia/Shanghai' })
}

function channelTags(entry: ModelUsageEntry) {
  const tags: string[] = []
  if (entry.chat_calls > 0) tags.push(`${bi('对话', 'Chat')} ${entry.chat_calls}`)
  if ((entry.paper_calls || 0) > 0) tags.push(`${bi('论文协作', 'Papers')} ${entry.paper_calls}`)
  if (entry.plot_calls > 0) tags.push(`${bi('绘图', 'Plot')} ${entry.plot_calls}`)
  if (entry.rag_calls > 0) tags.push(`${bi('文献问答', 'RAG')} ${entry.rag_calls}`)
  return tags
}

async function loadSummary() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    summary.value = await fetchProfileSummary()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '个人资料读取失败，请稍后重试。'
  } finally {
    loading.value = false
  }
}

function chooseAvatar() {
  if (busy.value) return
  avatarInput.value?.click()
}

async function handleAvatarChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || busy.value) return
  if (file.size > MAX_AVATAR_BYTES) {
    error.value = '头像图片不能超过 5 MiB，请选择更小的图片。'
    return
  }
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await uploadProfileAvatar(file)
    avatarBroken.value = false
    message.value = result.message
    await refreshIdentity()
    await loadSummary()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '头像上传未完成，请重试。'
  } finally {
    busy.value = false
  }
}

async function removeAvatar() {
  if (busy.value || !avatarUrl.value) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await deleteProfileAvatar()
    message.value = result.message
    await refreshIdentity()
    await loadSummary()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '移除头像失败，请重试。'
  } finally {
    busy.value = false
  }
}

async function startInlineEdit() {
  if (busy.value || editingName.value) return
  error.value = ''
  usernameDraft.value = displayName.value
  editingName.value = true
  await nextTick()
  nameInput.value?.focus()
  nameInput.value?.select()
}

function cancelInlineEdit() {
  editingName.value = false
  usernameDraft.value = displayName.value
}

async function commitInlineEdit() {
  if (!editingName.value || busy.value) return
  const trimmed = usernameDraft.value.trim()
  editingName.value = false
  if (!trimmed || trimmed === displayName.value) return
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await identityRequest<{ message: string; username: string }>('auth/profile', 'POST', {
      username: trimmed,
    })
    message.value = result.message
    await refreshIdentity()
    await loadSummary()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '用户名修改失败，请重试。'
  } finally {
    busy.value = false
  }
}

onMounted(() => { void loadSummary() })
</script>

<template>
  <div class="chat-scroll profile-scroll">
    <div class="profile-reading">
      <SuccessToast v-model:message="message" />
      <StatusNotice
        v-if="error"
        class="profile-notice"
        :title="bi('操作或读取未完成', 'Profile Action Failed')"
        :message="error"
        @dismiss="error = ''"
      />

      <section class="profile-hero-centered" :aria-label="bi('个人身份与头像', 'Profile identity and avatar')">
        <div class="profile-avatar-block">
          <button
            type="button"
            class="profile-avatar-trigger"
            :disabled="busy"
            :aria-label="bi('更换用户头像', 'Change avatar')"
            :data-tooltip="bi('点击上传或更换头像（支持 PNG / JPEG / WEBP / GIF，最大 5 MiB）', 'Upload avatar (PNG / JPEG / WEBP / GIF, max 5 MiB)')"
            @click="chooseAvatar"
          >
            <img v-if="avatarUrl" :src="avatarUrl" :alt="bi('当前用户头像', 'Current user avatar')" class="profile-avatar-img" @error="avatarBroken = true" />
            <span v-else class="profile-avatar-fallback" aria-hidden="true">{{ avatarText }}</span>
            <span class="profile-avatar-badge" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" />
                <circle cx="12" cy="13" r="4" />
              </svg>
            </span>
          </button>
          <button
            v-if="avatarUrl"
            type="button"
            class="profile-avatar-remove"
            :disabled="busy"
            @click="removeAvatar"
          >
            {{ bi('移除头像', 'Remove Avatar') }}
          </button>
          <input
            ref="avatarInput"
            type="file"
            class="sr-only"
            accept="image/png,image/jpeg,image/webp,image/gif"
            :aria-label="bi('选择头像图片', 'Select avatar image')"
            @change="handleAvatarChange"
          />
        </div>

        <div class="profile-name-row">
          <form v-if="editingName" class="profile-inline-rename" @submit.prevent="commitInlineEdit">
            <input
              ref="nameInput"
              v-model="usernameDraft"
              type="text"
              class="profile-name-input"
              autocomplete="nickname"
              maxlength="32"
              :aria-label="bi('编辑用户名', 'Edit username')"
              :disabled="busy"
              @keydown.esc.prevent="cancelInlineEdit"
              @blur="commitInlineEdit"
            />
          </form>
          <h2 v-else>
            <button
              type="button"
              class="profile-name-trigger"
              :disabled="busy"
              :aria-label="bi('点击编辑用户名', 'Click to edit username')"
              @click="startInlineEdit"
            >
              {{ displayName }}
            </button>
          </h2>
        </div>

        <p class="profile-email">{{ summary?.account.email || identityUser?.email }}</p>

        <div class="profile-meta-pills">
          <span class="tag">{{ (summary?.account.admin ?? identityUser?.admin) ? bi('管理员', 'Admin') : bi('科研用户', 'Researcher') }}</span>
          <span class="tag" :class="(summary?.account.totp_enabled ?? identityUser?.totp_enabled) ? '' : 'partial'">
            {{ (summary?.account.totp_enabled ?? identityUser?.totp_enabled) ? bi('MFA 已启用', 'MFA Enabled') : bi('未启用 MFA', 'MFA Disabled') }}
          </span>
        </div>

        <p class="profile-timestamps">
          <span>{{ bi('加入于', 'Joined') }} {{ formatDate(summary?.account.created_at) }}</span>
          <span aria-hidden="true">·</span>
          <span>{{ bi('最近登录', 'Last sign-in') }} {{ formatDateTime(summary?.account.last_login) }}</span>
          <span aria-hidden="true">·</span>
          <span>{{ bi(`活动会话 ${summary?.account.active_sessions ?? '—'} 个`, `${summary?.account.active_sessions ?? '—'} active sessions`) }}</span>
        </p>
      </section>

      <section class="profile-stats-strip" :aria-label="bi('核心使用统计', 'Core usage stats')">
        <div class="profile-stat-cell">
          <b>{{ summary ? summary.total_model_calls.toLocaleString(intlLocale) : '—' }}</b>
          <span class="profile-stat-label">{{ bi('模型累计调用', 'Total Model Calls') }}</span>
          <small>{{ summary ? bi(`已使用 ${summary.distinct_models_count} 个模型`, `${summary.distinct_models_count} models used`) : bi('正在读取…', 'Loading…') }}</small>
        </div>
        <div class="profile-stat-cell">
          <b>{{ summary?.known_total_tokens != null ? summary.known_total_tokens.toLocaleString(intlLocale) : '—' }}</b>
          <span class="profile-stat-label">{{ bi('已记录 Token', 'Recorded Tokens') }}</span>
          <small>{{ bi('对话、论文协作、绘图与文献问答累计', 'Chat, papers, plotting & RAG total') }}</small>
        </div>
        <div class="profile-stat-cell">
          <b>{{ summary ? totalResearchQueries.toLocaleString(intlLocale) : '—' }}</b>
          <span class="profile-stat-label">{{ bi('天文数据检索', 'Astronomy Queries') }}</span>
          <small v-if="summary">SIMBAD {{ summary.workspace.simbad_queries }} · ADS {{ summary.workspace.ads_queries }} · Gaia {{ summary.workspace.gaia_queries }}</small>
          <small v-else>SIMBAD / ADS / Gaia DR3</small>
        </div>
        <div class="profile-stat-cell">
          <b>{{ summary ? formatBytes(summary.workspace.used_bytes) : '—' }}</b>
          <span class="profile-stat-label">{{ bi('科研空间已用', 'Storage Used') }}</span>
          <small>{{ summary ? bi(`总配额 ${formatBytes(summary.workspace.budget_bytes)}（${storagePercent.toFixed(1)}%）`, `Quota ${formatBytes(summary.workspace.budget_bytes)} (${storagePercent.toFixed(1)}%)`) : bi('正在统计…', 'Calculating…') }}</small>
          <div v-if="summary" class="profile-storage-track" aria-hidden="true">
            <span class="profile-storage-fill" :style="{ width: `${storagePercent}%` }"></span>
          </div>
        </div>
      </section>

      <section class="settings-group profile-section" aria-labelledby="profile-models-title">
        <div class="settings-group-head">
          <div>
            <h2 id="profile-models-title">{{ bi('模型使用情况', 'Model Usage') }}</h2>
            <p class="profile-section-sub">{{ bi('按外部模型与功能场景统计账号私域记录中的历史调用（不含本地轻量模型）', 'Private usage breakdown by remote model and workflow (excludes local helper models)') }}</p>
          </div>
        </div>

        <template v-if="summary?.models.length">
          <div class="profile-table-wrap">
            <table class="profile-table">
              <thead>
                <tr>
                  <th scope="col">{{ bi('模型', 'Model') }}</th>
                  <th scope="col">{{ bi('调用场景', 'Channels') }}</th>
                  <th scope="col" class="is-num">{{ bi('调用次数', 'Calls') }}</th>
                  <th scope="col" class="is-num">{{ bi('已记录 Token', 'Recorded Tokens') }}</th>
                  <th scope="col">{{ bi('最近使用（北京时间）', 'Last Used (CST)') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="entry in summary.models" :key="entry.model">
                  <td>
                    <div class="profile-model-cell">
                      <strong>{{ entry.label }}</strong>
                      <code v-if="entry.label !== entry.model">{{ entry.model }}</code>
                    </div>
                  </td>
                  <td>
                    <div class="profile-channel-tags">
                      <span v-for="tag in channelTags(entry)" :key="tag" class="tag">{{ tag }}</span>
                    </div>
                  </td>
                  <td class="is-num">
                    <strong>{{ entry.calls }}</strong>
                    <span class="profile-subcount">
                      {{ bi('成功', 'OK') }} {{ entry.succeeded }}<template v-if="entry.failed > 0"> · {{ bi('失败', 'Failed') }} {{ entry.failed }}</template>
                    </span>
                  </td>
                  <td class="is-num">
                    <template v-if="entry.total_tokens != null">
                      <strong>{{ entry.total_tokens.toLocaleString(intlLocale) }}</strong>
                      <span class="profile-subcount">
                        {{ bi('输入', 'In') }} {{ entry.input_tokens == null ? '—' : entry.input_tokens.toLocaleString(intlLocale) }} / {{ bi('输出', 'Out') }} {{ entry.output_tokens == null ? '—' : entry.output_tokens.toLocaleString(intlLocale) }}
                      </span>
                    </template>
                    <span v-else class="muted">—</span>
                  </td>
                  <td>{{ formatDateTime(entry.last_used_at) }}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <ul class="profile-model-cards" :aria-label="bi('模型使用明细', 'Model usage details')">
            <li v-for="entry in summary.models" :key="`card-${entry.model}`" class="profile-model-card">
              <div class="profile-model-card-head">
                <div class="profile-model-card-title">
                  <strong>{{ entry.label }}</strong>
                  <code v-if="entry.label !== entry.model">{{ entry.model }}</code>
                </div>
                <span class="ui-pill ui-pill-accent">{{ bi(`${entry.calls} 次调用`, `${entry.calls} calls`) }}</span>
              </div>
              <div v-if="channelTags(entry).length" class="profile-channel-tags">
                <span v-for="tag in channelTags(entry)" :key="tag" class="tag">{{ tag }}</span>
              </div>
              <dl class="profile-model-metrics">
                <div class="profile-model-metric">
                  <dt>{{ bi('调用结果', 'Outcome') }}</dt>
                  <dd>
                    {{ bi('成功', 'OK') }} {{ entry.succeeded }}<template v-if="entry.failed > 0"> · <span class="profile-metric-fail">{{ bi('失败', 'Failed') }} {{ entry.failed }}</span></template>
                  </dd>
                </div>
                <div class="profile-model-metric">
                  <dt>{{ bi('已记录 Token', 'Tokens') }}</dt>
                  <dd v-if="entry.total_tokens != null">
                    <strong>{{ entry.total_tokens.toLocaleString(intlLocale) }}</strong>
                    <small>{{ bi('入', 'In') }} {{ entry.input_tokens == null ? '—' : entry.input_tokens.toLocaleString(intlLocale) }} / {{ bi('出', 'Out') }} {{ entry.output_tokens == null ? '—' : entry.output_tokens.toLocaleString(intlLocale) }}</small>
                  </dd>
                  <dd v-else class="muted">—</dd>
                </div>
              </dl>
              <p class="profile-model-last-used">{{ bi('最近使用', 'Last used') }} · {{ formatDateTime(entry.last_used_at) }}</p>
            </li>
          </ul>
        </template>
        <div v-else-if="summary" class="profile-empty-state">
          <p>{{ bi('当前账号下还没有模型调用记录。', 'No model calls recorded yet.') }}</p>
          <RouterLink to="/workbench" class="settings-action-link">{{ bi('前往查询工作台开始提问 →', 'Go to Workbench →') }}</RouterLink>
        </div>
        <p v-else class="settings-loading" role="status">{{ bi('正在读取模型使用情况…', 'Loading model usage…') }}</p>
        <p class="settings-footnote">{{ bi('注：仅统计外部对话、论文协作 AI 助手、科研绘图方案与文献问答模型调用（不含本地轻量模型与直接表格绘图），等待中、执行中与跳过的任务不计入；不等于服务商计费调用数。Token 汇总已记录的输入与输出用量，缺失值显示“—”。', 'Note: Tracks remote chat, Paper Studio AI, plot-planning, and RAG model calls only (excluding local helper models and direct table plotting). Does not reflect provider billing; missing token counts show "—".') }}</p>
      </section>

      <section class="settings-group profile-section" aria-labelledby="profile-workspace-title">
        <div class="settings-group-head">
          <div>
            <h2 id="profile-workspace-title">{{ bi('科研工作区资产概览', 'Workspace Assets') }}</h2>
            <p class="profile-section-sub">{{ bi('统计范围仅限当前登录账号的独立数据空间', 'Scoped strictly to your personal schema') }}</p>
          </div>
          <RouterLink to="/settings?section=data" class="settings-action-link">{{ bi('管理科研项目与备份 ↗', 'Manage Projects & Backups ↗') }}</RouterLink>
        </div>

        <div v-if="summary" class="profile-asset-grid">
          <div class="profile-asset-item">
            <span>{{ bi('会话与消息', 'Conversations & Turns') }}</span>
            <strong>{{ bi(`${summary.workspace.conversations_count} 个会话 · ${summary.workspace.turns_count} 条消息`, `${summary.workspace.conversations_count} chats · ${summary.workspace.turns_count} turns`) }}</strong>
            <small>{{ bi(`完成 ${summary.workspace.completed_turns} 条`, `${summary.workspace.completed_turns} completed`) }}<template v-if="summary.workspace.failed_turns > 0"> · {{ bi(`未完成 ${summary.workspace.failed_turns} 条`, `${summary.workspace.failed_turns} failed`) }}</template></small>
          </div>
          <div class="profile-asset-item">
            <span>{{ bi('项目与快照', 'Projects & Snapshots') }}</span>
            <strong>{{ bi(`${summary.workspace.projects_count} 个项目 · ${summary.workspace.snapshots_count} 份快照`, `${summary.workspace.projects_count} projects · ${summary.workspace.snapshots_count} snapshots`) }}</strong>
            <small>{{ bi(`科研流程 ${summary.workspace.workflows_count} 条运行记录`, `${summary.workspace.workflows_count} workflow runs`) }}</small>
          </div>
          <div class="profile-asset-item">
            <span>{{ bi('本地知识库与文献问答', 'Knowledge & RAG') }}</span>
            <strong>{{ bi(`${summary.workspace.knowledge_documents_count} 篇文档 · ${summary.workspace.rag_answers_count} 次问答`, `${summary.workspace.knowledge_documents_count} docs · ${summary.workspace.rag_answers_count} answers`) }}</strong>
            <small>{{ bi('仅包含上传至本账号的科研材料', 'Includes materials uploaded to this account only') }}</small>
          </div>
          <div class="profile-asset-item">
            <span>{{ bi('科研绘图与会话命名', 'Plotting & Auto-Naming') }}</span>
            <strong>{{ bi(`${summary.workspace.plot_datasets_count} 份数据集 · ${summary.workspace.plot_operations_count} 次绘图`, `${summary.workspace.plot_datasets_count} datasets · ${summary.workspace.plot_operations_count} plots`) }}</strong>
            <small>{{ bi(`本地轻量助手任务 ${summary.workspace.local_tasks_count} 次`, `${summary.workspace.local_tasks_count} local assistant runs`) }}</small>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>
