import { Pause, Play } from 'lucide-react'
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { clock } from '../lib/format'
import type { CompetencyScore, Recording, Turn } from '../lib/types'
import { Button, Score } from '../ui'

/** One timeline over the recording's parts (a reconnect starts a new part). */
export function usePlayer(recordings: Recording[], src: (r: Recording) => string) {
  const audio = useRef<HTMLAudioElement | null>(null)
  const part = useRef(-1)
  const next = useRef<(ms: number) => void>(() => undefined)
  const [playing, setPlaying] = useState(false)
  const [at, setAt] = useState(0)
  const total = useMemo(() => Math.max(0, ...recordings.map((r) => r.offset_ms + r.duration_ms)), [recordings])

  const seek = useCallback((ms: number, play = true) => {
    const i = recordings.findIndex((r) => ms < r.offset_ms + r.duration_ms)
    const r = recordings[i]
    if (!r) return
    let a = audio.current
    if (!a || part.current !== i) {
      a?.pause()
      a = audio.current = new Audio(src(r))
      part.current = i
      const mine = a
      a.ontimeupdate = () => mine === audio.current && setAt(r.offset_ms + mine.currentTime * 1000)
      a.onplay = () => setPlaying(true)
      a.onpause = () => mine === audio.current && setPlaying(false)
      a.onended = () => { const n = recordings[i + 1]; if (n) next.current(n.offset_ms); else setPlaying(false) }
    }
    a.currentTime = Math.max(0, (ms - r.offset_ms) / 1000)
    setAt(Math.max(ms, r.offset_ms))
    if (play) void a.play().catch(() => setPlaying(false))
  }, [recordings, src])
  useEffect(() => { next.current = seek }, [seek])
  useEffect(() => () => audio.current?.pause(), [])
  const toggle = () => (playing ? audio.current?.pause() : seek(at >= total ? 0 : at))
  return { playing, at, total, seek, toggle, ready: recordings.length > 0 }
}
export type Player = ReturnType<typeof usePlayer>

export function PlayerBar({ player, turns, lit, onLight }: { player: Player; turns: Turn[]; lit?: number | null; onLight?: (seq: number | null) => void }) {
  const { total, at } = player
  const id = useId()
  if (!player.ready) return null
  const under = (x: number) => turns.findLast((t) => t.offset_ms <= x * total)?.seq ?? null
  return (
    <div className="player">
      <Button kind="ink" size="icon" aria-label={player.playing ? 'Pause' : 'Play the interview'} onClick={player.toggle}>{player.playing ? <Pause size={20} aria-hidden /> : <Play size={20} aria-hidden />}</Button>
      <div className="track" onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); onLight?.(under((e.clientX - r.left) / r.width)) }} onPointerLeave={() => onLight?.(null)}>
        <div className="track-marks" aria-hidden>
          {turns.map((t, i) => <i key={t.seq} data-who={t.speaker} data-lit={t.seq === lit || undefined} style={{ left: `${(t.offset_ms / total) * 100}%`, width: `${(((turns[i + 1]?.offset_ms ?? total) - t.offset_ms) / total) * 100}%` }} />)}
        </div>
        <input type="range" min={0} max={total} step={250} value={at} id={id} aria-valuetext={`${clock(at)} of ${clock(total)}`} onChange={(e) => player.seek(Number(e.target.value), player.playing)} />
      </div>
      <label htmlFor={id} className="num"><span className="sr">Position in the recording: </span>{clock(at)} of {clock(total)}</label>
    </div>
  )
}

/** A drafted score per competency, with the candidate's own words. A reviewer's number replaces the draft in ink. */
export function ScoreRows({ scores, turns, overrides = {}, onQuote, onScore, onLight }: {
  scores: CompetencyScore[]; turns: Turn[]; overrides?: Record<string, number>; onQuote: (turn: number) => void; onLight?: (seq: number | null) => void; onScore?: (competency: string, value: number | null) => void
}) {
  return (
    <ol className="scores">
      {scores.map((s) => {
        const mine = overrides[s.competency]
        return (
          <li key={s.competency}>
            <Score value={mine ?? s.score} inked={mine !== undefined} />
            <div className="stack-s">
              <h3>{s.competency}</h3>
              <p className="pencil">{s.rationale}</p>
              {s.evidence.map((e, i) => {
                const turn = turns.find((t) => t.seq === e.turn)
                return <button key={i} type="button" className="quote" onClick={() => onQuote(e.turn)} onPointerEnter={() => onLight?.(e.turn)} onPointerLeave={() => onLight?.(null)} onFocus={() => onLight?.(e.turn)} onBlur={() => onLight?.(null)}><span>“{e.quote.replace(/^["“]|["”]$/g, '')}”</span>{turn && <small className="num"><Play size={12} aria-hidden />{clock(turn.offset_ms)}</small>}</button>
              })}
              {onScore && (
                <fieldset className="mine">
                  <legend>Your score</legend>
                  {[1, 2, 3, 4, 5].map((n) => <button key={n} type="button" aria-pressed={mine === n} onClick={() => onScore(s.competency, mine === n ? null : n)}>{n}</button>)}
                </fieldset>
              )}
            </div>
          </li>
        )
      })}
    </ol>
  )
}

export function Transcript({ turns, player, focus, lit, onLight }: { turns: Turn[]; player: Player; focus: number | null; lit?: number | null; onLight?: (seq: number | null) => void }) {
  const playing = player.playing ? [...turns].reverse().find((t) => t.offset_ms <= player.at)?.seq : undefined
  const box = useRef<HTMLOListElement>(null)
  useEffect(() => {
    if (focus === null) return
    const el = box.current?.querySelector<HTMLElement>(`[data-seq="${focus}"]`)
    el?.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  }, [focus])
  return (
    <ol className="talk" ref={box}>
      {turns.map((t) => (
        <li key={t.seq} data-seq={t.seq} data-who={t.speaker} data-on={t.seq === playing || t.seq === focus || undefined} data-lit={t.seq === lit || undefined} onPointerEnter={() => onLight?.(t.seq)} onPointerLeave={() => onLight?.(null)}>
          {player.ready ? <button type="button" className="num" onClick={() => player.seek(t.offset_ms)} aria-label={`Play from ${clock(t.offset_ms)}`}>{clock(t.offset_ms)}</button> : <span className="num">{clock(t.offset_ms)}</span>}
          <p><strong className="sr">{t.speaker === 'candidate' ? 'Candidate: ' : 'Interviewer: '}</strong>{t.text}</p>
        </li>
      ))}
    </ol>
  )
}
