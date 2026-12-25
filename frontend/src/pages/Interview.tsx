import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Download, RefreshCw, Trash2 } from 'lucide-react'
import { Tabs } from 'radix-ui'
import { lazy, Suspense, useCallback, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { api, part } from '../lib/api'
import { ACCOMMODATIONS, clock, dateTime, DECISION, LEVELS, minutes, plural, signal, STATUS, VERDICT } from '../lib/format'
import { useMe } from '../lib/session'
import type { Decision, InterviewDetail, Recording, Report } from '../lib/types'
import { btn, Button, Dialog, Failed, Loading, Note, Score, Tag, TextArea, useAction, useTitle } from '../ui'
import { ResultSent } from './AtsConnections'
import { verdictTone } from './Interviews'
import { AttentionBar, Still } from '../ui/Observed'
import { Answers } from './Answers'
import { Letter } from './Candidates'
import { PlayerBar, ScoreRows, Transcript, usePlayer } from './ReviewSheet'

const CodeEditor = lazy(() => import('../ui/CodeEditor'))
const recordingUrl = (r: Recording) => `/api/recordings/${r.id}/`
const NONE: Recording[] = []
const ENDED = ['completed', 'terminated', 'expired']
/** The interview is over and has something to score, but the score is not there yet. */
const scoreComing = (i: InterviewDetail) => i.scorecard?.status === 'pending' || (!i.scorecard && ENDED.includes(i.status) && Boolean(i.plan.competencies?.length))
/** Evidence taken from submitted code uses turn numbers from here (llm/transcript_scoring.py). */
const CODE_TURN = 10_000

export default function InterviewPage() {
  const id = part(useParams().id ?? '')
  const q = useQuery({
    queryKey: ['interview', id], queryFn: () => api.get<InterviewDetail>(`/api/interviews/${id}/`),
    refetchInterval: (s) => (s.state.data?.status === 'in_progress' ? 4000 : s.state.data && scoreComing(s.state.data) ? 3000 : false),
  })
  useTitle(q.data?.candidate_name || 'Interview')
  const player = usePlayer(q.data?.recordings ?? NONE, recordingUrl)
  const [focus, setFocus] = useState<number | null>(null)
  const [lit, setLit] = useState<number | null>(null)
  const [tab, setTab] = useState('talk')
  const me = useMe()
  if (q.isPending) return <Loading />
  if (q.error) return <Failed error={q.error} back={<Link to="/app/interviews" className="back"><ArrowLeft size={18} aria-hidden />Interviews</Link>} />
  const i = q.data, writes = me.data?.organisation?.role !== 'reviewer'
  const running = i.status === 'in_progress'
  const latest = i.reviews[0]
  const overrides = latest?.score_overrides ?? {}
  const quote = (seq: number) => {
    if (seq >= CODE_TURN) return setTab('code')
    const t = i.turns.find((x) => x.seq === seq)
    setTab('talk')
    setFocus(seq)
    if (t && player.ready) player.seek(t.offset_ms)
  }

  return (
    <>
      <Link to="/app/interviews" className="back"><ArrowLeft size={18} aria-hidden />Interviews</Link>
      <div className="page-head">
        <div className="stack-s">
          <h1>{i.candidate_email ? <Link className="plain-link" to={`/app/candidates/profile?email=${encodeURIComponent(i.candidate_email)}`}>{i.candidate_name || 'Unnamed candidate'}</Link> : i.candidate_name || 'Unnamed candidate'}</h1>
          <p className="muted">{[i.job_title, LEVELS[i.experience_level], dateTime(i.start_time ?? i.created_at), minutes(i.duration_seconds)].filter(Boolean).join(', ')}</p>
        </div>
        <div className="actions">
          {latest ? <Tag tone="ink">{DECISION[latest.decision]}</Tag> : <Tag>{STATUS[i.status]}</Tag>}
          {i.session && i.session.verdict !== 'pending' && <Tag tone={verdictTone[i.session.verdict]}>{VERDICT[i.session.verdict]}</Tag>}
        </div>
      </div>
      {running && <LiveBar interview={i} writes={writes} />}

      <div className="review">
        <section className="review-main" aria-label="Interview">
          <PlayerBar player={player} turns={i.turns} lit={lit} onLight={setLit} />
          <Tabs.Root value={tab} onValueChange={setTab}>
            <Tabs.List className="tabs" aria-label="Interview parts">
              <Tabs.Trigger value="talk">Conversation</Tabs.Trigger>
              <Tabs.Trigger value="integrity">Integrity check</Tabs.Trigger>
              {i.submissions.length > 0 && <Tabs.Trigger value="code">Code</Tabs.Trigger>}
              {i.resume && <Tabs.Trigger value="resume">Resume</Tabs.Trigger>}
            </Tabs.List>
            <Tabs.Content value="talk">{i.turns.length ? <Transcript turns={i.turns} player={player} focus={focus} lit={lit} onLight={setLit} /> : <p className="muted pad">Nothing has been said yet.</p>}</Tabs.Content>
            <Tabs.Content value="integrity">{i.session && <Integrity id={i.session.id} live={running} />}</Tabs.Content>
            {i.submissions.length > 0 && <Tabs.Content value="code"><CodeView interview={i} /></Tabs.Content>}
            {i.resume && <Tabs.Content value="resume"><ResumeView resume={i.resume} /></Tabs.Content>}
          </Tabs.Root>
        </section>
        <aside className="review-side">
          <Sheet interview={i} writes={writes} saved={overrides} onQuote={quote} onLight={setLit} />
          {i.reviews.length > 0 && (
            <section className="stack-s"><h2>Decisions</h2>
              <ol className="log">{i.reviews.map((r) => <li key={r.id}><strong>{DECISION[r.decision]}</strong> by {r.reviewer_label}<br /><span className="muted">{dateTime(r.created_at)}</span>{r.notes && <p>{r.notes}</p>}</li>)}</ol>
            </section>
          )}
          {i.candidate_rating && <section className="stack-s"><h2>What the candidate said</h2><p>Rated the experience {i.candidate_rating} out of 5.{i.candidate_feedback && ` “${i.candidate_feedback}”`}</p></section>}
          {writes && <ResultSent interview={i.id} />}
          {writes && i.scorecard?.status === 'ready' && <div><Letter interview={i.id} /></div>}
          {me.data?.organisation?.role === 'owner' && !running && <Erase id={i.id} name={i.candidate_name} />}
        </aside>
      </div>
    </>
  )
}

function LiveBar({ interview, writes }: { interview: InterviewDetail; writes: boolean }) {
  const { run, busy, error } = useAction(['interview', 'interviews'])
  const [asking, setAsking] = useState(false)
  return (
    <Note tone={error ? 'bad' : 'plain'}>
      <div className="row between"><span>{error?.message ?? 'This interview is running. The conversation updates every few seconds.'}</span>{writes && <Button size="s" kind="red" onClick={() => setAsking(true)}>End it now</Button>}</div>
      <Dialog open={asking} onClose={() => setAsking(false)} title="End this interview?" description="The candidate is told that the interview has ended and cannot come back. It is kept as ended early by your team, not as a broken rule, and what was said so far is scored.">
        <div className="actions"><Button kind="red" busy={busy} onClick={() => void run(() => api.post(`/api/interviews/${interview.id}/end/`), 'Interview ended').then(() => setAsking(false))}>End interview</Button><Button kind="plain" onClick={() => setAsking(false)}>Let it run</Button></div>
      </Dialog>
    </Note>
  )
}

function Sheet({ interview: i, writes, saved, onQuote, onLight }: { interview: InterviewDetail; writes: boolean; saved: Record<string, number>; onQuote: (turn: number) => void; onLight: (seq: number | null) => void }) {
  const card = i.scorecard
  const { run, busy, error } = useAction(['interview', 'interviews'])
  const [mine, setMine] = useState<Record<string, number>>(saved)
  const [notes, setNotes] = useState('')
  const [decision, setDecision] = useState<Decision | null>(null)
  const [decided, setDecided] = useState(false)
  const ended = ENDED.includes(i.status)
  const onScore = useCallback((c: string, v: number | null) => setMine((m) => { const n = { ...m }; if (v === null) delete n[c]; else n[c] = v; return n }), [])
  const rescore = () => void run(() => api.post(`/api/interviews/${i.id}/rescore/`), 'Scoring started')

  const rows = card?.scores ?? []
  const scored = rows.map((s) => ({ v: mine[s.competency] ?? s.score, w: s.weight })).filter((s): s is { v: number; w: number } => s.v !== null)
  const overall = scored.length ? scored.reduce((a, s) => a + s.v * s.w, 0) / scored.reduce((a, s) => a + s.w, 0) : null

  return (
    <section className="sheet stack" aria-labelledby="sheet">
      <div className="row between"><h2 id="sheet">Scorecard</h2>{card?.status === 'ready' && <Tag tone="pencil">Drafted by AI</Tag>}</div>
      {!ended ? <p className="muted">The scorecard is drafted when the interview has ended.</p>
        : scoreComing(i) ? <Loading label="The score is being written. It appears here by itself." />
          : !card ? <p className="muted">This interview has no rubric, so nothing was scored.</p>
            : card.status === 'insufficient' ? <Note>The candidate said too little to score. Read the conversation and decide yourself.</Note>
              : card.status === 'failed' ? <Note tone="bad">The draft could not be made: {card.error} {writes && <Button size="s" busy={busy} onClick={rescore}>Try again</Button>}</Note>
                : (
                  <>
                    <div className="overall"><Score value={overall && Math.round(overall * 10) / 10} large inked={Object.keys(mine).length > 0} /><p className="pencil">{card.summary}</p></div>
                    {scored.length > 0 && scored.length < rows.length && <Note tone="warn">Only {scored.length} of {rows.length} points could be scored, and the total covers only those. Do not compare it with candidates who were asked about everything.</Note>}
                    <ScoreRows scores={rows} turns={i.turns} overrides={mine} onQuote={onQuote} onScore={onScore} onLight={onLight} />
                    {card.answers.length > 0 && <div className="stack-s"><h3>Were the questions answered?</h3><Answers list={card.answers} /></div>}
                    {card.concerns.length > 0 && <div><h3>Worth asking about</h3><ul className="bullets pencil">{card.concerns.map((c) => <li key={c}>{c}</li>)}</ul></div>}
                    <p className="hint row between"><span>Every quote was found in the transcript. Drafted by {card.model}.</span>{writes && <Button size="s" kind="plain" busy={busy} onClick={rescore}><RefreshCw size={15} aria-hidden />Draft again</Button>}</p>
                  </>
                )}
      {ended && (
        <form className="decide stack" onSubmit={(e) => { e.preventDefault(); if (decision) void run(() => api.post(`/api/interviews/${i.id}/review/`, { decision, notes, score_overrides: mine }), 'Decision saved').then((r) => { if (r) { setNotes(''); setDecision(null); setDecided(true) } }) }}>
          <fieldset><legend className="label">Your decision</legend>
            <div className="choices">{(Object.keys(DECISION) as Decision[]).map((d) => <label key={d}><input type="radio" name="decision" checked={decision === d} onChange={() => setDecision(d)} /><span>{DECISION[d]}</span></label>)}</div>
          </fieldset>
          <TextArea label="Why (kept with the decision)" value={notes} onChange={(e) => setNotes(e.target.value)} />
          {error && <Note tone="bad">{error.message}</Note>}
          <Button type="submit" kind="ink" busy={busy} disabled={!decision}>Save decision</Button>
          {decided && <Note tone="good">Your decision is saved. <Link to="/app/interviews">See who else is waiting</Link></Note>}
        </form>
      )}
    </section>
  )
}

function Integrity({ id, live }: { id: string; live: boolean }) {
  const q = useQuery({ queryKey: ['interview', id, 'report'], queryFn: () => api.get<Report>(`/api/proctor/sessions/${id}/report/`), refetchInterval: live ? 6000 : false })
  if (q.isPending) return <Loading />
  if (q.error) return <Failed error={q.error} />
  const r = q.data
  const counted = r.timeline.filter((t) => t.counted)
  const pictures = (seq: number) => r.evidence.filter((e) => e.event_seq === seq)
  const start = r.session.started_at ? Date.parse(r.session.started_at) : 0
  const time = (at: string) => (start ? clock(Date.parse(at) - start) : '')
  // the same observation again and again is one thing to look at
  const groups = [...Map.groupBy(counted, (t) => t.kind).values()]
  return (
    <div className="stack pad">
      <p>{counted.length ? `${plural(groups.length, 'observation')} for you to judge. None of them proves anything on its own.` : 'Nothing was observed that needs your attention.'}</p>
      <dl className="facts">
        <div><dt>Video analysed</dt><dd>{r.coverage.video === null ? (live ? 'Running' : 'Not used') : `${Math.round(r.coverage.video * 100)}% of the time`}</dd></div>
        <div><dt>Warnings given</dt><dd>{r.session.strikes} of {r.session.max_strikes}</dd></div>
        <div><dt>Reconnections</dt><dd>{r.session.reconnects}</dd></div>
        <div><dt>Event log</dt><dd>{r.integrity.chain_ok ? `${r.integrity.events} entries, unchanged` : 'Has been altered'}</dd></div>
      </dl>
      {r.attention && <AttentionBar a={r.attention} />}
      {r.id_check && <Note tone={r.id_check.face_match && r.id_check.name_match ? 'good' : 'warn'}>{idText(r.id_check)}</Note>}
      {r.coverage.video !== null && r.coverage.required !== null && r.coverage.video < r.coverage.required && <Note tone="warn">Too little video arrived to call this interview clear. Judge it from the conversation.</Note>}
      {!r.integrity.chain_ok && <Note tone="bad">The event log does not match its checksums. Do not rely on it for a decision.</Note>}
      {r.policy.accommodations.length > 0 && <p>Adjustments in place: {r.policy.accommodations.map((a) => (ACCOMMODATIONS[a] ?? a).toLowerCase()).join(', ')}.</p>}
      <ol className="events">
        {groups.map((g) => { const t = g[0]!; const stills = g.flatMap((x) => pictures(x.seq)); return (
          <li key={t.kind}>
            <span className="num muted">{time(t.at)}</span>
            <div className="stack-s">
              <strong>{signal(t.kind)}{g.length > 1 && `, ${g.length} times`}</strong>
              <span className="muted">{[typeof t.details.reason === 'string' && t.details.reason.replaceAll('_', ' '), g.length > 1 && `until ${time(g.at(-1)!.at)}`, `${Math.round(Math.max(...g.map((x) => x.confidence)) * 100)}% sure`, g.some((x) => x.strike) && 'counted as a warning'].filter(Boolean).join(', ')}</span>
              {stills.length > 0 && <div className="still-grid">{stills.map((e) => <Still key={e.id} session={id} id={e.id} kind={t.kind} source={e.source} box={g.find((x) => x.seq === e.event_seq)?.details.bbox as number[] | undefined} when={time(g.find((x) => x.seq === e.event_seq)?.at ?? t.at)} />)}</div>}
            </div>
          </li>
        ) })}
      </ol>
      <details><summary>How far to trust this</summary><ul className="bullets">{r.limitations.map((l) => <li key={l}>{l}</li>)}</ul></details>
      <details><summary>Complete log ({r.timeline.length})</summary><ol className="log">{r.timeline.map((t) => <li key={t.seq}><span className="num muted">{dateTime(t.at)}</span> {signal(t.kind)}</li>)}</ol></details>
    </div>
  )
}

const idText = (c: NonNullable<Report['id_check']>) => c.face_match && c.name_match ? 'The face and the name matched the identity document.'
  : `Identity document: ${c.face_match === null ? 'the photo could not be compared' : c.face_match ? 'the face matched' : 'the face did not match'}, ${c.name_match === null ? 'the name could not be read' : c.name_match ? 'the name matched' : 'the name was not found'}. Ask the candidate about it.`

function CodeView({ interview: i }: { interview: InterviewDetail }) {
  const questions = [...new Set(i.submissions.map((s) => s.question))]
  return (
    <div className="stack pad">
      {questions.map((q) => {
        const runs = i.submissions.filter((s) => s.question === q)
        const last = runs.findLast((s) => s.final) ?? runs.at(-1)!
        return (
          <section key={q} className="stack-s">
            <h2>{i.plan.questions?.[q]?.text ?? 'Coding exercise'}</h2>
            <p className="exercise-prompt muted">{i.plan.questions?.[q]?.exercise?.prompt}</p>
            <p className="row"><Tag tone={last.results.passed === last.results.total ? 'good' : 'warn'}>{last.results.passed} of {last.results.total} tests passed</Tag><span className="muted">{last.final ? 'Submitted' : 'Never submitted'} at {clock(last.offset_ms)} after {plural(runs.length, 'run')}. The tests ran in the candidate's browser.</span></p>
            <Suspense fallback={<Loading />}><CodeEditor key={last.offset_ms} readOnly language={last.language} label="Submitted code" value={last.code} /></Suspense>
            {last.results.output && <pre className="output">{last.results.output}</pre>}
          </section>
        )
      })}
    </div>
  )
}

function ResumeView({ resume: r }: { resume: NonNullable<InterviewDetail['resume']> }) {
  const flags = r.integrity.flags ?? []
  return (
    <div className="stack pad">
      <div className="row between"><p>{[r.email, r.phone, `${r.experience_years} years of experience`].filter(Boolean).join(', ')}</p><a className={btn('tonal', 's')} href={`/api/resumes/${r.id}/file/`}><Download size={16} aria-hidden />Original file</a></div>
      {flags.length > 0 && <Note tone="warn"><strong>Check these points in the file</strong><ul className="bullets">{flags.map((f, i) => <li key={i}>{f.message ?? f.detail ?? (f.code ?? f.kind ?? '').replaceAll('_', ' ')}</li>)}</ul></Note>}
      {r.work_history.length > 0 && <section className="stack-s"><h2>Work</h2><ol className="log">{r.work_history.map((w, i) => <li key={i}><strong>{w.title || 'Role not found'}</strong>{w.company && `, ${w.company}`}<br /><span className="muted">{[w.start, w.is_current ? 'now' : w.end].filter(Boolean).join(' to ')}</span>{w.bullets.length > 0 && <ul className="bullets">{w.bullets.map((b, k) => <li key={k}>{b}</li>)}</ul>}</li>)}</ol></section>}
      {r.education.length > 0 && <section className="stack-s"><h2>Education</h2><ul className="log">{r.education.map((e, i) => <li key={i}>{[e.degree, e.institution, e.year].filter(Boolean).join(', ')}</li>)}</ul></section>}
      {r.skills.length > 0 && <section className="stack-s"><h2>Skills</h2><p>{r.skills.join(', ')}</p></section>}
    </div>
  )
}

function Erase({ id, name }: { id: string; name: string }) {
  const { run, busy, error } = useAction(['interviews'])
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  return (
    <div>
      <Button kind="plain" size="s" onClick={() => setOpen(true)}><Trash2 size={16} aria-hidden />Erase this interview</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={`Erase everything about ${name || 'this candidate'}?`} description="The conversation, recording, pictures, scores and resume are deleted for good. Use this when a candidate asks for it.">
        {error && <Note tone="bad">{error.message}</Note>}
        <div className="actions"><Button kind="red" busy={busy} onClick={() => void run(async () => { await api.delete(`/api/interviews/${id}/erase/`); return true }, 'Interview erased').then((r) => r && navigate('/app/interviews'))}>Erase</Button><Button kind="plain" onClick={() => setOpen(false)}>Keep it</Button></div>
      </Dialog>
    </div>
  )
}
