/** Objects made of blocks. Each is described by distance functions and filled with blocks on a grid, like a model kit. */
export const COUNT = 1500
export interface Blocks {
  /** Where each block belongs, and where it moves when the voice is at full loudness. */
  places: Float32Array; moves: Float32Array
  /** 1 for blocks that light up (eyes, dots). */
  glow: Float32Array
  size: number; used: number
}
type V = readonly [number, number, number]
type Part = { d: (x: number, y: number, z: number) => number; move?: (x: number, y: number, z: number) => V; glow?: boolean }

const box = (cx: number, cy: number, cz: number, w: number, h: number, t: number, round = 0) => (x: number, y: number, z: number) => {
  const a = Math.abs(x - cx) - w + round, b = Math.abs(y - cy) - h + round, c = Math.abs(z - cz) - t + round
  return Math.hypot(Math.max(a, 0), Math.max(b, 0), Math.max(c, 0)) + Math.min(Math.max(a, b, c), 0) - round
}
const ball = (cx: number, cy: number, cz: number, r: number) => (x: number, y: number, z: number) => Math.hypot(x - cx, y - cy, z - cz) - r
/** A cylinder along y (or x), which may narrow towards its lower end. */
const tube = (cx: number, cy: number, cz: number, r: number, half: number, low = r) => (x: number, y: number, z: number) => {
  const t = Math.min(1, Math.max(0, (y - cy + half) / (2 * half)))
  return Math.max(Math.hypot(x - cx, z - cz) - (low + (r - low) * t), Math.abs(y - cy) - half)
}
const disc = (cx: number, cy: number, cz: number, r: number, half: number) => (x: number, y: number, z: number) => Math.max(Math.hypot(y - cy, z - cz) - r, Math.abs(x - cx) - half)
const cut = (a: Part['d'], b: Part['d']): Part['d'] => (x, y, z) => Math.max(a(x, y, z), -b(x, y, z))
const still: V = [0, 0, 0]

function model(parts: Part[]): Blocks {
  const find = (h: number) => {
    const cells: { p: V; part: Part }[] = []
    for (let x = -1.35; x <= 1.35; x += h) for (let y = -1.35; y <= 1.35; y += h) for (let z = -1; z <= 1; z += h) {
      const part = parts.find((q) => q.d(x, y, z) < 0)
      // only the outside is seen: blocks deep inside are left out
      if (part && (part.glow || parts.every((q) => q.d(x, y, z) > -h * 1.15))) cells.push({ p: [x, y, z], part })
    }
    return cells
  }
  let low = 0.04, high = 0.25
  for (let i = 0; i < 14; i++) { const h = (low + high) / 2; if (find(h).length > COUNT * 0.94) low = h; else high = h }
  const cells = find(high)
  // blocks go to places in an order that has nothing to do with where they are, so that they cross on their way
  for (let i = cells.length - 1; i > 0; i--) { const j = (i * 7919) % (i + 1); [cells[i], cells[j]] = [cells[j]!, cells[i]!] }
  const out: Blocks = { places: new Float32Array(COUNT * 3), moves: new Float32Array(COUNT * 3), glow: new Float32Array(COUNT), size: high * 0.47, used: Math.min(COUNT, cells.length) }
  for (let i = 0; i < out.used; i++) { const { p, part } = cells[i]!; out.places.set(p, i * 3); out.moves.set(part.move?.(...p) ?? still, i * 3); out.glow[i] = part.glow ? 1 : 0 }
  return out
}
const outward = (cx: number, cy: number, cz: number, by: number) => (x: number, y: number, z: number): V => { const l = Math.hypot(x - cx, y - cy, z - cz) || 1; return [((x - cx) / l) * by, ((y - cy) / l) * by, ((z - cz) / l) * by] }

const eyes = [box(-0.27, 0.3, 0.52, 0.15, 0.075, 0.1), box(0.27, 0.3, 0.52, 0.15, 0.075, 0.1)] as const
const robot = () => model([
  { d: eyes[0], glow: true }, { d: eyes[1], glow: true },
  { d: cut(box(0, 0.26, 0, 0.62, 0.46, 0.5, 0.12), box(0, 0.3, 0.56, 0.5, 0.12, 0.1)) },
  { d: box(0, 0.86, -0.02, 0.09, 0.2, 0.34), move: () => [0, 0.08, 0] },
  { d: disc(-0.72, 0.24, 0, 0.24, 0.1), move: () => [-0.12, 0, 0] }, { d: disc(0.72, 0.24, 0, 0.24, 0.1), move: () => [0.12, 0, 0] },
  { d: box(0, 0.04, 0.56, 0.07, 0.12, 0.06) },
  { d: box(0, -0.44, 0.04, 0.46, 0.17, 0.44, 0.06), move: () => [0, -0.36, 0.05] },
  { d: tube(0, -0.86, -0.08, 0.24, 0.24) },
])
const microphone = () => model([
  { d: ball(0, 0.62, 0, 0.47), move: outward(0, 0.62, 0, 0.3) },
  { d: tube(0, 0.14, 0, 0.42, 0.06), glow: true },
  { d: tube(0, -0.5, 0, 0.33, 0.58, 0.17), move: () => [0, -0.06, 0] },
  { d: box(0.24, -0.16, 0.2, 0.05, 0.11, 0.08), glow: true },
])
const headphones = () => {
  const band: Part['d'] = (x, y, z) => (y < 0.02 ? 1 : Math.hypot(Math.hypot(x, (y - 0.02) * 0.94) - 0.84, z) - 0.115)
  return model([
    { d: band },
    { d: disc(-0.62, -0.28, 0, 0.3, 0.05), glow: true, move: () => [0.2, 0, 0] }, { d: disc(0.62, -0.28, 0, 0.3, 0.05), glow: true, move: () => [-0.2, 0, 0] },
    { d: disc(-0.84, -0.26, 0, 0.44, 0.15), move: outward(0, -0.26, 0, 0.26) }, { d: disc(0.84, -0.26, 0, 0.44, 0.15), move: outward(0, -0.26, 0, 0.26) },
  ])
}
const bubble = () => {
  const tail: Part['d'] = (x, y, z) => Math.max(-0.95 - y, y + 0.35, x + 0.75 - (y + 0.95) * 0.95, -0.72 - x, Math.abs(z) - 0.13)
  const dot = (x: number, up: number): Part => ({ d: box(x, 0.2, 0.24, 0.12, 0.12, 0.12), glow: true, move: () => [0, up, 0.14] })
  return model([dot(-0.45, 0.34), dot(0, -0.3), dot(0.45, 0.34), { d: box(0, 0.2, 0, 0.98, 0.6, 0.18, 0.12), move: outward(0, 0.2, 0, 0.12) }, { d: tail }])
}

let made: Blocks[] | undefined
/** Built once, on first use: it takes some milliseconds. */
export const objects = () => (made ??= [robot(), microphone(), headphones(), bubble()])

/** The resting state: a loose river of blocks that drifts along a figure of eight. */
export function river(i: number, t: number, out: Float32Array, n: number) {
  const own = (i * 0.61803398875) % 1, wide = (i * 0.7548776662) % 1, u = (i / COUNT + t * 0.012) * Math.PI * 2
  const x = Math.sin(u) * 1.16, y = Math.sin(u * 2) * 0.34, z = Math.cos(u) * 0.5
  const a = own * Math.PI * 2 + t * 0.25, r = 0.06 + 0.24 * Math.sqrt(wide)
  out[n] = x + Math.cos(a) * r * 0.6
  out[n + 1] = y + Math.sin(a) * r + 0.05 * Math.sin(t * 0.7 + own * 9)
  out[n + 2] = z + Math.sin(a * 1.4) * r
}
