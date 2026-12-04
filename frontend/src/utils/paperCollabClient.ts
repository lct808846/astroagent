import * as Y from 'yjs'
import {
  buildPaperWsUrl,
  type PaperCommentItem,
  type PaperCompileJobSummary,
  type PaperFileEntry,
  type PaperRole,
} from '../api/papers'

export type CollabSyncStatus =
  | 'connecting'
  | 'synced'
  | 'saving'
  | 'offline'
  | 'offline_dirty'
  | 'readonly'
  | 'revoked'

export interface PaperCollaboratorPresence {
  user_id: string
  username: string
  email: string
  avatar_url: string
  role: PaperRole
  color: string
  active_file_id: string | null
  cursor_line: number | null
  cursor_col: number | null
  selection_from: number | null
  selection_to: number | null
}

export interface PaperCollabCallbacks {
  onStatusChange?: (status: CollabSyncStatus, savedAt: string | null) => void
  onFileSynced?: (fileId: string) => void
  onPresenceChange?: (users: PaperCollaboratorPresence[]) => void
  onTreeChanged?: (payload: { tree_version: number; main_file: string; files: PaperFileEntry[] }) => void
  onCommentEvent?: (action: string, comment: PaperCommentItem) => void
  onCompileEvent?: (compile: PaperCompileJobSummary) => void
  onMembersChanged?: () => void
  onRoleChanged?: (role: PaperRole, canDownload: boolean) => void
  onAccessRevoked?: (message: string) => void
  onError?: (code: string, message: string) => void
}

function uint8ToBase64(bytes: Uint8Array): string {
  let binary = ''
  const chunk = 0x8000
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk))
  }
  return btoa(binary)
}

function base64ToUint8(b64: string): Uint8Array {
  const binary = atob(b64)
  const out = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i)
  return out
}

interface ManagedDoc {
  fileId: string
  doc: Y.Doc
  ytext: Y.Text
  synced: boolean
  pendingAcks: Set<string>
  lastServerStateVector: Uint8Array | null
  updateListener: (update: Uint8Array, origin: unknown) => void
}

/**
 * Paper-level Yjs + authenticated WebSocket client.
 *
 * - Never duplicates initial text: waits for authoritative `sync_state` from server.
 * - Marks `synced` ("已保存") ONLY after receiving server `save_ack` from PostgreSQL commit.
 * - Reconnects with exponential backoff, re-verifies auth/role on server, and reconciles
 *   offline local changes via Yjs state-vector diff!
 */
export class PaperCollabClient {
  private ws: WebSocket | null = null
  private destroyed = false
  private reconnectAttempt = 0
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private pingTimer: ReturnType<typeof setInterval> | null = null
  private docs = new Map<string, ManagedDoc>()
  private activeFileId: string | null = null
  private status: CollabSyncStatus = 'connecting'
  private lastSavedAt: string | null = null
  private ackCounter = 0
  private role: PaperRole

  constructor(
    private paperId: string,
    initialRole: PaperRole,
    private callbacks: PaperCollabCallbacks,
  ) {
    this.role = initialRole
    this.connect()
  }

  private setStatus(next: CollabSyncStatus, savedAt?: string) {
    if (savedAt) this.lastSavedAt = savedAt
    if (this.status === 'revoked' && next !== 'revoked') return
    this.status = next
    this.callbacks.onStatusChange?.(next, this.lastSavedAt)
  }

  public getRole(): PaperRole {
    return this.role
  }

  public setRole(role: PaperRole) {
    this.role = role
    if (role === 'reviewer' && this.status === 'synced') {
      this.setStatus('readonly')
    } else if (role !== 'reviewer' && this.status === 'readonly') {
      this.setStatus('synced')
    }
  }

  public ensureFileDoc(fileId: string): { doc: Y.Doc; ytext: Y.Text; synced: boolean } {
    let managed = this.docs.get(fileId)
    if (!managed) {
      const doc = new Y.Doc()
      const ytext = doc.getText('content')
      const updateListener = (update: Uint8Array, origin: unknown) => {
        if (origin === 'remote-ws') return
        if (this.role === 'reviewer') return
        this.pushLocalUpdate(fileId, update)
      }
      doc.on('update', updateListener)
      managed = {
        fileId,
        doc,
        ytext,
        synced: false,
        pendingAcks: new Set(),
        lastServerStateVector: null,
        updateListener,
      }
      this.docs.set(fileId, managed)
    }
    return { doc: managed.doc, ytext: managed.ytext, synced: managed.synced }
  }

  public openFile(fileId: string): { doc: Y.Doc; ytext: Y.Text; synced: boolean } {
    this.activeFileId = fileId
    const info = this.ensureFileDoc(fileId)
    const managed = this.docs.get(fileId)!
    this.sendOpenFile(managed)
    return info
  }

  public evictFile(fileId: string): void {
    const managed = this.docs.get(fileId)
    if (!managed) return
    managed.doc.off('update', managed.updateListener)
    managed.doc.destroy()
    this.docs.delete(fileId)
  }

  public sendAwareness(payload: {
    file_id: string
    cursor_line: number | null
    cursor_col: number | null
    selection_from: number | null
    selection_to: number | null
  }): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return
    this.ws.send(JSON.stringify({ type: 'awareness', ...payload }))
  }

  private sendOpenFile(managed: ManagedDoc): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return
    const payload: Record<string, unknown> = {
      type: 'open_file',
      file_id: managed.fileId,
    }
    if (managed.synced) {
      payload.state_vector = uint8ToBase64(Y.encodeStateVector(managed.doc))
    }
    this.ws.send(JSON.stringify(payload))
  }

  private pushLocalUpdate(fileId: string, update: Uint8Array): void {
    const managed = this.docs.get(fileId)
    if (!managed) return
    const ackId = `ack-${++this.ackCounter}`
    managed.pendingAcks.add(ackId)

    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      this.setStatus('offline_dirty')
      return
    }
    this.setStatus('saving')
    this.ws.send(
      JSON.stringify({
        type: 'yjs_update',
        file_id: fileId,
        update: uint8ToBase64(update),
        client_ack_id: ackId,
      }),
    )
  }

  private hasAnyPendingWrites(): boolean {
    for (const m of this.docs.values()) {
      if (m.pendingAcks.size > 0) return true
    }
    return false
  }

  private connect(): void {
    if (this.destroyed || this.status === 'revoked') return
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return
    }
    this.setStatus(this.hasAnyPendingWrites() ? 'offline_dirty' : 'connecting')
    const url = buildPaperWsUrl(this.paperId)
    const ws = new WebSocket(url)
    this.ws = ws

    ws.onopen = () => {
      if (this.destroyed || this.ws !== ws) {
        ws.close()
        return
      }
      this.reconnectAttempt = 0
      if (this.pingTimer) clearInterval(this.pingTimer)
      this.pingTimer = setInterval(() => {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
          this.ws.send(JSON.stringify({ type: 'ping' }))
        }
      }, 20000)
      // Reconcile any files that accumulated offline pending writes first
      for (const managed of this.docs.values()) {
        if (managed.fileId !== this.activeFileId && managed.pendingAcks.size > 0) {
          this.sendOpenFile(managed)
        }
      }
      if (this.activeFileId) {
        const managed = this.docs.get(this.activeFileId)
        if (managed) this.sendOpenFile(managed)
      }
    }

    ws.onmessage = event => {
      if (this.destroyed || typeof event.data !== 'string') return
      let msg: Record<string, unknown>
      try {
        msg = JSON.parse(event.data) as Record<string, unknown>
      } catch {
        return
      }
      this.handleMessage(msg)
    }

    ws.onclose = event => {
      if (this.pingTimer) {
        clearInterval(this.pingTimer)
        this.pingTimer = null
      }
      if (this.ws === ws) this.ws = null
      if (this.destroyed) return
      if (event.code === 4403 || event.code === 4404) {
        this.setStatus('revoked')
        this.callbacks.onAccessRevoked?.(
          event.code === 4404
            ? '该论文已被所有者删除。'
            : '您的论文访问权限已被撤销或无权访问此论文。',
        )
        return
      }
      if (event.code === 4401) {
        window.dispatchEvent(new Event('astroagent:session-expired'))
        return
      }
      this.setStatus(this.hasAnyPendingWrites() ? 'offline_dirty' : 'offline')
      this.scheduleReconnect()
    }

    ws.onerror = () => {
      // onclose handles backoff reconnect
    }
  }

  private scheduleReconnect(): void {
    if (this.destroyed || this.status === 'revoked') return
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer)
    const delay = Math.min(8000, 900 * Math.pow(1.7, this.reconnectAttempt))
    this.reconnectAttempt += 1
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null
      this.connect()
    }, delay)
  }

  private handleMessage(msg: Record<string, unknown>): void {
    const type = String(msg.type || '')
    if (type === 'welcome') {
      const serverRole = msg.role as PaperRole | undefined
      if (serverRole) this.role = serverRole
      if (this.role === 'reviewer') this.setStatus('readonly')
      return
    }
    if (type === 'sync_state') {
      const fileId = String(msg.file_id || '')
      const managed = this.docs.get(fileId)
      if (!managed) return
      const updateB64 = typeof msg.update === 'string' ? msg.update : ''
      const serverSvB64 = typeof msg.state_vector === 'string' ? msg.state_vector : ''
      const savedAt = typeof msg.saved_at === 'string' ? msg.saved_at : undefined

      if (updateB64) {
        const updateBytes = base64ToUint8(updateB64)
        if (updateBytes.length > 0) {
          Y.applyUpdate(managed.doc, updateBytes, 'remote-ws')
        }
      }
      managed.synced = true
      this.callbacks.onFileSynced?.(fileId)

      // Reconcile any unconfirmed local offline edits against the server's state vector!
      if (serverSvB64 && this.role !== 'reviewer') {
        const serverSv = base64ToUint8(serverSvB64)
        managed.lastServerStateVector = serverSv
        const missingOnServer = Y.encodeStateAsUpdate(managed.doc, serverSv)
        // A no-op Yjs update is <= 2 bytes ([0, 0])
        if (missingOnServer.length > 2) {
          managed.pendingAcks.clear()
          this.pushLocalUpdate(fileId, missingOnServer)
          return
        }
      }
      managed.pendingAcks.clear()
      this.setStatus(this.role === 'reviewer' ? 'readonly' : 'synced', savedAt)
      return
    }
    if (type === 'yjs_update') {
      const fileId = String(msg.file_id || '')
      const managed = this.docs.get(fileId)
      if (!managed) return
      const updateB64 = typeof msg.update === 'string' ? msg.update : ''
      const savedAt = typeof msg.saved_at === 'string' ? msg.saved_at : undefined
      if (updateB64) {
        const bytes = base64ToUint8(updateB64)
        if (bytes.length > 0) {
          Y.applyUpdate(managed.doc, bytes, 'remote-ws')
        }
      }
      if (!this.hasAnyPendingWrites()) {
        this.setStatus(this.role === 'reviewer' ? 'readonly' : 'synced', savedAt)
      }
      return
    }
    if (type === 'save_ack') {
      const fileId = String(msg.file_id || '')
      const managed = this.docs.get(fileId)
      const ackId = typeof msg.client_ack_id === 'string' ? msg.client_ack_id : ''
      const savedAt = typeof msg.saved_at === 'string' ? msg.saved_at : undefined
      if (managed && ackId) {
        managed.pendingAcks.delete(ackId)
      }
      if (!this.hasAnyPendingWrites()) {
        this.setStatus(this.role === 'reviewer' ? 'readonly' : 'synced', savedAt)
      }
      return
    }
    if (type === 'presence') {
      const users = Array.isArray(msg.users) ? (msg.users as PaperCollaboratorPresence[]) : []
      this.callbacks.onPresenceChange?.(users)
      return
    }
    if (type === 'tree_changed') {
      this.callbacks.onTreeChanged?.({
        tree_version: Number(msg.tree_version || 1),
        main_file: String(msg.main_file || ''),
        files: Array.isArray(msg.files) ? (msg.files as PaperFileEntry[]) : [],
      })
      return
    }
    if (type === 'comment_event') {
      if (msg.comment && typeof msg.comment === 'object') {
        this.callbacks.onCommentEvent?.(
          String(msg.action || 'updated'),
          msg.comment as PaperCommentItem,
        )
      }
      return
    }
    if (type === 'compile_event') {
      if (msg.compile && typeof msg.compile === 'object') {
        this.callbacks.onCompileEvent?.(msg.compile as PaperCompileJobSummary)
      }
      return
    }
    if (type === 'members_changed') {
      this.callbacks.onMembersChanged?.()
      return
    }
    if (type === 'role_changed') {
      const nextRole = msg.role as PaperRole
      const nextDl = Boolean(msg.can_download)
      this.setRole(nextRole)
      this.callbacks.onRoleChanged?.(nextRole, nextDl)
      return
    }
    if (type === 'access_revoked') {
      this.setStatus('revoked')
      this.callbacks.onAccessRevoked?.(
        typeof msg.message === 'string' ? msg.message : '您的论文访问权限已被撤销。',
      )
      return
    }
    if (type === 'error') {
      const ackId = typeof msg.client_ack_id === 'string' ? msg.client_ack_id : ''
      if (ackId) {
        for (const m of this.docs.values()) m.pendingAcks.delete(ackId)
      }
      this.callbacks.onError?.(
        String(msg.code || 'collab_error'),
        String(msg.message || '协同同步出现异常。'),
      )
    }
  }

  public destroy(): void {
    this.destroyed = true
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    if (this.pingTimer) {
      clearInterval(this.pingTimer)
      this.pingTimer = null
    }
    if (this.ws) {
      try {
        this.ws.close(1000, 'leave_paper')
      } catch {
        /* ignore */
      }
      this.ws = null
    }
    for (const managed of this.docs.values()) {
      managed.doc.off('update', managed.updateListener)
      managed.doc.destroy()
    }
    this.docs.clear()
  }
}
