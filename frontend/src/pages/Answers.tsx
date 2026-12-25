import type { Scorecard } from '../lib/types'
import { Tag } from '../ui'

const STATE = { answered: ['Answered', 'good'], partly: ['Partly', 'warn'], not_answered: ['Not answered', 'bad'] } as const
/** Every question that was asked, and whether there was an answer to it. */
export const Answers = ({ list }: { list: Scorecard['answers'] }) => (
  <ul className="answers">{list.map((a, i) => <li key={i}><Tag tone={STATE[a.status][1]}>{STATE[a.status][0]}</Tag><div><p>{a.question}</p>{a.why && a.status !== 'answered' && <p className="muted">{a.why}</p>}</div></li>)}</ul>
)
