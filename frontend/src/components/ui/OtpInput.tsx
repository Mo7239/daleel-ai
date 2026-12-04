import { useRef, type ClipboardEvent, type KeyboardEvent } from 'react'

import { cx } from '@/lib/cx'
import { toLatinDigits } from '@/lib/validation/fields'

/** Input of <OtpInput>.
 *  value      — the digits typed so far ("4815"), controlled by the page
 *  onChange   — every change, with the new digits
 *  onComplete — once all `length` digits are in (the page can submit right away)
 *  error      — marks the boxes red (the message itself is shown by the page) */
type OtpInputProps = {
  value: string
  onChange: (value: string) => void
  onComplete?: (code: string) => void
  length?: number
  disabled?: boolean
  error?: boolean
  autoFocus?: boolean
}

/** Six boxes, left-to-right like the code in the email. Typing moves forward, Backspace moves back,
 *  pasting the whole code (even in Arabic digits) fills every box, and phones offer the code from SMS/email. */
export function OtpInput({ value, onChange, onComplete, length = 6, disabled, error, autoFocus }: OtpInputProps) {
  const boxes = useRef<Array<HTMLInputElement | null>>([])
  const digits = Array.from({ length }, (_, i) => value[i] ?? '')

  const focus = (i: number) => boxes.current[Math.max(0, Math.min(i, length - 1))]?.focus()

  const commit = (next: string) => {
    const clean = next.slice(0, length)
    onChange(clean)
    if (clean.length === length) onComplete?.(clean)
  }

  const typeAt = (i: number, raw: string) => {
    const typed = toLatinDigits(raw).replace(/\D/g, '')
    if (!typed) return
    // typing over box i: keep what's before it, put the new digit(s), keep the rest
    const next = (value.slice(0, i) + typed + value.slice(i + typed.length)).slice(0, length)
    commit(next)
    focus(i + typed.length)
  }

  const onKeyDown = (i: number, e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Backspace') {
      e.preventDefault()
      if (digits[i]) commit(value.slice(0, i) + value.slice(i + 1))
      else if (i > 0) {
        commit(value.slice(0, i - 1) + value.slice(i))
        focus(i - 1)
      }
    } else if (e.key === 'ArrowLeft') focus(i - 1) // the boxes are LTR, so arrows keep their real meaning
    else if (e.key === 'ArrowRight') focus(i + 1)
  }

  const onPaste = (e: ClipboardEvent<HTMLInputElement>) => {
    e.preventDefault()
    const pasted = toLatinDigits(e.clipboardData.getData('text')).replace(/\D/g, '').slice(0, length)
    if (!pasted) return
    commit(pasted)
    focus(pasted.length)
  }

  return (
    <div dir="ltr" role="group" aria-label="كود التأكيد" className="flex justify-center gap-2 sm:gap-3">
      {digits.map((digit, i) => (
        <input
          key={i}
          ref={(el) => {
            boxes.current[i] = el
          }}
          value={digit}
          onChange={(e) => typeAt(i, newlyTyped(digit, e.target.value))}
          onKeyDown={(e) => onKeyDown(i, e)}
          onPaste={onPaste}
          onFocus={(e) => e.target.select()}
          inputMode="numeric"
          autoComplete={i === 0 ? 'one-time-code' : 'off'}
          autoFocus={autoFocus && i === 0}
          disabled={disabled}
          aria-label={`الرقم ${i + 1} من ${length}`}
          aria-invalid={error || undefined}
          maxLength={length} // the first box receives the whole code from the phone's suggestion
          className={cx(
            'tabular h-16 w-12 rounded-[14px] border bg-cream/4 text-center text-[26px] font-bold text-cream outline-none transition sm:w-14',
            'focus:border-bronze-line focus:ring-4 focus:ring-bronze-line/18 disabled:opacity-55',
            error ? 'border-late/70' : 'border-line-strong',
          )}
        />
      ))}
    </div>
  )
}

/** What was just typed into a box that held `before` ("4" → "47" means "7"; a selected box replaced → all of it). */
function newlyTyped(before: string, now: string): string {
  if (before && now.length > before.length) {
    if (now.startsWith(before)) return now.slice(before.length)
    if (now.endsWith(before)) return now.slice(0, now.length - before.length)
  }
  return now
}