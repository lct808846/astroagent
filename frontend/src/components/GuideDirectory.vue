<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useGuides } from '../stores/guides'
import { useI18n } from '../stores/locale'
const { modules, progress, replay, load } = useGuides()
const { bi } = useI18n()
const query = ref('')
const visible = computed(() => modules.value.filter(item =>
  (item.title + ' ' + item.intro).toLowerCase().includes(query.value.trim().toLowerCase())))
onMounted(load)

function status(key: string) {
  return progress[key] === 'completed' ? bi('已读', 'Read') : progress[key] === 'skipped' ? bi('已跳过', 'Skipped') : bi('未读', 'Unread')
}

const icons: Record<string, string[]> = {
  agent: ['M12 3a7 7 0 1 0 0 14 3 3 0 0 0 3-3c0-.4-.15-.77-.4-1.05-.25-.28-.4-.65-.4-1.05A1.5 1.5 0 0 1 15.6 10.4H17a5 5 0 0 0 5-5c0-4.42-3.58-7.9-10-7.9Z', 'M8 9h.01M11.5 6h.01M14.5 6h.01M17 9h.01'],
  catalogs: ['M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z'],
  library: ['M4 5h4v14H4zM10 5h4v14h-4zM16 5h4v14h-4z', 'M6 8h10M6 11h10M6 14h6'],
  literature: ['M5 4h11a2 2 0 0 1 2 2v14l-3-2-3 2-3-2-3 2-1-1V4z', 'M8 8h7M8 11h7'],
  papers: ['M6 3h9l3 3v15H6z', 'M14 3v4h4', 'M9 12h6M9 15h6'],
  images: ['M3 5h18v14H3z', 'M5 15l4-4 3 3 4-5 3 3', 'M9 8h.01'],
  projects: ['M3 5h6v6H3zM3 13h6v6H3zM11 5h10M11 9h6M11 13h10M11 17h6'],
}
function figure(figure: string) {
  return icons[figure] ?? icons.agent!
}
</script>

<template>
  <section class="guide-directory">
    <input v-model="query" type="search" :aria-label="bi('搜索指引', 'Find a guide')" :placeholder="bi('搜索模块或功能', 'Search modules and features')" class="guide-search" />
    <div v-for="item in visible" :key="item.key" class="guide-card">
      <div class="guide-card-figure" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
          <path v-for="(d, i) in figure(item.figure)" :key="i" :d="d" />
        </svg>
      </div>
      <div class="guide-card-body">
        <div class="guide-card-head">
          <h3>{{ item.title }}</h3>
          <span class="ui-pill" :class="progress[item.key] === 'completed' ? 'ui-pill-success' : 'ui-pill-neutral'">{{ status(item.key) }}</span>
        </div>
        <p class="guide-card-intro">{{ item.intro }}</p>
        <ol class="guide-card-steps">
          <li v-for="(step, index) in item.steps" :key="index">{{ step.text }}</li>
        </ol>
        <div class="guide-card-actions">
          <button type="button" class="button-primary" @click="replay(item.key)">{{ bi('重播界面巡游', 'Replay tour') }}</button>
        </div>
      </div>
    </div>
    <p v-if="!visible.length" class="ui-empty-inline">{{ bi('没有匹配的指引', 'No matching guides') }}</p>
  </section>
</template>

<style scoped>
.guide-directory { display: grid; gap: var(--space-4); }
.guide-search { width: 100%; }
.guide-card {
  display: grid;
  grid-template-columns: 120px 1fr;
  gap: var(--space-4);
  padding: var(--space-4);
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface-card);
}
.guide-card-figure {
  display: grid;
  place-items: center;
  align-self: start;
  aspect-ratio: 1;
  border-radius: var(--radius-control);
  background: var(--surface-subtle);
  color: var(--accent);
  padding: var(--space-3);
}
.guide-card-figure svg { width: 100%; height: 100%; }
.guide-card-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
.guide-card-head h3 { margin: 0; font-size: var(--r2-title); }
.guide-card-intro { color: var(--muted); margin: var(--space-2) 0; }
.guide-card-steps { margin: 0 0 var(--space-3); padding-inline-start: var(--space-5); color: var(--muted); display: grid; gap: var(--space-1); }
.guide-card-steps li { padding: 0; }
.guide-card-actions { display: flex; justify-content: flex-end; }
@media (max-width: 640px) {
  .guide-card { grid-template-columns: 1fr; }
  .guide-card-figure { width: 72px; }
}
</style>
