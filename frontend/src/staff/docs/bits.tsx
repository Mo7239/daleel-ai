// Small pieces shared by "المستندات" and one document's page: the state pill and the preparation's progress.
import type { DocStep } from '@/lib/api'
import { cx } from '@/lib/cx'

import { TONE } from './helpers'

export function Pill({ tone, children }: { tone: keyof typeof TONE; children: string }) {
  return <span className={cx('rounded-md px-2 py-0.5 text-[12px] whitespace-nowrap', TONE[tone])}>{children}</span>
}

/** Input: where a preparation is (null = started in another process, or just starting). Output: the steps + a bar. */
export function Progress({ step }: { step: DocStep | null }) {
  const at = step?.step ?? 'read'
  const pct = !step ? 6 : at === 'read' ? 10 : at === 'embed' ? 10 + Math.round((85 * step.done) / Math.max(step.total, 1)) : 98
  const done = (s: DocStep['step']) => ['read', 'embed', 'activate'].indexOf(s) < ['read', 'embed', 'activate'].indexOf(at)
  return (
    <span className="flex flex-col gap-1.5">
      <span className="flex flex-wrap items-center gap-x-2 text-[12px] text-muted">
        <span className={done('read') ? 'text-ok' : at === 'read' ? 'text-cream' : ''}>قراية الصفحات والتقسيم</span>·
        <span className={done('embed') ? 'text-ok' : at === 'embed' ? 'text-cream' : ''}>
          الفهرسة{at === 'embed' && step ? ` ${step.done} من ${step.total}` : ''}
        </span>
        ·<span className={at === 'activate' ? 'text-cream' : ''}>التفعيل</span>
      </span>
      <span role="progressbar" aria-label="التجهيز" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} className="h-1.5 w-full overflow-hidden rounded-full bg-cream/8">
        <span className="block h-full rounded-full bg-bronze transition-[width] duration-500" style={{ width: `${pct}%` }} />
      </span>
    </span>
  )
}
