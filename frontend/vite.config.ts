import react from '@vitejs/plugin-react'
import { cpSync, createReadStream, existsSync } from 'node:fs'
import { join } from 'node:path'
import { defineConfig, type Plugin } from 'vite'

const backend = process.env.BACKEND_URL ?? 'http://127.0.0.1:8000'
const PYTHON = ['pyodide.mjs', 'pyodide.asm.mjs', 'pyodide.asm.wasm', 'python_stdlib.zip', 'pyodide-lock.json']
const TYPES: Record<string, string> = { js: 'text/javascript', mjs: 'text/javascript', wasm: 'application/wasm', zip: 'application/zip', json: 'application/json' }

/** Python for the coding exercises (Pyodide), served from here so that no candidate's browser calls a third party. */
function pyodide(): Plugin {
  let out = 'dist'
  return {
    name: 'pyodide',
    configResolved(c) { out = join(c.root, c.build.outDir) },
    configureServer(server) {
      server.middlewares.use('/pyodide/', (req, res, next) => {
        const name = (req.url ?? '').split('?')[0]!.replace(/^\//, '')
        const file = join('node_modules/pyodide', name)
        if (!PYTHON.includes(name) || !existsSync(file)) return next()
        res.setHeader('Content-Type', TYPES[name.split('.').at(-1)!]!)
        res.setHeader('Access-Control-Allow-Origin', '*')          // the sandboxed runner has no origin of its own
        createReadStream(file).pipe(res)
      })
    },
    closeBundle() { for (const f of PYTHON) cpSync(join('node_modules/pyodide', f), join(out, 'pyodide', f)) },
  }
}

// The browser only ever talks to one origin: this dev server, or nginx in production.
export default defineConfig({
  plugins: [react(), pyodide()],
  // Loaded on demand. Found late, they would make the dev server reload the page in the middle of an interview.
  optimizeDeps: {
    include: ['qrcode', 'codemirror', '@codemirror/commands', '@codemirror/lang-javascript', '@codemirror/lang-python', '@codemirror/language', '@codemirror/state', '@codemirror/view'],
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': backend,
      '/_allauth': backend,
      '/ws': { target: backend, ws: true },
    },
  },
})
