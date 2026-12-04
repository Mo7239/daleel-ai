// Where a support message is typed (the customer's page and the team's thread). Grows with the text, Enter sends,
// Shift+Enter is a new line (never in the middle of an Arabic/IME composition). The count shows near the limit.
import { useLayoutEffect, useRef, type FormEvent, type KeyboardEvent } from 'react'

import { Icon } from '@/components/ui/Icon'
import { cx } from '@/lib/cx'

export const SUPPORT_MAX = 2000
const SHOW_COUNT_FROM = 1800

type Props = {
  value: string
  onChange: (text: string) => void
  onSend: (text: string) => void
  busy: boolean
  label: string // the box's name for screen readers
  placeholder: string
}

export function MessageBox({ value, onChange, onSend, busy, label, placeholder }: Props) {
  const box = useRef<HTMLTextAreaElement>(null)
  const text = value.trim()
  const tooLong = value.length > SUPPORT_MAX
  const canSend = !busy && text.length > 0 && !tooLong

  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`
  }, [value])

  const submit = (e?: FormEvent) => {
    e?.preventDefault()
    if (canSend) onSend(text)
  }
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      submit()
    }
  }

  return (
    <form onSubmit={submit}>
      <div className="flex items-end gap-2 rounded-[18px] border border-line-strong bg-card p-2 ps-4 focus-within:border-bronze-line">
        <textarea
          ref={box}
          rows={1}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          aria-label={label}
          placeholder={placeholder}
          className="max-h-[180px] min-h-[26px] flex-1 resize-none self-center bg-transparent py-2 text-[15px] leading-7 text-cream outline-none placeholder:text-faint"
        />
        <button
          type="submit"
          disabled={!canSend}
          aria-label="ابعت"
          className="grid size-[42px] shrink-0 cursor-pointer place-items-center rounded-xl bg-linear-to-b from-bronze to-bronze-deep text-on-bronze transition disabled:cursor-not-allowed disabled:opacity-45"
        >
          <Icon name="send" size={18} />
        </button>
      </div>
      {value.length >= SHOW_COUNT_FROM && (
        <p dir="ltr" aria-live="polite" className={cx('mt-1.5 px-1 text-end text-[11.5px] text-faint', tooLong && 'font-semibold text-late-text')}>
          {value.length}/{SUPPORT_MAX}
        </p>
      )}
    </form>
  )
}

/** The day between messages. */
export function DayLine({ label }: { label: string }) {
  return (
    <li className="my-2 flex justify-center" aria-hidden>
      <span className="rounded-full border border-line px-3 py-0.5 text-[11.5px] text-faint">{label}</span>
    </li>
  )
}

/** "… بيكتب" with three soft dots. */
export function TypingLine({ text }: { text: string }) {
  return (
    <p role="status" className="flex items-center gap-2 text-[13px] text-bronze">
      <span aria-hidden className="flex gap-1">
        {[0, 1, 2].map((i) => (
          <span key={i} className="size-1.5 animate-pulse rounded-full bg-bronze" style={{ animationDelay: `${i * 160}ms` }} />
        ))}
      </span>
      {text}
    </p>
  )
}

export const SUPPORT_SEEN = 'daleel:support-seen' // the customer opened the chat: the header's dot reloads at once
