// The 3D tour on "وحدة جديدة" (batch T3): the layout that fits it (worked out live from the type, bathrooms and
// finishing filled in above), another of the project's layouts, or none. A new layout for it is uploaded from its
// page once it is saved, or from the project's layouts.
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { fittingLayout, type LayoutRow, type TourChoice } from '@/lib/api'
import { cx } from '@/lib/cx'

type Props = {
  project: string
  layouts: LayoutRow[]
  type: string
  bathrooms: number | null
  finishing: string
  value: TourChoice
  onChange: (v: TourChoice) => void
}

export function TourFields({ project, layouts, type, bathrooms, finishing, value, onChange }: Props) {
  const fit = type && finishing ? fittingLayout(layouts, type, bathrooms, finishing) : null
  const others = layouts.filter((l) => l.code !== fit?.code)
  const row = (mode: TourChoice['mode'], title: string, note: string | null, extra?: ReactNode) => (
    <label className={cx('flex cursor-pointer flex-wrap items-center gap-3 rounded-[14px] border px-3.5 py-2.5', value.mode === mode ? 'border-bronze/60 bg-bronze/7' : 'border-line-strong hover:bg-cream/3')}>
      <input type="radio" name="new-unit-tour" checked={value.mode === mode} onChange={() => onChange(mode === 'layout' ? { mode, layout: value.layout || (others[0]?.code ?? null) } : { mode })} className="size-[18px] accent-bronze" />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-semibold">{title}</span>
        {note && <span className="block text-[12.5px] text-muted">{note}</span>}
      </span>
      {extra}
    </label>
  )
  return (
    <div>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">
          الجولة 3D <span className="text-[13px] font-normal text-faint">· اختياري</span>
        </h2>
        <Link to={`/projects/${encodeURIComponent(project)}/layouts`} className="text-[13px] text-muted hover:text-bronze">
          نماذج المشروع
        </Link>
      </div>
      <div role="radiogroup" aria-label="جولة الوحدة" className="mt-3 flex flex-col gap-2">
        {row('auto', fit ? `النموذج المطابق: ${fit.code}` : 'النموذج المطابق', fit ? `${fit.name} · نفس النوع والحمامات والتشطيب` : layouts.length ? 'مفيش نموذج بنفس النوع والحمامات والتشطيب دول' : 'المشروع لسه مالوش نماذج')}
        {others.length > 0 &&
          row(
            'layout',
            'نموذج تاني من نماذج المشروع',
            null,
            value.mode === 'layout' && (
              <select aria-label="النموذج" value={value.layout ?? ''} onChange={(e) => onChange({ mode: 'layout', layout: e.target.value })} className="h-9 rounded-lg border border-line-strong bg-ink/40 px-2 text-sm">
                {others.map((o) => (
                  <option key={o.code} value={o.code}>
                    {o.code} · {o.name}
                  </option>
                ))}
              </select>
            ),
          )}
        {row('none', 'من غير جولة', null)}
      </div>
      <p className="mt-2 text-[12px] text-faint">نموذج جديد خاص بالوحدة دي بيترفع من صفحتها بعد ما تتحفظ.</p>
    </div>
  )
}
