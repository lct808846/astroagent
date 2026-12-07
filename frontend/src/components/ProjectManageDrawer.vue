<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import ResultPanel from './ResultPanel.vue'
import StatusNotice from './StatusNotice.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'
import { api, ApiError } from '../api'
import { knowledgeApi, originalContent, uploadDocument } from '../api/knowledge'
import { exportProject, projectsApi } from '../api/projects'
import { BRAND } from '../i18n/brand'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import { useWorkbench } from '../stores/workbench'
import BrandMark from './BrandMark.vue'
import LiteraturePushPaperDialog from './LiteraturePushPaperDialog.vue'
import type {
  Comparison,
  Conversation,
  ConversationDetail,
  KnowledgeDocument,
  LinkedLiteratureSummary,
  LiteraturePushToPaperResponse,
  ProjectDetail,
  RerunRequest,
  Snapshot,
  Turn,
} from '../types'

export type DrawerTab = 'context' | 'snapshots' | 'manage'

const MAX_SOURCE_BYTES = 20 * 1024 * 1024

withDefaults(defineProps<{
  canInspectInWorkbench?: boolean
}>(), {
  canInspectInWorkbench: false,
})

const emit = defineEmits<{
  deleted: [projectId: string]
  updated: [projectId: string]
  'inspect-snapshot': [snapshot: Snapshot]
}>()

const router = useRouter()
const projectsStore = useProjects()
const workbenchStore = useWorkbench()
const { intlLocale, bi } = useI18n()

const isOpen = ref(false)
const activeProjectId = ref('')
const activeTab = ref<DrawerTab>('context')
const current = ref<ProjectDetail | null>(null)
const documents = ref<KnowledgeDocument[]>([])
const conversations = ref<Conversation[]>([])
const memberships = ref<Record<string, string>>({})
const snapshot = ref<Snapshot | null>(null)
const inlineResultOpen = ref(false)

const loading = ref(false)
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
const editingInfo = ref(false)
const editName = ref('')
const editDescription = ref('')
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
  { value: 'full', label: bi('完整备份（含全部原文）', 'Full archive (includes all source files)') },
])
const pending = ref<{ project: string; snapshot: string; payload: RerunRequest } | null>(null)

const confirmDialog = ref<HTMLDialogElement | null>(null)
const confirmAction = ref<'project-delete' | 'snapshot-delete' | 'rerun' | 'archive' | ''>('')
const sourceFileInput = ref<HTMLInputElement | null>(null)
const panelRef = ref<HTMLElement | null>(null)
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

const isDefaultCurrent = computed(() => !!current.value && current.value.id === projectsStore.defaultProjectId)
const projectDisplayName = computed(() => current.value ? (isDefaultCurrent.value ? bi('个人空间（默认）', 'Personal Space (Default)') : current.value.name) : bi('科研项目', 'Research Project'))
const hasInstructions = computed(() => !!(current.value?.description || '').trim())
const members = computed(() => conversations.value.filter(c => memberships.value[c.id] === current.value?.id))
const filteredMembers = computed(() => {
  const term = chatQuery.value.trim().toLowerCase()
  if (!term) return members.value
  return members.value.filter(c => c.title.toLowerCase().includes(term))
})
const movable = computed(() => conversations.value.filter(c => memberships.value[c.id] !== current.value?.id))
const deliverable = computed(() => conversationDetail.value?.turns.filter(t => t.response_status) || [])

const tools = computed(() => {
  const response = snapshot.value?.response
  if (!response) return []
  return [
    ...(response.results || []).map((r, i) => ({ value: `simbad:${i}`, label: `SIMBAD ${r.object_name}`, parameters: { object_name: r.object_name }, source: r.source })),
    ...(response.literature_results || []).map((r, i) => ({ value: `ads:${i}`, label: bi(`ADS 第${i + 1}次检索`, `ADS Query #${i + 1}`), parameters: { query: r.query, rows: r.rows, start: r.start, sort: r.sort }, source: r.source })),
    ...(response.gaia_results || []).map((r, i) => ({ value: `gaia:${i}`, label: bi(`Gaia DR3 第${i + 1}次查询`, `Gaia DR3 Query #${i + 1}`), parameters: r.query, source: r.source })),
  ]
})
const selectedTool = computed(() => tools.value.find(t => t.value === tool.value))
const snapshotTurn = computed<Turn | null>(() => snapshot.value ? {
  conversation_id: snapshot.value.project_id,
  turn_id: snapshot.value.id,
  client_request_id: snapshot.value.id,
  revision: 1,
  message: snapshot.value.name,
  received_at: snapshot.value.created_at,
  execution_status: 'completed',
  trace_status: 'not_recorded',
  response: snapshot.value.response,
} : null)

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

function resetState() {
  clearNote()
  editingInfo.value = false
  chatQuery.value = ''
  moveId.value = ''
  saveConversation.value = ''
  saveTurn.value = ''
  snapshotName.value = ''
  renameName.value = ''
  conversationDetail.value = null
  leftId.value = ''
  rightId.value = ''
  matchIds.value = false
  comparison.value = null
  tool.value = ''
  snapshot.value = null
  inlineResultOpen.value = false
  pending.value = null
  error.value = ''
  errorCode.value = ''
  message.value = ''
  sourceDragging.value = false
}

async function refresh(targetSnapshotId?: string) {
  const id = activeProjectId.value
  if (!id) return
  const token = ++loadToken
  loading.value = !current.value || current.value.id !== id
  try {
    const [all, mapping, detail, docs] = await Promise.all([
      api.list(),
      projectsApi.memberships(),
      projectsApi.detail(id),
      knowledgeApi.list(id).catch(reason => {
        if (token === loadToken) report(reason)
        return null
      }),
      projectsStore.load(true).catch(() => undefined),
    ])
    if (token !== loadToken) return
    conversations.value = all
    memberships.value = mapping
    current.value = detail
    documents.value = docs ?? []
    editName.value = detail.name
    editDescription.value = detail.description || ''
    if (docs) projectsStore.setSourceCount(detail.id, docs.filter(d => d.state === 'ready' || d.state === 'partial').length)
    const wantedSnapshot = isDefaultCurrent.value ? '' : targetSnapshotId || (snapshot.value && detail.snapshots.some(s => s.id === snapshot.value?.id) ? snapshot.value.id : '')
    if (wantedSnapshot && detail.snapshots.some(s => s.id === wantedSnapshot)) {
      await selectSnapshot(wantedSnapshot, false)
    } else if (snapshot.value && !detail.snapshots.some(s => s.id === snapshot.value?.id)) {
      snapshot.value = null
      inlineResultOpen.value = false
    }
  } catch (e) {
    if (token === loadToken) report(e)
  } finally {
    if (token === loadToken) loading.value = false
  }
}

async function open(
  projectId: string,
  tab: DrawerTab = 'context',
  options?: { snapshotId?: string; promptDelete?: boolean },
) {
  if (!projectId) return
  const projectChanged = activeProjectId.value !== projectId
  activeProjectId.value = projectId
  activeTab.value = projectId === projectsStore.defaultProjectId ? 'context' : options?.snapshotId ? 'snapshots' : tab
  if (projectChanged) {
    current.value = null
    documents.value = []
    resetState()
  } else {
    error.value = ''
    errorCode.value = ''
    message.value = ''
  }
  isOpen.value = true
  await nextTick()
  panelRef.value?.focus({ preventScroll: true })
  await refresh(options?.snapshotId)
  if (options?.promptDelete && current.value && !isDefaultCurrent.value) {
    await openConfirm('project-delete')
  }
}

function close() {
  if (busy.value) return
  confirmDialog.value?.close()
  confirmAction.value = ''
  isOpen.value = false
}

function onGlobalKeydown(event: KeyboardEvent) {
  if (!isOpen.value) return
  if (event.key === 'Escape' && !confirmDialog.value?.open && !busy.value) {
    event.preventDefault()
    close()
  }
}

onMounted(() => {
  window.addEventListener('keydown', onGlobalKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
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
    if (isOpen.value && activeProjectId.value) {
      await refresh()
      emit('updated', activeProjectId.value)
    }
  } catch (e) {
    report(e)
  } finally {
    busy.value = false
  }
}

function beginEditInstructions() {
  if (!current.value || busy.value) return
  editName.value = current.value.name
  editDescription.value = current.value.description || ''
  editingInfo.value = true
}

async function updateProject() {
  const p = current.value
  if (!p) return
  await act(async () => {
    await projectsApi.update(p, editName.value.trim(), editDescription.value)
    editingInfo.value = false
    message.value = bi('项目名称与指令已更新，项目内对话将自动生效。', 'Project name and instructions updated; active in all project chats.')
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
    emit('updated', project.id)
    if (readyAdded) message.value = bi(`已添加并解析 ${readyAdded} 份项目知识，项目对话可引用这些资料。`, `Added and parsed ${readyAdded} knowledge source(s) for project chats.`)
    if (failures.length) error.value = bi(`部分来源未成功添加：${failures.join('；')}`, `Some sources failed: ${failures.join('; ')}`)
    return readyAdded > 0 && !failures.length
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

async function startChatInProject() {
  const p = current.value
  if (!p || busy.value) return
  busy.value = true
  error.value = ''
  errorCode.value = ''
  try {
    const created = await projectsStore.startConversationDetail(p.id)
    workbenchStore.preparedConversation = { ...created, turns: [] }
    void workbenchStore.refreshList().catch(() => undefined)
    isOpen.value = false
    await router.push(`/conversations/${created.id}`)
  } catch (e) {
    report(e)
  } finally {
    busy.value = false
  }
}

async function move(id: string, remove = false) {
  const p = current.value
  const c = conversations.value.find(item => item.id === id)
  if (!p || !c) return
  const sourceId = memberships.value[id] || null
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

async function selectSnapshot(id: string, showSnapshotTab = true) {
  const p = current.value
  if (!p) return
  const token = ++snapshotToken
  try {
    const value = await projectsApi.snapshot(p.id, id)
    if (token !== snapshotToken || current.value?.id !== p.id) return
    snapshot.value = value
    renameName.value = value.name
    tool.value = ''
    if (showSnapshotTab) activeTab.value = 'snapshots'
  } catch (e) {
    if (token === snapshotToken) report(e)
  }
}

function inspectInWorkbench() {
  if (!snapshot.value) return
  emit('inspect-snapshot', snapshot.value)
  isOpen.value = false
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
  if (kind === 'archive') {
    await act(() => exportProject(p, archiveFormat.value, 'full', true))
  } else if (kind === 'project-delete') {
    busy.value = true
    error.value = ''
    errorCode.value = ''
    try {
      const deletedId = p.id
      await projectsApi.delete(p)
      projectsStore.removeLocal(deletedId)
      current.value = null
      snapshot.value = null
      isOpen.value = false
      emit('deleted', deletedId)
    } catch (e) {
      report(e)
    } finally {
      busy.value = false
    }
  } else if (kind === 'snapshot-delete' && s) {
    await act(async () => {
      await projectsApi.deleteSnapshot(p, s.id)
      snapshot.value = null
      inlineResultOpen.value = false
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

function navigateAndClose(to: string) {
  if (busy.value) return
  isOpen.value = false
  void router.push(to)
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

defineExpose({ open, close })
</script>

<template>
  <Teleport to="body">
    <Transition name="project-drawer">
      <div v-if="isOpen" class="project-drawer-backdrop" @click.self="close">
        <aside
          ref="panelRef"
          class="project-drawer-panel"
          role="dialog"
          aria-modal="true"
          :aria-label="bi(`管理项目：${projectDisplayName}`, `Manage Project: ${projectDisplayName}`)"
          tabindex="-1"
        >
          <header class="project-drawer-head">
            <div class="project-drawer-title-group">
              <span class="project-drawer-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24"><path d="M3 7V5a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z" /></svg>
              </span>
              <div class="project-drawer-title-copy">
                <div class="project-drawer-title-row">
                  <h2 :title="projectDisplayName">{{ projectDisplayName }}</h2>
                  <span v-if="current?.provenance === 'imported_unverified'" class="ui-pill ui-pill-warning">{{ bi('导入 · 未认证', 'Imported · Unverified') }}</span>
                  <button
                    v-if="current && !isDefaultCurrent"
                    type="button"
                    class="drawer-inline-btn"
                    :disabled="busy"
                    @click="navigateAndClose(`/papers?project=${encodeURIComponent(current.id)}`)"
                  >
                    {{ bi('论文协作 →', 'Papers →') }}
                  </button>
                </div>
              </div>
            </div>
            <button type="button" class="dialog-close" :aria-label="bi('关闭项目管理面板', 'Close project panel')" :disabled="busy" @click="close">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
            </button>
          </header>

          <div v-if="current && !isDefaultCurrent" class="project-drawer-tabs">
            <div class="ui-segmented" role="tablist" :aria-label="bi('项目管理分组', 'Project sections')">
              <button type="button" role="tab" :aria-selected="activeTab === 'context'" @click="activeTab = 'context'">
                <span>{{ bi('指令与知识', 'Instructions & Knowledge') }}</span>
              </button>
              <button type="button" role="tab" :aria-selected="activeTab === 'snapshots'" @click="activeTab = 'snapshots'">
                <span>{{ bi('快照与复核', 'Snapshots & Rerun') }}</span>
              </button>
              <button type="button" role="tab" :aria-selected="activeTab === 'manage'" @click="activeTab = 'manage'">
                <span>{{ bi('会话与备份', 'Chats & Backup') }}</span>
              </button>
            </div>
          </div>

          <div class="project-drawer-body">
            <StatusNotice v-if="error" :title="bi('项目操作未完成', 'Project Operation Incomplete')" :message="error" :code="errorCode" @dismiss="error = ''; errorCode = ''" />
            <p v-if="message" class="notice info" role="status">{{ message }}</p>
            <p v-if="loading && !current" class="processing" role="status">{{ bi('正在读取项目配置与关联记录…', 'Loading project configuration and records…') }}</p>
            <p v-if="busy" class="processing" role="status">{{ sourceProgress || bi('正在处理，请稍候。不会自动重复提交。', 'Processing, please wait. Will not auto-resubmit.') }}</p>
            <div v-if="pending" class="notice">
              <p>{{ bi('重跑请求尚未确认。先核对项目记录，断线不会取消后台查询。', 'Rerun request is unconfirmed. Check project records; disconnects do not cancel background queries.') }}</p>
              <button type="button" :disabled="busy" @click="executePending">{{ bi('用原请求编号核对重跑', 'Verify with original request ID') }}</button>
            </div>
            <p v-if="current?.provenance === 'imported_unverified'" class="notice warning">
              {{ bi('导入来源未经认证。归档哈希只验证包内完整性；历史查询结果不会因导入而重新执行。', 'Imported provenance is unverified. Archive hashes check package integrity only; historical results are never re-executed on import.') }}
            </p>

            <template v-if="current">
              <Transition name="drawer-tab" mode="out-in">
              <div v-if="isDefaultCurrent || activeTab === 'context'" key="context" class="drawer-stack" :role="isDefaultCurrent ? 'region' : 'tabpanel'" :aria-label="bi('指令与知识', 'Instructions & Knowledge')">
                <section class="ui-card drawer-card">
                  <div class="drawer-card-head">
                    <div class="drawer-card-title">
                      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20h9M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z" /></svg>
                      <h3>{{ bi('项目指令', 'Project Instructions') }}</h3>
                      <span class="ui-pill" :class="hasInstructions ? 'ui-pill-success' : 'ui-pill-neutral'">{{ hasInstructions ? bi('已生效', 'Active') : bi('未设置', 'Unset') }}</span>
                    </div>
                    <button v-if="!editingInfo" type="button" class="drawer-inline-btn" :disabled="busy" @click="beginEditInstructions">
                      {{ hasInstructions ? bi('编辑', 'Edit') : bi('添加指令', 'Add instructions') }}
                    </button>
                  </div>

                  <form v-if="editingInfo" class="project-form drawer-edit-form" @submit.prevent="updateProject">
                    <label for="drawer-project-name">{{ bi('项目名称', 'Project Name') }}</label>
                    <input id="drawer-project-name" v-model="editName" maxlength="100" required :disabled="busy">
                    <div class="drawer-field-head">
                      <label for="drawer-project-desc">{{ bi('项目指令与研究背景', 'Instructions & Research Context') }}</label>
                      <span class="drawer-char-count">{{ editDescription.length }}/2000</span>
                    </div>
                    <textarea
                      id="drawer-project-desc"
                      v-model="editDescription"
                      maxlength="2000"
                      rows="6"
                      :placeholder="bi('例如：聚焦 M45 疏散星团，默认优先 Gaia DR3 与 2020 年后文献，回答先给关键统计与单位口径…', 'e.g., Focus on M45 open cluster, prioritize Gaia DR3 & post-2020 literature, include uncertainties & units…')"
                      :disabled="busy"
                    />
                    <div class="drawer-form-actions">
                      <button type="button" :disabled="busy" @click="editingInfo = false">{{ bi('取消', 'Cancel') }}</button>
                      <button type="submit" class="button-primary" :disabled="busy || !editName.trim()">{{ bi('保存修改', 'Save') }}</button>
                    </div>
                  </form>
                  <template v-else>
                    <div v-if="hasInstructions" class="drawer-instructions-body">{{ current.description }}</div>
                    <p class="drawer-footnote">{{ bi('项目内的对话会自动使用这些指令。', 'These instructions apply to chats in this project.') }}</p>
                  </template>
                </section>

                <section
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
                      <button v-if="!writingNote" type="button" class="drawer-inline-btn" :disabled="busy" @click="writingNote = true">{{ bi('写笔记', 'Write note') }}</button>
                      <button type="button" class="drawer-inline-btn" :disabled="busy" @click="sourceFileInput?.click()">{{ bi('添加文件', 'Add files') }}</button>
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
                            @click="navigateAndClose(`/literature/${encodeURIComponent(doc.linked_literature.literature_item_id)}`)"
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

              <!-- TAB 2: Snapshots, Single-Tool Rerun & Comparison -->
              <div v-else-if="activeTab === 'snapshots'" key="snapshots" class="drawer-stack drawer-task-stack" role="tabpanel" :aria-label="bi('快照与复核', 'Snapshots & Rerun')">
                <section class="ui-card drawer-card">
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
                  <div v-else class="drawer-task-empty">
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
                    <label for="drawer-save-conversation">{{ bi('项目内会话', 'Conversation') }}</label>
                    <UiSelect
                      id="drawer-save-conversation"
                      v-model="saveConversation"
                      :aria-label="bi('项目内会话', 'Conversation')"
                      :options="[
                        { value: '', label: bi('选择会话', 'Select conversation') },
                        ...members.map(c => ({ value: c.id, label: c.title })),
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
                    <input id="drawer-snapshot-name" v-model="snapshotName" maxlength="100" :placeholder="bi('例如：M45 Gaia DR3 5′ 基线样本', 'e.g., M45 Gaia DR3 5′ baseline sample')">
                    <div class="drawer-task-actions">
                      <small v-if="!members.length">{{ bi('项目里有会话和完整查询结果后，即可保存。', 'Add a conversation with a complete query result to save a snapshot.') }}</small>
                      <button type="submit" class="button-primary" :disabled="busy || !saveTurn || !snapshotName.trim()">{{ bi('保存完整快照', 'Save Snapshot') }}</button>
                    </div>
                  </form>
                </section>

                <section v-if="snapshot" class="ui-card drawer-card">
                  <div class="drawer-card-head">
                    <div style="min-width: 0;">
                      <h3 class="ui-card-title">{{ bi('当前快照：', 'Snapshot: ') }}{{ snapshot.name }}</h3>
                      <code class="drawer-sha">SHA-256 {{ snapshot.sha256 }}</code>
                    </div>
                  </div>
                  <div class="drawer-snapshot-actions">
                    <button v-if="canInspectInWorkbench" type="button" class="button-primary" @click="inspectInWorkbench">{{ bi('在结果栏查看数据', 'Inspect in Results Panel') }}</button>
                    <button v-else type="button" class="button-secondary" @click="inlineResultOpen = !inlineResultOpen">{{ inlineResultOpen ? bi('收起数据预览', 'Hide Data Preview') : bi('展开数据预览', 'Show Data Preview') }}</button>
                  </div>
                  <div v-if="!canInspectInWorkbench && inlineResultOpen" class="drawer-inline-result">
                    <ResultPanel
                      :turn="snapshotTurn"
                      :historical="true"
                      :heading="snapshot.name"
                      :artifact-path="`/api/v1/projects/${snapshot.project_id}/snapshots/${snapshot.id}/artifacts`"
                    />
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

              <!-- TAB 3: Conversations, Backup Export & Project Governance -->
              <div v-else key="manage" class="drawer-stack drawer-task-stack" role="tabpanel" :aria-label="bi('会话与备份', 'Chats & Backup')">
                <section class="ui-card drawer-card">
                  <div class="drawer-card-head">
                    <div class="drawer-card-title">
                      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14v10H9l-4 4zM8 9h8m-8 3h6" /></svg>
                      <h3>{{ bi('项目内会话', 'Project Conversations') }}</h3>
                      <span class="ui-pill ui-pill-neutral">{{ members.length }}</span>
                    </div>
                    <button type="button" class="drawer-inline-btn" :disabled="busy" @click="startChatInProject">{{ bi('＋ 新建对话', '+ New Chat') }}</button>
                  </div>

                  <div v-if="members.length > 3" class="drawer-filter-bar">
                    <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
                    <input v-model="chatQuery" type="search" :placeholder="bi('搜索项目内对话…', 'Filter project chats…')" :aria-label="bi('搜索项目内对话', 'Filter project chats')">
                  </div>

                  <div v-if="filteredMembers.length" class="drawer-chat-list">
                    <div v-for="c in filteredMembers" :key="c.id" class="drawer-chat-row">
                      <button type="button" class="drawer-chat-link" @click="navigateAndClose(`/conversations/${c.id}`)">
                        <b :title="c.title">{{ c.title }}</b>
                        <small>{{ formatShortDate(c.updated_at) }}</small>
                      </button>
                      <button type="button" class="drawer-chat-remove" :disabled="busy" @click="move(c.id, true)">{{ bi('移出', 'Remove') }}</button>
                    </div>
                  </div>
                  <div v-else class="drawer-task-empty">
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
                        ...movable.map(c => ({ value: c.id, label: `${c.title}${memberships[c.id] ? bi('（从其他项目移动）', ' (from another project)') : bi('（未归属项目）', ' (unassigned)')}` })),
                      ]"
                    />
                    <button type="submit" :disabled="busy || !moveId">{{ bi('加入项目', 'Add') }}</button>
                  </form>
                </section>

                <section class="ui-card drawer-card">
                  <div class="drawer-card-head">
                    <div class="drawer-card-title">
                      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v14H4zM9 9h6m-3 0v6m-2-2 2 2 2-2" /></svg>
                      <h3>{{ bi('项目备份', 'Project Backup') }}</h3>
                    </div>
                    <span class="ui-pill ui-pill-neutral">ZIP</span>
                  </div>
                  <p class="drawer-task-description">{{ bi('打包会话、快照、知识库与实验记录，可在「设置 → 数据管理」中恢复。', 'Bundle chats, snapshots, knowledge sources, and runs for offline safekeeping.') }}</p>
                  <div class="project-form drawer-task-form">
                    <label class="small">
                      {{ bi('备份格式', 'Archive Format') }}
                      <UiSelect
                        v-model="archiveFormat"
                        :aria-label="bi('项目备份格式', 'Project archive format')"
                        :options="archiveFormatOptions"
                      />
                    </label>
                    <label v-if="archiveFormat >= 3" class="small">
                      {{ bi('文献原文', 'Source Files') }}
                      <UiSelect
                        v-model="knowledgeMode"
                        :aria-label="bi('文献原文备份方式', 'Source files archive mode')"
                        :options="knowledgeModeOptions"
                      />
                    </label>
                    <div class="drawer-task-actions">
                      <button type="button" class="button-primary" :disabled="busy" @click="downloadArchive">{{ bi('导出项目备份 ZIP', 'Download Project ZIP') }}</button>
                    </div>
                  </div>
                </section>

                <section class="ui-card-subtle drawer-card">
                  <div class="drawer-card-head">
                    <div class="drawer-card-title">
                      <h3>{{ bi('项目元信息与管理', 'Project Metadata & Attribution') }}</h3>
                    </div>
                  </div>
                  <div class="drawer-meta-body">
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
                    <div class="drawer-brand-attribution">
                      <BrandMark variant="emblem" :size="28" />
                      <div class="drawer-brand-copy">
                        <strong>{{ bi(BRAND.productName, BRAND.productNameEn) }} v{{ BRAND.version }} · {{ BRAND.institute.zhName }}</strong>
                        <small>{{ BRAND.institute.enName }}</small>
                        <div class="drawer-brand-links">
                          <a :href="BRAND.institute.url" target="_blank" rel="noopener noreferrer">{{ bi('学院官网 ↗', 'Institute ↗') }}</a>
                          <button type="button" class="drawer-link-btn" @click="navigateAndClose('/settings?section=language')">{{ bi('语言与品牌说明 →', 'Language & Brand →') }}</button>
                        </div>
                      </div>
                    </div>
                    <button v-if="!isDefaultCurrent" type="button" class="button-danger drawer-delete-btn" :disabled="busy" @click="openConfirm('project-delete')">
                      {{ bi('删除项目', 'Delete Project') }}
                    </button>
                  </div>
                </section>
              </div>
              </Transition>
            </template>
          </div>
        </aside>
      </div>
    </Transition>

    <dialog ref="confirmDialog" class="project-dialog" @close="confirmAction = ''" @cancel="confirmAction = ''">
      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2>{{ confirmAction === 'archive' ? bi('导出含文献原文的完整备份？', 'Export archive with full source files?') : confirmAction === 'rerun' ? bi('确认执行这条工具查询？', 'Confirm tool rerun?') : confirmAction === 'project-delete' ? bi('删除这个科研项目？', 'Delete this research project?') : bi('删除这份命名快照？', 'Delete this snapshot?') }}</h2>
        </div>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="closeDialogWithMotion(confirmDialog)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>
      <form class="project-form" @submit.prevent="executeConfirm">
        <template v-if="confirmAction === 'archive'">
          <p>{{ bi(`将复制 ${current?.document_count || 0} 份文档、${current?.document_version_count || 0} 个版本，原文件合计 ${current?.document_bytes || 0} 字节，连同项目记录写入 ZIP。文件将包含你的文献原文，请自行管理下载副本。`, `This will copy ${current?.document_count || 0} document(s) and ${current?.document_version_count || 0} version(s) (${current?.document_bytes || 0} bytes) into the ZIP archive. Manage downloaded files carefully.`) }}</p>
        </template>
        <template v-else-if="confirmAction === 'rerun'">
          <p>{{ bi('将按下列参数访问真实数据源，保存新的查询结果和快照。旧响应不覆盖；本操作不调用语言模型，断线不代表取消。', 'This executes the logged query against the live data source and saves a new snapshot without invoking an LLM or overwriting prior results.') }}</p>
          <pre class="drawer-pre">{{ format(selectedTool) }}</pre>
        </template>
        <p v-else-if="confirmAction === 'project-delete'">{{ bi(`将删除此项目、${current?.rag_answer_count || 0} 条文献问答、命名快照、重跑记录、${current?.workflow_count || 0} 次科研流程、${current?.link_count || 0} 条关联以及知识库原文与索引；会话及其中的消息将移至个人空间。`, `Deletes this project, ${current?.rag_answer_count || 0} Q&A answer(s), snapshots, reruns, ${current?.workflow_count || 0} workflow(s), ${current?.link_count || 0} link(s), and knowledge files. Conversations return to Personal Space.`) }}</p>
        <p v-else>{{ bi('只删除这份快照，原会话记录仍可查看。', 'Deletes only this snapshot; the original conversation turns remain.') }}</p>
        <div class="project-actions">
          <button type="button" :disabled="busy" @click="closeDialogWithMotion(confirmDialog)">{{ bi('取消', 'Cancel') }}</button>
          <button :disabled="busy" :class="confirmAction === 'project-delete' || confirmAction === 'snapshot-delete' ? 'button-danger' : 'button-primary'" type="submit">
            {{ confirmAction === 'archive' ? bi('确认导出全部原文', 'Export All Sources') : confirmAction === 'rerun' ? bi('确认访问数据源并重跑', 'Confirm & Rerun') : bi('确认删除', 'Delete') }}
          </button>
        </div>
      </form>
    </dialog>

    <LiteraturePushPaperDialog ref="pushPaperDialog" @pushed="onPushedToPaper" />
  </Teleport>
</template>

<style scoped>
.project-drawer-backdrop {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  justify-content: flex-end;
  background: rgb(15 24 36 / 34%);
  -webkit-backdrop-filter: blur(4px);
  backdrop-filter: blur(4px);
}

.project-drawer-panel {
  display: flex;
  flex-direction: column;
  width: min(620px, 100vw);
  height: 100dvh;
  max-height: 100dvh;
  border-left: 1px solid var(--line-strong);
  background: var(--surface-float, var(--surface-card));
  box-shadow: var(--shadow-float, var(--shadow-card-hover));
  color: var(--ink);
  outline: none;
}

.project-drawer-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 18px 20px 14px;
  border-bottom: 1px solid var(--line);
}

.project-drawer-title-group {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  min-width: 0;
  flex: 1;
}

.project-drawer-icon {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  flex: 0 0 38px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--accent) 26%, var(--line));
  background: var(--accent-soft);
  color: var(--accent);
}

.project-drawer-icon svg {
  width: 19px;
  height: 19px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.project-drawer-title-copy {
  min-width: 0;
  flex: 1;
}

.project-drawer-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.project-drawer-title-row h2 {
  margin: 0;
  font-size: 16.5px;
  font-weight: 600;
  color: var(--ink);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.project-drawer-tabs {
  flex: none;
  padding: 10px 20px;
  border-bottom: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-tint) 60%, transparent);
}

.project-drawer-tabs .ui-segmented {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  width: 100%;
}

.project-drawer-tabs [role="tab"] {
  white-space: normal;
}

.project-drawer-body {
  flex: 1 1 0;
  min-height: 0;
  overflow: auto;
  -webkit-overflow-scrolling: touch;
  padding: 16px 20px 28px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.project-drawer-body > * {
  flex-shrink: 0;
}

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
  border-radius: var(--radius-card);
  background: color-mix(in srgb, var(--accent) 5%, var(--surface-subtle));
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
  gap: 14px;
}

.drawer-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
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
  gap: 8px;
  min-width: 0;
}

.drawer-card-title svg {
  width: 16px;
  height: 16px;
  flex: none;
  fill: none;
  stroke: var(--accent);
  stroke-width: 1.75;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.drawer-card-title h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
}

.drawer-inline-btn {
  height: 30px;
  min-height: 30px;
  padding: 0 11px;
  font-size: 12px;
  border-radius: var(--radius-control, 8px);
}

.drawer-edit-form {
  margin-top: 2px;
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
  overflow: hidden;
}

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

.drawer-inline-result {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px;
  background: var(--surface-evidence, var(--surface-tint));
  max-height: 420px;
  overflow: auto;
}

.drawer-inline-result :deep(.results-panel) {
  display: block;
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

.drawer-chat-remove {
  flex: none;
  height: 28px;
  min-height: 28px;
  padding: 0 10px;
  font-size: 11.5px;
}

.drawer-assign-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--line);
}

.drawer-assign-strip select {
  flex: 1;
  min-width: 0;
  height: 36px;
}

.drawer-assign-strip button {
  flex: none;
  height: 36px;
  min-height: 36px;
}

.drawer-meta-body {
  display: grid;
  gap: 8px;
}

.drawer-meta-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 12.5px;
  padding: 6px 0;
  border-bottom: 1px solid var(--line);
}

.drawer-meta-row span {
  color: var(--muted);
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
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--brand-institute, var(--accent)) 22%, var(--line));
  background: color-mix(in srgb, var(--brand-institute-soft, var(--accent-soft)) 58%, transparent);
}

.drawer-brand-copy {
  display: grid;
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

.project-drawer-enter-active {
  transition: opacity 240ms var(--ease-out, ease);
}

.project-drawer-leave-active {
  transition: opacity 190ms var(--ease-exit, ease);
}

.project-drawer-enter-active .project-drawer-panel {
  transition: transform 320ms var(--ease-spring, cubic-bezier(0.22, 1.12, 0.36, 1));
}

.project-drawer-leave-active .project-drawer-panel {
  transition: transform 200ms var(--ease-exit, cubic-bezier(0.4, 0, 0.2, 1));
}

.project-drawer-enter-from,
.project-drawer-leave-to {
  opacity: 0;
}

.project-drawer-enter-from .project-drawer-panel,
.project-drawer-leave-to .project-drawer-panel {
  transform: translate3d(36px, 0, 0);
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

@media (max-width: 680px) {
  .project-drawer-backdrop {
    align-items: flex-end;
    justify-content: stretch;
  }

  .project-drawer-panel {
    width: 100%;
    height: 92dvh;
    max-height: 92dvh;
    border-left: 0;
    border-top: 1px solid var(--line-strong);
    border-radius: 20px 20px 0 0;
  }

  .project-drawer-head {
    padding: 14px 16px 12px;
  }

  .project-drawer-tabs {
    padding: 8px 14px;
  }

  .project-drawer-body {
    padding: 14px 14px max(24px, env(safe-area-inset-bottom));
  }

  .project-drawer-enter-from .project-drawer-panel,
  .project-drawer-leave-to .project-drawer-panel {
    transform: translateY(32px);
  }

}

@media (prefers-reduced-motion: reduce) {
  .project-drawer-enter-active,
  .project-drawer-leave-active,
  .project-drawer-enter-active .project-drawer-panel,
  .project-drawer-leave-active .project-drawer-panel {
    transition: none;
  }
}
</style>
