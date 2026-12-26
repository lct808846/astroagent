<script setup lang="ts">
import LibraryUpload from '../components/LibraryUpload.vue'
import LibraryOverview from '../components/LibraryOverview.vue'
import LiteratureSpaceNav from '../components/LiteratureSpaceNav.vue'
import { preferences } from '../stores/workspacePreferences'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError, safeLink } from '../api'
import '../catalog-workspace.css'
import '../literature-rail.css'
import LibraryFilters from '../components/LibraryFilters.vue'
import PrivateLibraryFiles from '../components/PrivateLibraryFiles.vue'
import { emptyFilters, libraryStatus } from '../api/library'
import { literatureApi } from '../api/literature'
import LiteratureStart from '../components/LiteratureStart.vue'
import LiteratureImportDialog, { type ImportDialogMode } from '../components/LiteratureImportDialog.vue'
import LiteratureKnowledgePanel from '../components/LiteratureKnowledgePanel.vue'
import LiteraturePushPaperDialog from '../components/LiteraturePushPaperDialog.vue'
import LiteratureRelationsPanel from '../components/LiteratureRelationsPanel.vue'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import UiSelect, { type UiSelectOption } from '../components/UiSelect.vue'
import WorkspaceAccountMenu from '../components/WorkspaceAccountMenu.vue'
import { useI18n } from '../stores/locale'
import type {
  LiteratureItem,
  LiteratureListResponse,
  LiteraturePushToPaperResponse,
  LiteratureSaveReceipt,
  LiteratureTranslateResponse,
} from '../types'
import { useSidebarResize } from '../utils/useSidebarResize'

const route = useRoute()
const router = useRouter()
const { bi } = useI18n()
const selectionMode = ref(false)
const selectedIds = ref<string[]>([])
const exporting = ref(false)
const pushPaperDialog = ref<InstanceType<typeof LiteraturePushPaperDialog> | null>(null)
const sidebar = ref<HTMLElement | null>(null)
const { width: sidebarWidth, resizing: resizingSidebar, start: startSidebarResize, step: stepSidebarResize, reset: resetSidebarResize } = useSidebarResize(sidebar, {
  storageKey: 'astroagent.literature.sidebar_width.v1',
  minWidth: 248,
  maxWidth: 540,
  defaultWidth: 282,
})

function isCompactViewport() {
  return typeof window !== 'undefined' && window.matchMedia('(max-width: 980px)').matches
}

const mobilePane = ref<'list' | 'detail'>(
  typeof route.params.itemId === 'string' && route.params.itemId ? 'detail' : 'list',
)
const searchText = ref('')
const filters = ref(emptyFilters())
const services = ref<{ private: boolean | null; public: boolean }>({ private: null, public: false })
const importIdentifier = ref('')
const mobileFiltersOpen = ref(false)
const listScroll = ref<HTMLElement | null>(null)
const detailScroll = ref<HTMLElement | null>(null)
let mobileListTop = 0
function jumpToDetailSection(section: 'abstract' | 'origin' | 'personal') {
  const heading = detailScroll.value?.querySelector<HTMLElement>(`#lit-sec-${section}`)
  heading?.focus({ preventScroll: true })
  heading?.scrollIntoView({ block: 'start' })
}
const selectedYear = ref<number | ''>('')
const selectedTag = ref(typeof route.query.tag === 'string' ? route.query.tag : '')
const refinedFilterCount = computed(() => Number(selectedYear.value !== '') + Number(Boolean(selectedTag.value)))
const yearOptions = computed<UiSelectOption<number | ''>[]>(() => [
  { value: '', label: '全部' },
  ...(listing.value.available_years || []).map(yr => ({ value: yr, label: String(yr) })),
])
const page = ref(1)
const pageSize = Number(preferences.literatureRows)

const listing = ref<LiteratureListResponse>({
  items: [],
  total: 0,
  page: 1,
  page_size: pageSize,
  has_more: false,
  available_years: [],
  available_tags: [],
})
const listLoading = ref(false)
const listError = ref('')

const activeItem = ref<LiteratureItem | null>(null)
const detailLoading = ref(false)
const detailError = ref('')

const draftTags = ref<string[]>([])
const newTagInput = ref('')
const draftNote = ref('')
const saving = ref(false)
const saveNotice = ref('')
const saveError = ref('')
const conflictDetected = ref(false)
const bibcodeCopied = ref(false)

const translating = ref(false)
const translateError = ref('')
const translated = ref<LiteratureTranslateResponse | null>(null)

const deleteDialog = ref<HTMLDialogElement | null>(null)
const deleting = ref(false)
const deleteError = ref('')
const fileUpload = ref<InstanceType<typeof LibraryUpload>>()
const attachmentRevision = ref(0)
const importWarning = ref('')
async function privateFileSaved(id: string) {
  attachmentRevision.value++
  filters.value = emptyFilters()
  searchText.value = selectedTag.value = selectedYear.value = ''
  await fetchList(true)
  if (route.path.startsWith('/literature')) await openItem(id)
}
function attachmentsChanged() {
  attachmentRevision.value++
  void fetchList()
}

const importDialog = ref<InstanceType<typeof LiteratureImportDialog> | null>(null)
const importToast = ref('')

let searchTimer: ReturnType<typeof setTimeout> | undefined
let copyTimer: ReturnType<typeof setTimeout> | undefined
let listToken = 0
let detailToken = 0

const routeItemId = computed(() =>
  typeof route.params.itemId === 'string' && route.params.itemId ? route.params.itemId : '',
)

const hasActiveFilter = computed(() =>
  Boolean(Object.values(filters.value).some(Boolean) || searchText.value.trim() || selectedYear.value !== '' || selectedTag.value),
)

const isLibraryCompletelyEmpty = computed(() =>
  !listLoading.value && !listError.value && listing.value.total === 0 && !hasActiveFilter.value,
)

const totalPages = computed(() => Math.max(1, Math.ceil((listing.value.total || 0) / pageSize)))

const suggestedTags = computed(() =>
  (listing.value.available_tags || []).filter(
    tag => !draftTags.value.some(existing => existing.toLowerCase() === tag.toLowerCase()),
  ),
)

const isDirty = computed(() => {
  if (!activeItem.value) return false
  const sameNote = draftNote.value === (activeItem.value.note || '')
  const origTags = activeItem.value.tags || []
  const sameTags =
    origTags.length === draftTags.value.length &&
    origTags.every((tag, idx) => tag === draftTags.value[idx])
  return !(sameNote && sameTags)
})

function syncDraft(item: LiteratureItem | null) {
  draftTags.value = item ? [...(item.tags || [])] : []
  draftNote.value = item?.note || ''
  newTagInput.value = ''
  saveNotice.value = ''
  saveError.value = ''
  conflictDetected.value = false
  deleteError.value = ''
  bibcodeCopied.value = false
  translated.value = null
  translateError.value = ''
}

async function translateAbstract() {
  const item = activeItem.value
  if (!item || translating.value) return
  translating.value = true
  translateError.value = ''
  try {
    const result = await literatureApi.translate(item.id, { item_id: item.id, target_lang: 'zh', fields: 'title_abstract' })
    if (activeItem.value?.id === item.id) translated.value = result
  } catch (reason) {
    translateError.value = reason instanceof Error ? reason.message : '翻译失败。'
  } finally {
    translating.value = false
  }
}

function formatUtc(value: string | null | undefined) {
  if (!value) return '未知'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

async function copyBibcode(code: string) {
  try {
    await navigator.clipboard.writeText(code)
    bibcodeCopied.value = true
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { bibcodeCopied.value = false }, 1800)
  } catch { /* Ignore clipboard denial. */ }
}

function originConversationTarget(item: LiteratureItem) {
  const origin = item.origin
  if (!origin?.source_available) return null
  if (origin.conversation_id) {
    return { path: `/conversations/${encodeURIComponent(origin.conversation_id)}` }
  }
  if (origin.project_id && origin.snapshot_id) {
    return {
      path: '/workbench',
      query: { project: origin.project_id, snapshot: origin.snapshot_id },
    }
  }
  return null
}

async function fetchList(resetPage = false) {
  if (resetPage) page.value = 1
  const token = ++listToken
  listLoading.value = true
  listError.value = ''
  try {
    const result = await literatureApi.list({
      ...filters.value,
      q: searchText.value,
      year: selectedYear.value === '' ? null : Number(selectedYear.value),
      tag: selectedTag.value,
      page: page.value,
      pageSize,
    })
    if (token !== listToken) return
    listing.value = result
  } catch (reason) {
    if (token !== listToken) return
    listError.value = reason instanceof Error ? reason.message : '无法加载文献库列表。'
  } finally {
    if (token === listToken) listLoading.value = false
  }
}

async function loadDetail(itemId: string) {
  const token = ++detailToken
  detailLoading.value = true
  detailError.value = ''
  try {
    const item = await literatureApi.detail(itemId)
    if (token !== detailToken) return
    activeItem.value = item
    syncDraft(item)
    if (preferences.autoTranslate === 'on' && item.abstract) void translateAbstract()
  } catch (reason) {
    if (token !== detailToken) return
    activeItem.value = null
    syncDraft(null)
    detailError.value = reason instanceof Error ? reason.message : '无法加载文献详情。'
  } finally {
    if (token === detailToken) detailLoading.value = false
  }
}

async function openItem(itemId: string, switchMobile = true) {
  if (switchMobile) {
    if (isCompactViewport() && mobilePane.value === 'list') mobileListTop = listScroll.value?.scrollTop ?? 0
    mobilePane.value = 'detail'
  }
  if (routeItemId.value !== itemId) {
    await router.push(`/literature/${encodeURIComponent(itemId)}`)
  } else {
    await loadDetail(itemId)
  }
}

async function showOverview() {
  if (routeItemId.value) await router.push('/literature')
  mobilePane.value = 'detail'
}

function backToList() {
  mobilePane.value = 'list'
  if (routeItemId.value) {
    if (window.history.state?.back === '/literature') router.back()
    else void router.replace('/literature')
  }
  void nextTick(() => { if (listScroll.value) listScroll.value.scrollTop = mobileListTop })
}

function isSyntheticBibcode(code?: string | null): boolean {
  return Boolean(code && code.startsWith('MANUAL-'))
}

function importOriginLabel(item: LiteratureItem): string {
  const src = item.origin?.import_source
  if (src === 'manual_bibcode') return bi('手动导入 · ADS Bibcode', 'Import · ADS Bibcode')
  if (src === 'manual_doi') return bi('手动导入 · DOI 检索（ADS）', 'Import · DOI (ADS)')
  if (src === 'manual_form') return bi('手动导入 · 手工录入', 'Import · Manual')
  if (src === 'bibtex_import') return bi('批量导入 · BibTeX', 'Batch Import · BibTeX')
  if (src === 'ris_import') return bi('批量导入 · RIS', 'Batch Import · RIS')
  if (src === 'zotero_sync') return bi('Zotero 只读同步', 'Zotero Read-Only Sync')
  if (src === 'digest_entry') return bi('前沿简报入库', 'Frontier Digest')
  if (src === 'ads_citation') return bi('ADS 引文脉络入库', 'ADS Citation Graph')
  if (src === 'conversation_agent' || item.origin?.added_via === 'agent') return bi('对话直接入库', 'Saved via Agent')
  if (src === 'project_snapshot' || item.origin?.snapshot_id) return bi('项目快照加入', 'From Project Snapshot')
  if (src === 'conversation_manual' || item.origin?.conversation_id) return bi('对话检索加入', 'From Chat Results')
  return bi('手动加入', 'Manual')
}

async function openImportDialog(initialMode: ImportDialogMode = 'identifier', identifier = '') {
  await importDialog.value?.open(initialMode, identifier)
}

async function onImported(receipt: LiteratureSaveReceipt) {
  attachmentRevision.value++
  const count = (receipt.items || []).length
  if (count) importIdentifier.value = ''
  const added = receipt.added_count || 0
  const updated = (receipt.items || []).filter(i => i.status === 'updated').length
  if (count > 1) {
    importToast.value = bi(
      `已处理 ${count} 篇文献：新增 ${added}，更新 ${updated}，保留 ${receipt.already_saved_count || 0}`,
      `Processed ${count} papers: ${added} added, ${updated} updated, ${receipt.already_saved_count || 0} kept`,
    )
  } else {
    const first = receipt.items?.[0]
    if (first?.status === 'updated') {
      importToast.value = bi('已更新书目信息，原有标签与笔记已保留', 'Metadata updated; tags & notes preserved')
    } else if (first?.status === 'already_saved') {
      importToast.value = bi('文献已在库中，已保留原有标签与笔记', 'Already in library; tags & notes preserved')
    } else {
      importToast.value = bi('文献已导入个人文献库', 'Literature imported to library')
    }
  }
  searchText.value = ''
  selectedYear.value = ''
  selectedTag.value = ''
  await fetchList(true)
  if (receipt.warnings?.length) importWarning.value = receipt.warnings.join(' · ')
  if (!route.path.startsWith('/literature')) return
  const firstId = receipt.items?.[0]?.item_id
  if (firstId) {
    await openItem(firstId)
  }
}

function toggleSelectMode() {
  selectionMode.value = !selectionMode.value
  if (!selectionMode.value) selectedIds.value = []
}

function toggleItemSelected(id: string) {
  if (selectedIds.value.includes(id)) {
    selectedIds.value = selectedIds.value.filter(x => x !== id)
  } else {
    selectedIds.value = [...selectedIds.value, id]
  }
}

function toggleSelectAllOnPage() {
  const pageIds = (listing.value.items || []).map(i => i.id)
  const allSelected = pageIds.length > 0 && pageIds.every(id => selectedIds.value.includes(id))
  if (allSelected) {
    selectedIds.value = selectedIds.value.filter(id => !pageIds.includes(id))
  } else {
    selectedIds.value = Array.from(new Set([...selectedIds.value, ...pageIds]))
  }
}

async function exportLiterature(format: 'bibtex' | 'ris', explicitIds?: string[]) {
  if (exporting.value) return
  exporting.value = true
  listError.value = ''
  try {
    const ids = explicitIds ?? (selectedIds.value.length ? [...selectedIds.value] : [])
    const { blob, filename } = await literatureApi.exportFile({
      format,
      item_ids: ids,
      ...filters.value,
      q: ids.length ? '' : searchText.value.trim(),
      year: ids.length || selectedYear.value === '' ? null : Number(selectedYear.value),
      tag: ids.length ? '' : selectedTag.value,
      key_style: preferences.bibKey,
      journal_style: preferences.journalName,
      include_abstract: false,
    })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    importToast.value = bi(`已导出 ${filename}`, `Exported ${filename}`)
  } catch (reason) {
    listError.value = reason instanceof Error ? reason.message : bi('导出文献失败。', 'Failed to export literature.')
  } finally {
    exporting.value = false
  }
}

function openPushPaper(ids: string[], label = '') {
  if (!ids.length) return
  void pushPaperDialog.value?.open(ids, label)
}

function onPushedToPaper(res: LiteraturePushToPaperResponse) {
  importToast.value = res.message
}

async function onRelationSaved(msg: string) {
  importToast.value = msg
  await fetchList(false)
}

function addTag(explicit?: string) {
  const cleaned = (explicit ?? newTagInput.value).trim()
  if (!cleaned) return
  if (cleaned.length > 40) {
    saveError.value = '单个标签长度不能超过 40 个字符。'
    return
  }
  if (draftTags.value.length >= 20) {
    saveError.value = '单篇文献最多支持 20 个标签。'
    return
  }
  if (!draftTags.value.some(tag => tag.toLowerCase() === cleaned.toLowerCase())) {
    draftTags.value = [...draftTags.value, cleaned]
  }
  if (explicit === undefined) newTagInput.value = ''
  saveError.value = ''
}

function removeTag(tag: string) {
  draftTags.value = draftTags.value.filter(item => item !== tag)
}

function toggleFilterTag(tag: string) {
  selectedTag.value = selectedTag.value === tag ? '' : tag
  void fetchList(true)
}

function clearFilters() {
  filters.value = emptyFilters()
  searchText.value = ''
  selectedYear.value = ''
  selectedTag.value = ''
  void fetchList(true)
}

async function saveMetadata() {
  if (!activeItem.value || saving.value) return
  if (newTagInput.value.trim()) addTag()
  saving.value = true
  saveNotice.value = ''
  saveError.value = ''
  conflictDetected.value = false
  try {
    const updated = await literatureApi.update(activeItem.value.id, {
      expected_revision: activeItem.value.revision,
      tags: draftTags.value,
      note: draftNote.value,
    })
    activeItem.value = updated
    syncDraft(updated)
    saveNotice.value = '个人标签与备注已保存。'
    void fetchList(false)
  } catch (reason) {
    if (reason instanceof ApiError && reason.status === 409) {
      conflictDetected.value = true
      saveError.value = reason.message || '该文献已在其他标签页更新，请重新载入最新版本后再保存。'
    } else {
      saveError.value = reason instanceof Error ? reason.message : '保存整理信息失败。'
    }
  } finally {
    saving.value = false
  }
}

function requestDelete() {
  deleteError.value = ''
  deleteDialog.value?.showModal()
}

function closeDeleteDialog() {
  void closeDialogWithMotion(deleteDialog.value)
}

async function confirmDelete() {
  if (!activeItem.value || deleting.value) return
  deleting.value = true
  deleteError.value = ''
  const target = activeItem.value
  try {
    await literatureApi.remove(target.id, target.revision)
    deleteDialog.value?.close()
    if (route.path.startsWith('/literature')) {
      if (routeItemId.value === target.id) {
        activeItem.value = null
        syncDraft(null)
        mobilePane.value = 'list'
        await router.replace('/literature')
      }
      await fetchList(false)
    }
  } catch (reason) {
    deleteError.value = reason instanceof Error ? reason.message : '移除文献失败。'
  } finally {
    deleting.value = false
  }
}

watch(searchText, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    void fetchList(true)
  }, 260)
})

watch(filters, () => void fetchList(true), { deep: true })
watch(selectedYear, () => {
  void fetchList(true)
})

watch(routeItemId, id => {
  if (id) {
    if (isCompactViewport()) mobilePane.value = 'detail'
    void loadDetail(id)
    void nextTick(() => { if (detailScroll.value) detailScroll.value.scrollTop = 0 })
  } else {
    detailToken++
    detailLoading.value = false
    detailError.value = ''
    mobilePane.value = 'list'
    if (isCompactViewport()) void nextTick(() => { if (listScroll.value) listScroll.value.scrollTop = mobileListTop })
    activeItem.value = null
    syncDraft(null)
  }
}, { immediate: true })

onMounted(() => {
  void libraryStatus().then(value => { services.value = value }).catch(e => { services.value = { private: false, public: false }; listError.value = e.message })
  if (route.query.import === 'zotero') {
    void openImportDialog('zotero')
    void router.replace({ path: route.path, query: { ...route.query, import: undefined } })
  }
  void fetchList(false)
})

onBeforeUnmount(() => {
  listToken++
  detailToken++
  clearTimeout(searchTimer)
  clearTimeout(copyTimer)
})
</script>

<template>
  <div class="workbench workspace-panes literature-workspace" :data-mobile-pane="mobilePane">
    <div class="lit-layout" :style="sidebarWidth === null ? undefined : { '--literature-sidebar-width': `${sidebarWidth}px` }" :data-resizing="resizingSidebar || undefined">
      <!-- Left Frosted Rail -->
      <aside ref="sidebar" class="lit-list-pane" aria-label="文献列表与筛选">
        <header class="lit-pane-header">
          <div class="lit-pane-title-group">
            <h1>{{ bi('个人文献库', 'Personal library') }}</h1>
            <span class="lit-count-pill">{{ listing.total }} {{ bi('篇', '') }}</span>
          </div>
          <button
            type="button"
            class="button-primary lit-header-import-btn"
            :data-tooltip="bi('支持按 DOI / ADS 检索、上传原文识别、BibTeX / RIS 批量导入与 Zotero 同步。', 'Import by DOI / ADS lookup, upload auto-detect, BibTeX / RIS batch, or Zotero sync.')"
            @click="openImportDialog(preferences.importMode)"
          >
            + {{ bi('导入', 'Import') }}
          </button>
        </header>

        <div class="lit-space-mobile"><LiteratureSpaceNav current="personal" /></div>
        <div class="ui-pill-list">
          <button class="lit-quiet-action" @click="showOverview">{{ bi('文献总览', 'Overview') }}</button>
          <button v-if="services.private" class="lit-quiet-action" @click="fileUpload?.open()">{{ bi('上传文档', 'Upload document') }}</button>
        </div>

        <div class="lit-filters">
          <label class="lit-search-field">
            <span class="sr-only">搜索文献</span>
            <svg class="lit-search-icon" viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="11" cy="11" r="7" />
              <path d="m20 20-3.5-3.5" />
            </svg>
            <input
              v-model="searchText"
              type="search"
              placeholder="搜索标题、作者、bibcode、标签…"
              autocomplete="off"
            />
            <button
              v-if="searchText"
              type="button"
              class="lit-search-clear"
              aria-label="清空搜索"
              @click="searchText = ''"
            >
              ×
            </button>
          </label>

          <button
            type="button"
            class="lit-mobile-filter-toggle"
            :aria-expanded="mobileFiltersOpen"
            aria-controls="lit-filter-controls"
            data-tooltip=""
            @click="mobileFiltersOpen = !mobileFiltersOpen"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M7 12h10m-7 5h4" /></svg>
            筛选<span v-if="refinedFilterCount" class="lit-filter-count">{{ refinedFilterCount }}</span>
          </button>

          <div id="lit-filter-controls" class="lit-refinement" :class="{ 'is-open': mobileFiltersOpen }">
            <LibraryFilters v-model="filters" :disabled="services.private === false" />
            <div class="lit-filter-bar">
              <UiSelect
                v-model="selectedYear"
                variant="pill"
                prefix="年份"
                aria-label="按年份筛选"
                :options="yearOptions"
              >
                <template #prefix>
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <rect x="3" y="5" width="18" height="16" rx="3" />
                    <path d="M16 3v4M8 3v4M3 10h18" />
                  </svg>
                </template>
              </UiSelect>

              <button
                v-if="hasActiveFilter"
                type="button"
                class="lit-reset-link"
                @click="clearFilters"
              >
                {{ bi('重置筛选', 'Reset') }}
              </button>

              <button
                v-if="(listing.items || []).length"
                type="button"
                class="lit-select-toggle"
                :class="{ active: selectionMode }"
                :aria-pressed="selectionMode"
                @click="toggleSelectMode"
              >
                {{ selectionMode ? bi('完成多选', 'Done') : bi('多选', 'Select') }}
              </button>
            </div>

            <div v-if="selectionMode" class="lit-batch-bar">
              <button type="button" class="lit-batch-chip" @click="toggleSelectAllOnPage">
                {{ bi('全选本页', 'Page') }}
              </button>
              <span class="lit-batch-count">{{ selectedIds.length }}</span>
              <button
                type="button"
                class="lit-batch-chip"
                :disabled="exporting || !selectedIds.length"
                @click="exportLiterature('bibtex')"
              >
                .bib
              </button>
              <button
                type="button"
                class="lit-batch-chip"
                :disabled="exporting || !selectedIds.length"
                @click="exportLiterature('ris')"
              >
                .ris
              </button>
              <button
                type="button"
                class="lit-batch-chip is-accent"
                :disabled="!selectedIds.length"
                @click="openPushPaper(selectedIds)"
              >
                {{ bi('推送论文', 'Push') }}
              </button>
            </div>

            <div v-if="(listing.available_tags || []).length" class="lit-tag-bar" role="group" aria-label="按标签筛选">
              <button
                v-for="tag in listing.available_tags || []"
                :key="tag"
                type="button"
                class="lit-filter-chip"
                :class="{ active: selectedTag === tag }"
                :aria-pressed="selectedTag === tag"
                @click="toggleFilterTag(tag)"
              >
                # {{ tag }}
              </button>
            </div>
          </div>
        </div>

        <StatusNotice v-if="listError" title="文献列表读取失败" :message="listError" @dismiss="listError = ''" />

        <div ref="listScroll" class="lit-list-scroll" :aria-busy="listLoading">
          <div v-if="listLoading && !(listing.items || []).length" class="lit-list-skeleton" role="status">
            <div v-for="n in 3" :key="n" class="lit-skeleton-card" aria-hidden="true">
              <span class="sk-line sk-short" />
              <span class="sk-line sk-full" />
              <span class="sk-line sk-mid" />
            </div>
          </div>

          <!-- Quiet minimalist empty state in sidebar (no competing giant card) -->
          <div v-else-if="!(listing.items || []).length" class="lit-list-quiet-empty" :class="{ 'is-empty-library': !hasActiveFilter }">
            <div class="lit-quiet-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24">
                <path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20" />
              </svg>
            </div>
            <strong>{{ hasActiveFilter ? '没有匹配的文献' : '尚未收藏文献' }}</strong>
            <p>
              {{
                hasActiveFilter
                  ? '可尝试放宽关键词、年份或标签条件。'
                  : '导入后，文献会显示在这里。'
              }}
            </p>
            <button v-if="hasActiveFilter" type="button" class="lit-quiet-action" @click="clearFilters">
              清空筛选条件
            </button>
            <LiteratureStart v-else v-model="importIdentifier" class="lit-mobile-start" @start="openImportDialog" />
          </div>

          <ul v-else class="lit-items">
            <li v-for="item in listing.items || []" :key="item.id" class="lit-item-wrap" :class="{ 'is-selecting': selectionMode }">
              <input
                v-if="selectionMode"
                type="checkbox"
                class="lit-row-checkbox"
                :checked="selectedIds.includes(item.id)"
                :aria-label="bi(`选择 ${item.title || item.bibcode}`, `Select ${item.title || item.bibcode}`)"
                @change="toggleItemSelected(item.id)"
              />
              <button
                type="button"
                class="lit-row"
                :class="{ active: activeItem?.id === item.id }"
                :aria-current="activeItem?.id === item.id ? 'true' : undefined"
                @click="selectionMode ? toggleItemSelected(item.id) : openItem(item.id)"
              >
                <div class="lit-row-top">
                  <span class="lit-row-year">{{ item.year || '年份未知' }}</span>
                  <span class="lit-row-bib">{{ item.bibcode }}</span>
                  <span v-if="item.citation_count != null" class="lit-row-cite">被引 {{ item.citation_count }}</span>
                </div>
                <strong class="lit-row-title">{{ item.title || '未提供标题' }}</strong>
                <p class="lit-row-authors">
                  {{ item.authors?.slice(0, 3).join('、') || '作者未提供' }}{{ (item.authors?.length || 0) > 3 ? ' 等' : '' }}
                </p>
                <div v-if="item.tags?.length" class="lit-row-tags">
                  <span v-for="tag in item.tags.slice(0, 3)" :key="tag" class="lit-tag-mini"># {{ tag }}</span>
                  <span v-if="item.tags.length > 3" class="lit-tag-mini">+{{ item.tags.length - 3 }}</span>
                </div>
              </button>
            </li>
          </ul>
        </div>

        <footer v-if="listing.total > pageSize" class="lit-pagination">
          <button type="button" class="lit-page-btn" :disabled="page <= 1 || listLoading" @click="page--; fetchList(false)">上一页</button>
          <span class="lit-page-num">{{ page }} / {{ totalPages }}</span>
          <button type="button" class="lit-page-btn" :disabled="page >= totalPages || listLoading" @click="page++; fetchList(false)">下一页</button>
        </footer>
        <footer class="workspace-account-footer"><WorkspaceAccountMenu /></footer>
      </aside>

      <div
        class="workbench-resizer lit-sidebar-resizer"
        role="separator"
        aria-orientation="vertical"
        aria-label="调整文献侧边栏宽度"
        title="拖拽调整文献侧边栏宽度，双击恢复默认"
        tabindex="0"
        @pointerdown="startSidebarResize"
        @dblclick="resetSidebarResize"
        @keydown.left.prevent="stepSidebarResize(-20)"
        @keydown.right.prevent="stepSidebarResize(20)"
        @keydown.home.prevent="resetSidebarResize"
      />

      <!-- Right Studio Reading Pane -->
      <main class="lit-detail-pane" aria-label="文献详情与个人笔记">
        <!-- Unified 56px Top Bar aligned 1:1 with left rail -->
        <header class="lit-detail-bar" :class="{ 'lit-detail-bar-empty': !activeItem }">
          <button type="button" class="lit-mobile-back" aria-label="返回文献列表" @click="backToList">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>
            <span>列表</span>
          </button>
          <LiteratureSpaceNav class="lit-detail-space" current="personal" />
          <template v-if="activeItem">
            <div class="lit-detail-bar-meta">
              <span class="ui-pill ui-pill-ads">{{ activeItem.year || '年份未知' }}</span>
              <button
                type="button"
                class="lit-bib-copy"
                :title="bibcodeCopied ? '已复制 Bibcode' : '点击复制 Bibcode'"
                @click="copyBibcode(activeItem.bibcode)"
              >
                <code>{{ activeItem.bibcode }}</code>
                <span>{{ bibcodeCopied ? '已复制 ✓' : '复制' }}</span>
              </button>
              <span v-if="activeItem.citation_count != null" class="lit-bar-cite">被引 {{ activeItem.citation_count }}</span>
            </div>
            <div class="lit-detail-bar-actions">
              <button
                type="button"
                class="lit-bar-link is-accent"
                @click="openPushPaper([activeItem.id], activeItem.title || activeItem.bibcode)"
              >
                {{ bi('推送论文 .bib', 'Push to Paper') }}
              </button>
              <button
                type="button"
                class="lit-bar-link"
                :disabled="exporting"
                @click="exportLiterature(preferences.citationExport, [activeItem.id])"
              >
                {{ preferences.citationExport === 'ris' ? bi('导出 .ris', 'Export .ris') : bi('导出 .bib', 'Export .bib') }}
              </button>
              <a
                v-if="activeItem.arxiv_id"
                :href="`https://arxiv.org/abs/${encodeURIComponent(activeItem.arxiv_id)}`"
                class="lit-bar-link"
                target="_blank"
                rel="noopener noreferrer"
              >
                arXiv ↗
              </a>
              <a
                v-if="activeItem.source?.url && safeLink(activeItem.source.url)"
                :href="safeLink(activeItem.source.url)!"
                class="lit-bar-link is-ads"
                target="_blank"
                rel="noopener noreferrer"
              >
                <span class="lit-ads-full">ADS 原始记录</span><span class="lit-ads-short">ADS</span> ↗
              </a>
              <a
                v-for="(doiUrl, idx) in (activeItem.doi_urls || []).slice(0, 1)"
                :key="doiUrl"
                :href="doiUrl"
                class="lit-bar-link"
                target="_blank"
                rel="noopener noreferrer"
              >
                DOI<span v-if="activeItem.doi?.[idx]" class="lit-doi-full"> {{ activeItem.doi[idx] }}</span> ↗
              </a>
              <button type="button" class="lit-bar-danger" @click="requestDelete">移除</button>
            </div>
          </template>
        </header>

        <div class="lit-library-body">
        <nav v-if="activeItem" class="lit-mobile-reading-nav" aria-label="文献详情章节目次">
          <button type="button" @click="jumpToDetailSection('abstract')">摘要</button>
          <button type="button" @click="jumpToDetailSection('origin')">来源</button>
          <button type="button" @click="jumpToDetailSection('personal')">标签与笔记</button>
        </nav>

        <div ref="detailScroll" class="lit-detail-scroll">
          <div v-if="detailLoading" class="lit-detail-state" role="status">
            <p class="small muted">正在读取文献详情…</p>
          </div>

          <div v-else-if="detailError" class="lit-detail-state">
            <StatusNotice title="文献详情读取失败" :message="detailError" @dismiss="detailError = ''" />
            <p class="small muted">当前文献详情暂时无法读取。</p>
            <button type="button" class="lit-quiet-action" @click="router.replace('/literature')">返回文献列表</button>
          </div>

          <LibraryOverview
            v-else-if="!activeItem"
            :title="hasActiveFilter ? bi('检索结果', 'Results') : bi('个人文献总览', 'Personal collection')"
            :loading="listLoading" :total="listing.total ?? 0"
            :rows="(listing.items ?? []).map(item => ({
              id: item.id, title: item.title || item.bibcode, badge: String(item.year ?? '—'),
              description: [item.authors?.slice(0, 3).join(', '), item.publication].filter(Boolean).join(' · '),
            }))" @open="openItem">
            <template v-if="isLibraryCompletelyEmpty" #empty>
              <LiteratureStart v-model="importIdentifier" @start="openImportDialog" />
            </template>
            <div v-if="listing.available_tags?.length" class="ui-pill-list">
              <button v-for="tag in listing.available_tags?.slice(0, 6)" :key="tag" @click="selectedTag = tag; fetchList(true)"># {{ tag }}</button>
            </div>
          </LibraryOverview>

          <!-- Populated Editorial Monograph Detail View -->
          <article v-else class="lit-detail-content">
            <!-- Section 1: ADS Original Snapshot -->
            <section class="lit-glass-card lit-monograph reading-sheet" aria-labelledby="lit-sec-ads">
              <div class="lit-monograph-kicker">
                <span class="ui-pill" :class="activeItem.provider === 'manual' ? 'ui-pill-neutral' : 'ui-pill-ads'">
                  {{ activeItem.provider === 'manual' ? bi('个人书目', 'Personal record') : bi('ADS 原始书目', 'ADS record') }}
                </span>
                <span class="ui-pill ui-pill-neutral lit-mobile-only-pill">{{ activeItem.year || '年份未知' }}</span>
                <span v-if="activeItem.citation_count != null" class="ui-pill ui-pill-neutral lit-mobile-only-pill">被引 {{ activeItem.citation_count }}</span>
                <span v-if="activeItem.publication" class="lit-pub-name">{{ activeItem.publication }}</span>
                <span v-if="activeItem.source?.retrieved_at" class="lit-snapshot-time">快照 {{ formatUtc(activeItem.source.retrieved_at) }}</span>
              </div>

              <h1 id="lit-sec-ads" class="lit-paper-heading">{{ activeItem.title || '未提供标题' }}</h1>

              <p class="lit-paper-authors">
                {{ activeItem.authors?.length ? activeItem.authors.join('、') : '作者未提供' }}
              </p>

              <a v-if="activeItem.doi_urls?.[0] && safeLink(activeItem.doi_urls[0])" :href="safeLink(activeItem.doi_urls[0])!" target="_blank" rel="noopener noreferrer">{{ bi('前往原文阅读', 'Read at publisher') }} ↗</a>
              <a v-else-if="activeItem.arxiv_id" :href="'https://arxiv.org/pdf/' + encodeURIComponent(activeItem.arxiv_id)" target="_blank" rel="noopener noreferrer">{{ bi('在线阅读', 'Read online') }} ↗</a>
              <a v-else-if="activeItem.source?.url && safeLink(activeItem.source.url)" :href="safeLink(activeItem.source.url)!" target="_blank" rel="noopener noreferrer">{{ bi('前往来源网站', 'Open source record') }} ↗</a>
              <PrivateLibraryFiles v-if="services.private" :key="activeItem.id + ':' + attachmentRevision" :item-id="activeItem.id" :shared="services.public" @changed="attachmentsChanged" />
              <dl class="lit-meta-strip">
                <div class="lit-meta-tile">
                  <dt class="lit-meta-tile-head">
                    <span>{{ isSyntheticBibcode(activeItem.bibcode) ? '条目编号' : 'Bibcode' }}</span>
                    <button
                      type="button"
                      class="lit-inline-copy"
                      :title="bibcodeCopied ? '已复制编号' : '点击复制编号'"
                      @click="copyBibcode(activeItem.bibcode)"
                    >
                      {{ bibcodeCopied ? '已复制 ✓' : '复制' }}
                    </button>
                  </dt>
                  <dd><code>{{ activeItem.bibcode }}</code></dd>
                </div>
                <div class="lit-meta-tile">
                  <dt>期刊 / 出处</dt>
                  <dd>{{ activeItem.publication || '未提供' }}</dd>
                </div>
                <div class="lit-meta-tile">
                  <dt>DOI</dt>
                  <dd>
                    <template v-if="activeItem.doi?.length">
                      <code v-for="code in activeItem.doi" :key="code" class="lit-doi-code">{{ code }}</code>
                    </template>
                    <span v-else class="muted">未提供</span>
                  </dd>
                </div>
                <div v-if="activeItem.arxiv_id" class="lit-meta-tile">
                  <dt>arXiv</dt>
                  <dd>
                    <a
                      :href="`https://arxiv.org/abs/${encodeURIComponent(activeItem.arxiv_id)}`"
                      target="_blank"
                      rel="noopener noreferrer"
                      class="lit-arxiv-link"
                    >
                      <code>{{ activeItem.arxiv_id }}</code> ↗
                    </a>
                  </dd>
                </div>
              </dl>

              <div class="lit-abstract-block">
                <div class="lit-subhead">
                  <h2 id="lit-sec-abstract" tabindex="-1">{{ activeItem.provider === 'manual' ? '文献摘要' : 'ADS 摘要快照' }}</h2>
                  <button
                    v-if="activeItem.abstract"
                    type="button"
                    class="lit-translate-btn"
                    :disabled="translating"
                    @click="translateAbstract"
                  >
                    {{ translating ? '翻译中…' : translated?.translated_abstract ? '重新翻译' : '翻译为中文' }}
                  </button>
                </div>
                <p v-if="activeItem.abstract" class="lit-abstract-text">{{ activeItem.abstract }}</p>
                <p v-else class="small muted">
                  {{ activeItem.provider === 'manual' ? '未录入摘要。' : 'ADS 原始记录未提供摘要，不推测结论。' }}
                </p>
                <div v-if="translated?.translated_title" class="lit-translate-block">
                  <div class="lit-translate-label">标题译文</div>
                  <p class="lit-translate-text">{{ translated.translated_title }}</p>
                </div>
                <div v-if="translated?.translated_abstract" class="lit-translate-block">
                  <div class="lit-translate-label">摘要译文</div>
                  <p class="lit-translate-text">{{ translated.translated_abstract }}</p>
                </div>
                <p v-if="translateError" class="notice danger" role="status">{{ translateError }}</p>
              </div>
            </section>

            <!-- Section 2: Provenance & Model Explanation -->
            <section class="lit-glass-card reading-sheet" aria-labelledby="lit-sec-origin">
              <div class="lit-section-head">
                <div class="lit-section-title-row">
                  <h2 id="lit-sec-origin" tabindex="-1">入库来源与模型说明</h2>
                  <span class="ui-pill ui-pill-neutral">
                    {{ importOriginLabel(activeItem) }}
                  </span>
                </div>
                <RouterLink
                  v-if="originConversationTarget(activeItem)"
                  class="lit-origin-pill-link"
                  :to="originConversationTarget(activeItem)!"
                >
                  返回原会话 ↗
                </RouterLink>
              </div>

              <div class="lit-origin-meta">
                <span><em>入库时间</em>{{ formatUtc(activeItem.created_at) }}</span>
                <span v-if="activeItem.origin?.import_identifier"><em>导入标识</em><code>{{ activeItem.origin.import_identifier }}</code></span>
                <span v-if="activeItem.origin?.query"><em>检索语句</em><code>{{ activeItem.origin.query }}</code></span>
                <span v-if="activeItem.origin?.paper_index"><em>原批次</em>#{{ activeItem.origin.paper_index }}</span>
              </div>

              <p v-if="activeItem.origin && !activeItem.origin.source_available" class="lit-origin-notice" role="status">
                来源会话已删除或不再存在，但该文献的 ADS 书目、摘要与个人标签备注仍完整保留。
              </p>

              <div v-if="activeItem.model_explanation" class="lit-model-note">
                <div class="lit-model-note-head">
                  <span class="ui-pill ui-pill-compute">模型生成说明</span>
                  <span class="small muted">非 ADS 原始字段 · 仅作相关性参考</span>
                </div>
                <p>{{ activeItem.model_explanation }}</p>
              </div>
            </section>

            <!-- Section 3: Personal Tags & Reading Notes -->
            <section class="lit-glass-card reading-sheet" aria-labelledby="lit-sec-personal">
              <div class="lit-section-head">
                <h2 id="lit-sec-personal" tabindex="-1">个人标签与阅读备注</h2>
                <span class="lit-rev-meta">r{{ activeItem.revision }} · 更新于 {{ formatUtc(activeItem.updated_at) }}</span>
              </div>

              <div class="lit-tags-editor">
                <div class="lit-tag-chips">
                  <span v-for="tag in draftTags" :key="tag" class="lit-tag-chip">
                    # {{ tag }}
                    <button type="button" :aria-label="`移除标签 ${tag}`" @click="removeTag(tag)">×</button>
                  </span>
                  <span v-if="!draftTags.length" class="lit-empty-inline">尚未添加标签</span>
                </div>

                <div class="lit-tag-input-row">
                  <input
                    v-model="newTagInput"
                    type="text"
                    maxlength="40"
                    placeholder="输入标签后回车添加（如：系外行星、M45、重点精读）"
                    @keydown.enter.prevent="addTag()"
                  />
                  <button type="button" class="lit-add-tag-btn" :disabled="!newTagInput.trim()" @click="addTag()">添加</button>
                </div>

                <div v-if="suggestedTags.length" class="lit-suggested-tags">
                  <span class="lit-suggest-label">已有标签：</span>
                  <button
                    v-for="tag in suggestedTags.slice(0, 8)"
                    :key="tag"
                    type="button"
                    class="lit-suggest-chip"
                    @click="addTag(tag)"
                  >
                    + {{ tag }}
                  </button>
                </div>
              </div>

              <label class="lit-note-editor">
                <span class="lit-note-head">
                  <span>个人阅读笔记</span>
                  <span class="lit-char-count">{{ draftNote.length }} / 4000</span>
                </span>
                <textarea
                  v-model="draftNote"
                  rows="5"
                  maxlength="4000"
                  placeholder="记录研究结论、观测方法、关键物理参数或待核对问题…"
                />
              </label>

              <p v-if="saveNotice" class="lit-save-feedback is-success" role="status">{{ saveNotice }}</p>
              <StatusNotice
                v-if="saveError"
                title="文献保存未完成"
                :message="saveError"
                :persistent="conflictDetected"
                @dismiss="saveError = ''"
              >
                <template v-if="conflictDetected && activeItem" #actions>
                  <button type="button" class="status-notice-action" @click="loadDetail(activeItem.id)">
                    重新载入最新版本
                  </button>
                </template>
              </StatusNotice>

              <div class="lit-save-bar">
                <span class="lit-sync-status" :class="{ 'is-dirty': isDirty }">
                  <i aria-hidden="true" />
                  {{ isDirty ? '有未保存的更改' : '已与服务端同步' }}
                </span>
                <button
                  type="button"
                  class="button-primary lit-save-btn"
                  :disabled="saving || !isDirty"
                  @click="saveMetadata"
                >
                  {{ saving ? '正在保存…' : '保存整理信息' }}
                </button>
              </div>
            </section>

            <!-- Section 4: Full-Text & Project Knowledge Base Links (V2.6) -->
            <LiteratureKnowledgePanel
              :key="activeItem.id + ':' + attachmentRevision"
              class="reading-sheet"
              :item="activeItem"
              @toast="msg => { importToast = msg }"
              @error="msg => { saveError = msg }"
            />

            <!-- Section 5: ADS Citation / Reference / Similar Traversal (V2.6) -->
            <LiteratureRelationsPanel
              v-if="!isSyntheticBibcode(activeItem.bibcode)"
              class="reading-sheet"
              :item-id="activeItem.id"
              :bibcode="activeItem.bibcode"
              @saved="onRelationSaved"
              @error="msg => { saveError = msg }"
              @open-item="openItem"
            />
          </article>
        </div>
        </div>
      </main>
    </div>

    <SuccessToast v-model:message="importToast" />
    <StatusNotice v-model:message="importWarning" :title="bi('文献导入提示', 'Import notice')" />
    <LibraryUpload v-if="services.private" ref="fileUpload" @saved="privateFileSaved" />
    <LiteratureImportDialog ref="importDialog" @saved="onImported" />
    <LiteraturePushPaperDialog ref="pushPaperDialog" @pushed="onPushedToPaper" />

    <dialog ref="deleteDialog" class="lit-dialog" aria-labelledby="lit-delete-title">
      <h2 id="lit-delete-title">确认移除该文献？</h2>
      <p class="small muted">
        将从您的个人文献库中删除「{{ activeItem?.title || activeItem?.bibcode }}」及其个人标签与备注；已有的会话记录不会被修改。
      </p>
      <StatusNotice v-if="deleteError" title="文献删除未完成" :message="deleteError" @dismiss="deleteError = ''" />
      <div class="lit-dialog-actions">
        <button type="button" class="lit-quiet-action" :disabled="deleting" @click="closeDeleteDialog">取消</button>
        <button type="button" class="lit-danger-confirm" :disabled="deleting" @click="confirmDelete">
          {{ deleting ? '正在移除…' : '确认移除' }}
        </button>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.workbench.workspace-panes.literature-workspace {
  display: flex;
  flex-direction: column;
  flex: 1 1 0;
  height: auto;
  min-height: 0;
  padding: 0;
  gap: 0;
  box-sizing: border-box;
  overflow: hidden;
}

.lit-mobile-switcher {
  display: none;
}

.lit-layout {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: var(--literature-sidebar-width, clamp(252px, 22vw, 300px)) var(--workspace-gap) minmax(0, 1fr);
}

.lit-sidebar-resizer {
  width: var(--workspace-gap);
}

.lit-layout[data-resizing] .lit-sidebar-resizer::after {
  opacity: 1;
  height: 52px;
  background: var(--accent);
}

/* Left Frosted Rail — matches ConversationSidebar */
.lit-list-pane {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--surface-sidebar);
  -webkit-backdrop-filter: blur(24px) saturate(165%);
  backdrop-filter: blur(24px) saturate(165%);
  border: 1px solid var(--glass-edge);
  border-radius: var(--radius-surface);
  box-shadow: var(--glass-shadow);
  overflow: hidden;
}

/* Right Studio Canvas — matches Chat Panel */
.lit-detail-pane {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--paper);
  border: 1px solid var(--glass-edge);
  border-radius: var(--radius-surface);
  box-shadow: var(--glass-shadow);
  overflow: hidden;
}

/* Unified 56px Headers across both panes */






.lit-count-pill {
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 11.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.lit-header-import-btn,
.lit-bar-import-btn {
  min-height: 30px;
  padding: 5px 11px;
  font-size: 12.5px;
  white-space: nowrap;
}

/* Search & Filter Dock */










.lit-search-clear {
  position: absolute;
  right: 6px;
  width: 22px;
  height: 22px;
  min-height: 22px;
  padding: 0;
  border: 0;
  border-radius: 999px;
  background: transparent;
  box-shadow: none;
  color: var(--muted);
  font-size: 15px;
  cursor: pointer;
  display: grid;
  place-items: center;
}

.lit-search-clear:hover {
  background: var(--hover-veil);
  color: var(--ink);
}

.lit-filter-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.lit-year-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0 10px;
  min-height: 30px;
  border-radius: var(--radius-pill);
  border: 1px solid color-mix(in srgb, var(--line-strong) 75%, transparent);
  background: color-mix(in srgb, var(--surface-card) 74%, transparent);
  color: var(--muted);
  font-size: 12px;
  white-space: nowrap;
}

.lit-year-pill svg {
  width: 13px;
  height: 13px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  flex-shrink: 0;
}

.lit-year-label {
  white-space: nowrap;
  flex-shrink: 0;
}

.lit-year-pill select {
  border: 0;
  padding: 2px 2px 2px 0;
  min-height: 0;
  background: transparent;
  box-shadow: none;
  color: var(--ink);
  font-size: 12px;
  font-weight: 560;
  cursor: pointer;
}

.lit-year-pill select:focus {
  outline: none;
}

.lit-reset-link {
  min-height: 26px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  box-shadow: none;
  color: var(--accent);
  font-size: 12px;
  font-weight: 560;
  white-space: nowrap;
  cursor: pointer;
}

.lit-reset-link:hover {
  background: var(--accent-soft);
}

.lit-tag-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.lit-filter-chip {
  min-height: 24px;
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-card) 72%, transparent);
  box-shadow: none;
  color: var(--muted);
  font-size: 11.5px;
  cursor: pointer;
  transition: background 150ms ease, border-color 150ms ease, color 150ms ease;
}

.lit-filter-chip:hover {
  border-color: var(--line-strong);
  color: var(--ink);
}

.lit-filter-chip.active {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: color-mix(in srgb, var(--accent) 42%, transparent);
  font-weight: 600;
}

.lit-side-alert {
  margin: 10px 14px 0;
  padding: 9px 12px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--danger) 28%, transparent);
  background: color-mix(in srgb, var(--danger-soft) 78%, transparent);
  color: var(--danger);
  font-size: 12.5px;
}

/* Sidebar List Area */
















.lit-quiet-icon.is-lg {
  width: 44px;
  height: 44px;
  border-radius: 13px;
}







.lit-quiet-action {
  min-height: 30px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line-strong);
  background: color-mix(in srgb, var(--surface-card) 85%, transparent);
  box-shadow: none;
  color: var(--ink);
  font-size: 12px;
  font-weight: 560;
  cursor: pointer;
}

.lit-quiet-action:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}

.lit-items {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
}

.lit-row {
  position: relative;
  width: 100%;
  text-align: left;
  padding: 11px 12px 11px 14px;
  border-radius: 12px;
  border: 1px solid transparent;
  background: color-mix(in srgb, var(--surface-card) 56%, transparent);
  box-shadow: none;
  display: grid;
  gap: 5px;
  cursor: pointer;
  transition: background 160ms var(--ease-out), border-color 160ms var(--ease-out), box-shadow 160ms var(--ease-out);
}

.lit-row:hover {
  background: color-mix(in srgb, var(--surface-card) 84%, transparent);
  border-color: var(--line);
}

.lit-row.active {
  background: var(--surface-glass-card);
  border-color: color-mix(in srgb, var(--accent) 34%, var(--line-strong));
  box-shadow:
    inset 0 1px 0 var(--inset-highlight),
    0 6px 18px -10px color-mix(in srgb, var(--accent) 38%, rgb(15 23 42 / 18%));
}

.lit-row.active::before {
  content: '';
  position: absolute;
  left: 5px;
  top: 50%;
  transform: translateY(-50%);
  width: 3px;
  height: 22px;
  border-radius: 99px;
  background: var(--accent);
}

.lit-row-top {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  min-width: 0;
}

.lit-row-year {
  padding: 1px 7px;
  border-radius: var(--radius-pill);
  background: var(--badge-ads-bg);
  color: var(--badge-ads-fg);
  font-weight: 620;
  flex-shrink: 0;
}

.lit-row-bib {
  font-family: var(--font-mono);
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.lit-row-cite {
  margin-left: auto;
  color: var(--muted);
  flex-shrink: 0;
}

.lit-row-title {
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.45;
  color: var(--ink);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.lit-row-authors {
  margin: 0;
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lit-row-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding-top: 2px;
}

.lit-tag-mini {
  font-size: 11px;
  padding: 1px 7px;
  border-radius: var(--radius-pill);
  background: var(--surface-tint);
  color: var(--muted);
}

.lit-pagination {
  padding: 10px 14px;
  border-top: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.lit-page-btn {
  min-height: 28px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-card) 80%, transparent);
  box-shadow: none;
  font-size: 12px;
  color: var(--ink);
}

.lit-page-num {
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

/* Right Detail Header Controls */
.lit-detail-bar-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.lit-bar-heading {
  font-size: 14.5px;
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
}

.lit-bar-sub {
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lit-bib-copy {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 26px;
  padding: 0 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-card) 75%, transparent);
  box-shadow: none;
  color: var(--muted);
  font-size: 11.5px;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
}

.lit-ads-short,
.lit-mobile-only-pill,
.lit-inline-copy {
  display: none;
}

.lit-meta-tile-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.lit-bib-copy code {
  font-family: var(--font-mono);
  font-size: 11.5px;
  color: var(--ink);
  background: transparent;
  padding: 0;
}

.lit-bib-copy:hover {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--line-strong));
  color: var(--accent);
}

.lit-bar-cite {
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.lit-detail-bar-actions {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-shrink: 0;
}

.lit-bar-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 28px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-card) 78%, transparent);
  color: var(--ink);
  font-size: 12px;
  font-weight: 560;
  text-decoration: none;
  white-space: nowrap;
  transition: border-color 150ms ease, color 150ms ease, background 150ms ease;
}

.lit-bar-link.is-ads {
  border-color: var(--badge-ads-border);
  background: var(--badge-ads-bg);
  color: var(--badge-ads-fg);
}

.lit-bar-link:hover {
  border-color: color-mix(in srgb, var(--accent) 48%, var(--line-strong));
  color: var(--accent);
  text-decoration: none;
}

.lit-bar-danger {
  min-height: 28px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  border: 1px solid color-mix(in srgb, var(--danger) 28%, transparent);
  background: color-mix(in srgb, var(--danger-soft) 72%, transparent);
  box-shadow: none;
  color: var(--danger);
  font-size: 12px;
  font-weight: 560;
  cursor: pointer;
}

.lit-bar-danger:hover {
  border-color: color-mix(in srgb, var(--danger) 55%, transparent);
  background: var(--danger-soft);
}

/* Right Detail Scroll Area */
.lit-detail-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  -webkit-overflow-scrolling: touch;
  padding: clamp(20px, 3vw, 36px) clamp(20px, 4vw, 52px);
  display: flex;
  flex-direction: column;
}

.lit-detail-scroll > * {
  flex-shrink: 0;
}

.lit-detail-state {
  margin: auto;
  max-width: 360px;
  display: grid;
  justify-items: center;
  text-align: center;
  gap: 10px;
}

.lit-detail-state h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 620;
  color: var(--ink);
}

.lit-detail-state p {
  margin: 0;
  line-height: 1.65;
}

/* Monograph Detail Reading Content */
.lit-detail-content {
  width: 100%;
  min-width: 0;
  max-width: var(--reading-max-width, 880px);
  margin: 0 auto;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
}

.lit-glass-card {
  position: relative;
  min-width: 0;
  padding: 20px 22px;
  border-radius: 16px;
  border: 1px solid var(--glass-edge);
  background: var(--surface-glass-card);
  -webkit-backdrop-filter: blur(18px) saturate(150%);
  backdrop-filter: blur(18px) saturate(150%);
  box-shadow: var(--shadow-card);
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
  overflow: hidden;
}

.lit-glass-card::before {
  content: '';
  position: absolute;
  inset: 0 18px auto 18px;
  height: 1.5px;
  background: var(--specular-sheen);
  opacity: 0.65;
  pointer-events: none;
}

.lit-monograph-kicker {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}

.lit-pub-name {
  font-size: 12.5px;
  font-weight: 550;
  color: var(--muted);
}

.lit-snapshot-time {
  margin-left: auto;
  font-size: 11.5px;
  color: var(--ink-tertiary);
  font-variant-numeric: tabular-nums;
}

.lit-paper-heading {
  margin: 0;
  font-family: var(--reading-font, var(--font-ui));
  font-size: clamp(19px, 1.9vw, 23px);
  font-weight: 650;
  line-height: 1.38;
  letter-spacing: -0.015em;
  color: var(--ink);
  word-break: break-word;
}

.lit-paper-authors {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--muted);
}

.lit-meta-strip {
  margin: 0;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  border-radius: 12px;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-subtle) 65%, transparent);
  overflow: hidden;
}

.lit-meta-tile {
  padding: 10px 13px;
  display: grid;
  gap: 3px;
  min-width: 0;
  border-bottom: 0;
}

.lit-meta-tile + .lit-meta-tile {
  border-left: 1px solid var(--line);
}

.lit-meta-tile dt {
  margin: 0;
  padding: 0;
  border: 0;
  font-size: 11px;
  color: var(--muted);
}

.lit-meta-tile dd {
  margin: 0;
  padding: 0;
  border: 0;
  font-size: 12.5px;
  font-weight: 560;
  color: var(--ink);
  word-break: break-all;
}

.lit-doi-code {
  margin-right: 6px;
}

.lit-abstract-block {
  padding-top: 12px;
  border-top: 1px solid var(--line);
  display: grid;
  gap: 8px;
}

.lit-subhead h2 {
  margin: 0;
  font-size: 12.5px;
  font-weight: 640;
  letter-spacing: 0.03em;
  color: var(--muted);
}

.lit-abstract-text {
  margin: 0;
  font-family: var(--reading-font, var(--font-ui));
  font-size: 14px;
  line-height: 1.85;
  color: var(--ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.lit-subhead {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.lit-translate-btn {
  min-height: 26px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  border: 1px solid color-mix(in srgb, var(--accent) 32%, var(--line));
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  flex-shrink: 0;
}

.lit-translate-btn:hover:not(:disabled) {
  border-color: var(--accent);
}

.lit-translate-btn:disabled {
  opacity: 0.6;
  cursor: default;
}

.lit-translate-block {
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--accent) 22%, var(--line));
  background: color-mix(in srgb, var(--accent-soft) 45%, var(--surface-card));
  display: grid;
  gap: 5px;
}

.lit-translate-label {
  font-size: 11px;
  font-weight: 640;
  letter-spacing: 0.03em;
  color: var(--accent);
}

.lit-translate-text {
  margin: 0;
  font-size: 14px;
  line-height: 1.85;
  color: var(--ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}

/* Section 2: Provenance & Model Explanation */
.lit-section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.lit-section-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.lit-section-head h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 640;
  color: var(--ink);
}

.lit-rev-meta {
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.lit-origin-pill-link {
  display: inline-flex;
  align-items: center;
  min-height: 28px;
  padding: 0 11px;
  border-radius: var(--radius-pill);
  border: 1px solid color-mix(in srgb, var(--accent) 32%, var(--line));
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
}

.lit-origin-pill-link:hover {
  border-color: var(--accent);
  text-decoration: none;
}

.lit-origin-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  font-size: 12.5px;
  color: var(--ink);
}

.lit-origin-meta em {
  font-style: normal;
  color: var(--muted);
  margin-right: 6px;
}

.lit-origin-notice {
  margin: 0;
  padding: 9px 12px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--surface-subtle) 75%, transparent);
  border: 1px solid var(--line);
  font-size: 12.5px;
  color: var(--muted);
}

.lit-model-note {
  padding: 13px 15px;
  border-radius: 12px;
  background: color-mix(in srgb, var(--badge-compute-bg) 72%, var(--surface-card));
  border: 1px solid var(--badge-compute-border);
  display: grid;
  gap: 7px;
}

.lit-model-note-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.lit-model-note p {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--ink);
  white-space: pre-wrap;
}

/* Section 3: Personal Tags & Reading Notes */
.lit-tags-editor {
  display: grid;
  gap: 10px;
}

.lit-tag-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.lit-empty-inline {
  font-size: 12px;
  color: var(--muted);
}

.lit-tag-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px 3px 11px;
  border-radius: var(--radius-pill);
  border: 1px solid color-mix(in srgb, var(--accent) 26%, transparent);
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 12.5px;
  font-weight: 560;
}

.lit-tag-chip button {
  padding: 0 3px;
  min-height: 0;
  border: 0;
  background: transparent;
  box-shadow: none;
  color: inherit;
  cursor: pointer;
  font-size: 14px;
  line-height: 1;
}

.lit-tag-input-row {
  display: flex;
  gap: 8px;
}

.lit-tag-input-row input {
  flex: 1 1 auto;
  min-height: 36px;
  padding: 6px 12px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--line-strong) 82%, transparent);
  background: color-mix(in srgb, var(--surface-card) 85%, transparent);
  color: var(--ink);
  font-size: 13px;
}

.lit-add-tag-btn {
  min-height: 36px;
  padding: 0 14px;
  border-radius: 10px;
  border: 1px solid var(--line-strong);
  background: color-mix(in srgb, var(--surface-card) 85%, transparent);
  box-shadow: none;
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 560;
  cursor: pointer;
}

.lit-add-tag-btn:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}

.lit-suggested-tags {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.lit-suggest-label {
  font-size: 11.5px;
  color: var(--muted);
}

.lit-suggest-chip {
  min-height: 23px;
  padding: 0 8px;
  border-radius: var(--radius-pill);
  border: 1px dashed var(--line-strong);
  background: transparent;
  box-shadow: none;
  color: var(--muted);
  font-size: 11.5px;
  cursor: pointer;
}

.lit-suggest-chip:hover {
  border-style: solid;
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}

.lit-note-editor {
  display: grid;
  gap: 6px;
}

.lit-note-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  font-weight: 560;
  color: var(--muted);
}

.lit-char-count {
  font-size: 11.5px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.lit-note-editor textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid color-mix(in srgb, var(--line-strong) 82%, transparent);
  background: color-mix(in srgb, var(--surface-card) 86%, transparent);
  color: var(--ink);
  font-family: var(--reading-font, var(--font-ui));
  font-size: 13.5px;
  line-height: 1.72;

}

.lit-note-editor textarea:focus {
  outline: none;
  border-color: color-mix(in srgb, var(--accent) 55%, var(--line-strong));
  background: var(--surface-card);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 14%, transparent);
}

.lit-save-feedback {
  margin: 0;
  padding: 9px 12px;
  border-radius: 10px;
  font-size: 12.5px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.lit-save-feedback.is-success {
  border: 1px solid color-mix(in srgb, var(--success) 26%, transparent);
  background: color-mix(in srgb, var(--success-soft) 78%, transparent);
  color: var(--success);
}

.lit-save-feedback.is-danger {
  border: 1px solid color-mix(in srgb, var(--danger) 28%, transparent);
  background: color-mix(in srgb, var(--danger-soft) 78%, transparent);
  color: var(--danger);
}

.lit-save-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 6px;
  border-top: 1px solid var(--line);
}

.lit-sync-status {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  color: var(--muted);
}

.lit-sync-status i {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: var(--success);
}

.lit-sync-status.is-dirty {
  color: var(--warning);
  font-weight: 560;
}

.lit-sync-status.is-dirty i {
  background: var(--warning);
}

.lit-save-btn {
  min-height: 36px;
  padding: 0 18px;
  border-radius: var(--radius-pill);
  font-size: 13px;
}

.lit-conflict-reload {
  min-height: 26px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  font-size: 12px;
}

/* Delete Dialog */
.lit-dialog {
  max-width: 420px;
  width: calc(100vw - 32px);
  padding: 22px 24px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-dialog);
  background: var(--surface-glass-float);
  -webkit-backdrop-filter: blur(24px) saturate(160%);
  backdrop-filter: blur(24px) saturate(160%);
  color: var(--ink);
  box-shadow: var(--shadow-float);
}

.lit-dialog::backdrop {
  background: rgb(8 14 24 / 42%);
  backdrop-filter: blur(4px);
}

.lit-dialog h2 {
  margin: 0 0 8px;
  font-size: 16.5px;
}

.lit-dialog-actions {
  margin-top: 18px;
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.lit-danger-confirm {
  min-height: 34px;
  padding: 0 16px;
  border-radius: var(--radius-pill);
  background: var(--danger);
  color: #fff;
  border: 1px solid var(--danger);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  border: 0;
}

.lit-mobile-back,
.is-empty-library > .lit-mobile-start {
  display: none;
}

@media (max-width: 1120px) {
  .lit-meta-strip {
    grid-template-columns: 1fr;
  }

  .lit-meta-tile + .lit-meta-tile {
    border-left: 0;
    border-top: 1px solid var(--line);
  }
}

@media (max-width: 980px) {
  .lit-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .lit-sidebar-resizer {
    display: none;
  }

  .lit-doi-full {
    display: none;
  }

  .literature-workspace[data-mobile-pane='list'] .lit-detail-pane {
    display: none;
  }

  .literature-workspace[data-mobile-pane='detail'] .lit-list-pane {
    display: none;
  }

  .lit-list-quiet-empty.is-empty-library {
    padding: 20px 4px;
    grid-template-columns: minmax(0, 1fr);
  }

  .is-empty-library > :is(.lit-quiet-icon, strong, p) {
    display: none;
  }

  .is-empty-library > .lit-mobile-start {
    display: grid;
  }

  .lit-mobile-back {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    flex: none;
    min-height: 34px;
    padding: 0 10px 0 6px;
    border-radius: var(--radius-pill);
    border: 1px solid var(--line-strong);
    background: var(--surface-card);
    box-shadow: none;
    color: var(--accent);
    font-size: 12.5px;
    font-weight: 600;
  }

  .lit-mobile-back svg {
    width: 16px;
    height: 16px;
    fill: none;
    stroke: currentColor;
    stroke-width: 2.1;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
}

@media (max-width: 680px) {
  .lit-list-pane,
  .lit-detail-pane {
    border-radius: 0;
    border-inline: 0;
    border-bottom: 0;
    box-shadow: none;
  }

  .lit-pane-header {
    padding: 10px 14px;
    min-height: 48px;
  }

  .lit-filters {
    padding: 10px 14px;
    gap: 8px;
  }

  .lit-search-field input,
  .lit-tag-input-row input,
  .lit-note-editor textarea {
    font-size: 16px;
  }

  .lit-list-scroll {
    padding: 8px 12px max(18px, env(safe-area-inset-bottom));
  }

  .lit-row {
    padding: 13px 14px;
    border-radius: 13px;
  }

  .lit-detail-bar {
    padding: 8px 12px;
    gap: 8px;
    min-height: 48px;
    flex-wrap: nowrap;
  }

  .lit-detail-bar-meta {
    display: none;
  }

  .lit-ads-full,
  .lit-doi-full {
    display: none;
  }

  .lit-ads-short {
    display: inline;
  }

  .lit-detail-bar-actions {
    margin-left: auto;
    flex: 0 1 auto;
    min-width: 0;
    flex-wrap: nowrap;
    gap: 6px;
  }

  .lit-bar-link,
  .lit-bar-danger {
    min-height: 32px;
    padding: 0 10px;
    font-size: 12px;
  }

  .lit-detail-scroll {
    padding: 12px 12px max(24px, env(safe-area-inset-bottom));
    overflow-x: hidden;
  }

  .lit-glass-card {
    padding: 15px 14px;
    border-radius: 14px;
  }

  .lit-monograph-kicker {
    gap: 6px 8px;
  }

  .lit-snapshot-time {
    margin-left: 0;
  }

  .lit-paper-heading {
    font-size: 17px;
    line-height: 1.42;
  }

  .lit-save-bar {
    position: sticky;
    bottom: 0;
    padding: 10px 0 max(4px, env(safe-area-inset-bottom));
    background: var(--surface-card);
  }

  .lit-save-btn {
    min-height: 40px;
    padding: 0 20px;
  }
}

/* Phone workflow: search first, refine on demand, and read one paper at a time. */
.lit-mobile-filter-toggle,
.lit-mobile-reading-nav {
  display: none;
}

.lit-refinement {
  display: contents;
}

@media (max-width: 980px) {
  .lit-list-pane {
    background: var(--surface-card);
    -webkit-backdrop-filter: none;
    backdrop-filter: none;
  }

  .lit-pane-header,
  .lit-detail-bar {
    min-height: 56px;
    padding: 6px 12px;
  }

  .lit-pane-title-group h1 {
    font-size: 17px;
  }

  .lit-filters {
    flex: 0 0 auto;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: start;
    gap: 8px;
    padding: 8px 12px;
  }

  .lit-mobile-filter-toggle {
    display: inline-flex;
    min-height: 44px;
    align-items: center;
    justify-content: center;
    gap: 5px;
    padding-inline: 10px;
    border-radius: 10px;
    border-color: var(--line-strong);
    background: var(--surface-card);
    color: var(--ink);
    white-space: nowrap;
  }

  .lit-mobile-filter-toggle[aria-expanded='true'],
  .lit-filter-count {
    background: var(--accent-soft);
    color: var(--accent);
  }

  .lit-mobile-filter-toggle svg {
    width: 16px;
    height: 16px;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linecap: round;
  }

  .lit-filter-count {
    display: grid;
    min-width: 18px;
    min-height: 18px;
    justify-items: center;
    align-items: center;
    border-radius: 99px;
    font-size: 11px;
  }

  .lit-refinement {
    display: none;
    grid-column: 1 / -1;
    min-width: 0;
  }

  .lit-refinement.is-open {
    display: grid;
    gap: 6px;
    padding: 7px 8px;
    border: 1px solid var(--line);
    border-radius: 12px;
    background: var(--surface-subtle);
  }

  .lit-refinement .lit-tag-bar {
    flex-wrap: wrap;
    max-height: min(26dvh, 160px);
    overflow: auto;
    overscroll-behavior: contain;
  }

  .lit-refinement .lit-filter-chip {
    max-width: 100%;
    white-space: normal;
    overflow-wrap: anywhere;
  }

  .lit-list-scroll {
    padding-block-start: 6px;
    overscroll-behavior-y: contain;
  }

  .lit-row-bib {
    display: none;
  }

  .lit-row-title {
    overflow-wrap: anywhere;
    -webkit-line-clamp: 3;
  }

  .lit-search-clear {
    right: 3px;
    width: 34px;
    min-height: 36px;
  }

  .lit-search-field input {
    padding-right: 39px;
  }


  .lit-refinement :deep(.ui-select-trigger),
  .lit-search-field input,
  .lit-header-import-btn,
  .lit-mobile-back,
  .lit-inline-copy,
  .lit-bar-link,
  .lit-bar-danger,
  .lit-filter-chip,
  .lit-reset-link,
  .lit-page-btn,
  .lit-save-btn {
    min-height: 44px;
  }

  .lit-mobile-reading-nav {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.25fr);
    flex: 0 0 auto;
    gap: 6px;
    padding: 5px 12px 8px;
    border-bottom: 1px solid var(--line);
    background: var(--surface-card);
  }

  .lit-mobile-reading-nav button {
    min-width: 0;
    min-height: 44px;
    padding: 4px 6px;
    border-radius: 9px;
    border-color: transparent;
    background: var(--surface-subtle);
    color: var(--accent);
    font-size: 13px;
    font-weight: 600;
  }

  .lit-detail-scroll {
    overscroll-behavior-y: contain;
    scroll-padding-top: 12px;
  }

  .lit-detail-bar-meta {
    display: none;
  }

  .lit-ads-full,
  .lit-doi-full {
    display: none;
  }

  .lit-ads-short {
    display: inline;
  }

  .lit-detail-bar {
    flex-wrap: nowrap;
  }

  .lit-detail-bar-actions {
    margin-left: auto;
    flex: 0 1 auto;
    min-width: 0;
    flex-wrap: nowrap;
    gap: 5px;
  }

  .lit-bar-link,
  .lit-bar-danger {
    padding-inline: 8px;
  }

  .lit-mobile-only-pill {
    display: inline-flex;
  }

  .lit-inline-copy {
    display: inline-flex;
    align-items: center;
    padding: 0 8px;
    border-radius: var(--radius-pill);
    border: 1px solid var(--line-strong);
    background: var(--surface-card);
    box-shadow: none;
    color: var(--accent);
    font-size: 11px;
    font-weight: 560;
  }

  .lit-glass-card {
    background: var(--surface-card);
    -webkit-backdrop-filter: none;
    backdrop-filter: none;
  }
}

/* V2.6 Left-Rail Mode Switcher, Multi-select Batch Bar & Frontiers Pane */








.lit-library-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.lit-select-toggle {
  margin-left: auto;
  padding: 4px 10px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--muted);
  font-size: 12px;
  font-weight: 550;
  cursor: pointer;
}

.lit-select-toggle.active {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
}

.lit-batch-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 6px 8px;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-subtle);
}

.lit-batch-count {
  font-size: 11.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.lit-batch-chip {
  padding: 3px 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  font-size: 11.5px;
  font-weight: 550;
  cursor: pointer;
}

.lit-batch-chip.is-accent {
  margin-left: auto;
  border-color: var(--accent);
  background: var(--accent);
  color: var(--accent-ink, #fff);
}

.lit-batch-chip:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.lit-item-wrap.is-selecting {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: start;
  gap: 6px;
}

.lit-row-checkbox {
  margin: 14px 0 0 4px;
  width: 15px;
  height: 15px;
  accent-color: var(--accent);
  cursor: pointer;
}

.lit-bar-link.is-accent {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
}

.lit-arxiv-link {
  color: var(--accent);
  text-decoration: none;
  font-size: 12.5px;
}

.lit-arxiv-link:hover {
  text-decoration: underline;
}

/* Keep the library switch in the existing detail toolbar, not in a separate row. */
.lit-space-mobile { display: none; }
@media (min-width: 981px) {
  .lit-detail-bar { flex-wrap: wrap; }
  .lit-detail-bar-empty {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    align-items: center;
    padding-inline: 14px;
  }
  .lit-detail-bar-empty .lit-detail-space { grid-column: 2; }
}
@media (max-width: 980px) {
  .lit-detail-space { display: none; }
  .lit-space-mobile { display: block; padding: 8px 12px 2px; flex: none; }
}
</style>
