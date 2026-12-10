// The units page: filters (side panel / bottom sheet on phones), the active filters as removable chips, the sort,
// 12 cards a page, and the pages. Everything it shows is in the URL (query.ts), so Back undoes a filter and a
// filtered list can be shared. Anyone can browse; opening a unit asks for an account (its page, next batch).
// A signed-in customer gets "الأنسب ليك" by default: the SAME units the filters found, in their order, each with its
// reason. Their filters and the cards they see are recorded for the recommender (never a visitor's).
// The same page is "إيجار" (/rent, batch R1): flats for rent only, a monthly price, the furnishing filter, no
// phases and no "الأنسب ليك". Both filter by governorate and project when there is more than one to choose from.
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { money } from '@/components/units/format'
import { UnitCard, UnitCardSkeleton } from '@/components/units/UnitCard'
import { useSession } from '@/app/useSession'
import { useTracker } from '@/app/useTracker'
import { isApiError, unitsApi, type UnitFilters, type UnitMarket, type UnitPage } from '@/lib/api'
import { cx } from '@/lib/cx'

import { FiltersPanel } from './FiltersPanel'
import {
  activeCount,
  DEFAULT_SORT,
  EMPTY_QUERY,
  filterEvent,
  FLOOR_BANDS,
  pageNumbers,
  parseQuery,
  SIGNED_IN_SORT,
  sortsFor,
  toApiParams,
  toSearch,
  withFilter,
  type UnitQuery,
} from './query'

/** The last answer, labelled with the request it answers: while `key` differs from the current request, the list
 *  is loading (derived, not stored), and the previous page stays on screen, dimmed. */
type Answer = { key: string; page: UnitPage | null; error: string | null }

const LOAD_FAILED = 'مقدرناش نجيب الوحدات دلوقتي.'

/** What each page says (its title, how it counts). */
const WORDS: Record<PageMarket, { title: string; one: string; many: string }> = {
  sale: { title: 'الوحدات المتاحة', one: 'وحدة', many: 'وحدة متاحة في دليل' },
  rent: { title: 'شقق للإيجار', one: 'شقة', many: 'شقة للإيجار في دليل' },
  land: { title: 'أراضي للبيع', one: 'قطعة', many: 'قطعة أرض في دليل' },
}
type PageMarket = 'sale' | 'rent' | 'land'

export function UnitsPage({ market = 'sale' }: { market?: PageMarket }) {
  const { auth, status } = useSession()
  const { track } = useTracker()
  const api = useMemo(() => unitsApi(auth.client), [auth.client]) // the session's client (public endpoints here)
  const [params, setParams] = useSearchParams()
  const signedIn = status === 'signed-in'
  const defaultSort = signedIn ? SIGNED_IN_SORT : DEFAULT_SORT // every market's page orders for a customer (R3)
  const query = parseQuery(params, defaultSort)
  // the list reloads exactly when this text changes; nothing is asked before we know who is looking
  const apiKey = status === 'loading' ? null : toApiParams(query, market).toString()
  const [filters, setFilters] = useState<UnitFilters | null>(null)
  const [answer, setAnswer] = useState<Answer>({ key: '', page: null, error: null })
  const [lastPage, setLastPage] = useState<UnitPage | null>(null)
  const [sheetOpen, setSheetOpen] = useState(false)
  const [attempt, setAttempt] = useState(0) // "حاول تاني" bumps it
  const requestKey = `${apiKey}#${attempt}`

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .filters(market, ctrl.signal)
      .then(setFilters)
      .catch(() => {}) // the list shows the error; the panel simply stays hidden
    return () => ctrl.abort()
  }, [api, market])

  useEffect(() => {
    if (apiKey === null) return
    const ctrl = new AbortController()
    const key = `${apiKey}#${attempt}`
    api
      .list(new URLSearchParams(apiKey), ctrl.signal)
      .then((page) => {
        setLastPage(page)
        setAnswer({ key, page, error: null })
      })
      .catch((e: unknown) => {
        if (ctrl.signal.aborted) return // a newer filter replaced this request
        setAnswer({ key, page: null, error: isApiError(e) ? e.message : LOAD_FAILED })
      })
    return () => ctrl.abort()
  }, [api, apiKey, attempt])
  const loading = answer.key !== requestKey
  const error = loading ? null : answer.error

  // the filters a customer settles on (1.5 s without a change: a slider being dragged is one choice, not twenty)
  const filtersKey = JSON.stringify(filterEvent({ ...query, page: 1 }, market))
  useEffect(() => {
    const event = JSON.parse(filtersKey) as ReturnType<typeof filterEvent>
    if (!signedIn || event === null) return
    const timer = setTimeout(() => track(event), 1500)
    return () => clearTimeout(timer)
  }, [filtersKey, signedIn, track])

  const go = (next: UnitQuery) => setParams(toSearch(next, defaultSort)) // a new history entry: Back undoes it
  const goToPage = (page: number) => {
    go({ ...query, page })
    document.getElementById('units-top')?.scrollIntoView?.({ behavior: 'smooth' })
  }

  const page = loading ? lastPage : (answer.page ?? lastPage)
  const filtered = activeCount(query) > 0
  return (
    <div className="mx-auto max-w-[1440px] px-4 pt-6 pb-12 sm:px-8 lg:px-12" id="units-top">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] leading-tight font-bold sm:text-[34px]">{WORDS[market].title}</h1>
          <p className="mt-1.5 text-[15px] text-muted" aria-live="polite">
            {summary(page, filters, filtered, market)}
          </p>
        </div>
        <label className="hidden items-center gap-2.5 text-sm text-faint sm:flex">
          ترتيب حسب
          <SortSelect query={query} onChange={go} signedIn={signedIn} market={market} />
        </label>
      </div>

      <div className="mb-4 flex gap-2 lg:hidden">
        <button
          type="button"
          onClick={() => setSheetOpen(true)}
          className="flex h-10 flex-1 cursor-pointer items-center justify-center gap-2 rounded-[10px] border border-line-strong bg-surface text-[13.5px]"
        >
          <Icon name="filter" />
          الفلاتر{filtered && ` · ${activeCount(query)}`}
        </button>
        <div className="flex-1 sm:hidden">
          <SortSelect query={query} onChange={go} signedIn={signedIn} market={market} wide />
        </div>
      </div>

      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_300px]">
        <main>
          <ActiveChips query={query} filters={filters} onChange={go} market={market} />

          {error !== null && (
            <div className="mb-5 flex flex-wrap items-center gap-3">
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

          {page === null && loading && (
            <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3" aria-label="بنحمّل الوحدات">
              {Array.from({ length: 6 }, (_, i) => (
                <UnitCardSkeleton key={i} />
              ))}
            </div>
          )}

          {page !== null && page.items.length === 0 && !loading && (
            <div className="rounded-2xl border border-line bg-card px-6 py-14 text-center">
              <p className="text-lg font-semibold">{market === 'rent' ? 'مفيش شقق للإيجار بالفلاتر دي' : market === 'land' ? 'مفيش أراضي بالفلاتر دي' : 'مفيش وحدات بالفلاتر دي'}</p>
              <p className="mt-2 text-sm text-muted">جرّب توسّع السعر أو المساحة، أو شيل فلتر.</p>
              {filtered && (
                <button
                  type="button"
                  onClick={() => go({ ...EMPTY_QUERY, sort: query.sort })}
                  className="mt-5 cursor-pointer rounded-xl border border-line-strong px-5 py-2.5 text-sm hover:bg-cream/8"
                >
                  امسح الفلاتر
                </button>
              )}
            </div>
          )}

          {page !== null && page.items.length > 0 && (
            <div
              className={cx('grid gap-5 transition-opacity sm:grid-cols-2 xl:grid-cols-3', loading && 'opacity-50')}
              aria-busy={loading}
            >
              {page.items.map((card, i) => (
                <UnitCard
                  key={card.code}
                  card={card}
                  reason={query.sort === 'for_you' ? page.reasons?.[card.code] : null}
                  track={{ surface: 'units', position: (page.page - 1) * page.page_size + i, reason: page.reasons?.[card.code] }}
                />
              ))}
            </div>
          )}

          {page !== null && page.pages > 1 && <Pager page={query.page} pages={page.pages} onPage={goToPage} />}
        </main>

        {filters && (
          <aside className="hidden h-max rounded-2xl border border-line bg-card px-5 pt-5 pb-2 lg:block">
            <FiltersPanel filters={filters} query={query} onChange={go} market={market} />
          </aside>
        )}
      </div>

      {sheetOpen && filters && (
        <FiltersSheet total={page?.total} onClose={() => setSheetOpen(false)} one={WORDS[market].one}>
          <FiltersPanel filters={filters} query={query} onChange={go} market={market} />
        </FiltersSheet>
      )}
    </div>
  )
}

function summary(page: UnitPage | null, filters: UnitFilters | null, filtered: boolean, market: PageMarket): string {
  const w = WORDS[market]
  if (!page) return market === 'rent' ? 'بنجيب الشقق…' : market === 'land' ? 'بنجيب الأراضي…' : 'بنجيب الوحدات…'
  if (filtered && filters) return `${page.total} ${w.one} مطابقة من ${filters.total} ${w.many}`
  return `${page.total} ${w.many}`
}

function SortSelect({ query, onChange, signedIn, market, wide = false }: { query: UnitQuery; onChange: (q: UnitQuery) => void; signedIn: boolean; market: UnitMarket; wide?: boolean }) {
  return (
    <select
      aria-label="ترتيب حسب"
      value={query.sort}
      onChange={(e) => onChange({ ...query, sort: e.target.value as UnitQuery['sort'], page: 1 })}
      className={cx(
        'h-10 cursor-pointer rounded-[10px] border border-line-strong bg-card px-3 text-sm text-cream outline-none focus-visible:border-bronze-line',
        wide && 'w-full',
      )}
    >
      {sortsFor(signedIn, market).map(([value, label]) => (
        <option key={value} value={value}>
          {label}
        </option>
      ))}
    </select>
  )
}

/** The filters that are on, each removable with one tap (the panel is far away on a long page). */
function ActiveChips({ query, filters, onChange, market }: { query: UnitQuery; filters: UnitFilters | null; onChange: (q: UnitQuery) => void; market: UnitMarket }) {
  const label = (options: { value: string; label: string }[] | undefined, value: string) =>
    options?.find((o) => o.value === value)?.label ?? value
  const egp = market === 'rent' ? 'ج.م / شهر' : 'ج.م'
  const chips: { key: string; text: string; remove: Partial<Omit<UnitQuery, 'page'>> }[] = [
    ...query.governorates.map((g) => ({ key: `g-${g}`, text: label(filters?.governorates, g), remove: { governorates: query.governorates.filter((x) => x !== g) } })),
    ...query.projects.map((p) => ({ key: `pr-${p}`, text: label(filters?.projects, p), remove: { projects: query.projects.filter((x) => x !== p) } })),
    ...query.types.map((t) => ({ key: `t-${t}`, text: label(filters?.unit_types, t), remove: { types: query.types.filter((x) => x !== t) } })),
    ...query.phases.map((p) => ({ key: `p-${p}`, text: label(filters?.phases, p), remove: { phases: query.phases.filter((x) => x !== p) } })),
    ...query.views.map((v) => ({ key: `v-${v}`, text: label(filters?.views, v), remove: { views: query.views.filter((x) => x !== v) } })),
  ]
  if (query.finishing) chips.push({ key: 'f', text: label(filters?.finishings, query.finishing), remove: { finishing: null } })
  if (query.furnishing) chips.push({ key: 'fu', text: label(filters?.furnishings, query.furnishing), remove: { furnishing: null } })
  query.landUses.forEach((u) => chips.push({ key: `lu-${u}`, text: label(filters?.land_uses, u), remove: { landUses: query.landUses.filter((x) => x !== u) } }))
  if (query.utilities) chips.push({ key: 'ut', text: label(filters?.utilities, query.utilities), remove: { utilities: null } })
  if (query.priceMin || query.priceMax) {
    const text = query.priceMin && query.priceMax
      ? `${money(query.priceMin)} - ${money(query.priceMax)} ${egp}`
      : query.priceMax ? `لحد ${money(query.priceMax)} ${egp}` : `من ${money(query.priceMin ?? 0)} ${egp}`
    chips.push({ key: 'price', text, remove: { priceMin: null, priceMax: null } })
  }
  if (query.areaMin || query.areaMax) {
    chips.push({ key: 'area', text: `${query.areaMin ?? '…'} - ${query.areaMax ?? '…'} م²`, remove: { areaMin: null, areaMax: null } })
  }
  if (query.floor) chips.push({ key: 'floor', text: `الدور: ${FLOOR_BANDS[query.floor].label}`, remove: { floor: null } })
  if (query.garden) chips.push({ key: 'garden', text: 'بجنينة', remove: { garden: false } })
  if (query.ready) chips.push({ key: 'ready', text: 'جاهزة للاستلام', remove: { ready: false } })
  if (chips.length === 0) return null
  return (
    <div className="mb-5 flex flex-wrap items-center gap-2">
      {chips.map((c) => (
        <button
          key={c.key}
          type="button"
          onClick={() => onChange(withFilter(query, c.remove))}
          aria-label={`شيل فلتر ${c.text}`}
          className="flex cursor-pointer items-center gap-2 rounded-full border border-bronze/30 bg-bronze/10 py-1.5 ps-3 pe-2 text-[13px] text-bronze hover:bg-bronze/16"
        >
          {c.text}
          <span className="grid size-[18px] place-items-center rounded-full bg-bronze/18">
            <Icon name="close" size={10} strokeWidth={2.4} />
          </span>
        </button>
      ))}
      <button
        type="button"
        onClick={() => onChange({ ...EMPTY_QUERY, sort: query.sort })}
        className="cursor-pointer px-1.5 text-[13px] text-faint underline underline-offset-4 hover:text-soft"
      >
        امسح الكل
      </button>
    </div>
  )
}

function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (page: number) => void }) {
  const cell = 'grid h-[38px] min-w-[38px] place-items-center rounded-[10px] border text-sm transition'
  return (
    <nav aria-label="الصفحات" className="mt-8 flex justify-center gap-1.5">
      <button
        type="button"
        aria-label="الصفحة اللي قبلها"
        disabled={page <= 1}
        onClick={() => onPage(page - 1)}
        className={cx(cell, 'cursor-pointer border-line text-muted hover:border-line-strong disabled:cursor-not-allowed disabled:opacity-35')}
      >
        <Icon name="chevronStart" />
      </button>
      {pageNumbers(page, pages).map((n, i) =>
        n === 'gap' ? (
          <span key={`gap-${i}`} className={cx(cell, 'border-transparent text-faint')}>
            …
          </span>
        ) : (
          <button
            key={n}
            type="button"
            aria-current={n === page ? 'page' : undefined}
            onClick={() => onPage(n)}
            className={cx(
              cell,
              'cursor-pointer',
              n === page ? 'border-line-strong bg-surface text-cream' : 'border-line text-muted hover:border-line-strong',
            )}
          >
            {n}
          </button>
        ),
      )}
      <button
        type="button"
        aria-label="الصفحة اللي بعدها"
        disabled={page >= pages}
        onClick={() => onPage(page + 1)}
        className={cx(cell, 'cursor-pointer border-line text-muted hover:border-line-strong disabled:cursor-not-allowed disabled:opacity-35')}
      >
        <Icon name="chevronEnd" />
      </button>
    </nav>
  )
}

/** Phones: the same panel in a sheet from the bottom. Escape or the backdrop closes it. */
function FiltersSheet({ total, onClose, one, children }: { total: number | undefined; onClose: () => void; one: string; children: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden' // the page behind must not scroll with the finger
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
    }
  }, [onClose])
  return (
    <div className="fixed inset-0 z-40 lg:hidden">
      <button type="button" aria-label="اقفل الفلاتر" onClick={onClose} className="absolute inset-0 cursor-default bg-ink/70 backdrop-blur-[2px]" />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="الفلاتر"
        className="absolute inset-x-0 bottom-0 flex max-h-[85dvh] flex-col rounded-t-3xl border-t border-line-strong bg-card"
      >
        <div className="mx-auto mt-2.5 mb-1 h-[5px] w-11 rounded-full bg-line-strong" />
        <div className="overflow-y-auto px-5 pb-4">{children}</div>
        <div className="border-t border-line p-4">
          <button
            type="button"
            onClick={onClose}
            className="h-12 w-full cursor-pointer rounded-[14px] bg-linear-to-b from-bronze to-bronze-deep font-semibold text-on-bronze"
          >
            {total === undefined ? 'اعرض النتايج' : `اعرض ${total} ${one}`}
          </button>
        </div>
      </div>
    </div>
  )
}
