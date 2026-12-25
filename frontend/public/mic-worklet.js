// Turns the microphone into 100 ms chunks of PCM16 at 16 kHz.
class Mic extends AudioWorkletProcessor {
  constructor() {
    super()
    this.ratio = sampleRate / 16000
    this.position = 0        // next output sample, in input samples
    this.tail = new Float32Array(0)
    this.out = new Int16Array(1600)
    this.n = 0
  }

  process(inputs) {
    const input = inputs[0]?.[0]
    if (!input) return true
    const x = new Float32Array(this.tail.length + input.length)
    x.set(this.tail)
    x.set(input, this.tail.length)
    // average over each output sample's span: a cheap low-pass that avoids aliasing
    while (this.position + this.ratio <= x.length) {
      const from = Math.floor(this.position)
      const to = Math.max(from + 1, Math.floor(this.position + this.ratio))
      let sum = 0
      for (let i = from; i < to; i++) sum += x[i]
      const v = Math.max(-1, Math.min(1, sum / (to - from)))
      this.out[this.n++] = v < 0 ? v * 32768 : v * 32767
      if (this.n === this.out.length) {
        this.port.postMessage(this.out.buffer.slice(0))
        this.n = 0
      }
      this.position += this.ratio
    }
    const used = Math.floor(this.position)
    this.tail = x.slice(used)
    this.position -= used
    return true
  }
}
registerProcessor('mic', Mic)
