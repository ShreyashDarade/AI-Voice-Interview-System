import { Check, Copy } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import './guide.css'

export type Part = { id: string; title: string; body: ReactNode }

/** Long explanations: a list of parts that stays in view, and the parts below each other. */
export function Guide({ parts, label }: { parts: Part[]; label: string }) {
  return (
    <div className="guide">
      <nav className="guide-toc" aria-label={label}><ul>{parts.map((p) => <li key={p.id}><a href={`#${p.id}`}>{p.title}</a></li>)}</ul></nav>
      <div className="guide-body">{parts.map((p) => <section key={p.id} id={p.id}><h2>{p.title}</h2>{p.body}</section>)}</div>
    </div>
  )
}

/** Text to copy, such as a command. */
export function Code({ children, name }: { children: string; name: string }) {
  const [copied, setCopied] = useState(false)
  const copy = () => void navigator.clipboard.writeText(children).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1600) })
  return (
    <figure className="code-block">
      <figcaption>{name}<button type="button" onClick={copy}>{copied ? <Check size={16} aria-hidden /> : <Copy size={16} aria-hidden />}<span role="status">{copied ? 'Copied' : 'Copy'}</span></button></figcaption>
      <pre tabIndex={0}><code>{children}</code></pre>
    </figure>
  )
}

export const Facts = ({ head, rows }: { head: [string, string]; rows: [ReactNode, ReactNode][] }) => (
  <div className="scroll-x"><table className="table guide-table"><thead><tr><th>{head[0]}</th><th>{head[1]}</th></tr></thead><tbody>{rows.map(([a, b], i) => <tr key={i}><td>{a}</td><td>{b}</td></tr>)}</tbody></table></div>
)
