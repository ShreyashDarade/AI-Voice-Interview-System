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

/** Plays the interviewer's 24 kHz PCM16 as it arrives, and can stop mid-sentence. */
export class Speaker {
  readonly level: AnalyserNode
  private playing = new Set<AudioBufferSourceNode>()
  private until = 0

  constructor(private ctx: AudioContext) {
    this.level = ctx.createAnalyser()
    this.level.fftSize = 512
    this.level.connect(ctx.destination)
  }

  play(pcm: ArrayBuffer) {
    const ints = new Int16Array(pcm)
    if (!ints.length) return
    const buffer = this.ctx.createBuffer(1, ints.length, 24000)
    const channel = buffer.getChannelData(0)
    for (let i = 0; i < ints.length; i++) channel[i] = ints[i]! / 32768
    const node = this.ctx.createBufferSource()
    node.buffer = buffer
    node.connect(this.level)
    node.onended = () => this.playing.delete(node)
    // a small lead absorbs network jitter at the start of a reply
    this.until = Math.max(this.until, this.ctx.currentTime + 0.06)
    node.start(this.until)
    this.until += buffer.duration
    this.playing.add(node)
  }

  stop() {
    for (const n of this.playing) n.stop()
    this.playing.clear()
    this.until = 0
  }

  get speaking() {
    return this.until > this.ctx.currentTime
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
