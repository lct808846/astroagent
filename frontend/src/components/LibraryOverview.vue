<script setup lang="ts">
import { useI18n } from '../stores/locale'

defineProps<{
  title: string
  total: number
  loading: boolean
  personal?: boolean
  rows: Array<{ id: string; title: string; description: string; badge: string }>
}>()
defineEmits<{ open: [id: string] }>()
const { bi } = useI18n()
</script>

<template>
  <section class="reading-sheet library-overview" :aria-label="title" :aria-busy="loading">
    <header v-if="!$slots.empty || loading || rows.length" class="overview-heading">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M3 4h4a7 7 0 0 1 5 2 7 7 0 0 1 5-2h4v14h-4a7 7 0 0 0-5 2 7 7 0 0 0-5-2H3ZM12 6v14" />
      </svg>
      <h2>{{ title }}</h2>
      <span v-if="!loading" class="ui-pill ui-pill-accent">
        {{ personal ? bi(total + ' 篇', total + (total === 1 ? ' paper' : ' papers')) : total }}
      </span>
    </header>
    <slot />
    <p v-if="loading" class="ui-empty-inline" role="status">{{ bi('正在读取…', 'Loading…') }}</p>
    <div v-else-if="!rows.length" class="overview-empty">
      <slot name="empty">
        <p class="ui-empty-inline">{{ bi('暂无匹配记录', 'No matching records') }}</p>
      </slot>
    </div>
    <ul v-else class="overview-list">
      <li v-for="row in rows" :key="row.id">
        <button type="button" class="reading-entry" @click="$emit('open', row.id)">
          <span class="entry-copy">
            <strong>{{ row.title }}</strong>
            <span v-if="row.description">{{ row.description }}</span>
          </span>
          <span v-if="row.badge" class="entry-badge">{{ row.badge }}</span>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
        </button>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.library-overview {
  container-type: inline-size;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  flex: none;
  margin: 0 auto;
  padding: var(--space-2);
  box-shadow: var(--shadow-card);
}

.overview-heading {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4) var(--space-4);
  border-bottom: 1px solid var(--line);
}

.overview-heading h2 {
  margin: 0;
  font-size: var(--r2-title);
  line-height: 1.4;
}

.overview-heading .ui-pill {
  flex: none;
  font-size: calc(13px * var(--font-scale, 1));
}

.overview-heading svg,
.reading-entry svg {
  flex: none;
  width: 22px;
  height: 22px;
  stroke: var(--accent);
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
  fill: none;
}

.library-overview > :deep(.ui-pill-list) {
  padding: var(--space-3) var(--space-4);
}

.library-overview > :deep(.ui-pill-list button) {
  max-width: 100%;
  overflow-wrap: anywhere;
  box-shadow: none;
  font-size: var(--r2-small);
}

.library-overview > :deep(.ui-pill-list button[aria-pressed='true']) {
  color: var(--accent);
  border-color: var(--accent);
  background: var(--accent-soft);
}

.overview-empty,
.library-overview > .ui-empty-inline {
  padding: var(--pane-padding);
}

.overview-list {
  list-style: none;
  margin: 0;
  padding: var(--space-1) 0 0;
}

.overview-list li + li {
  border-top: 1px solid var(--line);
}

.reading-entry {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  align-items: center;
  gap: var(--space-3);
  width: 100%;
  padding: var(--space-4);
  border: none;
  border-radius: var(--radius-control);
  background: transparent;
  box-shadow: none;
  text-align: start;
  color: var(--ink);
  white-space: normal;
  overflow-wrap: anywhere;
}

.reading-entry svg {
  grid-column: 3;
  width: 18px;
  height: 18px;
  stroke: var(--ink-tertiary);
}

.reading-entry:is(:hover, :focus-visible):not(:disabled) {
  background: var(--accent-soft);
  box-shadow: none;
  transform: none;
}

.reading-entry:is(:hover, :focus-visible) svg {
  stroke: var(--accent);
}

.entry-copy {
  display: grid;
  gap: var(--space-1);
  font-size: var(--r2-small);
  font-weight: 400;
  line-height: 1.55;
  color: var(--muted);
}

.entry-copy strong {
  font-size: var(--r2-body);
  font-weight: 600;
  color: var(--ink);
  line-height: 1.45;
}

.entry-badge {
  max-width: 16ch;
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-control);
  background: var(--surface-tint);
  color: var(--accent);
  font-size: calc(13px * var(--font-scale, 1));
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

@container (max-width: 540px) {
  .overview-heading, .reading-entry {
    padding: var(--space-3) var(--space-2);
    gap: var(--space-2);
  }
  .overview-heading h2 { font-size: var(--r2-body); }
  .reading-entry { grid-template-columns: minmax(0, 1fr) auto; }
  .reading-entry svg { grid-column: 2; grid-row: 1; }
  .entry-badge { grid-column: 1; justify-self: start; max-width: 100%; }
  .overview-empty { padding: var(--space-4) var(--space-2); }
}
</style>
