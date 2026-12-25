<script setup lang="ts">
import { type Book, useBookLabels } from '../api/library'
import { useI18n } from '../stores/locale'
import UiSelect from './UiSelect.vue'

const book = defineModel<Book>({ required: true })
defineProps<{ classificationOnly?: boolean }>()
const { bi } = useI18n()
const { subjects, kinds, options } = useBookLabels()
</script>

<template>
  <div class="book-fields">
    <template v-if="!classificationOnly">
      <label>{{ bi('标题', 'Title') }}<input v-model.trim="book.title" required maxlength="500" /></label>
      <label>{{ bi('作者', 'Authors') }}<input v-model.trim="book.authors" maxlength="1000" /></label>
      <label>{{ bi('版次或卷期', 'Edition or issue') }}<input v-model.trim="book.edition" maxlength="160" /></label>
      <label>{{ bi('标识符', 'Identifier') }}<input v-model.trim="book.identifier" placeholder="DOI / ISBN / ADS" maxlength="256" /></label>
    </template>
    <label>{{ bi('文献类型', 'Type') }}
      <UiSelect v-model="book.kind" :aria-label="bi('文献类型', 'Type')" :options="options(kinds, bi('待补充', 'Unclassified'))" />
    </label>
    <fieldset>
      <legend>{{ bi('学科', 'Subjects') }} · {{ book.subjects.length || bi('待补充', 'Unclassified') }}</legend>
      <label v-for="(label, key) in subjects" :key="key">
        <input v-model="book.subjects" type="checkbox" :value="key" />{{ label }}
      </label>
    </fieldset>
  </div>
</template>

<style scoped>
.book-fields, .book-fields > label { display: grid; gap: var(--space-2); min-width: 0 }
.book-fields input:not([type=checkbox]) { width: 100%; min-width: 0 }
fieldset { border: 0; min-width: 0; padding: 0; display: flex; gap: var(--space-2); flex-wrap: wrap }
fieldset label { display: flex; gap: var(--space-1); align-items: center; font-size: 13px }
</style>
