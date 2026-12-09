// The compound as a real-time 3D model in the browser (batch M2, on the site since M3): move anywhere — round it, over it, down between
// the buildings to the street — smoothly, and every unit is a part of its own facade you can point at and open.
//
//   look        the scanned surfaces of the Cycles scene tiled at their real size, the same sky lighting everything
//               (image-based light) with the sun's shadows, contact shadows (ambient occlusion), film-like tone
//               mapping and edge smoothing
//   moving      drag to turn, right-drag (two fingers) to slide, wheel / pinch to go in — onto the very surface under
//               the pointer, as close as a blade of grass; a double-click glides to the spot. Every move eases in and
//               out; the camera never goes under the ground. flyToBuilding frames a building 3/4 from outside;
//               flyToUnit faces a unit's balcony. Arrows (on screen or W A S D, Q E) slide the camera in four
//               directions and up / down.
//   detail      trees near the camera in full, far ones lighter; real grass clumps grow round where the camera looks
//               when it is low; textures 2K on strong devices
//   speed       the picture's resolution follows the frame rate: below ~45 fps it steps down, then the extras
//               (contact shadows, grass) — so it keeps moving smoothly on a phone too
//   units       each unit a box on its facade, coloured by its status; hover lights one, a click says which
//   files       everything under `base` (the project's live-model folder): data.json, the .glb models — their meshes
//               compressed with meshopt, decoded here with no extra files — the sky and the textures
//   failing     no WebGL 2, a file that won't load, or the graphics card dropping the page (context lost): the page
//               is told (the promise rejects / onLost) and shows the frames of the old turn instead
import CameraControls from 'camera-controls'
import { N8AOPostPass } from 'n8ao'
import { EffectComposer, EffectPass, RenderPass, SMAAEffect, ToneMappingEffect, ToneMappingMode } from 'postprocessing'
import * as THREE from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js'

import { Grass } from './grass'
import { Library, type Quality } from './materials'
import { Units, type UnitBox, type UnitStatus } from './units'
import { partsOf, Vegetation, wind, type Instances } from './vegetation'

CameraControls.install({ THREE })

export type SiteData = {
  version: number
  instances: Instances
  units: Record<string, UnitBox>
  buildings: Record<string, { phase: string; floors: number; box: [number[], number[]] }>
  sun: { direction: number[] }
  centre: number[]
}

export type Move = 'forward' | 'back' | 'left' | 'right' | 'up' | 'down'

export type ViewerEvents = {
  onUnitHover?: (code: string | null, at: { x: number; y: number } | null) => void
  onUnitClick?: (code: string) => void
  onBuildingClick?: (code: string) => void
  onProgress?: (fraction: number) => void
  onReady?: () => void
  onLost?: () => void // the graphics card dropped the page: the page shows something else
}

export type ViewerOptions = ViewerEvents & {
  base: string // where the model's files are served, ending with "/"
  quality?: 'auto' | Quality
  ao?: boolean
  tone?: 'aces' | 'agx'
  signal?: AbortSignal // the page left while loading: stop, free the GPU, reject with an AbortError
  colors?: Record<UnitStatus, string> // the statuses' colours (CSS), as the page's legend shows them
}

const BLOCKS_GRASS = new Set(['travertine deck', 'pebble paths (scan)', 'pavers (scan)', 'curb concrete (scan)', 'hedge', 'asphalt (scan)', 'road paint', 'pool water', 'pool tiles', 'running track', 'play surface'])
const SUN_ELEVATION = 38 // degrees: a clear afternoon (the stills are golden hour; a live model reads better brighter)

const aborted = () => new DOMException('the page left', 'AbortError')

/** The viewer in `container`. Rejects (and leaves nothing behind: no canvas, no GPU memory) if anything fails while
 * loading, or with an AbortError when `signal` aborts first. */
export async function createSiteViewer(container: HTMLElement, opts: ViewerOptions) {
  if (opts.signal?.aborted) throw aborted()
  const phone = matchMedia('(pointer: coarse)').matches || Math.min(screen.width, screen.height) < 700
  const quality: Quality = opts.quality && opts.quality !== 'auto' ? opts.quality : phone ? 'low' : 'high'
  const renderer = new THREE.WebGLRenderer({ powerPreference: 'high-performance', antialias: false, stencil: false, depth: true })
  try {
    return await build(container, opts, renderer, quality)
  } catch (e) {
    renderer.dispose()
    renderer.domElement.remove()
    throw opts.signal?.aborted ? aborted() : e
  }
}

async function build(container: HTMLElement, opts: ViewerOptions, renderer: THREE.WebGLRenderer, quality: Quality) {
  renderer.setPixelRatio(Math.min(devicePixelRatio, quality === 'high' ? 2 : 1.5))
  renderer.setSize(container.clientWidth, container.clientHeight)
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = THREE.PCFShadowMap // soft by default since r180
  renderer.outputColorSpace = THREE.SRGBColorSpace
  renderer.toneMapping = THREE.NoToneMapping // the composer tone-maps
  container.appendChild(renderer.domElement)
  renderer.domElement.style.touchAction = 'none'
  renderer.domElement.style.display = 'block'
  const alive = () => {
    if (opts.signal?.aborted) throw aborted()
  }

  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(42, container.clientWidth / container.clientHeight, 0.3, 6000)
  const lib = new Library(opts.base, quality, Math.min(renderer.capabilities.getMaxAnisotropy(), 8))
  let loaded = 0
  const steps = 8
  const tick = () => opts.onProgress?.(++loaded / steps)

  // ---------------------------------------------------------------- loaders
  const gltf = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder)
  const load = async (file: string) => {
    const model = await gltf.loadAsync(`${opts.base}${file}`)
    alive()
    return model
  }
  const res = await fetch(`${opts.base}data.json`, { signal: opts.signal })
  if (!res.ok) throw new Error(`data.json: ${res.status}`)
  const data = (await res.json()) as SiteData
  alive()
  tick()

  // ---------------------------------------------------------------- sky, light
  // the sky: seen behind everything, and the light every surface takes from it (the sun is its own light)
  const sky = await new THREE.TextureLoader().loadAsync(`${opts.base}sky_2k.jpg`)
  alive()
  sky.mapping = THREE.EquirectangularReflectionMapping
  sky.colorSpace = THREE.SRGBColorSpace
  const pmrem = new THREE.PMREMGenerator(renderer)
  scene.environment = pmrem.fromEquirectangular(sky).texture
  scene.environmentIntensity = 1.15
  scene.background = sky
  scene.backgroundIntensity = 1.35
  scene.fog = new THREE.Fog(0xcfd8de, 900, 3200)
  tick()

  const centre = new THREE.Vector3(...(data.centre as [number, number, number]))
  const sunDir = new THREE.Vector3(...(data.sun.direction as [number, number, number])).normalize()
  // from the south-south-west: the faces the usual views look at (south and west) are in the sun
  const az = Math.atan2(0.86, -0.5)
  const el = THREE.MathUtils.degToRad(SUN_ELEVATION)
  sunDir.set(Math.cos(el) * Math.cos(az), Math.sin(el), Math.cos(el) * Math.sin(az))
  const sun = new THREE.DirectionalLight(0xfff1de, 4.2)
  sun.position.copy(centre).addScaledVector(sunDir, 400)
  sun.target.position.copy(centre)
  sun.castShadow = true
  sun.shadow.mapSize.setScalar(quality === 'high' ? 4096 : 2048)
  const sc = sun.shadow.camera
  sc.left = -190
  sc.right = 190
  sc.top = 190
  sc.bottom = -190
  sc.near = 50
  sc.far = 900
  sc.updateProjectionMatrix()
  sun.shadow.bias = -0.0004
  sun.shadow.normalBias = 0.6
  scene.add(sun, sun.target)
  scene.add(new THREE.HemisphereLight(0xdfe9f3, 0x7a6a55, 0.25))

  // ---------------------------------------------------------------- the scene's geometry
  const pickable: THREE.Object3D[] = []
  const solid: THREE.Mesh[] = [] // what a zoom or a double-click can land on: buildings and the ground
  const lawns: THREE.Mesh[] = []
  const flats: THREE.Mesh[] = []
  const dress = (root: THREE.Object3D, building: boolean) => {
    root.traverse((o) => {
      const mesh = o as THREE.Mesh
      if (!mesh.isMesh) return
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
      const name = mats[0]!.name
      mesh.material = lib.get(name)
      mesh.castShadow = name !== 'lawn' && name !== 'road paint' && !name.includes('ground') && name !== 'asphalt (scan)'
      mesh.receiveShadow = true
      if (name === 'lawn') lawns.push(mesh)
      else if (!building && BLOCKS_GRASS.has(name)) flats.push(mesh)
      if (building) {
        // the building's letter from its own name or a parent's ("building_A", its parts "building_A_3"; "townhouses_T")
        let code: string | null = null
        for (let p: THREE.Object3D | null = mesh; p && !code; p = p.parent) {
          const hit = /^building_([A-Z])(?:_|$)/.exec(p.name)
          code = hit ? hit[1]! : p.name.startsWith('townhouses_T') ? 'T' : null
        }
        mesh.userData.building = code
        pickable.push(mesh)
      }
      solid.push(mesh)
    })
  }
  const [site, buildings] = await Promise.all([load('site.glb'), load('buildings.glb')])
  dress(site.scene, false)
  dress(buildings.scene, true)
  scene.add(site.scene, buildings.scene)
  tick()

  // ---------------------------------------------------------------- plants, lamps, cars
  const veg = new Vegetation()
  scene.add(veg.group)
  const kinds: [string, string, string?][] = [
    ['tree0', 'veg/tree0_near.glb', 'veg/tree0_far.glb'],
    ['tree1', 'veg/tree1_near.glb', 'veg/tree1_far.glb'],
    ['tree2', 'veg/tree2_near.glb', 'veg/tree2_far.glb'],
    ['bush0', 'veg/bush0.glb'],
    ['bush1', 'veg/bush1.glb'],
    ['bush2', 'veg/bush2.glb'],
    ['ptree0', 'veg/ptree0.glb'],
    ['ptree1', 'veg/ptree1.glb'],
    ['ptree2', 'veg/ptree2.glb'],
    ['palm', 'veg/palm.glb'],
    ['lamp post', 'veg/lamp_post.glb'],
    ['Sphere', 'veg/Sphere.glb'],
  ]
  await Promise.all(
    kinds.map(async ([kind, near, far]) => {
      const rows = data.instances[kind]
      if (!rows?.length) return
      if (far && quality === 'low') return veg.add(kind, rows, partsOf(await load(far), lib)) // phones: the light version only
      const [n, f] = await Promise.all([load(near), far ? load(far) : Promise.resolve(null)])
      veg.add(kind, rows, partsOf(n, lib), f ? partsOf(f, lib) : undefined)
    }),
  )
  tick()
  // the parked cars: one scanned model in the scene's six paints
  const carGltf = await load('veg/car.glb')
  const carGeo = partsOf(carGltf, lib)[0]!.geo
  const byPaint = new Map<number, number[][]>()
  for (const r of data.instances.car ?? []) byPaint.set(r[5]!, [...(byPaint.get(r[5]!) ?? []), r])
  byPaint.forEach((rows, paint) => veg.add(`car${paint}`, rows.map((r) => [r[0]!, r[1]!, r[2]!, r[3]!, 1]), [{ geo: carGeo, mat: lib.car(paint) }]))
  tick()

  // ---------------------------------------------------------------- grass close up
  const grassGltf = await load('veg/grass.glb')
  const clumps = partsOf(grassGltf, lib)
  const grass = new Grass(lawns, flats, clumps, quality === 'high' ? 1 : 0.45)
  scene.add(grass.group)
  tick()

  // ---------------------------------------------------------------- units
  const units = new Units(data.units, opts.colors)
  scene.add(units.group)
  tick()

  // ---------------------------------------------------------------- camera
  const ray = new THREE.Raycaster()
  const ndc = new THREE.Vector2()
  const controls = new CameraControls(camera, renderer.domElement)
  controls.smoothTime = 0.32
  controls.draggingSmoothTime = 0.14
  controls.dollyToCursor = false // zooming goes to the surface under the pointer instead (see onWheel)
  controls.infinityDolly = false
  controls.minDistance = 2.5
  controls.maxDistance = 760
  controls.maxPolarAngle = THREE.MathUtils.degToRad(88)
  controls.azimuthRotateSpeed = 0.55
  controls.polarRotateSpeed = 0.55
  controls.dollySpeed = 0.6
  controls.truckSpeed = 1.6
  controls.mouseButtons.right = CameraControls.ACTION.TRUCK
  controls.touches.two = CameraControls.ACTION.TOUCH_DOLLY_TRUCK
  controls.setBoundary(new THREE.Box3(new THREE.Vector3(-260, -1, -460), new THREE.Vector3(520, 120, 200)))
  const home = () => controls.setLookAt(centre.x - 230, 175, centre.z + 250, centre.x - 10, 0, centre.z - 10, true)
  controls.setLookAt(centre.x - 520, 420, centre.z + 560, centre.x, 0, centre.z, false)
  void home()

  /** Where to look at a unit from: out from its facade, as low as the way is clear — a unit facing the next building
   * across a courtyard is seen from higher up, over it, never from inside it. */
  const clear = new THREE.Raycaster()
  const clearEye = (c: THREE.Vector3, normal: THREE.Vector3, dist: number, elevations: number[]) => {
    const out = normal.clone().setY(0)
    if (out.lengthSq() < 1e-6) out.set(0, 0, 1)
    out.normalize()
    for (const deg of elevations) {
      const el = THREE.MathUtils.degToRad(deg)
      const dir = out.clone().multiplyScalar(Math.cos(el)).setY(Math.sin(el))
      clear.set(c.clone().addScaledVector(dir, 1.5), dir)
      clear.far = dist
      if (!clear.intersectObjects(solid, false).length) return c.clone().addScaledVector(dir, dist)
    }
    return c.clone().add(new THREE.Vector3(out.x * 4, dist, out.z * 4)) // nothing clear: from above
  }

  /** The best view of a building: from outside the compound, a little above, 3/4 on, all of it in the picture. */
  const frameBox = (box: THREE.Box3) => {
    const c = box.getCenter(new THREE.Vector3())
    const size = box.getSize(new THREE.Vector3())
    const out = new THREE.Vector3(c.x - centre.x, 0, c.z - centre.z)
    if (out.lengthSq() < 1) out.set(-1, 0, 1)
    out.normalize()
    // 3/4: turn the outward direction 35° so two faces show; prefer the side the camera is already on
    const cam = new THREE.Vector3(camera.position.x - c.x, 0, camera.position.z - c.z).normalize()
    const side = Math.sign(out.x * cam.z - out.z * cam.x) || 1
    const dir = out.applyAxisAngle(new THREE.Vector3(0, 1, 0), side * THREE.MathUtils.degToRad(35))
    const radius = Math.max(size.x, size.z) * 0.55 + size.y * 0.4
    const dist = (radius / Math.sin(THREE.MathUtils.degToRad(camera.fov / 2))) * 0.8
    const el = THREE.MathUtils.degToRad(28)
    const eye = c.clone().addScaledVector(dir, Math.cos(el) * dist)
    eye.y = size.y * 0.5 + Math.sin(el) * dist
    void controls.setLookAt(eye.x, eye.y, eye.z, c.x, size.y * 0.42, c.z, true)
  }

  // zoom towards what is under the pointer: the turning point moves onto that surface first, then the camera goes in
  const surfaceAt = (clientX: number, clientY: number): THREE.Vector3 | null => {
    const r = renderer.domElement.getBoundingClientRect()
    ndc.set(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1)
    ray.setFromCamera(ndc, camera)
    return ray.intersectObjects(solid, false)[0]?.point ?? null
  }
  let lastAim = 0
  const onWheel = (ev: WheelEvent) => {
    if (ev.deltaY >= 0 || performance.now() - lastAim < 180) return // going in: aim (not on every notch)
    lastAim = performance.now()
    const p = surfaceAt(ev.clientX, ev.clientY)
    if (p) controls.setOrbitPoint(p.x, p.y, p.z)
  }
  const onTwoFingers = (ev: TouchEvent) => {
    if (ev.touches.length !== 2) return
    const p = surfaceAt((ev.touches[0]!.clientX + ev.touches[1]!.clientX) / 2, (ev.touches[0]!.clientY + ev.touches[1]!.clientY) / 2)
    if (p) controls.setOrbitPoint(p.x, p.y, p.z)
  }
  const onDouble = (ev: MouseEvent) => {
    const p = surfaceAt(ev.clientX, ev.clientY)
    if (!p) return
    const dir = new THREE.Vector3().subVectors(camera.position, p).normalize()
    const d = Math.min(camera.position.distanceTo(p) * 0.4, 60)
    const eye = p.clone().addScaledVector(dir, Math.max(d, 8))
    void controls.setLookAt(eye.x, Math.max(eye.y, 2), eye.z, p.x, p.y, p.z, true)
  }
  renderer.domElement.addEventListener('wheel', onWheel, { capture: true, passive: true })
  renderer.domElement.addEventListener('touchstart', onTwoFingers, { capture: true, passive: true })
  renderer.domElement.addEventListener('dblclick', onDouble)

  // ---------------------------------------------------------------- post
  const composer = new EffectComposer(renderer, { frameBufferType: THREE.HalfFloatType, multisampling: quality === 'high' ? 4 : 0 })
  composer.addPass(new RenderPass(scene, camera))
  const ao = new N8AOPostPass(scene, camera, container.clientWidth, container.clientHeight)
  ao.configuration.aoRadius = 2.6
  ao.configuration.distanceFalloff = 1
  ao.configuration.intensity = 1.5
  ao.configuration.halfRes = quality !== 'high'
  ao.setQualityMode(quality === 'high' ? 'Medium' : 'Performance')
  ao.enabled = opts.ao !== false
  composer.addPass(ao)
  const tone = new ToneMappingEffect({ mode: opts.tone === 'agx' ? ToneMappingMode.AGX : ToneMappingMode.ACES_FILMIC })
  composer.addPass(new EffectPass(camera, new SMAAEffect(), tone))

  // ---------------------------------------------------------------- pointing
  let hovered: string | null = null
  let downAt: [number, number] | null = null
  const pick = (ev: PointerEvent) => {
    const r = renderer.domElement.getBoundingClientRect()
    ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1)
    ray.setFromCamera(ndc, camera)
    const unit = units.pick(ray)
    const wall = ray.intersectObjects(pickable, false)[0]
    // a unit counts only if no building stands in front of it
    if (unit && (!wall || unit.distance <= wall.distance + 1.2)) return { unit: unit.code, building: null as string | null, x: ev.clientX - r.left, y: ev.clientY - r.top }
    return { unit: null, building: (wall?.object.userData.building as string | undefined) ?? null, x: ev.clientX - r.left, y: ev.clientY - r.top }
  }
  const onMove = (ev: PointerEvent) => {
    if (ev.buttons) return
    const hit = pick(ev)
    if (hit.unit !== hovered) {
      hovered = hit.unit
      units.hover(hovered)
      renderer.domElement.style.cursor = hovered || hit.building ? 'pointer' : 'grab'
    }
    opts.onUnitHover?.(hovered, hovered ? { x: hit.x, y: hit.y } : null)
  }
  const onDown = (ev: PointerEvent) => (downAt = [ev.clientX, ev.clientY])
  const onUp = (ev: PointerEvent) => {
    if (!downAt || Math.hypot(ev.clientX - downAt[0], ev.clientY - downAt[1]) > 6) return
    const hit = pick(ev)
    if (hit.unit) opts.onUnitClick?.(hit.unit)
    else if (hit.building) opts.onBuildingClick?.(hit.building)
  }
  renderer.domElement.addEventListener('pointermove', onMove)
  renderer.domElement.addEventListener('pointerdown', onDown)
  renderer.domElement.addEventListener('pointerup', onUp)

  // ---------------------------------------------------------------- the loop, with the frame rate watched
  const timer = new THREE.Timer()
  timer.connect(document) // a hidden tab doesn't count as time passing
  const spot = new THREE.Vector3()
  let frames = 0
  let since = 0
  let level = 0 // 0 best … 3 lightest
  let lastVeg = 0
  let running = true
  const ratio = renderer.getPixelRatio()
  // the page's panel covering part of the picture (its side card on the right, its sheet at the bottom on a phone):
  // the picture's centre slides into the part left free — the view is shifted, never squeezed — and glides there
  const inset = { right: 0, bottom: 0 }
  const insetGoal = { right: 0, bottom: 0 }
  const applyInset = () => {
    const w = container.clientWidth
    const h = container.clientHeight
    if (inset.right < 0.5 && inset.bottom < 0.5) camera.clearViewOffset()
    else camera.setViewOffset(w, h, inset.right / 2, inset.bottom / 2, w, h)
  }
  const glideInset = (dt: number) => {
    const dr = insetGoal.right - inset.right
    const db = insetGoal.bottom - inset.bottom
    if (Math.abs(dr) < 0.5 && Math.abs(db) < 0.5) return
    const k = Math.min(1, dt * 5)
    inset.right = Math.abs(dr) < 0.5 ? insetGoal.right : inset.right + dr * k
    inset.bottom = Math.abs(db) < 0.5 ? insetGoal.bottom : inset.bottom + db * k
    applyInset()
  }
  const resize = () => {
    const w = container.clientWidth
    const h = container.clientHeight
    renderer.setSize(w, h)
    composer.setSize(w, h)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    applyInset()
  }
  const ro = new ResizeObserver(resize)
  ro.observe(container)

  const lighter = () => {
    level += 1
    if (level === 1) renderer.setPixelRatio(Math.max(1, ratio * 0.75))
    if (level === 2) {
      ao.configuration.halfRes = true
      renderer.setPixelRatio(1)
    }
    if (level === 3) {
      ao.enabled = false
      grass.group.visible = false
    }
    resize()
  }

  // ---------------------------------------------------------------- moving in four directions (+ up / down)
  // the arrows on screen, or the keyboard (W A S D / arrows, Q E or PageDown PageUp): the camera and the point it
  // turns round slide together, along the ground as seen from here; faster the farther out the camera is
  const held = new Set<Move>()
  const KEYS: Record<string, Move> = { KeyW: 'forward', ArrowUp: 'forward', KeyS: 'back', ArrowDown: 'back', KeyA: 'left', ArrowLeft: 'left', KeyD: 'right', ArrowRight: 'right', KeyE: 'up', PageUp: 'up', KeyQ: 'down', PageDown: 'down' }
  const typing = (t: EventTarget | null) => t instanceof HTMLElement && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))
  const onKey = (ev: KeyboardEvent) => {
    const m = KEYS[ev.code]
    if (!m || typing(ev.target)) return
    if (ev.type === 'keydown') held.add(m)
    else held.delete(m)
    ev.preventDefault()
  }
  const onBlur = () => held.clear()
  window.addEventListener('keydown', onKey)
  window.addEventListener('keyup', onKey)
  window.addEventListener('blur', onBlur)
  const onLost = (ev: Event) => {
    ev.preventDefault()
    running = false
    opts.onLost?.()
  }
  renderer.domElement.addEventListener('webglcontextlost', onLost)
  const pos = new THREE.Vector3()
  const aim = new THREE.Vector3()
  const slide = (dt: number) => {
    if (!held.size) return
    controls.getPosition(pos)
    controls.getTarget(aim)
    const dist = pos.distanceTo(aim)
    const speed = THREE.MathUtils.clamp(dist * 0.9, 6, 160) * dt // metres this frame
    const fwd = new THREE.Vector3(aim.x - pos.x, 0, aim.z - pos.z)
    if (fwd.lengthSq() < 1e-6) camera.getWorldDirection(fwd).setY(0)
    fwd.normalize()
    const right = new THREE.Vector3(-fwd.z, 0, fwd.x)
    const d = new THREE.Vector3()
    if (held.has('forward')) d.add(fwd)
    if (held.has('back')) d.sub(fwd)
    if (held.has('right')) d.add(right)
    if (held.has('left')) d.sub(right)
    d.setLength(d.lengthSq() ? speed : 0)
    if (held.has('up')) d.y += speed * 0.7
    if (held.has('down')) d.y -= speed * 0.7
    if (pos.y + d.y < 1.6) d.y = 1.6 - pos.y
    void controls.setLookAt(pos.x + d.x, pos.y + d.y, pos.z + d.z, aim.x + d.x, Math.max(0, aim.y + d.y), aim.z + d.z, false)
  }

  let paused = false
  const loop = () => {
    if (!running) return
    requestAnimationFrame(loop)
    if (paused) return
    timer.update()
    const dt = Math.min(timer.getDelta(), 0.1) // after a stall: one step, not a jump
    wind.value += dt
    lib.tick(dt)
    slide(dt)
    glideInset(dt)
    controls.update(dt)
    // keep the eye above the ground
    if (camera.position.y < 1.4) camera.position.y = 1.4
    const now = timer.getElapsed()
    if (now - lastVeg > 0.25) {
      lastVeg = now
      veg.update(camera.position, quality === 'low')
      controls.getTarget(spot)
      if (level < 3) grass.update(spot, camera.position.distanceTo(spot) < 60 ? camera.position.y : 999)
    }
    composer.render(dt)
    frames += 1
    since += dt
    if (since > 2.5) {
      const fps = frames / since
      if (fps < 42 && level < 3 && now > 6) lighter()
      frames = 0
      since = 0
    }
  }
  loop()
  opts.onReady?.()

  // ---------------------------------------------------------------- what the page can ask
  return {
    flyToBuilding(code: string) {
      const b = data.buildings[code]
      let box: THREE.Box3 | null = null
      if (b) {
        const [p, q] = b.box as [number[], number[]]
        box = new THREE.Box3(new THREE.Vector3(Math.min(p[0]!, q[0]!), 0, Math.min(p[2]!, q[2]!)), new THREE.Vector3(Math.max(p[0]!, q[0]!), Math.max(p[1]!, q[1]!), Math.max(p[2]!, q[2]!)))
      } else if (code === 'T') {
        box = units.boundsOf((c) => c.startsWith('T-'))
      }
      if (box) frameBox(box)
    },
    flyToUnit(code: string) {
      const u = data.units[code]
      if (!u) return
      const c = new THREE.Vector3(...(u.center as [number, number, number]))
      const n = new THREE.Vector3(...(u.normal as [number, number, number]))
      const house = code.startsWith('T-')
      const eye = clearEye(c, n, house ? 38 : 27, house ? [25, 45, 65, 82] : [12, 28, 45, 62, 80])
      void controls.setLookAt(eye.x, Math.max(eye.y, 2), eye.z, c.x, c.y, c.z, true)
      units.select(code)
    },
    home: () => void home(),
    /** What the page's panel covers, in pixels from the right and from the bottom (0, 0: nothing). */
    setInset(right: number, bottom: number) {
      insetGoal.right = Math.max(0, right)
      insetGoal.bottom = Math.max(0, bottom)
    },
    /** The on-screen arrows: a move held while `on`. */
    hold: (m: Move, on: boolean) => (on ? held.add(m) : held.delete(m)),
    /** The + / − buttons: closer (factor > 1) or farther, towards the point it turns round. */
    zoomBy(factor: number) {
      void controls.dolly(controls.distance * (1 - 1 / factor), true)
    },
    /** Stop drawing (the page hidden behind something); the camera stays where it is. */
    pause: (on: boolean) => (paused = on),
    setStatuses: (s: Record<string, UnitStatus>) => units.setStatuses(s),
    setShown: (show: (code: string) => boolean) => units.setShown(show),
    select: (code: string | null) => units.select(code),
    dispose() {
      running = false
      ro.disconnect()
      renderer.domElement.removeEventListener('pointermove', onMove)
      renderer.domElement.removeEventListener('pointerdown', onDown)
      renderer.domElement.removeEventListener('pointerup', onUp)
      renderer.domElement.removeEventListener('wheel', onWheel, { capture: true })
      renderer.domElement.removeEventListener('touchstart', onTwoFingers, { capture: true })
      renderer.domElement.removeEventListener('dblclick', onDouble)
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('keyup', onKey)
      window.removeEventListener('blur', onBlur)
      renderer.domElement.removeEventListener('webglcontextlost', onLost)
      controls.dispose()
      timer.dispose()
      composer.dispose()
      scene.traverse((o) => (o as THREE.Mesh).geometry?.dispose())
      lib.dispose()
      pmrem.dispose()
      renderer.dispose()
      renderer.domElement.remove()
    },
  }
}

export type SiteViewer = Awaited<ReturnType<typeof createSiteViewer>>
