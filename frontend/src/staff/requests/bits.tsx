// Small pieces the requests screens share.
import type { ReactNode } from 'react'

import { cx } from '@/lib/cx'

const TONES = {
  plain: 'bg-cream/8 text-muted',
  warn: 'bg-warn/12 text-warn',
  late: 'bg-late/15 text-late',
  bronze: 'bg-bronze/15 text-bronze',
  ok: 'bg-ok/12 text-ok',
}

export function Badge({ tone = 'plain', children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return <span className={cx('rounded-md px-1.5 py-0.5', TONES[tone])}>{children}</span>
}

export function Box({ title, children, className }: { title: string; children: ReactNode; className?: string }) {
  return (
    <section className={cx('rounded-xl border border-line p-4', className)}>
      <h3 className="text-sm font-semibold">{title}</h3>
      <div className="mt-3">{children}</div>
    </section>
  )
}
