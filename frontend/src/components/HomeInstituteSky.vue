<script setup lang="ts">
// Fixed positions keep the decorative sky consistent across renders.
let seed = 5407

function nextSample() {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
  return seed / 4294967296
}

function starStyle(x: number, y: number, size: number, opacity: number) {
  return {
    left: `${x}%`,
    top: `${y}%`,
    width: `${size}px`,
    height: `${size}px`,
    opacity,
  }
}

const fieldStars = Array.from({ length: 84 }, () =>
  starStyle(2 + nextSample() * 96, 2 + nextSample() * 96, 0.8 + nextSample() * 1.4, 0.18 + nextSample() * 0.46),
)

const clusterStars = Array.from({ length: 92 }, () => {
  const angle = nextSample() * Math.PI * 2
  const radius = 33 * nextSample() ** 1.32
  return starStyle(
    51 + Math.cos(angle) * radius,
    47 + Math.sin(angle) * radius * 0.84,
    0.8 + nextSample() * 2,
    0.3 + nextSample() * 0.65,
  )
})

const brightStars = [
  { left: '51%', top: '47%', size: '22px' },
  { left: '32%', top: '61%', size: '12px' },
  { left: '69%', top: '36%', size: '14px' },
  { left: '80%', top: '61%', size: '8px' },
  { left: '27%', top: '27%', size: '8px' },
]
</script>

<template>
  <div class="institute-sky" aria-hidden="true">
    <div class="institute-sky-map">
      <span class="institute-sky-ring institute-sky-ring--outer"></span>
      <span class="institute-sky-ring institute-sky-ring--inner"></span>
      <span class="institute-sky-orbit institute-sky-orbit--ascending"></span>
      <span class="institute-sky-orbit institute-sky-orbit--descending"></span>
      <span v-for="(star, index) in fieldStars" :key="'field-' + index" class="institute-sky-star" :style="star"></span>
      <span v-for="(star, index) in clusterStars" :key="'cluster-' + index" class="institute-sky-star institute-sky-star--cluster" :style="star"></span>
      <span
        v-for="star in brightStars"
        :key="star.left"
        class="institute-sky-flare"
        :style="{ left: star.left, top: star.top, '--flare-size': star.size }"
      ></span>
    </div>
  </div>
</template>

<style scoped>
.institute-sky {
  position: relative;
  align-self: stretch;
  aspect-ratio: 7 / 8;
  overflow: hidden;
  background:
    radial-gradient(ellipse at 51% 47%, rgb(129 224 214 / 21%), transparent 26%),
    radial-gradient(ellipse at 69% 40%, rgb(104 136 203 / 20%), transparent 62%),
    radial-gradient(ellipse at 78% 74%, rgb(128 105 186 / 16%), transparent 48%),
    linear-gradient(108deg, transparent, rgb(7 19 33 / 81%));
}

.institute-sky-map {
  position: absolute;
  top: 50%;
  left: 50%;
  width: 108%;
  aspect-ratio: 1;
  transform: translate(-50%, -50%);
}

.institute-sky-ring,
.institute-sky-orbit {
  position: absolute;
  top: 47%;
  left: 51%;
  border-radius: 50%;
}

.institute-sky-ring {
  aspect-ratio: 1;
  transform: translate(-50%, -50%);
}

.institute-sky-ring--outer {
  width: 71%;
  border: 1px dashed rgb(164 209 213 / 28%);
}

.institute-sky-ring--inner {
  width: 49%;
  border: 1px solid rgb(164 209 213 / 20%);
}

.institute-sky-orbit--ascending {
  width: 90%;
  height: 31%;
  border: 1px solid rgb(162 225 215 / 48%);
  transform: translate(-50%, -50%) rotate(-32deg);
}

.institute-sky-orbit--descending {
  width: 76%;
  height: 46%;
  border: 1px solid rgb(160 172 225 / 30%);
  transform: translate(-50%, -50%) rotate(43deg);
}

.institute-sky-star,
.institute-sky-flare {
  position: absolute;
  border-radius: 50%;
  background: #e7f7ff;
  transform: translate(-50%, -50%);
}

.institute-sky-star--cluster {
  box-shadow: 0 0 5px rgb(139 224 230 / 66%);
}

.institute-sky-star--cluster:nth-child(3n) {
  background: #b8d6ff;
}

.institute-sky-star--cluster:nth-child(7n) {
  background: #f9dbb0;
}

.institute-sky-flare {
  width: 4px;
  height: 4px;
  box-shadow: 0 0 10px 2px rgb(172 243 231 / 72%);
}

.institute-sky-flare::before,
.institute-sky-flare::after {
  position: absolute;
  top: 50%;
  left: 50%;
  width: var(--flare-size);
  height: 1px;
  background: linear-gradient(90deg, transparent, #e7f7ff, transparent);
  content: '';
  transform: translate(-50%, -50%);
}

.institute-sky-flare::after {
  transform: translate(-50%, -50%) rotate(90deg);
}

@media (max-width: 640px) {
  .institute-sky {
    aspect-ratio: 4 / 3;
    background:
      radial-gradient(ellipse at 51% 47%, rgb(129 224 214 / 24%), transparent 32%),
      radial-gradient(ellipse at 67% 56%, rgb(104 136 203 / 24%), transparent 65%),
      linear-gradient(180deg, transparent, rgb(7 19 33 / 81%));
  }

  .institute-sky-map {
    width: 92%;
  }
}
</style>
