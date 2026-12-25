import { useQuery } from '@tanstack/react-query'
import { AudioLines, ExternalLink, KeyRound, RefreshCw, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { api, space } from '../lib/api'
import { dateTime, plural } from '../lib/format'
import type { AiState } from '../lib/types'
import { Password } from '../ui/Password'
import { AskButton, Button, Failed, Input, Loading, Note, onSubmit, Select, Tag, useAction } from '../ui'

const STATE = { ready: '', busy: 'busy', used_up: 'limit reached' }
export const useAi = () => useQuery({ queryKey: ['ai'], queryFn: () => api.get<AiState>('/api/organisation/ai/') })
const student = () => space() === 'practice'
const purposes = (): [string, string, 'voice' | 'text'][] => student() ? [['voice', 'Interviews you', 'voice'], ['scoring', 'Writes your feedback', 'text'], ['drafting', 'Writes the questions and reads your resume', 'text']]
  : [['voice', 'Talks to candidates', 'voice'], ['scoring', 'Drafts scorecards', 'text'], ['drafting', 'Drafts rubrics and fills resume gaps', 'text']]

/** Bring your own key: nothing can be chosen before a key was tried against each of its provider's models. */
export function AiKeys() {
  const q = useAi()
  if (q.isPending) return <Loading />
  if (q.error) return <Failed error={q.error} />
  return (
    <div className="stack">
      <AddKey state={q.data} />
      {q.data.keys.map((k) => <SavedKey key={k.provider} state={q.data} provider={k.provider} />)}
      {q.data.keys.length > 0 && <Choices state={q.data} />}
      {q.data.keys.length > 0 && <Usage state={q.data} />}
    </div>
  )
}

function AddKey({ state }: { state: AiState }) {
  const { run, busy, error, field } = useAction(['ai', 'me'])
  const [provider, setProvider] = useState(state.missing.includes('voice') ? 'google' : 'anthropic')
  const [round, setRound] = useState(0)
  const p = state.providers.find((x) => x.id === provider)!
  const seconds = useSeconds(busy)
  return (
    <form key={round} className="stack" onSubmit={onSubmit((d) => void run(() => api.post<AiState>('/api/organisation/ai/keys/', { provider, api_key: d.key }), 'Key saved').then((r) => r && setRound((n) => n + 1)))}>
      <fieldset disabled={busy}><legend className="label">Provider</legend>
        <div className="providers">
          {state.providers.map((x) => (
            <label key={x.id}><input type="radio" name="provider" value={x.id} checked={provider === x.id} onChange={() => setProvider(x.id)} />
              <span>{x.label}{x.voice && <small><AudioLines size={14} aria-hidden />Voice and text</small>}{!x.voice && <small>Text only</small>}</span></label>
          ))}
        </div>
      </fieldset>
      <div className="inline">
        <Password label={`${p.label} API key`} name="key" autoComplete="off" required error={field('api_key')} />
        <Button type="submit" kind="ink" busy={busy}><KeyRound size={17} aria-hidden />Check key</Button>
      </div>
      {busy ? <p className="hint" role="status">Trying the key on each {p.label} model, so only the ones that work are listed. {seconds} s</p>
        : <p className="hint"><a href={p.keys_url} target="_blank" rel="noreferrer">Get a key from {p.label} <ExternalLink size={14} aria-hidden style={{ display: 'inline' }} /></a>. It is stored encrypted, never shown again, and billed to your own account. No key? <Link to={space() === 'practice' ? '/practice/plans' : '/app/plans'}>Plans with AI included are coming soon.</Link></p>}
      {error && !field('api_key') && <Note tone="bad">{error.message}</Note>}
    </form>
  )
}

function useSeconds(on: boolean) {
  const [n, setN] = useState(0)
  useEffect(() => {
    if (!on) return
    const t0 = Date.now()
    const id = setInterval(() => setN(Math.round((Date.now() - t0) / 1000)), 500)
    return () => { clearInterval(id); setN(0) }
  }, [on])
  return n
}

function SavedKey({ state, provider }: { state: AiState; provider: string }) {
  const k = state.keys.find((x) => x.provider === provider)!
  const label = state.providers.find((x) => x.id === provider)!.label
  const { run, busy, error } = useAction(['ai', 'me'])
  return (
    <section className="key-card">
      <div className="row between">
        <h3>{label} <span className="muted">ending in {k.ends_with}</span></h3>
        <div className="actions">
          <Button size="s" kind="plain" busy={busy} onClick={() => void run(() => api.post(`/api/organisation/ai/keys/${provider}/`), 'Checked again')}><RefreshCw size={15} aria-hidden />Check again</Button>
          <AskButton size="s" kind="plain" disabled={busy} busy={busy} title={`Remove the ${label} key?`} text={state.keys.length > 1 ? 'Everything it does moves to your other keys, where they can do it.' : student() ? 'You cannot start a new round without a key. Earlier feedback stays.' : 'New interviews cannot start without a key. Candidates who open their link are told to come back later.'} yes="Remove key" onYes={() => run(() => api.delete(`/api/organisation/ai/keys/${provider}/`), 'Key removed')}><Trash2 size={15} aria-hidden />Remove</AskButton>
        </div>
      </div>
      {error && <Note tone="bad">{error.message}</Note>}
      {k.rejected_at && <Note tone="bad">{label} has not accepted this key since {dateTime(k.rejected_at)}. It is not used any more. Enter a new one above, or check it again.</Note>}
      <p className="hint">{plural(k.models.length, 'model')} can be used with this key.</p>
      {k.models.some((m) => m.status === 'used_up') && <Note tone="warn">Some models have used up what this key allows for now. Free keys allow only a few requests a day: use a paid one for real interviews.</Note>}
      <ul className="models">{k.models.map((m) => <li key={m.kind + m.id} data-kind={m.kind}>{m.kind === 'voice' && <AudioLines size={14} aria-label="Voice" />}{m.id.slice(provider.length + 1)}{STATE[m.status] && <em>{STATE[m.status]}</em>}</li>)}</ul>
    </section>
  )
}

const WHAT: Record<string, string> = { voice: 'Talking', scoring: 'Scorecards and feedback', drafting: 'Drafts and resumes' }

/** What the keys were used for, and a cap that protects their owner's bill. */
function Usage({ state }: { state: AiState }) {
  const { run, busy, error } = useAction(['ai'])
  const name = (id: string) => state.providers.find((p) => p.id === id)?.label ?? id
  const count = new Intl.NumberFormat()
  return (
    <section className="stack">
      <h3>Use in the last 30 days</h3>
      {state.usage.length === 0 ? <p className="muted">Your keys have not been used yet.</p> : (
        <div className="scroll-x"><table className="table usage"><thead><tr><th>For</th><th>Times</th><th>Amount</th></tr></thead>
          <tbody>{state.usage.map((u) => <tr key={u.provider + u.purpose}><td>{WHAT[u.purpose] ?? u.purpose}<br /><span className="muted">{name(u.provider)}</span></td><td className="num">{count.format(u.calls)}</td><td className="num">{u.purpose === 'voice' ? `${count.format(u.minutes)} min` : `${count.format(u.input_tokens + u.output_tokens)} tokens`}</td></tr>)}</tbody></table></div>
      )}
      <form key={state.daily_interview_minutes ?? 'none'} className="inline" onSubmit={onSubmit((d) => void run(() => api.patch('/api/organisation/ai/', { daily_interview_minutes: d.limit ? Number(d.limit) : null }), 'Limit saved'))}>
        <Input label="Most interview minutes a day" name="limit" type="number" min={5} max={100000} defaultValue={state.daily_interview_minutes ?? ''} placeholder="No limit" hint="No new interview starts beyond this, so nobody can run up your bill." />
        <Button type="submit" busy={busy}>Save limit</Button>
      </form>
      {error && <Note tone="bad">{error.message}</Note>}
    </section>
  )
}

function Choices({ state }: { state: AiState }) {
  const { run, busy, error } = useAction(['ai', 'me'])
  const models = state.keys.flatMap((k) => k.models)
  const name = (id: string) => state.providers.find((p) => p.id === id.split(':')[0])?.label
  return (
    <section className="stack">
      <h3>Which model does what</h3>
      {state.keys.length > 1 && (
        <div className="stack-s">
          <div className="views" role="group" aria-label="Run everything on">
            {state.keys.map((k) => {
              const kinds = new Set(k.models.map((m) => m.kind))
              const all = purposes().every(([id, , kind]) => !kinds.has(kind) || state.choices[id]?.startsWith(`${k.provider}:`))
              return <button key={k.provider} type="button" aria-pressed={all} disabled={busy} onClick={() => void run(() => api.patch('/api/organisation/ai/', { provider: k.provider }), 'Models changed')}>{name(`${k.provider}:`)}{!kinds.has('voice') && ' (text only)'}</button>
            })}
          </div>
          <p className="hint">Pick a provider to move everything it can do to it, or choose single models below. When a model is overloaded or out of quota, the next one takes over, also from your other provider.</p>
        </div>
      )}
      {purposes().map(([id, label, kind]) => {
        const list = models.filter((m) => m.kind === kind)
        return list.length ? (
          <Select key={id} label={label} value={state.choices[id]} disabled={busy} onChange={(e) => void run(() => api.patch('/api/organisation/ai/', { [id]: e.target.value }), 'Model changed')}
            options={list.map((m): [string, string] => [m.id, `${m.id.slice(m.id.indexOf(':') + 1)}, ${name(m.id)}${STATE[m.status] && ` (${STATE[m.status]} when checked)`}`])} />
        ) : <Note key={id} tone="warn">{label}: none of your keys can do this yet. {kind === 'voice' ? 'Add a Google Gemini or OpenAI key.' : 'Add any key that can write text.'}</Note>
      })}
      {error && <Note tone="bad">{error.message}</Note>}
    </section>
  )
}

export const AiReady = () => { const q = useAi(); return q.data && !q.data.missing.length ? <Tag tone="good">Ready for interviews</Tag> : null }
