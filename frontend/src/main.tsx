import '@fontsource-variable/funnel-display'
import '@fontsource-variable/funnel-sans'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, StrictMode, Suspense, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, Navigate, isRouteErrorResponse, Outlet, RouterProvider, ScrollRestoration, useLocation, useRouteError } from 'react-router'
import { ApiError } from './lib/api'
import { followPointer } from './lib/ink'
import './styles.css'
import { btn, Button, Loading, Toasts, useTitle } from './ui'
import { ConfirmPassword } from './ui/ConfirmPassword'

const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 10_000, retry: (n, e) => !(e instanceof ApiError && e.status >= 400 && e.status < 500) && n < 2 } },
})

const Landing = lazy(() => import('./landing/Landing'))
const Candidate = lazy(() => import('./candidate/Flow'))
const SideCamera = lazy(() => import('./candidate/SideCamera'))
const AppShell = lazy(() => import('./pages/AppShell'))
const Interviews = lazy(() => import('./pages/Interviews'))
const InterviewPage = lazy(() => import('./pages/Interview'))
const Jobs = lazy(() => import('./pages/Jobs'))
const JobPage = lazy(() => import('./pages/Job'))
const Candidates = lazy(() => import('./pages/Candidates'))
const CandidateProfile = lazy(() => import('./pages/Candidates').then((m) => ({ default: m.CandidateProfile })))
const Analytics = lazy(() => import('./pages/Analytics'))
const PracticeShell = lazy(() => import('./pages/PracticeShell'))
const Practice = lazy(() => import('./pages/Practice'))
const PracticeResult = lazy(() => import('./pages/PracticeResult'))
const Setup = lazy(() => import('./pages/Setup'))
const Settings = lazy(() => import('./pages/Settings'))
const authPages = () => import('./pages/Auth')
const page = (name: keyof Awaited<ReturnType<typeof authPages>>) => lazy(() => authPages().then((m) => ({ default: m[name] })))
const [Login, Signup, Forgot, Reset, Verify, Join] = [page('Login'), page('Signup'), page('Forgot'), page('Reset'), page('Verify'), page('Join')]
const Start = lazy(() => import('./pages/Start'))
const HowItWorks = lazy(() => import('./pages/HowItWorks'))
const Developers = lazy(() => import('./pages/Developers'))
const PracticeAccount = lazy(() => import('./pages/Account'))
const Plans = lazy(() => import('./pages/Plans'))

function Root() {
  const { pathname } = useLocation()
  const first = useRef(true)
  // A new page starts at its content for people who use a keyboard or a screen reader, unless a field there already took the focus.
  useEffect(() => {
    if (first.current) { first.current = false; return }
    const main = document.getElementById('main')
    if (!main || main.contains(document.activeElement)) return
    main.tabIndex = -1
    main.focus({ preventScroll: true })
  }, [pathname])
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <Suspense fallback={<div style={{ padding: 40 }}><Loading /></div>}><Outlet /></Suspense>
      <ConfirmPassword />
      <ScrollRestoration />
    </>
  )
}

function Missing() {
  useTitle('Page not found')
  return (
    <main id="main" style={{ padding: '18vh 24px', maxWidth: 620, margin: '0 auto' }} className="stack">
      <h1>There is no page at this address</h1>
      <p className="muted">The link may be old, or part of it is missing.</p>
      <div className="actions"><a className={btn('ink')} href="/">Go to the start page</a></div>
    </main>
  )
}

/** A part of the app that could not be fetched: usually an old tab after a new version was put online. */
const STALE = /dynamically imported module|Importing a module script failed|Unable to preload|not a valid JavaScript MIME type/i
let reloading = false
/** Reloads by itself, but not twice within five minutes, so that a lasting fault cannot make the page go round for ever. */
function reloadOnce() {
  if (reloading) return true
  try {
    if (Date.now() - Number(sessionStorage.getItem('reloaded-at')) < 300_000) return false
    sessionStorage.setItem('reloaded-at', String(Date.now()))
  } catch { return false }
  reloading = true
  location.reload()
  return true
}

function Broken() {
  const error = useRouteError()
  const missing = isRouteErrorResponse(error) && error.status === 404
  const [reload] = useState(() => error instanceof Error && STALE.test(error.message) && reloadOnce())
  if (missing) return <Missing />
  return reload ? <div style={{ padding: 40 }}><Loading /></div> : <Crashed />
}

function Crashed() {
  useTitle('Something went wrong')
  return (
    <main id="main" style={{ padding: '18vh 24px', maxWidth: 620, margin: '0 auto' }} className="stack">
      <h1>Something went wrong</h1>
      <p className="muted">Reloading usually puts it right; if it does not, check your connection and try again in a few minutes.</p>
      <div className="actions"><Button kind="ink" onClick={() => location.reload()}>Reload</Button></div>
    </main>
  )
}

const router = createBrowserRouter([{
  element: <Root />,
  errorElement: <Broken />,
  children: [
    { path: '/', element: <Landing /> },
    { path: '/i/:token', element: <Candidate /> },
    { path: '/side/:session', element: <SideCamera /> },
    { path: '/how-it-works', element: <HowItWorks /> },
    { path: '/login', element: <Login /> },
    { path: '/signup', element: <Signup /> },
    { path: '/forgot-password', element: <Forgot /> },
    { path: '/reset-password/:key', element: <Reset /> },
    { path: '/verify-email/:key', element: <Verify /> },
    { path: '/start', element: <Start /> },
    { path: '/join/:token', element: <Join /> },
    {
      path: '/app', element: <AppShell />, children: [
        { index: true, element: <Navigate to="interviews" replace /> },
        { path: 'interviews', element: <Interviews /> },
        { path: 'interviews/:id', element: <InterviewPage /> },
        { path: 'jobs', element: <Jobs /> },
        { path: 'jobs/new', element: <JobPage key="new" /> },
        { path: 'jobs/:id', element: <JobPage /> },
        { path: 'candidates', element: <Candidates /> },
        { path: 'candidates/profile', element: <CandidateProfile /> },
        { path: 'analytics', element: <Analytics /> },
        { path: 'setup', element: <Setup /> },
        { path: 'plans', element: <Plans space="company" /> },
        { path: 'settings', element: <Settings /> },
        { path: 'developers', element: <Developers /> },
      ],
    },
    {
      path: '/practice', element: <PracticeShell />, children: [
        { index: true, element: <Practice /> },
        { path: 'key', element: <Setup practice /> },
        { path: 'plans', element: <Plans space="practice" /> },
        { path: 'account', element: <PracticeAccount /> },
        { path: ':id', element: <PracticeResult /> },
      ],
    },
    { path: '*', element: <Missing /> },
  ],
}])

followPointer()
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={client}><Toasts><RouterProvider router={router} /></Toasts></QueryClientProvider>
  </StrictMode>,
)
