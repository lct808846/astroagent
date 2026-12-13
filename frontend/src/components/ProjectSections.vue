<script lang="ts">
export type CanonicalProjectTab = 'overview' | 'chats' | 'data' | 'experiments' | 'settings'
export type ProjectTab = CanonicalProjectTab | 'context' | 'snapshots' | 'manage'

export function normalizeProjectTab(raw: unknown): CanonicalProjectTab {
  if (raw === 'chats') return 'chats'
  if (raw === 'data' || raw === 'context') return 'data'
  if (raw === 'experiments' || raw === 'snapshots') return 'experiments'
  if (raw === 'settings' || raw === 'manage') return 'settings'
  return 'overview'
}
</script>

<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import SuccessToast from './SuccessToast.vue'
import { useWorkbench } from '../stores/workbench'
import StatusNotice from './StatusNotice.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'
import { api, ApiError } from '../api'
import { knowledgeApi, originalContent, uploadDocument } from '../api/knowledge'
import { exportProject, projectsApi } from '../api/projects'
import { tablesApi } from '../api/tables'
import { memoryScopeLabel, memoryScopeOptions } from '../i18n/projectMemory'
import { resourceLink } from '../projectResources'
import { BRAND } from '../i18n/brand'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import BrandMark from './BrandMark.vue'
import LiteraturePushPaperDialog from './LiteraturePushPaperDialog.vue'
import MoveConversationDialog from './MoveConversationDialog.vue'
import ProjectIcon from './ProjectIcon.vue'
import ProjectDeleteDialog from './ProjectDeleteDialog.vue'
import type {
  AnalysisDataset,
  Comparison,
  ConversationDetail,
  KnowledgeDocument,
  LinkedLiteratureSummary,
  LiteraturePushToPaperResponse,
  ProjectDetail,
  ProjectExportManifest,
  RerunRequest,
  Snapshot,
} from '../types'

const MAX_SOURCE_BYTES = 20 * 1024 * 1024

const props = defineProps<{
  project: ProjectDetail
  tab: ProjectTab
  snapshotId?: string
  resource?: 'knowledge' | 'snapshots'
  editingSettings?: boolean
  promptDelete: boolean
}>()

const emit = defineEmits<{
  'edit-settings': [edit: boolean]
  deleted: [projectId: string]
  updated: [project: ProjectDetail]
  busy: [value: boolean]
  'delete-prompted': []
  'snapshot-selected': [id?: string]
  'inspect-snapshot': [snapshot: Snapshot]
}>()

const router = useRouter()
const projectsStore = useProjects()
const { intlLocale, bi } = useI18n()

const workbench = useWorkbench()
const activeTab = computed<CanonicalProjectTab>(() => normalizeProjectTab(props.tab))
const current = computed(() => props.project)
const documents = ref<KnowledgeDocument[]>([])
const projectTables = ref<AnalysisDataset[]>([])
const experimentItems = ref<Record<string, unknown>[]>([])
const exportManifest = ref<ProjectExportManifest | null>(null)
const loadingManifest = ref(false)
const conversations = computed(() => workbench.conversations)
const memberships = computed(() => projectsStore.memberships)
const snapshot = ref<Snapshot | null>(null)
const snapshotPanel = ref<HTMLElement | null>(null)
const busy = ref(false)
const uploadingSources = ref(false)
const sourceProgress = ref('')
const sourceDragging = ref(false)
const error = ref('')
const errorCode = ref('')
const message = ref('')
const copiedId = ref(false)

const writingNote = ref(false)
const noteTitle = ref('')
const noteBody = ref('')

const editName = ref('')
const editDescription = ref('')
const editInstructions = ref('')
const editMemoryScope = ref<'project_and_global' | 'project_only'>('project_and_global')
const moveDialog = ref<InstanceType<typeof MoveConversationDialog> | null>(null)
const chatQuery = ref('')
const moveId = ref('')
const saveConversation = ref('')
const saveTurn = ref('')
const snapshotName = ref('')
const renameName = ref('')
const conversationDetail = ref<ConversationDetail | null>(null)
const leftId = ref('')
const rightId = ref('')
const matchIds = ref(false)
const comparison = ref<Comparison | null>(null)
const tool = ref('')
const archiveFormat = ref<1 | 2 | 3 | 4 | 5 | 6>(6)
const knowledgeMode = ref<'full' | 'metadata'>('metadata')
const archiveFormatOptions = computed<UiSelectOption<1 | 2 | 3 | 4 | 5 | 6>[]>(() => {
  const c = current.value
  if (!c) return []
  return [
    { value: 6, label: bi('格式 6（含数据绘图与文献问答）', 'Format 6 (with plots & literature Q&A)') },
    { value: 5, label: bi('格式 5（含文献问答，不含绘图）', 'Format 5 (literature Q&A, no plots)') },
    { value: 4, label: bi('V0.9 格式 4（含显式关联）', 'V0.9 Format 4 (with provenance links)'), disabled: !!c.rag_answer_count || !!c.rag_request_count },
    { value: 3, label: bi('V0.8 格式 3（无关联历史）', 'V0.8 Format 3 (no link history)'), disabled: c.link_count > 0 || c.link_request_count > 0 || c.rag_request_count > 0 },
    { value: 2, label: bi('V0.7 格式 2（无知识库）', 'V0.7 Format 2 (no knowledge base)'), disabled: c.document_count > 0 || c.knowledge_evidence_count > 0 || c.link_count > 0 || c.link_request_count > 0 || c.rag_request_count > 0 },
    { value: 1, label: bi('V0.6 格式 1（仅无流程项目）', 'V0.6 Format 1 (no workflows)'), disabled: c.workflow_count > 0 || c.document_count > 0 || c.knowledge_evidence_count > 0 || c.link_count > 0 || c.link_request_count > 0 || c.rag_request_count > 0 },
  ]
})
const knowledgeModeOptions = computed<UiSelectOption<'metadata' | 'full'>[]>(() => [
  { value: 'metadata', label: bi('仅元数据（保留标题、检索词及记录）', 'Metadata only (titles, queries, records)') },
  { value: 'full', label: bi('包含全部文献原文', 'Include all source files') },
])
const pending = ref<{ project: string; snapshot: string; payload: RerunRequest } | null>(null)

const confirmDialog = ref<HTMLDialogElement | null>(null)
const pendingMove = ref<{ id: string; remove: boolean; source: string | null; title: string } | null>(null)
const confirmAction = ref<'move' | 'snapshot-delete' | 'rerun' | 'archive' | ''>('')
const projectDeleteDialog = ref<InstanceType<typeof ProjectDeleteDialog> | null>(null)
const sourceFileInput = ref<HTMLInputElement | null>(null)
const pushPaperDialog = ref<InstanceType<typeof LiteraturePushPaperDialog> | null>(null)
const copiedCiteKey = ref('')
let citeCopyTimer: ReturnType<typeof setTimeout> | undefined

let loadToken = 0
let snapshotToken = 0
let conversationSelection = 0
let copyTimer: ReturnType<typeof setTimeout> | undefined

const docStateLabels = computed<Record<string, string>>(() => ({
  ready: bi('已就绪', 'Ready'),
  partial: bi('部分可用', 'Partial'),
  parsing: bi('解析中', 'Parsing'),
  failed: bi('未完成', 'Failed'),
  interrupted: bi('已中断', 'Interrupted'),
  unavailable: bi('原文不可用', 'Source Unavailable'),
}))

const hasInstructions = computed(() => !!(current.value?.instructions || '').trim())
const instructionsNeedsReview = computed(() => Boolean(current.value?.instructions_needs_review))
const members = computed(() => conversations.value.filter(c => memberships.value[c.id] === current.value?.id))
const snapshotSourceChats = computed(() =>
  conversations.value.filter(c => !memberships.value[c.id] || memberships.value[c.id] === current.value?.id),
)
const filteredMembers = computed(() => {
  const term = chatQuery.value.trim().toLowerCase()
  if (!term) return members.value
  return members.value.filter(c => c.title.toLowerCase().includes(term))
})
const movable = computed(() => conversations.value.filter(c => memberships.value[c.id] !== current.value?.id))
const deliverable = computed(() => conversationDetail.value?.turns.filter(t => t.response_status) || [])
const experimentKinds = computed<Record<string, string>>(() => ({
  snapshot: bi('快照', 'Snapshot'), rerun: bi('重跑', 'Rerun'), compute: bi('模拟', 'Simulation'),
  table_run: bi('表分析', 'Analysis'), plot_run: bi('绘图', 'Plot'),
}))
const experimentStates = computed<Record<string, string>>(() => ({
  completed: bi('已完成', 'Completed'), succeeded: bi('成功', 'Succeeded'), success: bi('成功', 'Success'),
  partial: bi('部分成功', 'Partial'), failed: bi('失败', 'Failed'), error: bi('出错', 'Error'),
  running: bi('运行中', 'Running'), pending: bi('等待中', 'Pending'), queued: bi('排队中', 'Queued'),
  cancelled: bi('已取消', 'Cancelled'), draft: bi('草稿', 'Draft'),
}))
const experimentRows = computed(() => experimentItems.value.map(item => {
  const kind = String(item.kind || '')
  const state = String(item.state || item.status || '')
  return {
    key: kind + ':' + String(item.id),
    kind: experimentKinds.value[kind] || kind,
    title: String(item.title || item.name || item.id || ''),
    meta: [experimentStates.value[state] || state, item.created_at && formatShortDate(String(item.created_at))].filter(Boolean).join(' · '),
    deliverable: item.is_deliverable ?? ['succeeded', 'completed', 'ready', 'saved', 'success'].includes(state),
  }
}))
const experimentDeliverables = computed(() => experimentRows.value.filter(row => row.deliverable))
const experimentDraftsOrFailures = computed(() => experimentRows.value.filter(row => !row.deliverable))

const tools = computed(() => {
  const response = snapshot.value?.response
  if (!response) return []
  return [
    ...(response.results || []).map((r, i) => ({ value: `simbad:${i}`, label: `SIMBAD ${r.object_name}`, parameters: { object_name: r.object_name }, source: r.source })),
    ...(response.literature_results || []).map((r, i) => ({ value: `ads:${i}`, label: bi(`ADS 第${i + 1}次检索`, `ADS Query #${i + 1}`), parameters: { query: r.query, rows: r.rows, start: r.start, sort: r.sort }, source: r.source })),
    ...(response.gaia_results || []).map((r, i) => ({ value: `gaia:${i}`, label: bi(`Gaia DR3 第${i + 1}次查询`, `Gaia DR3 Query #${i + 1}`), parameters: r.query, source: r.source })),
    ...(response.vizier_results || []).map((r, i) => ({ value: `vizier:${i}`, label: bi(`VizieR 第${i + 1}次检索 (${r.catalog_id})`, `VizieR #${i + 1} (${r.catalog_id})`), parameters: { catalog_id: r.catalog_id, query: r.query }, source: r.source })),
  ]
})
const selectedTool = computed(() => tools.value.find(t => t.value === tool.value))
const format = (value: unknown) => JSON.stringify(value, null, 2)

function docKind(filename: string) {
  return filename.toLowerCase().endsWith('.pdf') ? 'PDF' : 'MD'
}

function formatShortDate(iso: string) {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const diffMs = Date.now() - date.getTime()
  const mins = Math.floor(diffMs / 60000)
  if (mins >= 0 && mins < 1) return bi('刚刚', 'Just now')
  if (mins >= 1 && mins < 60) return bi(`${mins} 分钟前`, `${mins}m ago`)
  const hours = Math.floor(mins / 60)
  if (hours >= 1 && hours < 24) return bi(`${hours} 小时前`, `${hours}h ago`)
  return date.toLocaleDateString(intlLocale.value)
}

function report(e: unknown) {
  error.value = e instanceof Error ? e.message : bi('操作失败，请核对当前状态。', 'Operation failed. Check current state.')
  errorCode.value = e instanceof ApiError ? e.code : 'project_operation_failed'
}

let tabToken = 0
let manifestToken = 0
async function loadExportManifest() {
  const token = ++manifestToken
  const id = current.value.id
  loadingManifest.value = true
  try {
    const manifest = await projectsApi.exportManifest(id, archiveFormat.value, knowledgeMode.value)
    if (token === manifestToken) exportManifest.value = manifest
  } catch (reason) {
    if (token !== manifestToken) return
    exportManifest.value = null
    if (activeTab.value === 'settings') report(reason)
  } finally {
    if (token === manifestToken) loadingManifest.value = false
  }
}

async function loadTab() {
  const token = ++tabToken
  const id = current.value.id
  try {
    if (activeTab.value === 'data') {
      const [docs, tablePage] = await Promise.all([
        knowledgeApi.list(id),
        props.resource === 'knowledge' ? null : tablesApi.list(id, { savedOnly: true, limit: 40 }).catch(() => null),
      ])
      if (token !== tabToken) return
      documents.value = docs
      projectTables.value = tablePage?.datasets || []
      projectsStore.setSourceCount(id, docs.filter(d => d.state === 'ready' || d.state === 'partial').length)
    } else if (activeTab.value === 'experiments') {
      const [expRes] = await Promise.all([
        props.resource === 'snapshots' ? { items: [] } : projectsApi.experiments(id),
        workbench.refreshList(),
      ])
      if (token !== tabToken) return
      experimentItems.value = expRes.items || []
    } else if (activeTab.value === 'chats') {
      await workbench.refreshList()
    } else if (activeTab.value === 'settings') {
      await loadExportManifest()
    }
  } catch (reason) {
    if (token === tabToken) report(reason)
  }
}

watch(activeTab, loadTab, { immediate: true })
watch([archiveFormat, knowledgeMode], () => {
  if (activeTab.value === 'settings') void loadExportManifest()
})
watch(busy, value => emit('busy', value))
watch(() => props.promptDelete, requested => {
  if (!requested || activeTab.value !== 'settings') return
  emit('delete-prompted')
  void nextTick(() => projectDeleteDialog.value?.open(current.value))
}, { immediate: true })
watch([activeTab, () => props.snapshotId], ([tab, id]) => {
  if (tab !== 'experiments' || !id) {
    snapshotToken++
    snapshot.value = null
  } else if (id !== snapshot.value?.id && current.value.snapshots.some(item => item.id === id)) {
    void selectSnapshot(id)
  }
}, { immediate: true })
watch(() => snapshot.value?.id, id => {
  if (activeTab.value === 'experiments' && id !== props.snapshotId) emit('snapshot-selected', id)
})

async function refresh() {
  const id = current.value.id
  const token = ++loadToken
  projectsStore.invalidateProject(id)
  const [detail] = await Promise.all([projectsStore.loadDetail(id, true), projectsStore.load(true)])
  if (token !== loadToken) return
  emit('updated', detail)
  await nextTick()
  if (token !== loadToken) return
  await loadTab()
  if (snapshot.value && !detail.snapshots.some(s => s.id === snapshot.value?.id)) {
    snapshot.value = null
  } else if (snapshot.value && activeTab.value === 'experiments') {
    await selectSnapshot(snapshot.value.id)
  }
}

onBeforeUnmount(() => {
  manifestToken++
  loadToken++
  tabToken++
  snapshotToken++
  conversationSelection++
  clearTimeout(copyTimer)
  clearTimeout(citeCopyTimer)
  confirmDialog.value?.close()
})

async function act(task: () => Promise<unknown>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  errorCode.value = ''
  message.value = ''
  try {
    await task()
    await refresh()
  } catch (e) {
    report(e)
  } finally {
    busy.value = false
  }
}

watch([() => props.editingSettings, () => current.value.id], ([editing]) => {
  if (!editing) return
  editName.value = current.value.name
  editDescription.value = current.value.description || ''
  editInstructions.value = current.value.instructions || ''
  editMemoryScope.value = current.value.memory_scope || 'project_and_global'
}, { immediate: true })

async function updateProject() {
  const p = current.value
  if (!p) return
  await act(async () => {
    await projectsApi.update(p, editName.value.trim(), editDescription.value.trim(), {
      instructions: editInstructions.value.trim(),
      memory_scope: editMemoryScope.value,
      clear_instructions_review: true,
    })
    if (props.editingSettings && current.value.id === p.id) emit('edit-settings', false)
    message.value = bi('项目简介、长期指令与记忆范围已更新。', 'Project summary, instructions, and memory scope updated.')
  })
}

async function archiveCurrentProject() {
  const p = current.value
  if (!p || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await projectsStore.archiveProject(p)
    message.value = bi(`已归档项目「${p.name}」，可在「设置 → 数据管理」中恢复。`, `Archived project "${p.name}". Restore in Settings → Data.`)
    emit('deleted', p.id)
  } catch (e) {
    report(e)
  } finally {
    busy.value = false
  }
}

async function convertSnapshotToTable() {
  const p = current.value
  const s = snapshot.value
  if (!p || !s) return
  await act(async () => {
    const saved = await tablesApi.importFromGaia(p.id, {
      source_kind: 'snapshot',
      snapshot_id: s.id,
      query_index: 0,
      name: s.name,
      save_as_durable: true,
      idempotency_key: `snap-table:${p.id}:${s.id}:0`,
    })
    message.value = bi(
      `已将快照转为项目数据表：${saved.name}${saved.version_label ? ` (${saved.version_label})` : ''}`,
      `Converted snapshot to project table: ${saved.name}${saved.version_label ? ` (${saved.version_label})` : ''}`,
    )
  })
}

function clearNote() {
  writingNote.value = false
  noteTitle.value = ''
  noteBody.value = ''
}

async function saveNote() {
  const title = noteTitle.value.trim()
  if (!title || !noteBody.value.trim()) return
  const name = title.replace(/[^\p{L}\p{N} _.-]/gu, '_')
  const note = new File([noteBody.value], `${name}.md`, { type: 'text/markdown' })
  if (await addSources([note], title)) clearNote()
}

async function addSources(fileList: FileList | File[], title?: string) {
  const project = current.value
  if (!project || busy.value || uploadingSources.value) return
  const valid: File[] = []
  const rejected: string[] = []
  for (const file of Array.from(fileList)) {
    const lower = file.name.toLowerCase()
    if (!lower.endsWith('.pdf') && !lower.endsWith('.md') && !lower.endsWith('.markdown')) {
      rejected.push(bi(`${file.name}（仅支持 PDF / Markdown）`, `${file.name} (PDF / Markdown only)`))
      continue
    }
    if (!file.size || file.size > MAX_SOURCE_BYTES) {
      rejected.push(bi(`${file.name}（需非空且 ≤ 20 MiB）`, `${file.name} (must be non-empty and ≤ 20 MiB)`))
      continue
    }
    valid.push(file)
  }
  if (!valid.length) {
    if (rejected.length) error.value = bi(`未能添加来源：${rejected.join('；')}`, `Failed to add sources: ${rejected.join('; ')}`)
    return
  }
  uploadingSources.value = true
  busy.value = true
  error.value = ''
  errorCode.value = ''
  message.value = ''
  let revision = project.revision
  let readyAdded = 0
  const failures: string[] = [...rejected]
  try {
    for (let index = 0; index < valid.length; index++) {
      const file = valid[index]!
      sourceProgress.value = bi(
        `正在上传并本地解析知识 (${index + 1}/${valid.length})：${file.name}…`,
        `Uploading & parsing source (${index + 1}/${valid.length}): ${file.name}…`,
      )
      try {
        if (index > 0) {
          const latest = await projectsApi.detail(project.id)
          revision = latest.revision
        }
        const result = await uploadDocument(project.id, file, {
          expected_revision: revision,
          client_request_id: crypto.randomUUID(),
          allow_duplicate: false,
          metadata: { title: title || null, authors: [], year: null, doi: null },
          restore_version_id: null,
        })
        if (result.document.state === 'ready' || result.document.state === 'partial') readyAdded++
        else failures.push(`${file.name} (${result.operation.message || bi('未能提取文本', 'Text extraction failed')})`)
      } catch (reason) {
        failures.push(`${file.name} (${reason instanceof Error ? reason.message : bi('上传失败', 'Upload failed')})`)
      }
    }
    await refresh()
    if (readyAdded) message.value = bi(`已添加并解析 ${readyAdded} 份项目知识，项目对话可引用这些资料。`, `Added and parsed ${readyAdded} knowledge source(s) for project chats.`)
    if (failures.length) error.value = bi(`部分来源未成功添加：${failures.join('；')}`, `Some sources failed: ${failures.join('; ')}`)
    return readyAdded > 0 && !failures.length
  } catch (reason) {
    report(reason)
    return false
  } finally {
    sourceProgress.value = ''
    uploadingSources.value = false
    busy.value = false
  }
}

function onSourceFilesSelected(event: Event) {
  const input = event.target as HTMLInputElement
  if (input.files?.length) void addSources(input.files)
  input.value = ''
}

function onSourceDrop(event: DragEvent) {
  sourceDragging.value = false
  if (event.dataTransfer?.files?.length) void addSources(event.dataTransfer.files)
}

async function move(id: string, remove = false) {
  const p = current.value
  const c = conversations.value.find(item => item.id === id)
  if (!p || !c) return
  await moveDialog.value?.open(c, remove ? '' : p.id)
}

async function onMovedViaDialog() {
  moveId.value = ''
  conversationDetail.value = null
  saveConversation.value = ''
  saveTurn.value = ''
  message.value = bi('已更新对话所属项目。', 'Updated conversation project membership.')
  await refresh()
}

async function confirmMove() {
  const p = current.value
  const target = pendingMove.value
  if (!target || !p) return
  const { id, remove, source: sourceId } = target
  const c = conversations.value.find(item => item.id === id)
  if (!c || (memberships.value[id] || null) !== sourceId) {
    error.value = bi('会话归属已变化，请重新选择。', 'Chat membership changed. Select the chat again.')
    return
  }
  await act(async () => {
    const source = sourceId && sourceId !== p.id ? await projectsApi.detail(sourceId) : null
    await projectsApi.move(p.id, id, {
      expected_revision: p.revision,
      expected_conversation_revision: c.revision,
      expected_metadata_revision: c.metadata_revision,
      expected_source_project_id: sourceId,
      expected_source_revision: source?.revision ?? null,
    }, remove)
    moveId.value = ''
    conversationDetail.value = null
    saveConversation.value = ''
    saveTurn.value = ''
    message.value = remove ? bi('已将会话移出此项目。', 'Removed conversation from project.') : bi('已将会话归入此项目。', 'Added conversation to project.')
  })
}

watch(saveConversation, async id => {
  const token = ++conversationSelection
  conversationDetail.value = null
  saveTurn.value = ''
  if (!id) return
  try {
    const c = await api.detail(id)
    if (token === conversationSelection) {
      conversationDetail.value = c
      saveTurn.value = c.turns.find(t => t.response_status)?.turn_id || ''
    }
  } catch (e) {
    if (token === conversationSelection) report(e)
  }
})

async function saveSnapshot() {
  const p = current.value
  if (!p) return
  let savedId = ''
  await act(async () => {
    const s = await projectsApi.save(p, saveConversation.value, saveTurn.value, snapshotName.value.trim())
    savedId = s.id
    snapshotName.value = ''
    message.value = bi('已保存完整快照，原响应不会随重跑改变。', 'Full snapshot saved. Reruns will not overwrite it.')
  })
  if (savedId) await selectSnapshot(savedId)
}

async function selectSnapshot(id: string) {
  const p = current.value
  if (!p) return
  const token = ++snapshotToken
  try {
    const value = await projectsApi.snapshot(p.id, id)
    if (token !== snapshotToken || current.value?.id !== p.id) return
    snapshot.value = value
    renameName.value = value.name
    tool.value = ''
    await nextTick()
    if (token === snapshotToken) {
      snapshotPanel.value?.focus({ preventScroll: true })
      snapshotPanel.value?.scrollIntoView({ block: 'start' })
    }
  } catch (e) {
    if (token === snapshotToken) report(e)
  }
}

async function renameSnapshot() {
  const p = current.value
  const s = snapshot.value
  if (p && s) {
    await act(async () => {
      await projectsApi.renameSnapshot(p, s.id, renameName.value.trim())
      message.value = bi('快照名称已更新。', 'Snapshot name updated.')
    })
  }
}

async function compareSnapshots() {
  const p = current.value
  if (!p) return
  await act(async () => {
    const result = await projectsApi.compare(p.id, leftId.value, rightId.value, matchIds.value)
    if (current.value?.id === p.id) comparison.value = result
  })
}

async function downloadArchive() {
  const p = current.value
  if (!p) return
  if (archiveFormat.value >= 3 && knowledgeMode.value === 'full') await openConfirm('archive')
  else await act(() => exportProject(p, archiveFormat.value, knowledgeMode.value))
}

async function copyProjectId() {
  if (!current.value) return
  try {
    await navigator.clipboard.writeText(current.value.id)
    copiedId.value = true
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { copiedId.value = false }, 1800)
  } catch { /* Clipboard unavailable in non-secure contexts. */ }
}

async function openConfirm(kind: typeof confirmAction.value) {
  confirmAction.value = kind
  await nextTick()
  confirmDialog.value?.showModal()
}

async function executeConfirm() {
  const kind = confirmAction.value
  const p = current.value
  const s = snapshot.value
  if (!p) return
  confirmDialog.value?.close()
  confirmAction.value = ''
  if (kind === 'move') {
    await confirmMove()
  } else if (kind === 'archive') {
    await act(() => exportProject(p, archiveFormat.value, 'full', true))
  } else if (kind === 'snapshot-delete' && s) {
    await act(async () => {
      await projectsApi.deleteSnapshot(p, s.id)
      snapshot.value = null
      message.value = bi('已删除该快照，原会话记录仍可查看。', 'Snapshot deleted. Original conversation turns remain.')
    })
  } else if (kind === 'rerun' && s && selectedTool.value) {
    const [family, index] = tool.value.split(':')
    pending.value = {
      project: p.id,
      snapshot: s.id,
      payload: {
        family: family as RerunRequest['family'],
        result_index: Number(index),
        expected_revision: p.revision,
        client_request_id: crypto.randomUUID(),
        confirmed: true,
      },
    }
    await executePending()
  }
}

async function executePending() {
  const item = pending.value
  if (!item) return
  let nextSnapshotId = ''
  await act(async () => {
    try {
      const result = await projectsApi.rerun(item.project, item.snapshot, item.payload)
      pending.value = null
      message.value = bi(
        `重跑执行状态：${result.state}；数据状态：${result.response_status || '尚无响应'}。${result.snapshot_id ? '结果已独立保存，未调用模型。' : '本次没有可交付快照，请核对记录。'}`,
        `Rerun state: ${result.state}; status: ${result.response_status || 'no response'}. ${result.snapshot_id ? 'Saved as a new snapshot without invoking the LLM.' : 'No deliverable snapshot produced.'}`,
      )
      if (current.value?.id === item.project && result.snapshot_id) {
        nextSnapshotId = result.snapshot_id
      }
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 0) pending.value = null
      throw e
    }
  })
  if (nextSnapshotId) await selectSnapshot(nextSnapshotId)
}

async function downloadSource(doc: KnowledgeDocument) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const detail = await knowledgeApi.detail(doc.project_id, doc.id)
    const version = detail.versions.find(item => item.id === doc.current_version_id)
    if (!version?.content_available) throw new Error(bi('此版本的原文件不可用。', 'The source file for this version is unavailable.'))
    const blob = await originalContent(doc.project_id, doc.id, version)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = version.filename
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (reason) {
    report(reason)
  } finally {
    busy.value = false
  }
}

function navigate(to: string) {
  if (!busy.value) void router.push(to)
}

async function copyCiteCommand(citekey: string) {
  try {
    await navigator.clipboard.writeText(`\\citep{${citekey}}`)
    copiedCiteKey.value = citekey
    clearTimeout(citeCopyTimer)
    citeCopyTimer = setTimeout(() => { copiedCiteKey.value = '' }, 1800)
  } catch { /* Ignore clipboard denial */ }
}

function openPushPaperForLit(lit: LinkedLiteratureSummary) {
  void pushPaperDialog.value?.open([lit.literature_item_id], lit.title || lit.bibcode)
}

function onPushedToPaper(res: LiteraturePushToPaperResponse) {
  message.value = res.message
}

</script>

<template>
  <div v-show="activeTab !== 'overview'" class="project-sections">
    <StatusNotice v-if="error" :title="bi('项目操作未完成', 'Project Operation Incomplete')" :message="error" :code="errorCode" @dismiss="error = ''; errorCode = ''" />
    <SuccessToast v-model:message="message" />
    <p v-if="busy" class="processing" role="status">{{ sourceProgress || bi('正在处理…', 'Processing…') }}</p>
    <div v-if="pending" class="notice">
      <p>{{ bi('重跑请求尚未确认。', 'Rerun request is unconfirmed.') }}</p>
      <button type="button" :disabled="busy" @click="executePending">{{ bi('核对重跑状态', 'Check rerun status') }}</button>
    </div>
    <Transition name="drawer-tab" mode="out-in">
    <!-- TAB 2: Chats -->
    <div v-if="activeTab === 'chats'" key="chats" class="drawer-stack drawer-task-stack" role="region" :aria-label="bi('项目对话', 'Project Chats')">
      <section class="ui-card drawer-card">
        <div class="drawer-card-head">
          <div class="drawer-card-title">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14v10H9l-4 4zM8 9h8m-8 3h6" /></svg>
            <h3>{{ bi('项目内会话', 'Project Conversations') }}</h3>
            <span class="ui-pill ui-pill-neutral">{{ members.length }}</span>
          </div>
        </div>

        <div v-if="members.length > 3 || chatQuery" class="drawer-filter-bar">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
          <input v-model="chatQuery" type="search" :placeholder="bi('搜索项目内对话…', 'Filter project chats…')" :aria-label="bi('搜索项目内对话', 'Filter project chats')">
        </div>

        <div v-if="filteredMembers.length" class="drawer-chat-list">
          <div v-for="c in filteredMembers" :key="c.id" class="drawer-chat-row">
            <button type="button" class="drawer-chat-link" @click="navigate(`/conversations/${c.id}`)">
              <b :title="c.title">{{ c.title }}</b>
              <small>{{ formatShortDate(c.updated_at) }}</small>
            </button>
            <button type="button" class="drawer-inline-btn" :disabled="busy" @click="move(c.id, true)">
              <ProjectIcon name="move" />{{ bi('调整归属', 'Move chat') }}
            </button>
          </div>
        </div>
        <div v-else class="ui-empty-inline drawer-task-empty">
          <strong>{{ members.length ? bi('没有匹配的会话', 'No matching conversations') : bi('还没有会话', 'No conversations yet') }}</strong>
          <p>{{ members.length ? bi('试试换个关键词。', 'Try a different search term.') : bi('新建对话，或把已有会话归入这个项目。', 'Start a chat or add an existing conversation to this project.') }}</p>
        </div>

        <form v-if="movable.length" class="drawer-assign-strip" @submit.prevent="move(moveId)">
          <label class="sr-only" for="drawer-move-conversation">{{ bi('选择要加入的会话', 'Select conversation to add') }}</label>
          <UiSelect
            id="drawer-move-conversation"
            v-model="moveId"
            :aria-label="bi('选择要加入的会话', 'Select conversation to add')"
            :disabled="busy"
            :options="[
              { value: '', label: bi('将已有会话归入本项目…', 'Move existing chat into project…') },
              ...movable.map(c => ({ value: c.id, label: `${c.title}${memberships[c.id] ? bi('（从其他项目移动）', ' (from another project)') : bi('（独立对话）', ' (standalone)')}` })),
            ]"
          />
          <button type="submit" :disabled="busy || !moveId"><ProjectIcon name="move" />{{ bi('预览并移入', 'Preview & Move') }}</button>
        </form>
      </section>
    </div>

    <!-- TAB 3: Data, Knowledge Base, Tables -->
    <div v-else-if="activeTab === 'data'" key="data" class="drawer-stack" role="region" :aria-label="bi('资料与数据', 'Project Data')">
      <section v-if="!resource" class="ui-card drawer-card drawer-project-tables">
        <div class="drawer-card-head">
          <div class="drawer-card-title">
            <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M3 10h18M9 4v16" /></svg>
            <h3>{{ bi('已保存的项目数据表', 'Saved Project Tables') }}</h3>
            <span class="ui-pill ui-pill-neutral">{{ projectTables.length }}</span>
          </div>
          <button type="button" class="drawer-inline-btn" @click="router.push(resourceLink(current.id, 'tables'))">
            {{ bi('查看数据表', 'View tables') }}<ProjectIcon name="arrow" />
          </button>
        </div>
        <ul v-if="projectTables.length" class="drawer-source-list">
          <li v-for="ds in projectTables" :key="ds.id" class="drawer-source-item">
            <span class="ui-pill ui-pill-mono">{{ ds.version_label || 'TBL' }}</span>
            <div class="drawer-source-meta">
              <b>{{ ds.name }}</b>
              <small>{{ ds.row_count }}×{{ ds.column_count }}<template v-if="ds.coordinate_frame"> · {{ ds.coordinate_frame }}</template><template v-if="ds.ref_epoch"> · {{ ds.ref_epoch }}</template></small>
            </div>
            <button
              type="button"
              class="drawer-link-btn"
              @click="router.push(resourceLink(current.id, 'tables', ds.id))"
            >
              {{ bi('打开', 'Open') }}
            </button>
          </li>
        </ul>
        <p v-else class="ui-empty-inline">{{ bi('暂无已保存的项目数据表。在对话中点击「保存到项目」即可固化数据表版本。', 'No saved project tables yet. Save any table from chat to version it here.') }}</p>
      </section>

      <section
        id="knowledge"
        tabindex="-1"
        class="ui-card drawer-card drawer-knowledge-card"
        :class="{ 'is-dragging': sourceDragging }"
        @dragenter.prevent="sourceDragging = !busy"
        @dragover.prevent="sourceDragging = !busy"
        @dragleave.prevent="sourceDragging = false"
        @drop.prevent="onSourceDrop"
      >
        <div class="drawer-card-head">
          <div class="drawer-card-title">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2Z" /></svg>
            <h3>{{ bi('项目知识库', 'Project Knowledge Base') }}</h3>
            <span class="ui-pill ui-pill-neutral">{{ current.document_count }} {{ bi('份', 'docs') }}</span>
          </div>
          <div class="drawer-source-actions">
            <button v-if="!writingNote" type="button" class="drawer-inline-btn" :disabled="busy" @click="writingNote = true">
              <ProjectIcon name="paper" />{{ bi('写笔记', 'Write note') }}
            </button>
            <button type="button" class="drawer-inline-btn" :disabled="busy" @click="sourceFileInput?.click()">
              <ProjectIcon name="upload" />{{ bi('添加文件', 'Add files') }}
            </button>
          </div>
        </div>

        <form v-if="writingNote" class="project-form" @submit.prevent="saveNote">
          <label for="project-note-title">{{ bi('笔记标题', 'Note title') }}</label>
          <input id="project-note-title" v-model="noteTitle" required maxlength="80" :disabled="busy">
          <label for="project-note-body">{{ bi('笔记内容', 'Note content') }}</label>
          <textarea id="project-note-body" v-model="noteBody" required rows="5" :disabled="busy" :placeholder="bi('写下或粘贴项目背景、观测记录、分析方法…', 'Write or paste project context, observations or methods…')" />
          <div class="drawer-form-actions">
            <button type="button" :disabled="busy" @click="clearNote">{{ bi('取消', 'Cancel') }}</button>
            <button type="submit" class="button-primary" :disabled="busy || !noteTitle.trim() || !noteBody.trim()">{{ bi('保存到知识库', 'Save to knowledge base') }}</button>
          </div>
        </form>
        <input
          ref="sourceFileInput"
          type="file"
          multiple
          tabindex="-1"
          :aria-label="bi('选择知识库文件', 'Select source files')"
          accept=".pdf,.md,.markdown"
          class="sr-only"
          :disabled="busy"
          @change="onSourceFilesSelected"
        >

        <button
          v-if="!current.document_count && !writingNote"
          type="button"
          class="drawer-source-upload"
          :disabled="busy"
          @click="sourceFileInput?.click()"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15V4m-4 4 4-4 4 4M4 15v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" /></svg>
          <strong>{{ bi('点击或拖入项目资料', 'Click or drop PDF / Markdown files') }}</strong>
          <small>{{ bi('支持 PDF 和 Markdown，每个文件最多 20 MiB。', 'PDF or Markdown, up to 20 MiB per file.') }}</small>
        </button>
        <p v-else class="drawer-footnote">{{ bi('可继续拖入 PDF 或 Markdown，每份最多 20 MiB。', 'Drop more PDF or Markdown files, up to 20 MiB each.') }}</p>
        <ul v-if="documents.length" class="drawer-source-list">
          <li v-for="doc in documents" :key="doc.id" class="drawer-source-item">
            <span class="ui-file-badge">{{ docKind(doc.filename) }}</span>
            <div class="drawer-source-meta">
              <b :title="doc.metadata.title || doc.filename">{{ doc.metadata.title || doc.filename }}</b>
              <small v-if="doc.metadata.title && doc.metadata.title !== doc.filename">{{ doc.filename }}</small>
              <div v-if="doc.linked_literature" class="drawer-lit-strip">
                <button
                  type="button"
                  class="ui-pill ui-pill-ads ui-pill-mono drawer-lit-pill-btn"
                  :title="bi('在个人文献库中查看', 'Open in Literature Library')"
                  @click="navigate(`/literature/${encodeURIComponent(doc.linked_literature.literature_item_id)}`)"
                >
                  {{ doc.linked_literature.bibcode }} ↗
                </button>
                <button
                  type="button"
                  class="drawer-lit-chip"
                  @click="copyCiteCommand(doc.linked_literature.citekey)"
                >
                  {{ copiedCiteKey === doc.linked_literature.citekey ? bi('已复制 ✓', 'Copied ✓') : bi('复制 \\citep', 'Copy \\citep') }}
                </button>
                <button
                  type="button"
                  class="drawer-lit-chip is-accent"
                  @click="openPushPaperForLit(doc.linked_literature)"
                >
                  {{ bi('推送论文 .bib', 'Push to Paper') }}
                </button>
              </div>
            </div>
            <span class="tag" :class="{ error: doc.state === 'failed' || doc.state === 'unavailable', partial: doc.state === 'partial' }">{{ docStateLabels[doc.state] || doc.state }}</span>
            <button type="button" class="drawer-link-btn" :disabled="busy || doc.state === 'unavailable'" :aria-label="bi(`下载 ${doc.filename}`, `Download ${doc.filename}`)" @click="downloadSource(doc)">{{ bi('下载', 'Download') }}</button>
          </li>
        </ul>
      </section>
    </div>

    <!-- TAB 4: Experiments Ledger, Snapshots, Single-Tool Rerun & Comparison -->
    <div v-else-if="activeTab === 'experiments'" key="experiments" class="drawer-stack drawer-task-stack" :class="resource ? 'snapshot-stack' : 'experiment-stack'" role="region" :aria-label="bi('实验与成果', 'Experiments & Deliverables')">
      <section v-if="!resource" class="ui-card drawer-card">
        <div class="drawer-card-head">
          <div class="drawer-card-title">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3h6m-5 0v6l-5 9a2 2 0 0 0 1.7 3h10.6A2 2 0 0 0 19 18l-5-9V3" /></svg>
            <h3>{{ bi('统一实验台账', 'Unified Experiment Log') }}</h3>
            <span class="ui-pill ui-pill-success">{{ experimentDeliverables.length }} {{ bi('项成果', 'deliverables') }}</span>
            <span v-if="experimentDraftsOrFailures.length" class="ui-pill ui-pill-neutral">{{ experimentDraftsOrFailures.length }} {{ bi('条草稿/未完成', 'drafts/failed') }}</span>
          </div>
        </div>
        <ul v-if="experimentDeliverables.length" class="drawer-source-list experiment-list">
          <li v-for="exp in experimentDeliverables" :key="exp.key" class="drawer-source-item">
            <span class="ui-pill ui-pill-accent">{{ exp.kind }}</span>
            <div class="drawer-source-meta">
              <b :title="exp.title">{{ exp.title }}</b>
              <small>{{ exp.meta }}</small>
            </div>
          </li>
        </ul>
        <p v-else class="ui-empty-inline">{{ bi('暂无已完成的表分析、绘图、模拟或快照成果。', 'No completed deliverables recorded yet.') }}</p>
        <details v-if="experimentDraftsOrFailures.length" class="drawer-sub-disclosure">
          <summary>{{ bi(`草稿与未完成记录（${experimentDraftsOrFailures.length}）`, `Drafts & Failed Runs (${experimentDraftsOrFailures.length})`) }}</summary>
          <ul class="drawer-source-list experiment-list">
            <li v-for="exp in experimentDraftsOrFailures" :key="exp.key" class="drawer-source-item">
              <span class="ui-pill ui-pill-neutral">{{ exp.kind }}</span>
              <div class="drawer-source-meta">
                <b :title="exp.title">{{ exp.title }}</b>
                <small>{{ exp.meta }}</small>
              </div>
            </li>
          </ul>
        </details>
      </section>

      <section id="snapshots" tabindex="-1" class="ui-card drawer-card">
        <div class="drawer-card-head">
          <div class="drawer-card-title">
            <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="7" width="16" height="13" rx="2" /><path d="M8 7V4h8v3M9 13h6" /></svg>
            <h3>{{ bi('命名快照', 'Named Snapshots') }}</h3>
          </div>
          <span class="ui-pill ui-pill-neutral">{{ current.snapshots.length }} / 100</span>
        </div>

        <div v-if="current.snapshots.length" class="drawer-snapshot-list">
          <div v-for="s in current.snapshots" :key="s.id" class="snapshot-row" :class="{ selected: snapshot?.id === s.id }">
            <button type="button" :aria-label="bi(`查看快照 ${s.name}`, `View snapshot ${s.name}`)" @click="selectSnapshot(s.id)">
              <div class="drawer-snapshot-top">
                <b>{{ s.name }}</b>
                <span class="tag">{{ s.status }}</span>
                <span v-if="s.provenance === 'imported_unverified'" class="ui-pill ui-pill-warning">{{ bi('导入 · 未认证', 'Imported · Unverified') }}</span>
              </div>
              <small>{{ formatShortDate(s.created_at) }} · <code>{{ s.id.slice(0, 8) }}</code></small>
            </button>
          </div>
        </div>
        <div v-else class="ui-empty-inline drawer-task-empty">
          <ProjectIcon name="snapshot" />
          <strong>{{ bi('还没有快照', 'No snapshots yet') }}</strong>
          <p>{{ bi('保存一条完整查询结果，后续重跑不会覆盖这份快照。', 'Save a complete query result. Future reruns won’t overwrite the snapshot.') }}</p>
        </div>
      </section>

      <section class="ui-card drawer-card drawer-task-form-card">
        <div class="drawer-card-head">
          <div class="drawer-card-title">
            <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v8m-4-4h8" /></svg>
            <h3>{{ bi('新建快照', 'New Snapshot') }}</h3>
          </div>
        </div>
        <form class="project-form drawer-task-form" @submit.prevent="saveSnapshot">
          <label for="drawer-save-conversation">{{ bi('来源会话', 'Conversation') }}</label>
          <UiSelect
            id="drawer-save-conversation"
            v-model="saveConversation"
            :aria-label="bi('来源会话', 'Source conversation')"
            :options="[
              { value: '', label: bi('选择会话', 'Select conversation') },
              ...snapshotSourceChats.map(c => ({ value: c.id, label: memberships[c.id] ? c.title : `${c.title}${bi('（独立对话）', ' (standalone)')}` })),
            ]"
          />
          <label for="drawer-save-turn">{{ bi('完整查询结果', 'Turn Result') }}</label>
          <UiSelect
            id="drawer-save-turn"
            v-model="saveTurn"
            :aria-label="bi('完整查询结果', 'Turn Result')"
            :options="[
              { value: '', label: bi('选择查询结果', 'Select query turn') },
              ...deliverable.map(t => ({ value: t.turn_id, label: `${t.message.slice(0, 50)} · ${formatShortDate(t.received_at)}` })),
            ]"
          />
          <label for="drawer-snapshot-name">{{ bi('快照名称', 'Snapshot Name') }}</label>
          <input id="drawer-snapshot-name" v-model="snapshotName" maxlength="100" :placeholder="bi('例如：M45 Gaia DR3 5′ 样本', 'e.g., M45 Gaia DR3 5′ sample')">
          <div class="drawer-task-actions">
            <small v-if="!members.length">{{ bi('项目里有会话和完整查询结果后，即可保存。', 'Add a conversation with a complete query result to save a snapshot.') }}</small>
            <button type="submit" class="button-primary" :disabled="busy || !saveTurn || !snapshotName.trim()">
              <ProjectIcon name="snapshot" />{{ bi('保存完整快照', 'Save Snapshot') }}
            </button>
          </div>
        </form>
      </section>

      <section v-if="snapshot" ref="snapshotPanel" tabindex="-1" class="ui-card drawer-card">
        <div class="drawer-card-head">
          <div style="min-width: 0;">
            <h3 class="ui-card-title">{{ bi('当前快照：', 'Snapshot: ') }}{{ snapshot.name }}</h3>
            <code class="drawer-sha">SHA-256 {{ snapshot.sha256 }}</code>
          </div>
        </div>
        <div class="drawer-snapshot-actions">
          <button type="button" class="button-primary" :aria-controls="resource ? 'snapshot-preview' : 'workbench-results'" @click="$emit('inspect-snapshot', snapshot)">{{ resource ? bi('查看快照数据', 'View snapshot data') : bi('在结果栏查看数据', 'Inspect in Results Panel') }}</button>
          <button
            v-if="snapshot.response?.gaia_results?.length"
            type="button"
            class="button-secondary"
            :disabled="busy"
            @click="convertSnapshotToTable"
          >
            {{ bi('快照转项目表', 'Convert to Table') }}
          </button>
        </div>
        <p v-if="!snapshot.conversation_id" class="small muted">{{ bi('原会话已移出项目或删除；完整响应副本仍保留。', 'Original chat was moved or deleted; full snapshot copy remains intact.') }}</p>
        <form class="inline-form" @submit.prevent="renameSnapshot">
          <label class="sr-only" for="drawer-rename-snapshot">{{ bi('修改快照名称', 'Rename snapshot') }}</label>
          <input id="drawer-rename-snapshot" v-model="renameName" maxlength="100">
          <button type="submit" :disabled="busy || !renameName.trim()">{{ bi('快照改名', 'Rename') }}</button>
          <button type="button" :disabled="busy" class="button-danger" @click="openConfirm('snapshot-delete')">{{ bi('删除快照', 'Delete') }}</button>
        </form>
        <details class="drawer-sub-disclosure">
          <summary>{{ bi('原始来源与软件版本', 'Origin & Software Versions') }}</summary>
          <pre class="drawer-pre">{{ format({ origin: snapshot.origin, software: snapshot.software, provenance: snapshot.provenance }) }}</pre>
        </details>
        <div class="project-form">
          <label for="drawer-rerun-tool">{{ bi('选择单条工具查询重跑', 'Select Tool Query to Rerun') }}</label>
          <UiSelect
            id="drawer-rerun-tool"
            v-model="tool"
            :aria-label="bi('选择单条工具查询重跑', 'Select Tool Query to Rerun')"
            :options="[
              { value: '', label: bi('选择查询，先核对参数', 'Select a query to verify parameters') },
              ...tools.map(t => ({ value: t.value, label: t.label })),
            ]"
          />
          <template v-if="selectedTool">
            <pre class="drawer-pre">{{ format({ parameters: selectedTool.parameters, source: selectedTool.source }) }}</pre>
            <p v-if="tool.startsWith('gaia:')" class="notice">{{ bi('Gaia 重跑沿用已记录的实际坐标与参数，不重新解析天体名称。历史来源时间见上方；需要重新解析时请返回对话独立查询 SIMBAD。', 'Gaia reruns reuse logged coordinates and bounds without re-resolving object names via SIMBAD.') }}</p>
            <button type="button" class="button-primary" :disabled="busy || !!pending" @click="openConfirm('rerun')">{{ bi('核对并重跑单条查询', 'Confirm & Rerun Tool') }}</button>
          </template>
        </div>
      </section>

      <details v-if="current.snapshots.length >= 2" class="ui-card drawer-disclosure-card">
        <summary>{{ bi('比较两份快照', 'Compare Two Snapshots') }}</summary>
        <div class="project-form">
          <div class="compare-selectors">
            <label>{{ bi('左侧快照', 'Left Snapshot') }}<UiSelect v-model="leftId" :aria-label="bi('左侧快照', 'Left Snapshot')" :options="[{ value: '', label: bi('选择快照', 'Select snapshot') }, ...current.snapshots.map(s => ({ value: s.id, label: `${s.name} · ${s.id.slice(0, 8)}` }))]" /></label>
            <label>{{ bi('右侧快照', 'Right Snapshot') }}<UiSelect v-model="rightId" :aria-label="bi('右侧快照', 'Right Snapshot')" :options="[{ value: '', label: bi('选择快照', 'Select snapshot') }, ...current.snapshots.map(s => ({ value: s.id, label: `${s.name} · ${s.id.slice(0, 8)}` }))]" /></label>
          </div>
          <label class="match-identifiers"><input v-model="matchIds" type="checkbox">{{ bi('按精确 source_id / bibcode 比较交付编号', 'Match exact source_id / bibcode identifiers') }}</label>
          <button type="button" :disabled="busy || !leftId || !rightId" @click="compareSnapshots">{{ bi('比较已存快照', 'Compare Snapshots') }}</button>
          <div v-if="comparison" class="comparison">
            <p v-for="warning in comparison.warnings" :key="warning" class="notice">{{ warning }}</p>
            <div class="comparison-columns">
              <details open><summary>{{ bi('左侧条件、状态与来源', 'Left Query, Status & Origin') }}</summary><pre class="drawer-pre">{{ format(comparison.left) }}</pre></details>
              <details open><summary>{{ bi('右侧条件、状态与来源', 'Right Query, Status & Origin') }}</summary><pre class="drawer-pre">{{ format(comparison.right) }}</pre></details>
            </div>
            <details open><summary>{{ bi('结构化字段差异', 'Structured Differences') }} ({{ comparison.differences.length }})</summary><pre class="drawer-pre">{{ format(comparison.differences) }}</pre></details>
            <details><summary>{{ bi('交集与独有编号', 'Shared & Unique Identifiers') }}</summary><pre class="drawer-pre">{{ format(comparison.identifiers) }}</pre></details>
          </div>
        </div>
      </details>

      <details v-if="current.reruns.length" class="ui-card drawer-disclosure-card">
        <summary>{{ bi('直接重跑记录', 'Direct Rerun History') }} · {{ current.reruns.length }} {{ bi('条', 'items') }}</summary>
        <div class="project-form">
          <article v-for="r in current.reruns" :key="r.id" class="rerun-row">
            <span class="tag">{{ r.state }}</span> {{ r.family }} · {{ bi('数据状态', 'Status') }} {{ r.response_status || bi('尚无响应', 'None') }} · <time>{{ r.created_at }}</time>
            <p v-if="r.error" class="notice danger">{{ r.error.message }} · {{ r.error.code }}</p>
            <button v-if="r.snapshot_id" type="button" @click="selectSnapshot(r.snapshot_id)">{{ bi('查看重跑新快照', 'View Rerun Snapshot') }}</button>
            <details><summary>{{ bi('实际参数与记录编号', 'Parameters & Record ID') }}</summary><pre class="drawer-pre">{{ format(r) }}</pre></details>
          </article>
        </div>
      </details>
    </div>

    <!-- TAB 5: Settings, Instructions, Offline Export & Lifecycle -->
    <section v-else-if="activeTab === 'settings' && editingSettings" key="research-editor" class="drawer-stack settings-stack" aria-labelledby="research-editor-title">
      <header class="research-editor-head">
        <button type="button" class="drawer-link-btn" :disabled="busy" @click="emit('edit-settings', false)">
          <ProjectIcon name="arrow" />{{ bi('返回设置', 'Back to settings') }}
        </button>
        <h3 id="research-editor-title">{{ bi('编辑研究设置', 'Edit research settings') }}</h3>
      </header>
      <form class="project-form drawer-edit-form" @submit.prevent="updateProject">
        <label for="drawer-project-name">{{ bi('项目名称', 'Project Name') }}</label>
        <input id="drawer-project-name" v-model="editName" maxlength="100" required :disabled="busy">

        <label for="drawer-project-summary">{{ bi('研究简介（仅展示，不发给模型）', 'Research Summary (display only)') }}</label>
        <input id="drawer-project-summary" v-model="editDescription" maxlength="400" :disabled="busy">

        <div class="drawer-field-head">
          <label for="drawer-project-inst">{{ bi('长期指令（自动带入项目内每次对话）', 'Long-Term Instructions (injected into project chats)') }}</label>
          <span class="drawer-char-count">{{ editInstructions.length }}/2000</span>
        </div>
        <textarea
          id="drawer-project-inst"
          v-model="editInstructions"
          maxlength="2000"
          rows="6"
          :placeholder="bi('写明坐标参考系、筛选口径、单位约定或回答格式…', 'Specify coordinate frame, selection cuts, unit conventions, or output format…')"
          :disabled="busy"
        />

        <label>{{ bi('记忆范围', 'Memory Scope') }}</label>
        <UiSelect v-model="editMemoryScope" :options="memoryScopeOptions" :disabled="busy" :aria-label="bi('项目记忆范围', 'Project memory scope')" />

        <div class="drawer-form-actions drawer-task-actions">
          <button type="button" :disabled="busy" @click="emit('edit-settings', false)">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="button-primary" :disabled="busy || !editName.trim()">{{ bi('保存修改', 'Save') }}</button>
        </div>
      </form>
    </section>
    <div v-else-if="activeTab === 'settings'" key="settings" class="drawer-stack drawer-task-stack settings-stack" role="region" :aria-label="bi('项目设置', 'Project Settings')">
      <section class="setting-group">
        <h3><ProjectIcon name="paper" />{{ bi('研究设置', 'Research settings') }}</h3>
        <div class="setting-fields">
          <p v-if="instructionsNeedsReview" class="notice warning">
            {{ bi('此项目的长期指令由旧版「项目说明」自动迁入，建议点击「编辑设置」区分展示简介与发给模型的指令。', 'Instructions were migrated from legacy project description. Click Edit to separate display summary from model instructions.') }}
          </p>
          <div class="drawer-meta-row">
            <span>{{ bi('记忆范围', 'Memory Scope') }}</span>
            <b>{{ memoryScopeLabel(current.memory_scope) }}</b>
            <button type="button" class="drawer-inline-btn" :disabled="busy" @click="emit('edit-settings', true)">
              <ProjectIcon name="paper" />{{ bi('编辑设置', 'Edit') }}
            </button>
          </div>
          <div v-if="current.description" class="drawer-meta-row">
            <span>{{ bi('研究简介', 'Summary') }}</span>
            <b>{{ current.description }}</b>
          </div>
          <div class="drawer-meta-row">
            <span>{{ bi('长期指令', 'Instructions') }}</span>
            <div class="drawer-instructions-body">{{ hasInstructions ? current.instructions : bi('未设置', 'Not set') }}</div>
          </div>
        </div>
      </section>

      <section class="setting-group">
        <h3><ProjectIcon name="download" />{{ bi('资料导出', 'Export') }}</h3>
        <div class="setting-fields">
          <div class="project-form drawer-task-form export-options">
            <label v-if="archiveFormat >= 3" class="small">
              {{ bi('文献原文', 'Source Files') }}
              <UiSelect
                v-model="knowledgeMode"
                :aria-label="bi('原文导出方式', 'Source files archive mode')"
                :options="knowledgeModeOptions"
              />
            </label>
            <label class="small">
              {{ bi('导出格式', 'Export format') }}
              <UiSelect
                v-model="archiveFormat"
                :aria-label="bi('项目导出格式', 'Project archive format')"
                :options="archiveFormatOptions"
              />
            </label>
          </div>
          <details class="export-preview">
            <summary>{{ bi('查看导出清单', 'View file list') }} · {{ bi('仅供离线保存，无法恢复导入', 'Offline use only, cannot be restored') }}</summary>
            <div v-if="loadingManifest" class="small muted">{{ bi('正在生成导出清单预览…', 'Generating export manifest…') }}</div>
            <div v-else-if="exportManifest" class="export-manifest-box">
              <div class="export-manifest-col">
                <strong>{{ bi('包含文件', 'Included files') }}</strong>
                <ul>
                  <li v-for="file in exportManifest.included_files" :key="String(file.filename)" :title="String(file.label || '')">
                    <code>{{ String(file.filename || file.label) }}</code>
                    <span v-if="file.item_count !== undefined">{{ file.item_count }}</span>
                  </li>
                </ul>
              </div>
              <div v-if="exportManifest.omitted_items?.length" class="export-manifest-col">
                <strong>{{ bi('未包含', 'Excluded') }}</strong>
                <ul>
                  <li v-for="item in exportManifest.omitted_items" :key="String(item.kind)" :title="String(item.export_hint || '')">
                    <span>{{ String(item.label || item.kind) }}</span><span v-if="item.count !== undefined">{{ item.count }}</span>
                  </li>
                </ul>
              </div>
            </div>
          </details>
          <div class="drawer-task-actions">
            <button type="button" class="drawer-inline-btn" :disabled="busy" @click="router.push(resourceLink(current.id, 'tables'))">{{ bi('查看分析表', 'View tables') }}</button>
            <button type="button" class="drawer-inline-btn" :disabled="busy" @click="router.push(resourceLink(current.id, 'compute'))">{{ bi('查看模拟结果', 'View simulations') }}</button>
            <button type="button" class="button-primary" :disabled="busy" @click="downloadArchive">
              <ProjectIcon name="download" />{{ bi('导出项目资料 ZIP', 'Download Project ZIP') }}
            </button>
          </div>
        </div>
      </section>

      <section class="setting-group">
        <h3><ProjectIcon name="settings" />{{ bi('项目信息', 'Project details') }}</h3>
        <div class="setting-fields">
          <div class="project-facts">
            <div class="drawer-meta-row">
              <span>{{ bi('项目编号', 'Project ID') }}</span>
              <button type="button" class="drawer-copy-id" :title="current.id" @click="copyProjectId">
                <code>{{ current.id.slice(0, 12) }}…</code>
                <span>{{ copiedId ? bi('已复制', 'Copied') : bi('复制', 'Copy') }}</span>
              </button>
            </div>
            <div class="drawer-meta-row">
              <span>{{ bi('来源属性', 'Provenance') }}</span>
              <b>{{ current.provenance === 'imported_unverified' ? bi('导入 · 未认证', 'Imported · Unverified') : bi('本地创建', 'Created Locally') }}</b>
            </div>
            <div class="drawer-meta-row">
              <span>{{ bi('修订版本', 'Revision') }}</span>
              <b>r{{ current.revision }}</b>
            </div>
          </div>
          <div class="drawer-lifecycle-actions">
            <button type="button" class="button-secondary" :disabled="busy" @click="archiveCurrentProject">
              <ProjectIcon name="archive" />{{ bi('归档项目（可随时恢复）', 'Archive Project (Reversible)') }}
            </button>
            <button type="button" class="button-danger" :disabled="busy" @click="projectDeleteDialog?.open(current)">
              <ProjectIcon name="trash" />{{ bi('永久删除项目', 'Permanently Delete Project') }}
            </button>
          </div>
        </div>
      </section>

      <div class="drawer-brand-attribution">
        <BrandMark variant="emblem" :size="28" />
        <div class="drawer-brand-copy">
          <strong>{{ bi(BRAND.productName, BRAND.productNameEn) }} v{{ BRAND.version }} · {{ BRAND.institute.zhName }}</strong>
          <small>{{ BRAND.institute.enName }}</small>
          <div class="drawer-brand-links">
            <a :href="BRAND.institute.url" target="_blank" rel="noopener noreferrer">{{ bi('学院官网 ↗', 'Institute ↗') }}</a>
            <button type="button" class="drawer-link-btn" @click="navigate('/settings?section=language')">{{ bi('语言与品牌说明 →', 'Language & Brand →') }}</button>
          </div>
        </div>
      </div>
    </div>
    </Transition>
  </div>
  <Teleport to="body">
    <dialog ref="confirmDialog" class="project-dialog" @close="confirmAction = ''" @cancel="confirmAction = ''">
      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2>{{ confirmAction === 'move' ? bi('确认移动对话？', 'Move chat?') : confirmAction === 'archive' ? bi('导出含文献原文的项目资料？', 'Export archive with full source files?') : confirmAction === 'rerun' ? bi('确认执行这条工具查询？', 'Confirm tool rerun?') : bi('删除这份命名快照？', 'Delete this snapshot?') }}</h2>
        </div>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="closeDialogWithMotion(confirmDialog)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>
      <form class="project-form" @submit.prevent="executeConfirm">
        <template v-if="confirmAction === 'move' && pendingMove">
          <p>{{ pendingMove.title }}</p>
          <p>{{ pendingMove.source ? projectsStore.labelFor(pendingMove.source) : bi('未归属项目', 'Unassigned') }} → {{ pendingMove.remove ? bi('未归属项目', 'Unassigned') : current?.name }}</p>
          <p v-if="pendingMove.source">{{ bi('表和绘图留在原项目。相关证据链接将失效，项目记忆暂停，摘要和待确认记忆将清除。', 'Tables and plots stay in the original project. Related evidence links become invalid, project memories pause, and the chat summary and pending memories are removed.') }}</p>
        </template>
        <template v-else-if="confirmAction === 'archive'">
          <p>{{ bi(`将复制 ${current?.document_count || 0} 份文档、${current?.document_version_count || 0} 个版本，原文件合计 ${current?.document_bytes || 0} 字节，连同项目记录写入 ZIP。文件将包含你的文献原文，请自行管理下载副本。`, `This will copy ${current?.document_count || 0} document(s) and ${current?.document_version_count || 0} version(s) (${current?.document_bytes || 0} bytes) into the ZIP archive. Manage downloaded files carefully.`) }}</p>
        </template>
        <template v-else-if="confirmAction === 'rerun'">
          <p>{{ bi('将按下列参数访问真实数据源，保存新的查询结果和快照。旧响应不覆盖；本操作不调用语言模型，断线不代表取消。', 'This executes the logged query against the live data source and saves a new snapshot without invoking an LLM or overwriting prior results.') }}</p>
          <pre class="drawer-pre">{{ format(selectedTool) }}</pre>
        </template>
        <p v-else>{{ bi('只删除这份快照，原会话记录仍可查看。', 'Deletes only this snapshot; the original conversation turns remain.') }}</p>
        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialogWithMotion(confirmDialog)">{{ bi('取消', 'Cancel') }}</button>
          <button
            :disabled="busy"
            :class="confirmAction === 'snapshot-delete' ? 'button-danger' : 'button-primary'"
            type="submit"
          >
            {{ confirmAction === 'move' ? bi('确认移动', 'Move chat') : confirmAction === 'archive' ? bi('确认导出全部原文', 'Export All Sources') : confirmAction === 'rerun' ? bi('确认访问数据源并重跑', 'Confirm & Rerun') : bi('确认删除', 'Delete') }}
          </button>
        </div>
      </form>
    </dialog>

    <ProjectDeleteDialog ref="projectDeleteDialog" @deleted="emit('deleted', $event)" @busy="busy = $event" />
    <MoveConversationDialog ref="moveDialog" @moved="onMovedViaDialog" />
    <LiteraturePushPaperDialog ref="pushPaperDialog" @pushed="onPushedToPaper" />
  </Teleport>
</template>

<style scoped>
.project-sections { min-width: 0; }

.drawer-task-stack .drawer-card {
  gap: 12px;
}

.drawer-task-stack .drawer-card-title svg {
  color: var(--accent);
}

.drawer-task-empty {
  display: grid;
  gap: 4px;
  padding: 12px 14px;
  text-align: center;
}

.drawer-card > .ui-empty-inline {
  flex: 1;
  align-content: center;
  margin: 0;
  padding: var(--space-4) var(--space-3);
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}

.drawer-task-empty .project-icon {
  width: 32px;
  height: 32px;
  margin-bottom: 6px;
  color: var(--accent);
}

.drawer-task-empty strong {
  color: var(--ink);
  font-size: 13px;
}

.drawer-task-empty p,
.drawer-task-description {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.55;
}

.drawer-task-form-card {
  border-block-start-color: color-mix(in srgb, var(--accent) 26%, var(--line));
}

.drawer-task-form {
  margin: 0;
}

.drawer-task-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px 12px;
  padding-block-start: 6px;
}

.drawer-task-actions small {
  flex: 1 1 180px;
  color: var(--muted);
}

.drawer-stack {
  display: flex;
  flex-direction: column;
  gap: var(--gutter);
}

.drawer-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: clamp(16px, 2cqi, 24px);
  border-radius: calc(var(--radius-card) + 4px);
  border-color: var(--line);
}

.drawer-card:target {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft), var(--shadow-card);
}

.drawer-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.drawer-card-title {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}

.drawer-card-title svg {
  width: 32px;
  height: 32px;
  padding: 7px;
  border-radius: var(--radius-control);
  background: var(--accent-soft);
  flex: none;
  fill: none;
  stroke: var(--accent);
  stroke-width: 1.75;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.drawer-card-title h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--ink);
}

.drawer-stack :is(.drawer-inline-btn, .drawer-assign-strip > button, .drawer-lifecycle-actions > button, .drawer-task-actions > button) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  padding: 6px 13px;
  border-radius: var(--radius-control);
  font-size: 12.5px;
  font-weight: 550;
  line-height: 1.4;
  max-width: 100%;
}

.drawer-stack button .project-icon {
  width: 16px;
  height: 16px;
}

.drawer-stack .drawer-inline-btn {
  background: var(--surface-subtle);
  border: 1px solid var(--line-strong);
  box-shadow: none;
}

.drawer-stack .drawer-inline-btn:hover:enabled {
  color: var(--accent);
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent) 38%, var(--line));
}

.drawer-stack .drawer-inline-btn:active:enabled {
  box-shadow: inset 0 1px 3px var(--line);
}

.research-editor-head {
  display: flex;
  align-items: center;
  gap: 16px;
  border-bottom: 1px solid var(--line-strong);
  padding-block: 8px 14px;
}
.research-editor-head h3 { margin: 0; font-size: 16px; }
.research-editor-head button { display: inline-flex; align-items: center; gap: 6px; }
.research-editor-head .project-icon { transform: rotate(180deg); }
.drawer-edit-form {
  margin: var(--space-5) auto 0;
  max-width: 880px;
  width: 100%;
}

.drawer-field-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.drawer-char-count {
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.drawer-form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 4px;
}

.drawer-instructions-body {
  max-height: 12em;
  overflow: auto;
  color: var(--ink);
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.drawer-footnote {
  margin: 0;
  font-size: 11.5px;
  color: var(--muted);
  line-height: 1.55;
}

.drawer-knowledge-card.is-dragging {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 24%, transparent);
}

.drawer-source-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.experiment-list {
  max-height: min(40vh, 360px);
  overflow: auto;
}

.drawer-source-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
}

.drawer-source-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
}

.drawer-source-upload {
  display: grid;
  justify-items: center;
  gap: 6px;
  padding: 16px;
  border: 0;
  border-radius: var(--radius-control);
  background: var(--surface-tint);
  box-shadow: none;
}

.drawer-source-upload svg {
  width: 20px;
  height: 20px;
  fill: none;
  stroke: var(--accent);
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.drawer-source-upload small {
  color: var(--muted);
}

.drawer-source-meta {
  display: grid;
  gap: 2px;
  flex: 1;
  min-width: 0;
}

.drawer-source-meta b {
  font-size: 12.5px;
  font-weight: 550;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.drawer-source-meta small {
  font-size: 11px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.drawer-lit-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 4px;
}

.drawer-lit-pill-btn {
  cursor: pointer;
  border: 0;
  font-size: 10.5px;
  padding: 2px 7px;
}

.drawer-lit-chip {
  padding: 2px 7px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  font-size: 11px;
  font-weight: 550;
  cursor: pointer;
}

.drawer-lit-chip.is-accent {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
}

.drawer-link-btn {
  padding: 4px 8px;
  min-height: 28px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--accent);
  font-size: 12px;
  font-weight: 550;
  box-shadow: none;
  transform: none;
}

.drawer-link-btn:hover {
  background: var(--accent-soft);
  border: 0;
  box-shadow: none;
  transform: none;
}

.drawer-snapshot-list {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--line);
  border-radius: 10px;
  max-height: min(45vh, 420px);
  overflow: auto;
}

.snapshot-row { flex: none; }

.drawer-snapshot-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.drawer-sha {
  display: block;
  margin-top: 4px;
  font-size: 11px;
  color: var(--muted);
  overflow-wrap: anywhere;
}

.drawer-snapshot-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.drawer-sub-disclosure {
  padding-top: 8px;
  border-top: 1px solid var(--line);
}

.drawer-sub-disclosure summary {
  cursor: pointer;
  font-size: 12.5px;
  font-weight: 550;
  color: var(--accent);
}

.drawer-disclosure-card {
  padding: 14px 16px;
}

.drawer-disclosure-card summary {
  cursor: pointer;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
}

.drawer-pre {
  max-height: 240px;
  overflow: auto;
  font-size: 11.5px;
}

.drawer-filter-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 10px;
  height: 36px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-control, 8px);
  background: var(--paper);
}

.drawer-filter-bar svg {
  width: 15px;
  height: 15px;
  flex: none;
  fill: none;
  stroke: var(--muted);
  stroke-width: 1.8;
}

.drawer-filter-bar input {
  flex: 1;
  min-width: 0;
  border: 0;
  background: transparent;
  color: var(--ink);
  font-size: 12.5px;
  outline: none;
}

.drawer-chat-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.drawer-chat-row {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 50px;
  min-height: 50px;
  padding: 4px 6px 4px 10px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--surface-tint);
}

.drawer-chat-link {
  display: grid;
  gap: 2px;
  flex: 1;
  min-width: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ink);
  text-align: left;
  box-shadow: none;
  transform: none;
}

.drawer-chat-link:hover {
  border: 0;
  background: transparent;
  color: var(--accent);
  box-shadow: none;
  transform: none;
}

.drawer-chat-link b {
  font-size: 12.5px;
  font-weight: 550;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.drawer-chat-link small {
  font-size: 11px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.drawer-chat-row .drawer-inline-btn { flex: none; }

.drawer-assign-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--line);
}

.drawer-assign-strip .ui-select {
  flex: 1;
  min-width: 0;
}

.drawer-assign-strip > button {
  flex: none;
  min-height: 36px;
}

.drawer-stack.settings-stack {
  display: block;
  padding-inline: clamp(4px, 2cqi, 24px);
}

.setting-group {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
  padding-block: var(--space-5);
  border-bottom: 1px solid var(--line-strong);
}

.setting-group:first-child { padding-top: var(--space-2); }
.setting-group h3 {
  display: flex;
  align-items: center;
  align-self: start;
  gap: 9px;
  font-size: 16px;
  margin: 4px 0;
}
.setting-group h3 .project-icon { color: var(--accent); }
.setting-fields, .project-facts {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
  min-width: 0;
}
.drawer-meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px 14px;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.drawer-meta-row > span { color: var(--muted); }
.setting-fields > .drawer-meta-row > span { min-width: 6em; }
.drawer-meta-row > :nth-child(2) { flex: 1; min-width: 0; }
.project-facts .drawer-meta-row > :nth-child(2) { flex: initial; }
.drawer-meta-row b { font-weight: 550; }
.export-options {
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
}
.export-options label { display: grid; gap: 6px; min-width: 0; }
.export-preview summary { cursor: pointer; font-size: 13px; color: var(--accent); }
.export-preview[open] summary { margin-bottom: 12px; }
.setting-fields .drawer-task-actions,
.setting-fields .drawer-lifecycle-actions { justify-content: flex-end; padding-top: 0; }
@container project-page (min-width: 780px) {
  .setting-group { grid-template-columns: 20% minmax(0, 1fr); }
  .export-options { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .project-facts { display: flex; align-items: baseline; flex-wrap: wrap; gap: 12px 32px; }
}
@container project-page (max-width: 520px) {
  .setting-fields > .drawer-meta-row > :nth-child(2) { flex-basis: 55%; }
  .setting-fields .drawer-task-actions,
  .setting-fields .drawer-lifecycle-actions { justify-content: flex-start; }
}

.drawer-copy-id {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 28px;
  min-height: 28px;
  padding: 0 9px;
  font-size: 11.5px;
}

.drawer-brand-attribution {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-block: var(--space-4);
}

.drawer-brand-copy {
  display: grid;
  flex: 1;
  gap: 2px;
  min-width: 0;
}

.drawer-brand-copy strong {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.4;
}

.drawer-brand-copy small {
  font-size: 11px;
  color: var(--muted);
  line-height: 1.35;
}

.drawer-brand-links {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 4px;
}
@container project-page (min-width: 780px) {
  .drawer-brand-copy { grid-template-columns: minmax(0, 1fr) auto; }
  .drawer-brand-links { grid-area: 1 / 2 / 3 / 3; margin-top: 0; }
}

.drawer-brand-links a {
  font-size: 11.5px;
  font-weight: 550;
  color: var(--brand-institute, var(--accent));
  text-decoration: none;
}

.drawer-brand-links a:hover {
  text-decoration: underline;
}

.drawer-delete-btn {
  justify-self: start;
  margin-top: 4px;
}

.drawer-tab-enter-active {
  transition: opacity 220ms var(--ease-out, ease), transform 260ms var(--ease-out, cubic-bezier(0.16, 1, 0.3, 1));
}

.drawer-tab-leave-active {
  transition: opacity 130ms var(--ease-exit, ease), transform 140ms var(--ease-exit, ease);
}

.drawer-tab-enter-from {
  opacity: 0;
  transform: translate3d(0, 8px, 0);
}

.drawer-tab-leave-to {
  opacity: 0;
  transform: translate3d(0, -6px, 0);
}

@container project-page (min-width: 800px) {
  .drawer-stack {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: stretch;
  }
  .drawer-stack > :only-child,
  .drawer-stack > .drawer-project-tables,
  .drawer-stack > .drawer-knowledge-card,
  .snapshot-stack > :nth-child(n+3),
  .experiment-stack > :first-child,
  .experiment-stack > :nth-child(n+4) { grid-column: 1 / -1; }

}

@container project-page (min-width: 960px) {
  .drawer-task-form-card .drawer-task-form {
    display: grid;
    grid-template-columns: minmax(90px, 24%) minmax(0, 1fr);
    align-items: center;
    gap: 14px 10px;
  }
  .drawer-task-form-card .drawer-task-actions { grid-column: 1 / -1; }
}

.drawer-card, .drawer-card-head > * { min-width: 0; }
.drawer-card-head, .drawer-source-actions { flex-wrap: wrap; }
.export-manifest-box {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 185px), 1fr));
  gap: 16px;
  font-size: 12.5px;
}
.export-manifest-col ul {
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
  display: grid;
  gap: 4px;
}
.export-manifest-col li {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  overflow-wrap: anywhere;
  line-height: 1.55;
}
.export-manifest-col li > span:nth-child(2) {
  flex: none;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.drawer-lifecycle-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 6px;
}
@container project-page (max-width: 480px) {
  .drawer-card { padding: var(--space-3); }
  .drawer-card-head { align-items: flex-start; }
  .drawer-assign-strip { display: grid; grid-template-columns: minmax(0, 1fr); }
  .drawer-source-item { flex-wrap: wrap; }
}
:root[data-motion="reduced"] .drawer-tab-enter-active,
:root[data-motion="reduced"] .drawer-tab-leave-active { transition: none; }
@media (prefers-reduced-motion: reduce) {
  .drawer-tab-enter-active, .drawer-tab-leave-active { transition: none; }
}
</style>
