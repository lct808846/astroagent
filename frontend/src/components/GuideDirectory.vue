<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useGuides } from '../stores/guides'
import { useI18n } from '../stores/locale'
const { modules, progress, replay, load } = useGuides()
const { bi } = useI18n()
const query = ref('')
const visible = computed(() => {
  const term = query.value.trim().toLocaleLowerCase()
  return modules.value.filter(item => [item.title, item.intro, ...item.steps.map(step => step.text + ' ' + (step.hint || ''))]
    .join(' ').toLocaleLowerCase().includes(term))
})
const groups = computed(() => [
  { key: 'start', label: bi('开始科研', 'Getting started') },
  { key: 'data', label: bi('数据与分析', 'Data & analysis') },
  { key: 'writing', label: bi('阅读与写作', 'Reading & writing') },
].map(group => ({ ...group, items: visible.value.filter(item => item.group === group.key) })).filter(group => group.items.length))
onMounted(load)

const icons: Record<string, string[]> = {
  agent: ['M12 2v4M12 18v4M2 12h4M18 12h4', 'M12 6a6 6 0 1 0 0 12 6 6 0 0 0 0-12Z', 'm9 12 2 2 4-4'],
  canvas: ['M3 5h18v14H3zM13 5v14M6 9h4M6 12h4M6 15h3', 'm15 15 2-4 2 2'],
  catalogs: ['M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z'],
  library: ['M4 5h4v14H4zM10 5h4v14h-4zM16 5h4v14h-4z', 'M6 8h.01M12 8h.01M18 8h.01'],
  literature: ['M5 4h11a2 2 0 0 1 2 2v14l-3-2-3 2-3-2-3 2-1-1V4z', 'M8 8h7M8 11h7'],
  papers: ['M6 3h9l3 3v15H6z', 'M14 3v4h4', 'M9 12h6M9 15h6'],
  images: ['M3 5h18v14H3z', 'M5 15l4-4 3 3 4-5 3 3', 'M9 8h.01'],
  extensions: ['M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM17 13v8M13 17h8'],
  projects: ['M3 7V5h6l2 2h10v12H3z', 'M7 11h10M7 15h6'],
}
function figure(name: string) {
  return icons[name] ?? icons.agent!
}
</script>

<template>
  <section class="guide-directory">
    <label class="guide-search-wrap">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 4 4" /></svg>
      <input v-model="query" type="search" :aria-label="bi('搜索指引', 'Find a guide')" :placeholder="bi('搜索功能，例如 PDF、星表或项目', 'Search features, e.g. PDF, catalogs or projects')" class="guide-search" />
    </label>
    <section v-for="group in groups" :key="group.key" class="guide-group" :aria-label="group.label">
      <h3 class="guide-group-heading">{{ group.label }}</h3>
      <div class="guide-grid">
        <article v-for="item in group.items" :key="item.key" class="guide-card">
          <header class="guide-card-head">
            <span class="guide-card-figure" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
                <path v-for="(d, i) in figure(item.figure)" :key="i" :d="d" />
              </svg>
            </span>
            <h4>{{ item.title }}</h4>
            <span v-if="progress[item.key] === 'completed'" class="guide-completed" :title="bi('已完成导览', 'Tour completed')" :aria-label="bi('已完成导览', 'Tour completed')">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="m8 12 3 3 5-6" /></svg>
            </span>
          </header>
          <p class="guide-card-intro">{{ item.intro }}</p>
          <div class="guide-card-actions">
            <button type="button" class="button-secondary guide-start" @click="replay(item.key)">
              {{ bi('开始导览', 'Start tour') }}
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12h15m-6-6 6 6-6 6" /></svg>
            </button>
          </div>
        </article>
      </div>
    </section>
    <p v-if="!visible.length" class="ui-empty-inline">{{ bi('没有匹配的指引', 'No matching guides') }}</p>
  </section>
</template>

<style scoped>
.guide-directory { display: grid; gap: var(--space-5); container-type: inline-size; }
.guide-search-wrap { display: flex; align-items: center; gap: var(--space-2); position: relative; }
.guide-search-wrap > svg { position: absolute; inset-inline-start: 14px; width: 18px; height: 18px; color: var(--muted); pointer-events: none; }
.guide-search { width: 100%; padding-inline-start: 42px; }
.guide-group { min-width: 0; display: grid; gap: var(--space-3); }
.guide-group-heading { margin: 0; color: var(--muted); font-size: var(--r2-label); font-weight: 600; }
.guide-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-3); align-items: stretch; }
.guide-card {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-4);
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface-card);
  transition: border-color 180ms ease;
}
.guide-card:hover, .guide-card:focus-within { border-color: var(--line-strong); }
.guide-card-head { display: flex; align-items: center; gap: var(--space-3); min-width: 0; }
.guide-card-head h4 { margin: 0; font-size: var(--r2-body); line-height: 1.3; font-weight: 650; min-width: 0; }
.guide-card-figure { display: grid; place-items: center; flex: none; width: 40px; height: 40px; border-radius: var(--radius-control); background: var(--accent-soft); color: var(--accent); }
.guide-card-figure svg { width: 23px; height: 23px; }
.guide-completed { color: var(--success); display: inline-flex; margin-inline-start: auto; flex: none; }
.guide-completed svg { width: 20px; height: 20px; }
.guide-card-intro { color: var(--muted); font-size: var(--r2-label); line-height: 1.5; margin: 0; overflow-wrap: anywhere; }
.guide-card-actions { margin-top: auto; display: flex; align-items: center; justify-content: flex-end; gap: var(--space-2); flex-wrap: wrap; }
.guide-start svg { width: 15px; height: 15px; flex: none; }
.guide-start { display: inline-flex; align-items: center; gap: 7px; font-size: var(--r2-small); white-space: nowrap; min-height: 34px; padding: 6px 12px; }
@container (max-width: 800px) {
  .guide-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@container (max-width: 560px) {
  .guide-grid { grid-template-columns: minmax(0, 1fr); }
}
@media (prefers-reduced-motion: reduce) {
  .guide-card { transition: none; }
}
:global([data-motion="reduced"]) .guide-card { transition: none; }
</style>
