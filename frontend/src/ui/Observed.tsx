import { clock, plural, signal } from '../lib/format'
import type { Attention } from '../lib/types'

/** Eyes on the screen, away or down, as one bar. */
export function AttentionBar({ a, you }: { a: Attention; you?: boolean }) {
  const pc = (n: number) => `${Math.round(n * 100)}%`
  return (
    <div className="gaze">
      <div className="gaze-bar" aria-hidden><i style={{ width: pc(a.screen) }} /><i style={{ width: pc(a.away) }} /><i style={{ width: pc(a.down) }} /></div>
      <ul><li>On the screen {pc(a.screen)}</li><li>Looking away {pc(a.away)}</li><li>Looking down {pc(a.down)}</li></ul>
      <p className="muted">{you ? 'You looked' : 'Looked'} away {plural(a.looks_away, 'time')}{a.longest_away_s >= 1 && `, at most ${Math.round(a.longest_away_s)} seconds in a row`}.</p>
    </div>
  )
}

/** A still from the moment something was noted, with the thing itself framed. */
export function Still({ session, id, kind, source, box, when, practice }: { session: string; id: string; kind: string; source: 'camera' | 'screen' | 'side'; box?: number[] | null; when?: string; practice?: boolean }) {
  const src = `/api/proctor/sessions/${session}/evidence/${id}/${practice ? '?space=practice' : ''}`
  return (
    <a className="still" href={src} target="_blank" rel="noreferrer">
      <span><img loading="lazy" src={src} alt={`${{ screen: 'Screen', side: 'Second camera', camera: 'Camera' }[source]}: ${signal(kind)}`} />
        {box && source === 'camera' && <i style={{ left: `${box[0]! * 100}%`, top: `${box[1]! * 100}%`, width: `${(box[2]! - box[0]!) * 100}%`, height: `${(box[3]! - box[1]!) * 100}%` }} aria-hidden />}</span>
      <small>{signal(kind)}{when && <em className="num">{when}</em>}</small>
    </a>
  )
}
export const offset = (at: string, start: string | null) => (start ? clock(Date.parse(at) - Date.parse(start)) : '')
