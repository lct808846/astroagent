<script setup lang="ts">
import { maxDocumentBytes } from '../documentLimits'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, defineAsyncComponent, nextTick, ref, shallowRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { knowledgeApi, originalContent } from '../api/knowledge'
import { literatureApi } from '../api/literature'
import type { LiteratureItem, LiteratureKnowledgeLinkItem } from '../types'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const props = defineProps<{
  item: LiteratureItem
}>()

const emit = defineEmits<{
  toast: [message: string]
  error: [message: string]
}>()

const { bi } = useI18n()
const router = useRouter()
const projectsStore = useProjects()

const PdfCanvas = defineAsyncComponent(() => import('./PaperMobilePdf.vue'))
const reading = shallowRef<Blob>()
const reader = ref<HTMLDialogElement>()
const opening = ref(false)
async function readLink(link: LiteratureKnowledgeLinkItem) {
  if (opening.value) return
  opening.value = true
  try {
    const document = await knowledgeApi.detail(link.project_id, link.document_id)
    const version = document.versions.find(v => v.id === link.version_id)
    if (!version || !version.content_available || version.media_type !== 'application/pdf') {
      throw new Error(bi('此版本暂无 PDF 原件。', 'No PDF available for this version.'))
    }
    reading.value = await originalContent(link.project_id, link.document_id, version)
    reader.value?.showModal()
  } catch (e) { emit('error', (e as Error).message) }
  finally { opening.value = false }
}
async function getFulltext() {
  if (fetchingArxiv.value || !selectedProjectId.value) return
  fetchingArxiv.value = true
  try {
    const saved = await literatureApi.fetchFulltext(props.item.id, selectedProjectId.value)
    projectsStore.invalidateProject(saved.project_id)
    emit('toast', saved.message)
    await loadLinks()
  } catch (e) { emit('error', (e as Error).message) }
  finally { fetchingArxiv.value = false }
}
const links = ref<LiteratureKnowledgeLinkItem[]>([])
const loading = ref(false)
const uploading = ref(false)
const fetchingArxiv = ref(false)
const unlinkingId = ref('')
const selectedProjectId = ref('')
const pdfInputRef = ref<HTMLInputElement | null>(null)
const arxivDialogRef = ref<HTMLDialogElement | null>(null)
let reqToken = 0

const projectOptions = computed<UiSelectOption<string>[]>(() =>
  projectsStore.customProjects.map(p => ({ value: p.id, label: p.name })),
)

const selectedProjectName = computed(
  () => projectsStore.customProjects.find(p => p.id === selectedProjectId.value)?.name || '',
)

const arxivPdfUrl = computed(() =>
  props.item.arxiv_id ? `https://arxiv.org/pdf/${props.item.arxiv_id}.pdf` : '',
)

async function loadLinks() {
  const token = ++reqToken
  loading.value = true
  try {
    const res = await literatureApi.knowledgeLinks(props.item.id)
    if (token !== reqToken) return
    links.value = res.links || []
  } catch (err) {
    if (token !== reqToken) return
    emit('error', err instanceof Error ? err.message : bi('读取文献项目关联失败。', 'Failed to load linked projects.'))
  } finally {
    if (token === reqToken) loading.value = false
  }
}

async function ensureProjects() {
  await projectsStore.load().catch(() => undefined)
  if (!selectedProjectId.value) selectedProjectId.value = projectsStore.activeCustomProjectId || projectsStore.customProjects[0]?.id || ''
}

watch(projectOptions, options => {
  if (!options.some(item => item.value === selectedProjectId.value)) selectedProjectId.value = ''
})

async function onLocalPdfSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0] || null
  input.value = ''
  if (!file || !selectedProjectId.value) return
  if (file.size > maxDocumentBytes) {
    emit('error', bi('PDF 文件不能超过 100 MiB。', 'PDF file must be <= 100 MiB.'))
    return
  }
  uploading.value = true
  try {
    const res = await literatureApi.attachLocalPdf(
      props.item.id,
      selectedProjectId.value,
      file,
      crypto.randomUUID(),
    )
    projectsStore.invalidateProject(selectedProjectId.value)
    emit('toast', res.message)
    await loadLinks()
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('上传本地 PDF 失败。', 'Failed to upload local PDF.'))
  } finally {
    uploading.value = false
  }
}

async function openArxivConfirm() {
  if (!selectedProjectId.value || !props.item.arxiv_id) return
  await nextTick()
  if (arxivDialogRef.value && !arxivDialogRef.value.open) {
    arxivDialogRef.value.showModal()
  }
}

function closeArxivConfirm() {
  if (fetchingArxiv.value) return
  if (arxivDialogRef.value?.open) void closeDialogWithMotion(arxivDialogRef.value)
}

async function confirmFetchArxiv() {
  if (!selectedProjectId.value || !props.item.arxiv_id || fetchingArxiv.value) return
  fetchingArxiv.value = true
  try {
    const res = await literatureApi.fetchArxivPdf(props.item.id, {
      project_id: selectedProjectId.value,
      client_request_id: crypto.randomUUID(),
      confirmed: true,
      arxiv_id: props.item.arxiv_id,
    })
    arxivDialogRef.value?.close()
    projectsStore.invalidateProject(selectedProjectId.value)
    emit('toast', res.message)
    await loadLinks()
  } catch (err) {
    arxivDialogRef.value?.close()
    emit('error', err instanceof Error ? err.message : bi('拉取 arXiv PDF 失败。', 'Failed to fetch arXiv PDF.'))
  } finally {
    fetchingArxiv.value = false
  }
}

async function unlink(linkId: string) {
  if (unlinkingId.value) return
  unlinkingId.value = linkId
  try {
    await literatureApi.deleteKnowledgeLink(props.item.id, linkId)
    links.value = links.value.filter(l => l.id !== linkId)
    emit('toast', bi('已解除文献关联（项目内 PDF 原文已保留）', 'Unlinked (project PDF preserved)'))
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('解除关联失败。', 'Failed to unlink.'))
  } finally {
    unlinkingId.value = ''
  }
}

function openProject(link: { project_id: string; document_id?: string; version_id?: string | null }) {
  void router.push({
    path: '/workbench',
    query: {
      project: link.project_id,
      ...(link.document_id ? { document: link.document_id } : {}),
      ...(link.version_id ? { version: link.version_id } : {}),
    },
  })
}

watch(
  () => props.item.id,
  () => {
    void ensureProjects()
    void loadLinks()
  },
  { immediate: true },
)
</script>

<template>
  <section class="ui-card lit-subpanel" aria-labelledby="lit-kb-heading">
    <dialog ref="reader" class="catalog-modal-dialog is-xl" style="height: 86dvh" @close="reading = undefined">
      <header class="catalog-modal-header">
        <strong>PDF</strong>
        <button @click="reader?.close()">{{ bi('关闭', 'Close') }}</button>
      </header>
      <PdfCanvas v-if="reading" :file="reading" standalone />
    </dialog>
    <div class="lit-subpanel-head">
      <div class="lit-subpanel-title">
        <h3 id="lit-kb-heading">{{ bi('全文与项目资料', 'Full Text & Project Documents') }}</h3>
        <span class="ui-pill ui-pill-neutral">{{ links.length }} {{ bi('个关联', 'linked') }}</span>
      </div>

      <div v-if="projectOptions.length" class="lit-kb-actions">
        <UiSelect
          v-model="selectedProjectId"
          variant="pill"
          :prefix="bi('项目', 'Project')"
          :options="projectOptions"
          :placeholder="bi('选择项目', 'Choose project')"
          :aria-label="bi('选择目标科研项目', 'Select target research project')"
        />
        <input
          ref="pdfInputRef"
          type="file"
          accept=".pdf,application/pdf"
          class="sr-only"
          @change="onLocalPdfSelected"
        />
        <button
          type="button"
          class="button-secondary lit-kb-btn"
          :disabled="uploading || fetchingArxiv || !selectedProjectId"
          @click="pdfInputRef?.click()"
        >
          {{ uploading ? bi('上传解析中…', 'Uploading…') : bi('上传本地 PDF', 'Upload Local PDF') }}
        </button>
        <button
          v-if="!item.arxiv_id && (item.doi?.length || item.external_refs?.zotero_item_key)"
          :disabled="!selectedProjectId || fetchingArxiv || uploading" @click="getFulltext">
          {{ bi('获取全文', 'Get full text') }}
        </button>
        <button
          v-if="item.arxiv_id"
          type="button"
          class="button-primary lit-kb-btn"
          :disabled="uploading || fetchingArxiv || !selectedProjectId"
          @click="openArxivConfirm"
        >
          {{ bi('拉取 arXiv 预印本', 'Fetch arXiv OA PDF') }}
        </button>
      </div>
    </div>

    <div v-if="loading" class="ui-empty-inline">
      <p class="thinking-shimmer-text">{{ bi('正在加载项目关联…', 'Loading project links…') }}</p>
    </div>

    <div v-else-if="!links.length" class="ui-empty-inline">
      <p>
        {{
          projectOptions.length
            ? bi('尚未挂载 PDF 到科研项目；可上传本地 PDF 或从开放获取 arXiv 拉取预印本开展 RAG 精读。', 'No PDF attached to any project yet. Upload a local PDF or fetch the open-access arXiv preprint.')
            : bi('请先在查询工作台创建一个科研项目，再挂载文献 PDF 进行精读。', 'Create a research project in Workbench first to attach PDFs for RAG.')
        }}
      </p>
    </div>

    <ul v-else class="lit-kb-list">
      <li v-for="lnk in links" :key="lnk.id" class="lit-kb-row">
        <div class="lit-kb-info">
          <div class="lit-kb-meta">
            <span class="ui-pill ui-pill-ads">{{ lnk.project_name }}</span>
            <span class="ui-pill ui-pill-neutral">
              {{ lnk.source_kind === 'arxiv_oa' ? 'arXiv OA' : lnk.source_kind === 'manual_link' ? lnk.filename.split('-')[0] : bi('本地 PDF', 'Local PDF') }}
            </span>
            <span v-if="lnk.page_count != null" class="ui-pill ui-pill-mono">{{ lnk.page_count }}p</span>
            <span v-if="lnk.document_sha256_prefix" class="ui-pill ui-pill-mono">{{ lnk.document_sha256_prefix }}</span>
            <span class="ui-pill" :class="lnk.rag_indexed ? 'ui-pill-success' : 'ui-pill-neutral'">
              {{ lnk.rag_indexed ? bi('RAG 已索引', 'RAG Indexed') : bi('待索引', 'Not Indexed') }}
            </span>
          </div>
          <strong class="lit-kb-filename">{{ lnk.filename }}</strong>
        </div>

        <div class="lit-kb-row-actions">
          <button :disabled="opening" @click="readLink(lnk)">{{ bi('在线阅读', 'Read online') }}</button>
          <button type="button" class="button-secondary lit-kb-btn" @click="openProject(lnk)">
            {{ bi('带入项目分析 →', 'Analyze in Project →') }}
          </button>
          <button
            type="button"
            class="lit-kb-unlink-btn"
            :disabled="unlinkingId === lnk.id"
            :title="bi('解除关联（保留项目原文档）', 'Unlink (keeps project document)')"
            @click="unlink(lnk.id)"
          >
            {{ bi('解除', 'Unlink') }}
          </button>
        </div>
      </li>
    </ul>

    <Teleport to="body">
      <dialog
        ref="arxivDialogRef"
        class="project-dialog lit-arxiv-dialog"
        aria-labelledby="lit-arxiv-confirm-title"
        @cancel="fetchingArxiv && $event.preventDefault()"
      >
        <div class="dialog-header">
          <div class="dialog-header-copy">
            <h2 id="lit-arxiv-confirm-title">{{ bi('确认拉取开放获取 arXiv PDF', 'Confirm arXiv Open-Access PDF Fetch') }}</h2>
          </div>
          <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="fetchingArxiv" @click="closeArxivConfirm">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
          </button>
        </div>
        <div class="lit-arxiv-body">
          <div class="lit-arxiv-kv">
            <span>{{ bi('目标地址', 'Source URL') }}</span>
            <code>{{ arxivPdfUrl }}</code>
          </div>
          <div class="lit-arxiv-kv">
            <span>{{ bi('存入项目', 'Target Project') }}</span>
            <strong>{{ selectedProjectName }}</strong>
          </div>
          <p class="small muted">
            {{ bi('将校验 %PDF- 文件头与 100 MiB 体积上限，并计入当前账号存储配额。', 'Validates %PDF- header and 100 MiB cap; counts toward account storage quota.') }}
          </p>
        </div>
        <div class="dialog-actions">
          <button type="button" :disabled="fetchingArxiv" @click="closeArxivConfirm">{{ bi('取消', 'Cancel') }}</button>
          <button type="button" class="button-primary" :disabled="fetchingArxiv" @click="confirmFetchArxiv">
            {{ fetchingArxiv ? bi('拉取解析中…', 'Fetching…') : bi('确认拉取并导入', 'Confirm & Import') }}
          </button>
        </div>
      </dialog>
    </Teleport>
  </section>
</template>

<style scoped>
.lit-subpanel {
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.lit-subpanel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.lit-subpanel-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.lit-subpanel-title h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--ink);
}
.lit-kb-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.lit-kb-btn {
  min-height: 32px;
  padding: 5px 11px;
  font-size: 12.5px;
}
.lit-kb-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.lit-kb-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  flex-wrap: wrap;
}
.lit-kb-info {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
  flex: 1;
}
.lit-kb-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.lit-kb-filename {
  font-size: 13px;
  color: var(--ink);
  word-break: break-all;
}
.lit-kb-row-actions {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.lit-kb-unlink-btn {
  border: 1px solid var(--line);
  background: transparent;
  color: var(--muted);
  border-radius: 8px;
  padding: 5px 9px;
  font-size: 12px;
  cursor: pointer;
}
.lit-kb-unlink-btn:hover:not(:disabled) {
  color: var(--danger);
  border-color: var(--danger);
}
.lit-arxiv-dialog {
  width: min(480px, calc(100vw - 32px));
}
.lit-arxiv-body {
  padding: 16px 22px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.lit-arxiv-kv {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.lit-arxiv-kv span {
  font-size: 12px;
  color: var(--muted);
}
.lit-arxiv-kv code {
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  font-family: var(--font-mono);
  font-size: 12px;
  word-break: break-all;
}
</style>
