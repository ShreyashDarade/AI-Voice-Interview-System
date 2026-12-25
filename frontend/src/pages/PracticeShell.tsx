import { Dumbbell, LogOut, Settings2 } from 'lucide-react'
import { NavLink, Navigate, Outlet, useLocation } from 'react-router'
import { useMe, useSignOut } from '../lib/session'
import { Button, Failed, Loading, Mark } from '../ui'
import './app.css'
import './practice.css'

/** The student's app: practise and look back. Nothing about jobs, candidates or companies. */
export default function PracticeShell() {
  const me = useMe()
  const signOut = useSignOut()
  const { pathname } = useLocation()
  if (me.isPending) return <div style={{ padding: 40 }}><Loading /></div>
  if (me.error) return <div style={{ padding: 40 }}><Failed error={me.error} /></div>
  if (!me.data.user) return <Navigate to={`/login?for=practice&next=${encodeURIComponent(pathname)}`} replace />
  if (!me.data.organisation) return <Navigate to="/welcome?for=practice" replace />
  if (me.data.organisation.kind !== 'practice') return <Navigate to="/app" replace />
  if (me.data.ai_missing.length && pathname !== '/practice/key') return <Navigate to="/practice/key" replace />
  return (
    <div className="shell">
      <header className="side">
        <NavLink to="/practice" className="brand"><Mark /><span>{me.data.organisation.name}</span></NavLink>
        <nav aria-label="Main">
          <NavLink viewTransition end to="/practice"><Dumbbell aria-hidden />Practise</NavLink>
          <NavLink viewTransition to="/practice/key"><Settings2 aria-hidden />AI key</NavLink>
        </nav>
        <div className="who"><span title={me.data.user.email}>{me.data.user.email}</span><Button kind="plain" size="icon" aria-label="Sign out" onClick={() => void signOut()}><LogOut size={18} aria-hidden /></Button></div>
      </header>
      <main id="main" className="page"><Outlet /></main>
    </div>
  )
}
