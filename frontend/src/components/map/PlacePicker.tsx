// The team's pin picker (batch T1): paste a Google Maps link (the pin goes there), or click / drag on the map.
import { useState } from 'react'

import { isApiError, type Pin } from '@/lib/api'

import { PinMap } from './PinMap'

type Props = {
  pin: Pin | null
  onChange: (pin: Pin) => void
  resolve: (link: string) => Promise<Pin>
  label: string
  className?: string
}

export function PlacePicker({ pin, onChange, resolve, label, className }: Props) {
  const [link, setLink] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const fromLink = async () => {
    if (!link.trim()) return
    setBusy(true)
    setError(null)
    try {
      onChange(await resolve(link.trim()))
      setLink('')
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نقرا اللينك. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={className}>
      <div className="flex items-center gap-2 rounded-xl border border-line-strong bg-ink/40 p-1 ps-3">
        <label className="flex min-w-0 flex-1 items-center gap-2 text-[13px] text-faint">
          <span className="shrink-0">لينك جوجل ماب</span>
          <input value={link} dir="ltr" onChange={(e) => setLink(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), void fromLink())} placeholder="https://maps.app.goo.gl/…" className="h-9 min-w-0 flex-1 bg-transparent text-sm text-cream outline-none" />
        </label>
        <button type="button" disabled={busy || !link.trim()} onClick={() => void fromLink()} className="h-9 shrink-0 cursor-pointer rounded-lg bg-surface px-3.5 text-[13px] text-cream hover:bg-cream/10 disabled:cursor-default disabled:opacity-50">
          {busy ? 'بندوّر…' : 'حط الدبوس'}
        </button>
      </div>
      {error && <p role="alert" className="mt-1.5 text-[12.5px] text-late-text">{error}</p>}
      <PinMap pin={pin} onPick={onChange} label={label} className="mt-2.5 h-64" />
      <p className="mt-1.5 text-[12px] text-faint">
        {pin ? (
          <>
            المكان: <bdi dir="ltr">{pin.lat.toFixed(5)}, {pin.lng.toFixed(5)}</bdi> · دوس على الخريطة أو اسحب الدبوس علشان تعدّله
          </>
        ) : (
          'الزق لينك المكان، أو دوس على الخريطة في مكان المشروع'
        )}
      </p>
    </div>
  )
}
