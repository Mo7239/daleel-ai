// A project's page (batch M1): the project as a 3D model you turn, with every unit on it where it really is.
//
//   stills (M4)   a project whose model is a few fixed views from above ("views") opens with them, VOOM-style: drag and
//                 zoom deep into an 8K still, switch views from their pictures at the bottom, every unit washed in its
//                 status's colour on its own facade, its number on it when zoomed in. The live model (if any) is a
//                 button beside them ("جولة حرة 3D"), and where a unit shows in no still, the way to see it.
//
//   live (M3)     a project with a live 3D model opens with it (LiveStage): the compound moved through freely, the
//                 same filters and panels. A device that can't run it (no WebGL 2, weak), or a model that fails to
//                 load, gets the frames below instead; the visitor can switch between the two (kept on this browser).
//
//   the stage     the model fills the screen under the header; the project's name and numbers on one side, the
//                 filters on top, the controls and the colours' key at the bottom. It turns slowly on its own until
//                 the first touch.
//   a building    over one: its outline and a card (phase, delivery, what is left). Chosen: the rest dims and the side
//                 panel shows its floors — every unit a square in its status's colour.
//   a unit        chosen from a dot, a square, or the link of its own page (?unit=A-019): the model turns the shortest
//                 way to where it is seen best, the dot pulses, and the panel shows its card: its page, its 3D tour,
//                 Daleel.
//   the filters   status (متاح on by default), type, phase: the dots, the counts on the letters and the faded squares.
//   under it      the phases and the buildings, for whoever scrolls (and for a project with no model yet).
//
// Statuses and prices come with the page, from the database: a unit sold a minute ago is grey here now.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'

import { useSession } from '@/app/useSession'
import { Orbit, type Insets, type OrbitHandle, type Rect } from '@/components/masterplan/Orbit'
import { Stills } from '@/components/masterplan/Stills'
import { canRunLive, savedView, saveView, type View3d } from '@/components/site3d/support'
import { Alert } from '@/components/ui/Alert'
import { Icon, type IconName } from '@/components/ui/Icon'
import { Reveal } from '@/components/ui/Reveal'
import { money, monthYear } from '@/components/units/format'
import { isApiError, masterplanApi, type ProjectModel, type ProjectPage as Page, type ProjectUnit, type UnitStatus } from '@/lib/api'
import { cx } from '@/lib/cx'

import LiveStage, { type LiveHandle } from './LiveStage'
import { ModelLayer } from './ModelLayer'
import { BuildingPanel, UnitPanel } from './Panels'
import { StillsLayer } from './StillsLayer'
import { millions, MODEL_COLOR, STATUS, STATUSES, taken } from './look'

const FULL = 'h-[calc(100dvh-var(--header-h,73px))]'
const LOAD_FAILED = 'مقدرناش نفتح المشروع دلوقتي.'

type Filters = { status: Set<UnitStatus>; types: Set<string>; phases: Set<string> }

export function ProjectPage() {
  const { code = '' } = useParams()
  const { auth } = useSession()
  const api = useMemo(() => masterplanApi(auth.client), [auth.client])
  const [page, setPage] = useState<Page | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .project(code, ctrl.signal)
      .then(setPage)
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : LOAD_FAILED))
    return () => ctrl.abort()
  }, [api, code, attempt])

  useEffect(() => {
    if (page) document.title = `${page.project.name_ar} · دليل`
  }, [page])

  if (error)
    return (
      <div className="mx-auto max-w-xl px-4 py-24 text-center">
        <Alert>{error}</Alert>
        <div className="mt-6 flex justify-center gap-3">
          <button type="button" onClick={() => (setError(null), setAttempt((n) => n + 1))} className="flex h-11 cursor-pointer items-center gap-2 rounded-xl border border-line-strong px-4 text-sm hover:bg-cream/8">
            <Icon name="refresh" />
            حاول تاني
          </button>
          <Link to="/projects" className="flex h-11 items-center rounded-xl border border-line-strong px-4 text-sm hover:bg-cream/8">
            كل المشاريع
          </Link>
        </div>
      </div>
    )
  if (!page)
    return (
      <div className={cx(FULL, 'grid place-items-center')} aria-busy>
        <p className="animate-shimmer bg-linear-to-l from-muted via-cream to-muted bg-[length:200%_100%] bg-clip-text text-transparent">بنجهز المشروع…</p>
      </div>
    )
  return <Project page={page} />
}

function Project({ page }: { page: Page }) {
  const { project, model, live } = page
  // the live model when it can run here (and the visitor didn't pick the frames); else the frames; else nothing
  const [runs] = useState(() => !!live && canRunLive())
  const stills = model?.mode === 'views' // the stills lead; the live model is the button beside them
  const [view, setView] = useState<View3d | null>(() => (runs && !stills && (!model || savedView() !== 'frames') ? 'live' : model ? 'frames' : null))
  const pick = (v: View3d) => (saveView(v), setView(v))
  const dot = (s: UnitStatus) => (view === 'live' || stills ? MODEL_COLOR[s] : STATUS[s].color) // the legend matches the model
  const [params, setParams] = useSearchParams()
  const units = useMemo(() => new Map(page.units.map((u) => [u.code, u])), [page.units])
  const buildings = useMemo(() => new Map(page.buildings.map((b) => [b.code, b])), [page.buildings])
  const phases = useMemo(() => new Map(project.phases.map((p) => [p.code, p])), [project.phases])
  const types = useMemo(() => [...new Map(page.units.map((u) => [u.unit_type, u.type_ar])).entries()], [page.units])

  const [filters, setFilters] = useState<Filters>({ status: new Set(['available']), types: new Set(), phases: new Set() })
  const shown = useCallback(
    (u: ProjectUnit) =>
      filters.status.has(u.status) &&
      (!filters.types.size || filters.types.has(u.unit_type)) &&
      (!filters.phases.size || filters.phases.has(buildings.get(u.building)?.phase ?? '')),
    [filters, buildings],
  )

  const unitCode = params.get('unit')?.toUpperCase() ?? null
  const unit = unitCode && units.has(unitCode) ? unitCode : null
  const buildingParam = params.get('building')?.toUpperCase() ?? null
  const building = unit ? units.get(unit)!.building : buildingParam && buildings.has(buildingParam) ? buildingParam : null

  const [hoverBuilding, setHoverBuilding] = useState<string | null>(null)
  const [hoverUnit, setHoverUnit] = useState<string | null>(null)
  const [frame, setFrame] = useState(0)
  const [loaded, setLoaded] = useState(0)
  const [playing, setPlaying] = useState(() => !unit && !stills) // a link to a unit opens still, turned to it
  const orbit = useRef<OrbitHandle>(null)
  const liveRef = useRef<LiveHandle>(null)
  const stageRef = useRef<HTMLDivElement>(null)

  const choose = useCallback(
    (next: { unit?: string | null; building?: string | null }) => {
      setParams(
        (p) => {
          const q = new URLSearchParams(p)
          q.delete('unit')
          q.delete('building')
          if (next.unit) q.set('unit', next.unit)
          else if (next.building) q.set('building', next.building)
          return q
        },
        { replace: true },
      )
    },
    [setParams],
  )

  // where a unit is seen best; a building: the frame most of its units are seen best in
  const bestOf = useCallback(
    (u: string): number | null => {
      if (!model) return null
      const spot = model.spots[u]
      if (spot?.best) return spot.best - 1
      const b = units.get(u)?.building
      const votes = new Map<number, number>()
      for (const s of Object.values(model.spots)) if (s.building === b && s.best) votes.set(s.best, (votes.get(s.best) ?? 0) + 1)
      const top = [...votes.entries()].sort((a, c) => c[1] - a[1])[0]
      return top ? top[0] - 1 : null
    },
    [model, units],
  )

  // a unit chosen (also from the link of its own page): turn to it
  // a building: the frame that shows it biggest, clear of the side panel
  const buildingBest = useMemo(() => (model ? bestFrames(model) : new Map<string, number>()), [model])
  // chosen: turn to where it shows (the frame on screen if it already does, clear of the panel), then fly in on it
  const turnedFor = useRef<string | null>(null)
  useEffect(() => {
    if (view !== 'frames') return void (turnedFor.current = null) // the live model flies by itself
    const key = unit ?? (building ? `b:${building}` : null)
    const was = turnedFor.current
    turnedFor.current = key
    if (!key) {
      if (was) orbit.current?.reset() // the panel closed: back out to the whole project
      return
    }
    if (key === was || !model) return
    const here = String(frame + 1)
    let target: number | null = null
    if (unit) {
      const at = model.spots[unit]?.at[here]
      const own = (stills || units.get(unit)?.building === 'T') && (model.shapes[here] ?? []).some((sh) => sh.unit === unit)
      const best = bestOf(unit)
      // on the stills: stay on this one only if the unit shows here about as well as in its best (else a sliver)
      const fine = !stills || best === null || unitArea(model, unit, frame) >= 0.8 * unitArea(model, unit, best)
      target = ((at && clearOfPanel(at[0])) || own) && fine ? frame : best
    } else {
      const shape = (model.shapes[here] ?? []).find((sh) => (building === 'T' ? sh.id === 'T' || sh.unit !== null : sh.id === building))
      target = shape && clearOfPanel(shape.top[0]) ? frame : (buildingBest.get(building!) ?? null)
    }
    if (target === null) return
    const f = target
    orbit.current?.goTo(f, () => {
      const rect = unit ? unitRect(model, unit, f) : buildingRect(model, building!, f)
      if (rect) orbit.current?.focus(rect, freeArea(stageRef.current?.clientHeight), unit ? { fill: stills ? 0.5 : 0.35, most: 2.4 } : { fill: 0.78 })
    })
  }, [unit, building, bestOf, buildingBest, model, frame, units, view, stills])

  // on the live model: the filters' units — a chosen building shows all of its own, so its floors read at a glance
  const liveShown = useCallback(
    (c: string) => {
      const u = units.get(c)
      return !!u && (building ? u.building === building : shown(u))
    },
    [units, building, shown],
  )

  const located = view === 'live' || !!(unit && model?.spots[unit]?.at[String(frame + 1)])
  const panelOpen = !!(unit || building)
  const status = (s: UnitStatus) =>
    setFilters((f) => {
      const next = new Set(f.status)
      if (next.has(s)) next.delete(s)
      else next.add(s)
      return { ...f, status: next.size ? next : f.status }
    })
  const toggle = (key: 'types' | 'phases', v: string) =>
    setFilters((f) => {
      const next = new Set(f[key])
      if (next.has(v)) next.delete(v)
      else next.add(v)
      return { ...f, [key]: next }
    })

  const fullscreen = () => {
    const el = stageRef.current
    if (!el) return
    if (document.fullscreenElement) void document.exitFullscreen?.()
    else void el.requestFullscreen?.()
  }

  const matchCount = page.units.filter(shown).length

  return (
    <div>
      <section ref={stageRef} aria-label={`${project.name_ar} 3D`} className={cx('relative overflow-hidden bg-ink', view ? FULL : 'min-h-[420px]')}>
        {view === 'live' && live ? (
          <LiveStage
            ref={liveRef}
            base={live.base_url}
            label={`موديل ${project.name_ar} الحي: اسحب علشان تلف، والعجلة أو صباعين علشان تقرّب، والأسهم علشان تتحرك`}
            units={units}
            show={liveShown}
            unit={unit}
            building={building}
            onUnit={(u) => units.has(u) && choose({ unit: u })}
            onBuilding={(b) => buildings.has(b) && choose({ building: b })}
            onHome={() => choose({})}
            onFail={() => setView(model ? 'frames' : null)}
            onFullscreen={fullscreen}
            onFrames={model ? () => pick('frames') : null}
            inset={panelOpen ? panelCover() : NO_COVER}
            className="absolute inset-0"
          />
        ) : view === 'frames' && model && stills ? (
          <Stills
            ref={orbit}
            frames={model.frames}
            aspect={model.aspect}
            start={unit ? (bestOf(unit) ?? 0) : 0}
            label={`صور ${project.name_ar} من فوق: اسحب علشان تتحرك، والعجلة أو صباعين علشان تقرّب، والأسهم علشان تغيّر المنظر`}
            className="absolute inset-0"
            onFrame={setFrame}
            onLoaded={setLoaded}
          >
            {(v) => (
              <StillsLayer
                view={v}
                model={model}
                units={units}
                buildings={buildings}
                phases={phases}
                shown={shown}
                building={building}
                unit={unit}
                hoverBuilding={hoverBuilding}
                hoverUnit={hoverUnit}
                onHoverBuilding={setHoverBuilding}
                onHoverUnit={setHoverUnit}
                onBuilding={(b) => choose({ building: b })}
                onUnit={(u) => choose({ unit: u })}
              />
            )}
          </Stills>
        ) : view === 'frames' && model ? (
          <Orbit
            ref={orbit}
            frames={model.frames}
            aspect={model.aspect}
            spinning={playing}
            onTouched={() => setPlaying(false)}
            label={`موديل ${project.name_ar}: اسحب علشان تلفه، والعجلة أو صباعين علشان تقرّب`}
            className="absolute inset-0"
            onFrame={setFrame}
            onLoaded={setLoaded}
          >
            {(view) => (
              <ModelLayer
                view={view}
                model={model}
                units={units}
                buildings={buildings}
                phases={phases}
                shown={shown}
                building={building}
                unit={unit}
                hoverBuilding={hoverBuilding}
                hoverUnit={hoverUnit}
                onHoverBuilding={setHoverBuilding}
                onHoverUnit={setHoverUnit}
                onBuilding={(b) => (setPlaying(false), choose({ building: b }))}
                onUnit={(u) => (setPlaying(false), choose({ unit: u }))}
              />
            )}
          </Orbit>
        ) : (
          <div aria-hidden className="absolute inset-0 bg-[radial-gradient(80%_100%_at_70%_0%,rgb(212_162_108/0.18),transparent_60%)]" />
        )}

        {/* the edges darken a little so the panels read over any frame */}
        <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-40 bg-linear-to-b from-ink/75 to-transparent" />
        <div aria-hidden className="pointer-events-none absolute inset-x-0 bottom-0 h-36 bg-linear-to-t from-ink/80 to-transparent" />

        {/* the project */}
        <div className={cx('absolute start-4 top-4 max-w-[min(420px,calc(100%-2rem))] sm:start-6 sm:top-6', panelOpen && 'max-lg:hidden')}>
          <Link to="/projects" className="inline-flex items-center gap-1 text-[12.5px] text-soft hover:text-cream">
            <Icon name="chevronStart" size={14} />
            كل المشاريع
          </Link>
          <h1 className="mt-2 font-kufi text-[30px] leading-tight font-bold drop-shadow-[0_2px_12px_rgb(0_0_0/0.6)] sm:text-[40px]">{project.name_ar}</h1>
          <p className="mt-1 text-[14px] text-soft drop-shadow-[0_1px_8px_rgb(0_0_0/0.8)]">
            {project.location_ar}
            {project.total_area_feddan ? ` · ${project.total_area_feddan} فدان` : ''}
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {STATUSES.map((s) => (
              <span key={s} className="flex items-center gap-1.5 rounded-full border border-cream/15 bg-ink/60 px-2.5 py-1 text-[12.5px] backdrop-blur-md">
                <span className="size-2 rounded-full" style={{ background: dot(s) }} />
                <b className="tabular-nums">{project.counts[s]}</b> {STATUS[s].plural}
              </span>
            ))}
          </div>
          {!view && <NoModel />}
        </div>

        {view && (
          <>
            {/* the filters */}
            <div className={cx('absolute top-4 end-4 flex max-w-[calc(100%-2rem)] flex-col items-end gap-2 sm:top-6 sm:end-6', 'max-lg:top-auto max-lg:end-auto max-lg:start-4 max-lg:bottom-20 max-lg:items-start', panelOpen && 'max-lg:hidden')}>
              <ChipRow label="الحالة">
                {STATUSES.map((s) => (
                  <Chip key={s} on={filters.status.has(s)} onClick={() => status(s)}>
                    <span className="size-2 rounded-full" style={{ background: dot(s) }} />
                    {STATUS[s].plural}
                  </Chip>
                ))}
              </ChipRow>
              <ChipRow label="النوع" wide>
                {types.map(([t, ar]) => (
                  <Chip key={t} on={filters.types.has(t)} onClick={() => toggle('types', t)}>
                    {ar}
                  </Chip>
                ))}
              </ChipRow>
              {project.phases.length > 1 && (
                <ChipRow label="المرحلة" wide>
                  {project.phases.map((ph) => (
                    <Chip key={ph.code} on={filters.phases.has(ph.code)} onClick={() => toggle('phases', ph.code)}>
                      {ph.name_ar.replace('المرحلة ', '')}
                    </Chip>
                  ))}
                </ChipRow>
              )}
              <p className="rounded-full bg-ink/60 px-3 py-1 text-[12.5px] text-soft backdrop-blur-md max-lg:hidden" aria-live="polite">
                {matchCount} وحدة تناسب اختيارك
              </p>
            </div>
          </>
        )}

        {view === 'frames' && stills && model && (
          <>
            {/* the views and the controls */}
            <div className={cx('absolute bottom-4 left-1/2 flex max-w-[calc(100%-1rem)] -translate-x-1/2 items-end gap-2 sm:bottom-6', panelOpen && 'max-lg:hidden')}>
              {model.frames.length > 1 && (
                <div role="group" aria-label="المناظر" className="flex gap-1.5 rounded-2xl border border-cream/15 bg-ink/70 p-1.5 shadow-[0_12px_40px_-16px_rgb(0_0_0/0.9)] backdrop-blur-xl">
                  {model.frames.map((f, i) => (
                    <button
                      key={f.sm}
                      type="button"
                      aria-label={`المنظر ${i + 1}`}
                      aria-pressed={i === frame}
                      onClick={() => orbit.current?.goTo(i)}
                      className={cx('relative h-10 w-[58px] cursor-pointer overflow-hidden rounded-lg ring-2 transition sm:h-14 sm:w-[100px] sm:rounded-xl', i === frame ? 'ring-bronze' : 'opacity-70 ring-transparent hover:opacity-100')}
                    >
                      <img src={f.sm} alt="" className="size-full object-cover" loading="lazy" />
                      <span className="absolute start-1.5 bottom-1 rounded bg-ink/70 px-1 text-[10.5px] text-cream">{i + 1}</span>
                    </button>
                  ))}
                </div>
              )}
              <div className="flex items-center gap-1 rounded-2xl border border-cream/15 bg-ink/70 p-1.5 shadow-[0_12px_40px_-16px_rgb(0_0_0/0.9)] backdrop-blur-xl">
                <Ctl icon="minus" label="بعّد" onClick={() => orbit.current?.zoomBy(1 / 1.5)} />
                <Ctl icon="plus" label="قرّب" onClick={() => orbit.current?.zoomBy(1.5)} />
                <span className="max-sm:hidden">
                  <Ctl icon="refresh" label="رجّع الصورة كلها" onClick={() => (orbit.current?.reset(), choose({}))} />
                </span>
                <span className="max-sm:hidden">
                  <Ctl icon="expand" label="ملء الشاشة" onClick={fullscreen} />
                </span>
              </div>
            </div>

            {/* the live model, beside the stills */}
            {runs && (
              <button
                type="button"
                onClick={() => pick('live')}
                className={cx('absolute end-4 bottom-24 flex h-11 cursor-pointer items-center gap-2 rounded-2xl border border-bronze/40 bg-ink/75 px-4 text-[13.5px] font-medium text-cream shadow-[0_12px_40px_-16px_rgb(0_0_0/0.9)] backdrop-blur-xl transition hover:border-bronze hover:bg-bronze/15 sm:end-6 sm:bottom-6', panelOpen && 'max-lg:hidden')}
              >
                <Icon name="cube" size={18} className="text-bronze" />
                جولة حرة 3D
              </button>
            )}

            <div className="pointer-events-none absolute start-6 bottom-6 hidden flex-col items-start gap-2 xl:flex">
              {loaded < 1 && (
                <div className="w-44 rounded-full bg-ink/60 p-1 backdrop-blur-md" role="progressbar" aria-label="تحميل الصور" aria-valuenow={Math.round(loaded * 100)}>
                  <div className="h-1 rounded-full bg-bronze transition-[width]" style={{ width: `${Math.max(6, loaded * 100)}%` }} />
                </div>
              )}
              <p className="rounded-full bg-ink/55 px-3 py-1 text-[12px] text-muted backdrop-blur-md">اسحب علشان تتحرك · العجلة علشان تقرّب · دوس على أي وحدة</p>
            </div>
          </>
        )}

        {view === 'frames' && !stills && (
          <>

            {/* the controls */}
            <div className="absolute bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-1 rounded-2xl border border-cream/15 bg-ink/70 p-1.5 shadow-[0_12px_40px_-16px_rgb(0_0_0/0.9)] backdrop-blur-xl sm:bottom-6">
              <Ctl icon="chevronStart" label="لف يمين" onClick={() => (setPlaying(false), orbit.current?.turn(-3))} />
              <Ctl
                icon={playing ? 'pause' : 'orbit'}
                label={playing ? 'وقّف اللفة' : 'لف لوحده'}
                onClick={() => setPlaying((on) => !on)}
              />
              <Ctl icon="chevronEnd" label="لف شمال" onClick={() => (setPlaying(false), orbit.current?.turn(3))} />
              <span className="mx-1 h-6 w-px bg-cream/15" />
              <Ctl icon="minus" label="بعّد" onClick={() => orbit.current?.zoomBy(1 / 1.3)} />
              <Ctl icon="plus" label="قرّب" onClick={() => orbit.current?.zoomBy(1.3)} />
              <Ctl icon="refresh" label="رجّع الموديل لأوله" onClick={() => (orbit.current?.reset(), choose({}))} />
              {runs && <Ctl icon="cube" label="افتح الموديل الحي" onClick={() => pick('live')} />}
              <span className="mx-1 h-6 w-px bg-cream/15 max-sm:hidden" />
              <span className="max-sm:hidden">
                <Ctl icon="expand" label="ملء الشاشة" onClick={fullscreen} />
              </span>
            </div>

            {/* the colours' key + loading */}
            <div className="pointer-events-none absolute end-6 bottom-6 hidden flex-col items-end gap-2 lg:flex">
              {loaded < 1 && (
                <div className="w-44 rounded-full bg-ink/60 p-1 backdrop-blur-md" role="progressbar" aria-label="تحميل الموديل" aria-valuenow={Math.round(loaded * 100)}>
                  <div className="h-1 rounded-full bg-bronze transition-[width]" style={{ width: `${Math.max(6, loaded * 100)}%` }} />
                </div>
              )}
              <p className="rounded-full bg-ink/55 px-3 py-1 text-[12px] text-muted backdrop-blur-md">اسحب علشان تلف · العجلة علشان تقرّب · دوس على أي عمارة</p>
            </div>
          </>
        )}

        {/* the side panel */}
        {panelOpen && (
          <aside
            aria-label={unit ? `الوحدة ${unit}` : `${buildings.get(building!)?.label_ar}`}
            className="absolute inset-x-2 bottom-2 z-20 max-h-[62%] animate-rise overflow-y-auto rounded-3xl border border-line-strong bg-ink/90 p-5 shadow-[0_30px_80px_-30px_rgb(0_0_0/0.95)] backdrop-blur-2xl sm:p-6 lg:inset-x-auto lg:start-6 lg:top-6 lg:bottom-6 lg:max-h-none lg:w-[400px]"
          >
            <div className="mb-4 flex items-center justify-between">
              {unit && building ? (
                <button type="button" onClick={() => choose({ building })} className="flex items-center gap-1 text-[13px] text-soft hover:text-cream">
                  <Icon name="chevronStart" size={15} />
                  {buildings.get(building)?.label_ar}
                </button>
              ) : (
                <span className="text-[13px] text-muted">{project.name_ar}</span>
              )}
              <button type="button" onClick={() => choose({})} aria-label="اقفل" className="grid size-9 place-items-center rounded-full hover:bg-cream/8">
                <Icon name="close" />
              </button>
            </div>
            {unit ? (
              <UnitPanel
                unit={units.get(unit)!}
                projectCode={project.code}
                located={located}
                onLocate={
                  view === 'live'
                    ? () => liveRef.current?.flyToUnit(unit)
                    : stills && runs && !model?.spots[unit]?.best
                      ? () => pick('live') // in no still: the live model flies to it
                      : bestOf(unit) !== null
                      ? () => (setPlaying(false), orbit.current?.goTo(bestOf(unit)!))
                      : null
                }
              />
            ) : (
              <BuildingPanel
                building={buildings.get(building!)!}
                phase={phases.get(buildings.get(building!)!.phase)}
                units={page.units.filter((u) => u.building === building)}
                shown={shown}
                hoverUnit={hoverUnit}
                onHoverUnit={setHoverUnit}
                onUnit={(u) => choose({ unit: u })}
              />
            )}
          </aside>
        )}
      </section>

      <Overview page={page} onBuilding={(b) => (choose({ building: b }), stageRef.current?.scrollIntoView({ behavior: 'smooth' }))} />
    </div>
  )
}

/** A row of filters; `wide`: only on wide screens (a phone keeps the status row and the model's room). */
function ChipRow({ label, wide = false, children }: { label: string; wide?: boolean; children: ReactNode }) {
  return (
    <div role="group" aria-label={label} className={cx('flex max-w-full gap-1.5 overflow-x-auto rounded-full border border-cream/12 bg-ink/60 p-1 backdrop-blur-md [scrollbar-width:none]', wide && 'max-lg:hidden')}>
      {children}
    </div>
  )
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={cx(
        'flex shrink-0 cursor-pointer items-center gap-1.5 rounded-full px-3 py-1.5 text-[12.5px] whitespace-nowrap transition',
        on ? 'bg-cream text-ink' : 'text-soft hover:bg-cream/10 hover:text-cream',
      )}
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

function NoModel() {
  return (
    <p className="mt-4 max-w-sm rounded-2xl border border-line bg-ink/60 px-4 py-3 text-[13.5px] leading-6 text-soft backdrop-blur-md">
      الموديل 3D للمشروع ده لسه بيتجهز. تقدر تشوف مراحله وعماراته تحت، وكل وحداته المتاحة.
    </p>
  )
}

/** Under the model: the phases and the buildings — the same numbers, for reading and for scrolling. */
function Overview({ page, onBuilding }: { page: Page; onBuilding: (b: string) => void }) {
  const { project } = page
  return (
    <div className="mx-auto max-w-[1440px] px-4 pt-16 pb-20 sm:px-8 lg:px-12">
      <Reveal>
        <p className="flex items-center gap-2 text-[13px] font-medium text-bronze">
          <span className="h-px w-6 bg-bronze/60" />
          مراحل المشروع
        </p>
        <h2 className="mt-3 font-kufi text-[26px] font-bold sm:text-[32px]">
          {project.phases.length === 1 ? 'مرحلة واحدة' : `${project.phases.length} مراحل`}، آخر استلام {monthYear(lastDelivery(project.phases))}
        </h2>
        <div className="mt-8 grid gap-4 md:grid-cols-3">
          {project.phases.map((ph) => (
            <div key={ph.code} className="rounded-2xl border border-line bg-card p-6">
              <p className="text-[13px] text-bronze">{ph.construction_ar}</p>
              <p className="mt-1 text-lg font-semibold">{ph.name_ar}</p>
              <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-cream/8">
                <div className="h-full rounded-full bg-linear-to-l from-bronze to-bronze-deep" style={{ width: `${ph.construction_pct}%` }} />
              </div>
              <p className="mt-2 flex justify-between text-[13px] text-muted">
                <span>تنفيذ {ph.construction_pct}%</span>
                <span>الاستلام {monthYear(ph.delivery)}</span>
              </p>
              <p className="mt-4 text-[13.5px] text-soft">
                <b className="text-ok-text">{ph.counts.available}</b> متاح من {ph.counts.total} · اتحجز واتباع {taken(ph.counts)}%
              </p>
            </div>
          ))}
        </div>
      </Reveal>

      <Reveal className="mt-16">
        <p className="flex items-center gap-2 text-[13px] font-medium text-bronze">
          <span className="h-px w-6 bg-bronze/60" />
          العماير
        </p>
        <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {page.buildings.map((b) => (
            <button
              key={b.code}
              type="button"
              onClick={() => onBuilding(b.code)}
              className="group cursor-pointer rounded-2xl border border-line bg-card p-5 text-start transition hover:-translate-y-0.5 hover:border-bronze/40"
            >
              <span className="flex items-center justify-between">
                <span className="font-kufi text-lg font-bold">{b.label_ar}</span>
                <span className="text-[12px] text-muted">{project.phases.find((p) => p.code === b.phase)?.name_ar}</span>
              </span>
              <span className="mt-3 flex h-1.5 overflow-hidden rounded-full bg-cream/8">
                {STATUSES.map((k) => (
                  <span key={k} style={{ width: `${(b.counts[k] / Math.max(1, b.counts.total)) * 100}%`, background: STATUS[k].color }} />
                ))}
              </span>
              <span className="mt-2 block text-[13px] text-soft">
                {b.counts.available} متاح من {b.counts.total}
                {b.price_from ? ` · من ${millions(b.price_from)}` : ''}
              </span>
              <span className="mt-3 flex items-center gap-1 text-[13px] text-bronze">
                شوفها على الموديل
                <Icon name="chevronEnd" size={14} className="transition group-hover:-translate-x-1" />
              </span>
            </button>
          ))}
        </div>
        {project.price_from ? (
          <p className="mt-8 text-[14px] text-soft">
            أقل سعر متاح في المشروع: <b className="text-cream">{money(project.price_from)} جنيه</b> ·{' '}
            <Link to={`/units?project=${project.code}`} className="text-bronze hover:underline">
              كل الوحدات المتاحة
            </Link>
          </p>
        ) : null}
      </Reveal>
    </div>
  )
}

const lastDelivery = (phases: { delivery: string }[]) => phases.map((p) => p.delivery).sort().at(-1) ?? ''

/** On a wide screen the side panel covers the reading start (the right): is this x (0–1) left of it? */
const clearOfPanel = (x: number) => typeof window === 'undefined' || window.innerWidth < 1024 || x < 1 - 460 / window.innerWidth

/** Each building's best frame: its outline biggest, its roof clear of the side panel (townhouses together: "T"). */
function bestFrames(model: ProjectModel): Map<string, number> {
  const best = new Map<string, [number, number]>()
  for (const [f, shapes] of Object.entries(model.shapes)) {
    const per = new Map<string, number>()
    for (const sh of shapes) {
      const id = model.mode === 'views' || sh.unit === null ? sh.id : 'T'
      let area = 0
      for (const poly of sh.polys) {
        for (let i = 0; i < poly.length; i++) {
          const [x1, y1] = poly[i]!
          const [x2, y2] = poly[(i + 1) % poly.length]!
          area += x1 * y2 - x2 * y1
        }
      }
      const away = Math.abs(sh.top[0] - 0.4)
      per.set(id, (per.get(id) ?? 0) + (Math.abs(area) / 2) * (1 - Math.min(0.9, away * 1.6)))
    }
    for (const [id, score] of per) if (!best.has(id) || score > best.get(id)![1]) best.set(id, [Number(f) - 1, score])
  }
  return new Map([...best].map(([id, [f]]) => [id, f]))
}

const NO_COVER = { right: 0, bottom: 0 }
/** What the open panel covers on the live model: the side card on a wide screen, the sheet below on a phone. */
function panelCover() {
  const f = freeArea()
  return typeof window !== 'undefined' && window.innerWidth >= 1024 ? { right: f.right, bottom: 0 } : { right: 0, bottom: f.bottom }
}

/** The stage the side panel leaves free: on a wide screen the panel is on the right; on a phone it is a sheet below
 * (at most 62% of the stage, whose height is `stage` when known). */
function freeArea(stage?: number): Insets {
  if (typeof window === 'undefined' || window.innerWidth >= 1024) return { top: 90, right: 460, bottom: 90, left: 24 }
  return { top: 16, right: 8, bottom: Math.round((stage ?? window.innerHeight) * 0.62), left: 8 }
}

function bounds(polys: [number, number][][]): Rect {
  const xs = polys.flat().map((p) => p[0])
  const ys = polys.flat().map((p) => p[1])
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]
}

/** A building's outline in a frame (the townhouses: all of them together). */
function buildingRect(model: ProjectModel, building: string, frame: number): Rect | null {
  const shapes = (model.shapes[String(frame + 1)] ?? []).filter((sh) => (building === 'T' && model.mode !== 'views' ? sh.unit !== null : sh.id === building))
  return shapes.length ? bounds(shapes.flatMap((sh) => sh.polys)) : null
}

/** How big a unit's outline is in a frame (0 where it doesn't show). */
function unitArea(model: ProjectModel, unit: string, frame: number): number {
  const own = (model.shapes[String(frame + 1)] ?? []).find((sh) => sh.unit === unit)
  let a = 0
  for (const poly of own?.polys ?? [])
    for (let i = 0; i < poly.length; i++) {
      const [x1, y1] = poly[i]!
      const [x2, y2] = poly[(i + 1) % poly.length]!
      a += x1 * y2 - x2 * y1
    }
  return Math.abs(a) / 2
}

/** Round a unit in a frame: its townhouse's outline, or a flat's point with its neighbours around it. */
function unitRect(model: ProjectModel, unit: string, frame: number): Rect | null {
  const own = (model.shapes[String(frame + 1)] ?? []).find((sh) => sh.unit === unit)
  if (own && model.mode === 'views') {
    const [x0, y0, x1, y1] = bounds(own.polys) // a flat on a still: with a little of its building around it
    return [x0 - 0.03, y0 - 0.035, x1 + 0.03, y1 + 0.035]
  }
  if (own) return bounds(own.polys)
  const at = model.spots[unit]?.at[String(frame + 1)]
  return at ? [at[0] - 0.05, at[1] - 0.06, at[0] + 0.05, at[1] + 0.06] : null
}
