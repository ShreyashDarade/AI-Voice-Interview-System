/** One interview session's socket: frames, telemetry, heartbeats, audio and reconnects. No React in here. */
import { api, ApiError } from '../lib/api'
import type { Exercise } from '../lib/types'
import { EchoGate, Microphone, Speaker, Stills } from './media'
import { signer, watchBrowser } from './telemetry'

export interface Credentials {
  interview_id: string; session_id: string; state: string; consented: boolean
  candidate_token: string; telemetry_key: string; frame_rate_hz: number; max_frame_bytes: number; ws_path: string; voice_ws_path: string
}
export interface Ready {
  type: 'ready'; started_at?: string; server_time?: string; duration_minutes?: number; next_telemetry_seq: number
  strikes: number; max_strikes: number; require_screen_share: boolean; turns?: { speaker: string; text: string }[]
}
/** One observation, told to the candidate the moment it is made. */
export interface Warning { type: 'notice'; kind: string; level: string; message: string; times: number; pictured: boolean; strikes: number; max_strikes: number }
export type Message =
  | Ready
  | ({ type: 'exercise'; question: number } & Exercise)
  | { type: 'side_camera'; on: boolean }
  | { type: 'status'; faces: number; calibrated: boolean; attention?: 'screen' | 'away' | 'down' | null; objects?: string[] | null }
  | Warning
  | { type: 'unclear' }
  | { type: 'terminated'; message: string }
  | { type: 'completed' }
  | { type: 'interrupted' }
  | { type: 'floor' }                                                // the opening is over: from now on the interviewer listens
  | { type: 'speech'; on: boolean }
  | { type: 'voice'; status: 'connected' | 'reconnecting' | 'unavailable' }
  | { type: 'transcript'; speaker: 'candidate' | 'interviewer'; text: string; final: boolean }
  | { type: 'error'; code: string; message?: string }

export type Ending = 'completed' | 'terminated' | 'replaced' | 'lost' | 'full' | 'expired' | 'voice'
export interface Handlers {
  message: (m: Message) => void
  connection: (state: 'open' | 'reconnecting' | 'full') => void
  ended: (how: Ending, message?: string) => void
  /** The sound is ready, or ready again after the sound device had failed. */
  sound?: (mic: AnalyserNode, speaker: AnalyserNode) => void
}

const TAG_AUDIO = 1, TAG_CAMERA = 2, TAG_SCREEN = 3
const RETRY_FOR_MS = 80_000                  // the server keeps an interrupted interview open for 90 s
const FULL = 4429, WAIT_FOR_PLACE_MS = 600_000      // no place free: the server gives the time back, so the page waits in line
const NO_VOICE = 4002                         // the interviewer (the voice model) cannot be reached
const FINAL: Record<number, Ending> = { 1000: 'completed', 4003: 'terminated', 4009: 'replaced', 4010: 'completed' }

export class Connection {
  private ws: WebSocket | null = null
  private closed = false
  private seq = 0
  private frame = 0
  private pending: { kind: string; ts: number; data: Record<string, unknown> }[] = []
  private cleanups: (() => void)[] = []
  private firstDrop = 0
  private wait = 500
  private voiceFailed = false
  private noPlace = false
  private settled: ReturnType<typeof setTimeout> | undefined
  private leaving = false
  private screen: MediaStreamTrack | null = null
  private endMessage: string | undefined
  speaker: Speaker | null = null
  microphone: Microphone | null = null

  constructor(private cred: Credentials, private camera: MediaStream, private on: Handlers, private refresh: () => Promise<Credentials>) {}

  /** Camera check: frames and heartbeats only. */
  openCheck() {
    this.connect(this.cred.ws_path)
    this.startFrames()
  }

  /** The interview itself. */
  async openInterview(ctx: AudioContext) {
    const sign = await signer(this.cred.telemetry_key)
    if (this.closed) return                     // left before the browser was ready
    this.cleanups.push(() => this.silence())
    await this.openSound(ctx)
    if (this.closed) return
    this.connect(this.cred.voice_ws_path)
    this.startFrames()
    this.report('camera', { event: 'selected', label: this.camera.getVideoTracks()[0]?.label ?? '' })
    for (const t of this.camera.getVideoTracks()) {
      const ended = () => this.report('camera', { event: 'ended', label: t.label })
      t.addEventListener('ended', ended)
      this.cleanups.push(() => t.removeEventListener('ended', ended))
    }
    this.cleanups.push(watchBrowser((kind, data) => this.report(kind, data)))
    this.every(1000, () => void this.flush(sign))
  }

  private async openSound(ctx: AudioContext) {
    const speaker = new Speaker(ctx), microphone = new Microphone(ctx, this.camera), echo = new EchoGate(speaker)
    this.speaker = speaker
    this.microphone = microphone
    // The sound device can fail for a moment, for example when headphones are connected. Then both start again on a new one.
    ctx.addEventListener('error', () => {
      if (this.closed || this.speaker !== speaker) return
      this.silence()
      setTimeout(() => { if (!this.closed) void this.openSound(new AudioContext()).catch(() => undefined) }, 400)
    })
    void ctx.resume()
    await speaker.start()
    await microphone.start((pcm) => this.sendBinary(TAG_AUDIO, echo.isEcho(pcm) ? new ArrayBuffer(pcm.byteLength) : pcm))
    if (this.closed) return this.silence()
    this.on.sound?.(microphone.level, speaker.level)
  }

  private silence() {
    this.speaker?.close()
    this.microphone?.stop()
    const ctx = this.speaker?.level.context as AudioContext | undefined
    if (ctx && ctx.state !== 'closed') void ctx.close().catch(() => undefined)
    this.speaker = this.microphone = null
  }

  shareScreen(stream: MediaStream) {
    const track = stream.getVideoTracks()[0]!
    const stills = new Stills(stream, 1280, 0.6)
    this.screen = track
    this.reportScreen()
    const stop = this.every(4000, () => void stills.grab(this.cred.max_frame_bytes).then((b) => b && this.sendBlob(TAG_SCREEN, b)))
    const ended = () => { stop(); stills.stop(); this.report('screen', { state: 'stopped' }) }
    track.addEventListener('ended', ended, { once: true })
    this.cleanups.push(() => { track.removeEventListener('ended', ended); stills.stop(); track.stop() })
  }

  /** Said again after every reconnect: the server that answers then may not have heard it before. */
  private reportScreen() {
    if (this.screen) this.report('screen', this.screen.readyState === 'live' ? { state: 'sharing', surface: this.screen.getSettings().displaySurface ?? '' } : { state: 'stopped' })
  }

  /** A run or the final version of a coding exercise. */
  sendCode(s: { question: number; language: string; code: string; results: object; final: boolean }) {
    this.sendText({ type: 'code', ...s })
  }

  /** End the interview, also while the socket is down: then over plain HTTPS, or as soon as the connection is back. */
  async finish() {
    this.leaving = true
    if (this.open) return this.sendText({ type: 'complete' })
    try {
      await candidateApi.complete(this.cred)
      this.end('completed')
    } catch { /* sent with the next "ready" */ }
  }

  /** Close for good and release everything. Resolves once the server has let go of the session. */
  close(): Promise<void> {
    this.closed = true
    this.cleanups.splice(0).forEach((f) => f())
    const ws = this.ws
    if (!ws || ws.readyState === WebSocket.CLOSED) return Promise.resolve()
    return new Promise((ok) => {
      ws.addEventListener('close', () => ok(), { once: true })
      setTimeout(ok, 2000)
      ws.close(1000)
    })
  }

  // -- socket -------------------------------------------------------------------
  private connect(path: string) {
    const url = new URL(path, location.href)
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = new WebSocket(url, ['proctor.v2', this.cred.candidate_token])
    ws.binaryType = 'arraybuffer'
    this.ws = ws
    ws.onmessage = (e: MessageEvent<string | ArrayBuffer>) => {
      if (typeof e.data !== 'string') return this.speaker?.play(e.data)
      const m = JSON.parse(e.data) as Message
      if (m.type === 'ready') {
        this.seq = m.next_telemetry_seq
        this.on.connection('open')
        this.reportScreen()
        if (this.leaving) this.sendText({ type: 'complete' })
      }
      // An interview is only back when the interviewer is: "ready" comes before the voice model is asked.
      if (path === this.cred.voice_ws_path ? m.type === 'voice' && m.status === 'connected' : m.type === 'ready') {
        // only a connection that lasts ends the waiting: one that breaks at once would start it again and again
        clearTimeout(this.settled)
        this.settled = setTimeout(() => { this.firstDrop = 0; this.wait = 500; this.voiceFailed = this.noPlace = false }, 10_000)
      }
      if (m.type === 'interrupted') this.speaker?.stop()
      if (m.type === 'terminated') this.endMessage = m.message
      this.on.message(m)
    }
    ws.onclose = (e) => {
      clearTimeout(this.settled)
      if (this.closed) return
      const final = FINAL[e.code]
      if (final) return this.end(final)
      this.voiceFailed = e.code === NO_VOICE
      this.noPlace = e.code === FULL
      void this.reconnect(path)
    }
  }

  private async reconnect(path: string) {
    this.speaker?.stop()
    this.firstDrop ||= Date.now()
    this.on.connection(this.noPlace ? 'full' : 'reconnecting')
    if (this.noPlace) this.wait = Math.max(this.wait, 3000)
    for (; !this.closed; ) {
      if (Date.now() - this.firstDrop > (this.noPlace ? WAIT_FOR_PLACE_MS : RETRY_FOR_MS)) return this.end(this.noPlace ? 'full' : this.voiceFailed ? 'voice' : 'lost')
      await new Promise((ok) => setTimeout(ok, this.wait))
      this.wait = Math.min(this.wait * 2, 6000)
      try {
        this.cred = { ...this.cred, candidate_token: (await this.refresh()).candidate_token }
        if (!this.closed) this.connect(path)
        return
      } catch (e) {
        if (e instanceof ApiError && e.status >= 400 && e.status < 500 && e.status !== 429) return this.end(e.code === 'interview_ended' ? (this.leaving ? 'completed' : 'expired') : 'lost')
      }
    }
  }

  private end(how: Ending) {
    if (this.closed) return
    void this.close()
    this.on.ended(how, this.endMessage)
  }

  // -- sending --------------------------------------------------------------------
  private every(ms: number, fn: () => void) {
    const id = setInterval(fn, ms)
    const stop = () => clearInterval(id)
    this.cleanups.push(stop)
    return stop
  }

  private startFrames() {
    const stills = new Stills(this.camera, 640, 0.72)
    this.cleanups.push(() => stills.stop())
    let busy = false
    this.every(1000 / this.cred.frame_rate_hz, () => {
      if (busy) return
      busy = true
      void stills.grab(this.cred.max_frame_bytes - 16).then(async (blob) => {
        if (!blob) return
        const head = new DataView(new ArrayBuffer(12))
        head.setUint32(0, ++this.frame)
        head.setFloat64(4, Date.now() / 1000)
        await this.sendBlob(TAG_CAMERA, new Blob([head, blob]))
      }).finally(() => { busy = false })
    })
    this.every(5000, () => this.sendText({ type: 'heartbeat' }))
  }

  private get open() {
    return this.ws?.readyState === WebSocket.OPEN
  }

  private sendText(data: unknown) {
    if (this.open) this.ws!.send(JSON.stringify(data))
  }

  private sendBinary(tag: number, data: ArrayBuffer) {
    // on a slow uplink pictures give way, never the voice
    if (!this.open || (tag !== TAG_AUDIO && this.ws!.bufferedAmount > 400_000)) return
    const out = new Uint8Array(data.byteLength + 1)
    out[0] = tag
    out.set(new Uint8Array(data), 1)
    this.ws!.send(out)
  }

  private async sendBlob(tag: number, blob: Blob) {
    this.sendBinary(tag, await blob.arrayBuffer())
  }

  private report(kind: string, data: Record<string, unknown>) {
    this.pending.push({ kind, ts: Date.now() / 1000, data })
    if (this.pending.length > 200) this.pending.shift()
  }

  private async flush(sign: (session: string, seq: number, payload: string) => Promise<string>) {
    if (!this.open || !this.pending.length) return
    const payload = JSON.stringify(this.pending.splice(0, 40))
    const seq = this.seq++
    this.sendText({ type: 'events', seq, payload, sig: await sign(this.cred.session_id, seq, payload) })
  }
}

// -- REST calls made with the candidate's token --------------------------------------
const bearer = (c: Credentials) => ({ Authorization: `Bearer ${c.candidate_token}` })
const session = (c: Credentials, what: string) => `/api/proctor/sessions/${c.session_id}/${what}/`

export const candidateApi = {
  begin: (token: string) => api.post<Credentials>(`/api/candidate/${token}/begin/`),
  consent: (c: Credentials) => api.post(session(c, 'consent'), { accepted: true }, bearer(c)),
  complete: (c: Credentials) => api.post(session(c, 'complete'), {}, bearer(c)),
  sideCamera: (c: Credentials) => api.post<{ url: string; connected: boolean }>(session(c, 'side-camera'), {}, bearer(c)),
  start: (c: Credentials) => api.post<{ state: string }>(session(c, 'start'), {}, bearer(c)),
  preflight: (c: Credentials, frame: Blob) => {
    const f = new FormData()
    f.append('frame', frame, 'frame.jpg')
    return api.post<{ ready: boolean; issues: string[]; instructions: string[] }>(session(c, 'preflight'), f, bearer(c))
  },
}
