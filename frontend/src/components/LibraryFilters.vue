<script setup lang="ts">
import { type Filters, useBookLabels } from '../api/library'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

defineProps<{ disabled?: boolean; compact?: boolean }>()
const filters = defineModel<Filters>({ required: true })
const { bi } = useI18n()
const { subjects, kinds, options } = useBookLabels()
const formats = (['pdf', 'epub', 'docx', 'txt', 'md', 'tex', 'html'] as const).map(value => ({ value, label: value.toUpperCase() }))
</script>

<template>
  <div class="ui-pill-list lit-library-filter-group">
    <UiSelect v-model="filters.subject" variant="pill" :disabled="disabled" :aria-label="bi('学科', 'Subject')" :options="options(subjects, compact ? bi('学科', 'Subject') : bi('全部学科', 'Subjects'))" />
    <UiSelect v-model="filters.kind" variant="pill" :disabled="disabled" :aria-label="bi('文献类型', 'Type')" :options="options(kinds, compact ? bi('类型', 'Type') : bi('全部类型', 'Types'))" />
    <UiSelect v-model="filters.fmt" variant="pill" :disabled="disabled" :aria-label="bi('文件格式', 'Format')" :options="[{ value: '' as const, label: compact ? bi('格式', 'Format') : bi('全部格式', 'Formats') }, ...formats]" />
  </div>
</template>
