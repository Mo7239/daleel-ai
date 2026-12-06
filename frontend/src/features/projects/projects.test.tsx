// "المشاريع" and a project's 3D model (batch M1): the cards; the model's buildings and units where they are, coloured by
// status and filtered; a building's floors; a unit's card and where it leads (its page, its 3D tour, Daleel); the link
// from a unit's own page; a project without a model; the home page's turning section; the header's new section.
// jsdom has no layout and no pictures: the stage is given a size here, and "less motion" keeps the model still (no
// slow turn), so what is drawn on frame 1 stays on frame 1.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { afterAll, beforeAll, describe, expect, it } from 'vitest'

import { apiError, renderApp, SARA } from '@/test/renderApp'
import { CARD, PAGE } from '@/test/projects'
import { API } from '@/test/server'
import { profile } from '@/test/units'

import { fit, loadOrder } from '@/components/masterplan/geometry'

const page = (body: unknown = PAGE, status = 200) => [http.get(`${API}/projects/:code`, () => HttpResponse.json(body as object, { status }))]
const cards = (body: unknown = [CARD]) => [http.get(`${API}/projects`, () => HttpResponse.json(body as object))]

const media = window.matchMedia
beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, get: () => 1280 })
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, get: () => 720 })
  window.matchMedia = ((q: string) => ({ matches: q.includes('reduce'), media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia
})
afterAll(() => {
  // @ts-expect-error -- the stubs go; Element.prototype's own getters (0 in jsdom) answer again
  delete HTMLElement.prototype.clientWidth
  // @ts-expect-error -- as above
  delete HTMLElement.prototype.clientHeight
  window.matchMedia = media
})

describe('المشاريع', () => {
  it('lists the projects: the model, what is left by status, the phases, the way in', async () => {
    renderApp('/projects', { handlers: cards() })
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('اتفرج على المشروع كله قبل ما تختار وحدتك')
    const card = screen.getByRole('link', { name: /استكشف المشروع 3D/ })
    expect(card).toHaveAttribute('href', '/projects/DALEEL')
    expect(card).toHaveTextContent('موديل 3D')
    expect(card).toHaveTextContent('2 متاح')
    expect(card).toHaveTextContent('1 محجوز')
    expect(card).toHaveTextContent('2 مباع')
    expect(card).toHaveTextContent('المرحلة الثالثة · على الخريطة')
    expect(card).toHaveTextContent('6.54 مليون جنيه')
    expect(card).toHaveTextContent('استكشف المشروع 3D')
    expect(screen.getByRole('link', { name: 'المشاريع', current: 'page' })).toHaveAttribute('href', '/projects') // the header
  })

  it('draws the buildings and the units that match; the filters change them', async () => {
    const { user } = renderApp('/projects/DALEEL', { handlers: page() })
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('دليل')
    expect(screen.getByRole('application', { name: /موديل دليل/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'عمارة A، 1 وحدة مناسبة' })).toBeInTheDocument() // متاح only, by default
    expect(screen.getByRole('button', { name: 'A-001، شقة غرفتين، أرضي، متاحة' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^A-002،/ })).not.toBeInTheDocument()
    expect(screen.getByText('2 وحدة تناسب اختيارك')).toBeInTheDocument()

    const status = screen.getByRole('group', { name: 'الحالة' })
    await user.click(within(status).getByRole('button', { name: 'مباع' }))
    expect(screen.getByRole('button', { name: 'A-002، شقة غرفتين، أرضي، اتباعت' })).toBeInTheDocument()
    expect(screen.getByText('4 وحدة تناسب اختيارك')).toBeInTheDocument()
    await user.click(within(screen.getByRole('group', { name: 'النوع' })).getByRole('button', { name: 'تاون هاوس' }))
    expect(screen.queryByRole('button', { name: /^A-001،/ })).not.toBeInTheDocument()
    expect(screen.getByText('2 وحدة تناسب اختيارك')).toBeInTheDocument()
    await user.click(within(status).getByRole('button', { name: 'متاح' })) // never all off: the last one stays
    await user.click(within(status).getByRole('button', { name: 'مباع' }))
    expect(within(status).getByRole('button', { name: 'مباع' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('a building: its floors by status; a unit: its card and where it leads', async () => {
    const { user, router } = renderApp('/projects/DALEEL', { handlers: page() })
    await user.click(await screen.findByRole('button', { name: 'عمارة A، 1 وحدة مناسبة' }))
    const panel = screen.getByRole('complementary', { name: 'عمارة A' })
    expect(panel).toHaveTextContent('المرحلة الأولى · جاهزة للاستلام')
    expect(panel).toHaveTextContent('الاستلام ديسمبر 2025')
    const floors = within(panel).getByRole('list', { name: 'وحدات عمارة A' })
    expect(within(floors).getAllByRole('listitem').map((r) => r.textContent)).toEqual(['الدور 1A-101', 'أرضيA-001A-002'])
    expect(router.state.location.search).toBe('?building=A')

    await user.click(within(floors).getByRole('button', { name: 'A-002، شقة غرفتين، اتباعت' }))
    const sold = screen.getByRole('complementary', { name: 'الوحدة A-002' })
    expect(sold).toHaveTextContent('الوحدة دي اتباعت')
    expect(within(sold).queryByRole('link', { name: /تفاصيل الوحدة/ })).not.toBeInTheDocument()
    expect(within(sold).getByRole('link', { name: 'شوف المتاح من نفس النوع' })).toHaveAttribute('href', '/units?project=DALEEL&type=apartment_2br')
    expect(within(sold).getByRole('link', { name: 'اسأل دليل عن وحدة شبهها' })).toHaveAttribute('href', '/chat?unit=A-002')

    await user.click(within(sold).getByRole('button', { name: 'عمارة A' })) // back to the building
    await user.click(within(screen.getByRole('list', { name: 'وحدات عمارة A' })).getByRole('button', { name: 'A-001، شقة غرفتين، متاحة' }))
    const free = screen.getByRole('complementary', { name: 'الوحدة A-001' })
    expect(free).toHaveTextContent('6,535,000')
    expect(free).toHaveTextContent('الجنينة45 م²')
    expect(within(free).getByRole('link', { name: 'تفاصيل الوحدة واحجز معاينة' })).toHaveAttribute('href', '/units/A-001')
    expect(within(free).getByRole('link', { name: 'ادخل جوه الوحدة 3D' })).toHaveAttribute('href', '/units/A-001/tour')
    expect(within(free).getByRole('link', { name: 'اسأل دليل عنها' })).toHaveAttribute('href', '/chat?unit=A-001')
    expect(router.state.location.search).toBe('?unit=A-001')
    await user.click(within(free).getByRole('button', { name: 'اقفل' }))
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
  })

  it('opens on a unit from its own page, turned to where it is seen best', async () => {
    renderApp('/projects/DALEEL?unit=A-101', { handlers: page() })
    const panel = await screen.findByRole('complementary', { name: 'الوحدة A-101' })
    expect(panel).toHaveTextContent('محجوزة')
    // A-101 is seen on frame 3 only: the model turned there, and its dot is drawn (chosen: shown whatever the filters)
    expect(screen.getByRole('button', { name: 'A-101، شقة 3 غرف، الدور 1، محجوزة' })).toBeInTheDocument()
  })

  it("a unit's page leads to its place on the model", async () => {
    renderApp('/units/A-019', { as: SARA, handlers: [http.get(`${API}/units/A-019`, () => HttpResponse.json(profile({ model_project: 'DALEEL' }))), http.get(`${API}/units/A-019/similar`, () => HttpResponse.json({ items: [] }))] })
    expect(await screen.findByRole('link', { name: /مكانها في المشروع/ })).toHaveAttribute('href', '/projects/DALEEL?unit=A-019')
  })

  it('a project without a model yet, and one that does not exist', async () => {
    renderApp('/projects/NL', { handlers: page({ ...PAGE, project: { ...CARD, code: 'NL', name_ar: 'نايل لاندز', has_model: false, turn: [], cover_url: null }, model: null }) })
    expect(await screen.findByText(/الموديل 3D للمشروع ده لسه بيتجهز/)).toBeInTheDocument()
    expect(screen.queryByRole('application')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /عمارة A/ })).toHaveTextContent('شوفها على الموديل') // the overview stays

    renderApp('/projects/NOPE', { handlers: [http.get(`${API}/projects/NOPE`, () => apiError(404, 'not_found', 'المشروع ده مش موجود.'))] })
    expect(await screen.findByText('المشروع ده مش موجود.')).toBeInTheDocument()
  })

  it('the home page turns the project as it scrolls, and leads to it', async () => {
    renderApp('/', { handlers: [...cards([{ ...CARD, has_model: false, code: 'NL', turn: [] }, CARD]), http.get(`${API}/recommendations/home`, () => HttpResponse.json({ personalized: false, rows: [] }))] })
    expect(await screen.findByRole('heading', { name: 'دليل', level: 2 })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'دليل، المشروع من فوق' })).toHaveAttribute('src', '/media/masterplan/lg1.webp')
    expect(screen.getByRole('heading', { name: 'المرحلة الثالثة' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'استكشف المشروع 3D' })).toHaveAttribute('href', '/projects/DALEEL')
  })
})

describe('the model arithmetic', () => {
  it('fetches the frames coarse first, every one once', () => {
    const order = loadOrder(48)
    expect(order.slice(0, 6)).toEqual([0, 8, 16, 24, 32, 40])
    expect(new Set(order).size).toBe(48)
  })

  it('covers the stage and keeps a move inside the picture', () => {
    const b = fit(1600, 900, 16 / 9, 1, [300, 0])
    expect([b.w, b.h, b.x, b.y]).toEqual([1600, 900, 0, 0]) // not zoomed: no move at all
    const z = fit(1600, 900, 16 / 9, 2, [5000, -5000])
    expect(z.pan).toEqual([800, -450]) // zoomed ×2: at most half the extra each way
  })
})
