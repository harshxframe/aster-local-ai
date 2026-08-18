import { useStore, type View } from '../state/store'
import { AsterMark, Icon } from './Icon'

const ITEMS: { view: View; icon: string; label: string }[] = [
  { view: 'chats', icon: 'chat', label: 'Chats' },
  { view: 'projects', icon: 'projects', label: 'Projects' },
  { view: 'memory', icon: 'memory', label: 'Memory' },
  { view: 'documents', icon: 'docs', label: 'Documents' },
]

export function Rail() {
  const { view, setView, memories, documents } = useStore()
  const counts: Partial<Record<View, number>> = {
    memory: memories.filter((memory) => memory.active).length,
    documents: documents.length,
  }
  return (
    <nav className="rail" aria-label="Main">
      <div className="rail-mark"><AsterMark size={25} /></div>
      {ITEMS.map((item) => (
        <button key={item.view} className="rail-btn" aria-current={view === item.view}
          onClick={() => setView(item.view)} title={item.label} aria-label={item.label}>
          <Icon name={item.icon} size={18} />
          {!!counts[item.view] && counts[item.view]! > 0 && view !== item.view && (
            <span className="rail-badge">{counts[item.view]! > 99 ? '99+' : counts[item.view]}</span>
          )}
        </button>
      ))}
      <div className="rail-spacer" />
      <button className="rail-btn" aria-current={view === 'about'} onClick={() => setView('about')}
        title="About Me" aria-label="About Me"><Icon name="user" size={18} /></button>
      <button className="rail-btn" aria-current={view === 'settings'} onClick={() => setView('settings')}
        title="Settings" aria-label="Settings"><Icon name="settings" size={18} /></button>
    </nav>
  )
}
