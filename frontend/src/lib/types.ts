export type Space = 'company' | 'practice'
export type Role = 'owner' | 'recruiter' | 'reviewer'
export type InterviewStatus = 'pending' | 'in_progress' | 'completed' | 'terminated' | 'expired'
export type Verdict = 'pending' | 'clear' | 'review' | 'fail'
export type Decision = 'advance' | 'hold' | 'decline'

export interface Me {
  user: { email: string } | null
  organisation: { id: string; name: string; role: Role; kind: Space } | null
  /** The same account can have a hiring team and a practice space. */
  spaces: Record<Space, { name: string; role: Role } | null>
  features: { email: boolean; test_mail: boolean; face_match: boolean }
  /** Purposes (voice, scoring, drafting) that no saved key can serve. Empty means interviews can run. */
  ai_missing: string[]
  /** Results exist, so the app stays open even without a key. */
  has_interviews: boolean
  languages: Record<string, string>
  policies: string[]
  accommodations: string[]
}

export interface AiModel { id: string; name: string; kind: 'voice' | 'text'; status: 'ready' | 'busy' | 'used_up' }
export interface AiState {
  providers: { id: string; label: string; keys_url: string; voice: boolean }[]
  keys: { provider: string; ends_with: string; checked_at: string; rejected_at: string | null; last_used_at: string | null; models: AiModel[] }[]
  choices: Record<string, string>; missing: string[]; daily_interview_minutes: number | null
  usage: { provider: string; purpose: string; calls: number; input_tokens: number; output_tokens: number; minutes: number }[]
}

export interface Page<T> { count: number; next: string | null; previous: string | null; results: T[] }

export interface Competency { name: string; description: string; weight: number; anchors: Record<string, string> }
export interface Exercise { prompt: string; function: string; starter: { python?: string; javascript?: string }; tests: { args: unknown[]; expected: unknown }[] }
export interface Question { text: string; competency: string; drafted_by_ai?: boolean; exercise?: Exercise | null }
export interface CodeSubmission { question: number; language: 'python' | 'javascript'; code: string; results: { passed: number; total: number; output: string }; final: boolean; offset_ms: number }
export interface Fairness { min_group: number; step: number; answers: number; released_at: string | null; dimensions: { key: string; label: string; withheld: number; groups: { group: string; decided: number; advanced: number; selection_rate: number; impact_ratio: number | null; average_score: number | null }[] }[] }

export interface Job {
  id: string; title: string; department: string; location: string; description: string
  status: 'draft' | 'open' | 'closed'; experience_level: string; language: string; duration_minutes: number
  require_screen_share: boolean; require_id: boolean; require_side_camera: boolean; policy_name: string
  competencies: Competency[]; questions: Question[]
  counts: { invited: number | null; finished: number | null; to_review: number | null }
  created_at: string; updated_at: string
}

export interface Invite {
  id: string; job: string; job_title: string; candidate_name: string; candidate_email: string; status: string
  expired: boolean; expires_at: string; starts_at: string | null; late_minutes: number; timezone: string; interview: string | null; email_status: '' | 'queued' | 'sent' | 'failed'; emailed_at: string | null; begun: boolean; opened_at: string | null
  created_at: string; url?: string
}

export interface InterviewRow {
  id: string; job: string | null; job_title: string; candidate_name: string; candidate_email: string
  experience_level: string; language: string; status: InterviewStatus; start_time: string | null; end_time: string | null
  duration_seconds: number | null; end_reason: string
  session: { id: string; state: string; verdict: Verdict; risk_score: number; strikes: number; video_coverage: number | null } | null
  overall: number | null; scoring: Scorecard['status'] | null; decision: Decision | null; created_at: string
}

export interface CompetencyScore {
  competency: string; weight: number; score: number | null; rationale: string; evidence: { turn: number; quote: string }[]
}
/** Advice after a practice round. `error` when it could not be written. */
export interface Coaching { answers?: { question: string; worked: string; improve: string; stronger: string }[]; next_steps?: string[]; error?: string }
export interface PracticeRound {
  id: string; round: string; role: string; language: string; duration_minutes: number; experience_level: string; coding: boolean
  state: 'ready' | 'running' | 'finished'; interview: string | null; overall: number | null; scoring: Scorecard['status'] | null; at: string; url?: string
}
export interface PracticeState { rounds: PracticeRound[]; resume: { id: string; filename: string; skills: string[] } | null }
export interface Scorecard {
  status: 'pending' | 'ready' | 'insufficient' | 'failed'; overall: number | null; summary: string; strengths: string[]
  concerns: string[]; answers: { question: string; status: 'answered' | 'partly' | 'not_answered'; why: string }[]; coaching: Coaching | null; model: string; prompt_version: string; error: string; scores: CompetencyScore[]; updated_at: string
}
export interface Review {
  id: number; reviewer_label: string; decision: Decision; score_overrides: Record<string, number>; notes: string; created_at: string
}
export interface Turn { seq: number; speaker: 'candidate' | 'interviewer'; text: string; offset_ms: number }
export interface Recording { id: string; offset_ms: number; duration_ms: number; size: number }

export interface Resume {
  id: string; original_filename: string; candidate_name: string; email: string; phone: string; experience_years: number
  skills: string[]
  education: { degree: string; institution: string; year: string }[]
  work_history: { title: string; company: string; location: string; start: string | null; end: string | null; is_current: boolean; duration_months: number; bullets: string[] }[]
  parse_confidence: number
  integrity: { risk?: string; flags?: { code?: string; kind?: string; severity?: string; message?: string; detail?: string }[] }
}

export interface InterviewDetail extends InterviewRow {
  plan: { competencies?: Competency[]; questions?: Question[] }
  scorecard: Scorecard | null; reviews: Review[]; turns: Turn[]; recordings: Recording[]; submissions: CodeSubmission[]; resume: Resume | null
  candidate_rating: number | null; candidate_feedback: string
}

export interface TimelineEvent {
  seq: number; at: string; source: string; kind: string; category: string; severity: number; confidence: number; points: number
  counted: boolean; strike: boolean; details: Record<string, unknown>; evidence_ids: string[]
}
/** Where the candidate looked, as shares of the time their eyes were visible. */
export interface Attention { screen: number; away: number; down: number; longest_away_s: number; looks_away: number; seconds: number }
export interface Person { email: string; name: string; interviews: number; last: string; job: string; overall: number | null }
export interface Profile {
  email: string; name: string
  interviews: { id: string; job: string; at: string; status: InterviewStatus; minutes: number; overall: number | null; summary: string; strengths: string[]; concerns: string[]; answered: Record<'answered' | 'partly' | 'not_answered', number> | null; verdict: Verdict; attention: Attention | null; noted: Record<string, number>; decision: Decision | null; session: string }[]
  skills: { name: string; average: number; times: number }[]; noted: { kind: string; times: number; interviews: number }[]
  pictures: { id: string; session: string; kind: string; at: string; source: 'camera' | 'screen' | 'side'; box: [number, number, number, number] | null }[]
  resume: { id: string; filename: string; skills: string[]; experience_years: number } | null
}
export interface Report {
  session: { id: string; state: string; verdict: Verdict; cumulative_score: number; strikes: number; max_strikes: number; reconnects: number; termination_reason: string; started_at: string | null }
  policy: { name: string; accommodations: string[]; thresholds: { warn: number; flag: number; terminate: number } }
  coverage: { frames_analyzed: number; video: number | null; required: number | null; duration_s: number | null }
  timeline: TimelineEvent[]
  evidence: { id: string; event_seq: number | null; source: 'camera' | 'screen' | 'side'; expires_at: string }[]
  integrity: { chain_ok: boolean; events: number }
  attention: Attention | null
  id_check: { face_match: boolean | null; name_match: boolean | null; readable: boolean; problems: string[] } | null
  limitations: string[]
}

export interface Analytics {
  days: number
  funnel: { invited: number; opened: number; started: number; completed: number; reviewed: number }
  waiting_for_review: number; decisions: Partial<Record<Decision, number>>; integrity: Partial<Record<Verdict, number>>
  average_minutes: number | null; candidate_rating: { v: number | null; n: number }
  per_day: { date: string; interviews: number }[]; scores: { range: string; n: number }[]
  competencies: { name: string; average: number; n: number }[]
}
