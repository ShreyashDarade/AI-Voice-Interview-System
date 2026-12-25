import { BookOpen, Camera, Eye, EyeOff, MonitorUp, PanelsTopLeft, Smartphone, UserRoundX, Users, Volume2, type LucideIcon } from 'lucide-react'
import type { Warning } from './connection'

const ICONS: Record<string, LucideIcon> = {
  looking_down: EyeOff, gaze_off_screen: EyeOff, head_turned_away: EyeOff, attention_wandering: EyeOff, reading_pattern: EyeOff, periodic_glance: EyeOff,
  phone_detected: Smartphone, reference_material: BookOpen, multiple_faces: Users, additional_person: Users, second_voice: Volume2, face_missing: UserRoundX,
  tab_hidden: PanelsTopLeft, window_blur: PanelsTopLeft, fullscreen_exit: PanelsTopLeft, screen_share_stopped: MonitorUp, screen_share_partial: MonitorUp,
}

/** What was just noted, and what to do about it. The newest is on top. */
export function Warnings({ list }: { list: (Warning & { id: number })[] }) {
  return (
    <ul className="warnings" aria-live="assertive">
      {list.map((w) => { const Icon = ICONS[w.kind] ?? Camera; return (
        <li key={w.id} data-level={w.level}><Icon size={26} aria-hidden /><div><strong>{w.message}</strong>{w.pictured && <small>A picture of this moment was saved.</small>}</div></li>
      ) })}
    </ul>
  )
}

export type Look = 'screen' | 'away' | 'down' | null
/** For students: what the camera makes of them right now, so that they can learn to notice it. */
export function LiveLook({ look, faces, objects }: { look: Look; faces: number; objects: string[] }) {
  const phone = objects.includes('cell phone')
  const [text, state] = phone ? ['Phone in view', 'bad'] : faces === 0 ? ['We cannot see you', 'bad'] : faces > 1 ? ['Someone else is in view', 'bad'] : look === 'down' ? ['Looking down', 'warn'] : look === 'away' ? ['Looking away', 'warn'] : look === 'screen' ? ['Eyes on the screen', 'good'] : ['Learning how you sit', 'plain']
  return <p className="live-look" data-state={state} role="status"><Eye size={15} aria-hidden />{text}</p>
}
