import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory, type RouteLocationNormalized } from 'vue-router'
import IdentityRoot from './views/IdentityRoot.vue'
import { identityGuard } from './identity-state'
import { initAppearance } from './stores/appearance'
import { initLocale } from './stores/locale'
import { initMotionEngine } from './utils/motionEngine'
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
import './identity.css'
import './catalog-workspace.css'
import './papers-workspace.css'
import './page-transitions.css'
import './image-library.css'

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

function projectRedirect(to: Pick<RouteLocationNormalized, 'query' | 'params'>) {
  const project = typeof to.params.projectId === 'string' ? to.params.projectId : ''
  if (!project) return { path: '/workbench' }
  return { path: '/workbench', query: { ...to.query, project } }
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
    { path: '/projects/:projectId', redirect: projectRedirect },
    { path: '/projects/:projectId/overview', redirect: retiredPageRedirect },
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
router.addRoute({ path: '/pdf-reader', name: 'pdf-reader', component: { render: () => null } })
router.addRoute({ path: '/images/:imageId?', component: { render: () => null } })
router.addRoute({ path: '/account', redirect: { path: '/settings', query: { section: 'account' } } })
for (const path of ['/login', '/register', '/activate', '/resend', '/forgot-password', '/reset-password', '/application-status', '/admin', '/feedback']) router.addRoute({ path, component: { render: () => null } })
initAppearance()
initLocale()
router.beforeEach(identityGuard)
createApp(IdentityRoot).use(createPinia()).use(router).mount('#app')
initMotionEngine()
