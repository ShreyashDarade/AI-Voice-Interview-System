import { useState } from 'react'
import { useNavigate } from 'react-router'
import { api, auth } from '../lib/api'
import { useMe } from '../lib/session'
import { Button, Dialog, Input, Note, onSubmit, useAction, useTitle } from '../ui'
import { goodPassword, NewPassword, Password } from '../ui/Password'

/** The student's own page; hiring teams find the same parts in their settings. */
export default function PracticeAccount() {
  useTitle('Account')
  return <div className="settings"><div className="page-head"><h1>Account</h1></div><ChangePassword /><CloseSpace /></div>
}

export function ChangePassword() {
  const { run, busy, error, field } = useAction()
  const [word, setWord] = useState('')
  const [again, setAgain] = useState('')
  const [round, setRound] = useState(0)
  return (
    <section><h2>Your password</h2>
      <form key={round} className="stack" onSubmit={onSubmit((d) => void run(() => auth.changePassword(d.now!, word), 'Password changed').then((r) => { if (r) { setWord(''); setAgain(''); setRound(round + 1) } }))}>
        <Password label="Current password" name="now" autoComplete="current-password" required error={field('current_password')} />
        <NewPassword label="New password" value={word} again={again} onValue={setWord} onAgain={setAgain} error={field('new_password')} />
        {error && !Object.keys(error.fields).length && <Note tone="bad">{error.message}</Note>}
        <div><Button type="submit" busy={busy} disabled={!goodPassword(word) || word !== again}>Change password</Button></div>
      </form>
    </section>
  )
}

/** Leave a team, or delete the space for good. Its name is typed as a check. */
export function CloseSpace() {
  const me = useMe()
  const { run, busy, error } = useAction()
  const navigate = useNavigate()
  const [asking, setAsking] = useState<'leave' | 'delete' | null>(null)
  const [typed, setTyped] = useState('')
  const org = me.data?.organisation
  if (!org) return null
  const practice = org.kind === 'practice'
  const gone = () => { void navigate('/start'); location.assign('/start') }
  return (
    <section><h2>{practice ? 'Delete your practice space' : org.role === 'owner' ? 'Leave or delete' : 'Leave the team'}</h2>
      <div className="stack">
        <p className="muted">{practice ? 'Your rounds, recordings, resume and AI key are deleted for good.' : org.role !== 'owner' ? 'This takes away your own access only. Decisions you recorded stay.' : 'Leaving takes away your own access only. Deleting removes the space for everybody: jobs, interviews, recordings, keys and links.'}</p>
        <div className="actions">
          {!practice && <Button onClick={() => setAsking('leave')}>Leave {org.name}</Button>}
          {org.role === 'owner' && <Button kind="red" onClick={() => setAsking('delete')}>Delete {practice ? 'my practice space' : org.name}</Button>}
        </div>
      </div>
      <Dialog open={asking === 'leave'} onClose={() => setAsking(null)} title={`Leave ${org.name}?`} description="You can only come back with a new invitation.">
        {error && <Note tone="bad">{error.message}</Note>}
        <div className="actions"><Button kind="red" busy={busy} onClick={() => void run(() => api.post('/api/organisation/leave/')).then((r) => r !== undefined && gone())}>Leave</Button><Button kind="plain" onClick={() => setAsking(null)}>Stay</Button></div>
      </Dialog>
      <Dialog open={asking === 'delete'} onClose={() => { setAsking(null); setTyped('') }} title={`Delete ${org.name}?`} description="Everything in it is deleted for good. Nobody can bring it back.">
        <form className="stack" onSubmit={(e) => { e.preventDefault(); void run(() => api.delete('/api/organisation/', { name: typed })).then((r) => r !== undefined && gone()) }}>
          <Input label={`Type “${org.name}” to confirm`} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" required />
          {error && <Note tone="bad">{error.message}</Note>}
          <div className="actions"><Button type="submit" kind="red" busy={busy} disabled={typed !== org.name}>Delete everything</Button><Button kind="plain" onClick={() => { setAsking(null); setTyped('') }}>Keep it</Button></div>
        </form>
      </Dialog>
    </section>
  )
}
