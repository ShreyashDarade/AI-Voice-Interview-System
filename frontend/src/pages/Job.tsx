import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowLeft, ArrowUp, Code2, PenLine, Plus, Search, Trash2, UserPlus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { flushSync } from 'react-dom'
import { Link, useBlocker, useNavigate, useParams } from 'react-router'
import { api, part } from '../lib/api'
import { ACCOMMODATIONS, date, dateTime, dateTimeLong, LEVELS, plural, POLICIES } from '../lib/format'
import { usePaged } from '../lib/paged'
import { useMe } from '../lib/session'
import { ImportCandidates } from './AtsConnections'
import { Reschedule, useWhen, WhenFields } from './InviteTime'
import { ExerciseEditor } from './ExerciseEditor'
import type { Competency, Invite, Job, Question } from '../lib/types'
import { AskButton, btn, Button, Checkbox, CopyField, Dialog, Failed, Input, Loading, Note, onSubmit, Select, Tag, TextArea, useAction, useTitle } from '../ui'

type Form = Pick<Job, 'title' | 'department' | 'location' | 'description' | 'status' | 'experience_level' | 'language' | 'duration_minutes' | 'require_screen_share' | 'require_id' | 'require_side_camera' | 'policy_name' | 'competencies' | 'questions'>
const EMPTY: Form = { title: '', department: '', location: '', description: '', status: 'open', experience_level: 'mid', language: 'en-US', duration_minutes: 30, require_screen_share: false, require_id: false, require_side_camera: false, policy_name: 'standard', competencies: [], questions: [] }

export default function JobPage() {
  const param = useParams().id, id = param && part(param)
  const [dirty, setDirty] = useState(false)
  const writes = useMe().data?.organisation?.role !== 'reviewer'
  const q = useQuery({ queryKey: ['job', id], queryFn: () => api.get<Job>(`/api/jobs/${id}/`), enabled: Boolean(id), refetchOnWindowFocus: false })
  useTitle(q.data?.title ?? 'New job')
  if (id && q.isPending) return <Loading />
  const back = <Link to="/app/jobs" className="back"><ArrowLeft size={18} aria-hidden />Jobs</Link>
  // a later refetch that fails must not take away what somebody is typing
  if (q.error && !q.data) return <Failed error={q.error} back={back} />
  return (
    <>
      <Link to="/app/jobs" className="back"><ArrowLeft size={18} aria-hidden />Jobs</Link>
      <div className="page-head"><h1>{q.data?.title ?? 'New job'}</h1></div>
      {q.data && <Invites job={q.data} unsaved={dirty} writes={writes} />}
      <Editor key={q.data?.id ?? 'new'} job={q.data} dirty={dirty} setDirty={setDirty} writes={writes} />
    </>
  )
}

function Editor({ job, dirty, setDirty, writes }: { job?: Job; dirty: boolean; setDirty: (d: boolean) => void; writes: boolean }) {
  const me = useMe()
  const navigate = useNavigate()
  const [f, setF] = useState<Form>(() => (job ? { ...job } : EMPTY))
  // the version of the job that the form was filled from; a save names it, so that nobody else's changes are overwritten
  const [read, setRead] = useState(job?.updated_at)
  const [seen, setSeen] = useState(job?.updated_at)
  if (job && job.updated_at !== seen && !dirty) { setSeen(job.updated_at); setRead(job.updated_at); setF({ ...job }) }
  const client = useQueryClient()
  const save = useAction(['jobs', 'job'])
  const load = useAction()
  const changedMeanwhile = save.error?.code === 'changed_meanwhile'
  const loadNewer = async () => {
    const r = await load.run(() => api.get<Job>(`/api/jobs/${job!.id}/`))
    if (!r) return
    client.setQueryData(['job', job!.id], r)
    setF({ ...r }); setSeen(r.updated_at); setRead(r.updated_at); setDirty(false); save.reset()
  }
  const remove = useAction(['jobs'])
  const leaving = useBlocker(({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])
  const draft = useAction()
  const set = <K extends keyof Form>(k: K, v: Form[K]) => { setF((o) => ({ ...o, [k]: v })); setDirty(true) }
  const writeRubric = () => void draft.run(() => api.post<Pick<Form, 'competencies' | 'questions'>>('/api/jobs/draft/', {
    title: f.title, description: f.description, experience_level: f.experience_level, duration_minutes: f.duration_minutes, language: f.language,
  })).then((d) => { if (d) { setF((o) => ({ ...o, ...d })); setDirty(true) } })
  const submit = () => {
    const { title, department, location, description, status, experience_level, language, duration_minutes, require_screen_share, require_id, require_side_camera, policy_name, competencies, questions } = f
    const body = { title, department, location, description, status, experience_level, language, duration_minutes, require_screen_share, require_id, require_side_camera, policy_name, competencies, questions }
    void save.run(() => (job ? api.patch<Job>(`/api/jobs/${job.id}/`, { ...body, updated_at: read }) : api.post<Job>('/api/jobs/', body)), 'Job saved').then((r) => { if (r) { flushSync(() => setDirty(false)); setRead(r.updated_at); if (!job) void navigate(`/app/jobs/${r.id}`) } })
  }
  const canDraft = f.title.trim().length > 1

  return (
    <form className="stack job" onSubmit={(e) => { e.preventDefault(); submit() }}>
      <Dialog open={leaving.state === 'blocked'} onClose={() => leaving.reset?.()} title="Leave without saving?" description="Your changes to this job are not saved yet.">
        <div className="actions"><Button kind="red" onClick={() => { flushSync(() => setDirty(false)); leaving.proceed?.() }}>Leave without saving</Button><Button kind="plain" onClick={() => leaving.reset?.()}>Stay here</Button></div>
      </Dialog>
      {job && <h2>Job details</h2>}
      {!writes && <Note>Owners and recruiters change jobs. You can read what candidates are asked and scored on.</Note>}
      <fieldset disabled={!writes} className="stack job">
      <section className="two">
        <Input label="Job title" required maxLength={160} value={f.title} onChange={(e) => set('title', e.target.value)} error={save.field('title')} />
        <Select label="Status" options={[['open', 'Open: candidates can be invited'], ['draft', 'Draft'], ['closed', 'Closed']]} value={f.status} onChange={(e) => set('status', e.target.value as Form['status'])} />
        <Input label="Department (optional)" maxLength={120} value={f.department} onChange={(e) => set('department', e.target.value)} />
        <Input label="Location (optional)" maxLength={120} value={f.location} onChange={(e) => set('location', e.target.value)} />
      </section>
      <TextArea label="Job description" style={{ minHeight: 170 }} maxLength={12000} value={f.description} onChange={(e) => set('description', e.target.value)} hint="The interviewer answers candidates' questions about the job from this text." error={save.field('description')} />
      <section className="two">
        <Select label="Level" options={Object.entries(LEVELS)} value={f.experience_level} onChange={(e) => set('experience_level', e.target.value)} />
        <Select label="Interview language" options={Object.entries(me.data?.languages ?? { 'en-US': 'English (US)' })} value={f.language} onChange={(e) => set('language', e.target.value)} />
        <Input label="Length in minutes" type="number" min={5} max={90} required value={f.duration_minutes} onChange={(e) => set('duration_minutes', e.target.valueAsNumber || 5)} error={save.field('duration_minutes')} />
        <Select label="Interview rules" options={Object.entries(POLICIES).map(([k, [n]]) => [k, n])} value={f.policy_name} onChange={(e) => set('policy_name', e.target.value)} hint={POLICIES[f.policy_name]?.[1]} />
      </section>
      <div className="stack-s">
        <p className="muted">Every candidate uploads a resume before the interview. The interviewer asks about it.</p>
        <Checkbox checked={f.require_screen_share} onChange={(e) => set('require_screen_share', e.target.checked)} detail="Works on computers only. Candidates on a phone cannot take part.">Ask candidates to share their whole screen</Checkbox>
        <Checkbox checked={f.require_side_camera} onChange={(e) => set('require_side_camera', e.target.checked)} detail="Candidates scan a code and stand their phone beside them, so that their desk is visible too.">Ask for a phone as second camera</Checkbox>
        {me.data?.features.face_match && <Checkbox checked={f.require_id} onChange={(e) => set('require_id', e.target.checked)} detail="The photo is compared with their face and the text with their name. It cannot tell whether a document is genuine.">Ask for an identity document</Checkbox>}
      </div>

      <div className="rubric-head">
        <div className="stack-s"><h2>What to score, and what to ask</h2><p className="muted">Every candidate gets the same questions and is scored on the same points.</p></div>
        {writes && <Button onClick={writeRubric} busy={draft.busy} disabled={!canDraft}><PenLine size={18} aria-hidden />{f.competencies.length ? 'Draft again' : 'Draft from the description'}</Button>}
      </div>
      {!canDraft && !f.competencies.length && <p className="hint">Add a job title to get a draft. The more the description says, the better the questions fit.</p>}
      {draft.error && <Note tone="bad">{draft.error.message}</Note>}
      <Competencies list={f.competencies} onChange={(v) => set('competencies', v)} error={save.field('competencies')} />
      <Questions list={f.questions} names={f.competencies.map((c) => c.name)} onChange={(v) => set('questions', v)} minutes={f.duration_minutes} job={f} />
      </fieldset>
      {writes && job && <div>
        {remove.error && <Note tone="bad">{remove.error.message}</Note>}
        <AskButton kind="plain" size="s" busy={remove.busy} title={`Delete “${job.title}”?`} text="Its questions and every invitation that was not used are deleted, and those links stop working. A job with interviews cannot be deleted; close it instead. Once people have been invited, only an owner can delete it." yes="Delete job" no="Keep it" onYes={() => remove.run(async () => { await api.delete(`/api/jobs/${job.id}/`); flushSync(() => setDirty(false)); void navigate('/app/jobs') }, 'Job deleted')}><Trash2 size={16} aria-hidden />Delete this job</AskButton>
      </div>}
      {writes && <div className="save-bar" data-dirty={dirty || !job}>
        {changedMeanwhile ? (
          <Note tone="bad">
            {save.error!.message} What you typed is still on this page and has not been saved.{' '}
            <AskButton size="s" danger={false} busy={load.busy} title="Load the newer version?" text="What you changed here is replaced by what is saved now. Copy anything you want to keep first." yes="Load it" no="Stay with mine" onYes={loadNewer}>Load the newer version</AskButton>
            {load.error && <span className="error"> {load.error.message}</span>}
          </Note>
        ) : save.error && <p className="error">{save.error.message}</p>}
        <Button type="submit" kind="ink" busy={save.busy} disabled={Boolean(job) && !dirty}>{job && !dirty ? 'Saved' : 'Save job'}</Button>
      </div>}
    </form>
  )
}

const move = <T,>(list: T[], i: number, by: number) => { const n = [...list]; const [x] = n.splice(i, 1); n.splice(i + by, 0, x!); return n }
const patch = <T,>(list: T[], i: number, change: Partial<T>) => list.map((x, k) => (k === i ? { ...x, ...change } : x))

function Competencies({ list, onChange, error }: { list: Competency[]; onChange: (v: Competency[]) => void; error?: string }) {
  return (
    <section className="stack-s">
      <h3>Scored points</h3>
      {error && <p className="error">{error}</p>}
      <ol className="rubric">
        {list.map((c, i) => (
          <li key={i}>
            <div className="rubric-row">
              <Input label="Name" required maxLength={120} value={c.name} onChange={(e) => onChange(patch(list, i, { name: e.target.value }))} />
              <Select label="Weight" options={[1, 2, 3, 4, 5].map((n) => [String(n), `${n}${n === 1 ? ' (low)' : n === 5 ? ' (high)' : ''}`])} value={String(c.weight)} onChange={(e) => onChange(patch(list, i, { weight: Number(e.target.value) }))} />
              <Button kind="plain" size="icon" aria-label={`Remove ${c.name || 'point'}`} onClick={() => onChange(list.filter((_, k) => k !== i))}><Trash2 size={18} aria-hidden /></Button>
            </div>
            <TextArea label="What a strong candidate can do" rows={2} value={c.description} onChange={(e) => onChange(patch(list, i, { description: e.target.value }))} />
            <div className="anchors">
              {([['1', 'Weak (1)'], ['3', 'Solid (3)'], ['5', 'Outstanding (5)']] as const).map(([k, l]) => <TextArea key={k} label={l} rows={3} maxLength={500} value={c.anchors[k] ?? ''} onChange={(e) => onChange(patch(list, i, { anchors: { ...c.anchors, [k]: e.target.value } }))} />)}
            </div>
          </li>
        ))}
      </ol>
      <div><Button size="s" onClick={() => onChange([...list, { name: '', description: '', weight: 3, anchors: {} }])} disabled={list.length >= 10}><Plus size={16} aria-hidden />Add a point</Button></div>
    </section>
  )
}

function Questions({ list, names, onChange, minutes, job }: { list: Question[]; names: string[]; onChange: (v: Question[]) => void; minutes: number; job: Form }) {
  const draft = useAction()
  // an exercise takes about as long as three spoken questions
  const load = list.reduce((n, q) => n + (q.exercise ? 3 : 1), 0)
  const fits = Math.max(1, Math.round(minutes / 4))
  return (
    <section className="stack-s">
      <h3>Questions</h3>
      {load > fits + 2 && <Note tone="warn">This will not fit into {minutes} minutes. About {plural(fits, 'question')} do, with follow-ups; a coding exercise counts as three.</Note>}
      <ol className="questions">
        {list.map((q, i) => (
          <li key={i}>
            <TextArea label={`Question ${i + 1}`} required rows={2} value={q.text} onChange={(e) => onChange(patch(list, i, { text: e.target.value, drafted_by_ai: false }))} />
            <Select label="Looks at" options={[['', 'Nothing in particular'], ...names.filter(Boolean).map((n): [string, string] => [n, n])]} value={names.includes(q.competency) ? q.competency : ''} onChange={(e) => onChange(patch(list, i, { competency: e.target.value }))} />
            <div className="q-tools">
              <Button kind="plain" size="icon" aria-label={`Move question ${i + 1} up`} disabled={i === 0} onClick={() => onChange(move(list, i, -1))}><ArrowUp size={18} aria-hidden /></Button>
              <Button kind="plain" size="icon" aria-label={`Move question ${i + 1} down`} disabled={i === list.length - 1} onClick={() => onChange(move(list, i, 1))}><ArrowDown size={18} aria-hidden /></Button>
              <Button kind="plain" size="icon" aria-label={`Remove question ${i + 1}`} onClick={() => onChange(list.filter((_, k) => k !== i))}><Trash2 size={18} aria-hidden /></Button>
            </div>
            {q.exercise && <ExerciseEditor value={q.exercise} onChange={(exercise) => onChange(patch(list, i, { exercise }))} />}
          </li>
        ))}
      </ol>
      {draft.error && <Note tone="bad">{draft.error.message}</Note>}
      <div className="actions">
        <Button size="s" onClick={() => onChange([...list, { text: '', competency: '' }])} disabled={list.length >= 30}><Plus size={16} aria-hidden />Add a question</Button>
        <Button size="s" busy={draft.busy} disabled={list.length >= 30 || job.title.trim().length < 2} onClick={() => void draft.run(() => api.post<Question>('/api/jobs/draft-exercise/', { title: job.title, description: job.description, experience_level: job.experience_level, language: job.language })).then((r) => r && onChange([...list, { ...r, competency: '' }]))}><Code2 size={16} aria-hidden />Draft a coding exercise</Button>
      </div>
    </section>
  )
}

const INVITE_STATUS: Record<string, string> = { created: 'Not opened', opened: 'Opened', started: 'Started', finished: 'Finished', revoked: 'Withdrawn' }

function Invites({ job, unsaved, writes }: { job: Job; unsaved: boolean; writes: boolean }) {
  const me = useMe()
  const owner = me.data?.organisation?.role === 'owner'
  const [search, setSearch] = useState('')
  // while an e-mail is on its way, look again soon
  const q = usePaged<Invite>(['invites', job.id, search], `/api/invites/?job=${job.id}&q=${encodeURIComponent(search)}`, (rows) => (rows.some((i) => i.email_status === 'queued') ? 4000 : 20_000))
  const act = useAction(['invites', 'jobs'])
  const prepare = useAction(['job', 'jobs'])
  const [open, setOpen] = useState(false)
  const [link, setLink] = useState<Invite | null>(null)
  const [adjust, setAdjust] = useState<string[]>([])
  const [moving, setMoving] = useState<Invite | null>(null)
  const when = useWhen()
  const ready = job.status === 'open' && job.competencies.length > 0
  /** Whatever still stands between this job and its first candidate. */
  const getReady = () => void prepare.run(async () => {
    const plan = job.competencies.length ? {} : await api.post<Pick<Form, 'competencies' | 'questions'>>('/api/jobs/draft/', { title: job.title, description: job.description, experience_level: job.experience_level, duration_minutes: job.duration_minutes, language: job.language })
    return api.patch<Job>(`/api/jobs/${job.id}/`, { status: 'open', ...plan, ...(job.questions.length ? { questions: job.questions } : {}) })
  })
  const mail = me.data?.features.email
  const close = () => { setOpen(false); setLink(null); setAdjust([]) }
  // the list is read again every few seconds, so it knows more about the e-mail than the answer that brought the link
  const mailState = link && (q.rows?.find((i) => i.id === link.id)?.email_status ?? link.email_status)
  const linkText = !mail ? 'Send it to the candidate yourself; this server is not set up for e-mail.'
    : mailState === 'sent' ? 'We e-mailed it to them. You can also send it yourself.'
      : mailState === 'queued' ? 'The e-mail to them is on its way. You can also send it yourself.'
        : mailState === 'failed' ? 'The e-mail could not be sent. Copy the link and send it yourself, and check their address.'
          : 'Send it to the candidate yourself.'
  return (
    <section className="stack invites" aria-labelledby="inv">
      <div className="page-head"><h2 id="inv">Candidates</h2>{writes && <Button kind="ink" onClick={() => setOpen(true)}><UserPlus size={18} aria-hidden />Invite a candidate</Button>}</div>
      {!search && q.rows?.length === 0 && !writes && <p className="muted">Nobody has been invited yet.</p>}
      {!search && q.rows?.length === 0 && writes && <p className="muted">Create a link and send it to the candidate. They open it, agree, check their camera and talk with the AI interviewer. No account is needed. When they finish, you find the result under Interviews.</p>}
      {writes && <ImportCandidates job={job.id} />}
      {act.error && !open && <Note tone="bad">{act.error.message}</Note>}
      {(search || q.isPlaceholderData || Boolean(q.rows?.length)) && <div className="filters"><div className="search"><Search size={18} aria-hidden /><input className="input" type="search" placeholder="Name or e-mail" aria-label="Search invited candidates" value={search} onChange={(e) => setSearch(e.target.value)} /></div></div>}
      {search && q.rows?.length === 0 && <p className="muted">Nobody matches this search.</p>}
      {q.error && q.rows && <Failed error={q.error} />}
      {!q.rows ? (q.error ? <Failed error={q.error} /> : <Loading />) : q.rows.length > 0 && (
        <div className="scroll-x"><table className="table">
          <thead><tr><th>Candidate</th><th>Status</th><th>When</th><th><span className="sr">Actions</span></th></tr></thead>
          <tbody>{q.rows.map((i) => {
            // until the interview has really started, the invitation can still be changed or withdrawn
            const waiting = !i.begun && i.status !== 'finished'
            const changeable = waiting && i.status !== 'revoked'
            return (
            <tr key={i.id}>
              <td>{i.interview && !waiting ? <Link className="go" to={`/app/interviews/${i.interview}`}>{i.candidate_name}</Link> : <strong>{i.candidate_name}</strong>}<br /><span className="muted">{i.candidate_email}</span></td>
              <td><Tag tone={i.status === 'finished' ? 'good' : i.expired ? 'warn' : 'plain'}>{i.expired && i.status !== 'revoked' ? (i.starts_at ? 'Did not come' : 'Link expired') : i.status === 'started' && !i.begun ? 'Agreed, not started' : INVITE_STATUS[i.status]}</Tag>{changeable && <Delivery invite={i} writes={writes} />}</td>
              <td className="num">{!waiting ? '' : i.starts_at ? dateTime(i.starts_at) : `Any time until ${date(i.expires_at)}`}</td>
              <td>{writes && <div className="actions" style={{ position: 'relative', zIndex: 1, justifyContent: 'flex-end' }}>
                {changeable && <Button size="s" onClick={() => setMoving(i)}>Change time</Button>}
                {changeable && !(i.starts_at && i.expired) && <AskButton size="s" danger={false} busy={act.busy} title={`Make a new link for ${i.candidate_name}?`} text={`The link they have now stops working.${mail ? ' We e-mail the new one to them.' : ' Send them the new one yourself.'}`} yes="Make a new link" onYes={() => act.run(() => api.post<Invite>(`/api/invites/${i.id}/renew/`)).then((r) => { if (r) { setLink(r); setOpen(true) } })}>New link</AskButton>}
                {changeable && <AskButton size="s" kind="plain" busy={act.busy} title={`Withdraw the invitation for ${i.candidate_name}?`} text="Their link stops working at once. To invite them again you create a new invitation." yes="Withdraw" no="Keep it" onYes={() => act.run(() => api.post(`/api/invites/${i.id}/revoke/`), 'Invitation withdrawn')}>Withdraw</AskButton>}
                {!i.interview && owner && (i.status === 'revoked' || i.expired) && <AskButton size="s" kind="plain" busy={act.busy} title={`Erase ${i.candidate_name}?`} text="Their name, address and resume are deleted for good. Use this when somebody asks for it." yes="Erase" no="Keep it" onYes={() => act.run(() => api.delete(`/api/invites/${i.id}/`), 'Erased')}>Erase</AskButton>}
              </div>}</td>
            </tr>
          ) })}</tbody>
        </table></div>
      )}
      {q.hasNextPage && <div className="row"><Button size="s" busy={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>Show more</Button><span className="muted">{q.rows?.length} of {q.count} shown</span></div>}
      {moving && <Reschedule key={moving.id} invite={moving} mail={mail} onClose={() => setMoving(null)} />}
      <Dialog open={open} onClose={close} title={link ? `Link for ${link.candidate_name}` : ready ? 'Invite a candidate' : 'One step before you invite'} description={link ? linkText : undefined}>
        {!ready && !link ? (
          <div className="stack">
            <p>{job.competencies.length ? (job.status === 'closed' ? 'This job is closed, and the links of people who have not started do not work. Open it again to invite somebody.' : 'This job is still a draft. Open it to invite candidates.') : `“${job.title}” has no questions yet, so the interviewer would not know what to ask. The AI can write them from the job title and description now. You can change them at any time.`}</p>
            {prepare.error && <Note tone="bad">{prepare.error.message}</Note>}
            {unsaved && <Note tone="warn">You have changed this job without saving. Save it first, so that nothing you wrote is lost.</Note>}
            <div className="actions"><Button kind="ink" busy={prepare.busy} disabled={unsaved} onClick={getReady}><PenLine size={18} aria-hidden />{job.competencies.length ? 'Open the job' : 'Write the questions'}</Button><Button kind="plain" onClick={close}>Not now</Button></div>
            {prepare.busy && !job.competencies.length && <p className="hint" role="status">Writing questions. This takes about ten seconds.</p>}
          </div>
        ) : link ? <div className="stack"><CopyField label="Interview link" value={link.url ?? ''} /><div><a className={btn('tonal')} href={link.url} target="_blank" rel="noreferrer">See what the candidate sees</a></div>{link.starts_at && <p><strong>{dateTimeLong(link.starts_at)}</strong>, in your time zone</p>}<p className="hint">For security the link is shown only now. If it gets lost, create a new one.</p></div> : (
          <form className="stack" onSubmit={onSubmit((d) => void act.run(() => api.post<Invite>('/api/invites/', { job: job.id, candidate_name: d.name, candidate_email: d.email, ...when.value, language: d.language, accommodations: adjust })).then((r) => r && setLink(r)))}>
            <Input label="Name" name="name" required maxLength={255} autoFocus error={act.field('candidate_name')} />
            <Input label="E-mail" name="email" type="email" required error={act.field('candidate_email')} />
            <WhenFields w={when} error={act.field('starts_at')} />
            <div>
              <Select label="Language" name="language" options={[['', `As in the job (${me.data?.languages[job.language] ?? job.language})`], ...Object.entries(me.data?.languages ?? {})]} />
            </div>
            <fieldset className="stack-s"><legend className="label">Adjustments the candidate asked for</legend>{Object.entries(ACCOMMODATIONS).map(([k, l]) => <Checkbox key={k} checked={adjust.includes(k)} onChange={(e) => setAdjust(e.target.checked ? [...adjust, k] : adjust.filter((a) => a !== k))}>{l}</Checkbox>)}</fieldset>
            {act.error && !Object.keys(act.error.fields).length && <Note tone="bad">{act.error.message}</Note>}
            <Button type="submit" kind="ink" busy={act.busy}>{mail ? 'Send invitation' : 'Create the link'}</Button>
          </form>
        )}
      </Dialog>
    </section>
  )
}

/** What became of the invitation e-mail. */
function Delivery({ invite: i, writes }: { invite: Invite; writes: boolean }) {
  if (!i.email_status) return null
  return (
    <span className={i.email_status === 'failed' ? 'error' : 'hint'} style={{ display: 'block', maxWidth: 270, paddingTop: 4 }}>
      {i.email_status === 'sent' ? `E-mail sent${i.emailed_at ? ` ${dateTime(i.emailed_at)}` : ''}`
        : i.email_status === 'queued' ? 'E-mail is being sent'
          : `The e-mail could not be sent.${writes ? ' Check the address: if it is wrong, withdraw and invite again. If it is right, use “New link” and send them the copy yourself.' : ''}`}
    </span>
  )
}
