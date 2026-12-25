import { Check, Play, Send, X } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import type { Exercise } from '../lib/types'
import { Button, Dialog, Loading } from '../ui'
import { CodeRunner, type Language, type RunResult } from './codeRunner'

const CodeEditor = lazy(() => import('../ui/CodeEditor'))
const NAMES: Record<Language, string> = { python: 'Python', javascript: 'JavaScript' }
export interface Submission { question: number; language: Language; code: string; results: { passed: number; total: number; output: string }; final: boolean }

/** ``keep`` names the place in this tab where the code is kept, so that a reload loses nothing. */
const kept = (key: string): Partial<Record<Language, string>> => { try { return JSON.parse(sessionStorage.getItem(key) ?? '{}') as Partial<Record<Language, string>> } catch { return {} } }

export function ExercisePanel({ question, exercise, keep, onSubmit }: { question: number; keep: string; exercise: Exercise; onSubmit: (s: Submission) => void }) {
  const languages = Object.keys(exercise.starter) as Language[]
  const [language, setLanguage] = useState<Language>(languages[0]!)
  const [code, setCode] = useState<Partial<Record<Language, string>>>(() => ({ ...exercise.starter, ...kept(keep) }))
  useEffect(() => sessionStorage.setItem(keep, JSON.stringify(code)), [keep, code])
  const runner = useRef<CodeRunner | null>(null)
  const [result, setResult] = useState<RunResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState(false)
  const [sent, setSent] = useState(false)
  useEffect(() => {
    const r = runner.current = new CodeRunner()
    if (languages.includes('python')) void r.warm()
    return () => r.close()
    // the panel is mounted once per exercise
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const run = async (final: boolean) => {
    setBusy(true)
    const r = await runner.current!.run(exercise, language, code[language]!)
    setBusy(false)
    setResult(r)
    if (final) setSent(true)
    onSubmit({ question, language, code: code[language]!, final, results: { passed: r.cases.filter((c) => c.ok).length, total: exercise.tests.length, output: [r.error, r.output].filter(Boolean).join('\n') } })
  }
  const passed = result?.cases.filter((c) => c.ok).length ?? 0
  return (
    <section className="exercise" aria-label="Coding exercise">
      <div className="exercise-text">
        <h2>Your task</h2>
        <p className="exercise-prompt">{exercise.prompt}</p>
        <ul className="cases" aria-live="polite">
          {exercise.tests.map((t, i) => {
            const c = result?.cases[i]
            return <li key={i} data-ok={c?.ok}><span aria-hidden>{c && (c.ok ? <Check size={14} strokeWidth={3} /> : <X size={14} strokeWidth={3} />)}</span><code>{exercise.function}({t.args.map((a) => JSON.stringify(a)).join(', ')}) → {JSON.stringify(t.expected)}</code>{c?.ok && <span className="sr">passed</span>}{c && !c.ok && <em>{c.error ?? `You returned ${c.got}`}</em>}</li>
          })}
        </ul>
      </div>
      <div className="exercise-code">
        <div className="row between">
          <div className="views" role="group" aria-label="Language">{languages.map((l) => <button key={l} type="button" aria-pressed={l === language} onClick={() => { setLanguage(l); setResult(null) }}>{NAMES[l]}</button>)}</div>
          {result && !result.error && <p role="status"><strong>{passed} of {exercise.tests.length}</strong> tests passed</p>}
        </div>
        <Suspense fallback={<Loading label="Opening the editor" />}><CodeEditor key={language} label={`${NAMES[language]} editor`} language={language} value={code[language] ?? ''} onChange={(v) => setCode((c) => ({ ...c, [language]: v }))} /></Suspense>
        {(result?.error || result?.output) && <pre className="output" data-bad={Boolean(result.error)}>{[result.error, result.output].filter(Boolean).join('\n')}</pre>}
        <div className="actions"><Button busy={busy} onClick={() => void run(false)}><Play size={17} aria-hidden />Run the tests</Button><Button kind="ink" disabled={busy} onClick={() => setAsking(true)}><Send size={17} aria-hidden />{sent ? 'Submit again' : 'Submit'}</Button><p className="muted" role="status">{sent ? 'Submitted. The interviewer has your code and will ask about it.' : 'You can think aloud while you write.'}</p></div>
      </div>
      <Dialog open={asking} onClose={() => setAsking(false)} title="Submit your solution?" description="The interviewer reads it and asks you about it. It does not have to pass every test.">
        <div className="actions"><Button kind="ink" onClick={() => { setAsking(false); void run(true) }}>Submit</Button><Button kind="plain" onClick={() => setAsking(false)}>Keep working</Button></div>
      </Dialog>
    </section>
  )
}
