import type { ReactNode } from 'react'

/** The top of the code screens (verify, reset): the envelope, the title, and where the code went. */
export function CodeHeader({ title, to, minutes, children }: { title: string; to: string; minutes: number; children?: ReactNode }) {
  return (
    <div className="text-center">
      <div className="mx-auto grid size-18 place-items-center rounded-[22px] border border-bronze-line/35 bg-bronze-line/12">
        <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="var(--color-bronze)" strokeWidth="1.6" aria-hidden>
          <rect x="3" y="5" width="18" height="14" rx="2.5" />
          <path d="M3.5 6.5l8.5 6 8.5-6" />
        </svg>
      </div>
      <h1 className="mt-5.5 font-kufi text-4xl font-bold">{title}</h1>
      <p className="mt-2.5 text-base leading-8 text-muted">
        بعتنالك كود من 6 أرقام على{' '}
        <b dir="ltr" className="text-cream">
          {to}
        </b>
        <br />
        صالح {minutes} دقايق.
      </p>
      {children}
    </div>
  )
}