// "المشاريع" (admins): the list by market, a new project (one market; sale asks for construction + delivery), deleting
// only after typing the name, its pin on the map (a pasted Google Maps link, batch T1), and the project picker on
// the documents, units, new-unit and viewings pages.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'

import type { LiveModelRow, MasterplanRow, ProjectOption, ProjectRow, UnitChoices } from '@/lib/api'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API, MAIN_PROJECT } from '@/test/server'

const SALES = { ...NOUR, must_change_password: false }
const row = (over: Partial<ProjectRow> = {}): ProjectRow => ({
  code: 'DALEEL',
  name: 'دليل',
  developer: 'زاوولف',
  market: 'sale',
  market_ar: 'تمليك',
  governorate: 'cairo',
  governorate_ar: 'القاهرة',
  city: 'القاهرة الجديدة',
  area: 'التجمع الخامس',
  prefix: null,
  example_code: 'A-019',
  state: 'ready',
  state_ar: 'جاهز',
  listings: 200,
  documents: 3,
  main: true,
  can_delete: false,
  delete_blocked_ar: 'ده المشروع الأساسي.',
  ...over,
})
const RIHANA = row({ code: 'RH', name: 'ريحانة', market: 'rent', market_ar: 'إيجار', governorate: 'dakahlia', governorate_ar: 'الدقهلية', city: 'المنصورة', area: 'حي الجامعة', prefix: 'RH', example_code: 'RH-001', state: 'waiting', state_ar: 'مستني مستند', listings: 0, documents: 0, main: false, can_delete: true, delete_blocked_ar: null })
const board = (rows: ProjectRow[]) => ({ rows, counts: { all: rows.length, sale: rows.filter((r) => r.market === 'sale').length, rent: rows.filter((r) => r.market === 'rent').length, land: 0 } })
const RH_OPTION: ProjectOption = { code: 'RH', name: 'ريحانة', market: 'rent', market_ar: 'إيجار', place_ar: 'الدقهلية · المنصورة', ready: false, takes_listings: false, why_not_ar: 'مستني أول مستند عربي', main: false }
const NL_OPTION: ProjectOption = { code: 'NL', name: 'نايل لاندز', market: 'sale', market_ar: 'تمليك', place_ar: 'كفر الشيخ · دسوق', ready: true, takes_listings: true, why_not_ar: null, main: false }

describe('المشاريع', () => {
  it('lists the projects by market, adds one, and deletes one only after its name is typed', async () => {
    let rows = [row()]
    let created: unknown = null
    let removed: unknown = null
    const { user } = renderStaff('/projects', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/projects`, () => HttpResponse.json(board(rows))),
        http.post(`${API}/staff/projects`, async ({ request }) => {
          created = await request.json()
          rows = [...rows, RIHANA]
          return HttpResponse.json(RIHANA, { status: 201 })
        }),
        http.post(`${API}/staff/places/resolve`, async ({ request }) => {
          const { link } = (await request.json()) as { link: string }
          return link.includes('goo.gl')
            ? HttpResponse.json({ lat: 31.0409, lng: 31.3785 })
            : HttpResponse.json({ error: { code: 'validation_failed', message_ar: 'مش لاقي مكان في اللينك ده.' } }, { status: 422 })
        }),
        http.post(`${API}/staff/projects/RH/delete`, async ({ request }) => {
          removed = await request.json()
          rows = rows.filter((r) => r.code !== 'RH')
          return new HttpResponse(null, { status: 204 })
        }),
      ],
    })
    expect(await screen.findByText('A-019')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'مشروع جديد' }))
    const dialog = screen.getByRole('dialog', { name: 'مشروع جديد' })
    const add = within(dialog).getByRole('button', { name: 'أضف المشروع' })
    expect(add).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: /إيجار/ }))
    expect(within(dialog).queryByLabelText('حالة المشروع')).not.toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('اسم المشروع'), 'ريحانة')
    await user.type(within(dialog).getByLabelText('المطوّر'), 'شركة الريحان')
    await user.selectOptions(within(dialog).getByLabelText('المحافظة'), 'dakahlia')
    await user.type(within(dialog).getByLabelText('المدينة'), 'المنصورة')
    await user.type(within(dialog).getByLabelText('المنطقة'), 'حي الجامعة')
    await user.type(within(dialog).getByLabelText(/كود الإعلانات/), 'rh')
    expect(add).toBeDisabled() // its pin is still missing
    expect(dialog).toHaveTextContent('ناقص: مكانه على الخريطة')
    const link = within(dialog).getByLabelText('لينك جوجل ماب')
    await user.type(link, 'https://example.com/x')
    await user.click(within(dialog).getByRole('button', { name: 'حط الدبوس' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('مش لاقي مكان في اللينك ده.')
    await user.clear(link)
    await user.type(link, 'https://maps.app.goo.gl/abc')
    await user.click(within(dialog).getByRole('button', { name: 'حط الدبوس' }))
    expect(await within(dialog).findByText('31.04090, 31.37850')).toBeInTheDocument()
    expect(add).toBeEnabled()
    await user.click(add)
    expect(await screen.findByRole('status')).toHaveTextContent('اتضاف ريحانة.')
    expect(created).toMatchObject({ market: 'rent', name: 'ريحانة', governorate: 'dakahlia', prefix: 'RH', construction: null, place: { lat: '31.040900', lng: '31.378500' } })

    await user.click(screen.getByRole('button', { name: /إيجار/ }))
    expect(screen.queryByText('A-019')).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'امسح' }))
    const sure = screen.getByRole('dialog', { name: 'امسح ريحانة' })
    const go = within(sure).getByRole('button', { name: 'امسح نهائي' })
    expect(go).toBeDisabled()
    await user.type(within(sure).getByLabelText('اسم المشروع'), 'ريحانة')
    await user.click(go)
    expect(await screen.findByRole('status')).toHaveTextContent('اتمسح ريحانة.')
    expect(removed).toEqual({ confirm: 'ريحانة' })
  })

  it('a project without a pin says so on its row, and the pin is set from there', async () => {
    let put: unknown = null
    let rows = [row({ pin: null })]
    const { user } = renderStaff('/projects', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/projects`, () => HttpResponse.json(board(rows))),
        http.post(`${API}/staff/places/resolve`, () => HttpResponse.json({ lat: 30.0074, lng: 31.4913 })),
        http.put(`${API}/staff/projects/DALEEL/place`, async ({ request }) => {
          put = await request.json()
          rows = [row({ pin: { lat: 30.0074, lng: 31.4913 } })]
          return HttpResponse.json({ lat: 30.0074, lng: 31.4913 })
        }),
      ],
    })
    await user.click(await screen.findByRole('button', { name: 'لسه مالوش مكان على الخريطة — حطه' }))
    const dialog = screen.getByRole('dialog', { name: 'مكان دليل' })
    const save = within(dialog).getByRole('button', { name: 'احفظ المكان' })
    expect(save).toBeDisabled()
    await user.type(within(dialog).getByLabelText('لينك جوجل ماب'), 'https://maps.app.goo.gl/x{Enter}')
    await vi.waitFor(() => expect(save).toBeEnabled())
    await user.click(save)
    expect(await screen.findByRole('status')).toHaveTextContent('اتحفظ مكان دليل.')
    expect(put).toEqual({ lat: '30.007400', lng: '31.491300' })
    expect(await screen.findByRole('button', { name: 'عدّل مكانه على الخريطة' })).toBeInTheDocument()
  })

  it('"عدّل" opens the project filled in and saves all but its market and prefix', async () => {
    let sent: unknown = null
    let rows = [row({ pin: { lat: 30.0074, lng: 31.4913 }, construction: 'under_construction', delivery: '2028-06-30', total_area_feddan: 40 })]
    const { user } = renderStaff('/projects', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/projects`, () => HttpResponse.json(board(rows))),
        http.patch(`${API}/staff/projects/DALEEL`, async ({ request }) => {
          sent = await request.json()
          rows = [{ ...rows[0]!, developer: 'زاوولف للتطوير' }]
          return HttpResponse.json(rows[0])
        }),
      ],
    })
    await user.click(await screen.findByRole('button', { name: 'عدّل دليل' }))
    const dialog = screen.getByRole('dialog', { name: 'عدّل دليل' })
    expect(within(dialog).queryByLabelText(/كود الإعلانات/)).not.toBeInTheDocument()
    expect(dialog).toHaveTextContent('النوع والكود مبيتغيروش')
    expect(within(dialog).getByLabelText('اسم المشروع')).toHaveValue('دليل')
    expect(within(dialog).getByLabelText('حالة المشروع')).toHaveValue('under_construction')
    const dev = within(dialog).getByLabelText('المطوّر')
    await user.clear(dev)
    await user.type(dev, 'زاوولف للتطوير')
    await user.click(within(dialog).getByRole('button', { name: 'احفظ التعديل' }))
    expect(await screen.findByRole('status')).toHaveTextContent('اتحفظ تعديل دليل.')
    expect(sent).toEqual({ name: 'دليل', developer: 'زاوولف للتطوير', governorate: 'cairo', city: 'القاهرة الجديدة', area: 'التجمع الخامس', total_area_feddan: '40', construction: 'under_construction', delivery: '2028-06-30', place: { lat: '30.007400', lng: '31.491300' } })
  })

  it('a new unit only offers projects that take listings, and a new building is added in place', async () => {
    const asked: (string | null)[] = []
    let buildings = [{ id: 'n1', code: 'A', phase_ar: 'المرحلة الأولى', next_code: 'NL-001' }]
    const choices = (project: string | null): UnitChoices => ({
      project: project ?? 'DALEEL',
      project_ar: project ? 'نايل لاندز' : 'دليل',
      market: 'sale',
      furnishings: [],
      land_uses: [],
      utilities: [],
      papers: [],
      prefix: project ? 'NL' : null,
      next_code: project ? 'NL-001' : null,
      buildings: project ? buildings : [{ id: 'b1', code: 'A', phase_ar: 'المرحلة الأولى', next_code: 'A-201' }],
      types: [{ value: 'apartment_2br', label: 'شقة غرفتين' }],
      views: [{ value: 'pool', label: 'بيسين' }],
      finishings: [{ value: 'fully_finished', label: 'متشطبة' }],
      max_photos: 6,
      max_image_mb: 8,
      max_video_mb: 200,
    })
    let made: unknown = null
    const { user } = renderStaff('/units/new', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/projects/options`, () => HttpResponse.json([MAIN_PROJECT, NL_OPTION, RH_OPTION])),
        http.get(`${API}/staff/units/choices`, ({ request }) => {
          const p = new URL(request.url).searchParams.get('project')
          asked.push(p)
          return HttpResponse.json(choices(p))
        }),
        http.post(`${API}/staff/projects/NL/buildings`, async ({ request }) => {
          made = await request.json()
          buildings = [...buildings, { id: 'n2', code: 'B', phase_ar: 'المرحلة الأولى', next_code: 'NL-001' }]
          return HttpResponse.json({ id: 'n2', code: 'B' }, { status: 201 })
        }),
      ],
    })
    const picker = await screen.findByLabelText('المشروع')
    expect(await within(picker).findByRole('option', { name: /ريحانة · مستني أول مستند عربي/ })).toBeDisabled()
    await user.selectOptions(picker, 'NL')
    expect(await screen.findByText('كفر الشيخ · دسوق')).toBeInTheDocument()
    await screen.findByRole('option', { name: 'A · المرحلة الأولى' })
    expect(asked).toContain('NL')

    await user.click(screen.getByRole('button', { name: 'عمارة جديدة' }))
    await user.type(screen.getByLabelText(/كود العمارة الجديدة/), 'b')
    await user.click(screen.getByRole('button', { name: 'ضيف العمارة' }))
    expect(await screen.findByRole('option', { name: 'B · المرحلة الأولى' })).toBeInTheDocument()
    expect(made).toEqual({ code: 'B' })
    expect(screen.getByLabelText('العمارة')).toHaveValue('n2')
    expect(screen.getByLabelText(/الكود/)).toHaveValue('NL-001')
  })

  it('the units list filters by project; the building filter appears only for one project', async () => {
    const asked: string[] = []
    const { user } = renderStaff('/units', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/projects/options`, () => HttpResponse.json([MAIN_PROJECT, NL_OPTION])),
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json({ project: 'DALEEL', project_ar: 'دليل', prefix: null, next_code: null, buildings: [], types: [], views: [], finishings: [], max_photos: 6, max_image_mb: 8, max_video_mb: 200 })),
        http.get(`${API}/staff/units`, ({ request }) => {
          asked.push(new URL(request.url).search)
          return HttpResponse.json({ rows: [], total: 0, page: 1, pages: 1, counts: { all: 0, available: 0, reserved: 0, sold: 0 } })
        }),
      ],
    })
    expect(await screen.findByRole('option', { name: 'نايل لاندز · تمليك' })).toBeInTheDocument()
    expect(screen.queryByLabelText('العمارة')).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('المشروع'), 'NL')
    expect(await screen.findByLabelText('العمارة')).toBeInTheDocument()
    expect(asked.at(-1)).toContain('project=NL')
  })

  it("the viewings board shows the chosen project's sales center", async () => {
    const asked: string[] = []
    const strip = { today: '2026-12-02', days: [{ day: '2026-12-02', label_ar: 'الأربع 2 ديسمبر', hint_ar: 'النهارده', closed: false, viewings: 0 }] }
    const { user } = renderStaff('/viewings', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/projects/options`, () => HttpResponse.json([MAIN_PROJECT, NL_OPTION])),
        http.get(`${API}/staff/viewings`, ({ request }) => (asked.push(new URL(request.url).search), HttpResponse.json(strip))),
        http.get(`${API}/staff/viewings/days/:day`, ({ request }) => {
          asked.push(new URL(request.url).search)
          return HttpResponse.json({ day: '2026-12-02', label_ar: 'الأربع 2 ديسمبر', closed: false, numbers: { total: 0, attended: 0, no_show: 0, pending: 0 }, hours: [] })
        }),
      ],
    })
    await screen.findByRole('button', { name: /النهارده/ })
    await user.selectOptions(await screen.findByLabelText('المشروع'), 'NL')
    await screen.findByRole('button', { name: /النهارده/ })
    await user.click(screen.getByRole('button', { name: /النهارده/ }))
    expect(asked).toContain('?project=NL')
  })

  it("a project for sale takes its 3D model: uploaded, shown back, replaced and removed (batch M1)", async () => {
    let model: MasterplanRow | null = null
    let posted = 0
    const shown = { project: 'DALEEL', frames: 48, version: 1, updated_at: '2026-12-06T20:47:22Z', cover_url: '/media/masterplan/c.webp', buildings: ['A', 'B', 'T'], units_placed: 194, units_total: 201, unknown_units: ['Z-999'] }
    const { user } = renderStaff('/projects', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/projects`, () => HttpResponse.json(board([row(), RIHANA]))),
        http.get(`${API}/staff/projects/DALEEL/masterplan`, () => HttpResponse.json(model)),
        http.post(`${API}/staff/projects/DALEEL/masterplan`, async ({ request }) => {
          expect((await request.formData()).get('file')).toBeTruthy()
          posted += 1
          model = { ...shown, version: posted }
          return HttpResponse.json(model, { status: 201 })
        }),
        http.post(`${API}/staff/projects/DALEEL/masterplan/delete`, () => ((model = null), new HttpResponse(null, { status: 204 }))),
      ],
    })
    await screen.findByText('ريحانة')
    expect(screen.getAllByRole('button', { name: 'موديل المشروع (3D)' })).toHaveLength(1) // sale only
    await user.click(screen.getByRole('button', { name: 'موديل المشروع (3D)' }))
    const dialog = await screen.findByRole('dialog', { name: 'موديل دليل (3D)' })
    expect(await within(dialog).findByText(/لسه مالوش موديل/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'ارفع الموديل' })).toBeDisabled()

    await user.upload(within(dialog).getByLabelText('ملف الموديل (ZIP)'), new File(['PK'], 'daleel.zip', { type: 'application/zip' }))
    await user.click(within(dialog).getByRole('button', { name: 'ارفع الموديل' }))
    expect(await within(dialog).findByText('اترفع الموديل. الموقع بيعرضه دلوقتي.')).toBeInTheDocument()
    expect(dialog).toHaveTextContent('194 من 201 وحدة معروضة')
    expect(dialog).toHaveTextContent('Z-999')

    await user.upload(within(dialog).getByLabelText('ملف الموديل (ZIP)'), new File(['PK'], 'daleel2.zip', { type: 'application/zip' }))
    await user.click(within(dialog).getByRole('button', { name: 'بدّل الموديل' }))
    expect(await within(dialog).findByText('اتبدّل الموديل (نسخة 2). الموقع بيعرضه دلوقتي.')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'شيل الموديل' }))
    await user.click(within(dialog).getByRole('button', { name: 'أكيد، شيله من الموقع' }))
    expect(await within(dialog).findByText('اتشال الموديل من الموقع.')).toBeInTheDocument()
    expect(within(dialog).getByText(/لسه مالوش موديل/)).toBeInTheDocument()
  })

  it('a project for sale takes its live 3D model: uploaded, shown back, replaced and removed (batch M3)', async () => {
    let live: LiveModelRow | null = null
    let posted = 0
    const shown = { project: 'DALEEL', version: 1, updated_at: '2026-12-08T16:00:00Z', size_mb: 31.4, files: 74, buildings: ['A', 'B', 'Q'], units_placed: 190, units_total: 201, unknown_units: ['Z-999'], unknown_buildings: ['Q'] }
    const { user } = renderStaff('/projects', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/projects`, () => HttpResponse.json(board([row(), RIHANA]))),
        http.get(`${API}/staff/projects/DALEEL/live-model`, () => HttpResponse.json(live)),
        http.post(`${API}/staff/projects/DALEEL/live-model`, async ({ request }) => {
          expect((await request.formData()).get('file')).toBeTruthy()
          posted += 1
          live = { ...shown, version: posted }
          return HttpResponse.json(live, { status: 201 })
        }),
        http.post(`${API}/staff/projects/DALEEL/live-model/delete`, () => ((live = null), new HttpResponse(null, { status: 204 }))),
      ],
    })
    await screen.findByText('ريحانة')
    expect(screen.getAllByRole('button', { name: 'الموديل الحي (3D)' })).toHaveLength(1) // sale only
    await user.click(screen.getByRole('button', { name: 'الموديل الحي (3D)' }))
    const dialog = await screen.findByRole('dialog', { name: 'الموديل الحي لـ دليل (3D)' })
    expect(await within(dialog).findByText(/لسه مالوش موديل حي/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'ارفع الموديل الحي' })).toBeDisabled()

    await user.upload(within(dialog).getByLabelText('ملف الموديل الحي (ZIP)'), new File(['PK'], 'daleel_live.zip', { type: 'application/zip' }))
    await user.click(within(dialog).getByRole('button', { name: 'ارفع الموديل الحي' }))
    expect(await within(dialog).findByText('اترفع الموديل الحي. الموقع بيعرضه دلوقتي.')).toBeInTheDocument()
    expect(dialog).toHaveTextContent('190 من 201 وحدة معروضة')
    expect(dialog).toHaveTextContent('31.4 ميجا · 74 ملف')
    expect(dialog).toHaveTextContent('Z-999')
    expect(dialog).toHaveTextContent(/عماير في الموديل مش في المشروع.*Q/)

    await user.upload(within(dialog).getByLabelText('ملف الموديل الحي (ZIP)'), new File(['PK'], 'daleel_live2.zip', { type: 'application/zip' }))
    await user.click(within(dialog).getByRole('button', { name: 'بدّل الموديل الحي' }))
    expect(await within(dialog).findByText('اتبدّل الموديل الحي (نسخة 2). الموقع بيعرضه دلوقتي.')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'شيل الموديل الحي' }))
    await user.click(within(dialog).getByRole('button', { name: 'أكيد، شيله من الموقع' }))
    expect(await within(dialog).findByText('اتشال الموديل الحي من الموقع.')).toBeInTheDocument()
  })
})
