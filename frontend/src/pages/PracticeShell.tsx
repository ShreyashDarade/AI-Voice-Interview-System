import { CircleUser, CreditCard, Dumbbell, LogOut, Settings2 } from 'lucide-react'
import { Link, NavLink, Navigate, Outlet, useLocation } from 'react-router'
import { useMe, useSignOut } from '../lib/session'
import { Button, Failed, Loading, Mark, Note } from '../ui'
import './app.css'
import './practice.css'
import { SwitchSpace } from './Start'

/** The student's app: practise and look back. Nothing about jobs, candidates or companies. */
export default function PracticeShell() {
  const me = useMe()
  const signOut = useSignOut()
  const { pathname } = useLocation()
  if (me.isPending) return <div style={{ padding: 40 }}><Loading /></div>
  if (me.error) return <div style={{ padding: 40 }}><Failed error={me.error} /></div>
  if (!me.data.user) return <Navigate to={`/login?next=${encodeURIComponent(pathname)}`} replace />
  if (!me.data.organisation) return <Navigate to="/start?for=practice" replace />
  if (me.data.ai_missing.length && !me.data.has_interviews && !['/practice/key', '/practice/plans', '/practice/account'].includes(pathname)) return <Navigate to="/practice/key" replace />
  return (
    <div className="shell">
      <header className="side">
        <NavLink to="/practice" className="brand"><Mark /><span>{me.data.organisation.name}</span></NavLink>
        <nav aria-label="Main">
          <NavLink viewTransition end to="/practice"><Dumbbell aria-hidden />Practise</NavLink>
          <NavLink viewTransition to="/practice/key"><Settings2 aria-hidden />AI key</NavLink>
          <NavLink viewTransition to="/practice/plans"><CreditCard aria-hidden />Plans</NavLink>
          <NavLink viewTransition to="/practice/account"><CircleUser aria-hidden />Account</NavLink>
        </nav>
        <SwitchSpace />
        <div className="who"><span title={me.data.user.email}>{me.data.user.email}</span><Button kind="plain" size="icon" aria-label="Sign out" onClick={() => void signOut()}><LogOut size={18} aria-hidden /></Button></div>
      </header>
      <main id="main" className="page">
        {me.data.ai_missing.length > 0 && me.data.has_interviews && pathname !== '/practice/key' && <Note tone="warn">You cannot start a new round: no working AI key. <Link to="/practice/key">Add or check your key</Link></Note>}
        <Outlet />
      </main>
    </div>
  )
}
