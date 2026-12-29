<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { maxDocumentBytes } from '../documentLimits'
import { literatureApi } from '../api/literature'
import type { LiteratureItem } from '../types'
import { request } from '../api'
import { personal, useBookLabels, type Book, type PrivateFiles } from '../api/library'
import { useI18n } from '../stores/locale'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import LibraryFileMenu from './LibraryFileMenu.vue'
import LibraryReader from './LibraryReader.vue'
import LibraryUpload from './LibraryUpload.vue'
import BookFields from './BookFields.vue'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'

const props = defineProps<{ item: LiteratureItem; shared: boolean }>()
const emit = defineEmits<{ changed: []; associate: [fileId: string]; openPdf: [id: string, file: Blob] }>()
const { bi } = useI18n()
const { subjects, kinds } = useBookLabels()
const data = ref<PrivateFiles>()
const error = ref('')
const notice = ref('')
const upload = ref<InstanceType<typeof LibraryUpload>>()
const submission = ref<InstanceType<typeof LibraryUpload>>()
const editor = ref<HTMLDialogElement>()
const removal = ref<HTMLDialogElement>()
const fileId = ref('')
const draft = ref<Book>({ title: '', authors: '', edition: '', identifier: '', kind: '', subjects: [] })
const path = personal + '/items/' + props.item.id
async function load() {
  try {
    data.value = await request<PrivateFiles>(path + '/files')
  } catch (e) { error.value = (e as Error).message }
}
const hasPdf = computed(() => data.value?.files.some(file => file.format === 'pdf'))
const singlePdf = computed(() => data.value?.files.length === 1 && hasPdf.value)
const hasZotero = computed(() => Boolean(props.item.external_refs?.zotero_item_key))
const canFetch = computed(() => Boolean(props.item.arxiv_id || props.item.doi?.length || hasZotero.value))
const fetchLabel = computed(() => {
  if (savingPdf.value === 'fetch') return bi('正在获取全文', 'Fetching full text')
  if (hasZotero.value && hasPdf.value) return bi('同步 Zotero 附件', 'Sync Zotero attachments')
  return props.item.arxiv_id && !hasZotero.value ? bi('获取 arXiv PDF', 'Get arXiv PDF') : bi('获取全文', 'Get full text')
})
const pdfInput = ref<HTMLInputElement>()
const savingPdf = ref<'fetch' | 'upload' | ''>('')

async function savePdf(file?: File) {
  if (savingPdf.value) return
  if (file && (!file.size || file.size > maxDocumentBytes)) {
    error.value = bi('请选择非空且不超过 100 MiB 的 PDF', 'Select a non-empty PDF up to 100 MiB')
    return
  }
  error.value = ''
  savingPdf.value = file ? 'upload' : 'fetch'
  try {
    const saved = file
      ? await literatureApi.savePrivatePdf(props.item.id, file)
      : await literatureApi.fetchFulltext(props.item.id, props.item.arxiv_id && !hasZotero.value ? 'arxiv' : 'auto')
    const files = saved.files?.length ? saved.files : [saved]
    const added = files.filter(item => !item.duplicate).length
    const kept = files.length - added
    const failures = saved.failures ?? []
    notice.value = bi(
      `PDF 新增 ${added} 份，已存在 ${kept} 份`,
      `PDFs: ${added} added, ${kept} already saved`,
    )
    if (failures.length) error.value = bi(
      `${failures.length} 份附件未保存：`, `${failures.length} attachments not saved: `,
    ) + failures.map(failure => failure.filename + ' · ' + failure.message).join('；')
    await load()
    emit('changed')
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    savingPdf.value = ''
  }
}

function selectPdf(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) void savePdf(file)
}

function edit() {
  const values = data.value?.classification
  draft.value.kind = values?.kind ?? ''
  draft.value.subjects = [...(values?.subjects ?? [])]
  editor.value?.showModal()
}
async function change(action: 'classify' | 'unlink' | 'delete' | 'upload', id = '') {
  try {
    if (action === 'classify') {
      const { kind, subjects } = draft.value
      await request(path + '/classification', 'PATCH', { kind, subjects })
      await closeDialogWithMotion(editor.value)
    } else if (action === 'unlink') {
      await request(personal + '/library-links/' + id, 'DELETE')
    } else if (action === 'delete') {
      await request(personal + '/files/' + fileId.value, 'DELETE')
      await closeDialogWithMotion(removal.value)
    }
    notice.value = bi('个人文献已更新', 'Personal library updated')
    await load()
    emit('changed')
  } catch (e) { error.value = (e as Error).message }
}
function forwardPdf(id: string, file: Blob) {
  emit('openPdf', id, file)
}
onMounted(load)
</script>

<template>
  <section v-if="data" class="private-files">
    <div class="file-heading">
      <strong>{{ bi('原文与附件', 'Full text & files') }}</strong>
      <button type="button" class="file-heading-action" :disabled="!!savingPdf" @click="upload?.open()">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
        {{ bi('添加附件', 'Attach file') }}
      </button>
    </div>
    <input ref="pdfInput" type="file" accept=".pdf,application/pdf" hidden @change="selectPdf" />
    <div v-if="!hasPdf" class="file-starters">
      <button v-if="canFetch" type="button" class="button-primary" :disabled="!!savingPdf" @click="savePdf()">
        {{ fetchLabel }}
      </button>
      <button type="button" :disabled="!!savingPdf" @click="pdfInput?.click()">
        {{ savingPdf === 'upload' ? bi('正在保存', 'Saving') : bi('上传 PDF', 'Upload PDF') }}
      </button>
    </div>
    <div v-else-if="hasZotero" class="file-starters">
      <button type="button" :disabled="!!savingPdf" @click="savePdf()">{{ fetchLabel }}</button>
    </div>
    <span v-else-if="savingPdf" class="file-progress" role="status">{{ fetchLabel }}</span>
    <LibraryReader v-for="file in data.files" :key="file.id" class="attachment" :files="[file]" scope="private" @open-pdf="forwardPdf">
      <template #controls="{ read, loading, size }">
        <button
          type="button" class="file-read" :disabled="loading" :aria-busy="loading"
          :aria-label="bi('阅读', 'Read') + ' ' + file.format.toUpperCase() + ' · ' + file.book.title"
          :title="file.book.title" @click="read()">
          <svg class="file-symbol" viewBox="0 0 30 36" aria-hidden="true">
            <path d="M4 1h14l9 9v22a3 3 0 0 1-3 3H5a3 3 0 0 1-3-3V4a3 3 0 0 1 2-3Z" />
            <path d="M18 1v9h9M8 17h13M8 22h13M8 27h7" />
          </svg>
          <span class="file-copy">
            <span>{{ singlePdf ? bi('阅读 PDF', 'Read PDF') : file.book.title }}</span>
            <small>{{ singlePdf ? size : file.format.toUpperCase() + ' · ' + size }}</small>
          </span>
        </button>
        <button
          type="button" class="file-icon-action" :disabled="loading"
          :aria-label="bi('下载', 'Download') + ' ' + file.format.toUpperCase() + ' · ' + file.book.title"
          :title="bi('下载', 'Download') + ' ' + file.format.toUpperCase()" @click="read(true)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3M12 3v12m-5-5 5 5 5-5" /></svg>
        </button>
        <LibraryFileMenu :label="bi('更多操作', 'More actions') + ' · ' + file.book.title" :disabled="loading || !!savingPdf">
          <button v-if="file.format === 'pdf'" type="button" role="menuitem" @click="emit('associate', file.id)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM9 13h6m-3-3v6" /></svg>
            {{ bi('关联项目', 'Link to project') }}
          </button>
          <button v-if="file.format === 'pdf' && canFetch && !hasZotero" type="button" role="menuitem" @click="savePdf()">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 17a5 5 0 0 1 0-10 7 7 0 0 1 13 2 4 4 0 0 1-1 8M12 11v10m-4-4 4 4 4-4" /></svg>
            {{ item.arxiv_id ? bi('重新获取 arXiv PDF', 'Fetch arXiv PDF again') : bi('重新获取全文', 'Fetch full text again') }}
          </button>
          <button v-if="shared" type="button" role="menuitem" @click="submission?.open(file)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m2 8 10-5 10 5H2Zm3 3v6m5-6v6m4-6v6m5-6v6M3 20h18" /></svg>
            {{ bi('投稿到公共图书馆', 'Contribute to library') }}
          </button>
          <hr v-if="file.format === 'pdf' || shared" />
          <button type="button" role="menuitem" class="remove-file" @click="fileId = file.id; removal?.showModal()">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7" /></svg>
            {{ bi('删除附件', 'Delete file') }}
          </button>
        </LibraryFileMenu>
      </template>
    </LibraryReader>
    <div v-for="link in data.links" :key="link.edition_id" class="ui-pill-list">
      <RouterLink v-if="link.book" :to="'/library/' + link.edition_id">{{ bi('公共图书馆', 'Shared library') }} · {{ link.book.title }}</RouterLink>
      <span v-else class="ui-pill ui-pill-warning">{{ bi('馆藏已下架', 'Edition unavailable') }}</span>
      <LibraryReader v-if="link.files" :files="link.files" @open-pdf="forwardPdf" />
      <button type="button" @click="change('unlink', link.edition_id)">{{ bi('解除关联', 'Unlink') }}</button>
    </div>
    <div class="classification">
      <div class="file-heading">
        <strong>{{ bi('分类', 'Categories') }}</strong>
        <button type="button" class="file-heading-action" :aria-label="bi('修改分类', 'Edit categories')" @click="edit">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m4 16-1 5 5-1L21 7l-4-4L4 16Zm10-10 4 4" /></svg>
          {{ bi('编辑', 'Edit') }}
        </button>
      </div>
      <div class="ui-pill-list">
        <span v-if="data.classification?.kind" class="ui-pill ui-pill-accent">{{ kinds[data.classification.kind] }}</span>
        <span v-for="key in data.classification?.subjects" :key="key" class="ui-pill">{{ subjects[key] }}</span>
      </div>
    </div>
    <LibraryUpload ref="upload" :item-id="item.id" @saved="change('upload')" />
    <LibraryUpload v-if="shared" ref="submission" shared @saved="notice = bi('投稿已保存', 'Contribution saved')" />
    <dialog ref="editor" class="catalog-modal-dialog" :aria-label="bi('修改分类', 'Edit categories')">
      <div class="catalog-modal-body">
        <BookFields v-model="draft" classification-only />
        <div class="ui-pill-list">
          <button type="button" @click="closeDialogWithMotion(editor)">{{ bi('取消', 'Cancel') }}</button>
          <button type="button" class="button-primary" @click="change('classify')">{{ bi('保存分类', 'Save classification') }}</button>
        </div>
      </div>
    </dialog>
    <dialog ref="removal" class="catalog-modal-dialog" :aria-label="bi('删除附件', 'Delete file')">
      <div class="catalog-modal-body">
        <p>{{ bi('永久删除此私人附件？书目与笔记将保留。', 'Permanently delete this private file? Notes and metadata will be kept.') }}</p>
        <button type="button" @click="closeDialogWithMotion(removal)">{{ bi('取消', 'Cancel') }}</button>
        <button type="button" class="button-danger" @click="change('delete')">{{ bi('确认删除', 'Delete file') }}</button>
      </div>
    </dialog>
  </section>
  <StatusNotice v-model:message="error" />
  <SuccessToast v-model:message="notice" />
</template>

<style scoped>
.private-files { display: grid; gap: var(--space-3); grid-template-columns: minmax(0, 1fr); overflow-wrap: anywhere }
.file-heading { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: var(--space-2) }
.classification { display: grid; gap: var(--space-2); border-top: 1px solid var(--line); padding-top: var(--space-3) }
.file-starters { display: flex; gap: var(--space-2); flex-wrap: wrap }
.file-starters button { flex: 1 0 auto; padding-inline: var(--space-2); }
.file-progress { color: var(--muted); font-size: var(--r2-small) }
.file-heading-action, .attachment :deep(.file-icon-action), .file-read {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 0;
  min-width: 0;
  background: transparent;
  border: 0;
  box-shadow: none;
  color: var(--accent);
  border-radius: var(--radius-control);
}
.file-heading-action { min-height: 30px; }
.file-heading-action svg, .file-icon-action svg, button[role="menuitem"] svg, .file-symbol {
  width: 18px;
  height: 18px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.attachment {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 2px;
  align-items: center;
  padding: var(--space-1);
  background: var(--surface-subtle);
  border-radius: var(--radius-card);
}
.attachment :deep(.file-icon-action) { width: 36px; height: 36px; justify-content: center; color: var(--muted); }
.file-read { gap: var(--space-2); padding: 6px var(--space-2); text-align: start }
.file-symbol { width: 26px; height: 32px; fill: var(--accent-soft); }
.file-copy { display: grid; gap: 2px; min-width: 0; font-weight: 600; color: var(--ink); }
.file-copy span, .file-copy small { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.file-copy small { font-size: .87em; font-weight: 450; color: var(--muted); }
.attachment :deep(.file-icon-action:is(:hover, :focus-visible):not(:disabled)),
.attachment .file-read:is(:hover, :focus-visible):not(:disabled),
.file-heading-action:hover:not(:disabled) {
  background: var(--accent-soft);
  color: var(--accent);
  box-shadow: none;
  transform: none;
}
@media (pointer: coarse) {
  .attachment :deep(.file-icon-action) { width: 44px; height: 44px; }
  .file-heading-action { min-height: 44px; }
}
</style>
