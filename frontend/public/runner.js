// In the sandboxed frame. Each run gets a fresh worker that is killed when it takes too long.
const base = new URL('/', document.baseURI).href
const LIMIT = { javascript: 5000, python: 10000 }
let python = null                      // kept warm between runs: loading Python takes seconds

const source = `
const same = (a, b) => {
  if (typeof a === 'number' && typeof b === 'number') return a === b || Math.abs(a - b) < 1e-9
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((x, i) => same(x, b[i]))
  if (a && b && typeof a === 'object' && typeof b === 'object' && !Array.isArray(a) && !Array.isArray(b)) {
    const k = Object.keys(a)
    return k.length === Object.keys(b).length && k.every((x) => x in b && same(a[x], b[x]))
  }
  return a === b
}
const out = []
const log = (...x) => { if (out.join('\\n').length < 4000) out.push(x.map((v) => typeof v === 'string' ? v : JSON.stringify(v)).join(' ')) }
let py
const load = async () => { if (!py) { const { loadPyodide } = await import(BASE + 'pyodide/pyodide.mjs'); py = await loadPyodide({ indexURL: BASE + 'pyodide/', stdout: log, stderr: log }) } }
onmessage = async ({ data: { id, language, code, fn, tests } }) => {
  out.length = 0
  if (language === 'python') { try { await load() } catch (e) { return postMessage({ id, error: 'Python could not be loaded: ' + e.message }) } }
  if (id === 0) return postMessage({ id: 0, ready: true })
  postMessage({ id, started: true })
  let call
  try {
    if (language === 'python') {
      const ns = py.toPy({})
      py.runPython(code, { globals: ns })
      ns.set('__fn', ns.get(fn))
      if (!ns.get('__fn')) throw new Error('There is no function called ' + fn)
      call = (args) => { ns.set('__args', JSON.stringify(args)); return JSON.parse(py.runPython('import json as __j\\n__j.dumps(__fn(*__j.loads(__args)))', { globals: ns })) }
    } else {
      console.log = console.error = console.warn = log
      const f = new Function(code + '\\n;return typeof ' + fn + ' === "function" ? ' + fn + ' : null')()
      if (!f) throw new Error('There is no function called ' + fn)
      call = (args) => { const r = f(...structuredClone(args)); return r === undefined ? null : JSON.parse(JSON.stringify(r)) }
    }
  } catch (e) { return postMessage({ id, cases: [], output: out.join('\\n'), error: String(e.message || e).trim().split('\\n').slice(-3).join('\\n') }) }
  const cases = tests.map((t) => {
    try { const got = call(t.args); return { ok: same(got, t.expected), got: JSON.stringify(got) } }
    catch (e) { return { ok: false, error: String(e.message || e).trim().split('\\n').at(-1) } }
  })
  postMessage({ id, cases, output: out.join('\\n') })
}`

// Pyodide needs a module worker, and a frame without an origin can start one only from a data: address
const worker = () => new Worker('data:text/javascript,' + encodeURIComponent(`const BASE=${JSON.stringify(base)};${source}`), { type: 'module' })

addEventListener('message', ({ data }) => {
  const reply = (r) => parent.postMessage({ runner: true, id: data.id, ...r }, '*')
  if (data.warm) { python ??= worker(); python.postMessage({ id: 0, language: 'python' }); return }
  const w = data.language === 'python' ? (python ??= worker()) : worker()
  let timer
  const stop = () => { clearTimeout(timer); w.terminate(); if (w === python) python = null }
  w.onmessage = ({ data: r }) => {
    if (r.id !== data.id) return
    if (r.started) { timer = setTimeout(() => { stop(); reply({ cases: [], output: '', error: `Stopped after ${LIMIT[data.language] / 1000} seconds. Is there an endless loop?` }) }, LIMIT[data.language]); return }
    clearTimeout(timer)
    if (data.language !== 'python') w.terminate()
    reply(r)
  }
  w.onerror = (e) => { stop(); reply({ cases: [], output: '', error: e.message || 'The code could not be started.' }) }
  w.postMessage(data)
})
parent.postMessage({ runner: true, ready: true }, '*')
