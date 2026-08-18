import { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import type { Memory, MemoryCategory, MemoryStats } from '../lib/types'
import { useStore } from '../state/store'
import { Icon } from '../components/Icon'
import { ConfirmDialog, Empty, Modal, Stat, Switch } from '../components/ui'

const CATEGORIES: MemoryCategory[] = [
  'identity', 'preference', 'goal', 'project', 'relationship', 'skill', 'fact',
]

function MemoryEditor({ memory, onClose, onSaved }: {
  memory: Partial<Memory> | null; onClose: () => void; onSaved: () => void
}) {
  const { projects } = useStore()
  const [content, setContent] = useState(memory?.content ?? '')
  const [category, setCategory] = useState<MemoryCategory>((memory?.category as MemoryCategory) ?? 'fact')
  const [scope, setScope] = useState(memory?.scope ?? 'global')
  const [projectId, setProjectId] = useState(memory?.project_id ?? '')
  const [pinned, setPinned] = useState(!!memory?.pinned)
  const [busy, setBusy] = useState(false)
  const editing = !!memory?.id

  const save = async () => {
    if (!content.trim()) return
    setBusy(true)
    try {
      const body = {
        content: content.trim(), category, scope,
        project_id: scope === 'project' ? projectId || null : null,
        pinned,
      }
      if (editing) await api.updateMemory(memory!.id!, body)
      else await api.createMemory(body)
      onSaved(); onClose()
    } finally { setBusy(false) }
  }

  return (
    <Modal title={editing ? 'Edit memory' : 'Add a memory'}
      subtitle="Written in Aster's own words, stored locally, used to personalise replies."
      onClose={onClose}
      footer={<>
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn btn-primary" onClick={save} disabled={busy || !content.trim()}>
          {busy ? 'Saving…' : editing ? 'Save' : 'Add memory'}
        </button>
      </>}>
      <div className="field">
        <label className="label">Memory</label>
        <textarea className="textarea" value={content} autoFocus rows={3}
          placeholder="e.g. Prefers concise answers with concrete examples"
          onChange={(event) => setContent(event.target.value)} />
        <span className="hint">Write it as a standalone statement — it will be read without context.</span>
      </div>
      <div className="field">
        <label className="label">Category</label>
        <select className="select" value={category}
          onChange={(event) => setCategory(event.target.value as MemoryCategory)}>
          {CATEGORIES.map((item) => <option key={item} value={item}>{item}</option>)}
        </select>
      </div>
      <div className="field">
        <label className="label">Applies to</label>
        <select className="select" value={scope} onChange={(event) => setScope(event.target.value as 'global' | 'project')}>
          <option value="global">Everywhere</option>
          <option value="project">One project</option>
        </select>
      </div>
      {scope === 'project' && (
        <div className="field">
          <label className="label">Project</label>
          <select className="select" value={projectId ?? ''} onChange={(event) => setProjectId(event.target.value)}>
            <option value="">Select a project…</option>
            {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
        </div>
      )}
      <div className="field">
        <div className="hstack gap-10">
          <Switch checked={pinned} onChange={setPinned} label="Always include" />
          <div>
            <div className="label">Always include</div>
            <div className="hint">Pinned memories are sent with every message.</div>
          </div>
        </div>
      </div>
    </Modal>
  )
}

export function MemoryView() {
  const { settings, saveSettings, projects, refreshMemories, toast } = useStore()
  const [memories, setMemories] = useState<Memory[]>([])
  const [stats, setStats] = useState<MemoryStats | null>(null)
  const [query, setQuery] = useState('')
  const [scope, setScope] = useState('all')
  const [category, setCategory] = useState('all')
  const [editing, setEditing] = useState<Partial<Memory> | null>(null)
  const [confirmClear, setConfirmClear] = useState(false)
  const [loading, setLoading] = useState(true)

  const load = async (searchTerm = query, scopeValue = scope) => {
    setLoading(true)
    try {
      const data = await api.memories({ q: searchTerm, scope: scopeValue === 'all' ? undefined : scopeValue })
      setMemories(data.memories); setStats(data.stats)
    } finally { setLoading(false) }
  }
  useEffect(() => {
    const timer = window.setTimeout(() => load(), query ? 220 : 0)
    return () => window.clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, scope])

  const visible = useMemo(
    () => category === 'all' ? memories : memories.filter((memory) => memory.category === category),
    [memories, category])

  const memorySettings = settings?.memory

  return (
    <div className="page scroll">
      <div className="page-inner page-wide">
        <div className="page-head">
          <div className="flex-1">
            <div className="page-title">Memory</div>
            <div className="page-sub">
              What Aster remembers about you. Everything here is stored on this Mac and you can change it at any time.
            </div>
          </div>
          <button className="btn btn-primary" onClick={() => setEditing({})}>
            <Icon name="plus" size={14} />Add memory
          </button>
        </div>

        <div className="card">
          <div className="card-body hstack gap-20 wrap">
            <Stat value={stats?.active ?? 0} label="Active" />
            <Stat value={stats?.pinned ?? 0} label="Pinned" />
            <Stat value={Object.keys(stats?.by_category ?? {}).length} label="Categories" />
            <div className="flex-1" />
            <div className="hstack gap-10">
              <Switch checked={!!memorySettings?.enabled} label="Memory enabled"
                onChange={(value) => saveSettings('memory', { enabled: value })} />
              <div>
                <div className="row-title">Use memory</div>
                <div className="row-sub">Recall relevant memories while answering</div>
              </div>
            </div>
            <div className="hstack gap-10">
              <Switch checked={!!memorySettings?.auto_extract} disabled={!memorySettings?.enabled}
                label="Learn automatically"
                onChange={(value) => saveSettings('memory', { auto_extract: value })} />
              <div>
                <div className="row-title">Learn automatically</div>
                <div className="row-sub">Extract new memories after each reply</div>
              </div>
            </div>
          </div>
        </div>

        <div className="hstack gap-8 wrap mt-14">
          <div className="search-field" style={{ flex: 1, minWidth: 220, height: 34 }}>
            <Icon name="search" size={14} />
            <input value={query} placeholder="Search memories"
              onChange={(event) => setQuery(event.target.value)} />
          </div>
          <select className="select" style={{ width: 160 }} value={scope}
            onChange={(event) => setScope(event.target.value)}>
            <option value="all">All scopes</option>
            <option value="global">Everywhere</option>
            {projects.map((project) => <option key={project.id} value="project">{project.name}</option>)}
          </select>
          <select className="select" style={{ width: 160 }} value={category}
            onChange={(event) => setCategory(event.target.value)}>
            <option value="all">All categories</option>
            {CATEGORIES.map((item) => (
              <option key={item} value={item}>
                {item}{stats?.by_category?.[item] ? ` (${stats.by_category[item]})` : ''}
              </option>
            ))}
          </select>
        </div>

        <div className="card mt-14">
          <div className="card-body tight">
            {loading && !visible.length && <div className="empty"><span className="spinner" /></div>}
            {!loading && !visible.length && (
              <Empty icon="memory" title={query ? 'No matching memories' : 'Nothing remembered yet'}
                hint={query
                  ? 'Try a different search term.'
                  : 'As you chat, Aster will note durable facts about you here. You can also add them by hand.'} />
            )}
            {visible.map((memory) => (
              <div key={memory.id} className="row" style={{ opacity: memory.active ? 1 : 0.5 }}>
                <div className="row-main">
                  <div className="row-title">{memory.content}</div>
                  <div className="row-sub hstack gap-8 wrap">
                    <span className="badge">{memory.category}</span>
                    {memory.scope === 'project' && (
                      <span className="badge" data-tone="accent">
                        {memory.project_name ?? 'project'}
                      </span>
                    )}
                    <span>{memory.source === 'auto' ? 'learned' : 'added by you'}</span>
                    {memory.use_count > 0 && <span>used {memory.use_count}×</span>}
                    <span>{new Date(memory.created_at).toLocaleDateString()}</span>
                  </div>
                </div>
                <button className="icon-btn" title={memory.pinned ? 'Unpin' : 'Always include'}
                  style={{ color: memory.pinned ? 'var(--accent)' : undefined }}
                  onClick={async () => {
                    await api.updateMemory(memory.id, { pinned: !memory.pinned }); load(); refreshMemories()
                  }}><Icon name="pin" size={14} /></button>
                <button className="icon-btn" title={memory.active ? 'Disable' : 'Enable'}
                  onClick={async () => {
                    await api.updateMemory(memory.id, { active: !memory.active }); load(); refreshMemories()
                  }}><Icon name={memory.active ? 'check' : 'close'} size={14} /></button>
                <button className="icon-btn" title="Edit" onClick={() => setEditing(memory)}>
                  <Icon name="edit" size={14} />
                </button>
                <button className="icon-btn danger" title="Forget" onClick={async () => {
                  await api.deleteMemory(memory.id); load(); refreshMemories()
                  toast('Memory forgotten', 'success')
                }}><Icon name="trash" size={14} /></button>
              </div>
            ))}
          </div>
        </div>

        {!!memories.length && (
          <div className="card">
            <div className="card-body hstack" style={{ justifyContent: 'space-between' }}>
              <div>
                <div className="row-title">Forget everything</div>
                <div className="row-sub">Deletes every memory. Your chats and documents are untouched.</div>
              </div>
              <button className="btn btn-danger" onClick={() => setConfirmClear(true)}>Forget all</button>
            </div>
          </div>
        )}
      </div>

      {editing && <MemoryEditor memory={editing} onClose={() => setEditing(null)}
        onSaved={() => { load(); refreshMemories() }} />}
      {confirmClear && (
        <ConfirmDialog title="Forget every memory?" confirmLabel="Forget all"
          message="Aster will no longer remember anything about you. This cannot be undone."
          onClose={() => setConfirmClear(false)}
          onConfirm={async () => {
            const { deleted } = await api.clearMemories('all')
            toast(`Forgot ${deleted} memories`, 'success'); load(); refreshMemories()
          }} />
      )}
    </div>
  )
}
