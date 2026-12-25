import { useEffect, useRef } from 'react'
import { loudness } from './media'

/**
 * The conversation as it is being written down: the candidate's voice in ink, the interviewer's in pencil,
 * both running off to the left as time passes.
 */
export function VoiceLine({ mic, speaker }: { mic: AnalyserNode | null; speaker: AnalyserNode | null }) {
  const ref = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    const canvas = ref.current!
    const c = canvas.getContext('2d')!
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches
    const scratch = new Float32Array(512)
    const you: number[] = [], them: number[] = []
    let raf = 0, last = 0, a = 0, b = 0

    const line = (values: number[], w: number, mid: number, height: number, style: string, width: number, dash: number[], phase: number) => {
      c.beginPath()
      c.setLineDash(dash)
      c.strokeStyle = style
      c.lineWidth = width
      const step = 3
      values.forEach((v, i) => {
        const x = w - (values.length - i) * step
        // alternate above and below so loud speech becomes handwriting-like strokes
        const y = mid + (i % 2 ? 1 : -1) * v * height * (0.75 + 0.25 * Math.sin(i * 0.7 + phase))
        if (i) c.quadraticCurveTo(x - step / 2, mid, x, y)
        else c.moveTo(x, y)
      })
      c.stroke()
    }

    const draw = (t: number) => {
      raf = requestAnimationFrame(draw)
      if (t - last < (still ? 250 : 33)) return
      last = t
      const dpr = Math.min(2, devicePixelRatio)
      const w = canvas.clientWidth, h = canvas.clientHeight
      if (canvas.width !== Math.round(w * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr) }
      c.setTransform(dpr, 0, 0, dpr, 0, 0)
      c.lineJoin = c.lineCap = 'round'
      a += ((mic ? loudness(mic, scratch) : 0) - a) * 0.5
      b += ((speaker ? loudness(speaker, scratch) : 0) - b) * 0.5
      you.push(a)
      them.push(b)
      const keep = Math.ceil(w / 3) + 2
      if (you.length > keep) { you.splice(0, you.length - keep); them.splice(0, them.length - keep) }
      c.clearRect(0, 0, w, h)
      line(them, w, h * 0.3, h * 0.28, '#8b909c', 1.6, [], 0)
      line(you, w, h * 0.72, h * 0.28, '#1745d2', 2.2, [], 2)
    }
    raf = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(raf)
  }, [mic, speaker])

  return <canvas ref={ref} className="voice-line" aria-hidden />
}
