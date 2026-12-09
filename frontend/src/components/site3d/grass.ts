// Real grass under the camera: when the camera comes down near a lawn, scanned grass clumps grow around the spot it
// looks at (dense close by, thinning out at the edge), so a close look shows blades, not a flat texture. Farther away
// the lawn's own texture is enough, and nothing extra is drawn.
//
//   where      a grid of the lawns (0.5 m cells) made once from the scene's "lawn" surfaces, seen from above
//   when       the camera within GRASS_HEIGHT of the ground; the patch is rebuilt when the spot moves STEP metres
import * as THREE from 'three'

const CELL = 0.5
const RADIUS = 13
const STEP = 3
const DENSITY = 24 // clumps per m² at the centre
export const GRASS_HEIGHT = 34

export class Grass {
  readonly group = new THREE.Group()
  private grid: Float32Array // the lawn's height in each cell, NaN where there is none
  private origin: THREE.Vector2
  private w: number
  private h: number
  private meshes: THREE.InstancedMesh[]
  private at = new THREE.Vector2(1e9, 1e9)
  private capacity: number

  constructor(lawns: THREE.Mesh[], blockers: THREE.Mesh[], clumps: { geo: THREE.BufferGeometry; mat: THREE.Material }[], scale = 1) {
    const box = new THREE.Box3()
    lawns.forEach((m) => box.expandByObject(m))
    this.origin = new THREE.Vector2(box.min.x, box.min.z)
    this.w = Math.ceil((box.max.x - box.min.x) / CELL) + 1
    this.h = Math.ceil((box.max.z - box.min.z) / CELL) + 1
    this.grid = new Float32Array(this.w * this.h).fill(Number.NaN)
    for (const m of lawns) this.paint(m, false)
    for (const m of blockers) this.paint(m, true) // paths, decks, kerbs laid over a lawn: no grass through them
    this.capacity = Math.ceil(Math.PI * RADIUS * RADIUS * DENSITY * 0.55 * scale)
    this.meshes = clumps.map((c) => {
      const mesh = new THREE.InstancedMesh(c.geo, c.mat, Math.ceil(this.capacity / clumps.length) + 8)
      mesh.count = 0
      mesh.frustumCulled = false
      mesh.receiveShadow = true
      mesh.castShadow = false
      this.group.add(mesh)
      return mesh
    })
  }

  /** Mark the cells a lawn covers (its triangles, seen from above) — or, `block`, clear the ones a flat surface lies
   *  on at or above the lawn. */
  private paint(mesh: THREE.Mesh, block: boolean): void {
    mesh.updateMatrixWorld(true)
    const pos = mesh.geometry.getAttribute('position')
    const idx = mesh.geometry.getIndex()
    const a = new THREE.Vector3()
    const b = new THREE.Vector3()
    const c = new THREE.Vector3()
    const tri = (i0: number, i1: number, i2: number) => {
      a.fromBufferAttribute(pos, i0).applyMatrix4(mesh.matrixWorld)
      b.fromBufferAttribute(pos, i1).applyMatrix4(mesh.matrixWorld)
      c.fromBufferAttribute(pos, i2).applyMatrix4(mesh.matrixWorld)
      if (block) {
        const n = new THREE.Vector3().subVectors(b, a).cross(new THREE.Vector3().subVectors(c, a)).normalize()
        if (Math.abs(n.y) < 0.7) return // walls: nothing to do with what grows under them
      }
      const x0 = Math.floor((Math.min(a.x, b.x, c.x) - this.origin.x) / CELL)
      const x1 = Math.ceil((Math.max(a.x, b.x, c.x) - this.origin.x) / CELL)
      const z0 = Math.floor((Math.min(a.z, b.z, c.z) - this.origin.y) / CELL)
      const z1 = Math.ceil((Math.max(a.z, b.z, c.z) - this.origin.y) / CELL)
      for (let z = Math.max(0, z0); z <= Math.min(this.h - 1, z1); z++) {
        for (let x = Math.max(0, x0); x <= Math.min(this.w - 1, x1); x++) {
          const px = this.origin.x + (x + 0.5) * CELL
          const pz = this.origin.y + (z + 0.5) * CELL
          if (!inside(px, pz, a, b, c)) continue
          const cell = z * this.w + x
          const y = (a.y + b.y + c.y) / 3
          const lawn = this.grid[cell]!
          if (!block) this.grid[cell] = Number.isNaN(lawn) ? y : Math.max(lawn, y)
          else if (!Number.isNaN(lawn) && y > lawn + 0.004) this.grid[cell] = Number.NaN
        }
      }
    }
    const n = idx ? idx.count : pos.count
    for (let i = 0; i < n; i += 3) {
      if (idx) tri(idx.getX(i), idx.getX(i + 1), idx.getX(i + 2))
      else tri(i, i + 1, i + 2)
    }
  }

  private lawnAt(x: number, z: number): number | null {
    const gx = Math.floor((x - this.origin.x) / CELL)
    const gz = Math.floor((z - this.origin.y) / CELL)
    if (gx < 0 || gz < 0 || gx >= this.w || gz >= this.h) return null
    const v = this.grid[gz * this.w + gx]!
    return Number.isNaN(v) ? null : v
  }

  /** Grow the patch round where the camera looks (or clear it when the camera is high). */
  update(spot: THREE.Vector3, height: number): void {
    const show = height < GRASS_HEIGHT
    this.group.visible = show
    if (!show) {
      this.at.set(1e9, 1e9)
      return
    }
    if (this.at.distanceTo(new THREE.Vector2(spot.x, spot.z)) < STEP) return
    this.at.set(spot.x, spot.z)
    const counts = this.meshes.map(() => 0)
    const m = new THREE.Matrix4()
    const q = new THREE.Quaternion()
    const s = new THREE.Vector3()
    const p = new THREE.Vector3()
    const up = new THREE.Vector3(0, 1, 0)
    // a fixed pattern in world space: the same clumps come back in the same places when the camera returns
    const step = 1 / Math.sqrt(DENSITY)
    const gx0 = Math.floor((spot.x - RADIUS) / step)
    const gz0 = Math.floor((spot.z - RADIUS) / step)
    for (let gz = gz0; gz <= gz0 + (2 * RADIUS) / step; gz++) {
      for (let gx = gx0; gx <= gx0 + (2 * RADIUS) / step; gx++) {
        const r1 = hash(gx, gz)
        const r2 = hash(gz + 17, gx - 3)
        const x = (gx + r1) * step
        const z = (gz + r2) * step
        const d = Math.hypot(x - spot.x, z - spot.z)
        if (d > RADIUS) continue
        if (d > RADIUS * 0.45 && hash(gx * 3, gz * 7) > 1 - (d - RADIUS * 0.45) / (RADIUS * 0.55)) continue // thin out
        const y = this.lawnAt(x, z)
        if (y === null) continue
        const k = Math.floor(hash(gx + 5, gz + 11) * this.meshes.length)
        const mesh = this.meshes[k]!
        if (counts[k]! >= mesh.instanceMatrix.count) continue
        q.setFromAxisAngle(up, hash(gx - 9, gz + 4) * Math.PI * 2)
        const sc = 0.75 + hash(gx + 2, gz - 8) * 0.55
        s.set(sc, sc * (0.9 + hash(gx, gz + 1) * 0.5), sc)
        p.set(x, y + 0.01, z)
        m.compose(p, q, s)
        mesh.setMatrixAt(counts[k]!, m)
        counts[k]! += 1
      }
    }
    this.meshes.forEach((mesh, i) => {
      mesh.count = counts[i]!
      mesh.instanceMatrix.needsUpdate = true
    })
  }
}

function hash(x: number, y: number): number {
  const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453
  return s - Math.floor(s)
}

function inside(px: number, pz: number, a: THREE.Vector3, b: THREE.Vector3, c: THREE.Vector3): boolean {
  const d1 = (px - b.x) * (a.z - b.z) - (a.x - b.x) * (pz - b.z)
  const d2 = (px - c.x) * (b.z - c.z) - (b.x - c.x) * (pz - c.z)
  const d3 = (px - a.x) * (c.z - a.z) - (c.x - a.x) * (pz - a.z)
  const neg = d1 < 0 || d2 < 0 || d3 < 0
  const pos = d1 > 0 || d2 > 0 || d3 > 0
  return !(neg && pos)
}
