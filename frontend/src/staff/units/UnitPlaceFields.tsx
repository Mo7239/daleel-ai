// A unit's place (batch T1): "نفس مكان المشروع" (ticked by default: the map shows the project's pin, locked), or its
// own pin — a flat for rent somewhere else in the city, say. Used by "وحدة جديدة" and by one unit's page.
import { PinMap } from '@/components/map/PinMap'
import { PlacePicker } from '@/components/map/PlacePicker'
import type { Pin } from '@/lib/api'

export type PlaceValue = { same: boolean; pin: Pin | null }

type Props = {
  value: PlaceValue
  projectPin: Pin | null
  onChange: (v: PlaceValue) => void
  resolve: (link: string) => Promise<Pin>
}

export function UnitPlaceFields({ value, projectPin, onChange, resolve }: Props) {
  return (
    <div>
      <label className="flex cursor-pointer items-center gap-2.5 text-sm">
        <input type="checkbox" checked={value.same} onChange={(e) => onChange({ same: e.target.checked, pin: e.target.checked ? null : (value.pin ?? projectPin) })} className="size-4.5 accent-bronze" />
        نفس مكان المشروع
      </label>
      <p className="mt-1 text-[12px] text-faint">شيل العلامة لو الوحدة في مكان تاني، زي شقة إيجار لوحدها في حتة تانية.</p>
      {value.same ? (
        projectPin ? (
          <PinMap pin={projectPin} label="خريطة: مكان المشروع" className="mt-3 h-44 opacity-80" />
        ) : (
          <p className="mt-3 rounded-xl border border-dashed border-warn/40 px-4 py-3 text-[13px] text-warn-text">المشروع لسه مالوش مكان على الخريطة. الأدمن يحطه من صفحة المشاريع.</p>
        )
      ) : (
        <PlacePicker pin={value.pin} onChange={(pin) => onChange({ same: false, pin })} resolve={resolve} label="خريطة: مكان الوحدة" className="mt-3" />
      )}
    </div>
  )
}
