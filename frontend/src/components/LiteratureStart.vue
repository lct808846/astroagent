<script setup lang="ts">
import { useI18n } from '../stores/locale'
import type { ImportDialogMode } from './LiteratureImportDialog.vue'

const { bi } = useI18n()
const identifier = defineModel<string>({ required: true })
const emit = defineEmits<{ start: [mode: ImportDialogMode, identifier?: string] }>()
</script>

<template>
  <section class="lit-welcome">
    <svg class="library-mark" viewBox="0 0 96 72" aria-hidden="true">
      <path d="M9 24v35q21-4 39 5 18-9 39-5V24" />
      <path fill="var(--surface-card)" d="M16 17q17-1 32 10 15-11 32-10v35q-17-1-32 10-15-11-32-10Z" />
      <path d="M48 27v35M24 29l15 5m-15 3 15 5m18 0 15-5" />
      <path fill="var(--accent)" d="M64 3q1 10 10 11-9 1-10 11-1-10-10-11 9-1 10-11Z" />
    </svg>
    <h2>{{ bi('添加第一篇文献', 'Add your first paper') }}</h2>
    <form @submit.prevent="emit('start', 'identifier', identifier.trim())">
      <input
v-model="identifier" maxlength="300" autocomplete="off" spellcheck="false"
        :aria-label="bi('文献标识符', 'Paper identifier')"
        :placeholder="bi('粘贴 DOI、ADS 链接或 bibcode', 'Paste a DOI, ADS URL or bibcode')">
      <button type="submit" class="button-primary" :disabled="!identifier.trim()">
        {{ bi('预览文献', 'Preview') }} <span aria-hidden="true">→</span>
      </button>
    </form>
    <div class="library-actions">
      <button type="button" @click="emit('start', 'batch')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 15v5h16v-5M12 16V3m-5 5 5-5 5 5" /></svg>
        BibTeX / RIS
      </button>
      <button type="button" @click="emit('start', 'zotero')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 10a9 9 0 0 1 16-4l2 3m0-6v6h-6M21 14a9 9 0 0 1-16 4l-2-3m0 6v-6h6" /></svg>
        {{ bi('从 Zotero 导入', 'Import from Zotero') }}
      </button>
      <button type="button" @click="emit('start', 'manual')">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m4 15 12-12 5 5L9 20l-6 1ZM13 6l5 5" /></svg>
        {{ bi('手工录入', 'Enter manually') }}
      </button>
    </div>
    <RouterLink to="/workbench">{{ bi('去工作台检索 NASA ADS', 'Search NASA ADS in Workbench') }} ↗</RouterLink>
  </section>
</template>

<style scoped>
.lit-welcome {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  justify-items: center;
  width: min(100%, 640px);
  margin: auto;
  gap: var(--space-4);
  text-align: center;
  container-type: inline-size;
}
svg { fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; color: var(--accent); width: 17px; }
.library-mark { width: 64px; stroke-width: 2; }
h2 { font: 600 calc(24px * var(--font-scale, 1))/1.35 var(--font-ui); margin: 0 0 var(--space-2); }
form {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 6px;
  padding: 8px;
  border-radius: var(--radius-surface);
  border: 1px solid var(--line-strong);
  background: var(--surface-subtle);
}
form:focus-within { border-color: var(--accent); }
form input, form input:focus {
  flex: 1;
  min-width: 0;
  background: transparent;
  border: 0;
  box-shadow: none;
  padding: 10px;
  font-size: var(--r2-label);
}
form button { flex: none; min-height: 42px; padding-inline: 18px; }
.library-actions { display: flex; flex-wrap: wrap; justify-content: center; gap: 4px 12px; }
.library-actions button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 8px 10px;
  border: none;
  background: transparent;
  box-shadow: none;
  color: var(--ink);
  font-size: var(--r2-small);
}
.library-actions button:hover:not(:disabled) { background: var(--accent-soft); box-shadow: none; transform: none; }
a { color: var(--accent); font-size: var(--r2-small); padding: var(--space-1); }
@container (max-width: 420px) {
  form { flex-direction: column; align-items: stretch; }
  form input { flex: auto; width: 100%; }
  .library-actions { display: grid; justify-items: start; }
  .library-actions button { min-height: 44px; }
}
</style>
