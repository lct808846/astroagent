<script setup lang="ts">
import { BRAND } from '../i18n/brand'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, ref } from 'vue'
import StatusNotice from './StatusNotice.vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'
import {
  papersApi,
  type PaperDetail,
  type PaperImportInspectResponse,
  type PaperTemplateInfo,
} from '../api/papers'
import { useI18n } from '../stores/locale'
import { usePaperSettings } from '../stores/paperSettings'
import { useProjects } from '../stores/projects'

const props = defineProps<{
  templates: PaperTemplateInfo[]
  defaultProjectId?: string
}>()

const emit = defineEmits<{
  created: [detail: PaperDetail]
}>()

const { bi, locale } = useI18n()
const projectsStore = useProjects()

const dialogRef = ref<HTMLDialogElement | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)

const mode = ref<'template' | 'zip'>('template')
const selectedTemplate = ref('aa')
const title = ref('')
const description = ref('')
const projectId = ref('')
const busy = ref(false)
const inspecting = ref(false)
const dragging = ref(false)
const error = ref('')

const zipFile = ref<File | null>(null)
const inspectResult = ref<PaperImportInspectResponse | null>(null)
const selectedMainFile = ref('')

const templateOptions = computed<UiSelectOption<string>[]>(() =>
  props.templates.map(tpl => ({
    value: tpl.key,
    label: `${locale.value === 'zh-CN' ? tpl.name : tpl.name_en} (${tpl.badge})`,
  })),
)

const activeTemplate = computed(
  () => props.templates.find(tpl => tpl.key === selectedTemplate.value) || props.templates[0] || null,
)

const projectOptions = computed<UiSelectOption<string>[]>(() => [
  { value: '', label: bi('不关联科研项目（仅保存在论文空间）', 'No linked project (Paper workspace only)') },
  ...projectsStore.customProjects.map(p => ({ value: p.id, label: p.name })),
])

const canSubmit = computed(() => {
  if (busy.value || inspecting.value) return false
  if (mode.value === 'template') return Boolean(selectedTemplate.value)
  return Boolean(zipFile.value && inspectResult.value && selectedMainFile.value)
})

async function open(
  initialMode: 'template' | 'zip' = 'template',
  initialProjectId = '',
  initialTemplateKey = '',
) {
  mode.value = initialMode
  const preferred = usePaperSettings().settings.defaultTemplate
  selectedTemplate.value = initialTemplateKey || props.templates.find(tpl => tpl.key === preferred)?.key || props.templates[0]?.key || preferred
  title.value = ''
  description.value = ''
  projectId.value = initialProjectId || props.defaultProjectId || ''
  zipFile.value = null
  inspectResult.value = null
  selectedMainFile.value = ''
  error.value = ''
  void projectsStore.load().catch(() => undefined)
  await nextTick()
  dialogRef.value?.showModal()
}

function close() {
  if (busy.value) return
  void closeDialogWithMotion(dialogRef.value)
}

async function handleZipSelect(file: File | null) {
  if (!file) return
  error.value = ''
  inspecting.value = true
  zipFile.value = file
  inspectResult.value = null
  selectedMainFile.value = ''
  try {
    const res = await papersApi.inspectZip(file)
    inspectResult.value = res
    selectedMainFile.value = res.recommended_main_file
    if (!title.value.trim()) {
      title.value = res.suggested_title
    }
  } catch (err) {
    zipFile.value = null
    error.value = err instanceof Error ? err.message : bi('论文模板压缩包解析失败。', 'Failed to inspect archive.')
  } finally {
    inspecting.value = false
  }
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0] || null
  input.value = ''
  void handleZipSelect(file)
}

function onDrop(event: DragEvent) {
  dragging.value = false
  const file = event.dataTransfer?.files?.[0] || null
  void handleZipSelect(file)
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`
}

async function submit() {
  if (!canSubmit.value) return
  busy.value = true
  error.value = ''
  try {
    let created: PaperDetail
    if (mode.value === 'template') {
      created = await papersApi.createFromTemplate({
        title: title.value.trim(),
        description: description.value.trim(),
        template_key: selectedTemplate.value,
        project_id: projectId.value || null,
      })
    } else {
      if (!zipFile.value) return
      created = await papersApi.importZip({
        file: zipFile.value,
        title: title.value.trim(),
        description: description.value.trim(),
        main_file: selectedMainFile.value,
        project_id: projectId.value || null,
      })
    }
    dialogRef.value?.close()
    emit('created', created)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('创建论文失败，请稍后重试。', 'Failed to create paper.')
  } finally {
    busy.value = false
  }
}

defineExpose({ open, close })
</script>

<template>
  <dialog ref="dialogRef" class="project-dialog paper-modal-dialog paper-create-dialog" @cancel="busy && $event.preventDefault()">
    <StatusNotice v-if="error" :title="bi('创建论文未完成', 'Paper Creation Failed')" :message="error" @dismiss="error = ''" />

    <div class="dialog-header">
      <div class="dialog-header-copy">
        <h2>{{ bi('新建或导入 LaTeX 论文', 'New or Import LaTeX Paper') }}</h2>
        <p class="small muted">{{ bi(`论文默认私密保存，后续可按 ${BRAND.productName} 账号私密邀请导师批阅或学生共写。`, 'Papers are private by default. Invite advisors or co-authors privately by Firmament account.') }}</p>
      </div>
      <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="busy" @click="close">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
      </button>
    </div>

    <form class="paper-modal-body" @submit.prevent="submit">
      <div class="ui-segmented paper-mode-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          :aria-selected="mode === 'template'"
          :class="{ active: mode === 'template' }"
          @click="mode = 'template'"
        >
          {{ bi('从内置模板新建', 'Built-in Template') }}
        </button>
        <button
          type="button"
          role="tab"
          :aria-selected="mode === 'zip'"
          :class="{ active: mode === 'zip' }"
          @click="mode = 'zip'"
        >
          {{ bi('手动导入模板', 'Import Template') }}
        </button>
      </div>

      <div v-if="mode === 'template'" class="paper-template-picker">
        <div class="paper-field">
          <span class="paper-field-label">{{ bi('期刊 / 论文模板', 'Journal / Paper Template') }}</span>
          <UiSelect
            v-model="selectedTemplate"
            :options="templateOptions"
            :aria-label="bi('选择论文模板', 'Select paper template')"
          />
        </div>

        <div v-if="activeTemplate" class="paper-template-summary">
          <div class="paper-template-summary-top">
            <span class="ui-pill ui-pill-accent">{{ activeTemplate.badge }}</span>
            <span class="ui-pill ui-pill-mono">{{ activeTemplate.main_file }}</span>
            <span class="small muted">{{ bi(`含 ${activeTemplate.files.length} 个模板文件`, `${activeTemplate.files.length} starter files`) }}</span>
          </div>
          <p class="small muted">{{ locale === 'zh-CN' ? activeTemplate.description : activeTemplate.description_en }}</p>
        </div>
      </div>

      <div v-else class="paper-zip-section">
        <input
          ref="fileInputRef"
          type="file"
          accept=".zip,.tar,.tar.gz,.tgz,.tar.bz2,.tar.xz,.7z,application/zip,application/x-tar,application/x-7z-compressed"
          class="sr-only"
          @change="onFileChange"
        />
        <div
          class="paper-zip-dropzone"
          :class="{ 'is-dragging': dragging, 'has-result': !!inspectResult }"
          @dragover.prevent="dragging = true"
          @dragleave="dragging = false"
          @drop.prevent="onDrop"
          @click="fileInputRef?.click()"
        >
          <div class="paper-zip-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12" /></svg>
          </div>
          <div class="paper-zip-copy">
            <b v-if="inspecting">{{ bi('正在校验压缩包结构与候选主文件…', 'Validating archive and detecting main .tex…') }}</b>
            <b v-else-if="zipFile">{{ zipFile.name }}</b>
            <b v-else>{{ bi('点击选择或拖拽论文模板压缩包', 'Click or drop a paper template archive') }}</b>
            <p class="small muted">
              {{ bi('支持 .zip / .tar / .tar.gz / .tgz / .tar.bz2 / .tar.xz / .7z 压缩包；内含 .tex / .bib / .cls / .sty / .bst 与图片/PDF，自动校验路径、文件数与解压大小上限。', 'Supports .zip / .tar / .tar.gz / .tgz / .tar.bz2 / .tar.xz / .7z archives containing .tex, .bib, .cls, .sty, .bst, figures/PDFs, with strict path, count, and size checks.') }}
            </p>
          </div>
        </div>

        <div v-if="inspectResult" class="paper-inspect-box">
          <div class="paper-inspect-summary">
            <span class="ui-pill ui-pill-success">{{ bi('安全校验通过', 'Validated') }}</span>
            <span class="ui-pill ui-pill-mono">{{ inspectResult.total_files }} {{ bi('个文件', 'files') }}</span>
            <span class="ui-pill ui-pill-mono">{{ formatBytes(inspectResult.total_bytes) }}</span>
          </div>

          <p v-for="warn in inspectResult.warnings" :key="warn" class="notice paper-inspect-warn">{{ warn }}</p>

          <div class="paper-inspect-block">
            <label class="paper-field-label">{{ bi('确认编译主入口 (.tex)', 'Confirm Main Compile Entry (.tex)') }}</label>
            <div class="paper-candidate-list">
              <button
                v-for="cand in inspectResult.candidate_main_files"
                :key="cand"
                type="button"
                class="paper-candidate-chip"
                :class="{ active: selectedMainFile === cand }"
                @click="selectedMainFile = cand"
              >
                <span class="paper-radio-dot" aria-hidden="true" />
                <span class="mono">{{ cand }}</span>
                <span v-if="cand === inspectResult.recommended_main_file" class="ui-pill ui-pill-accent">{{ bi('推荐', 'Recommended') }}</span>
              </button>
            </div>
          </div>

          <div class="paper-inspect-block">
            <span class="paper-field-label">{{ bi('目录预览', 'Directory Preview') }}</span>
            <ul class="paper-inspect-tree">
              <li v-for="entry in inspectResult.entries" :key="entry.path">
                <span class="mono">{{ entry.path }}</span>
                <span class="small muted">{{ formatBytes(entry.size_bytes) }}</span>
              </li>
            </ul>
          </div>
        </div>
      </div>

      <div class="paper-form-grid">
        <label class="paper-field">
          <span class="paper-field-label">
            {{ bi('论文标题', 'Paper Title') }}
            <span class="small muted">{{ bi('（可选，留空将自动按模板命名）', '(Optional — auto-named if left blank)') }}</span>
          </span>
          <input
            v-model="title"
            type="text"
            maxlength="160"
            :placeholder="bi('留空自动命名，或输入如：Gaia DR4 疏散星团成员证认与动力学研究', 'Leave blank to auto-name, or enter a manuscript title…')"
          />
        </label>

        <div class="paper-field">
          <span class="paper-field-label">{{ bi('关联科研项目（仅自己可见）', 'Linked Research Project (Private to Owner)') }}</span>
          <UiSelect v-model="projectId" :options="projectOptions" :aria-label="bi('选择关联科研项目', 'Select linked research project')" />
        </div>

        <label class="paper-field">
          <span class="paper-field-label">{{ bi('简介或备注（可选）', 'Summary / Notes (Optional)') }}</span>
          <textarea
            v-model="description"
            rows="2"
            maxlength="1000"
            :placeholder="bi('记录投稿期刊、截止时间或审阅重点…', 'Target journal, deadline, or review focus…')"
          />
        </label>
      </div>

      <div class="dialog-actions">
        <button type="button" :disabled="busy" @click="close">{{ bi('取消', 'Cancel') }}</button>
        <button type="submit" class="button-primary" :disabled="!canSubmit">
          {{ busy ? bi('正在创建…', 'Creating…') : mode === 'template' ? bi('创建论文', 'Create Paper') : bi('确认导入并打开', 'Import & Open') }}
        </button>
      </div>
    </form>
  </dialog>
</template>
