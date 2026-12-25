<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useGuides } from '../stores/guides'
import { useI18n } from '../stores/locale'
const { modules, progress, open, load } = useGuides()
const { bi } = useI18n()
const query = ref('')
const visible = computed(() => modules.value.filter(item =>
  (item.title + ' ' + item.intro).toLowerCase().includes(query.value.trim().toLowerCase())))
onMounted(load)
</script>

<template>
  <section class="settings-group">
    <input v-model="query" type="search" :aria-label="bi('搜索指引', 'Find a guide')" :placeholder="bi('搜索模块或功能', 'Search modules and features')" />
    <div v-for="item in visible" :key="item.key" class="settings-group-head settings-group-head-compact">
      <h3>{{ item.title }}</h3>
      <div class="ui-pill-list">
        <span class="ui-pill">{{ progress[item.key] === 'completed' ? bi('已读', 'Read') : progress[item.key] === 'skipped' ? bi('已跳过', 'Skipped') : bi('未读', 'Unread') }}</span>
        <button type="button" @click="open(item.key)">{{ bi('查看指引', 'View guide') }}</button>
      </div>
    </div>
    <p v-if="!visible.length" class="ui-empty-inline">{{ bi('没有匹配的指引', 'No matching guides') }}</p>
  </section>
</template>

<style scoped>
input { width: 100% }
.settings-group-head { border-bottom: 1px solid var(--line); padding-block: var(--space-3); margin: 0; flex-wrap: wrap }
</style>
