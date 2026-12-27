<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from '../stores/locale'

type OverviewRow = { id: string; title: string; authors?: string; publication?: string; date?: string; badge: string; description?: string }
type SortKey = 'title' | 'authors' | 'publication' | 'date' | 'badge'
const props = withDefaults(defineProps<{
  title: string
  total: number
  loading: boolean
  personal?: boolean
  rows: OverviewRow[]
  dateLabel?: string
  publicationLabel?: string
  badgeLabel?: string
  selectionMode?: boolean
  selectedIds?: string[]
}>(), { selectedIds: () => [], dateLabel: '', publicationLabel: '', badgeLabel: '' })
const emit = defineEmits<{ open: [id: string]; select: [id: string] }>()
const { bi, intlLocale } = useI18n()
const sortKey = ref<SortKey | null>(null)
const descending = ref(false)
const columns = computed<{ key: SortKey; label: string }[]>(() => [
  { key: 'title', label: bi('标题', 'Title') },
  { key: 'authors', label: bi('作者', 'Authors') },
  { key: 'publication', label: props.publicationLabel || bi('期刊 / 来源', 'Journal / Source') },
  { key: 'date', label: props.dateLabel || bi('年份', 'Year') },
  { key: 'badge', label: props.badgeLabel || bi('原文', 'Full text') },
])
const orderedRows = computed(() => {
  const key = sortKey.value
  if (!key) return props.rows
  const collator = new Intl.Collator(intlLocale.value, { numeric: true, sensitivity: 'base' })
  return [...props.rows].sort((a, b) => {
    const left = a[key] || ''
    const right = b[key] || ''
    if (!left && right) return 1
    if (left && !right) return -1
    return collator.compare(left, right) * (descending.value ? -1 : 1)
  })
})
function sortBy(key: SortKey) {
  if (sortKey.value === key) descending.value = !descending.value
  else { sortKey.value = key; descending.value = key === 'date' }
}
function activate(id: string) {
  if (props.selectionMode) emit('select', id)
  else emit('open', id)
}
</script>

<template>
  <section class="reading-sheet library-overview" :class="{ 'is-selecting': selectionMode }" :aria-label="title" :aria-busy="loading">
    <header v-if="!$slots.empty || loading || rows.length" class="overview-heading">
      <div class="overview-title">
        <h2>{{ title }}</h2>
        <span v-if="!loading" class="ui-pill ui-pill-accent">
          {{ personal ? bi(total + ' 篇', total + (total === 1 ? ' paper' : ' papers')) : total }}
        </span>
      </div>
      <span v-if="rows.length && total > rows.length" class="overview-page-hint">{{ bi('本页 ' + rows.length + ' 条 · 本页排序', rows.length + ' on this page · page sorting') }}</span>
    </header>
    <slot />
    <p v-if="loading" class="ui-empty-inline" role="status">{{ bi('正在读取…', 'Loading…') }}</p>
    <div v-else-if="!rows.length" class="overview-empty">
      <slot name="empty"><p class="ui-empty-inline">{{ bi('暂无匹配记录', 'No matching records') }}</p></slot>
    </div>
    <template v-else>
      <div class="overview-columns" :aria-label="bi('本页排序', 'Sort current page')">
        <span v-if="selectionMode" aria-hidden="true" />
        <button v-for="column in columns" :key="column.key" type="button" :class="['column-' + column.key, { active: sortKey === column.key }]" :aria-pressed="sortKey === column.key" :aria-label="bi('按' + column.label + '排序', 'Sort by ' + column.label)" @click="sortBy(column.key)">
          {{ column.label }}<span v-if="sortKey === column.key" aria-hidden="true">{{ descending ? '↓' : '↑' }}</span>
        </button>
        <span aria-hidden="true" />
      </div>
      <ul class="overview-list">
        <li v-for="row in orderedRows" :key="row.id" :class="{ 'entry-selected': selectedIds.includes(row.id) }">
          <input v-if="selectionMode" type="checkbox" class="entry-checkbox" :checked="selectedIds.includes(row.id)" :aria-label="bi('选择 ' + row.title, 'Select ' + row.title)" @change="$emit('select', row.id)" />
          <button type="button" class="reading-entry" :aria-pressed="selectionMode ? selectedIds.includes(row.id) : undefined" @click="activate(row.id)">
            <span class="entry-copy column-title">
              <strong>{{ row.title }}</strong>
              <span v-if="row.description" class="entry-description">{{ row.description }}</span>
              <span class="entry-compact-meta">{{ [row.authors, row.publication, row.date].filter(Boolean).join(' · ') }}</span>
            </span>
            <span class="entry-meta column-authors">{{ row.authors || '—' }}</span>
            <span class="entry-meta column-publication">{{ row.publication || '—' }}</span>
            <span class="entry-meta column-date">{{ row.date || '—' }}</span>
            <span class="entry-badge column-badge">{{ row.badge || '—' }}</span>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
          </button>
        </li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.library-overview {
  --library-columns: minmax(200px, 2.3fr) minmax(116px, 1fr) minmax(112px, 1fr) minmax(72px, .65fr) minmax(74px, .62fr) 16px;
  container-type: inline-size;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  flex: none;
  width: 100%;
  max-width: none;
  margin: 0;
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: var(--radius-surface);
  background: var(--paper);
  box-shadow: none;
}
.library-overview.lit-start-overview { max-width: 880px; margin-inline: auto; border: 0; background: transparent; }
.overview-heading { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: var(--space-2); padding: 14px 18px; border-bottom: 1px solid var(--line); }
.overview-title { display: flex; align-items: center; gap: 9px; min-width: 0; }
.overview-heading h2 { margin: 0; font-size: var(--r2-title); line-height: 1.3; font-weight: 650; }
.overview-heading .ui-pill { flex: none; font-size: var(--r2-small); }
.overview-page-hint { color: var(--muted); font-size: var(--r2-small); }
.overview-columns, .reading-entry { display: grid; grid-template-columns: var(--library-columns); align-items: center; gap: 12px; padding-inline: 18px; }
.overview-columns { min-height: 40px; background: var(--surface-subtle); border-bottom: 1px solid var(--line); }
.overview-columns button { display: flex; min-width: 0; justify-content: flex-start; align-items: center; gap: 4px; text-align: left; padding: 4px 0; border: 0; background: transparent; box-shadow: none; color: var(--muted); font-size: var(--r2-small); font-weight: 600; }
.overview-columns button:is(:hover, :focus-visible, .active) { color: var(--accent); transform: none; box-shadow: none; }
.overview-list { list-style: none; margin: 0; padding: 0; }
.overview-list li { min-width: 0; }
.overview-list li + li { border-top: 1px solid var(--line); }
.reading-entry { width: 100%; min-height: 58px; min-width: 0; padding-block: 10px; border: none; border-radius: 0; background: transparent; box-shadow: none; text-align: start; color: var(--ink); white-space: normal; overflow-wrap: anywhere; }
.reading-entry svg { width: 16px; height: 16px; stroke: var(--ink-tertiary); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; fill: none; }
.reading-entry:is(:hover, :focus-visible):not(:disabled), .entry-selected { background: var(--accent-soft); box-shadow: none; transform: none; }
.reading-entry:is(:hover, :focus-visible) svg { stroke: var(--accent); }
.entry-copy { display: grid; min-width: 0; gap: 3px; color: var(--muted); font-size: var(--r2-small); font-weight: 400; line-height: 1.35; }
.entry-copy strong { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; font-size: var(--r2-label); font-weight: 600; color: var(--ink); line-height: 1.45; }
.entry-description, .entry-meta { min-width: 0; overflow: hidden; text-overflow: ellipsis; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; color: var(--muted); font-size: var(--r2-small); font-weight: 400; line-height: 1.4; }
.entry-compact-meta { display: none; }
.column-date { font-variant-numeric: tabular-nums; }
.entry-badge { justify-self: start; max-width: 100%; border-radius: var(--radius-control); padding: 3px 6px; background: var(--surface-tint); color: var(--accent); font-size: var(--r2-small); font-weight: 550; line-height: 1.25; overflow-wrap: anywhere; }
.is-selecting .overview-columns { grid-template-columns: 16px var(--library-columns); }
.is-selecting .overview-list li { display: grid; grid-template-columns: 16px minmax(0, 1fr); column-gap: 12px; padding-inline-start: 18px; align-items: center; }
.is-selecting .reading-entry { padding-inline-start: 0; }
.entry-checkbox { width: 15px; height: 15px; margin: 0; accent-color: var(--accent); cursor: pointer; }
.library-overview > :deep(.ui-pill-list) { padding: var(--space-3) 18px; }
.library-overview > :deep(.ui-pill-list button) { max-width: 100%; overflow-wrap: anywhere; box-shadow: none; font-size: var(--r2-small); }
.library-overview > :deep(.ui-pill-list button[aria-pressed='true']) { color: var(--accent); border-color: var(--accent); background: var(--accent-soft); }
.overview-empty, .library-overview > .ui-empty-inline { padding: var(--pane-padding); }
@container (max-width: 780px) {
  .library-overview { --library-columns: minmax(0, 1fr) auto 16px; }
  .overview-columns, .reading-entry { grid-template-columns: minmax(0, 1fr) auto 16px; gap: 8px; padding-inline: 12px; }
  .is-selecting .overview-columns { grid-template-columns: 16px minmax(0, 1fr) auto 16px; }
  .is-selecting .overview-list li { padding-inline-start: 12px; gap: 8px; }
  .is-selecting .reading-entry { padding-inline-start: 0; }
  .column-authors, .column-publication, .column-date { display: none !important; }
  .entry-compact-meta { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .entry-badge { max-width: 12ch; }
  .overview-heading { padding: 12px; }
}
@container (max-width: 480px) {
  .overview-heading h2 { font-size: var(--r2-body); }
  .overview-empty { padding: var(--space-4) var(--space-2); }
  .reading-entry { min-height: 50px; }
}
</style>
