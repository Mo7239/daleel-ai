// The home page. It opens like a site, not a list: who Daleel is and the project in numbers, how Daleel helps, and
// only then the units — each block rising into place while scrolling (Reveal), never all at once:
//
//   1  the opening     a greeting (or what Daleel is, for a visitor), and the project in numbers (from /units/filters)
//   2  the project 3D  the first project with a model turning as the page scrolls (ProjectShowcase, batch M1)
//      how it helps    browse the units, ask Daleel, book a viewing
//   3  the units       a customer: their rows (مختارة ليك, كمّل من حيث وقفت, شبه اللي عجبك, على مقاس ميزانيتك,
//                      جاهزة للاستلام, الأكتر مشاهدة الأسبوع ده); a visitor: the shared rows and why an account helps
//   4  the closing     not found it yet? ask Daleel
//
// The rows come from GET /recommendations/home (a row the API has too little for is not sent). Every card says why
// it is here; what the customer sees and opens is recorded (useTracker) to sharpen the rows.
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { order } from '@/components/ui/order'
import { Reveal } from '@/components/ui/Reveal'
import { CardsRow, CardsRowSkeleton } from '@/components/units/CardsRow'
import { isApiError, recommendationsApi, unitsApi, type HomeFeed, type HomeMarket, type HomeRow, type HomeRowKind, type UnitFilters } from '@/lib/api'

import { ProjectShowcase } from './ProjectShowcase'

/** The last answer, labelled with the request it answers (while it differs from the current one: loading). */
type Answer = { key: string; feed: HomeFeed | null; error: string | null }

/** What each kind of row adds under its title. */
const NOTES: Record<HomeRowKind, string> = {
  for_you: 'مرتبة من اللي قلته لدليل واللي فتحته وحفظته.',
  continue: 'وحدات فتحتها قبل كده، لو حابب تبص عليها تاني.',
  similar: 'قريبة من الوحدات اللي حفظتها في المفضلة.',
  budget: 'متاحة وسعرها في حدود الميزانية اللي قلتها.',
  ready: 'تستلمها وتسكن على طول.',
  available: 'المتاحة دلوقتي الأول، وبعدها الأقرب.',
  popular: 'الوحدات اللي الناس بتفتحها وتحفظها أكتر اليومين دول.',
}

/** Each market's page, its name on a row's badge, and what "مرتبة ليك" calls its units. */
const MARKETS: Record<HomeMarket, { page: string; badge: string; all: string }> = {
  sale: { page: '/units', badge: 'تمليك', all: 'كل الوحدات بالترتيب ده' },
  rent: { page: '/rent', badge: 'إيجار', all: 'كل شقق الإيجار بالترتيب ده' },
  land: { page: '/lands', badge: 'أراضي', all: 'كل الأراضي بالترتيب ده' },
}

/** Where a row's "شوف الكل" goes (rows without one have no full list). */
function moreOf(row: HomeRow): { to: string; label?: string } | undefined {
  if (!row.market) return undefined
  const m = MARKETS[row.market]
  if (row.kind === 'for_you') return { to: `${m.page}?sort=for_you`, label: m.all }
  if (row.kind === 'ready') return { to: '/units?ready=1' }
  if (row.kind === 'available') return { to: `${m.page}?sort=delivery_asc` }
  return undefined
}

/** Rows that need something known about the customer: none of them yet = the "tell Daleel" card. */
const LEARNED: HomeRowKind[] = ['continue', 'similar', 'budget']

const LOAD_FAILED = 'مقدرناش نجيب الترشيحات دلوقتي.'

export function HomePage() {
  const { status, customer, auth } = useSession()
  const api = useMemo(() => recommendationsApi(auth.client), [auth.client])
  const units = useMemo(() => unitsApi(auth.client), [auth.client])
  const [answer, setAnswer] = useState<Answer>({ key: '', feed: null, error: null })
  const [facts, setFacts] = useState<UnitFilters | null>(null)
  const [attempt, setAttempt] = useState(0)
  const requestKey = `${status}#${attempt}` // signing in or out asks again: the rows are per customer

  useEffect(() => {
    const ctrl = new AbortController()
    units
      .filters('sale', ctrl.signal)
      .then(setFacts)
      .catch(() => {}) // the numbers are a bonus: without them the opening stands alone
    return () => ctrl.abort()
  }, [units])

  useEffect(() => {
    if (status === 'loading') return // first know who is looking
    const ctrl = new AbortController()
    const key = `${status}#${attempt}`
    api
      .home(ctrl.signal)
      .then((feed) => setAnswer({ key, feed, error: null }))
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setAnswer({ key, feed: null, error: isApiError(e) ? e.message : LOAD_FAILED })
      })
    return () => ctrl.abort()
  }, [api, status, attempt])

  const signedIn = status === 'signed-in'
  const loading = answer.key !== requestKey
  const feed = loading ? null : answer.feed
  const error = loading ? null : answer.error
  const learnedLittle = feed !== null && feed.personalized && !feed.rows.some((r) => LEARNED.includes(r.kind))
  return (
    <div className="mx-auto max-w-[1440px] px-4 pb-20 sm:px-8 lg:px-12">
      <Opening name={signedIn ? (customer?.first_name ?? null) : null} visitor={status === 'guest'} facts={facts} />

      <ProjectShowcase />

      <HowItHelps />

      <section aria-labelledby="units-title" className="mt-24">
        <Reveal className="mb-10 max-w-2xl">
          <Eyebrow>الوحدات</Eyebrow>
          <h2 id="units-title" className="mt-3 font-kufi text-[26px] leading-snug font-bold sm:text-[32px]">
            {signedIn ? 'اخترنالك من الوحدات المتاحة' : 'الوحدات اللي عليها الطلب دلوقتي'}
          </h2>
          <p className="mt-2 text-[15px] leading-7 text-muted">
            {signedIn
              ? 'كل صف مرتب بطريقة، وكل وحدة مكتوب عليها ليه ظهرتلك.'
              : 'الأكتر مشاهدة الأسبوع ده، واللي تستلمها على طول. بحسابك، القايمة دي بتبقى على مقاسك.'}
          </p>
        </Reveal>

        {loading && <CardsRowSkeleton />}
        {error !== null && (
          <div className="flex flex-wrap items-center gap-3">
            <Alert className="flex-1">{error}</Alert>
            <button
              type="button"
              onClick={() => setAttempt((n) => n + 1)}
              className="flex h-11 cursor-pointer items-center gap-2 rounded-xl border border-line-strong px-4 text-sm hover:bg-cream/8"
            >
              <Icon name="refresh" />
              حاول تاني
            </button>
          </div>
        )}
        {feed && feed.rows.length === 0 && (
          <div className="rounded-2xl border border-line bg-card px-6 py-14 text-center">
            <p className="text-lg font-semibold">لسه مفيش ترشيحات</p>
            <p className="mt-2 text-sm text-muted">اتفرج على الوحدات المتاحة، وهنرتبهالك على ذوقك.</p>
            <Link to="/units" className="mt-5 inline-block rounded-xl border border-line-strong px-5 py-2.5 text-sm hover:bg-cream/8">
              كل الوحدات
            </Link>
          </div>
        )}
        {feed && feed.rows.length > 0 && <Rows rows={feed.rows} visitor={!feed.personalized} learnedLittle={learnedLittle} />}
      </section>

      <Closing />
    </div>
  )
}

function Rows({ rows, visitor, learnedLittle }: { rows: HomeRow[]; visitor: boolean; learnedLittle: boolean }) {
  // one market on the page: its rows need no badge; more than one: each row says whose units it holds
  const mixed = new Set(rows.map((r) => r.market).filter(Boolean)).size > 1
  return (
    <div className="space-y-16">
      {rows.map((row, i) => (
        <div key={row.key} className="space-y-16">
          <Reveal>
            <CardsRow
              id={`row-${row.key}`}
              title={row.title_ar}
              badge={mixed && row.market ? MARKETS[row.market].badge : undefined}
              note={NOTES[row.kind]}
              cards={row.cards}
              surface={`home:${row.key}`}
              more={moreOf(row)}
            />
          </Reveal>
          {i === 0 && visitor && <SignUpBand />}
          {i === 0 && learnedLittle && <TellDaleel />}
        </div>
      ))}
    </div>
  )
}

function Eyebrow({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-center gap-2 text-[13px] font-medium tracking-wide text-bronze">
      <span className="h-px w-6 bg-bronze/60" />
      {children}
    </p>
  )
}

/** The top of the page: the greeting (or what Daleel is) and the project in numbers. It rises in as the page opens. */
function Opening({ name, visitor, facts }: { name: string | null; visitor: boolean; facts: UnitFilters | null }) {
  return (
    <section className="relative mt-6 animate-rise overflow-hidden rounded-3xl border border-line bg-card px-6 py-10 sm:px-10 sm:py-14">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(90%_120%_at_10%_0%,rgb(212_162_108/0.18),transparent_55%),radial-gradient(60%_80%_at_100%_100%,rgb(212_162_108/0.07),transparent_60%)]"
      />
      <div className="relative grid items-center gap-10 lg:grid-cols-[minmax(0,1fr)_420px]">
        <div className="max-w-2xl">
          <p className="flex items-center gap-2 text-[13px] font-medium text-bronze">
            <Icon name="spark" size={15} />
            {name ? 'مختارة ليك' : 'دليل، مساعدك في اختيار بيتك'}
          </p>
          <h1 className="mt-3 font-kufi text-[28px] leading-[1.35] font-bold sm:text-[40px]">
            {name ? `أهلًا يا ${name}، دي وحدات على ذوقك` : 'لاقي بيتك الجاي من غير لف'}
          </h1>
          <p className="mt-4 text-[15px] leading-7 text-soft sm:text-base sm:leading-8">
            {name
              ? 'رتبناها من اللي قلته لدليل واللي فتحته وحفظته. كل ما تتفرج أكتر، الترشيحات بتبقى أدق.'
              : 'كل الوحدات المتاحة بأسعارها الرسمية في مكان واحد، ودليل معاك يجاوبك عن الأسعار وخطط السداد والتسليم، ويحجزلك معاينة.'}
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <Link
              to={visitor ? '/register' : '/chat'}
              className="flex h-12 items-center gap-2 rounded-[14px] bg-linear-to-b from-bronze to-bronze-deep px-6 font-semibold text-on-bronze shadow-[0_10px_40px_-12px_rgb(212_162_108/0.55)] hover:brightness-110"
            >
              {!visitor && <Icon name="chat" />}
              {visitor ? 'اعمل حساب' : 'اسأل دليل'}
            </Link>
            <Link to="/units" className="flex h-12 items-center rounded-[14px] border border-line-strong bg-cream/4 px-6 font-semibold hover:bg-cream/8">
              كل الوحدات
            </Link>
          </div>
        </div>
        {facts && <ProjectFacts facts={facts} />}
      </div>
    </section>
  )
}

/** The project in four numbers, counted by the API from the available units (never typed by hand). */
function ProjectFacts({ facts }: { facts: UnitFilters }) {
  const tiles = [
    { value: String(facts.total), label: 'وحدة متاحة دلوقتي' },
    { value: String(facts.unit_types.length), label: 'أنواع وحدات' },
    { value: String(facts.phases.length), label: facts.phases.length === 1 ? 'مرحلة' : 'مراحل في المشروع' },
    ...(facts.price ? [{ value: millions(facts.price.min), label: 'أقل سعر وحدة متاحة' }] : []),
  ]
  return (
    <dl aria-label="المشروع في أرقام" className="grid grid-cols-2 gap-3">
      {tiles.map((t, i) => (
        <div key={t.label} style={{ animationDelay: `${150 + i * 90}ms` }} className="animate-rise rounded-2xl border border-line-strong bg-ink/50 px-5 py-5 backdrop-blur-sm">
          <dd className="font-kufi text-[26px] font-bold text-cream sm:text-[30px]">{t.value}</dd>
          <dt className="mt-1 text-[13px] leading-5 text-muted">{t.label}</dt>
        </div>
      ))}
    </dl>
  )
}

const HELPS = [
  { icon: 'building', title: 'اتفرج على كل الوحدات', text: 'الأسعار الرسمية والصور والمساحات، وفلاتر بالنوع والميزانية والمرحلة والتسليم.', to: '/units', cta: 'الوحدات' },
  { icon: 'chat', title: 'اسأل دليل في أي وقت', text: 'عن الأسعار وخطط السداد والتسليم والمشروع، ويرشحلك الوحدات اللي تناسبك.', to: '/chat', cta: 'اسأل دليل' },
  { icon: 'calendar', title: 'احجز معاينتك أونلاين', text: 'اختار الميعاد اللي يناسبك من صفحة الوحدة، ويوصلك التأكيد على الإيميل.', to: '/units', cta: 'اختار وحدة' },
] as const

/** Three ways Daleel helps, before any unit: the visitor knows what the site does. */
function HowItHelps() {
  return (
    <section aria-labelledby="helps-title" className="mt-24">
      <Reveal>
        <Eyebrow>إزاي دليل بيساعدك</Eyebrow>
        <h2 id="helps-title" className="mt-3 max-w-2xl font-kufi text-[26px] leading-snug font-bold sm:text-[32px]">
          من أول ما تدوّر لحد ما تعاين
        </h2>
        <div className="mt-8 grid gap-4 md:grid-cols-3">
          {HELPS.map((h, i) => (
            <Link
              key={h.title}
              to={h.to}
              style={order(i)}
              className="reveal-item group flex flex-col rounded-2xl border border-line bg-card p-6 transition hover:-translate-y-0.5 hover:border-bronze/40"
            >
              <span className="grid size-11 place-items-center rounded-xl border border-bronze/30 bg-bronze/10 text-bronze">
                <Icon name={h.icon} size={20} />
              </span>
              <span className="mt-5 text-lg font-semibold">{h.title}</span>
              <span className="mt-2 flex-1 text-sm leading-7 text-muted">{h.text}</span>
              <span className="mt-5 flex items-center gap-1 text-[13.5px] text-bronze">
                {h.cta}
                <Icon name="chevronEnd" size={15} className="transition group-hover:-translate-x-1" />
              </span>
            </Link>
          ))}
        </div>
      </Reveal>
    </section>
  )
}

/** A visitor, after the first row: what an account adds (the rows become theirs). */
function SignUpBand() {
  return (
    <Reveal>
      <aside className="flex flex-col items-start gap-4 rounded-2xl border border-bronze/30 bg-bronze/7 p-6 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="text-lg font-semibold">خلّي دليل يختارلك</p>
          <p className="mt-1 text-sm leading-6 text-soft">
            بحساب مجاني، الصفحة دي بتتملي بوحدات على مقاس ميزانيتك والنوع اللي بتدور عليه، وتقدر تحفظ وتحجز معاينة.
          </p>
        </div>
        <Link
          to="/register"
          className="flex h-11 shrink-0 items-center rounded-xl bg-linear-to-b from-bronze to-bronze-deep px-5 font-semibold text-on-bronze hover:brightness-110"
        >
          اعمل حساب مجاني
        </Link>
      </aside>
    </Reveal>
  )
}

/** A customer we know little about yet: the fastest way to better rows is telling Daleel what they want. */
function TellDaleel() {
  return (
    <Reveal>
      <aside className="flex flex-col items-start gap-4 rounded-2xl border border-line-strong bg-card p-6 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="text-lg font-semibold">عاوز ترشيحات أدق؟</p>
          <p className="mt-1 text-sm leading-6 text-soft">قول لدليل ميزانيتك ونوع الوحدة اللي بتدور عليها، ونرتبلك الوحدات على مقاسك.</p>
        </div>
        <Link to="/chat" className="flex h-11 shrink-0 items-center gap-2 rounded-xl border border-bronze/45 px-5 font-semibold text-bronze hover:bg-bronze/10">
          <Icon name="chat" />
          ابدأ مع دليل
        </Link>
      </aside>
    </Reveal>
  )
}

/** The end of the page: whoever scrolled this far hasn't found it yet — Daleel can narrow it down. */
function Closing() {
  return (
    <Reveal className="mt-24">
      <section className="relative overflow-hidden rounded-3xl border border-line bg-card px-6 py-12 text-center sm:px-10 sm:py-16">
        <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(60%_90%_at_50%_120%,rgb(212_162_108/0.16),transparent_70%)]" />
        <h2 className="relative font-kufi text-[24px] font-bold sm:text-[30px]">لسه ملقتش اللي في دماغك؟</h2>
        <p className="relative mx-auto mt-3 max-w-xl text-[15px] leading-7 text-muted">
          قول لدليل ميزانيتك والنوع والدور اللي يناسبك، وهو يدورلك في كل الوحدات المتاحة.
        </p>
        <Link
          to="/chat"
          className="relative mt-7 inline-flex h-12 items-center gap-2 rounded-[14px] bg-linear-to-b from-bronze to-bronze-deep px-7 font-semibold text-on-bronze hover:brightness-110"
        >
          <Icon name="chat" />
          اسأل دليل
        </Link>
      </section>
    </Reveal>
  )
}

/** 4150000 → "4.15 مليون" (the facts tile; prices on cards keep their full digits). */
function millions(egp: number): string {
  return `${(egp / 1_000_000).toFixed(2).replace(/\.?0+$/, '')} مليون`
}
