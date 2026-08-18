export type Role = 'user' | 'assistant' | 'system'
export type MessageStatus = 'complete' | 'streaming' | 'stopped' | 'error'

export interface ModelCapabilities { thinking: boolean; chat: boolean }

export interface Model {
  id: string
  name: string
  short_name: string
  path: string
  family: string
  size_bytes: number
  context_length: number | null
  quantization: string | null
  capabilities: ModelCapabilities
  loaded?: boolean
}

export interface RuntimeStatus {
  model_id: string | null
  info: Model | null
  loading: boolean
  error: string | null
  loaded_at: number | null
}

export interface Project {
  id: string
  name: string
  description: string
  instructions: string
  accent: string
  archived: number
  created_at: string
  updated_at: string
  conversation_count?: number
  document_count?: number
  memory_count?: number
  conversations?: Conversation[]
  documents?: Doc[]
  memories?: Memory[]
}

export interface Conversation {
  id: string
  project_id: string | null
  title: string
  model_id: string | null
  thinking: number
  web_search: number
  pinned: number
  archived: number
  created_at: string
  updated_at: string
  project_name?: string | null
  message_count?: number
  preview?: string | null
  messages?: Message[]
  streaming?: boolean
}

/** Conversation fields the UI may change. The database stores the flags as
 *  0/1 integers, but callers work with booleans. */
export interface ConversationPatch {
  title?: string
  model_id?: string | null
  thinking?: boolean
  web_search?: boolean
  pinned?: boolean
  archived?: boolean
  project_id?: string | null
}

export interface Citation {
  id?: string
  kind: 'document' | 'web' | 'memory'
  title: string
  url?: string | null
  document_id?: string | null
  chunk_id?: string | null
  snippet?: string
  score?: number
}

export interface Attachment {
  id?: string
  document_id?: string | null
  filename: string
  mime?: string
  size_bytes?: number
}

export interface Metrics {
  tokens?: number
  prompt_tokens?: number
  tokens_per_second?: number
  elapsed_seconds?: number
  time_to_first_token?: number | null
  stopped?: boolean
  thinking_used?: boolean
}

export interface Message {
  id: string
  conversation_id: string
  role: Role
  content: string
  reasoning: string
  model_id: string | null
  status: MessageStatus
  error?: string | null
  metrics: Metrics
  created_at: string
  citations: Citation[]
  attachments: Attachment[]
  /** Client-side only: live tool activity for the in-flight turn. */
  tools?: ToolEvent[]
  recalled?: Memory[]
  learning?: 'running' | 'done' | null
  learned?: Memory[]
}

export interface ToolEvent {
  name: string
  status: 'running' | 'done' | 'blocked' | 'error'
  query?: string
  message?: string
  results?: { title: string; url: string; snippet: string }[]
}

export type MemoryCategory =
  | 'identity' | 'preference' | 'goal' | 'project' | 'relationship' | 'skill' | 'fact'

export interface Memory {
  id: string
  scope: 'global' | 'project'
  project_id: string | null
  project_name?: string | null
  content: string
  category: MemoryCategory
  source: 'auto' | 'manual'
  source_message_id: string | null
  confidence: number
  pinned: boolean
  active: boolean
  use_count: number
  last_used_at: string | null
  created_at: string
  updated_at: string
}

export interface MemoryStats {
  total: number
  active: number
  pinned: number
  by_category: Record<string, number>
}

export interface Doc {
  id: string
  project_id: string | null
  project_name?: string | null
  title: string
  filename: string
  mime: string
  size_bytes: number
  sha256: string
  rel_path: string
  status: 'pending' | 'indexing' | 'ready' | 'empty' | 'failed'
  error: string | null
  char_count: number
  chunk_count: number
  created_at: string
  chunks?: { id: string; ordinal: number; page: number | null; content: string }[]
}

export interface Profile {
  name: string
  role: string
  about: string
  goals: string
  preferences: string
  tone: string
  response_length: string
  custom_instructions: string
  enabled: boolean
}

export interface Settings {
  profile: Profile
  generation: {
    temperature: number; top_p: number; max_tokens: number
    context_messages: number; default_model_id: string | null; default_thinking: boolean
  }
  memory: { enabled: boolean; auto_extract: boolean; recall_limit: number; min_confidence: number }
  rag: { enabled: boolean; top_k: number; chunk_size: number; chunk_overlap: number; min_score: number }
  tools: {
    web_search: { enabled: boolean; provider: string; max_results: number; require_approval: boolean }
  }
  privacy: { telemetry: boolean; allow_network: boolean; redact_backups: boolean }
  appearance: { theme: 'system' | 'light' | 'dark'; accent: string; font_scale: number; reduce_motion: boolean }
  _meta: {
    data_dir: string
    schema_version: number
    backup_format_version: number
    credentials: Record<string, boolean>
    keychain_available: boolean
    stats: Record<string, number>
  }
}

export interface BackupEntry {
  name: string
  path: string
  size_bytes: number
  created_at: string
  manifest: {
    format_version: number
    schema_version: number
    created_at: string
    counts: Record<string, number>
    document_files: number
    excludes: string[]
  } | null
}

export type StreamEvent =
  | { type: 'user_message'; message: Message }
  | { type: 'start'; message_id: string; model_id: string }
  | { type: 'memory_recall'; memories: Memory[] }
  | { type: 'documents'; documents: { chunk_id: string; document_id: string; title: string; page: number | null; score: number }[] }
  | { type: 'tool'; name: string; status: 'running' | 'done' | 'blocked' | 'error'; query?: string; message?: string; results?: { title: string; url: string; snippet: string }[] }
  | { type: 'reasoning'; delta: string }
  | { type: 'content'; delta: string }
  | { type: 'done'; message_id: string; status: MessageStatus; metrics: Metrics; citations: Citation[] }
  | { type: 'title'; title: string }
  | { type: 'memory_learning'; status: 'running' | 'done'; created?: Memory[] }
  | { type: 'error'; message: string; message_id?: string }
  | { type: 'end' }
