// Where the box was, once a visitor has their answer (or tries a second message): the one way forward is a free
// account. Both buttons come back to /chat?claim=1 after signing in, where the conversation moves to the account.
import { Link } from 'react-router'

import { Logo } from '@/components/ui/Logo'

export const CLAIM_PATH = '/chat?claim=1'

export function SignUpCard() {
  return (
    <section
      aria-label="كمّل مع دليل"
      className="flex flex-col items-center gap-4 rounded-[18px] border border-bronze/40 bg-card p-5 text-center shadow-[0_20px_50px_-30px_rgb(212_162_108/0.5)] sm:flex-row sm:text-start"
    >
      <Logo size={44} />
      <div className="min-w-0 flex-1">
        <h2 className="font-semibold text-cream">عجبك؟ كمّل مع دليل</h2>
        <p className="mt-1 text-[13.5px] leading-6 text-muted">
          اعمل حساب مجاني في دقيقة، والمحادثة دي هتتنقل لحسابك وتكمّل من مكانك: تسأل، تقارن، وتحجز معاينة.
        </p>
      </div>
      <div className="flex w-full shrink-0 gap-2.5 sm:w-auto">
        <Link
          to="/register"
          state={{ from: CLAIM_PATH }}
          className="flex h-11 flex-1 items-center justify-center rounded-xl bg-linear-to-b from-bronze to-bronze-deep px-5 font-semibold whitespace-nowrap text-on-bronze sm:flex-none"
        >
          اعمل حساب
        </Link>
        <Link
          to="/login"
          state={{ from: CLAIM_PATH }}
          className="flex h-11 flex-1 items-center justify-center rounded-xl border border-line-strong px-5 whitespace-nowrap text-soft hover:bg-cream/8 sm:flex-none"
        >
          عندي حساب
        </Link>
      </div>
    </section>
  )
}
