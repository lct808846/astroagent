<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { catalogsApi } from '../api/catalogs'
import type { CatalogPosition, CatalogSearch } from '../api/catalogs'
import { useI18n } from '../stores/locale'
import SuccessToast from './SuccessToast.vue'
import StatusNotice from './StatusNotice.vue'
import UiSelect from './UiSelect.vue'

type Col = { name: string; kind?: string; unit?: string | null; description?: string | null }
type Frame = CatalogPosition['frame']
type ComputedColumn = NonNullable<CatalogSearch['computed']>[number]
type Preset = { key: string; label: string; column: string; value: string }

const props = withDefaults(defineProps<{
  columns?: Col[] | null
  catalogId?: string | null
  version?: number | null
  showPosition?: boolean
  showComputed?: boolean
  allowSql?: boolean
  compact?: boolean
  initialSearch?: CatalogSearch | null
}>(), { columns: null, catalogId: null, version: null, showPosition: true, showComputed: true, allowSql: false, compact: false, initialSearch: null })
const emit = defineEmits<{ change: [CatalogSearch | null]; 'to-sql': [CatalogSearch | null] }>()

const FRAMES: Array<{ value: Frame; label: string; lon: string; lat: string }> = [
  { value: 'icrs', label: '赤道 ICRS', lon: '赤经 RA', lat: '赤纬 Dec' },
  { value: 'fk5', label: '赤道 FK5 (J2000)', lon: '赤经 RA', lat: '赤纬 Dec' },
  { value: 'fk4', label: '赤道 FK4 (B1950)', lon: '赤经 RA', lat: '赤纬 Dec' },
  { value: 'galactic', label: '银道坐标', lon: '银经 l', lat: '银纬 b' },
  { value: 'ecliptic', label: '黄道坐标 (J2000)', lon: '黄经 λ', lat: '黄纬 β' },
  { value: 'supergalactic', label: '超银道坐标', lon: '超银经 SGL', lat: '超银纬 SGB' },
]
const shapes = [{ value: 'cone', label: '圆锥' }, { value: 'box', label: '矩形' }] as const
const units = [
  { value: 'arcsec', label: '角秒 ″' }, { value: 'arcmin', label: '角分 ′' }, { value: 'deg', label: '度 °' },
] as const
const COMPUTED: { value: ComputedColumn; label: string }[] = [
  { value: '_r', label: '_r 到检索中心的角距（角分）' },
  { value: '_Glon', label: '_Glon 银经' },
  { value: '_Glat', label: '_Glat 银纬' },
  { value: '_ELON', label: '_ELON 黄经' },
  { value: '_ELAT', label: '_ELAT 黄纬' },
]
const PRESETS: Preset[] = [
  { key: 'poe', label: '高质量视差（parallax_over_error > 5）', column: 'parallax_over_error', value: '>5' },
  { key: 'plx', label: '视差为正（parallax > 0）', column: 'parallax', value: '>0' },
  { key: 'ruwe', label: '天测质量好（ruwe < 1.4）', column: 'ruwe', value: '<1.4' },
  { key: 'rv', label: '有视向速度', column: 'radial_velocity', value: '!NULL' },
  { key: 'xp', label: '有 BP/RP 光谱', column: 'has_xp_continuous', value: '=true' },
  { key: 'nss', label: '非单星标记（non_single_star > 0）', column: 'non_single_star', value: '>0' },
  { key: 'phq', label: '2MASS 三波段测光质量 AAA', column: 'ph_qual', value: '=AAA' },
]

const pos = reactive({
  frame: 'icrs' as Frame, name: '', lon: '', lat: '',
  shape: 'cone' as 'cone' | 'box', size: '10', width: '', height: '',
  unit: 'arcmin' as 'arcsec' | 'arcmin' | 'deg',
})
const initial = props.initialSearch
if (initial?.position) {
  const { frame, lon, lat, shape, radius_arcmin, width_arcmin, height_arcmin } = initial.position
  Object.assign(pos, {
    frame, shape, lon: String(lon), lat: String(lat), size: String(radius_arcmin ?? 10),
    width: String(width_arcmin ?? ''), height: String(height_arcmin ?? ''),
  })
}
const constraints = reactive<Record<string, string>>({ ...initial?.constraints })
const computedCols = ref<ComputedColumn[]>([...(initial?.computed ?? [])])
const filterText = ref('')
const onlyActive = ref(false)
const loaded = ref<Col[]>([])
const { bi } = useI18n()
const notice = ref('')
const success = ref('')
const resolving = ref(false)

const cols = computed<Col[]>(() => (props.columns && props.columns.length ? props.columns : loaded.value))
const frameInfo = computed(() => FRAMES.find(f => f.value === pos.frame) ?? FRAMES[0])
const equatorial = computed(() => ['icrs', 'fk5', 'fk4'].includes(pos.frame))
const presets = computed(() => PRESETS.filter(p => cols.value.some(c => c.name === p.column)))
const activeCount = computed(() => Object.values(constraints).filter(v => String(v ?? '').trim()).length)
const shownCols = computed(() => {
  const k = filterText.value.trim().toLowerCase()
  return cols.value.filter(c =>
    (!onlyActive.value || String(constraints[c.name] ?? '').trim())
    && (!k || c.name.toLowerCase().includes(k) || String(c.description ?? '').toLowerCase().includes(k)))
})

function isNum(c: Col) {
  return c.kind === 'number' || c.kind === 'integer'
}
async function loadColumns() {
  if (props.columns?.length || !props.catalogId || !props.version) return
  try {
    const res = await catalogsApi.regionColumns({ catalog_id: props.catalogId, version: props.version })
    loaded.value = res.columns
  } catch (e) {
    notice.value = bi('无法读取列信息。', 'Could not load columns. ') + (e instanceof Error ? e.message : String(e))
  }
}
watch(() => [props.catalogId, props.version, props.columns?.length ?? 0], loadColumns, { immediate: true })

function presetOn(p: Preset) {
  return String(constraints[p.column] ?? '').trim() === p.value
}
function togglePreset(p: Preset) {
  if (presetOn(p)) delete constraints[p.column]
  else constraints[p.column] = p.value
}
async function resolveName() {
  const name = pos.name.trim()
  if (!name) return
  resolving.value = true
  notice.value = ''
  try {
    const { ra_deg: ra, dec_deg: dec } = await catalogsApi.resolveTarget(name)
    if (!Number.isFinite(ra) || !Number.isFinite(dec)) throw new Error('未返回坐标')
    pos.frame = 'icrs'
    pos.lon = String(ra)
    pos.lat = String(dec)
    success.value = bi('已解析', 'Resolved') + ` ${name} · RA ${ra.toFixed(5)}° · Dec ${dec.toFixed(5)}°`
  } catch (e) {
    notice.value = bi(`无法解析 ${name}，请直接输入坐标。`, `Enter coordinates for ${name}. `) + (e instanceof Error ? e.message : String(e))
  } finally {
    resolving.value = false
  }
}
function asValue(s: string) {
  const t = s.trim()
  return t !== '' && Number.isFinite(Number(t)) ? Number(t) : t
}
function toArcmin(v: unknown) {
  const n = Number(v)
  if (v === '' || v === null || !Number.isFinite(n) || n <= 0) return null
  return pos.unit === 'arcsec' ? n / 60 : pos.unit === 'deg' ? n * 60 : n
}
function payload(): CatalogSearch | null {
  const out: CatalogSearch = {}
  if (props.showPosition && String(pos.lon).trim() && String(pos.lat).trim()) {
    const p: CatalogPosition = { frame: pos.frame, lon: asValue(String(pos.lon)), lat: asValue(String(pos.lat)), shape: pos.shape }
    if (pos.shape === 'cone') {
      p.radius_arcmin = toArcmin(pos.size)
    } else {
      const w = toArcmin(pos.width || pos.size)
      p.width_arcmin = w
      p.height_arcmin = toArcmin(pos.height) ?? w
    }
    if ((pos.shape === 'cone' && p.radius_arcmin) || (pos.shape === 'box' && p.width_arcmin)) out.position = p
  }
  const known = new Set(cols.value.map(c => c.name))
  const c: Record<string, string> = {}
  for (const [k, v] of Object.entries(constraints)) {
    const t = String(v ?? '').trim()
    if (t && (!known.size || known.has(k))) c[k] = t
  }
  if (Object.keys(c).length) out.constraints = c
  if (computedCols.value.length) out.computed = [...computedCols.value]
  return Object.keys(out).length ? out : null
}
function clearAll() {
  for (const k of Object.keys(constraints)) delete constraints[k]
  computedCols.value = []
}
watch([pos, constraints, computedCols], () => emit('change', payload()), { deep: true })
</script>

<template>
  <div class="cmp-sp" :class="{ 'is-compact': compact }">
    <section v-if="showPosition" class="cmp-sp-block">
      <h4>位置</h4>
      <div class="cmp-sp-row">
        <label class="cmp-sp-field-frame">坐标系
          <UiSelect v-model="pos.frame" :options="FRAMES" aria-label="坐标系" />
        </label>
        <label class="cmp-sp-grow">天体名
          <input v-model.trim="pos.name" placeholder="如 M45、HD 209458" @keydown.enter.prevent="resolveName" />
        </label>
        <button type="button" class="button-secondary cmp-sp-action-btn" :disabled="resolving || !pos.name" @click="resolveName">{{ resolving ? '解析中…' : '解析坐标' }}</button>
      </div>
      <div class="cmp-sp-row">
        <label class="cmp-sp-grow">{{ frameInfo.lon }}
          <input v-model.trim="pos.lon" :placeholder="equatorial ? '度，或时分秒 10 23 45.6' : '度'" />
        </label>
        <label class="cmp-sp-grow">{{ frameInfo.lat }}
          <input v-model.trim="pos.lat" :placeholder="equatorial ? '度，或度分秒 +12 34 56' : '度'" />
        </label>
      </div>
      <div class="cmp-sp-row">
        <label class="cmp-sp-field-shape">形状
          <UiSelect v-model="pos.shape" :options="shapes" aria-label="形状" />
        </label>
        <label v-if="pos.shape === 'cone'" class="cmp-sp-field-num">半径<input v-model="pos.size" type="number" min="0" step="any" /></label>
        <template v-else>
          <label class="cmp-sp-field-num">宽<input v-model="pos.width" type="number" min="0" step="any" /></label>
          <label class="cmp-sp-field-num">高<input v-model="pos.height" type="number" min="0" step="any" placeholder="同宽" /></label>
        </template>
        <label class="cmp-sp-field-unit">单位
          <UiSelect v-model="pos.unit" :options="units" aria-label="单位" />
        </label>
      </div>
      <p v-if="pos.shape === 'box'" class="cmp-rf-hint">矩形目前只支持赤道 ICRS / FK5，且不能跨越 0° 经线。</p>
    </section>
    <StatusNotice v-model:message="notice" />
    <SuccessToast v-model:message="success" />

    <section v-if="presets.length" class="cmp-sp-block">
      <h4>快捷条件</h4>
      <div class="catalog-checks">
        <label v-for="p in presets" :key="p.key" class="catalog-check-chip">
          <input type="checkbox" :checked="presetOn(p)" @change="togglePreset(p)" />
          <span>{{ p.label }}</span>
        </label>
      </div>
    </section>

    <section v-if="showComputed" class="cmp-sp-block">
      <h4>计算列</h4>
      <div class="catalog-checks">
        <label v-for="c in COMPUTED" :key="c.value" class="catalog-check-chip">
          <input v-model="computedCols" type="checkbox" :value="c.value" />
          <span>{{ c.label }}</span>
        </label>
      </div>
    </section>

    <section class="cmp-sp-block">
      <div class="cmp-sp-head">
        <h4>逐列条件</h4>
        <span class="ui-pill" :class="activeCount ? 'ui-pill-accent' : 'ui-pill-neutral'">已设 {{ activeCount }} 条</span>
      </div>
      <p class="cmp-rf-hint">
        语法：<code>&lt;18</code> 小于 · <code>&gt;=5</code> 大于等于 · <code>12..15</code> 介于 · <code>!=0</code> 不等于 ·
        <code>=A</code> 等于 · <code>*HD*</code> 包含 · <code>NULL</code> / <code>!NULL</code> 为空 / 非空 ·
        用 <code>&amp;</code> 连接多个条件，如 <code>&gt;5 &amp; &lt;10</code>
      </p>
      <div class="cmp-sp-row cmp-sp-toolbar">
        <input v-model.trim="filterText" class="cmp-sp-grow" placeholder="按列名或说明搜索" />
        <label class="catalog-check-chip"><input v-model="onlyActive" type="checkbox" /><span>只看已设条件</span></label>
        <button type="button" class="button-secondary cmp-sp-action-btn" @click="clearAll">清空条件</button>
      </div>
      <div class="cmp-sp-cols">
        <div v-if="compact" class="cmp-sp-compact-list">
          <div v-for="c in shownCols" :key="c.name" class="cmp-sp-compact-item" :title="c.description || ''">
            <div class="cmp-sp-compact-head">
              <code>{{ c.name }}</code>
              <span v-if="c.unit" class="cmp-sp-compact-unit">{{ c.unit }}</span>
            </div>
            <p v-if="c.description" class="cmp-sp-compact-desc">{{ c.description }}</p>
            <input v-model="constraints[c.name]" maxlength="256" :placeholder="isNum(c) ? '如 <18 或 12..15' : '如 =A 或 *文本*'" />
          </div>
          <p v-if="cols.length && !shownCols.length" class="ui-empty-inline">无匹配列。</p>
        </div>
        <table v-else>
          <thead><tr><th>列</th><th>单位</th><th>条件</th></tr></thead>
          <tbody>
            <tr v-for="c in shownCols" :key="c.name" :title="c.description || ''">
              <td><code>{{ c.name }}</code><div v-if="c.description" class="cmp-sp-desc">{{ c.description }}</div></td>
              <td>{{ c.unit || '—' }}</td>
              <td><input v-model="constraints[c.name]" maxlength="256" :placeholder="isNum(c) ? '如 <18 或 12..15' : '如 =A 或 *文本*'" /></td>
            </tr>
          </tbody>
        </table>
        <p v-if="!cols.length" class="ui-empty-inline">暂无列信息。</p>
      </div>
    </section>

    <div v-if="allowSql" class="cmp-sp-row">
      <button type="button" class="button-secondary cmp-sp-action-btn" @click="emit('to-sql', payload())">按以上条件生成 SQL</button>
    </div>
  </div>
</template>
