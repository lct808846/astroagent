<script setup lang="ts">
import '../catalog-workspace.css'
import { ACCOUNT_SCOPE } from '../api/resourceScope'
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { catalogsApi } from '../api/catalogs'
import type { CatalogDetail, CatalogEntry, CatalogGroup, CatalogTask, CatalogWorkbenchCard } from '../api/catalogs'
import { isCatalogCopy, tablesApi } from '../api/tables'
import { useI18n } from '../stores/locale'
import type { AnalysisDataset, ChatAttachment } from '../types'
import CatalogComparison from './CatalogComparison.vue'
import CatalogManagement from './CatalogManagement.vue'
import CatalogOnlineImport from './CatalogOnlineImport.vue'
import CatalogPolicyActions from './CatalogPolicyActions.vue'
import CatalogPlots from './CatalogPlots.vue'
import CatalogQueryPane from './CatalogQueryPane.vue'
import CatalogTaskCenter from './CatalogTaskCenter.vue'
import StatusNotice from './StatusNotice.vue'
import SuccessToast from './SuccessToast.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const { bi } = useI18n()

const props = defineProps<{
  card: CatalogWorkbenchCard
  initialOpen?: boolean
  projectId?: string
  conversationId?: string
  turnAttachments?: ChatAttachment[]
}>()
const emit = defineEmits<{ copied: [{ projectId: string; conversationId: string; datasetId: string }] }>()
const titles = computed(() => ({
  directory: bi('天文星表目录', 'Catalog Directory'),
  query: props.card.statistics && props.card.statistics.kind !== 'stats' ? bi('科研绘图', 'Science Plot') : bi('天文星表查询', 'Catalog Query'),
  import: bi('导入星表', 'Import Catalog'),
  manage: bi('星表维护', 'Catalog Maintenance'),
  region: bi('跨库天区查询', 'Cross-Catalog Sky Query'),
  match: bi('星表交叉匹配', 'Catalog Cross-Match'),
}))
const open = ref(false), busy = ref(false)
const entries = ref<CatalogEntry[]>([]), groups = ref<CatalogGroup[]>([])
const detail = ref<CatalogDetail | null>(null)
const success = ref(''), error = ref('')
const importing = ref(false), published = ref(false)
const taskCenterRef = ref<InstanceType<typeof CatalogTaskCenter> | null>(null)
const cardImportTasks = ref<CatalogTask[]>([])
const importedEntries = ref<CatalogEntry[]>([])
const resolvedSpaceProjectId = ref('')
const spaceDatasets = ref<AnalysisDataset[]>([])
const selectedSourceDatasetId = ref('')
const quickImportName = ref(props.card.import_name || '')
const quickImportGroupId = ref('')
const manualUploadMode = ref(false)
const quickPublishing = ref(false)
const search = ref(props.card.search || '')
const page = ref(1), hasMore = ref(false)

const selectedSourceDataset = computed(
  () => spaceDatasets.value.find(item => item.id === selectedSourceDatasetId.value) || null,
)
const quickGroupOptions = computed<UiSelectOption<string>[]>(() => [
  { value: '', label: bi('未分类', 'Uncategorized') },
  ...groups.value.filter(g => g.name !== '公共天文数据库').map(g => ({ value: g.id, label: g.name })),
])
const spaceDatasetOptions = computed<UiSelectOption<string>[]>(() =>
  spaceDatasets.value.map(ds => ({
    value: ds.id,
    label: bi(
      `${ds.name} (${ds.row_count} 行 × ${ds.column_count} 列 · ${ds.format.toUpperCase()})`,
      `${ds.name} (${ds.row_count} rows × ${ds.column_count} cols · ${ds.format.toUpperCase()})`,
    ),
  })),
)

const preparedImportKeys = computed(() =>
  Array.from(new Set((props.card.remote_imports || []).map(item => item.key.trim()).filter(Boolean))),
)
const importStatus = computed<'idle' | 'active' | 'failed' | 'imported'>(() => {
  if (cardImportTasks.value.some(task => task.state === 'queued' || task.state === 'running')) return 'active'
  if (cardImportTasks.value.some(task => task.state === 'failed')) return 'failed'
  if (
    preparedImportKeys.value.length > 0 &&
    preparedImportKeys.value.every(key => importedEntries.value.some(entry => entry.key === key))
  ) {
    return 'imported'
  }
  return 'idle'
})

function handleError(failure: unknown) {
  error.value = failure instanceof Error ? failure.message : bi('天文数据库操作未完成。', 'Catalog operation failed.')
}

async function readDirectory() {
  const result = await catalogsApi.list({ search: search.value.trim(), asset_type: 'catalog', page: page.value })
  entries.value = result.items
  groups.value = result.groups
  hasMore.value = result.has_more
}

async function loadImportedEntries() {
  if (!preparedImportKeys.value.length) {
    importedEntries.value = []
    return
  }
  const matches = await Promise.all(
    preparedImportKeys.value.map(key =>
      catalogsApi
        .list({ search: key, asset_type: 'catalog', page: 1 })
        .then(res => res.items.find(item => item.key === key) || null)
        .catch(() => null),
    ),
  )
  importedEntries.value = matches.filter((item): item is CatalogEntry => item !== null)
}

function onImportSubmitted(task: CatalogTask) {
  if (!cardImportTasks.value.some(item => item.id === task.id)) {
    cardImportTasks.value = [task, ...cardImportTasks.value]
  }
  success.value = bi('已提交导入任务。', 'Import task submitted.')
  void taskCenterRef.value?.reload()
}

function onImportCompleted() {
  void readDirectory()
  void loadImportedEntries()
}

async function loadSpaceDatasetsForImport() {
  const pid = props.projectId || ACCOUNT_SCOPE
  resolvedSpaceProjectId.value = pid
  selectedSourceDatasetId.value = ''
  try {
    const pageData = await tablesApi.list(pid)
    const candidates = pageData.datasets || []
    const requested = candidates.find(ds => ds.id === props.card.source_dataset_id)
    spaceDatasets.value = requested && isCatalogCopy(requested)
      ? []
      : candidates.filter(ds => !isCatalogCopy(ds))
  } catch {
    spaceDatasets.value = []
    return
  }
  if (!spaceDatasets.value.length) return

  let picked: AnalysisDataset | undefined
  if (props.card.source_dataset_id) {
    picked = spaceDatasets.value.find(ds => ds.id === props.card.source_dataset_id)
  }
  if (!picked && props.turnAttachments?.length) {
    const tableAtt = [...props.turnAttachments]
      .reverse()
      .find(att => /\.(fits|fit|vot|xml|ecsv|csv|tsv)$/i.test(att.filename))
    if (tableAtt) {
      const stem = tableAtt.filename.replace(/\.[^.]+$/, '')
      picked = spaceDatasets.value.find(ds => {
        const origin = (ds.lineage?.origin || {}) as Record<string, unknown>
        return origin.filename === tableAtt.filename || ds.name === stem
      })
    }
  }
  if (!picked) {
    picked = spaceDatasets.value.find(ds => ds.source === 'upload') || spaceDatasets.value[0]
  }
  selectedSourceDatasetId.value = picked?.id || ''
  if (!quickImportName.value && picked) {
    quickImportName.value = picked.name
  }
}

async function publishSpaceDataset() {
  if (!resolvedSpaceProjectId.value || !selectedSourceDataset.value || quickPublishing.value) return
  quickPublishing.value = true
  error.value = ''
  try {
    const publishedDetail = await catalogsApi.publishFromProjectTable({
      project_id: resolvedSpaceProjectId.value,
      dataset_id: selectedSourceDatasetId.value,
      group_id: quickImportGroupId.value || null,
      name: quickImportName.value.trim() || null,
    })
    showPublished(publishedDetail)
    void readDirectory()
  } catch (failure) {
    handleError(failure)
  } finally {
    quickPublishing.value = false
  }
}

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try { await action() } catch (failure) { handleError(failure) }
  finally { busy.value = false }
}

async function reveal() {
  open.value = true
  await run(async () => {
    if (props.card.reference) {
      const { catalog_id, version } = props.card.reference
      detail.value = await catalogsApi.detail(catalog_id, version)
      if (props.card.action === 'query') return
    }
    await readDirectory()
    if (props.card.action === 'import') {
      if (props.card.remote_imports?.length) {
        await loadImportedEntries()
      } else {
        await loadSpaceDatasetsForImport()
      }
    }
  })
}

function select(entry: CatalogEntry) {
  return run(async () => { detail.value = await catalogsApi.detail(entry.id, entry.latest_version) })
}

function changePage(value: number) {
  return run(async () => { page.value = value; await readDirectory() })
}

function showPublished(value: CatalogDetail) {
  detail.value = value
  importing.value = false
  published.value = true
  success.value = bi(`已发布第 ${value.data.version} 版。`, `Published version v${value.data.version}.`)
}

function policyChanged() {
  if (!detail.value) return
  const { id } = detail.value.entry
  const { version } = detail.value.data
  void run(async () => {
    detail.value = null
    detail.value = await catalogsApi.detail(id, version)
    success.value = bi('已更新星表设置。', 'Catalog settings updated.')
  })
}

onMounted(() => { if (props.initialOpen) void reveal() })
</script>

<template>
  <section class="ui-card catalog-card chat-catalog-card" :aria-busy="busy">
    <div class="catalog-heading">
      <h2>{{ titles[card.action] }}</h2>
      <button v-if="open" type="button" @click="open = false">{{ bi('收起', 'Collapse') }}</button>
      <button v-else type="button" @click="reveal">{{ busy ? bi('正在读取…', 'Loading…') : bi('打开操作', 'Open') }}</button>
    </div>
    <template v-if="open && (!busy || detail || entries.length || Boolean(card.remote_imports?.length) || card.action === 'import')">
      <div v-if="detail" class="catalog-heading">
        <strong>{{ detail.entry.name }} · {{ bi(`第 ${detail.data.version} 版`, `v${detail.data.version}`) }}</strong>
        <RouterLink :to="{ path: `/catalogs/${detail.entry.id}`, query: { version: detail.data.version } }">{{ bi('在天文数据库打开 →', 'Open in Catalog Archive →') }}</RouterLink>
      </div>

      <CatalogPlots
        v-if="detail && card.action === 'query' && card.statistics && card.statistics.kind !== 'stats'"
        :key="`plot-${detail.entry.id}:${detail.data.version}`"
        :detail="detail"
        :selection="card.statistics.selection || card.query"
        :initial-plot="card.statistics"
        @error="handleError"
      />

      <CatalogQueryPane
        v-else-if="detail && (card.action === 'query' || card.action === 'directory' || published)"
        :key="`${detail.entry.id}:${detail.data.version}`"
        :detail="detail"
        :initial-query="published ? undefined : card.query"
        :initial-statement="published ? undefined : card.statement"
        :project-id="props.projectId"
        @error="handleError"
        @notice="success = $event"
        @copied="emit('copied', $event)"
      />

      <template v-else-if="card.action === 'query' || card.action === 'directory'">
        <form class="catalog-actions catalog-inline-form" @submit.prevent="changePage(1)">
          <label>{{ bi('搜索星表', 'Search catalogs') }}<input v-model="search" type="search" maxlength="128" /></label>
          <button type="submit" :disabled="busy">{{ bi('搜索', 'Search') }}</button>
        </form>
        <ul v-if="entries.length" class="catalog-members">
          <li v-for="entry in entries" :key="entry.id">
            <span>{{ entry.name }} · {{ entry.group_name }}</span>
            <button type="button" :disabled="busy" @click="select(entry)">{{ bi('查询此表', 'Query') }}</button>
          </li>
        </ul>
        <p v-else class="ui-empty-inline">{{ bi('没有符合条件的星表。', 'No matching catalogs.') }}</p>
        <div v-if="page > 1 || hasMore" class="catalog-actions">
          <button type="button" :disabled="busy || page <= 1" @click="changePage(page - 1)">{{ bi('上一页', 'Prev') }}</button>
          <button type="button" :disabled="busy || !hasMore" @click="changePage(page + 1)">{{ bi('下一页', 'Next') }}</button>
        </div>
      </template>

      <CatalogComparison
        v-else-if="card.action === 'region' || card.action === 'match'"
        :mode="card.action"
        :entries="entries"
        :initial-region="card.region"
        :initial-match="card.match"
        :preferred-project-id="props.projectId"
        :preferred-conversation-id="props.conversationId"
        @error="handleError"
        @notice="success = $event"
        @copied="emit('copied', $event)"
      />
      <CatalogPolicyActions
        v-else-if="card.action === 'manage' && detail && !importing"
        :detail="detail"
        :groups="groups"
        @error="handleError"
        @notice="success = $event"
        @changed="policyChanged"
        @publish="importing = true"
        @archived="detail = null; success = bi('已归档星表。', 'Catalog archived.')"
      />
      <template v-else-if="card.action === 'import' && card.remote_imports?.length">
        <CatalogOnlineImport
          :groups="groups"
          :prepared="card.remote_imports"
          :status="importStatus"
          @error="handleError"
          @submitted="onImportSubmitted"
        />
        <div v-if="importedEntries.length" class="chat-import-done">
          <span class="ui-pill ui-pill-accent">{{ bi('已入库', 'Imported') }}</span>
          <div class="chat-import-done-links">
            <RouterLink
              v-for="entry in importedEntries"
              :key="entry.id"
              :to="{ path: `/catalogs/${entry.id}`, query: { version: entry.latest_version } }"
            >
              {{ entry.name }} · v{{ entry.latest_version }} →
            </RouterLink>
          </div>
        </div>
        <CatalogTaskCenter
          ref="taskCenterRef"
          :filter-keys="preparedImportKeys"
          compact-empty
          @error="handleError"
          @notice="success = $event"
          @tasks-change="cardImportTasks = $event"
          @imported="onImportCompleted"
        />
      </template>
      <div v-else-if="card.action === 'import' && !card.reference && spaceDatasets.length && !manualUploadMode" class="catalog-form chat-quick-publish">
        <div class="chat-quick-publish-head">
          <UiSelect
            v-if="spaceDatasets.length > 1"
            v-model="selectedSourceDatasetId"
            :aria-label="bi('选择空间数据表', 'Select space table')"
            :options="spaceDatasetOptions"
            :disabled="quickPublishing"
            @update:model-value="() => { if (!props.card.import_name && selectedSourceDataset) quickImportName = selectedSourceDataset.name }"
          />
          <div v-else-if="selectedSourceDataset" class="chat-quick-publish-meta">
            <strong>{{ selectedSourceDataset.name }}</strong>
            <span>{{ bi(`${selectedSourceDataset.row_count} 行 × ${selectedSourceDataset.column_count} 列 · ${selectedSourceDataset.format.toUpperCase()}`, `${selectedSourceDataset.row_count} rows × ${selectedSourceDataset.column_count} cols · ${selectedSourceDataset.format.toUpperCase()}`) }}</span>
          </div>
        </div>
        <div class="catalog-input-row">
          <label>
            {{ bi('星表名称', 'Catalog Name') }}
            <input v-model.trim="quickImportName" maxlength="128" :placeholder="bi('例如：M45 测试样本', 'e.g. M45 test sample')" :disabled="quickPublishing" />
          </label>
          <label>
            {{ bi('目标分类', 'Target Group') }}
            <UiSelect
              v-model="quickImportGroupId"
              :aria-label="bi('选择目标分类', 'Select target group')"
              :options="quickGroupOptions"
              :disabled="quickPublishing"
            />
          </label>
        </div>
        <div class="catalog-actions">
          <button
            type="button"
            class="button-primary"
            :disabled="quickPublishing || !selectedSourceDatasetId"
            @click="publishSpaceDataset"
          >
            {{ quickPublishing ? bi('正在转存…', 'Publishing…') : bi('一键转存到天文数据库', 'Publish to Catalog Archive') }}
          </button>
          <button
            type="button"
            class="button-secondary"
            :disabled="quickPublishing"
            @click="manualUploadMode = true"
          >
            {{ bi('改为手动上传本地文件', 'Upload Local File Instead') }}
          </button>
        </div>
      </div>
      <template v-else>
        <div v-if="card.action === 'import' && !card.reference && manualUploadMode && spaceDatasets.length" class="catalog-actions">
          <button type="button" class="button-secondary" @click="manualUploadMode = false">{{ bi('返回空间表一键转存', 'Back to One-Click Space Publish') }}</button>
        </div>
        <CatalogManagement
          :groups="groups"
          :existing="card.reference ? detail : null"
          :initial-name="card.import_name"
          only-section="import"
          @error="handleError"
          @notice="success = $event"
          @changed="run(readDirectory)"
          @published="showPublished"
        />
      </template>
    </template>
    <StatusNotice v-if="error" :title="bi('天文数据库操作未完成', 'Catalog Operation Failed')" :message="error" @dismiss="error = ''" />
    <SuccessToast v-model:message="success" />
  </section>
</template>
