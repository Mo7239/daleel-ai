// The real-time model's materials, by the name each surface has in the Blender scene. Scanned surfaces tile in
// world space: the export gives every face UVs in metres, so a texture repeats at its real size (`size` metres).
// Colours are linear; `tint` multiplies a scan's colour (the scans are darker than the finished look).
import * as THREE from 'three'

export type Quality = 'high' | 'low'

type Scan = { set: string; size: number; tint?: [number, number, number]; rough?: number; nor?: number; env?: number }
type Plain = { color: [number, number, number]; rough: number; metal?: number; env?: number; emissive?: [number, number, number]; emissiveIntensity?: number; opacity?: number }

const SCANS: Record<string, Scan> = {
  'asphalt (scan)': { set: 'asphalt', size: 2.4, tint: [0.9, 0.9, 0.92], nor: 0.8 },
  'curb concrete (scan)': { set: 'concrete', size: 1.5, tint: [1.55, 1.6, 1.68] },
  'raw concrete (scan)': { set: 'concrete', size: 2.5, tint: [1.25, 1.3, 1.38] },
  'facade plaster (scan)': { set: 'plaster', size: 3, tint: [1.2, 1.16, 1.08], nor: 0.6 },
  'facade plaster light (scan)': { set: 'plaster', size: 3, tint: [1.42, 1.38, 1.3], nor: 0.6 },
  'pavers (scan)': { set: 'pavers', size: 2, tint: [1.45, 1.42, 1.36] },
  'pebble paths (scan)': { set: 'pebbles', size: 1.6, tint: [1.05, 1.02, 0.96] },
  'red brick (scan)': { set: 'brick', size: 2.2, tint: [1.0, 0.95, 0.92] },
  'site ground (scan)': { set: 'ground', size: 14, tint: [1.05, 0.97, 0.82] },
  'travertine deck': { set: 'travertine', size: 2.4, tint: [1.12, 1.08, 1.0], env: 0.8 },
  'travertine fin': { set: 'travertine', size: 2.4, tint: [1.0, 0.96, 0.9] },
  'travertine stone': { set: 'travertine', size: 1.6, tint: [0.95, 0.92, 0.86] },
}

const PLAIN: Record<string, Plain> = {
  'road paint': { color: [0.78, 0.78, 0.74], rough: 0.65 },
  'dark aluminium': { color: [0.035, 0.035, 0.04], rough: 0.32, metal: 0.8 },
  'white trim': { color: [0.82, 0.8, 0.76], rough: 0.45 },
  'slab edge': { color: [0.72, 0.7, 0.66], rough: 0.6 },
  'roof membrane': { color: [0.5, 0.49, 0.47], rough: 0.92 },
  'model white': { color: [0.86, 0.86, 0.84], rough: 0.6 },
  'model glass': { color: [0.4, 0.45, 0.5], rough: 0.2, env: 1.2 },
  'mosque dome': { color: [0.8, 0.76, 0.66], rough: 0.35 },
  'crane yellow': { color: [0.78, 0.5, 0.03], rough: 0.45 },
  'scaffold steel': { color: [0.5, 0.5, 0.5], rough: 0.4, metal: 0.8 },
  'play blue': { color: [0.08, 0.25, 0.55], rough: 0.5 },
  'play red': { color: [0.62, 0.12, 0.08], rough: 0.5 },
  'play surface': { color: [0.2, 0.38, 0.28], rough: 0.92 },
  'umbrella canvas': { color: [0.88, 0.86, 0.8], rough: 0.85 },
  'running track': { color: [0.5, 0.19, 0.13], rough: 0.92 },
  wood: { color: [0.33, 0.22, 0.13], rough: 0.6 },
  'far blocks': { color: [0.58, 0.53, 0.45], rough: 0.85 },
  'desert sand': { color: [0.58, 0.48, 0.36], rough: 0.95 },
  hedge: { color: [0.06, 0.13, 0.035], rough: 0.95 },
  'pool tiles': { color: [0.05, 0.3, 0.38], rough: 0.25 },
  tyre: { color: [0.02, 0.02, 0.02], rough: 0.75 },
  'lamp glow': { color: [1, 0.85, 0.6], rough: 0.5, emissive: [1, 0.82, 0.55], emissiveIntensity: 2 },
  'tree bark': { color: [0.18, 0.13, 0.09], rough: 0.9 },
  'palm trunk': { color: [0.32, 0.26, 0.19], rough: 0.92 },
  'palm leaves': { color: [0.1, 0.2, 0.05], rough: 0.75 },
  'leaves ficus': { color: [0.06, 0.13, 0.03], rough: 0.7 },
  'leaves olive': { color: [0.13, 0.17, 0.08], rough: 0.7 },
  'leaves bright': { color: [0.12, 0.22, 0.04], rough: 0.7 },
}

export class Library {
  private loader = new THREE.TextureLoader()
  private cache = new Map<string, THREE.Texture>()
  private made = new Map<string, THREE.Material>()
  private base: string
  private quality: Quality
  private anisotropy: number
  constructor(base: string, quality: Quality, anisotropy: number) {
    this.base = base
    this.quality = quality
    this.anisotropy = anisotropy
  }

  /** `gltf`: a texture for a model's own UVs (glTF's are not flipped). */
  texture(file: string, color: boolean, repeat = 1, gltf = false): THREE.Texture {
    const key = `${file}|${repeat}|${gltf}`
    let t = this.cache.get(key)
    if (!t) {
      t = this.loader.load(`${this.base}tex/${file}`)
      t.wrapS = t.wrapT = THREE.RepeatWrapping
      t.colorSpace = color ? THREE.SRGBColorSpace : THREE.NoColorSpace
      t.anisotropy = this.anisotropy
      t.repeat.set(repeat, repeat)
      t.flipY = !gltf
      this.cache.set(key, t)
    }
    return t
  }

  private scan(s: Scan): THREE.MeshStandardMaterial {
    const res = this.quality === 'high' ? '2k' : '1k'
    const r = 1 / s.size
    const m = new THREE.MeshStandardMaterial({
      map: this.texture(`${s.set}_diff_${res}.jpg`, true, r),
      normalMap: this.texture(`${s.set}_nor_${res}.jpg`, false, r),
      roughnessMap: this.texture(`${s.set}_rough_${res}.jpg`, false, r),
      roughness: s.rough ?? 1,
      metalness: 0,
      envMapIntensity: s.env ?? 0.6,
    })
    m.normalScale.setScalar(s.nor ?? 1)
    if (s.tint) m.color.setRGB(...s.tint)
    return m
  }

  /** The material for a surface of the scene, by its Blender name (one shared instance per name). */
  get(name: string): THREE.Material {
    const done = this.made.get(name)
    if (done) return done
    let m: THREE.Material
    if (SCANS[name]) m = this.scan(SCANS[name])
    else if (name === 'lawn') m = this.lawn()
    else if (name === 'hedge') m = this.hedge()
    else if (name === 'window glass' || name === 'window glass lit') m = this.glass(name === 'window glass lit')
    else if (name === 'balcony glass') m = new THREE.MeshPhysicalMaterial({ color: 0xbfd6d2, roughness: 0.05, metalness: 0, transparent: true, opacity: 0.28, envMapIntensity: 1.4, depthWrite: false })
    else if (name === 'pool water') m = this.water()
    else if (name.startsWith('car paint')) m = this.paint(Number(name.split(' ').at(-1)))
    else if (PLAIN[name]) {
      const p = PLAIN[name]
      const s = new THREE.MeshStandardMaterial({ color: new THREE.Color().setRGB(...p.color), roughness: p.rough, metalness: p.metal ?? 0, envMapIntensity: p.env ?? 0.7 })
      if (p.emissive) {
        s.emissive.setRGB(...p.emissive)
        s.emissiveIntensity = p.emissiveIntensity ?? 1
      }
      m = s
    } else {
      m = new THREE.MeshStandardMaterial({ color: 0x9a948a, roughness: 0.8 })
    }
    m.name = name
    this.made.set(name, m)
    return m
  }

  lawn(): THREE.MeshStandardMaterial {
    const m = new THREE.MeshStandardMaterial({
      map: this.texture('lawn_diff_1k.jpg', true, 1 / 2),
      roughness: 0.95,
      metalness: 0,
      envMapIntensity: 0.35,
    })
    // break the 2 m repeat up from afar: a second, slow tint layer in world space
    m.onBeforeCompile = (sh) => {
      sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec2 vWorldXZ;').replace('#include <worldpos_vertex>', '#include <worldpos_vertex>\nvWorldXZ = (modelMatrix * vec4(transformed, 1.0)).xz;')
      sh.fragmentShader = sh.fragmentShader
        .replace('#include <common>', `#include <common>
varying vec2 vWorldXZ;
float lawnNoise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.0-2.0*f);
  float a=fract(sin(dot(i,vec2(127.1,311.7)))*43758.5), b=fract(sin(dot(i+vec2(1,0),vec2(127.1,311.7)))*43758.5),
        c=fract(sin(dot(i+vec2(0,1),vec2(127.1,311.7)))*43758.5), d=fract(sin(dot(i+vec2(1,1),vec2(127.1,311.7)))*43758.5);
  return mix(mix(a,b,f.x),mix(c,d,f.x),f.y); }`)
        .replace('#include <map_fragment>', `#include <map_fragment>
float n1 = lawnNoise(vWorldXZ * 0.11) * 0.6 + lawnNoise(vWorldXZ * 0.37) * 0.4;
diffuseColor.rgb *= mix(vec3(0.82, 0.86, 0.72), vec3(1.08, 1.06, 0.98), n1);`)
    }
    return m
  }

  /** Clipped hedges: the lawn's blades, darker and smaller, read as dense leaves from a few metres. */
  hedge(): THREE.MeshStandardMaterial {
    const m = new THREE.MeshStandardMaterial({ map: this.texture('lawn_diff_1k.jpg', true, 1 / 0.8), roughness: 0.95, metalness: 0, envMapIntensity: 0.3 })
    m.color.setRGB(0.55, 0.62, 0.45)
    return m
  }

  glass(lit: boolean): THREE.MeshStandardMaterial {
    const m = new THREE.MeshStandardMaterial({ color: lit ? 0x2a2018 : 0x0d1216, roughness: 0.06, metalness: 0.1, envMapIntensity: 1.6 })
    if (lit) {
      m.emissive.setRGB(1, 0.62, 0.3)
      m.emissiveIntensity = 0.35
    }
    return m
  }

  /** Pool water: a clear turquoise you see the tiles through, the sky in it, and two layers of small waves moving
   *  across each other (a ripple texture made here, no file). */
  water(): THREE.MeshPhysicalMaterial {
    const ripples = rippleTexture()
    const ripples2 = ripples.clone()
    ripples.repeat.set(1 / 3.5, 1 / 3.5)
    ripples2.repeat.set(1 / 2.2, 1 / 2.2)
    ripples2.rotation = 1.1
    this.flowing.push(ripples, ripples2)
    const m = new THREE.MeshPhysicalMaterial({
      color: 0x0d6a86, // water has little colour of its own: the tiles show through, tinted, with the sky on top
      roughness: 0.03,
      metalness: 0,
      transparent: true,
      opacity: 0.5,
      envMapIntensity: 0.9,
      normalMap: ripples,
      normalScale: new THREE.Vector2(0.9, 0.9),
      clearcoat: 0.6,
      clearcoatRoughness: 0.04,
      clearcoatNormalMap: ripples2,
      clearcoatNormalScale: new THREE.Vector2(0.7, 0.7),
      ior: 1.33,
      specularIntensity: 0.6,
    })
    return m
  }

  private flowing: THREE.Texture[] = []
  /** Moving water: call every frame. */
  tick(dt: number): void {
    this.flowing.forEach((t, i) => {
      t.offset.x += dt * (i % 2 ? -0.018 : 0.025)
      t.offset.y += dt * (i % 2 ? 0.012 : 0.017)
    })
  }

  paint(i: number): THREE.MeshPhysicalMaterial {
    const colors = [0xd0d0d4, 0x0e0e10, 0x8d9094, 0x7a1410, 0x16284e, 0xe8e8e2]
    return new THREE.MeshPhysicalMaterial({ color: colors[i % colors.length], roughness: 0.28, metalness: 0.5, clearcoat: 1, clearcoatRoughness: 0.08, envMapIntensity: 1.2 })
  }

  /** The car model's body in one of the scene's six paints (its scanned texture recoloured), with a clear coat. */
  car(paint: number): THREE.MeshPhysicalMaterial {
    const key = `car|${paint}`
    const done = this.made.get(key) as THREE.MeshPhysicalMaterial | undefined
    if (done) return done
    const m = new THREE.MeshPhysicalMaterial({
      map: this.texture(`car_${paint % 6}_1k.jpg`, true, 1, true),
      roughness: 0.36,
      metalness: 0.15,
      clearcoat: 0.8,
      clearcoatRoughness: 0.12,
      envMapIntensity: 1.1,
    })
    this.made.set(key, m)
    return m
  }

  /** Leaves, grass blades: an RGBA texture, cut by its alpha, lit from both sides. */
  foliage(file: string, tint: [number, number, number] = [1, 1, 1]): THREE.MeshStandardMaterial {
    const key = `foliage|${file}|${tint.join(',')}`
    const done = this.made.get(key) as THREE.MeshStandardMaterial | undefined
    if (done) return done
    const m = new THREE.MeshStandardMaterial({
      map: this.texture(file, true, 1, true),
      alphaTest: 0.45,
      side: THREE.DoubleSide,
      roughness: 0.8,
      metalness: 0,
      envMapIntensity: 0.5,
    })
    m.color.setRGB(...tint)
    this.made.set(key, m)
    return m
  }

  bark(file: string): THREE.MeshStandardMaterial {
    const key = `bark|${file}`
    const done = this.made.get(key) as THREE.MeshStandardMaterial | undefined
    if (done) return done
    const m = new THREE.MeshStandardMaterial({ map: this.texture(file, true, 1, true), roughness: 0.92, metalness: 0, envMapIntensity: 0.4 })
    this.made.set(key, m)
    return m
  }

  dispose(): void {
    this.cache.forEach((t) => t.dispose())
    this.made.forEach((m) => m.dispose())
  }
}

/** A seamless ripple normal map: a few crossing waves of whole periods, so it tiles. */
function rippleTexture(): THREE.DataTexture {
  const n = 256
  const h = new Float32Array(n * n)
  const waves: [number, number, number][] = [[3, 1, 0], [1, 4, 1.3], [5, -2, 2.1], [-2, 6, 0.7], [7, 3, 4.0], [4, -7, 2.9]]
  for (let y = 0; y < n; y++) {
    for (let x = 0; x < n; x++) {
      let v = 0
      waves.forEach(([a, b, ph], i) => (v += Math.sin(((a * x + b * y) / n) * Math.PI * 2 + ph) / (i + 1.5)))
      h[y * n + x] = v
    }
  }
  const data = new Uint8Array(n * n * 4)
  for (let y = 0; y < n; y++) {
    for (let x = 0; x < n; x++) {
      const dx = h[y * n + ((x + 1) % n)]! - h[y * n + ((x - 1 + n) % n)]!
      const dy = h[((y + 1) % n) * n + x]! - h[((y - 1 + n) % n) * n + x]!
      const nv = new THREE.Vector3(-dx * 2.2, -dy * 2.2, 1).normalize()
      const i = (y * n + x) * 4
      data[i] = (nv.x * 0.5 + 0.5) * 255
      data[i + 1] = (nv.y * 0.5 + 0.5) * 255
      data[i + 2] = (nv.z * 0.5 + 0.5) * 255
      data[i + 3] = 255
    }
  }
  const t = new THREE.DataTexture(data, n, n)
  t.wrapS = t.wrapT = THREE.RepeatWrapping
  t.generateMipmaps = true
  t.minFilter = THREE.LinearMipmapLinearFilter
  t.magFilter = THREE.LinearFilter
  t.needsUpdate = true
  return t
}
