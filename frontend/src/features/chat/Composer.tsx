// Where the customer types. Grows with the text (up to a few lines, then scrolls). Enter sends, Shift+Enter is a new
// line (and Enter while an Arabic/IME composition is open never sends half a word). The character count appears
// only near the limit. Locked while Daleel is answering. "كلّم دليل" opens the voice screen (signed in, when the
// voice is available); for a visitor the microphone stays a plain "قريبًا". The camera is a placeholder for later
// (photos of a room).
import { useLayoutEffect, useRef, type FormEvent, type KeyboardEvent } from 'react'

import { Icon, type IconName } from '@/components/ui/Icon'
import { cx } from '@/lib/cx'

export const MAX_CHARS = 2000
const SHOW_COUNT_FROM = 1800

/** Input: the text (the page owns it, so a quick reply or "عن الوحدة" can fill it), the lock, what sending does. */
type ComposerProps = {
  value: string
  onChange: (text: string) => void
  onSend: (text: string) => void
  locked: boolean // a reply is on its way, or a cool-down after "too many messages"
  lockReason?: string | null // shown under the box while locked for a reason (the cool-down)
  autoFocus?: boolean
  onVoice?: () => void // "كلّم دليل" (none = a visitor: the microphone is "قريبًا")
  voiceReady?: boolean // false: the voice isn't available right now (shown, disabled)
}

export function Composer({ value, onChange, onSend, locked, lockReason, autoFocus = false, onVoice, voiceReady = false }: ComposerProps) {
  const box = useRef<HTMLTextAreaElement>(null)
  const text = value.trim()
  const tooLong = value.length > MAX_CHARS
  const canSend = !locked && text.length > 0 && !tooLong

  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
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
      <div className="flex items-end gap-2 rounded-[18px] border border-line-strong bg-card p-2 ps-4 shadow-[0_20px_50px_-30px_rgb(0_0_0/0.8)] focus-within:border-bronze-line">
        <textarea
          ref={box}
          rows={1}
          value={value}
          autoFocus={autoFocus}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          aria-label="رسالتك لدليل"
          placeholder="اكتب سؤالك لدليل…"
          className="max-h-[200px] min-h-[26px] flex-1 resize-none self-center bg-transparent py-2 text-[15px] leading-7 text-cream outline-none placeholder:text-faint"
        />
        {onVoice ? (
          <button
            type="button"
            onClick={onVoice}
            disabled={!voiceReady || locked}
            title={voiceReady ? 'كلّم دليل بصوتك' : 'الصوت مش متاح دلوقتي'}
            aria-label={voiceReady ? 'كلّم دليل' : 'كلّم دليل (مش متاح دلوقتي)'}
            className="flex h-10 shrink-0 cursor-pointer items-center gap-2 rounded-xl border border-bronze/45 px-2.5 text-[13.5px] text-bronze transition hover:bg-bronze/8 disabled:cursor-not-allowed disabled:border-line-strong disabled:text-faint sm:h-[42px] sm:px-3.5"
          >
            <Icon name="mic" size={18} />
            <span className="hidden sm:inline">كلّم دليل</span>
          </button>
        ) : (
          <Later icon="mic" label="رسالة صوتية" />
        )}
        <Later icon="camera" label="صورة" />
        <button
          type="submit"
          disabled={!canSend}
          aria-label="ابعت"
          className="grid size-[42px] shrink-0 cursor-pointer place-items-center rounded-xl bg-linear-to-b from-bronze to-bronze-deep text-on-bronze transition disabled:cursor-not-allowed disabled:opacity-45"
        >
          <Icon name="send" size={18} />
        </button>
      </div>
      <div className="mt-2 flex justify-between gap-3 px-1 text-[11.5px] text-faint">
        <span>
          {lockReason ?? (
            <>
              <span className="hidden sm:inline">Enter للإرسال · Shift + Enter لسطر جديد · </span>دليل ممكن يغلط، اتأكد من التفاصيل المهمة
            </>
          )}
        </span>
        {value.length >= SHOW_COUNT_FROM && (
          <span dir="ltr" className={cx('shrink-0', tooLong && 'font-semibold text-late-text')} aria-live="polite">
            {value.length}/{MAX_CHARS}
          </span>
        )}
      </div>
    </form>
  )
}

function Later({ icon, label }: { icon: IconName; label: string }) {
  return (
    <button
      type="button"
      disabled
      aria-label={`${label} (قريبًا)`}
      title={`${label}: قريبًا`}
      className="grid size-10 shrink-0 cursor-not-allowed place-items-center rounded-xl text-faint opacity-60 sm:size-[42px]"
    >
      <Icon name={icon} size={19} />
    </button>
  )
}
