<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { identityUser } from '../identity-state'
import { download } from '../api'
import { useI18n } from '../stores/locale'
import { useModels } from '../stores/models'
import { profilePath, useTranslationProfile, type Term } from '../stores/translationProfile'
import StatusNotice from './StatusNotice.vue'
import UiSelect from './UiSelect.vue'

defineProps<{ termsOnly?: boolean }>()
const { bi } = useI18n()
const models = useModels()
const { profile, change, saving, failure } = useTranslationProfile()
const languages = computed(() => [
  { value: 'zh' as const, label: bi('简体中文', 'Simplified Chinese') },
  { value: 'en' as const, label: bi('英语', 'English') },
])
const options = computed(() => [
  { value: '', label: bi('跟随当前模型', 'Follow current model') },
  ...models.options.map(m => ({ value: m.id, label: models.labelFor(m.id) })),
])
const search = ref('')
const expanded = ref(false)
const oldTerms = computed<Term[]>(() => {
  try {
    const rows = JSON.parse(localStorage.getItem('astroagent.pdfTerms:' + identityUser.value?.id) || '[]')
    return Array.isArray(rows) ? rows.filter(t => typeof t.en === 'string' && typeof t.zh === 'string' && t.en && t.zh)
      .map(t => ({ source: t.en, translation: t.zh, target: 'zh' as const })) : []
  } catch { return [] }
})
const migrated = ref(false)
async function migrate() {
  if (await change({ add: oldTerms.value })) migrated.value = true
}
const draft = ref<Term>()
const editor = ref<HTMLDialogElement>()
const sourceInput = ref<HTMLInputElement>()
const original = ref<Term>()
const removing = ref<Term>()
const rows = computed(() => (profile.value?.terms ?? []).filter(t =>
  (t.source + ' ' + t.translation).toLowerCase().includes(search.value.trim().toLowerCase())))
async function edit(term?: Term) {
  original.value = term
  removing.value = undefined
  draft.value = term ? { ...term } : { source: '', translation: '', target: profile.value?.target ?? 'zh' }
  await nextTick()
  editor.value?.showModal()
  sourceInput.value?.focus()
}
function closeEditor() {
  editor.value?.close()
  draft.value = undefined
}
async function removeTerm(term: Term) {
  if (await change({ remove: term })) removing.value = undefined
}
async function save() {
  if (draft.value && await change({ add: [draft.value], remove: original.value })) {
    closeEditor()
    expanded.value = true
  }
}
async function exportTerms() {
  try { await download(profilePath + '/export', 'terms.csv', 'text/csv') }
  catch (err) { failure.value = (err as Error).message }
}
const csv = ref<HTMLInputElement>()
function openCsv(event: MouseEvent) {
  // A pointer-launched native picker must not leave a keyboard focus ring behind.
  // Keyboard activation retains focus so the control remains navigable.
  if (event.detail > 0) (event.currentTarget as HTMLButtonElement).blur()
  csv.value?.click()
}
async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (file.size > 256000) { failure.value = bi('文件超过 256 KB', 'File exceeds 256 KB'); return }
  try {
    const csv = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
    await change({ csv_text: csv })
  } catch { failure.value = bi('请选择 UTF-8 CSV 文件', 'Choose a UTF-8 CSV file') }
}
</script>

<template>
  <StatusNotice v-if="failure" :title="bi('翻译设置', 'Translation settings')" :message="failure" @dismiss="failure = ''" />
  <template v-if="profile">
    <section v-if="!termsOnly" class="settings-group">
      <div class="settings-group-head"><h3>{{ bi('翻译偏好', 'Preferences') }}</h3></div>
      <div class="settings-row">
        <h4>{{ bi('翻译模型', 'Translation model') }}</h4>
        <UiSelect variant="compact" class="preference-select" :aria-label="bi('翻译模型', 'Translation model')" :options="options" :model-value="profile.model" :disabled="saving" @update:model-value="change({ model: $event })" />
      </div>
      <div class="settings-row">
        <h4>{{ bi('目标语言', 'Target language') }}</h4>
        <UiSelect variant="compact" class="preference-select" :aria-label="bi('目标语言', 'Target language')" :options="languages" :model-value="profile.target" :disabled="saving" @update:model-value="change({ target: $event })" />
      </div>
      <label v-for="key in (['auto', 'bilingual'] as const)" :key="key" class="settings-row settings-switch-row">
        <div>
          <h4>{{ key === 'auto' ? bi('自动翻译', 'Auto-translate') : bi('双语对照', 'Bilingual view') }}</h4>
          <p v-if="key === 'auto' && profile.auto" id="auto-translate-description">{{ bi('打开文献时自动翻译摘要及当前 PDF 页。', 'Translate abstracts and the current PDF page automatically.') }}</p>
        </div>
        <input type="checkbox" role="switch" class="settings-switch" :aria-describedby="key === 'auto' && profile.auto ? 'auto-translate-description' : undefined" :aria-label="key === 'auto' ? bi('自动翻译', 'Auto-translate') : bi('双语对照', 'Bilingual view')" :checked="!!profile[key]" :disabled="saving" @change="change({ [key]: !profile[key] })">
      </label>
    </section>
    <section :class="['terms', { 'settings-group': !termsOnly, 'reading-terms': termsOnly }]">
      <div v-if="!termsOnly" class="settings-group-head glossary-heading" :class="{ 'is-expanded': expanded }">
        <div class="glossary-title"><h3>{{ bi('个人术语库', 'Personal glossary') }}</h3><span class="term-count">{{ profile.terms?.length ?? 0 }}</span></div>
        <div class="glossary-actions">
          <button type="button" class="glossary-button primary" :disabled="saving" @click="edit()">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>{{ bi('新增术语', 'Add term') }}
          </button>
          <button type="button" class="icon-action glossary-toggle" :aria-expanded="expanded" :aria-label="expanded ? bi('收起术语库', 'Collapse glossary') : bi('展开术语库', 'Expand glossary')" @click="expanded = !expanded">
            <svg viewBox="0 0 24 24" aria-hidden="true" :class="{ 'is-expanded': expanded }"><path d="m6 9 6 6 6-6" /></svg>
          </button>
        </div>
      </div>
      <Transition name="glossary-reveal">
      <div v-if="termsOnly || expanded" class="glossary-body">
      <div class="glossary-body-inner">
      <div class="glossary-toolbar">
        <label class="glossary-search">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4 4" /></svg>
          <input v-model="search" type="search" :placeholder="bi('搜索术语', 'Search terms')" :aria-label="bi('搜索术语', 'Search terms')">
        </label>
        <div class="glossary-actions">
          <button v-if="termsOnly" type="button" class="glossary-button primary" :disabled="saving" @click="edit()"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>{{ bi('新增术语', 'Add term') }}</button>
          <button v-if="!termsOnly" type="button" class="glossary-button csv-action" :disabled="saving" @click="openCsv"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4m-4 4 4-4 4 4M4 16v4h16v-4" /></svg>{{ bi('导入 CSV', 'Import CSV') }}</button>
          <input v-if="!termsOnly" ref="csv" type="file" hidden accept=".csv,text/csv" @change="upload">
          <button v-if="!termsOnly" type="button" class="glossary-button csv-action" :disabled="saving" @click="exportTerms"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v12m-4-4 4 4 4-4M4 16v4h16v-4" /></svg>{{ bi('导出 CSV', 'Export CSV') }}</button>
          <button v-if="!termsOnly && oldTerms.length && !migrated" type="button" class="glossary-button" :disabled="saving" @click="migrate">{{ bi('导入本机旧术语', 'Import previous local terms') }}</button>
        </div>
      </div>
      <div v-if="rows.length" class="glossary-table" role="table" :aria-label="bi('个人术语', 'Personal terms')">
        <div class="term-head term-grid" role="row">
          <span role="columnheader">{{ bi('原文', 'Source') }}</span><span role="columnheader">{{ bi('译文', 'Translation') }}</span><span role="columnheader">{{ bi('目标语言', 'Language') }}</span><span v-if="!termsOnly" role="columnheader" class="action-heading">{{ bi('操作', 'Actions') }}</span>
        </div>
        <div v-for="term in rows" :key="term.target + term.source" class="term-grid term-row" role="row">
          <span role="cell" class="source-term">{{ term.source }}</span>
          <span role="cell" class="translated-term">{{ term.translation }}</span>
          <span role="cell" class="term-language"><span class="language-tag">{{ term.target === 'zh' ? bi('中文', 'Chinese') : bi('英语', 'English') }}</span></span>
          <div v-if="!termsOnly" role="cell" class="term-actions">
            <template v-if="removing === term">
              <button type="button" class="glossary-button confirm-delete" :disabled="saving" @click="removeTerm(term)">{{ bi('确认删除', 'Confirm') }}</button>
              <button type="button" class="glossary-button" @click="removing = undefined">{{ bi('取消', 'Cancel') }}</button>
            </template>
            <template v-else>
              <button type="button" class="icon-action" :aria-label="bi('编辑', 'Edit')" :disabled="saving" @click="edit(term)">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19h4L19 9l-4-4L5 15v4Zm8-12 4 4" /></svg>
              </button>
              <button type="button" class="icon-action danger" :aria-label="bi('删除', 'Delete')" :disabled="saving" @click="removing = term">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 7h14M9 7V4h6v3m2 0-1 13H8L7 7m3 4v5m4-5v5" /></svg>
              </button>
            </template>
          </div>
        </div>
      </div>
      <div v-else class="glossary-empty ui-empty-inline">
        <svg viewBox="0 0 48 48" aria-hidden="true"><path d="M8 12h14c3 0 5 2 5 5v22c-2-2-4-3-7-3H8V12Zm32 0H32c-3 0-5 2-5 5v22c2-2 4-3 7-3h6V12ZM13 19h8m-8 6h8m13-6h2m-2 6h2" /></svg>
        <span>{{ search.trim() ? bi('没有匹配的术语', 'No matching terms') : bi('暂无个人术语', 'No personal terms yet') }}</span>
      </div>
      </div>
      </div>
      </Transition>
      <dialog ref="editor" class="catalog-modal-dialog glossary-editor" :aria-label="original ? bi('编辑术语', 'Edit term') : bi('新增术语', 'Add term')" @cancel.prevent="closeEditor">
        <template v-if="draft">
          <div class="catalog-modal-header">
            <h2>{{ original ? bi('编辑术语', 'Edit term') : bi('新增术语', 'Add term') }}</h2>
            <button type="button" class="icon-action" :aria-label="bi('关闭', 'Close')" @click="closeEditor"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg></button>
          </div>
          <form class="editor-form" @submit.prevent="save">
            <div class="editor-fields">
              <label>{{ bi('原文', 'Source') }}<input ref="sourceInput" v-model.trim="draft.source" required maxlength="80" placeholder="proper motion" :aria-label="bi('原文', 'Source')"></label>
              <label>{{ bi('译文', 'Translation') }}<input v-model.trim="draft.translation" required maxlength="80" :placeholder="bi('例如：自行', 'e.g. proper motion')" :aria-label="bi('译文', 'Translation')"></label>
              <label>{{ bi('术语目标语言', 'Term language') }}<UiSelect v-model="draft.target" :options="languages" :aria-label="bi('术语目标语言', 'Term language')" /></label>
            </div>
            <div class="editor-footer">
              <button type="button" class="glossary-button" @click="closeEditor">{{ bi('取消', 'Cancel') }}</button>
              <button type="submit" class="glossary-button primary" :disabled="saving || !draft.source || !draft.translation">{{ bi('保存', 'Save') }}</button>
            </div>
          </form>
        </template>
      </dialog>
    </section>
  </template>
  <p v-else-if="!failure" class="ui-empty-inline" role="status">{{ bi('正在载入翻译设置…', 'Loading translation settings…') }}</p>
</template>

<style scoped>
.terms { min-width: 0 }
.preference-select { width: min(280px, 62%); flex: 0 1 auto }
.glossary-heading { margin-bottom: 0 }
.glossary-heading.is-expanded { margin-bottom: var(--space-4) }
.glossary-toggle { flex: none; box-shadow: none }
.glossary-toggle svg { transition: transform 180ms ease }
.glossary-toggle svg.is-expanded { transform: rotate(180deg) }
.glossary-body { display: grid; grid-template-rows: 1fr; min-height: 0 }
.glossary-body-inner { min-height: 0; overflow: hidden; padding: 4px; margin: -4px }
.glossary-reveal-enter-active, .glossary-reveal-leave-active { transition: grid-template-rows 220ms ease, opacity 180ms ease }
.glossary-reveal-enter-from, .glossary-reveal-leave-to { grid-template-rows: 0fr; opacity: 0 }
.glossary-title { display: flex; align-items: center; gap: 10px }
.term-count { display: inline-flex; align-items: center; justify-content: center; min-width: 27px; height: 24px; padding: 0 7px; border-radius: 999px; color: var(--muted); background: var(--surface-tint); font-size: 12px; font-variant-numeric: tabular-nums }
.glossary-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin: 0 0 14px }
.glossary-search { display: flex; align-items: center; gap: 8px; flex: 1 1 180px; min-width: 0; padding: 0 12px; height: 36px; background: var(--surface-subtle); border: 1px solid var(--line); border-radius: var(--radius-control); color: var(--muted); transition: border-color 150ms ease }
.glossary-search:focus-within { border-color: var(--focus-ring) }
.glossary-search input { min-width: 0; width: 100%; border: 0; outline: none; box-shadow: none; padding: 0; background: transparent; color: var(--ink); font: inherit }
.glossary-actions, .term-actions, .editor-footer { display: flex; align-items: center; gap: 6px; flex-wrap: wrap }
.glossary-button, .icon-action { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid var(--line); cursor: pointer; background: var(--surface-subtle); color: var(--ink); font: 500 13px/1.35 var(--font-ui); border-radius: var(--radius-button); padding: 8px 12px; min-height: 36px; white-space: nowrap; transition: background 150ms ease, border-color 150ms ease, color 150ms ease }
.glossary-button:hover, .icon-action:hover { background: var(--accent-soft); border-color: var(--line-strong); color: var(--accent) }
.csv-action { box-shadow: none; transform: none }
.csv-action:hover:not(:disabled) { box-shadow: none; transform: none; background: var(--accent-soft); border-color: var(--line-strong); color: var(--accent) }
.csv-action:active:not(:disabled) { transform: scale(.98) }
.glossary-button.primary { background: var(--button-primary-bg); color: var(--button-primary-ink); border-color: transparent; box-shadow: none; padding-inline: 16px; font-weight: 550; transform: none }
.glossary-button.primary:hover:not(:disabled) { background: var(--button-primary-hover-bg); color: var(--button-primary-ink); border-color: transparent; box-shadow: none; transform: none }
.glossary-button.primary:active:not(:disabled) { transform: scale(.98) }
.glossary-button:disabled, .icon-action:disabled { cursor: default; opacity: .5 }
.glossary-button:focus-visible, .icon-action:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 3px }
.glossary-toolbar svg, .glossary-button svg, .icon-action svg { width: 17px; height: 17px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round }
.glossary-table { max-height: 360px; overflow: auto; border: 1px solid var(--line); border-radius: var(--radius-control); background: var(--paper) }
.term-grid { display: grid; grid-template-columns: minmax(0,1fr) minmax(0,1fr) minmax(76px,.42fr) minmax(88px,auto); align-items: center; gap: 12px; padding: 10px 13px }
.reading-terms .term-grid { grid-template-columns: minmax(0,1fr) minmax(0,1fr) minmax(64px,.45fr) }
.reading-terms .glossary-table { max-height: min(420px, 55dvh) }
.term-head { position: sticky; top: 0; z-index: 1; background: var(--surface-subtle); color: var(--muted); font-size: 12px; font-weight: 500; min-height: 38px }
.action-heading { text-align: right; padding-right: 7px }
.term-row { min-height: 54px; border-top: 1px solid var(--line); transition: background-color 150ms ease }
.term-row:hover { background: var(--surface-tint) }
.source-term, .translated-term { min-width: 0; overflow-wrap: anywhere; color: var(--ink); line-height: 1.6; font-size: 14px }
.source-term { font-weight: 550 }
.translated-term { font-weight: 400 }
.language-tag { display: inline-flex; align-items: center; color: var(--muted); background: var(--surface-tint); border: 1px solid var(--line); border-radius: 999px; padding: 3px 9px; font-size: 12px }
.term-actions { justify-content: flex-end; min-width: 0; gap: 4px }
.icon-action { padding: 0; min-height: 32px; width: 32px; height: 32px; aspect-ratio: 1; border: 1px solid transparent; background: transparent; color: var(--muted); border-radius: 50% }
.icon-action.danger:hover, .confirm-delete { color: var(--danger); background: var(--danger-soft); border-color: transparent }
.term-actions .glossary-button { min-height: 30px; padding: 5px 8px; font-size: 12px }
.glossary-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 132px; gap: 10px; color: var(--muted); padding: 22px 12px; font-size: 13px }
.glossary-empty svg { width: 38px; height: 38px; fill: none; color: var(--accent); opacity: .65; stroke: currentColor; stroke-width: 1.5; stroke-linejoin: round; stroke-linecap: round }
.glossary-editor { width: min(460px, calc(100vw - 32px)); max-width: 100%; }
.editor-form { display: grid; gap: var(--space-4); padding: var(--pane-padding) }
.editor-fields { display: grid; gap: 15px }
.editor-fields label { display: grid; gap: 7px; color: var(--muted); font-size: 13px; font-weight: 500 }
.editor-fields input { width: 100%; min-width: 0; padding: 10px 12px; color: var(--ink); background: var(--surface-subtle); border: 1px solid var(--line); border-radius: var(--radius-control); font: inherit }
.editor-fields input:focus { border-color: var(--focus-ring); outline: none }
.editor-footer { justify-content: flex-end; padding-top: 8px; border-top: 1px solid var(--line) }
.editor-footer .glossary-button { min-width: 78px }
@media(max-width: 700px) {
  .glossary-toolbar { align-items: stretch }
  .glossary-search { flex-basis: 100% }
  .glossary-actions { flex: 1 1 auto }
  .term-head { display: none }
  .reading-terms .term-grid { grid-template-columns: minmax(0,1fr) minmax(0,1fr) }
  .reading-terms .term-language { grid-column: 1/-1 }
  .term-grid { grid-template-columns: minmax(0,1fr) minmax(0,1fr); gap: 6px 12px; padding: 10px 12px }
  .term-row:first-child, .term-row:nth-child(2) { border-top: 0 }
  .source-term, .translated-term { align-self: start }
  .term-actions { justify-content: flex-end }
  .glossary-button { font-size: 12px; padding-inline: 10px }
}
@media(prefers-reduced-motion: reduce) { .glossary-search, .glossary-button, .icon-action, .term-row, .glossary-reveal-enter-active, .glossary-reveal-leave-active, .glossary-toggle svg { transition: none } }
</style>
