import { BarChart3, Briefcase, CreditCard, LogOut, MessagesSquare, Settings2, UsersRound } from 'lucide-react'
import { Link, NavLink, Navigate, Outlet, useLocation } from 'react-router'
import { useMe, useSignOut } from '../lib/session'
import { Button, Failed, Loading, Mark, Note } from '../ui'
import './app.css'
import { SwitchSpace } from './Start'

export default function AppShell() {
  const me = useMe()
  const signOut = useSignOut()
  const { pathname } = useLocation()
  if (me.isPending) return <div style={{ padding: 40 }}><Loading /></div>
  if (me.error) return <div style={{ padding: 40 }}><Failed error={me.error} /></div>
  if (!me.data.user) return <Navigate to={`/login?next=${encodeURIComponent(pathname)}`} replace />
  if (!me.data.organisation) return <Navigate to="/start" replace />
  const owner = me.data.organisation.role === 'owner'
  if (me.data.ai_missing.length && owner && !me.data.has_interviews && !['/app/setup', '/app/settings', '/app/plans'].includes(pathname)) return <Navigate to="/app/setup" replace />
  return (
    <div className="shell">
      <header className="side">
        <NavLink to="/app/interviews" className="brand"><Mark /><span>{me.data.organisation.name}</span></NavLink>
        <nav aria-label="Main">
          <NavLink viewTransition to="/app/interviews"><MessagesSquare aria-hidden />Interviews</NavLink>
          <NavLink viewTransition to="/app/jobs"><Briefcase aria-hidden />Jobs</NavLink>
          <NavLink viewTransition to="/app/candidates"><UsersRound aria-hidden />Candidates</NavLink>
          <NavLink viewTransition to="/app/analytics"><BarChart3 aria-hidden />Analytics</NavLink>
          <NavLink viewTransition to="/app/settings"><Settings2 aria-hidden />Settings</NavLink>
          <NavLink viewTransition to="/app/plans"><CreditCard aria-hidden />Plans</NavLink>
        </nav>
        <SwitchSpace />
        <div className="who"><span title={me.data.user.email}>{me.data.user.email}</span><Button kind="plain" size="icon" aria-label="Sign out" onClick={() => void signOut()}><LogOut size={18} aria-hidden /></Button></div>
      </header>
      <main id="main" className="page">
        {me.data.ai_missing.length > 0 && !owner && <Note tone="warn">Interviews cannot run yet: an owner of {me.data.organisation.name} has to add an AI key under Settings.</Note>}
        {me.data.ai_missing.length > 0 && owner && me.data.has_interviews && <Note tone="warn">New interviews cannot run: no working AI key. <Link to="/app/settings">Add or check your key</Link></Note>}
        <Outlet />
      </main>
    </div>
  )
}
