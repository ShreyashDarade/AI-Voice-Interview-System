// Plays the interviewer's 24 kHz PCM16 on the audio thread, as one continuous stream.
// Pieces arrive unevenly, most of all in the first seconds, when the page is still busy. So a reserve is collected before the first word,
// and it grows when it was too small. Every start and stop is faded, because a wave that is cut off is heard as a click.
const RATE = 24000
class Speaker extends AudioWorkletProcessor {
  constructor() {
    super()
    this.queue = []                 // Float32Array pieces at 24 kHz
    this.held = 0                   // samples waiting
    this.at = 0                     // position in the first piece, with a fraction
    this.reserve = 0.28             // seconds to collect before speaking
    this.gain = 0
    this.on = false                 // speaking now
    this.stopping = false
    this.waited = 0
    this.gaps = 0
    this.port.onmessage = ({ data }) => {
      if (data === 'stop') { this.stopping = true; return }
      const ints = new Int16Array(data), piece = new Float32Array(ints.length)
      for (let i = 0; i < ints.length; i++) piece[i] = ints[i] / 32768
      if (this.stopping && this.gain === 0) this.clear()
      this.queue.push(piece)
      this.held += piece.length
      this.waited = 0
    }
  }

  clear() { this.queue = []; this.held = 0; this.at = 0; this.on = false; this.stopping = false; this.gain = 0 }

  /** The sample `n` places after the current one, also when it is in the next piece. */
  peek(n) {
    let i = Math.floor(this.at) + n
    for (const p of this.queue) { if (i < p.length) return p[i]; i -= p.length }
    return 0
  }

  process(_, outputs) {
    const out = outputs[0], left = out[0], step = RATE / sampleRate, fade = 1 / (0.008 * sampleRate)
    const seconds = left.length / sampleRate, ready = this.held / RATE
    if (!this.on && !this.stopping && this.held) {
      this.waited += seconds
      // the end of a sentence can be shorter than the reserve: do not wait for more than will come
      if (ready >= this.reserve || this.waited > 0.35) { this.on = true; this.port.postMessage({ on: true }) }
    }
    for (let i = 0; i < left.length; i++) {
      let v = 0
      if (this.on) {
        const tail = this.held - this.at
        const target = this.stopping || tail < 0.008 * RATE ? 0 : 1
        this.gain += Math.max(-fade, Math.min(fade, target - this.gain))
        if (tail > 1) {
          const f = this.at - Math.floor(this.at), a = this.peek(0), b = this.peek(1)
          v = (a + (b - a) * f) * this.gain
          this.at += step
          while (this.queue.length && this.at >= this.queue[0].length) { const n = this.queue.shift().length; this.at -= n; this.held -= n }
        }
        if (this.stopping && this.gain <= 0.0001) { this.clear(); this.port.postMessage({ on: false }) }
        else if (tail <= 1) {
          // Nothing left. The end of the turn, or a gap: if more comes soon, the reserve was too small.
          this.on = false; this.gain = 0; this.queue = []; this.held = 0; this.at = 0; this.ended = currentTime
          this.port.postMessage({ on: false })
        }
      }
      for (const channel of out) channel[i] = v
    }
    if (this.held && !this.on && this.ended !== undefined && currentTime - this.ended < 0.4) {
      this.ended = undefined
      this.gaps++
      this.reserve = Math.min(0.7, this.reserve + 0.15)
      this.port.postMessage({ gaps: this.gaps, reserve: this.reserve })
    }
    return true
  }
}
registerProcessor('speaker', Speaker)
