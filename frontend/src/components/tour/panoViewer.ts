// A 360° viewer in plain WebGL (batch T3): one full-screen triangle whose fragment shader turns each pixel into a
// direction and reads the equirectangular picture there. No 3D library, no sphere mesh: no seams at the poles, and
// the same maths places the walk-to points over the picture.
//
// The world (the plan's own axes): x east (the plan's +x), y south (the plan's +y, down on the plan), z up. A view
// is `yaw` in turns — the u it looks at (0 east, 0.25 south; see lib/api/tours.ts) — `pitch` in radians (up is +)
// and `fov`, the vertical field of view in radians. Dragging turns the view, the wheel or a pinch zooms, and the
// arrow keys work on the canvas itself (it is focusable).

export type View = { yaw: number; pitch: number; fov: number }
export type ScreenPoint = { x: number; y: number }

export type PanoHandle = {
  /** Loads a 360° (a URL) and shows it once ready. Resolves when it is on screen; rejects when it can't load. */
  show: (url: string) => Promise<void>
  view: () => View
  setView: (v: Partial<View>) => void
  /** Where (u, v) of the picture is on the canvas, in CSS pixels; null when it is behind the viewer. */
  project: (u: number, v: number) => ScreenPoint | null
  destroy: () => void
}

const FOV_MIN = (35 * Math.PI) / 180
const FOV_MAX = (100 * Math.PI) / 180
const PITCH_MAX = (85 * Math.PI) / 180
const TAU = Math.PI * 2

const VERTEX = `attribute vec2 aPos; varying vec2 vPos;
void main() { vPos = aPos; gl_Position = vec4(aPos, 0.0, 1.0); }`

const FRAGMENT = `precision highp float;
varying vec2 vPos;
uniform sampler2D uTex;
uniform vec3 uF; uniform vec3 uR; uniform vec3 uU;
uniform vec2 uScale;
void main() {
  vec3 d = normalize(uF + vPos.x * uScale.x * uR + vPos.y * uScale.y * uU);
  float u = fract(atan(d.y, d.x) / 6.28318530718);
  float v = 0.5 - asin(clamp(d.z, -1.0, 1.0)) / 3.14159265359;
  gl_FragColor = texture2D(uTex, vec2(u, v));
}`

/** The viewer's axes for a view: forward, right (where u grows on screen) and up. */
function axes(v: View) {
  const a = v.yaw * TAU
  const cp = Math.cos(v.pitch)
  const sp = Math.sin(v.pitch)
  const f = [cp * Math.cos(a), cp * Math.sin(a), sp] as const
  const r = [-Math.sin(a), Math.cos(a), 0] as const
  const u = [-sp * Math.cos(a), -sp * Math.sin(a), cp] as const
  return { f, r, u }
}

const dot = (a: readonly number[], b: readonly number[]) => a[0]! * b[0]! + a[1]! * b[1]! + a[2]! * b[2]!

/** The view turned and zoomed within bounds (yaw kept in 0..1). */
export function clampView(v: View): View {
  return {
    yaw: ((v.yaw % 1) + 1) % 1,
    pitch: Math.max(-PITCH_MAX, Math.min(PITCH_MAX, v.pitch)),
    fov: Math.max(FOV_MIN, Math.min(FOV_MAX, v.fov)),
  }
}

/** Where (u, v) shows for a view on a canvas `w`×`h` (CSS px); null behind the viewer. Pure: tested on its own. */
export function projectPoint(view: View, w: number, h: number, u: number, v: number): ScreenPoint | null {
  const el = (0.5 - v) * Math.PI
  const az = u * TAU
  const d = [Math.cos(el) * Math.cos(az), Math.cos(el) * Math.sin(az), Math.sin(el)]
  const { f, r, u: up } = axes(view)
  const z = dot(d, f)
  if (z < 0.08) return null
  const sy = Math.tan(view.fov / 2)
  const sx = sy * (w / h)
  const x = dot(d, r) / (z * sx)
  const y = dot(d, up) / (z * sy)
  if (Math.abs(x) > 0.97 || Math.abs(y) > 0.97) return null // a circle half off the edge reads as broken
  return { x: ((x + 1) / 2) * w, y: ((1 - y) / 2) * h }
}

/** A starting field of view for the canvas's shape: wider on a tall phone screen. */
export function startFov(w: number, h: number): number {
  return ((h > w ? 92 : 72) * Math.PI) / 180
}

/** Mounts the viewer on `canvas`. `onView` hears every new view (after it is drawn). null: no WebGL here. */
export function mountPano(canvas: HTMLCanvasElement, start: View, onView: (v: View) => void): PanoHandle | null {
  const gl = canvas.getContext('webgl', { antialias: false, alpha: false, preserveDrawingBuffer: false })
  if (!gl) return null
  const program = link(gl)
  if (!program) return null
  const buffer = gl.createBuffer()
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW)
  const aPos = gl.getAttribLocation(program, 'aPos')
  gl.enableVertexAttribArray(aPos)
  gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0)
  const loc = {
    f: gl.getUniformLocation(program, 'uF'),
    r: gl.getUniformLocation(program, 'uR'),
    u: gl.getUniformLocation(program, 'uU'),
    scale: gl.getUniformLocation(program, 'uScale'),
  }
  const texture = gl.createTexture()
  gl.bindTexture(gl.TEXTURE_2D, texture)
  for (const [k, val] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]] as const) {
    gl.texParameteri(gl.TEXTURE_2D, k, val)
  }
  const maxSize = Math.min(gl.getParameter(gl.MAX_TEXTURE_SIZE) as number, 8192)

  let view = clampView(start)
  let ready = false
  let frame = 0
  let loading = 0 // the newest show(): an older picture that arrives late is dropped

  const size = () => {
    const ratio = Math.min(window.devicePixelRatio || 1, 2)
    const w = Math.max(1, Math.round(canvas.clientWidth * ratio))
    const h = Math.max(1, Math.round(canvas.clientHeight * ratio))
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w
      canvas.height = h
    }
  }
  const draw = () => {
    frame = 0
    size()
    gl.viewport(0, 0, canvas.width, canvas.height)
    if (ready) {
      const { f, r, u } = axes(view)
      const sy = Math.tan(view.fov / 2)
      gl.useProgram(program)
      gl.uniform3fv(loc.f, f)
      gl.uniform3fv(loc.r, r)
      gl.uniform3fv(loc.u, u)
      gl.uniform2f(loc.scale, sy * (canvas.width / canvas.height), sy)
      gl.drawArrays(gl.TRIANGLES, 0, 3)
    }
    onView(view)
  }
  const redraw = () => {
    if (!frame) frame = requestAnimationFrame(draw)
  }
  const setView = (v: Partial<View>) => {
    view = clampView({ ...view, ...v })
    redraw()
  }

  // ------------------------------------------------------------------ turning and zooming
  const pointers = new Map<number, { x: number; y: number }>()
  let pinch = 0
  const turnBy = (dx: number, dy: number) => {
    const h = canvas.clientHeight || 1
    const perPx = view.fov / h // radians per CSS pixel, the same both ways
    setView({ yaw: view.yaw - (dx * perPx) / TAU, pitch: view.pitch + dy * perPx })
  }
  const spread = () => {
    const [a, b] = [...pointers.values()]
    return a && b ? Math.hypot(a.x - b.x, a.y - b.y) : 0
  }
  const onDown = (e: PointerEvent) => {
    canvas.setPointerCapture(e.pointerId)
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
    pinch = spread()
  }
  const onMove = (e: PointerEvent) => {
    const was = pointers.get(e.pointerId)
    if (!was) return
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY })
    if (pointers.size === 1) turnBy(e.clientX - was.x, e.clientY - was.y)
    else if (pointers.size === 2) {
      const now = spread()
      if (pinch > 0 && now > 0) setView({ fov: view.fov * (pinch / now) })
      pinch = now
    }
  }
  const onUp = (e: PointerEvent) => {
    pointers.delete(e.pointerId)
    pinch = spread()
  }
  const onWheel = (e: WheelEvent) => {
    e.preventDefault()
    setView({ fov: view.fov * Math.exp(e.deltaY * 0.0012) })
  }
  const onKey = (e: KeyboardEvent) => {
    const step = 0.04
    const keys: Record<string, Partial<View>> = {
      ArrowLeft: { yaw: view.yaw - step },
      ArrowRight: { yaw: view.yaw + step },
      ArrowUp: { pitch: view.pitch + step * TAU * 0.5 },
      ArrowDown: { pitch: view.pitch - step * TAU * 0.5 },
      '+': { fov: view.fov * 0.9 },
      '=': { fov: view.fov * 0.9 },
      '-': { fov: view.fov / 0.9 },
    }
    const next = keys[e.key]
    if (!next) return
    e.preventDefault()
    setView(next)
  }
  canvas.addEventListener('pointerdown', onDown)
  canvas.addEventListener('pointermove', onMove)
  canvas.addEventListener('pointerup', onUp)
  canvas.addEventListener('pointercancel', onUp)
  canvas.addEventListener('wheel', onWheel, { passive: false })
  canvas.addEventListener('keydown', onKey)
  const resize = new ResizeObserver(redraw)
  resize.observe(canvas)

  return {
    show: async (url) => {
      const mine = ++loading
      const img = new Image()
      img.crossOrigin = 'anonymous'
      img.decoding = 'async'
      img.src = url
      await img.decode()
      if (mine !== loading) return
      const source = fit(img, maxSize)
      gl.bindTexture(gl.TEXTURE_2D, texture)
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false)
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, source)
      ready = true
      draw()
    },
    view: () => view,
    setView,
    project: (u, v) => projectPoint(view, canvas.clientWidth, canvas.clientHeight, u, v),
    destroy: () => {
      loading++
      if (frame) cancelAnimationFrame(frame)
      resize.disconnect()
      canvas.removeEventListener('pointerdown', onDown)
      canvas.removeEventListener('pointermove', onMove)
      canvas.removeEventListener('pointerup', onUp)
      canvas.removeEventListener('pointercancel', onUp)
      canvas.removeEventListener('wheel', onWheel)
      canvas.removeEventListener('keydown', onKey)
      gl.deleteTexture(texture)
      gl.deleteBuffer(buffer)
      gl.deleteProgram(program)
    },
  }
}

/** A picture wider than the GPU takes (a phone: often 4096) is scaled down first. */
function fit(img: HTMLImageElement, max: number): TexImageSource {
  if (img.naturalWidth <= max && img.naturalHeight <= max) return img
  const k = max / Math.max(img.naturalWidth, img.naturalHeight)
  const c = document.createElement('canvas')
  c.width = Math.round(img.naturalWidth * k)
  c.height = Math.round(img.naturalHeight * k)
  c.getContext('2d')?.drawImage(img, 0, 0, c.width, c.height)
  return c
}

function link(gl: WebGLRenderingContext): WebGLProgram | null {
  const shader = (type: number, src: string) => {
    const s = gl.createShader(type)
    if (!s) return null
    gl.shaderSource(s, src)
    gl.compileShader(s)
    return gl.getShaderParameter(s, gl.COMPILE_STATUS) ? s : null
  }
  const vs = shader(gl.VERTEX_SHADER, VERTEX)
  const fs = shader(gl.FRAGMENT_SHADER, FRAGMENT)
  const p = gl.createProgram()
  if (!vs || !fs || !p) return null
  gl.attachShader(p, vs)
  gl.attachShader(p, fs)
  gl.linkProgram(p)
  return gl.getProgramParameter(p, gl.LINK_STATUS) ? p : null
}
