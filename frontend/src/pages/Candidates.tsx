import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Search, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { api } from '../lib/api'
import { dateTime, DECISION, plural, signal, VERDICT } from '../lib/format'
import type { Person, Profile } from '../lib/types'
import { useMe } from '../lib/session'
import { AskButton, CopyField, btn, Button, Dialog, Failed, Loading, Note, Score, Tag, TextArea, useAction, useTitle, useToast } from '../ui'
import { AttentionBar, Still } from '../ui/Observed'
import { verdictTone } from './Interviews'

export default function Candidates() {
  useTitle('Candidates')
  const [q, setQ] = useState('')
  const list = useQuery({ queryKey: ['candidates', q], queryFn: () => api.get<Person[]>(`/api/candidates/?q=${encodeURIComponent(q)}`), placeholderData: (d) => d })
  return (
    <>
      <div className="page-head"><h1>Candidates</h1></div>
      <div className="filters"><div className="search"><Search size={18} aria-hidden /><input className="input" type="search" placeholder="Name or e-mail" aria-label="Search candidates" value={q} onChange={(e) => setQ(e.target.value)} /></div></div>
      {list.isPending ? <Loading /> : list.error ? <Failed error={list.error} /> : !list.data.length ? (
        <div className="empty"><h2>{q ? 'Nobody matches this search' : 'No candidates yet'}</h2><p className="muted">{q ? 'Try fewer letters.' : 'Everyone you interview gets a profile here, with all their interviews in one place.'}</p></div>
      ) : (
        <div className="scroll-x"><table className="table"><thead><tr><th>Candidate</th><th>Latest score</th><th>Interviews</th><th>Latest job</th><th>Last seen</th></tr></thead>
          <tbody>{list.data.map((p) => <tr key={p.email}><td><Link className="go" to={`/app/candidates/profile?email=${encodeURIComponent(p.email)}`}>{p.name || p.email}</Link><br /><span className="muted">{p.email}</span></td><td><Score value={p.overall && Math.round(p.overall * 10) / 10} /></td><td className="num">{p.interviews}</td><td>{p.job}</td><td className="num">{dateTime(p.last)}</td></tr>)}</tbody></table></div>
      )}
      {list.data?.length === 200 && <p className="hint">Only the 200 seen most recently are listed. Search by name or e-mail to find anyone else.</p>}
    </>
  )
}

export function CandidateProfile() {
  const [params] = useSearchParams()
  const email = params.get('email') ?? ''
  const q = useQuery({ queryKey: ['candidate', email], queryFn: () => api.get<Profile>(`/api/candidates/profile/?email=${encodeURIComponent(email)}`) })
  useTitle(q.data?.name || 'Candidate')
  const role = useMe().data?.organisation?.role
  const erase = useAction(['candidates', 'interviews', 'jobs'])
  const navigate = useNavigate()
  if (q.isPending) return <Loading />
  if (q.error) return <Failed error={q.error} back={<Link to="/app/candidates" className="back"><ArrowLeft size={18} aria-hidden />Candidates</Link>} />
  const p = q.data
  return (
    <div className="stack profile">
      <Link to="/app/candidates" className="back"><ArrowLeft size={18} aria-hidden />Candidates</Link>
      <div className="stack-s"><h1>{p.name || p.email}</h1><p className="muted">{p.email}{p.resume && `, ${p.resume.experience_years} years of experience`}</p></div>
      <div className="profile-grid">
        <section className="stack-s"><h2>What they can do</h2>
          {p.skills.length ? <ul className="skill-bars">{p.skills.map((s) => <li key={s.name}><span>{s.name}</span><i aria-hidden><b style={{ width: `${(s.average / 5) * 100}%` }} /></i><strong className="num">{s.average}</strong></li>)}</ul> : <p className="muted">Nothing has been scored yet.</p>}
          {p.resume && <><h3>From the resume</h3><p>{p.resume.skills.join(', ')}</p></>}
        </section>
        <section className="stack-s"><h2>What was noted</h2>
          {p.noted.length ? <ul className="noted">{p.noted.map((n) => <li key={n.kind}><strong className="num">{n.times}</strong>{signal(n.kind)}</li>)}</ul> : <p className="muted">Nothing that needs your attention.</p>}
          <p className="hint">Observations are for a person to judge. None of them proves anything on its own.</p>
        </section>
      </div>
      <section className="stack"><h2>{plural(p.interviews.length, 'interview')}</h2>
        <ol className="history">{p.interviews.map((i) => (
          <li key={i.id}>
            <div className="row between"><div className="row"><Score value={i.overall && Math.round(i.overall * 10) / 10} /><div><h3><Link to={`/app/interviews/${i.id}`}>{i.job || 'Interview'}</Link></h3><p className="muted">{[dateTime(i.at), i.minutes && `${i.minutes} min`].filter(Boolean).join(', ')}</p></div></div>
              <div className="actions">{i.decision && <Tag tone="ink">{DECISION[i.decision]}</Tag>}{i.verdict !== 'pending' && <Tag tone={verdictTone[i.verdict]}>{VERDICT[i.verdict]}</Tag>}</div></div>
            {i.summary && <p>{i.summary}</p>}
            {i.answered && <p className="muted">Answered {plural(i.answered.answered, 'question')}{i.answered.partly > 0 && `, ${i.answered.partly} partly`}{i.answered.not_answered > 0 && `, ${i.answered.not_answered} not at all`}.</p>}
            {i.attention && <AttentionBar a={i.attention} />}
            {role !== 'reviewer' && i.overall !== null && <div><Letter interview={i.id} /></div>}
          </li>))}</ol>
      </section>
      {p.pictures.length > 0 && <section className="stack"><h2>Pictures</h2><div className="still-grid">{p.pictures.map((e) => <Still key={e.id} {...e} when={dateTime(e.at)} />)}</div></section>}
      {role === 'owner' && <section className="stack-s">{erase.error && <Note tone="bad">{erase.error.message}</Note>}
        <div><AskButton kind="plain" size="s" busy={erase.busy} title={`Erase everything about ${p.name || p.email}?`} text={`All ${plural(p.interviews.length, 'interview')}, recordings, pictures, scores, resumes and invitations of ${p.email} are deleted for good. Use this when they ask for it.`} yes="Erase this person" no="Keep them" onYes={() => erase.run(async () => { await api.delete(`/api/candidates/profile/?email=${encodeURIComponent(p.email)}`); void navigate('/app/candidates') }, 'Erased')}><Trash2 size={16} aria-hidden />Erase this person</AskButton></div></section>}
    </div>
  )
}

/** Feedback for the candidate: drafted by the AI, read and sent by a person. */
export function Letter({ interview }: { interview: string }) {
  const { run, busy, error } = useAction()
  const toast = useToast()
  const [letter, setLetter] = useState<{ subject: string; body: string } | null>(null)
  return (
    <>
      <Button size="s" busy={busy} onClick={() => void run(() => api.post<{ subject: string; body: string }>(`/api/interviews/${interview}/feedback-letter/`)).then((l) => l && setLetter(l))}>Write feedback for the candidate</Button>
      {error && <Note tone="bad">{error.message}</Note>}
      <Dialog open={letter !== null} onClose={() => setLetter(null)} title="Feedback for the candidate" description="A draft. Read it, change it, and send it yourself.">
        {letter && <div className="stack"><CopyField label="Subject" value={letter.subject} /><TextArea label="Message" rows={13} value={letter.body} onChange={(e) => setLetter({ ...letter, body: e.target.value })} />
          <div className="actions"><Button kind="ink" onClick={() => void navigator.clipboard.writeText(`${letter.subject}\n\n${letter.body}`).then(() => toast('Copied'), () => toast('Your browser did not allow copying. Select the text instead.', true))}>Copy everything</Button><a className={btn()} href={`mailto:?subject=${encodeURIComponent(letter.subject)}&body=${encodeURIComponent(letter.body)}`}>Open in e-mail</a></div></div>}
      </Dialog>
    </>
  )
}
