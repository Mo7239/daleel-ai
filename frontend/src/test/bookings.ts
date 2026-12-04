// A realistic booking calendar for the tests: 1-15 December 2026 (Friday the 4th and 11th closed), 10 الصبح … 5 العصر.
import type { Availability, CalendarDay, CalendarSlot, MyViewing, SlotState } from '@/lib/api'

const HOURS: [number, string][] = [[10, '10 الصبح'], [11, '11 الصبح'], [12, '12 الضهر'], [13, '1 الضهر'], [14, '2 الضهر'], [15, '3 العصر'], [16, '4 العصر'], [17, '5 العصر']]
const WEEKDAYS = ['الأحد', 'الإثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت']
const REASONS: Partial<Record<SlotState, string>> = {
  full: 'الميعاد ده اتملى',
  unit_taken: 'فيه عميل تاني بيعاين الوحدة دي في الميعاد ده',
  yours: 'عندك معاينة تانية في نفس الميعاد',
  too_soon: 'الميعاد قريب أوي، لازم تحجز قبلها بساعتين على الأقل',
}

export const at = (day: number, hour: number) => `2026-12-${String(day).padStart(2, '0')}T${hour}:00:00+02:00`

function dayOf(n: number, states: SlotState[] | null): CalendarDay {
  const iso = `2026-12-${String(n).padStart(2, '0')}`
  const label = `${WEEKDAYS[new Date(Date.UTC(2026, 11, n)).getUTCDay()]} ${n} ديسمبر`
  const slots: CalendarSlot[] = (states ?? []).map((state, i) => {
    const [hour, hourLabel] = HOURS[i]!
    return { starts_at: at(n, hour), label_ar: hourLabel, state, reason_ar: REASONS[state] ?? null }
  })
  const free = slots.filter((s) => s.state === 'free').length
  const state = states === null ? 'closed' : slots.every((s) => s.state === 'too_soon') ? 'past' : free === 0 ? 'full' : free <= 2 ? 'few' : 'open'
  return { day: iso, label_ar: label, state, free_count: free, slots }
}

const F = 'free' as const
export function availability(over: Partial<Availability> = {}): Availability {
  const days = Array.from({ length: 15 }, (_, i) => {
    const n = i + 1
    if (n === 4 || n === 11) return dayOf(n, null) // Fridays
    if (n === 1) return dayOf(n, Array(8).fill('too_soon'))
    if (n === 2) return dayOf(n, ['full', 'full', 'unit_taken', 'full', 'full', 'full', 'yours', 'full'])
    if (n === 3) return dayOf(n, ['full', F, 'full', 'full', 'unit_taken', F, 'full', 'full'])
    if (n === 5) return dayOf(n, [F, 'full', 'full', F, F, 'unit_taken', F, F])
    return dayOf(n, Array(8).fill(F))
  })
  return {
    unit_code: 'A-019',
    minutes: 60,
    place_ar: 'مركز مبيعات دليل، التجمع الخامس، القاهرة الجديدة',
    can_book: true,
    refusal_ar: null,
    my_viewing: null,
    days,
    ...over,
  }
}

export function viewing(over: Partial<MyViewing> = {}): MyViewing {
  return { code: 'B-4K9Q2M', unit_code: 'A-019', starts_at: at(3, 11), when_ar: 'الخميس 3 ديسمبر الساعة 11 الصبح', minutes: 60, ...over }
}
