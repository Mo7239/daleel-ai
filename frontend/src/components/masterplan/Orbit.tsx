// The 3D model from the outside: the frames of one turn round the project, drawn on a canvas, turned by dragging
// (with the swing carrying on after letting go), zoomed by the wheel, a pinch or the buttons, and moved when zoomed.
// Whatever the page draws on top (outlines, units, labels) is given `view.at(point)`: where a point of the frame
// (0–1 of its width and height) is on the screen right now — so it stays glued to the picture at any turn or zoom.
//
//   turning     drag sideways (not zoomed), the arrows, ← →, or the page's own `goTo` (the shortest way round)
//   zooming     the wheel (round the pointer), a pinch, + −; zoomed, a drag moves the picture instead of turning it
//   frames      the first one first, then every 8th, every 4th… — a quick turn is already possible while the rest load;
//               until a frame is in, the nearest loaded one stands in. 1920 wide on big screens, 960 on phones; zoomed
//               in on a big screen, the frame on screen is fetched again 3840 wide (when the model has it) and swapped in.
//   focusing    the page can ask to fill a part of the stage with a part of the frame (a building, a unit): the turn
//               ends first, then the zoom and the move glide there together.
//   motion      people who asked their system for less motion get no intro turn and no swing.
import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type ReactNode, type Ref } from 'react'

import type { ModelFrame, ModelPoint } from '@/lib/api'
import { cx } from '@/lib/cx'

import { fit, loadOrder } from './geometry'

export type OrbitView = {
  frame: number // 0-based, the one on screen
  at: (p: ModelPoint) => [number, number] // a point of the frame → px in the stage
  width: number
  height: number
  zoom: number
  moving: boolean // being dragged or swinging: hotspots may hide their tooltips
}

export type OrbitHandle = {
  turn: (steps: number) => void
  goTo: (frame: number, then?: () => void) => void // 0-based, the shortest way round; `then` once there
  zoomBy: (factor: number) => void
  focus: (rect: Rect, area: Insets, opts?: { fill?: number; most?: number }) => void
  reset: () => void
}

/** A part of the frame: x0, y0, x1, y1 as 0–1 of its width and height. */
export type Rect = [number, number, number, number]
/** The part of the stage left free (px from each side): what the page's panels don't cover. */
export type Insets = { top: number; right: number; bottom: number; left: number }

type Props = {
  frames: ModelFrame[]
  aspect: number
  start?: number // 0-based
  spinning?: boolean // turn slowly on its own (the page's play button); a touch stops it and says so
  onTouched?: () => void
  label: string
  className?: string
  onFrame?: (frame: number) => void
  onLoaded?: (fraction: number) => void
  children?: (view: OrbitView) => ReactNode
  ref?: Ref<OrbitHandle>
}

const MAX_ZOOM = 2.6
const SHARP_FROM = 1.25 // zoomed in this far: the frame on screen is swapped for its 3840-wide one
const GLIDE_MS = 650
const FRICTION = 0.92 // per 16 ms of swing
const INTRO_FPS = 6
const PX_PER_FRAME = 14 // a drag this long turns one frame

const reducedMotion = () => typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
const wrap = (f: number, n: number) => ((f % n) + n) % n

export function Orbit({ frames, aspect, start = 0, spinning = false, onTouched, label, className, onFrame, onLoaded, children, ref }: Props) {
  const n = frames.length
  const stage = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const images = useRef<(HTMLImageElement | null)[]>([])
  const [size, setSize] = useState({ w: 0, h: 0 })
  const [pos, setPos] = useState(start) // the turn, in frames (fractional while swinging)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState<[number, number]>([0, 0])
  const [moving, setMoving] = useState(false)
  const [, setLoadedCount] = useState(0)
  const spin = useRef(false)
  const anim = useRef<number | null>(null)
  const frame = wrap(Math.round(pos), n)
  const posNow = useRef(pos)
  posNow.current = pos
  const zoomNow = useRef(zoom)
  zoomNow.current = zoom
  const sharp = useRef(new Map<number, HTMLImageElement>())
  const asked = useRef(new Set<number>())
  const [, setSharpCount] = useState(0)

  // ------------------------------------------------------------------ size (before the first paint: no empty flash)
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

  // ------------------------------------------------------------------ frames
  const big = size.w * (typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1) > 1100
  const measured = size.w > 0
  useEffect(() => {
    if (!measured || typeof Image === 'undefined') return
    let live = true
    let done = 0
    images.current = new Array(n).fill(null)
    const order = loadOrder(n)
    let next = 0
    const one = () => {
      const i = order[next++]
      if (i === undefined || !live) return
      const img = new Image()
      img.decoding = 'async'
      img.onload = () => {
        if (!live) return
        images.current[i] = img
        done += 1
        setLoadedCount(done)
        onLoaded?.(done / n)
        one()
      }
      img.onerror = () => live && one()
      img.src = big ? frames[i]!.lg : frames[i]!.sm
    }
    for (let k = 0; k < 4; k++) one() // four at a time
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the size class decides; not every resize
  }, [frames, n, big, measured])

  const box = fit(size.w, size.h, aspect, zoom, pan)
  const panNow = useRef(box.pan)
  panNow.current = box.pan

  // zoomed in on a big screen: the frame on screen, 3840 wide (a moment after it stops changing)
  const close = big && zoom >= SHARP_FROM
  useEffect(() => {
    const f = frames[frame]
    if (!close || !f || f.xl === f.lg || asked.current.has(frame) || typeof Image === 'undefined') return
    const wanted = frame
    const t = setTimeout(() => {
      asked.current.add(wanted)
      const img = new Image()
      img.decoding = 'async'
      img.onload = () => {
        sharp.current.set(wanted, img)
        setSharpCount((c) => c + 1)
      }
      img.src = f.xl
    }, 140)
    return () => clearTimeout(t)
  }, [close, frame, frames])

  // ------------------------------------------------------------------ draw
  useEffect(() => {
    const c = canvas.current
    const ctx = c?.getContext('2d')
    if (!c || !ctx || !size.w) return
    const dpr = window.devicePixelRatio || 1
    if (c.width !== Math.round(size.w * dpr) || c.height !== Math.round(size.h * dpr)) {
      c.width = Math.round(size.w * dpr)
      c.height = Math.round(size.h * dpr)
    }
    let img: HTMLImageElement | null = close ? (sharp.current.get(frame) ?? null) : null
    for (let d = 0; d <= n / 2 && !img; d++) img = images.current[wrap(frame + d, n)] ?? images.current[wrap(frame - d, n)] ?? null
    if (!img) return
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(img, box.x, box.y, box.w, box.h)
  })

  useEffect(() => onFrame?.(frame), [frame, onFrame])

  // ------------------------------------------------------------------ motion
  const stop = useCallback(() => {
    if (anim.current !== null) cancelAnimationFrame(anim.current)
    anim.current = null
  }, [])

  const run = useCallback(
    (step: (dt: number) => boolean) => {
      stop()
      let last = performance.now()
      const tick = (now: number) => {
        const dt = Math.min(64, now - last)
        last = now
        if (step(dt)) {
          anim.current = requestAnimationFrame(tick)
        } else {
          anim.current = null
          setMoving(false)
        }
      }
      setMoving(true)
      anim.current = requestAnimationFrame(tick)
    },
    [stop],
  )

  // the slow turn: on while the page says so; it ends itself (a turn to a unit started meanwhile is never cut)
  useEffect(() => {
    spin.current = spinning && !reducedMotion()
    if (!spin.current || !n) return
    run((dt) => {
      if (!spin.current) return false
      setPos((p) => p + (dt / 1000) * INTRO_FPS)
      return true
    })
  }, [spinning, n, run])

  const touched = () => {
    if (spin.current) onTouched?.()
    spin.current = false
    stop()
  }

  const goTo = useCallback(
    (target: number, then?: () => void) => {
      spin.current = false
      const after = () => then && setTimeout(then, 0) // once this motion has ended
      if (reducedMotion()) return (setPos(target), after())
      const begin = Math.round(posNow.current)
      let delta = wrap(target - wrap(begin, n), n)
      if (delta > n / 2) delta -= n
      if (delta === 0) return (setPos(begin), after())
      const span = Math.max(260, Math.abs(delta) * 45)
      let t = 0
      run((dt) => {
        t = Math.min(1, t + dt / span)
        setPos(begin + delta * (1 - Math.pow(1 - t, 3)))
        if (t >= 1) after()
        return t < 1
      })
    },
    [n, run],
  )

  /** The zoom and the move, together, to (z1, p1). */
  const glide = useCallback(
    (z1: number, p1: [number, number]) => {
      const z0 = zoomNow.current
      const p0 = panNow.current
      if (reducedMotion()) return (setZoom(z1), setPan(p1))
      let t = 0
      run((dt) => {
        t = Math.min(1, t + dt / GLIDE_MS)
        const e = 1 - Math.pow(1 - t, 3)
        setZoom(z0 + (z1 - z0) * e)
        setPan([p0[0] + (p1[0] - p0[0]) * e, p0[1] + (p1[1] - p0[1]) * e])
        return t < 1
      })
    },
    [run],
  )

  const focus = useCallback(
    ([x0, y0, x1, y1]: Rect, area: Insets, { fill = 0.72, most = MAX_ZOOM }: { fill?: number; most?: number } = {}) => {
      const { w, h } = size
      if (!w || !h) return
      const one = fit(w, h, aspect, 1, [0, 0])
      const aw = Math.max(80, w - area.left - area.right)
      const ah = Math.max(80, h - area.top - area.bottom)
      const fits = Math.min((aw * fill) / Math.max(1e-3, (x1 - x0) * one.w), (ah * fill) / Math.max(1e-3, (y1 - y0) * one.h))
      const z = Math.min(most, MAX_ZOOM, Math.max(1, fits))
      const dw = one.w * z
      const dh = one.h * z
      const want: [number, number] = [area.left + aw / 2 - (w - dw) / 2 - ((x0 + x1) / 2) * dw, area.top + ah / 2 - (h - dh) / 2 - ((y0 + y1) / 2) * dh]
      glide(z, fit(w, h, aspect, z, want).pan)
    },
    [size, aspect, glide],
  )

  const zoomAt = useCallback(
    (factor: number, cx = size.w / 2, cy = size.h / 2) => {
      touched()
      setZoom((z0) => {
        const z1 = Math.min(MAX_ZOOM, Math.max(1, z0 * factor))
        // keep the point under (cx, cy) still
        setPan((p) => {
          const b = fit(size.w, size.h, aspect, z0, p)
          const fx = (cx - b.x) / b.w
          const fy = (cy - b.y) / b.h
          const nb = fit(size.w, size.h, aspect, z1, [0, 0])
          return z1 === 1 ? [0, 0] : [cx - fx * nb.w - nb.x, cy - fy * nb.h - nb.y]
        })
        return z1
      })
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [size.w, size.h, aspect],
  )

  useImperativeHandle(
    ref,
    () => ({
      turn: (steps) => goTo(wrap(frame + steps, n)),
      goTo,
      zoomBy: (f) => zoomAt(f),
      focus,
      reset: () => {
        touched()
        glide(1, [0, 0])
      },
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [frame, n, goTo, zoomAt, focus, glide],
  )

  // ------------------------------------------------------------------ pointers
  const pointers = useRef(new Map<number, { x: number; y: number }>())
  const drag = useRef<{
    x: number
    y: number
    pos: number
    pan: [number, number]
    vx: number
    t: number
    dist: number
    pinch: number | null
    zoom: number
    id: number
    held: boolean
  } | null>(null)

  const onPointerDown = (e: React.PointerEvent) => {
    if ((e.target as Element).closest('[data-hotspot]') && e.pointerType === 'mouse') return
    touched()
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    const pts = [...pointers.current.values()]
    const pinch = pts.length === 2 ? Math.hypot(pts[0]!.x - pts[1]!.x, pts[0]!.y - pts[1]!.y) : null
    drag.current = { x: e.clientX, y: e.clientY, pos, pan: box.pan, vx: 0, t: performance.now(), dist: 0, pinch, zoom, id: e.pointerId, held: false }
  }

  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d || !pointers.current.has(e.pointerId)) return
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    const pts = [...pointers.current.values()]
    if (pts.length === 2 && d.pinch) {
      const dist = Math.hypot(pts[0]!.x - pts[1]!.x, pts[0]!.y - pts[1]!.y)
      const rect = stage.current!.getBoundingClientRect()
      const factor = (d.zoom * (dist / d.pinch)) / zoom
      zoomAt(factor, (pts[0]!.x + pts[1]!.x) / 2 - rect.left, (pts[0]!.y + pts[1]!.y) / 2 - rect.top)
      return
    }
    const dx = e.clientX - d.x
    const dy = e.clientY - d.y
    d.dist = Math.max(d.dist, Math.hypot(dx, dy))
    if (d.dist <= 4) return // a tap stays a tap (a hotspot under it still gets its click)
    if (!d.held) {
      d.held = true
      stage.current?.setPointerCapture?.(e.pointerId)
      setMoving(true)
    }
    if (zoom > 1.02) {
      setPan([d.pan[0] + dx, d.pan[1] + dy])
    } else {
      const now = performance.now()
      const next = d.pos - dx / PX_PER_FRAME
      d.vx = (next - posNow.current) / Math.max(8, now - d.t) // frames per ms
      d.t = now
      setPos(next)
    }
  }

  const onPointerUp = (e: React.PointerEvent) => {
    pointers.current.delete(e.pointerId)
    const d = drag.current
    if (pointers.current.size > 0) return
    drag.current = null
    if (!d) return
    if (zoom <= 1.02 && Math.abs(d.vx) > 0.004 && !reducedMotion()) {
      let v = d.vx * 16 // frames per 16 ms
      run((dt) => {
        v *= Math.pow(FRICTION, dt / 16)
        setPos((p) => p + v * (dt / 16))
        return Math.abs(v) > 0.02
      })
    } else {
      setPos((p) => Math.round(p))
      setMoving(false)
    }
  }

  const onWheel = (e: React.WheelEvent) => {
    const rect = stage.current!.getBoundingClientRect()
    zoomAt(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - rect.left, e.clientY - rect.top)
  }

  // the page shouldn't scroll while zooming the model with the wheel
  useEffect(() => {
    const el = stage.current
    if (!el) return
    const block = (e: WheelEvent) => e.preventDefault()
    el.addEventListener('wheel', block, { passive: false })
    return () => el.removeEventListener('wheel', block)
  }, [])

  const onKeyDown = (e: React.KeyboardEvent) => {
    const keys: Record<string, () => void> = {
      ArrowLeft: () => goTo(wrap(frame + 1, n)),
      ArrowRight: () => goTo(wrap(frame - 1, n)),
      '+': () => zoomAt(1.25),
      '=': () => zoomAt(1.25),
      '-': () => zoomAt(1 / 1.25),
    }
    const act = keys[e.key]
    if (!act) return
    e.preventDefault()
    act()
  }

  useEffect(() => stop, [stop])

  const view: OrbitView = {
    frame,
    at: ([x, y]) => [box.x + x * box.w, box.y + y * box.h],
    width: size.w,
    height: size.h,
    zoom,
    moving,
  }

  return (
    <div
      ref={stage}
      role="application"
      aria-roledescription="موديل 3D"
      aria-label={label}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onWheel={onWheel}
      onKeyDown={onKeyDown}
      className={cx('touch-none overflow-hidden outline-none select-none', zoom > 1.02 ? 'cursor-move' : 'cursor-grab active:cursor-grabbing', className)}
    >
      <canvas ref={canvas} aria-hidden className="absolute inset-0 size-full" />
      {size.w > 0 && children?.(view)}
    </div>
  )
}
