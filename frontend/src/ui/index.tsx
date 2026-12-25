import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check, CircleAlert, Copy, Info, LoaderCircle, X } from 'lucide-react'
import { Dialog as D } from 'radix-ui'
import { createContext, use, useCallback, useEffect, useId, useState, type ButtonHTMLAttributes, type ComponentProps, type FormEvent, type ReactNode } from 'react'
import { ApiError } from '../lib/api'

type Kind = 'tonal' | 'ink' | 'plain' | 'red'

export const btn = (kind: Kind = 'tonal', size?: 's' | 'l' | 'icon') => `btn${kind === 'tonal' ? '' : ` btn--${kind}`}${size ? ` btn--${size}` : ''}`

export function Button({ kind, size, busy, children, className = '', ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: Kind; size?: 's' | 'l' | 'icon'; busy?: boolean }) {
  return (
    <button type="button" {...rest} className={`${btn(kind, size)} ${className}`} disabled={rest.disabled || busy} aria-busy={busy}>
      {busy && <LoaderCircle size={18} className="spin" aria-hidden />}
      {children}
    </button>
  )
}

export function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: (p: { id: string; 'aria-invalid'?: boolean; 'aria-describedby'?: string }) => ReactNode }) {
  const id = useId()
  const described = [hint && `${id}-h`, error && `${id}-e`].filter(Boolean).join(' ') || undefined
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children({ id, 'aria-invalid': error ? true : undefined, 'aria-describedby': described })}
      {hint && <p className="hint" id={`${id}-h`}>{hint}</p>}
      {error && <p className="error" id={`${id}-e`}>{error}</p>}
    </div>
  )
}

export function Input({ label, hint, error, ...rest }: ComponentProps<'input'> & { label: string; hint?: string; error?: string }) {
  return <Field label={label} hint={hint} error={error}>{(p) => <input className="input" {...p} {...rest} />}</Field>
}
export function TextArea({ label, hint, error, ...rest }: ComponentProps<'textarea'> & { label: string; hint?: string; error?: string }) {
  return <Field label={label} hint={hint} error={error}>{(p) => <textarea className="input" {...p} {...rest} />}</Field>
}
export function Select({ label, hint, error, options, ...rest }: ComponentProps<'select'> & { label: string; hint?: string; error?: string; options: [string, string][] }) {
  return (
    <Field label={label} hint={hint} error={error}>
      {(p) => <select className="input" {...p} {...rest}>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>}
    </Field>
  )
}
export function Checkbox({ children, detail, ...rest }: ComponentProps<'input'> & { detail?: string }) {
  return <label className="check"><input type="checkbox" {...rest} /><span>{children}{detail && <small>{detail}</small>}</span></label>
}

export type Tone = 'plain' | 'good' | 'warn' | 'bad' | 'ink' | 'pencil'
export const Tag = ({ tone = 'plain', children }: { tone?: Tone; children: ReactNode }) => <span className={`tag${tone === 'plain' ? '' : ` tag--${tone}`}`}>{children}</span>

export function Note({ tone = 'plain', children }: { tone?: 'plain' | 'good' | 'warn' | 'bad'; children: ReactNode }) {
  const Icon = { plain: Info, good: Check, warn: AlertTriangle, bad: CircleAlert }[tone]
  return <div className={`note${tone === 'plain' ? '' : ` note--${tone}`}`} role={tone === 'bad' ? 'alert' : undefined}><Icon size={19} aria-hidden /><div>{children}</div></div>
}

/** A person's score is inked in; a drafted one stays in pencil. */
export function Score({ value, inked, large }: { value: number | null; inked?: boolean; large?: boolean }) {
  const text = value === null ? 'n/a' : Number.isInteger(value) ? String(value) : value.toFixed(1)
  return (
    <span className={`score${large ? ' score--l' : ''}${inked ? ' score--ink' : ''}${value === null ? ' score--none' : ''}`}>
      {/* the key restarts the stroke when a person's score replaces the draft */}
      <svg key={`${inked}-${value}`} viewBox="0 0 40 40" aria-hidden><circle cx="20" cy="20" r="18.6" pathLength="100" />{inked && <path d="M20 1.6C9 .8 1.2 9 1.7 20.4 2.1 31 10 38.8 20.6 38.3 31 37.8 38.7 30 38.3 19.4 37.9 9.4 30.5 1.2 17.5 2.4" pathLength="100" />}</svg>
      {text}<span className="sr">{value === null ? ', not enough evidence' : ` out of 5, ${inked ? 'set by a person' : 'drafted by AI'}`}</span>
    </span>
  )
}

export function Dialog({ open, onClose, title, description, children }: { open: boolean; onClose: () => void; title: string; description?: string; children: ReactNode }) {
  return (
    <D.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <D.Portal>
        <D.Overlay className="overlay" />
        <D.Content className="dialog" {...(description ? {} : { 'aria-describedby': undefined })}>
          <D.Title asChild><h2>{title}</h2></D.Title>
          {description && <D.Description>{description}</D.Description>}
          <div style={{ marginTop: 20 }}>{children}</div>
          <D.Close className="btn btn--plain btn--icon" style={{ position: 'absolute', right: 14, top: 14 }} aria-label="Close"><X size={20} /></D.Close>
        </D.Content>
      </D.Portal>
    </D.Root>
  )
}

/** A button that asks before it does something that cannot be taken back. */
export function AskButton({ title, text, yes, no = 'Cancel', onYes, busy, danger = true, children, ...rest }: Omit<ComponentProps<typeof Button>, 'onClick' | 'title'> & { title: string; text: string; yes: string; no?: string; onYes: () => Promise<unknown>; danger?: boolean }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button {...rest} onClick={() => setOpen(true)}>{children}</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={title} description={text}>
        <div className="actions"><Button kind={danger ? 'red' : 'ink'} busy={busy} onClick={() => void onYes().then(() => setOpen(false))}>{yes}</Button><Button kind="plain" onClick={() => setOpen(false)}>{no}</Button></div>
      </Dialog>
    </>
  )
}

export function CopyField({ value, label }: { value: string; label: string }) {
  const [done, setDone] = useState(false)
  useEffect(() => {
    if (!done) return
    const t = setTimeout(() => setDone(false), 2000)
    return () => clearTimeout(t)
  }, [done])
  return (
    <div className="copy">
      <input className="input" readOnly value={value} aria-label={label} onFocus={(e) => e.target.select()} />
      <Button onClick={() => void navigator.clipboard.writeText(value).then(() => setDone(true))}>
        {done ? <Check size={18} aria-hidden /> : <Copy size={18} aria-hidden />}{done ? 'Copied' : 'Copy'}
      </Button>
    </div>
  )
}

export const Loading = ({ label = 'Loading' }: { label?: string }) => (
  <p className="row muted" role="status" style={{ padding: '32px 0' }}><LoaderCircle size={20} className="spin" aria-hidden />{label}</p>
)
/** Something could not be loaded. Trying again asks the server for everything on the page that is missing. */
export function Failed({ error, back }: { error: unknown; back?: ReactNode }) {
  const client = useQueryClient()
  const gone = error instanceof ApiError && error.status === 404
  return (
    <div className="stack">
      {back}
      <Note tone="bad">{gone ? 'This is not here any more. It may have been erased, or belong to another space.' : error instanceof Error ? error.message : 'This could not be loaded.'}{' '}
        {!gone && <Button size="s" onClick={() => void client.refetchQueries({ type: 'active', predicate: (q) => q.state.status === 'error' })}>Try again</Button>}</Note>
    </div>
  )
}

// -- toasts ---------------------------------------------------------------------
const ToastContext = createContext<(text: string, bad?: boolean) => void>(() => undefined)
export const useToast = () => use(ToastContext)

export function Toasts({ children }: { children: ReactNode }) {
  const [items, set] = useState<{ id: number; text: string; bad?: boolean }[]>([])
  const push = useCallback((text: string, bad?: boolean) => {
    const id = Date.now() + Math.random()
    set((all) => [...all.slice(-2), { id, text, bad }])
    setTimeout(() => set((all) => all.filter((t) => t.id !== id)), bad ? 7000 : 3500)
  }, [])
  return (
    <ToastContext value={push}>
      {children}
      <div className="toasts" aria-live="polite">{items.map((t) => <div key={t.id} role={t.bad ? 'alert' : undefined} className={`toast${t.bad ? ' toast--bad' : ''}`}>{t.text}</div>)}</div>
    </ToastContext>
  )
}

/** Runs an async action with busy state, field errors and cache refresh. */
export function useAction(refresh: string[] = []) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const client = useQueryClient()
  const toast = useToast()
  const run = async <T,>(fn: () => Promise<T>, done?: string): Promise<T | undefined> => {
    setBusy(true)
    setError(null)
    try {
      const r = await fn()
      await Promise.all(refresh.map((k) => client.invalidateQueries({ queryKey: [k] })))
      if (done) toast(done)
      return r
    } catch (e) {
      const err = e instanceof ApiError ? e : new ApiError('Something went wrong in the page. Reload and try again.', 0, 'client')
      if (!(e instanceof ApiError)) console.error(e)
      setError(err)
      return undefined
    } finally {
      setBusy(false)
    }
  }
  return { run, busy, error, reset: () => setError(null), field: (name: string) => error?.fields[name] }
}

export const onSubmit = (fn: (data: Record<string, string>) => void) => (e: FormEvent<HTMLFormElement>) => {
  e.preventDefault()
  fn(Object.fromEntries([...new FormData(e.currentTarget)].map(([k, v]) => [k, typeof v === 'string' ? v.trim() : ''])))
}

export function useTitle(title: string) {
  useEffect(() => { document.title = `${title} | AI Voice Interview` }, [title])
}

export const Mark = ({ size = 22 }: { size?: number }) => <img src="/mark.svg" width={size} height={size} alt="" />
