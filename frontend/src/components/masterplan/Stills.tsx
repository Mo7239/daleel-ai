// The project from above, VOOM-style (batch M4): a few fixed stills of the whole compound, sharp to the last car.
// It speaks the turn's language (Orbit's view and handle), so the page's outlines, panels and "fly to a unit" work on
// it unchanged — only here a "frame" is a view to cross-fade to, not a step of a turn.
//
//   a still     cut into 512-px tiles at every level (the backend did it on upload): the screen loads only the tiles in
//               sight, at the level its pixels need — the whole picture at 1920 first, then sharper as you zoom in,
//               down to the 8K original. A tile not in yet shows the level under it, never a hole.
//   moving      drag (with a glide after letting go), the wheel round the pointer, a pinch, + −; ← → change the view
//   views       `goTo` fades to another still (the whole of it), then `then` (the page flies to a unit or a building)
//   focusing    the page asks to fill a part of the stage with a part of the still: the zoom and the move glide there
//   motion      people who asked their system for less motion get no fades or glides.
import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type ReactNode, type Ref } from 'react'

import type { ModelFrame } from '@/lib/api'
import { cx } from '@/lib/cx'

import { fit, tileLevel, tilesInSight } from './geometry'
import type { Insets, OrbitHandle, OrbitView, Rect } from './Orbit'

type Props = {
  frames: ModelFrame[] // the stills, each with its tiles
  aspect: number
  start?: number
  label: string
  className?: string
  onFrame?: (frame: number) => void
  onLoaded?: (fraction: number) => void
  onTouched?: () => void
  children?: (view: OrbitView) => ReactNode
  ref?: Ref<OrbitHandle>
}

const GLIDE_MS = 700
const FADE_MS = 520
const FRICTION = 0.9 // per 16 ms of glide after a drag
const SLACK = 0.5 // the picture may go this far (of the stage) past its edge: a unit at its edge can still clear a panel
const KEEP_TILES = 220 // decoded tiles kept (~1 MB each): a phone never holds all three 8K stills at once
const SHARPEST = 1.1 // zoom in until a pixel of the original is this many screen pixels

const reducedMotion = () => typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
/** No room past the edge when the whole picture shows; the full slack from twice the zoom on. */
const slackAt = (zoom: number) => SLACK * Math.min(1, Math.max(0, zoom - 1))
const wrap = (f: number, n: number) => ((f % n) + n) % n
const ease = (t: number) => 1 - Math.pow(1 - t, 3)

export function Stills({ frames, aspect, start = 0, label, className, onFrame, onLoaded, onTouched, children, ref }: Props) {
  const n = frames.length
  const stage = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [frame, setFrame] = useState(start)
  const [fade, setFade] = useState<{ from: number; t: number } | null>(null)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState<[number, number]>([0, 0])
  const [moving, setMoving] = useState(false)
  const [, setTick] = useState(0) // a tile arrived: draw again
  const whole = useRef<(HTMLImageElement | null)[]>([])
  const tiles = useRef(new Map<string, HTMLImageElement | 'loading'>())
  const anim = useRef<number | null>(null)
  const zoomNow = useRef(zoom)
  zoomNow.current = zoom

  // ------------------------------------------------------------------ size
  useLayoutEffect(() => {
    const el = stage.current
    if (!el) return
    const write = () => setSize({ w: el.clientWidth, h: el.clientHeight })
    write()
    if (typeof ResizeObserver === 'undefined') return
    const watch = new ResizeObserver(write)
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  const dpr = typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1
  const one = fit(size.w, size.h, aspect, 1, [0, 0])
  const full = frames[frame]?.tiles?.width ?? 3840
  const maxZoom = Math.max(2.6, one.w > 0 ? (full / (one.w * dpr)) * SHARPEST : 2.6)
  const box = fit(size.w, size.h, aspect, zoom, pan, slackAt(zoom))
  const panNow = useRef(box.pan)
  panNow.current = box.pan

  // ------------------------------------------------------------------ the whole stills (1920 / 960 wide), first one first
  const measured = size.w > 0
  const big = size.w * dpr > 1100
  useEffect(() => {
    if (!measured || typeof Image === 'undefined') return
    let live = true
    let done = 0
    whole.current = new Array(n).fill(null)
    const order = [start, ...frames.map((_, i) => i).filter((i) => i !== start)]
    order.forEach((i, k) => {
      const img = new Image()
      img.decoding = 'async'
      img.onload = () => {
        if (!live) return
        whole.current[i] = img
        done += 1
        onLoaded?.(done / n)
        setTick((t) => t + 1)
      }
      // the first at once, the others a moment later: the first view paints sooner
      setTimeout(() => live && (img.src = big ? frames[i]!.lg : frames[i]!.sm), k ? 300 : 0)
    })
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the size class decides; not every resize
  }, [frames, n, big, measured])

  const tile = useCallback((url: string): HTMLImageElement | null => {
    const cache = tiles.current
    const have = cache.get(url)
    if (have && have !== 'loading') {
      cache.delete(url) // the most recently used last: the oldest are the ones let go
      cache.set(url, have)
      return have
    }
    if (!have && typeof Image !== 'undefined') {
      for (const [k, v] of cache) {
        if (cache.size < KEEP_TILES) break
        if (v !== 'loading') cache.delete(k)
      }
      tiles.current.set(url, 'loading')
      const img = new Image()
      img.decoding = 'async'
      img.onload = () => {
        tiles.current.set(url, img)
        setTick((t) => t + 1)
      }
      img.onerror = () => tiles.current.delete(url)
      img.src = url
    }
    return null
  }, [])

  // ------------------------------------------------------------------ draw
  const paint = (ctx: CanvasRenderingContext2D, f: number, alpha: number) => {
    const still = frames[f]
    const base = whole.current[f]
    if (!still) return
    ctx.globalAlpha = alpha
    if (base) ctx.drawImage(base, box.x, box.y, box.w, box.h)
    const t = still.tiles
    if (!t) return
    const shown = box.w * dpr
    if (base && shown <= base.naturalWidth * 1.05) return // the whole picture is sharp enough
    const level = tileLevel(t.width, shown, t.levels)
    // the level under it first (often already in), then the one wanted: no holes while tiles arrive
    for (const l of level + 1 < t.levels ? [level + 1, level] : [level]) {
      const lw = Math.ceil(t.width / 2 ** l)
      const lh = Math.ceil(t.height / 2 ** l)
      const s = box.w / lw
      for (const [tx, ty] of tilesInSight(box, size.w, size.h, lw, lh, t.size)) {
        const img = tile(`${t.base}${l}/${tx}_${ty}.webp`)
        if (!img) continue
        // a hair of overlap hides the seams between tiles
        ctx.drawImage(img, box.x + tx * t.size * s, box.y + ty * t.size * s, img.naturalWidth * s + 0.6, img.naturalHeight * s + 0.6)
      }
    }
  }

  useEffect(() => {
    const c = canvas.current
    const ctx = c?.getContext('2d')
    if (!c || !ctx || !size.w) return
    if (c.width !== Math.round(size.w * dpr) || c.height !== Math.round(size.h * dpr)) {
      c.width = Math.round(size.w * dpr)
      c.height = Math.round(size.h * dpr)
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.imageSmoothingQuality = 'high'
    ctx.clearRect(0, 0, size.w, size.h)
    if (fade) paint(ctx, fade.from, 1)
    paint(ctx, frame, fade ? ease(fade.t) : 1)
    ctx.globalAlpha = 1
  })

  useEffect(() => onFrame?.(frame), [frame, onFrame])

  // ------------------------------------------------------------------ motion
  const stop = useCallback(() => {
    if (anim.current !== null) cancelAnimationFrame(anim.current)
    anim.current = null
  }, [])

  const run = useCallback(
    (step: (dt: number) => boolean, done?: () => void) => {
      stop()
      let last = performance.now()
      const tick = (now: number) => {
        if (!stage.current) return void (anim.current = null) // gone from the page
        const dt = Math.min(64, now - last)
        last = now
        if (step(dt)) anim.current = requestAnimationFrame(tick)
        else {
          anim.current = null
          setMoving(false)
          done?.()
        }
      }
      setMoving(true)
      anim.current = requestAnimationFrame(tick)
    },
    [stop],
  )

  /** The zoom and the move, together, to (z1, p1). */
  const glide = useCallback(
    (z1: number, p1: [number, number], done?: () => void) => {
      const z0 = zoomNow.current
      const p0 = panNow.current
      if (reducedMotion()) return (setZoom(z1), setPan(p1), done?.())
      let t = 0
      run((dt) => {
        t = Math.min(1, t + dt / GLIDE_MS)
        const e = ease(t)
        setZoom(z0 + (z1 - z0) * e)
        setPan([p0[0] + (p1[0] - p0[0]) * e, p0[1] + (p1[1] - p0[1]) * e])
        return t < 1
      }, done)
    },
    [run],
  )

  const goTo = useCallback(
    (target: number, then?: () => void) => {
      const after = () => then && setTimeout(then, 0)
      const to = wrap(target, n)
      if (to === frame) return after()
      if (reducedMotion()) return (setFrame(to), setZoom(1), setPan([0, 0]), after())
      // out to the whole still while fading to the other one
      const from = frame
      const z0 = zoomNow.current
      const p0 = panNow.current
      setFrame(to)
      let t = 0
      run(
        (dt) => {
          t = Math.min(1, t + dt / FADE_MS)
          const e = ease(t)
          setFade({ from, t })
          setZoom(z0 + (1 - z0) * e)
          setPan([p0[0] * (1 - e), p0[1] * (1 - e)])
          return t < 1
        },
        () => (setFade(null), after()),
      )
    },
    [frame, n, run],
  )

  const focus = useCallback(
    ([x0, y0, x1, y1]: Rect, area: Insets, { fill = 0.72, most = maxZoom }: { fill?: number; most?: number } = {}) => {
      const { w, h } = size
      if (!w || !h) return
      const aw = Math.max(80, w - area.left - area.right)
      const ah = Math.max(80, h - area.top - area.bottom)
      const fits = Math.min((aw * fill) / Math.max(1e-3, (x1 - x0) * one.w), (ah * fill) / Math.max(1e-3, (y1 - y0) * one.h))
      const z = Math.min(most * 1.6, maxZoom, Math.max(1, fits)) // a still is sharp much further in than a turn's frame
      const dw = one.w * z
      const dh = one.h * z
      const want: [number, number] = [area.left + aw / 2 - (w - dw) / 2 - ((x0 + x1) / 2) * dw, area.top + ah / 2 - (h - dh) / 2 - ((y0 + y1) / 2) * dh]
      glide(z, fit(w, h, aspect, z, want, slackAt(z)).pan)
    },
    [size, aspect, glide, maxZoom, one.w, one.h],
  )

  const zoomAt = useCallback(
    (factor: number, cx = size.w / 2, cy = size.h / 2, smooth = false) => {
      onTouched?.()
      const z0 = zoomNow.current
      const z1 = Math.min(maxZoom, Math.max(1, z0 * factor))
      const b = fit(size.w, size.h, aspect, z0, panNow.current, slackAt(z0))
      const fx = (cx - b.x) / b.w
      const fy = (cy - b.y) / b.h
      const nb = fit(size.w, size.h, aspect, z1, [0, 0])
      const p1: [number, number] = z1 === 1 ? [0, 0] : [cx - fx * nb.w - nb.x, cy - fy * nb.h - nb.y]
      if (smooth && !reducedMotion()) glide(z1, fit(size.w, size.h, aspect, z1, p1, slackAt(z1)).pan)
      else {
        stop()
        setZoom(z1)
        setPan(p1)
      }
    },
    [size.w, size.h, aspect, maxZoom, glide, stop, onTouched],
  )

  useImperativeHandle(
    ref,
    () => ({
      turn: (steps) => goTo(frame + Math.sign(steps)),
      goTo,
      zoomBy: (f) => zoomAt(f, undefined, undefined, true),
      focus,
      reset: () => glide(1, [0, 0]),
    }),
    [frame, goTo, zoomAt, focus, glide],
  )

  // ------------------------------------------------------------------ pointers
  const pointers = useRef(new Map<number, { x: number; y: number }>())
  const drag = useRef<{ x: number; y: number; pan: [number, number]; v: [number, number]; t: number; dist: number; pinch: number | null; zoom: number; held: boolean } | null>(null)

  const onPointerDown = (e: React.PointerEvent) => {
    if ((e.target as Element).closest('[data-hotspot]') && e.pointerType === 'mouse') return
    stop()
    onTouched?.()
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    const pts = [...pointers.current.values()]
    const pinch = pts.length === 2 ? Math.hypot(pts[0]!.x - pts[1]!.x, pts[0]!.y - pts[1]!.y) : null
    drag.current = { x: e.clientX, y: e.clientY, pan: box.pan, v: [0, 0], t: performance.now(), dist: 0, pinch, zoom, held: false }
  }

  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d || !pointers.current.has(e.pointerId)) return
    const before = pointers.current.get(e.pointerId)!
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    const pts = [...pointers.current.values()]
    if (pts.length === 2 && d.pinch) {
      const dist = Math.hypot(pts[0]!.x - pts[1]!.x, pts[0]!.y - pts[1]!.y)
      const rect = stage.current!.getBoundingClientRect()
      zoomAt((d.zoom * (dist / d.pinch)) / zoomNow.current, (pts[0]!.x + pts[1]!.x) / 2 - rect.left, (pts[0]!.y + pts[1]!.y) / 2 - rect.top)
      return
    }
    const dx = e.clientX - d.x
    const dy = e.clientY - d.y
    d.dist = Math.max(d.dist, Math.hypot(dx, dy))
    if (d.dist <= 4) return // a tap stays a tap
    if (!d.held) {
      d.held = true
      stage.current?.setPointerCapture?.(e.pointerId)
      setMoving(true)
    }
    const now = performance.now()
    const dt = Math.max(8, now - d.t)
    d.v = [(e.clientX - before.x) / dt, (e.clientY - before.y) / dt]
    d.t = now
    setPan([d.pan[0] + dx, d.pan[1] + dy])
  }

  const onPointerUp = (e: React.PointerEvent) => {
    pointers.current.delete(e.pointerId)
    const d = drag.current
    if (pointers.current.size > 0) return
    drag.current = null
    if (!d?.held) return setMoving(false)
    const speed = Math.hypot(d.v[0], d.v[1])
    if (speed < 0.05 || reducedMotion() || performance.now() - d.t > 80) return setMoving(false)
    let v: [number, number] = [d.v[0] * 16, d.v[1] * 16] // px per 16 ms
    run((dt) => {
      const k = Math.pow(FRICTION, dt / 16)
      v = [v[0] * k, v[1] * k]
      setPan((p) => [p[0] + v[0] * (dt / 16), p[1] + v[1] * (dt / 16)])
      return Math.hypot(v[0], v[1]) > 0.3
    })
  }

  const onWheel = (e: React.WheelEvent) => {
    const rect = stage.current!.getBoundingClientRect()
    zoomAt(Math.exp(-Math.max(-120, Math.min(120, e.deltaY)) * 0.0013), e.clientX - rect.left, e.clientY - rect.top) // ~1.17 a notch
  }

  useEffect(() => {
    const el = stage.current
    if (!el) return
    const block = (e: WheelEvent) => e.preventDefault()
    el.addEventListener('wheel', block, { passive: false })
    return () => el.removeEventListener('wheel', block)
  }, [])

  const onKeyDown = (e: React.KeyboardEvent) => {
    const keys: Record<string, () => void> = {
      ArrowLeft: () => goTo(frame + 1),
      ArrowRight: () => goTo(frame - 1),
      '+': () => zoomAt(1.4, undefined, undefined, true),
      '=': () => zoomAt(1.4, undefined, undefined, true),
      '-': () => zoomAt(1 / 1.4, undefined, undefined, true),
    }
    const act = keys[e.key]
    if (!act) return
    e.preventDefault()
    act()
  }

  // no cancelling on unmount: a motion ends by itself once the stage is gone (and survives React's dev double-mount)

  const view: OrbitView = {
    frame,
    at: ([x, y]) => [box.x + x * box.w, box.y + y * box.h],
    width: size.w,
    height: size.h,
    zoom,
    moving: moving || !!fade,
  }

  return (
    <div
      ref={stage}
      role="application"
      aria-roledescription="صور المشروع"
      aria-label={label}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onWheel={onWheel}
      onKeyDown={onKeyDown}
      className={cx('touch-none overflow-hidden outline-none select-none', moving ? 'cursor-grabbing' : 'cursor-grab', className)}
    >
      <canvas ref={canvas} aria-hidden className="absolute inset-0 size-full" />
      {size.w > 0 && !fade && children?.(view)}
    </div>
  )
}
