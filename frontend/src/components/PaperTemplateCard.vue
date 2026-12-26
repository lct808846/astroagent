<script setup lang="ts">
import { computed } from 'vue'
import type { PaperTemplateInfo } from '../api/papers'
import { useI18n } from '../stores/locale'

const props = defineProps<{ templateInfo: PaperTemplateInfo }>()
const { bi, locale } = useI18n()
const fullName = computed(() => locale.value === 'zh-CN' ? props.templateInfo.name : props.templateInfo.name_en)

// The miniature is a layout sketch, not a compiled PDF.
const layout = computed<{
  title: string
  mark: string
  detail: string
  wide?: boolean
  figure?: 'table' | 'orbit' | 'curve'
}>(() => {
  const two = bi('双栏', 'Two columns')
  const one = bi('单栏', 'Single column')
  switch (props.templateInfo.key) {
    case 'aa': return { title: 'A&A', mark: 'A&A', detail: two + ' · BibTeX', figure: 'curve' }
    case 'apj': return { title: 'ApJ / AJ / ApJS', mark: 'AASTeX', detail: two + ' · AASTeX 6.3.1', figure: 'table' }
    case 'mnras': return { title: 'MNRAS', mark: 'MNRAS', detail: two + ' · BibTeX', figure: 'orbit' }
    case 'raa': return { title: 'RAA', mark: 'RAA', detail: two + ' · natbib', figure: 'table' }
    case 'zh_astro': return { title: bi('中文天文论文', 'Chinese astronomy'), mark: '天文论文', detail: one + ' · xeCJK', wide: true }
    case 'letter': return { title: 'Nature Astronomy', mark: 'Letter', detail: two + ' · Letter', figure: 'curve' }
    case 'review': return { title: bi('综述论文', 'Review article'), mark: 'Review', detail: bi('单栏 · 分级章节', 'Single column · Sections'), wide: true }
    case 'demo': return { title: bi('协作示例', 'Sample paper'), mark: 'Demo', detail: bi('公式、图表与引用', 'Figures and citations'), wide: true }
    default: return { title: fullName.value, mark: 'LaTeX', detail: props.templateInfo.main_file, wide: true }
  }
})
</script>

<template>
  <button
    type="button" class="ui-card-interactive ov-template-card" :data-template="templateInfo.key"
    :title="fullName" aria-haspopup="dialog">
    <span class="sheet-stage" aria-hidden="true">
      <svg viewBox="0 0 160 124" class="sheet">
        <text x="13" y="22" fill="currentColor">{{ layout.mark }}</text>
        <path d="M100 16h47m-35 4h35M13 27h134" stroke="currentColor" opacity=".62" />
        <g stroke="var(--ink)" fill="none">
          <path :d="templateInfo.key === 'mnras' || templateInfo.key === 'letter' ? 'M13 39h117m-117 6h74' : 'M25 39h110M45 45h70'" stroke-width="3" opacity=".8" />
          <path d="M56 53h48M21 63h118M21 67h118M21 71h97" stroke-width="1.6" opacity=".38" />
          <path d="M13 82h33" stroke-width="2.7" stroke="currentColor" />
          <path
            v-if="layout.wide" d="M13 89h134M13 93h134M13 97h127M13 101h134M13 105h90M13 117h35M13 123h120"
            stroke-width="1.7" opacity=".38" />
          <path
            v-else d="M13 89h63M13 93h63M13 97h60M13 101h63M13 105h46M13 113h63M13 117h63M13 121h51M84 117h63M84 121h48"
            stroke-width="1.7" opacity=".38" />
        </g>
        <g v-if="layout.figure" transform="translate(84 81)" stroke="currentColor" fill="none">
          <rect width="63" height="30" fill="currentColor" opacity=".08" />
          <g v-if="layout.figure === 'curve'">
            <path d="M4 3v23h56M5 22l6-3 5 2 4-4 5 2 6-7 3 4 6-11 4 7 6-3 4 5 6-3" />
            <path d="M5 23Q29 13 41 18T60 21" stroke-dasharray="2 2" />
          </g>
          <g v-else-if="layout.figure === 'orbit'" transform="translate(32 15) rotate(-16)">
            <ellipse rx="26" ry="10" /><ellipse rx="14" ry="6" /><circle r="2" fill="currentColor" />
            <circle cx="26" r="1.7" fill="currentColor" />
          </g>
          <g v-else>
            <path d="M0 0h63M0 7h63M0 30h63" />
            <path d="M4 12h56M4 18h56M4 24h56" stroke-width="2" stroke-dasharray="10 5" opacity=".6" />
          </g>
        </g>
      </svg>
    </span>
    <span class="caption">
      <strong>{{ layout.title }}</strong>
      <span>{{ layout.detail }}</span>
      <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 12h14m-6-6 6 6-6 6" /></svg>
    </span>
  </button>
</template>

<style scoped>
.ov-template-card { --tone: var(--accent); }
button.ov-template-card.ui-card-interactive {
  padding: 0;
  gap: 0;
  overflow: hidden;
  border-color: var(--line);
  background: var(--surface-card);
  text-align: start;
  grid-template-rows: auto 1fr;
  grid-template-columns: minmax(0, 1fr);
  backdrop-filter: none;
}
.ov-template-card:is([data-template="apj"], [data-template="review"]) { --tone: var(--badge-ads-fg); }
.ov-template-card:is([data-template="raa"], [data-template="zh_astro"]) { --tone: var(--badge-gaia-fg); }
.ov-template-card:is([data-template="mnras"], [data-template="demo"]) { --tone: var(--muted); }
.ov-template-card[data-template="letter"] { --tone: var(--badge-simbad-fg); }
.sheet-stage {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  justify-items: center;
  padding-top: clamp(14px, 2cqi, 22px);
  overflow: hidden;
  background: linear-gradient(130deg, color-mix(in srgb, var(--tone) 6%, var(--surface-subtle)), color-mix(in srgb, var(--tone) 17%, var(--paper)));
  border-bottom: 1px solid var(--line);
}
.sheet {
  width: min(70%, 168px);
  display: block;
  background: var(--paper);
  border-radius: 3px 3px 0 0;
  color: var(--tone);
  box-shadow: 0 3px 14px color-mix(in srgb, var(--tone) 22%, transparent);
}
.sheet text { font: 700 14px var(--font-editorial); }
.caption {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  column-gap: var(--space-2);
  row-gap: var(--space-1);
  padding: var(--space-4);
  align-content: center;
  color: var(--muted);
  font-size: var(--r2-small);
  overflow-wrap: anywhere;
}
.caption strong { font-size: var(--r2-body); color: var(--ink); font-weight: 650; }
.caption svg {
  grid-area: 1 / 2 / 3;
  width: 18px;
  align-self: center;
  stroke: currentColor;
  stroke-width: 1.8;
  fill: none;
  stroke-linecap: round;
  stroke-linejoin: round;
}
button.ov-template-card.ui-card-interactive:is(:hover, :focus-visible) { border-color: var(--accent); }
.ov-template-card:is(:hover, :focus-visible) .caption strong { color: var(--accent); }
@container (max-width: 960px) {
  .caption svg { display: none; }
  .caption { padding: var(--space-3); grid-template-columns: minmax(0, 1fr); }
}
@container (max-width: 540px) {
  button.ov-template-card.ui-card-interactive { grid-template-columns: 29% minmax(0, 1fr); grid-template-rows: auto; }
  .sheet-stage { padding-top: var(--space-3); align-items: end; border: 0; }
  .sheet { width: 86%; }
}
</style>
