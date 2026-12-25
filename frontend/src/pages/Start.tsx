import { ArrowLeftRight, ArrowRight, Building2, GraduationCap } from 'lucide-react'
import { useState } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router'
import { api } from '../lib/api'
import { useMe, useSignOut } from '../lib/session'
import type { Space } from '../lib/types'
import { Choice } from '../ui/Choice'
import { AskButton, Button, Dialog, Failed, Input, Loading, Mark, Note, onSubmit, useAction, useTitle } from '../ui'
import './app.css'
import './practice.css'

const HOME: Record<Space, string> = { company: '/app', practice: '/practice' }
const KINDS: { kind: Space; icon: typeof Building2; title: string; text: string }[] = [
  { kind: 'company', icon: Building2, title: 'Hiring team', text: 'Create jobs, invite candidates with a link, and review their interviews.' },
  { kind: 'practice', icon: GraduationCap, title: 'Student', text: 'Practise interviews with the AI and get feedback on every answer.' },
]

/** After signing in: which of the two do you need now? The same account can have both. */
export default function Start() {
  useTitle('Where do you want to go?')
  const me = useMe()
  const signOut = useSignOut()
  const [params] = useSearchParams()
  const [opening, setOpening] = useState<Space | null>(params.get('for') === 'practice' ? 'practice' : null)
  if (me.isPending) return <div style={{ padding: 40 }}><Loading /></div>
  if (me.error) return <div style={{ padding: 40 }}><Failed error={me.error} /></div>
  if (!me.data?.user) return <Navigate to={`/login?${params}`} replace />
  const { spaces, user } = me.data
  if (opening && spaces[opening]) { location.replace(HOME[opening]); return <div style={{ padding: 40 }}><Loading /></div> }
  // the two apps share a page but not their data: a full load keeps them apart
  const go = (k: Space) => { if (spaces[k]) location.assign(HOME[k]); else setOpening(k) }
  return (
    <div className="ways">
      <Link to="/" className="brand"><Mark />AI Voice Interview</Link>
      <main id="main">
        <Choice options={KINDS.map(({ kind, icon: Icon, title, text }) => ({ side: kind, content: (
          <button type="button" onClick={() => go(kind)}>
            <Icon size={26} aria-hidden /><strong>{title}</strong><span>{text}</span>
            <em>{spaces[kind] ? <>Open {spaces[kind].name}</> : 'Set up, takes a minute'}<ArrowRight size={17} aria-hidden /></em>
          </button>
        ) }))} foot={<><p>Signed in as {user.email}. <button type="button" className="linkish" onClick={() => void signOut()}>Sign out</button></p>{!spaces.company && !spaces.practice && <DeleteAccount />}</>}>
          <h1>Where do you want to go?</h1>
        </Choice>
      </main>
      <Open kind={opening} onClose={() => setOpening(null)} />
    </div>
  )
}

/** Only offered when no space is left, so that nobody deletes a team's interviews with their sign-in. */
function DeleteAccount() {
  const { run, busy, error } = useAction()
  return <>{error && <Note tone="bad">{error.message}</Note>}<p><AskButton kind="plain" size="s" busy={busy} title="Delete your account?" text="Your sign-in is deleted for good. You can create a new one with the same address later." yes="Delete my account" no="Keep it" onYes={() => run(async () => { await api.delete('/api/account/'); location.assign('/') })}>Delete my account</AskButton></p></>
}

function Open({ kind, onClose }: { kind: Space | null; onClose: () => void }) {
  const { run, busy, error, field } = useAction()
  const student = kind === 'practice'
  const open = (d: Record<string, string>) => void run(() => api.post('/api/organisations/', { ...d, kind })).then((r) => { if (r) location.assign(student ? '/practice' : '/app/setup') })
  return (
    <Dialog open={kind !== null} onClose={onClose} title={student ? 'Your practice space' : 'Your hiring team'} description={student ? 'Only you can see what happens in it.' : 'Colleagues can join later. If one of them has set it up already, ask them for a join link instead.'}>
      <form className="stack" onSubmit={onSubmit(open)}>
        {student ? <Input key="you" label="Your name" name="name" required minLength={2} maxLength={120} autoComplete="name" autoFocus hint="The interviewer greets you with it." error={field('name')} />
          : <Input key="org" label="Name of the company or team" name="name" required minLength={2} maxLength={120} autoComplete="organization" autoFocus hint="Candidates see it on their invitation." error={field('name')} />}
        {error && !field('name') && <Note tone="bad">{error.message}</Note>}
        <div className="actions"><Button type="submit" kind="ink" busy={busy}>Continue</Button><Button kind="plain" onClick={onClose}>Back</Button></div>
      </form>
    </Dialog>
  )
}

/** For the sidebar of both apps. */
export const SwitchSpace = () => <Link to="/start" className="switch"><ArrowLeftRight size={16} aria-hidden />Student or hiring team</Link>
