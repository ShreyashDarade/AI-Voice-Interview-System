/** What the browser can see about focus, clipboard, displays and shortcuts. The list matches the consent text. */
export type Report = (kind: string, data: Record<string, unknown>) => void

export function watchBrowser(report: Report): () => void {
  const off: (() => void)[] = []
  const on = <T extends EventTarget>(target: T, type: string, fn: (e: Event) => void) => {
    target.addEventListener(type, fn, true)
    off.push(() => target.removeEventListener(type, fn, true))
  }

  on(document, 'visibilitychange', () => report('visibility', { hidden: document.hidden }))
  on(window, 'blur', () => report('focus', { focused: false }))
  on(window, 'focus', () => report('focus', { focused: true }))
  on(document, 'fullscreenchange', () => report('fullscreen', { active: Boolean(document.fullscreenElement) }))
  on(document, 'contextmenu', (e) => { e.preventDefault(); report('contextmenu', {}) })
  for (const action of ['copy', 'cut', 'paste'] as const)
    on(document, action, (e) => report('clipboard', { action, length: action === 'paste' ? ((e as ClipboardEvent).clipboardData?.getData('text').length ?? 0) : (document.getSelection()?.toString().length ?? 0) }))
  on(document, 'keydown', (e) => {
    const k = e as KeyboardEvent
    if (!(k.ctrlKey || k.metaKey || k.altKey || k.key === 'PrintScreen' || k.key === 'F12')) return
    const combo = [k.ctrlKey && 'ctrl', k.metaKey && 'meta', k.altKey && 'alt', k.shiftKey && 'shift', k.key.toLowerCase()].filter(Boolean).join('+')
    if (!['ctrl+control', 'meta+meta', 'alt+alt'].includes(combo)) report('shortcut', { combo })
  })

  const s = window.screen as Screen & { isExtended?: boolean } & EventTarget
  report('env', { webdriver: navigator.webdriver, display_count: s.isExtended ? 2 : 1 })
  report('fullscreen', { active: Boolean(document.fullscreenElement) })
  if ('isExtended' in s) on(s, 'change', () => { if (s.isExtended) report('displays', { extended: true, count: 2 }) })
  return () => off.forEach((f) => f())
}

const b64url = (b: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(b))).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '')

export async function signer(key: string) {
  const enc = new TextEncoder()
  const k = await crypto.subtle.importKey('raw', enc.encode(key), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign'])
  return async (session: string, seq: number, payload: string) => b64url(await crypto.subtle.sign('HMAC', k, enc.encode(`${session}:${seq}:${payload}`)))
}
