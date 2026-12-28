<script setup lang="ts">
import { activeDomain, isDefaultCollection } from '../domains'
import { computed, reactive, ref, watch } from 'vue'
import { bandOptions, catalogsApi } from '../api/catalogs'
import type {
  CatalogBand,
  CatalogDetail,
  CatalogGroup,
  CatalogInspectResponse,
  CatalogPolicy,
  CatalogPublish,
} from '../api/catalogs'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'
import UiDatePicker from './UiDatePicker.vue'
import UiSelect from './UiSelect.vue'

const { bi, locale } = useI18n()
const bandOptionItems = computed(() => bandOptions(locale.value))

const props = defineProps<{
  groups: CatalogGroup[]
  existing?: CatalogDetail | null
  initialName?: string | null
  initialGroupId?: string
  initialSection?: 'import' | 'project'
  onlySection?: 'project' | 'import'
  embeddedDialog?: boolean
  lockGroup?: boolean
}>()

const emit = defineEmits<{
  error: [unknown]
  notice: [string]
  changed: []
  published: [CatalogDetail]
  projectCreated: [CatalogGroup]
}>()

const groupOptions = computed(() => [
  { value: '', label: bi('未分类', 'Uncategorized') },
  ...props.groups.filter(group => !isDefaultCollection(group.name)).map(group => ({ value: group.id, label: group.name })),
])
const initialGroup = props.existing?.entry.group_id || props.initialGroupId || ''
const groupId = ref(props.groups.some(group => group.id === initialGroup && isDefaultCollection(group.name)) ? '' : initialGroup)
const groupName = ref('')

const report = ref<CatalogInspectResponse | null>(null)
const file = ref<File | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)
const draggingFile = ref(false)
const inspecting = ref(false)
const hdu = ref<number | undefined>()

const tableHduOptions = computed(() =>
  (report.value?.hdus || [])
    .filter(item => item.selectable)
    .map(item => ({ value: item.index, label: bi(`${item.name} · ${item.rows} 行`, `${item.name} · ${item.rows} rows`) })),
)
const selectedTableHdu = computed(() => (report.value?.hdus || []).find(item => item.index === hdu.value))

const fields = computed(() =>
  (selectedTableHdu.value?.columns || []).map(column => ({ value: column.name, label: column.name })),
)
const coordinateFields = computed(() => [{ value: '', label: bi('未登记', 'Unregistered') }, ...fields.value])
const frameOptions = computed(() => [
  { value: 'icrs', label: 'ICRS' },
  { value: 'fk5', label: 'FK5 (J2000)' },
  { value: 'galactic', label: bi('银道坐标', 'Galactic') },
] as const)

const seed = props.existing
const form = reactive({
  key: seed?.entry.key || '',
  name: seed?.entry.name || props.initialName || '',
  description: seed?.entry.description || '',
  tags: seed?.entry.tags.join(', ') || '',
  band: (seed?.entry.band || '') as CatalogBand,
  facility: seed?.entry.facility || '',
  target_name: seed?.entry.target_name || '',
  icrs_ra: seed?.entry.icrs_ra !== null && seed?.entry.icrs_ra !== undefined ? String(seed.entry.icrs_ra) : '',
  icrs_dec: seed?.entry.icrs_dec !== null && seed?.entry.icrs_dec !== undefined ? String(seed.entry.icrs_dec) : '',
  radius_deg: seed?.entry.radius_deg !== null && seed?.entry.radius_deg !== undefined ? String(seed.entry.radius_deg) : '',
  obs_mjd: seed?.entry.obs_mjd !== null && seed?.entry.obs_mjd !== undefined ? String(seed.entry.obs_mjd) : '',
  institution: seed?.data.institution || '',
  source_table: seed?.data.source_table || '',
  citation: seed?.data.citation || '',
  source_url: seed?.data.source_url || '',
  collected_on: '',
  coverage: seed?.data.coverage || '',
  source_id_column: seed?.data.source_id_column || '',
  longitude: seed?.data.coordinates?.longitude || '',
  latitude: seed?.data.coordinates?.latitude || '',
  frame: seed?.data.coordinates?.frame || ('icrs' as 'icrs' | 'fk5' | 'galactic'),
  epoch: seed?.data.reference_epoch || '',
})
const policy = reactive<CatalogPolicy>({
  allow_download: true,
  allow_copy: true,
  allow_model_summary: seed?.entry.policy.allow_model_summary ?? (activeDomain.key === 'astronomy'),
  allow_model_rows: seed?.entry.policy.allow_model_rows ?? (activeDomain.key === 'astronomy'),
})
const busy = ref(false)

const isAdmin = computed(() => Boolean(identityUser.value?.admin))
const isAstro = computed(() => activeDomain.key === 'astronomy')
const tableWord = computed(() => (isAstro.value ? '星表' : '数据表'))
const domainLabel = computed(() => (isAstro.value ? '天文' : activeDomain.label || activeDomain.key))
const showCollectionCreator = computed(
  () => isAdmin.value && !props.existing && props.onlySection === 'project',
)
const showImportSection = computed(
  () => props.onlySection !== 'project',
)

const fileExtBadge = computed(() => {
  const name = file.value?.name || ''
  const ext = name.split('.').pop()?.toUpperCase() || 'FILE'
  return ext.slice(0, 5)
})

const fileSizeText = computed(() => {
  if (!file.value) return ''
  const bytes = file.value.size
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KiB`
  return `${(bytes / 1024 ** 2).toFixed(2)} MiB`
})

watch(() => props.initialGroupId, value => {
  if (value !== undefined) groupId.value = value
})
watch(() => policy.allow_download, enabled => {
  if (!enabled) policy.allow_copy = false
})

watch(() => policy.allow_model_summary, enabled => {
  if (!enabled) policy.allow_model_rows = false
})

function handleSelectedFile(picked: File | null) {
  file.value = picked
  report.value = null
  if (picked) void inspect()
}

function changeFile(event: Event) {
  const input = event.target as HTMLInputElement
  handleSelectedFile(input.files?.[0] || null)
}

function dropFile(event: DragEvent) {
  draggingFile.value = false
  if (busy.value) return
  const picked = event.dataTransfer?.files?.[0] || null
  if (picked) handleSelectedFile(picked)
}

function triggerFileDialog() {
  if (busy.value) return
  fileInputRef.value?.click()
}

function inferDefaultsAfterInspect(inspected: CatalogInspectResponse) {
  hdu.value = inspected.hdus?.find(item => item.selectable)?.index ?? inspected.default_hdu_index ?? undefined

  const stem = (file.value?.name || '').replace(/\.[^.]+$/, '')
  if (!props.existing && stem) {
    if (!form.name) form.name = stem
    if (!form.key) {
      const normalized = stem.toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^[^a-z]+/, '').slice(0, 48)
      if (normalized) form.key = normalized
    }
  }
  const sug = inspected.suggested
  if (!form.target_name && sug.target_name) form.target_name = sug.target_name
  if (!form.facility && sug.facility) form.facility = sug.facility
  if (!form.band && sug.band) form.band = sug.band as CatalogBand
  if (!form.icrs_ra && sug.icrs_ra !== null && sug.icrs_ra !== undefined) form.icrs_ra = String(sug.icrs_ra)
  if (!form.icrs_dec && sug.icrs_dec !== null && sug.icrs_dec !== undefined) form.icrs_dec = String(sug.icrs_dec)
  if (!form.radius_deg && sug.radius_deg !== null && sug.radius_deg !== undefined) form.radius_deg = String(sug.radius_deg)
  if (!form.obs_mjd && sug.obs_mjd !== null && sug.obs_mjd !== undefined) form.obs_mjd = String(sug.obs_mjd)
  if (!form.collected_on) {
    if (sug.collected_on) {
      form.collected_on = sug.collected_on
    } else {
      const now = new Date()
      form.collected_on = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
    }
  }
  if (!form.institution && sug.facility) form.institution = sug.facility
  if (!form.source_table && stem) form.source_table = stem

  const columns = selectedTableHdu.value?.columns || []
  if (columns.length) {
    if (!form.source_id_column) {
      const idCol = columns.find(c => /^(source_id|objid|designation|id)$/i.test(c.name)) || columns[0]
      if (idCol) form.source_id_column = idCol.name
    }
    if (!form.longitude && !form.latitude) {
      const raCol = columns.find(c => /^(ra|raj2000|ra_icrs|ra_deg)$/i.test(c.name) && ['number', 'integer'].includes(c.kind))
      const decCol = columns.find(c => /^(dec|dej2000|dec_icrs|dec_deg)$/i.test(c.name) && ['number', 'integer'].includes(c.kind))
      if (raCol && decCol) {
        form.longitude = raCol.name
        form.latitude = decCol.name
      }
    }
  }
}

async function perform(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  try { await action() } catch (failure) { emit('error', failure) }
  finally { busy.value = false }
}

function inspect() {
  return perform(async () => {
    if (!file.value) return
    inspecting.value = true
    try {
      const inspected = await catalogsApi.inspectFile(file.value)
      report.value = inspected
      inferDefaultsAfterInspect(inspected)
    } finally {
      inspecting.value = false
    }
  })
}

function optionalNumber(raw: string): number | null {
  const trimmed = raw.trim()
  if (!trimmed) return null
  const val = Number(trimmed)
  return Number.isFinite(val) ? val : null
}

function publish() {
  return perform(async () => {
    if (!file.value || !report.value || !selectedTableHdu.value) {
      throw new Error(bi('请先选择有效星表文件并完成预检。', 'Select a valid catalog file and inspect it first.'))
    }
    if (!fields.value.some(field => field.value === form.source_id_column)) {
      throw new Error(bi('请选择有效的原表源编号列。', 'Select a valid source ID column.'))
    }
    if (Boolean(form.longitude) !== Boolean(form.latitude)) {
      throw new Error(bi('请同时登记经度和纬度列。', 'Provide both longitude and latitude columns.'))
    }
    const raVal = optionalNumber(form.icrs_ra)
    const decVal = optionalNumber(form.icrs_dec)
    if ((raVal === null) !== (decVal === null)) {
      throw new Error(bi('中心赤经和赤纬须成对填写或同时留空。', 'Center RA and Dec must both be provided or both omitted.'))
    }
    const payload: CatalogPublish = {
      group_id: groupId.value || null,
      asset_type: 'catalog',
      band: form.band,
      facility: form.facility.trim(),
      target_name: form.target_name.trim(),
      icrs_ra: raVal,
      icrs_dec: decVal,
      radius_deg: optionalNumber(form.radius_deg),
      obs_mjd: optionalNumber(form.obs_mjd),
      key: form.key,
      name: form.name,
      description: form.description,
      tags: form.tags.split(/[,，]/).map(tag => tag.trim()).filter(Boolean),
      institution: form.institution,
      source_table: form.source_table,
      citation: form.citation,
      source_url: form.source_url || null,
      collected_on: form.collected_on,
      coverage: form.coverage,
      source_id_column: form.source_id_column,
      expected_sha256: report.value.sha256,
      hdu_index: hdu.value,
      coordinates: form.longitude
        ? { longitude: form.longitude, latitude: form.latitude, frame: form.frame, reference_epoch: form.epoch || null }
        : null,
      wavelength_column: null,
      flux_column: null,
      error_column: null,
      redshift: null,
      policy: { ...policy },
    }
    emit('published', await catalogsApi.publish(file.value, payload))
  })
}

function createCollection() {
  const trimmed = groupName.value.trim()
  if (!trimmed) return
  void perform(async () => {
    const created = await catalogsApi.createGroup(trimmed)
    groupName.value = ''
    emit('changed')
    emit('projectCreated', created)
    emit('notice', bi(`已创建数据分类「${created.name}」。`, `Created group "${created.name}".`))
  })
}
</script>

<template>
  <section :class="embeddedDialog ? 'catalog-dialog-inner' : 'ui-card catalog-card'">
    <template v-if="showCollectionCreator">
      <form class="catalog-form catalog-modal-section" @submit.prevent="createCollection">
        <div class="catalog-modal-section-head">
          <h3>{{ bi('新建数据分类', 'New Catalog Group') }}</h3>
          <small>{{ bi('按巡天计划或科研方向对星表进行分类组织，所有登录用户均可查看。', 'Organize catalogs by survey or research topic. Visible to all signed-in users.') }}</small>
        </div>
        <div class="catalog-actions catalog-inline-form">
          <label>
            {{ bi('分类名称', 'Group Name') }}
            <input v-model.trim="groupName" maxlength="128" :placeholder="bi('例如：Gaia DR4 疏散星团 / 2MASS 近红外巡天', 'e.g. Gaia DR4 Open Clusters / 2MASS NIR')" required />
          </label>
          <button type="submit" class="button-primary" :disabled="busy || !groupName">{{ bi('创建分类', 'Create Group') }}</button>
        </div>
      </form>
    </template>

    <form v-else-if="showImportSection" class="catalog-form" @submit.prevent="publish">
      <div class="catalog-import-steps" :aria-label="bi('导入步骤', 'Import steps')">
        <span class="catalog-import-step" :class="{ 'is-active': !report, 'is-done': Boolean(report) }">
          <b>1</b> {{ bi('上传与预检', 'Upload & Inspect') }}
        </span>
        <span class="catalog-import-step-line" aria-hidden="true" />
        <span class="catalog-import-step" :class="{ 'is-active': Boolean(report) }">
          <b>2</b> {{ bi('分类、波段与出处', 'Group, Band & Provenance') }}
        </span>
        <span class="catalog-import-step-line" aria-hidden="true" />
        <span class="catalog-import-step" :class="{ 'is-active': Boolean(report) }">
          <b>3</b> {{ bi('坐标与发布', 'Coordinates & Publish') }}
        </span>
      </div>

      <div class="catalog-modal-section">
        <input
          ref="fileInputRef"
          class="catalog-file-hidden"
          type="file"
          accept=".csv,.ecsv,.tsv,.vot,.xml,.votable,.fits,.fit,.fts"
          :disabled="busy"
          :aria-label="bi('选择星表文件', 'Select catalog file')"
          @change="changeFile"
        />

        <div
          class="catalog-upload-surface"
          :class="{ 'is-dragging': draggingFile, 'has-file': Boolean(file) }"
          @dragenter.prevent="draggingFile = true"
          @dragover.prevent="draggingFile = true"
          @dragleave.prevent="draggingFile = false"
          @drop.prevent="dropFile"
        >
          <button
            v-if="!file"
            type="button"
            class="catalog-upload-empty"
            :disabled="busy"
            @click="triggerFileDialog"
          >
            <span class="catalog-upload-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="17 8 12 3 7 8" />
                <line x1="12" y1="3" x2="12" y2="15" />
              </svg>
            </span>
            <span class="catalog-upload-copy">
              <strong>{{ bi(`点击选择或拖入${tableWord}文件`, `Click or drop a ${isAstro ? 'catalog' : 'table'} file`) }}</strong>
              <span>{{ isAstro ? bi('选定后将自动预检字段、推断源编号与天区坐标', 'Columns, source ID, and sky coordinates will be inspected automatically') : bi('选定后将自动预检字段与推断主键编号列', 'Columns and primary ID column will be inspected automatically') }}</span>
            </span>
            <span class="ui-pill-list catalog-upload-formats">
              <span class="ui-pill ui-pill-neutral">CSV</span>
              <span class="ui-pill ui-pill-neutral">ECSV</span>
              <span class="ui-pill ui-pill-neutral">FITS</span>
              <span class="ui-pill ui-pill-neutral">VOTable</span>
              <span class="ui-pill ui-pill-neutral">TSV</span>
              <span class="ui-pill ui-pill-mono">{{ bi('≤ 25 MiB · 250,000 行', '≤ 25 MiB · 250,000 rows') }}</span>
            </span>
          </button>

          <div v-else class="catalog-upload-selected">
            <span class="catalog-upload-ext">{{ fileExtBadge }}</span>
            <div class="catalog-upload-file-info">
              <strong>{{ file.name }}</strong>
              <div class="ui-pill-list">
                <span class="ui-pill ui-pill-mono">{{ fileSizeText }}</span>
                <span v-if="inspecting" class="ui-pill ui-pill-warning">{{ bi('正在预检字段…', 'Inspecting columns…') }}</span>
                <span v-else-if="selectedTableHdu" class="ui-pill ui-pill-success">
                  {{ bi(`预检通过 · ${selectedTableHdu.rows} 行 · ${selectedTableHdu.columns?.length || 0} 列`, `Inspected · ${selectedTableHdu.rows} rows · ${selectedTableHdu.columns?.length || 0} cols`) }}
                </span>
                <span v-else-if="report" class="ui-pill ui-pill-danger">{{ bi('未检测到可用数据表', 'No valid table detected') }}</span>
              </div>
            </div>
            <div class="catalog-actions">
              <button type="button" class="button-secondary catalog-mini-btn" :disabled="busy" @click="triggerFileDialog">
                {{ bi('更换文件', 'Change File') }}
              </button>
              <button
                v-if="!report && !inspecting"
                type="button"
                class="button-primary catalog-mini-btn"
                :disabled="busy"
                @click="inspect"
              >
                {{ bi('重新预检', 'Re-inspect') }}
              </button>
            </div>
          </div>
        </div>
      </div>

      <template v-if="report">
        <div class="catalog-modal-section">
          <div class="catalog-modal-section-head">
            <h3>{{ bi('目录信息与字段预检', 'Catalog Info & Schema Inspection') }}</h3>
          </div>

          <div v-if="!existing" class="catalog-input-row">
            <label>
              {{ bi('所属分类', 'Group') }}
              <UiSelect v-model="groupId" :options="groupOptions" :aria-label="bi('所属数据分类', 'Catalog group')" :disabled="busy || lockGroup" />
            </label>
          </div>

          <label v-if="tableHduOptions.length > 1">
            {{ bi('数据表分区', 'Table Extension (HDU)') }}
            <UiSelect v-model="hdu" :options="tableHduOptions" :aria-label="bi('文件中的数据表', 'Table in file')" />
          </label>
          <p v-else-if="!tableHduOptions.length" class="ui-empty-inline">{{ bi('文件没有符合容量与字段要求的数据表。', 'File has no table matching size and column requirements.') }}</p>
          <ul v-if="report.warnings?.length" class="catalog-warnings"><li v-for="warning in report.warnings" :key="warning">{{ warning }}</li></ul>

          <details v-if="selectedTableHdu?.columns?.length" class="catalog-disclosure">
            <summary>{{ bi(`查看已识别字段（${selectedTableHdu.columns.length} 列 · ${selectedTableHdu.rows} 行）`, `Inspect Detected Columns (${selectedTableHdu.columns.length} cols · ${selectedTableHdu.rows} rows)`) }}</summary>
            <div class="catalog-disclosure-body">
              <ul class="ui-pill-list catalog-inspect-fields">
                <li v-for="column in selectedTableHdu.columns" :key="column.name" class="ui-pill ui-pill-neutral">
                  {{ column.name }} · {{ column.dtype }}<span v-if="column.unit"> · {{ column.unit }}</span>
                </li>
              </ul>
            </div>
          </details>

          <div class="catalog-input-row">
            <label>{{ bi(`${tableWord}名称`, isAstro ? 'Catalog Name' : 'Table Name') }}<input v-model.trim="form.name" maxlength="128" :placeholder="isAstro ? bi('例如：2MASS M67 近红外样本', 'e.g. 2MASS M67 NIR Sample') : bi('例如：华北冬小麦田间肥效试验', 'e.g. Field Trial Dataset')" required /></label>
            <label>{{ bi('查询名称（数据表标识）', 'Query Key (Table ID)') }}<input v-model.trim="form.key" pattern="[a-z][a-z0-9_]{0,47}" :readonly="Boolean(existing)" :placeholder="bi('小写字母、数字和下划线', 'lowercase, digits, underscores')" required /></label>
            <label>{{ bi('标签（逗号分隔）', 'Tags (comma-separated)') }}<input v-model.trim="form.tags" maxlength="480" :placeholder="isAstro ? bi('M67, 2MASS, 近红外', 'M67, 2MASS, NIR') : bi('小麦, 肥效, 田间试验', 'wheat, trial, field')" /></label>
          </div>

          <div v-if="isAstro" class="catalog-input-row">
            <label>{{ bi('波段', 'Band') }}<UiSelect v-model="form.band" :options="bandOptionItems" :aria-label="bi('波段分类', 'Band category')" /></label>
            <label>{{ bi('望远镜 / 巡天 / 仪器', 'Facility / Survey / Instrument') }}<input v-model.trim="form.facility" maxlength="128" :placeholder="bi('例如：Gaia DR4 / 2MASS', 'e.g. Gaia DR4 / 2MASS')" /></label>
            <label>{{ bi('天体目标名', 'Target Name') }}<input v-model.trim="form.target_name" maxlength="128" :placeholder="bi('例如：M67 / NGC 2682', 'e.g. M67 / NGC 2682')" /></label>
          </div>

          <label>{{ bi(`${tableWord}说明`, 'Description') }}<textarea v-model.trim="form.description" maxlength="2000" rows="2" :placeholder="isAstro ? bi('说明样本目标、波段或适用场景', 'Describe targets, bandpasses, and intended use') : bi('说明数据采集范围、试验设计或适用场景', 'Describe dataset scope, design, and intended use')" required /></label>
        </div>

        <div class="catalog-modal-section">
          <div class="catalog-modal-section-head">
            <h3>{{ bi('科学出处与覆盖范围', 'Scientific Provenance & Coverage') }}</h3>
          </div>
          <div class="catalog-input-row">
            <label>{{ bi('来源机构', 'Institution') }}<input v-model.trim="form.institution" maxlength="128" :placeholder="bi('例如：NASA/IPAC IRSA', 'e.g. NASA/IPAC IRSA')" required /></label>
            <label>{{ bi('原表标识', 'Source Table ID') }}<input v-model.trim="form.source_table" maxlength="128" :placeholder="bi('例如：fp_psc', 'e.g. fp_psc')" required /></label>
            <label>{{ bi('取得日期', 'Collected On') }}<UiDatePicker v-model="form.collected_on" required :placeholder="bi('选择取得日期', 'Select date')" :aria-label="bi('取得日期', 'Collected On')" /></label>
          </div>
          <div class="catalog-input-row">
            <label>{{ bi('引用', 'Citation') }}<input v-model.trim="form.citation" maxlength="1000" :placeholder="bi('例如：Skrutskie et al. 2006, AJ, 131, 1163', 'e.g. Skrutskie et al. 2006, AJ, 131, 1163')" required /></label>
            <label>{{ bi('来源链接（选填）', 'Source URL (optional)') }}<input v-model.trim="form.source_url" type="url" maxlength="2048" placeholder="https://..." /></label>
          </div>
          <label>{{ bi('覆盖范围与原始检索条件', 'Coverage & Query Scope') }}<textarea v-model.trim="form.coverage" maxlength="2000" rows="2" :placeholder="bi('例如：M67 中心 (132.83°, 11.82°)，半径 3 角分', 'e.g. M67 centered (132.83°, 11.82°), radius 3 arcmin')" required /></label>
        </div>

        <div class="catalog-modal-section">
          <div class="catalog-modal-section-head">
            <h3>{{ bi('源编号、坐标登记与访问策略', 'Source ID, Coordinates & Access Policy') }}</h3>
          </div>

          <div class="catalog-input-row">
            <label>{{ bi('原表源编号', 'Source ID Column') }}<UiSelect v-model="form.source_id_column" :options="fields" :aria-label="bi('原表源编号', 'Source ID column')" /></label>
            <label>{{ bi('经度列（度）', 'Longitude (deg)') }}<UiSelect v-model="form.longitude" :options="coordinateFields" :aria-label="bi('经度列', 'Longitude column')" /></label>
            <label>{{ bi('纬度列（度）', 'Latitude (deg)') }}<UiSelect v-model="form.latitude" :options="coordinateFields" :aria-label="bi('纬度列', 'Latitude column')" /></label>
          </div>
          <div v-if="form.longitude" class="catalog-input-row">
            <label>{{ bi('原表坐标系', 'Coordinate Frame') }}<UiSelect v-model="form.frame" :options="frameOptions" :aria-label="bi('原表坐标系', 'Coordinate frame')" /></label>
            <label>{{ bi('参考历元', 'Reference Epoch') }}<input v-model.trim="form.epoch" maxlength="80" :placeholder="bi('例如：J2017.5（未知可留空）', 'e.g. J2017.5 (optional)')" /></label>
          </div>

          <div v-if="!existing" class="catalog-checks">
            <label class="catalog-check-chip"><input v-model="policy.allow_download" type="checkbox" /><span>{{ bi('允许所有用户下载', 'Allow download for all users') }}</span></label>
            <label class="catalog-check-chip"><input v-model="policy.allow_copy" type="checkbox" :disabled="!policy.allow_download" /><span>{{ bi('允许送入项目对话', 'Allow send to project chats') }}</span></label>
            <label class="catalog-check-chip"><input v-model="policy.allow_model_summary" type="checkbox" /><span>{{ bi('允许 AI 助手读取说明与查询统计', 'Allow AI to read notes & query stats') }}</span></label>
            <label class="catalog-check-chip"><input v-model="policy.allow_model_rows" type="checkbox" :disabled="!policy.allow_model_summary" /><span>{{ bi('允许 AI 助手读取查询样本', 'Allow AI to inspect query rows') }}</span></label>
          </div>

          <div class="catalog-actions catalog-modal-submit">
            <button type="submit" class="button-primary" :disabled="busy || !selectedTableHdu">
              {{ busy ? bi('发布中…', 'Publishing…') : existing ? bi('发布新版本', 'Publish New Version') : bi(`发布${tableWord}到${domainLabel}数据库`, `Publish to ${isAstro ? 'Catalog' : 'Data'} Archive`) }}
            </button>
          </div>
        </div>
      </template>
    </form>
  </section>
</template>
