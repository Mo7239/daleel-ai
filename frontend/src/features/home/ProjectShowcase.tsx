// The home page's 3D moment (batch M1): the first project with a model, turning once round while the page scrolls past
// it. The picture stays put (sticky) as the words beside it walk through the project: what it is, each phase (its
// state, delivery and what is left — from the database), and the way in: "استكشف المشروع 3D".
// People who asked their system for less motion get the picture still and every stage at once.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'

import { useSession } from '@/app/useSession'
import { Icon } from '@/components/ui/Icon'
import { monthYear } from '@/components/units/format'
import { millions, STATUS } from '@/features/projects/look'
import { TurnPicture } from '@/features/projects/TurnPicture'
import { masterplanApi, type ProjectCard } from '@/lib/api'
import { cx } from '@/lib/cx'

const still = () => typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

export function ProjectShowcase() {
  const { auth } = useSession()
  const api = useMemo(() => masterplanApi(auth.client), [auth.client])
  const [card, setCard] = useState<ProjectCard | null>(null)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .projects(ctrl.signal)
      .then((cards) => setCard(cards.find((c) => c.has_model && c.turn.length) ?? null))
      .catch(() => {}) // a bonus: without it the page goes on
    return () => ctrl.abort()
  }, [api])

  if (!card) return null
  return <Showcase card={card} />
}

function Showcase({ card }: { card: ProjectCard }) {
  const box = useRef<HTMLElement>(null)
  const [progress, setProgress] = useState(0)
  const [calm] = useState(still)

  useEffect(() => {
    if (calm) return
    let raf = 0
    const read = () => {
      raf = 0
      const el = box.current
      if (!el) return
      const r = el.getBoundingClientRect()
      const run = Math.max(1, r.height - window.innerHeight)
      setProgress(Math.min(1, Math.max(0, -r.top / run)))
    }
    const onScroll = () => {
      if (!raf) raf = requestAnimationFrame(read)
    }
    read()
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll)
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', onScroll)
      cancelAnimationFrame(raf)
    }
  }, [calm])

  // the stages: the project, each phase, the way in
  const stages = 2 + card.phases.length
  const stage = Math.min(stages - 1, Math.floor(progress * stages * 0.999))
  const c = card.counts

  return (
    <section ref={box} aria-labelledby="showcase-title" className={cx('relative mt-24', calm ? '' : 'h-[260vh] max-sm:h-[220vh]')}>
      <div className={cx('overflow-hidden rounded-3xl border border-line bg-ink', !calm && 'sticky top-[calc(var(--header-h,73px)+12px)] h-[calc(100dvh-var(--header-h,73px)-24px)]', calm && 'aspect-video')}>
        <TurnPicture frames={card.turn} alt={`${card.name_ar}، المشروع من فوق`} frame={progress * (card.turn.length - 1)} large className="absolute inset-0 size-full" />
        <div aria-hidden className="pointer-events-none absolute inset-0 bg-linear-to-l from-ink/85 via-ink/30 to-transparent max-md:bg-linear-to-t max-md:from-ink/90 max-md:via-ink/25" />

        <span className="absolute end-5 top-5 flex items-center gap-1.5 rounded-full border border-cream/20 bg-ink/60 px-3 py-1 text-[12.5px] backdrop-blur-md">
          <Icon name="cube" size={15} className="text-bronze" />
          موديل 3D
        </span>

        {/* where the scroll is */}
        <ol aria-hidden className="absolute end-5 top-1/2 hidden -translate-y-1/2 flex-col gap-2 md:flex">
          {Array.from({ length: stages }, (_, i) => (
            <li key={i} className={cx('h-6 w-1 rounded-full transition', i === stage ? 'bg-bronze' : 'bg-cream/20')} />
          ))}
        </ol>

        <div className={cx('absolute inset-x-5 bottom-6 md:inset-x-auto md:start-10 md:top-1/2 md:bottom-auto md:w-[min(440px,40%)] md:-translate-y-1/2', !calm && 'grid items-end md:items-center')}>
          <Stage on={calm || stage === 0} calm={calm}>
            <p className="flex items-center gap-2 text-[13px] font-medium text-bronze">
              <span className="h-px w-6 bg-bronze/60" />
              جديد في دليل: المشاريع 3D
            </p>
            <h2 id="showcase-title" className="mt-3 font-kufi text-[30px] leading-tight font-bold sm:text-[44px]">
              {card.name_ar}
            </h2>
            <p className="mt-2 text-[15px] text-soft">
              {card.location_ar}
              {card.total_area_feddan ? ` · ${card.total_area_feddan} فدان` : ''}
            </p>
            <p className="mt-4 text-[15px] leading-7 text-soft">كمّل scroll وشوف المشروع بيلف قدامك، مرحلة مرحلة.</p>
          </Stage>
          {card.phases.map((p, i) => (
            <Stage key={p.code} on={calm || stage === i + 1} calm={calm}>
              <p className="text-[13px] text-bronze">{p.construction_ar}</p>
              <h3 className="mt-2 font-kufi text-[28px] font-bold sm:text-[36px]">{p.name_ar}</h3>
              <div className="mt-4 h-1.5 max-w-xs overflow-hidden rounded-full bg-cream/10">
                <div className="h-full rounded-full bg-linear-to-l from-bronze to-bronze-deep" style={{ width: `${p.construction_pct}%` }} />
              </div>
              <p className="mt-2 text-[14px] text-soft">
                تنفيذ {p.construction_pct}% · الاستلام {monthYear(p.delivery)}
              </p>
              <p className="mt-3 flex items-center gap-2 text-[15px]">
                <span className="size-2 rounded-full" style={{ background: STATUS.available.color }} />
                <b className="tabular-nums">{p.counts.available}</b> وحدة متاحة من {p.counts.total}
              </p>
            </Stage>
          ))}
          <Stage on={calm || stage === stages - 1} calm={calm}>
            <h3 className="font-kufi text-[28px] leading-tight font-bold sm:text-[36px]">كل وحدة في مكانها الحقيقي</h3>
            <p className="mt-3 text-[15px] leading-7 text-soft">
              لف المشروع، دوس على أي عمارة تشوف أدوارها، واختار وحدتك: <b className="text-ok-text">{c.available}</b> متاحة دلوقتي
              {card.price_from ? ` من ${millions(card.price_from)} جنيه` : ''}.
            </p>
            <div className="mt-6 flex flex-wrap gap-3">
              <Link
                to={`/projects/${card.code}`}
                className="flex h-12 items-center gap-2 rounded-[14px] bg-linear-to-b from-bronze to-bronze-deep px-6 font-semibold text-on-bronze shadow-[0_10px_40px_-12px_rgb(212_162_108/0.55)] hover:brightness-110"
              >
                <Icon name="cube" size={18} />
                استكشف المشروع 3D
              </Link>
              <Link to="/projects" className="flex h-12 items-center rounded-[14px] border border-line-strong bg-ink/40 px-6 font-semibold backdrop-blur-md hover:bg-cream/8">
                كل المشاريع
              </Link>
            </div>
          </Stage>
        </div>
      </div>
    </section>
  )
}

function Stage({ on, calm, children }: { on: boolean; calm: boolean; children: React.ReactNode }) {
  if (calm) return <div className="mb-6">{children}</div>
  return (
    <div
      aria-hidden={!on}
      inert={!on}
      className={cx('[grid-area:1/1] transition duration-500 ease-out', on ? 'opacity-100' : 'pointer-events-none translate-y-3 opacity-0')}
    >
      {children}
    </div>
  )
}
