<script setup lang="ts">
import type { CatalogDetail, CatalogQuery, CatalogWorkbenchCard } from '../api/catalogs'
import CatalogInteractivePlots from './CatalogInteractivePlots.vue'

defineProps<{ detail: CatalogDetail; selection?: CatalogQuery | null; initialPlot?: CatalogWorkbenchCard['statistics'] }>()
const emit = defineEmits<{ error: [unknown] }>()
</script>

<template>
  <div class="catalog-plot-views">
    <CatalogInteractivePlots
      :detail="detail"
      :selection="selection"
      :initial-plot="initialPlot"
      @error="emit('error', $event)"
    />
  </div>
</template>

<style scoped>
.catalog-plot-views {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-height: 0;
}
</style>
