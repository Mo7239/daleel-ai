import { PASSWORD_MIN } from '@/lib/validation/fields'
import { passwordScore } from '@/lib/validation/strength'

const LABEL = ['', 'لسه ضعيف', 'مقبول', 'كويس', 'قوي'] as const
const RULE = `${PASSWORD_MIN} حروف على الأقل وفيها حرف ورقم`

/** The four bars under the password box (from the Auth board), with a word for screen readers too. */
export function PasswordStrength({ password }: { password: string }) {
  const score = passwordScore(password)
  return (
    <div className="mt-2.5">
      <div className="flex gap-1.5" aria-hidden>
        {[1, 2, 3, 4].map((bar) => (
          <span
            key={bar}
            className={`h-1 flex-1 rounded ${bar <= score ? (score === 1 ? 'bg-late' : 'bg-bronze') : 'bg-cream/12'}`}
          />
        ))}
      </div>
      <p className="mt-1.5 text-[13px] text-muted" aria-live="polite">
        {score === 0 ? RULE : `${LABEL[score]} — ${RULE}`}
      </p>
    </div>
  )
}