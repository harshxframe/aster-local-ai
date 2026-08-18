import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import type { Doc } from '../lib/types'
import { useStore } from '../state/store'
import { Icon } from './Icon'
import { ModelPicker } from './ModelPicker'

const MAX_COMPOSER_HEIGHT = 260

export interface PendingAttachment {
  key: string
  filename: string
  state: 'indexing' | 'ready' | 'failed'
  document?: Doc
  error?: string
}

export function Composer({
  projectId, thinking, webSearch, onThinking, onWebSearch, onSend, onStop,
  streaming, thinkingSupported, disabled, placeholder,
}: {
  projectId: string | null
  thinking: boolean
  webSearch: boolean
  onThinking: (value: boolean) => void
  onWebSearch: (value: boolean) => void
  onSend: (content: string, attachments: PendingAttachment[]) => void
  onStop: () => void
  streaming: boolean
  thinkingSupported: boolean
  disabled: boolean
  placeholder?: string
}) {
  const { settings, toast } = useStore()
  const [value, setValue] = useState('')
  const [attachments, setAttachments] = useState<PendingAttachment[]>([])
  const [dragging, setDragging] = useState(false)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const autosize = useCallback(() => {
    const node = textareaRef.current
    if (!node) return
    // Collapse to a known baseline first: reading scrollHeight against 'auto'
    // can return the *previous* height if layout has not settled, which leaves
    // an empty composer stuck at its maximum size after a reload.
    node.style.height = '0px'
    node.style.height = `${Math.min(node.scrollHeight, MAX_COMPOSER_HEIGHT)}px`
  }, [])
  useLayoutEffect(autosize, [value, autosize])
  // Re-measure once the first paint has settled.
  useEffect(() => {
    const frame = window.requestAnimationFrame(autosize)
    return () => window.cancelAnimationFrame(frame)
  }, [autosize])
  useEffect(() => { textareaRef.current?.focus() }, [projectId])

  const upload = useCallback(async (files: FileList | File[]) => {
    for (const file of Array.from(files)) {
      const key = `${file.name}-${Date.now()}-${Math.random()}`
      setAttachments((current) => [...current, { key, filename: file.name, state: 'indexing' }])
      try {
        const document = await api.uploadDocument(file, projectId)
        setAttachments((current) => current.map((item) => item.key === key
          ? { ...item, state: document.status === 'failed' ? 'failed' : 'ready', document, error: document.error ?? undefined }
          : item))
        if (document.status === 'failed') toast(`${file.name}: ${document.error}`, 'error')
      } catch (error) {
        setAttachments((current) => current.map((item) => item.key === key
          ? { ...item, state: 'failed', error: String(error) } : item))
        toast(`Could not attach ${file.name}`, 'error')
      }
    }
  }, [projectId, toast])

  const submit = () => {
    const text = value.trim()
    if (!text || disabled || streaming) return
    onSend(text, attachments.filter((item) => item.state === 'ready'))
    setValue('')
    setAttachments([])
    window.requestAnimationFrame(autosize)
  }

  const webAllowed = !!settings?.tools.web_search.enabled && !!settings?.privacy.allow_network

  return (
    <div className="composer-wrap">
      <div
        className="composer" data-drag={dragging || undefined}
        onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault(); setDragging(false)
          if (event.dataTransfer.files.length) upload(event.dataTransfer.files)
        }}
      >
        {!!attachments.length && (
          <div className="composer-attachments">
            {attachments.map((attachment) => (
              <span key={attachment.key} className="attachment" data-state={attachment.state}>
                {attachment.state === 'indexing' ? <span className="spinner" /> : <Icon name="file" size={12} />}
                <span className="truncate" style={{ maxWidth: 180 }}>{attachment.filename}</span>
                {attachment.state === 'ready' && attachment.document && (
                  <span className="text-3">{attachment.document.chunk_count} chunks</span>
                )}
                <button className="icon-btn" style={{ width: 18, height: 18 }} aria-label="Remove"
                  onClick={() => setAttachments((current) => current.filter((item) => item.key !== attachment.key))}>
                  <Icon name="close" size={11} />
                </button>
              </span>
            ))}
          </div>
        )}

        <textarea
          ref={textareaRef} rows={1} value={value} placeholder={placeholder ?? 'Message Aster…'}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault(); submit()
            }
          }}
        />

        <div className="composer-bar">
          <input ref={fileRef} type="file" multiple hidden
            onChange={(event) => { if (event.target.files) upload(event.target.files); event.target.value = '' }} />
          <button className="icon-btn" title="Attach a document" onClick={() => fileRef.current?.click()}>
            <Icon name="paperclip" size={15} />
          </button>

          <button
            className="chip" data-on={thinking} disabled={!thinkingSupported}
            onClick={() => onThinking(!thinking)}
            title={thinkingSupported
              ? 'Show the model’s reasoning before it answers'
              : 'The loaded model does not support thinking mode'}
          >
            <Icon name="brain" size={13} />Thinking
          </button>

          <button
            className="chip" data-on={webSearch}
            onClick={() => {
              if (!webAllowed) {
                toast('Enable network access and web search in Settings → Tools first.', 'info')
                return
              }
              onWebSearch(!webSearch)
            }}
            title={webAllowed ? 'Search the web for this message' : 'Web search is off — enable it in Settings'}
          >
            {webAllowed ? <Icon name="globe" size={13} /> : <Icon name="lock" size={13} />}Web
          </button>

          <div className="topbar-spacer" />
          <ModelPicker placement="top" />

          {streaming ? (
            <button className="send-btn" data-stop="true" onClick={onStop} title="Stop generating">
              <Icon name="stop" size={13} strokeWidth={2} />
            </button>
          ) : (
            <button className="send-btn" disabled={!value.trim() || disabled} onClick={submit}
              title="Send (Enter)">
              <Icon name="send" size={15} strokeWidth={2} />
            </button>
          )}
        </div>
      </div>
      <div className="composer-hint center mt-8">
        <span><kbd>Enter</kbd> to send · <kbd>Shift</kbd>+<kbd>Enter</kbd> for a new line · runs locally on your Mac</span>
      </div>
    </div>
  )
}
