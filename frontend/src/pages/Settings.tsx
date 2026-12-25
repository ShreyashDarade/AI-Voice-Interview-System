import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, request } from '../lib/api'
import { dateTime, POLICIES } from '../lib/format'
import { useMe } from '../lib/session'
import { AiKeys } from './AiKeys'
import { ChangePassword, CloseSpace } from './Account'
import { AtsConnections } from './AtsConnections'
import type { Role } from '../lib/types'
import { Link } from 'react-router'
import { AskButton, Button, CopyField, Dialog, Failed, Input, Loading, Note, onSubmit, Select, Tag, useAction, useTitle } from '../ui'

interface Org { name: string; default_policy: string; evidence_retention_days: number | null; webhook_url: string; api_key_prefix: string }
interface Members { members: { id: number; email: string; role: Role; you: boolean }[]; invites: { id: string; email: string; role: Role; expires_at: string }[] }
interface Hooks { deliveries: { id: string; event_type: string; status: string; attempts: number; last_error: string; created_at: string }[] }

const ROLES: [Role, string][] = [['owner', 'Owner'], ['recruiter', 'Recruiter'], ['reviewer', 'Reviewer']]
const ROLE_HINT = 'Owners manage everything. Recruiters run jobs and invitations. Reviewers read interviews and decide.'

export default function Settings() {
  useTitle('Settings')
  const me = useMe()
  const owner = me.data?.organisation?.role === 'owner'
  return (
    <div className="settings">
      <div className="page-head"><h1>Settings</h1></div>
      {!owner && <Note>Only owners can change how {me.data?.organisation?.name ?? 'the team'} works. Your password and your own access are yours to change.</Note>}
      <Organisation owner={owner} />
      <Team owner={owner} />
      <ChangePassword />
      {owner && <><section><h2>AI keys and models</h2><AiKeys /></section><section><h2>Applicant tracking system</h2><AtsConnections /></section><Integration /><Audit /></>}
      <CloseSpace />
    </div>
  )
}

function Organisation({ owner }: { owner: boolean }) {
  const q = useQuery({ queryKey: ['org'], queryFn: () => api.get<Org>('/api/organisation/') })
  const { run, busy, error, field } = useAction(['org', 'me'])
  if (q.isPending) return <Loading />
  if (q.error) return <Failed error={q.error} />
  return (
    <section><h2>Organisation</h2>
      <form className="stack" onSubmit={onSubmit((d) => void run(() => api.patch('/api/organisation/', { name: d.name, default_policy: d.policy, evidence_retention_days: d.days ? Number(d.days) : null }), 'Settings saved'))}>
        <fieldset disabled={!owner} className="stack">
          <Input label="Name candidates see" name="name" defaultValue={q.data.name} required maxLength={120} error={field('name')} />
          <Select label="Interview rules for API interviews" name="policy" defaultValue={q.data.default_policy} options={Object.entries(POLICIES).map(([k, [n]]) => [k, n])} />
          <Input label="Delete interviews after (days)" name="days" type="number" min={1} max={730} defaultValue={q.data.evidence_retention_days ?? ''} hint="Leave empty for the server's default. Applies to new interviews." error={field('evidence_retention_days')} />
          {error && !Object.keys(error.fields).length && <Note tone="bad">{error.message}</Note>}
          {owner && <div><Button type="submit" busy={busy}>Save</Button></div>}
        </fieldset>
      </form>
    </section>
  )
}

function Team({ owner }: { owner: boolean }) {
  const me = useMe()
  const q = useQuery({ queryKey: ['members'], queryFn: () => api.get<Members>('/api/organisation/members/') })
  const { run, busy, error, field } = useAction(['members'])
  const [url, setUrl] = useState('')
  const [change, setChange] = useState<{ id: number; email: string; role: Role; you: boolean } | null>(null)
  if (q.isPending) return <Loading />
  if (q.error) return <Failed error={q.error} />
  return (
    <section><h2>People</h2>
      <div className="stack">
        <table className="table"><tbody>
          {q.data.members.map((m) => (
            <tr key={m.id}><td>{m.email}{m.you && ' (you)'}</td>
              <td>{owner ? <select className="input" aria-label={`Role of ${m.email}`} value={m.role} onChange={(e) => setChange({ ...m, role: e.target.value as Role })}>{ROLES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select> : ROLES.find((r) => r[0] === m.role)?.[1]}</td>
              <td>{owner && !m.you && <AskButton size="s" kind="plain" busy={busy} title={`Remove ${m.email}?`} text="They lose access at once. Decisions they recorded stay." yes="Remove" onYes={() => run(() => api.delete(`/api/organisation/members/${m.id}/`), 'Removed')}>Remove</AskButton>}</td></tr>
          ))}
          {q.data.invites.map((i) => <tr key={i.id}><td>{i.email}</td><td><Tag>Invited as {ROLES.find((r) => r[0] === i.role)?.[1].toLowerCase()}</Tag></td><td>{owner && <AskButton size="s" kind="plain" busy={busy} title={`Withdraw the invitation for ${i.email}?`} text="The join link stops working. You can create a new one at any time." yes="Withdraw" onYes={() => run(() => api.delete(`/api/organisation/members/invites/${i.id}/`), 'Invitation withdrawn')}>Withdraw</AskButton>}</td></tr>)}
        </tbody></table>
        {error && !Object.keys(error.fields).length && <Note tone="bad">{error.message}</Note>}
        {owner && <form className="inline" onSubmit={onSubmit((d) => void run(() => api.post<{ url: string }>('/api/organisation/members/', d)).then((r) => r && setUrl(r.url)))}>
          <Input label="Add a colleague" name="email" type="email" required error={field('email')} /><Select label="Role" name="role" defaultValue="recruiter" options={ROLES} /><Button type="submit" busy={busy}>Create join link</Button>
        </form>}
        {owner && <p className="hint">{ROLE_HINT}</p>}
        <Dialog open={change !== null} onClose={() => setChange(null)} title={change ? `Make ${change.you ? 'yourself' : change.email} ${ROLES.find((r) => r[0] === change.role)?.[1].toLowerCase()}?` : ''} description={change?.you ? 'You lose the rights of an owner at once. Only another owner can give them back.' : ROLE_HINT}>
          <div className="actions"><Button kind={change?.you ? 'red' : 'ink'} busy={busy} onClick={() => change && void run(() => api.patch(`/api/organisation/members/${change.id}/`, { role: change.role }), 'Role changed').then(() => setChange(null))}>Change role</Button><Button kind="plain" onClick={() => setChange(null)}>Cancel</Button></div>
        </Dialog>
        {url && <Note tone="good">Send this link to your colleague, and to nobody else: whoever opens it can join. It works once, for that e-mail address, {me.data?.features.email ? 'for 7 days' : 'for one day'}.<div style={{ marginTop: 10 }}><CopyField label="Join link" value={url} /></div></Note>}
      </div>
    </section>
  )
}

function Integration() {
  const org = useQuery({ queryKey: ['org'], queryFn: () => api.get<Org>('/api/organisation/') })
  const hooks = useQuery({ queryKey: ['hooks'], queryFn: () => api.get<Hooks>('/api/organisation/webhooks/'), refetchInterval: 10_000 })
  const { run, busy, error, field } = useAction(['org', 'hooks'])
  const [key, setKey] = useState('')
  const [asking, setAsking] = useState(false)
  const [secret, setSecret] = useState('')
  const signing = (fresh: boolean) => run(() => request<{ secret: string }>('PUT', '/api/organisation/webhooks/', { new: fresh }), fresh ? 'New secret made' : undefined).then((r) => { if (r) setSecret(r.secret) })
  if (org.isPending || hooks.isPending) return <Loading />
  if (org.error || hooks.error) return <Failed error={org.error ?? hooks.error} />
  return (
    <section><h2>Connect your own systems</h2>
      <div className="stack">
        <p className="muted">Let your own software invite candidates and collect results. <Link to="/app/developers">Read the guide for developers</Link></p>
        <div className="row between"><p>API key starting with <code>px_{org.data.api_key_prefix}</code></p><Button size="s" onClick={() => setAsking(true)}>Replace it</Button></div>
        {key && <Note tone="good">Your new key. It is shown only now.<div style={{ marginTop: 10 }}><CopyField label="API key" value={key} /></div></Note>}
        <form className="inline" onSubmit={onSubmit((d) => void run(() => api.patch('/api/organisation/', { webhook_url: d.url }), 'Address saved'))}>
          <Input label="Send events to" name="url" type="url" defaultValue={org.data.webhook_url} hint="An https address. Events are signed in the Standard Webhooks format." error={field('webhook_url')} />
          <Button type="submit" busy={busy}>Save</Button>
        </form>
        {error && !Object.keys(error.fields).length && <Note tone="bad">{error.message}</Note>}
        {org.data.webhook_url && <>{secret && <CopyField label="Signing secret" value={secret} />}<div className="actions"><Button size="s" onClick={() => void run(() => api.post('/api/organisation/webhooks/'), 'Test event sent')}>Send a test event</Button>
          {!secret && <Button size="s" kind="plain" busy={busy} onClick={() => void signing(false)}>Show the signing secret</Button>}
          <AskButton size="s" kind="plain" busy={busy} title="Make a new signing secret?" text="Events are signed with the new one at once. Your software refuses them until it knows it. Do this when somebody who knew the secret has left." yes="Make a new secret" onYes={() => signing(true)}>Replace the secret</AskButton></div></>}
        {hooks.data.deliveries.length > 0 && <div className="scroll-x"><table className="table"><thead><tr><th>Event</th><th>Result</th><th>Tries</th><th>When</th></tr></thead><tbody>
          {hooks.data.deliveries.slice(0, 10).map((d) => <tr key={d.id}><td>{d.event_type}</td><td><Tag tone={d.status === 'sent' ? 'good' : d.status === 'failed' ? 'bad' : 'plain'}>{d.status === 'sent' ? 'Delivered' : d.status === 'failed' ? 'Gave up' : 'Trying'}</Tag> {d.last_error && <span className="muted">{d.last_error}</span>}</td><td className="num">{d.attempts}</td><td className="num">{dateTime(d.created_at)}</td></tr>)}
        </tbody></table></div>}
      </div>
      <Dialog open={asking} onClose={() => setAsking(false)} title="Replace the API key?" description="The current key stops working at once. Anything that uses it needs the new one.">
        <div className="actions"><Button kind="red" busy={busy} onClick={() => void run(() => api.post<{ api_key: string }>('/api/organisation/api-key/')).then((r) => { if (r) setKey(r.api_key); setAsking(false) })}>Replace key</Button><Button kind="plain" onClick={() => setAsking(false)}>Keep the current one</Button></div>
      </Dialog>
    </section>
  )
}

interface Entry { id: number; at: string; actor: string; action: string; object_id: string }

function Audit() {
  const q = useInfiniteQuery({ queryKey: ['audit'], initialPageParam: 0, queryFn: ({ pageParam }) => api.get<Entry[]>(`/api/organisation/audit-log/${pageParam ? `?before=${pageParam}` : ''}`), getNextPageParam: (page) => (page.length === 100 ? page.at(-1)!.id : undefined) })
  const [all, setAll] = useState(false)
  const rows = q.data?.pages.flat() ?? []
  if (!rows.length) return null
  return <section><h2>Who did what</h2><div className="scroll-x"><table className="table"><tbody>{(all ? rows : rows.slice(0, 20)).map((r) => <tr key={r.id}><td>{r.action.replace('.', ' ').replaceAll('_', ' ')}</td><td>{r.actor}</td><td className="num">{dateTime(r.at)}</td></tr>)}</tbody></table>
    {(!all && rows.length > 20 || q.hasNextPage) && <p style={{ paddingTop: 14 }}><Button size="s" busy={q.isFetchingNextPage} onClick={() => { if (all) void q.fetchNextPage(); else setAll(true) }}>Show earlier entries</Button></p>}</div></section>
}
