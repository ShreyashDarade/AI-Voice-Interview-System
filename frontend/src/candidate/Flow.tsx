import { useQuery } from '@tanstack/react-query'
import { Camera, FileText, IdCard, Mic, MonitorUp, ShieldCheck, Smartphone, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, ApiError, part } from '../lib/api'
import { ACCOMMODATIONS, date, wait } from '../lib/format'
import { btn, Button, Checkbox, Loading, Mark, Note, TextArea, useAction, useTitle } from '../ui'
import './candidate.css'
import { candidateApi, type Credentials, type Ending } from './connection'
import { Appointment, useUntil } from './Countdown'
import { DeviceCheck, type Devices } from './DeviceCheck'
import { FairnessSurvey } from './FairnessSurvey'
import { IdStep } from './IdStep'
import { Room } from './Room'

interface InviteInfo {
  practice: boolean; interview: string | null; starts_at: string | null; opens_at: string | null; late_minutes: number; server_time: string
  organisation: string; job: { title: string; department: string; location: string }; candidate_name: string; duration_minutes: number
  language: string; resume: { filename: string } | null; require_screen_share: boolean; require_id: boolean; require_side_camera: boolean; expires_at: string
  status: string; accommodations: string[]; recording: boolean; retention: { evidence_days: number; interview_days: number }; consent_version: string; voice_provider: string
}
type Step = 'welcome' | 'resume' | 'id' | 'check' | 'room' | 'end'

const ENDED = ['completed', 'terminated', 'expired']
const FEEDBACK: Ending[] = ['completed', 'terminated', 'expired']

export default function CandidateFlow() {
  const token = part(useParams().token ?? '')
  const invite = useQuery({ queryKey: ['invite', token], queryFn: () => api.get<InviteInfo>(`/api/candidate/${token}/`), retry: (n, e) => !(e instanceof ApiError && e.status >= 400) && n < 3, refetchOnWindowFocus: false })
  const [step, setStep] = useState<Step>('welcome')
  const [cred, setCred] = useState<Credentials | null>(null)
  const [devices, setDevices] = useState<Devices | null>(null)
  const [ending, setEnding] = useState<{ how: Ending; message?: string } | null>(null)
  useTitle(invite.data ? `Interview for ${invite.data.job.title}` : 'Interview')

  // whatever happens, the camera light goes off with the page
  useEffect(() => () => { devices?.stream.getTracks().forEach((t) => t.stop()); devices?.screen?.getTracks().forEach((t) => t.stop()) }, [devices])

  if (invite.isPending) return <Shell><Loading label="Opening your invitation" /></Shell>
  if (invite.error) return <Shell><h1>This link does not work</h1><p className="lead">{invite.error.message}</p></Shell>
  const info = invite.data, receivedAt = invite.dataUpdatedAt
  const over = ending ?? (ENDED.includes(info.status) ? { how: info.status as Ending } : null)

  if (step === 'room' && cred && devices && !over)
    return <Room token={token} cred={cred} devices={devices} info={info} onEnd={(how, message) => { setEnding({ how, message }); setStep('end'); if (document.fullscreenElement) void document.exitFullscreen() }} />

  return (
    <Shell org={info.practice ? 'Practice interview' : info.organisation}>
      {over ? <TheEnd token={token} info={info} id={cred?.interview_id ?? info.interview} how={over.how} message={over.message} />
        : step === 'welcome' ? <Welcome token={token} info={info} receivedAt={receivedAt} onAgree={(c) => { setCred(c); setStep(info.require_id && info.status !== 'in_progress' ? 'id' : 'check') }} onResume={() => setStep('resume')} />
          : step === 'resume' ? <ResumeStep token={token} info={info} receivedAt={receivedAt} onBack={() => { void invite.refetch(); setStep('welcome') }} onDone={(c) => { setCred(c); setStep(info.require_id ? 'id' : 'check') }} />
            : step === 'id' && cred ? <IdStep cred={cred} onDone={() => setStep('check')} />
            : cred && <DeviceCheck token={token} cred={cred} resuming={info.status === 'in_progress'} needScreen={info.require_screen_share} needPhone={info.require_side_camera} startsAt={info.status === 'in_progress' ? null : info.starts_at} serverTime={info.server_time} receivedAt={receivedAt} onReady={(d) => { setDevices(d); setStep('room') }} />}
    </Shell>
  )
}

function Shell({ org, children }: { org?: string; children: React.ReactNode }) {
  return (
    <div className="cand">
      <header className="cand-head"><Mark /><span>{org ?? 'AI Voice Interview'}</span></header>
      <main id="main" className="cand-main">{children}</main>
    </div>
  )
}

/** Agreeing creates the interview (when nothing else is missing) and records consent before any camera is opened. */
async function agree(token: string): Promise<Credentials> {
  const c = await candidateApi.begin(token)
  if (!c.consented) await candidateApi.consent(c)
  return c
}

function Welcome({ token, info, receivedAt, onAgree, onResume }: { token: string; info: InviteInfo; receivedAt: number; onAgree: (c: Credentials) => void; onResume: () => void }) {
  const { run, busy, error } = useAction()
  const [ok, setOk] = useState(false)
  const needsResume = !info.resume && !info.interview
  const resuming = info.status === 'in_progress'
  const first = info.candidate_name.split(' ')[0]
  const untilDoor = useUntil(resuming ? null : info.opens_at, info.server_time, receivedAt), untilStart = useUntil(resuming ? null : info.starts_at, info.server_time, receivedAt)
  return (
    <>
      <h1>{resuming ? `Welcome back, ${first}` : `Hello ${first}, this is your interview for ${info.job.title}`}</h1>
      <p className="lead">
        {resuming ? 'Your interview is still open. Check your camera again and carry on where you stopped.'
          : info.practice ? `The AI interviewer will talk with you for about ${info.duration_minutes} minutes in ${info.language}, as in a real interview. Your feedback is ready shortly after. Only you can see it.`
            : `An AI interviewer will talk with you for about ${info.duration_minutes} minutes in ${info.language}. A person at ${info.organisation} reviews the conversation and makes the decision.`}
      </p>
      {info.starts_at && !resuming && <Appointment token={token} startsAt={info.starts_at} late={info.late_minutes} untilDoor={untilDoor} untilStart={untilStart} />}
      <ul className="needs">
        <li><Camera aria-hidden />A camera and good light on your face</li>
        <li><Mic aria-hidden />A microphone, best with headphones</li>
        <li><ShieldCheck aria-hidden />A quiet room to yourself</li>
        {info.require_id && <li><IdCard aria-hidden />A passport, driving licence or ID card</li>}
        {info.require_side_camera && <li><Smartphone aria-hidden />Your phone, to film your desk from the side</li>}
        {info.require_screen_share && <li><MonitorUp aria-hidden />Your whole screen, shared during the interview</li>}
      </ul>

      <section className="terms" aria-labelledby="terms">
        <h2 id="terms">What happens to your data</h2>
        {info.practice ? (
          <dl>
            <dt>Conversation</dt>
            <dd>Your voice is sent to the service that runs the interviewer: {info.voice_provider}. It is written down{info.recording && ' and recorded'} so that you can hear yourself, and an AI writes your feedback. Your resume is read by an AI model as well.</dd>
            <dt>Camera</dt>
            <dd>Software on this server watches what a company would watch: whether you look at the screen, phones, books and other people in view. It warns you at once and keeps a still picture of that moment for your feedback. The video is not recorded, and your face is not used to identify you.</dd>
            <dt>Who sees it</dt>
            <dd>Only you. Pictures are deleted after {info.retention.evidence_days} days, the rest after {info.retention.interview_days} days, or everything at once when you delete the round.</dd>
          </dl>
        ) : (
          <dl>
            <dt>Conversation</dt>
            <dd>Your voice is sent to the service that runs the interviewer: {info.voice_provider}. It is written down{info.recording && ' and recorded'}. An AI drafts scores from the text, and a person checks them. Your resume is read by an AI model as well.</dd>
            <dt>Camera{info.require_screen_share && ' and screen'}</dt>
            <dd>Software on our own servers checks that you are present and alone, where you are looking, and whether phones or other screens are in view{info.require_side_camera && ', also through your phone'}. It also notes whether another voice answers. The video is not recorded. You are warned at once when something is noted, and a still picture of that moment is kept for a person to look at. Nobody measures your emotions or personality.</dd>
            {info.require_id && <><dt>Identity document</dt><dd>Its photo is compared with your face and its text with your name, on our own servers. The picture is thrown away; only the result is kept.</dd></>}
            <dt>Browser</dt>
            <dd>Leaving the tab, copying and pasting, and connecting another display are noted.</dd>
            <dt>How long</dt>
            <dd>Pictures are deleted after {info.retention.evidence_days} days, everything else after {info.retention.interview_days} days, or earlier if you ask {info.organisation}.</dd>
            <dt>Your choice</dt>
            <dd>If you need an adjustment, or would rather talk to a person, tell {info.organisation} before you start.{info.accommodations.length > 0 && ` Already arranged for you: ${info.accommodations.map((a) => (ACCOMMODATIONS[a] ?? a).toLowerCase()).join(', ')}.`}</dd>
          </dl>
        )}
        <Checkbox checked={ok} onChange={(e) => setOk(e.target.checked)}>{info.practice ? 'I have read this and want to start.' : 'I have read this and agree to be interviewed this way.'}</Checkbox>
      </section>
      {error && <Note tone="bad">{error.message}</Note>}
      <div className="actions">
        <Button kind="ink" size="l" disabled={!ok || (untilDoor > 0 && !needsResume)} busy={busy} onClick={() => needsResume ? onResume() : void run(() => agree(token)).then((c) => c && onAgree(c))}>
          {needsResume ? 'Continue to your resume' : 'Continue to the camera check'}
        </Button>
        {!resuming && <p className="muted">{untilDoor > 0 ? `Come back to this page. The door opens in ${wait(untilDoor)}.` : info.starts_at ? '' : `Open until ${date(info.expires_at)}`}</p>}
      </div>
    </>
  )
}

function ResumeStep({ token, info, receivedAt, onBack, onDone }: { token: string; info: InviteInfo; receivedAt: number; onBack: () => void; onDone: (c: Credentials) => void }) {
  const untilDoor = useUntil(info.opens_at, info.server_time, receivedAt)
  const upload = useAction()
  const next = useAction()
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<{ filename: string; skills: string[] } | null>(null)
  const [over, setOver] = useState(false)
  const send = (f: File | undefined) => {
    if (!f) return
    const form = new FormData()
    form.append('file', f)
    void upload.run(() => api.post<{ filename: string; skills: string[] }>(`/api/candidate/${token}/resume/`, form)).then((r) => r && setFile(r))
  }
  return (
    <>
      <h1>Add your resume</h1>
      <p className="lead">The interviewer uses it to ask about work you have really done.</p>
      <button type="button" className={`drop${over ? ' drop--over' : ''}`} disabled={upload.busy} onClick={() => input.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files[0]) }}>
        {file ? <FileText size={28} aria-hidden /> : <Upload size={28} aria-hidden />}
        <strong>{upload.busy ? 'Reading your resume' : file ? file.filename : 'Choose a file or drop it here'}</strong>
        <span className="muted">{file ? 'Choose another file to replace it' : 'PDF, Word, LaTeX, OpenDocument, RTF, text or a photo, up to 10 MB'}</span>
      </button>
      <input ref={input} type="file" accept=".pdf,.docx,.odt,.rtf,.txt,.md,.markdown,.html,.htm,.tex,.latex,.png,.jpg,.jpeg" hidden onChange={(e) => { send(e.target.files?.[0]); e.target.value = '' }} />
      {file && file.skills.length > 0 && <p className="muted">Found in it: {file.skills.join(', ')}.</p>}
      {(upload.error ?? next.error) && <Note tone="bad">{(upload.error ?? next.error)!.message}</Note>}
      <div className="actions">
        {untilDoor > 0 ? <Button kind="ink" size="l" disabled={!file || upload.busy} onClick={onBack}>Save my resume</Button>
          : <Button kind="ink" size="l" disabled={!file || upload.busy} busy={next.busy} onClick={() => void next.run(() => agree(token)).then((c) => c && onDone(c))}>Continue to the camera check</Button>}
        <Button kind="plain" size="l" disabled={upload.busy || next.busy} onClick={onBack}>Back</Button>
        {untilDoor > 0 && file && <p className="muted">All set for now. The door opens in {wait(untilDoor)}.</p>}
      </div>
    </>
  )
}

const PRACTICE: Partial<Record<Ending, string>> = {
  completed: '', terminated: 'It was ended before the last question.', expired: 'You were away for too long, so this round was closed.',
  lost: 'We could not reconnect in time. Reload this page, or open the round again from your practice page.',
  voice: 'Your AI provider does not answer right now, or your key has used up what it allows. Nothing is lost: this round waits half an hour for you. Check your key, then reload this page.',
}
const ENDINGS: Record<Ending, (org: string) => [string, string]> = {
  completed: (org) => ['That was your interview. Thank you.', `${org} now has the conversation. A person will review it and get back to you.`],
  terminated: (org) => ['The interview has ended', `It was ended before the last question. ${org} will look at what happened; you can contact them if you think this was a mistake.`],
  expired: (org) => ['This interview is closed', `You were away for too long. ${org} has everything that was said until then, and a person decides how to go on. Contact them if something went wrong.`],
  voice: (org) => ['The interviewer cannot be reached', `This is not your fault, and nothing you said is lost. Your interview waits half an hour, and you get the time back. Reload this page to try again, or tell ${org} if it stays like this.`],
  replaced: () => ['The interview is open somewhere else', 'You opened it in another tab or on another device. Continue there, or reload this page to take it back.'],
  lost: () => ['The connection was lost', 'We could not reconnect. Reload this page soon: your interview waits only a few minutes. If it has closed, contact the hiring team.'],
  full: () => ['All interview places are taken right now', 'Nothing is lost. Your interview waits half an hour, and you get the time back. Reload this page in a few minutes.'],
}

const PracticeEnd = ({ id }: { id?: string | null }) => (
  <div className="stack"><p className="lead">Now see how it went: feedback on every answer, a stronger way to say it, and your recording.</p>
    <div className="actions"><Link className={btn('ink', 'l')} to={id ? `/practice/${id}` : '/practice'}>See your feedback</Link></div></div>
)

function TheEnd({ token, info, id, how, message }: { token: string; info: InviteInfo; id?: string | null; how: Ending; message?: string }) {
  const [title, forCompany] = ENDINGS[how](info.organisation), text = info.practice ? PRACTICE[how] ?? forCompany : forCompany
  const { run, busy, error } = useAction()
  const [rating, setRating] = useState(0)
  const [words, setWords] = useState('')
  const [sent, setSent] = useState(false)
  return (
    <>
      <h1>{title}</h1>
            {text && <p className="lead">{how === 'terminated' && message ? `${message} ` : ''}{text}</p>}
      {info.practice && FEEDBACK.includes(how) && <PracticeEnd id={id} />}
      {how === 'completed' && !info.practice && (sent ? <Note tone="good">Your feedback was sent. You can close this page.</Note> : (
        <form className="stack feedback" onSubmit={(e) => { e.preventDefault(); void run(() => api.post(`/api/candidate/${token}/feedback/`, { rating, feedback: words })).then((r) => r !== undefined && setSent(true)) }}>
          <fieldset>
            <legend className="label">How was talking to an AI interviewer?</legend>
            <div className="rating">
              {['Bad', 'Poor', 'Fine', 'Good', 'Great'].map((l, i) => (
                <label key={l}><input type="radio" name="rating" checked={rating === i + 1} onChange={() => setRating(i + 1)} /><span>{l}</span></label>
              ))}
            </div>
          </fieldset>
          <TextArea label="Anything we should know? (optional)" value={words} maxLength={2000} onChange={(e) => setWords(e.target.value)} />
          {error && <Note tone="bad">{error.message}</Note>}
          <div className="actions"><Button type="submit" busy={busy} disabled={!rating}>Send feedback</Button></div>
        </form>
      ))}
      {how === 'completed' && sent && <FairnessSurvey token={token} />}
      {['replaced', 'lost', 'full', 'voice'].includes(how) && <div className="actions"><Button kind="ink" onClick={() => location.reload()}>Reload this page</Button></div>}
    </>
  )
}
