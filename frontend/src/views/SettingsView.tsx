import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { BackupEntry } from '../lib/types'
import { useStore } from '../state/store'
import { Icon } from '../components/Icon'
import { ConfirmDialog, Empty, Stat, Switch } from '../components/ui'

type Tab = 'models' | 'behaviour' | 'memory' | 'tools' | 'privacy' | 'data' | 'appearance'

const TABS: { id: Tab; label: string; icon: string }[] = [
  { id: 'models', label: 'Models', icon: 'cpu' },
  { id: 'behaviour', label: 'Generation', icon: 'sparkle' },
  { id: 'memory', label: 'Memory & Knowledge', icon: 'memory' },
  { id: 'tools', label: 'Tools', icon: 'globe' },
  { id: 'privacy', label: 'Privacy', icon: 'shield' },
  { id: 'data', label: 'Data & Backup', icon: 'database' },
  { id: 'appearance', label: 'Appearance', icon: 'moon' },
]

function Row({ title, sub, children }: { title: string; sub?: string; children: React.ReactNode }) {
  return (
    <div className="row">
      <div className="row-main">
        <div className="row-title">{title}</div>
        {sub && <div className="row-sub">{sub}</div>}
      </div>
      {children}
    </div>
  )
}

function Slider({ value, min, max, step, onChange, format }: {
  value: number; min: number; max: number; step: number
  onChange: (value: number) => void; format?: (value: number) => string
}) {
  return (
    <div className="hstack gap-10" style={{ minWidth: 210 }}>
      <input type="range" min={min} max={max} step={step} value={value} style={{ flex: 1, accentColor: 'var(--accent)' }}
        onChange={(event) => onChange(Number(event.target.value))} />
      <span className="mono" style={{ width: 54, textAlign: 'right' }}>
        {format ? format(value) : value}
      </span>
    </div>
  )
}

export function SettingsView() {
  const {
    settings, saveSettings, models, runtime, loadModel, refreshModels,
    refreshSettings, toast, refreshConversations, refreshMemories, refreshDocuments, refreshProjects,
  } = useStore()
  const [tab, setTab] = useState<Tab>('models')
  const [backups, setBackups] = useState<BackupEntry[]>([])
  const [directories, setDirectories] = useState<{ id: string; path: string }[]>([])
  const [newDir, setNewDir] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmReset, setConfirmReset] = useState(false)
  const [importing, setImporting] = useState(false)

  useEffect(() => { api.models().then((data) => setDirectories(data.directories)) }, [models])
  useEffect(() => { if (tab === 'data') api.backups().then((data) => setBackups(data.backups)) }, [tab])

  if (!settings) return <div className="page center"><span className="spinner" /></div>
  const meta = settings._meta

  const reloadBackups = async () => setBackups((await api.backups()).backups)

  return (
    <div className="page scroll">
      <div className="page-inner page-wide">
        <div className="page-head">
          <div className="flex-1">
            <div className="page-title">Settings</div>
            <div className="page-sub">Aster runs locally. Nothing leaves this Mac unless you switch it on here.</div>
          </div>
        </div>

        <div className="hstack gap-6 wrap" style={{ marginBottom: 18 }}>
          {TABS.map((item) => (
            <button key={item.id} className="chip" data-on={tab === item.id} onClick={() => setTab(item.id)}>
              <Icon name={item.icon} size={13} />{item.label}
            </button>
          ))}
        </div>

        {/* ---------------------------------------------------------- models */}
        {tab === 'models' && (
          <>
            <div className="card">
              <div className="card-head">
                <div className="card-title">Local models</div>
                <div className="card-sub">
                  Discovered on this Mac. Loading a model keeps it in memory for fast replies.
                </div>
              </div>
              <div className="card-body tight">
                {!models.length && (
                  <Empty icon="cpu" title="No models found"
                    hint="Aster looks in ~/.cache/huggingface/hub. Add another folder below if your models live elsewhere." />
                )}
                {models.map((model) => {
                  const active = model.id === runtime?.model_id
                  return (
                    <div key={model.id} className="row">
                      <Icon name="cpu" size={16} />
                      <div className="row-main">
                        <div className="row-title hstack gap-8">
                          {model.short_name}
                          {active && <span className="badge" data-tone="green">loaded</span>}
                          {model.capabilities.thinking && <span className="badge" data-tone="accent">thinking</span>}
                        </div>
                        <div className="row-sub mono">
                          {model.family} · {(model.size_bytes / 1e9).toFixed(1)} GB
                          {model.quantization ? ` · ${model.quantization}` : ''}
                          {model.context_length ? ` · ${(model.context_length / 1024).toFixed(0)}k context` : ''}
                        </div>
                      </div>
                      {active ? (
                        <button className="btn btn-sm" onClick={async () => { await api.unloadModel(); refreshModels() }}>
                          Unload
                        </button>
                      ) : (
                        <button className="btn btn-sm btn-primary" disabled={runtime?.loading}
                          onClick={() => loadModel(model.id)}>
                          {runtime?.loading ? 'Loading…' : 'Load'}
                        </button>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>

            <div className="card">
              <div className="card-head">
                <div className="card-title">Model folders</div>
                <div className="card-sub">Extra directories to scan. The HuggingFace cache is always included.</div>
              </div>
              <div className="card-body">
                {directories.map((directory) => (
                  <div key={directory.id} className="row" style={{ paddingLeft: 0, paddingRight: 0 }}>
                    <div className="row-main mono truncate">{directory.path}</div>
                    <button className="icon-btn danger" onClick={async () => {
                      await api.removeModelDir(directory.id); refreshModels()
                    }}><Icon name="trash" size={13} /></button>
                  </div>
                ))}
                <div className="hstack gap-8 mt-8">
                  <input className="input" value={newDir} placeholder="/Users/you/models"
                    onChange={(event) => setNewDir(event.target.value)} />
                  <button className="btn" disabled={!newDir.trim()} onClick={async () => {
                    try { await api.addModelDir(newDir.trim()); setNewDir(''); refreshModels(); toast('Folder added', 'success') }
                    catch (error) { toast(String(error), 'error') }
                  }}>Add</button>
                </div>
              </div>
            </div>
          </>
        )}

        {/* ------------------------------------------------------ behaviour */}
        {tab === 'behaviour' && (
          <div className="card">
            <div className="card-head">
              <div className="card-title">Generation</div>
              <div className="card-sub">How the model samples and how much history it sees.</div>
            </div>
            <div className="card-body tight">
              <Row title="Temperature" sub="Lower is more focused, higher is more creative.">
                <Slider value={settings.generation.temperature} min={0} max={1.5} step={0.05}
                  onChange={(value) => saveSettings('generation', { temperature: value })}
                  format={(value) => value.toFixed(2)} />
              </Row>
              <Row title="Top-p" sub="Nucleus sampling cutoff.">
                <Slider value={settings.generation.top_p} min={0.1} max={1} step={0.05}
                  onChange={(value) => saveSettings('generation', { top_p: value })}
                  format={(value) => value.toFixed(2)} />
              </Row>
              <Row title="Max response tokens" sub="Upper bound on a single reply.">
                <Slider value={settings.generation.max_tokens} min={256} max={8192} step={256}
                  onChange={(value) => saveSettings('generation', { max_tokens: value })} />
              </Row>
              <Row title="Conversation history" sub="How many previous messages are sent with each turn.">
                <Slider value={settings.generation.context_messages} min={2} max={60} step={2}
                  onChange={(value) => saveSettings('generation', { context_messages: value })} />
              </Row>
              <Row title="Start new chats in thinking mode" sub="Only applies to models that support it.">
                <Switch checked={settings.generation.default_thinking}
                  onChange={(value) => saveSettings('generation', { default_thinking: value })} />
              </Row>
            </div>
          </div>
        )}

        {/* --------------------------------------------------------- memory */}
        {tab === 'memory' && (
          <>
            <div className="card">
              <div className="card-head"><div className="card-title">Memory</div></div>
              <div className="card-body tight">
                <Row title="Enable memory" sub="Recall what Aster knows about you while answering.">
                  <Switch checked={settings.memory.enabled}
                    onChange={(value) => saveSettings('memory', { enabled: value })} />
                </Row>
                <Row title="Learn automatically" sub="Extract durable facts after each reply. Runs locally on your model.">
                  <Switch checked={settings.memory.auto_extract} disabled={!settings.memory.enabled}
                    onChange={(value) => saveSettings('memory', { auto_extract: value })} />
                </Row>
                <Row title="Memories per reply" sub="How many are injected into the prompt.">
                  <Slider value={settings.memory.recall_limit} min={1} max={20} step={1}
                    onChange={(value) => saveSettings('memory', { recall_limit: value })} />
                </Row>
                <Row title="Minimum confidence" sub="Discard weak extractions below this threshold.">
                  <Slider value={settings.memory.min_confidence} min={0} max={1} step={0.05}
                    onChange={(value) => saveSettings('memory', { min_confidence: value })}
                    format={(value) => value.toFixed(2)} />
                </Row>
              </div>
            </div>
            <div className="card">
              <div className="card-head">
                <div className="card-title">Document knowledge</div>
                <div className="card-sub">How uploaded documents are chunked and retrieved.</div>
              </div>
              <div className="card-body tight">
                <Row title="Use documents" sub="Search your documents when answering.">
                  <Switch checked={settings.rag.enabled}
                    onChange={(value) => saveSettings('rag', { enabled: value })} />
                </Row>
                <Row title="Passages per reply" sub="How many chunks are retrieved.">
                  <Slider value={settings.rag.top_k} min={1} max={20} step={1}
                    onChange={(value) => saveSettings('rag', { top_k: value })} />
                </Row>
                <Row title="Chunk size" sub="Characters per indexed passage. Re-index documents after changing.">
                  <Slider value={settings.rag.chunk_size} min={400} max={3000} step={100}
                    onChange={(value) => saveSettings('rag', { chunk_size: value })} />
                </Row>
                <Row title="Chunk overlap" sub="Characters shared between neighbouring passages.">
                  <Slider value={settings.rag.chunk_overlap} min={0} max={600} step={20}
                    onChange={(value) => saveSettings('rag', { chunk_overlap: value })} />
                </Row>
              </div>
            </div>
          </>
        )}

        {/* ---------------------------------------------------------- tools */}
        {tab === 'tools' && (
          <div className="card">
            <div className="card-head">
              <div className="card-title">Tools</div>
              <div className="card-sub">
                Tools are off by default and each one needs explicit permission. The model cannot reach your
                shell, your filesystem or the network on its own.
              </div>
            </div>
            <div className="card-body tight">
              <Row title="Web search"
                sub={settings.privacy.allow_network
                  ? 'Sends your query to DuckDuckGo when you switch Web on in a chat.'
                  : 'Blocked — turn on network access in Privacy first.'}>
                <Switch checked={settings.tools.web_search.enabled} disabled={!settings.privacy.allow_network}
                  onChange={(value) => saveSettings('tools', { web_search: { enabled: value } })} />
              </Row>
              <Row title="Results per search" sub="How many pages are fetched and summarised.">
                <Slider value={settings.tools.web_search.max_results} min={1} max={10} step={1}
                  onChange={(value) => saveSettings('tools', { web_search: { max_results: value } })} />
              </Row>
              <Row title="Shell access" sub="Aster never executes commands. Not implemented by design.">
                <span className="badge" data-tone="green"><Icon name="lock" size={10} />Always off</span>
              </Row>
              <Row title="Filesystem access" sub="Only files you explicitly upload are ever read.">
                <span className="badge" data-tone="green"><Icon name="lock" size={10} />Uploads only</span>
              </Row>
              <Row title="Stored credentials"
                sub={meta.keychain_available
                  ? 'Kept in the macOS Keychain, never in the database or in backups.'
                  : 'Keychain unavailable on this system.'}>
                <span className="badge">
                  {Object.values(meta.credentials).filter(Boolean).length} saved
                </span>
              </Row>
            </div>
          </div>
        )}

        {/* -------------------------------------------------------- privacy */}
        {tab === 'privacy' && (
          <>
            <div className="card">
              <div className="card-body hstack gap-14">
                <div style={{ color: 'var(--green)' }}><Icon name="shield" size={26} /></div>
                <div>
                  <div className="row-title">Everything runs on this Mac</div>
                  <div className="row-sub">
                    Your conversations, memories, documents and search index live in a folder you control.
                    Inference happens locally through MLX. There is no account and no cloud.
                  </div>
                </div>
              </div>
            </div>
            <div className="card">
              <div className="card-head"><div className="card-title">Network</div></div>
              <div className="card-body tight">
                <Row title="Allow network access"
                  sub="Master switch. While off, Aster makes no outbound requests at all — every tool is blocked.">
                  <Switch checked={settings.privacy.allow_network}
                    onChange={(value) => saveSettings('privacy', { allow_network: value })} />
                </Row>
                <Row title="Telemetry" sub="Aster collects no analytics, crash reports or usage data. There is no code to send any.">
                  <span className="badge" data-tone="green"><Icon name="lock" size={10} />None</span>
                </Row>
                <Row title="Model downloads" sub="Aster never downloads models by itself. You add them yourself.">
                  <span className="badge" data-tone="green">Manual only</span>
                </Row>
              </div>
            </div>
            <div className="card">
              <div className="card-head"><div className="card-title">Where your data lives</div></div>
              <div className="card-body">
                <div className="mono fs-sm" style={{
                  padding: 11, background: 'var(--surface-3)', borderRadius: 'var(--radius-sm)',
                  wordBreak: 'break-all',
                }}>{meta.data_dir}</div>
                <div className="hstack gap-20 wrap mt-14">
                  {Object.entries(meta.stats).map(([key, value]) => (
                    <Stat key={key} value={value} label={key} />
                  ))}
                </div>
              </div>
            </div>
          </>
        )}

        {/* ----------------------------------------------------------- data */}
        {tab === 'data' && (
          <>
            <div className="card">
              <div className="card-head">
                <div className="card-title">Backup</div>
                <div className="card-sub">
                  A portable <span className="mono">.aster-backup</span> archive (format v{meta.backup_format_version})
                  holding your chats, projects, memories, documents and settings — so you can move to another Mac.
                  Model weights and Keychain credentials are deliberately excluded.
                </div>
              </div>
              <div className="card-body">
                <div className="hstack gap-8 wrap">
                  <button className="btn btn-primary" disabled={busy} onClick={async () => {
                    setBusy(true)
                    try {
                      const result = await api.exportBackup()
                      toast(`Exported ${result.name}`, 'success')
                      reloadBackups()
                    } catch (error) { toast(String(error), 'error') } finally { setBusy(false) }
                  }}><Icon name="download" size={14} />Create backup</button>

                  <label className="btn" style={{ cursor: 'pointer' }}>
                    {importing ? <span className="spinner" /> : <Icon name="upload" size={14} />}Restore from file
                    <input type="file" accept=".aster-backup,.zip" hidden onChange={async (event) => {
                      const file = event.target.files?.[0]
                      event.target.value = ''
                      if (!file) return
                      if (!window.confirm('Restoring replaces everything currently in Aster. A safety backup of your current data will be created first. Continue?')) return
                      setImporting(true)
                      try {
                        await api.importBackup(file)
                        await Promise.all([refreshSettings(), refreshConversations(), refreshMemories(), refreshDocuments(), refreshProjects()])
                        toast('Backup restored', 'success')
                        reloadBackups()
                      } catch (error) {
                        toast(error instanceof Error ? error.message : String(error), 'error')
                      } finally { setImporting(false) }
                    }} />
                  </label>
                </div>
              </div>
            </div>

            <div className="card">
              <div className="card-head"><div className="card-title">Saved backups</div></div>
              <div className="card-body tight">
                {!backups.length && (
                  <div style={{ padding: '14px 17px' }} className="fs-sm text-3">No backups yet.</div>
                )}
                {backups.map((backup) => (
                  <div key={backup.name} className="row">
                    <Icon name="archive" size={15} />
                    <div className="row-main">
                      <div className="row-title mono truncate">{backup.name}</div>
                      <div className="row-sub">
                        {new Date(backup.created_at).toLocaleString()} · {(backup.size_bytes / 1024).toFixed(0)} KB
                        {backup.manifest ? ` · ${backup.manifest.counts.messages} messages, ${backup.manifest.counts.memories} memories` : ' · unreadable'}
                      </div>
                    </div>
                    <a className="icon-btn" title="Save a copy" href={api.downloadBackupUrl(backup.name)}>
                      <Icon name="download" size={14} />
                    </a>
                    <button className="icon-btn danger" title="Delete" onClick={async () => {
                      await api.deleteBackup(backup.name); reloadBackups()
                    }}><Icon name="trash" size={14} /></button>
                  </div>
                ))}
              </div>
            </div>

            <div className="card">
              <div className="card-body hstack" style={{ justifyContent: 'space-between', gap: 14 }}>
                <div>
                  <div className="row-title">Erase all data</div>
                  <div className="row-sub">
                    Deletes every chat, project, memory and document. A safety backup is created first.
                  </div>
                </div>
                <button className="btn btn-danger" onClick={() => setConfirmReset(true)}>Erase everything</button>
              </div>
            </div>
          </>
        )}

        {/* ---------------------------------------------------- appearance */}
        {tab === 'appearance' && (
          <div className="card">
            <div className="card-head"><div className="card-title">Appearance</div></div>
            <div className="card-body tight">
              <Row title="Theme">
                <div className="hstack gap-6">
                  {(['system', 'light', 'dark'] as const).map((theme) => (
                    <button key={theme} className="chip" data-on={settings.appearance.theme === theme}
                      onClick={() => saveSettings('appearance', { theme })}>{theme}</button>
                  ))}
                </div>
              </Row>
              <Row title="Accent">
                <div className="hstack gap-6">
                  {['aster', 'ocean', 'forest', 'ember', 'rose', 'gold'].map((accent) => (
                    <button key={accent} aria-label={accent}
                      onClick={() => saveSettings('appearance', { accent })} style={{
                        width: 21, height: 21, borderRadius: 99,
                        background: `hsl(${{ aster: 252, ocean: 205, forest: 152, ember: 18, rose: 336, gold: 42 }[accent]} 84% 66%)`,
                        outline: settings.appearance.accent === accent ? '2px solid var(--text)' : 'none',
                        outlineOffset: 2,
                      }} />
                  ))}
                </div>
              </Row>
              <Row title="Text size">
                <Slider value={settings.appearance.font_scale} min={0.85} max={1.25} step={0.05}
                  onChange={(value) => saveSettings('appearance', { font_scale: value })}
                  format={(value) => `${Math.round(value * 100)}%`} />
              </Row>
              <Row title="Reduce motion" sub="Removes animations and transitions.">
                <Switch checked={settings.appearance.reduce_motion}
                  onChange={(value) => saveSettings('appearance', { reduce_motion: value })} />
              </Row>
            </div>
          </div>
        )}

        <div className="fs-xs text-3 mt-20 center">
          Aster · schema v{meta.schema_version} · backup format v{meta.backup_format_version}
        </div>
      </div>

      {confirmReset && (
        <ConfirmDialog title="Erase all Aster data?" confirmLabel="Erase everything"
          message="Every chat, project, memory and document will be deleted from this Mac. A safety backup is saved first, so you can restore if this was a mistake."
          onClose={() => setConfirmReset(false)}
          onConfirm={async () => {
            const result = await api.resetData()
            await Promise.all([refreshSettings(), refreshConversations(), refreshMemories(), refreshDocuments(), refreshProjects()])
            toast(`Erased. Safety backup: ${result.safety_backup.split('/').pop()}`, 'success')
          }} />
      )}
    </div>
  )
}
