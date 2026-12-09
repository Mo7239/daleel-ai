// Can this device run the live 3D model (batch M3)? Asked before the heavy code is even downloaded.
//
//   no         no WebGL 2, or a weak device (under 3 GB of memory, or 2 cores or fewer) — the page shows the frames
//              of the old turn (batch M1) instead, which any phone can turn smoothly
//   a choice   the visitor can still switch between the two on the page; the last choice is kept on this browser
const KEY = 'daleel.view3d'

export type View3d = 'live' | 'frames'

export function canRunLive(): boolean {
  if (typeof document === 'undefined') return false
  const nav = navigator as Navigator & { deviceMemory?: number }
  if ((nav.deviceMemory ?? 8) < 3 || (nav.hardwareConcurrency || 8) <= 2) return false
  try {
    const gl = document.createElement('canvas').getContext('webgl2')
    if (!gl) return false
    gl.getExtension('WEBGL_lose_context')?.loseContext() // a test only: give the context back at once
    return true
  } catch {
    return false
  }
}

/** The visitor's last choice on this browser, if any. */
export function savedView(): View3d | null {
  try {
    const v = localStorage.getItem(KEY)
    return v === 'live' || v === 'frames' ? v : null
  } catch {
    return null
  }
}

export function saveView(v: View3d): void {
  try {
    localStorage.setItem(KEY, v)
  } catch {
    // private mode or storage off: the choice lasts this visit only
  }
}
