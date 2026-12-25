import { Link } from 'react-router'
import { btn, useTitle } from '../ui'
import { AiKeys, AiReady, useAi } from './AiKeys'

export default function Setup() {
  useTitle('Add your AI key')
  const ready = useAi().data?.missing.length === 0
  return (
    <div className="setup-ai stack">
      <div className="stack-s">
        <h1>Bring your own AI key</h1>
        <p className="lead">The interviewer and the scorecards run on your account with an AI provider. Add a key, and you can choose from the models it is allowed to use.</p>
      </div>
      <AiKeys />
      {ready && <div className="actions next"><AiReady /><Link className={btn('ink', 'l')} to="/app/jobs/new">Create your first job</Link></div>}
    </div>
  )
}
