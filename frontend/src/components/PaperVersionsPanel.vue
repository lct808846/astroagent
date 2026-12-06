<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, ref, watch } from 'vue'
import UiSelect, { type UiSelectOption } from './UiSelect.vue'
import {
  papersApi,
  type PaperRole,
  type PaperVersionDiffResponse,
  type PaperVersionSummary,
} from '../api/papers'
import { useI18n } from '../stores/locale'

const props = defineProps<{
  paperId: string
  myRole: PaperRole
  treeVersion: number
  versions: PaperVersionSummary[]
}>()

const emit = defineEmits<{
  'version-created': []
  'version-restored': [ver: PaperVersionSummary]
  error: [message: string]
  toast: [message: string]
}>()

const { bi, intlLocale } = useI18n()

const snapshotLabel = ref('')
const creating = ref(false)
const diffFromId = ref('')
const diffToId = ref('live')
const diffLoading = ref(false)
const diffResult = ref<PaperVersionDiffResponse | null>(null)

const restoreDialog = ref<HTMLDialogElement | null>(null)
const restoreTarget = ref<PaperVersionSummary | null>(null)
const restoreLabel = ref('')
const restoring = ref(false)

const canWrite = computed(() => props.myRole === 'owner' || props.myRole === 'editor')

const fromOptions = computed<UiSelectOption<string>[]>(() =>
  props.versions.map(v => ({
    value: v.id,
    label: `v${v.version_number} · ${v.label || reasonLabel(v.reason)}`,
  })),
)

const toOptions = computed<UiSelectOption<string>[]>(() => [
  { value: 'live', label: bi('当前最新工作区', 'Current Live Workspace') },
  ...props.versions.map(v => ({
    value: v.id,
    label: `v${v.version_number} · ${v.label || reasonLabel(v.reason)}`,
  })),
])

const changedFiles = computed(() =>
  (diffResult.value?.files || []).filter(f => f.status !== 'unchanged'),
)

function reasonLabel(reason: PaperVersionSummary['reason']): string {
  switch (reason) {
    case 'init': return bi('模板初始化', 'Template Init')
    case 'import': return bi('ZIP 导入', 'ZIP Import')
    case 'compile': return bi('编译快照', 'Compile')
    case 'restore': return bi('恢复生成', 'Restored')
    case 'suggestion': return bi('接受建议', 'Suggestion')
    default: return bi('手动保存', 'Manual')
  }
}

function reasonPillClass(reason: PaperVersionSummary['reason']): string {
  if (reason === 'compile') return 'ui-pill-gaia'
  if (reason === 'restore') return 'ui-pill-compute'
  if (reason === 'suggestion') return 'ui-pill-accent'
  if (reason === 'import') return 'ui-pill-ads'
  return 'ui-pill-neutral'
}

async function createSnapshot() {
  if (!canWrite.value || creating.value) return
  creating.value = true
  try {
    const ver = await papersApi.createVersion(props.paperId, snapshotLabel.value.trim())
    snapshotLabel.value = ''
    emit('toast', bi(`已保存里程碑版本 v${ver.version_number}。`, `Saved milestone snapshot v${ver.version_number}.`))
    emit('version-created')
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('保存版本快照失败。', 'Failed to create version snapshot.'))
  } finally {
    creating.value = false
  }
}

async function loadDiff() {
  if (!diffFromId.value) return
  diffLoading.value = true
  try {
    diffResult.value = await papersApi.diffVersions(
      props.paperId,
      diffFromId.value,
      diffToId.value === 'live' ? null : diffToId.value,
    )
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('读取版本差异失败。', 'Failed to load version diff.'))
  } finally {
    diffLoading.value = false
  }
}

async function openRestore(ver: PaperVersionSummary) {
  restoreTarget.value = ver
  restoreLabel.value = bi(`恢复自 v${ver.version_number}`, `Restored from v${ver.version_number}`)
  await nextTick()
  restoreDialog.value?.showModal()
}

async function confirmRestore() {
  if (!restoreTarget.value || restoring.value) return
  restoring.value = true
  try {
    const newVer = await papersApi.restoreVersion(props.paperId, restoreTarget.value.id, {
      label: restoreLabel.value.trim(),
      expected_tree_version: props.treeVersion,
    })
    restoreDialog.value?.close()
    emit('toast', bi(`已基于 v${restoreTarget.value.version_number} 恢复并生成新版本 v${newVer.version_number}。`, `Restored v${restoreTarget.value.version_number} as new version v${newVer.version_number}.`))
    emit('version-restored', newVer)
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('恢复历史版本失败。', 'Failed to restore version.'))
  } finally {
    restoring.value = false
  }
}

function diffLineClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'is-meta'
  if (line.startsWith('@@')) return 'is-hunk'
  if (line.startsWith('+')) return 'is-add'
  if (line.startsWith('-')) return 'is-del'
  return ''
}

watch(
  () => props.versions,
  list => {
    if (!list.length) return
    if (!diffFromId.value || !list.some(v => v.id === diffFromId.value)) {
      diffFromId.value = list[Math.min(1, list.length - 1)]!.id
    }
    void loadDiff()
  },
  { immediate: true },
)

watch([diffFromId, diffToId], () => {
  if (diffFromId.value) void loadDiff()
})
</script>

<template>
  <div class="paper-versions-panel">
    <form v-if="canWrite" class="paper-snapshot-bar" @submit.prevent="createSnapshot">
      <input
        v-model="snapshotLabel"
        type="text"
        maxlength="120"
        :placeholder="bi('输入版本备注（如：导师一审修改稿）…', 'Snapshot note (e.g. Post-advisor review)…')"
      />
      <button type="submit" class="button-primary paper-mini-btn" :disabled="creating">
        {{ creating ? bi('保存中…', 'Saving…') : bi('保存新版本', 'Save Snapshot') }}
      </button>
    </form>

    <div class="paper-versions-scroll">
      <section v-if="versions.length" class="paper-diff-section">
        <div class="paper-diff-controls">
          <div class="paper-diff-select-wrap">
            <span class="small muted">{{ bi('基准版本', 'From') }}</span>
            <UiSelect v-model="diffFromId" :options="fromOptions" :aria-label="bi('选择对比基准版本', 'Select base version')" />
          </div>
          <span class="paper-diff-arrow" aria-hidden="true">→</span>
          <div class="paper-diff-select-wrap">
            <span class="small muted">{{ bi('对比目标', 'To') }}</span>
            <UiSelect v-model="diffToId" :options="toOptions" :aria-label="bi('选择对比目标版本', 'Select target version')" />
          </div>
        </div>

        <div v-if="diffLoading" class="ui-empty-inline">
          <p class="small muted">{{ bi('正在计算版本差异…', 'Computing diff…') }}</p>
        </div>
        <div v-else-if="diffResult && !changedFiles.length" class="ui-empty-inline">
          <p>{{ bi('所选两个版本之间没有文件内容差异。', 'No file changes between the selected versions.') }}</p>
        </div>
        <div v-else-if="changedFiles.length" class="paper-diff-files">
          <details v-for="file in changedFiles" :key="file.path" class="paper-diff-file-card" open>
            <summary>
              <span class="ui-pill" :class="file.status === 'added' ? 'ui-pill-success' : file.status === 'removed' ? 'ui-pill-danger' : 'ui-pill-warning'">
                {{ file.status === 'added' ? bi('新增', 'Added') : file.status === 'removed' ? bi('删除', 'Removed') : bi('修改', 'Modified') }}
              </span>
              <span class="mono">{{ file.path }}</span>
            </summary>
            <div v-if="file.unified_diff" class="paper-unified-diff">
              <div
                v-for="(line, idx) in file.unified_diff.split('\n')"
                :key="idx"
                class="paper-diff-line"
                :class="diffLineClass(line)"
              >
{{ line }}
</div>
            </div>
            <p v-else class="small muted paper-diff-binary-note">
              {{ bi('二进制资源已变更。', 'Binary asset changed.') }}
            </p>
          </details>
        </div>
      </section>

      <section class="paper-timeline-section">
        <h3 class="paper-section-kicker">{{ bi('版本时间轴', 'Version Timeline') }}</h3>
        <div v-if="!versions.length" class="ui-empty-inline">
          <p>{{ bi('暂无历史版本记录。', 'No version history yet.') }}</p>
        </div>
        <ol v-else class="paper-version-list">
          <li v-for="(ver, index) in versions" :key="ver.id" class="paper-version-item">
            <div class="paper-version-top">
              <div class="paper-version-id-group">
                <span class="paper-ver-num">v{{ ver.version_number }}</span>
                <span class="ui-pill" :class="reasonPillClass(ver.reason)">{{ reasonLabel(ver.reason) }}</span>
                <span v-if="index === 0" class="ui-pill ui-pill-accent">{{ bi('最新', 'Latest') }}</span>
              </div>
              <div class="paper-version-actions">
                <button
                  type="button"
                  class="paper-ghost-btn"
                  @click="diffFromId = ver.id; diffToId = 'live'"
                >
                  {{ bi('对比当前', 'Diff') }}
                </button>
                <button
                  v-if="canWrite && index > 0"
                  type="button"
                  class="paper-ghost-btn"
                  @click="openRestore(ver)"
                >
                  {{ bi('恢复', 'Restore') }}
                </button>
              </div>
            </div>
            <p v-if="ver.label" class="paper-version-label">{{ ver.label }}</p>
            <div class="paper-version-meta small muted">
              <span>{{ ver.created_by_name }}</span>
              <span>·</span>
              <time :datetime="ver.created_at">{{ new Date(ver.created_at).toLocaleString(intlLocale) }}</time>
              <span>·</span>
              <span class="mono">{{ ver.tree_sha256.slice(0, 8) }}</span>
            </div>
          </li>
        </ol>
      </section>
    </div>

    <dialog ref="restoreDialog" class="project-dialog paper-modal-dialog" @cancel="restoring && $event.preventDefault()">
      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2>{{ bi(`恢复版本 v${restoreTarget?.version_number ?? ''}？`, `Restore Version v${restoreTarget?.version_number ?? ''}?`) }}</h2>
          <p class="small muted">
            {{ bi('恢复旧稿不会覆盖历史记录，系统将生成一个新的版本号并实时同步给所有在线协作者。', 'Restoring creates a brand-new version without erasing history, and syncs live to all connected collaborators.') }}
          </p>
        </div>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" :disabled="restoring" @click="closeDialogWithMotion(restoreDialog)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>
      <form class="paper-modal-body" @submit.prevent="confirmRestore">
        <label class="paper-field">
          <span class="paper-field-label">{{ bi('新版本说明', 'New Version Note') }}</span>
          <input v-model="restoreLabel" type="text" maxlength="120" required />
        </label>
        <div class="dialog-actions">
          <button type="button" :disabled="restoring" @click="closeDialogWithMotion(restoreDialog)">{{ bi('取消', 'Cancel') }}</button>
          <button type="submit" class="button-primary" :disabled="restoring">
            {{ restoring ? bi('正在恢复…', 'Restoring…') : bi('确认恢复为新版本', 'Restore as New Version') }}
          </button>
        </div>
      </form>
    </dialog>
  </div>
</template>
