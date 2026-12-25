import { useState } from 'react'
import { api } from '../lib/api'
import { dateTimeLong } from '../lib/format'
import type { Invite } from '../lib/types'
import { Button, Dialog, Input, Note, Select, useAction } from '../ui'

export interface When { starts_at: string | null; late_minutes: number; timezone: string; expires_in_days: number }
const zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone
const local = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
const nextHour = () => { const d = new Date(Date.now() + 25 * 3600_000); d.setMinutes(0, 0, 0); return local(d) }

/** Any time within some days, or one fixed time. Times are typed in the recruiter's own zone and stored as moments. */
export function useWhen(from?: Invite | null) {
  const [fixed, setFixed] = useState(Boolean(from?.starts_at))
  const [at, setAt] = useState(() => (from?.starts_at ? local(new Date(from.starts_at)) : nextHour()))
  const [late, setLate] = useState(String(from?.late_minutes ?? 15))
  // a change keeps the days that are left, unless somebody picks others
  const [remaining] = useState(() => (from && !from.starts_at ? Math.max(1, Math.ceil((Date.parse(from.expires_at) - Date.now()) / 86_400_000)) : 0))
  const [days, setDays] = useState(String(remaining || 7))
  const value: When = { starts_at: fixed && at ? new Date(at).toISOString() : null, late_minutes: Number(late), timezone: zone(), expires_in_days: Number(days) }
  return { fixed, setFixed, at, setAt, late, setLate, days, setDays, remaining, value }
}

export function WhenFields({ w, error }: { w: ReturnType<typeof useWhen>; error?: string }) {
  return (
    <fieldset className="when"><legend className="label">When can it take place?</legend>
      <div className="views" role="group" aria-label="Kind of appointment"><button type="button" aria-pressed={!w.fixed} onClick={() => w.setFixed(false)}>Any time</button><button type="button" aria-pressed={w.fixed} onClick={() => w.setFixed(true)}>Fixed time</button></div>
      {w.fixed ? (
        <><div className="two">
          <Input label="Date and time" type="datetime-local" required min={local(new Date())} value={w.at} onChange={(e) => w.setAt(e.target.value)} error={error} />
          <Select label="May be late by" options={[['0', 'Not at all'], ['5', '5 minutes'], ['10', '10 minutes'], ['15', '15 minutes'], ['30', '30 minutes'], ['60', '1 hour']]} value={w.late} onChange={(e) => w.setLate(e.target.value)} />
        </div>
        <p className="hint">In your time zone, {zone()}. Candidates see it in theirs. They can come in 15 minutes before to check their camera, and the interview does not start earlier.</p></>
      ) : <Select label="Link valid for" options={[...(w.remaining && !['3', '7', '14', '30'].includes(String(w.remaining)) ? [[String(w.remaining), `${w.remaining} more ${w.remaining === 1 ? 'day' : 'days'}, as now`] as [string, string]] : []), ['3', '3 days'], ['7', '7 days'], ['14', '14 days'], ['30', '30 days']]} value={w.days} onChange={(e) => w.setDays(e.target.value)} />}
    </fieldset>
  )
}

export function Reschedule({ invite, mail, onClose }: { invite: Invite; mail?: boolean; onClose: () => void }) {
  const w = useWhen(invite)
  const { run, busy, error, field } = useAction(['invites'])
  const [untold, setUntold] = useState(false)
  const writes = mail && invite.emailed_at && invite.email_status !== 'failed'
  if (untold) return <Dialog open onClose={onClose} title="The new time is saved" description={`${invite.candidate_name} has had enough letters from us for now, so please tell them the new time yourself. Their link stays the same.`}><div className="actions"><Button kind="ink" onClick={onClose}>Done</Button></div></Dialog>
  return (
    <Dialog open onClose={onClose} title={`Change the time for ${invite.candidate_name}`} description={invite.starts_at ? `Now: ${dateTimeLong(invite.starts_at)}` : 'Now: any time while the link is valid'}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); void run(() => api.post<{ candidate_told: boolean }>(`/api/invites/${invite.id}/reschedule/`, w.value), 'Time changed').then((r) => { if (r && writes && !r.candidate_told) setUntold(true); else if (r) onClose() }) }}>
        <WhenFields w={w} error={field('starts_at')} />
        <p className="hint">The link stays the same.{writes ? ' We e-mail the new time to the candidate.' : ' Tell the candidate about the new time yourself.'}</p>
        {error && !field('starts_at') && <Note tone="bad">{error.message}</Note>}
        <div className="actions"><Button type="submit" kind="ink" busy={busy}>Save the time</Button><Button kind="plain" onClick={onClose}>Cancel</Button></div>
      </form>
    </Dialog>
  )
}
