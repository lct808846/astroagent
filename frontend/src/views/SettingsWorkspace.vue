<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import BrandMark from '../components/BrandMark.vue'
import WorkspaceHeader from '../components/WorkspaceHeader.vue'
import AppearanceSettings from '../components/AppearanceSettings.vue'
import LocalTitleSettings from '../components/LocalTitleSettings.vue'
import ModelProvidersSettings from '../components/ModelProvidersSettings.vue'
import SkillsSettings from '../components/SkillsSettings.vue'
import MemorySettings from '../components/MemorySettings.vue'
import AccountWorkspace from './AccountWorkspace.vue'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import CreateProjectDialog from '../components/CreateProjectDialog.vue'
import ProjectManageDrawer, { type DrawerTab } from '../components/ProjectManageDrawer.vue'
import { api, ApiError } from '../api'
import { importProject } from '../api/projects'
import { BRAND } from '../i18n/brand'
import { useModels } from '../stores/models'
import { useProjects } from '../stores/projects'
import { useWorkbench } from '../stores/workbench'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import { setupApi } from '../api/rag'
import type { ArchivedConversation, Project, SetupStatus } from '../types'

const route = useRoute(), router = useRouter(), models = useModels(), store = useWorkbench(), projectsStore = useProjects()
const { locale, isEn, intlLocale, bi, setLocale } = useI18n()

const displayName = computed(() => identityUser.value?.username?.trim() || identityUser.value?.email?.split('@')[0] || bi('科研用户', 'Researcher'))
const avatarText = computed(() => (displayName.value.slice(0, 2) || 'AA').toUpperCase())
const failedAvatarUrl = ref('')
const rawAvatarUrl = computed(() => identityUser.value?.avatar_url || '')
const avatarUrl = computed(() => (rawAvatarUrl.value && rawAvatarUrl.value !== failedAvatarUrl.value ? rawAvatarUrl.value : ''))
const WORKBENCH_RETURN_KEY = 'astroagent.last_workbench_path.v1'
const NON_APP_RETURN_PREFIXES = [
  '/settings',
  '/account',
  '/admin',
  '/login',
  '/register',
  '/activate',
  '/resend',
  '/forgot-password',
  '/reset-password',
]
function readLastWorkbenchPath() {
  try {
    const value = sessionStorage.getItem(WORKBENCH_RETURN_KEY)
    if (value && (value === '/workbench' || value.startsWith('/workbench?') || value.startsWith('/conversations/'))) {
      return value
    }
  } catch { /* Ignore storage unavailability. */ }
  return '/workbench'
}
function isNonAppReturnPath(path: string) {
  return NON_APP_RETURN_PREFIXES.some(
    prefix => path === prefix || path.startsWith(`${prefix}/`) || path.startsWith(`${prefix}?`),
  )
}
function backToApp() {
  const back = typeof window.history.state?.back === 'string' ? window.history.state.back : ''
  if (back && back.startsWith('/') && !isNonAppReturnPath(back)) {
    router.back()
  } else {
    void router.push(readLastWorkbenchPath())
  }
}

const sections = computed(() => [
  { id: 'security', group: 'account', label: bi('账户安全与登录', 'Security & Sign-in'), description: bi('管理你的登录方式、多因素验证与已登录设备。', 'Manage sign-in, MFA, and active devices.'), keywords: '登录 密码 身份 验证器 二维码 双因素 TOTP MFA 恢复码 安全 建议 会话 设备 强制 退出 异地 异常 IP 浏览器 security password sessions devices', icon: 'M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6zM9 12l2 2 4-4' },
  { id: 'account', group: 'account', label: bi('账户', 'Account'), description: bi('查看并管理你的个人资料与账户详情。', 'View and manage your profile and account details.'), keywords: '账户 账号 详情 用户名 邮箱 角色 资料 account username email role', icon: 'M12 12a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM5.5 19.2a7 7 0 0 1 13 0M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z' },
  { id: 'language', group: 'app', label: bi('语言与项目信息', 'Language & Project Info'), description: bi('切换中英文界面语言，查看学院归属与 Siderfolio 品牌标识说明。', 'Switch Chinese/English UI language and inspect institute brand info.'), keywords: '语言 language 中文 English 英文 切换 学院 大理大学 天信院 项目信息 关于 brand institute', icon: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM3.6 9h16.8M3.6 15h16.8M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18' },
  { id: 'appearance', group: 'app', label: bi('外观与主题', 'Appearance & Themes'), description: bi('自定义配色主题、天文动态背景、界面密度、字号、排版与视觉性能开关。', 'Customize themes, celestial backdrop, density, font size, and visual effects.'), keywords: '外观 主题 配色 暗黑 暗夜 深色 浅色 红光 护眼 天文 背景 星空 轨道 动态 圆角 密度 字体 字号 排版 毛玻璃 模糊 阴影 光影 性能 省电 流畅 动效 appearance theme dark light', icon: 'M12 3a9 9 0 1 0 0 18 1.5 1.5 0 0 0 1.5-1.5c0-.4-.15-.77-.4-1.05-.25-.28-.4-.65-.4-1.05a1.5 1.5 0 0 1 1.5-1.5H16a5 5 0 0 0 5-5c0-4.42-4.03-7.9-9-7.9ZM7.5 10.5h.01M10.5 7.5h.01M14.5 7.5h.01M17 10.5h.01' },
  { id: 'skills', group: 'app', label: bi('技能与工具', 'Skills & Tools'), description: bi('管理内置科研技能的启停状态（系统默认自动匹配），查看当前获准使用的工具目录。', 'Manage built-in research skills and inspect the approved tool catalog.'), keywords: '技能 skill 自动匹配 科研 工具 目录 MCP 天体 文献 绘图 N体 skills tools', icon: 'M12 3l2.2 5.2L19.5 10l-5.3 1.8L12 17l-2.2-5.2L4.5 10l5.3-1.8L12 3z' },
  { id: 'memory', group: 'app', label: bi('记忆', 'Memory'), description: bi('开启或关闭记忆功能，查看记忆摘要并添加新的记忆内容。', 'Enable or disable memory, view synthesized summaries, and add notes.'), keywords: '记忆 memory 长期记忆 偏好 摘要 上下文', icon: 'M12 4a7 7 0 0 0-4 12.74V20h8v-3.26A7 7 0 0 0 12 4ZM9 22h6' },
  { id: 'general', group: 'app', label: bi('概览', 'System Overview'), description: bi('查看当前工作环境、服务状态与 Astronomy MCP 查询通道。', 'Inspect runtime environment, service readiness, and Astronomy MCP transport.'), keywords: '常规 状态 环境 版本 MCP mcp 天文 通道 直连 切换 overview status', icon: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z' },
  { id: 'models', group: 'app', label: bi('模型', 'Models & Providers'), description: bi('管理模型服务商，为工作台选择可用模型。', 'Manage LLM providers and select workbench models.'), keywords: '远程 服务商 提供方 千问 deepseek qwen OpenAI API 密钥 默认 models providers', icon: 'm12 3 9 5v8l-9 5-9-5V8zM3 8l9 5 9-5M12 13v8' },
  { id: 'assistant', group: 'app', label: bi('会话命名', 'Auto-Naming'), description: bi('设置本地模型自动生成会话标题。', 'Configure local model auto-naming for conversation titles.'), keywords: '本地 模型 自动 标题 命名 Ollama title', icon: 'M9 3h6M12 3v3M5 6h14v14H5zM8 11h1M15 11h1M9 16h6M2 10v6M22 10v6' },
  { id: 'storage', group: 'app', label: bi('检索与存储', 'Storage & RAG'), description: bi('查看数据库与语义检索模型的准备情况。', 'Inspect PostgreSQL storage and semantic embedding readiness.'), keywords: '数据库 PostgreSQL 嵌入 向量 语义 检索 索引 storage vector', icon: 'M20 6c0 2-3.6 3-8 3S4 8 4 6s3.6-3 8-3 8 1 8 3ZM4 6v6c0 2 3.6 3 8 3s8-1 8-3V6M4 12v6c0 2 3.6 3 8 3s8-1 8-3v-6' },
  { id: 'data', group: 'app', label: bi('数据管理', 'Data & Projects'), description: bi('管理已归档会话、科研项目空间与备份迁移包。', 'Manage archived conversations, research projects, and ZIP backups.'), keywords: '备份 导入 导出 归档 会话 收纳 恢复 PDF 文献 迁移 项目 archive backup export', icon: 'M3 7V4h7l2 3h9v13H3zM8 12h8M8 16h5' },
])
type SectionId = 'security' | 'account' | 'language' | 'appearance' | 'skills' | 'memory' | 'general' | 'models' | 'assistant' | 'storage' | 'data'
const canManage = computed(() => !!identityUser.value?.admin)
const availableSections = computed(() => sections.value.filter(section => canManage.value || section.group === 'account' || section.id === 'language' || section.id === 'appearance' || section.id === 'skills' || section.id === 'memory' || section.id === 'data'))
const active = computed(() => availableSections.value.find(section => section.id === (route.path === '/account' ? 'account' : route.query.section))
  || availableSections.value[0] || sections.value[0]!)
const isAccountGroup = (id: string) => id === 'security' || id === 'account'
const accountOpened = ref(isAccountGroup(active.value.id))
watch(() => active.value.id, id => { if (isAccountGroup(id)) accountOpened.value = true })
const search = ref(''), content = ref<HTMLElement | null>(null)
const mobileDetailOpen = ref(Boolean(route.query.section || route.path === '/account'))
const filteredSections = computed(() => {
  const words = search.value.trim().toLocaleLowerCase().split(/\s+/)
  return availableSections.value.filter(section => words.every(word => `${section.label} ${section.keywords}`.toLocaleLowerCase().includes(word)))
})
const accountNavSections = computed(() => filteredSections.value.filter(section => section.group === 'account'))
const appNavSections = computed(() => filteredSections.value.filter(section => section.group === 'app'))
function selectSection(id: string) {
  mobileDetailOpen.value = true
  if (active.value.id !== id) void router.replace({ path: '/settings', query: id === 'security' ? {} : { section: id } })
}
function backToSettingsList() {
  mobileDetailOpen.value = false
}
watch(() => [route.path, route.query.section], ([path, section]) => {
  if (path === '/account' || (typeof section === 'string' && section)) {
    mobileDetailOpen.value = true
  }
})
watch(() => active.value.id, () => { if (content.value) content.value.scrollTop = 0 })
const state = ref<SetupStatus | null>(null), error = ref(''), busy = ref(false), checkedAt = ref('')
const mcpBusy = ref(false), mcpError = ref(''), mcpSuccess = ref('')
const databaseStatus = computed(() => !state.value ? bi('未确认', 'Unverified') : state.value.ready ? bi('已就绪', 'Ready') : bi('尚未就绪', 'Not Ready'))
const embeddingStatus = computed(() => !state.value ? bi('未确认', 'Unverified') : state.value.embedding_configured ? bi('已配置', 'Configured') : bi('未配置', 'Not Configured'))
const answeringStatus = computed(() => !state.value ? bi('未确认', 'Unverified') : state.value.answering_configured ? bi('已配置', 'Configured') : bi('未配置', 'Not Configured'))
const mcpTransportLabel = computed(() => {
  if (!state.value) return bi('未确认', 'Unverified')
  if (state.value.astronomy_tool_transport !== 'mcp') return bi('直连模式', 'Direct Mode')
  if (state.value.mcp_status === 'ready') return bi('MCP 已就绪', 'MCP Ready')
  if (state.value.mcp_status === 'error') return bi('MCP 异常', 'MCP Error')
  return bi('MCP 已启用', 'MCP Enabled')
})
const mcpTransportPillClass = computed(() => {
  if (!state.value) return 'ui-pill-warning'
  if (state.value.astronomy_tool_transport !== 'mcp') return 'ui-pill-neutral'
  if (state.value.mcp_status === 'ready') return 'ui-pill-success'
  if (state.value.mcp_status === 'error') return 'ui-pill-danger'
  return 'ui-pill-accent'
})
const mcpTransportDescription = computed(() => {
  if (!state.value || state.value.astronomy_tool_transport !== 'mcp') {
    return bi('聊天中的 SIMBAD、ADS、Gaia 查询使用进程内直连服务（direct）', 'Chat queries for SIMBAD, ADS, and Gaia use in-process direct adapters.')
  }
  const version = state.value.mcp_protocol_version ? ` · ${bi('协议', 'Protocol')} ${state.value.mcp_protocol_version}` : ''
  const tools = state.value.mcp_tools?.length ? ` · ${state.value.mcp_tools.join(' / ')}` : ''
  return `${bi('本地 Astronomy MCP Server', 'Local Astronomy MCP Server')}（stdio${version}${tools}）`
})
const databaseUsagePercent = computed(() => {
  if (!state.value?.business_budget_bytes || state.value.database_used_bytes == null) return 0
  return Math.min(100, Math.round((state.value.database_used_bytes / state.value.business_budget_bytes) * 100))
})
function bytes(value?: number | null) {
  if (value == null) return bi('未确认', 'Unknown')
  if (value < 1024) return `${value} B`
  const unit = value < 1024 ** 2 ? 'KiB' : value < 1024 ** 3 ? 'MiB' : 'GiB'
  const size = value / 1024 ** (unit === 'KiB' ? 1 : unit === 'MiB' ? 2 : 3)
  return `${size.toLocaleString(intlLocale.value, { maximumFractionDigits: 1 })} ${unit}`
}
async function load() {
  if (busy.value) return
  busy.value = true; error.value = ''
  try {
    state.value = await setupApi.status()
    checkedAt.value = new Date().toLocaleString(intlLocale.value, { timeZone: 'Asia/Shanghai' })
  } catch (e) {
    state.value = null; checkedAt.value = ''
    error.value = e instanceof ApiError && e.code === 'conversation_storage_unavailable'
      ? bi('暂时无法读取数据库与模型状态，请重试；若仍失败，请联系管理员检查服务。', 'Unable to load database and model status. Please retry or contact an administrator.')
      : e instanceof ApiError && e.code === 'connection_lost'
        ? bi('暂时无法连接服务，请检查连接后重试。', 'Unable to reach the server. Check your connection and retry.')
        : e instanceof Error ? e.message : bi('暂时无法读取配置状态，请稍后重试。', 'Unable to load status. Please retry later.')
  } finally { busy.value = false }
}
async function toggleAstronomyTransport(event: Event) {
  const input = event.target as HTMLInputElement
  const target: 'direct' | 'mcp' = input.checked ? 'mcp' : 'direct'
  if (mcpBusy.value || busy.value || !state.value) {
    input.checked = state.value?.astronomy_tool_transport === 'mcp'
    return
  }
  mcpBusy.value = true; mcpError.value = ''; mcpSuccess.value = ''
  try {
    state.value = await setupApi.setAstronomyTransport(target)
    checkedAt.value = new Date().toLocaleString(intlLocale.value, { timeZone: 'Asia/Shanghai' })
    mcpSuccess.value = target === 'mcp'
      ? bi(`已切换至本地 MCP 查询通道（${state.value.mcp_protocol_version || '2026-07-28'}），后续聊天查询立即生效。`, `Switched to local MCP transport (${state.value.mcp_protocol_version || '2026-07-28'}).`)
      : bi('已切换回进程内直连查询模式（direct），已回收 MCP 子进程。', 'Switched back to direct mode and recycled the MCP child process.')
  } catch (e) {
    mcpError.value = e instanceof Error ? e.message : bi('切换天文查询通道失败，请稍后重试。', 'Failed to switch Astronomy transport.')
  } finally {
    input.checked = state.value?.astronomy_tool_transport === 'mcp'
    mcpBusy.value = false
  }
}
watch(canManage, allowed => { if (allowed) { void load(); void models.load() } }, { immediate: true })

const archivedLoading = ref(false), archivedBusy = ref(false), archivedError = ref(''), archivedMessage = ref('')
const archiveDialog = ref<HTMLDialogElement | null>(null)
const deletingArchived = ref<ArchivedConversation | null>(null)
const deleteArchiveDialog = ref<HTMLDialogElement | null>(null)
const createProjectDialog = ref<InstanceType<typeof CreateProjectDialog> | null>(null)
const projectManageDrawer = ref<InstanceType<typeof ProjectManageDrawer> | null>(null)
async function loadArchived() {
  if (archivedLoading.value) return
  archivedLoading.value = true; archivedError.value = ''
  try {
    await Promise.all([
      store.refreshArchived(),
      projectsStore.load(true),
    ])
  }
  catch (e) { archivedError.value = e instanceof Error ? e.message : bi('暂时无法读取数据管理记录。', 'Unable to load data management records.') }
  finally { archivedLoading.value = false }
}
async function openArchiveDialog() {
  archivedError.value = ''
  await nextTick()
  if (archiveDialog.value && !archiveDialog.value.open) {
    archiveDialog.value.showModal()
  }
  if (archivedLoading.value) return
  archivedLoading.value = true
  try {
    await store.refreshArchived()
  }
  catch (e) { archivedError.value = e instanceof Error ? e.message : bi('暂时无法读取已归档会话。', 'Unable to load archived conversations.') }
  finally { archivedLoading.value = false }
}
function onArchiveDialogBackdropClick(event: MouseEvent) {
  if (event.target === archiveDialog.value && !archivedBusy.value) {
    archiveDialog.value?.close()
  }
}
function openSettingsProjectManager(projectId: string, tab: DrawerTab = 'context') {
  void projectManageDrawer.value?.open(projectId, tab)
}
async function onSettingsProjectCreated(payload: { project: Project; uploadedCount: number; startChat: boolean }) {
  await projectsStore.load(true).catch(() => undefined)
  const note = payload.uploadedCount ? bi(`，已解析 ${payload.uploadedCount} 份参考知识`, `, parsed ${payload.uploadedCount} knowledge source(s)`) : ''
  archivedMessage.value = bi(`已创建科研项目「${payload.project.name}」${note}。`, `Created project "${payload.project.name}"${note}.`)
  if (payload.startChat) {
    try {
      const created = await projectsStore.startConversationDetail(payload.project.id)
      store.preparedConversation = { ...created, turns: [] }
      void store.refreshList().catch(() => undefined)
      await router.push(`/conversations/${created.id}`)
      return
    } catch (e) {
      archivedError.value = e instanceof Error ? e.message : bi('项目已创建，但开启对话失败。', 'Project created, but starting chat failed.')
    }
  }
}
function onSettingsProjectDeleted() {
  archivedMessage.value = bi('已删除该科研项目；关联会话已保留并恢复为未归属项目。', 'Project deleted; linked conversations were kept.')
  void projectsStore.load(true).catch(() => undefined)
}
async function restoreArchived(item: ArchivedConversation) {
  if (archivedBusy.value) return
  archivedBusy.value = true; archivedError.value = ''; archivedMessage.value = ''
  try {
    await store.unarchiveConversation(item.id)
    archivedMessage.value = bi(`已恢复会话「${item.title}」至左侧会话列表。`, `Restored "${item.title}" to the conversation list.`)
  } catch (e) { archivedError.value = e instanceof Error ? e.message : bi('取消归档失败，请稍后重试。', 'Failed to unarchive conversation.') }
  finally { archivedBusy.value = false }
}
async function openDeleteArchived(item: ArchivedConversation) {
  if (archivedBusy.value) return
  deletingArchived.value = item
  await nextTick()
  deleteArchiveDialog.value?.showModal()
}
async function confirmDeleteArchived() {
  const item = deletingArchived.value
  if (!item || archivedBusy.value) return
  archivedBusy.value = true; archivedError.value = ''; archivedMessage.value = ''
  try {
    await api.delete(item.id)
    store.archived = store.archived.filter(value => value.id !== item.id)
    deleteArchiveDialog.value?.close()
    deletingArchived.value = null
    archivedMessage.value = bi(`已永久删除已归档会话「${item.title}」。`, `Permanently deleted "${item.title}".`)
  } catch (e) { archivedError.value = e instanceof Error ? e.message : bi('删除已归档会话失败。', 'Failed to delete archived conversation.') }
  finally { archivedBusy.value = false }
}
async function handleImportZip(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || archivedBusy.value) return
  archivedBusy.value = true; archivedError.value = ''; archivedMessage.value = ''
  try {
    const result = await importProject(file)
    await projectsStore.load(true)
    archivedMessage.value = bi(`已恢复为独立科研项目「${result.project.name}」；归档哈希只证明包内一致性，来源未经认证。`, `Imported project "${result.project.name}". Archive hash verifies package integrity only.`)
    void projectManageDrawer.value?.open(result.project.id, 'context')
  } catch (e) { archivedError.value = e instanceof Error ? e.message : bi('导入项目备份包失败。', 'Failed to import project ZIP.') }
  finally { archivedBusy.value = false }
}
const sectionRevealPhase = ref(false)
watch(() => active.value.id, id => {
  sectionRevealPhase.value = !sectionRevealPhase.value
  if (id === 'data') void loadArchived()
}, { immediate: true })
const hasStaticPaneError = computed(() =>
  !['security', 'account', 'language', 'appearance', 'skills', 'memory', 'data'].includes(active.value.id as SectionId),
)
</script>

<template>
  <div class="workspace-panes primary-workspace settings-workspace">
    <WorkspaceHeader :title="bi('本机设置', 'Settings')" />
    <main class="settings-main settings-center" :data-mobile-view="mobileDetailOpen ? 'detail' : 'list'">
      <aside class="settings-navigation" :aria-label="bi('设置导航', 'Settings navigation')">
        <div class="settings-nav-top">
          <button type="button" class="settings-back-btn" @click="backToApp">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m6-6-6 6 6 6" /></svg>
            <span>{{ bi('返回应用', 'Back to App') }}</span>
          </button>
          <span class="settings-mobile-heading" aria-hidden="true">{{ bi('设置', 'Settings') }}</span>
        </div>
        <h1 class="sr-only">{{ bi('设置', 'Settings') }}</h1>
        <label class="settings-search"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 4 4" /></svg><input v-model="search" type="search" :aria-label="bi('搜索设置', 'Search settings')" :placeholder="bi('搜索设置项…', 'Search settings…')" /></label>
        <div class="settings-nav-scroll">
          <template v-if="!search.trim()">
            <span class="settings-nav-label">{{ bi('个人资料', 'Profile') }}</span>
            <RouterLink to="/profile" class="settings-profile-entry">
              <span class="settings-profile-avatar" aria-hidden="true">
                <img v-if="avatarUrl" :src="avatarUrl" alt="" class="settings-profile-avatar-img" @error="failedAvatarUrl = avatarUrl" />
                <template v-else>{{ avatarText }}</template>
              </span>
              <span class="settings-profile-copy">
                <span class="settings-profile-name">{{ displayName }}</span>
                <small v-if="identityUser?.email" class="settings-profile-email">{{ identityUser.email }}</small>
              </span>
              <span class="settings-link-arrow" aria-hidden="true">↗</span>
              <span class="settings-nav-chevron" aria-hidden="true">›</span>
            </RouterLink>
          </template>
          <template v-if="accountNavSections.length">
            <span class="settings-nav-label" :class="{ 'settings-nav-label-spaced': !search.trim() }">{{ bi('账户', 'Account') }}</span>
            <nav :aria-label="bi('账户设置', 'Account settings')" class="settings-nav-group">
              <button v-for="section in accountNavSections" :key="section.id" type="button" class="settings-nav-item" :aria-current="active.id === section.id ? 'page' : undefined" data-tooltip="" @click="selectSection(section.id)">
                <span class="settings-nav-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path :d="section.icon" /></svg></span>
                <span class="settings-nav-copy">
                  <span class="settings-nav-title">{{ section.label }}</span>
                  <small class="settings-nav-desc">{{ section.description }}</small>
                </span>
                <span class="settings-nav-chevron" aria-hidden="true">›</span>
              </button>
            </nav>
          </template>
          <template v-if="appNavSections.length">
            <span class="settings-nav-label" :class="{ 'settings-nav-label-spaced': accountNavSections.length > 0 }">{{ bi('工作台', 'Workbench') }}</span>
            <nav :aria-label="bi('工作台设置', 'Workbench settings')" class="settings-nav-group">
              <button v-for="section in appNavSections" :key="section.id" type="button" class="settings-nav-item" :aria-current="active.id === section.id ? 'page' : undefined" data-tooltip="" @click="selectSection(section.id)">
                <span class="settings-nav-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path :d="section.icon" /></svg></span>
                <span class="settings-nav-copy">
                  <span class="settings-nav-title">{{ section.label }}</span>
                  <small class="settings-nav-desc">{{ section.description }}</small>
                </span>
                <span class="settings-nav-chevron" aria-hidden="true">›</span>
              </button>
            </nav>
          </template>
          <p v-if="!filteredSections.length" class="settings-search-empty" role="status">{{ bi('没有匹配的设置，试试“语言”“密码”“验证器”或“主题”。', 'No matching settings found. Try "language", "password", or "theme".') }}</p>
        </div>
        <div v-if="identityUser?.admin" class="settings-nav-footer">
          <RouterLink to="/admin" class="settings-admin-entry">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6z" /></svg>
            <span>{{ bi('管理员控制台', 'Admin Console') }}</span>
            <span class="settings-link-arrow" aria-hidden="true">↗</span>
          </RouterLink>
        </div>
      </aside>

      <div ref="content" class="settings-detail" :aria-busy="busy">
        <div class="settings-mobile-bar">
          <button type="button" class="settings-mobile-back" :aria-label="bi('返回设置列表', 'Back to settings list')" @click="backToSettingsList">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
            <span>{{ bi('设置', 'Settings') }}</span>
          </button>
          <span class="settings-mobile-bar-title">{{ active.label }}</span>
        </div>
        <div
          class="settings-detail-reading"
          :class="sectionRevealPhase ? 'sf-pane-b' : 'sf-pane-a'"
          @pointerdown.capture="mobileDetailOpen = true"
          @focusin.capture="mobileDetailOpen = true"
        >
          <header class="settings-detail-heading settings-detail-hero">
            <div class="settings-heading-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24"><path :d="active.icon" /></svg>
            </div>
            <div>
              <h2>{{ active.label }}</h2>
              <p>{{ active.description }}</p>
            </div>
          </header>
          <AccountWorkspace v-if="accountOpened" v-show="active.id === 'security' || active.id === 'account'" :mode="active.id === 'account' ? 'account' : 'security'" />

          <div v-show="active.id === 'language'">
            <section class="settings-group" aria-labelledby="settings-language-heading">
              <div class="settings-group-head">
                <div>
                  <h3 id="settings-language-heading">{{ bi('界面语言', 'Interface Language') }}</h3>
                  <p class="small muted">{{ bi('实时切换全站导航、首页案例、工作台与设置页的中英文显示语言。', 'Switch Chinese / English display language across the homepage, workbench, and settings.') }}</p>
                </div>
                <span class="ui-pill ui-pill-accent">{{ locale === 'en' ? 'English' : '简体中文' }}</span>
              </div>
              <div class="settings-row">
                <div>
                  <h4>{{ bi('显示语言', 'Display Language') }}</h4>
                  <p>{{ bi('语言偏好仅保存在当前浏览器本机，退出登录或刷新页面不会丢失。', 'Language preference is stored locally in this browser and preserved across sign-outs.') }}</p>
                </div>
                <div class="ui-segmented settings-lang-segmented" role="group" :aria-label="bi('切换界面语言', 'Select display language')">
                  <button type="button" :aria-pressed="locale === 'zh-CN'" @click="setLocale('zh-CN')">简体中文</button>
                  <button type="button" :aria-pressed="locale === 'en'" @click="setLocale('en')">English</button>
                </div>
              </div>
            </section>

            <section class="settings-group" aria-labelledby="settings-project-brand-heading">
              <div class="settings-group-head">
                <div>
                  <h3 id="settings-project-brand-heading">{{ bi('项目信息与学院品牌', 'Project Info & Institute Brand') }}</h3>
                  <p class="small muted">{{ bi('核对依托学院全称、统一网站标识及素材使用范围。', 'Review affiliated institute full names, brand emblem, and asset scope.') }}</p>
                </div>
                <RouterLink to="/" class="settings-action-link">{{ bi('打开网站首页 ↗', 'Open Homepage ↗') }}</RouterLink>
              </div>
              <div class="settings-brand-row">
                <BrandMark variant="emblem" :size="54" />
                <div class="settings-brand-copy">
                  <h4>{{ BRAND.productName }} v{{ BRAND.version }}</h4>
                  <p class="settings-brand-inst">{{ BRAND.institute.zhName }}</p>
                  <p class="settings-brand-inst-en">{{ BRAND.institute.enName }} ({{ BRAND.institute.enShort }})</p>
                  <div class="ui-pill-list" style="margin-top: 8px;">
                    <a :href="BRAND.institute.url" target="_blank" rel="noopener noreferrer" class="ui-pill ui-pill-accent">{{ bi('学院官网 ↗', 'Institute Website ↗') }}</a>
                    <span class="ui-pill ui-pill-neutral">{{ isEn ? BRAND.institute.mottoEn : BRAND.institute.mottoZh }}</span>
                  </div>
                </div>
              </div>
              <p class="settings-footnote">{{ isEn ? BRAND.scopeEn : BRAND.scopeZh }}</p>
            </section>
          </div>

          <div v-show="active.id === 'appearance'">
            <AppearanceSettings />
          </div>
          <div v-if="active.id === 'skills'">
            <SkillsSettings />
          </div>
          <div v-if="active.id === 'memory'">
            <MemorySettings />
          </div>
          <template v-if="canManage">
          <StatusNotice v-if="error && hasStaticPaneError" class="settings-load-error" :title="bi('本机状态读取失败', 'Failed to Load Status')" :message="error" @dismiss="error = ''" />
          <p v-if="busy && hasStaticPaneError" class="settings-loading" role="status">{{ bi('正在读取本机状态…', 'Loading system status…') }}</p>

          <div v-show="active.id === 'general'">
            <div class="ui-kpi-grid" style="margin-bottom: 18px;">
              <div class="ui-kpi-card">
                <span class="ui-kpi-label">{{ bi('运行环境', 'Environment') }}</span>
                <span class="ui-kpi-value">{{ !state ? bi('未确认', 'Unverified') : state.deployment_mode === 'container' ? bi('容器部署', 'Container') : bi('本机部署', 'Native') }}</span>
                <span class="ui-kpi-sub">{{ checkedAt ? bi(`${checkedAt} 核对`, `Checked ${checkedAt}`) : bi('自动读取中', 'Checking') }}</span>
              </div>
              <div class="ui-kpi-card">
                <span class="ui-kpi-label">{{ bi('业务数据库', 'Database') }}</span>
                <span class="ui-kpi-value">{{ databaseStatus }}</span>
                <span class="ui-kpi-sub">PostgreSQL / pgvector</span>
              </div>
              <div class="ui-kpi-card">
                <span class="ui-kpi-label">{{ bi('回答服务', 'Answering LLM') }}</span>
                <span class="ui-kpi-value">{{ answeringStatus }}</span>
                <span class="ui-kpi-sub">{{ bi('对话与文献问答模型', 'Chat & Literature Q&A') }}</span>
              </div>
              <div class="ui-kpi-card">
                <span class="ui-kpi-label">{{ bi('语义检索', 'Semantic Search') }}</span>
                <span class="ui-kpi-value">{{ embeddingStatus }}</span>
                <span class="ui-kpi-sub">{{ bi('本地多语言嵌入模型', 'Local Multilingual Embeddings') }}</span>
              </div>
            </div>
            <section class="settings-group" aria-labelledby="settings-services">
              <div class="settings-group-head">
                <h3 id="settings-services">{{ bi('核心服务就绪度', 'Core Service Readiness') }}</h3>
                <span class="ui-pill" :class="!state ? 'ui-pill-warning' : state.ready ? 'ui-pill-success' : 'ui-pill-danger'">
                  <span class="ui-dot" aria-hidden="true" />
                  {{ !state ? bi('本机状态未确认', 'Status Unverified') : state.ready ? bi('业务数据库已就绪', 'Database Ready') : bi('数据库尚未就绪', 'Database Not Ready') }}
                </span>
              </div>
              <div class="settings-row"><div><h4>{{ bi('回答服务', 'Answering Service') }}</h4><p>{{ bi('工作台对话与文献问答使用的远程或本地大模型', 'Remote or local models for workbench chat and RAG Q&A') }}</p></div><span class="ui-pill" :class="state?.answering_configured ? 'ui-pill-success' : 'ui-pill-warning'"><span class="ui-dot" aria-hidden="true" />{{ answeringStatus }}</span></div>
              <div class="settings-row"><div><h4>{{ bi('业务数据库', 'Database') }}</h4><p>{{ bi('会话、项目与科研记录持久化存储（PostgreSQL / pgvector）', 'Persistent storage for sessions, projects, and artifacts') }}</p></div><span class="ui-pill" :class="state?.ready ? 'ui-pill-success' : 'ui-pill-warning'"><span class="ui-dot" aria-hidden="true" />{{ databaseStatus }}</span></div>
              <div class="settings-row"><div><h4>{{ bi('语义检索', 'Semantic Retrieval') }}</h4><p>{{ bi('本地多语言嵌入模型配置状态', 'Local multilingual embedding model readiness') }}</p></div><span class="ui-pill" :class="state?.embedding_configured ? 'ui-pill-success' : 'ui-pill-warning'"><span class="ui-dot" aria-hidden="true" />{{ embeddingStatus }}</span></div>
              <p class="settings-footnote">{{ bi('配置状态不代表已通过外部服务连通性或回答质量验收；详细参数可在左侧对应分类中查看。', 'Configuration status does not imply external API connectivity or quality sign-off.') }}</p>
            </section>
            <section class="settings-group" aria-labelledby="settings-mcp-transport">
              <div class="settings-group-head">
                <h3 id="settings-mcp-transport">{{ bi('Astronomy MCP 通道', 'Astronomy MCP Transport') }}</h3>
                <span class="ui-pill" :class="mcpTransportPillClass"><span class="ui-dot" aria-hidden="true" />{{ mcpTransportLabel }}</span>
              </div>
              <SuccessToast v-model:message="mcpSuccess" />
              <StatusNotice v-if="mcpError" class="settings-load-error" :title="bi('天文查询通道切换未完成', 'Failed to Switch Transport')" :message="mcpError" @dismiss="mcpError = ''" />
              <label class="settings-row settings-switch-row">
                <div>
                  <h4>{{ bi('通过本地 MCP 执行天文查询', 'Query Astronomy via Local MCP') }}</h4>
                  <p>{{ mcpTransportDescription }}</p>
                </div>
                <input
                  class="settings-switch"
                  type="checkbox"
                  role="switch"
                  :aria-label="bi('通过本地 MCP 执行天文查询', 'Query Astronomy via local MCP')"
                  :checked="state?.astronomy_tool_transport === 'mcp'"
                  :disabled="!state || busy || mcpBusy"
                  @change="toggleAstronomyTransport($event)"
                />
              </label>
              <p v-if="mcpBusy" class="settings-loading" role="status">{{ bi('正在切换并核验天文查询通道…', 'Switching and verifying transport…') }}</p>
              <p class="settings-footnote">{{ bi('仅影响聊天中的 SIMBAD、ADS、Gaia DR3 与 VizieR 查询。开启时会在服务端启动并核验固定本机 MCP 子进程（协议 2026-07-28），关闭后立即切回直连并回收子进程；对话执行期间不允许切换。项目重跑与固定科研流程不受影响。', 'Affects chat SIMBAD/ADS/Gaia/VizieR queries only. Cannot switch while a turn is running.') }}</p>
            </section>
          </div>

          <div v-show="active.id === 'models'">
            <ModelProvidersSettings @changed="load()" />
            <section class="settings-group"><h3>{{ bi('文本与文献发送', 'Prompt & Literature Sending') }}</h3><p>{{ bi('每个会话可在输入区切换模型，保留已有上下文。文献问答会先展示本次问题、引用片段及所选历史，确认后再发送给所选服务商。', 'Switch models per conversation while keeping context. Literature Q&A previews passages for approval before sending.') }}</p><p class="settings-footnote">{{ bi('上传文档、构建索引和取消预览不会自动发送文献。打开模型设置不会调用回答模型。', 'Uploading documents or indexing never sends contents externally.') }}</p></section>
          </div>

          <div v-show="active.id === 'assistant'" class="settings-assistant-section"><LocalTitleSettings /></div>

          <div v-show="active.id === 'storage'">
            <section class="settings-group">
              <div class="settings-group-head">
                <h3>{{ bi('数据库存储', 'Database Storage') }}</h3>
                <span class="ui-pill" :class="state?.ready ? 'ui-pill-success' : 'ui-pill-warning'"><span class="ui-dot" aria-hidden="true" />{{ databaseStatus }}</span>
              </div>
              <p class="small muted">{{ state?.message || bi('尚未确认数据库状态。', 'Database status unconfirmed.') }}</p>
              <template v-if="state?.ready">
                <div style="display: grid; gap: 6px; margin: 14px 0 4px;">
                  <div class="ui-card-head"><span class="small muted">{{ bi('业务数据占用', 'Workspace Storage Used') }}</span><span class="small mono">{{ bytes(state.database_used_bytes) }} / {{ bytes(state.business_budget_bytes) }} ({{ databaseUsagePercent }}%)</span></div>
                  <div class="ui-progress" role="progressbar" :aria-valuenow="databaseUsagePercent" aria-valuemin="0" aria-valuemax="100"><div class="ui-progress-fill" :style="{ width: `${databaseUsagePercent}%` }" /></div>
                </div>
                <dl class="ui-param-grid">
                  <div class="ui-param-tile"><dt>{{ bi('PostgreSQL 版本', 'PostgreSQL Version') }}</dt><dd>{{ state.database_version }}</dd></div>
                  <div class="ui-param-tile"><dt>{{ bi('Schema 版本', 'Schema Version') }}</dt><dd>schema {{ state.database_schema }}</dd></div>
                  <div class="ui-param-tile"><dt>{{ bi('pgvector 扩展', 'pgvector Extension') }}</dt><dd>{{ state.vector_version }}</dd></div>
                </dl>
              </template>
              <p v-if="state && !state.ready" class="settings-footnote">{{ bi('数据库尚未就绪，请由管理员按部署维护手册检查连接与账号数据空间。此页不执行数据库初始化。', 'Database is not ready. Contact an administrator; this page does not run migrations.') }}</p>
            </section>
            <section class="settings-group">
              <div class="settings-group-head">
                <h3>{{ bi('语义检索模型', 'Semantic Retrieval Model') }}</h3>
                <span class="ui-pill" :class="state?.embedding_configured ? 'ui-pill-success' : 'ui-pill-warning'"><span class="ui-dot" aria-hidden="true" />{{ embeddingStatus }}</span>
              </div>
              <p class="small muted">{{ !state ? bi('配置状态未确认', 'Unverified') : state.embedding_configured ? bi('已配置；文件与推理能力在构建索引时核对', 'Configured; verified during indexing') : bi('未配置时仍可使用词法检索，语义检索显示降级', 'Lexical search remains available; semantic search degraded') }}</p>
              <dl class="ui-param-grid">
                <div class="ui-param-tile"><dt>{{ bi('嵌入模型', 'Embedding Model') }}</dt><dd>{{ state?.embedding_model || bi('未确认', 'Unverified') }}</dd></div>
                <div class="ui-param-tile"><dt>{{ bi('向量维度', 'Vector Dimensions') }}</dt><dd>{{ state?.embedding_dimension ?? bi('未确认', 'Unverified') }}</dd></div>
                <div class="ui-param-tile"><dt>{{ bi('向量存储预算', 'Vector Budget') }}</dt><dd>{{ bytes(state?.vector_budget_bytes) }}</dd></div>
              </dl>
              <p class="settings-footnote">{{ bi('扫描 PDF 暂不支持 OCR；嵌入模型无法补回缺失的原文。', 'Scanned PDF OCR is not supported.') }}</p>
            </section>
            <details class="settings-maintenance"><summary>{{ bi('部署与维护说明', 'Deployment & Maintenance Notes') }}</summary><p v-if="state?.deployment_mode === 'container'">{{ bi('数据库与模型存储由容器部署配置管理，原生环境中的数据不会自动迁入。', 'Managed by container volumes; native data is not migrated automatically.') }}</p><p>{{ bi('连接由服务端的 ASTROAGENT_DATABASE_URL 管理，需提前安装 pgvector 和 pg_trgm。连接串与密钥不能放进浏览器配置或版本仓库。', 'Managed server-side via ASTROAGENT_DATABASE_URL with pgvector and pg_trgm.') }}</p><p>{{ bi('本地模型使用固定文件及哈希，通过 ASTROAGENT_RAG_MODEL_PATH 和 ASTROAGENT_RAG_MODEL_SHA256 配置。', 'Local embedding model uses pinned files and SHA-256 verification.') }}</p><a href="https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2" target="_blank" rel="noopener noreferrer">{{ bi('查看嵌入模型来源与许可 ↗', 'View embedding model license ↗') }}</a></details>
          </div>
          </template>

          <div v-show="active.id === 'data'">
            <SuccessToast v-model:message="archivedMessage" />
            <StatusNotice v-if="archivedError" class="settings-load-error" :title="bi('数据管理操作未完成', 'Data Action Failed')" :message="archivedError" @dismiss="archivedError = ''" />
            <section class="settings-group" aria-labelledby="settings-archived-chats">
              <div class="settings-group-head settings-group-head-compact">
                <div>
                  <h3 id="settings-archived-chats">{{ bi('已归档会话', 'Archived Conversations') }}</h3>
                  <p class="small muted">{{ bi('收纳在左侧会话列表中归档的不活跃会话，可随时查看、恢复或永久删除。', 'View, restore, or permanently delete archived conversations.') }}</p>
                </div>
                <div class="settings-archive-actions">
                  <span class="ui-pill ui-pill-neutral">{{ archivedLoading && !store.archived.length ? bi('读取中…', 'Loading…') : bi(`${store.archived.length} 个`, `${store.archived.length}`) }}</span>
                  <button type="button" :disabled="archivedBusy" @click="openArchiveDialog">{{ bi('管理归档', 'Manage Archive') }}</button>
                </div>
              </div>
            </section>
            <section class="settings-group" aria-labelledby="settings-projects-backup">
              <div class="settings-group-head">
                <div>
                  <h3 id="settings-projects-backup">{{ bi('科研项目与备份迁移', 'Research Projects & Backups') }}</h3>
                  <p class="small muted">{{ bi('按课题集中管理项目指令、参考知识、命名快照、离线 ZIP 导出与恢复。', 'Manage project instructions, knowledge, snapshots, and ZIP exports.') }}</p>
                </div>
                <div class="settings-archive-actions">
                  <button type="button" class="button-primary" :disabled="archivedBusy || projectsStore.customProjects.length >= 20" @click="createProjectDialog?.open()">{{ bi('＋ 新建项目', '+ New Project') }}</button>
                  <label class="settings-upload-btn" :class="{ disabled: archivedBusy }">
                    <span>{{ archivedBusy ? bi('正在导入…', 'Importing…') : bi('导入 ZIP 备份', 'Import ZIP') }}</span>
                    <input type="file" class="sr-only" accept=".zip,application/zip" :disabled="archivedBusy" @change="handleImportZip" />
                  </label>
                </div>
              </div>
              <div class="settings-archive-list">
                <div v-if="projectsStore.defaultProject" class="settings-row">
                  <div>
                    <h4>{{ bi('个人空间（默认）', 'Personal Space (Default)') }}</h4>
                    <div class="ui-pill-list" style="margin-top: 6px;">
                      <span class="ui-pill ui-pill-neutral">{{ bi('默认工作区', 'Default Space') }}</span>
                      <span class="ui-pill ui-pill-accent">{{ bi(`${projectsStore.conversationCountFor(projectsStore.defaultProject.id)} 个对话`, `${projectsStore.conversationCountFor(projectsStore.defaultProject.id)} chats`) }}</span>
                      <span class="ui-pill ui-pill-neutral">r{{ projectsStore.defaultProject.revision }}</span>
                    </div>
                  </div>
                  <div class="settings-archive-actions">
                    <RouterLink :to="{ path: '/workbench', query: { result: 'tables' } }" class="settings-action-link">{{ bi('数据表', 'Tables') }}</RouterLink>
                    <button type="button" :disabled="archivedBusy" @click="openSettingsProjectManager(projectsStore.defaultProject.id, 'snapshots')">{{ bi('快照', 'Snapshots') }}</button>
                    <button type="button" :disabled="archivedBusy" @click="openSettingsProjectManager(projectsStore.defaultProject.id, 'context')">{{ bi('管理与备份', 'Manage & Backup') }}</button>
                  </div>
                </div>
                <div v-for="project in projectsStore.customProjects" :key="project.id" class="settings-row">
                  <div>
                    <h4>{{ project.name }}</h4>
                    <div class="ui-pill-list" style="margin-top: 6px;">
                      <span v-if="project.provenance === 'imported_unverified'" class="ui-pill ui-pill-warning">{{ bi('导入 · 未认证', 'Imported · Unverified') }}</span>
                      <span v-else-if="(project.description || '').trim()" class="ui-pill ui-pill-success">{{ bi('已设指令', 'Instructions Set') }}</span>
                      <span class="ui-pill ui-pill-accent">{{ bi(`${projectsStore.conversationCountFor(project.id)} 个对话`, `${projectsStore.conversationCountFor(project.id)} chats`) }}</span>
                      <span class="ui-pill ui-pill-neutral">r{{ project.revision }}</span>
                    </div>
                  </div>
                  <div class="settings-archive-actions">
                    <RouterLink :to="`/workbench?project=${encodeURIComponent(project.id)}`" class="settings-action-link">{{ bi('进入对话', 'Open Chat') }}</RouterLink>
                    <RouterLink :to="{ path: '/workbench', query: { project: project.id, result: 'tables' } }" class="settings-action-link">{{ bi('数据表', 'Tables') }}</RouterLink>
                    <button type="button" :disabled="archivedBusy" @click="openSettingsProjectManager(project.id, 'context')">{{ bi('管理与备份', 'Manage & Backup') }}</button>
                  </div>
                </div>
                <p v-if="!projectsStore.customProjects.length && !projectsStore.defaultProject && !archivedLoading" class="small muted">{{ bi('尚未建立课题项目，点击右上角「新建项目」或导入本地 ZIP 备份包（上限 32 MiB，不覆盖现有数据）。', 'No projects yet. Create a project or import a ZIP backup (up to 32 MiB).') }}</p>
              </div>
              <p class="settings-footnote">{{ bi('导入 ZIP 备份包上限 32 MiB，恢复为独立科研项目且不覆盖现有数据；归档哈希仅证明包内完整性，来源未经认证。', 'Imported ZIP archives (max 32 MiB) never overwrite existing projects; archive hashes verify package integrity only.') }}</p>
            </section>
            <section v-if="canManage" class="settings-group">
              <h3>{{ bi('服务器备份与保留', 'Server Backup & Retention') }}</h3>
              <p>{{ bi('整库备份通过 PostgreSQL 维护工具完成；恢复时使用全新数据库。卸载程序默认保留数据库、模型和备份。', 'Full backups use PostgreSQL maintenance tools and restore into a clean database.') }}</p>
              <p class="settings-footnote">{{ bi('备份可能包含私人原文和问答，请保存在你控制的位置。此页面不会自动迁移或清理数据。', 'Backups may contain private documents; store them securely.') }}</p>
            </section>
          </div>
        </div>
      </div>
    </main>
    <dialog ref="archiveDialog" class="project-dialog account-preferences-dialog account-dialog-wide" aria-labelledby="archived-chats-dialog-title" @click="onArchiveDialogBackdropClick" @cancel="archivedBusy && $event.preventDefault()">
      <header class="account-dialog-heading">
        <div class="settings-archive-dialog-title">
          <h2 id="archived-chats-dialog-title">{{ bi('已归档会话', 'Archived Conversations') }}</h2>
          <span class="ui-pill ui-pill-neutral">{{ bi(`${store.archived.length} 个`, `${store.archived.length}`) }}</span>
        </div>
        <button type="button" class="account-dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="archivedBusy" @click="archiveDialog?.close()">×</button>
      </header>
      <p v-if="archivedLoading && !store.archived.length" class="settings-loading" role="status">{{ bi('正在读取已归档会话…', 'Loading archived conversations…') }}</p>
      <div v-else-if="store.archived.length" class="settings-archive-list settings-archive-dialog-list">
        <div v-for="item in store.archived" :key="item.id" class="settings-row">
          <div>
            <h4>{{ item.title }}</h4>
            <div class="ui-pill-list" style="margin-top: 6px;">
              <span class="ui-pill ui-pill-neutral">{{ bi('归档于', 'Archived') }} {{ new Date(item.archived_at).toLocaleString(intlLocale, { timeZone: 'Asia/Shanghai' }) }}</span>
            </div>
          </div>
          <div class="settings-archive-actions">
            <RouterLink :to="`/conversations/${item.id}`" class="settings-action-link" @click="archiveDialog?.close()">{{ bi('查看', 'View') }}</RouterLink>
            <button type="button" :disabled="archivedBusy" @click="restoreArchived(item)">{{ bi('取消归档', 'Unarchive') }}</button>
            <button type="button" class="button-danger" :disabled="archivedBusy" @click="openDeleteArchived(item)">{{ bi('删除', 'Delete') }}</button>
          </div>
        </div>
      </div>
      <div v-else class="ui-empty-inline">
        <div class="ui-empty-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M3 7V4h7l2 3h9v13H3zM8 12h8M8 16h5" /></svg></div>
        <h3>{{ bi('暂无已归档会话', 'No Archived Conversations') }}</h3>
        <p>{{ bi('可在左侧会话列表的菜单中将不活跃的会话归档收纳，随时在此恢复。', 'Archive inactive conversations from the sidebar menu to access them here.') }}</p>
      </div>
    </dialog>
    <dialog ref="deleteArchiveDialog" class="project-dialog account-preferences-dialog" aria-labelledby="delete-archived-title" @close="deletingArchived = null" @cancel="archivedBusy && $event.preventDefault()">
      <header class="account-dialog-heading">
        <h2 id="delete-archived-title">{{ bi('永久删除已归档会话？', 'Delete Archived Conversation?') }}</h2>
        <button type="button" class="account-dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="archivedBusy" @click="deleteArchiveDialog?.close()">×</button>
      </header>
      <p>{{ bi(`将删除「${deletingArchived?.title}」及其中的消息，无法恢复。已经保存的项目快照与下载文件不受影响。`, `Permanently delete "${deletingArchived?.title}" and its messages? Saved snapshots and exports remain intact.`) }}</p>
      <div class="project-actions">
        <button type="button" :disabled="archivedBusy" @click="deleteArchiveDialog?.close()">{{ bi('取消', 'Cancel') }}</button>
        <button type="button" class="button-danger" :disabled="archivedBusy" @click="confirmDeleteArchived">{{ archivedBusy ? bi('正在删除…', 'Deleting…') : bi('确认永久删除', 'Delete Permanently') }}</button>
      </div>
    </dialog>
    <CreateProjectDialog ref="createProjectDialog" :default-start-chat="false" @created="onSettingsProjectCreated" />
    <ProjectManageDrawer ref="projectManageDrawer" @deleted="onSettingsProjectDeleted" />
  </div>
</template>

<style scoped>
.settings-brand-row {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 12px 0 8px;
  flex-wrap: wrap;
}

.settings-brand-copy {
  display: grid;
  gap: 3px;
  min-width: 0;
}

.settings-brand-copy h4 {
  margin: 0;
  font-size: 16px;
  font-weight: 620;
  color: var(--ink);
}

.settings-brand-inst {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--brand-institute, var(--accent));
}

.settings-brand-inst-en {
  margin: 0;
  font-size: 12.5px;
  color: var(--muted);
}

.settings-brand-copy a.ui-pill {
  text-decoration: none;
}

.settings-lang-segmented > button {
  min-width: 84px;
  padding-inline: 14px;
}
</style>
