import { useStore } from '../state/store'
import { Icon } from './Icon'

export function Toasts() {
  const { toasts, dismissToast } = useStore()
  return (
    <div className="toasts">
      {toasts.map((toast) => (
        <div key={toast.id} className="toast" data-tone={toast.tone} role="status">
          <Icon size={15} name={toast.tone === 'error' ? 'warn' : toast.tone === 'success' ? 'check' : 'info'} />
          <span className="flex-1">{toast.message}</span>
          <button className="icon-btn" onClick={() => dismissToast(toast.id)} aria-label="Dismiss">
            <Icon name="close" size={12} />
          </button>
        </div>
      ))}
    </div>
  )
}
