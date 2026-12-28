<script setup lang="ts">
const paths = {
  immerse: 'M3 8V4h4m10 0h4v4M3 16v4h4m10 0h4v-4M8 8h8m-4 0v8m-2 0h4',
  export: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  terms: 'M5 3h14v18l-7-4-7 4ZM9 7h6m-6 4h4',
  study: 'M10 4Q9 11 3 12q6 1 7 8 1-7 7-8-6-1-7-8Zm8-2v6m-3-3h6',
  scan: 'M3 8V4h5m8 0h5v4M3 16v4h5m8 0h5v-4M3 12h18M8 8h8m-8 8h8',

  language: 'M2 5h13M8.5 2v3M5 8c1.3 3.4 4.2 6.1 7 7.5M12 5c-.6 5.4-4 10.2-9.5 13M12 21l4.7-12h.6L22 21m-8.6-3.5h7.2',
  left: 'm15 6-6 6 6 6',
  right: 'm9 6 6 6-6 6',
  book: 'M3 4c4-1 6 0 9 1.5C15 4 17 3 21 4v15c-4-1-6 0-9 1.5C9 19 7 18 3 19ZM12 5.5v15',
  link: 'M10 13.5a4.5 4.5 0 0 0 6.6.1l3-3a4.5 4.5 0 1 0-6.4-6.4L11.5 6m1 12-1.7 1.7a4.5 4.5 0 0 1-6.4-6.4l3-3a4.5 4.5 0 0 1 6.6.2',
  copy: 'M10 8h9a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2ZM5 16a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2',
  quote: 'M5 3h14v18l-7-4-7 4ZM9 9h6m-3-3v6',
  locate: 'M9 4H5a1 1 0 0 0-1 1v4m11-5h4a1 1 0 0 1 1 1v4M4 15v4a1 1 0 0 0 1 1h4m11-5v4a1 1 0 0 1-1 1h-4M8 10h8m-8 4h5',
  compare: 'M3 4h18v16H3ZM12 4v16M6 9h3m6 0h3M6 13h3m6 0h3',
  check: 'm4 12 5 5L20 6',
  close: 'M6 6l12 12M18 6 6 18',
  note: 'M14 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-9M9 15l1-4L19 2l3 3-9 9Z',
}
defineProps<{ name: keyof typeof paths }>()
</script>

<template>
  <svg aria-hidden="true" viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
    <path :d="paths[name]" />
  </svg>
</template>
