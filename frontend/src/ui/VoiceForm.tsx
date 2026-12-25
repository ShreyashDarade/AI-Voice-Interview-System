import { useEffect, useRef, useState } from 'react'
import { BLOCKS, layout, Loop, SLICES, TEXELS } from './alloyLoop'

export interface Voice { level: number; speaking: boolean }

/**
 * Programmable metal. At rest it is a loose river of steel cubes that drifts and tumbles along an infinity loop. When a person speaks, one side
 * of the loop comes apart: its cubes shoot outward with a swarm of small ones, as far as the voice is loud, so that the swarm draws the sound
 * like a recording does. In silence the cubes go home.
 *
 * Plain steel in the light of a white workshop: reflections, bevels and shadows, no glow. `listen` is asked for the voice on every frame.
 */
export function VoiceForm({ listen, className = '' }: { listen: () => Voice; className?: string }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const ask = useRef(listen)
  const [plain, setPlain] = useState(false)
  useEffect(() => { ask.current = listen })
  useEffect(() => {
    const el = canvas.current!
    const gl = el.getContext('webgl2', { alpha: true, antialias: true, premultipliedAlpha: true, powerPreference: 'high-performance' })
    const scene = gl && build(gl)
    if (!gl || !scene) { queueMicrotask(() => setPlain(true)); return }
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
    const loop = new Loop(calm)
    let raf = 0, last = 0, clock = 0, tiltX = 0, tiltY = 0, wantX = 0, wantY = 0, sharp = 2, turn = -0.35, shown = BLOCKS, slow = 0, seen = 0
    const resize = () => {
      const d = Math.min(sharp, devicePixelRatio), w = Math.max(1, Math.round(el.clientWidth * d)), h = Math.max(1, Math.round(el.clientHeight * d))
      if (el.width !== w || el.height !== h) { el.width = w; el.height = h }
    }
    const watch = new ResizeObserver(resize)
    watch.observe(el)
    const point = (e: PointerEvent) => { wantY = (e.clientX / innerWidth - 0.5) * 0.5; wantX = (e.clientY / innerHeight - 0.5) * 0.25 }
    if (!calm) window.addEventListener('pointermove', point, { passive: true })

    const frame = (t: number) => {
      raf = requestAnimationFrame(frame)
      if (gl.isContextLost()) return
      const took = t - last, dt = Math.min(0.04, took / 1000 || 0.016)
      last = t
      clock += dt
      // the interview needs the computer more than the picture does: too slow for a second, and it gets simpler
      if (took < 250 && (seen++, slow += Number(took > 24), seen === 60)) {
        if (slow > 30) { if (sharp > 1) { sharp = sharp > 1.5 ? 1.5 : 1; resize() } else shown = Math.max(BLOCKS >> 2, shown >> 1) }
        seen = slow = 0
      }
      const v = ask.current()
      // It turns slowly. While somebody speaks it faces the reader, by the shortest way: the loop looks the same from behind.
      if (v.speaking) turn += (Math.round(turn / Math.PI) * Math.PI + Math.sin(clock * 0.4) * 0.3 - turn) * (1 - Math.exp(-dt * 2.2))
      else if (!calm) turn += dt * 0.1
      loop.step(dt, clock, v.speaking ? Math.min(1, v.level * 1.6) : 0, v.speaking, turn)
      tiltX += (wantX - tiltX) * 0.05
      tiltY += (wantY - tiltY) * 0.05
      scene.draw(loop.data, {
        width: el.width, height: el.height, clock: calm ? 0 : clock, open: loop.open, blocks: shown, shadows: shown > BLOCKS >> 1,
        turn: turn + tiltY, tilt: 0.2 + tiltX,
      })
    }
    raf = requestAnimationFrame(frame)
    return () => { cancelAnimationFrame(raf); watch.disconnect(); window.removeEventListener('pointermove', point); scene.free() }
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

/** Where one corner of one block is. Used twice: for the picture, and for the shadows. */
const PLACE = `
in vec3 corner, side; in vec4 cell, own;
uniform highp sampler2D slices; uniform float clock;
struct Point { vec3 at, normal, across, along; float free; };
vec3 around(vec3 v, vec3 k, float a) { float c = cos(a); return v * c + cross(k, v) * sin(a) + k * dot(k, v) * (1. - c); }
Point place() {
  int i = int(cell.x), j = (i + 1) % textureSize(slices, 0).y;
  float f = fract(cell.x);
  vec3 p = mix(texelFetch(slices, ivec2(0, i), 0).xyz, texelFetch(slices, ivec2(0, j), 0).xyz, f);
  vec4 r = mix(texelFetch(slices, ivec2(1, i), 0), texelFetch(slices, ivec2(1, j), 0), f);
  bool sliver = abs(cell.w - 1.) < .5, crumb = cell.w > 1.5;
  float reach = mix(r.w, r.z, own.x) * pow(own.z, crumb ? .55 : 1.) * (crumb ? 1.2 : .92);    // its place in the wave; heavy cubes are slower
  float free = smoothstep(.02, .4, reach);
  // the river: every cube circles around the middle of the loop, at its own distance
  float a = own.x * 6.2832 + clock * .25, wide = .06 + .24 * cell.z;
  vec3 body = vec3(cos(a) * wide * .6, sin(a) * wide + .05 * sin(clock * .7 + own.x * 9.), sin(a * 1.4) * wide);
  float fan = (own.y - .5) * 1.5;
  vec3 out_ = normalize(vec3(r.xy + vec2(.0001, 0.), 0.) * cos(fan) + vec3(0., 0., 1.) * sin(fan));
  vec3 at = p + body * mix(1., .8, free) + out_ * reach;
  // air: slow eddies that carry neighbours along together
  vec3 q = at * 2.3 + vec3(0., clock * .55, own.x * .7);
  at += vec3(sin(q.y * 1.7 + q.z), sin(q.z * 1.3 + q.x * 1.1), sin(q.x * 1.9 + q.y)) * .085 * reach;
  vec3 axis = normalize(vec3(sin(own.x * 31.), cos(own.x * 17.), sin(own.x * 53.) + .01));
  float spin = (.35 + .65 * abs(sin(clock * .13 + own.x * 20.))) * (2.5 + own.x * 5.) + free * reach * (1.5 + own.z * 5.);
  vec3 X = around(vec3(1., 0., 0.), axis, spin), Y = around(vec3(0., 1., 0.), axis, spin), Z = around(vec3(0., 0., 1.), axis, spin);
  vec3 size = vec3(crumb ? .009 + .015 * own.z * own.z : (.026 + .034 * own.x) * mix(1., .30 + .28 * own.z, free));
  if (sliver) {                                                              // splinters: hidden in the body, drawn out by the movement
    Z = out_; X = normalize(cross(Z, axis)); Y = cross(Z, X);
    size = vec3(.0022, .0022, .004 + free * (.05 + .09 * own.y));
  }
  vec3 c = corner * size;
  Point o;
  o.at = at + X * c.x + Y * c.y + Z * c.z;
  o.normal = X * side.x + Y * side.y + Z * side.z;
  vec3 s = abs(side.x) > .5 ? vec3(0., 1., 0.) : abs(side.y) > .5 ? vec3(0., 0., 1.) : vec3(1., 0., 0.);
  vec3 w = cross(side, s);
  o.across = X * s.x + Y * s.y + Z * s.z;
  o.along = X * w.x + Y * w.y + Z * w.z;
  o.free = free;
  return o;
}`

const VERTEX = `#version 300 es
precision highp float;
${PLACE}
uniform mat3 view; uniform mat4 sun; uniform vec4 lens;
out vec3 at, normal, across, along; out vec4 lit; out vec2 face; flat out vec4 kind; out float loose;
void main() {
  Point p = place();
  vec3 s = abs(side.x) > .5 ? vec3(0., 1., 0.) : abs(side.y) > .5 ? vec3(0., 0., 1.) : vec3(1., 0., 0.);
  face = vec2(dot(corner, s), dot(corner, cross(side, s)));
  vec3 v = view * p.at;
  normal = view * p.normal; across = view * p.across; along = view * p.along;
  lit = sun * vec4(p.at + p.normal * .012, 1.);
  at = v; kind = vec4(own.xyz, cell.z); loose = p.free;
  float z = 5.2 - v.z;
  gl_Position = vec4((v.x + lens.z) * lens.x, (v.y + lens.w) * lens.y, (z - 2.) / 8. * 2. * z - z, z);
}`

/**
 * Steel. Metal has no colour of its own light: everything on it is a reflection, so the room it stands in is most of the work. This one is a
 * dim workshop: long lamps in the ceiling, dark walls with a band of black windows, a floor that throws some light back.
 */
const PIXEL = `#version 300 es
precision highp float; precision highp sampler2DShadow;
in vec3 at, normal, across, along; in vec4 lit; in vec2 face; flat in vec4 kind; in float loose;
uniform sampler2DShadow shade; uniform vec3 lamp; uniform float shadows;
out vec4 color;
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f); return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + 1.), f.x), f.y); }
float panel(vec2 p, vec2 c, vec2 h, float soft) { vec2 d = abs(p - c) - h; return (1. - smoothstep(-soft, soft, d.x)) * (1. - smoothstep(-soft, soft, d.y)); }
vec3 room(vec3 d, float rough) {
  float soft = .035 + rough * 1.0;
  vec3 c = mix(vec3(.20, .22, .26), vec3(.47, .51, .58), smoothstep(-.35, .8, d.y));
  float turn = atan(d.x, d.z);
  float window = smoothstep(.34 + soft * .5, .10, abs(d.y - .04)) * smoothstep(-.35 - soft, .25 + soft, sin(turn * 3. + .6));
  c = mix(c, vec3(.010, .012, .017), window * .95);
  // a tall soft box at each side of the camera: the long clean highlights of a product photograph
  float box = smoothstep(.30 + soft, .10, abs(abs(turn) - 1.25)) * smoothstep(-.55 - soft, -.30 + soft, d.y) * smoothstep(.85 + soft, .55, d.y);
  c += vec3(1.35, 1.40, 1.48) * box;
  float under = smoothstep(-.10 + soft * .2, -.42 - soft * .3, d.y);
  c = mix(c, mix(vec3(.46, .49, .55), vec3(.10, .11, .135), smoothstep(-.55, .45 + soft * .4, d.x * .9 + d.z * .3 + d.y * .3)), under);
  if (d.y > .08) {
    vec2 p = d.xz / d.y;
    float lamps = panel(p, vec2(-1.15, -.2), vec2(.36, 1.9), soft) + panel(p, vec2(.75, .1), vec2(.30, 1.7), soft) + .7 * panel(p, vec2(2.6, .4), vec2(.4, 2.2), soft);
    c += vec3(3.5, 3.75, 4.2) * lamps * smoothstep(.08, .3, d.y);
  }
  return c;
}
vec3 film(vec3 x) { return clamp((x * (2.51 * x + .03)) / (x * (2.43 * x + .59) + .14), 0., 1.); }
void main() {
  vec3 N = normalize(normal), U = normalize(across), W = normalize(along), V = normalize(vec3(-at.xy, 5.2 - at.z));
  // edges are rounded, as on every machined part; that thin line is what catches the light
  vec2 a = abs(face), bend = smoothstep(vec2(.84), vec2(1.), a) * sign(face);
  // fine lines from the tool, another direction on every block
  vec2 g = kind.x > .5 ? face : face.yx;
  float line = noise(vec2(g.x * 2.2 + kind.y * 90., g.y * 46. + kind.z * 50.)), smudge = noise(face * 2.4 + kind.xy * 37.);
  vec3 n = normalize(N + U * bend.x * .85 + W * bend.y * .85 + (kind.x > .5 ? W : U) * (line - .5) * .07 + (U * (kind.y - .5) + W * (kind.z - .5)) * .19);
  float scratch = smoothstep(.93, .99, noise(vec2(g.x * 1.3 + g.y * 3. + kind.z * 70., g.y * 34. - g.x * 9. + kind.x * 60.)));
  float rough = clamp(.10 + .22 * kind.z * kind.z + .16 * smudge + .06 * line + .22 * scratch, .07, .6);
  bool dark = kind.y > .80;                                                    // some parts are another alloy
  vec3 metal = dark ? vec3(.30, .33, .39) : mix(vec3(.54, .585, .665), vec3(.78, .82, .90), kind.x);
  float nv = max(dot(n, V), .02);
  vec3 F = metal + (1. - metal) * pow(1. - nv, 5.) * (1. - rough);
  // shadows of the other blocks
  float sun = 1.;
  if (shadows > .5) {
    vec3 s = lit.xyz * .5 + .5;
    float sum = 0.;
    float r = hash(gl_FragCoord.xy) * 6.283;
    for (int i = 0; i < 6; i++) { float k = r + float(i) * 2.4, d = sqrt((float(i) + .5) / 6.) * .0036; sum += texture(shade, vec3(s.xy + vec2(cos(k), sin(k)) * d, s.z - .0016)); }
    sun = sum / 6.;
  }
  // how much of the room a block sees: little inside the body, all of it out in the air
  float open = mix(1., mix(.36, 1., smoothstep(.15, .85, kind.w)), 1. - loose) * mix(.5, 1., sun);
  // the room is not endlessly far away: two blocks side by side do not mirror the same spot of it
  vec3 c = room(normalize(reflect(-V, n) + at * vec3(.62, .55, .3)), rough) * F * open;
  c += room(n, 1.) * metal * .20 * open;
  vec3 H = normalize(lamp + V);
  float nl = max(dot(n, lamp), 0.), nh = max(dot(n, H), 0.), m = rough * rough, q = nh * nh * (m * m - 1.) + 1.;
  float D = m * m / (3.14159 * q * q), G = .25 / mix(nl * nv * 2. + .001, nl + nv, rough);
  c += min(D * G, 14.) * nl * sun * F * vec3(2.5, 2.45, 2.35);
  c *= mix(1., .74, smoothstep(.3, -1.1, at.y));                              // the room gets darker towards its floor
  color = vec4(pow(film(c * .92), vec3(1. / 2.2)), 1.);
}`

const DEPTH = `#version 300 es
precision highp float;
${PLACE}
uniform mat4 sun;
void main() { gl_Position = sun * vec4(place().at, 1.); }`
const NOTHING = `#version 300 es
precision highp float; void main() {}`

// the soft shadow on the table below it
const FLOOR = `#version 300 es
in vec2 p; out vec2 q; uniform vec4 lens; uniform vec4 spot;
void main() { q = p; gl_Position = vec4((p.x * spot.z + spot.x + lens.z) * lens.x / 5.2, (p.y * spot.w + spot.y + lens.w) * lens.y / 5.2, .999, 1.); }`
const FLOOR_PIXEL = `#version 300 es
precision highp float; in vec2 q; out vec4 color; uniform float dark;
void main() { float d = dot(q, q); float a = dark * exp(-d * 3.6) * (1. - smoothstep(.7, 1., d)); color = vec4(vec3(.05, .06, .09) * a, a); }`

const LAMP = [-0.46, 0.78, 0.42] as const
const SHADOW = 1024

function build(gl: WebGL2RenderingContext) {
  const link = (vertex: string, pixel: string) => {
    const program = gl.createProgram()
    for (const [kind, text] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, pixel]] as const) {
      const s = gl.createShader(kind)!
      gl.shaderSource(s, text)
      gl.compileShader(s)
      gl.attachShader(program, s)
      gl.deleteShader(s)
    }
    for (const [i, name] of ['corner', 'side', 'cell', 'own', 'p'].entries()) gl.bindAttribLocation(program, name === 'p' ? 0 : i, name)
    gl.linkProgram(program)
    return gl.getProgramParameter(program, gl.LINK_STATUS) ? program : null
  }
  const steel = link(VERTEX, PIXEL), depth = link(DEPTH, NOTHING), floor = link(FLOOR, FLOOR_PIXEL)
  if (!steel || !depth || !floor) return null
  const at = (p: WebGLProgram, name: string) => gl.getUniformLocation(p, name)

  // one cube: corner and side of each of its 36 points
  const cube: number[] = []
  for (const axis of [0, 1, 2]) for (const s of [-1, 1]) {
    const n = [0, 0, 0]; n[axis] = s
    const u = (axis + 1) % 3, w = (axis + 2) % 3
    for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, -1], [1, 1], [-1, 1]] as const) { const p = [0, 0, 0]; p[axis] = s; p[u] = a * s; p[w] = b; cube.push(...p, ...n) }
  }
  const buffer = (data: Float32Array) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW); return b }
  const attribute = (i: number, size: number, stride: number, start: number, each: number) => { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, size, gl.FLOAT, false, stride, start); gl.vertexAttribDivisor(i, each) }
  const blocks = gl.createVertexArray()
  gl.bindVertexArray(blocks)
  const shape = buffer(new Float32Array(cube)); attribute(0, 3, 24, 0, 0); attribute(1, 3, 24, 12, 0)
  const cells = buffer(layout()); attribute(2, 4, 32, 0, 1); attribute(3, 4, 32, 16, 1)
  const table = gl.createVertexArray()
  gl.bindVertexArray(table)
  const square = buffer(new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1])); attribute(0, 2, 8, 0, 0)
  gl.bindVertexArray(null)

  const slices = gl.createTexture()
  gl.bindTexture(gl.TEXTURE_2D, slices)
  gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA32F, TEXELS, SLICES)
  for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST)
  const shade = gl.createTexture()
  gl.bindTexture(gl.TEXTURE_2D, shade)
  gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, SHADOW, SHADOW)
  for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.LINEAR)
  for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE)
  const target = gl.createFramebuffer()
  gl.bindFramebuffer(gl.FRAMEBUFFER, target)
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, shade, 0)
  gl.drawBuffers([gl.NONE])
  gl.bindFramebuffer(gl.FRAMEBUFFER, null)

  // the lamp sees the scene without perspective
  const length = Math.hypot(...LAMP), f = LAMP.map((v) => v / length) as [number, number, number]
  const r0 = Math.hypot(f[2], f[0]), right = [f[2] / r0, 0, -f[0] / r0], up = [f[1] * right[2]!, f[2] * right[0]! - f[0] * right[2]!, -f[1] * right[0]!]
  const wide = 2.7, deep = 3.4
  const sun = new Float32Array([right[0]! / wide, up[0]! / wide, -f[0] / deep, 0, right[1]! / wide, up[1]! / wide, -f[1] / deep, 0, right[2]! / wide, up[2]! / wide, -f[2] / deep, 0, 0, 0, 0, 1])
  const S = { slices: at(steel, 'slices'), clock: at(steel, 'clock'), view: at(steel, 'view'), sun: at(steel, 'sun'), lens: at(steel, 'lens'), shade: at(steel, 'shade'), lamp: at(steel, 'lamp'), shadows: at(steel, 'shadows') }
  const D = { slices: at(depth, 'slices'), clock: at(depth, 'clock'), sun: at(depth, 'sun') }
  const T = { lens: at(floor, 'lens'), spot: at(floor, 'spot'), dark: at(floor, 'dark') }
  gl.enable(gl.DEPTH_TEST)
  gl.enable(gl.CULL_FACE)
  gl.clearColor(0, 0, 0, 0)

  return {
    draw(data: Float32Array, o: { width: number; height: number; clock: number; open: number; blocks: number; shadows: boolean; turn: number; tilt: number }) {
      gl.activeTexture(gl.TEXTURE0)
      gl.bindTexture(gl.TEXTURE_2D, slices)
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, TEXELS, SLICES, gl.RGBA, gl.FLOAT, data)
      gl.bindVertexArray(blocks)
      if (o.shadows) {
        gl.bindFramebuffer(gl.FRAMEBUFFER, target)
        gl.viewport(0, 0, SHADOW, SHADOW)
        gl.clear(gl.DEPTH_BUFFER_BIT)
        gl.useProgram(depth)
        gl.uniform1i(D.slices, 0); gl.uniform1f(D.clock, o.clock); gl.uniformMatrix4fv(D.sun, false, sun)
        gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, o.blocks)
        gl.bindFramebuffer(gl.FRAMEBUFFER, null)
      }
      gl.viewport(0, 0, o.width, o.height)
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
      // the camera steps back when the swarm opens, and follows it a little to the side
      const tall = 1.08 + 0.4 * o.open, broad = 1.62 + 0.66 * o.open, aspect = o.width / o.height
      const zoom = Math.min(1 / tall, aspect / broad) * 5.2, lens = [zoom / aspect, zoom, -0.36 * o.open, 0.03] as const

      gl.useProgram(floor)
      gl.bindVertexArray(table)
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false)
      gl.uniform4f(T.lens, ...lens); gl.uniform4f(T.spot, 0.12 * o.open, -0.84 - 0.44 * o.open, 1.5 + 0.7 * o.open, 0.13); gl.uniform1f(T.dark, 0.3 - 0.12 * o.open)
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
      gl.disable(gl.BLEND); gl.depthMask(true)

      const [cy, sy, cx, sx] = [Math.cos(o.turn), Math.sin(o.turn), Math.cos(o.tilt), Math.sin(o.tilt)]
      const view = [cy, sx * sy, -cx * sy, 0, cx, sx, sy, -sx * cy, cx * cy] as const
      gl.useProgram(steel)
      gl.bindVertexArray(blocks)
      gl.activeTexture(gl.TEXTURE1)
      gl.bindTexture(gl.TEXTURE_2D, shade)
      gl.uniform1i(S.slices, 0); gl.uniform1i(S.shade, 1); gl.uniform1f(S.clock, o.clock); gl.uniform1f(S.shadows, Number(o.shadows))
      gl.uniformMatrix3fv(S.view, false, view); gl.uniformMatrix4fv(S.sun, false, sun); gl.uniform4f(S.lens, ...lens)
      gl.uniform3f(S.lamp, view[0] * f[0] + view[3] * f[1] + view[6] * f[2], view[1] * f[0] + view[4] * f[1] + view[7] * f[2], view[2] * f[0] + view[5] * f[1] + view[8] * f[2])
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, o.blocks)
      gl.bindVertexArray(null)
    },
    free() {
      for (const b of [shape, cells, square]) gl.deleteBuffer(b)
      for (const a of [blocks, table]) gl.deleteVertexArray(a)
      for (const x of [slices, shade]) gl.deleteTexture(x)
      gl.deleteFramebuffer(target)
      for (const p of [steel, depth, floor]) gl.deleteProgram(p)
    },
  }
}
