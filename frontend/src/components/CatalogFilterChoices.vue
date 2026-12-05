<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

const props = defineProps<{ values: string[]; label: string; limit?: number; hidePicked?: boolean }>()
const picked = defineModel<string[]>({ required: true })
const { bi } = useI18n()
const choices = computed(() => props.values.filter(value => !picked.value.includes(value))
  .map(value => ({ value, label: value })))
const triggerLabel = computed(() =>
  picked.value.length ? `${props.label} (${picked.value.length})` : props.label,
)
</script>

<template>
  <div class="catalog-filter-choices">
    <UiSelect
      model-value="" :options="choices" :aria-label="label" :placeholder="triggerLabel" variant="compact"
      :disabled="!choices.length || (limit !== undefined && picked.length >= limit)"
      @update:model-value="value => picked = [...picked, value]"
    />
    <div v-if="!hidePicked && picked.length" class="catalog-filter-picked">
      <button
        v-for="value in picked" :key="value" type="button" class="ui-pill ui-pill-accent catalog-filter-chip"
        :aria-label="bi(`移除 ${value}`, `Remove ${value}`)"
        @click="picked = picked.filter(item => item !== value)"
      >
        <span>{{ value }}</span><span class="catalog-filter-chip-x" aria-hidden="true">×</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.catalog-filter-choices { display: grid; justify-items: start; gap: 6px; }
.catalog-filter-picked { display: flex; flex-wrap: wrap; gap: 6px; }
</style>
