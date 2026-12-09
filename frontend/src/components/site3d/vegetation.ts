// Trees, bushes, palms, lamps and cars, drawn as instances (one draw per kind and material, however many stand):
//
//   trees      two versions each (near: the full crown of leaf cards; far: a lighter one), swapped by distance
//   foliage    leaves sway a little in the wind (the higher on the plant, the more)
//   cars       one scanned car model, instanced in the scene's paints (see the viewer)
import * as THREE from 'three'
import type { GLTF } from 'three/examples/jsm/loaders/GLTFLoader.js'

import type { Library } from './materials'

export type Instances = Record<string, number[][]> // kind → [x, y, z, yaw, scale, (paint, length)]

type Part = { geo: THREE.BufferGeometry; mat: THREE.Material }
type Kind = { near: Part[]; far?: Part[]; rows: number[][]; meshesNear: THREE.InstancedMesh[]; meshesFar: THREE.InstancedMesh[] }

const NEAR_M = 75 // closer than this: the full tree
const FOLIAGE: Record<string, string> = {
  island_tree_01_leaves: 'island_tree_01_leaves_1k.webp',
  island_tree_03_leaves: 'island_tree_03_leaves_1k.webp',
  jacaranda_tree_leaves: 'jacaranda_tree_leaves_1k.webp',
  island_tree_01_branches: 'island_tree_01_branches_1k.webp',
  island_tree_03_branches: 'island_tree_03_branches_1k.webp',
  jacaranda_tree_branches: 'jacaranda_tree_branches_1k.webp',
  searsia_lucida: 'searsia_lucida_leaves_1k.webp',
  searsia_lucida_leaves: 'searsia_lucida_leaves_1k.webp',
  searsia_lucida_twigs: 'searsia_lucida_leaves_1k.webp',
  grass_medium_01: 'grass_medium_01_leaves_1k.webp',
}
const BARK: Record<string, string> = {
  island_tree_01: 'island_tree_01_bark_1k.jpg',
  island_tree_03: 'island_tree_03_bark_1k.jpg',
  jacaranda_tree_trunk: 'jacaranda_tree_bark_1k.jpg',
}

export const wind = { value: 0 }

/** Leaves and blades move: a small sway, more at the top of the plant, out of step from plant to plant. */
export function swaying(m: THREE.Material, strength: number): THREE.Material {
  m.onBeforeCompile = (sh) => {
    sh.uniforms.uWind = wind
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nuniform float uWind;').replace(
      '#include <begin_vertex>',
      `#include <begin_vertex>
#ifdef USE_INSTANCING
  vec3 seat = instanceMatrix[3].xyz;
#else
  vec3 seat = vec3(0.0);
#endif
  float sway = sin(uWind * 1.7 + seat.x * 0.35 + seat.z * 0.21 + position.y * 0.6) * 0.5
             + sin(uWind * 3.1 + seat.z * 0.5 + position.x * 1.3) * 0.25;
  transformed.xz += vec2(sway, sway * 0.6) * ${strength.toFixed(3)} * max(position.y, 0.0);`,
    )
  }
  m.customProgramCacheKey = () => `sway${strength}`
  return m
}

function materialFor(lib: Library, src: THREE.Material): THREE.Material {
  const name = src.name
  if (FOLIAGE[name]) {
    const strength = name.startsWith('grass') ? 0.12 : name.startsWith('searsia') ? 0.02 : 0.012
    const tint: [number, number, number] = name.startsWith('grass') ? [1.25, 1.45, 0.95] : [0.92, 1, 0.9]
    return swaying(lib.foliage(FOLIAGE[name], tint).clone(), strength)
  }
  if (BARK[name]) return lib.bark(BARK[name])
  return lib.get(name)
}

/** A copy of the geometry with every attribute as plain floats. The site's models are compressed (meshopt): their
 * positions are stored as small integers, scaled back by the node's transform. Moving such a geometry into place
 * (applyMatrix4) would write metres into those integers and squash the whole plant into a 2 m cube — so the numbers
 * are unpacked first. */
function floats(src: THREE.BufferGeometry): THREE.BufferGeometry {
  const geo = new THREE.BufferGeometry()
  if (src.index) geo.setIndex(Array.from(src.index.array))
  for (const [name, a] of Object.entries(src.attributes)) {
    const out = new Float32Array(a.count * a.itemSize)
    for (let i = 0; i < a.count; i++) for (let c = 0; c < a.itemSize; c++) out[i * a.itemSize + c] = a.getComponent(i, c)
    geo.setAttribute(name, new THREE.BufferAttribute(out, a.itemSize))
  }
  for (const g of src.groups) geo.addGroup(g.start, g.count, g.materialIndex)
  return geo
}

export function partsOf(gltf: GLTF, lib: Library): Part[] {
  const parts: Part[] = []
  gltf.scene.updateMatrixWorld(true)
  gltf.scene.traverse((o) => {
    const mesh = o as THREE.Mesh
    if (!mesh.isMesh) return
    const geo = floats(mesh.geometry)
    geo.applyMatrix4(mesh.matrixWorld)
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
    parts.push({ geo, mat: materialFor(lib, mats[0]!) })
  })
  return parts
}

const tmp = new THREE.Object3D()
function matrixOf(row: number[]): THREE.Matrix4 {
  tmp.position.set(row[0]!, row[1]!, row[2]!)
  tmp.rotation.set(0, row[3]!, 0)
  tmp.scale.setScalar(row[4]!)
  tmp.updateMatrix()
  return tmp.matrix.clone()
}

export class Vegetation {
  readonly group = new THREE.Group()
  private kinds = new Map<string, Kind>()
  private matrices = new Map<string, THREE.Matrix4[]>()

  add(kind: string, rows: number[][], near: Part[], far?: Part[]): void {
    const make = (parts: Part[], count: number) =>
      parts.map((p) => {
        const m = new THREE.InstancedMesh(p.geo, p.mat, count)
        m.castShadow = true
        m.receiveShadow = true
        m.count = 0
        m.frustumCulled = false
        this.group.add(m)
        return m
      })
    const k: Kind = { near, far, rows, meshesNear: make(near, rows.length), meshesFar: far ? make(far, rows.length) : [] }
    this.kinds.set(kind, k)
    this.matrices.set(kind, rows.map(matrixOf))
    if (!far) this.fill(k.meshesNear, this.matrices.get(kind)!)
  }

  private fill(meshes: THREE.InstancedMesh[], ms: THREE.Matrix4[]): void {
    for (const mesh of meshes) {
      ms.forEach((m, i) => mesh.setMatrixAt(i, m))
      mesh.count = ms.length
      mesh.instanceMatrix.needsUpdate = true
      mesh.computeBoundingSphere()
    }
  }

  /** Near trees full, far ones light (call a few times a second). */
  update(eye: THREE.Vector3, allFar = false): void {
    for (const [name, k] of this.kinds) {
      if (!k.far) continue
      const ms = this.matrices.get(name)!
      const near: THREE.Matrix4[] = []
      const far: THREE.Matrix4[] = []
      k.rows.forEach((r, i) => {
        const d = Math.hypot(r[0]! - eye.x, r[1]! - eye.y, r[2]! - eye.z)
        ;(d < NEAR_M && !allFar ? near : far).push(ms[i]!)
      })
      this.fill(k.meshesNear, near)
      this.fill(k.meshesFar, far)
    }
  }
}
