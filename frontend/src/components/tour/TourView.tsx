// "جوه الوحدة" (batch T3): the room's 360° filling the stage, a circle on every doorway that walks you to the room
// behind it, the rooms as chips under it, and the plan beside it — the room you are in lit, "إنت هنا" at the spot
// the 360° was taken, and a cone that turns with your view. Click a room on the plan (or a chip) to go there.
// Every room's 360° shares one orientation, so going from room to room keeps the way you face.
// Used by the site's tour page and the team's layout preview; `aside` adds the page's own card under the plan.
// `spotRef` (the site's chat beside the tour, batch T1b) always holds the room you stand in and where you look.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react'

import { Icon } from '@/components/ui/Icon'
import type { Tour, TourRoom } from '@/lib/api'
import { cx } from '@/lib/cx'

import { mountPano, startFov, type PanoHandle, type View } from './panoViewer'

const TAU = Math.PI * 2
const CONE_M = 1.7 // the cone's length on the plan, metres

/** Where the customer is: the room's key and the 360° u they look at (0 east, 0.25 south). */
export type Spot = { room: string; facing: number }

type Props = { tour: Tour; aside?: ReactNode; onRoom?: (room: TourRoom) => void; spotRef?: RefObject<Spot | null>; className?: string }

export function TourView({ tour, aside, onRoom, spotRef, className }: Props) {
  const rooms = useMemo(() => tour.rooms.filter((r) => r.pano_url), [tour])
  const planHtml = useMemo(() => ({ __html: tour.plan.svg }), [tour.plan.svg]) // placed once: the effect below marks its rooms
  const [key, setKey] = useState(() => (rooms.some((r) => r.key === tour.start) ? tour.start : (rooms[0]?.key ?? '')))
  const room = rooms.find((r) => r.key === key) ?? rooms[0]
  const [loading, setLoading] = useState(true)
  const [problem, setProblem] = useState<string | null>(null)
  const [full, setFull] = useState(false)

  const stage = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const pano = useRef<PanoHandle | null>(null)
  const spots = useRef(new Map<string, HTMLButtonElement>())
  const cone = useRef<SVGPathElement>(null)
  const plan = useRef<HTMLDivElement>(null)
  const current = useRef(room)
  const shown = useRef(tour)
  const where = useRef(spotRef)
  useLayoutEffect(() => {
    current.current = room
    shown.current = tour
    where.current = spotRef
    if (spotRef && room) spotRef.current = { room: room.key, facing: pano.current?.view().yaw ?? spotRef.current?.facing ?? 0 }
  }, [room, tour, spotRef])

  /** Every new view: the doorway circles follow the picture, the cone turns on the plan. */
  const follow = useRef((view: View) => {
    const r = current.current
    const t = shown.current
    const h = pano.current
    if (r && where.current) where.current.current = { room: r.key, facing: Math.round(view.yaw * 1000) / 1000 }
    if (!r || !h) return
    for (const w of r.walk_to) {
      const el = spots.current.get(w.to)
      if (!el) continue
      const at = h.project(w.u, w.v)
      el.style.visibility = at ? 'visible' : 'hidden'
      if (at) el.style.transform = `translate(${at.x}px, ${at.y}px)`
    }
    const c = canvas.current
    if (cone.current && c && c.clientHeight) {
      const half = Math.atan(Math.tan(view.fov / 2) * (c.clientWidth / c.clientHeight))
      const len = CONE_M * t.plan.scale
      const [x, y] = toSvg(t, r.camera)
      const a0 = view.yaw * TAU - half
      const a1 = view.yaw * TAU + half
      cone.current.setAttribute('d', `M${x},${y} L${x + len * Math.cos(a0)},${y + len * Math.sin(a0)} A${len},${len} 0 0 1 ${x + len * Math.cos(a1)},${y + len * Math.sin(a1)} Z`)
    }
  })

  // the viewer: once, facing the middle of the flat from the first room
  useEffect(() => {
    const c = canvas.current
    const first = current.current
    if (!c || !first) return
    const mid: [number, number] = [tour.plan.origin[0] + tour.plan.width / tour.plan.scale / 2, tour.plan.origin[1] + tour.plan.height / tour.plan.scale / 2]
    const dx = mid[0] - first.camera[0]
    const dy = mid[1] - first.camera[1]
    const yaw = Math.hypot(dx, dy) > 0.5 ? Math.atan2(dy, dx) / TAU : 0
    const handle = mountPano(c, { yaw, pitch: -0.05, fov: startFov(c.clientWidth, c.clientHeight) }, (v) => follow.current(v))
    if (!handle) {
      setProblem('المتصفح ده مش بيعرض صور 360. جرّب كروم أو سفاري بنسخة حديثة.')
      setLoading(false)
      return
    }
    pano.current = handle
    return () => {
      handle.destroy()
      pano.current = null
    }
  }, [tour])

  // each room: its 360°, then the ones next door start loading so the walk feels instant
  useEffect(() => {
    const h = pano.current
    if (!h || !room?.pano_url) return
    let live = true
    setLoading(true)
    h.show(room.pano_url)
      .then(() => {
        if (!live) return
        setProblem(null)
        setLoading(false)
        for (const w of room.walk_to) {
          const next = rooms.find((r) => r.key === w.to)?.pano_url
          if (next) new Image().src = next
        }
      })
      .catch(() => live && (setProblem('الصورة دي مش راضية تحمّل. جرّب تاني بعد شوية.'), setLoading(false)))
    return () => {
      live = false
    }
  }, [room, rooms])

  useEffect(() => {
    if (room) onRoom?.(room)
  }, [room, onRoom])

  // the plan: the room you are in is lit (before the paint: no flash of the old room); rooms without a 360°
  // (outdoors) aren't buttons
  useLayoutEffect(() => {
    const el = plan.current
    if (!el) return
    const has = new Set(rooms.map((r) => r.key))
    el.querySelectorAll<SVGGElement>('[data-room]').forEach((g) => {
      const k = g.getAttribute('data-room') ?? ''
      g.toggleAttribute('data-here', k === room?.key)
      g.toggleAttribute('data-off', !has.has(k))
    })
  }, [room, rooms, tour])

  useEffect(() => {
    const onChange = () => setFull(document.fullscreenElement === stage.current)
    document.addEventListener('fullscreenchange', onChange)
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])

  const go = (to: string) => {
    if (rooms.some((r) => r.key === to)) setKey(to)
  }
  const fullscreen = () => {
    if (document.fullscreenElement) void document.exitFullscreen()
    else void stage.current?.requestFullscreen?.()
  }
  const here = room ? toSvg(tour, room.camera) : null

  return (
    <div className={cx('flex flex-wrap items-start gap-5', className)}>
      <section aria-label="صورة 360 للأوضة" className="flex min-w-0 flex-[999_1_640px] flex-col gap-3">
        <div ref={stage} className={cx('relative isolate overflow-hidden bg-card', full ? 'h-screen' : 'h-[62vh] min-h-[360px] rounded-[22px] border border-line lg:h-[600px]')}>
          <canvas
            ref={canvas}
            tabIndex={0}
            aria-label={room ? `${room.name_ar}، صورة 360 درجة. اسحب أو استخدم الأسهم علشان تلف.` : 'صورة 360'}
            className="absolute inset-0 h-full w-full cursor-grab touch-none outline-none active:cursor-grabbing focus-visible:ring-2 focus-visible:ring-bronze-line focus-visible:ring-inset"
          />
          {room && (
            <div className="pointer-events-none absolute inset-0">
              {room.walk_to.map((w) => (
                <button
                  key={`${room.key}-${w.to}`}
                  ref={(el) => {
                    if (el) spots.current.set(w.to, el)
                    else spots.current.delete(w.to)
                  }}
                  type="button"
                  onClick={() => go(w.to)}
                  aria-label={`امشي لـ${w.label_ar}`}
                  style={{ visibility: 'hidden' }}
                  className="group pointer-events-auto absolute top-0 left-0 flex cursor-pointer flex-col items-center gap-1.5 text-cream [translate:-50%_-17px]"
                >
                  <span className="size-[34px] rounded-full border-2 border-white bg-bronze/55 shadow-[0_0_0_6px_rgb(212_162_108/0.22)] transition group-hover:scale-110 group-hover:bg-bronze/80" />
                  <span className="rounded-full bg-ink/75 px-2.5 py-1 text-[13px] whitespace-nowrap">{w.label_ar}</span>
                </button>
              ))}
            </div>
          )}
          {room && (
            <div className="pointer-events-none absolute top-4 right-4 rounded-[14px] border border-line-strong bg-ink/70 px-3.5 py-2.5 backdrop-blur-sm">
              <p className="text-[17px] font-semibold text-bronze">{room.name_ar}</p>
              <p className="text-[13px] text-soft">حوالي {fmt(room.area_m2)} م²</p>
            </div>
          )}
          <button
            type="button"
            onClick={fullscreen}
            aria-label={full ? 'اقفل الشاشة الكاملة' : 'شاشة كاملة'}
            className="absolute top-4 left-4 grid size-11 cursor-pointer place-items-center rounded-xl border border-line-strong bg-ink/70 text-cream hover:bg-ink/90"
          >
            <Icon name={full ? 'close' : 'expand'} size={18} />
          </button>
          {loading && !problem && (
            <p role="status" className="pointer-events-none absolute inset-x-0 top-1/2 mx-auto w-max -translate-y-1/2 rounded-full bg-ink/75 px-4 py-2 text-sm text-soft">
              بنحمّل الأوضة…
            </p>
          )}
          {problem && <p className="absolute inset-x-6 top-1/2 -translate-y-1/2 rounded-xl bg-ink/85 px-4 py-3 text-center text-sm text-soft">{problem}</p>}
          <div className="pointer-events-none absolute inset-x-4 bottom-4 flex flex-wrap items-center justify-between gap-2.5">
            <span className="rounded-full bg-ink/60 px-3 py-1.5 text-[13px] text-soft">
              اسحب علشان تلف<span className="hidden sm:inline"> · دوس على الدايرة علشان تمشي للأوضة اللي وراها</span>
            </span>
            <span className="rounded-full bg-ink/60 px-3 py-1.5 text-[12px] text-muted">{tour.note_ar}</span>
          </div>
        </div>
        <div role="group" aria-label="الأوض" className="flex flex-wrap gap-2">
          {rooms.map((r) => (
            <button
              key={r.key}
              type="button"
              aria-pressed={r.key === room?.key}
              onClick={() => go(r.key)}
              className={cx('h-10 cursor-pointer rounded-full border px-3.5 text-sm transition', r.key === room?.key ? 'border-bronze bg-bronze font-semibold text-on-bronze' : 'border-line-strong text-cream hover:bg-cream/6')}
            >
              {r.name_ar}
            </button>
          ))}
        </div>
      </section>

      <aside className="flex min-w-0 flex-[1_1_340px] flex-col gap-4">
        <div className="rounded-[22px] border border-line bg-card p-3.5">
          <div className="flex items-center justify-between px-1">
            <h2 className="font-semibold">المسقط</h2>
            <span className="text-[13px] text-muted">دوس على أي أوضة</span>
          </div>
          <div className="relative mt-2.5 overflow-hidden rounded-[14px]">
            <div
              ref={plan}
              onClick={(e) => {
                const k = (e.target as Element).closest('[data-room]')?.getAttribute('data-room')
                if (k) go(k)
              }}
              className="[&_[data-here]_.bg]:fill-[#4a3a28] [&_[data-off]]:cursor-default [&_[data-room]]:cursor-pointer [&_[data-room]:not([data-off]):not([data-here]):hover_.bg]:fill-[#2a241d] [&_svg]:block [&_svg]:h-auto [&_svg]:w-full"
              dangerouslySetInnerHTML={planHtml}
            />
            <svg viewBox={`0 0 ${tour.plan.width} ${tour.plan.height}`} aria-hidden="true" className="pointer-events-none absolute inset-0 h-full w-full">
              <path ref={cone} fill="rgb(212 162 108 / 0.3)" />
              {here && <circle cx={here[0]} cy={here[1]} r={tour.plan.scale * 0.16} fill="#d4a26c" stroke="#14120f" strokeWidth={tour.plan.scale * 0.06} />}
            </svg>
          </div>
          <p className="mt-2.5 flex items-center gap-2 px-1 text-[13px] text-soft">
            <span className="size-2.5 rounded-full bg-bronze" />
            إنت هنا، والمخروط بيلف معاك
          </p>
          <p className="mt-1 px-1 text-[12.5px] text-faint">
            {tour.name_ar} · حوالي {fmt(tour.area_m2)} م² جوه الشقة
          </p>
        </div>
        {aside}
      </aside>
    </div>
  )
}

function toSvg(tour: Tour, p: [number, number]): [number, number] {
  return [(p[0] - tour.plan.origin[0]) * tour.plan.scale, (p[1] - tour.plan.origin[1]) * tour.plan.scale]
}

const fmt = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1))
