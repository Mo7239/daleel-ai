// "متأكد؟" before anything that can't be undone from the page (cancelling a viewing, withdrawing a request): the exact
// thing that will happen, a clear button for it, and a way out. Escape or the backdrop close it (not while sending).
import { useEffect, useId, type ReactNode } from 'react'

import { Alert } from './Alert'

/** Input: what is asked (title + details), the action's label, whether it is running, its error, and the two choices. */
type ConfirmDialogProps = {
  title: string
  children: ReactNode
  confirmLabel: string
  cancelLabel?: string
  busy: boolean
  error: string | null
  onConfirm: () => void
  onCancel: () => void
}

export function ConfirmDialog({ title, children, confirmLabel, cancelLabel = 'لأ، رجوع', busy, error, onConfirm, onCancel }: ConfirmDialogProps) {
  const titleId = useId()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && !busy && onCancel()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [busy, onCancel])

  return (
    <div className="fixed inset-0 z-50 grid place-items-end p-0 sm:place-items-center sm:p-6">
      <button type="button" aria-label="اقفل" onClick={() => !busy && onCancel()} className="absolute inset-0 cursor-default bg-ink/80 backdrop-blur-[3px]" />
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="relative w-full rounded-t-[20px] border border-line-strong bg-card p-6 shadow-[0_40px_100px_rgb(0_0_0/0.6)] sm:max-w-[440px] sm:rounded-[20px]"
      >
        <h2 id={titleId} className="text-lg font-semibold">
          {title}
        </h2>
        <div className="mt-2.5 text-[14.5px] leading-7 text-soft">{children}</div>
        {error && <Alert className="mt-4">{error}</Alert>}
        <div className="mt-6 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <button
            type="button"
            disabled={busy}
            onClick={onCancel}
            className="h-11 cursor-pointer rounded-xl border border-line-strong px-5 text-sm hover:bg-cream/8 disabled:opacity-55"
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onConfirm}
            autoFocus
            className="h-11 cursor-pointer rounded-xl bg-late px-5 text-sm font-semibold text-ink hover:opacity-90 disabled:opacity-55"
          >
            {busy ? 'لحظة…' : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  )
}
