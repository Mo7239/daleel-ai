import type { ReactNode } from 'react'

import { cx } from '@/lib/cx'

/** Input of <Alert>: tone — error (red) for what went wrong, info (bronze) for what the person should know. */
type AlertProps = { tone?: 'error' | 'info'; children: ReactNode; className?: string }

/** The message at the top of a form. role="alert" → screen readers say it as soon as it appears. */
export function Alert({ tone = 'error', children, className }: AlertProps) {
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={cx(
        'flex items-center gap-2.5 rounded-xl border px-3.5 py-3 text-sm leading-6',
        tone === 'error' ? 'border-late/35 bg-late/10 text-late-text' : 'border-bronze-line/35 bg-bronze-line/10 text-bronze',
        className,
      )}
    >
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden className="shrink-0">
        <circle cx="12" cy="12" r="9" />
        <path d={tone === 'error' ? 'M12 8v5M12 16h.01' : 'M12 11v5M12 8h.01'} />
      </svg>
      <span>{children}</span>
    </div>
  )
}