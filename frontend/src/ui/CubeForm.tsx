import { useEffect, useRef, useState } from 'react'
import { COUNT, FORMS, REST, type Shape } from './cubeShapes'

export interface Voice { level: number; speaking: boolean }

/**
 * A block of small floating cubes. While a person speaks it comes apart and builds one shape after another, looser when they
 * are louder; in silence it settles back into the block. `listen` is asked for the voice on every frame.
 */
export function CubeForm({ listen, className = '' }: { listen: () => Voice; className?: string }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const ask = useRef(listen)
  const [plain, setPlain] = useState(false)
  useEffect(() => { ask.current = listen })
  useEffect(() => {
    const el = canvas.current!
    const gl = el.getContext('webgl2', { alpha: true, antialias: true, premultipliedAlpha: true })
    const scene = gl && build(gl)
    if (!gl || !scene) { queueMicrotask(() => setPlain(true)); return }
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
    const at = REST.places.slice(), speed = new Float32Array(COUNT * 3), spin = new Float32Array(COUNT)
    let shape: Shape = REST, next = Math.floor(Math.random() * FORMS.length), size = REST.size
    let raf = 0, last = 0, energy = 0, turn = 0.6, since = 0, quiet = 0, tiltX = 0, tiltY = 0, wantX = 0, wantY = 0

    const become = (s: Shape) => {
      if (s === shape) return
      shape = s
      for (let i = 0; i < COUNT * 3; i++) speed[i]! += (Math.random() - 0.5) * 2.6         // every cube takes its own way
    }
    const resize = new ResizeObserver(() => {
      const d = Math.min(2, devicePixelRatio), w = Math.max(1, Math.round(el.clientWidth * d)), h = Math.max(1, Math.round(el.clientHeight * d))
      if (el.width !== w || el.height !== h) { el.width = w; el.height = h }
    })
    resize.observe(el)
    const point = (e: PointerEvent) => { const r = el.getBoundingClientRect(); wantY = Math.max(-1, Math.min(1, (e.clientX - r.left - r.width / 2) / innerWidth * 2)) * 0.5; wantX = Math.max(-1, Math.min(1, (e.clientY - r.top - r.height / 2) / innerHeight * 2)) * 0.35 }
    if (!calm) window.addEventListener('pointermove', point, { passive: true })

    const frame = (t: number) => {
      raf = requestAnimationFrame(frame)
      if (gl.isContextLost()) return
      const dt = Math.min(0.033, (t - last) / 1000 || 0.016)
      last = t
      const v = ask.current(), drive = v.speaking ? Math.min(1, 0.18 + v.level) : 0
      energy += (drive - energy) * (drive > energy ? 0.3 : 0.07)
      if (!calm) {
        if (v.speaking) {
          quiet = 0
          since += dt
          if (shape === REST ? since > 0.12 : since > 2.4) { become(FORMS[next]!); next = (next + 1) % FORMS.length; since = 0 }
        } else if ((quiet += dt) > 1.1) { since = 0; become(REST) }
        size += (shape.size - size) * 0.06
        tiltX += (wantX - tiltX) * 0.05
        tiltY += (wantY - tiltY) * 0.05
        turn += dt * (0.16 + energy * 0.7)
        const goal = shape.places
        for (let i = 0; i < COUNT; i++) {
          const n = i * 3, own = scene.seeds[i]!, k = 26 + own * 46, damp = 2 * Math.sqrt(k) * 0.62
          const gx = goal[n]!, gy = goal[n + 1]!, gz = goal[n + 2]!
          // louder speech pushes groups of cubes outward, each group in its own rhythm
          const push = 1 + energy * (0.1 + 0.34 * Math.max(0, Math.sin(t * 0.0065 + own * 6.3 + gy * 2)))
          const float = 0.012 + energy * 0.03, a = t * 0.0011 + own * 40
          const px = gx * push + Math.sin(a) * float, py = gy * push + Math.cos(a * 1.3) * float, pz = gz * push + Math.sin(a * 0.8) * float
          speed[n]! += ((px - at[n]!) * k - speed[n]! * damp) * dt
          speed[n + 1]! += ((py - at[n + 1]!) * k - speed[n + 1]! * damp) * dt
          speed[n + 2]! += ((pz - at[n + 2]!) * k - speed[n + 2]! * damp) * dt
          at[n]! += speed[n]! * dt
          at[n + 1]! += speed[n + 1]! * dt
          at[n + 2]! += speed[n + 2]! * dt
          const fast = Math.min(1, Math.hypot(speed[n]!, speed[n + 1]!, speed[n + 2]!) * 0.45)
          spin[i]! += (fast - spin[i]!) * 0.12
        }
      }
      scene.draw(at, spin, { width: el.width, height: el.height, size: size * (1 + energy * 0.22), energy, turn: turn + tiltY, tilt: 0.42 + tiltX })
    }
    raf = requestAnimationFrame(frame)
    return () => { cancelAnimationFrame(raf); resize.disconnect(); window.removeEventListener('pointermove', point); scene.free() }
  }, [])
  return <div className={`cube-form ${className}`} aria-hidden>{plain ? <Plain listen={listen} /> : <canvas ref={canvas} />}</div>
}

/** Where the browser has no WebGL: one square that grows with the voice. */
function Plain({ listen }: { listen: () => Voice }) {
  const el = useRef<HTMLElement>(null), ask = useRef(listen)
  useEffect(() => { ask.current = listen })
  useEffect(() => {
    let raf = 0, e = 0
    const step = () => { const v = ask.current(); e += ((v.speaking ? 0.2 + v.level : 0) - e) * 0.15; el.current?.style.setProperty('--e', e.toFixed(3)); raf = requestAnimationFrame(step) }
    step()
    return () => cancelAnimationFrame(raf)
  }, [])
  return <i ref={el} className="cube-plain" />
}

const VERTEX = `#version 300 es
in vec3 corner; in vec3 side; in vec3 place; in float spin; in float seed;
uniform mat3 view; uniform float size, aspect;
out float light; out float tint;
vec3 around(vec3 v, vec3 k, float a) { return v * cos(a) + cross(k, v) * sin(a) + k * dot(k, v) * (1. - cos(a)); }
void main() {
  vec3 axis = normalize(vec3(sin(seed * 31.), cos(seed * 17.), sin(seed * 53.) + .01));
  float a = spin * (2. + seed * 4.);
  vec3 p = view * (place + around(corner * size, axis, a)), n = view * around(side, axis, a);
  light = .42 + .58 * max(0., dot(n, normalize(vec3(.35, .85, .55))));
  tint = seed;
  float z = 4.6 - p.z, f = 2.15;
  gl_Position = vec4(p.x * f / max(aspect, 1.), p.y * f * min(aspect, 1.), (z - 2.) / 3.2 * z - z * .3, z);
}`
const PIXEL = `#version 300 es
precision mediump float;
in float light; in float tint; uniform float energy; out vec4 color;
void main() {
  vec3 pencil = mix(vec3(.40, .43, .49), vec3(.86, .88, .92), light);
  vec3 ink = mix(vec3(.04, .15, .52), mix(vec3(.16, .36, .95), vec3(.52, .66, 1.), step(.86, tint)), light);
  color = vec4(mix(pencil, ink, smoothstep(0., .34, energy + (tint - .5) * .12)), 1.);
}`

function build(gl: WebGL2RenderingContext) {
  const program = gl.createProgram()
  for (const [kind, text] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, PIXEL]] as const) {
    const s = gl.createShader(kind)!
    gl.shaderSource(s, text)
    gl.compileShader(s)
    gl.attachShader(program, s)
  }
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null
  gl.useProgram(program)
  const corners: number[] = []
  for (const axis of [0, 1, 2]) for (const s of [-1, 1]) {
    const n = [0, 0, 0]; n[axis] = s
    const u = (axis + 1) % 3, w = (axis + 2) % 3
    for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, -1], [1, 1], [-1, 1]] as const) { const p = [0, 0, 0]; p[axis] = s; p[u] = a * s; p[w] = b; corners.push(...p, ...n) }
  }
  const seeds = Float32Array.from({ length: COUNT }, (_, i) => ((i * 0.61803398875) % 1))
  const attribute = (name: string, data: Float32Array | number, parts: number, stride = 0, offset = 0, each = 0, buffer = gl.createBuffer()) => {
    const at = gl.getAttribLocation(program, name)
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
    if (typeof data === 'number') gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW)
    else gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW)
    gl.enableVertexAttribArray(at)
    gl.vertexAttribPointer(at, parts, gl.FLOAT, false, stride, offset)
    gl.vertexAttribDivisor(at, each)
    return buffer
  }
  const cube = new Float32Array(corners), shared = attribute('corner', cube, 3, 24)
  attribute('side', cube, 3, 24, 12, 0, shared)
  const places = attribute('place', COUNT * 12, 3, 0, 0, 1), spins = attribute('spin', COUNT * 4, 1, 0, 0, 1)
  attribute('seed', seeds, 1, 0, 0, 1)
  const u = (n: string) => gl.getUniformLocation(program, n)
  const uniforms = { view: u('view'), size: u('size'), aspect: u('aspect'), energy: u('energy') }
  gl.enable(gl.DEPTH_TEST)
  gl.enable(gl.CULL_FACE)
  return {
    seeds,
    draw(at: Float32Array, spin: Float32Array, o: { width: number; height: number; size: number; energy: number; turn: number; tilt: number }) {
      gl.viewport(0, 0, o.width, o.height)
      gl.clearColor(0, 0, 0, 0)
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
      gl.bindBuffer(gl.ARRAY_BUFFER, places)
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, at)
      gl.bindBuffer(gl.ARRAY_BUFFER, spins)
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, spin)
      const [cy, sy, cx, sx] = [Math.cos(o.turn), Math.sin(o.turn), Math.cos(o.tilt), Math.sin(o.tilt)]
      gl.uniformMatrix3fv(uniforms.view, false, [cy, sx * sy, -cx * sy, 0, cx, sx, sy, -sx * cy, cx * cy])
      gl.uniform1f(uniforms.size, o.size)
      gl.uniform1f(uniforms.aspect, o.width / o.height)
      gl.uniform1f(uniforms.energy, o.energy)
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, COUNT)
    },
    free() { for (const b of [shared, places, spins]) gl.deleteBuffer(b); gl.deleteProgram(program) },
  }
}
