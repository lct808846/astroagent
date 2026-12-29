<script setup lang="ts">
import { maxDocumentBytes } from '../documentLimits'
import { preferences } from '../stores/workspacePreferences'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, onBeforeUnmount, ref, shallowRef } from 'vue'
import { literatureApi } from '../api/literature'
import { useI18n } from '../stores/locale'
import type {
  LiteratureBatchConfirmItem,
  LiteratureBatchPreviewResponse,
  LiteratureImportPreviewResponse,
  LiteratureSaveReceipt,
  ZoteroCollectionInfo,
  ZoteroConnectionStatus,
  ZoteroSyncPreviewResponse,
} from '../types'
import StatusNotice from './StatusNotice.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

export type ImportDialogMode = 'identifier' | 'manual' | 'batch' | 'zotero'
export type LiteratureImportReceipt = LiteratureSaveReceipt & { fulltextSummary?: string }

const props = defineProps<{ allowDocumentUpload?: boolean; manageConnectionOnly?: boolean }>()
const emit = defineEmits<{
  upload: []
  saved: [receipt: LiteratureImportReceipt]
}>()

const { bi, intlLocale } = useI18n()

const includeFulltext = ref(true)
const progress = ref('')

async function saveFulltexts(receipt: LiteratureImportReceipt, original?: File | null) {
  if (!includeFulltext.value || !canSaveFulltext.value) return
  const rows = (receipt.items ?? []).filter(row => row.item_id && ['added', 'updated', 'already_saved'].includes(row.status))
  const failures: string[] = []
  let savedCount = 0
  let keptCount = 0
  let failedFiles = 0
  let failedItems = 0
  try {
    for (const [index, row] of rows.entries()) {
      if (!row.item_id) continue
      progress.value = bi('正在保存全文', 'Saving full text') + ' ' + (index + 1) + '/' + rows.length
      const title = row.title || row.bibcode
      try {
        const result = original
          ? await literatureApi.savePrivatePdf(row.item_id, original)
          : await literatureApi.fetchFulltext(row.item_id)
        const files = result.files?.length ? result.files : [result]
        savedCount += files.filter(file => !file.duplicate).length
        keptCount += files.filter(file => file.duplicate).length
        for (const failure of result.failures ?? []) {
          failedFiles++
          failures.push(title + ' · ' + failure.filename + ' · ' + failure.message)
        }
      } catch (e) {
        failedItems++
        failures.push(title + ' · ' + (e as Error).message)
      }
    }
  } finally {
    progress.value = ''
  }
  if (savedCount || keptCount) {
    receipt.fulltextSummary = bi(
      `PDF 新增 ${savedCount} 份，已存在 ${keptCount} 份`,
      `PDFs: ${savedCount} added, ${keptCount} already saved`,
    )
  }
  if (failures.length) {
    const summary = bi(
      `书目已保留，${failedFiles} 份附件未保存，${failedItems} 篇书目全文获取未完成`,
      `Metadata retained; ${failedFiles} attachments failed and ${failedItems} papers could not complete full-text retrieval`,
    )
    receipt.warnings = [...(receipt.warnings ?? []), summary, ...failures]
  }
}

const dialogEl = ref<HTMLDialogElement | null>(null)
const step = ref<'input' | 'preview'>('input')
const mode = ref<ImportDialogMode>('identifier')

// Identifier lookup inputs
const identifierInput = ref('')

// Upload file auto-extract + optional manual adjustment inputs
const uploadFileInput = ref<HTMLInputElement | null>(null)
const uploadDragging = ref(false)
const uploadedPdf = shallowRef<File | null>(null)
const pdfExtraction = shallowRef<AbortController | null>(null)
const showManualFields = ref(false)
const manualTitle = ref('')
const manualAuthors = ref('')
const manualYear = ref('')
const manualPublication = ref('')
const manualDoi = ref('')
const manualBibcode = ref('')
const manualAbstract = ref('')

// Single preview & confirm state
const previewData = ref<LiteratureImportPreviewResponse | null>(null)
const duplicateResolution = ref<'skip' | 'update_metadata' | 'save_as_new'>('skip')
const tagsInput = ref('')
const noteInput = ref('')

// Batch BibTeX / RIS state
const batchFileInput = ref<HTMLInputElement | null>(null)
const batchFilename = ref('')
const batchFormat = ref<'auto' | 'bibtex' | 'ris'>('auto')
const batchContent = ref('')
const batchVerifyAds = ref(false)
const batchPreview = ref<LiteratureBatchPreviewResponse | null>(null)
const batchSelectedIndices = ref<number[]>([])
const batchDefaultResolution = ref<'skip' | 'update_metadata'>('skip')
const batchRowResolutions = ref<Record<number, 'default' | 'skip' | 'update_metadata' | 'save_as_new'>>({})
const batchTagsInput = ref('')

// Zotero read-only sync state
const zoteroLoadingStatus = ref(false)
const zoteroStatus = ref<ZoteroConnectionStatus | null>(null)
const zoteroUserIdInput = ref('')
const zoteroApiKeyInput = ref('')
const zoteroConnecting = ref(false)
const zoteroDisconnecting = ref(false)
const zoteroCollections = ref<ZoteroCollectionInfo[]>([])
const zoteroCollectionKey = ref('')
const zoteroLimit = ref<number>(100)
const zoteroPreview = ref<ZoteroSyncPreviewResponse | null>(null)
const zoteroSelectedKeys = ref<string[]>([])
const zoteroAddCollectionTag = ref(true)
const zoteroDefaultResolution = ref<'skip' | 'update_metadata'>('update_metadata')
const zoteroTagsInput = ref('')

const loadingPreview = ref(false)
const saving = ref(false)
const error = ref('')
const notFoundHint = ref('')

const isBusy = computed(
  () =>
    loadingPreview.value ||
    saving.value ||
    zoteroConnecting.value ||
    zoteroDisconnecting.value,
)

const batchFormatOptions = computed<UiSelectOption<'auto' | 'bibtex' | 'ris'>[]>(() => [
  { value: 'auto', label: bi('自动识别（BibTeX / RIS）', 'Auto-detect (BibTeX / RIS)') },
  { value: 'bibtex', label: 'BibTeX (.bib)' },
  { value: 'ris', label: 'RIS (.ris)' },
])

const defaultResolutionOptions = computed<UiSelectOption<'skip' | 'update_metadata'>[]>(() => [
  { value: 'skip', label: bi('跳过重复项（保留现有条目）', 'Skip duplicates (keep existing)') },
  { value: 'update_metadata', label: bi('更新重复项书目（保留原标签与笔记）', 'Update metadata (preserve tags & notes)') },
])

const zoteroCollectionOptions = computed<UiSelectOption<string>[]>(() => [
  { value: '', label: bi('全部 Zotero 文献库', 'Entire Zotero Library') },
  ...zoteroCollections.value.map(c => ({
    value: c.key,
    label: `${c.name} (${c.item_count} ${bi('条', 'items')})`,
  })),
])

const zoteroLimitOptions = computed<UiSelectOption<number>[]>(() => [
  { value: 50, label: bi('最多拉取 50 条', 'Up to 50 items') },
  { value: 100, label: bi('最多拉取 100 条', 'Up to 100 items') },
  { value: 200, label: bi('最多拉取 200 条', 'Up to 200 items') },
])

const parsedManualAuthors = computed(() =>
  manualAuthors.value
    .split(/[;\n；,，]+/)
    .map(item => item.trim())
    .filter(Boolean),
)

function parseTagList(raw: string): string[] {
  return raw
    .split(/[,，\n;；]+/)
    .map(item => item.trim())
    .filter(Boolean)
    .slice(0, 20)
}

const parsedTags = computed(() => parseTagList(tagsInput.value))
const parsedBatchTags = computed(() => parseTagList(batchTagsInput.value))
const parsedZoteroTags = computed(() => parseTagList(zoteroTagsInput.value))

const hasDuplicate = computed(() => Boolean(previewData.value?.duplicate))
const duplicateMatchKind = computed(() => previewData.value?.duplicate?.match_kind)
const isExactDuplicate = computed(
  () => duplicateMatchKind.value === 'exact_bibcode' || duplicateMatchKind.value === 'exact_doi',
)
const existingItem = computed(() => previewData.value?.duplicate?.existing_item || null)

const batchDuplicateCount = computed(
  () => (batchPreview.value?.entries || []).filter(e => Boolean(e.duplicate)).length,
)

function rowResolutionOptions(isExact: boolean): UiSelectOption<'default' | 'skip' | 'update_metadata' | 'save_as_new'>[] {
  const opts: UiSelectOption<'default' | 'skip' | 'update_metadata' | 'save_as_new'>[] = [
    { value: 'default', label: bi('跟随全局', 'Default') },
    { value: 'skip', label: bi('跳过', 'Skip') },
    { value: 'update_metadata', label: bi('更新书目', 'Update') },
  ]
  if (!isExact) {
    opts.push({ value: 'save_as_new', label: bi('存为新条目', 'Save new') })
  }
  return opts
}

function formatUtc(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(intlLocale.value, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

const canSaveFulltext = computed(() => {
  if (!props.allowDocumentUpload) return false
  if (mode.value === 'zotero') return true
  if (mode.value === 'batch') return false
  const candidate = previewData.value?.candidate
  return Boolean(uploadedPdf.value || candidate?.arxiv_id || candidate?.doi?.length)
})

function resetForm() {
  stopPdfExtraction()
  step.value = 'input'
  mode.value = 'identifier'
  identifierInput.value = ''
  uploadDragging.value = false
  uploadedPdf.value = null
  showManualFields.value = false
  manualTitle.value = ''
  manualAuthors.value = ''
  manualYear.value = ''
  manualPublication.value = ''
  manualDoi.value = ''
  manualBibcode.value = ''
  manualAbstract.value = ''
  previewData.value = null
  duplicateResolution.value = 'skip'
  tagsInput.value = ''
  noteInput.value = ''
  batchFilename.value = ''
  batchFormat.value = 'auto'
  batchContent.value = ''
  batchVerifyAds.value = false
  batchPreview.value = null
  batchSelectedIndices.value = []
  batchDefaultResolution.value = 'skip'
  batchRowResolutions.value = {}
  batchTagsInput.value = ''
  zoteroUserIdInput.value = ''
  zoteroApiKeyInput.value = ''
  zoteroCollectionKey.value = ''
  zoteroLimit.value = Number(preferences.zoteroLimit)
  zoteroPreview.value = null
  zoteroSelectedKeys.value = []
  zoteroAddCollectionTag.value = preferences.zoteroTag === 'on'
  zoteroDefaultResolution.value = preferences.zoteroConflict
  zoteroTagsInput.value = ''
  error.value = ''
  notFoundHint.value = ''
}

async function open(initialMode: ImportDialogMode = 'identifier', identifier = '') {
  resetForm()
  includeFulltext.value = true
  mode.value = props.manageConnectionOnly ? 'zotero' : initialMode
  identifierInput.value = identifier
  await nextTick()
  if (dialogEl.value && !dialogEl.value.open) {
    dialogEl.value.showModal()
  }
  if (mode.value === 'identifier' && identifier) {
    await runPreview()
  } else if (mode.value === 'zotero') {
    void loadZoteroStatus()
  }
}

function close() {
  if (isBusy.value) return
  if (dialogEl.value?.open) void closeDialogWithMotion(dialogEl.value)
}

function switchMode(nextMode: ImportDialogMode) {
  if (isBusy.value) return
  if (nextMode !== 'manual') uploadedPdf.value = null
  mode.value = nextMode
  step.value = 'input'
  error.value = ''
  notFoundHint.value = ''
  if (nextMode === 'zotero') {
    void loadZoteroStatus()
  }
}

function switchToManualWithIdentifier() {
  const kind = previewData.value?.detected_kind
  const norm = previewData.value?.normalized_identifier || identifierInput.value.trim()
  if (kind === 'doi' && norm) {
    manualDoi.value = norm
  } else if (kind === 'bibcode' && norm) {
    manualBibcode.value = norm
  }
  mode.value = 'manual'
  showManualFields.value = true
  step.value = 'input'
  notFoundHint.value = ''
  error.value = ''
}

function hydrateManualFromCandidate() {
  const cand = previewData.value?.candidate
  if (!cand) return
  manualTitle.value = cand.title || ''
  manualAuthors.value = (cand.authors || []).join('; ')
  manualYear.value = cand.year != null ? String(cand.year) : ''
  manualPublication.value = cand.publication || ''
  manualDoi.value = cand.doi?.[0] || ''
  manualBibcode.value = cand.bibcode && !cand.bibcode.startsWith('MANUAL-') ? cand.bibcode : ''
  manualAbstract.value = cand.abstract || ''
}

function backToInputFromPreview() {
  if (mode.value === 'manual' && previewData.value?.candidate) {
    hydrateManualFromCandidate()
    showManualFields.value = true
  }
  step.value = 'input'
  error.value = ''
}

async function handleUploadedPaperFile(file: File | null) {
  if (!file || isBusy.value) return
  const lower = file.name.toLowerCase()
  error.value = ''
  notFoundHint.value = ''

  // Seamless auto-routing if user drops a BibTeX or RIS file here
  if (lower.endsWith('.bib') || lower.endsWith('.bibtex') || lower.endsWith('.ris')) {
    if (file.size > 2 * 1024 * 1024) {
      error.value = bi('BibTeX / RIS 文件不能超过 2 MiB。', 'BibTeX / RIS file must be <= 2 MiB.')
      return
    }
    try {
      batchContent.value = await file.text()
      batchFilename.value = file.name
      batchFormat.value = lower.endsWith('.ris') ? 'ris' : 'bibtex'
      mode.value = 'batch'
      await runPreview()
    } catch (reason) {
      error.value = reason instanceof Error ? reason.message : bi('读取文件失败。', 'Failed to read file.')
    }
    return
  }

  if (!lower.endsWith('.pdf')) {
    error.value = bi('请上传 PDF 论文文件，或 .bib / .ris 书目文件。', 'Upload a PDF paper or a .bib / .ris bibliography file.')
    return
  }
  if (!file.size || file.size > maxDocumentBytes) {
    error.value = bi('请上传非空且不超过 100 MiB 的 PDF。', 'Choose a non-empty PDF up to 100 MiB.')
    return
  }
  uploadedPdf.value = file
  await recognizeSelectedPdf()
}

function stopPdfExtraction() {
  if (!pdfExtraction.value) return
  pdfExtraction.value.abort()
  pdfExtraction.value = null
  loadingPreview.value = false
}

onBeforeUnmount(stopPdfExtraction)

async function recognizeSelectedPdf() {
  const file = uploadedPdf.value
  if (!file || isBusy.value) return
  const controller = new AbortController()
  pdfExtraction.value = controller
  error.value = ''
  notFoundHint.value = ''
  loadingPreview.value = true
  try {
    const response = await literatureApi.extractFileImport(file, controller.signal)
    if (controller.signal.aborted) return
    previewData.value = response
    if (response.status === 'ready' && response.candidate) {
      hydrateManualFromCandidate()
      duplicateResolution.value = response.duplicate
        ? (response.duplicate.conflicts?.length || 0) > 0
          ? 'update_metadata'
          : 'skip'
        : 'skip'
      step.value = 'preview'
    } else {
      error.value = response.message || bi('未能识别该 PDF 的书目信息。', 'Could not extract bibliography from PDF.')
    }
  } catch (reason) {
    if (!controller.signal.aborted) {
      error.value = reason instanceof Error ? reason.message : bi('自动识别 PDF 失败。', 'PDF extraction failed.')
    }
  } finally {
    if (pdfExtraction.value === controller) {
      pdfExtraction.value = null
      loadingPreview.value = false
    }
  }
}

function onPaperFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0] || null
  input.value = ''
  void handleUploadedPaperFile(file)
}

function onPaperFileDrop(event: DragEvent) {
  uploadDragging.value = false
  const file = event.dataTransfer?.files?.[0] || null
  void handleUploadedPaperFile(file)
}

async function onBatchFileSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0] || null
  input.value = ''
  if (!file) return
  if (file.size > 2 * 1024 * 1024) {
    error.value = bi('BibTeX / RIS 文件不能超过 2 MiB。', 'BibTeX / RIS file must be <= 2 MiB.')
    return
  }
  error.value = ''
  try {
    const text = await file.text()
    batchContent.value = text
    batchFilename.value = file.name
    const lower = file.name.toLowerCase()
    if (lower.endsWith('.ris')) batchFormat.value = 'ris'
    else if (lower.endsWith('.bib') || lower.endsWith('.bibtex')) batchFormat.value = 'bibtex'
    else batchFormat.value = 'auto'
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : bi('读取本地文件失败。', 'Failed to read file.')
  }
}

function toggleBatchRow(index: number) {
  if (batchSelectedIndices.value.includes(index)) {
    batchSelectedIndices.value = batchSelectedIndices.value.filter(i => i !== index)
  } else {
    batchSelectedIndices.value = [...batchSelectedIndices.value, index]
  }
}

function toggleAllBatchRows() {
  const all = (batchPreview.value?.entries || []).map(e => e.index)
  if (batchSelectedIndices.value.length === all.length) {
    batchSelectedIndices.value = []
  } else {
    batchSelectedIndices.value = all
  }
}

function toggleZoteroRow(key: string) {
  if (zoteroSelectedKeys.value.includes(key)) {
    zoteroSelectedKeys.value = zoteroSelectedKeys.value.filter(k => k !== key)
  } else {
    zoteroSelectedKeys.value = [...zoteroSelectedKeys.value, key]
  }
}

function toggleAllZoteroRows() {
  const all = (zoteroPreview.value?.entries || []).map(e => e.zotero_item_key)
  if (zoteroSelectedKeys.value.length === all.length) {
    zoteroSelectedKeys.value = []
  } else {
    zoteroSelectedKeys.value = all
  }
}

async function loadZoteroStatus() {
  zoteroLoadingStatus.value = true
  error.value = ''
  try {
    const status = await literatureApi.zoteroStatus()
    zoteroStatus.value = status
    if (status.connected && !props.manageConnectionOnly) {
      const colRes = await literatureApi.zoteroCollections().catch(() => ({ collections: [] }))
      zoteroCollections.value = colRes.collections || []
    } else {
      zoteroCollections.value = []
      zoteroPreview.value = null
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : bi('读取 Zotero 连接状态失败。', 'Failed to load Zotero status.')
  } finally {
    zoteroLoadingStatus.value = false
  }
}

async function connectZotero() {
  if (isBusy.value) return
  const uid = zoteroUserIdInput.value.trim()
  const key = zoteroApiKeyInput.value.trim()
  if (!/^\d{1,32}$/.test(uid)) {
    error.value = bi('请输入纯数字 Zotero User ID。', 'Enter a numeric Zotero User ID.')
    return
  }
  if (key.length < 10) {
    error.value = bi('请输入有效的 Zotero 只读 API Key。', 'Enter a valid Zotero read-only API Key.')
    return
  }
  zoteroConnecting.value = true
  error.value = ''
  try {
    const status = await literatureApi.connectZotero({
      zotero_user_id: uid,
      api_key: key,
    })
    zoteroStatus.value = status
    zoteroApiKeyInput.value = ''
    if (!props.manageConnectionOnly) {
      const colRes = await literatureApi.zoteroCollections().catch(() => ({ collections: [] }))
      zoteroCollections.value = colRes.collections || []
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : bi('绑定 Zotero 账号失败。', 'Failed to connect Zotero.')
  } finally {
    zoteroConnecting.value = false
  }
}

async function disconnectZotero() {
  if (isBusy.value) return
  zoteroDisconnecting.value = true
  error.value = ''
  try {
    await literatureApi.disconnectZotero()
    zoteroStatus.value = { connected: false, read_only_verified: false }
    zoteroCollections.value = []
    zoteroPreview.value = null
    zoteroSelectedKeys.value = []
    step.value = 'input'
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : bi('解绑 Zotero 失败。', 'Failed to disconnect Zotero.')
  } finally {
    zoteroDisconnecting.value = false
  }
}

async function runPreview() {
  if (isBusy.value) return
  error.value = ''
  notFoundHint.value = ''
  loadingPreview.value = true
  try {
    if (mode.value === 'identifier') {
      const trimmed = identifierInput.value.trim()
      if (!trimmed) {
        error.value = bi('请输入 ADS bibcode、ADS 链接或 DOI。', 'Enter an ADS bibcode, ADS URL, or DOI.')
        return
      }
      const response = await literatureApi.previewImport({
        mode: 'identifier',
        identifier: trimmed,
      })
      previewData.value = response
      if (response.status === 'ready' && response.candidate) {
        duplicateResolution.value = response.duplicate
          ? (response.duplicate.conflicts?.length || 0) > 0
            ? 'update_metadata'
            : 'skip'
          : 'skip'
        step.value = 'preview'
      } else {
        notFoundHint.value =
          response.message || bi('未检索到匹配书目，可核对输入标识或转为手工录入。', 'No matching ADS record found.')
      }
      return
    }

    if (mode.value === 'manual') {
      const cleanTitle = manualTitle.value.trim()
      if (!cleanTitle) {
        error.value = bi('请填写文献标题。', 'Enter the paper title.')
        return
      }
      const rawYear = manualYear.value.trim()
      let yearVal: number | null = null
      if (rawYear) {
        const parsed = Number(rawYear)
        if (!Number.isInteger(parsed) || parsed < 1 || parsed > 9999) {
          error.value = bi('年份须为 1 至 9999 的整数。', 'Year must be an integer between 1 and 9999.')
          return
        }
        yearVal = parsed
      }
      const response = await literatureApi.previewImport({
        mode: 'manual',
        title: cleanTitle,
        authors: parsedManualAuthors.value,
        year: yearVal,
        publication: manualPublication.value.trim() || null,
        doi: manualDoi.value.trim() || null,
        bibcode: manualBibcode.value.trim() || null,
        abstract: manualAbstract.value.trim() || null,
      })
      previewData.value = response
      if (response.status === 'ready' && response.candidate) {
        duplicateResolution.value = response.duplicate
          ? (response.duplicate.conflicts?.length || 0) > 0
            ? 'update_metadata'
            : 'skip'
          : 'skip'
        step.value = 'preview'
      } else {
        notFoundHint.value =
          response.message || bi('未能生成预览，请检查输入字段。', 'Failed to build bibliography preview.')
      }
      return
    }

    if (mode.value === 'batch') {
      const raw = batchContent.value.trim()
      if (!raw) {
        error.value = bi('请选择 .bib / .ris 文件或粘贴书目文本。', 'Choose a .bib / .ris file or paste content.')
        return
      }
      const res = await literatureApi.previewBatchImport({
        format: batchFormat.value,
        content: raw,
        verify_with_ads: batchVerifyAds.value,
      })
      batchPreview.value = res
      batchSelectedIndices.value = (res.entries || []).map(e => e.index)
      batchRowResolutions.value = Object.fromEntries((res.entries || []).map(e => [e.index, 'default']))
      step.value = 'preview'
      return
    }

    if (mode.value === 'zotero') {
      if (!zoteroStatus.value?.connected) {
        error.value = bi('请先绑定 Zotero 只读 API Key。', 'Connect your Zotero read-only API Key first.')
        return
      }
      const res = await literatureApi.previewZoteroSync({
        collection_key: zoteroCollectionKey.value || null,
        limit: zoteroLimit.value,
      })
      zoteroPreview.value = res
      // Pre-select new & updated items by default
      const actionable = (res.entries || [])
        .filter(e => e.change_status !== 'unchanged')
        .map(e => e.zotero_item_key)
      zoteroSelectedKeys.value = actionable.length
        ? actionable
        : (res.entries || []).map(e => e.zotero_item_key)
      step.value = 'preview'
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : bi('生成书目预览失败。', 'Preview failed.')
  } finally {
    loadingPreview.value = false
  }
}

async function confirmSave() {
  if (isBusy.value) return
  saving.value = true
  error.value = ''
  try {
    if (mode.value === 'identifier' || mode.value === 'manual') {
      if (!previewData.value?.candidate) return
      const cand = previewData.value.candidate
      const source = cand.import_source
      if (source !== 'manual_bibcode' && source !== 'manual_doi' && source !== 'manual_form') {
        error.value = bi('请重新预览该文献。', 'Preview this paper again before importing.')
        return
      }
      const receipt = await literatureApi.confirmImport({
        client_request_id: crypto.randomUUID(),
        mode: previewData.value.mode,
        import_source: source,
        import_identifier: previewData.value.normalized_identifier || cand.import_identifier || null,
        candidate: cand,
        tags: parsedTags.value,
        note: duplicateResolution.value === 'update_metadata' ? '' : noteInput.value,
        duplicate_resolution: hasDuplicate.value ? duplicateResolution.value : 'skip',
        existing_item_id: existingItem.value?.id || null,
        expected_revision: existingItem.value?.revision || null,
      })
      await saveFulltexts(receipt, mode.value === 'manual' ? uploadedPdf.value : null)
      dialogEl.value?.close()
      emit('saved', receipt)
      return
    }

    if (mode.value === 'batch' && batchPreview.value) {
      const selected = (batchPreview.value.entries || []).filter(e =>
        batchSelectedIndices.value.includes(e.index),
      )
      if (!selected.length) {
        error.value = bi('请至少勾选一条文献再入库。', 'Select at least one entry to import.')
        return
      }
      const items: LiteratureBatchConfirmItem[] = selected.map(entry => {
        const override = batchRowResolutions.value[entry.index]
        return {
          index: entry.index,
          candidate: entry.candidate,
          resolution: override && override !== 'default' ? override : null,
          existing_item_id: entry.duplicate?.existing_item?.id || null,
          expected_revision: entry.duplicate?.existing_item?.revision || null,
          tags: [],
          note: '',
        }
      })
      const receipt = await literatureApi.confirmBatchImport({
        client_request_id: crypto.randomUUID(),
        format: batchPreview.value.detected_format,
        default_resolution: batchDefaultResolution.value,
        tags: parsedBatchTags.value,
        items,
      })
      dialogEl.value?.close()
      emit('saved', receipt)
      return
    }

    if (mode.value === 'zotero' && zoteroPreview.value) {
      const selected = (zoteroPreview.value.entries || []).filter(e =>
        zoteroSelectedKeys.value.includes(e.zotero_item_key),
      )
      if (!selected.length) {
        error.value = bi('请至少勾选一条 Zotero 文献再确认同步。', 'Select at least one Zotero item to sync.')
        return
      }
      const receipt = await literatureApi.confirmZoteroSync({
        client_request_id: crypto.randomUUID(),
        collection_key: zoteroPreview.value.collection_key || null,
        collection_name: zoteroPreview.value.collection_name || null,
        library_version: zoteroPreview.value.library_version ?? null,
        add_collection_tag: zoteroAddCollectionTag.value,
        default_resolution: zoteroDefaultResolution.value,
        tags: parsedZoteroTags.value,
        entries: selected,
      })
      await saveFulltexts(receipt)
      dialogEl.value?.close()
      emit('saved', receipt)
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : bi('保存文献失败。', 'Failed to save literature.')
  } finally {
    saving.value = false
  }
}

function importSourceLabel(source?: string) {
  if (source === 'manual_bibcode') return bi('手动导入 · ADS Bibcode', 'Import · ADS Bibcode')
  if (source === 'manual_doi') return bi('手动导入 · DOI（ADS 核验）', 'Import · DOI (ADS)')
  if (source === 'bibtex_import') return 'BibTeX'
  if (source === 'ris_import') return 'RIS'
  if (source === 'zotero_sync') return 'Zotero'
  return bi('手动导入 · 手工录入', 'Import · Manual')
}

function zoteroChangeBadge(status: 'new' | 'updated' | 'unchanged') {
  if (status === 'new') return { label: bi('新增', 'New'), cls: 'ui-pill-success' }
  if (status === 'updated') return { label: bi('更新', 'Updated'), cls: 'ui-pill-warning' }
  return { label: bi('未变', 'Unchanged'), cls: 'ui-pill-neutral' }
}

const canTriggerPreview = computed(() => {
  if (isBusy.value) return false
  if (mode.value === 'zotero') return Boolean(zoteroStatus.value?.connected)
  return true
})

const previewActionLabel = computed(() => {
  if (loadingPreview.value) return bi('正在解析核对…', 'Checking…')
  if (mode.value === 'identifier') return bi('检索并预览', 'Lookup & Preview')
  if (mode.value === 'manual') return bi('生成核对预览', 'Preview Entry')
  if (mode.value === 'batch') return bi('解析并查重预览', 'Parse & Preview')
  return bi('预览增量差异', 'Preview Sync Diff')
})

const confirmActionLabel = computed(() => {
  if (saving.value) return bi('正在写入文献库…', 'Saving…')
  if (mode.value === 'batch') {
    return bi(`确认导入 ${batchSelectedIndices.value.length} 篇`, `Import ${batchSelectedIndices.value.length} item(s)`)
  }
  if (mode.value === 'zotero') {
    return bi(`确认同步 ${zoteroSelectedKeys.value.length} 篇`, `Sync ${zoteroSelectedKeys.value.length} item(s)`)
  }
  if (hasDuplicate.value && duplicateResolution.value === 'skip') {
    return bi('确认保留现有条目', 'Keep Existing')
  }
  if (hasDuplicate.value && duplicateResolution.value === 'update_metadata') {
    return bi('确认更新书目并保留笔记', 'Update Metadata')
  }
  return bi('确认保存至文献库', 'Save to Library')
})

const confirmDisabled = computed(() => {
  if (isBusy.value) return true
  if (mode.value === 'batch') return batchSelectedIndices.value.length === 0
  if (mode.value === 'zotero') return zoteroSelectedKeys.value.length === 0
  return false
})

defineExpose({ open, close })
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="dialogEl"
      class="project-dialog lit-import-dialog" :class="{ 'connection-only': manageConnectionOnly }"
      aria-labelledby="lit-import-title"
      @cancel="isBusy && $event.preventDefault()"
      @close="zoteroApiKeyInput = ''"
    >
      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2 id="lit-import-title">{{ manageConnectionOnly ? bi('Zotero 连接', 'Zotero connection') : bi('导入与同步文献', 'Import & Sync Literature') }}</h2>
          <p v-if="!manageConnectionOnly" class="small muted">
            {{ bi('支持 ADS Bibcode / DOI 检索、上传 PDF 自动识别、BibTeX / RIS 批量解析及 Zotero 只读同步。', 'Import via ADS Bibcode/DOI, auto-extract from PDF, BibTeX/RIS batch, or read-only Zotero sync.') }}
          </p>
        </div>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="isBusy" @click="close">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>

      <StatusNotice v-if="error" :title="bi('导入未完成', 'Import Incomplete')" :message="error" @dismiss="error = ''" />

      <div v-if="!manageConnectionOnly && step === 'input'" class="ui-segmented lit-import-modes" role="tablist" :aria-label="bi('导入方式', 'Import mode')">
        <button
          type="button"
          role="tab"
          :aria-pressed="mode === 'identifier'"
          :class="{ active: mode === 'identifier' }"
          :disabled="isBusy"
          :data-tooltip="bi('按 DOI 或 ADS 文献编码检索并预览书目。', 'Look up a record by DOI or ADS bibcode.')"
          @click="switchMode('identifier')"
        >
          ADS / DOI
        </button>
        <button
          type="button"
          role="tab"
          :aria-pressed="mode === 'manual'"
          :class="{ active: mode === 'manual' }"
          :disabled="isBusy"
          :data-tooltip="bi('上传 PDF 或 Word 原文，自动识别书目信息。', 'Upload a PDF or Word file to auto-detect metadata.')"
          @click="switchMode('manual')"
        >
          {{ bi('上传文件识别', 'Upload File') }}
        </button>
        <button
          type="button"
          role="tab"
          :aria-pressed="mode === 'batch'"
          :class="{ active: mode === 'batch' }"
          :disabled="isBusy"
          :data-tooltip="bi('粘贴或上传 BibTeX / RIS 批量导入多条文献。', 'Paste or upload BibTeX / RIS to import many records at once.')"
          @click="switchMode('batch')"
        >
          {{ bi('BibTeX / RIS 批量', 'BibTeX / RIS') }}
        </button>
        <button
          type="button"
          role="tab"
          :aria-pressed="mode === 'zotero'"
          :class="{ active: mode === 'zotero' }"
          :disabled="isBusy"
          :data-tooltip="bi('从 Zotero 文献库只读同步到个人文献库。', 'Sync your Zotero library into your personal library (read-only).')"
          @click="switchMode('zotero')"
        >
          {{ bi('Zotero 同步', 'Zotero Sync') }}
        </button>
      </div>

      <div class="lit-import-body">
        <template v-if="step === 'input'">
          <!-- TAB 1: ADS / DOI -->
          <form v-if="mode === 'identifier'" class="lit-import-form" @submit.prevent="runPreview">
            <label class="lit-import-field">
              <span>{{ bi('ADS Bibcode、ADS 链接或 DOI', 'ADS Bibcode, ADS URL, or DOI') }}</span>
              <input
                v-model="identifierInput"
                type="text"
                maxlength="300"
                placeholder="例如：2018A&A...616A...1G 或 10.1051/0004-6361/201833051"
                autocomplete="off"
                :disabled="loadingPreview"
              />
            </label>

            <div v-if="notFoundHint" class="notice warning lit-notfound-box" role="status">
              <div class="lit-notfound-copy">
                <strong>{{ bi('未匹配到 ADS 记录', 'No ADS Match Found') }}</strong>
                <p>{{ notFoundHint }}</p>
              </div>
              <button type="button" class="button-secondary" @click="switchToManualWithIdentifier">
                {{ bi('转为手工录入 →', 'Switch to Manual →') }}
              </button>
            </div>
          </form>

          <!-- TAB 2: UPLOAD FILE AUTO-RECOGNITION (+ optional manual tweak) -->
          <form v-else-if="mode === 'manual'" class="lit-import-form" @submit.prevent="runPreview">
            <input
              ref="uploadFileInput"
              type="file"
              accept=".pdf,.bib,.bibtex,.ris,application/pdf"
              class="sr-only"
              :disabled="loadingPreview"
              @change="onPaperFileChange"
            />
            <div
              class="lit-file-dropzone"
              :class="{ 'is-dragging': uploadDragging, 'is-busy': loadingPreview }"
              role="button"
              tabindex="0"
              @dragover.prevent="uploadDragging = true"
              @dragleave.prevent="uploadDragging = false"
              @drop.prevent="onPaperFileDrop"
              @click="!loadingPreview && uploadFileInput?.click()"
              @keydown.enter.prevent="!loadingPreview && uploadFileInput?.click()"
              @keydown.space.prevent="!loadingPreview && uploadFileInput?.click()"
            >
              <div class="lit-file-drop-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12" /></svg>
              </div>
              <div class="lit-file-drop-copy">
                <b v-if="pdfExtraction && uploadedPdf" class="thinking-shimmer-text" role="status">
                  {{ bi(`正在识别「${uploadedPdf.name}」并核验书目…`, `Analyzing "${uploadedPdf.name}" and verifying metadata…`) }}
                </b>
                <b v-else-if="uploadedPdf">
                  {{ bi(`已选择：${uploadedPdf.name}（点击或拖拽替换文件）`, `Selected: ${uploadedPdf.name} (click or drop to replace)`) }}
                </b>
                <b v-else>
                  {{ bi('点击选择或拖拽 PDF 论文文件，自动识别书目信息', 'Click or drop a PDF paper to auto-recognize metadata') }}
                </b>
                <p class="small muted">
                  {{ bi('自动提取标题、作者、年份、DOI / arXiv 并优先向 NASA ADS 核验；也支持直接拖入 .bib / .ris 文件。', 'Automatically extracts title, authors, year, DOI / arXiv and verifies via NASA ADS; .bib / .ris also supported.') }}
                </p>
              </div>
            </div>

            <button
              type="button"
              class="lit-manual-toggle"
              :aria-expanded="showManualFields"
              @click="showManualFields = !showManualFields"
            >
              {{ showManualFields ? bi('收起手动填写表单 ▴', 'Hide manual fields ▴') : bi('没有文件？手动填写或补充书目字段 ▾', 'No file? Enter or edit fields manually ▾') }}
            </button>

            <div v-if="showManualFields" class="lit-import-form">
              <label class="lit-import-field">
                <span>{{ bi('标题 *', 'Title *') }}</span>
                <input
                  v-model="manualTitle"
                  type="text"
                  maxlength="500"
                  :placeholder="bi('输入论文完整标题', 'Full paper title')"
                  required
                  :disabled="loadingPreview"
                />
              </label>

              <div class="lit-import-grid">
                <label class="lit-import-field">
                  <span>{{ bi('作者（逗号或分号分隔）', 'Authors (comma or semicolon separated)') }}</span>
                  <input
                    v-model="manualAuthors"
                    type="text"
                    maxlength="500"
                    placeholder="Gaia Collaboration; Brown, A. G. A."
                    :disabled="loadingPreview"
                  />
                </label>

                <label class="lit-import-field">
                  <span>{{ bi('发表年份', 'Year') }}</span>
                  <input
                    v-model="manualYear"
                    type="number"
                    min="1"
                    max="9999"
                    placeholder="2023"
                    :disabled="loadingPreview"
                  />
                </label>
              </div>

              <label class="lit-import-field">
                <span>{{ bi('期刊 / 出处', 'Journal / Venue') }}</span>
                <input
                  v-model="manualPublication"
                  type="text"
                  maxlength="300"
                  placeholder="Astronomy & Astrophysics / ApJ / arXiv"
                  :disabled="loadingPreview"
                />
              </label>

              <div class="lit-import-grid">
                <label class="lit-import-field">
                  <span>{{ bi('DOI（选填）', 'DOI (optional)') }}</span>
                  <input
                    v-model="manualDoi"
                    type="text"
                    maxlength="256"
                    placeholder="10.1051/0004-6361/..."
                    :disabled="loadingPreview"
                  />
                </label>

                <label class="lit-import-field">
                  <span>{{ bi('ADS Bibcode（选填）', 'ADS Bibcode (optional)') }}</span>
                  <input
                    v-model="manualBibcode"
                    type="text"
                    maxlength="120"
                    placeholder="2023A&A...674A...1G"
                    :disabled="loadingPreview"
                  />
                </label>
              </div>

              <label class="lit-import-field">
                <span>{{ bi('摘要（选填）', 'Abstract (optional)') }}</span>
                <textarea
                  v-model="manualAbstract"
                  rows="3"
                  maxlength="10000"
                  :placeholder="bi('可选粘贴论文摘要…', 'Optional paper abstract…')"
                  :disabled="loadingPreview"
                />
              </label>
            </div>
          </form>

          <!-- TAB 3: BIBTEX / RIS BATCH -->
          <form v-else-if="mode === 'batch'" class="lit-import-form" @submit.prevent="runPreview">
            <input
              ref="batchFileInput"
              type="file"
              accept=".bib,.bibtex,.ris,.txt,text/plain"
              class="sr-only"
              @change="onBatchFileSelected"
            />
            <div class="lit-batch-toolbar">
              <button
                type="button"
                class="button-secondary"
                :disabled="loadingPreview"
                @click="batchFileInput?.click()"
              >
                {{ batchFilename ? bi(`已载入：${batchFilename}`, `Loaded: ${batchFilename}`) : bi('选择 .bib / .ris 文件（≤ 2 MiB）', 'Choose .bib / .ris file (<= 2 MiB)') }}
              </button>
              <div class="lit-batch-format">
                <UiSelect
                  v-model="batchFormat"
                  :options="batchFormatOptions"
                  :aria-label="bi('书目格式', 'Bibliography format')"
                  :disabled="loadingPreview"
                />
              </div>
            </div>

            <label class="lit-import-field">
              <span>{{ bi('或直接粘贴 BibTeX / RIS 内容（单批最多 100 条）', 'Or paste BibTeX / RIS text (up to 100 entries)') }}</span>
              <textarea
                v-model="batchContent"
                rows="8"
                class="lit-mono-textarea"
                placeholder="@ARTICLE{2018A&A...616A...1G,&#10;  author = {{Gaia Collaboration}},&#10;  title = {{Gaia Data Release 2}},&#10;  journal = {\aap},&#10;  year = 2018&#10;}"
                :disabled="loadingPreview"
              />
            </label>

            <label class="lit-checkbox-row">
              <input v-model="batchVerifyAds" type="checkbox" :disabled="loadingPreview" />
              <span>{{ bi('批量向 NASA ADS 核验前 25 条含 DOI / Bibcode 的文献元数据', 'Verify up to 25 DOI/Bibcode entries against NASA ADS') }}</span>
            </label>
          </form>

          <!-- TAB 4: ZOTERO READ-ONLY SYNC -->
          <div v-else class="lit-import-form">
            <p v-if="zoteroLoadingStatus" class="ui-empty-inline" role="status">
              {{ bi('正在检查 Zotero 连接状态…', 'Checking Zotero connection…') }}
            </p>

            <template v-else-if="!zoteroStatus?.connected">
              <form class="lit-import-form" autocomplete="off" @submit.prevent="connectZotero">
                <div class="lit-import-grid">
                  <label class="lit-import-field">
                    <span>Zotero User ID</span>
                    <input
                      v-model="zoteroUserIdInput"
                      type="text"
                      name="zotero-numeric-uid"
                      inputmode="numeric"
                      maxlength="32"
                      placeholder="1234567"
                      autocomplete="off"
                      autocapitalize="off"
                      autocorrect="off"
                      :spellcheck="false"
                      data-lpignore="true"
                      data-1p-ignore
                      data-form-type="other"
                      :disabled="zoteroConnecting"
                    />
                  </label>
                  <label class="lit-import-field">
                    <span>{{ bi('Zotero 只读 API Key', 'Zotero Read-Only API Key') }}</span>
                    <input
                      v-model="zoteroApiKeyInput"
                      class="lit-secret-input"
                      type="text"
                      name="zotero-readonly-token"
                      maxlength="128"
                      :placeholder="bi('输入 Zotero 只读 API Key', 'Enter Zotero read-only API Key')"
                      autocomplete="off"
                      autocapitalize="off"
                      autocorrect="off"
                      :spellcheck="false"
                      data-lpignore="true"
                      data-1p-ignore
                      data-form-type="other"
                      :disabled="zoteroConnecting"
                    />
                  </label>
                </div>
                <div class="lit-zotero-bind-row">
                  <button type="submit" class="button-primary" :disabled="zoteroConnecting">
                    {{ zoteroConnecting ? bi('正在验证密钥…', 'Verifying…') : bi('验证并绑定只读密钥', 'Verify & Connect') }}
                  </button>
                </div>

                <div class="lit-zotero-guide">
                  <div class="lit-zotero-guide-head">
                    <strong>{{ bi('如何获取 User ID 与只读 API Key', 'How to get your User ID & Read-Only Key') }}</strong>
                    <a
                      href="https://www.zotero.org/settings/security#applications"
                      target="_blank"
                      rel="noopener noreferrer"
                      class="lit-zotero-guide-link"
                    >
                      {{ bi('前往 Zotero 安全设置 ↗', 'Open Zotero Security Settings ↗') }}
                    </a>
                  </div>
                  <ol class="lit-zotero-steps">
                    <li>
                      {{ bi('确保 Zotero 客户端已开启云同步，然后打开上方 Zotero 安全设置页。', 'Make sure Zotero sync is enabled, then open the Zotero Security Settings link above.') }}
                    </li>
                    <li>
                      {{ bi('复制页面中显示的纯数字 userID，填入左侧「Zotero User ID」。', 'Copy the numeric userID shown on the page into "Zotero User ID".') }}
                    </li>
                    <li>
                      {{ bi('点击 Create new private key，仅勾选 Allow library access（无需写权限），保存后复制密钥填入右侧。', 'Click "Create new private key", check only "Allow library access" (read-only), save, and paste the key.') }}
                    </li>
                  </ol>
                </div>
              </form>
            </template>

            <template v-else>
              <div class="lit-zotero-status-bar">
                <div class="lit-zotero-meta">
                  <span class="ui-pill ui-pill-success">{{ bi('Zotero 已绑定', 'Connected') }}</span>
                  <span class="ui-pill ui-pill-mono">ID: {{ zoteroStatus.zotero_user_id }}</span>
                  <span v-if="zoteroStatus.key_hint" class="ui-pill ui-pill-mono">Key: {{ zoteroStatus.key_hint }}</span>
                  <span v-if="zoteroStatus.last_synced_at" class="small muted">
                    {{ bi('上次同步：', 'Last sync: ') }}{{ formatUtc(zoteroStatus.last_synced_at) }}
                  </span>
                </div>
                <button
                  type="button"
                  class="button-secondary lit-compact-btn"
                  :disabled="isBusy"
                  @click="disconnectZotero"
                >
                  {{ zoteroDisconnecting ? bi('解绑中…', 'Disconnecting…') : bi('解绑', 'Disconnect') }}
                </button>
              </div>

              <div v-if="zoteroStatus.write_warning" class="lit-inline-hint is-warning" role="status">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <circle cx="12" cy="12" r="9" />
                  <path d="M12 8v4.5M12 16h.01" />
                </svg>
                <span>{{ zoteroStatus.write_warning }}</span>
              </div>

              <div v-if="!manageConnectionOnly" class="lit-import-grid">
                <label class="lit-import-field">
                  <span>{{ bi('同步范围（Collection）', 'Collection Scope') }}</span>
                  <UiSelect
                    v-model="zoteroCollectionKey"
                    :options="zoteroCollectionOptions"
                    :aria-label="bi('选择 Zotero 集合', 'Select Zotero collection')"
                    :disabled="loadingPreview"
                  />
                </label>
                <label class="lit-import-field">
                  <span>{{ bi('单次拉取上限', 'Fetch Limit') }}</span>
                  <UiSelect
                    v-model="zoteroLimit"
                    :options="zoteroLimitOptions"
                    :aria-label="bi('单次拉取上限', 'Fetch limit')"
                    :disabled="loadingPreview"
                  />
                </label>
              </div>
            </template>
          </div>
        </template>

        <!-- STEP 2A: SINGLE PREVIEW (IDENTIFIER / UPLOAD FILE / MANUAL) -->
        <template v-else-if="(mode === 'identifier' || mode === 'manual') && previewData?.candidate">
          <p v-if="previewData.message" class="notice info small lit-preview-msg" role="status">
            {{ previewData.message }}
          </p>
          <section class="ui-card lit-preview-card" :aria-label="bi('书目信息核对预览', 'Bibliography preview')">
            <div class="lit-preview-kicker">
              <span class="ui-pill" :class="previewData.candidate.provider === 'ADS' ? 'ui-pill-ads' : 'ui-pill-neutral'">
                {{ importSourceLabel(previewData.candidate.import_source) }}
              </span>
              <span v-if="previewData.candidate.year" class="ui-pill ui-pill-neutral">
                {{ previewData.candidate.year }}
              </span>
              <span v-if="previewData.candidate.citation_count != null" class="ui-pill ui-pill-neutral">
                {{ bi(`被引 ${previewData.candidate.citation_count}`, `${previewData.candidate.citation_count} cites`) }}
              </span>
            </div>

            <h3 class="lit-preview-title">{{ previewData.candidate.title || bi('未提供标题', 'Untitled') }}</h3>
            <p class="small muted">
              {{ (previewData.candidate.authors || []).length ? (previewData.candidate.authors || []).slice(0, 6).join('、') : bi('作者未提供', 'Authors unavailable') }}{{ (previewData.candidate.authors || []).length > 6 ? ' 等' : '' }}
            </p>

            <div class="ui-pill-list">
              <span v-if="previewData.candidate.publication" class="ui-pill ui-pill-neutral">
                {{ previewData.candidate.publication }}
              </span>
              <span v-if="previewData.candidate.bibcode" class="ui-pill ui-pill-mono">
                Bibcode: {{ previewData.candidate.bibcode }}
              </span>
              <span v-if="previewData.candidate.arxiv_id" class="ui-pill ui-pill-mono">
                arXiv: {{ previewData.candidate.arxiv_id }}
              </span>
              <span v-for="d in previewData.candidate.doi" :key="d" class="ui-pill ui-pill-mono">
                DOI: {{ d }}
              </span>
            </div>

            <p v-if="previewData.candidate.abstract" class="lit-preview-abstract">
              {{ previewData.candidate.abstract.slice(0, 320) }}{{ previewData.candidate.abstract.length > 320 ? '…' : '' }}
            </p>
          </section>

          <section v-if="previewData.duplicate" class="lit-dup-panel" :aria-label="bi('重复与冲突核对', 'Duplicate check')">
            <div class="lit-dup-head">
              <span class="ui-pill ui-pill-warning">
                {{
                  duplicateMatchKind === 'exact_bibcode'
                    ? bi('Bibcode 重复匹配', 'Exact Bibcode Match')
                    : duplicateMatchKind === 'exact_doi'
                      ? bi('DOI 重复匹配', 'Exact DOI Match')
                      : bi('疑似重复（标题与年份相近）', 'Possible Duplicate')
                }}
              </span>
              <p class="small">{{ previewData.duplicate.summary }}</p>
            </div>

            <div class="lit-dup-preserve">
              <strong>{{ bi('已有条目标签与笔记将完整保留：', 'Existing tags & notes will be preserved: ') }}</strong>
              <span>
                {{ bi(`现有 ${existingItem?.tags?.length || 0} 个标签`, `${existingItem?.tags?.length || 0} tags`) }}
                <template v-if="existingItem?.tags?.length">（{{ existingItem.tags.slice(0, 4).map(t => `#${t}`).join(' ') }}）</template>
                · {{ existingItem?.note ? `「${existingItem.note.slice(0, 48)}${existingItem.note.length > 48 ? '…' : ''}」` : bi('暂无笔记', 'No note') }}
              </span>
            </div>

            <div v-if="(previewData.duplicate.conflicts || []).length" class="lit-conflict-wrap">
              <table class="lit-conflict-table">
                <thead>
                  <tr>
                    <th>{{ bi('冲突字段', 'Field') }}</th>
                    <th>{{ bi('库中已有值', 'Existing') }}</th>
                    <th>{{ bi('本次导入值', 'Incoming') }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="c in previewData.duplicate.conflicts" :key="c.field">
                    <td><strong>{{ c.label }}</strong></td>
                    <td>{{ c.existing_value }}</td>
                    <td>{{ c.incoming_value }}</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div class="lit-dup-choices" role="radiogroup" :aria-label="bi('重复处理方式', 'Duplicate resolution')">
              <button
                type="button"
                class="ui-choice-card lit-dup-choice"
                :aria-pressed="duplicateResolution === 'skip'"
                @click="duplicateResolution = 'skip'"
              >
                <strong>{{ bi('保留现有条目（不重复导入）', 'Keep existing item (skip)') }}</strong>
                <small>{{ bi('保持库中现有书目、标签与笔记不变。', 'Leave library metadata, tags, and notes unchanged.') }}</small>
              </button>
              <button
                type="button"
                class="ui-choice-card lit-dup-choice"
                :aria-pressed="duplicateResolution === 'update_metadata'"
                @click="duplicateResolution = 'update_metadata'"
              >
                <strong>{{ bi('更新书目信息（保留原有标签与笔记）', 'Update metadata (preserve tags & notes)') }}</strong>
                <small>{{ bi('仅更新标题、作者、年份、出处与摘要。', 'Refresh bibliographic fields only.') }}</small>
              </button>
              <button
                v-if="!isExactDuplicate"
                type="button"
                class="ui-choice-card lit-dup-choice"
                :aria-pressed="duplicateResolution === 'save_as_new'"
                @click="duplicateResolution = 'save_as_new'"
              >
                <strong>{{ bi('确认为不同文献，作为新条目保存', 'Save as distinct new entry') }}</strong>
                <small>{{ bi('仅在标题相近但确属不同文献时使用。', 'Use when similar title refers to a different paper.') }}</small>
              </button>
            </div>
          </section>

          <div v-if="!hasDuplicate || duplicateResolution !== 'skip'" class="lit-import-extras">
            <label class="lit-import-field">
              <span>
                {{
                  duplicateResolution === 'update_metadata' && hasDuplicate
                    ? bi('追加标签（选填，逗号分隔）', 'Append tags (optional, comma-separated)')
                    : bi('初始标签（选填，逗号分隔）', 'Initial tags (optional, comma-separated)')
                }}
              </span>
              <input
                v-model="tagsInput"
                type="text"
                maxlength="240"
                :placeholder="bi('例如：星团, Gaia DR4, 重点精读', 'e.g., open-cluster, Gaia DR4')"
                :disabled="saving"
              />
            </label>

            <label v-if="!hasDuplicate || duplicateResolution === 'save_as_new'" class="lit-import-field">
              <span>{{ bi('个人阅读笔记（选填）', 'Personal note (optional)') }}</span>
              <textarea
                v-model="noteInput"
                rows="2"
                maxlength="4000"
                :placeholder="bi('记录导入原因或初步笔记…', 'Initial notes…')"
                :disabled="saving"
              />
            </label>
          </div>
        </template>

        <!-- STEP 2B: BATCH BIBTEX / RIS PREVIEW -->
        <template v-else-if="mode === 'batch' && batchPreview">
          <div class="lit-batch-summary">
            <span class="ui-pill ui-pill-ads">{{ batchPreview.detected_format.toUpperCase() }}</span>
            <span class="ui-pill ui-pill-neutral">
              {{ bi(`解析 ${batchPreview.total_parsed} 篇`, `${batchPreview.total_parsed} parsed`) }}
            </span>
            <span v-if="batchPreview.ads_verified_count" class="ui-pill ui-pill-success">
              {{ bi(`ADS 核验 ${batchPreview.ads_verified_count} 篇`, `${batchPreview.ads_verified_count} ADS verified`) }}
            </span>
            <span v-if="batchDuplicateCount" class="ui-pill ui-pill-warning">
              {{ bi(`重复 ${batchDuplicateCount} 篇`, `${batchDuplicateCount} duplicates`) }}
            </span>
          </div>

          <p v-for="w in batchPreview.warnings || []" :key="w" class="notice warning small">{{ w }}</p>

          <div class="lit-import-grid">
            <label class="lit-import-field">
              <span>{{ bi('重复条目默认策略', 'Default Duplicate Strategy') }}</span>
              <UiSelect
                v-model="batchDefaultResolution"
                :options="defaultResolutionOptions"
                :aria-label="bi('重复条目默认策略', 'Default duplicate strategy')"
                :disabled="saving"
              />
            </label>
            <label class="lit-import-field">
              <span>{{ bi('批量追加标签（选填）', 'Batch Tags (optional)') }}</span>
              <input
                v-model="batchTagsInput"
                type="text"
                maxlength="240"
                :placeholder="bi('例如：论文参考, 2026综述', 'e.g., thesis-refs, review')"
                :disabled="saving"
              />
            </label>
          </div>

          <div class="lit-batch-list-head">
            <label class="lit-checkbox-row">
              <input
                type="checkbox"
                :checked="(batchPreview.entries?.length ?? 0) > 0 && batchSelectedIndices.length === (batchPreview.entries?.length ?? 0)"
                @change="toggleAllBatchRows"
              />
              <span>{{ bi(`已选 ${batchSelectedIndices.length} / ${(batchPreview.entries?.length ?? 0)}`, `${batchSelectedIndices.length} / ${(batchPreview.entries?.length ?? 0)} selected`) }}</span>
            </label>
          </div>

          <ul class="lit-batch-list">
            <li v-for="entry in batchPreview.entries" :key="entry.index" class="lit-batch-row">
              <input
                type="checkbox"
                :checked="batchSelectedIndices.includes(entry.index)"
                :disabled="saving"
                @change="toggleBatchRow(entry.index)"
              />
              <div class="lit-batch-row-body">
                <div class="lit-batch-row-top">
                  <span v-if="entry.citekey" class="ui-pill ui-pill-mono">{{ entry.citekey }}</span>
                  <span v-if="entry.candidate.year" class="ui-pill ui-pill-neutral">{{ entry.candidate.year }}</span>
                  <span v-if="entry.ads_verified" class="ui-pill ui-pill-ads">ADS</span>
                  <span v-if="entry.duplicate" class="ui-pill ui-pill-warning">
                    {{ bi('已有重复', 'Duplicate') }}
                  </span>
                </div>
                <strong class="lit-batch-row-title">{{ entry.candidate.title || bi('未提供标题', 'Untitled') }}</strong>
                <p class="small muted lit-batch-row-sub">
                  {{ (entry.candidate.authors || []).slice(0, 3).join('、') || bi('作者未知', 'Unknown authors') }}{{ (entry.candidate.authors || []).length > 3 ? ' 等' : '' }}
                  <template v-if="entry.candidate.publication"> · {{ entry.candidate.publication }}</template>
                </p>
              </div>
              <div v-if="entry.duplicate" class="lit-batch-row-action">
                <UiSelect
                  :model-value="batchRowResolutions[entry.index] || 'default'"
                  :options="rowResolutionOptions(entry.duplicate.match_kind === 'exact_bibcode' || entry.duplicate.match_kind === 'exact_doi')"
                  :aria-label="bi('单条重复处理', 'Entry duplicate action')"
                  :disabled="saving"
                  @update:model-value="val => { batchRowResolutions[entry.index] = val }"
                />
              </div>
            </li>
          </ul>
        </template>

        <!-- STEP 2C: ZOTERO INCREMENTAL DIFF PREVIEW -->
        <template v-else-if="mode === 'zotero' && zoteroPreview">
          <div class="lit-batch-summary">
            <span class="ui-pill ui-pill-neutral">
              {{ bi(`拉取 ${zoteroPreview.total_fetched} 条`, `${zoteroPreview.total_fetched} fetched`) }}
            </span>
            <span class="ui-pill ui-pill-success">
              {{ bi(`新增 ${zoteroPreview.new_count}`, `${zoteroPreview.new_count} new`) }}
            </span>
            <span class="ui-pill ui-pill-warning">
              {{ bi(`更新 ${zoteroPreview.updated_count}`, `${zoteroPreview.updated_count} updated`) }}
            </span>
            <span class="ui-pill ui-pill-neutral">
              {{ bi(`未变 ${zoteroPreview.unchanged_count}`, `${zoteroPreview.unchanged_count} unchanged`) }}
            </span>
          </div>

          <p v-for="w in zoteroPreview.warnings || []" :key="w" class="notice warning small">{{ w }}</p>

          <div class="lit-import-grid">
            <label class="lit-import-field">
              <span>{{ bi('已存在条目处理策略', 'Existing Item Policy') }}</span>
              <UiSelect
                v-model="zoteroDefaultResolution"
                :options="defaultResolutionOptions"
                :aria-label="bi('已存在条目处理策略', 'Existing item policy')"
                :disabled="saving"
              />
            </label>
            <label class="lit-import-field">
              <span>{{ bi('额外追加标签（选填）', 'Extra Tags (optional)') }}</span>
              <input
                v-model="zoteroTagsInput"
                type="text"
                maxlength="240"
                :placeholder="bi('例如：Zotero同步', 'e.g., zotero-sync')"
                :disabled="saving"
              />
            </label>
          </div>

          <label class="lit-checkbox-row">
            <input v-model="zoteroAddCollectionTag" type="checkbox" :disabled="saving" />
            <span>{{ bi('保留 Zotero 集合名作为标签（zotero:<集合名>）', 'Preserve Zotero collection names as tags (zotero:<name>)') }}</span>
          </label>

          <div v-if="!(zoteroPreview.entries || []).length" class="ui-empty-inline">
            {{ bi('该范围内没有可同步的文献条目。', 'No entries found in this Zotero scope.') }}
          </div>
          <template v-else>
            <div class="lit-batch-list-head">
              <label class="lit-checkbox-row">
                <input
                  type="checkbox"
                  :checked="zoteroSelectedKeys.length === (zoteroPreview.entries?.length ?? 0)"
                  @change="toggleAllZoteroRows"
                />
                <span>{{ bi(`已选 ${zoteroSelectedKeys.length} / ${(zoteroPreview.entries?.length ?? 0)}`, `${zoteroSelectedKeys.length} / ${(zoteroPreview.entries?.length ?? 0)} selected`) }}</span>
              </label>
            </div>
            <ul class="lit-batch-list">
              <li v-for="entry in zoteroPreview.entries" :key="entry.zotero_item_key" class="lit-batch-row">
                <input
                  type="checkbox"
                  :checked="zoteroSelectedKeys.includes(entry.zotero_item_key)"
                  :disabled="saving"
                  @change="toggleZoteroRow(entry.zotero_item_key)"
                />
                <div class="lit-batch-row-body">
                  <div class="lit-batch-row-top">
                    <span class="ui-pill" :class="zoteroChangeBadge(entry.change_status).cls">
                      {{ zoteroChangeBadge(entry.change_status).label }}
                    </span>
                    <span v-if="entry.candidate.year" class="ui-pill ui-pill-neutral">{{ entry.candidate.year }}</span>
                    <span v-if="entry.candidate.bibcode" class="ui-pill ui-pill-mono">{{ entry.candidate.bibcode }}</span>
                  </div>
                  <strong class="lit-batch-row-title">{{ entry.candidate.title || bi('未提供标题', 'Untitled') }}</strong>
                  <p class="small muted lit-batch-row-sub">
                    {{ (entry.candidate.authors || []).slice(0, 3).join('、') || bi('作者未知', 'Unknown authors') }}
                    <template v-if="entry.candidate.publication"> · {{ entry.candidate.publication }}</template>
                  </p>
                </div>
              </li>
            </ul>
          </template>
        </template>
      </div>

      <div v-if="step === 'preview' && canSaveFulltext" class="ui-pill-list">
        <label><input v-model="includeFulltext" type="checkbox" :disabled="isBusy" />
          {{ uploadedPdf ? bi('将 PDF 保存到个人文献库', 'Save PDF to personal library') : bi('获取可用全文并保存到个人文献库', 'Save available full text to personal library') }}</label>
        <span v-if="progress" role="status">{{ progress }}</span>
      </div>
      <div class="project-actions lit-import-footer">
        <button
          v-if="allowDocumentUpload && step === 'input'"
          type="button"
          class="button-secondary lit-document-upload"
          :disabled="isBusy"
          @click="emit('upload')"
        >
          {{ bi('上传文档', 'Upload document') }}
        </button>
        <button
          v-if="step === 'preview'"
          type="button"
          class="button-secondary"
          :disabled="isBusy"
          @click="backToInputFromPreview"
        >
          {{ bi('← 返回修改', '← Back') }}
        </button>
        <button v-if="pdfExtraction" type="button" class="button-secondary" @click="stopPdfExtraction">
          {{ bi('中止识别', 'Stop recognition') }}
        </button>
        <button v-else type="button" class="button-secondary" :disabled="isBusy" @click="close">
          {{ manageConnectionOnly ? bi('完成', 'Done') : bi('取消', 'Cancel') }}
        </button>
        <button
          v-if="step === 'input' && mode === 'manual' && uploadedPdf && !pdfExtraction"
          type="button"
          :class="showManualFields ? 'button-secondary' : 'button-primary'"
          :disabled="isBusy"
          @click="recognizeSelectedPdf"
        >
          {{ bi('重新识别', 'Retry recognition') }}
        </button>
        <button
          v-if="!manageConnectionOnly && step === 'input' && (mode !== 'zotero' || zoteroStatus?.connected) && (mode !== 'manual' || showManualFields)"
          type="button"
          class="button-primary"
          :disabled="!canTriggerPreview"
          @click="runPreview"
        >
          {{ previewActionLabel }}
        </button>
        <button
          v-else-if="step === 'preview'"
          type="button"
          class="button-primary"
          :disabled="confirmDisabled"
          @click="confirmSave"
        >
          {{ confirmActionLabel }}
        </button>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.lit-import-dialog {
  width: min(740px, calc(100vw - 24px));
  height: min(560px, calc(100dvh - 40px));
  max-height: min(88dvh, 780px);
  overflow: hidden;
}

.lit-import-dialog.connection-only { width: min(600px, calc(100vw - 24px)); height: fit-content; min-height: 0; max-height: min(88dvh, 780px) }
.lit-import-dialog.connection-only .lit-import-body { flex: 0 1 auto }
.lit-import-dialog[open] {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.lit-import-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 6px;
  margin: 0 -6px;
}

.lit-import-body > * {
  flex-shrink: 0;
}

.lit-import-modes {
  flex: none;
  align-self: flex-start;
  flex-wrap: wrap;
}

.lit-import-form,
.lit-import-extras {
  display: grid;
  gap: 12px;
}

.lit-import-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.lit-import-field {
  display: grid;
  gap: 5px;
  font-size: 13px;
  color: var(--ink);
}

.lit-import-field > span {
  font-weight: 550;
}

.lit-import-field input,
.lit-import-field textarea {
  width: 100%;
  box-sizing: border-box;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  padding: 9px 11px;
  font: inherit;
}

.lit-mono-textarea {
  font-family: var(--font-mono) !important;
  font-size: 12px !important;
  line-height: 1.5;
}

.lit-secret-input[type='text'] {
  -webkit-text-security: disc;
}

.lit-secret-input::placeholder {
  -webkit-text-security: none;
}

.lit-file-dropzone {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 22px 18px;
  border-radius: var(--radius-card);
  border: 1.5px dashed var(--line-strong);
  background: var(--surface-subtle);
  cursor: pointer;
  transition: border-color 160ms var(--ease-out), background 160ms var(--ease-out);
}

.lit-file-dropzone:hover,
.lit-file-dropzone.is-dragging {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.lit-file-dropzone.is-busy {
  cursor: wait;
  opacity: 0.85;
}

.lit-file-drop-icon {
  flex: none;
  width: 40px;
  height: 40px;
  border-radius: 10px;
  background: var(--surface-card);
  border: 1px solid var(--line);
  display: grid;
  place-items: center;
  color: var(--accent);
}

.lit-file-drop-icon svg {
  width: 20px;
  height: 20px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.lit-file-drop-copy {
  min-width: 0;
  display: grid;
  gap: 4px;
}

.lit-file-drop-copy b {
  font-size: 13.5px;
  color: var(--ink);
  word-break: break-word;
}

.lit-file-drop-copy p {
  margin: 0;
  line-height: 1.5;
}

.lit-manual-toggle {
  justify-self: start;
  padding: 3px 8px;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  font-weight: 550;
  box-shadow: none;
  cursor: pointer;
}

.lit-manual-toggle:hover {
  color: var(--accent);
  background: var(--accent-soft);
}

.lit-batch-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.lit-batch-format {
  min-width: 210px;
}

.lit-checkbox-row {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--ink);
  cursor: pointer;
}

.lit-checkbox-row input[type='checkbox'] {
  width: 15px;
  height: 15px;
  accent-color: var(--accent);
}

.lit-zotero-bind-row {
  display: flex;
  justify-content: flex-start;
}

.lit-zotero-guide {
  display: grid;
  gap: 8px;
  padding: 12px 14px;
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
}

.lit-zotero-guide-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.lit-zotero-guide-head strong {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
}

.lit-zotero-guide-link {
  font-size: 12.5px;
  font-weight: 550;
  color: var(--accent);
  text-decoration: none;
}

.lit-zotero-guide-link:hover {
  text-decoration: underline;
}

.lit-zotero-steps {
  margin: 0;
  padding-left: 18px;
  display: grid;
  gap: 5px;
  font-size: 12.5px;
  line-height: 1.55;
  color: var(--muted);
}

.lit-zotero-status-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
}

.lit-zotero-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.lit-compact-btn {
  padding: 6px 12px;
  font-size: 12.5px;
}

.lit-batch-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.lit-batch-list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--line);
}

.lit-batch-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 8px;
  max-height: 310px;
  overflow-y: auto;
}

.lit-batch-row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: start;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-card);
}

.lit-batch-row input[type='checkbox'] {
  margin-top: 3px;
  accent-color: var(--accent);
}

.lit-batch-row-body {
  min-width: 0;
  display: grid;
  gap: 4px;
}

.lit-batch-row-top {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.lit-batch-row-title {
  font-size: 13.5px;
  line-height: 1.4;
  color: var(--ink);
  word-break: break-word;
}

.lit-batch-row-sub {
  margin: 0;
  font-size: 12px;
}

.lit-batch-row-action {
  min-width: 132px;
}

.lit-notfound-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.lit-notfound-copy p {
  margin: 4px 0 0;
  font-size: 13px;
}

.lit-preview-card {
  padding: 14px;
  display: grid;
  gap: 8px;
}

.lit-preview-kicker {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.lit-preview-title {
  margin: 0;
  font-size: 15.5px;
  line-height: 1.4;
  color: var(--ink);
}

.lit-preview-abstract {
  margin: 4px 0 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--muted);
}

.lit-dup-panel {
  display: grid;
  gap: 10px;
  padding: 12px 14px;
  border-radius: var(--radius-card);
  border: 1px solid color-mix(in srgb, var(--warning) 24%, var(--line));
  background: color-mix(in srgb, var(--warning) 6%, var(--surface-subtle));
}

.lit-inline-hint {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.55;
}

.lit-inline-hint.is-warning {
  border-color: color-mix(in srgb, var(--warning) 22%, var(--line));
  background: color-mix(in srgb, var(--warning) 6%, var(--surface-subtle));
  color: color-mix(in srgb, var(--warning) 78%, var(--ink));
}

.lit-inline-hint svg {
  flex: none;
  width: 15px;
  height: 15px;
  margin-top: 2px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: 0.9;
}

.lit-dup-head {
  display: grid;
  gap: 6px;
}

.lit-dup-head p {
  margin: 0;
}

.lit-dup-preserve {
  font-size: 12.5px;
  color: var(--ink);
  line-height: 1.5;
}

.lit-conflict-wrap {
  overflow-x: auto;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-card);
}

.lit-conflict-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.lit-conflict-table th,
.lit-conflict-table td {
  padding: 7px 10px;
  text-align: left;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
  word-break: break-word;
}

.lit-conflict-table th {
  background: var(--surface-subtle);
  color: var(--muted);
  font-weight: 600;
}

.lit-dup-choices {
  display: grid;
  gap: 8px;
}

.lit-dup-choice {
  text-align: left;
  display: grid;
  gap: 2px;
  padding: 10px 12px;
}

.lit-dup-choice small {
  color: var(--muted);
  font-size: 12px;
}

.lit-import-footer {
  flex: none;
  flex-wrap: wrap;
  margin-top: 0;
  border-top: 1px solid var(--line);
  padding-top: 12px;
}

.lit-document-upload {
  margin-inline-end: auto;
}

@media (max-width: 640px) {
  .lit-import-grid {
    grid-template-columns: 1fr;
  }

  .lit-batch-row {
    grid-template-columns: auto minmax(0, 1fr);
  }

  .lit-batch-row-action {
    grid-column: 2;
  }
}
</style>
