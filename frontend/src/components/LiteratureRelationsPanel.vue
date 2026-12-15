<script setup lang="ts">
import { preferences } from '../stores/workspacePreferences'
import { computed, ref, watch } from 'vue'
import { safeLink } from '../api'
import { literatureApi } from '../api/literature'
import type { LiteratureRelationsResponse } from '../types'
import { useI18n } from '../stores/locale'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const props = defineProps<{
  itemId: string
  bibcode: string
}>()

const emit = defineEmits<{
  saved: [message: string]
  error: [message: string]
  'open-item': [itemId: string]
}>()

const { bi } = useI18n()

const kind = ref<'citations' | 'references' | 'similar'>('citations')
const sort = ref<'citation_count_desc' | 'date_desc' | 'relevance'>(preferences.litSort === '发表时间' ? 'date_desc' : preferences.litSort === '相关性' ? 'relevance' : 'citation_count_desc')
const start = ref(0)
const rows = 10
const loading = ref(false)
const savingCode = ref('')
const data = ref<LiteratureRelationsResponse | null>(null)
let reqToken = 0

const sortOptions = computed<UiSelectOption<'citation_count_desc' | 'date_desc' | 'relevance'>[]>(() => [
  { value: 'citation_count_desc', label: bi('被引数优先', 'Most cited') },
  { value: 'date_desc', label: bi('最新发表', 'Newest') },
  { value: 'relevance', label: bi('相关性', 'Relevance') },
])

async function fetchRelations(resetPage = false) {
  if (resetPage) start.value = 0
  const token = ++reqToken
  loading.value = true
  try {
    const res = await literatureApi.relations(props.itemId, {
      kind: kind.value,
      start: start.value,
      rows,
      sort: sort.value,
    })
    if (token !== reqToken) return
    data.value = res
    if (res.error_message) {
      emit('error', res.error_message)
    }
  } catch (err) {
    if (token !== reqToken) return
    emit('error', err instanceof Error ? err.message : bi('读取 ADS 引文脉络失败。', 'Failed to load ADS relations.'))
  } finally {
    if (token === reqToken) loading.value = false
  }
}

async function saveSingle(bibcode: string) {
  if (savingCode.value) return
  savingCode.value = bibcode
  try {
    const receipt = await literatureApi.saveRelations(props.itemId, {
      client_request_id: crypto.randomUUID(),
      kind: kind.value,
      bibcodes: [bibcode],
      tags: [],
    })
    const saved = receipt.items?.find(it => it.bibcode === bibcode)
    if (saved?.item_id && data.value) {
      data.value = {
        ...data.value,
        papers: (data.value.papers ?? []).map(p =>
          p.bibcode === bibcode ? { ...p, already_saved_item_id: saved.item_id } : p,
        ),
      }
      emit('saved', bi(`已收藏 ${bibcode} 到个人文献库`, `Saved ${bibcode} to library`))
    } else if (receipt.warnings?.length) {
      emit('error', receipt.warnings[0]!)
    }
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('收藏引文失败。', 'Failed to save citation.'))
  } finally {
    savingCode.value = ''
  }
}

watch(
  () => props.itemId,
  () => {
    data.value = null
    start.value = 0
    void fetchRelations(true)
  },
  { immediate: true },
)

watch([kind, sort], () => {
  void fetchRelations(true)
})
</script>

<template>
  <section class="ui-card lit-subpanel" aria-labelledby="lit-rel-heading">
    <div class="lit-subpanel-head">
      <div class="lit-subpanel-title">
        <h3 id="lit-rel-heading">{{ bi('引文脉络', 'Citation Network') }}</h3>
        <span v-if="data && !loading" class="ui-pill ui-pill-ads">
          {{ data.total_found }} {{ bi('篇', 'papers') }}
        </span>
      </div>
      <div class="lit-subpanel-controls">
        <div class="ui-segmented" role="tablist" :aria-label="bi('引文关系分类', 'Citation relation type')">
          <button
            type="button"
            role="tab"
            :aria-selected="kind === 'citations'"
            :class="{ active: kind === 'citations' }"
            @click="kind = 'citations'"
          >
            {{ bi('施引文献', 'Citations') }}
          </button>
          <button
            type="button"
            role="tab"
            :aria-selected="kind === 'references'"
            :class="{ active: kind === 'references' }"
            @click="kind = 'references'"
          >
            {{ bi('参考文献', 'References') }}
          </button>
          <button
            type="button"
            role="tab"
            :aria-selected="kind === 'similar'"
            :class="{ active: kind === 'similar' }"
            @click="kind = 'similar'"
          >
            {{ bi('相似文献', 'Similar') }}
          </button>
        </div>

        <UiSelect
          v-model="sort"
          variant="pill"
          :options="sortOptions"
          :aria-label="bi('引文排序方式', 'Citation sort')"
        />

        <a
          v-if="data?.ads_search_url && safeLink(data.ads_search_url)"
          :href="safeLink(data.ads_search_url) ?? undefined"
          target="_blank"
          rel="noopener noreferrer"
          class="lit-rel-ads-link"
        >
          ADS ↗
        </a>
      </div>
    </div>

    <div v-if="loading" class="ui-empty-inline">
      <p class="thinking-shimmer-text">{{ bi('正在查询 NASA ADS 引文关系…', 'Querying NASA ADS relations…') }}</p>
    </div>

    <div v-else-if="!data?.papers?.length" class="ui-empty-inline">
      <p>{{ data?.error_message || bi('ADS 暂未返回该维度的关联文献。', 'No related papers returned by ADS.') }}</p>
    </div>

    <ul v-else class="lit-rel-list">
      <li v-for="p in data.papers" :key="p.bibcode" class="lit-rel-item">
        <div class="lit-rel-main">
          <div class="lit-rel-meta">
            <span class="ui-pill ui-pill-ads">{{ p.year || '—' }}</span>
            <span class="ui-pill ui-pill-mono">{{ p.bibcode }}</span>
            <span v-if="p.citation_count != null" class="ui-pill ui-pill-neutral">
              {{ bi(`被引 ${p.citation_count}`, `${p.citation_count} cites`) }}
            </span>
            <span v-if="p.arxiv_id" class="ui-pill ui-pill-neutral ui-pill-mono">arXiv:{{ p.arxiv_id }}</span>
          </div>
          <a
            v-if="safeLink(p.source.url)"
            :href="safeLink(p.source.url) ?? undefined"
            target="_blank"
            rel="noopener noreferrer"
            class="lit-rel-title"
          >
            {{ p.title || p.bibcode }}
          </a>
          <strong v-else class="lit-rel-title">{{ p.title || p.bibcode }}</strong>
          <p class="lit-rel-authors">
            {{ (p.authors || []).slice(0, 4).join(', ') }}{{ (p.authors?.length || 0) > 4 ? ' et al.' : '' }}
            <template v-if="p.publication"> · {{ p.publication }}</template>
          </p>
        </div>

        <div class="lit-rel-actions">
          <button
            v-if="p.already_saved_item_id"
            type="button"
            class="lit-rel-saved-btn"
            @click="emit('open-item', p.already_saved_item_id!)"
          >
            {{ bi('已在库 · 查看', 'Saved · Open') }}
          </button>
          <button
            v-else
            type="button"
            class="button-secondary lit-rel-save-btn"
            :disabled="savingCode === p.bibcode"
            @click="saveSingle(p.bibcode)"
          >
            {{ savingCode === p.bibcode ? bi('收藏中…', 'Saving…') : bi('+ 加入文献库', '+ Save') }}
          </button>
        </div>
      </li>
    </ul>

    <div v-if="data && (start > 0 || data.has_more)" class="lit-rel-pager">
      <button
        type="button"
        class="button-secondary"
        :disabled="start <= 0 || loading"
        @click="start = Math.max(0, start - rows); fetchRelations(false)"
      >
        {{ bi('上一页', 'Prev') }}
      </button>
      <span class="small muted">{{ start + 1 }}–{{ start + (data.papers?.length || 0) }} / {{ data.total_found }}</span>
      <button
        type="button"
        class="button-secondary"
        :disabled="!data.has_more || loading || start + rows >= 100"
        @click="start += rows; fetchRelations(false)"
      >
        {{ bi('下一页', 'Next') }}
      </button>
    </div>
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
.lit-subpanel-controls {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.lit-rel-ads-link {
  font-size: 12px;
  font-weight: 500;
  color: var(--accent);
  text-decoration: none;
  padding: 4px 8px;
  border-radius: 6px;
}
.lit-rel-ads-link:hover {
  background: var(--accent-soft);
}
.lit-rel-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.lit-rel-item {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
}
.lit-rel-main {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.lit-rel-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.lit-rel-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
  text-decoration: none;
  line-height: 1.45;
}
a.lit-rel-title:hover {
  color: var(--accent);
}
.lit-rel-authors {
  margin: 0;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.45;
}
.lit-rel-actions {
  flex-shrink: 0;
}
.lit-rel-save-btn,
.lit-rel-saved-btn {
  min-height: 30px;
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 8px;
  cursor: pointer;
}
.lit-rel-saved-btn {
  border: 1px solid var(--line);
  background: var(--success-soft);
  color: var(--success);
  font-weight: 500;
}
.lit-rel-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 4px;
}
</style>
