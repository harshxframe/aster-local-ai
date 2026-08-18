import type {
  BackupEntry, Conversation, ConversationPatch, Doc, Memory, MemoryStats, Model, Project,
  RuntimeStatus, Settings, StreamEvent,
} from './types'

const BASE = '/v1'

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(BASE + path, {
      ...init,
      headers: init?.body instanceof FormData
        ? init?.headers
        : { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    })
  } catch {
    throw new ApiError('Cannot reach the Aster engine. Is it running?', 0)
  }
  if (!response.ok) {
    let detail = `Request failed (${response.status})`
    try {
      const body = await response.json()
      detail = body.detail ?? detail
    } catch { /* keep the generic message */ }
    throw new ApiError(detail, response.status)
  }
  if (response.status === 204) return undefined as T
  const text = await response.text()
  return (text ? JSON.parse(text) : undefined) as T
}

const get = <T>(path: string) => request<T>(path)
const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
const patch = <T>(path: string, body: unknown) =>
  request<T>(path, { method: 'PATCH', body: JSON.stringify(body) })
const del = <T>(path: string) => request<T>(path, { method: 'DELETE' })

export const api = {
  health: () => get<{ ok: boolean; data_dir: string; runtime: RuntimeStatus }>('/health'),

  models: () => get<{ models: Model[]; runtime: RuntimeStatus; directories: { id: string; path: string }[] }>('/models'),
  loadModel: (model_id: string) => post<RuntimeStatus>('/models/load', { model_id, set_default: true }),
  unloadModel: () => post<RuntimeStatus>('/models/unload'),
  addModelDir: (path: string) => post<{ models: Model[] }>('/models/directories', { path }),
  removeModelDir: (id: string) => del<{ models: Model[] }>(`/models/directories/${id}`),

  projects: () => get<{ projects: Project[] }>('/projects'),
  project: (id: string) => get<Project>(`/projects/${id}`),
  createProject: (body: Partial<Project>) => post<Project>('/projects', body),
  updateProject: (id: string, body: Partial<Project>) => patch<Project>(`/projects/${id}`, body),
  deleteProject: (id: string) => del<void>(`/projects/${id}`),

  conversations: (scope = 'all', projectId?: string) =>
    get<{ conversations: Conversation[] }>(
      `/conversations?scope=${scope}${projectId ? `&project_id=${projectId}` : ''}`),
  conversation: (id: string) => get<Conversation>(`/conversations/${id}`),
  createConversation: (body: ConversationPatch) => post<Conversation>('/conversations', body),
  updateConversation: (id: string, body: ConversationPatch) =>
    patch<Conversation>(`/conversations/${id}`, body),
  deleteConversation: (id: string) => del<void>(`/conversations/${id}`),
  deleteMessage: (id: string) => del<void>(`/messages/${id}`),
  stop: (id: string) => post<{ stopped: boolean }>(`/conversations/${id}/stop`),

  memories: (params: { scope?: string; project_id?: string; q?: string } = {}) => {
    const search = new URLSearchParams()
    if (params.scope) search.set('scope', params.scope)
    if (params.project_id) search.set('project_id', params.project_id)
    if (params.q) search.set('q', params.q)
    return get<{ memories: Memory[]; stats: MemoryStats }>(`/memories?${search}`)
  },
  createMemory: (body: Partial<Memory>) => post<Memory>('/memories', body),
  updateMemory: (id: string, body: Partial<Memory>) => patch<Memory>(`/memories/${id}`, body),
  deleteMemory: (id: string) => del<void>(`/memories/${id}`),
  clearMemories: (scope: string, projectId?: string) =>
    post<{ deleted: number }>(`/memories/clear?scope=${scope}${projectId ? `&project_id=${projectId}` : ''}`),

  documents: (scope = 'all', projectId?: string) =>
    get<{ documents: Doc[]; supported: string[] }>(
      `/documents?scope=${scope}${projectId ? `&project_id=${projectId}` : ''}`),
  document: (id: string) => get<Doc>(`/documents/${id}`),
  uploadDocument: (file: File, projectId?: string | null) => {
    const form = new FormData()
    form.append('file', file)
    if (projectId) form.append('project_id', projectId)
    return request<Doc>('/documents', { method: 'POST', body: form })
  },
  reindexDocument: (id: string) => post<Doc>(`/documents/${id}/reindex`),
  deleteDocument: (id: string) => del<void>(`/documents/${id}`),
  ragSearch: (q: string, projectId?: string) =>
    post<{ results: { chunk_id: string; document_title: string; content: string; score: number; page: number | null }[] }>(
      `/rag/search?q=${encodeURIComponent(q)}${projectId ? `&project_id=${projectId}` : ''}`),

  settings: () => get<Settings>('/settings'),
  updateSettings: (section: string, body: unknown) => patch<Record<string, unknown>>(`/settings/${section}`, body),
  setCredential: (key: string, value: string) => post<{ credentials: Record<string, boolean> }>('/credentials', { key, value }),
  deleteCredential: (key: string) => del<{ credentials: Record<string, boolean> }>(`/credentials/${key}`),

  webSearchStatus: () => get<{ available: boolean; reason: string; enabled: boolean; allow_network: boolean }>('/tools/web-search/status'),
  webSearch: (q: string) => post<{ results: { title: string; url: string; snippet: string }[] }>(`/tools/web-search?q=${encodeURIComponent(q)}`),

  backups: () => get<{ backups: BackupEntry[]; excludes: string[]; format_version: number }>('/backups'),
  exportBackup: (label = '') => post<{ path: string; name: string; size_bytes: number }>('/backups/export', { label }),
  deleteBackup: (name: string) => del<void>(`/backups/${encodeURIComponent(name)}`),
  importBackup: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<{ restored_from: string; safety_backup: string }>('/backups/import', { method: 'POST', body: form })
  },
  downloadBackupUrl: (name: string) => `${BASE}/backups/${encodeURIComponent(name)}/download`,
  resetData: () => post<{ reset: boolean; safety_backup: string }>('/data/reset?confirm=DELETE'),

  search: (q: string) => get<{
    messages: { id: string; conversation_id: string; snippet: string; conversation_title: string; project_name: string | null }[]
    memories: Memory[]
    documents: Doc[]
  }>(`/search?q=${encodeURIComponent(q)}`),
}

/** POST a chat turn and yield decoded SSE events as they arrive. */
export async function* streamChat(
  conversationId: string,
  body: { content: string; thinking?: boolean; web_search?: boolean; attachments?: unknown[]; regenerate_from?: string },
  signal: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const response = await fetch(`${BASE}/conversations/${conversationId}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!response.ok || !response.body) {
    let detail = `Chat failed (${response.status})`
    try { detail = (await response.json()).detail ?? detail } catch { /* ignore */ }
    throw new ApiError(detail, response.status)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    // SSE frames are separated by a blank line.
    const frames = buffer.split('\n\n')
    buffer = frames.pop() ?? ''
    for (const frame of frames) {
      const line = frame.split('\n').find((l) => l.startsWith('data: '))
      if (!line) continue
      try {
        yield JSON.parse(line.slice(6)) as StreamEvent
      } catch {
        // A partial frame should never reach here, but never kill the stream.
      }
    }
  }
}
