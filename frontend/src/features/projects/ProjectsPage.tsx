// "المشاريع" (batch M1): every project for sale, the ones with a 3D model first. A card with a model turns under the
// pointer (moving across it turns the project round), and says what is left: متاح · محجوز · مباع, from the database.
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { order } from '@/components/ui/order'
import { Reveal } from '@/components/ui/Reveal'
import { monthYear } from '@/components/units/format'
import { isApiError, masterplanApi, type ProjectCard } from '@/lib/api'
import { cx } from '@/lib/cx'

import { millions, STATUS, STATUSES } from './look'
import { TurnPicture } from './TurnPicture'

const LOAD_FAILED = 'مقدرناش نجيب المشاريع دلوقتي.'

export function ProjectsPage() {
  const { auth } = useSession()
  const api = useMemo(() => masterplanApi(auth.client), [auth.client])
  const [cards, setCards] = useState<ProjectCard[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .projects(ctrl.signal)
      .then(setCards)
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : LOAD_FAILED))
    return () => ctrl.abort()
  }, [api, attempt])

  return (
    <div className="mx-auto max-w-[1440px] px-4 pb-20 sm:px-8 lg:px-12">
      <header className="mt-10 max-w-3xl animate-rise sm:mt-14">
        <p className="flex items-center gap-2 text-[13px] font-medium text-bronze">
          <span className="h-px w-6 bg-bronze/60" />
          المشاريع
        </p>
        <h1 className="mt-3 font-kufi text-[30px] leading-[1.3] font-bold sm:text-[42px]">اتفرج على المشروع كله قبل ما تختار وحدتك</h1>
        <p className="mt-4 text-[15px] leading-8 text-soft sm:text-base">
          موديل 3D تلفه وتقرّب منه، وكل وحدة عليه في مكانها الحقيقي: المتاح والمحجوز واللي اتباع، بالأسعار الرسمية.
        </p>
      </header>

      {error && (
        <div className="mt-10 flex flex-wrap items-center gap-3">
          <Alert className="flex-1">{error}</Alert>
          <button
            type="button"
            onClick={() => (setError(null), setAttempt((n) => n + 1))}
            className="flex h-11 cursor-pointer items-center gap-2 rounded-xl border border-line-strong px-4 text-sm hover:bg-cream/8"
          >
            <Icon name="refresh" />
            حاول تاني
          </button>
        </div>
      )}
      {!cards && !error && (
        <div className="mt-10 grid gap-6 lg:grid-cols-2" aria-busy>
          {[0, 1].map((i) => (
            <div key={i} className="aspect-[16/12] animate-pulse rounded-3xl border border-line bg-card" />
          ))}
        </div>
      )}
      {cards && cards.length === 0 && (
        <p className="mt-10 rounded-2xl border border-line bg-card px-6 py-14 text-center text-muted">لسه مفيش مشاريع معروضة.</p>
      )}
      {cards && cards.length > 0 && (
        <Reveal className={cx('mt-10 grid gap-6', cards.length > 1 && 'lg:grid-cols-2')}>
          {cards.map((c, i) => (
            <Card key={c.code} card={c} style={order(i)} wide={cards.length === 1} />
          ))}
        </Reveal>
      )}
    </div>
  )
}

function Card({ card, style, wide }: { card: ProjectCard; style?: React.CSSProperties; wide: boolean }) {
  const c = card.counts
  const last = card.phases.map((p) => p.delivery).sort()
  return (
    <Link
      to={`/projects/${card.code}`}
      style={style}
      className={cx('reveal-item group flex flex-col overflow-hidden rounded-3xl border border-line bg-card transition hover:-translate-y-0.5 hover:border-bronze/40', wide && 'lg:flex-row')}
    >
      <div className={cx('relative aspect-video overflow-hidden bg-surface', wide && 'lg:aspect-auto lg:min-h-[460px] lg:w-[62%]')}>
        {card.has_model ? (
          <TurnPicture frames={card.turn} alt={`${card.name_ar} من فوق`} className="absolute inset-0 size-full transition duration-700 group-hover:scale-[1.03]" />
        ) : (
          <div aria-hidden className="absolute inset-0 grid place-items-center bg-[radial-gradient(70%_90%_at_70%_10%,rgb(212_162_108/0.2),transparent_65%)]">
            <Icon name="building" size={56} className="text-bronze/50" />
          </div>
        )}
        <div aria-hidden className="pointer-events-none absolute inset-0 bg-linear-to-t from-ink/80 via-transparent to-transparent" />
        {(card.has_model || card.has_live) && (
          <span className="absolute start-4 top-4 flex items-center gap-1.5 rounded-full border border-cream/20 bg-ink/65 px-3 py-1 text-[12.5px] backdrop-blur-md">
            <Icon name="cube" size={15} className="text-bronze" />
            {card.has_live ? 'موديل 3D حي' : 'موديل 3D'}
          </span>
        )}
        {card.has_model && (
          <span className="absolute end-4 top-4 hidden items-center gap-1 rounded-full bg-ink/55 px-2.5 py-1 text-[11.5px] text-soft backdrop-blur-md sm:flex">
            <Icon name="orbit" size={14} />
            حرّك الماوس عليه
          </span>
        )}
        <div className="absolute inset-x-5 bottom-4">
          <p className="font-kufi text-[28px] leading-tight font-bold sm:text-[32px]">{card.name_ar}</p>
          <p className="mt-0.5 text-[13.5px] text-soft">
            {card.location_ar}
            {card.total_area_feddan ? ` · ${card.total_area_feddan} فدان` : ''}
          </p>
        </div>
      </div>
      <div className={cx('flex flex-1 flex-col gap-4 p-5 sm:p-6', wide && 'lg:p-8')}>
        <div>
          <div className="flex h-2 overflow-hidden rounded-full bg-cream/8" aria-hidden>
            {STATUSES.map((k) => (
              <span key={k} style={{ width: `${(c[k] / Math.max(1, c.total)) * 100}%`, background: STATUS[k].color }} />
            ))}
          </div>
          <p className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-muted">
            {STATUSES.map((k) => (
              <span key={k} className="flex items-center gap-1.5">
                <span className="size-2 rounded-full" style={{ background: STATUS[k].color }} />
                <b className="text-cream tabular-nums">{c[k]}</b> {STATUS[k].plural}
              </span>
            ))}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {card.phases.map((p) => (
            <span key={p.code} className="rounded-full border border-line-strong px-3 py-1 text-[12.5px] text-soft">
              {p.name_ar} · {p.construction_ar}
            </span>
          ))}
        </div>
        <div className="mt-auto flex flex-wrap items-end justify-between gap-3 border-t border-line pt-4">
          <div>
            {card.price_from ? (
              <>
                <p className="text-[12px] text-faint">يبدأ من</p>
                <p className="font-kufi text-[20px] font-bold">{millions(card.price_from)} جنيه</p>
              </>
            ) : (
              <p className="text-[13px] text-muted">الأسعار بتتحدّث</p>
            )}
            {last.length > 0 && <p className="mt-0.5 text-[12px] text-faint">الاستلام من {monthYear(last[0]!)}</p>}
          </div>
          <span className="flex h-11 items-center gap-2 rounded-xl bg-linear-to-b from-bronze to-bronze-deep px-5 text-[14.5px] font-semibold text-on-bronze group-hover:brightness-110">
            {card.has_model || card.has_live ? 'استكشف المشروع 3D' : 'شوف المشروع'}
            <Icon name="chevronEnd" size={16} />
          </span>
        </div>
      </div>
    </Link>
  )
}
