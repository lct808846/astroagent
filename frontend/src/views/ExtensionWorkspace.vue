<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from '../stores/locale'

const { bi } = useI18n()
const selected = ref(-1)
const modules = computed(() => [
  { name: bi('低空数据', 'Low-altitude data'), path: 'M3 4h5v5H3zM16 4h5v5h-5zM3 15h5v5H3zM16 15h5v5h-5zM8 9l8 6m0-6-8 6' },
  { name: bi('生态数据', 'Ecological data'), path: 'M4 20 16 8M6 18C1 5 12 6 20 3c0 11-3 18-14 15Z' },
  { name: bi('医学数据库', 'Medical database'), path: 'M9 3h6v6h6v6h-6v6H9v-6H3V9h6z' },
])
</script>

<template>
  <main class="extensions">
    <template v-if="selected === -1">
      <h1>{{ bi('扩展数据库', 'Extensions') }}</h1>
      <div>
        <button v-for="(item, index) in modules" :key="item.path" class="ui-card" @click="selected = index">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="item.path" /></svg>
          {{ item.name }}
        </button>
      </div>
    </template>
    <template v-else>
      <h1>{{ modules[selected]?.name }}</h1>
      <p role="status">{{ bi('暂未开放，敬请期待……', 'Coming soon…') }}</p>
      <button @click="selected = -1">{{ bi('返回', 'Back') }}</button>
    </template>
  </main>
</template>

<style scoped>
.extensions { margin: auto; width: min(100%, 960px); max-height: 100%; overflow: auto; padding: var(--pane-padding); text-align: center; }
.extensions div { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 225px), 1fr)); gap: var(--space-4); margin-top: var(--space-5); }
.extensions .ui-card { display: grid; justify-items: center; align-content: center; gap: var(--space-4); min-height: 188px; border-radius: var(--radius-surface); font-size: var(--r2-title, 21px); }
svg { height: 44px; width: 44px; fill: none; stroke: var(--accent); stroke-width: 1.3; stroke-linejoin: round; }
</style>
