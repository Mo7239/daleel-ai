// "الوحدات": the list and its filters, a new unit that can't be added until it is complete (photos uploaded one by one,
// the video), correcting a unit's facts and photo order, its own place on the map (batch T1), and taking it off the
// market (who it cancels, shown first).
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { DeskUnit, DeskUnitRow, UnitChoices } from '@/lib/api'
import { renderStaff, NOUR } from '@/test/renderStaff'
import { API } from '@/test/server'

const SALES = { ...NOUR, must_change_password: false }
const CHOICES: UnitChoices = {
  project: 'DALEEL',
  project_ar: 'دليل',
  market: 'sale',
  furnishings: [],
  land_uses: [],
  utilities: [],
  papers: [],
  prefix: null,
  next_code: null,
  buildings: [{ id: 'b1', code: 'A', phase_ar: 'المرحلة الأولى', next_code: 'A-201' }],
  types: [
    { value: 'apartment_2br', label: 'شقة 2 أوضة', bathrooms: 2 },
    { value: 'apartment_3br', label: 'شقة 3 أوض', bathrooms: 2 },
  ],
  views: [{ value: 'pool', label: 'حمام سباحة' }],
  finishings: [{ value: 'fully_finished', label: 'تشطيب كامل' }],
  max_photos: 6,
  max_image_mb: 15,
  max_video_mb: 300,
}
const ROW: DeskUnitRow = {
  code: 'A-019',
  project: 'DALEEL',
  project_ar: 'دليل',
  market: 'sale',
  furnishing_ar: null,
  land_use_ar: null,
  cover: '/media/photos/aaaaaaaaaaaaaaaa/card.webp',
  type_ar: 'شقة 3 أوض',
  building: 'A',
  floor: 4,
  area_m2: 165,
  view_ar: 'حديقة',
  status: 'available',
  status_ar: 'متاحة',
  listed: true,
  photos: 6,
  has_video: true,
  favorites: 12,
  upcoming: 3,
  price_ar: '4,250,000',
}
const photo = (k: string) => ({ key: `photos/${k.repeat(16)}`, card: `/media/photos/${k}/card.webp`, large: `/media/photos/${k}/large.webp` })
const UNIT: DeskUnit = {
  code: 'A-019',
  project: 'DALEEL',
  project_ar: 'دليل',
  market: 'sale',
  building_id: 'b1',
  building: 'A',
  phase_ar: 'المرحلة الأولى (جاهزة للاستلام)',
  status: 'available',
  status_ar: 'متاحة',
  facts: { unit_type_code: 'apartment_3br', floor: 4, area_m2: '165.00', garden_m2: '0.00', view: 'pool', finishing: 'fully_finished', delivery_date: '2027-06-30', bathrooms: 2 },
  type_ar: 'شقة 3 أوض',
  photos: [photo('a'), photo('b'), photo('c')],
  video: { key: 'videos/1111111111111111.mp4', url: '/media/videos/1.mp4' },
  favorites: 12,
  viewings: [
    { code: 'B-1', customer_id: 'c1', customer: 'أحمد السيد', when_ar: 'السبت 28 نوفمبر' },
    { code: 'B-2', customer_id: 'c2', customer: 'سارة فؤاد', when_ar: 'الاتنين 30 نوفمبر' },
  ],
  price_ar: '4,250,000',
  listed: true,
  price_request: null,
  prices: [{ price_ar: '4,250,000', version: 'v2', from_ar: '1 يوليو 2026', until_ar: '31 ديسمبر 2026', current: true, approved_by: null }],
  history: [],
}
const choicesHandler = http.get(`${API}/staff/units/choices`, () => HttpResponse.json(CHOICES))

describe('الوحدات', () => {
  it('lists units with their interest; the chips go to the API', async () => {
    const asked: string[] = []
    const { user } = renderStaff('/units', {
      as: SALES,
      handlers: [
        choicesHandler,
        http.get(`${API}/staff/units`, ({ request }) => {
          asked.push(new URL(request.url).search)
          return HttpResponse.json({ rows: [ROW], total: 1, page: 1, pages: 1, counts: { all: 200, available: 100, reserved: 20, sold: 80 } })
        }),
      ],
    })
    expect(await screen.findByText('200 وحدة · 100 متاحة · 20 محجوزة · 80 اتباعت')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'A-019' })[0]).toHaveAttribute('href', '/units/A-019')
    expect(screen.getByText('· 3 معاينات جاية')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'محجوزة' }))
    await screen.findByText('200 وحدة · 100 متاحة · 20 محجوزة · 80 اتباعت')
    expect(asked).toContain('?status=reserved&page=1')
  })

  it('a new unit stays locked until everything is there, then opens its page', async () => {
    let n = 0
    let created: unknown = null
    const { user } = renderStaff('/units/new', {
      as: SALES,
      handlers: [
        choicesHandler,
        http.post(`${API}/staff/units/media/photos`, () => HttpResponse.json(photo(String.fromCharCode(97 + n++)), { status: 201 })),
        http.post(`${API}/staff/units/media/videos`, () => HttpResponse.json({ key: 'videos/2222222222222222.mp4', url: '/media/v.mp4', seconds: 150 }, { status: 201 })),
        http.post(`${API}/staff/units`, async ({ request }) => {
          created = await request.json()
          return HttpResponse.json({ ...UNIT, code: 'A-201', listed: false, price_request: 'PR-AB12' }, { status: 201 })
        }),
        http.get(`${API}/staff/units/A-201`, () => HttpResponse.json({ ...UNIT, code: 'A-201', listed: false, price_request: 'PR-AB12', prices: [] })),
      ],
    })
    const add = await screen.findByRole('button', { name: 'ضيف الوحدة وابعت سعرها للأدمن' })
    expect(add).toBeDisabled()
    expect(screen.getByText(/ناقص:/).parentElement).toHaveTextContent('العمارة')

    await user.selectOptions(screen.getByLabelText('العمارة'), 'b1')
    expect(screen.getByLabelText(/الكود/)).toHaveValue('A-201')
    await user.selectOptions(screen.getByLabelText('النوع'), 'apartment_2br')
    await user.type(screen.getByLabelText('المساحة م²'), '120')
    await user.selectOptions(screen.getByLabelText('الفيو'), 'pool')
    await user.selectOptions(screen.getByLabelText('التشطيب'), 'fully_finished')
    await user.type(screen.getByLabelText('التسليم'), '2027-06-30')
    await user.type(screen.getByLabelText('السعر بالجنيه'), '6500000')
    const jpg = (name: string) => new File(['x'], name, { type: 'image/jpeg' })
    await user.upload(screen.getByLabelText('ضيف صور'), [jpg('1.jpg'), jpg('2.jpg')])
    expect(await screen.findByAltText('صورة 2')).toBeInTheDocument()
    expect(add).toBeDisabled()
    expect(screen.getByText(/ناقص:/).parentElement).toHaveTextContent('ناقص: 3 صور على الأقل، الفيديو')

    await user.upload(screen.getByLabelText('ضيف صور'), [jpg('3.jpg')])
    await user.upload(screen.getByLabelText('ارفع الفيديو'), new File(['v'], 'tour.mp4', { type: 'video/mp4' }))
    expect(await screen.findByText('كله جاهز.')).toBeInTheDocument()
    await user.click(screen.getAllByRole('button', { name: 'قدّمها' })[1]!) // the 2nd photo becomes the cover
    await user.click(add)
    expect(await screen.findByRole('status')).toHaveTextContent('وسعرها اتبعت للأدمن')
    expect(screen.getByRole('link', { name: /مخفية لحد موافقة السعر/ })).toHaveAttribute('href', '/prices?tab=requests&code=PR-AB12')
    expect(created).toMatchObject({ building_id: 'b1', code: 'A-201', area_m2: '120.00', garden_m2: '0.00', video_key: 'videos/2222222222222222.mp4', price_egp: 6500000, price_until: null, confirmed: false })
    expect((created as { photo_keys: string[] }).photo_keys).toEqual([photo('b').key, photo('a').key, photo('c').key])
  })

  it('a flat for rent asks for its terms, "متاحة من" and a monthly rent', async () => {
    let n = 0
    let created: unknown = null
    const RENT_CHOICES: UnitChoices = {
      ...CHOICES,
      project: 'RH',
      project_ar: 'ريحانة',
      market: 'rent',
      prefix: 'RH',
      next_code: 'RH-001',
      buildings: [{ id: 'r1', code: 'A', phase_ar: 'المرحلة الأولى (جاهزة للاستلام)', next_code: 'RH-001' }],
      furnishings: [
        { value: 'unfurnished', label: 'فاضية' },
        { value: 'semi_furnished', label: 'نص فرش' },
        { value: 'furnished', label: 'مفروشة' },
      ],
    }
    const { user } = renderStaff('/units/new?project=RH', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json(RENT_CHOICES)),
        http.post(`${API}/staff/units/media/photos`, () => HttpResponse.json(photo(String.fromCharCode(97 + n++)), { status: 201 })),
        http.post(`${API}/staff/units/media/videos`, () => HttpResponse.json({ key: 'videos/2222222222222222.mp4', url: '/media/v.mp4', seconds: 150 }, { status: 201 })),
        http.post(`${API}/staff/units`, async ({ request }) => {
          created = await request.json()
          return HttpResponse.json({ ...UNIT, code: 'RH-001', project: 'RH', market: 'rent', listed: false, price_request: 'PR-RR11' }, { status: 201 })
        }),
        http.get(`${API}/staff/units/RH-001`, () => HttpResponse.json({ ...UNIT, code: 'RH-001', project: 'RH', market: 'rent', listed: false, price_request: 'PR-RR11', prices: [] })),
      ],
    })
    await user.selectOptions(await screen.findByLabelText('العمارة'), 'r1')
    expect(screen.getByLabelText(/الكود/)).toHaveValue('RH-001')
    expect(screen.queryByLabelText('التسليم')).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('النوع'), 'apartment_2br')
    await user.type(screen.getByLabelText('المساحة م²'), '115')
    await user.selectOptions(screen.getByLabelText('الفيو'), 'pool')
    await user.selectOptions(screen.getByLabelText('التشطيب'), 'fully_finished')
    await user.type(screen.getByLabelText('متاحة من'), '2026-12-15')
    expect(screen.getByText(/ناقص:/).parentElement).toHaveTextContent('التأمين')
    await user.type(screen.getByLabelText(/التأمين/), '17000')
    expect(screen.getByLabelText(/التأمين/)).toHaveValue('17,000')
    await user.selectOptions(screen.getByLabelText('الفرش'), 'furnished')
    await user.type(screen.getByLabelText('الإيجار بالجنيه في الشهر'), '300')
    expect(screen.getByText(/ناقص:/).parentElement).toHaveTextContent('الإيجار الشهري')
    await user.clear(screen.getByLabelText('الإيجار بالجنيه في الشهر'))
    await user.type(screen.getByLabelText('الإيجار بالجنيه في الشهر'), '8500')
    const jpg = (name: string) => new File(['x'], name, { type: 'image/jpeg' })
    await user.upload(screen.getByLabelText('ضيف صور'), [jpg('1.jpg'), jpg('2.jpg'), jpg('3.jpg')])
    await user.upload(screen.getByLabelText('ارفع الفيديو'), new File(['v'], 'tour.mp4', { type: 'video/mp4' }))
    expect(await screen.findByText('كله جاهز.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'ضيف الوحدة وابعت سعرها للأدمن' }))
    expect(await screen.findByRole('status')).toHaveTextContent('وسعرها اتبعت للأدمن')
    expect(created).toMatchObject({ code: 'RH-001', delivery_date: '2026-12-15', price_egp: 8500, rent: { deposit_egp: 17000, min_months: 12, furnishing: 'furnished' } })
  })

  it('a plot asks for its own facts and a price per m², and sends the total', async () => {
    let n = 0
    let created: unknown = null
    const LAND_CHOICES: UnitChoices = {
      ...CHOICES,
      project: 'MG',
      project_ar: 'أرض الجامعة',
      market: 'land',
      prefix: 'MG',
      next_code: 'MG-001',
      buildings: [{ id: 'k1', code: 'B12', phase_ar: 'المشروع', next_code: 'MG-001' }],
      land_uses: [
        { value: 'residential', label: 'سكني' },
        { value: 'commercial', label: 'تجاري' },
      ],
      utilities: [{ value: 'full', label: 'مرافق كاملة' }],
      papers: [{ value: 'registered', label: 'مسجلة' }],
    }
    const { user } = renderStaff('/units/new?project=MG', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json(LAND_CHOICES)),
        http.post(`${API}/staff/units/media/photos`, () => HttpResponse.json(photo(String.fromCharCode(97 + n++)), { status: 201 })),
        http.post(`${API}/staff/units/media/videos`, () => HttpResponse.json({ key: 'videos/2222222222222222.mp4', url: '/media/v.mp4', seconds: 150 }, { status: 201 })),
        http.post(`${API}/staff/units`, async ({ request }) => {
          created = await request.json()
          return HttpResponse.json({ ...UNIT, code: 'MG-001', project: 'MG', market: 'land', listed: false, price_request: 'PR-LL11' }, { status: 201 })
        }),
        http.get(`${API}/staff/units/MG-001`, () => HttpResponse.json({ ...UNIT, code: 'MG-001', project: 'MG', market: 'land', listed: false, price_request: 'PR-LL11', prices: [] })),
      ],
    })
    await user.selectOptions(await screen.findByLabelText('البلوك'), 'k1')
    expect(screen.getByRole('button', { name: 'بلوك جديد' })).toBeInTheDocument()
    expect(screen.queryByLabelText('النوع')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('الحمامات')).not.toBeInTheDocument()
    await user.type(screen.getByLabelText('المساحة م²'), '600')
    await user.selectOptions(screen.getByLabelText('الاستخدام'), 'residential')
    await user.type(screen.getByLabelText(/نسبة البناء/), '60')
    await user.type(screen.getByLabelText(/الارتفاع/), '4')
    await user.type(screen.getByLabelText(/عرض الواجهة/), '20')
    await user.type(screen.getByLabelText(/عرض الشارع/), '15')
    await user.selectOptions(screen.getByLabelText('الواجهات'), '2')
    await user.selectOptions(screen.getByLabelText('المرافق'), 'full')
    await user.selectOptions(screen.getByLabelText('الورق'), 'registered')
    await user.type(screen.getByLabelText('متاحة من'), '2026-12-15')
    await user.type(screen.getByLabelText('سعر المتر بالجنيه'), '9000')
    expect(screen.getByText(/سعر القطعة كلها/)).toHaveTextContent('5,400,000 جنيه')
    const jpg = (name: string) => new File(['x'], name, { type: 'image/jpeg' })
    await user.upload(screen.getByLabelText('ضيف صور'), [jpg('1.jpg'), jpg('2.jpg'), jpg('3.jpg')])
    await user.upload(screen.getByLabelText('ارفع الفيديو'), new File(['v'], 'tour.mp4', { type: 'video/mp4' }))
    expect(await screen.findByText('كله جاهز.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'ضيف الوحدة وابعت سعرها للأدمن' }))
    expect(await screen.findByRole('status')).toHaveTextContent('وسعرها اتبعت للأدمن')
    expect(created).toMatchObject({
      code: 'MG-001',
      unit_type_code: 'land_plot',
      bathrooms: null,
      price_egp: 5_400_000,
      land: { land_use: 'residential', build_ratio_pct: 60, floors_above_ground: 4, frontage_m: '20.00', street_width_m: '15.00', facades: 2, utilities: 'full', papers: 'registered' },
    })
  })

  it("a unit is where its project is, unless it gets its own pin", async () => {
    let put: unknown = null
    const project_pin = { lat: 30.0074, lng: 31.4913 }
    const { user } = renderStaff('/units/A-019', {
      as: SALES,
      handlers: [
        choicesHandler,
        http.get(`${API}/staff/units/A-019`, () => HttpResponse.json({ ...UNIT, place: { same_as_project: true, pin: project_pin, project_pin } })),
        http.post(`${API}/staff/places/resolve`, () => HttpResponse.json({ lat: 30.02, lng: 31.47 })),
        http.put(`${API}/staff/units/A-019/place`, async ({ request }) => {
          put = await request.json()
          return HttpResponse.json({ same_as_project: false, pin: { lat: 30.02, lng: 31.47 }, project_pin })
        }),
      ],
    })
    const section = await screen.findByRole('region', { name: 'مكان الوحدة' })
    const same = within(section).getByRole('checkbox', { name: 'نفس مكان المشروع' })
    expect(same).toBeChecked()
    expect(within(section).queryByRole('button', { name: 'احفظ المكان' })).not.toBeInTheDocument()
    await user.click(same)
    await user.type(within(section).getByLabelText('لينك جوجل ماب'), 'https://maps.app.goo.gl/flat')
    await user.click(within(section).getByRole('button', { name: 'حط الدبوس' }))
    expect(await within(section).findByText('30.02000, 31.47000')).toBeInTheDocument()
    await user.click(within(section).getByRole('button', { name: 'احفظ المكان' }))
    expect(await screen.findByRole('status')).toHaveTextContent('اتحفظ مكان الوحدة.')
    expect(put).toEqual({ same_as_project: false, pin: { lat: '30.020000', lng: '31.470000' } })
  })

  it('a flat for rent that is taken says "اتأجرت"', async () => {
    renderStaff('/units/RH-001', {
      as: SALES,
      handlers: [choicesHandler, http.get(`${API}/staff/units/RH-001`, () => HttpResponse.json({ ...UNIT, code: 'RH-001', market: 'rent', project: 'RH' }))],
    })
    expect(await screen.findByRole('button', { name: 'اتأجرت' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'اتباعت' })).not.toBeInTheDocument()
  })

  it('reserving shows who it cancels first, then says what happened', async () => {
    let sent: unknown = null
    const { user } = renderStaff('/units/A-019', {
      as: SALES,
      handlers: [
        choicesHandler,
        http.get(`${API}/staff/units/A-019`, () => HttpResponse.json(UNIT)),
        http.get(`${API}/staff/units/A-019/impact`, () => HttpResponse.json({ viewings: UNIT.viewings })),
        http.post(`${API}/staff/units/A-019/status`, async ({ request }) => {
          sent = await request.json()
          return HttpResponse.json({ unit: { ...UNIT, status: 'reserved', status_ar: 'محجوزة', viewings: [] }, cancelled: 2 })
        }),
        http.patch(`${API}/staff/units/A-019`, async ({ request }) => HttpResponse.json({ ...UNIT, facts: await request.json() })),
      ],
    })
    expect(await screen.findByText('أحمد السيد')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'احفظ التعديل' })).toBeDisabled()
    await user.clear(await screen.findByLabelText('المساحة م²')) // the form waits for its project's choices
    await user.type(screen.getByLabelText('المساحة م²'), '170')
    await user.click(screen.getByRole('button', { name: 'احفظ التعديل' }))
    expect(await screen.findByRole('status')).toHaveTextContent('البيانات اتحفظت.')

    await user.click(screen.getByRole('button', { name: 'اتحجزت' }))
    const dialog = screen.getByRole('dialog', { name: 'A-019 اتحجزت' })
    expect(await within(dialog).findByText('فيه 2 عملاء تانيين حاجزين يعاينوها:')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'أكّد' }))
    expect(await screen.findByRole('status')).toHaveTextContent('الوحدة بقت محجوزة. واتلغت 2 معاينات واتبعتلهم إيميل.')
    expect(sent).toEqual({ status: 'reserved', customer_id: null })
    expect(screen.getByRole('button', { name: 'رجعت متاحة' })).toBeInTheDocument()
  })
})
