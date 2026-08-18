import { useState } from 'react'
import type { Message } from '../lib/types'
import { Icon } from './Icon'
import { Markdown } from './Markdown'
import { CopyButton } from './ui'

function Reasoning({ text, live }: { text: string; live: boolean }) {
  const [open, setOpen] = useState(false)
  // Only appears once the model actually emits reasoning, so a model without
  // thinking never shows an empty "Thinking" strip.
  if (!text) return null
  return (
    <div className="reasoning">
      <button className="reasoning-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Icon name="brain" size={14} />
        <span>{live ? 'Thinking' : 'Thought process'}</span>
        {live && <span className="thinking-pulse"><i /><i /><i /></span>}
        {!live && <span className="text-3 fs-xs">{text.length.toLocaleString()} chars</span>}
        <span style={{ marginLeft: 'auto', display: 'grid', placeItems: 'center',
          transform: open ? 'rotate(180deg)' : 'none', transition: 'transform var(--dur) var(--ease)' }}>
          <Icon name="chevron" size={14} />
        </span>
      </button>
      {open && <div className="reasoning-body scroll">{text || 'Reasoning…'}</div>}
    </div>
  )
}

function ToolCard({ tool }: { tool: NonNullable<Message['tools']>[number] }) {
  const label = {
    running: `Searching the web for “${tool.query ?? ''}”`,
    done: `Searched the web — ${tool.results?.length ?? 0} results`,
    blocked: tool.message ?? 'Web search is unavailable',
    error: tool.message ?? 'Web search failed',
  }[tool.status]
  return (
    <div className="tool-card" data-state={tool.status}>
      {tool.status === 'running' ? <span className="spinner" />
        : <Icon name={tool.status === 'done' ? 'globe' : 'warn'} size={14} />}
      <span>{label}</span>
    </div>
  )
}

function Sources({ message }: { message: Message }) {
  const citations = message.citations ?? []
  if (!citations.length) return null
  return (
    <div className="sources">
      {citations.map((citation, index) => {
        const label = citation.kind === 'web'
          ? (() => { try { return new URL(citation.url ?? '').hostname.replace(/^www\./, '') } catch { return citation.title } })()
          : citation.title
        const body = (
          <>
            <span className="source-index">{index + 1}</span>
            <Icon name={citation.kind === 'web' ? 'globe' : 'file'} size={11} />
            <span className="source-label">{label}</span>
          </>
        )
        return citation.url
          ? <a key={index} className="source-pill" href={citation.url} target="_blank"
               rel="noreferrer noopener" title={`${citation.title}\n${citation.url}`}>{body}
               <Icon name="external" size={10} /></a>
          : <span key={index} className="source-pill" title={citation.snippet}>{body}</span>
      })}
    </div>
  )
}

export function MessageItem({ message, streaming, onRegenerate, onDelete }: {
  message: Message
  streaming: boolean
  onRegenerate?: () => void
  onDelete?: () => void
}) {
  if (message.role === 'user') {
    return (
      <div className="msg msg-user">
        <div className="msg-body">{message.content}</div>
        {!!message.attachments?.length && (
          <div className="hstack gap-6 wrap" style={{ justifyContent: 'flex-end' }}>
            {message.attachments.map((attachment, index) => (
              <span key={index} className="attachment">
                <Icon name="file" size={12} />{attachment.filename}
              </span>
            ))}
          </div>
        )}
        <div className="msg-actions"><CopyButton text={message.content} /></div>
      </div>
    )
  }

  const isLive = streaming && message.status === 'streaming'
  const hasBody = message.content.trim().length > 0
  const metrics = message.metrics ?? {}

  return (
    <div className="msg msg-assistant">
      <div className="msg-role">
        <span className="msg-avatar"><Icon name="sparkle" size={11} /></span>
        Aster
        {message.status === 'stopped' && <span className="badge" data-tone="amber">stopped</span>}
        {message.status === 'error' && <span className="badge" data-tone="red">error</span>}
      </div>

      {!!message.recalled?.length && (
        <div className="tool-card">
          <Icon name="memory" size={14} />
          <span>Recalled {message.recalled.length} {message.recalled.length === 1 ? 'memory' : 'memories'}</span>
          <span className="text-3 fs-xs truncate" style={{ maxWidth: 300 }}>
            {message.recalled.map((memory) => memory.content).join(' · ')}
          </span>
        </div>
      )}

      {message.tools?.map((tool, index) => <ToolCard key={index} tool={tool} />)}

      <Reasoning text={message.reasoning} live={isLive && !hasBody} />

      <div className="msg-body">
        {hasBody
          ? <Markdown content={message.content + (isLive ? ' ' : '')} />
          : isLive && !message.reasoning
            ? <span className="text-3 hstack gap-8"><span className="spinner" />Generating…</span>
            : null}
        {message.error && <div className="tool-card" data-state="error" style={{ marginTop: 8 }}>
          <Icon name="warn" size={14} />{message.error}</div>}
      </div>

      <Sources message={message} />

      {message.learning === 'running' && (
        <div className="tool-card" data-state="running">
          <span className="spinner" /><span>Updating memory…</span>
        </div>
      )}
      {message.learning === 'done' && !!message.learned?.length && (
        <div className="tool-card">
          <Icon name="memory" size={14} />
          <span>Learned {message.learned.length} new {message.learned.length === 1 ? 'memory' : 'memories'}</span>
          <span className="text-3 fs-xs truncate" style={{ maxWidth: 320 }}>
            {message.learned.map((memory) => memory.content).join(' · ')}
          </span>
        </div>
      )}

      {!isLive && (
        <div className="hstack gap-10 wrap">
          <div className="msg-actions">
            <CopyButton text={message.content} />
            {onRegenerate && (
              <button className="icon-btn" title="Regenerate" onClick={onRegenerate}>
                <Icon name="regenerate" size={14} />
              </button>
            )}
            {onDelete && (
              <button className="icon-btn danger" title="Delete" onClick={onDelete}>
                <Icon name="trash" size={14} />
              </button>
            )}
          </div>
          {!!metrics.tokens && (
            <div className="msg-meta">
              <span>{metrics.tokens} tokens</span>
              {!!metrics.tokens_per_second && <span>{metrics.tokens_per_second} tok/s</span>}
              {metrics.time_to_first_token != null && <span>{metrics.time_to_first_token}s to first token</span>}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
