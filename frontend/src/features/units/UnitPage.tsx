// One unit's page: the photos, the title, four key facts, the details, the building progress, the video, and the
// price box (PricePanel). Opening a unit needs an account: a guest goes to the login page and comes back here.
// A flat for rent (batch R1): its breadcrumb is "إيجار", "متاحة من" instead of the delivery, its terms (the deposit,
// the shortest contract, the furnishing) in the details, a monthly price, and no building progress. A plot (batch
// L1): "أراضي", its own facts (use, building ratio, height, frontage, street, facades, utilities, papers), its block.
// The page itself only writes what the API sends (GET /units/{code}): every price and plan comes from the same
// PricingService the agent uses. A unit with a 3D tour shows "جوه الوحدة" (batch T3); one in a project with a 3D model, "مكانها في المشروع" (M1). Under the details: "وحدات شبيهة". The time spent here, "مشاركة" and "اسأل دليل" are
// recorded for the recommender (the API records the visit itself).
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link, Navigate, useLocation, useOutletContext, useParams } from 'react-router'

import type { ShellContext } from '@/app/AppShell'
import { useSession } from '@/app/useSession'
import { useTracker } from '@/app/useTracker'
import { PinMap } from '@/components/map/PinMap'
import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { CardsRow } from '@/components/units/CardsRow'
import { HeartButton } from '@/components/units/UnitCard'
import { area, deliveryText, facadesText, floorLong, isLand, isRent, money, perM2, PRICE_UPDATING, priceUnit, readyNow, statusText, unitTitle } from '@/components/units/format'
import { isApiError, recommendationsApi, unitsApi, type MyViewing, type RecommendedCard, type UnitProfile } from '@/lib/api'
import { cx } from '@/lib/cx'

import { BookingDialog } from '@/features/booking/BookingDialog'

import { Gallery } from './Gallery'
import { BookButton, PricePanel } from './PricePanel'

type State =
  | { status: 'loading' }
  | { status: 'ready'; profile: UnitProfile }
  | { status: 'missing' }
  | { status: 'error'; message: string }

export function UnitPage() {
  const { code = '' } = useParams()
  const location = useLocation()
  const session = useSession()
  if (session.status === 'loading') return <Skeleton />
  if (session.status === 'guest') {
    // back here after signing in (fromOf in the login flow reads this)
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  return <SignedInUnit key={code} code={code} />
}

function SignedInUnit({ code }: { code: string }) {
  const { auth } = useSession()
  const api = useMemo(() => unitsApi(auth.client), [auth.client])
  const [state, setState] = useState<State>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .profile(code, ctrl.signal)
      .then((profile) => setState({ status: 'ready', profile }))
      .catch((e: unknown) => {
        if (ctrl.signal.aborted) return
        if (isApiError(e) && e.status === 404) setState({ status: 'missing' })
        else setState({ status: 'error', message: isApiError(e) ? e.message : 'مقدرناش نجيب الوحدة دلوقتي.' })
      })
    return () => ctrl.abort()
  }, [api, code, attempt])

  if (state.status === 'loading') return <Skeleton />
  if (state.status === 'missing') return <Missing code={code} />
  if (state.status === 'error') {
    return (
      <main className="mx-auto max-w-xl px-4 py-24">
        <Alert>{state.message}</Alert>
        <button
          type="button"
          onClick={() => {
            setState({ status: 'loading' })
            setAttempt((n) => n + 1)
          }}
          className="mt-4 flex h-11 cursor-pointer items-center gap-2 rounded-xl border border-line-strong px-4 text-sm hover:bg-cream/8"
        >
          <Icon name="refresh" />
          حاول تاني
        </button>
      </main>
    )
  }
  return (
    <Unit
      profile={state.profile}
      onBooked={(viewing) => setState({ status: 'ready', profile: { ...state.profile, my_viewing: viewing } })}
    />
  )
}

function Unit({ profile, onBooked }: { profile: UnitProfile; onBooked: (viewing: MyViewing) => void }) {
  const { card } = profile
  const title = unitTitle(card)
  const available = card.status === 'available'
  const [booking, setBooking] = useState(false)
  const place = `مركز مبيعات ${profile.project_ar}، ${profile.location_ar}`
  const rent = isRent(card)
  const land = isLand(card) ? (card.land ?? null) : null
  const page = rent ? '/rent' : land ? '/lands' : '/units' // its market's page
  const project = card.project ?? ''
  const shell = useOutletContext<ShellContext | undefined>()
  const { pathname } = useLocation()
  useEffect(() => shell?.setSection(pathname, page === '/units' ? null : page), [shell, pathname, page]) // the header's tab
  useDwell(card.code)
  return (
    <div className="mx-auto max-w-[1440px] px-4 pb-28 sm:px-8 lg:px-12 lg:pb-12">
      <nav aria-label="مكانك في الموقع" className="flex items-center gap-2 pt-5 text-[13.5px] text-faint">
        <Link to={page} className="hover:text-soft">
          {rent ? 'إيجار' : land ? 'أراضي' : 'الوحدات'}
        </Link>
        <Icon name="chevronEnd" size={14} />
        <Link to={page === '/units' ? `/units?phase=${profile.phase_code}` : `${page}?project=${project}`} className="hover:text-soft">
          {page === '/units' ? card.phase_ar : profile.project_ar}
        </Link>
        <Icon name="chevronEnd" size={14} />
        <span dir="ltr" className="font-medium text-soft" aria-current="page">
          {card.code}
        </span>
      </nav>

      <div className="mt-5 grid gap-8 lg:grid-cols-[minmax(0,1fr)_380px]">
        <main className="min-w-0">
          <Gallery photos={profile.photos} title={title} />

          <div className="mt-6 flex flex-wrap items-start justify-between gap-4">
            <div>
              <div className="flex flex-wrap items-center gap-3">
                <h1 className="font-kufi text-[28px] leading-tight font-bold sm:text-[32px]">{title}</h1>
                {!available && (
                  <span className="rounded-lg bg-late/90 px-2.5 py-1 text-sm font-semibold text-ink">{statusText(card)}</span>
                )}
              </div>
              <p className="mt-1.5 text-[15px] text-muted">
                {land ? `في ${profile.project_ar} · بلوك ${profile.building}` : `${rent ? `للإيجار في ${profile.project_ar}` : card.phase_ar} · عمارة ${profile.building} · ${floorLong(card.floor)}`} · كود{' '}
                <span dir="ltr">{card.code}</span>
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <HeartButton code={card.code} title={title} square />
              <ShareButton title={title} code={card.code} />
            </div>
          </div>

          {land ? (
            <dl className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Fact label="المساحة" value={`${area(card.area_m2)} م²`} />
              <Fact label="سعر المتر" value={perM2(card) !== null ? `${money(perM2(card) ?? 0)} ج.م` : '—'} />
              <Fact label="الاستخدام" value={land.land_use_ar} />
              <Fact label="متاحة من" value={deliveryText(card)} good={readyNow(card)} />
            </dl>
          ) : (
          <dl className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Fact label="المساحة" value={`${area(card.area_m2)} م²`} />
            {card.garden_m2 > 0 ? <Fact label="الجنينة" value={`${area(card.garden_m2)} م²`} /> : <Fact label="الإطلالة" value={card.view_ar} />}
            <Fact label="الغرف / الحمامات" value={`${card.bedrooms} / ${card.bathrooms}`} />
            <Fact label={rent ? 'متاحة من' : 'التسليم'} value={deliveryText(card)} good={readyNow(card)} />
          </dl>
          )}

          {land ? (
            <Section title="تفاصيل القطعة">
              <dl className="grid overflow-hidden rounded-[14px] border border-line sm:grid-cols-2">
                <Row label="الاستخدام" value={land.land_use_ar} />
                <Row label="نسبة البناء" value={`${land.build_ratio_pct}%`} />
                <Row label="الارتفاع المسموح" value={`أرضي + ${land.floors_above_ground}`} />
                <Row label="الواجهات" value={facadesText(land.facades)} />
                <Row label="عرض الواجهة" value={`${land.frontage_m} م`} />
                <Row label="عرض الشارع" value={`${land.street_width_m} م`} />
                <Row label="المرافق" value={land.utilities_ar} />
                <Row label="الورق" value={land.papers_ar} />
                <Row label="البلوك" value={profile.building} />
                <Row label="المشروع" value={`${profile.project_ar}، ${profile.location_ar}`} />
                <Row label="الحالة" value={statusText(card)} tone={available ? 'ok' : 'late'} />
              </dl>
            </Section>
          ) : (
          <Section title="تفاصيل الوحدة">
            <dl className="grid overflow-hidden rounded-[14px] border border-line sm:grid-cols-2">
              <Row label="النوع" value={card.type_ar} />
              <Row label="التشطيب" value={card.finishing_ar} />
              <Row label="الإطلالة" value={card.view_ar} />
              <Row label="الدور" value={floorLong(card.floor).replace('الدور ', '')} />
              {card.rent ? (
                <>
                  <Row label="الفرش" value={card.rent.furnishing_ar} />
                  <Row label="التأمين" value={`${money(card.rent.deposit_egp)} ج.م`} />
                  <Row label="أقل مدة للعقد" value={`${card.rent.min_months} شهر`} />
                </>
              ) : (
                <Row label="المرحلة" value={card.phase_ar} />
              )}
              <Row label="العمارة" value={profile.building} />
              <Row label="المشروع" value={`${profile.project_ar}، ${profile.location_ar}`} />
              <Row label="الحالة" value={statusText(card)} tone={available ? 'ok' : 'late'} />
            </dl>
          </Section>
          )}

          {profile.tour && (
            <Section title="جوه الوحدة" region>
              <Link
                to={`/units/${encodeURIComponent(card.code)}/tour`}
                className="group flex flex-wrap items-center gap-4 rounded-2xl border border-bronze/35 bg-card p-4 transition hover:border-bronze/60 sm:p-5"
              >
                <span className="grid size-14 shrink-0 place-items-center rounded-2xl bg-bronze/12 text-bronze">
                  <Icon name="floor" size={26} />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block text-[16px] font-semibold">لف في الشقة كأنك جواها</span>
                  <span className="mt-0.5 block text-sm text-muted">
                    {profile.tour.rooms} أوض بصور 360 · المسقط وإنت ماشي · {profile.tour.name_ar}
                  </span>
                </span>
                <span className="inline-flex h-11 items-center rounded-xl bg-bronze px-5 text-sm font-semibold text-on-bronze group-hover:brightness-110">بص على الوحدة من جوه</span>
              </Link>
            </Section>
          )}

          {profile.model_project && (
            <Section title="مكانها في المشروع" region>
              <Link
                to={`/projects/${encodeURIComponent(profile.model_project)}?unit=${encodeURIComponent(card.code)}`}
                className="group flex flex-wrap items-center gap-4 rounded-2xl border border-line-strong bg-card p-4 transition hover:border-bronze/50 sm:p-5"
              >
                <span className="grid size-14 shrink-0 place-items-center rounded-2xl bg-bronze/12 text-bronze">
                  <Icon name="cube" size={26} />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block text-[16px] font-semibold">شوفها على موديل {profile.project_ar} 3D</span>
                  <span className="mt-0.5 block text-sm text-muted">عمارتها ودورها والفيو بتاعها، واللي حواليها متاح ولا اتباع</span>
                </span>
                <span className="inline-flex h-11 items-center gap-1.5 rounded-xl border border-bronze/45 px-5 text-sm font-semibold text-bronze group-hover:bg-bronze/10">
                  <Icon name="pin" size={16} />
                  مكانها في المشروع
                </span>
              </Link>
            </Section>
          )}

          {!rent && !land && (
          <Section title="حالة البناء">
            <div className="flex justify-between text-sm">
              <span className="text-muted">
                {card.phase_ar}: {profile.construction_ar}
              </span>
              <b>{profile.construction_pct}%</b>
            </div>
            <div
              role="progressbar"
              aria-label="نسبة الإنجاز"
              aria-valuenow={profile.construction_pct}
              aria-valuemin={0}
              aria-valuemax={100}
              className="mt-2.5 h-2 overflow-hidden rounded bg-surface"
            >
              <div className="h-full bg-linear-to-l from-bronze to-bronze-deep" style={{ width: `${profile.construction_pct}%` }} />
            </div>
          </Section>
          )}

          {profile.place && (
            <Section title="الموقع" region>
              <PinMap pin={profile.place} zoom={15} label={`خريطة: مكان ${title}`} className="h-72" />
              <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                <p className="text-sm text-soft">
                  {profile.place.own ? (land ? 'مكان القطعة' : 'مكان الوحدة') : `مكان ${profile.project_ar}`} · {profile.location_ar}
                </p>
                <a href={profile.place.maps_url} target="_blank" rel="noopener noreferrer" className="inline-flex h-10 items-center rounded-full border border-bronze/50 px-4 text-sm text-bronze hover:bg-bronze/10">
                  افتح في جوجل ماب
                </a>
              </div>
            </Section>
          )}

          {profile.video_url && (
            <Section title={land ? 'فيديو القطعة' : 'فيديو الوحدة'}>
              <video
                src={profile.video_url}
                controls
                preload="metadata"
                playsInline
                poster={profile.photos[0]?.large}
                aria-label={`فيديو ${title}`}
                className="aspect-video w-full rounded-2xl border border-line bg-black"
              />
            </Section>
          )}
        </main>

        <aside className="h-max lg:sticky lg:top-24">
          <PricePanel profile={profile} onBook={() => setBooking(true)} place={place} />
        </aside>
      </div>

      <Similar code={card.code} />

      {available && <PhoneBar profile={profile} onBook={() => setBooking(true)} />}
      {booking && (
        <BookingDialog
          unitCode={card.code}
          unitTitle={title}
          phase={rent || land ? (profile.project_ar ?? card.phase_ar) : card.phase_ar}
          onClose={() => setBooking(false)}
          onBooked={onBooked}
        />
      )}
    </div>
  )
}

function Fact({ label, value, good = false }: { label: string; value: string; good?: boolean }) {
  return (
    <div className="rounded-[14px] border border-line bg-card px-4 py-3.5">
      <dt className="text-[12.5px] text-faint">{label}</dt>
      <dd className={cx('mt-1.5 text-[17px] font-semibold', good && 'text-ok')}>{value}</dd>
    </div>
  )
}

function Row({ label, value, tone }: { label: string; value: string; tone?: 'ok' | 'late' }) {
  return (
    <div className="flex justify-between gap-4 border-b border-line px-[18px] py-3 text-sm sm:odd:border-e">
      <dt className="text-muted">{label}</dt>
      <dd className={cx('text-end', tone === 'ok' && 'text-ok', tone === 'late' && 'text-late-text')}>{value}</dd>
    </div>
  )
}

function Section({ title, children, region }: { title: string; children: ReactNode; region?: boolean }) {
  return (
    <section aria-label={region ? title : undefined} className="mt-8">
      <h2 className="mb-3.5 flex items-center gap-2.5 text-[19px] font-semibold before:h-[18px] before:w-1 before:rounded-sm before:bg-bronze">
        {title}
      </h2>
      {children}
    </section>
  )
}

/** Phones: the link goes to the phone's own share sheet (WhatsApp ...); elsewhere it is copied. */
function ShareButton({ title, code }: { title: string; code: string }) {
  const [copied, setCopied] = useState(false)
  const { track } = useTracker()
  const { pathname } = useLocation() // the router's address (the same as the tab's, and right in tests too)
  const share = async () => {
    track({ kind: 'share', unit_code: code, surface: 'unit' })
    const url = window.location.origin + pathname
    const touch = typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches
    try {
      if (touch && typeof navigator.share === 'function') {
        await navigator.share({ title, url })
        return
      }
      await navigator.clipboard.writeText(url)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // the person closed the share sheet, or the browser refused the clipboard: nothing to tell them
    }
  }
  return (
    <button
      type="button"
      onClick={() => void share()}
      className="flex h-[42px] cursor-pointer items-center gap-2 rounded-xl border border-line-strong bg-surface px-4 text-sm hover:bg-cream/8"
    >
      <Icon name="share" />
      <span aria-live="polite">{copied ? 'اتنسخ الرابط' : 'مشاركة'}</span>
    </button>
  )
}

/** Phones: the price and the main action stay at the bottom of the screen while the page scrolls. */
function PhoneBar({ profile, onBook }: { profile: UnitProfile; onBook: () => void }) {
  const price = profile.card.price_egp
  return (
    <div className="fixed inset-x-0 bottom-0 z-30 flex items-center gap-3 border-t border-line-strong bg-card/95 px-4 py-3 backdrop-blur-md lg:hidden">
      <div className="min-w-0 flex-1">
        <p className="text-[11.5px] text-faint">{isRent(profile.card) ? 'الإيجار الشهري' : price !== null ? 'السعر الرسمي' : 'السعر'}</p>
        <p className={cx('truncate font-bold', price !== null ? 'text-lg text-bronze' : 'text-sm text-soft')}>
          {price !== null ? `${money(price)} ${priceUnit(profile.card)}` : PRICE_UPDATING}
        </p>
      </div>
      {profile.my_viewing ? (
        <p className="max-w-[48%] text-end text-[12.5px] leading-5 font-semibold text-ok">معاينتك {profile.my_viewing.when_ar}</p>
      ) : (
        <BookButton onClick={onBook} wide={false} />
      )}
    </div>
  )
}

function Missing({ code }: { code: string }) {
  return (
    <main className="mx-auto grid max-w-xl place-items-center px-4 py-24 text-center">
      <p dir="ltr" className="rounded-md border border-line-strong px-2 py-0.5 text-sm text-muted">
        {code.toUpperCase()}
      </p>
      <h1 className="mt-4 font-kufi text-3xl font-bold">الوحدة دي مش موجودة</h1>
      <p className="mt-3 text-muted">يمكن الكود اتكتب غلط. كل الوحدات المتاحة في صفحة الوحدات.</p>
      <Link to="/units" className="mt-6 rounded-xl border border-line-strong px-5 py-2.5 text-sm hover:bg-cream/8">
        ارجع للوحدات
      </Link>
    </main>
  )
}

/** While the unit loads: grey blocks the size of the real page (nothing jumps when it arrives). */
function Skeleton() {
  return (
    <div aria-label="بنحمّل الوحدة" className="mx-auto max-w-[1440px] px-4 pt-14 sm:px-8 lg:px-12">
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div>
          <div className="aspect-[16/10] animate-pulse rounded-2xl bg-surface lg:aspect-auto lg:h-[470px]" />
          <div className="mt-6 h-8 w-1/2 animate-pulse rounded bg-surface" />
          <div className="mt-3 h-4 w-2/3 animate-pulse rounded bg-surface" />
        </div>
        <div className="hidden h-80 animate-pulse rounded-[18px] bg-surface lg:block" />
      </div>
    </div>
  )
}

/** "وحدات شبيهة": the closest available units (the API mixes in a little of this customer's taste). Nothing to show:
 *  no section at all. */
function Similar({ code }: { code: string }) {
  const { auth } = useSession()
  const api = useMemo(() => recommendationsApi(auth.client), [auth.client])
  const [cards, setCards] = useState<RecommendedCard[]>([])
  useEffect(() => {
    const ctrl = new AbortController()
    api
      .similar(code, ctrl.signal)
      .then((found) => setCards(found.cards))
      .catch(() => setCards([])) // the unit's page stands without it
    return () => ctrl.abort()
  }, [api, code])
  if (cards.length < 2) return null
  return (
    <div className="mt-14 border-t border-line pt-10">
      <CardsRow id="similar-title" title="وحدات شبيهة" note={`قريبة من ${code} في النوع والسعر والمساحة.`} cards={cards} surface="similar" />
    </div>
  )
}

/** Seconds on this unit's page while the tab is in front (a tab in the background is not reading). Recorded when the
 *  page is left or the tab hidden; a glance under 2 seconds is not a visit. */
function useDwell(code: string) {
  const { track, flush } = useTracker()
  useEffect(() => {
    let since: number | null = document.visibilityState === 'hidden' ? null : Date.now()
    let total = 0
    const pause = () => {
      if (since !== null) total += Date.now() - since
      since = null
    }
    const report = () => {
      const seconds = Math.round(total / 1000)
      total = 0
      if (seconds >= 2) track({ kind: 'dwell', unit_code: code, surface: 'unit', value: seconds })
    }
    const leave = () => {
      pause()
      report()
      flush(true) // the tracker's own listener may have run first: send this one too, as the tab goes
    }
    const onVisibility = () => (document.visibilityState === 'hidden' ? leave() : (since = Date.now()))
    document.addEventListener('visibilitychange', onVisibility)
    window.addEventListener('pagehide', leave) // the tab closes, or another site opens in it
    return () => {
      document.removeEventListener('visibilitychange', onVisibility)
      window.removeEventListener('pagehide', leave)
      pause()
      report()
    }
  }, [code, track, flush])
}
