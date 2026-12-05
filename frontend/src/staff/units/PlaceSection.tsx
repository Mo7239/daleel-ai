// One unit's place on its page (batch T1): its project's pin or its own, saved on its own button.
import { useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { isApiError, type DeskUnit, type PlacesApi, type UnitPlace } from '@/lib/api'
import { pinIn } from '@/lib/api/places'

import { UnitPlaceFields, type PlaceValue } from './UnitPlaceFields'

const start = (p: UnitPlace | undefined): PlaceValue => ({ same: p?.same_as_project ?? true, pin: p && !p.same_as_project ? p.pin : null })

export function PlaceSection({ unit, places, onSaved }: { unit: DeskUnit; places: PlacesApi; onSaved: (msg: string) => void }) {
  const [saved, setSaved] = useState<UnitPlace | undefined>(unit.place)
  const [value, setValue] = useState<PlaceValue>(start(unit.place))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const was = start(saved)
  const dirty = value.same !== was.same || (!value.same && (value.pin?.lat !== was.pin?.lat || value.pin?.lng !== was.pin?.lng))

  const save = async () => {
    setBusy(true)
    setError(null)
    try {
      const out = await places.setUnit(unit.code, value.same ? { same_as_project: true } : { same_as_project: false, pin: value.pin ? pinIn(value.pin) : null })
      setSaved(out)
      setValue(start(out))
      onSaved(out.same_as_project ? 'الوحدة بقت في مكان المشروع.' : 'اتحفظ مكان الوحدة.')
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نحفظ المكان.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="مكان الوحدة" className="rounded-2xl border border-line bg-card p-5">
      <h2 className="font-semibold">مكان الوحدة</h2>
      <div className="mt-3">
        <UnitPlaceFields value={value} projectPin={saved?.project_pin ?? null} onChange={setValue} resolve={places.resolve} />
      </div>
      {error && <Alert className="mt-3">{error}</Alert>}
      {dirty && (
        <div className="mt-4 flex flex-wrap gap-3">
          <Button fit loading={busy} disabled={!value.same && !value.pin} onClick={() => void save()}>
            احفظ المكان
          </Button>
          <Button fit variant="secondary" disabled={busy} onClick={() => setValue(was)}>
            رجّع زي ما كان
          </Button>
        </div>
      )}
    </section>
  )
}
