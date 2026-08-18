import { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import type { Doc } from '../lib/types'
import { useStore } from '../state/store'
import { Icon } from '../components/Icon'
import { Empty, Modal } from '../components/ui'

const formatBytes = (bytes: number) =>
  bytes > 1e6 ? `${(bytes / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`

function DocumentInspector({ id, onClose }: { id: string; onClose: () => void }) {
  const [document, setDocument] = useState<Doc | null>(null)
  useEffect(() => { api.document(id).then(setDocument) }, [id])
  return (
    <Modal title={document?.title ?? 'Document'} width={720}
      subtitle={document ? `${document.chunk_count} indexed chunks · ${document.char_count.toLocaleString()} characters` : ''}
      onClose={onClose}>
      {!document && <div className="center" style={{ padding: 30 }}><span className="spinner" /></div>}
      {document?.error && (
        <div className="tool-card" data-state="error"><Icon name="warn" size={14} />{document.error}</div>
      )}
      <div className="stack gap-8">
        {document?.chunks?.map((chunk) => (
          <div key={chunk.id} className="card">
            <div className="card-head hstack gap-8" style={{ padding: '7px 12px' }}>
              <span className="badge">#{chunk.ordinal + 1}</span>
              {chunk.page != null && <span className="badge">page {chunk.page}</span>}
            </div>
            <div className="card-body fs-sm text-2" style={{ whiteSpace: 'pre-wrap', maxHeight: 190, overflow: 'auto' }}>
              {chunk.content}
            </div>
          </div>
        ))}
      </div>
    </Modal>
  )
}

export function DocumentsView() {
  const { documents, projects, refreshDocuments, toast } = useStore()
  const [query, setQuery] = useState('')
  const [projectFilter, setProjectFilter] = useState('all')
  const [uploading, setUploading] = useState(false)
  const [inspect, setInspect] = useState<string | null>(null)
  const [target, setTarget] = useState('')
  const [dragging, setDragging] = useState(false)
  const [testQuery, setTestQuery] = useState('')
  const [testResults, setTestResults] = useState<{ document_title: string; content: string; score: number }[] | null>(null)

  useEffect(() => { refreshDocuments() }, [refreshDocuments])

  const visible = useMemo(() => documents.filter((document) => {
    const matchesProject = projectFilter === 'all'
      || (projectFilter === 'none' ? !document.project_id : document.project_id === projectFilter)
    const needle = query.trim().toLowerCase()
    return matchesProject && (!needle || document.title.toLowerCase().includes(needle))
  }), [documents, query, projectFilter])

  const upload = async (files: FileList | File[]) => {
    setUploading(true)
    for (const file of Array.from(files)) {
      try {
        const document = await api.uploadDocument(file, target || null)
        if (document.status === 'failed') toast(`${file.name}: ${document.error}`, 'error')
        else toast(`Indexed ${file.name} — ${document.chunk_count} chunks`, 'success')
      } catch { toast(`Could not add ${file.name}`, 'error') }
    }
    setUploading(false)
    refreshDocuments()
  }

  return (
    <div className="page scroll">
      <div className="page-inner page-wide">
        <div className="page-head">
          <div className="flex-1">
            <div className="page-title">Documents</div>
            <div className="page-sub">
              Files you add become searchable knowledge. Indexing happens on this Mac; nothing is uploaded.
            </div>
          </div>
        </div>

        <div
          className="card" data-drag={dragging || undefined}
          style={{ borderStyle: dragging ? 'solid' : 'dashed', borderColor: dragging ? 'var(--accent)' : undefined }}
          onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault(); setDragging(false)
            if (event.dataTransfer.files.length) upload(event.dataTransfer.files)
          }}
        >
          <div className="card-body center stack gap-10" style={{ padding: 26 }}>
            <div className="empty-icon"><Icon name="upload" size={19} /></div>
            <div className="row-title">Drop files here</div>
            <div className="fs-sm text-3">PDF, Word, Markdown, CSV, HTML, code and plain text</div>
            <div className="hstack gap-8 wrap center">
              <select className="select" style={{ width: 210 }} value={target}
                onChange={(event) => setTarget(event.target.value)}>
                <option value="">No project (general)</option>
                {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
              </select>
              <label className="btn btn-primary" style={{ cursor: 'pointer' }}>
                {uploading ? <span className="spinner" /> : <Icon name="plus" size={14} />}Choose files
                <input type="file" multiple hidden onChange={(event) => {
                  if (event.target.files?.length) upload(event.target.files); event.target.value = ''
                }} />
              </label>
            </div>
          </div>
        </div>

        <div className="hstack gap-8 wrap mt-14">
          <div className="search-field" style={{ flex: 1, minWidth: 200, height: 34 }}>
            <Icon name="search" size={14} />
            <input value={query} placeholder="Search documents" onChange={(event) => setQuery(event.target.value)} />
          </div>
          <select className="select" style={{ width: 190 }} value={projectFilter}
            onChange={(event) => setProjectFilter(event.target.value)}>
            <option value="all">All documents</option>
            <option value="none">No project</option>
            {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
        </div>

        <div className="card mt-14">
          <div className="card-body tight">
            {!visible.length && (
              <Empty icon="docs" title="No documents yet"
                hint="Add a file above, or attach one directly in a chat." />
            )}
            {visible.map((document) => (
              <div key={document.id} className="row">
                <Icon name="file" size={15} />
                <div className="row-main">
                  <button className="row-title truncate" style={{ textAlign: 'left' }}
                    onClick={() => setInspect(document.id)}>{document.title}</button>
                  <div className="row-sub">
                    {document.project_name ?? 'No project'} · {document.chunk_count} chunks ·{' '}
                    {formatBytes(document.size_bytes)}
                    {document.error ? ` · ${document.error}` : ''}
                  </div>
                </div>
                <span className="badge" data-tone={
                  document.status === 'ready' ? 'green' : document.status === 'failed' ? 'red' : 'amber'}>
                  {document.status}
                </span>
                <button className="icon-btn" title="Re-index" onClick={async () => {
                  await api.reindexDocument(document.id); refreshDocuments(); toast('Re-indexed', 'success')
                }}><Icon name="refresh" size={14} /></button>
                <a className="icon-btn" title="Open original" href={`/v1/documents/${document.id}/file`}
                  target="_blank" rel="noreferrer"><Icon name="external" size={14} /></a>
                <button className="icon-btn danger" title="Delete" onClick={async () => {
                  await api.deleteDocument(document.id); refreshDocuments()
                }}><Icon name="trash" size={14} /></button>
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-head">
            <div className="card-title">Test retrieval</div>
            <div className="card-sub">See exactly what Aster would find for a question.</div>
          </div>
          <div className="card-body">
            <div className="hstack gap-8">
              <input className="input" value={testQuery} placeholder="e.g. what did the report say about costs?"
                onChange={(event) => setTestQuery(event.target.value)}
                onKeyDown={async (event) => {
                  if (event.key === 'Enter' && testQuery.trim()) {
                    const projectId = projectFilter !== 'all' && projectFilter !== 'none' ? projectFilter : undefined
                    setTestResults((await api.ragSearch(testQuery, projectId)).results)
                  }
                }} />
              <button className="btn" onClick={async () => {
                if (!testQuery.trim()) return
                const projectId = projectFilter !== 'all' && projectFilter !== 'none' ? projectFilter : undefined
                setTestResults((await api.ragSearch(testQuery, projectId)).results)
              }}>Search</button>
            </div>
            {testResults && (
              <div className="stack gap-8 mt-14">
                {!testResults.length && <div className="fs-sm text-3">No matches in the selected scope.</div>}
                {testResults.map((result, index) => (
                  <div key={index} className="card">
                    <div className="card-head hstack gap-8" style={{ padding: '7px 12px' }}>
                      <span className="source-index">{index + 1}</span>
                      <span className="fs-sm">{result.document_title}</span>
                    </div>
                    <div className="card-body fs-sm text-2" style={{ whiteSpace: 'pre-wrap', maxHeight: 130, overflow: 'auto' }}>
                      {result.content}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {inspect && <DocumentInspector id={inspect} onClose={() => setInspect(null)} />}
    </div>
  )
}
