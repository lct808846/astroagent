<script setup lang="ts">
import LibraryOverview from '../components/LibraryOverview.vue'
import LiteratureSpaceNav from '../components/LiteratureSpaceNav.vue'
import '../catalog-workspace.css'
import '../literature-rail.css'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { request } from '../api'
import { literatureApi } from '../api/literature'
import { pdfQuote, type Passage } from '../utils/usePdfTranslation'
import { emptyFilters, management, personal, root, useBookLabels, type Edition, type Listing, type Submission } from '../api/library'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import LibraryFilters from '../components/LibraryFilters.vue'
import LibraryPdfReader from '../components/LibraryPdfReader.vue'
import { useLibraryPdf } from '../utils/useLibraryPdf'
import LibraryReader from '../components/LibraryReader.vue'
import LibraryReview from '../components/LibraryReview.vue'
import LibraryUpload from '../components/LibraryUpload.vue'
import StatusNotice from '../components/StatusNotice.vue'
import SuccessToast from '../components/SuccessToast.vue'
import UiSelect from '../components/UiSelect.vue'
import WorkspaceAccountMenu from '../components/WorkspaceAccountMenu.vue'
import { useSidebarResize } from '../utils/useSidebarResize'
import { useProjects } from '../stores/projects'

type Entry = Edition | Submission
type Candidate = { id: string; bibcode: string; title: string; year: number | null }
const route = useRoute()
const router = useRouter()
const { bi, intlLocale } = useI18n()
const projectsStore = useProjects()
const { subjects, kinds, options } = useBookLabels()
const admin = computed(() => !!identityUser.value?.admin)
const sidebar = ref<HTMLElement | null>(null)
const { width: sidebarWidth, resizing: resizingSidebar, start: startSidebarResize, step: stepSidebarResize, reset: resetSidebarResize } = useSidebarResize(sidebar, {
  storageKey: 'astroagent.literature.sidebar_width.v1',
  minWidth: 248,
  maxWidth: 540,
  defaultWidth: 282,
})
const mode = ref<'catalog' | 'mine' | 'review'>('catalog')
const filters = ref(emptyFilters())
const status = ref('')
const statuses = computed<Record<string, string>>(() => ({
  pending: bi('待审核', 'Pending'), returned: bi('已退回', 'Returned'),
  withdrawn: bi('已撤回', 'Withdrawn'), published: bi('已发布', 'Published'), removed: bi('已下架', 'Removed'),
}))
const q = ref('')
const page = ref(1)
const more = ref(false)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const total = ref(0)
const contributor = (entry: Submission) => entry.submitter || bi('账号已注销', 'Deleted account')
const overview = ref(false)
const heading = computed(() => mode.value === 'catalog' ? bi('馆藏总览', 'Collection')
  : mode.value === 'review' ? bi('审核管理', 'Review queue') : bi('我的投稿', 'My submissions'))
function selectEntry(id: string) {
  const entry = items.value.find(row => row.id === id)
  if (!entry) return
  overview.value = false
  if ('status' in entry) detail.value = entry
  else void router.push('/library/' + id)
}
const items = ref<Entry[]>([])
const detail = ref<Entry>()
const detailLoading = ref(false)
const recordIdentifierIsDoi = computed(() => /^(?:(?:https?:\/\/(?:dx\.)?doi\.org\/)|(?:doi:\s*))?10\.\d{4,9}\/\S+$/i.test(detail.value?.book.identifier.trim() || ''))
const { pdf, openPdf, rememberPage, closePdf } = useLibraryPdf(() => detail.value?.id)
watch(mode, closePdf)
const upload = ref<InstanceType<typeof LibraryUpload>>()
const candidates = ref<Candidate[]>([])
const selection = ref('')
let listSeq = 0
let detailSeq = 0
let timer: ReturnType<typeof setTimeout>

async function load() {
  const seq = ++listSeq
  loading.value = true
  try {
    const params = new URLSearchParams({ q: q.value, page: String(page.value) })
    const catalog = mode.value === 'catalog'
    if (catalog) {
      for (const [key, value] of Object.entries(filters.value)) if (value) params.set(key, value)
    } else params.set('status', status.value)
    const path = catalog ? root + '/editions' : mode.value === 'mine' ? root + '/submissions/mine' : management + '/submissions'
    const result = await request<Listing<Entry>>(path + '?' + params)
    if (seq !== listSeq) return
    total.value = result.total ?? result.items.length
    items.value = result.items
    if (!items.value.length && page.value > 1) page.value--
    more.value = result.has_more
  } catch (e) {
    if (seq === listSeq) error.value = (e as Error).message
  } finally {
    if (seq === listSeq) loading.value = false
  }
}
function search(reset = true) {
  listSeq++
  clearTimeout(timer)
  if (reset) page.value = 1
  items.value = []
  if (mode.value !== 'catalog') detail.value = undefined
  timer = setTimeout(load, 200)
}
async function show(id: string) {
  const seq = ++detailSeq
  detail.value = undefined
  candidates.value = []
  selection.value = ''
  moveTarget.value = ''
  detailLoading.value = !!id && mode.value === 'catalog'
  if (!detailLoading.value) return
  try {
    const entry = await request<Edition>(root + '/editions/' + encodeURIComponent(id))
    if (seq === detailSeq) detail.value = entry
  } catch (e) { if (seq === detailSeq) error.value = (e as Error).message }
  finally { if (seq === detailSeq) detailLoading.value = false }
}
function switchTo(next: typeof mode.value) {
  detailSeq++
  detailLoading.value = false
  detail.value = undefined
  mode.value = next
  status.value = ''
  overview.value = false
  total.value = 0
  filters.value = emptyFilters()
  q.value = ''
  if (route.params.editionId) void router.push('/library')
  search()
}
async function changed(id?: string) {
  if (!route.path.startsWith('/library')) return
  notice.value = bi('馆藏记录已更新', 'Library updated')
  if (id) {
    mode.value = 'catalog'
    if (id === route.params.editionId) await show(id)
    else await router.push('/library/' + id)
  } else {
    detail.value = undefined
    if (route.params.editionId) await router.replace('/library')
  }
  await load()
}
async function onUploaded(id: string) {
  if (!id) switchTo('mine')
  await changed(id)
}
async function withdraw(entry: Submission) {
  busy.value = true
  try {
    await request(root + '/submissions/' + entry.id + '/withdraw?revision=' + entry.revision, 'POST', {})
    await changed()
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
const pendingQuote = ref<Passage>()
const matchDialog = ref<HTMLDialogElement>()
watch(pdf, () => { pendingQuote.value = undefined; matchDialog.value?.close() })

async function saveQuote(passage: Passage) {
  const entry = detail.value
  if (busy.value || !entry || !('files' in entry)) return
  const quote = pdfQuote(passage)
  const current = pdf.value
  busy.value = true
  try {
    if (quote.length > 4000) throw new Error(bi('摘录过长，请缩短选区', 'Shorten the selection'))
    if (!entry.item_id) {
      const result = await linkRecord(entry)
      if (pdf.value !== current || entry !== detail.value) return
      if (!result.item_id) {
        candidates.value = result.candidates ?? []
        pendingQuote.value = passage
        matchDialog.value?.showModal()
        return
      }
      entry.item_id = result.item_id
    }
    const item = await literatureApi.detail(entry.item_id)
    if (pdf.value !== current || entry !== detail.value) return
    const note = (item.note ? item.note + '\n\n' : '') + quote
    if (note.length > 4000) throw new Error(bi('个人笔记最多 4000 字，请缩短摘录', 'Shorten the excerpt to fit the 4,000-character limit'))
    await literatureApi.update(entry.item_id, { expected_revision: item.revision, note })
    if (pdf.value === current) notice.value = bi('已摘录到个人笔记', 'Added to personal notes')
  } catch (e) {
    if (pdf.value === current) error.value = (e as Error).message
  } finally { busy.value = false }
}

function linkRecord(entry: Edition) {
  return request<{ item_id?: string; candidates?: Candidate[] }>(personal + '/library-links', 'POST', {
    edition_id: entry.id, item_id: selection.value && selection.value !== 'new' ? selection.value : null,
    separate: selection.value === 'new',
  })
}

async function collect(entry: Edition) {
  busy.value = true
  try {
    const result = await linkRecord(entry)
    if (detail.value?.id !== entry.id) return
    candidates.value = result.candidates ?? []
    if (result.item_id) {
      entry.item_id = result.item_id
      notice.value = bi('已加入个人文献库', 'Added to personal library')
    }
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
// 「移入科研项目」：选择目标项目后，把馆藏 PDF 导入项目知识库并建立文献关联。
const moveTarget = ref('')
const moving = ref(false)
const moveProjects = computed(() => projectsStore.customProjects.map(p => ({ value: p.id, label: p.name })))
async function openMoveToProject() {
  const entryId = detail.value?.id
  moveTarget.value = ''
  await projectsStore.load().catch(() => undefined)
  if (detail.value?.id !== entryId) return
  if (!projectsStore.customProjects.length) {
    error.value = bi('暂无科研项目，请先在工作台创建项目。', 'No project yet. Create one in the workbench first.')
    return
  }
  moveTarget.value = projectsStore.customProjects[0]?.id || ''
}
async function moveToProject(entry: Edition) {
  if (!moveTarget.value || moving.value) return
  moving.value = true
  try {
    const result = await request<{ item_id: string; document_id: string; project_id: string; duplicate: boolean; message: string }>(
      personal + '/library-links/move-to-project', 'POST', {
        edition_id: entry.id, project_id: moveTarget.value,
        item_id: selection.value && selection.value !== 'new' ? selection.value : null,
        separate: selection.value === 'new',
      })
    if (detail.value?.id !== entry.id) return
    entry.item_id = result.item_id
    notice.value = result.duplicate ? bi('已关联到项目', 'Linked to project') : bi('已移入科研项目', 'Moved to project')
  } catch (e) { error.value = (e as Error).message }
  finally { moving.value = false }
}
watch([filters, status, q], () => search(), { deep: true })
watch(page, () => search(false))
watch(() => route.params.editionId, value => {
  if (value && mode.value !== 'catalog') { mode.value = 'catalog'; search() }
  void show(typeof value === 'string' ? value : '')
}, { immediate: true })
onBeforeUnmount(() => { clearTimeout(timer); listSeq++; detailSeq++ })
void load()
</script>

<template>
  <div
class="workspace-panes shared-library" :data-detail="!!route.params.editionId || !!detail || overview" :data-resizing="resizingSidebar || undefined"
    :style="sidebarWidth === null ? undefined : { '--literature-sidebar-width': `${sidebarWidth}px` }">
    <StatusNotice v-model:message="error" />
    <SuccessToast v-model:message="notice" />
    <LibraryUpload ref="upload" shared @saved="onUploaded" />
    <aside ref="sidebar" class="library-rail lit-list-pane" :aria-label="bi('公共图书馆目录', 'Public library directory')">
      <header class="lit-pane-header">
        <LiteratureSpaceNav class="library-space-mobile" current="public" />
        <div class="lit-pane-title-group"><h1>{{ bi('公共图书馆', 'Public library') }}</h1></div>
        <button type="button" class="button-primary lit-header-import-btn" @click="upload?.open()">
          {{ admin ? bi('上传发布', 'Publish') : bi('投稿', 'Contribute') }}
        </button>
      </header>
      <div class="lit-rail-mode">
        <div class="ui-segmented lit-rail-segmented" :class="{ 'is-admin': admin }" :aria-label="bi('公共图书馆视图', 'Public library mode')">
          <button :aria-pressed="mode === 'catalog'" @click="switchTo('catalog')">{{ bi('馆藏', 'Catalog') }}</button>
          <button :aria-pressed="mode === 'mine'" @click="switchTo('mine')">{{ bi('我的投稿', 'My submissions') }}</button>
          <button v-if="admin" :aria-pressed="mode === 'review'" @click="switchTo('review')">{{ bi('审核', 'Review') }}</button>
        </div>
      </div>
      <button class="library-overview-button" @click="overview = true; detail = undefined; route.params.editionId && router.push('/library')">{{ heading }} · {{ total }}</button>
      <div class="lit-filters">
        <label class="lit-search-field">
          <span class="sr-only">{{ bi('检索', 'Search') }}</span>
          <svg class="lit-search-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
          <input v-model.trim="q" type="search" maxlength="200" :placeholder="mode === 'catalog' ? bi('标题、作者或标识符', 'Title, author or identifier') : bi('标题、标识符或投稿日期', 'Title, identifier or submission date')" />
        </label>
        <LibraryFilters v-if="mode === 'catalog'" v-model="filters" compact />
        <UiSelect v-else v-model="status" :options="options(statuses, bi('全部状态', 'All statuses'))" :aria-label="bi('状态', 'Status')" />
      </div>
      <div class="lit-list-scroll" :aria-busy="loading">
        <div v-if="loading && !items.length" class="lit-list-skeleton" role="status" :aria-label="bi('正在加载…', 'Loading…')">
          <div v-for="n in 3" :key="n" class="lit-skeleton-card" aria-hidden="true">
            <span class="sk-line sk-short" /><span class="sk-line sk-full" /><span class="sk-line sk-mid" />
          </div>
        </div>
        <div v-else-if="!items.length" class="lit-list-quiet-empty">
          <span class="lit-quiet-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20" /></svg></span>
          <strong>{{ bi('暂无匹配记录', 'No matching records') }}</strong>
        </div>
        <div v-else class="library-rows">
          <button
v-for="entry in items" :key="entry.id" class="library-row lit-index-row" :aria-pressed="entry.id === detail?.id"
            @click="selectEntry(entry.id)">
            <span class="lit-index-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M6 3h9l4 4v14H6zM15 3v5h4M9 12h7M9 16h7" /></svg></span>
            <span class="lit-index-copy">
              <strong class="lit-index-title">{{ entry.book.title }}</strong>
              <span class="lit-index-meta">{{ 'status' in entry ? [contributor(entry), statuses[entry.status]].filter(Boolean).join(' · ') : [entry.book.authors, entry.files.map(file => file.format.toUpperCase()).join(' / ')].filter(Boolean).join(' · ') }}</span>
            </span>
          </button>
        </div>
      </div>
      <footer v-if="page > 1 || more" class="library-pagination">
        <button :disabled="loading || page === 1" @click="page--">{{ bi('上一页', 'Previous') }}</button>
        <span>{{ page }}</span>
        <button :disabled="loading || !more" @click="page++">{{ bi('下一页', 'Next') }}</button>
      </footer>
      <footer class="workspace-account-footer"><WorkspaceAccountMenu /></footer>
    </aside>
    <div
class="workbench-resizer library-sidebar-resizer" role="separator" aria-orientation="vertical"
      :aria-label="bi('调整文献侧边栏宽度', 'Resize literature sidebar')" tabindex="0"
      @pointerdown="startSidebarResize" @dblclick="resetSidebarResize"
      @keydown.left.prevent="stepSidebarResize(-20)" @keydown.right.prevent="stepSidebarResize(20)" @keydown.home.prevent="resetSidebarResize" />
    <main class="library-detail lit-detail-pane">
      <header v-if="!pdf" class="library-detail-header lit-detail-bar">
        <LiteratureSpaceNav current="public" />
        <button
          v-if="detail || overview || route.params.editionId"
          class="library-detail-back" :class="{ 'mobile-only': !detail && !route.params.editionId }" type="button"
          @click="overview = false; detail = undefined; route.params.editionId && router.push('/library')"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6" /></svg>{{ bi('返回列表', 'Back') }}
        </button>
      </header>
      <LibraryPdfReader
        v-if="pdf && detail" :key="pdf.id" :title="detail.book.title" :pdf="pdf"
        :note-label="'files' in detail ? detail.item_id ? bi('摘录到个人笔记', 'Add to notes') : bi('收藏并摘录', 'Save & quote') : undefined"
        @close="closePdf" @page="rememberPage" @quote="saveQuote"
      />
      <dialog ref="matchDialog" class="catalog-modal-dialog" :aria-label="bi('关联个人书目', 'Match personal record')">
        <div class="catalog-modal-header">
          <UiSelect
            v-model="selection" :placeholder="bi('发现同名书目，请选择', 'Choose a possible match')" :aria-label="bi('关联个人书目', 'Match personal record')"
            :options="[{ value: 'new', label: bi('另存为新书目', 'Create new record') }, ...candidates.map(c => ({ value: c.id, label: c.title + ' · ' + c.bibcode }))]" />
          <button type="button" @click="matchDialog?.close()">{{ bi('取消', 'Cancel') }}</button>
          <button type="button" :disabled="!selection || busy" @click="matchDialog?.close(); pendingQuote && saveQuote(pendingQuote)">{{ bi('摘录到个人笔记', 'Add to notes') }}</button>
        </div>
      </dialog>
      <div v-show="!pdf" class="library-detail-body" :class="{ 'has-record': !!detail }">
      <div v-if="detail" :key="detail.id" class="library-record-layout" :class="{ 'is-edition': 'files' in detail, 'has-tools': !('files' in detail) && detail.status !== 'removed' && detail.status !== 'published' && (mode === 'mine' || (mode === 'review' && admin && detail.status === 'pending')) }">
        <article class="reading-sheet library-record-main">
          <div class="library-record-header">
            <div class="library-record-kicker ui-pill-list">
              <span class="ui-pill ui-pill-accent">{{ kinds[detail.book.kind] || bi('待补充', 'Unclassified') }}</span>
              <span v-for="key in detail.book.subjects" :key="key" class="ui-pill">{{ subjects[key] }}</span>
            </div>
            <LibraryReview v-if="admin && 'files' in detail" class="library-record-admin" :entry="detail" compact @changed="changed" />
          </div>
          <h1 class="lit-paper-heading">{{ detail.book.title }}</h1>
          <p class="lit-paper-authors">{{ detail.book.authors || bi('作者未提供', 'Author unavailable') }}</p>
          <dl v-if="detail.book.edition || detail.book.identifier" class="library-record-meta">
            <template v-if="detail.book.edition"><dt>{{ bi('卷期 / 版本', 'Edition / issue') }}</dt><dd>{{ detail.book.edition }}</dd></template>
            <template v-if="detail.book.identifier"><dt>{{ recordIdentifierIsDoi ? 'DOI' : bi('标识符', 'Identifier') }}</dt><dd>{{ detail.book.identifier }}</dd></template>
          </dl>
          <template v-if="'files' in detail">
            <section class="library-record-files">
              <h2>{{ bi('文献原文', 'Full text') }}</h2>
              <LibraryReader :files="detail.files" primary @open-pdf="openPdf" />
              <small v-for="file in detail.files.filter(f => f.identifier && f.identifier !== detail?.book.identifier)" :key="file.id">{{ file.format.toUpperCase() }} · {{ file.identifier }}</small>
            </section>
          </template>
          <template v-else>
            <section class="library-record-files library-submission-info">
              <h2>{{ bi('投稿信息', 'Submission details') }}</h2>
              <span class="ui-pill ui-pill-accent">{{ statuses[detail.status] }} · {{ bi('修订', 'Revision') }} {{ detail.revision }}</span>
              <p>{{ bi('投稿人', 'Contributor') }} · {{ contributor(detail) }} · {{ new Date(detail.submitted_at).toLocaleString(intlLocale) }}</p>
              <p v-if="detail.rights">{{ bi('传播授权依据', 'Distribution permission') }} · {{ detail.rights }}</p>
              <p v-if="detail.reason">{{ bi('处理原因', 'Reason') }} · {{ detail.reason }}</p>
              <small>{{ bi('分类依据', 'Classification') }} · {{ detail.vocabulary }} · {{ Object.values(detail.evidence ?? {}).join(' · ') }}</small>
              <RouterLink v-if="detail.status === 'published'" :to="'/library/' + detail.edition_id">{{ bi('打开馆藏', 'Open edition') }} →</RouterLink>
              <LibraryReader v-else-if="detail.status !== 'removed'" :files="[detail]" scope="submission" @open-pdf="openPdf" />
            </section>
          </template>
          <section v-if="'files' in detail" class="library-record-tools library-record-collection" :aria-label="bi('收藏与项目', 'Collection & projects')">
            <h2>{{ bi('收藏与项目', 'Collection & projects') }}</h2>
            <RouterLink v-if="detail.item_id" class="library-saved-link" :to="'/literature/' + detail.item_id">{{ bi('已加入 · 打开个人文献', 'Saved · Open personal record') }} →</RouterLink>
            <template v-else>
              <UiSelect
                v-if="candidates.length" v-model="selection" :placeholder="bi('发现同名书目，请选择', 'Choose a possible match')" :aria-label="bi('关联个人书目', 'Match personal record')"
                :options="[{ value: 'new', label: bi('另存为新书目', 'Create new record') }, ...candidates.map(c => ({ value: c.id, label: c.title + ' · ' + c.bibcode }))]" />
              <div class="library-collect-actions">
                <button class="button-secondary" :disabled="busy || (!!candidates.length && !selection)" @click="collect(detail)">{{ bi('加入个人文献库', 'Add to personal library') }}</button>
                <button class="button-secondary" :disabled="busy || moving" @click="openMoveToProject()">{{ bi('移入科研项目', 'Move to project') }}</button>
              </div>
              <div v-if="moveTarget" class="library-move-row">
                <UiSelect v-model="moveTarget" :options="moveProjects" :aria-label="bi('选择目标项目', 'Choose target project')" :placeholder="bi('选择目标项目', 'Choose target project')" />
                <button class="button-primary" :disabled="moving" @click="moveToProject(detail)">{{ bi('确认移入', 'Confirm') }}</button>
              </div>
            </template>
          </section>
        </article>
        <aside v-if="!('files' in detail) && detail.status !== 'removed' && detail.status !== 'published' && (mode === 'mine' || (mode === 'review' && admin && detail.status === 'pending'))" class="library-record-tools" :aria-label="bi('投稿管理', 'Submission management')">
          <section class="library-tool-section library-management-actions">
            <h2>{{ bi('投稿管理', 'Submission management') }}</h2>
            <LibraryReview v-if="mode === 'review' && admin && detail.status === 'pending'" :entry="detail" @changed="changed" />
            <div v-if="mode === 'mine'" class="ui-pill-list">
              <button v-if="detail.status !== 'withdrawn'" :disabled="busy" @click="withdraw(detail)">{{ bi('撤回投稿', 'Withdraw') }}</button>
              <button @click="upload?.open(detail)">{{ bi('修改并重提', 'Revise and resubmit') }}</button>
            </div>
          </section>
        </aside>
      </div>
      <div v-else-if="route.params.editionId" class="library-detail-empty" role="status">
        <span class="muted">{{ detailLoading ? bi('正在读取文献…', 'Loading document…') : bi('文献详情暂不可用', 'Document unavailable') }}</span>
      </div>
      <template v-else>
        <button v-if="overview" class="back" @click="overview = false">{{ bi('返回列表', 'Back to list') }}</button>
        <LibraryOverview
          :title="heading" :loading="loading" :total="total"
          :publication-label="bi('卷期 / 版本', 'Edition / issue')"
          :date-label="mode === 'catalog' ? bi('标识符', 'Identifier') : bi('投稿日期', 'Submitted')"
          :badge-label="mode === 'catalog' ? bi('原文', 'Full text') : bi('状态', 'Status')"
          :rows="items.map(entry => ({
            id: entry.id, title: entry.book.title, authors: entry.book.authors,
            publication: entry.book.edition || kinds[entry.book.kind],
            date: 'status' in entry ? new Date(entry.submitted_at).toLocaleDateString(intlLocale) : entry.book.identifier,
            description: 'status' in entry ? bi('投稿人', 'Contributor') + ' · ' + contributor(entry) : '',
            badge: 'status' in entry ? statuses[entry.status] : [...new Set(entry.files.map(file => file.format.toUpperCase()))].join(' / '),
          }))" @open="selectEntry">
          <div v-if="mode !== 'catalog'" class="ui-pill-list">
            <button v-for="(label, key) in statuses" :key="key" :aria-pressed="status === key" @click="status = status === key ? '' : key">{{ label }}</button>
          </div>
        </LibraryOverview>
      </template>
      </div>
    </main>
  </div>
</template>

<style scoped>
.shared-library {
  display: grid;
  grid-template-columns: var(--literature-sidebar-width, clamp(252px, 22vw, 300px)) var(--workspace-gap) minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  gap: 0;
  flex: 1 1 0;
  min-height: 0;
  min-width: 0;
  padding: 0;
}
.library-rail, .library-detail {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  border: 1px solid var(--glass-edge);
  border-radius: var(--radius-surface);
  background: var(--paper);
  box-shadow: var(--glass-shadow);
}
.library-rail {
  background: var(--surface-sidebar);
  -webkit-backdrop-filter: blur(24px) saturate(165%);
  backdrop-filter: blur(24px) saturate(165%);
}
.lit-pane-title-group h1 { overflow: hidden; text-overflow: ellipsis; }
.lit-header-import-btn { flex: none; min-height: 30px; padding: 5px 11px; white-space: nowrap; }
.library-sidebar-resizer { width: var(--workspace-gap); }
.shared-library[data-resizing] .library-sidebar-resizer::after { opacity: 1; height: 52px; background: var(--accent); }
.lit-rail-segmented.is-admin { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.lit-rail-segmented button { min-width: 0; padding-inline: 5px; white-space: normal; }
.library-rows { display: grid; gap: var(--space-3); align-content: start; grid-template-columns: minmax(0, 1fr) }
.library-collect-actions { display: grid; gap: var(--space-2); grid-template-columns: minmax(0, 1fr); }
.library-move-row { display: grid; gap: var(--space-2); grid-template-columns: minmax(0, 1fr); }
.library-move-row :deep(.ui-select) { flex: 1 1 auto; min-width: 0; }
.library-rows { gap: 2px; }
.library-row[aria-pressed=true] { background: var(--accent-soft); box-shadow: inset 3px 0 0 var(--accent); }
.library-pagination { display: flex; flex: none; justify-content: space-between; align-items: center; padding: 8px 12px; border-top: 1px solid var(--line); }
.library-detail-header { justify-content: flex-start; }
.library-detail-back { display: inline-flex; align-items: center; justify-content: center; gap: 6px; flex: none; margin-inline-start: auto; }
.library-detail-back svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.library-detail-back.mobile-only { display: none; }
.library-detail-body { padding: var(--space-4); overflow: auto; min-height: 0; flex: 1; display: flex; flex-direction: column; }
.library-detail-empty { display: grid; justify-items: center; text-align: center; gap: 12px; margin: auto; color: var(--muted); }
.library-detail-empty h3 { font-size: var(--r2-title, 21px); font-weight: 600; }
/* Published records share one centered reading sheet; submissions keep their review inspector. */
.library-detail { container: public-library / inline-size; }
.library-record-layout { width: 100%; display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-4); align-items: start; max-width: 1030px; margin-inline: auto; }
.library-record-layout.is-edition { padding-block: clamp(4px, 1.5cqi, 24px); }
.library-record-header { display: flex; justify-content: space-between; align-items: flex-start; gap: var(--space-3); }
.library-record-kicker { min-width: 0; }
.library-record-admin { flex: none; }
.library-record-admin :deep(.file-more) { width: 36px; height: 36px; display: inline-flex; padding: 0; align-items: center; justify-content: center; border-radius: var(--radius-button); }
.library-record-main { width: 100%; min-width: 0; margin: 0; padding: clamp(16px, 2vw, 26px); display: grid; gap: var(--space-3); grid-template-columns: minmax(0, 1fr); overflow-wrap: anywhere; }
.library-record-main > * { min-width: 0; max-width: 100%; }
.library-record-main .lit-paper-heading { margin: 0; font: 650 clamp(22px, 2.6cqi, 32px)/1.4 var(--reading-font, var(--font-ui)); }
.library-record-main .lit-paper-authors { margin: 0; color: var(--ink); line-height: 1.65; }
.library-record-meta { display: grid; grid-template-columns: minmax(65px, auto) minmax(0, 1fr); gap: 8px 14px; margin: 2px 0; font-size: var(--r2-small); line-height: 1.65; }
.library-record-meta dt { color: var(--muted); }
.library-record-meta dd { margin: 0; color: var(--ink); overflow-wrap: anywhere; }
.library-record-files { display: grid; gap: var(--space-3); justify-items: start; border-top: 1px solid var(--line); padding-top: var(--space-4); margin-top: var(--space-1); min-width: 0; }
.library-record-files :deep(.ui-pill-list) { max-width: 100%; }
.library-record-files h2, .library-record-tools h2 { font-size: var(--r2-label); font-weight: 620; color: var(--ink); margin: 0; }
.library-submission-info p { margin: 0; font-size: var(--r2-small); color: var(--ink); }
.library-record-files small { color: var(--muted); }
.library-record-tools { min-width: 0; border: 1px solid var(--line); border-radius: var(--radius-surface); background: var(--paper); color: var(--ink); overflow-wrap: anywhere; }
.library-record-collection.library-record-tools { display: grid; grid-template-columns: minmax(0, 1fr); align-items: start; gap: var(--space-3); border: 0; border-top: 1px solid var(--line); border-radius: 0; padding-top: var(--space-4); margin-top: var(--space-1); }
.library-record-collection .library-collect-actions { display: flex; gap: var(--space-2); flex-wrap: wrap; }
.library-record-collection .library-move-row { display: flex; flex-wrap: wrap; align-items: center; max-width: 620px; }
.library-record-collection :deep(.ui-select) { max-width: 100%; min-width: 0; }
.library-record-collection :deep(.ui-select-trigger) { max-width: 100%; }
.library-record-collection button { min-width: 0; white-space: normal; }
.library-tool-section { padding: var(--space-4); display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--space-3); }
.library-tool-section + .library-tool-section { border-top: 1px solid var(--line); }
.library-tool-section :deep(button:not(dialog *)) { min-width: 0; max-width: 100%; font-size: var(--r2-small); white-space: normal; }
.library-management-actions :deep(.ui-pill-list:not(dialog *)) { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-2); }
.library-management-actions :deep(.ui-pill-list > .button-danger:not(dialog *)) { grid-column: 1 / -1; }
.library-saved-link { color: var(--accent); font-size: var(--r2-small); }
.library-rail :deep(.lit-library-filter-group) { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }
.library-rail :deep(.lit-library-filter-group .ui-select), .library-rail :deep(.lit-library-filter-group .ui-select-trigger) { min-width: 0; width: 100%; }
.library-rail :deep(.lit-library-filter-group .ui-select-trigger) { padding-inline: 8px; gap: 4px; justify-content: space-between; }
@container public-library (min-width: 880px) {
  .library-record-layout.has-tools { grid-template-columns: minmax(0, 1fr) clamp(235px, 25cqi, 300px); max-width: 1240px; }
}
.library-space-mobile { display: none; }
.library-overview-button { margin: var(--space-2); }
.library-detail-body:not(.has-record) { padding: clamp(12px, 1.5vw, 20px); background: color-mix(in srgb, var(--paper) 58%, transparent); }
@media (min-width: 981px) { .library-overview-button { display: none; } }
@media (max-width: 980px) {
  .shared-library { grid-template-columns: minmax(0, 1fr); }
  .library-sidebar-resizer { display: none; }
  .shared-library[data-detail=true] .library-rail, .shared-library[data-detail=false] .library-detail { display: none; }
  .back { display: none; }
  .library-space-mobile { display: flex; }
  .lit-pane-header, .library-detail-header { min-height: 56px; padding: 6px 12px; gap: 8px; }
  .lit-pane-header { justify-content: flex-start; }
  .lit-pane-header .lit-pane-title-group {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }
  .lit-header-import-btn { margin-inline-start: auto; }
  .library-detail-back.mobile-only { display: inline-flex; }
}
@media (max-width: 680px) {
  .library-record-layout.is-edition { padding-block: 0; }
  .library-record-admin :deep(.file-more) { width: 44px; height: 44px; }
  .library-record-collection .library-collect-actions > *, .library-record-collection .library-move-row > * { flex: 1 1 auto; }
  .library-rail, .library-detail {
    border-radius: 0;
    border-inline: 0;
    border-bottom: 0;
    box-shadow: none;
  }
}
</style>
