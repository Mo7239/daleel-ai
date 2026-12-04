import { describe, expect, it } from 'vitest'

import { activeCount, EMPTY_QUERY, pageNumbers, parseQuery, toApiParams, toSearch, toggle, withFilter } from './query'

describe('the units page URL', () => {
  it('a full URL becomes a query and back, unchanged', () => {
    const url = 'type=apartment_3br&type=duplex&phase=P1&view=pool&finishing=semi_finished&price_min=5000000&price_max=9500000&area_min=150&floor=ground&garden=1&ready=1&sort=area_desc&page=3'
    const q = parseQuery(new URLSearchParams(url))
    expect(q).toMatchObject({ types: ['apartment_3br', 'duplex'], priceMax: 9_500_000, floor: 'ground', garden: true, sort: 'area_desc', page: 3 })
    expect(toSearch(q).toString()).toBe(url)
  })

  it('the defaults leave the URL empty', () => {
    expect(toSearch(EMPTY_QUERY).toString()).toBe('')
    expect(parseQuery(new URLSearchParams(''))).toEqual(EMPTY_QUERY)
  })

  it('anything odd someone typed is dropped, never an error', () => {
    const q = parseQuery(new URLSearchParams('sort=random&page=-3&price_max=abc&floor=roof&type=&type=duplex&type=duplex&garden=yes'))
    expect(q).toEqual({ ...EMPTY_QUERY, types: ['duplex'] })
  })
})

describe('what the API gets', () => {
  it('the API names: a floor band becomes floor_min / floor_max, booleans are true', () => {
    const api = toApiParams({ ...EMPTY_QUERY, floor: 'mid', garden: true, types: ['townhouse'] })
    expect(api.toString()).toBe('type=townhouse&floor_min=4&floor_max=7&garden=true&sort=price_asc&page=1')
    expect(toApiParams({ ...EMPTY_QUERY, floor: 'high' }).get('floor_max')).toBeNull() // "8 وأعلى": no top
  })
})

describe('changing filters', () => {
  it('any filter change goes back to page 1', () => {
    expect(withFilter({ ...EMPTY_QUERY, page: 4 }, { garden: true })).toMatchObject({ garden: true, page: 1 })
  })

  it('counts what is on (sort and page are not filters)', () => {
    expect(activeCount({ ...EMPTY_QUERY, sort: 'price_desc', page: 2 })).toBe(0)
    expect(activeCount({ ...EMPTY_QUERY, types: ['duplex', 'townhouse'], priceMax: 1, priceMin: 1, garden: true })).toBe(4)
  })

  it('a chip toggles', () => {
    expect(toggle(['P1'], 'P2')).toEqual(['P1', 'P2'])
    expect(toggle(['P1', 'P2'], 'P1')).toEqual(['P2'])
  })

  it('the pager shows the ends and two pages around the current one', () => {
    expect(pageNumbers(1, 3)).toEqual([1, 2, 3])
    expect(pageNumbers(6, 12)).toEqual([1, 'gap', 4, 5, 6, 7, 8, 'gap', 12])
    expect(pageNumbers(2, 9)).toEqual([1, 2, 3, 4, 'gap', 9])
  })
})
