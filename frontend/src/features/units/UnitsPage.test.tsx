import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import { apiError, renderApp } from '@/test/renderApp'
import { API } from '@/test/server'
import { B104, card, page } from '@/test/units'

/** An answer for /units (give it to renderApp) that records every query the page sent. */
function listing(answer: (params: URLSearchParams) => Response = () => HttpResponse.json(page([card(), B104], { total: 100, pages: 9 }))) {
  const asked: URLSearchParams[] = []
  const handler = http.get(`${API}/units`, ({ request }) => {
    const params = new URL(request.url).searchParams
    asked.push(params)
    return answer(params)
  })
  return { asked, handlers: [handler] }
}

describe('<UnitsPage />', () => {
  it('a guest can browse: cards, the count, the pages', async () => {
    const { asked, handlers } = listing()
    renderApp('/units', { handlers })
    expect(await screen.findByRole('link', { name: /كود A-019/ })).toHaveAttribute('href', '/units/A-019')
    expect(screen.getByRole('link', { name: /كود B-104/ })).toBeInTheDocument()
    expect(screen.getByText('100 وحدة متاحة في دليل')).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'الصفحات' })).toHaveTextContent('9')
    expect(asked[0]?.toString()).toBe('sort=price_asc&page=1')
  })

  it('a filter is a chip, the URL keeps it, the API gets it — and the chip removes it', async () => {
    const { asked, handlers } = listing((params) =>
      HttpResponse.json(params.has('type') ? page([card()], { total: 48, pages: 4 }) : page([card(), B104], { total: 100, pages: 9 })),
    )
    const { router, user } = renderApp('/units', { handlers })
    const panel = await screen.findByRole('group', { name: 'نوع الوحدة' })
    await user.click(within(panel).getByRole('button', { name: /شقة 3 غرف/ }))

    expect(await screen.findByText('48 وحدة مطابقة من 100 وحدة متاحة في دليل')).toBeInTheDocument()
    expect(router.state.location.search).toBe('?type=apartment_3br')
    expect(asked.at(-1)?.getAll('type')).toEqual(['apartment_3br'])
    expect(within(panel).getByRole('button', { name: /شقة 3 غرف/ })).toHaveAttribute('aria-pressed', 'true')

    await user.click(screen.getByRole('button', { name: 'شيل فلتر شقة 3 غرف' }))
    expect(await screen.findByText('100 وحدة متاحة في دليل')).toBeInTheDocument()
    expect(router.state.location.search).toBe('')
  })

  it('a shared link opens with its filters already on', async () => {
    const { asked, handlers } = listing()
    renderApp('/units?garden=1&floor=ground&sort=price_desc', { handlers })
    await screen.findByRole('link', { name: /كود A-019/ })
    expect(asked[0]?.toString()).toBe('floor_min=0&floor_max=0&garden=true&sort=price_desc&page=1')
    expect(screen.getByRole('button', { name: 'شيل فلتر بجنينة' })).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'بجنينة' })).toBeChecked()
  })

  it('the pages and the sort', async () => {
    const { asked, handlers } = listing()
    const { router, user } = renderApp('/units', { handlers })
    await screen.findByRole('link', { name: /كود A-019/ })
    await user.click(screen.getByRole('button', { name: 'الصفحة اللي بعدها' }))
    expect(router.state.location.search).toBe('?page=2')
    await screen.findByRole('button', { name: '2', current: 'page' })
    expect(asked.at(-1)?.get('page')).toBe('2')

    await user.selectOptions(screen.getAllByRole('combobox', { name: 'ترتيب حسب' })[0]!, 'area_desc')
    expect(router.state.location.search).toBe('?sort=area_desc') // a new order starts again at page 1
  })

  it('nothing matches: says so, and one tap clears the filters', async () => {
    const { handlers } = listing((params) => HttpResponse.json(params.has('view') ? page([]) : page([card()], { total: 100, pages: 9 })))
    const { router, user } = renderApp('/units?view=pool&type=duplex', { handlers })
    expect(await screen.findByText('مفيش وحدات بالفلاتر دي')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'امسح الفلاتر' }))
    expect(router.state.location.search).toBe('')
    expect(await screen.findByRole('link', { name: /كود A-019/ })).toBeInTheDocument()
  })

  it('the API failing: an Arabic message and a retry that works', async () => {
    let calls = 0
    const { handlers } = listing(() => (++calls === 1 ? apiError(503, 'dependency_unavailable', 'في ضغط على السيستم دلوقتي، جرب تاني كمان دقيقة.') : HttpResponse.json(page([card()]))))
    const { user } = renderApp('/units', { handlers })
    expect(await screen.findByRole('alert')).toHaveTextContent('في ضغط على السيستم دلوقتي')
    await user.click(screen.getByRole('button', { name: 'حاول تاني' }))
    expect(await screen.findByRole('link', { name: /كود A-019/ })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('on a phone the filters open as a sheet with the live count', async () => {
    const { handlers } = listing()
    const { user } = renderApp('/units', { handlers })
    await screen.findByRole('link', { name: /كود A-019/ })
    await user.click(screen.getByRole('button', { name: /^الفلاتر/ }))
    const sheet = screen.getByRole('dialog', { name: 'الفلاتر' })
    expect(within(sheet).getByRole('button', { name: 'اعرض 100 وحدة' })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
