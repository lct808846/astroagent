<script setup lang="ts">
import { useId } from 'vue'

withDefaults(
  defineProps<{
    variant?: 'emblem' | 'mono'
    size?: number | string
    decorative?: boolean
  }>(),
  {
    variant: 'emblem',
    size: 32,
    decorative: true,
  },
)

const uid = useId()
const bgId = `sf-bg-${uid}`
const glowAId = `sf-glow-a-${uid}`
const glowBId = `sf-glow-b-${uid}`
const starId = `sf-star-${uid}`
const orbitId = `sf-orbit-${uid}`
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 64 64"
    fill="none"
    xmlns="http://www.w3.org/2000/svg"
    :aria-hidden="decorative ? 'true' : undefined"
    :role="decorative ? undefined : 'img'"
    class="sf-brand-svg"
  >
    <template v-if="variant === 'emblem'">
      <defs>
        <linearGradient :id="bgId" x1="6" y1="4" x2="58" y2="60" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#15423b" />
          <stop offset="52%" stop-color="#212c4d" />
          <stop offset="100%" stop-color="#5b135c" />
        </linearGradient>
        <radialGradient :id="glowAId" cx="26%" cy="22%" r="62%">
          <stop offset="0%" stop-color="#6be0b2" stop-opacity="0.34" />
          <stop offset="100%" stop-color="#6be0b2" stop-opacity="0" />
        </radialGradient>
        <radialGradient :id="glowBId" cx="78%" cy="80%" r="58%">
          <stop offset="0%" stop-color="#d88be0" stop-opacity="0.28" />
          <stop offset="100%" stop-color="#d88be0" stop-opacity="0" />
        </radialGradient>
        <linearGradient :id="starId" x1="20" y1="13" x2="46" y2="51" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#ffffff" />
          <stop offset="55%" stop-color="#f0fff8" />
          <stop offset="100%" stop-color="#9fe6c9" />
        </linearGradient>
        <linearGradient :id="orbitId" x1="11" y1="44" x2="53" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#9fe6c9" stop-opacity="0.58" />
          <stop offset="52%" stop-color="#f6d38b" stop-opacity="0.98" />
          <stop offset="100%" stop-color="#e3b8ef" stop-opacity="0.72" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="60" height="60" rx="16" :fill="`url(#${bgId})`" />
      <rect x="2" y="2" width="60" height="60" rx="16" :fill="`url(#${glowAId})`" />
      <rect x="2" y="2" width="60" height="60" rx="16" :fill="`url(#${glowBId})`" />
      <rect
        x="2.9"
        y="2.9"
        width="58.2"
        height="58.2"
        rx="14.5"
        stroke="#e8f8f1"
        stroke-opacity="0.34"
        stroke-width="1.8"
      />
      <!-- Back orbital sweep -->
      <path
        d="M11.6 41.9C7.8 35.8 14.3 25.1 25.9 18.6C37.5 12.1 49.4 12.2 52.8 18.6"
        :stroke="`url(#${orbitId})`"
        stroke-opacity="0.45"
        stroke-width="2.9"
        stroke-linecap="round"
      />
      <!-- Celestial meridian sphere -->
      <circle cx="32" cy="32" r="13.2" stroke="#d9f7ea" stroke-opacity="0.42" stroke-width="2.2" />
      <!-- Four-point starlight core -->
      <path
        d="M32 13.2L36 28L50.8 32L36 36L32 50.8L28 36L13.2 32L28 28L32 13.2Z"
        :fill="`url(#${starId})`"
      />
      <!-- Front Saturn-like ring arc -->
      <path
        d="M52.8 18.6C56.4 24.9 49.7 35.8 38.1 42.3C26.5 48.8 14.9 48.6 11.6 41.9"
        :stroke="`url(#${orbitId})`"
        stroke-width="3.1"
        stroke-linecap="round"
      />
      <!-- Companion satellite point -->
      <circle cx="49.5" cy="18.8" r="3.2" fill="#f6d38b" />
    </template>

    <template v-else>
      <!-- Back orbital sweep -->
      <path
        d="M11.6 41.9C7.8 35.8 14.3 25.1 25.9 18.6C37.5 12.1 49.4 12.2 52.8 18.6"
        stroke="currentColor"
        stroke-opacity="0.45"
        stroke-width="3.2"
        stroke-linecap="round"
      />
      <!-- Celestial meridian sphere -->
      <circle cx="32" cy="32" r="13.2" stroke="currentColor" stroke-opacity="0.42" stroke-width="2.4" />
      <!-- Four-point starlight core -->
      <path
        d="M32 13.2L36 28L50.8 32L36 36L32 50.8L28 36L13.2 32L28 28L32 13.2Z"
        fill="currentColor"
      />
      <!-- Front Saturn-like ring arc -->
      <path
        d="M52.8 18.6C56.4 24.9 49.7 35.8 38.1 42.3C26.5 48.8 14.9 48.6 11.6 41.9"
        stroke="currentColor"
        stroke-opacity="0.85"
        stroke-width="3.4"
        stroke-linecap="round"
      />
      <!-- Companion satellite point -->
      <circle cx="49.5" cy="18.8" r="3.4" fill="currentColor" />
    </template>
  </svg>
</template>
