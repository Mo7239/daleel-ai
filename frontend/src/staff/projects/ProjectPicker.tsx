// The project picker shared by every dashboard page that works on ONE project (documents, viewings, a new listing,
// the units list). The choice lives in the address (?project=RH), so going back or sharing the link keeps it.
// mode "listing": only projects that take listings can be picked; the others show why ("مستني أول مستند عربي").
// mode "filter": an extra "كل المشاريع" entry (value null).
import { useEffect, useMemo, useRef, useState } from 'react'

import { Icon } from '@/components/ui/Icon'
import { projectsApi, type ProjectOption } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useStaffSession } from '../useStaffSession'

type Props = {
  value: string | null // null: the main project ("any"/"listing") or every project ("filter")
  onChange: (code: string | null) => void
  mode?: 'any' | 'listing' | 'filter'
  onLoaded?: (options: ProjectOption[]) => void
  className?: string
}

export function ProjectPicker({ value, onChange, mode = 'any', onLoaded, className }: Props) {
  const { auth } = useStaffSession()
  const api = useMemo(() => projectsApi(auth.client), [auth.client])
  const [options, setOptions] = useState<ProjectOption[] | null>(null)
  const loaded = useRef(onLoaded)
  useEffect(() => {
    loaded.current = onLoaded
  })

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .options(undefined, ctrl.signal)
      .then((o) => (setOptions(o), loaded.current?.(o)))
      .catch(() => {})
    return () => ctrl.abort()
  }, [api])

  const shown = value ?? (mode === 'filter' ? null : (options?.find((o) => o.main)?.code ?? null))
  const current = options?.find((o) => o.code === shown)
  const usable = (o: ProjectOption) => (mode === 'listing' ? o.takes_listings : true)
  const ready = options?.filter(usable) ?? []
  const rest = options?.filter((o) => !usable(o)) ?? []

  return (
    <div className={cx('flex w-fit max-w-full items-center gap-3 rounded-2xl border border-line-strong bg-card px-4 py-2.5', className)}>
      <Icon name="building" size={18} className="shrink-0 text-bronze" />
      <div className="min-w-0">
        <select
          aria-label="المشروع"
          value={shown ?? ''}
          onChange={(e) => onChange(e.target.value || null)}
          disabled={!options}
          className="max-w-[300px] cursor-pointer bg-transparent text-[15px] font-semibold text-cream outline-none"
        >
          {!options && <option value={shown ?? ''}>بنجيب المشاريع…</option>}
          {mode === 'filter' && <option value="">كل المشاريع</option>}
          {mode === 'listing' && !shown && <option value="">اختار المشروع</option>}
          {ready.length > 0 && (
            <optgroup label={mode === 'listing' ? 'جاهزة للإعلانات' : 'المشاريع'}>
              {ready.map((o) => (
                <option key={o.code} value={o.code}>
                  {o.name} · {o.market_ar}
                </option>
              ))}
            </optgroup>
          )}
          {rest.length > 0 && (
            <optgroup label="مش جاهزة لسه">
              {rest.map((o) => (
                <option key={o.code} value={o.code} disabled>
                  {o.name} · {o.why_not_ar}
                </option>
              ))}
            </optgroup>
          )}
        </select>
        {current && (
          <span className="block text-[12px] text-faint">
            {current.place_ar}
            {!current.ready && <span className="text-warn-text"> · {current.why_not_ar}</span>}
          </span>
        )}
      </div>
    </div>
  )
}
