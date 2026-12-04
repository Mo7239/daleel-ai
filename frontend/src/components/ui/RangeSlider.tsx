// A two-handle range ("from … to …") made of two native range inputs on one track: keyboard, screen readers and
// touch work as the browser made them, and in RTL the minimum sits on the right by itself.
//
// Dragging updates the numbers live; the change is COMMITTED (the list reloads) only after the hand rests for a
// moment — sliding across the price range must not send 40 requests.
import { useEffect, useRef, useState } from 'react'

import { cx } from '@/lib/cx'

const COMMIT_AFTER_MS = 400

/** Input:
 *  min / max / step  the track's bounds (from the API's real data)
 *  value             the chosen [from, to]; null = that end is open (no filter on it)
 *  onCommit          the settled choice; an end back at the bound becomes null again
 *  format            how a number is written under the track ("9,500,000")
 *  label             what is being chosen ("السعر"), read by screen readers */
type RangeSliderProps = {
  min: number
  max: number
  step: number
  value: [number | null, number | null]
  onCommit: (from: number | null, to: number | null) => void
  format: (n: number) => string
  label: string
}

const THUMB =
  'pointer-events-none absolute inset-0 h-7 w-full appearance-none bg-transparent outline-none ' +
  '[&::-webkit-slider-thumb]:pointer-events-auto [&::-webkit-slider-thumb]:size-[19px] [&::-webkit-slider-thumb]:cursor-grab ' +
  '[&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:border-4 ' +
  '[&::-webkit-slider-thumb]:border-bronze [&::-webkit-slider-thumb]:bg-cream [&::-webkit-slider-thumb]:shadow-[0_2px_8px_rgb(0_0_0/0.5)] ' +
  '[&::-moz-range-thumb]:pointer-events-auto [&::-moz-range-thumb]:size-[11px] [&::-moz-range-thumb]:cursor-grab ' +
  '[&::-moz-range-thumb]:rounded-full [&::-moz-range-thumb]:border-4 [&::-moz-range-thumb]:border-bronze [&::-moz-range-thumb]:bg-cream ' +
  'focus-visible:[&::-webkit-slider-thumb]:outline-2 focus-visible:[&::-webkit-slider-thumb]:outline-offset-2 ' +
  'focus-visible:[&::-webkit-slider-thumb]:outline-bronze-line'

export function RangeSlider({ min, max, step, value, onCommit, format, label }: RangeSliderProps) {
  const [from, setFrom] = useState(value[0] ?? min)
  const [to, setTo] = useState(value[1] ?? max)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  // The URL changed from outside (Back button, "امسح الكل"): show it. Done while rendering (React's pattern for
  // "state that follows a prop"), keyed by the two numbers: the parent re-rendering while the list loads must not
  // jump the handles back mid-drag.
  const shown = `${value[0]}:${value[1]}:${min}:${max}`
  const [synced, setSynced] = useState(shown)
  if (synced !== shown) {
    setSynced(shown)
    setFrom(value[0] ?? min)
    setTo(value[1] ?? max)
  }

  useEffect(() => () => clearTimeout(timer.current), [])

  const settle = (nextFrom: number, nextTo: number) => {
    clearTimeout(timer.current)
    timer.current = setTimeout(
      () => onCommit(nextFrom <= min ? null : nextFrom, nextTo >= max ? null : nextTo),
      COMMIT_AFTER_MS,
    )
  }

  const span = Math.max(max - min, 1)
  const start = ((from - min) / span) * 100
  const end = ((to - min) / span) * 100

  return (
    <div>
      <div className="relative mx-1.5 h-7">
        <div className="absolute inset-x-0 top-[13px] h-[3px] rounded-full bg-graphite-deep" />
        <div
          className="absolute top-[13px] h-[3px] rounded-full bg-bronze"
          style={{ insetInlineStart: `${start}%`, width: `${Math.max(end - start, 0)}%` }}
        />
        <input
          type="range"
          aria-label={`${label}: من`}
          min={min}
          max={max}
          step={step}
          value={from}
          onChange={(e) => {
            const next = Math.min(Number(e.target.value), to)
            setFrom(next)
            settle(next, to)
          }}
          className={cx(THUMB, from > max - span * 0.1 && 'z-10')} // near the end: keep it grabbable
        />
        <input
          type="range"
          aria-label={`${label}: لحد`}
          min={min}
          max={max}
          step={step}
          value={to}
          onChange={(e) => {
            const next = Math.max(Number(e.target.value), from)
            setTo(next)
            settle(from, next)
          }}
          className={THUMB}
        />
      </div>
      <div className="mt-1.5 flex justify-between text-[12.5px] text-muted" aria-live="polite">
        <span>{format(from)}</span>
        <span>{format(to)}</span>
      </div>
    </div>
  )
}
