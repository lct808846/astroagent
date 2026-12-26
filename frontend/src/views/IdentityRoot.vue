<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import GuideDialog from '../components/GuideDialog.vue'
import { provideGuides } from '../stores/guides'
import InteractionHints from '../components/InteractionHints.vue'
import AstroBackdrop from '../components/AstroBackdrop.vue'
import ResearchAlerts from '../components/ResearchAlerts.vue'
import { clearPrivateBrowserData, identityReady, identityUser, isIdentityPage } from '../identity-state'
import { useAppearance } from '../stores/appearance'
import { useI18n } from '../stores/locale'

const App = defineAsyncComponent(() => import('./App.vue'))
const HomeWorkspace = defineAsyncComponent(() => import('./HomeWorkspace.vue'))
const IdentityWorkspace = defineAsyncComponent(() => import('./IdentityWorkspace.vue'))
const SettingsWorkspace = defineAsyncComponent(() => import('./SettingsWorkspace.vue'))
const AdminWorkspace = defineAsyncComponent(() => import('./AdminWorkspace.vue'))
const FeedbackWorkspace = defineAsyncComponent(() => import('./FeedbackWorkspace.vue'))
const route = useRoute()
provideGuides()
const appearance = useAppearance()
const { t } = useI18n()

type PortalTransition = 'portal-enter' | 'portal-return' | 'portal-switch' | 'portal-public' | ''
const routeReady = computed(() => route.matched.length > 0)
const transitionName = ref<PortalTransition>('')
const portalVeilActive = ref(false)
const portalVeilSoft = ref(false)
let portalVeilTimer: ReturnType<typeof setTimeout> | null = null
let lastSwitchAt = 0

const showAstroBackdrop = computed(
  () => routeReady.value && route.path !== '/' && !isIdentityPage(route.path) && appearance.astroBackdrop && identityReady.value && !!identityUser.value,
)

function triggerPortalVeil(soft = false) {
  if (appearance.reducedMotion) return
  if (typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
  portalVeilSoft.value = soft
  portalVeilActive.value = false
  if (portalVeilTimer) clearTimeout(portalVeilTimer)
  requestAnimationFrame(() => {
    portalVeilActive.value = true
    portalVeilTimer = setTimeout(() => {
      portalVeilActive.value = false
    }, soft ? 460 : 540)
  })
}

function routePageKey(path: string): string {
  if (path === '/') return 'home'
  if (isIdentityPage(path)) return 'identity'
  if (path === '/settings' || path === '/account') return 'settings'
  if (path.startsWith('/admin')) return 'admin'
  if (path === '/feedback') return 'feedback'
  if (path === '/library' || path.startsWith('/library/')) return 'library'
  if (path === '/literature' || path.startsWith('/literature/')) return 'literature'
  if (path === '/catalogs' || path.startsWith('/catalogs/')) return 'catalogs'
  if (path === '/extensions') return 'extensions'
  if (path === '/images' || path.startsWith('/images/')) return 'images'
  if (path === '/papers' || path.startsWith('/papers/')) return 'papers'
  if (path === '/profile') return 'profile'
  return 'workbench'
}

watch(
  () => [routeReady.value, route.path] as const,
  ([ready, to], [wasReady, from]) => {
    if (!ready || !wasReady || !from || to === from) return
    const toKey = routePageKey(to)
    const fromKey = routePageKey(from)
    if (toKey === fromKey) return
    const leavingPublic = fromKey === 'home' || fromKey === 'identity'
    if (typeof document !== 'undefined') {
      document.documentElement.dataset.routeEntry = leavingPublic ? 'portal' : 'switch'
    }
    if (appearance.reducedMotion) {
      transitionName.value = ''
      return
    }
    const now = performance.now()
    const rapidRoundTrip = now - lastSwitchAt < 380
    lastSwitchAt = now
    if (rapidRoundTrip && fromKey !== 'home' && toKey !== 'home') {
      transitionName.value = ''
      return
    }
    if ((fromKey === 'home' && toKey === 'identity') || (fromKey === 'identity' && toKey === 'home')) {
      // Public pages share a continuous dark canvas; avoid the extra glow veil.
      transitionName.value = 'portal-public'
      if (portalVeilTimer) clearTimeout(portalVeilTimer)
      portalVeilActive.value = false
    } else if (fromKey === 'home' && toKey !== 'identity') {
      transitionName.value = 'portal-enter'
      triggerPortalVeil(false)
    } else if (toKey === 'home') {
      transitionName.value = 'portal-return'
      triggerPortalVeil(true)
    } else {
      transitionName.value = 'portal-switch'
      triggerPortalVeil(true)
    }
  },
)

function expired() {
  identityUser.value = null
  clearPrivateBrowserData()
  if (route.path !== '/') {
    window.location.replace('/login?next=' + encodeURIComponent(route.fullPath))
  }
}
function changed(event: StorageEvent) {
  if (event.key === 'astroagent.identity.owner' && event.newValue !== identityUser.value?.id) {
    identityReady.value = false
    identityUser.value = null
    if (route.path !== '/') window.location.replace('/login')
  }
}
onMounted(() => {
  window.addEventListener('astroagent:session-expired', expired)
  window.addEventListener('storage', changed)
})
onBeforeUnmount(() => {
  if (portalVeilTimer) clearTimeout(portalVeilTimer)
  window.removeEventListener('astroagent:session-expired', expired)
  window.removeEventListener('storage', changed)
})
</script>
<template>
  <GuideDialog v-if="identityReady && identityUser?.approval_status === 'approved'" :key="'guide-' + identityUser.id" />
  <ResearchAlerts v-if="identityUser && identityReady && identityUser.approval_status === 'approved'" :key="identityUser.id" :owner="identityUser.id" />
  <AstroBackdrop v-if="showAstroBackdrop" />
  <div v-if="portalVeilActive" class="route-portal-veil" :class="{ 'is-soft': portalVeilSoft }" aria-hidden="true" />
  <Transition :name="transitionName" mode="out-in">
    <main v-if="!routeReady || (route.path !== '/' && !identityReady)" key="loading" class="identity-loading" role="status">{{ t('app.verifying') }}</main>
    <HomeWorkspace v-else-if="route.path === '/'" key="home" />
    <IdentityWorkspace
      v-else-if="!identityUser || isIdentityPage(route.path) || (identityUser.approval_status && identityUser.approval_status !== 'approved')"
      key="identity"
    />
    <div v-else-if="route.path === '/settings' || route.path === '/account'" key="settings" class="route-shell-wrap">
      <InteractionHints />
      <SettingsWorkspace />
    </div>
    <AdminWorkspace v-else-if="route.path.startsWith('/admin') && identityUser.admin" key="admin" />
    <FeedbackWorkspace v-else-if="route.path === '/feedback'" key="feedback" />

    <App v-else :key="`workbench-${identityUser.id}`" />
  </Transition>
</template>

<style scoped>
.identity-loading {
  display: grid;
  min-height: 100dvh;
  place-items: center;
  color: var(--muted, #61736e);
  background: var(--bg, #011826);
  font-size: 13.5px;
  letter-spacing: 0.02em;
}

.route-shell-wrap {
  min-height: 100dvh;
  width: 100%;
}

.route-portal-veil {
  position: fixed;
  inset: 0;
  z-index: 90;
  pointer-events: none;
  background:
    radial-gradient(ellipse 68% 58% at 50% 42%, color-mix(in srgb, var(--accent, #266450) 14%, transparent), transparent 68%),
    radial-gradient(ellipse 56% 48% at 50% 56%, rgb(92 140 220 / 10%), transparent 72%);
  animation: portal-veil-sweep 540ms cubic-bezier(0.22, 1, 0.36, 1) forwards;
}

.route-portal-veil.is-soft {
  animation-name: portal-veil-soft;
  animation-duration: 460ms;
}

/* Outgoing exits only — entering views mount cleanly at opacity 1 so each
   element's staggered choreography in page-transitions.css unfolds crisply
   without whole-page opacity muting or blur. */
.portal-public-leave-active {
  transition: opacity 160ms ease-in;
}

.portal-public-leave-to {
  opacity: 0;
}

.portal-public-enter-active {
  transition: opacity 260ms cubic-bezier(0.22, 1, 0.36, 1);
}

.portal-public-enter-from {
  opacity: 0;
}

.portal-enter-leave-active {
  transition: opacity 210ms cubic-bezier(0.4, 0, 0.2, 1), transform 220ms cubic-bezier(0.4, 0, 0.2, 1);
}

.portal-enter-leave-to {
  opacity: 0;
  transform: translate3d(0, -12px, 0) scale(0.992);
}

.portal-return-leave-active {
  transition: opacity 200ms cubic-bezier(0.4, 0, 0.2, 1), transform 210ms cubic-bezier(0.4, 0, 0.2, 1);
}

.portal-return-leave-to {
  opacity: 0;
  transform: translate3d(0, -10px, 0) scale(0.994);
}

.portal-switch-leave-active {
  transition: opacity 210ms cubic-bezier(0.4, 0, 0.2, 1), transform 220ms cubic-bezier(0.4, 0, 0.2, 1);
}

.portal-switch-leave-to {
  opacity: 0;
  transform: translate3d(0, -10px, 0) scale(0.994);
}

@keyframes portal-veil-sweep {
  0% { opacity: 0; transform: scale(0.95); }
  36% { opacity: 0.85; transform: scale(1.015); }
  100% { opacity: 0; transform: scale(1.06); }
}

@keyframes portal-veil-soft {
  0% { opacity: 0; transform: scale(0.97); }
  38% { opacity: 0.45; transform: scale(1.01); }
  100% { opacity: 0; transform: scale(1.04); }
}

@media (prefers-reduced-motion: reduce) {
  .route-portal-veil {
    display: none;
  }

  .portal-public-leave-active,
  .portal-public-enter-active,
  .portal-enter-leave-active,
  .portal-return-leave-active,
  .portal-switch-leave-active {
    transition-duration: 0.01ms;
  }
}
</style>
