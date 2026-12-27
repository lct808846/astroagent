<script setup lang="ts">
import { computed } from 'vue'
const props = defineProps<{ icon?: string | null }>()
const known = new Set(['deepseek', 'qwen', 'openai', 'claude', 'gemini', 'grok', 'kimi', 'zhipu', 'minimax', 'doubao', 'mistral', 'meta', 'gemma', 'wenxin', 'hunyuan', 'yi', 'cohere', 'perplexity', 'stepfun', 'baichuan'])
const name = computed(() => props.icon && known.has(props.icon) ? props.icon : 'generic')
const source = computed(() => '/model-icons/' + name.value + '.svg')
const mono = computed(() => name.value === 'openai' || name.value === 'grok')
</script>

<template>
  <span class="model-brand-icon" :data-model-icon="name" aria-hidden="true">
    <svg v-if="name === 'generic'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
      <rect x="5" y="5" width="14" height="14" rx="4" /><path d="M12 2v3m0 14v3M2 12h3m14 0h3M9 12h6m-3-3v6" />
    </svg>
    <span v-else-if="mono" class="model-brand-monochrome" :style="{ maskImage: 'url(' + source + ')' }" />
    <img v-else :src="source" alt="" width="18" height="18" draggable="false" />
  </span>
</template>

<style scoped>
.model-brand-icon { display: inline-grid; flex: 0 0 16px; width: 16px; height: 16px; place-items: center; vertical-align: middle; }
.model-brand-icon > img, .model-brand-icon > svg, .model-brand-monochrome { display: block; width: 100%; height: 100%; object-fit: contain; }
.model-brand-monochrome { background: currentColor; mask-size: contain; mask-repeat: no-repeat; mask-position: center; }
</style>
