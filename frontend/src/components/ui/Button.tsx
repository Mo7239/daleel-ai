import type { ComponentProps } from 'react'

import { cx } from '@/lib/cx'

/** Input of <Button>: every normal <button> prop, plus
 *  variant  — primary (bronze, ONE per screen), secondary (outlined), danger (cancel / delete)
 *  loading  — shows a spinner, blocks clicks, keeps the width (no jumping layout)
 *  fit      — as wide as its words, a bit lower (inside a card, next to other content); default: the full width */
type ButtonProps = ComponentProps<'button'> & {
  variant?: 'primary' | 'secondary' | 'danger'
  loading?: boolean
  fit?: boolean
}

const LOOK = {
  primary:
    'bg-linear-to-b from-bronze to-bronze-deep text-on-bronze shadow-[0_10px_40px_-12px_rgb(212_162_108/0.55),inset_0_1px_0_rgb(255_255_255/0.35)] hover:brightness-110',
  secondary: 'border border-line-strong bg-cream/4 text-cream hover:bg-cream/8',
  danger: 'border border-late/40 bg-transparent text-late-text hover:bg-late/10',
} as const

export function Button({
  variant = 'primary',
  loading = false,
  fit = false,
  disabled,
  type = 'button', // never submit a form by accident; forms pass type="submit"
  className,
  children,
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cx(
        'relative inline-flex cursor-pointer items-center justify-center gap-2.5 rounded-[14px] font-semibold transition',
        fit ? 'h-11 w-auto self-start px-6 text-[15px]' : 'h-13.5 w-full px-5 text-base',
        'disabled:cursor-not-allowed disabled:opacity-55 disabled:hover:brightness-100',
        LOOK[variant],
        className,
      )}
      {...rest}
    >
      <span className={cx('inline-flex items-center gap-2.5', loading && 'invisible')}>{children}</span>
      {loading && (
        <span className="absolute inset-0 grid place-items-center" role="status" aria-label="ثواني…">
          <span className="size-5 animate-spin rounded-full border-2 border-current border-t-transparent" />
        </span>
      )}
    </button>
  )
}
