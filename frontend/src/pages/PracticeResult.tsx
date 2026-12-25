import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { api, part } from '../lib/api'
import { dateTime, minutes, signal } from '../lib/format'
import type { InterviewDetail, Recording, Report } from '../lib/types'
import { btn, Button, Dialog, Failed, Loading, Note, Score, Tag, useAction, useTitle } from '../ui'
import { AttentionBar, offset, Still } from '../ui/Observed'
import { Answers } from './Answers'
import { PlayerBar, ScoreRows, Transcript, usePlayer } from './ReviewSheet'

const url = (r: Recording) => `/api/recordings/${r.id}/?space=practice`
const NONE: Recording[] = []
/** Facts only the student knows are written as [what is missing]. */
const gaps = (t: string) => t.split(/(\[[^\]]+\])/).map((x, i) => (i % 2 ? <mark key={i}>{x.slice(1, -1)}</mark> : x))

export default function PracticeResult() {
  const id = part(useParams().id ?? '')
  const q = useQuery({
    queryKey: ['interview', id], queryFn: () => api.get<InterviewDetail>(`/api/interviews/${id}/`),
    refetchInterval: (s) => { const i = s.state.data, c = i?.scorecard; return i && (i.status === 'in_progress' || (c ? c.status === 'pending' || (c.status === 'ready' && !c.coaching) : i.plan.competencies?.length)) ? 3000 : false },
  })
  useTitle('Your feedback')
  const player = usePlayer(q.data?.recordings ?? NONE, url)
  const [focus, setFocus] = useState<number | null>(null)
  const [lit, setLit] = useState<number | null>(null)
  if (q.isPending) return <Loading />
  if (q.error) return <Failed error={q.error} back={<Link to="/practice" className="back"><ArrowLeft size={18} aria-hidden />Practise</Link>} />
  const i = q.data, card = i.scorecard, advice = card?.coaching
  // nothing to score means nothing to wait for
  const none = !card && i.status !== 'in_progress' && !i.plan.competencies?.length
  const hear = (seq: number) => { const t = i.turns.find((x) => x.seq === seq); setFocus(seq); if (t && player.ready) player.seek(t.offset_ms) }
  return (
    <div className="result">
      <Link to="/practice" className="back"><ArrowLeft size={18} aria-hidden />Practise</Link>
      <div className="stack-s"><h1>{i.job_title}</h1><p className="muted">{[dateTime(i.start_time ?? i.created_at), minutes(i.duration_seconds)].filter(Boolean).join(', ')}</p></div>
      {none ? <Note>There is no feedback for this round. Start a new one to practise again.</Note>
        : !card || card.status === 'pending' ? <Loading label="Listening to your interview again. The feedback is ready in about a minute." />
        : card.status === 'insufficient' ? <Note>You said too little for feedback. Try again and answer in a few sentences.</Note>
          : card.status === 'failed' ? <Retry id={i.id} error={card.error} />
            : <div className="overall"><Score value={card.overall} large /><p>{card.summary}</p></div>}

      {card?.status === 'ready' && (
        <section className="stack" aria-labelledby="advice">
          <h2 id="advice">Your answers, and how to make them stronger</h2>
          {!advice ? <Loading label="Writing advice for each answer" /> : advice.error !== undefined ? <Retry id={i.id} error={advice.error} /> : (
            <>
              <ol className="advice">{advice.answers?.map((a, k) => (
                <li key={k}>
                  <h3>{a.question}</h3>
                  <dl><div><dt>What worked</dt><dd>{a.worked}</dd></div><div><dt>What to change</dt><dd>{a.improve}</dd></div></dl>
                  <blockquote><p className="label">Say it like this{a.stronger.includes('[') && <small> and fill in the marked gaps</small>}</p><p>{gaps(a.stronger)}</p></blockquote>
                </li>))}</ol>
              {advice.next_steps && advice.next_steps.length > 0 && <div className="stack-s"><h2>Before your next round</h2><ol className="steps">{advice.next_steps.map((s) => <li key={s}>{s}</li>)}</ol></div>}
            </>
          )}
        </section>
      )}
      {card && card.answers.length > 0 && <section className="stack-s"><h2>Did you answer the questions?</h2><Answers list={card.answers} /></section>}
      {card?.status === 'ready' && <section className="stack"><div className="row between"><h2>What was scored</h2><Tag tone="pencil">Drafted by AI</Tag></div><ScoreRows scores={card.scores} turns={i.turns} onQuote={hear} onLight={setLit} /></section>}
      {i.session && <Camera id={i.session.id} />}
      <section className="stack"><h2>Hear yourself</h2><PlayerBar player={player} turns={i.turns} lit={lit} onLight={setLit} /><Transcript turns={i.turns} player={player} focus={focus} lit={lit} onLight={setLit} /></section>
      <div className="actions"><Link className={btn('ink')} to="/practice">Practise again</Link><Erase id={i.id} /></div>
    </div>
  )
}

function Retry({ id, error }: { id: string; error: string }) {
  const again = useAction(['interview', 'practice'])
  return <Note tone="bad">The feedback could not be written: {error} <Button size="s" busy={again.busy} onClick={() => void again.run(() => api.post(`/api/interviews/${id}/rescore/`), 'Trying again')}>Try again</Button>{again.error && <span className="error" style={{ display: 'block' }}>{again.error.message}</span>}</Note>
}

/** What a company's camera check would have noted. For a student it is a tip, not a judgement. */
function Camera({ id }: { id: string }) {
  const q = useQuery({ queryKey: ['interview', id, 'report'], queryFn: () => api.get<Report>(`/api/proctor/sessions/${id}/report/`) })
  if (!q.data) return null
  const r = q.data, noted = r.timeline.filter((t) => t.counted)
  const groups = [...Map.groupBy(noted, (t) => t.kind).values()].sort((a, b) => b.length - a.length)
  return (
    <section className="stack"><h2>How you came across on camera</h2>
      {r.attention && <AttentionBar a={r.attention} you />}
      {groups.length === 0 ? <p>Nothing stood out. A company would have had no question about your camera or your screen.</p>
        : <><p>In a real interview, a company would have noticed this. Nobody else sees it here.</p><ul className="noted">{groups.map((g) => <li key={g[0]!.kind}><strong className="num">{g.length}</strong>{signal(g[0]!.kind)}</li>)}</ul></>}
      {r.evidence.length > 0 && <div className="still-grid">{r.evidence.map((e) => { const t = noted.find((x) => x.seq === e.event_seq); return t && <Still key={e.id} practice session={id} id={e.id} kind={t.kind} source={e.source} box={t.details.bbox as number[] | undefined} when={offset(t.at, r.session.started_at)} /> })}</div>}
    </section>
  )
}

function Erase({ id }: { id: string }) {
  const { run, busy, error } = useAction(['practice'])
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  return (
    <>
      <Button kind="plain" onClick={() => setOpen(true)}><Trash2 size={16} aria-hidden />Delete this round</Button>
      <Dialog open={open} onClose={() => setOpen(false)} title="Delete this round?" description="The recording, the conversation and the feedback are deleted for good.">
        {error && <Note tone="bad">{error.message}</Note>}
        <div className="actions"><Button kind="red" busy={busy} onClick={() => void run(async () => { await api.delete(`/api/interviews/${id}/erase/`); return true }, 'Round deleted').then((r) => r && navigate('/practice'))}>Delete</Button><Button kind="plain" onClick={() => setOpen(false)}>Keep it</Button></div>
      </Dialog>
    </>
  )
}
