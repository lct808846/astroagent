<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useId, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from '../stores/locale'

const props = withDefaults(
  defineProps<{
    modelValue: string | null | undefined
    id?: string
    ariaLabel?: string
    placeholder?: string
    min?: string
    max?: string
    rangeStart?: string
    rangeEnd?: string
    disabled?: boolean
    required?: boolean
    variant?: 'default' | 'compact'
  }>(),
  {
    id: undefined,
    ariaLabel: undefined,
    placeholder: '',
    min: undefined,
    max: undefined,
    rangeStart: undefined,
    rangeEnd: undefined,
    disabled: false,
    required: false,
    variant: 'default',
  },
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
  change: [value: string]
}>()

const { bi, locale } = useI18n()
const route = useRoute()
const generatedId = useId()
const panelId = `ui-date-panel-${generatedId}`
const wrap = ref<HTMLElement | null>(null)
const trigger = ref<HTMLButtonElement | null>(null)
const popup = ref<HTMLElement | null>(null)
const popupTarget = shallowRef<HTMLElement | string>('body')
const open = ref(false)
const mode = ref<'day' | 'month' | 'year'>('day')
const left = ref(12)
const top = ref(12)
const placement = ref<'below' | 'above'>('below')

const todayIso = computed(() => {
  const now = new Date()
  return formatIso(now.getFullYear(), now.getMonth() + 1, now.getDate())
})

function pad2(n: number): string {
  return String(n).padStart(2, '0')
}

function formatIso(year: number, month: number, day: number): string {
  return `${String(year).padStart(4, '0')}-${pad2(month)}-${pad2(day)}`
}

function parseIso(value: string | null | undefined): { year: number; month: number; day: number } | null {
  if (!value) return null
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim())
  if (!match) return null
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  if (month < 1 || month > 12 || day < 1 || day > 31) return null
  return { year, month, day }
}

const initialParsed = parseIso(props.modelValue)
const nowInit = new Date()
const viewYear = ref(initialParsed?.year ?? nowInit.getFullYear())
const viewMonth = ref(initialParsed?.month ?? (nowInit.getMonth() + 1))

const normalizedValue = computed(() => (parseIso(props.modelValue) ? props.modelValue!.trim() : ''))
const hasValue = computed(() => Boolean(normalizedValue.value))
const canClear = computed(() => hasValue.value && !props.disabled && !props.required)
const displayLabel = computed(() =>
  normalizedValue.value || props.placeholder || bi('选择日期', 'Select date'),
)

const weekdays = computed(() =>
  locale.value === 'en'
    ? ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su']
    : ['一', '二', '三', '四', '五', '六', '日'],
)

const monthLabels = computed(() =>
  locale.value === 'en'
    ? ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
    : ['1 月', '2 月', '3 月', '4 月', '5 月', '6 月', '7 月', '8 月', '9 月', '10 月', '11 月', '12 月'],
)

const yearPageStart = computed(() => Math.floor(viewYear.value / 12) * 12)
const yearGrid = computed(() => Array.from({ length: 12 }, (_, idx) => yearPageStart.value + idx))

const headerTitle = computed(() => {
  if (mode.value === 'year') {
    return `${yearPageStart.value} – ${yearPageStart.value + 11}`
  }
  if (mode.value === 'month') {
    return locale.value === 'en' ? `${viewYear.value}` : `${viewYear.value} 年`
  }
  if (locale.value === 'en') {
    return `${monthLabels.value[viewMonth.value - 1]} ${viewYear.value}`
  }
  return `${viewYear.value} 年 ${viewMonth.value} 月`
})

function isDateDisabled(iso: string): boolean {
  if (props.min && iso < props.min) return true
  if (props.max && iso > props.max) return true
  return false
}

const todayDisabled = computed(() => isDateDisabled(todayIso.value))

interface CalendarCell {
  iso: string
  day: number
  outside: boolean
  disabled: boolean
  selected: boolean
  today: boolean
  inRange: boolean
  rangeEdge: boolean
}

const calendarCells = computed<CalendarCell[]>(() => {
  const year = viewYear.value
  const month = viewMonth.value
  const firstDow = (new Date(year, month - 1, 1).getDay() + 6) % 7 // Monday = 0
  const daysInMonth = new Date(year, month, 0).getDate()
  const prevMonthYear = month === 1 ? year - 1 : year
  const prevMonth = month === 1 ? 12 : month - 1
  const daysInPrevMonth = new Date(prevMonthYear, prevMonth, 0).getDate()
  const nextMonthYear = month === 12 ? year + 1 : year
  const nextMonth = month === 12 ? 1 : month + 1

  const rStart = parseIso(props.rangeStart) ? props.rangeStart!.trim() : ''
  const rEnd = parseIso(props.rangeEnd) ? props.rangeEnd!.trim() : ''
  const lo = rStart && rEnd ? (rStart <= rEnd ? rStart : rEnd) : ''
  const hi = rStart && rEnd ? (rStart <= rEnd ? rEnd : rStart) : ''

  const cells: CalendarCell[] = []
  for (let i = 0; i < 42; i++) {
    let cellYear = year
    let cellMonth = month
    let cellDay: number
    let outside = false
    if (i < firstDow) {
      cellYear = prevMonthYear
      cellMonth = prevMonth
      cellDay = daysInPrevMonth - firstDow + i + 1
      outside = true
    } else if (i >= firstDow + daysInMonth) {
      cellYear = nextMonthYear
      cellMonth = nextMonth
      cellDay = i - firstDow - daysInMonth + 1
      outside = true
    } else {
      cellDay = i - firstDow + 1
    }
    const iso = formatIso(cellYear, cellMonth, cellDay)
    const selected = normalizedValue.value === iso
    const inRange = Boolean(lo && hi && iso > lo && iso < hi)
    const rangeEdge = Boolean((rStart && iso === rStart) || (rEnd && iso === rEnd))
    cells.push({
      iso,
      day: cellDay,
      outside,
      disabled: isDateDisabled(iso),
      selected,
      today: iso === todayIso.value,
      inRange,
      rangeEdge,
    })
  }
  return cells
})

function syncViewToValue() {
  const parsed = parseIso(props.modelValue) || parseIso(props.rangeStart) || parseIso(props.rangeEnd)
  if (parsed) {
    viewYear.value = parsed.year
    viewMonth.value = parsed.month
  } else {
    const now = new Date()
    viewYear.value = now.getFullYear()
    viewMonth.value = now.getMonth() + 1
  }
}

function position() {
  if (!wrap.value || !popup.value) return
  const rect = wrap.value.getBoundingClientRect()
  const vw = window.innerWidth
  const vh = window.innerHeight
  const width = Math.min(popup.value.offsetWidth || 292, vw - 24)
  left.value = Math.max(12, Math.min(rect.left, vw - width - 12))
  const height = Math.min(popup.value.offsetHeight || 328, vh - 24)
  const below = vh - rect.bottom - 12
  const above = rect.top - 12
  placement.value = below >= height || below >= above ? 'below' : 'above'
  const rawTop = placement.value === 'below' ? rect.bottom + 6 : rect.top - height - 6
  top.value = Math.max(12, Math.min(rawTop, vh - height - 12))
}

async function openPanel() {
  if (props.disabled || open.value) return
  syncViewToValue()
  mode.value = 'day'
  popupTarget.value = trigger.value?.closest<HTMLDialogElement>('dialog[open]') || 'body'
  open.value = true
  await nextTick()
  if (!open.value || !popup.value) return
  if (typeof popup.value.showPopover === 'function' && !popup.value.matches(':popover-open')) {
    try {
      popup.value.showPopover()
    } catch { /* ignore */ }
  }
  position()
  await nextTick()
  position()
}

function closePanel(restoreFocus = false) {
  if (!open.value) return
  if (popup.value && typeof popup.value.hidePopover === 'function') {
    try {
      if (popup.value.matches(':popover-open')) popup.value.hidePopover()
    } catch { /* ignore */ }
  }
  open.value = false
  if (restoreFocus) {
    void nextTick(() => trigger.value?.focus({ preventScroll: true }))
  }
}

function togglePanel() {
  if (open.value) closePanel(true)
  else void openPanel()
}

function commit(value: string) {
  const changed = value !== (props.modelValue || '')
  closePanel(true)
  if (changed) {
    emit('update:modelValue', value)
    emit('change', value)
  }
}

function selectDay(cell: CalendarCell) {
  if (cell.disabled) return
  commit(cell.iso)
}

function selectToday() {
  if (todayDisabled.value) return
  commit(todayIso.value)
}

function clearValue() {
  if (props.disabled || props.required) return
  const changed = Boolean(props.modelValue)
  if (open.value) closePanel(false)
  if (changed) {
    emit('update:modelValue', '')
    emit('change', '')
  }
}

function stepPrev() {
  if (mode.value === 'year') {
    viewYear.value -= 12
  } else if (mode.value === 'month') {
    viewYear.value -= 1
  } else if (viewMonth.value === 1) {
    viewMonth.value = 12
    viewYear.value -= 1
  } else {
    viewMonth.value -= 1
  }
}

function stepNext() {
  if (mode.value === 'year') {
    viewYear.value += 12
  } else if (mode.value === 'month') {
    viewYear.value += 1
  } else if (viewMonth.value === 12) {
    viewMonth.value = 1
    viewYear.value += 1
  } else {
    viewMonth.value += 1
  }
}

function cycleMode() {
  if (mode.value === 'day') mode.value = 'month'
  else if (mode.value === 'month') mode.value = 'year'
  else mode.value = 'day'
}

function pickMonth(month: number) {
  viewMonth.value = month
  mode.value = 'day'
}

function pickYear(year: number) {
  viewYear.value = year
  mode.value = 'month'
}

function onTriggerKeydown(event: KeyboardEvent) {
  if (props.disabled) return
  if (event.key === 'ArrowDown' || event.key === 'Enter' || event.key === ' ') {
    if (!open.value) {
      event.preventDefault()
      void openPanel()
    }
  } else if ((event.key === 'Backspace' || event.key === 'Delete') && canClear.value) {
    event.preventDefault()
    clearValue()
  }
}

function onPanelKeydown(event: KeyboardEvent) {
  if (!open.value) return
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopPropagation()
    closePanel(true)
  }
}

function onOutsidePointer(event: PointerEvent) {
  if (!open.value) return
  if (
    event.target instanceof Node
    && !wrap.value?.contains(event.target)
    && !popup.value?.contains(event.target)
  ) {
    closePanel(false)
  }
}

function onViewportChange() {
  if (open.value) position()
}

watch(() => route.fullPath, () => closePanel(false))
watch(() => props.disabled, value => { if (value) closePanel(false) })
watch(() => mode.value, () => { if (open.value) void nextTick(position) })

onMounted(() => {
  document.addEventListener('pointerdown', onOutsidePointer, true)
  window.addEventListener('resize', onViewportChange, { passive: true })
  window.addEventListener('scroll', onViewportChange, { capture: true, passive: true })
})

onBeforeUnmount(() => {
  closePanel(false)
  document.removeEventListener('pointerdown', onOutsidePointer, true)
  window.removeEventListener('resize', onViewportChange)
  window.removeEventListener('scroll', onViewportChange, true)
})
</script>

<template>
  <div
    ref="wrap"
    class="ui-date"
    :class="[`is-${variant}`, { 'is-open': open, 'is-disabled': disabled, 'has-value': hasValue, 'has-clear': canClear }]"
  >
    <input
      v-if="required"
      type="text"
      class="ui-date-native-required"
      :value="normalizedValue"
      required
      tabindex="-1"
      aria-hidden="true"
      @invalid.prevent="openPanel"
    />

    <button
      :id="id"
      ref="trigger"
      type="button"
      class="ui-date-trigger"
      :disabled="disabled"
      :aria-label="ariaLabel || placeholder || bi('选择日期', 'Select date')"
      :aria-expanded="open"
      :aria-controls="panelId"
      aria-haspopup="dialog"
      :title="hasValue ? normalizedValue : (placeholder || bi('选择日期', 'Select date'))"
      @click.stop="togglePanel"
      @keydown="onTriggerKeydown"
    >
      <svg class="ui-date-icon" viewBox="0 0 24 24" aria-hidden="true">
        <rect x="3.5" y="5" width="17" height="15.5" rx="3" />
        <path d="M8 3.2v3.3M16 3.2v3.3M3.5 9.8h17" />
      </svg>
      <span class="ui-date-value" :class="{ 'is-placeholder': !hasValue }">{{ displayLabel }}</span>
    </button>

    <button
      v-if="canClear"
      type="button"
      class="ui-date-clear"
      :aria-label="bi('清除日期', 'Clear date')"
      :title="bi('清除日期', 'Clear date')"
      @click.stop="clearValue"
    >
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d="M4.5 4.5l7 7M11.5 4.5l-7 7" />
      </svg>
    </button>

    <Teleport :to="popupTarget">
      <div
        v-if="open"
        :id="panelId"
        ref="popup"
        class="ui-date-popup"
        :data-placement="placement"
        popover="manual"
        role="dialog"
        :aria-label="ariaLabel || bi('选择日期', 'Date picker')"
        :style="{ left: `${left}px`, top: `${top}px` }"
        @keydown="onPanelKeydown"
      >
        <div class="ui-date-head">
          <button
            type="button"
            class="ui-date-nav-btn"
            :aria-label="mode === 'year' ? bi('上一段年份', 'Previous years') : mode === 'month' ? bi('上一年', 'Previous year') : bi('上个月', 'Previous month')"
            @click.stop="stepPrev"
          >
            <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M12.5 5.5 8 10l4.5 4.5" /></svg>
          </button>

          <button
            type="button"
            class="ui-date-title-btn"
            :title="mode === 'day' ? bi('切换月份与年份', 'Switch month or year') : mode === 'month' ? bi('切换年份范围', 'Switch year range') : bi('返回日历视图', 'Back to days')"
            @click.stop="cycleMode"
          >
            <span>{{ headerTitle }}</span>
            <svg class="ui-date-title-caret" :class="{ 'is-flipped': mode !== 'day' }" viewBox="0 0 16 16" aria-hidden="true">
              <path d="m4.5 6.2 3.5 3.6 3.5-3.6" />
            </svg>
          </button>

          <button
            type="button"
            class="ui-date-nav-btn"
            :aria-label="mode === 'year' ? bi('下一段年份', 'Next years') : mode === 'month' ? bi('下一年', 'Next year') : bi('下个月', 'Next month')"
            @click.stop="stepNext"
          >
            <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M7.5 5.5 12 10l-4.5 4.5" /></svg>
          </button>
        </div>

        <template v-if="mode === 'day'">
          <div class="ui-date-weekdays" aria-hidden="true">
            <span v-for="wd in weekdays" :key="wd">{{ wd }}</span>
          </div>
          <div class="ui-date-grid">
            <button
              v-for="cell in calendarCells"
              :key="cell.iso"
              type="button"
              class="ui-date-day"
              :class="{
                'is-outside': cell.outside,
                'is-today': cell.today,
                'is-selected': cell.selected,
                'is-in-range': cell.inRange,
                'is-range-edge': cell.rangeEdge && !cell.selected,
              }"
              :disabled="cell.disabled"
              :aria-pressed="cell.selected"
              :aria-label="cell.iso"
              @click.stop="selectDay(cell)"
            >
              <span>{{ cell.day }}</span>
            </button>
          </div>
        </template>

        <div v-else-if="mode === 'month'" class="ui-date-pick-grid">
          <button
            v-for="(label, idx) in monthLabels"
            :key="idx"
            type="button"
            class="ui-date-pick-cell"
            :class="{ 'is-active': viewMonth === idx + 1 }"
            @click.stop="pickMonth(idx + 1)"
          >
            {{ label }}
          </button>
        </div>

        <div v-else class="ui-date-pick-grid">
          <button
            v-for="yr in yearGrid"
            :key="yr"
            type="button"
            class="ui-date-pick-cell"
            :class="{ 'is-active': viewYear === yr }"
            @click.stop="pickYear(yr)"
          >
            {{ yr }}
          </button>
        </div>

        <div class="ui-date-footer">
          <button
            v-if="!required"
            type="button"
            class="ui-date-foot-btn"
            :disabled="!hasValue"
            @click.stop="clearValue"
          >
            {{ bi('清除', 'Clear') }}
          </button>
          <span v-else class="ui-date-foot-spacer" />
          <button
            type="button"
            class="ui-date-foot-btn is-accent"
            :disabled="todayDisabled"
            @click.stop="selectToday"
          >
            {{ bi('今天', 'Today') }}
          </button>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.ui-date {
  position: relative;
  display: flex;
  align-items: center;
  width: 100%;
  min-width: 0;
}

.ui-date-native-required {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  opacity: 0;
  pointer-events: none;
  margin: 0;
  padding: 0;
  border: 0;
}

.ui-date-trigger {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  min-height: 36px;
  padding: 6px 12px;
  border: 1px solid var(--line-strong);
  border-radius: var(--radius-control, 8px);
  background: var(--surface-card, var(--paper));
  box-shadow: inset 0 1px 2px rgb(0 0 0 / 4%);
  color: var(--ink);
  font: 400 13px/1.45 var(--font-ui);
  text-align: left;
  cursor: pointer;
  transition: border-color 140ms ease, background-color 140ms ease, box-shadow 140ms ease;
}

.ui-date.has-clear .ui-date-trigger {
  padding-right: 32px;
}

.ui-date.is-compact .ui-date-trigger {
  min-height: 32px;
  padding: 4px 10px;
  font-size: 12.5px;
}

.ui-date.is-compact.has-clear .ui-date-trigger {
  padding-right: 30px;
}

.ui-date-trigger:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--accent) 44%, var(--line-strong));
  background: var(--surface-card, var(--paper));
  box-shadow: inset 0 1px 2px rgb(0 0 0 / 4%);
  transform: none;
}

.ui-date-trigger:active:not(:disabled) {
  transform: none;
}

.ui-date.is-open .ui-date-trigger,
.ui-date-trigger:focus-visible {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 18%, transparent);
  outline: none;
}

.ui-date-trigger:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.ui-date-icon {
  width: 14px;
  height: 14px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.75;
  stroke-linecap: round;
  stroke-linejoin: round;
  color: var(--muted);
  transition: color 140ms ease;
}

.ui-date.is-open .ui-date-icon,
.ui-date.has-value .ui-date-icon {
  color: var(--accent);
}

.ui-date-value {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.ui-date-value.is-placeholder {
  color: color-mix(in srgb, var(--muted) 84%, transparent);
}

.ui-date-clear {
  position: absolute;
  right: 7px;
  top: 50%;
  transform: translateY(-50%);
  display: inline-grid;
  place-items: center;
  width: 20px;
  height: 20px;
  min-height: 20px;
  padding: 0;
  border: 0;
  border-radius: 999px;
  background: transparent;
  box-shadow: none;
  color: var(--muted);
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease;
}

.ui-date-clear:hover:not(:disabled) {
  background: var(--hover-veil, var(--surface-subtle));
  color: var(--ink);
  border-color: transparent;
  box-shadow: none;
  transform: translateY(-50%);
}

.ui-date-clear:active:not(:disabled) {
  transform: translateY(-50%) scale(0.92);
}

.ui-date-clear svg {
  width: 12px;
  height: 12px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
}
</style>

<style>
.ui-date-popup {
  position: fixed;
  margin: 0;
  width: 292px;
  max-width: calc(100vw - 24px);
  padding: 12px;
  border: 1px solid var(--line-strong);
  border-radius: calc(var(--radius-card, 12px) + 4px);
  background: var(--specular-spot, none), var(--surface-glass-float, var(--surface-card, #fff));
  -webkit-backdrop-filter: blur(22px) saturate(160%);
  backdrop-filter: blur(22px) saturate(160%);
  box-shadow: var(--shadow-float, 0 20px 50px rgb(15 23 42 / 18%));
  color: var(--ink);
  font-family: var(--font-ui);
  z-index: 9999;
  animation: menu-pop-in 170ms var(--ease-out, cubic-bezier(0.16, 1, 0.3, 1));
}

.ui-date-popup::backdrop {
  background: transparent;
  pointer-events: none;
}

.ui-date-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 10px;
}

.ui-date-nav-btn {
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  min-height: 30px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 999px;
  background: transparent;
  box-shadow: none;
  color: var(--muted);
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease, border-color 140ms ease;
}

.ui-date-nav-btn:hover:not(:disabled) {
  background: var(--hover-veil, var(--surface-subtle));
  border-color: var(--line);
  color: var(--ink);
  box-shadow: none;
  transform: none;
}

.ui-date-nav-btn svg {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.ui-date-title-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  min-height: 30px;
  padding: 4px 12px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: transparent;
  box-shadow: none;
  color: var(--ink);
  font: 600 13.5px/1.3 var(--font-ui);
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}

.ui-date-title-btn:hover:not(:disabled) {
  background: var(--hover-veil, var(--surface-subtle));
  border-color: var(--line);
  color: var(--accent);
  box-shadow: none;
  transform: none;
}

.ui-date-title-caret {
  width: 13px;
  height: 13px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: 0.72;
  transition: transform 160ms var(--ease-out, ease);
}

.ui-date-title-caret.is-flipped {
  transform: rotate(180deg);
}

.ui-date-weekdays {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  margin-bottom: 4px;
  text-align: center;
}

.ui-date-weekdays span {
  padding: 4px 0;
  font-size: 11px;
  font-weight: 600;
  color: var(--muted);
  user-select: none;
}

.ui-date-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 2px;
}

.ui-date-day {
  position: relative;
  display: inline-grid;
  place-items: center;
  width: 100%;
  height: 34px;
  min-height: 34px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 999px;
  background: transparent;
  box-shadow: none;
  color: var(--ink);
  font: 450 12.5px/1 var(--font-ui);
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  transition: background-color 130ms ease, color 130ms ease, border-color 130ms ease, transform 120ms ease;
}

.ui-date-day:hover:not(:disabled):not(.is-selected) {
  background: var(--hover-veil, var(--surface-subtle));
  border-color: var(--line);
  color: var(--ink);
  box-shadow: none;
  transform: none;
}

.ui-date-day.is-outside {
  color: var(--muted);
  opacity: 0.42;
}

.ui-date-day.is-in-range {
  background: var(--accent-soft);
  color: var(--accent);
  border-radius: 8px;
}

.ui-date-day.is-range-edge {
  border-color: color-mix(in srgb, var(--accent) 45%, var(--line));
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.ui-date-day.is-today:not(.is-selected) {
  border-color: color-mix(in srgb, var(--accent) 52%, transparent);
  color: var(--accent);
  font-weight: 650;
}

.ui-date-day.is-today:not(.is-selected)::after {
  content: '';
  position: absolute;
  bottom: 4px;
  width: 4px;
  height: 4px;
  border-radius: 999px;
  background: var(--accent);
}

.ui-date-day.is-selected {
  background: var(--button-primary-bg, var(--accent));
  border-color: var(--button-primary-border, var(--accent));
  color: #fff;
  font-weight: 620;
  box-shadow: 0 4px 12px -4px rgb(15 27 24 / 36%);
}

.ui-date-day.is-selected:hover:not(:disabled) {
  background: var(--button-primary-hover-bg, var(--accent-hover));
  color: #fff;
  transform: none;
}

.ui-date-day:disabled {
  opacity: 0.24;
  cursor: not-allowed;
}

.ui-date-pick-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
  padding: 6px 0;
}

.ui-date-pick-cell {
  display: inline-grid;
  place-items: center;
  min-height: 36px;
  padding: 6px 8px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: transparent;
  box-shadow: none;
  color: var(--ink);
  font: 500 13px/1.2 var(--font-ui);
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}

.ui-date-pick-cell:hover:not(:disabled):not(.is-active) {
  background: var(--hover-veil, var(--surface-subtle));
  border-color: var(--line);
  box-shadow: none;
  transform: none;
}

.ui-date-pick-cell.is-active {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent) 40%, var(--line));
  color: var(--accent);
  font-weight: 620;
}

.ui-date-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 10px;
  padding-top: 9px;
  border-top: 1px solid var(--line);
}

.ui-date-foot-spacer {
  flex: 1 1 auto;
}

.ui-date-foot-btn {
  min-height: 28px;
  padding: 3px 12px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface-subtle);
  box-shadow: none;
  color: var(--muted);
  font: 540 12px/1.3 var(--font-ui);
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}

.ui-date-foot-btn:hover:not(:disabled) {
  background: var(--hover-veil, var(--surface-tint));
  border-color: var(--line-strong);
  color: var(--ink);
  box-shadow: none;
  transform: none;
}

.ui-date-foot-btn.is-accent {
  border-color: color-mix(in srgb, var(--accent) 32%, var(--line));
  background: var(--accent-soft);
  color: var(--accent);
}

.ui-date-foot-btn.is-accent:hover:not(:disabled) {
  border-color: var(--accent);
  background: color-mix(in srgb, var(--accent) 18%, var(--surface-card));
  color: var(--accent);
}

.ui-date-foot-btn:disabled {
  opacity: 0.38;
  cursor: not-allowed;
}

@media (prefers-reduced-motion: reduce) {
  .ui-date-popup {
    animation: none;
  }
}
</style>
