/** Microphone, speaker and picture capture. No React in here. */

export async function openCamera(cameraId?: string, micId?: string): Promise<MediaStream> {
  return navigator.mediaDevices.getUserMedia({
    video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 24 }, ...(cameraId ? { deviceId: { exact: cameraId } } : { facingMode: 'user' }) },
    // The interviewer can be interrupted at any time, so the browser has to remove its voice from the microphone.
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1, ...(micId ? { deviceId: { exact: micId } } : {}) },
  })
}

export function cameraProblem(e: unknown): string {
  const name = e instanceof DOMException ? e.name : ''
  if (name === 'NotAllowedError') return 'Your browser blocked the camera or microphone. Allow both from the icon in the address bar, then try again.'
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return 'No camera or microphone was found. Connect one, then try again.'
  if (name === 'NotReadableError') return 'Another program is using your camera or microphone. Close it, then try again.'
  if (!navigator.mediaDevices) return 'This page needs a secure (https) connection to use your camera.'
  return 'Your camera and microphone could not be started. Check that they are connected, then try again.'
}

/** The interviewer's voice: 24 kHz PCM16 as it arrives, played by public/speaker-worklet.js, and stopped mid-sentence on demand. */
export class Speaker {
  readonly level: AnalyserNode
  private node: AudioWorkletNode | null = null
  private early: ArrayBuffer[] = []
  speaking = false

  constructor(private ctx: AudioContext) {
    this.level = ctx.createAnalyser()
    this.level.fftSize = 512
    this.level.connect(ctx.destination)
  }

  async start() {
    await this.ctx.audioWorklet.addModule('/speaker-worklet.js')
    this.node = new AudioWorkletNode(this.ctx, 'speaker', { numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [2] })
    this.node.port.onmessage = ({ data }: MessageEvent<{ on?: boolean }>) => {
      if (data.on !== undefined) this.speaking = data.on
    }
    this.node.connect(this.level)
    for (const pcm of this.early.splice(0)) this.play(pcm)
  }

  play(pcm: ArrayBuffer) {
    if (!pcm.byteLength) return
    if (this.node) this.node.port.postMessage(pcm, [pcm])
    else this.early.push(pcm)
  }

  stop() {
    this.early = []
    this.node?.port.postMessage('stop')
  }

  close() {
    this.stop()
    this.node?.disconnect()
    this.level.disconnect()
  }
}

/**
 * Tells the interviewer's own voice, coming back from the loudspeaker, from the candidate's. The browser removes most of that echo, but not all of
 * it on every computer, and what is left would make the interviewer interrupt itself. During the first sentences, which nobody can interrupt, it
 * learns how loud the rest is on this computer; later only sound that is clearly louder is somebody speaking. With headphones nothing comes back,
 * so a quiet word is enough.
 */
export class EchoGate {
  private out: AnalyserNode
  private scratch = new Float32Array(4096)
  private played: number[] = []                                // the last half second, because the echo arrives late
  private share = 0.02                                         // loudness of the echo, as a part of what is played
  private heard = 0                                            // how many pieces it has learned from
  private open = 0

  constructor(speaker: Speaker) {
    this.out = speaker.level.context.createAnalyser()
    this.out.fftSize = 4096
    speaker.level.connect(this.out)
  }

  /** For each 100 ms of the microphone. */
  isEcho(pcm: ArrayBuffer): boolean {
    this.out.getFloatTimeDomainData(this.scratch)
    let sum = 0
    for (const v of this.scratch) sum += v * v
    this.played.push(Math.sqrt(sum / this.scratch.length))
    if (this.played.length > 6) this.played.shift()
    const loud = Math.max(...this.played)
    if (loud < 0.004) { this.open = 0; return false }            // the interviewer is silent
    let own = 0
    const ints = new Int16Array(pcm)
    for (const v of ints) own += v * v
    const mic = Math.sqrt(own / ints.length) / 32768, part = Math.min(0.6, mic / loud)
    if (this.heard < 25) {
      this.heard++
      this.share = Math.max(this.share * 0.97, part)
      return true
    }
    if (mic > Math.max(0.01, this.share * 1.9 * loud)) this.open = 8
    else if (this.open === 0) this.share += (part - this.share) * (part > this.share ? 0.1 : 0.01)
    if (this.open > 0) { this.open--; return false }
    return true
  }
}

export class Microphone {
  readonly level: AnalyserNode
  private node: AudioWorkletNode | null = null
  private source: MediaStreamAudioSourceNode

  constructor(private ctx: AudioContext, stream: MediaStream) {
    this.source = ctx.createMediaStreamSource(new MediaStream(stream.getAudioTracks()))
    this.level = ctx.createAnalyser()
    this.level.fftSize = 512
    this.source.connect(this.level)
  }

  async start(onChunk: (pcm: ArrayBuffer) => void) {
    await this.ctx.audioWorklet.addModule('/mic-worklet.js')
    this.node = new AudioWorkletNode(this.ctx, 'mic', { numberOfInputs: 1, numberOfOutputs: 0, channelCount: 1, channelCountMode: 'explicit' })
    this.node.port.onmessage = (e: MessageEvent<ArrayBuffer>) => onChunk(e.data)
    this.source.connect(this.node)
  }

  stop() {
    this.node?.port.close()
    this.node?.disconnect()
    this.source.disconnect()
  }
}

/** Loudness 0-1 from an analyser. */
export function loudness(a: AnalyserNode, scratch: Float32Array<ArrayBuffer>): number {
  a.getFloatTimeDomainData(scratch)
  let sum = 0
  for (const v of scratch) sum += v * v
  return Math.min(1, Math.sqrt(sum / scratch.length) * 5)
}

/** Grabs JPEG stills from a stream. */
export class Stills {
  private video = document.createElement('video')
  private canvas = document.createElement('canvas')

  constructor(stream: MediaStream, private width: number, private quality: number) {
    this.video.muted = true
    this.video.playsInline = true
    this.video.srcObject = new MediaStream(stream.getVideoTracks())
    void this.video.play().catch(() => undefined)
  }

  async grab(maxBytes: number): Promise<Blob | null> {
    const { videoWidth: w, videoHeight: h } = this.video
    if (!w || this.video.readyState < 2) return null
    this.canvas.width = Math.min(this.width, w)
    this.canvas.height = Math.round((h * this.canvas.width) / w)
    this.canvas.getContext('2d')!.drawImage(this.video, 0, 0, this.canvas.width, this.canvas.height)
    for (const q of [this.quality, 0.5, 0.3]) {
      const blob = await new Promise<Blob | null>((ok) => this.canvas.toBlob(ok, 'image/jpeg', q))
      if (blob && blob.size <= maxBytes) return blob
    }
    return null
  }

  stop() {
    this.video.srcObject = null
  }
}
