<script setup lang="ts">
import { ref } from 'vue'
import type { CatalogDetail, CatalogQuery } from '../api/catalogs'
import { useI18n } from '../stores/locale'
import CatalogClassicPlots from './CatalogClassicPlots.vue'
import CatalogInteractivePlots from './CatalogInteractivePlots.vue'

defineProps<{ detail: CatalogDetail; selection?: CatalogQuery | null }>()
const emit = defineEmits<{ error: [unknown] }>()
const { bi } = useI18n()
const view = ref<'classic' | 'interactive'>('interactive')
const classicOpened = ref(false)

function showClassic() {
  classicOpened.value = true
  view.value = 'classic'
}
</script>

<template>
  <div class="catalog-plot-views">
    <div class="ui-segmented" :aria-label="bi('绘图工具', 'Plotting tools')">
      <button type="button" :aria-pressed="view === 'interactive'" @click="view = 'interactive'">
        {{ bi('交互绘图', 'Interactive plots') }}
      </button>
      <button type="button" :aria-pressed="view === 'classic'" @click="showClassic">
        {{ bi('基础绘图与 SVG 导出', 'Basic plots and SVG export') }}
      </button>
    </div>
    <CatalogInteractivePlots
      v-show="view === 'interactive'" :detail="detail" :selection="selection" @error="emit('error', $event)"
    />
    <CatalogClassicPlots
      v-if="classicOpened" v-show="view === 'classic'" :detail="detail" :selection="selection" @error="emit('error', $event)"
    />
  </div>
</template>

<style scoped>
.catalog-plot-views {
  display: flex;
  flex-direction: column;
  gap: 12px;
  flex: 1 1 auto;
  min-height: 0;
}
.catalog-plot-views > .ui-segmented {
  align-self: flex-start;
  flex: none;
}
</style>
