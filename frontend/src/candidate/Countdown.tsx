import { CalendarPlus, Clock } from 'lucide-react'
import { useEffect, useState } from 'react'
import { dateTimeLong, wait } from '../lib/format'
import { btn } from '../ui'

/** Milliseconds until a moment by the server's clock; the candidate's own clock may be wrong. */
export function useUntil(iso: string | null, serverTime: string, receivedAt: number) {
  const target = iso ? Date.parse(iso) - (Date.parse(serverTime) - receivedAt) : 0
  const [left, setLeft] = useState(() => (iso ? target - Date.now() : 0))
  useEffect(() => {
    if (!iso) return
    const id = setInterval(() => setLeft(target - Date.now()), 500)
    return () => clearInterval(id)
  }, [iso, target])
  return iso ? Math.max(0, left) : 0
}

/** Shown on the welcome page of an interview with a fixed time. */
export function Appointment({ token, startsAt, late, untilDoor, untilStart }: { token: string; startsAt: string; late: number; untilDoor: number; untilStart: number }) {
  return (
    <section className="appointment" aria-label="Your appointment">
      <Clock size={24} aria-hidden />
      <div className="stack-s">
        <strong>{dateTimeLong(startsAt)}</strong>
        <p>{untilDoor > 0 ? `In ${wait(untilStart)}. You can come in ${wait(untilStart - untilDoor)} before to check your camera.` : untilStart > 0 ? `Starts in ${wait(untilStart)}. You can come in now.` : `It is time. You can start up to ${late} minutes late.`}</p>
        <p className="hint">Shown in your own time zone, {Intl.DateTimeFormat().resolvedOptions().timeZone}.</p>
        {untilDoor > 0 && <div><a className={btn('tonal', 's')} href={`/api/candidate/${token}/calendar.ics`} download="interview.ics"><CalendarPlus size={16} aria-hidden />Add to your calendar</a></div>}
      </div>
    </section>
  )
}
