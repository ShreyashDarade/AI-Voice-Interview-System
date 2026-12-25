import type { Exercise } from '../lib/types'

export type Language = 'python' | 'javascript'
export interface RunResult { cases: { ok: boolean; got?: string; error?: string }[]; output: string; error?: string }

/** Talks to /runner.html, a frame without origin, cookies or access to this page. */
export class CodeRunner {
  private frame = document.createElement('iframe')
  private ready: Promise<void>
  private waiting = new Map<number, (r: RunResult) => void>()
  private n = 0
  private opened: () => void = () => undefined

  constructor() {
    this.frame.setAttribute('sandbox', 'allow-scripts')
    this.frame.hidden = true
    this.frame.title = 'Code runner'
    this.frame.src = '/runner.html'
    this.ready = new Promise((ok) => { this.opened = ok })
    window.addEventListener('message', this.hear)
    document.body.append(this.frame)
  }

  private hear = (e: MessageEvent) => {
    if (e.source !== this.frame.contentWindow || !e.data?.runner) return
    if (e.data.ready) return this.opened()
    this.waiting.get(e.data.id)?.({ cases: e.data.cases ?? [], output: e.data.output ?? '', error: e.data.error })
    this.waiting.delete(e.data.id)
  }

  /** Load Python before it is needed. */
  async warm() {
    await this.ready
    this.frame.contentWindow!.postMessage({ warm: true }, '*')
  }

  async run(exercise: Exercise, language: Language, code: string): Promise<RunResult> {
    await this.ready
    const id = ++this.n
    return new Promise((ok) => {
      this.waiting.set(id, ok)
      this.frame.contentWindow!.postMessage({ id, language, code, fn: exercise.function, tests: exercise.tests }, '*')
    })
  }

  close() {
    window.removeEventListener('message', this.hear)
    this.frame.remove()
  }
}
