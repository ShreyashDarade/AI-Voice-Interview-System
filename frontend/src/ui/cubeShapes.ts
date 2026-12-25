/** What the cubes of a scene can build. A shape says for each of them where it goes and how big it is; below zero means loose, so that it tumbles. */
export const CUBES = 4000
export type CubeShape = Float32Array                       // x, y, z, size for each cube
type Cell = [x: number, y: number, z: number, size: number]

const part = (i: number, k: number) => (i * k) % 1
/** Cubes that find no place in a shape hide inside others; a few float around it, fewer on the left, where the text is. */
function fill(cells: Cell[], dust = 0.05): CubeShape {
  const out = new Float32Array(CUBES * 4), n = cells.length
  // every cube keeps its place among all, but neighbours in one shape are not neighbours in the next
  for (let i = 0; i < CUBES; i++) {
    const at = (i * 1597) % CUBES
    if (at < n) out.set(cells[at]!, i * 4)
    else if (at >= CUBES * (1 - dust)) { const a = part(i, 0.618034) * 6.283, r = 1.05 + part(i, 0.754878) * 0.8, x = Math.cos(a) * r; out.set([x < 0 ? x * 0.55 : x, Math.sin(a) * r * 0.8, part(i, 0.56984) * 1.4 - 0.9, -(0.006 + 0.014 * part(i, 0.4142))], i * 4) }
    else { const c = cells[(at * 31) % n]!; out.set([c[0], c[1], c[2], c[3] * 0.5], i * 4) }
  }
  return out
}

export function cloud(): CubeShape {
  return fill(Array.from({ length: CUBES }, (_, i): Cell => [part(i, 0.618034) * 5 - 2.5, part(i, 0.754878) * 3 - 1.5, part(i, 0.56984) * 2.6 - 1.6, -(0.012 + 0.04 * part(i, 0.4142) ** 2)]), 0)
}

/** The same loose loop as in the interview room. */
export function loop(): CubeShape {
  return fill(Array.from({ length: CUBES }, (_, i): Cell => {
    const own = part(i, 0.618034), u = (i / CUBES) * Math.PI * 2, a = own * Math.PI * 2, r = 0.05 + 0.2 * Math.sqrt(part(i, 0.754878))
    return [Math.sin(u) * 0.86 + Math.cos(a) * r * 0.6, Math.sin(2 * u) * 0.29 + Math.sin(a) * r, Math.cos(u) * 0.42 + Math.sin(a * 1.4) * r, -(0.014 + 0.026 * own)]
  }), 0.02)
}

/** A recording: one bar for each loudness (0-1). */
export function wave(bars: number[]): CubeShape {
  const wide = 2.15, step = 0.029, build = (depth: number) => bars.flatMap((loud, b) => {
    const cells: Cell[] = [], tall = Math.round((loud * 0.86) / step), middle = ((b + 0.5) / bars.length - 0.5) * wide
    for (let y = -tall; y <= tall; y++) for (const x of [-0.5, 0.5]) for (let z = 0; z < depth; z++) cells.push([middle + x * step, y * step, (z - (depth - 1) / 2) * step, step * 0.48])
    return cells
  })
  const deep = build(3)
  return fill(deep.length < CUBES * 0.95 ? deep : build(2))
}

/** Lines of writing, the answers set in from the questions. */
export function page(lines: { text: string; indent: boolean }[]): CubeShape {
  const step = 0.046, columns = 44, rows = 44, cells: Cell[] = []
  const put = (c: number, r: number) => { for (let z = 0; z < 3; z++) cells.push([(c - columns / 2 + 0.5) * step, (rows / 2 - r - 0.5) * step, (z - 1) * step, step * 0.48]) }
  let row = 0
  for (const { text, indent } of lines) {
    const start = indent ? 7 : 0
    let c = start
    for (const word of text.split(' ')) {
      const letters = Math.max(1, Math.round(word.length * 0.8))
      if (c > start && c + letters > columns) { c = start; row += 3 }
      if (row >= rows) return fill(cells)
      for (let k = 0; k < letters && c + k < columns; k++) put(c + k, row)
      c += letters + 1
    }
    row += 4
  }
  return fill(cells)
}

/** Anything that can be drawn: the drawing is cut into cubes, a few layers deep. It is drawn on a square from -1 to 1, y downwards. */
export function drawing(paint: (c: CanvasRenderingContext2D) => void, size = 1, layers = 3): CubeShape {
  const pixels = 600, canvas = document.createElement('canvas')
  canvas.width = canvas.height = pixels
  const c = canvas.getContext('2d', { willReadFrequently: true })!
  c.translate(pixels / 2, pixels / 2)
  c.scale(pixels / 2, pixels / 2)
  c.lineCap = c.lineJoin = 'round'
  paint(c)
  const data = c.getImageData(0, 0, pixels, pixels).data
  const cut = (step: number) => {
    const cells: Cell[] = [], n = Math.floor(1 / step)
    for (let x = -n; x <= n; x++) for (let y = -n; y <= n; y++) {
      const px = Math.min(pixels - 1, Math.round(((x * step + 1) / 2) * pixels)), py = Math.min(pixels - 1, Math.round(((1 - y * step) / 2) * pixels))
      if (data[(py * pixels + px) * 4 + 3]! > 127) for (let z = 0; z < layers; z++) cells.push([x * step * size, y * step * size, (z - (layers - 1) / 2) * step * size, step * size * 0.48])
    }
    return cells
  }
  let fine = 0.012, rough = 0.12
  for (let i = 0; i < 12; i++) { const m = (fine + rough) / 2; if (cut(m).length > CUBES * 0.94) fine = m; else rough = m }
  return fill(cut(rough))
}

export const eye = () => drawing((c) => {
  c.lineWidth = 0.15
  c.beginPath(); c.moveTo(-0.92, 0); c.quadraticCurveTo(0, -1.02, 0.92, 0); c.quadraticCurveTo(0, 1.02, -0.92, 0); c.stroke()
  c.beginPath(); c.arc(0, 0, 0.3, 0, 7); c.lineWidth = 0.12; c.stroke()
  c.beginPath(); c.arc(0, 0, 0.12, 0, 7); c.fill()
}, 1.1)

export const mark = (text: string) => drawing((c) => {
  c.lineWidth = 0.11
  c.beginPath(); c.arc(0, 0, 0.88, 0, 7); c.stroke()
  c.textAlign = 'center'; c.textBaseline = 'alphabetic'
  // text is only sharp when it is not set below one pixel, so it is drawn large and scaled
  c.scale(0.01, 0.01)
  c.font = `600 ${text.length > 1 ? 74 : 112}px "Funnel Display Variable", sans-serif`
  const box = c.measureText(text)
  c.fillText(text, (box.actualBoundingBoxLeft - box.actualBoundingBoxRight) / 2, (box.actualBoundingBoxAscent - box.actualBoundingBoxDescent) / 2)
}, 0.98)

export const tick = () => drawing((c) => {
  c.lineWidth = 0.32
  c.beginPath(); c.moveTo(-0.72, 0.08); c.lineTo(-0.22, 0.58); c.lineTo(0.74, -0.56); c.stroke()
}, 1.06, 4)

export const building = () => drawing((c) => {
  c.fillRect(-0.62, -0.92, 0.78, 1.84); c.fillRect(0.16, -0.3, 0.52, 1.22)
  c.globalCompositeOperation = 'destination-out'
  for (const x of [-0.5, -0.29, -0.08]) for (const y of [-0.76, -0.46, -0.16, 0.14]) c.fillRect(x, y, 0.12, 0.17)
  for (const x of [0.27, 0.46]) for (const y of [-0.14, 0.16, 0.46]) c.fillRect(x, y, 0.1, 0.16)
  c.fillRect(-0.34, 0.52, 0.22, 0.4)
}, 1.02)

export const cap = () => drawing((c) => {
  c.beginPath(); c.moveTo(0, -0.56); c.lineTo(0.95, -0.12); c.lineTo(0, 0.32); c.lineTo(-0.95, -0.12); c.closePath(); c.fill()
  c.beginPath(); c.moveTo(-0.52, 0.2); c.lineTo(0, 0.44); c.lineTo(0.52, 0.2); c.lineTo(0.52, 0.52); c.quadraticCurveTo(0, 0.86, -0.52, 0.52); c.closePath(); c.fill()
  c.lineWidth = 0.07
  c.beginPath(); c.moveTo(0.82, -0.1); c.lineTo(0.82, 0.46); c.stroke()
  c.beginPath(); c.arc(0.82, 0.54, 0.09, 0, 7); c.fill()
}, 1.08)
