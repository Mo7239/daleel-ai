// The customer's own pages in tests: a coming viewing, a past one, and two requests to the sales team.
import type { RequestCard, ViewingCard } from '@/lib/api'

import { at } from './bookings'
import { card } from './units'

export function viewingCard(over: Partial<ViewingCard> = {}): ViewingCard {
  return {
    code: 'B-4K9Q2M',
    unit: card(),
    unit_code: 'A-019',
    starts_at: at(3, 11),
    when_ar: 'الخميس 3 ديسمبر الساعة 11 الصبح',
    minutes: 60,
    place_ar: 'مركز مبيعات دليل، التجمع الخامس، القاهرة الجديدة',
    status: 'booked',
    status_ar: 'متأكدة',
    can_cancel: true,
    can_change: true,
    change_note_ar: null,
    ...over,
  }
}

export const PAST = viewingCard({ code: 'B-OLD123', starts_at: at(1, 10), when_ar: 'الثلاثاء 1 ديسمبر الساعة 10 الصبح', status: 'cancelled', status_ar: 'اتلغت', can_cancel: false, can_change: false })

export function requestCard(over: Partial<RequestCard> = {}): RequestCard {
  return {
    code: 'T-7F3K9Q',
    reason: 'human_requested',
    reason_ar: 'طلبت تكلم حد من المبيعات',
    status: 'open',
    status_ar: 'مستني حد يستلمه',
    created_at: '2026-11-24T20:00:00+02:00',
    created_ar: 'الثلاثاء 24 نوفمبر الساعة 8 المسا',
    due_ar: 'هيتواصل معاك حد من فريق المبيعات قبل الأربعاء 25 نوفمبر الساعة 12 الضهر',
    can_cancel: true,
    ...over,
  }
}
