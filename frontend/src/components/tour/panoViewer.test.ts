// The 360° viewer's maths (batch T3): where a point of the picture lands on screen for a view, and the bounds of a
// view. The drawing itself needs a GPU; the maths that places the walk-to circles doesn't.
import { describe, expect, it } from 'vitest'

import { clampView, projectPoint, startFov } from './panoViewer'

const FOV = Math.PI / 2 // 90° up and down: on a square canvas, the screen's edge is 45° away
const W = 800
const H = 800

describe('projectPoint', () => {
  it('puts what the view faces in the middle of the screen', () => {
    const at = projectPoint({ yaw: 0.25, pitch: 0, fov: FOV }, W, H, 0.25, 0.5)!
    expect(at.x).toBeCloseTo(400)
    expect(at.y).toBeCloseTo(400)
  })

  it('turns clockwise across the picture: a larger u is to the right, higher (smaller v) is up', () => {
    const view = { yaw: 0, pitch: 0, fov: FOV }
    expect(projectPoint(view, W, H, 0.05, 0.5)!.x).toBeGreaterThan(400)
    expect(projectPoint(view, W, H, 0.95, 0.5)!.x).toBeLessThan(400)
    expect(projectPoint(view, W, H, 0, 0.4)!.y).toBeLessThan(400)
  })

  it('45° to the side is the edge of a square 90° view; behind the viewer is nowhere', () => {
    const view = { yaw: 0, pitch: 0, fov: FOV }
    expect(projectPoint(view, W, H, 0.12, 0.5)!.x).toBeCloseTo(400 + 400 * Math.tan(0.12 * 2 * Math.PI), 0)
    expect(projectPoint(view, W, H, 0.5, 0.5)).toBeNull()
    expect(projectPoint(view, W, H, 0.2, 0.5)).toBeNull() // 72°: off the screen
  })
})

describe('the view', () => {
  it('keeps yaw in 0..1, and pitch and zoom within bounds', () => {
    const v = clampView({ yaw: -0.25, pitch: 3, fov: 0.1 })
    expect(v.yaw).toBeCloseTo(0.75)
    expect(v.pitch).toBeCloseTo((85 * Math.PI) / 180)
    expect(v.fov).toBeCloseTo((35 * Math.PI) / 180)
  })

  it('starts wider on a tall phone screen', () => {
    expect(startFov(390, 600)).toBeGreaterThan(startFov(1000, 600))
  })
})
