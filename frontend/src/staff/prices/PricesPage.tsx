// "الأسعار": today's price of every available unit and what is going on with it (a request waiting, its validity
// ending within 30 days, two sources disagreeing, a new unit waiting for its first price), the units chosen with
// checkboxes for "جهّز تعديل سعر" or "جدّد", and the requests tab (approving is for admins). The site and Daleel keep
// a unit's current price until a change goes live.
import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { isApiError, pricesApi, unitsDeskApi, type PriceBoard, type PriceBoardRow, type PriceBoardView, type PriceRequest, type UnitChoices } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useStaffSession } from '../useStaffSession'
import { ProjectPicker } from '../projects/ProjectPicker'
import { PrepareDialog } from './PrepareDialog'
import { announcePrices } from './events'
import { RequestsPanel } from './RequestsPanel'

const VIEWS: { key: PriceBoardView; label: string }[] = [
  { key: 'all', label: 'الكل' },
  { key: 'expiring', label: 'سعرها قرب يخلص' },
  { key: 'pending', label: 'عليها طلب' },
  { key: 'unpriced', label: 'مستنية أول سعر' },
  { key: 'conflict', label: 'مصدرين مختلفين' },
]
const TYPING_MS = 300

export function PricesPage() {
  const { auth, me } = useStaffSession()
  const api = useMemo(() => pricesApi(auth.client), [auth.client])
  const units = useMemo(() => unitsDeskApi(auth.client), [auth.client])
  const admin = me?.role === 'admin'
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') === 'requests' ? 'requests' : 'board'
  const view = (VIEWS.find((v) => v.key === params.get('view'))?.key ?? 'all') as PriceBoardView
  const project = params.get('project') // one project's board at a time (batch R1)
  const building = params.get('building')
  const page = Math.max(1, Number(params.get('page')) || 1)
  const q = params.get('q') ?? ''
  const [typed, setTyped] = useState(q)
  const [board, setBoard] = useState<PriceBoard | null>(null)
  const [choices, setChoices] = useState<UnitChoices | null>(null)
  const [picked, setPicked] = useState<Map<string, PriceBoardRow>>(new Map())
  const [dialog, setDialog] = useState<'change' | 'renew' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [tick, setTick] = useState(0)

  const change = (next: Record<string, string | null>) => {
    const p = new URLSearchParams(params)
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v)
      else p.delete(k)
    }
    if (!('page' in next)) p.delete('page')
    setParams(p, { replace: true })
  }
  useEffect(() => {
    if (typed === q) return
    const timer = setTimeout(() => change({ q: typed.trim() || null }), TYPING_MS)
    return () => clearTimeout(timer)
  })
  useEffect(() => {
    units.choices(project).then(setChoices).catch(() => {})
  }, [units, project])
  useEffect(() => {
    if (tab !== 'board') return
    const ctrl = new AbortController()
    api
      .board({ q, building, view, page, project }, ctrl.signal)
      .then((b) => (setBoard(b), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الأسعار.'))
    return () => ctrl.abort()
  }, [api, tab, q, building, view, page, project, tick])

  const selectable = (r: PriceBoardRow) => r.listed && r.pending === null
  const toggle = (r: PriceBoardRow) => {
    const next = new Map(picked)
    if (next.has(r.code)) next.delete(r.code)
    else next.set(r.code, r)
    setPicked(next)
  }
  const pageRows = board?.rows.filter(selectable) ?? []
  const allOnPage = pageRows.length > 0 && pageRows.every((r) => picked.has(r.code))
  const done = (r: PriceRequest) => {
    setDialog(null)
    setPicked(new Map())
    setTick((n) => n + 1)
    announcePrices()
    setNotice(r.status === 'approved' ? `اتنزّل (${r.code}) وبقى على الموقع ولدليل ${r.starts_ar === 'النهارده' ? 'من دلوقتي' : `من ${r.starts_ar}`}.` : `اتبعت للأدمن (${r.code}). لحد الموافقة السعر القديم هو اللي ظاهر.`)
  }
  const expiring = board?.counts.expiring ?? 0
  const shown = board && board.project === (project ?? board.project) ? board : null
  const rent = shown?.market === 'rent'
  const pickProject = (code: string | null) => {
    setPicked(new Map()) // a price change is for one project's units
    change({ project: code, building: null })
  }

  return (
    <div className="mx-auto max-w-[1300px]">
      <h1 className="font-kufi text-[28px] font-bold">الأسعار</h1>
      <p className="mt-1.5 text-sm text-muted">{admin ? 'الموظفين بيجهزوا التعديل وانت بتوافق. تعديلك انت بينزل بعد ما تراجعه.' : 'جهّز التعديل والأدمن يوافق عليه. لحد الموافقة الموقع ودليل بيقولوا السعر القديم.'}</p>
      {expiring > 0 && tab === 'board' && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-warn/35 bg-warn/8 px-4 py-3 text-sm">
          <span>
            <span className="font-medium text-warn">{expiring === 1 ? 'فيه وحدة سعرها بيخلص' : `فيه ${expiring} وحدة سعرها بيخلص`} خلال 30 يوم.</span> <span className="text-soft">بعدها الموقع ودليل هيقولوا "السعر بيتحدّث" لحد ما يتجدد.</span>
          </span>
          {view !== 'expiring' && (
            <button type="button" onClick={() => change({ view: 'expiring' })} className="cursor-pointer text-bronze hover:underline">
              اعرضهم
            </button>
          )}
        </div>
      )}
      <nav aria-label="الأقسام" className="mt-5 flex gap-2">
        {(
          [
            ['board', 'الأسعار الحالية'],
            ['requests', 'الطلبات'],
          ] as const
        ).map(([k, label]) => (
          <button key={k} type="button" aria-pressed={tab === k} onClick={() => setParams(k === 'board' ? {} : { tab: k }, { replace: true })} className={cx('h-10 cursor-pointer rounded-xl border px-4 text-sm', tab === k ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
            {label}
          </button>
        ))}
      </nav>
      {notice && (
        <div role="status" className="mt-4 rounded-xl border border-ok/35 bg-ok/8 px-4 py-3 text-sm text-soft">
          {notice}
        </div>
      )}

      {tab === 'requests' ? (
        <RequestsPanel api={api} initial={params.get('code')} onChanged={() => setTick((n) => n + 1)} />
      ) : (
        <>
          <ProjectPicker value={project} onChange={pickProject} className="mt-4" />
          <div className="mt-3 flex flex-col gap-3 lg:flex-row lg:items-center">
            <label className="flex h-10 items-center rounded-xl border border-line-strong bg-card px-3.5 focus-within:border-bronze/60 lg:w-[220px]">
              <span className="sr-only">دوّر بالكود</span>
              <input value={typed} dir="ltr" onChange={(e) => setTyped(e.target.value)} placeholder="A-019" className="h-full w-full bg-transparent text-end uppercase outline-none placeholder:text-faint" />
            </label>
            <select aria-label="العمارة" value={building ?? ''} onChange={(e) => change({ building: e.target.value || null })} className="h-10 rounded-xl border border-line-strong bg-card px-3 text-sm outline-none">
              <option value="">كل العماير</option>
              {choices?.buildings.map((b) => (
                <option key={b.id} value={b.id}>
                  عمارة {b.code} · {b.phase_ar}
                </option>
              ))}
            </select>
            <nav aria-label="اعرض" className="flex flex-wrap gap-2">
              {VIEWS.map((v) => (
                <button key={v.key} type="button" aria-pressed={v.key === view} onClick={() => change({ view: v.key === 'all' ? null : v.key })} className={cx('h-9 cursor-pointer rounded-xl border px-3 text-[13px]', v.key === view ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
                  {v.label}
                  {board && v.key !== 'all' ? ` (${board.counts[v.key]})` : ''}
                </button>
              ))}
            </nav>
          </div>
          {error && <Alert className="mt-4">{error}</Alert>}

          {picked.size > 0 && (
            <div className="sticky top-2 z-10 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-bronze/40 bg-card px-4 py-2.5 text-sm shadow-lg">
              <span>
                اخترت <b>{picked.size === 1 ? 'وحدة' : `${picked.size} وحدات`}</b>{' '}
                <button type="button" onClick={() => setPicked(new Map())} className="ms-2 cursor-pointer text-faint hover:text-soft">
                  الغي الاختيار
                </button>
              </span>
              <span className="flex gap-2">
                <button type="button" onClick={() => setDialog('renew')} className="h-9 cursor-pointer rounded-lg border border-line-strong px-4 hover:bg-cream/5">
                  جدّد
                </button>
                <button type="button" onClick={() => setDialog('change')} className="h-9 cursor-pointer rounded-lg bg-bronze px-4 font-semibold text-on-bronze hover:brightness-105">
                  جهّز تعديل سعر
                </button>
              </span>
            </div>
          )}

          {!board && !error && <p className="py-10 text-center text-muted">بنجيب الأسعار…</p>}
          {board && board.rows.length === 0 && <p className="mt-4 rounded-2xl border border-line bg-card px-5 py-12 text-center text-sm text-muted">مفيش وحدات بالشكل ده.</p>}
          {board && board.rows.length > 0 && (
            <>
              <div className="mt-4 overflow-x-auto rounded-2xl border border-line bg-card">
                <table className="w-full min-w-[760px] text-sm">
                  <thead className="border-b border-line text-[12px] text-faint">
                    <tr>
                      <th className="w-10 px-4 py-3">
                        <input type="checkbox" aria-label="اختار الصفحة كلها" checked={allOnPage} onChange={() => {
                          const next = new Map(picked)
                          for (const r of pageRows) {
                            if (allOnPage) next.delete(r.code)
                            else next.set(r.code, r)
                          }
                          setPicked(next)
                        }} className="size-4 accent-[var(--color-bronze)]" />
                      </th>
                      {['الوحدة', 'النوع والمساحة', rent ? 'الإيجار الشهري' : 'السعر النهارده', ...(rent ? [] : ['سعر المتر']), 'ساري لحد', 'ملاحظة'].map((h) => (
                        <th key={h} className="px-4 py-3 text-start font-medium">
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {board.rows.map((r) => (
                      <tr key={r.code} className={cx('border-b border-line last:border-0', picked.has(r.code) && 'bg-bronze/6')}>
                        <td className="px-4 py-3">
                          <input type="checkbox" aria-label={`اختار ${r.code}`} disabled={!selectable(r)} checked={picked.has(r.code)} onChange={() => toggle(r)} className="size-4 accent-[var(--color-bronze)] disabled:opacity-30" />
                        </td>
                        <td className="px-4 py-3 font-semibold">
                          <bdi dir="ltr">{r.code}</bdi>
                        </td>
                        <td className="px-4 py-3 text-soft">
                          {r.type_ar} · {r.area_m2} م²
                        </td>
                        <td className={cx('px-4 py-3', r.price ? 'font-semibold' : r.listed ? 'text-warn' : 'text-muted')}>{r.price_ar}</td>
                        {!rent && <td className="px-4 py-3 text-muted">{r.per_m2_ar ?? '—'}</td>}
                        <td className={cx('px-4 py-3 text-[13px]', r.expiring ? 'text-warn' : 'text-muted')}>{r.until_ar ?? (r.open_ended ? 'مفتوحة' : '—')}</td>
                        <td className="px-4 py-3 text-[12.5px]">
                          {r.pending && (
                            <button type="button" onClick={() => setParams({ tab: 'requests', code: r.pending!.code }, { replace: true })} className="cursor-pointer rounded-md bg-bronze/12 px-2 py-0.5 text-bronze hover:underline">
                              {r.pending.code}: {r.pending.new_price_ar}
                            </button>
                          )}
                          {!r.listed && !r.pending && <span className="text-muted">مخفية لحد ما يتحطلها سعر</span>}
                          {r.conflict && <span className="text-muted">ملحق مش متأكد منه بسعر تاني</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {board.pages > 1 && (
                <div className="mt-4 flex items-center justify-center gap-3 text-sm">
                  <button type="button" disabled={page <= 1} onClick={() => change({ page: String(page - 1) })} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 disabled:opacity-40">
                    اللي قبل
                  </button>
                  <span className="text-muted">
                    صفحة {board.page} من {board.pages}
                  </span>
                  <button type="button" disabled={page >= board.pages} onClick={() => change({ page: String(page + 1) })} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 disabled:opacity-40">
                    اللي بعد
                  </button>
                </div>
              )}
            </>
          )}
        </>
      )}
      {dialog && <PrepareDialog units={[...picked.values()]} renew={dialog === 'renew'} admin={admin} api={api} onClose={() => setDialog(null)} onDone={done} />}
    </div>
  )
}
