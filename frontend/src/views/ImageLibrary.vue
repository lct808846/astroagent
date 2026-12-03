<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import WorkspaceHeader from '../components/WorkspaceHeader.vue'
import { catalogsApi } from '../api/catalogs'
import {
  FACET_GROUPS, defaultQuery, downloadImage, getImage, imageFacets, previewUrl, searchImages, thumbUrl,
  cutoutUrl, cutoutParams, defaultCutout, downloadCutout, type CutoutQuery,
  type ImageDetail, type ImageFacets, type ImageItem, type ImagePage, type ImageQuery,
} from '../api/images'

const query = reactive<ImageQuery>(defaultQuery())
const result = ref<ImagePage | null>(null)
const facets = ref<ImageFacets | null>(null)
const loading = ref(false)
const error = ref('')
const detail = ref<ImageDetail | null>(null)
const detailLoading = ref(false)

const cut = ref<CutoutQuery>(defaultCutout())
const cutPreview = ref('')
const cutError = ref('')
const cutBusy = ref(false)

function resetCutout(d: ImageDetail | null) {
  if (cutPreview.value) URL.revokeObjectURL(cutPreview.value)
  cutPreview.value = ''
  cutError.value = ''
  const c = defaultCutout()
  if (d) {
    if (d.s_ra != null) c.ra = String(Number(d.s_ra.toFixed(6)))
    if (d.s_dec != null) c.dec = String(Number(d.s_dec.toFixed(6)))
    if (d.s_fov != null && d.s_fov > 0) c.fov_deg = String(Number((d.s_fov / 4).toFixed(4)))
    if (d.s_xel1 && d.s_xel2) {
      c.x_min = String(Math.round(d.s_xel1 * 0.25))
      c.y_min = String(Math.round(d.s_xel2 * 0.25))
      c.x_max = String(Math.round(d.s_xel1 * 0.75))
      c.y_max = String(Math.round(d.s_xel2 * 0.75))
    }
    if (d.s_ra == null || d.s_dec == null) c.mode = 'pixel'
  }
  cut.value = c
}

async function previewCutout() {
  if (!detail.value) return
  cutError.value = ''
  cutBusy.value = true
  try {
    const res = await fetch(cutoutUrl(detail.value.id, cut.value, 'png'), { credentials: 'include' })
    if (!res.ok) {
      let msg = `裁切失败（${res.status}）。`
      try {
        msg = (await res.json())?.error?.message || msg
      } catch { /* 非 JSON 响应，保留默认提示 */ }
      throw new Error(msg)
    }
    if (cutPreview.value) URL.revokeObjectURL(cutPreview.value)
    cutPreview.value = URL.createObjectURL(await res.blob())
  } catch (e) {
    if (cutPreview.value) URL.revokeObjectURL(cutPreview.value)
    cutPreview.value = ''
    cutError.value = e instanceof Error ? e.message : String(e)
  } finally {
    cutBusy.value = false
  }
}

async function saveCutout() {
  if (!detail.value) return
  cutError.value = ''
  cutBusy.value = true
  try {
    const base = detail.value.filename.replace(/\.fits?$/i, '')
    await downloadCutout(detail.value.id, cut.value, `${base}_cutout.fits`)
  } catch (e) {
    cutError.value = e instanceof Error ? e.message : String(e)
  } finally {
    cutBusy.value = false
  }
}
const resolving = ref(false)
let seq = 0

const hasPosition = computed(() => Boolean(query.ra.trim() || query.dec.trim()))

const visibleGroups = computed(() =>
  FACET_GROUPS.map((g) => {
    const values: { value: string; count: number | null }[] = (facets.value?.facets[g.key] ?? [])
      .map((f) => ({ value: String(f.value), count: f.count }))
    for (const s of query.filters[g.param] ?? []) {
      if (!values.some((v) => v.value === s)) values.push({ value: s, count: null })
    }
    return { ...g, values }
  }).filter((g) => g.values.length > 0),
)

async function load() {
  const mine = ++seq
  loading.value = true
  error.value = ''
  try {
    const [p, f] = await Promise.all([searchImages(query), imageFacets(query)])
    if (mine !== seq) return
    result.value = p
    facets.value = f
  } catch (e) {
    if (mine !== seq) return
    error.value = e instanceof Error ? e.message : '检索失败。'
  } finally {
    if (mine === seq) loading.value = false
  }
}

async function resolveTargetCoords() {
  const name = query.target_name.trim()
  if (!name) { error.value = '请先填写目标名称。'; return }
  resolving.value = true
  error.value = ''
  try {
    const res = await catalogsApi.resolveTarget(name)
    query.ra = String(res.ra_deg)
    query.dec = String(res.dec_deg)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '解析目标名称失败。'
  } finally {
    resolving.value = false
  }
}

function search() { query.page = 1; void load() }
function go(delta: number) { query.page += delta; void load() }
function reset() { Object.assign(query, defaultQuery()); void load() }

function isOn(param: string, value: string) { return (query.filters[param] ?? []).includes(value) }
function toggle(param: string, value: string) {
  const cur = query.filters[param] ?? []
  const next = cur.includes(value) ? cur.filter((v) => v !== value) : [...cur, value]
  if (next.length) query.filters[param] = next
  else delete query.filters[param]
  search()
}

async function openDetail(item: ImageItem) {
  detail.value = null
  detailLoading.value = true
  try {
    detail.value = await getImage(item.id)
    resetCutout(detail.value)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '读取详情失败。'
  } finally {
    detailLoading.value = false
  }
}
function closeDetail() { detail.value = null; detailLoading.value = false; resetCutout(null) }

async function download(item: { id: string; filename: string }) {
  try {
    await downloadImage(item.id, item.filename)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '下载失败。'
  }
}

const num = (n: number | null | undefined, d = 3) => (n == null ? '—' : n.toFixed(d))
const date = (s: string | null) => (s ? s.slice(0, 19).replace('T', ' ') : '—')
const rights = (r: string) => (r === 'public' ? '公开' : r === 'proprietary' ? '保护期' : r)
function size(b: number) {
  if (b >= 1024 ** 3) return `${(b / 1024 ** 3).toFixed(2)} GB`
  if (b >= 1024 ** 2) return `${(b / 1024 ** 2).toFixed(1)} MB`
  return `${Math.max(1, Math.round(b / 1024))} KB`
}
const cell = (v: unknown) => (typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v))
const denied = (i: ImageItem) =>
  i.release_date ? `数据保护期至 ${date(i.release_date).slice(0, 10)}，期间不可下载` : '该图像已禁止下载'

onMounted(load)
</script>

<template>
  <div class="image-library">
    <WorkspaceHeader title="图像库" />
    <div class="image-body">
      <aside class="image-filters">
        <form @submit.prevent="search">
          <label class="field-label" for="img-q">关键词</label>
          <input id="img-q" v-model.trim="query.q" maxlength="120" />
          <label class="field-label" for="img-target">目标名称</label>
          <div class="image-target-row">
            <input id="img-target" v-model.trim="query.target_name" maxlength="120" placeholder="例如 NGC 752" />
            <button type="button" class="button-secondary" :disabled="resolving" @click="resolveTargetCoords">
              {{ resolving ? '解析中…' : '解析坐标' }}
            </button>
          </div>
          <div class="image-pos">
            <div><label class="field-label" for="img-ra">赤经 °</label><input id="img-ra" v-model.trim="query.ra" inputmode="decimal" /></div>
            <div><label class="field-label" for="img-dec">赤纬 °</label><input id="img-dec" v-model.trim="query.dec" inputmode="decimal" /></div>
            <div><label class="field-label" for="img-rad">半径 °</label><input id="img-rad" v-model.trim="query.radius" inputmode="decimal" /></div>
            <div>
              <label class="field-label" for="img-match">匹配</label>
              <select id="img-match" v-model="query.match">
                <option value="overlaps">相交</option>
                <option value="center">中心在内</option>
                <option value="covers">完全覆盖</option>
              </select>
            </div>
          </div>
          <div class="image-pos">
            <div>
              <label class="field-label" for="img-sort">排序</label>
              <select id="img-sort" v-model="query.sort">
                <option value="">默认</option>
                <option value="distance" :disabled="!hasPosition">距离</option>
                <option value="obs_date">观测时间</option>
                <option value="target_name">目标名称</option>
                <option value="t_exptime">曝光时间</option>
                <option value="file_size">文件大小</option>
                <option value="created">入库时间</option>
              </select>
            </div>
            <div>
              <label class="field-label" for="img-order">方向</label>
              <select id="img-order" v-model="query.order">
                <option value="desc">降序</option>
                <option value="asc">升序</option>
              </select>
            </div>
          </div>
          <label class="image-check"><input v-model="query.downloadable_only" type="checkbox" /><span>仅看可下载</span></label>
          <div class="image-actions">
            <button type="submit" class="button-primary">检索</button>
            <button type="button" class="button-secondary" @click="reset">重置</button>
          </div>
        </form>
        <section v-for="g in visibleGroups" :key="g.key" class="image-facet">
          <h3>{{ g.label }}</h3>
          <label v-for="v in g.values" :key="v.value" class="image-check">
            <input type="checkbox" :checked="isOn(g.param, v.value)" @change="toggle(g.param, v.value)" />
            <span>{{ v.value }}</span><small v-if="v.count !== null">{{ v.count }}</small>
          </label>
        </section>
      </aside>

      <main class="image-results">
        <div class="image-summary">
          <h1>图像库</h1>
          <span v-if="result">共 {{ result.total }} 张<template v-if="result.truncated">（结果已截断，请缩小条件）</template></span>
          <span v-if="loading" class="muted">加载中…</span>
        </div>
        <div v-if="error" class="notice danger" role="alert">
          {{ error }} <button type="button" class="button-secondary" @click="error = ''">知道了</button>
        </div>
        <p v-if="result && !result.items.length && !loading" class="muted">没有符合条件的图像。</p>
        <div class="image-grid">
          <article v-for="item in result?.items ?? []" :key="item.id" class="image-card">
            <button type="button" class="image-thumb" :aria-label="`查看 ${item.filename} 的详情`" @click="openDetail(item)">
              <img v-if="item.has_thumb" :src="thumbUrl(item.id)" :alt="item.target_name || item.filename" loading="lazy" />
              <span v-else>无预览</span>
            </button>
            <div class="image-meta">
              <b>{{ item.target_name || item.filename }}</b>
              <small>{{ item.facility_name }} · {{ item.instrument_name }}</small>
              <small>{{ item.em_filter || item.em_band || '—' }} · {{ num(item.t_exptime, 0) }} s · {{ date(item.obs_date).slice(0, 10) }}</small>
              <small v-if="item.distance_deg != null">距离 {{ num(item.distance_deg, 4) }}°</small>
              <div class="image-row">
                <span class="tag">{{ rights(item.data_rights) }}</span>
                <button type="button" :disabled="!item.can_download" :title="item.can_download ? '' : denied(item)" @click="download(item)">下载</button>
              </div>
            </div>
          </article>
        </div>
        <div v-if="result && result.pages > 1" class="pagination">
          <button type="button" :disabled="loading || query.page <= 1" @click="go(-1)">上一页</button>
          <span>第 {{ result.page }} / {{ result.pages }} 页</span>
          <button type="button" :disabled="loading || query.page >= result.pages" @click="go(1)">下一页</button>
        </div>
      </main>
    </div>

    <aside v-if="detail || detailLoading" class="image-detail" aria-label="图像详情">
      <div class="image-detail-head">
        <h2>{{ detail?.target_name || detail?.filename || '加载中…' }}</h2>
        <button type="button" @click="closeDetail">关闭</button>
      </div>
      <template v-if="detail">
        <img v-if="detail.has_preview" class="image-preview" :src="previewUrl(detail.id)" :alt="detail.target_name || detail.filename" />
        <div class="image-actions">
          <button type="button" class="button-primary" :disabled="!detail.can_download" @click="download(detail)">下载 FITS（{{ size(detail.file_size) }}）</button>
        </div>
        <p v-if="!detail.can_download" class="muted">{{ denied(detail) }}</p>
          <section v-if="detail.can_download" class="cutout-panel">
            <h3>图像裁切</h3>
            <div class="cutout-modes">
              <label><input v-model="cut.mode" type="radio" value="sky" :disabled="detail.s_ra == null" /> 按天球坐标</label>
              <label><input v-model="cut.mode" type="radio" value="pixel" /> 按像素范围</label>
            </div>
            <div v-if="cut.mode === 'sky'" class="cutout-fields">
              <label>赤经 <input v-model="cut.ra" inputmode="decimal" placeholder="度" /></label>
              <label>赤纬 <input v-model="cut.dec" inputmode="decimal" placeholder="度" /></label>
              <label>视场 <input v-model="cut.fov_deg" inputmode="decimal" placeholder="度" /></label>
            </div>
            <div v-else class="cutout-fields">
              <label>起始 X <input v-model="cut.x_min" inputmode="numeric" /></label>
              <label>起始 Y <input v-model="cut.y_min" inputmode="numeric" /></label>
              <label>结束 X <input v-model="cut.x_max" inputmode="numeric" /></label>
              <label>结束 Y <input v-model="cut.y_max" inputmode="numeric" /></label>
            </div>
            <p v-if="cut.mode === 'pixel' && detail.s_xel1 && detail.s_xel2" class="muted">
              图像尺寸 {{ detail.s_xel1 }} × {{ detail.s_xel2 }} px
            </p>
            <div class="cutout-actions">
              <button type="button" :disabled="cutBusy" @click="previewCutout">预览</button>
              <button type="button" class="button-primary" :disabled="cutBusy" @click="saveCutout">下载 FITS</button>
            </div>
            <p v-if="cutError" class="cutout-error" role="alert">{{ cutError }}</p>
            <img v-if="cutPreview" class="cutout-preview" :src="cutPreview" alt="裁切预览" />
          </section>
        <dl>
          <dt>文件</dt><dd>{{ detail.filename }}</dd>
          <dt>图像集 / 观测号</dt><dd>{{ detail.obs_collection }} / {{ detail.obs_id }}</dd>
          <dt>设施 / 仪器</dt><dd>{{ detail.facility_name }} / {{ detail.instrument_name }}</dd>
          <dt>中心坐标</dt><dd>RA {{ num(detail.s_ra, 5) }}°，Dec {{ num(detail.s_dec, 5) }}°</dd>
          <dt>视场</dt><dd>{{ num(detail.s_fov, 4) }}°（{{ detail.s_xel1 }} × {{ detail.s_xel2 }} px，{{ num(detail.s_pixel_scale, 2) }}″/px）</dd>
          <dt>波段 / 滤光片</dt><dd>{{ detail.em_band || '—' }} / {{ detail.em_filter || '—' }}</dd>
          <dt>曝光</dt><dd>{{ num(detail.t_exptime, 1) }} s</dd>
          <dt>观测时间</dt><dd>{{ date(detail.obs_date) }}</dd>
          <dt>大气</dt><dd>airmass {{ num(detail.airmass, 3) }}，seeing {{ num(detail.seeing, 2) }}″</dd>
          <dt>校准级别</dt><dd>{{ detail.calib_level ?? '—' }}</dd>
          <dt>数据权限</dt><dd>{{ rights(detail.data_rights) }}<template v-if="detail.release_date">，公开日期 {{ date(detail.release_date).slice(0, 10) }}</template></dd>
          <dt>SHA-256</dt><dd class="mono">{{ detail.sha256 }}</dd>
          <dt>足迹角点</dt>
          <dd><div v-for="(c, i) in detail.corners" :key="i" class="mono">{{ num(c[0], 5) }}, {{ num(c[1], 5) }}</div></dd>
        </dl>
        <details>
          <summary>FITS 头（{{ Object.keys(detail.fits_header).length }} 项）</summary>
          <table><tbody>
            <tr v-for="[k, v] in Object.entries(detail.fits_header)" :key="k"><th>{{ k }}</th><td>{{ cell(v) }}</td></tr>
          </tbody></table>
        </details>
      </template>
    </aside>
  </div>
</template>

<style scoped>
.cutout-panel { margin-top: 1rem; padding-top: 0.75rem; border-top: 1px solid var(--border, #333); }
.cutout-panel h3 { margin: 0 0 0.5rem; font-size: 0.95rem; }
.cutout-modes { display: flex; gap: 1rem; margin-bottom: 0.5rem; font-size: 0.85rem; }
.cutout-fields { display: grid; grid-template-columns: 1fr 1fr; gap: 0.4rem; }
.cutout-fields label { display: flex; align-items: center; gap: 0.3rem; font-size: 0.8rem; }
.cutout-fields input { width: 100%; min-width: 0; }
.cutout-actions { display: flex; gap: 0.5rem; margin-top: 0.6rem; }
.cutout-error { color: var(--danger, #e66); font-size: 0.82rem; margin: 0.5rem 0 0; }
.cutout-preview { display: block; width: 100%; margin-top: 0.6rem; border: 1px solid var(--border, #333); }
</style>
