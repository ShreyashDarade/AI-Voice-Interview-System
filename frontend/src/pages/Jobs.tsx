import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { Link } from 'react-router'
import { api } from '../lib/api'
import { plural } from '../lib/format'
import { useMe } from '../lib/session'
import type { Job, Page } from '../lib/types'
import { ImportJob } from './AtsConnections'
import { btn, Failed, Loading, Tag, useTitle } from '../ui'

export const JOB_STATUS = { draft: 'Draft', open: 'Open', closed: 'Closed' } as const

export default function Jobs() {
  useTitle('Jobs')
  const writes = useMe().data?.organisation?.role !== 'reviewer'
  const q = useQuery({ queryKey: ['jobs'], queryFn: () => api.get<Page<Job>>('/api/jobs/?page_size=100') })
  return (
    <>
      <div className="page-head"><h1>Jobs</h1>{writes && <div className="actions"><ImportJob /><Link className={btn('ink')} to="/app/jobs/new"><Plus size={18} aria-hidden />New job</Link></div>}</div>
      {q.isPending ? <Loading /> : q.error ? <Failed error={q.error} /> : !q.data.results.length ? (
        <div className="empty"><h2>{writes ? 'Start with a job' : 'No jobs yet'}</h2><p className="muted">{writes ? 'Paste a job description. You get a draft rubric and questions to edit, then invite candidates with a link.' : 'An owner or recruiter of your team creates them.'}</p>{writes && <Link className={btn('ink')} to="/app/jobs/new">Create a job</Link>}</div>
      ) : (
        <div className="scroll-x">
          <table className="table">
            <thead><tr><th>Job</th><th>Status</th><th>Invited</th><th>Interviewed</th><th>To review</th></tr></thead>
            <tbody>{q.data.results.map((j) => (
              <tr key={j.id}>
                <td><Link viewTransition className="go" to={`/app/jobs/${j.id}`}>{j.title}</Link><br /><span className="muted">{[j.department, j.location, plural(j.questions.length, 'question')].filter(Boolean).join(', ')}</span></td>
                <td><Tag tone={j.status === 'open' ? 'good' : 'plain'}>{JOB_STATUS[j.status]}</Tag></td>
                <td className="num">{j.counts.invited ?? 0}</td><td className="num">{j.counts.finished ?? 0}</td><td className="num">{j.counts.to_review ?? 0}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </>
  )
}
