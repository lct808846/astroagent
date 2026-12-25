<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { identityUser, logout } from '../identity-state'
import { useI18n } from '../stores/locale'
import StatusNotice from './StatusNotice.vue'

const props = defineProps<{ mode?: 'drawer-trigger' | 'drawer-page' }>()
const accountMenuId = `workspace-account-menu-${useId()}`
const emit = defineEmits<{ navigate: []; 'open-drawer-page': [] }>()
const route = useRoute()
const { bi } = useI18n()
const root = ref<HTMLElement | null>(null)
const userMenuOpen = ref(false)
const isDrawerPage = computed(() => props.mode === 'drawer-page')
const userMenuTrigger = ref<HTMLButtonElement | null>(null)
const userMenuRef = ref<HTMLElement | null>(null)
const error = ref('')
const displayName = computed(() => identityUser.value?.username?.trim() || identityUser.value?.email?.split('@')[0] || bi('科研用户', 'Researcher'))
const avatarText = computed(() => (displayName.value.slice(0, 2) || 'AA').toUpperCase())
const failedAvatarUrl = ref('')
const avatarUrl = computed(() => {
  const url = identityUser.value?.avatar_url || ''
  return url === failedAvatarUrl.value ? '' : url
})
const userRoleLabel = computed(() => identityUser.value?.admin ? bi('管理员', 'Administrator') : bi('科研工作台', 'Research Workbench'))

function positionMenu() {
  const popup = userMenuRef.value, trigger = userMenuTrigger.value
  if (!userMenuOpen.value || !popup || !trigger) return
  const bounds = trigger.getBoundingClientRect()
  const width = Math.min(Math.max(bounds.width, 200), window.innerWidth - 16)
  const above = bounds.top - 16
  const below = window.innerHeight - bounds.bottom - 16
  popup.style.width = `${width}px`
  const opensAbove = above >= popup.scrollHeight || above >= below
  popup.style.left = `${Math.max(8, Math.min(bounds.left, window.innerWidth - width - 8))}px`
  popup.style.maxHeight = `${Math.max(0, opensAbove ? above : below)}px`
  popup.style.bottom = opensAbove ? `${window.innerHeight - bounds.top + 8}px` : 'auto'
  popup.style.top = opensAbove ? 'auto' : `${bounds.bottom + 8}px`
}

function closeMenu(restoreFocus = false) {
  const popup = userMenuRef.value
  if (popup?.matches(':popover-open')) popup.hidePopover()
  userMenuOpen.value = false
  if (restoreFocus) userMenuTrigger.value?.focus({ preventScroll: true })
}

async function toggleMenu() {
  if (props.mode === 'drawer-trigger') { emit('open-drawer-page'); return }
  if (userMenuOpen.value) { closeMenu(true); return }
  userMenuOpen.value = true
  await nextTick()
  if (!userMenuOpen.value || !userMenuRef.value) return
  userMenuRef.value.showPopover()
  positionMenu()
  userMenuRef.value.querySelector<HTMLElement>('[role="menuitem"]')?.focus({ preventScroll: true })
}

function escapeMenu(event: KeyboardEvent) {
  if (!userMenuOpen.value) return
  event.stopPropagation()
  event.preventDefault()
  closeMenu(true)
}

function navigateMenu(event: KeyboardEvent) {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  const items = Array.from(userMenuRef.value?.querySelectorAll<HTMLElement>('[role="menuitem"]') || [])
  if (!items.length) return
  event.preventDefault()
  const index = items.indexOf(document.activeElement as HTMLElement)
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
    : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
  items[next]?.focus()
}

function dismissOutside(event: PointerEvent) {
  if (userMenuOpen.value && event.target instanceof Node && !root.value?.contains(event.target)) closeMenu()
}

function followLink() {
  closeMenu()
  emit('navigate')
}

async function signOut() {
  closeMenu(true)
  try { await logout() }
  catch (failure) { error.value = failure instanceof Error ? failure.message : bi('退出登录失败，请重试。', 'Sign out failed. Please retry.') }
}

watch(() => route.fullPath, () => closeMenu())
watch(() => props.mode, () => closeMenu())
onMounted(() => {
  document.addEventListener('pointerdown', dismissOutside)
  window.addEventListener('resize', positionMenu, { passive: true })
  window.addEventListener('scroll', positionMenu, { passive: true, capture: true })
})
onBeforeUnmount(() => {
  closeMenu()
  document.removeEventListener('pointerdown', dismissOutside)
  window.removeEventListener('resize', positionMenu)
  window.removeEventListener('scroll', positionMenu, true)
})
</script>

<template>
  <div ref="root" class="sidebar-user-wrap" :class="{ 'is-drawer-page': isDrawerPage }" @keydown.esc="escapeMenu">
    <div v-if="userMenuOpen || isDrawerPage" :id="accountMenuId" ref="userMenuRef" class="sidebar-user-actions" :class="isDrawerPage ? 'sidebar-user-page' : 'sidebar-user-menu'" :popover="isDrawerPage ? undefined : 'manual'" :role="isDrawerPage ? 'navigation' : 'menu'" :aria-label="bi('账号菜单', 'Account menu')" @keydown="!isDrawerPage && navigateMenu($event)">
      <div class="sidebar-user-menu-header">
        <span class="sidebar-user-avatar is-sm" aria-hidden="true">
          <img
            v-if="avatarUrl"
            :src="avatarUrl"
            alt=""
            class="sidebar-user-avatar-img"
            @error="failedAvatarUrl = avatarUrl"
          />
          <template v-else>{{ avatarText }}</template>
        </span>
        <div class="sidebar-user-menu-meta">
          <b>{{ displayName }}</b>
          <small>{{ identityUser?.email }}</small>
        </div>
      </div>
      <div class="sidebar-user-menu-divider"></div>
      <RouterLink :role="isDrawerPage ? undefined : 'menuitem'" to="/" @click="followLink">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1V10Z" /></svg>
        <span>{{ bi('网站首页', 'Homepage') }}</span>
      </RouterLink>
      <RouterLink :role="isDrawerPage ? undefined : 'menuitem'" to="/profile" @click="followLink">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><circle cx="12" cy="9.5" r="2.75" /><path d="M6.8 18.8a6 6 0 0 1 10.4 0" /></svg>
        <span>{{ bi('个人资料', 'Profile') }}</span>
      </RouterLink>
      <RouterLink :role="isDrawerPage ? undefined : 'menuitem'" to="/settings" @click="followLink">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" /></svg>
        <span>{{ bi('设置', 'Settings') }}</span>
      </RouterLink>
      <RouterLink :role="isDrawerPage ? undefined : 'menuitem'" to="/feedback" @click="followLink">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H9l-4 4v-4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Z" /><path d="M8 9h8m-8 4h5" /></svg>
        <span>{{ bi('帮助与反馈', 'Help & Feedback') }}</span>
      </RouterLink>
      <div class="sidebar-user-menu-divider"></div>
      <button type="button" :role="isDrawerPage ? undefined : 'menuitem'" class="danger" @click="signOut">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" /></svg>
        <span>{{ bi('退出登录', 'Sign Out') }}</span>
      </button>
    </div>
    <button
      v-if="!isDrawerPage"
      ref="userMenuTrigger"
      type="button"
      class="sidebar-user-card"
      :aria-expanded="mode === 'drawer-trigger' ? undefined : userMenuOpen"
      :aria-controls="userMenuOpen ? accountMenuId : undefined"
      :aria-haspopup="mode === 'drawer-trigger' ? undefined : 'menu'"
      data-tooltip-truncated
      @click="toggleMenu"
    >
      <span class="sidebar-user-avatar" aria-hidden="true">
        <img
          v-if="avatarUrl"
          :src="avatarUrl"
          alt=""
          class="sidebar-user-avatar-img"
          @error="failedAvatarUrl = avatarUrl"
        />
        <template v-else>{{ avatarText }}</template>
      </span>
      <span class="sidebar-user-info">
        <b class="sidebar-user-name" data-tooltip-source>{{ displayName }}</b>
        <small class="sidebar-user-role">{{ userRoleLabel }}</small>
      </span>
    </button>
    <StatusNotice v-if="error" :title="bi('账号操作未完成', 'Account Action Failed')" :message="error" :inline="isDrawerPage" @dismiss="error = ''" />
  </div>
</template>

<style scoped>
.sidebar-user-wrap { position: relative; display: flex; align-items: center; min-width: 0; }
.sidebar-user-card {
  display: flex;
  align-items: center;
  gap: 11px;
  width: 100%;
  min-height: 54px;
  padding: 6px 8px;
  border: 1px solid transparent;
  border-radius: 11px;
  background: transparent;
  box-shadow: none;
  transform: none;
  color: var(--ink);
  text-align: left;
  cursor: pointer;
  transition: background-color 150ms ease, border-color 150ms ease;
}
.sidebar-user-card:hover:not(:disabled),
.sidebar-user-card:active:not(:disabled),
.sidebar-user-card[aria-expanded="true"] {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent) 26%, var(--line));
  box-shadow: none;
  transform: none;
}
.sidebar-user-avatar {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  flex: 0 0 32px;
  border-radius: 999px;
  overflow: hidden;
  background: linear-gradient(135deg, var(--accent), var(--accent-hover));
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
  box-shadow: 0 2px 6px rgb(0 0 0 / 18%), inset 0 1px rgb(255 255 255 / 20%);
}
.sidebar-user-avatar.is-sm {
  width: 28px;
  height: 28px;
  flex: 0 0 28px;
  font-size: 11px;
}
.sidebar-user-avatar-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.sidebar-user-info {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
  line-height: 1.25;
}
.sidebar-user-name {
  font-size: var(--r2-label, 16px);
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sidebar-user-role {
  margin-top: 2px;
  font-size: var(--r2-small, 15px);
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sidebar-user-menu {
  position: fixed;
  inset: auto;
  margin: 0;
  box-sizing: border-box;
  overflow: auto;
  padding: 6px;
  border: 1px solid var(--line-strong);
  border-radius: calc(var(--radius-control, 8px) + 6px);
  background: var(--specular-spot, none), var(--surface-glass-float, var(--surface-float));
  -webkit-backdrop-filter: blur(28px) saturate(190%);
  backdrop-filter: blur(28px) saturate(190%);
  box-shadow: var(--shadow-float, var(--shadow-card-hover));
  color: var(--ink);
  animation: menu-pop-in 160ms var(--ease-out);
  transform-origin: bottom left;
}
.sidebar-user-wrap.is-drawer-page {
  display: block;
  min-height: 0;
}
.sidebar-user-page .sidebar-user-menu-header {
  padding: 10px 8px 14px;
}
.sidebar-user-page .sidebar-user-avatar {
  width: 40px;
  height: 40px;
  flex-basis: 40px;
}
.sidebar-user-page .sidebar-user-menu-meta b { font-size: 15px; }
.sidebar-user-page .sidebar-user-menu-meta small { font-size: 12px; }
.sidebar-user-actions.sidebar-user-page :is(a, button) { min-height: 46px; font-size: 14px; }
.sidebar-user-menu::before {
  content: '';
  position: absolute;
  top: 0;
  left: 10%;
  right: 10%;
  height: 1.5px;
  background: var(--specular-sheen);
  pointer-events: none;
}
.sidebar-user-menu-header {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  min-width: 0;
}
.sidebar-user-menu-meta {
  display: grid;
  min-width: 0;
  line-height: 1.3;
}
.sidebar-user-menu-meta b {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sidebar-user-menu-meta small {
  font-size: 11px;
  color: var(--ink-tertiary, var(--muted));
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sidebar-user-menu-divider {
  height: 1px;
  margin: 4px 6px;
  background: var(--line);
}
.sidebar-user-actions a,
.sidebar-user-actions button {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 36px;
  padding: 7px 10px;
  border: 0;
  border-radius: var(--radius-control, 9px);
  background: transparent;
  box-shadow: none;
  transform: none;
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 450;
  text-align: left;
  text-decoration: none;
  transition: background-color 140ms ease, color 140ms ease;
}
.sidebar-user-actions a:hover,
.sidebar-user-actions button:hover:not(:disabled),
.sidebar-user-actions button:active:not(:disabled) {
  background: var(--accent-soft);
  color: var(--accent);
  border: 0;
  box-shadow: none;
  transform: none;
}
.sidebar-user-actions svg {
  width: 16px;
  height: 16px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.75;
  stroke-linecap: round;
  stroke-linejoin: round;
  color: var(--muted);
  transition: color 140ms ease;
}
.sidebar-user-actions a:hover svg,
.sidebar-user-actions button:hover:not(:disabled) svg {
  color: currentColor;
}
.sidebar-user-actions button.danger {
  color: var(--danger);
}
.sidebar-user-actions button.danger svg {
  color: var(--danger);
}
.sidebar-user-actions button.danger:hover:not(:disabled) {
  background: var(--danger-soft);
  color: var(--danger);
}
</style>
