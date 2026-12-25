import { Check, MonitorUp } from 'lucide-react'
import QRCode from 'qrcode'
import { useCallback, useEffect, useRef, useState } from 'react'
import { wait } from '../lib/format'
import { Button, CopyField, Note, Select, useAction } from '../ui'
import { useUntil } from './Countdown'
import { candidateApi, Connection, type Credentials } from './connection'
import { cameraProblem, loudness, openCamera, Stills } from './media'

export interface Devices { stream: MediaStream; ctx: AudioContext; screen: MediaStream | null }

/** Tells people what to fix while they can still fix it, and lets the analysis learn how they normally sit. */
export function DeviceCheck({ token, cred, resuming, needScreen, needPhone, startsAt, serverTime, receivedAt, onReady }: { token: string; cred: Credentials; resuming: boolean; needScreen: boolean; needPhone: boolean; startsAt: string | null; serverTime: string; receivedAt: number; onReady: (d: Devices) => void }) {
  const video = useRef<HTMLVideoElement>(null)
  const meter = useRef<HTMLDivElement>(null)
  const link = useRef<Connection | null>(null)
  const kept = useRef(false)
  const [stream, setStream] = useState<MediaStream | null>(null)
  const [problem, setProblem] = useState('')
  const [choice, setChoice] = useState<{ camera?: string; mic?: string }>({})
  const [list, setList] = useState<MediaDeviceInfo[]>([])
  const [heard, setHeard] = useState(false)
  const [faces, setFaces] = useState<number | null>(null)
  const [advice, setAdvice] = useState<string[] | null>(null)
  const [screen, setScreen] = useState<MediaStream | null>(null)
  const [phone, setPhone] = useState(false)
  const [full, setFull] = useState(false)
  const start = useAction()
  const early = useUntil(startsAt, serverTime, receivedAt)

  const open = useCallback(async () => {
    setProblem('')
    try {
      const s = await openCamera(choice.camera, choice.mic)
      setStream(s)
      setList(await navigator.mediaDevices.enumerateDevices())
    } catch (e) {
      setProblem(cameraProblem(e))
    }
  }, [choice])
  // opening a device is an external side effect that belongs to this effect
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { void open() }, [open])

  useEffect(() => {
    if (!stream) return
    if (video.current) video.current.srcObject = stream
    const c = new Connection(cred, stream, {
      message: (m) => { if (m.type === 'status') setFaces(m.faces) },
      connection: (s) => setFull(s === 'full'),
      ended: (how) => setProblem(how === 'replaced' ? 'This page was opened somewhere else. Continue there, or reload this page.' : 'The connection to the camera check was lost. Reload this page.'),
    }, () => candidateApi.begin(token))
    link.current = c
    // An interview that is going on is only taken up again in the interview itself. The software knows this face already, and rules such as
    // "share your screen" would count against somebody who is still setting up.
    if (!resuming) c.openCheck()

    let ctx: AudioContext, a: AnalyserNode
    const hear = () => {
      ctx = new AudioContext()
      // the sound device can fail for a moment, for example when headphones are connected; without this the page would never hear anything again
      ctx.addEventListener('error', () => { void ctx.close().catch(() => undefined); again = setTimeout(hear, 400) })
      void ctx.resume()
      a = ctx.createAnalyser()
      a.fftSize = 512
      ctx.createMediaStreamSource(stream).connect(a)
    }
    let again: ReturnType<typeof setTimeout> | undefined
    hear()
    const scratch = new Float32Array(512)
    let loud = 0
    const id = setInterval(() => {
      const v = loudness(a, scratch)
      meter.current?.style.setProperty('--level', String(v))
      loud = v > 0.12 ? loud + 1 : Math.max(0, loud - 0.2)
      if (loud > 5) setHeard(true)
    }, 60)
    return () => {
      clearInterval(id)
      clearTimeout(again)
      void ctx.close().catch(() => undefined)
      void c.close()
      if (!kept.current) stream.getTracks().forEach((t) => t.stop())
    }
  }, [stream, cred, token, resuming])

  const share = async () => {
    try {
      const s = await navigator.mediaDevices.getDisplayMedia({ video: { displaySurface: 'monitor' }, audio: false })
      if (s.getVideoTracks()[0]?.getSettings().displaySurface !== 'monitor') {
        s.getTracks().forEach((t) => t.stop())
        setProblem('Choose "Entire screen" in the sharing window, not a window or a tab.')
        return
      }
      setProblem('')
      s.getVideoTracks()[0]!.addEventListener('ended', () => setScreen(null), { once: true })
      setScreen(s)
    } catch {
      setProblem('Screen sharing was not started. This interview needs it.')
    }
  }

  const go = (anyway: boolean) => start.run(async () => {
    // must happen while the click still counts as a user action
    const ctx = new AudioContext()
    await ctx.resume()
    void document.documentElement.requestFullscreen?.().catch(() => undefined)
    if (!anyway) {
      const stills = new Stills(stream!, 640, 0.8)
      await new Promise((ok) => setTimeout(ok, 400))
      const picture = await stills.grab(cred.max_frame_bytes)
      stills.stop()
      if (picture) {
        const r = await candidateApi.preflight(cred, picture)
        if (!r.ready) {
          setAdvice(r.instructions)
          void ctx.close()
          if (document.fullscreenElement) void document.exitFullscreen()
          return
        }
      }
    }
    await link.current?.close()              // hands the calibration over to the interview
    await candidateApi.start(cred)
    kept.current = true
    onReady({ stream: stream!, ctx, screen })
  })

  const kinds = (k: MediaDeviceKind): [string, string][] => list.filter((d) => d.kind === k && d.deviceId).map((d, i) => [d.deviceId, d.label || `Device ${i + 1}`])
  const cams = kinds('videoinput'), mics = kinds('audioinput')
  const change = (c: typeof choice) => { stream?.getTracks().forEach((t) => t.stop()); setHeard(false); setFaces(null); setAdvice(null); setChoice(c) }

  return (
    <>
      <h1>Check your camera and microphone</h1>
      <div className="check-grid">
        <div className="mirror">
          <video ref={video} autoPlay muted playsInline aria-label="Your camera" />
          <div className="face-guide" data-ok={resuming || faces === 1} aria-hidden />
        </div>
        <div className="stack">
          <ul className="ticks" aria-live="polite">
            {!resuming && <Tick ok={faces === 1}>{faces === null ? 'Looking for your face' : faces === 0 ? 'We cannot see your face yet' : faces === 1 ? 'We can see you' : 'More than one person is in view'}</Tick>}
            <Tick ok={heard}>{heard ? 'We can hear you' : 'Say a sentence so we can hear you'}</Tick>
            {needPhone && <Tick ok={phone}>{phone ? 'Your phone is connected' : 'Connect your phone'}</Tick>}
            {needScreen && <Tick ok={Boolean(screen)}>{screen ? 'Your screen is shared' : 'Share your entire screen'}</Tick>}
          </ul>
          {needPhone && <PhoneLink cred={cred} on={phone} onChange={setPhone} />}
          <div className="meter" ref={meter} aria-hidden><i /></div>
          {cams.length > 1 && <Select label="Camera" options={cams} value={choice.camera ?? stream?.getVideoTracks()[0]?.getSettings().deviceId} onChange={(e) => change({ ...choice, camera: e.target.value })} />}
          {mics.length > 1 && <Select label="Microphone" options={mics} value={choice.mic ?? stream?.getAudioTracks()[0]?.getSettings().deviceId} onChange={(e) => change({ ...choice, mic: e.target.value })} />}
          {needScreen && !screen && <div><Button onClick={() => void share()}><MonitorUp size={18} aria-hidden />Share your screen</Button></div>}
        </div>
      </div>
      {problem && <Note tone="bad">{problem} {!stream && <Button size="s" onClick={() => void open()}>Try again</Button>}</Note>}
      {full && <Note tone="warn">All interview places are taken at the moment. You are waiting in line: this page goes on by itself, and nothing is lost.</Note>}
      {advice && <Note tone="warn"><strong>This would make the interview go better:</strong><ul className="bullets">{advice.map((a) => <li key={a}>{a}</li>)}</ul></Note>}
      {start.error && <Note tone="bad">{start.error.message}</Note>}
      <div className="actions">
        <Button kind="ink" size="l" busy={start.busy} disabled={!stream || !heard || full || (needScreen && !screen) || (needPhone && !phone) || early > 0} onClick={() => void go(false)}>{advice ? 'Check again and start' : 'Start the interview'}</Button>
        {advice && <Button size="l" kind="plain" disabled={start.busy || early > 0} onClick={() => void go(true)}>Start anyway</Button>}
        <p className="muted" role="status">{early > 0 ? `You are early. You can start in ${wait(early)}; keep this page open.` : resuming ? 'Your interview waits a few minutes for you. Nothing you said is lost.' : 'The page switches to full screen and the interviewer speaks first.'}</p>
      </div>
    </>
  )
}

/** QR code for the phone; asks the server every few seconds whether its pictures arrive. */
function PhoneLink({ cred, on, onChange }: { cred: Credentials; on: boolean; onChange: (on: boolean) => void }) {
  const [code, setCode] = useState('')
  const [url, setUrl] = useState('')
  const tell = useRef(onChange)
  useEffect(() => { tell.current = onChange })
  useEffect(() => {
    let gone = false, drawn = false
    const look = async () => {
      const r = await candidateApi.sideCamera(cred).catch(() => null)
      if (gone || !r) return
      tell.current(r.connected)
      if (!drawn) { drawn = true; setUrl(r.url); const svg = await QRCode.toString(r.url, { type: 'svg', margin: 1, color: { dark: '#111318', light: '#ffffff' } }); if (!gone) setCode(`data:image/svg+xml;utf8,${encodeURIComponent(svg)}`) }
    }
    void look()
    const id = setInterval(() => void look(), 3000)
    return () => { gone = true; clearInterval(id) }
  }, [cred])
  return (
    <div className="phone">
      {!on && code && <img src={code} alt="QR code that opens the second camera on your phone" />}
      <div><strong>{on ? 'Your phone is filming' : 'Add your phone as a second camera'}</strong><p className="hint">{on ? 'Leave it where it is.' : 'Scan this code with your phone, and stand it so that it sees you and your desk.'}</p>
        {!on && url && <details><summary>You cannot scan it?</summary><p className="hint">Send this address to your phone and open it there.</p><CopyField label="Address for your phone" value={url} /></details>}</div>
    </div>
  )
}

const Tick = ({ ok, children }: { ok: boolean; children: React.ReactNode }) => <li data-ok={ok}><span aria-hidden>{ok && <Check size={15} strokeWidth={3} />}</span>{children}</li>
