import { choices, preferences } from './stores/workspacePreferences'
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory, type RouteLocationNormalized } from 'vue-router'
import IdentityRoot from './views/IdentityRoot.vue'
import { identityGuard, isIdentityPage } from './identity-state'
import {
  initAppearance,
  applyAppearanceToDom,
  loadSavedAppearance,
} from './stores/appearance'
import { initLocale } from './stores/locale'
import { initMotionEngine } from './utils/motionEngine'
import { preloadRouteForPath } from './utils/routePreload'
import './style.css'
import './observation-log.css'
import './glass-surfaces.css'
import './typography.css'
import './conversation-sidebar.css'
import './conversation-layout.css'
import './markdown-answer.css'
import './user-message.css'
import './interaction-surfaces.css'
import './model-selector.css'
import './attachments.css'
import './plot-workspace.css'
import './research-flow.css'
import './workspace-theme.css'
import './workbench-plot.css'
import './page-transitions.css'
import './firmament-r2.css'

function plottingRedirect(to: Pick<RouteLocationNormalized, 'query' | 'params'>) {
  const conversation = typeof to.query.conversation === 'string' ? to.query.conversation : ''
  const project = typeof to.params.projectId === 'string' ? to.params.projectId : typeof to.query.project === 'string' ? to.query.project : ''
  return { path: conversation ? `/conversations/${encodeURIComponent(conversation)}` : '/workbench', query: {
    tool: 'plot',
    ...(project ? { project } : {}),
    ...(typeof to.query.turn === 'string' ? { plot_turn: to.query.turn } : {}),
    ...(typeof to.query.dataset === 'string' ? { plot_dataset: to.query.dataset } : {}),
    ...(typeof to.query.snapshot === 'string' ? { plot_snapshot: to.query.snapshot } : {}),
    ...(typeof to.query.query === 'string' ? { plot_query: to.query.query } : {}),
  } }
}

function computeRedirect(to: Pick<RouteLocationNormalized, 'query' | 'params'>) {
  const project = typeof to.params.projectId === 'string' ? to.params.projectId : typeof to.query.project === 'string' ? to.query.project : ''
  const taskId = typeof to.params.taskId === 'string' ? to.params.taskId : ''
  return {
    path: '/workbench',
    query: {
      result: 'compute',
      ...(project ? { project } : {}),
      ...(taskId ? { compute_task: taskId } : {}),
    },
  }
}

function tablesRedirect(to: Pick<RouteLocationNormalized, 'query' | 'params'>) {
  const project = typeof to.params.projectId === 'string' ? to.params.projectId : typeof to.query.project === 'string' ? to.query.project : ''
  const dataset = typeof to.query.dataset === 'string' ? to.query.dataset : typeof to.query.table_dataset === 'string' ? to.query.table_dataset : ''
  const run = typeof to.query.run === 'string' ? to.query.run : typeof to.query.table_run === 'string' ? to.query.table_run : ''
  return {
    path: '/workbench',
    query: {
      result: 'tables',
      ...(project ? { project } : {}),
      ...(dataset ? { table_dataset: dataset } : {}),
      ...(run ? { table_run: run } : {}),
    },
  }
}

function retiredPageRedirect(to: Pick<RouteLocationNormalized, 'params'>) {
  const project = to.params.projectId
  return { path: '/workbench', query: typeof project === 'string' ? { project } : {} }
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/local-assistant', redirect: '/workbench' },
    { path: '/projects/:projectId/plotting', redirect: plottingRedirect },
    { path: '/settings', component: { render: () => null } },
    { path: '/profile', component: { render: () => null } },
    { path: '/library/:editionId?', component: { render: () => null } },
    { path: '/literature/:itemId?', component: { render: () => null } },
    { path: '/knowledge/:documentId?', redirect: retiredPageRedirect },
    { path: '/rag', redirect: retiredPageRedirect },
    { path: '/workflows/:runId?', redirect: retiredPageRedirect },
    { path: '/tables', redirect: tablesRedirect },
    { path: '/compute/:taskId?', redirect: computeRedirect },
    { path: '/projects/:projectId/rag', redirect: retiredPageRedirect },
    { path: '/', component: { render: () => null } },
    { path: '/workbench', component: { render: () => null } },
    { path: '/conversations/:id', component: { render: () => null } },
    { path: '/projects', redirect: '/workbench' },
    { path: '/projects/:projectId', component: { render: () => null } },
    { path: '/projects/:projectId/resources/:resource(workspace|knowledge|images|tables|plot|compute|snapshots|schedules)', name: 'project-resources', component: { render: () => null } },
    { path: '/projects/:projectId/overview', redirect: to => '/projects/' + to.params.projectId },
    { path: '/projects/:projectId/knowledge/:documentId?', redirect: retiredPageRedirect },
    { path: '/projects/:projectId/workflows/:runId?', redirect: retiredPageRedirect },
    { path: '/projects/:projectId/tables', redirect: tablesRedirect },
    { path: '/projects/:projectId/compute/:taskId?', redirect: computeRedirect },
  ],
})
router.addRoute({ path: '/plotting', redirect: plottingRedirect })
router.addRoute({ path: '/catalogs/:catalogId?', component: { render: () => null } })
router.addRoute({ path: '/papers/:paperId?', component: { render: () => null } })
router.addRoute({
  path: '/projects/:projectId/papers',
  redirect: to => ({
    path: '/papers',
    query: typeof to.params.projectId === 'string' ? { project: to.params.projectId } : {},
  }),
})
router.addRoute({ path: '/extensions', component: { render: () => null } })
router.addRoute({ path: '/images/:imageId?', component: { render: () => null } })
router.addRoute({ path: '/account', redirect: { path: '/settings', query: { section: 'account' } } })
for (const path of ['/login', '/register', '/activate', '/resend', '/forgot-password', '/reset-password', '/application-status', '/admin', '/feedback']) router.addRoute({ path, component: { render: () => null } })
document.documentElement.toggleAttribute('data-public-portal', location.pathname === '/' || isIdentityPage(location.pathname))
initAppearance()
initLocale()
router.beforeEach(to => {
  void preloadRouteForPath(to.path)
})
router.beforeEach(identityGuard)
router.afterEach((to, _from, failure) => {
  if (failure) return

  const isFirmamentWorkspace =
    to.path === '/workbench' ||
    to.path.startsWith('/conversations/')

  const root = document.documentElement
  root.toggleAttribute('data-public-portal', to.path === '/' || isIdentityPage(to.path))

  if (
    root.hasAttribute('data-firmament-workspace')
      !== isFirmamentWorkspace
  ) {
    root.toggleAttribute(
      'data-firmament-workspace',
      isFirmamentWorkspace,
    )

    applyAppearanceToDom(loadSavedAppearance())
  }
  try {
    if (/^\/projects\/[\w-]+/.test(to.path)) localStorage.setItem('astroagent.workspace.recentProject', '/projects/' + to.path.split('/')[2])
    if (/^\/(workbench|projects|conversations|catalogs|images|library|literature|papers)(\/|$)/.test(to.path)) localStorage.setItem('astroagent.workspace.resume', to.path)
  } catch { /* Private browsing. */ }
  if (preferences.home !== 'last') return
  const page = to.path.startsWith('/conversations/') ? '/workbench' : '/' + to.path.split('/')[1]
  if (!choices.home.some(path => path === page)) return
  try { localStorage.setItem('astroagent.workspace.last', page) } catch { /* Storage disabled. */ }
})
router.beforeResolve(async to => {
  await preloadRouteForPath(to.path)
})
createApp(IdentityRoot).use(createPinia()).use(router).mount('#app')
initMotionEngine()
