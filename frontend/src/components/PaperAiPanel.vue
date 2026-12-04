<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  papersApi,
  type PaperAiAction,
  type PaperAiMessage,
  type PaperAiSelectionContext,
  type PaperAiToolTrace,
  type PaperRole,
} from '../api/papers'
import { useI18n } from '../stores/locale'
import { useModels } from '../stores/models'
import { usePaperSettings } from '../stores/paperSettings'
import MarkdownAnswer from './MarkdownAnswer'

const props = defineProps<{
  paperId: string
  myRole: PaperRole
  activeFilePath: string
  getActiveFileText: () => string | null
  hasCompileIssues: boolean
}>()

const emit = defineEmits<{
  close: []
  'open-settings': [tab: 'ai']
  'apply-action': [payload: { action: PaperAiAction; mode: 'direct' | 'review' | 'bibtex' | 'comment' }]
  'jump-file-line': [payload: { filePath: string; line: number }]
  error: [message: string]
  toast: [message: string]
}>()

const { bi, intlLocale } = useI18n()
const modelsStore = useModels()
const { settings: paperSettings } = usePaperSettings()

const toolLabels: Record<string, [string, string]> = {
  read_paper_file: ['读取论文文件', 'Reading manuscript file'],
  search_paper_files: ['检索论文文件', 'Searching manuscript files'],
  get_paper_activity_history: ['查询协作记录', 'Reading collaboration history'],
  diff_paper_versions: ['对比论文版本', 'Comparing manuscript versions'],
  get_paper_reviews: ['查询审阅记录', 'Reading review threads'],
  get_compile_diagnostics: ['读取编译诊断', 'Reading build diagnostics'],
  audit_paper_manuscript: ['执行投稿前体检', 'Checking manuscript before submission'],
  search_ads_for_paper: ['检索 NASA ADS 文献', 'Searching NASA ADS literature'],
  query_simbad_for_paper: ['查询 SIMBAD 天体', 'Querying SIMBAD'],
  propose_paper_edit: ['生成修改建议', 'Preparing an edit suggestion'],
}

function toolLabel(tool: string) {
  const label = toolLabels[tool]
  return label ? bi(...label) : bi('调用论文工具', 'Using a paper tool')
}

const canWrite = computed(() => props.myRole === 'owner' || props.myRole === 'editor')

const messages = ref<PaperAiMessage[]>([])
const loadingThread = ref(false)
const streaming = ref(false)
const statusLabel = ref('')
const streamingText = ref('')
const streamingTraces = ref<PaperAiToolTrace[]>([])
const streamingActions = ref<PaperAiAction[]>([])
const pendingUserText = ref('')
const pendingUserSelection = ref<PaperAiSelectionContext | null>(null)

const draft = ref('')
const attachedSelection = ref<PaperAiSelectionContext | null>(null)
const applyingActionId = ref('')
const expandedTraces = ref<Record<string, boolean>>({})
const scrollHost = ref<HTMLElement | null>(null)
const inputRef = ref<HTMLTextAreaElement | null>(null)
let abortController: AbortController | null = null

const effectiveModelId = computed(() => {
  if (paperSettings.aiModelId && modelsStore.options.some(m => m.id === paperSettings.aiModelId)) {
    return paperSettings.aiModelId
  }
  return modelsStore.defaultModel || ''
})

const effectiveModelLabel = computed(() => {
  if (effectiveModelId.value) return modelsStore.labelFor(effectiveModelId.value)
  if (modelsStore.loading) return bi('读取模型…', 'Loading…')
  return bi('默认模型', 'Default Model')
})

const quickPrompts = computed(() => {
  const list = [
    {
      label: bi('这篇论文写了什么？', 'Summarize this paper'),
      prompt: bi(
        '请通读本篇论文源码，简明概括它的研究问题、数据与方法、已有图表及当前撰写进度。',
        'Please read the manuscript and summarize its research goal, data & methods, figures/tables, and current progress.',
      ),
    },
    {
      label: bi('谁在什么时候修改了论文？', 'Who edited what & when?'),
      prompt: bi(
        '请查询这篇论文的协作修改历史与版本差异，按时间线告诉我谁在什么时候对哪些文件做了哪些修改。',
        'Check the paper activity history and recent version diffs, and tell me chronologically who modified which files and when.',
      ),
    },
    {
      label: bi('投稿前体检（引文/标签/插图）', 'Pre-submission audit'),
      prompt: bi(
        '请对整篇论文做一次投稿前确定性体检，列出未定义引文、未用 BibTeX、断链标签、缺失插图、残留占位符与结构建议。',
        'Run a pre-submission audit across the manuscript and list undefined citations, unused BibTeX keys, broken refs, missing figures, and placeholders.',
      ),
    },
    {
      label: bi('起草给导师的修改说明', 'Draft revision summary'),
      prompt: bi(
        '请根据最近的版本变更和已处理的审阅意见，帮我起草一份清晰简洁的修改说明（便于发给导师或合作者）。',
        'Based on recent version changes and review threads, draft a concise revision summary I can share with my advisor or co-authors.',
      ),
    },
  ]
  if (props.hasCompileIssues) {
    list.unshift({
      label: bi('诊断并修复最新编译问题', 'Fix latest compile errors'),
      prompt: bi(
        '请查看最新一次 XeLaTeX 编译诊断日志和对应源码行，解释报错原因，并生成一键修复修改卡片。',
        'Inspect the latest XeLaTeX compile diagnostics and source lines, explain the root cause, and propose a one-click fix card.',
      ),
    })
  }
  return list
})

const selectionIntents = computed(() => [
  {
    label: bi('润色为期刊学术表达', 'Polish academic tone'),
    prompt: bi(
      '请将选中的段落润色为更符合天文期刊（A&A / ApJ）规范的学术表达，保留全部物理符号、公式与引文键，并生成改写建议卡片。',
      'Polish the selected passage into crisp astronomy journal prose while preserving all formulas, units, and citation keys, and emit a rewrite card.',
    ),
  },
  {
    label: bi('检查公式、单位与表述', 'Check math & units'),
    prompt: bi(
      '请检查选中段落中的 LaTeX 语法、天文学物理单位规范与科学表述是否严谨，如有问题请给出修改卡片。',
      'Check the selected passage for LaTeX syntax, astronomy unit conventions, and scientific clarity, and propose fixes if needed.',
    ),
  },
  {
    label: bi('中译英学术 LaTeX', 'Translate to English'),
    prompt: bi(
      '请将选中的内容改写为地道、简洁的天文学术英文 LaTeX，并生成改写建议卡片。',
      'Translate/adapt the selected passage into concise, publication-grade English astronomy LaTeX and emit a rewrite card.',
    ),
  },
])

function scrollToBottom(smooth = false) {
  void nextTick(() => {
    const el = scrollHost.value
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
  })
}

async function loadThread() {
  if (!props.paperId) return
  loadingThread.value = true
  try {
    const res = await papersApi.getAiThread(props.paperId)
    messages.value = res.messages || []
    scrollToBottom(false)
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('读取论文 AI 对话历史失败。', 'Failed to load AI thread.'))
  } finally {
    loadingThread.value = false
  }
}

async function clearThread() {
  if (streaming.value) stopStreaming()
  if (!messages.value.length) return
  try {
    await papersApi.clearAiThread(props.paperId)
    messages.value = []
    emit('toast', bi('已清空论文 AI 对话，开始新会话。', 'Cleared paper AI conversation.'))
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('清空对话失败。', 'Failed to clear conversation.'))
  }
}

function stopStreaming() {
  if (abortController) {
    abortController.abort()
    abortController = null
  }
}

async function sendPrompt(customPrompt?: string, customSelection?: PaperAiSelectionContext | null) {
  const text = (customPrompt ?? draft.value).trim()
  if (!text || streaming.value) return
  const selection = customSelection !== undefined ? customSelection : attachedSelection.value

  if (customPrompt === undefined) draft.value = ''
  attachedSelection.value = null

  streaming.value = true
  statusLabel.value = bi(`正在连接 ${effectiveModelLabel.value}…`, `Connecting to ${effectiveModelLabel.value}…`)
  streamingText.value = ''
  streamingTraces.value = []
  streamingActions.value = []
  pendingUserText.value = text
  pendingUserSelection.value = selection
  scrollToBottom(true)

  abortController = new AbortController()
  try {
    const liveContent = props.getActiveFileText()
    const result = await papersApi.streamAiTurn(
      props.paperId,
      {
        message: text,
        model: effectiveModelId.value || null,
        active_file_path: props.activeFilePath || null,
        active_file_content: liveContent,
        selection: selection || null,
        language_pref: paperSettings.aiLanguage,
        allow_external_search: paperSettings.aiAllowExternalSearch,
        edit_preference: paperSettings.aiEditPreference,
      },
      {
        signal: abortController.signal,
        onStatus: st => {
          statusLabel.value = st.tool
            ? toolLabel(st.tool)
            : st.phase === 'thinking'
              ? bi('正在生成回复…', 'Generating a response…')
              : bi('正在处理…', 'Working…')
        },
        onToolTrace: trace => {
          streamingTraces.value = [...streamingTraces.value, trace]
          scrollToBottom(false)
        },
        onAction: action => {
          streamingActions.value = [...streamingActions.value, action]
          scrollToBottom(false)
        },
        onDelta: chunk => {
          streamingText.value += chunk
          scrollToBottom(false)
        },
        onReset: () => {
          streamingText.value = ''
        },
      },
    )
    messages.value = result.thread.messages
    scrollToBottom(true)
  } catch (err) {
    const msg = err instanceof Error ? err.message : bi('论文 AI 助手未能完成回复。', 'AI request failed.')
    if (!msg.includes('已取消')) {
      emit('error', msg)
    }
  } finally {
    abortController = null
    streaming.value = false
    statusLabel.value = ''
    streamingText.value = ''
    streamingTraces.value = []
    streamingActions.value = []
    pendingUserText.value = ''
    pendingUserSelection.value = null
  }
}

function attachSelection(sel: PaperAiSelectionContext) {
  attachedSelection.value = sel
  void nextTick(() => {
    inputRef.value?.focus()
  })
}

function onComposerKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    void sendPrompt()
  }
}

async function copySnippet(text: string) {
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    emit('toast', bi('已复制到剪贴板。', 'Copied to clipboard.'))
  } catch {
    emit('error', bi('浏览器阻止了剪贴板复制。', 'Clipboard copy was blocked.'))
  }
}

function actionPayloadText(act: PaperAiAction): string {
  if (act.kind === 'rewrite_suggestion') return act.suggested_text
  if (act.kind === 'append_bibtex') return act.bibtex_entries
  if (act.kind === 'create_review_comment') return act.comment_body
  return act.snippet
}

function actionKindBadge(kind: PaperAiAction['kind']): string {
  if (kind === 'rewrite_suggestion') return bi('改写建议', 'Rewrite')
  if (kind === 'append_bibtex') return 'BibTeX'
  if (kind === 'create_review_comment') return bi('审阅批注', 'Review Note')
  return bi('LaTeX 片段', 'LaTeX Snippet')
}

function triggerAction(act: PaperAiAction, mode: 'direct' | 'review' | 'bibtex' | 'comment') {
  applyingActionId.value = act.id
  emit('apply-action', { action: act, mode })
}

function markActionApplied(actionId: string, appliedMode: string) {
  applyingActionId.value = ''
  for (const m of messages.value) {
    for (const a of m.actions) {
      if (a.id === actionId) {
        a.applied = true
        a.applied_mode = appliedMode
      }
    }
  }
}

function finishActionBusy() {
  applyingActionId.value = ''
}

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString(intlLocale.value, { hour: '2-digit', minute: '2-digit' })
  } catch {
    return ''
  }
}

watch(
  () => props.paperId,
  () => {
    stopStreaming()
    attachedSelection.value = null
    void loadThread()
  },
  { immediate: true },
)

onMounted(() => {
  if (!modelsStore.loaded && !modelsStore.loading) {
    void modelsStore.load()
  }
})

onBeforeUnmount(() => {
  stopStreaming()
})

defineExpose({
  sendPrompt,
  attachSelection,
  markActionApplied,
  finishActionBusy,
})
</script>

<template>
  <div class="ov-ai-panel">
    <!-- Aligned 36px Header (matches File Tree / Tabs / PDF Preview 1:1) -->
    <div class="ov-subpane-head ov-ai-head">
      <div class="ov-ai-head-left">
        <svg class="ov-ai-spark" viewBox="0 0 24 24" aria-hidden="true">
          <path d="m12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9Z" />
          <path d="M19 16v4M17 18h4" />
        </svg>
        <b>{{ bi('AI 助手', 'AI Copilot') }}</b>
        <button
          type="button"
          class="ov-ai-model-chip"
          :title="bi('点击前往论文设置切换模型（自动继承上下文）', 'Click to switch model in Paper Settings (keeps context)')"
          @click="emit('open-settings', 'ai')"
        >
          <span>{{ effectiveModelLabel }}</span>
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>
        </button>
      </div>
      <div class="ov-ai-head-right">
        <button
          v-if="messages.length"
          type="button"
          class="ov-tiny-icon-btn"
          :disabled="streaming"
          :title="bi('清空并开始新对话', 'Clear conversation')"
          @click="clearThread"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6" /></svg>
        </button>
        <button
          type="button"
          class="ov-tiny-icon-btn"
          :title="bi('关闭 AI 助手', 'Close AI panel')"
          @click="emit('close')"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>
    </div>

    <!-- Scrollable Messages Stream -->
    <div ref="scrollHost" class="ov-ai-scroll">
      <div v-if="loadingThread" class="ov-ai-empty" role="status">
        <span class="thinking-shimmer-text">{{ bi('正在载入论文对话上下文…', 'Loading paper conversation…') }}</span>
      </div>

      <div v-else-if="!messages.length && !streaming" class="ov-ai-empty">
        <div class="ov-ai-empty-hero">
          <div class="ov-ai-empty-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="m12 3 1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9Z" />
              <path d="M19 16v4M17 18h4" />
            </svg>
          </div>
          <h4>{{ bi('天文论文协作 AI 助手', 'Collaborative Paper Copilot') }}</h4>
          <p>
            {{ bi('实时读取全稿源码、协作者修改记录、审阅批注与编译日志；可润色改写、检索真实 ADS 文献生成 BibTeX，并随时在设置中无缝切换模型。', 'Reads live manuscript files, collaborator edit history, reviews & build logs. Polishes LaTeX, fetches verified ADS BibTeX, and inherits context across model switches.') }}
          </p>
        </div>

        <div class="ov-ai-prompts">
          <button
            v-for="item in quickPrompts"
            :key="item.label"
            type="button"
            class="ov-ai-prompt-chip"
            @click="sendPrompt(item.prompt)"
          >
            <span>{{ item.label }}</span>
            <span class="ov-ai-prompt-arrow" aria-hidden="true">→</span>
          </button>
        </div>
      </div>

      <div v-else class="ov-ai-messages">
        <article
          v-for="msg in messages"
          :key="msg.id"
          class="ov-ai-msg"
          :class="`is-${msg.role}`"
        >
          <div v-if="msg.role === 'user'" class="ov-ai-user-bubble">
            <div v-if="msg.selection" class="ov-ai-sel-tag mono">
              {{ msg.selection.file_path }} · L{{ msg.selection.start_line }}–L{{ msg.selection.end_line }}
            </div>
            <p class="ov-ai-user-text">{{ msg.content }}</p>
          </div>

          <div v-else class="ov-ai-assistant-block">
            <div class="ov-ai-msg-meta">
              <span class="ov-ai-role-tag">✦ {{ msg.model_label || bi('AI 助手', 'AI') }}</span>
              <span class="ov-ai-time">{{ formatTime(msg.created_at) }}</span>
              <span
                v-if="msg.model_usage?.total_tokens"
                class="ov-ai-time mono"
                :title="bi(`输入 ${msg.model_usage.input_tokens ?? 0} / 输出 ${msg.model_usage.output_tokens ?? 0}`, `In ${msg.model_usage.input_tokens ?? 0} / Out ${msg.model_usage.output_tokens ?? 0}`)"
              >
                {{ msg.model_usage.total_tokens.toLocaleString(intlLocale) }} tok
              </span>
              <button
                v-if="msg.tool_traces.length"
                type="button"
                class="ov-ai-trace-toggle"
                @click="expandedTraces[msg.id] = !expandedTraces[msg.id]"
              >
                {{ bi(`已查验 ${msg.tool_traces.length} 项数据`, `${msg.tool_traces.length} checks`) }}
                <span>{{ expandedTraces[msg.id] ? '▴' : '▾' }}</span>
              </button>
            </div>

            <ul v-if="msg.tool_traces.length && expandedTraces[msg.id]" class="ov-ai-trace-list">
              <li v-for="(tr, idx) in msg.tool_traces" :key="`${msg.id}-tr-${idx}`" :class="`is-${tr.status}`">
                <b>{{ toolLabel(tr.tool) }}</b>
                <span>{{ tr.summary }}</span>
              </li>
            </ul>

            <MarkdownAnswer v-if="msg.content" class="ov-ai-markdown" :text="msg.content" />

            <!-- One-click Executable Action Cards -->
            <div v-if="msg.actions.length" class="ov-ai-actions-stack">
              <div
                v-for="act in msg.actions"
                :key="act.id"
                class="ov-ai-action-card"
                :class="{ 'is-applied': act.applied }"
              >
                <div class="ov-ai-action-head">
                  <div class="ov-ai-action-title-row">
                    <span class="ui-pill ui-pill-accent">{{ actionKindBadge(act.kind) }}</span>
                    <b>{{ act.title }}</b>
                  </div>
                  <button
                    type="button"
                    class="ov-ai-file-ref mono"
                    :disabled="!act.start_line"
                    @click="act.start_line && emit('jump-file-line', { filePath: act.file_path, line: act.start_line })"
                  >
                    {{ act.file_path }}<template v-if="act.start_line">:L{{ act.start_line }}</template>
                  </button>
                </div>

                <p v-if="act.rationale" class="ov-ai-action-rationale">{{ act.rationale }}</p>

                <div v-if="act.kind === 'rewrite_suggestion' && act.quote_text" class="ov-ai-code-diff">
                  <div class="ov-ai-diff-block is-old">
                    <span class="ov-ai-diff-label">{{ bi('原文', 'Original') }}</span>
                    <pre class="mono">{{ act.quote_text }}</pre>
                  </div>
                  <div class="ov-ai-diff-block is-new">
                    <span class="ov-ai-diff-label">{{ bi('建议改写', 'Proposed') }}</span>
                    <pre class="mono">{{ act.suggested_text }}</pre>
                  </div>
                </div>
                <pre v-else-if="actionPayloadText(act)" class="ov-ai-code-preview mono">{{ actionPayloadText(act) }}</pre>

                <div class="ov-ai-action-btns">
                  <span v-if="act.applied" class="ui-pill ui-pill-success">
                    ✓ {{ bi('已同步应用', 'Applied') }}
                  </span>
                  <template v-else>
                    <button
                      v-if="canWrite && (act.kind === 'rewrite_suggestion' || act.kind === 'insert_snippet')"
                      type="button"
                      class="ov-btn-emerald is-sm"
                      :disabled="applyingActionId === act.id"
                      @click="triggerAction(act, 'direct')"
                    >
                      {{ applyingActionId === act.id ? bi('应用中…', 'Applying…') : act.kind === 'rewrite_suggestion' ? bi('直接应用到源码', 'Apply to Source') : bi('插入到文件', 'Insert into File') }}
                    </button>
                    <button
                      v-if="act.kind === 'rewrite_suggestion' || act.kind === 'insert_snippet'"
                      type="button"
                      class="paper-mini-btn"
                      :disabled="applyingActionId === act.id"
                      @click="triggerAction(act, 'review')"
                    >
                      {{ bi('发为审阅建议', 'Post as Suggestion') }}
                    </button>
                    <button
                      v-if="canWrite && act.kind === 'append_bibtex'"
                      type="button"
                      class="ov-btn-emerald is-sm"
                      :disabled="applyingActionId === act.id"
                      @click="triggerAction(act, 'bibtex')"
                    >
                      {{ applyingActionId === act.id ? bi('写入中…', 'Appending…') : bi('去重写入 .bib', 'Append to .bib') }}
                    </button>
                    <button
                      v-if="act.kind === 'create_review_comment'"
                      type="button"
                      class="ov-btn-emerald is-sm"
                      :disabled="applyingActionId === act.id"
                      @click="triggerAction(act, 'comment')"
                    >
                      {{ bi('发送至审阅列表', 'Post Review Note') }}
                    </button>
                  </template>
                  <button
                    v-if="actionPayloadText(act)"
                    type="button"
                    class="paper-ghost-btn"
                    @click="copySnippet(actionPayloadText(act))"
                  >
                    {{ bi('复制', 'Copy') }}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </article>

        <!-- Live Streaming Turn -->
        <template v-if="streaming">
          <article class="ov-ai-msg is-user">
            <div class="ov-ai-user-bubble">
              <div v-if="pendingUserSelection" class="ov-ai-sel-tag mono">
                {{ pendingUserSelection.file_path }} · L{{ pendingUserSelection.start_line }}–L{{ pendingUserSelection.end_line }}
              </div>
              <p class="ov-ai-user-text">{{ pendingUserText }}</p>
            </div>
          </article>

          <article class="ov-ai-msg is-assistant">
            <div class="ov-ai-assistant-block">
              <div class="ov-ai-msg-meta">
                <span class="ov-ai-role-tag">✦ {{ effectiveModelLabel }}</span>
                <span class="thinking-shimmer-text ov-ai-status-text">{{ statusLabel }}</span>
              </div>

              <ul v-if="streamingTraces.length" class="ov-ai-trace-list">
                <li v-for="(tr, idx) in streamingTraces" :key="`stream-tr-${idx}`" :class="`is-${tr.status}`">
                  <b>{{ toolLabel(tr.tool) }}</b>
                  <span>{{ tr.summary }}</span>
                </li>
              </ul>

              <MarkdownAnswer v-if="streamingText" class="ov-ai-markdown" :text="streamingText" />

              <div v-if="streamingActions.length" class="ov-ai-actions-stack">
                <div v-for="act in streamingActions" :key="act.id" class="ov-ai-action-card">
                  <div class="ov-ai-action-head">
                    <div class="ov-ai-action-title-row">
                      <span class="ui-pill ui-pill-accent">{{ actionKindBadge(act.kind) }}</span>
                      <b>{{ act.title }}</b>
                    </div>
                    <span class="ov-ai-file-ref mono">{{ act.file_path }}</span>
                  </div>
                </div>
              </div>
            </div>
          </article>
        </template>
      </div>
    </div>

    <!-- Bottom Composer -->
    <div class="ov-ai-composer-wrap">
      <div v-if="attachedSelection" class="ov-ai-selection-box">
        <div class="ov-ai-selection-head">
          <span class="mono">
            {{ attachedSelection.file_path }} · L{{ attachedSelection.start_line }}–L{{ attachedSelection.end_line }}
            ({{ attachedSelection.quote_text.length }} {{ bi('字', 'chars') }})
          </span>
          <button
            type="button"
            class="ov-tiny-icon-btn"
            :title="bi('移除选中片段', 'Remove selection')"
            @click="attachedSelection = null"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
          </button>
        </div>
        <div class="ov-ai-selection-intents">
          <button
            v-for="intent in selectionIntents"
            :key="intent.label"
            type="button"
            class="ov-ai-intent-pill"
            :disabled="streaming"
            @click="sendPrompt(intent.prompt, attachedSelection)"
          >
            {{ intent.label }}
          </button>
        </div>
      </div>

      <div class="ov-ai-composer">
        <textarea
          ref="inputRef"
          v-model="draft"
          rows="2"
          :disabled="streaming"
          :placeholder="bi('询问论文内容、修改历史、润色选区、排查报错或检索 ADS 文献…', 'Ask about the paper, edit history, LaTeX polish, build errors, or ADS citations…')"
          @keydown="onComposerKeydown"
        />
        <div class="ov-ai-composer-bar">
          <span class="ov-ai-composer-hint">
            {{ bi('Enter 发送 · Shift+Enter 换行', 'Enter to send · Shift+Enter newline') }}
          </span>
          <button
            v-if="streaming"
            type="button"
            class="paper-mini-btn"
            @click="stopStreaming"
          >
            {{ bi('停止', 'Stop') }}
          </button>
          <button
            v-else
            type="button"
            class="ov-btn-emerald is-sm"
            :disabled="!draft.trim()"
            @click="sendPrompt()"
          >
            {{ bi('发送', 'Send') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
