import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { Project } from '../lib/types'
import { useStore } from '../state/store'
import { Icon } from '../components/Icon'
import { ConfirmDialog, Empty, Stat } from '../components/ui'

const ACCENTS = ['aster', 'ocean', 'forest', 'ember', 'rose', 'gold']

function ProjectWorkspace({ projectId }: { projectId: string }) {
  const {
    refreshProjects, refreshDocuments, refreshMemories, refreshConversations,
    openConversation, openProject, newChat, toast,
  } = useStore()
  const [project, setProject] = useState<Project | null>(null)
  const [draft, setDraft] = useState({ name: '', description: '', instructions: '' })
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [uploading, setUploading] = useState(false)

  const load = useCallback(async () => {
    const data = await api.project(projectId)
    setProject(data)
    setDraft({ name: data.name, description: data.description, instructions: data.instructions })
    setDirty(false)
  }, [projectId])
  useEffect(() => { load() }, [load])

  if (!project) return <div className="page center"><span className="spinner" /></div>

  const save = async () => {
    setSaving(true)
    try {
      await api.updateProject(projectId, draft)
      await Promise.all([load(), refreshProjects()])
      toast('Project saved', 'success')
    } finally { setSaving(false) }
  }

  const upload = async (files: FileList) => {
    setUploading(true)
    for (const file of Array.from(files)) {
      try {
        const document = await api.uploadDocument(file, projectId)
        if (document.status === 'failed') toast(`${file.name}: ${document.error}`, 'error')
      } catch { toast(`Could not add ${file.name}`, 'error') }
    }
    setUploading(false)
    await Promise.all([load(), refreshDocuments()])
  }

  return (
    <div className="page scroll" data-accent={project.accent}>
      <div className="page-inner page-wide">
        <div className="page-head">
          <div style={{ flex: 1, minWidth: 0 }}>
            <input className="page-title" value={draft.name} style={{
              background: 'none', border: 0, outline: 'none', width: '100%', padding: 0, color: 'var(--text)',
            }} onChange={(event) => { setDraft({ ...draft, name: event.target.value }); setDirty(true) }} />
            <input className="page-sub" value={draft.description} placeholder="Add a short description…"
              style={{ background: 'none', border: 0, outline: 'none', width: '100%', padding: 0, marginTop: 4 }}
              onChange={(event) => { setDraft({ ...draft, description: event.target.value }); setDirty(true) }} />
          </div>
          <button className="btn btn-primary" onClick={() => newChat(projectId)}>
            <Icon name="plus" size={14} />New chat
          </button>
        </div>

        <div className="card">
          <div className="card-body hstack gap-20 wrap">
            <Stat value={project.conversations?.length ?? 0} label="Chats" />
            <Stat value={project.documents?.length ?? 0} label="Documents" />
            <Stat value={project.memories?.length ?? 0} label="Memories" />
            <Stat value={(project.documents ?? []).reduce((total, doc) => total + doc.chunk_count, 0)} label="Indexed chunks" />
            <div className="flex-1" />
            <div className="stack gap-6">
              <span className="stat-label">Accent</span>
              <div className="hstack gap-6">
                {ACCENTS.map((accent) => (
                  <button key={accent} aria-label={accent} onClick={async () => {
                    await api.updateProject(projectId, { accent }); load(); refreshProjects()
                  }} style={{
                    width: 19, height: 19, borderRadius: 99,
                    background: `hsl(${{ aster: 252, ocean: 205, forest: 152, ember: 18, rose: 336, gold: 42 }[accent]} 84% 66%)`,
                    outline: project.accent === accent ? '2px solid var(--text)' : 'none', outlineOffset: 2,
                  }} />
                ))}
              </div>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-head">
            <div className="card-title">Instructions</div>
            <div className="card-sub">
              Added to every chat in this project — how Aster should behave here.
            </div>
          </div>
          <div className="card-body">
            <textarea className="textarea" rows={5} value={draft.instructions}
              placeholder="e.g. You are helping me write my dissertation. Cite the project documents. Prefer formal academic prose."
              onChange={(event) => { setDraft({ ...draft, instructions: event.target.value }); setDirty(true) }} />
            {dirty && (
              <div className="hstack gap-8 mt-8">
                <button className="btn btn-primary btn-sm" onClick={save} disabled={saving}>
                  {saving ? 'Saving…' : 'Save changes'}
                </button>
                <button className="btn btn-sm" onClick={load}>Discard</button>
              </div>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-head hstack" style={{ justifyContent: 'space-between' }}>
            <div>
              <div className="card-title">Knowledge</div>
              <div className="card-sub">Documents here are searchable from every chat in this project.</div>
            </div>
            <label className="btn btn-sm" style={{ cursor: 'pointer' }}>
              {uploading ? <span className="spinner" /> : <Icon name="upload" size={13} />}Add files
              <input type="file" multiple hidden onChange={(event) => {
                if (event.target.files?.length) upload(event.target.files); event.target.value = ''
              }} />
            </label>
          </div>
          <div className="card-body tight">
            {!project.documents?.length && (
              <Empty icon="docs" title="No documents yet"
                hint="Drop in PDFs, Markdown, Word files or code and Aster will index them for this project." />
            )}
            {project.documents?.map((document) => (
              <div key={document.id} className="row">
                <Icon name="file" size={15} />
                <div className="row-main">
                  <div className="row-title truncate">{document.title}</div>
                  <div className="row-sub">
                    {document.chunk_count} chunks · {(document.size_bytes / 1024).toFixed(0)} KB
                    {document.error ? ` · ${document.error}` : ''}
                  </div>
                </div>
                <span className="badge" data-tone={
                  document.status === 'ready' ? 'green' : document.status === 'failed' ? 'red' : 'amber'}>
                  {document.status}
                </span>
                <button className="icon-btn danger" title="Remove" onClick={async () => {
                  await api.deleteDocument(document.id); load(); refreshDocuments()
                }}><Icon name="trash" size={13} /></button>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-head">
            <div className="card-title">Project memory</div>
            <div className="card-sub">What Aster has learned that applies only inside this project.</div>
          </div>
          <div className="card-body tight">
            {!project.memories?.length && (
              <div style={{ padding: '14px 17px' }} className="fs-sm text-3">
                Nothing learned here yet.
              </div>
            )}
            {project.memories?.map((memory) => (
              <div key={memory.id} className="row">
                <Icon name="memory" size={15} />
                <div className="row-main">
                  <div className="row-title">{memory.content}</div>
                  <div className="row-sub">{memory.category} · {memory.source}</div>
                </div>
                <button className="icon-btn danger" onClick={async () => {
                  await api.deleteMemory(memory.id); load(); refreshMemories()
                }}><Icon name="trash" size={13} /></button>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-head"><div className="card-title">Chats</div></div>
          <div className="card-body tight">
            {!project.conversations?.length && (
              <div style={{ padding: '14px 17px' }} className="fs-sm text-3">No chats in this project yet.</div>
            )}
            {project.conversations?.map((conversation) => (
              <button key={conversation.id} className="row" style={{ width: '100%', textAlign: 'left' }}
                onClick={() => { openConversation(conversation.id) }}>
                <Icon name="chat" size={15} />
                <div className="row-main">
                  <div className="row-title truncate">{conversation.title}</div>
                  <div className="row-sub">{conversation.message_count ?? 0} messages</div>
                </div>
                <Icon name="chevronRight" size={14} />
              </button>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-body hstack" style={{ justifyContent: 'space-between' }}>
            <div>
              <div className="row-title">Delete this project</div>
              <div className="row-sub">Removes its chats, documents and memories from this Mac.</div>
            </div>
            <button className="btn btn-danger" onClick={() => setConfirmDelete(true)}>
              <Icon name="trash" size={13} />Delete project
            </button>
          </div>
        </div>
      </div>

      {confirmDelete && (
        <ConfirmDialog title="Delete project?" confirmLabel="Delete everything"
          message={<>“{project.name}” and all of its chats, documents and memories will be permanently deleted.</>}
          onClose={() => setConfirmDelete(false)}
          onConfirm={async () => {
            await api.deleteProject(projectId)
            openProject(null)
            await Promise.all([refreshProjects(), refreshConversations(), refreshDocuments(), refreshMemories()])
          }} />
      )}
    </div>
  )
}

export function ProjectsView() {
  const { projects, activeProjectId, openProject, refreshProjects } = useStore()

  if (activeProjectId) return <ProjectWorkspace projectId={activeProjectId} />

  return (
    <div className="page scroll">
      <div className="page-inner page-wide">
        <div className="page-head">
          <div className="flex-1">
            <div className="page-title">Projects</div>
            <div className="page-sub">
              Dedicated workspaces. Each one keeps its own chats, documents, instructions and memory.
            </div>
          </div>
          <button className="btn btn-primary" onClick={async () => {
            const project = await api.createProject({ name: 'New project' })
            await refreshProjects()
            openProject(project.id)
          }}><Icon name="plus" size={14} />New project</button>
        </div>

        {projects.length === 0 ? (
          <Empty icon="projects" title="No projects yet"
            hint="Projects keep a body of work together — its documents, its tone, and what Aster remembers about it." />
        ) : (
          <div className="grid grid-2">
            {projects.map((project) => (
              <button key={project.id} className="tile" data-accent={project.accent}
                onClick={() => openProject(project.id)}>
                <div className="hstack gap-8" style={{ color: 'var(--accent)' }}>
                  <Icon name="folder" size={16} />
                  <span style={{ fontWeight: 600, color: 'var(--text)' }} className="truncate">{project.name}</span>
                </div>
                <div className="fs-sm text-2 mt-8" style={{ minHeight: 34 }}>
                  {project.description || 'No description yet.'}
                </div>
                <div className="hstack gap-10 fs-xs text-3 mt-8">
                  <span>{project.conversation_count ?? 0} chats</span>
                  <span>{project.document_count ?? 0} docs</span>
                  <span>{project.memory_count ?? 0} memories</span>
                </div>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
