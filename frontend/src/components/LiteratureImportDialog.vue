<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { literatureApi } from '../api/literature'
import type {
  LiteratureImportPreviewResponse,
  LiteratureSaveReceipt,
} from '../types'
import StatusNotice from './StatusNotice.vue'

const emit = defineEmits<{
  saved: [receipt: LiteratureSaveReceipt]
}>()

const dialogEl = ref<HTMLDialogElement | null>(null)
const step = ref<'input' | 'preview'>('input')
const mode = ref<'identifier' | 'manual'>('identifier')

// Identifier lookup inputs
const identifierInput = ref('')

// Manual form inputs
const manualTitle = ref('')
const manualAuthors = ref('')
const manualYear = ref('')
const manualPublication = ref('')
const manualDoi = ref('')
const manualBibcode = ref('')
const manualAbstract = ref('')

// Preview & confirm state
const previewData = ref<LiteratureImportPreviewResponse | null>(null)
const duplicateResolution = ref<'skip' | 'update_metadata' | 'save_as_new'>('skip')
const tagsInput = ref('')
const noteInput = ref('')

const loadingPreview = ref(false)
const saving = ref(false)
const error = ref('')
const notFoundHint = ref('')

const parsedManualAuthors = computed(() =>
  manualAuthors.value
    .split(/[;\n；,，]+/)
    .map(item => item.trim())
    .filter(Boolean),
)

const parsedTags = computed(() =>
  tagsInput.value
    .split(/[,，\n;；]+/)
    .map(item => item.trim())
    .filter(Boolean)
    .slice(0, 20),
)

const hasDuplicate = computed(() => Boolean(previewData.value?.duplicate))
const duplicateMatchKind = computed(() => previewData.value?.duplicate?.match_kind)
const isExactDuplicate = computed(
  () => duplicateMatchKind.value === 'exact_bibcode' || duplicateMatchKind.value === 'exact_doi',
)
const existingItem = computed(() => previewData.value?.duplicate?.existing_item || null)

function resetForm() {
  step.value = 'input'
  mode.value = 'identifier'
  identifierInput.value = ''
  manualTitle.value = ''
  manualAuthors.value = ''
  manualYear.value = ''
  manualPublication.value = ''
  manualDoi.value = ''
  manualBibcode.value = ''
  manualAbstract.value = ''
  previewData.value = null
  duplicateResolution.value = 'skip'
  tagsInput.value = ''
  noteInput.value = ''
  error.value = ''
  notFoundHint.value = ''
}

async function open(initialMode: 'identifier' | 'manual' = 'identifier') {
  resetForm()
  mode.value = initialMode
  await nextTick()
  if (dialogEl.value && !dialogEl.value.open) {
    dialogEl.value.showModal()
  }
}

function close() {
  if (loadingPreview.value || saving.value) return
  if (dialogEl.value?.open) dialogEl.value.close()
}

function switchMode(nextMode: 'identifier' | 'manual') {
  mode.value = nextMode
  error.value = ''
  notFoundHint.value = ''
}

function switchToManualWithIdentifier() {
  const kind = previewData.value?.detected_kind
  const norm = previewData.value?.normalized_identifier || identifierInput.value.trim()
  if (kind === 'doi' && norm) {
    manualDoi.value = norm
  } else if (kind === 'bibcode' && norm) {
    manualBibcode.value = norm
  }
  mode.value = 'manual'
  step.value = 'input'
  notFoundHint.value = ''
  error.value = ''
}

async function runPreview() {
  if (loadingPreview.value || saving.value) return
  error.value = ''
  notFoundHint.value = ''
  loadingPreview.value = true
  try {
    let response: LiteratureImportPreviewResponse
    if (mode.value === 'identifier') {
      const trimmed = identifierInput.value.trim()
      if (!trimmed) {
        error.value = '请输入 ADS bibcode、ADS 链接或 DOI。'
        return
      }
      response = await literatureApi.previewImport({
        mode: 'identifier',
        identifier: trimmed,
      })
    } else {
      const cleanTitle = manualTitle.value.trim()
      if (!cleanTitle) {
        error.value = '请填写文献标题。'
        return
      }
      const rawYear = manualYear.value.trim()
      let yearVal: number | null = null
      if (rawYear) {
        const parsed = Number(rawYear)
        if (!Number.isInteger(parsed) || parsed < 1 || parsed > 9999) {
          error.value = '年份须为 1 至 9999 的整数。'
          return
        }
        yearVal = parsed
      }
      response = await literatureApi.previewImport({
        mode: 'manual',
        title: cleanTitle,
        authors: parsedManualAuthors.value,
        year: yearVal,
        publication: manualPublication.value.trim() || null,
        doi: manualDoi.value.trim() || null,
        bibcode: manualBibcode.value.trim() || null,
        abstract: manualAbstract.value.trim() || null,
      })
    }

    previewData.value = response
    if (response.status === 'ready' && response.candidate) {
      if (response.duplicate) {
        duplicateResolution.value = (response.duplicate.conflicts?.length || 0) > 0 ? 'update_metadata' : 'skip'
      } else {
        duplicateResolution.value = 'skip'
      }
      step.value = 'preview'
    } else {
      notFoundHint.value =
        response.message || '未检索到匹配书目，可核对输入标识或转为手工录入。'
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '生成书目预览失败。'
  } finally {
    loadingPreview.value = false
  }
}

async function confirmSave() {
  if (saving.value || loadingPreview.value || !previewData.value?.candidate) return
  saving.value = true
  error.value = ''
  try {
    const cand = previewData.value.candidate
    const receipt = await literatureApi.confirmImport({
      client_request_id: crypto.randomUUID(),
      mode: previewData.value.mode,
      import_source: cand.import_source,
      import_identifier: previewData.value.normalized_identifier || cand.import_identifier || null,
      candidate: cand,
      tags: parsedTags.value,
      note: duplicateResolution.value === 'update_metadata' ? '' : noteInput.value,
      duplicate_resolution: hasDuplicate.value ? duplicateResolution.value : 'skip',
      existing_item_id: existingItem.value?.id || null,
      expected_revision: existingItem.value?.revision || null,
    })
    dialogEl.value?.close()
    emit('saved', receipt)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '保存文献失败。'
  } finally {
    saving.value = false
  }
}

function importSourceLabel(source?: string) {
  if (source === 'manual_bibcode') return '手动导入 · ADS Bibcode'
  if (source === 'manual_doi') return '手动导入 · DOI（ADS 核验）'
  return '手动导入 · 手工录入'
}

defineExpose({ open, close })
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="dialogEl"
      class="project-dialog lit-import-dialog"
      aria-labelledby="lit-import-title"
      @click.self="close"
      @cancel="(loadingPreview || saving) && $event.preventDefault()"
    >
      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2 id="lit-import-title">手动导入文献</h2>
          <p class="small muted">支持 ADS Bibcode / DOI 检索核验或手工录入书目，保存前自动查重。</p>
        </div>
        <button type="button" class="dialog-close" aria-label="关闭" :disabled="loadingPreview || saving" @click="close">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>

      <StatusNotice v-if="error" title="导入未完成" :message="error" @dismiss="error = ''" />

      <div class="lit-import-body">
        <template v-if="step === 'input'">
          <div class="ui-segmented lit-import-modes" role="tablist" aria-label="手动导入方式">
            <button
              type="button"
              role="tab"
              :aria-pressed="mode === 'identifier'"
              :disabled="loadingPreview"
              @click="switchMode('identifier')"
            >
              ADS Bibcode / DOI 检索
            </button>
            <button
              type="button"
              role="tab"
              :aria-pressed="mode === 'manual'"
              :disabled="loadingPreview"
              @click="switchMode('manual')"
            >
              手工录入书目
            </button>
          </div>

          <form v-if="mode === 'identifier'" class="lit-import-form" @submit.prevent="runPreview">
            <label class="lit-import-field">
              <span>ADS Bibcode、ADS 链接或 DOI</span>
              <input
                v-model="identifierInput"
                type="text"
                maxlength="300"
                placeholder="例如：2018A&A...616A...1G 或 10.1051/0004-6361/201833051"
                autocomplete="off"
                :disabled="loadingPreview"
              />
              <small class="muted">将向 NASA ADS 核验书目元数据，并优先按规范化 Bibcode 与 DOI 自动查重。</small>
            </label>

            <div v-if="notFoundHint" class="notice warning lit-notfound-box" role="status">
              <div class="lit-notfound-copy">
                <strong>未匹配到 ADS 记录</strong>
                <p>{{ notFoundHint }}</p>
              </div>
              <button type="button" class="button-secondary" @click="switchToManualWithIdentifier">
                转为手工录入 →
              </button>
            </div>
          </form>

          <form v-else class="lit-import-form" @submit.prevent="runPreview">
            <label class="lit-import-field">
              <span>标题 *</span>
              <input
                v-model="manualTitle"
                type="text"
                maxlength="500"
                placeholder="输入论文完整标题"
                required
                :disabled="loadingPreview"
              />
            </label>

            <div class="lit-import-grid">
              <label class="lit-import-field">
                <span>作者（多位用逗号或分号分隔）</span>
                <input
                  v-model="manualAuthors"
                  type="text"
                  maxlength="500"
                  placeholder="例如：Gaia Collaboration; Brown, A. G. A."
                  :disabled="loadingPreview"
                />
              </label>

              <label class="lit-import-field">
                <span>发表年份</span>
                <input
                  v-model="manualYear"
                  type="number"
                  min="1"
                  max="9999"
                  placeholder="例如：2023"
                  :disabled="loadingPreview"
                />
              </label>
            </div>

            <label class="lit-import-field">
              <span>期刊 / 出处</span>
              <input
                v-model="manualPublication"
                type="text"
                maxlength="300"
                placeholder="例如：Astronomy & Astrophysics / ApJ / arXiv"
                :disabled="loadingPreview"
              />
            </label>

            <div class="lit-import-grid">
              <label class="lit-import-field">
                <span>DOI（选填）</span>
                <input
                  v-model="manualDoi"
                  type="text"
                  maxlength="256"
                  placeholder="10.1051/0004-6361/..."
                  :disabled="loadingPreview"
                />
              </label>

              <label class="lit-import-field">
                <span>ADS Bibcode（选填）</span>
                <input
                  v-model="manualBibcode"
                  type="text"
                  maxlength="120"
                  placeholder="例如：2023A&A...674A...1G"
                  :disabled="loadingPreview"
                />
              </label>
            </div>

            <label class="lit-import-field">
              <span>摘要（选填）</span>
              <textarea
                v-model="manualAbstract"
                rows="3"
                maxlength="10000"
                placeholder="可选粘贴或填写论文摘要…"
                :disabled="loadingPreview"
              />
            </label>
          </form>
        </template>

        <!-- STEP 2: VERIFIABLE PREVIEW & DUPLICATE RESOLUTION -->
        <template v-else-if="previewData?.candidate">
          <section class="ui-card lit-preview-card" aria-label="书目信息核对预览">
            <div class="lit-preview-kicker">
              <span class="ui-pill" :class="previewData.candidate.provider === 'ADS' ? 'ui-pill-ads' : 'ui-pill-neutral'">
                {{ importSourceLabel(previewData.candidate.import_source) }}
              </span>
              <span v-if="previewData.candidate.year" class="ui-pill ui-pill-neutral">
                {{ previewData.candidate.year }}
              </span>
              <span v-if="previewData.candidate.citation_count != null" class="ui-pill ui-pill-neutral">
                被引 {{ previewData.candidate.citation_count }}
              </span>
            </div>

            <h3 class="lit-preview-title">{{ previewData.candidate.title || '未提供标题' }}</h3>
            <p class="small muted">
              {{ (previewData.candidate.authors || []).length ? (previewData.candidate.authors || []).slice(0, 6).join('、') : '作者未提供' }}{{ (previewData.candidate.authors || []).length > 6 ? ' 等' : '' }}
            </p>

            <div class="ui-pill-list">
              <span v-if="previewData.candidate.publication" class="ui-pill ui-pill-neutral">
                出处：{{ previewData.candidate.publication }}
              </span>
              <span v-if="previewData.candidate.bibcode" class="ui-pill ui-pill-mono">
                Bibcode: {{ previewData.candidate.bibcode }}
              </span>
              <span v-for="d in previewData.candidate.doi" :key="d" class="ui-pill ui-pill-mono">
                DOI: {{ d }}
              </span>
            </div>

            <p v-if="previewData.candidate.abstract" class="lit-preview-abstract">
              {{ previewData.candidate.abstract.slice(0, 320) }}{{ previewData.candidate.abstract.length > 320 ? '…' : '' }}
            </p>
          </section>

          <!-- DUPLICATE / CONFLICT PANEL -->
          <section v-if="previewData.duplicate" class="lit-dup-panel" aria-label="重复与冲突核对">
            <div class="lit-dup-head">
              <span class="ui-pill ui-pill-warning">
                {{
                  duplicateMatchKind === 'exact_bibcode'
                    ? 'Bibcode 重复匹配'
                    : duplicateMatchKind === 'exact_doi'
                      ? 'DOI 重复匹配'
                      : '疑似重复（标题与年份相近）'
                }}
              </span>
              <p class="small">{{ previewData.duplicate.summary }}</p>
            </div>

            <div class="lit-dup-preserve">
              <strong>已有条目标签与笔记将完整保留：</strong>
              <span>
                现有 {{ existingItem?.tags?.length || 0 }} 个标签
                <template v-if="existingItem?.tags?.length">（{{ existingItem.tags.slice(0, 4).map(t => `#${t}`).join(' ') }}）</template>
                · {{ existingItem?.note ? `笔记「${existingItem.note.slice(0, 48)}${existingItem.note.length > 48 ? '…' : ''}」` : '暂无个人笔记' }}
              </span>
            </div>

            <div v-if="(previewData.duplicate.conflicts || []).length" class="lit-conflict-wrap">
              <table class="lit-conflict-table">
                <thead>
                  <tr>
                    <th>冲突字段</th>
                    <th>库中已有值</th>
                    <th>本次导入值</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="c in previewData.duplicate.conflicts" :key="c.field">
                    <td><strong>{{ c.label }}</strong></td>
                    <td>{{ c.existing_value }}</td>
                    <td>{{ c.incoming_value }}</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div class="lit-dup-choices" role="radiogroup" aria-label="重复处理方式">
              <button
                type="button"
                class="ui-choice-card lit-dup-choice"
                :aria-pressed="duplicateResolution === 'skip'"
                @click="duplicateResolution = 'skip'"
              >
                <strong>保留现有条目（不重复导入）</strong>
                <small>保持库中现有书目、标签与笔记不变。</small>
              </button>
              <button
                type="button"
                class="ui-choice-card lit-dup-choice"
                :aria-pressed="duplicateResolution === 'update_metadata'"
                @click="duplicateResolution = 'update_metadata'"
              >
                <strong>更新书目信息（保留原有标签与笔记）</strong>
                <small>仅更新标题、作者、年份、出处与摘要，完整保留现有标签和笔记。</small>
              </button>
              <button
                v-if="!isExactDuplicate"
                type="button"
                class="ui-choice-card lit-dup-choice"
                :aria-pressed="duplicateResolution === 'save_as_new'"
                @click="duplicateResolution = 'save_as_new'"
              >
                <strong>确认为不同文献，仍作为新条目保存</strong>
                <small>仅在标题相近但确属不同文献时使用。</small>
              </button>
            </div>
          </section>

          <div v-if="!hasDuplicate || duplicateResolution !== 'skip'" class="lit-import-extras">
            <label class="lit-import-field">
              <span>
                {{
                  duplicateResolution === 'update_metadata' && hasDuplicate
                    ? '追加标签（选填，将与现有标签合并）'
                    : '初始标签（选填，逗号分隔）'
                }}
              </span>
              <input
                v-model="tagsInput"
                type="text"
                maxlength="240"
                placeholder="例如：星团, Gaia DR3, 重点精读"
                :disabled="saving"
              />
            </label>

            <label v-if="!hasDuplicate || duplicateResolution === 'save_as_new'" class="lit-import-field">
              <span>个人阅读笔记（选填）</span>
              <textarea
                v-model="noteInput"
                rows="2"
                maxlength="4000"
                placeholder="记录导入原因或初步笔记…"
                :disabled="saving"
              />
            </label>
          </div>
        </template>
      </div>

      <div class="project-actions lit-import-footer">
        <button
          v-if="step === 'preview'"
          type="button"
          class="button-secondary"
          :disabled="saving"
          @click="step = 'input'; error = ''"
        >
          ← 返回修改
        </button>
        <button type="button" class="button-secondary" :disabled="loadingPreview || saving" @click="close">
          取消
        </button>
        <button
          v-if="step === 'input'"
          type="button"
          class="button-primary"
          :disabled="loadingPreview"
          @click="runPreview"
        >
          {{ loadingPreview ? '正在核对…' : mode === 'identifier' ? '检索并预览' : '生成核对预览' }}
        </button>
        <button
          v-else
          type="button"
          class="button-primary"
          :disabled="saving"
          @click="confirmSave"
        >
          {{
            saving
              ? '正在保存…'
              : hasDuplicate && duplicateResolution === 'skip'
                ? '确认保留现有条目'
                : hasDuplicate && duplicateResolution === 'update_metadata'
                  ? '确认更新书目并保留笔记'
                  : '确认保存至文献库'
          }}
        </button>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.lit-import-dialog {
  width: min(660px, calc(100vw - 24px));
  max-height: min(86dvh, 820px);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.lit-import-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  display: grid;
  gap: 14px;
  padding-right: 2px;
}

.lit-import-modes {
  justify-self: start;
}

.lit-import-form,
.lit-import-extras {
  display: grid;
  gap: 12px;
}

.lit-import-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.lit-import-field {
  display: grid;
  gap: 5px;
  font-size: 13px;
  color: var(--ink);
}

.lit-import-field > span {
  font-weight: 550;
}

.lit-import-field input,
.lit-import-field textarea {
  width: 100%;
  box-sizing: border-box;
  border-radius: var(--radius-control);
  border: 1px solid var(--line-strong);
  background: var(--surface-card);
  color: var(--ink);
  padding: 9px 11px;
  font: inherit;
}

.lit-notfound-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.lit-notfound-copy p {
  margin: 4px 0 0;
  font-size: 13px;
}

.lit-preview-card {
  padding: 14px;
  display: grid;
  gap: 8px;
}

.lit-preview-kicker {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.lit-preview-title {
  margin: 0;
  font-size: 15.5px;
  line-height: 1.4;
  color: var(--ink);
}

.lit-preview-abstract {
  margin: 4px 0 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--muted);
}

.lit-dup-panel {
  display: grid;
  gap: 10px;
  padding: 12px;
  border-radius: var(--radius-card);
  border: 1px solid var(--warning);
  background: var(--warning-soft);
}

.lit-dup-head {
  display: grid;
  gap: 6px;
}

.lit-dup-head p {
  margin: 0;
}

.lit-dup-preserve {
  font-size: 12.5px;
  color: var(--ink);
  line-height: 1.5;
}

.lit-conflict-wrap {
  overflow-x: auto;
  border-radius: var(--radius-control);
  border: 1px solid var(--line);
  background: var(--surface-card);
}

.lit-conflict-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.lit-conflict-table th,
.lit-conflict-table td {
  padding: 7px 10px;
  text-align: left;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
  word-break: break-word;
}

.lit-conflict-table th {
  background: var(--surface-subtle);
  color: var(--muted);
  font-weight: 600;
}

.lit-dup-choices {
  display: grid;
  gap: 8px;
}

.lit-dup-choice {
  text-align: left;
  display: grid;
  gap: 2px;
  padding: 10px 12px;
}

.lit-dup-choice small {
  color: var(--muted);
  font-size: 12px;
}

.lit-import-footer {
  flex: none;
  border-top: 1px solid var(--line);
  padding-top: 10px;
}

@media (max-width: 640px) {
  .lit-import-grid {
    grid-template-columns: 1fr;
  }
}
</style>
