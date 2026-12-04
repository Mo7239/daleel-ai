// "الوحدات": every unit — the project filter (every project by default), a search by code, the status chips (with their numbers), building and type filters, 25 a
// page. Each row: the cover, the facts, the status, the photos, the interest ("12 حفظوها · 3 معاينات جاية") and the
// price (read only: it is changed in "الأسعار"). The address keeps the filters, so going back returns to the same list.
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { isApiError, unitsDeskApi, type DeskUnitRow, type DeskUnitsPage, type UnitChoices, type UnitStatusFilter } from '@/lib/api'
import { cx } from '@/lib/cx'

import { ProjectPicker } from '../projects/ProjectPicker'
import { withProject } from '../projects/projectParam'
import { useStaffSession } from '../useStaffSession'
import { STATUS_TONE, withMonth } from './facts'

const CHIPS: { key: UnitStatusFilter; label: string }[] = [
  { key: 'all', label: 'الكل' },
  { key: 'available', label: 'متاحة' },
  { key: 'reserved', label: 'محجوزة' },
  { key: 'sold', label: 'اتباعت' },
]
const TYPING_MS = 300

export function UnitsPage() {
  const { auth } = useStaffSession()
  const api = useMemo(() => unitsDeskApi(auth.client), [auth.client])
  const [params, setParams] = useSearchParams()
  const status = (CHIPS.find((c) => c.key === params.get('status'))?.key ?? 'all') as UnitStatusFilter
  const project = params.get('project')
  const building = params.get('building')
  const type = params.get('type')
  const page = Math.max(1, Number(params.get('page')) || 1)
  const q = params.get('q') ?? ''
  const [typed, setTyped] = useState(q)
  const [data, setData] = useState<DeskUnitsPage | null>(null)
  const [choices, setChoices] = useState<UnitChoices | null>(null)
  const [error, setError] = useState<string | null>(null)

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
    // a project's own buildings; with every project shown, only the types (the same everywhere) are used
    api.choices(project).then(setChoices).catch(() => {})
  }, [api, project])
  useEffect(() => {
    const ctrl = new AbortController()
    api
      .search({ q, status, building, type, page, project }, ctrl.signal)
      .then((d) => (setData(d), setError(null)))
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الوحدات.'))
    return () => ctrl.abort()
  }, [api, q, status, building, type, page, project])

  const back = `?${params}`
  const counts = data?.counts
  return (
    <div className="mx-auto max-w-[1300px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] font-bold">الوحدات</h1>
          <p className="mt-1.5 text-sm text-muted">
            {counts ? `${counts.all} وحدة · ${counts.available} متاحة · ${counts.reserved} محجوزة · ${counts.sold} اتباعت` : 'كل الوحدات، صورها وبياناتها وحالتها.'}
          </p>
        </div>
        <Link to={`/units/new${withProject(project)}`} className="inline-flex h-11 items-center gap-2 rounded-xl bg-bronze px-5 text-sm font-semibold text-on-bronze hover:brightness-105">
          <Icon name="plus" size={17} />
          وحدة جديدة
        </Link>
      </div>

      <ProjectPicker value={project} onChange={(code) => change({ project: code, building: null })} mode="filter" className="mt-5" />
      <div className="mt-3 flex flex-col gap-3 lg:flex-row lg:items-center">
        <label className="flex h-11 items-center gap-2.5 rounded-xl border border-line-strong bg-card px-3.5 focus-within:border-bronze/60 lg:w-[260px]">
          <span className="sr-only">دوّر بالكود</span>
          <input value={typed} dir="ltr" onChange={(e) => setTyped(e.target.value)} placeholder="A-019" className="h-full w-full bg-transparent text-end uppercase outline-none placeholder:text-faint" />
        </label>
        {project && (
          <select aria-label="العمارة" value={building ?? ''} onChange={(e) => change({ building: e.target.value || null })} className="h-11 rounded-xl border border-line-strong bg-card px-3 text-sm outline-none">
            <option value="">كل العماير</option>
            {choices?.buildings.map((b) => (
              <option key={b.id} value={b.id}>
                عمارة {b.code} · {b.phase_ar}
              </option>
            ))}
          </select>
        )}
        <select aria-label="النوع" value={type ?? ''} onChange={(e) => change({ type: e.target.value || null })} className="h-11 rounded-xl border border-line-strong bg-card px-3 text-sm outline-none">
          <option value="">كل الأنواع</option>
          {choices?.types.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>
      </div>
      <nav aria-label="الحالة" className="mt-3 flex flex-wrap gap-2">
        {CHIPS.map((c) => (
          <button
            key={c.key}
            type="button"
            aria-pressed={c.key === status}
            onClick={() => change({ status: c.key === 'all' ? null : c.key })}
            className={cx('h-9 cursor-pointer rounded-xl border px-3.5 text-sm transition', c.key === status ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}
          >
            {c.label}
          </button>
        ))}
      </nav>
      {error && <Alert className="mt-4">{error}</Alert>}
      {!data && !error && <p className="py-10 text-center text-muted">بنجيب الوحدات…</p>}
      {data && data.rows.length === 0 && <p className="mt-5 rounded-2xl border border-line bg-card px-5 py-12 text-center text-sm text-muted">مفيش وحدات بالشكل ده.</p>}
      {data && data.rows.length > 0 && (
        <>
          <div className="mt-5 overflow-hidden rounded-2xl border border-line bg-card">
            <table className="w-full text-sm">
              <thead className="hidden border-b border-line text-[12px] text-faint md:table-header-group">
                <tr>
                  {['الوحدة', 'النوع', 'الدور والمساحة', 'الفيو', 'الحالة', 'الصور', 'الاهتمام', 'السعر'].map((h) => (
                    <th key={h} className="px-4 py-3 text-start font-medium">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r) => (
                  <Row key={r.code} row={r} back={back} showProject={!project} />
                ))}
              </tbody>
            </table>
          </div>
          {data.pages > 1 && (
            <div className="mt-4 flex items-center justify-center gap-3 text-sm">
              <button type="button" disabled={page <= 1} onClick={() => change({ page: String(page - 1) })} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 disabled:opacity-40">
                اللي قبل
              </button>
              <span className="text-muted">
                صفحة {data.page} من {data.pages}
              </span>
              <button type="button" disabled={page >= data.pages} onClick={() => change({ page: String(page + 1) })} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 disabled:opacity-40">
                اللي بعد
              </button>
            </div>
          )}
          <p className="mt-3 text-[12.5px] text-faint">السعر هنا للعرض بس: تعديله في "الأسعار" وبموافقة الأدمن.</p>
        </>
      )}
    </div>
  )
}

const floorAr = (n: number) => (n === 0 ? 'الأرضي' : `الدور ${n}`)

function Row({ row: r, back, showProject }: { row: DeskUnitRow; back: string; showProject: boolean }) {
  return (
    <tr className="relative grid grid-cols-[64px_1fr] gap-x-3 border-b border-line px-4 py-3 last:border-0 hover:bg-cream/3 md:table-row md:p-0">
      <td className="row-span-3 md:table-cell md:px-4 md:py-3">
        <div className="flex items-center gap-3">
          {r.cover ? <img src={r.cover} alt="" className="h-11 w-16 rounded-lg object-cover" /> : <span className="grid h-11 w-16 place-items-center rounded-lg border border-dashed border-line-strong text-[11px] text-faint">مفيش</span>}
          <span className="hidden md:block">
            <Link to={`/units/${r.code}`} state={{ back }} className="font-semibold after:absolute after:inset-0 hover:text-bronze">
              <bdi dir="ltr">{r.code}</bdi>
            </Link>
            {showProject && <span className="block text-[12px] text-faint">{r.project_ar}</span>}
          </span>
        </div>
      </td>
      <td className="md:hidden">
        <Link to={`/units/${r.code}`} state={{ back }} className="font-semibold after:absolute after:inset-0">
          <bdi dir="ltr">{r.code}</bdi>
        </Link>
        <span className={cx('ms-2 rounded-md px-2 py-0.5 text-[12px]', STATUS_TONE[r.status])}>{r.status_ar}</span>
        {showProject && <span className="ms-2 text-[12px] text-faint">{r.project_ar}</span>}
      </td>
      <td className="text-[13px] text-soft md:table-cell md:px-4 md:py-3 md:text-sm">{r.type_ar}{r.furnishing_ar && <span className="text-faint"> · {r.furnishing_ar}</span>}{r.land_use_ar && <span className="text-faint"> · {r.land_use_ar}</span>}<span className="md:hidden"> · {floorAr(r.floor)} · {r.area_m2} م²</span></td>
      <td className="hidden text-soft md:table-cell md:px-4 md:py-3">
        {floorAr(r.floor)} · {r.area_m2} م²
      </td>
      <td className="hidden text-soft md:table-cell md:px-4 md:py-3">{r.view_ar}</td>
      <td className="hidden md:table-cell md:px-4 md:py-3">
        <span className={cx('rounded-md px-2 py-0.5 text-[12.5px]', STATUS_TONE[r.status])}>{r.status_ar}</span>
        {!r.listed && <span className="ms-1.5 rounded-md bg-bronze/12 px-2 py-0.5 text-[12px] text-bronze">مخفية</span>}
      </td>
      <td className="hidden text-soft md:table-cell md:px-4 md:py-3">
        {r.photos}
        {!r.has_video && <span className="text-late-text"> · مفيش فيديو</span>}
      </td>
      <td className="text-[12.5px] text-soft md:table-cell md:px-4 md:py-3 md:text-[13px]">
        {r.favorites} حفظوها
        {r.upcoming > 0 && <span className="text-bronze"> · {r.upcoming === 1 ? 'معاينة جاية' : `${r.upcoming} معاينات جاية`}</span>}
      </td>
      <td className="hidden text-[13px] text-muted md:table-cell md:px-4 md:py-3">{withMonth(r.price_ar, r.market)}</td>
    </tr>
  )
}
