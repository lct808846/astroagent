<script setup lang="ts">
import { useI18n } from '../stores/locale'

const { bi } = useI18n()
</script>

<template>
  <a class="model-billing-link" href="https://aistudio.google.com/billing" target="_blank" rel="noopener noreferrer">
    {{ bi('查看 Gemini 结算与余额', 'Check Gemini Billing & Quota') }} <span aria-hidden="true">↗</span>
  </a>
</template>
