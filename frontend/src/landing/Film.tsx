import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'
import type { Turn } from '../lib/types'
import { btn } from '../ui'
import { CubeScene, type Moment } from '../ui/CubeScene'
import { cloud, type CubeShape, eye, loop, mark, page, tick, wave } from '../ui/cubeShapes'

const BARS = 24
const TURNS = [0, -0.25, 0.3, -0.42, 0.28, -0.3, 0.32]
const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches

/** What happens to an interview, played by scrolling. The recording, the page and the mark are those of the recorded interview on this page. */
export function Film({ turns, peaks, total, overall }: { turns: Turn[]; peaks: [number, number][]; total: number; overall: number | null }) {
  const root = useRef<HTMLElement>(null), stage = useRef<HTMLDivElement>(null)
  const [shapes, setShapes] = useState<CubeShape[] | null>(null)
  const still = useMemo(() => calm(), [])
  const score = overall === null ? '' : Number.isInteger(overall) ? String(overall) : overall.toFixed(1)
  useEffect(() => {
    if (!peaks.length || !turns.length || !score) return
    let gone = false
    void document.fonts.load('600 40px "Funnel Display Variable"').catch(() => undefined).then(() => {
      if (gone) return
      const each = peaks.length / BARS
      const loud = Array.from({ length: BARS }, (_, b) => peaks.slice(Math.floor(b * each), Math.floor((b + 1) * each)).reduce((sum, p) => sum + Math.max(...p), 0))
      const most = Math.max(...loud, 0.01)
      setShapes([cloud(), loop(), wave(loud.map((v) => 0.05 + 0.95 * (v / most))), page(turns.map((t) => ({ text: t.text, indent: t.speaker === 'candidate' }))), eye(), mark(score), tick()])
    })
    return () => { gone = true }
  }, [peaks, turns, score])

  // Chapters are equally tall; chapter k stands in the middle of the window when shape k is complete.
  const at = useRef(0), last = useRef<Moment>({ from: 0, to: 1, gone: 0, turn: 0 })
  const moment = useCallback((dt: number): Moment => {
    if (!root.current) return last.current                 // the page is being left; the scene is asked once more
    const box = root.current.getBoundingClientRect(), chapters = TURNS.length - 1, tall = (box.height || 1) / chapters
    const want = Math.min(chapters, Math.max(0, (innerHeight / 2 - box.top) / tall + 0.5))
    at.current += (want - at.current) * (still ? 1 : 1 - Math.exp(-dt * 9))
    const from = Math.min(chapters - 1, Math.floor(at.current)), part = at.current - from
    const gone = still ? Math.round(part) : Math.min(1, Math.max(0, (part - 0.16) / 0.68)), ease = gone * gone * (3 - 2 * gone)
    return last.current = { from, to: from + 1, gone, turn: TURNS[from]! + (TURNS[from + 1]! - TURNS[from]!) * ease }
  }, [still])

  // the blue opens from a sheet to the whole window while it comes in
  useEffect(() => {
    if (still) return
    const open = () => { if (!root.current || !stage.current) return; const top = root.current.getBoundingClientRect().top; stage.current.style.setProperty('--in', String(Math.min(1, Math.max(0, 1 - top / innerHeight)))) }
    open()
    window.addEventListener('scroll', open, { passive: true })
    return () => window.removeEventListener('scroll', open)
  }, [still])

  const seconds = Math.round(total / 1000 / BARS)
  return (
    <section ref={root} className="film" aria-label="What happens in an interview">
      <div ref={stage} className="film-stage">{shapes && <CubeScene shapes={shapes} moment={moment} still={still} />}</div>
      <div className="film-text wrap">
        <div><h2>It asks out loud, and listens</h2><p>The AI interviewer speaks with every candidate, in one of 24 languages. They answer in their own words.</p></div>
        <div><h2>Every second is kept</h2><p>These bars are the recorded interview on this page. Each one is about {seconds} seconds of it.</p></div>
        <div><h2>Every word is written down</h2><p>The transcript is ready when the interview ends. Press a line to hear that moment again.</p></div>
        <div><h2>What looks wrong is shown to you</h2><p>A phone in the picture, a second person, a long look away: you get the moment and a still picture, and judge it yourself.</p></div>
        <div><h2>Each score comes with a quote</h2><p>The draft says how well an answer met your criteria, and shows the sentence it is based on. This interview got {score} out of 5.</p></div>
        <div><h2>You decide</h2><p>Set your own score and it replaces the draft. No result is sent to a candidate without you.</p><Link className={btn('tonal', 'l')} to="/signup">Create an account</Link></div>
      </div>
    </section>
  )
}
