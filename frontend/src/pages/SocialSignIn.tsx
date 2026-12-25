import { useState } from 'react'
import { Button, Dialog } from '../ui'

const Google = () => <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden><path fill="#4285F4" d="M22.5 12.27c0-.8-.07-1.56-.2-2.3H12v4.35h5.9a5.04 5.04 0 0 1-2.19 3.3v2.75h3.54c2.07-1.9 3.25-4.72 3.25-8.1Z" /><path fill="#34A853" d="M12 23c2.95 0 5.43-.98 7.24-2.64l-3.54-2.75c-.98.66-2.23 1.05-3.7 1.05-2.85 0-5.27-1.92-6.13-4.51H2.22v2.84A10.98 10.98 0 0 0 12 23Z" /><path fill="#FBBC05" d="M5.87 14.15A6.6 6.6 0 0 1 5.52 12c0-.75.13-1.47.35-2.15V7.01H2.22a10.98 10.98 0 0 0 0 9.98l3.65-2.84Z" /><path fill="#EA4335" d="M12 5.34c1.6 0 3.05.55 4.18 1.64l3.14-3.14A10.5 10.5 0 0 0 12 1 10.98 10.98 0 0 0 2.22 7.01l3.65 2.84C6.73 7.26 9.15 5.34 12 5.34Z" /></svg>
const Microsoft = () => <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden><path fill="#F25022" d="M2 2h9.5v9.5H2z" /><path fill="#7FBA00" d="M12.5 2H22v9.5h-9.5z" /><path fill="#00A4EF" d="M2 12.5h9.5V22H2z" /><path fill="#FFB900" d="M12.5 12.5H22V22h-9.5z" /></svg>
const Facebook = () => <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden><circle cx="12" cy="12" r="11" fill="#0866FF" /><path fill="#fff" d="M15.4 15.3 15.9 12h-3.1V9.9c0-.9.4-1.8 1.8-1.8h1.4V5.3s-1.3-.2-2.5-.2c-2.5 0-4.2 1.5-4.2 4.3V12H6.5v3.3h2.8V23a11.3 11.3 0 0 0 3.5 0v-7.7h2.6Z" /></svg>
const WAYS = [['Google', Google], ['Microsoft', Microsoft], ['Facebook', Facebook]] as const

/** Announced only: there is no agreement with these services yet, so nothing is sent to them. */
export function SocialSignIn() {
  const [asked, setAsked] = useState('')
  return (
    <div className="social">
      <p className="or"><span>or continue with</span></p>
      <div>{WAYS.map(([name, Icon]) => <button key={name} type="button" onClick={() => setAsked(name)}><Icon />{name}</button>)}</div>
      <Dialog open={asked !== ''} onClose={() => setAsked('')} title="Coming soon" description={`Signing in with ${asked} is not available yet. Please use your e-mail address and a password.`}><div className="actions"><Button kind="ink" onClick={() => setAsked('')}>Got it</Button></div></Dialog>
    </div>
  )
}
