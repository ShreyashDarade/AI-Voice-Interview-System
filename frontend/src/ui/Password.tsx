import { Check, Eye, EyeOff, X } from 'lucide-react'
import { useState, type ComponentProps } from 'react'
import { Field } from '.'

/** A password field whose text can be shown. */
export function Password({ label, hint, error, ...rest }: Omit<ComponentProps<'input'>, 'type'> & { label: string; hint?: string; error?: string }) {
  const [shown, setShown] = useState(false)
  return (
    <Field label={label} hint={hint} error={error}>{(p) => (
      <span className="secret">
        <input className="input" {...p} {...rest} type={shown ? 'text' : 'password'} autoCapitalize="none" autoCorrect="off" spellCheck={false} />
        <button type="button" aria-label={shown ? 'Hide the password' : 'Show the password'} aria-pressed={shown} title={shown ? 'Hide' : 'Show'} onClick={() => setShown(!shown)}>{shown ? <EyeOff size={19} aria-hidden /> : <Eye size={19} aria-hidden />}</button>
      </span>
    )}</Field>
  )
}

const RULES: [string, (p: string) => boolean][] = [
  ['At least 10 characters', (p) => p.length >= 10],
  ['Not only digits', (p) => /\D/.test(p)],
]
export const goodPassword = (p: string) => RULES.every(([, ok]) => ok(p))

/** A new password, typed twice. What is still missing, and whether both are the same, shows while typing. */
export function NewPassword({ value, again, onValue, onAgain, error, label = 'Password' }: { value: string; again: string; onValue: (v: string) => void; onAgain: (v: string) => void; error?: string; label?: string }) {
  const same = again.length > 0 && value === again, differs = again.length > 0 && !value.startsWith(again) && !same
  return (
    <>
      <div className="stack-s">
        <Password label={label} name="password" autoComplete="new-password" required minLength={10} value={value} onChange={(e) => onValue(e.target.value)} error={error} />
        <ul className="rules" aria-live="polite">{RULES.map(([text, ok]) => <li key={text} data-ok={value ? ok(value) : undefined}>{value && !ok(value) ? <X size={15} aria-hidden /> : <Check size={15} aria-hidden />}{text}{value && <span className="sr">{ok(value) ? ', done' : ', still missing'}</span>}</li>)}</ul>
      </div>
      <div className="stack-s">
        <Password label="Repeat the password" name="again" autoComplete="new-password" required value={again} onChange={(e) => onAgain(e.target.value)} />
        <p className="match" role="status" data-ok={same || undefined} data-bad={differs || undefined}>{same ? <><Check size={16} aria-hidden />Both passwords match</> : differs ? <><X size={16} aria-hidden />The passwords do not match</> : again ? 'Keep typing' : ' '}</p>
      </div>
    </>
  )
}
