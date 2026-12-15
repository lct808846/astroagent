<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  sandboxApi,
  type SandboxCapabilitiesResponse,
  type SandboxExecuteResponse,
  type SandboxLanguage,
} from '../api/sandbox'
import type { WorkspaceScopeKind } from '../api/workspace'
import { useI18n } from '../stores/locale'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const props = defineProps<{
  scopeKind: WorkspaceScopeKind
  scopeId: string
  initialLanguage?: SandboxLanguage
  initialEntryPath?: string
  initialCode?: string
  handoffNonce?: number
}>()

const { bi } = useI18n()

const capabilities = ref<SandboxCapabilitiesResponse | null>(null)
const runs = ref<SandboxExecuteResponse[]>([])
const activeRun = ref<SandboxExecuteResponse | null>(null)
const language = ref<SandboxLanguage>('python')
const entryPath = ref('scripts/sandbox_run.py')
const code = ref('import numpy as np\nprint("Ready:", np.__version__)\n')
const parentExecId = ref<string | undefined>(undefined)
const logSearch = ref('')
const running = ref(false)
const error = ref('')
const toast = ref('')

const languageOptions = computed<UiSelectOption<SandboxLanguage>[]>(() => [
  { value: 'python', label: 'Python 3 (NumPy / SciPy / Astropy)' },
  { value: 'jupyter', label: 'Jupyter Notebook (.ipynb)' },
  { value: 'r', label: 'R (Rscript)' },
  { value: 'c', label: 'C (gcc -O2)' },
  { value: 'cpp', label: 'C++ (g++ -O2)' },
  { value: 'fortran', label: 'Fortran (gfortran -O2)' },
])

const defaultEntryByLanguage: Record<SandboxLanguage, string> = {
  python: 'scripts/sandbox_run.py',
  jupyter: 'notebooks/sandbox_run.ipynb',
  r: 'scripts/sandbox_run.R',
  c: 'scripts/sandbox_run.c',
  cpp: 'scripts/sandbox_run.cpp',
  fortran: 'scripts/sandbox_run.f90',
}

const filteredStdout = computed(() => filterLog(activeRun.value?.stdout || '', logSearch.value))
const filteredStderr = computed(() => filterLog(activeRun.value?.stderr || '', logSearch.value))

function filterLog(text: string, query: string): string {
  const q = query.trim().toLowerCase()
  if (!q) return text
  return text
    .split('\n')
    .filter(line => line.toLowerCase().includes(q))
    .join('\n')
}

async function loadState() {
  try {
    capabilities.value = await sandboxApi.capabilities()
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('无法获取隔离沙箱环境状态。', 'Failed to read sandbox capabilities.')
  }
  if (!props.scopeId) return
  try {
    const list = await sandboxApi.listRuns(props.scopeKind, props.scopeId)
    runs.value = list
    if (!activeRun.value && list.length) {
      activeRun.value = list[0]!
    }
  } catch {
    runs.value = []
  }
}

function onLanguageChange(next: SandboxLanguage) {
  language.value = next
  entryPath.value = defaultEntryByLanguage[next]
}

async function runCode() {
  if (!props.scopeId || !code.value.trim() || running.value) return
  running.value = true
  error.value = ''
  try {
    const res = await sandboxApi.execute(props.scopeKind, props.scopeId, {
      language: language.value,
      code: code.value,
      entry_path: entryPath.value.trim(),
      save_outputs: true,
      parent_exec_id: parentExecId.value,
    })
    runs.value = [res, ...runs.value.filter(r => r.exec_id !== res.exec_id)]
    activeRun.value = res
    parentExecId.value = undefined
    toast.value = res.exit_code === 0
      ? bi(`沙箱执行完成（退出码 0，${res.wall_ms} ms）`, `Completed (exit 0, ${res.wall_ms} ms)`)
      : bi(`沙箱执行结束（退出码 ${res.exit_code}）`, `Finished with exit code ${res.exit_code}`)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('隔离沙箱执行失败。', 'Sandbox execution failed.')
  } finally {
    running.value = false
  }
}

function editAndRerun(run: SandboxExecuteResponse) {
  language.value = run.language
  parentExecId.value = run.exec_id
  toast.value = bi(`已关联原记录第 ${run.attempt} 次运行，修改后将创建新尝试`, `Linked to attempt #${run.attempt}; rerun will create a new attempt`)
}

async function copyLogs() {
  if (!activeRun.value) return
  const text = [
    `# ${activeRun.value.command} (exit=${activeRun.value.exit_code}, wall=${activeRun.value.wall_ms}ms)`,
    activeRun.value.stdout ? `--- STDOUT ---\n${activeRun.value.stdout}` : '',
    activeRun.value.stderr ? `--- STDERR ---\n${activeRun.value.stderr}` : '',
  ].filter(Boolean).join('\n\n')
  try {
    await navigator.clipboard.writeText(text)
    toast.value = bi('已复制运行日志', 'Logs copied')
  } catch {
    error.value = bi('无法写入剪贴板。', 'Clipboard copy failed.')
  }
}

function downloadLogs() {
  if (!activeRun.value) return
  const text = [
    `Command: ${activeRun.value.command}`,
    `CWD: ${activeRun.value.cwd}`,
    `Exit code: ${activeRun.value.exit_code}`,
    `Wall ms: ${activeRun.value.wall_ms}`,
    `Peak RSS KB: ${activeRun.value.peak_rss_kb}`,
    `Image: ${activeRun.value.image_id}`,
    '',
    '=== STDOUT ===',
    activeRun.value.stdout,
    '',
    '=== STDERR ===',
    activeRun.value.stderr,
  ].join('\n')
  const blob = new Blob([text], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `sandbox-${activeRun.value.exec_id.slice(0, 8)}.log`
  a.click()
  URL.revokeObjectURL(url)
}

watch(
  () => `${props.scopeKind}:${props.scopeId}`,
  () => {
    activeRun.value = null
    parentExecId.value = undefined
    void loadState()
  },
  { immediate: true },
)

watch(
  () => props.handoffNonce,
  () => {
    if (props.initialLanguage) language.value = props.initialLanguage
    if (props.initialEntryPath) entryPath.value = props.initialEntryPath
    if (props.initialCode !== undefined) code.value = props.initialCode
  },
  { immediate: true },
)
</script>

<template>
  <div class="sb-panel">
    <StatusNotice v-model:message="error" />
    <SuccessToast v-model:message="toast" />

    <!-- Environment Capabilities Strip -->
    <section v-if="capabilities" class="sb-caps">
      <div class="sb-cap-list">
        <span
          v-for="env in capabilities.environments"
          :key="env.name"
          class="sb-cap-pill"
          :class="{ ready: env.available }"
          :title="env.available ? `${env.version} (${env.isolation})` : env.reason"
        >
          <i class="sb-dot" aria-hidden="true" />
          <strong>{{ env.name }}</strong>
          <small v-if="env.available && env.version">{{ env.version.split(' ')[0] }}</small>
        </span>
      </div>
    </section>

    <!-- Code Runner -->
    <section class="sb-composer">
      <div class="sb-composer-bar">
        <UiSelect
          :model-value="language"
          :options="languageOptions"
          :aria-label="bi('运行语言', 'Runtime language')"
          @update:model-value="onLanguageChange"
        />
        <input
          v-model="entryPath"
          type="text"
          class="sb-path-input"
          :placeholder="bi('归档路径（可选，如 scripts/run.py）', 'Save script path (optional)')"
        >
        <button
          type="button"
          class="sb-run-btn"
          :disabled="running || !code.trim()"
          @click="runCode"
        >
          {{ running ? bi('无网隔离运行中…', 'Running in Sandbox…') : bi('在隔离沙箱运行', 'Run in Sandbox') }}
        </button>
      </div>
      <textarea
        v-model="code"
        class="sb-code-input"
        rows="7"
        spellcheck="false"
        :placeholder="bi('输入 Python / R / C / C++ / Fortran 脚本或 Jupyter Notebook JSON…', 'Enter Python, R, C, C++, Fortran code or Notebook JSON…')"
      />
    </section>

    <!-- Active Run Terminal Output -->
    <section class="sb-output">
      <p v-if="!activeRun" class="ui-empty-inline">
        {{ bi('尚无隔离沙箱运行记录。上方提交代码后，将在此展示命令、工作目录、退出码、资源占用与可检索日志。', 'No sandbox runs yet. Execute code above to inspect command metadata, logs, and outputs.') }}
      </p>
      <template v-else>
        <header class="sb-run-meta">
          <span class="sb-exit-badge" :class="{ ok: activeRun.exit_code === 0, fail: activeRun.exit_code !== 0 }">
            exit {{ activeRun.exit_code }}
          </span>
          <code class="sb-cmd">{{ activeRun.command }}</code>
          <span class="sb-meta-item">cwd {{ activeRun.cwd }}</span>
          <span class="sb-meta-item">{{ activeRun.wall_ms }} ms</span>
          <span v-if="activeRun.peak_rss_kb" class="sb-meta-item">{{ Math.round(activeRun.peak_rss_kb / 1024) }} MB RSS</span>
          <span class="sb-meta-item">#{{ activeRun.attempt }}</span>
        </header>

        <div class="sb-log-tools">
          <input
            v-model="logSearch"
            type="search"
            class="sb-log-search"
            :placeholder="bi('按关键词过滤日志…', 'Filter stdout / stderr…')"
          >
          <button type="button" class="sb-mini-btn" @click="copyLogs">{{ bi('复制日志', 'Copy') }}</button>
          <button type="button" class="sb-mini-btn" @click="downloadLogs">{{ bi('下载日志', 'Download') }}</button>
          <button type="button" class="sb-mini-btn" @click="editAndRerun(activeRun)">{{ bi('修改并重跑', 'Edit & Rerun') }}</button>
        </div>

        <div class="sb-streams">
          <div class="sb-stream">
            <header>STDOUT</header>
            <pre>{{ filteredStdout || bi('（无标准输出）', '(empty stdout)') }}</pre>
          </div>
          <div v-if="activeRun.stderr" class="sb-stream is-err">
            <header>STDERR</header>
            <pre>{{ filteredStderr || bi('（无匹配错误行）', '(no matching stderr lines)') }}</pre>
          </div>
        </div>

        <div v-if="activeRun.outputs.length" class="sb-artifacts">
          <h4>{{ bi('归档输出文件', 'Archived Outputs') }} ({{ activeRun.outputs.length }})</h4>
          <ul class="sb-artifact-list">
            <li v-for="out in activeRun.outputs" :key="out.path">
              <code>{{ out.path }}</code>
              <small>
                {{ out.size_bytes }} B · SHA {{ out.sha256.slice(0, 10) }}
                <template v-if="out.workspace_version"> · v{{ out.workspace_version }}</template>
              </small>
            </li>
          </ul>
        </div>
      </template>
    </section>

    <!-- Run History -->
    <section v-if="runs.length > 1" class="sb-history">
      <h4>{{ bi('最近执行记录', 'Recent Runs') }} ({{ runs.length }})</h4>
      <div class="sb-history-list">
        <button
          v-for="item in runs"
          :key="item.exec_id"
          type="button"
          class="sb-history-row"
          :class="{ active: activeRun?.exec_id === item.exec_id }"
          @click="activeRun = item"
        >
          <span class="sb-exit-badge" :class="{ ok: item.exit_code === 0, fail: item.exit_code !== 0 }">
            {{ item.exit_code }}
          </span>
          <strong>{{ item.language }} · #{{ item.attempt }}</strong>
          <small>{{ item.wall_ms }} ms · {{ item.outputs.length }} {{ bi('产物', 'files') }}</small>
        </button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.sb-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.sb-cap-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.sb-cap-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 11.5px;
}
.sb-cap-pill.ready {
  color: var(--ink);
  border-color: color-mix(in srgb, var(--accent) 45%, var(--line));
}
.sb-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--muted);
}
.sb-cap-pill.ready .sb-dot {
  background: var(--accent);
}
.sb-composer {
  display: flex;
  flex-direction: column;
  gap: 8px;
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface);
  padding: 10px;
}
.sb-composer-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.sb-path-input {
  flex: 1 1 160px;
  padding: 6px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface-subtle);
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 12px;
}
.sb-run-btn {
  padding: 6px 14px;
  border-radius: var(--radius-control);
  border: 1px solid var(--accent);
  background: var(--accent);
  color: #fff;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}
.sb-run-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.sb-code-input {
  width: 100%;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 12.5px;
  line-height: 1.5;
  resize: vertical;
}
.sb-output {
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface);
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sb-run-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  font-size: 12px;
}
.sb-exit-badge {
  padding: 2px 7px;
  border-radius: 6px;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 650;
}
.sb-exit-badge.ok {
  background: color-mix(in srgb, #16a34a 15%, transparent);
  color: #15803d;
}
.sb-exit-badge.fail {
  background: color-mix(in srgb, #dc2626 15%, transparent);
  color: #b91c1c;
}
.sb-cmd {
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--ink);
  word-break: break-all;
}
.sb-meta-item {
  color: var(--muted);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
}
.sb-log-tools {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.sb-log-search {
  flex: 1 1 160px;
  padding: 5px 9px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--ink);
  font-size: 12px;
}
.sb-mini-btn {
  padding: 5px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface);
  color: var(--ink);
  font-size: 12px;
  cursor: pointer;
}
.sb-streams {
  display: grid;
  gap: 8px;
}
.sb-stream {
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
  overflow: hidden;
}
.sb-stream header {
  padding: 4px 10px;
  font-size: 11px;
  font-weight: 650;
  color: var(--muted);
  border-bottom: 1px solid var(--line);
}
.sb-stream.is-err header { color: #b91c1c; }
.sb-stream pre {
  margin: 0;
  padding: 8px 10px;
  max-height: 240px;
  overflow: auto;
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
}
.sb-artifacts h4,
.sb-history h4 {
  margin: 0 0 6px;
  font-size: 12.5px;
  color: var(--muted);
}
.sb-artifact-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 4px;
}
.sb-artifact-list li {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  padding: 4px 8px;
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
}
.sb-history-list {
  display: grid;
  gap: 4px;
}
.sb-history-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 9px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface);
  cursor: pointer;
  font-size: 12px;
}
.sb-history-row.active {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.sb-history-row small { margin-left: auto; color: var(--muted); }
</style>
