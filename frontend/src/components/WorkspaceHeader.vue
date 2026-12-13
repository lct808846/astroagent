<script setup lang="ts">
import { closeDialogWithMotion } from '../utils/dialogMotion'
import { activeDomain, extraDomains, loadDomains, switchDomain } from '../domains'
import { computed, inject, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import BrandMark from './BrandMark.vue'
import { BRAND } from '../i18n/brand'
import { useI18n } from '../stores/locale'
import { warmRouteChunk, type RouteChunkKey } from '../utils/routePreload'

defineProps<{ title: string }>()
const route = useRoute(), router = useRouter()
const { t, bi } = useI18n()
const createConversation = inject<() => Promise<void>>('astroagent.create-conversation')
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

const destinations = computed(() => [
  { key: 'workbench', to: workbenchTarget.value, label: t('nav.workbench'), active: isWorkbenchRoute.value },
  { key: 'astronomy', to: '/catalogs', label: t('nav.catalogs'), domain: 'astronomy', active: current('/catalogs', true) && activeDomain.key === 'astronomy' },
  ...extraDomains.map(d => ({ key: d.key, to: '/catalogs', label: d.nav_label, domain: d.key, active: current('/catalogs', true) && activeDomain.key === d.key })),
  { key: 'images', to: '/images', label: bi('图像库', 'Image Library'), active: current('/images', true) },
  { key: 'literature', to: '/literature', label: t('nav.literature'), active: isLiteratureRoute.value },
  { key: 'papers', to: '/papers', label: t('nav.papers'), active: isPapersRoute.value },
])
function preparePage(entry: { key: string; domain?: string }) {
  const chunkKey: RouteChunkKey | null = entry.domain
    ? 'catalogs'
    : entry.key === 'workbench' || entry.key === 'images' || entry.key === 'literature' || entry.key === 'papers' || entry.key === 'settings'
      ? entry.key
      : null
  if (!chunkKey) return
  void warmRouteChunk(chunkKey, { respectSaveData: true, maxConcurrent: 2 })
}

const mobileNavigation = ref<HTMLDialogElement | null>(null)
const mobileNavId = useId()
const mobileNavOpen = ref(false)
let mobileLayout: MediaQueryList | undefined
function closeMobileNav() {
  void closeDialogWithMotion(mobileNavigation.value)
}
function openMobileNav() {
  if (!mobileNavigation.value || mobileNavigation.value.open) return
  mobileNavigation.value.showModal()
  mobileNavOpen.value = true
}
function handleLayoutChange(event: MediaQueryListEvent) {
  if (!event.matches) closeMobileNav()
}
function selectDestination(domain?: string) {
  if (domain) switchDomain(domain)
  closeMobileNav()
}
watch(() => route.fullPath, closeMobileNav)
onMounted(() => {
  mobileLayout = window.matchMedia('(max-width: 768px)')
  mobileLayout.addEventListener('change', handleLayoutChange)
})
onUnmounted(() => {
  mobileLayout?.removeEventListener('change', handleLayoutChange)
})

void loadDomains()
</script>

<template>
  <header class="topbar workspace-header">
    <div class="workspace-header-main">
      <button class="brand brand-action" type="button" :aria-label="t('nav.newConversationAria')" data-tooltip="" @click="openNewConversation">
        <span class="brand-mark" aria-hidden="true">
          <BrandMark variant="mono" :size="19" />
        </span>
        <span class="workspace-brand-lockup">
          <b class="workspace-brand-name">{{ bi(BRAND.productName, BRAND.productNameEn) }}</b>
          <span class="version workspace-brand-version">{{ BRAND.version }}</span>
        </span>
      </button>
      <span class="workspace-title">{{ title }}</span>
      <nav class="workspace-global-nav" :aria-label="t('nav.globalAria')">
        <RouterLink
          v-for="entry in destinations"
          :key="entry.key"
          :to="entry.to"
          :aria-current="entry.active ? 'page' : undefined"
          @pointerenter="preparePage(entry)"
          @focus="preparePage(entry)"
          @touchstart.passive="preparePage(entry)"
          @click="selectDestination(entry.domain)"
        >{{ entry.label }}</RouterLink>
      </nav>
      <div class="workspace-mobile-actions">
        <button
          class="workspace-mobile-tools"
          type="button"
          :aria-label="bi('切换功能', 'Switch workspace')"
          aria-haspopup="dialog"
          :aria-expanded="mobileNavOpen"
          :aria-controls="mobileNavId"
          data-tooltip=""
          @click="openMobileNav"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <rect x="4" y="4" width="6" height="6" rx="1.4" />
            <rect x="14" y="4" width="6" height="6" rx="1.4" />
            <rect x="4" y="14" width="6" height="6" rx="1.4" />
            <rect x="14" y="14" width="6" height="6" rx="1.4" />
          </svg>
        </button>
        <RouterLink
          to="/settings"
          class="workspace-mobile-settings"
          :aria-label="t('nav.settings')"
          data-tooltip=""
          :aria-current="isSettingsRoute ? 'page' : undefined"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
          </svg>
          <span class="sr-only">{{ t('nav.settings') }}</span>
        </RouterLink>
      </div>
    </div>
    <dialog
      :id="mobileNavId"
      ref="mobileNavigation"
      class="workspace-mobile-menu"
      :aria-labelledby="`${mobileNavId}-title`"
      @close="mobileNavOpen = false"
      @click.self="closeMobileNav"
    >
      <div class="workspace-mobile-menu-content">
        <div class="workspace-mobile-menu-heading">
          <h2 :id="`${mobileNavId}-title`">{{ bi('切换功能', 'Switch workspace') }}</h2>
          <button type="button" class="workspace-mobile-menu-close" :aria-label="bi('关闭', 'Close')" data-tooltip="" autofocus @click="closeMobileNav">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg>
          </button>
        </div>
        <nav class="workspace-mobile-menu-grid" :aria-label="t('nav.globalAria')">
          <RouterLink
            v-for="entry in destinations"
            :key="entry.key"
            :to="entry.to"
            :aria-current="entry.active ? 'page' : undefined"
            @pointerenter="preparePage(entry)"
            @focus="preparePage(entry)"
            @touchstart.passive="preparePage(entry)"
            @click="selectDestination(entry.domain)"
          >
            <span>{{ entry.label }}</span>
            <svg v-if="entry.active" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4 10-10" /></svg>
            <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
          </RouterLink>
        </nav>
      </div>
    </dialog>
  </header>
</template>

<style scoped>
.workspace-header .brand-action {
  flex: 0 0 auto;
  gap: 10px;
  min-inline-size: 0;
}

.workspace-brand-lockup {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-inline-size: 0;
  white-space: nowrap;
}

.workspace-header .brand .workspace-brand-name {
  font-size: 19px;
  font-weight: 650;
  letter-spacing: -0.02em;
  line-height: 1.2;
}

/* CJK glyphs sit above the geometric center of the brand line box. */
.workspace-header .brand .workspace-brand-name:lang(zh) {
  position: relative;
  inset-block-start: 2px;
}

.workspace-header .workspace-brand-version {
  height: 17px;
  margin: 0;
  padding-inline: 5px;
  border-radius: 999px;
  border-color: color-mix(in srgb, var(--topbar-mark-ink) 20%, transparent);
  background: color-mix(in srgb, var(--topbar-mark-ink) 7%, transparent);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0;
}

.workspace-mobile-actions,
.workspace-mobile-menu {
  display: none;
}

@media (max-width: 768px) {
  .workspace-header .brand-action { gap: 7px; }
  .workspace-header .brand .workspace-brand-name { font-size: 16px; }

  .workspace-header .workspace-global-nav {
    display: none;
  }

  .workspace-mobile-actions {
    display: flex;
    flex: 0 0 auto;
    gap: 7px;
    align-items: center;
    margin-inline-start: auto;
  }

  .workspace-mobile-tools,
  .workspace-mobile-actions .workspace-mobile-settings,
  .workspace-mobile-menu-close {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    min-width: 44px;
    min-height: 44px;
    padding: 0;
    border: 1px solid var(--topbar-border);
    border-radius: 12px;
    color: var(--topbar-ink);
    background: var(--topbar-pill-active);
    font-size: 13px;
    font-weight: 600;
    text-decoration: none;
  }

  .workspace-mobile-actions .workspace-mobile-settings,
  .workspace-mobile-menu-close {
    padding: 0;
    background: transparent;
  }

  .workspace-mobile-settings[aria-current="page"] {
    box-shadow: inset 0 0 0 1px var(--topbar-mark-ink);
  }

  .workspace-mobile-actions svg,
  .workspace-mobile-menu svg {
    flex: none;
    width: 18px;
    height: 18px;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linecap: round;
    stroke-linejoin: round;
  }

  .workspace-mobile-menu[open] {
    position: fixed;
    inset: calc(env(safe-area-inset-top, 0px) + 64px) 12px auto;
    display: block;
    box-sizing: border-box;
    width: auto;
    max-width: 480px;
    max-height: calc(100dvh - 82px - env(safe-area-inset-top, 0px) - env(safe-area-inset-bottom, 0px));
    margin: 0 auto;
    padding: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
    border: 1px solid var(--line-strong);
    border-radius: 18px;
    color: var(--ink);
    background: var(--specular-spot, none), var(--surface-glass-float, var(--surface-card));
    -webkit-backdrop-filter: blur(24px) saturate(180%);
    backdrop-filter: blur(24px) saturate(180%);
    box-shadow: var(--shadow-float, 0 18px 48px rgb(8 20 24 / 24%));
    animation: workspace-mobile-menu-in 220ms var(--ease-spring, ease-out) backwards;
  }

  .workspace-mobile-menu::backdrop {
    background: rgb(8 18 24 / 32%);
    -webkit-backdrop-filter: blur(6px);
    backdrop-filter: blur(6px);
  }

  .workspace-mobile-menu-content { padding: 10px; }
  .workspace-mobile-menu-heading {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding-inline-start: 6px;
    margin-bottom: 8px;
  }

  .workspace-mobile-menu-heading h2 { margin: 0; font-size: 15px; }
  .workspace-mobile-menu-close { color: inherit; border-color: transparent; }
  .workspace-mobile-menu-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 7px;
  }

  .workspace-mobile-menu-grid a {
    display: flex;
    min-height: 48px;
    align-items: center;
    justify-content: space-between;
    gap: 4px;
    padding: 7px 9px;
    border: 1px solid var(--line);
    border-radius: 11px;
    color: var(--ink);
    background: var(--surface-subtle);
    font-size: 13px;
    line-height: 1.35;
    text-decoration: none;
    overflow-wrap: anywhere;
    transition: background-color 150ms var(--ease-out, ease), border-color 150ms var(--ease-out, ease), color 150ms var(--ease-out, ease), transform 140ms var(--ease-out, ease);
  }

  .workspace-mobile-menu-grid a:active {
    transform: scale(0.97);
  }

  .workspace-mobile-menu-grid a[aria-current="page"] {
    color: var(--accent);
    background: var(--accent-soft);
    border-color: color-mix(in srgb, var(--accent) 44%, var(--line));
    font-weight: 650;
  }

  .workspace-mobile-menu-grid a svg { width: 15px; height: 15px; }
}

@keyframes workspace-mobile-menu-in {
  from { opacity: 0; transform: translate3d(0, -10px, 0) scale(0.97); }
  to { opacity: 1; transform: none; }
}

@media (prefers-reduced-motion: reduce) {
  .workspace-mobile-menu[open] { animation: none; }
}
</style>
