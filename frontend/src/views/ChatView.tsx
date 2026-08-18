import {
  useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore,
} from 'react'
import { api, ApiError } from '../lib/api'
import {
  clearTurn, getTurn, isActive, reattach, startTurn, stopTurn, subscribe, turnToMessage,
} from '../lib/streams'
import type { Conversation, ConversationPatch, Message } from '../lib/types'
import { useStore } from '../state/store'
import { Composer, type PendingAttachment } from '../components/Composer'
import { Icon, AsterMark } from '../components/Icon'
import { MessageItem } from '../components/MessageItem'
import { Empty } from '../components/ui'

const STARTERS = [
  { icon: 'sparkle', title: 'Draft something', prompt: 'Help me draft a short, friendly email declining a meeting invitation.' },
  { icon: 'brain', title: 'Think it through', prompt: 'I need to choose between two job offers. Ask me the questions that matter, one at a time.' },
  { icon: 'docs', title: 'Work with a document', prompt: 'Summarise the key points of the document I attached and list any open questions.' },
  { icon: 'cpu', title: 'Explain code', prompt: 'Explain what a Python generator is, with a small example.' },
]

/** Subscribe to the module-level turn registry for one conversation. */
function useLiveTurn(conversationId: string | null) {
  const subscribeTo = useCallback(
    (listener: () => void) => subscribe(conversationId, listener),
    [conversationId],
  )
  return useSyncExternalStore(
    subscribeTo,
    () => getTurn(conversationId),
    () => undefined,
  )
}

export function ChatView() {
  const {
    activeConversationId, conversations, refreshConversations,
    runtime, models, settings, toast, newChat, projects,
  } = useStore()

  const [conversation, setConversation] = useState<Conversation | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [loading, setLoading] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)
  const stickRef = useRef(true)

  const live = useLiveTurn(activeConversationId)
  const streaming = !!activeConversationId && isActive(activeConversationId)

  const summary = conversations.find((item) => item.id === activeConversationId)
  const project = projects.find((item) => item.id === conversation?.project_id)
  const activeModel = models.find((model) => model.id === runtime?.model_id)
  const thinkingSupported = !!activeModel?.capabilities.thinking

  const load = useCallback(async (conversationId: string) => {
    const data = await api.conversation(conversationId)
    setConversation(data)
    setMessages(data.messages ?? [])
    return data
  }, [])

  // ---- open a conversation ---------------------------------------------
  useEffect(() => {
    if (!activeConversationId) { setConversation(null); setMessages([]); return }
    let cancelled = false
    setLoading(true)
    load(activeConversationId)
      .then((data) => {
        if (cancelled) return
        stickRef.current = true
        // The engine is mid-reply but this browser session is not streaming it
        // (page reload, or a turn started in another window). Rejoin it.
        if (data.streaming && !isActive(activeConversationId)) {
          void reattach(activeConversationId)
        }
      })
      .catch((error) => !cancelled && toast(error instanceof ApiError ? error.message : String(error), 'error'))
      .finally(() => !cancelled && setLoading(false))
    return () => { cancelled = true }
  }, [activeConversationId, load, toast])

  // ---- reconcile a finished turn with what was persisted -----------------
  useEffect(() => {
    if (!activeConversationId || !live) return
    if (live.status !== 'done' && live.status !== 'error') return
    let cancelled = false
    load(activeConversationId)
      .then(() => { if (!cancelled) clearTurn(activeConversationId) })
      .catch(() => { /* keep the live copy on screen if the reload fails */ })
    return () => { cancelled = true }
  }, [activeConversationId, live?.status, live, load])

  // ---- the thread --------------------------------------------------------
  const thread = useMemo(() => {
    const byId = new Map<string, Message>()
    for (const message of messages) byId.set(message.id, message)
    if (live) {
      if (live.userMessage) byId.set(live.userMessage.id, live.userMessage)
      const assistant = turnToMessage(live)
      // While a turn is live its in-memory copy is fresher than the database.
      if (assistant) byId.set(assistant.id, assistant)
    }
    return [...byId.values()]
  }, [messages, live])

  // ---- scrolling ---------------------------------------------------------
  const onScroll = () => {
    const node = scrollRef.current
    if (!node) return
    stickRef.current = node.scrollHeight - node.scrollTop - node.clientHeight < 120
  }
  useLayoutEffect(() => {
    if (stickRef.current && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [thread])

  // ---- actions -----------------------------------------------------------
  const send = (content: string, attachments: PendingAttachment[]) => {
    if (!activeConversationId || !conversation) return
    if (!runtime?.model_id) { toast('Load a model first.', 'error'); return }
    stickRef.current = true
    void startTurn(activeConversationId, {
      content,
      thinking: !!conversation.thinking,
      web_search: !!conversation.web_search,
      attachments: attachments.map((attachment) => ({
        document_id: attachment.document?.id, filename: attachment.filename,
        mime: attachment.document?.mime ?? '', size_bytes: attachment.document?.size_bytes ?? 0,
      })),
    })
  }

  const regenerate = (message: Message) => {
    if (!activeConversationId || !conversation) return
    const index = thread.findIndex((item) => item.id === message.id)
    const priorUser = [...thread.slice(0, index)].reverse().find((item) => item.role === 'user')
    if (!priorUser) return
    setMessages((current) => current.filter((item) => {
      const position = thread.findIndex((entry) => entry.id === item.id)
      return position < index
    }))
    void startTurn(activeConversationId, {
      content: priorUser.content,
      thinking: !!conversation.thinking,
      web_search: !!conversation.web_search,
      regenerate_from: message.id,
    })
  }

  const removeMessage = async (message: Message) => {
    await api.deleteMessage(message.id)
    setMessages((current) => current.filter((item) => item.id !== message.id))
  }

  const setFlag = async (patch: ConversationPatch) => {
    if (!conversation) return
    setConversation({
      ...conversation,
      ...(patch.thinking !== undefined ? { thinking: patch.thinking ? 1 : 0 } : {}),
      ...(patch.web_search !== undefined ? { web_search: patch.web_search ? 1 : 0 } : {}),
    })
    await api.updateConversation(conversation.id, patch)
    refreshConversations()
  }

  // ---- empty state -------------------------------------------------------
  if (!activeConversationId) {
    return (
      <div className="main">
        <div className="topbar"><div className="topbar-spacer" /></div>
        <div className="page scroll center">
          <div style={{ textAlign: 'center', maxWidth: 680, padding: 24 }}>
            <div style={{ color: 'var(--accent)', display: 'grid', placeItems: 'center', marginBottom: 14 }}>
              <AsterMark size={44} />
            </div>
            <div className="page-title">Aster</div>
            <div className="page-sub">
              Your personal AI, running entirely on this Mac.
              {runtime?.model_id ? '' : ' Choose a model to begin.'}
            </div>
            <div className="grid mt-20" style={{ textAlign: 'left', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))' }}>
              {STARTERS.map((starter) => (
                <button key={starter.title} className="tile" onClick={async () => {
                  const created = await newChat(null)
                  if (created) window.setTimeout(() => {
                    const field = document.querySelector<HTMLTextAreaElement>('.composer textarea')
                    if (field) {
                      field.value = starter.prompt
                      field.dispatchEvent(new Event('input', { bubbles: true }))
                      field.focus()
                    }
                  }, 90)
                }}>
                  <div className="hstack gap-8" style={{ color: 'var(--accent)' }}>
                    <Icon name={starter.icon} size={15} />
                    <span style={{ fontWeight: 580, color: 'var(--text)' }}>{starter.title}</span>
                  </div>
                  <div className="fs-sm text-2 mt-8">{starter.prompt}</div>
                </button>
              ))}
            </div>
            <button className="btn btn-primary mt-20" onClick={() => newChat(null)}>
              <Icon name="plus" size={14} />New chat
            </button>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="main">
      <div className="topbar">
        <div className="stack" style={{ minWidth: 0 }}>
          <div className="topbar-title">{conversation?.title ?? summary?.title ?? 'Chat'}</div>
          {project && (
            <div className="fs-xs text-3 hstack gap-4">
              <Icon name="folder" size={10} />{project.name}
            </div>
          )}
        </div>
        <div className="topbar-spacer" />
        {streaming && (
          <button className="chip" data-on onClick={() => stopTurn(activeConversationId)}>
            <span className="spinner" />
            {live?.status === 'stopping'
              ? 'Stopping…'
              : live?.status === 'reattached' ? 'Reconnected — replying' : 'Replying'}
            <Icon name="stop" size={11} />
          </button>
        )}
        {!!settings?.privacy && (
          <span className="badge" title="Everything in this conversation stays on this Mac">
            <Icon name="shield" size={11} />Local
          </span>
        )}
      </div>

      <div className="thread scroll" ref={scrollRef} onScroll={onScroll}>
        <div className="thread-inner">
          {loading && !thread.length && <div className="empty"><span className="spinner" /></div>}
          {!loading && !thread.length && (
            <Empty icon="chat" title="Say anything"
              hint={project
                ? `This chat can see ${project.name}’s documents, instructions and memories.`
                : 'Attach a document, switch on thinking, or just start typing.'} />
          )}
          {thread.map((message, index) => (
            <MessageItem
              key={message.id} message={message}
              streaming={streaming && index === thread.length - 1}
              onRegenerate={message.role === 'assistant' && !streaming ? () => regenerate(message) : undefined}
              onDelete={!streaming ? () => removeMessage(message) : undefined}
            />
          ))}
        </div>
      </div>

      <Composer
        projectId={conversation?.project_id ?? null}
        thinking={!!conversation?.thinking}
        webSearch={!!conversation?.web_search}
        onThinking={(value) => setFlag({ thinking: value })}
        onWebSearch={(value) => setFlag({ web_search: value })}
        onSend={send}
        onStop={() => stopTurn(activeConversationId)}
        streaming={streaming}
        thinkingSupported={thinkingSupported}
        disabled={!runtime?.model_id}
        placeholder={project ? `Ask about ${project.name}…` : 'Message Aster…'}
      />
    </div>
  )
}
