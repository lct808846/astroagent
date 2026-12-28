<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import type { PDFPageProxy } from 'pdfjs-dist/legacy/build/pdf.mjs'
import { composePaper, paperFont, type Block, type Paper } from '../utils/pdfPaper'
import { useI18n } from '../stores/locale'

const props = defineProps<{ blocks: Block[]; number: number; getPage: (n: number) => Promise<PDFPageProxy | undefined> }>()
const emit = defineEmits<{ missing: [count: number]; error: [message: string] }>()
const { bi } = useI18n()
const sheet = shallowRef<Paper>()
const peek = ref(-1), pinned = ref(new Set<number>())
let timer: ReturnType<typeof setTimeout>
function hover(i: number) {
  clearTimeout(timer)
  peek.value = -1
  if (i >= 0) timer = setTimeout(() => { peek.value = i }, 420)
}
function toggle(i: number) {
  hover(-1)
  if (pinned.value.has(i)) pinned.value.delete(i)
  else pinned.value.add(i)
}
watch(() => props.blocks, async (blocks, _, cleanup) => {
  let valid = true
  cleanup(() => { valid = false })
  try {
    const page = await props.getPage(props.number)
    if (!page || !valid) return
    const paper = await composePaper(page, blocks)
    if (valid) {
      sheet.value = paper
      emit('missing', paper.missing.length)
    }
  } catch {
    if (valid) emit('error', bi('原版式排版失败，请切换双语对照', 'Layout unavailable. Switch to parallel view.'))
  }
}, { immediate: true })
onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <svg v-if="sheet" class="immersive-sheet" :viewBox="'0 0 ' + sheet.width + ' ' + sheet.height" :style="{ fontFamily: paperFont }">
    <g
v-for="(part, key) in sheet.regions" :key="key" role="button" tabindex="0"
      :aria-label="blocks[part.index].translation" :aria-pressed="pinned.has(part.index)"
      :data-block="part.index" @pointerenter="$event.pointerType === 'mouse' && hover(part.index)" @pointerleave="hover(-1)"
      @click.stop="toggle(part.index)" @keydown.enter.prevent="toggle(part.index)" @keydown.space.prevent="toggle(part.index)">
      <g v-if="peek !== part.index && !pinned.has(part.index)" pointer-events="none">
        <rect v-for="(r, n) in part.masks" :key="n" :x="r.x - .6" :y="r.y - .6" :width="r.w + 1.2" :height="r.h + 1.35" fill="white" />
        <text
v-for="(line, n) in part.lines" :key="'t'+n" :x="line.x" :y="line.y + line.h * .84" :font-size="line.h"
          :font-weight="part.heading ? 600 : 400" :textLength="line.w" lengthAdjust="spacingAndGlyphs" fill="black">{{ line.text }}</text>
      </g>
      <rect class="hit" :x="part.x" :y="part.y" :width="part.w" :height="part.h" />
    </g>
  </svg>
</template>

<style scoped>
.immersive-sheet { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; user-select: none }
.hit { pointer-events: all; fill: transparent; cursor: pointer }
g:focus-visible { outline: none }
g:is(:hover,:focus-visible,[aria-pressed=true]) > .hit { fill: var(--accent); fill-opacity: .13; stroke: var(--accent); stroke-width: .6 }
</style>
