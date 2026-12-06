<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, ref } from 'vue'
import { useRouter } from 'vue-router'
import { literatureApi } from '../api/literature'
import { papersApi, type PaperDetail, type PaperSummary } from '../api/papers'
import type { LiteraturePushToPaperResponse } from '../types'
import { useI18n } from '../stores/locale'
import StatusNotice from './StatusNotice.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const emit = defineEmits<{
  pushed: [res: LiteraturePushToPaperResponse]
}>()

const { bi } = useI18n()
const router = useRouter()

const dialogRef = ref<HTMLDialogElement | null>(null)
const targetItemIds = ref<string[]>([])
const targetLabel = ref('')
const papers = ref<PaperSummary[]>([])
const selectedPaperId = ref('')
const selectedPaperDetail = ref<PaperDetail | null>(null)
const targetBibFile = ref('references.bib')
const journalStyle = ref<'ads_macro' | 'full_name'>('ads_macro')
const includeAbstract = ref(false)
const loadingPapers = ref(false)
const pushing = ref(false)
const error = ref('')
const result = ref<LiteraturePushToPaperResponse | null>(null)
const copiedCite = ref(false)

const editablePapers = computed(() =>
  papers.value.filter(p => p.role === 'owner' || p.role === 'editor'),
)

const paperOptions = computed<UiSelectOption<string>[]>(() =>
  editablePapers.value.map(p => ({
    value: p.id,
    label: `${p.title} (${p.role === 'owner' ? bi('拥有者', 'Owner') : bi('协作者', 'Editor')})`,
  })),
)

const bibFileOptions = computed<UiSelectOption<string>[]>(() => {
  const files = selectedPaperDetail.value?.files || []
  const bibs = files.filter(f => f.path.toLowerCase().endsWith('.bib')).map(f => f.path)
  if (!bibs.length) {
    return [{ value: 'references.bib', label: bi('references.bib（自动新建）', 'references.bib (auto-create)') }]
  }
  return bibs.map(path => ({ value: path, label: path }))
})

const journalStyleOptions = computed<UiSelectOption<'ads_macro' | 'full_name'>[]>(() => [
  { value: 'ads_macro', label: bi('ADS 期刊宏（\\apj / \\aap / \\mnras）', 'ADS macros (\\apj / \\aap / \\mnras)') },
  { value: 'full_name', label: bi('期刊全称（适合无宏定义模板）', 'Full journal names') },
])

const citeCommand = computed(() => {
  if (!result.value) return ''
  const keys = Object.values(result.value.citekeys || {})
  return keys.length ? `\\citep{${keys.join(',')}}` : ''
})

async function loadPaperBibFiles(paperId: string) {
  if (!paperId) {
    selectedPaperDetail.value = null
    targetBibFile.value = 'references.bib'
    return
  }
  try {
    const det = await papersApi.detail(paperId)
    selectedPaperDetail.value = det
    const firstBib = det.files.find(f => f.path.toLowerCase().endsWith('.bib'))
    targetBibFile.value = firstBib ? firstBib.path : 'references.bib'
  } catch {
    selectedPaperDetail.value = null
    targetBibFile.value = 'references.bib'
  }
}

async function open(itemIds: string[], label = '') {
  targetItemIds.value = [...itemIds]
  targetLabel.value = label
  error.value = ''
  result.value = null
  copiedCite.value = false
  includeAbstract.value = false
  journalStyle.value = 'ads_macro'
  await nextTick()
  if (dialogRef.value && !dialogRef.value.open) {
    dialogRef.value.showModal()
  }
  loadingPapers.value = true
  try {
    const res = await papersApi.list({ scope: 'all' })
    papers.value = res.papers || []
    const first = editablePapers.value[0]
    selectedPaperId.value = first ? first.id : ''
    if (first) await loadPaperBibFiles(first.id)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('读取协作论文列表失败。', 'Failed to load collaborative papers.')
  } finally {
    loadingPapers.value = false
  }
}

function close() {
  if (pushing.value) return
  if (dialogRef.value?.open) void closeDialogWithMotion(dialogRef.value)
}

async function onPaperChange(nextId: string) {
  selectedPaperId.value = nextId
  await loadPaperBibFiles(nextId)
}

async function submit() {
  if (!selectedPaperId.value || !targetItemIds.value.length || pushing.value) return
  pushing.value = true
  error.value = ''
  try {
    const res = await literatureApi.pushToPaper({
      paper_id: selectedPaperId.value,
      target_file: targetBibFile.value || 'references.bib',
      item_ids: targetItemIds.value,
      journal_style: journalStyle.value,
      include_abstract: includeAbstract.value,
    })
    result.value = res
    emit('pushed', res)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('推送 BibTeX 失败。', 'Failed to push BibTeX.')
  } finally {
    pushing.value = false
  }
}

async function copyCite() {
  if (!citeCommand.value) return
  try {
    await navigator.clipboard.writeText(citeCommand.value)
    copiedCite.value = true
    setTimeout(() => { copiedCite.value = false }, 1800)
  } catch { /* ignore */ }
}

function openTargetPaper() {
  const pid = result.value?.paper_id || selectedPaperId.value
  if (!pid) return
  close()
  void router.push(`/papers/${encodeURIComponent(pid)}`)
}

defineExpose({ open, close })
</script>

<template>
  <Teleport to="body">
    <dialog
      ref="dialogRef"
      class="project-dialog lit-push-dialog"
      aria-labelledby="lit-push-title"
      @cancel="pushing && $event.preventDefault()"
    >
      <StatusNotice v-if="error" :title="bi('推送引用未完成', 'Push to Paper Failed')" :message="error" @dismiss="error = ''" />

      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2 id="lit-push-title">{{ bi('推送 BibTeX 到协作论文', 'Push BibTeX to Paper') }}</h2>
          <p class="small muted">
            {{ targetLabel || bi(`已选 ${targetItemIds.length} 篇文献，幂等去重追加并实时同步协作者。`, `${targetItemIds.length} selected; idempotently merged and synced via Yjs.`) }}
          </p>
        </div>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="pushing" @click="close">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>

      <div class="lit-push-body">
        <div v-if="loadingPapers" class="ui-empty-inline">
          <p class="thinking-shimmer-text">{{ bi('正在加载可编辑论文…', 'Loading editable papers…') }}</p>
        </div>

        <div v-else-if="!editablePapers.length" class="ui-empty-inline">
          <p>{{ bi('暂无可写入的协作论文（需要拥有者或协作者权限）。', 'No editable collaborative papers available (owner or editor role required).') }}</p>
          <button type="button" class="button-primary" @click="close(); router.push('/papers')">
            {{ bi('前往论文协作创建论文', 'Go to Papers') }}
          </button>
        </div>

        <template v-else-if="result">
          <div class="lit-push-result">
            <span class="ui-pill ui-pill-success">{{ bi('同步完成', 'Synced') }}</span>
            <p class="lit-push-result-msg">{{ result.message }}</p>
            <div v-if="citeCommand" class="lit-push-cite-row">
              <code class="lit-push-cite-code">{{ citeCommand }}</code>
              <button type="button" class="button-secondary" @click="copyCite">
                {{ copiedCite ? bi('已复制', 'Copied') : bi('复制引用命令', 'Copy \\citep') }}
              </button>
            </div>
          </div>
        </template>

        <form v-else class="lit-push-form" @submit.prevent="submit">
          <div class="lit-push-field">
            <label>{{ bi('目标协作论文', 'Target Paper') }}</label>
            <UiSelect
              :model-value="selectedPaperId"
              :options="paperOptions"
              :aria-label="bi('选择目标协作论文', 'Select target paper')"
              @update:model-value="v => onPaperChange(String(v))"
            />
          </div>

          <div class="lit-push-field">
            <label>{{ bi('目标 .bib 文件', 'Target .bib File') }}</label>
            <UiSelect
              v-model="targetBibFile"
              :options="bibFileOptions"
              :aria-label="bi('选择目标 bib 文件', 'Select target .bib file')"
            />
          </div>

          <div class="lit-push-field">
            <label>{{ bi('期刊名格式', 'Journal Style') }}</label>
            <UiSelect
              v-model="journalStyle"
              :options="journalStyleOptions"
              :aria-label="bi('选择期刊名格式', 'Select journal style')"
            />
          </div>

          <label class="lit-push-check">
            <input v-model="includeAbstract" type="checkbox" />
            <span>{{ bi('包含摘要字段（默认精简以减小 .bib 体积）', 'Include abstract field (off by default to keep .bib concise)') }}</span>
          </label>
        </form>
      </div>

      <div class="dialog-actions">
        <button type="button" :disabled="pushing" @click="close">
          {{ result ? bi('关闭', 'Close') : bi('取消', 'Cancel') }}
        </button>
        <button v-if="result" type="button" class="button-primary" @click="openTargetPaper">
          {{ bi('打开论文查看 →', 'Open Paper →') }}
        </button>
        <button
          v-else-if="editablePapers.length"
          type="button"
          class="button-primary"
          :disabled="pushing || !selectedPaperId"
          @click="submit"
        >
          {{ pushing ? bi('推送中…', 'Pushing…') : bi('确认推送 BibTeX', 'Push BibTeX') }}
        </button>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.lit-push-dialog {
  width: min(520px, calc(100vw - 32px));
}
.lit-push-body {
  padding: 16px 22px;
}
.lit-push-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.lit-push-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.lit-push-field label {
  font-size: 13px;
  font-weight: 500;
  color: var(--ink);
}
.lit-push-check {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--muted);
  cursor: pointer;
}
.lit-push-result {
  display: flex;
  flex-direction: column;
  gap: 12px;
  align-items: flex-start;
}
.lit-push-result-msg {
  margin: 0;
  font-size: 14px;
  color: var(--ink);
  line-height: 1.6;
}
.lit-push-cite-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  flex-wrap: wrap;
}
.lit-push-cite-code {
  flex: 1;
  min-width: 180px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink);
  word-break: break-all;
}
</style>
