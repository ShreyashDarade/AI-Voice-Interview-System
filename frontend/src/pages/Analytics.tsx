import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { api } from '../lib/api'
import { date, DECISION, plural, VERDICT } from '../lib/format'
import { useMe } from '../lib/session'
import type { Analytics as Data, Decision, Fairness, Job, Page, Verdict } from '../lib/types'
import { btn, Button, Failed, Loading, Tag, useTitle } from '../ui'

/** Labelled bars with the number written out: readable without colour, hover or a legend. */
function Bars({ title, rows, max, note }: { title: string; rows: { label: string; value: number; text?: string }[]; max?: number; note?: string }) {
  const top = max ?? Math.max(1, ...rows.map((r) => r.value))
  return (
    <section className="stack-s chart"><h2>{title}</h2>{note && <p className="muted">{note}</p>}
      <dl>{rows.map((r) => <div key={r.label}><dt>{r.label}</dt><dd><i style={{ width: `${(r.value / top) * 100}%` }} aria-hidden /><span className="num">{r.text ?? r.value}</span></dd></div>)}</dl>
    </section>
  )
}

const GROUPS: Record<string, string> = { female: 'Female', male: 'Male', other: 'Another', asian: 'Asian', black: 'Black', hispanic: 'Hispanic or Latino', indigenous: 'Indigenous', pacific: 'Pacific Islander', white: 'White', multiple: 'Two or more', under40: 'Under 40', '40plus': '40 or older' }

/** Selection rates per group with the four-fifths comparison. Owners only. */
function FairnessReport() {
  const q = useQuery({ queryKey: ['fairness'], queryFn: () => api.get<Fairness>('/api/analytics/fairness/') })
  if (!q.data) return null
  const rows = q.data.dimensions.flatMap((d) => d.groups.map((g) => ({ dimension: d.label, ...g })))
  const save = () => {
    const csv = ['dimension,group,decided,advanced,selection_rate,impact_ratio,average_score', ...rows.map((r) => [r.dimension, GROUPS[r.group] ?? r.group, r.decided, r.advanced, r.selection_rate, r.impact_ratio ?? '', r.average_score ?? ''].join(','))].join('\n')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }))
    a.download = 'fairness-report.csv'
    a.click()
    URL.revokeObjectURL(a.href)
  }
  return (
    <section className="stack fairness">
      <div className="row between"><h2>Fairness</h2>{rows.length > 0 && <Button size="s" onClick={save}><Download size={16} aria-hidden />Save as CSV</Button>}</div>
      <p className="muted">{q.data.released_at ? `From ${q.data.answers} voluntary answers, as of ${date(q.data.released_at)}. ` : `The first figures appear when ${q.data.step} people have answered and you have decided about them. `}To keep single answers private, the figures change only after {q.data.step} more people, cover all jobs together, and leave out groups with fewer than {q.data.min_group} decisions. An impact ratio below 0.80 is a common warning sign. This is arithmetic for your own review, not an independent audit.</p>
      {rows.length > 0 && <div className="scroll-x"><table className="table"><thead><tr><th>Group</th><th>Decided</th><th>Advanced</th><th>Impact ratio</th><th>Average score</th></tr></thead><tbody>
        {rows.map((r) => <tr key={r.dimension + r.group}><td>{GROUPS[r.group] ?? r.group}<br /><span className="muted">{r.dimension}</span></td><td className="num">{r.decided}</td><td className="num">{r.advanced} ({Math.round(r.selection_rate * 100)}%)</td><td className="num">{r.impact_ratio === null ? 'None advanced' : <Tag tone={r.impact_ratio < 0.8 ? 'warn' : 'plain'}>{r.impact_ratio.toFixed(2)}</Tag>}</td><td className="num">{r.average_score?.toFixed(1) ?? ''}</td></tr>)}
      </tbody></table></div>}
    </section>
  )
}

export default function Analytics() {
  useTitle('Analytics')
  const me = useMe()
  const [days, setDays] = useState(30)
  const [job, setJob] = useState('')
  const jobs = useQuery({ queryKey: ['jobs', 'names'], queryFn: () => api.get<Page<Job>>('/api/jobs/?page_size=100') })
  const q = useQuery({ queryKey: ['analytics', days, job], queryFn: () => api.get<Data>(`/api/analytics/?days=${days}${job && `&job=${job}`}`) })
  return (
    <>
      <div className="page-head"><h1>Analytics</h1>
        <div className="filters">
          <select className="input" aria-label="Job" value={job} onChange={(e) => setJob(e.target.value)}><option value="">Every job</option>{jobs.data?.results.map((j) => <option key={j.id} value={j.id}>{j.title}</option>)}</select>
          <select className="input" aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))}>{[7, 30, 90, 365].map((d) => <option key={d} value={d}>Last {d} days</option>)}</select>
        </div>
      </div>
      {q.isPending ? <Loading /> : q.error ? <Failed error={q.error} /> : !q.data.funnel.invited && !q.data.funnel.started ? (
        <div className="empty"><h2>No interviews in this period</h2><p className="muted">Numbers appear once candidates have been invited.</p><Link className={btn('ink')} to="/app/jobs">Go to jobs</Link></div>
      ) : (
        <>
          <p className="headline">{plural(q.data.funnel.completed, 'interview')} completed{q.data.average_minutes !== null && `, ${q.data.average_minutes} minutes on average`}. <Link to="/app/interviews">{q.data.waiting_for_review} waiting for a decision.</Link></p>
          <div className="charts">
            <Bars title="From invitation to decision" rows={([['invited', 'Invited'], ['opened', 'Opened the link'], ['started', 'Started'], ['completed', 'Completed'], ['reviewed', 'Reviewed']] as const).map(([k, label]) => ({ label, value: q.data.funnel[k] }))} />
            <Bars title="Your decisions" rows={(Object.keys(DECISION) as Decision[]).map((d) => ({ label: DECISION[d], value: q.data.decisions[d] ?? 0 }))} />
            <Bars title="Drafted overall scores" rows={q.data.scores.map((s) => ({ label: s.range.replace('-', ' to '), value: s.n }))} />
            <Bars title="Integrity check" rows={(['clear', 'review', 'fail'] as Verdict[]).map((v) => ({ label: VERDICT[v], value: q.data.integrity[v] ?? 0 }))} />
            {q.data.competencies.length > 0 && <Bars title="Average by scored point" max={5} rows={q.data.competencies.map((c) => ({ label: c.name, value: c.average, text: `${c.average.toFixed(1)} (${c.n})` }))} note="Out of 5, number of interviews in brackets" />}
            {q.data.candidate_rating.v !== null && <section className="stack-s"><h2>What candidates think</h2><p>They rated the experience {q.data.candidate_rating.v.toFixed(1)} out of 5 ({plural(q.data.candidate_rating.n, 'answer')}).</p></section>}
          </div>
          {me.data?.organisation?.role === 'owner' && <FairnessReport />}
        </>
      )}
    </>
  )
}
