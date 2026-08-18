import { useEffect, useRef, useState } from 'react'
import { useStore } from '../state/store'
import { Icon } from './Icon'

const formatSize = (bytes: number) => `${(bytes / 1e9).toFixed(1)} GB`

export function ModelPicker({ placement = 'bottom' }: { placement?: 'top' | 'bottom' }) {
  const { models, runtime, loadModel, setView } = useStore()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDown = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])

  const active = models.find((model) => model.id === runtime?.model_id)
  const label = runtime?.loading ? 'Loading…' : active?.short_name ?? 'Choose a model'

  return (
    <div ref={ref} style={{ position: 'relative' }}>
      <button className="chip" data-on={!!active} onClick={() => setOpen(!open)}
        title={active?.name ?? 'No model loaded'}>
        {runtime?.loading ? <span className="spinner" /> : <Icon name="cpu" size={13} />}
        <span className="truncate" style={{ maxWidth: 190 }}>{label}</span>
        <Icon name="chevron" size={12} />
      </button>

      {open && (
        <div style={{
          position: 'absolute', zIndex: 60, width: 330,
          ...(placement === 'top'
            ? { bottom: 'calc(100% + 6px)', right: 0 }
            : { top: 'calc(100% + 6px)', left: 0 }),
          maxHeight: '52vh', overflowY: 'auto',
          background: 'var(--elevated)', border: '1px solid var(--line-2)',
          borderRadius: 'var(--radius-md)', boxShadow: 'var(--shadow-lg)', padding: 5,
        }}>
          {models.length === 0 && (
            <div className="card-body">
              <div className="fs-sm text-2">No local models found in your model folders.</div>
              <button className="btn btn-sm mt-8" onClick={() => { setOpen(false); setView('settings') }}>
                Add a model folder
              </button>
            </div>
          )}
          {models.map((model) => {
            const isActive = model.id === runtime?.model_id
            return (
              <button key={model.id} className="list-item" aria-current={isActive}
                onClick={() => { setOpen(false); if (!isActive) loadModel(model.id) }}>
                <span style={{ marginTop: 2, color: isActive ? 'var(--accent)' : 'var(--text-3)' }}>
                  <Icon name={isActive ? 'check' : 'cpu'} size={14} />
                </span>
                <span className="list-item-main">
                  <span className="list-item-title">{model.short_name}</span>
                  <span className="list-item-sub">
                    {model.family} · {formatSize(model.size_bytes)}
                    {model.quantization ? ` · ${model.quantization}` : ''}
                    {model.context_length ? ` · ${(model.context_length / 1024).toFixed(0)}k ctx` : ''}
                  </span>
                </span>
                {model.capabilities.thinking && <span className="badge" data-tone="accent">thinking</span>}
              </button>
            )
          })}
          {runtime?.error && (
            <div className="card-body">
              <div className="fs-sm" style={{ color: 'var(--red)' }}>{runtime.error}</div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
