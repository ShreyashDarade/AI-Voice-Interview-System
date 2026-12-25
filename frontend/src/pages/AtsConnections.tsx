import { useQuery } from '@tanstack/react-query'
import { Link2, Unplug } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { api, request } from '../lib/api'
import { dateTime } from '../lib/format'
import { useMe } from '../lib/session'
import { AskButton, Button, Checkbox, CopyField, Dialog, Failed, Input, Loading, Note, onSubmit, Select, Tag, useAction } from '../ui'

interface Provider {
  provider: string; name: string; connected: boolean; status: 'connected' | 'error' | 'disconnected'; last_sync_at: string | null; last_error: string
  has_webhook_secret: boolean; webhook_url: string | null; fields: { name: string; label: string; required: boolean; secret: boolean; help: string }[]
}
export const useAts = () => useQuery({ queryKey: ['ats'], queryFn: () => api.get<{ providers: Provider[] }>('/api/integrations/') })

/** Settings: one card per system. The form is described by the server, because each vendor asks for something else. */
export function AtsConnections() {
  const q = useAts()
  const { run, busy, error, field } = useAction(['ats'])
  const [open, setOpen] = useState<Provider | null>(null)
  const off = useAction(['ats'])
  const [leaving, setLeaving] = useState('')
  if (q.isPending) return <Loading />
  if (q.error) return <Failed error={q.error} />
  return (
    <div className="stack">
      <p className="muted">Import jobs and candidates, and get scores and decisions written back to the candidate's record. Integrity observations are never sent.</p>
      <ul className="ats">
        {q.data.providers.map((p) => (
          <li key={p.provider}>
            <div className="row between"><h3>{p.name}</h3>{p.connected && <Tag tone={p.status === 'error' ? 'bad' : 'good'}>{p.status === 'error' ? 'Problem' : 'Connected'}</Tag>}</div>
            {p.last_error && <p className="error">{p.last_error}</p>}
            {p.last_sync_at && <p className="hint">Last exchange {dateTime(p.last_sync_at)}</p>}
            {p.connected && p.webhook_url && <CopyField label={`Webhook address for ${p.name}`} value={p.webhook_url} />}
            <div className="actions">
              <Button size="s" onClick={() => setOpen(p)}><Link2 size={16} aria-hidden />{p.connected ? 'Change access' : 'Connect'}</Button>
              {p.connected && <AskButton size="s" kind="plain" busy={off.busy} title={`Disconnect ${p.name}?`} text="The saved access is deleted. New candidates are not imported any more, and results are not sent there. Jobs and interviews stay here." yes="Disconnect" onYes={() => { setLeaving(p.provider); return off.run(() => api.delete(`/api/integrations/${p.provider}/`), `${p.name} disconnected`) }}><Unplug size={16} aria-hidden />Disconnect</AskButton>}
            </div>
            {off.error && leaving === p.provider && <Note tone="bad">{p.name} is still connected. {off.error.message}</Note>}
          </li>
        ))}
      </ul>
      <Dialog open={Boolean(open)} onClose={() => setOpen(null)} title={`Connect ${open?.name}`} description="The access is tried with the vendor before it is saved, and stored encrypted.">
        {open && <form className="stack" onSubmit={onSubmit((d) => void run(() => request<Provider>('PUT', `/api/integrations/${open.provider}/`, Object.fromEntries(Object.entries(d).filter(([, v]) => v))), `${open.name} connected`).then((r) => r && setOpen(null)))}>
          {open.fields.map((f) => <Input key={f.name} label={f.required ? f.label : `${f.label} (optional)`} name={f.name} type={f.secret ? 'password' : 'text'} autoComplete="off" required={f.required} hint={f.help || undefined} error={field(f.name)} />)}
          {error && !Object.keys(error.fields).length && <Note tone="bad">{error.message}</Note>}
          <Button type="submit" kind="ink" busy={busy}>Connect</Button>
        </form>}
      </Dialog>
    </div>
  )
}

interface Pushed { id: string; provider: string; push_status: 'none' | 'pending' | 'sent' | 'failed'; push_error: string; pushed_at: string | null }
const PUSH = { none: 'The result is sent when there is a score or a decision', pending: 'The result is on its way', sent: 'Result sent', failed: 'The result could not be sent' }

/** Interview page: did the score and decision arrive in the system the candidate came from? */
export function ResultSent({ interview }: { interview: string }) {
  const q = useQuery({ queryKey: ['ats', 'pushed', interview], queryFn: () => api.get<{ results: Pushed[] }>(`/api/integrations/candidates/?interview=${interview}`), refetchInterval: (s) => (s.state.data?.results[0]?.push_status === 'pending' ? 4000 : false) })
  const { run, busy, error } = useAction(['ats'])
  const p = q.data?.results[0]
  if (!p) return null
  return (
    <section className="stack-s"><h2 style={{ textTransform: 'capitalize' }}>{p.provider}</h2>
      <Note tone={p.push_status === 'failed' ? 'bad' : p.push_status === 'sent' ? 'good' : 'plain'}>{PUSH[p.push_status]}{p.pushed_at && p.push_status === 'sent' && `, ${dateTime(p.pushed_at)}`}{p.push_error && `: ${p.push_error}`}.{' '}
        {(p.push_status === 'failed' || p.push_status === 'sent') && <Button size="s" busy={busy} onClick={() => void run(() => api.post(`/api/integrations/candidates/${p.id}/push/`), 'Sending again')}>Send again</Button>}</Note>
      {error && <Note tone="bad">{error.message}</Note>}
    </section>
  )
}

interface VendorJob { id: string; title: string; job: string | null }

/** Jobs page: bring an open job over as a draft. */
export function ImportJob() {
  const ats = useAts()
  const on = ats.data?.providers.filter((p) => p.connected) ?? []
  const [provider, setProvider] = useState('')
  const jobs = useQuery({ queryKey: ['ats', provider, 'jobs'], queryFn: () => api.get<{ results: VendorJob[] }>(`/api/integrations/${provider}/jobs/`), enabled: Boolean(provider), staleTime: 60_000 })
  const { run, busy, error } = useAction(['jobs', 'ats'])
  if (!on.length) return null
  return (
    <>
      {on.map((p) => <Button key={p.provider} onClick={() => setProvider(p.provider)}>Import from {p.name}</Button>)}
      <Dialog open={Boolean(provider)} onClose={() => setProvider('')} title="Import a job" description="It arrives as a draft. Add what to score and what to ask, then open it.">
        {jobs.isPending ? <Loading label="Asking for your open jobs" /> : jobs.error ? <Failed error={jobs.error} /> : !jobs.data.results.length ? <p className="muted">There are no open jobs.</p> : (
          <ul className="pick">{jobs.data.results.map((j) => <li key={j.id}><span>{j.title}</span>{j.job ? <Link to={`/app/jobs/${j.job}`}>Open</Link> : <Button size="s" busy={busy} onClick={() => void run(() => api.post(`/api/integrations/${provider}/jobs/`, { external_job_id: j.id }), 'Job imported')}>Import</Button>}</li>)}</ul>
        )}
        {error && <Note tone="bad">{error.message}</Note>}
      </Dialog>
    </>
  )
}

interface JobLink {
  id: string; provider: string; external_job_title: string; stage_name: string; import_status: 'idle' | 'queued' | 'running' | 'done' | 'failed'
  import_summary: { found?: number; invited?: number; already_invited?: number; skipped?: number; skipped_people?: { name: string; reason: string }[]; emails_queued?: boolean; error?: string }
  auto_import: boolean; stage_id: string; send_email: boolean; invite_days: number
}

/** Job page: invite everyone who is at a chosen stage in the connected system. */
export function ImportCandidates({ job }: { job: string }) {
  const links = useQuery({ queryKey: ['ats', 'links', job], queryFn: () => api.get<{ results: JobLink[] }>(`/api/integrations/job-links/?job=${job}`), refetchInterval: (q) => (q.state.data?.results.some((l) => ['queued', 'running'].includes(l.import_status)) ? 2000 : false) })
  const link = links.data?.results[0]
  const [open, setOpen] = useState(false)
  // until somebody chooses, the dialog shows what is saved
  const [picked, setStage] = useState<string | null>(null)
  const [wanted, setAuto] = useState<boolean | null>(null)
  const [mailing, setSend] = useState<boolean | null>(null)
  const [lasting, setDays] = useState<string | null>(null)
  const stage = picked ?? link?.stage_id ?? '', auto = wanted ?? link?.auto_import ?? false
  const send = mailing ?? link?.send_email ?? true, days = lasting ?? String(link?.invite_days ?? 7)
  const mail = useMe().data?.features.email
  const stages = useQuery({ queryKey: ['ats', 'stages', link?.id], queryFn: () => api.get<{ results: { id: string; name: string }[] }>(`/api/integrations/job-links/${link!.id}/stages/`), enabled: open && Boolean(link) })
  const people = useQuery({ queryKey: ['ats', 'preview', link?.id, stage], queryFn: () => api.get<{ results: { application_id: string; name: string; email: string; already_invited: boolean }[] }>(`/api/integrations/job-links/${link!.id}/preview/?stage_id=${encodeURIComponent(stage)}`), enabled: open && Boolean(stage) })
  const { run, busy, error } = useAction(['ats', 'invites', 'jobs'])
  if (!link) return null
  const s = link.import_summary, fresh = people.data?.results.filter((p) => !p.already_invited).length ?? 0
  const unchanged = auto === link.auto_import && stage === link.stage_id && send === link.send_email && Number(days) === link.invite_days
  return (
    <div className="key-card">
      <div className="row between"><p>Linked to <strong>{link.external_job_title}</strong>{link.auto_import && link.stage_name && `. New people at “${link.stage_name}” are invited automatically.`}</p><Button size="s" onClick={() => setOpen(true)}>Import candidates</Button></div>
      {['queued', 'running'].includes(link.import_status) && <p className="hint" role="status">Importing</p>}
      {link.import_status === 'done' && <p className="hint">{s.invited} invited, {s.already_invited} already there, {s.skipped} skipped.{s.emails_queued === false && (mail ? ' Nothing was e-mailed. “New link” below makes a link for one person, and e-mails it to them.' : ' E-mail is off on this server: use “New link” below for each person and send it yourself.')}</p>}
      {link.import_status === 'failed' && <Note tone="bad">{s.error}</Note>}
      <Dialog open={open} onClose={() => setOpen(false)} title="Import candidates" description="Everyone at the stage gets an invitation. Nobody is invited twice.">
        <div className="stack">
          {stages.isPending ? <Loading label="Asking for the stages" /> : stages.error ? <Failed error={stages.error} /> : (
            <label className="field"><span className="label">Stage</span><select className="input" value={stage} onChange={(e) => setStage(e.target.value)}><option value="">Choose a stage</option>{stages.data.results.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
          )}
          {people.error ? <Failed error={people.error} /> : people.data && <ul className="pick">{people.data.results.map((p) => <li key={p.application_id}><span>{p.name}<br /><small className="muted">{p.email}</small></span>{p.already_invited && <Tag>Invited</Tag>}</li>)}</ul>}
          <label className="check"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /><span>Also invite people who reach this stage later</span></label>
          {mail ? <Checkbox checked={send} onChange={(e) => setSend(e.target.checked)}>E-mail the invitation to each person</Checkbox>
            : <p className="hint">E-mail is not set up on this server. After the import, make each person a link with “New link” and send it yourself.</p>}
          <Select label="Links valid for" options={[...(['3', '7', '14', '30'].includes(String(link.invite_days)) ? [] : [[String(link.invite_days), `${link.invite_days} days`] as [string, string]]), ['3', '3 days'], ['7', '7 days'], ['14', '14 days'], ['30', '30 days']]} value={days} onChange={(e) => setDays(e.target.value)} />
          {error && <Note tone="bad">{error.message}</Note>}
          <Button kind="ink" busy={busy} disabled={!stage || (!fresh && unchanged)} onClick={() => void run(() => api.post(`/api/integrations/job-links/${link.id}/import/`, { stage_id: stage, auto_import: auto, send_email: send, expires_in_days: Number(days) })).then((r) => { if (r) { setOpen(false); setStage(null); setAuto(null); setSend(null); setDays(null) } })}>{fresh ? `Invite ${fresh}` : 'Save'}</Button>
        </div>
      </Dialog>
    </div>
  )
}
