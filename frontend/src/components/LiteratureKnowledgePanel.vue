<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { knowledgeApi, originalContent } from '../api/knowledge'
import { literatureApi } from '../api/literature'
import type { LiteratureItem, LiteratureKnowledgeLinkItem } from '../types'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'

const props = defineProps<{
  item: LiteratureItem
}>()

const emit = defineEmits<{
  openPdf: [id: string, file: Blob]
  toast: [message: string]
  changed: []
  error: [message: string]
}>()

const { bi } = useI18n()
const router = useRouter()
const projectsStore = useProjects()

const opening = ref(false)
async function readLink(link: LiteratureKnowledgeLinkItem) {
  if (opening.value) return
  opening.value = true
  try {
    const document = await knowledgeApi.detail(link.project_id, link.document_id)
    const version = document.versions.find(v => v.id === link.version_id)
    if (!version || !version.content_available || version.media_type !== 'application/pdf') {
      throw new Error(bi('此版本暂无 PDF 原件。', 'No PDF available for this version.'))
    }
    const file = await originalContent(link.project_id, link.document_id, version)
    emit('openPdf', 'project:' + version.id, file)
  } catch (e) { emit('error', (e as Error).message) }
  finally { opening.value = false }
}
const links = ref<LiteratureKnowledgeLinkItem[]>([])
const unlinkingId = ref('')
const selectedProjectId = ref('')
const fileId = ref('')
const picker = ref<HTMLDialogElement>()
const linking = ref(false)
const projectOptions = computed<UiSelectOption<string>[]>(() =>
  projectsStore.customProjects.map(p => ({ value: p.id, label: p.name })),
)

async function loadLinks() {
  try {
    links.value = (await literatureApi.knowledgeLinks(props.item.id)).links || []
  } catch (e) { emit('error', (e as Error).message) }
}

async function chooseProject(id: string) {
  if (linking.value) return
  fileId.value = id
  selectedProjectId.value = ''
  try {
    await projectsStore.load(true)
    if (fileId.value !== id || !picker.value || picker.value.open) return
    picker.value.showModal()
  } catch (e) { emit('error', (e as Error).message) }
}
defineExpose({ chooseProject })

async function linkPdf() {
  if (linking.value || !selectedProjectId.value || !fileId.value) return
  linking.value = true
  try {
    const result = await literatureApi.linkPrivatePdf(props.item.id, fileId.value, selectedProjectId.value)
    projectsStore.invalidateProject(result.project_id)
    await closeDialogWithMotion(picker.value)
    emit('toast', bi('已关联项目', 'Project linked'))
    await loadLinks()
    emit('changed')
  } catch (e) {
    emit('error', (e as Error).message)
  } finally {
    linking.value = false
  }
}

async function unlink(linkId: string) {
  if (unlinkingId.value) return
  unlinkingId.value = linkId
  try {
    await literatureApi.deleteKnowledgeLink(props.item.id, linkId)
    links.value = links.value.filter(l => l.id !== linkId)
    emit('toast', bi('已解除关联，项目原文已保留', 'Unlinked, project PDF kept'))
    emit('changed')
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('解除关联失败。', 'Failed to unlink.'))
  } finally {
    unlinkingId.value = ''
  }
}

function openProject(link: { project_id: string; document_id?: string; version_id?: string | null }) {
  void router.push({
    path: '/workbench',
    query: {
      project: link.project_id,
      ...(link.document_id ? { document: link.document_id } : {}),
      ...(link.version_id ? { version: link.version_id } : {}),
    },
  })
}

onMounted(loadLinks)
</script>

<template>
  <section v-if="links.length" class="project-links">
    <h2>{{ bi('关联项目', 'Linked projects') }}</h2>
    <div v-for="link in links" :key="link.id" class="project-file">
      <strong>{{ link.project_name }}</strong>
      <span class="muted">{{ link.filename }}</span>
      <div class="ui-pill-list">
        <span v-if="link.page_count != null">{{ link.page_count }} {{ bi('页', 'pages') }}</span>
        <span class="ui-pill" :class="link.rag_indexed ? 'ui-pill-success' : 'ui-pill-neutral'">
          {{ link.rag_indexed ? bi('已索引', 'Indexed') : bi('待索引', 'Not indexed') }}
        </span>
        <span v-if="link.source_kind === 'arxiv_oa'">arXiv</span>
      </div>
      <div class="ui-pill-list">
        <button type="button" :disabled="opening" @click="readLink(link)">{{ bi('阅读 PDF', 'Read PDF') }}</button>
        <button type="button" @click="openProject(link)">{{ bi('项目分析', 'Analyze') }} →</button>
        <button
          type="button" :disabled="!!unlinkingId" :title="bi('保留项目原文', 'Keep the project file')"
          @click="unlink(link.id)"
        >
{{ bi('解除关联', 'Unlink') }}
</button>
      </div>
    </div>
  </section>
  <dialog ref="picker" class="catalog-modal-dialog" :aria-label="bi('关联项目', 'Link to project')" @cancel="linking && $event.preventDefault()">
    <form class="catalog-modal-body project-picker" @submit.prevent="linkPdf">
      <h2>{{ bi('关联项目', 'Link to project') }}</h2>
      <template v-if="projectOptions.length">
        <UiSelect
          v-model="selectedProjectId" :options="projectOptions" :disabled="linking"
          :aria-label="bi('科研项目', 'Research project')" :placeholder="bi('选择科研项目', 'Select a project')"
        />
      </template>
      <p v-else class="ui-empty-inline">{{ bi('暂无可关联的科研项目', 'No projects available') }}</p>
      <footer class="ui-pill-list">
        <button type="button" :disabled="linking" @click="closeDialogWithMotion(picker)">{{ bi('取消', 'Cancel') }}</button>
        <button v-if="projectOptions.length" class="button-primary" :disabled="!selectedProjectId || linking">
          {{ linking ? bi('正在关联', 'Linking') : bi('关联到项目知识库', 'Link to project library') }}
        </button>
        <RouterLink v-else to="/workbench">{{ bi('前往查询工作台', 'Open workbench') }} →</RouterLink>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.project-links, .project-file, .project-picker {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
}
.project-links { border-top: 1px solid var(--line); padding: var(--space-4) }
.project-links h2 { font-size: var(--r2-label); margin: 0 }
.project-file { gap: var(--space-2); overflow-wrap: anywhere }
.project-file + .project-file { padding-top: var(--space-3); border-top: 1px solid var(--line) }
footer { justify-content: flex-end }
</style>
