// One unit's 3D tour on its page (batch T3): the layout that fits it (auto: the same type, bathrooms and
// finishing), another of its project's layouts, a new one uploaded for it, or no tour. Saved on its own button.
import { useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { Button } from '@/components/ui/Button'
import type { ApiClient } from '@/lib/api/client'
import { isApiError, toursApi, type DeskUnit, type TourMode, type UnitChoices, type UnitTour } from '@/lib/api'
import { cx } from '@/lib/cx'

import { LayoutDialog } from '../projects/LayoutDialog'
import { LayoutPreview } from '../projects/LayoutPreview'

type Pick = { mode: TourMode; layout: string }
const pickOf = (t: UnitTour): Pick => ({ mode: t.mode, layout: t.mode === 'layout' ? (t.layout ?? '') : '' })

export function TourSection({ unit, start, choices, client, onSaved }: { unit: DeskUnit; start: UnitTour; choices: UnitChoices | null; client: ApiClient; onSaved: (msg: string) => void }) {
  const api = useMemo(() => toursApi(client), [client])
  const [saved, setSaved] = useState(start)
  const [pick, setPick] = useState<Pick>(pickOf(start))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [preview, setPreview] = useState<string | null>(null)
  const was = pickOf(saved)
  const dirty = pick.mode !== was.mode || (pick.mode === 'layout' && pick.layout !== was.layout)
  const others = saved.options.filter((o) => o.code !== saved.fits)

  const save = async (next: Pick = pick) => {
    setBusy(true)
    setError(null)
    try {
      const out = await api.setUnitTour(unit.code, next.mode === 'layout' ? { mode: 'layout', layout: next.layout } : { mode: next.mode })
      setSaved(out)
      setPick(pickOf(out))
      onSaved(out.layout ? `الوحدة بتعرض النموذج ${out.layout} دلوقتي.` : 'الوحدة من غير جولة دلوقتي.')
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نحفظ الجولة.')
    } finally {
      setBusy(false)
    }
  }

  const option = (mode: TourMode, title: string, note: string | null, extra?: ReactNode) => (
    <label className={cx('flex cursor-pointer flex-wrap items-center gap-3 rounded-[14px] border px-3.5 py-3', pick.mode === mode ? 'border-bronze/60 bg-bronze/7' : 'border-line-strong hover:bg-cream/3')}>
      <input type="radio" name={`tour-${unit.code}`} checked={pick.mode === mode} onChange={() => setPick({ mode, layout: mode === 'layout' ? (pick.layout || (others[0]?.code ?? '')) : '' })} className="size-[18px] accent-bronze" />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-semibold">{title}</span>
        {note && <span className="block text-[12.5px] text-muted">{note}</span>}
      </span>
      {extra}
    </label>
  )
  const peek = (code: string | null) =>
    code ? (
      <button type="button" onClick={(e) => (e.preventDefault(), setPreview(code))} className="cursor-pointer text-[13px] text-bronze hover:underline">
        معاينة
      </button>
    ) : null
  const fit = saved.options.find((o) => o.code === saved.fits)

  return (
    <section aria-label="الجولة 3D" className="rounded-2xl border border-line bg-card p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">
          الجولة 3D <span className="text-[13px] font-normal text-faint">· اختياري</span>
        </h2>
        <Link to={`/projects/${encodeURIComponent(unit.project)}/layouts`} className="text-[13px] text-muted hover:text-bronze">
          نماذج {unit.project_ar}
        </Link>
      </div>
      <p className="mt-1 text-[12.5px] text-faint">
        الحالي: {saved.layout ? `النموذج ${saved.layout}${saved.layout_name ? ` (${saved.layout_name})` : ''}` : 'من غير جولة'}
      </p>
      <div role="radiogroup" aria-label="جولة الوحدة" className="mt-3 flex flex-col gap-2.5">
        {option('auto', fit ? `النموذج المطابق: ${fit.code}` : 'النموذج المطابق', fit ? `${fit.name} · نفس النوع والحمامات والتشطيب، والنظام اختاره لوحده` : 'مفيش نموذج في المشروع بنفس النوع والحمامات والتشطيب لسه', peek(saved.fits))}
        {others.length > 0 &&
          option(
            'layout',
            'نموذج تاني من نماذج المشروع',
            null,
            pick.mode === 'layout' && (
              <select aria-label="النموذج" value={pick.layout} onChange={(e) => setPick({ mode: 'layout', layout: e.target.value })} className="h-9 rounded-lg border border-line-strong bg-ink/40 px-2 text-sm">
                {others.map((o) => (
                  <option key={o.code} value={o.code}>
                    {o.code} · {o.name}
                  </option>
                ))}
              </select>
            ),
          )}
        <button type="button" onClick={() => setUploading(true)} disabled={!choices} className="flex cursor-pointer items-center gap-3 rounded-[14px] border border-dashed border-bronze/45 px-3.5 py-3 text-start hover:bg-bronze/5 disabled:opacity-50">
          <Icon name="plus" size={18} className="text-bronze" />
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-semibold">ارفع نموذج جديد للوحدة دي (ZIP)</span>
            <span className="block text-[12.5px] text-muted">بيتضاف لنماذج المشروع، وتقدر تستبدل ملفه بعدين</span>
          </span>
        </button>
        {option('none', 'من غير جولة', 'الوحدة مش هتعرض جولة حتى لو فيه نموذج مطابق')}
      </div>
      {error && <Alert className="mt-3">{error}</Alert>}
      {dirty && (
        <div className="mt-4 flex flex-wrap gap-3">
          <Button fit loading={busy} disabled={pick.mode === 'layout' && !pick.layout} onClick={() => void save()}>
            احفظ الجولة
          </Button>
          <Button fit variant="secondary" disabled={busy} onClick={() => setPick(was)}>
            رجّع زي ما كانت
          </Button>
        </div>
      )}
      {uploading && choices && (
        <LayoutDialog
          api={api}
          project={unit.project}
          types={choices.types}
          finishings={choices.finishings}
          maxMb={choices.max_tour_mb ?? 150}
          start={{ unit_type_code: unit.facts.unit_type_code, bathrooms: unit.facts.bathrooms ?? undefined, finishing: unit.facts.finishing }}
          onClose={() => setUploading(false)}
          onDone={(row) => {
            setUploading(false)
            void save({ mode: 'layout', layout: row.code })
          }}
        />
      )}
      {preview && <LayoutPreview api={api} project={unit.project} layout={preview} onClose={() => setPreview(null)} />}
    </section>
  )
}
