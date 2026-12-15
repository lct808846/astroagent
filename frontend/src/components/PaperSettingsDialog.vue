<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, ref } from 'vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'
import type { PaperAiEditPref, PaperAiLanguagePref, PaperFileEntry, PaperRole } from '../api/papers'
import { useI18n } from '../stores/locale'
import { useModels } from '../stores/models'
import {
  usePaperSettings,
  type PaperFontSize,
  type PaperLineHeight,
  type PaperTabSize,
} from '../stores/paperSettings'

export type PaperSettingsTab = 'editor' | 'compiler' | 'workspace' | 'ai'

const props = defineProps<{
  paperTitle: string
  mainFile: string
  files: PaperFileEntry[]
  myRole: PaperRole
  compilerReady: boolean
}>()

const emit = defineEmits<{
  'change-main-file': [entry: PaperFileEntry]
  toast: [message: string]
}>()

const { bi } = useI18n()
const { settings } = usePaperSettings()
const modelsStore = useModels()

const dialogRef = ref<HTMLDialogElement | null>(null)
const bodyRef = ref<HTMLDivElement | null>(null)
const editorSwitches = ['commandCompletion', 'citeCompletion', 'synctex'] as const
const activeTab = ref<PaperSettingsTab>('editor')

function selectTab(tab: PaperSettingsTab) {
  activeTab.value = tab
  bodyRef.value?.scrollTo({ top: 0 })
  if (tab === 'ai' && !modelsStore.loaded && !modelsStore.loading) {
    void modelsStore.load()
  }
}

const canEditProject = computed(() => props.myRole === 'owner' || props.myRole === 'editor')

const texFiles = computed(() =>
  props.files.filter(f => f.kind === 'text' && /\.(tex|ltx)$/i.test(f.path)),
)

const mainFileOptions = computed<UiSelectOption<string>[]>(() =>
  texFiles.value.map(f => ({
    value: f.path,
    label: f.path,
  })),
)

const fontSizeOptions = computed<UiSelectOption<PaperFontSize>[]>(() => [
  { value: 12, label: bi('12 px（紧凑）', '12 px (Compact)') },
  { value: 13, label: bi('13 px（标准）', '13 px (Default)') },
  { value: 14, label: bi('14 px（清晰）', '14 px (Clear)') },
  { value: 15, label: bi('15 px（舒展）', '15 px (Large)') },
  { value: 16, label: bi('16 px（特大）', '16 px (Extra Large)') },
])

const lineHeightOptions = computed<UiSelectOption<PaperLineHeight>[]>(() => [
  { value: 1.5, label: bi('1.5 ×（高密度）', '1.5 × (Compact)') },
  { value: 1.7, label: bi('1.7 ×（推荐）', '1.7 × (Balanced)') },
  { value: 1.9, label: bi('1.9 ×（宽松阅读）', '1.9 × (Spacious)') },
])

const tabSizeOptions = computed<UiSelectOption<PaperTabSize>[]>(() => [
  { value: 2, label: bi('2 个空格', '2 spaces') },
  { value: 4, label: bi('4 个空格', '4 spaces') },
])

const aiModelOptions = computed<UiSelectOption<string>[]>(() => {
  const defaultName = modelsStore.defaultModel
    ? modelsStore.labelFor(modelsStore.defaultModel)
    : bi('系统默认', 'System Default')
  const items: UiSelectOption<string>[] = [
    { value: '', label: bi(`跟随系统默认（${defaultName}）`, `Follow default (${defaultName})`) },
  ]
  for (const m of modelsStore.options) {
    const scopePrefix = m.scope === 'personal' ? bi('[个人] ', '[Personal] ') : ''
    const providerTag = m.provider ? `${m.provider} · ` : ''
    items.push({ value: m.id, label: `${scopePrefix}${providerTag}${m.label}` })
  }
  return items
})

const aiLanguageOptions = computed<UiSelectOption<PaperAiLanguagePref>[]>(() => [
  { value: 'auto', label: bi('自动跟随提问语言', 'Match question language') },
  { value: 'zh', label: bi('中文学术解释优先', 'Chinese explanations first') },
  { value: 'en_academic', label: bi('英文期刊学术风格', 'Academic English style') },
])

const aiEditPrefOptions = computed<UiSelectOption<PaperAiEditPref>[]>(() => [
  { value: 'review_first', label: bi('审阅建议优先（适合多人协作）', 'Review suggestion first (Collaborative)') },
  { value: 'direct_first', label: bi('源码直接应用优先', 'Direct source apply first') },
])

const selectedAiModelValue = computed({
  get: () => {
    if (!settings.aiModelId) return ''
    return modelsStore.options.some(m => m.id === settings.aiModelId) ? settings.aiModelId : ''
  },
  set: (value: string) => {
    settings.aiModelId = value
    if (value) modelsStore.select('paper-studio', value)
  },
})

function onSelectMainFile(nextPath: string) {
  if (!canEditProject.value || nextPath === props.mainFile) return
  const found = texFiles.value.find(f => f.path === nextPath)
  if (found) emit('change-main-file', found)
}

async function open(tab: PaperSettingsTab = 'editor') {
  activeTab.value = tab
  if (!modelsStore.loaded && !modelsStore.loading) {
    void modelsStore.load()
  }
  await nextTick()
  bodyRef.value?.scrollTo({ top: 0 })
  dialogRef.value?.showModal()
}

function close() {
  void closeDialogWithMotion(dialogRef.value)
}

defineExpose({ open, close })
</script>

<template>
  <dialog
    ref="dialogRef"
    class="project-dialog paper-modal-dialog paper-settings-dialog"
    aria-labelledby="paper-settings-title"
    @cancel.prevent="close"
  >
    <div class="dialog-header">
      <div class="dialog-header-copy">
        <h2 id="paper-settings-title">{{ bi('论文工作区设置', 'Paper Studio Settings') }}</h2>
        <p class="small muted">
          {{ bi('编辑器与界面偏好实时生效并仅保存在当前浏览器；主编译入口修改会同步给所有协作者。', 'Editor and display preferences apply live locally; main document changes sync to all collaborators.') }}
        </p>
      </div>
      <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" @click="close">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
      </button>
    </div>

    <div class="ov-settings-layout">
      <nav class="ov-settings-nav" :aria-label="bi('设置分类', 'Settings categories')">
        <button
          type="button"
          class="ov-settings-nav-btn"
          :class="{ active: activeTab === 'editor' }"
          @click="selectTab('editor')"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m16 18 6-6-6-6M8 6l-6 6 6 6" /></svg>
          <span>{{ bi('编辑器', 'Editor') }}</span>
        </button>
        <button
          type="button"
          class="ov-settings-nav-btn"
          :class="{ active: activeTab === 'compiler' }"
          @click="selectTab('compiler')"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8" /><path d="M21 3v5h-5" /></svg>
          <span>{{ bi('编译与主文档', 'Compiler & Build') }}</span>
        </button>
        <button
          type="button"
          class="ov-settings-nav-btn"
          :class="{ active: activeTab === 'workspace' }"
          @click="selectTab('workspace')"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M9 4v16" /></svg>
          <span>{{ bi('工作区与协作', 'Workspace & Collab') }}</span>
        </button>
        <button
          type="button"
          class="ov-settings-nav-btn"
          :class="{ active: activeTab === 'ai' }"
          @click="selectTab('ai')"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9Z" /><path d="M19 16v4M17 18h4" /></svg>
          <span>{{ bi('AI 助手', 'AI Assistant') }}</span>
        </button>
      </nav>

      <div ref="bodyRef" class="ov-settings-body">
        <!-- 1. EDITOR SETTINGS -->
        <div v-if="activeTab === 'editor'" class="ov-settings-group">
          <div class="ov-setting-row">
            <div class="ov-setting-copy"><b>{{ bi('源码字体', 'Editor font') }}</b></div>
            <div class="ov-setting-control">
              <UiSelect
v-model="settings.editorFont" variant="compact"
                :options="[{ value: 'default', label: bi('默认等宽字体', 'Default monospace') }, { value: 'consolas', label: 'Consolas' }, { value: 'courier', label: 'Courier New' }]"
                :aria-label="bi('源码字体', 'Editor font')" />
            </div>
          </div>
          <div class="ov-setting-row">
            <div class="ov-setting-copy"><b>{{ bi('新建论文默认模板', 'Default paper template') }}</b></div>
            <div class="ov-setting-control">
              <UiSelect
v-model="settings.defaultTemplate" variant="compact"
                :options="[{ value: 'aa', label: 'A&A' }, { value: 'zh_astro', label: bi('中文天文论文', 'Chinese astronomy') }]"
                :aria-label="bi('新建论文默认模板', 'Default paper template')" />
            </div>
          </div>
          <div class="ov-setting-row">
            <div class="ov-setting-copy"><b>{{ bi('浏览器拼写检查', 'Browser spell check') }}</b></div>
            <button
type="button" role="switch" class="ov-switch" :aria-label="bi('浏览器拼写检查', 'Browser spell check')"
              :aria-checked="settings.spellcheck" @click="settings.spellcheck = !settings.spellcheck">
              <span class="ov-switch-thumb" />
            </button>
          </div>
          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('自动软换行', 'Word wrap') }}</b>
              <span>{{ bi('长段落 LaTeX 正文按窗口宽度自动折行显示，减少横向滚动。', 'Wrap long LaTeX paragraphs to fit editor width.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.wordWrap"
              @click="settings.wordWrap = !settings.wordWrap"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div v-for="key in editorSwitches" :key="key" class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ key === 'synctex' ? bi('PDF 双向定位','SyncTeX navigation') : key === 'citeCompletion' ? bi('Tab 补全引用键','Tab to complete citations') : bi('Tab 补全 LaTeX 命令','Tab to complete LaTeX commands') }}</b>
            </div>
            <button type="button" role="switch" class="ov-switch" :aria-label="key" :aria-checked="settings[key]" @click="settings[key] = !settings[key]">
              <span class="ov-switch-thumb" />
            </button>
          </div>
          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('自动补全括号与公式定界符', 'Auto-close brackets & math delimiters') }}</b>
              <span>{{ bi('键入 {、[、( 或 $ 时自动配对闭合符号，提升公式与命令录入效率。', 'Automatically pair {}, [], (), and $ while typing.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.autoCloseBrackets"
              @click="settings.autoCloseBrackets = !settings.autoCloseBrackets"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('显示源码行号', 'Show line numbers') }}</b>
              <span>{{ bi('在编辑器左侧展示等宽行号，便于对照编译报错与批注行号。', 'Display tabular line numbers alongside source lines.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.showLineNumbers"
              @click="settings.showLineNumbers = !settings.showLineNumbers"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('高亮当前编辑行', 'Highlight active line') }}</b>
              <span>{{ bi('以柔和底色标记光标所在行，便于在密集公式中快速定位。', 'Tint the current cursor line for faster visual tracking.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.highlightActiveLine"
              @click="settings.highlightActiveLine = !settings.highlightActiveLine"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('行内编译诊断标记', 'Inline compile diagnostics') }}</b>
              <span>{{ bi('在行号槽显示错误圆点与告警三角，并淡色标记报错源码行。', 'Show error/warning gutter markers and highlight failing lines.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.showDiagnostics"
              @click="settings.showDiagnostics = !settings.showDiagnostics"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('静默实心光标', 'Non-blinking cursor') }}</b>
              <span>{{ bi('关闭光标周期性闪烁动画，减少长时间写作的视觉干扰。', 'Keep the text cursor solid to reduce visual distraction.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.nonBlinkingCursor"
              @click="settings.nonBlinkingCursor = !settings.nonBlinkingCursor"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('源码字号', 'Editor font size') }}</b>
              <span>{{ bi('独立调节 LaTeX 源码区字号，不影响全站其他界面缩放。', 'Adjust code font size independently from global UI scale.') }}</span>
            </div>
            <div class="ov-setting-control">
              <UiSelect
                v-model="settings.fontSize"
                :options="fontSizeOptions"
                variant="compact"
                :aria-label="bi('选择源码字号', 'Select editor font size')"
              />
            </div>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('源码行高', 'Line height') }}</b>
              <span>{{ bi('调整公式、注释与中文段落的行间距舒适度。', 'Adjust vertical spacing between LaTeX source lines.') }}</span>
            </div>
            <div class="ov-setting-control">
              <UiSelect
                v-model="settings.lineHeight"
                :options="lineHeightOptions"
                variant="compact"
                :aria-label="bi('选择源码行高', 'Select editor line height')"
              />
            </div>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('制表符缩进宽度', 'Tab width') }}</b>
              <span>{{ bi('按 Tab 键缩进 LaTeX 环境与表格时使用的空格宽度。', 'Spaces per indentation level when pressing Tab.') }}</span>
            </div>
            <div class="ov-setting-control">
              <UiSelect
                v-model="settings.tabSize"
                :options="tabSizeOptions"
                variant="compact"
                :aria-label="bi('选择缩进宽度', 'Select tab size')"
              />
            </div>
          </div>
        </div>

        <!-- 2. COMPILER & BUILD SETTINGS -->
        <div v-else-if="activeTab === 'compiler'" class="ov-settings-group">
          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('停止输入后自动编译', 'Compile after typing stops') }}</b>
              <span>{{ bi('仅在本地编辑已同步后运行。', 'Runs once your edits have synced.') }}</span>
            </div>
            <div class="ov-setting-control">
              <UiSelect
v-model="settings.compileDelay" variant="compact"
                :options="[0, 5, 15, 30, 60].map(value => ({ value, label: value ? value + bi(' 秒', ' s') : bi('关闭', 'Off') }))"
                :aria-label="bi('自动编译延迟', 'Auto-compile delay')" />
            </div>
          </div>
          <div class="ov-setting-row">
            <div class="ov-setting-copy">
<b>{{ bi('定时保存版本快照','Version snapshots') }}</b>
              <span>{{ bi('有本地修改且已同步时，写入共享版本历史。','Save synced edits to shared version history.') }}</span>
            </div>
            <div class="ov-setting-control">
              <UiSelect
v-model="settings.snapshotMinutes" variant="compact" :aria-label="bi('快照间隔','Snapshot interval')"
                :options="[0,5,15,30,60].map(value => ({ value, label: value ? value + bi(' 分钟',' min') : bi('关闭','Off') }))" />
            </div>
          </div>
          <div class="ov-setting-row">
            <div class="ov-setting-copy"><b>{{ bi('PDF 默认缩放', 'Default PDF zoom') }}</b></div>
            <div class="ov-setting-control">
              <UiSelect
v-model="settings.pdfZoom" variant="compact"
                :options="[75, 90, 100, 125, 150].map(value => ({ value, label: value + '%' }))"
                :aria-label="bi('PDF 默认缩放', 'Default PDF zoom')" />
            </div>
          </div>
          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('主编译入口文档 (.tex)', 'Main compile document (.tex)') }}</b>
              <span>
                {{
                  canEditProject
                    ? bi('点击「编译 PDF」时以此文件作为 XeLaTeX 根入口，修改后实时同步全员。', 'Root .tex entry compiled by XeLaTeX; changes sync to all collaborators.')
                    : bi('当前角色为只读审阅，仅所有者与共同编辑者可调整主入口。', 'Read-only reviewer role; only owners and co-editors can change the main document.')
                }}
              </span>
            </div>
            <div class="ov-setting-control">
              <UiSelect
                v-if="canEditProject && mainFileOptions.length"
                :model-value="mainFile"
                :options="mainFileOptions"
                variant="compact"
                :aria-label="bi('选择主编译入口文件', 'Select main .tex document')"
                @update:model-value="onSelectMainFile"
              />
              <span v-else class="ui-pill ui-pill-mono">{{ mainFile }}</span>
            </div>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <div class="compiler-heading">
                <b>{{ bi('编译引擎与安全沙箱', 'Compiler engine & sandbox') }}</b>
                <div
                  role="status"
                  class="ui-pill compiler-status"
                  :class="compilerReady ? 'ui-pill-success' : 'ui-pill-warning'"
                >
                  <span class="ui-dot" aria-hidden="true" />
                  {{ compilerReady ? bi('XeLaTeX 就绪', 'XeLaTeX ready') : bi('容器离线', 'Container offline') }}
                </div>
              </div>
              <span>{{ bi('在离线只读容器中运行 XeLaTeX 和 BibTeX。禁用外部命令，内置中文与 A&A 宏包。', 'Runs XeLaTeX and BibTeX in an offline, read-only container. Shell commands are disabled; CJK and A&A packages are included.') }}</span>
            </div>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('编译报错时自动展开诊断面板', 'Auto-open diagnostics on failure') }}</b>
              <span>{{ bi('当 XeLaTeX 编译失败或超时时自动切换至报错定位列表。', 'Automatically switch to error diagnostics when compilation fails.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.autoOpenLogsOnError"
              @click="settings.autoOpenLogsOnError = !settings.autoOpenLogsOnError"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div class="ov-shortcuts-box">
            <span class="ov-shortcuts-title">{{ bi('常用快捷键', 'Keyboard Shortcuts') }}</span>
            <div class="ov-shortcut-item">
              <span>{{ bi('固化源码并编译 PDF', 'Compile PDF') }}</span>
              <kbd>Ctrl / ⌘ + Enter</kbd>
            </div>
            <div class="ov-shortcut-item">
              <span>{{ bi('创建里程碑版本快照', 'Save Version Snapshot') }}</span>
              <kbd>Ctrl / ⌘ + S</kbd>
            </div>
            <div class="ov-shortcut-item">
              <span>{{ bi('当前文件内搜索与替换', 'Find & Replace in File') }}</span>
              <kbd>Ctrl / ⌘ + F</kbd>
            </div>
          </div>
        </div>

        <!-- 3. WORKSPACE & COLLABORATION SETTINGS -->
        <div v-else-if="activeTab === 'workspace'" class="ov-settings-group">
          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('左侧显示实时文档大纲', 'Show live file outline') }}</b>
              <span>{{ bi('在左侧文件树下方实时解析 \\section 章节结构以便快速跳转。', 'Parse \\section headings below the file tree for quick navigation.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.showOutline"
              @click="settings.showOutline = !settings.showOutline"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('显示 LaTeX 快捷排版工具栏', 'Show LaTeX formatting toolbar') }}</b>
              <span>{{ bi('关闭后可获得更宽敞的无干扰源码编辑视野。', 'Hide the formatting toolbar above the editor for distraction-free writing.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.showFormatToolbar"
              @click="settings.showFormatToolbar = !settings.showFormatToolbar"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('显示协作者实时光标与选区', 'Show collaborator cursors') }}</b>
              <span>{{ bi('多人同时编辑同一文件时在正文中显示其他成员的彩色光标旗标。', 'Display colored live carets and selections from peers editing the same file.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.showRemoteCursors"
              @click="settings.showRemoteCursors = !settings.showRemoteCursors"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('正文高亮显示批注与修改建议', 'Highlight review comments & suggestions') }}</b>
              <span>{{ bi('在源码中以柔和下划线标出待处理批注段落，点击可定位右侧讨论。', 'Underline passages with open comments or rewrite suggestions in the editor.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.showReviewMarks"
              @click="settings.showReviewMarks = !settings.showReviewMarks"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>
        </div>

        <!-- 4. AI ASSISTANT SETTINGS -->
        <div v-else class="ov-settings-group">
          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('写作助手对话模型', 'Assistant model') }}</b>
              <span>{{ bi('从系统已配置的大模型中自由切换；切换后自动衔接当前论文全部对话记录。', 'Switch among configured models at any time while keeping the full paper conversation intact.') }}</span>
            </div>
            <div class="ov-setting-control is-wide">
              <UiSelect
                v-if="modelsStore.configured && modelsStore.options.length"
                v-model="selectedAiModelValue"
                :options="aiModelOptions"
                variant="compact"
                :aria-label="bi('选择论文 AI 助手模型', 'Select Paper AI model')"
              />
              <span v-else class="ui-pill ui-pill-warning">
                {{ modelsStore.loading ? bi('读取模型中…', 'Loading…') : bi('未配置模型', 'Not configured') }}
              </span>
            </div>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('回复语言与表达风格', 'Response language & tone') }}</b>
              <span>{{ bi('控制 AI 讲解、修改说明与学术润色时的语言倾向。', 'Choose the preferred explanation language and academic writing tone.') }}</span>
            </div>
            <div class="ov-setting-control is-wide">
              <UiSelect
                v-model="settings.aiLanguage"
                :options="aiLanguageOptions"
                variant="compact"
                :aria-label="bi('选择 AI 回复语言', 'Select AI language preference')"
              />
            </div>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('修改卡片默认交互倾向', 'Preferred edit workflow') }}</b>
              <span>{{ bi('多人协同建议优先生成可审核的改写建议；个人起稿可直接应用到源码。', 'Prefer reviewable suggestions for teams or direct source edits for solo drafting.') }}</span>
            </div>
            <div class="ov-setting-control is-wide">
              <UiSelect
                v-model="settings.aiEditPreference"
                :options="aiEditPrefOptions"
                variant="compact"
                :aria-label="bi('选择 AI 修改工作流偏好', 'Select AI edit workflow preference')"
              />
            </div>
          </div>

          <div class="ov-setting-row">
            <div class="ov-setting-copy">
              <b>{{ bi('允许联网核查 NASA ADS 与 SIMBAD', 'Allow live ADS & SIMBAD verification') }}</b>
              <span>{{ bi('开启后，AI 可实时检索真实文献生成 BibTeX 并核对论文中天体坐标与类型。', 'Let the assistant query real NASA ADS citations and SIMBAD targets while editing.') }}</span>
            </div>
            <button
              type="button"
              role="switch"
              class="ov-switch"
              :aria-checked="settings.aiAllowExternalSearch"
              @click="settings.aiAllowExternalSearch = !settings.aiAllowExternalSearch"
            >
              <span class="ov-switch-thumb" />
            </button>
          </div>
        </div>
      </div>
    </div>

    <div class="dialog-actions ov-settings-footer">
      <button type="button" class="button-primary" @click="close">
        {{ bi('完成', 'Done') }}
      </button>
    </div>
  </dialog>
</template>

<style scoped>
.compiler-heading {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 10px;
}

.compiler-status {
  flex: 0 0 auto;
  white-space: nowrap;
  font-weight: 600;
}
</style>
