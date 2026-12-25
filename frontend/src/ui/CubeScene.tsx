import { useEffect, useRef } from 'react'
import { CUBES, type CubeShape } from './cubeShapes'
import { run } from './steel'

/** The cubes are on their way from one shape to another. `gone` 0-1 says how far, `turn` how the whole is turned. */
export interface Moment { from: number; to: number; gone: number; turn: number; spread?: number }

/**
 * Steel cubes that rebuild themselves into one shape after another. Where they are depends only on the moment they are asked for, so scrolling
 * can play the scene forwards and backwards like a film. `moment` is asked before every picture.
 */
export function CubeScene({ shapes, moment, still = false }: { shapes: CubeShape[]; moment: (dt: number) => Moment; still?: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null), ask = useRef(moment)
  useEffect(() => { ask.current = moment })
  useEffect(() => {
    const cubes = new Float32Array(CUBES * 8), table = new Float32Array(CUBES * shapes.length * 4)
    for (let i = 0; i < CUBES; i++) {
      cubes.set([i, 0, 1, 0, (i * 0.61803398875) % 1, (i * 0.7548776662) % 1, (i * 0.569840291) % 1, 0], i * 8)
      shapes.forEach((s, k) => table.set(s.subarray(i * 4, i * 4 + 4), (i * shapes.length + k) * 4))
    }
    return run(canvas.current!, { place: PLACE, uniforms: ['shapeA', 'shapeB', 'gone'], cubes, width: shapes.length, rows: CUBES }, (set) => {
      set(table)
      return (dt, clock, tilt, aspect) => {
        const m = ask.current(dt), beside = aspect > 1.15, tall = beside ? 1.32 : Math.max(1.6, 1.3 / aspect)
        return {
          clock: still ? 0 : clock, turn: m.turn + tilt[1] + (still ? 0 : Math.sin(clock * 0.35) * 0.1), tilt: 0.12 + tilt[0], tall, broad: 0.1,
          // beside the text where there is room, above it where there is not
          shift: beside ? [tall * aspect * 0.42, 0.04] : [0, tall * 0.42],
          floor: [0, -1.22, 1.5, 0.34], wall: [0.62, 0.86, 1.5], values: { shapeA: m.from, shapeB: m.to, gone: m.gone },
        }
      }
    }) ?? undefined
  }, [shapes, still])
  return <canvas ref={canvas} className="cube-scene" aria-hidden />
}

const PLACE = `
uniform float shapeA, shapeB, gone;
Point place() {
  int i = int(cell.x + .5);
  vec4 A = texelFetch(slices, ivec2(int(shapeA + .5), i), 0), B = texelFetch(slices, ivec2(int(shapeB + .5), i), 0);
  // they do not all leave at once: a wave runs through them
  float s = smoothstep(0., 1., clamp(gone * 1.9 - own.y * .55 - .35 * smoothstep(-1.2, 1.2, mix(A.x, B.x, .5)), 0., 1.));
  float air = sin(3.14159 * s), loose = max(mix(step(A.w, 0.), step(B.w, 0.), s), 0.);
  vec3 at = mix(A.xyz, B.xyz, s);
  at += vec3(sin(own.x * 40.), cos(own.x * 57.), sin(own.z * 63.) + .35) * (.25 + .75 * own.z) * .62 * air;
  at += vec3(sin(clock * .5 + own.x * 30.), cos(clock * .43 + own.y * 30.), sin(clock * .37 + own.z * 30.)) * .035 * max(loose, air);
  vec3 axis = normalize(vec3(sin(own.x * 31.), cos(own.x * 17.), sin(own.x * 53.) + .01));
  float spin = loose * (2. + own.x * 5. + clock * (own.z - .5) * .5) + air * (2. + own.z * 5.) + (own.y - .5) * .07;
  vec3 X = around(vec3(1., 0., 0.), axis, spin), Y = around(vec3(0., 1., 0.), axis, spin), Z = around(vec3(0., 0., 1.), axis, spin);
  return made(at, X, Y, Z, vec3(mix(abs(A.w), abs(B.w), s)), max(air, loose));
}`
