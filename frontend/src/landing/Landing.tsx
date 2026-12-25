import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Building2, GraduationCap } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import type { Competency, CompetencyScore, Recording, Turn } from '../lib/types'
import '../pages/app.css'
import { PlayerBar, ScoreRows, Transcript, usePlayer } from '../pages/ReviewSheet'
import { btn, Button, Mark, Score, Tag, useTitle } from '../ui'
import { Choice } from '../ui/Choice'
import { Conversation } from './Conversation'
import { Film } from './Film'
import { InkTrail } from './InkTrail'
import './landing.css'

/** One interview held with this product, exported with `manage.py export_interview`. */
interface Recorded { job: string; summary: string; scores: CompetencyScore[]; turns: Turn[]; recordings: Recording[]; peaks: [number, number][]; competencies: Competency[] }
const FIRST_TURNS = 4
const NO_TURNS: Turn[] = []
const NO_PEAKS: [number, number][] = []
const NO_RECORDINGS: Recording[] = []
const NO_SCORES: CompetencyScore[] = []
/** The weighted mean of the scores, with a person's own in place of the draft's. */
const mean = (scores: CompetencyScore[], own: Record<string, number>) => {
  const rated = scores.map((s) => ({ v: own[s.competency] ?? s.score, w: s.weight })).filter((s): s is { v: number; w: number } => s.v !== null)
  return rated.length ? Math.round((rated.reduce((a, s) => a + s.v * s.w, 0) / rated.reduce((a, s) => a + s.w, 0)) * 10) / 10 : null
}
const source = (r: Recording) => `/interview/${r.id}.ogg`

const CHECKS: [string, string][] = [
  ['Presence', 'One person in view, from beginning to end.'],
  ['Attention', 'Long looks away, measured against how that person normally sits.'],
  ['Surroundings', 'Phones, books and other screens in the picture.'],
  ['Picture', 'Frozen, looped or virtual cameras, and voices without lip movement.'],
  ['Voice', 'A second person answering in place of the candidate.'],
  ['Browser', 'Switched tabs, pasted text and second displays.'],
]

export default function Landing() {
  useTitle('Voice interviews for hiring teams')
  const { data } = useQuery({ queryKey: ['recorded-interview'], queryFn: async () => (await fetch('/interview/interview.json')).json() as Promise<Recorded>, staleTime: Infinity })
  const player = usePlayer(data?.recordings ?? NO_RECORDINGS, source)
  const [focus, setFocus] = useState<number | null>(null)
  const [lit, setLit] = useState<number | null>(null)
  const [mine, setMine] = useState<Record<string, number>>({})
  const [all, setAll] = useState(false)
  const turns = data?.turns ?? NO_TURNS
  const hear = (seq: number) => {
    const t = turns.find((x) => x.seq === seq)
    setAll(true)
    setFocus(seq)
    if (t) player.seek(t.offset_ms)
  }
  const drafted = mean(data?.scores ?? NO_SCORES, {}), overall = mean(data?.scores ?? NO_SCORES, mine)
  const decided = Object.keys(mine).length > 0

  return (
    <div className="land">
      <header className="land-head wrap">
        <Link to="/" className="brand"><Mark />AI Voice Interview</Link>
        <nav aria-label="Main"><a href="#listen">Recorded interview</a><a href="#checks">Checks</a><a href="#setup">Your setup</a><Link to="/how-it-works">How it works</Link><Link to="/signup?for=practice">For students</Link><Link to="/login">Sign in</Link><Link className={btn('ink')} to="/signup">Create an account</Link></nav>
      </header>
      <main id="main">
        <section className="hero">
          <div className="wrap hero-text">
            <h1>Voice interviews for hiring teams, led by AI</h1>
            <p className="lead">The interviewer asks every candidate your questions, out loud, in 24 languages. You get the recording, the words and a drafted score. A person decides.</p>
            <div className="actions"><Link className={btn('ink', 'l')} to="/signup">Create an account</Link><a className={btn('tonal', 'l')} href="#listen">Hear an interview</a></div>
          </div>
          {data && (
            <div className="hero-sheet wrap">
              <div className="window">
                <div className="window-side"><Conversation turns={turns} peaks={data.peaks} total={player.total} at={player.at} playing={player.playing} onSeek={player.seek} /></div>
                <div className="window-main"><div className="row between"><p className="window-title">Scorecard</p><Tag tone="pencil">Drafted by AI</Tag></div><div className="overall"><Score value={overall} large /><p className="pencil">{data.summary}</p></div><ul className="window-rows">{data.scores.slice(0, 2).map((s) => <li key={s.competency}><Score value={s.score} /><div><p className="window-name">{s.competency}</p>{s.evidence[0] && <p>“{s.evidence[0].quote}”</p>}</div></li>)}</ul></div>
              </div>
            </div>
          )}
        </section>

        <Film turns={turns} peaks={data?.peaks ?? NO_PEAKS} total={player.total} overall={drafted} />

        <section id="listen" className="wrap listen">
          <div className="split-head"><h2>A recorded interview, word by word</h2><p className="muted">This conversation was held with the product for the job “{data?.job}”. The interviewer is the real one. The candidate is a synthesized voice.</p></div>
          <PlayerBar player={player} turns={turns} lit={lit} onLight={setLit} />
          <Transcript turns={all || player.playing ? turns : turns.slice(0, FIRST_TURNS)} player={player} focus={focus} lit={lit} onLight={setLit} />
          {!all && !player.playing && turns.length > FIRST_TURNS && <div><Button onClick={() => setAll(true)}>Show the whole conversation</Button></div>}
        </section>

        <section id="scores" className="ink-band"><InkTrail />
          <div className="wrap ink-grid">
            <div className="stack">
              <h2>Scorecards drafted in pencil, decided in ink</h2>
              <p>Every drafted score quotes the candidate, and every quote is looked up in the transcript before you see it. Press a quote to hear it. Set your own score and it replaces the draft.</p>
              <div className="overall"><Score value={overall} large inked={decided} /><p>{decided ? 'Your scores are in. The overall mark is yours now.' : 'Still a draft. Try setting a score yourself.'}</p></div>
            </div>
            <div className="paper">{data && <ScoreRows scores={data.scores.slice(0, 2)} turns={turns} overrides={mine} onQuote={hear} onLight={setLit} onScore={(c, v) => setMine((m) => { const n = { ...m }; if (v === null) delete n[c]; else n[c] = v; return n })} />}</div>
          </div>
        </section>

        <section id="checks" className="wrap checks">
          <div className="stack">
            <h2>Integrity checks a person can judge</h2>
            <p className="lead">Camera analysis runs on your own server. It notes what it saw and when, with a still picture. Nothing is ever read into a face: no emotions, no personality.</p>
          </div>
          <dl>{CHECKS.map(([t, d]) => <div key={t}><dt>{t}</dt><dd>{d}</dd></div>)}</dl>
        </section>

        <section id="setup" className="wrap setup">
          <h2>Runs on your server, with the models you choose</h2>
          <div className="setup-grid">
            <div><h3>Bring your own keys</h3><p>Google, OpenAI, Anthropic and five more. Your key is tried on every model, only the ones that work are listed, and one switch moves everything to another provider.</p></div>
            <div><h3>Watch candidates write code</h3><p>The interviewer opens a Python or JavaScript exercise, stays quiet while they work, and then asks about the solution.</p></div>
            <div><h3>Connect your hiring system</h3><p>Import candidates from Greenhouse, Lever or Ashby and send the result back. Anything else connects through the API and signed webhooks.</p></div>
            <div><h3>Delete on schedule</h3><p>Pictures go after 30 days and interviews after 90, or on the days you set. One button erases a candidate at once.</p></div>
          </div>
        </section>

        <section id="start" aria-label="Where to begin">
          <Choice options={[
            { side: 'company', content: <Link to="/signup"><Building2 size={26} aria-hidden /><strong>You interview people</strong><span>Write one job description, share a link, and read the results.</span><em>Create an account<ArrowRight size={17} aria-hidden /></em></Link> },
            { side: 'practice', content: <Link to="/signup?for=practice"><GraduationCap size={26} aria-hidden /><strong>You are preparing for an interview</strong><span>Pick a job and practise out loud. You get feedback on every answer, and only you see it.</span><em>Practise as a student<ArrowRight size={17} aria-hidden /></em></Link> },
          ]}><h2>Which side of the table are you on?</h2></Choice>
        </section>
      </main>
      <footer className="wrap foot"><span className="brand"><Mark />AI Voice Interview</span><nav aria-label="Footer"><Link to="/how-it-works">How it works</Link><Link to="/login">Sign in</Link></nav></footer>
    </div>
  )
}
