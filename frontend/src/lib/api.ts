import type { Me, Space } from './types'

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code: string, readonly fields: Record<string, string> = {}) {
    super(message)
  }
}

const cookie = (name: string) =>
  document.cookie.split('; ').find((c) => c.startsWith(`${name}=`))?.slice(name.length + 1) ?? ''

/** Which of the person's two spaces this page belongs to. The server checks that they have it. */
export const space = (): Space => (location.pathname.startsWith('/practice') ? 'practice' : 'company')
const elsewhere = () => !/^\/(app|practice)(\/|$)/.test(location.pathname)

type Ask = () => Promise<boolean>
let askPassword: Ask | null = null
export const onPasswordNeeded = (ask: Ask) => { askPassword = ask; return () => { askPassword = null } }

/** First readable message in a nested DRF error. */
const flat = (v: unknown): string => (typeof v === 'string' ? v : v && typeof v === 'object' ? flat(Object.values(v)[0]) : '')

export async function request<T>(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<T> {
  const form = body instanceof FormData
  let r: Response
  try {
    r = await fetch(path, {
      method,
      credentials: 'same-origin',
      headers: {
        Accept: 'application/json',
        ...(body !== undefined && !form ? { 'Content-Type': 'application/json' } : {}),
        ...(elsewhere() ? {} : { 'X-Space': space() }),
        ...(method === 'GET' ? {} : { 'X-CSRFToken': cookie('csrftoken') }),
        ...headers,
      },
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    })
  } catch {
    throw new ApiError('The server cannot be reached. Check your connection and try again.', 0, 'offline')
  }
  const data = r.headers.get('content-type')?.includes('json') ? await r.json() : null
  if (r.ok) return data as T
  if (Array.isArray(data?.errors)) {                                  // django-allauth
    const fields = Object.fromEntries(data.errors.filter((e: { param?: string }) => e.param).map((e: { param: string; message: string }) => [e.param, e.message]))
    throw new ApiError(data.errors[0]?.message ?? 'That did not work.', r.status, data.errors[0]?.code ?? 'error', fields)
  }
  if (data?.error === 'confirm_password' && askPassword && await askPassword()) return request<T>(method, path, body, headers)
  const fields = data?.fields ? Object.fromEntries(Object.entries(data.fields).map(([k, v]) => [k, flat(v)])) : {}
  throw new ApiError(data?.detail || `The server answered with an error (${r.status}).`, r.status, data?.error ?? 'error', fields)
}

export const api = {
  get: <T>(path: string) => request<T>('GET', path),
  post: <T>(path: string, body: unknown = {}, headers?: Record<string, string>) => request<T>('POST', path, body, headers),
  patch: <T>(path: string, body: unknown) => request<T>('PATCH', path, body),
  delete: <T = void>(path: string) => request<T>('DELETE', path),
}

const AUTH = '/_allauth/browser/v1/auth'

/** django-allauth answers 401 while a step (such as confirming the e-mail address) is still open. */
async function authStep(method: string, path: string, body?: unknown): Promise<'done' | 'verify_email'> {
  const r = await fetch(AUTH + path, {
    method, credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-CSRFToken': cookie('csrftoken') },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await r.json().catch(() => null)
  if (r.ok) return 'done'
  const flows: { id: string; is_pending?: boolean }[] = data?.data?.flows ?? []
  if (r.status === 401 && flows.some((f) => f.id === 'verify_email' && f.is_pending)) return 'verify_email'
  if (r.status === 401 && method === 'DELETE') return 'done'
  if (r.status === 401 && path === '/password/reset') return 'done'
  if (r.status === 409) throw new ApiError('You are already signed in. Reload this page to continue.', 409, 'signed_in')
  const e = data?.errors ?? []
  throw new ApiError(e[0]?.message ?? 'That did not work. Try again.', r.status, e[0]?.code ?? 'error',
    Object.fromEntries(e.filter((x: { param?: string }) => x.param).map((x: { param: string; message: string }) => [x.param, x.message])))
}

export const auth = {
  me: () => api.get<Me>('/api/me/'),
  login: (email: string, password: string) => authStep('POST', '/login', { email, password }),
  signup: (email: string, password: string) => authStep('POST', '/signup', { email, password }),
  confirm: (password: string) => authStep('POST', '/reauthenticate', { password }),
  logout: () => authStep('DELETE', '/session'),
  requestReset: (email: string) => authStep('POST', '/password/request', { email }),
  reset: (key: string, password: string) => authStep('POST', '/password/reset', { key, password }),
  verifyEmail: (key: string) => authStep('POST', '/email/verify', { key }),
}
