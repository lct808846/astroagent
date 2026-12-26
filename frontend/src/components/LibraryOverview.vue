<script setup lang="ts">
import { useI18n } from '../stores/locale'

defineProps<{
  title: string
  total: number
  loading: boolean
  rows: Array<{ id: string; title: string; description: string; badge: string }>
}>()
defineEmits<{ open: [id: string] }>()
const { bi } = useI18n()
</script>

<template>
  <section class="reading-sheet library-overview" :aria-busy="loading">
    <header>
      <h2>{{ title }}</h2>
      <strong>{{ loading ? '…' : total }}</strong>
    </header>
    <slot />
    <p v-if="loading" class="ui-empty-inline" role="status">{{ bi('正在读取…', 'Loading…') }}</p>
    <template v-else-if="!rows.length"><slot name="empty"><p class="ui-empty-inline">{{ bi('暂无匹配记录', 'No matching records') }}</p></slot></template>
    <template v-else>
      <button v-for="row in rows" :key="row.id" class="reading-entry" @click="$emit('open', row.id)">
        <span><strong>{{ row.title }}</strong><small>{{ row.description }}</small></span>
        <small>{{ row.badge }}</small>
      </button>
    </template>
  </section>
</template>

<style scoped>
.library-overview { display: grid; align-content: start; gap: var(--space-2); margin: 0 auto; flex: none; }
header, .reading-entry { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
header { padding-block: var(--space-3); }
header strong { color: var(--accent); font-size: var(--r2-title, 21px); font-variant-numeric: tabular-nums; }
.reading-entry { width: 100%; padding: var(--space-3); text-align: start; white-space: normal; border: 0; border-top: 1px solid var(--line); border-radius: var(--radius-control); background: transparent; color: var(--ink); box-shadow: none; }
.reading-entry:hover { background: var(--accent-soft); }
.reading-entry > span { min-width: 0; overflow-wrap: anywhere; display: grid; gap: var(--space-1); }
small { color: var(--muted); }
.reading-entry > small { flex-shrink: 0; }
</style>
