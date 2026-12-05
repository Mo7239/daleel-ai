// A map with one pin (batch T1). Read-only on the site; on the team's forms `onPick` lets them click or drag the pin.
// Leaflet loads only when the map mounts. The pin's coordinates are always written under the map too, so the
// place is readable without the map (a slow network, a screen reader).
import { useEffect, useRef, useState } from 'react'

import { cx } from '@/lib/cx'

import type { LatLng, MapHandle } from './leafletMap'

type Props = {
  pin: LatLng | null
  onPick?: (p: LatLng) => void
  zoom?: number
  className?: string
  label: string
}

export function PinMap({ pin, onPick, zoom = 15, className, label }: Props) {
  const el = useRef<HTMLDivElement>(null)
  const handle = useRef<MapHandle | null>(null)
  const pick = useRef(onPick)
  useEffect(() => {
    pick.current = onPick
  }, [onPick])
  const first = useRef(pin)
  const [failed, setFailed] = useState(false)
  const editable = Boolean(onPick)

  useEffect(() => {
    let live = true
    import('./leafletMap')
      .then(({ mountMap }) => {
        if (!live || !el.current) return
        handle.current = mountMap(el.current, first.current, zoom, editable ? (p) => pick.current?.(round(p)) : undefined)
      })
      .catch(() => live && setFailed(true))
    return () => {
      live = false
      handle.current?.destroy()
      handle.current = null
    }
  }, [zoom, editable])

  useEffect(() => {
    handle.current?.setPin(pin, true)
  }, [pin])

  return (
    <div className={cx('relative isolate overflow-hidden rounded-2xl border border-line bg-[#1b1d1f]', className)}>
      <div ref={el} role="application" aria-label={label} className="absolute inset-0 z-0" />
      {failed && <p className="absolute inset-0 grid place-items-center text-sm text-muted">الخريطة مش راضية تحمّل دلوقتي.</p>}
    </div>
  )
}

const round = (p: LatLng): LatLng => ({ lat: Number(p.lat.toFixed(6)), lng: Number(p.lng.toFixed(6)) })
