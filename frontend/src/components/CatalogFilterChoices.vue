<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

const props = defineProps<{ values: string[]; label: string; limit?: number }>()
const picked = defineModel<string[]>({ required: true })
const { bi } = useI18n()
const choices = computed(() => props.values.filter(value => !picked.value.includes(value))
  .map(value => ({ value, label: value })))
</script>

<template>
  <div class="catalog-filter-choices">
    <UiSelect
      model-value="" :options="choices" :aria-label="label" :placeholder="label" variant="compact"
      :disabled="!choices.length || (limit !== undefined && picked.length >= limit)"
      @update:model-value="value => picked = [...picked, value]"
    />
    <div v-if="picked.length" class="catalog-filter-picked">
      <button
        v-for="value in picked" :key="value" type="button" class="ui-pill ui-pill-neutral"
        :aria-label="bi(`移除 ${value}`, `Remove ${value}`)"
        @click="picked = picked.filter(item => item !== value)"
      >
        {{ value }} <span aria-hidden="true">×</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.catalog-filter-choices { display: grid; gap: 6px; }
.catalog-filter-picked { display: flex; flex-wrap: wrap; gap: 4px; }
</style>
