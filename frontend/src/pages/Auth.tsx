import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router'
import { api, auth, part } from '../lib/api'
import { useMe, useSignOut } from '../lib/session'
import { btn, Button, Input, Loading, Mark, Note, onSubmit, useAction, useTitle } from '../ui'
import './app.css'
import { goodPassword, NewPassword, Password } from '../ui/Password'
import { SocialSignIn } from './SocialSignIn'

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
const safeNext = (n: string | null) => {
  const u = n ? new URL(n, location.origin) : null       // read the way a browser reads it: tabs and backslashes included
  return u && u.origin === location.origin && n!.startsWith('/') ? u.pathname + u.search + u.hash : '/start'
}

/** Where somebody was going before they had to confirm their address. The link in the letter opens a new page, which reads it here. */
const LATER = 'after-confirming'
const remember = (next: string | null) => { if (next) localStorage.setItem(LATER, safeNext(next)) }
const remembered = () => { const n = localStorage.getItem(LATER); localStorage.removeItem(LATER); return n }

function useEntered() {
  const client = useQueryClient()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [entering, setEntering] = useState(false)
  const enter = async () => {
    setEntering(true)
    await client.invalidateQueries({ queryKey: ['me'] })
    void navigate(params.get('next') ? safeNext(params.get('next')) : `/start?${params}`)
  }
  return { enter, entering }
}

export function Login() {
  const { run, busy, error } = useAction()
  const { enter: entered, entering } = useEntered()
  const [params] = useSearchParams()
  const [verify, setVerify] = useState(false)
  const me = useMe()                             // also sets the CSRF cookie
  if (verify) return <CheckMail next={params.get('next')} />
  if (me.data?.user && !busy && !entering) return <Navigate to={params.get('next') ? safeNext(params.get('next')) : `/start?${params}`} replace />
  return (
    <Frame title="Sign in" lead="One account for hiring teams and for students. Candidates with an invitation link do not need one.">
      {params.get('confirmed') && <Note tone="good">Your e-mail address is confirmed. Sign in to go on.</Note>}
      <form className="stack" onSubmit={onSubmit((d) => void run(() => auth.login(d.email!, d.password!)).then((r) => r === 'done' ? entered() : r && setVerify(true)))}>
        <Input label="E-mail" name="email" type="email" autoComplete="email" required autoFocus />
        <Password label="Password" name="password" autoComplete="current-password" required />
        {error && <Note tone="bad">{error.message}</Note>}
        <Button type="submit" kind="ink" busy={busy}>Sign in</Button>
      </form>
      <SocialSignIn />
      <p className="row between"><Link to="/forgot-password">Forgot your password?</Link><Link to={`/signup?${params}`}>Create an account</Link></p>
    </Frame>
  )
}

export function Signup() {
  const { run, busy, error, field } = useAction()
  const [params] = useSearchParams()
  const { enter: entered, entering } = useEntered()
  const [verify, setVerify] = useState(false)
  const me = useMe()
  const [word, setWord] = useState('')
  const [again, setAgain] = useState('')
  if (verify) return <CheckMail next={params.get('next')} />
  if (me.data?.user && !busy && !entering) return <Navigate to={params.get('next') ? safeNext(params.get('next')) : `/start?${params}`} replace />
  return (
    <Frame title="Create an account" lead="For hiring teams and for students. You choose what you need in the next step. Candidates with an invitation link do not need an account.">
      <form className="stack" onSubmit={onSubmit((d) => void run(() => auth.signup(d.email!, d.password!)).then((r) => r === 'done' ? entered() : r && setVerify(true)))}>
        <Input label="E-mail" name="email" type="email" autoComplete="email" required autoFocus error={field('email')} />
        <NewPassword value={word} again={again} onValue={setWord} onAgain={setAgain} error={field('password')} />
        {error && !Object.keys(error.fields).length && <Note tone="bad">{error.message}</Note>}
        <Button type="submit" kind="ink" busy={busy} disabled={!goodPassword(word) || word !== again}>Create account</Button>
      </form>
      <SocialSignIn />
      <p>Already have one? <Link to={`/login?${params}`}>Sign in</Link></p>
    </Frame>
  )
}

function CheckMail({ next }: { next: string | null }) {
  useEffect(() => remember(next), [next])
  return <Frame title="Confirm your e-mail address" lead="We sent you a message with a link. Open it to finish; you can close this page."><p className="muted">Nothing there after a few minutes? Look in the spam folder, or <Link to={`/login${next ? `?next=${encodeURIComponent(next)}` : ''}`}>sign in</Link> to get a new message.</p></Frame>
}

export function Forgot() {
  const { run, busy, error } = useAction()
  const me = useMe()
  const [sent, setSent] = useState('')
  const [link, setLink] = useState<string | null>(null)
  const features = me.data?.features
  const ask = (email: string) => void run(async () => {
    await auth.requestReset(email)
    if (features?.test_mail) setLink((await api.get<{ link: string | null }>(`/api/test-mail/?email=${encodeURIComponent(email)}`)).link)
    return true
  }).then((r) => r && setSent(email))
  if (sent) return (
    <Frame title="Look in your inbox" lead={`If there is an account for ${sent}, a link to set a new password is on its way.`}>
      {features?.test_mail && <Note tone="warn"><strong>Test computer:</strong> no real e-mail is sent here. {link ? <>This is the link from the message: <a href={link}>Choose a new password</a></> : 'No message was written, because there is no account with this address.'}</Note>}
      <Link to="/login">Back to sign in</Link>
    </Frame>
  )
  const off = features && !features.email && !features.test_mail
  return (
    <Frame title="Reset your password" lead="We send a link to your e-mail address.">
      {off && <Note tone="warn">This server cannot send e-mail yet. Ask your administrator to reset the password.</Note>}
      <form className="stack" onSubmit={onSubmit((d) => ask(d.email!))}>
        <Input label="E-mail" name="email" type="email" autoComplete="email" required autoFocus />
        {error && <Note tone="bad">{error.message}</Note>}
        <Button type="submit" kind="ink" busy={busy} disabled={off}>Send the link</Button>
      </form>
      <p><Link to="/login">Back to sign in</Link></p>
    </Frame>
  )
}

export function Reset() {
  const { key = '' } = useParams()
  const { run, busy, error, field } = useAction()
  const navigate = useNavigate()
  useMe()
  const [word, setWord] = useState('')
  const [again, setAgain] = useState('')
  return (
    <Frame title="Choose a new password">
      <form className="stack" onSubmit={onSubmit((d) => void run(() => auth.reset(key, d.password!), 'Password changed').then((r) => r && navigate('/login')))}>
        <NewPassword label="New password" value={word} again={again} onValue={setWord} onAgain={setAgain} error={field('password')} />
        {error && !field('password') && <Note tone="bad">{field('key') ? <>This link was already used or is too old. <Link to="/forgot-password">Get a new one</Link></> : error.message}</Note>}
        <Button type="submit" kind="ink" busy={busy} disabled={!goodPassword(word) || word !== again}>Save password</Button>
      </form>
    </Frame>
  )
}

export function Verify() {
  const { key = '' } = useParams()
  const { run, error } = useAction()
  const client = useQueryClient()
  const navigate = useNavigate()
  const started = useRef(false)
  const me = useMe()
  useEffect(() => {
    if (!me.isSuccess || started.current) return
    started.current = true
    void run(() => auth.verifyEmail(key)).then(async (r) => {
      if (r !== 'done') return
      await client.invalidateQueries({ queryKey: ['me'] })
      const next = safeNext(remembered())
      // whoever is still signed in goes on; everybody else signs in first
      void navigate((await client.fetchQuery({ queryKey: ['me'], queryFn: auth.me })).user ? next : `/login?confirmed=1&next=${encodeURIComponent(next)}`)
    })
  })
  return <Frame title="Confirming your e-mail address">{error ? <Note tone="bad">{error.message} <Link to="/login">Sign in</Link> to get a new link.</Note> : <Loading label="One moment" />}</Frame>
}

export function Join() {
  const token = part(useParams().token ?? '')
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
          <Button kind="plain" onClick={() => void signOut(`/login?next=${next}`)}>Use another account</Button>
        </div>
      ) : <div className="actions"><Link className={btn('ink')} to={`/signup?next=${next}`}>Create an account</Link><Link className={btn()} to={`/login?next=${next}`}>Sign in</Link></div>}
      {error && <Note tone="bad">{error.message}</Note>}
    </Frame>
  )
}
