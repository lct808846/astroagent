<script setup lang="ts">
import { useId } from 'vue'

// A decorative landscape. A stable seed keeps the sky still across Vue renders.
const id = 'sky-' + useId()
const paint = (name: string) => `url(#${id}-${name})`
let seed = 1831
function random() {
  seed = (Math.imul(1664525, seed) + 1013904223) >>> 0
  return seed / 4294967296
}

const stars = Array.from({ length: 4 }, (_, layer) =>
  Array.from({ length: 160 - layer * 42 }, () =>
    `M${Math.round(random() * 1140)} ${Math.round(random() * 210)}h.01`,
  ).join(''),
)
const trails = Array.from({ length: 42 }, (_, i) => {
  const r = 22 + i * 6 + random() * 3
  return {
    r, angle: random() * 360, length: 9 + random() * 55,
    opacity: 0.06 + random() * 0.34, width: i % 8 ? 0.55 : 1.1,
  }
})
const sparks = [[461, 73], [565, 122], [680, 38], [799, 72], [995, 49], [1084, 95]]
const trees = Array.from({ length: 110 }, () => {
  const x = Math.round(586 + random() * 550)
  const y = x < 870 ? 222 + (870 - x) * 0.18 : 222 + (x - 870) * 0.09
  return `M${x - 3} ${y + 6}l3 -${Math.round(9 + random() * 14)} 3 ${Math.round(20 + random() * 9)}Z`
}).join('')
</script>

<template>
  <svg class="project-sky" viewBox="0 0 1140 260" preserveAspectRatio="xMaxYMax slice" aria-hidden="true" focusable="false">
    <defs>
      <linearGradient :id="id + '-night'" x2="0" y2="1">
        <stop stop-color="#081631" /><stop offset=".43" stop-color="#103f5b" />
        <stop offset=".76" stop-color="#34848a" /><stop offset="1" stop-color="#91b299" />
      </linearGradient>
      <radialGradient :id="id + '-dusk'" cx=".79" cy=".88" r=".58" gradientTransform="translate(0 -.44) scale(1 1.5)">
        <stop stop-color="#ffe3a7" /><stop offset=".2" stop-color="#ffba83" stop-opacity=".87" />
        <stop offset=".39" stop-color="#75d6c3" stop-opacity=".7" /><stop offset=".67" stop-color="#2e9caa" stop-opacity=".28" />
        <stop offset="1" stop-color="#285977" stop-opacity="0" />
      </radialGradient>
      <radialGradient :id="id + '-halo'">
        <stop stop-color="#ffffdf" /><stop offset=".16" stop-color="#befff9" stop-opacity=".64" />
        <stop offset="1" stop-color="#77edfc" stop-opacity="0" />
      </radialGradient>
      <linearGradient :id="id + '-metal'" x2="1" y2=".2">
        <stop stop-color="#ffe1a3" /><stop offset=".11" stop-color="#bfcbc2" /><stop offset=".31" stop-color="#53848e" />
        <stop offset=".52" stop-color="#294a62" /><stop offset=".86" stop-color="#11263e" /><stop offset="1" stop-color="#517584" />
      </linearGradient>
      <linearGradient :id="id + '-ridge'" x2="0" y2="1">
        <stop stop-color="#2f6072" /><stop offset="1" stop-color="#14364a" />
      </linearGradient>
      <linearGradient :id="id + '-meteor'" gradientUnits="userSpaceOnUse" x2="124" y2="0"><stop stop-color="white" stop-opacity="0" /><stop offset="1" stop-color="white" /></linearGradient>
      <path :id="id + '-star'" d="M0-7 1-1 6 0 1 1 0 7-1 1-6 0-1-1Z" fill="#fffbea" />
    </defs>

    <path :fill="paint('night')" d="M0 0H1140V260H0Z" />
    <path :fill="paint('dusk')" d="M0 0H1140V260H0Z" />
    <g fill="none" stroke-linecap="round">
      <path
v-for="(path, i) in stars" :key="i" :d="path" :stroke="i === 1 ? '#ffdcab' : '#e5ffff'"
        :stroke-width=".68 + .39*i" :opacity=".38 + .14*i" />
    </g>
    <g transform="translate(799 72)">
      <g class="star-trails" fill="none" stroke-linecap="round">
        <circle
v-for="(arc, i) in trails" :key="i" :r="arc.r" pathLength="360"
          :stroke-dasharray="arc.length + ' 360'" :transform="'rotate(' + arc.angle + ')'"
          :stroke="i % 6 ? '#b9f5fc' : '#ffe9b2'" :opacity="arc.opacity" :stroke-width="arc.width" />
      </g>
    </g>
    <g v-for="([x,y], i) in sparks" :key="x" :transform="'translate(' + x + ' ' + y + ')'">
      <g class="spark" :style="{ animationDelay: (i * 0.24) + 's' }">
        <circle :r="i === 3 ? 23 : 10" :fill="paint('halo')" />
        <use :href="'#' + id + '-star'" :transform="i === 3 ? 'scale(1.5)' : 'scale(.7)'" />
      </g>
    </g>
    <g transform="translate(660 28) rotate(152)">
      <g class="meteor"><path d="M0 0h124" :stroke="paint('meteor')" stroke-width="1.3" /><circle cx="124" r="1.6" fill="#fff" /></g>
    </g>
    <path d="M0 180 335 151 380 162 450 145 501 171 538 159 579 171 623 157 637 160 680 143 704 153 709 151 745 163 759 161 797 178 842 169 892 180 965 153 985 159 1010 148 1029 154 1064 132 1076 137 1107 123 1140 131V260H0Z" fill="#518092" opacity=".63" />
    <path d="M0 187 405 184 492 161 556 184 568 180 592 184 632 164 664 181 691 174 710 182 739 175 810 192 839 188 882 199 1004 172 1029 174 1058 162 1088 171 1116 156 1140 161V260H0Z" fill="#386779" opacity=".86" />
    <path d="M0 166 367 145 457 183 478 177 554 209 633 184 643 190 684 186 732 202 747 199 806 210 981 194 1038 178 1056 186 1071 184 1140 157V260H0Z" :fill="paint('ridge')" />
    <path d="M0 203 510 180 644 216 679 209 738 221 781 218 833 231 1014 202 1043 208 1103 190 1140 194V260H0Z" fill="#102d40" />
    <path d="m626 222 5 1m8 0 2 1m6 0h2m5 2h2m43-2h4m6 2h3m344-17h3m6-2h3m2-1h2m10-3h6m17-3h2" stroke="#f4c47c" opacity=".88" stroke-width="1.5" />
    <path :d="trees" fill="#081e30" />
    <!-- Slit dome, catwalk, service building and a smaller survey dome. -->
    <g transform="translate(938 178)">
      <path d="M-54 0a54 54 0 0 1 108 0V2H-54Z" :fill="paint('metal')" stroke="#182d3e" stroke-width="1.5" />
      <path d="M-54 0a54 54 0 0 1 46-53" fill="none" stroke="#ffe4ae" stroke-width="2" />
      <path d="M-27 0Q-26-45-8-54M12-52Q34-44 35 0M-49-22Q-2-16 49-22" stroke="#112a40" stroke-width=".9" fill="none" opacity=".66" />
      <path d="M-48-8Q-45-45-13-55L6-55Q-15-47-17-9Z" fill="#071929" stroke="#779395" stroke-width="1.2" />
      <path d="M-18-9Q-18-43 4-55L12-54Q-8-42-10-9Z" fill="#234257" stroke="#87aaac" stroke-width=".8" />
      <g transform="translate(-29 -19) rotate(35)">
        <path d="M-48-7H0V7H-48Z" fill="#0a1f34" /><path d="M-48-7H-7M-48-4H-9" stroke="#658391" />
        <path d="M-50-9h7V9h-7zm21 1h3V8h-3Z" fill="#081c2f" /><path d="M-50-9V9" stroke="#ffe6b3" />
      </g>
      <path d="M-53 0H53V48H-53Z" :fill="paint('metal')" />
      <path d="M-59-1H59V5H-59ZM-54 8H54V11H-54ZM-54 34H54V48H-54Z" fill="#0d2133" />
      <path d="M-59-1V-9H59V0M-48-9V0M-33-9V0M-18-9V0M-3-9V0M12-9V0M27-9V0M42-9V0" fill="none" stroke="#102739" stroke-width="1.5" />
      <path d="M-52 14H52V21H-52Z" fill="#112738" />
      <path d="M-50 17H-38M-32 17H-15M-3 17H8M17 17H26M39 17H48" stroke="#f8c27d" stroke-width="3" stroke-dasharray="4 2" />
      <path d="M-112 49V29H-90V19H-45V46H30V26H70V8H92V31H128V58Z" fill="#071d2d" />
      <path d="M-93 19H-42M-107 29H-92" stroke="#dba772" stroke-width="1.5" />
      <path d="M-84 25h27M-101 35h14M43 32h14M78 18h8" stroke="#ffca81" stroke-width="3" stroke-dasharray="4 3" />
      <path d="M-136 42V-3m-7 44 7-41 8 41m-14-27h12" fill="none" stroke="#0a2431" stroke-width="1.5" />
      <circle cx="-136" cy="-4" r="1.7" fill="#ff9769" />
    </g>
    <g transform="translate(1085 211) scale(.48)">
      <path d="M-44 0a44 44 0 0 1 88 0Z" :fill="paint('metal')" />
      <path d="M-48 0H48V6H44V57H-44V6H-48ZM-40-5Q-38-34-8-44H7Q-14-38-15-5Z" fill="#071d2d" />
      <path d="M-35 15h47" stroke="#ecaa70" stroke-width="4" stroke-dasharray="7 5" />
    </g>
    <path d="M0 210 397 218 623 257 704 242 758 237 796 220 834 215 862 218 893 212 946 219 988 216 1025 225 1083 229 1140 216V260H0Z" fill="#071b2a" />
    <path d="M715 260Q799 244 910 241T900 228Q841 227 856 217" fill="none" stroke="#cca573" opacity=".5" />
  </svg>
</template>

<style scoped>
.project-sky {
  position: absolute;
  inset: auto 0 0 auto;
  height: 100%;
  width: auto;
  min-width: 100%;
  max-width: none;
  pointer-events: none;
  mask-image: linear-gradient(to right, transparent, black 25%);
}
.meteor { opacity: 0; }
@media (prefers-reduced-motion: no-preference) {
  :root:not([data-motion='reduced']) .star-trails { animation: track 4.5s cubic-bezier(.22,.67,.34,1) backwards; }
  :root:not([data-motion='reduced']) .spark { animation: glint 2.4s ease-in-out; }
  :root:not([data-motion='reduced']) .meteor { animation: cross-sky 1.15s .65s ease-out both; }
}
@keyframes track { from { transform: rotate(-16deg); opacity: 0; } }
@keyframes glint { 52% { transform: scale(1.35); opacity: .65; } }
@keyframes cross-sky {
  0% { transform: translateX(-100px); opacity: 0; }
  34% { opacity: .88; }
  100% { transform: translateX(130px); opacity: 0; }
}
</style>
