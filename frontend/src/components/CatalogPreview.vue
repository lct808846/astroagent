<script setup lang="ts">
import type { CatalogColumn } from '../api/catalogs'
import { useI18n } from '../stores/locale'

const { bi } = useI18n()

import { computed } from 'vue'
import { displayColumn } from '../utils/scientificDisplay'
const display = computed(() => props.columns.map(col => displayColumn(col)))
const props = defineProps<{ columns: CatalogColumn[]; rows: (string | null)[][]; label: string }>()
</script>

<template>
  <p v-if="!rows.length" class="ui-empty-inline">{{ bi('当前条件下没有记录。', 'No records match current filters.') }}</p>
  <div v-else class="catalog-table-wrap" tabindex="0" :aria-label="label">
    <table class="catalog-data-table catalog-preview-table">
      <thead>
<tr>
<th v-for="(column, index) in columns" :key="column.name" scope="col">
        {{ column.name }} <small v-if="column.unit">{{ display[index]?.label }}</small>
      </th>
</tr>
</thead>
      <tbody>
<tr v-for="(row, number) in rows" :key="number">
        <td v-for="(cell, index) in row" :key="index" :class="{ 'is-scalar': ['number', 'integer', 'identifier', 'boolean'].includes(columns[index]?.kind ?? '') }" :title="cell ?? ''">{{ display[index]?.format(cell) }}</td>
      </tr>
</tbody>
    </table>
  </div>
</template>
