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
export function fit(w: number, h: number, aspect: number, zoom: number, pan: [number, number], slack = 0) {
  const cover = Math.max(h, w / aspect)
  const baseH = w / h < 1 ? Math.min(cover, (w / aspect) * 1.9) : cover
  const dh = baseH * zoom
  const dw = dh * aspect
  // `slack`: how far past its edge the picture may go (a share of the stage) — room to bring a corner of it clear of
  // a panel
  const maxX = Math.max(0, (dw - w) / 2) + w * slack
  const maxY = Math.max(0, (dh - h) / 2) + h * slack
  const px = Math.min(maxX, Math.max(-maxX, pan[0]))
  const py = Math.min(maxY, Math.max(-maxY, pan[1]))
  return { x: (w - dw) / 2 + px, y: (h - dh) / 2 + py, w: dw, h: dh, pan: [px, py] as [number, number] }
}

/** The tiles' level for a still drawn `shownPx` device pixels wide: the coarsest one still at least that sharp. */
export function tileLevel(fullWidth: number, shownPx: number, levels: number): number {
  if (shownPx <= 0) return levels - 1
  const l = Math.floor(Math.log2(fullWidth / shownPx))
  return Math.max(0, Math.min(levels - 1, l))
}

/** The tiles of a level that a box covers: the still drawn at (x, y, w, h) in a stage of sw × sh. */
export function tilesInSight(box: { x: number; y: number; w: number; h: number }, sw: number, sh: number, levelW: number, levelH: number, size: number): [number, number][] {
  const scale = box.w / levelW
  const x0 = Math.max(0, Math.floor(-box.x / scale / size))
  const y0 = Math.max(0, Math.floor(-box.y / scale / size))
  const x1 = Math.min(Math.ceil(levelW / size) - 1, Math.floor((sw - box.x) / scale / size))
  const y1 = Math.min(Math.ceil(levelH / size) - 1, Math.floor((sh - box.y) / scale / size))
  const out: [number, number][] = []
  for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) out.push([x, y])
  return out
}
