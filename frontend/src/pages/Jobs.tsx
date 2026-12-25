import { Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { usePaged } from '../lib/paged'
import { plural } from '../lib/format'
import { useMe } from '../lib/session'
import type { Job } from '../lib/types'
import { ImportJob } from './AtsConnections'
import { btn, Button, Failed, Loading, Tag, useTitle } from '../ui'

export const JOB_STATUS = { draft: 'Draft', open: 'Open', closed: 'Closed' } as const

export default function Jobs() {
  useTitle('Jobs')
  const writes = useMe().data?.organisation?.role !== 'reviewer'
  const [search, setSearch] = useState('')
  const q = usePaged<Job>(['jobs', 'list', search], `/api/jobs/?q=${encodeURIComponent(search)}`)
  return (
    <>
      <div className="page-head"><h1>Jobs</h1>{writes && <div className="actions"><ImportJob /><Link className={btn('ink')} to="/app/jobs/new"><Plus size={18} aria-hidden />New job</Link></div>}</div>
      {(search || q.isPlaceholderData || Boolean(q.rows?.length)) && <div className="filters"><div className="search"><Search size={18} aria-hidden /><input className="input" type="search" placeholder="Job title" aria-label="Search jobs" value={search} onChange={(e) => setSearch(e.target.value)} /></div></div>}
      {q.error && q.rows && <Failed error={q.error} />}
      {!q.rows ? (q.error ? <Failed error={q.error} /> : <Loading />) : !q.rows.length ? (search ? <div className="empty"><h2>No job matches this search</h2><p className="muted">Try fewer letters.</p></div> :
        <div className="empty"><h2>{writes ? 'Start with a job' : 'No jobs yet'}</h2><p className="muted">{writes ? 'Paste a job description. You get a draft rubric and questions to edit, then invite candidates with a link.' : 'An owner or recruiter of your team creates them.'}</p>{writes && <Link className={btn('ink')} to="/app/jobs/new">Create a job</Link>}</div>
      ) : (
        <div className="scroll-x">
          <table className="table">
            <thead><tr><th>Job</th><th>Status</th><th>Invited</th><th>Interviewed</th><th>To review</th></tr></thead>
            <tbody>{q.rows.map((j) => (
              <tr key={j.id}>
                <td><Link viewTransition className="go" to={`/app/jobs/${j.id}`}>{j.title}</Link><br /><span className="muted">{[j.department, j.location, plural(j.questions.length, 'question')].filter(Boolean).join(', ')}</span></td>
                <td><Tag tone={j.status === 'open' ? 'good' : 'plain'}>{JOB_STATUS[j.status]}</Tag></td>
                <td className="num">{j.counts.invited ?? 0}</td><td className="num">{j.counts.finished ?? 0}</td><td className="num">{j.counts.to_review ?? 0}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {q.hasNextPage && <div className="row"><Button size="s" busy={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>Show more</Button><span className="muted">{q.rows?.length} of {q.count} shown</span></div>}
    </>
  )
}
