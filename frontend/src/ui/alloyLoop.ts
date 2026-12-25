/**
 * The body of the voice form: a loose river of steel cubes that drifts along a figure of eight. The loop is cut into slices. What a slice does
 * (where it is, how far its cubes fly) is worked out here, a few hundred numbers a frame; what a single cube does, on the graphics card.
 */
export const SLICES = 160, TEXELS = 3
const CUBES = 1500, CRUMBS = 5200, SPLINTERS = 420          // crumbs and splinters hide between the cubes until a voice drives them out
export const BLOCKS = CUBES + CRUMBS + SPLINTERS

const WIDE = 1.16, TALL = 0.34, DEEP = 0.5, LOBE = 0.7      // the loop, and the middle of the side that opens
const HISTORY = 96, PACE = 1 / 60

/** For each block: place along the loop, angle and distance around its middle, what it is; then three random numbers. */
export function layout(): Float32Array {
  const all = Array.from({ length: BLOCKS }, (_, i) => {
    const kind = i < CUBES ? 0 : i < CUBES + CRUMBS ? 2 : 1
    const own = (i * 0.61803398875) % 1, wide = Math.sqrt((i * 0.7548776662) % 1), other = (i * 0.5698402910) % 1
    const along = kind ? (i * 0.4142135624) % 1 : i / CUBES
    return [along * SLICES, own, kind ? wide * 0.7 : wide, kind, own, wide, other, 0]
  })
  // mixed, so that drawing only the first half of them still gives a whole form
  for (let i = all.length - 1; i > 0; i--) { const j = (i * 7919) % (i + 1); [all[i], all[j]] = [all[j]!, all[i]!] }
  return new Float32Array(all.flat())
}

export class Loop {
  /** Per slice, three times four numbers: place; outward (2), quick and slow reach; direction. */
  readonly data = new Float32Array(SLICES * TEXELS * 4)
  /** 0 closed, 1 fully open. */
  open = 0
  /** Which side opens: 1 or -1. The two are alike, so it is always the one on the right of the picture. */
  private side = 1
  private heard = new Float32Array(HISTORY)
  private due = 0
  private level = 0
  private quick = new Float32Array(SLICES)
  private pace = new Float32Array(SLICES)
  private slow = new Float32Array(SLICES)
  private travel = 0

  constructor(private calm: boolean) {}

  step(dt: number, clock: number, level: number, speaking: boolean, turn: number) {
    if (this.open < 0.03) this.side = Math.cos(turn) < 0 ? -1 : 1
    this.level += (level - this.level) * (level > this.level ? 0.55 : 0.2)
    this.open += ((speaking ? 1 : 0) - this.open) * (1 - Math.exp(-dt * (speaking ? 7 : 2.6)))
    // what was said in the last second and a half, the newest first
    for (this.due += dt; this.due >= PACE; this.due -= PACE) { this.heard.copyWithin(1, 0); this.heard[0] = this.level }
    this.travel += this.calm ? 0 : dt * (0.012 + 0.02 * this.open)
    const d = this.data
    for (let i = 0; i < SLICES; i++) {
      // The cubes drift along the loop; the reach belongs to the place, not to the cube, so that the wave stands still while they pass.
      const t = (i / SLICES + this.travel) * Math.PI * 2, x = Math.sin(t) * WIDE, y = Math.sin(2 * t) * TALL, z = Math.cos(t) * DEEP, n = i * TEXELS * 4
      const right = x * this.side, rx = right - LOBE, r = Math.hypot(rx, y * 1.6) || 1
      const share = Math.min(1, Math.max(0, (right - 0.08) / 0.55)), side = share * share * (3 - 2 * share)
      // The newest sound is at the tip, and it runs back along both arms: the swarm is a recording, bent around the loop.
      const back = Math.abs(Math.atan2(y * 1.6, rx)) / Math.PI, place = Math.min(HISTORY - 2, back * 62), k = Math.floor(place)
      const sound = this.heard[k]! + (this.heard[k + 1]! - this.heard[k]!) * (place - k)
      // neighbouring bars differ, as they do in a real recording
      const grain = 0.62 + 0.38 * Math.sin(i * 2.399 + clock * 2.1) * Math.sin(i * 0.73 - clock * 1.3)
      const want = side * this.open * (0.10 + sound * 1.25 * grain)
      if (this.calm) { this.quick[i] = this.slow[i] = want * 0.6 } else {
        const push = (want - this.quick[i]!) * 190 - this.pace[i]! * 17
        this.pace[i] = this.pace[i]! + push * dt
        this.quick[i] = Math.max(0, this.quick[i]! + this.pace[i]! * dt)
        this.slow[i] = this.slow[i]! + (this.quick[i]! - this.slow[i]!) * (1 - Math.exp(-dt * 5.5))
      }
      d[n] = x; d[n + 1] = y; d[n + 2] = z
      d[n + 4] = (rx / r) * this.side; d[n + 5] = (y * 1.6) / r; d[n + 6] = this.quick[i]!; d[n + 7] = this.slow[i]!
      d[n + 8] = Math.cos(t) * WIDE; d[n + 9] = 2 * Math.cos(2 * t) * TALL; d[n + 10] = -Math.sin(t) * DEEP
    }
  }
}
