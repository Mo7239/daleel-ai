// A project's live 3D model on its page (batch M3). jsdom has no WebGL: the viewer is a stand-in that records what the
// page asks of it and lets the test play the visitor (a click on a unit, on a building). What is checked: the page
// opens with the live model when the device can run it, colours it from the database, applies the filters, flies to a
// unit or building when chosen (also from a unit's own link) and back out when the panel closes; a device that can't
// run it, or a model that fails, gets the frames of the old turn; the visitor can switch, and the choice is kept.
import { act, cleanup, screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ViewerOptions } from '@/components/site3d/viewer'
import { renderApp } from '@/test/renderApp'
import { CARD, PAGE } from '@/test/projects'
import { API } from '@/test/server'

const viewer = vi.hoisted(() => {
  const state = { opts: null as null | Record<string, unknown>, fail: false, made: 0 }
  const api = {
    flyToUnit: vi.fn(),
    flyToBuilding: vi.fn(),
    home: vi.fn(),
    hold: vi.fn(),
    zoomBy: vi.fn(),
    pause: vi.fn(),
    select: vi.fn(),
    setStatuses: vi.fn(),
    setShown: vi.fn(),
    setInset: vi.fn(),
    dispose: vi.fn(),
  }
  return { state, api }
})
const support = vi.hoisted(() => ({ runs: true }))

vi.mock('@/components/site3d/viewer', () => ({
  createSiteViewer: async (_el: HTMLElement, opts: Record<string, unknown>) => {
    viewer.state.made += 1
    viewer.state.opts = opts
    if (viewer.state.fail) throw new Error('no webgl')
    return viewer.api
  },
}))
vi.mock('@/components/site3d/support', async (real) => ({
  ...(await real<typeof import('@/components/site3d/support')>()),
  canRunLive: () => support.runs,
}))

const LIVE = { ...PAGE, project: { ...CARD, has_live: true }, live: { version: 3, base_url: '/media/live/abc123/' } }
const page = (body: unknown = LIVE) => [http.get(`${API}/projects/:code`, () => HttpResponse.json(body as object))]
const opts = () => viewer.state.opts as ViewerOptions
/** The last filter the page gave the viewer, as the codes it lets through. */
const shownNow = () => {
  const show = viewer.api.setShown.mock.calls.at(-1)![0] as (c: string) => boolean
  return PAGE.units.map((u) => u.code).filter(show)
}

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
beforeEach(() => {
  viewer.state.opts = null
  viewer.state.fail = false
  viewer.state.made = 0
  support.runs = true
  localStorage.clear()
})

describe('الموديل الحي', () => {
  it('opens with the live model, coloured from the database, the filters applied', async () => {
    const { user } = renderApp('/projects/DALEEL', { handlers: page() })
    expect(await screen.findByRole('img', { name: /موديل دليل الحي/ })).toBeInTheDocument()
    await waitFor(() => expect(viewer.api.setStatuses).toHaveBeenCalled())
    expect(opts().base).toBe('/media/live/abc123/')
    expect(viewer.api.setStatuses).toHaveBeenLastCalledWith(Object.fromEntries(PAGE.units.map((u) => [u.code, u.status])))
    expect(shownNow()).toEqual(PAGE.units.filter((u) => u.status === 'available').map((u) => u.code)) // متاح by default
    expect(screen.queryByRole('application', { name: /موديل دليل/ })).not.toBeInTheDocument() // not the frames

    await user.click(within(screen.getByRole('group', { name: 'الحالة' })).getByRole('button', { name: 'مباع' }))
    expect(shownNow()).toEqual(PAGE.units.filter((u) => u.status !== 'reserved').map((u) => u.code))

    await user.click(screen.getByRole('button', { name: 'قرّب' }))
    expect(viewer.api.zoomBy).toHaveBeenCalledWith(1.4)
    await user.pointer({ keys: '[MouseLeft>]', target: screen.getByRole('button', { name: 'لقدّام' }) })
    expect(viewer.api.hold).toHaveBeenLastCalledWith('forward', true)
    await user.pointer({ keys: '[/MouseLeft]', target: screen.getByRole('button', { name: 'لقدّام' }) })
    expect(viewer.api.hold).toHaveBeenLastCalledWith('forward', false)
  })

  it('a unit or a building clicked on the model opens its panel and flies there; closing flies back out', async () => {
    const { user, router } = renderApp('/projects/DALEEL', { handlers: page() })
    await waitFor(() => expect(viewer.api.setStatuses).toHaveBeenCalled())

    act(() => opts().onBuildingClick?.('A'))
    const panel = await screen.findByRole('complementary', { name: 'عمارة A' })
    expect(router.state.location.search).toBe('?building=A')
    expect(viewer.api.flyToBuilding).toHaveBeenLastCalledWith('A')
    expect(viewer.api.setInset).toHaveBeenLastCalledWith(460, 0) // the picture centres left of the side panel
    expect(shownNow()).toEqual(PAGE.units.filter((u) => u.building === 'A').map((u) => u.code)) // all its floors
    expect(panel).toHaveTextContent('المرحلة الأولى')

    act(() => opts().onUnitHover?.('A-001', { x: 300, y: 200 }))
    expect(screen.getByRole('tooltip')).toHaveTextContent(/A-001\s*متاحة/)
    act(() => opts().onUnitClick?.('A-001'))
    expect(await screen.findByRole('complementary', { name: 'الوحدة A-001' })).toBeInTheDocument()
    expect(viewer.api.flyToUnit).toHaveBeenLastCalledWith('A-001')

    act(() => opts().onBuildingClick?.('Q')) // a building the project doesn't have: nothing
    expect(router.state.location.search).toBe('?unit=A-001')

    await user.click(screen.getByRole('button', { name: 'اقفل' }))
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    expect(viewer.api.home).toHaveBeenCalledTimes(1)
    expect(viewer.api.setInset).toHaveBeenLastCalledWith(0, 0)
  })

  it("a unit's own link opens the model flown to it", async () => {
    renderApp('/projects/DALEEL?unit=a-001', { handlers: page() })
    await waitFor(() => expect(viewer.api.flyToUnit).toHaveBeenCalledWith('A-001'))
    expect(screen.getByRole('complementary', { name: 'الوحدة A-001' })).toBeInTheDocument()
  })

  it("a device that can't run it gets the frames; a model that fails too", async () => {
    support.runs = false
    renderApp('/projects/DALEEL', { handlers: page() })
    expect(await screen.findByRole('application', { name: /موديل دليل/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'افتح الموديل الحي' })).not.toBeInTheDocument()
    expect(viewer.state.made).toBe(0) // never even downloaded
    cleanup()

    support.runs = true
    viewer.state.fail = true
    renderApp('/projects/DALEEL', { handlers: page() })
    expect(await screen.findByRole('application', { name: /موديل دليل/ })).toBeInTheDocument()
  })

  it('the visitor switches between the live model and the frames; the choice is kept', async () => {
    const { user } = renderApp('/projects/DALEEL', { handlers: page() })
    await waitFor(() => expect(viewer.api.setStatuses).toHaveBeenCalled())
    await user.click(screen.getByRole('button', { name: 'اعرض الصور بدل الموديل الحي' }))
    expect(screen.getByRole('application', { name: /موديل دليل/ })).toBeInTheDocument()
    expect(viewer.api.dispose).toHaveBeenCalled()
    cleanup()

    const again = renderApp('/projects/DALEEL', { handlers: page() })
    expect(await screen.findByRole('application', { name: /موديل دليل/ })).toBeInTheDocument() // kept
    await again.user.click(screen.getByRole('button', { name: 'افتح الموديل الحي' }))
    expect(await screen.findByRole('img', { name: /موديل دليل الحي/ })).toBeInTheDocument()
  })

  it('a live model with no frames: no switch, and a failure shows the note', async () => {
    viewer.state.fail = true
    renderApp('/projects/DALEEL', { handlers: page({ ...LIVE, model: null }) })
    expect(await screen.findByText(/الموديل 3D للمشروع ده لسه بيتجهز/)).toBeInTheDocument()
  })
})
