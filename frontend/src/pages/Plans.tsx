import { Check } from 'lucide-react'
import { useState } from 'react'
import type { Space } from '../lib/types'
import { Button, Dialog, Tag, useTitle } from '../ui'

interface Plan { name: string; text: string; points: string[]; now?: boolean }
const PLANS: Record<Space, Plan[]> = {
  company: [
    { name: 'Bring your own key', now: true, text: 'You pay your AI provider directly.', points: ['Every feature', 'Google, OpenAI and six more providers', 'You set a daily limit'] },
    { name: 'Team', text: 'AI included, nothing to set up.', points: ['No AI key needed', 'Interview minutes every month', 'One invoice'] },
    { name: 'Enterprise', text: 'For many teams and strict rules.', points: ['Everything in Team', 'Single sign-on', 'Your own terms and support'] },
  ],
  practice: [
    { name: 'Bring your own key', now: true, text: 'You pay your AI provider directly.', points: ['Every feature', 'Google, OpenAI and six more providers', 'You set a daily limit'] },
    { name: 'Student', text: 'AI included, start talking right away.', points: ['No AI key needed', 'Practice minutes every month', 'Cancel at any time'] },
  ],
}

/** Paid plans are announced, not sold: nothing here talks to a payment service yet. */
export function Plans({ space }: { space: Space }) {
  const [asked, setAsked] = useState<Plan | null>(null)
  return (
    <>
      <div className="plans">
        {PLANS[space].map((p) => (
          <article key={p.name} data-now={p.now}>
            <div className="row between"><h3>{p.name}</h3>{p.now ? <Tag tone="good">Your plan</Tag> : <Tag>Coming soon</Tag>}</div>
            <p>{p.text}</p>
            <ul>{p.points.map((x) => <li key={x}><Check size={16} strokeWidth={2.6} aria-hidden />{x}</li>)}</ul>
            {p.now ? <p className="muted">Active now</p> : <Button onClick={() => setAsked(p)}>Choose {p.name}</Button>}
          </article>
        ))}
      </div>
      <Dialog open={asked !== null} onClose={() => setAsked(null)} title="Coming soon" description={`The ${asked?.name ?? ''} plan is not available yet. Until then everything works with your own AI key.`}>
        <div className="actions"><Button kind="ink" onClick={() => setAsked(null)}>Got it</Button></div>
      </Dialog>
    </>
  )
}

export default function PlansPage({ space }: { space: Space }) {
  useTitle('Plans')
  return <div className="stack"><div className="stack-s"><h1>Plans</h1><p className="lead muted">Today you use the platform with your own AI key. Plans with AI included are on their way.</p></div><Plans space={space} /></div>
}
