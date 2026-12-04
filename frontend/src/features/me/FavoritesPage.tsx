// المفضلة: the units the customer saved with the heart, newest first. A sold or reserved one stays (faded, with what
// happened to it) until they remove it themselves with "شيل من المفضلة" — or the heart, it does the same.
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'

import { useFavorites } from '@/app/useFavorites'
import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { UnitCard, UnitCardSkeleton } from '@/components/units/UnitCard'
import { isApiError, meApi, type UnitCard as Card } from '@/lib/api'

type Load = { status: 'loading' } | { status: 'ready'; cards: Card[] } | { status: 'error'; message: string }

export function FavoritesPage() {
  const { auth } = useSession()
  const api = useMemo(() => meApi(auth.client), [auth.client])
  const favorites = useFavorites()
  const [load, setLoad] = useState<Load>({ status: 'loading' })

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .favorites(ctrl.signal)
      .then((cards) => setLoad({ status: 'ready', cards }))
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setLoad({ status: 'error', message: isApiError(e) ? e.message : 'مقدرناش نجيب المفضلة دلوقتي.' })
      })
    return () => ctrl.abort()
  }, [api])

  // removed (here or by its heart): gone from the page at once
  const cards = load.status === 'ready' ? load.cards.filter((c) => !favorites.ready || favorites.has(c.code)) : []
  return (
    <section aria-labelledby="favorites-title" className="mt-7">
      <h1 id="favorites-title" className="font-kufi text-[28px] font-bold sm:text-[32px]">
        المفضلة
      </h1>
      <p className="mt-1 text-sm text-muted">الوحدات اللي حفظتها بالقلب. دليل بيعرف إنها عجبتك وبيبني عليها في الشات.</p>

      {load.status === 'error' && <Alert className="mt-6">{load.message}</Alert>}
      {load.status === 'loading' && (
        <div className="mt-6 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <UnitCardSkeleton key={i} />
          ))}
        </div>
      )}
      {load.status === 'ready' && cards.length === 0 && (
        <div className="mt-8 rounded-[18px] border border-dashed border-line-strong px-6 py-12 text-center">
          <Icon name="heart" size={30} className="mx-auto text-bronze/60" />
          <p className="mt-3 font-semibold">لسه مفيش وحدات في المفضلة</p>
          <p className="mt-1 text-sm text-muted">دوس على القلب اللي على أي وحدة علشان تحفظها هنا.</p>
          <Link to="/units" className="mt-5 inline-flex h-10 items-center rounded-xl bg-linear-to-b from-bronze to-bronze-deep px-4 text-sm font-semibold text-on-bronze">
            شوف الوحدات
          </Link>
        </div>
      )}
      {cards.length > 0 && (
        <ul className="mt-6 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {cards.map((card) => (
            <li key={card.code} className="flex flex-col gap-2">
              <UnitCard card={card} />
              <button
                type="button"
                onClick={() => favorites.toggle(card.code)}
                className="flex h-9 cursor-pointer items-center justify-center gap-1.5 self-start rounded-lg px-2 text-[13px] text-muted hover:text-cream"
              >
                <Icon name="close" size={14} />
                شيل من المفضلة
                <span className="sr-only"> ({card.code})</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
