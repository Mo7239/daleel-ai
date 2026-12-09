// The project's page with its live 3D model (batch M3): the compound in the browser, moved through freely, every unit
// a part of its own facade in its status's colour. Loaded on its own (three.js is heavy): the page imports this file
// only when the project has a live model and the device can run it.
//
//   the page decides   which units show (the filters; a chosen building: all of its units), which unit or building
//                      is chosen — this file flies there. Closing the panel flies back out to the whole project.
//   a unit             under the pointer: its card follows the pointer (code, status, type, area, floor, price);
//                      clicked: the page opens its panel. A building clicked: its panel.
//   moving             drag, right-drag / two fingers, wheel / pinch; the arrows (held) and up / down on screen, or
//                      W A S D and Q E on the keyboard
//   failing            WebGL refused, a file that won't load, the graphics card dropping the page: onFail — the page
//                      shows the frames of the old turn instead. Scrolled away: the model stops drawing.
import { forwardRef, useEffect, useImperativeHandle, useRef, useState, type ReactNode } from 'react'

import type { Move, SiteViewer } from '@/components/site3d/viewer'
import { Icon, type IconName } from '@/components/ui/Icon'
import type { ProjectUnit } from '@/lib/api'
import { cx } from '@/lib/cx'

import { floorName, millions, MODEL_COLOR, STATUS } from './look'

export type LiveHandle = { home: () => void; flyToUnit: (code: string) => void }

type Props = {
  base: string
  label: string
  units: Map<string, ProjectUnit>
  show: (code: string) => boolean
  unit: string | null
  building: string | null
  onUnit: (code: string) => void
  onBuilding: (code: string) => void
  onHome: () => void
  onFail: () => void
  onFullscreen: () => void
  onFrames: (() => void) | null // switch to the frames of the old turn (when the project has them)
  inset: { right: number; bottom: number } // what the page's panel covers: the picture centres in the rest
  className?: string // positioned (the page passes "absolute inset-0"): the stage's parts sit inside it
}

const LiveStage = forwardRef<LiveHandle, Props>(function LiveStage(props, ref) {
  const { base, label, units, show, unit, building, className, inset } = props
  const box = useRef<HTMLDivElement>(null)
  const viewer = useRef<SiteViewer | null>(null)
  const [ready, setReady] = useState(false)
  const [progress, setProgress] = useState(0)
  const [tip, setTip] = useState<{ code: string; x: number; y: number; w: number } | null>(null)
  // the viewer's events always reach the page's latest callbacks
  const live = useRef(props)
  useEffect(() => {
    live.current = props
  })

  useImperativeHandle(ref, () => ({ home: () => viewer.current?.home(), flyToUnit: (c) => viewer.current?.flyToUnit(c) }), [])

  useEffect(() => {
    const el = box.current
    if (!el) return
    const ctrl = new AbortController()
    let made: SiteViewer | null = null
    import('@/components/site3d/viewer')
      .then(({ createSiteViewer }) =>
        createSiteViewer(el, {
          base,
          signal: ctrl.signal,
          colors: MODEL_COLOR,
          onProgress: setProgress,
          onUnitHover: (code, at) => setTip(code && at ? { code, x: at.x, y: at.y, w: el.clientWidth } : null),
          onUnitClick: (code) => live.current.onUnit(code),
          onBuildingClick: (code) => live.current.onBuilding(code),
          onLost: () => live.current.onFail(),
        }),
      )
      .then((v) => {
        made = v
        if (ctrl.signal.aborted) return v.dispose()
        viewer.current = v
        setReady(true)
      })
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted && !(e instanceof DOMException && e.name === 'AbortError')) live.current.onFail()
      })
    return () => {
      ctrl.abort()
      made?.dispose()
      viewer.current = null
      setReady(false)
    }
  }, [base])

  // scrolled away (the phases and buildings under it): stop drawing
  useEffect(() => {
    const el = box.current
    if (!ready || !el || typeof IntersectionObserver === 'undefined') return
    const io = new IntersectionObserver(([e]) => viewer.current?.pause(!e?.isIntersecting), { threshold: 0.05 })
    io.observe(el)
    return () => io.disconnect()
  }, [ready])

  // statuses from the database, every time the page has them
  useEffect(() => {
    if (ready) viewer.current?.setStatuses(Object.fromEntries([...units].map(([c, u]) => [c, u.status])))
  }, [ready, units])
  useEffect(() => {
    if (ready) viewer.current?.setShown((c) => units.has(c) && show(c))
  }, [ready, units, show])

  useEffect(() => {
    if (ready) viewer.current?.setInset(inset.right, inset.bottom)
  }, [ready, inset.right, inset.bottom])

  // chosen: fly there; nothing chosen any more: back out to the whole project
  const flewFor = useRef<string | null>(null)
  useEffect(() => {
    const v = viewer.current
    if (!ready || !v) return
    const key = unit ?? (building ? `b:${building}` : null)
    const was = flewFor.current
    flewFor.current = key
    if (key === was) return
    if (unit) return v.flyToUnit(unit)
    v.select(null)
    if (building) v.flyToBuilding(building)
    else if (was) v.home()
  }, [ready, unit, building])

  const hovered = tip ? units.get(tip.code) : undefined
  return (
    <div className={className ?? 'relative'}>
      <div ref={box} role="img" aria-label={label} className="absolute inset-0" onPointerLeave={() => setTip(null)} />

      {!ready && (
        <div className="pointer-events-none absolute inset-0 grid place-items-center bg-[radial-gradient(70%_90%_at_60%_20%,rgb(212_162_108/0.16),transparent_65%)]">
          <div className="w-64 text-center">
            <p className="text-[14px] text-soft">بنجهز الموديل 3D…</p>
            <div className="mt-3 h-1 overflow-hidden rounded-full bg-cream/10" role="progressbar" aria-label="تحميل الموديل" aria-valuenow={Math.round(progress * 100)}>
              <div className="h-full rounded-full bg-bronze transition-[width] duration-500" style={{ width: `${Math.max(6, progress * 100)}%` }} />
            </div>
          </div>
        </div>
      )}

      {tip && hovered && (
        <div
          role="tooltip"
          className="pointer-events-none absolute z-10 min-w-[200px] rounded-2xl border border-line-strong bg-ink/90 px-3.5 py-2.5 text-[13px] shadow-[0_16px_40px_-18px_rgb(0_0_0/0.9)] backdrop-blur-xl"
          style={{ left: Math.min(tip.x + 16, tip.w - 220), top: Math.max(10, tip.y - 96) }}
        >
          <p className="flex items-center justify-between gap-3">
            <b dir="ltr">{hovered.code}</b>
            <span style={{ color: MODEL_COLOR[hovered.status] }}>{STATUS[hovered.status].label}</span>
          </p>
          <p className="mt-1 text-soft">
            {hovered.type_ar} · {hovered.area_m2} م² · {floorName(hovered.floor)}
          </p>
          {hovered.price_egp ? <p className="mt-1.5 font-semibold">{millions(hovered.price_egp)} جنيه</p> : null}
        </div>
      )}

      {ready && (
        <>
          {/* moving: held down, the camera keeps going */}
          <div dir="ltr" aria-label="تحريك الكاميرا" role="group" className="absolute bottom-4 left-4 flex gap-1.5 rounded-2xl border border-cream/15 bg-ink/70 p-1.5 backdrop-blur-xl select-none max-sm:bottom-36 max-sm:left-2 max-sm:origin-bottom-left max-sm:scale-[0.8] sm:bottom-6 sm:left-6">
            <div className="grid grid-cols-3 grid-rows-3 gap-0.5">
              <span />
              <Hold move="forward" label="لقدّام" viewer={viewer}>
                <Icon name="chevronDown" size={18} className="rotate-180" />
              </Hold>
              <span />
              <Hold move="left" label="شمال" viewer={viewer}>
                <Icon name="chevronDown" size={18} className="rotate-90" />
              </Hold>
              <span />
              <Hold move="right" label="يمين" viewer={viewer}>
                <Icon name="chevronDown" size={18} className="-rotate-90" />
              </Hold>
              <span />
              <Hold move="back" label="لورا" viewer={viewer}>
                <Icon name="chevronDown" size={18} />
              </Hold>
              <span />
            </div>
            <div className="grid w-11 grid-rows-2 gap-0.5">
              <Hold move="up" label="اطلع لفوق" viewer={viewer}>
                <span className="text-[11.5px] font-semibold">فوق</span>
              </Hold>
              <Hold move="down" label="انزل لتحت" viewer={viewer}>
                <span className="text-[11.5px] font-semibold">تحت</span>
              </Hold>
            </div>
          </div>

          {/* the controls */}
          <div className="absolute bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-1 rounded-2xl border border-cream/15 bg-ink/70 p-1.5 shadow-[0_12px_40px_-16px_rgb(0_0_0/0.9)] backdrop-blur-xl sm:bottom-6">
            <Ctl icon="minus" label="بعّد" onClick={() => viewer.current?.zoomBy(1 / 1.4)} />
            <Ctl icon="plus" label="قرّب" onClick={() => viewer.current?.zoomBy(1.4)} />
            <Ctl icon="home" label="رجّع للمشروع كله" onClick={() => (viewer.current?.select(null), viewer.current?.home(), props.onHome())} />
            {props.onFrames && <Ctl icon="photo" label="اعرض الصور بدل الموديل الحي" onClick={props.onFrames} />}
            <span className="mx-1 h-6 w-px bg-cream/15 max-sm:hidden" />
            <span className="max-sm:hidden">
              <Ctl icon="expand" label="ملء الشاشة" onClick={props.onFullscreen} />
            </span>
          </div>

          <p className="pointer-events-none absolute start-6 bottom-6 hidden rounded-full bg-ink/55 px-3 py-1 text-[12px] text-muted backdrop-blur-md xl:block">
            اسحب علشان تلف · كليك يمين علشان تتحرك · العجلة علشان تقرّب · دوس على أي وحدة
          </p>
        </>
      )}
    </div>
  )
})

export default LiveStage

/** An arrow held down: the camera moves while it is pressed (mouse, finger or pen). */
function Hold({ move, label, viewer, children }: { move: Move; label: string; viewer: { current: SiteViewer | null }; children: ReactNode }) {
  const [on, setOn] = useState(false)
  const set = (v: boolean) => (viewer.current?.hold(move, v), setOn(v))
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onPointerDown={(e) => (e.currentTarget.setPointerCapture?.(e.pointerId), set(true))}
      onPointerUp={() => set(false)}
      onPointerCancel={() => set(false)}
      onLostPointerCapture={() => set(false)}
      className={cx('grid size-10 cursor-pointer touch-none place-items-center rounded-[10px] text-soft transition', on ? 'bg-bronze/30 text-cream' : 'bg-cream/6 hover:bg-bronze/20 hover:text-cream')}
    >
      {children}
    </button>
  )
}

function Ctl({ icon, label, onClick }: { icon: IconName; label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-label={label} title={label} className="grid size-10 cursor-pointer place-items-center rounded-xl text-soft transition hover:bg-cream/10 hover:text-cream">
      <Icon name={icon} size={18} />
    </button>
  )
}
