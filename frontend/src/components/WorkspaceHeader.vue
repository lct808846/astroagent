<script setup lang="ts">
import { activeDomain, extraDomains, loadDomains, switchDomain } from '../domains'
import { computed, inject, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import BrandMark from './BrandMark.vue'
import { BRAND } from '../i18n/brand'
import { identityUser } from '../identity-state'
import { useI18n } from '../stores/locale'

defineProps<{ title: string }>()
const route = useRoute(), router = useRouter()
const { t, bi } = useI18n()
const createConversation = inject<() => Promise<string | undefined>>('astroagent.create-conversation')
function openNewConversation() {
  if (createConversation) void createConversation()
  else void router.push('/workbench')
}
const WORKBENCH_RETURN_KEY = 'astroagent.last_workbench_path.v1'
function readLastWorkbenchPath() {
  try {
    const value = sessionStorage.getItem(WORKBENCH_RETURN_KEY)
    if (value && (value === '/workbench' || value.startsWith('/workbench?') || value.startsWith('/conversations/'))) {
      return value
    }
  } catch { /* Ignore storage unavailability. */ }
  return '/workbench'
}
const lastWorkbenchPath = computed(() => {
  void route.fullPath
  return readLastWorkbenchPath()
})
watch(() => route.fullPath, fullPath => {
  if (route.path === '/workbench' || route.path.startsWith('/conversations/')) {
    try { sessionStorage.setItem(WORKBENCH_RETURN_KEY, fullPath) } catch { /* Ignore storage unavailability. */ }
  }
}, { immediate: true })
const isWorkbenchRoute = computed(() => route.path === '/workbench' || route.path.startsWith('/conversations/') || route.path === '/profile')
const isLiteratureRoute = computed(() => route.path === '/literature' || route.path.startsWith('/literature/'))
const isPapersRoute = computed(() => route.path === '/papers' || route.path.startsWith('/papers/'))
const isSettingsRoute = computed(() => route.path === '/settings' || route.path === '/account' || route.path.startsWith('/admin'))
const workbenchTarget = computed(() => (isWorkbenchRoute.value ? '/workbench' : lastWorkbenchPath.value))
function current(path: string, descendants = false) {
  return route.path === path || (descendants && route.path.startsWith(`${path}/`))
}
void loadDomains()
</script>

<template>
  <header class="topbar workspace-header">
    <div class="workspace-header-main">
      <button class="brand brand-action" type="button" :aria-label="t('nav.newConversationAria')" data-tooltip="" @click="openNewConversation">
        <span class="brand-mark" aria-hidden="true">
          <BrandMark variant="mono" :size="19" />
        </span>
        <b>Siderfolio</b>
        <span class="version">{{ BRAND.version }}</span>
      </button>
      <span class="workspace-title">{{ title }}</span>
      <nav class="workspace-global-nav" :aria-label="t('nav.globalAria')">
        <RouterLink :to="workbenchTarget" :aria-current="isWorkbenchRoute ? 'page' : undefined">{{ t('nav.workbench') }}</RouterLink>
        <RouterLink to="/catalogs" :aria-current="current('/catalogs', true) && activeDomain.key === 'astronomy' ? 'page' : undefined" @click="switchDomain('astronomy')">{{ t('nav.catalogs') }}</RouterLink>
        <RouterLink v-for="d in extraDomains" :key="d.key" to="/catalogs" :aria-current="current('/catalogs', true) && activeDomain.key === d.key ? 'page' : undefined" @click="switchDomain(d.key)">{{ d.nav_label }}</RouterLink>
        <RouterLink to="/images" :aria-current="current('/images', true) ? 'page' : undefined">{{ bi('图像库', 'Image Library') }}</RouterLink>
        <RouterLink to="/literature" :aria-current="isLiteratureRoute ? 'page' : undefined">{{ t('nav.literature') }}</RouterLink>
        <RouterLink to="/papers" :aria-current="isPapersRoute ? 'page' : undefined">{{ t('nav.papers') }}</RouterLink>
        <RouterLink
          to="/settings"
          class="workspace-mobile-settings"
          :aria-label="t('nav.settings')"
          :title="t('nav.settings')"
          :aria-current="isSettingsRoute ? 'page' : undefined"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
          </svg>
          <span class="sr-only">{{ t('nav.settings') }}</span>
        </RouterLink>
        <a v-if="identityUser?.admin" class="workspace-openapi-link" href="/openapi.json" target="_blank" rel="noopener noreferrer">{{ t('nav.openapi') }}</a>
      </nav>
    </div>
  </header>
</template>
