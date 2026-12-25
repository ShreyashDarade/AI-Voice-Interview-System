import type { Decision, InterviewStatus, Verdict } from './types'

export const LEVELS: Record<string, string> = {
  fresher: 'Entry (0–1 years)', junior: 'Junior (1–3 years)', mid: 'Mid-level (3–5 years)', senior: 'Senior (5–8 years)', lead: 'Lead (8+ years)',
}
export const STATUS: Record<InterviewStatus, string> = {
  pending: 'Not started', in_progress: 'In progress', completed: 'Completed', terminated: 'Ended early', expired: 'Candidate left',
}
export const VERDICT: Record<Verdict, string> = { pending: 'Pending', clear: 'Clear', review: 'Needs a look', fail: 'Rules broken' }
export const DECISION: Record<Decision, string> = { advance: 'Advance', hold: 'Hold', decline: 'Decline' }
export const POLICIES: Record<string, [string, string]> = {
  lenient: ['Lenient', 'Practice and early screening. Flags for review and never ends an interview because of warnings.'],
  standard: ['Standard', 'Hiring screens. Three clear violations end the interview.'],
  strict: ['Strict', 'Certification and high-stakes roles. Two clear violations end the interview.'],
}
export const ACCOMMODATIONS: Record<string, string> = {
  relaxed_gaze: 'Does not need to look at the screen', assistive_technology: 'Uses assistive technology',
  reference_notes: 'May use notes', shared_space: 'Shares the room with someone',
}
/** Proctoring signals in words a recruiter would use. */
export const SIGNALS: Record<string, string> = {
  face_missing: 'Nobody in view', multiple_faces: 'Second face in view', additional_person: 'Another person in the room',
  face_out_of_frame: 'Face partly out of view', gaze_off_screen: 'Looked away from the screen', head_turned_away: 'Turned away',
  looking_down: 'Looked down', reading_pattern: 'Eyes moved as if reading', periodic_glance: 'Repeated glances to one side',
  attention_wandering: 'Looked away again and again', phone_detected: 'Phone in view', reference_material: 'Book or second screen in view', camera_blocked: 'Camera covered',
  poor_video_quality: 'Poor video quality', identity_changed: 'Face no longer matches the start', identity_mismatch: 'Face does not match the reference photo',
  frozen_feed: 'Video froze', static_image_suspected: 'Video looks like a still photo', feed_loop_suspected: 'Video looks like a loop',
  frame_timing_anomaly: 'Irregular video timing', virtual_camera: 'Virtual camera in use', camera_changed: 'Camera changed or stopped',
  video_missing: 'No camera picture', client_integrity: 'Browser data failed a check', client_silent: 'Browser stopped responding',
  tab_hidden: 'Switched tab', window_blur: 'Left the window', fullscreen_exit: 'Left full screen', clipboard_paste: 'Pasted text',
  clipboard_copy: 'Copied text', context_menu: 'Opened the context menu', devtools_open: 'Developer tools open',
  multiple_displays: 'More than one display', screen_share_stopped: 'Stopped sharing the screen', screen_share_partial: 'Shared only a window or tab',
  side_camera_missing: 'Second camera went off', id_checked: 'ID checked', spoof_suspected: 'Face looks like a photo or screen', second_voice: 'Another voice answered',
  remote_access_suspected: 'Remote access tool suspected', blocked_shortcut: 'Used a blocked shortcut', device_changed: 'Network or browser changed',
  concurrent_session: 'Opened on a second device', av_desync: 'Voice without lip movement', latency_signature: 'Same pause before every answer',
  disconnected: 'Connection dropped', excessive_reconnects: 'Many reconnections', session_created: 'Interview created',
  consent_recorded: 'Consent given', preflight: 'Camera check', session_started: 'Interview started', connection_lost: 'Connection lost',
  heartbeat_lost: 'Browser went silent', connection_restored: 'Connection restored', voice_reference_renewed: 'Came back; the voice could not be compared with the one before', session_completed: 'Interview completed',
  session_terminated: 'Interview ended', session_expired: 'Candidate did not come back', low_video_coverage: 'Too little video to judge',
}
export const signal = (kind: string) => SIGNALS[kind] ?? kind.replaceAll('_', ' ')

export const clock = (ms: number) => {
  const s = Math.max(0, Math.floor(ms / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}
const day = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
const full = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
export const date = (iso: string | null | undefined) => (iso ? day.format(new Date(iso)) : '')
export const dateTime = (iso: string | null | undefined) => (iso ? full.format(new Date(iso)) : '')
const long = new Intl.DateTimeFormat(undefined, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', hour: 'numeric', minute: '2-digit' })
export const dateTimeLong = (iso: string | null | undefined) => (iso ? long.format(new Date(iso)) : '')
/** "2 days 3 hours", "14 minutes", "40 seconds" */
export const wait = (ms: number) => {
  const s = Math.round(ms / 1000), m = Math.round(s / 60), h = Math.floor(m / 60), d = Math.floor(h / 24)
  return d ? [plural(d, 'day'), h % 24 && plural(h % 24, 'hour')].filter(Boolean).join(' ') : h ? [plural(h, 'hour'), m % 60 && plural(m % 60, 'minute')].filter(Boolean).join(' ') : s >= 60 ? plural(m, 'minute') : plural(s, 'second')
}
export const minutes = (s: number | null) => (s === null ? '' : `${Math.max(1, Math.round(s / 60))} min`)
export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
