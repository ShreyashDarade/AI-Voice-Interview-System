import { Play, Plus, Trash2 } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { CodeRunner, type Language, type RunResult } from '../candidate/codeRunner'
import type { Exercise } from '../lib/types'
import { Button, Input, Loading, Note, TextArea } from '../ui'

const CodeEditor = lazy(() => import('../ui/CodeEditor'))
const NAMES: Record<Language, string> = { python: 'Python', javascript: 'JavaScript' }
const text = (t: Exercise['tests'][number]) => ({ args: JSON.stringify(t.args), expected: JSON.stringify(t.expected) })
const blocked = (why?: string) => (el: HTMLInputElement | null) => el?.setCustomValidity(why ?? '')
const parse = (s: string): unknown => { try { return JSON.parse(s) } catch { return undefined } }

/** The task, its tests and a place to try a solution, because a wrong test would fail every candidate. */
export function ExerciseEditor({ value, onChange }: { value: Exercise; onChange: (v: Exercise) => void }) {
  const [rows, setRows] = useState(() => value.tests.map(text))
  const languages = Object.keys(value.starter) as Language[]
  const [language, setLanguage] = useState<Language>(languages[0]!)
  const [solution, setSolution] = useState<Partial<Record<Language, string>>>(value.starter)
  const runner = useRef<CodeRunner | null>(null)
  const [result, setResult] = useState<RunResult | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => () => runner.current?.close(), [])
  const save = (next: typeof rows) => {
    setRows(next)
    const tests = next.map((r) => ({ args: parse(r.args), expected: parse(r.expected) }))
    // a row that cannot be read keeps the form from being saved (see "blocked" below) instead of being dropped without a word
    const ok = tests.every((t) => Array.isArray(t.args) && t.expected !== undefined)
    onChange(ok ? { ...value, tests: tests as Exercise['tests'] } : { ...value })
  }
  const attempt = async () => {
    runner.current ??= new CodeRunner()
    setBusy(true)
    setResult(await runner.current.run(value, language, solution[language]!))
    setBusy(false)
  }
  return (
    <div className="ex-edit">
      <TextArea label="Task the candidate reads" rows={4} value={value.prompt} onChange={(e) => onChange({ ...value, prompt: e.target.value })} />
      <div className="stack-s">
        <p className="label">Tests for {value.function}()</p>
        {rows.map((r, i) => {
          const bad = { args: !Array.isArray(parse(r.args)), expected: parse(r.expected) === undefined }
          return (
            <div key={i} className="ex-test" data-ok={result?.cases[i]?.ok}>
              <Input label="Arguments (a JSON list)" ref={blocked(bad.args ? 'Write a JSON list, for example [[1, 2]]' : undefined)} value={r.args} error={bad.args ? 'Write a JSON list, for example [[1, 2]]' : undefined} onChange={(e) => save(rows.map((x, k) => (k === i ? { ...x, args: e.target.value } : x)))} />
              <Input label="Must return" ref={blocked(bad.expected ? 'Write a JSON value, for example 3 or "text"' : undefined)} value={r.expected} error={bad.expected ? 'Write a JSON value' : result?.cases[i] && !result.cases[i].ok ? result.cases[i].error ?? `Returned ${result.cases[i].got}` : undefined} onChange={(e) => save(rows.map((x, k) => (k === i ? { ...x, expected: e.target.value } : x)))} />
              <Button kind="plain" size="icon" aria-label={`Remove test ${i + 1}`} disabled={rows.length === 1} onClick={() => save(rows.filter((_, k) => k !== i))}><Trash2 size={18} aria-hidden /></Button>
            </div>
          )
        })}
        <div><Button size="s" disabled={rows.length >= 20} onClick={() => save([...rows, { args: '[]', expected: '' }])}><Plus size={16} aria-hidden />Add a test</Button></div>
      </div>
      <details>
        <summary>Try the exercise yourself</summary>
        <div className="stack-s">
          <div className="views" role="group" aria-label="Language">{languages.map((l) => <button key={l} type="button" aria-pressed={l === language} onClick={() => { setLanguage(l); setResult(null) }}>{NAMES[l]}</button>)}</div>
          <Suspense fallback={<Loading />}><CodeEditor key={language} language={language} label={`Your ${NAMES[language]} solution`} value={solution[language] ?? ''} onChange={(v) => setSolution((s) => ({ ...s, [language]: v }))} /></Suspense>
          {result?.error && <Note tone="bad"><span className="code-error">{result.error}</span></Note>}
          {result && !result.error && <Note tone={result.cases.every((c) => c.ok) ? 'good' : 'warn'}>{result.cases.filter((c) => c.ok).length} of {result.cases.length} tests passed.</Note>}
          <div><Button size="s" busy={busy} onClick={() => void attempt()}><Play size={16} aria-hidden />Run the tests</Button></div>
        </div>
      </details>
    </div>
  )
}
