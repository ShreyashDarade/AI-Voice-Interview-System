import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router'
import { api, auth } from '../lib/api'
import { useMe, useSignOut } from '../lib/session'
import { btn, Button, Input, Loading, Mark, Note, onSubmit, useAction, useTitle } from '../ui'
import './app.css'
import './practice.css'

function Frame({ title, lead, children }: { title: string; lead?: ReactNode; children: ReactNode }) {
  useTitle(title)
  return (
    <div className="auth">
      <Link to="/" className="brand"><Mark />AI Voice Interview</Link>
      <main id="main" className="stack">
        <div className="stack-s"><h1>{title}</h1>{lead && <p className="muted">{lead}</p>}</div>
        {children}
      </main>
    </div>
  )
}

/** Only paths inside this site, so a crafted link cannot send someone elsewhere after signing in. */
const safeNext = (n: string | null) => (n && /^\/(?!\/)/.test(n) ? n : '/app')

type Audience = 'company' | 'practice'
const audienceOf = (p: URLSearchParams): Audience => (p.get('for') === 'practice' ? 'practice' : 'company')

/** Who is this for? Both sides use the same sign-in; the choice decides the words here and which app opens after signing up. */
function Audiences() {
  const [params, setParams] = useSearchParams()
  const now = audienceOf(params)
  const pick = (a: Audience) => setParams((p) => { if (a === 'practice') p.set('for', a); else p.delete('for'); return p }, { replace: true })
  return <div className="views" role="group" aria-label="I am"><button type="button" aria-pressed={now === 'company'} onClick={() => pick('company')}>Hiring team</button><button type="button" aria-pressed={now === 'practice'} onClick={() => pick('practice')}>Student</button></div>
}

/** Someone already signed in has to choose: go on as they are, or make room for another account. */
function SignedIn({ email, kind }: { email: string; kind?: Audience }) {
  const client = useQueryClient()
  const [params] = useSearchParams()
  const { run, busy, error } = useAction()
  const next = params.get('next')
  const leave = () => void run(async () => { await auth.logout(); return true }).then((ok) => { if (ok) { client.removeQueries({ predicate: (q) => q.queryKey[0] !== 'me' }); void client.resetQueries({ queryKey: ['me'] }) } })
  return (
    <Frame title="You are already signed in" lead={<>This browser is signed in as <strong>{email}</strong>{kind && (kind === 'practice' ? ', a student account' : ', a hiring team account')}. To use a different account, sign out first.</>}>
      {error && <Note tone="bad">{error.message}</Note>}
      <div className="actions"><Button kind="ink" busy={busy} onClick={leave}>Use another account</Button><Link className={btn()} to={next ? safeNext(next) : '/app'}>Continue as {email}</Link></div>
    </Frame>
  )
}

function useEntered(fallback = '/app') {
  const client = useQueryClient()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [entering, setEntering] = useState(false)
  const enter = async () => {
    setEntering(true)
    await client.invalidateQueries({ queryKey: ['me'] })
    void navigate(params.get('next') ? safeNext(params.get('next')) : fallback)
  }
  return { enter, entering }
}

export function Login() {
  const { run, busy, error } = useAction()
  const { enter: entered, entering } = useEntered()
  const [params] = useSearchParams()
  const [verify, setVerify] = useState(false)
  const me = useMe()                             // also sets the CSRF cookie
  if (verify) return <CheckMail />
  if (me.data?.user && !busy && !entering) return <SignedIn email={me.data.user.email} kind={me.data.organisation?.kind} />
  return (
    <Frame title="Sign in" lead={audienceOf(params) === 'practice' ? 'Practise interviews and see your feedback.' : 'Run interviews and review candidates. Candidates with an invitation link do not need to sign in.'}>
      <Audiences />
      <form className="stack" onSubmit={onSubmit((d) => void run(() => auth.login(d.email!, d.password!)).then((r) => r === 'done' ? entered() : r && setVerify(true)))}>
        <Input label="E-mail" name="email" type="email" autoComplete="email" required autoFocus />
        <Input label="Password" name="password" type="password" autoComplete="current-password" required />
        {error && <Note tone="bad">{error.message}</Note>}
        <Button type="submit" kind="ink" busy={busy}>Sign in</Button>
      </form>
      <p className="row between"><Link to="/forgot-password">Forgot your password?</Link><Link to={`/signup?${params}`}>Create an account</Link></p>
    </Frame>
  )
}

export function Signup() {
  const { run, busy, error, field } = useAction()
  const [params] = useSearchParams()
  const student = audienceOf(params) === 'practice'
  const { enter: entered, entering } = useEntered(student ? '/welcome?for=practice' : '/welcome')
  const [verify, setVerify] = useState(false)
  const me = useMe()
  if (verify) return <CheckMail />
  if (me.data?.user && !busy && !entering) return <SignedIn email={me.data.user.email} kind={me.data.organisation?.kind} />
  return (
    <Frame title="Create an account" lead={student ? 'Practise with an AI interviewer and get feedback on every answer.' : 'For the people who run interviews. Candidates with an invitation link do not need one.'}>
      <Audiences />
      <form className="stack" onSubmit={onSubmit((d) => void run(() => auth.signup(d.email!, d.password!)).then((r) => r === 'done' ? entered() : r && setVerify(true)))}>
        <Input label={student ? 'E-mail' : 'Work e-mail'} name="email" type="email" autoComplete="email" required autoFocus error={field('email')} />
        <Input label="Password" name="password" type="password" autoComplete="new-password" required minLength={10} hint="At least 10 characters" error={field('password')} />
        {error && !Object.keys(error.fields).length && <Note tone="bad">{error.message}</Note>}
        <Button type="submit" kind="ink" busy={busy}>Create account</Button>
      </form>
      <p>Already have one? <Link to={`/login?${params}`}>Sign in</Link></p>
    </Frame>
  )
}

const CheckMail = () => <Frame title="Confirm your e-mail address" lead="We sent you a message with a link. Open it to finish; you can close this page." ><span /></Frame>

export function Forgot() {
  const { run, busy, error } = useAction()
  const me = useMe()
  const [sent, setSent] = useState(false)
  if (sent) return <Frame title="Look in your inbox" lead="If there is an account for that address, a link to set a new password is on its way."><Link to="/login">Back to sign in</Link></Frame>
  return (
    <Frame title="Reset your password" lead="We send a link to your e-mail address.">
      {me.data && !me.data.features.email && <Note tone="warn">This server cannot send e-mail yet. Ask your administrator to reset the password.</Note>}
      <form className="stack" onSubmit={onSubmit((d) => void run(() => auth.requestReset(d.email!)).then((r) => r && setSent(true)))}>
        <Input label="E-mail" name="email" type="email" autoComplete="email" required autoFocus />
        {error && <Note tone="bad">{error.message}</Note>}
        <Button type="submit" kind="ink" busy={busy} disabled={me.data && !me.data.features.email}>Send the link</Button>
      </form>
    </Frame>
  )
}

export function Reset() {
  const { key = '' } = useParams()
  const { run, busy, error } = useAction()
  const navigate = useNavigate()
  useMe()
  return (
    <Frame title="Choose a new password">
      <form className="stack" onSubmit={onSubmit((d) => void run(() => auth.reset(key, d.password!), 'Password changed').then((r) => r && navigate('/login')))}>
        <Input label="New password" name="password" type="password" autoComplete="new-password" required minLength={10} hint="At least 10 characters" autoFocus />
        {error && <Note tone="bad">{error.message}</Note>}
        <Button type="submit" kind="ink" busy={busy}>Save password</Button>
      </form>
    </Frame>
  )
}

export function Verify() {
  const { key = '' } = useParams()
  const { run, error } = useAction()
  const { enter: entered } = useEntered()
  const started = useRef(false)
  const me = useMe()
  useEffect(() => {
    if (!me.isSuccess || started.current) return
    started.current = true
    void run(() => auth.verifyEmail(key)).then((r) => (r === 'done' ? entered() : undefined))
  })
  return <Frame title="Confirming your e-mail address">{error ? <Note tone="bad">{error.message} <Link to="/login">Sign in</Link> to get a new link.</Note> : <Loading label="One moment" />}</Frame>
}

export function Welcome() {
  const me = useMe()
  const { run, busy, error, field } = useAction(['me'])
  const [sent, setSent] = useState(false)
  const signOut = useSignOut()
  const [params] = useSearchParams()
  const [kind, setKind] = useState<Audience>(audienceOf(params))
  const student = kind === 'practice'
  if (me.isPending) return <Loading />
  if (!me.data?.user) return <Navigate to="/login" replace />
  if (me.data.organisation) return <Navigate to={me.data.organisation.kind === 'practice' ? '/practice' : sent ? '/app/setup' : '/app'} replace />
  return (
    <Frame title="What do you want to do?">
      <form className="stack" onSubmit={onSubmit((d) => { setSent(true); void run(() => api.post('/api/organisations/', { ...d, kind })) })}>
        <fieldset className="kinds"><legend className="sr">Kind of account</legend>
          <label><input type="radio" checked={!student} onChange={() => setKind('company')} /><span>Interview candidates<small>Create jobs, share links, review results</small></span></label>
          <label><input type="radio" checked={student} onChange={() => setKind('practice')} /><span>Practise for interviews<small>Talk to the interviewer and get feedback</small></span></label>
        </fieldset>
        {student ? <Input key="you" label="Your name" name="name" required minLength={2} maxLength={120} autoComplete="name" hint="The interviewer greets you with it." error={field('name')} />
          : <Input key="org" label="Organisation" name="name" required minLength={2} maxLength={120} autoComplete="organization" hint="Candidates see this name on their invitation. If a colleague already set it up, ask them for a join link instead." error={field('name')} />}
        {error && !field('name') && <Note tone="bad">{error.message}</Note>}
        <div className="actions"><Button type="submit" kind="ink" busy={busy}>Continue</Button><Button kind="plain" onClick={() => void signOut()}>Sign out</Button></div>
      </form>
    </Frame>
  )
}

export function Join() {
  const { token = '' } = useParams()
  const me = useMe()
  const { run, busy, error } = useAction(['me'])
  const navigate = useNavigate()
  const signOut = useSignOut()
  const next = encodeURIComponent(`/join/${token}`)
  return (
    <Frame title="Join your team" lead={me.data?.user ? `You are signed in as ${me.data.user.email}.` : 'Sign in or create an account with the address the invitation was sent to.'}>
      {me.isPending ? <Loading /> : me.data?.user ? (
        <div className="actions">
          <Button kind="ink" busy={busy} onClick={() => void run(() => api.post<{ name: string }>(`/api/join/${token}/`)).then((r) => r && navigate('/app'))}>Join</Button>
          <Button kind="plain" onClick={() => void signOut()}>Use another account</Button>
        </div>
      ) : <div className="actions"><Link className={btn('ink')} to={`/signup?next=${next}`}>Create an account</Link><Link className={btn()} to={`/login?next=${next}`}>Sign in</Link></div>}
      {error && <Note tone="bad">{error.message}</Note>}
    </Frame>
  )
}
