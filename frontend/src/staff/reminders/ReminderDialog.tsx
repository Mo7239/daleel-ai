// The reminder form: a day, an hour and (for a new one) a short note — "كلمه يأكد الخصم". Postponing to another time
// uses the same form without the note. The API refuses a time that already passed or more than a year ahead.
import { useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'

import { Modal } from '../Modal'
import { addDays, at, cairo, partsOf } from './time'

const HOURS = ['10:00', '12:00', '14:00', '16:00', '18:00', '20:00']
const HOUR_AR: Record<string, string> = { '10:00': '10 الصبح', '12:00': '12 الضهر', '14:00': '2 الضهر', '16:00': '4 العصر', '18:00': '6 المغرب', '20:00': '8 بالليل' }
const MAX_NOTE = 300

type Props = {
  title: string
  withNote?: boolean
  customerName?: string | null
  initial?: string // an API time to start from (postponing), else tomorrow at 12 or the day chosen
  initialDay?: string
  busy: boolean
  error: string | null
  onClose: () => void
  onSave: (dueAt: string, note: string) => void
}

export function ReminderDialog({ title, withNote = false, customerName, initial, initialDay, busy, error, onClose, onSave }: Props) {
  const today = cairo().day
  const start = initial ? partsOf(initial) : { day: initialDay ?? addDays(today, 1), time: '12:00' }
  const [day, setDay] = useState(start.day < today ? today : start.day)
  const [time, setTime] = useState(start.time)
  const [note, setNote] = useState('')
  const short = withNote && note.trim().length < 2
  return (
    <Modal title={title} busy={busy} onClose={onClose}>
      {customerName && <p className="mt-2 text-sm text-muted">عن {customerName}</p>}
      {error && <Alert className="mt-4">{error}</Alert>}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!short && day && time) onSave(at(day, time), note.trim())
        }}
        className="mt-5 flex flex-col gap-4"
      >
        {withNote && (
          <div>
            <label htmlFor="reminder-note" className="mb-2 block text-sm font-medium text-soft">
              تفكرك بإيه؟
            </label>
            <textarea
              id="reminder-note"
              value={note}
              maxLength={MAX_NOTE}
              rows={2}
              onChange={(e) => setNote(e.target.value)}
              placeholder="كلمه يأكد ميعاد المعاينة"
              className="w-full resize-none rounded-xl border border-line-strong bg-ink/40 px-3.5 py-2.5 text-[15px] outline-none focus:border-bronze/60"
            />
          </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="reminder-day" className="mb-2 block text-sm font-medium text-soft">
              اليوم
            </label>
            <input id="reminder-day" type="date" value={day} min={today} onChange={(e) => setDay(e.target.value)} className="h-11 w-full rounded-xl border border-line-strong bg-ink/40 px-3 outline-none focus:border-bronze/60" />
          </div>
          <div>
            <label htmlFor="reminder-time" className="mb-2 block text-sm font-medium text-soft">
              الساعة
            </label>
            <input id="reminder-time" type="time" value={time} onChange={(e) => setTime(e.target.value)} className="h-11 w-full rounded-xl border border-line-strong bg-ink/40 px-3 outline-none focus:border-bronze/60" />
          </div>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {HOURS.map((h) => (
            <button key={h} type="button" onClick={() => setTime(h)} aria-pressed={time === h} className="h-8 cursor-pointer rounded-lg bg-cream/6 px-2.5 text-[12.5px] aria-pressed:bg-bronze/15 aria-pressed:text-bronze">
              {HOUR_AR[h]}
            </button>
          ))}
        </div>
        <div className="mt-1 flex gap-3">
          <Button type="submit" loading={busy} disabled={short}>
            احفظ
          </Button>
          <Button variant="secondary" disabled={busy} onClick={onClose}>
            رجوع
          </Button>
        </div>
      </form>
    </Modal>
  )
}
