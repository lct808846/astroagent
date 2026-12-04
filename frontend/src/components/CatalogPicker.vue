<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { useRoute } from 'vue-router'
import type { CatalogEntry } from '../api/catalogs'
import { useI18n } from '../stores/locale'

const { bi, intlLocale } = useI18n()

interface CatalogProjectGroup {
  id: string
  name: string
  items: CatalogEntry[]
}

const props = withDefaults(
  defineProps<{
    modelValue?: string | null
    entries: readonly CatalogEntry[]
    ariaLabel?: string
    placeholder?: string
    disabled?: boolean
    variant?: 'default' | 'compact'
    preferProjectId?: string
    selectedIds?: readonly string[]
    disabledIds?: readonly string[]
    keepOpenOnSelect?: boolean
  }>(),
  {
    modelValue: '',
    ariaLabel: '',
    placeholder: '',
    disabled: false,
    variant: 'default',
    preferProjectId: '',
    selectedIds: () => [],
    disabledIds: () => [],
    keepOpenOnSelect: false,
  },
)

const resolvedAriaLabel = computed(() => props.ariaLabel || bi('选择星表', 'Select catalog'))
const resolvedPlaceholder = computed(() => props.placeholder || bi('按项目选择星表…', 'Select catalog by group…'))

const emit = defineEmits<{
  'update:modelValue': [value: string]
  select: [entry: CatalogEntry]
}>()

const route = useRoute()
const generatedId = useId()
const popupId = `catalog-picker-${generatedId}`
const triggerRef = ref<HTMLButtonElement | null>(null)
const popupRef = ref<HTMLElement | null>(null)
const searchRef = ref<HTMLInputElement | null>(null)
const open = ref(false)
const query = ref('')
const activeProjectId = ref('')
const left = ref(12)
const top = ref(12)
const width = ref(500)
const placement = ref<'below' | 'above'>('below')

const selectedIdSet = computed(() => new Set(props.selectedIds))
const disabledIdSet = computed(() => new Set(props.disabledIds))

const selectedEntry = computed(() =>
  props.modelValue ? props.entries.find(entry => entry.id === props.modelValue) || null : null,
)

const allGroups = computed<CatalogProjectGroup[]>(() => {
  const byProject = new Map<string, CatalogProjectGroup>()
  for (const entry of props.entries) {
    const existing = byProject.get(entry.group_id)
    if (existing) {
      existing.items.push(entry)
    } else {
      byProject.set(entry.group_id, {
        id: entry.group_id,
        name: entry.group_name === '公共天文数据库' ? bi('未分类', 'Uncategorized') : entry.group_name,
        items: [entry],
      })
    }
  }
  const groups = [...byProject.values()]
  if (props.preferProjectId) {
    groups.sort((a, b) => {
      if (a.id === props.preferProjectId) return -1
      if (b.id === props.preferProjectId) return 1
      return a.name.localeCompare(b.name, intlLocale.value)
    })
  } else {
    groups.sort((a, b) => a.name.localeCompare(b.name, intlLocale.value))
  }
  return groups
})

const showProjectRail = computed(() => allGroups.value.length > 1)

const searchFilteredGroups = computed<CatalogProjectGroup[]>(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return allGroups.value
  const result: CatalogProjectGroup[] = []
  for (const group of allGroups.value) {
    const groupMatches = group.name.toLowerCase().includes(q)
    const items = groupMatches
      ? group.items
      : group.items.filter(entry =>
        entry.name.toLowerCase().includes(q)
        || entry.key.toLowerCase().includes(q)
        || `cat.${entry.key}`.toLowerCase().includes(q)
        || entry.tags.some(tag => tag.toLowerCase().includes(q)),
      )
    if (items.length) {
      result.push({ ...group, items })
    }
  }
  return result
})

const totalMatchedEntries = computed(() =>
  searchFilteredGroups.value.reduce((sum, group) => sum + group.items.length, 0),
)

const visibleGroups = computed<CatalogProjectGroup[]>(() => {
  if (!activeProjectId.value) return searchFilteredGroups.value
  return searchFilteredGroups.value.filter(group => group.id === activeProjectId.value)
})

const totalVisibleCount = computed(() =>
  visibleGroups.value.reduce((sum, group) => sum + group.items.length, 0),
)

function position() {
  if (!triggerRef.value || !popupRef.value) return
  const rect = triggerRef.value.getBoundingClientRect()
  const vw = window.innerWidth
  const vh = window.innerHeight
  const baseWidth = showProjectRail.value ? 520 : 380
  const desiredWidth = Math.min(Math.max(Math.round(rect.width), baseWidth), Math.min(580, vw - 24))
  width.value = desiredWidth
  left.value = Math.max(12, Math.min(rect.left, vw - desiredWidth - 12))

  const estimatedHeight = Math.min(popupRef.value.scrollHeight || 360, 410)
  const below = vh - rect.bottom - 14
  const above = rect.top - 14
  placement.value = below >= Math.min(estimatedHeight, 260) || below >= above ? 'below' : 'above'
  const rawTop = placement.value === 'below' ? rect.bottom + 6 : rect.top - estimatedHeight - 6
  top.value = Math.max(12, Math.min(rawTop, vh - Math.min(estimatedHeight, vh - 24) - 12))
}

async function openMenu() {
  if (props.disabled || open.value) return
  query.value = ''
  const defaultProject = selectedEntry.value?.group_id || props.preferProjectId || ''
  activeProjectId.value = allGroups.value.some(group => group.id === defaultProject) ? defaultProject : ''
  open.value = true
  await nextTick()
  if (!open.value || !popupRef.value) return
  if (typeof popupRef.value.showPopover === 'function' && !popupRef.value.matches(':popover-open')) {
    try {
      popupRef.value.showPopover()
    } catch { /* ignore */ }
  }
  position()
  await nextTick()
  position()
  searchRef.value?.focus({ preventScroll: true })
}

function closeMenu(restoreFocus = false) {
  if (!open.value) return
  if (popupRef.value && typeof popupRef.value.hidePopover === 'function') {
    try {
      if (popupRef.value.matches(':popover-open')) popupRef.value.hidePopover()
    } catch { /* ignore */ }
  }
  open.value = false
  if (restoreFocus) {
    void nextTick(() => triggerRef.value?.focus({ preventScroll: true }))
  }
}

function toggleMenu() {
  if (open.value) closeMenu(true)
  else void openMenu()
}

function isOptionSelected(entry: CatalogEntry) {
  return entry.id === props.modelValue || selectedIdSet.value.has(entry.id)
}

function isOptionDisabled(entry: CatalogEntry) {
  return disabledIdSet.value.has(entry.id)
}

function choose(entry: CatalogEntry) {
  if (isOptionDisabled(entry)) return
  emit('update:modelValue', entry.id)
  emit('select', entry)
  if (!props.keepOpenOnSelect) {
    closeMenu(true)
  }
}

function onTriggerKeydown(event: KeyboardEvent) {
  if (props.disabled) return
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'Enter' || event.key === ' ') {
    if (!open.value) {
      event.preventDefault()
      void openMenu()
    }
  }
}

function onPopupKeydown(event: KeyboardEvent) {
  if (!open.value || !popupRef.value) return
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    closeMenu(true)
    return
  }
  const items = Array.from(
    popupRef.value.querySelectorAll<HTMLButtonElement>('button[role="option"]:not(:disabled)'),
  )
  if (!items.length) return
  const activeEl = document.activeElement as HTMLElement | null
  const currentIdx = items.indexOf(activeEl as HTMLButtonElement)
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    const nextIdx = currentIdx < 0 ? 0 : (currentIdx + 1) % items.length
    items[nextIdx]?.focus({ preventScroll: true })
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    const prevIdx = currentIdx <= 0 ? items.length - 1 : currentIdx - 1
    items[prevIdx]?.focus({ preventScroll: true })
  }
}

function onOutsidePointer(event: PointerEvent) {
  if (!open.value) return
  if (
    event.target instanceof Node
    && !triggerRef.value?.contains(event.target)
    && !popupRef.value?.contains(event.target)
  ) {
    closeMenu(false)
  }
}

function onViewportChange() {
  if (open.value) position()
}

watch(query, value => {
  if (value.trim() && activeProjectId.value) {
    const stillExists = searchFilteredGroups.value.some(group => group.id === activeProjectId.value)
    if (!stillExists) activeProjectId.value = ''
  }
  if (open.value) void nextTick(position)
})

watch(() => route.fullPath, () => closeMenu(false))
watch(() => props.disabled, value => { if (value) closeMenu(false) })

onMounted(() => {
  document.addEventListener('pointerdown', onOutsidePointer, true)
  window.addEventListener('resize', onViewportChange, { passive: true })
  window.addEventListener('scroll', onViewportChange, { capture: true, passive: true })
})

onBeforeUnmount(() => {
  closeMenu(false)
  document.removeEventListener('pointerdown', onOutsidePointer, true)
  window.removeEventListener('resize', onViewportChange)
  window.removeEventListener('scroll', onViewportChange, true)
})
</script>

<template>
  <div class="catalog-picker" :class="[`is-${variant}`, { 'is-open': open, 'is-disabled': disabled }]">
    <button
      ref="triggerRef"
      type="button"
      class="catalog-picker-trigger"
      :disabled="disabled"
      :aria-label="resolvedAriaLabel"
      :aria-expanded="open"
      :aria-controls="popupId"
      aria-haspopup="listbox"
      :title="selectedEntry ? `${selectedEntry.group_name} / ${selectedEntry.name} (cat.${selectedEntry.key})` : resolvedPlaceholder"
      @click.stop="toggleMenu"
      @keydown="onTriggerKeydown"
    >
      <template v-if="selectedEntry">
        <span class="catalog-picker-project-tag" :title="selectedEntry.group_name">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M3 7V5a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
          </svg>
          <span>{{ selectedEntry.group_name }}</span>
        </span>
        <span class="catalog-picker-sep" aria-hidden="true">/</span>
        <span class="catalog-picker-name">{{ selectedEntry.name }}</span>
        <code class="catalog-picker-key">cat.{{ selectedEntry.key }}</code>
      </template>
      <span v-else class="catalog-picker-placeholder">{{ resolvedPlaceholder }}</span>
      <svg class="catalog-picker-caret" viewBox="0 0 24 24" aria-hidden="true">
        <path d="m7 10 5 5 5-5" />
      </svg>
    </button>

    <Teleport to="body">
      <div
        v-if="open"
        :id="popupId"
        ref="popupRef"
        class="catalog-picker-popup"
        :class="{ 'has-rail': showProjectRail }"
        :data-placement="placement"
        popover="manual"
        role="dialog"
        :aria-label="resolvedAriaLabel"
        :style="{
          left: `${left}px`,
          top: `${top}px`,
          width: `${width}px`,
        }"
        @keydown="onPopupKeydown"
      >
        <div class="catalog-picker-head">
          <label class="catalog-picker-search">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="11" cy="11" r="7" />
              <path d="m20 20-3.5-3.5" />
            </svg>
            <input
              ref="searchRef"
              v-model="query"
              type="search"
              :placeholder="bi('搜索项目名、星表名或 cat.表名…', 'Search group, catalog, or cat.key…')"
              :aria-label="bi('筛选项目或星表', 'Filter group or catalog')"
            />
            <button
              v-if="query"
              type="button"
              class="catalog-picker-clear"
              :aria-label="bi('清空筛选', 'Clear filter')"
              @click="query = ''"
            >
              ×
            </button>
          </label>
        </div>

        <div class="catalog-picker-columns">
          <nav v-if="showProjectRail" class="catalog-picker-rail" :aria-label="bi('按所属项目筛选', 'Filter by group')">
            <button
              type="button"
              class="catalog-picker-rail-item"
              :aria-pressed="!activeProjectId"
              @click="activeProjectId = ''"
            >
              <span class="catalog-picker-rail-name">{{ bi('全部项目', 'All Groups') }}</span>
              <small>{{ totalMatchedEntries }}</small>
            </button>
            <button
              v-for="group in searchFilteredGroups"
              :key="group.id"
              type="button"
              class="catalog-picker-rail-item"
              :aria-pressed="activeProjectId === group.id"
              :title="group.name"
              @click="activeProjectId = group.id"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M3 7V5a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
              </svg>
              <span class="catalog-picker-rail-name">{{ group.name }}</span>
              <small>{{ group.items.length }}</small>
            </button>
          </nav>

          <div class="catalog-picker-body" role="listbox" :aria-label="resolvedAriaLabel">
            <template v-if="totalVisibleCount">
              <section v-for="group in visibleGroups" :key="group.id" class="catalog-picker-group">
                <header v-if="!activeProjectId || !showProjectRail" class="catalog-picker-group-head">
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M3 7V5a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
                  </svg>
                  <span>{{ group.name }}</span>
                  <small>{{ bi(`${group.items.length} 张`, `${group.items.length}`) }}</small>
                </header>
                <button
                  v-for="entry in group.items"
                  :key="entry.id"
                  type="button"
                  role="option"
                  class="catalog-picker-option"
                  :disabled="isOptionDisabled(entry)"
                  :aria-selected="isOptionSelected(entry)"
                  @click.stop="choose(entry)"
                >
                  <span class="catalog-picker-opt-main">
                    <span class="catalog-picker-opt-top">
                      <strong>{{ entry.name }}</strong>
                      <span class="catalog-picker-opt-ver">v{{ entry.latest_version }}</span>
                    </span>
                    <span class="catalog-picker-opt-sub">
                      <code>cat.{{ entry.key }}</code>
                      <span v-for="tag in entry.tags.slice(0, 2)" :key="tag" class="catalog-picker-opt-tag">{{ tag }}</span>
                    </span>
                  </span>
                  <span v-if="isOptionSelected(entry)" class="catalog-picker-check" aria-hidden="true">✓</span>
                </button>
              </section>
            </template>
            <p v-else class="catalog-picker-empty">{{ bi('没有匹配的项目或星表', 'No matching group or catalog') }}</p>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.catalog-picker {
  position: relative;
  display: flex;
  width: 100%;
  min-width: 0;
  max-width: 100%;
}

.catalog-picker-trigger {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-width: 0;
  min-height: 38px;
  padding: 5px 10px 5px 9px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-control);
  background: var(--surface-card, var(--paper));
  box-shadow: none;
  color: var(--ink);
  font: 400 13px/1.4 var(--font-ui);
  text-align: left;
  cursor: pointer;
  transition: border-color 140ms ease, background-color 140ms ease, box-shadow 140ms ease;
}

.catalog-picker.is-compact .catalog-picker-trigger {
  min-height: 34px;
  padding: 4px 9px 4px 8px;
  font-size: 12.5px;
}

.catalog-picker-trigger:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--accent) 44%, var(--line-strong));
  background: var(--surface-card, var(--paper));
  transform: none;
  box-shadow: none;
}

.catalog-picker.is-open .catalog-picker-trigger,
.catalog-picker-trigger:focus-visible {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 18%, transparent);
  outline: none;
}

.catalog-picker-trigger:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.catalog-picker-project-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: 0 1 auto;
  max-width: 42%;
  min-width: 0;
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 11.5px;
  font-weight: 580;
}

.catalog-picker-project-tag svg {
  width: 12px;
  height: 12px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.85;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.catalog-picker-project-tag span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-picker-sep {
  color: var(--ink-tertiary, var(--muted));
  font-size: 12px;
  flex: none;
}

.catalog-picker-name {
  flex: 1 1 auto;
  min-width: 0;
  font-weight: 560;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-picker-key {
  flex: none;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  display: none;
}

@media (min-width: 1280px) {
  .catalog-picker:not(.is-compact) .catalog-picker-key {
    display: inline;
  }
}

.catalog-picker-placeholder {
  flex: 1 1 auto;
  min-width: 0;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-picker-caret {
  width: 14px;
  height: 14px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  color: var(--muted);
  transition: transform 160ms ease;
}

.catalog-picker.is-open .catalog-picker-caret {
  transform: rotate(180deg);
  color: var(--accent);
}
</style>

<style>
.catalog-picker-popup {
  position: fixed;
  margin: 0;
  padding: 0;
  max-height: min(410px, calc(100vh - 28px));
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--line-strong);
  border-radius: calc(var(--radius-control, 8px) + 6px);
  background: var(--specular-spot, none), var(--surface-glass-float, var(--surface-card, #fff));
  -webkit-backdrop-filter: blur(22px) saturate(165%);
  backdrop-filter: blur(22px) saturate(165%);
  box-shadow: var(--shadow-float, 0 18px 44px rgb(15 23 42 / 18%));
  color: var(--ink);
  z-index: 9999;
}

.catalog-picker-popup::backdrop {
  background: transparent;
  pointer-events: none;
}

.catalog-picker-head {
  padding: 9px 10px;
  border-bottom: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-subtle) 78%, transparent);
  flex: none;
}

.catalog-picker-search {
  display: flex;
  align-items: center;
  gap: 7px;
  min-height: 34px;
  padding: 0 9px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-control, 8px);
  background: var(--paper);
}

.catalog-picker-search:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 16%, transparent);
}

.catalog-picker-search svg {
  width: 14px;
  height: 14px;
  flex: none;
  fill: none;
  stroke: var(--muted);
  stroke-width: 1.8;
  stroke-linecap: round;
}

.catalog-picker-search input {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 32px;
  padding: 0;
  border: 0 !important;
  background: transparent !important;
  box-shadow: none !important;
  font-size: 12.5px;
  color: var(--ink);
}

.catalog-picker-search input:focus {
  outline: none;
}

.catalog-picker-clear {
  display: inline-grid;
  place-items: center;
  width: 20px;
  height: 20px;
  min-height: 20px;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  box-shadow: none;
  color: var(--muted);
  font-size: 14px;
  line-height: 1;
}

.catalog-picker-clear:hover:not(:disabled) {
  background: var(--hover-veil);
  color: var(--ink);
  transform: none;
  box-shadow: none;
}

.catalog-picker-columns {
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  max-height: 340px;
}

.catalog-picker-rail {
  width: 186px;
  flex: 0 0 186px;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 6px;
  border-right: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-subtle) 64%, transparent);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.catalog-picker-rail-item {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-height: 32px;
  padding: 5px 8px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  box-shadow: none;
  color: var(--ink);
  font-size: 12px;
  font-weight: 520;
  text-align: left;
  cursor: pointer;
}

.catalog-picker-rail-item:hover:not(:disabled) {
  background: var(--hover-veil);
  border-color: var(--line);
  transform: none;
  box-shadow: none;
}

.catalog-picker-rail-item[aria-pressed='true'] {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent) 32%, var(--line));
  color: var(--accent);
  font-weight: 600;
}

.catalog-picker-rail-item svg {
  width: 13px;
  height: 13px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: 0.8;
}

.catalog-picker-rail-name {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-picker-rail-item small {
  flex: none;
  font-size: 11px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.catalog-picker-body {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.catalog-picker-group {
  display: grid;
  gap: 3px;
}

.catalog-picker-group-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px 3px;
  font-size: 11.5px;
  font-weight: 620;
  color: var(--muted);
}

.catalog-picker-group-head svg {
  width: 13px;
  height: 13px;
  flex: none;
  fill: none;
  stroke: var(--accent);
  stroke-width: 1.85;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.catalog-picker-group-head span {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-picker-group-head small {
  flex: none;
  font-size: 11px;
  font-weight: 500;
  color: var(--ink-tertiary, var(--muted));
  font-variant-numeric: tabular-nums;
}

.catalog-picker-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  min-height: 44px;
  padding: 7px 10px;
  border: 1px solid transparent;
  border-radius: var(--radius-control, 8px);
  background: transparent;
  box-shadow: none;
  color: var(--ink);
  text-align: left;
  cursor: pointer;
  transition: background-color 120ms ease, border-color 120ms ease, color 120ms ease;
}

.catalog-picker-option:hover:not(:disabled),
.catalog-picker-option:focus-visible:not(:disabled) {
  background: var(--hover-veil, var(--surface-subtle));
  border-color: var(--line);
  outline: none;
  transform: none;
  box-shadow: none;
}

.catalog-picker-option[aria-selected='true'] {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent) 32%, var(--line));
}

.catalog-picker-option:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.catalog-picker-opt-main {
  display: grid;
  gap: 3px;
  flex: 1 1 auto;
  min-width: 0;
}

.catalog-picker-opt-top {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.catalog-picker-opt-top strong {
  font-size: 13px;
  font-weight: 580;
  line-height: 1.35;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.catalog-picker-option[aria-selected='true'] .catalog-picker-opt-top strong {
  color: var(--accent);
}

.catalog-picker-opt-ver {
  flex: none;
  padding: 0 6px;
  border-radius: 999px;
  background: var(--surface-tint);
  color: var(--muted);
  font-size: 10.5px;
  font-weight: 560;
  font-variant-numeric: tabular-nums;
}

.catalog-picker-opt-sub {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  font-size: 11px;
  color: var(--muted);
}

.catalog-picker-opt-sub code {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--accent);
}

.catalog-picker-opt-tag {
  padding: 0 5px;
  border-radius: 4px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  font-size: 10.5px;
  color: var(--muted);
}

.catalog-picker-check {
  flex: none;
  font-size: 13px;
  font-weight: 700;
  color: var(--accent);
}

.catalog-picker-empty {
  margin: 0;
  padding: 18px 12px;
  font-size: 12.5px;
  color: var(--muted);
  text-align: center;
}

@media (max-width: 560px) {
  .catalog-picker-columns {
    flex-direction: column;
  }

  .catalog-picker-rail {
    width: 100%;
    flex: none;
    max-height: 116px;
    border-right: 0;
    border-bottom: 1px solid var(--line);
  }
}
</style>
