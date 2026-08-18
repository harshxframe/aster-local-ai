/**
 * Active generations, owned outside React.
 *
 * A turn must not be tied to a mounted component: the user switches to Memory
 * or Settings mid-reply, that view unmounts the chat, and the generation has to
 * keep going and still be there when they come back. So the SSE loop lives
 * here, in a module-level registry, and components merely subscribe.
 */
import { api, ApiError, streamChat } from './api'
import type { Citation, Memory, Message, Metrics, ToolEvent } from './types'

export type TurnStatus = 'starting' | 'streaming' | 'reattached' | 'stopping' | 'done' | 'error'

export interface LiveTurn {
  conversationId: string
  messageId: string | null
  modelId: string | null
  userMessage: Message | null
  content: string
  reasoning: string
  status: TurnStatus
  tools: ToolEvent[]
  recalled: Memory[]
  citations: Citation[]
  metrics: Metrics
  learning: 'running' | 'done' | null
  learned: Memory[]
  error: string | null
  startedAt: number
}

interface Hooks {
  onConversationsChanged?: () => void
  onMemoriesChanged?: () => void
  onTitle?: (conversationId: string, title: string) => void
  onToast?: (message: string, tone: 'info' | 'success' | 'error') => void
}

type Listener = () => void

const turns = new Map<string, LiveTurn>()
const controllers = new Map<string, AbortController>()
const listeners = new Map<string, Set<Listener>>()
const globalListeners = new Set<Listener>()
let hooks: Hooks = {}

export function configureStreams(next: Hooks): void {
  hooks = next
}

function emit(conversationId: string): void {
  listeners.get(conversationId)?.forEach((listener) => listener())
  globalListeners.forEach((listener) => listener())
}

/** Replace the turn immutably so `getSnapshot` reference equality works. */
function patch(conversationId: string, changes: Partial<LiveTurn>): void {
  const current = turns.get(conversationId)
  if (!current) return
  turns.set(conversationId, { ...current, ...changes })
  emit(conversationId)
}

export function subscribe(conversationId: string | null, listener: Listener): () => void {
  if (!conversationId) {
    globalListeners.add(listener)
    return () => globalListeners.delete(listener)
  }
  const set = listeners.get(conversationId) ?? new Set<Listener>()
  set.add(listener)
  listeners.set(conversationId, set)
  return () => {
    set.delete(listener)
    if (!set.size) listeners.delete(conversationId)
  }
}

export function getTurn(conversationId: string | null): LiveTurn | undefined {
  return conversationId ? turns.get(conversationId) : undefined
}

export function isActive(conversationId: string): boolean {
  const status = turns.get(conversationId)?.status
  return status === 'starting' || status === 'streaming' || status === 'reattached' || status === 'stopping'
}

/** Drop a finished turn once the caller has reloaded the persisted messages. */
export function clearTurn(conversationId: string): void {
  const turn = turns.get(conversationId)
  if (!turn || isActive(conversationId)) return
  turns.delete(conversationId)
  emit(conversationId)
}

function blank(conversationId: string): LiveTurn {
  return {
    conversationId, messageId: null, modelId: null, userMessage: null,
    content: '', reasoning: '', status: 'starting', tools: [], recalled: [],
    citations: [], metrics: {}, learning: null, learned: [], error: null,
    startedAt: Date.now(),
  }
}

export async function startTurn(
  conversationId: string,
  body: { content: string; thinking?: boolean; web_search?: boolean; attachments?: unknown[]; regenerate_from?: string },
): Promise<void> {
  if (isActive(conversationId)) return

  const controller = new AbortController()
  controllers.set(conversationId, controller)
  turns.set(conversationId, blank(conversationId))
  emit(conversationId)

  try {
    for await (const event of streamChat(conversationId, body, controller.signal)) {
      const turn = turns.get(conversationId)
      if (!turn) break
      switch (event.type) {
        case 'user_message':
          patch(conversationId, { userMessage: event.message })
          break
        case 'start':
          patch(conversationId, { messageId: event.message_id, modelId: event.model_id, status: 'streaming' })
          break
        case 'memory_recall':
          patch(conversationId, { recalled: event.memories })
          break
        case 'documents':
          patch(conversationId, {
            citations: [...turn.citations, ...event.documents.map((doc) => ({
              kind: 'document' as const, title: doc.title, document_id: doc.document_id,
              chunk_id: doc.chunk_id, score: doc.score,
            }))],
          })
          break
        case 'tool': {
          const tools = turn.tools.slice()
          const index = tools.findIndex((tool) => tool.name === event.name)
          const entry: ToolEvent = {
            name: event.name, status: event.status, query: event.query,
            message: event.message, results: event.results,
          }
          if (index >= 0) tools[index] = entry
          else tools.push(entry)
          patch(conversationId, { tools })
          break
        }
        case 'reasoning':
          patch(conversationId, { reasoning: turn.reasoning + event.delta })
          break
        case 'content':
          patch(conversationId, { content: turn.content + event.delta })
          break
        case 'done':
          patch(conversationId, {
            metrics: event.metrics,
            citations: event.citations.length ? event.citations : turn.citations,
          })
          break
        case 'title':
          hooks.onTitle?.(conversationId, event.title)
          hooks.onConversationsChanged?.()
          break
        case 'memory_learning':
          patch(conversationId, { learning: event.status, learned: event.created ?? turn.learned })
          if (event.status === 'done' && event.created?.length) hooks.onMemoriesChanged?.()
          break
        case 'error':
          patch(conversationId, { status: 'error', error: event.message })
          hooks.onToast?.(event.message, 'error')
          break
        case 'end':
          break
      }
    }
    if (turns.get(conversationId)?.status !== 'error') {
      patch(conversationId, { status: 'done' })
    }
  } catch (error) {
    if ((error as Error)?.name === 'AbortError') {
      // stopTurn keeps the turn active until the engine has released the
      // conversation. Do not reopen the composer while that is still true.
      if (turns.get(conversationId)?.status !== 'stopping') {
        patch(conversationId, { status: 'done' })
      }
    } else if (error instanceof ApiError && error.status === 409) {
      // A reply is already in flight (a reload, or a second window). Rather
      // than surfacing a dead end, reconnect to the one that is running.
      turns.delete(conversationId)
      hooks.onToast?.('Aster is already replying here — reconnecting to it.', 'info')
      void reattach(conversationId)
      return
    } else {
      const message = error instanceof ApiError ? error.message : String(error)
      patch(conversationId, { status: 'error', error: message })
      hooks.onToast?.(message, 'error')
    }
  } finally {
    controllers.delete(conversationId)
    hooks.onConversationsChanged?.()
    emit(conversationId)
  }
}

/**
 * Re-join a generation this browser session is not streaming — after a reload,
 * or after a 409. The engine keeps going regardless, so poll until it lands.
 */
export async function reattach(conversationId: string): Promise<void> {
  if (isActive(conversationId)) return
  turns.set(conversationId, { ...blank(conversationId), status: 'reattached' })
  emit(conversationId)

  /** Adopt the in-flight row so it renders as one message, not two. */
  const adopt = (conversation: Awaited<ReturnType<typeof api.conversation>>): boolean => {
    const pending = [...(conversation.messages ?? [])].reverse()
      .find((message) => message.role === 'assistant' && message.status === 'streaming')
    if (!pending) return false
    patch(conversationId, {
      messageId: pending.id,
      modelId: pending.model_id,
      content: pending.content,
      reasoning: pending.reasoning,
    })
    return true
  }

  const deadline = Date.now() + 15 * 60 * 1000
  while (Date.now() < deadline) {
    if (!turns.has(conversationId)) return
    try {
      const conversation = await api.conversation(conversationId)
      adopt(conversation)
      if (!conversation.streaming) {
        patch(conversationId, { status: 'done' })
        hooks.onConversationsChanged?.()
        hooks.onMemoriesChanged?.()
        return
      }
    } catch {
      // Engine restarting or momentarily unreachable; keep waiting.
    }
    await new Promise((resolve) => window.setTimeout(resolve, 900))
  }
  patch(conversationId, { status: 'done' })
}

export async function stopTurn(conversationId: string): Promise<void> {
  if (!isActive(conversationId)) return
  patch(conversationId, { status: 'stopping' })
  controllers.get(conversationId)?.abort()
  controllers.delete(conversationId)
  try {
    await api.stop(conversationId)
  } catch {
    // Already finished on the engine side.
  }

  // Stopping the model is cooperative: it may need a moment to finish its
  // current token and release the conversation lock. Starting another turn
  // before then produces a 409 and reconnects the UI to the old reply.
  while (turns.get(conversationId)?.status === 'stopping') {
    try {
      if (!(await api.conversation(conversationId)).streaming) break
    } catch {
      // If the engine is briefly unavailable, keep the composer safely locked.
    }
    await new Promise((resolve) => window.setTimeout(resolve, 150))
  }
  patch(conversationId, { status: 'done' })
  hooks.onConversationsChanged?.()
}

/** Render a live turn as a Message so the thread can display it uniformly. */
export function turnToMessage(turn: LiveTurn): Message | null {
  if (!turn.messageId && turn.status !== 'reattached') return null
  return {
    id: turn.messageId ?? `live-${turn.conversationId}`,
    conversation_id: turn.conversationId,
    role: 'assistant',
    content: turn.content,
    reasoning: turn.reasoning,
    model_id: turn.modelId,
    status: turn.status === 'error' ? 'error' : turn.status === 'done' ? 'complete' : 'streaming',
    error: turn.error,
    metrics: turn.metrics,
    created_at: new Date(turn.startedAt).toISOString(),
    citations: turn.citations,
    attachments: [],
    tools: turn.tools,
    recalled: turn.recalled,
    learning: turn.learning,
    learned: turn.learned,
  }
}
