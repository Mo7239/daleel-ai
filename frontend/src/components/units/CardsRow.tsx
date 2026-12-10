// A row of recommended units that scrolls sideways: the home page's rows and a unit's "وحدات شبيهة". Each card says
// why it is here; on a phone the row is swiped (one card and a bit of the next shows there is more), on a computer
// the two arrows move it a screen at a time. Cards record where they were seen (surface + position) for the
// recommender. Inside a <Reveal>, the cards rise one after another.
import { useRef } from 'react'
import { Link } from 'react-router'

import { Icon } from '@/components/ui/Icon'
import { order } from '@/components/ui/order'
import type { RecommendedCard, Surface } from '@/lib/api'

import { UnitCard, UnitCardSkeleton } from './UnitCard'

/** Input: the row's title (and a small badge beside it: the market, when the page shows more than one), its cards,
 *  where it is (for the events), and an optional "شوف الكل" link. */
export function CardsRow({ id, title, badge, note, cards, surface, more }: { id: string; title: string; badge?: string; note?: string; cards: RecommendedCard[]; surface: Surface; more?: { to: string; label?: string } }) {
  const scroller = useRef<HTMLDivElement>(null)
  // RTL: the row's end is on the left, so "the next cards" scroll to a smaller (negative) x
  const move = (towardEnd: boolean) => {
    const el = scroller.current
    if (!el) return
    el.scrollBy?.({ left: (towardEnd ? -1 : 1) * el.clientWidth * 0.9, behavior: 'smooth' })
  }
  return (
    <section aria-labelledby={id}>
      <div className="mb-4 flex items-end justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <h2 id={id} className="font-kufi text-[21px] font-bold sm:text-[23px]">
              {title}
            </h2>
            {badge && <span className="rounded-full border border-bronze/35 bg-bronze/10 px-2.5 py-0.5 text-[12px] font-medium text-bronze">{badge}</span>}
          </div>
          {note && <p className="mt-1 text-[13.5px] text-muted">{note}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {more && (
            <Link to={more.to} className="flex items-center gap-1 rounded-lg px-2 py-1.5 text-[13.5px] text-bronze hover:bg-bronze/10">
              {more.label ?? 'شوف الكل'}
              <Icon name="chevronEnd" size={15} />
            </Link>
          )}
          {cards.length > 3 && (
            <div className="hidden gap-1.5 sm:flex">
              <ArrowButton label={`${title}: اللي قبل`} icon="chevronStart" onClick={() => move(false)} />
              <ArrowButton label={`${title}: اللي بعد`} icon="chevronEnd" onClick={() => move(true)} />
            </div>
          )}
        </div>
      </div>
      <div
        ref={scroller}
        role="list"
        aria-label={title}
        className="relative -mx-4 flex snap-x snap-mandatory scroll-px-4 gap-4 overflow-x-auto px-4 pt-1 pb-3 [scrollbar-width:none] sm:-mx-8 sm:scroll-px-8 sm:px-8 lg:-mx-12 lg:scroll-px-12 lg:px-12 [&::-webkit-scrollbar]:hidden"
      >
        {cards.map((c, i) => (
          <div key={c.card.code} role="listitem" style={order(i)} className="reveal-item w-[82%] max-w-[330px] shrink-0 snap-start sm:w-[300px]">
            <UnitCard card={c.card} reason={c.reason_ar} track={{ surface, position: i, reason: c.reason_ar }} />
          </div>
        ))}
      </div>
    </section>
  )
}

function ArrowButton({ label, icon, onClick }: { label: string; icon: 'chevronStart' | 'chevronEnd'; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      className="grid size-9 cursor-pointer place-items-center rounded-full border border-line-strong text-soft transition hover:border-bronze/50 hover:text-bronze"
    >
      <Icon name={icon} size={16} />
    </button>
  )
}

/** While the rows load: two rows of grey cards (same size: nothing jumps). */
export function CardsRowSkeleton({ rows = 2 }: { rows?: number }) {
  return (
    <div aria-label="بنجهز الترشيحات" className="space-y-10">
      {Array.from({ length: rows }, (_, r) => (
        <div key={r}>
          <div className="mb-4 h-6 w-48 animate-pulse rounded bg-surface" />
          <div className="flex gap-4 overflow-hidden">
            {Array.from({ length: 4 }, (_, i) => (
              <div key={i} className="w-[82%] max-w-[330px] shrink-0 sm:w-[300px]">
                <UnitCardSkeleton />
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}
