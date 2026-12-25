import { useEffect, useRef, useState } from 'react'
import { type Blocks, COUNT, objects, river } from './blockObjects'

export interface Voice { level: number; speaking: boolean }

/**
 * Floating metal blocks. In silence they drift past as a loose river. When a person speaks they pour in, block by block, and
 * build an object that moves with the voice: a robot whose jaw follows the words, a microphone, headphones, a speech bubble.
 * After a while they let go and build the next one. `listen` is asked for the voice on every frame.
 */
export function VoiceForm({ listen, className = '' }: { listen: () => Voice; className?: string }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const ask = useRef(listen)
  const [plain, setPlain] = useState(false)
  useEffect(() => { ask.current = listen })
  useEffect(() => {
    const el = canvas.current!
    const gl = el.getContext('webgl2', { alpha: true, antialias: true, premultipliedAlpha: true })
    const scene = gl && build(gl)
    if (!gl || !scene) { queueMicrotask(() => setPlain(true)); return }
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches, kits = objects(), seeds = scene.seeds
    const at = new Float32Array(COUNT * 3), speed = new Float32Array(COUNT * 3), look = new Float32Array(COUNT * 3)        // look: tumble, glow, scale
    const home = new Int8Array(COUNT).fill(-1), leave = new Float32Array(COUNT), goal = new Float32Array(3)
    for (let i = 0; i < COUNT; i++) { river(i, 0, at, i * 3); look[i * 3 + 2] = 0.05 }
    let kit = -1, next = 0, raf = 0, last = 0, clock = 0, energy = 0, loud = 0, turn = -0.35, spoken = 0, quiet = 0, tiltX = 0, tiltY = 0, wantX = 0, wantY = 0

    /** The change runs through the object from one side to the other, as if a wind took the blocks along. */
    const change = (to: number) => {
      kit = to
      for (let i = 0; i < COUNT; i++) leave[i] = clock + (at[i * 3]! + 1.3) * 0.32 + seeds[i]! * 0.22
    }
    const resize = new ResizeObserver(() => {
      const d = Math.min(2, devicePixelRatio), w = Math.max(1, Math.round(el.clientWidth * d)), h = Math.max(1, Math.round(el.clientHeight * d))
      if (el.width !== w || el.height !== h) { el.width = w; el.height = h }
    })
    resize.observe(el)
    const point = (e: PointerEvent) => { wantY = (e.clientX / innerWidth - 0.5) * 0.7; wantX = (e.clientY / innerHeight - 0.5) * 0.3 }
    if (!calm) window.addEventListener('pointermove', point, { passive: true })

    const frame = (t: number) => {
      raf = requestAnimationFrame(frame)
      if (gl.isContextLost()) return
      const dt = Math.min(0.033, (t - last) / 1000 || 0.016)
      last = t
      clock += dt
      const v = ask.current()
      loud += ((v.speaking ? Math.min(1, v.level * 1.5) : 0) - loud) * 0.35
      energy += ((v.speaking ? 1 : 0) - energy) * (v.speaking ? 0.12 : 0.03)
      if (v.speaking) {
        quiet = 0
        spoken += dt
        if (kit < 0 ? spoken > 0.15 : spoken > 6.5) { change(next); next = (next + 1) % kits.length; spoken = 0 }
      } else if ((quiet += dt) > 1.6 && kit >= 0) { spoken = 0; change(-1) }
      tiltX += (wantX - tiltX) * 0.05
      tiltY += (wantY - tiltY) * 0.05
      turn = kit < 0 ? turn + dt * 0.1 : turn + (Math.sin(clock * 0.5) * 0.42 - Math.atan2(Math.sin(turn), Math.cos(turn))) * 0.03
      for (let i = 0; i < COUNT; i++) {
        const n = i * 3, own = seeds[i]!
        if (home[i] !== kit && clock >= leave[i]!) {
          home[i] = kit
          // off on an arc of its own
          speed[n]! += (own - 0.3) * 3.4; speed[n + 1]! += Math.sin(own * 40) * 2.6; speed[n + 2]! += Math.cos(own * 60) * 2.8
        }
        const o: Blocks | undefined = home[i]! < 0 ? undefined : kits[home[i]!]
        let k = 4 + own * 5, damp = 3.4, size = 0.026 + own * 0.034, glow = 0
        if (o && i < o.used) {
          const lift = loud * (0.8 + 0.2 * Math.sin(clock * 21 + own * 6))
          goal[0] = o.places[n]! + o.moves[n]! * lift; goal[1] = o.places[n + 1]! + o.moves[n + 1]! * lift; goal[2] = o.places[n + 2]! + o.moves[n + 2]! * lift
          k = 42 + own * 40; damp = 2 * Math.sqrt(k) * 0.72; size = o.size; glow = o.glow[i]!
        } else {
          river(i, clock, goal, 0)
          if (o) { const r = 1.5 + own * 0.35; goal[0] = Math.cos(clock * 0.8 + own * 40) * r; goal[1] = goal[1]! * 1.6; goal[2] = Math.sin(clock * 0.8 + own * 40) * r * 0.6; size *= 0.7 }
        }
        const step = calm ? 1 : dt
        for (let a = 0; a < 3; a++) { speed[n + a]! += ((goal[a]! - at[n + a]!) * k - speed[n + a]! * damp) * dt; at[n + a] = calm ? goal[a]! : at[n + a]! + speed[n + a]! * step }
        const fast = Math.min(1, Math.hypot(speed[n]!, speed[n + 1]!, speed[n + 2]!) * 0.4)
        look[n]! += (Math.max(fast, o && i < o.used ? 0 : 0.35 + 0.65 * Math.abs(Math.sin(clock * 0.13 + own * 20))) - look[n]!) * 0.1
        look[n + 1]! += (glow - look[n + 1]!) * 0.08
        look[n + 2]! += (size - look[n + 2]!) * 0.08
      }
      scene.draw(at, look, { width: el.width, height: el.height, energy, loud, turn: turn + tiltY, tilt: 0.2 + tiltX })
    }
    raf = requestAnimationFrame(frame)
    return () => { cancelAnimationFrame(raf); resize.disconnect(); window.removeEventListener('pointermove', point); scene.free() }
  }, [])
  return <div className={`voice-form ${className}`} aria-hidden>{plain ? <Plain listen={listen} /> : <canvas ref={canvas} />}</div>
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
  return <i ref={el} className="voice-plain" />
}

const VERTEX = `#version 300 es
in vec3 corner; in vec3 side; in vec3 place; in vec3 look; in float seed;
uniform mat3 view; uniform float aspect;
out vec3 normal; out vec3 eye; out vec2 face; out float tint; out float lamp;
vec3 around(vec3 v, vec3 k, float a) { return v * cos(a) + cross(k, v) * sin(a) + k * dot(k, v) * (1. - cos(a)); }
void main() {
  vec3 axis = normalize(vec3(sin(seed * 31.), cos(seed * 17.), sin(seed * 53.) + .01));
  float a = look.x * (2.5 + seed * 5.);
  vec3 p = view * (place + around(corner * look.z, axis, a));
  normal = view * around(side, axis, a);
  face = abs(side.x) > .5 ? corner.yz : abs(side.y) > .5 ? corner.xz : corner.xy;
  tint = seed; lamp = look.y;
  float z = 5.2 - p.z, f = 3.1;
  eye = normalize(vec3(-p.xy, z));
  gl_Position = vec4(p.x * f / max(aspect, 1.), p.y * f * min(aspect, 1.), (z - 2.) / 6. * z - z * .3, z);
}`
// brushed metal: a sky above, a floor below, a highlight, and worn bright edges
const PIXEL = `#version 300 es
precision highp float;
in vec3 normal; in vec3 eye; in vec2 face; in float tint; in float lamp; uniform float energy, loud; out vec4 color;
void main() {
  vec3 n = normalize(normal), sun = normalize(vec3(.45, .8, .6));
  float day = .5 + .5 * n.y, lit = max(0., dot(n, sun)), shine = pow(max(0., dot(reflect(-sun, n), eye)), 26.), rim = pow(1. - max(0., dot(n, eye)), 3.);
  float edge = smoothstep(.8, .97, max(abs(face.x), abs(face.y)));
  vec3 steel = mix(vec3(.33, .36, .42), vec3(.80, .83, .88), day) * (.82 + .3 * tint);
  vec3 blue = mix(vec3(.06, .19, .60), vec3(.28, .52, 1.), day) * (.8 + .4 * tint);
  vec3 base = mix(steel, blue, smoothstep(.05, .75, energy + (tint - .5) * .35));
  vec3 c = base * (.5 + .62 * lit) + shine * .75 + rim * .16 * mix(vec3(1.), vec3(.5, .7, 1.), energy) + edge * .1;
  c = mix(c, mix(vec3(.10, .62, .95), vec3(.35, .88, 1.), loud), lamp);
  color = vec4(c, 1.);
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
  const seeds = Float32Array.from({ length: COUNT }, (_, i) => (i * 0.61803398875) % 1)
  const attribute = (name: string, data: Float32Array | number, parts: number, stride = 0, start = 0, each = 0, buffer = gl.createBuffer()) => {
    const at = gl.getAttribLocation(program, name)
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
    if (typeof data === 'number') gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW)
    else gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW)
    gl.enableVertexAttribArray(at)
    gl.vertexAttribPointer(at, parts, gl.FLOAT, false, stride, start)
    gl.vertexAttribDivisor(at, each)
    return buffer
  }
  const cube = new Float32Array(corners), shared = attribute('corner', cube, 3, 24)
  attribute('side', cube, 3, 24, 12, 0, shared)
  const places = attribute('place', COUNT * 12, 3, 0, 0, 1), looks = attribute('look', COUNT * 12, 3, 0, 0, 1), fixed = attribute('seed', seeds, 1, 0, 0, 1)
  const [view, aspect, energy, loud] = ['view', 'aspect', 'energy', 'loud'].map((n) => gl.getUniformLocation(program, n))
  gl.enable(gl.DEPTH_TEST)
  gl.enable(gl.CULL_FACE)
  return {
    seeds,
    draw(at: Float32Array, look: Float32Array, o: { width: number; height: number; energy: number; loud: number; turn: number; tilt: number }) {
      gl.viewport(0, 0, o.width, o.height)
      gl.clearColor(0, 0, 0, 0)
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
      gl.bindBuffer(gl.ARRAY_BUFFER, places)
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, at)
      gl.bindBuffer(gl.ARRAY_BUFFER, looks)
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, look)
      const [cy, sy, cx, sx] = [Math.cos(o.turn), Math.sin(o.turn), Math.cos(o.tilt), Math.sin(o.tilt)]
      gl.uniformMatrix3fv(view!, false, [cy, sx * sy, -cx * sy, 0, cx, sx, sy, -sx * cy, cx * cy])
      gl.uniform1f(aspect!, o.width / o.height)
      gl.uniform1f(energy!, o.energy)
      gl.uniform1f(loud!, o.loud)
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, COUNT)
    },
    free() { for (const b of [shared, places, looks, fixed]) gl.deleteBuffer(b); gl.deleteProgram(program) },
  }
}
