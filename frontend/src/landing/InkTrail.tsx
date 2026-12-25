import { useEffect, useRef, useState } from 'react'

/** On the blue band the pointer writes: a pen stroke follows it and dries out behind. Nothing is mounted until it does. */
export function InkTrail() {
  const mark = useRef<HTMLSpanElement>(null)
  const [on, setOn] = useState(false)
  useEffect(() => {
    const host = mark.current?.parentElement
    if (!host || !matchMedia('(hover: hover)').matches || matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const start = () => setOn(true)
    host.addEventListener('pointerenter', start, { once: true })
    return () => host.removeEventListener('pointerenter', start)
  }, [])
  return on ? <Pen /> : <span ref={mark} hidden />
}

function Pen() {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current!, host = canvas.parentElement!
    const c = canvas.getContext('2d')!
    let points: { x: number; y: number; t: number; w: number }[] = []
    let raf = 0
    const LIFE = 1100
    const draw = () => {
      const now = performance.now(), dpr = Math.min(2, devicePixelRatio), w = canvas.clientWidth, h = canvas.clientHeight
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr) }
      c.setTransform(dpr, 0, 0, dpr, 0, 0)
      c.clearRect(0, 0, w, h)
      points = points.filter((p) => now - p.t < LIFE)
      c.lineCap = 'round'
      for (let i = 2; i < points.length; i++) {
        const [a, b, d] = [points[i - 2]!, points[i - 1]!, points[i]!]
        const age = (now - d.t) / LIFE
        c.strokeStyle = `rgb(255 255 255 / ${0.5 * (1 - age) ** 1.5})`
        c.lineWidth = d.w * (1 - age * 0.6)
        c.beginPath()
        c.moveTo((a.x + b.x) / 2, (a.y + b.y) / 2)
        c.quadraticCurveTo(b.x, b.y, (b.x + d.x) / 2, (b.y + d.y) / 2)
        c.stroke()
      }
      raf = points.length ? requestAnimationFrame(draw) : 0
    }
    const move = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, last = points.at(-1)
      // a slow hand presses harder, as with a real pen
      const speed = last ? Math.hypot(x - last.x, y - last.y) / Math.max(1, performance.now() - last.t) : 0
      points.push({ x, y, t: performance.now(), w: Math.max(1.4, 4.4 - speed * 1.6) })
      raf ||= requestAnimationFrame(draw)
    }
    host.addEventListener('pointermove', move)
    return () => { host.removeEventListener('pointermove', move); cancelAnimationFrame(raf) }
  }, [])
  return <canvas ref={ref} className="ink-trail" aria-hidden />
}
