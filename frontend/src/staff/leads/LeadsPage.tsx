// "الأقرب للشراء" (batch L3), for the whole team: every active customer the ML lead score has scored, the likeliest
// to reserve or buy first, as cards. Each card shows the score, its band and its reasons (what brings them closer,
// what holds them back) — enough to know whom to call and what to say. The customer's name opens why: the SHAP
// waterfall of their score. Tabs by band, a search by name; the address keeps both.
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { BAND_AR, isApiError, leadScoreApi, type LeadBand, type ScoredLead } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Meter } from '../insights/charts'
import { COLOR } from '../insights/numbers'
import { useStaffSession } from '../useStaffSession'
import { BandChip, Reasons } from './bits'
import { pct } from './format'
import { ExplainModal } from './ExplainModal'

const TABS: (LeadBand | 'all')[] = ['all', 'hot', 'warm', 'cold']

function ago(iso: string): string {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000))
  if (minutes < 60) return minutes <= 1 ? 'دلوقتي' : `من ${minutes} دقيقة`
  const hours = Math.round(minutes / 60)
  return hours < 24 ? (hours === 1 ? 'من ساعة' : hours === 2 ? 'من ساعتين' : `من ${hours} ساعات`) : `من ${Math.round(hours / 24)} يوم`
}

export function LeadsPage() {
  const { me, auth } = useStaffSession()
  const api = useMemo(() => leadScoreApi(auth.client), [auth.client])
  const [params, setParams] = useSearchParams()
  const tab = (TABS.find((t) => t === params.get('band')) ?? 'all') as LeadBand | 'all'
  const q = params.get('q') ?? ''
  const [rows, setRows] = useState<ScoredLead[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<ScoredLead | null>(null)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .leads(null, 200, ctrl.signal)
      .then((r) => (setRows(r), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب التقييم.'))
    return () => ctrl.abort()
  }, [api])

  const set = (next: Record<string, string | null>) => {
    const p = new URLSearchParams(params)
    for (const [k, v] of Object.entries(next)) if (v) p.set(k, v); else p.delete(k)
    setParams(p, { replace: true })
  }
  const count = (b: LeadBand | 'all') => (rows ?? []).filter((r) => b === 'all' || r.band === b).length
  const shown = (rows ?? []).filter((r) => (tab === 'all' || r.band === tab) && (!q || r.name.includes(q)))
  const top = rows?.[0]?.probability ?? 1
  const last = rows?.length ? rows.reduce((a, r) => (r.scored_at > a ? r.scored_at : a), rows[0]!.scored_at) : null

  return (
    <div className="mx-auto max-w-[1300px]">
      <h1 className="font-kufi text-[28px] font-bold">الأقرب للشراء</h1>
      <p className="mt-1.5 text-sm text-muted">
        موديل التقييم بيحسب لكل عميل نشط احتمال إنه يحجز أو يشتري خلال 30 يوم، وبيقول ليه. ابدأ بالساخنين.{last ? ` آخر تقييم ${ago(last)}.` : ''}
      </p>

      <div className="mt-5 flex flex-col gap-3 lg:flex-row lg:items-center">
        <nav aria-label="التصنيف" className="flex flex-wrap gap-2">
          {TABS.map((t) => (
            <button
              key={t}
              type="button"
              aria-pressed={t === tab}
              onClick={() => set({ band: t === 'all' ? null : t })}
              className={cx('flex h-9 cursor-pointer items-center gap-2 rounded-xl border px-3.5 text-sm transition', t === tab ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}
            >
              {t === 'all' ? 'الكل' : BAND_AR[t]}
              <span className="tabular text-[12px] opacity-70">{count(t)}</span>
            </button>
          ))}
        </nav>
        <label className="flex h-10 flex-1 items-center gap-2.5 rounded-xl border border-line-strong bg-card px-3.5 focus-within:border-bronze/60 lg:max-w-sm lg:ms-auto">
          <Icon name="filter" size={16} className="text-faint" />
          <span className="sr-only">دوّر بالاسم</span>
          <input value={q} onChange={(e) => set({ q: e.target.value || null })} placeholder="دوّر بالاسم" className="h-full flex-1 bg-transparent text-sm outline-none placeholder:text-faint" />
        </label>
      </div>

      {error && <Alert className="mt-4">{error}</Alert>}
      {!rows && !error && <div aria-busy className="mt-6 h-64 animate-pulse rounded-2xl bg-card" />}
      {rows && rows.length === 0 && (
        <div className="mt-6 rounded-2xl border border-line bg-card px-6 py-12 text-center">
          <p className="text-sm text-muted">التقييم لسه ماتعملش: محتاج إصدار مفعّل من موديل التقييم، وبعدها بيتحسب لوحده كل ساعة.</p>
          {me?.role === 'admin' && (
            <Link to="/lead-model" className="mt-3 inline-block text-sm text-bronze hover:underline">
              روح لموديل التقييم
            </Link>
          )}
        </div>
      )}
      {rows && rows.length > 0 && shown.length === 0 && <p className="mt-6 text-center text-sm text-muted">مفيش عملاء بالشكل ده.</p>}

      <ul className="mt-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {shown.map((r, i) => (
          <li key={r.lead_id} aria-label={r.name} className="animate-rise flex flex-col rounded-2xl border border-line bg-card p-5" style={{ animationDelay: `${Math.min(i, 12) * 35}ms` }}>
            <div className="flex items-start justify-between gap-3">
              <button type="button" onClick={() => setOpen(r)} className="group min-w-0 cursor-pointer text-start" title="ليه النسبة دي؟">
                <span className="block truncate text-[16px] font-semibold group-hover:text-bronze">{r.name}</span>
                <span className="mt-0.5 flex items-center gap-1 text-[11.5px] text-faint group-hover:text-bronze/80">
                  <Icon name="chart" size={12} /> ليه النسبة دي؟
                </span>
              </button>
              <BandChip band={r.band} />
            </div>
            <div className="mt-4 flex items-end gap-3">
              <p className="text-[30px] leading-none font-semibold tabular">{pct(r.probability)}</p>
              <span className="flex-1 pb-1.5">
                <Meter value={r.probability} max={top} color={r.band === 'cold' ? '#8a8378' : COLOR.a} />
              </span>
            </div>
            <div className="mt-4 flex-1">
              <Reasons up={r.reasons_for} down={r.reasons_against.slice(0, 2)} compact />
            </div>
            <div className="mt-4 flex items-center justify-between border-t border-line/60 pt-3 text-[11.5px] text-faint">
              <span>
                اتقيّم {ago(r.scored_at)} · {r.project_code}
              </span>
              <Link to={`/customers/${r.customer_id}`} className="text-soft hover:text-bronze">
                صفحة العميل
              </Link>
            </div>
          </li>
        ))}
      </ul>

      {open && <ExplainModal customerId={open.customer_id} name={open.name} onClose={() => setOpen(null)} />}
    </div>
  )
}
