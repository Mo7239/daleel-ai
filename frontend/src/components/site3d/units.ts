// Every unit as its own part of the facade (a townhouse: the whole house), coloured by its status — what makes the
// model a sales tool: point at a balcony and it is that unit. One instanced mesh for all of them (one draw).
//
//   a unit     one box on the facade, or several (`parts`): an apartment's share of its floor can run along a face
//              and round a corner — every part lights, picks and opens as the same unit
//   look       a clear wash of the status's colour with a crisp outline (drawn in the shader, the same width in
//              pixels near and far), so each unit reads as one piece even beside the next; close up the wash steps
//              back a little and the outline stays
//   shown      the page decides which units are drawn (the filters); the rest are not there to point at either
//   hover      the unit under the pointer lights up stronger
//   selected   the chosen unit glows in bronze until another one is chosen
import * as THREE from 'three'

export type UnitStatus = 'available' | 'reserved' | 'sold'
export type UnitPart = { center: number[]; size: number[]; normal: number[] }
/** The main box (where the camera looks at the unit from) and, if the unit has more than one, all of its parts. */
export type UnitBox = UnitPart & { parts?: UnitPart[] }

const DEFAULT_COLOR: Record<UnitStatus, string> = { available: '#46d17f', reserved: '#f3ab35', sold: '#3a3d44' }
const MAX_PARTS = 12

/** A wash with an outline: `fill` the wash's opacity, `line` the outline's; close up the wash fades to `near` of it. */
function unitMaterial(fill: number, line: number, near: number, color?: THREE.ColorRepresentation): THREE.MeshBasicMaterial {
  const m = new THREE.MeshBasicMaterial({ color: color ?? 0xffffff, transparent: true, opacity: 1, depthWrite: false, toneMapped: false })
  m.onBeforeCompile = (sh) => {
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nvarying float vDepth;\nvarying vec2 vBox;')
      .replace('#include <project_vertex>', '#include <project_vertex>\nvDepth = -mvPosition.z;\nvBox = uv;')
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nvarying float vDepth;\nvarying vec2 vBox;').replace(
      '#include <opaque_fragment>',
      `float e = min(min(vBox.x, 1.0 - vBox.x), min(vBox.y, 1.0 - vBox.y));
      float w = fwidth(e) * 1.8;
      float edge = 1.0 - smoothstep(w * 0.45, w, e);
      float wash = ${fill.toFixed(3)} * mix(${near.toFixed(3)}, 1.0, smoothstep(4.0, 18.0, vDepth));
      diffuseColor.a = mix(wash, ${line.toFixed(3)}, edge);
      diffuseColor.rgb = mix(diffuseColor.rgb, min(diffuseColor.rgb * 1.3 + 0.08, vec3(1.0)), edge);
      #include <opaque_fragment>`,
    )
  }
  return m
}

export class Units {
  readonly group = new THREE.Group()
  private codes: string[]
  private boxes: UnitBox[]
  private partsOf: UnitPart[][] // per unit: the boxes drawn
  private owner: number[] // per instance: its unit
  private first: number[] // per unit: its first instance
  private mesh: THREE.InstancedMesh
  private status = new Map<string, UnitStatus>()
  private shown: (code: string) => boolean = () => true
  private hoverMesh: THREE.InstancedMesh
  private selectMesh: THREE.InstancedMesh
  private color: Record<UnitStatus, THREE.Color>

  /** `colors`: the statuses' colours (CSS), as the page's legend shows them. */
  constructor(units: Record<string, UnitBox>, colors?: Record<UnitStatus, string>) {
    const c = colors ?? DEFAULT_COLOR
    this.color = { available: new THREE.Color(c.available), reserved: new THREE.Color(c.reserved), sold: new THREE.Color(c.sold) }
    this.codes = Object.keys(units).sort()
    this.boxes = this.codes.map((code) => units[code]!)
    this.partsOf = this.boxes.map((b) => (b.parts?.length ? b.parts.slice(0, MAX_PARTS) : [b]))
    this.owner = []
    this.first = []
    this.partsOf.forEach((parts, i) => {
      this.first.push(this.owner.length)
      parts.forEach(() => this.owner.push(i))
    })
    const geo = new THREE.BoxGeometry(1, 1, 1)
    this.mesh = new THREE.InstancedMesh(geo, unitMaterial(0.5, 0.95, 0.6), this.owner.length)
    this.mesh.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(this.owner.length * 3), 3)
    this.mesh.renderOrder = 2
    this.hoverMesh = new THREE.InstancedMesh(geo, unitMaterial(0.72, 1, 0.8), MAX_PARTS)
    this.hoverMesh.renderOrder = 3
    this.hoverMesh.count = 0
    this.selectMesh = new THREE.InstancedMesh(geo, unitMaterial(0.55, 1, 0.75, 0xd4a26c), MAX_PARTS)
    this.selectMesh.renderOrder = 4
    this.selectMesh.count = 0
    this.selectMesh.onBeforeRender = () => {
      const t = performance.now() / 1000
      ;(this.selectMesh.material as THREE.MeshBasicMaterial).opacity = 0.8 + Math.sin(t * 3) * 0.2
    }
    this.group.add(this.mesh, this.hoverMesh, this.selectMesh)
    this.refresh()
  }

  private matrix(p: UnitPart, grow: number, out: THREE.Matrix4): THREE.Matrix4 {
    const s = new THREE.Vector3(...(p.size as [number, number, number])).multiplyScalar(grow)
    return out.compose(new THREE.Vector3(...(p.center as [number, number, number])), new THREE.Quaternion(), s)
  }

  /** Draw unit `i`'s parts into `mesh` (from instance 0), a little bigger by `grow`. */
  private fill(mesh: THREE.InstancedMesh, i: number, grow: number): void {
    const m = new THREE.Matrix4()
    const parts = this.partsOf[i]!
    parts.forEach((p, k) => mesh.setMatrixAt(k, this.matrix(p, grow, m)))
    mesh.count = parts.length
    mesh.instanceMatrix.needsUpdate = true
    mesh.computeBoundingSphere()
  }

  private refresh(): void {
    const m = new THREE.Matrix4()
    const hidden = new THREE.Matrix4().makeScale(0, 0, 0)
    this.owner.forEach((i, k) => {
      const code = this.codes[i]!
      const st = this.status.get(code)
      if (st && this.shown(code)) {
        this.mesh.setMatrixAt(k, this.matrix(this.partsOf[i]![k - this.first[i]!]!, 1, m))
        this.mesh.setColorAt(k, this.color[st])
      } else {
        this.mesh.setMatrixAt(k, hidden)
      }
    })
    this.mesh.instanceMatrix.needsUpdate = true
    if (this.mesh.instanceColor) this.mesh.instanceColor.needsUpdate = true
    this.mesh.computeBoundingSphere()
  }

  setStatuses(s: Record<string, UnitStatus>): void {
    this.status = new Map(Object.entries(s))
    this.refresh()
  }

  setShown(show: (code: string) => boolean): void {
    this.shown = show
    this.refresh()
  }

  /** The shown unit the ray meets first, with how far. */
  pick(ray: THREE.Raycaster): { code: string; distance: number } | null {
    const hit = ray.intersectObject(this.mesh, false)[0]
    if (!hit || hit.instanceId === undefined) return null
    const code = this.codes[this.owner[hit.instanceId]!]!
    return this.status.has(code) && this.shown(code) ? { code, distance: hit.distance } : null
  }

  hover(code: string | null): void {
    const i = code ? this.codes.indexOf(code) : -1
    if (i < 0) return void (this.hoverMesh.count = 0)
    ;(this.hoverMesh.material as THREE.MeshBasicMaterial).color.copy(this.color[this.status.get(code!) ?? 'available'])
    this.fill(this.hoverMesh, i, 1.02)
  }

  select(code: string | null): void {
    const i = code ? this.codes.indexOf(code) : -1
    if (i < 0) return void (this.selectMesh.count = 0)
    this.fill(this.selectMesh, i, 1.05)
  }

  boundsOf(match: (code: string) => boolean): THREE.Box3 | null {
    const box = new THREE.Box3()
    let any = false
    this.codes.forEach((c, i) => {
      if (!match(c)) return
      for (const b of this.partsOf[i]!) {
        const p = new THREE.Vector3(...(b.center as [number, number, number]))
        const s = new THREE.Vector3(...(b.size as [number, number, number])).multiplyScalar(0.5)
        box.expandByPoint(p.clone().sub(s)).expandByPoint(p.clone().add(s))
        any = true
      }
    })
    return any ? box : null
  }
}
