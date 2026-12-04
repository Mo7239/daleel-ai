// The pieces of بياناتي's cards: the card frame and the "متأكد / مش متأكد لسه" tag.
import type { ReactNode } from 'react'

/** One card of the page: a title, a line under it, and its content. */
export function Card({ title, note, children, id }: { title: string; note?: ReactNode; children: ReactNode; id: string }) {
  return (
    <section aria-labelledby={id} className="rounded-[18px] border border-line bg-card p-5 sm:p-6">
      <h2 id={id} className="text-lg font-semibold">
        {title}
      </h2>
      {note && <p className="mt-1 text-[13px] leading-6 text-muted">{note}</p>}
      <div className="mt-5">{children}</div>
    </section>
  )
}

/** A small "متأكد / مش متأكد لسه" tag next to a contact. */
export function Verified({ yes }: { yes: boolean }) {
  return (
    <span className={yes ? 'rounded-md bg-ok/15 px-1.5 py-0.5 text-[11.5px] text-ok' : 'rounded-md bg-warn/15 px-1.5 py-0.5 text-[11.5px] text-warn'}>
      {yes ? 'متأكد' : 'مش متأكد لسه'}
    </span>
  )
}
