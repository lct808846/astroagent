<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { libraryStatus } from '../api/library'
import { useI18n } from '../stores/locale'

defineProps<{ current: 'personal' | 'public' }>()
defineEmits<{ personal: [] }>()
const { bi } = useI18n()
const publicAvailable = ref<boolean | null>(null)
onMounted(() => {
  void libraryStatus().then(status => { publicAvailable.value = status.public }).catch(() => undefined)
})
function checkAvailability(event: MouseEvent) {
  if (publicAvailable.value === false) event.preventDefault()
}
</script>

<template>
  <div class="literature-space-bar">
    <nav class="ui-segmented literature-space-nav" :aria-label="bi('文献空间', 'Literature spaces')">
      <RouterLink to="/literature" :aria-current="current === 'personal' ? 'page' : undefined" @click.exact="$emit('personal')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h10a2 2 0 0 1 2 2v14H7a2 2 0 0 1-2-2V5Zm0 13h12M9 9h5M9 12h5M17 7h2v12" /></svg>
        <span>{{ bi('个人文献库', 'Personal library') }}</span>
      </RouterLink>
      <RouterLink
to="/library" :aria-current="current === 'public' ? 'page' : undefined"
        :aria-disabled="publicAvailable === false || undefined"
        :tabindex="publicAvailable === false ? -1 : undefined" @click.capture="checkAvailability">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 9 9-5 9 5M4 10h16M5 20h14M7 11v7m5-7v7m5-7v7M3 22h18" /></svg>
        <span>{{ bi('公共图书馆', 'Public library') }}</span>
      </RouterLink>
    </nav>
  </div>
</template>

<style scoped>
.literature-space-bar {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: flex-start;
  min-width: 0;
  padding: 0 4px;
}
.literature-space-nav {
  width: max-content;
  max-width: 100%;
  min-width: 0;
}
.literature-space-nav > a {
  min-height: 32px;
  gap: 8px;
  padding: 4px 14px;
  font-size: var(--r2-label, 16px);
  font-weight: 600; /* Same intrinsic size on either an active or inactive tab. */
}
.literature-space-nav a svg {
  width: 17px;
  height: 17px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
  flex: none;
}
.literature-space-nav a[aria-disabled="true"] {
  opacity: .5;
  cursor: not-allowed;
}
@media (max-width: 680px) {
  .literature-space-bar { padding: 0; }
  .literature-space-nav { width: max-content; }
  .literature-space-nav > a { padding-inline: 8px; min-height: 36px; font-size: 13px; }
  .literature-space-nav a svg { display: none; }
}
</style>
