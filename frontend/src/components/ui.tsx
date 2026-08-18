import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Icon } from './Icon'

export function Switch({ checked, onChange, disabled, label }: {
  checked: boolean; onChange: (value: boolean) => void; disabled?: boolean; label?: string
}) {
  return (
    <button
      type="button" role="switch" aria-checked={checked} aria-label={label}
      className="switch" data-on={checked} data-disabled={disabled || undefined}
      disabled={disabled} onClick={() => !disabled && onChange(!checked)}
    />
  )
}

export function Modal({ title, subtitle, children, footer, onClose, width }: {
  title: string; subtitle?: string; children: ReactNode; footer?: ReactNode
  onClose: () => void; width?: number
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="overlay" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div className="modal" style={width ? { width: `min(${width}px, 100%)` } : undefined} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <div className="hstack" style={{ justifyContent: 'space-between', gap: 12 }}>
            <div>
              <div className="card-title">{title}</div>
              {subtitle && <div className="card-sub">{subtitle}</div>}
            </div>
            <button className="icon-btn" onClick={onClose} aria-label="Close"><Icon name="close" /></button>
          </div>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  )
}

export function ConfirmDialog({ title, message, confirmLabel = 'Delete', danger = true, onConfirm, onClose }: {
  title: string; message: ReactNode; confirmLabel?: string; danger?: boolean
  onConfirm: () => void; onClose: () => void
}) {
  return (
    <Modal title={title} onClose={onClose} width={430}
      footer={<>
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className={danger ? 'btn btn-danger' : 'btn btn-primary'}
          onClick={() => { onConfirm(); onClose() }}>{confirmLabel}</button>
      </>}>
      <div className="text-2" style={{ fontSize: 'var(--fs-md)' }}>{message}</div>
    </Modal>
  )
}

export function Empty({ icon, title, hint, action }: {
  icon: string; title: string; hint?: string; action?: ReactNode
}) {
  return (
    <div className="empty">
      <div className="empty-icon"><Icon name={icon} size={21} /></div>
      <div className="empty-title">{title}</div>
      {hint && <div className="fs-sm" style={{ maxWidth: 380 }}>{hint}</div>}
      {action}
    </div>
  )
}

export function CopyButton({ text, className = 'icon-btn' }: { text: string; className?: string }) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<number>()
  useEffect(() => () => window.clearTimeout(timer.current), [])
  return (
    <button
      className={className} aria-label={copied ? 'Copied' : 'Copy'} title="Copy"
      onClick={async () => {
        try { await navigator.clipboard.writeText(text) } catch { /* clipboard denied */ }
        setCopied(true)
        timer.current = window.setTimeout(() => setCopied(false), 1400)
      }}
    >
      <Icon name={copied ? 'check' : 'copy'} size={14} />
    </button>
  )
}

/** Inline-editable text. Click to edit, Enter to commit, Escape to cancel. */
export function EditableText({ value, onCommit, className, multiline, placeholder }: {
  value: string; onCommit: (next: string) => void; className?: string
  multiline?: boolean; placeholder?: string
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(value)
  useEffect(() => setDraft(value), [value])

  if (!editing) {
    return (
      <span className={className} onDoubleClick={() => setEditing(true)}
        title="Double-click to rename" style={{ cursor: 'text' }}>
        {value || <span className="text-3">{placeholder}</span>}
      </span>
    )
  }
  const commit = () => { setEditing(false); if (draft.trim() && draft !== value) onCommit(draft.trim()) }
  const Tag = multiline ? 'textarea' : 'input'
  return (
    <Tag
      autoFocus className={multiline ? 'textarea' : 'input'} value={draft}
      onChange={(event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setDraft(event.target.value)}
      onBlur={commit}
      onKeyDown={(event: React.KeyboardEvent) => {
        if (event.key === 'Enter' && !multiline) { event.preventDefault(); commit() }
        if (event.key === 'Escape') { setDraft(value); setEditing(false) }
      }}
    />
  )
}

export function Stat({ value, label }: { value: ReactNode; label: string }) {
  return (
    <div className="stat">
      <div className="stat-value">{value}</div>
      <div className="stat-label">{label}</div>
    </div>
  )
}
