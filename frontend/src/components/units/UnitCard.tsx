// The ONE unit card: the units page, المفضلة, and under the agent's replies in the chat. The whole card is a link to
// the unit's page; the heart (on the photo) is its own button next to the link, never inside it. Facts come from the
// API (the official price, or none when it may not be said); this only writes them.
// No price: "السعر بيتحدّث حاليًا" for an available unit, its status for a sold / reserved one (an old chat card).
// A recommended card also says why it is here (`reason`), and — with `track` — tells the API it was seen / opened.
// A flat for rent (batch R1): "8,500 ج.م / شهر", its furnishing, "متاحة من …", and its project on the photo.
// A plot (batch L1): "قطعة أرض 600 م²", the price and the price per m², its use, facades and height, its utilities.
import { useRef } from 'react'
import { Link } from 'react-router'

import { useFavorites } from '@/app/useFavorites'
import { useTracker } from '@/app/useTracker'
import { Icon } from '@/components/ui/Icon'
import type { Surface, UnitCard as Card } from '@/lib/api'
import { cx } from '@/lib/cx'

import { area, deliveryText, facadesText, floorText, isLand, isRent, money, offerText, perM2, PRICE_UPDATING, priceUnit, readyNow, statusText, unitTitle } from './format'
import { useSeen } from './useSeen'

/** Where a card is, for the events: the surface, its place there (from 0), the reason it was shown with. */
export type CardTrack = { surface: Surface; position: number; reason?: string | null }

/** Input: the card from the API. `compact` = the narrower card of the chat's row (same content, smaller type).
 *  `reason` = why it is recommended ("شقة غرفتين في حدود ميزانيتك"), written on the card. */
export function UnitCard({ card, compact = false, reason = null, track }: { card: Card; compact?: boolean; reason?: string | null; track?: CardTrack }) {
  const sold = card.status !== 'available'
  const offer = sold ? null : offerText(card)
  const rent = isRent(card)
  const land = isLand(card) ? (card.land ?? null) : null
  const badge = rent || isLand(card) ? (card.project_ar ?? card.phase_ar) : card.phase_ar // no phases to speak of
  const tracker = useTracker()
  const box = useRef<HTMLDivElement>(null)
  const where = track ? { unit_code: card.code, surface: track.surface, position: track.position, reason: track.reason ?? undefined } : null
  useSeen(box, where ? () => tracker.track({ kind: 'impression', ...where }) : null)
  return (
    <div ref={box} className="group relative transition duration-200 hover:-translate-y-0.5">
      <Link
        to={card.url}
        onClick={where ? () => tracker.track({ kind: 'click', ...where }) : undefined}
        aria-label={`${unitTitle(card)}${rent ? ' للإيجار' : ''}، ${badge}، كود ${card.code}`}
        className={cx(
          'block overflow-hidden rounded-2xl border border-line bg-card transition duration-200',
          'group-hover:border-bronze/45 group-hover:shadow-[0_18px_50px_-20px_rgb(212_162_108/0.3)]',
          'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-bronze-line',
        )}
      >
        <div className="relative aspect-[16/10] overflow-hidden bg-surface">
          {card.cover_url ? (
            <img
              src={card.cover_url}
              alt=""
              width={640}
              height={400}
              loading="lazy"
              decoding="async"
              className={cx('size-full object-cover transition duration-500 group-hover:scale-[1.03]', sold && 'grayscale')}
            />
          ) : (
            <CoverPlaceholder />
          )}
          {offer ? (
            <span className="absolute start-3 top-3 rounded-lg bg-bronze px-2.5 py-1 text-xs font-semibold text-on-bronze">{offer}</span>
          ) : (
            <span className="absolute start-3 top-3 rounded-lg border border-line-strong bg-ink/70 px-2.5 py-1 text-xs backdrop-blur-sm">
              {badge}
            </span>
          )}
          {sold && (
            <span className="absolute start-3 bottom-2.5 rounded-lg bg-late/90 px-2.5 py-1 text-xs font-semibold text-ink">
              {statusText(card)}
            </span>
          )}
          {card.photo_count > 0 && (
            <span className="absolute end-2.5 bottom-2.5 flex items-center gap-1 rounded-md bg-ink/70 px-2 py-0.5 text-[11px] text-soft">
              <Icon name="photo" size={13} />
              {card.photo_count}
            </span>
          )}
        </div>

        <div className={compact ? 'p-3.5' : 'p-4'}>
          {reason && (
            <p className="mb-2.5 flex items-center gap-1.5 text-[12.5px] leading-5 text-bronze">
              <Icon name="spark" size={14} className="shrink-0" />
              <span className="truncate">{reason}</span>
            </p>
          )}
          <div className="flex items-center justify-between gap-2">
            <h3 className={cx('truncate font-semibold', compact ? 'text-[15px]' : 'text-base')}>{unitTitle(card)}</h3>
            <span dir="ltr" className="shrink-0 rounded-md border border-line-strong px-1.5 py-0.5 text-xs font-medium tracking-wide text-muted">
              {card.code}
            </span>
          </div>

          {card.place_ar && <p className="mt-1 truncate text-[12.5px] text-faint">{rent || !card.project_ar ? card.place_ar : `${card.project_ar} · ${card.place_ar}`}</p>}
          {offer && card.was_price_egp && (
            <p className="mt-2 -mb-2 text-[13px] text-muted line-through" aria-label={`السعر قبل العرض ${money(card.was_price_egp)}`}>
              {money(card.was_price_egp)}
            </p>
          )}
          <p className={cx('my-2.5 font-bold text-bronze', compact ? 'text-lg' : 'text-xl')}>
            {card.price_egp !== null ? (
              <>
                {money(card.price_egp)} <span className="text-[13px] font-medium text-muted">{priceUnit(card)}</span>
              </>
            ) : (
              <span className="text-base font-semibold text-soft">{sold ? statusText(card) : PRICE_UPDATING}</span>
            )}
          </p>

          {land ? (
            <ul className="flex flex-wrap gap-x-3.5 gap-y-1 border-b border-line pb-3 text-[13px] text-soft">
              {perM2(card) !== null && <Spec icon="area" text={`${money(perM2(card) ?? 0)} ج.م للمتر`} label="سعر المتر" />}
              <Spec icon="floor" text={`أرضي + ${land.floors_above_ground}`} label="الارتفاع" />
              <Spec icon="building" text={facadesText(land.facades)} label="الواجهات" />
            </ul>
          ) : (
            <ul className="flex flex-wrap gap-x-3.5 gap-y-1 border-b border-line pb-3 text-[13px] text-soft">
              <Spec icon="area" text={`${area(card.area_m2)} م²`} label="المساحة" />
              <Spec icon="bed" text={String(card.bedrooms)} label="الغرف" />
              <Spec icon="bath" text={String(card.bathrooms)} label="الحمامات" />
              <Spec icon="floor" text={floorText(card.floor)} label="الدور" />
            </ul>
          )}

          <div className="flex justify-between pt-2.5 text-[12.5px] text-muted">
            <span className="flex items-center gap-1.5">
              <span className={cx('size-1.5 rounded-full', readyNow(card) ? 'bg-ok' : 'bg-warn')} />
              {deliveryText(card)}
            </span>
            <span>{land ? `${land.land_use_ar} · ${land.utilities_ar}` : card.rent ? card.rent.furnishing_ar : card.finishing_ar}</span>
          </div>
        </div>
      </Link>
      <HeartButton code={card.code} title={unitTitle(card)} className="absolute end-2.5 top-2.5" />
    </div>
  )
}

/** The heart: saves the unit in المفضلة (a visitor is sent to sign in first). Hidden outside the customer site.
 *  `square` = the unit page's version, next to "مشاركة". */
export function HeartButton({ code, title, className, square = false }: { code: string; title: string; className?: string; square?: boolean }) {
  const favorites = useFavorites()
  if (!favorites.enabled) return null
  const on = favorites.has(code)
  return (
    <button
      type="button"
      aria-pressed={on}
      aria-label={on ? `شيل ${title} (${code}) من المفضلة` : `ضيف ${title} (${code}) للمفضلة`}
      title={on ? 'في المفضلة' : 'ضيفها للمفضلة'}
      onClick={() => favorites.toggle(code)}
      className={cx(
        'grid cursor-pointer place-items-center border transition',
        square ? 'size-[42px] rounded-xl bg-surface' : 'size-9 rounded-full backdrop-blur-sm',
        on ? 'border-bronze/60 text-bronze' : 'border-line-strong text-cream hover:text-bronze',
        !square && (on ? 'bg-ink/80' : 'bg-ink/65'),
        className,
      )}
    >
      <Icon name="heart" size={18} fill={on ? 'currentColor' : 'none'} />
    </button>
  )
}

function Spec({ icon, text, label }: { icon: 'area' | 'bed' | 'bath' | 'floor' | 'building'; text: string; label: string }) {
  return (
    <li className="flex items-center gap-1.5" title={label}>
      <Icon name={icon} size={15} className="text-faint" />
      <span>
        <span className="sr-only">{label}: </span>
        {text}
      </span>
    </li>
  )
}

/** No photo yet (until staff upload them): a calm bronze gradient with a building mark, never a broken image. */
function CoverPlaceholder() {
  return (
    <div className="grid size-full place-items-center bg-[radial-gradient(120%_90%_at_70%_10%,rgb(212_162_108/0.22),transparent_60%),linear-gradient(170deg,#2a2119,#14120f_75%)]">
      <Icon name="building" size={44} className="text-bronze/50" strokeWidth={1.2} />
    </div>
  )
}

/** The grey card shown while a page loads (same size as a card: nothing jumps when the real ones arrive). */
export function UnitCardSkeleton() {
  return (
    <div aria-hidden className="overflow-hidden rounded-2xl border border-line bg-card">
      <div className="aspect-[16/10] animate-pulse bg-surface" />
      <div className="space-y-3 p-4">
        <div className="h-4 w-2/3 animate-pulse rounded bg-surface" />
        <div className="h-6 w-1/2 animate-pulse rounded bg-surface" />
        <div className="h-3.5 w-full animate-pulse rounded bg-surface" />
      </div>
    </div>
  )
}
