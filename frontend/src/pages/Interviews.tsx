import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { Link, useSearchParams } from 'react-router'
import { api } from '../lib/api'
import { dateTime, DECISION, STATUS, VERDICT } from '../lib/format'
import { useMe } from '../lib/session'
import type { InterviewRow, Job, Page } from '../lib/types'
import { btn, Button, Failed, Loading, Score, Tag, useTitle, type Tone } from '../ui'

export const verdictTone: Record<string, Tone> = { clear: 'good', review: 'warn', fail: 'bad', pending: 'plain' }

const VIEWS: [string, string, Record<string, string>][] = [
  ['review', 'To review', { decision: 'none' }], ['live', 'Live now', { status: 'in_progress' }], ['advance', 'Advanced', { decision: 'advance' }],
  ['hold', 'On hold', { decision: 'hold' }], ['decline', 'Declined', { decision: 'decline' }], ['all', 'All', {}],
]

export default function Interviews() {
  useTitle('Interviews')
  const [params, setParams] = useSearchParams()
  const view = params.get('view') ?? 'review', page = Number(params.get('page') ?? 1)
  const q = params.get('q') ?? '', job = params.get('job') ?? '', order = params.get('order') ?? ''
  const search = new URLSearchParams({ ...(VIEWS.find((v) => v[0] === view)?.[2] ?? {}), page: String(page), ...(q && { q }), ...(job && { job }), ...(order && { order }) })
  const list = useQuery({
    queryKey: ['interviews', search.toString()], queryFn: () => api.get<Page<InterviewRow>>(`/api/interviews/?${search}`),
    placeholderData: keepPreviousData, refetchInterval: view === 'live' ? 5000 : 30_000,
  })
  const jobs = useQuery({ queryKey: ['jobs', 'names'], queryFn: () => api.get<Page<Job>>('/api/jobs/?page_size=100') })
  const set = (changes: Record<string, string>) => setParams((p) => {
    p.delete('page')
    for (const [k, v] of Object.entries(changes)) if (v) p.set(k, v); else p.delete(k)
    return p
  }, { replace: true })
  const filtered = Boolean(q || job)
  const writes = useMe().data?.organisation?.role !== 'reviewer'

  return (
    <>
      <div className="page-head"><h1>Interviews</h1></div>
      <div className="views" role="group" aria-label="Show">
        {VIEWS.map(([id, label]) => <button key={id} type="button" aria-pressed={view === id} onClick={() => set({ view: id })}>{label}</button>)}
      </div>
      <div className="filters">
        <div className="search"><Search size={18} aria-hidden /><input className="input" type="search" placeholder="Name or e-mail" aria-label="Search candidates" defaultValue={q} onChange={(e) => set({ q: e.target.value })} /></div>
        <select className="input" aria-label="Job" value={job} onChange={(e) => set({ job: e.target.value })}>
          <option value="">Every job</option>{jobs.data?.results.map((j) => <option key={j.id} value={j.id}>{j.title}</option>)}
        </select>
        <select className="input" aria-label="Order" value={order} onChange={(e) => set({ order: e.target.value })}><option value="">Newest first</option><option value="score">Highest score first</option></select>
      </div>

      {list.isPending ? <Loading /> : list.error ? <Failed error={list.error} /> : !list.data.results.length ? (
        <div className="empty">
          <h2>{filtered ? 'Nobody matches this search' : view === 'review' ? 'Nothing is waiting for you' : view === 'live' ? 'No interview is running right now' : 'No interviews here yet'}</h2>
          <p className="muted">{filtered ? 'Try fewer letters or another job.' : ['advance', 'hold', 'decline'].includes(view) ? 'Interviews move here when somebody records this decision.' : view === 'review' && jobs.data?.count ? 'Finished interviews wait here until somebody records a decision.' : 'Interviews appear here as soon as a candidate opens the invitation and starts.'}</p>
          {!filtered && writes && <Link className={btn('ink')} to="/app/jobs">{jobs.data?.count ? 'Invite a candidate' : 'Create your first job'}</Link>}
        </div>
      ) : (
        <>
          <div className="scroll-x">
            <table className="table">
              <thead><tr><th>Candidate</th><th>Score</th><th>Integrity check</th><th>Decision</th><th>When</th></tr></thead>
              <tbody>
                {list.data.results.map((i) => (
                  <tr key={i.id}>
                    <td><Link viewTransition className="go" to={`/app/interviews/${i.id}`}>{i.candidate_name || i.candidate_email || 'Unnamed candidate'}</Link><br /><span className="muted">{i.job_title || 'No job'}</span></td>
                    <td>{i.scoring === 'ready' ? <Score value={i.overall} /> : <span className="muted">{i.scoring === 'pending' ? 'Scoring' : i.scoring === 'insufficient' ? 'Too short' : i.scoring === 'failed' ? 'Failed' : 'None'}</span>}</td>
                    <td>{i.session && i.session.verdict !== 'pending' ? <Tag tone={verdictTone[i.session.verdict]}>{VERDICT[i.session.verdict]}</Tag> : <span className="muted">None yet</span>}</td>
                    <td>{i.decision ? <Tag tone="ink">{DECISION[i.decision]}</Tag> : <span className="muted">{['pending', 'in_progress'].includes(i.status) ? STATUS[i.status] : 'Open'}</span>}</td>
                    <td className="num">{dateTime(i.start_time ?? i.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {(list.data.next || list.data.previous) && (
            <div className="actions pager">
              <Button size="s" disabled={!list.data.previous} onClick={() => setParams((p) => { p.set('page', String(page - 1)); return p })}>Previous</Button>
              <span className="muted">{list.data.count} interviews</span>
              <Button size="s" disabled={!list.data.next} onClick={() => setParams((p) => { p.set('page', String(page + 1)); return p })}>Next</Button>
            </div>
          )}
        </>
      )}
    </>
  )
}
