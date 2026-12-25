/** The shapes the cubes build. Every shape gives each of the 729 cubes one place, so any shape can turn into any other. */
export const SIDE = 9
export const COUNT = SIDE ** 3
export type Shape = { places: Float32Array; size: number }

const make = (size: number, at: (i: number) => [number, number, number]): Shape => {
  const places = new Float32Array(COUNT * 3)
  for (let i = 0; i < COUNT; i++) places.set(at(i), i * 3)
  return { places, size }
}
const GOLDEN = Math.PI * (3 - Math.sqrt(5))
const onSphere = (i: number, n: number): [number, number, number] => {
  const y = 1 - (2 * (i + 0.5)) / n, r = Math.sqrt(1 - y * y)
  return [Math.cos(i * GOLDEN) * r, y, Math.sin(i * GOLDEN) * r]
}

const block = make(0.088, (i) => [((i % 9) - 4) * 0.2, ((Math.floor(i / 9) % 9) - 4) * 0.2, (Math.floor(i / 81) - 4) * 0.2])
const sphere = make(0.062, (i) => {
  const outer = i < 480, [x, y, z] = outer ? onSphere(i, 480) : onSphere(i - 480, COUNT - 480), r = outer ? 1.12 : 0.66
  return [x * r, y * r, z * r]
})
const ring = make(0.066, (i) => {
  const a = (i / COUNT) * Math.PI * 2 * 27, b = (i / COUNT) * Math.PI * 2, r = 0.92 + 0.32 * Math.cos(a)
  return [Math.cos(b) * r, 0.32 * Math.sin(a), Math.sin(b) * r]
})
const helix = make(0.066, (i) => {
  const strand = i % 2, t = Math.floor(i / 2) / (COUNT / 2), a = t * Math.PI * 5 + strand * Math.PI, k = (i * GOLDEN) % (Math.PI * 2), w = 0.13 * Math.sqrt(((i * 7919) % 100) / 100)
  return [Math.cos(a) * 0.66 + Math.cos(k) * w, (t - 0.5) * 2.5, Math.sin(a) * 0.66 + Math.sin(k) * w]
})
const gem = make(0.064, (i) => {
  const [x, y, z] = onSphere(i, COUNT), r = 1.42 / (Math.abs(x) + Math.abs(y) + Math.abs(z))
  return [x * r, y * r, z * r]
})
const arch = make(0.07, (i) => {
  // a gate of three beams, five by nine cubes thick
  const layer = Math.floor(i / 27), t = layer / 26, dx = (Math.floor(i / 9) % 3) - 1, dz = (i % 9) - 4, a = Math.PI * (1.12 - 1.24 * t), r = 0.98 + dx * 0.17
  return [Math.cos(a) * r, Math.sin(a) * r * 1.05 - 0.38, dz * 0.15]
})

export const REST = block
export const FORMS = [sphere, helix, ring, gem, arch]
