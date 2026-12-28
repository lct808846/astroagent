<script setup lang="ts">
import '../identity.css'
import { closeDialogWithMotion } from '../utils/dialogMotion'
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
import AccountDataExport from '../components/AccountDataExport.vue'
import ArchivedTranscript from '../components/ArchivedTranscript.vue'
import TranslationSettings from '../components/TranslationSettings.vue'
import WorkspacePreferences from '../components/WorkspacePreferences.vue'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import { api, ApiError } from '../api'
import { BRAND } from '../i18n/brand'
import { useModels } from '../stores/models'
import { useProjects } from '../stores/projects'
import { useWorkbench } from '../stores/workbench'
import GuideDirectory from '../components/GuideDirectory.vue'
import ResearchPrivacy from '../components/ResearchPrivacy.vue'
import ResearchAlerts from '../components/ResearchAlerts.vue'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import { setupApi } from '../api/rag'
import type { ArchivedConversation, Project, SetupStatus } from '../types'

const route = useRoute(), router = useRouter(), models = useModels(), projectsStore = useProjects(), store = useWorkbench()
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
  { id: 'translation', group: 'app', label: bi('翻译', 'Translation'), description: bi('翻译偏好与个人术语库', 'Translation preferences and personal glossary'), keywords: '翻译 术语 词库 目标语言 自动翻译 双语对照 translation glossary bilingual CSV', icon: 'M3 5h12M9 2v3M5 8q3 6 9 8M13 5Q11 13 3 17M12 22l5-13 5 13M14 18h6' },
  { id: 'startup', group: 'app', label: bi('通用设置', 'General'), description: bi('登录后的默认模块、对话交互、语言、通知与快捷键', 'Start module, conversation, language, notifications and shortcuts.'), keywords: '登录后的默认模块与侧栏状态 对话 交互 发送方式 快捷任务 自动跟随 语言 中文 英文 通知 提醒 快捷键 键盘 Choose the start module, sidebar, conversation, language, notifications and keyboard shortcuts.', icon: 'M3 11l9-8 9 8v10H3zM10 21v-7h4v7' },
  { id: 'chat', group: 'app', label: bi('对话与交互', 'Conversation'), description: bi('发送方式、快捷任务与自动跟随', 'Sending, shortcuts and auto-scroll.'), keywords: '发送方式、快捷任务与自动跟随 Sending, shortcuts and auto-scroll.', icon: 'M3 4h18v13H9l-6 4zM7 9h10M7 13h6' },
  { id: 'notifications', group: 'app', label: bi('通知与提醒', 'Notifications'), description: bi('对话、计算和绘图完成提醒', 'Reply, computation and plot alerts.'), keywords: '工作台回答完成提醒 Workbench reply alerts.', icon: 'M5 17V9a7 7 0 0 1 14 0v8l2 1H3zM10 21h4' },
  { id: 'shortcuts', group: 'app', label: bi('快捷键', 'Shortcuts'), description: bi('工作台键盘操作', 'Keyboard controls for the workbench.'), keywords: '工作台键盘操作 新建会话 科研画布 结果栏 上传文件 项目资料 跳转 Keyboard controls for the workbench.', icon: 'M2 5h20v14H2zM6 10h1m4 0h1m4 0h1M8 15h8' },
  { id: 'queries', group: 'app', label: bi('数据查询', 'Data queries'), description: bi('星表查询上限、匹配半径与导出格式', 'Catalog matching, limits and export.'), keywords: '星表匹配半径和导出 Catalog matching, limits and export.', icon: 'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6' },
  { id: 'plotting', group: 'app', label: bi('绘图与可视化', 'Visualization'), description: bi('数据表直接绘图的默认参数', 'Defaults for direct plots from tables.'), keywords: '数据表直接绘图的默认参数 Defaults for direct plots from tables.', icon: 'M3 3v18h18M6 16l5-7 5 3 5-8' },
  { id: 'citations', group: 'app', label: bi('文献与引用', 'Literature'), description: bi('个人文献库导入、引用导出与分页', 'Library imports and pagination.'), keywords: '个人文献库导入与分页 Library imports and pagination.', icon: 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14' },
  { id: 'privacy', group: 'app', label: bi('隐私与授权', 'Privacy'), description: bi('项目知识库检索、剪贴板图片与第三方服务。', 'Project retrieval, clipboard images, and third-party services.'), keywords: '项目知识库检索与剪贴板图片 Zotero 第三方服务 集成 连接 Project retrieval and clipboard images. third-party integrations', icon: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3' },
  { id: 'guides', group: 'app', label: bi('操作指引和功能导览', 'Guides & tours'), description: bi('按功能查找指引，随时开始导览。', 'Find a guide and start a tour whenever you need.'), keywords: '教程 导览 上手 智能体 科研画布 天文数据库 扩展数据库 图书馆 文献库 论文 图像 项目 guides tutorials canvas extensions library catalogs images papers projects agent', icon: 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14' },
  { id: 'labs', group: 'app', label: bi('实验性功能', 'Experimental features'), description: bi('试用新的数据阅读方式。', 'Preview new ways to read data.'), keywords: '数据表 高亮 实验 preview', icon: 'M9 3h6M10 3v7L4 20h16l-6-10V3M8 14h8' },
  { id: 'about', group: 'app', label: bi(`关于${BRAND.productName}`, 'About'), description: bi('研究院归属与品牌信息', 'Institute and branding.'), keywords: '研究院归属与品牌信息 Institute and branding.', icon: 'M12 11v6M12 7v1M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0' },
  { id: 'account', group: 'account', label: bi('账户', 'Account'), description: bi('查看并管理个人资料、账户安全、登录方式与已登录设备。', 'Manage your profile, account security, sign-in, and active devices.'), keywords: '账户 账号 安全 登录 密码 会话 设备 详情 用户名 邮箱 角色 资料 account security password sessions devices username email role', icon: 'M12 12a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM5.5 19.2a7 7 0 0 1 13 0M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z' },
  { id: 'language', group: 'app', label: bi('语言', 'Language'), description: bi('切换中英文界面语言。', 'Choose your interface language.'), keywords: '语言 language 中文 English 英文 切换 研究院 大理大学 天信院 项目信息 关于 brand institute', icon: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM3.6 9h16.8M3.6 15h16.8M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18' },
  { id: 'appearance', group: 'app', label: bi('外观', 'Appearance'), description: bi('自定义配色主题、天文动态背景、界面密度、字号、排版与视觉性能开关。', 'Customize themes, celestial backdrop, density, font size, and visual effects.'), keywords: '外观 主题 配色 暗黑 暗夜 深色 浅色 白色 天文 背景 星空 轨道 动态 圆角 密度 字体 字号 排版 毛玻璃 模糊 阴影 光影 性能 省电 流畅 动效 appearance theme dark light', icon: 'M12 3a9 9 0 1 0 0 18 1.5 1.5 0 0 0 1.5-1.5c0-.4-.15-.77-.4-1.05-.25-.28-.4-.65-.4-1.05a1.5 1.5 0 0 1 1.5-1.5H16a5 5 0 0 0 5-5c0-4.42-4.03-7.9-9-7.9ZM7.5 10.5h.01M10.5 7.5h.01M14.5 7.5h.01M17 10.5h.01' },
  { id: 'skills', group: 'app', label: bi('技能与工具', 'Skills & Tools'), description: bi('管理可手动选用的科研技能，查看模型在对话中可调用的工具。', 'Manage manually selectable research skills and inspect the tools available to the chat model.'), keywords: '技能 skill 自动匹配 科研 工具 目录 MCP 天体 文献 绘图 N体 skills tools', icon: 'M12 3l2.2 5.2L19.5 10l-5.3 1.8L12 17l-2.2-5.2L4.5 10l5.3-1.8L12 3z' },
  { id: 'general', group: 'app', label: bi('概览', 'System Overview'), description: bi('查看当前工作环境、服务状态与 Astronomy MCP 查询通道。', 'Inspect runtime environment, service readiness, and Astronomy MCP transport.'), keywords: '常规 状态 环境 版本 MCP mcp 天文 通道 直连 切换 overview status', icon: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z' },
  { id: 'models', group: 'app', label: bi('模型', 'Models & Providers'), description: bi('管理模型服务商与会话命名，为工作台选择可用模型。', 'Manage LLM providers, auto-naming, and select workbench models.'), keywords: '远程 服务商 提供方 千问 deepseek qwen OpenAI API 密钥 默认 个人 共享 本地 模型 自动 标题 命名 Ollama title models providers', icon: 'm12 3 9 5v8l-9 5-9-5V8zM3 8l9 5 9-5M12 13v8' },
  { id: 'memory', group: 'app', label: bi('记忆', 'Memory'), description: bi('管理模型记住的偏好和研究习惯。', 'Manage preferences and research habits remembered by the model.'), keywords: '记忆 长期记忆 摘要 添加 删除 全局 上下文 memory preferences summary', icon: 'M8 4h8a4 4 0 0 1 4 4v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a4 4 0 0 1 4-4ZM8 9h8M8 13h8M8 17h5' },
  { id: 'data', group: 'app', label: bi('数据管理', 'Data Management'), description: bi('管理会话与项目归档、检索与存储，或下载自己的账户数据。', 'Manage archives, storage & RAG, or download your account data.'), keywords: '数据 会话 项目 归档 恢复 删除 导出 下载 archive restore delete export download project 数据库 PostgreSQL 嵌入 向量 语义 检索 索引 storage vector', icon: 'M3 7V4h7l2 3h9v13H3zM8 12h8M8 16h5' },
])
const canManage = computed(() => !!identityUser.value?.admin)
const adminSections = ['general']
const availableSections = computed(() => sections.value.filter(section => canManage.value || !adminSections.includes(section.id)))
// 「对话与交互 / 语言 / 通知与提醒 / 快捷键」已归入「通用设置」（startup），导航与详情合并展示。
const mergedIntoStartup = new Set(['chat', 'language', 'notifications', 'shortcuts'])
const active = computed(() => {
  const requested = route.path === '/account' ? 'account' : route.query.section
  const aliases: Record<string, string> = { security: 'account', assistant: 'models', storage: 'data', connections: 'privacy', research: 'queries' }
  const id = mergedIntoStartup.has(String(requested)) ? 'startup' : aliases[String(requested)] ?? requested
  return availableSections.value.find(section => section.id === id)
    || availableSections.value.find(section => section.id === 'startup') || availableSections.value[0] || sections.value[0]!
})
const isAccountGroup = (id: string) => id === 'account'
const accountOpened = ref(isAccountGroup(active.value.id))
watch(() => active.value.id, id => { if (isAccountGroup(id)) accountOpened.value = true })
const search = ref(''), content = ref<HTMLElement | null>(null)
const mobileDetailOpen = ref(true)
// 拼音别名，让设置搜索支持输入拼音/首字母也能命中对应模块
const sectionPinyin: Record<string, string> = {
  startup: 'tongyong shezhi tong yong duihua jiaohu yuyan tongzhi kuaijiejian liao tian xiaoxi zhongwen yingwen kuai jie jian',
  chat: 'duihua jiaohu liao tian',
  notifications: 'tongzhi tixing xiaoxi',
  shortcuts: 'kuaijiejian kuai jie jian',
  queries: 'shuju chaxun chaxun',
  plotting: 'huitu keshihua tu biao',
  citations: 'wenxian yinyong cankao',
  privacy: 'yinsi shouquan quanxian',
  guides: 'caozuo zhiyin daohang jiaocheng',
  labs: 'shiyan gongneng shiyanxing',
  about: 'guanyu guan yu bangzhu',
  account: 'zhanghu zhang hu anquan mima',
  language: 'yuyan yu yan zhongwen yingwen',
  translation: 'fanyi shuyu ciku shuangyu',
  appearance: 'waiguan zhuti waiguan peise',
  skills: 'jineng gongju ji neng',
  general: 'gailan zhuangtai huanjing',
  models: 'moxing mo xing mingming',
  memory: 'jiyi ji yi zhaiyao changqi jiyi',
  data: 'shuju guanli shu ju guanli',
}
const filteredSections = computed(() => {
  const words = search.value.trim().toLocaleLowerCase().split(/\s+/)
  return availableSections.value.filter(section =>
    !mergedIntoStartup.has(section.id) && words.every(word =>
    `${section.label} ${section.description} ${section.keywords} ${sectionPinyin[section.id] || ''}`.toLocaleLowerCase().includes(word)))
})
const navigation = computed(() => {
  let order = search.value.trim() ? 0 : 2
  const groups = [
    { title: bi('账户', 'Account'), ariaLabel: bi('账户设置', 'Account settings'), ids: ['account'] },
    { title: bi('个性化', 'Personalization'), ids: ['appearance'] },
    { title: bi('通用', 'General'), ids: ['startup'] },
    { title: bi('智能助手', 'Assistant'), ids: ['models', 'memory', 'skills'] },
    { title: bi('科研工作', 'Research'), ids: ['queries', 'plotting', 'citations', 'translation'] },
    { title: bi('数据与隐私', 'Data & privacy'), ids: ['data', 'privacy'] },
    { title: bi('系统', 'System'), ids: ['guides', 'general', 'labs', 'about'] },
  ].map(group => ({
    title: group.title,
    ariaLabel: group.ariaLabel ?? group.title,
    items: filteredSections.value.filter(item => group.ids.includes(item.id))
      .sort((a, b) => group.ids.indexOf(a.id) - group.ids.indexOf(b.id)),
  })).filter(group => group.items.length).map(group => {
    const start = order
    order += group.items.length + 1
    return { ...group, start }
  })
  return { groups, footerOrder: order }
})
function selectSection(id: string) {
  mobileDetailOpen.value = true
  if (active.value.id !== id) void router.replace({ path: '/settings', query: { section: id } })
}
function backToSettingsList() {
  mobileDetailOpen.value = false
}
watch(() => [route.path, route.query.section], ([path, section]) => {
  if (path === '/settings' || path === '/account' || (typeof section === 'string' && section)) {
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
watch(canManage, allowed => { if (allowed) void load() }, { immediate: true })
watch(() => identityUser.value?.id, id => { if (id) void models.load() }, { immediate: true })

const archivedLoading = ref(false), archivedBusy = ref(false), archivedError = ref(''), archivedMessage = ref('')
const archiveDialog = ref<HTMLDialogElement | null>(null)
const archiveIsOpen = ref(false), archiveListFailed = ref(false)
const previewArchived = ref<ArchivedConversation | null>(null)
const archiveBack = ref<HTMLButtonElement | null>(null)
const archiveList = ref<HTMLElement | null>(null)
const archiveClose = ref<HTMLButtonElement | null>(null)
let lastPreviewId = ''
async function showArchivedPreview(item: ArchivedConversation) {
  previewArchived.value = item
  lastPreviewId = item.id
  await nextTick()
  archiveDialog.value?.scrollTo(0, 0)
  archiveBack.value?.focus()
}
async function backToArchive() {
  previewArchived.value = null
  const id = lastPreviewId
  await nextTick()
  const button = Array.from(archiveList.value?.querySelectorAll<HTMLButtonElement>('[data-preview-id]') ?? [])
    .find(value => value.dataset.previewId === id)
  const target = button ?? archiveClose.value
  target?.focus()
}
function cancelArchiveDialog(event: Event) {
  if (archivedBusy.value || previewArchived.value) event.preventDefault()
  if (!archivedBusy.value && previewArchived.value) void backToArchive()
}
function resetArchivePreview() {
  previewArchived.value = null
  lastPreviewId = ''
  archiveIsOpen.value = false
}
const deletingArchived = ref<ArchivedConversation | null>(null)
const deleteArchiveDialog = ref<HTMLDialogElement | null>(null)
async function loadArchived() {
  if (archivedLoading.value) return
  archivedLoading.value = true; archivedError.value = ''; archiveListFailed.value = false
  try {
    await store.refreshArchived()
  }
  catch (e) { archiveListFailed.value = true; archivedError.value = e instanceof Error ? e.message : bi('暂时无法读取数据管理记录。', 'Unable to load data management records.') }
  finally { archivedLoading.value = false }
}
async function openArchiveDialog() {
  archivedError.value = ''
  await nextTick()
  if (archiveDialog.value && !archiveDialog.value.open) {
    archiveDialog.value.showModal()
    archiveIsOpen.value = true
  }
  await loadArchived()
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
  archivedError.value = ''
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
const archivedProjectsLoading = ref(false), archivedProjectsBusy = ref(false), archivedProjectsError = ref('')
const archivedProjectsDialog = ref<HTMLDialogElement | null>(null)
const archivedProjectsOpen = ref(false), archivedProjectsFailed = ref(false)
async function loadArchivedProjects(force = false) {
  if (archivedProjectsLoading.value) return
  archivedProjectsLoading.value = true; archivedProjectsError.value = ''; archivedProjectsFailed.value = false
  try {
    await projectsStore.loadArchived(force)
  } catch (e) {
    archivedProjectsFailed.value = true
    archivedProjectsError.value = e instanceof Error ? e.message : bi('暂时无法读取已归档项目。', 'Unable to load archived projects.')
  } finally {
    archivedProjectsLoading.value = false
  }
}
async function openArchivedProjectsDialog() {
  archivedProjectsError.value = ''
  await nextTick()
  if (archivedProjectsDialog.value && !archivedProjectsDialog.value.open) {
    archivedProjectsDialog.value.showModal()
    archivedProjectsOpen.value = true
  }
  await loadArchivedProjects(true)
}
async function restoreArchivedProject(item: Project) {
  if (archivedProjectsBusy.value) return
  archivedProjectsBusy.value = true; archivedProjectsError.value = ''; archivedMessage.value = ''
  try {
    await projectsStore.unarchiveProject(item.id)
    archivedMessage.value = bi(`已恢复项目「${item.name}」至左侧项目列表。`, `Restored project "${item.name}" to the sidebar.`)
  } catch (e) {
    archivedProjectsError.value = e instanceof Error ? e.message : bi('恢复项目失败，请稍后重试。', 'Failed to restore project.')
  } finally {
    archivedProjectsBusy.value = false
  }
}
const sectionRevealPhase = ref(false)
watch(() => active.value.id, id => {
  sectionRevealPhase.value = !sectionRevealPhase.value
  if (id === 'data') {
    void loadArchived()
    void loadArchivedProjects()
  }
}, { immediate: true })
const hasStaticPaneError = computed(() =>
  adminSections.includes(active.value.id),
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
          <template v-for="group in navigation.groups" :key="group.title">
            <span
class="settings-nav-label" :class="{ 'settings-nav-label-spaced': group.start > 0 }"
              :style="{ '--nav-order': group.start }">{{ group.title }}</span>
            <nav :aria-label="group.ariaLabel" class="settings-nav-group">
              <button v-for="(section, index) in group.items" :key="section.id" :style="{ '--nav-order': group.start + index + 1 }" type="button" class="settings-nav-item" :aria-current="active.id === section.id ? 'page' : undefined" data-tooltip="" @click="selectSection(section.id)">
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
        <div
v-if="identityUser?.admin" class="settings-nav-footer"
          :style="{ '--nav-order': navigation.footerOrder }">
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
          <TranslationSettings v-if="active.id === 'translation'" />
          <MemorySettings v-else-if="active.id === 'memory'" />
          <WorkspacePreferences v-else-if="active.id !== 'startup'" :key="active.id" :section="active.id" />
          <WorkspacePreferences v-if="active.id === 'queries'" section="research" :title="bi('科研偏好', 'Research preferences')" />
          <GuideDirectory v-if="active.id === 'guides'" />
          <ResearchPrivacy v-if="active.id === 'privacy'" />
          <WorkspacePreferences v-if="active.id === 'privacy'" section="connections" :title="bi('第三方服务', 'Integrations')" />
          <AccountWorkspace v-if="accountOpened" v-show="active.id === 'account'" mode="all" />

          <!-- 通用设置：归并对话与交互 / 语言 / 通知与提醒 / 快捷键，按小标题细分 -->
          <template v-if="active.id === 'startup'">
            <WorkspacePreferences :key="'startup'" :section="'startup'" :title="bi('通用设置', 'General')" />
            <WorkspacePreferences :key="'chat'" :section="'chat'" :title="bi('对话与交互', 'Conversation')" />
            <section class="settings-group" aria-labelledby="settings-language-heading">
              <div class="settings-group-head">
                <h3 id="settings-language-heading">{{ bi('语言', 'Language') }}</h3>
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
            <WorkspacePreferences :key="'notifications'" :section="'notifications'" :title="bi('通知与提醒', 'Notifications')" />
            <ResearchAlerts v-if="identityUser" :owner="identityUser.id" settings />
            <WorkspacePreferences :key="'shortcuts'" :section="'shortcuts'" :title="bi('快捷键', 'Shortcuts')" />
          </template>

          <div v-show="active.id === 'about'">
            <section class="settings-group" aria-labelledby="settings-project-brand-heading">
              <div class="settings-group-head">
                <div>
                  <h3 id="settings-project-brand-heading">{{ bi('项目信息与研究院品牌', 'Project Info & Institute Brand') }}</h3>
                  <p class="small muted">{{ bi('核对依托研究院全称、统一网站标识及素材使用范围。', 'Review affiliated institute full names, brand emblem, and asset scope.') }}</p>
                </div>
                <RouterLink to="/" class="settings-action-link">{{ bi('打开网站首页 ↗', 'Open Homepage ↗') }}</RouterLink>
              </div>
              <div class="settings-brand-row">
                <BrandMark variant="emblem" :size="54" />
                <div class="settings-brand-copy">
                  <h4>{{ bi(BRAND.productName, BRAND.productNameEn) }} v{{ BRAND.version }}</h4>
                  <p class="settings-brand-inst">{{ BRAND.institute.zhName }}</p>
                  <p class="settings-brand-inst-en">{{ BRAND.institute.enName }} ({{ BRAND.institute.enShort }})</p>
                  <div class="ui-pill-list" style="margin-top: 8px;">
                    <a :href="BRAND.institute.url" target="_blank" rel="noopener noreferrer" class="ui-pill ui-pill-accent">{{ bi('研究院官网 ↗', 'Institute Website ↗') }}</a>
                    <span class="ui-pill ui-pill-neutral">{{ isEn ? BRAND.institute.mottoEn : BRAND.institute.mottoZh }}</span>
                  </div>
                </div>
              </div>
            </section>
          </div>

          <div v-show="active.id === 'appearance'">
            <AppearanceSettings />
          </div>
          <div v-if="active.id === 'skills'">
            <SkillsSettings />
          </div>
          <div v-if="active.id === 'models'">
            <ModelProvidersSettings @changed="canManage && load()" />
            <LocalTitleSettings />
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
            </section>
            <section class="settings-group" aria-labelledby="settings-mcp-transport">
              <div class="settings-group-head">
                <h3 id="settings-mcp-transport" :data-tooltip="bi('MCP（Model Context Protocol）用于本地天文查询服务的进程内直连与独立子进程两种通道。', 'MCP (Model Context Protocol) connects local astronomy query tools via direct or subprocess transport.')">{{ bi('Astronomy MCP 通道', 'Astronomy MCP Transport') }}</h3>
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
            </section>
          </div>

          <div v-show="active.id === 'data'">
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
            </section>
            <details class="settings-maintenance"><summary>{{ bi('部署与维护说明', 'Deployment & Maintenance Notes') }}</summary><p v-if="state?.deployment_mode === 'container'">{{ bi('数据库与模型存储由容器部署配置管理，原生环境中的数据不会自动迁入。', 'Managed by container volumes; native data is not migrated automatically.') }}</p><p>{{ bi('连接由服务端的 ASTROAGENT_DATABASE_URL 管理，需提前安装 pgvector 和 pg_trgm。连接串与密钥不能放进浏览器配置或版本仓库。', 'Managed server-side via ASTROAGENT_DATABASE_URL with pgvector and pg_trgm.') }}</p><p>{{ bi('本地模型使用固定文件及哈希，通过 ASTROAGENT_RAG_MODEL_PATH 和 ASTROAGENT_RAG_MODEL_SHA256 配置。', 'Local embedding model uses pinned files and SHA-256 verification.') }}</p><a href="https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2" target="_blank" rel="noopener noreferrer">{{ bi('查看嵌入模型来源与许可 ↗', 'View embedding model license ↗') }}</a></details>
          </div>
          </template>

          <div v-show="active.id === 'data'">
            <SuccessToast v-model:message="archivedMessage" />
            <StatusNotice v-if="archivedError && !archiveIsOpen" class="settings-load-error" :title="bi('数据管理操作未完成', 'Data Action Failed')" :message="archivedError" @dismiss="archivedError = ''" />
            <StatusNotice v-if="archivedProjectsError && !archivedProjectsOpen" class="settings-load-error" :title="bi('项目归档读取未完成', 'Archived Projects Unavailable')" :message="archivedProjectsError" @dismiss="archivedProjectsError = ''" />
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
            <section class="settings-group" aria-labelledby="settings-archived-projects">
              <div class="settings-group-head settings-group-head-compact">
                <div>
                  <h3 id="settings-archived-projects">{{ bi('已归档项目', 'Archived Projects') }}</h3>
                  <p class="small muted">{{ bi('收纳已归档的科研项目，可随时恢复至侧边栏项目列表。', 'Restore archived research projects back to the sidebar.') }}</p>
                </div>
                <div class="settings-archive-actions">
                  <span class="ui-pill ui-pill-neutral">{{ archivedProjectsLoading && !projectsStore.archivedProjects.length ? bi('读取中…', 'Loading…') : bi(`${projectsStore.archivedProjects.length} 个`, `${projectsStore.archivedProjects.length}`) }}</span>
                  <button type="button" :disabled="archivedProjectsBusy" @click="openArchivedProjectsDialog">{{ bi('管理归档', 'Manage Archive') }}</button>
                </div>
              </div>
            </section>
            <AccountDataExport />
            <section v-if="canManage" class="settings-group">
              <h3>{{ bi('服务器备份与保留', 'Server Backup & Retention') }}</h3>
              <p>{{ bi('整库备份通过 PostgreSQL 维护工具完成；恢复时使用全新数据库。卸载程序默认保留数据库、模型和备份。', 'Full backups use PostgreSQL maintenance tools and restore into a clean database.') }}</p>
            </section>
          </div>
        </div>
      </div>
    </main>
    <dialog ref="archiveDialog" class="project-dialog account-preferences-dialog account-dialog-wide settings-archive-modal" aria-labelledby="archived-chats-dialog-title" @cancel="cancelArchiveDialog" @close="resetArchivePreview">
      <header class="account-dialog-heading archive-modal-head">
        <div class="archive-modal-heading">
          <button v-if="previewArchived" ref="archiveBack" type="button" class="archive-back-button" @click="backToArchive">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m6-6-6 6 6 6" /></svg>
            {{ bi('返回归档列表', 'Back to Archive') }}
          </button>
          <div class="settings-archive-dialog-title">
            <h2 id="archived-chats-dialog-title">{{ previewArchived?.title ?? bi('已归档会话', 'Archived Conversations') }}</h2>
            <span v-if="previewArchived" class="ui-pill ui-pill-neutral">{{ bi('只读预览', 'Read-Only Preview') }}</span>
            <span v-else-if="!archivedLoading && !archivedError" class="ui-pill ui-pill-neutral">{{ bi(`${store.archived.length} 条`, `${store.archived.length}`) }}</span>
          </div>
          <p class="small muted">
            {{ previewArchived ? bi('在此查看历史消息，不会取消归档。', 'Review saved messages without unarchiving.') : bi('查看历史消息，或将会话恢复至侧栏。', 'Read saved messages or restore conversations to the sidebar.') }}
          </p>
        </div>
        <button ref="archiveClose" type="button" class="account-dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="archivedBusy" @click="closeDialogWithMotion(archiveDialog)">×</button>
      </header>
      <ArchivedTranscript v-if="previewArchived" :conversation-id="previewArchived.id" />
      <template v-else>
        <StatusNotice v-if="archivedError && !deletingArchived" :title="bi('归档操作未完成', 'Archive Action Failed')" :message="archivedError" @dismiss="archivedError = ''" />
        <p v-if="archivedLoading && !store.archived.length" class="settings-loading" role="status">{{ bi('正在读取已归档会话…', 'Loading archived conversations…') }}</p>
        <ul v-else-if="store.archived.length" ref="archiveList" class="archive-entry-list" :aria-label="bi('已归档会话', 'Archived Conversations')">
          <li v-for="item in store.archived" :key="item.id" class="archive-entry">
            <div class="archive-entry-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M4 5h16v4H4zM6 9v10h12V9m-8 4h4" /></svg></div>
            <div class="archive-entry-info">
              <h3>{{ item.title }}</h3>
              <p class="small muted">{{ bi('归档于', 'Archived') }} <time :datetime="item.archived_at">{{ new Date(item.archived_at).toLocaleString(intlLocale, { timeZone: 'Asia/Shanghai' }) }}</time></p>
            </div>
            <div class="settings-archive-actions archive-entry-actions">
              <button type="button" class="archive-entry-view" :data-preview-id="item.id" :disabled="archivedBusy" @click="showArchivedPreview(item)">{{ bi('查看', 'View') }}</button>
              <button type="button" :disabled="archivedBusy" @click="restoreArchived(item)">{{ bi('取消归档', 'Unarchive') }}</button>
              <button type="button" class="archive-entry-delete" :disabled="archivedBusy" @click="openDeleteArchived(item)">{{ bi('删除', 'Delete') }}</button>
            </div>
          </li>
        </ul>
        <div v-else-if="archiveListFailed" class="ui-empty-inline">
          <h3>{{ bi('未能读取归档列表', 'Archive List Unavailable') }}</h3>
          <button type="button" @click="openArchiveDialog">{{ bi('重新加载归档', 'Retry Loading') }}</button>
        </div>
        <div v-else class="ui-empty-inline">
          <div class="ui-empty-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M3 7V4h7l2 3h9v13H3zM8 12h8M8 16h5" /></svg></div>
          <h3>{{ bi('暂无已归档会话', 'No Archived Conversations') }}</h3>
          <p>{{ bi('可以从侧栏的会话菜单归档对话，之后随时在此查看或恢复。', 'Archive a conversation from the sidebar menu to read or restore it here.') }}</p>
        </div>
      </template>
    </dialog>
    <dialog ref="archivedProjectsDialog" class="project-dialog account-preferences-dialog account-dialog-wide settings-archive-modal" aria-labelledby="archived-projects-dialog-title" @cancel="archivedProjectsBusy && $event.preventDefault()" @close="archivedProjectsOpen = false">
      <header class="account-dialog-heading archive-modal-head">
        <div class="archive-modal-heading">
          <div class="settings-archive-dialog-title">
            <h2 id="archived-projects-dialog-title">{{ bi('已归档项目', 'Archived Projects') }}</h2>
            <span v-if="!archivedProjectsLoading && !archivedProjectsError" class="ui-pill ui-pill-neutral">{{ bi(`${projectsStore.archivedProjects.length} 个`, `${projectsStore.archivedProjects.length}`) }}</span>
          </div>
          <p class="small muted">{{ bi('将已归档的科研项目恢复至侧栏列表。', 'Restore archived research projects back to the sidebar.') }}</p>
        </div>
        <button type="button" class="account-dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="archivedProjectsBusy" @click="closeDialogWithMotion(archivedProjectsDialog)">×</button>
      </header>
      <StatusNotice v-if="archivedProjectsError" :title="bi('归档操作未完成', 'Archive Action Failed')" :message="archivedProjectsError" @dismiss="archivedProjectsError = ''" />
      <p v-if="archivedProjectsLoading && !projectsStore.archivedProjects.length" class="settings-loading" role="status">{{ bi('正在读取已归档项目…', 'Loading archived projects…') }}</p>
      <ul v-else-if="projectsStore.archivedProjects.length" class="archive-entry-list" :aria-label="bi('已归档项目', 'Archived Projects')">
        <li v-for="item in projectsStore.archivedProjects" :key="item.id" class="archive-entry">
          <div class="archive-entry-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M3 7V4h7l2 3h9v13H3z" /></svg></div>
          <div class="archive-entry-info">
            <h3>{{ item.name }}</h3>
            <p v-if="item.archived_at" class="small muted">{{ bi('归档于', 'Archived') }} <time :datetime="item.archived_at">{{ new Date(item.archived_at).toLocaleString(intlLocale, { timeZone: 'Asia/Shanghai' }) }}</time></p>
          </div>
          <div class="settings-archive-actions archive-entry-actions">
            <button type="button" :disabled="archivedProjectsBusy" @click="restoreArchivedProject(item)">{{ bi('恢复项目', 'Restore') }}</button>
          </div>
        </li>
      </ul>
      <div v-else-if="archivedProjectsFailed" class="ui-empty-inline">
        <h3>{{ bi('未能读取已归档项目', 'Archived Projects Unavailable') }}</h3>
        <button type="button" @click="openArchivedProjectsDialog">{{ bi('重新加载归档', 'Retry Loading') }}</button>
      </div>
      <div v-else class="ui-empty-inline">
        <div class="ui-empty-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M3 7V4h7l2 3h9v13H3z" /></svg></div>
        <h3>{{ bi('暂无已归档项目', 'No Archived Projects') }}</h3>
        <p>{{ bi('可以从项目菜单或项目设置中归档项目，之后随时在此恢复。', 'Archive a project from its menu or settings to restore it here later.') }}</p>
      </div>
    </dialog>
    <dialog ref="deleteArchiveDialog" class="project-dialog account-preferences-dialog" aria-labelledby="delete-archived-title" @close="deletingArchived = null" @cancel="archivedBusy && $event.preventDefault()">
      <header class="account-dialog-heading">
        <h2 id="delete-archived-title">{{ bi('永久删除已归档会话？', 'Delete Archived Conversation?') }}</h2>
        <button type="button" class="account-dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="archivedBusy" @click="closeDialogWithMotion(deleteArchiveDialog)">×</button>
      </header>
      <p>{{ bi(`将删除「${deletingArchived?.title}」、其中的消息，以及在该对话中导入或生成的数据表？无法恢复。项目快照和下载文件不受影响。`, `Permanently delete "${deletingArchived?.title}" and its messages, including tables imported or generated in the chat? Saved snapshots and downloaded files remain.`) }}</p>
      <StatusNotice v-if="archivedError && deletingArchived" :title="bi('删除未完成', 'Deletion Failed')" :message="archivedError" @dismiss="archivedError = ''" />
      <div class="project-actions">
        <button type="button" :disabled="archivedBusy" @click="closeDialogWithMotion(deleteArchiveDialog)">{{ bi('取消', 'Cancel') }}</button>
        <button type="button" class="button-danger" :disabled="archivedBusy" @click="confirmDeleteArchived">{{ archivedBusy ? bi('正在删除…', 'Deleting…') : bi('确认永久删除', 'Delete Permanently') }}</button>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.archive-modal-head { align-items: flex-start; }
.archive-modal-heading { min-width: 0; display: grid; gap: var(--space-1); }
.archive-modal-heading .settings-archive-dialog-title { flex-wrap: wrap; }
.archive-modal-heading h2, .archive-entry-info h3 { overflow-wrap: anywhere; }
.archive-back-button {
  display: inline-flex;
  align-items: center;
  justify-self: start;
  gap: var(--space-2);
  min-height: 40px;
  margin-bottom: var(--space-2);
  padding: 0 var(--space-3);
  border: 1px solid var(--line-strong, var(--line));
  border-radius: var(--radius-control);
  background: var(--surface-subtle, var(--soft));
  box-shadow: none;
  color: var(--ink);
  font: 600 13px/1.35 var(--font-ui);
  transition: background-color 160ms ease, border-color 160ms ease;
}
.archive-back-button svg { flex: none; color: var(--accent); }
.archive-back-button:hover:not(:disabled),
.archive-back-button:focus-visible {
  border-color: color-mix(in srgb, var(--accent) 44%, var(--line));
  background: var(--accent-soft);
  color: var(--ink);
  box-shadow: none;
  transform: none;
}
.archive-back-button:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.archive-back-button:active:not(:disabled) {
  background: color-mix(in srgb, var(--accent) 18%, var(--surface-subtle, var(--soft)));
  transform: none;
}
:global([data-motion='reduced']) .archive-back-button { transition: none; }
@media (prefers-reduced-motion: reduce) {
  .archive-back-button { transition: none; }
}
.archive-back-button svg, .archive-entry-icon svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
.archive-entry-list { display: grid; gap: var(--space-2); list-style: none; margin: 0; padding: 0; }
.archive-entry {
  display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: var(--space-3);
  padding: var(--space-3); border: 1px solid var(--line); background: var(--surface-subtle); border-radius: var(--radius-control);
}
.archive-entry-icon { display: grid; place-items: center; width: 32px; height: 32px; border-radius: var(--radius-control); color: var(--accent); background: var(--accent-soft); }
.archive-entry-info h3 { font-size: 14px; line-height: 1.45; margin: 0 0 2px; }
.archive-entry-info p { margin: 0; }
.archive-entry-actions .archive-entry-view { color: var(--accent); font-weight: 600; }
.archive-entry-actions .archive-entry-delete { color: var(--danger); border-color: transparent; background: transparent; box-shadow: none; }
@media (max-width: 620px) {
  .archive-entry { grid-template-columns: auto minmax(0, 1fr); }
  .archive-entry-actions { grid-column: 2; }
}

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
