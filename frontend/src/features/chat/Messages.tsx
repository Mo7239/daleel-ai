// One message of the thread. The customer's on the right in a bubble; Daleel's on the left of its logo, as text
// (markdown), then — once typed out — its unit cards, quick replies, or the confirm buttons. A message said in the
// voice screen is labelled "صوت"; a reply that was spoken can be heard again ("اسمعه تاني").
import type { ReactNode } from 'react'

import { Logo } from '@/components/ui/Logo'
import { Icon } from '@/components/ui/Icon'
import { UnitCard } from '@/components/units/UnitCard'
import type { UnitCard as Card } from '@/lib/api'

import { Typewriter } from './Typewriter'

/** A message as the page shows it (from the history, or live from the stream). */
export type UiMessage = {
  key: string // the message id, or a temporary key until the API gives one
  role: 'customer' | 'assistant' | 'staff'
  text: string
  cards: Card[]
  suggestions: string[]
  awaiting: boolean // ask to confirm: "أيوه أكد" / "لأ"
  typing?: boolean // a live reply being typed out
  failed?: string // a customer message the API refused before answering: why
  voice?: boolean // a customer message said in the voice screen: "صوت" over the bubble
  spoken?: boolean // a reply whose voice was made: "اسمعه تاني" under it
}

export const YES = 'أيوه أكد'
export const NO = 'لأ'

export function CustomerMessage({ msg, onRetry }: { msg: UiMessage; onRetry: () => void }) {
  return (
    <div className="my-4 flex flex-col items-start">
      {msg.voice && (
        <span className="mb-1 inline-flex items-center gap-1.5 text-[12px] text-bronze">
          <Icon name="mic" size={13} />
          صوت
        </span>
      )}
      <div className="max-w-[85%] rounded-[18px] rounded-ee-md border border-line-strong bg-surface px-4 py-2.5 text-[15px] leading-7 whitespace-pre-wrap sm:max-w-[70%]">
        {msg.text}
      </div>
      {msg.failed && (
        <p className="mt-1.5 flex items-center gap-2 text-[12.5px] text-late-text" role="alert">
          مبعتتش: {msg.failed}
          <button type="button" onClick={onRetry} className="cursor-pointer font-semibold text-cream underline underline-offset-4">
            ابعت تاني
          </button>
        </p>
      )}
    </div>
  )
}

type AssistantProps = {
  msg: UiMessage
  latest: boolean // quick replies and confirm buttons belong to the latest reply only
  locked: boolean // a turn is running: its buttons wait
  onQuick: (text: string) => void
  onTyped: () => void
  listen?: ReactNode // "اسمعه تاني" (a spoken reply, signed in)
}

export function AssistantMessage({ msg, latest, locked, onQuick, onTyped, listen }: AssistantProps) {
  const showExtras = !msg.typing
  return (
    <div className="my-4 flex gap-3">
      <Avatar />
      <div className="min-w-0 flex-1 text-[15.5px] leading-8 text-cream">
        {msg.role === 'staff' && <p className="mb-1 text-xs font-semibold text-bronze">من فريق المبيعات</p>}
        <Typewriter text={msg.text} animate={msg.typing === true} onDone={onTyped} />
        {showExtras && listen}

        {showExtras && msg.cards.length > 0 && (
          <div className="relative mt-3 flex snap-x gap-3.5 overflow-x-auto pb-2" aria-label="الوحدات المقترحة">
            {msg.cards.map((card) => (
              <div key={card.code} className="w-[250px] shrink-0 snap-start">
                <UnitCard card={card} compact />
              </div>
            ))}
          </div>
        )}

        {showExtras && latest && msg.awaiting && (
          <div className="mt-3 flex gap-2.5">
            <QuickButton text={YES} solid disabled={locked} onClick={onQuick} />
            <QuickButton text={NO} disabled={locked} onClick={onQuick} />
          </div>
        )}

        {showExtras && latest && !msg.awaiting && msg.suggestions.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-2" aria-label="ردود سريعة">
            {msg.suggestions.map((s) => (
              <button
                key={s}
                type="button"
                disabled={locked}
                onClick={() => onQuick(s)}
                className="cursor-pointer rounded-full border border-bronze/35 bg-bronze/6 px-3.5 py-1.5 text-[13.5px] text-bronze transition hover:bg-bronze/14 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {s}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function QuickButton({ text, solid = false, disabled, onClick }: { text: string; solid?: boolean; disabled: boolean; onClick: (t: string) => void }) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => onClick(text)}
      className={
        solid
          ? 'h-[42px] cursor-pointer rounded-xl bg-linear-to-b from-bronze to-bronze-deep px-5 text-[14.5px] font-semibold text-on-bronze disabled:opacity-50'
          : 'h-[42px] cursor-pointer rounded-xl border border-line-strong px-5 text-[14.5px] font-semibold disabled:opacity-50'
      }
    >
      {text}
    </button>
  )
}

/** The turn is being prepared: the real step it's on ("بدوّرلك على وحدات تناسبك…"), shimmering. */
export function StatusLine({ text }: { text: string }) {
  return (
    <div className="my-4 flex gap-3" role="status" aria-live="polite">
      <Avatar />
      <p className="flex items-center gap-2.5 text-[14.5px]">
        <span aria-hidden className="size-4 animate-spin rounded-full border-2 border-bronze/25 border-t-bronze motion-reduce:animate-none" />
        <span className="animate-shimmer bg-[linear-gradient(90deg,#8c8579_0%,#ede6da_45%,#8c8579_90%)] bg-[length:200%_100%] bg-clip-text text-transparent motion-reduce:animate-none">
          {text}
        </span>
      </p>
    </div>
  )
}

/** The turn broke midway (the reply couldn't be finished): what to tell the customer, and a retry. */
export function TurnError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="my-4 flex gap-3" role="alert">
      <Avatar />
      <p className="flex flex-wrap items-center gap-3 text-[14.5px] text-late-text">
        {message}
        <button type="button" onClick={onRetry} className="flex cursor-pointer items-center gap-1.5 font-semibold text-cream">
          <Icon name="refresh" size={15} />
          حاول تاني
        </button>
      </p>
    </div>
  )
}

function Avatar() {
  return (
    <span aria-hidden className="grid size-[34px] shrink-0 place-items-center rounded-[10px] border border-line-strong bg-card">
      <Logo size={26} />
    </span>
  )
}
