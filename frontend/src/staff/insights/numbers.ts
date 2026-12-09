// The numbers of "المؤشرات" said the way people read them, and the chart colours (validated together on the card
// surface: lightness band, chroma floor, colour-blind and normal-vision separation).
export const COLOR = { a: '#c98a4b', b: '#5a92c8', c: '#a0567a' } as const
const MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']

// ------------------------------------------------------------------------------------------------ numbers
const trim = (s: string) => s.replace(/\.0$/, '')

export function fmtNum(n: number): string {
  return n.toLocaleString('en-US', { maximumFractionDigits: 1 })
}

/** 9.1 مليون · 652 مليون · 1.3 مليار · 450 ألف. */
export function fmtMoney(n: number): string {
  const a = Math.abs(n)
  if (a >= 1e9) return `${trim((n / 1e9).toFixed(a >= 1e10 ? 0 : 1))} مليار`
  if (a >= 1e6) return `${trim((n / 1e6).toFixed(a >= 1e8 ? 0 : 1))} مليون`
  if (a >= 1e3) return `${fmtNum(Math.round(n / 1e3))} ألف`
  return fmtNum(n)
}

/** "8 ديسمبر" from "2026-12-08". */
export function fmtDay(iso: string): string {
  const [, m = 1, d = 1] = iso.split('-').map(Number)
  return `${d} ${MONTHS[m - 1] ?? ''}`
}

export function niceMax(v: number): number {
  if (v <= 0) return 1
  const p = 10 ** Math.floor(Math.log10(v))
  const f = v / p
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p
}


/** A smooth line through the points that never overshoots them (monotone cubic, Fritsch–Carlson): calm curves that
 *  never dip below zero or invent a peak the data doesn't have. */
export function smoothPath(pts: readonly (readonly [number, number])[]): string {
  const n = pts.length
  if (n === 0) return ''
  const P = (i: number) => pts[i] ?? [0, 0]
  if (n < 3) return pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('')
  const dx: number[] = []
  const m: number[] = []
  for (let i = 0; i < n - 1; i++) {
    const h = P(i + 1)[0] - P(i)[0]
    dx.push(h)
    m.push(h === 0 ? 0 : (P(i + 1)[1] - P(i)[1]) / h)
  }
  const t: number[] = [m[0] ?? 0]
  for (let i = 1; i < n - 1; i++) {
    const a = m[i - 1] ?? 0
    const b = m[i] ?? 0
    const h0 = dx[i - 1] ?? 0
    const h1 = dx[i] ?? 0
    const p = h0 + h1 === 0 ? 0 : (a * h1 + b * h0) / (h0 + h1)
    t.push((Math.sign(a) + Math.sign(b)) * Math.min(Math.abs(a), Math.abs(b), 0.5 * Math.abs(p))) // d3's monotoneX
  }
  t.push(m[n - 2] ?? 0)
  let d = `M${P(0)[0].toFixed(1)},${P(0)[1].toFixed(1)}`
  for (let i = 0; i < n - 1; i++) {
    const h = (dx[i] ?? 0) / 3
    const [x0, y0] = P(i)
    const [x1, y1] = P(i + 1)
    d += `C${(x0 + h).toFixed(1)},${(y0 + (t[i] ?? 0) * h).toFixed(1)} ${(x1 - h).toFixed(1)},${(y1 - (t[i + 1] ?? 0) * h).toFixed(1)} ${x1.toFixed(1)},${y1.toFixed(1)}`
  }
  return d
}
