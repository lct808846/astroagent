<script setup lang="ts">
const paths = {
  images: 'M3 4h18v16H3ZM3 17l6-7 4 5 3-3 5 6M15 8a1 1 0 1 0 2 0 1 1 0 1 0-2 0',
  overview: 'M3 4Q3 3 4 3H9V12H3ZM15 3H20Q21 3 21 4V8H15ZM3 16H9V21H4Q3 21 3 20ZM15 12H21V20Q21 21 20 21H15Z',
  chats: 'M20 12a8.5 8.5 0 0 1-12.4 7.6L3 21l1.3-4.8A8.5 8.5 0 1 1 20 12ZM8 10h7m-7 4h4',
  data: 'M3 7V6a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18',
  experiments: 'M8 3h8m-6 0v6L4 18a2 2 0 0 0 1.7 3h12.6a2 2 0 0 0 1.7-3l-6-9V3M8 13c4-2 5 2 8 0',
  settings: 'm9 4 1-2h4l1 2 2 1 2.4-.2 2 3.5L20 10v4l1.4 1.7-2 3.5L17 19l-2 1-1 2h-4l-1-2-2-1-2.4.2-2-3.5L4 14v-4L2.6 8.3l2-3.5L7 5ZM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0Z',
  calendar: 'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM7.5 3v4m9-4v4M3 10h18M7 15h3',
  memory: 'm2 8 10-5 10 5-10 5Zm1 5 9 4.5 9-4.5M3 17l9 4.5 9-4.5',
  paper: 'M13 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-8M18 3l3 3-10 10-4 1 1-4Z',
  add: 'M5 12h14M12 5v14',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
  upload: 'M12 16V3m-5 5 5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
  move: 'M3 6h7l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM8 14h8m-3-3 3 3-3 3',
  archive: 'M3 4h18v5H3ZM5 9v11h14V9M10 13h4',
  trash: 'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  next: 'm9 6 6 6-6 6',
  search: 'M18 10.5A7.5 7.5 0 1 1 3 10.5a7.5 7.5 0 1 1 15 0Zm-2 5.5 5 5',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 6v6l4 2',
  book: 'M3 18V6a3 3 0 0 1 3-3h14v14H6a2 2 0 0 0 0 4h14m-1-4v4M8 3v14m4-9h4',
  table: 'M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM3 9h18M3 15h18M9 9v12',
  plot: 'M3 3v16a2 2 0 0 0 2 2h16M7 15l4-6 4 3 6-8M7 9v.2M15 6v.2M19 14v.2',
  compute: 'M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM20 4C16 0-1 16 4 20S25 8 20 4ZM4 4C0 8 16 25 20 20S8 0 4 4Z',
  snapshot: 'M5 6h3l2-3h4l2 3h3a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Zm11 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  presentation: 'M3 3h18v13H3ZM8 21l4-5 4 5M7 12l3-3 3 2 4-5',
  document: 'M5 3h9l5 5v13H5ZM14 3v5h5M8 12h8m-8 4h8',
  orbit: 'M21 12a9 9 0 1 1-9-9m0 5a4 4 0 1 0 4 4m2-10v7m-3.5-3.5h7',
}
defineProps<{ name: keyof typeof paths }>()
</script>

<template>
  <svg
class="project-icon" viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"
    stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">
    <path :d="paths[name]" />
  </svg>
</template>

<style scoped>
.project-icon { display: block; flex: none; }
</style>
