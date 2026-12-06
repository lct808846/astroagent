<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { computed, nextTick, ref, watch } from 'vue'
import {
  PaperApiError,
  papersApi,
  type PaperCommentHistoryAnchor,
  type PaperCommentItem,
  type PaperRole,
  type PaperSuggestionConflict,
} from '../api/papers'
import type { SelectionDraftPayload } from './PaperLatexEditor.vue'
import { useI18n } from '../stores/locale'

const props = defineProps<{
  paperId: string
  myRole: PaperRole
  currentUserId: string
  comments: PaperCommentItem[]
  draftSelection: SelectionDraftPayload | null
  highlightedCommentId: string
}>()

const emit = defineEmits<{
  'clear-draft': []
  'comment-updated': [item: PaperCommentItem]
  'jump-comment': [item: PaperCommentItem]
  error: [message: string]
  toast: [message: string]
}>()

const { bi, intlLocale } = useI18n()

const filter = ref<'open' | 'suggestions' | 'resolved' | 'all'>('open')
const draftKind = ref<'comment' | 'suggestion'>('comment')
const draftBody = ref('')
const draftSuggested = ref('')
const submitting = ref(false)

const replyDrafts = ref<Record<string, string>>({})
const replyBusyId = ref('')
const actionBusyId = ref('')

const historyAnchors = ref<Record<string, PaperCommentHistoryAnchor>>({})
const historyOpen = ref<Record<string, boolean>>({})
const historyLoadingId = ref('')

const conflictDialog = ref<HTMLDialogElement | null>(null)
const activeConflict = ref<PaperSuggestionConflict | null>(null)

const isOwner = computed(() => props.myRole === 'owner')

const filteredComments = computed(() => {
  if (filter.value === 'open') return props.comments.filter(c => c.status === 'open')
  if (filter.value === 'suggestions') return props.comments.filter(c => c.kind === 'suggestion')
  if (filter.value === 'resolved') return props.comments.filter(c => c.status !== 'open')
  return props.comments
})

const openCount = computed(() => props.comments.filter(c => c.status === 'open').length)
const suggestionCount = computed(() => props.comments.filter(c => c.kind === 'suggestion' && c.status === 'open').length)

watch(
  () => props.draftSelection,
  sel => {
    if (!sel) return
    draftKind.value = sel.kind
    draftBody.value = ''
    draftSuggested.value = sel.kind === 'suggestion' ? sel.quoteText : ''
  },
  { immediate: true },
)

async function submitDraft() {
  const sel = props.draftSelection
  if (!sel || submitting.value) return
  if (draftKind.value === 'comment' && !draftBody.value.trim()) return
  if (draftKind.value === 'suggestion' && draftSuggested.value === sel.quoteText && !draftBody.value.trim()) {
    emit('error', bi('请修改建议改写内容或填写修改说明。', 'Please modify the suggested text or add a note.'))
    return
  }
  submitting.value = true
  try {
    const created = await papersApi.createComment(props.paperId, {
      file_path: sel.filePath,
      kind: draftKind.value,
      start_offset: sel.startOffset,
      end_offset: sel.endOffset,
      start_line: sel.startLine,
      end_line: sel.endLine,
      quote_text: sel.quoteText,
      prefix_context: sel.prefixContext,
      suffix_context: sel.suffixContext,
      body: draftBody.value.trim(),
      suggested_text: draftKind.value === 'suggestion' ? draftSuggested.value : null,
    })
    emit('comment-updated', created)
    emit('clear-draft')
    emit(
      'toast',
      draftKind.value === 'suggestion'
        ? bi('修改建议已提交，等待所有者审核接受。', 'Edit suggestion submitted for owner approval.')
        : bi('段落批注已发布。', 'Review comment posted.'),
    )
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('提交批注失败。', 'Failed to post review comment.'))
  } finally {
    submitting.value = false
  }
}

async function submitReply(comment: PaperCommentItem) {
  const text = (replyDrafts.value[comment.id] || '').trim()
  if (!text || replyBusyId.value) return
  replyBusyId.value = comment.id
  try {
    const updated = await papersApi.replyComment(props.paperId, comment.id, text)
    replyDrafts.value = { ...replyDrafts.value, [comment.id]: '' }
    emit('comment-updated', updated)
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('回复发送失败。', 'Failed to send reply.'))
  } finally {
    replyBusyId.value = ''
  }
}

async function toggleResolve(comment: PaperCommentItem) {
  if (actionBusyId.value) return
  actionBusyId.value = comment.id
  try {
    const updated = await papersApi.resolveComment(props.paperId, comment.id, comment.status === 'open')
    emit('comment-updated', updated)
    emit(
      'toast',
      updated.status === 'resolved'
        ? bi('批注已标记为已解决。', 'Comment marked resolved.')
        : bi('批注已重新打开。', 'Comment reopened.'),
    )
  } catch (err) {
    emit('error', err instanceof Error ? err.message : bi('更新批注状态失败。', 'Failed to update comment status.'))
  } finally {
    actionBusyId.value = ''
  }
}

async function decide(comment: PaperCommentItem, decision: 'accept' | 'reject') {
  if (actionBusyId.value) return
  actionBusyId.value = comment.id
  try {
    const updated = await papersApi.decideSuggestion(props.paperId, comment.id, { decision })
    emit('comment-updated', updated)
    emit(
      'toast',
      decision === 'accept'
        ? bi('已接受修改建议并同步写入正文。', 'Suggestion accepted and written to manuscript.')
        : bi('已拒绝该修改建议。', 'Suggestion rejected.'),
    )
  } catch (err) {
    if (
      err instanceof PaperApiError &&
      err.code === 'suggestion_anchor_conflict' &&
      err.conflict &&
      (err.conflict as PaperSuggestionConflict).kind === 'suggestion_anchor_conflict'
    ) {
      activeConflict.value = err.conflict as PaperSuggestionConflict
      await nextTick()
      conflictDialog.value?.showModal()
    } else {
      emit('error', err instanceof Error ? err.message : bi('处理修改建议失败。', 'Failed to process suggestion.'))
    }
  } finally {
    actionBusyId.value = ''
  }
}

async function toggleHistoryAnchor(comment: PaperCommentItem) {
  const next = !historyOpen.value[comment.id]
  historyOpen.value = { ...historyOpen.value, [comment.id]: next }
  if (next && !historyAnchors.value[comment.id]) {
    historyLoadingId.value = comment.id
    try {
      const anchor = await papersApi.commentHistoryAnchor(props.paperId, comment.id)
      historyAnchors.value = { ...historyAnchors.value, [comment.id]: anchor }
    } catch (err) {
      emit('error', err instanceof Error ? err.message : bi('无法回查历史段落。', 'Unable to load historical paragraph.'))
    } finally {
      historyLoadingId.value = ''
    }
  }
}

async function copySuggestedFromConflict() {
  if (!activeConflict.value) return
  try {
    await navigator.clipboard.writeText(activeConflict.value.suggested_text)
    emit('toast', bi('已复制建议改写内容，可在编辑器中人工合并。', 'Copied suggested text for manual merge.'))
  } catch {
    emit('error', bi('剪贴板不可用，请手动选中复制。', 'Clipboard unavailable. Please copy manually.'))
  }
}

function statusPillClass(c: PaperCommentItem): string {
  if (c.status === 'accepted') return 'ui-pill-success'
  if (c.status === 'rejected') return 'ui-pill-danger'
  if (c.status === 'resolved') return 'ui-pill-neutral'
  return c.kind === 'suggestion' ? 'ui-pill-accent' : 'ui-pill-warning'
}

function statusLabel(c: PaperCommentItem): string {
  if (c.status === 'accepted') return bi(`已接受 · v${c.applied_version_number ?? ''}`, `Accepted · v${c.applied_version_number ?? ''}`)
  if (c.status === 'rejected') return bi('已拒绝', 'Rejected')
  if (c.status === 'resolved') return bi('已解决', 'Resolved')
  return c.kind === 'suggestion' ? bi('待审核建议', 'Pending Suggestion') : bi('待处理批注', 'Open Comment')
}
</script>

<template>
  <div class="paper-review-panel">
    <div class="paper-review-filter-bar">
      <div class="ui-segmented paper-review-segmented" role="tablist">
        <button type="button" role="tab" :class="{ active: filter === 'open' }" @click="filter = 'open'">
          {{ bi('待处理', 'Open') }} ({{ openCount }})
        </button>
        <button type="button" role="tab" :class="{ active: filter === 'suggestions' }" @click="filter = 'suggestions'">
          {{ bi('修改建议', 'Suggestions') }} ({{ suggestionCount }})
        </button>
        <button type="button" role="tab" :class="{ active: filter === 'resolved' }" @click="filter = 'resolved'">
          {{ bi('已处理', 'Closed') }}
        </button>
        <button type="button" role="tab" :class="{ active: filter === 'all' }" @click="filter = 'all'">
          {{ bi('全部', 'All') }}
        </button>
      </div>
    </div>

    <div class="paper-review-scroll">
      <Transition name="paper-card-pop">
        <form v-if="draftSelection" class="ui-card paper-compose-card" @submit.prevent="submitDraft">
          <div class="paper-compose-head">
            <div class="ui-segmented paper-compose-kind">
              <button type="button" :class="{ active: draftKind === 'comment' }" @click="draftKind = 'comment'">
                {{ bi('段落批注', 'Comment') }}
              </button>
              <button
                type="button"
                :class="{ active: draftKind === 'suggestion' }"
                @click="draftKind = 'suggestion'; if (!draftSuggested) draftSuggested = draftSelection.quoteText"
              >
                {{ bi('修改建议', 'Suggest Rewrite') }}
              </button>
            </div>
            <span class="ui-pill ui-pill-mono">{{ draftSelection.filePath }}:{{ draftSelection.startLine }}</span>
          </div>

          <blockquote class="paper-quote-block">
            <span class="paper-quote-tag">{{ bi('选中原文', 'Selected') }}</span>
            <pre>{{ draftSelection.quoteText }}</pre>
          </blockquote>

          <label v-if="draftKind === 'suggestion'" class="paper-field">
            <span class="paper-field-label">{{ bi('建议改写为（接受后将直接写入正文）', 'Suggested Replacement (written to source when accepted)') }}</span>
            <textarea v-model="draftSuggested" rows="3" class="mono" required />
          </label>

          <label class="paper-field">
            <span class="paper-field-label">
              {{ draftKind === 'suggestion' ? bi('修改理由或批注说明（可选）', 'Rationale / Note (Optional)') : bi('批注意见', 'Review Comment') }}
            </span>
            <textarea
              v-model="draftBody"
              rows="2"
              :required="draftKind === 'comment'"
              :placeholder="draftKind === 'suggestion' ? bi('说明润色理由、物理表述修订点或参考文献补充…', 'Explain why this wording or formula should change…') : bi('标注逻辑疑问、数据核对意见或排版建议…', 'Note questions, scientific checks, or formatting feedback…')"
            />
          </label>

          <div class="paper-compose-actions">
            <button type="button" :disabled="submitting" @click="emit('clear-draft')">{{ bi('取消', 'Cancel') }}</button>
            <button type="submit" class="button-primary" :disabled="submitting">
              {{ submitting ? bi('提交中…', 'Submitting…') : draftKind === 'suggestion' ? bi('提交修改建议', 'Submit Suggestion') : bi('发布批注', 'Post Comment') }}
            </button>
          </div>
        </form>
      </Transition>

      <div v-if="!filteredComments.length && !draftSelection" class="ui-empty-inline paper-review-empty">
        <p>{{ bi('在左侧源码中选中任意段落，即可通过悬浮操作栏添加批注或提出改写建议。', 'Highlight any passage in the LaTeX editor to add a review comment or propose an edit suggestion.') }}</p>
      </div>

      <article
        v-for="item in filteredComments"
        :key="item.id"
        class="ui-card paper-comment-card"
        :class="{ 'is-highlighted': highlightedCommentId === item.id, 'is-closed': item.status !== 'open' }"
      >
        <header class="paper-comment-head" @click="emit('jump-comment', item)">
          <div class="paper-comment-author">
            <span class="paper-avatar-badge is-sm" aria-hidden="true">{{ item.author_name.slice(0, 1).toUpperCase() }}</span>
            <div class="paper-comment-meta">
              <b>{{ item.author_name }}</b>
              <time class="small muted" :datetime="item.created_at">
                {{ new Date(item.created_at).toLocaleString(intlLocale, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) }}
              </time>
            </div>
          </div>
          <span class="ui-pill" :class="statusPillClass(item)">{{ statusLabel(item) }}</span>
        </header>

        <div class="paper-comment-anchor-bar">
          <button type="button" class="paper-anchor-jump-btn" @click="emit('jump-comment', item)">
            <span class="mono">{{ item.file_path }}:L{{ item.resolved_start_line ?? item.start_line }}</span>
            <span class="ui-pill ui-pill-mono">v{{ item.base_version_number }}</span>
          </button>
          <span v-if="item.anchor_state === 'detached'" class="ui-pill ui-pill-warning">
            {{ bi('原文已变更', 'Original changed') }}
          </span>
          <button
            v-if="item.anchor_state === 'detached'"
            type="button"
            class="paper-ghost-btn"
            @click="toggleHistoryAnchor(item)"
          >
            {{ historyOpen[item.id] ? bi('收起历史段落', 'Hide History') : bi(`回查 v${item.base_version_number} 段落`, `Inspect v${item.base_version_number}`) }}
          </button>
        </div>

        <div v-if="item.kind === 'suggestion'" class="paper-suggestion-diff">
          <div class="paper-diff-removed">
            <span class="paper-diff-badge">−</span>
            <pre>{{ item.quote_text }}</pre>
          </div>
          <div class="paper-diff-added">
            <span class="paper-diff-badge">+</span>
            <pre>{{ item.suggested_text }}</pre>
          </div>
        </div>
        <blockquote v-else class="paper-quote-block is-compact">
          <pre>{{ item.quote_text }}</pre>
        </blockquote>

        <div v-if="historyOpen[item.id]" class="paper-history-excerpt">
          <p class="small muted">
            {{ bi(`批注创建时的历史段落（版本 v${item.base_version_number}，第 ${item.start_line}–${item.end_line} 行）：`, `Historical passage at v${item.base_version_number} (lines ${item.start_line}–${item.end_line}):`) }}
          </p>
          <p v-if="historyLoadingId === item.id" class="small muted">{{ bi('正在加载历史版本上下文…', 'Loading historical excerpt…') }}</p>
          <pre v-else-if="historyAnchors[item.id]">{{ historyAnchors[item.id].surrounding_excerpt }}</pre>
        </div>

        <p v-if="item.body" class="paper-comment-body">{{ item.body }}</p>

        <div v-if="item.kind === 'suggestion' && item.status === 'open' && isOwner" class="paper-suggestion-actions">
          <button
            type="button"
            class="button-primary paper-mini-btn"
            :disabled="actionBusyId === item.id"
            @click="decide(item, 'accept')"
          >
            {{ actionBusyId === item.id ? bi('写入中…', 'Applying…') : bi('接受并写入正文', 'Accept & Apply') }}
          </button>
          <button
            type="button"
            class="paper-mini-btn"
            :disabled="actionBusyId === item.id"
            @click="decide(item, 'reject')"
          >
            {{ bi('拒绝建议', 'Reject') }}
          </button>
        </div>

        <div
          v-else-if="item.kind === 'comment' && (isOwner || item.author_id === currentUserId)"
          class="paper-comment-actions"
        >
          <button
            type="button"
            class="paper-ghost-btn"
            :disabled="actionBusyId === item.id"
            @click="toggleResolve(item)"
          >
            {{ item.status === 'open' ? bi('标记已解决', 'Resolve') : bi('重新打开', 'Reopen') }}
          </button>
        </div>

        <ul v-if="item.replies.length" class="paper-reply-list">
          <li v-for="rep in item.replies" :key="rep.id" class="paper-reply-item">
            <div class="paper-reply-head">
              <b>{{ rep.author_name }}</b>
              <time class="small muted" :datetime="rep.created_at">
                {{ new Date(rep.created_at).toLocaleTimeString(intlLocale, { hour: '2-digit', minute: '2-digit' }) }}
              </time>
            </div>
            <p>{{ rep.body }}</p>
          </li>
        </ul>

        <form class="paper-reply-form" @submit.prevent="submitReply(item)">
          <input
            v-model="replyDrafts[item.id]"
            type="text"
            maxlength="4000"
            :placeholder="bi('回复讨论…', 'Reply to thread…')"
          />
          <button
            type="submit"
            class="paper-ghost-btn"
            :disabled="replyBusyId === item.id || !(replyDrafts[item.id] || '').trim()"
          >
            {{ bi('回复', 'Reply') }}
          </button>
        </form>
      </article>
    </div>

    <dialog ref="conflictDialog" class="project-dialog paper-modal-dialog paper-conflict-dialog">
      <div class="dialog-header">
        <div class="dialog-header-copy">
          <h2>{{ bi('修改建议与最新正文存在冲突', 'Suggestion Conflicts with Latest Text') }}</h2>
          <p class="small muted">
            {{ bi('该建议基于旧版正文创建，目标段落已被修改。系统已保留待处理建议，请对照下方三栏内容人工处理。', 'This suggestion was created on an older version and the target text has changed. Your pending suggestion is preserved below for comparison.') }}
          </p>
        </div>
        <button type="button" class="dialog-close" :aria-label="bi('关闭', 'Close')" @click="closeDialogWithMotion(conflictDialog)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6" /></svg>
        </button>
      </div>
      <div v-if="activeConflict" class="paper-modal-body">
        <div class="paper-conflict-grid">
          <div class="paper-conflict-pane">
            <span class="ui-pill ui-pill-neutral">{{ bi(`旧版原句 (v${activeConflict.base_version_number})`, `Historical Quote (v${activeConflict.base_version_number})`) }}</span>
            <pre>{{ activeConflict.quote_text }}</pre>
          </div>
          <div class="paper-conflict-pane">
            <span class="ui-pill ui-pill-warning">{{ bi('当前最新正文片段', 'Current Live Text') }}</span>
            <pre>{{ activeConflict.current_excerpt || bi('（对应文件已不存在或为空）', '(Target file missing or empty)') }}</pre>
          </div>
          <div class="paper-conflict-pane">
            <span class="ui-pill ui-pill-accent">{{ bi('待处理的修改建议', 'Pending Suggested Text') }}</span>
            <pre>{{ activeConflict.suggested_text }}</pre>
          </div>
        </div>
        <div class="dialog-actions">
          <button type="button" @click="copySuggestedFromConflict">{{ bi('复制建议内容手动合并', 'Copy Suggestion to Merge') }}</button>
          <button type="button" class="button-primary" @click="closeDialogWithMotion(conflictDialog)">{{ bi('我知道了（保留建议）', 'Keep Pending & Close') }}</button>
        </div>
      </div>
    </dialog>
  </div>
</template>
