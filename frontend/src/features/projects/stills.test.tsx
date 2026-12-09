// A project whose model is stills (batch M4), VOOM-style: it opens on the stills even with a live model (the live one
// is the button beside them); every unit in sight is its own outline in its status's colour, filtered; the views are
// switched from their pictures; zoomed in or chosen, the numbers sit on the units; a link to a unit opens on the
// still that shows it best; a unit seen in no still leads to the live model. And the tiles' arithmetic.
// jsdom has no layout and no pictures: the stage is given a size, and "less motion" makes every move instant.
import { act, screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'

import { tileLevel, tilesInSight } from '@/components/masterplan/geometry'
import type { ProjectModel, ProjectPage } from '@/lib/api'
import { renderApp } from '@/test/renderApp'
import { PAGE } from '@/test/projects'
import { API } from '@/test/server'

// this "device" can run the live model: the stills must still lead
vi.mock('@/components/site3d/support', () => ({ canRunLive: () => true, savedView: () => 'live', saveView: () => {} }))

const square = (x: number, y: number, s: number): [number, number][] => [
  [x, y],
  [x + s, y],
  [x + s, y + s],
  [x, y + s],
]
const tiles = (i: number) => ({ base: `/media/masterplan/tiles/v${i}/`, width: 7680, height: 4320, size: 512, levels: 5 })

// three stills: A-001 shows in 1 (small) and 2 (big: its best); A-002 in 1; A-101 (reserved) in 3; T-001 in 1
const STILLS: ProjectModel = {
  mode: 'views',
  version: 2,
  aspect: 1.7778,
  frames: [1, 2, 3].map((i) => ({ lg: `/media/masterplan/lg${i}.webp`, sm: `/media/masterplan/sm${i}.webp`, xl: `/media/masterplan/xl${i}.webp`, tiles: tiles(i) })),
  shapes: {
    '1': [
      { id: 'A', unit: null, polys: [square(0.2, 0.3, 0.2)], top: [0.3, 0.3] },
      { id: 'A', unit: 'A-001', polys: [square(0.22, 0.42, 0.02)], top: [0.23, 0.43] },
      { id: 'A', unit: 'A-002', polys: [square(0.3, 0.42, 0.04)], top: [0.32, 0.44] },
      { id: 'T', unit: 'T-001', polys: [square(0.6, 0.6, 0.05)], top: [0.62, 0.62] },
    ],
    '2': [
      { id: 'A', unit: null, polys: [square(0.3, 0.3, 0.3)], top: [0.45, 0.3] },
      { id: 'A', unit: 'A-001', polys: [square(0.35, 0.4, 0.06)], top: [0.38, 0.43] },
    ],
    '3': [{ id: 'A', unit: 'A-101', polys: [square(0.4, 0.4, 0.05)], top: [0.42, 0.42] }],
  },
  spots: {
    'A-001': { building: 'A', at: { '1': [0.23, 0.43], '2': [0.38, 0.43] }, best: 2 },
    'A-002': { building: 'A', at: { '1': [0.32, 0.44] }, best: 1 },
    'A-101': { building: 'A', at: { '3': [0.42, 0.42] }, best: 3 },
    'T-001': { building: 'T', at: { '1': [0.62, 0.62] }, best: 1 },
  },
}
const VIEWS: ProjectPage = { ...PAGE, model: STILLS, live: { version: 1, base_url: '/media/live/abc/' } }
const page = (body: ProjectPage = VIEWS) => [http.get(`${API}/projects/:code`, () => HttpResponse.json(body))]
const outlines = () => [...document.querySelectorAll('svg path title')].map((t) => t.textContent)

const media = window.matchMedia
beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, get: () => 1280 })
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, get: () => 720 })
  window.matchMedia = ((q: string) => ({ matches: q.includes('reduce'), media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia
})
afterAll(() => {
  // @ts-expect-error -- the stubs go
  delete HTMLElement.prototype.clientWidth
  // @ts-expect-error -- as above
  delete HTMLElement.prototype.clientHeight
  window.matchMedia = media
})

describe('صور المشروع (VOOM)', () => {
  it('opens on the stills, every unit its own outline in its colour, filtered; the views switch from their pictures', async () => {
    const { user } = renderApp('/projects/DALEEL', { handlers: page() })
    expect(await screen.findByRole('application', { name: /صور دليل من فوق/ })).toBeInTheDocument()
    expect(screen.queryByRole('application', { name: /موديل دليل الحي/ })).not.toBeInTheDocument() // the stills lead
    expect(outlines()).toEqual(['A-001، متاحة', 'T-001، متاحة']) // متاح only, by default
    expect(screen.getByRole('button', { name: 'عمارة A، 1 وحدة مناسبة' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^A-001،/ })).not.toBeInTheDocument() // no numbers on the whole picture

    await user.click(within(screen.getByRole('group', { name: 'الحالة' })).getByRole('button', { name: 'مباع' }))
    expect(outlines()).toEqual(['A-001، متاحة', 'A-002، اتباعت', 'T-001، متاحة'])

    const views = screen.getByRole('group', { name: 'المناظر' })
    expect(within(views).getAllByRole('button').map((b) => b.getAttribute('aria-pressed'))).toEqual(['true', 'false', 'false'])
    await user.click(within(views).getByRole('button', { name: 'المنظر 3' }))
    expect(within(views).getByRole('button', { name: 'المنظر 3' })).toHaveAttribute('aria-pressed', 'true')
    expect(outlines()).toEqual([]) // A-101 is reserved: not in the filter
    await user.click(within(screen.getByRole('group', { name: 'الحالة' })).getByRole('button', { name: 'محجوز' }))
    expect(outlines()).toEqual(['A-101، محجوزة'])

    await user.click(screen.getByRole('button', { name: 'قرّب' }))
    await user.click(screen.getByRole('button', { name: 'قرّب' })) // 2.25×: the numbers on the units
    expect(screen.getByRole('button', { name: 'A-101، شقة 3 غرف، محجوزة' })).toBeInTheDocument()
  })

  it('a unit: on the still that shows it best, its number on it; one in no still leads to the live model', async () => {
    const { user } = renderApp('/projects/DALEEL?unit=A-001', { handlers: page() })
    const views = await screen.findByRole('group', { name: 'المناظر' })
    await act(() => new Promise((r) => setTimeout(r, 20)))
    expect(within(views).getByRole('button', { name: 'المنظر 2' })).toHaveAttribute('aria-pressed', 'true') // bigger there
    expect(screen.getByRole('button', { name: 'A-001، شقة غرفتين، متاحة' })).toBeInTheDocument()
    expect(screen.getByRole('complementary', { name: 'الوحدة A-001' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'اقفل' }))
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'جولة حرة 3D' })).toBeInTheDocument() // the live model, beside
  })

  it('a unit seen in no still: its card says where to see it — the live model', async () => {
    renderApp('/projects/DALEEL?unit=T-002', { handlers: page() })
    const panel = await screen.findByRole('complementary', { name: 'الوحدة T-002' })
    expect(within(panel).getByRole('button', { name: 'ورّيني مكانها على الموديل' })).toBeInTheDocument()
  })

  it('cuts the picture into the tiles on screen, at the level its pixels need', () => {
    expect(tileLevel(7680, 7680, 5)).toBe(0) // shown at full size: the original
    expect(tileLevel(7680, 3000, 5)).toBe(1) // 3840 is enough
    expect(tileLevel(7680, 1500, 5)).toBe(2)
    expect(tileLevel(7680, 100, 5)).toBe(4) // never past the smallest
    // a 1280×720 stage, level 1 (3840×2160) drawn at 2/3 of its size: its top-left 4 × 3 tiles are in sight
    const box = { x: 0, y: 0, w: 2560, h: 1440 }
    expect(tilesInSight(box, 1280, 720, 3840, 2160, 512)).toHaveLength(4 * 3)
    const moved = { x: -2560 + 1280, y: -1440 + 720, w: 2560, h: 1440 } // the bottom-right corner
    const seen = tilesInSight(moved, 1280, 720, 3840, 2160, 512)
    expect(seen.at(-1)).toEqual([7, 4]) // the last column and row of level 1
    expect(seen[0]).toEqual([3, 2])
  })
})
