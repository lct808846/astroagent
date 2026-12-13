import { defineStore } from 'pinia'
import { ACCOUNT_SCOPE } from '../api/resourceScope'
import { api } from '../api'
import { knowledgeApi } from '../api/knowledge'
import { projectsApi } from '../api/projects'
import { identityUser } from '../identity-state'
import type { Conversation, Project, ProjectCreate, ProjectDetail, ProjectSummary } from '../types'

let pendingLoad: Promise<void> | null = null
const inFlightDetails = new Map<string, Promise<ProjectDetail>>()
const inFlightSummaries = new Map<string, Promise<ProjectSummary>>()
const CACHE_TTL_MS = 60_000
const ACTIVE_PROJECT_KEY = 'astroagent.active_project_id.v1'

function readSavedActiveProject() {
  try { return sessionStorage.getItem(ACTIVE_PROJECT_KEY) || '' } catch { return '' }
}

interface CachedEntry<T> {
  data: T
  fetchedAt: number
  version: number
}

export const useProjects = defineStore('projects', {
  state: () => ({
    ownerId: '' as string,
    projects: [] as Project[],
    archivedProjects: [] as Project[],
    archivedLoaded: false,
    activeProjectId: readSavedActiveProject(),
    memberships: {} as Record<string, string>,
    sourceCounts: {} as Record<string, number>,
    projectVersions: {} as Record<string, number>,
    detailCache: {} as Record<string, CachedEntry<ProjectDetail>>,
    summaryCache: {} as Record<string, CachedEntry<ProjectSummary>>,
    loaded: false,
    loading: false,
  }),
  getters: {
    customProjects: state => state.projects,
    activeCustomProjectId: state => {
      if (!state.activeProjectId) return ''
      return state.projects.some(item => item.id === state.activeProjectId) ? state.activeProjectId : ''
    },
    projectFor: state => (conversationId: string): Project | null => {
      const projectId = state.memberships[conversationId]
      if (!projectId) return null
      return state.projects.find(item => item.id === projectId) || null
    },
    projectNameFor: state => (conversationId: string) => {
      const projectId = state.memberships[conversationId]
      if (!projectId) return ''
      return state.projects.find(item => item.id === projectId)?.name || ''
    },
    labelFor: state => (projectId: string) => {
      if (!projectId || projectId === ACCOUNT_SCOPE) return ''
      return state.projects.find(item => item.id === projectId)?.name || '科研项目'
    },
    conversationCountFor: state => (projectId: string) => {
      let count = 0
      for (const value of Object.values(state.memberships)) {
        if (value === projectId) count++
      }
      return count
    },
  },
  actions: {
    ensureOwner() {
      const current = identityUser.value?.id || ''
      if (this.ownerId && current !== this.ownerId) {
        this.reset()
      }
      this.ownerId = current
    },
    invalidateProject(projectId?: string) {
      if (!projectId) {
        const nextVersions: Record<string, number> = {}
        for (const [key, value] of Object.entries(this.projectVersions)) {
          nextVersions[key] = value + 1
        }
        this.projectVersions = nextVersions
        this.detailCache = {}
        this.summaryCache = {}
        inFlightDetails.clear()
        inFlightSummaries.clear()
        return
      }
      this.projectVersions = {
        ...this.projectVersions,
        [projectId]: (this.projectVersions[projectId] || 0) + 1,
      }
      const nextDetails = { ...this.detailCache }
      delete nextDetails[projectId]
      this.detailCache = nextDetails
      const nextSummaries = { ...this.summaryCache }
      delete nextSummaries[projectId]
      this.summaryCache = nextSummaries
      inFlightDetails.delete(projectId)
      inFlightSummaries.delete(projectId)
    },
    load(force = false): Promise<void> {
      this.ensureOwner()
      if (pendingLoad && !force) return pendingLoad
      if (this.loaded && !force) return Promise.resolve()
      this.loading = true
      const expectedOwner = this.ownerId
      const pending: Promise<void> = Promise.all([
        projectsApi.list(),
        projectsApi.memberships(),
      ]).then(([list, memberships]) => {
        if (pendingLoad !== pending || this.ownerId !== expectedOwner) return
        this.projects = list
        this.memberships = memberships
        this.loaded = true
        if (this.activeProjectId && !list.some(item => item.id === this.activeProjectId)) {
          this.setActiveProject('')
        }
      }).finally(() => {
        if (pendingLoad !== pending) return
        pendingLoad = null
        this.loading = false
      })
      pendingLoad = pending
      return pending
    },
    async loadArchived(force = false): Promise<Project[]> {
      this.ensureOwner()
      if (this.archivedLoaded && !force) return this.archivedProjects
      const list = await projectsApi.archived()
      this.archivedProjects = list
      this.archivedLoaded = true
      return list
    },
    async loadDetail(projectId: string, force = false): Promise<ProjectDetail> {
      this.ensureOwner()
      const version = this.projectVersions[projectId] || 0
      const cached = this.detailCache[projectId]
      if (!force && cached && cached.version === version && Date.now() - cached.fetchedAt < CACHE_TTL_MS) {
        return cached.data
      }
      if (!force) {
        const existing = inFlightDetails.get(projectId)
        if (existing) return existing
      }
      const expectedOwner = this.ownerId
      const req = projectsApi.detail(projectId).then(detail => {
        if (this.ownerId === expectedOwner && (this.projectVersions[projectId] || 0) === version) {
          this.detailCache = {
            ...this.detailCache,
            [projectId]: { data: detail, fetchedAt: Date.now(), version },
          }
          this.upsert(detail)
        }
        return detail
      }).finally(() => {
        if (inFlightDetails.get(projectId) === req) inFlightDetails.delete(projectId)
      })
      inFlightDetails.set(projectId, req)
      return req
    },
    async loadSummary(projectId: string, force = false): Promise<ProjectSummary> {
      this.ensureOwner()
      const version = this.projectVersions[projectId] || 0
      const cached = this.summaryCache[projectId]
      if (!force && cached && cached.version === version && Date.now() - cached.fetchedAt < CACHE_TTL_MS) {
        return cached.data
      }
      if (!force) {
        const existing = inFlightSummaries.get(projectId)
        if (existing) return existing
      }
      const expectedOwner = this.ownerId
      const req = projectsApi.summary(projectId).then(summary => {
        if (this.ownerId === expectedOwner && (this.projectVersions[projectId] || 0) === version) {
          this.summaryCache = {
            ...this.summaryCache,
            [projectId]: { data: summary, fetchedAt: Date.now(), version },
          }
          this.upsert(summary.project)
        }
        return summary
      }).finally(() => {
        if (inFlightSummaries.get(projectId) === req) inFlightSummaries.delete(projectId)
      })
      inFlightSummaries.set(projectId, req)
      return req
    },
    async create(
      name: string,
      description = '',
      extra?: { instructions?: string; memory_scope?: 'project_and_global' | 'project_only' },
    ): Promise<Project> {
      this.ensureOwner()
      const created = await projectsApi.create(name, description, extra)
      this.projects = [created, ...this.projects.filter(item => item.id !== created.id)]
      this.sourceCounts = { ...this.sourceCounts, [created.id]: 0 }
      this.invalidateProject(created.id)
      return created
    },
    async archiveProject(projectOrId: Project | string): Promise<Project> {
      this.ensureOwner()
      const project = typeof projectOrId === 'string'
        ? (this.projects.find(item => item.id === projectOrId) || await projectsApi.detail(projectOrId))
        : projectOrId
      const archived = await projectsApi.archiveProject(project)
      this.projects = this.projects.filter(item => item.id !== project.id)
      this.archivedProjects = [archived, ...this.archivedProjects.filter(item => item.id !== project.id)]
      if (this.activeProjectId === project.id) this.setActiveProject('')
      this.invalidateProject(project.id)
      return archived
    },
    async unarchiveProject(projectOrId: Project | string): Promise<Project> {
      this.ensureOwner()
      const project = typeof projectOrId === 'string'
        ? (this.archivedProjects.find(item => item.id === projectOrId) || await projectsApi.detail(projectOrId))
        : projectOrId
      const restored = await projectsApi.unarchiveProject(project)
      this.archivedProjects = this.archivedProjects.filter(item => item.id !== project.id)
      this.projects = [restored, ...this.projects.filter(item => item.id !== project.id)]
      this.invalidateProject(project.id)
      return restored
    },
    async startConversationDetail(projectId: string): Promise<Conversation> {
      this.ensureOwner()
      const created = await api.create(undefined, projectId)
      this.memberships = { ...this.memberships, [created.id]: projectId }
      this.invalidateProject(projectId)
      void this.load(true).catch(() => undefined)
      return created
    },
    async startConversation(projectId: string): Promise<string> {
      const created = await this.startConversationDetail(projectId)
      return created.id
    },
    setSourceCount(projectId: string, count: number) {
      this.sourceCounts = { ...this.sourceCounts, [projectId]: count }
    },
    async refreshSourceCount(projectId: string): Promise<number> {
      const docs = await knowledgeApi.list(projectId)
      const readyCount = docs.filter(doc => doc.state === 'ready' || doc.state === 'partial').length
      this.sourceCounts = { ...this.sourceCounts, [projectId]: readyCount }
      return readyCount
    },
    setActiveProject(projectId: string) {
      const normalized = projectId || ''
      this.activeProjectId = normalized
      try {
        if (normalized) sessionStorage.setItem(ACTIVE_PROJECT_KEY, normalized)
        else sessionStorage.removeItem(ACTIVE_PROJECT_KEY)
      } catch { /* Ignore storage restrictions. */ }
    },
    upsert(project: Project) {
      if (project.archived_at) {
        this.projects = this.projects.filter(item => item.id !== project.id)
        this.archivedProjects = [project, ...this.archivedProjects.filter(item => item.id !== project.id)]
        return
      }
      this.projects = [project, ...this.projects.filter(item => item.id !== project.id)]
    },
    removeLocal(projectId: string) {
      this.projects = this.projects.filter(item => item.id !== projectId)
      this.archivedProjects = this.archivedProjects.filter(item => item.id !== projectId)
      if (this.activeProjectId === projectId) this.setActiveProject('')
      const next: Record<string, string> = {}
      for (const [cid, pid] of Object.entries(this.memberships)) {
        if (pid !== projectId) next[cid] = pid
      }
      this.memberships = next
      const nextCounts = { ...this.sourceCounts }
      delete nextCounts[projectId]
      this.sourceCounts = nextCounts
      this.invalidateProject(projectId)
    },
    reset() {
      pendingLoad = null
      inFlightDetails.clear()
      inFlightSummaries.clear()
      this.projects = []
      this.archivedProjects = []
      this.archivedLoaded = false
      this.setActiveProject('')
      this.memberships = {}
      this.sourceCounts = {}
      this.projectVersions = {}
      this.detailCache = {}
      this.summaryCache = {}
      this.loaded = false
      this.loading = false
    },
  },
})
