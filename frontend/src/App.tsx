import { useEffect, useState } from 'react'
import { AsterMark, Icon } from './components/Icon'
import { CommandPalette } from './components/CommandPalette'
import { Rail } from './components/Rail'
import { Sidebar } from './components/Sidebar'
import { Toasts } from './components/Toasts'
import { useStore } from './state/store'
import { AboutView } from './views/AboutView'
import { ChatView } from './views/ChatView'
import { DocumentsView } from './views/DocumentsView'
import { MemoryView } from './views/MemoryView'
import { ProjectsView } from './views/ProjectsView'
import { SettingsView } from './views/SettingsView'

function Booting({ error }: { error: string | null }) {
  return (
    <div className="center" style={{ height: '100vh', background: 'var(--bg)' }}>
      <div className="stack center gap-14" style={{ textAlign: 'center', padding: 24 }}>
        <div style={{ color: 'var(--accent)' }}><AsterMark size={40} /></div>
        <div className="page-title" style={{ fontSize: 'var(--fs-xl)' }}>Aster</div>
        {error ? (
          <>
            <div className="fs-sm" style={{ color: 'var(--amber)', maxWidth: 380 }}>{error}</div>
            <div className="fs-xs text-3">Retrying…</div>
          </>
        ) : (
          <div className="hstack gap-8 text-3 fs-sm"><span className="spinner" />Starting the local engine…</div>
        )}
      </div>
    </div>
  )
}

export function App() {
  const { ready, bootError, view, newChat, setView, activeProjectId } = useStore()
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [sidebarHidden, setSidebarHidden] = useState(false)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const meta = event.metaKey || event.ctrlKey
      if (meta && event.key.toLowerCase() === 'k') { event.preventDefault(); setPaletteOpen(true) }
      if (meta && event.key.toLowerCase() === 'n') { event.preventDefault(); newChat(activeProjectId) }
      if (meta && event.key === ',') { event.preventDefault(); setView('settings') }
      if (meta && event.key === '\\') { event.preventDefault(); setSidebarHidden((value) => !value) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [newChat, setView, activeProjectId])

  if (!ready) return <Booting error={bootError} />

  const showSidebar = (view === 'chats' || view === 'projects') && !sidebarHidden

  return (
    <>
      <div className="titlebar-drag" />
      <div className="app" data-sidebar={showSidebar ? 'shown' : 'hidden'}>
        <Rail />
        {showSidebar ? <Sidebar /> : <div />}
        {view === 'chats' && <ChatView />}
        {view === 'projects' && (activeProjectId ? <ProjectsView /> : <ProjectsView />)}
        {view === 'memory' && <MemoryView />}
        {view === 'documents' && <DocumentsView />}
        {view === 'about' && <AboutView />}
        {view === 'settings' && <SettingsView />}
      </div>

      {(view === 'chats' || view === 'projects') && (
        <button className="icon-btn" title="Toggle sidebar (⌘\)"
          onClick={() => setSidebarHidden((value) => !value)}
          style={{ position: 'fixed', top: 11, left: 'calc(var(--rail-w) + 8px)', zIndex: 210 }}>
          <Icon name="sidebar" size={15} />
        </button>
      )}

      {paletteOpen && <CommandPalette onClose={() => setPaletteOpen(false)} />}
      <Toasts />
    </>
  )
}
