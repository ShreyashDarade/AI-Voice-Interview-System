import { Maximize, MonitorUp, PhoneOff } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { clock } from '../lib/format'
import { Button, Dialog, Note } from '../ui'
import { VoiceForm, type Voice } from '../ui/VoiceForm'
import { loudness } from './media'
import { candidateApi, Connection, type Credentials, type Ending, type Warning } from './connection'
import type { Exercise } from '../lib/types'
import type { Devices } from './DeviceCheck'
import { LiveLook, Warnings, type Look } from './Warnings'
import { ExercisePanel } from './ExercisePanel'

interface Line { speaker: 'candidate' | 'interviewer'; text: string }
type Props = { token: string; cred: Credentials; devices: Devices; info: { practice: boolean; job: { title: string }; organisation: string; require_screen_share: boolean }; onEnd: (how: Ending, message?: string) => void }

export function Room({ token, cred, devices, info, onEnd }: Props) {
  const self = useRef<HTMLVideoElement>(null)
  const link = useRef<Connection | null>(null)
  const end = useRef(onEnd)
  const [levels, setLevels] = useState<{ mic: AnalyserNode; speaker: AnalyserNode } | null>(null)
  const [state, setState] = useState<'connecting' | 'live' | 'reconnecting' | 'full'>('connecting')
  const [lines, setLines] = useState<Line[]>([])
  const [current, setCurrent] = useState<Line | null>(null)
  const noticed = useRef(0)
  const [warnings, setWarnings] = useState<(Warning & { id: number })[]>([])
  const [unclear, setUnclear] = useState(false)
  const [seen, setSeen] = useState<{ look: Look; faces: number; objects: string[] } | null>(null)
  const [clockBase, setClock] = useState<{ startedAt: number; minutes: number; skew: number } | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const [speaking, setSpeaking] = useState(false)
  const [floor, setFloor] = useState(false)                // the interviewer has finished its opening and listens
  const [asking, setAsking] = useState(false)
  const [full, setFull] = useState(true)
  const [exercise, setExercise] = useState<{ question: number; data: Exercise } | null>(null)
  const [phone, setPhone] = useState(true)
  const [sharing, setSharing] = useState(Boolean(devices.screen))

  useEffect(() => { end.current = onEnd })

  useEffect(() => {
    if (self.current) self.current.srcObject = devices.stream
    const c = new Connection(cred, devices.stream, {
      connection: (s) => setState(s === 'open' ? 'live' : s),
      ended: (how, message) => end.current(how, message),
      sound: (mic, speaker) => setLevels({ mic, speaker }),
      message: (m) => {
        if (m.type === 'ready' && m.started_at && m.server_time) {
          setClock({ startedAt: Date.parse(m.started_at), minutes: m.duration_minutes ?? 30, skew: Date.parse(m.server_time) - Date.now() })
          if (m.turns?.length) { setLines(m.turns as Line[]); setFloor(true) }
        } else if (m.type === 'voice') setState(m.status === 'connected' ? 'live' : 'reconnecting')
        else if (m.type === 'transcript') {
          if (m.final) { setLines((l) => [...l, { speaker: m.speaker, text: m.text }]); setCurrent(null) }
          else setCurrent({ speaker: m.speaker, text: m.text })
        } else if (m.type === 'exercise') setExercise({ question: m.question, data: { prompt: m.prompt, function: m.function, starter: m.starter, tests: m.tests } })
        else if (m.type === 'side_camera') setPhone(m.on)
        else if (m.type === 'speech') setSpeaking(m.on)
        else if (m.type === 'floor') setFloor(true)
        else if (m.type === 'notice') { const id = ++noticed.current; setWarnings((l) => [{ ...m, id }, ...l.filter((w) => w.kind !== m.kind)].slice(0, 2)) }
        else if (m.type === 'unclear') setUnclear(true)
        else if (m.type === 'status' && m.attention !== undefined) setSeen((s) => ({ look: m.attention ?? null, faces: m.faces, objects: m.objects ?? s?.objects ?? [] }))
      },
    }, () => candidateApi.begin(token))
    link.current = c
    let gone = false
    void c.openInterview(devices.ctx).then(() => {
      if (gone) return
      if (devices.screen) c.shareScreen(devices.screen)
    })
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => { gone = true; window.removeEventListener('beforeunload', warn); void c.close() }
  }, [token, cred, devices])

  useEffect(() => {
    const id = setInterval(() => { setNow(Date.now()); setFull(Boolean(document.fullscreenElement)) }, 1000)
    return () => clearInterval(id)
  }, [])
  useEffect(() => {
    if (!warnings.length) return
    const id = setTimeout(() => setWarnings((l) => l.slice(0, -1)), 9000)
    return () => clearTimeout(id)
  }, [warnings])
  useEffect(() => {
    if (!unclear) return
    const id = setTimeout(() => setUnclear(false), 8000)
    return () => clearTimeout(id)
  }, [unclear])
  useEffect(() => {
    const t = devices.screen?.getVideoTracks()[0]
    const stop = () => setSharing(false)
    t?.addEventListener('ended', stop)
    return () => t?.removeEventListener('ended', stop)
  }, [devices])

  const reshare = async () => {
    try {
      const s = await navigator.mediaDevices.getDisplayMedia({ video: { displaySurface: 'monitor' } })
      link.current?.shareScreen(s)
      s.getVideoTracks()[0]!.addEventListener('ended', () => setSharing(false), { once: true })
      setSharing(true)
    } catch { /* the candidate closed the picker; the prompt stays */ }
  }

  // Only the candidate moves the form: the server hears speech, and the page follows its loudness. The interviewer's own voice,
  // which can leak from the loudspeaker into the microphone, does nothing.
  const heard = useRef(false)
  useEffect(() => { heard.current = speaking })
  const scratch = useRef(new Float32Array(512))
  const listen = useCallback((): Voice => {
    if (!levels) return { level: 0, speaking: false }
    const level = loudness(levels.mic, scratch.current)
    const other = loudness(levels.speaker, scratch.current) > 0.02
    return { level, speaking: heard.current || (!other && level > 0.1) }
  }, [levels])

  const elapsed = clockBase ? now + clockBase.skew - clockBase.startedAt : 0
  const left = clockBase ? clockBase.minutes * 60_000 - elapsed : null
  const question = current?.speaker === 'interviewer' ? current : [...lines].reverse().find((l) => l.speaker === 'interviewer')
  const last = lines.at(-1)
  const answer = current?.speaker === 'candidate' ? current.text : last?.speaker === 'candidate' && !current ? last.text : ''

  return (
    <div className="room" data-coding={Boolean(exercise)}>
      <header className="room-head">
        <p><strong>{info.job.title}</strong><span className="muted">{info.organisation}</span></p>
        <p className="sr" role="status">{left === null || left <= 0 ? '' : left <= 60_000 ? 'Less than one minute left' : left <= 300_000 ? 'Less than five minutes left' : ''}</p>
        <p className="time" aria-live="off">{left === null ? '' : left > 0 ? `${clock(left)} left` : 'Wrapping up'}</p>
        <Button kind="red" onClick={() => setAsking(true)}><PhoneOff size={18} aria-hidden /><span>End interview</span></Button>
      </header>
      <div className="room-notes" aria-live="assertive">
        <Warnings list={warnings} />
        {unclear && <Note tone="warn">We heard sound, but no words we could understand. Please answer again, clearly and close to the microphone.</Note>}
        {info.require_screen_share && !sharing && <Note tone="bad">Your screen is no longer shared. <Button size="s" onClick={() => void reshare()}><MonitorUp size={16} aria-hidden />Share it again</Button></Note>}
        {!phone && <Note tone="warn">Your phone is not filming any more. Check that its page is still open.</Note>}
        {!full && document.fullscreenEnabled && <Note>You left full screen. <Button size="s" onClick={() => void document.documentElement.requestFullscreen()}><Maximize size={16} aria-hidden />Go back</Button></Note>}
      </div>

      <main id="main" className="room-main">
        <VoiceForm listen={listen} />
        <p className="room-state" role="status">
          {state === 'connecting' ? 'Connecting you to the interviewer' : state === 'full' ? 'All places are taken at the moment. Stay on this page: it goes on by itself, and you get the time back.' : state === 'reconnecting' ? 'Reconnecting. Please stay on this page.' : !floor ? 'The interviewer speaks first' : speaking ? 'Listening to you' : 'Speak whenever you are ready. You can interrupt.'}
        </p>
        <h1 className="question" aria-live="polite">{question?.text ?? ' '}</h1>
        {exercise && <ExercisePanel key={exercise.question} keep={`code:${cred.session_id}:${exercise.question}`} question={exercise.question} exercise={exercise.data} onSubmit={(s) => link.current?.sendCode(s)} />}
        <p className="answer" aria-hidden>{answer.length > 220 ? `…${answer.slice(-220)}` : answer}</p>
      </main>

      <div className="self" data-warn={warnings.length > 0}><video ref={self} autoPlay muted playsInline aria-label="Your camera" />{info.practice && seen && <LiveLook {...seen} />}</div>

      <Dialog open={asking} onClose={() => setAsking(false)} title="End the interview now?" description={info.practice ? 'You get feedback on what you said so far. You cannot come back to this round.' : 'The conversation so far is sent to the hiring team. You cannot come back to it.'}>
        <div className="actions">
          <Button kind="red" onClick={() => { setAsking(false); void link.current?.finish() }}>End interview</Button>
          <Button kind="plain" onClick={() => setAsking(false)}>Keep going</Button>
        </div>
      </Dialog>
    </div>
  )
}
