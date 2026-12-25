/** Tells controls where the pointer is, so ink can spread from there (styles.css, "ink"). One listener for the page. */
const INKED = '.btn, .choices span, .providers span, .rating span, .mine button, .side nav a, .views button, .drop'

export function followPointer() {
  if (!matchMedia('(hover: hover)').matches) return
  document.addEventListener('pointermove', (e) => {
    const el = (e.target as Element | null)?.closest?.<HTMLElement>(INKED)
    if (!el) return
    const r = el.getBoundingClientRect()
    el.style.setProperty('--x', `${e.clientX - r.left}px`)
    el.style.setProperty('--y', `${e.clientY - r.top}px`)
  }, { passive: true })
}
