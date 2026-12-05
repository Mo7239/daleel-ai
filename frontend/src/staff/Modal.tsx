// A dialog with any content (a form, a password to hand over). Escape and the backdrop close it, not while busy.
import { useEffect, useId, type ReactNode } from 'react'

import { cx } from '@/lib/cx'

/** `wide`: room for a table (a price review); 'screen': almost the whole screen (a 3D tour's preview). Taller than
 *  the screen, it scrolls inside. */
export function Modal({ title, busy = false, wide = false, onClose, children }: { title: string; busy?: boolean; wide?: boolean | 'screen'; onClose: () => void; children: ReactNode }) {
  const titleId = useId()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && !busy && onClose()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [busy, onClose])
  return (
    <div className="fixed inset-0 z-50 grid place-items-end sm:place-items-center sm:p-6">
      <button type="button" aria-label="اقفل" onClick={() => !busy && onClose()} className="absolute inset-0 cursor-default bg-ink/80 backdrop-blur-[3px]" />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className={cx(
          'relative max-h-[92dvh] w-full animate-rise overflow-y-auto rounded-t-[20px] border border-line-strong bg-card p-6 shadow-[0_40px_100px_rgb(0_0_0/0.6)] sm:rounded-[20px]',
          wide === 'screen' ? 'sm:max-w-[1360px]' : wide ? 'sm:max-w-[760px]' : 'sm:max-w-[460px]',
        )}
      >
        <h2 id={titleId} className="text-lg font-semibold">
          {title}
        </h2>
        {children}
      </div>
    </div>
  )
}
