import { useMemo, useState } from 'react'
import { api } from '../lib/api'
import type { Conversation } from '../lib/types'
import { useStore } from '../state/store'
import { Icon } from './Icon'
import { ConfirmDialog } from './ui'

function bucketOf(iso: string): string {
  const then = new Date(iso).getTime()
  const days = (Date.now() - then) / 86_400_000
  if (days < 1) return 'Today'
  if (days < 2) return 'Yesterday'
  if (days < 7) return 'Previous 7 days'
  if (days < 30) return 'Previous 30 days'
  return 'Older'
}
const ORDER = ['Pinned', 'Today', 'Yesterday', 'Previous 7 days', 'Previous 30 days', 'Older']

export function Sidebar() {
  const {
    view, conversations, projects, activeConversationId, activeProjectId,
    openConversation, openProject, newChat, refreshConversations, refreshProjects, setView,
  } = useStore()
  const [query, setQuery] = useState('')
  const [pendingDelete, setPendingDelete] = useState<Conversation | null>(null)

  const scoped = useMemo(() => {
    const base = view === 'projects' && activeProjectId
      ? conversations.filter((item) => item.project_id === activeProjectId)
      : conversations
    const needle = query.trim().toLowerCase()
    return needle
      ? base.filter((item) =>
          item.title.toLowerCase().includes(needle) ||
          (item.preview ?? '').toLowerCase().includes(needle))
      : base
  }, [conversations, query, view, activeProjectId])

  const groups = useMemo(() => {
    const map = new Map<string, Conversation[]>()
    for (const conversation of scoped) {
      const key = conversation.pinned ? 'Pinned' : bucketOf(conversation.updated_at)
      map.set(key, [...(map.get(key) ?? []), conversation])
    }
    return ORDER.filter((key) => map.has(key)).map((key) => [key, map.get(key)!] as const)
  }, [scoped])

  const activeProject = projects.find((item) => item.id === activeProjectId)
  const inProjectMode = view === 'projects' && !!activeProject

  return (
    <aside className="sidebar">
      <div className="sidebar-head">
        <div className="sidebar-title">
          <span className="truncate">
            {inProjectMode ? activeProject!.name : view === 'projects' ? 'Projects' : 'Chats'}
          </span>
          <button className="icon-btn" title="New chat"
            onClick={() => newChat(inProjectMode ? activeProject!.id : null)}>
            <Icon name="plus" size={16} />
          </button>
        </div>
        {inProjectMode && (
          <button className="btn btn-sm btn-ghost" style={{ justifyContent: 'flex-start' }}
            onClick={() => openProject(null)}>
            <Icon name="chevron" size={13} style={{ transform: 'rotate(90deg)' }} />All projects
          </button>
        )}
        <div className="search-field">
          <Icon name="search" size={14} />
          <input value={query} onChange={(event) => setQuery(event.target.value)}
            placeholder={inProjectMode ? 'Search this project' : 'Search chats'} />
          {query && <button className="icon-btn" style={{ width: 20, height: 20 }}
            onClick={() => setQuery('')} aria-label="Clear"><Icon name="close" size={12} /></button>}
        </div>
      </div>

      <div className="sidebar-body scroll">
        {view === 'projects' && !activeProject ? (
          <>
            {projects.length === 0 && (
              <div className="fs-sm text-3" style={{ padding: '14px 9px' }}>
                No projects yet. Create one to give Aster a dedicated workspace.
              </div>
            )}
            {projects.map((project) => (
              <button key={project.id} className="list-item" aria-current={false}
                onClick={() => { openProject(project.id); setView('projects') }}>
                <span style={{ marginTop: 2, color: 'var(--text-3)' }}><Icon name="folder" size={15} /></span>
                <span className="list-item-main">
                  <span className="list-item-title">{project.name}</span>
                  <span className="list-item-sub">
                    {project.conversation_count ?? 0} chats · {project.document_count ?? 0} docs
                  </span>
                </span>
              </button>
            ))}
          </>
        ) : (
          <>
            {groups.length === 0 && (
              <div className="fs-sm text-3" style={{ padding: '14px 9px' }}>
                {query ? 'No chats match that search.' : 'No chats yet.'}
              </div>
            )}
            {groups.map(([label, items]) => (
              <div key={label}>
                <div className="group-label">{label}</div>
                {items.map((conversation) => (
                  <div key={conversation.id} className="list-item"
                    aria-current={conversation.id === activeConversationId}
                    onClick={() => { openConversation(conversation.id) }}
                    role="button" tabIndex={0}
                    onKeyDown={(event) => event.key === 'Enter' && openConversation(conversation.id)}>
                    <span className="list-item-main">
                      <span className="list-item-title">{conversation.title}</span>
                      <span className="list-item-sub">
                        {conversation.project_name ? `${conversation.project_name} · ` : ''}
                        {conversation.message_count ?? 0} messages
                      </span>
                    </span>
                    <span className="list-item-actions">
                      <button className="icon-btn" title={conversation.pinned ? 'Unpin' : 'Pin'}
                        onClick={async (event) => {
                          event.stopPropagation()
                          await api.updateConversation(conversation.id, { pinned: !conversation.pinned })
                          refreshConversations()
                        }}>
                        <Icon name="pin" size={13} />
                      </button>
                      <button className="icon-btn danger" title="Delete"
                        onClick={(event) => { event.stopPropagation(); setPendingDelete(conversation) }}>
                        <Icon name="trash" size={13} />
                      </button>
                    </span>
                  </div>
                ))}
              </div>
            ))}
          </>
        )}
      </div>

      {view === 'projects' && !activeProject && (
        <div className="sidebar-foot">
          <button className="btn btn-block btn-sm" onClick={async () => {
            const project = await api.createProject({ name: 'New project' })
            await refreshProjects()
            openProject(project.id)
          }}>
            <Icon name="plus" size={13} />New project
          </button>
        </div>
      )}

      {pendingDelete && (
        <ConfirmDialog
          title="Delete this chat?"
          message={<>“{pendingDelete.title}” and its messages will be permanently removed from this Mac.</>}
          onClose={() => setPendingDelete(null)}
          onConfirm={async () => {
            await api.deleteConversation(pendingDelete.id)
            if (activeConversationId === pendingDelete.id) openConversation(null)
            refreshConversations()
          }}
        />
      )}
    </aside>
  )
}
