// The two dialogs of a request: closing it (an outcome + the reply the customer reads) and, for admins, giving it
// to someone.
import { useEffect, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import type { Assignee, RequestsApi, TicketOutcome } from '@/lib/api'

import { Modal } from '../Modal'
import { ROLE_AR } from '../roles'

const OUTCOMES: [TicketOutcome, string][] = [
  ['agreed', 'اتفقنا / اتحل'],
  ['follow_up', 'محتاج متابعة'],
  ['not_interested', 'العميل مش مهتم'],
  ['unreachable', 'مقدرناش نوصله'],
]
const MIN_REPLY = 10
const MAX_REPLY = 1500

export function ResolveDialog({
  code,
  busy,
  error,
  onClose,
  onResolve,
}: {
  code: string
  busy: boolean
  error: string | null
  onClose: () => void
  onResolve: (outcome: TicketOutcome, reply: string) => void
}) {
  const [outcome, setOutcome] = useState<TicketOutcome>('agreed')
  const [reply, setReply] = useState('')
  const short = reply.trim().length < MIN_REPLY
  return (
    <Modal title={`اقفل الطلب ${code}`} busy={busy} onClose={onClose}>
      <p className="mt-2 text-sm leading-6 text-muted">الرد ده العميل هيشوفه في "طلباتي"، وهيوصله إيميل إن طلبه فيه رد (من غير نص الرد).</p>
      {error && <Alert className="mt-4">{error}</Alert>}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!short) onResolve(outcome, reply.trim())
        }}
        className="mt-5 flex flex-col gap-5"
      >
        <fieldset>
          <legend className="mb-2 text-sm font-medium text-soft">النتيجة</legend>
          <div className="grid grid-cols-2 gap-2">
            {OUTCOMES.map(([value, label]) => (
              <label key={value} className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-line-strong px-3 py-2.5 text-sm has-checked:border-bronze/60 has-checked:bg-bronze/8">
                <input type="radio" name="outcome" value={value} checked={outcome === value} onChange={() => setOutcome(value)} className="accent-bronze" />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        <div>
          <label htmlFor="reply" className="mb-2 block text-sm font-medium text-soft">
            الرد للعميل
          </label>
          <textarea
            id="reply"
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            maxLength={MAX_REPLY}
            rows={5}
            placeholder="مثلًا: كلمناك النهارده واتفقنا على …"
            className="w-full resize-y rounded-xl border border-line-strong bg-surface px-3.5 py-3 text-sm leading-7 outline-none focus:border-bronze/60"
          />
          <p className="mt-1.5 text-[12px] text-faint">
            {short ? `اكتب ${MIN_REPLY} حروف على الأقل.` : `${reply.length} / ${MAX_REPLY}`}
          </p>
        </div>
        <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <Button fit variant="secondary" onClick={onClose} disabled={busy}>
            رجوع
          </Button>
          <Button fit type="submit" loading={busy} disabled={short}>
            اقفل الطلب
          </Button>
        </div>
      </form>
    </Modal>
  )
}

export function AssignDialog({ api, busy, onClose, onAssign }: { api: RequestsApi; busy: boolean; onClose: () => void; onAssign: (staffId: string) => void }) {
  const [staff, setStaff] = useState<Assignee[] | null>(null)
  const [picked, setPicked] = useState('')
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    api
      .assignees()
      .then((list) => (setStaff(list), setPicked(list[0]?.id ?? '')))
      .catch(() => setError('مقدرناش نجيب الفريق.'))
  }, [api])
  return (
    <Modal title="حوّل الطلب لموظف" busy={busy} onClose={onClose}>
      {error && <Alert className="mt-4">{error}</Alert>}
      {!staff && !error && <p className="mt-4 text-sm text-muted">بنجيب الفريق…</p>}
      {staff && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (picked) onAssign(picked)
          }}
          className="mt-5 flex flex-col gap-4"
        >
          <label htmlFor="assignee" className="text-sm font-medium text-soft">
            الموظف
          </label>
          <select
            id="assignee"
            value={picked}
            onChange={(e) => setPicked(e.target.value)}
            className="h-12 rounded-xl border border-line-strong bg-surface px-3.5 text-[15px] outline-none focus:border-bronze/60"
          >
            {staff.map((s) => (
              <option key={s.id} value={s.id}>
                {s.full_name} · {ROLE_AR[s.role]}
              </option>
            ))}
          </select>
          <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
            <Button fit variant="secondary" onClick={onClose} disabled={busy}>
              رجوع
            </Button>
            <Button fit type="submit" loading={busy} disabled={!picked}>
              حوّله
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}
