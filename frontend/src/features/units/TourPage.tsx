// "جوه الوحدة" (/units/{code}/tour, batch T3): a unit's 3D tour — its layout's 360° rooms and plan. Anyone with
// the link may open it (a shared link works before signing in); the way back goes to the unit's page, where the
// viewing is booked. Beside it, "اسأل دليل" (TourChat, batch T1b) knows the room the customer stands in.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useOutletContext, useLocation, useParams } from 'react-router'

import type { ShellContext } from '@/app/AppShell'
import { useSession } from '@/app/useSession'
import { TourView, type Spot } from '@/components/tour/TourView'
import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { isApiError, toursApi, type Tour, type TourRoom } from '@/lib/api'

import { TourChat } from './TourChat'

type State = { status: 'loading' } | { status: 'ready'; tour: Tour } | { status: 'missing' } | { status: 'error'; message: string }

export function TourPage() {
  const { code = '' } = useParams()
  const { auth } = useSession()
  const api = useMemo(() => toursApi(auth.client), [auth.client])
  const [state, setState] = useState<State>({ status: 'loading' })
  const spotRef = useRef<Spot | null>(null) // where the customer is: sent with each question to Daleel
  const [roomAr, setRoomAr] = useState<string | null>(null)
  const onRoom = useCallback((r: TourRoom) => setRoomAr(r.name_ar), [])
  const shell = useOutletContext<ShellContext | undefined>()
  const { pathname } = useLocation()
  useEffect(() => shell?.setSection(pathname, null), [shell, pathname])

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .tour(code, ctrl.signal)
      .then((tour) => setState({ status: 'ready', tour }))
      .catch((e: unknown) => {
        if (ctrl.signal.aborted) return
        if (isApiError(e) && e.status === 404) setState({ status: 'missing' })
        else setState({ status: 'error', message: isApiError(e) ? e.message : 'مقدرناش نجيب الجولة دلوقتي.' })
      })
    return () => ctrl.abort()
  }, [api, code])

  const unit = `/units/${encodeURIComponent(code)}`
  return (
    <div className="mx-auto max-w-[1440px] px-4 pt-5 pb-16 sm:px-8 lg:px-12">
      <div className="flex flex-wrap items-center gap-4">
        <Link to={unit} className="inline-flex h-10 items-center gap-1 rounded-full border border-line-strong px-4 text-sm hover:bg-cream/6">
          <Icon name="chevronStart" size={15} />
          رجوع للوحدة
        </Link>
        <div className="order-last w-full min-w-0 sm:order-none sm:w-auto sm:flex-1">
          <h1 className="font-kufi text-[26px] leading-tight font-bold sm:text-[28px]">
            <bdi dir="ltr">{code.toUpperCase()}</bdi> · جوه الوحدة
          </h1>
          {state.status === 'ready' && (
            <p className="mt-0.5 text-sm text-muted">
              {state.tour.name_ar} · {state.tour.rooms.filter((r) => r.pano_url).length} أوض 360
            </p>
          )}
        </div>
        <Link to={unit} className="ms-auto inline-flex h-11 items-center rounded-xl bg-bronze sm:ms-0 px-5 text-sm font-semibold text-on-bronze hover:brightness-110">
          احجز معاينة
        </Link>
      </div>

      <div className="mt-5">
        {state.status === 'loading' && <div aria-label="بنحمّل الجولة" className="h-[62vh] min-h-[360px] animate-pulse rounded-[22px] bg-surface lg:h-[600px]" />}
        {state.status === 'missing' && (
          <div className="rounded-2xl border border-line bg-card p-8 text-center">
            <p className="text-lg font-semibold">الوحدة دي مالهاش جولة لسه</p>
            <p className="mt-2 text-muted">صورها والفيديو بتاعها موجودين في صفحتها.</p>
            <Link to={unit} className="mt-5 inline-block rounded-xl border border-line-strong px-5 py-2.5 text-sm hover:bg-cream/8">
              افتح صفحة الوحدة
            </Link>
          </div>
        )}
        {state.status === 'error' && <Alert>{state.message}</Alert>}
        {state.status === 'ready' && (
          <TourView key={state.tour.layout} tour={state.tour} spotRef={spotRef} onRoom={onRoom} aside={<TourChat code={code.toUpperCase()} tour={state.tour} spotRef={spotRef} roomAr={roomAr} />} />
        )}
      </div>
    </div>
  )
}
