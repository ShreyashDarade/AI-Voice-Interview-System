import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { CubeScene, type Moment } from './CubeScene'
import { building, cap, cloud, type CubeShape, loop } from './cubeShapes'
import './choice.css'

export type Side = 'company' | 'practice'
const SHAPE: Record<Side, number> = { company: 2, practice: 3 }
const TURN = [0, -0.25, -0.38, 0.22]

/** The two ways into the product, next to cubes that build a sign for the one you point at. */
export function Choice({ children, foot, options }: { children: ReactNode; foot?: ReactNode; options: { side: Side; content: ReactNode }[] }) {
  const [shapes, setShapes] = useState<CubeShape[] | null>(null)
  const [side, setSide] = useState<Side | null>(null)
  const still = useMemo(() => matchMedia('(prefers-reduced-motion: reduce)').matches, [])
  useEffect(() => { const id = requestAnimationFrame(() => setShapes([cloud(), loop(), building(), cap()])); return () => cancelAnimationFrame(id) }, [])
  const want = useRef(1)
  useEffect(() => { want.current = side ? SHAPE[side] : 1 }, [side])
  const now = useRef({ from: 0, to: 1, gone: 0 })
  const moment = useCallback((dt: number): Moment => {
    const n = now.current
    if (n.gone >= 1 && n.to !== want.current) { n.from = n.to; n.to = want.current; n.gone = 0 }
    // somebody who has changed their mind does not wait for the rest of the first change
    n.gone = still ? 1 : Math.min(1, n.gone + dt * (n.to === want.current ? 0.95 : 2.4))
    const ease = n.gone * n.gone * (3 - 2 * n.gone)
    return { ...n, turn: TURN[n.from]! + (TURN[n.to]! - TURN[n.from]!) * ease }
  }, [still])
  return (
    <div className="choice">
      {shapes && <CubeScene shapes={shapes} moment={moment} still={still} />}
      <div className="choice-text">
        {children}
        <div className="choice-doors">
          {options.map((o) => <div key={o.side} onPointerEnter={() => setSide(o.side)} onPointerLeave={() => setSide(null)} onFocus={() => setSide(o.side)} onBlur={() => setSide(null)}>{o.content}</div>)}
        </div>
        {foot}
      </div>
    </div>
  )
}
