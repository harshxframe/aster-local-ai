import { useEffect, useState } from 'react'
import type { Profile } from '../lib/types'
import { useStore } from '../state/store'
import { Icon } from '../components/Icon'
import { Switch } from '../components/ui'

const TONES = [
  { value: 'balanced', label: 'Balanced', hint: 'Natural and even' },
  { value: 'concise', label: 'Concise', hint: 'Answer first, detail after' },
  { value: 'direct', label: 'Direct', hint: 'Blunt, no filler' },
  { value: 'friendly', label: 'Friendly', hint: 'Warm and conversational' },
  { value: 'detailed', label: 'Detailed', hint: 'Thorough, shows trade-offs' },
  { value: 'socratic', label: 'Socratic', hint: 'Asks before concluding' },
]

const LENGTHS = [
  { value: 'short', label: 'Short' },
  { value: 'balanced', label: 'Balanced' },
  { value: 'long', label: 'Thorough' },
]

const FIELDS: { key: keyof Profile; label: string; hint: string; placeholder: string; rows?: number }[] = [
  { key: 'name', label: 'What should Aster call you?', hint: '', placeholder: 'Your name' },
  { key: 'role', label: 'What do you do?', hint: 'Helps Aster pitch explanations at the right level.', placeholder: 'e.g. Cardiologist, indie developer, graduate student' },
  { key: 'about', label: 'About you', hint: 'Anything worth knowing — background, context, constraints.', placeholder: 'e.g. I live in Boston, I read a lot of research papers, I am learning Rust on weekends.', rows: 4 },
  { key: 'goals', label: 'What are you working towards?', hint: 'Current goals Aster should keep in mind.', placeholder: 'e.g. Ship my app by December. Run a sub-4-hour marathon.', rows: 3 },
  { key: 'preferences', label: 'Preferences', hint: 'Things you like and dislike in an answer.', placeholder: 'e.g. Use metric units. Show code before prose. Never use emoji.', rows: 3 },
]

export function AboutView() {
  const { settings, saveSettings, toast } = useStore()
  const [draft, setDraft] = useState<Profile | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => { if (settings) setDraft(settings.profile) }, [settings])
  if (!draft) return <div className="page center"><span className="spinner" /></div>

  const dirty = JSON.stringify(draft) !== JSON.stringify(settings?.profile)
  const update = (patch: Partial<Profile>) => setDraft({ ...draft, ...patch })

  const save = async () => {
    setSaving(true)
    await saveSettings('profile', draft as unknown as Record<string, unknown>)
    setSaving(false)
    toast('Personal profile saved', 'success')
  }

  return (
    <div className="page scroll">
      <div className="page-inner">
        <div className="page-head">
          <div className="flex-1">
            <div className="page-title">About Me</div>
            <div className="page-sub">
              How Aster should understand you and how it should speak. Included with every conversation.
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-body hstack gap-14">
            <Switch checked={draft.enabled} onChange={(value) => update({ enabled: value })}
              label="Use my profile" />
            <div className="flex-1">
              <div className="row-title">Use this profile</div>
              <div className="row-sub">Turn off to talk to a completely blank assistant.</div>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-head"><div className="card-title">You</div></div>
          <div className="card-body">
            {FIELDS.map((field) => (
              <div className="field" key={field.key}>
                <label className="label">{field.label}</label>
                {field.rows ? (
                  <textarea className="textarea" rows={field.rows} placeholder={field.placeholder}
                    value={String(draft[field.key] ?? '')}
                    onChange={(event) => update({ [field.key]: event.target.value } as Partial<Profile>)} />
                ) : (
                  <input className="input" placeholder={field.placeholder}
                    value={String(draft[field.key] ?? '')}
                    onChange={(event) => update({ [field.key]: event.target.value } as Partial<Profile>)} />
                )}
                {field.hint && <span className="hint">{field.hint}</span>}
              </div>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="card-head">
            <div className="card-title">Communication style</div>
            <div className="card-sub">How replies should feel.</div>
          </div>
          <div className="card-body">
            <div className="grid grid-3">
              {TONES.map((tone) => (
                <button key={tone.value} className="tile" style={{
                  borderColor: draft.tone === tone.value ? 'var(--accent)' : undefined,
                  background: draft.tone === tone.value ? 'var(--accent-soft)' : undefined,
                }} onClick={() => update({ tone: tone.value })}>
                  <div style={{ fontWeight: 580 }}>{tone.label}</div>
                  <div className="fs-xs text-3 mt-8">{tone.hint}</div>
                </button>
              ))}
            </div>
            <div className="field mt-20">
              <label className="label">Answer length</label>
              <div className="hstack gap-6">
                {LENGTHS.map((length) => (
                  <button key={length.value} className="chip"
                    data-on={draft.response_length === length.value}
                    onClick={() => update({ response_length: length.value })}>{length.label}</button>
                ))}
              </div>
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-head">
            <div className="card-title">Custom instructions</div>
            <div className="card-sub">Anything else Aster should always do — or never do.</div>
          </div>
          <div className="card-body">
            <textarea className="textarea" rows={5} value={draft.custom_instructions}
              placeholder={'e.g. Always show your reasoning for medical questions.\nWhen I paste code, point out bugs before style.\nDo not apologise.'}
              onChange={(event) => update({ custom_instructions: event.target.value })} />
          </div>
        </div>

        {dirty && (
          <div style={{
            position: 'sticky', bottom: 14, marginTop: 16, padding: 11,
            background: 'var(--elevated)', border: '1px solid var(--accent-line)',
            borderRadius: 'var(--radius-md)', boxShadow: 'var(--shadow-lg)',
            display: 'flex', alignItems: 'center', gap: 12,
          }}>
            <Icon name="info" size={15} />
            <span className="fs-sm flex-1">You have unsaved changes.</span>
            <button className="btn btn-sm" onClick={() => setDraft(settings!.profile)}>Discard</button>
            <button className="btn btn-primary btn-sm" onClick={save} disabled={saving}>
              {saving ? 'Saving…' : 'Save profile'}
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
