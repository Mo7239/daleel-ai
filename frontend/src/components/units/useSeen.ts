// "This card was really on screen": half of it visible for 0.6 s, once. Calls `onSeen` then stops watching.
// Browsers without IntersectionObserver (and the tests' jsdom) never call it: no impression is better than a wrong one.
import { useEffect, useRef, type RefObject } from 'react'

const VISIBLE = 0.5
const FOR_MS = 600

export function useSeen(ref: RefObject<Element | null>, onSeen: (() => void) | null): void {
  const latest = useRef(onSeen)
  useEffect(() => {
    latest.current = onSeen
  })
  const active = onSeen !== null
  useEffect(() => {
    const el = ref.current
    if (!active || !el || typeof IntersectionObserver === 'undefined') return
    let timer: ReturnType<typeof setTimeout> | null = null
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry?.isIntersecting) {
          timer ??= setTimeout(() => {
            latest.current?.()
            observer.disconnect()
          }, FOR_MS)
        } else if (timer !== null) {
          clearTimeout(timer) // scrolled past too fast: not seen
          timer = null
        }
      },
      { threshold: VISIBLE },
    )
    observer.observe(el)
    return () => {
      observer.disconnect()
      if (timer !== null) clearTimeout(timer)
    }
  }, [ref, active])
}
