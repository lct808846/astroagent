<script setup lang="ts">
import ProjectImages from '../components/ProjectImages.vue'
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ProjectIcon from '../components/ProjectIcon.vue'
import ProjectSections from '../components/ProjectSections.vue'
import StatusNotice from '../components/StatusNotice.vue'
import { projectResources, resourceLink } from '../projectResources'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import type { ProjectDetail, ProjectSummary, Snapshot, Turn } from '../types'

const TableResultPanel = defineAsyncComponent(() => import('../components/TableResultPanel.vue'))
const PlotResultPanel = defineAsyncComponent(() => import('../components/PlotResultPanel.vue'))
const ComputeResultPanel = defineAsyncComponent(() => import('../components/ComputeResultPanel.vue'))
const ResultPanel = defineAsyncComponent(() => import('../components/ResultPanel.vue'))
const WorkspaceFileTree = defineAsyncComponent(() => import('../components/WorkspaceFileTree.vue'))
const SandboxTerminalPanel = defineAsyncComponent(() => import('../components/SandboxTerminalPanel.vue'))
const ProjectSchedulesPanel = defineAsyncComponent(() => import('../components/ProjectSchedulesPanel.vue'))

const props = defineProps<{ projectId: string }>()
const route = useRoute()
const router = useRouter()
const projects = useProjects()
const { bi } = useI18n()
const summary = ref<ProjectSummary | null>(null)
const detail = ref<ProjectDetail | null>(null)
const error = ref('')
const loadingDetail = ref(false)
const page = ref<HTMLElement>()
const preview = ref<Turn | null>(null)
const previewPane = ref<HTMLElement>()
const tools = computed(() => projectResources(summary.value))
const current = computed(() => tools.value.find(t => t.id === route.params.resource) ?? tools.value[0])
const category = computed(() => current.value.id)
const item = computed(() => typeof route.query.item === 'string' ? route.query.item : undefined)
const run = computed(() => typeof route.query.run === 'string' ? route.query.run : undefined)
let generation = 0

function report(reason: unknown) {
  error.value = reason instanceof Error ? reason.message : bi('无法读取项目资源。', 'Could not load project resources.')
}

async function loadSummary(token: number) {
  try {
    const value = await projects.loadSummary(props.projectId, true)
    if (token !== generation) return
    summary.value = value
    projects.setActiveProject(props.projectId)
  } catch (reason) {
    if (token === generation) report(reason)
  }
}

watch(category, async id => {
  const token = ++generation
  detail.value = null
  preview.value = null
  error.value = ''
  if (page.value) page.value.scrollTop = 0
  void loadSummary(token)
  loadingDetail.value = id === 'knowledge' || id === 'snapshots'
  if (id !== 'knowledge' && id !== 'snapshots') return
  try {
    const value = await projects.loadDetail(props.projectId, true)
    if (token === generation) detail.value = value
  } catch (reason) {
    if (token === generation) report(reason)
  } finally {
    if (token === generation) loadingDetail.value = false
  }
}, { immediate: true })

onBeforeUnmount(() => {
  generation++
  projects.invalidateProject(props.projectId)
})

function select(id?: string, runId?: string) {
  void router.replace({ path: route.path, query: { item: id, run: runId } })
}

function updated(value: ProjectDetail) {
  detail.value = value
  preview.value = null
  void loadSummary(generation)
}

watch(item, () => { preview.value = null })
async function inspect(snapshot: Snapshot) {
  preview.value = {
    conversation_id: snapshot.project_id, turn_id: snapshot.id, client_request_id: snapshot.id,
    revision: 1, message: snapshot.name, received_at: snapshot.created_at,
    execution_status: 'completed', trace_status: 'not_recorded', response: snapshot.response,
  }
  await nextTick()
  previewPane.value?.focus({ preventScroll: true })
  previewPane.value?.scrollIntoView({ block: 'start' })
}
</script>

<template>
  <div ref="page" class="resource-page">
    <StatusNotice v-model:message="error" />
    <div class="resource-layout">
      <header>
        <RouterLink class="button-secondary resource-back" :to="'/projects/' + projectId">
          <ProjectIcon name="arrow" />{{ bi('返回项目概览', 'Back to project') }}
        </RouterLink>
        <strong>{{ summary?.project.name }}</strong>
      </header>
      <nav :aria-label="bi('项目资源', 'Project resources')">
        <RouterLink
v-for="tool in tools" :key="tool.id" :to="resourceLink(projectId, tool.id)"
          :class="{ chosen: category === tool.id }">
          <ProjectIcon :name="tool.icon" />
          {{ tool.label }}
          <small>{{ tool.count ?? '–' }}</small>
        </RouterLink>
      </nav>
      <section :key="category" class="resource-body" aria-labelledby="resource-title">
        <h2 id="resource-title"><ProjectIcon :name="current.icon" />{{ current.label }}</h2>
        <div v-if="category === 'workspace'" class="resource-workspace-stack">
          <WorkspaceFileTree scope-kind="project" :scope-id="projectId" />
          <SandboxTerminalPanel scope-kind="project" :scope-id="projectId" />
        </div>
        <ProjectImages v-else-if="category === 'images'" :project-id="projectId" @changed="loadSummary(generation)" />
        <ProjectSchedulesPanel v-else-if="category === 'schedules'" :project-id="projectId" @changed="loadSummary(generation)" />
        <TableResultPanel
v-else-if="category === 'tables'" project-page :project-id="projectId" :dataset-id="item"
          :run-id="run" @select-dataset="select($event)" @select-run="select(undefined, $event)"
          @changed="loadSummary(generation)" />
        <PlotResultPanel
v-else-if="category === 'plot'" :project-id="projectId"
          :run-id="item" @select-run="select($event)" />
        <ComputeResultPanel
v-else-if="category === 'compute'" :project-id="projectId"
          :task-id="item" @select-task="select($event)" @changed="loadSummary(generation)" />
        <div v-else-if="category === 'papers'" class="resource-papers-stack">
          <p class="ui-empty-inline" style="text-align: left;">
            {{ bi('该科研项目关联的论文会展示在这里。点击下方按钮进入论文协作模块查看与管理。', 'Papers linked to this project are listed in the collaboration module.') }}
          </p>
          <RouterLink class="button-primary resource-papers-link" :to="`/papers?project=${encodeURIComponent(projectId)}`">
            {{ bi('打开论文协作', 'Open Papers') }} ↗
          </RouterLink>
        </div>
        <ProjectSections
v-else-if="detail && (category === 'knowledge' || category === 'snapshots')" :project="detail" :resource="category"
          :tab="category === 'knowledge' ? 'data' : 'experiments'" :prompt-delete="false"
          :snapshot-id="category === 'snapshots' ? item : undefined"
          @updated="updated" @snapshot-selected="select($event)" @inspect-snapshot="inspect" />
        <p v-else-if="loadingDetail" class="ui-empty-inline" role="status">{{ bi('正在读取资源…', 'Loading resources…') }}</p>
        <div v-if="preview" id="snapshot-preview" ref="previewPane" class="workflow-results" tabindex="-1">
          <ResultPanel
:key="preview.turn_id" :turn="preview" :turns="[]" historical dismissible
            :heading="preview.message" :project-id="projectId" focus-kind="turn"
            :artifact-path="'/api/v1/projects/' + projectId + '/snapshots/' + preview.turn_id + '/artifacts'"
            @close="preview = null" />
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.resource-page {
  --gutter: clamp(12px, 1.65cqi, 22px);
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  scrollbar-gutter: stable both-edges;
  container: project-page / inline-size;
  padding: clamp(12px, 2.4vw, 38px);
}
.resource-layout {
  display: grid;
  grid-template-columns: 192px minmax(0, 1fr);
  gap: var(--space-5) clamp(20px, 3cqi, 44px);
  align-items: start;
  max-width: 1240px;
  margin: auto;
}
header, a, h2 { display: flex; align-items: center; gap: 10px; }
header {
  grid-column: 1 / -1;
  border-bottom: 1px solid var(--line-strong);
  padding-bottom: var(--space-4);
}
header strong {
  border-left: 1px solid var(--line-strong);
  padding-left: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.resource-back {
  flex: none;
  gap: 6px;
  min-height: 36px;
  padding: 0 13px 0 10px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-control);
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
}
.resource-back .project-icon {
  width: 16px;
  height: 16px;
  color: var(--accent);
  transform: rotate(180deg);
}
.resource-back:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
@media (pointer: coarse) {
  .resource-back { min-height: 44px; }
}
a { text-decoration: none; color: var(--ink); font-size: 14px; }
nav { display: grid; gap: 6px; position: sticky; top: 0; }
nav a { padding: 14px; border-radius: var(--radius-control); }
nav a:hover { background: var(--surface-subtle); }
nav a.chosen {
  color: var(--accent);
  font-weight: 650;
  background: var(--accent-soft);
}
small { margin-left: auto; font-variant-numeric: tabular-nums; color: var(--muted); }
h2 { margin: 8px 0 var(--space-4); font-size: 21px; }
h2 .project-icon { color: var(--accent); width: 23px; height: 23px; }
.resource-body {
  min-width: 0;
  --plot-preview-height: clamp(320px, 58dvh, 760px);
}
.resource-workspace-stack {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.resource-papers-stack {
  display: grid;
  gap: 16px;
  justify-items: start;
}
.resource-papers-link {
  text-decoration: none;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.workflow-results { margin-top: var(--space-4); border: 0; background: transparent; }
.workflow-results :deep(.results-panel) { display: block; }
.resource-body :deep(:is(.compute-empty-card, .plot-empty-card, .table-result-panel > .ui-empty-inline)) {
  padding: clamp(28px, 6cqi, 72px) var(--space-4);
  text-align: center;
}
@container project-page (max-width: 900px) {
  .resource-layout { grid-template-columns: minmax(0, 1fr); gap: 12px; }
  nav { position: static; grid-template-columns: repeat(auto-fit, minmax(92px, 1fr)); gap: 4px; }
  nav a { flex-direction: column; padding: 10px 4px; font-size: 12px; text-align: center; gap: 4px; }
  small { margin: 0; }
}
@media (prefers-reduced-motion: no-preference) {
  :root:not([data-motion="reduced"]) .resource-back {
    transition: background-color 160ms, border-color 160ms, color 160ms, transform 140ms var(--ease-out);
  }
  :root:not([data-motion="reduced"]) .resource-back:active { transform: scale(.98); }
  :root:not([data-motion="reduced"]) .resource-body { animation: resource-enter 200ms ease-out; }
  :root:not([data-motion="reduced"]) nav a { transition: background 160ms, color 160ms; }
}
@keyframes resource-enter {
  from { opacity: 0; transform: translateY(5px); }
}
</style>
