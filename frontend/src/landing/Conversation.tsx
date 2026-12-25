import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { clock } from '../lib/format'
import type { Turn } from '../lib/types'

/**
 * The recorded interview as two pen lines. It reads itself slowly; the pointer takes over and shows what was being said
 * there. A click plays it.
 */
export function Conversation({ turns, peaks, total, at, playing, onSeek }: { turns: Turn[]; peaks: [number, number][]; total: number; at: number; playing: boolean; onSeek: (ms: number) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<number | null>(null)
  const [idle, setIdle] = useState(0.06)

  useEffect(() => {
    if (playing || hover !== null || matchMedia('(prefers-reduced-motion: reduce)').matches) return
    let raf = 0, last = performance.now(), visible = true
    const seen = new IntersectionObserver(([e]) => { visible = Boolean(e?.isIntersecting) })
    seen.observe(box.current!)
    const step = (t: number) => {
      const dt = t - last
      last = t
      if (visible) setIdle((p) => (p + dt / 60_000) % 1)
      raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => { cancelAnimationFrame(raf); seen.disconnect() }
  }, [playing, hover])

  const pos = hover ?? (playing ? at / total : idle)
  const ms = pos * total
  const index = Math.max(0, turns.findLastIndex((t) => t.offset_ms <= ms))
  const turn = turns[index]
  const end = turns[index + 1]?.offset_ms ?? total
  const words = useMemo(() => turn?.text.split(' ') ?? [], [turn])
  const said = turn ? Math.ceil(words.length * Math.min(1, (ms - turn.offset_ms) / Math.max(1, (end - turn.offset_ms) * 0.8))) : 0

  const path = useMemo(() => [1, 0].map((who) => {
    const mid = who ? 34 : 96
    return `M0 ${mid}` + peaks.map((p, i) => ` L${((i + 0.5) / peaks.length) * 1000} ${mid + (i % 2 ? 1 : -1) * Math.min(1, p[who as 0 | 1] * 2.6) * 28}`).join('')
  }), [peaks])

  const point = (e: PointerEvent) => { const r = box.current!.getBoundingClientRect(); setHover(Math.min(0.999, Math.max(0, (e.clientX - r.left) / r.width))) }
  const keys = (e: KeyboardEvent) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { e.preventDefault(); setHover(Math.min(0.999, Math.max(0, pos + (e.key === 'ArrowRight' ? 0.03 : -0.03)))) }
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSeek(ms) }
  }

  return (
    <div className="convo">
      <p className="convo-who">{turn?.speaker === 'candidate' ? 'The candidate' : 'The AI interviewer'}<span className="num">{clock(ms)}</span></p>
      <p className="convo-words" data-who={turn?.speaker}>{words.map((w, i) => <span key={`${index}-${i}`} data-said={i < said}>{w} </span>)}</p>
      <div ref={box} className="convo-lines" role="slider" tabIndex={0} aria-label="Move through the recorded interview" aria-valuemin={0} aria-valuemax={Math.round(total / 1000)} aria-valuenow={Math.round(ms / 1000)} aria-valuetext={`${clock(ms)}: ${turn?.text ?? ''}`}
        onPointerMove={point} onPointerLeave={() => setHover(null)} onClick={() => onSeek(ms)} onKeyDown={keys} onBlur={() => setHover(null)}>
        <svg viewBox="0 0 1000 130" preserveAspectRatio="none" aria-hidden>
          <path d={path[0]} className="line-them" /><path d={path[1]} className="line-you" />
        </svg>
        <i style={{ left: `${pos * 100}%` }} aria-hidden />
      </div>
    </div>
  )
}
