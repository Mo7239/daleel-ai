import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'

import type { UnitCard as Card } from '@/lib/api'
import { B104, card } from '@/test/units'

import { deliveryText, floorText, money, monthYear, unitTitle } from './format'
import { UnitCard } from './UnitCard'

const show = (c: Card) =>
  render(
    <MemoryRouter>
      <UnitCard card={c} />
    </MemoryRouter>,
  )

const cleanupAndShow = (c: Card) => {
  cleanup()
  show(c)
}

describe('<UnitCard />', () => {
  it('a live offer: the badge, the old price struck through, the offer price', () => {
    show(card({ price_egp: 8_669_000, was_price_egp: 9_125_000, offer_pct: 5, offer_ends: '2026-12-31' }))
    const link = screen.getByRole('link', { name: /A-019/ })
    expect(link).toHaveTextContent('خصم 5% لحد 31 ديسمبر')
    expect(screen.getByLabelText('السعر قبل العرض 9,125,000')).toHaveClass('line-through')
    expect(link).toHaveTextContent('8,669,000')
  })

  it('the whole card opens the unit page and shows the facts from the API', () => {
    show(card())
    const link = screen.getByRole('link', { name: 'شقة 3 غرف بجنينة، المرحلة الأولى، كود A-019' })
    expect(link).toHaveAttribute('href', '/units/A-019')
    expect(link).toHaveTextContent('9,125,000')
    expect(link).toHaveTextContent('173 م²')
    expect(link).toHaveTextContent('أرضي')
    expect(link).toHaveTextContent('جاهزة للاستلام')
    expect(link).toHaveTextContent('تشطيب كامل')
    expect(link.querySelector('img')).toHaveAttribute('src', '/media/photos/0123456789abcdef/card.webp')
    expect(link.querySelector('img')).toHaveAttribute('loading', 'lazy') // 12 cards: only what is on screen loads
  })

  it('no photo yet: a placeholder, never a broken image; a delivery month instead of "ready"', () => {
    show(B104)
    const link = screen.getByRole('link')
    expect(link.querySelector('img')).toBeNull()
    expect(link).toHaveTextContent('تسليم يونيو 2027')
    expect(link).toHaveTextContent('دور 1')
  })

  it('a price that may not be said is never guessed', () => {
    show(card({ price_egp: null }))
    expect(screen.getByRole('link')).toHaveTextContent('السعر بيتحدّث حاليًا')
    expect(screen.getByRole('link')).not.toHaveTextContent('ج.م')
  })

  it('a unit sold since (an old chat card) says so', () => {
    show(card({ status: 'sold', price_egp: null }))
    expect(screen.getAllByText('اتباعت')).toHaveLength(2) // the badge, and instead of the price
    cleanupAndShow(card({ status: 'reserved', price_egp: null }))
    expect(screen.getAllByText('محجوزة لعميل')).toHaveLength(2) // a paid deposit, not a viewing
  })
})

describe('format', () => {
  it('writes the facts the same way everywhere', () => {
    expect(money(12_795_000)).toBe('12,795,000')
    expect(monthYear('2029-06-30')).toBe('يونيو 2029')
    expect(monthYear('2027-12-31')).toBe('ديسمبر 2027')
    expect(deliveryText({ ready_now: false, delivery: '2027-12-31' })).toBe('تسليم ديسمبر 2027')
    expect(floorText(0)).toBe('أرضي')
    expect(unitTitle({ type_ar: 'تاون هاوس', garden_m2: 0 })).toBe('تاون هاوس')
  })
})
