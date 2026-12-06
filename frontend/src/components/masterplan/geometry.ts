// The model's arithmetic, kept apart from the component (and tested on its own).

/** The order frames are fetched in: 1, then every 8th, every 4th, every 2nd, the rest. */
export function loadOrder(n: number): number[] {
  const seen = new Set<number>()
  const out: number[] = []
  for (const step of [n, 8, 4, 2, 1]) {
    for (let i = 0; i < n; i += step) {
      if (seen.has(i)) continue
      seen.add(i)
      out.push(i)
    }
  }
  return out
}

/** Where the frame sits in a stage of w×h at a zoom and a move: "cover" on wide screens, a little less on tall ones. */
export function fit(w: number, h: number, aspect: number, zoom: number, pan: [number, number]) {
  const cover = Math.max(h, w / aspect)
  const baseH = w / h < 1 ? Math.min(cover, (w / aspect) * 1.9) : cover
  const dh = baseH * zoom
  const dw = dh * aspect
  const maxX = Math.max(0, (dw - w) / 2)
  const maxY = Math.max(0, (dh - h) / 2)
  const px = Math.min(maxX, Math.max(-maxX, pan[0]))
  const py = Math.min(maxY, Math.max(-maxY, pan[1]))
  return { x: (w - dw) / 2 + px, y: (h - dh) / 2 + py, w: dw, h: dh, pan: [px, py] as [number, number] }
}
