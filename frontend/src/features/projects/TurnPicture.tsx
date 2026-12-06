// One picture of a project's model that turns: under the pointer (its position across the picture is the angle), or
// to the frame the page gives (the home page turns it with the scroll). The frames are fetched the first time the
// pointer comes over it, or right away when the page drives it; until one is in, the nearest loaded one stands in.
import { useEffect, useRef, useState } from 'react'

import type { ModelFrame } from '@/lib/api'

type Props = {
  frames: ModelFrame[]
  alt: string
  className?: string
  frame?: number // 0-based; given: the page turns it
  large?: boolean // the 1920 frames (a full-width picture)
}

export function TurnPicture({ frames, alt, className, frame, large = false }: Props) {
  const n = frames.length
  const [own, setOwn] = useState(0)
  const [ready, setReady] = useState<Set<number>>(() => new Set([0]))
  const asked = useRef(false)
  const want = frame === undefined ? own : ((Math.round(frame) % n) + n) % n
  const shown = nearest(want, ready, n)
  const url = (i: number) => (large ? frames[i]!.lg : frames[i]!.sm)

  const fetchAll = () => {
    if (asked.current || typeof Image === 'undefined') return
    asked.current = true
    frames.forEach((_, i) => {
      const img = new Image()
      img.onload = () => setReady((r) => new Set(r).add(i))
      img.src = url(i)
    })
  }

  useEffect(() => {
    if (frame !== undefined) fetchAll()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the page drives it
  }, [frame !== undefined])

  if (!n) return null
  return (
    <img
      src={url(shown)}
      alt={alt}
      draggable={false}
      className={className}
      style={{ objectFit: 'cover' }}
      onPointerEnter={frame === undefined ? fetchAll : undefined}
      onPointerMove={
        frame === undefined
          ? (e) => {
              const r = e.currentTarget.getBoundingClientRect()
              const t = 1 - (e.clientX - r.left) / Math.max(1, r.width) // RTL: moving towards the reading end turns it on
              setOwn(Math.min(n - 1, Math.max(0, Math.floor(t * n))))
            }
          : undefined
      }
    />
  )
}

function nearest(want: number, ready: Set<number>, n: number): number {
  for (let d = 0; d <= n / 2; d++) {
    if (ready.has((want + d) % n)) return (want + d) % n
    if (ready.has((want - d + n) % n)) return (want - d + n) % n
  }
  return 0
}
