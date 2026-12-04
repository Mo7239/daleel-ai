// The frame of the two pages before the dashboard (sign-in, choose your password): the logo, a title, the form.
import type { ReactNode } from 'react'

import { Logo } from '@/components/ui/Logo'

export function Gate({ title, note, children }: { title: string; note: string; children: ReactNode }) {
  return (
    <div className="relative flex min-h-dvh items-center justify-center overflow-hidden px-4 py-10">
      <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(700px_500px_at_50%_0%,rgb(181_131_79/0.16),transparent_65%)]" />
      <main className="relative w-full max-w-[420px]">
        <div className="mb-8 flex flex-col items-center text-center">
          <Logo size={72} />
          <p className="mt-3 text-[13px] font-medium tracking-wide text-bronze">لوحة فريق دليل</p>
        </div>
        <div className="animate-rise rounded-3xl border border-line bg-card p-6 shadow-[0_30px_80px_-40px_rgb(0_0_0/0.9)] sm:p-8">
          <h1 className="font-kufi text-[26px] font-bold">{title}</h1>
          <p className="mt-2 text-sm leading-6 text-muted">{note}</p>
          {children}
        </div>
        <p className="mt-6 text-center text-[12.5px] text-faint">للموظفين بس. الحسابات بيعملها الأدمن.</p>
      </main>
    </div>
  )
}
