<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  workspaceApi,
  type WorkspaceFileDetailResponse,
  type WorkspaceFileDiffResponse,
  type WorkspaceFileItem,
  type WorkspaceScopeKind,
  type WorkspaceSearchMatch,
} from '../api/workspace'
import type { SandboxLanguage } from '../api/sandbox'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import MarkdownAnswer from './MarkdownAnswer'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const props = defineProps<{
  scopeKind: WorkspaceScopeKind
  scopeId: string
  initialFileId?: string
  initialPath?: string
  refreshKey?: number
  /** Canvas already owns the file list; show the chosen file instead of another manager. */
  inspectOnly?: boolean
}>()

const emit = defineEmits<{
  'run-in-sandbox': [payload: { language: SandboxLanguage; entryPath: string; code: string }]
}>()

const { bi } = useI18n()
const projectsStore = useProjects()

const folders = ref<string[]>([])
const files = ref<WorkspaceFileItem[]>([])
const activeFolder = ref<string>('')
const searchQuery = ref('')
const searchMatches = ref<WorkspaceSearchMatch[]>([])
const searching = ref(false)
const loadingTree = ref(false)

const selectedFileId = ref('')
const detail = ref<WorkspaceFileDetailResponse | null>(null)
const selectedVersion = ref<number>(1)
const editMode = ref(false)
const previewMode = ref<'rendered' | 'source'>('rendered')
const csvPage = ref(0)
const draftContent = ref('')
const draftSummary = ref('')
const saving = ref(false)

const diffOpen = ref(false)
const diffFromVersion = ref(0)
const diffData = ref<WorkspaceFileDiffResponse | null>(null)
const loadingDiff = ref(false)

const newFileDialog = ref<HTMLDialogElement | null>(null)
const newFilePath = ref('scripts/analysis.py')
const newFileContent = ref('')
const newFileSummary = ref('')

const copyDialog = ref<HTMLDialogElement | null>(null)
const copyTargetProjectId = ref('')
const copying = ref(false)

const error = ref('')
const toast = ref('')

let treeToken = 0
let fileToken = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined

const visibleFiles = computed(() => {
  if (!activeFolder.value) return files.value
  return files.value.filter(item => item.path.startsWith(`${activeFolder.value}/`))
})

const versionOptions = computed<UiSelectOption<number>[]>(() =>
  (detail.value?.versions || []).map(v => ({
    value: v.version,
    label: `v${v.version} · ${v.author_kind === 'agent' ? 'Agent' : bi('用户', 'User')}${v.summary ? ` · ${v.summary}` : ''}`,
  })),
)

const compareFromOptions = computed<UiSelectOption<number>[]>(() => {
  const list: UiSelectOption<number>[] = [{ value: 0, label: bi('v0（初始空文件）', 'v0 (empty)') }]
  for (const v of detail.value?.versions || []) {
    if (v.version < selectedVersion.value) {
      list.push({ value: v.version, label: `v${v.version}` })
    }
  }
  return list
})

const projectOptions = computed<UiSelectOption<string>[]>(() =>
  projectsStore.projects.map(p => ({ value: p.id, label: p.name })),
)

const diffLines = computed(() => {
  const raw = diffData.value?.diff_text || ''
  if (!raw) return []
  return raw.split('\n').map((text, idx) => ({
    key: idx,
    text,
    kind: text.startsWith('+++') || text.startsWith('---') || text.startsWith('@@')
      ? 'meta'
      : text.startsWith('+')
        ? 'add'
        : text.startsWith('-')
          ? 'del'
          : 'ctx',
  }))
})

const activeExt = computed(() => {
  const p = detail.value?.file.path || ''
  return (p.split('.').pop() || '').toLowerCase()
})

const isMarkdownFile = computed(() => ['md', 'markdown'].includes(activeExt.value))
const isTabularFile = computed(() => ['csv', 'tsv'].includes(activeExt.value))

const runnableLanguage = computed<SandboxLanguage | null>(() => {
  const ext = activeExt.value
  if (ext === 'py') return 'python'
  if (ext === 'ipynb') return 'jupyter'
  if (ext === 'r') return 'r'
  if (ext === 'c') return 'c'
  if (ext === 'cpp' || ext === 'cc' || ext === 'cxx') return 'cpp'
  if (ext === 'f90' || ext === 'f95' || ext === 'f') return 'fortran'
  return null
})

function parseCsvContent(raw: string, delimiter: string): { headers: string[]; rows: string[][] } {
  const lines = raw.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n').filter(line => line.trim() !== '')
  if (!lines.length) return { headers: [], rows: [] }
  const parseLine = (line: string) => {
    const out: string[] = []
    let cell = ''
    let inQuotes = false
    for (let i = 0; i < line.length; i++) {
      const ch = line[i]!
      if (inQuotes) {
        if (ch === '"' && line[i + 1] === '"') { cell += '"'; i++ }
        else if (ch === '"') inQuotes = false
        else cell += ch
      } else if (ch === '"') {
        inQuotes = true
      } else if (ch === delimiter) {
        out.push(cell.trim())
        cell = ''
      } else {
        cell += ch
      }
    }
    out.push(cell.trim())
    return out
  }
  return { headers: parseLine(lines[0]!), rows: lines.slice(1, 501).map(parseLine) }
}

const parsedCsv = computed(() => {
  if (!isTabularFile.value || !detail.value?.content) return null
  return parseCsvContent(detail.value.content, activeExt.value === 'tsv' ? '\t' : ',')
})

const pagedCsvRows = computed(() => {
  if (!parsedCsv.value) return []
  const start = csvPage.value * 25
  return parsedCsv.value.rows.slice(start, start + 25)
})

function fileExtBadge(path: string): string {
  const ext = (path.split('.').pop() || '').toLowerCase()
  if (ext === 'py') return 'PY'
  if (ext === 'md' || ext === 'markdown') return 'MD'
  if (ext === 'csv' || ext === 'tsv') return ext.toUpperCase()
  if (ext === 'json') return 'JSON'
  if (ext === 'ipynb') return 'NB'
  if (ext === 'png' || ext === 'svg' || ext === 'jpg' || ext === 'jpeg') return 'IMG'
  if (ext === 'pdf') return 'PDF'
  return ext ? ext.slice(0, 4).toUpperCase() : 'FILE'
}

async function copyFileContent() {
  if (!detail.value || detail.value.binary) return
  try {
    await navigator.clipboard.writeText(detail.value.content)
    toast.value = bi('已复制文件内容', 'File content copied')
  } catch {
    error.value = bi('无法写入剪贴板。', 'Clipboard copy failed.')
  }
}

function downloadFileContent() {
  if (!detail.value || detail.value.binary) return
  const blob = new Blob([detail.value.content], { type: detail.value.file.mime_type || 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = detail.value.file.path.split('/').pop() || 'file.txt'
  a.click()
  URL.revokeObjectURL(url)
}

function launchInSandbox() {
  if (!detail.value || !runnableLanguage.value || detail.value.truncated || editMode.value) return
  emit('run-in-sandbox', {
    language: runnableLanguage.value,
    entryPath: detail.value.file.path,
    code: detail.value.content,
  })
}

async function loadTree(preserveSelection = true) {
  if (!props.scopeId) return
  const token = ++treeToken
  loadingTree.value = true
  try {
    const res = await workspaceApi.tree(props.scopeKind, props.scopeId)
    if (token !== treeToken) return
    folders.value = res.folders
    files.value = res.files
    const matchedById = props.initialFileId ? res.files.find(f => f.id === props.initialFileId) : undefined
    const matchedByPath = !matchedById && props.initialPath ? res.files.find(f => f.path === props.initialPath) : undefined
    const preferred = matchedById || matchedByPath
    if (preferred && (!preserveSelection || preferred.id !== selectedFileId.value)) {
      await loadFile(preferred.id)
    } else if (preserveSelection && selectedFileId.value && res.files.some(f => f.id === selectedFileId.value)) {
      await loadFile(selectedFileId.value)
    } else if (res.files.length && !selectedFileId.value) {
      await loadFile(res.files[0]!.id)
    } else if (!res.files.length) {
      selectedFileId.value = ''
      detail.value = null
    }
  } catch (err) {
    if (token === treeToken) {
      error.value = err instanceof Error ? err.message : bi('无法加载工作区文件目录。', 'Failed to load workspace files.')
    }
  } finally {
    if (token === treeToken) loadingTree.value = false
  }
}

async function loadFile(fileId: string, version?: number) {
  if (!props.scopeId || !fileId) return
  const token = ++fileToken
  selectedFileId.value = fileId
  diffOpen.value = false
  diffData.value = null
  editMode.value = false
  try {
    const res = await workspaceApi.getFile(props.scopeKind, props.scopeId, fileId, version)
    if (token !== fileToken) return
    detail.value = res
    selectedVersion.value = res.version
    draftContent.value = res.content
    draftSummary.value = ''
    csvPage.value = 0
    previewMode.value = 'rendered'
    diffFromVersion.value = Math.max(0, res.version - 1)
  } catch (err) {
    if (token === fileToken) {
      error.value = err instanceof Error ? err.message : bi('无法读取文件内容。', 'Failed to read file.')
    }
  }
}

function onSelectVersion(ver: number) {
  selectedVersion.value = ver
  if (selectedFileId.value) {
    void loadFile(selectedFileId.value, ver)
  }
}

async function openDiff() {
  if (!detail.value) return
  diffOpen.value = !diffOpen.value
  if (!diffOpen.value) return
  await loadDiff()
}

async function loadDiff() {
  if (!detail.value) return
  loadingDiff.value = true
  try {
    diffData.value = await workspaceApi.diffFile(
      props.scopeKind,
      props.scopeId,
      detail.value.file.id,
      diffFromVersion.value,
      selectedVersion.value,
    )
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('无法计算版本差异。', 'Failed to compute diff.')
  } finally {
    loadingDiff.value = false
  }
}

async function saveEdit() {
  if (!detail.value || saving.value) return
  saving.value = true
  try {
    const updated = await workspaceApi.writeFile(props.scopeKind, props.scopeId, {
      path: detail.value.file.path,
      content: draftContent.value,
      expected_version: detail.value.file.current_version,
      summary: draftSummary.value.trim() || bi('工作区手动编辑', 'Workspace edit'),
    })
    editMode.value = false
    toast.value = bi(`已保存至 v${updated.current_version}`, `Saved as v${updated.current_version}`)
    await loadTree(true)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('保存失败，请核对版本冲突。', 'Save failed.')
    await loadTree(true)
  } finally {
    saving.value = false
  }
}

async function restoreSelectedVersion() {
  if (!detail.value || saving.value) return
  saving.value = true
  try {
    const updated = await workspaceApi.restoreFile(props.scopeKind, props.scopeId, detail.value.file.id, {
      target_version: selectedVersion.value,
      expected_version: detail.value.file.current_version,
      summary: bi(`恢复至 v${selectedVersion.value}`, `Restored v${selectedVersion.value}`),
    })
    toast.value = bi(`已恢复为新版本 v${updated.current_version}`, `Restored as v${updated.current_version}`)
    await loadTree(true)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('恢复历史版本失败。', 'Restore failed.')
  } finally {
    saving.value = false
  }
}

function openNewFileDialog() {
  newFilePath.value = activeFolder.value ? `${activeFolder.value}/untitled.py` : 'scripts/analysis.py'
  newFileContent.value = ''
  newFileSummary.value = ''
  newFileDialog.value?.showModal()
}

function closeNewFileDialog() {
  if (newFileDialog.value?.open) void closeDialogWithMotion(newFileDialog.value)
}

async function createNewFile() {
  const path = newFilePath.value.trim()
  if (!path || saving.value) return
  saving.value = true
  try {
    const created = await workspaceApi.writeFile(props.scopeKind, props.scopeId, {
      path,
      content: newFileContent.value,
      summary: newFileSummary.value.trim() || bi('新建工作区文件', 'Create workspace file'),
    })
    closeNewFileDialog()
    selectedFileId.value = created.id
    toast.value = bi(`已创建 ${created.path}`, `Created ${created.path}`)
    await loadTree(true)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('创建文件失败。', 'Failed to create file.')
  } finally {
    saving.value = false
  }
}

function openCopyToProject() {
  if (!projectsStore.projects.length) void projectsStore.load()
  copyTargetProjectId.value = projectsStore.projects[0]?.id || ''
  copyDialog.value?.showModal()
}

function closeCopyDialog() {
  if (copyDialog.value?.open) void closeDialogWithMotion(copyDialog.value)
}

async function confirmCopyToProject() {
  if (!copyTargetProjectId.value || copying.value) return
  copying.value = true
  try {
    const res = await workspaceApi.copyConversationToProject(
      props.scopeId,
      copyTargetProjectId.value,
      selectedFileId.value ? [selectedFileId.value] : [],
    )
    closeCopyDialog()
    toast.value = bi(`已保存 ${res.copied_count} 个副本到项目工作区`, `Copied ${res.copied_count} file(s) to project`)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('复制到项目失败。', 'Copy to project failed.')
  } finally {
    copying.value = false
  }
}

watch(searchQuery, q => {
  clearTimeout(searchTimer)
  const trimmed = q.trim()
  if (!trimmed) {
    searchMatches.value = []
    return
  }
  searchTimer = setTimeout(async () => {
    searching.value = true
    try {
      const res = await workspaceApi.search(props.scopeKind, props.scopeId, trimmed)
      searchMatches.value = res.matches
    } catch {
      searchMatches.value = []
    } finally {
      searching.value = false
    }
  }, 240)
})

watch(
  () => `${props.scopeKind}:${props.scopeId}`,
  () => {
    fileToken++
    editMode.value = false
    selectedFileId.value = ''
    detail.value = null
    activeFolder.value = ''
    searchQuery.value = ''
    void loadTree(false)
  },
  { immediate: true },
)

watch(
  () => [props.initialFileId, props.initialPath] as const,
  ([fid, fpath]) => {
    if (!fid && !fpath) return
    const target = (fid ? files.value.find(f => f.id === fid) : undefined)
      || (fpath ? files.value.find(f => f.path === fpath) : undefined)
    if (target) {
      if (target.id !== selectedFileId.value) void loadFile(target.id)
    } else if (props.scopeId) {
      void loadTree(false)
    }
  },
)

watch(
  () => props.refreshKey,
  (next, prev) => {
    if (!editMode.value && next !== undefined && prev !== undefined && next !== prev) {
      void loadTree(true)
    }
  },
)

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}
</script>

<template>
  <div class="ws-panel">
    <StatusNotice v-model:message="error" />
    <SuccessToast v-model:message="toast" />

    <header v-if="!inspectOnly" class="ws-toolbar">
      <div class="ws-search-wrap">
        <input
          v-model="searchQuery"
          type="search"
          class="ws-search-input"
          :placeholder="bi('搜索文件路径或代码内容…', 'Search file paths or contents…')"
        >
      </div>
      <div class="ws-toolbar-actions">
        <button type="button" class="ws-btn is-primary" @click="openNewFileDialog">
          {{ bi('新建文件', 'New File') }}
        </button>
        <button
          v-if="scopeKind === 'conversation' && files.length"
          type="button"
          class="ws-btn"
          @click="openCopyToProject"
        >
          {{ bi('保存副本到项目', 'Copy to Project') }}
        </button>
      </div>
    </header>

    <div v-if="!inspectOnly" class="ws-folder-strip" role="tablist" :aria-label="bi('目录筛选', 'Folder filter')">
      <button
        type="button"
        class="ws-folder-chip"
        :class="{ active: activeFolder === '' }"
        @click="activeFolder = ''"
      >
        {{ bi('全部', 'All') }} ({{ files.length }})
      </button>
      <button
        v-for="folder in folders"
        :key="folder"
        type="button"
        class="ws-folder-chip"
        :class="{ active: activeFolder === folder }"
        @click="activeFolder = activeFolder === folder ? '' : folder"
      >
        {{ folder }}
      </button>
    </div>

    <section v-if="!inspectOnly && searchQuery.trim()" class="ws-search-results">
      <p v-if="searching" class="ui-empty-inline">{{ bi('正在检索…', 'Searching…') }}</p>
      <p v-else-if="!searchMatches.length" class="ui-empty-inline">{{ bi('未找到匹配文件或片段。', 'No matching files or lines.') }}</p>
      <div v-else class="ws-match-list">
        <button
          v-for="(m, idx) in searchMatches"
          :key="`${m.file_id}:${m.line_number}:${idx}`"
          type="button"
          class="ws-match-row"
          @click="searchQuery = ''; loadFile(m.file_id)"
        >
          <strong>{{ m.path }}<template v-if="m.line_number"> :L{{ m.line_number }}</template></strong>
          <small>{{ m.excerpt }}</small>
        </button>
      </div>
    </section>

    <div class="ws-body" :class="{ 'is-inspector': inspectOnly }">
      <aside v-if="!inspectOnly" class="ws-tree">
        <p v-if="loadingTree && !files.length" class="ui-empty-inline">{{ bi('正在读取工作区…', 'Loading workspace…') }}</p>
        <p v-else-if="!visibleFiles.length" class="ui-empty-inline">
          {{ bi('当前目录暂无文件。可在上方新建脚本，或由 Agent 自动生成研究产物。', 'No files here yet. Create a file or let the Agent produce artifacts.') }}
        </p>
        <ul v-else class="ws-file-list">
          <li v-for="item in visibleFiles" :key="item.id">
            <button
              type="button"
              class="ws-file-item"
              :class="{ active: item.id === selectedFileId }"
              @click="loadFile(item.id)"
            >
              <span class="ws-file-row-top">
                <span class="ws-ext-pill">{{ fileExtBadge(item.path) }}</span>
                <span class="ws-file-path">{{ item.path }}</span>
              </span>
              <span class="ws-file-meta">
                v{{ item.current_version }} · {{ formatSize(item.size_bytes) }}
                <span v-if="item.read_only" class="ws-lock-tag">{{ bi('只读', 'RO') }}</span>
              </span>
            </button>
          </li>
        </ul>
      </aside>

      <section class="ws-viewer">
        <p v-if="!detail" class="ui-empty-inline">
          {{ inspectOnly
            ? (loadingTree ? bi('正在读取文件…', 'Loading file…') : bi('暂无文件', 'No files yet'))
            : bi('选择左侧文件以查看内容、历史版本与行级差异。', 'Select a file to view contents, versions, and diffs.') }}
        </p>
        <template v-else>
          <header class="ws-viewer-head">
            <div class="ws-viewer-title">
              <strong>{{ detail.file.path }}</strong>
              <small>
                {{ detail.total_lines }} {{ bi('行', 'lines') }} · {{ formatSize(detail.file.size_bytes) }} · SHA {{ detail.file.sha256.slice(0, 10) }}
              </small>
            </div>
            <div class="ws-viewer-controls">
              <div v-if="!editMode && !detail.binary && (isMarkdownFile || isTabularFile)" class="ws-mode-pills" role="tablist">
                <button
                  type="button"
                  role="tab"
                  class="ws-mode-pill"
                  :class="{ active: previewMode === 'rendered' }"
                  :aria-selected="previewMode === 'rendered'"
                  @click="previewMode = 'rendered'"
                >
{{ isMarkdownFile ? bi('画布预览', 'Preview') : bi('表格', 'Table') }}
</button>
                <button
                  type="button"
                  role="tab"
                  class="ws-mode-pill"
                  :class="{ active: previewMode === 'source' }"
                  :aria-selected="previewMode === 'source'"
                  @click="previewMode = 'source'"
                >
{{ bi('源码', 'Source') }}
</button>
              </div>
              <UiSelect
                :model-value="selectedVersion"
                :options="versionOptions"
                :aria-label="bi('选择版本', 'Select version')"
                @update:model-value="onSelectVersion"
              />
              <button v-if="!detail.binary" type="button" class="ws-btn" @click="copyFileContent">
                {{ bi('复制', 'Copy') }}
              </button>
              <button v-if="inspectOnly && scopeKind === 'conversation'" type="button" class="ws-btn" @click="openCopyToProject">
                {{ bi('保存副本到项目', 'Copy to Project') }}
              </button>
              <button v-if="!detail.binary" type="button" class="ws-btn" @click="downloadFileContent">
                {{ bi('下载', 'Download') }}
              </button>
              <button
                v-if="runnableLanguage && !detail.binary && !detail.truncated && !editMode"
                type="button"
                class="ws-btn is-accent"
                @click="launchInSandbox"
              >
                {{ bi('沙箱运行', 'Run') }}
              </button>
              <button type="button" class="ws-btn" @click="openDiff">
                {{ diffOpen ? bi('隐藏差异', 'Hide Diff') : bi('差异', 'Diff') }}
              </button>
              <button
                v-if="selectedVersion !== detail.file.current_version && !detail.file.read_only"
                type="button"
                class="ws-btn"
                :disabled="saving"
                @click="restoreSelectedVersion"
              >
                {{ bi('恢复版本', 'Restore') }}
              </button>
              <button
                v-if="!detail.binary && !detail.file.read_only && selectedVersion === detail.file.current_version"
                type="button"
                class="ws-btn is-primary"
                @click="editMode = !editMode; draftContent = detail.content"
              >
                {{ editMode ? bi('取消编辑', 'Cancel') : bi('编辑', 'Edit') }}
              </button>
            </div>
          </header>

          <div v-if="diffOpen" class="ws-diff-box">
            <div class="ws-diff-bar">
              <span>{{ bi('对比基线', 'Compare from') }}</span>
              <UiSelect
                v-model="diffFromVersion"
                :options="compareFromOptions"
                :aria-label="bi('对比起始版本', 'Diff base version')"
                @update:model-value="loadDiff"
              />
              <span v-if="diffData" class="ws-diff-stats">
                <em class="is-add">+{{ diffData.added_lines }}</em>
                <em class="is-del">-{{ diffData.removed_lines }}</em>
              </span>
            </div>
            <p v-if="loadingDiff" class="ui-empty-inline">{{ bi('正在计算差异…', 'Computing diff…') }}</p>
            <p v-else-if="!diffLines.length" class="ui-empty-inline">{{ bi('两个版本内容完全一致。', 'No differences between selected versions.') }}</p>
            <pre v-else class="ws-diff-pre"><span v-for="line in diffLines" :key="line.key" class="ws-diff-line" :class="`is-${line.kind}`">{{ line.text }}</span></pre>
          </div>

          <div v-if="editMode" class="ws-editor">
            <textarea v-model="draftContent" class="ws-code-textarea" spellcheck="false" />
            <div class="ws-editor-foot">
              <input
                v-model="draftSummary"
                type="text"
                class="ws-summary-input"
                :placeholder="bi('变更说明（可选）', 'Change summary (optional)')"
              >
              <button type="button" class="ws-btn is-primary" :disabled="saving" @click="saveEdit">
                {{ saving ? bi('保存中…', 'Saving…') : bi('保存新版本', 'Save New Version') }}
              </button>
            </div>
          </div>
          <p v-else-if="detail.binary" class="ui-empty-inline">
            {{ bi('该文件为二进制产物，不支持文本预览。', 'Binary artifact; text preview unavailable.') }}
          </p>
          <div v-else-if="isMarkdownFile && previewMode === 'rendered'" class="ws-md-canvas">
            <MarkdownAnswer class="answer-text" :text="detail.content" />
          </div>
          <div v-else-if="isTabularFile && previewMode === 'rendered' && parsedCsv" class="ws-table-canvas">
            <div class="ws-table-scroll" tabindex="0">
              <table class="ws-csv-table">
                <thead>
                  <tr>
                    <th class="ws-row-num">#</th>
                    <th v-for="(h, hi) in parsedCsv.headers" :key="hi">{{ h }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(row, ri) in pagedCsvRows" :key="ri">
                    <td class="ws-row-num">{{ csvPage * 25 + ri + 1 }}</td>
                    <td v-for="(h, hi) in parsedCsv.headers" :key="hi">{{ row[hi] ?? '—' }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div v-if="parsedCsv.rows.length > 25" class="ws-csv-pager">
              <button type="button" class="ws-btn" :disabled="csvPage === 0" @click="csvPage--">{{ bi('上一页', 'Prev') }}</button>
              <span>{{ csvPage + 1 }} / {{ Math.ceil(parsedCsv.rows.length / 25) }} · {{ parsedCsv.rows.length }} {{ bi('行', 'rows') }}</span>
              <button type="button" class="ws-btn" :disabled="(csvPage + 1) * 25 >= parsedCsv.rows.length" @click="csvPage++">{{ bi('下一页', 'Next') }}</button>
            </div>
          </div>
          <pre v-else class="ws-code-view"><code>{{ detail.content }}</code></pre>
        </template>
      </section>
    </div>

    <!-- New File Dialog -->
    <dialog ref="newFileDialog" class="ws-dialog">
      <form class="ws-dialog-form" @submit.prevent="createNewFile">
        <h3>{{ bi('新建工作区文件', 'Create Workspace File') }}</h3>
        <label class="ws-field">
          <span>{{ bi('相对路径', 'Relative path') }}</span>
          <input v-model="newFilePath" type="text" required placeholder="scripts/analysis.py">
        </label>
        <label class="ws-field">
          <span>{{ bi('初始内容', 'Initial content') }}</span>
          <textarea v-model="newFileContent" rows="8" spellcheck="false" />
        </label>
        <label class="ws-field">
          <span>{{ bi('变更说明', 'Summary') }}</span>
          <input v-model="newFileSummary" type="text" :placeholder="bi('新建脚本或记录', 'New script or note')">
        </label>
        <footer class="ws-dialog-actions">
          <button type="button" class="ws-btn" @click="closeNewFileDialog">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="ws-btn is-primary" :disabled="saving">{{ bi('创建', 'Create') }}</button>
        </footer>
      </form>
    </dialog>

    <!-- Copy Conversation Workspace to Project Dialog -->
    <dialog ref="copyDialog" class="ws-dialog">
      <form class="ws-dialog-form" @submit.prevent="confirmCopyToProject">
        <h3>{{ bi('保存工作区副本到科研项目', 'Copy Workspace Files to Project') }}</h3>
        <div class="ws-field">
          <span>{{ bi('目标项目', 'Target project') }}</span>
          <UiSelect
            v-model="copyTargetProjectId"
            :options="projectOptions"
            :aria-label="bi('目标科研项目', 'Target project')"
          />
        </div>
        <footer class="ws-dialog-actions">
          <button type="button" class="ws-btn" @click="closeCopyDialog">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="ws-btn is-primary" :disabled="!copyTargetProjectId || copying">
            {{ copying ? bi('复制中…', 'Copying…') : bi('确认保存副本', 'Confirm Copy') }}
          </button>
        </footer>
      </form>
    </dialog>
  </div>
</template>

<style scoped>
.ws-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  container-type: inline-size;
}
.ws-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
}
.ws-search-wrap {
  flex: 1 1 180px;
}
.ws-search-input {
  width: 100%;
  padding: 7px 11px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  font-size: 12.5px;
}
.ws-toolbar-actions {
  display: flex;
  gap: 6px;
}
.ws-btn {
  padding: 5px 10px;
  min-height: 28px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  font-size: 12px;
  font-weight: 540;
  cursor: pointer;
  transition: border-color 140ms ease, color 140ms ease, background-color 140ms ease;
}
.ws-btn:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--accent) 48%, var(--line-strong));
  color: var(--accent);
}
.ws-btn.is-accent {
  border-color: color-mix(in srgb, var(--accent) 36%, var(--line));
  background: var(--accent-soft);
  color: var(--accent);
}
.ws-btn.is-primary {
  background: var(--button-primary-bg, var(--accent));
  border-color: var(--button-primary-bg, var(--accent));
  color: var(--button-primary-ink, #fff);
}
.ws-btn.is-primary:hover:not(:disabled) {
  background: var(--button-primary-hover, var(--accent-hover));
  color: var(--button-primary-ink, #fff);
}
.ws-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.ws-mode-pills {
  display: inline-flex;
  align-items: center;
  padding: 2px;
  border-radius: 999px;
  background: var(--surface-tint);
  border: 1px solid var(--line);
}
.ws-mode-pill {
  padding: 3px 9px;
  min-height: 24px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--muted);
  font-size: 11.5px;
  font-weight: 540;
  cursor: pointer;
  box-shadow: none;
}
.ws-mode-pill.active {
  background: var(--surface-card);
  color: var(--ink);
  box-shadow: 0 1px 2px rgb(0 0 0 / 8%);
}
.ws-folder-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.ws-folder-chip {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
}
.ws-folder-chip.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}
.ws-match-list {
  display: grid;
  gap: 4px;
  max-height: 180px;
  overflow: auto;
}
.ws-match-row {
  display: flex;
  flex-direction: column;
  gap: 2px;
  text-align: left;
  padding: 7px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface);
  cursor: pointer;
}
.ws-match-row strong { font-size: 12.5px; color: var(--ink); }
.ws-match-row small { font-size: 12px; color: var(--muted); font-family: var(--font-mono); }
.ws-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 10px;
  min-height: 280px;
}
@container (min-width: 620px) {
  .ws-body {
    grid-template-columns: minmax(188px, 224px) minmax(0, 1fr);
    gap: 12px;
  }
}
.ws-body.is-inspector {
  grid-template-columns: minmax(0, 1fr);
  min-height: 0;
}
.ws-tree {
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface-subtle);
  padding: 6px;
  max-height: 200px;
  overflow: auto;
}
@container (min-width: 620px) {
  .ws-tree {
    max-height: 600px;
  }
}
.ws-file-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 3px;
}
.ws-file-item {
  width: 100%;
  text-align: left;
  padding: 6px 8px;
  border-radius: var(--radius-control);
  border: 1px solid transparent;
  background: transparent;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
  box-shadow: none;
}
.ws-file-item:hover { background: var(--surface-card); }
.ws-file-item.active {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent) 44%, var(--line));
}
.ws-file-row-top {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.ws-ext-pill {
  flex: none;
  padding: 1px 5px;
  border-radius: 5px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 650;
  letter-spacing: 0.03em;
  background: var(--surface-tint);
  color: var(--muted);
}
.ws-file-item.active .ws-ext-pill {
  background: color-mix(in srgb, var(--accent) 16%, transparent);
  color: var(--accent);
}
.ws-file-path {
  font-size: 12px;
  font-weight: 550;
  color: var(--ink);
  word-break: break-all;
}
.ws-file-meta {
  font-size: 10.5px;
  color: var(--muted);
  display: flex;
  align-items: center;
  gap: 6px;
  font-variant-numeric: tabular-nums;
}
.ws-lock-tag {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--surface-card);
  border: 1px solid var(--line-strong);
  font-size: 10px;
}
.ws-viewer {
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface-card);
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.ws-md-canvas {
  padding: 4px 2px;
  max-height: 560px;
  overflow: auto;
  font-size: 13.5px;
  line-height: 1.75;
}
.ws-table-canvas {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}
.ws-table-scroll {
  overflow: auto;
  max-height: 460px;
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
}
.ws-csv-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.ws-csv-table th,
.ws-csv-table td {
  padding: 6px 9px;
  border-bottom: 1px solid var(--line);
  text-align: left;
  white-space: nowrap;
}
.ws-csv-table thead th {
  position: sticky;
  top: 0;
  background: var(--surface-subtle);
  color: var(--muted);
  font-weight: 600;
  font-family: var(--font-mono);
  font-size: 11px;
}
.ws-csv-table .ws-row-num {
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 11px;
  text-align: right;
  width: 34px;
}
.ws-csv-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.ws-viewer-head {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
  padding-bottom: 8px;
}
.ws-viewer-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.ws-viewer-title strong { font-size: 13.5px; word-break: break-all; }
.ws-viewer-title small { font-size: 11.5px; color: var(--muted); font-family: var(--font-mono); }
.ws-viewer-controls {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.ws-code-view {
  margin: 0;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.5;
  overflow: auto;
  max-height: 440px;
  white-space: pre;
}
.ws-editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ws-code-textarea {
  width: 100%;
  min-height: 280px;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface-subtle);
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 12.5px;
  line-height: 1.5;
  resize: vertical;
}
.ws-editor-foot {
  display: flex;
  gap: 8px;
  align-items: center;
}
.ws-summary-input {
  flex: 1;
  padding: 6px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface);
  color: var(--ink);
  font-size: 12.5px;
}
.ws-diff-box {
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  padding: 8px;
  background: var(--surface-subtle);
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.ws-diff-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.ws-diff-stats {
  margin-left: auto;
  display: flex;
  gap: 6px;
  font-family: var(--font-mono);
}
.ws-diff-stats em { font-style: normal; font-weight: 600; }
.ws-diff-stats .is-add { color: var(--success, #16a34a); }
.ws-diff-stats .is-del { color: var(--danger, #dc2626); }
.ws-diff-pre {
  margin: 0;
  max-height: 240px;
  overflow: auto;
  font-family: var(--font-mono);
  font-size: 11.5px;
  line-height: 1.45;
}
.ws-diff-line { display: block; padding: 0 6px; }
.ws-diff-line.is-add { background: color-mix(in srgb, #16a34a 14%, transparent); }
.ws-diff-line.is-del { background: color-mix(in srgb, #dc2626 14%, transparent); }
.ws-diff-line.is-meta { color: var(--muted); font-weight: 600; }
.ws-dialog {
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-modal, 16px);
  background: var(--glass-surface, var(--surface));
  backdrop-filter: blur(18px);
  color: var(--ink);
  padding: 18px;
  width: min(520px, 92vw);
}
.ws-dialog-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.ws-dialog-form h3 { margin: 0; font-size: 16px; }
.ws-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 12.5px;
}
.ws-field input,
.ws-field textarea {
  padding: 8px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface);
  color: var(--ink);
  font-family: var(--font-mono);
  font-size: 12.5px;
}
.ws-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
