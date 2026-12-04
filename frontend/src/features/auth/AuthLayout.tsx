import { Link, Outlet } from 'react-router'

import { Logo } from '@/components/ui/Logo'

/** Every auth page: the form on the right (start), the brand on the left (end) from lg screens up (Auth board).
 *  On a phone the brand side is hidden and a small logo sits in the top bar instead. */
export function AuthLayout() {
  return (
    <div className="flex min-h-dvh">
      <main className="flex min-w-0 flex-1 flex-col px-4 pt-6 pb-8 sm:px-12">
        <div className="flex items-center justify-between gap-3">
          <Link to="/" className="flex items-center gap-2 text-sm text-muted hover:text-cream">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
              <path d="M5 12h14M13 6l6 6-6 6" />
            </svg>
            رجوع للرئيسية
          </Link>
          <Logo size={40} className="lg:hidden" />
        </div>
        <div className="flex flex-1 items-center justify-center py-10">
          <div className="w-full max-w-[440px]">
            <Outlet />
          </div>
        </div>
        <p className="text-center text-[13px] text-faint">بالدخول إنت موافق على الشروط وسياسة الخصوصية.</p>
      </main>

      <aside
        aria-hidden
        className="relative hidden min-w-0 flex-1 items-center justify-center overflow-hidden border-s border-cream/6 bg-[#070605] lg:flex"
      >
        <div className="absolute inset-0 bg-[radial-gradient(600px_500px_at_50%_45%,rgb(181_131_79/0.2),transparent_65%),radial-gradient(500px_400px_at_20%_90%,rgb(122_119_113/0.16),transparent_70%)]" />
        <div className="absolute inset-0 bg-[radial-gradient(rgb(255_255_255/0.8)_0.6px,transparent_0.6px)] bg-size-[3px_3px] opacity-5" />
        <div className="relative p-10 text-center">
          <Logo size={280} framed />
          <div className="mt-12 font-kufi text-[54px] font-bold tracking-wide">دليل</div>
          <p className="mx-auto mt-3 max-w-[380px] text-lg leading-8 text-muted">
            مستشارك العقاري اللي بيتكلم مصري، وبيعرف كل وحدة بسعرها.
          </p>
        </div>
      </aside>
    </div>
  )
}