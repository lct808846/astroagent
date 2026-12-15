<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ProjectSections, { normalizeProjectTab, type CanonicalProjectTab, type ProjectTab } from '../components/ProjectSections.vue'
import ProjectIcon from '../components/ProjectIcon.vue'
import ProjectSky from '../components/ProjectSky.vue'
import StatusNotice from '../components/StatusNotice.vue'
import { projectResources, resourceLink } from '../projectResources'
import { memoryScopeLabel } from '../i18n/projectMemory'
import { useI18n } from '../stores/locale'
import { useProjects } from '../stores/projects'
import { useWorkbench } from '../stores/workbench'
import type { ProjectDetail, ProjectSummary, Snapshot } from '../types'

const props = defineProps<{ projectId: string }>()
defineEmits<{ start: []; deleted: [id: string]; 'inspect-snapshot': [item: Snapshot] }>()

const projects = useProjects()
const workbench = useWorkbench()
const route = useRoute()
const router = useRouter()
const { bi, intlLocale } = useI18n()

const summary = ref<ProjectSummary | null>(null)
const detail = ref<ProjectDetail | null>(null)
const loading = ref(true)
const loadingDetail = ref(false)
const busy = ref(false)
const error = ref('')
const search = ref('')
const page = ref<HTMLElement | null>(null)
const date = computed(() => new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium' }))

const tabs = computed<readonly { id: CanonicalProjectTab; label: string }[]>(() => [
  { id: 'overview', label: bi('概览', 'Overview') },
  { id: 'chats', label: bi('对话', 'Chats') },
  { id: 'data', label: bi('资料与数据', 'Data') },
  { id: 'experiments', label: bi('实验与成果', 'Results') },
  { id: 'settings', label: bi('设置', 'Settings') },
])

const snapshotId = computed(() => typeof route.query.snapshot === 'string' ? route.query.snapshot : undefined)
const tab = computed<CanonicalProjectTab>(() => {
  if (snapshotId.value) return 'experiments'
  if (route.query.confirm === 'delete') return 'settings'
  return normalizeProjectTab(route.query.manage)
})

const editingSettings = computed(() =>
  tab.value === 'settings' && route.query.edit === 'research' && route.query.confirm !== 'delete',
)

function setEditingSettings(edit: boolean) {
  const location = {
    path: `/projects/${props.projectId}`,
    query: { manage: 'settings', edit: edit ? 'research' : undefined },
  }
  if (edit) void router.push(location)
  else if (editingSettings.value) void router.replace(location)
}

function showTab(next: ProjectTab, snapshot?: string) {
  const canonical = normalizeProjectTab(next)
  void router.push({
    path: `/projects/${props.projectId}`,
    query: {
      manage: canonical === 'overview' ? undefined : canonical,
      snapshot,
    },
  })
}

watch([tab, editingSettings], () => {
  if (page.value) page.value.scrollTop = 0
  if (tab.value !== 'overview' && !detail.value) {
    void ensureDetail()
  }
})

async function duplicateSettings() {
  const item = detail.value
  if (!item || busy.value) return
  busy.value = true
  try {
    const copy = await projects.create(item.name.slice(0, 90) + bi(' 副本', ' copy'), item.description || '', {
      instructions: item.instructions_needs_review ? '' : item.instructions,
      memory_scope: item.memory_scope,
    })
    await router.push('/projects/' + copy.id)
  } catch (err) {
    error.value = err instanceof Error ? err.message : bi('复制失败','Copy failed')
  } finally { busy.value = false }
}
const projectHeader = computed(() => detail.value || summary.value?.project || null)
const activeIndex = computed(() => tabs.value.findIndex(item => item.id === tab.value))
const canStart = computed(() => !busy.value && !workbench.running && !workbench.creating && !workbench.disconnectedRequest)

const chats = computed(() => {
  const pid = props.projectId
  return workbench.conversations
    .filter(chat => projects.memberships[chat.id] === pid)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
})

const visibleChats = computed(() => {
  const term = search.value.trim().toLowerCase()
  return term ? chats.value.filter(chat => chat.title.toLowerCase().includes(term)) : chats.value.slice(0, 6)
})

const recentOutputs = computed(() => (summary.value?.recent_outputs || []).slice(0, 6))

const tools = computed(() => projectResources(summary.value))

// Wait for the lazy detail view before following a resource link.
watch([() => route.hash, () => !!detail.value, loading], ([hash, ready, pending]) => {
  if (!ready || pending || !['#knowledge', '#snapshots'].includes(hash)) return
  const target = page.value?.querySelector<HTMLElement>(hash)
  target?.focus({ preventScroll: true })
  target?.scrollIntoView({ block: 'nearest' })
}, { flush: 'post' })

let disposed = false
onBeforeUnmount(() => { disposed = true })

async function ensureDetail(force = false) {
  if (loadingDetail.value && !force) return
  loadingDetail.value = true
  try {
    const loaded = await projects.loadDetail(props.projectId, force)
    if (disposed) return
    detail.value = loaded
  } catch (reason) {
    if (!disposed) error.value = reason instanceof Error ? reason.message : bi('无法读取项目详情。', 'Unable to load project details.')
  } finally {
    if (!disposed) loadingDetail.value = false
  }
}

async function handleUpdated(nextDetail: ProjectDetail) {
  detail.value = nextDetail
  try {
    const freshSummary = await projects.loadSummary(props.projectId, true)
    if (!disposed) summary.value = freshSummary
  } catch (reason) {
    if (!disposed) error.value = reason instanceof Error ? reason.message : bi('无法更新项目概览。', 'Unable to update project overview.')
  }
}

function outputRoute(item: Record<string, unknown>) {
  const kind = String(item.kind || '')
  const id = String(item.id || '')
  if (kind === 'table') return resourceLink(props.projectId, 'tables', id)
  if (kind === 'plot') return resourceLink(props.projectId, 'plot', id)
  if (kind === 'compute') return resourceLink(props.projectId, 'compute', id)
  if (kind === 'snapshot') return resourceLink(props.projectId, 'snapshots', id)
  return { path: `/projects/${props.projectId}`, query: { manage: 'experiments' } }
}

function outputKindLabel(kind: unknown) {
  const k = String(kind || '')
  if (k === 'table') return bi('数据表', 'Table')
  if (k === 'plot') return bi('绘图', 'Plot')
  if (k === 'compute') return bi('模拟', 'Compute')
  if (k === 'snapshot') return bi('快照', 'Snapshot')
  return k || bi('成果', 'Output')
}

onMounted(async () => {
  try {
    const [loadedSummary] = await Promise.all([
      projects.loadSummary(props.projectId),
      projects.load(),
    ])
    if (disposed) return
    summary.value = loadedSummary
    projects.setActiveProject(loadedSummary.project.id)
    if (tab.value !== 'overview') {
      await ensureDetail()
    }
  } catch (reason) {
    if (!disposed) {
      error.value = reason instanceof Error ? reason.message : bi('无法读取项目。', 'Unable to load project.')
    }
  } finally {
    if (!disposed) loading.value = false
  }
})
</script>

<template>
  <div ref="page" class="project-view" :aria-busy="loading || busy || loadingDetail">
    <StatusNotice v-model:message="error" />
    <p v-if="loading" class="ui-empty-inline" role="status">{{ bi('正在读取项目…', 'Loading project…') }}</p>
    <div v-else-if="projectHeader" class="overview-content">
      <div class="overview-mast">
        <header class="overview-heading">
          <ProjectSky />
          <div class="overview-title">
            <h2>{{ projectHeader.name }}</h2>
            <p v-if="projectHeader.description" class="overview-subtitle" :title="projectHeader.description">
              {{ projectHeader.description }}
            </p>
            <div class="overview-meta">
              <time :datetime="projectHeader.created_at">
                <ProjectIcon name="calendar" />{{ bi('创建于', 'Created') }} {{ date.format(new Date(projectHeader.created_at)) }}
              </time>
              <span>
                <ProjectIcon name="memory" />
                {{ memoryScopeLabel(projectHeader.memory_scope) }}
              </span>
              <span v-if="summary?.pending_memory_candidates">
                {{ bi(`${summary.pending_memory_candidates} 条待确认记忆`, `${summary.pending_memory_candidates} pending memories`) }}
              </span>
            </div>
            <details v-if="projectHeader.provenance === 'imported_unverified'" class="import-notice">
              <summary>{{ bi('导入来源未认证', 'Unverified import') }}</summary>
              {{ bi('归档哈希只验证包内完整性。导入时未重新执行历史查询。', 'Archive hashes only verify package integrity. Historical queries were not rerun on import.') }}
            </details>
            <div class="overview-actions">
              <button type="button" class="button-primary" :disabled="!canStart" @click="$emit('start')">
                <ProjectIcon name="add" />{{ bi('新建对话', 'New chat') }}
              </button>
              <button v-if="detail && tab === 'settings'" type="button" class="button-secondary" :disabled="busy" @click="duplicateSettings">{{ bi('复制项目设置为新项目','Create from settings') }}</button>
              <RouterLink class="button-secondary" :to="{ path: '/papers', query: { project: projectId } }">
                <ProjectIcon name="paper" />{{ bi('论文协作', 'Papers') }}
              </RouterLink>
            </div>
          </div>
        </header>
        <nav class="project-section-nav" :aria-label="bi('项目栏目', 'Project sections')" :style="{ '--index': activeIndex, '--columns': tabs.length }">
          <button
            v-for="item in tabs"
            :key="item.id"
            type="button"
            :aria-pressed="tab === item.id"
            :disabled="busy"
            @click="showTab(item.id)"
          >
            <ProjectIcon :name="item.id" />{{ item.label }}
          </button>
        </nav>
      </div>

      <div v-if="tab === 'overview'" class="overview-grid">
        <div class="overview-column">
          <section class="ui-card overview-chats">
            <div class="ui-card-head">
              <h3 class="ui-card-title"><ProjectIcon name="clock" />{{ bi('最近对话', 'Recent chats') }} <small>{{ chats.length }}</small></h3>
              <button class="text-action" type="button" @click="showTab('chats')">
                {{ bi('全部对话', 'All chats') }}<ProjectIcon name="next" />
              </button>
            </div>
            <label v-if="chats.length > 1 || search" class="chat-search">
              <ProjectIcon name="search" />
              <input v-model="search" type="search" :aria-label="bi('搜索对话标题', 'Search chat titles')" :placeholder="bi('搜索对话标题', 'Search chat titles')">
            </label>
            <div v-if="visibleChats.length" class="chat-list">
              <RouterLink
                v-for="chat in visibleChats"
                :key="chat.id"
                class="overview-chat"
                :class="{ latest: chat.id === chats[0]?.id }"
                :to="'/conversations/' + chat.id"
                @pointerenter="workbench.prefetch(chat.id)"
              >
                <ProjectIcon name="chats" />
                <span class="chat-caption">
                  <b :title="chat.title">{{ chat.title }}</b>
                  <time :datetime="chat.updated_at">{{ date.format(new Date(chat.updated_at)) }}</time>
                </span>
                <span v-if="chat.id === chats[0]?.id" class="resume">{{ bi('继续对话', 'Resume') }}</span>
                <ProjectIcon name="arrow" />
              </RouterLink>
            </div>
            <div v-else class="ui-empty-inline">
              <p>{{ search.trim() ? bi('没有匹配的对话', 'No matching chats') : bi('项目中还没有对话', 'No chats in this project yet') }}</p>
              <button v-if="search.trim()" type="button" class="text-action" @click="search = ''">{{ bi('清除搜索', 'Clear search') }}</button>
            </div>
            <div v-if="summary?.last_progress || summary?.next_step" class="project-progress">
              <p v-if="summary.last_progress"><b>{{ bi('进展', 'Progress') }}</b> {{ summary.last_progress }}</p>
              <p v-if="summary.next_step"><b>{{ bi('下一步', 'Next step') }}</b> {{ summary.next_step }}</p>
            </div>
          </section>
        </div>

        <div class="overview-column">
          <section class="ui-card overview-resources">
            <div class="ui-card-head">
              <h3 class="ui-card-title"><ProjectIcon name="overview" />{{ bi('项目资源', 'Project resources') }}</h3>
              <button class="text-action" type="button" @click="showTab('experiments')">
                {{ bi('实验台账', 'Experiment log') }}<ProjectIcon name="next" />
              </button>
            </div>
            <div class="overview-tools">
              <RouterLink v-for="tool in tools" :key="tool.icon" class="tool" :class="'tool-' + tool.icon" :to="resourceLink(projectId, tool.id)">
                <span class="tool-symbol"><ProjectIcon :name="tool.icon" /></span>
                <span>{{ tool.label }} <small>{{ tool.count ?? 0 }}</small></span>
              </RouterLink>
            </div>
          </section>
          <section v-if="recentOutputs.length" class="ui-card overview-outputs">
            <h3 class="ui-card-title"><ProjectIcon name="orbit" />{{ bi('最近成果', 'Recent results') }}</h3>
            <div>
              <RouterLink v-for="out in recentOutputs" :key="String(out.kind) + String(out.id)" class="output-row" :to="outputRoute(out)">
                <span class="ui-pill ui-pill-neutral">{{ outputKindLabel(out.kind) }}</span>
                <span :title="String(out.title || out.name || '')">{{ String(out.title || out.name || out.id || '') }}</span>
                <ProjectIcon name="arrow" />
              </RouterLink>
            </div>
          </section>
        </div>
      </div>

      <p v-else-if="loadingDetail && !detail" class="ui-empty-inline" role="status">
        {{ bi('正在读取项目详细记录…', 'Loading project details…') }}
      </p>

      <ProjectSections
        v-else-if="detail"
        :project="detail"
        :tab="tab"
        :editing-settings="editingSettings"
        :snapshot-id="snapshotId"
        :prompt-delete="tab === 'settings' && route.query.confirm === 'delete'"
        @edit-settings="setEditingSettings"
        @delete-prompted="showTab('settings')"
        @updated="handleUpdated"
        @busy="busy = $event"
        @deleted="$emit('deleted', $event)"
        @snapshot-selected="showTab('experiments', $event)"
        @inspect-snapshot="$emit('inspect-snapshot', $event)"
      />
    </div>
    <RouterLink v-else to="/workbench">{{ bi('返回工作台', 'Back to workbench') }}</RouterLink>
  </div>
</template>

<style scoped>
.project-view {
  container: project-page / inline-size;
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow: auto;
  scrollbar-gutter: stable both-edges;
  padding: clamp(12px, 2.4vw, 38px);
  scroll-padding: var(--space-4);
}
.overview-content {
  --gutter: clamp(12px, 1.65cqi, 22px);
  max-width: 1240px;
  margin-inline: auto;
  padding-bottom: var(--gutter);
}
.overview-mast {
  margin-bottom: var(--gutter);
  border-radius: calc(var(--radius-card) + 6px);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}
.overview-heading {
  isolation: isolate;
  position: relative;
  display: flex;
  align-items: center;
  overflow: hidden;
  padding: clamp(24px, 3cqi, 40px) clamp(22px, 4cqi, 52px);
  min-height: clamp(222px, 22cqi, 276px);
  background: #081931;
  color: white;
}
.overview-heading::after {
  content: "";
  position: absolute;
  inset: 0;
  background: linear-gradient(95deg, #071a30ed, #071a30bd 33%, #071a301a 67%, transparent 83%);
  pointer-events: none;
}
.overview-title {
  position: relative;
  z-index: 1;
  width: 62%;
  overflow-wrap: anywhere;
  text-shadow: 0 2px 7px #03101a70;
}
.overview-title h2 {
  color: inherit;
  font-size: clamp(28px, 3.4cqi, 42px);
  font-weight: 650;
  line-height: 1.25;
  margin: 0;
}
.overview-subtitle {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin: 8px 0 0;
  line-height: 1.6;
  font-size: 14px;
}
.overview-meta, .overview-meta > *, .overview-actions, .overview-actions > * {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
}
.overview-meta {
  gap: 6px 20px;
  margin-top: 12px;
  font-size: 13px;
  color: #d6e7f1;
}
.overview-meta .project-icon { width: 15px; height: 15px; color: #a1dedb; }
.import-notice { margin-top: 8px; color: #ffdfa6; font-size: 13px; }
summary { cursor: pointer; }
.overview-actions { margin-top: 26px; gap: 12px; }
.overview-actions > :is(button, a) {
  min-height: 41px;
  padding: 8px 18px;
  font-size: 14px;
  font-weight: 600;
  text-decoration: none;
  text-shadow: none;
  border-radius: var(--radius-pill);
  border: 1px solid #ffffff57;
  box-shadow: 0 3px 12px #020d1e26;
}
.overview-actions .button-primary { background: #ecfffb; color: #093839; }
.overview-actions .button-secondary { background: #e2ffff17; color: white; }
.overview-actions .button-primary:hover:enabled { background: white; color: #093839; }
.overview-actions .button-secondary:hover { color: white; background: #e2ffff32; }
.overview-heading :focus-visible { outline: 2px solid white; outline-offset: 3px; }
.project-section-nav {
  position: relative;
  display: grid;
  grid-template-columns: repeat(var(--columns), minmax(0, 1fr));
  background: var(--surface-glass-card);
  backdrop-filter: blur(18px) saturate(150%);
}
.project-section-nav > button[aria-pressed] {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 58px;
  min-width: 0;
  padding: 8px 3px;
  gap: 9px;
  border: 0;
  border-radius: 0;
  box-shadow: none;
  background: transparent;
  color: var(--muted);
  font-weight: 600;
  font-size: 14px;
  white-space: normal;
  outline-offset: -4px;
  transform: none;
}
.project-section-nav > button[aria-pressed="false"]:hover:enabled {
  color: var(--ink);
  background: var(--surface-subtle);
}
.project-section-nav > button[aria-pressed="true"] { color: var(--accent); }
.project-section-nav > button[aria-pressed]:active:enabled { background: var(--accent-soft); }
.project-section-nav::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: calc(100% / var(--columns));
  transform: translateX(calc(100% * var(--index)));
  background: linear-gradient(transparent, var(--accent-soft));
  box-shadow: inset 0 -3px var(--accent);
  pointer-events: none;
}

.overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.48fr) minmax(0, 1fr);
  align-items: stretch;
  gap: var(--gutter);
}
.overview-column { display: grid; min-width: 0; gap: var(--gutter); grid-template-columns: minmax(0, 1fr); }
.overview-column .overview-resources { grid-template-rows: auto 1fr; }
.overview-grid .ui-card {
  align-content: start;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3);
  padding: clamp(16px, 2cqi, 24px);
  border-radius: calc(var(--radius-card) + 4px);
  border-color: var(--line);
}
.overview-grid .ui-card-head { flex-wrap: wrap; align-items: center; gap: 6px; }
.overview-grid .ui-card-title {
  display: flex;
  align-items: center;
  gap: 9px;
  margin: 0;
  font-size: 16px;
  flex-wrap: wrap;
  overflow-wrap: anywhere;
}
.ui-card-title .project-icon { color: var(--accent); width: 19px; height: 19px; }
.overview-grid small { color: var(--muted); font-weight: 500; font-size: 12px; font-variant-numeric: tabular-nums; }
.overview-grid .text-action {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  justify-self: start;
  padding: 4px 0;
  min-height: 30px;
  border: none;
  background: transparent;
  box-shadow: none;
  text-decoration: none;
  color: var(--accent);
  font-size: 13px;
}
.text-action .project-icon { width: 15px; height: 15px; }
.chat-search {
  display: flex;
  align-items: center;
  gap: 8px;
  background: var(--surface-subtle);
  color: var(--muted);
  border: 1px solid var(--line);
  border-radius: var(--radius-control);
  padding: 0 12px;
}
.chat-search:focus-within { border-color: var(--accent); color: var(--accent); }
.chat-search input[type="search"] {
  min-width: 0;
  flex: 1;
  height: 36px;
  font-size: 13px;
  padding: 0;
  background: transparent;
  color: var(--ink);
  border: none;
  box-shadow: none;
}
.chat-list { max-height: 430px; overflow: auto; }
.overview-chat, .output-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px;
  text-decoration: none;
  color: var(--ink);
  border-radius: var(--radius-control);
  outline-offset: -2px;
}
.overview-chat + .overview-chat { margin-top: 3px; }
.overview-chat.latest { background: linear-gradient(105deg, var(--accent-soft), var(--surface-subtle)); }
.overview-chat > .project-icon:first-child {
  color: var(--accent);
  width: 22px;
  height: 22px;
}
.chat-caption { display: grid; gap: 5px; grid-template-columns: minmax(0,1fr); }
.chat-caption, .output-row > span:nth-child(2) { min-width: 0; flex: 1; }
.chat-caption b, .output-row > span:nth-child(2) { white-space: nowrap; text-overflow: ellipsis; overflow: hidden; }
.chat-caption b { font-size: 14px; font-weight: 600; }
.chat-caption time { font-size: 12px; color: var(--muted); }
.resume { color: var(--accent); font-size: 13px; }
.overview-chat > :last-child, .output-row > :last-child { color: var(--muted); }
.overview-chat:hover, .output-row:hover { background: var(--accent-soft); color: var(--accent); }
.output-row { font-size: 13px; padding: 10px 6px; }
.project-progress { border-top: 1px solid var(--line); padding-top: 10px; }
.project-progress p { margin: 0; font-size: 13px; color: var(--muted); line-height: 1.7; overflow-wrap: anywhere; }
.project-progress b { color: var(--ink); margin-right: 6px; }

.overview-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 6px;
}
.tool {
  flex: 1 0 74px;
  display: grid;
  justify-items: center;
  align-content: start;
  text-align: center;
  padding: 12px 2px;
  gap: 10px;
  color: var(--ink);
  border-radius: var(--radius-card);
  font-weight: 500;
  font-size: 13px;
  text-decoration: none;
  overflow-wrap: anywhere;
}
.tool-symbol {
  display: grid;
  place-items: center;
  width: 46px;
  aspect-ratio: 1;
  border-radius: 15px;
  color: var(--tint, var(--accent));
  background: linear-gradient(145deg, var(--wash, var(--accent-soft)), color-mix(in srgb, var(--wash, var(--accent-soft)) 75%, var(--surface-card)));
  box-shadow: var(--specular-top), inset 0 0 0 1px color-mix(in srgb, currentColor 7%, transparent);
}
.tool-symbol .project-icon { width: 24px; height: 24px; }
.tool-book { --wash: var(--badge-gaia-bg); --tint: var(--badge-gaia-fg); }
.tool-table, .tool-snapshot { --wash: var(--badge-ads-bg); --tint: var(--badge-ads-fg); }
.tool-compute { --wash: var(--badge-compute-bg); --tint: var(--badge-compute-fg); }
.tool small { display: block; margin-top: 2px; }
.tool:is(:hover,:focus-visible) { background: var(--surface-subtle); color: var(--accent); }

@media (prefers-reduced-motion: no-preference) {
  :root:not([data-motion="reduced"]) .project-section-nav::before {
    transition: transform 410ms cubic-bezier(.2,.76,.2,1);
  }
  :root:not([data-motion="reduced"]) :is(.tool-symbol, .overview-grid .project-icon, .project-section-nav .project-icon) {
    transition: transform 360ms cubic-bezier(.2,.9,.27,1.4);
  }
  :root:not([data-motion="reduced"]) .tool:is(:hover,:focus-visible) .tool-symbol { transform: translateY(-3px) scale(1.05); }
  :root:not([data-motion="reduced"]) :is(.tool-compute:hover, .project-section-nav button[aria-pressed="true"]:last-child) .project-icon { transform: rotate(45deg); }
  :root:not([data-motion="reduced"]) :is(.text-action,.overview-chat,.output-row):is(:hover,:focus-visible) > .project-icon:last-child {
    transform: translateX(3px);
  }
}
@container project-page (max-width: 880px) {
  .overview-grid { grid-template-columns: minmax(0,1fr); }
  .project-section-nav > button[aria-pressed] { flex-direction: column; gap: 5px; font-size: 12px; }
}
@container project-page (max-width: 650px) {
  .overview-heading .project-sky { height: min(100%, 42cqi); min-width: 0; }
  .overview-heading::after { background: linear-gradient(100deg, #071a30ed, #071a30ba 48%, transparent 88%); }
  .overview-title { width: 100%; }
  .overview-title h2, .overview-subtitle { max-width: 85%; }
  .overview-meta { flex-direction: column; align-items: flex-start; font-size: 12px; }
  .overview-actions { gap: 8px; }
  .overview-actions > :is(button,a) { padding-inline: 12px; font-size: 13px; }
  .overview-grid .ui-card-title { font-size: 15px; }
  .project-section-nav > button[aria-pressed] { font-size: clamp(11px, 2.5cqi, 12px); overflow-wrap: anywhere; }
}
@container project-page (max-width: 410px) {
  .overview-heading { padding-inline: 16px; }
  .overview-heading .project-sky { height: 165px; }
  .overview-actions .button-secondary { background: #0c2c41c9; }
  .overview-chat { gap: 8px; }
  .resume { display: none; }
}
</style>
