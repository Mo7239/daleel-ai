// The unit page's price box (the side column on wide screens): the official price, the two actions, the payment
// plans. Three cases, all decided by the API:
//   available + price         the price, "احجز معاينة" (or the viewing already booked), "اسأل دليل" (→ the chat), the plans
//   available, no price now   "السعر بيتحدّث حاليًا" and why — the actions stay (a viewing can still be booked)
//   sold / reserved           what happened, and a way to similar available units (no price, no plans, no booking)
// A flat for rent (batch R1): its monthly rent, its terms under it, and never payment plans. A plot (batch L1):
// its price and, under it, the price per m² and its use.
import { Link } from 'react-router'

import { useTracker } from '@/app/useTracker'
import { Icon } from '@/components/ui/Icon'
import { isLand, isRent, money, offerText, perM2, priceUnit, statusText, unitTitle } from '@/components/units/format'
import { downloadIcs } from '@/features/booking/ics'
import type { MyViewing, PaymentPlan, UnitProfile } from '@/lib/api'
import { cx } from '@/lib/cx'

/** Input: the unit's page and what "احجز معاينة" does (the page opens the booking window). */
export function PricePanel({ profile, onBook, place }: { profile: UnitProfile; onBook: () => void; place: string }) {
  const { card } = profile
  if (card.status !== 'available') return <NotAvailable profile={profile} />
  return (
    <section aria-label="السعر" className="rounded-[18px] border border-line-strong bg-card p-5 shadow-[0_30px_70px_-40px_rgb(212_162_108/0.35)] sm:p-[22px]">
      {card.price_egp !== null ? (
        <>
          <p className="text-[13px] text-faint">{isRent(card) ? 'الإيجار الشهري' : isLand(card) ? 'سعر القطعة' : offerText(card) ? 'سعر العرض' : 'السعر الرسمي'}</p>
          {offerText(card) && card.was_price_egp && <p className="mt-1 text-[15px] text-muted line-through">{money(card.was_price_egp)}</p>}
          <p className="mt-1 text-[32px] leading-tight font-bold text-bronze">
            {money(card.price_egp)} <span className="text-base font-medium text-muted">{priceUnit(card)}</span>
          </p>
          {offerText(card) ? (
            <p className="mt-2 rounded-lg bg-bronze/10 px-3 py-2 text-[13px] text-bronze">عرض: {offerText(card)}. بعده السعر بيرجع {money(card.was_price_egp ?? 0)}.</p>
          ) : (
            <p className="mt-0.5 text-[12.5px] text-faint">من قائمة الأسعار المعتمدة الحالية</p>
          )}
          {card.land && (
            <dl className="mt-3 grid grid-cols-2 gap-2 text-center">
              <Term label="سعر المتر" value={`${money(perM2(card) ?? 0)} ج.م`} />
              <Term label="الاستخدام" value={card.land.land_use_ar} />
            </dl>
          )}
          {card.rent && (
            <dl className="mt-3 grid grid-cols-3 gap-2 text-center">
              <Term label="التأمين" value={`${money(card.rent.deposit_egp)} ج.م`} />
              <Term label="أقل مدة" value={`${card.rent.min_months} شهر`} />
              <Term label="الفرش" value={card.rent.furnishing_ar} />
            </dl>
          )}
        </>
      ) : (
        <>
          <p className="text-[13px] text-faint">{isRent(card) ? 'الإيجار الشهري' : 'السعر'}</p>
          <p className="mt-1 text-2xl font-bold text-soft">{profile.price_note_ar}</p>
          <p className="mt-1.5 text-[12.5px] leading-6 text-muted">
            بنأكد السعر الجديد للوحدة دي. دليل يقدر يوصلك بحد من فريق المبيعات يأكدهولك.
          </p>
        </>
      )}

      {profile.my_viewing ? (
        <BookedViewing viewing={profile.my_viewing} title={unitTitle(card)} place={place} />
      ) : (
        <BookButton onClick={onBook} />
      )}
      <AskDaleel code={card.code} />

      {profile.plans.length > 0 && (
        <div className="mt-[18px] border-t border-line pt-4">
          <h3 className="text-sm font-semibold">خطط السداد</h3>
          <ul className="mt-1">
            {profile.plans.map((plan) => (
              <Plan key={plan.code} plan={plan} />
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}

function Term({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-[11px] border border-line px-2 py-2">
      <dt className="text-[11.5px] text-faint">{label}</dt>
      <dd className="mt-0.5 text-[13px] font-semibold">{value}</dd>
    </div>
  )
}

/** Opens a new conversation about this unit (the chat page starts the question with its code). */
export function AskDaleel({ code }: { code: string }) {
  const { track } = useTracker()
  return (
    <Link
      to={`/chat?unit=${encodeURIComponent(code)}`}
      onClick={() => track({ kind: 'ask_daleel', unit_code: code, surface: 'unit' })}
      className="mt-3 flex h-12 w-full items-center justify-center gap-2 rounded-xl border border-bronze/45 bg-bronze/7 text-[15px] font-semibold text-bronze transition hover:bg-bronze/14"
    >
      <Icon name="chat" />
      اسأل دليل عن الوحدة دي
    </Link>
  )
}

export function BookButton({ onClick, wide = true }: { onClick: () => void; wide?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cx(
        'flex h-12 cursor-pointer items-center justify-center gap-2 rounded-xl bg-linear-to-b from-bronze to-bronze-deep text-[15px] font-semibold text-on-bronze shadow-[0_10px_30px_-12px_rgb(212_162_108/0.6)]',
        wide ? 'mt-3 w-full' : 'shrink-0 px-5',
      )}
    >
      <Icon name="calendar" />
      احجز معاينة
    </button>
  )
}

/** The customer already booked this unit: when, the code, and "ضيفه للتقويم" (one viewing per unit per customer). */
function BookedViewing({ viewing, title, place }: { viewing: MyViewing; title: string; place: string }) {
  return (
    <div className="mt-3 rounded-xl border border-ok/35 bg-ok/8 p-3.5" role="status">
      <p className="flex items-center gap-2 text-sm font-semibold text-ok">
        <Icon name="check" strokeWidth={2.4} />
        عندك معاينة {viewing.when_ar}
      </p>
      <p className="mt-1.5 text-[12.5px] text-muted">
        كود الحجز <b dir="ltr" className="text-soft">{viewing.code}</b>
      </p>
      <button
        type="button"
        onClick={() => downloadIcs(viewing, title, place)}
        className="mt-2.5 flex cursor-pointer items-center gap-1.5 text-[13px] text-soft underline-offset-4 hover:underline"
      >
        <Icon name="calendar" size={14} />
        ضيفه للتقويم
      </button>
    </div>
  )
}

function Plan({ plan }: { plan: PaymentPlan }) {
  const cash = plan.installments_count === 0
  return (
    <li className="mt-2 flex items-center justify-between gap-3 rounded-[11px] border border-line px-3 py-2.5 text-[13.5px]">
      <div>
        <p className="font-semibold">{plan.name_ar}</p>
        <p className="mt-0.5 text-[12.5px] text-muted">
          {cash
            ? plan.discount_pct > 0
              ? `خصم ${plan.discount_pct}% على الكاش`
              : 'السعر كامل مرة واحدة'
            : `مقدم ${money(plan.down_payment_egp)} · ${plan.installments_count} قسط ${plan.frequency_ar}`}
        </p>
      </div>
      <div className="shrink-0 text-end">
        <p className="font-semibold">{money(cash ? plan.net_price_egp : plan.installment_egp)}</p>
        <p className="text-[11.5px] text-faint">{cash ? 'ج.م' : 'القسط'}</p>
      </div>
    </li>
  )
}

function NotAvailable({ profile }: { profile: UnitProfile }) {
  return (
    <section aria-label="حالة الوحدة" className="rounded-[18px] border border-late/35 bg-late/8 p-5 sm:p-[22px]">
      <p className="text-xl font-bold text-late-text">{statusText(profile.card)}</p>
      <p className="mt-2 text-sm leading-7 text-soft">
        {isLand(profile.card)
          ? profile.card.status === 'sold'
            ? 'القطعة دي اتباعت ومبقتش متاحة.'
            : 'فيه عميل دفع جدية حجز للقطعة دي، فهي مش متاحة دلوقتي.'
          : isRent(profile.card)
          ? profile.card.status === 'sold'
            ? 'الشقة دي اتأجرت ومبقتش متاحة.'
            : 'فيه عميل حجز الشقة دي، فهي مش متاحة دلوقتي.'
          : profile.card.status === 'sold'
            ? 'الوحدة دي اتباعت ومبقتش متاحة.'
            : 'فيه عميل دفع جدية حجز للوحدة دي، فهي مش متاحة دلوقتي.'}{' '}
        {isLand(profile.card) ? 'عندنا قطع تانية متاحة في نفس المشروع.' : isRent(profile.card) ? 'عندنا شقق شبيهة للإيجار في نفس المشروع.' : 'عندنا وحدات شبيهة متاحة من نفس النوع ونفس المرحلة.'}
      </p>
      <Link
        to={profile.similar_url}
        className="mt-4 flex h-12 items-center justify-center rounded-xl bg-linear-to-b from-bronze to-bronze-deep font-semibold text-on-bronze"
      >
        شوف وحدات شبيهة
      </Link>
    </section>
  )
}
