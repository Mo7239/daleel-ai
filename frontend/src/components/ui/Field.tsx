import { useId, useState, type ComponentProps, type ReactNode } from 'react'

import { cx } from '@/lib/cx'

/** Input of <Field>: every normal <input> prop (so react-hook-form's register(...) spreads straight in), plus
 *  label  — always visible above the box (a placeholder is not a label)
 *  error  — the Arabic message under the box; also marks the box invalid for screen readers
 *  hint   — help under the box when there is no error. Wrap English inside it in <bdi> so the "؟" stays put:
 *           <>قصدك <bdi>sara@gmail.com</bdi>؟</>
 *  ltr    — content typed left-to-right (email, phone, password) inside the RTL page
 *  aside  — something at the end of the label row (e.g. the "نسيت الباسورد؟" link) */
type FieldProps = ComponentProps<'input'> & {
  label: ReactNode
  aside?: ReactNode
  error?: string
  hint?: ReactNode
  ltr?: boolean
}

export function Field({ label, aside, error, hint, ltr = false, type = 'text', id, className, ...input }: FieldProps) {
  const autoId = useId()
  const inputId = id ?? autoId
  const noteId = `${inputId}-note`
  const isPassword = type === 'password'
  const [shown, setShown] = useState(false)
  const note = error ?? hint

  return (
    <div className={className}>
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <label htmlFor={inputId} className="block text-sm font-medium text-soft">
          {label}
        </label>
        {aside}
      </div>
      {/* dir on the wrapper: the box AND its eye button share one direction (eye at the end of the text) */}
      <div className="relative" dir={ltr ? 'ltr' : undefined}>
        <input
          id={inputId}
          type={isPassword && shown ? 'text' : type}
          aria-invalid={error ? true : undefined}
          aria-describedby={note ? noteId : undefined}
          className={cx(
            'h-13 w-full rounded-[14px] border bg-cream/3.5 px-4 text-base text-cream outline-none transition',
            'placeholder:text-[#7d766b] focus:border-bronze-line focus:ring-4 focus:ring-bronze-line/18',
            ltr && 'placeholder:text-right', // the Arabic placeholder still sits on the right
            isPassword && 'pe-12',
            error ? 'border-late/70' : 'border-line-strong',
          )}
          {...input}
        />
        {isPassword && (
          <button
            type="button"
            onClick={() => setShown((s) => !s)}
            aria-label={shown ? 'اخفي الباسورد' : 'اظهر الباسورد'}
            aria-pressed={shown}
            className="absolute inset-y-0 end-0 grid w-12 cursor-pointer place-items-center text-faint hover:text-cream"
          >
            <EyeIcon open={!shown} />
          </button>
        )}
      </div>
      {note && (
        <p
          id={noteId}
          role={error ? 'alert' : undefined}
          className={cx('mt-2 text-[13px] leading-6', error ? 'text-late-text' : 'text-muted')}
        >
          {note}
        </p>
      )}
    </div>
  )
}

function EyeIcon({ open }: { open: boolean }) {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
      <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" />
      <circle cx="12" cy="12" r="3" />
      {!open && <path d="M4 4l16 16" />}
    </svg>
  )
}