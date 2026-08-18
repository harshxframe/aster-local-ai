import { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import { useStore, type View } from '../state/store'
import { Icon } from './Icon'

interface Command { id: string; label: string; hint?: string; icon: string; run: () => void }

export function CommandPalette({ onClose }: { onClose: () => void }) {
  const { setView, newChat, projects, conversations, openConversation, openProject, models, loadModel } = useStore()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const [remote, setRemote] = useState<Command[]>([])

  const base = useMemo<Command[]>(() => {
    const views: { view: View; label: string; icon: string }[] = [
      { view: 'chats', label: 'Go to Chats', icon: 'chat' },
      { view: 'projects', label: 'Go to Projects', icon: 'projects' },
      { view: 'memory', label: 'Go to Memory', icon: 'memory' },
      { view: 'documents', label: 'Go to Documents', icon: 'docs' },
      { view: 'about', label: 'Go to About Me', icon: 'user' },
      { view: 'settings', label: 'Go to Settings', icon: 'settings' },
    ]
    return [
      { id: 'new-chat', label: 'New chat', hint: '⌘N', icon: 'plus', run: () => newChat(null) },
      ...views.map((item) => ({
        id: `view-${item.view}`, label: item.label, icon: item.icon,
        run: () => setView(item.view),
      })),
      ...models.map((model) => ({
        id: `model-${model.id}`, label: `Load model: ${model.short_name}`, icon: 'cpu',
        hint: model.quantization ?? undefined,
        run: () => loadModel(model.id),
      })),
      ...projects.map((project) => ({
        id: `project-${project.id}`, label: `Open project: ${project.name}`, icon: 'folder',
        run: () => { openProject(project.id); setView('projects') },
      })),
      ...conversations.slice(0, 12).map((conversation) => ({
        id: `chat-${conversation.id}`, label: conversation.title, icon: 'chat',
        hint: conversation.project_name ?? undefined,
        run: () => { openConversation(conversation.id); setView('chats') },
      })),
    ]
  }, [setView, newChat, projects, conversations, openConversation, openProject, models, loadModel])

  // Search chat history through the backend once the query is meaningful.
  useEffect(() => {
    const needle = query.trim()
    if (needle.length < 2) { setRemote([]); return }
    let cancelled = false
    const timer = window.setTimeout(async () => {
      try {
        const results = await api.search(needle)
        if (cancelled) return
        setRemote(results.messages.slice(0, 8).map((hit) => ({
          id: `msg-${hit.id}`,
          label: hit.snippet.replace(/<<|>>/g, ''),
          hint: hit.conversation_title,
          icon: 'search',
          run: () => { openConversation(hit.conversation_id); setView('chats') },
        })))
      } catch { /* search is best effort */ }
    }, 200)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [query, openConversation, setView])

  const items = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const filtered = needle
      ? base.filter((command) => command.label.toLowerCase().includes(needle))
      : base
    return [...filtered, ...remote].slice(0, 40)
  }, [base, remote, query])

  useEffect(() => setActive(0), [query])

  return (
    <div className="palette-overlay" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <div className="palette-input">
          <Icon name="search" size={17} />
          <input autoFocus value={query} placeholder="Search chats or run a command…"
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Escape') onClose()
              if (event.key === 'ArrowDown') { event.preventDefault(); setActive((index) => Math.min(index + 1, items.length - 1)) }
              if (event.key === 'ArrowUp') { event.preventDefault(); setActive((index) => Math.max(index - 1, 0)) }
              if (event.key === 'Enter') { items[active]?.run(); onClose() }
            }} />
          <kbd>esc</kbd>
        </div>
        <div className="palette-list scroll">
          {!items.length && <div className="fs-sm text-3" style={{ padding: 16 }}>No matches.</div>}
          {items.map((command, index) => (
            <button key={command.id} className="palette-item" data-active={index === active}
              onMouseEnter={() => setActive(index)}
              onClick={() => { command.run(); onClose() }}>
              <Icon name={command.icon} size={15} />
              <span className="truncate">{command.label}</span>
              {command.hint && <span className="palette-kbd truncate">{command.hint}</span>}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
