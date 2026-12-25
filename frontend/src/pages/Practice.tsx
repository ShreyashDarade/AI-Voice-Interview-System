import { useQuery } from '@tanstack/react-query'
import { FileText, Mic, RotateCcw, Trash2, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router'
import { api } from '../lib/api'
import { dateTime, LEVELS, plural } from '../lib/format'
import { useMe } from '../lib/session'
import type { PracticeRound, PracticeState } from '../lib/types'
import { AskButton, Button, Checkbox, Failed, Input, Loading, Note, Score, Select, Tag, TextArea, useAction, useTitle } from '../ui'

const ROLES = ['Software engineer', 'Data analyst', 'Product manager', 'Customer support', 'Sales representative', 'Marketing associate']

export default function Practice() {
  useTitle('Practise an interview')
  const q = useQuery({ queryKey: ['practice'], queryFn: () => api.get<PracticeState>('/api/practice/'), refetchInterval: (s) => (s.state.data?.rounds.some((r) => r.scoring === 'pending' || r.state === 'running') ? 5000 : false) })
  if (q.isPending) return <Loading />
  if (q.error) return <Failed error={q.error} />
  return (
    <div className="practice">
      <div className="stack-s"><h1>Practise an interview</h1><p className="lead muted">Say which job you are preparing for. The AI interviewer asks you real questions out loud, and afterwards you see how to answer better.</p></div>
      <Start resume={q.data.resume} />
      {q.data.rounds.length > 0 && <History rounds={q.data.rounds} />}
    </div>
  )
}

function Start({ resume }: { resume: PracticeState['resume'] }) {
  const me = useMe()
  const start = useAction(['practice'])
  const [role, setRole] = useState('')
  const [description, setDescription] = useState('')
  const [level, setLevel] = useState('fresher')
  const [language, setLanguage] = useState('en-US')
  const [minutes, setMinutes] = useState('10')
  const [coding, setCoding] = useState(false)
  const go = () => void start.run(() => api.post<PracticeRound>('/api/practice/', { role, description, experience_level: level, language, duration_minutes: Number(minutes), coding }))
    .then((r) => { if (r?.url) location.assign(new URL(r.url).pathname) })
  return (
    <form className="stack start" onSubmit={(e) => { e.preventDefault(); go() }}>
      <div className="stack-s">
        <Input label="Which job are you practising for?" required minLength={2} maxLength={160} value={role} onChange={(e) => setRole(e.target.value)} placeholder="For example: junior data analyst" error={start.field('role')} />
        <div className="ideas" role="group" aria-label="Ideas">{ROLES.map((r) => <button key={r} type="button" aria-pressed={role === r} onClick={() => setRole(r)}>{r}</button>)}</div>
      </div>
      <div className="three">
        <Select label="Your level" options={Object.entries(LEVELS)} value={level} onChange={(e) => setLevel(e.target.value)} />
        <Select label="Language" options={Object.entries(me.data?.languages ?? { 'en-US': 'English (US)' })} value={language} onChange={(e) => setLanguage(e.target.value)} />
        <Select label="Length" options={[['5', '5 minutes'], ['10', '10 minutes'], ['15', '15 minutes'], ['20', '20 minutes'], ['30', '30 minutes'], ['45', '45 minutes']]} value={minutes} onChange={(e) => setMinutes(e.target.value)} />
      </div>
      <details><summary>Paste the job advert (optional)</summary><TextArea label="Job advert" rows={5} maxLength={12000} value={description} onChange={(e) => setDescription(e.target.value)} hint="The questions then fit this exact job." /></details>
      <ResumePick resume={resume} />
      <Checkbox checked={coding} onChange={(e) => setCoding(e.target.checked)} detail="In Python or JavaScript, in your browser. Best with 15 minutes or more.">Include a coding exercise</Checkbox>
      {start.error && !start.field('role') && <Note tone="bad">{start.error.message}</Note>}
      <div className="actions"><Button type="submit" kind="ink" size="l" busy={start.busy} disabled={!resume}><Mic size={20} aria-hidden />Start practising</Button><p className="muted" role="status">{start.busy ? 'Writing your questions. This takes about ten seconds.' : resume ? 'You need a microphone, a camera and a quiet room.' : 'Add your resume first.'}</p></div>
    </form>
  )
}

/** A resume is needed: the interviewer asks about it, as in a real interview. */
function ResumePick({ resume }: { resume: PracticeState['resume'] }) {
  const up = useAction(['practice'])
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const send = (f?: File) => { if (!f) return; const d = new FormData(); d.append('file', f); void up.run(() => api.post('/api/resumes/', d), 'Resume read') }
  return (
    <div className="stack-s">
      <p className="label">Your resume</p>
      <button type="button" className={`drop${over ? ' drop--over' : ''}`} data-done={Boolean(resume)} disabled={up.busy} onClick={() => input.current?.click()} onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files[0]) }}>
        {resume ? <FileText size={24} aria-hidden /> : <Upload size={24} aria-hidden />}<strong>{up.busy ? 'Reading your resume' : resume ? resume.filename : 'Choose your resume or drop it here'}</strong>
        <span className="muted">{resume ? (resume.skills.length ? `Found in it: ${resume.skills.slice(0, 8).join(', ')}. Click to use another one.` : 'Click to use another one.') : 'PDF, Word, LaTeX, OpenDocument, RTF, text or a photo, up to 10 MB'}</span>
      </button>
      <input ref={input} type="file" hidden aria-label="Resume file" accept=".pdf,.docx,.odt,.rtf,.txt,.md,.markdown,.html,.htm,.tex,.latex,.png,.jpg,.jpeg" onChange={(e) => { send(e.target.files?.[0]); e.target.value = '' }} />
      {up.error && <Note tone="bad">{up.error.message}</Note>}
    </div>
  )
}

function History({ rounds }: { rounds: PracticeRound[] }) {
  // rounds with the same questions belong together, so progress is visible
  const groups = [...Map.groupBy(rounds, (r) => r.round).values()]
  return <section className="stack"><h2>Your practice so far</h2><ol className="rounds">{groups.map((g) => <Group key={g[0]!.round} rounds={g} />)}</ol></section>
}

function Group({ rounds }: { rounds: PracticeRound[] }) {
  const { run, busy, error } = useAction(['practice'])
  const newest = rounds[0]!
  const open = (r: PracticeRound, again: boolean) => void run(() => api.post<PracticeRound>(`/api/practice/${r.id}/`, { again })).then((x) => { if (x?.url) location.assign(new URL(x.url).pathname) })
  const scored = rounds.filter((r) => r.overall !== null)
  const change = scored.length > 1 ? Math.round((scored[0]!.overall! - scored.at(-1)!.overall!) * 10) / 10 : null
  return (
    <li>
      <div className="row between"><div><h3>{newest.role}</h3><p className="muted">{[LEVELS[newest.experience_level], `${newest.duration_minutes} minutes`, newest.coding && 'with coding'].filter(Boolean).join(', ')}</p></div>
        {change !== null && <Tag tone={change > 0 ? 'good' : 'plain'}>{change > 0 ? `Up ${change} since the first round` : change < 0 ? `Down ${-change} since the first round` : 'Same score as the first round'}</Tag>}</div>
      <ul className="tries">{rounds.map((r) => (
        <li key={r.id}>
          <Score value={r.overall && Math.round(r.overall * 10) / 10} />
          <span>{dateTime(r.at)}</span>
          {r.state === 'finished' ? <Link className="go" to={`/practice/${r.interview}`}>{r.scoring === 'pending' ? 'Feedback is being written' : r.scoring === 'failed' ? 'Feedback could not be written. Try again' : 'See your feedback'}</Link>
            : <span className="actions"><Button size="s" busy={busy} onClick={() => open(r, false)}>{r.state === 'running' ? 'Continue' : 'Start'}</Button>
              {!r.interview && <AskButton size="icon" kind="plain" busy={busy} aria-label="Remove this round" title="Remove this round?" text="You have not started it yet, so only its questions are lost." yes="Remove" no="Keep it" onYes={() => run(async () => { await api.delete(`/api/practice/${r.id}/`) })}><Trash2 size={17} aria-hidden /></AskButton>}</span>}
        </li>))}
      </ul>
      {error && <Note tone="bad">{error.message}</Note>}
      {rounds.every((r) => r.state === 'finished') && <div><Button size="s" busy={busy} onClick={() => open(newest, true)}><RotateCcw size={16} aria-hidden />Practise the same questions again</Button> <span className="muted">{plural(rounds.length, 'round')} so far</span></div>}
    </li>
  )
}
