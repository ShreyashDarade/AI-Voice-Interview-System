import { useEffect, useState } from 'react'
import { auth, onPasswordNeeded } from '../lib/api'
import { Button, Dialog, Note, onSubmit, useAction } from '.'
import { Password } from './Password'

/** Changing keys or access some time after signing in needs the password again. The action then continues by itself. */
export function ConfirmPassword() {
  const [waiting, setWaiting] = useState<{ answer: (ok: boolean) => void } | null>(null)
  const { run, busy, error } = useAction()
  useEffect(() => onPasswordNeeded(() => new Promise((answer) => setWaiting({ answer }))), [])
  const done = (ok: boolean) => { waiting?.answer(ok); setWaiting(null) }
  return (
    <Dialog open={waiting !== null} onClose={() => done(false)} title="Enter your password" description="Keys and access are protected. We ask again because you signed in a while ago.">
      <form className="stack" onSubmit={onSubmit((d) => void run(() => auth.confirm(d.password!)).then((r) => r === 'done' && done(true)))}>
        <Password label="Password" name="password" autoComplete="current-password" required autoFocus />
        {error && <Note tone="bad">{error.message}</Note>}
        <div className="actions"><Button type="submit" kind="ink" busy={busy}>Continue</Button><Button kind="plain" onClick={() => done(false)}>Cancel</Button></div>
      </form>
    </Dialog>
  )
}
