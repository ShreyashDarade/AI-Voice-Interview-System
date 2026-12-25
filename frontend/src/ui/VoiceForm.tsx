import { useEffect, useRef, useState } from 'react'
import { layout, Loop, SLICES, TEXELS } from './alloyLoop'
import { run } from './steel'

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
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
    const stop = run(canvas.current!, { place: PLACE, uniforms: [], cubes: layout(), width: TEXELS, rows: SLICES }, (set) => {
      const loop = new Loop(calm)
      let turn = -0.35
      return (dt, clock, tilt) => {
        const v = ask.current()
        // It turns slowly. While somebody speaks it faces the reader, by the shortest way: the loop looks the same from behind.
        if (v.speaking) turn += (Math.round(turn / Math.PI) * Math.PI + Math.sin(clock * 0.4) * 0.3 - turn) * (1 - Math.exp(-dt * 2.2))
        else if (!calm) turn += dt * 0.1
        loop.step(dt, clock, v.speaking ? Math.min(1, v.level * 1.6) : 0, v.speaking, turn)
        set(loop.data)
        // the camera steps back when the swarm opens, and follows it a little to the side
        const o = loop.open
        return {
          clock: calm ? 0 : clock, turn: turn + tilt[1], tilt: 0.2 + tilt[0], tall: 1.08 + 0.4 * o, broad: 1.62 + 0.66 * o, shift: [-0.36 * o, 0.03],
          floor: [0.12 * o, -0.84 - 0.44 * o, 1.5 + 0.7 * o, 0.3 - 0.12 * o], wall: [1, 1, 1], values: {},
        }
      }
    })
    if (!stop) queueMicrotask(() => setPlain(true))
    return stop ?? undefined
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

const PLACE = `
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
  return made(at, X, Y, Z, size, free);
}`
