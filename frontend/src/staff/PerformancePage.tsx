// "أداء الفريق" (admins only): for a period (آخر 7 أيام · آخر 30 يوم · الشهر ده), the team's totals and each member's
// numbers — requests taken and closed, the usual (median) time to take one, how many were on time, "اتفقنا",
// viewings attended / no-show, reminders past due now. Clicking a member shows how they closed their requests, the
// longest late one, and the prices and offers they prepared. Every number is a count from what was recorded.
import { useEffect, useMemo, useState } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { isApiError, teamApi, type MemberPerf, type Performance, type PerfPeriod } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useStaffSession } from './useStaffSession'

const PERIODS: { key: PerfPeriod; label: string }[] = [
  { key: '7d', label: 'آخر 7 أيام' },
  { key: '30d', label: 'آخر 30 يوم' },
  { key: 'month', label: 'الشهر ده' },
]
const COLS = ['الموظف', 'استلم', 'قفل', 'وقت الاستلام المعتاد', 'في الميعاد', 'اتفقنا', 'معاينات حضر / محضرش', 'تذكيرات متأخرة']

export function PerformancePage() {
  const { me, auth } = useStaffSession()
  const api = useMemo(() => teamApi(auth.client), [auth.client])
  const [params, setParams] = useSearchParams()
  const period = (PERIODS.find((p) => p.key === params.get('period'))?.key ?? '30d') as PerfPeriod
  const chosen = params.get('who')
  const [data, setData] = useState<Performance | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .performance(period, ctrl.signal)
      .then((d) => (setData(d), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الأرقام.'))
    return () => ctrl.abort()
  }, [api, period])

  if (me && me.role !== 'admin') return <Navigate to="/" replace />
  const shown = data && data.period === period ? data : null
  const member = shown?.members.find((m) => m.id === chosen) ?? null
  const pick = (next: { period?: PerfPeriod; who?: string | null }) => {
    const p = next.period ?? period
    const w = next.who === undefined ? chosen : next.who
    setParams({ ...(p === '30d' ? {} : { period: p }), ...(w ? { who: w } : {}) }, { replace: true })
  }

  return (
    <div className="mx-auto max-w-[1300px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] font-bold">أداء الفريق</h1>
          <p className="mt-1.5 text-sm text-muted">من الطلبات والمعاينات والتذكيرات اللي اتسجلت فعلاً في اللوحة{shown ? ` · ${shown.range_ar}` : ''}.</p>
        </div>
        <nav aria-label="الفترة" className="flex flex-wrap gap-2 text-sm">
          {PERIODS.map((p) => (
            <button key={p.key} type="button" aria-pressed={p.key === period} onClick={() => pick({ period: p.key })} className={cx('h-9 cursor-pointer rounded-lg border px-3', p.key === period ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
              {p.label}
            </button>
          ))}
        </nav>
      </div>
      {error && <Alert className="mt-5">{error}</Alert>}
      {shown && (
        <>
          <div className="mt-6 grid grid-cols-2 gap-4 md:grid-cols-4">
            {(
              [
                [String(shown.totals.closed), 'طلب من دليل اتقفل'],
                [shown.totals.pickup_ar ?? '—', 'وقت الاستلام المعتاد'],
                [shown.totals.on_time_pct === null ? '—' : `${shown.totals.on_time_pct}%`, 'اتستلمت في الميعاد'],
                [String(shown.totals.attended), 'معاينة حضرها العميل'],
              ] as const
            ).map(([v, k]) => (
              <div key={k} className="rounded-2xl border border-line bg-card p-5">
                <p className="text-[26px] font-bold">{v}</p>
                <p className="mt-1 text-[13px] text-muted">{k}</p>
              </div>
            ))}
          </div>

          {shown.members.length === 0 ? (
            <p className="mt-5 rounded-2xl border border-dashed border-line-strong px-5 py-12 text-center text-sm text-muted">مفيش موظفين لسه.</p>
          ) : (
            <div className="mt-5 overflow-x-auto rounded-2xl border border-line bg-card">
              <table className="w-full min-w-[900px] text-sm">
                <thead className="text-[12.5px] text-muted">
                  <tr className="border-b border-line">
                    {COLS.map((h) => (
                      <th key={h} className="px-5 py-3 text-start font-medium">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {shown.members.map((m) => (
                    <tr key={m.id} aria-selected={m.id === chosen} onClick={() => pick({ who: m.id === chosen ? null : m.id })} className={cx('cursor-pointer border-b border-line/60 last:border-0', m.id === chosen ? 'bg-bronze/6' : 'hover:bg-cream/3')}>
                      <td className="px-5 py-3.5">
                        <b>{m.full_name}</b>
                        <span className="ms-2 text-[12px] text-faint">
                          {m.role_ar}
                          {!m.active && ' · موقوف'}
                        </span>
                      </td>
                      <td className="px-5">{m.claimed}</td>
                      <td className="px-5">{m.closed}</td>
                      <td className="px-5">{m.pickup_ar ?? '—'}</td>
                      <td className={cx('px-5', m.on_time_pct === null ? 'text-muted' : m.on_time_pct < 90 ? 'text-warn' : 'text-ok')}>{m.on_time_pct === null ? '—' : `${m.on_time_pct}%`}</td>
                      <td className="px-5">{m.agreed}</td>
                      <td className="px-5">
                        {m.attended} / {m.no_show}
                      </td>
                      <td className={cx('px-5', m.late_reminders ? 'text-late-text' : 'text-muted')}>{m.late_reminders}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {member && <MemberDetail m={member} periodAr={shown.period_ar} />}
        </>
      )}
    </div>
  )
}

function MemberDetail({ m, periodAr }: { m: MemberPerf; periodAr: string }) {
  const outcomes = Object.entries(m.outcomes)
  return (
    <section aria-label={`تفاصيل ${m.full_name}`} className="mt-5 rounded-2xl border border-line bg-card p-5">
      <h2 className="font-semibold">
        {m.full_name} · {periodAr}
      </h2>
      <div className="mt-4 grid gap-4 text-sm md:grid-cols-3">
        <div className="rounded-xl bg-cream/4 p-4">
          <p className="text-[12.5px] text-muted">نتايج الطلبات اللي قفلها</p>
          <p className="mt-2">{outcomes.length ? outcomes.map(([k, n]) => `${k} ${n}`).join(' · ') : 'مقفلش طلبات في الفترة دي.'}</p>
        </div>
        <div className="rounded-xl bg-cream/4 p-4">
          <p className="text-[12.5px] text-muted">طلبات استلمها بعد ميعادها</p>
          <p className="mt-2">
            {m.late === 0 ? (
              'ولا طلب.'
            ) : (
              <>
                {m.late}
                {m.longest_late && (
                  <>
                    {' '}
                    · أطولها {m.longest_late.late_ar}{' '}
                    <Link to={`/requests/${m.longest_late.code}`} className="text-bronze hover:underline" onClick={(e) => e.stopPropagation()}>
                      (<bdi dir="ltr">{m.longest_late.code}</bdi>)
                    </Link>
                  </>
                )}
              </>
            )}
          </p>
        </div>
        <div className="rounded-xl bg-cream/4 p-4">
          <p className="text-[12.5px] text-muted">أسعار وعروض</p>
          <p className="mt-2">
            جهّز {m.prices_sent} طلب أسعار (اتوافق على {m.prices_live}) · {m.offers_sent} عرض (اشتغل منهم {m.offers_live})
          </p>
        </div>
      </div>
    </section>
  )
}
