<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { apiUrl } from '../api'
import { sessionFetch } from '../session-http'
import { useI18n } from '../stores/locale'
import { closeDialogWithMotion } from '../utils/dialogMotion'
import StatusNotice from './StatusNotice.vue'
import type { AgentRunArtifact } from '../types'

const props = defineProps<{
  artifacts?: AgentRunArtifact[] | null
  runId?: string
}>()

const emit = defineEmits<{
  'open-canvas': [payload: { runId: string; artifactId?: string; spotlightKey?: string }]
}>()

const { bi } = useI18n()

const blobUrls = ref<Record<string, string>>({})
const loadedKeys = new Set<string>()
const downloadingId = ref('')
const downloadedId = ref('')
let downloadedTimer: number | null = null
const notice = ref('')
const lightboxDialog = ref<HTMLDialogElement | null>(null)
const lightbox = ref<{
  title: string
  subtitle: string
  imageUrl: string
  downloadUrl: string
  downloadName: string
  downloadLabel: string
  canvasKey?: string
} | null>(null)

function isImageArtifact(art: AgentRunArtifact): boolean {
  const lower = (art.path || art.title || '').toLowerCase()
  return Boolean(
    art.preview_url && (
      art.mime_type?.startsWith('image/')
      || lower.endsWith('.png')
      || lower.endsWith('.svg')
      || lower.endsWith('.jpg')
      || lower.endsWith('.jpeg')
      || lower.endsWith('.webp')
    ),
  )
}

function isPrimaryDeliverable(art: AgentRunArtifact): boolean {
  const lower = (art.path || art.title || '').toLowerCase()
  return Boolean(
    art.preview_url && (
      lower.endsWith('.pptx')
      || lower.endsWith('.docx')
      || lower.endsWith('.xlsx')
      || lower.endsWith('.pdf')
      || lower.endsWith('.html')
      || lower.endsWith('.htm')
      || lower.endsWith('.zip')
      || art.mime_type === 'application/pdf'
    ),
  )
}

function basename(path: string, fallback = ''): string {
  return (path || '').split('/').pop() || fallback || 'artifact'
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

interface DeliverableCardItem {
  id: string
  name: string
  path: string
  tag: string
  cls: string
  typeLabel: string
  sizeLabel: string
  downloadUrl: string
  isHtml: boolean
  isPptx: boolean
  previewArtId: string
  previewUrl: string
  canvasKey: string
}

interface CompanionFigureItem {
  id: string
  name: string
  path: string
  sizeLabel: string
  previewUrl: string
  downloadUrl: string
  canvasKey: string
}

const dedupedArtifacts = computed<AgentRunArtifact[]>(() => {
  const list = props.artifacts || []
  if (!list.length) return []
  const byPath = new Map<string, AgentRunArtifact>()
  for (const art of list) {
    const key = art.path || art.id
    const prev = byPath.get(key)
    if (!prev || (art.version || 0) >= (prev.version || 0)) {
      byPath.set(key, art)
    }
  }
  return [...byPath.values()]
})

const pairedPreviewIds = computed(() => {
  const pptxStems = new Set<string>()
  for (const art of dedupedArtifacts.value) {
    const lower = basename(art.path, art.title).toLowerCase()
    if (lower.endsWith('.pptx')) {
      pptxStems.add(lower.slice(0, -5))
    }
  }
  const paired = new Map<string, AgentRunArtifact>()
  for (const art of dedupedArtifacts.value) {
    if (!isImageArtifact(art)) continue
    const lower = basename(art.path, art.title).toLowerCase()
    const m = lower.match(/^(.+)_preview\.(png|jpe?g|webp)$/)
    if (m && pptxStems.has(m[1]!)) {
      paired.set(m[1]!, art)
    }
  }
  return paired
})

const deliverables = computed<DeliverableCardItem[]>(() => {
  const items: DeliverableCardItem[] = []
  for (const art of dedupedArtifacts.value) {
    if (!isPrimaryDeliverable(art) || !art.preview_url) continue
    const name = basename(art.path, art.title)
    const lower = name.toLowerCase()
    let tag: string
    let cls: string
    let typeLabel: string
    let isHtml = false
    let isPptx = false
    let previewArt: AgentRunArtifact | undefined

    if (lower.endsWith('.pptx')) {
      tag = 'PPTX'
      cls = 'is-pptx'
      typeLabel = bi('PowerPoint 演示文稿', 'PowerPoint presentation')
      isPptx = true
      previewArt = pairedPreviewIds.value.get(lower.slice(0, -5))
    } else if (lower.endsWith('.docx')) {
      tag = 'DOCX'
      cls = 'is-docx'
      typeLabel = bi('Word 正式文档', 'Word document')
    } else if (lower.endsWith('.xlsx')) {
      tag = 'XLSX'
      cls = 'is-xlsx'
      typeLabel = bi('Excel 数据工作簿', 'Excel workbook')
    } else if (lower.endsWith('.html') || lower.endsWith('.htm')) {
      tag = 'HTML'
      cls = 'is-html'
      typeLabel = bi('交互式网页可视化', 'Interactive HTML')
      isHtml = true
    } else if (lower.endsWith('.zip')) {
      tag = 'ZIP'
      cls = 'is-file'
      typeLabel = bi('归档压缩包', 'Archive')
    } else {
      tag = 'PDF'
      cls = 'is-pdf'
      typeLabel = bi('PDF 正式文档', 'PDF document')
    }

    const canvasKey = isHtml
      ? `html:${art.id}`
      : previewArt
        ? `sandbox-fig:${previewArt.id}`
        : ''

    items.push({
      id: art.id,
      name,
      path: art.path || name,
      tag,
      cls,
      typeLabel,
      sizeLabel: formatBytes(art.size_bytes),
      downloadUrl: `${art.preview_url}?download=1`,
      isHtml,
      isPptx,
      previewArtId: previewArt?.id || '',
      previewUrl: previewArt?.preview_url || '',
      canvasKey,
    })
  }
  return items
})

const standaloneFigures = computed<CompanionFigureItem[]>(() => {
  const pairedIds = new Set([...pairedPreviewIds.value.values()].map(a => a.id))
  const list: CompanionFigureItem[] = []
  for (const art of dedupedArtifacts.value) {
    if (!isImageArtifact(art) || !art.preview_url || pairedIds.has(art.id)) continue
    const name = basename(art.path, art.title)
    list.push({
      id: art.id,
      name,
      path: art.path || name,
      sizeLabel: formatBytes(art.size_bytes),
      previewUrl: art.preview_url,
      downloadUrl: art.source_ref?.type === 'catalog_plot' && art.source_ref.allow_download !== 'true'
        ? '' : `${art.preview_url}?download=1`,
      canvasKey: `sandbox-fig:${art.id}`,
    })
  }
  return list
})

const hasAnyDeliverable = computed(() => deliverables.value.length > 0 || standaloneFigures.value.length > 0)

async function ensureBlobLoaded(artId: string, url: string) {
  if (!artId || !url || loadedKeys.has(artId)) return
  loadedKeys.add(artId)
  try {
    const res = await sessionFetch(apiUrl(url))
    if (!res.ok) {
      loadedKeys.delete(artId)
      return
    }
    const blob = await res.blob()
    const objUrl = URL.createObjectURL(blob)
    blobUrls.value = { ...blobUrls.value, [artId]: objUrl }
  } catch {
    loadedKeys.delete(artId)
  }
}

watch(
  [deliverables, standaloneFigures],
  ([cards, figs]) => {
    if (!cards.length) {
      for (const fig of figs.slice(0, 4)) {
        void ensureBlobLoaded(fig.id, fig.previewUrl)
      }
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (downloadedTimer !== null) {
    window.clearTimeout(downloadedTimer)
    downloadedTimer = null
  }
  for (const url of Object.values(blobUrls.value)) {
    URL.revokeObjectURL(url)
  }
  blobUrls.value = {}
  loadedKeys.clear()
})

async function downloadFile(id: string, url: string, filename: string) {
  if (downloadingId.value) return
  downloadingId.value = id
  notice.value = ''
  try {
    const res = await sessionFetch(url.startsWith('http') ? url : apiUrl(url))
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    const blob = await res.blob()
    const objUrl = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = objUrl
    a.download = filename
    a.click()
    URL.revokeObjectURL(objUrl)
    downloadedId.value = id
    if (downloadedTimer !== null) window.clearTimeout(downloadedTimer)
    downloadedTimer = window.setTimeout(() => {
      if (downloadedId.value === id) downloadedId.value = ''
    }, 1800)
  } catch {
    notice.value = bi('文件下载失败，请稍后重试。', 'Failed to download file. Please try again.')
  } finally {
    downloadingId.value = ''
  }
}

async function openDeliverableLightbox(card: DeliverableCardItem) {
  if (!card.previewArtId || !card.previewUrl) {
    emit('open-canvas', { runId: props.runId || '', artifactId: card.id, spotlightKey: card.canvasKey })
    return
  }
  if (!blobUrls.value[card.previewArtId]) {
    await ensureBlobLoaded(card.previewArtId, card.previewUrl)
  }
  const imgUrl = blobUrls.value[card.previewArtId]
  if (!imgUrl) {
    emit('open-canvas', { runId: props.runId || '', artifactId: card.id, spotlightKey: card.canvasKey })
    return
  }
  lightbox.value = {
    title: card.name,
    subtitle: `${card.typeLabel}${card.sizeLabel ? ` · ${card.sizeLabel}` : ''}`,
    imageUrl: imgUrl,
    downloadUrl: card.downloadUrl,
    downloadName: card.name,
    downloadLabel: bi(`下载 ${card.tag}`, `Download ${card.tag}`),
    canvasKey: card.canvasKey,
  }
  lightboxDialog.value?.showModal()
}

async function openFigureLightbox(fig: CompanionFigureItem) {
  if (!blobUrls.value[fig.id]) {
    await ensureBlobLoaded(fig.id, fig.previewUrl)
  }
  const imgUrl = blobUrls.value[fig.id]
  if (!imgUrl) {
    emit('open-canvas', { runId: props.runId || '', artifactId: fig.id, spotlightKey: fig.canvasKey })
    return
  }
  lightbox.value = {
    title: fig.name,
    subtitle: fig.sizeLabel ? `${fig.path} · ${fig.sizeLabel}` : fig.path,
    imageUrl: imgUrl,
    downloadUrl: fig.downloadUrl,
    downloadName: fig.name,
    downloadLabel: bi('下载原图', 'Download Image'),
    canvasKey: fig.canvasKey,
  }
  lightboxDialog.value?.showModal()
}

function closeLightbox() {
  if (lightboxDialog.value?.open) void closeDialogWithMotion(lightboxDialog.value)
}

function openCanvasFromLightbox() {
  const key = lightbox.value?.canvasKey || ''
  closeLightbox()
  emit('open-canvas', { runId: props.runId || '', spotlightKey: key })
}
</script>

<template>
  <div v-if="hasAnyDeliverable" class="chat-deliverables">
    <StatusNotice v-if="notice" kind="error" :message="notice" @dismiss="notice = ''" />

    <div v-if="deliverables.length" class="chat-deliverable-stack">
      <div
        v-for="card in deliverables"
        :key="card.id"
        class="chat-deliverable-card"
      >
        <div class="chat-deliverable-bar">
          <button
            type="button"
            class="chat-deliverable-meta"
            :aria-label="card.previewArtId ? bi(`预览 ${card.name}`, `Preview ${card.name}`) : bi(`在科研画布中查看 ${card.name}`, `Open ${card.name} in Research Canvas`)"
            @click="openDeliverableLightbox(card)"
          >
            <span class="chat-deliverable-badge" :class="card.cls">{{ card.tag }}</span>
            <span class="chat-deliverable-copy">
              <strong class="chat-deliverable-name" :title="card.path">{{ card.name }}</strong>
              <span class="chat-deliverable-sub">
                {{ card.typeLabel }}<template v-if="card.sizeLabel"> · {{ card.sizeLabel }}</template>
              </span>
            </span>
          </button>

          <div class="chat-deliverable-actions">
            <button
              type="button"
              class="chat-deliv-btn is-primary chat-deliverable-download"
              :class="{ 'is-done': downloadedId === card.id }"
              :disabled="Boolean(downloadingId)"
              :aria-label="downloadingId === card.id ? bi('下载中…', 'Saving…') : downloadedId === card.id ? bi('已下载', 'Saved') : bi(`下载 ${card.name}`, `Download ${card.name}`)"
              :title="downloadedId === card.id ? bi('已下载', 'Saved') : bi('下载文件', 'Download file')"
              @click="downloadFile(card.id, card.downloadUrl, card.name)"
            >
              <svg v-if="downloadedId === card.id" class="icon-check" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 13l4 4L19 7" /></svg>
              <svg v-else class="icon-dl" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11m0 0-3.8-3.8M12 15l3.8-3.8M5 19h14" /></svg>
            </button>
          </div>
        </div>
      </div>
    </div>

    <div v-else-if="standaloneFigures.length" class="chat-figure-grid">
      <div
        v-for="fig in standaloneFigures.slice(0, 4)"
        :key="fig.id"
        class="chat-figure-card"
      >
        <button
          type="button"
          class="chat-figure-thumb"
          :aria-label="bi(`放大查看 ${fig.name}`, `Zoom ${fig.name}`)"
          @click="openFigureLightbox(fig)"
        >
          <img v-if="blobUrls[fig.id]" :src="blobUrls[fig.id]" :alt="fig.name" loading="lazy" />
          <span v-else class="chat-figure-loading">{{ bi('加载图件…', 'Loading…') }}</span>
        </button>
        <div class="chat-figure-footer">
          <span class="chat-figure-name" :title="fig.path">{{ fig.name }}</span>
          <div class="chat-figure-btns">
            <button
              type="button"
              class="chat-deliv-btn is-secondary chat-figure-icon-btn"
              :title="bi('在科研画布中查看', 'Open in Research Canvas')"
              @click="emit('open-canvas', { runId: runId || '', artifactId: fig.id, spotlightKey: fig.canvasKey })"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2.5" /><path d="M15 4v16" /></svg>
              <span>{{ bi('科研画布', 'Canvas') }}</span>
            </button>
            <button
              v-if="fig.downloadUrl"
              type="button"
              class="chat-deliv-btn is-primary chat-figure-icon-btn"
              :title="bi('下载原图', 'Download')"
              :disabled="Boolean(downloadingId)"
              @click="downloadFile(fig.id, fig.downloadUrl, fig.name)"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11m0 0-4-4m4 4 4-4M5 19h14" /></svg>
              <span>{{ downloadingId === fig.id ? bi('下载中…', 'Downloading…') : bi('下载原图', 'Download') }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>

    <dialog
      ref="lightboxDialog"
      class="deliverable-lightbox-dialog"
      :aria-label="lightbox?.title || bi('产物预览', 'Artifact preview')"
      @click="e => { if (e.target === lightboxDialog) closeLightbox() }"
    >
      <div v-if="lightbox" class="deliverable-lightbox-shell">
        <header class="deliverable-lightbox-head">
          <div class="deliverable-lightbox-title">
            <strong>{{ lightbox.title }}</strong>
            <span>{{ lightbox.subtitle }}</span>
          </div>
          <div class="deliverable-lightbox-actions">
            <button
              type="button"
              class="chat-deliv-btn is-secondary"
              @click="openCanvasFromLightbox"
            >
              {{ bi('在科研画布中打开', 'Open in Canvas') }}
            </button>
            <button
              v-if="lightbox.downloadUrl"
              type="button"
              class="chat-deliv-btn is-primary"
              @click="downloadFile('lightbox', lightbox.downloadUrl, lightbox.downloadName)"
            >
              {{ lightbox.downloadLabel }}
            </button>
            <button
              type="button"
              class="deliverable-lightbox-close"
              :aria-label="bi('关闭预览', 'Close preview')"
              @click="closeLightbox"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg>
            </button>
          </div>
        </header>
        <div class="deliverable-lightbox-body">
          <img :src="lightbox.imageUrl" :alt="lightbox.title" />
        </div>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.chat-deliverables {
  margin-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.chat-deliverable-stack {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.chat-deliverable-card {
  border: 1px solid var(--line);
  border-radius: var(--radius-surface, 16px);
  background: var(--surface-glass-card, var(--surface-card));
  box-shadow: var(--shadow-card);
  overflow: hidden;
  transition: border-color 180ms var(--ease-out), box-shadow 180ms var(--ease-out);
}

.chat-deliverable-card:hover {
  border-color: color-mix(in srgb, var(--accent) 22%, var(--line));
  box-shadow: var(--shadow-card-hover, var(--shadow-card));
}

.chat-deliverable-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
}

button.chat-deliverable-meta {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  text-align: start;
  gap: 11px;
  min-width: 0;
  min-height: 44px;
  flex: 1 1 auto;
  padding: 2px 0;
  border: 0;
  background: transparent;
  box-shadow: none;
  border-radius: 8px;
}

button.chat-deliverable-meta:hover:not(:disabled) {
  background: transparent;
  border: 0;
  box-shadow: none;
}

button.chat-deliverable-meta:hover .chat-deliverable-name {
  color: var(--accent);
  text-decoration: none;
}

.chat-deliverable-badge {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  height: 36px;
  padding: 0 8px;
  border-radius: 10px;
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--ink);
}

.chat-deliverable-badge.is-pptx {
  background: color-mix(in srgb, #e05d3a 13%, var(--surface-card));
  border-color: color-mix(in srgb, #e05d3a 32%, transparent);
  color: #c2410c;
}

[data-theme-mode="dark"] .chat-deliverable-badge.is-pptx {
  color: #fb923c;
}

.chat-deliverable-badge.is-docx {
  background: color-mix(in srgb, #2563eb 12%, var(--surface-card));
  border-color: color-mix(in srgb, #2563eb 30%, transparent);
  color: #1d4ed8;
}

[data-theme-mode="dark"] .chat-deliverable-badge.is-docx {
  color: #60a5fa;
}

.chat-deliverable-badge.is-xlsx {
  background: color-mix(in srgb, #16a34a 12%, var(--surface-card));
  border-color: color-mix(in srgb, #16a34a 30%, transparent);
  color: #15803d;
}

[data-theme-mode="dark"] .chat-deliverable-badge.is-xlsx {
  color: #4ade80;
}

.chat-deliverable-badge.is-pdf {
  background: color-mix(in srgb, #dc2626 11%, var(--surface-card));
  border-color: color-mix(in srgb, #dc2626 28%, transparent);
  color: #b91c1c;
}

[data-theme-mode="dark"] .chat-deliverable-badge.is-pdf {
  color: #f87171;
}

.chat-deliverable-badge.is-html {
  background: color-mix(in srgb, #0891b2 12%, var(--surface-card));
  border-color: color-mix(in srgb, #0891b2 30%, transparent);
  color: #0e7490;
}

[data-theme-mode="dark"] .chat-deliverable-badge.is-html {
  color: #38bdf8;
}

.chat-deliverable-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.chat-deliverable-name {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-deliverable-sub {
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.chat-deliverable-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
}

.chat-deliv-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 32px;
  padding: 0 13px;
  border-radius: var(--radius-pill, 999px);
  font-size: 12.5px;
  font-weight: 550;
  letter-spacing: -0.005em;
  line-height: 1;
  cursor: pointer;
  white-space: nowrap;
  transition:
    background-color 180ms var(--ease-out),
    border-color 180ms var(--ease-out),
    color 180ms var(--ease-out),
    box-shadow 200ms var(--ease-out),
    transform 160ms var(--ease-spring, var(--ease-out));
}

.chat-deliv-btn:active:not(:disabled) {
  transform: translateY(0) scale(0.965);
}

.chat-deliv-btn:disabled {
  opacity: 0.58;
  cursor: wait;
}

.chat-deliv-btn svg {
  width: 13.5px;
  height: 13.5px;
  flex: 0 0 auto;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.85;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: transform 180ms var(--ease-out);
}

.chat-deliv-btn.is-secondary {
  border: 1px solid var(--line);
  background: var(--button-bg, var(--surface-card));
  color: var(--muted);
  box-shadow: var(--control-shadow);
}

.chat-deliv-btn.is-secondary:hover:not(:disabled) {
  background: var(--surface-card);
  border-color: color-mix(in srgb, var(--accent) 28%, var(--line));
  color: var(--ink);
  box-shadow: 0 3px 10px -4px rgb(15 27 24 / 12%), inset 0 1px 0 var(--inset-highlight);
  transform: translateY(-1px);
}

.chat-deliv-btn.is-primary {
  border: 1px solid color-mix(in srgb, var(--accent) 28%, transparent);
  background: color-mix(in srgb, var(--accent) 10%, var(--surface-card));
  color: var(--accent);
  font-weight: 600;
  box-shadow:
    0 2px 8px -3px color-mix(in srgb, var(--accent) 22%, transparent),
    inset 0 1px 0 var(--inset-highlight);
}

.chat-deliv-btn.is-primary:hover:not(:disabled) {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--button-primary-ink);
  box-shadow:
    0 8px 18px -6px color-mix(in srgb, var(--accent) 48%, transparent),
    inset 0 1px 0 rgb(255 255 255 / 28%);
  transform: translateY(-1px);
}

.chat-deliv-btn.is-primary:hover:not(:disabled) .icon-dl {
  transform: translateY(1.2px);
}

.chat-deliv-btn.is-primary.is-done {
  border-color: color-mix(in srgb, var(--success) 34%, transparent);
  background: color-mix(in srgb, var(--success-soft) 85%, var(--surface-card));
  color: var(--success);
}

[data-theme-mode="dark"] .chat-deliv-btn.is-primary {
  border-color: color-mix(in srgb, var(--accent) 34%, transparent);
  background: color-mix(in srgb, var(--accent) 14%, var(--surface-card));
  box-shadow: 0 2px 10px -4px rgb(0 0 0 / 35%), inset 0 1px 0 rgb(255 255 255 / 8%);
}

[data-theme-mode="dark"] .chat-deliv-btn.is-primary:hover:not(:disabled) {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--button-primary-ink);
  box-shadow: 0 8px 20px -6px color-mix(in srgb, var(--accent) 46%, transparent);
}

.chat-deliverable-actions .chat-deliverable-download {
  width: 36px;
  height: 36px;
  min-width: 36px;
  min-height: 36px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 9px;
  background: transparent;
  color: var(--muted);
  box-shadow: none;
}

.chat-deliverable-actions .chat-deliverable-download svg {
  width: 18px;
  height: 18px;
}

.chat-deliverable-actions .chat-deliverable-download:hover:not(:disabled),
.chat-deliverable-actions .chat-deliverable-download.is-done {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: transparent;
  box-shadow: none;
  transform: none;
}

@media (pointer: coarse) {
  .chat-deliverable-actions .chat-deliverable-download {
    width: 44px;
    min-height: 44px;
    height: 44px;
  }
}

.chat-figure-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr));
  gap: 10px;
}

.chat-figure-card {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: var(--radius-card);
  background: var(--surface-card);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.chat-figure-thumb,
.chat-figure-thumb:hover:not(:disabled),
.chat-figure-thumb:active:not(:disabled) {
  width: 100%;
  min-width: 0;
  border: 0;
  border-radius: 0;
  box-shadow: none;
  transform: none;
  padding: 0;
  background: var(--surface-subtle);
  aspect-ratio: 16 / 10;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  cursor: zoom-in;
}

.chat-figure-thumb:focus-visible {
  outline-offset: -3px;
}

.chat-figure-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  border-radius: 0;
  object-fit: contain;
}

.chat-figure-loading {
  font-size: 12px;
  color: var(--muted);
}

.chat-figure-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border-top: 1px solid var(--line);
}

.chat-figure-name {
  flex: 1 1 12ch;
  min-width: 0;
  font-size: 12px;
  font-weight: 500;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-figure-btns {
  display: flex;
  flex-wrap: wrap;
  margin-inline-start: auto;
  align-items: center;
  gap: var(--space-2);
}

.chat-figure-btns .chat-figure-icon-btn {
  padding-inline: var(--space-3);
  height: auto;
  font-size: calc(13px * var(--font-scale, 1));
}

.chat-figure-icon-btn svg {
  width: 16px;
  height: 16px;
}

@media (pointer: coarse) {
  .chat-figure-btns .chat-figure-icon-btn { min-height: 44px; }
}

.deliverable-lightbox-dialog {
  width: min(94vw, 1180px);
  max-height: 92vh;
  padding: 0;
  border: 1px solid var(--line-strong);
  border-radius: 16px;
  background: var(--paper);
  color: var(--ink);
  box-shadow: var(--shadow-float);
  overflow: hidden;
}

.deliverable-lightbox-dialog::backdrop {
  background: rgb(8 14 22 / 64%);
  backdrop-filter: blur(8px);
}

.deliverable-lightbox-shell {
  display: flex;
  flex-direction: column;
  max-height: 92vh;
}

.deliverable-lightbox-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--line);
  background: var(--surface-card);
  flex-wrap: wrap;
}

.deliverable-lightbox-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.deliverable-lightbox-title strong {
  font-size: 14px;
  color: var(--ink);
}

.deliverable-lightbox-title span {
  font-size: 12px;
  color: var(--muted);
}

.deliverable-lightbox-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.deliverable-lightbox-close {
  display: grid;
  place-items: center;
  flex: 0 0 34px;
  box-sizing: border-box;
  width: 34px;
  height: 34px;
  min-width: 34px;
  min-height: 34px;
  padding: 0;
  border-radius: 50%;
  border: 1px solid transparent;
  background: transparent;
  box-shadow: none;
  color: var(--muted);
  cursor: pointer;
  transition: background-color 150ms ease, color 150ms ease;
}

.deliverable-lightbox-close svg {
  width: 17px;
  height: 17px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
}

.deliverable-lightbox-close:hover:not(:disabled) {
  background: var(--surface-subtle);
  border-color: transparent;
  color: var(--ink);
  box-shadow: none;
}

.deliverable-lightbox-body {
  flex: 1 1 auto;
  overflow: auto;
  padding: 16px;
  background: var(--surface-subtle);
  display: flex;
  justify-content: center;
  align-items: flex-start;
}

.deliverable-lightbox-body img {
  display: block;
  max-width: 100%;
  height: auto;
  border-radius: 10px;
  box-shadow: 0 6px 24px rgb(0 0 0 / 16%);
}
</style>
